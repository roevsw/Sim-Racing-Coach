"""Import a session zip the driver picked on the page (G17) — the inverse of `ingest.export`.

Why this exists: `ingest.export` writes one zip per session so the driver can send it, and
`ingest.intake` can check a zip that came back — but nothing put a checked zip **into `sessions/`**,
so a session a friend shared could only be read with the command line and never appeared in History.
The Import button needs three properties that are cheap to state and expensive to get wrong later:

* **A damaged or foreign zip never reaches `sessions/`.** Nothing is written into the sessions root
  until the archive has been read whole (every member's CRC), the session folder has been rebuilt in
  a staging directory, and that copy has been checked against the format this build reads —
  `session.json` parses and is a session, the drive's **recording** is there (`raw.csv.gz`, or the
  lap files that carry it since G55 — `_check_recording`), and every lap file carries the canonical
  columns of CONTRACT §2 / Appendix A. A refusal is one sentence the page can draw, with a `kind` the
  server turns into a status code (`exists` → 409, everything else → 400).
* **An existing session is never overwritten or changed.** The name is the folder name the driver
  already sees in Files, so a clash is refused by name ("`<name>` is already in History") before
  anything is written; the archive is not "merged", not renamed behind their back, and no lap of theirs is
  replaced by one from the zip.
* **Nothing is sent anywhere.** The bytes go from the browser to 127.0.0.1 and into `sessions/`; this
  module opens no socket and `ingest.*` has no network code.

Two things the format itself decides, so they are not policy here:

* `session.inprogress` and `session.lock` are **dropped** from the archive if it carries them. An
  exported zip never does (see `ingest.export.members`), but a zip a person re-packed by hand can,
  and a marker makes the next start-up "repair" a session that was never interrupted (F5/§12).
* A zip holding more than one session is refused rather than half-imported: Export writes one
  session per archive, and a zip with two is not one of ours.

    python -m ingest.importer <zip> [--sessions sessions]
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import shutil
import struct
import sys
import time
import uuid
import zipfile
import zlib
from pathlib import Path
from typing import Any

from core import driver as core_driver
from core.contract import check_columns
from core.session import LAPS_DIR, RAW_CSV, SESSION_JSON, meta_from_dict, read_json
from ingest.lifecycle import MARKER
from ingest.lock import LOCK_NAME

#: 2 GiB. The rig's largest session is 79 MB and exports smaller; anything near this is not a
#: session zip, and reading it before refusing would cost the driver the wait.
MAX_ARCHIVE_BYTES = 2 * 1024 ** 3
#: LOCAL FIX L87 (security review 2026-12-12, finding 3): the zip's *unpacked* size and file count,
#: read from its own index before any member is read. The rig's largest drive is 90 MB in 30 files
#: (2026-12-12); a "zip bomb" — a small archive that unpacks to hundreds of gigabytes — would
#: otherwise be read in full by `testzip()` and written in full by `_extract`, filling the disk.
#: Python's reader stops each member at the size its index states, so the index bounds what is written.
MAX_UNPACKED_BYTES = 4 * 1024 ** 3
MAX_MEMBERS = 20_000

#: A session folder name is what History and the URL carry (§10), so it stays a plain file name.
#: `/ \ : * ? " < > |` are refused on Windows anyway, and control characters are never in a name
#: the recorder wrote (`core.contract.session_folder_name`).
_BAD_NAME = re.compile(r"[/\\:*?\"<>|\x00-\x1f]")

#: Members a re-packed zip may carry and a session must not have (see the module docstring).
_NOT_SESSION_DATA = (MARKER, LOCK_NAME)

#: A link inside an archive can point anywhere; an export only ever carries plain files and folders.
_LINK_MODE = 0o120000

#: What the refusal is about, so the server can pick a status code without reading the sentence.
DAMAGED, NOT_EXPORT, EXISTS = "damaged", "not_export", "exists"


class Refused(RuntimeError):
    """The import did not happen, and why — a sentence for the page, never a traceback.

    `kind` is for the server (`core.serve` maps `exists` to 409 and the rest to 400); the page shows
    `str(exc)` exactly as it is. Same idiom as `core.manage.Refused`, one field wider.
    """

    def __init__(self, sentence: str, kind: str = DAMAGED) -> None:
        super().__init__(sentence)
        self.kind = kind


def _refuse(why: str, kind: str = DAMAGED) -> Refused:
    return Refused(why, kind)


def upload_name(filename: str) -> str:
    """The name a picked file is called while it is checked — **display only**.

    The server writes the upload under this name so a refusal can quote the file the driver chose
    ("monza.zip: that file is not a zip") instead of a made-up one; the session folder is named from
    the zip's own `session.json` directory, never from this string, so nothing a browser reports can
    choose where files land.
    """
    text = re.sub(r"[\x00-\x1f]", "", str(filename or "")).replace("\\", "/")
    name = text.rsplit("/", 1)[-1].strip(" .")
    name = re.sub(r'[<>:"|?*]', "_", name)
    if not name:
        return "session.zip"
    if not name.lower().endswith(".zip"):
        name += ".zip"
    return name[:120]


def _for(archive: Path, why: str, kind: str = DAMAGED) -> Refused:
    return Refused(f"{archive.name}: {why}", kind)


def _clash(archive: Path, name: str) -> Refused:
    return _for(archive, f"a session called {name} is already in the sessions folder; nothing was imported and "
                         f"the session already there was not changed", EXISTS)


def _zip_members(zipped: zipfile.ZipFile, archive: Path) -> list[tuple[zipfile.ZipInfo, str]]:
    """Every file member, as `(info, posix name)`, refusing anything that could escape the folder.

    A `..` segment, an absolute path and a drive letter are all one defect: the archive would write
    outside the session folder it claims to hold. `ingest.intake.extract` skips such members; an
    import cannot skip them quietly and still promise "this zip holds a session", so it refuses.
    """
    out: list[tuple[zipfile.ZipInfo, str]] = []
    for info in zipped.infolist():
        name = info.filename.replace("\\", "/")       # a Windows zipper writes `folder\file`
        if not name or name.endswith("/"):
            continue                                  # a directory entry carries no data
        parts = name.split("/")
        if name.startswith("/") or ".." in parts or (len(name) > 1 and name[1] == ":"):
            raise _for(archive, f"the zip tries to write outside the session folder "
                                f"({info.filename}); nothing was imported")
        if (info.external_attr >> 16) & 0o170000 == _LINK_MODE:
            raise _for(archive, f"the zip carries a link ({info.filename}); a Sim Coach export "
                                f"never does, so nothing was imported")
        out.append((info, name))
    return out


def _session_root(names: list[str], archive: Path) -> str:
    """The one directory inside the archive that holds `session.json`."""
    holders = sorted({name.rsplit("/", 1)[0] for name in names
                      if name == SESSION_JSON or name.endswith("/" + SESSION_JSON)})
    if not holders:
        raise _for(archive, f"this is not a Sim Coach export: no {SESSION_JSON} inside it (an "
                            f"export made by the Export button always has one); nothing was imported",
                   NOT_EXPORT)
    if len(holders) > 1:
        listed = ", ".join(holder or "(top level)" for holder in holders)
        raise _for(archive, f"this zip holds {len(holders)} sessions ({listed}); Export writes one "
                            f"session per zip, so nothing was imported — unzip it and import them "
                            f"one at a time", NOT_EXPORT)
    root = holders[0]
    if not root or "/" in root:
        raise _for(archive, f"the {SESSION_JSON} is not inside a session folder "
                            f"({root or 'top level'}); nothing was imported", NOT_EXPORT)
    if _BAD_NAME.search(root):
        raise _for(archive, f"{root!r} cannot be a session folder name; nothing was imported",
                   NOT_EXPORT)
    return root


def _extract(zipped: zipfile.ZipFile, members: list[tuple[zipfile.ZipInfo, str]], root: str,
             target: Path) -> tuple[int, list[str]]:
    """Write the session's members under `target`; returns `(files written, names dropped)`."""
    target.mkdir(parents=True, exist_ok=True)
    written, dropped = 0, []
    prefix = root + "/"
    for info, name in members:
        if not name.startswith(prefix):
            continue                                  # a sibling directory in the same archive
        relative = name[len(prefix):]
        if relative in _NOT_SESSION_DATA:
            dropped.append(relative)                  # see the module docstring
            continue
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        with zipped.open(info) as source, destination.open("wb") as out:
            shutil.copyfileobj(source, out, 1024 * 1024)
        written += 1
    return written, dropped


