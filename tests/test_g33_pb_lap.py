"""G33 (g) and (h) — the PB as a lap the Graphs and Lines tabs can draw.

`laps.pb` answers which lap is the all-time best; this module pins the second half of the
PB work: that the answer can be handed to a tab as **one more lap**, with its own measurements,
so that when the driver has decided where the PB is shown the page needs only to pass it in.

What has to be true for the data to be worth drawing:

* the PB's samples are **its own folder's**, read by the same code that measures the current laps
  (`analysis.charts.distance_series`, `lines`, `replay_times` all work on any folder and lap number
  — checked here, on the rig's own drives as well as on synthetic ones);
* its `delta_s` is on the **same clock** as the laps it is compared with — the current drive's
  reference — so the time-gap line is a gap and not two unrelated clocks (`the_pb_delta_…`
  recomputes it from the traces; the rig's Nürburgring pair gives a real −9.7 s);
* its line is drawn in the frame the driver hovers in, and a SimHub copy with no x/z is drawn from
  the native window of the same drive, with the folder it read named in the payload
  (`a_bridge_pb_with_no_xz…`, and the rig's Imola pair);
* the ghost replay gets one time per drawn point, so the dot is on the line;
* **nothing else moves**: the payloads a tab gets today are returned untouched, and a caller that
  passes no PB gets the identical object back — no page imports this module, so every page stays
  byte for byte what it was (`no_pb_returns_the_payload_it_was_given` and `no_page_renders_any_of_it`
  pin both halves).

The tests run on synthetic drives (a quick and a slow one, and a native/bridge pair of one drive)
and on the real drives in `.scratch/`, which are skipped with a reason when they are not on this
machine (`tests/real_drives.py`).
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import pytest
from real_drives import drive, needs, require

from analysis import charts, timeloss
from core import pb_overlay
from core import session as sessions
from core.contract import CANONICAL_COLUMNS, Frame, SessionMeta
from ingest.recorder import Recorder
from ingest.synthetic import G, SyntheticTrack, simulate
from laps import pb as pb_mod

REPO = Path(__file__).resolve().parents[1]
RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)

#: The rig's three drives G33 is measured against, wherever this machine keeps them.
MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")
IMOLA_NATIVE = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
NORDSCHLEIFE_1603 = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
NORDSCHLEIFE_1901 = drive("2026-11-29_1901_ams2_nurburgring-2020_formula-hitech-gen1-model3")


# --------------------------------------------------------------------------------------- fixtures
def _write(base: Path, track: SyntheticTrack, rows: list[dict], *, source: str,
           date_utc: str, no_positions: bool = False) -> Path:
    """One session folder from simulated rows; `no_positions` writes the empty x/z a bridge has (B7)."""
    meta = SessionMeta(track=track.name, layout=track.layout, car="F-HIT G1", car_class="F-HIT",
                       date_utc=date_utc, game="AMS2", source=source, sample_hz=20.0,
                       track_length_m=track.length_m)
    channels = {"game": "AMS2", "source": source, "sample_hz": 20.0,
                "distance_source": "synthetic",
                "channels": {name: True for name in CANONICAL_COLUMNS[1:]},
                "wheel_rps_unit": "rev_per_s_synthetic", "gravity_m_s2": G,
                "steering_sign_applied": 1, "note": "synthetic fixture"}
    recorder = Recorder(Path(base), meta, channels)
    for row in rows:
        values = {name: value for name, value in row.items() if name not in ("t_s", "lap")}
        if no_positions:
            values["x_m"] = None
            values["z_m"] = None
        recorder.add(Frame(t_s=row["t_s"], values=values, lap=row["lap"]))
    return recorder.close().root


def _drive_rows(v_max_kmh: float, laps: int = 2) -> list[dict]:
    """Rows of a drive at one speed profile — two profiles really do differ, lap for lap."""
    return simulate(RING, laps=laps, hz=20.0, v_max_kmh=v_max_kmh)


def _conditions(folder: Path, **conditions: object) -> Path:
    """Give every lap of a synthetic folder the conditions this test wants (the contract's key)."""
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    for lap in meta["laps"]:
        lap["conditions"] = dict(conditions)
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder


@pytest.fixture()
def pair(tmp_path):
    """Two drives of the same car and track 2 h apart: the older one's laps are ~1 s slower."""
    base = tmp_path / "sessions"
    base.mkdir()
    quick = _write(base, RING, _drive_rows(300.0), source="native_ams2",
                   date_utc="2026-12-01T12:00:00Z")
    slow = _write(base, RING, _drive_rows(240.0), source="native_ams2",
                  date_utc="2026-12-01T10:00:00Z")
    _conditions(quick, label="dry", temp_band="cold")
    _conditions(slow, label="dry", temp_band="cold")
    pb_mod.forget()
    timeloss.clear_caches()
    return base, slow, quick


@pytest.fixture()
def bridge(tmp_path):
    """One drive in two windows: the native one, and the bridge's copy — quicker, and with no x/z."""
    base = tmp_path / "sessions"
    base.mkdir()
    native = _write(base, RING, _drive_rows(295.0), source="native_ams2",
                    date_utc="2026-12-01T09:00:00Z")
    simhub = _write(base, RING, _drive_rows(305.0), source="simhub",
                    date_utc="2026-12-01T09:00:15Z", no_positions=True)
    _conditions(native, label="dry", temp_band="cold")
    _conditions(simhub, label="dry", temp_band="cold")
    pb_mod.forget()
    timeloss.clear_caches()
    return base, native, simhub


def _payloads(folder: Path, chosen: list[int]) -> dict:
    """What a tab builds for a drive today — the payloads the overlay is handed."""
    return {"report": None, "series": charts.distance_series(folder, chosen),
            "geometry": charts.lines(folder, chosen),
            "replay": charts.replay_times(folder, chosen)}


def _dumped(payload: dict) -> str:
    return json.dumps(payload, sort_keys=False)


def _lap(payload: dict, key: str = "laps") -> list[dict]:
    return payload.get(key) or []


# ------------------------------------------------------------------- (g) the PB on the distance axis
def test_the_pb_lap_is_one_more_lap_and_its_samples_are_its_own(pair) -> None:
    """The payload carries one more lap, flagged, labelled, measured in the PB's own folder.

    "distinguishable by a flag and a label its caller supplies": `pb` and `"PB, 1 Dec"`. The samples
    are pinned against `charts.distance_series()` itself for the PB's folder and lap — the very call
    the Graphs tab makes for a lap of the drive on screen, so the PB is measured, not copied from a
    report or rescaled.
    """
    base, slow, quick = pair
    best = pb_mod.personal_best(slow, folders=sessions.list_session_folders(base))
    assert best is not None and best.folder == quick
    payload = charts.distance_series(slow, [1, 2])
    out = pb_overlay.with_pb_series(payload, best, slow, label="PB, 1 Dec")
    assert len(_lap(payload)) == 2 and len(_lap(out)) == 3
    entry = _lap(out)[-1]
    assert entry["pb"] is True and entry["label"] == "PB, 1 Dec"
    assert entry["number"] == best.lap and entry["session_id"] == best.session_id
    assert entry["folder"] == str(quick) and entry["time_s"] == best.time_s
    assert entry["key"] == f"pb:{best.session_id}:{best.lap}"
    own = charts.distance_series(quick, [best.lap])["laps"][0]
    assert entry["distance_m"] == own["distance_m"], "the PB's distances are not its own"
    assert entry["channels"] == own["channels"], "the PB's channels are not its own"
    assert out["pb"]["session_id"] == best.session_id and out["pb"]["added"] is True


def test_the_pb_delta_is_measured_against_this_drives_reference(pair) -> None:
    """`delta_s` is `charts._delta()` against the drive on screen's reference — the same clock.

    Recomputed from the two traces at sampled distances (no second implementation: the numbers must
    be the ones `_delta` produces), and at the line it is the real gap between the two laps: the PB
    is ~1 s quicker, so the PB's clock is ~1 s ahead at the end of the lap and level at the start.
    """
    base, slow, quick = pair
    best = pb_mod.personal_best(slow, folders=sessions.list_session_folders(base))
    payload = charts.distance_series(slow, [1, 2])
    out = pb_overlay.with_pb_series(payload, best, slow)
    entry = _lap(out)[-1]
    assert len(entry["delta_s"]) == len(entry["distance_m"])
    reference = timeloss.load_chart_laps(slow, [payload["reference"]]).reference
    pb_trace = next(trace for trace in timeloss.load_chart_laps(quick, [best.lap]).traces
                    if trace.number == best.lap)
    for index in (0, len(entry["distance_m"]) // 2, len(entry["distance_m"]) - 1):
        distance = entry["distance_m"][index]
        expected = round(pb_trace.time_at(distance) - reference.time_at(distance), 3)
        assert entry["delta_s"][index] == expected, f"delta at {distance} m is not the gap"
    assert entry["delta_s"][0] == pytest.approx(0.0, abs=0.05), "the two drives do not start level"
    at_line = entry["delta_s"][-1]
    assert -2.0 < at_line < -0.2, f"the quicker PB is not ahead at the line: {at_line}"
    assert out["pb"]["delta_reference"] == payload["reference"]


def test_nothing_else_in_the_payload_moves(pair) -> None:
    """Every other key, and every lap already in it, is byte for byte what it was."""
    base, slow, quick = pair
    best = pb_mod.personal_best(slow, folders=sessions.list_session_folders(base))
    payload = charts.distance_series(slow, [1, 2])
    before = _dumped(payload)
    out = pb_overlay.with_pb_series(payload, best, slow, label="PB")
    assert _dumped(payload) == before, "the payload handed in was changed"
    assert _dumped(out["laps"][:-1]) == _dumped(payload["laps"]), "a lap already drawn moved"
    rest = {key: value for key, value in out.items() if key not in ("laps", "pb")}
    original = {key: value for key, value in payload.items() if key not in ("laps", "pb")}
    assert _dumped(rest) == _dumped(original), "a field of the payload moved with the PB"
    assert "pb" not in payload, "the payload gained the block without the caller's payload changing"


@pytest.mark.parametrize("name", ["series", "line", "replay"])
def test_no_pb_returns_the_payload_it_was_given(pair, name: str) -> None:
    """The promise that keeps every page byte-identical: no PB, the identical object back."""
    base, slow, quick = pair
    built = _payloads(slow, [1, 2])
    call = {"series": pb_overlay.with_pb_series, "line": pb_overlay.with_pb_line,
            "replay": pb_overlay.with_pb_replay}[name]
    payload = {"series": built["series"], "line": built["geometry"],
               "replay": built["replay"]}[name]
    before = _dumped(payload)
    out = call(payload, None, slow, label="PB")
    assert out is payload, "the payload was copied without a PB"
    assert _dumped(out) == before
    both = pb_overlay.with_pb(None, None, slow, series=built["series"],
                              geometry=built["geometry"], replay=built["replay"])
    assert both["series"] is built["series"] and both["geometry"] is built["geometry"]
    assert both["replay"] is built["replay"] and both["report"] is None


def test_a_pb_that_is_a_ticked_lap_is_not_drawn_twice(pair) -> None:
    """A PB driven in the drive on screen is already drawn when it is ticked: one line, one dot."""
    base, slow, quick = pair
    own_best = pb_mod.personal_best(quick, folders=sessions.list_session_folders(base))
    assert own_best is not None and own_best.folder == quick
    built = _payloads(quick, [own_best.lap])
    for name, payload in (("series", built["series"]), ("line", built["geometry"]),
                          ("replay", built["replay"])):
        out = {"series": pb_overlay.with_pb_series, "line": pb_overlay.with_pb_line,
               "replay": pb_overlay.with_pb_replay}[name](payload, own_best, quick)
        assert out is payload, f"{name} drew the ticked PB a second time"
    # …and the same lap number from *another* drive is a different lap, so it is added
    only_the_other = pb_mod.personal_best(slow, folders=[slow])
    assert only_the_other is not None and only_the_other.folder == slow
    assert only_the_other.lap == own_best.lap, "the fixture's two drives do not share a lap number"
    added = pb_overlay.with_pb_series(built["series"], only_the_other, quick)
    assert added is not built["series"], "a lap of another drive was taken for this drive's own"
    assert added["laps"][-1]["folder"] == str(slow)


# ------------------------------------------------------------------------- (h) the line and the dot
def test_the_line_is_the_pb_own_in_this_drives_frame(pair) -> None:
    """`x/z` come from `charts.lines()` on the PB's folder; `offset_m` from *this* drive's reference.

    The offset is measured by the same rule `charts.lines()` measures every other line with, pinned
    here to the centimetre: when the PB is a lap of the drive on screen, the overlay's offsets must
    be `charts.lines()`'s own, or the hover would read two different frames.
    """
    base, slow, quick = pair
    own_best = pb_mod.personal_best(quick, folders=sessions.list_session_folders(base))
    other_lap = next(number for number in (1, 2) if number != own_best.lap)
    geometry = charts.lines(quick, [other_lap])   # a lap of the drive, not the PB
    out = pb_overlay.with_pb_line(geometry, own_best, quick, label="PB")
    entry = _lap(out)[-1]
    reference_row = charts.lines(quick, [own_best.lap])["laps"][0]
    assert entry["x_m"] == reference_row["x_m"] and entry["z_m"] == reference_row["z_m"]
    assert entry["distance_m"] == reference_row["distance_m"]
    assert entry["offset_m"] == reference_row["offset_m"], \
        "the PB's offset is not in the frame `charts.lines()` already hovers in"
    assert entry["offset_from"] == str(quick)
    assert entry["label"] == "PB" and entry["pb"] is True
    # a PB from another drive is measured against this drive's line too, and stays plausible
    elsewhere = pb_mod.personal_best(slow, folders=list(sessions.list_session_folders(base)))
    cross = pb_overlay.with_pb_line(geometry, elsewhere, quick)["laps"][-1]
    assert cross["offset_from"] == str(quick)
    measured = [value for value in cross["offset_m"] if value is not None]
    assert measured and all(abs(value) < 100.0 for value in measured), \
        "a lateral offset of 100 m is a broken frame, not a line"


def test_the_ghost_replay_has_one_time_per_drawn_point(pair) -> None:
    """The replay's clock is `charts.replay_times()`'s, on the very points the line draws (G23)."""
    base, slow, quick = pair
    best = pb_mod.personal_best(slow, folders=sessions.list_session_folders(base))
    geometry = charts.lines(slow, [1])
    replay = charts.replay_times(slow, [1])
    line = pb_overlay.with_pb_line(geometry, best, slow)["laps"][-1]
    clocks = pb_overlay.with_pb_replay(replay, best, slow)["laps"][-1]
    assert len(clocks["t_s"]) == len(line["x_m"]), "the dot would walk a line of another length"
    own = charts.replay_times(quick, [best.lap])["laps"][0]["t_s"]
    assert clocks["t_s"] == own, "the clock is not the PB's own"
    assert all(later > earlier for earlier, later in zip(own, own[1:])), "the PB's clock goes back"
    assert clocks["pb"] is True and clocks["folder"] == str(quick)


def test_a_bridge_pb_with_no_xz_is_drawn_from_the_native_copy(bridge) -> None:
    """B7: the bridge records no positions, so the line (and its clock) come from the native window.

    G35 (a) changed which copy is the PB: the bridge's copy is quicker, but the drive has a native
    recording, so `personal_best` answers the **native** lap (the two windows timed one physical lap,
    and the native copy is the one that competes). The B7 case itself is still the overlay's: a PB
    answered from a recording with no x/z at all is drawn from the native copy, the payload says
    which folder it read, and the replay's clock is read from that same folder so the dot is on the
    drawn line. The samples on the distance axis stay the *bridge's* own, because that is the lap
    that was driven quickest.
    """
    base, native, simhub = bridge
    best = pb_mod.personal_best(simhub, folders=sessions.list_session_folders(base))
    assert best is not None and best.folder == native, \
        "the SimHub twin's clock became the PB of a drive that has a native copy (G35 (a))"
    assert best.source == "native_ams2"
    assert best.native_folder == native, "the native copy was not carried for Lines"
    # the PB as a bridge-only drive answers it: the same lap, read from the folder with no positions
    no_xz = pb_mod.PersonalBest(session_id=simhub.name, folder=simhub, lap=best.lap,
                                time_s=best.time_s, date_utc=best.date_utc,
                                conditions=dict(best.conditions), source="simhub",
                                native_folder=native)
    assert not any(row["x_m"] for row in csv.DictReader(
        open(sorted((simhub / "laps").glob("*.csv"))[0], encoding="utf-8"))), \
        "the fixture's bridge copy carries positions, so it does not test B7"
    geometry = charts.lines(simhub, [1])
    assert not any(value is not None for value in geometry["laps"][0]["x_m"])
    out = pb_overlay.with_pb_line(geometry, no_xz, simhub, label="PB, 1 Dec")
    entry = _lap(out)[-1]
    assert any(value is not None for value in entry["x_m"]), "no line was drawn from the native copy"
    assert entry["x_m"] == charts.lines(native, [no_xz.lap])["laps"][0]["x_m"]
    assert entry["folder"] == str(native), "the entry does not say which folder it was read from"
    assert out["pb"]["line_folder"] == str(native) and out["pb"]["from_native"] is True
    clocks = pb_overlay.with_pb_replay(charts.replay_times(simhub, [1]), no_xz, simhub,
                                       line_folder=native)["laps"][-1]
    assert clocks["folder"] == str(native) and len(clocks["t_s"]) == len(entry["x_m"])
    series = pb_overlay.with_pb_series(charts.distance_series(simhub, [1]), no_xz, simhub)
    own = charts.distance_series(simhub, [no_xz.lap])["laps"][0]
    assert series["laps"][-1]["channels"] == own["channels"], \
        "the bridge lap's own samples were replaced by the native copy's"


# ------------------------------------------------------------------- the flags, the report, the cache
def test_a_pb_in_other_conditions_says_so(pair) -> None:
    """`conditions="any"`: the payload says the PB was quicker in weather this drive never saw."""
    base, slow, quick = pair
    _conditions(quick, label="wet", temp_band="cold")
    pb_mod.forget()
    folders = sessions.list_session_folders(base)
    best = pb_mod.personal_best(slow, conditions="any", folders=folders)
    assert best is not None and best.folder == quick and best.same_conditions is False
    out = pb_overlay.with_pb_series(charts.distance_series(slow, [1]), best, slow, label="PB, wet")
    assert out["laps"][-1]["same_conditions"] is False
    assert out["pb"]["same_conditions"] is False and out["pb"]["condition_key"] == "wet/cold"


def test_the_report_gains_the_pb_and_no_row(pair) -> None:
    """The report payload is handed back with the PB's identity, and its tables untouched.

    A lap of another drive has no row in this drive's report — its corners are that drive's corners —
    so no row is added: what the report gains is `report["pb"]`, which is where a "vs all-time best"
    column reads the PB from. The report the page has cached is never mutated.
    """
    from analysis import report as report_mod

    base, slow, quick = pair
    best = pb_mod.personal_best(slow, folders=sessions.list_session_folders(base))
    report = report_mod.build_report(slow)
    built = _payloads(slow, [1])
    before = _dumped(report)
    out = pb_overlay.with_pb(report, best, slow, series=built["series"], geometry=built["geometry"],
                             replay=built["replay"], label="PB, 1 Dec")
    assert _dumped(report) == before and "pb" not in report
    assert out["report"]["pb"]["session_id"] == best.session_id
    assert out["report"]["pb"]["label"] == "PB, 1 Dec" and out["report"]["pb"]["added"] is True
    assert out["report"]["per_lap"] == report["per_lap"], "another drive's lap was put in the table"
    assert out["report"]["laps"] == report["laps"]
    assert len(out["series"]["laps"]) == 2 and len(out["geometry"]["laps"]) == 2
    assert len(out["replay"]["laps"]) == 2


def test_a_pb_lap_that_has_gone_from_disk_draws_nothing_and_says_why(pair) -> None:
    """A drive deleted between the answer and the render: nothing invented, and the reason in words."""
    base, slow, quick = pair
    best = pb_mod.personal_best(slow, folders=sessions.list_session_folders(base))
    series = charts.distance_series(slow, [1])
    (quick / "laps" / f"lap_{best.lap:03d}.csv").unlink()
    timeloss.clear_caches()
    out = pb_overlay.with_pb_series(series, best, slow)
    assert out["laps"] == series["laps"], "a lap that is gone was still added"
    assert out["pb"]["added"] is False and out["pb"]["reason"]
    geometry = charts.lines(slow, [1])
    line = pb_overlay.with_pb_line(geometry, best, slow)
    assert line["laps"] == geometry["laps"] and line["pb"]["added"] is False
    assert line["pb"]["reason"], "no sentence for why there is no line"


def test_a_bridge_lap_with_no_native_copy_has_no_line_and_says_why(bridge) -> None:
    """B7 with nothing to fall back on: no positions anywhere, so no line — and no invented one."""
    base, native, simhub = bridge
    geometry = charts.lines(simhub, [1])
    lonely = pb_mod.PersonalBest(session_id="x", folder=simhub, lap=1, time_s=92.0,
                                 date_utc="2026-12-01T09:00:15Z", conditions={}, source="simhub")
    out = pb_overlay.with_pb_line(geometry, lonely, simhub)
    assert out["laps"] == geometry["laps"], "a line was drawn from nothing"
    assert out["pb"]["added"] is False and "x/z" in out["pb"]["reason"]


def test_reading_the_other_drive_again_is_served_from_the_cache(pair, monkeypatch) -> None:
    """G15: the second render must not parse the PB's lap again (`timeloss` caches on the file)."""
    base, slow, quick = pair
    best = pb_mod.personal_best(slow, folders=sessions.list_session_folders(base))
    series = charts.distance_series(slow, [1])
    parses: list[str] = []
    original = timeloss.LapTrace.from_csv

    def counted(path, *args, **kwargs):
        parses.append(str(path))
        return original(path, *args, **kwargs)

    monkeypatch.setattr(timeloss.LapTrace, "from_csv", staticmethod(counted))
    pb_overlay.with_pb_series(series, best, slow)
    first = len(parses)
    pb_overlay.with_pb_series(series, best, slow)
    assert len(parses) == first, "the PB's lap was parsed again for a second render"
    monkeypatch.undo()
    assert first <= 3, f"one render parsed {first} laps — more than the PB's lap and its reference"


def test_no_page_renders_any_of_it(tmp_path) -> None:
    """No page imports the overlay, and the pages' payloads carry no `pb` — byte for byte as before."""
    from fastapi.testclient import TestClient

    from core import serve

    base = tmp_path / "sessions"
    base.mkdir()
    folder = _write(base, RING, _drive_rows(300.0), source="native_ams2",
                    date_utc="2026-12-01T12:00:00Z")
    previous_sessions, previous_service = serve.SESSIONS_DIR, serve._service
    serve.SESSIONS_DIR, serve._service = base, None
    serve._REPORT_CACHE.clear()
    try:
        client = TestClient(serve.app)
        pages = {tab: client.get(f"/session/{folder.name}?tab={tab}").text
                 for tab in ("report", "graphs", "lines", "session")}
    finally:
        serve.SESSIONS_DIR, serve._service = previous_sessions, previous_service
        serve._REPORT_CACHE.clear()
    for tab, page in pages.items():
        found = re.search(r"const (LINES|REPLAY|CHARTS) = (\{.*?\});</script>", page, re.S)
        if found:
            payload = json.loads(found.group(2))
            assert "pb" not in payload, f"the {tab} tab already carries a PB block"
            for lap in payload.get("laps") or []:
                assert "pb" not in lap, f"the {tab} tab already carries a flagged lap"
    assert "pb_overlay" not in (REPO / "core" / "serve.py").read_text(encoding="utf-8"), \
        "a page imports the overlay, so a page can render it before the driver has decided"


# ------------------------------------------------------------------------------- the rig's own drives
@needs(MONZA, "the 28-lap Monza drive")
def test_monza_the_pb_compared_with_itself_is_zero_all_the_way() -> None:
    """The rig's 28-lap Monza drive: the PB is its own best lap, so its delta is 0.000 everywhere.

    And its samples are its own: the entry equals `distance_series()`'s for that lap and folder, and
    the line's offsets are `lines()`'s own — the PB drawn against the drive it was set in.
    """
    monza = require(MONZA, "the 28-lap Monza drive")
    best = pb_mod.personal_best(monza, folders=[monza])
    assert best is not None and best.folder == monza
    chosen = [4, 5]
    series = charts.distance_series(monza, chosen)
    assert best.lap not in chosen, "the fixture ticks the PB lap, so nothing would be added"
    out = pb_overlay.with_pb_series(series, best, monza, label="PB, 29 Nov")
    entry = out["laps"][-1]
    assert len(out["laps"]) == len(series["laps"]) + 1
    own = charts.distance_series(monza, [best.lap])["laps"][0]
    assert entry["distance_m"] == own["distance_m"] and entry["channels"] == own["channels"]
    assert set(entry["delta_s"]) == {0.0}, "the PB's own lap is not level with itself"
    geometry = charts.lines(monza, chosen)
    line = pb_overlay.with_pb_line(geometry, best, monza)["laps"][-1]
    reference_row = charts.lines(monza, [best.lap])["laps"][0]
    assert line["offset_m"] == reference_row["offset_m"]
    clocks = pb_overlay.with_pb_replay(charts.replay_times(monza, chosen), best, monza)["laps"][-1]
    assert len(clocks["t_s"]) == len(line["x_m"])
    # the one call a page makes: the three payloads grow together, and the report only gains the block
    all_of = pb_overlay.with_pb(None, best, monza, series=series, geometry=geometry,
                                replay=charts.replay_times(monza, chosen), label="PB, 29 Nov")
    assert len(all_of["series"]["laps"]) == len(series["laps"]) + 1
    assert len(all_of["geometry"]["laps"]) == len(geometry["laps"]) + 1
    assert len(all_of["replay"]["laps"]) == len(chosen) + 1
    assert all_of["report"] is None


@needs(NORDSCHLEIFE_1901, "the 19:01 Nordschleife drive")
@needs(NORDSCHLEIFE_1603, "the 16:03 Nordschleife drive")
def test_the_nurburgring_pb_from_another_drive_shows_the_real_gap() -> None:
    """The rig's 19:01 drive against the 16:03 one: 452.920 s against 462.616 s is −9.7 s at the line.

    Two different laps, so the delta is a real gap and not a reflection of the same lap: 462.616 s is
    the quickest lap the 19:01 window recorded and 452.920 s is the 16:03 lap that beat it, and the
    driver's `conditions="any"` opt-in is what lets the earlier drive's lap be the PB at all.

    G53 (B), rig 2026-12-06: **whose weather** the answer compares is the record's. The 19:01 window
    is a SimHub recording of the same afternoon as the native 16:03 folder (on the rig `drive_pair`
    pairs native laps 12–16 with SimHub 2–6), and `record_answers` puts the native window's
    conditions — `dry/cold`, air 7.5–9.9 °C, track 5.15 °C, no rain — on the laps the pairing
    matched, while a lap it did not match keeps the copy's own `unknown`. So with the native beside
    the copy, the PB (dry/cold) is in the drive's own weather, `same_conditions` is True and the
    header has nothing to add: the test said False while the copy answered from its own window alone.
    The development checkout's 16:03 copy came through a zip — its save times are not a clock and its laps are
    not the rig's — so the pairing is refused here, nothing states the copy's weather, and
    `same_conditions` is False with "conditions unknown" beside it. Both branches are the one rule,
    and the branch is `laps.pb.record_copy`'s: the question the merge itself asks.
    """
    current = require(NORDSCHLEIFE_1901, "the 19:01 Nordschleife drive")
    earlier = require(NORDSCHLEIFE_1603, "the 16:03 Nordschleife drive")
    folders = [earlier, current]
    pb_mod.forget()
    best = pb_mod.personal_best(current, conditions="any", folders=folders)
    assert best is not None and best.folder == earlier, "the earlier, quicker drive is not the PB"
    if pb_mod.record_copy(current, folders=sessions.list_session_folders(current.parent)) is None:
        assert best.same_conditions is False
        assert best.conditions_note == "conditions unknown", best.conditions_note
    else:
        # the native window of this drive is on disk beside the copy, so the weather the PB is
        # offered to is the weather it states — and the PB was driven in it
        assert pb_mod.condition_key(best.conditions) == "dry/cold", best.conditions
        assert best.same_conditions is True
        assert best.conditions_note == "", best.conditions_note
    chosen = [3]
    series = charts.distance_series(current, chosen)
    out = pb_overlay.with_pb_series(series, best, current, label="PB, 29 Nov")
    entry = out["laps"][-1]
    assert len(out["laps"]) == 2 and entry["same_conditions"] is best.same_conditions
    assert entry["number"] == best.lap and entry["folder"] == str(earlier)
    own = charts.distance_series(earlier, [best.lap])["laps"][0]
    assert entry["channels"] == own["channels"], "the PB's channels are not its own drive's"
    rest = {key: value for key, value in out.items() if key not in ("laps", "pb")}
    original = {key: value for key, value in series.items() if key not in ("laps", "pb")}
    assert json.dumps(rest) == json.dumps(original), "a field of the current drive's payload moved"
    assert json.dumps(out["laps"][:-1]) == json.dumps(series["laps"])
    at_line = entry["delta_s"][-1]
    reference = timeloss.load_chart_laps(current, [series["reference"]]).reference
    expected = round(best.time_s - reference.lap_time_s, 1)
    assert at_line == pytest.approx(expected, abs=0.1), \
        f"the gap at the line ({at_line}) is not the PB's time less the reference's ({expected})"


@needs(IMOLA_SIMHUB, "the Imola SimHub drive")
@needs(IMOLA_NATIVE, "the Imola native drive")
def test_the_rig_pairs_pb_is_drawable_whichever_window_holds_it() -> None:
    """The rig's Imola pair, on the real folders: whichever window the answer comes from, a line.

    Which window is the PB is `laps.pb`'s business, and it moved: with the foundation at 0fecc73 the
    bridge copy was the PB of the bridge drive (its condition key is `unknown`, so the native lap was
    not in the default pool) and only `native_folder` could give it a line; once `unknown` became a
    wildcard (37abc31) the native lap — 0.003 s quicker — is the answer, and it carries its own x/z.
    The rule is the same in both: a PB with no positions of its own is drawn from `native_folder` and
    the payload names the folder it read, and a PB with positions is drawn from its own folder. Either
    way a line comes out and the folder it came from is stated.
    """
    simhub = require(IMOLA_SIMHUB, "the Imola SimHub drive")
    native = require(IMOLA_NATIVE, "the Imola native drive")
    pb_mod.forget()
    best = pb_mod.personal_best(simhub, folders=[simhub, native])
    assert best is not None
    geometry = charts.lines(simhub, [4])
    out = pb_overlay.with_pb_line(geometry, best, simhub, label="PB, 30 Nov")
    entry = out["laps"][-1]
    assert any(value is not None for value in entry["x_m"]), "the pair's PB has no drawable line"
    if best.source == "simhub":
        assert best.native_folder == native, "the native copy was not carried for Lines"
        assert out["pb"]["line_folder"] == str(native) and out["pb"]["from_native"] is True
        assert entry["folder"] == str(native)
    else:
        assert best.folder == native, "the pair's PB is the bridge copy but not marked as one"
        assert out["pb"]["line_folder"] == str(native) and out["pb"]["from_native"] is False
        assert entry["folder"] == str(native)
    assert entry["offset_m"] == [None] * len(entry["offset_m"]), \
        "a bridge drive has no reference line, so it has no offset to be measured from"
