"""Every clamp move the local Nordschleife recordings could ever produce (v0.3.29).

The page's `band_shift_m` is the maximum of `band_fixed`: how far `core.ideal_overlay._drawn_point`
pulled a drawn point back inside the band of the drive that recorded it. A point is only drawn when
its lap wins a sector (`analysis.theory.theoretical_best`), so the number a corpus shows is a maximum
over the winning laps alone. This census asks the wider question — **what could any lap of these
drives produce if it won a sector?** — so that a corpus that picks a different winner can be
explained with a point the local recordings really contain. It is the measurement behind §5 of
`docs/reference/nordschleife-band-and-the-pool.md`.

    python3 docs/reference/tools/band_census.py [drive-name ...]

For each drive: the band, the laps the band is measured from (`Band.laps`), and every lap's own
points through the same clamp rule (`_drawn_point`, decimetre first, `BAND_GUARD_M` cap).
"""

from __future__ import annotations

import math
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
sys.path.insert(0, str(Path.cwd() / "tests"))

import real_drives as rd
from analysis import charts, theory, track_limits, timeloss
from core import ideal_overlay as overlay
from core import session as sessions

DRIVES = [
    "2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2",
    "2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3",
    "2026-11-29_1901_ams2_nurburgring-2020_formula-hitech-gen1-model3",
    "2026-11-29_1437_automobi_nurburgring-2020_formula-hitech-gen1-model3",
]


def main(argv: list[str]) -> int:
    if os.environ.get("TMPDIR"):
        theory.set_store_directory(Path(os.environ["TMPDIR"]) / "theory")
    names = argv or DRIVES
    for name in names:
        folder = rd.drive(name)
        if not folder.is_dir():
            print(f"-- {name}: not here")
            continue
        band = track_limits.band(folder)
        if band is None:
            print(f"\n== {folder.name}\n   no band (no positions on this drive)")
            continue
        answer = sessions.summary(folder)
        qualifying = [row for row in answer.get("lap_details") or []
                      if isinstance(row, dict) and row.get("type") == "timed" and row.get("valid")
                      and row.get("usable") and row.get("whole") is not False
                      and row.get("possible") is not False
                      and isinstance(row.get("time_s"), (int, float))]
        print(f"\n== {folder.name}")
        print(f"   band reference lap {band.reference}, evidence laps {band.laps} "
              f"({len(band.laps)} of {len(qualifying)} qualifying)")
        paths = dict(timeloss.lap_files(folder))
        moves = []
        for row in qualifying:
            number = int(row["number"])
            if number not in paths:
                continue
            trace, _reference = overlay._load_trace(folder, number)
            if trace is None:
                continue
            for distance in charts._grid(trace):
                value = round(float(distance), 1)
                x, z = trace.at("x_m", value), trace.at("z_m", value)
                if x is None or z is None:
                    continue
                drawn = overlay._drawn_point(band, value, float(x), float(z))
                if (drawn[0], drawn[1]) == (round(float(x), 1), round(float(z), 1)):
                    continue            # `_drawn_point` did not move this point
                shift = math.hypot(drawn[0] - float(x), drawn[1] - float(z))   # drawn vs raw row
                moves.append((shift, value, number))
        moves.sort(reverse=True)
        wide = [move for move in moves if move[0] > 0.2]
        print(f"   lap points the clamp would move: {len(moves)}, over 0.2 m: {len(wide)}")
        for shift, value, number in moves[:8]:
            print(f"     lap {number:>2}  {value:9.1f} m  moved {shift:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
