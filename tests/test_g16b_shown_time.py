"""G16b — one authority for the shown lap time (v0.3.7 rig check §3, FIX-LIST G16).

The driver's rule, in the rig's own words: **the time column always shows the recorded lap time; the
stall or pause is a note beside it**. Until this release the Report printed the clock of the lap's
*rows* whenever the rows covered a whole lap, so a lap the recording stood still inside was printed
as a 36-minute lap, and History (which reads `session.json`) printed something else:

======================  =========================  ============================
lap                     Report, before             Report, now (recorded)
======================  =========================  ============================
Monza native 2140 lap 7  2 183.439 s                129.367 s + standstill note
Monza native 2140 lap 18 397.390 s                  119.466 s + standstill note
Monza native 2140 lap 22 291.955 s                  123.747 s + standstill note
16:03 drive lap 8        4 410.679 s                511.489 s + standstill note
16:03 drive lap 12       485.933 s                  822.692 s + jump note
11:34 drive lap 2        494.573 s                  511.360 s + pause note
======================  =========================  ============================

(The rig's own Monza zip records laps 7 / 18 / 22 at 129.405 / 119.598 / 123.810 s; the copy of that
folder in the development checkout says 129.367 / 119.466 / 123.747 s — the same laps, ~0.04 s apart because
the two `session.json` files were written by different builds. Every test here compares against the
folder's own `session.json`, which is the authority.)

Two different clocks are involved, and both are real:

* **the recorded lap time** — `session.json`'s `time_s`, the number the game wrote down and the one
  the driver saw on their screen. It is the number every page prints (`laps.classify.shown_lap_time`,
  reached by History through `classify.stated_lap` and by the Report through
  `analysis.report._shown_time` / `build_report`).
* **the rows' clock** — `analysis.timeloss` times a lap by its samples, with the measured pauses
  taken out. It is the only clock that can be aligned with distance, so **every comparison stays on
  it**: the best lap, the reference, the "vs best" column, the delta curves and the corner losses.
  The last test here is the proof that none of them moved: the deltas of all six real recordings,
  pinned from commit f6b7eec.

The real folders are skipped when they are not on the machine (they are hundreds of MB and not
shipped); the rule itself is tested with no fixture at all.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import pytest
from real_drives import drive, needs

from analysis.report import build_report
from core.session import summary
from laps import classify

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")
CLEAN = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
CRASH = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
IMOLA = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")
OLD_1604 = drive("2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3")

ALL_REAL = (MONZA, CLEAN, CRASH, IMOLA, IMOLA_SIMHUB, OLD_1604)

needs_monza = needs(MONZA, "the 2026-11-29 28-lap Monza recording")
needs_rig = needs(CLEAN, "the 2026-11-29 11:34 recording")
needs_old = needs(OLD_1604, "the old SimHub 16:04 folder")


def _meta(folder: Path) -> dict:
    return json.loads((folder / "session.json").read_text(encoding="utf-8-sig"))


def _recorded(folder: Path) -> dict[int, float]:
    """`{lap number: recorded lap time}` from the folder's own `session.json`."""
    return {int(lap.get("number") or 0): float(lap["time_s"])
            for lap in _meta(folder).get("laps") or []
            if isinstance(lap.get("time_s"), (int, float))}


def _lap(report: dict, number: int) -> dict:
    return next(lap for lap in report["laps"] if lap["number"] == number)


@lru_cache(maxsize=None)
def _report(folder: Path) -> dict:
    """One build per folder for the whole module: the 28-lap Monza report costs ~10 s."""
    return build_report(folder)


# ------------------------------------------------------------------------------------------------
# 1. the rule itself — no fixture, no game, no page
# ------------------------------------------------------------------------------------------------

