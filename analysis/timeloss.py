"""Time lost per corner against the best lap (CONTRACT.md §7).

The question this module answers, in the driver's words: *on this lap, where did the time go?*
The answer is a curve and a table.

**The curve.** Two laps are aligned by distance, not by time: `lap_dist_m` is the only coordinate
both laps share, and it is monotone in `t_s` for a car that only goes forwards (§6, `CrossingRule`).
So for each lap we build `t(s)` by linear interpolation of the recorded clock against the recorded
distance, and the delta curve is `delta(s) = t_lap(s) - t_ref(s)`. A standstill costs no distance and
`paused_seconds` (laps/split.py) already measures how many seconds of `t_s` the car spent not moving,
so that time is subtracted from `t_lap` before the curve is formed: the delta curve is a *driven*
delta. Because a pause is a jump of `t_s` at a constant `s`, removing it shifts the curve by a
constant after the pause and leaves every corner's loss unchanged — the one property that makes this
the right place to remove it.

**The table.** The loss is additive for free: `delta(s1) - delta(s0)` telescopes over any partition of
`[s0, s1]`. So the lap is *partitioned*, not sampled: every metre belongs to exactly one interval, and
each interval is labelled a zone of a corner or the stretch after one. Then

    sum of all zone losses == delta(curve end) - delta(curve start)

exactly, to float rounding. That identity is the acceptance test (`LapComparison.additivity`), and it
holds for any corner table handed in, because nothing in the arithmetic depends on where the corners
are — only on the intervals tiling the lap.

**The corners.** `analysis.corners` owns corner detection. This module will use any corner table (`CornerTable`), and
when it is given none it derives one from *measured events on the reference lap*: a corner is a
minimum of the smoothed speed with a prominence of at least 10 km/h, its entry is the brake application
that precedes it (or the lift point when there is none), its end is where it has recovered 75 % of its
speed deficit, and the apex zone ends at the throttle pick-up. A flat-out kink is not a corner here —
either it has no speed minimum to find, or the driver neither braked nor lifted for it — so it cannot be
given a braking/apex/exit split; any time lost there lands in the stretch between corners, where it is
still counted.

**Zone attribution is on the reference's boundaries.** The delta is divided at the *best* lap's
turn-in, apex and throttle pick-up, because those are one fixed frame both laps can be compared in.
The other lap's own braking point, apex speed, pick-up and gear are reported next to them, so the
comparison reads "this lap braked 12 m later, apex 8 km/h slower, back on the throttle 30 m later" while the
seconds stay consistent.

Sign: `time_lost_s` is positive when the lap is slower than the reference. A zone where the lap
*gained* is negative, and that is information, not a bug.
"""

from __future__ import annotations

import operator
import bisect
import csv
import json
import math
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

from core import memory
from core.contract import CornerReport, DeltaCurve, LapAnalysis, ZoneReport
from core.csvio import parse_value
from core.session import lap_length_m
from laps.classify import lap_validity
from laps.split import PAUSE_MIN_GAP_S, PAUSE_SPEED_RATIO, paused_seconds

# --------------------------------------------------------------------------------------------------
# Constants. Every number that changes a result is here, with the measurement that set it.
# --------------------------------------------------------------------------------------------------

GRID_M = 2.0                # resampling step along the lap; 45 Hz at 200 km/h is a row every 1.2 m
SMOOTH_M = 10.0             # moving average over ±5 m: kills the 45 Hz jitter, keeps a 25 m corner
PROM_MIN_KMH = 10.0         # a speed dip shallower than this is not a corner the driver brakes for
APEX_SEP_M = 80.0           # two minima closer than this are one corner (a double apex or an S driven
                            # as one); measured: at 30 m the Arena's minima at 655.7 and 711.7 m left
                            # a 2 m braking zone between them
PROM_WINDOW_M = 200.0       # the "surrounding" speed a dip is measured against
BRAKE_LOOKBACK_M = 350.0    # a braking point more than this before the apex is not this corner's
EXIT_FRACTION = 0.75        # the corner ends at 75 % of the speed deficit recovered
EXIT_MAX_M = 400.0          # ...and never more than 400 m after the apex
BRK_ON = 0.05               # brake channel above this is a brake application (0..1 in the recording)
THR_PICKUP = 0.95           # throttle above this is "on the throttle"
PICKUP_CONFIRM = 2          # ...for 2 consecutive grid points (4 m), so a twitch is not a pick-up
TIE_EPS_M = 1e-9

#: The channels a `LapTrace` carries, one list each, all the same length as `t` and `s`.
#:
#: `clutch` is here for **one** rule: a shift reads gear 0 for a moment, and telling that cut from a
#: real neutral needs the pedal (`analysis.gears`, G38 — the Graphs gear chart, the crash detector's
#: "in neutral through the braking zone" and the Report's apex gear all ask it). It is a §2 column of
#: the lap file, so it costs its own parse and nothing else: measured on this machine, thirteen
#: Nordschleife laps went from 9.21 s to 9.35 s to read (+1.5 %) and the parse's peak from 137.2 MB to
#: 145.5 MB (+8.3 MB), and the 28-lap Monza drive from 3.80 s to 3.79 s and 53.5 MB to 57.1 MB.
CHANNELS = ("speed_kmh", "brake", "throttle", "clutch", "gear", "rpm", "lat_g", "long_g",
            "steering", "x_m", "z_m", "lap_valid")


class EmptyLap(ValueError):
    """The lap has no usable distance/time rows, so no curve can be formed."""


# --------------------------------------------------------------------------------------------------
# Rows -> a distance-parameterised trace
# --------------------------------------------------------------------------------------------------


