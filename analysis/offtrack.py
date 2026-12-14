"""Off-track moments the game tolerated, as coaching findings (C7, second half).

What the problem is
-------------------
AMS2 records the surface material under each wheel every frame (`terrain_fl…rr`, optional
columns after the 42 canonical ones, CONTRACT Appendix C). It does **not** invalidate a lap for
leaving the road: on the 2026-11-29 16:03 drive the car spent 1 338 wheel-samples on grass,
1 361 on run-off and 45 on gravel and `lap_valid` stayed 1 through all of it. So the *only* place
those moments can appear is a coaching finding, and until now they appeared nowhere: the
`line_offset` detector in `analysis/mistakes.py` reports an off-circuit line only when the driven
path is also more than 3 m outside the clean lap's corridor, and it never names the surface.

This module answers, for every lap of a session, valid or not: *where did a wheel leave the
racing surface, on what material, for how long, with how many wheels, and what did it cost?*

Measured on the two real drives (2026-11-29, AMS2, Nordschleife 24 h, Formula HiTech Gen1 Mod3),
which is what every threshold below is set from:

* 16:03 drive `lap_013` — the worst lap of the drive: four wheels on the grass 24 904 → 24 955 m
  (2.13 s at 128 km/h) out of the GP loop, then a two-wheel trip over the paved run-off
  25 068 → 25 091 m, then two wheels on the grass again 25 190 → 25 212 m at 33 km/h. The rig
  counts 212 rows with two or more wheels off the road on that lap; this module counts 214 and
  finds them as three excursions, not one lump.
* The same drive, every lap: four wheels on the **pit lane** 299 → 316 m while the car leaves the
  pit box (the box is at 297.6 m, `laps/classify.py`), at 27–66 km/h. That is not an excursion —
  the pit lane is surfaced with the run-off material — and flagging it on nine laps would drown
  the two facts worth reading. It is reported as `pit lane`, ranked nowhere.
* 11:34 drive, the clean reference: two wheel-samples of grass in a whole 482 s lap; the worst it
  produces is one wheel on the grass for 0.40 s at 211 km/h (lap 1, 19 836 m) and one wheel on
  the grasscrete for 0.25 s (lap 2, 5 538 m). Nearly silent, as it should be.

The rule, and why it does not fire on kerbs
-------------------------------------------
A wheel is **off** when its terrain code is one of the loose or illegal surfaces —
`7 GRASS, 8 GRAVEL, 26 GRASSCRETE, 46 RUNOFF_ROAD, 47 ILLEGAL_STRIP, 49 PAINT_CONCRETE_ILLEGAL`.
Rumble strips (`10 RUMBLE_STRIPS`, `40/41 B1/B2RUMBLES`), drains (`11`) and bumpy road (`3`) are
part of the racing surface for this purpose: a car that touches a kerb has not left the circuit,
and the rig's own complaint is exactly that kerbs used to be called grass. Codes outside the
known table are treated as unknown, not as off-road, and named in `unsupported`.

Nothing here is a track or car constant: the only geometry is the pit-lane window, which
`laps/classify.py` already defines (a fraction of the lap at either end of the line, entered at
pit-lane speed), and the two numbers are read from there so the page cannot disagree with the
classifier about where the pit lane is.

Integration (CONTRACT §2 R2: additive) — a few lines in `analysis/report.py`:

    import analysis.offtrack
    report = analysis.offtrack.analyse(lap, reference_lap, track_length_m=length)
    entry["flags"] += [{**flag.to_dict(), "message": flag.cause} for flag in report.flags]
    entry["off_track"] = report.to_dict()

`report.flags` are `analysis.mistakes.Flag` objects, so they rank with every other finding by the
time they cost (`analysis/report.rank_flags`). The finding's `kind` is **`off_track`**, a new kind
in CONTRACT §7's vocabulary — that list is frozen ("extended only by a contract bump"), so `§7` and
`core/contract.py`'s `FINDING_KINDS` each need the one word `off_track` added, with a §14 version
bump, and that is a contract change, not this file's. It cannot be filed as `line_offset`: E4's
rule is that a `line_offset` is shown *only when it costs time*, and a moment like "two wheels on
the grass at 211 km/h" is an incident whose proof is the surface channel, not a time difference —
exactly why `lock_up` and `wheelspin` are kinds of their own. `evidence["event"]` and
`evidence["message_key"]` are also `"off_track"` so a page can find them either way.

Stdlib + numpy only, no I/O in the analysis path: callable on a fixture with no game, no network
and no GUI (CONTRACT §13 D6). Run it on a recorded folder with

    python3 -m analysis.offtrack <session folder>
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from analysis.mistakes import Flag, Lap

__all__ = [
    "TERRAIN_NAMES",
    "OFF_SURFACE",
    "PAVED_OFF",
    "SURFACE_WORDS",
    "WHEELS",
    "MESSAGE_KEY",
    "OffTrackThresholds",
    "Excursion",
    "OffTrackReport",
    "analyse",
    "excursion_flags",
    "find_excursions",
    "surface_name",
]

WHEELS = ("fl", "fr", "rl", "rr")
WHEEL_COLUMNS = tuple(f"terrain_{wheel}" for wheel in WHEELS)

#: eTerrainType (AMS2 `SharedMemory.h`, type #11, 0..50). Named where the rig has a code; a code
#: outside this table is reported as `surface N`, never guessed at.
TERRAIN_NAMES: dict[int, str] = {
    0: "road",
    1: "road",          # 1 and 2 are the other tarmac variants AMS2 uses for the racing surface
    2: "road",
    3: "bumpy road",
    4: "curb",
    5: "curb",
    6: "curb",
    7: "grass",
    8: "gravel",
    9: "bumpy road",
    10: "rumble strip",
    11: "drain",
    12: "concrete",
    26: "grasscrete",
    40: "rumble strip",
    41: "rumble strip",
    46: "run-off road",
    47: "illegal strip",
    49: "illegal paint",
}

#: Surfaces a wheel can be on without being on the racing surface. Kerbs (10, 40, 41), drains (11)
#: and bumpy road (3) are deliberately absent: touching them is driving, not leaving the circuit.
OFF_SURFACE: frozenset[int] = frozenset({7, 8, 26, 46, 47, 49})
#: ...of which these are paved, which is what makes a pit-lane excursion look like one.
PAVED_OFF: frozenset[int] = frozenset({46, 47, 49})

#: How each surface is said in a sentence ("on ...").
SURFACE_WORDS: dict[int, str] = {
    7: "the grass",
    8: "the gravel",
    26: "the grasscrete",
    46: "the paved run-off",
    47: "the illegal strip",
    49: "the illegal paint",
}

#: §7's `kind` vocabulary is frozen and this module needs the word `off_track` added to it (see the
#: docstring). `MESSAGE_KEY` is the coach's phrase-book key for the same event.
KIND = "off_track"
MESSAGE_KEY = "off_track"


def surface_name(code: int | float | None) -> str:
    """A human name for one terrain code; unknown codes stay numbers."""
    if code is None:
        return "unknown surface"
    try:
        value = int(code)
    except (TypeError, ValueError):
        return "unknown surface"
    return TERRAIN_NAMES.get(value, f"surface {value}")


# --------------------------------------------------------------------------------------------------
# Thresholds — each one is the measurement that fixed it
# --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class OffTrackThresholds:
    """How long a wheel has to be off before it is a sentence, and where the pit lane is.

    `join_s` 0.25 s: the terrain channel toggles between a rumble and the run-off on a wheel that
    is running along the paint, so two off-runs separated by less than a quarter second are the
    same excursion. Measured: without it, `lap_013`'s 2.13 s grass moment splits into fragments at
    24 904–24 955 m; with it, the three excursions the driver remembers.

    `min_s_pair` 0.10 s / `min_s_single` 0.20 s: at the 11:34 drive's 43.68 Hz that is 4 and 9
    rows. Below that the channel is showing a boundary pixel while a wheel crosses a seam, and the
    cleanest lap in either drive still has a couple of such rows.

    `min_rows` 3: a single row is a channel glitch, not a wheel on the grass (CONTRACT §13 D5).

    The pit-lane numbers are `laps/classify.py`'s own (`pit_window_fraction` 0.05 of the lap at
    either end of the line, `pit_speed_kmh` 80); they are copied here rather than imported at
    module scope so this module stays importable when the classifier is not in the build, and are
    read from it when it is available — see `_pit_thresholds`.
    """

    join_s: float = 0.25
    min_rows: int = 3
    min_s_pair: float = 0.10
    min_s_single: float = 0.20
    pit_window_fraction: float = 0.05
    pit_speed_kmh: float = 80.0
    #: how close to the lap's own first or last row a paved, slow excursion has to be to be the
    #: pit lane. The lap boundary is drawn where the car crosses the line, and the pit lane is the
    #: stretch on the other side of that boundary: on the 16:03 drive the box is 297.6 m past the
    #: line and the car drives out over the run-off surface from 299.6 to 316 m, 2 m from the lap's
    #: first row, while the pit entry is 133 m before the line (the last 17 m of the lap). 60 m
    #: covers both and still keeps the last corner's own run-off (25 068 → 25 091 m on `lap_013`,
    #: 298 m from the boundary) a reported excursion — which is what it is.
    pit_edge_band_m: float = 60.0
    #: a stretch shorter than this covers too few metres for the reference's interpolated time to
    #: mean anything (5 m at 150 km/h is 0.12 s, the distance channel's own resolution)
    min_cost_span_m: float = 5.0


def _pit_thresholds() -> tuple[float, float]:
    """`(pit window fraction, pit speed)` from `laps.classify` when it is installed."""
    try:
        from laps.classify import Thresholds as ClassifyThresholds

        defaults = ClassifyThresholds()
        return float(defaults.pit_window_fraction), float(defaults.pit_speed_kmh)
    except Exception:                                  # no classifier in this build: the same numbers
        fallback = OffTrackThresholds()
        return fallback.pit_window_fraction, fallback.pit_speed_kmh


# --------------------------------------------------------------------------------------------------
# The event
# --------------------------------------------------------------------------------------------------


@dataclass
class Excursion:
    """One stretch with at least one wheel off the racing surface."""

    lap_number: int
    start_m: float
    end_m: float
    start_s: float
    end_s: float
    rows: int
    wheels_max: int
    wheels_mostly: tuple[str, ...]
    wheels_ever: tuple[str, ...]
    surface: str
    surface_code: int | None
    surface_codes: str
    speed_kmh: float
    speed_entry_kmh: float
    speed_exit_kmh: float
    cost_s: float | None
    confidence: str
    pit: bool
    sentence: str
    metrics: dict[str, Any] = field(default_factory=dict)

    @property
    def duration_s(self) -> float:
        return round(self.end_s - self.start_s, 3)

    @property
    def distance_m(self) -> float:
        return self.start_m

    @property
    def span_m(self) -> float:
        return round(self.end_m - self.start_m, 1)

    def to_dict(self) -> dict[str, Any]:
        return {
            "lap": self.lap_number,
            "start_m": round(self.start_m, 1),
            "end_m": round(self.end_m, 1),
            "span_m": self.span_m,
            "start_s": round(self.start_s, 3),
            "duration_s": self.duration_s,
            "rows": self.rows,
            "wheels_max": self.wheels_max,
            "wheels_mostly": list(self.wheels_mostly),
            "wheels_ever": list(self.wheels_ever),
            "surface": self.surface,
            "surface_code": self.surface_code,
            "surface_codes": self.surface_codes,
            "speed_kmh": round(self.speed_kmh, 1),
            "speed_entry_kmh": round(self.speed_entry_kmh, 1),
            "speed_exit_kmh": round(self.speed_exit_kmh, 1),
            "cost_s": None if self.cost_s is None else round(self.cost_s, 3),
            "confidence": self.confidence,
            "pit": self.pit,
            "sentence": self.sentence,
            "metrics": dict(self.metrics),
        }

    def flag(self) -> Flag:
        """The same event as an `analysis.mistakes.Flag`, so it ranks with every other finding."""
        return Flag(
            kind=KIND,
            start_m=self.start_m,
            end_m=self.end_m,
            duration_s=self.duration_s,
            confidence=self.confidence,
            cause=self.sentence,
            evidence={
                "event": MESSAGE_KEY,
                "message_key": MESSAGE_KEY,
                "surface": self.surface,
                "surface_code": self.surface_code,
                "surface_codes": self.surface_codes,
                "wheels_off": self.wheels_max,
                "rows": self.rows,
                "speed_kmh": round(self.speed_kmh, 1),
                "cost_s": None if self.cost_s is None else round(self.cost_s, 3),
            },
            cost_s=self.cost_s,
        )


@dataclass
class OffTrackReport:
    lap_number: int
    excursions: list[Excursion]
    pit_lane: list[Excursion]
    unsupported: list[str]
    summary: list[str]

    @property
    def flags(self) -> list[Flag]:
        return [excursion.flag() for excursion in self.excursions]

    @property
    def wheel_samples(self) -> int:
        """Wheel-samples off the road — the unit the rig counts C7 in (1 338 grass, 1 361 run-off)."""
        return sum(int(excursion.metrics.get("wheel_samples_off", 0))
                   for excursion in list(self.excursions) + list(self.pit_lane))

    def to_dict(self) -> dict[str, Any]:
        return {
            "lap": self.lap_number,
            "wheel_samples": self.wheel_samples,
            "excursions": [excursion.to_dict() for excursion in self.excursions],
            "pit_lane": [excursion.to_dict() for excursion in self.pit_lane],
            "unsupported": list(self.unsupported),
            "summary": list(self.summary),
        }


# --------------------------------------------------------------------------------------------------
# Reading the channels
# --------------------------------------------------------------------------------------------------


def _terrain(lap: Lap) -> np.ndarray | None:
    """The four terrain channels as an (n, 4) array with NaN where a row has no value, or None."""
    if not any(lap.has(column) for column in WHEEL_COLUMNS):
        return None
    matrix = np.full((lap.n, len(WHEEL_COLUMNS)), np.nan)
    for j, column in enumerate(WHEEL_COLUMNS):
        if lap.has(column):
            matrix[:, j] = lap.get(column)
    return matrix


def _runs(mask: np.ndarray, t: np.ndarray, join_s: float) -> list[tuple[int, int]]:
    """Inclusive index runs where `mask` holds, joining runs closer together than `join_s`."""
    idx = np.flatnonzero(np.asarray(mask, bool))
    if idx.size == 0:
        return []
    runs: list[tuple[int, int]] = []
    start = previous = int(idx[0])
    for i in idx[1:]:
        i = int(i)
        if t[i] - t[previous] > join_s:
            runs.append((start, previous))
            start = i
        previous = i
    runs.append((start, previous))
    return runs


class _ReferenceTime:
    """Time as a function of distance on the reference lap, for what a stretch cost.

    Rows where the car is stationary are dropped: a lap that starts in the pit box has two
    different times at 297.6 m, and the moving one is the racing line (`analysis/mistakes.py`
    does the same for the same reason).
    """

    def __init__(self, lap: Lap | None) -> None:
        self.d = np.empty(0)
        self.t = np.empty(0)
        if lap is None:
            return
        speed = lap.get("speed_kmh") if lap.has("speed_kmh") else np.zeros(lap.n)
        keep = np.isfinite(lap.d) & np.isfinite(lap.t) & (np.nan_to_num(speed, nan=0.0) > 5.0)
        if int(keep.sum()) < 10:
            keep = np.isfinite(lap.d) & np.isfinite(lap.t)
        dd, tt = lap.d[keep], lap.t[keep]
        if dd.size < 2:
            return
        order = np.argsort(dd, kind="stable")
        dd, tt = dd[order], tt[order]
        unique, index = np.unique(dd, return_index=True)
        self.d, self.t = unique, tt[index]

    def span_s(self, start_m: float, end_m: float) -> float | None:
        if self.d.size < 2 or not (self.d[0] <= start_m < end_m <= self.d[-1]):
            return None
        return float(np.interp(end_m, self.d, self.t) - np.interp(start_m, self.d, self.t))


def _track_length(lap: Lap, track_length_m: float | None) -> float:
    """The lap length: the session's when it has one, else the furthest distance this lap reached.

    The 11:34 drive's `session.json` says `track_length_m: 0.0` (the field was not available when
    it was written) while its laps end at 25 389 m, so a session-level length cannot be required
    for the pit-lane test to work.
    """
    if track_length_m and track_length_m > 1000.0:
        return float(track_length_m)
    finite = lap.d[np.isfinite(lap.d)]
    return float(finite.max()) if finite.size else 0.0


def _in_pit_window(distance: float, length: float, fraction: float) -> bool:
    if length <= 0:
        return False
    window = fraction * length
    return 0.0 <= distance <= window or distance >= length - window


def _touches_edge(start_m: float, end_m: float, first_m: float, last_m: float,
                  band: float) -> str | None:
    """`"start"`, `"end"` or None: is this stretch adjacent to where the lap file begins or ends?"""
    if not np.isfinite(first_m) or not np.isfinite(last_m):
        return None
    if start_m - first_m <= band:
        return "start"
    if last_m - end_m <= band:
        return "end"
    return None


def _fast_from_start(lap: Lap, pit_speed_kmh: float) -> float:
    """The last distance the car covers before it first reaches racing speed.

    `inf` when the lap never gets above pit-lane speed. This is the measured version of "the car
    has been on the pit lane since it entered this lap": on the 16:03 drive `lap_006` starts at
    −1 m in the pit lane, stops in the box at 297.6 m and drives out over the run-off to 317 m
    without ever passing 80 km/h, so every paved stretch up to 317 m is the pit lane — and the same
    lap's 2 932 → 2 980 m run-off at 134 km/h is not, because by then it is at racing speed.
    """
    if not lap.has("speed_kmh"):
        return float("inf")
    speed = lap.get("speed_kmh")
    for i in range(lap.n):
        value = speed[i]
        if np.isfinite(value) and value > pit_speed_kmh:
            previous = i - 1
            if previous >= 0 and np.isfinite(lap.d[previous]):
                return float(lap.d[previous])
            return float("-inf")
    return float("inf")


def _stops(lap: Lap, *, speed_kmh: float = 5.0, min_s: float = 2.0) -> list[tuple[float, float]]:
    """Stretches where the car stood still: a pit box, a red flag, or something broken."""
    if not lap.has("speed_kmh"):
        return []
    speed = lap.get("speed_kmh")
    slow = np.isfinite(speed) & (speed <= speed_kmh)
    out: list[tuple[float, float]] = []
    for a, b in _runs(slow, lap.t, 1.0):
        if lap.t[b] - lap.t[a] < min_s:
            continue
        if not (np.isfinite(lap.d[a]) and np.isfinite(lap.d[b])):
            continue
        out.append((float(min(lap.d[a], lap.d[b])), float(max(lap.d[a], lap.d[b]))))
    return out


_WHEEL_NAMES = {"fl": "left front", "fr": "right front", "rl": "left rear", "rr": "right rear"}


def _wheel_word(count: int, wheels: Sequence[str]) -> str:
    """`four wheels`, `three wheels`, `the two right wheels`, `the left front wheel`."""
    if count >= 4:
        return "four wheels"
    if count == 3:
        return "three wheels"
    if count == 2:
        chosen = set(wheels)
        if chosen == {"fl", "fr"}:
            return "both front wheels"
        if chosen == {"rl", "rr"}:
            return "both rear wheels"
        if chosen == {"fl", "rl"}:
            return "the two left wheels"
        if chosen == {"fr", "rr"}:
            return "the two right wheels"
        return "two wheels"
    if count == 1 and wheels:
        return f"the {_WHEEL_NAMES.get(wheels[0], wheels[0])} wheel"
    return f"{count} wheels"


def _seconds_word(seconds: float) -> str:
    return f"{seconds:.2f} s" if seconds < 10.0 else f"{seconds:.1f} s"


def _sentence(excursion: Excursion, cost_note: str) -> str:
    """The driver's line, one sentence, in the shape the Kallenhard example uses.

    `cost_note` is the phrase that says what it cost, built where the reason a cost is missing is
    still known (no reference lap / the reference itself / too short a stretch / the reference never
    covered these metres).
    """
    where = (f"from {excursion.start_m:.0f} to {excursion.end_m:.0f} m"
             if excursion.span_m >= 1.0 else f"at {excursion.start_m:.0f} m")
    wheels = _wheel_word(excursion.wheels_max, excursion.wheels_mostly or excursion.wheels_ever)
    speed = excursion.speed_kmh
    text = f"{wheels[0].upper()}{wheels[1:]} on {excursion.surface} {where} " \
           f"for {_seconds_word(excursion.duration_s)}"
    if excursion.duration_s > 0.5 and np.isfinite(speed):
        text += f" at up to {speed:.0f} km/h"
    text += cost_note
    if excursion.confidence == "low":
        text += " — a brush of the surface, not a moment"
    if excursion.pit:
        text = "In the pit lane: " + text[0].lower() + text[1:]
    return text


# --------------------------------------------------------------------------------------------------
# Detection
# --------------------------------------------------------------------------------------------------


def find_excursions(
    lap: Lap,
    reference: Lap | None = None,
    *,
    track_length_m: float | None = None,
    thresholds: OffTrackThresholds | None = None,
) -> OffTrackReport:
    """Every stretch of this lap with a wheel off the racing surface, pit lane separated out.

    `reference` is the lap the cost is measured against — the same lap the corner table uses. Its
    absence never suppresses an excursion: it only removes the `cost_s` figure, because a wheel on
    the grass is an incident whose proof is the surface channel, not a time difference.
    """
    limits = thresholds or OffTrackThresholds()
    pit_fraction, pit_speed = _pit_thresholds()
    unsupported: list[str] = []
    summary: list[str] = []

    matrix = _terrain(lap)
    if matrix is None:
        return OffTrackReport(
            lap_number=lap.number, excursions=[], pit_lane=[],
            unsupported=["off_track: the lap file carries no terrain_fl…rr column "
                         "(CONTRACT Appendix C) — the surface under each wheel was not recorded"],
            summary=[])

    known = np.zeros(matrix.shape, bool)
    for code in TERRAIN_NAMES:
        known |= (matrix == code)
    unknown_codes = sorted({int(value) for value in matrix[np.isfinite(matrix) & ~known]})
    if unknown_codes:
        unsupported.append(
            "off_track: terrain code(s) " + ", ".join(str(code) for code in unknown_codes)
            + " are not in the AMS2 table this module knows; they are reported as `surface N` and "
              "not counted as off-road")

    is_off = np.zeros(matrix.shape, bool)
    for code in OFF_SURFACE:
        is_off |= (matrix == code)
    wheels_off = is_off.sum(axis=1)
    if not bool((wheels_off > 0).any()):
        summary.append("no wheel left the racing surface on this lap")
        return OffTrackReport(lap_number=lap.number, excursions=[], pit_lane=[],
                              unsupported=unsupported, summary=summary)

    length = _track_length(lap, track_length_m)
    ref = _ReferenceTime(reference) if reference is not None and reference is not lap else None
    reference_number = reference.number if ref is not None else None
    reference_is_self = reference is lap
    first_m = float(lap.d[0]) if lap.n else float("nan")
    last_m = float(lap.d[lap.n - 1]) if lap.n else float("nan")
    racing_from_m = _fast_from_start(lap, pit_speed)
    stops = [stop for stop in _stops(lap)
             if _in_pit_window(stop[0], length, pit_fraction)
             or _in_pit_window(stop[1], length, pit_fraction)]

    excursions: list[Excursion] = []
    pit_lane: list[Excursion] = []
    dropped = 0
    for a, b in _runs(wheels_off > 0, lap.t, limits.join_s):
        rows = b - a + 1
        duration = float(lap.t[b] - lap.t[a])
        peak = int(wheels_off[a:b + 1].max())
        if rows < limits.min_rows:
            dropped += 1
            continue
        if peak >= 2 and duration < limits.min_s_pair:
            dropped += 1
            continue
        if peak < 2 and duration < limits.min_s_single:
            dropped += 1
            continue

        start_m, end_m = float(lap.d[a]), float(lap.d[b])
        if not np.isfinite(start_m) or not np.isfinite(end_m) or end_m < start_m:
            dropped += 1
            unsupported.append(
                f"off_track: a stretch at row {a} of lap {lap.number} has no usable distance "
                f"({start_m} → {end_m} m, a restart inside it) and is not reported")
            continue

        # which wheels, and on what
        block = is_off[a:b + 1]
        rows_here = block.shape[0]
        wheel_counts = block.sum(axis=0)
        wheels_mostly = tuple(WHEELS[j] for j in range(4) if wheel_counts[j] > rows_here / 2)
        wheels_ever = tuple(WHEELS[j] for j in range(4) if wheel_counts[j] > 0)
        counted: dict[int, int] = {}
        for value in matrix[a:b + 1][block]:
            if np.isfinite(value):
                counted[int(value)] = counted.get(int(value), 0) + 1
        primary = max(counted, key=lambda code: (counted[code], code)) if counted else None
        surface = SURFACE_WORDS.get(primary) if primary in SURFACE_WORDS else surface_name(primary)
        at_peak = int(np.argmax(wheels_off[a:b + 1]))
        codes_at_peak = "/".join(
            str(int(matrix[a + at_peak, j])) for j in range(4) if np.isfinite(matrix[a + at_peak, j]))

        speed = lap.get("speed_kmh") if lap.has("speed_kmh") else np.full(lap.n, np.nan)
        speed_here = speed[a:b + 1]
        peak_speed = float(np.nanmax(speed_here)) if np.isfinite(speed_here).any() else float("nan")

        # what it cost, measured between the same two distances on the reference lap
        cost: float | None = None
        if ref is not None and duration > 0 and end_m - start_m >= limits.min_cost_span_m:
            ref_span = ref.span_s(start_m, end_m)
            if ref_span is not None:
                cost = duration - ref_span

        edge = _touches_edge(start_m, end_m, first_m, last_m, limits.pit_edge_band_m)
        in_window = (_in_pit_window(start_m, length, pit_fraction)
                     or _in_pit_window(end_m, length, pit_fraction))
        # The pit lane, from three measured facts rather than a distance band: the car is on the
        # run-off as it crosses the line, or it has not reached racing speed since it entered the
        # lap, or it has just come out of a pit box inside the window. A paved run-off at pit speed
        # that satisfies none of them is a corner the driver ran wide at (lap_013, 25 068 m).
        touches_end = (np.isfinite(last_m) and -limits.pit_edge_band_m
                       <= last_m - end_m <= limits.pit_edge_band_m)
        from_boundary = start_m <= racing_from_m
        near_stop = any(lo - limits.pit_edge_band_m <= start_m
                        and end_m <= hi + limits.pit_edge_band_m for lo, hi in stops)
        pit = (primary is not None and primary in PAVED_OFF
               and in_window
               and np.isfinite(peak_speed) and peak_speed <= pit_speed
               and (touches_end or from_boundary or near_stop))
        pit_reason = None
        if pit:
            cost = None                    # the time there is the stop's, not the surface's
            pit_reason = ("on the run-off as it crossed the line" if touches_end else
                          "not at racing speed since the lap began" if from_boundary else
                          "just left a pit box")

        if peak >= 3 or (peak >= 2 and duration >= 0.30):
            confidence = "high"
        elif peak >= 2 or duration >= 0.50:
            confidence = "medium"
        else:
            confidence = "low"

        # the cost phrase, built here because only here is it known *why* a cost can be missing
        if cost is not None:
            if cost > 0.005:
                cost_note = f", costing {cost:+.2f} s against lap {reference_number}"
            elif cost < -0.005:
                cost_note = (f", gaining {-cost:.2f} s against lap {reference_number} "
                             f"(the reference was slower there)")
            else:
                cost_note = f", level with lap {reference_number} over that stretch"
        elif pit:
            cost_note = ""
        elif reference_is_self:
            cost_note = " (this is the reference lap: no cost against itself)"
        elif ref is None:
            cost_note = " (no reference lap to compare with)"
        elif end_m - start_m < limits.min_cost_span_m:
            cost_note = " (too short a stretch to time against the reference)"
        else:
            cost_note = f" (lap {reference_number} cannot be compared over that stretch)"

        excursion = Excursion(
            lap_number=lap.number, start_m=start_m, end_m=end_m,
            start_s=float(lap.t[a]), end_s=float(lap.t[b]), rows=rows,
            wheels_max=peak, wheels_mostly=wheels_mostly, wheels_ever=wheels_ever,
            surface=surface, surface_code=primary, surface_codes=codes_at_peak,
            speed_kmh=peak_speed,
            speed_entry_kmh=float(speed[a]) if np.isfinite(speed[a]) else float("nan"),
            speed_exit_kmh=float(speed[b]) if np.isfinite(speed[b]) else float("nan"),
            cost_s=cost, confidence=confidence, pit=pit, sentence="",
            metrics={
                "wheel_samples_off": int(block.sum()),
                "rows": rows,
                "edge": edge,
                "pit_reason": pit_reason,
                "surface_wheel_samples": {surface_name(code): count
                                          for code, count in sorted(counted.items())},
            },
        )
        excursion.sentence = _sentence(excursion, cost_note)
        (pit_lane if pit else excursions).append(excursion)

    excursions.sort(key=lambda item: item.start_m)
    pit_lane.sort(key=lambda item: item.start_m)

    if pit_lane:
        summary.append(
            f"{len(pit_lane)} stretch(es) in the pit lane, not counted as excursions: "
            + "; ".join(f"{item.start_m:.0f}–{item.end_m:.0f} m on {item.surface}"
                        for item in pit_lane))
    if excursions:
        worst = max(excursions,
                    key=lambda item: (item.cost_s if item.cost_s is not None else -1e9,
                                      item.metrics.get("wheel_samples_off", 0)))
        summary.append(f"{len(excursions)} off-track moment(s); the costliest is "
                       f"{worst.start_m:.0f} m on {worst.surface}")
    if dropped:
        summary.append(f"{dropped} single-row or sub-threshold touch(es) not reported")
    return OffTrackReport(lap_number=lap.number, excursions=excursions, pit_lane=pit_lane,
                          unsupported=unsupported, summary=summary)


def excursion_flags(
    lap: Lap,
    reference: Lap | None = None,
    *,
    track_length_m: float | None = None,
    thresholds: OffTrackThresholds | None = None,
) -> list[Flag]:
    """Just the `Flag`s, for a caller that already has the lap objects."""
    return find_excursions(lap, reference, track_length_m=track_length_m,
                           thresholds=thresholds).flags


#: `analyse` is the name the report calls; it is `find_excursions` under the verb the page reads.
analyse = find_excursions


# --------------------------------------------------------------------------------------------------
# Command line — the acceptance check, on a recorded folder
# --------------------------------------------------------------------------------------------------


def _main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="off-track moments in one recorded session")
    parser.add_argument("folder", help="a session folder (laps/lap_NNN.csv)")
    parser.add_argument("--reference", type=int, default=None, help="lap number to cost against")
    args = parser.parse_args(argv)

    from analysis.mistakes import load_lap
    from core.session import read_json

    folder = Path(args.folder)
    meta = read_json(folder / "session.json")
    length = float(meta.get("track_length_m") or 0.0)
    recorded = {int(lap.get("number") or 0): lap for lap in meta.get("laps") or []}
    from laps.columns import lap_files as _lap_files

    paths = _lap_files(folder / "laps")
    if not paths:
        print(f"{folder}: no lap files", file=sys.stderr)
        return 1
    laps = {}
    for path in paths:
        digits = "".join(char for char in path.stem if char.isdigit())
        number = int(digits) if digits else 0
        laps[number] = load_lap(path, number)
    reference_number = args.reference
    if reference_number is None:
        # the reference the corner table uses: the best valid timed lap that actually covers the
        # track. The 11:34 drive calls its 837 m in-lap "timed, valid" (a known defect of that
        # folder), and costing a whole session against 25 s of pit lane would be nonsense.
        spans = {number: float(np.nanmax(lap.d) - np.nanmin(lap.d)) if lap.n else 0.0
                 for number, lap in laps.items()}
        longest = max(spans.values()) if spans else 0.0
        timed = [(recorded[number].get("time_s") or 0.0, number) for number in laps
                 if (recorded.get(number) or {}).get("type") == "timed"
                 and (recorded.get(number) or {}).get("valid")
                 and spans.get(number, 0.0) >= 0.95 * longest]
        reference_number = min(timed)[1] if timed else None
    reference = laps.get(reference_number) if reference_number else None
    print(f"{folder.name}: reference lap {reference_number}, track length {length:.0f} m")
    for number in sorted(laps):
        report = find_excursions(laps[number], reference, track_length_m=length)
        row = recorded.get(number) or {}
        print(f"lap {number:03d} [{row.get('type')}, valid={row.get('valid')}] "
              f"{len(report.excursions)} excursion(s), {report.wheel_samples} wheel-samples off")
        for excursion in report.excursions:
            print(f"    · {excursion.sentence}")
        for excursion in report.pit_lane:
            print(f"    (pit) {excursion.sentence}")
        for note in report.unsupported:
            print(f"    ! {note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
