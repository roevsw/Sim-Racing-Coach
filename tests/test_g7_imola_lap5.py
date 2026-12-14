"""G7, Imola lap 5 — a forward gap the car drove is a lost frame, and a lap's time is its own time.

The rig's report (2026-11-30 §3.1, FIX-LIST G7): the native Imola session's lap 5 is a complete,
monotone 154.018 s lap — `t_s` 0 → 154.018, `lap_dist_m` 0 → 4,911.7 m, no step back — and the page
showed **140.622 s** with *"the recording jumped inside this lap (1070 rows dropped, probably a
restart)"*.

What is actually in the file, measured here on the recording itself:

* the car stands at 1,753 m for 13.4 s (rows 1,909-3,038) while the **position channel drifts
  backwards** by millimetres a row (largest step back 0.2516 m, reported speeds 0-9.5 km/h). Those
  1,070 samples cannot advance `s`, so `monotone_kept` left them out — and the kept rows either side
  of the drift then sat 8.39 s and 5.00 s apart covering 0.004 m at 7.7 km/h, which the pause rule
  read as two stalls and subtracted from the clock: 154.018 − 13.396 = 140.622 s;
* one **0.96 s hole while driving**: row 3,383 → 3,384 moves 1,909.9 → 1,955.1 m at 158 → 172 km/h.
  165 km/h × 0.956 s = 43.8 m against 45.19 m recorded — 1.03 of what the car drove. That is a
  dropped frame, not a jump: nothing may be cut for it.

So the two rules this file tests (the forward-gap counterpart of last release's backwards-step rule):

1. **a forward step the car's own speed accounts for is a lost frame** (`is_dropped_frame`) — no row,
   no second may go for it; a step that covers more than the car could have driven is a jump
   (`is_forward_jump`), and that is the only forward evidence `analysis/report.py` may call a jump;
2. **the time column shows the recorded lap time** — the pauses a filter manufactures are not stalls.

Fixtures: the real native Imola session and the four other real folders (skipped when absent), and a
synthetic lap of the same shape built from the rig's numbers, because the repository's fixtures can be
absent on the rig.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from real_drives import drive, needs

from analysis import timeloss
from analysis.report import _not_lap_reason, build_report

REPO = Path(__file__).resolve().parents[1]
#: the native AMS2 recording the rig reports 121.016 s (lap 4) and 154.018 s (lap 5) for
IMOLA = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
#: the same drive through the SimHub bridge
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")
IMOLA_LENGTH_M = 4912.52
IMOLA_LAP4_S = 121.015635
IMOLA_LAP5_S = 154.018143

needs_imola = needs(IMOLA, "the 2026-11-30 Imola native recording")


# ------------------------------------------------------------------------------------------------
# 1. the rule, on the rig's own numbers
# ------------------------------------------------------------------------------------------------
#: row 3,383 -> 3,384 of the real lap: the hole the recorder left while the car was driving
GAP_FROM_M = 1909.906372
GAP_TO_M = 1955.099976
GAP_M = round(GAP_TO_M - GAP_FROM_M, 6)          # 45.193604
GAP_S = 0.956368
GAP_KMH = (158.436241, 171.943657)


def test_the_imola_hole_is_a_lost_frame_and_not_a_jump() -> None:
    """The measurement G7 is built on: 45.19 m in 0.956 s at 158 → 172 km/h is 1.03 of what it drove."""
    ratio = timeloss.speed_ratio(GAP_M, GAP_S, *GAP_KMH)
    assert ratio is not None and ratio == pytest.approx(1.03, abs=0.01), ratio
    assert timeloss.is_dropped_frame(GAP_M, GAP_S, *GAP_KMH) is True
    assert timeloss.is_forward_jump(GAP_M, GAP_S, *GAP_KMH) is False
    # the rig's arithmetic in km/h, for a reader who wants the number the report quotes
    assert 165.0 / 3.6 * GAP_S == pytest.approx(43.8, abs=0.1)


def test_a_step_the_speed_does_not_account_for_is_a_jump() -> None:
    """The other side of the rule: what *would* prove a change of place forward."""
    assert timeloss.is_forward_jump(2_000.0, 0.02, 150.0, 150.0) is True    # 2 km in one sample
    assert timeloss.is_dropped_frame(2_000.0, 0.02, 150.0, 150.0) is False
    # only a *bigger* step counts: SimHub's position channel writes 5-13 m steps a few tens of
    # milliseconds apart on the Imola copy of this same drive, and that is a lagging channel, not a
    # jump, so it is not named at all
    assert timeloss.is_forward_jump(13.0, 0.09, 202.0, 202.0) is False
    assert timeloss.is_forward_jump(30.0, 0.02, 250.0, 250.0) is True


def test_a_standing_car_is_evidence_about_nothing() -> None:
    """A car at 0 km/h that re-reports its distance cannot have driven it — no ratio, no jump.

    Measured: the Imola SimHub lap 1 jumps 28.1 m in one sample at 0.0 km/h (the pit box), and
    16:03 lap 8 sits at 294.84 m for 3,889 s. §13 D1: an unanswerable question answers `None`, never
    a zero and never a jump.
    """
    assert timeloss.speed_ratio(28.1, 0.03, 0.0, 0.0) is None
    assert timeloss.is_dropped_frame(28.1, 0.03, 0.0, 0.0) is False
    assert timeloss.is_forward_jump(28.1, 0.03, 0.0, 0.0) is False
    assert timeloss.speed_ratio(10.0, 0.0, 150.0, 150.0) is None            # no time, no question
    assert timeloss.speed_ratio(10.0, 0.02, None, None) is None             # no speed channel


# ------------------------------------------------------------------------------------------------
# 2. the real Imola drive: laps 4 and 5 (the two laps the driver asked for)
# ------------------------------------------------------------------------------------------------
def _lap(report_dict: dict, number: int) -> dict:
    return next(lap for lap in report_dict["laps"] if lap["number"] == number)


@needs_imola
def test_the_imola_fifth_lap_is_shown_at_the_time_it_was_recorded() -> None:
    """G7 proper: 140.622 s → 154.018 s, timed, valid, no jump sentence, compared over the lap."""
    report = build_report(IMOLA)
    lap = _lap(report, 5)
    assert (lap["type"], lap["valid"]) == ("timed", True)
    assert lap["time_s"] == pytest.approx(IMOLA_LAP5_S, abs=0.001)
    assert lap["session_time_s"] == pytest.approx(IMOLA_LAP5_S, abs=0.001)
    # G16b: the recorded time is the number every page prints, so the source is `session.json` on
    # every lap that has one (`rows` is left for a lap file with no entry in `session.json`)
    assert lap["time_source"] == "session.json"
    assert lap["driven_s"] == pytest.approx(IMOLA_LAP5_S, abs=0.001)
    assert lap["not_a_lap"] is None, lap["not_a_lap"]
    assert lap["coverage"] == pytest.approx(1.0, abs=0.001)
    assert lap["distance_m"] == pytest.approx(4911.7, abs=0.2)
    # ... and the lap is compared: +35.152 s against the best lap (3, 118.866 s)
    best = _lap(report, 3)
    assert best["time_s"] == pytest.approx(118.866, abs=0.001)
    assert lap["delta_s"] == pytest.approx(lap["time_s"] - best["time_s"], abs=0.002)
    # the two holes the rig measured while the car was driving are lost frames, and nothing was cut
    assert lap["frames_lost"] >= 1


@needs_imola
def test_the_imola_fifth_lap_is_one_continuous_lap_over_its_whole_length() -> None:
    """The trace itself: no cut, no pause, and the corners measured out to Variante Bassa (4,826 m)."""
    path = IMOLA / "laps" / "lap_005.csv"
    trace = timeloss.LapTrace.from_csv(path, number=5, track_length_m=IMOLA_LENGTH_M)
    assert trace.rows + trace.dropped_rows == 6552
    assert trace.cut_rows == 0, "the lap has no change of place in it"
    assert trace.dropped_rows > 1_000, "the standstill's jitter is dropped from the distance axis"
    assert trace.pause_s == 0.0, "the recording never stopped writing"
    assert trace.recorded_s == pytest.approx(IMOLA_LAP5_S, abs=0.001)
    assert trace.span_m == pytest.approx(4911.7, abs=0.2)
    assert trace.s0 == pytest.approx(0.0, abs=0.01) and trace.s1 > 4_911.0
    # the 45.19 m hole is read as a frame the car drove, in the rows as recorded
    columns, rows = timeloss.read_trace_csv(path)
    gaps = [gap for gap in timeloss.forward_gaps(rows) if gap.covered_m > 40.0]
    assert len(gaps) == 1, gaps
    assert gaps[0].kind == "frame"
    assert gaps[0].at_m == pytest.approx(GAP_FROM_M, abs=0.01)
    assert gaps[0].covered_m == pytest.approx(GAP_M, abs=0.01)
    assert gaps[0].elapsed_s == pytest.approx(GAP_S, abs=1e-4)
    assert trace.jump_forward is None
    # both rows of the hole survive the cut, so the lap is not torn in two
    distances = [timeloss._f(row.get("lap_dist_m")) for row in rows]
    speeds = [timeloss._f(row.get("speed_kmh")) for row in rows]
    kept = timeloss.monotone_kept(distances, speeds)
    at_gap = min(range(len(distances)), key=lambda i: abs((distances[i] or 0.0) - GAP_FROM_M))
    assert at_gap in kept and at_gap + 1 in kept
    # corners over the whole lap, the last one at Variante Bassa (4,826 m)
    windows = timeloss.find_corners(trace)
    assert len(windows) >= 10, len(windows)
    assert max(window.apex_m for window in windows) > 4_700.0


@needs_imola
def test_the_imola_fourth_lap_is_untouched() -> None:
    """Lap 4 was fixed in v0.3.6 (121.016 s, valid); the forward-gap rule must not move it."""
    report = build_report(IMOLA)
    lap = _lap(report, 4)
    assert (lap["type"], lap["valid"]) == ("timed", True)
    assert lap["time_s"] == pytest.approx(IMOLA_LAP4_S, abs=0.001)
    assert lap["coverage"] == pytest.approx(1.0, abs=0.001)
    assert lap["not_a_lap"] is None
    trace = timeloss.LapTrace.from_csv(IMOLA / "laps" / "lap_004.csv", number=4,
                                       track_length_m=IMOLA_LENGTH_M)
    assert trace.cut_rows == 0 and trace.pause_s == 0.0
    assert trace.dropped_rows <= 8          # the 1.3 m re-report at 4,777.9 m and its neighbours


# ------------------------------------------------------------------------------------------------
# 3. the same shape without the recording — the bug, so the rule is tested where the data is absent
# ------------------------------------------------------------------------------------------------
IMOLA_LAP5_ROWS = 6552
STANDSTILL_ROWS = (1909, 3038)          # the rig: "the car stands still for about 800 rows"
DRIFT_M = 20.2                          # 1,773.6 -> 1,753.4 m, the position channel drifting back
CREEP_KMH = 7.7                         # ...while the wheel speed reads a creep


def _smoothstep(t: float) -> float:
    return t * t * (3.0 - 2.0 * t)


def imola_lap5_rows(*, rows: int = IMOLA_LAP5_ROWS, lap_s: float = IMOLA_LAP5_S,
                    gap_row: int = 3384, gap_s: float = GAP_S) -> list[dict]:
    """One lap with the shape the rig measured on Imola lap 5 — the numbers are the rig's.

    From the rig: 6,552 rows, `t_s` 0 → 154.018 s, `lap_dist_m` 0 → 4,911.7 m, the standstill at rows
    1,909-3,038 during which the reported distance drifts back 20.2 m at no more than 0.25 m a row
    while the wheel speed reads a creep, and the 0.96 s hole at row 3,384 covering 45.19 m at
    158 → 172 km/h. Not from the rig: the speed trace between them (a smooth step), so this fixture
    tests the rules, never the lap's pace.
    """
    dt = (lap_s - gap_s) / (rows - 2)
    t = [0.0]
    for index in range(1, rows):
        t.append(t[-1] + (gap_s if index == gap_row else dt))
    a, b = STANDSTILL_ROWS
    d = [0.0] * rows
    for index in range(a):                                  # up to the stop, from rest to rest
        d[index] = GAP_FROM_M * _smoothstep(index / (a - 1))
    per_row = DRIFT_M / (b - a - 200)                       # the drift, then the car sits still
    for index in range(a, b):
        d[index] = max(GAP_FROM_M - DRIFT_M, d[a - 1] - per_row * (index - a + 1))
    leaving = d[b - 1]
    for index in range(b, gap_row):                         # drive away, back to the hole's near side
        d[index] = leaving + (GAP_FROM_M - leaving) * ((index - b + 1) / (gap_row - b))
    d[gap_row] = GAP_TO_M                                   # the hole: 45.19 m in one step
    for index in range(gap_row + 1, rows):
        d[index] = GAP_TO_M + (IMOLA_LENGTH_M - GAP_TO_M) * _smoothstep(
            (index - gap_row) / (rows - 1 - gap_row))
    v = [0.0] * rows
    for index in range(rows):
        lo, hi = max(0, index - 1), min(rows - 1, index + 1)
        v[index] = max(0.0, (d[hi] - d[lo]) / (t[hi] - t[lo]) * 3.6)
    for index in range(a, b):
        # the standstill reports a creeping wheel speed, not the drifting position — the rig's
        # 0.0-9.5 km/h at 1,753 m
        v[index] = CREEP_KMH * (1.0 + 0.2 * math.sin(index / 7.0))
    v[gap_row - 1], v[gap_row] = GAP_KMH
    return [{"t_s": round(t[index], 6), "lap_dist_m": round(d[index], 4),
             "speed_kmh": round(v[index], 4), "lap_valid": 1}
            for index in range(rows)]


def test_the_synthetic_imola_lap_carries_the_v036_bug() -> None:
    """The fixture must fail the *old* rule, or it is not a test of G7.

    v0.3.6 read the pair of kept rows either side of the standstill as a stall: here that is 7.9 s of
    it (the rig's recording has two such pairs, 8.39 s and 5.00 s, and 154.018 s became 140.622 s).
    """
    rows = imola_lap5_rows()
    distances = [row["lap_dist_m"] for row in rows]
    speeds = [row["speed_kmh"] for row in rows]
    kept = timeloss.monotone_kept(distances, speeds)
    assert len(rows) - len(kept) > 1_000, len(rows) - len(kept)
    without_the_guard = timeloss.pause_intervals([rows[index] for index in kept],
                                                track_length_m=IMOLA_LENGTH_M)
    stale_pauses = sum(pause.seconds for pause in without_the_guard)
    assert stale_pauses > 5.0, stale_pauses


def test_the_synthetic_imola_lap_keeps_its_own_time() -> None:
    """...and the rule keeps it: no cut, no pause, the whole lap, 154.018 s."""
    trace = timeloss.LapTrace.from_rows(imola_lap5_rows(), number=5,
                                        track_length_m=IMOLA_LENGTH_M)
    assert trace.cut_rows == 0
    assert trace.pause_s == 0.0
    assert trace.recorded_s == pytest.approx(IMOLA_LAP5_S, abs=0.001)
    assert trace.lap_time_s == pytest.approx(IMOLA_LAP5_S, abs=0.001)
    assert trace.span_m == pytest.approx(4911.7, abs=1.0)
    assert trace.coverage == pytest.approx(1.0, abs=0.001)
    assert trace.frames_lost >= 1
    assert trace.jump_forward is None
    # the whole lap is a function of distance, from the line to the last metre
    assert trace.s0 == pytest.approx(0.0, abs=0.01) and trace.s1 > 4_900.0
    assert all(later > earlier for earlier, later in zip(trace.s, trace.s[1:]))
    gaps = [gap for gap in timeloss.forward_gaps(imola_lap5_rows()) if gap.covered_m > 40.0]
    assert [gap.kind for gap in gaps] == ["frame"]


def _stalled_drive() -> list[dict]:
    """A lap at 150 km/h with one genuine hole: the recorder stalls for 4 s at one place.

    The car keeps its speed and its distance across the stall — that is what a pause looks like
    (laps/split.py `paused_seconds`: the ratio, not the gap length, is the test).
    """
    dt = 1.0 / 45.0
    out: list[dict] = []
    distance = 100.0
    for index in range(500):
        out.append({"t_s": round(index * dt, 6), "lap_dist_m": round(distance, 4),
                    "speed_kmh": 150.0, "lap_valid": 1})
        distance += 150.0 / 3.6 * dt
    clock = 500 * dt + 4.0                     # the recorder was not writing for 4 s
    for _index in range(500):
        out.append({"t_s": round(clock, 6), "lap_dist_m": round(distance, 4),
                    "speed_kmh": 150.0, "lap_valid": 1})
        clock += dt
        distance += 150.0 / 3.6 * dt
    return out


def test_a_pause_is_a_hole_in_the_recording_not_a_hole_in_a_filter() -> None:
    """The rule in `pause_intervals`: a pair of kept rows that spans recorded rows is not a stall.

    The Imola shape's standstill is 0 s of pause; a genuine 4 s hole in the same kind of lap is 4 s.
    """
    trace = timeloss.LapTrace.from_rows(imola_lap5_rows(), track_length_m=IMOLA_LENGTH_M)
    assert trace.pause_s == 0.0
    stalled = timeloss.LapTrace.from_rows(_stalled_drive(), track_length_m=IMOLA_LENGTH_M)
    assert stalled.pause_s == pytest.approx(4.0, abs=0.03)
    assert stalled.driven_s == pytest.approx(stalled.recorded_s - stalled.pause_s, abs=1e-6)


# ------------------------------------------------------------------------------------------------
# 4. the page's sentence: "the recording jumped" needs evidence
# ------------------------------------------------------------------------------------------------
def _drive(rows: int, *, speed_kmh: float, step_back_m: float = 0.0) -> list[dict]:
    """`rows` samples at a constant speed; `step_back_m` of them re-report their position."""
    dt = 1.0 / 45.0
    out: list[dict] = []
    distance = 100.0
    for index in range(rows):
        if step_back_m and index % 3 == 0:
            distance -= step_back_m                      # the channel reports an older place
        out.append({"t_s": round(index * dt, 6), "lap_dist_m": round(distance, 4),
                    "speed_kmh": speed_kmh, "lap_valid": 1})
        distance += speed_kmh / 3.6 * dt
    return out


def test_a_standstill_is_never_called_a_jump() -> None:
    """Imola lap 5, in miniature: 600 samples left out at a standstill, and no sentence about a jump."""
    trace = timeloss.LapTrace.from_rows(_drive(2_000, speed_kmh=0.4, step_back_m=0.01),
                                        track_length_m=IMOLA_LENGTH_M)
    assert trace.stale_rows > 500
    assert trace.moved_rows == 0
    assert _not_lap_reason(trace, True) is None


def test_stale_samples_at_speed_are_evidence_but_not_a_disqualification() -> None:
    """A position channel that re-reports while the car drives is worth saying — and nothing more.

    It is **not** "the recording jumped": the SimHub source does this ~1,500 times a lap, and calling
    it a jump took the reference lap and the whole corner analysis away from the Imola SimHub session
    (v0.3.7 integration). The report carries it as a note on the lap instead.
    """
    trace = timeloss.LapTrace.from_rows(_drive(2_000, speed_kmh=180.0, step_back_m=1.5),
                                        track_length_m=IMOLA_LENGTH_M)
    assert trace.stale_rows > 500
    assert trace.moved_rows > 500
    assert _not_lap_reason(trace, True) is None


def test_a_change_of_place_still_ends_the_lap() -> None:
    """A real restart (the 11:34 out-lap's 574 m jump into the pit box) is still a cut and a sentence."""
    rows = _drive(2_000, speed_kmh=180.0)
    for row in rows[1_500:]:
        row["lap_dist_m"] = round(row["lap_dist_m"] - 574.48, 4)
        row["speed_kmh"] = 0.0
    trace = timeloss.LapTrace.from_rows(rows, track_length_m=IMOLA_LENGTH_M)
    assert trace.cut_rows == 1_500
    assert _not_lap_reason(trace, True) is not None
    assert "jumped" in (_not_lap_reason(trace, True) or "")


def test_a_forward_jump_is_named_as_one() -> None:
    """A step the car could not have driven is the one forward thing the page may call a jump."""
    rows = _drive(2_000, speed_kmh=180.0)
    rows[1_000]["lap_dist_m"] = round(rows[1_000]["lap_dist_m"] + 5_000.0, 4)
    for row in rows[1_001:]:
        row["lap_dist_m"] = round(row["lap_dist_m"] + 5_000.0, 4)
    trace = timeloss.LapTrace.from_rows(rows, track_length_m=IMOLA_LENGTH_M)
    assert trace.jump_forward is not None and trace.jump_forward.kind == "jump"
    sentence = _not_lap_reason(trace, True) or ""
    assert "jumped forward" in sentence, sentence


# ------------------------------------------------------------------------------------------------
# 5. nothing else moved: the lap tables of every real recording, before and after the rule
# ------------------------------------------------------------------------------------------------
#: `{folder: (reference lap, [(lap, type, valid, shown time, delta, span_m, coverage, not_a_lap)])}`
#: — what the page shows **after** the forward-gap rule. Three cells move against v0.3.6 and each one
#: is the same defect: Imola lap 5 (140.622 → 154.018), 16:03 lap 2 (467.861 → 468.133, which is
#: `session.json`'s own 468.132867 — a 0.272 s pause a lagging position channel manufactured), and
#: 16:03 lap 6's false "the recording jumped" (its 2,345 left-out samples are all at 0.0-1.9 km/h at
#: a constant 294.82 m: the car in the pit box, no jump).
#:
#: **2026-11-30, G16b:** the shown-time column is the **recorded** lap time on every lap now, not only
#: on a lap whose rows are a fragment, and the **delta** column is unchanged in every row (that is the
#: point of the rule: the comparison is measured on the rows' clock and does not move). What moved:
#: 11:34 laps 1 and 2 (504.795 / 511.360 s, the pauses the rows' clock had taken out), 16:03 laps 5,
#: 7, 8, 12 and 13 (482.045 / 687.135 / 511.489 / 822.692 / 498.179 s), and the Imola SimHub laps 5
#: and 6 (154.012 / 122.815 s, ~0.02 s of clock difference reported as recorded).
CLEAN = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
CRASH = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
OLD_1604 = drive("2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3")
LAP_TABLES: dict[Path, tuple[int | None, list[tuple]]] = {
    CLEAN: (3, [
        (1, "out", False, 504.795, None, 25091.9, 0.988, None),
        (2, "timed", True, 511.360, 12.373, 25389.4, 1.0, None),
        (3, "timed", True, 482.200, 0.0, 25387.4, 1.0, None),
        (4, "in", True, 25.329, None, 836.1, 0.033, "not a full lap"),
    ]),
    CRASH: (10, [
        # G16a: `out`, not `in` — the lap left the pit box and the recording says `out`; the old
        # `in` was the Report's fragment rule beating the place rule, and History said `out` all
        # along (the rig's own example: "1604 lap 1 History out / Report in"). The coverage column
        # still says the lap is not whole; the type says where it began.
        (1, "out", False, 254.711, None, 12085.7, 0.476, "not a full lap"),
        (2, "out", False, 468.133, None, 25091.5, 0.988, None),
        (3, "timed", True, 471.595, 18.699, 25388.6, 1.0, None),
        (4, "timed", True, 469.913, 17.017, 25388.5, 1.0, None),
        (5, "in", False, 482.045, None, 25387.1, 1.0, None),
        (6, "out", False, 550.660, None, 25389.8, 1.0, None),
        (7, "timed", False, 687.135, None, 25091.9, 0.988,
         "the recording jumped inside this lap (9142 rows dropped, probably a restart)"),
        (8, "out", False, 511.489, None, 25386.7, 1.0,
         "the recording stood still for 3938 s inside this lap"),
        (9, "timed", True, 453.280, 0.384, 25388.7, 1.0, None),
        (10, "timed", True, 452.920, 0.0, 25388.9, 1.0, None),
        (11, "timed", True, 457.741, 4.845, 25386.7, 1.0, None),
        (12, "timed", False, 822.692, None, 25092.5, 0.988,
         "the recording jumped inside this lap (15720 rows dropped, probably a restart)"),
        (13, "timed", False, 498.179, 44.878, 25387.4, 1.0, None),
    ]),
    #: G8d's fixture: the driver sent only laps 10-14, and 11/13 are the sub-second "laps".
    #: What the page may call a best lap is decided elsewhere; this table records what the report reads.
    OLD_1604: (10, [
        (10, "timed", True, 452.86, 0.0, 25387.3, 1.0, None),
        (12, "timed", True, 457.68, 4.82, 25382.8, 1.0, None),
    ]),
    IMOLA: (3, [
        (1, "out", False, 86.033, None, 1533.7, 0.312, "not a full lap"),
        (2, "timed", False, 129.595, 10.729, 4883.6, 0.994, None),
        (3, "timed", True, 118.866, 0.0, 4911.5, 1.0, None),
        (4, "timed", True, 121.016, 2.15, 4911.1, 1.0, None),
        (5, "timed", True, 154.018, 35.152, 4911.7, 1.0, None),
        (6, "timed", False, 122.833, 3.967, 4910.9, 1.0, None),
        (7, "timed", False, 126.039, 7.173, 4912.6, 1.0, None),
        (8, "timed", True, 119.585, 0.719, 4911.1, 1.0, None),
        (9, "in", True, 20.266, None, 515.9, 0.105, "not a full lap"),
    ]),
    #: the same drive through SimHub. It used to have **no reference lap**: its position channel
    #: re-reports ~1,500 samples a lap, and `_not_lap_reason` read that as "the recording jumped",
    #: which disqualified every lap (v0.3.7 integration). A re-reported position is now a note.
    IMOLA_SIMHUB: (3, [
        # G16a: `out` — `session.json` says `pit_exit`, the reader types it `out`, History printed
        # `out`; only the Report's fragment rule called it `in`.
        (1, "out", False, 96.533, None, 1533.7, 0.312, "not a full lap"),
        (2, "timed", False, 132.180, 13.311, 4911.7, 1.0, None),
        (3, "timed", True, 118.869, 0.0, 4911.6, 1.0, None),
        (4, "timed", True, 121.013, 2.144, 4911.1, 1.0, None),
        (5, "timed", True, 154.012, 35.125, 4911.7, 1.0, None),
        (6, "timed", False, 122.815, 3.934, 4910.9, 1.0, None),
        (7, "timed", False, 126.028, 7.159, 4911.4, 1.0, None),
        (8, "timed", True, 119.577, 0.708, 4911.8, 1.0, None),
        (9, "in", True, 20.390, None, 515.9, 0.105, "not a full lap"),
    ]),
}


def _deleted_laps(folder: Path) -> set[int]:
    """The laps the driver deleted from this copy (`session.json`'s `deleted_laps`, G19)."""
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8-sig"))
    return {int(number) for number in meta.get("deleted_laps") or []}


def _recorded_laps(folder: Path) -> set[int]:
    """Every lap the drive's own `session.json` records, whose file the report may therefore show."""
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8-sig"))
    return {int(lap["number"]) for lap in meta.get("laps") or [] if lap.get("number") is not None}


@pytest.mark.parametrize("folder", list(LAP_TABLES), ids=[path.name[-28:] for path in LAP_TABLES])
def test_a_real_recording_keeps_its_lap_table(folder: Path) -> None:
    """The forward-gap rule moves nothing on the pinned lap table, lap by lap.

    G19: `LAP_TABLES` was read off the development copies. The rig's Imola SimHub drive lost
    laps 1 and 2 (the driver deleted them) and its 16:03 drive gained laps 14–17; neither is a
    failure. A pinned lap that is gone must be named in the drive's own `deleted_laps`, every
    pinned lap that is still there must still carry its cells, and a lap the drive gained was
    never pinned — there is no number to check it against. The reference may only move when its
    own lap is gone.
    """
    if not (folder / "laps").is_dir():
        pytest.skip(f"{folder.name} is not in this checkout")
    reference, expected = LAP_TABLES[folder]
    report = build_report(folder)
    by_number = {lap["number"]: lap for lap in report["laps"]}
    absent = [row[0] for row in expected if row[0] not in by_number]
    undeclared = sorted(set(absent) - _deleted_laps(folder))
    assert not undeclared, (f"{folder.name}: laps {undeclared} left the table and the drive does "
                            f"not call them deleted")
    extra = sorted(set(by_number) - {row[0] for row in expected})
    phantom = [number for number in extra if number not in _recorded_laps(folder)]
    assert not phantom, (f"{folder.name}: laps {phantom} were never recorded and the table shows "
                         f"them")
    if reference not in by_number:
        pytest.skip(f"{folder.name}: the reference lap {reference} was deleted from this copy")
    assert report["reference_lap"] == reference, (f"{folder.name}: the reference moved from "
                                                  f"{reference} to {report['reference_lap']}")
    for number, lap_type, valid, time_s, delta, span, coverage, not_a_lap in expected:
        if number not in by_number:
            continue                       # the driver deleted that lap: the table keeps the rest
        lap = by_number[number]
        assert (lap["type"], lap["valid"]) == (lap_type, valid), number
        assert lap["time_s"] == pytest.approx(time_s, abs=0.002), number
        if delta is None:
            assert lap["delta_s"] is None, number
        else:
            assert lap["delta_s"] == pytest.approx(delta, abs=0.002), number
        if span is None:
            # the folder is read through `lap_table(recorded)`, which carries no trace columns
            assert lap.get("distance_m") is None, number
        else:
            assert lap["distance_m"] == pytest.approx(span, abs=0.2), number
            assert lap["coverage"] == pytest.approx(coverage, abs=0.002), number
        assert lap.get("not_a_lap") == not_a_lap, number


def test_the_recordings_are_still_on_disk_where_the_report_says() -> None:
    """A guard against a typo in a path silently turning this file's real-data tests into skips."""
    for folder in LAP_TABLES:
        if (folder / "laps").is_dir():
            meta = json.loads((folder / "session.json").read_text(encoding="utf-8-sig"))
            assert meta.get("laps"), folder