def _f(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return number


#: A backwards step smaller than this is the game re-reporting a position the car already passed, not
#: a different place on the lap: that sample is dropped and the lap keeps its whole prefix (G7). The
#: number is a channel resolution, not a taste: at 300 km/h and 43.7 Hz one row covers 1.9 m, so a
#: metre or two back is what a stale `lap_dist_m` looks like. Measured: the largest backwards step on
#: the two real drives while the car was moving is 0.209 m (16:03 lap 10, last row, at 241.6 km/h) and
#: the 2026-11-29 rig best lap ended 0.209 m behind its previous sample (E1); Imola lap 4 steps back
#: 1.3 m at 4 777.9 m while the car is doing 70-114 km/h and is a complete, valid 121.016 s lap
#: (rig 2026-11-30 §2.1).
SLIP_M = 3.0

#: A backwards step this large is a different place on the lap whatever the car was doing: the last
#: real backwards step before the lap's rows must be dropped. Measured, all four on the two real
#: drives: 574.48 m (11:34 lap 1), 10 219.70 m (16:03 lap 7), 550.27 m and 16 126.37 m (16:03 lap 12).
#: This is not a forward-hole figure: the same recordings carry *forward* jumps of up to 117.5 m
#: (16:03 lap 8, 289 km/h) where a run of frames was lost and the clock covers what the rows do not,
#: so a big distance step on its own is not evidence of a teleport -- only a *backwards* one is.
RESTART_M = 25.0

#: A backwards step between `SLIP_M` and `RESTART_M` is a restart when the car was not driving across
#: it: a stationary car cannot change its lap distance. Measured: the pit-box re-reports read 0.0/0.5
#: km/h across 8.932 s (11:34 lap 1) and 0.3/0.3 km/h across 5.193 s (16:03 lap 7), and both sides of
#: every *driving* sample on the two drives read far above this (the slowest are the pit-lane rows).
STANDSTILL_KMH = 5.0

#: **The forward-gap rule (G7, 2026-11-30): a step forward is not a jump if the car's own speed
#: accounts for it.** A frame the recorder never saw leaves the clock and the distance whole — the
#: two samples either side of the hole are 45.19 m apart 0.956 s apart because the car was doing
#: 158-172 km/h there, which is 43.8 m of driving plus one lost sample. `speed_ratio` divides the
#: covered distance by what the reported speed says the car covered, so 1.0 is "nothing but a dropped
#: frame"; these two bounds are how far from 1.0 it may sit and still be the same thing.
#: Measured on the three native recordings (11:34 and 16:03 on 2026-11-29, Imola on 2026-11-30): 609
#: forward steps above `FRAME_MIN_M`, of which the 5th..95th percentile of the ratio is 0.889..1.062
#: and all 129 steps of 25 m or more sit in 0.889..1.104, so the car really does drive every big
#: step it reports. The two outside the band are 0.60 (7.69 m in 0.382 s while braking from 128 to
#: 114 km/h, Imola lap 6) and 28.8 (11.6 m in 0.033 s at 44 km/h at the start of Imola lap 7, where
#: the position channel settles) — neither is a place change, and neither is called one.
FRAME_RATIO_MIN = 0.5
FRAME_RATIO_MAX = 1.5
#: A forward step smaller than this is not a hole in the stream: at 200 km/h one sample covers 1.2 m,
#: so 5 m is several samples. Every hole the rig reports is bigger — 45.19 m and 10.34 m on Imola lap
#: 5, 71.1 m on 16:03 lap 1, 63.8 m on 16:03 lap 8.
FRAME_MIN_M = 5.0


def is_restart(back_m: float, speed_before: float | None, speed_after: float | None) -> bool:
    """Is a backwards step of `back_m` metres a change of place (True) or a re-report (False)?

    Three pieces of evidence, in the order that settles the case:

    * the **size** of the step: under `SLIP_M` it is the channel's own resolution, over `RESTART_M`
      it cannot be the same place at any speed;
    * the **car's state across it**: a car standing still cannot have moved to another place, so a
      step in between is the pit box re-reporting a distance while the car sat in it;
    * the **time across it**, which is what makes the state readable -- the pit-box steps sit across
      8.9 s, 5.2 s and 933.9 s of standing still, while a re-report at speed sits across one sample.

    Without a speed channel the size alone must decide, and below `RESTART_M` it does not: the step
    is then treated as a re-report, because dropping a prefix costs the lap while dropping one sample
    costs one sample.
    """
    if back_m < SLIP_M:
        return False
    if back_m >= RESTART_M:
        return True
    known = [value for value in (speed_before, speed_after) if value is not None]
    return bool(known) and min(known) <= STANDSTILL_KMH  # type: ignore[type-var]


# --------------------------------------------------------------------------------------------------
# The forward gap — the counterpart of `is_restart`: a step *forward* the car's speed accounts for
# --------------------------------------------------------------------------------------------------


@dataclass(slots=True)
class FrameGap:
    """One forward step in `lap_dist_m`, and what the car's own speed says about it.

    `kind` is `"frame"` when the step is what the car covers at the speed it reports on both sides
    (a dropped frame: the stream is continuous across it, nothing may be cut for it) and `"jump"`
    when it covers more than the car could have driven (the rows are not one continuous lap: the
    distance is a different part of the track).
    """

    at_m: float            #: `lap_dist_m` of the sample *before* the step
    covered_m: float
    elapsed_s: float
    speed_kmh: float       #: the mean of the two samples' `speed_kmh`
    ratio: float           #: `speed_ratio` — 1.0 is exactly a dropped frame
    kind: str              #: "frame" | "jump"


def speed_ratio(covered_m: float | None, elapsed_s: float | None,
                speed_before_kmh: float | None, speed_after_kmh: float | None) -> float | None:
    """Covered distance ÷ the distance the reported speed says was covered; `None` = cannot be asked.

    The one measurement the forward-gap rule is built on. `None` when there is nothing to divide
    (§13 D1, never a fraction of a missing value):

    * no clock, or a clock that did not advance;
    * no speed on either side of the gap;
    * a car that was **not driving**: with a mean reported speed at or below `STANDSTILL_KMH` it
      covers no distance whatever the gap, and a standing car's position channel being re-reported is
      `laps/`'s fault, not a dropped frame (the Imola SimHub lap 1 re-reports its pit-box distance
      across 28.1 m while it reads 0.0 km/h).

    The **mean** of the two speeds is used, not the slower one: across a hole the car is accelerating
    or braking for the whole of it, and the mean is what makes 158 → 172 km/h over 0.956 s read 1.03
    for the rig's 45.19 m — the slower end alone would read 1.07 and the faster one 0.99.
    """
    if covered_m is None or elapsed_s is None or elapsed_s <= 0.0:
        return None
    known = [float(value) for value in (speed_before_kmh, speed_after_kmh) if value is not None]
    if not known:
        return None
    speed_kmh = sum(known) / len(known)
    if speed_kmh <= STANDSTILL_KMH:
        return None
    expected = speed_kmh / 3.6 * elapsed_s
    if expected <= 0.0:
        return None
    return covered_m / expected


def is_dropped_frame(covered_m: float | None, elapsed_s: float | None,
                     speed_before_kmh: float | None, speed_after_kmh: float | None) -> bool:
    """G7: is a forward step of `covered_m` metres across `elapsed_s` a lost frame, not a jump?

    True when the car was driving and the distance across the hole is what it covers at the speed it
    reports on both sides (`FRAME_RATIO_MIN`..`FRAME_RATIO_MAX`). **Nothing may be cut for such a
    step and the time it spans is driving time**: the rows either side are one continuous lap with a
    hole in it, which is exactly what the recorder produces when a frame is lost.

    Measured: Imola native lap 5, 2026-11-30 — rows 3 383/3 384 read 1 909.9 -> 1 955.1 m across
    0.956 s at 158.4 -> 171.9 km/h; 165 km/h × 0.956 s = 43.8 m against the 45.19 m recorded, 1.03.
    The rig's page called the lap "the recording jumped … 1 070 rows dropped, probably a restart" and
    showed 140.622 s of a 154.018 s lap; neither the hole nor the standstill is a jump.
    """
    ratio = speed_ratio(covered_m, elapsed_s, speed_before_kmh, speed_after_kmh)
    return ratio is not None and FRAME_RATIO_MIN <= ratio <= FRAME_RATIO_MAX


def is_forward_jump(covered_m: float | None, elapsed_s: float | None,
                    speed_before_kmh: float | None, speed_after_kmh: float | None) -> bool:
    """G7: does a forward step cover **more** than the car could have driven? Then it changed place.

    A jump needs two pieces of evidence and both are required: the step is bigger than `RESTART_M`
    (a car does not move 25 m between two samples at 45 Hz), and it covers more than
    `FRAME_RATIO_MAX` times what the reported speed allows. Where the ratio is `None` — a standing
    car, or no speed channel — the step is *not* called a jump: the pit box re-reporting a distance
    while the car reads 0.0 km/h is a fault of the channel, and only a driving car can be proved to
    have arrived somewhere it could not have driven to.
    """
    if covered_m is None or elapsed_s is None or covered_m < max(RESTART_M, FRAME_MIN_M):
        return False
    ratio = speed_ratio(covered_m, elapsed_s, speed_before_kmh, speed_after_kmh)
    return ratio is not None and ratio > FRAME_RATIO_MAX


#: The columns a `LapTrace` reads, by name: the four bookkeeping channels plus the eleven it carries.
TRACE_ROW_COLUMNS = ("t_s", "lap_dist_m", "paused_frames", "game_state", "speed_kmh", "lap_valid") \
    + CHANNELS


class Numbers(list):
    """A column already on `_f`'s grid — python floats and `None`, never NaN (`laps.columns`)."""


def _cells_array(values: Sequence[Any]) -> "np.ndarray":
    """A column as a float array, NaN where the cell is empty — for finding the rows worth a look.

    LOCAL FIX L56 (rig 2026-12-10). The scans below (`place_change_cut`, `monotone_kept`,
    `forward_gaps_from_columns`, `pause_intervals_from_columns`) each walked every row of a lap to
    find the handful their rule is about. With this array one comparison names those rows, and the
    rule itself — unchanged — is then applied to them alone, in the same order. A row the comparison
    is not sure about (an empty cell, a number that is not a number) is always among them.

    Kept on a `Numbers` column, which is converted once when the store is read and never changed.
    """
    if isinstance(values, Numbers):
        kept = values.__dict__.get("_cells")
        if kept is not None and len(kept) == len(values):
            return kept
    made = np.array([np.nan if value is None else value for value in values], dtype=float)
    if isinstance(values, Numbers):
        values.__dict__["_cells"] = made
    return made


def _column_values(columns: Mapping[str, Sequence[Any]], name: str, row_count: int) -> list[Any]:
    """One column as `_f` gives it per row: the numbers, `None` where the file says nothing.

    A name this mapping does not carry — a lap file without that channel — is `None` for every row,
    which is what `row.get(name)` answered for it. A short column is padded, never wrapped: reading
    past its end is the recording missing the row, not the row repeating. A column that is already
    `Numbers` is returned as it is: it was converted once, when the store was read, and converting
    it again is a second pass over twenty thousand cells for no change.
    """
    values = columns.get(name) or ()
    if isinstance(values, Numbers) and len(values) == row_count:
        return values
    out = [_f(value) for value in values[:row_count]]
    if len(out) < row_count:
        out.extend([None] * (row_count - len(out)))
    return out


def forward_gaps_from_columns(columns: Mapping[str, Sequence[Any]], *, row_count: int,
                              min_m: float = FRAME_MIN_M) -> list[FrameGap]:
    """`forward_gaps` over columns: the same rule, read from one list per channel."""
    clocks = _column_values(columns, "t_s", row_count)
    distances = _column_values(columns, "lap_dist_m", row_count)
    speeds = _column_values(columns, "speed_kmh", row_count)
    out: list[FrameGap] = []
    # LOCAL FIX L56: only a step of `min_m` or more is looked at below, so those rows are found first
    # (a row with an empty distance is among them, and is passed over below exactly as before)
    worth: Any = range(1, row_count)
    if row_count > 1:
        cells = _cells_array(distances)
        with np.errstate(invalid="ignore"):          # an infinity minus an infinity: looked at below
            worth = (np.flatnonzero(~((cells[1:] - cells[:-1]) < min_m)) + 1).tolist()
    for index in worth:
        t0, t1 = clocks[index - 1], clocks[index]
        d0, d1 = distances[index - 1], distances[index]
        if t0 is None or t1 is None or d0 is None or d1 is None:
            continue
        covered = d1 - d0
        if covered < min_m:
            continue
        elapsed = t1 - t0
        v0, v1 = speeds[index - 1], speeds[index]
        ratio = speed_ratio(covered, elapsed, v0, v1)
        if ratio is None:
            continue
        # A step this module will not name is not returned at all: `is_dropped_frame` for a frame the
        # car drove, `is_forward_jump` for one it could not have (`RESTART_M` and a ratio above
        # `FRAME_RATIO_MAX`). Everything in between is a position channel that lags — SimHub's
        # `TrackPositionMeters` writes 5-13 m steps a few tens of milliseconds apart on the Imola
        # copy (2026-11-30) — which is not a jump and not a dropped frame either.
        kind = ("frame" if is_dropped_frame(covered, elapsed, v0, v1)
                else "jump" if is_forward_jump(covered, elapsed, v0, v1) else None)
        if kind is None:
            continue
        known = [value for value in (v0, v1) if value is not None]
        out.append(FrameGap(at_m=d0, covered_m=covered, elapsed_s=elapsed,
                            speed_kmh=sum(known) / len(known), ratio=ratio, kind=kind))
    return out


def forward_gaps(rows: Sequence[dict], *, min_m: float = FRAME_MIN_M) -> list[FrameGap]:
    """Every forward step of at least `min_m` in `rows`, classified by the car's own speed.

    Called on the rows **as recorded**: a hole in the stream is a property of the recording, not of
    what survives a filter. A step this module will not judge (a standing car, no speed channel, a
    lagging position channel) is not returned at all — silence about it is the honest answer.

    The rule is `forward_gaps_from_columns`, applied to the rows' own columns, so the trace built
    from a file's columns and the trace built from its rows cannot disagree about a lost frame.
    """
    columns = {name: [row.get(name) for row in rows]
               for name in ("t_s", "lap_dist_m", "speed_kmh")}
    return forward_gaps_from_columns(columns, row_count=len(rows), min_m=min_m)


def place_change_cut(distances: Sequence[float | None],
                     speeds: Sequence[float | None] | None = None) -> int:
    """How many leading rows the *cut* removes: the rows before the last time the car was elsewhere.

    This is the only cut this module makes. It is a **change of place** — a session restart, the
    pit box re-reporting a distance the car has left — and it is decided by `is_restart` on the
    evidence of the step's size and the car's state. Everything else that looks like a fault in
    `lap_dist_m` (a metre back at speed, a standstill whose position drifts by millimetres) removes
    samples from the distance axis, never rows from the recording: see `stale_samples`.
    """
    keep_from = 0
    # LOCAL FIX L56: only a step **back** is looked at below, so those rows are found first (a row
    # with an empty cell either side is among them, and is passed over below exactly as before)
    worth: Any = range(1, len(distances))
    if len(distances) > 1:
        cells = _cells_array(distances)
        if not np.isinf(cells).any():               # two infinities are "not back" here, not below
            worth = (np.flatnonzero(~(cells[1:] >= cells[:-1])) + 1).tolist()
    for index in worth:
        previous = distances[index - 1]
        current = distances[index]
        if previous is None or current is None:
            continue
        back = previous - current
        if back <= 0:
            continue                                   # forward, or the same place twice
        if is_restart(back, None if speeds is None else speeds[index - 1],
                      None if speeds is None else speeds[index]):
            keep_from = index
    return keep_from


def monotone_kept(distances: Sequence[float | None],
                  speeds: Sequence[float | None] | None = None) -> list[int]:
    """The indices `monotone_rows` keeps, from `lap_dist_m` and — where a step needs it — `speed_kmh`.

    Separated from the rows because it depends on nothing else, which is what lets `_scan_facts`
    measure a lap's span without parsing the other fifty-nine columns; `speeds` may be `None`
    (nothing to decide on the size alone) or a list with `None` wherever the speed is not known.
    """
    # Only a *real* jump moves the cut, so the prefix decision is unchanged by measurement noise
    # (the 1134 out-lap still starts in the pit box at 297.57 m) and a metre or two back at racing
    # speed no longer throws the lap away (G7: Imola lap 4, 4 777.9 -> 4 776.6 m at 70-114 km/h).
    keep_from = place_change_cut(distances, speeds)
    # A sub-`SLIP_M` step back inside the kept part is a **stale sample**, not a change of place: the
    # same place, reported a fraction low. It cannot advance `s`, so it is left out of the trace, and
    # `LapTrace.stale_rows` counts it apart from the cut — a lap whose samples are stale is not a lap
    # the recording jumped inside (G7: Imola native lap 5, 1 070 such samples while the car stood at
    # 1 753 m and its position drifted backwards by millimetres per row). E1: the best lap of the
    # 16:03 drive ends 0.209 m behind its previous sample; G7: the 1.3 m dip on Imola lap 4.
    kept: list[int] = []
    # LOCAL FIX L56: a row whose distance is ahead of the row before it is kept whenever that row
    # was — the rule below can only leave out a row that is **not** ahead. So the rows that are not
    # ahead of their neighbour (or have an empty cell either side) are found first, the rule is
    # applied to them and to every row after a left-out one, and each run of rows between them is
    # kept whole. The list is the one the row-by-row walk gives.
    count = len(distances)
    doubtful: list[int] = []
    if count > 1:
        cells = _cells_array(distances)
        doubtful = (np.flatnonzero(~(cells[1:] > cells[:-1])) + 1).tolist()
    at = 0                                           # the next entry of `doubtful` not yet passed
    index = keep_from
    while index < count:
        distance = distances[index]
        if distance is not None and kept:
            previous = distances[kept[-1]]
            if previous is not None and 0.0 <= previous - distance < SLIP_M:
                index += 1
                continue
        kept.append(index)
        while at < len(doubtful) and doubtful[at] <= index:
            at += 1
        clear_to = doubtful[at] if at < len(doubtful) else count
        if clear_to > index + 1:
            kept.extend(range(index + 1, clear_to))  # each is ahead of the kept row before it
            index = clear_to
        else:
            index += 1
    return kept


def monotone_rows(rows: Sequence[dict]) -> list[dict]:
    """The rows after the last change of place in `lap_dist_m`, without the stale samples.

    An out-lap's log can open with the distance jumping (measured on this recording: lap 1 sits at
    d = 871.9 m for 85 rows while the engine idles at 0 km/h, then the pit box reports d = 297.6 m,
    then the car drives off and the distance rises to 25 389.5 m). `t(s)` is only a function where s
    rises, so the rows before the last change of place are dropped rather than interpolated over:
    they are a different place on the lap, not a slow bit of this one. Dropping a prefix costs
    coverage, which `LapComparison.additivity` reports; interpolating over the step would invent
    574 m of driving.

    What makes a step back a change of place is `is_restart`/`place_change_cut`: 574 m at a
    standstill is a restart, 1.3 m at 100 km/h is the channel re-reporting a position the car
    already passed (G7, `stale_samples`). A step *forward*, however big, never removes a row: if the
    car's speed accounts for it, it is a lost frame (`is_dropped_frame`) and the stream is continuous
    across it.
    """
    return [rows[index] for index in
            monotone_kept([_f(row.get("lap_dist_m")) for row in rows],
                          [_f(row.get("speed_kmh")) for row in rows])]


@dataclass(slots=True)
class Pause:
    """A gap in `t_s` during which the car did not move (laps/split.py `paused_seconds`)."""

    row: int            # index of the *second* row of the gap, in the rows passed in
    seconds: float
    from_m: float
    to_m: float


def pause_intervals(rows: Sequence[dict], *, track_length_m: float = 0.0,
                    skipped: Sequence[int] | None = None) -> list[Pause]:
    """The pauses `paused_seconds` counts, but located.

    Same rule, same constants, same channel fallbacks as `laps.split.paused_seconds` — this function
    only keeps *where* each gap was, because 16.8 s of standing still has to be removed from the
    clock at the distance it happened. `test_pause_intervals_agree_with_split` pins the totals
    together, so the two cannot drift.

    `skipped[i]` is how many rows the caller left out **between** `rows[i - 1]` and `rows[i]` (a
    stale sample whose distance could not advance the car, `monotone_kept`), and it closes a hole a
    filter would otherwise open. A pause is the recording not seeing the car: if the recorder was
    still writing rows across the interval, the interval is not a pause whatever the distance channel
    did — and the *distance* channel is exactly what a stale sample corrupts. G7, Imola native lap 5:
    the car stood at 1 753 m for 13.4 s while its position drifted backwards a millimetre per row, so
    `monotone_kept` left those samples out, two pairs of kept rows ended up 8.39 s and 5.00 s apart
    with 0.004 m covered at 7.7 km/h — and the page cut 13.396 s off a 154.018 s lap for it. The
    recorder's own statement of a pause (`paused_frames`, `game_state`) still wins over `skipped`:
    that is the game saying it stood still, not a distance channel going quiet.
    """
    columns = {name: [row.get(name) for row in rows]
               for name in ("t_s", "lap_dist_m", "paused_frames", "game_state", "speed_kmh")}
    return pause_intervals_from_columns(columns, row_count=len(rows), track_length_m=track_length_m,
                                        skipped=skipped)


def pause_intervals_from_columns(columns: Mapping[str, Sequence[Any]], *, row_count: int,
                                 kept: Sequence[int] | None = None,
                                 track_length_m: float = 0.0,
                                 skipped: Sequence[int] | None = None) -> list[Pause]:
    """`pause_intervals` over columns, with the rendered rows named by `kept`.

    `kept[i]` is the source row the i-th rendered row is (`LapTrace.from_columns`' own list); `None`
    means the columns are already the rendered rows. `Pause.row` is the position **in the rendered
    rows**, so every caller reads the same number it read before.
    """
    clocks = _column_values(columns, "t_s", row_count)
    distances = _column_values(columns, "lap_dist_m", row_count)
    speeds = _column_values(columns, "speed_kmh", row_count)
    paused = _column_values(columns, "paused_frames", row_count)
    states = (columns.get("game_state") or ())
    order = list(kept) if kept is not None else list(range(row_count))
    out: list[Pause] = []
    # LOCAL FIX L56: only a gap of `PAUSE_MIN_GAP_S` or more is looked at below, so those rows are
    # found first (a row with an empty clock is among them, and is passed over below as before)
    worth: Any = range(1, len(order))
    if len(order) > 1 and len(clocks) == row_count:
        cells = _cells_array(clocks)
        if kept is not None:
            cells = cells[np.asarray(order, dtype=np.intp)]
        with np.errstate(invalid="ignore"):
            worth = (np.flatnonzero(~((cells[1:] - cells[:-1]) < PAUSE_MIN_GAP_S)) + 1).tolist()
    for index in worth:
        here, before = order[index], order[index - 1]
        t0, t1 = clocks[before], clocks[here]
        if t0 is None or t1 is None:
            continue
        elapsed = t1 - t0
        if elapsed < PAUSE_MIN_GAP_S:
            continue
        d0, d1 = distances[before], distances[here]
        paused_frames = paused[here]
        if paused_frames is not None and paused_frames > 0:
            out.append(Pause(index, elapsed, d0 if d0 is not None else 0.0,
                             d1 if d1 is not None else 0.0))
            continue
        state = states[here] if here < len(states) else None
        if str(state or "") == "3":
            out.append(Pause(index, elapsed, d0 if d0 is not None else 0.0,
                             d1 if d1 is not None else 0.0))
            continue
        if skipped is not None and skipped[index] > 0:
            continue                    # the recorder kept writing across this interval (§ above)
        v0, v1 = speeds[before], speeds[here]
        if d0 is None or d1 is None or v0 is None or v1 is None:
            continue
        covered = d1 - d0
        if covered < 0.0:
            if track_length_m > 0 and covered + track_length_m > 0:
                covered += track_length_m
            else:
                continue
        speed = min(v0, v1) / 3.6
        if speed <= 1.0:
            continue
        if covered / elapsed < PAUSE_SPEED_RATIO * speed:
            out.append(Pause(index, elapsed, d0, d1))
    return out


#: The lap-file columns a `LapTrace` reads. `from_rows` builds `t`, `s` and `CHANNELS` from these,
#: and `pause_intervals` also reads `paused_frames` and `game_state`. A lap file carries ~60 columns
#: (§2 Appendix A) and a 25 km lap is a 12 MB file, so parsing the other forty-five was most of the
#: time the page spent opening Graphs (rig G5c: 5.9 s to draw two laps). `read_trace_csv` reads these
#: and nothing else; a test pins it against a full read of the same file.
TRACE_COLUMNS = ("t_s", "lap_dist_m", "paused_frames", "game_state") + CHANNELS


def read_trace_csv(path: str | Path) -> tuple[list[str], list[dict]]:
    """`(columns, rows)` for one lap file, with only `TRACE_COLUMNS` parsed.

    Same rules as `core.csvio.read_csv`, which it replaces for lap files only: an empty cell is
    `None`, the header may carry a BOM, and a column this source does not write is simply absent from
    the row (so `row.get` answers `None`, never 0 — §13 D1).

    A lap file is read from its binary column store (`laps.columns`, design 2026-12-03 §3 A): one
    Nordschleife lap is 20 545 rows × 75 columns of text and 84 ms of parsing on this machine, and
    the sixteen columns this reader wants come out of the store in 3 ms. The store holds exactly what
    the text below holds, so the answer is the same and only the wait changes; a store that cannot be
    read falls through to the text.
    """
    path = Path(path)
    from laps import columns as lap_columns
    if lap_columns.is_lap_file(path):
        try:
            store = lap_columns.load(path, TRACE_COLUMNS)
        except (lap_columns.StoreError, OSError, EOFError):
            store = None
        if store is not None:
            wanted = [name for name in TRACE_COLUMNS if store.has(name)]
            return store.column_list(), store.dict_rows(wanted)
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        try:
            columns = next(reader)
        except StopIteration:
            return [], []
        wanted = [(name, columns.index(name)) for name in TRACE_COLUMNS if name in columns]
        rows: list[dict] = []
        for record in reader:
            if not record:
                continue
            width = len(record)
            rows.append({name: parse_value(name, record[index]) if index < width else None
                         for name, index in wanted})
    return columns, rows


def columns_of_lap(path: str | Path, names: Sequence[str] = TRACE_COLUMNS
                   ) -> tuple[dict[str, "Numbers"], int] | None:
    """One lap's columns **from its store**, `None` when there is no readable store.

    `read_trace_csv` hands a caller 20 545 dicts and `LapTrace.from_rows` turns them back into
    columns, re-parsing every cell on the way: `_f` was called **26.9 million times** for the 65 laps
    of one cold Report on a 16-drive Nordschleife family (2026-12-08, cProfile), 1.9 s of a
    12.5 s page — and `row.get` another 26.7 million times, 1.9 s more. The store already holds
    exactly those cells as python floats (`laps.columns.Store.values`), so a reader that wants
    columns asks for columns: one `laps.columns.load`, one list per channel, no dict and no cell
    parse. The numbers are the same ones, from the same file, in the same order, which is why
    `Numbers` is allowed through `_column_values` untouched.

    Only the columns the **file** states are asked for. Asking `laps.columns.load` for a channel a
    lap recorded before that channel existed made it treat the store as stale and rebuild it from the
    text — re-parsing and re-encoding 12 MB — on **every** read of that lap, for ever (measured:
    0.30 s a lap a request on the `j4/rigpool` copies). A name the file does not carry comes back as
    an empty `Numbers`, which `_column_values` pads with `None`: exactly what `row.get` answered.

    A flag column's cells are ints in the store and were floats after `_f` in the row path, so this
    converts them: a stored answer must not change type because the reader got faster.
    """
    from laps import columns as lap_columns

    path = Path(path)
    if not lap_columns.is_lap_file(path):
        return None
    try:
        if lap_columns.is_record(lap_columns.lap_file_of(path)):
            #: a record taken by the recorder states every column it carried, so this is the same
            #: one read it has always been
            store = lap_columns.load(path, names)
        else:
            probe = lap_columns.load(path, ())
            wanted = tuple(name for name in names if probe.has(name))
            store = probe if not wanted else lap_columns.load(path, wanted)
    except (lap_columns.StoreError, OSError, EOFError):
        return None
    if store is None or not store.has("lap_dist_m"):
        return None
    row_count = int(store.rows)
    out: dict[str, Numbers] = {}
    for name in names:
        if not store.has(name):
            out[name] = Numbers()
            continue
        values = store.values(name)
        if values and isinstance(values[0], int):      # a flag/int column: `_f` made it a float
            values = [None if value is None else float(value) for value in values]
        out[name] = Numbers(values)
    return out, row_count


@dataclass(slots=True)
class LapTrace:
    """One lap as `t(s)` plus the channels sampled at the same distances.

    `s`, `t` and every channel are lists of the same length, strictly increasing `s`, and `t` is the
    *driven* clock: `t_s` with the measured pauses subtracted. `None` means the source did not
    provide that cell; it is never turned into a zero (§13 D1).
    """

    number: int
    path: str
    s: list[float]
    t: list[float]
    t_recorded: list[float]
    channels: dict[str, list[float | None]]
    recorded_s: float
    pause_s: float
    lap_type: str = ""
    valid: bool = True
    track_length_m: float = 0.0
    rows: int = 0
    #: Rows the trace does not use **at all**: the cut (a change of place, `cut_rows`) plus the stale
    #: samples that could not advance `s` (`stale_rows`). Kept whole so nothing that reads it changes.
    dropped_rows: int = 0
    #: G7: of `dropped_rows`, the rows removed because the car was **somewhere else** — the only rows
    #: a recording can be said to have "jumped" over (`place_change_cut`).
    cut_rows: int = 0
    #: G7: forward steps the car's own speed accounts for — frames the recorder lost while the car was
    #: driving (`is_dropped_frame`). Nothing was cut for them and nothing may be: they are listed so a
    #: reader can see the stream is continuous across them.
    frames_lost: int = 0
    #: G7: *of* `dropped_rows`, the rows the trace did not use for a reason the **car** cannot explain:
    #: the cut (`cut_rows`) plus the stale samples taken while it was driving. A sample left out while
    #: the car stood still is the car standing still, not a fault of the recording, and never evidence
    #: that the recording jumped (`report._not_lap_reason`).
    moved_rows: int = 0
    #: G7: the largest forward step the car's speed does **not** account for (`is_forward_jump`), or
    #: `None` — the only forward evidence that the rows are not one continuous lap.
    jump_forward: FrameGap | None = None
    #: `session.json`'s recorded time for this lap, when the folder has one (`with_summary`)
    game_time_s: float | None = None
    #: LOCAL FIX L53 (rig 2026-12-10): array copies of `s` and of channels, made on first use by
    #: `at_many`. Never an argument, never copied to another trace, never part of a comparison.
    _arrays: dict = field(default_factory=dict, init=False, repr=False, compare=False)

    @property
    def stale_rows(self) -> int:
        """Samples whose `lap_dist_m` was a re-report or a drift: left out of `s`, never a jump (G7)."""
        return self.dropped_rows - self.cut_rows

    # -- construction -------------------------------------------------------------------------
    @classmethod
    def from_rows(cls, rows: Sequence[dict], *, number: int = 0, path: str = "",
                  track_length_m: float = 0.0, lap_type: str = "", valid: bool = True) -> "LapTrace":
        """One lap from per-row dicts — `from_columns` with the dicts turned into columns, once.

        A dict per row is the shape `core.csvio.read_csv` hands a caller, and the shape this class
        used to *read*: `row.get(name)` inside the loops below, four hundred thousand times for one
        Nordschleife lap. The rules did not change, only when the row is unpacked — the whole lap is
        turned into one list per column first, and every rule below reads the columns. A reader that
        already holds the columns (`from_store`, `from_columns`) never builds a dict at all, which is
        what the rig measured: the binary store was read into 20 545 dicts before the trace was
        built, and most of the gain of the store was spent again on the way back.
        """
        columns = {name: [row.get(name) for row in rows] for name in TRACE_ROW_COLUMNS}
        return cls.from_columns(columns, row_count=len(rows), number=number, path=path,
                                track_length_m=track_length_m, lap_type=lap_type, valid=valid)

    @classmethod
    def from_columns(cls, columns: Mapping[str, Sequence[Any]], *, row_count: int | None = None,
                     number: int = 0, path: str = "", track_length_m: float = 0.0,
                     lap_type: str = "", valid: bool = True) -> "LapTrace":
        """One lap from its **columns**, one sequence per channel — no dict per row anywhere.

        This is the body of `from_rows`, unchanged in every rule, reading `column[i]` instead of
        `rows[i].get(name)`. A column the file does not carry (or a name this dict omits) is `None`
        for every row, which is what `row.get` answered for it (§13 D1: absent is empty, never 0).
        """
        if row_count is None:
            row_count = len(columns.get("lap_dist_m") or ())
        original = row_count
        # G7: the two kinds of fault are told apart. A **change of place** removes rows from the
        # recording; a **stale sample** only leaves the distance axis, so the clock across it stays a
        # clock — and a pause may not be measured across an interval a filter emptied (`skipped`).
        distances = _column_values(columns, "lap_dist_m", original)
        speeds = _column_values(columns, "speed_kmh", original)
        cut = place_change_cut(distances, speeds)
        kept = monotone_kept(distances, speeds)
        skipped: list[int] = []
        previous_index: int | None = None
        for index in kept:
            skipped.append(0 if previous_index is None else index - previous_index - 1)
            previous_index = index
        # the frames the recorder lost while the car was driving, and the one jump it cannot explain
        gaps = forward_gaps_from_columns(columns, row_count=original)
        frames_lost = sum(1 for gap in gaps if gap.kind == "frame")
        jumps = [gap for gap in gaps if gap.kind == "jump"]
        jump_forward = max(jumps, key=lambda gap: gap.covered_m) if jumps else None
        # G7: which of the rows the filter left out are the recording's fault. A stale sample taken
        # while the car was standing still (the rig's Imola lap 5: 1 070 of them at 1 753 m over 13 s,
        # speeds 0.0-9.5 km/h) is the car's own doing; one taken at speed is the position channel
        # re-reporting a place the car has left (Imola lap 4's 1.3 m dip at 100 km/h).
        kept_set = set(kept)
        stale_driving = 0
        for index in range(cut, original):
            if index in kept_set:
                continue
            known = [value for value in (speeds[index - 1] if index else None, speeds[index])
                     if value is not None]
            if not known or min(known) > STANDSTILL_KMH:   # no speed channel: unexplained, §13 D1
                stale_driving += 1

        kept_rows = len(kept)
        if kept_rows < 3:
            raise EmptyLap(f"{path or 'rows'}: fewer than 3 usable rows after the monotone cut")
        pauses = pause_intervals_from_columns(columns, row_count=original, kept=kept,
                                              track_length_m=track_length_m, skipped=skipped)
        by_row = {pause.row: pause.seconds for pause in pauses}
        running = 0.0
        paused_before = [0.0] * (kept_rows + 1)
        for index in range(kept_rows):
            # a pause names the row after it, and that row's clock holds the pause already
            running += by_row.get(index, 0.0)
            paused_before[index] = running
        paused_before[kept_rows] = running

        distance_at = distances                       # already `lap_dist_m`, converted once
        clock_at = _column_values(columns, "t_s", original)
        channel_at = {name: _column_values(columns, name, original) for name in CHANNELS}
        s: list[float] = []
        t: list[float] = []
        t_recorded: list[float] = []
        # LOCAL FIX L49 (rig 2026-12-10): the rows that pass are noted first, and each channel is
        # then taken at those rows in one pass. It was one `append` per channel per row (100 million
        # of them in a 40-drive rebuild); the lists that come out are the same, cell for cell.
        picked: list[int] = []
        for index, row in enumerate(kept):
            distance = distance_at[row]
            clock = clock_at[row]
            if distance is None or clock is None:
                continue
            if s and distance <= s[-1] + TIE_EPS_M:
                # a repeated distance: the car did not move between the two rows, and the earlier
                # clock is the honest one — the later row adds nothing to a function of distance
                continue
            s.append(distance)
            t.append(clock - paused_before[index])
            t_recorded.append(clock)
            picked.append(row)
        # LOCAL FIX L55 (rig 2026-12-10): where every row passed, a channel is the column itself
        # (copied); otherwise the picked rows are taken by one `itemgetter`. The lists are the same,
        # cell for cell, as `[values[row] for row in picked]` — which was 3.5 s of a 40-drive rebuild.
        if len(picked) >= 2:
            take = operator.itemgetter(*picked)
            channels: dict[str, list[float | None]] = {
                name: (list(values) if len(values) == len(picked) else list(take(values)))
                for name, values in ((name, channel_at[name]) for name in CHANNELS)}
        else:
            channels = {name: [values[row] for row in picked]
                        for name, values in ((name, channel_at[name]) for name in CHANNELS)}
        if len(s) < 3:
            raise EmptyLap(f"{path or 'rows'}: fewer than 3 rows with both distance and time")
        # F4: the lap's first row is the start/finish crossing row and still carries the
        # previous lap's verdict; a lap the game validated at the line must still be eligible
        # to be the reference, so the rule lives in one place (`classify.lap_validity`)
        valids = _column_values(columns, "lap_valid", original)
        valid = valid and lap_validity([valids[row] for row in kept]).valid is not False
        return cls(
            number=number,
            path=path,
            s=s,
            t=t,
            t_recorded=t_recorded,
            channels=channels,
            recorded_s=t_recorded[-1] - t_recorded[0],
            pause_s=sum(pause.seconds for pause in pauses),
            lap_type=lap_type,
            valid=valid,
            track_length_m=track_length_m,
            rows=kept_rows,
            dropped_rows=original - kept_rows,
            cut_rows=cut,
            frames_lost=frames_lost,
            moved_rows=cut + stale_driving,
            jump_forward=jump_forward,
        )

    @classmethod
    def from_store(cls, path: str | Path, *, number: int = 0,
                   track_length_m: float = 0.0) -> "LapTrace | None":
        """One lap from its binary column store, or `None` when there is no readable store.

        The columns come out of `laps.columns.Store.values`, which is what `read_trace_csv`'s row
        dicts carried — the same numbers, one list per column instead of 20 545 dicts. `None` (never
        an exception) is the caller's cue to read the text, so a store that cannot be read costs a
        fallback and never a page. `columns_of_lap` is the one place that read is written down, so a
        caller that also wants the columns themselves (`laps.facts.measure`, which needs the
        drivable channels too) pays for one read and not two.
        """
        stored = columns_of_lap(path, TRACE_COLUMNS)
        if stored is None:
            return None
        columns, row_count = stored
        return cls.from_columns(columns, row_count=row_count, number=number, path=str(path),
                                track_length_m=track_length_m)

    @classmethod
    def from_csv(cls, path: str | Path, *, number: int = 0, track_length_m: float = 0.0) -> "LapTrace":
        """One lap from its file: the column store when there is one, the text when there is not."""
        path = Path(path)
        from_store = cls.from_store(path, number=number, track_length_m=track_length_m)
        if from_store is not None:
            return from_store
        columns, rows = read_trace_csv(path)
        if not columns:
            raise EmptyLap(f"{path}: empty file")
        return cls.from_rows(rows, number=number, path=str(path), track_length_m=track_length_m)

    def with_summary(self, summary: dict) -> "LapTrace":
        """Fold in `session.json`'s lap entry (type, validity, the game's own time) when there is one."""
        if summary:
            self.lap_type = str(summary.get("type", self.lap_type) or self.lap_type)
            if "valid" in summary:
                self.valid = bool(summary["valid"]) and self.valid
            game_time = summary.get("time_s")
            if isinstance(game_time, (int, float)):
                self.game_time_s = float(game_time)
        return self

    # -- reading ------------------------------------------------------------------------------
    @property
    def s0(self) -> float:
        return self.s[0]

    @property
    def s1(self) -> float:
        return self.s[-1]

    @property
    def driven_s(self) -> float:
        return self.t[-1] - self.t[0]

    @property
    def lap_time_s(self) -> float:
        """The recorded lap time (G7): `session.json`'s `time_s` when the folder has one, else the
        clock the rows span.

        A lap whose rows are only a fragment of it — a cut at a restart, a recording stopped mid-lap
        — must still be shown with the time the lap was recorded at, never with the time of the rows
        that survived. `recorded_s` stays what the rows themselves span; `driven_s` stays the pace
        (pauses removed).
        """
        return self.game_time_s if self.game_time_s is not None else self.recorded_s

    @property
    def coverage(self) -> float | None:
        """How much of the lap the kept rows cover, `span_m / track_length_m`; `None` when the folder
        does not carry a length — an unknown length is not a coverage of 0 (§13 D1)."""
        if not self.track_length_m or self.track_length_m <= 0:
            return None
        return max(0.0, min(1.0, self.span_m / self.track_length_m))

    @property
    def span_m(self) -> float:
        """How much of the lap this file actually covers. A recording that opened in the pit box or
        was stopped before the line covers less than a lap, and neither is a lap time."""
        return self.s[-1] - self.s[0]

    def has(self, channel: str) -> bool:
        values = self.channels.get(channel)
        return bool(values) and any(value is not None for value in values)

    def at(self, channel: str, distance: float) -> float | None:
        """Linear interpolation of a channel at `distance`; `None` outside the lap or when either
        bracketing cell is empty (a gap is not bridged over more than one sample, §13 D1)."""
        values = self.channels.get(channel)
        if not values:
            return None
        return _interp(distance, self.s, values)

    def time_at(self, distance: float) -> float:
        return _interp(distance, self.s, self.t)  # type: ignore[return-value]

    def _array_of(self, name: str, values: Sequence[Any]):
        """`values` as a float array with NaN for an empty cell; kept while the list is the same one."""
        kept = self._arrays.get(name)
        if kept is not None and kept[0] is values and kept[1] == len(values):
            return kept[2]
        made = np.array([np.nan if value is None else value for value in values], dtype=float)
        self._arrays[name] = (values, len(values), made)
        return made

    def plain(self, channel: str) -> bool:
        """Is every cell of `channel` a number or empty — no NaN stored as a number?

        LOCAL FIX L57. `at_many` answers NaN for an empty cell; a caller that treats NaN as "no
        position" may only do so for a channel where NaN cannot also be a stored value.
        """
        values = self.channels.get(channel)
        if not values:
            return True
        kept = self._arrays.get("\0plain:" + channel)
        if kept is not None and kept[0] is values and kept[1] == len(values):
            return kept[2]
        cells = self._array_of(channel, values)
        answer = int(np.isnan(cells).sum()) == values.count(None)
        self._arrays["\0plain:" + channel] = (values, len(values), answer)
        return answer

    def bracket_many(self, distances: "np.ndarray"):
        """Where each of `distances` falls between this lap's samples — worked out once per question.

        LOCAL FIX L53. The part of `_interp` that does not depend on the channel, for `at_many`: the
        sample at or before each distance, how far past it the distance is, how far apart the two
        samples are, and which distances are off either end of the lap. `None` for an empty lap.
        """
        xs = self._array_of("\0s", self.s)
        count = len(xs)
        if not count:
            return None
        wanted = np.asarray(distances, dtype=float)
        if count == 1:
            return (None, wanted, None, None, None, None)
        strict = self._arrays.get("\0strict")
        if strict is None or strict[0] is not self.s or strict[1] != count:
            strict = (self.s, count, bool(np.all(xs[1:] > xs[:-1])))
            self._arrays["\0strict"] = strict
        index = np.searchsorted(xs, wanted, side="right")
        index -= 1
        low = high = None
        if not (wanted.size and wanted.min() > xs[0] and wanted.max() < xs[-1]):
            low = wanted <= xs[0]
            high = wanted >= xs[-1]
            index = np.clip(index, 0, count - 2)
        x0 = xs[index]
        span = xs[index + 1] - x0
        flat = None if strict[2] else (span <= 0.0)
        return (index, wanted, wanted - x0, span, (low, high), flat)

    def at_many(self, channel: str, distances: "np.ndarray", bracket: Any = None):
        """`at` for many distances at once: an array, NaN where `at` answers `None`.

        LOCAL FIX L53. The same rule as `_interp`, cell for cell: the first value at or before the
        lap's first distance, the last at or after its last, otherwise the straight line between the
        two samples either side — and nothing where either of them is empty. `None` when the lap
        does not carry the channel at all. The search for the place nearest a point asks `at` 482
        times per question (`core.ideal_joins.nearest_distance`); this answers them in one pass.
        `bracket` is `bracket_many(distances)` when the caller asks for several channels.
        """
        values = self.channels.get(channel)
        if not values:
            return None
        ys = self._array_of(channel, values)
        if bracket is None:
            bracket = self.bracket_many(distances)
        if bracket is None or len(ys) != len(self.s):
            return None
        index, wanted, lead, span, ends, flat = bracket
        if index is None:                              # a lap of one sample answers with that sample
            return np.full(wanted.shape, ys[0])
        y0 = ys[index]
        y1 = ys[index + 1]
        if flat is None:
            out = y0 + (y1 - y0) * lead / span          # an empty cell (NaN) on either side stays NaN
        else:
            with np.errstate(invalid="ignore", divide="ignore"):
                out = y0 + (y1 - y0) * lead / span
            out = np.where(flat, y0, out)
            out = np.where(np.isnan(y0) | np.isnan(y1), np.nan, out)
        low, high = ends
        if high is not None:
            out = np.where(high, ys[-1], out)
            out = np.where(low, ys[0], out)
        return out

    def value_range(self, channel: str, start_m: float, end_m: float) -> tuple[float | None, float | None]:
        """(minimum, distance of that minimum) of a channel inside a distance interval, from the
        recorded samples: the apex of a 25 m corner does not have to sit on a 2 m grid point."""
        values = self.channels.get(channel)
        if not values:
            return None, None
        lo = bisect.bisect_left(self.s, start_m)
        hi = bisect.bisect_right(self.s, end_m)
        best: float | None = None
        best_at: float | None = None
        for index in range(lo, hi):
            value = values[index]
            if value is None:
                continue
            if best is None or value < best:
                best, best_at = value, self.s[index]
        return best, best_at

    def value_max(self, channel: str, start_m: float, end_m: float) -> float | None:
        values = self.channels.get(channel)
        if not values:
            return None
        lo = bisect.bisect_left(self.s, start_m)
        hi = bisect.bisect_right(self.s, end_m)
        best: float | None = None
        for index in range(lo, hi):
            value = values[index]
            if value is None:
                continue
            if best is None or value > best:
                best = value
        return best

    def missing(self) -> list[str]:
        return [name for name in CHANNELS if not self.has(name)]


def _interp(x: float, xs: Sequence[float], ys: Sequence[float | None]) -> float | None:
    if not xs:
        return None
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    index = bisect.bisect_right(xs, x) - 1
    x0, x1 = xs[index], xs[index + 1]
    y0, y1 = ys[index], ys[index + 1]
    if y0 is None or y1 is None:
        return None
    if x1 <= x0:
        return y0
    return y0 + (y1 - y0) * (x - x0) / (x1 - x0)


def _nearest_index(xs: Sequence[float], x: float) -> int:
    index = bisect.bisect_left(xs, x)
    if index <= 0:
        return 0
    if index >= len(xs):
        return len(xs) - 1
    return index if xs[index] - x < x - xs[index - 1] else index - 1


# --------------------------------------------------------------------------------------------------
# The grid and the delta curve
# --------------------------------------------------------------------------------------------------


def make_grid(start_m: float, end_m: float, step_m: float = GRID_M) -> list[float]:
    """A uniform grid that *ends exactly on `end_m`*, so the last interval is a real interval and the
    telescoping sum closes on the lap's own endpoints rather than on the nearest multiple of 2 m."""
    if not end_m > start_m:
        raise ValueError(f"empty domain: {start_m}..{end_m}")
    count = int(math.floor((end_m - start_m) / step_m))
    grid = [start_m + index * step_m for index in range(count + 1)]
    if end_m - grid[-1] > TIE_EPS_M:
        grid.append(end_m)
    return grid


@dataclass(slots=True)
class DeltaCurveData:
    """`delta(s) = t_lap(s) - t_ref(s)` on a uniform grid, with the inputs both directions need."""

    distance_m: list[float]
    delta_s: list[float]
    lap_time_s: list[float]
    ref_time_s: list[float]
    line_offset_m: list[float]
    speed_ref_kmh: list[float | None]
    speed_lap_kmh: list[float | None]
    step_m: float = GRID_M

    def at(self, distance: float) -> float:
        value = _interp(distance, self.distance_m, self.delta_s)
        return 0.0 if value is None else value

    @property
    def total_s(self) -> float:
        return self.delta_s[-1] - self.delta_s[0]

    def to_contract(self) -> DeltaCurve:
        return DeltaCurve(distance_m=list(self.distance_m), delta_s=list(self.delta_s),
                          line_offset_m=list(self.line_offset_m))


def delta_curve(reference: LapTrace, other: LapTrace, *, step_m: float = GRID_M,
                start_m: float | None = None, end_m: float | None = None) -> DeltaCurveData:
    """Align two laps by distance and subtract the clocks.

    The domain defaults to the overlap of the two laps' recorded distance, because outside it one of
    them has no data and interpolating there would be invention. `start_m`/`end_m` narrow it further
    (an out-lap's pit lane is not driving — see `compare_session`).
    """
    start = max(reference.s0, other.s0) if start_m is None else start_m
    end = min(reference.s1, other.s1) if end_m is None else end_m
    start = max(start, reference.s0, other.s0)
    end = min(end, reference.s1, other.s1)
    if end - start < 2 * step_m:
        raise EmptyLap(f"laps overlap for only {end - start:.1f} m: no curve")
    grid = make_grid(start, end, step_m)
    ref_t = [_interp(x, reference.s, reference.t) for x in grid]
    lap_t = [_interp(x, other.s, other.t) for x in grid]
    if any(value is None for value in ref_t) or any(value is None for value in lap_t):
        raise EmptyLap("a lap clock has a hole inside the comparison domain")
    delta = [lap - ref for lap, ref in zip(lap_t, ref_t)]  # type: ignore[operator]
    return DeltaCurveData(
        distance_m=grid,
        delta_s=delta,
        lap_time_s=[value for value in lap_t if value is not None],
        ref_time_s=[value for value in ref_t if value is not None],
        line_offset_m=_line_offset(reference, other, grid),
        speed_ref_kmh=[reference.at("speed_kmh", x) for x in grid],
        speed_lap_kmh=[other.at("speed_kmh", x) for x in grid],
        step_m=step_m,
    )


def _line_offset(reference: LapTrace, other: LapTrace, grid: Sequence[float]) -> list[float]:
    """Lateral distance between the two lines at the same `lap_dist_m`, positive to the reference's
    left. Same-distance comparison, not nearest point: both laps are parameterised by the same
    distance channel, so this is the offset a driver would call "line", and it degrades to `[]` (not
    zeros) when the recording has no `x_m`/`z_m` — §13 D1."""
    for name in ("x_m", "z_m"):
        if not reference.has(name) or not other.has(name):
            return []
    out: list[float] = []
    for distance in grid:
        x0 = reference.at("x_m", distance)
        z0 = reference.at("z_m", distance)
        x1 = other.at("x_m", distance)
        z1 = other.at("z_m", distance)
        xa = reference.at("x_m", distance - GRID_M)
        za = reference.at("z_m", distance - GRID_M)
        xb = reference.at("x_m", distance + GRID_M)
        zb = reference.at("z_m", distance + GRID_M)
        if None in (x0, z0, x1, z1, xa, za, xb, zb):
            out.append(0.0)
            continue
        hx, hz = xb - xa, zb - za  # type: ignore[operator]
        norm = math.hypot(hx, hz)
        if norm <= 0:
            out.append(0.0)
            continue
        hx, hz = hx / norm, hz / norm
        dx, dz = x1 - x0, z1 - z0  # type: ignore[operator]
        out.append(hx * dz - hz * dx)  # left of the heading is +, with z as the second axis
    return out


# --------------------------------------------------------------------------------------------------
# Corners and zones, from measured events on the reference lap
# --------------------------------------------------------------------------------------------------


@dataclass(slots=True)
class CornerWindow:
    """A corner as a distance interval with a measured zone split.

    Shapes match `core.contract.Corner` (`number`, `start_m`, `apex_m`, `end_m`, `zones`) so a detected
    corner table slots in without conversion; the extra fields are the evidence for the split.
    """

    number: int
    start_m: float
    apex_m: float
    end_m: float
    zones: dict[str, tuple[float, float]]
    prominence_kmh: float = 0.0
    direction: str = "unknown"
    brake_point_m: float | None = None
    throttle_pickup_m: float | None = None
    apex_zone_note: str = "pickup"
    corner_id: str = ""
    source: str = "auto"

    @property
    def length_m(self) -> float:
        return self.end_m - self.start_m


def _smooth(values: Sequence[float | None], half: int) -> list[float | None]:
    out: list[float | None] = []
    count = len(values)
    for index in range(count):
        lo = max(0, index - half)
        hi = min(count, index + half + 1)
        window = [value for value in values[lo:hi] if value is not None]
        out.append(sum(window) / len(window) if window else None)
    return out


def _brake_runs(brake: Sequence[float | None]) -> list[tuple[int, int]]:
    """(start, end) index pairs of brake applications on the grid."""
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for index, value in enumerate(brake):
        on = value is not None and value >= BRK_ON
        if on and start is None:
            start = index
        elif not on and start is not None:
            runs.append((start, index - 1))
            start = None
    if start is not None:
        runs.append((start, len(brake) - 1))
    return runs


def find_corners(trace: LapTrace, *, step_m: float = GRID_M, prom_min_kmh: float = PROM_MIN_KMH,
                 smooth_m: float = SMOOTH_M, apex_sep_m: float = APEX_SEP_M,
                 prom_window_m: float = PROM_WINDOW_M, exit_fraction: float = EXIT_FRACTION,
                 start_m: float | None = None, end_m: float | None = None) -> list[CornerWindow]:
    """Corners of one lap from its own measured speed, brake and throttle.

    A corner is a local minimum of the smoothed speed whose *prominence* — how far it sits below the
    higher of its two 200 m surroundings — is at least `prom_min_kmh`. That test is what makes a
    flat-out kink not a corner: at constant speed there is no minimum to find. Nothing here knows a
    track, a length, a corner count or a car; the two knobs are in km/h and metres.

    entry  = the earliest brake application in the 350 m before the apex (else the lift point: the
             furthest back the speed was still climbing on the way into the corner)
    apex   = the speed minimum
    pickup = the first sustained full throttle after the apex
    end    = where 75 % of the speed deficit has been recovered, at most 400 m after the apex
    """
    start = trace.s0 if start_m is None else start_m
    end = trace.s1 if end_m is None else end_m
    grid = make_grid(start, end, step_m)
    speed = _smooth([_interp(x, trace.s, trace.channels.get("speed_kmh", [])) for x in grid],
                    max(1, int(round(smooth_m / 2 / step_m))))
    brake = [_interp(x, trace.s, trace.channels.get("brake", [])) for x in grid]
    throttle = [_interp(x, trace.s, trace.channels.get("throttle", [])) for x in grid]
    steer = [_interp(x, trace.s, trace.channels.get("steering", [])) for x in grid]
    count = len(grid)
    window = max(1, int(round(prom_window_m / step_m)))

    candidates: list[tuple[float, int, float]] = []
    for index in range(1, count - 1):
        here = speed[index]
        if here is None:
            continue
        before, after = speed[index - 1], speed[index + 1]
        if before is None or after is None:
            continue
        if not (here <= before and here <= after):
            continue
        left = [value for value in speed[max(0, index - window):index + 1] if value is not None]
        right = [value for value in speed[index:min(count, index + window + 1)] if value is not None]
        if not left or not right:
            continue
        prominence = min(max(left), max(right)) - here
        if prominence >= prom_min_kmh:
            candidates.append((grid[index], index, prominence))

    # one corner per cluster: keep the deepest minimum of minima that sit within apex_sep_m
    candidates.sort()
    merged: list[tuple[float, int, float]] = []
    for candidate in candidates:
        if merged and candidate[0] - merged[-1][0] < apex_sep_m:
            if candidate[2] > merged[-1][2]:
                merged[-1] = candidate
        else:
            merged.append(candidate)

    runs = _brake_runs(brake)
    corners: list[CornerWindow] = []
    previous_end_index = 0
    for position, (apex_distance, apex_index, prominence) in enumerate(merged):
        # the window may not run into the next corner: two minima 56 m apart are two corners, and the
        # first one's exit cannot contain the second one's apex (see test_windows_do_not_overlap)
        next_apex_index = merged[position + 1][1] if position + 1 < len(merged) else count - 1
        limit_index = max(apex_index + 1, next_apex_index - 1)
        lookback = int(round(BRAKE_LOOKBACK_M / step_m))

        # entry: the earliest brake application inside the lookback that ends at or before the apex
        entry_index: int | None = None
        for run_start, run_end in runs:
            if run_end > apex_index or run_start < apex_index - lookback:
                continue
            if run_start <= previous_end_index:
                continue
            entry_index = run_start
            break
        note = "brake"
        if entry_index is None:
            # no brake: the lift point. Walk back while the speed is still above the apex, stopping at
            # the previous crest (where the speed first reached its pre-corner maximum).
            entry_index = apex_index
            index = apex_index
            while index - 1 > max(previous_end_index, apex_index - lookback):
                value = speed[index - 1]
                if value is None:
                    break
                if speed[apex_index] is not None and value - speed[apex_index] >= prominence:
                    break
                entry_index = index - 1
                index -= 1
            note = "lift"
        entry_index = min(max(entry_index, previous_end_index + 1), apex_index - 1)

        # a flat-out kink is not a corner: if the driver neither braked nor lifted for the dip, the
        # car was at full throttle and lost nothing there. Nothing is rejected by this on lap 3 of
        # the 1134 recording (every one of the 73 windows holds a brake application or a real lift,
        # e.g. the 22 296 m kink where the throttle drops to 0.00 at 250 km/h); it is the guard that
        # keeps a gradient dip at full throttle out of the numbering.
        approach = [value for value in throttle[entry_index:apex_index + 1] if value is not None]
        if note == "lift" and approach and min(approach) >= THR_PICKUP:
            previous_end_index = max(previous_end_index, apex_index)
            continue

        # throttle pick-up: full throttle if the corner ever gets it, else the best the driver does
        # before the next apex, else the mid-point of the window. `apex_zone_note` says which.
        pickup_limit = max(apex_index + 1, min(limit_index, apex_index + int(round(EXIT_MAX_M / step_m))))
        pickup_index: int | None = None
        apex_note = "pickup"
        for threshold, tag in ((THR_PICKUP, "pickup"), (0.80, "pickup-soft")):
            for index in range(apex_index, max(apex_index + 1, pickup_limit - PICKUP_CONFIRM + 1)):
                cells = throttle[index:index + PICKUP_CONFIRM]
                if len(cells) == PICKUP_CONFIRM and all(
                        cell is not None and cell >= threshold for cell in cells):
                    pickup_index, apex_note = index, tag
                    break
            if pickup_index is not None:
                break
        if pickup_index is None:
            cells = {index: value for index, value in
                     ((index, throttle[index]) for index in range(apex_index, pickup_limit + 1))
                     if value is not None}
            if cells:
                pickup_index = max(cells, key=lambda index: cells[index])
                apex_note = "max-throttle"
            else:
                pickup_index = apex_index + max(1, (limit_index - apex_index) // 2)
                apex_note = "no-throttle"

        # end: 75 % of the deficit recovered, at most 400 m after the apex, never past the next apex,
        # and always after the throttle pick-up (the exit zone has to exist to be reported)
        apex_speed = speed[apex_index] if speed[apex_index] is not None else 0.0
        target = apex_speed + exit_fraction * prominence
        end_index = min(limit_index, apex_index + int(round(EXIT_MAX_M / step_m)))
        for index in range(apex_index + 1, limit_index + 1):
            value = speed[index]
            if value is not None and value >= target:
                end_index = index
                break
        end_index = max(end_index, min(limit_index, pickup_index + int(round(25.0 / step_m))))
        end_index = min(max(end_index, apex_index + 1), limit_index)
        pickup_index = min(max(pickup_index, apex_index + 1), max(apex_index + 1, end_index - 1))
        if end_index <= apex_index or entry_index >= apex_index or pickup_index >= end_index:
            continue

        zones = {
            "braking": (grid[entry_index], grid[apex_index]),
            "apex": (grid[apex_index], grid[pickup_index]),
            "exit": (grid[pickup_index], grid[end_index]),
        }
        direction = "unknown"
        if trace.has("steering"):
            values = [value for value in steer[entry_index:end_index + 1] if value is not None]
            if values:
                direction = "left" if sum(values) / len(values) > 0 else "right"
        corners.append(CornerWindow(
            number=len(corners) + 1,
            start_m=grid[entry_index],
            apex_m=grid[apex_index],
            end_m=grid[end_index],
            zones=zones,
            prominence_kmh=round(prominence, 3),
            direction=direction,
            brake_point_m=grid[entry_index] if note == "brake" else None,
            throttle_pickup_m=grid[pickup_index] if apex_note != "no-throttle" else None,
            apex_zone_note=apex_note,
            corner_id=f"auto:{len(corners) + 1:03d}",
        ))
        previous_end_index = end_index
    return corners


# --------------------------------------------------------------------------------------------------
# The corner report
# --------------------------------------------------------------------------------------------------


@dataclass(slots=True)
class Zone:
    """One phase of one corner, and what the two laps did in it."""

    name: str
    start_m: float
    end_m: float
    time_lost_s: float
    entry_speed_kmh: float | None = None
    min_speed_kmh: float | None = None
    min_speed_at_m: float | None = None
    exit_speed_kmh: float | None = None
    peak_brake: float | None = None
    brake_point_m: float | None = None
    throttle_pickup_m: float | None = None
    gear_at_apex: int | None = None
    reference: dict[str, float | int | None] = field(default_factory=dict)
    difference: dict[str, float | None] = field(default_factory=dict)

    def to_contract(self) -> ZoneReport:
        return ZoneReport(
            entry_speed_kmh=self.entry_speed_kmh,
            min_speed_kmh=self.min_speed_kmh,
            min_speed_at_m=self.min_speed_at_m,
            exit_speed_kmh=self.exit_speed_kmh,
            peak_brake=self.peak_brake,
            brake_point_m=self.brake_point_m,
            trail_release_m=None,
            throttle_pickup_m=self.throttle_pickup_m,
            time_lost_s=self.time_lost_s,
            metrics={
                "gear_at_apex": self.gear_at_apex,
                **{f"ref_{key}": value for key, value in self.reference.items()},
                **{f"d_{key}": value for key, value in self.difference.items()},
            },
        )


@dataclass(slots=True)
class CornerLoss:
    """One corner: the three zone losses, what the lap did differently, and the run that follows."""

    window: CornerWindow
    zones: dict[str, Zone]
    time_lost_s: float
    carry_lost_s: float = 0.0
    carry_m: tuple[float, float] = (0.0, 0.0)
    min_speed_kmh: float | None = None
    min_speed_at_m: float | None = None
    reference_min_speed_kmh: float | None = None
    reference_min_speed_at_m: float | None = None
    gear_at_apex: int | None = None
    reference_gear_at_apex: int | None = None
    brake_point_m: float | None = None
    reference_brake_point_m: float | None = None
    throttle_pickup_m: float | None = None
    reference_throttle_pickup_m: float | None = None
    peak_brake: float | None = None
    reference_peak_brake: float | None = None
    exit_speed_kmh: float | None = None
    reference_exit_speed_kmh: float | None = None
    line_offset_m: float | None = None

    @property
    def number(self) -> int:
        return self.window.number

    @property
    def apex_m(self) -> float:
        """The corner's apex distance — the key `analysis.names` matches on (a frozen dataclass
        cannot be given the name itself, so the name travels in the audit list)."""
        return self.window.apex_m

    @property
    def tiled_time_lost_s(self) -> float:
        """The corner's loss with the stretch after it folded in: the exit decides the speed carried
        onto the straight, so a coach attributes that time to this corner. Summing this over all
        corners plus the start-of-lap interval reproduces the whole lap delta."""
        return self.time_lost_s + self.carry_lost_s

    def to_contract(self) -> CornerReport:
        return CornerReport(
            corner_id=self.window.corner_id,
            zones={name: zone.to_contract() for name, zone in self.zones.items()},
            time_lost_s=self.time_lost_s,
        )


@dataclass(slots=True)
class LapComparison:
    """One lap against the best: the curve, the corners, and the proof that nothing went missing."""

    lap: LapTrace
    reference: LapTrace
    delta: DeltaCurveData
    corners: list[CornerLoss]
    head_s: float
    head_m: tuple[float, float]
    tail_s: float
    tail_m: tuple[float, float]
    recorded_delta_s: float | None
    unsupported: list[str] = field(default_factory=list)

    # -- views ---------------------------------------------------------------------------------
    @property
    def total_delta_s(self) -> float:
        """The lap delta over the compared domain: the number the corner losses add up to."""
        return self.delta.total_s

    def top(self, count: int = 5, *, tiled: bool = False) -> list[CornerLoss]:
        key = (lambda corner: corner.tiled_time_lost_s) if tiled else (lambda corner: corner.time_lost_s)
        return sorted(self.corners, key=key, reverse=True)[:count]

    def additivity(self) -> dict[str, float]:
        """The acceptance identity, with its own error measured rather than assumed.

        `residual_partition_s` is the float error of the telescoping sum — it is not the tolerance
        that matters. `uncovered_s` is: it is what the recorded lap-time difference contains that the
        curve cannot, namely the metres at each end of the lap that only one of the two laps
        recorded.
        """
        zone_sum = sum(zone.time_lost_s for corner in self.corners for zone in corner.zones.values())
        corner_sum = sum(corner.time_lost_s for corner in self.corners)
        carry_sum = sum(corner.carry_lost_s for corner in self.corners)
        tiled_sum = sum(corner.tiled_time_lost_s for corner in self.corners)
        total = self.total_delta_s
        recorded = self.recorded_delta_s
        return {
            "total_delta_s": total,
            "sum_zones_s": zone_sum,
            "sum_corners_s": corner_sum,
            "sum_carries_s": carry_sum,
            "head_s": self.head_s,
            "tail_s": self.tail_s,
            "sum_tiled_s": tiled_sum,
            "residual_zones_vs_corners_s": zone_sum - corner_sum,
            "residual_partition_s": corner_sum + carry_sum + self.head_s + self.tail_s - total,
            "residual_tiled_s": tiled_sum + self.head_s - total,
            "zone_share_of_total": (zone_sum / total) if total else 0.0,
            "recorded_delta_s": recorded if recorded is not None else 0.0,
            "uncovered_s": (recorded - total) if recorded is not None else 0.0,
            "corners": float(len(self.corners)),
        }

    def to_contract(self, *, lap_number: int | None = None) -> LapAnalysis:
        return LapAnalysis(
            lap_number=lap_number if lap_number is not None else self.lap.number,
            reference=f"lap {self.reference.number}",
            delta=self.delta.to_contract(),
            corners=[corner.to_contract() for corner in self.corners],
            unsupported=list(self.unsupported),
        )


def _measure(trace: LapTrace, start_m: float, end_m: float) -> dict:
    """What one lap did between two distances: the numbers a driver reads, measured on that lap.

    Each field is `None` when the recording does not carry the channel or the event did not happen
    (no brake application in a flat corner is a measurement — `braked` says which it was).
    """
    minimum, minimum_at = trace.value_range("speed_kmh", start_m, end_m)
    peak_brake = trace.value_max("brake", start_m, end_m)
    braked = peak_brake is not None and peak_brake >= BRK_ON
    brake_point = _brake_point(trace, start_m, minimum_at if minimum_at is not None else end_m)
    pickup = _pickup_point(trace, minimum_at if minimum_at is not None else start_m, end_m)
    gear = None
    if minimum_at is not None and trace.has("gear"):
        gear = _apex_gear(trace, minimum_at)
    return {
        "entry_speed_kmh": trace.at("speed_kmh", start_m),
        "min_speed_kmh": minimum,
        "min_speed_at_m": minimum_at,
        "exit_speed_kmh": trace.at("speed_kmh", end_m),
        "peak_brake": peak_brake,
        "braked": braked,
        "brake_point_m": brake_point if braked else None,
        "throttle_pickup_m": pickup,
        "gear_at_apex": gear,
    }


def _apex_gear(trace: LapTrace, at_m: float) -> int | None:
    """The gear the car was **in** at the apex, with the shift cut read through (G38).

    The gear channel reads 0 for a moment at almost every shift, and one sample of it at the apex is
    a coin toss: on the 11:34 drive's lap 2 four of its 69 corners (T6, Fuchsröhre b and c, T73) read
    0 at the apex only because the apex fell inside that cut, and the Report then says "in neutral at
    the apex" about a lap that was in 3rd. The rule is `analysis.gears`' own, called here as it is by
    the Graphs gear chart and by the crash detector, on the same clutch column — `clutch` is a
    `LapTrace` channel (§2), so this costs no extra read.
    """
    from analysis import gears

    value = trace.at("gear", at_m)
    if value is None:
        return None
    gear = int(round(value))
    if gear > 0:
        return gear
    return gears.gear_at(trace.t, trace.s, trace.channels["gear"], at_m,
                         trace.channels.get("clutch"))


def _brake_point(trace: LapTrace, start_m: float, before_m: float) -> float | None:
    """The last brake application's start inside `[start_m, before_m)`, from the recorded rows."""
    if not trace.has("brake") or before_m <= start_m:
        return None
    values = trace.channels["brake"]
    lo = bisect.bisect_left(trace.s, start_m)
    hi = bisect.bisect_right(trace.s, before_m)
    point: float | None = None
    for index in range(max(lo, 1), hi):
        value = values[index]
        previous = values[index - 1]
        if value is None or previous is None:
            continue
        if value >= BRK_ON and previous < BRK_ON:
            point = trace.s[index]
    return point


def _pickup_point(trace: LapTrace, after_m: float, end_m: float) -> float | None:
    """First sustained full throttle after `after_m`, on the recorded rows."""
    if not trace.has("throttle") or end_m <= after_m:
        return None
    values = trace.channels["throttle"]
    lo = bisect.bisect_left(trace.s, after_m)
    hi = bisect.bisect_right(trace.s, end_m)
    for index in range(lo, hi):
        window = values[index:index + 3]
        if len(window) == 3 and all(value is not None and value >= THR_PICKUP for value in window):
            return trace.s[index]
    return None


def compare(reference: LapTrace, other: LapTrace, *, corners: Sequence[CornerWindow] | None = None,
            step_m: float = GRID_M, start_m: float | None = None, end_m: float | None = None) -> LapComparison:
    """One lap against the reference: curve, per-corner zone losses, and measured input differences.

    `corners` may be any corner table (`core.contract.Corner` shapes work too); when it is omitted the
    reference lap's own measured events are used (`find_corners`). The losses are computed from the
    curve alone, so the identity in `additivity()` holds whatever table is passed in.
    """
    curve = delta_curve(reference, other, step_m=step_m, start_m=start_m, end_m=end_m)
    grid = curve.distance_m
    if corners is None:
        # the reference's own corners, always found on the reference's *whole* lap: that way corner
        # #k is the same corner in every comparison this session makes, whatever the domain is
        corners = find_corners(reference, step_m=step_m)
    windows = [_coerce_window(corner) for corner in corners]
    windows.sort(key=lambda window: window.start_m)
    windows = [window for window in windows
               if window.start_m >= grid[0] - TIE_EPS_M and window.end_m <= grid[-1] + TIE_EPS_M
               and window.end_m > window.start_m]

    unsupported: list[str] = []
    for trace, label in ((reference, "reference"), (other, "lap")):
        for channel in trace.missing():
            unsupported.append(f"{label}:{channel}:absent")
    if not curve.line_offset_m:
        unsupported.append("line_offset:absent:needs x_m/z_m")

    def loss(start: float, end: float) -> float:
        return curve.at(end) - curve.at(start)

    losses: list[CornerLoss] = []
    for position, window in enumerate(windows):
        zones: dict[str, Zone] = {}
        for name in ("braking", "apex", "exit"):
            zone_start, zone_end = window.zones[name]
            measured = _measure(other, zone_start, zone_end)
            ref_measured = _measure(reference, zone_start, zone_end)
            difference: dict[str, float | None] = {}
            for key in ("entry_speed_kmh", "min_speed_kmh", "min_speed_at_m", "exit_speed_kmh",
                        "peak_brake", "brake_point_m", "throttle_pickup_m"):
                a, b = measured[key], ref_measured[key]
                difference[key] = (round(a - b, 6) if isinstance(a, (int, float)) and isinstance(b, (int, float))
                                   else None)
            a, b = measured["gear_at_apex"], ref_measured["gear_at_apex"]
            difference["gear_at_apex"] = (a - b) if isinstance(a, int) and isinstance(b, int) else None
            zones[name] = Zone(
                name=name,
                start_m=zone_start,
                end_m=zone_end,
                time_lost_s=loss(zone_start, zone_end),
                entry_speed_kmh=measured["entry_speed_kmh"],
                min_speed_kmh=measured["min_speed_kmh"],
                min_speed_at_m=measured["min_speed_at_m"],
                exit_speed_kmh=measured["exit_speed_kmh"],
                peak_brake=measured["peak_brake"],
                brake_point_m=measured["brake_point_m"],
                throttle_pickup_m=measured["throttle_pickup_m"],
                gear_at_apex=measured["gear_at_apex"],
                reference={key: ref_measured[key] for key in ref_measured},
                difference=difference,
            )
        whole = _measure(other, window.start_m, window.end_m)
        ref_whole = _measure(reference, window.start_m, window.end_m)
        carry_start = window.end_m
        carry_end = windows[position + 1].start_m if position + 1 < len(windows) else grid[-1]
        carry_end = max(carry_start, min(carry_end, grid[-1]))
        offset = None
        if curve.line_offset_m:
            lo = _nearest_index(grid, window.start_m)
            hi = _nearest_index(grid, window.end_m)
            segment = curve.line_offset_m[lo:hi + 1]
            offset = round(sum(segment) / len(segment), 3) if segment else None
        losses.append(CornerLoss(
            window=window,
            zones=zones,
            time_lost_s=loss(window.start_m, window.end_m),
            carry_lost_s=loss(carry_start, carry_end) if carry_end > carry_start else 0.0,
            carry_m=(carry_start, carry_end),
            min_speed_kmh=whole["min_speed_kmh"],
            min_speed_at_m=whole["min_speed_at_m"],
            reference_min_speed_kmh=ref_whole["min_speed_kmh"],
            reference_min_speed_at_m=ref_whole["min_speed_at_m"],
            gear_at_apex=whole["gear_at_apex"],
            reference_gear_at_apex=ref_whole["gear_at_apex"],
            brake_point_m=whole["brake_point_m"],
            reference_brake_point_m=ref_whole["brake_point_m"],
            throttle_pickup_m=whole["throttle_pickup_m"],
            reference_throttle_pickup_m=ref_whole["throttle_pickup_m"],
            peak_brake=whole["peak_brake"],
            reference_peak_brake=ref_whole["peak_brake"],
            exit_speed_kmh=whole["exit_speed_kmh"],
            reference_exit_speed_kmh=ref_whole["exit_speed_kmh"],
            line_offset_m=offset,
        ))

    if windows:
        head_s = curve.at(windows[0].start_m) - curve.at(grid[0])
        # the last corner's carry already runs to the end of the domain (carry_end = grid[-1] above),
        # so it *is* the tail: reporting it twice would break the partition identity by the tail
        tail_s = 0.0
    else:
        head_s = curve.total_s
        tail_s = 0.0
    recorded = None
    covered_other = (grid[-1] - grid[0]) / other.span_m if other.span_m else 0.0
    covered_ref = (grid[-1] - grid[0]) / reference.span_m if reference.span_m else 0.0
    if min(covered_other, covered_ref) >= 0.99:
        recorded = other.recorded_s - reference.recorded_s - (other.pause_s - reference.pause_s)
    else:
        unsupported.append(
            f"recorded_delta:undefined:domain covers {100 * covered_other:.1f}%/"
            f"{100 * covered_ref:.1f}% of the two laps")
    return LapComparison(
        lap=other,
        reference=reference,
        delta=curve,
        corners=losses,
        head_s=head_s,
        head_m=(grid[0], windows[0].start_m if windows else grid[0]),
        tail_s=tail_s,
        tail_m=(windows[-1].end_m if windows else grid[-1], grid[-1]),
        recorded_delta_s=recorded,
        unsupported=unsupported,
    )


def _coerce_window(corner) -> CornerWindow:
    """Accept a `core.contract.Corner` (or anything with the same attributes) as a corner window."""
    if isinstance(corner, CornerWindow):
        return corner
    zones = dict(getattr(corner, "zones", {}) or {})
    start_m = float(corner.start_m)
    apex_m = float(corner.apex_m)
    end_m = float(corner.end_m)
    if set(zones) != {"braking", "apex", "exit"}:
        pickup = apex_m + (end_m - apex_m) / 2
        zones = {"braking": (start_m, apex_m), "apex": (apex_m, pickup), "exit": (pickup, end_m)}
    return CornerWindow(
        number=int(getattr(corner, "number", 0)),
        start_m=start_m,
        apex_m=apex_m,
        end_m=end_m,
        zones={name: (float(bounds[0]), float(bounds[1])) for name, bounds in zones.items()},
        prominence_kmh=float(getattr(corner, "prominence_kmh", 0.0) or 0.0),
        direction=str(getattr(corner, "direction", "unknown")),
        corner_id=str(getattr(corner, "corner_id", f"auto:{getattr(corner, 'number', 0):03d}")),
        source=str(getattr(corner, "source", "auto")),
    )


# --------------------------------------------------------------------------------------------------
# Session-level entry point
# --------------------------------------------------------------------------------------------------


def read_meta(session_dir: str | Path) -> dict:
    """`session.json` as a dict, `{}` when the folder has none. `utf-8-sig` for a Notepad BOM (A17)."""
    path = Path(session_dir) / "session.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8-sig"))


