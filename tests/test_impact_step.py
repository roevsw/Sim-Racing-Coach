"""D2 — the later crashes of the 16:03 drive, against the real recordings.

Run from the repo root:

    python3 -m pytest tests/test_impact_step.py -q

What is asserted, and why none of it is vacuous
-----------------------------------------------
* the four impacts of the 16:03 drive are found — Breidscheid (lap 1) and Kallenhard (lap 7), which
  v0.3.2 already found, plus **Karussell (lap 12, 35 km/h)** and **Hohenrain (lap 13, 93 km/h with
  the car still rolling)**, which v0.3.2 could not find: its 0.4 s window reads 0.85 g on the
  Karussell wall and 2.4 g on the Hohenrain hit, and its absolute floor was 3.0 g;
* it stays quiet on the other nine laps of that drive and on all four laps of the 11:34 drive, so
  "fires on everything" fails;
* a compression at 247 km/h reads −17.0 g over eight rows on lap 2 and removes **no** speed: the
  accelerometer is corroboration, not conviction;
* a kerb strike (rumble strip under a wheel) and a downshift jolt are both measured here and neither
  fires;
* the measurement itself is tested on a synthetic stream at the three scales, and on a fixture that
  reproduces the rig's third crash (`lap_014`: −12.6 g at 33 km/h at 4 355 m, then back to the pit),
  which is **not in this snapshot of the recording** — the folder holds lap_001…lap_013 only;
* the module is exercised through `analysis.mistakes.analyse`, which is how the page gets it, with
  the new module installed as `analysis.crash`.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest
from real_drives import drive, needs

HERE = Path(__file__).resolve().parent
MINE = HERE
REPO = HERE.parent                       # .../repo (tests/ is one below it)

CRASH = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
CLEAN = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
TRACK_LENGTH_M = 25389.482

if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from analysis import mistakes                                  # noqa: E402


def _load_mine():
    """The step detector — integrated into `analysis/crash.py` since v0.3.3."""
    from analysis import crash as module
    return module


crash = _load_mine()

pytestmark = needs(CRASH, "the 2026-11-29 16:03 crash drive")


def lap(number: int, folder: Path = CRASH) -> mistakes.Lap:
    return mistakes.load_lap(folder / "laps" / f"lap_{number:03d}.csv", number)


def reference(number: int = 10, folder: Path = CRASH) -> mistakes.Lap:
    return lap(number, folder)


def impacts(number: int, folder: Path = CRASH, reference_number: int = 10) -> list:
    return crash.find_impacts(lap(number, folder), reference(reference_number, folder),
                              track_length_m=TRACK_LENGTH_M)[0]


def named_impacts(number: int) -> list:
    names = crash.namer_for(CRASH / "laps" / f"lap_{number:03d}.csv")
    if names is None:
        pytest.skip("no corner-name table in this build")
    return crash.find_impacts(lap(number), reference(), track_length_m=TRACK_LENGTH_M,
                              corner_names=names)[0]


# ------------------------------------------------------------------------------------------------
# The two crashes v0.3.2 could not see
# ------------------------------------------------------------------------------------------------


def test_the_low_speed_wall_at_the_karussell_is_found() -> None:
    """lap_012, 16 391 m, 34.5 km/h — the rig's "−10.1 g at 35 km/h, then back to the pit".

    A wall hit with the car already slow cannot raise 3 g over 0.4 s: from 35 km/h, stopping dead
    inside that window is 2.5 g. Measured over 0.05 s, which is how long the wall lasted, it is
    4.4 g against the 2.4 g this car brakes with over the same window. So it is found by the step
    and not by an absolute floor.
    """
    found = impacts(12)
    assert len(found) == 1, [i.sentence for i in found]
    impact = found[0]
    assert impact.confidence == "high"
    assert 16385.0 <= impact.distance_m <= 16395.0
    assert impact.step_score >= crash.IMPACT_MARGIN
    assert impact.decel_window_s <= 0.10, impact.decel_window_s
    assert impact.peak_decel_g >= 3.5
    assert impact.speed_before_kmh is not None and impact.speed_before_kmh <= 50.0
    assert impact.speed_after_kmh is not None and impact.speed_after_kmh <= 40.0
    # ...and the two things that corroborate it: the impulse, and the damage the barrier did
    assert impact.impulse_g is not None and impact.impulse_g >= 10.0
    assert impact.impulse_ratio >= crash.IMPULSE_MARGIN
    assert impact.damage_step.get("suspension_damage_rr", 0.0) >= 0.9
    assert impact.damage_step.get("aero_damage", 0.0) >= 0.3


def test_the_karussell_sentence_says_where_what_speed_and_what_the_reference_did() -> None:
    impact = named_impacts(12)[0]
    assert impact.corner == "Karussell"
    sentence = impact.sentence
    for phrase in ("Karussell", "16391", "34 km/h", "4.4 g", "10.1 g", "through the chassis",
                   "turned in 37 m late", "reference is at 98 km/h", "suspension rr destroyed"):
        assert phrase in sentence, (phrase, sentence)


def test_the_spike_with_the_car_still_rolling_is_found() -> None:
    """lap_013, 24 915 m: −18.6 g on one row of the accelerometer *and* 28 km/h gone in 0.2 s.

    v0.3.2 rejected this as "a spike with the car still rolling". The car is still rolling — at
    78 km/h once the dust settles — and it is still a crash: 27 km/h of speed went away, the
    suspension and aero channels stepped, and the car was on the grass.
    """
    found = impacts(13)
    assert len(found) == 1, [i.sentence for i in found]
    impact = found[0]
    assert impact.confidence == "high"
    assert 24910.0 <= impact.distance_m <= 24920.0
    assert impact.kept_rolling is True
    assert impact.speed_settled_kmh is not None and impact.speed_settled_kmh >= 60.0
    assert impact.speed_lost_kmh is not None and impact.speed_lost_kmh >= 20.0
    assert impact.long_g is not None and impact.long_g <= -18.0
    assert impact.off_road_wheels == 4 and impact.surface == "7/7/7/7"
    assert impact.damage_step.get("suspension_damage_fl", 0.0) >= 0.9


def test_the_hohenrain_sentence_says_where_what_speed_and_what_the_reference_did() -> None:
    impact = named_impacts(13)[0]
    assert impact.corner == "Hohenrain 1"
    sentence = impact.sentence
    for phrase in ("Hohenrain 1", "24915", "89 km/h", "8.4 g", "22.2 g", "kept rolling at 78 km/h",
                   "on grass", "where the reference is on the road", "suspension destroyed"):
        assert phrase in sentence, (phrase, sentence)


def test_the_two_crashes_that_were_already_found_are_still_found() -> None:
    one = impacts(1)
    seven = impacts(7)
    assert len(one) == 1 and len(seven) == 1
    assert 12360.0 <= one[0].start_m <= 12385.0
    assert one[0].long_g is not None and one[0].long_g <= -13.0
    assert 10490.0 <= seven[0].start_m <= 10500.0
    assert seven[0].speed_lost_kmh is not None and seven[0].speed_lost_kmh >= 60.0


def test_the_kallenhard_sentence_still_reads_like_the_worked_example() -> None:
    sentence = named_impacts(7)[0].sentence
    for phrase in ("Kallenhard 1", "10501", "neutral", "3rd", "late", "100%", "trail-brakes",
                   "grass", "-13.5 g", "suspension destroyed", "aero"):
        assert phrase in sentence, (phrase, sentence)


def test_the_return_to_the_pit_is_reported_for_both_pit_returns() -> None:
    """Kallenhard stands at 10 517 m and appears at 298 m; Karussell does the same at 16 424 m."""
    seven = impacts(7)[0]
    assert seven.restart is not None
    assert seven.restart["from_m"] == pytest.approx(10517.3, abs=1.0)
    twelve = impacts(12)[0]
    assert twelve.restart is not None, twelve.sentence
    assert twelve.restart["from_m"] == pytest.approx(16424.0, abs=2.0)
    assert twelve.restart["to_m"] == pytest.approx(297.6, abs=1.0)
    # 11.2 s of wall clock, not 3: the recorder sampled nothing for the 8.3 s across the teleport,
    # so the car is at rest at 16 424 m at t 1274.7 and the next row is already at 297.6 m at 1283.1
    assert 9.0 <= twelve.restart["after_s"] <= 13.0, twelve.restart["after_s"]
    assert "Returned to the pit" in twelve.sentence


# ------------------------------------------------------------------------------------------------
# Quiet where it must be quiet
# ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("number", [2, 3, 4, 5, 6, 8, 9, 10, 11])
def test_no_impact_on_the_other_laps_of_the_crash_drive(number: int) -> None:
    assert impacts(number) == [], [i.sentence for i in impacts(number)]


def test_no_impact_on_the_reference_drive() -> None:
    """All four laps of the clean 11:34 drive, each against its own fastest lap."""
    for number in (1, 2, 3, 4):
        found = crash.find_impacts(lap(number, CLEAN), reference(3, CLEAN))[0]
        assert found == [], [i.sentence for i in found]


def test_a_compression_at_speed_is_not_an_impact() -> None:
    """lap_002: −17.0 g over eight rows at 9 999 m with the car doing 247.6 km/h throughout.

    This is the sharpest accelerometer reading on any lap of the crash drive that is not a crash,
    and it is exactly why the impulse cannot convict on its own: the car went over something at
    speed, kept every km/h, and broke nothing. Its step score is 1.17 — under the 1.5 threshold and
    under the 1.26 that the clean laps reach when braking hard.
    """
    two = lap(2)
    window = np.flatnonzero(np.abs(two.get("long_g")) >= 6.0)
    assert window.size >= 4
    assert float(np.nanmin(two.get("long_g")[window])) <= -17.0
    speed = two.get("speed_kmh")[window]
    assert float(np.ptp(speed)) <= 0.1, float(np.ptp(speed))       # the car did not slow at all
    assert impacts(2) == []


def test_a_kerb_strike_is_not_an_impact() -> None:
    """The rumble strip under a wheel: measured here, it does not take speed, so it is not one.

    The *reference* lap of the crash drive — the lap the detector must be silent on — reads 4.44 g
    laterally at 15 154.4 m with one wheel on a rumble strip (terrain 40/0/0/0) and 283 km/h on
    the clock. Meanwhile 16:03 lap 1 reads 5.42 g at 12 267.9 m on a rumble strip and 169.6 km/h.
    Neither takes speed, so neither is an impact; the step score at those rows is under the 1.26
    that ordinary hard braking reaches.
    """
    ten = lap(10)
    kerb_rows = np.logical_or.reduce([
        np.isin(np.nan_to_num(ten.get(name)).astype(int), [10, 40, 41])
        for name in ("terrain_fl", "terrain_fr", "terrain_rl", "terrain_rr")])
    assert kerb_rows.sum() > 100, kerb_rows.sum()
    impulse = np.fmax(np.abs(ten.get("long_g")), np.abs(ten.get("lat_g")))
    assert float(np.nanmax(np.where(kerb_rows, impulse, 0.0))) >= 4.0   # a hard one, not a graze
    step, _, _, _ = crash.velocity_step(ten, crash.braking_capacity_g(ten, ten)[0])
    assert float(np.nanmax(np.nan_to_num(step[kerb_rows]))) < crash.IMPACT_MARGIN
    assert impacts(10) == []
    # ...and the one crash on lap 1 is nowhere near a kerb row
    one = lap(1)
    on_kerb = np.logical_or.reduce([
        np.isin(np.nan_to_num(one.get(name)).astype(int), [10, 40, 41])
        for name in ("terrain_fl", "terrain_fr", "terrain_rl", "terrain_rr")])
    found = impacts(1)
    assert len(found) == 1
    assert not bool(np.any(np.abs(one.d[on_kerb] - found[0].distance_m) < 30.0))
    three = crash.find_impacts(lap(3, CLEAN), reference(3, CLEAN))[0]
    assert three == []


def test_a_downshift_jolt_is_not_an_impact() -> None:
    """A gear change jolts `long_g` to −3.3 g for a few rows and the car keeps its speed.

    Measured on 16:03 lap 1: 14 gear changes, the worst of them −3.08 g at 7 882 m with the car at
    271.8 km/h, and 2→5 in one frame (the gear channel reads 0 between gears). The detector does
    not look at `gear` at all; the jolt is rejected because it removes no speed.
    """
    one = lap(1)
    gear = one.get("gear")
    shifts = np.flatnonzero((np.diff(gear) != 0) & (gear[1:] > 0) & (gear[:-1] > 0)) + 1
    assert shifts.size >= 5
    jolt = np.abs(one.get("long_g")[shifts])
    assert float(np.nanmax(jolt)) >= 2.5, float(np.nanmax(jolt))
    step, _, drop, _ = crash.velocity_step(one, crash.braking_capacity_g(one, reference())[0])
    score_at_shifts = np.nan_to_num(step[shifts])
    assert float(np.nanmax(score_at_shifts)) < crash.IMPACT_MARGIN, score_at_shifts


# ------------------------------------------------------------------------------------------------
# The measurement
# ------------------------------------------------------------------------------------------------


def test_the_ceiling_shrinks_as_the_window_grows() -> None:
    """What braking can do is a function of the window, and that is the whole fix.

    Measured on the best lap of the 16:03 drive: 2.33 g over 0.05 s, 2.10 g over 0.10 s, 1.63 g
    over 0.20 s, and 1.4 g over 0.4 s. Comparing a 0.05 s event with a 0.4 s ceiling is comparing
    2.3 g of braking with 1.4 g of it and calling the difference an impact.
    """
    caps, sources, fell_back = crash.braking_capacity_g(lap(10), reference(10))
    assert set(caps) == set(crash.STEP_WINDOWS_S)
    assert caps[0.05] > caps[0.10] > caps[0.20] > 1.0, caps
    assert not fell_back
    assert all("fallback" not in text for text in sources.values())


def test_a_step_is_seen_at_the_scale_it_happened_at_and_the_long_window_misses_it() -> None:
    """A synthetic 40 → 28 km/h wall in 0.08 s, on a 50 Hz stream.

    The 0.05 s reading is ~3.4 g and the 0.4 s reading is under 0.8 g — which is under this car's
    own braking — so the old single-window measurement could not see it at any threshold.
    """
    t = np.arange(0.0, 6.0, 0.02)
    speed = np.full(t.size, 40.0)
    hit = int(3.0 / 0.02)
    speed[hit:] = 28.0
    speed[hit:] += np.linspace(0.0, 2.0, t.size - hit)            # then it rolls and creeps up
    wall = mistakes.Lap(number=0, t=t, d=np.cumsum(speed / 3.6 * 0.02),
                        ch={"speed_kmh": speed}, present={"speed_kmh"}, valid=None)
    short = crash.step_decel_g(wall, 0.05)
    long = crash.sustained_decel_g(wall, crash.DECEL_WINDOW_S)
    assert float(np.nanmax(short)) >= 3.0, float(np.nanmax(short))
    assert float(np.nanmax(long)) <= 1.0, float(np.nanmax(long))


def test_one_glitched_speed_row_is_not_an_impact() -> None:
    """The accelerometer's −204 g on lap 7 is a pause boundary; the speed channel can glitch too."""
    t = np.arange(0.0, 4.0, 0.02)
    speed = np.full(t.size, 200.0)
    speed[100] = 5.0                                              # one row
    lap_with_glitch = mistakes.Lap(number=0, t=t, d=np.cumsum(speed / 3.6 * 0.02),
                                   ch={"speed_kmh": speed}, present={"speed_kmh"}, valid=None)
    assert float(np.nanmax(crash.sustained_decel_g(lap_with_glitch))) <= 1e-6
    assert float(np.nanmax(crash.step_decel_g(lap_with_glitch, 0.05))) <= 1e-6
    assert crash.find_impacts(lap_with_glitch)[0] == []


