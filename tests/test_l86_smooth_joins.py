"""LOCAL FIX L86 — a join whose two lines touch is drawn smooth, not as a step.

The driver, 2026-12-12: *"can we do spline smoothing to join them without kinks but a smooth
transition?"* and *"use quintic and only if it fails ..., have a condition to switch to cubic for that
section of join"*. Measured on a copy of the rig's pool before this was built: 133 joins on 38 drawn
lines were a step (typically 0.29 m, the largest 1.18 m) and 34 of them read as a kink; spread, they are
166 smooth joins (98 quintic, 68 cubic, none outside the rule) and 1 kink is left (a join with no band).

What is held here, with no drive on disk:

* a touching meeting is spread (`kind="blend"`, `from_closest`), quintic where the quintic passes the
  direction rule over the run and cubic only where it does not — and then it says why (`curve_note`);
* the run is the shortest that passes, so a shorter run fails both curves;
* where no run of `BLEND_MIN_M` fits, the step is drawn exactly as before L86;
* the quintic's angle is `atan(15/8 · gap / run)`.
"""

from __future__ import annotations

import math

import pytest
from test_g48_jumps import _straight_band

from core import ideal_joins


class _Parallel:
    """A line along +x, `offset` metres to the side: two of these touch everywhere and never cross."""

    def __init__(self, offset: float):
        self.offset = float(offset)

    def at(self, channel: str, distance: float):
        if channel == "x_m":
            return float(distance)
        if channel == "z_m":
            return self.offset
        return None


def _join(gap: float, **kwargs) -> dict:
    return ideal_joins.switch(400.0, _Parallel(0.0), _Parallel(gap), bands=[_straight_band()], **kwargs)


def _allowed(answer: dict) -> float:
    return float(answer["source_turn_deg"]) + ideal_joins.DIRECTION_FLOOR_DEG


def test_the_quintic_angle_is_fifteen_eighths_of_the_gap_over_the_run() -> None:
    assert ideal_joins.drift_deg_quintic(0.3, 20.0) == pytest.approx(
        math.degrees(math.atan(1.875 * 0.3 / 20.0)))
    assert ideal_joins.drift_deg_quintic(0.3, 20.0) > ideal_joins.drift_deg(0.3, 20.0)
    assert ideal_joins.drift_deg_quintic(0.3, 0.0) == 90.0


def test_a_touching_join_is_spread_not_stepped() -> None:
    answer = _join(0.2)
    assert answer["kind"] == "blend" and answer["from_closest"] is True, answer
    assert answer["meet_pair_m"] == pytest.approx(0.2, abs=0.01), answer
    assert answer["residual_m"] == pytest.approx(0.2, abs=0.01), answer
    assert answer["blend_shift_m"] == pytest.approx(0.0, abs=0.01), answer
    assert answer["blend_from_m"] < 400.0 < answer["blend_to_m"], answer
    assert answer["rule_met"] is True and answer["rule_note"] is None, answer


def test_the_quintic_is_used_where_it_passes() -> None:
    answer = _join(0.01)
    assert answer["curve"] == "quintic" and answer["curve_note"] is None, answer
    run = float(answer["blend_to_m"]) - float(answer["blend_from_m"])
    assert run == pytest.approx(ideal_joins.BLEND_MIN_M), answer
    assert ideal_joins.drift_deg_quintic(answer["residual_m"], run) <= _allowed(answer)
    assert answer["drift_deg"] == pytest.approx(ideal_joins.drift_deg_quintic(0.01, run), abs=0.01)


def test_the_cubic_is_used_only_where_the_quintic_fails_over_the_same_run_and_it_says_so() -> None:
    answer = _join(0.2)                      # a dead straight: only the 0.25° floor is allowed
    run = float(answer["blend_to_m"]) - float(answer["blend_from_m"])
    gap = float(answer["residual_m"])
    if answer["curve"] == "cubic":
        assert ideal_joins.drift_deg_quintic(gap, run) > _allowed(answer) >= ideal_joins.drift_deg(gap, run)
        assert answer["curve_note"] and "quintic" in answer["curve_note"] and "cubic" in answer["curve_note"]
    else:
        assert answer["curve"] == "quintic" and answer["curve_note"] is None, answer
    # ... and the run is the shortest that passes: one step shorter, neither curve would
    shorter = run - ideal_joins.BLEND_STEP_M
    if shorter >= ideal_joins.BLEND_MIN_M:
        assert ideal_joins.drift_deg(gap, shorter) > _allowed(answer), answer


def test_with_no_room_for_a_run_the_step_is_drawn_as_before() -> None:
    answer = _join(0.2, floor_m=392.0, ceiling_m=408.0)   # a window of 15 m: no 20 m run fits
    assert answer["kind"] == "closest", answer
    assert answer["d_after"] is not None and answer["blend_from_m"] is None, answer
    assert "curve" not in answer, answer
