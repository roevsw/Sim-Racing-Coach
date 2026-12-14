"""G38 — a shift is a step, not a drop to neutral.

The driver asked whether a real neutral was there. AMS2 writes gear 0 for a moment at almost every
shift (19:55 drive: 118 of 124 shifts on lap 4, 122 of 130 on lap 6, 54–884 ms, median ~170 ms), and
Graphs draws one point every few dozen metres, so a 0.17 s blip is either a 40–50 m drop to zero or
nothing at all depending on where the decimation lands — and which shifts drop changes with the zoom.

What is pinned here, in the order the item asks for it:

* **the rule, in one place** (`analysis/gears.py`): a gear-0 run at most `SHIFT_CUT_S` long is the
  shift cut whatever the clutch did; a longer one is still the cut when the clutch was pressed and it
  lasts at most `SHIFT_HELD_S`; everything else is a real neutral, and a neutral the car stood still
  through is a standstill and not marked;
* **(i) a 150 ms blip with the clutch in** is a clean 4 → 5 step: no zero anywhere in the cleaned
  channel, and no neutral reported;
* **(ii) an 850 ms neutral with the clutch out** is one real neutral, named with its duration and its
  place — the hover box's own sentence, `neutral 0.85 s at 878 m`;
* **(iii) a 400 ms gear 0 with the clutch out** is a real neutral too: long is not the only test, the
  pedal is the other half;
* **(iv) the zoom** — the mark's datum is the distance, so the same lap drawn in two windows marks the
  neutral at the same metre and at two different pixels (checked as JavaScript through `quickjs`, the
  way `tests/test_tabs.py` checks the axis arithmetic);
* **the Graphs payload** carries the cleaned channel and the marks, and `charts.distance_series()`'s
  own payload — the one `tests/test_g5c_charts.py` pins byte for byte against v0.3.4 — is untouched
  and is not mutated in place;
* **the findings** (`analysis.crash._modal_gear`, the G2 "in neutral through the braking zone") take
  the mode of the *cleaned* channel, so a stretch peppered with shift cuts is not called a neutral,
  while a long run of gear 0 still is — and on the crash drive that is the 24 s neutral at Kallenhard;
* **the real drives**: on the 28-lap Monza drive and on the 11:34 drive's best lap the drawn gear
  channel drops to zero dozens of times before the rule and at most once after, and every zero that is
  left is inside a reported neutral.

The three synthetic cases (i)–(iii) and the finding fixtures are hand-written rows, so they run on a
machine with no recordings at all.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest
from real_drives import drive, needs

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from analysis import charts, crash, gears                     # noqa: E402
from analysis.mistakes import lap_from_rows                   # noqa: E402
from core.contract import CANONICAL_COLUMNS                   # noqa: E402
from core.csvio import write_csv                              # noqa: E402

MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")
CRASH = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
CLEAN = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")

needs_monza = needs(MONZA, "the 2026-11-29 21:40 Monza drive")
needs_crash = needs(CRASH, "the 2026-11-29 16:03 crash drive")
needs_clean = needs(CLEAN, "the 2026-11-29 11:34 recording")

#: One row every 30th of a second, 2 m apiece at 60 m/s — the recording's own shape.
DT_S = 1.0 / 30.0
STEP_M = 2.0
SPEED_MPS = 60.0


# ------------------------------------------------------------------------------------------------
# A synthetic lap, then the three cases the item names
# ------------------------------------------------------------------------------------------------


def _rows(*, blip: tuple[float, float, float] | None = None,
          neutral: tuple[float, float, float] | None = None,
          length_m: float = 1000.0) -> list[dict]:
    """Straight-line rows at a constant 60 m/s with one shift blip and one neutral to place.

    Each of `blip`/`neutral` is `(from_m, seconds, clutch)`: the gear reads 0 for that many seconds
    from that distance, with that clutch reading for the whole of it.  Elsewhere the car is in 4th
    before the earlier event and in 5th after it, and the clutch reads 0.
    """
    rows: list[dict] = []
    events = [event for event in (blip, neutral) if event]
    for index in range(int(length_m / STEP_M) + 1):
        distance = index * STEP_M
        gear, clutch = 4, 0.0
        for start_m, seconds, pedal in events:
            if start_m <= distance < start_m + SPEED_MPS * seconds:
                gear, clutch = 0, float(pedal)
            elif distance >= start_m + SPEED_MPS * seconds:
                gear = 5
        rows.append({"t_s": index * DT_S, "lap_dist_m": distance, "x_m": distance, "y_m": 0.0,
                     "z_m": 0.0, "speed_kmh": SPEED_MPS * 3.6, "throttle": 1.0, "brake": 0.0,
                     "clutch": clutch, "steering": 0.0, "gear": gear, "rpm": 9000,
                     "max_rpm": 12000, "lat_g": 0.0, "long_g": 0.0, "lap_valid": 1})
    return rows


def _columns(rows: list[dict]) -> tuple[list, list, list, list]:
    return ([row["t_s"] for row in rows], [row["lap_dist_m"] for row in rows],
            [row["gear"] for row in rows], [row["clutch"] for row in rows])


def test_a_150_ms_blip_with_the_clutch_in_is_a_clean_step_not_a_neutral() -> None:
    """(i) The rig's own defect: 4 → 0 → 5 read as a drop to neutral instead of a step."""
    rows = _rows(blip=(400.0, 0.15, 1.0))
    t, d, gear, clutch = _columns(rows)
    found = gears.runs(t, d, gear, clutch)
    assert [run.kind for run in found] == [gears.SHIFT]
    assert (found[0].before, found[0].after) == (4, 5)
    cleaned = gears.clean(t, d, gear, clutch)
    assert 0 not in cleaned, "the shift cut is still drawn as a drop to neutral"
    at_blip = [value for value, distance in zip(cleaned, d) if 400.0 <= distance < 410.0]
    assert set(at_blip) == {4}, "the blip must read the gear the car was in, not the one after"
    assert gears.neutrals_of(found) == [], "a shift cut is not a neutral"
    steps = [(before, after) for before, after in zip(cleaned, cleaned[1:]) if before != after]
    assert steps == [(4, 5)], f"not one clean step: {steps}"