def test_the_recorded_time_is_the_number_and_the_pause_is_the_note() -> None:
    """`shown_lap_time`: `session.json` wins, the rows' clock is the note, an unknown stays unknown."""
    # 11:34 lap 2: 511.360 s recorded, 494.573 s of rows after the 16.786 s the car stood still for
    shown = classify.shown_lap_time(511.360, driven_s=494.573, paused_s=16.786)
    assert (shown.time_s, shown.source) == (511.360, "session.json")
    assert shown.rows_s == 494.573
    assert shown.pause_s == pytest.approx(16.786, abs=0.002)     # the exact gap, 16.7866 s
    assert shown.note == "the recording paused for 16.8 s inside this lap"

    # Monza native 2140 lap 7: 129.367 s recorded, 2 183.439 s of rows, a 2 056 s standstill inside
    stalled = classify.shown_lap_time(129.367, driven_s=2183.439, stalled_s=2056.5)
    assert stalled.time_s == 129.367
    assert stalled.pause_s == pytest.approx(2054.072)
    assert stalled.note == ("the rows run 2054 s longer than the lap time: the recording stood still "
                            "inside this lap")

    # 16:03 lap 10: the two clocks differ by 0.024 s, which is not worth a sentence
    quiet = classify.shown_lap_time(452.920, driven_s=452.896)
    assert (quiet.time_s, quiet.note, quiet.pause_s) == (452.920, None, None)

    # a cut the recording lost: the caller's own sentence is the note (16:03 lap 12)
    jump = classify.shown_lap_time(822.692, driven_s=485.933, paused_s=0.0,
                                   note="the recording jumped inside this lap (15720 rows dropped)")
    assert jump.note == "the recording jumped inside this lap (15720 rows dropped)"

    # a lap file with no entry in session.json: the rows' clock is all there is, and it says so
    rows_only = classify.shown_lap_time(None, driven_s=452.896)
    assert (rows_only.time_s, rows_only.source) == (452.896, "rows")
    # an unknown is not a zero, and no note is invented for a clock that is not there (§13 D1)
    unknown = classify.shown_lap_time(None)
    assert (unknown.time_s, unknown.source, unknown.note) == (None, None, None)


def test_history_states_the_lap_through_the_same_function() -> None:
    """`classify.stated_lap` — the number History prints — is `shown_lap_time`'s number."""
    entry = {"number": 7, "type": "timed", "valid": False, "time_s": 129.367446}
    assert classify.stated_lap(entry).time_s == classify.shown_lap_time(129.367446).time_s
    assert classify.stated_lap({}).time_s is None


# ------------------------------------------------------------------------------------------------
# 2. the acceptance: every real recording, lap by lap, History and Report
# ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("folder", ALL_REAL, ids=[path.name[-28:] for path in ALL_REAL])
def test_every_real_recording_states_the_recorded_lap_time(folder: Path) -> None:
    """Report == History == `session.json`, lap by lap, on every real folder the machine holds.

    History is asked for **every** lap it lists, including the ones the Report cannot read (the
    16:04 folder carries only lap files 10-14, and 11/13/14 are two rows and a fragment), and the
    Report is asked for every lap it states. Where both state a lap, the two numbers are equal: one
    answer per lap, which is what the rig asked for. A lap the folder records no time for is an
    unknown and is not compared (§13 D1).
    """
    if not (folder / "laps").is_dir():
        pytest.skip(f"{folder.name} is not in this checkout")
    recorded = _recorded(folder)
    report = _report(folder)
    history = {int(lap["number"]): lap for lap in summary(folder)["lap_details"]}
    assert history, "History lists no lap at all"
    checked = 0
    for number, time_s in recorded.items():
        stated = history.get(number)
        assert stated is not None, f"History lost lap {number}"
        assert stated["time_s"] == pytest.approx(time_s, abs=1e-6), number
        lap = next((item for item in report["laps"] if item["number"] == number), None)
        if lap is None:                    # the Report could not read this lap's file at all
            continue
        assert lap["time_s"] == pytest.approx(time_s, abs=1e-3), number
        assert lap["time_source"] == "session.json", number
        assert stated["time_s"] == pytest.approx(lap["time_s"], abs=1e-3), number
        checked += 1
    assert checked, "no lap of this folder was stated by both pages"


