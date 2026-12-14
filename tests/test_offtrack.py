"""Tests for `analysis/offtrack.py` — C7's tolerated off-track moments, on the real drives.

Run from the repo root:

    python3 -m pytest tests/test_offtrack.py -q

Two kinds of test, as `tests/test_mistakes.py` does:

* **the real recordings.** The 16:03 drive's `lap_013` is the lap the rig names (212 rows with two
  or more wheels off the road; four wheels on the grass out of the GP loop); the 11:34 drive is the
  clean reference and has to stay nearly silent; and the pit lane, which the car crosses on nine
  laps of the first drive, must never become a coaching finding.
* **injected surfaces.** A synthetic lap whose terrain channel is set by hand, so each rule is shown
  to fire — and each thing that must *not* fire (a kerb, a rumble strip, a drain, one glitched row)
  is shown to stay quiet.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest
from real_drives import drive, needs, require

HERE = Path(__file__).resolve().parent
REPO = HERE.parent                         # .../repo (tests/ is one below it)
RIG16 = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
RIG11 = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
TRACK_M = 25389.482421875

if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from analysis import offtrack                       # noqa: E402
from analysis.mistakes import lap_from_rows, load_lap, _DistanceTime  # noqa: E402

needs_rig = needs(RIG16, "the 2026-11-29 16:03 drive")


# ------------------------------------------------------------------------------------------ helpers
def synthetic(windows, *, seconds: float = 10.0, dt: float = 0.02,
              speed_kmh: float = 100.0, base: int = 0, number: int = 1):
    """A lap whose four terrain channels are set by hand.

    `windows = {(t_from, t_to): {"fl": 7, "fr": 7}}` — codes outside every window are `base`.
    Distance is uniform at `speed_kmh`, so `lap_dist_m` is a measured, monotone channel.
    """
    n = int(round(seconds / dt))
    t = np.arange(n) * dt
    metres = speed_kmh / 3.6 * t
    rows = []
    for i in range(n):
        row = {"t_s": float(t[i]), "lap_dist_m": float(metres[i]), "speed_kmh": speed_kmh,
               "lap_valid": 1}
        for wheel in offtrack.WHEELS:
            row[f"terrain_{wheel}"] = float(base)
        for (start, end), codes in windows.items():
            if start <= t[i] <= end:
                for wheel, code in codes.items():
                    row[f"terrain_{wheel}"] = float(code)
        rows.append(row)
    return lap_from_rows(number, rows)


def fast_reference(lap, *, fraction: float = 0.5):
    """The same lap's distance channel covered `fraction` times as fast: every stretch costs time."""
    return lap_from_rows(lap.number + 100, [
        {"t_s": float(t) * fraction, "lap_dist_m": float(d), "speed_kmh": 200.0}
        for t, d in zip(lap.t, lap.d)])


# ------------------------------------------------------------------------------- injected surfaces
def test_kerbs_rumbles_drains_and_bumpy_road_are_not_off_track():
    """A car that runs over every kerb, rumble strip and drain on the lap has not left the circuit."""
    lap = synthetic({
        (1.0, 2.0): {"fl": 10, "fr": 10},          # RUMBLE_STRIPS
        (3.0, 4.0): {"fl": 40, "fr": 41},          # B1/B2RUMBLES
        (5.0, 6.0): {"rl": 11, "rr": 11},          # DRAINS
        (7.0, 8.0): {"fl": 3, "fr": 3, "rl": 3, "rr": 3},   # BUMPY_ROAD2
        (8.5, 9.0): {"fl": 0, "fr": 0},
    })
    report = offtrack.find_excursions(lap, track_length_m=TRACK_M)
    assert report.excursions == []
    assert report.pit_lane == []
    assert report.wheel_samples == 0
    assert any("no wheel left the racing surface" in note for note in report.summary)