def _synthetic_low_speed_wall() -> mistakes.Lap:
    """The rig's third crash: −12.6 g at 33 km/h at 4 355 m, then back to the pit.

    `lap_014` of the 16:03 drive is **not in this snapshot** (the folder holds lap_001…lap_013), so
    this reproduces the measured signature as a stream rather than pretending the file is here: a
    car at 46 km/h on the road, a 0.10 s step to 33 km/h with −12.6 g on the accelerometer, then it
    crawls to the pit and is teleported to 297.6 m at rest 3 s later.
    """
    step = 0.02
    t = list(np.arange(0.0, 8.0, step))
    speed = [46.0] * len(t)
    hit = int(3.0 / step)
    for i in range(hit, hit + 5):                                 # 0.10 s of wall
        speed[i] = 46.0 - (13.0 * (i - hit + 1) / 5.0)
    for i in range(hit + 5, len(t)):
        speed[i] = max(33.0 - 0.3 * (i - hit - 5) * step, 0.0)
    distance, travelled = [], 0.0
    for i, v in enumerate(speed):
        distance.append(4355.0 - 110.0 + travelled)
        travelled += v / 3.6 * step
    long_g = [0.4] * len(t)
    long_g[hit + 2] = -12.6
    for i in range(hit, min(hit + 4, len(t))):                    # the pause: 3 s later, at the pit
        pass
    # the teleport to the pit, 3 s after the hit
    pit = int(6.0 / step)
    for i in range(pit, len(t)):
        distance[i] = 297.6
        speed[i] = 0.0
    n = len(t)
    channels = {
        "speed_kmh": np.array(speed),
        "long_g": np.array(long_g),
        "lat_g": np.zeros(n),
        "brake": np.zeros(n),
        "throttle": np.zeros(n),
        "steering": np.zeros(n),
        "gear": np.full(n, 2.0),
        "terrain_fl": np.zeros(n), "terrain_fr": np.zeros(n),
        "terrain_rl": np.zeros(n), "terrain_rr": np.zeros(n),
        "aero_damage": np.where(np.arange(n) >= hit + 3, 0.4, 0.0),
        "suspension_damage_rl": np.where(np.arange(n) >= hit + 3, 1.0, 0.0),
        "suspension_damage_fr": np.where(np.arange(n) >= hit + 3, 0.5, 0.0),
    }
    return mistakes.Lap(number=14, t=np.array(t), d=np.array(distance), ch=channels,
                        present=set(channels), valid=False)


