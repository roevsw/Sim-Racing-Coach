"""Back up everything and restore it on another PC, with every file's time kept to the nanosecond.

**Why a format of our own.** A stored answer is tied to the files it was made from by their size and
their modification time in nanoseconds: `laps.facts.drive_key` compares a drive's `session.json`,
its stream and every lap file that way, and each facts record carries its lap file's own
`(size, mtime_ns)` fingerprint. An ordinary zip keeps a file's time only to **two seconds** (the DOS
date and time in its header, and Python's `zipfile.extractall` writes the moment of extraction), so
a zip restored on a new PC would look to Sim Coach like a folder whose files had all changed, and the
first page would rebuild every drive's answers — the very cost this feature exists to avoid. The
archive therefore carries its own `manifest.json` beside the files: every file's exact size,
modification time in nanoseconds and SHA-256, and every folder's modification time too (the `laps`
folder's stamp is part of a kept ideal answer). Restore writes each file with `os.utime(ns=...)` and
then checks size and time again, plus every drive's stored record against `laps.facts.drive_key`.

**What is in the archive** — everything the app keeps for the driver under its folder:

* `sessions/` — every drive, byte for byte, except the claim a running process holds (`session.lock`)
  and a stray temporary write (`*.tmp`). While a drive is **being recorded** no backup is made. A drive
  that was left unfinished (`session.inprogress` with no recorder behind it; the next start repairs it)
  is left out, named in the manifest and in the sentence the page prints, and the rest is backed up.
* `.cache/` — the stored answers: each lap's facts and each drive's record (`facts`), the stored
  ideal laps (`ideal`), the measured sector grids (`theory`), the reader's answers (`verdicts`), the
  kept Session-tab series (`series`) and the kept ideal chunks (`ideal-chunk`). Restored with their
  exact times, so a restore at the same folder path reads them back instead of rebuilding anything,
  and a restore at another path still matches the identity-keyed records (the facts store and the
  drive records are named by the drive's own name and date, not by a folder path).
* `exports/` — the session zips the driver exported, when the folder exists.
* `duels/` — the duel files the driver imported (one self-contained file per duel), when the
  folder exists.
* `overlay-settings.json`, `target-times.json`, `friend-reference.json`, `profiles.json`,
  `spoken-cues.json`, `leaderboard.json`, `duel-settings.json` and `thinning.json` — the driver's
  overlay choice, target lap times, friend's laps, driver profiles, the spoken cue switches, the
  leaderboard and badge switches, the switch for duels by file and the clean-up's log.
* `track-data/` — the corner names and track data in `analysis/data`, which the track tool adds to. A
  restore only adds files this PC does not have: the ones Sim Coach ships with stay this install's own.

**What is left out, and said so in the manifest and on the page:** `.cache/warm` (a sweep's claim on
this PC's folder belongs to a running process) and `.cache/second_screen` (the phone pairing token
and the TLS certificate belong to this PC's network address; pair the phone again after a restore).
The manifest names both under `excluded` so the copy says what it does not hold.

**The check.** `verify_backup` re-opens the archive, reads every member and compares its size and
SHA-256 with the manifest, refuses an unlisted file, a missing file and any path that leaves the
app folder. `backup_everything` runs that check on the file it just wrote and also re-stats every
source file after reading it (a file that changed while it was being copied is an error, never a
quiet half copy). `restore_backup` verifies the archive first, writes into a staging folder inside
the target's state root, hashes every extracted file before moving it into place, refuses to write
over drives that are already there unless `replace=True`, and then checks every restored file's
size and `st_mtime_ns` and every drive record's key (`laps.facts.record_state`).

    python -m core.backup backup [--out DIR]
    python -m core.backup verify FILE
    python -m core.backup restore FILE [--replace]

The command-line tool is what a new PC needs before the app is started: install Sim Coach, copy the
backup file across, run `restore`, then start the app. The Backup page (`/backup`) is the same two
actions behind one button each.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import shutil
import sys
import tempfile
import time
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence

from core import state
from core.session import _replace_with_retry, project_root

__all__ = [
    "FORMAT",
    "SUFFIX",
    "BACKUPS_DIR",
    "BackupError",
    "BackupRefused",
    "backup_everything",
    "verify_backup",
    "restore_backup",
    "list_backups",
    "resolve_backup",
    "page_body",
    "clear_caches",
    "main",
]

#: The manifest's own name and format tag. A future format changes the tag and a reader refuses it
#: rather than guessing at fields it does not know.
FORMAT = "sim-coach-backup/1"
MANIFEST = "manifest.json"
#: Our own suffix on purpose: a zip tool unpacks an ordinary zip without the nanosecond times, and an
#: archive that was unpacked by Explorer and copied back would be a folder whose files all look
#: changed. Restore it with Sim Coach (page or `python -m core.backup restore`), never by unpacking.
SUFFIX = ".scbackup"
BACKUPS_DIR = "backups"
#: Already-compressed files are stored, not deflated again (the same choice `ingest.export` makes).
STORED_SUFFIXES = (".gz", ".colz", ".scb", ".zip", ".png", ".jpg", ".jpeg")
#: The cache folders that are about this PC or this moment, not data to carry to another PC.
EXCLUDED_CACHE = {
    "warm": "a warm-up's claim on this PC's folder belongs to a running process",
    "second_screen": "the phone pairing token and certificate belong to this PC's network address",
}
#: The driver's own small settings files beside `sessions/` and `.cache/`.
SETTINGS_FILES = ("overlay-settings.json", "target-times.json", "friend-reference.json",
                  "profiles.json", "owner-name.json", "thinning.json", "spoken-cues.json", "leaderboard.json",
                  "duel-settings.json")
#: Where `analysis/data` is kept in an archive (`tracks_folder`).
TRACKS = "track-data"
#: A claim on a folder (`ingest.lock`), not session data: never carried into an archive.
CLAIM_NAME = "session.lock"
MARKER_NAME = "session.inprogress"
#: Why a drive the recorder never closed is not in an archive.
UNFINISHED = "this drive was left unfinished; start Sim Coach once to repair it, then back up again"
#: The zip's own header time: fixed, so two backups of one unchanged tree differ only by their
#: manifest's creation stamp and not by whatever clock the zip header happened to see.
FIXED_TIME = (1980, 1, 1, 0, 0, 0)
CHUNK = 1 << 20


class BackupError(RuntimeError):
    """A backup, check or restore that did not happen, with one sentence a person can read."""


class BackupRefused(BackupError):
    """The state on disk refuses the request: a drive is being recorded, or the target is not empty."""


def _human_bytes(size: float) -> str:
    value = float(size)
    for unit in ("B", "kB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe_logical(name: str) -> bool:
    """Is `name` a relative path inside the app folder that cannot escape from it?"""
    if not name or name.startswith("/") or "\\" in name or ":" in name:
        return False
    parts = name.split("/")
    return all(part not in ("", ".", "..") for part in parts)


def _allowed_logical(name: str) -> bool:
    """Is `name` a path this format carries: drives, the store, exports, or the two settings?"""
    if not _safe_logical(name):
        return False
    if name in SETTINGS_FILES or name in ("exports", "duels"):
        return True
    if name.startswith(TRACKS + "/"):
        # data the analysis reads, never anything the app would run
        return name.endswith(".json")
    return any(name.startswith(prefix) for prefix in ("sessions/", ".cache/", "exports/",
                                                       "duels/"))


def tracks_folder() -> Path:
    """`analysis/data` of this install: the corner-name tables and what the track tool fetched."""
    return project_root() / "analysis" / "data"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while True:
            block = handle.read(CHUNK)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


# ------------------------------------------------------------------------------------------------
# What goes into an archive
# ------------------------------------------------------------------------------------------------


def _walk(root: Path, logical: str, *, skip_dirs: Iterable[str] = (),
          skip_files: Iterable[str] = ()) -> Iterator[dict[str, Any]]:
    """`{"path", "kind", "source"}` for every folder and regular file under `root`, sorted.

    A folder in `skip_dirs` is left out whole and named by the caller (nothing is silently gone).
    Symlinks are not followed: an archive of a drive is the bytes the recorder wrote in that drive.
    """
    root = Path(root)
    if not root.is_dir():
        return iter(())
    skip = set(skip_dirs)
    skip_names = set(skip_files)
    items: list[dict[str, Any]] = []
    for current, dirnames, filenames in os.walk(root):
        here = Path(current)
        if here == root:
            dirnames[:] = [name for name in dirnames if name not in skip]
        else:
            rel_dir = here.relative_to(root).as_posix()
            items.append({"path": f"{logical}/{rel_dir}", "kind": "dir", "source": here})
        dirnames[:] = sorted(name for name in dirnames
                             if not (here / name).is_symlink())
        for name in sorted(filenames):
            path = here / name
            if path.is_symlink() or not path.is_file():
                continue
            if name in skip_names or name == CLAIM_NAME or name.endswith(".tmp"):
                continue
            rel = path.relative_to(root).as_posix()
            items.append({"path": f"{logical}/{rel}", "kind": "file", "source": path})
    items.sort(key=lambda item: item["path"])
    return iter(items)


def _collect(sessions_dir: Path, state_root: Path, exports_dir: Path | None,
             tracks_dir: Path | None = None) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Every `(logical, kind, source)` the archive carries, and every folder it leaves out and why."""
    sessions_dir = Path(sessions_dir)
    state_root = Path(state_root)
    entries: list[dict[str, Any]] = []
    excluded: list[dict[str, str]] = []
    if sessions_dir.is_dir():
        for folder in sorted(sessions_dir.iterdir(), key=lambda item: item.name):
            if not folder.is_dir() or folder.is_symlink() or folder.name.startswith("."):
                continue
            if (folder / MARKER_NAME).exists():
                from ingest import lifecycle

                if lifecycle.is_recording(folder):
                    raise BackupRefused(f"{folder.name} is being recorded now; back up after the "
                                        f"drive has ended, and nothing was written")
                excluded.append({"path": f"sessions/{folder.name}", "why": UNFINISHED})
                continue
            entries.extend(_walk(folder, f"sessions/{folder.name}"))
            # the drive folder's own stamp (its `laps` folder is inside and walked above)
            entries.append({"path": f"sessions/{folder.name}", "kind": "dir", "source": folder})
    cache = state_root / ".cache"
    if cache.is_dir():
        for name in sorted(item.name for item in cache.iterdir()
                           if item.is_dir() and not item.is_symlink()):
            if name in EXCLUDED_CACHE:
                if any((cache / name).iterdir()):
                    excluded.append({"path": f".cache/{name}", "why": EXCLUDED_CACHE[name]})
                continue
            entries.extend(_walk(cache / name, f".cache/{name}"))
            entries.append({"path": f".cache/{name}", "kind": "dir", "source": cache / name})
    if exports_dir is not None and Path(exports_dir).is_dir():
        exports = Path(exports_dir)
        entries.extend(_walk(exports, "exports"))
        entries.append({"path": "exports", "kind": "dir", "source": exports})
    duels_dir = state_root / "duels"
    if duels_dir.is_dir():
        entries.extend(_walk(duels_dir, "duels"))
        entries.append({"path": "duels", "kind": "dir", "source": duels_dir})
    if tracks_dir is not None and Path(tracks_dir).is_dir():
        entries.extend(entry for entry in _walk(Path(tracks_dir), TRACKS)
                       if entry["kind"] == "file" and entry["path"].endswith(".json"))
    for name in SETTINGS_FILES:
        path = state_root / name
        if path.is_file() and not path.is_symlink():
            entries.append({"path": name, "kind": "file", "source": path})
    # one entry per path, folders before their contents, files last: the order the manifest and the
    # archive both use, so two backups of one unchanged tree list the same bytes
    unique: dict[str, dict[str, Any]] = {}
    for entry in entries:
        unique[entry["path"]] = entry
    ordered = sorted(unique.values(), key=lambda item: (item["path"].count("/"), item["path"]))
    return ordered, excluded


