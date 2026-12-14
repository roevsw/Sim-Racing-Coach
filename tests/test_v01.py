"""v0.1 acceptance: the adapter mapping, lap splitting, the record/replay round trip, the check."""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

import pytest

from core.contract import (AdapterConfig, Frame, LAP_COLUMNS, RAW_ALL_COLUMNS, SessionMeta, SourceStatus,
                           CANONICAL_COLUMNS)
from core.csvio import read_csv, read_raw, write_csv
from core.session import meta_from_dict, read_json
from ingest.ams2 import shm
from ingest.check import main as check_main
from ingest.recorder import Recorder, write_laps_from_rows
from ingest.replay import ReplayAdapter
from ingest.synthetic import SyntheticTrack, simulate, write_session
from laps.split import split_laps


# ---------------------------------------------------------------------------- adapter
def test_parse_decodes_the_canonical_columns() -> None:
    snap = shm.parse(bytes(shm.build_blob(speed_ms=50.0, steering=0.25, gear=4)))
    assert snap.version == 14
    assert snap.values["speed_kmh"] == pytest.approx(180.0)
    assert snap.values["steering"] == pytest.approx(0.25)  # R3: positive is right, and the raw field is
    assert snap.values["gear"] == 4
    assert snap.values["fuel_l"] == pytest.approx(30.0)
    assert snap.values["tyre_temp_fl_mid_c"] is None  # centre array duplicates the bulk value


def test_parse_rejects_unknown_versions() -> None:
    for version in (0, 9, 42):
        with pytest.raises(shm.UnsupportedVersion):
            shm.parse(bytes(shm.build_blob(version=version)))


def test_a_v13_shaped_section_loads_without_the_tail() -> None:
    snap = shm.parse(bytes(shm.build_blob())[: shm.MIN_SIZE])
    assert snap.values["speed_kmh"] == pytest.approx(180.0)
    assert snap.values["tyre_temp_fl_in_c"] is None
    assert snap.values["lap_dist_m"] is not None


def test_no_player_index_never_reads_another_car() -> None:
    blob = shm.build_blob(lap_dist_m=999.0, world_pos=(1.0, 2.0, 3.0))
    blob[20:24] = (-1).to_bytes(4, "little", signed=True)   # mViewedParticipantIndex = UNSET
    snap = shm.parse(bytes(blob))
    assert snap.participant_index == -1
    assert snap.values["lap_dist_m"] is None and snap.values["x_m"] is None


def test_track_names_survive_both_encodings() -> None:
    for payload in ("Nürburgring".encode("utf-8"), b"N\xfcrburgring"):
        blob = shm.build_blob()
        blob[6576:6640] = payload.ljust(64, b"\x00")
        assert shm.parse(bytes(blob)).track_location == "Nürburgring"


def test_unset_tyre_temperature_is_empty_not_zero() -> None:
    snap = shm.parse(bytes(shm.build_blob(tyre_temp=(0.0, 0.0, 0.0, 0.0))))
    assert snap.values["tyre_temp_fl_c"] is None


# ---------------------------------------------------------------------------- splitting
def _rows(distances, laps=None, valid=None):
    out = []
    for i, d in enumerate(distances):
        out.append({
            "t_s": float(i),
            "lap": (laps[i] if laps else None),
            "lap_dist_m": d,
            "lap_valid": (valid[i] if valid else 1),
        })
    return out


def test_split_uses_the_lap_counter_when_present() -> None:
    rows = _rows([10, 400, 800, 10, 400, 800], laps=[1, 1, 1, 2, 2, 2])
    bounds = split_laps(rows, 1000.0)
    assert [b.number for b in bounds] == [1, 2]
    assert bounds[1].start_idx == 3


def test_split_falls_back_to_the_distance_wrap() -> None:
    rows = _rows([10, 400, 800, 10, 400, 800])
    assert len(split_laps(rows, 1000.0)) == 2


def test_points_dropped_in_a_lap_do_not_break_the_count() -> None:
    """A stray backwards sample within a lap must not create a lap."""
    rows = _rows([10, 400, 390, 800, 10, 400])
    assert len(split_laps(rows, 1000.0)) == 2


def test_invalid_lap_is_flagged() -> None:
    rows = _rows([10, 400, 995, 10, 400, 995], laps=[1, 1, 1, 2, 2, 2], valid=[1, 0, 1, 1, 1, 1])
    bounds = split_laps(rows, 1000.0)
    assert bounds[0].valid is False and bounds[1].valid is True


# ---------------------------------------------------------------------------- round trip
@pytest.fixture(scope="module")
def short_track() -> SyntheticTrack:
    return SyntheticTrack("Test Ring", "GP", 4_300.0, 3, corners=10, corner_radius_m=14.0)


def test_replay_then_record_is_identical(tmp_path: Path, short_track: SyntheticTrack) -> None:
    src = write_session(tmp_path / "sessions", short_track, laps=2)

    adapter = ReplayAdapter()
    adapter.open(AdapterConfig(session_path=str(src), replay_speed=0))
    frames: list[Frame] = []
    while True:
        batch = adapter.read()
        if not batch:
            break
        frames.extend(batch)
    assert frames, "replay produced nothing"

    meta = meta_from_dict(read_json(src / "session.json"))
    meta.date_utc = "2026-02-02T00:00:00Z"
    channels = read_json(src / "channels.json")
    recorder = Recorder(tmp_path / "out", meta, channels)
    for frame in frames:
        recorder.add(frame)
    dst = recorder.close()

    for lap in sorted((src / "laps").glob("lap_*.csv")):
        other = dst.root / "laps" / lap.name
        assert other.is_file(), f"{lap.name} missing after replay"
        # The §16 N2 evidence columns describe *reading* a game; a replay has no game to read, so
        # the re-recording carries them empty by design (§3: missing, not zero). The drive itself —
        # every canonical value of every row — must still be identical to the last digit.
        assert _canonical(read_csv(lap)) == _canonical(read_csv(other)), f"{lap.name} differs"


def _canonical(pair: tuple[list[str], list[dict]]) -> tuple[list[str], list[dict]]:
    columns, rows = pair
    return ([c for c in columns if c in CANONICAL_COLUMNS],
            [{c: row.get(c) for c in CANONICAL_COLUMNS} for row in rows])


def test_crash_recovery_rebuilds_the_laps(tmp_path: Path, short_track: SyntheticTrack) -> None:
    src = write_session(tmp_path / "sessions", short_track, laps=2)
    expected = sorted((src / "laps").glob("lap_*.csv"))
    shutil.rmtree(src / "laps")
    columns, rows = read_raw(src / "raw.csv.gz")
    laps = write_laps_from_rows(src, columns, rows, 4_300.0)
    assert len(laps) == len(expected)
    assert (src / "laps" / "lap_001.csv").is_file()


def test_rows_only_ever_use_canonical_columns(tmp_path: Path, short_track: SyntheticTrack) -> None:
    """The canonical block keeps its order and its size; §16 N2 only appends after it."""
    src = write_session(tmp_path / "sessions", short_track, laps=1)
    columns, _ = read_csv(src / "laps" / "lap_001.csv")
    assert columns == list(LAP_COLUMNS)
    assert columns[: len(CANONICAL_COLUMNS)] == list(CANONICAL_COLUMNS)
    raw_columns, _ = read_raw(src / "raw.csv.gz")
    assert raw_columns[:2] == ["t_s", "lap"]
    assert raw_columns == list(RAW_ALL_COLUMNS)


def test_empty_channel_stays_empty_on_disk(tmp_path: Path) -> None:
    path = tmp_path / "probe.csv"
    row = {name: None for name in CANONICAL_COLUMNS}
    row.update({"t_s": 1.0, "speed_kmh": 100.0, "lap_valid": 1})
    write_csv(path, CANONICAL_COLUMNS, [row])
    _, rows = read_csv(path)
    assert rows[0]["speed_kmh"] == 100.0
    assert rows[0]["brake"] is None          # empty stays empty, never 0
    assert rows[0]["tyre_temp_fl_mid_c"] is None
    brake_cell = path.read_text(encoding="utf-8").splitlines()[1].split(",")[7]
    assert "0.000000" not in brake_cell  # brake column


# ---------------------------------------------------------------------------- check report
def test_check_confirms_a_synthetic_session(tmp_path: Path, capsys) -> None:
    src = write_session(tmp_path / "sessions", SyntheticTrack("Ring", "GP", 4_300.0, 5, corners=12,
                                                             corner_radius_m=20.0), laps=2)
    assert check_main([str(src)]) == 0
    out = capsys.readouterr().out
    assert "SUSPECT" not in out
    assert out.count("CONFIRM") >= 6


