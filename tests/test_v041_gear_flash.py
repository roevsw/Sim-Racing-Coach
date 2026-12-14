"""The gear flash: what the rev limit and a gear that did not take look like in the numbers.

The driver asked for the gear number to flash at the rev limit and on a missed shift or grinding.
`analysis/shifts.py` holds the two rules and the sentence about the third thing, and this file pins
each of them on hand-written rows — so it runs on a machine with no recordings — and then, when the
machine carries the 2026-12-12 Nordschleife drive, on that drive in both the copies it exists in.

What is pinned, in the order the module's own docstring gives it:

* **the rev limit is `rpm` over `max_rpm`** — `flash_lit` says so, exactly at the ceiling it says no
  (12 600 is not over 12 600), an empty reading either side is never a flash (a value the game has
  not sent yet is not 0), and a ceiling of 0 — which is what a closed game leaves in the channel —
  never lights;
* **a buzz is one stretch, not one sample** — two stretches 0.1 s apart are one buzz and two
  stretches 0.4 s apart are two, which is what `BUZZ_GAP_S = 0.25` is for; the buzz carries the
  distance it started at, its peak and how far past the ceiling that peak is;
* **an empty row is not an over-rev** — a gap in `rpm` splits a stretch rather than filling it, the
  same rule the rest of the code follows for an empty cell;
* **the kind of buzz** — throttle open is the limiter, throttle shut is the gear dragging the engine
  up on a downshift, and the two are counted apart because only the second one is the driver's
  mistake;
* **a gear that did not take** — gear 0 with the pedal out, the car rolling, and the same gear either
  side is one; the same rows with the pedal pressed, or with a different gear either side, or at
  5 km/h, or held for two seconds, are not;
* **the drive itself** — two of them on lap 4 of the 2026-12-12 drive, at 9 205 m and 9 882 m, and
  the same two in the other copy of that same drive; and the two copies agree on the number of
  buzzes to within a few per cent although they were sampled at 52.9 Hz and 43.79 Hz, which is the
  measure of what the sampling does and does not change.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from real_drives import drive, needs

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from analysis import shifts                                    # noqa: E402

#: The drive the rules were written on, in the two copies the repository carries: AMS2's shared
#: memory at 43.79 Hz and SimHub at 52.9 Hz — one drive, two samplings. A copy beside the app sits
#: under `.scratch/<something>/drives` or `.scratch/<something>/src/drives`; both are searched, and
#: an app folder with neither simply skips (which is what `needs` says in a sentence).
COPIES = tuple(sorted((REPO / ".scratch").glob("*/drives"))) + tuple(
    sorted((REPO / ".scratch").glob("*/src/drives")))
NATIVE = drive("2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3-2", *COPIES)
SIMHUB = drive("2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3", *COPIES)

needs_native = needs(NATIVE, "the 2026-12-12 Nordschleife drive, AMS2's own recording")
needs_simhub = needs(SIMHUB, "the 2026-12-12 Nordschleife drive, the SimHub copy of it")

#: The recording's own shape: a row every 30th of a second, 2 m apiece at 60 m/s.
DT_S = 1.0 / 30.0
STEP_M = 2.0
CEILING = 12600.0

NOTHING = dict(t_s=[], lap_dist_m=[], speed_kmh=[], gear=[], rpm=[], max_rpm=[], clutch=[],
               throttle=[], brake=[])


def _lap(rows: int, *, rpm: list[float | None] | None = None, gear: list | None = None,
         clutch: list | None = None, throttle: list | None = None, brake: list | None = None,
         speed: list | None = None, ceiling: float = CEILING) -> dict[str, list]:
    """`rows` rows of a straight line, with whichever channel a case names laid over it."""
    columns = {
        "t_s": [index * DT_S for index in range(rows)],
        "lap_dist_m": [index * STEP_M for index in range(rows)],
        "speed_kmh": speed if speed is not None else [200.0] * rows,
        "gear": gear if gear is not None else [4] * rows,
        "rpm": rpm if rpm is not None else [10000.0] * rows,
        "max_rpm": [ceiling] * rows,
        "clutch": clutch if clutch is not None else [0.0] * rows,
        "throttle": throttle if throttle is not None else [0.0] * rows,
        "brake": brake if brake is not None else [0.0] * rows,
    }
    return columns


def _over(columns: dict[str, list], **kwargs) -> list[shifts.Buzz]:
    return shifts.buzzes(columns["t_s"], columns["lap_dist_m"], columns["rpm"],
                         columns["max_rpm"], columns["clutch"], columns["throttle"],
                         columns["brake"], columns["speed_kmh"], columns["gear"], **kwargs)


def _dropped(columns: dict[str, list]) -> list[shifts.DropOut]:
    return shifts.drop_outs(columns["t_s"], columns["lap_dist_m"], columns["gear"],
                            columns["clutch"], columns["rpm"], columns["speed_kmh"],
                            columns["throttle"], columns["brake"])


# ------------------------------------------------------------------------------------------------
# 1. The rev limit, one reading at a time
# ------------------------------------------------------------------------------------------------

def test_the_ceiling_itself_is_not_over_the_ceiling():
    """1 rpm past the ceiling is over it; the ceiling itself is not. The limit is not a band."""
    assert shifts.flash_lit(12601.0, 12600.0) is True
    assert shifts.flash_lit(12600.0, 12600.0) is False
    assert shifts.flash_lit(12599.0, 12600.0) is False


def test_a_reading_the_game_has_not_sent_is_not_a_flash():
    """An empty rpm, an empty ceiling, or a ceiling of 0 is not 0 rpm — it is no answer at all.

    A closed game leaves 0 in both channels, and 0 is not over 0: the flash must not light on the
    desktop with nothing running. A ceiling too low to be an engine is the same absence, and without
    that floor `rpm > ceiling` would be `rpm > 0` — lit whenever the engine turned, which is what an
    unfilled `MaxRpm` would look like on the rig.
    """
    assert shifts.flash_lit(None, 12600.0) is False
    assert shifts.flash_lit(13000.0, None) is False
    assert shifts.flash_lit(0.0, 0.0) is False
    assert shifts.flash_lit(float("nan"), 12600.0) is False
    assert shifts.flash_lit(2000.0, 500.0) is False
    assert shifts.flash_lit(2000.0, 0.0) is False
    assert shifts.flash_lit(12601.0, shifts.MIN_CEILING_RPM) is True


# ------------------------------------------------------------------------------------------------
# 2. A buzz is one stretch, and what kind it was
# ------------------------------------------------------------------------------------------------

def _two_stretches(gap_rows: int) -> dict[str, list]:
    """Two 0.1 s stretches over the ceiling, `gap_rows` rows apart, throttle open."""
    rows = 60
    rpm = [10000.0] * rows
    for index in (10, 11, 12):                       # 0.1 s at 30 Hz
        rpm[index] = 12900.0
    start = 13 + gap_rows
    for index in (start, start + 1, start + 2):
        rpm[index] = 12900.0
    return _lap(rows, rpm=rpm, throttle=[1.0] * rows)


def test_stretches_closer_than_the_gap_are_one_buzz():
    """0.1 s apart is one sound to the driver, so it is one buzz — that is what the gap is for."""
    found = _over(_two_stretches(gap_rows=3))         # 3 rows = 0.10 s
    assert len(found) == 1
    assert found[0].start == 10
    assert found[0].from_m == pytest.approx(20.0)


def test_stretches_further_apart_than_the_gap_are_two_buzzes():
    found = _over(_two_stretches(gap_rows=12))        # 12 rows = 0.40 s
    assert len(found) == 2
    assert [round(buzz.from_m) for buzz in found] == [20, 50]


def test_a_buzz_carries_its_peak_and_how_far_past_the_ceiling_it_went():
    """The 2026-12-12 drive's worst row is 13 684 rpm against a 12 600 ceiling: 8.6 % past it."""
    rows = 30
    rpm = [10000.0] * rows
    rpm[10] = 13684.0
    rpm[11] = 12700.0
    found = _over(_lap(rows, rpm=rpm, throttle=[1.0] * rows))
    assert len(found) == 1
    assert found[0].peak_rpm == 13684.0
    assert found[0].ceiling_rpm == CEILING
    assert found[0].over_pct == pytest.approx(8.603, abs=1e-3)
    assert found[0].duration_s == pytest.approx(DT_S)


