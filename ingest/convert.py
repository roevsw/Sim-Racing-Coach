"""Convert the drives recorded in the old format to the new one — one drive at a time, with checks.

The driver's decision (2026-12-04): *"The rig's `sessions\\` holds about 1.5 GB in the old format.
Convert old drives to the new format as well, so the saving applies to everything. Only after a
backup, and one drive at a time. A drive's old files are removed only after its new file is proven
identical value by value. Report each drive that could not be proven, and leave it untouched."*

This is a **command**, not a button:

    python -m ingest.convert                 # every drive in sessions/, oldest first
    python -m ingest.convert --dry-run       # say what would happen, touch nothing
    python -m ingest.convert --drive 2026-11-29_1603_ams2_...   # just that one
    python -m ingest.convert --root D:\\\\sim-coach\\\\sessions

**The proof is the pages, not the lap bytes** (rig step 7, 2026-12-04). The first run of this command
proved **307 lap files byte for byte** and still changed **45 of the 59 drives' pages**: a lap type
read off the stream became an in-lap, a row count printed as 3,225 instead of 166,778, the
copy-to-native pairing moved from "laps 1–8" to "laps 2, 3, 4, 5, 6, 8", and the SimHub drives lost
their Lines strip. The rig restored every drive from the backup. So what is proved here is what the
driver reads: for each drive, the visible text of its **Report, Session and Lines (with the ideal)**
is rendered before anything is touched, and again on a converted **scratch copy** of the same folder;
the drive is converted only when the three pages read exactly as they did, and a drive whose pages
differ is left exactly as it was and named, with the first sentence that changed.

The lap bytes are still proved (`_prove`: the record rendered back to CSV, byte for byte) as a second
check — they prove the recording, the pages prove the drive. Neither is a substitute for the other.

**The clock is not rewritten.** A drive's copy-to-native pairing reads the lap files' **save times**
(`core.session.lap_clock`) when the drive predates `ended_utc`. A conversion writes new files, so
every save time would become the time of the conversion and a drive that pairs with its sibling
window would stop pairing. This command does not set the record's save time to the old file's — that
would be a time the file was never saved at — so a drive whose pairing would move is refused, and the
refusal says so: *"its clock would change"*. When stored lap end times are in the record (the v0.3.25
work on the record), the clock survives the conversion and those drives convert.

**Nothing is emptied off the disk for a drive that has nothing in it.** The rig's 12 native folders
with a 424-byte stream and no laps are *empty*, not unprovable: they are reported as such, they do not
count as failures, and the command exits 0 when nothing failed.

What it shows the driver is one line per drive and a list of refusals: how many laps, how many
megabytes before and after, whether every value was proved and every page unchanged, and — for a drive
it could not prove — the page and the sentence where the two disagreed, with the drive left exactly
as it was. Nothing is ever deleted before it is proved, and nothing is deleted at all on a refusal.

The old stream (`raw.csv.gz`) goes with its drive **only when it is intact** — a damaged stream is
evidence, not a duplicate (the 16:03 drive's is the file the rig's F1 case is about), and it is kept
and reported. The rows a stream holds that belong to no lap (a fragment before the first crossing, a
partial last lap) are not in any lap file and go with the stream; the drive's laps are what the pages
read, and a page that would read differently without the stream is a page that refuses the conversion.

**Where the backup goes.** Not inside the app folder: the rig's install backup (a robocopy of
`D:\\sim-coach` without `sessions`) would copy 1.5 GB of drive backups on every install. The default
is `%LOCALAPPDATA%\\sim-coach-backups` on Windows and `~/.sim-coach-backups` here, dated, and
`--backup-root` still puts it wherever the driver says. The output says where it went.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import io
import os
import shutil
import sys
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterator

from core.csvio import read_raw_stream
from core.session import (CHANNELS_JSON, LAPS_DIR, RAW_CSV, SESSION_JSON, lap_clock, read_json)
from ingest.lifecycle import MARKER, RECORDING, inspect
from ingest.lock import LOCK_NAME, try_acquire
from laps import columns as lap_columns

BACKUP_DIR = "sim-coach-backups"

#: The three pages the driver reads, and the switch each is opened with. Report and Session are
#: opened as they are; **Lines with the ideal line ticked**, because the ideal is built out of this
#: drive's lap types and the pool's sectors — it is where a change to either shows up first (the
#: rig's 14:37 SimHub drive lost the whole "Time gained and lost" panel this way).
PAGES: tuple[tuple[str, str, dict[str, Any]], ...] = (
    ("Report", "report", {}),
    ("Session", "session", {}),
    ("Lines with the ideal", "lines", {"withideal": 1}),
)

#: How much free space one drive needs: a backup of it, a scratch copy of it, and the record written
#: beside its text file while the two are proved against each other.
SPACE_FACTOR = 2.2


def drives(root: Path) -> list[Path]:
    """Every session folder under a sessions folder, in the order the pages list them."""
    root = Path(root)
    if not root.is_dir():
        return []
    return sorted((path for path in root.iterdir()
                   if path.is_dir() and (path / SESSION_JSON).is_file()), key=lambda p: p.name)


def _already_new(folder: Path) -> bool:
    """Is every lap a record already, and the old stream gone?"""
    if (folder / RAW_CSV).exists():
        return False
    paths = lap_columns.lap_files(folder)
    return bool(paths) and all(lap_columns.is_record(path) for path in paths)


def _size_of(folder: Path) -> int:
    return sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())


# ------------------------------------------------------------------------------- copying a drive
#: What a copy of a drive leaves behind: the lock is this process's own claim, the marker says a
#: recorder is still writing (no drive with one is ever converted), and a `*.tmp` is a half-written
#: file that was never part of the drive.
_NOT_COPIED = (MARKER, LOCK_NAME)


def _copy_drive(source: Path, target: Path) -> int:
    """Copy every file a conversion can touch, save time and all, and check what arrived.

    Only the files a conversion can change are copied — `session.json`, `channels.json`,
    `raw.csv.gz` and `laps/` — because that is what has to be recoverable, and copying a backup of a
    backup would double 1.5 GB for nothing. `shutil.copy2` carries the save time, which is the clock
    a drive recorded before `ended_utc` pairs on: a copy that lost it would not be the same drive.
    """
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    written = 0
    for path in sorted(Path(source).rglob("*")):
        if not path.is_file():
            continue
        name = path.relative_to(source).as_posix()
        if name in _NOT_COPIED or name.endswith(".tmp"):
            continue
        destination = target / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
        if destination.stat().st_size != path.stat().st_size:
            raise OSError(f"the copy of {name} is not the size of the original")
        written += path.stat().st_size
    return written


def _backup(folder: Path, target: Path) -> dict[str, Any]:
    """Copy the drive's recording files to the backup folder and check what arrived."""
    return {"path": str(target), "bytes": _copy_drive(folder, target)}