# ---------------------------------------------------------------------------- server
def test_server_serves_sessions_and_live_state() -> None:
    from fastapi.testclient import TestClient

    from core.serve import app

    client = TestClient(app)
    assert client.get("/api/health").json()["ok"] is True
    assert isinstance(client.get("/api/sessions").json(), list)
    assert "connected" in client.get("/api/live/state").json()
    assert client.get("/").status_code == 200


def test_a_session_page_shows_its_laps_and_the_analysis_api_answers(tmp_path: Path, monkeypatch) -> None:
    """CONTRACT §7 reaches the page: every lap, its delta to the best, and the corner report."""
    from fastapi.testclient import TestClient

    import core.serve as serve
    from ingest.synthetic import SyntheticTrack, write_session

    folder = write_session(tmp_path / "sessions", SyntheticTrack("Page Ring", "GP", 4_300.0, 3,
                                                                corners=10), laps=3)
    monkeypatch.setattr(serve, "SESSIONS_DIR", tmp_path / "sessions")
    monkeypatch.setattr(serve, "_service", None)
    client = TestClient(serve.app)

    page = client.get(f"/session/{folder.name}")
    assert page.status_code == 200
    assert "Laps" in page.text and "vs best" in page.text
    assert "+0.000" in page.text or "0.000" in page.text

    api = client.get(f"/api/sessions/{folder.name}/analysis").json()
    assert api["session_id"] == folder.name
    assert api["reference_lap"] is not None
    assert len(api["laps"]) >= 3
    timed = [lap for lap in api["laps"] if lap["type"] == "timed"]
    assert timed and any(lap["reference"] for lap in api["laps"])
    assert client.get("/api/sessions/no-such/analysis").status_code == 404


def test_the_main_page_is_this_run_and_history_is_everything_else(tmp_path: Path, monkeypatch) -> None:
    """Rig fix L6: the drive being recorded owns the main page; older sessions move to History."""
    from fastapi.testclient import TestClient

    import core.serve as serve
    from ingest.synthetic import SyntheticTrack, write_session

    older = write_session(tmp_path / "sessions", SyntheticTrack("Old Ring", "GP", 4_300.0, 2,
                                                               corners=6), laps=1)
    live = write_session(tmp_path / "sessions", SyntheticTrack("New Ring", "GP", 4_300.0, 2,
                                                               corners=6), laps=2)
    assert older.name != live.name

    class _Service:
        def state(self) -> dict:
            return {"recording": True, "session_id": live.name, "run_sessions": [live.name]}

        def end_session(self) -> dict:
            return {"ok": True, "ended": False, "session_id": live.name}

    monkeypatch.setattr(serve, "_service", _Service())
    monkeypatch.setattr(serve, "SESSIONS_DIR", tmp_path / "sessions")
    client = TestClient(serve.app)

    home = client.get("/").text
    assert live.name in home, "the drive of this run is not on the main page"
    assert older.name not in home, "an older session pushed the current drive down the page"
    assert "recording now" in home
    assert "const knownLaps = 2" in home, "the refresh baseline is the laps the page rendered"
    assert f'const liveSession = "{live.name}"' in home

    past = client.get("/history").text
    # G33: the all-time-best card may link to a lap of this run (it is the record), but History still
    # *lists* only the drives of earlier runs — no session block for tonight's drive
    assert older.name in past and f'data-session="{live.name}"' not in past

    # a folder caught mid-write must not take the page down with it
    broken = tmp_path / "sessions" / "2026-01-01_0100_ams2_broken"
    broken.mkdir()
    (broken / "session.json").write_text('{"track": "half', encoding="utf-8")
    assert client.get("/").status_code == 200
    assert client.get("/history").status_code == 200

    monkeypatch.setattr(serve, "_service", None)     # a fresh app: nothing recorded yet this run
    assert "No drive yet in this run" in client.get("/").text
    assert older.name in client.get("/history").text


# ---------------------------------------------------------------------------- review regressions
def test_infinity_never_reaches_a_cell() -> None:
    from core.csvio import format_value

    assert format_value("speed_kmh", float("inf")) == ""
    assert format_value("speed_kmh", float("-inf")) == ""
    assert format_value("speed_kmh", float("nan")) == ""


def test_unknown_format_version_is_refused() -> None:
    from core.session import meta_from_dict

    with pytest.raises(ValueError, match="newer Sim Coach"):
        meta_from_dict({"format_version": 2})


def test_a_counter_decrease_alone_is_not_a_boundary() -> None:
    rows = _rows([10, 400, 800, 1200], laps=[5, 5, 3, 3])
    assert len(split_laps(rows, 1000.0)) == 1


def test_a_clean_in_lap_stays_valid() -> None:
    rows = _rows([10, 400, 995, 10, 300])
    bounds = split_laps(rows, 1000.0)
    assert bounds[-1].type == "in"
    assert bounds[-1].valid is True


def test_a_truncated_recording_can_still_be_recovered(tmp_path: Path, short_track: SyntheticTrack) -> None:
    from core.csvio import read_raw

    src = write_session(tmp_path / "sessions", short_track, laps=1)
    raw = src / "raw.csv.gz"
    damaged = tmp_path / "torn.csv.gz"
    damaged.write_bytes(raw.read_bytes()[:-8])  # cut the gzip trailer, as a killed recorder does

    with pytest.raises(EOFError):
        read_raw(damaged)
    columns, rows = read_raw(damaged, strict=False)
    assert columns[:2] == ["t_s", "lap"]
    assert len(rows) > 100
    assert all(row.get("speed_kmh") is not None for row in rows)


def test_synthetic_time_is_session_relative(short_track: SyntheticTrack) -> None:
    rows = simulate(short_track, laps=3)
    times = [row["t_s"] for row in rows]
    assert all(b > a for a, b in zip(times, times[1:]))
    assert times[0] == 0.0
    for lap in (2, 3):
        assert min(r["t_s"] for r in rows if r["lap"] == lap) > 0.0


def test_synthetic_distance_and_speed_agree(short_track: SyntheticTrack) -> None:
    rows = simulate(short_track, laps=2, spin_lap=2)
    lap2 = [r for r in rows if r["lap"] == 2]
    travelled = sum(r["speed_kmh"] / 3.6 for r in lap2) / 60.0
    assert abs(travelled - lap2[-1]["lap_dist_m"]) < 0.02 * lap2[-1]["lap_dist_m"]


def test_lap_csv_time_is_lap_relative(tmp_path: Path, short_track: SyntheticTrack) -> None:
    src = write_session(tmp_path / "sessions", short_track, laps=2)
    meta = read_json(src / "session.json")
    for lap in meta["laps"]:
        _, rows = read_csv(src / "laps" / f"lap_{lap['number']:03d}.csv")
        assert rows[0]["t_s"] == pytest.approx(0.0, abs=1e-6)
        assert rows[-1]["t_s"] == pytest.approx(lap["time_s"], abs=0.02)


def test_the_channel_map_agrees_with_the_data(tmp_path: Path, short_track: SyntheticTrack) -> None:
    src = write_session(tmp_path / "sessions", short_track, laps=1)
    meta = read_json(src / "channels.json")
    _, rows = read_csv(src / "laps" / "lap_001.csv")
    for name, claimed in meta["channels"].items():
        has_value = any(row.get(name) is not None for row in rows)
        if claimed:
            assert has_value, f"{name} is claimed present but never holds a value"


def test_service_starts_and_stops() -> None:
    from ingest.service import RecorderService
    from ingest.replay import ReplayAdapter
    from pathlib import Path as _P

    service = RecorderService(ReplayAdapter(), _P("sessions"))
    service.start()
    service.stop()          # used to raise TypeError: Thread._stop was shadowed
    assert not service.is_alive()


def test_laps_split_without_a_track_length() -> None:
    rows = [{"t_s": float(i), "lap": lap, "lap_dist_m": None, "lap_valid": 1}
            for i, lap in enumerate([1, 1, 2, 2])]
    assert len(split_laps(rows, 0.0)) == 2


def test_check_skips_channels_a_source_does_not_provide(tmp_path: Path, capsys) -> None:
    src = write_session(tmp_path / "sessions", SyntheticTrack("Ring", "GP", 4_300.0, 5, corners=12,
                                                             corner_radius_m=20.0), laps=1)
    from core.csvio import GzipTextWriter, format_value, read_raw

    columns, rows = read_raw(src / "raw.csv.gz")
    for row in rows:                      # a source with no position at all
        for axis in ("x_m", "y_m", "z_m"):
            row[axis] = None
    writer = GzipTextWriter(src / "raw.csv.gz")
    writer.write(",".join(columns) + "\n")
    for row in rows:
        writer.write(",".join(format_value(c, row.get(c)) for c in columns) + "\n")
    writer.close()
    check_main([str(src)])
    out = capsys.readouterr().out
    assert "C3  SKIP" in out
    assert "SUSPECT" not in out.split("C3  SKIP")[1].split("\n")[0]