def test_an_850_ms_neutral_with_the_clutch_out_is_one_marked_neutral() -> None:
    """(ii) A real neutral keeps its zeros and is named with its duration and its place."""
    rows = _rows(neutral=(878.0, 0.85, 0.0))
    t, d, gear, clutch = _columns(rows)
    found = gears.runs(t, d, gear, clutch)
    assert [run.kind for run in found] == [gears.NEUTRAL]
    marks = gears.neutrals_of(found)
    assert len(marks) == 1, marks
    assert re.fullmatch(r"neutral 0\.\d\d s at 878 m", marks[0]["label"]), marks[0]["label"]
    assert marks[0]["label"] == f"neutral {marks[0]['duration_s']:.2f} s at 878 m"
    assert marks[0]["at_m"] == pytest.approx(878.0, abs=STEP_M)
    assert marks[0]["duration_s"] == pytest.approx(0.85, abs=2 * DT_S)
    cleaned = gears.clean(t, d, gear, clutch)
    inside = [value for value, distance in zip(cleaned, d) if 880.0 <= distance <= 920.0]
    assert inside and set(inside) == {0}, "a real neutral must keep reading zero"
    # the hover box's own sentence, to the character: 850 ms at 879 m is the item's example
    run = gears.GearZero(start=0, end=1, from_m=879.0, to_m=930.0, duration_s=0.85,
                         moved_m=51.0, before=4, after=5, clutch_in=False, kind=gears.NEUTRAL)
    assert gears.neutral_label(run) == "neutral 0.85 s at 879 m"


def test_a_400_ms_gear_zero_with_the_clutch_out_is_a_real_neutral() -> None:
    """(iii) A run with the pedal up is a neutral too — the pedal is the other half of the rule."""
    rows = _rows(neutral=(400.0, 0.40, 0.0))
    t, d, gear, clutch = _columns(rows)
    assert [run.kind for run in gears.runs(t, d, gear, clutch)] == [gears.NEUTRAL]
    assert len(gears.neutrals_of(gears.runs(t, d, gear, clutch))) == 1
    # …and the same 400 ms with the clutch in is part of the shift, not a neutral
    rows = _rows(neutral=(400.0, 0.40, 1.0))
    assert [run.kind for run in gears.runs(*_columns(rows))] == [gears.SHIFT]


def test_a_shift_blip_without_the_clutch_is_still_a_step() -> None:
    """The cut does not need the pedal: a paddle shift is 60 ms of gear 0 with the clutch out."""
    rows = _rows(blip=(400.0, 0.06, 0.0))
    t, d, gear, clutch = _columns(rows)
    assert [run.kind for run in gears.runs(t, d, gear, clutch)] == [gears.SHIFT]
    assert 0 not in gears.clean(t, d, gear, clutch)