def _check_header(path: Path, *, raw: bool) -> None:
    """The first line of one CSV must be the canonical header (CONTRACT §2 / Appendix A)."""
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8", newline="") as handle:
            header = handle.readline()
    else:
        with path.open("r", encoding="utf-8", newline="") as handle:
            header = handle.readline()
    columns = header.rstrip("\r\n").split(",")
    if not columns or columns == [""]:
        raise ValueError(f"{path.name} is empty")
    check_columns(columns, raw=raw)


def _check_record_header(path: Path) -> None:
    """The header of one lap **record** (`laps/columns.py`, magic `SCC2`) — what a CSV's first line is.

    Since G55 the lap file is a record, and a converted drive has no `raw.csv.gz` at all, so the zip a
    drive exports carries `laps/lap_NNN.colz` beside the rendered text (rig 2026-12-06: the
    converted drive's Export could not be Imported back). `_check_header` reads a *line*; a record has
    none, and opened as text it fails as "damaged". The record's first line is this: the magic, a
    4-byte little-endian header length and a JSON column table (`laps.columns._record_header`). Only
    that header is read — the rows are the analysis's business, exactly as for a text lap — and the
    two facts the readers themselves refuse on are checked: the version, and the canonical columns.
    """
    from laps import columns as lap_columns

    magic = lap_columns.RECORD_MAGIC
    with path.open("rb") as handle:
        start = handle.read(len(magic) + 4)
        if len(start) < len(magic) + 4 or not start.startswith(magic):
            raise ValueError(f"{path.name} is not a lap record (it does not begin {magic!r})")
        (length,) = struct.unpack_from("<I", start, len(magic))
        if not 0 < length <= 1 << 20:            # a header is a few hundred bytes; a bad length is damage
            raise ValueError(f"{path.name} names a {length}-byte header, which no record has")
        payload = handle.read(length)
    if len(payload) != length:
        raise ValueError(f"{path.name} stops inside its header")
    try:
        header = json.loads(payload.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError(f"{path.name} has no readable record header ({exc})") from exc
    if not isinstance(header, dict):
        raise ValueError(f"{path.name}'s record header is not an object")
    if int(header.get("version") or 0) != lap_columns.RECORD_VERSION:
        raise ValueError(f"{path.name} is record version {header.get('version')!r}, this build reads "
                         f"version {lap_columns.RECORD_VERSION}")
    entries = header.get("columns")
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"{path.name}'s record header has no column table")
    check_columns([str(entry.get("name")) for entry in entries if isinstance(entry, dict)],
                  raw=False)


