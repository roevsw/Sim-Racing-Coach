"""The lap's after-work, in its own process: compact the record, then work out its facts.

Why a process and not a thread (rig 2026-12-04): *"Building the facts 'at low priority' in a thread of
the same Python process still shares the interpreter lock with the recording loop. Put that work where
it cannot delay a frame (a separate low-priority process, or after the session ends) and make the
recorder never wait for it."* So the recorder starts this module with `subprocess.Popen`, gives it no
pipe, and never calls `wait()` or `join()` on it. Nothing it does can delay a frame; its worst failure
costs a page some speed, and the lap it works on is already on disk in its record.

**Idle is not enough, and v0.3.24 proved it (G56, rig 2026-12-04).** The v0.3.24 recorder started
this module at `IDLE_PRIORITY_CLASS` — and AMS2 still froze for 2.7–3.1 s about two seconds after
every lap line, while the whole PC's CPU fell from 85 % to 45–65 %. `IDLE_PRIORITY_CLASS` lowers the
**CPU** priority only: the child's **disk** and **memory** priorities stayed at normal, and the
machine is an HDD (95 % full) that the game streams the track from. So this module now asks for the
whole background mode, and it spreads its I/O out:

* `_go_idle()` opens with `SetPriorityClass(GetCurrentProcess(), PROCESS_MODE_BACKGROUND_BEGIN)`
  (0x00100000) — Windows' own switch for CPU **and** I/O **and** memory priority, the one the task
  manager's "Background" is. It is the first thing the process does, before it imports numpy or
  reads a byte — and, since v0.3.26, it **reads the priority class back** and reports what it got
  (`--priority-report` prints the dict as one line on stderr; when the mode did not take, the child
  leaves the same dict in a file named by its pid and the recorder puts the sentence in
  `session.json`'s warnings). v0.3.25 asked and never looked; the rig's child was at `0x20`
  (`NORMAL_PRIORITY_CLASS`) the whole time;
* `_read_ahead()` reads a record in `CHUNK_BYTES` pieces with `PACE_S` between them, so the disk
  sees at most 4 MB at a time with a 40 ms gap for the game's own streaming (the compaction that
  follows then reads the file out of the page cache, and the same bytes are read exactly once);
* `PACE_S` is also the breath between one lap's work and the next, and between the read and the
  rewrite, so two laps never arrive at the disk as one burst;
* `--no-pace` (or `PACE_S=0`) is for a machine that is not recording — a test, or `recover.bat`
  on a folder the driver is not driving. It is never the default.

The recorder decides *when*: it starts this module only when the **game's own state** says the car is
not being driven — `in_pit` or `paused` from `core.contract.SourceStatus`, never an inference from
distance and speed (`ingest/recorder.py:_may_run_after_work`) — or at the end of the session, one lap
at a time. A source that cannot report pit state (replay, a synthetic feed, the SimHub bridge) is
documented there as "the after-work waits for the session end". This module still does not know what
a car is; it does what it is told, slowly.

What it does for a folder, in lap order:

1. **compact** every lap's record (`laps.columns.compact`): the recorder appends uncompressed blocks so
   that a kill can never leave half a deflate stream and so that no compression happens while a car is
   on track; the finished lap becomes one compressed block per column — 2.19 MB where the raw blocks
   are 6.67 MB, and 12.12 MB where the lap is text. This is where the 5.5× comes from, and it happens
   here, at idle priority, after the line. The lap's verdict (`session.json`'s `valid`) is written into
   the record's `lap_valid` column at the same moment, exactly as a text lap file carried it (§16 N5).
2. **write the lap's facts** (`laps.facts.write`, whose schema is set there — this module never touches it): the
   200 m sector marks, the excursions, the drawn line. One lap, once, when it can no longer change.
3. Re-check the whole folder: a lap whose record has no trailer is still being recorded (or was
   killed) and is left alone — `ingest.recover` is the tool for a killed one.

    python -m ingest.facts_worker <session folder> [--lap N]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

#: `PROCESS_MODE_BACKGROUND_BEGIN` (winbase.h): Windows lowers this process's CPU priority to idle,
#: its disk and network priority to very low, and its memory priority to the lowest. The counterpart
#: is `PROCESS_MODE_BACKGROUND_END` (0x00200000), which the process itself must call to undo it —
#: exiting with the mode still on is fine and documented (MSDN: "the process exits"), and the
#: recorder's children are short-lived by design (one lap each).
PROCESS_MODE_BACKGROUND_BEGIN = 0x00100000
PROCESS_MODE_BACKGROUND_END = 0x00200000
#: `SetPriorityClass(..., END)` fails with these when the mode is not on: the documented probe for
#: "is this process really in background mode", since `GetPriorityClass` cannot say (v0.3.26,
#: Win32 audit §2 — it returns one of six classes and has no mode bit).
ERROR_PROCESS_MODE_NOT_BACKGROUND = 403
THREAD_MODE_BACKGROUND_BEGIN = 0x00010000
#: The CPU-only halves, as `GetPriorityClass` reports them (processthreadsapi.h). `IDLE_PRIORITY_CLASS`
#: is what v0.3.24 relied on and what this module now *reads back* instead of assuming.
IDLE_PRIORITY_CLASS = 0x00000040
NORMAL_PRIORITY_CLASS = 0x00000020
#: `ERROR_PROCESS_MODE_ALREADY_BACKGROUND` (winerror.h): `SetPriorityClass(..., BEGIN)` **fails** when
#: the process is already in background mode (MSDN says so in as many words). That is the mode being
#: on, not a failure, and it must not be reported as one.
ERROR_PROCESS_MODE_ALREADY_BACKGROUND = 402

#: The interval the frame loop asks the source for the child's own report of what it achieved: the
#: child writes it only when it did **not** get background mode, and the parent reads it here, on the
#: writer thread, the first time it reaps the child (G56, rig 2026-12-04: "must report what it
#: achieved so the rig's log says the truth"). A file and not a pipe: this module is started with no
#: pipe to read and the recorder must never wait for it.
PRIORITY_REPORT_PREFIX = "simcoach-priority-"

#: The largest piece a record is read in, and the breath after each piece. A lap's record is ~6.7 MB
#: of raw blocks, so 4 MB and 40 ms means the game gets a window twice a lap's compaction instead of
#: one 6.7 MB burst. Both are deliberately small numbers: this module has nothing to be late for.
CHUNK_MB = 4.0
CHUNK_BYTES = int(CHUNK_MB * 1024 * 1024)
PACE_S = 0.04


def _go_idle(background: bool = True, kernel32: Any | None = None) -> dict[str, Any]:
    """Be the least important process on the machine — CPU *and* disk — and **say what worked**.

    Before v0.3.25 this returned on Windows, on the reasoning that the parent's `Popen` flags had
    said `IDLE_PRIORITY_CLASS` already. They had, and that is only the CPU half: the rig's freeze
    happened with the child at idle CPU and normal disk priority, on an HDD shared with the game.
    `PROCESS_MODE_BACKGROUND_BEGIN` is the switch that covers the other two, and it may only be
    called by the process itself (`SetPriorityClass` takes a handle, and the handle is its own).

    v0.3.25 called it and **nothing checked**: the rig read the child's class back as `0x20`
    (`NORMAL_PRIORITY_CLASS`), and the whole of this module's care was worth nothing on that
    machine. So this function now, in order:

    1. declares `argtypes`/`restype` for **every** call it makes. A `HANDLE` is a pointer: with
       `GetCurrentProcess.restype` left at the ctypes default (`c_int`) the pseudo-handle `-1`
       comes back as `0xFFFFFFFF`, and passing that to a 64-bit `HANDLE` argument is the
       truncation class of bug this project has already paid for once;
    2. asks for `PROCESS_MODE_BACKGROUND_BEGIN`;
    3. **confirms it with the documented probe**: `SetPriorityClass(..., PROCESS_MODE_BACKGROUND_END)`
       succeeds **only** while the process is in background mode (403 when it is not), so the function
       asks to end it and puts it back on if that took. The class is read too, for the report — but it
       can neither confirm nor deny the mode: `GetPriorityClass` documents six classes (0x20, 0x40,
       0x80, 0x100, 0x4000, 0x8000) and **no background bit**, so a process at NORMAL that entered the
       mode may read back its old class. Two drafts of this function got that wrong in opposite
       directions — v0.3.25 trusted the return value and never looked, and v0.3.26's first fix
       demanded the 0x00100000 bit from a call that can never return it;
    4. on failure keeps `ctypes.get_last_error()`, and falls back to `IDLE_PRIORITY_CLASS` (the CPU
       half, which is what the parent asked for at creation and did not get) and to
       `THREAD_MODE_BACKGROUND_BEGIN` for this thread (the I/O half without the memory priority),
       reading *both* back;
    5. returns all of it, so the child can print it and the recorder can put it in `session.json`.

    `ERROR_PROCESS_MODE_ALREADY_BACKGROUND` is the mode being on already: MSDN documents that
    `SetPriorityClass(..., PROCESS_MODE_BACKGROUND_BEGIN)` **fails** in that case, so treating it as
    a failure would report the one state that is fully correct as broken.

    The dict is `{"mode": "background"|"idle"|"nice"|"none", "priority_class": int|None,
    "error": int|None, "thread": {"mode", "priority", "error"}, "asked": "background"|"none",
    "ok": bool, "note": str}`. `mode` is what the process **achieved**; `asked` is what was wanted;
    `ok` is the two agreeing. On POSIX `mode` is `"nice"` (`os.nice(19)`) and there is no class.

    `kernel32` is injectable so the whole Windows path can be exercised on Linux, where it is not a
    Windows question but a bookkeeping one (see `tests/test_g56_windows.py`); an injected `kernel32`
    takes the Windows path on any platform, which is the only reason that test can exist.
    """
    report: dict[str, Any] = {"mode": "none", "priority_class": None, "error": None,
                              "thread": None, "asked": "background" if background else "none",
                              "ok": not background, "note": ""}
    if os.name != "nt" and kernel32 is None:
        try:
            os.nice(19)
        except (OSError, AttributeError):           # pragma: no cover - nothing else to do
            report["note"] = "posix: os.nice(19) failed"
            return report
        report.update(mode="nice", ok=True, note="posix: os.nice(19)")
        return report
    if not background:                              # pragma: no cover - Windows only
        return report                               # the A/B arm: ask for nothing, change nothing

    import ctypes                                 # noqa: PLC0415 - Windows only, and only when asked

    if kernel32 is None:                            # pragma: no cover - Windows only
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    last_error = getattr(kernel32, "get_last_error", None) or ctypes.get_last_error
    # every one of them, in one place, so the next reader can see there is no default left anywhere
    handle_t, dword_t, bool_t = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = handle_t
    kernel32.GetPriorityClass.argtypes = [handle_t]
    kernel32.GetPriorityClass.restype = dword_t
    kernel32.SetPriorityClass.argtypes = [handle_t, dword_t]
    kernel32.SetPriorityClass.restype = bool_t
    kernel32.GetCurrentThread.argtypes = []
    kernel32.GetCurrentThread.restype = handle_t
    kernel32.GetThreadPriority.argtypes = [handle_t]
    kernel32.GetThreadPriority.restype = ctypes.c_int
    kernel32.SetThreadPriority.argtypes = [handle_t, ctypes.c_int]
    kernel32.SetThreadPriority.restype = bool_t

    process = kernel32.GetCurrentProcess()
    entered = bool(kernel32.SetPriorityClass(process, PROCESS_MODE_BACKGROUND_BEGIN))
    if not entered:
        code = last_error()
        if code == ERROR_PROCESS_MODE_ALREADY_BACKGROUND:
            entered, code = True, None               # the mode is on: that is the goal, not a failure
        else:
            report["error"] = code
    # **The confirmation is the END probe, not the class** (the Win32 audit, v0.3.26). `GetPriorityClass`
    # documents six classes and no mode bit, so it can neither confirm nor deny the mode — a process
    # at NORMAL that entered background mode may well read back 0x20. MSDN: `SetPriorityClass(...,
    # PROCESS_MODE_BACKGROUND_END)` succeeds *only* if the process is in background mode, and fails
    # with `ERROR_PROCESS_MODE_NOT_BACKGROUND` (403) otherwise. So: ask to end it, and put it back on
    # if the end took. That is a documented answer, not an inference.
    confirmed = False
    if entered:
        try:
            confirmed = bool(kernel32.SetPriorityClass(process, PROCESS_MODE_BACKGROUND_END))
        except Exception:                            # pragma: no cover - a fake without END
            confirmed = False
        if confirmed:
            kernel32.SetPriorityClass(process, PROCESS_MODE_BACKGROUND_BEGIN)   # still want it on
        else:
            report["probe_error"] = last_error()
    achieved = kernel32.GetPriorityClass(process)
    report["priority_class"] = None if achieved is None else int(achieved) & 0xFFFFFFFF
    report["confirmed"] = bool(confirmed)
    if entered:
        report.update(mode="background", ok=True, error=None,
                      note="" if confirmed else
                      ("the call said the mode was granted, but the documented END probe refused it "
                       f"({report.get('probe_error')}), so the mode is not proven; the class reads "
                       + _hex(report["priority_class"])))
        return report

    # The whole mode did not take. Ask for the CPU half as a class (never assume the parent's
    # creation flag arrived, which is exactly what the rig found) and for the I/O half on this
    # thread, then read both back.
    thread: dict[str, Any] = {"mode": "none", "priority": None, "error": None}
    idle_ok = bool(kernel32.SetPriorityClass(process, IDLE_PRIORITY_CLASS))
    idle_error = None if idle_ok else last_error()
    now_class = kernel32.GetPriorityClass(process)
    report["priority_class"] = None if now_class is None else int(now_class) & 0xFFFFFFFF
    handle = kernel32.GetCurrentThread()
    if kernel32.SetThreadPriority(handle, THREAD_MODE_BACKGROUND_BEGIN):
        thread["mode"] = "background"
    else:
        thread["error"] = last_error()
    priority = kernel32.GetThreadPriority(handle)
    thread["priority"] = None if priority is None else int(priority)
    report["thread"] = thread
    idle = (report["priority_class"] is not None
            and (report["priority_class"] & 0xFFFFFFFF) == IDLE_PRIORITY_CLASS)
    report["mode"] = "idle" if (idle or thread["mode"] == "background") else "none"
    report["ok"] = False                    # what was asked for is background mode, and this is not it
    report["note"] = ("the class reads back as " + _hex(report["priority_class"])
                      + ("" if idle else ", not IDLE_PRIORITY_CLASS")
                      + (f"; the idle class was refused too ({idle_error})" if idle_error else ""))
    return report


def _hex(value: int | None) -> str:
    return "unknown" if value is None else f"0x{value:x}"


def priority_report_path(pid: int) -> Path:
    """Where a child leaves the one line its parent could not otherwise hear (G56).

    The parent starts this module with `stderr=DEVNULL` and no pipe, on purpose: a child that writes
    into a pipe nobody drains can block for ever, and a recorder that reads one can block a close.
    A file named by the child's pid needs neither: the parent knows the pid the moment `Popen`
    returns, reads it when it reaps the child (never before), and unlinks it.
    """
    return Path(tempfile.gettempdir()) / f"{PRIORITY_REPORT_PREFIX}{int(pid)}.json"


def write_priority_report(report: dict[str, Any], pid: int | None = None) -> Path | None:
    """Leave `report` where this process's parent will look for it. Never fatal."""
    path = priority_report_path(os.getpid() if pid is None else pid)
    try:
        path.write_text(json.dumps(report, sort_keys=True), encoding="utf-8")
    except OSError:                                 # a temp dir we cannot write: the line is lost
        return None
    return path