def test_a_standstill_in_neutral_is_not_marked_as_a_neutral() -> None:
    """The car stopped and out of gear is a standstill: not a place the lap was driven through."""
    t = [0.0, 1.0, 2.0, 7.0, 8.0]
    gear = [3, 0, 0, 0, 3]
    clutch = [0.0, 0.0, 0.0, 0.0, 0.0]
    stopped = [100.0, 104.0, 105.0, 105.0, 106.0]
    found = gears.runs(t, stopped, gear, clutch)
    assert [run.kind for run in found] == [gears.STANDSTILL]
    assert gears.neutrals_of(found) == []
    # the same 5 s of gear 0 while the car is rolling *is* a neutral
    found = gears.runs(t, [100.0, 104.0, 180.0, 260.0, 264.0], gear, clutch)
    assert [run.kind for run in found] == [gears.NEUTRAL]
    assert gears.neutrals_of(found)[0]["label"] == "neutral 6.00 s at 104 m"


# ------------------------------------------------------------------------------------------------
# (iv) the zoom: the mark is a distance, not a pixel
# ------------------------------------------------------------------------------------------------


def _script_block(marker: str, until: str) -> str:
    from core import serve_tabs

    script = serve_tabs._script({"charts": [], "from_m": 0.0, "to_m": 1.0, "laps": [], "corners": []})
    assert marker in script and until in script, f"the page lost {marker!r}"
    return script[script.index(marker):script.index(until)]


def test_the_same_lap_marks_its_neutral_at_the_same_distance_at_two_zooms() -> None:
    """(iv) The gear chart's mark is drawn from the recording's metre, so zoom cannot move it."""
    quickjs = pytest.importorskip("quickjs")
    ctx = quickjs.Context()
    ctx.eval("var state = {from: 0, to: 1000};")
    ctx.eval(_script_block("function xOf(", "function drawChart("))
    ctx.eval(_script_block("function visible(", "// G38: a real neutral is a place"))
    ctx.eval(_script_block("// G38: a real neutral is a place", "function seriesFor("))
    ctx.eval("var lap = {neutrals: [{at_m: 879.0, from_m: 879.0, to_m: 950.0,"
             " duration_s: 0.85, label: 'neutral 0.85 s at 879 m'}]};")
    probe = ("JSON.stringify(neutralMarks(lap).map(function (m) "
             "{ return [m.d, Math.round(xOf(m.d, 980, 8) * 1000) / 1000]; }))")
    wide = json.loads(ctx.eval(probe))
    ctx.eval("state.from = 840; state.to = 960;")
    close = json.loads(ctx.eval(probe))
    assert wide[0][0] == close[0][0] == 879.0, "the neutral moved with the zoom"
    assert wide[0][1] != close[0][1], "the mark has to move on screen when the window does"
    assert ctx.eval("neutralAt(lap, 900).label") == "neutral 0.85 s at 879 m"
    assert ctx.eval("neutralAt(lap, 100)") is None
    ctx.eval("state.from = 0; state.to = 100;")
    assert json.loads(ctx.eval(
        "JSON.stringify(neutralMarks(lap).filter(function (m) { return visible(m.d); }))")) == []


# ------------------------------------------------------------------------------------------------
# The Graphs payload: the cleaning happens between the measurement and the page
# ------------------------------------------------------------------------------------------------


def _session(base: Path) -> Path:
    """Two laps: one with a shift blip and a real neutral, one plain — enough for a Graphs page."""
    folder = base / "sessions" / "2026-01-01_1200_ams2_test-ring_formula"
    (folder / "laps").mkdir(parents=True)
    write_csv(folder / "laps" / "lap_001.csv", CANONICAL_COLUMNS,
              _rows(blip=(400.0, 0.15, 1.0), neutral=(600.0, 0.85, 0.0)))
    write_csv(folder / "laps" / "lap_002.csv", CANONICAL_COLUMNS, _rows())
    meta = {"game": "AMS2", "track": "Test Ring", "layout": "GP", "car": "C", "car_class": "K",
            "date_utc": "2026-01-01T12:00:00Z", "source": "synthetic", "sample_hz": 30.0,
            "track_length_m": 1000.0, "format_version": 1,
            "laps": [{"number": 1, "type": "timed", "valid": True, "time_s": 16.7,
                      "sector_times_s": []},
                     {"number": 2, "type": "timed", "valid": True, "time_s": 16.7,
                      "sector_times_s": []}]}
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder


