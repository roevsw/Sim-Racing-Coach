"""Crash detection and explanation for one recorded lap (D1, CONTRACT §7).

What this module does
---------------------
It finds an **impact** in a lap's own channels and then says *why* it happened by comparing the
stretch that led to it with the reference lap at the same distance. It returns the same `Flag`
objects `analysis.mistakes` returns, plus one plain sentence a driver can read, plus the reason
`crashed` in the vocabulary of FIX-LIST item 7.

Why the detector is built the way it is
---------------------------------------
The rig's worked example (the Kallenhard crash of 2026-11-29) says a crash has to be
recognised by "impact deceleration beyond braking capacity, a damage step, and off-road surface at
the impact". Those are three independent physical statements, and no one of them is enough:

* **Deceleration is measured from `speed_kmh`, and it is measured at the scale of the event.** An
  impact removes speed in a *step*: on lap 13 of the crash drive the car goes 121 → 93 km/h in
  0.20 s, and on lap 12 it goes 47 → 35 km/h in 0.08 s. One window cannot see both. Differenced
  over a fixed 0.4 s — what v0.3.2 did — the lap 13 hit reads 2.4 g and the lap 12 hit reads
  0.9 g, and the 0.9 g is *below this car's own braking*, so it is invisible by construction. The
  step is therefore measured at three scales (`STEP_WINDOWS_S`) and compared, at each scale, with
  what braking does when it is measured the same way (`braking_capacity_g`): v0.3.2 compared a
  0.05 s event with a 0.4 s ceiling, which is not a comparison of like with like.
* **The accelerometer cannot convict on its own, and it cannot be ignored either.** On the crash
  drive it reads −204 g on the row after a 512 s pause (masked), −17.0 g over eight rows at
  9 999 m on lap 2 at a constant 247.6 km/h (a compression at speed: 1.17 on the step score, no
  energy removed, nothing broken) — and −18.6 g on lap 13 at 24 916 m, where 28 km/h of speed
  *stay* gone and the suspension and aero channels step. So the accelerometer is used for what it
  measures — the impulse through the chassis, against the largest impulse the reference lap ever
  produces on the road (4.9 g) — and it corroborates a velocity step; it never replaces one.
* **What braking can do is measured, not assumed, and it is measured at the event's own scale.**
  The reference lap's own deceleration under the pedal sets the ceiling, at every scale the step is
  measured at: the 99.5th percentile over 0.05 / 0.10 / 0.20 s windows with the pedal down, the
  wheels on the road and the speed above 20 km/h. Measured on the best lap of the 16:03 drive:
  **2.33 / 2.10 / 1.63 g**; across all 15 clean laps of both drives 2.33–2.45 / 2.10–2.25 /
  1.63–2.14 g. (0.4 s windows read 1.27–1.99 g, which is where v0.3.2's 1.36 g came from — the
  ceiling of a *long* average, applied to a *short* event.) An impact has to beat the ceiling of its
  own scale by `IMPACT_MARGIN`. No car number appears in this file.
* **The surface and the damage corroborate.** A wheel on grass, or a damage channel stepping, is what
  separates "hit something" from "braked very hard". On the 11:34 reference drive neither happens,
  on any lap.
* **The comparison is restricted to the pass the impact happened on.** `laps/lap_007.csv` of the
  crash drive is a *merged* lap: it holds the crash at 10 500 m, then the return to the pit box
  (10 517 m → 298 m), then a whole further lap from 298 m to 25 389 m. So distance 10 480 m occurs
  twice in the file, in gear 0 (the crash) and in 2nd (the lap after the restart), and a gear mode
  taken over "the braking zone by distance" reports neither. Every comparison here runs on a time
  slice of the lap, and the reference's own slice comes from its first continuous run over that
  distance.

Measured on the crash drive, `laps/lap_007.csv` (the file the Kallenhard impact is in), the detector
fires once and reports the worked example's numbers:

    impact          10 489.2 m → 10 504.0 m; 141 → 49 km/h in 0.83 s (105 km/h in the worst second)
    deceleration    5.5 g sustained over 0.4 s against 2.2 g of measured braking capacity
    accelerometer   long_g −13.5 g, lat_g 5.1 g
    surface         7/7/7/7 — grass under all four wheels
    damage          aero 0.00 → 0.76, suspension fr 0.00 → 1.00, rr 0.00 → 1.00
    why             gear 0 through the braking zone (reference: 3rd)
                    turned in at 10 488.6 m, the reference at 10 460.3 m — 28 m later
                    brake 1.00 at the impact where the reference trail-brakes at 0.32
    after           9.4 s later 10 517 m → 298 m at standstill: returned to the pit (C6)

and it stays silent on the best lap (10), on lap 11 and on every lap of the 11:34 drive.

The two crashes of the same drive that v0.3.2 could not see, and what the step measurement makes of
them (`laps/lap_012.csv` and `laps/lap_013.csv`, reference lap 10):

    lap 12  Karussell   16 391.4 m   42 → 34 km/h in 0.07 s; 4.4 g over 0.05 s against 2.4 g of
            braking (1.86x); 10.1 g through the chassis against the 4.9 g the reference ever pulls;
            the car keeps rolling at 33 km/h; aero 0 → 0.57, suspension rr 0 → 1.00; back to the
            pit 11.2 s later (16 424 m → 298 m)
    lap 13  Hohenrain 1 24 915.1 m   115 → 89 km/h in 0.21 s; 8.4 g over 0.05 s against 2.3 g
            (3.59x); 22.2 g through the chassis; four wheels on grass from 24 907 m; the car keeps
            rolling at 78 km/h; aero 0 → 0.82, suspension fl 0 → 1.00

and the readings that must *not* fire, measured on the same files:

    lap 2   9 999 m     −17.0 g over eight rows at a constant 247.6 km/h: 1.17x, nothing removed
    lap 10  15 154 m    the *reference* lap's own kerb strike: 4.44 g laterally at 283.0 km/h with
                        a rumble strip under the front left and the speed intact, 1.18x
    11:34   15 900 m    the clean drive's sharpest lateral reading, 6.91 g, with the speed intact,
                        1.14x

The cleanest statement of the separation: over all 15 laps of both drives that are not crashes, the
highest step score is **1.26**; on the four crashes it is 1.87, 3.59, 4.49 and 6.37. `IMPACT_MARGIN`
is 1.5, which sits 19 % above the loudest clean lap and 20 % below the quietest crash.

`corner` is filled from `analysis.names` when the track is known — that is how the sentence gets the
word "Kallenhard 1" without this module knowing a track.

Run it on a recording::

    python3 -m analysis.crash <lap.csv> [<reference lap.csv>]
"""

from __future__ import annotations

import argparse
import dataclasses
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

import numpy as np

from analysis.mistakes import (
    Flag,
    Lap,
    MIN_SPEED_KMH,
    _gap_mask,
    find_pauses,
    load_lap,
)

# --------------------------------------------------------------------------------------------------
# Thresholds. Each one is a margin on a quantity this file measures, or a physical fact with the
# measurement that fixes it written beside it.
# --------------------------------------------------------------------------------------------------

#: The scales the velocity step is measured at, in seconds. An impact is a *step*: the Kallenhard
#: hit is 25 rows wide (0.5 s), the Karussell wall 8 rows (0.16 s), the Hohenrain hit 7 rows, and the
#: one-row glitches are not events at all. The three scales are the ones that separate what happened
#: on this rig: measured on 15 clean laps of both drives the step score never exceeds 1.26, and the
#: four impacts read 1.87 (lap 12), 3.59 (lap 13), 4.49 (lap 1) and 6.37 (lap 7) at their sharpest
#: scale. 0.4 s is kept as a scale for the "how much of the second" figure the sentence quotes.
STEP_WINDOWS_S = (0.05, 0.10, 0.20)
DECEL_WINDOW_S = 0.40      # the sustained reading, differenced over 0.4 s, kept for comparison and
                           # for the sentence's "worst second": it is a *long* average, not a
                           # detector (see the docstring)
DESPIKE_ROWS = 3           # the speed channel is median-filtered over 3 rows = 0.06 s at 50 Hz:
                           # one bad sample disappears, and a 0.1 s event survives intact. (Five
                           # rows, as v0.3.2 used, is 0.1 s and smears exactly the events we need.)
CAP_PERCENTILE = 99.5      # "what braking can do" = the 99.5th percentile of the deceleration with
                           # the pedal down, on the road, at the same scale as the step
IMPACT_MARGIN = 1.5        # an impact has to beat braking at its own scale by 50 %: measured, the
                           # highest score on any clean lap is 1.26 (11:34 lap 1 at 5 183 m, a
                           # braking crest) and the lowest on any impact 1.87 (lap 12)
MIN_STEP_KMH = 4.0         # ...and by this much in absolute terms, so a 1 km/h wobble in the pit
                           # lane cannot be a 3 g event however short the window is