def read_priority_report(pid: int) -> dict[str, Any] | None:
    """The report a child at `pid` left, and remove it — or `None` when it left none."""
    path = priority_report_path(pid)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        path.unlink()
    except OSError:                                 # pragma: no cover - nothing else to do
        pass
    try:
        report = json.loads(text)
    except ValueError:                              # pragma: no cover - a half-written file
        return None
    return report if isinstance(report, dict) else None


def priority_line(report: dict[str, Any]) -> str:
    """The one sentence the rig's log gets: what was asked for, what happened, and why."""
    thread = report.get("thread") or {}
    parts = [f"facts_worker priority: asked for {report.get('asked')}, "
             f"got {report.get('mode')} (class {_hex(report.get('priority_class'))}"]
    if report.get("error") is not None:
        parts.append(f", error {report['error']}")
    if thread:
        parts.append(f", thread {thread.get('mode')}"
                     f" {thread.get('priority') if thread.get('priority') is not None else '?'}")
    parts.append(")")
    if report.get("note"):
        parts.append(f": {report['note']}")
    return "".join(parts)


def _pause(seconds: float, sleeper: Callable[[float], None] = time.sleep) -> None:
    """The one place this module waits, so a test can count the waits instead of timing them."""
    if seconds and seconds > 0:
        sleeper(seconds)