def _refuse_while_recording(sessions_dir: Path) -> None:
    """Stop a backup when a drive has begun since it started: the copy would work beside the recorder."""
    from ingest import lifecycle

    try:
        markers = list(Path(sessions_dir).glob(f"*/{MARKER_NAME}"))
    except OSError:
        return
    for marker in markers:
        if lifecycle.is_recording(marker.parent):
            raise BackupRefused(f"{marker.parent.name} is being recorded now; back up after the "
                                f"drive has ended, and nothing was written")


def _drives_in(entries: Sequence[Mapping[str, Any]]) -> int:
    """How many drive folders the entries name (`sessions/<drive>`)."""
    return len({entry["path"].split("/")[1] for entry in entries
                if entry["kind"] == "dir" and str(entry["path"]).startswith("sessions/")
                and len(str(entry["path"]).split("/")) == 2})


def _member_info(name: str, suffix: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=FIXED_TIME)
    info.create_system = 3                    # Unix attributes: the same bytes on every host
    info.external_attr = 0o644 << 16
    info.compress_type = (zipfile.ZIP_STORED if suffix.lower() in STORED_SUFFIXES
                          else zipfile.ZIP_DEFLATED)
    return info


def backup_everything(sessions_dir: str | Path, state_root: str | Path, *,
                      exports_dir: str | Path | None = None,
                      out_dir: str | Path | None = None,
                      name: str | None = None,
                      tracks_dir: str | Path | None = None,
                      app_version: str | None = None,
                      now: datetime | None = None) -> dict[str, Any]:
    """Write one archive of everything, check the copy, and describe what it holds.

    Raises `BackupRefused` while a drive is being recorded (and writes nothing), `BackupError` for any failure of the copy or its check. The archive lands as
    `<out_dir>/<name>.scbackup` through a temporary file and `os.replace`, so a failed backup never
    leaves a half archive under the name a driver would pick.
    """
    sessions_dir = Path(sessions_dir)
    state_root = Path(state_root)
    exports = Path(exports_dir) if exports_dir is not None else state_root / "exports"
    out = Path(out_dir) if out_dir is not None else state_root / BACKUPS_DIR
    moment = now or datetime.now(timezone.utc)
    explicit_name = name is not None
    if name is None:
        name = f"sim-coach-backup-{moment.strftime('%Y-%m-%d_%H%M%S')}{SUFFIX}"
    name = str(name)
    if not name or "/" in name or "\\" in name or ":" in name or name in (".", ".."):
        raise BackupError(f"{name!r} is not a file name a backup can have; nothing was written")
    if not name.endswith(SUFFIX):
        name += SUFFIX

    entries, excluded = _collect(sessions_dir, state_root, exports,
                                 Path(tracks_dir) if tracks_dir is not None else None)
    files = [entry for entry in entries if entry["kind"] == "file"]
    dirs = [entry for entry in entries if entry["kind"] == "dir"]
    out.mkdir(parents=True, exist_ok=True)
    final = out / name
    if explicit_name is False:
        # two backups in one second never overwrite one another: the second gets -2, -3, …
        stem = final.name[:-len(SUFFIX)] if final.name.endswith(SUFFIX) else final.name
        index = 2
        while final.exists():
            final = out / f"{stem}-{index}{SUFFIX}"
            index += 1
    temporary = final.with_name(final.name + ".tmp")
    manifest_files: list[dict[str, Any]] = []
    manifest_dirs: list[dict[str, Any]] = []
    total = 0
    try:
        with zipfile.ZipFile(temporary, "w", allowZip64=True) as zipped:
            for entry in dirs:
                try:
                    stat = entry["source"].stat()
                except OSError as exc:
                    raise BackupError(f"a folder could not be read while backing up: {exc}") from exc
                manifest_dirs.append({"path": entry["path"], "kind": "dir",
                                      "mtime_ns": int(stat.st_mtime_ns)})
            looked = time.monotonic()
            for entry in files:
                if time.monotonic() - looked >= 1.0:
                    _refuse_while_recording(sessions_dir)
                    looked = time.monotonic()
                source: Path = entry["source"]
                try:
                    before = source.stat()
                except OSError as exc:
                    raise BackupError(f"a file could not be read while backing up: {exc}") from exc
                digest = hashlib.sha256()
                info = _member_info(entry["path"], source.suffix)
                try:
                    with source.open("rb") as reader, zipped.open(
                            info, "w", force_zip64=before.st_size >= (1 << 31) - 1) as writer:
                        while True:
                            block = reader.read(CHUNK)
                            if not block:
                                break
                            digest.update(block)
                            writer.write(block)
                    after = source.stat()
                except OSError as exc:
                    raise BackupError(f"a file could not be copied while backing up: {exc}") from exc
                if (int(before.st_size), int(before.st_mtime_ns)) != (
                        int(after.st_size), int(after.st_mtime_ns)):
                    raise BackupError(
                        f"{entry['path']} changed while it was being copied; nothing was saved — "
                        f"try again when the app is quiet"
                    )
                manifest_files.append({
                    "path": entry["path"], "kind": "file", "size": int(before.st_size),
                    "mtime_ns": int(before.st_mtime_ns), "sha256": digest.hexdigest(),
                })
                total += int(before.st_size)
            manifest = {
                "format": FORMAT,
                "created_utc": _stamp(moment),
                "app_version": app_version,
                "root": "Sim Coach",
                "excluded": excluded,
                "counts": {"files": len(manifest_files), "dirs": len(manifest_dirs),
                           "bytes": total, "drives": _drives_in(dirs)},
                "dirs": manifest_dirs,
                "files": manifest_files,
            }
            zipped.writestr(_member_info(MANIFEST, ".json"),
                            json.dumps(manifest, indent=1, sort_keys=True) + "\n")
        _replace_with_retry(temporary, final)
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise

    check = verify_backup(final)
    if not check.get("ok"):
        raise BackupError("the backup was written but did not pass its check: "
                          + "; ".join(check.get("problems") or ["unknown reason"]))
    drives = int(check.get("drives") or 0)
    sentence = (f"Backed up {drives} drive{'s' if drives != 1 else ''}, "
                f"{check['files']} file{'s' if check['files'] != 1 else ''}, "
                f"{_human_bytes(check['bytes'])} to {final.name}; the copy was checked and matches.")
    unfinished = [row["path"].split("/", 1)[1] for row in excluded if row["why"] == UNFINISHED]
    if unfinished:
        sentence += (f" NOT in it: {', '.join(unfinished)} — left unfinished; start Sim Coach once to "
                     f"repair {'it' if len(unfinished) == 1 else 'them'}, then back up again.")
    return {
        "ok": True, "name": final.name, "path": str(final), "bytes": int(final.stat().st_size),
        "files": check["files"], "dirs": check["dirs"], "drives": drives,
        "created_utc": check.get("created_utc"), "excluded": excluded,
        "verified": check, "sentence": sentence,
    }