MIN_IMPACT_G = 3.0         # a sample above this is not braking, so it never raises the ceiling it
                           # has to beat (the widest measured braking on either drive is 2.45 g)
IMPULSE_MARGIN = 1.5       # corroboration: an impulse through the chassis beyond what the reference
                           # lap's tyres and wings ever generate (measured 4.9 g) by 50 %
SETTLE_S = (0.30, 1.00)    # the car's speed once the step is over: "it kept rolling at 71 km/h"
ROLLING_KMH = 15.0         # above this the car did not stop, and the sentence says so
ENVELOPE_FLOOR_G = 2.0     # a reference lap that never brakes cannot have an envelope below this
CAP_FALLBACK_G = 1.5       # no braking sample anywhere: the road-tyre limit, confidence capped
LONG_G_CORROBORATE = 4.0   # |long_g| at the impact that corroborates a speed-derived deceleration
DAMAGE_STEP = 0.03         # a damage channel step that is damage, not the low-order digit
DAMAGE_BEFORE_S = 5.0      # the damage baseline is taken this long before the impact starts: the
                           # Karussell crash touches the barrier at 16 363 m and comes back onto it
                           # at 16 391 m, and the aero channel steps at the first touch (0 → 0.57),
                           # 2.3 s before the step this detector measures. One crash, two contacts.
DAMAGE_AFTER_S = 0.5       # ...and the step is measured up to here after it ends
DESTROYED = 0.90           # a damage channel past this is "destroyed", not "damaged"
OFF_ROAD_WHEELS = 2        # two wheels off the road is leaving the circuit (CONTRACT §7, C4)
BRAKE_ON = 0.05            # pedal pressed: 5 % of travel (analysis/mistakes.py's own constant)
BRAKE_JOIN_S = 0.25        # a pedal release shorter than this is the same braking episode
BRAKE_ZONE_MAX_M = 400.0   # walking back from the impact for the braking zone stops here
TURN_IN_LOCK = 0.10        # steering, on the 0..1 input scale: the reference reaches -0.10 at
                           # 10 460.3 m and the crash lap at 10 488.6 m, so this is what both
                           # drivers call turn-in (the worked example says 10 458 m)
TURN_IN_MIN_PEAK = 0.25    # a stretch where nobody steers more than this is a straight, not a corner
TURN_IN_MIN_S = 0.15       # the lock has to be held this long to be a turn-in, not one row
SPEED_COMPARE_KMH = 10.0   # a reference-speed comparison is only said when the two differ by this
APEX_NEAR_M = 5.0          # the corner's apex and the hit are reported separately beyond this
GEAR_MODE_SHARE = 0.60     # the gear is only called "the gear" when it holds this share of the zone
BEFORE_S = 1.0             # the local window starts this long before the over-capacity deceleration
AFTER_S = 3.0              # ...and ends this long after it
WORST_DROP_S = 1.0         # the "lost X km/h within one second" figure the worked example quotes
RESTART_AFTER_S = 30.0     # a return to the pit is looked for this long after the impact (C6)
RESTART_JUMP_M = 100.0     # a backwards jump this large inside a comparison window is a restart

WHEEL_COLUMNS = ("terrain_fl", "terrain_fr", "terrain_rl", "terrain_rr")
DAMAGE_COLUMNS = (
    "aero_damage",
    "engine_damage",
    "suspension_damage_fl",
    "suspension_damage_fr",
    "suspension_damage_rl",
    "suspension_damage_rr",
)
#: eTerrainType (SharedMemory.h, type #11), the codes `laps/classify.py` already names.
TERRAIN_NAMES = {
    0: "road", 3: "bumpy road", 7: "grass", 8: "gravel", 10: "rumble strip", 11: "drain",
    26: "grasscrete", 40: "rumble strip", 41: "rumble strip", 46: "run-off", 47: "illegal strip",
    49: "illegal paint",
}
SURFACE_WORDS = {3: "the bumpy road", 7: "grass", 8: "gravel", 10: "the rumble strip",
                 11: "the drain", 26: "the grasscrete", 40: "the rumble strip",
                 41: "the rumble strip", 46: "the run-off", 47: "the illegal strip",
                 49: "the illegal paint"}
DAMAGE_WORDS = {
    "aero_damage": "aero",
    "engine_damage": "engine",
    "suspension_damage_fl": "suspension fl",
    "suspension_damage_fr": "suspension fr",
    "suspension_damage_rl": "suspension rl",
    "suspension_damage_rr": "suspension rr",
    "brake_damage_fl": "brake fl",
    "brake_damage_fr": "brake fr",
    "brake_damage_rl": "brake rl",
    "brake_damage_rr": "brake rr",
}
#: Surfaces a wheel can be on and still be *on the racing surface*: rumble strips and drains are
#: part of the track, and a kerb strike is not leaving the circuit (§7 C4 is about two wheels off).
KERB_CODES = frozenset({10, 11, 40, 41})
#: The driver's own word for the classification (§7 vocabulary, FIX-LIST item 7).
CRASH_REASON = "crashed"
CRASH_LABEL = "invalid – crashed"


# --------------------------------------------------------------------------------------------------
# The event
# --------------------------------------------------------------------------------------------------


@dataclass
class Impact:
    """One impact, with the measurement that found it and the comparison that explains it."""

    # -- where and how hard --------------------------------------------------------------------
    start_m: float                 # first row at which the over-capacity deceleration had begun
    end_m: float
    distance_m: float              # the row of peak sustained deceleration
    corner: str | None = None
    corner_apex_m: float | None = None
    peak_decel_g: float = 0.0       # the step's deceleration at the scale that shows it sharpest
    decel_window_s: float = 0.0     # ...and that scale
    step_score: float = 0.0         # ...divided by what braking does over the same window
    sustained_g: float | None = None   # the same event over 0.4 s, for the sentence's "sustained"
    span_s: float = 0.0
    capacity_g: float | None = None
    capacity_source: str = ""
    capacity_by_window: dict = field(default_factory=dict)
    threshold_g: float | None = None
    speed_before_kmh: float | None = None
    speed_after_kmh: float | None = None
    speed_lost_kmh: float | None = None
    speed_settled_kmh: float | None = None   # the car's speed once the step is over
    kept_rolling: bool = False
    worst_drop_kmh: float | None = None
    worst_drop_window_s: float = 0.0
    long_g: float | None = None
    lat_g: float | None = None
    impulse_g: float | None = None       # max(|long_g|, |lat_g|) through the impact
    envelope_g: float | None = None      # the largest the reference ever pulls on the road
    envelope_source: str = ""
    impulse_ratio: float | None = None   # impulse_g / envelope_g
    # -- corroboration -------------------------------------------------------------------------
    surface: str = ""              # "7/7/7/7" — the four wheels' terrain code at the peak
    surface_name: str = ""
    off_road_wheels: int = 0
    off_road_from_m: float | None = None
    damage_before: dict = field(default_factory=dict)
    damage_after: dict = field(default_factory=dict)
    damage_step: dict = field(default_factory=dict)
    # -- why, against the reference at the same distance ---------------------------------------
    why: dict = field(default_factory=dict)
    restart: dict | None = None
    # -- the words -----------------------------------------------------------------------------
    confidence: str = "high"
    sentence: str = ""
    evidence_note: list = field(default_factory=list)

    @property
    def reason(self) -> str:
        return CRASH_REASON

    @property
    def label(self) -> str:
        return CRASH_LABEL

    @property
    def duration_s(self) -> float:
        return round(self.span_s, 3) or self.decel_window_s or STEP_WINDOWS_S[0]

    def evidence(self) -> dict:
        """Everything the sentence rests on, in the flat form `Flag.evidence` uses."""
        out: dict = {
            "impact_m": round(self.distance_m, 1),
            "impact_start_m": round(self.start_m, 1),
            "impact_end_m": round(self.end_m, 1),
            "span_s": round(self.span_s, 3),
            "peak_decel_g": self.peak_decel_g,
            "step_window_s": self.decel_window_s,
            "step_score": self.step_score,
            "sustained_decel_g": self.sustained_g,
            "braking_capacity_g": self.capacity_g,
            "braking_capacity_by_window": {str(k): round(v, 2)
                                           for k, v in self.capacity_by_window.items()},
            "impact_threshold_g": self.threshold_g,
            "speed_before_kmh": self.speed_before_kmh,
            "speed_after_kmh": self.speed_after_kmh,
            "speed_lost_kmh": self.speed_lost_kmh,
            "speed_settled_kmh": self.speed_settled_kmh,
            "kept_rolling": self.kept_rolling,
            "worst_1s_drop_kmh": self.worst_drop_kmh,
            "worst_1s_window_s": round(self.worst_drop_window_s, 3),
            "long_g": self.long_g,
            "lat_g": self.lat_g,
            "impulse_g": self.impulse_g,
            "impulse_envelope_g": self.envelope_g,
            "impulse_ratio": self.impulse_ratio,
            "surface": self.surface or "unknown",
            "surface_name": self.surface_name,
            "surface_wheels_off_road": self.off_road_wheels,
            "off_road_from_m": self.off_road_from_m,
            "reason": CRASH_REASON,
            "label": CRASH_LABEL,
        }
        if self.corner:
            out["corner"] = self.corner
            out["corner_apex_m"] = self.corner_apex_m
        for name, value in self.damage_step.items():
            if value and value >= DAMAGE_STEP:
                out[f"damage_step_{name.removesuffix('_damage')}"] = value
                out[f"damage_after_{name.removesuffix('_damage')}"] = self.damage_after.get(name)
        out.update(self.why)
        if self.restart:
            out["restart"] = True
            out["restart_from_m"] = self.restart.get("from_m")
            out["restart_to_m"] = self.restart.get("to_m")
            out["restart_after_s"] = self.restart.get("after_s")
        return out

    def to_flag(self) -> Flag:
        return Flag(
            kind="crash",
            start_m=self.start_m,
            end_m=self.end_m,
            duration_s=self.duration_s,
            confidence=self.confidence,
            cause=self.sentence,
            evidence=self.evidence(),
            cost_s=None,
        )