def test_grass_is_found_named_and_counted_with_the_wheels_that_left_the_road():
    lap = synthetic({(4.0, 5.0): {"fl": 7, "rl": 7}}, number=12)
    report = offtrack.find_excursions(lap, track_length_m=TRACK_M)
    assert len(report.excursions) == 1
    excursion = report.excursions[0]
    assert excursion.surface == "the grass"
    assert excursion.surface_code == 7
    assert excursion.wheels_max == 2
    assert set(excursion.wheels_mostly) == {"fl", "rl"}
    assert excursion.duration_s == pytest.approx(1.0, abs=0.05)
    # 100 km/h for one second is 27.8 m: the distance range and the duration agree
    assert excursion.span_m == pytest.approx(27.8, abs=1.0)
    assert "two left wheels" in excursion.sentence
    assert "the grass" in excursion.sentence
    assert " up to 100 km/h" in excursion.sentence
    # the pit-lane test must not eat a stretch in the middle of the lap
    assert not excursion.pit


def test_every_loose_or_illegal_surface_is_named():
    cases = {8: "the gravel", 26: "the grasscrete", 46: "the paved run-off",
             47: "the illegal strip", 49: "the illegal paint"}
    for code, name in cases.items():
        lap = synthetic({(4.0, 5.0): {"fl": code, "fr": code}}, number=3)
        report = offtrack.find_excursions(lap, track_length_m=TRACK_M)
        assert len(report.excursions) == 1, name
        assert report.excursions[0].surface == name
        assert name in report.excursions[0].sentence


def test_an_unknown_terrain_code_is_reported_not_guessed():
    lap = synthetic({(4.0, 5.0): {"fl": 50, "fr": 50, "rl": 50, "rr": 50}}, number=4)
    report = offtrack.find_excursions(lap, track_length_m=TRACK_M)
    assert report.excursions == []
    assert any("50" in note for note in report.unsupported)


def test_one_glitched_row_is_not_an_excursion():
    """CONTRACT §13 D5: a single bad frame must not become a sentence."""
    lap = synthetic({}, number=5)
    rows = [{"t_s": float(t), "lap_dist_m": float(d), "speed_kmh": 100.0,
             "terrain_fl": 7.0 if i == 200 else 0.0, "terrain_fr": 0.0,
             "terrain_rl": 0.0, "terrain_rr": 0.0}
            for i, (t, d) in enumerate(zip(lap.t, lap.d))]
    report = offtrack.find_excursions(lap_from_rows(5, rows), track_length_m=TRACK_M)
    assert report.excursions == []
    assert any("not reported" in note for note in report.summary)


def test_a_lap_file_without_terrain_says_so():
    rows = [{"t_s": float(t), "lap_dist_m": float(d), "speed_kmh": 100.0}
            for t, d in zip(np.arange(0, 5, 0.02), np.arange(0, 5, 0.02) * 27.8)]
    report = offtrack.find_excursions(lap_from_rows(6, rows), track_length_m=TRACK_M)
    assert report.excursions == []
    assert report.unsupported and "terrain_fl" in report.unsupported[0]


def test_four_wheels_off_is_high_confidence_and_one_wheel_is_a_brush():
    four = offtrack.find_excursions(
        synthetic({(4.0, 5.0): {"fl": 7, "fr": 7, "rl": 7, "rr": 7}}),
        track_length_m=TRACK_M)
    assert four.excursions[0].wheels_max == 4
    assert four.excursions[0].confidence == "high"
    assert "four wheels on the grass" in four.excursions[0].sentence.lower()

    one = offtrack.find_excursions(
        synthetic({(4.0, 4.3): {"fl": 7}}), track_length_m=TRACK_M)
    assert one.excursions[0].confidence == "low"
    assert "left front wheel" in one.excursions[0].sentence
    assert "brush of the surface" in one.excursions[0].sentence