# ------------------------------------------------------------------------------------------------
# Checking a copy
# ------------------------------------------------------------------------------------------------


def _read_manifest(archive: Path) -> dict[str, Any]:
    """The archive's manifest, or `BackupError` saying why this is not a Sim Coach backup."""
    try:
        with zipfile.ZipFile(archive, "r") as zipped:
            try:
                raw = zipped.read(MANIFEST)
            except KeyError as exc:
                raise BackupError(f"{Path(archive).name} has no backup manifest; it is not a Sim "
                                  f"Coach backup") from exc
    except zipfile.BadZipFile as exc:
        raise BackupError(f"{Path(archive).name} is not a readable backup archive: {exc}") from exc
    except OSError as exc:
        raise BackupError(f"{Path(archive).name} could not be opened: {exc}") from exc
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise BackupError(f"{Path(archive).name} has a manifest that cannot be read: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        found = manifest.get("format") if isinstance(manifest, dict) else type(manifest).__name__
        raise BackupError(f"{Path(archive).name} is a backup of format {found!r}; this build reads "
                          f"{FORMAT!r}")
    return manifest


def verify_backup(archive: str | Path) -> dict[str, Any]:
    """Check that an archive is complete: every file present, sized and hashed as its manifest says.

    Returns `{"ok": bool, "problems": [...], ...}`; a file that is not a readable archive at all
    raises `BackupError`. Every file is read, so a damaged entry is caught by its CRC as well
    as by the manifest's SHA-256.
    """
    archive = Path(archive)
    manifest = _read_manifest(archive)
    problems: list[str] = []
    files = manifest.get("files")
    dirs = manifest.get("dirs")
    if not isinstance(files, list) or not isinstance(dirs, list):
        return {"ok": False, "problems": ["the manifest has no file list"],
                "format": manifest.get("format")}
    listed: dict[str, dict[str, Any]] = {}
    for entry in list(dirs) + list(files):
        if not isinstance(entry, dict):
            problems.append("a manifest entry is not an object")
            continue
        name = str(entry.get("path") or "")
        if not _allowed_logical(name):
            problems.append(f"{name or 'an entry'} is not a path Sim Coach keeps")
            continue
        if name in listed:
            problems.append(f"{name} is listed twice")
            continue
        kind = entry.get("kind")
        if kind not in ("file", "dir"):
            problems.append(f"{name} is neither a file nor a folder")
            continue
        if kind == "file":
            if not isinstance(entry.get("size"), int) or not isinstance(entry.get("mtime_ns"), int):
                problems.append(f"{name} has no size or time in the manifest")
                continue
            if not isinstance(entry.get("sha256"), str) or len(entry["sha256"]) != 64:
                problems.append(f"{name} has no SHA-256 in the manifest")
                continue
        elif not isinstance(entry.get("mtime_ns"), int):
            problems.append(f"{name} has no time in the manifest")
            continue
        listed[name] = entry

    expected = {name for name, entry in listed.items() if entry["kind"] == "file"}
    total = 0
    try:
        with zipfile.ZipFile(archive, "r") as zipped:
            names = set(zipped.namelist())
            if len(names) != len(zipped.namelist()):
                problems.append("the archive lists a member twice")
            for name in sorted(names - expected - {MANIFEST}):
                problems.append(f"{name} is in the archive but not in its manifest")
            for name in sorted(expected - names):
                problems.append(f"{name} is in the manifest but not in the archive")
            for name in sorted(expected & names):
                entry = listed[name]
                digest = hashlib.sha256()
                size = 0
                try:
                    with zipped.open(name, "r") as member:
                        while True:
                            block = member.read(CHUNK)
                            if not block:
                                break
                            size += len(block)
                            digest.update(block)
                except (zipfile.BadZipFile, OSError, RuntimeError, EOFError, zlib.error) as exc:
                    problems.append(f"{name} cannot be read from the archive: {exc}")
                    continue
                if size != entry["size"]:
                    problems.append(f"{name} is {size} bytes, the manifest says {entry['size']}")
                    continue
                if digest.hexdigest() != entry["sha256"]:
                    problems.append(f"{name} does not match its SHA-256 in the manifest")
                    continue
                total += size
    except zipfile.BadZipFile as exc:
        raise BackupError(f"{archive.name} is not a readable backup archive: {exc}") from exc
    except OSError as exc:
        raise BackupError(f"{archive.name} could not be read: {exc}") from exc
    return {
        "ok": not problems,
        "problems": problems,
        "format": manifest.get("format"),
        "created_utc": manifest.get("created_utc"),
        "app_version": manifest.get("app_version"),
        "files": sum(1 for entry in listed.values() if entry["kind"] == "file"),
        "dirs": sum(1 for entry in listed.values() if entry["kind"] == "dir"),
        "bytes": total,
        "drives": _drives_in(list(listed.values())),
        "excluded": list(manifest.get("excluded") or []),
        "archive": archive.name,
    }


# ------------------------------------------------------------------------------------------------
# Restoring
# ------------------------------------------------------------------------------------------------


def _target_of(logical: str, sessions_dir: Path, state_root: Path,
               exports_dir: Path, tracks_dir: Path) -> Path:
    """Where one logical archive path lands on this PC, refusing anything outside the four roots."""
    if not _allowed_logical(logical):
        raise BackupError(f"{logical or 'an entry'} is not a path Sim Coach keeps")
    if logical in SETTINGS_FILES:
        return state_root / logical
    head, _, rest = logical.partition("/")
    if head == "sessions":
        base = sessions_dir
    elif head == ".cache":
        base = state_root / ".cache"
    elif head == "exports":
        base = exports_dir
    elif head == "duels":
        base = state_root / "duels"
    elif head == TRACKS:
        base = tracks_dir
    else:                                  # _allowed_logical makes this unreachable
        raise BackupError(f"{logical} is not a path Sim Coach keeps")
    target = base / rest if rest else base
    # belt as well as braces: a normalised target must still sit under its root
    try:
        target.resolve().relative_to(base.resolve())
    except ValueError as exc:
        raise BackupError(f"{logical} would land outside the Sim Coach folder") from exc
    return target


def _extract_into(archive: Path, manifest: Mapping[str, Any], staging: Path) -> list[dict[str, Any]]:
    """Write every manifest file under `staging`, hashing what is written; return the file entries."""
    files = [entry for entry in manifest.get("files") or [] if isinstance(entry, dict)]
    dirs = [entry for entry in manifest.get("dirs") or [] if isinstance(entry, dict)]
    for entry in dirs:
        (staging / entry["path"]).mkdir(parents=True, exist_ok=True)
    written: list[dict[str, Any]] = []
    with zipfile.ZipFile(archive, "r") as zipped:
        for entry in files:
            logical = str(entry["path"])
            target = staging / logical
            target.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256()
            size = 0
            with zipped.open(logical, "r") as member, target.open("wb") as out:
                while True:
                    block = member.read(CHUNK)
                    if not block:
                        break
                    size += len(block)
                    digest.update(block)
                    out.write(block)
            if size != int(entry["size"]) or digest.hexdigest() != str(entry["sha256"]):
                raise BackupError(f"{logical} did not come out of the archive as its manifest says; "
                                  f"nothing was restored")
            written.append(entry)
    return written


def _set_time(path: Path, mtime_ns: int) -> None:
    os.utime(path, ns=(int(mtime_ns), int(mtime_ns)))


def _record_check(folder: Path, state_root: Path) -> dict[str, Any]:
    """Is the restored drive's stored record (`_drive.json`) still this drive's answer?

    Asked with `laps.facts.record_state` — the app's own rule, the one the sweep uses — on the
    record the archive carried, against the restored files' size and `st_mtime_ns` (`drive_key`).
    `laps.facts.directory()` is not used: this asks about the restored cache folder, not the
    app's own.
    """
    from laps import facts

    facts_dir = Path(state_root) / ".cache" / "facts"
    try:
        identity = facts.drive_identity(folder)
    except Exception:
        return {"session": folder.name, "stored": False, "fresh": False,
                "why": "its folder name cannot be read"}
    record = facts_dir / identity / facts.DRIVE_FILE
    if not record.is_file():
        return {"session": folder.name, "stored": False, "fresh": False,
                "why": "no stored drive record was in the backup"}
    try:
        payload = json.loads(record.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            return {"session": folder.name, "stored": False, "fresh": False,
                    "why": "its stored drive record cannot be read"}
        fresh, why = facts.record_state(payload, folder)
    except (OSError, ValueError, TypeError) as exc:
        return {"session": folder.name, "stored": False, "fresh": False,
                "why": f"its stored drive record cannot be read: {exc}"}
    return {"session": folder.name, "stored": True, "fresh": bool(fresh), "why": why}


def _missing_folders(folder: Path) -> list[Path]:
    """The folders `mkdir(parents=True)` would make for `folder`, the outermost first."""
    missing: list[Path] = []
    while not folder.exists():
        missing.append(folder)
        if folder.parent == folder:
            break
        folder = folder.parent
    return missing[::-1]


def _take_back(placed: Sequence[Path], made: Sequence[Path]) -> int:
    """Remove the files a failed restore put in place and the empty folders it made.

    Only for a restore that was not replacing anything: every path here was free when it began. Returns
    how many files are still there.
    """
    left = 0
    for path in placed:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            left += 1
    for folder in reversed(made):
        try:
            folder.rmdir()                 # only an empty one: never somebody else's file
        except OSError:
            pass
    return left


def restore_backup(archive: str | Path, sessions_dir: str | Path, state_root: str | Path, *,
                   exports_dir: str | Path | None = None,
                   tracks_dir: str | Path | None = None,
                   replace: bool = False) -> dict[str, Any]:
    """Restore one archive into this PC's Sim Coach folder, keeping every file time exact.

    Refuses (`BackupRefused`) when the target already holds drives or files the archive would write
    over, unless `replace=True`. Everything is extracted and verified in a staging folder first, so
    a bad archive or a failed check leaves the target exactly as it was. After the files are in
    place (a move that fails takes back what it had put there, or says what to do when it was replacing
    files), every file's size and `st_mtime_ns` are checked against the manifest and every restored
    drive's stored record is asked whether it is still fresh (`laps.facts.drive_key`), which is what
    says whether the restore rebuilt nothing.
    """
    archive = Path(archive)
    sessions_dir = Path(sessions_dir)
    state_root = Path(state_root)
    exports_dir = Path(exports_dir) if exports_dir is not None else state_root / "exports"
    tracks_dir = Path(tracks_dir) if tracks_dir is not None else state_root / TRACKS
    check = verify_backup(archive)
    if not check.get("ok"):
        raise BackupError("the backup did not pass its check, so nothing was restored: "
                          + "; ".join((check.get("problems") or ["unknown reason"])[:3]))
    manifest = _read_manifest(archive)
    files = [entry for entry in manifest.get("files") or [] if isinstance(entry, dict)]
    dirs = [entry for entry in manifest.get("dirs") or [] if isinstance(entry, dict)]

    # every target is mapped before anything is written, so a bad path refuses the whole restore
    for entry in dirs + files:
        _target_of(str(entry["path"]), sessions_dir, state_root, exports_dir,
                                tracks_dir)

    collisions: list[str] = []
    # this install's own track data stays, replace or not: a newer Sim Coach may ship a better table
    kept_tracks = [str(entry["path"]) for entry in files if str(entry["path"]).startswith(TRACKS + "/")
                   and _target_of(str(entry["path"]), sessions_dir, state_root, exports_dir,
                                  tracks_dir).exists()]
    kept: list[str] = list(kept_tracks)
    existing_drives: list[str] = []
    if not replace:
        for entry in dirs + files:
            logical = str(entry["path"])
            target = _target_of(logical, sessions_dir, state_root, exports_dir,
                                tracks_dir)
            if logical in kept_tracks:
                continue
            if logical in SETTINGS_FILES:
                # a settings file the app on this PC already wrote (its clean-up log, its overlay
                # choice) is kept and named, never overwritten without asking
                if target.exists():
                    kept.append(logical)
                continue
            if entry.get("kind") == "file":
                if target.exists():
                    collisions.append(logical)
            elif target.exists() and not target.is_dir():
                collisions.append(logical)
        # restoring into a folder that already holds other drives is a merge, not a restore: refuse
        if sessions_dir.is_dir():
            existing_drives = sorted(folder.name for folder in sessions_dir.iterdir()
                                     if folder.is_dir() and (folder / "session.json").is_file())
    if existing_drives and not replace:
        raise BackupRefused(
            f"this Sim Coach folder already holds {len(existing_drives)} drive"
            f"{'s' if len(existing_drives) != 1 else ''} ({', '.join(existing_drives[:3])}"
            f"{' and more' if len(existing_drives) > 3 else ''}); restore needs an empty sessions "
            f"folder (a new PC), or the restore command with --replace; nothing was restored"
        )
    if collisions and not replace:
        shown = ", ".join(collisions[:3]) + (" and more" if len(collisions) > 3 else "")
        raise BackupRefused(
            f"this Sim Coach folder already holds {len(collisions)} of the files in the backup "
            f"({shown}); restore needs an empty folder (a new PC), or the restore command with "
            f"--replace; nothing was restored"
        )

    state_root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".restore-", dir=str(state_root)))
    restored_drives: list[Path] = []
    placed: list[Path] = []                # files this restore put in place, and folders it made
    made: list[Path] = []
    try:
        written = _extract_into(archive, manifest, staging)
        # move every extracted file and folder into place; folders first so parents exist
        for entry in dirs:
            target = _target_of(str(entry["path"]), sessions_dir, state_root, exports_dir,
                                tracks_dir)
            if target.exists() and not target.is_dir():
                target.unlink()
            made.extend(_missing_folders(target))
            target.mkdir(parents=True, exist_ok=True)
        for entry in written:
            logical = str(entry["path"])
            source = staging / logical
            target = _target_of(logical, sessions_dir, state_root, exports_dir,
                                tracks_dir)
            if logical in kept:
                continue
            if not replace and target.exists():
                # written while the archive was unpacked (a settings file the app saved just now)
                if logical in SETTINGS_FILES or logical.startswith(TRACKS + "/"):
                    kept.append(logical)
                    continue
                raise BackupRefused(f"{logical} appeared while the backup was being restored")
            made.extend(_missing_folders(target.parent))
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_dir():
                shutil.rmtree(target)
            placed.append(target)
            try:
                os.replace(source, target)     # over the old file in one step, never a gap between
            except OSError:
                shutil.move(str(source), str(target))
        # times after the moves (a copy across drives would not keep them) and a check of each
        for entry in written:
            logical = str(entry["path"])
            if logical in kept:
                continue
            target = _target_of(logical, sessions_dir, state_root, exports_dir,
                                tracks_dir)
            _set_time(target, int(entry["mtime_ns"]))
            stat = target.stat()
            if stat.st_size != int(entry["size"]) or stat.st_mtime_ns != int(entry["mtime_ns"]):
                raise BackupError(
                    f"{logical} did not keep its size and time after restore "
                    f"(size {stat.st_size}, time {stat.st_mtime_ns}); the folder is not a complete "
                    f"restore"
                )
        # folders deepest first, so setting a child's time does not move its parent afterwards
        for entry in sorted(dirs, key=lambda item: -str(item["path"]).count("/")):
            target = _target_of(str(entry["path"]), sessions_dir, state_root, exports_dir,
                                tracks_dir)
            _set_time(target, int(entry["mtime_ns"]))
        candidates = (sorted(sessions_dir.iterdir(), key=lambda item: item.name)
                      if sessions_dir.is_dir() else [])
        for folder in candidates:
            if folder.is_dir() and (folder / "session.json").is_file():
                if any(str(entry["path"]).startswith(f"sessions/{folder.name}/")
                       or str(entry["path"]) == f"sessions/{folder.name}"
                       for entry in dirs + files):
                    restored_drives.append(folder)
        records = [_record_check(folder, state_root) for folder in restored_drives]
    except BaseException as exc:
        shutil.rmtree(staging, ignore_errors=True)
        if not placed and not made:
            raise
        if replace:
            said = (f"the restore stopped before it was complete ({exc}); run the same command again "
                    f"with --replace")
        else:
            left = _take_back(placed, made)
            said = (f"the restore stopped ({exc}); "
                    + ("what it had put in place was taken away again, so nothing was restored"
                       if not left else
                       f"{left} of its files could not be taken away again, so the folder holds part "
                       f"of the backup"))
        if isinstance(exc, Exception):
            raise BackupError(said) from exc
        raise
    shutil.rmtree(staging, ignore_errors=True)

    moved = [entry for entry in written if str(entry["path"]) not in kept]
    fresh = sum(1 for row in records if row["fresh"])
    to_rebuild = [row for row in records if row["stored"] and not row["fresh"]]
    no_record = [row for row in records if not row["stored"]]
    drives = len(restored_drives)
    total = sum(int(entry["size"]) for entry in moved)
    sentence = (f"Restored {drives} drive{'s' if drives != 1 else ''}, {len(moved)} "
                f"file{'s' if len(moved) != 1 else ''}, {_human_bytes(total)}; every file kept its "
                f"size and time.")
    if records:
        sentence += (f" Stored records are fresh for {fresh} of {drives} drive"
                     f"{'s' if drives != 1 else ''}"
                     + (f", {len(to_rebuild)} will be rebuilt" if to_rebuild else
                        (f", {len(no_record)} had no stored record in the backup" if no_record
                         else " and nothing needs rebuilding")) + ".")
    kept_settings = [name for name in kept if name not in kept_tracks]
    if kept_settings:
        sentence += (" Kept the settings file(s) this PC already had: " + ", ".join(kept_settings)
                     + " (delete and restore again to take the backup's copy).")
    return {
        "ok": True,
        "name": archive.name,
        "restored": {"files": len(moved), "dirs": len(dirs), "bytes": total, "drives": drives},
        "kept": kept,
        "verified": check,
        "records": {"stored": drives - len(no_record), "fresh": fresh,
                    "to_rebuild": to_rebuild, "without_record": no_record},
        "sentence": sentence,
    }


