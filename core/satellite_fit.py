"""Fit the driven line to a mapped track ring without a stored corner-name anchor.

The Lines map places a downloaded picture under the driven line with a rigid 2-D map (rotation,
uniform scale, translation) from the game's `x/z` metres to the OpenStreetMap ring's local
east/north metres.  Until a track has a measured anchor in its corner-name table (`analysis.names`),
that map had to come from the table; this module measures it directly from the lap being viewed:
the arc correspondence between the game's lap distance `d` and the ring's arc length `s` and the
similarity `b = q * a + t` (complex 2-D) that takes `a = x + i z` onto `b = east + i north`.

The method
----------
1. The lap is resampled on a uniform distance grid and both curves get the same signed-curvature
   profile (the repository's own curvature estimator, `analysis.corners.curvature_from_position`,
   with a small local fallback).  Curvature is rotation-, translation- and scale-free, so matching
   the two profiles finds the shift and the stretch of the arc correspondence without knowing the
   picture's place in the world.
2. The profile correlation is evaluated for every ring origin and a range of stretches with FFTs,
   once with the ring driven forwards and once with it reversed.  The best few distinct peaks are
   seeds; each is refined by a bounded pattern search on the median residual of a trimmed complex
   least-squares similarity fit (`b ≈ q a + t`, worst 30 % of the points left out).
3. The residual is then measured as the distance from the fitted line to the mapped ring, the way
   the shipped Nordschleife table reports it: nearest ring point within +-40 m of the arc the
   correspondence predicts, on a 1 m resampling of the ring.  A lap longer than the ring (the 24 h
   Nordschleife includes the GP loop, which relation 38566 does not contain) leaves those extra
   metres as outliers; the longest contiguous inlier window is reported as `window_m`.
4. A fit is refused in a sentence (`FitError`) when too little of the lap lies on the ring, when
   half the matched places lie further than 5 m from it, or when the map would have to stretch the
   lap by more than 2 % — the same thresholds `core.satellite` uses for a downloaded picture.

The arc correspondence is `s = ((d - shift_m) / scale_m) mod ring.length_m`.  `scale_m` is signed:
positive when the ring is driven in the direction its nodes are listed (forward), negative when it
is reversed.  `shift_m` is canonical in `[0, |scale_m| * ring.length_m)`.  `q` and `t` map the
game's `x + i z` to the ring's `east + i north` in the ring's own frame, whichever direction was
used.  `lap_length_m`, when given, is carried in the answer; the fit itself never trusts it as the
arc scale, because a layout can include road the relation does not have (the 24 h Nordschleife's
lap is 25.4 km around a 20.8 km ring).
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Sequence

import numpy as np

#: The same refusal thresholds as `core.satellite` (`MAP_FIT_MAX_MEDIAN_M`,
#: `MAP_FIT_MAX_STRETCH`, `FIT_MIN_INLIER_SHARE`), kept here so one rule holds for a picture placed
#: by a stored anchor and one placed by this blind fit.  `tests/test_satellite_fit.py` checks they
#: still agree with the constants in `core.satellite`.
MAP_FIT_MAX_MEDIAN_M = 5.0
MAP_FIT_MAX_STRETCH = 0.02
FIT_MIN_INLIER_SHARE = 0.30

#: A lap point is an inlier when it lies within this many metres of the mapped ring (the same
#: 10 m `analysis.gazetteer.anchor_from_lap` reports its inlier share with).
INLIER_M = 10.0

#: Curvature above this magnitude (1/m; a 20 m radius) is clipped before the profile match.  A
#: recording can hold a short stale-position gap (Monza lap 5 of the 28-lap drive: 21 m of lap
#: distance across 2 m of position at 2 190 m); differentiated twice that is a 5 1/m spike that
#: would otherwise swamp the correlation.  Real corners stay under it (the 99th percentile is
#: 0.03-0.04 1/m on Monza, 0.01-0.02 on the Nordschleife).
CURVATURE_CLIP = 0.05

#: The ring and the lap are resampled on this grid for curvature, fitting and reporting.
DEFAULT_STEP_M = 5.0
#: Curvature window for the profile match, in metres (the repository's corner detector window).
DEFAULT_WINDOW_M = 31.0
#: The coarse stretch search covers this range at this step; a scaled synthetic line up to +-15 %
#: is found, and every real track measured here is within 0.5 % of 1.0.
DEFAULT_SCALE_RANGE = (0.85, 1.15)
DEFAULT_SCALE_STEP = 0.005
#: How many distinct coarse peaks are refined.
SEED_COUNT = 4
#: Similarity fit trimming schedule: the worst half first (a lap can hold a whole loop the ring
#: lacks), then the best 70 % until the mask settles.
FIT_CUTS = (50, 70, 70, 70)
#: A matched window shorter than this is not enough of a track to place anything under.
MIN_OVERLAP_M = 200.0
#: Fewer finite x/z/d samples than this cannot describe a lap.
MIN_POINTS = 100
#: The final residual is measured to the nearest ring point within this many metres of the arc the
#: correspondence predicts (the bounded nearest-point step of `analysis.gazetteer.anchor_from_lap`).
NEAREST_HALF_M = 40.0
#: The refinement stages: (half range of shift in m, shift step in m, half range of relative
#: stretch, relative stretch step).
REFINE_STAGES = (
    (60.0, 12.0, 0.006, 0.0015),
    (12.0, 2.4, 0.0015, 0.0003),
    (2.4, 0.5, 0.0003, 0.000075),
)


class FitError(ValueError):
    """A driven line that cannot be fitted to the mapped track, with the sentence the driver reads."""


# ============================================================================================
# 1. Inputs, resampling and curvature
# ============================================================================================
def _clean_line(xs: Any, zs: Any, ds: Any) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Finite `(x, z, d)` arrays, sorted by distance with `d[0] = 0`, or `FitError`."""
    try:
        x = np.asarray(xs, float).ravel()
        z = np.asarray(zs, float).ravel()
        d = np.asarray(ds, float).ravel()
    except (TypeError, ValueError) as exc:
        raise FitError("The driven line's positions and distances could not be read as numbers, "
                       "so no picture can be placed under it.") from exc
    if not (x.size == z.size == d.size):
        raise FitError("The driven line's x, z and distance do not have the same number of samples, "
                       "so no picture can be placed under it.")
    good = np.isfinite(x) & np.isfinite(z) & np.isfinite(d)
    x, z, d = x[good], z[good], d[good]
    if d.size < MIN_POINTS:
        raise FitError(f"The driven line has only {d.size} positions with x, z and distance "
                       f"({MIN_POINTS} are needed to fit the mapped track), so no picture can be "
                       "placed under it.")
    order = np.argsort(d, kind="stable")
    x, z, d = x[order], z[order], d[order]
    keep = np.concatenate([[True], np.diff(d) > 1e-9])
    x, z, d = x[keep], z[keep], d[keep]
    if d.size < MIN_POINTS:
        raise FitError(f"The driven line has only {d.size} distinct distances "
                       f"({MIN_POINTS} are needed to fit the mapped track), so no picture can be "
                       "placed under it.")
    d = d - d[0]
    span = float(d[-1])
    if span < MIN_OVERLAP_M:
        raise FitError(f"The driven line covers only {span:.0f} m of distance, less than the "
                       f"{MIN_OVERLAP_M:.0f} m needed to fit it to the mapped track, so no picture "
                       "can be placed under it.")
    return x, z, d