def _read_ahead(path: Path, *, chunk_bytes: int = CHUNK_BYTES, pace_s: float = PACE_S,
                sleeper: Callable[[float], None] = time.sleep) -> int:
    """Read a file in pieces with a breath between them, and say how many bytes it holds.

    The compaction that follows reads the same file again (`laps.columns.compact` is one atomic
    rewrite of one record — the container's blocks are the smallest unit it can touch), and by then
    the bytes are in the page cache: the **disk** read is the one done here, in ≤ 4 MB pieces, so a
    game streaming the track off the same 95 %-full HDD waits 40 ms at a time instead of 6.7 MB.

    A file that vanishes between the two reads is the caller's problem, not this function's.
    """
    total = 0
    try:
        with path.open("rb") as handle:
            while True:
                piece = handle.read(chunk_bytes)
                if not piece:
                    break
                total += len(piece)
                _pause(pace_s, sleeper)
    except OSError:
        return 0
    return total


def _number(path: Path) -> int:
    digits = "".join(char for char in path.stem if char.isdigit())
    return int(digits) if digits else 0


def work(folder: str | Path, *, lap: int | None = None, compact: bool = True,
         pace_s: float = PACE_S, chunk_bytes: int = CHUNK_BYTES,
         sleeper: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    """Do the after-work for one folder. Never raises: a worker that dies helps nobody.

    `pace_s` is the breath after each 4 MB piece of a record read, and between one lap's work and
    the next (`_read_ahead`). `pace_s=0` is the unpaced arm: a test, or a folder nobody is
    recording into. `sleeper` is injectable so a test can count the waits rather than time them.
    """
    from core.session import SESSION_JSON, read_json
    from laps import columns as lap_columns
    from laps import facts as lap_facts

    folder = Path(folder)
    payload: dict = {}
    meta_path = folder / SESSION_JSON
    if meta_path.is_file():
        try:
            payload = read_json(meta_path) or {}
        except (OSError, ValueError):         # a session.json mid-write is not a reason to skip
            payload = {}
    declared = float(payload.get("track_length_m") or 0.0)
    verdicts = {}
    for entry in payload.get("laps") or []:
        try:
            verdicts[int(entry.get("number"))] = 1 if entry.get("valid") else 0
        except (TypeError, ValueError):
            continue

    done: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for path in lap_columns.lap_files(folder):
        number = _number(path)
        if lap is not None and number != lap:
            continue
        try:
            state = lap_columns.record_state(path) if lap_columns.is_record(path) else {}
        except OSError as exc:
            skipped.append({"lap": number, "why": f"unreadable: {exc}"})
            continue
        if state and not state.get("complete"):
            # still being recorded, or a recording that was killed: its tail is `recover`'s business
            skipped.append({"lap": number, "why": "the record has no trailer (still recording)"})
            continue
        fresh = lap_facts.read(path) is not None
        if compact and state and not state.get("compressed", True):
            # G56: the disk read is done here, in 4 MB pieces with a breath between them, so that
            # the compaction's own `read_bytes` finds the file in the page cache and the HDD the
            # game is streaming from sees a series of small reads instead of one burst.
            read_bytes_count = _read_ahead(path, chunk_bytes=chunk_bytes, pace_s=pace_s,
                                           sleeper=sleeper)
            _pause(pace_s, sleeper)       # ...and a breath before the rewrite, too
            try:
                info = lap_columns.compact(path, lap_valid=verdicts.get(number))
            except (OSError, lap_columns.StoreError) as exc:
                skipped.append({"lap": number, "why": f"could not compact: {exc}"})
                continue
            info["read_ahead"] = read_bytes_count
            fresh = False                 # the file changed: a record made of other bytes
            done.append({"lap": number, "compacted": info})
            _pause(pace_s, sleeper)
        if not fresh:
            try:
                facts = lap_facts.write(path, lap=number, declared_m=declared)
            except Exception as exc:      # facts are an accelerator, never a recorded lap
                skipped.append({"lap": number, "why": f"facts: {type(exc).__name__}: {exc}"})
                continue
            done.append({"lap": number, "facts": facts is not None})
        else:
            done.append({"lap": number, "facts": "kept"})
    return {"folder": folder.name, "laps": done, "skipped": skipped}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="ingest.facts_worker",
                                     description="Compact a lap's record and work out its facts.")
    parser.add_argument("folder", type=Path, nargs="?",
                        help="a session folder (not needed with --priority-report)")
    parser.add_argument("--lap", type=int, default=None, help="only this lap number")
    parser.add_argument("--quiet", action="store_true", help="say nothing")
    parser.add_argument("--pace-s", type=float, default=PACE_S,
                        help=f"the breath after each read piece (default {PACE_S} s; 0 = none)")
    parser.add_argument("--chunk-mb", type=float, default=CHUNK_MB,
                        help=f"the most a read asks the disk for at once (default {CHUNK_MB} MB)")
    parser.add_argument("--no-pace", action="store_true",
                        help="do not spread the I/O out (a test, or a folder nobody is recording)")
    parser.add_argument("--no-background", action="store_true",
                        help="do not ask the system for background mode: the A/B arm that says "
                             "what the mode is worth (Windows; a no-op elsewhere)")
    parser.add_argument("--priority-report", action="store_true",
                        help="lower this process, print what it achieved as one JSON line on "
                             "stderr, and exit: the probe the rig runs by hand, and what the "
                             "Windows test asserts on")
    args = parser.parse_args(argv)
    report = _go_idle(background=not args.no_background)
    if args.priority_report:
        print(json.dumps(report, sort_keys=True), file=sys.stderr)
        return 0
    if not report.get("ok"):
        # G56: the parent has no pipe to this process (by design), so the one thing it must hear —
        # "background mode did not take, and here is the error" — goes into a file named by our pid.
        # The recorder reads it when it reaps this process and puts the sentence in `session.json`;
        # nothing is lost if it is never read (the child still did the work, just louder).
        write_priority_report(report)
        print(priority_line(report), file=sys.stderr)
    if args.folder is None:
        print("no session folder given", file=sys.stderr)
        return 2
    if not args.folder.is_dir():
        print(f"no such folder: {args.folder}", file=sys.stderr)
        return 2
    pace_s = 0.0 if args.no_pace else max(0.0, args.pace_s)
    result = work(args.folder, lap=args.lap, pace_s=pace_s,
                  chunk_bytes=max(1, int(args.chunk_mb * 1024 * 1024)))
    if not args.quiet:
        laps = result["laps"]
        print(f"{result['folder']}: {len(laps)} lap(s) after-work")
        for entry in laps:
            if "compacted" in entry:
                info = entry["compacted"]
                print(f"  lap {entry['lap']}: record {info['before']:,} -> {info['after']:,} bytes"
                      f" ({info.get('read_ahead', 0):,} read in pieces)")
        for entry in result["skipped"]:
            print(f"  lap {entry['lap']}: skipped — {entry['why']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
