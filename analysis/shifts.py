"""What the recording can say about the rev limit, and about a gear that did not take.

The driver asked for the gear number to flash at the rev limit and on a missed shift or grinding.
Two of those three are answerable from the numbers the game already writes, and one is not:

* **the rev limit** — `rpm` against the recording's own ceiling, `max_rpm`. Measured on the
  2026-12-12 Nordschleife drive (eight laps, the same drive recorded twice, through SimHub at
  52.9 Hz and through AMS2's shared memory at 43.79 Hz): `max_rpm` is a constant 12 600 over every
  lap of both copies, while `rpm` reaches 13 684 — 108.6 % of it — in first, second and third gear
  at full throttle and again on downshifts under the brakes. 1 343 stretches of the SimHub copy sit
  above the ceiling and 1 409 of the native one, which are 777 and 792 buzzes once stretches less
  than 0.25 s apart are one buzz: a median of 85 ms and 78 ms, a 90th percentile of 413 and 421 ms,
  125.1 s and 119.7 s of the eight laps. The 2 % between the copies is the sampling, not the
  driving: they are the same drive. So "at the rev limit" is measurable and the overlay may draw
  it — as often as a hundred times a lap, which makes it a limiter lamp and not a mistake flash;
* **a gear that did not take** — the recording writes gear 0 for a moment at almost every shift
  (`analysis.gears`), which is why that module calls a short gear-0 run the shift cut. The cut is
  *the driver's own hand*: of the 710 gear-0 runs on this drive, 705 carry a clutch press at some
  point in them in the SimHub copy and 706 in the native one. The exception is the interesting one —
  a gear-0 run with the pedal **out**, the car rolling, and the last gear before it the same as the
  first gear after it. Then the box came out of gear under its own steam, nothing was selected, and
  the car carried on in the gear it had. There are exactly two of those on this drive (lap 4,
  9 205 m and 9 882 m), and the same two in the other copy of the same drive;
* **grinding** — **not** measurable, and this module does not pretend to. Neither SimHub's plugin
  API (1 647 lines of it, `simhub-kit/SIMHUB-PLUGIN-LIBRARY.txt`) nor AMS2's shared memory (the
  158-field table in `docs/reference/ams2-shm.md`) carries a gearbox, transmission or grinding
  field: the gear-adjacent ones are `Gear`, `Clutch`, `Rpms`, `MaxRpm`, `FilteredRpms` and the
  `CarSettings_*` red-line properties. A grind in a car whose box the game does not model as a
  machine is a sound, not a number.

The two rules below are therefore what the overlay may act on, and the tests pin each of them
against hand-written rows and — when the drive is on the machine — against the drive itself.

Where the two thresholds come from, all measured on that drive:

* `REDLINE = 1.0`: `rpm > max_rpm` needs no fraction of its own — the ceiling is in the file, on
  every row. It is also the point past which the game's own `engine_damage` climbs faster: the
  median cost of a row is 0.0000010 of it in every band below 12 600 rpm, and 0.0000040 above it
  (the mean, which the spikes move, is 0.0000013–0.0000016 below the line and 0.0000165 above).
* `BUZZ_GAP_S = 0.25`: the limiter cuts and re-lights several times a second. Two stretches closer
  together than this are one sound to the driver, so they are one buzz, one word on the page, and
  one flash.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from analysis import gears

__all__ = [
    "REDLINE",
    "MIN_CEILING_RPM",
    "BUZZ_GAP_S",
    "LIMITER_THROTTLE",
    "MOVING_KMH",
    "CLUTCH_OUT",
    "DROPOUT_MAX_S",
    "LIMITER",
    "DOWNSHIFT",
    "OTHER",
    "Buzz",
    "DropOut",
    "buzzes",
    "drop_outs",
    "over_redline_s",
    "flash_lit",
    "drop_out_lit",
    "summary",
    "of_folder",
    "main",
]

#: `rpm` above `max_rpm` × this is over the red line. 1.0 because the ceiling is in the file.
REDLINE = 1.0
#: A ceiling below this is a channel that was not filled, not a red line: no engine is limited under
#: 1 000 rpm, and a rule that trusted a zero would light whenever the engine turned. The overlay's
#: formula carries the same floor — with `MaxRpm` empty the comparison would be `rpm > 0`.
MIN_CEILING_RPM = 1000.0
#: Two stretches over the red line closer together than this are one buzz (seconds).
BUZZ_GAP_S = 0.25
#: A throttle reading at or above this during a buzz makes it the limiter rather than a downshift.
LIMITER_THROTTLE = 0.5
#: Below this speed a gear-0 run is not a shift that failed, it is a car being parked (km/h).
MOVING_KMH = 20.0
#: A clutch reading at or below this is the pedal out — the drive line is the gearbox's job.
CLUTCH_OUT = 0.5
#: A gear-0 run longer than this with the pedal out is the driver coasting in neutral (seconds).
DROPOUT_MAX_S = gears.SHIFT_HELD_S

LIMITER = "limiter"
DOWNSHIFT = "downshift"
OTHER = "other"


def _f(value: Any) -> float | None:
    """One cell as a float, or `None` for an empty / NaN / non-numeric one (CONTRACT §13 D1)."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if number != number else number