# ------------------------------------------------------------------------------------------------
# The app's two actions: where backups live, which file a name names, and the page
# ------------------------------------------------------------------------------------------------


def list_backups(backups_dir: str | Path) -> list[dict[str, Any]]:
    """The backups in `backups_dir`, newest name first — what the page lists."""
    folder = Path(backups_dir)
    try:
        paths = sorted((path for path in folder.iterdir()
                        if path.is_file() and path.name.endswith(SUFFIX)), key=lambda p: p.name,
                       reverse=True)
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for path in paths:
        try:
            stat = path.stat()
        except OSError:
            continue
        out.append({"name": path.name, "bytes": int(stat.st_size),
                    "human": _human_bytes(stat.st_size),
                    "modified_utc": _stamp(datetime.fromtimestamp(stat.st_mtime, timezone.utc))})
    return out


def resolve_backup(body: Mapping[str, Any], backups_dir: str | Path) -> Path:
    """The file a restore/check request names: a listed backup's name, or a full path on this PC."""
    backups_dir = Path(backups_dir)
    name = body.get("name")
    if isinstance(name, str) and name.strip():
        name = name.strip()
        if ("/" in name or "\\" in name or ":" in name or ".." in name
                or not name.endswith(SUFFIX)):
            raise BackupError(f"{name!r} is not a backup name in the backups folder")
        candidate = backups_dir / name
        if not candidate.is_file():
            raise BackupError(f"there is no backup named {name} in the backups folder")
        return candidate
    text = body.get("path")
    if isinstance(text, str) and text.strip():
        candidate = Path(text.strip()).expanduser()
        if not candidate.is_file():
            raise BackupError(f"no file exists at the path given ({candidate.name or 'empty'})")
        if candidate.suffix.lower() != SUFFIX:
            raise BackupError(f"{candidate.name} is not a Sim Coach backup (it must end in {SUFFIX})")
        return candidate
    raise BackupError("no backup was named; pick one from the list or give its full path")