@pytest.mark.parametrize("folder", ALL_REAL, ids=[path.name[-28:] for path in ALL_REAL])
def test_the_pause_is_a_note_beside_the_time_not_part_of_it(folder: Path) -> None:
    """Every lap whose two clocks differ by more than a second says so, and names the cause.

    The measurement is the difference between the recorded lap time and the rows' clock: `pause_s`
    is that number, and it must be the one the note reconciles — never a second, different number
    for the same standstill on the same row.
    """
    if not (folder / "laps").is_dir():
        pytest.skip(f"{folder.name} is not in this checkout")
    report = _report(folder)
    spoken = 0
    for lap in report["laps"]:
        if lap.get("driven_s") is None or lap.get("time_s") is None:
            continue
        gap = lap["time_s"] - lap["driven_s"]
        if abs(gap) <= classify.TIME_NOTE_MIN_S:
            assert lap.get("time_note") is None, lap["number"]
            continue
        note = lap.get("time_note") or ""
        assert note, f"lap {lap['number']}: {gap:+.3f} s of rows and no note"
        # `pause_s` is the gap between the *unrounded* clocks; the two numbers on the page are
        # rounded to a millisecond each, so they agree to within those two roundings
        assert lap["pause_s"] == pytest.approx(abs(gap), abs=0.002), lap["number"]
        names_the_number = (f"{abs(gap):.0f} s" in note) or (f"{abs(gap):.1f} s" in note)
        # a cut is explained by the rows the recording lost, which the report already counts
        # ("the recording jumped inside this lap (9142 rows dropped, probably a restart)")
        names_the_cause = "the recording jumped" in note
        assert names_the_number or names_the_cause, (
            f"lap {lap['number']}: the note does not explain the number: {note}")
        spoken += 1
    if folder in (CLEAN, CRASH, MONZA):
        assert spoken > 0, f"{folder.name}: no lap of this folder has two clocks to reconcile"


# ------------------------------------------------------------------------------------------------
# 3. the laps the rig named, by number
# ------------------------------------------------------------------------------------------------

@needs_monza
def test_the_three_monza_laps_show_the_recorded_time_and_the_standstill() -> None:
    """Monza native 2140 laps 7, 18 and 22 — the three the rig quoted (FIX-LIST G16)."""
    report = _report(MONZA)
    assert report["reference_lap"] == 14
    expected = {
        # lap: (recorded, the rows' clock the report used to print, the standstill it measured)
        7: (129.367, 2183.439, 2056.5),
        18: (119.466, 397.390, 278.7),
        22: (123.747, 291.955, 171.3),
    }
    for number, (recorded, rows, stalled) in expected.items():
        lap = _lap(report, number)
        assert lap["time_s"] == pytest.approx(recorded, abs=0.001), number
        assert lap["session_time_s"] == pytest.approx(recorded, abs=0.001), number
        assert lap["driven_s"] == pytest.approx(rows, abs=0.001), number
        assert lap["stalled_s"] == pytest.approx(stalled, abs=0.1), number
        assert "the recording stood still" in (lap["time_note"] or ""), number
        assert lap["delta_s"] is None, "a lap the recording stood still inside has no gap"
    # the reference and the best lap are untouched by any of this
    assert _lap(report, 14)["time_s"] == pytest.approx(105.957, abs=0.001)
    assert _lap(report, 14)["reference"] is True


@needs_rig
def test_the_crash_drive_lap_8_and_lap_12_show_the_recorded_time() -> None:
    """16:03 lap 8 (a 3 938 s standstill) and lap 12 (a restart cut 15 720 rows).

    The rig's 16:04 folder is the one that quoted `4 411.018` for its lap 8; the development checkout carries
    only laps 10-14 of that folder, and the same defect is on the 16:03 drive's lap 8, which is here.
    """
    report = _report(CRASH)
    lap8 = _lap(report, 8)
    assert lap8["time_s"] == pytest.approx(511.489, abs=0.001)
    assert lap8["driven_s"] == pytest.approx(4410.679, abs=0.001)
    assert lap8["stalled_s"] == pytest.approx(3937.6, abs=0.2)
    assert lap8["time_note"] == ("the rows run 3899 s longer than the lap time: the recording stood "
                                 "still inside this lap")
    lap12 = _lap(report, 12)
    assert lap12["time_s"] == pytest.approx(822.692, abs=0.001)
    assert lap12["driven_s"] == pytest.approx(485.933, abs=0.001)
    assert "jumped inside this lap" in (lap12["time_note"] or "")


@needs_rig
def test_the_1134_paused_lap_shows_the_recorded_time() -> None:
    """11:34 lap 2: 511.360 s recorded, 494.573 s of rows, and the pause said once."""
    lap = _lap(_report(CLEAN), 2)
    assert lap["time_s"] == pytest.approx(511.360, abs=0.001)
    assert lap["time_note"] == ("the recording paused for 16.8 s inside this lap; the gap to the "
                                "best is measured without that pause")
    assert lap["delta_s"] == pytest.approx(12.373, abs=0.001)