def test_the_cost_is_positive_against_a_faster_reference_and_absent_without_one():
    lap = synthetic({(4.0, 5.0): {"fl": 7, "fr": 7}}, number=7)
    reference = fast_reference(lap, fraction=0.5)
    priced = offtrack.find_excursions(lap, reference, track_length_m=TRACK_M)
    assert priced.excursions[0].cost_s == pytest.approx(0.5, abs=0.06)   # 1.0 s against 0.5 s
    assert "costing +0.50 s against lap 107" in priced.excursions[0].sentence

    alone = offtrack.find_excursions(lap, track_length_m=TRACK_M)
    assert alone.excursions[0].cost_s is None
    assert "no reference lap to compare with" in alone.excursions[0].sentence


def test_the_finding_carries_its_own_kind_and_the_event_in_evidence():
    """`kind` is `off_track` — the word CONTRACT §7 has to gain (§14 bump) — not a borrowed one."""
    assert offtrack.KIND == "off_track"
    lap = synthetic({(4.0, 5.0): {"fl": 7, "fr": 7}}, number=8)
    report = offtrack.find_excursions(lap, fast_reference(lap), track_length_m=TRACK_M)
    flags = report.flags
    assert len(flags) == 1
    payload = flags[0].to_dict()
    assert payload["kind"] == "off_track"
    assert payload["evidence"]["event"] == "off_track"
    assert payload["evidence"]["message_key"] == "off_track"
    assert payload["evidence"]["surface"] == "the grass"
    assert payload["cost_s"] is not None and payload["cost_s"] > 0
    assert payload["distance_m"] == pytest.approx(report.excursions[0].start_m, abs=0.1)
    from analysis.report import rank_flags
    assert rank_flags([payload], limit=3) == [payload]


def test_a_brush_that_cost_nothing_is_still_shown_while_a_line_offset_would_not_be():
    """Why the kind matters: E4 drops a zero-cost `line_offset`, an incident must survive."""
    from analysis.report import rank_flags

    lap = synthetic({(4.0, 4.25): {"fl": 7}}, number=9)      # one wheel, 0.25 s: no cost to measure
    payload = offtrack.find_excursions(lap, track_length_m=TRACK_M).flags[0].to_dict()
    assert payload["cost_s"] is None
    assert rank_flags([payload]) == [payload]
    assert rank_flags([dict(payload, kind="line_offset")]) == []


def test_the_pit_lane_is_separated_from_the_excursions():
    """A lap that starts in the box at 297.6 m and drives out over the run-off at 40 km/h."""
    rows = []
    for i, t in enumerate(np.arange(0.0, 12.0, 0.02)):
        speed = 0.0 if t < 2.0 else min(40.0, (t - 2.0) * 20.0)
        d = 297.6 + max(0.0, (t - 2.0)) * 8.0
        row = {"t_s": float(t), "lap_dist_m": d, "speed_kmh": speed, "lap_valid": 1}
        code = 46.0 if 4.0 <= t <= 6.0 else 0.0          # pit exit over the run-off surface
        for wheel in offtrack.WHEELS:
            row[f"terrain_{wheel}"] = code
        rows.append(row)
    report = offtrack.find_excursions(lap_from_rows(9, rows), track_length_m=TRACK_M)
    assert report.excursions == []
    assert len(report.pit_lane) == 1
    assert report.pit_lane[0].pit
    assert report.pit_lane[0].cost_s is None
    assert report.pit_lane[0].sentence.startswith("In the pit lane:")
    assert report.flags == []


# ------------------------------------------------------------------------------------ the real data
@pytest.fixture(scope="module")
def crash_drive():
    require(RIG16, "the 2026-11-29 16:03 drive")
    laps = {number: load_lap(RIG16 / "laps" / f"lap_{number:03d}.csv", number)
            for number in (2, 6, 8, 12, 13, 10)}
    return laps, laps[10]


@pytest.fixture(scope="module")
def clean_drive():
    require(RIG11, "the 2026-11-29 11:34 drive")
    return {number: load_lap(RIG11 / "laps" / f"lap_{number:03d}.csv", number)
            for number in (1, 2, 3, 4)}


