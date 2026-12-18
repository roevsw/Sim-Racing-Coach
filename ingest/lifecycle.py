"""A session must survive the window being closed (A10).

`Recorder.close()` writes the **final** `session.json`, and it is not the only writer of `laps/`: since
0.3.24 the recorder appends each lap's block to `laps/lap_NNN.colz` as it goes (that is what makes a
killed drive recoverable). What `close()` alone does is finish the last block and clear the marker, so
a folder that still carries `session.inprogress` is a folder whose `close()` did not run. Every exit
path that skips it — closing the console on Windows sends `CTRL_CLOSE_EVENT`, which CPython never turns into a
signal — leaves the folder as the writer thread last left it, and the driver repairs it by hand with
`recover.bat`.

The predicate is a marker file rather than a guess about timestamps: `session.inprogress` is written
when the session opens and removed as the last act of `close()`, so **its presence means exactly
"close() did not run"**. Repair at start is then the ordinary `ingest.recover` the driver would have
run, done for them.

One repairer per folder (F5, rig v0.3.3 §1): the predicate says a folder *needs* repair, and
`ingest.lock` says *who may do it*. Two Sim Coach instances started 6 s apart both repaired one
folder and corrupted its `raw.csv.gz`, so the claim is taken before the second `inspect()` and held
until the repair is written. A folder whose lock a live process holds is skipped, never repaired.

**The repair also restores the numbers the drive can still prove (v0.3.31).** The rig's kill test of
2026-12-07 came back with every row and `recorder_stats: {}`: a 20 s run never crosses a line and
never releases the after-work, and those are the only three places the block is written, so there was
nothing to lose and nothing on disk. `restore_stats` below derives what the lap files can still say
(rows, blocks, bytes, holes, the missed-update count and its four causes) and says in the block which
keys a repair cannot know. It runs inside the folder's claim, right after `recover` and before the
marker is cleared, so a folder is only ever `ok` with a block that describes it.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from core.session import LAPS_DIR, RAW_CSV, SESSION_JSON, read_json, write_json_atomic

MARKER = "session.inprogress"
STALE_S = 180.0
OK, REPAIR, RECORDING = "ok", "repair", "recording"

#: **A folder the close judged empty and could not delete** (rig 2026-12-17). The close deletes a
#: session of fewer than `ingest.service.MIN_DRIVE_ROWS` rows and no lap; on Windows a file another
#: process holds open cannot be deleted, and the rig's delete stopped at `session.json`, leaving a
#: folder that History listed as a drive. The close now tries again for a moment, and if the folder is
#: still there it writes this file and says so on the live page; the next start finishes the delete
#: (`remove_discarded`).
DISCARD = "session.discard"


def marker_path(folder: Path) -> Path:
    return Path(folder) / MARKER


def write_marker(folder: Path) -> None:
    marker_path(folder).write_text(
        json.dumps({"pid": os.getpid(), "opened": time.time()}), encoding="utf-8"
    )


def clear_marker(folder: Path) -> None:
    marker_path(folder).unlink(missing_ok=True)


def pid_is_running(pid: int) -> bool | None:
    """True/False when we can tell, None when we cannot (the caller falls back to staleness)."""
    if pid <= 0:
        return False
    if os.name == "nt":
        # LOCAL FIX L2 (rig-reports/FIX-LIST.md): on Windows `os.kill(pid, 0)` is not a probe.
        # signal 0 == CTRL_C_EVENT, so it calls GenerateConsoleCtrlEvent and sends Ctrl+C to that
        # process group — it killed the test runner's whole console on the rig, and would stop a
        # second Sim Coach that is recording. Ask the kernel instead.
        return _win_pid_is_running(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None
    return True


def _win_pid_is_running(pid: int) -> bool | None:
    import ctypes
    from ctypes import wintypes

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    STILL_ACTIVE = 259
    ERROR_INVALID_PARAMETER = 87  # no such process
    ERROR_ACCESS_DENIED = 5       # exists, owned by someone else
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        err = ctypes.get_last_error()
        if err == ERROR_INVALID_PARAMETER:
            return False
        if err == ERROR_ACCESS_DENIED:
            return True
        return None
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return None
        return code.value == STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def _stale(folder: Path) -> bool:
    raw = Path(folder) / RAW_CSV
    try:
        return (time.time() - raw.stat().st_mtime) > STALE_S
    except OSError:
        return True


def marker_pid(folder: Path) -> int:
    """The pid the folder's marker carries, or -1 when there is no marker (or it cannot be read yet).

    A marker is created empty and filled in (`write_marker`), so another process can read it in the
    microseconds before the pid is there; -1 is the answer that is never a running process.
    """
    try:
        return int(json.loads(marker_path(folder).read_text(encoding="utf-8")).get("pid", -1))
    except (OSError, ValueError, json.JSONDecodeError, AttributeError):
        return -1


def is_recording(folder: Path) -> bool:
    """Is this folder being written **now** — the marker is there and the process that wrote it lives?

    G20 (the Laguna Seca drive): `session.inprogress` is written when the session opens and removed
    as the last act of `close()`, so a marker whose pid is still running is exactly "a recorder is
    writing this folder". A marker a killed recorder left behind is *not*: its pid is gone, and that
    folder is the interrupted one `recover` exists for. The stream reader asks this before it calls
    an unfinished gzip member "truncated" — the last member of a live stream has no trailer *yet*.

    One rule, one place: `inspect()` below and `core.csvio.recording_now()` both come through here.
    """
    if not marker_path(folder).is_file():
        return False
    return pid_is_running(marker_pid(folder)) is True


def live_written_at(folder: Path) -> tuple[str | None, float | None]:
    """**When the killed writer last got a word out** — `session.json`s mtime, as a `...Z` stamp.

    This is the one number RIG-STEPS step 7 promises and the rig measured wrong on 2026-12-08
    (22:58:17.866Z live, 22:59:03.968Z recorded): the value is only that moment **if it is read
    before anything in this process writes the file**, and `repair_at_start` did not: it called
    `ingest.recover.recover`, which rewrites `session.json` from the rows, and then asked
    `restore_stats` for the mtime — so the repair read its own write. Hence the split: this function
    is the read, `repair_at_start` takes it **before** `recover`, and `restore_stats` is handed the
    answer (`live_at=`) instead of looking again.

    Returns `(stamp, epoch_seconds)`: the stamp it puts in the block, and the float a test (or a
    comparison against a copy taken at the kill) can check it against. `(None, None)` when the file is
    not there or its times cannot be read: a repair that cannot say when keeps saying nothing rather
    than inventing a moment.
    """
    try:
        seconds = (Path(folder) / SESSION_JSON).stat().st_mtime
    except OSError:
        return None, None
    moment = datetime.fromtimestamp(seconds, timezone.utc)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z"), seconds


def restore_stats(folder: Path, *, live_at: str | None = None) -> list[str]:
    """Put back the `recorder_stats` a killed drive can still derive. Returns the keys it filled.

    Called from `repair_at_start` under the folder's claim, after `ingest.recover` has rebuilt the
    laps and before `clear_marker`, so a repaired folder never reads as `ok` with an empty block.
    Nothing is overwritten: `ingest.recorder.rebuild_stats` fills only the keys the block does not
    already carry, so a kill that happened *after* a lap (which does write the block) keeps the
    numbers it wrote, and `tests/test_g56_stats.py` pins that.

    A folder with no lap files, or a `session.json` that cannot be read, answers `[]` — a repair
    that cannot improve the file leaves it exactly as it is. Never raises for those: one folder's
    unreadable metadata must not stop the walk that repairs the rest (F6b).

    **The moment the killed writer last wrote** is `session.json`'s mtime before this function writes
    the repaired block — the only record of when the writer last got a word out, and the rig's own
    report says so: *"the file time of the old `session.json`, 18:19:09, is the only record of that
    moment, and the repair overwrote it."*

    It arrives as `live_at` (`repair_at_start` reads it with `live_written_at` **before `recover`**, which
    is v0.3.34's fix for the rig's 2026-12-08 §7: v0.3.33 read it here, after `recover` had already
    rewritten the file, so the block named the repair's own write — 22:59:03.968Z for a writer that
    had last written 22:58:17.866Z). `live_at=None` means the caller did not take it — a direct caller
    such as `tests/test_g56_stats.py` — and then this function reads the file as it stands, which is the
    best it can do and is what v0.3.33 did for everyone.
    """
    from ingest.recorder import rebuild_stats

    folder = Path(folder)
    path = folder / SESSION_JSON
    try:
        payload = read_json(path) if path.is_file() else {}
    except (OSError, ValueError):
        return []
    if not payload:
        return []
    existing = payload.get("recorder_stats") or {}
    if existing.get("rebuilt_live_at"):
        #: **the moment is a fact recorded once** (v0.3.35, the rig's item 1). `session.json`'s mtime is
        #: the killed writer's last word only until a repair writes the file; on the next start it is
        #: that repair's own write — the rig's block read 10:24:12.170Z, which was restart 3 writing it.
        #: So a recorded moment is kept and never re-read, and the sentence that carries it stops
        #: changing the file on every start (which is what made 10 drives look modified and cost 13 min).
        live_at = None
    elif live_at is None:
        #: the caller did not take the moment first (`repair_at_start` does, before `recover` writes),
        #: so this is the best this function can do: the file as it stands when it is called
        live_at, _seconds = live_written_at(folder)
    try:
        filled = rebuild_stats(folder, payload.get("recorder_stats") or {}, live_at=live_at)
    except (OSError, ValueError):
        return []
    keys = list(filled.get("rebuilt_keys") or [])
    if not keys:
        return []
    # the block and nothing else: the payload is rewritten as it was read, with one key replaced, so
    # a field this build does not know survives a repair instead of being normalised away by a
    # `meta_from_dict` round trip
    payload["recorder_stats"] = filled
    try:
        write_json_atomic(path, payload)
    except (OSError, ValueError, TypeError):
        return []
    return keys


def inspect(folder: Path) -> str:
    """`ok`, `repair` or `recording` for one session folder — the cheapest decisive rule first."""
    folder = Path(folder)
    if not (folder / SESSION_JSON).is_file():
        return OK if not (folder / RAW_CSV).is_file() else REPAIR
    if marker_path(folder).is_file():
        if is_recording(folder):
            # LOCAL FIX L7 (rig 2026-11-29): a live pid *is* a recording, whatever the file's mtime.
            # The old `and not _stale(folder)` repaired two sessions that were still being recorded
            # while the game sat paused for more than 180 s, and deleted their markers — on Windows the
            # mtime of a file held open by a writer can lag as well. Staleness is not evidence.
            return RECORDING
        return REPAIR
    try:
        payload = read_json(folder / SESSION_JSON)
    except (OSError, ValueError):
        return REPAIR
    laps = payload.get("laps") or []
    from laps.columns import lap_files as _lap_files

    try:
        lap_files = _lap_files(folder / LAPS_DIR)
    except Exception:
        #: a lap file the store cannot read at all — a text lap with no header is the ordinary case —
        #: is a folder to repair, not a traceback that stops the start-up walk (v0.3.35)
        return REPAIR
    # LOCAL FIX L3 (rig-reports/FIX-LIST.md): no `or _stale(folder)` here. Without a marker, a folder
    # whose laps agree with its lap files closed cleanly; age says nothing about it. With the stale
    # rule every finished session older than 180 s was rebuilt on every start (26 s for the
    # driver's 3 sessions, growing with each drive).
    if not laps and not lap_files:
        # closed with nothing recorded (opened, then ended straight away): nothing to repair, and
        # repair would only print "could not repair" over an empty stream
        return OK
    if not laps or len(laps) != len(lap_files):
        return REPAIR
    #: **`inspect` never raises** (v0.3.35): a text lap with no header makes the store refuse, and the
    #: answer for "I cannot read this folder" is `repair`, not a traceback that stops the start-up walk.
    for path in lap_files:
        try:
            from laps import columns as _columns

            state = _columns.record_state(path)
        except Exception:
            continue
        if not state.get("record") and path.suffix == ".colz":
            return REPAIR
    return OK


def _held_rows(folder: Path) -> int | None:
    """Rows the folder's lap files hold, counted from the files; `None` when one cannot say."""
    from laps import columns as _columns

    total = 0
    try:
        for path in _columns.lap_files(Path(folder) / LAPS_DIR):
            state = _columns.record_state(path)
            rows = state.get("rows") if state.get("record") else None
            if not isinstance(rows, int):
                return None
            total += rows
    except Exception:
        return None
    return total


