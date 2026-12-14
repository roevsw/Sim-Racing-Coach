"""Mistake and incident explanation for one recorded lap (D3).

What this module does
---------------------
Given one lap CSV (``laps/lap_NNN.csv``, CONTRACT §2) and, where a comparison is needed, a
reference lap, it returns a list of `Flag`s. Every flag names a distance interval, the channel
values that produced it, a one-sentence plain-English cause and a confidence. Nothing is guessed:
a detector either finds its evidence in the recorded channels or it does not run and says so in
``unsupported`` (CONTRACT §13 D2).

The detectors, and the measurement each one rests on
----------------------------------------------------
lock_up            one wheel's rotation implies a ground speed well below the car's. There is no
                   nameplate rolling radius in the data (CONTRACT §16 N8: `mTyreRPS` is rad/s while
                   its header says rev/s), so the radius is *measured* per wheel from this lap's own
                   free-rolling samples and the residual is dimensionless. A locked inner wheel in a
                   2 g corner is not a brake error — the unloaded wheel is dragged to a standstill by
                   residual brake torque, and this recording shows exactly that on the clean lap. So
                   a deficit is a lock-up **mistake** only when an axle locks as a pair, or when the
                   locked wheel is not the unloaded one.
wheelspin          a driven wheel overspeeds the car under throttle. Same pair rule: an inner driven
                   wheel spinning over a kerb is unloaded, not a traction failure.
oversteer          the car rotates more than its path does. The car's heading is integrated from
                   `yaw_rate_dps`; the path's heading is measured from `x_m`/`z_m`; the angle
                   between them over a 0.6 s window is the body slip angle — absolute, so it needs
                   no reference lap.
lost_and_recovered a slip angle past 25 deg that lasts, costs speed, and comes back.
understeer         the driver adds steering lock and the car rotates less than the reference lap did
                   at the same distance. Needs the reference: a corner radius is not in the data.
late_brake         the braking point is later than the reference lap's, measured as the distance at
                   which the pedal first passes 5 % in a matched braking zone.
line_offset        the driven line is outside the corridor the clean lap stayed in, in a corner, and
                   it costs time. Corroborated by the game's own surface channel when it changes.

Units and signs are as CONTRACT Appendix A / R3 / R4 fix them: `steering` negative left,
`yaw_rate_dps` positive left, `lat_g` positive left, x/z horizontal and y height.

Run it on a recording::

    python3 -m analysis.mistakes <lap.csv> [<reference lap.csv>]

`tests/test_mistakes.py` runs it on the 2026-11-29 Nordschleife recording.
"""

from __future__ import annotations

import argparse
import math
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Mapping, Sequence

import numpy as np

from core.csvio import read_csv
from laps.classify import lap_validity
from laps.split import PAUSE_MIN_GAP_S, PAUSE_SPEED_RATIO

# --------------------------------------------------------------------------------------------------
# Thresholds. Every number is either a physical fact or a measurement from the rig recording quoted
# beside it; none of them is a car or a track name.
# --------------------------------------------------------------------------------------------------

SMOOTH_S = 0.12          # channel noise lives above 10 Hz (lat_g alternates +-1.3 g on a straight at
                         # 293 km/h), so everything derived is smoothed over ~5 rows
MIN_SPEED_KMH = 20.0     # below this the wheel channels quantise and slip ratios are meaningless
SLIP_FREE = 0.12         # 12 % wheel-speed error: beyond any driving slip ratio (measured clean-lap
                         # |wheel residual| p99 is 2.0 % front and 6.7 % rear under power)
SLIP_LOCK_CONFIDENT = 0.25   # the clean lap itself drags its rear wheels 15.5 % below road speed at
                             # T1 while the brake builds (downshift + pedal), so a deficit below
                             # this is described but not called a lock-up
SLIP_LOCK_HIGH = 0.35
SLIP_SPIN_CONFIDENT = 0.20
SLIP_SPIN_HIGH = 0.25
PAIR_RATIO = 0.75        # a wheel within 75 % of the worst one counts as part of the same event
MIN_EVENT_S = 0.08       # 3.5 rows at 43.68 Hz; shorter than that is a channel glitch
STRAIGHT_YAW_DPS = 12.0  # 12 deg/s at 100 km/h is a 130 m radius: not a corner
BRAKE_LOCK = 0.15        # a locked wheel needs pedal pressure at that instant; engine braking does
                         # not, and this car's rears are dragged by a downshift before the pedal moves
SLIP_WINDOW_S = 0.6      # the window the slip angle is differenced over (see slip_angle)
SLIP_MARGIN = 3.0        # slip threshold = max(SLIP_FLOOR_DEG, SLIP_MARGIN * reference p99)
SLIP_FLOOR_DEG = 10.0
LOST_SLIP_DEG = 25.0
LOST_MIN_S = 0.30
LOST_SPEED_LOSS_KMH = 10.0
BRAKE_ON = 0.05          # pedal pressed: 5 % of travel
BRAKE_ZONE = 0.10
LATE_BRAKE_M = 8.0       # 8 m at 150 km/h is 0.19 s of braking; below that two laps differ by less
                         # than the distance channel's own quantisation
LINE_MARGIN_M = 3.0      # the slower lap's own p99 offset from the clean line is 2.75 m, so 3 m is
                         # the first distance outside the corridor the clean lap drove in
LINE_MAX_M = 25.0        # beyond this the paths are unrelated (pit lane, shortcut), not "wide"
LINE_MIN_S = 0.25
UNDERSTEER_LOCK = 0.06   # extra steering lock against the reference, on the 0..1 input scale
UNDERSTEER_YAW = 4.0     # ... with this much less yaw, deg/s
UNDERSTEER_MIN_S = 0.15

# CONTRACT §7 fixes the finding vocabulary and a new kind needs a contract bump, so a lost car is
# reported as the extreme of `oversteer` with evidence["event"] == "lost_and_recovered".
CONFIDENCE_ORDER = ("low", "medium", "high")
WHEELS = ("fl", "fr", "rl", "rr")


# --------------------------------------------------------------------------------------------------
# Data
# --------------------------------------------------------------------------------------------------


@dataclass
class Lap:
    """One lap as arrays, plus which channels the recording actually carries."""

    number: int
    t: np.ndarray
    d: np.ndarray
    ch: dict[str, np.ndarray]
    present: set[str]
    path: Path | None = None
    valid: bool | None = None
    time_s: float = 0.0

    @property
    def n(self) -> int:
        return len(self.t)

    def has(self, *names: str) -> bool:
        return all(name in self.present for name in names)

    def get(self, name: str) -> np.ndarray:
        return self.ch[name]


CHANNELS = (
    "lap_dist_m", "speed_kmh", "throttle", "brake", "clutch", "steering", "gear", "rpm", "max_rpm",
    "lat_g", "long_g", "yaw_rate_dps", "x_m", "y_m", "z_m",
    "wheel_rps_fl", "wheel_rps_fr", "wheel_rps_rl", "wheel_rps_rr",
    "terrain_fl", "terrain_fr", "terrain_rl", "terrain_rr",
    # damage channels: `analysis/crash.py` needs them, and they are in the lap file (they are
    # written after the 42 canonical columns, §2), so they cost one column read each and nothing
    # else. A source that does not record them leaves them empty and the crash detector says so.
    "aero_damage", "engine_damage",
    "brake_damage_fl", "brake_damage_fr", "brake_damage_rl", "brake_damage_rr",
    "suspension_damage_fl", "suspension_damage_fr", "suspension_damage_rl", "suspension_damage_rr",
)


def lap_from_rows(number: int, rows: Sequence[dict], *, path: Path | None = None) -> Lap:
    """Build a `Lap` from `core.csvio` rows: an empty cell stays NaN, never 0 (CONTRACT §3)."""
    def column(name: str) -> np.ndarray:
        return np.array([np.nan if r.get(name) is None else float(r[name]) for r in rows], float)

    ch: dict[str, np.ndarray] = {}
    present: set[str] = set()
    for name in CHANNELS:
        values = column(name)
        if np.isfinite(values).any():
            present.add(name)
        ch[name] = values
    t = column("t_s")
    d = column("lap_dist_m")
    valid_flag = column("lap_valid")
    return Lap(
        number=number,
        t=t,
        d=d,
        ch=ch,
        present=present,
        path=Path(path) if path else None,
        # F4: `nanmax(...) > 0` called a lap valid when its crossing row carried the previous
        # lap's 1 and every row that belongs to it said 0 — the same off-by-one, opposite sign.
        # The lap's own rows decide (`classify.lap_validity`), on raw rows and latched ones.
        valid=lap_validity(list(valid_flag)).valid,
        time_s=float(t[-1] - t[0]) if len(t) else 0.0,
    )