def _graphs_payload(folder: Path, monkeypatch) -> dict:
    """The `DATA` the Graphs tab really serves for this folder."""
    from fastapi.testclient import TestClient

    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", folder.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    page = TestClient(serve.app).get(f"/session/{folder.name}?tab=graphs&laps=1,2")
    assert page.status_code == 200, page.status_code
    match = re.search(r"const DATA = (\{.*?\});", page.text, re.S)
    assert match, "the Graphs page carries no DATA payload"
    return json.loads(match.group(1))


def test_the_graphs_payload_draws_the_shift_as_a_step_and_names_the_neutral(tmp_path,
                                                                          monkeypatch) -> None:
    payload = _graphs_payload(_session(tmp_path), monkeypatch)
    lap = next(entry for entry in payload["laps"] if entry["number"] == 1)
    drawn = lap["channels"]["gear"]
    around_the_shift = [value for value, distance in zip(drawn, lap["distance_m"])
                        if value is not None and 395.0 <= distance <= 420.0]
    assert around_the_shift and 0 not in around_the_shift, \
        "the Graphs payload still draws the shift cut as a drop to neutral"
    steps = [(before, after) for before, after in zip(drawn, drawn[1:])
             if before is not None and after is not None and before != after]
    assert (4, 5) in steps, steps
    marks = lap["neutrals"]
    assert len(marks) == 1, marks
    assert re.fullmatch(r"neutral 0\.\d\d s at \d+ m", marks[0]["label"]), marks[0]["label"]
    assert 595.0 <= marks[0]["at_m"] <= 610.0
    zeros = [distance for value, distance in zip(drawn, lap["distance_m"])
             if value is not None and float(value) <= 0]
    assert zeros, "the real neutral has to stay drawn as a neutral"
    assert all(marks[0]["from_m"] - 5.0 <= distance <= marks[0]["to_m"] + 5.0
               for distance in zeros)


def test_the_graphs_payload_is_the_measurement_plus_the_rule_and_nothing_else(tmp_path) -> None:
    folder = _session(tmp_path)
    measured = charts.distance_series(folder, [1, 2])
    cleaned = gears.clean_series(measured, folder)
    assert any(value is not None and float(value) <= 0
               for value in measured["laps"][0]["channels"]["gear"])
    for before, after in zip(measured["laps"], cleaned["laps"]):
        assert before["distance_m"] == after["distance_m"]
        assert before["delta_s"] == after["delta_s"]
        assert before["channels"]["speed_kmh"] == after["channels"]["speed_kmh"]
        for old, new in zip(before["channels"]["gear"], after["channels"]["gear"]):
            if old is None:
                assert new is None
            elif float(old) > 0:
                assert new == old, "a gear that was engaged must not be rewritten"
    # the measurement is untouched, and it is not mutated in place: `tests/test_g5c_charts.py`
    # pins `distance_series`'s payload byte for byte against v0.3.4
    assert cleaned["laps"][0]["channels"]["gear"] is not measured["laps"][0]["channels"]["gear"]
    assert any(value is not None and float(value) <= 0
               for value in measured["laps"][0]["channels"]["gear"])


def test_a_pb_lap_drawn_on_the_graphs_is_cleaned_from_its_own_folder(tmp_path) -> None:
    """The all-time best is another drive's lap: its entry names its folder, and that is read."""
    here = _session(tmp_path / "here")
    there = tmp_path / "there" / "sessions" / "2026-01-02_0900_ams2_test-ring_formula"
    (there / "laps").mkdir(parents=True)
    write_csv(there / "laps" / "lap_001.csv", CANONICAL_COLUMNS, _rows(blip=(400.0, 0.15, 1.0)))
    (there / "session.json").write_text(json.dumps(
        {"game": "AMS2", "track": "Test Ring", "layout": "GP", "car": "C", "car_class": "K",
         "date_utc": "2026-01-02T09:00:00Z", "source": "synthetic", "sample_hz": 30.0,
         "track_length_m": 1000.0, "format_version": 1,
         "laps": [{"number": 1, "type": "timed", "valid": True, "time_s": 16.7}]}),
        encoding="utf-8")
    entry = dict(charts.distance_series(there, [1])["laps"][0])
    entry.update({"pb": True, "key": "pb:2026-01-02_0900:1", "label": "PB, 2 Jan",
                  "folder": str(there), "time_s": 16.7})
    assert 0 in [value for value in entry["channels"]["gear"] if value is not None]
    cleaned = gears.clean_series({"laps": [entry]}, here)["laps"][0]
    assert cleaned["pb"] is True and cleaned["key"] == "pb:2026-01-02_0900:1"
    assert cleaned["label"] == "PB, 2 Jan"
    assert 0 not in [value for value in cleaned["channels"]["gear"] if value is not None]
    assert cleaned["neutrals"] == []


