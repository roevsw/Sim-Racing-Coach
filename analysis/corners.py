"""Corner detection and numbering from the driven line (CONTRACT.md §6).

A corner is not a property of a track in the abstract: it is a place where the *driven line* turns,
and the driver has to do something about it.  This module reads the line the car actually drove —
`x_m`/`z_m` against `lap_dist_m` — and reduces it to a signed curvature profile, then to numbered
corners with entry / apex / exit distances in metres along `lap_dist_m`.

Three decisions carry the whole design:

1. **Curvature comes from the line, at 1 m, not from the samples.**  Rows arrive at ~45 Hz, so the
   spacing in distance changes with speed (0.7 m in the slow corners, 3 m at 290 km/h) and the
   position channels carry ~0.5 m of jitter.  Every lap is therefore resampled onto a 1 m grid and
   differentiated with a Savitzky–Golay kernel (3rd order, 31 m window), which is a local cubic fit:
   it returns the first and second derivative of the *fitted* line, not of the samples.  Measured on
   the 2026-11-29 Nordschleife recording, that curvature has correlation 0.984 with the game's own
   `yaw_rate_dps / speed` (which the same recording lets us check for free) and residual 0.001 /m —
   i.e. the position channel is only trusted where it agrees with the physics the game publishes.

2. **Numbering is keyed by distance, and detected once.**  Corners are found on the *canonical line*
   of the session — the per-metre median of the position of every complete lap (§6: "detected once …
   from the median line of all laps in that session") — and every lap is then mapped onto those
   stored corners by distance band.  A slower lap, a lap with a pause, or an out-lap that took the
   pit lane cannot renumber the track, and nothing here goes through a row index.

3. **A kink is not a corner, by geometry, not by car.**  A candidate has to hold four things: a peak
   radius of at most `radius_on_m`, at least `min_heading_deg` of heading change over its own region,
   at least `min_length_m` of arc length, and a prominence of at least `min_prominence` of its peak
   curvature above the two saddles that bound it.  The prominence test is what merges a double apex
   into one corner and what throws away the flat-out kinks that survive the radius test.  All four
   thresholds are in metres and 1/m: no wheelbase, no grip level, no track name.

Nothing in this module knows the track, the game or the car.  When the position channels are empty
the curvature is rebuilt from `yaw_rate_dps` and `speed_kmh` (§13 D4: a lap with no position still
produces corners), and when that is empty too the module says so in `unsupported` instead of
returning a plausible-looking zero (§13 D2).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Mapping, Sequence

import numpy as np

try:  # the repo's shared types (§12: analysis imports core)
    from core.contract import Corner
except ImportError:  # pragma: no cover - keeps the module importable outside the repo
    @dataclass(slots=True)
    class Corner:  # type: ignore[no-redef]
        corner_id: str
        number: int
        name: str | None
        section: str | None
        direction: str
        start_m: float
        apex_m: float
        end_m: float
        zones: dict[str, tuple[float, float]]
        source: str = "auto"


# --------------------------------------------------------------------------------------
# Parameters — metres and 1/m only (nothing here is about one car or one track)
# --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class CornerParams:
    """Every threshold of the detector, in metres or 1/m."""

    step_m: float = 1.0                     # resampling step along lap_dist_m
    smooth_window_m: float = 31.0           # Savitzky–Golay window on the 1 m grid
    poly_order: int = 3                     # local cubic: keeps a 50 m radius round at 31 m
    radius_on_m: float = 400.0              # a corner's tightest radius must be at most this
    radius_off_m: float = 700.0             # hysteresis: the curvature has to fall this far to end
    radius_merge_m: float = 250.0           # ... and this far for two same-sign peaks to be two corners
    min_heading_deg: float = 8.0            # total direction change of the corner
    min_length_m: float = 15.0              # arc length of the corner
    min_peak_separation_m: float = 15.0     # two curvature peaks closer than this are one corner
    min_prominence: float = 0.15            # peak above both bounding saddles, as a fraction of it
    plateau_tolerance: float = 0.05         # maxima closer than this in |kappa| are one flat top
    brake_on: float = 0.05                  # brake pedal counts as applied from here
    brake_lookback_m: float = 400.0         # how far back the braking point may lie
    exit_throttle: float = 0.95             # throttle counts as restored from here
    exit_lookahead_m: float = 200.0         # how far forward the exit point may lie
    apex_zone_min_m: float = 10.0           # half-width floor of the apex zone
    apex_zone_curvature: float = 0.75       # ... or where curvature is still 75 % of its peak
    flat_throttle: float = 0.97             # "flat out": throttle never drops below this ...
    flat_brake: float = 0.05                # ... and the brake is never touched
    flat_speed_dip_kmh: float = 3.0         # ... and speed does not dip below entry/exit by this
    section_gap_m: float = 250.0            # corners further apart than this start a new section
    complete_lap_fraction: float = 0.90     # a lap has to cover this much of the length to count
    band_margin_m: float = 30.0             # distance band a lap maps onto a stored corner through
    min_curvature_points: int = 50          # below this the profile is not trusted
    min_speed_for_yaw_kmh: float = 10.0     # yaw/curvature is undefined at walking pace


#: Channels the detector reads, and what it does without each one.
_POSITION_CHANNELS = ("x_m", "z_m")


# --------------------------------------------------------------------------------------
# Reading a lap onto a 1 m grid
# --------------------------------------------------------------------------------------

@dataclass
class LapGrid:
    """One lap resampled onto a uniform distance grid, plus what the resampling skipped."""

    number: int | None
    s: np.ndarray                          # grid positions, metres
    channels: dict[str, np.ndarray]        # same length as `s`, NaN where the lap has no value
    length_m: float
    coverage: float                        # fraction of [0, length_m) the lap actually drove
    step_m: float
    source_rows: int

    def channel(self, name: str) -> np.ndarray:
        return self.channels.get(name, np.full(len(self.s), np.nan))


def _floats(rows: Sequence[Mapping[str, object]], name: str) -> np.ndarray:
    # LOCAL FIX L47: rows that are columns already (`laps.read.ColumnRows`) hand the channel over
    column = getattr(rows, "column", None)
    if column is not None:
        return column(name)
    out = np.empty(len(rows), dtype=float)
    for i, row in enumerate(rows):
        value = row.get(name)
        out[i] = np.nan if value is None or value == "" else float(value)  # type: ignore[arg-type]
    return out


def _interp(s: np.ndarray, values: np.ndarray, grid: np.ndarray) -> np.ndarray:
    """Linear interpolation onto `grid`; NaN where the source has no usable value."""
    good = np.isfinite(values)
    if good.sum() < 2:
        return np.full(grid.shape, np.nan)
    sg, vg = s[good], values[good]
    out = np.interp(grid, sg, vg, left=np.nan, right=np.nan)
    return out


def lap_grid(
    rows: Sequence[Mapping[str, object]],
    *,
    number: int | None = None,
    length_m: float | None = None,
    params: CornerParams = CornerParams(),
) -> LapGrid:
    """Resample one lap's rows onto a `step_m` grid in `lap_dist_m`.

    Rows that do not advance the distance are dropped (a standing car writes the same distance
    again), and so are jumps longer than a few rows can explain — the out-lap of the 2026-11-29
    recording opens with the car in the pit box at 871.9 m and jumps to the pit exit at 297.6 m,
    which is not a corner.  A lap that ends by crossing the line and wrapping back to 0 keeps only
    the part before the crossing, which is what the lap file means.
    """
    if not rows:
        return LapGrid(number, np.zeros(0), {}, 0.0, 0.0, params.step_m, 0)
    s_raw = _floats(rows, "lap_dist_m")
    finite = np.isfinite(s_raw)
    if finite.sum() < 2:
        return LapGrid(number, np.zeros(0), {}, 0.0, 0.0, params.step_m, len(rows))

    ds = np.diff(s_raw)
    # a row at the same distance adds nothing; a jump is a discontinuity, not a driven metre
    jump_limit = max(50.0, 20.0 * params.step_m)
    keep = np.concatenate([[True], np.isfinite(ds) & (ds > 0.0) & (ds < jump_limit)])
    idx = np.flatnonzero(keep & finite)
    if idx.size < 2:
        return LapGrid(number, np.zeros(0), {}, 0.0, 0.0, params.step_m, len(rows))
    s = s_raw[idx]

    seen_length = float(s[-1])
    total = float(length_m) if length_m and length_m > 0 else seen_length
    if total <= 0:
        return LapGrid(number, np.zeros(0), {}, 0.0, 0.0, params.step_m, len(rows))
    n = int(round(total / params.step_m))
    grid = np.arange(n, dtype=float) * params.step_m

    channels: dict[str, np.ndarray] = {}
    for name in ("x_m", "z_m", "speed_kmh", "yaw_rate_dps", "throttle", "brake", "steering",
                 "gear", "long_g", "lat_g", "t_s", "rpm"):
        if name in (rows[0] if rows else {}):
            channels[name] = _interp(s, _floats(rows, name)[idx], grid)
    coverage = float(np.isfinite(_interp(s, np.ones_like(s), grid)).mean())
    return LapGrid(number, grid, channels, total, coverage, params.step_m, len(rows))


# --------------------------------------------------------------------------------------
# Curvature
# --------------------------------------------------------------------------------------

def _sg_coefficients(half: int, order: int, deriv: int) -> np.ndarray:
    """Savitzky–Golay kernel for the `deriv`-th derivative at the centre of the window.

    The kernel is the row of the pseudo-inverse of the Vandermonde matrix, scaled by `deriv!`:
    convolving with it is a least-squares local polynomial fit whose value at the window centre is
    the smoothed derivative.  Built numerically so the window and the order stay parameters.
    """
    x = np.arange(-half, half + 1, dtype=float)
    vander = np.vander(x, order + 1, increasing=True)
    return np.linalg.pinv(vander)[deriv] * math.factorial(deriv)


def _sg_filter(y: np.ndarray, half: int, order: int, deriv: int, *, wrap: bool) -> np.ndarray:
    kernel = _sg_coefficients(half, order, deriv)[::-1]
    mode = "wrap" if wrap else "edge"
    padded = np.pad(y, half, mode=mode)
    return np.convolve(padded, kernel, mode="valid")


def curvature_from_position(
    x: np.ndarray,
    z: np.ndarray,
    *,
    step_m: float = 1.0,
    window_m: float = 31.0,
    poly_order: int = 3,
    wrap: bool = True,
) -> np.ndarray:
    """Signed curvature dψ/ds of the driven line, 1/m.  Positive = turning left.

    With x east and z north, ψ = atan2(ż, ẋ) and κ = (ẋ z̈ − ż ẍ) / (ẋ² + ż²)^(3/2), taken from the
    Savitzky–Golay fits of both derivatives so the second derivative is not differentiated noise.
    """
    x = np.asarray(x, dtype=float)
    z = np.asarray(z, dtype=float)
    out = np.full(x.shape, np.nan)
    good = np.isfinite(x) & np.isfinite(z)
    if good.sum() < max(8, int(window_m / step_m)):
        return out
    # fill interior gaps so a missing sample does not poison the window, then restore the mask
    xg, zg = x.copy(), z.copy()
    if not good.all():
        idx = np.arange(x.size)
        xg[~good] = np.interp(idx[~good], idx[good], x[good])
        zg[~good] = np.interp(idx[~good], idx[good], z[good])
    half = max(1, int(round(window_m / step_m / 2.0)))
    dx = _sg_filter(xg, half, poly_order, 1, wrap=wrap)
    dz = _sg_filter(zg, half, poly_order, 1, wrap=wrap)
    ddx = _sg_filter(xg, half, poly_order, 2, wrap=wrap)
    ddz = _sg_filter(zg, half, poly_order, 2, wrap=wrap)
    speed2 = dx * dx + dz * dz
    with np.errstate(divide="ignore", invalid="ignore"):
        kappa = (dx * ddz - dz * ddx) / np.power(speed2, 1.5)
        kappa = np.where(speed2 > 1e-12, kappa, np.nan)
        # a stationary car reports a position but no direction: there is no curvature there
        kappa = np.where(np.abs(dx) + np.abs(dz) < 1e-9, np.nan, kappa)
    out[good] = kappa[good]
    return out


def curvature_from_yaw(
    yaw_rate_dps: np.ndarray,
    speed_kmh: np.ndarray,
    *,
    min_speed_kmh: float = 10.0,
) -> np.ndarray:
    """Curvature from the game's own yaw rate: κ = ω / v (1/m).  Positive = turning left.

    This is the fallback of §13 D4 (no position channels) and the cross-check of the primary path.
    Below `min_speed_kmh` the ratio is not a curvature — a stationary car can yaw — so it is NaN.
    """
    yaw = np.asarray(yaw_rate_dps, dtype=float)
    speed = np.asarray(speed_kmh, dtype=float)
    v = speed / 3.6
    out = np.full(yaw.shape, np.nan)
    ok = np.isfinite(yaw) & np.isfinite(speed) & (speed >= min_speed_kmh) & (v > 0)
    out[ok] = np.deg2rad(yaw[ok]) / v[ok]
    return out


# --------------------------------------------------------------------------------------
# Curvature profile -> corners
# --------------------------------------------------------------------------------------

def _prune_peaks(kappa: np.ndarray, peaks: Sequence[int], k_merge: float, min_prominence: float,
                 min_separation: int) -> list[int]:
    """Merge peaks that are not corners in their own right, worst first.

    A curvature maximum is only a corner if it *stands out* from the bend it sits in.  Two peaks of
    the same sign are the same corner when the car never stops turning between them: the saddle on
    the watershed between them is at or above `k_merge` (a double apex, a bend that tightens).
    Otherwise they are two corners, however shallow the shallower one is.

    **The same sign of κ is not the same bend, and that distinction is the whole difference between
    a detector and a coin toss.**  The saddle test is what says so: the two 50 m semicircles of the
    stadium circuit are separated by 300 m of straight, where |κ| is 0, so they are two corners,
    and on the 2026-11-29 Nordschleife lap the 200 m and 50 m bends either side of a straight are
    two corners as well.  Reading "both turn left" as "same corner" let the shallower peak of such
    a pair be deleted as its neighbour's partner, and the shallower of two *identical* semicircles
    is decided by the 16th digit of `np.linalg.pinv` — the number of corners of a perfectly
    symmetric circuit then depended on the numpy build (2 here on 2.5.3, 1 on the rig's 2.5.5).
    Peak, partner and the choice of which to drop are now all confined to one bend.

    The shallower peak is merged away — never dropped: its heading change ends up inside the corner
    that survives, which is why a 94-degree bend at 2 914 m of the Nordschleife stops being an
    orphan and becomes part of the corner it belongs to.  Peaks of opposite sign are never merged.
    """
    magnitude = np.abs(kappa)
    current = list(peaks)

    def partners(i: int) -> list[int]:
        """Neighbours of `current[i]` that are peaks in the *same bend* (same sign, saddle ≥ k_merge)."""
        out = []
        for j in (i - 1, i + 1):
            if not 0 <= j < len(current):
                continue
            if kappa[current[j]] * kappa[current[i]] <= 0:
                continue
            if magnitude[bounds[max(i, j)]] < k_merge:
                continue        # a straight between them: two bends, never one corner
            out.append(j)
        return out

    bounds: list[int] = []
    while len(current) > 1:
        bounds = _watershed(kappa, current)
        worst: tuple[float, int] | None = None
        for i, peak in enumerate(current):
            same = partners(i)
            if not same:
                continue
            saddle = max(float(magnitude[bounds[max(i, j)]]) for j in same)
            peak_mag = float(magnitude[peak])
            if peak_mag <= 0:
                continue
            prominence = (peak_mag - saddle) / peak_mag
            if worst is None or prominence < worst[0]:
                worst = (prominence, i)
        if worst is None:
            break
        index = worst[1]
        same = partners(index)
        if not same:
            break
        partner = min(same, key=lambda j: abs(kappa[current[j]]))
        drop = index if abs(kappa[current[index]]) <= abs(kappa[current[partner]]) else partner
        del current[drop]
    return current


def _plateau_peaks(magnitude: np.ndarray, minimum: float, separation: int,
                   *, tolerance: float = 0.05, closed: bool = False) -> list[int]:
    """Centres of the plateaus on which |κ| is a local maximum at or above `minimum`.

    A constant-radius bend has a *flat top*, and on a flat top "the largest sample" is whichever
    sample the rounding favoured: comparing neighbours with `>` hands one 157 m semicircle six to
    fourteen "maxima" whose positions are decided by the last bits of the Savitzky–Golay kernel,
    and which of them survives the pruning below then depends on the 16th digit of the pinv.  So
    every maximum is found with both comparisons *non-strict* and the maxima are then collapsed:
    two maxima are one plateau while the profile between them never dips below `1 - tolerance` of
    the shallower of the two.  The plateau is represented by the **middle of its extent**, a
    position, not by its largest sample — that is what makes the apex a property of the geometry.

    `closed` reads the profile as a lap: index n-1 is followed by 0.  The profile is cut at its
    quietest sample before the plateaus are measured, so a bend that runs through the start line
    is one plateau and not two fragments.

    `min_peak_separation_m` is applied afterwards, deepest plateau first, so two plateaus closer
    together than that stay one corner (a double apex of a very short chicane).
    """
    n = magnitude.size
    if n < 3:
        return []
    offset = 0
    work = magnitude
    if closed:
        offset = int(np.argmin(magnitude))
        work = np.roll(magnitude, -offset)
        previous, following = np.roll(work, 1), np.roll(work, -1)
    else:
        # the ends of an open profile have no neighbour on one side and are not maxima
        previous = np.concatenate([[np.inf], work[:-1]])
        following = np.concatenate([work[1:], [np.inf]])
    candidates = np.flatnonzero((work >= minimum) & (work >= previous) & (work >= following))
    groups: list[list[float]] = []          # [lo, hi, value]
    for index in sorted(candidates.tolist(), key=lambda k: (-work[k], k)):
        for group in groups:
            lo, hi = int(min(group[0], index)), int(max(group[1], index))
            dip = float(work[lo:hi + 1].min())
            if dip >= (1.0 - tolerance) * min(float(work[index]), group[2]):
                group[0], group[1] = lo, hi
                group[2] = max(group[2], float(work[index]))
                break
        else:
            groups.append([index, index, float(work[index])])
    ranked = sorted(((value, int((int(lo) + int(hi)) // 2)) for lo, hi, value in groups),
                    key=lambda pair: (-pair[0], pair[1]))
    kept: list[int] = []
    for _, centre in ranked:
        if all(min(abs(centre - other), n - abs(centre - other)) >= separation for other in kept):
            kept.append(centre)
    return sorted((centre + offset) % n for centre in kept)


def _watershed(kappa: np.ndarray, peaks: Sequence[int]) -> list[int]:
    """Boundaries between consecutive peaks: the saddle, or the zero crossing of the curvature.

    A left–right–left sequence splits where κ changes sign; two lefts split where |κ| is smallest.
    """
    bounds = [0]
    for left, right in zip(peaks, peaks[1:]):
        segment = kappa[left:right + 1]
        if kappa[left] * kappa[right] < 0:
            flips = np.flatnonzero(np.sign(segment) != np.sign(kappa[left]))
            bounds.append(left + int(flips[0]) if flips.size else (left + right) // 2)
        else:
            bounds.append(left + int(np.argmin(np.abs(segment))))
    bounds.append(kappa.size - 1)
    return bounds


def _walk(kappa: np.ndarray, start: int, step: int, limit: int, floor: float) -> int:
    """Walk from `start` while |κ| stays at or above `floor`, not past `limit`."""
    i = start
    while 0 < i < kappa.size - 1 and (i + step) != limit:
        if abs(kappa[i + step]) < floor:
            break
        i += step
    return i


@dataclass
class _Candidate:
    peak: int
    lo: int
    hi: int
    start: int = 0
    end: int = 0
    heading_deg: float = 0.0
    length_m: float = 0.0
    prominence: float = 0.0
    radius_m: float = float("inf")
    reject: str | None = None


def _measure(kappa: np.ndarray, s: np.ndarray, peaks: Sequence[int], bounds: Sequence[int],
             params: CornerParams) -> list[_Candidate]:
    """Turn peaks into candidates with the four geometric measures and a rejection reason."""
    out: list[_Candidate] = []
    k_off = 1.0 / params.radius_off_m
    magnitude = np.abs(kappa)
    for i, peak in enumerate(peaks):
        lo, hi = bounds[i], bounds[i + 1]
        # a constant-radius bend has a flat top, and on a flat top "the first local maximum" is just
        # whichever sample the fit noise favoured: take the middle of the near-maximum run instead
        plateau = magnitude >= 0.98 * magnitude[peak]
        first, last = peak, peak
        while first > lo and plateau[first - 1]:
            first -= 1
        while last < hi and plateau[last + 1]:
            last += 1
        if last > first:
            peak = (first + last) // 2
        start = _walk(kappa, peak, -1, lo, k_off)
        end = _walk(kappa, peak, +1, hi, k_off)
        total = float(np.nansum(kappa[start:end + 1]) * params.step_m)
        length = float(s[end] - s[start])
        saddle = max(magnitude[lo], magnitude[hi])
        peak_mag = float(magnitude[peak])
        cand = _Candidate(
            peak=peak, lo=lo, hi=hi, start=start, end=end,
            heading_deg=abs(math.degrees(total)),
            length_m=length,
            prominence=(peak_mag - saddle) / peak_mag if peak_mag > 0 else 0.0,
            radius_m=(1.0 / peak_mag) if peak_mag > 0 else float("inf"),
        )
        if cand.radius_m > params.radius_on_m:
            cand.reject = "radius"
        elif cand.length_m < params.min_length_m:
            cand.reject = "length"
        elif cand.heading_deg < params.min_heading_deg:
            cand.reject = "heading"
        elif cand.prominence < params.min_prominence:
            cand.reject = "prominence"
        out.append(cand)
    return out


def _apply_hysteresis(kappa: np.ndarray, params: CornerParams, *, closed: bool = True) -> list[int]:
    """Peaks on the curvature profile at the entry threshold, ignoring sign changes of the line."""
    half = max(1, int(round(params.smooth_window_m / params.step_m / 2.0)))
    magnitude = np.abs(kappa)
    # a second, wider pass on |κ| only: the sign flips are handled by the watershed, and smoothing
    # the magnitude keeps a tight left-right from being shortened on both sides by the same jitter
    smooth = _sg_filter(np.nan_to_num(magnitude, nan=0.0), half, 2, 0, wrap=True)
    return _plateau_peaks(smooth, 1.0 / params.radius_on_m,
                          max(1, int(round(params.min_peak_separation_m / params.step_m))),
                          tolerance=params.plateau_tolerance, closed=closed)


def detect_from_curvature(
    kappa: np.ndarray,
    s: np.ndarray,
    params: CornerParams = CornerParams(),
    *,
    closed: bool = True,
) -> tuple[list[_Candidate], list[_Candidate], dict]:
    """Split a curvature profile into corners, rejected kinks, and the counts of the funnel.

    The funnel is the audit trail requirement (b) needs: how many curvature maxima the line has,
    how many of them are part of a bend that never ends (merged), how many fail the significance
    test outright (rejected), and what is left (numbered).

    `closed` says the profile is a lap and not an open strip: a lap's last sample is followed by
    its first, so a bend that runs through the start line has two maxima on it, one at each end of
    the array, and the peak finder must not read that cut as the end of two corners.
    """
    kappa = np.asarray(kappa, dtype=float)
    stats = {"curvature_points": int(np.isfinite(kappa).sum()), "peaks": 0, "merged": 0,
             "rejected": 0, "numbered": 0}
    if kappa.size < params.min_curvature_points or np.isfinite(kappa).sum() < params.min_curvature_points:
        return [], [], stats
    filled = np.where(np.isfinite(kappa), kappa, 0.0)
    peaks = _apply_hysteresis(filled, params, closed=closed)
    stats["peaks"] = len(peaks)
    peaks = _prune_peaks(filled, peaks, 1.0 / params.radius_merge_m, params.min_prominence,
                         max(1, int(round(params.min_peak_separation_m / params.step_m))))
    stats["merged"] = stats["peaks"] - len(peaks)
    if not peaks:
        return [], [], stats
    bounds = _watershed(filled, peaks)
    candidates = _measure(filled, s, peaks, bounds, params)
    kept = [c for c in candidates if c.reject is None]
    rejected = [c for c in candidates if c.reject is not None]
    stats["rejected"] = len(rejected)
    stats["numbered"] = len(kept)
    return kept, rejected, stats


# --------------------------------------------------------------------------------------
# Corner windows: entry (braking), apex, exit
# --------------------------------------------------------------------------------------

def _index_at(s: np.ndarray, distance: float) -> int:
    return int(np.clip(np.searchsorted(s, distance), 0, len(s) - 1))


def _brake_point(s: np.ndarray, brake: np.ndarray, turn_in: int, floor_idx: int,
                 params: CornerParams) -> int:
    """Where the braking that ends at this corner began, or `turn_in` if the car never brakes.

    The braking point is the start of the braking episode that ends at (or just before) the turn-in,
    searched back at most `brake_lookback_m` and never before the previous corner's exit.  When no
    brake is applied anywhere in that window the corner is flat out and `turn_in` is the honest
    answer — the docstring above has always said so, but the loop used to walk back to the floor
    regardless, which made the entry of a flat-out corner the *previous corner's exit* and turned
    its braking zone into the whole preceding straight (measured on the 2026-11-29 lap: 64 of 91
    corners braked nowhere in their window, and 76 started exactly where the previous corner ended).
    """
    if not np.isfinite(brake).any():
        return turn_in
    floor_m = max(float(s[floor_idx]), float(s[turn_in]) - params.brake_lookback_m)
    start_idx = max(floor_idx, _index_at(s, floor_m))

    def pressed(i: int) -> bool:
        return bool(np.isfinite(brake[i]) and brake[i] >= params.brake_on)

    i = turn_in
    while i > start_idx and not pressed(i):
        i -= 1
    if not pressed(i):
        return turn_in
    while i > start_idx and pressed(i - 1):
        i -= 1
    return i


def _exit_point(s: np.ndarray, throttle: np.ndarray, turn_out: int, ceil_idx: int,
                params: CornerParams) -> int:
    """Where the driver is back to full throttle after the corner, or the limit."""
    if not np.isfinite(throttle).any():
        return turn_out
    limit_m = min(float(s[ceil_idx]), float(s[turn_out]) + params.exit_lookahead_m)
    stop = min(ceil_idx, _index_at(s, limit_m))
    i = turn_out
    while i < stop:
        if throttle[i] >= params.exit_throttle:
            return i
        i += 1
    return stop


# --------------------------------------------------------------------------------------
# Session-level entry points
# --------------------------------------------------------------------------------------

@dataclass
class CornerSet:
    """The corners of one session, with the evidence they were found on.

    `corners` is what CONTRACT.md §6 stores in the track model; everything else is the audit trail
    the driver (and the report) needs to see why a stretch of road is or is not a numbered corner.
    """

    corners: list[Corner] = field(default_factory=list)
    evidence: dict[str, dict] = field(default_factory=dict)
    kinks: list[dict] = field(default_factory=list)
    sections: list[dict] = field(default_factory=list)
    length_m: float = 0.0
    method: str = "position"
    reference_lap: int | None = None
    unsupported: list[str] = field(default_factory=list)
    params: dict = field(default_factory=dict)

    def __len__(self) -> int:
        return len(self.corners)

    def numbers(self) -> list[int]:
        return [c.number for c in self.corners]

    def find(self, distance_m: float) -> Corner | None:
        """The corner whose window contains `distance_m` (modulo the track length)."""
        if not self.corners or self.length_m <= 0:
            return None
        d = distance_m % self.length_m
        for corner in self.corners:
            if corner.start_m <= d <= corner.end_m:
                return corner
        return None

    def evidence_for(self, number: int) -> dict:
        for corner in self.corners:
            if corner.number == number:
                return self.evidence.get(corner.corner_id, {})
        return {}


def _normalise_laps(
    laps: Mapping[int | None, Sequence[Mapping[str, object]]] | Sequence[Sequence[Mapping[str, object]]],
) -> list[tuple[int | None, Sequence[Mapping[str, object]]]]:
    if isinstance(laps, Mapping):
        return [(int(k) if k is not None else None, v) for k, v in laps.items()]
    out: list[tuple[int | None, Sequence[Mapping[str, object]]]] = []
    for i, rows in enumerate(laps, start=1):
        out.append((i, rows))
    return out


def _median_line(grids: Sequence[LapGrid], clip_m: float = 5.0) -> tuple[np.ndarray, float]:
    """The canonical line: per metre, the mean of the laps that agree with the median.

    §6 says "the median line of all laps in that session", and the median is what makes the line
    robust: a lap that ran wide, cut a corner or came down the pit lane must not drag the track with
    it.  But a strict median over three laps returns *one lap's own noisy samples* (the middle of
    three values is one of them), so the curvature of that line keeps the ~0.5 m position jitter of a
    single lap and invents corners on the straights — measured here, the strict median of laps 1–3
    gave 126 corners where the mean gave far fewer, and which count came out depended on how many
    laps the session happened to hold.  So the median decides *which* laps count at each metre
    (those within `clip_m` of it, which is the robust part) and the mean of those laps sets the
    position (which is the part that averages the jitter down as 1/sqrt(n)).
    """
    n = grids[0].s.size
    stack_x = np.vstack([np.resize(g.channel("x_m"), n) for g in grids])
    stack_z = np.vstack([np.resize(g.channel("z_m"), n) for g in grids])
    x = np.full(n, np.nan)
    z = np.full(n, np.nan)
    with np.errstate(all="ignore"):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", category=RuntimeWarning)
            med_x = np.nanmedian(stack_x, axis=0)
            med_z = np.nanmedian(stack_z, axis=0)
            keep = (np.abs(stack_x - med_x) <= clip_m) & (np.abs(stack_z - med_z) <= clip_m)
            keep &= np.isfinite(stack_x) & np.isfinite(stack_z)
            count = keep.sum(axis=0)
            x = np.where(count > 0, np.nansum(np.where(keep, stack_x, 0.0), axis=0) / np.maximum(count, 1), np.nan)
            z = np.where(count > 0, np.nansum(np.where(keep, stack_z, 0.0), axis=0) / np.maximum(count, 1), np.nan)
            lonely = count == 0
            x[lonely] = med_x[lonely]
            z[lonely] = med_z[lonely]
    return np.vstack([x, z]), grids[0].step_m


def _pick_reference(grids: Sequence[LapGrid]) -> LapGrid:
    """The lap the input channels (brake, throttle) are taken from: the fastest complete lap.

    Speed is the only evidence of pace that does not need the lap timing, so the lap with the
    highest 90th percentile speed wins; ties break on the lap number for determinism.
    """
    def pace(grid: LapGrid) -> tuple[float, int]:
        v = grid.channel("speed_kmh")
        v = v[np.isfinite(v)]
        score = float(np.percentile(v, 90)) if v.size else -1.0
        return (score, -(grid.number or 0))

    return max(grids, key=pace)


def detect_session(
    laps: Mapping[int | None, Sequence[Mapping[str, object]]] | Sequence[Sequence[Mapping[str, object]]],
    *,
    track_length_m: float = 0.0,
    game: str = "unknown",
    track: str = "unknown",
    layout: str = "unknown",
    params: CornerParams = CornerParams(),
    closed: bool = True,
) -> CornerSet:
    """Find and number the corners of a session from the driven line.

    `laps` are lap-file rows (dicts with the CONTRACT.md §2 columns), keyed by lap number or in
    order.  Numbering is by increasing `apex_m`, so corner 1 is the first corner after the start
    line; a corner that spans the start line is measured whole (the ring is re-cut at a straight
    before detection) and returned with `start_m` on the driver's lap and `end_m` past the lap
    length — subtract `length_m` to get the driver's distance again.  Laps shorter than
    `complete_lap_fraction` of the length do not take part in the canonical line (an in-lap says
    nothing about where the track goes) but still map onto the corners.

    `closed=False` says the rows are not a lap but an open stretch of road: then there is no
    start/finish line to re-cut at and the first and last samples are the ends of the analysis.
    """
    pairs = [(n, r) for n, r in _normalise_laps(laps) if r]
    if not pairs:
        return CornerSet(unsupported=["laps: no rows to detect corners from"],
                         params=_params_dict(params))
    length = float(track_length_m) if track_length_m and track_length_m > 0 else _length_of(pairs)
    grids = [lap_grid(rows, number=number, length_m=length, params=params) for number, rows in pairs]
    grids = [g for g in grids if len(g.s) > 0]
    if not grids:
        return CornerSet(length_m=length,
                         unsupported=["lap_dist_m: no usable distance channel, corners not detected"],
                         params=_params_dict(params))

    unsupported: list[str] = []
    complete = [g for g in grids if g.coverage >= params.complete_lap_fraction]
    usable = complete or grids
    if len(complete) < len(grids):
        skipped = [g.number for g in grids if g.coverage < params.complete_lap_fraction]
        unsupported.append(
            f"laps {skipped}: below {params.complete_lap_fraction:.0%} of {length:.0f} m, "
            "left out of the canonical line")

    reference = _pick_reference(usable)
    line, step = _median_line(usable)
    x, z = line[0], line[1]
    have_position = np.isfinite(x).mean() >= 0.5 and np.nanmax(x) - np.nanmin(x) > 50.0
    s = usable[0].s

    # The seam.  A lap is a ring, and the 1 m grid on which it is analysed is a cut through that
    # ring, at the start/finish line the driver crossed.  Everything below is a linear walk over
    # that grid, so a bend running through the cut is two fragments, one at each end of the array,
    # and the first and last corner are measured against a boundary that is not a boundary of
    # anything: on the stadium circuit below, moving the start line 78 m into a semicircle turned
    # two corners into one, and its window into a piece of the first straight.  So the ring is cut
    # again, at its quietest point in curvature — a place where the car is going straight, so no
    # corner is cut — and the corners are translated back onto the driver's lap at the end.
    shift = 0
    if closed and have_position:
        probe = curvature_from_position(x, z, step_m=step, window_m=params.smooth_window_m,
                                       poly_order=params.poly_order, wrap=True)
        quiet = np.abs(np.nan_to_num(probe, nan=np.inf))
        if np.isfinite(quiet).any():
            shift = int(np.argmin(quiet)) % max(1, probe.size)
        if shift:
            x, z = np.roll(x, -shift), np.roll(z, -shift)
            reference = _rolled(reference, shift)
            unsupported.append(
                f"seam: the lap was re-cut at {shift * step:.0f} m, its quietest point in curvature"
                f" (|kappa| = {float(abs(probe[shift])):.5f} /m), so that a corner crossing the"
                " start line is measured as one corner; corner distances below are on the driver's"
                " own lap")
    s = np.arange(x.size, dtype=float) * step

    if have_position:
        kappa = curvature_from_position(x, z, step_m=step, window_m=params.smooth_window_m,
                                        poly_order=params.poly_order, wrap=True)
        method = "position"
        yaw_kappa = curvature_from_yaw(reference.channel("yaw_rate_dps"), reference.channel("speed_kmh"),
                                       min_speed_kmh=params.min_speed_for_yaw_kmh)
        both = np.isfinite(kappa) & np.isfinite(yaw_kappa)
        if both.sum() > 10:
            correlation = float(np.corrcoef(kappa[both], yaw_kappa[both])[0, 1])
            unsupported.append(f"cross-check: position curvature vs yaw_rate/v, r = {correlation:.3f}")
    else:
        kappa = curvature_from_yaw(reference.channel("yaw_rate_dps"), reference.channel("speed_kmh"),
                                   min_speed_kmh=params.min_speed_for_yaw_kmh)
        method = "yaw"
        unsupported.append("position: x_m/z_m empty or degenerate, curvature from yaw_rate_dps/speed_kmh")
        if not np.isfinite(kappa).any():
            unsupported.append("yaw_rate_dps/speed_kmh: empty too, corners cannot be detected")
            return CornerSet(length_m=length, method=method, reference_lap=reference.number,
                             unsupported=unsupported, params=_params_dict(params))

    kept, rejected, funnel = detect_from_curvature(kappa, s, params, closed=closed)

    unsupported.append(
        "corner funnel: {peaks} curvature maxima above {kappa_on:.5f} /m (radius {radius:.0f} m)"
        " -> {merged} merged into a neighbouring bend -> {rejected} rejected as kinks ->"
        " {numbered} numbered".format(kappa_on=1.0 / params.radius_on_m, radius=params.radius_on_m,
                                     **funnel))
    if not kept:
        unsupported.append("curvature: no stretch met the corner criteria")
        return CornerSet(length_m=length, method=method, reference_lap=reference.number,
                         unsupported=unsupported, params=_params_dict(params))

    corners, evidence = _build_windows(kept, kappa, s, reference, params,
                                       game=game, track=track, layout=layout)
    kinks = [
        {
            "at_m": round(float(s[(c.start + c.end) // 2]), 1),
            "radius_m": None if not math.isfinite(c.radius_m) else round(c.radius_m, 1),
            "heading_deg": round(c.heading_deg, 1),
            "length_m": round(c.length_m, 1),
            "prominence": round(c.prominence, 3),
            "reason": c.reject,
        }
        for c in rejected
    ]
    corner_set = CornerSet(corners=corners, evidence=evidence, kinks=kinks, length_m=length,
                           method=method, reference_lap=reference.number,
                           unsupported=unsupported, params=_params_dict(params))
    _attach_flat_out(corner_set, reference, params)
    if shift:
        corner_set.corners, corner_set.evidence = _recut_back(
            corner_set.corners, corner_set.evidence, shift * step, length,
            game=game, track=track, layout=layout)
        for kink in corner_set.kinks:
            kink["at_m"] = round((float(kink["at_m"]) + shift * step) % length, 1)
    corner_set.sections = _sections(corner_set.corners, params)
    return corner_set


def detect_lap(
    rows: Sequence[Mapping[str, object]],
    *,
    number: int | None = 1,
    track_length_m: float = 0.0,
    game: str = "unknown",
    track: str = "unknown",
    layout: str = "unknown",
    params: CornerParams = CornerParams(),
    closed: bool = True,
) -> CornerSet:
    """Corners of a single lap — the live case, where no other lap exists yet."""
    return detect_session({number: rows}, track_length_m=track_length_m, game=game, track=track,
                          layout=layout, params=params, closed=closed)


def corners_for_lap(corner_set: CornerSet, rows: Sequence[Mapping[str, object]],
                    *, params: CornerParams = CornerParams()) -> list[Corner]:
    """The stored corners a given lap actually drove, in number order.

    Numbering is keyed by distance, so this is a band test and not a re-detection: an out-lap that
    took the pit lane still gets corner 7 at 4 180 m, and a lap recorded on another line cannot
    renumber the track (§6).  A corner is included when its window, widened by `band_margin_m`,
    meets the distance the lap covers.
    """
    if not corner_set.corners or not rows:
        return []
    s = _floats(rows, "lap_dist_m")
    s = s[np.isfinite(s)]
    if s.size < 2:
        return []
    low, high = float(s.min()), float(s.max())
    margin = params.band_margin_m
    out = []
    for corner in corner_set.corners:
        if corner.end_m + margin >= low and corner.start_m - margin <= high:
            out.append(corner)
    return out


# --------------------------------------------------------------------------------------
# Windows, zones, sections, flat-out label
# --------------------------------------------------------------------------------------

def _build_windows(kept: Sequence[_Candidate], kappa: np.ndarray, s: np.ndarray,
                   reference: LapGrid, params: CornerParams, *, game: str, track: str,
                   layout: str) -> tuple[list[Corner], dict[str, dict]]:
    """Turn kept curvature peaks into contract corners with entry / apex / exit and zones.

    Two passes, because the windows of neighbouring corners cannot overlap: the first finds the
    turn-in and turn-out of every corner from the curvature alone, the second grows each window out
    to the braking point behind it and the full throttle in front of it, clipped by its neighbours.
    A corner whose driver never brakes gets `start_m == turn_in_m` and an empty braking zone — the
    honest answer for a flat-out corner, not a zero.
    """
    brake = reference.channel("brake")
    throttle = reference.channel("throttle")
    speed = reference.channel("speed_kmh")
    magnitude = np.abs(kappa)

    order = sorted(kept, key=lambda c: float(s[c.peak]))
    turns_in = [c.start for c in order]
    turns_out = [c.end for c in order]
    apexes = [c.peak for c in order]

    n = len(order)
    entries: list[int] = []
    exits: list[int] = []
    for i in range(n):
        floor_idx = turns_out[i - 1] if i > 0 else 0
        ceiling = turns_in[i + 1] if i + 1 < n else len(s) - 1
        entry = _brake_point(s, brake, turns_in[i], floor_idx, params)
        exit_idx = max(_exit_point(s, throttle, turns_out[i], ceiling, params), turns_out[i])
        entries.append(entry)
        exits.append(exit_idx)
    # neighbouring windows must not cross: a lift for the next corner that starts before the previous
    # one has finished belongs to the next corner either way, and this keeps the zones a partition
    for i in range(1, n):
        entries[i] = max(entries[i], exits[i - 1])
    for i in range(n):
        exits[i] = max(exits[i], entries[i])
        apexes[i] = min(max(apexes[i], entries[i]), exits[i])

    corners: list[Corner] = []
    evidence: dict[str, dict] = {}
    for i, candidate in enumerate(order):
        apex, turn_in, turn_out = apexes[i], turns_in[i], turns_out[i]
        entry, exit_idx = entries[i], max(exits[i], entries[i])
        apex = min(max(apex, entry), max(exit_idx, entry))

        peak_mag = float(magnitude[apex])
        above = magnitude >= params.apex_zone_curvature * peak_mag
        left_hits = np.flatnonzero(above[turn_in:apex + 1])
        right_hits = np.flatnonzero(above[apex:turn_out + 1])
        left = float(s[turn_in + int(left_hits[0])]) if left_hits.size else float(s[apex])
        right = float(s[apex + int(right_hits[-1])]) if right_hits.size else float(s[apex])
        start_m = float(s[entry])
        end_m = float(s[exit_idx])
        apex_m = float(s[apex])
        apex_lo = max(min(left - params.apex_zone_min_m, apex_m), start_m)
        apex_hi = min(max(right + params.apex_zone_min_m, apex_m), end_m)
        zones = {
            "braking": (start_m, apex_lo),
            "apex": (apex_lo, apex_hi),
            "exit": (apex_hi, end_m),
        }
        number = i + 1
        corner_id = f"{game}:{track}:{layout}:{number:03d}"
        direction = "left" if float(kappa[apex]) > 0 else "right"

        window_speed = speed[entry:exit_idx + 1]
        have_speed = bool(np.isfinite(window_speed).any())
        v_min = float(np.nanmin(window_speed)) if have_speed else float("nan")
        v_min_m = float(s[entry + int(np.nanargmin(window_speed))]) if have_speed else float("nan")
        v_entry = float(speed[entry]) if np.isfinite(speed[entry]) else float("nan")
        v_exit = float(speed[exit_idx]) if np.isfinite(speed[exit_idx]) else float("nan")

        corners.append(Corner(
            corner_id=corner_id,
            number=number,
            name=None,
            section=None,
            direction=direction,
            start_m=round(start_m, 2),
            apex_m=round(apex_m, 2),
            end_m=round(end_m, 2),
            zones={k: (round(v[0], 2), round(v[1], 2)) for k, v in zones.items()},
            source="auto",
        ))
        evidence[corner_id] = {
            "number": number,
            "direction": direction,
            "entry_m": round(start_m, 1),
            "apex_m": round(apex_m, 1),
            "exit_m": round(end_m, 1),
            "turn_in_m": round(float(s[turn_in]), 1),
            "turn_out_m": round(float(s[turn_out]), 1),
            "radius_min_m": round(1.0 / peak_mag, 1) if peak_mag > 0 else None,
            "heading_change_deg": round(candidate.heading_deg, 1),
            "length_m": round(candidate.length_m, 1),
            "prominence": round(candidate.prominence, 3),
            "speed_min_kmh": None if not math.isfinite(v_min) else round(v_min, 1),
            "speed_min_m": None if not math.isfinite(v_min_m) else round(v_min_m, 1),
            "speed_entry_kmh": None if not math.isfinite(v_entry) else round(v_entry, 1),
            "speed_exit_kmh": None if not math.isfinite(v_exit) else round(v_exit, 1),
        }
    return corners, evidence


def _sections(corners: Sequence[Corner], params: CornerParams) -> list[dict]:
    """Group numbers into sections wherever the track runs straight for `section_gap_m`.

    The Nordschleife 24h layout returns over a hundred corners; a page, or a driver, needs them in
    named chunks.  The chunking is by distance only, so it follows the track and not the car.
    """
    if not corners:
        return []
    sections: list[dict] = []
    current = {"section": "S01", "start_m": corners[0].start_m, "end_m": corners[0].end_m,
               "corners": [corners[0].number]}
    for previous, corner in zip(corners, corners[1:]):
        if corner.start_m - previous.end_m > params.section_gap_m:
            sections.append(current)
            current = {"section": f"S{len(sections) + 1:02d}", "start_m": corner.start_m,
                       "end_m": corner.end_m, "corners": [corner.number]}
        else:
            current["end_m"] = corner.end_m
            current["corners"].append(corner.number)
    sections.append(current)
    return sections


def _attach_flat_out(corner_set: CornerSet, reference: LapGrid, params: CornerParams) -> None:
    """Label each corner with whether the reference lap took it flat out, and count them.

    This is a *label*, not a filter: the numbering above is geometry only, so a slower car that has
    to lift where this one did not still maps onto the same corner numbers (§6: numbering is stable,
    a later session maps onto the stored corners by distance band).  The label is what lets the
    report answer "how many of the numbered corners needed nothing from the driver".
    """
    brake = reference.channel("brake")
    throttle = reference.channel("throttle")
    s = reference.s
    flat = 0
    unknown = 0
    for corner in corner_set.corners:
        evidence = corner_set.evidence[corner.corner_id]
        i0 = _index_at(s, corner.start_m)
        i1 = _index_at(s, corner.end_m)
        window_brake = brake[i0:i1 + 1]
        window_throttle = throttle[i0:i1 + 1]
        if not np.isfinite(window_brake).any() or not np.isfinite(window_throttle).any():
            evidence["flat_out"] = None
            unknown += 1
            continue
        entry = evidence["speed_entry_kmh"]
        exit_ = evidence["speed_exit_kmh"]
        v_min = evidence["speed_min_kmh"]
        dip = np.inf
        if entry is not None and exit_ is not None and v_min is not None:
            dip = min(entry, exit_) - v_min
        is_flat = (float(np.nanmax(window_brake)) < params.flat_brake
                   and float(np.nanmin(window_throttle)) >= params.flat_throttle
                   and dip <= params.flat_speed_dip_kmh)
        evidence["flat_out"] = bool(is_flat)
        flat += int(is_flat)
    flat_kinks = 0
    for kink in corner_set.kinks:
        centre = float(kink["at_m"])
        half = max(float(kink["length_m"]), 10.0) / 2.0
        i0, i1 = _index_at(s, centre - half), _index_at(s, centre + half)
        kb, kt = brake[i0:i1 + 1], throttle[i0:i1 + 1]
        if not np.isfinite(kb).any() or not np.isfinite(kt).any():
            kink["flat_out"] = None
            continue
        kink["brake_max"] = round(float(np.nanmax(kb)), 3)
        kink["throttle_min"] = round(float(np.nanmin(kt)), 3)
        is_flat = float(np.nanmax(kb)) < params.flat_brake and float(np.nanmin(kt)) >= params.flat_throttle
        kink["flat_out"] = bool(is_flat)
        flat_kinks += int(is_flat)
    corner_set.unsupported.append(
        f"flat_out: {flat} of {len(corner_set.corners)} numbered corners were taken without brake "
        f"or lift on lap {reference.number}"
        + (f"; {unknown} unknown (no brake/throttle channel)" if unknown else ""))
    if corner_set.kinks:
        corner_set.unsupported.append(
            f"kinks: {flat_kinks} of {len(corner_set.kinks)} rejected candidates were also taken flat "
            f"out on lap {reference.number} (throttle >= {params.flat_throttle}, brake < {params.flat_brake})")


def _params_dict(params: CornerParams) -> dict:
    return {name: getattr(params, name) for name in params.__dataclass_fields__}


def _rolled(grid: LapGrid, shift: int) -> LapGrid:
    """The same lap with its start/finish line moved `shift` metres later.

    Only the *frame* of the analysis moves: the samples, the channels and the spacing are the same,
    so nothing about the car or the track changes, and the corner distances are translated back
    onto the driver's lap by `_recut_back`.
    """
    return LapGrid(
        number=grid.number,
        s=np.arange(grid.s.size, dtype=float) * grid.step_m,
        channels={name: np.roll(values, -shift) for name, values in grid.channels.items()},
        length_m=grid.length_m,
        coverage=grid.coverage,
        step_m=grid.step_m,
        source_rows=grid.source_rows,
    )


def _recut_back(corners: Sequence[Corner], evidence: Mapping[str, dict], shift_m: float,
                length_m: float, *, game: str, track: str, layout: str
                ) -> tuple[list[Corner], dict[str, dict]]:
    """Translate corners found on a re-cut lap back onto the driver's lap, and renumber them.

    Distances move by `shift_m` modulo the lap length; the length of every window and zone is
    unchanged.  A corner that crosses the driver's start line keeps `start_m` on the driver's lap
    and gets `end_m` past the lap length, so `start_m < apex_m < end_m` still holds and the corner
    is not split — the wrapped position is `end_m - length_m`.
    """
    if not shift_m or length_m <= 0:
        return list(corners), dict(evidence)
    moved: list[Corner] = []
    for corner in corners:
        start = round((float(corner.start_m) + shift_m) % length_m, 2)

        def back(distance: float) -> float:
            return round(start + (float(distance) - float(corner.start_m)), 2)

        moved.append(replace(
            corner,
            start_m=start,
            apex_m=back(corner.apex_m),
            end_m=back(corner.end_m),
            zones={name: (back(bounds[0]), back(bounds[1]))
                   for name, bounds in corner.zones.items()},
        ))
    moved.sort(key=lambda c: (float(c.start_m), float(c.apex_m)))
    out: list[Corner] = []
    translated: dict[str, dict] = {}
    for number, corner in enumerate(moved, start=1):
        corner_id = f"{game}:{track}:{layout}:{number:03d}"
        entry = dict(evidence.get(corner.corner_id, {}))
        entry["number"] = number
        entry["entry_m"] = corner.start_m
        entry["apex_m"] = corner.apex_m
        entry["exit_m"] = corner.end_m
        for key in ("turn_in_m", "turn_out_m", "speed_min_m"):
            if isinstance(entry.get(key), (int, float)):
                entry[key] = round((float(entry[key]) + shift_m) % length_m, 2)
        out.append(replace(corner, number=number, corner_id=corner_id))
        translated[corner_id] = entry
    return out, translated


def _length_of(pairs: Sequence[tuple[int | None, Sequence[Mapping[str, object]]]]) -> float:
    best = 0.0
    for _, rows in pairs:
        s = _floats(rows, "lap_dist_m")
        s = s[np.isfinite(s)]
        if s.size:
            best = max(best, float(s.max()))
    return best


# --------------------------------------------------------------------------------------
# Cross-check used by the tests and the report
# --------------------------------------------------------------------------------------

def curvature_agreement(kappa: np.ndarray, yaw_rate_dps: np.ndarray, speed_kmh: np.ndarray,
                        *, limit: float = 0.02) -> dict:
    """Compare the position curvature with the game's yaw rate on the same grid.

    Returns Pearson r, the residual standard deviation and the number of samples compared.  It is
    how the primary path is audited: if the line's curvature does not agree with the yaw rate the
    game publishes, the smoothing window is wrong, not the track.
    """
    other = curvature_from_yaw(yaw_rate_dps, speed_kmh)
    a = np.asarray(kappa, dtype=float)
    mask = np.isfinite(a) & np.isfinite(other) & (np.abs(a) < limit) & (np.abs(other) < limit)
    if mask.sum() < 10:
        return {"n": int(mask.sum()), "r": None, "residual_std": None}
    return {
        "n": int(mask.sum()),
        "r": float(np.corrcoef(a[mask], other[mask])[0, 1]),
        "residual_std": float(np.std(a[mask] - other[mask])),
    }


# --------------------------------------------------------------------------------------
# The integration surface `analysis/report.py` calls
# --------------------------------------------------------------------------------------

def group_rows_by_lap(rows: Sequence[Mapping[str, object]], *,
                      track_length_m: float = 0.0) -> dict[int, list]:
    """Split a raw stream into laps the way CONTRACT.md §6 says, not the way the game counts.

    `raw.csv.gz` carries the game's own `lap` counter, and on the 2026-11-29 recording that counter
    is exactly what §6 warns about: the out-lap and the first timed lap share counter 1 (40 008 rows
    spanning a start/finish crossing) because AMS2 does not increment at the first crossing after
    the pit, and the in-lap arrives as counter 3 with 1 182 rows.  So the boundary comes from
    `laps.split.split_laps`, which decides on the distance wrap.  The counter groups are only the
    fallback for a stream that `split_laps` cannot split.
    """
    if not rows:
        return {}
    try:
        from laps.split import split_laps

        boundaries = split_laps(rows, track_length_m)
        # LOCAL FIX L47: a slice of column rows stays column rows (no list of row objects)
        keep = (lambda part: part) if hasattr(rows, "column") else list
        groups = {b.number: keep(rows[b.start_idx:b.end_idx + 1]) for b in boundaries
                  if b.end_idx >= b.start_idx}
        if len(groups) >= 1 and sum(len(v) for v in groups.values()) >= 0.9 * len(rows):
            return groups
    except Exception:
        pass
    groups: dict[int, list] = {}
    for row in rows:
        key = row.get("lap")
        try:
            number = int(key) if key is not None and key != "" else 1
        except (TypeError, ValueError):
            number = 1
        groups.setdefault(number, []).append(row)
    return groups


def corner_dict(corner: Corner, evidence: Mapping[str, object] | None = None) -> dict:
    """One corner as a plain dict, JSON-ready and carrying its evidence.

    This is the shape `analysis/report.py` stores under `corners` and hands to
    `analysis/timeloss.corner_losses`, so the two modules agree on where a corner starts.
    """
    evidence = dict(evidence or {})
    return {
        "corner_id": corner.corner_id,
        "number": corner.number,
        "section": corner.section,
        "direction": corner.direction,
        "start_m": corner.start_m,
        "apex_m": corner.apex_m,
        "end_m": corner.end_m,
        "zones": {name: [float(bounds[0]), float(bounds[1])]
                  for name, bounds in corner.zones.items()},
        **{key: evidence.get(key) for key in
           ("turn_in_m", "turn_out_m", "radius_min_m", "heading_change_deg", "length_m",
            "prominence", "speed_min_kmh", "speed_min_m", "speed_entry_kmh", "speed_exit_kmh",
            "flat_out")},
    }


def detect_corners(
    rows: Sequence[Mapping[str, object]],
    *,
    track_length_m: float | None = 0.0,
    game: str = "unknown",
    track: str = "unknown",
    layout: str = "unknown",
    params: CornerParams | None = None,
) -> list[dict]:
    """Corners of a whole session from its raw rows — the entry point `analysis/report.py` uses.

    Returns the numbered corners as dicts (see `corner_dict`), sorted by `apex_m`.  An empty list is
    returned when nothing could be detected; the caller finds out why from `detect_session`, which
    carries the `unsupported` notes.
    """
    params = params or CornerParams()
    laps = group_rows_by_lap(rows, track_length_m=float(track_length_m or 0.0))
    corner_set = detect_session(laps, track_length_m=float(track_length_m or 0.0), game=game,
                                track=track, layout=layout, params=params)
    return [corner_dict(c, corner_set.evidence.get(c.corner_id)) for c in corner_set.corners]


def detect_corners_detailed(
    rows: Sequence[Mapping[str, object]],
    *,
    track_length_m: float | None = 0.0,
    game: str = "unknown",
    track: str = "unknown",
    layout: str = "unknown",
    params: CornerParams | None = None,
) -> CornerSet:
    """Same detection as `detect_corners`, but with the evidence, the kinks and the notes."""
    params = params or CornerParams()
    laps = group_rows_by_lap(rows, track_length_m=float(track_length_m or 0.0))
    return detect_session(laps, track_length_m=float(track_length_m or 0.0), game=game, track=track,
                          layout=layout, params=params)