def clear_caches() -> None:
    """Forget the in-memory answers a running app holds, after files changed under it.

    The **stored** answers on disk are kept (`memory_only=True`): keeping them is the point of the
    restore. Nothing here is fatal — a build without one of these modules simply loses less.
    """
    import importlib

    for module_name, function, kwargs in (
        ("laps.pb", "forget", {}),
        ("laps.read", "clear_cache", {}),
        ("laps.facts", "forget", {"memory_only": True}),
        ("analysis.theory", "forget", {"memory_only": True}),
        ("core.verdicts", "forget", {}),
        ("core.serve_tabs", "forget", {"session_id": ""}),
    ):
        try:
            module = importlib.import_module(module_name)
            getattr(module, function)(**kwargs)
        except Exception:                  # noqa: BLE001 - clearing a cache is never the restore's failure
            continue


def _esc(value: object) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


_CSS = """
<style>
.backup .acts { display: flex; flex-wrap: wrap; gap: .6rem; align-items: center; margin: .6rem 0; }
.backup .acts input[type=text] { font: inherit; font-size: .85rem; padding: .2rem .45rem;
                                  border: 1px solid var(--border); border-radius: 6px;
                                  background: var(--input); color: var(--fg); min-width: 16rem; }
.backup .msg { font-size: .85rem; }
.backup .msg.bad { color: var(--bad); }
.backup .msg.good { color: var(--good); }
.backup .confirmbox { border: 1px solid var(--bad); border-radius: 6px; padding: 8px 10px;
                      margin: 6px 0; background: var(--panel); white-space: pre-line;
                      font-size: .85rem; }
.backup table td, .backup table th { font-size: .85rem; }
.backup .note { font-size: .82rem; }
</style>
"""

