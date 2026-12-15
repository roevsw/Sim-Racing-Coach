"""Correct the drives recorded before a **link** had a name.

On a layout whose finish is not its start (Nordschleife tourist: the timed lap ends at 19,090 m of
20,817 m) every lap is followed by the road back to the start. The recorder names that stretch `link`
as it is driven and writes how far a timed lap runs (`lap_length_m`). A drive recorded before it did
calls the links invalid laps, and calls every timed lap an in-lap because its rows stop short of the
track's length.

    python -m ingest.links                      list the drives this would correct; nothing is written
    python -m ingest.links --apply BACKUP       correct them; each session.json is copied to BACKUP first

Only `session.json` changes: the links' type, validity and reason, and `lap_length_m`. No lap file is
touched and no other drive is written, so no other drive is read again.
"""

from __future__ import annotations

import argparse
import csv
import shutil
import sys
from pathlib import Path
from typing import Any, Iterable

from core.session import SESSION_JSON, list_session_folders, read_json, write_json_atomic


def _begins_at(path: Path) -> float | None:
    """The distance on a lap file's first row, without reading the rest of a text lap."""
    if path.suffix.lower() == ".csv":
        with open(path, encoding="utf-8", newline="") as handle:
            value = (next(csv.DictReader(handle), None) or {}).get("lap_dist_m")
        return float(value) if value else None
    from laps.columns import load_record

    cells = load_record(path, ["lap_dist_m"]).values("lap_dist_m")
    return None if not len(cells) or cells[0] is None else float(cells[0])


def _may_hold_a_link(folder: Path, length: float) -> bool:
    """Does any lap file after the first begin far enough round the track to be a link?"""
    from laps.classify import DEFAULT
    from laps.columns import lap_files

    for path in lap_files(folder)[1:]:
        begins = _begins_at(path)
        if begins is not None and length > 0 and begins >= DEFAULT.link_min_fraction * length:
            return True
    return False


def links_of(folder: str | Path) -> tuple[list[int], float]:
    """`(the recorded numbers of this drive's links, how far its timed lap runs)`; `([], 0.0)` for none.

    Only a drive with a lap file that begins late round the track is read, and the answer is not put
    in the store (`keep_rows`): asking writes nothing.
    """
    from laps.read import classify_folder

    folder = Path(folder)
    length = float(read_json(folder / SESSION_JSON).get("track_length_m") or 0.0)
    if not _may_hold_a_link(folder, length):
        return [], 0.0
    verdicts = classify_folder(folder, lean=True, use_cache=False, keep_rows=True)
    found = [verdict for verdict in verdicts.verdicts if verdict.type == "link"]
    if not found:
        return [], 0.0
    return ([verdicts.recorded_number(verdict.number) for verdict in found],
            float(found[0].evidence["link"]["finish_m"]))


def corrected(payload: dict[str, Any], numbers: Iterable[int], finish_m: float) -> dict[str, Any]:
    """`payload` (a `session.json`) with its links named. The same object comes back unchanged when
    there is nothing to correct."""
    wanted = {int(number) for number in numbers}
    if not wanted:
        return payload
    laps = [({**lap, "type": "link", "valid": False, "reason": "link"}
             if int(lap.get("number") or 0) in wanted else lap) for lap in payload.get("laps") or []]
    if laps == payload.get("laps") and payload.get("lap_length_m"):
        return payload
    return {**payload, "laps": laps, "lap_length_m": payload.get("lap_length_m") or finish_m}


def find(sessions: Path | None = None) -> list[tuple[Path, list[int], dict[str, Any]]]:
    """Every finished drive to correct: `(folder, its links, the corrected session.json)`."""
    from ingest.lifecycle import is_recording

    out = []
    for folder in list_session_folders(sessions):
        if is_recording(folder):
            continue
        payload = read_json(folder / SESSION_JSON)
        numbers, finish_m = links_of(folder)
        after = corrected(payload, numbers, finish_m)
        if after is not payload:
            out.append((folder, numbers, after))
    return out


def apply(folder: Path, after: dict[str, Any], backup: Path) -> None:
    """Copy the drive's `session.json` into `backup`, then write the corrected one."""
    backup.mkdir(parents=True, exist_ok=True)
    copy = backup / f"{folder.name}.session.json"
    if copy.exists():
        raise SystemExit(f"{copy} exists already: give a backup folder that holds no copy of this drive")
    shutil.copy2(folder / SESSION_JSON, copy)
    write_json_atomic(folder / SESSION_JSON, after)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ingest.links", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sessions", type=Path, default=None, help="the sessions folder")
    parser.add_argument("--apply", type=Path, default=None, metavar="BACKUP",
                        help="correct the drives; each session.json is copied into this folder first")
    args = parser.parse_args(argv)
    drives = find(args.sessions)
    for folder, numbers, after in drives:
        if args.apply is not None:
            apply(folder, after, args.apply)
        print(f"{'corrected' if args.apply is not None else 'to correct'}: {folder.name}: "
              f"{len(numbers)} link(s), lap(s) {', '.join(map(str, numbers))}; "
              f"a timed lap runs {after['lap_length_m']:,.1f} m")
    print(f"{len(drives)} drive(s)" + ("" if args.apply is not None or not drives
                                       else "; nothing was written (--apply BACKUP corrects them)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