@needs_rig
def test_lap_013_of_the_crash_drive_is_explained(crash_drive):
    """The rig's own lap: four wheels on the grass out of the GP loop, then two more moments."""
    laps, reference = crash_drive
    report = offtrack.find_excursions(laps[13], reference, track_length_m=TRACK_M)
    assert len(report.excursions) == 4
    assert all(not excursion.pit for excursion in report.excursions)

    grass = [e for e in report.excursions if e.surface == "the grass"]
    assert len(grass) == 2
    big = min(grass, key=lambda e: e.start_m)          # the GP-loop moment, not the last corner
    assert 24_900 <= big.start_m <= 24_910
    assert 24_950 <= big.end_m <= 24_960
    assert big.wheels_max == 4
    assert big.confidence == "high"
    assert big.duration_s == pytest.approx(2.13, abs=0.15)
    assert big.cost_s is not None and 0.2 < big.cost_s < 0.8
    assert "four wheels on the grass" in big.sentence.lower()
    assert "costing +0.41 s against lap 10" in big.sentence

    run_off = [e for e in report.excursions if e.surface == "the paved run-off"]
    assert len(run_off) == 1
    assert 25_060 <= run_off[0].start_m <= 25_075
    assert run_off[0].cost_s is not None and run_off[0].cost_s > 1.0

    # the rig counts 212 rows with two or more wheels off this lap; the reported excursions hold
    # them all (a handful more rows have a single wheel off)
    assert sum(e.metrics["rows"] for e in report.excursions) >= 200
    assert report.wheel_samples >= 700


@needs_rig
def test_the_pit_lane_is_never_a_finding_on_the_crash_drive(crash_drive):
    """Nine laps cross the pit lane at 300 m; none of them may produce a coaching finding there."""
    laps, reference = crash_drive
    for number in (2, 6, 8, 12):
        report = offtrack.find_excursions(laps[number], reference, track_length_m=TRACK_M)
        for excursion in report.excursions:
            inside = 280.0 <= excursion.start_m <= 330.0
            assert not (inside and excursion.speed_kmh <= 80.0), (number, excursion.sentence)
    # lap 6 starts in the pit lane at -1 m, stops in the box and drives out: four pit stretches
    six = offtrack.find_excursions(laps[6], reference, track_length_m=TRACK_M)
    assert len(six.pit_lane) == 4
    assert all(excursion.cost_s is None for excursion in six.pit_lane)
    assert all(excursion.sentence.startswith("In the pit lane:") for excursion in six.pit_lane)


@needs_rig
def test_the_clean_drive_stays_nearly_silent(clean_drive):
    """The 11:34 reference drive: no four-wheel moment, nothing that lasts, barely any grass."""
    total = 0
    samples = 0
    for number, lap in sorted(clean_drive.items()):
        reference = None if number == 3 else clean_drive[3]
        report = offtrack.find_excursions(lap, reference, track_length_m=TRACK_M)
        total += len(report.excursions)
        samples += report.wheel_samples
        for excursion in report.excursions:
            assert excursion.wheels_max <= 2, (number, excursion.sentence)
            assert excursion.duration_s <= 1.0, (number, excursion.sentence)
    assert total <= 8
    assert samples <= 320


@needs_rig
def test_the_reference_lap_of_the_clean_drive_has_no_grass_moment(clean_drive):
    """Lap 3 of the clean drive: three brushes, the longest 0.48 s, none with three wheels off."""
    lap3 = clean_drive[3]
    report = offtrack.find_excursions(lap3, track_length_m=TRACK_M)
    grass = [e for e in report.excursions if e.surface == "the grass"]
    assert all(e.duration_s < 0.25 for e in grass)      # one wheel over a seam, not a moment
    assert all(e.duration_s < 0.5 for e in report.excursions)
    assert all(e.wheels_max <= 2 for e in report.excursions)
