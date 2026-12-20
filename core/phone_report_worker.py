"""One drive's phone report, built in a process of its own.

`core.phone_report.PhoneReportCache` starts this for the app's own listener. The report reads the
drive's laps and sums the ideal lap over every drive of its car and track, and the listener lives in
the window that records the drive: a build in there competes with the recording (measured on the rig:
a 16 ms loop beside a cold build was held up for 348 ms). Same function, same payload.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="core.phone_report_worker")
    parser.add_argument("--pool", type=Path, required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--lap", type=int, default=None)
    parser.add_argument("--out", type=Path, required=True, help="the file the payload is written to")
    args = parser.parse_args(argv)
    from core import phone_report

    payload = phone_report.build(args.pool / args.session, sessions_dir=args.pool, lap=args.lap)
    args.out.write_text(json.dumps(payload), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