def _at(values: Sequence[Any], index: int) -> float | None:
    return _f(values[index]) if 0 <= index < len(values) else None


def _max_of(values: Sequence[Any], start: int, end: int) -> float | None:
    seen = [number for number in (_f(value) for value in values[start:end + 1]) if number is not None]
    return max(seen) if seen else None


def _min_of(values: Sequence[Any], start: int, end: int) -> float | None:
    seen = [number for number in (_f(value) for value in values[start:end + 1]) if number is not None]
    return min(seen) if seen else None


@dataclass(slots=True)
class Buzz:
    """One stretch with the engine over the recording's ceiling, and what the driver was doing.

    `start`/`end` are row indices into the columns it was measured on, `from_m`/`to_m` the distances
    of those two rows. `kind` is `limiter` (throttle open: the driver is sitting on the cut),
    `downshift` (throttle shut: the gear dragged the engine up) or `other` (neither — a limiter
    blip on a closed throttle, or a row whose pedal and brake are both missing).
    """

    start: int
    end: int
    from_m: float
    to_m: float
    duration_s: float
    peak_rpm: float
    ceiling_rpm: float
    throttle_max: float | None
    clutch_in: bool | None
    braking: bool | None
    speed_kmh: float | None
    gear_before: int | None
    gear_after: int | None
    kind: str

    @property
    def at_m(self) -> float:
        """Where the buzz is on the lap: the distance it started at."""
        return self.from_m

    @property
    def over_pct(self) -> float:
        """How far past the ceiling the engine went, in per cent of it — `8.6` for 13 684 / 12 600."""
        if not self.ceiling_rpm:
            return 0.0
        return (self.peak_rpm / self.ceiling_rpm - 1.0) * 100.0


@dataclass(slots=True)
class DropOut:
    """One gear-0 run the clutch pedal does not explain: the box came out and nothing went in.

    `same_gear` is True when the last gear engaged before the run is the first one after it — the
    car carried on in the gear it already had. A run with a *different* gear either side is an
    ordinary shift (some of them use only part of the pedal), and is not reported.
    """

    start: int
    end: int
    from_m: float
    to_m: float
    duration_s: float
    before: int | None
    after: int | None
    peak_rpm: float | None
    speed_kmh: float | None
    throttle_max: float | None
    braking: bool | None

    @property
    def at_m(self) -> float:
        return self.from_m

    @property
    def same_gear(self) -> bool:
        return self.before is not None and self.before == self.after


# ------------------------------------------------------------------------------------------------
# The rev limit
# ------------------------------------------------------------------------------------------------

def flash_lit(rpm: Any, redline: Any, *, fraction: float = REDLINE) -> bool:
    """Does one reading sit over the red line? The rule the overlay's formula computes.

    An empty reading either side is not a flash: a value the game has not sent yet is not 0
    (CONTRACT §13 D1), and a dashboard that lit up on an absent rpm would flash at every pause. A
    ceiling below `MIN_CEILING_RPM` is the same kind of absence — a channel that is not filled — and
    answering "over the line" against it would light the gear whenever the engine turned.
    """
    value, ceiling = _f(rpm), _f(redline)
    if value is None or ceiling is None or ceiling < MIN_CEILING_RPM:
        return False
    return value > ceiling * fraction