def test_a_buzz_is_the_limiter_when_the_throttle_is_open_and_a_downshift_when_it_is_shut():
    """Two rows over the ceiling in the same place, told apart only by the pedal and the brake."""
    rows = 30
    rpm = [10000.0] * rows
    for index in (10, 11):
        rpm[index] = 13000.0
    limiter = _over(_lap(rows, rpm=rpm, throttle=[1.0] * rows))
    downshift = _over(_lap(rows, rpm=rpm, throttle=[0.0] * rows, brake=[0.0] * 9 + [0.4] * 21,
                           clutch=[0.1] * rows))
    assert [buzz.kind for buzz in limiter] == [shifts.LIMITER]
    assert [buzz.kind for buzz in downshift] == [shifts.DOWNSHIFT]
    assert limiter[0].clutch_in is False and downshift[0].braking is True


def test_an_empty_row_is_not_over_the_ceiling_and_a_gap_in_the_channel_is_two_buzzes():
    """A gap in the channel is not a number (§13 D1): nothing is assumed through it.

    Half a second of empty `rpm` between two stretches is longer than `BUZZ_GAP_S`, so the clock —
    not the row count — is what decides: two buzzes, and the peak is the one real reading.
    """
    rows = 40
    rpm = [10000.0] * rows
    for index in (10, 11, 12, 27, 28, 29):
        rpm[index] = 13000.0
    for index in range(13, 27):
        rpm[index] = None
    found = _over(_lap(rows, rpm=rpm, throttle=[1.0] * rows))
    assert len(found) == 2
    assert [buzz.start for buzz in found] == [10, 27]
    assert [buzz.peak_rpm for buzz in found] == [13000.0, 13000.0]