_JS = r"""
(function () {
  async function post(url, body) {
    const response = await fetch(url, {method: 'POST',
      headers: {'content-type': 'application/json'},
      body: body === undefined ? null : JSON.stringify(body)});
    let data = {};
    try { data = await response.json(); } catch (error) { data = {}; }
    if (!response.ok) throw new Error(data.detail || ('HTTP ' + response.status));
    return data;
  }
  function say(node, text, kind) {
    if (!node) return;
    node.textContent = text;
    node.className = 'msg' + (kind ? ' ' + kind : '');
  }
  const stored = sessionStorage.getItem('simcoach.backupmsg');
  if (stored) {
    sessionStorage.removeItem('simcoach.backupmsg');
    const [text, kind] = JSON.parse(stored);
    say(document.getElementById('backupmsg'), text, kind);
  }
  function ask(anchor, text, yesLabel, onYes) {
    for (const old of document.querySelectorAll('.confirmbox')) old.remove();
    const box = document.createElement('div');
    box.className = 'confirmbox';
    const message = document.createElement('div');
    message.textContent = text;
    const yes = document.createElement('button');
    yes.textContent = yesLabel;
    const no = document.createElement('button');
    no.textContent = 'Cancel';
    no.style.marginLeft = '6px';
    no.addEventListener('click', () => box.remove());
    yes.addEventListener('click', async () => {
      yes.disabled = true; no.disabled = true;
      try { await onYes(); } catch (error) {
        say(document.getElementById('backupmsg'), 'not restored: ' + error.message, 'bad');
        box.remove();
      }
    });
    box.append(message, yes, no);
    anchor.after(box);
  }
  const make = document.getElementById('dobackup');
  if (make) {
    make.addEventListener('click', async () => {
      const msg = document.getElementById('backupmsg');
      make.disabled = true;
      say(msg, 'backing up…', '');
      try {
        const result = await post('/api/backup');
        sessionStorage.setItem('simcoach.backupmsg', JSON.stringify([result.sentence, 'good']));
        location.reload();
      } catch (error) {
        say(msg, 'not backed up: ' + error.message, 'bad');
        make.disabled = false;
      }
    });
  }
  for (const button of document.querySelectorAll('button.checkbackup')) {
    button.addEventListener('click', async () => {
      const row = button.closest('tr');
      const msg = row ? row.querySelector('.msg') : null;
      button.disabled = true;
      say(msg, 'checking…', '');
      try {
        const result = await post('/api/backup/verify', {name: button.dataset.name});
        say(msg, result.ok ? 'the copy is complete: every file matches.' : 'not complete: ' +
            (result.problems || []).join('; '), result.ok ? 'good' : 'bad');
      } catch (error) {
        say(msg, 'not checked: ' + error.message, 'bad');
      }
      button.disabled = false;
    });
  }
  function restore(name, path, anchor) {
    ask(anchor,
        'Restore ' + (name || 'this backup') + '?\n' +
        'This writes its drives and stored answers into this Sim Coach folder. It only works when ' +
        'the folders are empty (a new PC); files already here are refused and nothing is changed.',
        'Yes, restore', async () => {
          const msg = document.getElementById('backupmsg');
          const result = await post('/api/backup/restore', path ? {path: path} : {name: name});
          sessionStorage.setItem('simcoach.backupmsg', JSON.stringify([result.sentence, 'good']));
          location.reload();
        });
  }
  for (const button of document.querySelectorAll('button.restorebackup')) {
    button.addEventListener('click', () => restore(button.dataset.name, null, button));
  }
  const fromPath = document.getElementById('dorestorepath');
  if (fromPath) {
    fromPath.addEventListener('click', () => {
      const field = document.getElementById('backuppath');
      const value = field ? field.value.trim() : '';
      if (!value) {
        say(document.getElementById('restoremsg'), "paste the backup file's full path first", 'bad');
        return;
      }
      restore(value.split(/[\\/]/).pop(), value, fromPath);
    });
  }
})();
"""