def buzzes(t: Sequence[Any], d: Sequence[Any], rpm: Sequence[Any], max_rpm: Sequence[Any],
           clutch: Sequence[Any] | None = None, throttle: Sequence[Any] | None = None,
           brake: Sequence[Any] | None = None, speed: Sequence[Any] | None = None,
           gear: Sequence[Any] | None = None, *, gap_s: float = BUZZ_GAP_S,
           limiter_throttle: float = LIMITER_THROTTLE) -> list[Buzz]:
    """Every stretch of the lap with `rpm` over `max_rpm`, stretches closer than `gap_s` merged.

    The columns must be aligned with each other — the recorded rows, not a decimated grid. A row
    whose `rpm` or `max_rpm` is empty is not over anything and is not part of a buzz.
    """
    count = len(rpm)
    runs: list[tuple[int, int]] = []
    index = 0
    while index < count:
        if not flash_lit(_at(rpm, index), _at(max_rpm, index)):
            index += 1
            continue
        start = index
        index += 1
        while index < count and flash_lit(_at(rpm, index), _at(max_rpm, index)):
            index += 1
        runs.append((start, index - 1))
    merged: list[list[int]] = []
    for start, end in runs:
        if merged and _gap(t, merged[-1][1], start) <= gap_s:
            merged[-1][1] = end
        else:
            merged.append([start, end])
    out: list[Buzz] = []
    for start, end in merged:
        out.append(_buzz(t, d, rpm, max_rpm, clutch, throttle, brake, speed, gear, start, end,
                         limiter_throttle))
    return out


def _next_gear(gear: Sequence[Any], index: int, step: int) -> int | None:
    """The first gear above neutral walking from `index` by `step`, or `None` (as `gears.runs`)."""
    while 0 <= index < len(gear):
        value = _f(gear[index])
        if value is not None and int(round(value)) > gears.NEUTRAL_GEAR:
            return int(round(value))
        index += step
    return None


def _gap(t: Sequence[Any], before: int, after: int) -> float:
    first, second = _at(t, before), _at(t, after)
    if first is None or second is None:
        return math.inf
    return max(0.0, second - first)


def _buzz(t: Sequence[Any], d: Sequence[Any], rpm: Sequence[Any], max_rpm: Sequence[Any],
          clutch: Sequence[Any] | None, throttle: Sequence[Any] | None, brake: Sequence[Any] | None,
          speed: Sequence[Any] | None, gear: Sequence[Any] | None, start: int, end: int,
          limiter_throttle: float) -> Buzz:
    from_m = _at(d, start) or 0.0
    to_m = _at(d, end) if _at(d, end) is not None else from_m
    first, last = _at(t, start), _at(t, end)
    duration = (last - first) if first is not None and last is not None else 0.0
    peaks = [number for number in (_f(value) for value in rpm[start:end + 1]) if number is not None]
    ceilings = [number for number in (_f(value) for value in max_rpm[start:end + 1])
                if number is not None]
    peak = max(peaks) if peaks else 0.0
    ceiling = max(ceilings) if ceilings else 0.0
    throttle_max = _max_of(throttle, start, end) if throttle is not None else None
    clutch_max = _max_of(clutch, start, end) if clutch is not None else None
    brake_max = _max_of(brake, start, end) if brake is not None else None
    speed_kmh = _max_of(speed, start, end) if speed is not None else None
    clutch_in = None if clutch_max is None else clutch_max >= gears.CLUTCH_IN
    braking = None if brake_max is None else brake_max >= 0.05
    if throttle_max is not None and throttle_max >= limiter_throttle and not braking:
        kind = LIMITER
    elif throttle_max is not None and throttle_max < limiter_throttle:
        kind = DOWNSHIFT
    else:
        kind = OTHER
    before = _next_gear(gear, start - 1, -1) if gear is not None else None
    after = _next_gear(gear, end + 1, 1) if gear is not None else None
    return Buzz(start=start, end=end, from_m=float(from_m), to_m=float(to_m),
                duration_s=duration, peak_rpm=peak, ceiling_rpm=ceiling,
                throttle_max=throttle_max, clutch_in=clutch_in, braking=braking,
                speed_kmh=speed_kmh, gear_before=before, gear_after=after, kind=kind)