def _ring_arrays(ring: Any) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """The ring's node arrays and length, checked, with a closing duplicate point dropped."""
    if ring is None:
        raise FitError("No mapped track ring was given, so the driven line cannot be fitted.")
    if not bool(getattr(ring, "closed", True)):
        raise FitError("The mapped track's OpenStreetMap ring is not closed, so the driven line "
                       "cannot be fitted to it.")
    try:
        east = np.asarray(ring.east, float).ravel()
        north = np.asarray(ring.north, float).ravel()
        arc = np.asarray(ring.s, float).ravel()
        length = float(ring.length_m)
    except (AttributeError, TypeError, ValueError) as exc:
        raise FitError("The mapped track ring has no usable east, north and arc-length arrays, so "
                       "the driven line cannot be fitted to it.") from exc
    if east.size < 3 or east.size != north.size or east.size != arc.size:
        raise FitError("The mapped track ring has too few points to fit, so no picture can be "
                       "placed under the line.")
    if not (np.isfinite(east).all() and np.isfinite(north).all() and np.isfinite(arc).all()):
        raise FitError("The mapped track ring has missing positions, so the driven line cannot be "
                       "fitted to it.")
    if not (math.isfinite(length) and length > 0.0):
        raise FitError("The mapped track ring has no length, so the driven line cannot be fitted "
                       "to it.")
    if east.size > 1 and abs(east[0] - east[-1]) < 1e-6 and abs(north[0] - north[-1]) < 1e-6:
        east, north, arc = east[:-1], north[:-1], arc[:-1]
    return east, north, arc, length