def lap_files(session_dir: str | Path) -> list[tuple[int, Path]]:
    """`(number, path)` for every lap of a drive, oldest first — the order `load_session` uses.

    A lap is its record (`laps/lap_NNN.colz`) on a drive this build recorded, and a text lap file on
    one recorded before G55; `laps.columns.lap_files` is the one rule for both.
    """
    from laps.columns import lap_files as lap_paths

    out: list[tuple[int, Path]] = []
    for path in lap_paths(Path(session_dir) / "laps"):
        try:
            out.append((int(path.stem.split("_")[1]), path))
        except (IndexError, ValueError):
            continue           # not a lap file this module can number
    return out


def lap_summaries(meta: dict) -> dict[int, dict]:
    """`session.json`'s per-lap entries, by lap number (`with_summary` folds one into a trace)."""
    return {int(lap.get("number", index + 1)): lap
            for index, lap in enumerate(meta.get("laps", []) or [])}


def load_session(session_dir: str | Path) -> tuple[dict, list[LapTrace]]:
    """`session.json` and every `laps/lap_*.csv` under a session folder, oldest first.

    Reads only what a finished session folder holds — no game, no database, no new dependency — which
    is what lets a page render a corner report from the folder alone.
    """
    session_dir = Path(session_dir)
    meta = read_meta(session_dir)
    length = lap_length_m(meta)
    summaries = lap_summaries(meta)
    traces = [LapTrace.from_csv(path, number=number, track_length_m=length)
              .with_summary(summaries.get(number, {}))
              for number, path in lap_files(session_dir)]
    return meta, traces


