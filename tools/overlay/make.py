"""Write the two corner overlays into `simhub/overlay/`.

    python -m tools.overlay.make                # the files the rig installs
    python -m tools.overlay.make --out <dir>    # somewhere else, for checking

The corner card comes from `tools/overlay/design.py` and the strip from `tools/overlay/strip.py`; the
map that follows the track is `tools/overlay/make_map_overlay.py --follow`. The same design writes the
same bytes: the dashboard's `Id` and its screen's `ScreenId` are derived from the dashboard's name, so
a build can be compared with the files in the tree and a difference is a real difference.
`tests/test_overlay_design.py` and `tests/test_overlay_trace.py` do exactly that comparison.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

try:                                          # `python -m tools.overlay.make`
    from . import dash, design, strip
except ImportError:                            # `python tools/overlay/make.py`
    import dash
    import design
    import strip

DEFAULT_OUT = Path("simhub") / "overlay"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="where the files go")
    args = parser.parse_args(argv)
    out = Path(args.out)
    for spec in design.LAYOUTS:
        files = dash.write(spec, out)
        body = files[0].read_text(encoding="utf-8")
        print(f"{files[0].name}: {body.count('\"$type\"')} item(s), {spec['WIDTH']}x{spec['HEIGHT']}, "
              f"{len(body)} bytes")
    written = strip.write(out)
    print(f"{written.name}: {len(strip.items())} item(s), {strip.WIDTH}x{strip.HEIGHT}, "
          f"{written.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