# ------------------------------------------------------------------------------------------------
# The findings: one rule for the chart and for G2's gear sentence
# ------------------------------------------------------------------------------------------------


def _third_gear_stretch(*, cuts: bool) -> list[dict]:
    """120 rows of a braking zone in 3rd — with a 200 ms shift cut every 12 rows, or without."""
    rows = []
    for index in range(120):
        gear, clutch = 3, 0.0
        if cuts and index % 12 >= 6:
            gear, clutch = 0, 1.0
        rows.append({"t_s": index * DT_S, "lap_dist_m": 1000.0 + index * 4.0,
                     "speed_kmh": 120.0, "brake": 1.0, "clutch": clutch, "gear": gear,
                     "throttle": 0.0, "lap_valid": 1})
    return rows


def test_the_gear_finding_reads_the_cleaned_channel_not_the_shift_cuts() -> None:
    """A third-gear stretch peppered with shift cuts is not "in neutral"."""
    import numpy as np

    rows = _third_gear_stretch(cuts=True)
    lap = lap_from_rows(1, rows)
    # the fixture is the defect: half the rows read gear 0, and zero is the mode the raw channel gives
    raw = lap.get("gear")[(lap.d >= 1000.0) & (lap.d <= 1476.0)]
    codes, counts = np.unique(raw.astype(int), return_counts=True)
    assert int(codes[int(np.argmax(counts))]) == 0, (codes, counts)
    # the rule fills every cut, so the same stretch reads 3rd all the way through …
    cleaned = gears.clean(lap.t, lap.d, lap.get("gear"), lap.get("clutch"))
    assert set(cleaned) == {3}, "the cut has to read the gear the car was in"
    found = gears.cleaned_runs(lap.t, lap.d, lap.get("gear"), lap.get("clutch"))[1]
    assert [run for run in found if run.kind != gears.SHIFT] == [], "a cut is not a neutral"
    # … and the finding reads the cleaned channel: 3rd, not neutral
    assert crash._modal_gear(lap, 1000.0, 1476.0) == (3, 1.0)
    # it still says neutral when the channel really is neutral all the way through
    lap.ch["gear"] = np.zeros(len(lap.d))
    assert crash._modal_gear(lap, 1000.0, 1476.0) == (0, 1.0)


def test_a_long_neutral_still_reads_as_neutral_to_the_finding() -> None:
    """The Kallenhard case: gear 0 with the clutch up is a neutral, and stays one."""
    rows = []
    for index in range(120):
        gear, clutch = (3, 0.0) if index < 40 else (0, 0.0)
        rows.append({"t_s": index * DT_S, "lap_dist_m": 1000.0 + index * 4.0,
                     "speed_kmh": 120.0, "brake": 1.0, "clutch": clutch, "gear": gear,
                     "throttle": 0.0, "lap_valid": 1})
    lap = lap_from_rows(1, rows)
    assert crash._modal_gear(lap, 1160.0, 1476.0) == (0, 1.0)


# ------------------------------------------------------------------------------------------------
# The real drives
# ------------------------------------------------------------------------------------------------


def _drawn_zeros(entry: dict) -> list[float]:
    return [distance for value, distance in zip(entry["channels"]["gear"], entry["distance_m"])
            if value is not None and float(value) <= 0]


def _drops(values: list) -> int:
    """How many times the drawn channel enters gear 0 — one per visible 'drop to neutral'."""
    count, inside = 0, False
    for value in values:
        zero = value is not None and float(value) <= 0
        if zero and not inside:
            count += 1
        inside = zero
    return count


def _runs_of(folder: Path, number: int) -> list:
    """The rule applied to one lap of a real drive — the payload's own inputs."""
    return gears.runs_of(folder, number)