def test_provenance_comes_from_the_adapter_not_from_the_service(tmp_path: Path) -> None:
    """A foreign source with its own units must be recorded as itself (CONTRACT A3/A10)."""
    from core.contract import AdapterConfig, ChannelMap, Frame, SourceStatus
    from ingest.service import RecorderService

    class ForeignAdapter:
        source_id = "foreign"

        def __init__(self) -> None:
            self._frames = [Frame(t_s=i / 60, values={"speed_kmh": 100.0 + i, "lap_dist_m": i * 27.0,
                                                      "gear": 3, "lap_valid": 1, "throttle": 1.0,
                                                      "brake": 0.0, "steering": 0.0, "rpm": 5000.0}, lap=1 + i // 30)
                            for i in range(70)]
            self._status = SourceStatus(connected=True, game="FOREIGN", track="Somewhere", layout="A",
                                        car="Test", car_class="X", track_length_m=810.0,
                                        sample_hz_measured=60.0)

        def open(self, cfg): pass
        def close(self): pass
        def read(self):
            batch, self._frames = self._frames[:30], self._frames[30:]
            return batch
        def status(self): return self._status
        def channels(self) -> ChannelMap: return {"speed_kmh": True, "lap_dist_m": True}
        def provenance(self) -> dict: return {"distance_source": "foreign_log", "wheel_rps_unit": "rad_per_s"}

    service = RecorderService(ForeignAdapter(), tmp_path)
    service.start()
    service.stop()
    folders = [p for p in tmp_path.iterdir() if (p / "channels.json").is_file()]
    assert folders, "the service recorded nothing"
    channels = read_json(folders[0] / "channels.json")
    assert channels["distance_source"] == "foreign_log"
    assert channels["wheel_rps_unit"] == "rad_per_s"
    assert channels["game"] == "FOREIGN"


def test_recover_makes_a_crashed_folder_readable_again(tmp_path: Path, short_track: SyntheticTrack) -> None:
    """CONTRACT §5: after recover the folder is valid — for every reader, not just itself."""
    import ingest.recover as recover_mod

    src = write_session(tmp_path / "sessions", short_track, laps=1)
    raw = src / "raw.csv.gz"
    raw.write_bytes(raw.read_bytes()[:-8])          # the kill: no gzip trailer

    result = recover_mod.recover(src)
    assert result["rows"] > 100 and result["laps"] >= 1
    # the strict reader must work again
    columns, rows = read_raw(raw)
    assert len(rows) == result["rows"]
    check_main([str(src)])                          # and the report must run


def test_a_recording_stopped_mid_lap_is_not_a_completed_lap(tmp_path: Path) -> None:
    from ingest.synthetic import SyntheticTrack as _T, simulate as _sim

    rows = _sim(_T("R", "G", 4_300.0, 3, corners=12, corner_radius_m=20.0), laps=1)
    cut = [row for row in rows if row["lap_dist_m"] < 0.4 * 4_300.0]
    meta = SessionMeta(track="R", layout="G", car="C", car_class="K", date_utc="2026-01-01T00:00:00Z",
                       game="AMS2", source="synthetic", sample_hz=60.0, track_length_m=4_300.0)
    recorder = Recorder(tmp_path / "s", meta, {"channels": {}})
    for row in cut:
        recorder.add(Frame(t_s=row["t_s"], values={k: v for k, v in row.items() if k not in ("t_s", "lap")}, lap=row["lap"]))
    folder = recorder.close()
    laps = read_json(folder.root / "session.json")["laps"]
    assert laps[-1]["type"] == "in"


def test_one_replay_creates_exactly_one_folder(tmp_path: Path, short_track: SyntheticTrack) -> None:
    """A shadowed loop variable once reopened a recorder per frame: 1,783 folders in 1.5 s."""
    import time as _time

    from core.contract import AdapterConfig as _Cfg
    from ingest.service import RecorderService

    src = write_session(tmp_path / "src", short_track, laps=1)
    service = RecorderService(ReplayAdapter(), tmp_path / "out",
                              _Cfg(session_path=str(src), replay_speed=0))
    service.start()
    _time.sleep(1.5)
    service.stop()
    folders = list((tmp_path / "out").glob("*"))
    assert len(folders) == 1, [f.name for f in folders[:5]]
    assert read_json(folders[0] / "session.json")["laps"]


# ---------------------------------------------------------------------------- conditions (1.3)
def test_condition_columns_follow_the_base_columns() -> None:
    from core.contract import BASE_COLUMNS, CONDITION_COLUMNS

    assert len(BASE_COLUMNS) == 42 and len(CONDITION_COLUMNS) == 29
    assert CANONICAL_COLUMNS[:42] == BASE_COLUMNS
    assert CANONICAL_COLUMNS[42:] == CONDITION_COLUMNS


def test_conditions_survive_the_csv_round_trip(tmp_path: Path) -> None:
    row = {name: None for name in CANONICAL_COLUMNS}
    row.update({"t_s": 1.0, "speed_kmh": 100.0, "lap_valid": 1, "air_temp_c": 9.86,
                "track_temp_c": 5.15, "rain_density": 0.0, "terrain_fl": 3,
                "tyre_compound_code_fl": 2, "abs_setting": None})
    write_csv(tmp_path / "p.csv", CANONICAL_COLUMNS, [row])
    _, rows = read_csv(tmp_path / "p.csv")
    assert rows[0]["air_temp_c"] == pytest.approx(9.86)
    assert rows[0]["terrain_fl"] == 3
    assert rows[0]["tyre_compound_code_fl"] == 2
    assert rows[0]["abs_setting"] is None


def test_a_wet_session_is_labelled_and_best_is_kept_per_condition(tmp_path: Path) -> None:
    from core.session import summary as session_summary

    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 11, corners=12, corner_radius_m=20.0)
    src = write_session(tmp_path / "s", track, laps=2,
                        conditions={"rain_density": 0.4, "track_temp_c": 7.0, "air_temp_c": 6.0})
    meta = read_json(src / "session.json")
    assert {lap["conditions"]["label"] for lap in meta["laps"]} == {"wet"}
    assert {lap["conditions"]["temp_band"] for lap in meta["laps"]} == {"cold"}
    entry = session_summary(src)
    assert "wet/cold" in entry["best_by_condition"]


def test_conditions_never_split_a_session(tmp_path: Path) -> None:
    """Weather changing mid-stint must be recorded, not treated as a new session."""
    import time as _time

    from core.contract import AdapterConfig, ChannelMap, Frame, SourceStatus
    from ingest.service import RecorderService

    class WeatherAdapter:
        source_id = "weather"

        def __init__(self) -> None:
            self._frames = []
            for i in range(120):
                rain = 0.0 if i < 60 else 0.45          # the rain arrives mid-stint
                self._frames.append(Frame(
                    t_s=i / 60.0, lap=1 + i // 60,
                    values={"speed_kmh": 100.0, "lap_dist_m": (i % 60) * 27.0, "gear": 3,
                            "lap_valid": 1, "throttle": 1.0, "brake": 0.0, "steering": 0.0,
                            "rpm": 5000.0, "rain_density": rain, "track_temp_c": 8.0,
                            "air_temp_c": 7.0}))
            self._status = SourceStatus(connected=True, game="AMS2", track="T", layout="L",
                                        car="C", car_class="K", track_length_m=1620.0,
                                        sample_hz_measured=60.0)

        def open(self, cfg): pass
        def close(self): pass
        def read(self):
            batch, self._frames = self._frames[:40], self._frames[40:]
            return batch
        def status(self): return self._status
        def channels(self): return {"speed_kmh": True, "lap_dist_m": True}
        def provenance(self): return {}

    service = RecorderService(WeatherAdapter(), tmp_path)
    service.start()
    _time.sleep(1.0)
    service.stop()
    folders = [p for p in tmp_path.glob("*") if (p / "session.json").is_file()]
    assert len(folders) == 1, [f.name for f in folders]
    laps = read_json(folders[0] / "session.json")["laps"]
    assert len(laps) >= 1