# ------------------------------------------------------------------------------------------------
# 4. the page: the note sits beside the number, once, and every tab prints the same number
# ------------------------------------------------------------------------------------------------

@needs_monza
def test_the_report_page_prints_the_note_beside_the_time_once() -> None:
    """The time cell carries `129.367` and the standstill; the last column does not say it again."""
    import re

    from core.serve import _report_body

    report = _report(MONZA)
    html = _report_body(report, None)
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S)
    row = next(text for text in rows if re.match(r"<td><a href='\?lap=7'>7</a>", text))
    cells = re.findall(r"<td>(.*?)</td>", row, re.S)
    assert cells[2].startswith("129.367")
    assert "the recording stood still" in cells[2]
    assert "2183.439" not in row, "the rows' clock is not the lap time"
    assert cells[6] == "", f"the standstill is said twice on the row: {cells[6]!r}"
    # ... and the lap with two clocks under a second apart says nothing at all
    quiet = next(text for text in rows if re.match(r"<td><a href='\?lap=15'>15</a>", text))
    assert "109.082" in quiet and "muted" not in re.findall(r"<td>(.*?)</td>", quiet, re.S)[2]


@needs_rig
def test_every_tab_and_history_print_the_same_lap_time(rig_client, rig_session_id) -> None:
    """11:34 lap 2 is 511.360 s on History, Report, Graphs, Lines and Session — one number.

    The four tabs read one report (`build_report`), and History reads `session.json` through
    `classify.stated_lap`; this is the check that the two paths agree on the page, which is what the
    rig could not get from 12 of its 15 sessions.
    """
    pages = {}
    for tab in ("report", "graphs", "lines", "session"):
        response = rig_client.get(f"/session/{rig_session_id}?tab={tab}")
        assert response.status_code == 200, tab
        pages[tab] = response.text
    history = rig_client.get("/history").text
    for tab, page in pages.items():
        assert "511.360" in page, f"the {tab} tab does not print the recorded lap time"
        assert "8:31.360" not in page, "the rows' clock (494.573 s) must not be the lap time"
    assert "8:31.360" in history, "History prints the same lap at 511.360 s (m:ss.mmm)"
    # ... and the pause is a note, not a number added to a lap: under the time on the Report, and in
    # the tooltip of the Graphs legend and of the Session lap strip, where the time and the gap sit
    # side by side and the two clocks would otherwise be left to subtract
    assert "paused for 16.8 s inside this lap" in pages["report"]
    for tab in ("graphs", "session"):
        assert "paused for 16.8 s inside this lap" in pages[tab], (
            f"the {tab} tab shows 511.360 s next to +12.373 s and does not say why")


@pytest.fixture(scope="module")
def rig_client():
    from fastapi.testclient import TestClient

    from core import serve

    saved = serve.SESSIONS_DIR
    serve.SESSIONS_DIR = CLEAN.parent
    serve._service = None
    serve._REPORT_CACHE.clear()
    try:
        yield TestClient(serve.app)
    finally:
        serve.SESSIONS_DIR = saved
        serve._REPORT_CACHE.clear()


@pytest.fixture(scope="module")
def rig_session_id() -> str:
    return CLEAN.name


# ------------------------------------------------------------------------------------------------
# 5. the analysis did not move: best lap, reference and every delta, pinned from f6b7eec
# ------------------------------------------------------------------------------------------------

#: `{folder: (reference lap, {lap: "vs best")}` — read out of `build_report` at commit f6b7eec, the
#: base of this release, before a line of G16b was written. Nothing below may move: the comparison is
#: measured on the rows' clock, and the time column is a different question.
BASE_DELTAS: dict[str, tuple[int | None, dict[int, float]]] = {
    "2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3": (3, {2: 12.373, 3: 0.0}),
    "2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2":
        (10, {3: 18.699, 4: 17.017, 9: 0.384, 10: 0.0, 11: 4.845, 13: 44.878}),
    "2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3": (10, {10: 0.0, 12: 4.82}),
    "2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d":
        (14, {3: 4.896, 4: 2.934, 5: 4.526, 6: 8.042, 8: 4.608, 9: 5.809, 10: 4.831, 11: 3.178,
              14: 0.0, 15: 3.098, 16: 1.463, 17: 4.1, 19: 0.903, 20: 4.376, 21: 6.756,
              25: 5.871, 26: 1.805, 27: 1.913}),
    "2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2":
        (3, {2: 13.311, 3: 0.0, 4: 2.144, 5: 35.125, 6: 3.934, 7: 7.159, 8: 0.708}),
    "2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3":
        (3, {2: 10.729, 3: 0.0, 4: 2.15, 5: 35.152, 6: 3.967, 7: 7.173, 8: 0.719}),
}


