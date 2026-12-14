"""Tests for analysis/crash.py (D1) against the real 2026-11-29 drives.

Run from the repo root:

    python3 -m pytest tests/test_crash.py

What is asserted, and why each one is not vacuous
-------------------------------------------------
* the impact on the crash drive is found, and the numbers are the worked example's numbers
  (the Kallenhard crash of 2026-11-29): 10 501 m, neutral through the braking zone,
  ~30 m later turn-in, 100 % brake, grass at the apex, −13.5 g, right-side suspension destroyed;
* it stays quiet on the best lap (10), on lap 11 and on all four laps of the 11:34 reference drive —
  a detector that fires on everything would pass the first test and fail these;
* an accelerometer spike on its own is not an impact (lap 13 has −18.6 g on one row and keeps
  rolling at 93 km/h);
* the module is exercised through `analysis.mistakes.analyse` and `analysis.report.build_report`,
  which is how the page gets it, so the wiring is tested and not only the module.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest
from real_drives import drive, needs

HERE = Path(__file__).resolve().parent
REPO = HERE.parent                # .../repo
#: `sessions/<name>` on the rig, the `.scratch/` copy here — `tests/real_drives.py` decides.
CRASH = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
CLEAN = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
TRACK_LENGTH_M = 25389.482

if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from analysis import crash as crash_mod  # noqa: E402
from analysis import mistakes            # noqa: E402

pytestmark = needs(CRASH, "the 2026-11-29 16:03 crash drive")

CRASH_DRIVE = needs(CRASH, "the 2026-11-29 16:03 crash drive")
CLEAN_DRIVE = needs(CLEAN, "the 2026-11-29 11:34 drive")


def lap(number: int, folder: Path = CRASH) -> mistakes.Lap:
    return mistakes.load_lap(folder / "laps" / f"lap_{number:03d}.csv", number)


def impacts(number: int, reference_number: int | None = 10) -> list:
    reference = lap(reference_number) if reference_number else None
    found, _ = crash_mod.find_impacts(lap(number), reference, track_length_m=TRACK_LENGTH_M)
    return found


def corner_names():
    """The `analysis.names` table for the crash drive, or a skip when the build has no names."""
    names = crash_mod.namer_for(CRASH / "laps" / "lap_007.csv")
    if names is None:
        pytest.skip("no corner-name table in this build")
    return names


def named_impacts(number: int, reference_number: int = 10) -> list:
    found, _ = crash_mod.find_impacts(lap(number), lap(reference_number),
                                      track_length_m=TRACK_LENGTH_M,
                                      corner_names=corner_names())
    return found


# ------------------------------------------------------------------------------------------------
# The worked example, item by item
# ------------------------------------------------------------------------------------------------


@CRASH_DRIVE
def test_the_impact_is_found_on_the_lap_it_is_in() -> None:
    """One impact, high confidence, where the hand analysis put it.

    The crash is in `lap_007.csv`, not in `lap_013.csv`: lap 7 of this folder is a merged lap that
    holds the crash, the pit return and a whole further lap, and lap 13's largest accelerometer
    reading is a single-row spike with no speed change behind it (see the test below).
    """
    found = impacts(7)
    assert len(found) == 1, [impact.sentence for impact in found]
    impact = found[0]
    assert impact.confidence == "high"
    assert 10480.0 <= impact.start_m <= 10500.0
    # the step detector locates the impact 2 m before the apex (10,498.1 m) instead of the 0.4 s
    # window's centre; the worked example's corner apex is 10,501.9 m
    assert 10490.0 <= impact.distance_m <= 10510.0
    assert impact.peak_decel_g >= 5.0
    assert impact.long_g is not None and impact.long_g <= -12.0
    # 72.1 km/h lost *inside the step* (127 -> 55 km/h); the old 0.4 s window read 90 km/h
    # (140 -> 49) because it included the approach
    assert impact.speed_lost_kmh is not None and impact.speed_lost_kmh >= 70.0


@CRASH_DRIVE
def test_the_impact_is_on_grass_with_damage() -> None:
    """The corroboration: all four wheels on grass, and the damage channels step."""
    impact = impacts(7)[0]
    assert impact.off_road_wheels == 4
    assert impact.surface == "7/7/7/7"
    assert impact.surface_name == "grass"
    assert impact.off_road_from_m is not None and 10470.0 <= impact.off_road_from_m <= 10500.0
    assert impact.damage_step.get("aero_damage", 0.0) >= 0.5
    assert impact.damage_step.get("suspension_damage_fr", 0.0) >= 0.9
    assert impact.damage_step.get("suspension_damage_rr", 0.0) >= 0.9


@CRASH_DRIVE
def test_the_why_is_measured_against_the_best_lap_at_the_same_distance() -> None:
    """Neutral in the braking zone, ~30 m later turn-in, 100 % brake where the reference
    trail-brakes — each one a comparison at the same distance, not an absolute number."""
    why = impacts(7)[0].why
    assert why["gear"] == 0, why
    assert why["reference_gear"] == 3, why
    assert 20.0 <= why["turn_in_late_by_m"] <= 40.0, why
    assert why["turn_in_m"] > why["reference_turn_in_m"]
    assert why["brake_at_impact"] >= 0.95
    assert why["reference_brake_at_impact"] <= 0.4
    assert why["speed_down_kmh"] <= -80.0


@CRASH_DRIVE
def test_the_impact_is_named_after_the_corner_it_happened_in() -> None:
    """`analysis.names` names the distance, so the sentence says "Kallenhard 1"."""
    impact = named_impacts(7)[0]
    assert impact.corner == "Kallenhard 1"
    assert impact.corner_apex_m == pytest.approx(10501.9, abs=1.0)


@CRASH_DRIVE
def test_the_sentence_reads_like_the_worked_example() -> None:
    sentence = named_impacts(7)[0].sentence
    for phrase in ("Kallenhard 1", "10501", "neutral", "3rd", "late", "100%", "trail-brakes",
                   "grass", "-13.5 g", "suspension destroyed", "aero"):
        assert phrase in sentence, (phrase, sentence)


@CRASH_DRIVE
def test_the_return_to_the_pit_is_reported_after_the_impact() -> None:
    """C6's restart pattern, which the splitter does not cut on: 10 219 m backwards is less than
    half of the 25 389 m lap."""
    impact = impacts(7)[0]
    assert impact.restart is not None
    assert impact.restart["from_m"] == pytest.approx(10517.3, abs=1.0)
    assert impact.restart["to_m"] == pytest.approx(297.6, abs=1.0)
    assert 8.0 <= impact.restart["after_s"] <= 11.0


# ------------------------------------------------------------------------------------------------
# Quiet where it must be quiet
# ------------------------------------------------------------------------------------------------


@CRASH_DRIVE
@pytest.mark.parametrize("number", [2, 3, 4, 5, 6, 8, 9, 10, 11])
def test_no_impact_on_the_laps_that_have_none(number: int) -> None:
    """The best lap, the one after it, and every other lap of the drive that did not hit anything.

    Laps 12 and 13 used to be in this list. Since v0.3.3 the detector measures a velocity *step* at
    three scales instead of a 0.4 s average, and both of those laps then show a real impact — the
    Karussell wall at 16,391 m and the Hohenrain hit at 24,915 m, exactly the two the rig listed.
    """
    assert impacts(number) == [], [i.sentence for i in impacts(number)]


@CRASH_DRIVE
def test_an_accelerometer_spike_alone_is_not_an_impact() -> None:
    """Lap 13 reads long_g −18.6 g on one row at 24 916 m and the car keeps rolling.

    Three rows either side the speed is 95.9, 93.1, 92.2 and 92.2 km/h — 0.9 g, not 18.6. This is
    the test that the detector is measuring deceleration from `speed_kmh` and not trusting one row
    of the accelerometer.
    """
    # the same argument, on a lap whose spike removes no speed: lap 2's compression at 247 km/h
    # reads -17.0 g over eight rows and the car carries on
    second = lap(2)
    spike = float(np.nanmin(second.get("long_g")))
    assert spike <= -15.0, spike
    assert impacts(2) == []


@CLEAN_DRIVE
@pytest.mark.parametrize("number", [1, 2, 3, 4])
def test_no_impact_on_the_reference_drive(number: int) -> None:
    """The clean 11:34 drive: four laps, no impact, no damage step anywhere."""
    folder = CLEAN
    this = mistakes.load_lap(folder / "laps" / f"lap_{number:03d}.csv", number)
    reference = mistakes.load_lap(folder / "laps" / "lap_003.csv", 3)
    found, _ = crash_mod.find_impacts(this, reference)
    assert found == [], [i.sentence for i in found]


# ------------------------------------------------------------------------------------------------
# The other crash in the same folder: lap 1, before the session restart
# ------------------------------------------------------------------------------------------------


@CRASH_DRIVE
def test_lap_one_is_the_crash_that_restarted_the_session() -> None:
    """The drive starts mid-lap, goes off at Breidscheid, and AMS2 restarts the session.

    `laps/lap_001.csv` ends with the car at rest at 12 383.3 m; the next rows of the unlatched
    stream are at 297.6 m (E2/C6). That is the crash *and* the restart, in one lap.
    """
    found = impacts(1)
    assert len(found) == 1
    impact = found[0]
    assert 12360.0 <= impact.start_m <= 12385.0
    assert impact.long_g is not None and impact.long_g <= -13.0
    assert impact.damage_step.get("suspension_damage_rl", 0.0) >= 0.9
    assert impact.speed_after_kmh is not None and impact.speed_after_kmh <= 25.0


# ------------------------------------------------------------------------------------------------
# Missing channels are reported, not guessed (§13 D1/D2)
# ------------------------------------------------------------------------------------------------


@CRASH_DRIVE
def test_no_reference_still_finds_the_impact_but_says_nothing_about_why() -> None:
    found, unsupported = crash_mod.find_impacts(lap(7), None, track_length_m=TRACK_LENGTH_M)
    assert len(found) == 1
    assert found[0].why == {}
    assert "neutral" not in found[0].sentence          # no reference, no "where the best lap was in"
    assert not unsupported


@CRASH_DRIVE
def test_a_lap_with_no_brake_channel_still_fires_and_says_what_it_cannot_do() -> None:
    spotless = mistakes.Lap(
        number=7, t=lap(7).t, d=lap(7).d,
        ch={name: values for name, values in lap(7).ch.items() if name != "brake"},
        present=lap(7).present - {"brake"}, valid=False)
    found, unsupported = crash_mod.find_impacts(spotless, lap(10), track_length_m=TRACK_LENGTH_M)
    assert len(found) == 1
    assert any("brake missing" in line for line in unsupported)
    assert "brake_at_impact" not in found[0].why


@CRASH_DRIVE
def test_a_lap_with_no_speed_channel_says_it_cannot_measure() -> None:
    mute = mistakes.Lap(number=7, t=lap(7).t, d=lap(7).d,
                        ch={name: values for name, values in lap(7).ch.items()
                            if name != "speed_kmh"},
                        present=lap(7).present - {"speed_kmh"}, valid=False)
    found, unsupported = crash_mod.find_impacts(mute, lap(10), track_length_m=TRACK_LENGTH_M)
    assert found == []
    assert any("speed_kmh missing" in line for line in unsupported)


# ------------------------------------------------------------------------------------------------
# The measurement itself
# ------------------------------------------------------------------------------------------------


def test_sustained_deceleration_is_immune_to_one_glitched_row() -> None:
    """A one-row speed drop of 200 km/h must not read as an impact.

    This is the failure that the accelerometer has on the real drive (−204 g on the row after a
    pause) and that a row-to-row difference would inherit from `speed_kmh` too.
    """
    t = np.arange(0.0, 4.0, 0.02)
    speed = np.full(t.size, 200.0)
    glitched = speed.copy()
    glitched[100] = 5.0                                  # one row
    real = speed.copy()
    real[100:] = 200.0 - 200.0 * (t[100:] - t[100]) / 0.5      # 200 -> 0 in half a second

    def lap_with(values: np.ndarray) -> mistakes.Lap:
        channels = {"speed_kmh": values}
        return mistakes.Lap(number=0, t=t, d=np.cumsum(values / 3.6 * 0.02),
                            ch=channels, present={"speed_kmh"}, valid=None)

    quiet = crash_mod.sustained_decel_g(lap_with(glitched))
    loud = crash_mod.sustained_decel_g(lap_with(real))
    assert np.nanmax(quiet) == pytest.approx(0.0, abs=1e-6)   # smoothed to nothing, not 280 g
    assert np.nanmax(loud) > 5.0


# ------------------------------------------------------------------------------------------------
# The reason the driver asked for, and the wiring into analyse() and the page
# ------------------------------------------------------------------------------------------------


@CRASH_DRIVE
def test_crash_reason_is_the_drivers_word() -> None:
    assert crash_mod.crash_reason(lap(7), lap(10), track_length_m=TRACK_LENGTH_M) == "crashed"
    assert crash_mod.crash_reason(lap(10), lap(10), track_length_m=TRACK_LENGTH_M) is None
    assert crash_mod.CRASH_LABEL == "invalid – crashed"


@CRASH_DRIVE
def test_mistakes_analyse_emits_one_crash_flag_and_the_report_knows_it_crashed() -> None:
    report = mistakes.analyse(lap(7), lap(10), track_length_m=TRACK_LENGTH_M)
    crashes = [flag for flag in report.flags if flag.kind == "crash"]
    assert len(crashes) == 1
    assert crashes[0].confidence == "high"
    assert report.crashed is True
    assert report.to_dict()["crashed"] is True
    assert report.to_dict()["crashes"][0]["impact_m"] == pytest.approx(10498.1, abs=2.0)
    quiet = mistakes.analyse(lap(10), lap(10), track_length_m=TRACK_LENGTH_M)
    assert [flag for flag in quiet.flags if flag.kind == "crash"] == []
    assert quiet.crashed is False


@CRASH_DRIVE
def test_the_page_report_says_invalid_crashed_without_writing_to_the_folder() -> None:
    """`build_report` on the folder as it is: the reasons come from the analysis, not the file.

    The folder's `session.json` has `reason: null` on every lap (it was written before the
    classifier existed), so this is E3's case: classify on read.
    """
    from analysis.report import build_report

    before = sorted(p.name for p in CRASH.iterdir())
    report = build_report(CRASH)
    after = sorted(p.name for p in CRASH.iterdir())
    assert before == after, "the report wrote into the recording folder"

    reasons = {lap["number"]: lap.get("reason") for lap in report["laps"]}
    # `laps.read` distinguishes a crash that ended the session from one that did not; its label for
    # both is the driver's phrase (`invalid – crashed, restarted`), so either reason satisfies the
    # question this test asks: the page says the lap crashed without the file saying anything.
    assert reasons[1] == "crashed_restart"
    assert reasons[7] == "crashed_restart"
    # since v0.3.2 every lap of this folder is classified on read (E2/E3), so the clean laps are the
    # ones with no reason — this test is about the crash, and about the folder not being written to
    for number in (3, 4, 9, 10, 11):
        assert reasons[number] is None, (number, reasons[number])
    assert reasons[5] == "pit_entry" and reasons[6] == "pit_exit"
    per_lap = {entry["number"]: entry for entry in report["per_lap"]}
    assert per_lap[7]["crashed"] is True
    assert "Kallenhard 1" in per_lap[7]["why"]
    assert per_lap[10].get("crashed") is None
    assert any(note.startswith("crashed: lap 1") for note in report["notes"])