def _check_recording(folder: Path) -> None:
    """The drive's **recording** must be in the folder: the stream, or the laps that carry it since G55.

    This is the check that made a converted drive's own Export unimportable (rig 2026-12-06): the
    predicate asked for `raw.csv.gz` alone, and a converted drive has none — `ingest.convert` removes
    an intact stream once the record holds its rows. The record **is** the recording (the driver's
    decision, 2026-12-03; `ingest.export` renders every record to `laps/lap_NNN.csv` on Export), and
    `core.session.is_drive` — the rule History, the PB and the ideal already list a drive by — has
    accepted either shape since the rig's L21. So the importer asks the same question, and the folder
    it lets through is exactly a folder the app lists.

    A session with neither is an empty one (opened, then ended before a lap landed) and stays refused:
    it would appear in History with nothing to open, which is what this refusal is for. A partly
    written folder is refused with it, because the staging folder is only checked — and only then
    moved into `sessions/` — as a whole.

    The lap **files** are `laps.columns.lap_files`, not the directory listing `is_drive` uses: that
    answers "is one lap of this drive readable", which is what the pages need, and a `laps/` holding
    only a leftover `.tmp` or another lap's store is not a recording.
    """
    from laps import columns as lap_columns

    raw = folder / RAW_CSV
    lap_files = lap_columns.lap_files(folder / LAPS_DIR)
    if not raw.is_file() and not lap_files:
        raise _refuse(f"no {RAW_CSV} and no lap file in {LAPS_DIR}/, and the app lists only sessions "
                      f"that carry their recording", NOT_EXPORT)
    if raw.is_file():
        try:
            _check_header(raw, raw=True)
        except (OSError, EOFError, zlib.error, ValueError) as exc:
            raise _refuse(f"{RAW_CSV} is damaged or not a Sim Coach recording ({exc})") from exc
    for path in lap_files:
        try:
            if path.suffix == lap_columns.STORE_SUFFIX and lap_columns.is_record(path):
                _check_record_header(path)
            else:
                _check_header(path, raw=False)
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            raise _refuse(f"{LAPS_DIR}/{path.name} is damaged or not a Sim Coach lap file ({exc})"
                          ) from exc