def over_redline_s(found: Sequence[Buzz]) -> float:
    """How long the engine spent over the red line: the buzzes' durations, added up."""
    return sum(buzz.duration_s for buzz in found)


# ------------------------------------------------------------------------------------------------
# The gear that did not take
# ------------------------------------------------------------------------------------------------

def drop_out_lit(gear: Any, clutch: Any, speed_kmh: Any, *, clutch_out: float = CLUTCH_OUT,
                 moving_kmh: float = MOVING_KMH) -> bool:
    """Is one reading a gear-0 with the pedal out in a moving car? Half of the rule, frame by frame.

    The other half — that no gear was selected either side — needs the run, so a live overlay can
    only have this much. See `drop_outs` for why the run matters.

    The gear here is the **recorded channel**: an integer, 0 for neutral (CONTRACT Appendix A). An
    overlay reads SimHub's own `Gear`, which is the word `'N'`, so the formula in the generator
    compares the word where this compares 0; the two are the same rule on the two shapes the number
    arrives in, and `'N'` is not a gear here.
    """
    value = _f(gear)
    pedal = _f(clutch)
    speed = _f(speed_kmh)
    if value is None or pedal is None or speed is None:
        return False
    return value <= gears.NEUTRAL_GEAR and pedal < clutch_out and speed > moving_kmh


def drop_outs(t: Sequence[Any], d: Sequence[Any], gear: Sequence[Any], clutch: Sequence[Any],
              rpm: Sequence[Any], speed: Sequence[Any], throttle: Sequence[Any] | None = None,
              brake: Sequence[Any] | None = None, *,
              clutch_out: float = CLUTCH_OUT, moving_kmh: float = MOVING_KMH,
              longest_s: float = DROPOUT_MAX_S) -> list[DropOut]:
    """Every gear-0 run where the pedal was out, the car was rolling, and the gear did not change.

    `analysis.gears.runs` already finds the runs and names what each one is; this reads the ones
    that keep the same gear either side and asks the pedal and the speed. A run the clutch did not
    cause, in a car that was moving, that ends in the gear it started in, is a selection the box did
    not make — the one thing about a missed shift the numbers can carry.
    """
    found: list[DropOut] = []
    for run in gears.runs(t, d, gear, clutch):
        if run.before is None or run.after is None or run.before != run.after:
            continue
        if run.duration_s > longest_s:
            continue
        peak_clutch = _max_of(clutch, run.start, run.end)
        peak_speed = _max_of(speed, run.start, run.end)
        if peak_clutch is None or peak_clutch >= clutch_out:
            continue
        if peak_speed is None or peak_speed <= moving_kmh:
            continue
        peak_rpm = _max_of(rpm, run.start, run.end)
        throttle_max = _max_of(throttle, run.start, run.end) if throttle is not None else None
        brake_max = _max_of(brake, run.start, run.end) if brake is not None else None
        found.append(DropOut(start=run.start, end=run.end, from_m=run.from_m, to_m=run.to_m,
                             duration_s=run.duration_s, before=run.before, after=run.after,
                             peak_rpm=peak_rpm, speed_kmh=peak_speed, throttle_max=throttle_max,
                             braking=None if brake_max is None else brake_max >= 0.05))
    return found


# ------------------------------------------------------------------------------------------------
# One answer for a page, and one for the command line
# ------------------------------------------------------------------------------------------------