def test_the_rigs_third_crash_is_found_in_a_stream_by_its_own_signature() -> None:
    found, _ = crash.find_impacts(_synthetic_low_speed_wall())
    assert len(found) == 1, [i.sentence for i in found]
    impact = found[0]
    assert impact.long_g is not None and impact.long_g <= -12.0
    assert impact.speed_before_kmh is not None and impact.speed_before_kmh <= 50.0
    assert impact.peak_decel_g >= crash.IMPACT_MARGIN * crash.CAP_FALLBACK_G
    assert impact.damage_step.get("suspension_damage_rl", 0.0) >= 0.9
    assert impact.restart is not None
    assert impact.restart["to_m"] == pytest.approx(297.6, abs=1.0)
    assert "Crashed at" in impact.sentence


def test_a_lap_with_no_speed_channel_says_it_cannot_measure() -> None:
    seven = lap(7)
    mute = mistakes.Lap(number=7, t=seven.t, d=seven.d,
                        ch={name: values for name, values in seven.ch.items()
                            if name != "speed_kmh"},
                        present=seven.present - {"speed_kmh"}, valid=False)
    found, unsupported = crash.find_impacts(mute, reference(), track_length_m=TRACK_LENGTH_M)
    assert found == []
    assert any("speed_kmh missing" in line for line in unsupported)


