"""Track edges from the driver's own laps — the measurements behind the study.

Run from the repository root:

    python3 docs/reference/tools/track_edges_study.py --sessions sessions --out ../out

It reads the native Nordschleife drives of one car/track/layout, the OpenStreetMap relation
38566 dump and the corner-name table, and writes:

* ``results.json`` — every number the study quotes;
* ``corridor.csv`` — per 2 m station: reference line, driven corridor (4 and 11 laps), the
  OpenStreetMap ring centre and its width, in the reference line's own frame;
* ``offsets_lap_<drive>_<n>.csv`` — per 5 m of each qualifying lap: signed offset from the
  OpenStreetMap ring centre, distance to the ring, ring width there;
* prints a short summary to stdout.

Nothing here changes the app; it calls the existing readers and helpers
(``analysis.mistakes.load_lap``, ``laps.pb.qualifying``, ``analysis.track_limits``,
``analysis.charts._lateral``, ``analysis.gazetteer``).
"""

from __future__ import annotations

import argparse
import bisect
import json
import math
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Sequence

import numpy as np

sys.path.insert(0, str(Path.cwd()))

from analysis import charts, gazetteer, timeloss
from analysis import track_limits as tl
from analysis.mistakes import load_lap
from analysis.offtrack import OFF_SURFACE, find_excursions
from core import session as core_session
from laps import pb

WHEELS = ("fl", "fr", "rl", "rr")
WHEEL_COLUMNS = tuple(f"terrain_{w}" for w in WHEELS)
#: Half the car's track width: not recorded in any column, so every outer-wheel position that
#: relies on it carries this assumption and the study says so. 1.60 m is a typical formula-car
#: track width (the car is a Formula HiTech Gen1 Model3).
HALF_TRACK_ASSUMED_M = 0.80
#: Same along-track gate the band's `STATION_WINDOW_M` uses, applied when a point is filed to a
#: station: the two axes drift up to 9.1 m, and a 67.6 m row hole in the 16:03 reference lap
#: otherwise files a point 35 m further on against the last cell before the hole (33.55 m).
STATION_GATE_M = 10.0


# ------------------------------------------------------------------------------------- helpers
def folder_names(sessions: Path) -> list[Path]:
    return sorted(p for p in sessions.iterdir() if (p / "session.json").is_file())


def qualifying_numbers(folder: Path) -> list[int]:
    answer = core_session.summary(folder)
    return [int(row["number"]) for row in pb.qualifying(answer)]


def whole_timed_numbers(folder: Path) -> list[tuple[int, bool]]:
    """Every whole timed lap of the folder with its validity, counted or not (the wider set)."""
    out: list[tuple[int, bool]] = []
    answer = core_session.summary(folder)
    for row in answer.get("lap_details") or []:
        if str(row.get("type") or "") != "timed":
            continue
        if row.get("whole") is False or row.get("possible") is False:
            continue
        time_s = row.get("time_s")
        if isinstance(time_s, (int, float)) and time_s > 0:
            out.append((int(row["number"]), bool(row.get("valid"))))
    return out


def pct(values: Sequence[float], qs: Sequence[float] = (50, 90, 95, 99, 100)) -> dict[str, float | None]:
    arr = np.asarray([v for v in values if v is not None and np.isfinite(v)], float)
    if not arr.size:
        return {f"p{q:g}": None for q in qs}
    out = {f"p{q:g}": round(float(np.percentile(arr, q)), 2) for q in qs}
    out["n"] = int(arr.size)
    out["mean"] = round(float(arr.mean()), 2)
    return out


def summary_stats(values: Sequence[float]) -> dict[str, Any]:
    arr = np.asarray([v for v in values if v is not None and np.isfinite(v)], float)
    if not arr.size:
        return {"n": 0}
    return {"n": int(arr.size), "median": round(float(np.median(arr)), 2),
            "mean": round(float(arr.mean()), 2), "p95": round(float(np.percentile(arr, 95)), 2),
            "max": round(float(arr.max()), 2), "min": round(float(arr.min()), 2)}


