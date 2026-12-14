"""Export a finished session as one zip the driver can send (A16).

Why this exists: the driver could not zip a session while the app was running. The recorder owns
`raw.csv.gz` for the whole session, so a second process opening it for a "Compressed (zipped)
folder" is asking for a file that is still being appended to — at best it copies half a session, and
on Windows the second writer can be refused outright by the share mode the first handle took. Doing
it from inside the process that already holds the handle, and only once `close()` has run, removes
both problems: the session is complete by construction (`session.inprogress` is gone, which is
exactly what that marker means — `ingest.lifecycle`), and no second open is needed.

So the export refuses while the session is still recording rather than producing a plausible-looking
half zip, and `POST /api/sessions/{id}/export` answers 409 with that reason.

Format choices, so the file the driver sends is the file `ingest.intake` already reads:

* one top-level directory named after the session folder, members separated by `/` (ZIP APPNOTE
  4.4.17.1). `intake.extract` repairs `\\` because Windows' own zipper writes that; nothing has to
  be repaired if we never write it;
* `session.inprogress` is never included — a zip carrying it claims a finished session was
  interrupted, and the next `repair_at_start` would rebuild it for nothing;
* `session.lock` is never included either: it is a claim on a folder, not a session artefact (F5),
  and the same argument applies — an extracted zip carrying it looks claimable;
* already-compressed members (`.gz`) are stored, not deflated: deflating a gzip stream costs the
  driver a second and saves nothing;
* the archive is written to `<name>.zip.tmp` and moved into place with
  `core.session._replace_with_retry` — the same documented Windows rule the rest of the project
  uses, because `os.replace` raises PermissionError while any handle holds the target (Explorer's
  preview pane, Defender, a previous export still open);
* members are sorted and carry a fixed timestamp, so exporting the same folder twice produces
  byte-identical archives — the determinism the recorder promises for its own files, and a cheap way
  for a test to notice a member that silently changed.

    python -m ingest.export <session folder> [--out exports]
"""

from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path
from typing import Any

from core.session import RAW_CSV, SESSION_JSON, _replace_with_retry, project_root, read_json
from ingest.lifecycle import MARKER, RECORDING, inspect
from ingest.lock import LOCK_NAME

EXPORTS_DIR = "exports"
STORED_SUFFIXES = (".gz", ".zip", ".png", ".jpg", ".jpeg")
# the zip epoch: no clock in the archive, so two exports of one folder are the same bytes
FIXED_TIME = (1980, 1, 1, 0, 0, 0)


class SessionStillRecording(RuntimeError):
    """`session.inprogress` belongs to a live process: end the session before exporting it."""


def default_exports_dir() -> Path:
    return project_root() / EXPORTS_DIR


def members(folder: Path) -> list[Path]:
    """Every file that belongs to the session, in a stable order, with the non-files left out."""
    folder = Path(folder)
    out: list[Path] = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file():
            continue
        name = path.relative_to(folder).as_posix()
        if (name == MARKER or name == LOCK_NAME or name.endswith(".tmp")
                or name.lower().endswith(".zip")):
            continue                      # the marker lies, the lock carrier is not session data,
                                          # a tmp file is a write that never landed
        out.append(path)
    return out


def lap_csv_members(folder: Path) -> dict[str, bytes]:
    """`{"laps/lap_003.csv": b"..."}` for every lap **record** that has no text file beside it.

    The driver's decision (2026-12-03): *"The lap CSV is produced when the driver exports."* A drive
    this build recorded holds records, not text, so the archive the driver sends carries the lap files
    in the one text format every older build, spreadsheet and reader understands — rendered from the
    record (`laps.columns.csv_text`), which is the same bytes the recorder would have written.
    """
    from laps import columns as lap_columns

    out: dict[str, bytes] = {}
    for path in lap_columns.lap_files(Path(folder)):
        if path.suffix.lower() != ".colz":
            continue
        text = lap_columns.csv_text(path)
        out[f"laps/{path.stem}.csv"] = text.encode("utf-8")
    return out


def export_session(folder: Path, exports_dir: Path | None = None) -> dict[str, Any]:
    """Write `<exports_dir>/<session>.zip` and describe it. Raises `SessionStillRecording`."""
    folder = Path(folder)
    if not (folder / SESSION_JSON).is_file():
        raise FileNotFoundError(f"{folder} is not a session folder (no {SESSION_JSON})")
    if inspect(folder) == RECORDING:
        raise SessionStillRecording(
            f"{folder.name} is still being recorded; end the session first (End session on the page)"
        )

    target = Path(exports_dir) if exports_dir is not None else default_exports_dir()
    target.mkdir(parents=True, exist_ok=True)
    final = target / f"{folder.name}.zip"
    tmp = final.with_suffix(final.suffix + ".tmp")

    files = members(folder)
    entries: list[tuple[str, bytes, str]] = [
        (path.relative_to(folder).as_posix(), path.read_bytes(), path.suffix) for path in files]
    # the lap CSV is produced on Export (G55): every record is rendered back to the text format the
    # driver's zip has always carried, and only for a lap that has no text file of its own
    made = lap_csv_members(folder)
    for name, blob in made.items():
        if not (folder / name).exists():
            entries.append((name, blob, ".csv"))
    entries.sort(key=lambda item: item[0])
    with zipfile.ZipFile(tmp, "w") as zipped:
        for name, blob, suffix in entries:
            info = zipfile.ZipInfo(f"{folder.name}/{name}", date_time=FIXED_TIME)
            info.create_system = 3                      # Unix attributes: the same bytes on every host
            info.external_attr = 0o644 << 16
            info.compress_type = (zipfile.ZIP_STORED if suffix.lower() in STORED_SUFFIXES
                                  else zipfile.ZIP_DEFLATED)
            zipped.writestr(info, blob)
    _replace_with_retry(tmp, final)                     # a locked destination retries, never loses

    laps, rows = None, None
    try:
        payload = read_json(folder / SESSION_JSON)
        laps = len(payload.get("laps") or [])
        rows = (payload.get("recorder_stats") or {}).get("rows")
    except (OSError, ValueError):
        pass                                            # an export still worth sending
    return {"session": folder.name, "path": str(final), "bytes": final.stat().st_size,
            "files": len(entries), "laps": laps, "rows": rows,
            "raw": (folder / RAW_CSV).is_file()}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="ingest.export",
                                     description="Zip a finished session so it can be sent.")
    parser.add_argument("folder", type=Path, help="a session folder under sessions/")
    parser.add_argument("--out", type=Path, default=None, help=f"target folder (default {EXPORTS_DIR}/)")
    args = parser.parse_args(argv)
    try:
        result = export_session(args.folder, args.out)
    except SessionStillRecording as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"no such session: {exc}", file=sys.stderr)
        return 2
    print(f"exported {result['session']} -> {result['path']} "
          f"({result['bytes'] / 1024:.0f} kB, {result['files']} files, {result['laps']} laps)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
