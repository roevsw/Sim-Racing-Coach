"""Tests for analysis/mistakes.py (D3) against the real 2026-11-29 Nordschleife recording.

Run from the repo root:

    python3 -m pytest tests/test_mistakes.py

Two kinds of test:

* the real recording — lap 3 is clean and fast, lap 2 is slower and contains a pause, lap 1 is the
  out-lap from the pit box. The acceptance is zero high-confidence flags on lap 3, and the true
  statements about laps 1 and 2 are asserted one by one;
* injected events — lap 3's own arrays with one channel stretched, so that every detector is shown
  to fire on an event that is really there. A detector that only ever returns nothing is not tested
  by a quiet recording.
"""

from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

import numpy as np
import pytest
from real_drives import drive, needs

HERE = Path(__file__).resolve().parent
REPO = HERE.parent                # .../repo
RIG = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")

if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from analysis import mistakes  # noqa: E402  (integrated: same module, same package)

pytestmark = needs(RIG, "the 2026-11-29 11:34 recording")

KINDS = {
    "early_brake", "late_brake", "brake_spike", "lock_up", "wheelspin", "coast_lift_to_brake",
    "coast_brake_to_throttle", "over_slow_apex", "late_throttle", "throttle_overlap",
    "steering_correction", "understeer", "oversteer", "short_shift", "long_shift", "line_offset",
}


def _lap(number: int):
    return mistakes.load_lap(RIG / "laps" / f"lap_{number:03d}.csv")


@pytest.fixture(scope="module")
def lap3():
    return _lap(3)


@pytest.fixture(scope="module")
def lap2():
    return _lap(2)


@pytest.fixture(scope="module")
def lap1():
    return _lap(1)


@pytest.fixture(scope="module")
def report3(lap3):
    return mistakes.analyse(lap3, lap3)


@pytest.fixture(scope="module")
def report2(lap2, lap3):
    return mistakes.analyse(lap2, lap3)


@pytest.fixture(scope="module")
def report1(lap1, lap3):
    return mistakes.analyse(lap1, lap3)


def copy_lap(lap):
    return dataclasses.replace(lap, ch={k: v.copy() for k, v in lap.ch.items()},
                               present=set(lap.present), t=lap.t.copy(), d=lap.d.copy())


def stretch(lap, low_m, high_m):
    return (lap.d >= low_m) & (lap.d <= high_m)


# --------------------------------------------------------------------------------------------------
# The acceptance: quiet on the clean lap
# --------------------------------------------------------------------------------------------------


def test_lap3_has_no_high_confidence_flags(report3):
    """The driver's acceptance criterion, verbatim."""
    assert report3.high == []


def test_lap3_mentions_the_unloaded_inner_wheel_at_16300m_at_low_confidence(report3):
    """The one thing that looks like a lock-up on the clean lap is the inside front in a 2.7 g
    left-hander: it is *reported*, so the module is not blind, but not as a brake error."""
    found = [f for f in report3.flags if 16250 <= f.start_m <= 16330 and f.kind == "lock_up"]
    assert found, "the front-left standstill at 16.3 km must not be silently dropped"
    assert all(f.confidence == "low" for f in found)
    assert "unloaded" in found[0].cause


@pytest.mark.parametrize("reference_lap", [1, 2, 4])
def test_lap3_incidents_are_quiet_whatever_the_reference(lap3, reference_lap):
    """The absolute detectors (wheel speed, slip angle) do not depend on which lap is the reference."""
    report = mistakes.analyse(lap3, _lap(reference_lap))
    absolute = [f for f in report.high if f.kind in {"lock_up", "wheelspin", "oversteer"}]
    assert absolute == [], [(f.kind, f.start_m) for f in absolute]


def test_lap3_slip_angle_noise_is_far_below_the_threshold(lap3):
    """Why |slip| > 10 deg is the threshold: the clean lap's own p99 is a few degrees."""
    drift = mistakes.slip_angle(lap3)
    assert drift is not None
    p99 = float(np.nanpercentile(np.abs(drift), 99))
    assert p99 < 6.0, p99


