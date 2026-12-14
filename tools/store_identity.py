"""Rename a drive's store from the old path-hash name to its identity name — the install's migration.

    python tools/store_identity.py            [--pool sessions]   # what is there, and what cleanup would delete
    python tools/store_identity.py --adopt    [--pool sessions]
    python tools/store_identity.py --verify   [--pool sessions]
    python tools/store_identity.py --cleanup  [--pool sessions]   # delete, and only what the report names

**Why.** Before v0.3.35 a store folder was named by a hash of the drive's full path, so a store had one
folder per *path the drive had ever been read at*: the rig found 4 339 folders under `.cache\\facts`, 4 191
of them empty, with 1 690 for one test drive. The same key meant an install moved off `D:\\sim-coach`
orphaned every record.

**What this does, and what it must never do.** `--adopt` renames each drive's old folder to
`<drive name>-<identity>`, keeping the container's bytes: the records are moved, never rebuilt, and their
hashes are compared before and after (`laps.facts.adopt_identity`, `_inventory`). A folder whose records
differ from the new name, or which duplicates them, is left alone and named — that is the duplicate
merge's job, not this tool's. `--verify` prints, per drive, which name answers and how many records it
holds, and exits 1 while any drive still answers from the old name.

**`--cleanup` is the only step that deletes**, and it deletes **three** kinds of folder and nothing else
(v0.3.35, the driver's rule: the rig backs up `.cache` and runs the delete only with their OK):

* **empty** folders — a container with no readable record and not one byte of file in them;
* **test-drive** folders — the synthetic fixtures' own name, `2026-01-01_0000_ams2_…`, from every test
  run before v0.3.30's isolation;
* **donors** — an old folder of a drive that is still in the pool, whose every record is **already in the
  identity folder** (same kind, lap, key and payload: `laps.facts._record_digest`). A donor with one
  record the identity folder does not have is **left**, with a line saying how many;
* **stray temporaries** — a `*.tmp` file left by a killed write (`write_json_atomic` names its temporary
  `<name>.<pid>-<thread>.tmp`, and the rig found `lap_001.json.21216-25596.tmp`), **older than an hour**
  (`--tmp-age-s`). Younger than that and it may be a writer's own file in flight, so it is reported and
  kept.

An old folder whose drive is not in the pool is left too: a drive can be moved back.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import session as session_mod  # noqa: E402
from laps import facts  # noqa: E402

#: The drive name every synthetic fixture is written under (`ingest.synthetic.write_session`): a store
#: folder whose drive name starts with this is a test's, and its drive has not existed since v0.3.30.
TEST_DRIVE_PREFIX = "2026-01-01_0000_ams2_"


def _bytes_in(folder: Path) -> int:
    """Every byte under this folder, so a report can say what a delete would free."""
    total = 0
    try:
        for path in folder.rglob("*"):
            try:
                if path.is_file():
                    total += path.stat().st_size
            except OSError:
                continue
    except OSError:
        return total
    return total


def cleanup_plan(pool: Path) -> dict[str, list[dict[str, str | int]]]:
    """What `--cleanup` would delete, and what it must leave — read from the store and the pool.

    Answers `{category: [{"name", "bytes", "why"}]}` with the categories `empty`, `test`, `donor` (the
    three a delete takes) and `identity`, `unaccounted` (the two it never does). Nothing here writes.
    """
    import re

    plan: dict[str, list[dict[str, str | int]]] = {"identity": [], "empty": [], "test": [], "donor": [],
                                                   "unaccounted": []}
    store = facts.directory()
    if not store.is_dir():
        return plan
    identity_of: dict[str, str] = {}
    for folder in session_mod.list_session_folders(pool):
        identity_of[folder.name] = facts.drive_identity(folder)
    shaped = re.compile(r"^(?P<drive>.+)-[0-9a-f]{10}$")
    try:
        entries = sorted(path for path in store.iterdir() if path.is_dir())
    except OSError:
        return plan
    for folder in entries:
        named = shaped.match(folder.name)
        drive_name = named.group("drive") if named else ""
        entry: dict[str, str | int] = {"name": folder.name, "bytes": _bytes_in(folder), "why": ""}
        if drive_name and identity_of.get(drive_name) == folder.name:
            entry["why"] = "the drive's identity folder"
            plan["identity"].append(entry)
            continue
        records = facts._inventory(folder)
        if not records and entry["bytes"] == 0:
            entry["why"] = "no record and no bytes"
            plan["empty"].append(entry)
            continue
        if drive_name in identity_of:
            #: **a drive still in the pool is judged record by record, whatever its name** — the test
            #: prefix is a naming rule, not a licence to delete records nothing has yet accounted for
            want = facts._inventory(facts.directory() / identity_of[drive_name])
            missing = [key for key, digest in records.items() if want.get(key) != digest]
            if missing:
                entry["why"] = (f"{len(missing)} record(s) the identity folder does not have "
                                f"(e.g. kind {missing[0][0]} lap {missing[0][1]})")
                plan["unaccounted"].append(entry)
            else:
                entry["why"] = "every record is in the identity folder"
                plan["donor"].append(entry)
            continue
        if drive_name.startswith(TEST_DRIVE_PREFIX):
            entry["why"] = "a synthetic test drive's store, and no such drive is in the pool"
            plan["test"].append(entry)
            continue
        entry["why"] = "its drive is not in the pool"
        plan["unaccounted"].append(entry)
    return plan


def _print_plan(plan: dict[str, list[dict[str, str | int]]], *, store: Path) -> tuple[int, int]:
    """The report: the three deletable kinds, then what is kept and why. Answers `(count, bytes)`."""
    deletable = ("empty", "test", "donor")
    labels = {"empty": "empty", "test": "test drive", "donor": "donor, all records present",
              "identity": "each drive's identity folder", "unaccounted": "left (not accounted for)"}
    total = sum(len(rows) for rows in plan.values())
    total_bytes = sum(int(row["bytes"]) for rows in plan.values() for row in rows)
    print(f"store: {total} folder(s), {_human(total_bytes)}")
    for category in ("empty", "test", "donor", "identity", "unaccounted"):
        rows = plan[category]
        size = sum(int(row["bytes"]) for row in rows)
        mark = "" if category not in deletable else "  ← deleted by --cleanup"
        print(f"  {labels[category]}: {len(rows)} folder(s), {_human(size)}{mark}")
        if category == "unaccounted":
            for row in rows[:10]:
                print(f"      {row['name']}: {row['why']}")
            if len(rows) > 10:
                print(f"      … and {len(rows) - 10} more")
    count = sum(len(plan[category]) for category in deletable)
    size = sum(int(row["bytes"]) for category in deletable for row in plan[category])
    return count, size


def _human(size: int) -> str:
    value = float(size)
    for unit in ("B", "kB", "MB", "GB"):
        if value < 1000 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1000.0
    return f"{value:.1f} GB"


def stray_temporaries(store: Path, *, age_s: float = 3600.0) -> list[Path]:
    """`*.tmp` files under the store older than `age_s` — a killed write's leftovers, and nothing else.

    **Younger than the age is not listed** (v0.3.35, the rig's §8: it found
    `lap_001.json.21216-25596.tmp`): `core.session.write_json_atomic` and `factstore._emit` name their
    temporary with the writer's own pid, and a writer that is still working has one on disk right now.
    An hour is far longer than any write this app makes (the slowest is a 25 km lap's 1.4 s), so a file
    that old cannot be in flight.
    """
    import time

    now = time.time()
    found: list[Path] = []
    try:
        for path in store.rglob("*.tmp"):
            try:
                if path.is_file() and now - path.stat().st_mtime >= age_s:
                    found.append(path)
            except OSError:
                continue
    except OSError:
        return found
    return found


def clean(pool: Path, *, delete: bool, tmp_age_s: float = 3600.0) -> int:
    """Report the store, and with `delete` remove the three accounted-for kinds. Never anything else."""
    plan = cleanup_plan(pool)
    count, size = _print_plan(plan, store=facts.directory())
    #: the store's own temporaries (a legacy `lap_001.json.<pid>-<thread>.tmp`) **and** the pool's
    #: (`session.json.<pid>-<thread>.tmp`, written beside the drive)
    strays = stray_temporaries(facts.directory(), age_s=tmp_age_s)
    for drive in session_mod.list_session_folders(pool):
        strays += stray_temporaries(drive, age_s=tmp_age_s)
    if strays:
        print(f"  stray temporary file(s) older than {tmp_age_s / 3600:.0f} h: {len(strays)}")
        for path in strays[:10]:
            print(f"      {path.name}")
        if len(strays) > 10:
            print(f"      … and {len(strays) - 10} more")
    count += len(strays)
    if not delete:
        if count:
            print(f"--cleanup would delete {count} folder(s), {_human(size)}; "
                  f"nothing has been deleted")
        return 0
    removed = 0
    for path in strays:
        try:
            path.unlink()
        except OSError as exc:
            print(f"  {path.name}: not deleted ({type(exc).__name__}: {exc})")
            continue
        removed += 1
    for category in ("empty", "test", "donor"):
        for row in plan[category]:
            try:
                shutil.rmtree(facts.directory() / str(row["name"]))
            except OSError as exc:
                print(f"  {row['name']}: not deleted ({type(exc).__name__}: {exc})")
                continue
            removed += 1
    print(f"deleted {removed} folder(s), {_human(size)} — the identity folders and everything "
          f"unaccounted for are untouched")
    return 0


def main(argv: list[str] | None = None) -> int:
    # LOCAL FIX L41 (rig 2026-12-10): the plan prints an arrow, and on Windows a redirected output is
    # cp1252, which has none — the tool died with UnicodeEncodeError before printing its plan.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="A drive's store, under its identity name.")
    group = parser.add_mutually_exclusive_group()          # reporting is the default; writing is explicit
    group.add_argument("--adopt", action="store_true", help="rename the old folders to the identity name")
    group.add_argument("--verify", action="store_true", help="say which name answers, per drive (default)")
    group.add_argument("--cleanup", action="store_true",
                       help="delete empty folders, test drives' stores, and donors whose records are all "
                            "in the identity folder (the default run prints the same plan and deletes "
                            "nothing)")
    parser.add_argument("--pool", type=Path, default=ROOT / "sessions")
    parser.add_argument("--tmp-age-s", type=float, default=3600.0,
                        help="a *.tmp older than this is a killed write's leftover (default 3600 s)")
    args = parser.parse_args(argv)
    pool = args.pool.expanduser().resolve()
    #: **Say what will be touched before touching it** (v0.3.35): a hand-run tool names the pool, and it
    #: writes only with `--adopt`/`--cleanup`. Reading is always safe; a mistyped path that writes is not.
    print(f"pool: {pool}")
    print(f"store: {facts.directory()}")
    folders = session_mod.list_session_folders(pool)
    if args.cleanup:
        if not folders:
            #: a pool that names no drive is a pool that cannot account for **anything**; a delete here
            #: would be a delete on a mistyped path
            print(f"{pool}: no drive — nothing to account records against, so nothing is deleted")
            return 2
        return clean(pool, delete=True, tmp_age_s=args.tmp_age_s)
    if not folders:
        print(f"{pool}: no drive")
        return 2
    #: the default run is the whole store (what `--cleanup` would take) **and** each drive's own name:
    #: a person reading it can see both halves of the disease without running a command that writes
    count, size = _print_plan(cleanup_plan(pool), store=facts.directory())
    if count:
        print(f"--cleanup would delete {count} folder(s), {_human(size)}; nothing has been deleted")
    if args.adopt:
        moved = merged = kept = 0
        for folder in folders:
            report = facts.adopt_identity(folder)
            if report["moved"]:
                moved += 1
            if report["kept"]:
                kept += 1
            if report["reason"]:
                print(f"{folder.name}: {report['reason']}")
            merged += report["records"]
        print(f"{moved} drive(s) moved to their identity name, {kept} with a duplicate left alone, "
              f"{merged} record(s) carried")
        return 0
    stale = []
    for folder in folders:
        want = facts.directory() / facts.drive_identity(folder)
        old = [path.name for path in facts.directory().glob(f"{folder.name}-*")
               if path.is_dir() and path.resolve() != want.resolve() and any(path.iterdir())]
        records = len(facts._inventory(want))
        print(f"{folder.name}: {'identity' if want.is_dir() else 'NO identity folder'} "
              f"({records} record(s))" + (f" old: {old}" if old else ""))
        if old and not want.is_dir():
            stale.append(folder.name)
    print(f"{len(stale)} drive(s) still answer only from an old name")
    return 0 if not stale else 1


if __name__ == "__main__":
    raise SystemExit(main())
