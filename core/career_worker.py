"""The Career page's numbers and pictures, worked out in a process of its own.

The page must not read lap files while it is drawn: reading every counted lap's line and the best
lap's height and speed is seconds on a real pool, and the window that records must not carry it
(the same rule `core.warm_worker` and `core.phone_report_worker` follow). So the snapshot is built
here, as `python -m core.career_worker`, and kept under `.cache/career` beside the drives; the
page reads that one file.

    python -m core.career_worker [--pool <sessions folder>] [--cache <cache folder>]
                                 [--driver <profile name>]

Without `--driver` the worker asks `core.profiles.active_key()`: the profile active when it runs.

`core.career.refresh` is the one function; it takes the cache folder's lock, so two windows asking
at once build one snapshot, and does nothing when the kept snapshot is already this pool's.

It does nothing while a drive is being recorded, and it runs at the sweep's own low priority
(`ingest.facts_worker._go_idle`): beside a game the disk and memory priority are lowered too.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="core.career_worker",
                                     description="Build the Career page's snapshot.")
    parser.add_argument("--pool", type=Path, default=None,
                        help="the sessions folder (default: the app's own)")
    parser.add_argument("--cache", type=Path, default=None,
                        help="the cache folder (default: <state root>/.cache/career)")
    parser.add_argument("--driver", default=None,
                        help="the driver key whose Career page to build (default: the active profile)")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    from core import career

    try:
        from core import warm
        from core.warm_worker import _go_idle

        if career.recording_now(args.pool):
            if not args.quiet:
                print("a drive is being recorded; the Career page is prepared after it")
            return 0
        _go_idle(warm.game_running())
        result = career.refresh(args.pool, cache_dir=args.cache, wait_s=120.0,
                                driver=args.driver)
    except Exception as exc:
        if not args.quiet:
            print(f"career: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    if not args.quiet:
        print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
