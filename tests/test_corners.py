"""`analysis/corners.py`.

Run from the repo root. Every real-data test uses the driver's own 2026-11-29 Nordschleife recording
under `sessions/` on the rig or `.scratch/rig/` in this checkout — `tests/real_drives.py` finds
either — and **skips** only when it is in neither (it is 42 MB and not shipped); the synthetic
circuit tests always run.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest
from real_drives import drive, lap, lap_numbers, require, require_stream

ROOT = Path(__file__).resolve().parents[1]

from core.csvio import read_raw                              # noqa: E402

from analysis.corners import (                                # noqa: E402
    CornerParams,
    corners_for_lap,
    curvature_agreement,
    curvature_from_position,
    detect_corners,
    detect_corners_detailed,
    detect_lap,
    detect_session,
    lap_grid,
)

RIG = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
TRACK_LENGTH_M = 25389.48
GEOMETRY = dict(game="AMS2", track="Nurburgring_2020", layout="Nordschleife_2025_24hr")


def _require_rig() -> None:
    require(RIG, "the 2026-11-29 11:34 recording")


@pytest.fixture(scope="module")
def laps() -> dict[int, list[dict]]:
    """The four laps of the recording, through the app's reader: text here, records on the rig."""
    _require_rig()
    return {n: lap(RIG, n)[1] for n in lap_numbers(RIG)[:4] or (1, 2, 3, 4)}


@pytest.fixture(scope="module")
def found(laps) -> object:
    return detect_session(laps, track_length_m=TRACK_LENGTH_M, **GEOMETRY)


# --------------------------------------------------------------------------------------
# The real recording: what the detector finds
# --------------------------------------------------------------------------------------

def test_corner_count_on_the_nordschleife(found):
    """Requirement (c): ~20.8 km of Nordschleife plus the GP loop, so well over 100 corners."""
    assert 80 <= len(found.corners) <= 130, len(found.corners)
    assert 80 <= len(found.corners), "a 25.4 km lap with under 80 corners is under-detection"
    funnel = [note for note in found.unsupported if note.startswith("corner funnel")]
    assert funnel, "the funnel of peaks -> merged -> rejected -> numbered is reported (§13 D2)"


def test_first_ten_corners_have_entry_apex_exit(found):
    """Requirement (c): list the first 10 with their entry distance."""
    first = found.corners[:10]
    assert len(first) == 10
    entries = [c.start_m for c in first]
    assert entries == sorted(entries), entries
    for c in first:
        assert 0.0 <= c.start_m < c.apex_m <= c.end_m <= TRACK_LENGTH_M + 1.0
        e = found.evidence[c.corner_id]
        assert e["radius_min_m"] is not None and e["radius_min_m"] <= 400.0
        assert e["heading_change_deg"] >= 8.0


def test_partition_within_a_session_is_identical_for_every_lap(found, laps):
    """Requirement (a): lap 2, lap 3 and the out-lap carry the same corner numbers."""
    numbers = found.numbers()
    assert numbers == list(range(1, len(numbers) + 1))
    for lap_number in (1, 2, 3):
        mapped = corners_for_lap(found, laps[lap_number])
        assert [c.number for c in mapped] == numbers, lap_number
        assert [c.corner_id for c in mapped] == [c.corner_id for c in found.corners]


def test_numbering_is_keyed_by_distance_not_by_row_index(found, laps):
    """Halving the sample rate must not renumber the track."""
    thinned = detect_lap(laps[3][::2], number=3, track_length_m=TRACK_LENGTH_M)
    assert abs(len(thinned.corners) - len(found.corners)) <= 0.15 * len(found.corners)
    assert abs(len(laps[3][::2]) - len(laps[3])) > 9000   # the rows really are different


