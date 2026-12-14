"""Exact closed circuits for the corner detector — the case that failed only on the rig.

`test_a_stadium_circuit_has_exactly_two_corners` came back with 1 corner on the rig (numpy 2.5.5) and
2 here (2.5.3). The cause was not numpy: `_prune_peaks` treated "same sign of curvature" as "same
corner", so it could delete the shallower of two bends that a straight separates — and on a perfectly
symmetric circuit "the shallower" is decided by the last digit of a `pinv`. The oval below is the
deterministic version of the same defect: with a 50 m bend at one end and a 200 m bend at the other,
the 200 m peak was *always* the one dropped.

The circuits are exact, so a lap
closes to 1e-13 and the answer cannot depend on floating-point luck.
"""

from __future__ import annotations

import pytest

import geometries as G
from analysis.corners import detect_lap


def _corners(rows: list[dict]) -> list:
    found = detect_lap(rows, number=1, track_length_m=None)
    return list(getattr(found, "corners", found))


def test_an_oval_with_two_different_radii_is_two_corners() -> None:
    """The deterministic form of the rig's failure: no symmetry, no tie, and the old code said 1."""
    corners = _corners(G.oval_rows(50.0, 200.0))
    assert len(corners) == 2
    assert all(c.direction == "left" for c in corners)


def test_a_bend_through_the_start_line_is_one_corner_not_two_fragments() -> None:
    """The seam is a property of where the lap is cut, not of the track."""
    corners = _corners(G.stadium_rows(50.0, 300.0, start_m=78))
    assert len(corners) == 2, "a corner cut by the start line became two pieces"


def test_a_figure_of_eight_has_a_left_and_a_right_corner() -> None:
    corners = _corners(G.figure_eight_rows(40.0))
    assert len(corners) == 2
    assert {c.direction for c in corners} == {"left", "right"}


def test_a_circle_is_one_bend_and_a_gentle_ring_is_none() -> None:
    assert len(_corners(G.circle_rows(50.0))) == 1
    assert _corners(G.stadium_rows(2000.0, 300.0)) == []


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
def test_the_count_survives_a_jitter_of_the_line(seed: int) -> None:
    """The old detector's answer moved with 1e-9 m of position noise; the geometry must not."""
    import random

    rows = G.stadium_rows(50.0, 300.0)
    rng = random.Random(seed)
    for row in rows:
        for axis in ("x_m", "z_m"):
            if row.get(axis) is not None:
                row[axis] = float(row[axis]) + rng.uniform(-1e-9, 1e-9)
    assert len(_corners(rows)) == 2