def test_no_reference_still_finds_the_impact_and_says_nothing_about_why() -> None:
    found, unsupported = crash.find_impacts(lap(13), None, track_length_m=TRACK_LENGTH_M)
    assert len(found) == 1
    assert found[0].why == {}
    assert "reference" not in found[0].sentence
    assert not unsupported


# ------------------------------------------------------------------------------------------------
# The wiring the page uses
# ------------------------------------------------------------------------------------------------


def test_mistakes_analyse_reports_the_new_crashes_as_crash_flags(monkeypatch) -> None:
    """`analysis.mistakes` imports `analysis.crash` lazily, so installing the module is enough."""
    monkeypatch.setitem(sys.modules, "analysis.crash", crash)
    for number in (12, 13):
        report = mistakes.analyse(lap(number), reference(), track_length_m=TRACK_LENGTH_M)
        crashes = [flag for flag in report.flags if flag.kind == "crash"]
        assert len(crashes) == 1, (number, [f.cause for f in crashes])
        assert crashes[0].confidence == "high"
        assert report.crashed is True
        assert crashes[0].evidence["step_score"] >= crash.IMPACT_MARGIN
        assert crashes[0].evidence["reason"] == "crashed"
    quiet = mistakes.analyse(lap(10), reference(), track_length_m=TRACK_LENGTH_M)
    assert [flag for flag in quiet.flags if flag.kind == "crash"] == []
    assert quiet.crashed is False