def lap_from_columns(number: int, store: "Any", *, path: Path | None = None) -> Lap:
    """The same `Lap` as `lap_from_rows`, from the lap's binary column store (design §3 A).

    Every channel is a float64 array with NaN where the cell was empty, `t`/`d` are the CSV's own
    numbers (`laps.columns` stores them losslessly), and `valid`/`time_s` are decided by the same two
    rules — `lap_validity` and `t[-1] - t[0]`. `test_lap_from_columns_is_the_csv_lap` builds both
    ways on every real lap of this machine and compares every array, so this is a second *reader* of
    one answer, not a second answer.
    """
    ch: dict[str, np.ndarray] = {name: store.float_array(name) for name in CHANNELS}
    present = {name for name, values in ch.items()
               if values.size and bool(np.isfinite(values).any())}
    t = store.float_array("t_s")
    d = store.float_array("lap_dist_m")
    return Lap(
        number=number,
        t=t,
        d=d,
        ch=ch,
        present=present,
        path=Path(path) if path else None,
        valid=lap_validity(store.values("lap_valid")).valid,
        time_s=float(t[-1] - t[0]) if len(t) else 0.0,
    )


#: LOCAL FIX L70 (rig 2026-12-11): **2 laps, not 32.** This cache is outside the app's byte budget
#: (`core.memory`), and a `Lap` is as big as its lap is long: 32 Nordschleife laps were 168 MB held
#: by the recording window for the rest of a drive after one Lines page (measured in a fresh process:
#: 631 MB in use, 360 MB with every byte cache emptied, 192 MB with this one emptied too). It earned
#: nothing for that: 0 hits in 46 reads during that Lines build, and a rebuild of 40 drives took
#: 104.0 / 99.1 s with 32 laps kept and 103.1 / 101.3 s with 2 (69 against 16 hits of 271 reads).
#: Two keeps what the comment below promises — a file asked twice in a row is read once.
@lru_cache(maxsize=2)
def _lap_cached(path: str, number: int, stamp: tuple[float, int]) -> "Lap":
    """One lap file, read once per (path, mtime, size) — the *Lap*, not its rows.

    The cache used to hold the parsed rows (`lru_cache(maxsize=16)` over `list[dict]`), which on the
    28-lap Monza drive is 16 laps of ~4 000 row dicts apiece, about 3.9 KB each: 250 MB of the
    build's peak, held for a report that had already turned those rows into the ten numpy arrays the
    detectors read (`analysis/mistakes.lap_from_rows`). A `Lap` is those arrays — 1.2 MB for the same
    lap — so the parse is still done once per file (`test_load_lap_reads_a_file_once`), the report is
    faster on the second lap that shares it, and the rows die as soon as the arrays exist. Nothing
    mutates a `Lap`: every detector only reads its channels.

    The file's mtime and size are part of the key, so a lap rewritten on disk is re-read. The read
    itself is `laps.columns` (design 2026-12-03 §3 A): a Nordschleife lap is 20 545 rows × 75
    columns of text, and the store hands the same columns over in about a hundredth of the time. A
    store that cannot be read falls back to the text, which is still exactly the answer above.
    """
    from laps import columns as lap_columns

    try:
        store = lap_columns.load(path)
    except (lap_columns.StoreError, OSError, EOFError):
        _columns, rows = read_csv(Path(path))
        return lap_from_rows(number, rows, path=Path(path))
    return lap_from_columns(number, store, path=Path(path))


def _stamp(path: Path) -> tuple[float, int]:
    try:
        stat = path.stat()
    except OSError:
        return (0.0, 0)
    return (stat.st_mtime, stat.st_size)


def load_lap(path: str | Path, number: int | None = None) -> Lap:
    """Read one lap CSV. Cached: the tests analyse the same four files many times."""
    path = Path(path)
    if number is None:
        digits = "".join(c for c in path.stem if c.isdigit())
        number = int(digits) if digits else 0
    return _lap_cached(str(path), number, _stamp(path))


@dataclass
class Flag:
    """One explained incident. `cause` is the sentence the driver reads."""

    kind: str
    start_m: float
    end_m: float
    duration_s: float
    confidence: str
    cause: str
    evidence: dict = field(default_factory=dict)
    cost_s: float | None = None
    #: G3: where it happened in the driver's terms, filled by `name_flags`. `where` is the corner
    #: name when the track is named (`analysis/names.py`) and the distance with its unit otherwise,
    #: so a page never has to build a place out of a number itself; `what` is the driver's verb
    #: ("ran wide"), and `sentence` is the two joined ("ran wide at Lesmo 1").
    corner: str | None = None
    where: str | None = None
    what: str | None = None
    sentence: str | None = None

    @property
    def distance_m(self) -> float:
        return round(self.start_m, 1)

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "distance_m": round(self.start_m, 1),
            "end_m": round(self.end_m, 1),
            "duration_s": round(self.duration_s, 3),
            "confidence": self.confidence,
            "cause": self.cause,
            "evidence": {
                k: (round(v, 4) if isinstance(v, float) else v) for k, v in self.evidence.items()
            },
            "cost_s": None if self.cost_s is None else round(self.cost_s, 3),
            "corner": self.corner,
            "where": self.where,
            "what": self.what,
            "sentence": self.sentence,
        }


@dataclass
class Pause:
    """A stretch where `t_s` advanced and the car did not move (CONTRACT §6 paused_seconds)."""

    start_m: float
    end_m: float
    gap_s: float
    covered_m: float
    speed_kmh: float

    def to_dict(self) -> dict:
        return {
            "start_m": round(self.start_m, 1),
            "end_m": round(self.end_m, 1),
            "gap_s": round(self.gap_s, 3),
            "covered_m": round(self.covered_m, 2),
            "speed_kmh": round(self.speed_kmh, 1),
        }


@dataclass
class MistakeReport:
    lap_number: int
    flags: list[Flag]
    pauses: list[Pause]
    unsupported: list[str]
    summary: list[str]
    #: `analysis.crash.Impact` objects — the whole event behind a `crash` flag, empty when there is
    #: none. Annotated loosely so this module does not import analysis.crash at module scope.
    crashes: list = field(default_factory=list)

    @property
    def high(self) -> list[Flag]:
        return [f for f in self.flags if f.confidence == "high"]

    def of_kind(self, kind: str) -> list[Flag]:
        return [f for f in self.flags if f.kind == kind]

    @property
    def crashed(self) -> bool:
        """The driver's word for the lap: `crashed` if any impact was found (D1, FIX-LIST item 7)."""
        return bool(self.crashes)

    def to_dict(self) -> dict:
        return {
            "lap": self.lap_number,
            "crashed": self.crashed,
            "crashes": [c.evidence() for c in self.crashes],
            "flags": [f.to_dict() for f in self.flags],
            "pauses": [p.to_dict() for p in self.pauses],
            "unsupported": list(self.unsupported),
            "summary": list(self.summary),
        }


# --------------------------------------------------------------------------------------------------
# Numeric helpers
# --------------------------------------------------------------------------------------------------


def _smooth(values: np.ndarray, t: np.ndarray, seconds: float = SMOOTH_S) -> np.ndarray:
    """Centred moving average whose window is a *time*, not a row count.

    `lat_g` alternates between +1.3 g and -1.2 g from one row to the next on a straight at
    293 km/h (measured: lap 3 at 23 200 m), so every derived quantity is smoothed; a window in
    seconds keeps the same physical width if the recorder's rate changes.
    """
    values = np.asarray(values, float)
    if values.size < 3 or seconds <= 0:
        return values
    steps = np.diff(t)
    steps = steps[np.isfinite(steps) & (steps > 0)]
    if steps.size == 0:
        return values
    k = max(1, int(round(seconds / float(np.median(steps)))))
    if k <= 1:
        return values
    if k % 2 == 0:
        k += 1
    half = k // 2
    finite = np.isfinite(values)
    padded = np.concatenate([np.full(half, values[0]), np.where(finite, values, 0.0), np.full(half, values[-1])])
    weights = np.concatenate([np.full(half, float(finite[0])), finite.astype(float), np.full(half, float(finite[-1]))])
    kernel = np.ones(k) / k
    total = np.convolve(padded, kernel, mode="valid")[: values.size]
    weight = np.convolve(weights, kernel, mode="valid")[: values.size]
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(weight > 0.1, total / np.maximum(weight, 1e-12), np.nan)


def _segments(mask: np.ndarray, t: np.ndarray, *, min_s: float, join_s: float = 0.15) -> list[tuple[int, int]]:
    """Inclusive index runs where `mask` holds, merging runs closer than `join_s`, dropping runs
    shorter than `min_s`."""
    idx = np.flatnonzero(np.asarray(mask, bool))
    if idx.size == 0:
        return []
    runs: list[tuple[int, int]] = []
    start = prev = int(idx[0])
    for i in idx[1:]:
        i = int(i)
        if t[i] - t[prev] > join_s:
            runs.append((start, prev))
            start = i
        prev = i
    runs.append((start, prev))
    return [(a, b) for a, b in runs if b - a >= 2 and t[b] - t[a] >= min_s]