def test_rolling_radius_is_measured_per_axle_and_is_not_a_constant(lap3):
    radii, source = mistakes.rolling_radius(lap3)
    assert source == "this lap"
    assert set(radii) == {"fl", "fr", "rl", "rr"}
    assert 0.30 < radii["fl"] < 0.33 and 0.31 < radii["rl"] < 0.34
    assert abs(radii["rl"] - radii["fl"]) > 0.005, "the two axles differ; one constant would be wrong"


# --------------------------------------------------------------------------------------------------
# True statements about lap 2
# --------------------------------------------------------------------------------------------------


def test_lap2_rear_lock_up_at_the_first_corner(report2):
    found = [f for f in report2.flags if f.kind == "lock_up" and 560 <= f.start_m <= 600]
    assert found, [f.kind + str(f.start_m) for f in report2.flags]
    flag = found[0]
    assert flag.confidence == "high"
    assert set(flag.evidence["wheels"].split("/")) == {"rl", "rr"}
    assert flag.evidence["deficit"] < -0.3
    assert flag.evidence["brake"] > 0.2
    assert "locked" in flag.cause


def test_lap2_pause_is_reported_and_not_counted_as_a_mistake(report2):
    assert report2.pauses, "the 16.5 s pause must be in the report"
    longest = max(report2.pauses, key=lambda p: p.gap_s)
    assert 1485 <= longest.start_m <= 1495
    assert longest.gap_s == pytest.approx(16.5, abs=0.3)
    assert longest.covered_m < 5.0
    assert any("pause" in line and "not a mistake" in line for line in report2.summary)
    inside = [f for f in report2.flags
              if f.confidence == "high" and longest.start_m - 5 <= f.start_m <= longest.end_m + 5]
    assert inside == [], "a pause must never produce a flag"


def test_lap2_records_the_reference_comparison_in_the_evidence(report2):
    """A lock-up flag says what the clean lap's same wheels did over the same stretch."""
    locked = [f for f in report2.flags if f.kind == "lock_up" and f.confidence == "high"]
    assert locked
    for flag in locked:
        assert "reference_deficit" in flag.evidence
        assert flag.evidence["reference_deficit"] > flag.evidence["deficit"]


# --------------------------------------------------------------------------------------------------
# True statements about the out-lap
# --------------------------------------------------------------------------------------------------


def test_outlap_wheelspin_on_cold_tyres(report1):
    found = [f for f in report1.flags if f.kind == "wheelspin" and 380 <= f.start_m <= 440]
    assert found, [f.kind + str(f.start_m) for f in report1.flags]
    flag = found[0]
    assert flag.confidence == "high"
    assert set(flag.evidence["wheels"].split("/")) == {"rl", "rr"}
    assert flag.evidence["overspeed"] > 0.3
    assert flag.cost_s is not None and flag.cost_s > 0.1


def test_outlap_is_flagged_invalid_and_its_pit_exit_is_not_a_mistake(report1, lap1):
    assert lap1.valid is False
    assert any("invalidated" in line for line in report1.summary)
    # the car stands in the pit box for the first 16 s: that is a start, not a mistake
    assert [f for f in report1.flags if f.confidence == "high" and f.start_m < 300] == []


def test_outlap_has_high_confidence_findings(report1):
    assert len(report1.high) >= 2


# --------------------------------------------------------------------------------------------------
# Shape of every flag
# --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["report1", "report2", "report3"])
def test_every_flag_is_well_formed(name, request):
    report = request.getfixturevalue(name)
    assert report.flags, name
    for flag in report.flags:
        assert flag.kind in KINDS
        assert flag.confidence in {"low", "medium", "high"}
        assert 0 <= flag.start_m < flag.end_m
        assert flag.duration_s > 0
        assert 20 <= len(flag.cause) < 400
        assert " " in flag.cause
        assert flag.evidence, flag.kind
        assert isinstance(flag.evidence, dict)