def test_every_batch_file_is_cmd_safe() -> None:
    """cmd.exe mis-locates labels in a file with bare LF endings — the rig proved it.

    Checked anywhere in the tree, not only at the root, so a future `simhub\build.bat` is covered.
    """
    from core.session import project_root

    root = project_root()
    skip = {"attachments", "__pycache__"}

    def skipped(path):
        folders = path.relative_to(root).parts[:-1]
        # and any hidden folder (`.git`, `.venv`, `.scratch`, a tool's own): none of them is the app
        return bool(set(folders) & skip) or any(part.startswith(".") for part in folders)

    batch = [p for p in root.rglob("*") if p.suffix.lower() in (".bat", ".cmd") and not skipped(p)]
    assert batch, "no batch files found"
    for path in batch:
        data = path.read_bytes()
        name = path.relative_to(root)
        assert data.count(b"\n") == data.count(b"\r\n"), f"{name}: bare LF endings"
        assert data.endswith(b"\r\n"), f"{name}: no final CRLF"
        assert not data.startswith(b"\xef\xbb\xbf"), f"{name}: UTF-8 BOM"
        data.decode("ascii")  # cmd and a non-UTF-8 console both mangle anything else


def test_the_tree_passes_the_release_gate() -> None:
    """A fresh unzip has no zip inside it, so gating only `sim-coach-*.zip` gated nothing."""
    from core.session import project_root
    from installer.release_check import check_tree, check_zip

    assert check_tree(project_root()) == []
    for path in sorted(project_root().glob("sim-coach-*.zip")):
        assert check_zip(path) == [], path.name


def test_the_prompt_launcher_is_not_a_cmd_builtin() -> None:
    """B1: `start.bat` typed at a cmd prompt is cmd's own START, so the prompt path needs a new name."""
    from core.session import project_root
    from installer.release_check import _required_for

    root = project_root()
    launcher = root / "simcoach.bat"
    assert launcher.is_file(), "simcoach.bat is what the README tells the driver to type"
    data = launcher.read_bytes()
    assert data.count(b"\n") == data.count(b"\r\n"), "bare LF: cmd cannot find its labels"
    assert data.endswith(b"\r\n"), "no final CRLF"
    assert b"start.bat" in data, "the new launcher must run the one batch file that does the work"
    assert "simcoach.bat" in _required_for("sim-coach-v0.1.29.zip")
    assert "simcoach.bat" not in _required_for("sim-coach-v0.1.28.zip"), \
        "an older zip is a historical artefact and cannot be changed"
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert "simcoach.bat" in readme
    assert "start.bat --replay" not in readme, "that command fails at a cmd prompt (B1)"


def test_the_dump_from_the_rig_decodes() -> None:
    """A real capture from the driver's machine (AMS2 1.6.9.8, paused in the pit, 24h layout)."""
    from core.session import project_root

    dump = project_root() / "fixtures" / "shm_dump_ams2_paused_in_pit.bin"
    if not dump.is_file():
        pytest.skip("rig dump not present")
    raw = dump.read_bytes()
    snapshots = [shm.parse(raw[i:i + shm.SIZE]) for i in range(0, len(raw) - shm.SIZE + 1, shm.SIZE)]
    assert len(snapshots) >= 10
    first = snapshots[0]
    assert first.version == 14
    assert first.track_location == "Nurburgring_2020"
    assert first.track_variation == "Nordschleife_2025_24hr"
    assert first.track_length_m == pytest.approx(25_389.48, abs=0.01)
    assert first.car_name.startswith("Formula HiTech")
    assert first.in_pit is True and first.game_state == 3
    assert first.values["air_temp_c"] == pytest.approx(9.85, abs=0.1)
    assert first.values["track_temp_c"] == pytest.approx(5.15, abs=0.1)
    assert first.values["abs_setting"] is None          # this car has no ABS; -1 must not leak
    assert first.compounds[0] == "Slick D (Soft)"
    # the writer's frame counter steps by two per update, and never reads odd on this capture
    sequences = [snap.sequence for snap in snapshots]
    assert all(seq % 2 == 0 for seq in sequences)
    assert sequences == sorted(sequences)
    assert set(b - a for a, b in zip(sequences, sequences[1:])) == {2}


# ---------------------------------------------------------------------------- Windows data path
def test_recover_is_byte_identical_to_the_recording(tmp_path: Path, short_track: SyntheticTrack) -> None:
    import gzip

    import ingest.recover as recover_mod

    src = write_session(tmp_path / "s", short_track, laps=1)
    before = gzip.decompress((src / "raw.csv.gz").read_bytes())
    recover_mod.recover(src)
    after = gzip.decompress((src / "raw.csv.gz").read_bytes())
    assert before == after, "recovery rewrote raw.csv.gz with different bytes"


def test_session_json_is_platform_independent(tmp_path: Path) -> None:
    from core.session import write_json_atomic

    path = tmp_path / "session.json"
    write_json_atomic(path, {"a": 1, "b": [1, 2]})
    data = path.read_bytes()
    assert data.count(b"\r\n") == 0, "session.json must not depend on the platform line separator"
    assert data.endswith(b"\n")


