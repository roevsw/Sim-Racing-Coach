"""E5 — no 0.02–0.04 s phantom lap after a crossing.

The phantom is made in `laps.split.CrossingRule`, which is where *both* the live recorder and
`split_laps` make boundaries (`ingest/recorder.py:186`, `laps/split.py:109`). Two crossings land on
top of each other and the rule counts them as two laps:

  * the distance wraps on one row and the game's lap counter increments a row or two later — the
    same crossing seen twice (measured on the rig as #11 0.022 s and #13 0.041 s, after which the
    SimHub folder's lap numbers drift one behind native's);
  * a source repeats a stale frame after the crossing, so the distance wraps a second time;
  * the counter itself flaps (2 -> 1 -> 2) across a renumbering.

Each stream below is 50 Hz, 5,000 m laps at 180 km/h, which is the frame rate and the lap length of
the SimHub recordings. On the pristine rule the first and third produce a 0.02 s lap after *every*
crossing and the second produces a 0.04 s lap; under the patch none of them produce any.
"""
from __future__ import annotations

import pytest

from laps.split import MIN_WRAP_FROM_M, split_laps

TRACK_M = 5000.0
DT = 0.02                      # 50 Hz
SPEED_MPS = 50.0               # 180 km/h
ROW_M = SPEED_MPS * DT         # 1 m a row
ROWS_PER_LAP = int(round(TRACK_M / ROW_M))


def _row(t: float, dist: float, lap, valid: int = 1) -> dict:
    return {"t_s": round(t, 6), "lap_dist_m": round(dist, 6), "lap": lap,
            "lap_valid": valid, "speed_kmh": 180.0, "game_state": "2"}


def stream(laps: int = 4, *, variant: str = "clean", lag: int = 2,
           counter: bool = True) -> list[dict]:
    """A 50 Hz recording of `laps` complete laps, with one specific boundary defect."""
    rows: list[dict] = []
    t = 0.0
    for lap in range(1, laps + 1):
        for step in range(ROWS_PER_LAP):
            rows.append(_row(t, step * ROW_M, lap if counter else None))
            t += DT
        if variant == "clean":
            continue                                    # the wrap alone: the next row is 0.0 m
        # every variant below writes the crossing as: the first row of the new lap, then the defect
        rows.append(_row(t, 0.0, lap + 1 if counter else None))
        t += DT
        if variant == "counter_lag":
            for extra in range(lag - 1):                # the counter arrives `lag` rows late
                rows.append(_row(t, ROW_M * (extra + 1), lap if counter else None))
                t += DT
        elif variant == "duplicate_frame":
            rows.append(_row(t, TRACK_M - 5.0, lap + 1 if counter else None))   # a stale frame
            t += DT
            rows.append(_row(t, 0.5, lap + 1 if counter else None))             # wraps again
            t += DT
        elif variant == "counter_flap":
            rows.append(_row(t, ROW_M, lap if counter else None))               # 2 -> 1
            t += DT
            rows.append(_row(t, 2 * ROW_M, lap + 1 if counter else None))       # 1 -> 2 again
            t += DT
        else:                                            # pragma: no cover
            raise AssertionError(variant)
        t -= DT                                          # the loop's own first row follows
    return rows


def complete_laps(boundaries):
    """Every boundary that ends at a crossing; the last is dropped when the recording stopped mid-lap."""
    return boundaries[:-1] if boundaries and boundaries[-1].type == "in" else boundaries


@pytest.mark.parametrize("variant", ["clean", "counter_lag", "duplicate_frame", "counter_flap"])
def test_no_phantom_lap_after_a_crossing(variant: str) -> None:
    rows = stream(4, variant=variant, counter=(variant != "duplicate_frame_no_counter"))
    boundaries = split_laps(rows, TRACK_M)
    laps = complete_laps(boundaries)
    times = [round(boundary.time_s, 3) for boundary in laps]
    assert len(laps) == 4, f"{variant}: {len(laps)} laps instead of 4: {times}"
    assert min(times) > 5.0, f"{variant}: a lap of {min(times)} s is a duplicate crossing: {times}"
    for boundary in laps:
        assert boundary.end_idx - boundary.start_idx + 1 > ROWS_PER_LAP // 2


def test_a_duplicated_crossing_frame_without_a_lap_counter() -> None:
    """The SimHub bridge before contract 1.5 had no counter at all (CHANGELOG 0.1.27)."""
    rows = stream(4, variant="duplicate_frame", counter=False)
    laps = complete_laps(split_laps(rows, TRACK_M))
    times = [round(boundary.time_s, 3) for boundary in laps]
    assert len(laps) == 4 and min(times) > 5.0, times


def test_a_lap_boundary_still_needs_a_wrap_and_not_a_short_step() -> None:
    """The old floor is untouched: 30 m -> 10 m is noise, not a crossing.

    `split_laps` always appends the lap the recording stopped in, so three rows give one boundary —
    the point is that there is no *second* one, i.e. no crossing between 29 m and 10 m.
    """
    rows = [_row(0.0, 29.0, None), _row(DT, 10.0, None), _row(2 * DT, 11.0, None)]
    assert len(split_laps(rows, 100.0)) == 1
    assert MIN_WRAP_FROM_M > 30.0


@pytest.mark.parametrize("variant", ["clean", "counter_lag"])
def test_the_complete_laps_are_all_the_track_length(variant: str) -> None:
    """The fix drops a duplicate boundary; it must not move a real one."""
    rows = stream(3, variant=variant)
    laps = complete_laps(split_laps(rows, TRACK_M))
    for boundary in laps:
        covered = rows[boundary.end_idx]["lap_dist_m"] - rows[boundary.start_idx]["lap_dist_m"]
        assert covered > TRACK_M - 5.0