def test_independent_detection_per_lap_recovers_most_corners(found, laps):
    """Detecting each lap on its own (not via the canonical line) mostly lands on the same corners.

    The agreement is not perfect and is not asserted to be: two laps of the same track differ in
    line by a metre or two, so a corner whose heading change sits within a degree of the threshold
    can pass on one line and fail on the other.  §6 fixes the answer by detecting once and mapping
    by distance band (`test_partition_within_a_session_is_identical_for_every_lap`); this test is the
    size of that margin.
    """
    for lap_number in (2, 3):
        single = detect_lap(laps[lap_number], number=lap_number, track_length_m=TRACK_LENGTH_M)
        matched = _matched(found.corners, single.corners, tolerance_m=25.0)
        assert matched >= 0.75 * len(found.corners), (lap_number, matched, len(single.corners))


def test_curvature_from_the_line_agrees_with_the_games_yaw_rate(laps):
    """The primary path is audited against physics the game publishes: yaw_rate_dps / speed."""
    grid = lap_grid(laps[3], number=3, length_m=TRACK_LENGTH_M)
    kappa = curvature_from_position(grid.channel("x_m"), grid.channel("z_m"))
    report = curvature_agreement(kappa, grid.channel("yaw_rate_dps"), grid.channel("speed_kmh"))
    assert report["n"] > 10_000
    assert report["r"] is not None and report["r"] > 0.90, report
    assert report["residual_std"] is not None and report["residual_std"] < 0.003, report


def test_flat_out_kinks_are_not_numbered(found):
    """Requirement (b): a kink is rejected on geometry, and the count is reported."""
    for corner in found.corners:
        e = found.evidence[corner.corner_id]
        assert e["radius_min_m"] <= 400.0, (corner.number, e["radius_min_m"])
        assert e["heading_change_deg"] >= 8.0, (corner.number, e["heading_change_deg"])
        assert e["length_m"] >= 15.0 - 1e-9, (corner.number, e["length_m"])
    assert found.kinks, "the Nordschleife has kinks; a detector that rejects none is not testing"
    for kink in found.kinks:
        assert kink["reason"] in ("radius", "length", "heading", "prominence")
    # the geometric rule is not a restatement of "where the driver braked": some rejected kinks were
    # flat out, and some numbered corners were flat out too
    assert any(k.get("flat_out") for k in found.kinks)
    assert any(found.evidence[c.corner_id]["flat_out"] for c in found.corners)


def test_zones_partition_each_corner(found):
    for corner in found.corners:
        zones = corner.zones
        assert set(zones) == {"braking", "apex", "exit"}
        braking, apex, exit_ = zones["braking"], zones["apex"], zones["exit"]
        assert braking[0] == pytest.approx(corner.start_m)
        assert exit_[1] == pytest.approx(corner.end_m)
        assert braking[0] <= braking[1] == apex[0] <= apex[1] == exit_[0] <= exit_[1]
        assert braking[0] <= corner.apex_m <= exit_[1]


def test_corner_windows_do_not_overlap(found):
    previous = -math.inf
    for corner in found.corners:
        assert corner.start_m >= previous - 1e-6, (corner.number, corner.start_m, previous)
        previous = corner.end_m


def test_sections_group_the_corners_without_losing_one(found):
    """A 100+ corner track needs grouping; every corner belongs to exactly one section."""
    seen: list[int] = []
    for section in found.sections:
        assert section["start_m"] <= section["end_m"]
        seen.extend(section["corners"])
    assert seen == found.numbers()
    assert 2 <= len(found.sections) <= 20


def test_partial_lap_is_left_out_of_the_canonical_line(found):
    assert any("laps [4]" in note for note in found.unsupported), found.unsupported
    assert found.length_m == pytest.approx(TRACK_LENGTH_M, rel=1e-6)


def test_detection_is_deterministic(laps):
    a = detect_session(laps, track_length_m=TRACK_LENGTH_M)
    b = detect_session(laps, track_length_m=TRACK_LENGTH_M)
    assert [(c.number, c.start_m, c.apex_m, c.end_m) for c in a.corners] == \
           [(c.number, c.start_m, c.apex_m, c.end_m) for c in b.corners]


# --------------------------------------------------------------------------------------
# Degraded input (§13 D2, D4)
# --------------------------------------------------------------------------------------

