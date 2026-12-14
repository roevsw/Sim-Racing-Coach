"""§16 N2 — the reader's own evidence, per accepted frame, in the lap file (R3).

What a gap in `t_s` means cannot be decided from `t_s` alone: a 33.3 ms hole is one writer update at
30 fps or one skipped read at 60 fps, and a 16.5 s hole is a pause or a game that froze. These tests
pin the three columns that settle it:

  seq_delta      writer updates between the previous written row and this one (1 = none missed)
  paused_frames  frames read and dropped because the sim was paused
  game_state     mGameState of this row

`seq_delta - 1 - paused_frames` is the number of writer updates the row never saw.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from core import contract as C
from core.contract import (CANONICAL_COLUMNS, EVIDENCE_COLUMNS, LAP_COLUMNS, RAW_ALL_COLUMNS,
                           AdapterConfig, Frame, SessionMeta, SourceStatus)
from core.csvio import read_csv, read_raw
from ingest.ams2.native import AMS2Adapter
from ingest.recorder import Recorder, write_laps_from_rows
from ingest.service import RecorderService
from ingest.synthetic import SyntheticTrack, simulate


# ------------------------------------------------------------------ the counter arithmetic
def test_writes_between_counts_writer_updates() -> None:
    # the counter advances by 2 per update: 2 apart is "the next frame, nothing missed"
    assert AMS2Adapter.writes_between(100, 102) == 1
    assert AMS2Adapter.writes_between(100, 108) == 4     # three updates were never read
    assert AMS2Adapter.writes_between(None, 108) is None  # no chain to measure against
    assert AMS2Adapter.writes_between(108, 100) is None   # section recreated: a lie, not a delta


# ------------------------------------------------------------------ the columns on disk
def _frame(row: dict) -> Frame:
    return Frame(t_s=row["t_s"],
                 values={k: v for k, v in row.items() if k not in ("t_s", "lap")},
                 lap=row.get("lap"))


def _frames(rows: list[dict]) -> list[Frame]:
    return [_frame(row) for row in rows]


def _meta() -> SessionMeta:
    return SessionMeta(track="Test Ring", layout="GP", car="C", car_class="K",
                       date_utc="2026-12-01T00:00:00Z", game="AMS2", source="native_ams2",
                       sample_hz=60.0, track_length_m=4_300.0)


def test_the_evidence_columns_are_written_to_the_raw_and_the_lap_file(tmp_path: Path) -> None:
    rows = simulate(SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=10, corner_radius_m=14.0),
                    laps=1)
    frames = _frames(rows)
    recorder = Recorder(tmp_path / "s", _meta(), {"channels": {}})
    for index, frame in enumerate(frames):
        # a real sequence with a deliberate five-update hole in the middle, one dropped pause
        evidence = {"seq": 200 + 2 * index, "seq_delta": 1, "paused_frames": 0, "game_state": 2}
        if index == 0:
            evidence["seq_delta"] = None      # the first row has no previous row to measure against
        if index == 1:
            evidence = {"seq": 210, "seq_delta": 5, "paused_frames": 2, "game_state": 2}
        recorder.add(frame, evidence=evidence)
    folder = recorder.close()

    raw_columns, raw_rows = read_raw(folder.root / "raw.csv.gz")
    assert raw_columns == list(RAW_ALL_COLUMNS)
    assert raw_rows[1]["seq"] == 210
    assert raw_rows[1]["seq_delta"] == 5
    assert raw_rows[1]["paused_frames"] == 2
    assert raw_rows[1]["game_state"] == 2
    # 5 updates, 1 became this row, 2 were read and dropped as paused: 2 were never read at all
    assert raw_rows[1]["seq_delta"] - 1 - raw_rows[1]["paused_frames"] == 2
    assert raw_rows[2]["seq_delta"] == 1 and raw_rows[2]["paused_frames"] == 0

    lap_columns, lap_rows = read_csv(folder.root / "laps" / "lap_001.csv")
    assert lap_columns == list(LAP_COLUMNS)
    assert lap_columns[: len(CANONICAL_COLUMNS)] == list(CANONICAL_COLUMNS)  # format v1 untouched
    assert lap_rows[1]["seq_delta"] == 5 and lap_rows[1]["game_state"] == 2
    assert lap_rows[0]["seq_delta"] is None  # the first row has no previous row to measure against


def test_the_evidence_is_written_as_integers_not_floats(tmp_path: Path) -> None:
    rows = simulate(SyntheticTrack("Test Ring", "GP", 4_300.0, 1, corners=8, corner_radius_m=14.0),
                    laps=1)
    recorder = Recorder(tmp_path / "s", _meta(), {"channels": {}})
    for index, frame in enumerate(_frames(rows[:3])):
        recorder.add(frame, evidence={"seq": 400 + 2 * index, "seq_delta": 1,
                                      "paused_frames": 0, "game_state": 2})
    folder = recorder.close()
    header, *body = (folder.root / "laps" / "lap_001.csv").read_text(
        encoding="utf-8").splitlines()
    index = header.split(",").index("game_state")
    assert body[1].split(",")[index] == "2"  # not "2.000000"


def test_a_source_without_a_counter_leaves_the_evidence_empty(tmp_path: Path) -> None:
    """Replay and synthetic have no mSequenceNumber: empty, never 0 (§3)."""
    rows = simulate(SyntheticTrack("Test Ring", "GP", 4_300.0, 1, corners=8, corner_radius_m=14.0),
                    laps=1)
    recorder = Recorder(tmp_path / "s", _meta(), {"channels": {}})
    for frame in _frames(rows):
        recorder.add(frame)
    folder = recorder.close()
    columns, rows_out = read_csv(folder.root / "laps" / "lap_001.csv")
    assert columns == list(LAP_COLUMNS)
    assert all(row["seq"] is None and row["seq_delta"] is None and row["game_state"] is None
               for row in rows_out)
    assert all(row["paused_frames"] is None for row in rows_out)


def test_recovery_keeps_the_evidence_columns(tmp_path: Path) -> None:
    rows = simulate(SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=10, corner_radius_m=14.0),
                    laps=1)
    recorder = Recorder(tmp_path / "s", _meta(), {"channels": {}})
    for index, frame in enumerate(_frames(rows)):
        recorder.add(frame, evidence={"seq": 2 * index, "seq_delta": 1, "paused_frames": 0,
                                      "game_state": 2})
    folder = recorder.close()
    columns, raw_rows = read_raw(folder.root / "raw.csv.gz")
    for path in (folder.root / "laps").glob("lap_*.csv"):
        path.unlink()
    write_laps_from_rows(folder.root, columns, raw_rows, 4_300.0)
    lap_columns, lap_rows = read_csv(folder.root / "laps" / "lap_001.csv")
    assert lap_columns == list(LAP_COLUMNS)
    assert lap_rows[3]["game_state"] == 2 and lap_rows[3]["seq_delta"] == 1


def test_an_older_lap_file_without_the_evidence_columns_is_still_valid() -> None:
    C.check_columns(C.CANONICAL_COLUMNS)          # a v0.1.23 folder: a prefix of today's order
    C.check_columns(C.RAW_COLUMNS, raw=True)
    C.check_columns(C.LAP_COLUMNS)
    C.check_columns(C.RAW_ALL_COLUMNS, raw=True)
    with pytest.raises(ValueError):               # but an undeclared column is still an error
        C.check_columns(list(C.CANONICAL_COLUMNS) + ["new_thing"])


# ------------------------------------------------------------------ the service fold
class _ScriptedGame:
    """A source that hands over a fixed script, one frame per poll, with its own evidence."""

    source_id = "native_ams2"

    def __init__(self, script: list[tuple[dict, dict, bool]]) -> None:
        self._script = list(script)
        self._paused = False
        self._evidence: list[dict] = []
        self._status = SourceStatus(connected=True, game="AMS2", track="Test Ring", layout="GP",
                                    car="C", car_class="K", track_length_m=4_300.0,
                                    sample_hz_measured=60.0)

    def open(self, cfg: AdapterConfig | None = None) -> None:
        return None

    def close(self) -> None:
        return None

    def read(self) -> list[Frame]:
        if not self._script:
            return []
        values, evidence, self._paused = self._script.pop(0)
        self._status.paused = self._paused
        self._evidence = [evidence]
        return [_frame(values)]

    def status(self) -> SourceStatus:
        return self._status

    def channels(self) -> dict[str, bool]:
        return {"lap_dist_m": True, "speed_kmh": True}

    def provenance(self) -> dict:
        return {"distance_source": "game"}

    def drain_evidence(self) -> list[dict]:
        out, self._evidence = self._evidence, []
        return out


def _value_frames(count: int, start: float = 0.0) -> list[dict]:
    return [{"t_s": start + 0.02 * i, "lap_dist_m": 10.0 + i, "speed_kmh": 100.0,
             "throttle": 1.0, "brake": 0.0, "steering": 0.0, "gear": 4, "rpm": 9000.0,
             "lap_valid": 1} for i in range(count)]


def test_the_service_folds_a_paused_frame_and_a_lost_frame_into_the_next_row(tmp_path: Path) -> None:
    values = _value_frames(7)
    script = [
        (values[0], {"seq": 100, "seq_delta": None, "game_state": 2}, False),  # first: no chain
        (values[1], {"seq": 102, "seq_delta": 1, "game_state": 2}, False),     # consecutive writes
        (values[2], {"seq": 104, "seq_delta": 1, "game_state": 5}, True),      # paused: dropped
        (values[3], {"seq": 106, "seq_delta": 1, "game_state": 2}, False),     # nothing missed
        (values[4], {"seq": 114, "seq_delta": 4, "game_state": 2}, False),     # three updates lost
        # LOCAL FIX L68: two plain rows more — fewer than `MIN_DRIVE_ROWS` rows leave no folder
        (values[5], {"seq": 116, "seq_delta": 1, "game_state": 2}, False),
        (values[6], {"seq": 118, "seq_delta": 1, "game_state": 2}, False),
    ]
    service = RecorderService(_ScriptedGame(script), tmp_path / "out", AdapterConfig())
    service.start()
    deadline = time.time() + 5.0
    while service.state()["frames_written"] < 6 and time.time() < deadline:
        time.sleep(0.02)
    time.sleep(0.05)
    service.stop()

    folders = list((tmp_path / "out").glob("*"))
    assert len(folders) == 1, [f.name for f in folders]
    # G55: the app writes one record per lap, so the evidence columns are read from the record
    from laps.columns import lap_files, load

    rows = [row for path in lap_files(folders[0]) for row in load(path).dict_rows()]
    assert len(rows) == 6, "the paused frame must not become a row"
    assert rows[0]["seq_delta"] is None and rows[0]["seq"] == 100
    assert (rows[1]["seq_delta"], rows[1]["paused_frames"]) == (1, 0)
    # the paused frame was read and dropped: it counts in paused_frames, not as a lost frame
    assert (rows[2]["seq_delta"], rows[2]["paused_frames"], rows[2]["game_state"]) == (2, 1, 2)
    assert rows[2]["seq_delta"] - 1 - rows[2]["paused_frames"] == 0
    # four updates between two written rows, none of them paused: three were never read
    assert rows[3]["seq_delta"] == 4 and rows[3]["paused_frames"] == 0
    assert rows[3]["seq_delta"] - 1 - rows[3]["paused_frames"] == 3