#: How much of the furthest distance a lap has to cover to be a lap, not a fragment (§6). Kept in one
#: place because `best_lap` and the facts path below must agree: it is `laps/split.py`'s
#: `COMPLETE_FRACTION` applied to what the recording measured, not to the length in `session.json`.
COMPLETE_FRACTION = 0.95


def complete_laps(laps: Sequence, *, fraction: float = COMPLETE_FRACTION) -> list:
    """The laps that cover (nearly) all of the furthest distance any lap of the session covered.

    The length is not in `session.json` on this recording (`track_length_m: 0.0`), and `lap_valid` is
    the game's opinion, not a distance: lap 4 of the 1134 session is 836.9 m of the 25 389.5 m lap
    and `session.json` calls it `"type": "timed", "valid": true`. The only length a recording carries
    is the one its own crossings measured (§6), so that is the length used here.

    Works on anything carrying `span_m` — a `LapTrace` or a `LapFacts`.
    """
    observed = max((lap.span_m for lap in laps), default=0.0)
    if observed <= 0:
        return list(laps)
    return [lap for lap in laps if lap.span_m >= fraction * observed]


def reference_laps(laps: Sequence) -> list:
    """The laps `best_lap` chooses between, in the order it chooses: the reference rule itself.

    Complete timed valid laps first; then complete laps that are not in-laps; then any complete lap;
    and only a session with nothing complete falls back to every lap it has.
    """
    complete = complete_laps(laps)
    return ([lap for lap in complete if lap.lap_type == "timed" and lap.valid]
            or [lap for lap in complete if lap.lap_type != "in"]
            or complete or list(laps))