def remove_discarded(base: Path) -> list[str]:
    """Delete every folder a close marked `DISCARD` and could not delete itself. Returns their names.

    The mark is the close's own judgement (no lap, fewer than `MIN_DRIVE_ROWS` rows). It is checked
    again here from the disk before anything is deleted: a folder that now holds a lap, a row count of
    a drive, or a file the store cannot count is kept, and the start says so. A folder the other window
    deleted first is simply gone. A delete that fails again is said, and tried at the next start.
    """
    import shutil

    from ingest.service import MIN_DRIVE_ROWS

    base = Path(base)
    if not base.is_dir():
        return []
    removed: list[str] = []
    for folder in sorted(p for p in base.iterdir() if p.is_dir() and (p / DISCARD).is_file()):
        laps: list | None = []
        if (folder / SESSION_JSON).is_file():
            try:
                laps = (read_json(folder / SESSION_JSON) or {}).get("laps") or []
            except (OSError, ValueError):
                laps = None                # cannot be read: not evidence of an empty folder
        rows = _held_rows(folder)
        if (marker_path(folder).exists() or laps is None or laps
                or rows is None or rows >= MIN_DRIVE_ROWS):
            print(f"[Sim Coach] kept {folder.name}: it is marked to delete but it is not empty "
                  f"(laps {laps if laps is None else len(laps)}, rows {rows})", flush=True)
            continue

        def _gone_already(_function, _path, exc) -> None:
            if not isinstance(exc, FileNotFoundError):     # the other window deleted it first
                raise exc

        try:
            shutil.rmtree(folder, onexc=_gone_already)
        except OSError as exc:
            print(f"[Sim Coach] could not delete the empty session {folder.name}: "
                  f"{type(exc).__name__}: {exc}; it is tried again at the next start", flush=True)
            continue
        removed.append(folder.name)
        print(f"[Sim Coach] deleted an empty session the last run could not delete: {folder.name}",
              flush=True)
    return removed