def page_body(sessions_dir: str | Path, state_root: str | Path,
              exports_dir: str | Path | None = None, *, app_version: str | None = None,
              backups_dir: str | Path | None = None) -> str:
    """The `/backup` page's body: one button to back up, the list, and restore."""
    state_root = Path(state_root)
    backups = Path(backups_dir) if backups_dir is not None else state_root / BACKUPS_DIR
    rows = list_backups(backups)
    parts = ["<div class='backup'>", _CSS, "<h2>Back up and restore</h2>",
             "<p>One archive of everything Sim Coach keeps on this PC: every drive, the stored "
             "answers, the exports, the settings and the corner names you added. It is written into the <strong>backups</strong> "
             "folder inside the Sim Coach folder and is never sent anywhere — copy it to a USB stick or another "
             "PC yourself.</p>",
             "<p class='acts'><button id='dobackup'>Back up everything</button>"
             "<span id='backupmsg' class='msg' role='status'></span></p>",
             "<p class='muted note'>The archive keeps each file&rsquo;s size and its modified time "
             "to the nanosecond, so a restore on a new PC needs no rebuilding: the stored answers "
             "stay this build&rsquo;s answers. Restore it from this page or with "
             "<code>python -m core.backup restore</code> — do not unpack it with a zip tool, which "
             "does not keep those times. Left out on purpose: the phone pairing token and "
             "certificate (pair the phone again), and the background pass&rsquo;s claim.</p>",
             "<h3>Backups in the backups folder</h3>"]
    if rows:
        parts.append("<table><tr><th>backup</th><th>written</th><th>size</th>"
                     "<th>check</th><th>restore</th><th></th></tr>")
        for row in rows:
            name = _esc(row["name"])
            parts.append(
                f"<tr><td>{name}</td><td class='muted'>{_esc(row['modified_utc'].replace('T', ' ').replace('Z', ''))}</td>"
                f"<td class='muted'>{_esc(row['human'])}</td>"
                f"<td><button class='checkbackup' data-name='{name}'>Check</button></td>"
                f"<td><button class='restorebackup' data-name='{name}'>Restore</button></td>"
                f"<td><span class='msg'></span></td></tr>")
        parts.append("</table>")
    else:
        parts.append("<p class='muted'>No backup in the backups folder yet. The button above makes "
                     "the first one.</p>")
    parts.append("<h3>Restore from another file</h3>"
                 "<p class='muted note'>On a new PC: copy the backup file across, then paste its "
                 "full path here (or put it in the backups folder above) and restore it. Restoring "
                 "needs an empty sessions folder.</p>"
                 "<p class='acts'><label for='backuppath'>Full path of a backup file:</label>"
                 "<input id='backuppath' type='text' autocomplete='off' spellcheck='false'>"
                 "<button id='dorestorepath'>Restore that file</button>"
                 "<span id='restoremsg' class='msg' role='status'></span></p>"
                 "<noscript><p class='muted note'>Backing up, checking and restoring need the "
                 "page&rsquo;s scripts. The same three actions are on the command line: "
                 "<code>python -m core.backup backup</code>, <code>python -m core.backup verify</code> "
                 "and <code>python -m core.backup restore</code>.</p></noscript>"
                 "<script>" + _JS + "</script>"
                 "<p class='muted'><a href='/'>← this run</a> · <a href='/history'>History</a> · "
                 "<a href='/career'>Career</a> · <a href='/diagnostics'>Problem report</a></p>"
                 "</div>")
    return "".join(parts)