def best_lap(traces: Sequence[LapTrace]) -> LapTrace:
    """The reference: the fastest *complete* timed lap the game did not invalidate, measured by the
    lap's own driven clock (a pause is not pace). Falls back to the fastest complete lap of any
    type, and only then to anything at all."""
    candidates = reference_laps(traces)
    if not candidates:
        raise EmptyLap("no laps in this session")
    return min(candidates, key=lambda trace: trace.driven_s)


def pick_reference(laps: Sequence):
    """`best_lap` over a session's laps, or `None` when the session has no lap at all.

    The facts path and `best_lap` differ only in what a "lap" is, so the rule lives in
    `reference_laps` and this is the one place the minimum is taken.
    """
    if not laps:
        return None
    return min(reference_laps(laps), key=lambda lap: lap.driven_s)


# --------------------------------------------------------------------------------------------------
# Reading two laps without reading twenty (rig G5c)
# --------------------------------------------------------------------------------------------------
# The Graphs and Lines tabs used to call `load_session` and so parsed every lap file of the session to
# draw two of them: 28 laps, 8.4 M CSV values, 5.9 s on the driver's Monza session, every visit
# (rig check 2026-11-30 §6.3). What the charts need is the ticked laps, the reference lap, and the
# furthest distance any lap of the session reached (the payload's `track_length_m`). The reference is
# `best_lap`, which reads four numbers off a lap — span, driven time, type, validity — and those are
# `t_s`, `lap_dist_m`, `lap_valid` and `session.json`'s lap entry. So the reference is answered from
# those three columns, and the eleven channels are parsed only for the laps that get drawn.