@pytest.mark.parametrize("folder", ALL_REAL, ids=[path.name[-28:] for path in ALL_REAL])
def test_the_best_lap_the_reference_and_every_delta_are_where_the_base_commit_left_them(
        folder: Path) -> None:
    """The other half of the rule: the analysis still comes from the rows, and it has not moved.

    G19: the pinned table is the development copy. The rig's copy may hold **more** laps (16:03
    grew from 13 to 17) or **fewer** (the Imola SimHub drive lost lap 2), and neither is a failure:
    every pinned lap the drive still has must still carry its gap, a lap the driver deleted takes
    its gap with it, and a lap the drive has gained was never pinned. The reference may only move
    when the reference lap itself is gone.
    """
    if not (folder / "laps").is_dir():
        pytest.skip(f"{folder.name} is not in this checkout")
    expected_reference, expected = BASE_DELTAS[folder.name]
    report = _report(folder)
    present = {lap["number"] for lap in report["laps"]}
    if report["reference_lap"] != expected_reference and expected_reference not in present:
        pytest.skip(f"{folder.name}: reference lap {expected_reference} was deleted from this "
                    f"copy, so the pinned gaps have no reference to be measured against")
    assert report["reference_lap"] == expected_reference, (
        f"{folder.name}: the reference moved from {expected_reference} to "
        f"{report['reference_lap']} although its lap is still on the drive")
    stated = {lap["number"]: lap["delta_s"] for lap in report["laps"]
              if lap["delta_s"] is not None}
    for number, delta in expected.items():
        if number not in present:
            continue                      # the driver deleted that lap: its gap went with it
        assert number in stated, f"{folder.name}: lap {number} lost its gap"
        assert stated[number] == pytest.approx(delta, abs=0.001), (
            f"{folder.name} lap {number}: gap {stated[number]} was {delta}")
    # the reference is the fastest whole timed valid lap, measured on the rows' clock
    reference = _lap(report, expected_reference)
    assert reference["reference"] is True and reference["time_source"] == "session.json"
    assert reference["driven_s"] is not None


#: `{folder: {lap: (total_s, corners_s, between_s)}}` — the corner-loss identity, read out of the same
#: base run at f6b7eec. The time column is a different question and must not touch any of it.
BASE_CORNER_LOSSES: dict[str, dict[int, tuple[float, float, float]]] = {
    "2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3": {
        2: (12.357, 3.215, 9.142),          # the lap with the 16.8 s pause in it
    },
    "2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d": {
        6: (8.023, 5.121, 2.902),
        26: (1.761, -0.597, 2.358),         # a corner set that gains time
    },
    "2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3": {
        5: (35.149, 32.210, 2.939),
    },
}


@pytest.mark.parametrize("folder", [path for path in ALL_REAL if path.name in BASE_CORNER_LOSSES],
                         ids=lambda path: path.name[-28:])
def test_the_corner_losses_do_not_move(folder: Path) -> None:
    """Where the time went, corner by corner, is exactly where the base commit put it."""
    if not (folder / "laps").is_dir():
        pytest.skip(f"{folder.name} is not in this checkout")
    report = _report(folder)
    by_number = {entry["number"]: entry for entry in report["per_lap"]}
    for number, (total, corners, between) in BASE_CORNER_LOSSES[folder.name].items():
        summary_ = by_number[number].get("summary")
        assert summary_ is not None, f"{folder.name} lap {number} lost its comparison"
        assert summary_["total_s"] == pytest.approx(total, abs=0.002), number
        assert summary_["corners_s"] == pytest.approx(corners, abs=0.002), number
        assert summary_["between_s"] == pytest.approx(between, abs=0.002), number
        assert summary_["residual_s"] == pytest.approx(0.0, abs=1e-6), number