def test_no_position_falls_back_to_yaw_and_says_so(laps):
    stripped = {n: [dict(row, x_m=None, z_m=None) for row in laps[n]] for n in (1, 2, 3)}
    fallback = detect_session(stripped, track_length_m=TRACK_LENGTH_M)
    assert fallback.method == "yaw"
    assert any(note.startswith("position:") for note in fallback.unsupported)
    reference = detect_session(laps, track_length_m=TRACK_LENGTH_M)
    assert len(fallback.corners) >= 0.5 * len(reference.corners)
    matched = _matched(reference.corners, fallback.corners, tolerance_m=25.0)
    assert matched >= 0.6 * len(reference.corners), matched


def test_no_position_and_no_yaw_reports_and_returns_nothing(laps):
    stripped = {1: [dict(row, x_m=None, z_m=None, yaw_rate_dps=None) for row in laps[1]]}
    empty = detect_session(stripped, track_length_m=TRACK_LENGTH_M)
    assert empty.corners == []
    assert any("yaw_rate_dps" in note for note in empty.unsupported)


def test_no_distance_channel_is_unsupported(laps):
    stripped = {1: [dict(row, lap_dist_m=None) for row in laps[1]]}
    empty = detect_session(stripped, track_length_m=TRACK_LENGTH_M)
    assert empty.corners == []
    assert any("lap_dist_m" in note for note in empty.unsupported)


# --------------------------------------------------------------------------------------
# Nothing here assumes one track or one car (requirement d)
# --------------------------------------------------------------------------------------

def _stadium_rows(radius_m: float, straight_m: float, *, lateral_offset_m: float = 0.0,
                  speed_kmh: float = 100.0) -> list[dict]:
    """A closed stadium circuit: straight, left semicircle, straight, right semicircle.

    Built by integrating the heading, so the geometry is exact and the lap closes on itself — no
    seam for the detector to trip over.  The only difference between two calls with different
    `radius_m` is how tight the two bends are.
    """
    # Both ends turn the same way (a closed loop's total turning is 360 degrees, so a left and a right
    # semicircle would not close), and the lap is cut in the middle of a straight: the detector reads
    # s = 0 as the start/finish line, and on this recording that line is on a straight too.
    half = straight_m / 2.0
    pieces: list[tuple[float, float]] = [
        (half, 0.0),
        (math.pi * radius_m, 1.0 / radius_m),
        (straight_m, 0.0),
        (math.pi * radius_m, 1.0 / radius_m),
        (half, 0.0),
    ]
    s_values: list[float] = []
    curvatures: list[float] = []
    s = 0.0
    for length, curvature in pieces:
        n = int(round(length))
        for _ in range(n):
            s_values.append(s)
            curvatures.append(curvature)
            s += 1.0
    kappa = np.array(curvatures)
    steps = np.diff(np.concatenate([[0.0], s_values])) if s_values else np.zeros(0)
    heading = np.cumsum(kappa * steps)
    x = np.cumsum(np.cos(heading) * steps)
    z = np.cumsum(np.sin(heading) * steps)
    if lateral_offset_m:
        x = x - lateral_offset_m * np.sin(heading)
        z = z + lateral_offset_m * np.cos(heading)
    v = speed_kmh / 3.6
    rows = []
    for i, distance in enumerate(s_values):
        rows.append({
            "t_s": distance / v,
            "lap_dist_m": distance,
            "x_m": float(x[i]),
            "z_m": float(z[i]),
            "speed_kmh": speed_kmh,
            "throttle": 1.0,
            "brake": 0.0,
            "clutch": 0.0,
            "steering": float(-kappa[i] * 2.7),
            "gear": 4,
            "rpm": 9000.0,
            "max_rpm": 12000.0,
            "lat_g": float(kappa[i] * v * v / 9.81),
            "long_g": 0.0,
            "yaw_rate_dps": float(math.degrees(kappa[i] * v)),
            "lap_valid": 1,
        })
    return rows