_DISTANCE_COLUMN = "lap_dist_m"
_CLOCK_COLUMN = "t_s"
_VALID_COLUMN = "lap_valid"
#: The cut's second piece of evidence (`is_restart`): a metre or two back at speed is a re-report,
#: hundreds of metres at a standstill is the pit box. `scan_facts` must read it or it would cut where
#: `from_rows` does not (G7).
_SPEED_COLUMN = "speed_kmh"
#: The columns the pause rule reads: `pause_intervals` asks for exactly these.
_PAUSE_COLUMNS = ("t_s", "lap_dist_m", "speed_kmh", "paused_frames", "game_state")


def _byte_float(text: bytes) -> float | None:
    """`float()` of one CSV cell; empty, unparsable and NaN are `None`, never 0 (§13 D1)."""
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return None if number != number else number


def _record_cells(path: Path, names: Sequence[str]) -> dict[str, list]:
    """The named columns of a lap **record**, as `core.csvio.parse_value` would give them from text.

    A converted drive has no text lap file at all: the recording *is* the record (`laps.columns`,
    `SCC2`), and every reader that used to seek in a CSV has to read it from the record — otherwise a
    converted drive's Lines and Graphs pages have no laps to draw, which is what `ingest.convert`'s
    page proof found on the rig's own `convtest` drive (the page said "No x/z positions in this
    session" about a native drive that has them). `Store.values` is the same answer the text reader
    gives, cell for cell — the record stores the six-decimal value itself — so a scan cannot tell the
    two apart, and `test_the_facts_...`'s agreement still holds.
    """
    from laps import columns as lap_columns

    store = lap_columns.load_record(path, list(names))
    return {name: store.values(name) for name in names if store.has(name)}