def _restore(folder: Path, backup: Path) -> dict[str, Any]:
    """Put a drive back exactly as its backup holds it, and prove that it is.

    Only a drive that was converted and then failed its own after-check comes here. Every file the
    backup holds is copied back with its save time, every file the conversion added is removed, and
    then the two trees are compared name by name on size, save time and bytes — the proof the rig
    made by hand with `robocopy /COPY:DAT /DCOPY:T` after its undo (755 files identical, 0 extra).
    """
    folder, backup = Path(folder), Path(backup)
    wanted = {path.relative_to(backup).as_posix(): path
              for path in backup.rglob("*") if path.is_file()}
    for path in sorted(folder.rglob("*"), reverse=True):
        name = path.relative_to(folder).as_posix()
        if path.is_file() and name not in wanted and name not in _NOT_COPIED:
            path.unlink()
        elif path.is_dir() and not any(path.iterdir()):
            path.rmdir()
    for name, source in sorted(wanted.items()):
        destination = folder / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    problems = []
    for name, source in sorted(wanted.items()):
        destination = folder / name
        try:
            same = (destination.stat().st_size == source.stat().st_size
                    and destination.stat().st_mtime_ns == source.stat().st_mtime_ns
                    and destination.read_bytes() == source.read_bytes())
        except OSError as exc:
            problems.append(f"{name}: {exc}")
            continue
        if not same:
            problems.append(f"{name}: not the file the backup holds")
    extra = [path.relative_to(folder).as_posix() for path in folder.rglob("*")
             if path.is_file() and path.relative_to(folder).as_posix() not in wanted
             and path.relative_to(folder).as_posix() not in _NOT_COPIED]
    return {"ok": not problems and not extra, "files": len(wanted),
            "problems": problems[:5], "extra": extra[:5]}


# ------------------------------------------------------------------------------------- the pages
class _Text(HTMLParser):
    """The text a browser draws: no tags, no attributes (so no `href`), no scripts, no styles.

    The same rule as `tests/page_paths.visible_text`, kept in the app because a command may not
    import a test. A text node is kept as its own entry, whitespace collapsed, so a difference can be
    named by the sentence or the table row that changed instead of by a line of a page whose line
    breaks are the browser's business.
    """

    def __init__(self) -> None:
        super().__init__()
        self.chunks: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            text = " ".join(data.split())
            if text:
                self.chunks.append(text)


def visible_chunks(page: str) -> list[str]:
    """The sentences of one page, in the order a browser draws them."""
    parser = _Text()
    parser.feed(page)
    parser.close()
    return parser.chunks


def _forget_answers(session_id: str) -> None:
    """Drop every answer this process holds, so a page is measured again and not remembered.

    A page's answers are cached in a dozen places (`core.serve._REPORT_CACHE`, `laps.pb`,
    `analysis.theory`, `core.serve_tabs`, the column store), all keyed by the folder's path — and the
    converted copy is a different path, so nothing here can be *wrong*. It is dropped anyway: the two
    sides of the proof must be built under the same rules, and a page that answers from a cache the
    other side did not have is a difference the driver would never see. `theory.forget` is asked for
    the memory only: dropping the stored ideals on disk is not this command's business.
    """
    from core import memory
    from core import serve
    from core import serve_tabs
    from analysis import theory
    from laps import pb as pb_mod

    memory.forget_all()
    serve._REPORT_CACHE.clear()
    serve_tabs.forget(session_id)
    pb_mod.forget()
    theory.forget(memory_only=True)
    lap_columns.clear_cache()


@contextlib.contextmanager
def _pages_at(root: Path, pool: list[Path] | None = None) -> Iterator[None]:
    """Point every page builder at `root`, with `pool` as the sessions the pages ask about.

    `root` is where the drive's own folder is read from — the sessions folder for the page as it is
    now, the scratch folder for the page as it would be. `pool` is the drives a page compares it with
    (the all-time best, the ideal lap's sectors, the copy-to-native pairing): **the same folders on
    both sides**, with this drive's entry replaced by the copy being proved. Without that, moving the
    drive to a scratch folder would empty the pool and every page would change for a reason that has
    nothing to do with the conversion.

    The page builders take the sessions folder and the pool from six places — `core.serve`'s
    `SESSIONS_DIR`, `core.session.sessions_dir()`, and `list_session_folders` bound in `core.serve`,
    `core.ideal_overlay`, `analysis.theory` and `laps.pb` — so all six are pointed here and given
    back in the `finally`. A page that raised while they were pointed elsewhere would be a page of
    the wrong drive, which is why this is a context manager and not a helper.
    """
    from core import serve
    from core import session as session_mod
    from core import ideal_overlay
    from analysis import theory as theory_mod
    from laps import pb as pb_mod

    root = Path(root)
    original = session_mod.list_session_folders
    real_pool = [Path(item) for item in (pool if pool is not None else original(root))]
    places = [Path(item) for item in real_pool]

    def listing(base: Path | None = None) -> list[Path]:
        """`list_session_folders` as a page reads it: this root's answer, or the pool it shares."""
        asked = Path(base) if base is not None else root
        if asked == root or asked in {place.parent for place in places}:
            return list(places)
        return original(asked)

    patched = [(session_mod, "list_session_folders", original),
               (session_mod, "sessions_dir", session_mod.sessions_dir),
               (serve, "SESSIONS_DIR", serve.SESSIONS_DIR)]
    for module in (serve, ideal_overlay, theory_mod, pb_mod):
        if hasattr(module, "list_session_folders"):
            patched.append((module, "list_session_folders",
                            getattr(module, "list_session_folders")))
    try:
        session_mod.list_session_folders = listing
        session_mod.sessions_dir = lambda: root
        serve.SESSIONS_DIR = root
        for module in (serve, ideal_overlay, theory_mod, pb_mod):
            if hasattr(module, "list_session_folders"):
                module.list_session_folders = listing
        yield
    finally:
        for module, name, value in reversed(patched):
            setattr(module, name, value)