def test_a_stadium_circuit_has_exactly_two_corners():
    tight = detect_lap(_stadium_rows(50.0, 300.0), number=1, track_length_m=None)
    assert len(tight.corners) == 2, [c.corner_id for c in tight.corners]
    directions = [c.direction for c in tight.corners]
    assert directions == ["left", "left"], directions
    first, second = tight.corners
    # the apex sits in the middle of each semicircle, to within a few metres
    arc = math.pi * 50.0
    assert first.apex_m == pytest.approx(150.0 + arc / 2.0, abs=8.0)
    assert second.apex_m == pytest.approx(150.0 + arc + 300.0 + arc / 2.0, abs=8.0)


def test_a_gentle_bend_is_not_a_corner_on_another_track():
    """The same code, radius 2 000 m: a bend the driver would not call a corner is not numbered."""
    wide = detect_lap(_stadium_rows(2000.0, 300.0), number=1, track_length_m=None)
    assert wide.corners == []
    # ... and it is not silently dropped: the funnel says the line held no curvature maximum at all
    # above the corner threshold (radius 400 m), which is the reason there is nothing to number
    assert wide.unsupported, wide.unsupported
    assert any("0 curvature maxima" in note for note in wide.unsupported), wide.unsupported


def test_a_different_line_does_not_renumber_the_corners():
    """A line 5 m to the inside is still the same two corners (§6: a different line cannot renumber)."""
    inner = detect_lap(_stadium_rows(50.0, 300.0, lateral_offset_m=5.0), number=1, track_length_m=None)
    assert [c.number for c in inner.corners] == [1, 2]
    assert [c.direction for c in inner.corners] == ["left", "left"]


def test_both_directions_are_detected_on_the_real_track(found):
    """The sign convention of the line (positive curvature = left) is the one C2/C6 confirmed."""
    directions = {c.direction for c in found.corners}
    assert directions == {"left", "right"}
    left = [c for c in found.corners if c.direction == "left"]
    right = [c for c in found.corners if c.direction == "right"]
    assert len(left) > 20 and len(right) > 20, (len(left), len(right))


# --------------------------------------------------------------------------------------
# The integration surface analysis/report.py calls
# --------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def raw_rows():
    """The unlatched stream's rows — a drive converted from an intact stream no longer has it."""
    _require_rig()
    return read_raw(require_stream(RIG, "the 2026-11-29 11:34 recording"))[1]


def test_detect_corners_on_raw_rows_matches_the_lap_files(raw_rows, found):
    """`report.py` passes every raw row of the session, with the game's own lap counter, which §6
    measures to be wrong (the out-lap shares counter 1 with lap 1).  The split is by distance."""
    detailed = detect_corners_detailed(raw_rows, track_length_m=0.0, **GEOMETRY)
    assert len(detailed.corners) == len(found.corners), (
        len(detailed.corners), len(found.corners))
    # F3 split the 1134 raw stream at its restart, so the raw path's reference is lap 4 (the same
    # 482.2 s lap the folder calls lap 3); the corner set is compared, not the index
    assert detailed.reference_lap == 4
    rows = detect_corners(raw_rows, track_length_m=0.0, **GEOMETRY)
    assert len(rows) == len(found.corners)
    assert [row["number"] for row in rows] == list(range(1, len(rows) + 1))
    assert json.dumps(rows), "the corner dicts have to survive JSON (they are served to the page)"
    first = rows[0]
    assert set(first) >= {"corner_id", "number", "start_m", "apex_m", "end_m", "zones"}
    assert first["zones"]["braking"][0] == pytest.approx(first["start_m"])


# --------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------

def _matched(reference, other, *, tolerance_m: float) -> int:
    """How many of `reference` have a corner in `other` within `tolerance_m` (one-to-one by apex)."""
    used: set[int] = set()
    hits = 0
    for corner in reference:
        best, best_distance = None, tolerance_m
        for candidate in other:
            if candidate.number in used:
                continue
            distance = abs(candidate.apex_m - corner.apex_m)
            if distance < best_distance:
                best, best_distance = candidate.number, distance
        if best is not None:
            used.add(best)
            hits += 1
    return hits
