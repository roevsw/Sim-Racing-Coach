"""The same page number over different corpora: which pool moves `band_shift_m` (v0.3.29).

    python3 docs/reference/tools/band_corpora.py <screen-drive> <pool> [<pool> ...]

`<pool>` is `local` (every local drive of the screen drive's car/track family), a `sessions/`-shaped
directory, or `+a,b,c` naming drives from `real_drives` by their full folder name. Prints one line
per pool — the payload's `band_fixed` / `band_shift_m` / `band_wide` — and, for the pools that move a
point over 0.2 m, the points. It is the measurement behind the table in §3 of
`docs/reference/nordschleife-band-and-the-pool.md`: `band_fixed` swings 40 to 116 across these pools
on one drive while `band_shift_m` stays 0.16.
"""

from __future__ import annotations

import math
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
sys.path.insert(0, str(Path.cwd() / "tests"))

import real_drives as rd
from analysis import theory
from core import ideal_overlay as overlay
from core import session as sessions


def measure(ideal, folder, folders) -> tuple[dict, list[tuple]]:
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
    entry = draw.entry or {}
    rows = {int(row["sector"]): row for row in entry.get("sectors") or []}
    by_distance = {round(float(d), 1): index for index, d in enumerate(entry.get("distance_m") or [])}
    final: dict[int, tuple] = {}
    for call in calls:
        index = by_distance.get(round(call[0], 1))
        if index is None or (float(entry["x_m"][index]), float(entry["z_m"][index])) != (call[3], call[4]):
            continue
        final[index] = call
    moves = []
    for index, (called, x, z, dx, dz) in final.items():
        if (dx, dz) == (round(x, 1), round(z, 1)):
            continue
        sector = int(entry["point_sector"][index])
        row = rows.get(sector) or {}
        moves.append((round(float(entry["distance_m"][index]), 1),
                      round(math.hypot(dx - x, dz - z), 2), sector,
                      int(row.get("lap") or 0), str(row.get("read_folder_name") or "")))
    return entry, sorted(moves, key=lambda m: -m[1])


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    if os.environ.get("TMPDIR"):
        theory.set_store_directory(Path(os.environ["TMPDIR"]) / "theory")
    screen = rd.drive(argv[0])
    for spec in argv[1:]:
        if spec == "local":
            folders = rd.same_track(screen)
            label = "local"
        elif spec.startswith("+"):
            folders = [rd.drive(other) for other in spec[1:].split(",")]
            label = spec
        else:
            folders = sessions.list_session_folders(Path(spec))
            label = spec
        if not screen.is_dir() or not folders:
            print(f"{label}: missing")
            continue
        theory.forget()
        ideal = theory.theoretical_best(screen, folders=folders)
        if ideal is None:
            print(f"{label:<70} no ideal")
            continue
        entry, moves = measure(ideal, screen, folders)
        if not entry:
            print(f"{label:<70} no line")
            continue
        print(f"{label:<70} shift {entry['band_shift_m']:>5}  wide {entry['band_wide']:>2}  "
              f"fixed {entry['band_fixed']:>3}  points {entry['points']:>5}  "
              f"{len(folders)} folders")
        for move in moves[:6]:
            if move[1] > 0.2:
                print(f"      {move[0]:9.1f} m  {move[1]:.2f}  sector {move[2]:>3}  lap {move[3]:>2}"
                      f"  {move[4]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
