"""Which drawn point the band clamp moves, and from which recording — over a pool (v0.3.29).

    python3 docs/reference/tools/band_pool.py <drive-name> <pool|local> [<pool> ...]

`<pool>` is `local` (every local drive of the same car/track family, `real_drives.same_track`), or a
`sessions/`-shaped directory. For each pool it prints the payload's `band_shift_m` / `band_wide` /
`band_fixed`, the sector plan (which folder and lap drew each sector), and every point the clamp
moved with the sector, lap and folder it came from. The shift is the clamp's own definition,
`|drawn - raw row|` (`core/ideal_overlay.py:1185`), so nothing here is a second rule. It is the
measurement behind §§2–4 of `docs/reference/nordschleife-band-and-the-pool.md`.
"""

from __future__ import annotations

import math
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
sys.path.insert(0, str(Path.cwd() / "tests"))

import real_drives as rd
from analysis import theory, track_limits
from core import ideal_overlay as overlay
from core import session as sessions


def plan(ideal, folder, folders, label: str) -> dict:
    calls: list[tuple[float, float, float, float, float]] = []
    original = overlay._drawn_point

    def watched(band, distance, x, z):
        drawn = original(band, distance, x, z)
        calls.append((float(distance), float(x), float(z), float(drawn[0]), float(drawn[1])))
        return drawn

    overlay._drawn_point = watched
    try:
        draw = overlay.build_line(ideal, folder, folders=folders)
    finally:
        overlay._drawn_point = original
    entry = draw.entry
    print(f"\n== {label}: drive {folder.name}")
    if entry is None:
        print("   no line:", draw.reason)
        return {}
    print(f"   band_shift_m {entry['band_shift_m']}  band_wide {entry['band_wide']}  "
          f"band_fixed {entry['band_fixed']}  points {entry['points']}  "
          f"laps_considered {entry['laps_considered']}  drives {entry['drives_considered']}")
    rows = {int(row["sector"]): row for row in entry["sectors"]}
    for number in sorted(rows):
        row = rows[number]
        print(f"   sector {number:>2}  {float(row['from_m']):8.1f}-{float(row['to_m']):8.1f}  "
              f"lap {int(row['lap']):>2}  read {row['read_folder_name']}  {row['source']}")
    # a payload distance is one point (strictly increasing), so it is the key that maps a clamp call
    # back to the point it wrote — including `_shorten`'s rewrite of the outgoing stretch's last point
    by_distance = {round(float(d), 1): index for index, d in enumerate(entry["distance_m"])}
    final: dict[int, tuple] = {}
    unmatched = 0
    for call in calls:
        index = by_distance.get(round(call[0], 1))
        if index is None or (float(entry["x_m"][index]), float(entry["z_m"][index])) != (call[3], call[4]):
            unmatched += 1
            continue
        final[index] = call              # the last call at a distance is the drawn point
    moves = []
    for index, (called, x, z, dx, dz) in final.items():
        if (dx, dz) == (round(x, 1), round(z, 1)):
            continue                     # the entry counts a point only when the clamp moved it
        sector = int(entry["point_sector"][index])
        row = rows.get(sector) or {}
        moves.append((float(entry["distance_m"][index]),
                      math.hypot(dx - x, dz - z), sector,
                      int(row.get("lap") or 0), str(row.get("read_folder_name") or "")))
    print(f"   clamp moves: {len(moves)} (entry counts {entry['band_fixed']}; "
          f"{len(calls)} calls, {unmatched} discarded at a join)")
    for distance, shift, sector, lap, name in sorted(moves, key=lambda m: -m[1])[:12]:
        band = track_limits.band(Path(rows[sector]["read_folder"])) if sector in rows else None
        width = ""
        if band is not None:
            station = band.station(distance, 0.0, 0.0, window_m=track_limits.BAND_SEARCH_M)
            low, high = band.at(station) if station is not None else (None, None)
            if low is not None and high is not None:
                width = f"  corridor {float(high) - float(low):.2f} m"
        print(f"     {distance:9.1f} m  moved {shift:.2f}  sector {sector:>2}  lap {lap:>2}  "
              f"read {name}{width}")
    return {"entry": entry, "rows": rows}


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    if os.environ.get("TMPDIR"):
        theory.set_store_directory(Path(os.environ["TMPDIR"]) / "theory")
    name = argv[0]
    for pool_arg in argv[1:]:
        if pool_arg == "local":
            folder = rd.drive(name)
            folders = rd.same_track(folder)
            label = f"local pool ({len(folders)} folders)"
        else:
            base = Path(pool_arg)
            folder = base / name
            folders = sessions.list_session_folders(base)
            label = f"pool {base} ({len(folders)} folders)"
        if not folder.is_dir():
            print(f"-- {label}: no {name} in it")
            continue
        theory.forget()
        ideal = theory.theoretical_best(folder, folders=folders)
        if ideal is None:
            print(f"-- {label}: no ideal")
            continue
        plan(ideal, folder, folders, label)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