def _index_runs(mask: np.ndarray, *, gap_rows: int = 3, min_rows: int = 4) -> list[tuple[int, int]]:
    """Index runs of `mask`, for arrays whose axis is distance rather than time.

    `_segments` measures its gaps in seconds because the lap arrays are time series; the line
    comparison runs over a 2 m distance grid, where every row would look like a gap.
    """
    idx = np.flatnonzero(np.asarray(mask, bool))
    if idx.size == 0:
        return []
    runs: list[tuple[int, int]] = []
    start = prev = int(idx[0])
    for i in idx[1:]:
        i = int(i)
        if i - prev > gap_rows:
            runs.append((start, prev))
            start = i
        prev = i
    runs.append((start, prev))
    return [(a, b) for a, b in runs if b - a + 1 >= min_rows]


def _braking_zones(brake: np.ndarray, t: np.ndarray, *, min_s: float = 0.15) -> list[tuple[int, int]]:
    """Braking episodes: pedal above BRAKE_ON, joined across short lifts, with a real press in them."""
    zones = _segments(brake >= BRAKE_ON, t, min_s=min_s, join_s=0.20)
    return [(a, b) for a, b in zones if np.nanmax(brake[a:b + 1]) >= BRAKE_ZONE]


def _window_end(t: np.ndarray, index: int, seconds: float) -> int:
    return int(np.searchsorted(t, t[index] + seconds, side="right"))


class _DistanceTime:
    """Time as a function of distance for one lap, for measuring what a stretch cost.

    Rows where the car is stationary are dropped first: on the 2026-11-29 out-lap the car sits in
    the pit box at `lap_dist_m` 871.9 m for 11 s and then crosses the line, so distance 872 m has
    two rows 16 s apart and the *moving* one is the racing line.
    """

    def __init__(self, lap: Lap | None) -> None:
        if lap is None:
            self.d = np.empty(0)
            self.t = np.empty(0)
            self.span = 0.0
            return
        d = lap.d
        speed = lap.get("speed_kmh") if lap.has("speed_kmh") else np.zeros(lap.n)
        keep = np.isfinite(d) & np.isfinite(lap.t) & (np.nan_to_num(speed, nan=0.0) > 5.0)
        if int(keep.sum()) < 10:
            keep = np.isfinite(d) & np.isfinite(lap.t)
        dd, tt = d[keep], lap.t[keep]
        order = np.argsort(dd, kind="stable")
        dd, tt = dd[order], tt[order]
        unique, index = np.unique(dd, return_index=True)
        self.d, self.t = unique, tt[index]
        self.span = float(self.d[-1] - self.d[0]) if self.d.size else 0.0

    def time_at(self, distance: float) -> float:
        if self.d.size == 0:
            return float("nan")
        return float(np.interp(distance, self.d, self.t))

    def cost_between(self, start_m: float, end_m: float) -> float | None:
        if self.d.size < 2 or not (self.d[0] <= start_m < end_m <= self.d[-1]):
            return None
        return self.time_at(end_m) - self.time_at(start_m)


# --------------------------------------------------------------------------------------------------
# Pauses — established first, because every other detector must ignore them
# --------------------------------------------------------------------------------------------------


def find_pauses(lap: Lap, *, track_length_m: float = 0.0) -> list[Pause]:
    """Stretches where `t_s` advanced but the car did not move.

    This is CONTRACT §6's `paused_seconds` rule kept segment-wise so the detectors can mask the
    region instead of merely subtracting its duration. Measured on the rig: lap 2 has a 16.53 s gap
    at 1489 m covering 2.5 m at a reported 67 km/h — a pause, and the driver's own note says so. A
    dropout (frames never read) covers speed x elapsed and is not a pause.
    """
    pauses: list[Pause] = []
    t, d = lap.t, lap.d
    speed = lap.get("speed_kmh") if lap.has("speed_kmh") else np.full(lap.n, np.nan)
    # LOCAL FIX L49 (rig 2026-12-10): only the rows after a gap of at least `PAUSE_MIN_GAP_S` can
    # be a pause, and those are found in one pass; each of them is then judged exactly as before.
    # (The loop visited every row of every lap to skip nearly all of them: 9.7 s of a rebuild.)
    gaps = np.diff(t) if lap.n > 1 else np.zeros(0)      # the same subtraction, row by row
    with np.errstate(invalid="ignore"):
        candidates = np.flatnonzero(np.isfinite(gaps) & (gaps >= PAUSE_MIN_GAP_S)) + 1
    for i in (int(index) for index in candidates):
        elapsed = t[i] - t[i - 1]
        if not np.isfinite(elapsed) or elapsed < PAUSE_MIN_GAP_S:
            continue
        if not all(np.isfinite(v) for v in (d[i], d[i - 1], speed[i], speed[i - 1])):
            continue
        covered = float(d[i] - d[i - 1])
        if covered < 0:
            if track_length_m > 0 and covered + track_length_m > 0:
                covered += track_length_m
            else:
                continue
        v = min(speed[i], speed[i - 1]) / 3.6
        if v <= 1.0:
            continue
        if covered / elapsed < PAUSE_SPEED_RATIO * v:
            pauses.append(
                Pause(
                    start_m=float(d[i - 1]),
                    end_m=float(d[i]),
                    gap_s=float(elapsed),
                    covered_m=covered,
                    speed_kmh=float(min(speed[i], speed[i - 1])),
                )
            )
    return pauses


def _gap_mask(lap: Lap, pauses: Sequence[Pause]) -> np.ndarray:
    """Rows inside a pause, or within one smoothing window of any large time gap, or at either end
    of the lap (where the world position straddles the start line and means nothing)."""
    mask = np.zeros(lap.n, bool)
    if lap.n < 4:
        return np.ones(lap.n, bool)
    dt = np.diff(lap.t)
    step = float(np.median(dt[np.isfinite(dt) & (dt > 0)])) if np.isfinite(dt).any() else 0.02
    guard = max(2, int(round(0.75 / max(step, 1e-3))))
    speed = lap.get("speed_kmh") if lap.has("speed_kmh") else np.full(lap.n, np.nan)
    # A long gap is not by itself a reason to skip the rows: a dropped frame pair is ordinary (47
    # gaps over 0.5 s on this recording) and the yaw integral across it is still correct, because it
    # integrates over the measured dt. What breaks a derived quantity is a gap over which the car
    # did not travel the distance its own speed implies — a pause, or the pit-box restart on the
    # out-lap, where the position jumps from 871.9 m to 297.6 m. Only those are masked.
    for i in np.flatnonzero(dt > max(0.3, 8 * step)):
        covered = lap.d[i + 1] - lap.d[i]
        expected = 0.5 * (np.nan_to_num(speed[i], nan=1.0) + np.nan_to_num(speed[i + 1], nan=1.0)) / 3.6 * dt[i]
        if covered < 0 or (expected > 1.0 and not (0.5 * expected <= covered <= 2.0 * expected)):
            mask[max(0, i - guard): min(lap.n, i + guard + 1)] = True
    for pause in pauses:
        mask |= (lap.d >= pause.start_m) & (lap.d <= pause.end_m)
    mask[:guard] = True
    mask[-guard:] = True
    return mask


# --------------------------------------------------------------------------------------------------
# Wheel speed: measure the rolling radius, then the residuals
# --------------------------------------------------------------------------------------------------


def _clean_rolling_mask(lap: Lap) -> np.ndarray:
    """Samples where no wheel can be slipping: straight, on the throttle, no brake, moving."""
    speed = lap.get("speed_kmh") if lap.has("speed_kmh") else np.full(lap.n, np.nan)
    mask = np.isfinite(speed) & (speed > MIN_SPEED_KMH)
    if lap.has("steering"):
        mask &= np.abs(lap.get("steering")) < 0.02
    if lap.has("brake"):
        mask &= np.nan_to_num(lap.get("brake"), nan=0.0) < 0.02
    if lap.has("throttle"):
        mask &= np.nan_to_num(lap.get("throttle"), nan=0.0) > 0.90
    if lap.has("yaw_rate_dps"):
        mask &= np.abs(lap.get("yaw_rate_dps")) < 3.0
    return mask


def _radius_for(lap: Lap, column: str) -> float:
    mask = _clean_rolling_mask(lap)
    if int(mask.sum()) < 40:
        return float("nan")
    speed = lap.get("speed_kmh")[mask] / 3.6
    rps = lap.get(column)[mask]
    good = np.isfinite(speed) & np.isfinite(rps) & (rps > 1.0) & (speed > 1.0)
    if int(good.sum()) < 40:
        return float("nan")
    return float(np.median(speed[good] / rps[good]))


def rolling_radius(lap: Lap, reference: Lap | None = None) -> tuple[dict[str, float], str]:
    """Measure each wheel's rolling radius, `speed_m_s / wheel_rps`, from free-rolling samples.

    The unit of `wheel_rps_*` is not verified by the contract (§16 N8: the struct documents rev/s
    and behaves as rad/s), so nothing here assumes one: the radius absorbs the unit and the residual
    is dimensionless. Measured on the rig: front 0.3160 m, rear 0.3252 m — the axles differ, which
    is why the radius is measured per wheel and never taken as one constant.
    """
    radii: dict[str, float] = {}
    source = "this lap"
    for name in WHEELS:
        column = f"wheel_rps_{name}"
        if not lap.has(column):
            continue
        radius = _radius_for(lap, column)
        if not math.isfinite(radius) and reference is not None and reference.has(column):
            radius = _radius_for(reference, column)
            source = "reference lap"
        if math.isfinite(radius) and radius > 0:
            radii[name] = radius
    return radii, source


