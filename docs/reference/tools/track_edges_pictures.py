"""Draw the study's pictures from the measurements in ``--out`` (the study script's folder)."""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.patches import Patch
import numpy as np

INK = "#1d1d1f"
MUTED = "#6b6b70"
GRID = "#e6e6ea"
BLUE = "#1d4ed8"
RED = "#b91c1c"
ORANGE = "#ea580c"
GREEN = "#15803d"
PURPLE = "#6d28d9"
TEAL = "#0f766e"
GREY_LINE = "#9aa0aa"


def read_corridor(path: Path):
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    def col(name):
        out = []
        for r in rows:
            v = r.get(name, "")
            out.append(float(v) if v not in ("", None) else np.nan)
        return np.array(out, float)
    return {k: col(k) for k in rows[0].keys()}


def load_lines(sessions: Path, study: dict):
    from analysis import timeloss
    from analysis.mistakes import load_lap
    lines = []
    for item in study["study_sets"]["qualifying"]:
        folder = sessions / item["drive"]
        paths = dict(timeloss.lap_files(folder))
        lap = load_lap(paths[item["lap"]], item["lap"])
        d = np.asarray(lap.d, float)
        x = np.asarray(lap.get("x_m"), float)
        z = np.asarray(lap.get("z_m"), float)
        ok = np.isfinite(d) & np.isfinite(x) & np.isfinite(z)
        step = max(1, len(d) // 6000)
        lines.append({"drive": item["drive"], "lap": item["lap"], "d": d[ok][::step],
                      "x": x[ok][::step], "z": z[ok][::step]})
    return lines


def load_off_points(sessions: Path, study: dict, d0: float, d1: float):
    from analysis import timeloss
    from analysis.mistakes import load_lap
    from analysis.offtrack import OFF_SURFACE
    wheels = ("fl", "fr", "rl", "rr")
    pts = []
    for item in study["study_sets"]["qualifying"]:
        folder = sessions / item["drive"]
        paths = dict(timeloss.lap_files(folder))
        lap = load_lap(paths[item["lap"]], item["lap"])
        d = np.asarray(lap.d, float)
        x = np.asarray(lap.get("x_m"), float)
        z = np.asarray(lap.get("z_m"), float)
        off = np.stack([np.isin(np.asarray(lap.get(f"terrain_{w}"), float), list(OFF_SURFACE))
                        for w in wheels])
        one = (off.sum(axis=0) == 1) & np.isfinite(x) & np.isfinite(z)
        sel = one & (d >= d0) & (d <= d1)
        pts.extend(zip(x[sel].tolist(), z[sel].tolist()))
    return np.array(pts) if pts else np.zeros((0, 2))


def band_polygon(cor: dict, d0: float, d1: float):
    m = np.isfinite(cor["ring_width_m"]) & (cor["d_m"] >= d0) & (cor["d_m"] <= d1)
    x = cor["ring_x_m"][m]
    z = cor["ring_z_m"][m]
    nx = cor["ring_nx"][m]
    nz = cor["ring_nz"][m]
    w = cor["ring_width_m"][m] / 2.0
    upper = np.column_stack([x + nx * w, z + nz * w])
    lower = np.column_stack([x - nx * w, z - nz * w])[::-1]
    return np.vstack([upper, lower]), x, z


def corridor_lines(cor: dict, prefix: str, d0: float, d1: float):
    m = np.isfinite(cor[f"low_{prefix}_m"]) & (cor["d_m"] >= d0) & (cor["d_m"] <= d1)
    d = cor["d_m"][m]
    rx, rz = cor["ref_x_m"][m], cor["ref_z_m"][m]
    # heading of the reference line from its neighbours
    dx = np.gradient(rx)
    dz = np.gradient(rz)
    n = np.hypot(dx, dz)
    n[n == 0] = 1.0
    nx, nz = -dz / n, dx / n          # left normal in the x/z plane
    lo = cor[f"low_{prefix}_m"][m]
    hi = cor[f"high_{prefix}_m"][m]
    left = np.column_stack([rx + nx * hi, rz + nz * hi])
    right = np.column_stack([rx + nx * lo, rz + nz * lo])
    return left, right


def draw_zoom(ax, cor, lines, sessions, study, d0, d1, title, scale_m):
    poly, rx, rz = band_polygon(cor, d0, d1)
    if len(poly):
        ax.fill(poly[:, 0], poly[:, 1], color=ORANGE, alpha=0.16, lw=0, zorder=1)
        ax.plot(rx, rz, color=ORANGE, lw=1.0, ls=(0, (4, 2)), zorder=2)
    for k, line in enumerate(lines):
        m = (line["d"] >= d0) & (line["d"] <= d1)
        if m.any():
            colour = BLUE if line["drive"].startswith("2026-12-12") else TEAL
            ax.plot(line["x"][m], line["z"][m], color=colour, lw=0.7, alpha=0.55, zorder=3)
    for prefix, colour, lw, ls in (("4", BLUE, 1.3, "-"), ("11", INK, 1.8, "-")):
        m = np.isfinite(cor[f"low_{prefix}_m"]) & (cor["d_m"] >= d0) & (cor["d_m"] <= d1)
        if not m.any():
            continue
        d = cor["d_m"][m]
        rx2, rz2 = cor["ref_x_m"][m], cor["ref_z_m"][m]
        dx = np.gradient(rx2); dz = np.gradient(rz2)
        nn = np.hypot(dx, dz); nn[nn == 0] = 1.0
        nx, nz = -dz / nn, dx / nn
        ax.plot(rx2 + nx * cor[f"high_{prefix}_m"][m], rz2 + nz * cor[f"high_{prefix}_m"][m],
                color=colour, lw=lw, ls=ls, zorder=4)
        ax.plot(rx2 + nx * cor[f"low_{prefix}_m"][m], rz2 + nz * cor[f"low_{prefix}_m"][m],
                color=colour, lw=lw, ls=ls, zorder=4)
    off = load_off_points(sessions, study, d0, d1)
    if len(off):
        ax.scatter(off[:, 0], off[:, 1], s=7, color=RED, zorder=6, lw=0)
    ax.set_aspect("equal")
    ax.invert_yaxis()
    ax.set_title(title, fontsize=10, color=INK, loc="left")
    ax.tick_params(labelsize=7, colors=MUTED)
    for spine in ax.spines.values():
        spine.set_color(GRID)
    # scale bar
    x0, x1 = ax.get_xlim(); y0, y1 = ax.get_ylim()
    bx = x0 + 0.06 * (x1 - x0); by = y1 - 0.09 * (y1 - y0)
    ax.plot([bx, bx + scale_m], [by, by], color=INK, lw=2.0, solid_capstyle="butt", zorder=8)
    ax.text(bx + scale_m / 2, by - 0.035 * (y1 - y0), f"{scale_m:g} m", ha="center",
            va="bottom", fontsize=7.5, color=INK, zorder=8)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sessions", default="sessions")
    ap.add_argument("--out", default="track-edges-out")
    ap.add_argument("--pictures", default="track-edges-out/pictures")
    args = ap.parse_args()
    out = Path(args.out)
    pic = Path(args.pictures)
    pic.mkdir(parents=True, exist_ok=True)
    study = json.loads((out / "results.json").read_text(encoding="utf-8"))
    cor = read_corridor(out / "corridor.csv")
    sessions = Path(args.sessions)
    lines = load_lines(sessions, study)

    # ---- figure 1: the whole lap ---------------------------------------------------------
    fig, ax = plt.subplots(figsize=(11.5, 7.2), dpi=150)
    for line in lines:
        colour = BLUE if line["drive"].startswith("2026-12-12") else TEAL
        ax.plot(line["x"], line["z"], color=colour, lw=0.45, alpha=0.45, zorder=2)
    poly, rx, rz = band_polygon(cor, 0.0, 26000.0)
    ax.fill(poly[:, 0], poly[:, 1], color=ORANGE, alpha=0.20, lw=0, zorder=1)
    ax.plot(rx, rz, color=ORANGE, lw=0.8, ls=(0, (4, 2)), zorder=3)
    # 11-lap corridor edges
    m = np.isfinite(cor["low_11_m"])
    rx2, rz2 = cor["ref_x_m"][m], cor["ref_z_m"][m]
    dx = np.gradient(rx2); dz = np.gradient(rz2)
    nn = np.hypot(dx, dz); nn[nn == 0] = 1.0
    nx, nz = -dz / nn, dx / nn
    ax.plot(rx2 + nx * cor["high_11_m"][m], rz2 + nz * cor["high_11_m"][m],
            color=INK, lw=0.4, zorder=4)
    ax.plot(rx2 + nx * cor["low_11_m"][m], rz2 + nz * cor["low_11_m"][m],
            color=INK, lw=0.4, zorder=4)
    # window ends and the GP loop note
    for dmark, label in ((4345.0, "OSM ring window starts\n4,345 m (GP loop end)"),
                         (25050.0, "OSM ring window ends\n25,050 m")):
        i = int(np.argmin(np.abs(cor["d_m"] - dmark)))
        ax.plot(cor["ref_x_m"][i], cor["ref_z_m"][i], "o", ms=4, color=ORANGE)
        ax.annotate(label, (cor["ref_x_m"][i], cor["ref_z_m"][i]),
                    textcoords="offset points", xytext=(8, 8), fontsize=7.5, color=ORANGE)
    ax.set_aspect("equal")
    ax.invert_yaxis()
    ax.tick_params(labelsize=7.5, colors=MUTED)
    for spine in ax.spines.values():
        spine.set_color(GRID)
    ax.set_title("Nürburgring 24 h layout (game x/z, 25 389 m): the driven lines, the 11-lap "
                 "driven corridor (black) and the OpenStreetMap outline ± its width (orange)",
                 fontsize=10.5, color=INK, loc="left")
    legend = [
        Patch(facecolor=ORANGE, alpha=0.25, label="OSM ring ± width/2 (53 ways, 7–12 m)"),
        plt.Line2D([], [], color=ORANGE, lw=1, ls=(0, (4, 2)), label="OSM ring centreline"),
        Patch(facecolor=BLUE, alpha=0.5, label="2026-12-12 lines (4 laps)"),
        Patch(facecolor=TEAL, alpha=0.5, label="2026-11-29 16:03 lines (7 laps)"),
        plt.Line2D([], [], color=INK, lw=1.2, label="11-lap driven corridor edges"),
    ]
    ax.legend(handles=legend, fontsize=7.5, loc="upper left", frameon=False,
              bbox_to_anchor=(0.0, 1.0))
    # scale bar 500 m
    x0, x1 = ax.get_xlim(); y0, y1 = ax.get_ylim()
    bx = x1 - 0.25 * (x1 - x0); by = y1 - 0.06 * (y1 - y0)
    ax.plot([bx, bx + 500], [by, by], color=INK, lw=2.2, solid_capstyle="butt")
    ax.text(bx + 250, by - 0.02 * (y1 - y0), "500 m", ha="center", va="bottom", fontsize=8, color=INK)
    fig.tight_layout()
    fig.savefig(pic / "nordschleife-whole.png", facecolor="white")
    plt.close(fig)

    # ---- figure 2: zooms ----------------------------------------------------------------
    zooms = [
        (10650.0, 10900.0, "Kallenhard 3 (10 650–10 900 m): the corridor pokes 3.6 m past the\n"
                           "mapped band; 112 points of the laps sit outside the width"),
        (11650.0, 11850.0, "Wehrseifen 2 (11 650–11 850 m): red = single wheel off the road\n"
                           "(175 rows); the mapped edge sits near the car centre"),
        (16290.0, 16460.0, "Karussell (16 290–16 460 m): the 4-lap corridor is 6.2 m wide here\n"
                           "(inside vs outside line); 11 laps make it 10.2 m"),
        (24750.0, 25060.0, "Hohenrain 1–2 at the end of the ring window (24 750–25 060 m):\n"
                           "the corridor pokes 3.6 m past the mapped band"),
    ]
    fig, axes = plt.subplots(2, 2, figsize=(12.5, 10.5), dpi=150)
    for ax, (d0, d1, title) in zip(axes.flat, zooms):
        scale = 50 if d1 - d0 < 300 else 100
        draw_zoom(ax, cor, lines, sessions, study, d0, d1, title, scale)
    handles = [
        Patch(facecolor=ORANGE, alpha=0.25, label="OSM ring ± width/2"),
        plt.Line2D([], [], color=ORANGE, lw=1, ls=(0, (4, 2)), label="OSM ring centreline"),
        plt.Line2D([], [], color=BLUE, lw=1.0, alpha=0.7, label="2026-12-12 lines / 4-lap corridor"),
        plt.Line2D([], [], color=TEAL, lw=1.0, alpha=0.7, label="2026-11-29 16:03 lines"),
        plt.Line2D([], [], color=INK, lw=1.6, label="11-lap corridor edges"),
        plt.Line2D([], [], color=RED, marker="o", lw=0, ms=3, label="single wheel off the road"),
    ]
    fig.legend(handles=handles, loc="lower center", ncol=3, fontsize=8.5, frameon=False)
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    fig.savefig(pic / "nordschleife-zooms.png", facecolor="white")
    plt.close(fig)

    # ---- figure 3: the evidence ---------------------------------------------------------
    fig, axes = plt.subplots(2, 2, figsize=(12.5, 8.6), dpi=150)
    ax = axes[0, 0]
    curve = study["corridor"]["width_curve"]
    ns = [r["laps"] for r in curve]
    ws = [r["median_width_m"] for r in curve]
    ax.plot(ns, ws, "o-", color=INK, lw=1.6, ms=4, label="measured median corridor width")
    fit = study["corridor"]["width_curve_fit"]
    xx = np.linspace(1, 60, 200)
    ax.plot(xx, fit["a_m"] * xx / (xx + fit["b_laps"]), color=BLUE, lw=1.4,
            label=f"fit {fit['a_m']:.2f}·N/(N+{fit['b_laps']:.2f}), rms {fit['rms_m']:.3f} m")
    ax.axhline(8.0, color=ORANGE, lw=1.2, ls="--", label="OSM width median 8.0 m")
    ax.axvline(11, color=MUTED, lw=0.8, ls=":")
    ax.text(11.5, 1.0, "11 laps\nhere", fontsize=7.5, color=MUTED)
    ax.set_xlabel("qualifying laps of the same driver", fontsize=8.5)
    ax.set_ylabel("median corridor width (m)", fontsize=8.5)
    ax.set_xlim(0, 60); ax.set_ylim(0, 9)
    ax.tick_params(labelsize=7.5, colors=MUTED)
    ax.grid(color=GRID, lw=0.6)
    ax.legend(fontsize=7.5, frameon=False)
    ax.set_title("(a) the corridor widens slowly and levels off near 3.2 m", fontsize=9.5,
                 loc="left", color=INK)

    # (b) |offset| from the ring centre over all qualifying laps, 5 m grid
    offsets = []
    for path in sorted(out.glob("offsets_*.csv")):
        for r in csv.DictReader(path.open(encoding="utf-8")):
            if r["inlier"] == "1":
                offsets.append(float(r["abs_offset_m"]))
    offsets = np.array(offsets)
    ax = axes[0, 1]
    ax.hist(offsets, bins=np.arange(0, 10.25, 0.25), color=BLUE, alpha=0.75, lw=0)
    for half in (3.5, 4.0, 4.5, 5.0, 5.5, 6.0):
        ax.axvline(half, color=ORANGE, lw=0.7, alpha=0.55)
    ax.text(0.98, 0.95, "orange: mapped half-widths 3.5–6.0 m", transform=ax.transAxes,
            ha="right", va="top", fontsize=7.5, color=ORANGE)
    dv = study["driven_vs_ring"]
    ax.text(0.98, 0.86,
            f"median {dv['abs_offset_m']['median']:.2f} m, p95 {dv['abs_offset_m']['p95']:.2f} m\n"
            f"{100 * dv['outside_share']:.2f} % of points outside the mapped width",
            transform=ax.transAxes, ha="right", va="top", fontsize=7.5, color=INK)
    ax.set_xlabel("distance of the driven line from the OSM ring centre (m)", fontsize=8.5)
    ax.set_ylabel("5 m samples of 11 laps", fontsize=8.5)
    ax.tick_params(labelsize=7.5, colors=MUTED)
    ax.grid(color=GRID, lw=0.6)
    ax.set_title("(b) where the driven laps sit against the mapped outline", fontsize=9.5,
                 loc="left", color=INK)

    # (c) single-wheel-off events against the mapped half-width
    ax = axes[1, 0]
    # recompute per-event scatter from the study's own offsets csv is not enough: use the
    # measured statistics as text and draw the diagonal band illustration from the event list
    terr = study["terrain_edges"]["qualifying"]
    stats = terr["single_ring_offset_abs_m"]
    ax.plot([0, 8], [0, 8], color=ORANGE, lw=1.4, label="car centre on the mapped edge")
    ax.fill_between([0, 8], [0 - 0.8, 8 - 0.8], [0 + 0.8, 8 + 0.8], color=ORANGE, alpha=0.18,
                    lw=0, label="± half car track width (0.8 m)")
    pairs = np.array(terr.get("single_ring_pairs_halfwidth_offset") or [])
    if len(pairs):
        ax.scatter(pairs[:, 0], pairs[:, 1], s=12, color=INK, alpha=0.6, zorder=5, lw=0,
                   label="single-wheel-off rows (95)")
    ax.text(0.03, 0.96,
            f"{terr['rows_single_off']} single-wheel-off rows in {terr['single_stations']} of "
            f"12 695 stations ({100 * terr['single_stations'] / 12695:.1f} %)\n"
            f"mapped edge within ±0.8 m of the car centre: "
            f"{100 * terr['single_ring_map_edge_within_half_track_share']:.0f} %",
            transform=ax.transAxes, va="top", fontsize=7.5, color=INK)
    ax.set_xlim(0, 8); ax.set_ylim(0, 8)
    ax.set_xlabel("OSM mapped half-width w/2 (m)", fontsize=8.5)
    ax.set_ylabel("car centre |offset| from ring centre (m)", fontsize=8.5)
    ax.tick_params(labelsize=7.5, colors=MUTED)
    ax.grid(color=GRID, lw=0.6)
    ax.legend(fontsize=7.5, frameon=False, loc="lower right")
    ax.set_title("(c) the game's terrain edge agrees with the mapped width", fontsize=9.5,
                 loc="left", color=INK)

    # (d) where the off-road rows are along the lap
    ax = axes[1, 1]
    for row_i, key in enumerate(("qualifying", "whole_timed")):
        t = study["terrain_edges"][key]
        for stretch in t["top_off_stretches"]:
            ax.barh(row_i, stretch["to_m"] - stretch["from_m"], left=stretch["from_m"],
                    height=0.45, color=RED if key == "qualifying" else "#d97706", alpha=0.8)
    ax.set_yticks([0, 1])
    ax.set_yticklabels(["11 counted laps\n(22 excursions, 0.70 % of stations)",
                        "14 whole timed laps\n(37 excursions, 1.22 % of stations)"], fontsize=7.5)
    ax.set_xlim(0, 25400)
    ax.set_xlabel("lap distance (m); bars = the 8 busiest 100 m stretches", fontsize=8.5)
    ax.tick_params(labelsize=7.5, colors=MUTED)
    ax.grid(color=GRID, lw=0.6, axis="x")
    top = study["terrain_edges"]["qualifying"]["top_off_stretches"][0]
    ax.annotate(f"{top['name']}  {top['rows']} rows", (top["from_m"] + 50, 0.23),
                xytext=(0, 12), textcoords="offset points", fontsize=7.5, color=INK, ha="center")
    ax.set_title("(d) the terrain edge evidence is sparse and local", fontsize=9.5, loc="left",
                 color=INK)
    fig.tight_layout()
    fig.savefig(pic / "evidence.png", facecolor="white")
    plt.close(fig)
    print("wrote", sorted(p.name for p in pic.glob("*.png")))


if __name__ == "__main__":
    main()