def render_pages(session_id: str) -> dict[str, dict[str, Any]]:
    """One drive's three pages: the sentences the driver reads, and the bytes the browser gets.

    The bytes are compared as a digest as well as the text, because a page's drawing is in its script
    payload and not in its text: the rig's own compare reported `data differs, lengths [96639,
    197318]` for drives whose sentences had also changed, and a changed *line* with unchanged
    sentences is a page the driver would see differently. Nothing else about the page is kept.
    """
    from core import serve

    pages: dict[str, dict[str, Any]] = {}
    for title, tab, switches in PAGES:
        _forget_answers(session_id)
        try:
            page = serve.session_page(session_id, tab=tab, **switches)
        except Exception as exc:               # a page that raises is a page that changed (§13 D1)
            pages[title] = {"error": f"{type(exc).__name__}: {exc}", "chunks": [], "bytes": 0,
                            "sha": ""}
            continue
        encoded = page.encode("utf-8")
        pages[title] = {"chunks": visible_chunks(page), "bytes": len(encoded),
                        "sha": hashlib.sha256(encoded).hexdigest()[:16]}
    return pages


def _first_changed(before: list[str], after: list[str]) -> tuple[str, str, int] | None:
    """`(was, now, index)` for the first sentence that differs, or None when the two agree."""
    common = min(len(before), len(after))
    for index in range(common):
        if before[index] != after[index]:
            return before[index], after[index], index
    if len(before) == len(after):
        return None
    return (before[common] if common < len(before) else "",
            after[common] if common < len(after) else "", common)


