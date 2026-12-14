"""Deleting sessions and laps from disk (G9), and the checks that keep a folder readable.

The driver asked for a Delete next to Export: old sessions take disk space and make History long, and
a bad lap the driver does not want to compare against is worth removing too. Two levels, both irreversible,
both behind a confirmation that says what goes and how much it frees.

Rules this module keeps, and the reasons:

* **A recording is never deleted.** `session.inprogress` in the folder, or a live pid, means the
  recorder is writing; the delete is refused with a sentence, not a lock (the recorder holds its own
  claim and a delete racing it is exactly the damage F5 exists to prevent).
* **A lap delete keeps the folder consistent**: the lap file goes, the lap leaves `session.json`, and
  `raw.csv.gz` is rewritten **without that lap's rows** through `ingest.recover.rewrite_raw` — temp
  file, fsync, `os.replace`, never in place (F5/F6). If the stream is damaged, the delete is refused:
  rewriting a damaged stream from its readable part would silently throw the unreadable tail away.
* **No analysis is left stale**: `core.serve` clears its report cache for the session after a change,
  so the next render rebuilds from what is now on disk.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from core.csvio import read_raw_stream
from core.session import RAW_CSV, SESSION_JSON, read_json, write_json_atomic

#: `session.json` keeps the numbers of laps a person deleted, so a rebuild of the folder cannot bring
#: them back by re-deriving them from `raw.csv.gz`.
DELETED_KEY = "deleted_laps"


class Refused(RuntimeError):
    """The delete did not happen, and why — a sentence for the page, never a traceback."""


def folder_bytes(folder: Path) -> int:
    """Every byte under `folder`, so the confirmation can say what the delete frees."""
    total = 0
    for path in Path(folder).rglob("*"):
        try:
            if path.is_file():
                total += path.stat().st_size
        except OSError:
            continue
    return total


def lap_bytes(folder: Path, numbers: list[int]) -> int:
    """Every byte the named laps own: their record (G55) or the text file of an older drive."""
    from laps.columns import lap_file_of

    total = 0
    for number in numbers:
        path = lap_file_of(Path(folder) / "laps" / f"lap_{int(number):03d}.csv")
        try:
            total += path.stat().st_size
        except OSError:
            continue
        store = path.with_suffix(".colz")
        if store != path:
            try:
                total += store.stat().st_size
            except OSError:
                pass
    return total


def human_bytes(size: int) -> str:
    value = float(size)
    for unit in ("B", "kB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def _is_recording(folder: Path) -> str | None:
    """The reason the folder may not be deleted, or None when it may."""
    if (Path(folder) / "session.inprogress").exists():
        return "this session is being recorded right now (its in-progress marker is present)"
    from ingest.lifecycle import pid_is_running

    try:
        holder = read_json(Path(folder) / "session.lock") if (Path(folder) / "session.lock").is_file() else None
    except (OSError, ValueError):
        holder = None
    if holder and holder.get("pid") and pid_is_running(int(holder["pid"])):
        return f"Sim Coach pid {holder['pid']} is using this folder"
    return None


def delete_session(folder: Path) -> dict[str, Any]:
    """Remove a whole session folder. Returns what went and how much it freed."""
    folder = Path(folder)
    if not folder.is_dir():
        raise Refused(f"{folder.name} is not a session folder")
    reason = _is_recording(folder)
    if reason:
        raise Refused(f"{folder.name}: {reason}")
    size = folder_bytes(folder)
    laps = 0
    try:
        laps = len(read_json(folder / SESSION_JSON).get("laps") or [])
    except (OSError, ValueError):
        pass
    shutil.rmtree(folder)
    return {"deleted": folder.name, "bytes": size, "laps": laps,
            "sentence": f"deleted {folder.name}: {laps} lap(s), {human_bytes(size)} freed"}


def delete_laps(folder: Path, numbers: list[int]) -> dict[str, Any]:
    """Remove laps from a session: the files, the `session.json` entries and their rows in `raw`.

    Refused when the folder is being recorded, when the stream is damaged, or when every lap would
    go (that is `delete_session`, and the page offers it instead).
    """
    from ingest.recover import rewrite_raw

    folder = Path(folder)
    wanted = sorted({int(number) for number in numbers})
    if not wanted:
        raise Refused("no lap was selected")
    reason = _is_recording(folder)
    if reason:
        raise Refused(str(reason))
    try:
        meta = read_json(folder / SESSION_JSON)
    except (OSError, ValueError) as exc:
        raise Refused(f"session.json cannot be read ({exc}), so nothing was deleted") from exc
    laps = list(meta.get("laps") or [])
    present = {int(lap["number"]) for lap in laps if lap.get("number") is not None}
    missing = [number for number in wanted if number not in present]
    if missing:
        raise Refused(f"lap(s) {missing} are not in this session")
    keep = [lap for lap in laps if int(lap["number"]) not in wanted]
    if not keep:
        raise Refused("that would delete every lap; use Delete session instead")

    raw = folder / RAW_CSV
    if raw.is_file():
        # a drive recorded before G55 carries its rows twice: the lap files and the stream, and the
        # stream has to lose the lap's rows too or a `recover` would rebuild what was deleted
        stream = read_raw_stream(raw, strict=False)
        if stream.damaged:
            raise Refused("raw.csv.gz is damaged, so a lap cannot be removed from it safely: "
                          f"{stream.sentence()}")
        rows = [row for row in stream.rows if int(row.get("lap") or 0) not in wanted]
        if not rewrite_raw(raw, list(stream.columns), rows):
            raise Refused("raw.csv.gz could not be rewritten, so nothing was deleted")

    # a drive this build recorded *is* its lap records: the lap is one file, and there is no second
    # copy of its rows to keep in step
    freed = lap_bytes(folder, wanted)
    for number in wanted:
        for path in (folder / "laps" / f"lap_{int(number):03d}.csv",
                     folder / "laps" / f"lap_{int(number):03d}.colz"):
            try:
                path.unlink()
            except OSError:
                pass
    meta["laps"] = keep
    deleted = sorted({int(number) for number in (meta.get(DELETED_KEY) or [])} | set(wanted))
    meta[DELETED_KEY] = deleted
    write_json_atomic(folder / SESSION_JSON, meta)
    return {"deleted_laps": wanted, "bytes": freed, "remaining": len(keep),
            "sentence": f"deleted lap(s) {', '.join(str(n) for n in wanted)}: "
                        f"{human_bytes(freed)} of lap files freed, {len(keep)} lap(s) left"}