def wheel_residuals(lap: Lap, radii: dict[str, float]) -> dict[str, np.ndarray]:
    """Per wheel `(wheel_speed - car_speed) / car_speed`: negative is locked, positive is spinning."""
    speed = lap.get("speed_kmh") / 3.6
    out: dict[str, np.ndarray] = {}
    for name, radius in radii.items():
        column = f"wheel_rps_{name}"
        if not lap.has(column):
            continue
        wheel_speed = lap.get(column) * radius
        with np.errstate(invalid="ignore", divide="ignore"):
            out[name] = np.where(speed > MIN_SPEED_KMH / 3.6, wheel_speed / speed - 1.0, np.nan)
    return out


def _axle_of(name: str) -> str:
    return "front" if name[0] == "f" else "rear"


def _axle_text(names: Sequence[str]) -> str:
    axles = {_axle_of(n) for n in names}
    return "rear" if axles == {"rear"} else ("front" if axles == {"front"} else "all")


def _turning_side(lap: Lap) -> np.ndarray:
    """The side of the car on the *inside* of the turn: 'l', 'r', or '' when running straight.

    `yaw_rate_dps` is positive when turning left (Appendix A / R4), so a positive smoothed yaw rate
    puts the left wheels inside. Below STRAIGHT_YAW_DPS the inside/outside distinction is noise.
    """
    if not lap.has("yaw_rate_dps"):
        return np.full(lap.n, "", object)
    yaw = _smooth(lap.get("yaw_rate_dps"), lap.t)
    return np.where(np.abs(yaw) < STRAIGHT_YAW_DPS, "", np.where(yaw > 0, "l", "r")).astype(object)


def _brake_zone_peak(lap: Lap, brake: np.ndarray, index: int, look_s: float = 2.0) -> float:
    """Peak pedal pressure around `index`: the braking episode the lock-up happened in."""
    step = max(float(np.median(np.diff(lap.t))), 1e-3)
    half = max(1, int(round(look_s / step)))
    lo, hi = max(0, index - 2 * half), min(lap.n, index + half)
    return float(np.nanmax(brake[lo:hi])) if hi > lo else 0.0


def _gear_at(lap: Lap, index: int) -> int | None:
    if not lap.has("gear"):
        return None
    value = lap.get("gear")[index]
    return None if not np.isfinite(value) else int(value)


# --------------------------------------------------------------------------------------------------
# Detectors
# --------------------------------------------------------------------------------------------------


def detect_lock_up(lap: Lap, residual: dict[str, np.ndarray], mask: np.ndarray,
                   reference: Lap | None = None) -> list[Flag]:
    """Wheel-speed deficit under braking, split into axle locks (a mistake) and inner-wheel drag."""
    if not residual:
        return []
    brake = np.nan_to_num(lap.get("brake"), nan=0.0) if lap.has("brake") else np.zeros(lap.n)
    brake_s = _smooth(brake, lap.t)
    speed = lap.get("speed_kmh")
    side = _turning_side(lap)
    names = list(residual)
    stacked = np.vstack([residual[name] for name in names])
    lowest = np.min(np.where(np.isfinite(stacked), stacked, np.inf), axis=0)
    flags: list[Flag] = []
    live = ((lowest < -SLIP_FREE) & (brake_s >= BRAKE_LOCK)
            & ~mask & (speed > MIN_SPEED_KMH))
    for a, b in _segments(live, lap.t, min_s=MIN_EVENT_S):
        worst = {names[i]: float(np.min(np.where(np.isfinite(stacked[i, a:b + 1]), stacked[i, a:b + 1], np.inf))) for i in range(len(names))}
        deepest = min(worst.values())
        if deepest > -SLIP_FREE:
            continue
        at = int(np.argmin(np.nan_to_num(stacked[:, a:b + 1].min(axis=0), nan=np.inf))) + a
        pedal = float(brake_s[at])
        peak = _brake_zone_peak(lap, brake_s, at)
        involved = [name for name, value in worst.items() if value <= PAIR_RATIO * deepest]
        turn = side[at]
        pair = any(len([n for n in involved if _axle_of(n) == axle]) == 2
                   for axle in {_axle_of(n) for n in involved})
        inside_only = bool(turn) and all(n[1] == turn for n in involved)
        if pair and -deepest >= SLIP_LOCK_CONFIDENT:
            confidence = "high" if -deepest >= SLIP_LOCK_HIGH else "medium"
        elif inside_only:
            confidence = "low"     # unloaded inner wheel: physics, not a brake error
        elif not pair and -deepest >= SLIP_LOCK_HIGH:
            confidence = "medium"  # one loaded wheel locking on its own is a brake-bias problem
        else:
            confidence = "low"     # mild, or an axle the clean lap drags the same way
        wheels_text = "/".join(involved)
        duration = float(lap.t[b] - lap.t[a])
        if confidence == "low":
            where = f"in a {turn}-hand corner" if turn else "running straight"
            cause = (
                f"inside wheel {wheels_text} was dragged to a standstill ({abs(deepest) * 100:.0f} % "
                f"below road speed) for {duration:.2f} s {where} at {pedal:.0%} brake: the unloaded "
                f"wheel locked, not a brake error"
            ) if inside_only else (
                f"{wheels_text} ran {abs(deepest) * 100:.0f} % below road speed for {duration:.2f} s "
                f"{where} at {pedal:.0%} brake: mild, and the clean lap drags the same wheels here"
            )
        else:
            cause = (
                f"{wheels_text} locked: {abs(deepest) * 100:.0f} % below road speed for {duration:.2f} s "
                f"under {pedal:.0%} brake at {float(np.nanmin(speed[a:b + 1])):.0f} km/h"
            )
        evidence = {
            "wheels": wheels_text,
            "deficit": deepest,
            "brake": pedal,
            "brake_zone_peak": peak,
            "speed_kmh": float(np.nanmin(speed[a:b + 1])),
            "turning": turn or "straight",
            "axle": _axle_text(involved),
        }
        if reference is not None:
            same = _reference_wheel_min(reference, involved, float(lap.d[a]), float(lap.d[b]))
            if math.isfinite(same):
                evidence["reference_deficit"] = same
        flags.append(Flag(kind="lock_up", start_m=float(lap.d[a]), end_m=float(lap.d[b]),
                          duration_s=duration, confidence=confidence, cause=cause,
                          evidence=evidence))
    return flags


def _reference_wheel_min(reference: Lap, wheels: Sequence[str], d0: float, d1: float) -> float:
    """The same wheels' worst residual on the reference lap over the same distance stretch."""
    radii, _ = rolling_radius(reference)
    if not radii:
        return float("nan")
    residuals = wheel_residuals(reference, radii)
    sel = (reference.d >= d0) & (reference.d <= d1)
    values = [float(np.nanmin(residuals[name][sel])) for name in wheels
              if name in residuals and bool(sel.any()) and np.isfinite(residuals[name][sel]).any()]
    return min(values) if values else float("nan")