def repair_at_start(base: Path) -> list[str]:
    """Repair every folder a killed session left behind. Idempotent; returns what it touched.

    One repairer per folder (F5, rig v0.3.3 §1): the folder is claimed with `ingest.lock` *before*
    it is inspected a second time and repaired, and the claim is held until the repair is finished.
    A folder whose lock belongs to a live process — a recording in progress, or the other Sim Coach
    that was started 6 s after this one — is skipped and named. Nothing waits: it has nothing to add.

    The cheap `inspect()` before the lock is only there to leave finished folders alone; it is
    repeated under the lock, because between the two calls another process may have repaired the
    folder or started recording into it.
    """
    base = Path(base)
    if not base.is_dir():
        return []
    from ingest.lock import folder_lock
    from ingest.recover import recover

    repaired: list[str] = []
    for folder in sorted(p for p in base.iterdir() if p.is_dir()):
        state = inspect(folder)
        if state != REPAIR:
            continue
        with folder_lock(folder) as lock:
            if not lock.held:
                print(f"[Sim Coach] skipped {folder.name}: {lock.note or lock.holder} — "
                      f"another Sim Coach is using it", flush=True)
                continue
            if inspect(folder) != REPAIR:            # repaired by the other instance meanwhile
                continue
            #: **before the repair writes anything** (v0.3.34, the rig's §7). `recover` rewrites
            #: `session.json` from the rows, so a moment read *after* it is the repair's own write:
            #: the rig read 22:59:03.968Z for a writer that had last written 22:58:17.866Z. Read here,
            #: under the claim and before `recover`, it is the killed writer's last word.
            live_at, _live_seconds = live_written_at(folder)
            try:
                result = recover(folder, lock=lock)
            except (SystemExit, OSError) as exc:
                # `recover` refuses politely rather than raising for what it can see coming; this is
                # the other half (F6b). A folder-level refusal — on Windows a `PermissionError:
                # [WinError 5]` from a replacement or a rename onto a file another handle holds — must
                # end as one folder skipped with a reason, not as the end of the walk: the folders
                # after this one still need repairing, and the next start tries this one again
                # (its marker is still there).
                print(f"[Sim Coach] could not repair {folder.name}: {exc}", flush=True)
                continue
            # before the marker goes, so a folder that reads `ok` also answers for its own rows
            filled = restore_stats(folder, live_at=live_at)
            clear_marker(folder)
            if result.get("rows"):
                repaired.append(folder.name)
                print(f"[Sim Coach] repaired an interrupted session: {folder.name} "
                      f"({result['rows']} rows, {result['laps']} lap(s))", flush=True)
            if filled:
                # the rig's kill test, 2026-12-07: every row back and `recorder_stats` `{}`. The
                # drive now says what the rows still prove, and which keys it cannot (`rebuilt`).
                print(f"[Sim Coach] rebuilt {len(filled)} recording number(s) for {folder.name} "
                      f"from its lap files: {', '.join(filled)}", flush=True)
    return repaired
