"""Why the start-up sweep would work a drive out again — one block per drive, read-only.

    python -m tools.sweep_reasons                  # the app's own sessions folder
    python -m tools.sweep_reasons --pool <folder>  # another one, a copy, a backup

**What it answers.** History says *"updating N of M drives"* and the sweep works those drives out
again. This prints the same question for each drive, with the sentence that says which rule put it
there (`core.warm.redo_reason`, `laps.facts.record_state`) — so a person can see **why** a drive
that did not move is being rebuilt, and which drives are not.

That matters most after new drives arrive. A SimHub window's page record holds the native
recording's verdict for its laps, so the record is only this drive's answer while the number of
native windows of its car and track beside it is the number it was built beside
(`laps.facts.drive_twins`). Two new native windows of that car and track therefore expire every
window of it whose record names no twin, without one byte of those drives changing — a handful of
old drives, not the pool. A window whose record **names** the twin it used follows only that folder,
a native recording's own record follows nothing (its count is always 0), and a drive of another car
and track is untouched. While a native window of the same car and track is still being written, no
record is kept for its copies at all (`analysis.report.twin_recording`), so those owe an answer at
every pass until it closes; this names that window.

**It reads and writes nothing.** No record is built, no store directory is created, no claim is
taken: `core.warm` and `laps.facts` are read for the answer a page and the sweep would get, and the
process exits.

Exit status is 0 even when drives owe an answer — owing is what a running app means, not a fault.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import session as session_mod          # noqa: E402
from core import warm                            # noqa: E402
from laps import facts                           # noqa: E402


def _count(number: int, one: str, many: str) -> str:
    """`0 many`, `1 one`, `2 many` — the words, so a line reads as a sentence."""
    if number == 1:
        return f"1 {one}"
    return f"{number} {many}"


def describe(folder: Path) -> dict[str, object]:
    """One drive's block: where its answer stands, and the reason the sweep gives for it."""
    from core.session import read_json
    from laps import pb

    try:
        meta = read_json(folder / "session.json")
    except (OSError, ValueError):
        meta = {}
    source = str(meta.get("source") or "unknown")
    laps = 0
    try:
        laps = len(facts.laps_of(folder))
    except Exception:                    # a folder with no readable laps is not a failure to report
        laps = 0
    state = facts.drive_freshness(folder)
    try:
        natives = facts.drive_twins(folder)
    except Exception:
        natives = 0
    if source in pb.NATIVE_SOURCES:
        kind = "the game's own recording"
    elif source:
        kind = "a SimHub window"
    else:
        kind = "an unknown recording window"
    return {
        "folder": folder,
        "name": folder.name,
        "source": kind,
        "laps": laps,
        "natives": natives,
        "twin": state.get("twin"),
        "stored": bool(state.get("stored")),
        "reason": warm.redo_reason(folder),
    }


def _name_of(value: object) -> str:
    return "no twin" if value is None else str(value)


def main(argv: list[str]) -> int:
    #: A console that is not UTF-8 must not turn a drive's name into a traceback: this tool prints
    #: paths and folder names, and one of them is the driver's to choose. Everything this module
    #: writes itself is ASCII.
    try:
        sys.stdout.reconfigure(errors="backslashreplace")
    except (AttributeError, ValueError):            # a captured stream, or one that cannot change
        pass
    parser = argparse.ArgumentParser(prog="python -m tools.sweep_reasons",
                                     description="Why the sweep would work each drive out again.")
    parser.add_argument("--pool", default=None,
                        help="the sessions folder to read (default: the app's own)")
    args = parser.parse_args(argv)
    pool = Path(args.pool) if args.pool else session_mod.sessions_dir()
    try:
        folders = session_mod.list_session_folders(pool)
    except OSError as error:
        print(f"the sessions folder cannot be listed: {error}")
        return 2
    print(f"sessions: {pool}")
    if not folders:
        print("no drive here")
        return 0
    owing: list[str] = []
    for folder in folders:
        row = describe(folder)
        print("")
        print(f"{row['name']}")
        print(f"    {row['source']}, {_count(int(row['laps']), 'lap', 'laps')}, "
              f"{_count(int(row['natives']), 'native recording', 'native recordings')} of this car "
              f"and track beside it, its record names {_name_of(row['twin'])}")
        reason = row["reason"]
        if reason is None:
            print("    the sweep owes it nothing: its record is this build's answer")
        else:
            owing.append(str(row["name"]))
            print(f"    the sweep works it out again: {reason}")
    print("")
    print(f"{_count(len(folders), 'drive', 'drives')}: "
          f"{_count(len(owing), 'owes', 'owe')} the sweep an answer, "
          f"{len(folders) - len(owing)} do not")
    for name in owing:
        print(f"  owes: {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