def detect_wheelspin(lap: Lap, residual: dict[str, np.ndarray], mask: np.ndarray) -> list[Flag]:
    """Driven-wheel overspeed under throttle, with the same pair/inside reading as the lock-up."""
    if not residual:
        return []
    throttle = np.nan_to_num(lap.get("throttle"), nan=0.0) if lap.has("throttle") else np.zeros(lap.n)
    throttle_s = _smooth(throttle, lap.t)
    speed = lap.get("speed_kmh")
    side = _turning_side(lap)
    names = list(residual)
    stacked = np.vstack([residual[name] for name in names])
    highest = np.max(np.where(np.isfinite(stacked), stacked, -np.inf), axis=0)
    flags: list[Flag] = []
    live = ((highest > SLIP_FREE) & (throttle_s >= 0.50)
            & ~mask & (speed > MIN_SPEED_KMH))
    for a, b in _segments(live, lap.t, min_s=MIN_EVENT_S):
        worst = {names[i]: float(np.max(np.where(np.isfinite(stacked[i, a:b + 1]), stacked[i, a:b + 1], -np.inf))) for i in range(len(names))}
        strongest = max(worst.values())
        if strongest < SLIP_FREE:
            continue
        at = int(np.argmax(np.nan_to_num(stacked[:, a:b + 1].max(axis=0), nan=-np.inf))) + a
        pedal = float(throttle_s[at])
        involved = [name for name, value in worst.items() if value >= PAIR_RATIO * strongest]
        turn = side[at]
        pair = any(len([n for n in involved if _axle_of(n) == axle]) == 2
                   for axle in {_axle_of(n) for n in involved})
        inside_only = bool(turn) and all(n[1] == turn for n in involved)
        if pair and strongest >= SLIP_SPIN_CONFIDENT:
            confidence = "high" if strongest >= SLIP_SPIN_HIGH else "medium"
        elif inside_only or not pair:
            # one driven wheel overspeeding while its pair does not is the differential, not the
            # car: a traction loss needs both driven wheels, and an unloaded wheel needs neither
            confidence = "low"
        else:
            confidence = "medium"
        wheels_text = "/".join(involved)
        duration = float(lap.t[b] - lap.t[a])
        if confidence == "low":
            where = f"in a {turn}-hand corner" if turn else "running straight"
            cause = (
                f"inside wheel {wheels_text} spun {strongest * 100:.0f} % over road speed for "
                f"{duration:.2f} s {where} — an unloaded or undriven wheel, not a traction loss"
            ) if inside_only else (
                f"{wheels_text} spun {strongest * 100:.0f} % over road speed for {duration:.2f} s "
                f"{where} while its pair did not: a differential effect, not the car losing traction"
            )
        else:
            cause = (
                f"{wheels_text} spun {strongest * 100:.0f} % over road speed for {duration:.2f} s at "
                f"{pedal:.0%} throttle in gear {_gear_at(lap, a)}: the "
                f"{_axle_text(involved)} wheels lost traction"
            )
        flags.append(Flag(kind="wheelspin", start_m=float(lap.d[a]), end_m=float(lap.d[b]),
                          duration_s=duration, confidence=confidence, cause=cause,
                          evidence={
                              "wheels": wheels_text,
                              "overspeed": strongest,
                              "throttle": pedal,
                              "gear": _gear_at(lap, a),
                              "speed_kmh": float(np.nanmin(speed[a:b + 1])),
                              "turning": turn or "straight",
                              "axle": _axle_text(involved),
                          }))
    return flags


def slip_angle(lap: Lap, *, window_s: float = SLIP_WINDOW_S) -> np.ndarray | None:
    """Body slip angle in degrees, measured without a reference lap.

    The car's heading is the integral of `yaw_rate_dps`; the path's heading is the direction of
    travel between `x_m`/`z_m` samples 6 rows apart. Comparing the two over a `window_s` window
    gives the angle between where the car points and where it is going — a slide. Differencing over
    a window instead of integrating over the lap matters: an integrated estimate random-walks to
    ±40 deg over 480 s on this recording, while the windowed one has a p99 of 3.8 deg on the clean
    lap. A 6-row baseline is needed because the position channels are quantised and a one-row
    heading difference is noise.

    Returns None when x/z or yaw are missing (Appendix A: all three of x/y/z, or none).
    """
    if not lap.has("x_m", "z_m", "yaw_rate_dps") or lap.n < 20:
        return None
    t = lap.t
    k = 6
    idx = np.arange(lap.n)
    ahead = np.minimum(idx + k, lap.n - 1)
    behind = np.maximum(idx - k, 0)
    x, z = lap.get("x_m"), lap.get("z_m")
    heading = np.unwrap(np.arctan2(z[ahead] - z[behind], x[ahead] - x[behind]))
    yaw = np.radians(lap.get("yaw_rate_dps"))
    dt = np.gradient(t)
    integral = np.concatenate([[0.0], np.cumsum((yaw[1:] + yaw[:-1]) / 2 * dt[1:])])
    half = window_s / 2.0
    dh = np.interp(t + half, t, heading) - np.interp(t - half, t, heading)
    di = np.interp(t + half, t, integral) - np.interp(t - half, t, integral)
    return np.degrees(dh - di)