def _assert_no_unexplained_zero(measured: dict, cleaned: dict, folder: Path) -> None:
    """Every zero the chart still draws belongs to a run the rule kept, and each neutral is named."""
    for before, after in zip(measured["laps"], cleaned["laps"]):
        number = after["number"]
        kept = [run for run in _runs_of(folder, number)
                if run.kind in (gears.NEUTRAL, gears.STANDSTILL)]
        marks = after["neutrals"]
        assert _drops(after["channels"]["gear"]) <= 1, \
            f"lap {number}: {_drops(after['channels']['gear'])} drops left"
        for distance in _drawn_zeros(after):
            assert any(min(run.from_m, run.to_m) - 5.0 <= distance <= max(run.from_m, run.to_m) + 5.0
                       for run in kept), f"lap {number}: {distance} m reads neutral, unexplained"
        for run in kept:
            if run.kind != gears.NEUTRAL:
                continue
            assert any(abs(mark["at_m"] - run.at_m) <= 5.0 for mark in marks), \
                f"lap {number}: the neutral at {run.at_m:.0f} m is not named"


@needs_monza
def test_the_monza_gear_chart_drops_to_zero_dozens_of_times_and_then_barely_at_all() -> None:
    """The defect, measured on the driver's 28-lap drive, and the same chart after the rule."""
    measured = charts.distance_series(MONZA, [2, 3])
    if len(measured.get("laps") or []) < 2:
        pytest.skip("the Monza copy on this machine has no readable lap 2 and 3")
    cleaned = gears.clean_series(measured, MONZA)
    for before in measured["laps"]:
        assert _drops(before["channels"]["gear"]) >= 20, \
            f"lap {before['number']}: {_drops(before['channels']['gear'])} drops — nothing to fix"
    _assert_no_unexplained_zero(measured, cleaned, MONZA)


@needs_crash
def test_the_crash_drives_chart_keeps_a_real_neutral_and_names_it() -> None:
    """On a lap with a real neutral the mark is kept, and its sentence is the hover box's.

    Lap 11 of the 16:03 drive is in neutral for 3.55 s at 17 283 m. (Lap 7's Kallenhard neutral is
    *not* on the chart: `timeloss` cuts that file at the restart, so the drawn lap 7 is the pass after
    the crash — the finding that reads the crash's own rows is the test below.)
    """
    measured = charts.distance_series(CRASH, [11])
    if not measured.get("laps"):
        pytest.skip("the crash drive copy here has no readable lap 11")
    cleaned = gears.clean_series(measured, CRASH)
    marks = cleaned["laps"][0]["neutrals"]
    long_marks = [mark for mark in marks if mark["duration_s"] >= 3.0]
    assert long_marks, f"the 17 283 m neutral is not named: {[m['label'] for m in marks]}"
    assert long_marks[0]["label"] == (f"neutral {long_marks[0]['duration_s']:.2f} s at "
                                     f"{long_marks[0]['at_m']:.0f} m")
    _assert_no_unexplained_zero(measured, cleaned, CRASH)


@needs_crash
def test_the_kallenhard_finding_still_says_neutral_through_the_braking_zone() -> None:
    """G2's sentence, on the same rule: the 24 s neutral is not a shift cut."""
    from analysis import mistakes

    lap = mistakes.load_lap(CRASH / "laps" / "lap_007.csv", 7)
    reference = mistakes.load_lap(CRASH / "laps" / "lap_010.csv", 10)
    found, _unsupported = crash.find_impacts(lap, reference, track_length_m=25389.482)
    if not found:
        pytest.skip("the crash drive copy here has no impact on lap 7")
    assert found[0].why.get("gear") == 0
    assert "in neutral through the braking zone" in (found[0].sentence or "")


@needs_clean
def test_the_clean_drives_best_lap_keeps_only_the_neutrals_it_really_had() -> None:
    """On a racing lap the shift blips become steps; what is left is a real out-of-gear moment."""
    measured = charts.distance_series(CLEAN, [3])
    if not measured.get("laps"):
        pytest.skip("the 11:34 copy here has no readable lap 3")
    before = measured["laps"][0]["channels"]["gear"]
    assert _drops(before) >= 20, f"{_drops(before)} drops on lap 3 — nothing to fix"
    cleaned = gears.clean_series(measured, CLEAN)
    after = cleaned["laps"][0]["channels"]["gear"]
    assert len(after) == len(before) == 1500
    assert _drops(after) <= 1
    for mark in cleaned["laps"][0]["neutrals"]:
        assert mark["duration_s"] >= gears.SHIFT_HELD_S, mark
    _assert_no_unexplained_zero(measured, cleaned, CLEAN)
