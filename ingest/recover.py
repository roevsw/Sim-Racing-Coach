"""Rebuild a session folder from `raw.csv.gz` after a crash (CONTRACT.md §5).

One repairer per folder (F5, rig v0.3.3 §1). `recover()` claims the folder with `ingest.lock` before
it touches anything, so a folder whose lock a live process holds is refused rather than rebuilt under
the feet of whoever is writing it. And it never rewrites `raw.csv.gz` in place: the rebuilt stream is
written to a temp file in the same folder, fsynced, and `os.replace`d over the original — see
`rewrite_raw`. Those two together are what the 16:03 drive's corruption needed: two repairers inside
one folder, one of them truncating the file the other was still appending to.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

import numpy as np

from core.contract import CANONICAL_COLUMNS, FORMAT_VERSION, LapSummary
from core.csvio import TAIL_TRUNCATED, read_raw_stream
from core.session import (CHANNELS_JSON, RAW_CSV, SESSION_JSON, _replace_with_retry, meta_from_dict,
                          read_json, write_json_atomic, meta_to_dict)
from ingest.lock import Lock, try_acquire
from ingest.recorder import write_laps_from_rows


def _fsync_now(path: Path) -> None:
    """Push a finished temp file to the device before it is renamed into place."""
    with Path(path).open("rb+") as handle:          # "rb+", not "rb": FlushFileBuffers on Windows
        handle.flush()                             # needs a handle with write access
        os.fsync(handle.fileno())


def _fsync_dir(folder: Path) -> None:
    """POSIX only: the rename itself has to reach the disk, or a power cut can undo it."""
    if os.name == "nt":
        return
    try:
        fd = os.open(Path(folder), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _replace_strict(tmp: Path, path: Path) -> None:
    """`os.replace` through the project's own retry, refusing the in-place fallback.

    `core.session._replace_with_retry` retries `os.replace` 20 times, 20 ms apart, because Windows
    refuses the replace with PermissionError while Defender, Explorer's preview pane or our own
    reader holds the target. It then writes the file in place when the retries run out — right for
    `session.json`, wrong for `raw.csv.gz`, which is the only authoritative artefact of a session.
    `in_place=False` makes it raise instead, so the original is left exactly as it was, and the
    directory fsync afterwards puts the rename itself on the disk (POSIX).
    """
    _replace_with_retry(tmp, path, in_place=False)
    _fsync_dir(path.parent)


def rewrite_raw(path: Path, columns: list[str], rows: list[dict]) -> bool:
    """Rewrite a truncated `raw.csv.gz` as a **new** file, then `os.replace` it into place.

    Returns `True` when the new stream is in place, `False` when it could not be put there — in which
    case the original is untouched, the temp file is gone, and one line has gone to `stderr`. It never
    raises `OSError` for that case: `rewrite_raw` is an entry point of its own (the F6b test calls it,
    `python -m ingest.recover` reaches it through `recover`), and on the rig it raised
    `PermissionError: [WinError 5] Access is denied` where it should have reported the skip.

    The rows are the complete ones the damaged file really held; the partial last line is gone either
    way. Without this step `recover` produced a folder that `check` and `--replay` could not read.

    Never in place, and that is the point (F5, rig v0.3.3 §1). The old body opened `path` with mode
    `"wb"` — truncate — which is harmless exactly once. Run by a second repairer 6 s after the first,
    it shortened the file while the first repairer's writer still held a handle at its *old* offset;
    the next append landed past the end of the shorter file and left a run of NUL bytes followed by a
    deflate fragment with no header (`core.csvio.TAIL_ZERO_GAP`) — the fingerprint measured on the
    16:03 drive, and the same one that damaged the 1438 native session 13.5 s into its life. With a
    temp file and `os.replace`, a writer's open handle keeps pointing at the old inode, so the worst
    a racing writer can do is append to a file nobody can reach by name any more.

    Order matters: write, close, fsync the temp, then replace through `_replace_strict` (the
    project's retry, no in-place fallback), then fsync the directory (POSIX). If the replace cannot be
    done the original is untouched and `False` comes back with a line on stderr, which says so;
    `read_raw_stream(strict=False)` reads a truncated member row by row, so the folder stays usable
    either way.

    Why `False` and not a raise (F6b, rig 2026-11-30). Windows refuses `os.replace` onto `raw.csv.gz`
    with `PermissionError: [WinError 5] Access is denied` while any other handle holds the target —
    `Path.open` and `_open()` ask for `FILE_SHARE_READ | FILE_SHARE_WRITE` but *not*
    `FILE_SHARE_DELETE`, and `MoveFileExW` may not swap a directory entry a handle without
    `FILE_SHARE_DELETE` has open. Defender, the page's reader and a `check.bat` all hold it for a
    moment. `repair_at_start` walks every folder at start-up; one stream it cannot replace must be
    one skipped folder with a reason, never an exception that stops the walk.
    """
    import csv

    from core.csvio import GzipTextWriter, format_value

    path = Path(path)
    tmp = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    try:
        writer = GzipTextWriter(tmp, exclusive=True)
        try:
            # the same writer the recorder uses, so a recovered file is byte-identical to a recorded one
            handle = csv.writer(writer._text)
            handle.writerow(columns)
            for row in rows:
                handle.writerow([format_value(c, row.get(c)) for c in columns])
        finally:
            # Always close, also when a write failed: an open temp handle cannot be unlinked on
            # Windows (`PermissionError`), and that error would hide the one that caused it.
            writer.close()
        _fsync_now(tmp)
        _replace_strict(tmp, path)
        return True
    except OSError as exc:
        print(f"{path} was not rewritten: {exc}; it is left exactly as it is", file=sys.stderr)
        return False
    finally:
        try:
            tmp.unlink(missing_ok=True)             # already gone after a successful replace
        except OSError:                             # pragma: no cover - nothing else to do
            pass


def _drop_stale_lap_files(folder: Path, kept: int) -> list[str]:
    """Remove `laps/lap_NNN.csv` files this rebuild did not produce, and say which."""
    directory = Path(folder) / "laps"
    if not directory.is_dir():
        return []
    removed: list[str] = []
    for path in sorted(directory.glob("lap_*.csv")):
        digits = "".join(char for char in path.stem if char.isdigit())
        if digits and int(digits) <= kept:
            continue
        try:
            path.unlink()
            # the binary column store of a lap that no longer exists goes with it (design §3 A):
            # left behind it is 2 MB per deleted lap that nothing can ever read again
            path.with_suffix(".colz").unlink(missing_ok=True)
        except OSError as exc:               # a locked file is a note, not a failed recovery
            print(f"could not remove the stale {path.name}: {exc}", file=sys.stderr)
            continue
        removed.append(path.name)
    return removed


def _carry_forward(old_entries: list[dict], summaries: list) -> list:
    """Put back on every rebuilt lap what the lap already knew and the rows cannot say again.

    A rebuild reads the rows, so it can re-derive the type, the validity, the duration and the
    weather the rows carry. It cannot re-derive **when the lap ended** (`ended_utc`, G45 — the
    recorder writes it, the rows have no wall clock) nor fields a future build adds to a lap. The
    rig's kill test (2026-12-04, RIG-STEPS 6, G57) measured what dropping them costs: the Report
    went from "dry" to "(conditions unknown)" and the drive's two copies could no longer be paired
    on the clock — the very clock the conversion is supposed to stop reading from file save times.

    Only what the new answer lacks is copied, and only from the entry with the same lap number, so
    a rebuilt verdict is never overwritten by an old one.
    """
    by_number = {int(entry.get("number") or 0): entry for entry in old_entries
                 if isinstance(entry, dict)}
    for summary in summaries:
        old = by_number.get(int(getattr(summary, "number", 0) or 0))
        if not old:
            continue
        if not getattr(summary, "conditions", None):
            conditions = old.get("conditions")
            if isinstance(conditions, dict) and conditions:
                summary.conditions = dict(conditions)
        if not getattr(summary, "ended_utc", None):
            ended = old.get("ended_utc")
            if isinstance(ended, str) and ended:
                summary.ended_utc = ended
        if not getattr(summary, "sector_times_s", None):
            sectors = old.get("sector_times_s")
            if isinstance(sectors, list) and sectors:
                summary.sector_times_s = [float(value) for value in sectors
                                          if isinstance(value, (int, float))]
    return summaries


def recover(folder: Path, *, lock: Lock | None = None) -> dict:
    """Rebuild the folder its writer died in — with the folder claimed first (F5).

    `lock` is the claim `ingest.lifecycle.repair_at_start` already holds, and passing it keeps the
    inspect-and-repair pair inside one claim instead of dropping and retaking it in between. Every
    other caller — `python -m ingest.recover <folder>`, `recover.bat` — gets its own claim, and a
    folder a live process holds is refused with the holder's pid instead of being rebuilt underneath
    it. The claim is released on every exit path, including the refusals below.

    A finished repair clears the `session.inprogress` marker, whichever way it was run: the rig ran
    `python -m ingest.recover` by hand after the kill test and the folder stayed `repair` for ever
    (G57). `repair_at_start` clears it too, after this returns; clearing twice is nothing.
    """
    folder = Path(folder)
    if lock is not None:
        return _recover_locked(folder)
    own = try_acquire(folder)
    if not own.held:
        raise SystemExit(f"{folder.name}: {own.note or 'in use'} — refusing to repair a folder "
                         f"another process holds")
    try:
        result = _recover_locked(folder)
    finally:
        own.release()
    if not (result or {}).get("error"):
        from ingest.lifecycle import clear_marker

        clear_marker(folder)
    return result


def _recover_locked(folder: Path) -> dict:
    folder = Path(folder)
    raw = folder / RAW_CSV
    if not raw.is_file():
        return recover_records(folder)
    meta_path = folder / SESSION_JSON
    payload = read_json(meta_path) if meta_path.is_file() else {}
    meta = meta_from_dict(payload) if payload else None
    if meta is None:
        raise SystemExit(f"{folder} has no session.json; nothing to rebuild metadata from")
    try:
        stream = read_raw_stream(raw, strict=False)
        columns, rows = stream.columns, stream.rows
    except (OSError, EOFError) as exc:
        print(f"cannot read {raw}: {exc}", file=sys.stderr)
        return {"laps": 0, "rows": 0, "error": str(exc)}
    if not rows:
        print(f"{raw} holds no complete row: the recorder was killed before its first flush",
              file=sys.stderr)
        return {"laps": 0, "rows": 0, "error": "empty"}
    laps = write_laps_from_rows(folder, columns, rows, meta.track_length_m)
    # what the rows cannot say again (G57): `ended_utc` is the clock the recorder wrote when the lap
    # ended, and the weather came from the game. Both used to be dropped here, and the Report then
    # said "(conditions unknown)" for a drive that was dry, and the two copies of one drive could no
    # longer be paired on their clock. A lap the stream does not cover keeps its recorded entry
    # (below, `kept_laps`), so only the laps this rebuild re-derived are carried onto.
    laps = _carry_forward([entry for entry in (payload.get("laps") or []) if isinstance(entry, dict)],
                          laps)
    # F3: the split now cuts at every session restart, so a folder written before that cut can
    # rebuild into *more* laps than it had files for (11:34: 4 -> 5). The other direction leaves
    # phantom files behind — `laps/lap_006.csv` from an older split, which the page would still list
    # — so every file this rebuild did not write is removed and named. A rebuild that fails part way
    # never reaches this line, and `write_laps_from_rows` has already written every lap it reports.
    removed = _drop_stale_lap_files(folder, len(laps))
    if stream.damaged:
        print(f"{stream.sentence()} — {stream.detail()}", file=sys.stderr)
    # A damaged stream is not evidence that a lap did not happen (rig F1: the 16:03 stream holds 3
    # laps of a 13-lap drive), so it may never shrink the lap list session.json already records, and
    # a tail that is not the recorder's own unfinished member is kept rather than thrown away: the
    # bytes may still be worth something to whoever repairs the file by hand.
    kept_laps = stream.damaged and len(laps) < len(meta.laps)
    if kept_laps:
        print(f"the stream covers {len(laps)} of the {len(meta.laps)} lap(s) session.json records: "
              f"the lap list, the lap files and the bytes after byte {stream.decoded_bytes:,} are "
              f"left as they are", file=sys.stderr)
    elif stream.tail in (TAIL_TRUNCATED, "clean"):
        # `rewrite_raw` reports and skips on its own: it returns False and says why on stderr when the
        # replacement cannot be put in place — on Windows that is `PermissionError: [WinError 5]` while
        # another handle holds `raw.csv.gz` (F6b). The report lives there now, so this call needs no
        # try/except of its own; the original is untouched and a truncated member still reads row by
        # row, so the folder is usable and the next start tries again. Never fall back to writing in
        # place: that is exactly the fingerprint F5 is about.
        rewrite_raw(raw, columns, rows)
    else:
        print(f"{raw} is kept byte for byte; its readable {stream.decoded_bytes:,} bytes are already "
              f"all a reader needs", file=sys.stderr)
    # The folder this exists for is one whose recorder died before `close()`, so these two fields still
    # describe the paused pit wall the session opened on: `track_length_m` 0.0 and a channel map with
    # 68 `false` where the rows hold values. Both are rebuilt from the rows themselves.
    if meta.track_length_m <= 0 and rows:
        seen = max((r.get("lap_dist_m") or 0.0) for r in rows)
        if seen > 0:
            meta.track_length_m = float(seen)
            if "track_length_inferred" not in meta.warnings:
                meta.warnings.append("track_length_inferred")
    if (meta.sample_hz <= 5.0) and len(rows) > 10:
        # driving time only: frames ÷ wall time counts every pause as if it were a sample interval
        steps = [b - a for a, b in zip((r.get("t_s") for r in rows), (r.get("t_s") for r in rows[1:]))
                 if a is not None and b is not None and 0.0 < b - a < 0.5]
        if steps:
            meta.sample_hz = round(len(steps) / sum(steps), 2)
            if "sample_hz_inferred" not in meta.warnings:
                meta.warnings.append("sample_hz_inferred")
    if not kept_laps:
        meta.laps = laps
        if meta.lap_length_m <= 0:
            # where the finish is not the start, the rebuilt lap files say how far a timed lap runs
            meta.lap_length_m = _finish_of(folder, laps)
    meta.format_version = FORMAT_VERSION
    if "recovered" not in meta.warnings:
        meta.warnings.append("recovered")
    write_json_atomic(meta_path, meta_to_dict(meta))

    channels_path = folder / CHANNELS_JSON
    channels = read_json(channels_path) if channels_path.is_file() else {}
    if not isinstance(channels, dict):
        channels = {}
    channels.update(channels_from_rows(rows))
    write_json_atomic(channels_path, channels)
    return {"laps": len(meta.laps), "rows": len(rows), "damaged": stream.damaged,
            "unreadable_bytes": stream.unreadable_bytes,
            "stream": stream.sentence()}


def _finish_of(folder: Path, laps: list) -> float:
    """Where the first link of these laps begins (`laps.classify`), metres; 0.0 when none is a link."""
    from laps import columns as lap_columns

    for lap in laps:
        if lap.type == "link":
            _names, rows = lap_columns.rows_for(folder / "laps" / f"lap_{lap.number:03d}.csv")
            return float(rows[0]["lap_dist_m"])
    return 0.0


def recover_records(folder: Path) -> dict:
    """Rebuild what a folder of **records** can still say, with no stream to rebuild it from.

    A drive this build recorded (G55) has no `raw.csv.gz`: each lap is one record, appended a block at
    a time while it was driven. A killed recording therefore lost its last block and nothing else, and
    what is left is read as it stands:

    * every complete block of every lap is read (a torn block is dropped, and the rows it held are
      reported as the only loss);
    * a lap whose record has no trailer is rewritten as a complete record from the blocks that did
      reach the disk — so the folder is consistent, and the lap that was cut short is a shorter lap,
      not an unreadable file;
    * `session.json`'s lap list is rebuilt from the records themselves (`classify` and `classify_lap`,
      the same two functions the recorder uses at the line), and `channels.json` from the values;
    * the laps' facts are worked out by the same worker the recorder uses, so the pages read them
      rather than re-deriving them.

    The rows that never reached a block are the only thing lost, and the sentence says how many.
    """
    import json

    from laps import columns as lap_columns
    from laps.classify import classify_lap, ends_short_of_line
    from laps.split import classify

    folder = Path(folder)
    meta_path = folder / SESSION_JSON
    payload = read_json(meta_path) if meta_path.is_file() else {}
    meta = meta_from_dict(payload) if payload else None
    if meta is None:
        raise SystemExit(f"{folder} has no session.json; nothing to rebuild metadata from")
    paths = lap_columns.lap_files(folder)
    if not paths:
        raise SystemExit(f"{folder} has neither raw.csv.gz nor a lap record to recover from")
    length = float(meta.track_length_m or 0.0)
    summaries = []
    lost = 0
    torn: list[int] = []
    previous_reason: str | None = None
    edges: dict[int, tuple[dict, dict]] = {}
    numbers = [int("".join(char for char in path.stem if char.isdigit()) or 0) for path in paths]
    last_number = max(numbers) if numbers else 0
    for path in paths:
        number = int("".join(char for char in path.stem if char.isdigit()) or 0)
        try:
            state = lap_columns.record_state(path)
        except Exception:
            #: `record_state` raises for a file that is not a record at all — a text lap from before
            #: G55 is the ordinary case, and "not a record" is an answer, not a fault (v0.3.35).
            state = {"record": False}
        if state.get("record"):
            rows = lap_columns.load_record(path).dict_rows()
        else:
            #: **A text lap is a lap too** (v0.3.35). The first version of this fix only listed a
            #: *record* (`lap_NNN.colz`); a drive recorded before G55 keeps `lap_NNN.csv`, and a text
            #: lap with no rows was skipped the same way — leaving the same for-ever `repair`. One rule
            #: for both shapes: whatever the file holds, the lap is listed.
            try:
                _names, rows = lap_columns.rows_for(path)
            except Exception:
                # a text lap with no header, or a store that cannot be built from it: the file is
                # still there, so the lap is still listed — that is the whole point of this branch
                rows = []
        if state.get("record") and not state.get("complete"):
            torn.append(number)
            # the torn block is gone from the store already (`_walk` stops at it); make the file a
            # complete record of what is left, so nothing reads a lap that claims to be unfinished
            writer = lap_columns.RecordWriter(lap_columns.lap_record_path(path), lap_columns.load_record(path).column_list())
            for row in rows:
                writer.add(row)
            writer.close()
            lap_columns.compact(lap_columns.lap_record_path(path))
        if len(rows) < 2:
            #: **A record with no usable row is still a lap on the disk** (v0.3.35, the rig's item 1).
            #: Skipping it left `session.json` with `laps: []` beside a real `laps/lap_001.colz`
            #: (`2026-12-04_1528_…-model3`, killed in the pit wall before one row reached the disk), so
            #: the counts disagreed for ever: `inspect()` answered `repair` at every start, and the
            #: repair wrote the file again each time. The lap is listed for what it is — nothing was
            #: driven — and then the folder's two counts agree and the folder is finished.
            summaries.append(LapSummary(number=number, time_s=0.0, sector_times_s=[], valid=False,
                                        type="in",
                                        reason=(f"the record holds {len(rows)} row(s): nothing was "
                                                f"driven in this lap"),
                                        conditions={}))
            continue
        edges[number] = (rows[0], rows[-1])            # where the lap began and where it stopped
        base = float(rows[0].get("t_s") or 0.0)
        for row in rows:
            if row.get("t_s") is not None:
                row["t_s"] = float(row["t_s"]) + base      # classify wants one clock for the lap
        lap_type, valid, time_s = classify(rows, length, is_first=(number == 1),
                                           is_final=(number == last_number))
        verdict = classify_lap(rows, number=number, track_length_m=length,
                              lap_length_m=meta.lap_length_m, is_first=(number == 1),
                              is_final=(number == last_number), previous_reason=previous_reason,
                              ends_in_restart=False)
        previous_reason = verdict.reason
        if verdict.readable:
            lap_type, valid = verdict.type, verdict.valid
        if lap_type == "link" and meta.lap_length_m <= 0:
            meta.lap_length_m = float(verdict.evidence["link"]["finish_m"])
        # a lap whose record has no trailer is the lap the kill cut short: it did not reach the
        # line, and the type must say so (G57 — it was written as `timed, valid`, and only the
        # reader's own sentence kept it out of the best). `classify(..., is_final=True)` is the
        # rule that types a recording stopped before the line an `in`; the reader asks the same
        # question of the same rows, so the folder and the page now agree.
        summaries.append(LapSummary(number=number, time_s=time_s, sector_times_s=[],
                                    valid=bool(valid), type=lap_type, reason=verdict.reason,
                                    conditions={}))
    if not summaries:
        # A folder whose every record is empty is a folder nothing happened in: the recorder opened a
        # session (and lap 1's record, the moment the pit wall was up) and the drive ended before one
        # row reached the disk. There is nothing to rebuild, so there is nothing to say, and `recover`
        # writes nothing at all — not one byte of `session.json`, not one marker.
        #
        # It used to print "every record is empty; nothing was rebuilt" here, on stderr, and
        # `repair_at_start` walks the folder on **every** start (`inspect` answers `repair` for it for
        # ever: `session.json` lists no lap and `laps/lap_001.colz` is a record with no rows, so the
        # counts disagree — measured here, three shapes, both starts). So the rig read the same line at
        # every start-up about a folder it could do nothing with (rig 2026-12-05,
        # `2026-12-04_1528_…-model3`). Left alone quietly: no line, no write, the folder exactly as it
        # was. `python -m ingest.recover <folder>` — a person asking on purpose — still says it; see
        # `main`.
        return {"laps": 0, "rows": 0, "error": "empty"}
    # rig 2026-12-18: a lap that stopped before the line — the car put back in the pit box part-way
    # round, still rolling — is `in`, as the recorder writes it at the line (`ends_short_of_line`, asked
    # of the lap's last row and the next lap's first row, which is where the recorder cut it)
    whole_m = meta.lap_length_m if meta.lap_length_m > 0 else length
    for summary in summaries:
        here, following = edges.get(summary.number), edges.get(summary.number + 1)
        if (summary.type == "timed" and here is not None and following is not None
                and ends_short_of_line(here[1], following[0], whole_m)):
            summary.type = "in"
    rows_total = sum(lap_columns.record_state(path).get("rows", 0) for path in paths)
    # keep every field the lap already had: `ended_utc` is the pairing clock and `conditions` is the
    # weather (G57). A rebuilt verdict still wins for type, validity, time and reason.
    summaries = _carry_forward([entry for entry in (payload.get("laps") or []) if isinstance(entry, dict)],
                               summaries)
    meta.laps = summaries
    meta.format_version = FORMAT_VERSION
    if "recovered" not in meta.warnings:
        meta.warnings.append("recovered")
    write_json_atomic(meta_path, meta_to_dict(meta))
    channels_path = folder / CHANNELS_JSON
    channels = read_json(channels_path) if channels_path.is_file() else {}
    if not isinstance(channels, dict):
        channels = {}
    seen: set[str] = set()
    wanted = set(CANONICAL_COLUMNS[1:])
    for path in paths:
        try:
            store = lap_columns.load_record(path)
        except Exception:
            #: a **text** lap is not a record, and `channels.json` is built from records only: the
            #: values it would carry are the ones the text file has, which the reader takes from the
            #: file itself (v0.3.35 — this raised for every text lap with no store)
            continue
        for name in wanted - seen:
            array = store.array(name)
            if array is None or not len(array):
                continue
            empty = lap_columns.KIND_EMPTY.get(store.kind(name) or "")
            if (bool((array != empty).any()) if empty is not None
                    else bool((~np.isnan(np.asarray(array, dtype=np.float64))).any())):
                seen.add(name)
    channels.update({"channels": {name: (name in seen) for name in CANONICAL_COLUMNS[1:]}})
    write_json_atomic(channels_path, channels)
    from ingest.facts_worker import work as facts_work

    facts_work(folder)
    if torn:
        print(f"{folder.name}: lap(s) {torn} were still being written; each was rebuilt from the "
              f"blocks that reached the disk and lost at most its last second", file=sys.stderr)
    return {"laps": len(meta.laps), "rows": rows_total, "damaged": bool(torn),
            "unreadable_bytes": lost, "torn_laps": torn,
            "stream": "no stream: this drive is one record per lap"}


def channels_from_rows(rows: list[dict]) -> dict:
    """What the rows actually carry: a column that held a value at least once is present."""
    found: set[str] = set()
    wanted = set(CANONICAL_COLUMNS[1:])
    for row in rows:
        for name in wanted - found:
            if row.get(name) is not None:
                found.add(name)
        if len(found) == len(wanted):
            break
    return {"channels": {name: (name in found) for name in CANONICAL_COLUMNS[1:]}}


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: python -m ingest.recover <session folder>", file=sys.stderr)
        return 2
    result = recover(Path(argv[0]))
    if result.get("error") == "empty":
        # `recover_records` is quiet about an empty folder, because `repair_at_start` walks every
        # folder at every start and the rig read the same line about a folder nothing could be done
        # with for ever. A person who ran `python -m ingest.recover` (or `recover.bat`) asked on
        # purpose, so the answer is the same sentence the start-up no longer prints.
        print(f"{argv[0]}: every record is empty; nothing was rebuilt", file=sys.stderr)
        return 1
    if result.get("error"):
        return 1
    print(f"recovered {result['rows']} rows into {result['laps']} lap(s)")
    for name in result.get("removed") or []:
        print(f"removed the stale {name} (this session has {result['laps']} laps, not more)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