def summary(found: Sequence[Buzz], dropped: Sequence[DropOut], lap_s: float | None = None) -> dict[str, Any]:
    """The counts a page or a report prints, with every number it states measured from the rows."""
    kinds = {LIMITER: 0, DOWNSHIFT: 0, OTHER: 0}
    for buzz in found:
        kinds[buzz.kind] = kinds.get(buzz.kind, 0) + 1
    over = over_redline_s(found)
    return {
        "buzzes": len(found),
        "kinds": kinds,
        "peak_rpm": max((buzz.peak_rpm for buzz in found), default=None),
        "over_pct": max((buzz.over_pct for buzz in found), default=None),
        "over_s": round(over, 3),
        "share_pct": round(100.0 * over / lap_s, 3) if lap_s else None,
        "longest_s": max((buzz.duration_s for buzz in found), default=None),
        "drop_outs": len(dropped),
        "at_m": [round(drop.at_m, 1) for drop in dropped],
    }


#: The columns these rules need. A lap that does not state one of them is read without it and the
#: rule that needs it answers nothing for that lap — never a zero, and never a guess.
COLUMNS = ("t_s", "lap_dist_m", "speed_kmh", "gear", "rpm", "max_rpm", "clutch", "throttle", "brake")


def of_folder(folder: str | Path) -> dict[int, dict[str, Any]]:
    """Both rules applied to every lap of one drive, keyed by lap number.

    The store is asked only for the columns the file already states (`laps.columns.load`), so this
    costs no re-read of a lap that has one, and a lap recorded before a column existed simply has no
    answer from the rule that needed it.
    """
    from laps import columns as lap_columns

    out: dict[int, dict[str, Any]] = {}
    for path in lap_columns.lap_files(folder):
        number = int("".join(char for char in path.stem if char.isdigit()) or 0)
        store = None
        for build in (False, True):                # a store that is there first, a rebuild only after
            try:
                store = lap_columns.load(path, build=build)
                break
            except (lap_columns.StoreError, OSError, ValueError, KeyError):
                store = None
        if store is None:
            continue
        values = {name: store.values(name) if store.has(name) else [] for name in COLUMNS}
        if not values["rpm"] or not values["max_rpm"] or not values["gear"]:
            continue
        found = buzzes(values["t_s"], values["lap_dist_m"], values["rpm"], values["max_rpm"],
                       values["clutch"] or None, values["throttle"] or None,
                       values["brake"] or None, values["speed_kmh"] or None,
                       values["gear"] or None)
        dropped: list[DropOut] = []
        if values["clutch"] and values["speed_kmh"]:
            dropped = drop_outs(values["t_s"], values["lap_dist_m"], values["gear"],
                                values["clutch"], values["rpm"], values["speed_kmh"],
                                values["throttle"] or None, values["brake"] or None)
        times = [stamp for stamp in (_f(value) for value in values["t_s"])
                 if stamp is not None]
        lap_s = (times[-1] - times[0]) if len(times) > 1 else None
        out[number] = {"summary": summary(found, dropped, lap_s),
                       "buzzes": found, "drop_outs": dropped}
    return out


def _line(where: str, answer: dict[str, Any]) -> str:
    told = answer["summary"]
    parts = [f"{where}: over the red line {told['buzzes']} times, {told['over_s']:.1f} s"]
    if told.get("share_pct") is not None:
        parts.append(f"({told['share_pct']:.2f} % of the lap)")
    if told.get("peak_rpm"):
        parts.append(f"worst {told['peak_rpm']:.0f} rpm, {told['over_pct']:.1f} % past it")
    parts.append(f"limiter {told['kinds'].get(LIMITER, 0)}, downshift "
                 f"{told['kinds'].get(DOWNSHIFT, 0)}, other {told['kinds'].get(OTHER, 0)}")
    line = ", ".join(parts)
    if told["drop_outs"]:
        metres = ", ".join(f"{metre:.0f}" for metre in told["at_m"])
        line += f"; gear 0 with the pedal out and no gear selected {told['drop_outs']} times at {metres} m"
    else:
        line += "; no gear 0 with the pedal out and no gear selected"
    return line


def main(argv: Sequence[str] | None = None) -> int:
    import sys

    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("usage: python3 -m analysis.shifts <drive folder>")
        return 2
    answers = of_folder(args[0])
    if not answers:
        print(f"no lap of {args[0]} states rpm and max_rpm")
        return 1
    for number in sorted(answers):
        print(_line(f"lap {number}", answers[number]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