def _by_distance(reference: Lap, values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """`values` on the reference lap, one row per distinct distance, for np.interp."""
    distance = reference.d
    ok = np.isfinite(distance) & np.isfinite(values)
    dd, vv = distance[ok], values[ok]
    order = np.argsort(dd, kind="stable")
    dd, vv = dd[order], vv[order]
    unique, index = np.unique(dd, return_index=True)
    return unique, vv[index]


def detect_balance(lap: Lap, reference: Lap | None, mask: np.ndarray) -> tuple[list[Flag], list[str]]:
    """Oversteer (a slide the steering did not ask for) and understeer (lock added, no rotation)."""
    flags: list[Flag] = []
    unsupported: list[str] = []
    speed = lap.get("speed_kmh") if lap.has("speed_kmh") else np.full(lap.n, np.nan)
    drift = slip_angle(lap)
    if drift is None:
        unsupported.append("oversteer: no x_m/z_m/yaw_rate_dps, so the slip angle cannot be measured")
    else:
        drift = _smooth(drift, lap.t, 0.15)
        ref_p99 = 3.0
        if reference is not None:
            ref_drift = slip_angle(reference)
            if ref_drift is not None and np.isfinite(ref_drift).any():
                ref_p99 = float(np.nanpercentile(np.abs(ref_drift), 99))
        threshold = max(SLIP_FLOOR_DEG, SLIP_MARGIN * ref_p99)
        live = ~mask & (speed > MIN_SPEED_KMH) & np.isfinite(drift)
        for a, b in _segments(live & (np.abs(drift) > threshold), lap.t, min_s=MIN_EVENT_S):
            block = drift[a:b + 1]
            peak = float(block[np.argmax(np.abs(block))])
            before = speed[a:b + 1]
            speed_loss = float(np.nanmax(before) - np.nanmin(before)) if np.isfinite(before).any() else 0.0
            lost = (abs(peak) >= LOST_SLIP_DEG and (lap.t[b] - lap.t[a]) >= LOST_MIN_S
                    and speed_loss >= LOST_SPEED_LOSS_KMH)
            confidence = "high" if (lost or abs(peak) > 2 * threshold) else "medium"
            duration = float(lap.t[b] - lap.t[a])
            if lost:
                cause = (
                    f"the car was lost and recovered: {abs(peak):.0f} deg of body slip for "
                    f"{duration:.2f} s with {speed_loss:.0f} km/h lost, then back inside "
                    f"{threshold:.0f} deg"
                )
            else:
                cause = (
                    f"the car slid with {abs(peak):.0f} deg of body slip for {duration:.2f} s at "
                    f"{float(np.nanmin(before)):.0f} km/h: it rotated more than the path did"
                )
            evidence = {
                "event": "lost_and_recovered" if lost else "oversteer",
                "peak_slip_deg": peak,
                "threshold_deg": round(threshold, 2),
                "speed_loss_kmh": speed_loss,
            }
            if lap.has("steering"):
                evidence["steering"] = float(np.nanmean(lap.get("steering")[a:b + 1]))
            flags.append(Flag(kind="oversteer", start_m=float(lap.d[a]), end_m=float(lap.d[b]),
                              duration_s=duration, confidence=confidence, cause=cause,
                              evidence=evidence))

    if reference is None:
        unsupported.append("understeer: needs a reference lap at the same distance")
    elif not (lap.has("steering", "yaw_rate_dps") and reference.has("steering", "yaw_rate_dps")):
        unsupported.append("understeer: steering or yaw_rate_dps missing on this or the reference lap")
    else:
        steer = _smooth(lap.get("steering"), lap.t)
        yaw = _smooth(lap.get("yaw_rate_dps"), lap.t)
        ref_d, ref_steer = _by_distance(reference, _smooth(reference.get("steering"), reference.t))
        _, ref_yaw = _by_distance(reference, _smooth(reference.get("yaw_rate_dps"), reference.t))
        if ref_d.size >= 10:
            steer_ref = np.interp(lap.d, ref_d, ref_steer)
            yaw_ref = np.interp(lap.d, ref_d, ref_yaw)
            # a lap cannot be called understeering against a reference that was sliding at that
            # point: the reference's own slip is the control for "the car would not rotate"
            ref_drift = slip_angle(reference)
            if ref_drift is not None:
                ref_drift_d, ref_drift_v = _by_distance(reference, ref_drift)
                steady = np.abs(np.interp(lap.d, ref_drift_d, ref_drift_v)) < SLIP_FLOOR_DEG
            else:
                steady = np.ones(lap.n, bool)
            live = ((~mask) & (speed > MIN_SPEED_KMH) & steady
                    & (np.abs(steer) - np.abs(steer_ref) > UNDERSTEER_LOCK)
                    & (np.abs(yaw) - np.abs(yaw_ref) < -UNDERSTEER_YAW))
            for a, b in _segments(live, lap.t, min_s=UNDERSTEER_MIN_S):
                duration = float(lap.t[b] - lap.t[a])
                extra = float(np.nanmean(np.abs(steer[a:b + 1]) - np.abs(steer_ref[a:b + 1])))
                less = float(np.nanmean(np.abs(yaw[a:b + 1]) - np.abs(yaw_ref[a:b + 1])))
                flags.append(Flag(
                    kind="understeer", start_m=float(lap.d[a]), end_m=float(lap.d[b]),
                    duration_s=duration,
                    confidence="high" if duration >= 0.4 else "medium",
                    cause=(f"{extra:.2f} more steering lock than the reference for {abs(less):.0f} deg/s "
                           f"less yaw: the front washed out"),
                    evidence={
                        "steer_extra": extra,
                        "yaw_deficit_dps": less,
                        "speed_kmh": float(np.nanmean(speed[a:b + 1])),
                    }))
    return flags, unsupported


def detect_late_brake(lap: Lap, reference: Lap | None) -> tuple[list[Flag], list[str]]:
    """Braking point later than the reference's in the same braking zone."""
    if reference is None:
        return [], ["late_brake: needs a reference lap"]
    if not (lap.has("brake") and reference.has("brake")):
        return [], ["late_brake: brake channel missing"]
    brake = _smooth(lap.get("brake"), lap.t)
    ref_brake = _smooth(reference.get("brake"), reference.t)
    ref_zones = _braking_zones(ref_brake, reference.t)
    flags: list[Flag] = []
    for ra, rb in _braking_zones(brake, lap.t):
        start = float(lap.d[ra])
        match = [(a, b) for a, b in ref_zones if abs(float(reference.d[a]) - start) < 60.0]
        if len(match) != 1:
            continue
        a, b = match[0]
        ref_start = float(reference.d[a])
        delta = start - ref_start
        if delta < LATE_BRAKE_M:
            continue
        # the corner is the same physical stretch on both laps, so the consequence is compared over
        # a *fixed distance window* from the reference brake point: comparing each lap's own braking
        # episode compares two different stretches and invents apex differences.
        # braking later than the reference at a much lower entry speed is not later braking, it is
        # a slower lap: the entry speeds have to be comparable for the comparison to mean anything
        entry = float(np.interp(start, lap.d[np.isfinite(lap.d)], lap.get("speed_kmh")[np.isfinite(lap.d)]))
        ref_entry = float(reference.get("speed_kmh")[a])
        if entry < ref_entry - 10.0:
            continue
        lo, hi = ref_start - 50.0, ref_start + 250.0
        apex, apex_at = _min_speed_between(lap, lo, hi)
        ref_apex, ref_apex_at = _min_speed_between(reference, lo, hi)
        cost = None
        here = _DistanceTime(lap).cost_between(lo, hi)
        there = _DistanceTime(reference).cost_between(lo, hi)
        if here is not None and there is not None:
            cost = float(here - there)
        slower = apex < ref_apex - 3.0
        if cost is None or cost <= 0.02:
            continue      # braking later cost nothing: a different line, not a mistake
        if not slower and cost < 0.05:
            continue      # a little later and no slower: a different line, not a mistake
        flags.append(Flag(
            kind="late_brake", start_m=start, end_m=float(lap.d[rb]),
            duration_s=float(lap.t[rb] - lap.t[ra]),
            confidence="high" if (delta > 2 * LATE_BRAKE_M and slower) else "medium",
            cause=(f"braked {delta:.0f} m later than the reference here ({entry:.0f} km/h at the "
                   f"pedal against {ref_entry:.0f}) and came out of the corner "
                   f"{_compare(apex, ref_apex)} ({apex:.0f} vs {ref_apex:.0f} km/h at the slowest "
                   f"point): the corner was taken on a pedal already at its limit"),
            evidence={
                "brake_point_m": start,
                "reference_brake_point_m": ref_start,
                "later_by_m": delta,
                "peak_brake": float(np.nanmax(brake[ra:rb + 1])),
                "reference_peak_brake": float(np.nanmax(ref_brake[a:b + 1])),
                "entry_speed_kmh": entry,
                "reference_entry_speed_kmh": ref_entry,
                "min_speed_kmh": apex,
                "reference_min_speed_kmh": ref_apex,
                "min_speed_at_m": apex_at,
                "reference_min_speed_at_m": ref_apex_at,
            },
            cost_s=cost))
    return flags, []


def _compare(value: float, reference: float) -> str:
    """'3 km/h slower' / '2 km/h faster' — the words, not a signed number."""
    if not (math.isfinite(value) and math.isfinite(reference)):
        return "at an unknown speed"
    delta = value - reference
    if abs(delta) < 0.5:
        return "at the same speed"
    return f"{abs(delta):.0f} km/h {'faster' if delta > 0 else 'slower'}"


def _min_speed_between(lap: Lap, low_m: float, high_m: float) -> tuple[float, float]:
    """Slowest speed on this lap between two distances, and where it happened."""
    sel = (lap.d >= low_m) & (lap.d <= high_m) & np.isfinite(lap.get("speed_kmh"))
    if not bool(sel.any()):
        return float("nan"), float("nan")
    speeds = np.where(sel, lap.get("speed_kmh"), np.inf)
    i = int(np.argmin(speeds))
    return float(speeds[i]), float(lap.d[i])


def _resample(distance: np.ndarray, values: np.ndarray, grid: np.ndarray) -> np.ndarray:
    ok = np.isfinite(distance) & np.isfinite(values)
    if int(ok.sum()) < 10:
        return np.full(len(grid), np.nan)
    dd, vv = distance[ok], values[ok]
    order = np.argsort(dd, kind="stable")
    dd, vv = dd[order], vv[order]
    unique, index = np.unique(dd, return_index=True)
    return np.interp(grid, unique, vv[index], left=np.nan, right=np.nan)


def _surface_at(lap: Lap, grid: np.ndarray, a: int, b: int) -> tuple[str, int]:
    """The surface codes the four wheels report over this stretch, and how many wheels differ."""
    codes = []
    worst_wheels = 0
    for name in ("terrain_fl", "terrain_fr", "terrain_rl", "terrain_rr"):
        if not lap.has(name):
            return "", 0
        block = _resample(lap.d, lap.get(name), grid)[a:b + 1]
        finite = block[np.isfinite(block)]
        if finite.size == 0:
            codes.append("")
            continue
        nonzero = finite[finite != 0]
        codes.append(str(int(nonzero[0])) if nonzero.size else "0")
    for row in zip(*(_resample(lap.d, lap.get(n), grid)[a:b + 1]
                      for n in ("terrain_fl", "terrain_fr", "terrain_rl", "terrain_rr"))):
        worst_wheels = max(worst_wheels, sum(1 for value in row if np.isfinite(value) and value != 0))
    return "/".join(codes), worst_wheels


def detect_line(lap: Lap, reference: Lap | None, pauses: Sequence[Pause] = ()) -> tuple[list[Flag], list[str]]:
    """Wide, or off the clean lap's corridor, in a corner, and costing time."""
    if reference is None:
        return [], ["line_offset: needs a reference lap"]
    if not (lap.has("x_m", "z_m") and reference.has("x_m", "z_m")):
        return [], ["line_offset: x_m/z_m missing (Appendix A: all three of x/y/z, or none)"]
    step = 2.0
    grid = np.arange(0.0, max(float(np.nanmax(reference.d)), 1.0), step)
    ref_x = _resample(reference.d, reference.get("x_m"), grid)
    ref_z = _resample(reference.d, reference.get("z_m"), grid)
    heading = np.arctan2(np.gradient(ref_z), np.gradient(ref_x))
    x = _resample(lap.d, lap.get("x_m"), grid)
    z = _resample(lap.d, lap.get("z_m"), grid)
    dx, dz = x - ref_x, z - ref_z
    along = dx * np.cos(heading) + dz * np.sin(heading)
    lateral = -dx * np.sin(heading) + dz * np.cos(heading)
    lateral = np.where(np.isfinite(along) & (np.abs(along) < 30.0), lateral, np.nan)
    speed = _resample(lap.d, lap.get("speed_kmh"), grid)
    if reference.has("lat_g"):
        ref_lat = np.abs(_resample(reference.d, _smooth(reference.get("lat_g"), reference.t) * 9.81, grid))
        corner = np.nan_to_num(ref_lat, nan=0.0) > 0.7 * 9.81
    else:
        corner = np.ones_like(grid, bool)   # no lat_g: fall back to "anywhere the line is far off"
    for pause in pauses:
        # a car standing still keeps the position it stopped at, so the comparison of *lines*
        # across a pause says nothing
        lateral[np.abs(grid - 0.5 * (pause.start_m + pause.end_m)) < 40.0] = np.nan
    flags: list[Flag] = []
    big = (np.isfinite(lateral) & (np.abs(lateral) > LINE_MARGIN_M)
           & (np.nan_to_num(speed, nan=0.0) > MIN_SPEED_KMH))
    for a, b in _index_runs(big, gap_rows=3, min_rows=max(3, int(8.0 / step))):
        peak = float(lateral[a:b + 1][np.argmax(np.abs(lateral[a:b + 1]))])
        mean_abs = float(np.nanmean(np.abs(lateral[a:b + 1])))
        if mean_abs <= 0.8 * LINE_MARGIN_M:
            continue      # one bulge off the line, not a stretch driven outside the corridor
        in_corner = bool(corner[a:b + 1].any())
        surface, changed_wheels = _surface_at(lap, grid, a, b)
        far = abs(peak) > LINE_MAX_M
        off_circuit = (not far) and changed_wheels >= 2
        if not in_corner and not off_circuit and not far:
            continue
        mean_speed = float(np.nanmean(speed[a:b + 1]))
        if far:
            confidence = "low"    # pit lane, a shortcut, a different route: not a driving error
        elif off_circuit or abs(peak) > 2 * LINE_MARGIN_M:
            confidence = "high"
        else:
            confidence = "medium"
        where = "outside" if peak > 0 else "inside"
        if far:
            cause = (f"the driven path was {abs(peak):.0f} m away from the clean lap's line from "
                     f"{grid[a]:.0f} to {grid[b]:.0f} m: a different route (pit lane or worse), "
                     f"not a line that is merely wide")
        else:
            # "inside" is not "wide": a lap 8 m inside the reference took a tighter line, and the
            # sentence used to call that wide (measured on lap 2 of the 1134 drive, 1384-1450 m)
            stretch = f"from {grid[a]:.0f} to {grid[b]:.0f} m (mean {mean_abs:.1f} m)"
            if off_circuit:
                cause = (f"{abs(peak):.1f} m off the clean lap's line {stretch}: the wheels left "
                         f"the circuit")
            elif peak > 0:
                cause = (f"{abs(peak):.1f} m outside the clean lap's line {stretch}: the line ran wide")
            else:
                cause = (f"{abs(peak):.1f} m inside the clean lap's line {stretch}: the line was tight")
        if surface and changed_wheels >= 2:
            cause += f" (the game reported surface {surface} on {changed_wheels} wheels there)"
        flags.append(Flag(
            kind="line_offset", start_m=float(grid[a]), end_m=float(grid[b]),
            duration_s=float((grid[b] - grid[a]) / max(mean_speed / 3.6, 1.0)),
            confidence=confidence, cause=cause,
            evidence={
                "lateral_offset_m": peak,
                "mean_speed_kmh": mean_speed,
                "in_corner": in_corner,
                "surface": surface or "unchanged",
                "surface_wheels": changed_wheels,
                "threshold_m": LINE_MARGIN_M,
            }))
    return flags, []


# --------------------------------------------------------------------------------------------------
# G3 — the corner a finding is at, in the driver's words
# --------------------------------------------------------------------------------------------------

#: What the driver calls each finding, for the sentence "you <what> at <corner> on N of M laps".
#: The `kind`s are CONTRACT §7's frozen vocabulary; these are only the words a page prints, and a
#: kind missing here falls back to its own name with the underscores opened out.
KIND_WORDS: dict[str, str] = {
    "off_track": "ran wide",
    "line_offset": "ran wide",
    "understeer": "understeered",
    "oversteer": "slid",
    "lock_up": "locked a wheel",
    "wheelspin": "spun a wheel",
    "late_brake": "braked late",
    "early_brake": "braked early",
    "short_shift": "shifted early",
    "long_shift": "held a gear too long",
    "throttle_overlap": "overlapped throttle and brake",
    "steering_correction": "sawed at the wheel",
    "coast_lift_to_brake": "coasted before braking",
    "coast_brake_to_throttle": "coasted before the throttle",
    "over_slow_apex": "ran a slow apex",
    "brake_spike": "spiked the brake",
    "crash": "crashed",
}

#: How far from a stored corner's own span a finding may start and still borrow its name (m). The
#: corner table and the detected line are built from different laps, so an apex moves by ~10 m and a
#: finding can start a little before the table's `start_m`; 100 m is `CornerNames.nearest`'s own
#: bound, and a name borrowed from further away is a wrong name (§13 D1).
PLACE_NEAREST_M = 100.0

#: A mistake has to happen on this many laps (and at least a fifth of them) before the report calls
#: it repeated. Three is the smallest number that is a pattern rather than a coincidence, and the
#: rig's example — "you ran wide at Lesmo 1 on 9 of 20 laps" — is far above both.
REPEATED_MIN_LAPS = 3

#: ...and only a finding the detector itself calls a mistake counts. The detectors use "low" for
#: what they measured but did not convict: an unloaded inner wheel dragged to a standstill is "the
#: unloaded wheel locked, not a brake error", and a single wheel's spin is "a differential effect,
#: not the car losing traction" (`analysis.mistakes` above). A repeat of those is not coaching.
REPEATED_CONFIDENCE = ("medium", "high")


def _get(item: object, name: str) -> object:
    """Read a field from a `Flag` or from the dict `Flag.to_dict()` produces."""
    if isinstance(item, Mapping):
        return item.get(name)
    return getattr(item, name, None)


def kind_word(item: object) -> str:
    """The driver's verb for one finding — direction-aware for a line offset.

    `line_offset` carries `evidence["lateral_offset_m"]`, positive when the driven line was
    *outside* the clean one (the rig's "the line ran wide") and negative when it cut in.
    """
    kind = str(_get(item, "kind") or "")
    word = KIND_WORDS.get(kind, kind.replace("_", " "))
    if kind == "line_offset":
        offset = (_get(item, "evidence") or {}).get("lateral_offset_m")
        if isinstance(offset, (int, float)) and offset < 0:
            word = "cut in"
    return word


def place_of(distance_m: float | None, table=None) -> tuple[str | None, str | None]:
    """`(corner name, where)` for a distance: the name when the table has one, else metres.

    `where` is always a phrase a sentence can use — `"Lesmo 1"` or `"2151 m"` — so no caller has to
    decide between a name and a number itself. `corner` stays `None` where the track is not named
    and nothing then claims a name (§13 D1: an unknown is empty, never a guess).
    """
    if distance_m is None:
        return None, None
    metres = f"{float(distance_m):.0f} m"
    if table is None:
        return None, metres
    name = None
    try:
        name = table.name_at(float(distance_m))
        if not name:
            name = getattr(table.nearest(float(distance_m), within_m=PLACE_NEAREST_M), "name", None)
    except Exception:                    # a table that cannot answer is not a reason to fail
        name = None
    return (name, name) if name else (None, metres)


def name_flags(flags: Sequence["Flag"], table=None) -> list["Flag"]:
    """Give every finding its corner: `corner`, `where`, `what` and the driver's `sentence`.

    The measured `cause` is left exactly as the detector wrote it — it carries the metres and the
    channels, which are the evidence — and this adds the line the driver reads. `table` is an
    `analysis.names.CornerNames`; `None` means the track is not named, and every `where` is then the
    distance in metres (which is what the page prints today).

    Idempotent: `analyse` names the findings it produced and `analysis.report` names the merged list
    again, so the findings from other modules (`analysis.offtrack`) get names too.
    """
    for flag in flags:
        what = kind_word(flag)
        corner, where = place_of(_get(flag, "start_m"), table)   # type: ignore[arg-type]
        setattr(flag, "corner", corner)
        setattr(flag, "where", where)
        setattr(flag, "what", what)
        setattr(flag, "sentence", f"{what} at {where}" if where else what)
    return list(flags)


def repeated_mistakes(flags_by_lap: Mapping[int, Sequence[object]], *, of: int | None = None,
                      min_laps: int = REPEATED_MIN_LAPS, table=None,
                      cost_laps: set[int] | None = None) -> list[dict]:
    """The mistakes that happened on many laps, by corner name (G3).

    The driver's request, in their own sentence: *the page should say "you ran wide at Lesmo 1 on 9
    of 20 laps"*. The per-lap findings were already there; what was missing was the count. A lap is
    counted once per group however many findings of that group it has (a wide line that also put a
    wheel on the grass is one lap, not two), and the group is `(what, where)` — so "ran wide at
    Lesmo 1" and "understeered at Lesmo 1" stay two statements.

    Only the laps actually driven belong in `flags_by_lap` (`analysis.report` passes the timed laps
    the recording did not stand still in), because `of` is the denominator the driver reads. A
    finding the table cannot name is grouped by its metres, so a repeat at an unnamed corner still
    says so.

    `cost_laps` names the laps whose `cost_s` may be trusted (a cost measured across a restart cut
    is not a cost: lap 7 of the 16:03 drive reads +160 s for a line offset). Nothing is priced that
    was not measured: `cost_s` is the median over those laps, `None` when none measured one.
    """
    groups: dict[tuple[str, str], dict] = {}
    for number, flags in flags_by_lap.items():
        for flag in flags:
            distance = _get(flag, "start_m")
            if distance is None:
                distance = _get(flag, "distance_m")
            kind = str(_get(flag, "kind") or "")
            if distance is None or not kind:
                continue
            if str(_get(flag, "confidence") or "medium") not in REPEATED_CONFIDENCE:
                continue                  # measured but not convicted, see REPEATED_CONFIDENCE
            what = kind_word(flag)
            corner, where = place_of(float(distance), table)      # type: ignore[arg-type]
            # a flag that was already named keeps its name: `analyse`/`report` name the same list,
            # and re-deriving it here could disagree with them at a corner's boundary
            corner = _get(flag, "corner") or corner
            where = _get(flag, "where") or where
            if not where:
                continue
            group = groups.setdefault((what, str(where)), {
                "what": what, "where": where, "corner": corner if corner else None,
                "kinds": set(), "laps": set(), "distances": [], "costs": []})
            group["kinds"].add(kind)
            group["laps"].add(int(number))
            group["distances"].append(float(distance))
            cost = _get(flag, "cost_s")
            if isinstance(cost, (int, float)) and (cost_laps is None or int(number) in cost_laps):
                group["costs"].append(float(cost))
    total = int(of) if of else max((len(group["laps"]) for group in groups.values()), default=0)
    out: list[dict] = []
    for group in groups.values():
        count = len(group["laps"])
        if count < min_laps or (total and count < 0.2 * total):
            continue
        kinds = sorted(group["kinds"])
        out.append({
            "kind": kinds[0] if len(kinds) == 1 else "mixed",
            "kinds": kinds,
            "what": group["what"],
            "corner": group["corner"],
            "where": group["where"],
            "laps": sorted(group["laps"]),
            "count": count,
            "of": total,
            "distance_m": round(float(np.median(group["distances"])), 1),
            "cost_s": round(float(np.median(group["costs"])), 3) if group["costs"] else None,
            "sentence": f"you {group['what']} at {group['where']} on {count} of {total} laps",
            "message_key": "repeated_mistake",
        })
    out.sort(key=lambda item: (-item["count"],
                               -(item["cost_s"] if item["cost_s"] is not None else 0.0),
                               str(item["where"])))
    return out


# --------------------------------------------------------------------------------------------------
# Entry points
# --------------------------------------------------------------------------------------------------


def analyse(lap: Lap, reference: Lap | None = None, *, track_length_m: float = 0.0,
            corner_names=None) -> MistakeReport:
    """Run every detector this lap's channels support, and report the ones that cannot run."""
    pauses = find_pauses(lap, track_length_m=track_length_m)
    mask = _gap_mask(lap, pauses)
    flags: list[Flag] = []
    unsupported: list[str] = []
    summary: list[str] = []
    # analysis.crash's `Impact` objects: the flags carry the sentence, these carry the whole event,
    # so the page and the classifier can read the evidence without re-running the detector
    crashes: list = []

    radii, radius_source = rolling_radius(lap, reference)
    residual = wheel_residuals(lap, radii) if radii else {}
    if residual:
        flags += detect_lock_up(lap, residual, mask, reference)
        flags += detect_wheelspin(lap, residual, mask)
    else:
        unsupported.append("lock_up/wheelspin: no free-rolling sample to measure a rolling radius from")
    balance_flags, balance_unsupported = detect_balance(lap, reference, mask)
    flags += balance_flags
    unsupported += balance_unsupported
    brake_flags, brake_unsupported = detect_late_brake(lap, reference)
    flags += brake_flags
    unsupported += brake_unsupported
    # a pause in *either* lap stops the car, so the line comparison must skip it on both sides
    line_pauses = list(pauses)
    if reference is not None:
        line_pauses += find_pauses(reference, track_length_m=track_length_m)
    line_flags, line_unsupported = detect_line(lap, reference, line_pauses)
    flags += line_flags
    unsupported += line_unsupported
    # The crash detector lives in analysis/crash.py because it is the one detector whose job is a
    # sentence, not a threshold: it re-measures what braking can do on the reference lap and reports
    # the impact with the comparison that explains it. Imported here, not at module scope, so that
    # analysis.crash can import this module's Lap/Flag without a cycle.
    try:
        from analysis.crash import detect_crash
    except ImportError:                                    # a build without the module
        unsupported.append("crash: analysis/crash.py is not in this build")
    else:
        crash_flags, crash_impacts, crash_unsupported = detect_crash(
            lap, reference, track_length_m=track_length_m, corner_names=corner_names)
        flags += crash_flags
        unsupported += crash_unsupported
        crashes.extend(crash_impacts)

    time_here = _DistanceTime(lap)
    time_ref = _DistanceTime(reference) if reference is not None else None
    for flag in flags:
        if time_ref is None:
            continue
        if flag.cost_s is not None:
            continue      # the detector measured a cost over its own corner window; keep that one
        if flag.kind == "crash":
            continue      # a crash is not a pace loss: the lap after it is not a lap (D1)
        here = time_here.cost_between(flag.start_m, flag.end_m)
        there = time_ref.cost_between(flag.start_m, flag.end_m)
        if here is not None and there is not None:
            flag.cost_s = float(here - there)

    flags.sort(key=lambda f: (f.start_m, CONFIDENCE_ORDER.index(f.confidence), f.kind))
    # G3: the corner name on every finding, before anything writes a sentence. Done here as well as
    # in `analysis.report` because this is the entry point the CLI (`python3 -m analysis.mistakes`)
    # and the tests use, and a page must never be the only place a name appears.
    name_flags(flags, corner_names)
    for pause in pauses:
        _, pause_where = place_of(pause.start_m, corner_names)
        summary.append(
            f"paused at {pause_where} for {pause.gap_s:.1f} s "
            f"({pause.covered_m:.1f} m covered at a reported {pause.speed_kmh:.0f} km/h) — not a mistake"
        )
    if lap.valid is False:
        summary.append("the game invalidated this lap (lap_valid is 0 on every row)")
    if radii:
        summary.append(f"rolling radius measured from the {radius_source}: "
                       + ", ".join(f"{name} {value:.4f} m" for name, value in radii.items()))
    for flag in flags:
        cost = "" if flag.cost_s is None else f", {flag.cost_s:+.2f} s"
        summary.append(f"{flag.kind} at {flag.where or f'{flag.start_m:.0f} m'} "
                       f"[{flag.confidence}]{cost}: {flag.cause}")
    return MistakeReport(lap_number=lap.number, flags=flags, pauses=pauses,
                         unsupported=unsupported, summary=summary, crashes=crashes)


def repeated_from_report(report: Mapping[str, object], *, table=None) -> list[dict]:
    """G3 for a whole `analysis.report.build_report` payload: the repeats, by corner name.

    The evidence a summary needs is spread over the report — the per-lap findings live in
    `per_lap`, the lap types in `laps` — and the denominator is *the laps the driver drove*: a timed
    lap the recording did not stand still inside. A crash, a restart, a cut or a lap the game
    invalidated is still a lap the driver drove, so it counts; a lap that is not pace is still *shown* (that
    rule does not change), it is just not the denominator of a statement about their driving.

    Laps whose findings the report could not price (`costs_meaningful` is false: the recording
    stalled or jumped inside them) count towards the laps but contribute no time: a +160 s "cost"
    measured across a restart cut is arithmetic, not a mistake.
    """
    entries = {int(entry.get("number") or 0): entry for entry in (report.get("per_lap") or [])
               if isinstance(entry, Mapping)}
    numbers = set()
    for lap in report.get("laps") or []:
        if not isinstance(lap, Mapping) or lap.get("type") != "timed":
            continue
        if str(lap.get("not_a_lap") or "").startswith("the recording stood still"):
            continue                      # a stall is not driving: it has no pace to repeat
        numbers.add(int(lap.get("number") or 0))
    flags_by_lap = {number: list(entries[number].get("flags") or [])
                    for number in sorted(numbers) if number in entries}
    priced = {number for number, entry in entries.items()
              if entry.get("costs_meaningful") is not False}
    return repeated_mistakes(flags_by_lap, of=len(numbers), table=table,
                             cost_laps=priced & numbers)


def explain(lap_path: str | Path, reference_path: str | Path | None = None, *,
            track_length_m: float = 0.0) -> MistakeReport:
    lap = load_lap(lap_path)
    reference = load_lap(reference_path) if reference_path is not None else None
    return analyse(lap, reference, track_length_m=track_length_m)


def _print(report: MistakeReport) -> None:
    print(f"lap {report.lap_number}: {len(report.flags)} flag(s), {len(report.high)} high confidence")
    for flag in report.flags:
        cost = "" if flag.cost_s is None else f"  cost {flag.cost_s:+.3f} s"
        print(f"  [{flag.confidence:6s}] {flag.kind:12s} {flag.start_m:8.1f}-{flag.end_m:8.1f} m "
              f"({flag.duration_s:5.2f} s){cost}")
        print(f"           {flag.cause}")
    for pause in report.pauses:
        print(f"  [pause ] {pause.start_m:8.1f}-{pause.end_m:8.1f} m  gap {pause.gap_s:6.2f} s, "
              f"{pause.covered_m:5.1f} m covered")
    for line in report.unsupported:
        print(f"  [skip  ] {line}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Explain the mistakes on one recorded lap.")
    parser.add_argument("lap", help="laps/lap_NNN.csv of the lap to explain")
    parser.add_argument("reference", nargs="?", help="laps/lap_NNN.csv of the reference lap")
    parser.add_argument("--track-length", type=float, default=0.0)
    args = parser.parse_args(argv)
    _print(explain(args.lap, args.reference, track_length_m=args.track_length))
    return 0


if __name__ == "__main__":
    sys.exit(main())