def _lap_grid(x: np.ndarray, z: np.ndarray, d: np.ndarray,
              step_m: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The driven line on a uniform distance grid `0, step, 2*step, ...` inside the lap."""
    grid = np.arange(0.0, float(d[-1]), float(step_m))
    if grid.size < 8:
        grid = np.linspace(0.0, float(d[-1]), max(8, grid.size))
    return np.interp(grid, d, x), np.interp(grid, d, z), grid


def _local_curvature(e: np.ndarray, n: np.ndarray, step_m: float, window_m: float,
                     wrap: bool) -> np.ndarray:
    """Signed curvature from a smoothed unwrapped heading (fallback when corners is unavailable)."""
    de = np.gradient(e)
    dn = np.gradient(n)
    heading = np.unwrap(np.arctan2(dn, de))
    half = max(1, int(round(window_m / step_m / 2.0)))
    if wrap:
        heading = np.concatenate([heading[-half:], heading, heading[:half]])
    else:
        heading = np.pad(heading, half, mode="edge")
    kernel = np.ones(2 * half + 1) / (2 * half + 1)
    smooth = np.convolve(heading, kernel, mode="valid")
    curvature = np.gradient(smooth) / step_m
    return curvature[half:-half] if wrap else curvature


def _curvature(e: np.ndarray, n: np.ndarray, step_m: float, window_m: float,
               wrap: bool) -> np.ndarray:
    """Signed curvature (1/m) of a uniformly sampled polyline; NaN made 0 for the match."""
    try:
        from analysis.corners import curvature_from_position      # noqa: PLC0415 - optional
        curve = np.asarray(curvature_from_position(e, n, step_m=step_m, window_m=window_m,
                                                   wrap=wrap), float)
    except Exception:
        curve = _local_curvature(e, n, step_m, window_m, wrap)
    if curve.size != e.size:
        curve = _local_curvature(e, n, step_m, window_m, wrap)
    if not np.isfinite(curve).any():
        curve = _local_curvature(e, n, step_m, window_m, wrap)
    finite = np.isfinite(curve)
    if not finite.all():
        fill = np.interp(np.arange(curve.size), np.flatnonzero(finite), curve[finite])
        curve = np.where(finite, curve, fill)
    curve = np.clip(curve, -CURVATURE_CLIP, CURVATURE_CLIP)
    curve = curve - float(curve.mean())
    return curve


def _ring_point(east: np.ndarray, north: np.ndarray, arc: np.ndarray, length: float,
                s: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Ring east/north at (periodic) arc length `s`."""
    nodes_s = np.append(arc, length)
    nodes_e = np.append(east, east[0])
    nodes_n = np.append(north, north[0])
    wrapped = np.mod(s, length)
    return np.interp(wrapped, nodes_s, nodes_e), np.interp(wrapped, nodes_s, nodes_n)


# ============================================================================================
# 2. Similarity fit and the coarse profile match
# ============================================================================================
def _lsq_similarity(left: np.ndarray, right: np.ndarray) -> tuple[complex, complex]:
    """Closed-form `q, t` with `right ≈ q * left + t` (complex 2-D similarity)."""
    left_c = left - left.mean()
    right_c = right - right.mean()
    denom = float(np.sum(np.abs(left_c) ** 2))
    if denom <= 0.0:
        return complex(0.0, 0.0), complex(0.0, 0.0)
    q = complex(np.sum(right_c * np.conj(left_c)) / denom)
    return q, complex(right.mean() - q * left.mean())


_SAMPLE_CACHE: dict[tuple[int, int], np.ndarray] = {}


def _sample_indices(count: int, samples: int = 80) -> np.ndarray:
    """Evenly spread indices into `count` points (cached; the same count is used in every call)."""
    key = (int(count), int(samples))
    cached = _SAMPLE_CACHE.get(key)
    if cached is None:
        if count <= samples:
            cached = np.arange(count)
        else:
            cached = np.unique(np.linspace(0, count - 1, samples).round().astype(int))
        _SAMPLE_CACHE[key] = cached
    return cached


def _trimmed_similarity(left: np.ndarray, right: np.ndarray,
                        cuts: Sequence[int] = FIT_CUTS) -> tuple[complex, complex]:
    """The classic trimmed least-squares fit: the worst half first, then the best 70 %."""
    mask = np.ones(left.shape, bool)
    q, t = _lsq_similarity(left, right)
    residual = np.abs(q * left + t - right)
    for cut in cuts:
        if int(mask.sum()) < 3:
            break
        threshold = max(float(np.percentile(residual, cut)), 1e-9)
        candidate = residual <= threshold
        if int(candidate.sum()) < 3:
            break
        mask = candidate
        q, t = _lsq_similarity(left[mask], right[mask])
        residual = np.abs(q * left + t - right)
    return q, t


def _fit_similarity(a: Sequence[complex], b: Sequence[complex],
                    cuts: Sequence[int] = FIT_CUTS,
                    inlier_m: float = INLIER_M) -> tuple[complex, complex, np.ndarray, np.ndarray]:
    """Robust similarity fit `b ≈ q * a + t`; returns `(q, t, residual, inlier mask)`.

    A plain least-squares fit is pulled far off by a loop the ring does not contain when that loop
    lies away from the circuit, and the usual trimmed refit then starts from the wrong map.  So the
    candidate maps come from short contiguous blocks and point pairs of an evenly spread sample of
    the lap (one block is wholly inside any matched stretch of a few per cent), the candidate that
    puts the most sample points within `inlier_m` metres wins, and least squares is run on all the
    points it puts within `inlier_m`.  The classic trim is kept as one more candidate, so a clean
    lap fits the way it always did.
    """
    left = np.asarray(a, complex)
    right = np.asarray(b, complex)
    count = left.size
    if count < 8:
        q, t = _lsq_similarity(left, right)
        residual = np.abs(q * left + t - right)
        return q, t, residual, residual <= float(inlier_m)

    index = _sample_indices(count)
    sample_a = left[index]
    sample_b = right[index]
    m = sample_a.size

    candidates: list[tuple[complex, complex]] = []
    block = max(6, m // 10)
    for start in range(0, m - block + 1, block):
        q, t = _lsq_similarity(sample_a[start:start + block], sample_b[start:start + block])
        if np.isfinite(q) and abs(q) > 1e-9:
            candidates.append((complex(q), complex(t)))
    for gap in (m // 4, m // 2, (3 * m) // 4):
        if gap < 1:
            continue
        step = max(1, (m - gap) // 8)
        for i in range(0, m - gap, step):
            delta = sample_a[i + gap] - sample_a[i]
            if abs(delta) < 1.0:
                continue
            q = (sample_b[i + gap] - sample_b[i]) / delta
            if np.isfinite(q):
                candidates.append((complex(q), complex(sample_b[i] - q * sample_a[i])))

    q_array = np.array([item[0] for item in candidates], complex)
    t_array = np.array([item[1] for item in candidates], complex)
    resample = np.abs(q_array[:, None] * sample_a[None, :] + t_array[:, None]
                      - sample_b[None, :])
    inside = resample <= float(inlier_m)
    counts = inside.sum(axis=1)
    cost = np.minimum(resample, float(inlier_m)).sum(axis=1)
    best = int(np.lexsort((cost, -counts))[0])
    q, t = complex(q_array[best]), complex(t_array[best])

    previous_mask: np.ndarray | None = None
    for _pass in range(2):
        residual = np.abs(q * left + t - right)
        mask = residual <= float(inlier_m)
        if int(mask.sum()) < max(3, count // 20):
            break
        if previous_mask is not None and np.array_equal(mask, previous_mask):
            break
        previous_mask = mask
        q_new, t_new = _lsq_similarity(left[mask], right[mask])
        if not (np.isfinite(q_new) and np.isfinite(t_new)) or abs(q_new) <= 1e-12:
            break
        q, t = q_new, t_new
    residual = np.abs(q * left + t - right)
    mask = residual <= float(inlier_m)
    return q, t, residual, mask


def _trimmed_mean(residual: np.ndarray, share: float = 0.5) -> float:
    """Mean of the smallest `share` of the residuals (robust to a missed loop)."""
    count = max(3, int(round(residual.size * share)))
    if count >= residual.size:
        return float(np.mean(residual))
    return float(np.mean(np.partition(residual, count - 1)[:count]))


def _corr_scores(ring_curve: np.ndarray, lap_curve: np.ndarray) -> np.ndarray:
    """Normalized correlation of a periodic `ring_curve` against `lap_curve` at every ring index.

    For ring origin index `j`, the score is the Pearson correlation between
    `ring_curve[(j + k) % n]` and `lap_curve[k]` over all `k` of the lap profile.  Both means and
    variances are taken over the same pairs, so a lap that covers only part of the ring, or
    carries a whole loop the ring lacks, still gets a proper correlation in [-1, 1].
    """
    nr = int(ring_curve.size)
    m = int(lap_curve.size)
    if nr < 8 or m < 8:
        return np.zeros(nr, float)
    length = nr + m - 1
    extended = ring_curve[np.arange(length) % nr]
    prefix = np.concatenate([[0.0], np.cumsum(extended)])
    prefix2 = np.concatenate([[0.0], np.cumsum(extended * extended)])
    starts = np.arange(nr)
    sum_ring = prefix[starts + m] - prefix[starts]
    sum_ring2 = prefix2[starts + m] - prefix2[starts]
    sum_lap = float(lap_curve.sum())
    sum_lap2 = float((lap_curve * lap_curve).sum())
    var_lap = sum_lap2 - sum_lap * sum_lap / m
    if var_lap <= 1e-18:
        return np.zeros(nr, float)
    size = 1
    while size < length + m - 1:
        size *= 2
    cross = np.fft.irfft(np.fft.rfft(extended, size) * np.conj(np.fft.rfft(lap_curve, size)),
                         size)[:nr]
    covariance = cross - sum_ring * sum_lap / m
    var_ring = sum_ring2 - sum_ring * sum_ring / m
    denominator = np.sqrt(np.maximum(var_ring, 0.0) * var_lap)
    with np.errstate(divide="ignore", invalid="ignore"):
        score = np.where(denominator > 1e-12, covariance / denominator, 0.0)
    score = np.nan_to_num(score, nan=0.0, posinf=0.0, neginf=0.0)
    return np.clip(score, -1.0, 1.0)


def _coarse_candidates(lap_curve: np.ndarray, lap_step: float, lap_span: float,
                       ring_curve: np.ndarray, ring_length: float,
                       scales: Iterable[float], direction: int) -> list[tuple[float, float, int]]:
    """Best ring origin index for each stretch, for one traversal direction.

    Returns `(score, scale, j0)` where `j0` is the index on the uniform ring whose arc is where
    the lap's distance 0 meets the ring: `shift = -scale * j0 * (ring_length / n_ring)`.
    """
    nr = int(ring_curve.size)
    spacing = ring_length / nr
    ring_profile = ring_curve if direction > 0 else -ring_curve[(-np.arange(nr)) % nr]
    lap_positions = np.arange(lap_curve.size, dtype=float) * float(lap_step)
    found: list[tuple[float, float, int]] = []
    for stretch in scales:
        stretch = float(stretch)
        if stretch <= 0.0:
            continue
        sample_step = stretch * spacing
        count = int(math.floor(lap_span / sample_step)) + 1
        if count < 8:
            continue
        d = np.arange(count, dtype=float) * sample_step
        d = d[d <= lap_span + 1e-9]
        if d.size < 8:
            continue
        profile = np.interp(d, lap_positions, lap_curve)
        profile = profile - float(profile.mean())
        if float((profile * profile).sum()) <= 1e-18:
            continue
        scores = _corr_scores(ring_profile, profile)
        j = int(np.argmax(scores))
        found.append((float(scores[j]), stretch, j))
    return found


def _seed_candidates(candidates: list[dict[str, Any]], ring_length: float) -> list[dict[str, Any]]:
    """The best distinct coarse peaks (by direction, stretch and arc origin)."""
    picked: list[dict[str, Any]] = []
    for item in sorted(candidates, key=lambda entry: -entry["score"]):
        duplicate = False
        period = item["scale"] * ring_length
        for other in picked:
            if other["direction"] != item["direction"]:
                continue
            if abs(other["scale"] - item["scale"]) > 0.02:
                continue
            gap = abs(((item["shift"] - other["shift"] + period / 2.0) % period) - period / 2.0)
            if gap <= 300.0:
                duplicate = True
                break
        if not duplicate:
            picked.append(item)
        if len(picked) >= SEED_COUNT:
            break
    return picked


def _objective(a_points: np.ndarray, d_points: np.ndarray, east: np.ndarray, north: np.ndarray,
               arc: np.ndarray, length: float, shift: float, stretch: float,
               direction: int) -> float:
    """Trimmed residual of the similarity fit for one arc correspondence."""
    s_work = np.mod((d_points - shift) / stretch, length)
    s = s_work if direction > 0 else np.mod(-s_work, length)
    bx, bn = _ring_point(east, north, arc, length, s)
    _q, _t, residual, _mask = _fit_similarity(a_points, bx + 1j * bn)
    return _trimmed_mean(residual)


def _refine(a_points: np.ndarray, d_points: np.ndarray, east: np.ndarray, north: np.ndarray,
            arc: np.ndarray, length: float, shift: float, stretch: float,
            direction: int) -> tuple[float, float, float]:
    """Pattern search around one seed; returns `(objective, shift, stretch)`."""
    shift = float(shift)
    stretch = float(stretch)
    value = _objective(a_points, d_points, east, north, arc, length, shift, stretch, direction)
    for half_shift, step_shift, half_stretch, step_stretch in REFINE_STAGES:
        best_value, best_shift, best_stretch = value, shift, stretch
        count_shift = int(round(half_shift / step_shift))
        count_stretch = int(round(half_stretch / step_stretch))
        for i in range(-count_shift, count_shift + 1):
            candidate_shift = shift + i * step_shift
            for j in range(-count_stretch, count_stretch + 1):
                candidate_stretch = stretch * (1.0 + j * step_stretch)
                if candidate_stretch <= 0.0:
                    continue
                candidate = _objective(a_points, d_points, east, north, arc, length,
                                       candidate_shift, candidate_stretch, direction)
                if candidate < best_value - 1e-12:
                    best_value = candidate
                    best_shift = candidate_shift
                    best_stretch = candidate_stretch
        value, shift, stretch = best_value, best_shift, best_stretch
    return value, shift, stretch


def _longest_inlier_window(distances: np.ndarray, lap_span: float) -> list[float]:
    """The longest contiguous span of inlier lap distances, wrapping past the lap's end."""
    d = np.sort(np.asarray(distances, float))
    if d.size == 0:
        return [0.0, 0.0]
    if d.size == 1:
        return [float(d[0]), float(d[0])]
    gaps = np.diff(d)
    wrap_gap = float(d[0] + lap_span - d[-1])
    if wrap_gap > float(gaps.max()):
        return [float(d[0]), float(d[-1])]
    index = int(np.argmax(gaps))
    return [float(d[index + 1]), float(d[index] + lap_span)]


# ============================================================================================
# 3. The public fit
# ============================================================================================
def _stats(values: np.ndarray) -> dict[str, float]:
    return {"median": round(float(np.median(values)), 2),
            "p95": round(float(np.percentile(values, 95)), 2),
            "max": round(float(np.max(values)), 2)}


def fit_line(xs: Any, zs: Any, ds: Any, ring: Any, *,
             lap_length_m: float | None = None,
             step_m: float = DEFAULT_STEP_M,
             window_m: float = DEFAULT_WINDOW_M,
             scale_range: tuple[float, float] = DEFAULT_SCALE_RANGE,
             scale_step: float = DEFAULT_SCALE_STEP,
             inlier_m: float = INLIER_M,
             nearest_half_m: float = NEAREST_HALF_M) -> dict[str, Any]:
    """Fit the driven line (`xs, zs` in game metres at distances `ds`) to a mapped `ring`.

    Returns a dict with the similarity `q` (complex scale and rotation) and `t`, the arc
    correspondence `shift_m` and signed `scale_m` (`s = ((d - shift_m) / scale_m) mod ring.length_m`),
    the traversal `direction` (`"forward"` or `"reversed"`), the geometric scale `geometric_scale`
    (`abs(q)`) and its distance from 1 in `stretch`, the arc stretch `arc_scale` (`abs(scale_m)`),
    the residual statistics in metres (`residual_m` over the inliers and `residual_all_m` over every
    scored point, each with `median`, `p95`, `max`), the inlier share and counts (`inlier_share`,
    `points`, `inliers`), the longest matched window (`window_m`) and a sentence saying what was
    found.  Raises `FitError(sentence)` when the line does not fit the ring.
    """
    x, z, d = _clean_line(xs, zs, ds)
    east, north, arc, length = _ring_arrays(ring)
    span = float(d[-1])

    gx, gz, grid = _lap_grid(x, z, d, step_m)
    lap_step = float(grid[1] - grid[0]) if grid.size > 1 else float(step_m)
    lap_span = float(grid[-1])
    lap_curve = _curvature(gx, gz, lap_step, window_m, wrap=False)

    # The ring's own curvature on a uniform arc grid of the same step.
    count = max(64, int(round(length / float(step_m))))
    uniform_s = np.linspace(0.0, length, count, endpoint=False)
    ring_e, ring_n = _ring_point(east, north, arc, length, uniform_s)
    ring_spacing = length / count
    half = count // 2
    ring_curve = _curvature(np.roll(ring_e, half), np.roll(ring_n, half), ring_spacing,
                            window_m, wrap=True)
    ring_curve = np.roll(ring_curve, -half)

    scales = list(np.arange(float(scale_range[0]), float(scale_range[1]) + 1e-12,
                            float(scale_step)))
    if not any(abs(scale - 1.0) < 1e-9 for scale in scales):
        scales.append(1.0)
    candidates: list[dict[str, Any]] = []
    for direction in (1, -1):
        for score, stretch, j0 in _coarse_candidates(lap_curve, lap_step, lap_span, ring_curve,
                                                     length, scales, direction):
            wrap = stretch * length
            shift = (-stretch * j0 * (length / count)) % wrap
            candidates.append({"score": score, "direction": direction, "scale": stretch,
                               "shift": float(shift)})
    seeds = _seed_candidates(candidates, length)
    if not seeds:
        raise FitError("The driven line has no curvature that matches the mapped track, so no "
                       "picture can be placed under it; open a whole lap of this track.")

    a_points = gx + 1j * gz
    # refinement on every other grid point (10 m) is just as sharp and twice as quick; the final
    # residual is still measured on the 5 m grid
    if grid.size >= 200:
        refine_a, refine_grid = a_points[::2], grid[::2]
    else:
        refine_a, refine_grid = a_points, grid
    best: tuple[float, int, float, float] | None = None
    for seed in seeds:
        value, shift, stretch = _refine(refine_a, refine_grid, east, north, arc, length,
                                        seed["shift"], seed["scale"], seed["direction"])
        if best is None or value < best[0]:
            best = (value, seed["direction"], shift, stretch)
    assert best is not None
    _value, direction, shift, stretch = best

    # The final fit and the residual against the mapped ring itself.
    s_work = np.mod((grid - shift) / stretch, length)
    s_original = s_work if direction > 0 else np.mod(-s_work, length)
    bx, bn = _ring_point(east, north, arc, length, s_original)
    q, t, _arc_residual, matched_mask = _fit_similarity(a_points, bx + 1j * bn)
    matched = np.flatnonzero(matched_mask)
    if matched.size >= 8:
        # the shipped table's own trim: within the matched part, leave out the worst 30 % so a
        # few noisy corner samples cannot pull the map away from the rest of the lap
        q, t = _trimmed_similarity(a_points[matched], (bx + 1j * bn)[matched], FIT_CUTS)
    fitted = q * a_points + t

    dense_count = max(64, int(round(length / 1.0)))
    dense_s = np.linspace(0.0, length, dense_count, endpoint=False)
    dense_e, dense_n = _ring_point(east, north, arc, length, dense_s)
    dense_points = dense_e + 1j * dense_n
    predicted = np.round(s_original / length * dense_count).astype(int) % dense_count
    nearest_distance = np.full(fitted.shape, np.inf)
    nearest_index = predicted.copy()
    half_steps = int(round(float(nearest_half_m)))
    for offset in range(-half_steps, half_steps + 1):
        index = (predicted + offset) % dense_count
        distance = np.abs(fitted - dense_points[index])
        better = distance < nearest_distance
        nearest_distance = np.where(better, distance, nearest_distance)
        nearest_index = np.where(better, index, nearest_index)
    residual = np.abs(fitted - dense_points[nearest_index])
    inliers = residual <= float(inlier_m)
    inlier_share = float(inliers.mean())
    stretch_error = abs(abs(q) - 1.0)
    residual_inliers = residual[inliers]
    median_inliers = float(np.median(residual_inliers)) if residual_inliers.size else float("inf")
    window = _longest_inlier_window(grid[inliers], lap_span)
    overlap_m = float(window[1] - window[0])

    reasons: list[str] = []
    if inlier_share < FIT_MIN_INLIER_SHARE:
        reasons.append(f"only {100.0 * inlier_share:.0f} % of the lap lies within "
                       f"{float(inlier_m):g} m of the mapped track")
    if median_inliers > MAP_FIT_MAX_MEDIAN_M:
        reasons.append(f"the line lies {median_inliers:.1f} m from it at half the matched places")
    if stretch_error > MAP_FIT_MAX_STRETCH:
        reasons.append(f"the map would have to stretch the lap by {100.0 * stretch_error:.1f} %")
    if overlap_m < MIN_OVERLAP_M:
        reasons.append(f"the matched part covers only {overlap_m:.0f} m of the lap")
    if reasons:
        raise FitError("This line does not fit the mapped track (" + "; ".join(reasons)
                       + "), so no picture can be placed under it; open a whole, clean lap of "
                       "this track.")

    wrap_m = float(stretch * length)
    shift_m = float(shift % wrap_m)
    scale_m = float(stretch if direction > 0 else -stretch)
    direction_name = "forward" if direction > 0 else "reversed"
    residual_m = _stats(residual_inliers)
    residual_all_m = _stats(residual)
    sentence = (
        f"Placed by fitting the driven line to the mapped track: the line lies within "
        f"{residual_m['median']:.1f} m of it at half the matched places "
        f"({100.0 * inlier_share:.0f} % of the lap within {float(inlier_m):g} m, over "
        f"{overlap_m:,.0f} m{', reversed' if direction < 0 else ''})."
    )
    return {
        "method": ("curvature profile correlation for direction, stretch and arc shift; rigid 2-D "
                   "similarity (rotation, uniform scale, translation) fitted in the complex plane "
                   f"on the points within {float(inlier_m):g} m of the mapped ring, the worst "
                   "30 % of the matched points trimmed; residual measured to the nearest "
                   f"mapped-ring point within {float(nearest_half_m):g} m of the predicted arc"),
        "q": q,
        "t": t,
        "shift_m": round(shift_m, 3),
        "scale_m": round(scale_m, 6),
        "arc_scale": round(float(stretch), 6),
        "geometric_scale": round(float(abs(q)), 6),
        "wrap_m": round(wrap_m, 2),
        "ring_length_m": round(length, 2),
        "lap_length_m": (round(float(lap_length_m), 2) if lap_length_m is not None else None),
        "lap_span_m": round(span, 2),
        "direction": direction_name,
        "ring_reversed": bool(direction < 0),
        "stretch": round(float(stretch_error), 6),
        "rotation_deg": round(math.degrees(math.atan2(q.imag, q.real)), 3),
        "points": int(residual.size),
        "inliers": int(inliers.sum()),
        "inlier_share": round(inlier_share, 4),
        "inlier_m": float(inlier_m),
        "residual_m": residual_m,
        "residual_all_m": residual_all_m,
        "median": residual_m["median"],
        "p95": residual_m["p95"],
        "max": residual_m["max"],
        "window_m": [round(window[0], 1), round(window[1], 1)],
        "overlap_m": round(overlap_m, 1),
        "sentence": sentence,
    }