def check_session_folder(folder: Path, archive: Path | None = None) -> dict[str, Any]:
    """Is this extracted folder a session this build can read? Returns its `session.json`.

    The checks are the ones that make the promise true — "it appears in History and opens in all four
    tabs like the driver's own" — and each one is cheap: `session.json` is parsed and its format
    version honoured (`core.session.meta_from_dict`, which also refuses a session written by a newer
    build with a sentence), the recording is there in either of its shapes (`_check_recording`), and
    only the **header** of `raw.csv.gz` and of every lap file — a first line, or a record's header
    block — is read for the canonical columns. The rows are the analysis's business, not the
    importer's.
    """
    name = archive.name if archive is not None else folder.name

    def bad(why: str, kind: str = DAMAGED) -> Refused:
        return _refuse(f"{name}: {why} — nothing was imported", kind)

    meta_path = folder / SESSION_JSON
    if not meta_path.is_file():
        raise bad(f"no {SESSION_JSON}, so this is not a Sim Coach session", NOT_EXPORT)
    try:
        payload = read_json(meta_path)
    except (OSError, ValueError) as exc:
        raise bad(f"{SESSION_JSON} cannot be read ({type(exc).__name__}: {exc})") from exc
    if not isinstance(payload, dict):
        raise bad(f"{SESSION_JSON} is not a JSON object")
    if "format_version" not in payload:
        raise bad(f"{SESSION_JSON} carries no format_version, so Sim Coach did not write it",
                  NOT_EXPORT)
    laps = payload.get("laps")
    if not isinstance(laps, list):
        raise bad(f"{SESSION_JSON} has no lap list", NOT_EXPORT)
    for lap in laps:
        if not isinstance(lap, dict) or "number" not in lap:
            raise bad(f"{SESSION_JSON} has a lap entry with no number")
    try:
        meta_from_dict(payload)                       # a newer format_version refuses itself here
    except (TypeError, ValueError) as exc:
        raise bad(f"{SESSION_JSON} cannot be read ({exc})") from exc

    try:
        _check_recording(folder)              # the stream, or the lap files that carry it since G55
    except Refused as exc:                    # already one sentence with its kind; add the file's name
        raise bad(str(exc), exc.kind) from exc
    return payload


def _move_into_place(source: Path, target: Path, *, attempts: int = 20,
                     delay_s: float = 0.02) -> None:
    """`os.rename` the staged folder, retrying the Windows refusals the project already knows (F6).

    A directory rename on Windows is refused while any handle holds the destination (Explorer's
    preview pane, Defender) — the same rule `core.session._replace_with_retry` documents — and a
    rename to an existing name fails outright, which is the answer wanted here: a name clash is never
    resolved by overwriting. On one volume the rename is atomic.
    """
    last: OSError | None = None
    for attempt in range(attempts):
        try:
            os.rename(source, target)
            return
        except FileExistsError:
            raise
        except OSError as exc:                       # PermissionError on Windows: retry a moment
            last = exc
            if attempt + 1 < attempts:
                time.sleep(delay_s)
    if last is not None:
        raise last