# --------------------------------------------------------------------------------------------------
# Measurement
# --------------------------------------------------------------------------------------------------


def despike(values: np.ndarray, window: int = DESPIKE_ROWS) -> np.ndarray:
    """A rolling median over `window` rows, so a single bad sample cannot become an event.

    A trailing difference does *not* make a measurement immune to one bad row: the row where the
    bad sample enters the window produces `(good - bad) / dt` all by itself. Measured on a
    synthetic 50 Hz stream of 200 km/h with one row at 5 km/h, the plain difference reads 13.8 g
    for that row; through a 5-row median it reads 0.0 g, and a real 200 -> 0 km/h stop in 0.5 s
    still reads 11 g, because a real event is many rows wide and a glitch is one.
    """
    values = np.asarray(values, float)
    if values.size < window or window < 3:
        return values
    padded = np.concatenate([np.full(window // 2, values[0]), values,
                             np.full(window // 2, values[-1])])
    try:
        from numpy.lib.stride_tricks import sliding_window_view
        return np.median(sliding_window_view(padded, window), axis=-1)
    except ImportError:                                   # pragma: no cover - numpy < 1.20
        return np.array([np.median(padded[i:i + window]) for i in range(values.size)])


def _window_speed_drop(lap: Lap, window_s: float) -> tuple[np.ndarray, np.ndarray]:
    """Speed lost (km/h, positive = slowing) across a trailing `window_s`, and that window's length.

    The speed channel is median-filtered over `DESPIKE_ROWS` first (`despike`), because the
    measurement has to survive one glitched sample without becoming one: on the crash drive the
    speed channel has single rows that jump and the accelerometer reads -204 g on the row after a
    512 s pause. A real impact is 7-25 rows wide at 50 Hz and passes the filter untouched.

    The comparison window is found on the *time* axis, so a dropped frame does not change what is
    measured: `dt` comes back with the drop, and callers reject a window whose actual length is not
    the asked-for length (a pause would otherwise be a 200 km/h step).
    """
    speed = lap.get("speed_kmh") if lap.has("speed_kmh") else None
    if speed is None or lap.n < 3:
        empty = np.full(lap.n, np.nan)
        return empty, empty
    clean = despike(np.asarray(speed, float))
    t = np.asarray(lap.t, float)
    behind = np.searchsorted(t, t - window_s, side="left")
    behind = np.minimum(behind, np.arange(lap.n))
    with np.errstate(invalid="ignore", divide="ignore"):
        dt = t - t[behind]
        drop = clean[behind] - clean
        usable = np.isfinite(drop) & (dt >= 0.6 * window_s) & (dt <= 1.6 * window_s)
    return np.where(usable, drop, np.nan), np.where(usable, dt, np.nan)


def step_decel_g(lap: Lap, window_s: float) -> np.ndarray:
    """Deceleration in g over a trailing `window_s` (positive = slowing), NaN where unmeasurable."""
    drop, dt = _window_speed_drop(lap, window_s)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(np.isfinite(dt) & (dt > 0), drop / 3.6 / dt / 9.81, np.nan)


def sustained_decel_g(lap: Lap, window_s: float = DECEL_WINDOW_S) -> np.ndarray:
    """Deceleration in g over a trailing 0.4 s by default — the *long* reading, kept for the
    sentence's "worst second" figure and for callers that want a sustained average.

    It is not what the detector uses: a 0.08 s wall reads 0.85 g through this window, which is
    below the car's own braking capacity (see `STEP_WINDOWS_S`).
    """
    return step_decel_g(lap, window_s)


def _slice(lap: Lap, first: int, last: int) -> Lap:
    """A copy of `lap` over rows `first..last`, so a comparison sees one pass and one pass only."""
    first = max(0, int(first))
    last = min(lap.n - 1, int(last))
    if last <= first:
        last = min(lap.n - 1, first + 1)
    return dataclasses.replace(
        lap,
        t=lap.t[first:last + 1],
        d=lap.d[first:last + 1],
        ch={name: values[first:last + 1] for name, values in lap.ch.items()},
    )


def _slice_time(lap: Lap, t0: float, t1: float) -> Lap:
    """A copy of `lap` between two times, cut at a restart inside the window.

    The window is built from the impact outwards, and on the crash drive's lap 12 the car is
    teleported back to the pit 2.5 s after the Karussell hit (`d` jumps 16 424 m → 298 m). Without
    the cut, the slice's distance axis is not monotone and every "the reference at the same
    distance" comparison quietly returns nothing — which is how v0.3.2's sentence for that crash
    ended up with no comparison in it at all.
    """
    first = max(0, int(np.searchsorted(lap.t, t0, side="left")) - 1)
    last = min(lap.n - 1, int(np.searchsorted(lap.t, t1, side="right")))
    jumps = np.flatnonzero(np.diff(np.asarray(lap.d[first:last + 1], float)) < -RESTART_JUMP_M)
    if jumps.size:
        # the extra row past the window is kept on the near side of the jump: on lap 12 the row
        # after the window is already at 297.6 m, and including it is what broke the comparison
        last = first + int(jumps[0])
    return _slice(lap, first, last)


def _first_run(distance: np.ndarray, low: float, high: float) -> tuple[int, int] | None:
    """The first *continuous* index run of `distance` inside `[low, high]`.

    A lap file can pass over the same distance twice (the crash drive's lap 7 does, once before the
    restart in gear 0 and once after it in 2nd), so "the rows between 10 460 and 10 500 m" is not
    one stretch. The first run is the pass the impact is on.
    """
    inside = (distance >= low) & (distance <= high)
    index = np.flatnonzero(inside)
    if index.size < 2:
        return None
    start = prev = int(index[0])
    for i in index[1:]:
        i = int(i)
        if i - prev > 5:
            return (start, prev) if prev - start >= 2 else None
        prev = i
    return (start, prev) if prev - start >= 2 else None


def _slice_distance(lap: Lap, low: float, high: float) -> Lap | None:
    bounds = _first_run(np.asarray(lap.d, float), low, high)
    if bounds is None:
        return None
    return _slice(lap, bounds[0], bounds[1])


def _on_road(lap: Lap) -> np.ndarray:
    """Rows where no wheel reports a surface other than the road."""
    mask = np.ones(lap.n, bool)
    for name in WHEEL_COLUMNS:
        if lap.has(name):
            mask &= np.nan_to_num(lap.get(name), nan=0.0) == 0.0
    return mask


def braking_capacity_g(lap: Lap | None, reference: Lap | None = None,
                       exclude: np.ndarray | None = None,
                       windows: Sequence[float] = STEP_WINDOWS_S,
                       ) -> tuple[dict[float, float], dict[float, str], bool]:
    """What braking can do on this car, at every scale the step is measured at.

    For each window: the 99.5th percentile of the deceleration over every sample where the pedal
    is down, the car is moving and the wheels are on the road — and where the deceleration is below
    `MIN_IMPACT_G`, so an impact can never raise the ceiling it has to beat. Measured on the best
    lap of the 16:03 drive: 2.33 / 2.10 / 1.63 g at 0.05 / 0.10 / 0.20 s. The highest value across
    the laps offered is used: a lap is never called a crash because it braked harder than a slower
    reference did.

    Scaling this with the window is the fix that matters. A 0.4 s average is a *sustained* figure;
    against it a 0.08 s wall reads 0.85 g and a 0.2 s hit reads 2.4 g, both below the ceiling, and
    the two real crashes of the 16:03 drive were invisible. Measured the same way as the step, the
    ceiling is what the brake can actually do over that short a time.

    Returns `({window: g}, {window: source}, fallback_used)`; `fallback_used` is True when some
    window had no braking sample and `CAP_FALLBACK_G` stood in, which caps the confidence.
    """
    capacities: dict[float, float] = {}
    sources: dict[float, str] = {}
    fell_back = False
    for window_s in windows:
        values: list[float] = []
        where: list[str] = []
        for candidate, name in ((reference, "the reference lap"), (lap, "this lap")):
            if candidate is None or not candidate.has("speed_kmh", "brake") or candidate.n < 30:
                continue
            decel = step_decel_g(candidate, window_s)
            pedal = np.nan_to_num(candidate.get("brake"), nan=0.0)
            speed = np.nan_to_num(candidate.get("speed_kmh"), nan=0.0)
            usable = ((pedal >= BRAKE_ON) & (speed > MIN_SPEED_KMH) & np.isfinite(decel)
                      & (decel < MIN_IMPACT_G) & _on_road(candidate))
            if exclude is not None and candidate is lap and exclude.shape == usable.shape:
                usable &= ~exclude
            if int(usable.sum()) < 50:
                continue
            values.append(float(np.percentile(decel[usable], CAP_PERCENTILE)))
            where.append(name)
        if not values:
            capacities[window_s] = CAP_FALLBACK_G
            sources[window_s] = "fallback (no braking sample to measure)"
            fell_back = True
            continue
        best = max(values)
        capacities[window_s] = best
        sources[window_s] = " / ".join(name for name, value in zip(where, values)
                                       if value >= best - 1e-9)
    return capacities, sources, fell_back


def velocity_step(lap: Lap, capacities: dict[float, float],
                  mask: np.ndarray | None = None,
                  ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """The sharpest speed step at every row: (score, window, drop_kmh, decel_g).

    `score` is the deceleration at that scale divided by what braking can do at that scale, so 1.0
    is "braked as hard as this car can" and 1.5 is the margin that no clean lap of either drive
    reaches (measured maximum 1.26 over 15 laps). `drop_kmh` comes back with it, because a score of
    3 on a 1 km/h wobble is not an impact: `MIN_STEP_KMH` rejects it.
    """
    n = lap.n
    score = np.full(n, -np.inf)
    which = np.zeros(n)
    drop = np.full(n, np.nan)
    decel_out = np.full(n, np.nan)
    speed = np.nan_to_num(lap.get("speed_kmh") if lap.has("speed_kmh") else np.full(n, np.nan),
                          nan=0.0)
    for window_s, capacity in capacities.items():
        if not capacity or not np.isfinite(capacity) or capacity <= 0:
            continue
        rows, dt = _window_speed_drop(lap, window_s)
        with np.errstate(invalid="ignore", divide="ignore"):
            decel = rows / 3.6 / dt / 9.81
            ratio = decel / capacity
        live = np.isfinite(ratio) & (rows >= MIN_STEP_KMH) & (speed > MIN_SPEED_KMH)
        if mask is not None:
            live &= ~mask
        better = live & (ratio > np.where(np.isfinite(score), score, -np.inf))
        score[better] = ratio[better]
        which[better] = window_s
        drop[better] = rows[better]
        decel_out[better] = decel[better]
    score = np.where(np.isfinite(score), score, np.nan)
    return score, which, drop, decel_out


def impact_envelope_g(lap: Lap | None, reference: Lap | None = None,
                      exclude: np.ndarray | None = None) -> tuple[float, str]:
    """The largest impulse the car generates against the road: (g, which channel and lap).

    `max(|long_g|, |lat_g|)` over every row that is not masked. **The reference lap only**, when
    there is one: the crash lap's own maximum is the crash, so measuring it against itself would
    report every impact as "1.0x what this car pulls" (that is what the first cut of this function
    did, and it is the same mistake as grading a student against their own exam). Measured: 4.89 g
    on the best lap of the 16:03 drive (the Karussell's lateral load), 4.42 / 6.91 / 5.42 g on the
    11:34 laps. It is the honest ceiling for "the tyres and the wings did this"; anything well past
    it went through the chassis, not through the contact patch.
    """
    candidates = [(reference, "the reference lap")]
    if reference is None:
        candidates.append((lap, "this lap"))
    best, where = 0.0, ""
    for candidate, name in candidates:
        if candidate is None:
            continue
        for channel in ("long_g", "lat_g"):
            if not candidate.has(channel):
                continue
            values = np.abs(np.asarray(candidate.get(channel), float))
            if exclude is not None and candidate is lap and exclude.shape == values.shape:
                values = np.where(exclude, np.nan, values)
            if not np.isfinite(values).any():
                continue
            peak = float(np.nanmax(values))
            if peak > best:
                best, where = peak, f"{channel} on {name}"
    if best <= 0.0:
        return 0.0, "not recorded"
    return max(best, ENVELOPE_FLOOR_G), where


def _surface_at(lap: Lap, index: int) -> tuple[str, str, int]:
    """The four wheels' terrain code at one row, a name for it, and how many are off the road."""
    codes: list[str] = []
    seen: list[int] = []
    off = 0
    for name in WHEEL_COLUMNS:
        if not lap.has(name):
            continue
        value = lap.get(name)[index]
        if not np.isfinite(value):
            continue
        code = int(value)
        codes.append(str(code))
        seen.append(code)
        if code != 0 and code not in KERB_CODES:
            off += 1
    if not codes:
        return "", "", 0
    unique = list(dict.fromkeys(seen))
    if len(unique) == 1:
        name = TERRAIN_NAMES.get(unique[0], f"surface {unique[0]}")
    else:
        name = "mixed surfaces"
    return "/".join(codes), name, off


def _first_off_road(lap: Lap, index: int, look_back_m: float = 60.0) -> float | None:
    """The earliest distance at which `OFF_ROAD_WHEELS` wheels were off, looking back from `index`.

    Earliest, not nearest: the crash drive's wheels touch the grass at 10 485.6 m and the car hits
    at 10 502 m, and the interesting number is where it left the road, not where it stopped.
    """
    low = float(lap.d[index]) - look_back_m
    first: float | None = None
    for i in range(int(index), -1, -1):
        if float(lap.d[i]) < low:
            break
        if _surface_at(lap, i)[2] >= OFF_ROAD_WHEELS:
            first = float(lap.d[i])
    return first


def _damage_step(lap: Lap, t0: float, t1: float) -> tuple[dict, dict, dict]:
    """Damage channels: the value before the impact, after it, and the step between them."""
    before: dict = {}
    after: dict = {}
    step: dict = {}
    t = lap.t
    lo = int(np.searchsorted(t, t0 - DAMAGE_BEFORE_S, side="left"))
    hi = int(np.searchsorted(t, t0, side="right"))
    hi2 = int(np.searchsorted(t, t1 + DAMAGE_AFTER_S, side="right"))
    for name in DAMAGE_COLUMNS:
        if not lap.has(name):
            continue
        values = lap.get(name)
        if not np.isfinite(values).any():
            continue
        pre = values[lo:max(hi, lo + 1)]
        post = values[max(lo, hi - 1):max(hi2, hi)]
        pre = pre[np.isfinite(pre)]
        post = post[np.isfinite(post)]
        if pre.size == 0 or post.size == 0:
            continue
        base = float(np.min(pre))
        peak = float(np.max(post))
        before[name] = round(base, 4)
        after[name] = round(peak, 4)
        step[name] = round(peak - base, 4)
    return before, after, step


def _worst_drop(lap: Lap, t0: float, t1: float,
                window_s: float = WORST_DROP_S) -> tuple[float | None, float]:
    """The largest speed drop inside any `window_s` between `t0` and `t1` — the worked example's
    "167 -> 59 km/h within 1 s", measured rather than eyeballed."""
    index = np.flatnonzero((lap.t >= t0) & (lap.t <= t1))
    if index.size < 2:
        return None, 0.0
    speed = lap.get("speed_kmh")
    worst, span = None, 0.0
    for a in index:
        b = int(np.searchsorted(lap.t, lap.t[a] + window_s, side="right")) - 1
        b = min(b, int(index[-1]))
        if b <= a:
            continue
        drop = float(speed[a] - speed[b])
        if worst is None or drop > worst:
            worst, span = drop, float(lap.t[b] - lap.t[a])
    return worst, span


# --------------------------------------------------------------------------------------------------
# The "why": the same stretch on the reference lap
# --------------------------------------------------------------------------------------------------


def _modal_gear(lap: Lap, d0: float, d1: float) -> tuple[int | None, float]:
    """The gear that held the stretch, and the share of samples it held.

    The gear channel reads 0 for a frame between two shifts (the reference lap shows a single 0 at
    10 415 m and at 10 434 m while it is really in 4th then 3rd), so the gear the driver was *in* is
    a mode with a share, never a sample. On the crash lap the mode is 0 for the whole braking zone;
    on the reference it is 3.

    **G38: the shift cut is not a neutral.** The mode is taken over `analysis.gears.clean` — the one
    rule the Graphs gear chart uses — so a stretch peppered with shift cuts cannot come out as
    "neutral" because the channel spent a few frames at 0 between gears. A run of gear 0 the rule
    calls a real neutral is left alone, which is why this still answers 0 on the Kallenhard braking
    zone: there the channel reads 0 for 24 s from 10 437 m, twenty times the shift-cut limit.
    """
    if not lap.has("gear"):
        return None, 0.0
    from analysis import gears

    clutch = lap.get("clutch") if lap.has("clutch") else None
    cleaned = gears.clean(lap.t, lap.d, lap.get("gear"), clutch)
    values = np.array([np.nan if value is None else float(value) for value in cleaned], float)
    sel = (lap.d >= d0) & (lap.d <= d1) & np.isfinite(values)
    values = values[sel]
    if values.size < 4:
        return None, 0.0
    codes, counts = np.unique(values.astype(int), return_counts=True)
    best = int(np.argmax(counts))
    return int(codes[best]), float(counts[best] / values.size)


def _brake_onset(lap: Lap, before_index: int, *, join_s: float = BRAKE_JOIN_S) -> float:
    """Where the braking that led to `before_index` began, walking back with the pedal down.

    A release shorter than `join_s` is the same braking episode: on the crash lap the pedal reads
    0.00 on the single glitched row at the pause boundary (10 437.5 m) and 0.79 on the row after it,
    and stopping the zone at that row would compare the crash with the reference over 12 m of corner
    instead of 45 m.
    """
    if not lap.has("brake"):
        return float(lap.d[before_index])
    t = lap.t
    pedal = np.nan_to_num(lap.get("brake"), nan=0.0) >= BRAKE_ON
    index = min(max(int(before_index), 0), lap.n - 1)
    limit = max(0, int(np.searchsorted(t, t[index] - 30.0, side="left")))
    start = index
    while start > limit and float(lap.d[index]) - float(lap.d[start - 1]) <= BRAKE_ZONE_MAX_M:
        if pedal[start - 1]:
            start -= 1
            continue
        back = start - 1
        while back > limit and not pedal[back] and t[start] - t[back] <= join_s:
            back -= 1
        if back >= limit and pedal[back] and t[start] - t[back] <= join_s:
            start = back
            continue
        break
    return float(lap.d[start])


def _turn_in(lap: Lap, from_m: float, to_m: float,
             *, min_s: float = TURN_IN_MIN_S) -> float | None:
    """Distance at which the driver first asks the car to turn, inside `[from_m, to_m]`.

    A *sustained* lock (`TURN_IN_LOCK` held for `min_s`), never a single sample: on the crash lap
    the steering crosses 0.10 for one row at 10 437.5 m on the way into the corner and the driver
    does not turn the wheel for the corner until 10 488 m. Whatever the threshold, one row is not
    turn-in. The stretch also has to contain `TURN_IN_MIN_PEAK`, or it is a straight and has no
    turn-in to be late for.
    """
    if not lap.has("steering"):
        return None
    window = (lap.d >= from_m) & (lap.d <= to_m) & np.isfinite(lap.get("steering"))
    if not bool(window.any()):
        return None
    lock = np.abs(lap.get("steering"))
    if float(np.nanmax(lock[window])) < TURN_IN_MIN_PEAK:
        return None
    held = window & (np.nan_to_num(lock, nan=0.0) >= TURN_IN_LOCK)
    index = np.flatnonzero(held)
    if index.size == 0:
        return None
    t = lap.t
    start = prev = int(index[0])
    for i in index[1:]:
        i = int(i)
        if i - prev > 3:
            if t[prev] - t[start] >= min_s:
                return float(lap.d[start])
            start = i
        prev = i
    if t[prev] - t[start] >= min_s:
        return float(lap.d[start])
    return None


def _peak(lap: Lap, name: str, d0: float, d1: float) -> float | None:
    if not lap.has(name):
        return None
    sel = (lap.d >= d0) & (lap.d <= d1) & np.isfinite(lap.get(name))
    if not bool(sel.any()):
        return None
    return float(np.nanmax(lap.get(name)[sel]))


def _value_at(lap: Lap, name: str, distance_m: float) -> float | None:
    """One channel's value at a distance, interpolated on the lap's own distance axis."""
    if not lap.has(name):
        return None
    d = np.asarray(lap.d, float)
    if d.size < 2 or not (float(d[0]) <= distance_m <= float(d[-1])):
        return None
    return float(np.interp(distance_m, d, lap.get(name)))


def compare_with_reference(impact: Impact, lap: Lap, reference: Lap | None) -> dict:
    """Measure the inputs of the impact against the reference lap at the same distance.

    This is the part of the module that answers *why* rather than *what*. The worked example's
    reading is that the car was in neutral through the braking zone, turned in ~30 m late and braked
    at 100 % where the best lap trail-brakes, so it went straight on onto the grass. Each of those is
    a comparison at the same distance, so no corner geometry is needed. `lap` here is already the
    time slice around the impact, and the reference's rows are taken from its first continuous run
    over that distance.
    """
    if reference is None or not reference.has("lap_dist_m", "speed_kmh"):
        return {}
    if not (float(reference.d[0]) - 500.0 <= impact.distance_m <= float(reference.d[-1]) + 500.0):
        return {}                                   # a different track, or a partial lap

    why: dict = {}
    onset_index = int(np.searchsorted(lap.d, impact.start_m))
    onset_index = min(max(onset_index, 0), lap.n - 1)
    zone_start = _brake_onset(lap, onset_index)
    zone_start = max(zone_start, impact.start_m - BRAKE_ZONE_MAX_M)
    why["braking_zone_m"] = round(zone_start, 1)

    ref = _slice_distance(reference, zone_start - 50.0, impact.start_m + 250.0)

    if lap.has("brake"):
        at = _value_at(lap, "brake", impact.distance_m)
        if at is not None:
            why["brake_at_impact"] = round(at, 3)
        peak = _peak(lap, "brake", zone_start, impact.start_m)
        if peak is not None:
            why["peak_brake"] = round(peak, 3)
    if reference.has("brake"):
        at = _value_at(reference, "brake", impact.distance_m)
        if at is not None:
            why["reference_brake_at_impact"] = round(at, 3)
        peak = _peak(reference, "brake", zone_start, impact.start_m)
        if peak is not None:
            why["reference_peak_brake"] = round(peak, 3)

    gear, share = _modal_gear(lap, zone_start, impact.start_m)
    if gear is not None and share >= GEAR_MODE_SHARE:
        why["gear"] = gear
        why["gear_share"] = round(share, 2)
    ref_gear, ref_share = _modal_gear(reference, zone_start, impact.start_m)
    if ref_gear is not None and ref_share >= GEAR_MODE_SHARE:
        why["reference_gear"] = ref_gear
        why["reference_gear_share"] = round(ref_share, 2)

    # turn-in is looked for up to 50 m past the impact and no further: a driver cannot turn in for
    # a corner after hitting the barrier, and on lap 1 of the crash drive the reference's turn-in at
    # 12 402 m is 29 m *after* the impact at 12 373 m — comparing the two would say "turned in
    # 52 m early" about a corner the crash lap never reached
    low = max(0.0, zone_start - 50.0)
    high = impact.start_m + 50.0
    turn = _turn_in(lap, low, high)
    ref_turn = _turn_in(reference, low, high)
    if turn is not None and ref_turn is not None:
        why["turn_in_m"] = round(turn, 1)
        why["reference_turn_in_m"] = round(ref_turn, 1)
        why["turn_in_late_by_m"] = round(turn - ref_turn, 1)

    here = _value_at(lap, "speed_kmh", impact.end_m)
    there = _value_at(reference, "speed_kmh", impact.end_m)
    if here is not None and there is not None:
        # compared where the impact is *over*, not at its sharpest row: "the car left it at 55 km/h
        # where the reference is at 162" is the statement a driver can act on, and the sharpest row
        # is halfway down the step by construction
        why["speed_kmh"] = round(here, 1)
        why["reference_speed_kmh"] = round(there, 1)
        why["speed_down_kmh"] = round(here - there, 1)
        why["speed_compared_at_m"] = round(impact.end_m, 1)
    # where the car was, against where the reference was: a crash that ends off the road is
    # explained by the reference being *on* it at the same distance, which no channel of the crash
    # lap can say on its own
    if lap.n:
        at = int(np.argmin(np.abs(np.asarray(lap.d, float) - impact.distance_m)))
        own_surface, _, own_off = _surface_at(lap, at)
        if own_surface:
            why["ourselves_surface"] = own_surface
            why["ourselves_off_road_wheels"] = own_off
    if reference.n:
        at = int(np.searchsorted(np.asarray(reference.d, float), impact.distance_m))
        at = min(max(at, 0), reference.n - 1)
        ref_surface, _, ref_off = _surface_at(reference, at)
        if ref_surface:
            why["reference_surface"] = ref_surface
            why["reference_off_road_wheels"] = ref_off
    if ref is not None:
        why["reference_span_m"] = [round(float(ref.d[0]), 1), round(float(ref.d[-1]), 1)]
    return why


def _restart_after(lap: Lap, t1: float) -> dict | None:
    """A backwards distance jump to standstill right after the impact — the return to the pit (C6).

    Measured on the crash drive: `laps/lap_007.csv` stands at 10 517.3 m from t 715.7 s and the next
    row is at 298.0 m, t 717.0 s, speed 0 both sides. The splitter does not call that a lap
    boundary, because 10 219 m backwards is less than half of the 25 389 m lap.
    """
    t, d = lap.t, lap.d
    speed = lap.get("speed_kmh") if lap.has("speed_kmh") else np.full(lap.n, np.nan)
    # LOCAL FIX L58 (rig 2026-12-10): the walk below, as one test over the whole lap. It tested every
    # row from the lap's first to the impact, four `isfinite` calls a row, to reach the few rows after
    # `t1` (2.8 s of a 40-drive rebuild). The rows it would stop at and the rows it would answer with
    # are found together; the answer is the first answering row before the first stopping row, which
    # is what the walk returns. Anything that is not three arrays of the lap's length is walked.
    if (lap.n >= 2 and isinstance(t, np.ndarray) and isinstance(d, np.ndarray)
            and isinstance(speed, np.ndarray) and len(t) == len(d) == len(speed) == lap.n):
        with np.errstate(invalid="ignore"):
            clock_ok = np.isfinite(t)
            asked = clock_ok[1:] & clock_ok[:-1] & ~(t[1:] < t1)
            stops = np.flatnonzero(asked & ((t[1:] - t1) > RESTART_AFTER_S))
            place_ok = np.isfinite(d)
            lands = (asked & place_ok[1:] & place_ok[:-1] & ((d[1:] - d[:-1]) < -50.0)
                     & (np.nan_to_num(speed[1:]) < 5.0))
        until = int(stops[0]) if stops.size else lap.n - 1
        found = np.flatnonzero(lands[:until])
        if not found.size:
            return None
        i = int(found[0]) + 1
        return {
            "from_m": round(float(d[i - 1]), 1),
            "to_m": round(float(d[i]), 1),
            "after_s": round(float(t[i] - t1), 2),
        }
    for i in range(1, lap.n):
        if not (np.isfinite(t[i]) and np.isfinite(t[i - 1])):
            continue
        if t[i] < t1:
            continue
        if t[i] - t1 > RESTART_AFTER_S:
            break
        if not (np.isfinite(d[i]) and np.isfinite(d[i - 1])):
            continue
        # the car lands at rest: that is the half of the pattern that cannot be anything else. The
        # speed *before* the jump is not required to be zero — on lap 12 the car is still rolling at
        # 24 km/h when AMS2 puts it back in the pit, and requiring both sides to be stopped is why
        # v0.3.2 reported the Kallenhard return but not the Karussell one
        if (d[i] - d[i - 1] < -50.0 and np.nan_to_num(speed[i]) < 5.0):
            return {
                "from_m": round(float(d[i - 1]), 1),
                "to_m": round(float(d[i]), 1),
                "after_s": round(float(t[i] - t1), 2),
            }
    return None


# --------------------------------------------------------------------------------------------------
# The words
# --------------------------------------------------------------------------------------------------


def _ordinal(gear: int) -> str:
    return {0: "neutral", 1: "1st", 2: "2nd", 3: "3rd"}.get(gear, f"{gear}th")


def _compare_words(why: dict) -> list[str]:
    """The driver's *why*, sentence by sentence, only for the comparisons that exist."""
    out: list[str] = []
    gear = why.get("gear")
    ref_gear = why.get("reference_gear")
    if gear is not None and ref_gear is not None and gear != ref_gear:
        if gear == 0:
            out.append("in neutral through the braking zone, where the reference was in "
                       f"{_ordinal(ref_gear)}")
        else:
            out.append(f"in {_ordinal(gear)} through the braking zone, where the reference was in "
                       f"{_ordinal(ref_gear)}")
    elif gear == 0:
        out.append("in neutral through the braking zone")
    late = why.get("turn_in_late_by_m")
    if late is not None and abs(late) >= 5.0:
        out.append(f"turned in {abs(late):.0f} m {'late' if late > 0 else 'early'}")
    brake = why.get("brake_at_impact")
    ref_brake = why.get("reference_brake_at_impact")
    if brake is not None and ref_brake is not None and brake - ref_brake >= 0.2:
        if ref_brake <= 0.5:
            out.append(f"braked at {brake:.0%} there while the reference trail-brakes at "
                       f"{ref_brake:.0%}")
        else:
            out.append(f"braked at {brake:.0%} there where the reference used {ref_brake:.0%}")
    elif brake is not None and brake >= 0.95 and ref_brake is None:
        out.append(f"braked at {brake:.0%}")
    # what the reference did *there*: without this the sentence explains the crash and never says
    # what the driver was supposed to be doing at that distance, which is the whole point of the
    # comparison (the worked example's "best lap: 3rd")
    down = why.get("speed_down_kmh")
    ref_speed = why.get("reference_speed_kmh")
    if ref_speed is not None and down is not None and abs(down) >= SPEED_COMPARE_KMH:
        out.append(f"the reference is at {ref_speed:.0f} km/h there")
    return out


def _damage_words(impact: Impact) -> str:
    """What broke, in the driver's words: "right-side suspension destroyed, aero 0.76".

    "Right-side suspension destroyed" is not a formula: it is what "both right-hand suspension
    channels at 1.00" means to a driver, and it is the phrase the worked example uses. It is only
    said when the two channels of that side both stepped past `DESTROYED`.
    """
    stepped = {name: value for name, value in impact.damage_step.items()
               if value and value >= DAMAGE_STEP}
    if not stepped:
        return ""
    after = impact.damage_after
    words: list[str] = []
    claimed: set[str] = set()
    for pair, side in ((("suspension_damage_fr", "suspension_damage_rr"), "right"),
                       (("suspension_damage_fl", "suspension_damage_rl"), "left")):
        if all(after.get(name, 0.0) >= DESTROYED for name in pair):
            words.append(f"{side}-side suspension destroyed")
            claimed.update(pair)
    for name in sorted(stepped, key=lambda n: -stepped[n]):
        if name in claimed:
            continue
        if after.get(name, 0.0) >= DESTROYED:
            words.append(f"{DAMAGE_WORDS.get(name, name)} destroyed")
            continue
        words.append(f"{DAMAGE_WORDS.get(name, name)} {after.get(name, 0.0):.2f}")
    return ", ".join(words)


def _surface_words(impact: Impact) -> str:
    if impact.off_road_wheels >= OFF_ROAD_WHEELS:
        wheels = ("all four wheels" if impact.off_road_wheels == 4
                  else f"{impact.off_road_wheels} wheels")
        codes = [int(code) for code in impact.surface.split("/") if code.isdigit()]
        # name the surface the wheels are actually on: the leftmost code can be the road (the
        # Karussell reads 0/3/3/3 half a metre after the hit), and "on surface 0/3/3/3" is not a
        # sentence a driver can use
        word = next((SURFACE_WORDS[code] for code in codes if code in SURFACE_WORDS
                     and code != 0), None)
        where = f"on {word}" if word else f"on surface {impact.surface}"
        from_m = "" if impact.off_road_from_m is None else f" from {impact.off_road_from_m:.0f} m"
        tail = (", where the reference is on the road"
                if impact.why.get("reference_off_road_wheels") == 0 else "")
        return f"{wheels} {where}{from_m}{tail}"
    if impact.off_road_wheels:
        codes = [int(code) for code in impact.surface.split("/") if code.isdigit()]
        word = next((SURFACE_WORDS[code] for code in codes if code in SURFACE_WORDS
                     and code != 0), None)
        where = word if word else f"surface {impact.surface}"
        return f"{impact.off_road_wheels} wheel on {where}"
    return ""


def _impulse_words(impact: Impact) -> str:
    """How hard the chassis was hit, against the largest load the car ever generates on the road.

    The distinction the words have to carry: 4.9 g on the road is the Karussell's lateral load, and
    the tyres and wings did that; 10.1 g a fifth of a metre later did not come through the contact
    patch. So the sentence quotes the impulse and the ratio rather than one number, and it does not
    name a barrier the recording never mentions.
    """
    if impact.impulse_g is None or not impact.envelope_g:
        return ""
    return (f"{impact.impulse_g:.1f} g through the chassis, "
            f"{impact.impulse_ratio:.1f}x the {impact.envelope_g:.1f} g it ever pulls on the road")


def explain(impact: Impact) -> str:
    """One sentence: where, how hard, why, on what, what broke — in that order.

    The worked example's sentence is the target:

        "Crashed at Kallenhard 1 (10 501 m): missed downshift — in neutral through the braking
         zone (best lap: 3rd); turned in 30 m late; braked at 100 % instead of trail-braking;
         went straight onto the grass at the apex and hit at 167 km/h (-13.5 g). Right-side
         suspension destroyed."

    The momentum clause now says which window the g was measured over and what braking reads over
    that same window, because "5.5 g" and "4.4 g" are the same hit at two different scales and the
    driver is being asked to believe a comparison, not a number.
    """
    if impact.corner is not None and impact.corner_apex_m is not None:
        where = f"Crashed at {impact.corner} ({impact.corner_apex_m:.1f} m, apex"
        if abs(impact.corner_apex_m - impact.distance_m) >= APEX_NEAR_M:
            where += f"; hit at {impact.distance_m:.1f} m"
        parts = [where + ")"]
    else:
        parts = [f"Crashed at {impact.distance_m:.0f} m"]

    if impact.speed_lost_kmh is not None and impact.speed_before_kmh is not None:
        motion = (f"lost {impact.speed_lost_kmh:.0f} km/h "
                  f"({impact.speed_before_kmh:.0f} -> {impact.speed_after_kmh:.0f} km/h) in a "
                  f"{impact.span_s:.2f} s step that peaked at {impact.peak_decel_g:.1f} g over "
                  f"{impact.decel_window_s:.2f} s")
    else:
        motion = "lost speed"
    motion += f" against the {impact.capacity_g:.1f} g it brakes with over that window"
    if impact.long_g is not None:
        motion += f" ({impact.long_g:.1f} g on the accelerometer)"
    # the step is the sharpest part of the crash; the crash usually costs more than the step, and
    # the driver should hear both (Kallenhard: 72 km/h in the step, 90 km/h in the worst second)
    if (impact.worst_drop_kmh is not None and impact.speed_lost_kmh is not None
            and impact.worst_drop_kmh - impact.speed_lost_kmh >= SPEED_COMPARE_KMH):
        motion += (f", {impact.worst_drop_kmh:.0f} km/h in the worst "
                   f"{impact.worst_drop_window_s:.1f} s")
    parts.append(motion)

    impulse = _impulse_words(impact)
    if impulse:
        parts.append(impulse)
    if impact.kept_rolling and impact.speed_settled_kmh is not None:
        clause = f"the car kept rolling at {impact.speed_settled_kmh:.0f} km/h"
        # the step is the sharpest part; the crash's whole cost is what the car lost by the time it
        # was rolling again (Kallenhard: 72 km/h in the step, 92 km/h by the time it was at 35)
        if (impact.speed_before_kmh is not None and impact.speed_lost_kmh is not None
                and impact.speed_before_kmh - impact.speed_settled_kmh
                - impact.speed_lost_kmh >= SPEED_COMPARE_KMH):
            clause += (f" ({impact.speed_before_kmh - impact.speed_settled_kmh:.0f} km/h down "
                       f"by then)")
        parts.append(clause)

    words = _compare_words(impact.why)
    surface = _surface_words(impact)
    if words:
        parts.append("; ".join(words))
    if surface:
        parts.append(surface)
    sentence = "; ".join(parts) + "."
    damage = _damage_words(impact)
    if damage:
        sentence += f" Damage: {damage}."
    if impact.restart:
        sentence += (f" Returned to the pit {impact.restart['after_s']:.1f} s later "
                     f"({impact.restart['from_m']:.0f} m -> {impact.restart['to_m']:.0f} m).")
    return sentence


def _approach_why(impact: Impact) -> list[str]:
    """The inputs of the comparison, one line each, so the page can show them without re-deriving."""
    out: list[str] = []
    gear, ref_gear = impact.why.get("gear"), impact.why.get("reference_gear")
    if gear is not None and ref_gear is not None and gear != ref_gear:
        out.append(f"gear: {_ordinal(gear)} from "
                   f"{impact.why.get('braking_zone_m')} m against the reference's "
                   f"{_ordinal(ref_gear)}")
    late = impact.why.get("turn_in_late_by_m")
    if late is not None:
        out.append(f"turn-in: {impact.why.get('turn_in_m')} m against the reference's "
                   f"{impact.why.get('reference_turn_in_m')} m ({late:+.0f} m)")
    brake, ref_brake = impact.why.get("brake_at_impact"), impact.why.get("reference_brake_at_impact")
    if brake is not None and ref_brake is not None and abs(brake - ref_brake) >= 0.10:
        out.append(f"brake: {brake:.0%} against the reference's {ref_brake:.0%} at the same distance")
    elif brake is not None:
        out.append(f"brake: {brake:.0%} at the impact")
    down = impact.why.get("speed_down_kmh")
    if down is not None:
        out.append(f"speed: {impact.why.get('speed_kmh')} km/h against the reference's "
                   f"{impact.why.get('reference_speed_kmh')} km/h at the same distance")
    return out


# --------------------------------------------------------------------------------------------------
# The detector
# --------------------------------------------------------------------------------------------------


def find_impacts(lap: Lap, reference: Lap | None = None, *,
                 mask: np.ndarray | None = None,
                 track_length_m: float = 0.0,
                 corner_names=None) -> tuple[list[Impact], list[str]]:
    """Every impact this lap's channels support, in distance order.

    An impact is a **speed step**: at some scale in `STEP_WINDOWS_S` the car loses speed faster
    than its own brake can, measured at that same scale, by `IMPACT_MARGIN`, and loses at least
    `MIN_STEP_KMH` doing it. That is a statement about momentum, and it is the only one that holds
    at 35 km/h as well as at 250: the Karussell wall takes 12 km/h in 0.08 s where the brake takes
    2 km/h, and the Hohenrain hit takes 28 km/h in 0.2 s where the brake takes 8.

    The accelerometer, the surface and the damage channels **corroborate**; they never convict.
    A compression at 247 km/h reads −17.0 g over eight rows on lap 2 and removes nothing (the car
    is still doing 247.6 km/h), a kerb strike reads up to 6.9 g laterally with the speed intact,
    and a downshift jolts `long_g` to −3.3 g — none of those is an impact, and all three are in
    this recording. When the step and the corroboration disagree the event is kept at medium
    confidence rather than dropped: the car did slow faster than it can brake, and the recording
    does not name what it hit.
    """
    unsupported: list[str] = []
    if not lap.has("speed_kmh"):
        return [], ["crash: speed_kmh missing, so no deceleration can be measured"]
    pauses = find_pauses(lap, track_length_m=track_length_m)
    if mask is None:
        mask = _gap_mask(lap, pauses)

    capacities, capacity_source, fell_back = braking_capacity_g(lap, reference, exclude=mask)
    score, step_window, step_drop, step_g = velocity_step(lap, capacities, mask=mask)
    live = np.isfinite(score) & (score >= IMPACT_MARGIN) & (step_drop >= MIN_STEP_KMH) & ~mask
    if not bool(live.any()):
        return [], unsupported
    if not lap.has("brake"):
        unsupported.append("crash: brake missing, so the braking zone cannot be located")
    envelope, envelope_source = impact_envelope_g(lap, reference, exclude=mask)

    impacts: list[Impact] = []
    for a, b in _runs(live, lap.t, min_s=0.0):
        peak_index = int(a + np.nanargmax(score[a:b + 1]))
        window_s = float(step_window[peak_index])
        window_rows = _window_at(lap, peak_index, window_s)
        start_index = int(window_rows)
        end_index = min(lap.n - 1, max(b, peak_index))
        start_m = float(lap.d[start_index])
        end_m = float(lap.d[end_index])
        if not (math.isfinite(start_m) and math.isfinite(end_m)) or end_m <= start_m:
            continue
        t0, t1 = float(lap.t[start_index]), float(lap.t[end_index])

        speed_before = _finite(lap.get("speed_kmh")[start_index])
        speed_after = _finite(lap.get("speed_kmh")[end_index])
        settled = _settled_speed(lap, t1)
        worst_drop, worst_span = _worst_drop(lap, t0, t1)
        sustained = step_decel_g(lap, DECEL_WINDOW_S)[peak_index]
        window = slice(start_index, end_index + 1)
        long_g = _min_finite(lap.get("long_g")[window]) if lap.has("long_g") else None
        lat_g = _max_abs(lap.get("lat_g")[window]) if lap.has("lat_g") else None
        impulse = None
        for value in (long_g, lat_g):
            if value is not None and (impulse is None or abs(value) > abs(impulse)):
                impulse = value
        impulse_g = None if impulse is None else round(abs(float(impulse)), 2)
        surface, surface_name, off = _surface_at(lap, peak_index)
        off_from = _first_off_road(lap, peak_index)
        damage_before, damage_after, damage_step = _damage_step(lap, t0, t1)
        capacity = float(capacities.get(window_s, CAP_FALLBACK_G))
        threshold = IMPACT_MARGIN * capacity

        impact = Impact(
            start_m=start_m,
            end_m=end_m,
            distance_m=float(lap.d[peak_index]),
            peak_decel_g=round(float(step_g[peak_index]), 2),
            decel_window_s=round(window_s, 3),
            step_score=round(float(score[peak_index]), 2),
            sustained_g=None if sustained is None or not np.isfinite(sustained)
            else round(float(sustained), 2),
            span_s=round(t1 - t0, 3),
            capacity_g=round(capacity, 2),
            capacity_source=capacity_source.get(window_s, ""),
            capacity_by_window={k: round(v, 2) for k, v in capacities.items()},
            threshold_g=round(threshold, 2),
            speed_before_kmh=None if speed_before is None else round(speed_before, 1),
            speed_after_kmh=None if speed_after is None else round(speed_after, 1),
            speed_lost_kmh=(None if speed_before is None or speed_after is None
                            else round(speed_before - speed_after, 1)),
            speed_settled_kmh=None if settled is None else round(settled, 1),
            kept_rolling=bool(settled is not None and settled >= ROLLING_KMH),
            worst_drop_kmh=None if worst_drop is None else round(worst_drop, 1),
            worst_drop_window_s=worst_span,
            long_g=None if long_g is None else round(long_g, 2),
            lat_g=None if lat_g is None else round(lat_g, 2),
            impulse_g=impulse_g,
            envelope_g=None if envelope is None else round(envelope, 2),
            envelope_source=envelope_source,
            impulse_ratio=None if impulse_g is None or not envelope
            else round(impulse_g / envelope, 2),
            surface=surface,
            surface_name=surface_name,
            off_road_wheels=off,
            off_road_from_m=off_from,
            damage_before=damage_before,
            damage_after=damage_after,
            damage_step=damage_step,
            restart=_restart_after(lap, t1),
        )
        if corner_names is not None:
            _name_corner(impact, corner_names)
        local = _slice_time(lap, t0 - BEFORE_S, t1 + AFTER_S)
        impact.why = compare_with_reference(impact, local, reference)
        impact.sentence = explain(impact)

        corroborated = (impact.off_road_wheels >= OFF_ROAD_WHEELS
                        or any(value >= DAMAGE_STEP for value in damage_step.values())
                        or (impact.impulse_ratio is not None
                            and impact.impulse_ratio >= IMPULSE_MARGIN))
        impact.confidence = "high" if (corroborated and not fell_back) else "medium"
        impact.evidence_note = [
            f"speed step {impact.peak_decel_g:.2f} g over {impact.decel_window_s:.2f} s = "
            f"{impact.step_score:.2f} x the {impact.capacity_g:.2f} g this car brakes at over the "
            f"same window (threshold {IMPACT_MARGIN:.2f} x; {impact.capacity_source})",
            f"the step at every scale: " + ", ".join(
                f"{k:.2f} s {v:.2f} g" for k, v in impact.capacity_by_window.items())
            + f" of braking capacity; {impact.sustained_g} g over {DECEL_WINDOW_S:.2f} s",
            f"impulse through the chassis {impact.impulse_g} g (max |long_g|, |lat_g|) against the "
            f"{impact.envelope_g} g the car ever pulls on the road ({impact.envelope_source})",
            f"worst {WORST_DROP_S:.0f} s speed drop inside the impact: {impact.worst_drop_kmh} km/h "
            f"in {impact.worst_drop_window_s:.2f} s; the car is at "
            f"{impact.speed_settled_kmh} km/h once the step is over",
            f"surface {impact.surface or 'not recorded'} on {impact.off_road_wheels} wheels"
            f"{'' if impact.off_road_from_m is None else f' from {impact.off_road_from_m:.0f} m'}",
            ("no damage channel stepped"
             if not any(value >= DAMAGE_STEP for value in damage_step.values()) else
             "damage stepped: " + ", ".join(f"{name} +{value:.3f}"
                                            for name, value in damage_step.items()
                                            if value >= DAMAGE_STEP)),
        ] + _approach_why(impact)
        impacts.append(impact)
    return impacts, unsupported


def _window_at(lap: Lap, index: int, window_s: float) -> int:
    """The row `window_s` before `index` — where the step that ends at `index` began."""
    return max(0, int(np.searchsorted(lap.t, float(lap.t[index]) - window_s, side="left")))


def _settled_speed(lap: Lap, t1: float) -> float | None:
    """The car's speed once the step is over: the median over `SETTLE_S` after the impact ends.

    This is what separates "the car kept rolling" (Hohenrain: 93 km/h into the barrier, 71 km/h
    once the dust settles) from "the car stopped" (Breidscheid: 22 km/h and then a restart). It is
    a median, not a sample, so one glitched row cannot decide it.
    """
    if not lap.has("speed_kmh"):
        return None
    low = float(t1) + SETTLE_S[0]
    high = float(t1) + SETTLE_S[1]
    values = lap.get("speed_kmh")[(lap.t >= low) & (lap.t <= high)]
    values = values[np.isfinite(values)]
    return float(np.median(values)) if values.size else None


def _name_corner(impact: Impact, corner_names) -> None:
    """Fill `corner` from an `analysis.names` table, if it can name this distance."""
    nearest = getattr(corner_names, "nearest", None)
    if nearest is None:
        return
    try:
        corner = nearest(impact.distance_m)
    except Exception:
        return
    if corner is None:
        return
    if not (corner.start_m - 50.0 <= impact.start_m <= corner.end_m + 50.0):
        return                       # the impact was not in this corner: do not borrow its name
    impact.corner = corner.name
    impact.corner_apex_m = float(corner.apex_m)


def _runs(mask: np.ndarray, t: np.ndarray, *, min_s: float = 0.10) -> list[tuple[int, int]]:
    """Index runs of `mask` at least `min_s` long — a run shorter than that is not a speed change."""
    index = np.flatnonzero(np.asarray(mask, bool))
    if index.size == 0:
        return []
    runs = []
    start = prev = int(index[0])
    for i in index[1:]:
        i = int(i)
        if i - prev > 3:
            runs.append((start, prev))
            start = i
        prev = i
    runs.append((start, prev))
    return [(a, b) for a, b in runs if b >= a and t[b] - t[a] >= min_s]


def _finite(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _min_finite(values: np.ndarray) -> float | None:
    values = values[np.isfinite(values)]
    return float(np.min(values)) if values.size else None


def _max_abs(values: np.ndarray) -> float | None:
    values = values[np.isfinite(values)]
    return float(values[np.argmax(np.abs(values))]) if values.size else None


# --------------------------------------------------------------------------------------------------
# Entry points used by analysis/mistakes.py, analysis/report.py and laps/classify.py
# --------------------------------------------------------------------------------------------------


def detect_crash(lap: Lap, reference: Lap | None = None, *,
                 track_length_m: float = 0.0,
                 corner_names=None) -> tuple[list[Flag], list[Impact], list[str]]:
    """Crash flags for one lap, the impacts behind them, and what could not be measured."""
    impacts, unsupported = find_impacts(lap, reference, track_length_m=track_length_m,
                                        corner_names=corner_names)
    return [impact.to_flag() for impact in impacts], impacts, unsupported


def crash_reason(lap: Lap, reference: Lap | None = None, *,
                 track_length_m: float = 0.0) -> str | None:
    """`"crashed"` when this lap contains an impact, for `laps/classify.py`'s reason vocabulary.

    Kept separate from `detect_crash` so a caller can ask the question without building flags.
    """
    impacts, _ = find_impacts(lap, reference, track_length_m=track_length_m)
    return CRASH_REASON if impacts else None


def namer_for(lap_path: str | Path):
    """The `analysis.names` table for the session a lap file belongs to, or None.

    Reads `session.json` next to `laps/` for `(game, track, layout)`; returns the table, which is
    what `_name_corner` needs. Any failure returns None — a missing name is not a failed analysis.
    """
    try:
        from analysis.names import namer                 # local: names is optional in a build
        from core.session import read_json
    except ImportError:
        return None
    path = Path(lap_path).resolve()
    folder = path.parent.parent if path.parent.name == "laps" else path.parent
    try:
        meta = read_json(folder / "session.json")
    except (OSError, ValueError):
        return None
    try:
        return namer(meta.get("game"), meta.get("track"), meta.get("layout"),
                     length_hint_m=meta.get("track_length_m") or None).table
    except Exception:
        return None


def _print(impacts: Sequence[Impact]) -> None:
    for impact in impacts:
        print(f"[{impact.confidence}] crash {impact.start_m:.1f}-{impact.end_m:.1f} m "
              f"(peak {impact.distance_m:.1f} m, {impact.peak_decel_g:.2f} g)")
        print(f"          {impact.sentence}")
        for line in impact.evidence_note:
            print(f"          - {line}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Find and explain an impact in one recorded lap.")
    parser.add_argument("lap", help="laps/lap_NNN.csv of the lap to explain")
    parser.add_argument("reference", nargs="?", help="laps/lap_NNN.csv of the reference lap")
    parser.add_argument("--track-length", type=float, default=0.0)
    parser.add_argument("--no-names", action="store_true", help="do not look up corner names")
    args = parser.parse_args(argv)
    lap = load_lap(args.lap)
    reference = load_lap(args.reference) if args.reference else None
    names = None if args.no_names else namer_for(args.lap)
    impacts, unsupported = find_impacts(lap, reference, track_length_m=args.track_length,
                                        corner_names=names)
    if not impacts:
        print(f"lap {lap.number}: no impact")
    _print(impacts)
    for line in unsupported:
        print(f"  [skip] {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