# ------------------------------------------------------------------------------------------------
# The command line: `python -m core.backup backup | verify | restore`
# ------------------------------------------------------------------------------------------------


def _default_paths(args: argparse.Namespace) -> tuple[Path, Path, Path]:
    root = Path(args.root) if getattr(args, "root", None) else project_root()
    state_root = Path(args.state_root) if getattr(args, "state_root", None) else state.state_root()
    sessions = Path(args.sessions) if getattr(args, "sessions", None) else root / "sessions"
    exports = Path(args.exports) if getattr(args, "exports", None) else root / "exports"
    return sessions, state_root, exports


def main(argv: Sequence[str] | None = None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", type=Path, default=None,
                        help="the Sim Coach folder (default: this install)")
    common.add_argument("--sessions", type=Path, default=None, help="the sessions folder")
    common.add_argument("--state-root", type=Path, default=None,
                        help="the folder holding .cache (default: this install)")
    common.add_argument("--exports", type=Path, default=None, help="the exports folder")
    parser = argparse.ArgumentParser(
        prog="python -m core.backup",
        description="Back up every Sim Coach drive and stored answer, check a copy, or restore one "
                    "on this PC with every file time kept exact.")
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("backup", parents=[common],
                               help="write one archive of everything and check it")
    make.add_argument("--out", type=Path, default=None, help=f"where to write it (default: {BACKUPS_DIR}/)")
    make.add_argument("--name", type=str, default=None, help="the archive's file name")
    check = commands.add_parser("verify", parents=[common], help="check that a backup is complete")
    check.add_argument("file", type=Path)
    restore = commands.add_parser("restore", parents=[common],
                                  help="restore a backup into this PC's folder")
    restore.add_argument("file", type=Path)
    restore.add_argument("--replace", action="store_true",
                         help="write over what is already there (default: refuse)")
    args = parser.parse_args(argv)
    sessions, state_root, exports = _default_paths(args)
    try:
        if args.command == "backup":
            result = backup_everything(sessions, state_root, exports_dir=exports,
                                       out_dir=args.out or state_root / BACKUPS_DIR,
                                       name=args.name, tracks_dir=tracks_folder())
            print(result["sentence"])
            print(f"written: {result['path']}")
            return 0
        if args.command == "verify":
            report = verify_backup(args.file)
            if report.get("ok"):
                print(f"{args.file.name}: the copy is complete — {report['files']} file(s), "
                      f"{report['drives']} drive(s), {_human_bytes(report['bytes'])}, written "
                      f"{report.get('created_utc') or 'at an unknown time'}.")
                return 0
            print(f"{args.file.name}: NOT complete — " + "; ".join(report.get("problems") or []),
                  file=sys.stderr)
            return 1
        result = restore_backup(args.file, sessions, state_root, exports_dir=exports,
                                tracks_dir=tracks_folder(), replace=bool(args.replace))
        print(result["sentence"])
        return 0
    except BackupError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