def test_a_transient_lock_does_not_lose_the_write(tmp_path: Path, monkeypatch) -> None:
    """Windows refuses os.replace while a handle holds the file (Explorer, Defender, our own reader)."""
    import os as _os

    import core.session as session_mod

    real_replace = _os.replace
    calls = {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise PermissionError(32, "The process cannot access the file")
        return real_replace(src, dst)

    monkeypatch.setattr(session_mod.os, "replace", flaky)
    path = tmp_path / "session.json"
    session_mod.write_json_atomic(path, {"laps": [1, 2, 3]})
    assert read_json(path)["laps"] == [1, 2, 3]
    assert calls["n"] == 3


# -------------------------------------------------------------- the frozen-frame and 71-column releases
def test_a_paused_game_writes_no_rows(tmp_path: Path) -> None:
    """AMS2 keeps bumping mSequenceNumber while paused and the data does not change; writing those
    frames produced a frozen 'lap' at the pit wall."""
    import time as _time

    from core.contract import ChannelMap, SourceStatus

    class PausingAdapter:
        source_id = "pausing"

        def __init__(self) -> None:
            self.n = 0
            self._status = SourceStatus(connected=True, game="AMS2", track="T", layout="L", car="C",
                                        car_class="K", track_length_m=25_389.0, sample_hz_measured=60.0)

        def open(self, cfg): pass
        def close(self): pass
        def read(self):
            if self.n >= 40:
                return []
            self.n += 1
            if self.n > 10:
                self._status.paused = True       # the driver pauses mid-session
            return [Frame(t_s=self.n / 60, lap=1,
                          values={"speed_kmh": 0.0, "lap_dist_m": 297.6, "gear": 0, "lap_valid": 0,
                                  "throttle": 0.0, "brake": 1.0, "steering": 0.0, "rpm": 0.0})]

        def status(self): return self._status
        def channels(self) -> ChannelMap: return {}
        def provenance(self): return {}

    from ingest.service import RecorderService

    service = RecorderService(PausingAdapter(), tmp_path)
    service.start()
    _time.sleep(1.0)
    service.stop()
    import csv as _csv
    import gzip as _gzip

    folders = [f for f in tmp_path.glob("*") if (f / "session.json").is_file()]
    assert folders, "nothing recorded before the pause"
    # the app records the record since G55: no text file and no stream, so the rows come from the lap
    from laps.columns import lap_files, load

    laps = lap_files(folders[0])
    assert laps, "no lap record"
    written = sum(load(path).rows for path in laps)
    assert 5 <= written <= 12, f"wrote {written} rows; the paused frames must not be recorded"


def test_recovery_keeps_the_conditions(tmp_path: Path, short_track: SyntheticTrack) -> None:
    import ingest.recover as recover_mod

    src = write_session(tmp_path / "s", short_track, laps=2,
                        conditions={"rain_density": 0.4, "track_temp_c": 7.0})
    before = [(lap["conditions"]["label"], lap["conditions"]["temp_band"])
              for lap in read_json(src / "session.json")["laps"]]
    recover_mod.recover(src)
    after = [(lap["conditions"]["label"], lap["conditions"]["temp_band"])
             for lap in read_json(src / "session.json")["laps"]]
    assert before == after == [("wet", "cold"), ("wet", "cold")]


def test_a_new_trailing_column_does_not_break_replay(tmp_path: Path, short_track: SyntheticTrack) -> None:
    """§2 allows columns to be added at the end; a reader must ignore what it does not know."""
    from core.csvio import GzipTextWriter, format_value
    from ingest.replay import ReplayAdapter

    src = write_session(tmp_path / "s", short_track, laps=1)
    columns, rows = read_raw(src / "raw.csv.gz")
    columns = list(columns) + ["future_channel"]
    writer = GzipTextWriter(src / "raw.csv.gz")
    import csv as _csv

    handle = _csv.writer(writer._text)
    handle.writerow(columns)
    for row in rows:
        handle.writerow([format_value(c, row.get(c)) for c in columns[:-1]] + ["7"])
    writer.close()

    adapter = ReplayAdapter()
    adapter.open(AdapterConfig(session_path=str(src), replay_speed=0))
    count = 0
    while True:
        batch = adapter.read()
        if not batch:
            break
        count += len(batch)
    assert count == len(rows)


def test_a_section_shorter_than_the_abs_fields_still_decodes() -> None:
    blob = bytes(shm.build_blob())[:20_640]      # past the tyre-zone arrays, short of ABS/TC
    snap = shm.parse(blob)
    assert snap.values["speed_kmh"] == pytest.approx(180.0)
    assert snap.values["abs_setting"] is None


# ---------------------------------------------------------------- condition labelling, audited
@pytest.mark.parametrize("rows,label", [
    ([{"speed_kmh": 100.0}], "unknown"),                       # no condition channels at all
    ([{"rain_density": 0.3}], "wet"),                          # rain present, snow absent
    ([{"snow_density": 0.5}], "snow"),                         # the mirror case
    ([{"rain_density": 0.0, "snow_density": 0.0}], "dry"),
    ([{"rain_density": 0.05}], "damp"),
    ([{"rain_density": 0.0}, {"rain_density": 0.5}], "mixed"),  # it changed mid-lap
])
def test_weather_labels(rows, label) -> None:
    from laps.conditions import summarise

    assert summarise(rows)["label"] == label


def test_best_lap_is_kept_per_condition_in_one_session(tmp_path: Path) -> None:
    """Two laps, two conditions, one session: a dry best must not be mixed with a wet one."""
    from core.session import summary as session_summary, write_json_atomic

    folder = tmp_path / "s"
    (folder / "laps").mkdir(parents=True)
    write_json_atomic(folder / "session.json", {
        "game": "AMS2", "track": "Nurburgring_2020", "layout": "Nordschleife_2025_24hr",
        "car": "Formula HiTech Gen1 Model3", "car_class": "F-Hitech_Gen1", "date_utc": "2026-01-01T00:00:00Z",
        "source": "native", "sample_hz": 60.0, "track_length_m": 25389.48, "format_version": 1,
        "laps": [
            {"number": 1, "time_s": 500.0, "sector_times_s": [], "valid": True, "type": "timed",
             "conditions": {"label": "dry", "temp_band": "cool", "track_temp_c": 18.0}},
            {"number": 2, "time_s": 560.0, "sector_times_s": [], "valid": True, "type": "timed",
             "conditions": {"label": "wet", "temp_band": "cold", "track_temp_c": 7.0}},
        ],
    })
    write_json_atomic(folder / "channels.json", {"channels": {}})
    (folder / "raw.csv.gz").write_bytes(b"")          # list_session_folders() looks for it
    entry = session_summary(folder)
    assert entry["best_lap_s"] == 500.0
    assert entry["best_by_condition"] == {"dry/cool": 500.0, "wet/cold": 560.0}
    assert entry["conditions"] == ["dry", "wet"]


def test_intake_handles_a_windows_zip(tmp_path: Path) -> None:
    """Windows' own zip stores `folder\\file`; Python would extract that as one file name."""
    import zipfile

    from ingest.intake import extract, find_sessions

    session = write_session(tmp_path / "src", SyntheticTrack("R", "G", 4_300.0, 3, corners=12,
                                                            corner_radius_m=20.0), laps=1)
    archive = tmp_path / "windows.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        for path in session.rglob("*"):
            if path.is_file():
                zipped.write(path, session.name + "\\\\" + str(path.relative_to(session)).replace("/", "\\\\"))
    root = extract(archive)
    found = find_sessions(root)
    assert [p.name for p in found] == [session.name]
    assert (found[0] / "laps" / "lap_001.csv").is_file()


def test_a_line_crossing_splits_a_lap_even_when_the_counter_stays() -> None:
    """Measured on the rig: AMS2 keeps mCurrentLap at 1 across the first crossing after the pit."""
    rows = [
        {"t_s": 0.0, "lap": 1, "lap_dist_m": 297.6, "lap_valid": 1},
        {"t_s": 200.0, "lap": 1, "lap_dist_m": 12_000.0, "lap_valid": 1},
        {"t_s": 462.4, "lap": 1, "lap_dist_m": 25_389.5, "lap_valid": 1},
        {"t_s": 462.4, "lap": 1, "lap_dist_m": 4.2, "lap_valid": 1},     # the crossing, counter unchanged
        {"t_s": 700.0, "lap": 1, "lap_dist_m": 12_000.0, "lap_valid": 1},
        {"t_s": 921.6, "lap": 1, "lap_dist_m": 25_389.0, "lap_valid": 1},
        # on this game the counter and the wrap arrive on the same row (measured on the rig)
        {"t_s": 921.6, "lap": 2, "lap_dist_m": 0.9, "lap_valid": 1},
        {"t_s": 1_200.0, "lap": 2, "lap_dist_m": 15_000.0, "lap_valid": 1},
    ]
    bounds = split_laps(rows, 25_389.48)
    assert len(bounds) == 3
    assert bounds[0].type == "out"
    assert bounds[1].time_s == pytest.approx(459.2, abs=0.1)


def test_metadata_is_adopted_from_the_game_after_the_session_opens(tmp_path: Path) -> None:
    from ingest.recorder import Recorder

    meta = SessionMeta(track="T", layout="L", car="C", car_class="K", date_utc="2026-01-01T00:00:00Z",
                       game="AMS2", source="native_ams2", sample_hz=3.76, track_length_m=0.0)
    recorder = Recorder(tmp_path, meta, {"channels": {}})
    recorder.add(Frame(t_s=0.0, values={"lap_dist_m": 297.6, "speed_kmh": 0.0, "lap_valid": 0}, lap=1))
    recorder.update_from_source(track_length_m=25_389.48, sample_hz=31.9)
    payload = read_json(recorder.folder.root / "session.json")
    assert payload["track_length_m"] == pytest.approx(25_389.48)
    assert payload["sample_hz"] == pytest.approx(31.9)
    recorder.close()


def test_the_adapter_does_not_timestamp_with_the_windows_tick_clock() -> None:
    """time.monotonic() on Windows is GetTickCount64: every t_s on a 15.625 ms lattice.

    The rig's recording proved it — all 52,800 values on that lattice, 140 consecutive pairs with
    dt = 0. perf_counter (QueryPerformanceCounter) is the clock that behaves like a clock.
    """
    from core.session import project_root

    source = (project_root() / "ingest" / "ams2" / "native.py").read_text(encoding="utf-8")
    code = [line.split("#", 1)[0] for line in source.splitlines()]
    assert not any("time.monotonic" in line for line in code), "the adapter uses the coarse clock"
    assert any("perf_counter" in line for line in code)


def test_sample_rate_is_a_mean_not_a_median(tmp_path: Path) -> None:
    """The rig's recording had a 31 ms median step but a 37.6 Hz mean rate."""
    from core.csvio import GzipTextWriter
    from ingest.intake import frame_facts

    folder = tmp_path / "s"
    folder.mkdir()
    steps = [0.016] * 400 + [0.0315] * 600
    times = [0.0]
    for step in steps:
        times.append(times[-1] + step)
    writer = GzipTextWriter(folder / "raw.csv.gz")
    writer.write("t_s,lap,speed_kmh\n")
    for i, value in enumerate(times):
        writer.write(f"{value:.6f},1,100.000000\n")
    writer.close()
    facts = frame_facts(folder)
    assert abs(facts["rate_hz"] - len(times) / times[-1]) < 0.2
    assert facts["rate_hz"] > 35, facts


# ---------------------------------------------------------------- the live page (driver's L1)
class _LiveAdapter:
    """A minimal source: N frames, optional pause, pauses between reads handled by the service."""

    source_id = "live"

    def __init__(self, frames, *, pause_after=None, pause_for=0.0):
        self._frames = list(frames)
        self._pause_after = pause_after
        self._pause_for = pause_for
        self._paused_until = None
        self._status = SourceStatus(connected=True, game="AMS2", track="T", layout="L", car="C",
                                    car_class="K", track_length_m=1000.0, sample_hz_measured=37.6)

    def open(self, cfg): pass
    def close(self): pass

    def read(self):
        import time as _t

        if self._pause_after is not None and len(self._frames) == self._pause_after:
            if self._paused_until is None:
                self._paused_until = _t.perf_counter() + self._pause_for
            if _t.perf_counter() < self._paused_until:
                self._status.paused = True
                return []
            self._status.paused = False
            self._pause_after = None
        batch, self._frames = self._frames[:1], self._frames[1:]
        return batch

    def status(self): return self._status
    def channels(self): return {"speed_kmh": True, "lap_dist_m": True}
    def provenance(self): return {}


def _live_frames(n, *, step_s=0.026, wrap_at=None):
    frames = []
    dist = 10.0
    for i in range(n):
        if wrap_at is not None and i == wrap_at:
            dist = 2.0
        frames.append(Frame(t_s=i * step_s, values={"speed_kmh": 100.0, "lap_dist_m": dist,
                                                    "gear": 3, "lap_valid": 1, "throttle": 1.0,
                                                    "brake": 0.0, "steering": 0.0, "rpm": 5000.0},
                            lap=1 + (i // wrap_at if wrap_at else 0)))
        dist += 20.0
    return frames


def test_the_live_state_shows_a_session_before_its_first_lap_file(tmp_path: Path) -> None:
    import time as _time

    from ingest.service import RecorderService

    service = RecorderService(_LiveAdapter(_live_frames(40)), tmp_path)
    service.start()
    _time.sleep(1.5)
    state = service.state()
    service.stop()
    assert state["recording"] is True
    live = state["live"]
    assert live["lap"] == 1
    assert live["lap_dist_m"] is not None
    assert live["lap_time_s"] is not None and live["lap_time_s"] > 0
    assert live["crossings"] == []          # no lap file yet, and the page still shows the session


def test_live_lap_time_counts_lost_frames_but_not_pauses() -> None:
    """The driver's fix subtracted every gap; a gap with no paused frame is time on track."""
    from ingest.live import LiveTracker

    tracker = LiveTracker()
    tracker.frame(0.0, {"lap_dist_m": 10.0, "speed_kmh": 100.0})
    tracker.frame(4.0, {"lap_dist_m": 400.0, "speed_kmh": 100.0})   # 4 s of lost frames
    assert tracker.snapshot()["lap_time_s"] == pytest.approx(4.0)

    tracker.paused_frame(5.0)                                        # the game pauses for 3 s
    tracker.poll(6.0, True)
    tracker.poll(8.0, False)
    tracker.frame(8.0, {"lap_dist_m": 500.0, "speed_kmh": 100.0})
    assert tracker.snapshot()["lap_time_s"] == pytest.approx(5.0)    # 8 s wall minus 3 s paused


def test_a_live_crossing_uses_the_same_boundary_as_the_file(tmp_path: Path) -> None:
    """The page must not invent its own lap boundary: one crossing -> one written lap."""
    import time as _time

    from ingest.service import RecorderService

    service = RecorderService(_LiveAdapter(_live_frames(80, wrap_at=40)), tmp_path)
    service.start()
    _time.sleep(2.0)
    crossings = service.state()["live"]["crossings"]
    service.stop()
    folders = [p for p in tmp_path.glob("*") if (p / "session.json").is_file()]
    assert folders, "nothing written"
    written = [lap for lap in read_json(folders[0] / "session.json")["laps"]]
    assert crossings and written, (crossings, written)
    # every crossing closed a lap in the file; the last lap may still be in progress at close
    assert [c["n"] for c in crossings] == [lap["number"] for lap in written[: len(crossings)]]
    assert [c["type"] for c in crossings] == [lap["type"] for lap in written[: len(crossings)]]


def test_a_jittering_sample_rate_does_not_rewrite_the_session_file_every_frame(tmp_path: Path) -> None:
    """Measured before the fix: 402 session.json writes (fsync + replace) for 400 frames."""
    from ingest.recorder import Recorder

    meta = SessionMeta(track="T", layout="L", car="C", car_class="K", date_utc="2026-01-01T00:00:00Z",
                       game="AMS2", source="x", sample_hz=3.76, track_length_m=0.0)
    recorder = Recorder(tmp_path, meta, {"channels": {}})
    writes = {"n": 0}
    real = recorder.folder.write_meta

    def counted():
        writes["n"] += 1
        return real()

    recorder.folder.write_meta = counted
    for i in range(400):
        recorder.update_from_source(track_length_m=None, sample_hz=37.6 + (i % 7) * 0.01)
        recorder.add(Frame(t_s=i / 37.6, values={"lap_dist_m": i * 10.0, "speed_kmh": 100.0,
                                                 "lap_valid": 1}, lap=1))
    recorder.close()
    assert writes["n"] <= 12, f"{writes['n']} session.json writes for 400 frames"


def test_recovery_rebuilds_the_length_and_the_channel_map(tmp_path: Path, short_track: SyntheticTrack) -> None:
    """The folder recovery exists for opened while paused: length 0.0 and 68 channels marked absent."""
    import ingest.recover as recover_mod

    src = write_session(tmp_path / "s", short_track, laps=1)
    meta = read_json(src / "session.json")
    meta["track_length_m"] = 0.0
    (src / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    (src / "channels.json").write_text(json.dumps({"channels": {name: False for name in CANONICAL_COLUMNS[1:]}}),
                                       encoding="utf-8")

    recover_mod.recover(src)
    after = read_json(src / "session.json")
    channels = read_json(src / "channels.json")["channels"]
    assert after["track_length_m"] == pytest.approx(4_300.0, rel=0.01)
    assert "track_length_inferred" in after["warnings"]
    assert sum(1 for present in channels.values() if present) > 30
    assert channels["speed_kmh"] is True


# ---------------------------------------------------------------- the signs, settled on the rig
def test_lateral_g_is_positive_to_the_left_like_the_rig_measured() -> None:
    """Wheel test: full LEFT is mUnfilteredSteering -0.98; yaw is positive left; C6 then fixed lat_g."""
    snap = shm.parse(bytes(shm.build_blob(local_acc=(3.0, 0.1, -2.0))))
    assert snap.values["lat_g"] == pytest.approx(3.0 / 9.81, rel=1e-6)
    assert snap.values["long_g"] == pytest.approx(2.0 / 9.81, rel=1e-6)
    # and the steering column needs no negation: the game already writes left-negative
    assert shm.parse(bytes(shm.build_blob(steering=-0.98))).values["steering"] == pytest.approx(-0.98)


def test_a_session_file_saved_with_a_bom_still_reads(tmp_path: Path) -> None:
    """Notepad and PowerShell 5 add a BOM; the driver is expected to edit session.json."""
    from core.session import read_json

    path = tmp_path / "session.json"
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"track": "X"}).encode("utf-8"))
    assert read_json(path)["track"] == "X"


def test_recovery_infers_the_sample_rate_from_the_rows(tmp_path: Path, short_track: SyntheticTrack) -> None:
    import ingest.recover as recover_mod

    src = write_session(tmp_path / "s", short_track, laps=1)
    meta = read_json(src / "session.json")
    meta["sample_hz"] = 3.76
    (src / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    recover_mod.recover(src)
    after = read_json(src / "session.json")
    assert after["sample_hz"] == pytest.approx(60.0, rel=0.05)
    assert "sample_hz_inferred" in after["warnings"]


def test_the_adapter_publishes_the_track_length(tmp_path: Path) -> None:
    """The decoder read mTrackLength and never told the status, so a live session stored 0.0 (R2)."""
    from ingest.ams2.native import AMS2Adapter

    adapter = AMS2Adapter()
    snap = shm.parse(bytes(shm.build_blob(track_length_m=25_389.48)))
    adapter._publish(snap, 0.0, snap.sequence)
    assert adapter.status().track_length_m == pytest.approx(25_389.48)


def test_a_final_fragment_is_an_in_lap_even_without_a_length(tmp_path: Path) -> None:
    """R1: a 25 s fragment after the last crossing was written as a completed timed lap."""
    from ingest.recorder import Recorder

    meta = SessionMeta(track="T", layout="L", car="C", car_class="K", date_utc="2026-01-01T00:00:00Z",
                       game="AMS2", source="native_ams2", sample_hz=37.6, track_length_m=0.0)
    recorder = Recorder(tmp_path, meta, {"channels": {}})
    for i in range(200):                      # a full lap's worth of distance, no length known
        recorder.add(Frame(t_s=i / 37.6, lap=1,
                           values={"lap_dist_m": i * 127.0, "speed_kmh": 200.0, "lap_valid": 1, "gear": 6}))
    for i in range(30):                       # then a fragment after the line
        recorder.add(Frame(t_s=200 / 37.6 + i / 37.6, lap=2,
                           values={"lap_dist_m": i * 30.0, "speed_kmh": 90.0, "lap_valid": 1, "gear": 3}))
    folder = recorder.close()
    laps = read_json(folder.root / "session.json")["laps"]
    assert laps[-1]["type"] == "in", laps


def test_the_session_carries_the_recorder_statistics(tmp_path: Path, short_track: SyntheticTrack) -> None:
    """Every session must answer "did the writer keep up?" from its own files."""
    src = write_session(tmp_path / "s", short_track, laps=1)
    stats = read_json(src / "session.json").get("recorder_stats")
    assert stats, "no recorder_stats in session.json"
    assert stats["rows"] > 100
    assert stats["producer_blocks"] >= 0 and stats["pending_high_water"] >= 0


def test_the_documented_crash_bound_is_the_real_one() -> None:
    """A SIGKILL trial lost 1,065 rows against a docstring that claimed 856; the flush was missing."""
    from ingest import recorder

    bound = recorder.MAX_PENDING_ROWS + recorder.BATCH_MAX + recorder.FLUSH_EVERY_ROWS
    doc = recorder.__doc__ or ""
    assert f"{bound:,}".replace(",", " ") in doc or str(bound) in doc.replace(" ", ""), doc[:400]
    assert recorder.BATCH_MAX <= recorder.MAX_PENDING_ROWS // 4, "a big batch is pure kill-loss window"


# ---------------------------------------------------------------- a session survives the window closing
def test_a_closed_session_has_no_marker(tmp_path: Path, short_track: SyntheticTrack) -> None:
    from ingest.lifecycle import OK, inspect, marker_path

    src = write_session(tmp_path / "s", short_track, laps=1)
    assert not marker_path(src).exists()
    assert inspect(src) == OK


def test_a_killed_session_is_repaired_on_the_next_start(tmp_path: Path, short_track: SyntheticTrack) -> None:
    """Closing the console sends CTRL_CLOSE_EVENT, which CPython never turns into a signal."""
    import json as _json

    from ingest.lifecycle import MARKER, OK, inspect, repair_at_start

    src = write_session(tmp_path / "s", short_track, laps=1)
    raw = src / "raw.csv.gz"
    raw.write_bytes(raw.read_bytes()[:-8])                 # the kill: no gzip trailer
    (src / MARKER).write_text(_json.dumps({"pid": 999_999, "opened": 0.0}), encoding="utf-8")
    meta = read_json(src / "session.json")
    meta["laps"] = []
    (src / "session.json").write_text(_json.dumps(meta), encoding="utf-8")
    import shutil
    shutil.rmtree(src / "laps")

    assert inspect(src) == "repair"
    repaired = repair_at_start(tmp_path / "s")
    assert repaired == [src.name]
    after = read_json(src / "session.json")
    assert after["laps"], "no laps rebuilt"
    assert not (src / MARKER).exists()
    assert read_raw(raw, strict=False)[1], "raw is unreadable"
    assert inspect(src) == OK


def test_a_session_still_being_recorded_is_left_alone(tmp_path: Path, short_track: SyntheticTrack) -> None:
    import json as _json
    import os as _os

    from ingest.lifecycle import MARKER, inspect

    src = write_session(tmp_path / "s", short_track, laps=1)
    (src / MARKER).write_text(_json.dumps({"pid": _os.getpid(), "opened": 0.0}), encoding="utf-8")
    assert inspect(src) == "recording"
    # rig fix L7: the same folder with an old raw.csv.gz is still a recording — a paused game stops
    # writing for minutes and the mtime proves nothing
    import os
    old_time = time.time() - 24 * 3600
    os.utime(src / "raw.csv.gz", (old_time, old_time))
    assert inspect(src) == "recording", "a live pid must win over an old mtime (L7)"


# ---------------------------------------------------------------- L2/L3 from the rig (FIX-LIST §A)
def test_pid_is_running_tells_the_truth_on_this_platform() -> None:
    import subprocess
    import sys

    from ingest.lifecycle import pid_is_running

    assert pid_is_running(os.getpid() if (os := __import__("os")) else 0) is True
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
    try:
        assert pid_is_running(child.pid) is True
    finally:
        child.terminate()
        child.wait(timeout=10)
    assert pid_is_running(child.pid) is False        # existed and exited
    assert pid_is_running(999_999) is False          # never existed
    assert pid_is_running(0) is False


def test_the_windows_branch_never_reaches_os_kill(monkeypatch) -> None:
    """On Windows os.kill(pid, 0) is CTRL_C_EVENT: it sends Ctrl+C to the process group."""
    import ingest.lifecycle as lifecycle

    called = {"os_kill": False, "win": False}

    def forbidden(*args, **kwargs):
        called["os_kill"] = True
        raise AssertionError("os.kill must not be used on Windows")

    def fake_win(pid):
        called["win"] = True
        return True

    monkeypatch.setattr(lifecycle.os, "name", "nt")
    monkeypatch.setattr(lifecycle, "_win_pid_is_running", fake_win)
    monkeypatch.setattr(lifecycle.os, "kill", forbidden)
    assert lifecycle.pid_is_running(1234) is True
    assert called == {"os_kill": False, "win": True}


def test_an_old_but_closed_session_is_not_rebuilt_every_start(tmp_path: Path, short_track: SyntheticTrack) -> None:
    """L3: with the stale rule, every finished session older than 180 s was rebuilt on every start."""
    import os as _os

    from ingest.lifecycle import inspect

    src = write_session(tmp_path / "s", short_track, laps=1)
    old = time.time() - 3600
    _os.utime(src / "raw.csv.gz", (old, old))
    assert inspect(src) == "ok"


def test_a_pause_inside_a_lap_does_not_lengthen_it() -> None:
    """The rig's lap 2 read 511.360 s against ~494.6 s on the driver's own screen: a 16.79 s pause."""
    from laps.split import classify

    rows = []
    t = 0.0
    for i in range(100):                       # 100 frames at 40 Hz, 200 km/h
        rows.append({"t_s": t, "lap_dist_m": i * 1.39, "speed_kmh": 200.0, "lap_valid": 1, "lap": 1})
        t += 0.025
    pause_start = t
    t += 16.79                                 # the game pauses; the car does not move
    rows.append({"t_s": t, "lap_dist_m": rows[-1]["lap_dist_m"], "speed_kmh": 200.0,
                 "lap_valid": 1, "lap": 1})
    for i in range(100):
        t += 0.025
        rows.append({"t_s": t, "lap_dist_m": rows[-1]["lap_dist_m"] + 1.39, "speed_kmh": 200.0,
                     "lap_valid": 1, "lap": 1})
    _, _, time_s = classify(rows, 100_000.0, is_first=False, is_final=False)
    # 200 frames of 25 ms of actual driving; the 16.79 s pause must not be in the lap time
    assert time_s == pytest.approx(199 * 0.025, abs=0.01), f"{time_s} still carries the pause"


# ---------------------------------------------------------------- A5, A6, A11b (the small items)
def test_replay_does_not_want_the_live_port() -> None:
    from core.serve import DEFAULT_PORT, REPLAY_PORT, _free_port

    assert REPLAY_PORT != DEFAULT_PORT
    assert _free_port(REPLAY_PORT) >= REPLAY_PORT


def test_the_live_state_carries_the_conditions() -> None:
    from ingest.live import LiveTracker

    tracker = LiveTracker()
    tracker.frame(0.0, {"lap_dist_m": 10.0, "speed_kmh": 200.0, "rain_density": 0.4,
                        "track_temp_c": 8.0, "air_temp_c": 7.0, "tyre_compound_code_fl": 2})
    snap = tracker.snapshot()
    assert snap["rain_density"] == 0.4
    assert snap["track_temp_c"] == 8.0
    assert snap["compound_code"] == 2


def test_each_lap_records_how_long_it_took_to_write(tmp_path: Path) -> None:
    """A11b: the queue's sizing has to be checkable on the rig, not inferred from here."""
    from ingest.recorder import Recorder

    meta = SessionMeta(track="T", layout="L", car="C", car_class="K", date_utc="2026-01-01T00:00:00Z",
                       game="AMS2", source="x", sample_hz=60.0, track_length_m=1000.0)
    recorder = Recorder(tmp_path, meta, {"channels": {}})
    for i in range(200):
        recorder.add(Frame(t_s=i / 60, values={"lap_dist_m": (i * 10.0) % 1000.0,
                                               "speed_kmh": 100.0, "lap_valid": 1}, lap=1 + i // 100))
    stats = read_json(recorder.close().root / "session.json")["recorder_stats"]
    assert stats["lap_write_ms"], stats
    assert max(stats["lap_write_ms"]) == stats["max_lap_write_ms"]


# ---------------------------------------------------------------- the SimHub bridge (v0.2)
def test_the_plugin_emits_what_the_receiver_accepts() -> None:
    """The C# cannot be compiled here, so the wire format is pinned by golden datagrams that mirror
    `SimCoachBridge.cs` byte for byte: same keys, same invariant-culture numbers, no spaces.

    Both builds in the field matter. v0.1.28 sends no `units` and SimHub's own numbers, so the
    receiver must normalise them; v0.1.29 says `"units":"canonical"` and sends the pause flags, so
    the receiver must **not** scale them a second time. Both end in the contract's units.
    """
    import json

    from ingest import simhub

    old_hello = json.dumps({"v": 1, "hello": {"game": "Automobilista2",
                                              "track": "Nurburgring_2020",
                                              "layout": "Nordschleife_2025_24hr", "car": "F-HIT G1",
                                              "car_class": "F-Hitech_Gen1", "hz": 60,
                                              "capabilities": {"speed_kmh": True, "brake": False}}},
                           separators=(",", ":")).encode()
    old_frame = json.dumps({"v": 1, "t": 1732_000_000_000, "lap": 3,
                            "s": {"speed_kmh": 214.37, "throttle": 62.5, "brake": 0, "gear": 6,
                                  "rpm": 7123.5, "max_rpm": 8200, "lap_dist_m": 12043.5,
                                  "x_m": 72.64, "y_m": -7.963, "z_m": 117.388, "lat_g": 9.81}},
                           separators=(",", ":")).encode()
    assert b'"s":{"speed_kmh":214.37' in old_frame, "the plugin writes numbers with an invariant point"

    adapter = simhub.SimHubAdapter(port=0)          # port 0: no socket needed to decode datagrams
    assert adapter._decode(old_hello, 0.0) is None   # a hello carries identity, not a frame
    parsed, frozen = adapter._decode(old_frame, 0.1)
    assert parsed is not None, "the receiver refused a datagram the v0.1.28 plugin produces"
    assert parsed.lap == 3 and frozen is False
    assert adapter.status().track == "Nurburgring_2020"
    # B2 and B4: the old build's raw SimHub numbers, normalised by the receiver
    assert adapter.status().game == "AMS2", "Automobilista2 must map to the native identity"
    assert parsed.values["throttle"] == pytest.approx(0.625)
    assert parsed.values["brake"] == pytest.approx(0.0)
    assert parsed.values["lat_g"] == pytest.approx(1.0, abs=1e-3)

    new_hello = json.dumps({"v": 1, "hello": {"game": "AMS2", "track": "Nurburgring_2020",
                                              "layout": "Nordschleife_2025_24hr", "car": "F-HIT G1",
                                              "car_class": "F-Hitech_Gen1", "hz": 60,
                                              "units": "canonical",
                                              "capabilities": {"speed_kmh": True}}},
                           separators=(",", ":")).encode()
    new_frame = json.dumps({"v": 1, "t": 1732_000_016_667, "paused": False, "in_menu": False, "lap": 3,
                            "s": {"speed_kmh": 214.37, "throttle": 0.625, "lat_g": 1.0, "gear": 6}},
                           separators=(",", ":")).encode()
    assert adapter._decode(new_hello, 0.2) is None
    canonical, frozen = adapter._decode(new_frame, 0.3)
    assert canonical is not None and frozen is False
    assert canonical.values["throttle"] == pytest.approx(0.625), "canonical values scaled twice"
    assert canonical.values["lat_g"] == pytest.approx(1.0)

    paused_frame = json.dumps({"v": 1, "t": 1732_000_033_334, "paused": True, "in_menu": False,
                               "s": {"speed_kmh": 214.37, "throttle": 0.625, "lat_g": 1.0,
                                     "gear": 6}},
                              separators=(",", ":")).encode()
    _, frozen = adapter._decode(paused_frame, 0.4)
    assert frozen is True, "B3: the pause flag must survive decoding"


def test_every_batch_file_the_readme_names_is_shipped_and_gated() -> None:
    """A release gate that lists five files cannot notice a README that names eight."""
    from core.session import project_root
    from installer.release_check import _required_for

    launchers = ("start.bat", "simcoach.bat", "check.bat", "dump.bat", "replay.bat", "recover.bat")
    readme = (project_root() / "README.md").read_text(encoding="utf-8")
    for name in launchers:
        assert (project_root() / name).is_file(), name
        assert name in readme, f"README does not name {name}"
        assert name in _required_for("sim-coach-v0.1.29.zip"), f"{name} is not gated"


def test_check_bat_says_what_is_wrong_with_the_wrong_folder(capsys) -> None:
    """The likeliest first mistake: a folder that is not a session dragged onto check.bat."""
    from ingest.check import main

    assert main(["/nonexistent-session-folder"]) == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err, "the driver gets a traceback instead of an answer"
    assert "session.json" in err


def test_the_csharp_gate_catches_what_a_compiler_will() -> None:
    """The tree gate checks bracket balance in .cs files, since nothing here has MSBuild."""
    from installer.release_check import check_csharp

    assert check_csharp('class A { void F() { string s = "}"; } }') == []
    assert check_csharp('class A { void F() { return; }') != [], "missing closing brace"
    assert check_csharp('class A { string s = "unterminated; }') != [], "string past its line"
    assert check_csharp("class A { void F() { })" + "\n}") != [], "unmatched close"


def test_the_plugin_speaks_the_unit_and_pause_protocol_the_receiver_expects() -> None:
    """B3-B6 on the C# side: the fields the receiver reads must actually be in the source."""
    from core.session import project_root

    code = (project_root() / "simhub" / "SimCoachBridge.cs").read_text(encoding="utf-8")
    # B4: canonical units at source, and the hello says so — else the receiver scales them twice
    assert '\\"units\\":\\"canonical\\"' in code, "hello must declare who converted"
    assert "value / 100.0" in code, "throttle/brake are 0-100 through SimHub"
    assert "value / -9.81" in code, "AccelerationSurge is m/s² and inverted"
    # B5: neutral and reverse are text
    assert 'folded == "N") return 0' in code and 'folded == "R") return -1' in code
    # B3: both frozen states ride on every frame
    assert '\\"paused\\":' in code and '\\"in_menu\\":' in code
    assert '"GamePaused"' in code and '"GameInMenu"' in code
    # B6: an unchanged snapshot is not sent
    assert "signature == _lastSignature" in code
    # the frame clock must be monotonic: UtcNow jumps with an NTP correction and that jump would be
    # recorded as time on track; milliseconds are too coarse (two updates in one ms share a `t`)
    assert "DateTime.UtcNow -" not in code, "the frame clock must be the Stopwatch, not wall time"
    assert "ElapsedMs()" in code and "_clock.ElapsedMilliseconds" not in code
    # §11 asks for six significant digits, not six decimals
    assert '.ToString("G6"' in code and '.ToString("0.######"' not in code
    # the session key is (game, track, layout, car): a hello resent on a game change only would let a
    # new track's first second land in the old session's file
    assert "identityKey != _helloIdentity" in code
    assert '\\"flags\\":' in code, "the hello must say whether GamePaused/GameInMenu resolved"
    # a broken socket must not look healthy
    assert "_sendFailures" in code and "catch (Exception ex)" in code
    # a hello with no game name is exactly what opened a session called "unknown"
    assert "string.IsNullOrEmpty(game)" in code
    # C3: the bridge can only mark a lap invalid if SimHub exposes a flag, and must not guess one
    assert '{ "lap_valid", new[] { "IsLapValid", "LapValid" } }' in code


def test_the_plugin_sources_use_invariant_numbers_and_no_silent_copy() -> None:
    from core.session import project_root

    root = project_root() / "simhub"
    code = (root / "SimCoachBridge.cs").read_text(encoding="utf-8")
    assert "CultureInfo.InvariantCulture" in code, "a German locale would write 214,37 and break JSON"
    assert "PostBuildEvent" not in code or "no post-build" in (root / "SimCoachBridge.csproj").read_text(encoding="utf-8")
    project = (root / "SimCoachBridge.csproj").read_text(encoding="utf-8")
    assert "PostBuildEvent" not in project, "a silent XCOPY into Program Files is not acceptable"
    build = (root / "build.bat").read_bytes()
    assert b"PostBuildEvent=" in build, "the build must neutralise SimHub's own post-build copy"
    assert build.count(b"\n") == build.count(b"\r\n"), "batch files need CRLF"