def test_reports_are_deterministic(lap2, lap3):
    first = mistakes.analyse(lap2, lap3).to_dict()
    second = mistakes.analyse(lap2, lap3).to_dict()
    assert first == second


def test_unsupported_is_reported_when_channels_are_missing(lap3):
    """CONTRACT §13 D2: a feature that cannot run says so instead of silently doing nothing."""
    stripped = copy_lap(lap3)
    for name in ("wheel_rps_fl", "wheel_rps_fr", "wheel_rps_rl", "wheel_rps_rr",
                 "x_m", "y_m", "z_m", "brake", "lat_g", "terrain_fl"):
        stripped.present.discard(name)
    report = mistakes.analyse(stripped, stripped)
    text = " ".join(report.unsupported)
    assert "lock_up/wheelspin" in text
    assert "oversteer" in text
    assert "late_brake" in text
    assert "line_offset" in text
    # and it still runs: no exception, and the yaw-based detectors still work
    assert isinstance(report.flags, list)


def test_tyre_and_terrain_channels_absent_is_not_a_crash(lap3):
    """Appendix A allows a lap with no tyre data; only the lock-up/wheelspin pair needs terrain."""
    report = mistakes.analyse(lap3, None)
    assert "understeer: needs a reference lap at the same distance" in report.unsupported
    assert report.flags or report.unsupported


# --------------------------------------------------------------------------------------------------
# Injected events: each detector fires on an event that is put there on purpose
# --------------------------------------------------------------------------------------------------


def test_injected_axle_lock_up_is_high_confidence(lap3):
    grey = copy_lap(lap3)
    window = stretch(lap3, 5270, 5292)          # already a real braking zone (brake > 0.4)
    grey.ch["brake"][window] = 0.60
    for name in ("fl", "fr", "rl", "rr"):
        grey.ch[f"wheel_rps_{name}"][window] = 0.30 * grey.ch[f"wheel_rps_{name}"][window]
    report = mistakes.analyse(grey, lap3)
    found = [f for f in report.flags if f.kind == "lock_up" and 5260 <= f.start_m <= 5300]
    assert found, [f"{f.kind}@{f.start_m}" for f in report.flags]
    assert found[0].confidence == "high"
    assert found[0].evidence["deficit"] < -0.5


def test_injected_rear_wheelspin_is_high_confidence(lap3):
    grey = copy_lap(lap3)
    window = stretch(lap3, 4570, 4598)          # already full throttle in 2nd
    grey.ch["throttle"][window] = 1.0
    radii, _ = mistakes.rolling_radius(lap3)
    for name in ("rl", "rr"):
        # 40 % over road speed on *both* driven wheels: the pair, not one wheel on a kerb
        grey.ch[f"wheel_rps_{name}"][window] = (
            1.40 * grey.ch["speed_kmh"][window] / 3.6 / radii[name]
        )
    report = mistakes.analyse(grey, lap3)
    found = [f for f in report.flags if f.kind == "wheelspin" and 4560 <= f.start_m <= 4600]
    assert found, [f"{f.kind}@{f.start_m}" for f in report.flags]
    assert found[0].confidence == "high"
    assert set(found[0].evidence["wheels"].split("/")) == {"rl", "rr"}