def _read_rows_at(path: Path, wanted: Sequence[int]) -> dict[int, dict]:
    """The lap's rows at these 0-based indices, parsed the way `read_csv` parses them.

    Only used for the handful of rows a pause can span, which is why it is allowed to re-read the
    file: on the 11:34 drive there is one such row pair in 20 000. A lap that is a record answers the
    same rows by decoding only `_PAUSE_COLUMNS` — the record holds its columns apart, so a subset
    costs a subset, and a converted drive needs no text file to be read at all.
    """
    out: dict[int, dict] = {}
    if not wanted:
        return out
    from laps import columns as lap_columns

    if lap_columns.is_record(Path(path)):
        cells = _record_cells(Path(path), _PAUSE_COLUMNS)
        rows = max((len(column) for column in cells.values()), default=0)
        for index in wanted:
            if 0 <= index < rows:
                out[index] = {name: column[index] for name, column in cells.items()}
        return out
    wanted_set = set(wanted)
    with path.open("rb") as handle:
        header = handle.readline().decode("utf-8-sig").rstrip("\r\n").split(",")
        pairs = [(name, header.index(name)) for name in _PAUSE_COLUMNS if name in header]
        width = max((index for _, index in pairs), default=0)
        for index, line in enumerate(handle):
            if index not in wanted_set:
                continue
            parts = line.rstrip(b"\r\n").split(b",", width + 1)
            out[index] = {name: (parse_value(name, parts[at].decode("utf-8", "replace"))
                                 if at < len(parts) else None)
                          for name, at in pairs}
            if len(out) == len(wanted_set):
                break
    return out


@dataclass(slots=True)
class LapFacts:
    """What `best_lap` reads off one lap, without building the lap's channels.

    Every field is defined by `LapTrace`: `span_m`, `driven_s` and `valid` mean exactly what the
    parsed lap's properties of those names mean, and
    `test_the_facts_agree_with_the_parsed_lap` pins that on the real recordings.
    """

    number: int
    span_m: float
    driven_s: float
    lap_type: str = ""
    valid: bool = True
    recorded_s: float = 0.0
    pause_s: float = 0.0
    rows: int = 0
    last_m: float = 0.0
    game_time_s: float | None = None

    @property
    def lap_time_s(self) -> float:
        """`LapTrace.lap_time_s`, from the scan: the recorded lap time, not the rows' fragment (G7)."""
        return self.game_time_s if self.game_time_s is not None else self.recorded_s

    def coverage_of(self, track_length_m: float = 0.0) -> float | None:
        """`LapTrace.coverage`, from the scan; `None` when the length is not known (§13 D1)."""
        if not track_length_m or track_length_m <= 0:
            return None
        return max(0.0, min(1.0, self.span_m / track_length_m))


#: The fields of `LapFacts`, as a stored scan keeps them.
_SCAN_FIELDS = ("number", "span_m", "driven_s", "lap_type", "valid", "recorded_s", "pause_s",
                "rows", "last_m", "game_time_s")


def stored_scan(path: str | Path, number: int, *, track_length_m: float = 0.0,
                summary: dict | None = None) -> LapFacts | None:
    """`scan_facts`, read from the lap's stored scan instead of from the lap file.

    `laps.facts.read_scan` is the store: a record of the same numbers, keyed on the lap file's
    fingerprint and on the code that measured it, written the first time a page asked. `None` — no
    record, another build's record, a record for another file — is the caller's cue to scan the text.
    """
    try:
        from laps import facts as lap_facts

        values = lap_facts.read_scan(path)
    except ImportError:                  # a build without /laps: answer from the file, as before
        return None
    if values is None:
        return None
    try:
        scanned = LapFacts(**{name: values[name] for name in _SCAN_FIELDS})
    except (KeyError, TypeError):
        return None
    if summary:
        # the type and the validity the page shows come from `session.json`, not from the lap file,
        # and the store is keyed on the lap alone — so the summary is folded in here, exactly as
        # `scan_facts` folds it in after its own scan.
        lap_type = str(summary.get("type", "") or "")
        valid = scanned.valid
        if "valid" in summary:
            valid = bool(summary["valid"]) and valid
        game_time = summary.get("time_s")
        scanned = LapFacts(number=scanned.number, span_m=scanned.span_m,
                           driven_s=scanned.driven_s, lap_type=lap_type or scanned.lap_type,
                           valid=valid, recorded_s=scanned.recorded_s, pause_s=scanned.pause_s,
                           rows=scanned.rows, last_m=scanned.last_m,
                           game_time_s=(float(game_time) if isinstance(game_time, (int, float))
                                        else scanned.game_time_s))
    return scanned


def scan_facts(path: str | Path, number: int, *, track_length_m: float = 0.0,
               summary: dict | None = None) -> LapFacts | None:
    """One lap's `LapFacts`, from the lap file, without parsing the columns it does not need.

    The rules are the ones `from_rows` applies, not restatements of them: the cut is
    `monotone_kept`, the pause total is `pause_intervals` itself (called on a row list in which only
    the rows a gap spans carry anything, so it answers exactly what it answers on the whole lap), and
    validity is `lap_validity` on the same cells `from_rows` hands it. `None` means the file cannot
    give a lap at all — fewer than three rows with both a distance and a clock, which is the case
    `LapTrace.from_csv` raises `EmptyLap` for.
    """
    path = Path(path)
    distances, clocks, valids = _scan_cells(path)

    # The cut needs `speed_kmh` only where there is a backwards step big enough for the answer to
    # depend on it (`is_restart`), so a lap with none is read exactly as before — one column cheaper
    # than parsing the speed of every row — and the rare lap that has one pays one seek to those rows.
    candidates = {index for index in range(1, len(distances))
                  if distances[index] is not None and distances[index - 1] is not None
                  and distances[index - 1] - distances[index] >= SLIP_M}
    speeds: list[float | None] | None = None
    if candidates:
        speeds = [None] * len(distances)
        wanted = sorted(candidates | {index - 1 for index in candidates})
        for index, row in _read_rows_at(path, wanted).items():
            speeds[index] = row.get(_SPEED_COLUMN)
    kept = monotone_kept(distances, speeds)    # the rows `from_rows` would keep, in file order
    first: int | None = None                   # positions in `kept`
    last: int | None = None
    rising = 0
    last_distance: float | None = None
    for position, index in enumerate(kept):
        distance = distances[index]
        if distance is None or clocks[index] is None:
            continue
        if last_distance is not None and distance <= last_distance + TIE_EPS_M:
            continue                           # a repeated distance: the earlier clock is the one
        rising += 1
        last_distance = distance
        if first is None:
            first = position
        last = position
    if first is None or last is None or rising < 3:
        return None

    pause_s = 0.0
    if last > first:
        gaps = [position for position in range(max(1, first), last + 1)
                if clocks[kept[position]] is not None and clocks[kept[position - 1]] is not None
                and clocks[kept[position]] - clocks[kept[position - 1]] >= PAUSE_MIN_GAP_S]
        if gaps:
            needed = sorted({kept[position] for position in gaps}
                            | {kept[position - 1] for position in gaps})
            rows = _read_rows_at(path, needed)
            sparse: list[dict] = [{}] * len(kept)      # a row the pause rule never asks about
            # G7: `skipped[position]` is how many recorded rows the stale-sample filter left out
            # between two kept rows — the same number `from_rows` hands `pause_intervals`, so the
            # scan and the parsed lap cannot disagree about a pause (`test_the_facts_...` pins it)
            skipped = [0] * len(kept)
            for position in range(1, len(kept)):
                skipped[position] = kept[position] - kept[position - 1] - 1
            for position in gaps:
                sparse[position] = rows.get(kept[position], {})
                sparse[position - 1] = rows.get(kept[position - 1], {})
            # `driven_s` is `t[-1] - t[0]`, so a pause that ends *at* `first` is already inside the
            # recorded clock difference and must not be subtracted a second time.
            pause_s = sum(pause.seconds for pause in
                          pause_intervals(sparse[first:last + 1], track_length_m=track_length_m,
                                          skipped=skipped[first:last + 1])
                          if pause.row > 0)

    first_index, last_index = kept[first], kept[last]
    recorded_s = float(clocks[last_index]) - float(clocks[first_index])   # type: ignore[arg-type]
    valid = lap_validity([valids[index] for index in kept]).valid is not False
    lap_type = ""
    if summary:
        lap_type = str(summary.get("type", "") or "")
        if "valid" in summary:
            valid = bool(summary["valid"]) and valid
    return LapFacts(
        number=number,
        span_m=float(distances[last_index]) - float(distances[first_index]),  # type: ignore[arg-type]
        driven_s=recorded_s - pause_s,
        lap_type=lap_type,
        valid=valid,
        recorded_s=recorded_s,
        pause_s=pause_s,
        rows=len(kept),
        last_m=float(distances[last_index]),   # type: ignore[arg-type]
        game_time_s=(float(summary["time_s"])
                     if summary and isinstance(summary.get("time_s"), (int, float)) else None),
    )