def test_the_summary_states_what_it_measured():
    """The share of the lap is the buzzes' own time over the lap's own length, not an estimate."""
    rows = 60
    rpm = [10000.0] * rows
    for index in (10, 11, 12):
        rpm[index] = 13000.0
    found = _over(_lap(rows, rpm=rpm, throttle=[1.0] * rows))
    told = shifts.summary(found, [], lap_s=2.0)
    assert told["buzzes"] == 1
    assert told["kinds"][shifts.LIMITER] == 1
    assert told["over_s"] == round(2 * DT_S, 3)
    assert told["share_pct"] == pytest.approx(100.0 * (2 * DT_S) / 2.0, abs=1e-3)
    assert told["drop_outs"] == 0


# ------------------------------------------------------------------------------------------------
# 3. A gear that did not take
# ------------------------------------------------------------------------------------------------

def _drop_out_rows(*, gear_after: int = 4, clutch: float = 0.0, speed: float = 210.0,
                   zero_rows: int = 7, rpm_in_zero: float = 12800.0) -> dict[str, list]:
    """A 4th-gear pull, seven rows of gear 0 with the pedal out, then `gear_after`."""
    rows = 10 + zero_rows + 10
    gear = [4] * 10 + [0] * zero_rows + [gear_after] * (rows - 10 - zero_rows)
    pedal = [0.0] * rows
    for index in range(10, 10 + zero_rows):
        pedal[index] = clutch
    engine = [10900.0] * rows
    for index in range(10, 10 + zero_rows):
        engine[index] = rpm_in_zero
    return _lap(rows, gear=gear, clutch=pedal, rpm=engine, throttle=[1.0] * rows,
                speed=[speed] * rows)


def test_a_gear_that_did_not_take_is_one_gear_zero_with_the_pedal_out():
    """The recorded case: pedal out, 210 km/h, the same gear either side, under power."""
    found = _dropped(_drop_out_rows())
    assert len(found) == 1
    assert found[0].before == 4 and found[0].after == 4 and found[0].same_gear is True
    assert found[0].duration_s == pytest.approx(6 * DT_S)
    assert found[0].from_m == pytest.approx(20.0)
    assert found[0].speed_kmh == 210.0
    assert found[0].throttle_max == 1.0


def test_a_shift_that_ended_in_another_gear_is_not_reported():
    """The driver's hand changed the gear. Ordinary shifts are `analysis.gears`' business."""
    assert _dropped(_drop_out_rows(gear_after=5)) == []


def test_a_gear_zero_with_the_clutch_pressed_is_the_shift_cut_and_not_reported():
    assert _dropped(_drop_out_rows(clutch=1.0)) == []


def test_a_gear_zero_at_five_kmh_is_a_car_being_parked():
    assert _dropped(_drop_out_rows(speed=5.0)) == []