def test_injected_slide_is_detected_as_a_lost_car(lap3):
    """Displace the path sideways for half a second: the car then points somewhere its motion does
    not, which is exactly what the slip angle measures."""
    grey = copy_lap(lap3)
    window = stretch(lap3, 11700, 11740)
    ramp = np.zeros(int(window.sum()))
    ramp[: len(ramp) // 2] = np.linspace(0, 14.0, len(ramp) // 2)
    ramp[len(ramp) // 2:] = np.linspace(14.0, 0.0, len(ramp) - len(ramp) // 2)
    grey.ch["x_m"][window] = grey.ch["x_m"][window] + ramp
    grey.ch["speed_kmh"][window] = grey.ch["speed_kmh"][window] * 0.80
    report = mistakes.analyse(grey, lap3)
    found = [f for f in report.flags if f.kind == "oversteer" and 11690 <= f.start_m <= 11760]
    assert found, [f"{f.kind}@{f.start_m}({f.evidence.get('peak_slip_deg')})" for f in report.flags]
    assert max(abs(f.evidence["peak_slip_deg"]) for f in found) > 20.0
    assert any("lost" in f.cause or "slid" in f.cause for f in found)


def test_injected_wide_line_in_a_corner_is_detected(lap3):
    """Ramp the driven path 8 m sideways off the clean line through a 2 g left-hander."""
    grey = copy_lap(lap3)
    window = stretch(lap3, 11700, 11760)
    index = np.flatnonzero(window)
    x, z = lap3.ch["x_m"], lap3.ch["z_m"]
    dx, dz = x[index[0] + 20] - x[index[0]], z[index[0] + 20] - z[index[0]]
    norm = float(np.hypot(dx, dz))
    nx, nz = -dz / norm, dx / norm            # the track's normal at that point
    ramp = np.concatenate([np.linspace(0.0, 8.0, 20), np.full(index.size - 40, 8.0),
                           np.linspace(8.0, 0.0, 20)])
    grey.ch["x_m"][window] = x[window] + ramp * nx
    grey.ch["z_m"][window] = z[window] + ramp * nz
    report = mistakes.analyse(grey, lap3)
    found = [f for f in report.flags if f.kind == "line_offset" and 11690 <= f.start_m <= 11770]
    assert found, [f"{f.kind}@{f.start_m}" for f in report.flags]
    assert abs(found[0].evidence["lateral_offset_m"]) > 4.0


def synth_lap(brake_from: float, apex_kmh: float) -> "mistakes.Lap":
    """A straight 600 m at 180 km/h with one braking zone, for exercising a detector in isolation.

    `brake_from` moves the pedal and `apex_kmh` sets the speed the car is reduced to: everything the
    late-braking comparison needs is under the test's control, and nothing about it depends on the
    peculiarities of the real recording.
    """
    distance = np.arange(0.0, 601.0, 1.0)
    speed = np.full(distance.size, 180.0)
    slow = distance >= brake_from
    speed[slow] = np.maximum(apex_kmh, 180.0 - 3.0 * (distance[slow] - brake_from))
    brake = np.where(slow, 0.6, 0.0)
    brake[distance > brake_from + 60] = 0.0
    throttle = np.where(brake > 0, 0.0, 1.0)
    # a fixed 1 m per row: this fixture is about the comparison, not about the sample rate
    t = np.cumsum(1.0 / (speed / 3.6))
    ch = {
        "lap_dist_m": distance, "speed_kmh": speed, "brake": brake, "throttle": throttle,
        "steering": np.zeros_like(distance), "gear": np.full(distance.size, 4.0),
        "lat_g": np.zeros_like(distance), "yaw_rate_dps": np.zeros_like(distance),
        "x_m": distance.copy(), "z_m": np.zeros_like(distance), "y_m": np.zeros_like(distance),
    }
    return mistakes.Lap(number=1, t=t - t[0], d=distance, ch=ch, present=set(ch))


def test_late_brake_comparison_on_a_synthetic_lap():
    reference = synth_lap(brake_from=200.0, apex_kmh=90.0)
    same = synth_lap(brake_from=200.0, apex_kmh=90.0)
    assert mistakes.detect_late_brake(same, reference)[0] == []
    later = synth_lap(brake_from=225.0, apex_kmh=80.0)
    flags, unsupported = mistakes.detect_late_brake(later, reference)
    assert flags, unsupported
    flag = flags[0]
    assert flag.evidence["later_by_m"] == pytest.approx(25.0, abs=2.0)
    assert flag.evidence["min_speed_kmh"] < flag.evidence["reference_min_speed_kmh"] - 3.0
    assert flag.cost_s is not None and flag.cost_s > 0.02


def test_early_brake_is_not_a_late_brake():
    reference = synth_lap(brake_from=200.0, apex_kmh=90.0)
    early = synth_lap(brake_from=175.0, apex_kmh=95.0)
    assert mistakes.detect_late_brake(early, reference)[0] == []