def _scan_cells(path: Path) -> tuple[list, list, list]:
    """`lap_dist_m`, `t_s` and `lap_valid` per row, from a lap record or from its text file.

    The three answers `scan_facts` needs before it can decide anything, from whichever file the lap
    *is*: a record (`SCC2`, the recording this build writes and the only file a converted drive has)
    or the text CSV an older drive carries. The record's columns are decoded on their own, so the
    scan still reads three columns and not seventy-one.
    """
    from laps import columns as lap_columns

    if lap_columns.is_record(path):
        cells = _record_cells(path, (_DISTANCE_COLUMN, _CLOCK_COLUMN, _VALID_COLUMN))
        distances = cells.get(_DISTANCE_COLUMN) or []
        clocks = cells.get(_CLOCK_COLUMN) or []
        valids = cells.get(_VALID_COLUMN) or [None] * len(distances)
        return distances, clocks, valids
    with path.open("rb") as handle:
        header = handle.readline().decode("utf-8-sig").rstrip("\r\n").split(",")
        if _DISTANCE_COLUMN not in header or _CLOCK_COLUMN not in header:
            return [], [], []
        at_distance = header.index(_DISTANCE_COLUMN)
        at_clock = header.index(_CLOCK_COLUMN)
        at_valid = header.index(_VALID_COLUMN) if _VALID_COLUMN in header else None
        width = max(at_distance, at_clock, at_valid if at_valid is not None else 0)
        distances: list[float | None] = []
        clocks: list[float | None] = []
        valids: list[float | None] = []
        for line in handle:
            if not line or line[:1] in (b"\n", b"\r"):
                continue                      # the blank line a Windows writer may leave behind
            parts = line.rstrip(b"\r\n").split(b",", width + 1)
            distances.append(_byte_float(parts[at_distance]) if at_distance < len(parts) else None)
            clocks.append(_byte_float(parts[at_clock]) if at_clock < len(parts) else None)
            valids.append(_byte_float(parts[at_valid])
                          if at_valid is not None and at_valid < len(parts) else None)
    return distances, clocks, valids


def _stamp(path: Path) -> tuple[int, int]:
    """`(size, mtime_ns)`: a file that changed in any way changes its stamp."""
    try:
        stat = path.stat()
    except OSError:
        return (0, 0)
    return (stat.st_size, stat.st_mtime_ns)


def _folder_stamp(session_dir: Path) -> tuple:
    """A cache key that changes when `session.json` or any lap file does."""
    return (str(session_dir), _stamp(session_dir / "session.json"),
            tuple((number, _stamp(path)) for number, path in lap_files(session_dir)))


#: Parsed 25 km laps are 8 MB each (three clocks and eleven channels over 22 000 rows), so how many fit
#: is a question about **memory**, not about a count: `TRACE_CACHE_LAPS = 8` could never hold the
#: sixteen laps one ideal line draws, and it evicted the page's own laps to draw somebody else's
#: (J4, the rig's 2.9 s warm Lines page). `core.memory` bounds the whole app in megabytes instead
#: (`SIMCOACH_CACHE_MB`, 256 MB by default), and the cost of a trace is its arrays' own size.
_TRACE_CACHE = memory.ByteCache("timeloss.trace", model=16)
#: Facts are nine numbers per lap and a small dict per session, so this cache is nearly free either
#: way; it is bytes-bounded for the same reason as the traces — a 24-hour race is 780 laps, and a
#: count of four sessions was a guess about the driver's evening.
_FACTS_CACHE = memory.ByteCache("timeloss.facts")
#: The page is served from a thread pool, so two tabs can ask for the same lap at once; the lock is
#: held across the parse so the second request waits for the first rather than parsing it again.
_CACHE_LOCK = threading.Lock()


def clear_caches() -> None:
    """Forget every parsed lap and every facts scan (used by the tests, and after a repair)."""
    _TRACE_CACHE.forget()
    _FACTS_CACHE.forget()


def _cached_trace(path: Path, number: int, track_length_m: float, summary: dict,
                  meta_stamp: tuple[int, int]) -> LapTrace:
    """One lap, parsed once per version of the file.

    Keyed on the lap file's own size and mtime **and** on `session.json`'s, because the type and the
    validity the page shows come from `session.json` and not only from the lap file.
    """
    key = (str(path), _stamp(path), meta_stamp)
    with _CACHE_LOCK:
        trace = _TRACE_CACHE.get(key)
        if trace is None:
            trace = LapTrace.from_csv(path, number=number, track_length_m=track_length_m)
            trace.with_summary(summary)
            # what it costs is what its arrays cost: the measured number, not a guess (a 25 km lap
            # is 8 MB, and `nbytes_of` reads the numpy arrays' own `nbytes`)
            _TRACE_CACHE.put(key, trace, memory.nbytes_of(trace, sample=16))
    return trace


def _keep_scan(path: Path, scanned: LapFacts) -> None:
    """Keep one lap's scan for the next page (and the next process). Never fatal."""
    try:
        from laps import facts as lap_facts

        lap_facts.write_scan(path, scanned.number, {name: getattr(scanned, name)
                                                    for name in _SCAN_FIELDS})
    except (ImportError, OSError, TypeError, ValueError):
        pass


def session_facts(session_dir: str | Path, *,
                  meta: dict | None = None) -> tuple[dict[int, LapFacts], float]:
    """`LapFacts` per lap number and the furthest distance any lap of the session reached.

    Cached on the folder's stamps: the scan reads every lap file, which is 0.4 s for a 13-lap 25 km
    session and worth not repeating when the driver switches between Graphs and Lines.
    """
    session_dir = Path(session_dir)
    key = _folder_stamp(session_dir)
    cached = _FACTS_CACHE.get(key)
    if cached is not None:
        return cached
    meta = read_meta(session_dir) if meta is None else meta
    length = lap_length_m(meta)
    summaries = lap_summaries(meta)
    facts: dict[int, LapFacts] = {}
    for number, path in lap_files(session_dir):
        summary = summaries.get(number, {})
        scanned = stored_scan(path, number, track_length_m=length, summary=summary)
        if scanned is None:
            try:
                scanned = scan_facts(path, number, track_length_m=length, summary=summary)
            except (OSError, ValueError):
                scanned = None        # a lap file that cannot be read is not a lap (D1, D5)
            if scanned is not None:
                _keep_scan(path, scanned)
        if scanned is not None:
            facts[number] = scanned
    furthest = max((fact.last_m for fact in facts.values()), default=0.0)
    if meta.get("lap_length_m"):
        # the finish is not the start here: the out-lap and the road back run on past the timed lap's end
        furthest = min(furthest, length)
    _FACTS_CACHE.put(key, (facts, furthest), memory.nbytes_of((facts, furthest), sample=16))
    return facts, furthest


def reference_facts(session_dir: str | Path, *,
                    meta: dict | None = None) -> LapFacts | None:
    """`best_lap`'s answer from the facts: the same lap, chosen by the same rule."""
    facts, _furthest = session_facts(session_dir, meta=meta)
    return pick_reference([facts[number] for number in sorted(facts)])


@dataclass(slots=True)
class ChartLaps:
    """Everything the Graphs and Lines payloads are built from, and nothing else.

    `traces` are the ticked laps in ascending order, `reference` is the lap they are measured
    against, and `furthest_m` is the furthest distance any lap of the session reached — the
    `track_length_m` the payload has always reported (it is the lap the recording measured, not the
    length `session.json` claims).
    """

    meta: dict
    traces: list[LapTrace]
    reference: LapTrace | None
    furthest_m: float


def load_chart_laps(session_dir: str | Path,
                    lap_numbers: Sequence[int] | None = None) -> ChartLaps:
    """The ticked laps plus the reference, parsed — never every lap of the session (rig G5c).

    Three things make this cheap enough to run on every page view: the reference comes from
    `LapFacts` (three columns per lap, not the whole file), only the wanted laps are parsed, and a
    parsed lap is cached until its file or `session.json` changes.
    """
    session_dir = Path(session_dir)
    meta = read_meta(session_dir)
    length = lap_length_m(meta)
    summaries = lap_summaries(meta)
    facts, furthest = session_facts(session_dir, meta=meta)
    chosen = pick_reference([facts[number] for number in sorted(facts)])
    wanted = [number for number in dict.fromkeys(lap_numbers or []) if number in facts]
    if chosen is not None and chosen.number not in wanted:
        wanted.append(chosen.number)
    paths = dict(lap_files(session_dir))
    meta_stamp = _stamp(session_dir / "session.json")
    traces = [_cached_trace(paths[number], number, length, summaries.get(number, {}), meta_stamp)
              for number in sorted(wanted)]
    by_number = {trace.number: trace for trace in traces}
    return ChartLaps(meta=meta, traces=traces,
                     reference=by_number.get(chosen.number) if chosen is not None else None,
                     furthest_m=furthest)


def compare_session(session_dir: str | Path, lap_number: int, *, reference: int | None = None,
                    start_m: float | None = None, **kwargs) -> LapComparison:
    """Compare one lap of a session folder against the best lap (or against `reference`)."""
    meta, traces = load_session(session_dir)
    by_number = {trace.number: trace for trace in traces}
    if lap_number not in by_number:
        raise KeyError(f"lap {lap_number} not in {session_dir}")
    ref = by_number[reference] if reference is not None else best_lap(traces)
    other = by_number[lap_number]
    if other is ref:
        raise ValueError("a lap cannot be its own reference")
    return compare(ref, other, start_m=start_m, **kwargs)


# --------------------------------------------------------------------------------------------------
# Human-readable report (what `python3 -m analysis.timeloss <session>` prints)
# --------------------------------------------------------------------------------------------------


def format_report(comparison: LapComparison, *, top: int = 5) -> str:
    identity = comparison.additivity()
    lap, ref = comparison.lap, comparison.reference
    lines = [
        f"lap {lap.number} vs lap {ref.number} (reference)",
        f"  driven   lap {lap.driven_s:.3f} s   ref {ref.driven_s:.3f} s"
        f"   pause removed {lap.pause_s:.3f} s",
        # G7: what the lap was recorded at, and how much of the lap the rows are — a report that
        # printed only the surviving rows' clock is how a 121.016 s lap came to read 8.285 s
        f"  recorded lap {lap.lap_time_s:.3f} s   ref {ref.lap_time_s:.3f} s"
        f"   cover {100 * lap.coverage:.1f} % / {100 * ref.coverage:.1f} %"
        if lap.coverage is not None and ref.coverage is not None
        else f"  recorded lap {lap.lap_time_s:.3f} s   ref {ref.lap_time_s:.3f} s",
        f"  delta over {comparison.delta.distance_m[0]:.0f}..{comparison.delta.distance_m[-1]:.0f} m:"
        f" {identity['total_delta_s']:+.3f} s",
        f"  corners: {int(identity['corners'])}"
        f"   zone sum {identity['sum_zones_s']:+.3f} s"
        f"   carry sum {identity['sum_carries_s']:+.3f} s"
        f"   head {identity['head_s']:+.3f} s   tail {identity['tail_s']:+.3f} s",
        f"  partition residual {identity['residual_partition_s']:+.3e} s"
        f"   (tiled {identity['residual_tiled_s']:+.3e} s)"
        f"   recorded-vs-curve {identity['uncovered_s']:+.3f} s",
        "",
        f"top {top} corners by time lost (in-corner, then the run to the next corner):",
        f"  {'#':>3} {'entry':>8} {'apex':>8} {'exit':>8} {'brake':>8} {'min v':>7} {'pickup':>8}"
        f" {'exit v':>7} {'gear':>4} {'loss':>7} {'braking':>7} {'apex':>7} {'exit':>7} {'carry':>7}"
        f" {'line':>6}",
    ]
    for corner in comparison.top(top):
        braking = corner.zones["braking"].time_lost_s
        apex = corner.zones["apex"].time_lost_s
        exit_zone = corner.zones["exit"].time_lost_s
        lines.append(
            f"  {corner.number:3d} {corner.window.start_m:8.0f} {corner.window.apex_m:8.0f}"
            f" {corner.window.end_m:8.0f}"
            f" {_show(corner.brake_point_m, 8, 0)} {_show(corner.min_speed_kmh, 7, 1)}"
            f" {_show(corner.throttle_pickup_m, 8, 0)} {_show(corner.exit_speed_kmh, 7, 1)}"
            f" {_show(corner.gear_at_apex, 4, 0)}"
            f" {corner.time_lost_s:+7.3f} {braking:+7.3f} {apex:+7.3f} {exit_zone:+7.3f}"
            f" {corner.carry_lost_s:+7.3f} {_show(corner.line_offset_m, 6, 2)}")
    if comparison.unsupported:
        lines.append("")
        lines.append("unsupported: " + ", ".join(comparison.unsupported[:12])
                     + (" ..." if len(comparison.unsupported) > 12 else ""))
    return "\n".join(lines)


def _show(value: float | int | None, width: int, digits: int) -> str:
    if value is None:
        return " " * width
    if digits == 0:
        return f"{int(round(float(value))):{width}d}"
    return f"{float(value):{width}.{digits}f}"


def main(argv: Sequence[str] | None = None) -> int:
    import sys

    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("usage: python3 -m analysis.timeloss <session folder> [lap] [reference]")
        return 2
    session = args[0]
    lap_number = int(args[1]) if len(args) > 1 else None
    reference = int(args[2]) if len(args) > 2 else None
    if lap_number is None:
        meta, traces = load_session(session)
        ref = best_lap(traces)
        for trace in traces:
            if trace is not ref and trace.lap_type != "in":
                print(format_report(compare(ref, trace)))
                print()
        return 0
    print(format_report(compare_session(session, lap_number, reference=reference)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
