"""One drive's ideal line, built in a process of its own (LOCAL FIX L77, rig 2026-12-11).

`core.serve.session_ideal_route` starts this while a game runs: the build is several seconds of one
core and some hundred MB, and in the window that records the drive it competes with the recording
(rig, 2026-12-11 01:27: about 12 s of CPU and 79 -> 679 MB in the native window, from a Lines page
left open in the browser). Same function, same bytes; the kept chunk is written as always, so the
next ask is a read.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="core.ideal_worker")
    parser.add_argument("--pool", type=Path, required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--lap", type=int, default=None)
    parser.add_argument("--laps", default=None)
    parser.add_argument("--out", type=Path, required=True, help="the file the line is written to")
    args = parser.parse_args(argv)
    from core import serve

    serve.SESSIONS_DIR = args.pool
    text = serve.session_ideal_fragment(args.session, lap=args.lap, laps=args.laps)
    args.out.write_bytes(text.encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
