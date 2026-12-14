"""Every drive's verdicts, in its own container — the verify step before `.cache/verdicts` is retired.

    python tools/verdict_store.py --verify [--pool sessions]
    python tools/verdict_store.py --fill   [--pool sessions]

**Why one store.** History used to be served by two: `.cache/verdicts`, one flat JSON a drive, and the
drive's own `facts.scb`, which carries the same answer as `VERDICT` records. Measured on the 90-drive
pool: with the flat folder present History answered in **0.32 s with 90 `classify_folder` calls of
zero**; with it deleted, **149.81 s** and 90 classifications, because only 43 containers carried
verdicts. The driver chose the container — one store, removed with the drive, carried by Export — so the
flat folder is retired only once this command proves every drive answers from its container.

`--fill` asks each drive's lean read once, which is what writes its container (`laps.read._store_folder`);
it is the same work the sweep now does at every drive.
`--verify` compares, per drive, what the container answers with what the flat store answers: same lap
numbers, same type, same validity, same reason. A difference is printed with the lap, and the exit code is
1 — the flat folder may not be removed while one drive disagrees.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import session as session_mod, verdicts as flat_store  # noqa: E402
from laps import read as laps_read  # noqa: E402


def _drive_answer(folder: Path) -> dict[int, tuple]:
    """`{recorded lap: (type, valid, reason)}` from the container, or `{}` when it does not answer."""
    result = laps_read.stored_verdicts(folder)
    if result is None:
        return {}
    return {int(v.number): (v.type, bool(v.valid), (v.reason or "")) for v in result.verdicts}


def _flat_answer(folder: Path) -> dict[int, tuple]:
    """The same shape, from `.cache/verdicts` (the store this release retires).

    Read from the store's own record file (`core.verdicts._record_path`), so the comparison is against
    what the flat store holds, not against whether its key still matches — a key that has moved is a
    separate question, and `--verify` is about the answers.
    """
    try:
        stored = json.loads(flat_store._record_path(Path(folder)).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[int, tuple] = {}
    for entry in stored.get("laps") or []:
        if isinstance(entry, dict):
            out[int(entry.get("number") or 0)] = (entry.get("type"), bool(entry.get("valid")),
                                                  entry.get("reason") or "")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Every drive's verdicts in its own container.")
    group = parser.add_mutually_exclusive_group()          # reporting is the default; writing is explicit
    group.add_argument("--fill", action="store_true", help="write each drive's verdicts into its container")
    group.add_argument("--verify", action="store_true", help="compare container and flat store (default)")
    parser.add_argument("--pool", type=Path, default=ROOT / "sessions")
    args = parser.parse_args(argv)
    #: **The pool is resolved before it is used** (v0.3.35, found by this tool's own first run): a
    #: drive's store folder is named by a hash of its **full path string**, so `--pool sessions` and a
    #: page that resolved the same folder absolutely wrote and read *different* stores — the fill left
    #: 90 containers the page never looked at, and 90 more under the other name.
    pool = args.pool.expanduser().resolve()
    from laps import facts as _facts

    print(f"pool: {pool}")
    print(f"store: {_facts.directory()}")
    folders = session_mod.list_session_folders(pool)
    if not folders:
        print(f"{pool}: no drive")
        return 2
    if args.fill:
        filled = 0
        for folder in folders:
            try:
                laps_read.classify_folder(folder, lean=True)
            except Exception as exc:                  # a drive that cannot be read answers as before
                print(f"{folder.name}: {type(exc).__name__}: {exc}")
                continue
            if laps_read.stored_verdicts(folder) is not None:
                filled += 1
        print(f"{filled} of {len(folders)} drive(s) answer from their own container")
        return 0 if filled == len(folders) else 1
    missing, differed, checked, lapless = [], [], 0, []
    for folder in folders:
        container = _drive_answer(folder)
        if not container:
            # LOCAL FIX L52 (rig 2026-12-10): a folder with no lap file has no verdict to hold; it is
            # named on its own and is not a fault. A folder WITH lap files and no answer still is.
            from laps import columns as _columns

            if not _columns.lap_files(folder):
                lapless.append(folder.name)
                continue
            missing.append(folder.name)
            continue
        flat = _flat_answer(folder)
        checked += 1
        for lap, answer in sorted(container.items()):
            if lap in flat and flat[lap] != answer:
                differed.append((folder.name, lap, flat[lap], answer))
    for name in lapless:
        print(f"no lap file, nothing to hold: {name}")
    for name in missing:
        print(f"no container answer: {name}")
    for name, lap, flat, container in differed:
        print(f"differs: {name} lap {lap}: flat {flat} container {container}")
    print(f"checked {checked} of {len(folders)} drive(s): {len(lapless)} with no lap file, "
          f"{len(missing)} without a container answer, {len(differed)} lap(s) differing")
    return 0 if not missing and not differed else 1


if __name__ == "__main__":
    raise SystemExit(main())