def test_a_gear_zero_held_for_two_seconds_is_a_coast_in_neutral():
    """Longer than `gears.SHIFT_HELD_S`, so it is the driver coasting — `analysis.gears`' call."""
    assert _dropped(_drop_out_rows(zero_rows=61)) == []


def test_the_live_half_of_the_rule_is_the_same_predicate():
    """What an overlay can test frame by frame, before the run's other side is known."""
    assert shifts.drop_out_lit(0, 0.0, 210.0) is True
    assert shifts.drop_out_lit(0, 0.9, 210.0) is False
    assert shifts.drop_out_lit(4, 0.0, 210.0) is False
    assert shifts.drop_out_lit(0, 0.0, 5.0) is False
    assert shifts.drop_out_lit("N", 0.0, 210.0) is False      # a word is not a gear here
    assert shifts.drop_out_lit(None, 0.0, 210.0) is False


# ------------------------------------------------------------------------------------------------
# 4. The drive itself: both rules, both copies of it
# ------------------------------------------------------------------------------------------------

@needs_native
def test_the_rev_limit_on_the_drive_is_over_the_line_over_and_over():
    """It is a limiter lamp, not a mistake flash: measured, it lights about a hundred times a lap.

    The bounds are wide on purpose — they say "this is everywhere, not rare" — because the exact
    count is the sampler's as much as the driver's, and the next test measures that difference.
    """
    answers = shifts.of_folder(NATIVE)
    assert sorted(answers) == [1, 2, 3, 4, 5, 6, 7, 8]
    for number, answer in answers.items():
        told = answer["summary"]
        if number == 8:                                    # the out-lap, half a lap of it
            assert told["buzzes"] <= 5
            continue
        assert 20 <= told["buzzes"] <= 160, told
        assert 3.0 <= told["share_pct"] <= 6.0, told
        assert told["peak_rpm"] > CEILING, told
        assert told["kinds"][shifts.LIMITER] > told["kinds"][shifts.DOWNSHIFT], told


@needs_native
@needs_simhub
def test_the_two_copies_of_the_drive_agree_on_the_buzzes_and_on_the_missed_gears():
    """One drive, two samplings: 43.79 Hz and 52.9 Hz. The events survive it; the count moves."""
    native = shifts.of_folder(NATIVE)
    simhub = shifts.of_folder(SIMHUB)
    assert sorted(native) == sorted(simhub)
    #: the same row to a tenth: the native copy carries AMS2's own float32, the SimHub one 0.1 rpm
    assert native[1]["summary"]["peak_rpm"] == pytest.approx(13684.4, abs=0.1)
    assert simhub[1]["summary"]["peak_rpm"] == pytest.approx(13684.4, abs=0.1)

    total_native = sum(answer["summary"]["buzzes"] for answer in native.values())
    total_simhub = sum(answer["summary"]["buzzes"] for answer in simhub.values())
    assert abs(total_native - total_simhub) <= 0.05 * max(total_native, total_simhub), (
        total_native, total_simhub)

    for answers in (native, simhub):
        for number, answer in answers.items():
            metres = answer["summary"]["at_m"]
            if number == 4:
                assert metres == pytest.approx([9205.0, 9882.0], abs=1.0), answer["summary"]
            else:
                assert metres == [], (number, answer["summary"])


@needs_native
def test_the_recorded_missed_gear_is_a_gear_zero_under_power_with_the_pedal_out():
    """The 9 882 m one: fourth gear, throttle open, pedal out, the engine on the cut at 12 932 rpm.

    This is the case the overlay's formula can see. The 9 205 m one is the same shape with the
    throttle shut under the brakes, which the formula cannot see — that is why the flash is drawn
    from the gear and the pedal and not from the throttle alone.
    """
    answer = shifts.of_folder(NATIVE)[4]
    by_metre = {round(drop.at_m): drop for drop in answer["drop_outs"]}
    assert sorted(by_metre) == [9205, 9882]
    powered = by_metre[9882]
    assert powered.before == 4 and powered.after == 4
    assert powered.throttle_max == 1.0
    assert powered.speed_kmh > 200.0
    assert powered.peak_rpm > CEILING
    braked = by_metre[9205]
    assert braked.throttle_max == 0.0
    assert braked.braking is True