def corners_by_distance(names_path: Path) -> list[tuple[float, float, str]]:
    try:
        doc = json.loads(names_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = []
    for corner in doc.get("corners") or []:
        try:
            rows.append((float(corner["d0_m"]), float(corner["d1_m"]), str(corner.get("name") or "")))
        except (KeyError, TypeError, ValueError):
            continue
    return rows


def corner_name(distance: float, corners: Sequence[tuple[float, float, str]]) -> str:
    best = None
    for d0, d1, name in corners:
        if d0 <= distance <= d1:
            return name
    for d0, d1, name in corners:
        gap = min(abs(distance - d0), abs(distance - d1))
        if gap <= 150.0 and (best is None or gap < best[0]):
            best = (gap, name)
    if best is not None:
        return f"near {best[1]}"
    return f"at {distance:,.0f} m"


def top_stretches(rows: Iterable[tuple[float, float]], corners, *, width_m: float = 100.0,
                  limit: int = 10) -> list[dict[str, Any]]:
    """Group (distance, value) by 100 m of lap distance and return the worst bins."""
    bins: dict[int, list[tuple[float, float]]] = {}
    for distance, value in rows:
        key = int(distance // width_m)
        bins.setdefault(key, []).append((distance, value))
    scored = []
    for key, items in bins.items():
        worst = max(items, key=lambda pair: pair[1])
        scored.append((worst[1], max(i[1] for i in items), min(i[1] for i in items),
                       key * width_m, len(items)))
    scored.sort(key=lambda item: -item[0])
    out = []
    for value, hi, lo, start, count in scored[:limit]:
        d = start + width_m / 2.0
        out.append({"from_m": round(start, 0), "to_m": round(start + width_m, 0),
                    "worst": round(value, 2), "name": corner_name(d, corners)})
    return out


# ---------------------------------------------------------------------------------------- ring
def ring_geometry(doc: dict) -> dict[str, Any]:
    """The OSM ring resampled at 1 m, with each sample's way width from the OSM ``width`` tag."""
    ring = gazetteer.assemble(doc)
    east, north, s = ring.resample(1.0)
    n = len(east)
    spacing = ring.length_m / n
    widths = np.full(n, np.nan)
    way_rows = []
    for way in ring.ways:
        i0, i1 = int(way["i0"]), int(way["i1"])
        tags = way.get("tags") or {}
        raw = tags.get("width")
        way_rows.append({"way_id": way["way_id"], "nodes": i1 - i0,
                         "s0": round(float(ring.s[i0]), 1), "s1": round(float(ring.s[i1]), 1),
                         "width": raw, "name": tags.get("name")})
        if raw is None or i1 <= i0:
            continue
        try:
            w = float(str(raw).replace(",", "."))
        except ValueError:
            continue
        a = int(round(float(ring.s[i0]) / spacing))
        b = int(round(float(ring.s[i1]) / spacing))
        if b <= a:
            b = a + 1
        widths[np.arange(a, b) % n] = w
    return {"ring": ring, "east": east, "north": north, "s": s, "spacing": spacing,
            "width": widths, "ways": way_rows}


def ring_sample_index(geometry: dict[str, Any], s_m: np.ndarray | float) -> np.ndarray:
    n = len(geometry["east"])
    return (np.round(np.asarray(s_m, float) / geometry["spacing"]).astype(int)) % n


def anchor_on_lap(lap: Any, ring: Any, *, step_m: float = 1.0) -> dict[str, Any]:
    """``gazetteer.anchor_from_lap`` plus the rigid map and nearest ring index of every 5 m point.

    The residual block is ``anchor_from_lap``'s own (the same ``_lap_grid``,
    ``_procrustes_residual``, ``_local_icp`` and trimming), so the residual quoted is the one the
    shipped anchor reports.
    """
    x = np.asarray(lap.get("x_m"), float)
    z = np.asarray(lap.get("z_m"), float)
    good = np.isfinite(x) & np.isfinite(z)
    x, z = x[good], z[good]
    d = np.asarray(lap.d, float)[good]
    result = gazetteer.anchor_from_lap(x, z, ring, lap_dist=d, step_m=step_m)
    if result.get("status") != "measured":
        return result
    gx, gz, grid_d, lap_len = gazetteer._lap_grid(x, z, step_m, d)
    sign = -1.0 if result.get("reflected") else 1.0
    ring_e, ring_n, ring_s = ring.resample(step_m)
    length = ring.length_m
    sub = np.arange(0, len(gx), 5)
    s_pred = np.mod((grid_d[sub] - result["shift_m"]) / result["scale"], length)
    predicted = s_pred / step_m
    a_pts = gx[sub] + 1j * gz[sub]
    ring_pts = ring_e + 1j * (sign * ring_n)
    b_arc = (np.interp(s_pred, ring_s, ring_pts.real, period=length)
             + 1j * np.interp(s_pred, ring_s, ring_pts.imag, period=length))
    r_arc, q0, map_scale = gazetteer._procrustes_residual(a_pts, b_arc)
    keep = r_arc <= float(np.percentile(r_arc, 70))
    mean_a = a_pts[keep].mean()
    mean_b = b_arc[keep].mean()
    a_t = q0 * (a_pts - mean_a) + mean_b
    j = gazetteer._local_icp(a_t, predicted, ring_pts.real, ring_pts.imag)
    resid = np.abs(a_t - ring_pts[j])
    inliers = resid <= 10.0
    result.update({"q0": q0, "mean_a": mean_a, "mean_b": mean_b, "ring_pts": ring_pts, "j": j,
                   "resid": resid, "inliers": inliers, "d_sub": grid_d[sub], "a_t": a_t,
                   "lap_len": lap_len, "s_pred": s_pred})
    return result


def signed_offsets_to_ring(fit: dict[str, Any], geometry: dict[str, Any]) -> np.ndarray:
    """Signed lateral offset of every fitted 5 m point from the ring centre, in metres.

    Positive = left of the direction the relation is drawn in (the driving direction): the cross
    product of the ring tangent and the vector from the ring sample to the lap point.
    """
    j = np.asarray(fit["j"], dtype=int)
    east, north = geometry["east"], geometry["north"]
    n = len(east)
    te = (np.roll(east, -1) - np.roll(east, 1))[j]
    tn = (np.roll(north, -1) - np.roll(north, 1))[j]
    norm = np.hypot(te, tn)
    norm[norm == 0] = 1.0
    te, tn = te / norm, tn / norm
    pts = fit["a_t"]
    de = pts.real - east[j % n]
    dn = pts.imag - north[j % n]
    return te * dn - tn * de


def ring_offsets_for_points(fit: dict[str, Any], geometry: dict[str, Any],
                            x: np.ndarray, z: np.ndarray,
                            d: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Signed offset from the ring centre (positive = left of travel) and ring width per point."""
    east, north = geometry["east"], geometry["north"]
    n = len(east)
    spacing = geometry["spacing"]
    a = np.asarray(x, float) + 1j * np.asarray(z, float)
    a_t = fit["q0"] * (a - fit["mean_a"]) + fit["mean_b"]
    s_pred = np.mod((np.asarray(d, float) - fit["shift_m"]) / fit["scale"],
                    geometry["ring"].length_m)
    j0 = np.round(s_pred / spacing).astype(int)
    jj = np.empty(len(d), dtype=int)
    for k, base in enumerate(j0):
        cand = (base + np.arange(-40, 41)) % n
        jj[k] = cand[np.abs(a_t[k] - (east[cand] + 1j * north[cand])).argmin()]
    te = (np.roll(east, -1) - np.roll(east, 1))[jj]
    tn = (np.roll(north, -1) - np.roll(north, 1))[jj]
    norm = np.hypot(te, tn)
    norm[norm == 0] = 1.0
    te, tn = te / norm, tn / norm
    de = a_t.real - east[jj]
    dn = a_t.imag - north[jj]
    return te * dn - tn * de, geometry["width"][jj]


def ring_point_in_game(fit: dict[str, Any], geometry: dict[str, Any],
                       s_m: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Ring sample at arc ``s_m`` (metres) mapped into the game's x/z frame by the fit's inverse map."""
    east, north = geometry["east"], geometry["north"]
    k = ring_sample_index(geometry, s_m)
    b = east[k] + 1j * north[k]
    q0 = fit["q0"]
    a = np.conj(q0) * (b - fit["mean_b"]) / (abs(q0) ** 2) + fit["mean_a"]
    return a.real, a.imag


# ------------------------------------------------------------------------------------ corridor
def heading_of(xs: Sequence[float | None], zs: Sequence[float | None]) -> list[float]:
    out: list[float] = []
    for index in range(len(xs)):
        a = max(0, index - 1)
        b = min(len(xs) - 1, index + 1)
        dx = (xs[b] or 0.0) - (xs[a] or 0.0)
        dz = (zs[b] or 0.0) - (zs[a] or 0.0)
        out.append(math.atan2(dz, dx))
    return out


def source_rows(lap: Any, grid: Sequence[float]) -> list[float | None]:
    """The row distance each grid cell is sampled from — ``_sample``'s own index walk.

    A cell filled from a row more than ``tl.ROW_GAP_M`` behind it is ``None``; a cell whose
    nearest row is several metres behind it is a repeated (stale) position, and the study flags
    those separately because ``charts._lateral`` reads a missing reference cell as 0.
    """
    dist = [float(v) for v in lap.d if v is not None]
    out: list[float | None] = []
    index = 0
    for g in grid:
        while index + 1 < len(dist) and dist[index + 1] <= g:
            index += 1
        if index < len(dist) and g - dist[index] > tl.ROW_GAP_M:
            out.append(None)
        else:
            out.append(dist[index] if index < len(dist) else None)
    return out


def fresh_of(lap: Any, grid: Sequence[float], *, stale_m: float = 3.0) -> np.ndarray:
    src = source_rows(lap, grid)
    return np.array([s is not None and (float(g) - s) <= stale_m for g, s in zip(grid, src)])


def per_lap_offsets(laps: Sequence[Any], reference_index: int,
                    reference: dict[str, Any], gate_m: float) -> dict[str, Any]:
    """File every on-road cell of every lap to its nearest station on the reference line."""
    grid = reference["grid"]
    xs, zs, heading = reference["xs"], reference["zs"], reference["heading"]
    fresh = reference["fresh"]
    ref_grid = np.asarray(grid, dtype=float)
    ref_arrays = tl._position_arrays(xs, zs)
    n = len(grid)
    low = np.full((len(laps), n), np.nan)
    high = np.full((len(laps), n), np.nan)
    filed = np.zeros(len(laps), dtype=int)
    rejected_gate = np.zeros(len(laps), dtype=int)
    rejected_none = np.zeros(len(laps), dtype=int)
    rejected_stale = np.zeros(len(laps), dtype=int)
    gate_shifts: list[float] = []
    for k, lap in enumerate(laps):
        own = grid if k == reference_index else tl._grid_of(lap, tl.BAND_M)
        own_x = xs if k == reference_index else tl._sample(lap, "x_m", own)
        own_z = zs if k == reference_index else tl._sample(lap, "z_m", own)
        on_road = tl._on_road(lap, own)
        if k == reference_index:
            for row, (xx, zz, ok) in enumerate(zip(own_x, own_z, on_road)):
                if not ok or xx is None or zz is None:
                    continue
                i = bisect.bisect_left(grid, float(own[row]))
                i = min(max(i, 0), n - 1)
                if not fresh[i]:
                    rejected_stale[k] += 1
                    continue
                low[k, i] = 0.0
                high[k, i] = 0.0
                filed[k] += 1
            continue
        asked = [row for row, (xx, zz, ok) in enumerate(zip(own_x, own_z, on_road))
                 if ok and xx is not None and zz is not None]
        if not asked:
            continue
        at_m = np.array([float(own[row]) for row in asked], dtype=float)
        found = tl._station_near_many(
            xs, zs, grid, np.searchsorted(ref_grid, at_m, side="left"),
            np.array([own_x[row] for row in asked], dtype=float),
            np.array([own_z[row] for row in asked], dtype=float),
            at_m, tl.BAND_SEARCH_M, ref_arrays, ref_grid)
        for row, station in zip(asked, found):
            if station is None:
                rejected_none[k] += 1
                continue
            shift = abs(float(station) - float(own[row]))
            if shift > gate_m:
                rejected_gate[k] += 1
                continue
            i = bisect.bisect_left(grid, float(station))
            i = min(max(i, 0), n - 1)
            if not fresh[i]:
                rejected_stale[k] += 1
                continue
            gate_shifts.append(shift)
            offset = charts._lateral(xs, zs, grid, heading, float(station),
                                     float(own_x[row]), float(own_z[row]))
            if np.isnan(low[k, i]) or offset < low[k, i]:
                low[k, i] = offset
            if np.isnan(high[k, i]) or offset > high[k, i]:
                high[k, i] = offset
            filed[k] += 1
    return {"low": low, "high": high, "filed": filed, "rejected_gate": rejected_gate,
            "rejected_none": rejected_none, "rejected_stale": rejected_stale,
            "gate_shift": summary_stats(gate_shifts)}


def smooth_corridor(low: np.ndarray, high: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    """The band's own smoothing: +/- 8 m window, min for the low side and max for the high side."""
    half = max(0, int(round(tl.SMOOTH_M / (2 * tl.BAND_M))))
    out_low = np.full(n, np.nan)
    out_high = np.full(n, np.nan)
    for i in range(n):
        a, b = max(0, i - half), min(n, i + half + 1)
        lo = low[:, a:b]
        hi = high[:, a:b]
        if np.isfinite(lo).any():
            out_low[i] = float(np.nanmin(lo))
        if np.isfinite(hi).any():
            out_high[i] = float(np.nanmax(hi))
    return out_low, out_high


def corridor_from(low: np.ndarray, high: np.ndarray, n: int) -> dict[str, Any]:
    lo, hi = smooth_corridor(low, high, n)
    width = hi - lo
    covered = np.isfinite(width)
    return {"low": lo, "high": hi, "width": width, "covered": covered,
            "width_stats": summary_stats(width[covered]) if covered.any() else {"n": 0},
            "percentiles": pct(width[covered]) if covered.any() else {"n": 0},
            "covered_stations": int(covered.sum()), "stations": int(n)}


def corridor_summary(corridor: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in corridor.items()
            if key not in ("low", "high", "width", "covered")}


def corridor_width_curve(low: np.ndarray, high: np.ndarray, n: int, *, permutations: int = 30,
                         seed: int = 7) -> list[dict[str, Any]]:
    """Median corridor width after k laps, averaged over random lap orders."""
    rng = np.random.default_rng(seed)
    laps = low.shape[0]
    medians: list[list[float]] = [[] for _ in range(laps + 1)]
    for _ in range(permutations):
        order = rng.permutation(laps)
        for k in range(1, laps + 1):
            chosen = order[:k]
            lo, hi = smooth_corridor(low[chosen], high[chosen], n)
            width = (hi - lo)
            ok = np.isfinite(width)
            if ok.any():
                medians[k].append(float(np.median(width[ok])))
    out = []
    for k in range(1, laps + 1):
        values = medians[k]
        out.append({"laps": k,
                    "median_width_m": round(float(np.mean(values)), 2) if values else None,
                    "min": round(float(np.min(values)), 2) if values else None,
                    "max": round(float(np.max(values)), 2) if values else None})
    return out


def fit_width_curve(curve: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Least-squares fit of the measured median width to w(N) = a * N / (N + b).

    ``a`` is the width the driver's lines would approach with many laps of the same kind
    (the asymptote), ``b`` the laps at which half of it is reached.  A coarse grid search over
    (a, b) followed by a local refinement: the curve is two numbers and a closed-form fit is not
    the point; what matters is whether the asymptote is near the mapped road width or far below.
    """
    pts = [(int(row["laps"]), float(row["median_width_m"])) for row in curve
           if row.get("median_width_m") is not None and int(row["laps"]) >= 2]
    if len(pts) < 3:
        return {}
    ns = np.array([p[0] for p in pts], float)
    ws = np.array([p[1] for p in pts], float)

    def loss(a: float, b: float) -> float:
        pred = a * ns / (ns + b)
        return float(np.sum((pred - ws) ** 2))

    best = (float("inf"), 0.0, 0.0)
    for a in np.arange(1.0, 12.0, 0.05):
        for b in np.arange(0.5, 30.0, 0.25):
            value = loss(float(a), float(b))
            if value < best[0]:
                best = (value, float(a), float(b))
    _, a0, b0 = best
    for a in np.arange(a0 - 0.1, a0 + 0.1001, 0.01):
        for b in np.arange(max(0.1, b0 - 0.5), b0 + 0.501, 0.05):
            value = loss(float(a), float(b))
            if value < best[0]:
                best = (value, float(a), float(b))
    value, a, b = best
    rms = math.sqrt(value / len(pts))
    return {"a_m": round(a, 2), "b_laps": round(b, 2), "rms_m": round(rms, 3),
            "model": "median width(N) = a * N / (N + b)"}


def compare_corridors(a: dict[str, Any], b: dict[str, Any], grid: Sequence[float],
                      corners, label_a: str, label_b: str) -> dict[str, Any]:
    """Per-station difference of two corridors (same reference line)."""
    common = np.isfinite(a["low"]) & np.isfinite(b["low"])
    dl = (a["low"] - b["low"])[common]
    dh = (a["high"] - b["high"])[common]
    dw = (a["width"] - b["width"])[common]
    out = {
        "common_stations": int(common.sum()),
        "low_diff": summary_stats(np.abs(dl)),
        "high_diff": summary_stats(np.abs(dh)),
        "width_diff_median": round(float(np.median(dw)), 2) if dw.size else None,
        "a_wider_share": round(float((dw > 0).mean()), 3) if dw.size else None,
        "top_a_wider": top_stretches(
            [(float(grid[i]), float(max(0.0, a["width"][i] - b["width"][i])))
             for i in np.flatnonzero(common)], corners),
    }
    out["labels"] = [label_a, label_b]
    return out


# ---------------------------------------------------------------------------------- main study
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sessions", default="sessions")
    ap.add_argument("--relation", default="analysis/data/osm/relation-38566.json")
    ap.add_argument("--names", default="analysis/data/nordschleife-2025-24hr-names.json")
    ap.add_argument("--out", default="track-edges-out")
    ap.add_argument("--pool", default=None,
                    help="a sessions-shaped folder to measure as a pool (e.g. the 163-folder copy pool)")
    args = ap.parse_args()

    sessions = Path(args.sessions)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    corners = corners_by_distance(Path(args.names))
    geometry = ring_geometry(json.loads(Path(args.relation).read_text(encoding="utf-8")))
    ring = geometry["ring"]
    results: dict[str, Any] = {}

    # ---- drives and laps ---------------------------------------------------------------
    drives: dict[str, dict[str, Any]] = {}
    native_drives: list[Path] = []
    for folder in folder_names(sessions):
        answer = core_session.summary(folder)
        source = str(answer.get("source") or "")
        meta = {"source": source, "track": answer.get("track"), "layout": answer.get("layout"),
                "car": answer.get("car"), "qualifying": qualifying_numbers(folder),
                "whole_timed": whole_timed_numbers(folder),
                "last_lap_file": None}
        paths = dict(timeloss.lap_files(folder))
        if paths:
            meta["last_lap_file"] = Path(paths[max(paths)]).name
        drives[folder.name] = meta
        if source.startswith("native") and str(answer.get("track")) == "Nurburgring_2020":
            native_drives.append(folder)
    results["drives"] = drives

    # the two native Nordschleife drives: their qualifying laps are the study's counted set
    laps_by_drive: dict[str, dict[int, Any]] = {}
    for folder in native_drives:
        paths = dict(timeloss.lap_files(folder))
        laps_by_drive[folder.name] = {num: load_lap(paths[num], num)
                                      for num in range(1, 100) if num in paths}
    qualifying: list[tuple[Path, int, Any]] = []
    for folder in native_drives:
        for num in drives[folder.name]["qualifying"]:
            qualifying.append((folder, num, laps_by_drive[folder.name][num]))
    whole_timed: list[tuple[Path, int, Any, bool]] = []
    for folder in native_drives:
        for num, valid in drives[folder.name]["whole_timed"]:
            if num in laps_by_drive[folder.name]:
                whole_timed.append((folder, num, laps_by_drive[folder.name][num], valid))
    results["study_sets"] = {
        "native_drives": [p.name for p in native_drives],
        "qualifying": [{"drive": f.name, "lap": n} for f, n, _ in qualifying],
        "qualifying_count": len(qualifying),
        "whole_timed": [{"drive": f.name, "lap": n, "valid": v} for f, n, _, v in whole_timed],
        "whole_timed_count": len(whole_timed),
    }

    # ---- rows and terrain -----------------------------------------------------------------
    terrain_codes: Counter[int] = Counter()
    rows_summary = []
    stations_with_off: set[int] = set()
    off_any_station: set[int] = set()
    for folder, num, lap in qualifying:
        d = np.asarray(lap.d, float)
        spacing = np.diff(d[np.isfinite(d)])
        spacing = spacing[spacing > 0]
        has_terrain = lap.has(*WHEEL_COLUMNS)
        codes = [lap.get(col) for col in WHEEL_COLUMNS] if has_terrain else []
        offs = [np.isin(code, list(OFF_SURFACE)) for code in codes] if has_terrain else []
        if has_terrain:
            for code in codes:
                for value in code[np.isfinite(code)]:
                    terrain_codes[int(value)] += 1
            off_count = np.sum(offs, axis=0) if offs else np.zeros(len(d), int)
            any_off = off_count >= 1
            stalls = set()
            for i in np.flatnonzero(any_off & np.isfinite(d)):
                stalls.add(int(round(float(d[i]) / 2.0)) * 2)
            off_any_station |= stalls
        else:
            off_count = np.zeros(len(d), int)
        rows_summary.append({
            "drive": folder.name, "lap": num, "rows": int(len(d)),
            "median_spacing_m": round(float(np.median(spacing)), 2) if spacing.size else None,
            "d_min_m": round(float(d[np.isfinite(d)].min()), 1) if np.isfinite(d).any() else None,
            "d_max_m": round(float(d[np.isfinite(d)].max()), 1) if np.isfinite(d).any() else None,
            "has_terrain": bool(has_terrain),
            "rows_off_any": int(np.sum(off_count >= 1)),
            "rows_off_1": int(np.sum(off_count == 1)),
            "rows_off_2plus": int(np.sum(off_count >= 2)),
            "share_off_rows": round(float(np.mean(off_count >= 1)), 5) if len(d) else None,
        })
    results["rows"] = {
        "laps": rows_summary,
        "terrain_codes": {str(k): {"name": _terrain_name(k), "samples": int(v)}
                          for k, v in sorted(terrain_codes.items())},
        "terrain_off_codes": sorted(int(c) for c in OFF_SURFACE),
        "stations_with_any_off_row_qualifying": len(off_any_station),
        "stations_total": 12695,
    }

    # ---- the existing analysis: track_limits.band -----------------------------------------
    bands = {}
    for folder in native_drives:
        t0 = time.perf_counter()
        band = tl.band(folder)
        elapsed = time.perf_counter() - t0
        t0 = time.perf_counter()
        tl.band(folder)
        warm = time.perf_counter() - t0
        if band is None:
            bands[folder.name] = {"band": None}
            continue
        low = np.array([np.nan if v is None else v for v in band.low])
        high = np.array([np.nan if v is None else v for v in band.high])
        width = high - low
        bands[folder.name] = {
            "reference": int(band.reference), "laps": [int(x) for x in band.laps],
            "stations": len(band.grid), "covered": int(np.isfinite(width).sum()),
            "width": summary_stats(width[np.isfinite(width)]),
            "percentiles": pct(width[np.isfinite(width)]),
            "cold_s": round(elapsed, 3), "warm_s": round(warm, 4),
            "worst": top_stretches(
                [(float(band.grid[i]), float(width[i])) for i in range(len(width))
                 if np.isfinite(width[i])], corners, limit=6),
        }
    results["existing_band"] = bands

    # ---- OSM ring / anchor / driven line against the mapped outline -----------------------
    osm = {
        "ring_length_m": round(float(ring.length_m), 1),
        "ways": len(ring.ways),
        "ways_with_width": int(sum(1 for w in geometry["ways"] if w["width"] is not None)),
        "widths": dict(sorted(Counter(str(w["width"]) for w in geometry["ways"]).items(),
                              key=lambda kv: float(kv[0]) if kv[0].replace(".", "", 1).isdigit() else 0)),
    }
    w_ring = geometry["width"]
    finite_w = w_ring[np.isfinite(w_ring)]
    osm["width_stats"] = summary_stats(finite_w)
    osm["width_by_length"] = {
        "median": round(float(np.median(finite_w)), 2) if finite_w.size else None,
        "mean": round(float(finite_w.mean()), 2) if finite_w.size else None,
        "share_below_9m": round(float((finite_w < 9.0).mean()), 3) if finite_w.size else None,
    }
    results["osm"] = osm

    # fastest qualifying lap is the corridor's reference line
    qualifying_sorted = sorted(qualifying, key=lambda item: float(item[2].time_s or 0.0))
    ref_folder, ref_num, ref_lap = qualifying_sorted[0]
    grid = tl._grid_of(ref_lap, tl.BAND_M)
    xs = tl._sample(ref_lap, "x_m", grid)
    zs = tl._sample(ref_lap, "z_m", grid)
    heading = heading_of(xs, zs)
    n_stations = len(grid)
    fresh = fresh_of(ref_lap, grid, stale_m=3.0)
    reference = {"grid": grid, "xs": xs, "zs": zs, "heading": heading,
                 "lap": ref_lap, "drive": ref_folder.name, "number": ref_num, "fresh": fresh}
    results["reference_lap"] = {"drive": ref_folder.name, "lap": ref_num,
                                "time_s": float(ref_lap.time_s or 0.0),
                                "stations": n_stations, "grid": [grid[0], grid[-1]],
                                "fresh_stations": int(fresh.sum()),
                                "stale_stations": int((~fresh).sum())}

    # per-lap anchor fits and offsets to the ring
    fits: list[dict[str, Any]] = []
    fit_by_lap: dict[tuple[str, int], dict[str, Any]] = {}
    all_offsets: list[float] = []
    all_excess: list[float] = []
    all_abs: list[float] = []
    for folder, num, lap in qualifying:
        t0 = time.perf_counter()
        fit = anchor_on_lap(lap, ring)
        if fit.get("status") != "measured":
            continue
        offsets = signed_offsets_to_ring(fit, geometry)
        fit_by_lap[(folder.name, num)] = fit
        widths = geometry["width"][np.asarray(fit["j"], dtype=int) % len(w_ring)]
        abs_off = np.abs(offsets)
        excess = np.maximum(0.0, abs_off - widths / 2.0)
        inlier = fit["inliers"]
        d_sub = fit["d_sub"]
        # ring width / offset are only meaningful where the lap is in the ring's window
        valid = inlier & np.isfinite(widths)
        all_offsets.append(offsets[valid])
        all_abs.append(abs_off[valid])
        all_excess.append(excess[valid])
        outside = valid & (excess > 0)
        fit["elapsed_s"] = time.perf_counter() - t0
        fits.append({"drive": folder.name, "lap": num, "anchor": {
            k: fit.get(k) for k in ("status", "scale", "shift_m", "wrap_m", "ring_length_m",
                                    "lap_length_m", "rigid_rotation_deg", "rigid_scale",
                                    "reflected", "correlation", "residual_m",
                                    "frac_within_inlier_m", "window_m", "matched_points")},
            "elapsed_s": round(fit["elapsed_s"], 2),
            "inliers": int(valid.sum()),
            "median_abs_offset_m": round(float(np.median(abs_off[valid])), 2),
            "mean_signed_offset_m": round(float(np.mean(offsets[valid])), 2),
            "p95_abs_offset_m": round(float(np.percentile(abs_off[valid], 95)), 2),
            "max_abs_offset_m": round(float(np.max(abs_off[valid])), 2),
            "outside_points": int(outside.sum()),
            "outside_share": round(float(outside.sum() / max(1, valid.sum())), 4),
            "median_excess_m": round(float(np.median(excess[outside])), 2) if outside.any() else None,
            "p95_excess_m": round(float(np.percentile(excess[outside], 95)), 2) if outside.any() else None,
            "max_excess_m": round(float(np.max(excess[outside])), 2) if outside.any() else None,
            "top_outside": top_stretches(
                [(float(d_sub[i]), float(excess[i])) for i in np.flatnonzero(outside)], corners),
        })
        if folder == ref_folder and num == ref_num:
            reference["fit"] = fit
        # csv for this lap
        name = f"offsets_{folder.name[-12:]}_{num}.csv"
        with open(out_dir / name, "w", encoding="utf-8") as fh:
            fh.write("d_m,offset_m,abs_offset_m,width_m,excess_m,inlier\n")
            for i in range(len(d_sub)):
                fh.write(f"{d_sub[i]:.2f},{offsets[i]:.3f},{abs_off[i]:.3f},"
                         f"{widths[i]:.2f},{excess[i]:.3f},{int(bool(inlier[i]))}\n")
    # the invalid whole timed laps are only used for the terrain edge evidence: fit them too
    extra_fits = 0
    for folder, num, lap, _valid in whole_timed:
        if (folder.name, num) in fit_by_lap:
            continue
        fit = anchor_on_lap(lap, ring)
        if fit.get("status") == "measured":
            fit_by_lap[(folder.name, num)] = fit
            extra_fits += 1
    results["anchor_fits"] = fits
    results["anchor_fits_extra"] = extra_fits
    if "fit" not in reference:
        print("the reference lap did not anchor to the OSM ring; stopping"); return 1
    all_offsets = np.concatenate(all_offsets)
    all_abs = np.concatenate(all_abs)
    all_excess = np.concatenate(all_excess)
    outside = all_excess > 0
    results["driven_vs_ring"] = {
        "points": int(all_abs.size),
        "abs_offset_m": summary_stats(all_abs),
        "signed_offset": {"median": round(float(np.median(all_offsets)), 2),
                          "mean": round(float(np.mean(all_offsets)), 2),
                          "p5": round(float(np.percentile(all_offsets, 5)), 2),
                          "p95": round(float(np.percentile(all_offsets, 95)), 2)},
        "outside_points": int(outside.sum()),
        "outside_share": round(float(outside.mean()), 4),
        "excess_m": summary_stats(all_excess[outside]) if outside.any() else {"n": 0},
    }

    # ---- pooled corridor on the reference line --------------------------------------------
    lap_list = [lap for _f, _n, lap in qualifying]
    lap_ids = [{"drive": f.name[-12:], "lap": n} for f, n, _ in qualifying]
    t0 = time.perf_counter()
    filed = per_lap_offsets(lap_list, 0, reference, STATION_GATE_M)
    t_corridor = time.perf_counter() - t0
    low, high = filed["low"], filed["high"]
    n_laps = len(lap_list)
    pooled = corridor_from(low, high, n_stations)
    by_drive: dict[str, list[int]] = {}
    for k, (folder, _num, _lap) in enumerate(qualifying):
        by_drive.setdefault(folder.name, []).append(k)
    # the full arrays are kept for the comparisons below; the summary is what goes in the JSON
    full_by_drive = {name: corridor_from(low[idxs], high[idxs], n_stations)
                     for name, idxs in by_drive.items()}
    drive_corridors = {name: corridor_summary(corridor)
                       for name, corridor in full_by_drive.items()}
    curve = corridor_width_curve(low, high, n_stations)
    curve_fit = fit_width_curve(curve)
    # leave-one-out
    loo = []
    for k in range(n_laps):
        keep = [i for i in range(n_laps) if i != k]
        c = corridor_from(low[keep], high[keep], n_stations)
        common = np.isfinite(c["low"]) & np.isfinite(pooled["low"])
        diff_lo = np.abs(c["low"][common] - pooled["low"][common])
        diff_hi = np.abs(c["high"][common] - pooled["high"][common])
        loo.append({"left_out": lap_ids[k],
                    "median_low_change_m": round(float(np.median(diff_lo)), 3),
                    "median_high_change_m": round(float(np.median(diff_hi)), 3),
                    "p95_low_change_m": round(float(np.percentile(diff_lo, 95)), 3),
                    "p95_high_change_m": round(float(np.percentile(diff_hi, 95)), 3),
                    "max_low_change_m": round(float(diff_lo.max()), 2),
                    "max_high_change_m": round(float(diff_hi.max()), 2)})
    results["corridor"] = {
        "reference": results["reference_lap"],
        "laps": lap_ids,
        "gate_m": STATION_GATE_M,
        "gate_rejected": int(filed["rejected_gate"].sum()),
        "gate_none": int(filed["rejected_none"].sum()),
        "stale_rejected": int(filed["rejected_stale"].sum()),
        "gate_shift": filed["gate_shift"],
        "filed_per_lap": [int(x) for x in filed["filed"]],
        "pooled": corridor_summary(pooled),
        "by_drive": drive_corridors,
        "width_curve": curve,
        "width_curve_fit": curve_fit,
        "leave_one_out": loo,
        "build_s": round(t_corridor, 3),
        "build_s_second": None,
    }
    t0 = time.perf_counter()
    per_lap_offsets(lap_list, 0, reference, STATION_GATE_M)
    results["corridor"]["build_s_second"] = round(time.perf_counter() - t0, 3)

    # compare the two drives' corridors and the pooled one against the 4-lap drive
    one_name = native_drives[0].name if native_drives[0].name in full_by_drive else next(iter(full_by_drive))
    # the 12 Dec drive is the one whose name starts with 2026-12-12
    dec = next((n for n in full_by_drive if n.startswith("2026-12-12")), one_name)
    old = next((n for n in full_by_drive if n.startswith("2026-11-29")), one_name)
    results["corridor"]["drive_vs_drive"] = compare_corridors(
        full_by_drive[dec], full_by_drive[old], grid, corners, "2026-12-12", "2026-11-29")
    results["corridor"]["pooled_vs_dec"] = compare_corridors(
        pooled, full_by_drive[dec], grid, corners, "pooled 11", "2026-12-12")
    results["corridor"]["pooled_vs_old"] = compare_corridors(
        pooled, full_by_drive[old], grid, corners, "pooled 11", "2026-11-29")

    # ---- corridor against the mapped outline (OSM centre + width) -------------------------
    fit = reference["fit"]
    s_of_d = np.mod((np.asarray(grid, float) - fit["shift_m"]) / fit["scale"], ring.length_m)
    ring_x, ring_z = ring_point_in_game(fit, geometry, s_of_d)
    ring_offset = np.array([charts._lateral(xs, zs, grid, heading, float(grid[i]),
                                            float(ring_x[i]), float(ring_z[i]))
                            for i in range(n_stations)])
    ring_w = geometry["width"][ring_sample_index(geometry, s_of_d)]
    window_lo, window_hi = (fit["window_m"] or [0.0, 0.0])
    in_window = (np.asarray(grid) >= window_lo) & (np.asarray(grid) <= window_hi)
    has_corridor = np.isfinite(pooled["low"]) & np.isfinite(pooled["high"])
    has_ring = np.isfinite(ring_w) & in_window
    both = has_corridor & has_ring & fresh
    lo, hi = pooled["low"], pooled["high"]
    osm_lo = ring_offset - ring_w / 2.0
    osm_hi = ring_offset + ring_w / 2.0
    inside = both & (lo >= osm_lo) & (hi <= osm_hi)
    excess_lo = np.where(both, np.maximum(0.0, osm_lo - lo), np.nan)
    excess_hi = np.where(both, np.maximum(0.0, hi - osm_hi), np.nan)
    outside = both & ((excess_lo > 0) | (excess_hi > 0))
    used_share = np.where(both, (hi - lo) / ring_w, np.nan)
    centre_diff = np.where(both, (lo + hi) / 2.0 - ring_offset, np.nan)
    results["corridor_vs_osm"] = {
        "stations_in_window": int(has_ring.sum()),
        "stations_fresh_in_window": int((has_ring & fresh).sum()),
        "stations_both": int(both.sum()),
        "corridor_inside_osm_band_share": round(float(inside.sum() / max(1, both.sum())), 4),
        "outside_stations": int(outside.sum()),
        "excess_m": summary_stats(np.concatenate([excess_lo[outside], excess_hi[outside]]))
        if outside.any() else {"n": 0},
        "corridor_width_vs_osm_width": {
            "median_ratio": round(float(np.nanmedian(used_share)), 3),
            "p10_ratio": round(float(np.nanpercentile(used_share, 10)), 3),
            "p90_ratio": round(float(np.nanpercentile(used_share, 90)), 3),
            "corridor_wider_than_osm_stations": int((both & ((hi - lo) > ring_w)).sum()),
        },
        "centre_offset_m": summary_stats(np.abs(centre_diff[both])),
        "unused_margin_m": {
            "left": summary_stats((lo - osm_lo)[both]),
            "right": summary_stats((osm_hi - hi)[both]),
        },
        "top_outside": top_stretches(
            [(float(grid[i]), float(max(excess_lo[i], excess_hi[i])))
             for i in np.flatnonzero(outside)], corners),
        "top_narrow_osm": top_stretches(
            [(float(grid[i]), float((lo[i] - hi[i]) + ring_w[i]))
             for i in np.flatnonzero(both & ((hi - lo) > ring_w))], corners),
    }
    # ring centre and unit left normal in the game's x/z frame, per station (for the pictures)
    k_idx = ring_sample_index(geometry, s_of_d)
    n_ring = len(geometry["east"])
    te_r = (np.roll(geometry["east"], -1) - np.roll(geometry["east"], 1))[k_idx]
    tn_r = (np.roll(geometry["north"], -1) - np.roll(geometry["north"], 1))[k_idx]
    norm_r = np.hypot(te_r, tn_r)
    norm_r[norm_r == 0] = 1.0
    te_r, tn_r = te_r / norm_r, tn_r / norm_r
    left_r = -tn_r + 1j * te_r                      # left normal in the ring frame
    left_g = fit["q0"] * left_r
    left_g = left_g / np.abs(left_g)
    ring_nx, ring_nz = left_g.real, left_g.imag
    # write corridor.csv
    with open(out_dir / "corridor.csv", "w", encoding="utf-8") as fh:
        fh.write("d_m,ref_x_m,ref_z_m,ref_offset_from_ring_m,ring_width_m,"
                 "ring_x_m,ring_z_m,ring_nx,ring_nz,"
                 "low_11_m,high_11_m,width_11_m,low_4_m,high_4_m,width_4_m,"
                 "low_7_m,high_7_m,width_7_m\n")
        dec_c = full_by_drive[dec]
        old_c = full_by_drive[old]
        for i in range(n_stations):
            def fmt(v):
                return "" if v is None or not np.isfinite(v) else f"{float(v):.3f}"
            in_w = bool(in_window[i] and fresh[i])
            fh.write(f"{grid[i]:.1f},{fmt(xs[i])},{fmt(zs[i])},"
                     f"{fmt(ring_offset[i]) if in_w else ''},"
                     f"{fmt(ring_w[i]) if in_w else ''},"
                     f"{fmt(ring_x[i]) if in_window[i] else ''},"
                     f"{fmt(ring_z[i]) if in_window[i] else ''},"
                     f"{fmt(ring_nx[i]) if in_window[i] else ''},"
                     f"{fmt(ring_nz[i]) if in_window[i] else ''},"
                     f"{fmt(pooled['low'][i])},{fmt(pooled['high'][i])},"
                     f"{fmt(pooled['width'][i])},{fmt(dec_c['low'][i])},{fmt(dec_c['high'][i])},"
                     f"{fmt(dec_c['width'][i])},{fmt(old_c['low'][i])},{fmt(old_c['high'][i])},"
                     f"{fmt(old_c['width'][i])}\n")

    # ---- terrain edge events --------------------------------------------------------------
    edge_report: dict[str, Any] = {}
    for label, lap_set in (("qualifying", [(f, n, l, True) for f, n, l in qualifying]),
                           ("whole_timed", whole_timed)):
        any_rows = 0
        single_rows = 0
        two_side_rows = 0
        single_stations: set[int] = set()
        off_stations: set[int] = set()
        single_offsets: list[float] = []
        single_gap_to_corridor: list[float] = []
        ring_single_abs: list[float] = []
        ring_single_outer_excess: list[float] = []
        ring_single_map_edge_in_interval: list[bool] = []
        ring_single_pairs: list[list[float]] = []
        single_codes: Counter[int] = Counter()
        side_counts: Counter[str] = Counter()
        off_bins: Counter[int] = Counter()
        events = 0
        excursions_total = 0
        pit_lane_total = 0
        per_lap = []
        for folder, num, lap, valid in lap_set:
            if not lap.has(*WHEEL_COLUMNS):
                continue
            d = np.asarray(lap.d, float)
            x = np.asarray(lap.get("x_m"), float)
            z = np.asarray(lap.get("z_m"), float)
            good = np.isfinite(d) & np.isfinite(x) & np.isfinite(z)
            report = find_excursions(lap, track_length_m=float(np.nanmax(d)))
            pit_spans = [(float(e.start_m), float(e.end_m)) for e in report.pit_lane]
            in_pit = np.zeros(len(d), dtype=bool)
            for a, b in pit_spans:
                in_pit |= (d >= a) & (d <= b)
            good = good & ~in_pit
            off = np.stack([np.isin(lap.get(col), list(OFF_SURFACE)) for col in WHEEL_COLUMNS])
            off = off & good[None, :]
            left = off[0] | off[2]
            right = off[1] | off[3]
            any_off = off.any(axis=0)
            one = off.sum(axis=0) == 1
            two_side = (left & ~right) | (right & ~left)
            # transitions of any_off along the lap (an excursion begins or ends)
            transitions = int(np.sum(np.diff(any_off.astype(np.int8)) != 0))
            rows = int(good.sum())
            any_rows += int(any_off[good].sum())
            single_rows += int((one & good).sum())
            two_side_rows += int((two_side & ~one & good).sum())
            events += transitions
            excursions_total += len(report.excursions)
            pit_lane_total += len(report.pit_lane)
            # file single-wheel-off rows to the reference stations and measure the offset
            idx = np.flatnonzero(one & good)
            for row in np.flatnonzero(any_off & good):
                off_bins[int(float(d[row]) // 100) * 100] += 1
            for row in idx:
                wheel = int(np.argmax(off[:, row]))
                single_codes[int(lap.get(WHEEL_COLUMNS[wheel])[row])] += 1
                side_counts["left" if wheel in (0, 2) else "right"] += 1
            if idx.size:
                at_m = d[idx]
                stations = tl._station_near_many(
                    xs, zs, grid, np.searchsorted(np.asarray(grid, float), at_m, side="left"),
                    x[idx], z[idx], at_m, tl.BAND_SEARCH_M,
                    tl._position_arrays(xs, zs), np.asarray(grid, float))
                for row, station in zip(idx, stations):
                    if station is None:
                        continue
                    shift = abs(float(station) - float(d[row]))
                    if shift > STATION_GATE_M:
                        continue
                    offs = charts._lateral(xs, zs, grid, heading, float(station),
                                           float(x[row]), float(z[row]))
                    single_offsets.append(abs(offs))
                    single_stations.add(int(round(float(station) / 2.0)) * 2)
                    i = bisect.bisect_left(grid, float(station))
                    i = min(max(i, 0), n_stations - 1)
                    if np.isfinite(pooled["low"][i]) and np.isfinite(pooled["high"][i]):
                        reach = max(abs(pooled["low"][i]), abs(pooled["high"][i]))
                        single_gap_to_corridor.append(max(0.0, abs(offs) - reach))
                for row in idx:
                    off_stations.add(int(round(float(d[row]) / 2.0)) * 2)
                # the same rows against the mapped outline, in the lap's own anchor frame
                lap_fit = fit_by_lap.get((folder.name, num))
                if lap_fit is not None and lap_fit.get("window_m"):
                    wlo, whi = float(lap_fit["window_m"][0]), float(lap_fit["window_m"][1])
                    in_win = (d[idx] >= wlo) & (d[idx] <= whi)
                    if in_win.any():
                        chosen = idx[in_win]
                        o_ring, w_ring = ring_offsets_for_points(
                            lap_fit, geometry, x[chosen], z[chosen], d[chosen])
                        for o_val, w_val in zip(o_ring, w_ring):
                            if not np.isfinite(w_val):
                                continue
                            ring_single_abs.append(abs(float(o_val)))
                            ring_single_outer_excess.append(
                                abs(float(o_val)) + HALF_TRACK_ASSUMED_M - float(w_val) / 2.0)
                            ring_single_map_edge_in_interval.append(
                                abs(float(w_val) / 2.0 - abs(float(o_val))) <= HALF_TRACK_ASSUMED_M)
                            ring_single_pairs.append([round(float(w_val) / 2.0, 2),
                                                      round(abs(float(o_val)), 2)])
            per_lap.append({"drive": folder.name, "lap": num, "valid": valid, "rows": rows,
                            "rows_any_off": int(any_off[good].sum()),
                            "rows_single_off": int((one & good).sum()),
                            "rows_two_same_side": int((two_side & ~one & good).sum()),
                            "transitions": transitions,
                            "excursions": len(report.excursions),
                            "pit_lane": len(report.pit_lane)})
        edge_report[label] = {
            "laps": len(lap_set),
            "rows_any_off": any_rows,
            "rows_single_off": single_rows,
            "rows_two_same_side": two_side_rows,
            "transitions": events,
            "excursions": excursions_total,
            "pit_lane_excursions": pit_lane_total,
            "single_stations": len(single_stations),
            "all_off_stations": len(off_stations),
            "stations_total": n_stations,
            "single_offset_abs_m": summary_stats(single_offsets),
            "single_gap_to_clean_corridor_m": summary_stats(single_gap_to_corridor),
            "single_ring_offset_abs_m": summary_stats(ring_single_abs),
            "single_ring_outer_wheel_minus_half_width_m": summary_stats(ring_single_outer_excess),
            "single_ring_map_edge_within_half_track_share": (
                round(float(np.mean(ring_single_map_edge_in_interval)), 3)
                if ring_single_map_edge_in_interval else None),
            "single_ring_pairs_halfwidth_offset": ring_single_pairs,
            "single_codes": {f"{code} {_terrain_name(code)}": int(count)
                             for code, count in sorted(single_codes.items())},
            "single_sides": dict(side_counts),
            "top_off_stretches": [
                {"from_m": float(start), "to_m": float(start + 100),
                 "rows": int(count), "name": corner_name(start + 50.0, corners)}
                for start, count in off_bins.most_common(8)],
            "per_lap": per_lap,
        }
    # the two drift signs: check that left wheels map to one sign of offset
    left_signs = []
    for folder, num, lap in qualifying[:3]:
        if not lap.has(*WHEEL_COLUMNS):
            continue
        d = np.asarray(lap.d, float); x = np.asarray(lap.get("x_m"), float); z = np.asarray(lap.get("z_m"), float)
        off = np.stack([np.isin(lap.get(col), list(OFF_SURFACE)) for col in WHEEL_COLUMNS])
        left = (off[0] | off[2]) & ~(off[1] | off[3]) & np.isfinite(d) & np.isfinite(x) & np.isfinite(z)
        idx = np.flatnonzero(left)[:200]
        if idx.size:
            st = tl._station_near_many(xs, zs, grid, np.searchsorted(np.asarray(grid, float), d[idx], side="left"),
                                       x[idx], z[idx], d[idx], tl.BAND_SEARCH_M,
                                       tl._position_arrays(xs, zs), np.asarray(grid, float))
            for row, station in zip(idx, st):
                if station is not None and abs(float(station) - float(d[row])) <= STATION_GATE_M:
                    left_signs.append(charts._lateral(xs, zs, grid, heading, float(station),
                                                      float(x[row]), float(z[row])))
    edge_report["left_side_offset_sign"] = ("positive" if left_signs and np.median(left_signs) > 0
                                            else "negative" if left_signs else None)
    results["terrain_edges"] = edge_report

    # ---- the copy pool, when named --------------------------------------------------------
    if args.pool:
        import hashlib
        pool = Path(args.pool)
        t0 = time.perf_counter()
        with core_session.one_walk():
            pool_folders = core_session.list_session_folders(pool)
            pool_answers = [core_session.summary(p) for p in pool_folders]
        walk_cold = time.perf_counter() - t0
        t0 = time.perf_counter()
        with core_session.one_walk():
            [core_session.summary(p) for p in pool_folders]
        walk_warm = time.perf_counter() - t0
        bundles: Counter[str] = Counter()
        for folder in pool_folders:
            files = sorted((folder / "laps").glob("lap_*"))
            h = hashlib.sha256()
            for f in files:
                h.update(f.name.encode())
                h.update(f.read_bytes())
            bundles[h.hexdigest()[:12]] += 1
        source_hashes: dict[str, str] = {}
        for folder in native_drives:
            files = sorted((folder / "laps").glob("lap_*"))
            h = hashlib.sha256()
            for f in files:
                h.update(f.name.encode())
                h.update(f.read_bytes())
            source_hashes[folder.name] = h.hexdigest()[:12]
        results["pool"] = {
            "folders": len(pool_folders),
            "sources": dict(Counter(str(a.get("source")) for a in pool_answers)),
            "qualifying_lap_entries": int(sum(len(pb.qualifying(a)) for a in pool_answers)),
            "distinct_lap_bundles": len(bundles),
            "bundle_copies": dict(bundles),
            "source_in_pool": {name: (digest in bundles) for name, digest in source_hashes.items()},
            "walk_cold_s": round(walk_cold, 2), "walk_warm_s": round(walk_warm, 3),
        }

    # ---- cost ----------------------------------------------------------------------------
    results["cost"] = {
        "corridor_11_laps_s": results["corridor"]["build_s"],
        "corridor_11_laps_second_s": results["corridor"]["build_s_second"],
        "band_12dec_cold_s": bands.get(next((n for n in bands if n.startswith("2026-12-12")), ""), {}).get("cold_s"),
        "band_16:03_cold_s": bands.get(next((n for n in bands if n.startswith("2026-11-29")), ""), {}).get("cold_s"),
        "anchor_fit_s": [f.get("elapsed_s") for f in fits],
        "corridor_bytes_float32": int(n_stations * 2 * 4),
        "corridor_bytes_float64": int(n_stations * 2 * 8),
        "facts_cache_lap_kB": None,
    }

    def _plain(value):
        if isinstance(value, np.generic):
            return value.item()
        if isinstance(value, np.ndarray):
            return value.tolist()
        raise TypeError(type(value).__name__)
    (out_dir / "results.json").write_text(json.dumps(results, indent=1, default=_plain), encoding="utf-8")
    print(json.dumps({
        "reference": results["reference_lap"],
        "driven_vs_ring": results["driven_vs_ring"],
        "corridor_pooled": results["corridor"]["pooled"],
        "corridor_vs_osm": {k: v for k, v in results["corridor_vs_osm"].items()
                            if k not in ("top_outside", "top_narrow_osm")},
        "terrain_qualifying": {k: v for k, v in results["terrain_edges"]["qualifying"].items()
                               if k != "per_lap"},
        "terrain_whole": {k: v for k, v in results["terrain_edges"]["whole_timed"].items()
                          if k != "per_lap"},
        "cost": results["cost"],
    }, indent=1, default=_plain))
    return 0


def _terrain_name(code: int) -> str:
    from analysis.offtrack import TERRAIN_NAMES
    return TERRAIN_NAMES.get(int(code), f"surface {int(code)}")


if __name__ == "__main__":
    raise SystemExit(main())