def _short(text: str, limit: int = 220) -> str:
    """One sentence, cut to something a terminal line can hold, with the cut shown."""
    text = text.strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def compare_pages(before: dict[str, dict[str, Any]],
                  after: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Does every page read the same, and does every page draw the same? The first difference wins."""
    for title, _tab, _switches in PAGES:
        left, right = before.get(title) or {}, after.get(title) or {}
        if left.get("error") or right.get("error"):
            was, now = str(left.get("error") or ""), str(right.get("error") or "")
            if was != now:
                return {"equal": False, "page": title,
                        "was": _short(f"the page did not render: {was}" if was else "the page"),
                        "now": _short(f"the page did not render: {now}" if now else "the page"),
                        "why": "the page could not be rendered"}
            continue
        changed = _first_changed(list(left.get("chunks") or []), list(right.get("chunks") or []))
        if changed is not None:
            was, now, _index = changed
            return {"equal": False, "page": title, "was": _short(was), "now": _short(now),
                    "why": "the page's text would change"}
        if left.get("sha") != right.get("sha"):
            return {"equal": False, "page": title,
                    "was": f"{left.get('bytes', 0):,} bytes of page",
                    "now": f"{right.get('bytes', 0):,} bytes of page",
                    "why": "the page would draw differently (its data changed)"}
    return {"equal": True}


def clock_answer(folder: Path) -> dict[str, Any]:
    """One folder's copy-to-native clock, as `core.session.lap_clock` answers it for its pages."""
    folder = Path(folder)
    try:
        payload = read_json(folder / SESSION_JSON)
    except (OSError, ValueError):
        payload = {}
    laps = payload.get("laps") if isinstance(payload, dict) else None
    try:
        return lap_clock(folder, laps or [])
    except (OSError, ValueError):
        return {}


#: What History prints about a drive — the fourth page the driver reads, and the one the rig's own
#: compare of 2026-12-04 did not cover. It is here because the conversion's page proof found a case the
#: three tabs could not see: the 11:34 drive's lap 1 read "the rows cover 98.8 % of the lap" on History
#: and 96.6 % after a conversion that joined the dead-session fragment onto the out-lap.
HISTORY_FIELDS = ("best_lap_s", "laps", "conditions", "lap_source", "lap_details")


def history_answer(folder: Path) -> dict[str, Any]:
    """The History row of one folder, as the page reads it (`core.session.summary`)."""
    from core.session import summary

    try:
        payload = summary(Path(folder))
    except Exception as exc:                   # a summary that raises is a summary that changed
        return {"error": f"{type(exc).__name__}: {exc}"}
    return {name: payload.get(name) for name in HISTORY_FIELDS}


def compare_history(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Does History say the same about the drive? The first lap or field that differs names it."""
    if before == after:
        return {"equal": True}
    for name in HISTORY_FIELDS:
        left, right = before.get(name), after.get(name)
        if left == right:
            continue
        if name == "lap_details" and isinstance(left, list) and isinstance(right, list):
            for position, (one, other) in enumerate(zip(left, right), start=1):
                if one == other or not isinstance(one, dict) or not isinstance(other, dict):
                    continue
                for key in one:
                    if one.get(key) != other.get(key):
                        return {"equal": False, "page": "History",
                                "was": f"lap {one.get('number', position)}: {key} {one.get(key)!r}",
                                "now": f"lap {other.get('number', position)}: {key} {other.get(key)!r}",
                                "why": "the History row would change"}
            if len(left) != len(right):
                return {"equal": False, "page": "History",
                        "was": f"{len(left)} lap(s) listed",
                        "now": f"{len(right)} lap(s) listed",
                        "why": "the History row would change"}
        return {"equal": False, "page": "History",
                "was": f"{name} {str(left)[:160]!r}", "now": f"{name} {str(right)[:160]!r}",
                "why": "the History row would change"}
    return {"equal": False, "page": "History", "was": "the row as it is",
            "now": "a different row", "why": "the History row would change"}


def _clock_moved(before: dict[str, Any], after: dict[str, Any]) -> bool:
    """Would a conversion move this folder's clock? True when its save times stop being a sequence."""
    if bool(before.get("usable")) != bool(after.get("usable")):
        return True
    left = [(row.get("number"), row.get("ended_utc"), bool(row.get("clock", True)))
            for row in before.get("laps") or [] if isinstance(row, dict)]
    right = [(row.get("number"), row.get("ended_utc"), bool(row.get("clock", True)))
             for row in after.get("laps") or [] if isinstance(row, dict)]
    return left != right


def pairfolders(folder: Path, pool: list[Path]) -> list[str]:
    """The folders in `pool` this drive is **one drive** with — the copies its clock pairs it to.

    `laps.pb._same_drive` is the app's own rule (same car, track and layout, one window native and
    one SimHub, and either they started together or their laps end on one clock), so it is the rule
    asked here rather than a second one. A drive with no such folder has no pairing to move.
    """
    from laps import pb as pb_mod

    try:
        book = pb_mod._corpus([Path(item) for item in pool])
    except Exception:                          # no pool answer is no pairing, never a failure
        return []
    mine = book.answer(Path(folder))
    if not mine:
        return []
    found = []
    for other in book.folders:
        if Path(other) == Path(folder):
            continue
        try:
            if pb_mod._same_drive(mine, book.answer(other)):
                found.append(Path(other).name)
        except Exception:                      # one unreadable sibling is not a pairing
            continue
    return sorted(found)


# ---------------------------------------------------------------------------- converting the files
def _columns_and_rows(path: Path) -> tuple[list[str], list[dict]]:
    from core import csvio

    return csvio.read_csv(path)


def _prove(csv_path: Path, record: Path) -> tuple[bool, str]:
    """Is the record's rendering byte for byte the lap file that was there?"""
    columns, rows = _columns_and_rows(csv_path)
    if not columns:
        return False, "the lap file has no header row"
    text = lap_columns.csv_text(record, columns)
    original = csv_path.read_bytes()
    rendered = text.encode("utf-8")
    if rendered == original:
        return True, ""
    for index, (left, right) in enumerate(zip(rendered, original)):
        if left != right:
            return False, f"differs at byte {index:,} of {len(original):,}"
    return False, f"the rendering is {len(rendered):,} bytes, the file {len(original):,}"


def _prove_rows(record: Path, columns: list[str], rows: list[dict]) -> tuple[bool, str]:
    """Is the record, rendered back, exactly the rows it was written from — value for value?

    The byte proof (`_prove`) can only witness a lap file, and a record written from the **stream's**
    rows is not the lap file: it is more than it (the rig's 15:12 lap 1 held 166,778 rows in the
    stream and 3,225 in its lap file). So the witness is the same rule that made the bytes a witness in
    the first place: the record holds the CSV's own values, and rendering it must give the CSV those
    rows would have been written as. Same header, same `format_value`, same `\\r\\n`.
    """
    from core.csvio import format_value

    # a record stores the lap's clock from its own first row (`RecordWriter._base`), so the text these
    # rows would have been written as has the same origin — the file convention §2, not the stream's
    base: float | None = None
    for row in rows:
        value = row.get("t_s")
        if value is not None:
            try:
                base = float(value)
            except (TypeError, ValueError):
                base = None
            break
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(columns)
    for row in rows:
        written = []
        for name in columns:
            value = row.get(name)
            if name == "t_s" and value is not None and base is not None:
                try:
                    value = float(value) - base
                except (TypeError, ValueError):
                    pass
            written.append(format_value(name, value))
        writer.writerow(written)
    expected = buffer.getvalue()
    rendered = lap_columns.csv_text(record, columns)
    if rendered == expected:
        return True, ""
    for index, (left, right) in enumerate(zip(rendered.splitlines(), expected.splitlines())):
        if left != right:
            return False, f"row {index + 1} of the record is not the row that was read"
    return False, (f"the record renders {len(rendered.splitlines())} lines, "
                   f"the rows read are {len(expected.splitlines())}")


def convert_lap(csv_path: Path, rows: list[dict] | None = None) -> dict[str, Any]:
    """One lap → its record, proved; the record is left in place only when it is proved.

    `rows` is the stream's own rows for this lap (`laps.read.lap_rows`), when the drive still has the
    stream that every page read it from. Absent, the lap file's rows are converted and the proof is the
    file's bytes — the shape a drive without a stream has, and a drive whose stream held nothing the
    lap file does not.
    """
    columns, file_rows = _columns_and_rows(csv_path)
    if not columns:
        return {"ok": False, "why": "no header row"}
    from_stream = rows is not None
    use_rows = rows if from_stream else file_rows
    if not use_rows:
        return {"ok": False, "why": "no rows"}
    if not from_stream:
        # a record stores the lap's clock from its own first row (`RecordWriter`'s `_base`: "a lap
        # file's `t_s` starts at 0", §2), so a lap whose clock starts anywhere else cannot be rendered
        # back byte for byte. Name that, rather than the byte where the two files first part company.
        try:
            first_t = float(use_rows[0].get("t_s")) if use_rows[0].get("t_s") is not None else 0.0
        except (AttributeError, TypeError, ValueError):
            first_t = 0.0
        if abs(first_t) > 1e-9:
            return {"ok": False, "why": f"its clock starts at {first_t:g} s, and a record stores the "
                                        f"lap's clock from its own first row (§2)"}
    record = lap_columns.lap_record_path(csv_path)
    writer = lap_columns.RecordWriter(record, columns, block_s=lap_columns.BLOCK_S,
                                     block_rows=lap_columns.BLOCK_ROWS)
    try:
        for row in use_rows:
            writer.add(row)
    finally:
        writer.close()
    info = lap_columns.compact(record)
    ok, why = _prove_rows(record, columns, use_rows) if from_stream else _prove(csv_path, record)
    return {"ok": ok, "why": why, "rows": len(use_rows), "before": csv_path.stat().st_size,
            "after": record.stat().st_size, "blocks": info.get("blocks"),
            "source": "stream" if from_stream else "lap file"}


def _lap_number(path: Path) -> int:
    digits = "".join(char for char in Path(path).stem if char.isdigit())
    return int(digits) if digits else 0


def _clock_runs_forward(rows: list[dict]) -> bool:
    """Do these rows carry one increasing clock? A lap cut by a restart is two segments, two clocks.

    A restart resets the game's clock, and the reader puts the segments of one recorded lap back
    together. Concatenated, such a lap's `t_s` would jump backwards inside one record, and every reader
    of that record would see a restart that is not there. Those laps keep their own file instead — and
    if that file's pages then differ, the drive is refused, which is the honest answer.
    """
    previous: float | None = None
    for row in rows:
        value = row.get("t_s")
        if value is None:
            continue
        try:
            moment = float(value)
        except (TypeError, ValueError):
            continue
        if previous is not None and moment < previous - 1e-6:
            return False
        previous = moment
    return True


def _stream_rows(folder: Path) -> dict[int, list[dict]]:
    """The rows the pages read off the stream, per recorded lap — empty for a stream-less drive."""
    from laps import read as lap_read

    try:
        rows = lap_read.lap_rows(folder)
    except Exception:                          # a stream that cannot be read keeps its file's proof
        return {}
    return {number: rows_ for number, rows_ in rows.items() if rows_ and _clock_runs_forward(rows_)}


def _store_end_times(folder: Path, text_laps: list[Path]) -> int:
    """Write each lap's end time into `session.json` before the file that states it is removed (G45).

    An old drive's copy-to-native clock **is** its lap files' save times (`core.session.lap_clock`),
    and a conversion writes every lap at one moment — so the rig's 03:18-2 drive stopped reading "laps
    1–8 here are laps 1–8 there" and read "laps 2, 3, 4, 5, 6, 8" (45 of 59 drives differed, partly
    for this). The moment a lap file was last written is the moment that lap ended; storing it in the
    lap's own `ended_utc` keeps the clock after the file is gone, and it is the same moment the drive
    paired on before, not a time invented now.

    A folder whose save times are a copy stores the copy's moments too, and nothing is invented by
    that: `lap_clock` still runs its sequence test on the moments themselves, so a copy time stays a
    copy time and no pairing appears that the drive did not have.
    """
    payload_path = Path(folder) / SESSION_JSON
    try:
        payload = read_json(payload_path)
    except (OSError, ValueError):
        return 0
    laps = payload.get("laps") if isinstance(payload, dict) else None
    if not isinstance(laps, list):
        return 0
    by_number = {_lap_number(path): path for path in text_laps}
    stored = 0
    for entry in laps:
        if not isinstance(entry, dict) or entry.get("ended_utc"):
            continue
        path = by_number.get(int(entry.get("number") or 0))
        if path is None:
            continue
        try:
            moment = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
        except (OSError, ValueError, OverflowError):
            continue
        entry["ended_utc"] = moment.isoformat().replace("+00:00", "Z")
        stored += 1
    if stored:
        from core.session import write_json_atomic

        write_json_atomic(payload_path, payload)
    return stored


def convert_files(folder: Path, *, keep_stream: bool = False) -> dict[str, Any]:
    """The conversion itself: every text lap into a proved record, then the intact stream, then facts.

    Used twice — once on the scratch copy, where the pages are proved, and once on the drive itself
    once they are known to be unchanged — so the two cannot differ in what they do.

    **Each lap's record is written from the rows its pages read** (G55): the stream's own rows when the
    drive still has its stream, because that is what every reader used and a lap file can hold fewer of
    them; the lap file's rows otherwise. The proof follows the source — the file's bytes for a file, the
    record's own rendering of those rows for the stream — and the pages are proved after this, on a
    copy, before the drive itself is touched.
    """
    folder = Path(folder)
    result: dict[str, Any] = {"laps": [], "failures": [], "notes": [], "stream_removed": 0}
    text_laps = [path for path in lap_columns.lap_files(folder) if path.suffix.lower() == ".csv"]
    stream_rows = _stream_rows(folder)
    # 1. every lap file into a record, proved one at a time — from the stream's rows where it has them
    for path in text_laps:
        rows = stream_rows.get(_lap_number(path))
        try:
            one = convert_lap(path, rows)
        except (OSError, ValueError, lap_columns.StoreError) as exc:
            one = {"ok": False, "why": f"{type(exc).__name__}: {exc}"}
        result["laps"].append({"lap": path.name, **one})
        if not one["ok"]:
            result["failures"].append({"lap": path.name, "why": one.get("why") or "not proved"})
    if stream_rows:
        result["rows_from_stream"] = sum(1 for lap in result["laps"]
                                         if lap.get("source") == "stream")
    if result["failures"]:
        # nothing old is removed: every lap file is still exactly as it was, and the records that
        # were proved are the same values in a second file
        result["notes"].append("not proved: the old files are all still there")
        return result
    # 2. the clock each lap file carries, kept in the lap's own entry before the file is removed
    result["end_times"] = _store_end_times(folder, text_laps)
    # 3. only now: the text lap files and the (intact) stream
    for path in text_laps:
        try:
            path.unlink()
        except OSError as exc:
            result["notes"].append(f"could not remove {path.name}: {exc}")
    stream = folder / RAW_CSV
    if stream.is_file():
        if keep_stream:
            result["notes"].append("the stream was kept as asked")
        else:
            damaged = False
            try:
                damaged = read_raw_stream(stream, strict=False, resync=False).damaged
            except (OSError, EOFError) as exc:
                damaged = True
                result["notes"].append(f"the stream could not be read ({exc})")
            if damaged:
                result["notes"].append(
                    "the stream is damaged: it is evidence, not a duplicate, so it was kept")
            else:
                result["stream_removed"] = stream.stat().st_size
                try:
                    stream.unlink()
                except OSError as exc:
                    result["notes"].append(f"could not remove {RAW_CSV}: {exc}")
    # 4. the lap's facts, exactly as the app's own worker makes them after a lap: a converted
    # drive must open on a fast page, with its sector grid and its ideal lap, like a fresh one
    from ingest.facts_worker import work as facts_work

    try:
        after_work = facts_work(folder, compact=False)
        result["facts"] = len(after_work.get("laps") or [])
        for skipped in after_work.get("skipped") or []:
            result["notes"].append(f"lap {skipped['lap']}: {skipped['why']}")
    except Exception as exc:                    # facts are an accelerator, never the recording
        result["notes"].append(f"facts skipped: {type(exc).__name__}: {exc}")
    return result


def prove_pages(folder: Path, scratch: Path, *, keep_stream: bool = False) -> dict[str, Any]:
    """Convert a copy of `folder` in `scratch` and prove that its three pages read as they do now.

    The drive itself is **not read by a page at all**: the copy is `shutil.copy2`'d whole, and both
    sides of the comparison are rendered from that one copy, at that one path, before and after
    `convert_files` — the same work the drive itself will then get. Asking twice about the same path is
    what makes the comparison fair: a second copy elsewhere would be a *different* folder to the app
    (the rig's PB rule reads a folder's identity and its copy of a drive, and a copy of the all-time
    best's folder is treated as the best's own drive — measured here: the same bytes at another path
    turn the Session tab's "+29.279" into "+0.000 ★"). The pool is the drives the folder belongs to,
    with this drive's entry replaced by the copy, so the all-time best and the ideal lap are the same
    question on both sides; after the conversion it is the pool the app will *list* then, which is how
    a drive that a stream-less folder is invisible to (the rig's L21) is caught rather than hidden.

    `{"equal": True}` means the drive may be converted; `{"equal": False}` carries the page, the first
    sentence that changed, and — when the copy's own laps could not be proved — the lap failures.
    """
    folder, scratch = Path(folder), Path(scratch)
    root = folder.parent
    pool = [Path(item) for item in _pool(root)]
    swapped = sorted([scratch if place.name == folder.name else place for place in pool],
                     key=lambda path: path.name, reverse=True)
    _copy_drive(folder, scratch)
    with _pages_at(scratch.parent, swapped):
        before = render_pages(folder.name)
        history_before = history_answer(scratch)
    converted = convert_files(scratch, keep_stream=keep_stream)
    if converted["failures"]:
        return {"equal": False, "page": "the copy's laps",
                "was": "every lap file proved byte for byte",
                "now": "; ".join(f"{one['lap']}: {one['why']}" for one in converted["failures"]),
                "why": "the copy could not be converted, so the drive cannot be proved",
                "failures": list(converted["failures"])}
    # the pool **after** the conversion is the pool the app will list then: the other drives as they
    # are, and this drive's copy if the app's own rule still lists it. Handing the copy in
    # unconditionally would hide the one defect the rig hit first — a folder the app no longer lists
    # because it has no `raw.csv.gz` — and handing in the copy only (an empty pool) would invent
    # differences the driver would never see.
    from core.session import list_session_folders as listing

    others = [place for place in swapped if place.name != folder.name]
    after_pool = sorted(others + list(listing(scratch.parent)), key=lambda path: path.name,
                        reverse=True)
    with _pages_at(scratch.parent, after_pool):
        after = render_pages(folder.name)
        history_after = history_answer(scratch)
    answer = compare_pages(before, after)
    if answer.get("equal"):
        history = compare_history(history_before, history_after)
        answer = history if not history.get("equal") else answer
        answer["history"] = history.get("equal")
    clock_before = clock_answer(folder)
    clock_after = clock_answer(scratch)
    answer["clock_moved"] = _clock_moved(clock_before, clock_after)
    answer["pairs"] = pairfolders(folder, pool) if answer["clock_moved"] else []
    answer["before"] = before
    return answer


def _drop_scratch(base: Path, name: str) -> None:
    """Throw the scratch copy away — it is a copy, and one command rebuilds it."""
    root = Path(base) / ".convert-scratch"
    shutil.rmtree(root / name, ignore_errors=True)
    try:
        from laps.facts import forget_drive

        forget_drive(root / name)              # the copy's page record is about a folder that is gone
    except Exception:                          # a cache that cannot be cleared is only a cache
        pass
    try:
        next(root.iterdir())
    except (OSError, StopIteration):
        shutil.rmtree(root, ignore_errors=True)


def _pool(root: Path) -> list[Path]:
    """The sessions the pages ask about — `core.session.list_session_folders`, unanswered here."""
    from core.session import list_session_folders

    return list_session_folders(Path(root))


def _same_records(folder: Path, scratch: Path) -> list[str]:
    """Every lap record the conversion wrote, byte for byte the one the pages were proved on."""
    problems = []
    for record in lap_columns.lap_files(folder):
        if not lap_columns.is_record(record):
            continue
        proved = Path(scratch) / "laps" / record.name
        try:
            same = proved.is_file() and proved.read_bytes() == record.read_bytes()
        except OSError as exc:
            problems.append(f"{record.name}: {exc}")
            continue
        if not same:
            problems.append(f"{record.name}: not the record that was proved")
    return problems


def _clock_note(pairs: list[str]) -> str:
    """The one sentence a refusal for the clock says: what moves and who it stops pairing with."""
    return ("its clock would change: the lap files' save times are this folder's copy-to-native clock, "
            "and the conversion would write every lap at one moment, so this drive would no longer "
            f"pair with {', '.join(pairs)} — a stored lap end time is what lets it convert")


# -------------------------------------------------------------------------------- one whole drive
def convert_drive(folder: Path, *, backup_root: Path, dry_run: bool = False,
                  keep_stream: bool = False, scratch_root: Path | None = None,
                  accept_change: bool = False) -> dict[str, Any]:
    """Convert one drive. Never leaves it half-converted: a refusal touches nothing."""
    folder = Path(folder)
    report: dict[str, Any] = {"drive": folder.name, "ok": False, "outcome": "refused",
                              "laps": [], "notes": []}
    if inspect(folder) == RECORDING:
        report["notes"].append("still being recorded: end the session first, then run this again")
        return report
    lock = try_acquire(folder)
    if not lock.held:
        report["notes"].append(f"another process holds this folder ({lock.note or 'locked'})")
        return report
    try:
        if _already_new(folder):
            report.update(ok=True, outcome="already",
                          notes=["already in the new format: nothing to do"])
            return report
        laps = [path for path in lap_columns.lap_files(folder)]
        text_laps = [path for path in laps if path.suffix.lower() == ".csv"]
        records = [path for path in laps if lap_columns.is_record(path)]
        if not text_laps and not records:
            # the rig's 12 native folders: a 424-byte stream and no lap. Nothing was recorded, so
            # there is nothing to convert — and "could not be proved" would be a lie about them.
            report.update(ok=True, outcome="empty",
                          notes=["nothing to convert: empty (no lap was recorded in this folder)"])
            return report
        before = _size_of(folder)
        report["before"] = before
        report["had_stream"] = (folder / RAW_CSV).is_file()
        if dry_run:
            report.update(ok=True, outcome="would", would=len(text_laps))
            return report
        base = Path(scratch_root or backup_root)
        base.mkdir(parents=True, exist_ok=True)   # `disk_usage` needs the folder to be there
        scratch = base / ".convert-scratch" / folder.name
        free = min(shutil.disk_usage(folder).free, shutil.disk_usage(base).free)
        if free < before * SPACE_FACTOR:
            report["notes"].append(
                f"not enough free space to back this drive up and prove it on a copy: "
                f"{free / 1e6:.0f} MB free, {before * SPACE_FACTOR / 1e6:.0f} MB needed — "
                f"nothing was changed")
            return report
        # 1. the pages, on a copy: the drive is not touched until they are known to be unchanged
        try:
            proved = prove_pages(folder, scratch, keep_stream=keep_stream)
        except Exception as exc:               # a proof that cannot be made is a drive not converted
            proved = {"equal": False, "page": "the proof", "why": "the proof could not be made",
                      "was": "", "now": f"{type(exc).__name__}: {exc}"}
        report["pages"] = {key: value for key, value in proved.items()
                           if key in ("page", "was", "now", "why", "clock_moved", "pairs")}
        accepted = False
        if not proved.get("equal"):
            if proved.get("failures"):
                report["failures"] = list(proved["failures"])
            # LOCAL FIX L42 (rig 2026-12-10): **the driver may accept a named change, in words.**
            # `--accept-page-change` is given by a person for drives they name with `--drive`, after
            # reading what would change (the rig's 16:04 and 19:01: three old lap files lack the first
            # sample after the start line, the stream has it, so two sentences move by 0.04-0.08 s).
            # It never applies to a drive whose laps could not be proved or whose clock would move,
            # and the output says in so many words that the pages changed and how.
            accepted = bool(accept_change and not proved.get("failures")
                            and not (proved.get("clock_moved") and proved.get("pairs")))
            if accepted:
                report["accepted_change"] = {"page": proved.get("page"), "was": proved.get("was", ""),
                                             "now": proved.get("now", "")}
                report["notes"].append(
                    f"THE PAGES CHANGED, accepted with --accept-page-change: {proved.get('page')} — "
                    f"“{proved.get('was', '')}” now reads “{proved.get('now', '')}” "
                    f"(the first sentence that differs; there may be others)")
            else:
                report["notes"].append(
                    f"the pages would change: {proved.get('page')} — "
                    f"“{proved.get('was', '')}” would read “{proved.get('now', '')}”")
                if proved.get("clock_moved") and proved.get("pairs"):
                    report["notes"].append(_clock_note(proved["pairs"]))
                return report
        if proved.get("clock_moved") and proved.get("pairs"):
            report["notes"].append(_clock_note(proved["pairs"]))
            return report
        # 2. the backup, outside the app folder
        backup = _backup(folder, Path(backup_root) / folder.name)
        report["backup"] = backup
        # 3. the drive itself — the same work the copy was proved on
        try:
            built = convert_files(folder, keep_stream=keep_stream)
        except Exception as exc:               # a half-converted drive is a drive to put back
            built = {"laps": [], "failures": [{"lap": "the conversion",
                                               "why": f"{type(exc).__name__}: {exc}"}],
                     "notes": [], "stream_removed": 0}
        report["laps"] = list(built["laps"])
        report["notes"].extend(built["notes"])
        report["stream_removed"] = built.get("stream_removed", 0)
        report["after"] = _size_of(folder)
        if built["failures"]:
            report["failures"] = list(built["failures"])
            restored = _restore(folder, Path(backup["path"]))
            report["notes"].append(
                "not proved: the drive was put back from the backup"
                + ("" if restored["ok"] else
                   f" — and the restore does not check out: {', '.join(restored['problems'])}"))
            return report
        # 4. the drive's own records are byte for byte the ones the pages were proved on. That is the
        #    whole of what is left to check: every file the pages read is either untouched
        #    (`session.json`, the text laps that are already gone, the stream) or identical to the
        #    copy's, and the copy is where the save-time difference was exercised — the pages were
        #    compared with one path's save times before and another moment's after.
        problems = _same_records(folder, scratch)
        report["outcome"] = "converted"
        report["ok"] = bool((proved.get("equal") or accepted) and not problems)
        if not report["ok"]:
            report["notes"].append(
                "the drive's own records or pages are not the ones proved: putting it back")
            restored = _restore(folder, Path(backup["path"]))
            report["notes"].append(
                "put back from the backup" + ("" if restored["ok"] else
                                              f" — and the restore does not check out: "
                                              f"{', '.join(restored['problems'])}"))
            report["outcome"] = "refused"
            report["ok"] = False
        return report
    finally:
        lock.release()
        _drop_scratch(Path(scratch_root or backup_root), folder.name)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="ingest.convert",
        description="Convert old Sim Coach drives to the one binary record per lap (G55), proving "
                    "that each drive's Report, Session and Lines read exactly as they did.")
    parser.add_argument("--root", type=Path, default=None,
                        help="the sessions folder (default: this install's sessions/)")
    parser.add_argument("--drive", action="append", default=None,
                        help="a drive folder name; repeatable (default: every drive)")
    parser.add_argument("--dry-run", action="store_true", help="say what would happen, change nothing")
    parser.add_argument("--keep-stream", action="store_true",
                        help="convert the laps but keep raw.csv.gz")
    parser.add_argument("--accept-page-change", action="store_true",
                        help="convert the drives named with --drive even though a page would read "
                             "differently; only with --drive, and the output says what changed")
    parser.add_argument("--backup-root", type=Path, default=None,
                        help="where the backups go (default: %%LOCALAPPDATA%%\\sim-coach-backups on "  # LOCAL FIX L37: a bare % crashed --help
                             "Windows, ~/.sim-coach-backups here — never inside the app folder)")
    args = parser.parse_args(argv)
    if args.accept_page_change and not args.drive:
        # LOCAL FIX L42: never a blanket permission — the person names the drives
        print("--accept-page-change needs --drive: name each drive whose change is accepted",
              file=sys.stderr)
        return 2

    from core.session import project_root, sessions_dir

    root = Path(args.root) if args.root is not None else sessions_dir()
    if not root.is_dir():
        print(f"no sessions folder at {root}", file=sys.stderr)
        return 2
    wanted = set(args.drive or [])
    folders = [path for path in drives(root) if not wanted or path.name in wanted]
    if wanted:
        missing = wanted - {path.name for path in folders}
        if missing:
            print(f"no such drive: {', '.join(sorted(missing))}", file=sys.stderr)
            return 2
    if not folders:
        print(f"{root} holds no drives")
        return 0
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base = Path(args.backup_root) if args.backup_root is not None else default_backup_root()
    backup_root = base / f"convert-{stamp}"
    try:                                       # a page cannot be rendered: nothing may be converted
        import core.serve                     # noqa: F401
    except Exception as exc:                   # pragma: no cover - a broken install
        print(f"the pages cannot be rendered in this install ({exc}): nothing was converted",
              file=sys.stderr)
        return 2
    print("Sim Coach — converting old drives to the new recording"
          f"{' (dry run: nothing is changed)' if args.dry_run else ''}")
    print(f"backup folder: {backup_root}")
    inside = _inside(backup_root, project_root())
    print("    outside the app folder" if not inside else
          "    inside the app folder: an install backup would copy it too — prefer --backup-root")
    print("    every drive is proved on a copy of itself before it is touched: its Report, Session")
    print("    and Lines (with the ideal) must read exactly as they do now")
    print()
    converted: list[str] = []
    empty: list[str] = []
    failed: list[tuple[str, list[str]]] = []
    total_before = total_after = 0
    for folder in folders:
        result = convert_drive(folder, backup_root=backup_root, dry_run=args.dry_run,
                               keep_stream=args.keep_stream,
                               accept_change=bool(args.accept_page_change and args.drive))
        if result.get("ok") and result.get("outcome") in ("converted", "would", "already"):
            before = result.get("before", 0)
            after = result.get("after", before)
            total_before += before
            total_after += after
            proved = len([lap for lap in result["laps"] if lap.get("ok")])
            if result.get("outcome") == "already":
                print(f"{folder.name}: already in the new format: nothing to do")
                continue
            elif result.get("outcome") == "would":
                print(f"{folder.name}: would convert {result.get('would', 0)} lap file(s) and prove "
                      f"its three pages first, {before / 1e6:.1f} MB now")
            else:
                converted.append(folder.name)
                kept = bool(result.get("had_stream")) and not result.get("stream_removed")
                print(f"{folder.name}: {proved} lap(s) converted and proved, "
                      f"{before / 1e6:.1f} MB -> {after / 1e6:.1f} MB"
                      f"{', stream kept' if kept else ''}"
                      + (", Report/Session/Lines and the History row unchanged"
                         if not result.get("accepted_change") else
                         ", ITS PAGES CHANGED (accepted): see the line below"))
            for note in result["notes"]:
                print(f"    {note}")
        elif result.get("outcome") == "empty":
            empty.append(folder.name)
            print(f"{folder.name}: nothing to convert: empty")
        else:
            failed.append((folder.name, list(result.get("notes") or []) + [
                f"{item['lap']}: {item['why']}" for item in result.get("failures") or []]))
            print(f"{folder.name}: NOT converted, left exactly as it was")
            for note in failed[-1][1]:
                print(f"    {note}")
    if not args.dry_run and total_before:
        print()
        print(f"{len(converted)} drive(s) converted: "
              f"{total_before / 1e6:.1f} MB -> {total_after / 1e6:.1f} MB "
              f"({100 * (1 - total_after / max(total_before, 1)):.0f} % smaller)")
        if Path(backup_root).is_dir():
            kept = sum(path.stat().st_size for path in Path(backup_root).rglob("*") if path.is_file())
            print(f"backup: {backup_root} ({kept / 1e6:.1f} MB) — delete it when the drives look right")
    if empty:
        print()
        print(f"{len(empty)} drive(s) empty: nothing to convert")
    if failed:
        print()
        print(f"{len(failed)} drive(s) could not be proved and were left untouched:")
        for name, notes in failed:
            print(f"    {name}: {notes[0] if notes else 'see above'}")
        return 1
    return 0


def _on_windows() -> bool:
    """Is this Windows? A function, not an `os.name` read, so a test can ask both branches here.

    `default_backup_root` has two answers and only one of them can be run on the machine that tests
    it. Monkeypatching `os.name` is not a way to ask the other: `pathlib` reads it too, so a
    `PosixPath` machine that is told it is Windows raises `NotImplementedError: cannot instantiate
    'WindowsPath'` the moment a path is joined. This one bit is the seam, and the test asks both
    (rig 2026-12-05: `test_convert_pages.py:256` failed on Windows because it asserted the POSIX
    answer everywhere).
    """
    return os.name == "nt"


def default_backup_root() -> Path:
    """Where the backups go when the driver does not say: **outside the app folder**, always.

    The old default was `<sessions>/../sim-coach-backups`, which on the rig is
    `D:\\sim-coach\\sim-coach-backups` — inside the install, so the install backup copied 1.5 GB of
    drive backups every time. `%LOCALAPPDATA%` is the rig's own suggestion and is on the SSD (`C:`),
    not on the 95 %-full HDD the game streams its track from.

    Two platforms, two names, and both are right: `%LOCALAPPDATA%\\sim-coach-backups` on Windows (the
    rig's step 7 read exactly that path) and `~/.sim-coach-backups` everywhere else. A dotted name is
    a POSIX convention; the Windows answer is the one `os.replace`-style tooling on that machine
    expects to see in `AppData`, and `test_the_backup_default_is_outside_the_app` pins both.
    """
    if _on_windows():
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / BACKUP_DIR
    return Path.home() / f".{BACKUP_DIR}"


def _inside(path: Path, parent: Path) -> bool:
    """Is `path` inside `parent`? (`Path.parts`, because a backslash is not an ancestor here.)"""
    try:
        Path(path).resolve().relative_to(Path(parent).resolve())
        return True
    except (ValueError, OSError):
        return False


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