def import_session(archive: Path, sessions_dir: Path, *,
                   staging_dir: Path | None = None, driver: str = "") -> dict[str, Any]:
    """Validate `archive` and install its one session into `sessions_dir`. Raises `Refused`.

    The order is the promise: read the whole archive (the CRC of every member), refuse a name that is
    already in History, rebuild the folder in `staging_dir`, check the rebuilt copy, and only then
    rename it into place. A refusal leaves `sessions_dir` exactly as it was and removes its staging.

    `driver` is whose drive the person importing says it is: recorded beside the drive in
    `driver.json` (`core.driver`) — never in `session.json`, so the drive's stored records stay this
    build's answer. Empty keeps a name the archive itself carries; a named archive and no name given
    stays that driver's; an archive that carries a `driver.json` which cannot be read is refused
    rather than imported as the owner's.
    """
    archive = Path(archive)
    sessions_dir = Path(sessions_dir)
    if not archive.is_file():
        raise Refused(f"no such file: {archive}", DAMAGED)
    name_problem = core_driver.problem(driver)
    if name_problem is not None:
        raise _for(archive, f"{name_problem}; nothing was imported")
    size = archive.stat().st_size
    if size == 0:
        raise _for(archive, "the file is empty; nothing was imported")
    if size > MAX_ARCHIVE_BYTES:
        raise _for(archive, f"the file is {size / 1024 ** 3:.1f} GB, larger than any session; "
                            f"nothing was imported")

    staging = (Path(staging_dir) if staging_dir is not None
               else sessions_dir.parent / ".scratch" / "incoming")
    work = staging / f"import-{uuid.uuid4().hex}"
    try:
        try:
            with zipfile.ZipFile(archive) as zipped:
                members = _zip_members(zipped, archive)
                # LOCAL FIX L87: the bomb check comes before anything is read or written
                if len(members) > MAX_MEMBERS:
                    raise _for(archive, f"the zip holds {len(members):,} files, more than any session "
                                        f"(at most {MAX_MEMBERS:,}); nothing was imported")
                unpacked = sum(int(info.file_size) for info, _name in members)
                if unpacked > MAX_UNPACKED_BYTES:
                    raise _for(archive, f"the zip would unpack to {unpacked / 1024 ** 3:.1f} GB, larger "
                                        f"than any session (at most {MAX_UNPACKED_BYTES / 1024 ** 3:.0f} "
                                        f"GB); nothing was imported")
                root = _session_root([name for _info, name in members], archive)
                if (sessions_dir / root).exists():
                    raise _clash(archive, root)
                try:
                    broken = zipped.testzip()          # reads every member: it must be whole
                except (zipfile.BadZipFile, zlib.error, EOFError, OSError) as exc:
                    raise _for(archive, f"the zip is damaged ({type(exc).__name__}: {exc}); "
                                        f"nothing was imported") from exc
                if broken is not None:
                    raise _for(archive, f"the zip is damaged ({broken} fails its checksum); nothing "
                                        f"was imported")
                written, dropped = _extract(zipped, members, root, work / root)
        except zipfile.BadZipFile as exc:
            raise _for(archive, f"that file is not a zip ({exc}); nothing was imported",
                       NOT_EXPORT) from exc
        except (zipfile.LargeZipFile, NotImplementedError) as exc:
            raise _for(archive, f"this zip cannot be read ({exc}); nothing was imported") from exc
        except OSError as exc:
            raise _for(archive, f"could not read the zip ({exc}); nothing was imported") from exc

        payload = check_session_folder(work / root, archive)
        if not written:
            raise _for(archive, "the zip holds no files for its session; nothing was imported")
        # the name the driver gave is recorded beside the drive, in `driver.json` — never in
        # `session.json`. An empty name keeps the one the archive carried (a shared drive keeps its
        # driver) and leaves an owner's own drive without a sidecar; a name file the archive carried
        # but that cannot be read is refused instead of becoming the owner's.
        chosen_driver = core_driver.clean(driver)
        if chosen_driver:
            had_driver_file = (work / root / core_driver.DRIVER_JSON).is_file()
            try:
                core_driver.write(work / root, chosen_driver)
            except OSError as exc:
                raise _for(archive, f"the driver name could not be written beside the session ({exc}); "
                                    f"nothing was imported") from exc
            if not had_driver_file:
                written += 1
        else:
            chosen_driver, why = core_driver.read(work / root)
            if why:
                raise _for(archive, f"{why}; nothing was imported")
        target = sessions_dir / root
        try:
            _move_into_place(work / root, target)
        except FileExistsError as exc:
            raise _clash(archive, root) from exc
        except OSError as exc:
            raise _for(archive, f"could not move the session into place ({exc}); nothing was "
                                f"imported") from exc
    finally:
        shutil.rmtree(work, ignore_errors=True)
        try:
            staging.rmdir()               # only when empty: never take a driver's own directory
        except OSError:
            pass

    laps = [lap for lap in payload.get("laps") or [] if isinstance(lap, dict)]
    total = sum(path.stat().st_size for path in target.rglob("*") if path.is_file())
    whose = f", driver {chosen_driver}" if chosen_driver else ""
    sentence = (f"imported {root} — {len(laps)} lap(s), {written} file(s), "
                f"{total / 1048576:.1f} MB{whose}; it is in History")
    if dropped:
        sentence += f" ({', '.join(sorted(dropped))} left out)"
    return {"session": root, "path": str(target), "files": written, "bytes": total,
            "laps": len(laps), "driver": chosen_driver, "dropped": sorted(dropped),
            "sentence": sentence}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="ingest.importer",
                                     description="Import a session zip made by Export.")
    parser.add_argument("archive", type=Path)
    parser.add_argument("--sessions", type=Path, default=None,
                        help="where the sessions live (default sessions/)")
    parser.add_argument("--driver", default="",
                        help="whose drive it is (empty: keep the name the zip carries, or the owner)")
    args = parser.parse_args(argv)
    sessions_dir = args.sessions
    if sessions_dir is None:
        from core.session import sessions_dir as default_sessions_dir

        sessions_dir = default_sessions_dir()
    try:
        result = import_session(args.archive, sessions_dir, driver=args.driver)
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    print(result["sentence"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
