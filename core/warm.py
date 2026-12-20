"""The work a page needs that can be done **before** the driver opens it (2026-12-04).

The rig's first page after the install took **237 s once** and the app's own words for it were
"facts built". What is built there is not a mystery: a page over one drive asks the whole pool two
questions — the personal best (`laps.pb`) and the ideal lap's sector sync (`analysis.theory`, which
reads every lap of every drive in the family) — and both of them read per-lap columns that had never
been worked out on this machine. On the rig that is 61 column files and 8 facts folders in one
page's path; here, on a 37-folder pool, one Report page of the 17-lap drive reads **119 laps' four
columns from 37 folders** (measured: `series.columns` holds 252 MB after that page).

Every one of those answers is a property of a lap that has finished being written, and
`laps.facts` already stores them beside the drive. So the work can be done once, after the port is
bound and before the browser is opened, at low priority, in a **process of its own** (v0.3.25). This
module is that sweep:

* one folder at a time, a breath between folders (`pause_s`), so a start-up sweep never hammers the
  core the recorder's loop needs — the same rule `core.serve.warm_verdicts` follows;
* it **never waits for a page and no page waits for it**: a page that needs a folder builds that
  folder's answer itself, exactly as it did before this module existed (`laps.facts.read` misses,
  `laps.facts.write` fills). A miss costs time, never an answer;
* it never raises: a folder that cannot be read is counted and the sweep moves on (§13 D1);
* it skips a folder being recorded (`session.inprogress`), whose last lap is still being written;
* `SIMCOACH_WARM=0` turns it off (a driver on a battery, or a rig measuring a cold page on purpose);
  `SIMCOACH_WARM=thread` runs it in this process instead of spawning the worker (a test, or a
  machine where spawning an interpreter is not wanted).

**What it builds, in this order** (v0.3.25, G54 — the rig's "a first visit to a drive is 1–15 s"):

1. **the pool's summaries** (`store_pool`): `core.session.summary` for every finished folder, kept in
   `core.verdicts`. A page's personal best, its ideal and its own drive's record all ask the pool
   first, so this is the pass that makes the other four cheap. It also keeps the answer for a folder
   `summary` itself will not keep — a folder with no readable rows, which is 12 of the rig's 59
   drives (a 424-byte stream and no `laps/`) — because that answer is a property of a finished
   folder too, and it was being worked out again by **every** page that walked the pool (the rig's
   `test_page_store.py:111`: "12 folder reads for four stored tabs").
2. **each lap's facts** (`laps.facts.of_folder`) — the 200 m sector marks, the excursions, the line.
3. **each lap's column store** where the drive is a text-lap one: a lap's `.colz` is what every later
   reader inflates instead of parsing 12 MB of text, and the first Lines page with the ideal used to
   build it (0.3 s a lap, measured here).
4. **the drive's page record** (`analysis.report.page_report`): the rig's "a first visit to a drive
   is 1–15 s (median 2.5)" is exactly one `build_report` — the record is what makes the *next* visit
   0.15 s, and until v0.3.25 nothing built it until the driver clicked.
5. **the ideal** (`core.ideal_overlay.ideal_lap`): the pool's best-of-each-sector answer, which the
   Report's sentence and the Lines tab's tick box both print.

What it does **not** do: draw the ideal's line (`core.ideal_overlay.build_line`), which is a
function of the *page* the driver asked for — the ticked laps, the band, the joins — and not of a
finished drive.

**Why a process** (rig 2026-12-04): *"the first page after the install is 160 s and the app was busy
about 210 s … this must not share the lock with recording."* A thread in the recorder's process holds
the interpreter lock for every one of those seconds, so a frame that arrives while a lap's facts are
being measured waits for them. `core.warm_worker` is that sweep in a second process, spawned at idle
priority with no pipe and never waited for — the same shape `ingest.facts_worker` has, and the
recorder never learns whether it is running.

**Two rules the rig added to it (G54, 2026-12-05)**, and this module is where both live:

* **one sweep per `sessions` folder** — the rig runs two windows over one pool, and v0.3.25 started
  one sweep from each (*"two of them … about 565 s of CPU each"*). `take_claim` puts a claim file
  beside the cache (`claim_path`), the second worker exits at once, and a claim whose worker died is
  taken over (`live_claim`: the pid is gone, or the heartbeat is older than `CLAIM_STALE_S`);
* **never while a drive is on track** — the sweep is 11 minutes of CPU and disk at start-up *"and
  the driver may start driving"*. `recording_folders` is `ingest.lifecycle.is_recording`'s rule, and
  `warm_laps(defer_while_recording=True)` builds nothing when one of them is live; the worker waits
  the drive out (`wait_for_track`) and sweeps when it ends.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Sequence

from core import no_window, state

__all__ = ["SETTING", "PAUSE_S", "WORKER_MODULE", "CLAIM_STALE_S", "TRACK_POLL_S", "enabled",
           "in_process", "warm_laps", "store_pool", "start_warm", "start_warm_laps", "spawn_worker",
           "_WARM_THREAD", "claim_directory", "set_claim_directory", "claim_path", "read_claim",
           "live_claim", "take_claim", "Claim", "recording_folders", "wait_for_track",
           "CREATION_FLAGS", "asked_priority", "priority_report_path", "read_priority_reports",
           "remember_priority", "priority_state", "LAST_SPAWN", "process_tree", "PROCESSENTRY32W",
           "redo_live", "redo_state", "remember_redo", "REDO_KEYS",
           "TH32CS_SNAPPROCESS", "LAST_PROCESS_WALK"]

#: `SIMCOACH_WARM=0` turns the start-up sweep off; `=thread` keeps it in this process.
SETTING = "SIMCOACH_WARM"

#: The breath between two folders, in seconds. The sweep records in another process now, but it is
#: still the machine the game is running on: the answers are spent on the *next* page, so a slower
#: sweep costs the driver nothing (`core.serve.warm_verdicts`' own reason for its 0.2 s).
PAUSE_S = 0.05

#: The module the sweep runs as when it is a process of its own (`python -m core.warm_worker`).
WORKER_MODULE = "core.warm_worker"

_LOCK = threading.Lock()
_WARM_THREAD: "threading.Thread | None" = None
#: The worker process this process started, so a second start-up asks it instead of a third copy.
_WORKER: "subprocess.Popen | None" = None
#: What the last sweep did, for a test (or a rig log) to read instead of timing the thread.
LAST: dict[str, Any] = {}


def enabled() -> bool:
    """Is the sweep on? Anything but a plain "0"/"no"/"off"/"false" is on — a typo must not disable it."""
    return os.environ.get(SETTING, "").strip().lower() not in ("0", "no", "off", "false")


def in_process() -> bool:
    """Run the sweep in this process (`SIMCOACH_WARM=thread`) instead of spawning the worker?"""
    return os.environ.get(SETTING, "").strip().lower() == "thread"

# ------------------------------------------------------------------------------------------------
# one sweep per pool: the claim file
# ------------------------------------------------------------------------------------------------
# The rig runs two windows over one `sessions/` folder (the game window and the second screen), and
# v0.3.25 spawned one sweep from each: *"two of them (one per window, same pool). Both ran from 15 s
# to about 655 s after start, about 565 s of CPU each, and peaked at 1,096 and 1,169 MB private"*
# (rig 2026-12-05, step 1). Two sweeps over one pool do the same work twice, on the machine the game
# is running on, and the second one is not a page's business either.
#
# So a sweep **claims** the `sessions` folder it is about to warm, and a second one over the same
# folder exits at once and says so. The claim is not a lock on the folder (a page never takes it and
# is never blocked by it): it answers exactly one question — "is another process already warming
# this pool?" — and every failure of the answer falls back to *not* running the sweep, because a
# missed sweep costs a slow page and nothing else.
#
# It is released when the worker finishes, and it cannot outlive a worker that was killed:
#   * the record names its **pid**, and `ingest.lifecycle.pid_is_running` (the rule the recording
#     marker already uses) says whether that process still exists;
#   * the sweep **touches** the file after every folder (`CLAIM_STALE_S` is well over the longest
#     single folder we measure, ~10 s on the rig's 37 folders in 11 min), so a pid that Windows has
#     since handed to another process cannot keep a dead claim alive for more than that.
# A claim on a *different* `sessions` folder is a different file (`claim_path` hashes the folder), so
# a second install, a replay or a test with its own pool still gets its own sweep.
#
#: How long a claim with no heartbeat is still believed. The sweep touches its claim after every
#: folder, so this only ever matters for a worker that was killed and whose pid is still in use.
CLAIM_STALE_S = 300.0

#: How often a sweep waiting for a drive to end looks again. A drive is tens of minutes; 10 s costs
#: nothing and the wait is the point (the game has the machine while the car is on track).
TRACK_POLL_S = 10.0

#: Set by a test (or a build that keeps its cache elsewhere): where the claims live. `None` =
#: `<project root>/.cache/warm`.
_CLAIM_DIRECTORY: Path | None = None


def claim_directory() -> Path:
    """Where the claims are written — `<project root>/.cache/warm`, never inside the drive folder.

    Through `core.state`, so a test run's claims (and the page mark beside them, `page_path`) land
    in that run's own root instead of the install's: the rig found `page.json` holding pytest's pid
    on 2026-12-07 (step 9), and a sweep started by a test is a process whose claim is a write too.
    """
    if _CLAIM_DIRECTORY is not None:
        return Path(_CLAIM_DIRECTORY)
    return state.cache_directory("warm")


def set_claim_directory(path: str | Path | None) -> None:
    """Point the claims somewhere else (a test) — the same rule `laps.facts.set_directory` follows."""
    global _CLAIM_DIRECTORY
    _CLAIM_DIRECTORY = None if path is None else Path(path)


def pool_directory(pool: str | Path | None = None) -> Path:
    """The **pool** a claim is about: the `sessions` folder, `core.serve.SESSIONS_DIR` by default.

    A pool is a folder of drive folders, so a worker started on one drive's folder is warming that
    pool: `core.warm_worker` hands this the parent of what it was given (`_pool_of`).
    """
    return _sessions_dir() if pool is None else Path(pool)


def _pool_of(folders: Sequence[str | Path] | None) -> Path | None:
    """The pool a worker was pointed at: `None` (the app's own `sessions`) when it was given no folder."""
    if not folders:
        return None
    first = Path(list(folders)[0])
    return first.parent


def claim_path(pool: str | Path | None = None) -> Path:
    """The claim file for one `sessions` folder: one file per pool, named by the folder's path.

    The path is hashed so two installs (or two app folders, or a `sessions` folder a test points
    somewhere else) never share a claim — the same distinction `laps.facts.facts_path` makes with
    its drive hash. With no `pool` it is `core.serve.SESSIONS_DIR`, read at call time.
    """
    digest = hashlib.sha1(str(pool_directory(pool)).encode("utf-8")).hexdigest()[:16]
    return claim_directory() / f"{digest}.json"


def _read_record(path: Path) -> dict[str, Any] | None:
    """One claim file as a dict, or `None` when it is missing or not a record."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def read_claim(pool: str | Path | None = None) -> dict[str, Any] | None:
    """The claim record for this pool as it is on disk, or `None` when there is none (or it is junk)."""
    return _read_record(claim_path(pool))


def _pid_running(pid: Any) -> bool:
    """Is that process still there? `ingest.lifecycle`'s rule, and `False` for anything unreadable."""
    try:
        from ingest import lifecycle

        return lifecycle.pid_is_running(int(pid)) is True
    except (TypeError, ValueError, OSError, ImportError):
        return False


def live_claim(pool: str | Path | None = None) -> dict[str, Any] | None:
    """The claim of a sweep that is **still running** over this pool, or `None`.

    Live means two things: the pid in the record still exists, and the record was touched within
    `CLAIM_STALE_S`. The second half is what a killed worker cannot arrange: its pid is gone at
    once. It is the *belt* for a pid the OS has since reused — a Windows pid is a number, and
    nothing in the record would otherwise tell a new process from the old one.
    """
    record = read_claim(pool)
    if not record:
        return None
    if not _pid_running(record.get("pid")):
        return None
    try:
        touched = float(record.get("touched") or 0.0)
    except (TypeError, ValueError):
        return None
    if touched and (time.time() - touched) > CLAIM_STALE_S:
        return None
    return record


class Claim:
    """One sweep's claim on one pool. `release()` in a `finally`; a kill is covered by `live_claim`."""

    def __init__(self, path: Path, pid: int, pool: str | Path | None = None) -> None:
        self.path = Path(path)
        self.pid = int(pid)
        self.pool = str(pool) if pool is not None else ""
        #: Everything this sweep wants the claim record to say besides "still alive" — above all what
        #: priority it got (`describe`). Kept in memory and written on every heartbeat, so a page, the
        #: rig's log or `/api/live/state` can ask a running sweep what it is doing at what priority.
        self.extra: dict[str, Any] = {}

    def describe(self, **fields: Any) -> None:
        """Say something about this sweep in the claim record (v0.3.27: its priority report)."""
        self.extra.update(fields)
        self._write()

    def heartbeat(self) -> None:
        """Say the sweep is still working, so a second start does not think the claim is dead."""
        self._write()

    def _write(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            record: dict[str, Any] = {"v": 1, "pid": self.pid, "touched": time.time(),
                                      "sessions": self.pool}
            record.update(self.extra)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(record, sort_keys=True, default=str), encoding="utf-8")
            os.replace(temporary, self.path)
        except OSError:                              # a claim that cannot be written is no sweep
            pass

    def release(self) -> None:
        """Give the pool up. Only this process's own claim is removed (never another's)."""
        record = _read_record(self.path)                # the record as it stands
        try:
            if record is not None and int(record.get("pid") or -1) != self.pid:
                return
            self.path.unlink()
        except (OSError, ValueError):
            pass

    def __enter__(self) -> "Claim":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.release()


def take_claim(pool: str | Path | None = None) -> Claim | None:
    """Claim this pool for a sweep of **this** process, or `None` when another one is already warming it.

    The claim is taken atomically (`O_CREAT | O_EXCL`) so two windows starting at the same instant
    cannot both win: one creates the file, the other finds it and goes home. A claim left by a
    worker that died is replaced — `live_claim` cannot vouch for it — and the replacement is itself
    atomic, so the loser of that race sees the winner's live claim and stops.
    """
    path = claim_path(pool)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    for _attempt in range(3):
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            if live_claim(pool) is not None:
                return None                      # a real sweep is running: not this one's pool
            try:                                 # a dead sweep's claim: take it over
                path.unlink()
            except OSError:
                return None
            continue
        except OSError:
            return None
        else:
            os.close(descriptor)
            claim = Claim(path, os.getpid(), pool_directory(pool))
            claim.heartbeat()
            return claim
    return None


# ------------------------------------------------------------------------------------------------
# what priority the sweep runs at — asked, achieved, confirmed (v0.3.27)
# ------------------------------------------------------------------------------------------------
# The rig's step 1, 2026-12-05: *"One warm-up does the work (the second starts at Idle and leaves at
# once), but the working one runs at Normal priority, not Low."* Two sentences are true at once here
# and they are easy to confuse:
#
#   * **background mode does not change `PriorityClass`.** `GetPriorityClass` documents six classes
#     and no mode bit, so a process in background mode may read back `NORMAL` (0x20) — the rig's
#     facts worker did exactly that with `confirmed: true` (2026-12-05, step 3), and that is correct;
#   * so the number a task manager prints cannot say whether the sweep asked for — and got — the
#     mode that lowers its **I/O and memory** priority, which is the half the rig's 95 %-full HDD
#     needs. The proof of the mode is the documented `PROCESS_MODE_BACKGROUND_END` probe
#     (`ingest.facts_worker._go_idle`), and until v0.3.27 the sweep **threw that report away**:
#     `core.warm_worker.main` called `_go_idle()` and dropped the dict, and the child's stderr is
#     `DEVNULL` when the app spawns it. There was no line anywhere the rig could read, so the only
#     evidence was Task Manager, which cannot answer the question.
#
# So: the worker files its own report, and the app answers with it. `warm.priority_state` is what
# `/api/live/state`'s `warm.priority` returns — `asked` (the creation flags the parent passed and
# the mode the child asks for), `mode`/`confirmed`/`priority_class`/`error`/`note` (what the child
# achieved and what proved it), and every worker that reported, so the one that lost the claim is in
# the record too and "why does the second one show Idle" is answerable from the app itself.
#
# The record outlives the claim: `release()` deletes the claim when the sweep is done, and the rig
# asks what the 17-minute sweep ran at *after* it has finished.

#: `IDLE_PRIORITY_CLASS | CREATE_NO_WINDOW | DETACHED_PROCESS` — the parent's ask, as a sentence.
#: `INGEST.recorder._spawn_worker` passes the same three for the same reason (no window, no console,
#: survives this window's close) and `core.warm.spawn_worker` mirrors it. The *values* are
#: `core.no_window`'s now, one copy (v0.3.28: two copies is how the launcher's window came back).
CREATION_FLAGS = ("IDLE_PRIORITY_CLASS", "CREATE_NO_WINDOW", "DETACHED_PROCESS")

#: How many worker reports the record keeps. Two windows over one pool is the rig's shape; four is
#: enough to hold a night's restarts and small enough to stay a line in an HTTP answer.
PRIORITY_ENTRIES = 4

#: Set by `spawn_worker`: the process this app started and what it asked for, for the moment before
#: the child has filed anything of its own (`/api/live/state` asked in the first second).
LAST_SPAWN: dict[str, Any] = {}


def asked_priority(background: bool | None = None) -> dict[str, Any]:
    """What **this build** asks a sweep to run at — the ask, never the achievement.

    On Windows: the three creation flags the parent passes, plus the mode the child asks for itself
    (`PROCESS_MODE_BACKGROUND_BEGIN`, the one that lowers CPU *and* I/O *and* memory priority). On
    POSIX: `os.nice(19)`, which is all there is there.
    """
    if os.name == "nt":                              # pragma: no cover - Windows only
        # LOCAL FIX L40: background mode is asked for only while a game runs; otherwise idle CPU
        # priority. `None` asks the question here (the parent, before the child has answered).
        if background is None:
            background = game_running()
        return {"mode": "background" if background else "idle",
                "creationflags": list(CREATION_FLAGS)}
    return {"mode": "nice", "nice": 19, "creationflags": []}


def priority_report_path(pool: str | Path | None = None) -> Path:
    """Where the sweep reports its priority: beside the claim, named by the same pool hash.

    Beside the claim and not inside it, because the claim is deleted when the sweep ends and this
    record must still answer afterwards (the rig asks after the 17 minutes are over).
    """
    digest = hashlib.sha1(str(pool_directory(pool)).encode("utf-8")).hexdigest()[:16]
    return claim_directory() / f"{digest}.priority.json"


def read_priority_reports(pool: str | Path | None = None) -> list[dict[str, Any]]:
    """Every worker report filed for this pool, newest last. Never raises."""
    record = _read_record(priority_report_path(pool)) or {}
    entries = record.get("workers")
    return [entry for entry in entries if isinstance(entry, dict)] if isinstance(entries, list) else []


#: What a sweep's yield counted, in the record that outlives the claim. The rig's step 7b, in its
#: own words: *"`warm.priority` has no `page` or `yielded` counters, so the rig cannot see the sweep
#: giving way to a page. `.cache\warm\page.json` does carry the page's mark."* Two processes are
#: involved and both must be readable: the **page's** mark is the server's (`page_state`), and the
#: **sweep's** count is the worker's, which is why it is written here as well as live in the claim.
#:
#: The names are the rig's: `waits` is how many times the sweep stopped for a page, `waited_s` how
#: long it stood still in total, `last` the page it last waited for, `at` when that wait ended. They
#: are the same numbers `warm_laps` returns as `page_waits`/`waited_s`, so the log line and the HTTP
#: answer cannot drift apart.
PAGE_COUNTER_KEYS = ("page_waits", "waited_s", "page_last", "page_at")


def remember_page_counters(done: dict[str, Any], *, pool: str | Path | None = None) -> None:
    """File one sweep's yield counters where they outlive its claim. Never fatal.

    Read-modify-write of the priority record (`<hash>.priority.json`), whose `workers` list is left
    exactly as it was: this adds one key and takes none away, so a build that writes only `workers`
    and a build that writes only `page` still produce one record a reader can use.
    """
    counters = {key: done.get(key) for key in PAGE_COUNTER_KEYS}
    counters["seconds"] = done.get("seconds")
    counters["folders"] = done.get("folders")
    counters["at"] = round(time.time(), 1)
    path = priority_report_path(pool)
    record = _read_record(path) or {}
    record["v"] = record.get("v") or 1
    record["sessions"] = str(pool_directory(pool))
    record["page"] = counters
    if not isinstance(record.get("workers"), list):
        record["workers"] = []
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(record, sort_keys=True, default=str), encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        return


def read_page_counters(pool: str | Path | None = None) -> dict[str, Any]:
    """The last sweep's yield counters, or `{}` (a pool nothing has swept yet)."""
    record = _read_record(priority_report_path(pool)) or {}
    page = record.get("page")
    return dict(page) if isinstance(page, dict) else {}


# ------------------------------------------------------------------------------------------------
# The redo of answers a rule change expired: whether it runs, and how far it has got
# ------------------------------------------------------------------------------------------------
#: What History prints as *"updating 12 of 96 drives"*, and what a page's "being updated" mark reads.
#:
#: The rig's ask (item 1c) is *"when a rule really changed, redo the answers in the background, newest
#: drives first, at the background priority the warm-up already has, and say how far it is"*. The
#: sweep **is** that background pass — `warm_laps` already walks the drives newest first, in a process
#: of its own at the warm-up's background priority (`core.warm_worker._go_idle`), and with the rule
#: version (`laps.facts.RULES_VERSION`) it now finds a drive whose answers are current and does
#: nothing. What was missing is the number, and that is this: `warm_laps` files `{of, done}` after
#: every drive, and `redo_state` reads it from the other process while it runs.
REDO_KEYS = ("of", "done", "started", "at", "finished", "newest")


def redo_live(pool: str | Path | None = None) -> bool:
    """Is a background pass running for this pool right now — one that will fill a page's gaps?

    `core.session._reader_answer` asks exactly this: with a live sweep a page serves what is stored
    and marks the row, because the answer is coming; with none, nothing would ever fill it and the
    page works it out itself (a test, an export, `SIMCOACH_WARM=0`).
    """
    try:
        return live_claim(pool) is not None
    except Exception:                       # a claim folder that cannot be read is no sweep
        return False


def redo_state(pool: str | Path | None = None) -> dict[str, Any]:
    """`{"live", "of", "done", "started", "at", "finished", "newest"}` — the redo as it stands.

    `of` is how many drives the sweep found with an answer that is not this build's when it started,
    `done` how many it has given one since. A pool with nothing to redo answers `of: 0` and a page
    prints nothing; a sweep that has finished answers `finished: true` and its number is `of of of`.
    """
    record = _read_record(priority_report_path(pool)) or {}
    redo = record.get("redo")
    if not isinstance(redo, dict):
        redo = {}
    state: dict[str, Any] = {"live": redo_live(pool)}
    for key in REDO_KEYS:
        state[key] = redo.get(key)
    return state


def remember_redo(done: dict[str, Any], *, pool: str | Path | None = None,
                  finished: bool = False, newest: str | None = None) -> None:
    """File the redo's progress where a page in the other process can read it. Never fatal.

    Read-modify-write of the same `<hash>.priority.json` `remember_page_counters` writes, and it
    touches only its own key: the yield counters and the priority reports are left exactly as they
    were. **Only the real sweep files it** — `warm_laps` calls this when it holds a `Claim`, so a
    test's sweep (or `SIMCOACH_WARM=thread`) writes nothing into an app folder's `.cache`, which is the
    isolation rule the rig's step 5 measures.
    """
    counters = {key: done.get(key) for key in REDO_KEYS if key != "newest"}
    counters["at"] = round(time.time(), 1)
    counters["finished"] = bool(finished)
    if newest is not None:
        counters["newest"] = str(newest)
    path = priority_report_path(pool)
    record = _read_record(path) or {}
    record["v"] = record.get("v") or 1
    record["sessions"] = str(pool_directory(pool))
    record["redo"] = counters
    if not isinstance(record.get("workers"), list):
        record["workers"] = []
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(record, sort_keys=True, default=str), encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        return


def page_view() -> dict[str, Any] | None:
    """The page being built **right now**, in the four words the rig needs, or `None`.

    `page_state` is the whole mark; this is the middle of it — the question a reader of
    `/api/live/state` actually asks is "is somebody waiting on a page, and on which one".
    """
    state = page_state()
    if state is None:
        return None
    try:
        age = round(time.time() - float(state.get("at")), 2)
    except (TypeError, ValueError):
        age = None
    return {"what": state.get("what") or "a page", "folder": state.get("folder"),
            "busy": bool(state.get("busy")), "age_s": age}


def remember_priority(report: dict[str, Any], *, pool: str | Path | None = None,
                      won: bool = True, pid: int | None = None,
                      asked: dict[str, Any] | None = None) -> None:
    """File one worker's priority report for this pool — the one line the rig's log could not get.

    Never fatal (a cache that cannot be written costs a line in an HTTP answer, nothing else), and
    capped at `PRIORITY_ENTRIES` so a machine that restarts the app every day does not grow a file.
    """
    report = report if isinstance(report, dict) else {}
    entry = {"pid": os.getpid() if pid is None else int(pid), "won": bool(won),
             "at": round(time.time(), 1), "asked": asked if asked is not None else asked_priority(),
             "mode": report.get("mode"), "confirmed": report.get("confirmed"),
             "priority_class": report.get("priority_class"), "error": report.get("error"),
             "note": report.get("note") or ""}
    path = priority_report_path(pool)
    entries = read_priority_reports(pool) + [entry]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"v": 1, "sessions": str(pool_directory(pool)),
                                         "workers": entries[-PRIORITY_ENTRIES:]},
                                        sort_keys=True), encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        return


def priority_state(pool: str | Path | None = None) -> dict[str, Any]:
    """`/api/live/state`'s `warm.priority`: what the sweep was asked for, and what it got.

    The shape, and why each field exists:

    * `asked` — what this build asks for: the parent's creation flags and the mode the child enters.
      A reader that sees `priority_class: 32` (`NORMAL`) next to `mode: "background"` needs this to
      see that the two are not a contradiction (the class cannot carry the mode);
    * `mode`, `confirmed`, `priority_class`, `error`, `note` — the reporting worker's own dict,
      `ingest.facts_worker._go_idle`'s. `confirmed` is the END probe: the only documented proof that
      the mode that lowers **I/O** priority was granted. `priority_class` is reported for the log,
      never as the proof;
    * `running` — is that worker still there (`live_claim`: its pid and a fresh heartbeat);
    * `workers` — every report filed for this pool, newest last, the loser of the claim included
      (the rig's second warm-up that "starts at Idle and leaves at once" files its own line before
      it goes).

    * `executable`, `why` — **which interpreter the worker was started from**, and why that one
      (`core.no_window.resolve`: `base`, `venv-launcher`, `posix`). This is the *parent's* answer and
      it is the whole of the rig's step 2: the worker is the base `Python312\\python.exe` and not the
      venv's redirector, which is what stops the console window. v0.3.28 stored them in `LAST_SPAWN`
      and this function copied only `pid`, `asked` and `started`, so the app could say which pid it
      used and not which interpreter that was.
    * `page` — **what the sweep gave way to, and what the pages themselves suffered** (v0.3.31;
      v0.3.32). `now` is the page being built this instant (the server's own mark, `page_view`),
      `waits`/`waited_s` how many times and how long the **sweep** stood still for one, `last` the page
      it last waited for and `at` when that wait ended, `live` whether the sweep that counted is still
      running. The rig's step 7b asked for exactly these: **before this, the only evidence that the
      sweep yields was a file the sweep never wrote.**
      Since v0.3.32 the same block carries the **page's** own account, which is a different
      measurement and is why it has different names: `pages` (pages recorded), `stalled` (those over
      `PAGE_SLOW_S`), `stalled_s` (their seconds), `stalled_sweep_s` (those seconds that a sweep was
      alive for at both ends), `stalled_max_s`/`stalled_max_what`/`stalled_max_at` (the worst one), and
      `stalled_last`. The rig's step 4 read `waits 1, waited_s 0.0` during a 114 s History and a 36.27 s
      Report and concluded the pages were not counted; they were not, because a counter of the *sweep's*
      waits can never see a page that is slow for its own reasons. `stalled_max_what` names it instead
      of leaving a maximum to be guessed at.

    With no sweep at all the answer is still a dict with every key present, so a caller never has to
    guess which fields a quiet machine omits.

    **Every field of `LAST_SPAWN` is carried through under its own name** (v0.3.29). Not just the two
    above: `spawn_worker` is the one place that knows what was started, and a field it kept and this
    function dropped is a field the rig cannot read — which is exactly what happened to `executable`
    and `why`. The loop at the end adds any key that is missing or `None`, so a field with a rule of
    its own (`asked`, `started`, `error`) keeps it, and a field added to `LAST_SPAWN` tomorrow is
    readable the day it is added. `tests/test_g54_warm_claim.py` fails **by name** if that stops
    being true.
    """
    record = read_claim(pool) or {}
    live = live_claim(pool) is not None
    reports = read_priority_reports(pool)
    in_claim = record.get("priority") if isinstance(record.get("priority"), dict) else None
    newest = in_claim or (reports[-1] if reports else None)
    asked = record.get("asked") if isinstance(record.get("asked"), dict) else asked_priority()
    state: dict[str, Any] = {
        "asked": asked,
        "mode": None, "confirmed": None, "priority_class": None, "error": None, "note": "",
        "running": live,
        "worker_pid": record.get("pid") if record else (newest or {}).get("pid"),
        "started": record.get("started") if record else None,
        "executable": None, "why": None,
        "workers": reports,
        "claim": str(claim_path(pool)),
    }
    #: `page`: the sweep's yield counters, live from the claim while it runs and from the record
    #: that outlives it afterwards, plus the page this process can see being built right now
    #: (`page_view`). Every key is always present, like the rest of this answer.
    counted = read_page_counters(pool)
    for key in PAGE_COUNTER_KEYS:
        if record.get(key) is not None:                 # the running sweep's own, fresher
            counted[key] = record.get(key)
    #: ...and the v0.3.31 name the claim carried alone, for a sweep that is still running under an
    #: older build or was started before this one: `page_waited_s` is `waited_s` (v0.3.32).
    if counted.get("waited_s") is None and record.get("page_waited_s") is not None:
        counted["waited_s"] = record.get("page_waited_s")
    #: The page's own account, which the sweep cannot see: `stalled` pages (over `PAGE_SLOW_S`),
    #: their seconds, and how many of those seconds a sweep was alive for. This is the field the rig's
    #: step 4 asked for by name — *"every page that stalls must be counted"* — and it is a different
    #: measurement from `waits`/`waited_s` above (the sweep standing still), which is why it has
    #: different names.
    log = read_page_log()
    state["page"] = {
        "now": page_view(),
        "waits": int(counted.get("page_waits") or 0),
        "waited_s": round(float(counted.get("waited_s") or 0.0), 2),
        "last": counted.get("page_last"),
        "at": counted.get("page_at"),
        "pages": int(log.get("pages") or 0),
        "stalled": int(log.get("stalled") or 0),
        "stalled_s": round(float(log.get("stalled_s") or 0.0), 2),
        "stalled_sweep_s": round(float(log.get("stalled_sweep_s") or 0.0), 2),
        "stalled_max_s": round(float(log.get("max_s") or 0.0), 2),
        "stalled_max_what": log.get("max_what"),
        "stalled_max_at": log.get("max_at"),
        "stalled_last": (log.get("last") or [])[-1:] or None,
        "since": record.get("started") if record else (newest or {}).get("at"),
        "live": live,
    }
    if newest is not None:
        for key in ("mode", "confirmed", "priority_class", "error"):
            state[key] = newest.get(key)
        state["note"] = newest.get("note") or ""
    if LAST_SPAWN and state["worker_pid"] is None:
        state["worker_pid"] = LAST_SPAWN.get("pid")
        state["asked"] = LAST_SPAWN.get("asked") or asked
        state["started"] = LAST_SPAWN.get("started")
    #: Everything else `spawn_worker` kept, by its own name — `executable` and `why` above all (the
    #: rig's step 2 read this answer and found neither). Filling only what is missing or `None` is
    #: what keeps the three fields with their own rules above exactly as they were: `asked` is never
    #: `None`, and `started` is already the claim's when there is one.
    for key, value in LAST_SPAWN.items():
        if state.get(key) is None:
            state[key] = value
    if not live:
        state["note"] = state["note"] or "no sweep is running; this is the last one's report"
    return state


# ------------------------------------------------------------------------------------------------
# the process tree, without a shell (v0.3.29)
# ------------------------------------------------------------------------------------------------
# The rig's step 4 (2026-12-06) asked the one question a no-window test cannot answer any other way —
# *is a worker one process, or a venv redirector with its child behind it?* — and the walk it used to
# answer it lost the race: `tests/test_no_window.py` ran PowerShell's
# `Get-CimInstance Win32_Process | Select-Object … | ConvertTo-Json`, **1–2 s on the rig**, and by the
# time it answered, the worker (`ingest.facts_worker`: a lap's compaction, and it had 40 frames to do)
# had exited. `processes` came back `{}` and `len(processes) == 1` failed. The claim itself was never
# in doubt — the rig's focus log for that run shows no window and no foreground change — so what
# failed was the *measurement*: a 1–2 s question asked of a process that lives a second.
#
# The fix is the walk, not the assertion. `CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)` copies the
# system's process table once; `Process32FirstW`/`Process32NextW` hand back `th32ProcessID`,
# `th32ParentProcessID` and `szExeFile` from it; `CloseHandle` drops the snapshot. MSDN
# (`CreateToolhelp32Snapshot`): the return is a `HANDLE`, `INVALID_HANDLE_VALUE` on failure with
# `ERROR_BAD_LENGTH` among the documented codes, and "to destroy the snapshot, use the `CloseHandle`
# function". MSDN (`Process32FirstW`, `PROCESSENTRY32W`): the caller **must** set `dwSize` before the
# first call — "if you do not initialize `dwSize`, `Process32First` fails" — and `ERROR_NO_MORE_FILES`
# is how the enumeration ends. One kernel call and a few hundred iterations: no interpreter, no COM,
# no WMI, no window. On the machine the tests run on, the same question is answered from `/proc`
# (`_process_table_posix`), so the *rule* — root plus descendants, transitively — is measured here and
# only the platform half is left to the rig.
#
# This lives in `core/warm.py` because the test that needs it is this build's worker test
# (`tests/test_no_window.py`, step 4 of the rig's own list) and because it names the same things: what
# did the app start, and what is it running as.

#: `TH32CS_SNAPPROCESS` (tlhelp32.h): every process in the system, the only part of the snapshot read.
TH32CS_SNAPPROCESS = 0x00000002

#: `MAX_PATH` — `PROCESSENTRY32W.szExeFile`'s length in characters.
MAX_PATH = 260

#: `ERROR_NO_MORE_FILES` / `ERROR_BAD_LENGTH` (`WinError.h`, MSDN's System Error Codes): how the
#: enumeration ends, and the one code the snapshot itself is documented to fail with under load.
ERROR_NO_MORE_FILES = 18
ERROR_BAD_LENGTH = 24


class PROCESSENTRY32W(ctypes.Structure):
    """`PROCESSENTRY32W` (tlhelp32.h) as ctypes sees it: the three fields this walk reads, and padding.

    The field types are the header's *widths*, not the names `ctypes.wintypes` gives them:
    `wintypes.DWORD` is `c_ulong`, which is 4 bytes on Windows and 8 on the machine that runs this
    project's Linux tests, and a structure built out of those would be twice the size it must be.
    `ULONG_PTR th32DefaultHeapID` is pointer-sized (`c_size_t`), so `th32ParentProcessID` sits at
    offset 32 on a 64-bit interpreter and 28 on a 32-bit one — `tests/test_no_window.py` checks every
    offset against a table keyed by `sizeof(c_void_p)` rather than trusting this one, which is what
    makes a wrong `_fields_` a test failure instead of a `{}` on the rig.
    """

    _fields_ = [("dwSize", ctypes.c_uint32),                  # DWORD
                ("cntUsage", ctypes.c_uint32),                # DWORD, unused since Windows 2000
                ("th32ProcessID", ctypes.c_uint32),           # DWORD
                ("th32DefaultHeapID", ctypes.c_size_t),       # ULONG_PTR, unused
                ("th32ModuleID", ctypes.c_uint32),            # DWORD, unused
                ("cntThreads", ctypes.c_uint32),              # DWORD
                ("th32ParentProcessID", ctypes.c_uint32),     # DWORD — the edge this walk follows
                ("pcPriClassBase", ctypes.c_int32),           # LONG
                ("dwFlags", ctypes.c_uint32),                 # DWORD, unused
                #: `WCHAR szExeFile[MAX_PATH]` is 520 bytes of UTF-16 on Windows. `c_wchar` would be
                #: `wchar_t`, which is 2 bytes there and **4** here, so the same `_fields_` would be a
                #: 1088-byte structure on Linux and a 568-byte one on Windows — and the test that
                #: checks this table against the header would be checking the wrong machine. A code
                #: unit is 16 bits whatever the interpreter runs on, so it is spelled as 260 of them
                #: and decoded by `_wchar_text`.
                ("szExeFile", ctypes.c_uint16 * MAX_PATH)]    # WCHAR[MAX_PATH]


def _wchar_text(buffer: Any) -> str:
    """A `WCHAR[n]` buffer as text, cut at its first NUL — 520 bytes of UTF-16 little-endian."""
    text, _, _ = bytes(buffer).decode("utf-16-le", "replace").partition("\x00")
    return text


#: What the last walk did: `{"root", "rows", "pids", "seconds", "error"}`. Bounded (one walk), and
#: read by the test and by anyone running the rig's step 4: a walk that answered `{}` in 2 ms because
#: Windows refused it must not look like a worker that started no process. The rig's v0.3.28 answer
#: was `{}` with no reason attached, and the reason was the only thing missing from the report.
LAST_PROCESS_WALK: dict[str, Any] = {}


def _process_table_windows() -> list[tuple[int, int, str]]:
    """Every process as `(pid, parent pid, image name)` — one Toolhelp32 snapshot of this machine.

    Raises `OSError` with the Win32 error when Windows refuses the snapshot (`INVALID_HANDLE_VALUE`,
    MSDN) or the enumeration stops for any reason but `ERROR_NO_MORE_FILES`. A refused walk is not an
    empty machine, and `process_tree` reports it as such.
    """
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)

    #: `INVALID_HANDLE_VALUE` is `(HANDLE)-1`; a `c_void_p` `restype` hands it back unsigned, so it is
    #: masked here the way `core/csvio.py` masks it — the same rule, from the same mistake.
    invalid = ctypes.c_void_p(-1).value
    snapshot = None
    for attempt in (1, 2):
        handle = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if handle and handle != invalid:
            snapshot = handle
            break
        error = ctypes.get_last_error()
        #: `ERROR_BAD_LENGTH` is what a copy taken while a process starts or stops comes back with
        #: (MSDN lists it under this function's possible codes; the retry-until-it-succeeds sentence on
        #: that page is about the *module* flags, so this is a second try and not a loop). On a machine
        #: running a race title and its telemetry, that is the interesting moment, not a quiet one.
        if error != ERROR_BAD_LENGTH or attempt == 2:
            raise OSError(error, "CreateToolhelp32Snapshot")
    rows: list[tuple[int, int, str]] = []
    entry = PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)    # MSDN: Process32First fails without this
    try:
        #: Which call to blame if the enumeration dies: `ERROR_INVALID_PARAMETER` (87) on the *first*
        #: one is a `dwSize`/`argtypes` fault in this function, and on a later one it is a snapshot
        #: that went away. A report that names `Process32NextW` for a bad structure would send the
        #: reader to the wrong half of the file — the rig's step 4 is where that number is read.
        failed = "Process32FirstW"
        more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            rows.append((int(entry.th32ProcessID), int(entry.th32ParentProcessID),
                         _wchar_text(entry.szExeFile)))
            failed = "Process32NextW"
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        error = ctypes.get_last_error()
        if error not in (0, ERROR_NO_MORE_FILES):
            raise OSError(error, failed)
    finally:
        kernel32.CloseHandle(snapshot)               # MSDN: the snapshot is destroyed with CloseHandle
    return rows


def _process_table_posix() -> list[tuple[int, int, str]]:
    """The same rows from `/proc`, so the walk has an answer on the machine without Windows.

    A process's `/proc/<pid>/stat` is `pid (comm) state ppid …`, and `comm` may itself contain spaces
    and brackets (a thread named `a) b`), so the fields after it are taken from the **last** `)` and
    not from a split on spaces. A pid that vanishes between the listing and the read is dropped: it
    was not there to look at, which is the same answer the snapshot gives.
    """
    try:
        names = os.listdir("/proc")
    except OSError:                                  # not Linux: no /proc, no rows (macOS, BSD)
        return []
    rows: list[tuple[int, int, str]] = []
    for name in names:
        if not name.isdigit():
            continue
        try:
            text = Path("/proc", name, "stat").read_text(encoding="utf-8", errors="replace")
        except OSError:                              # exited while we were looking
            continue
        head, _, tail = text.rpartition(")")
        fields = tail.split()
        if not head or len(fields) < 2:
            continue
        try:
            rows.append((int(name), int(fields[1]), head.partition("(")[2]))
        except ValueError:
            continue
    return rows


# ------------------------------------------------------------------------------------------------
# a pid is not an identity: the reused-parent rule (v0.3.30)
# ------------------------------------------------------------------------------------------------
# The rig, 2026-12-06, in the first `tests/test_no_window.py` run of v0.3.29: *"the walk found
# `{24300: python.exe, 23612: rundll32.exe}`. That `rundll32` was an orphan whose old parent PID
# Windows had reused."* The PC had ~470 orphaned `rundll32.exe` from NVIDIA's crash loop, and Windows
# hands a dead process's pid to the next process it creates. A **pid is not an identity**:
# `th32ParentProcessID` in a Toolhelp32 row is the number the child was *given*, and by the time the
# walk reads it that number can belong to somebody else — so a table can say a `rundll32` is a child
# of this worker with no relationship between them at all. That is one process too many, and
# `tests/test_no_window.py`'s `len(processes) == 1` is exactly the assertion it breaks.
#
# What cannot be reused is **when a process started**: a process is created after the process that
# creates it, always, on Windows and on Linux alike. So a "child" whose creation time is earlier than
# its parent's is not a child of it, whatever the row says.
#
# On Windows that time is `GetProcessTimes`' `lpCreationTime` (MSDN: "a pointer to a FILETIME
# structure that receives the creation time of the process"), and it needs only
# `PROCESS_QUERY_LIMITED_INFORMATION` — the right Vista added for exactly this kind of question, so
# the walk needs neither `PROCESS_VM_READ` nor elevation to look at a process it did not start. On
# Linux the same fact is field 22 of `/proc/<pid>/stat` (`starttime`), which is what lets the *rule*
# be measured on the machine that runs the tests instead of only on the rig.
#
# The margin is one second. `ftCreationTime` is **wall clock**, and the clock can be stepped backwards
# between two process creations (an NTP correction, a game's own `SetSystemTime`), which would make a
# real child look as if it had come first; one second of backwards step inside a single worker's start
# is not a case worth modelling, and the rig's `rundll32` was minutes older than the process it was
# attributed to. `starttime` on Linux is ticks since boot and cannot step at all, but the same margin
# is harmless there and keeps one rule for both platforms.

#: `STILL_ACTIVE` (winbase.h, 259): the code `GetExitCodeProcess` answers for a process that has not
#: ended. Anything else is that process's exit code — and a process that has **exited** is not an
#: identity a parent edge can be judged by. The rig's v0.3.30 run, `test_no_window.py:1050`: *"a pid
#: that has gone answered with a time"* — `warm._process_started(13656)` returned
#: 134410946369702121 for a `Popen` that had been killed and waited. On Windows that is not a bug in
#: the pid: an exited process keeps answering `OpenProcess`/`GetProcessTimes` **while any handle to it
#: is open**, and the `Popen` object holds one. `/proc` answers the same way for a zombie until it is
#: reaped. So "gone" is not enough; the rule is gone, **or exited**.
STILL_ACTIVE = 259


#: `PROCESS_QUERY_LIMITED_INFORMATION` (winnt.h, Vista+): the access right `GetProcessTimes` needs.
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

#: `FILETIME` counts 100 ns intervals; a second is this many of them.
FILETIME_TICKS_PER_SECOND = 10_000_000

#: How much earlier than its supposed parent a process has to have been created before the edge is
#: believed to be a reused pid rather than a real child (see above: one second of wall clock).
REUSED_PID_MARGIN_TICKS = FILETIME_TICKS_PER_SECOND


class FILETIME(ctypes.Structure):
    """`FILETIME` (minwinbase.h): two `DWORD`s, the low half first — 100 ns ticks since 1601-01-01.

    Fixed-width fields for the reason `PROCESSENTRY32W` has them: `wintypes.DWORD` is `c_ulong`, which
    is 4 bytes on Windows and **8** on the machine that runs this project's Linux tests, and a
    `FILETIME` built out of that would be 16 bytes with the high half read from the wrong 32 bits.
    """

    _fields_ = [("dwLowDateTime", ctypes.c_uint32),
                ("dwHighDateTime", ctypes.c_uint32)]


def _filetime_ticks(low: int, high: int) -> int:
    """A `FILETIME`'s two halves as one number, so that two of them can be compared."""
    return (int(high) << 32) | int(low)


def _process_started_windows(pid: int) -> int | None:
    """When `pid` was created, in 100 ns ticks — `None` when Windows will not say, **or when the
    process has ended**.

    `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid)` names the process,
    `GetExitCodeProcess` says whether it is still running, `GetProcessTimes` answers with four
    `FILETIME`s, and `CloseHandle` goes in a `finally`: the same shape as `_process_table_windows`, and
    every one declared (`argtypes` **and** `restype`), because a `restype` left at ctypes' default
    `c_int` truncates a 64-bit handle — the fault `docs/reference/win32-audit.md` row 24 records, and
    `tests/test_no_window.py`'s fake kernel32 asserts the declarations of every one.

    `None` is a **pid that has gone** (error 87, `ERROR_INVALID_PARAMETER`: "no such process", or 5,
    access denied for a process this user may not look at), a pid Windows refuses to say anything
    else about, **and a process that has exited** — and none of those is a failure of the walk: a
    process that is not there cannot be the parent of anything, and the caller keeps the edge it
    cannot disprove. Reading a creation time must never make the walk *lose* a real child.

    **Why the exit code is asked at all (v0.3.31).** The rig's `test_no_window.py:1050`: *"a pid that
    has gone answered with a time"*. An exited process answers `OpenProcess`/`GetProcessTimes` for as
    long as **any** handle to it is open, and `subprocess.Popen` holds one until the object dies — so
    the probe that asked "is this pid still a process at all" got a creation time for a child that had
    been killed and waited for. `GetExitCodeProcess` is the documented question (MSDN: *"If the
    function succeeds, the return value is nonzero"*, and `lpExitCode` is `STILL_ACTIVE` while the
    process runs), it needs exactly the access right `GetProcessTimes` already asked for, and it is
    asked **first** so a dead process costs one call instead of five. On Linux the same rule is field 3
    of `/proc/<pid>/stat` (`Z` = zombie, `X` = dead) — which is what makes the rule measurable on the
    machine that runs the tests.

    **What this deliberately does not change.** The reused-pid rule still only removes what it can
    disprove: an exited parent answers `None`, so `_tree_from_rows` keeps the edge (a dead process
    cannot have been handed a *new* child, and a live worker must never be dropped). The rule that
    matters — a *live* stranger is dropped by its creation time — is untouched.
    """
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    #: `LPDWORD lpExitCode` is **four** bytes on every Windows, so it is spelled as one here rather
    #: than as `wintypes.DWORD` (`c_ulong`, which is 8 bytes on the machine that runs the Linux tests,
    #: for the reason `PROCESSENTRY32W` and `FILETIME` are spelled out — a structure that is twice its
    #: size on one machine is a test that checks the wrong machine).
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(ctypes.c_uint32))
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    kernel32.GetProcessTimes.argtypes = (wintypes.HANDLE, ctypes.POINTER(FILETIME),
                                         ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME),
                                         ctypes.POINTER(FILETIME))
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)

    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return None
    code = ctypes.c_uint32()
    #: MSDN's signature takes four out-pointers, so four are handed over — the creation time is the
    #: one read, and passing `NULL` for the other three would be this file guessing at the API.
    times = [FILETIME() for _ in range(4)]
    try:
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return None
        if int(code.value) != STILL_ACTIVE:
            return None                              # gone, or exited: no edge to judge here
        if not kernel32.GetProcessTimes(handle, *(ctypes.byref(part) for part in times)):
            return None
    finally:
        kernel32.CloseHandle(handle)
    return _filetime_ticks(times[0].dwLowDateTime, times[0].dwHighDateTime)


#: One `/proc` clock tick in `FILETIME`'s 100 ns units, read once: `os.sysconf("SC_CLK_TCK")` is 100
#: on this kernel, and a kernel that will not say is treated as 100 — the comparison only needs the
#: unit to be right, and it is the same unit for both processes either way.
_POSIX_TICK_TICKS: list[int] = []


def _posix_tick_ticks() -> int:
    """How many 100 ns units one `/proc/<pid>/stat` clock tick is."""
    if not _POSIX_TICK_TICKS:
        try:
            hertz = int(os.sysconf("SC_CLK_TCK")) or 100
        except (AttributeError, ValueError, OSError):
            hertz = 100
        _POSIX_TICK_TICKS.append(max(1, FILETIME_TICKS_PER_SECOND // hertz))
    return _POSIX_TICK_TICKS[0]


def _process_started_posix(pid: int) -> int | None:
    """When `pid` was created, on the same scale — field 22 of `/proc/<pid>/stat`, the start time.

    `proc(5)`: `starttime` is "the time the process started after system boot", in clock ticks, and
    it is one monotonic clock for every process on the machine — which is the whole of what the
    comparison needs. It is converted to `FILETIME`'s unit so that `REUSED_PID_MARGIN_TICKS` means one
    second on both platforms. A pid that has gone is `None`, exactly as Windows' error 87 is.

    **And a pid that has exited is `None` too** (v0.3.31): `/proc/<pid>/stat` keeps answering for a
    zombie until it is reaped, exactly as a Windows process keeps answering while a handle to it is
    open, so "no such file" is not the whole of "gone" on either platform. `proc(5)` field 3 is the
    state — `Z` is a zombie ("a process that has terminated but has not been reaped"), `X`/`x` is
    dead — and both are the same answer `GetExitCodeProcess` gives on the rig: not a process to judge
    an edge by. A `T` (stopped) or `t` (tracing stopped) process is alive and is read normally, which
    is why the states are listed and not excluded one by one.
    """
    try:
        text = Path("/proc", str(int(pid)), "stat").read_text(encoding="utf-8", errors="replace")
    except OSError:                                  # exited while we were looking
        return None
    _head, _, tail = text.rpartition(")")
    fields = tail.split()
    #: field 3 (`state`) is `fields[0]`, so field 22 (`starttime`) is `fields[19]`.
    if len(fields) < 20 or fields[0] in ("Z", "X", "x"):
        return None
    try:
        return int(fields[19]) * _posix_tick_ticks()
    except ValueError:
        return None


def _process_started(pid: int) -> int | None:
    """When `pid` was created, in a unit that compares with `REUSED_PID_MARGIN_TICKS` — or `None`.

    `None` means one of two things on both platforms and the walk reads them the same way: the pid is
    **gone**, or it has **exited** and is still answerable (`STILL_ACTIVE` above says why the rig's
    v0.3.30 run needed the second). Neither is a process a parent edge can be judged by.

    Never raises: this is the walk's evidence, and a walk that cannot ask the question must answer
    "I cannot say" (the edge is kept) rather than take a test down.
    """
    try:
        return _process_started_windows(pid) if os.name == "nt" else _process_started_posix(pid)
    except Exception:                                # a diagnostic: it never decides by raising
        return None


def _tree_from_rows(rows: Sequence[tuple[int, int, str]], root: int, *,
                    started: Callable[[int], int | None] | None = None,
                    margin: int = REUSED_PID_MARGIN_TICKS,
                    audit: dict[str, Any] | None = None) -> dict[int, str]:
    """`pid -> image name` for `root` and every descendant, from one process table.

    This is the answer the rig's PowerShell walk gave, kept rule for rule: start from the root's pid —
    in the table or not, because a process that exited a moment ago still has its children in it —
    follow parent → child transitively, and report only the processes the table actually holds. One
    pass instead of the old walk's repeated scan, so a machine in the middle of starting things cannot
    make it quadratic; the rows are the same rows `Get-CimInstance Win32_Process` returned.

    **The one thing added since v0.3.29 is the reused-pid rule** (see the banner above): `started`
    answers when a process was created, and an edge whose child was created more than `margin` before
    its parent is not an edge — the pid was reused, and the row's parent number belongs to a process
    that is gone. Three things it deliberately does *not* do:

    * it does not drop an edge whose two times cannot both be read (`started` answers `None`: the
      parent has exited, or Windows refused the handle). The rule may only remove what it can
      disprove; a walk that lost a live worker would break the assertion the walk exists for;
    * it does not keep the dropped process's own children: they are in that stranger's tree, not this
      one, and following them would put the whole of the orphan's subtree into the answer;
    * with `started` left out it behaves exactly as v0.3.29 did, which is what a caller holding a
      table from somewhere else (a fixture, another machine's log) needs.

    `audit`, when given, is filled with what the rule did — `{"judged", "reused", "unreadable"}` —
    because a walk that dropped a process has to be able to say so in the rig's report.
    """
    names = {int(pid): name for pid, _parent, name in rows}
    children: dict[int, list[int]] = {}
    for pid, parent, _name in rows:
        children.setdefault(int(parent), []).append(int(pid))
    times: dict[int, int | None] = {}
    judged = 0
    reused: list[int] = []

    def created(pid: int) -> int | None:
        if pid not in times:
            times[pid] = started(pid) if started is not None else None
        return times[pid]

    def is_child(pid: int, parent: int) -> bool:
        """Was `pid` created after `parent` — or can this walk not tell?"""
        nonlocal judged
        if started is None:
            return True
        child_at, parent_at = created(pid), created(parent)
        if child_at is None or parent_at is None:
            return True                              # cannot say: keep the edge, never lose a worker
        judged += 1
        return child_at >= parent_at - margin

    found: dict[int, str] = {}
    if int(root) in names:
        found[int(root)] = names[int(root)]
    stack = [int(root)]
    while stack:
        parent = stack.pop()
        for pid in children.get(parent, ()):
            if pid in found:
                continue
            if not is_child(pid, parent):
                reused.append(pid)                   # a stranger: its pid was somebody else's
                continue
            found[pid] = names[pid]                  # every child came from a row: no default, no invention
            stack.append(pid)
    if audit is not None:
        audit.update({"judged": judged, "reused": reused,
                      "unreadable": sum(1 for value in times.values() if value is None)})
    return found


def process_tree(root: int) -> dict[int, str]:
    """`pid -> image name` for `root` and its descendants, in milliseconds — the rig's own question.

    `tests/test_no_window.py` asks it about every worker the app starts: one entry is a clean start,
    two is the venv redirector and its child (the console window G56 was about). What it must never be
    is slow enough to miss the process: on the rig the 1–2 s PowerShell walk answered `{}` after the
    worker had exited, and a `{}` cannot be told from "the app started nothing".

    Never raises. A walk that cannot answer returns what the table held (`{}` when Windows refused the
    snapshot) and leaves the reason, with the cost, in `LAST_PROCESS_WALK` — the test prints that, so
    the rig's next report carries a number and a named failure instead of an empty dict.

    **And it does not graft a stranger in** (v0.3.30): every edge is judged by when the two processes
    were created (`_process_started` — `GetProcessTimes` on Windows, `/proc` here), so a `rundll32`
    whose pid its old parent has since handed on is not this worker's child. What the rule did is in
    `LAST_PROCESS_WALK["creation"]` next to the cost: `judged` edges with both times read, the pids it
    refused, and how many times it could not ask — because a walk that silently dropped a process and
    a walk that never looked would otherwise read the same in the rig's report.
    """
    started = time.perf_counter()
    root = int(root)
    rows: list[tuple[int, int, str]] = []
    error: str | None = None
    try:
        rows = _process_table_windows() if os.name == "nt" else _process_table_posix()
    except OSError as exc:
        error = f"{type(exc).__name__}: {exc}"
    except Exception as exc:                          # a walk is a diagnostic: it never takes a test down
        error = f"{type(exc).__name__}: {exc}"
    creation: dict[str, Any] = {}
    tree = _tree_from_rows(rows, root, started=_process_started, audit=creation)
    LAST_PROCESS_WALK.clear()
    LAST_PROCESS_WALK.update({"root": root, "rows": len(rows), "pids": len(tree),
                              "seconds": round(time.perf_counter() - started, 4), "error": error,
                              "creation": creation})
    return tree


# ------------------------------------------------------------------------------------------------
# never while a drive is on track
# ------------------------------------------------------------------------------------------------
def recording_folders(folders: Sequence[str | Path] | None = None) -> list[Path]:
    """The folders being written **now** — `ingest.lifecycle.is_recording`'s rule, per folder.

    This is the same test the recorder's own marker answers (`session.inprogress` with a live pid),
    and it is the rule this release is built on: a sweep is 11 minutes of CPU and disk, and it must not
    start while the car is on track (rig 2026-12-05: *"the driver may start driving"*). The marker of
    a recorder that was killed is not a recording (`ingest.lifecycle` says so), so a repair does not
    postpone the sweep for ever.
    """
    if folders is None:
        folders = _sessions_dir()
    if isinstance(folders, (str, Path)):
        # one folder is either a drive (it has a `session.json`) or the **pool** of drives it
        # contains — the project's own rule for which folders are drives (`list_session_folders`)
        path = Path(folders)
        if (path / "session.json").is_file() or not path.is_dir():
            folders = [path]
        else:
            from core.session import list_session_folders

            folders = list_session_folders(path)
    try:
        from ingest import lifecycle
    except ImportError:                              # pragma: no cover - ingest is in every build
        return []
    live: list[Path] = []
    for folder in list(folders):
        try:
            if lifecycle.is_recording(Path(folder)):
                live.append(Path(folder))
        except Exception:                            # an unreadable folder is not a live recording
            continue
    return live


def wait_for_track(folders: Sequence[str | Path] | None = None, *, claim: Claim | None = None,
                   poll_s: float | None = None, stop: "Callable[[], bool] | None" = None,
                   say: "Callable[[str], None] | None" = None) -> bool:
    """Wait until no folder is being recorded. `True` when the machine is free (or `stop` says so).

    The sweep is a background process whose only deadline is the next page, so *waiting* is the
    honest answer to a drive that started while it was queued: the answers are spent later, the
    game is not touched. The claim is touched on every look, so a sweep that is waiting still counts
    as alive and a second window does not start a third one.
    """
    poll = TRACK_POLL_S if poll_s is None else float(poll_s)
    said = False
    while True:
        if stop is not None and stop():
            return False
        live = recording_folders(folders)
        if not live:
            return True
        if not said and say is not None:
            say(f"a drive is being recorded ({live[0].name}); the sweep waits for it to end")
            said = True
        if claim is not None:
            claim.heartbeat()
        time.sleep(poll)


# ------------------------------------------------------------------------------------------------
# the page before the sweep's own work (v0.3.30)
# ------------------------------------------------------------------------------------------------
#: How often a sweep that is waiting for a page looks again. A page's own build is what the rig
#: measured at **23.2 s and then 35.9 s** with the ideal while the warm-up ran, and 1.3-1.5 s once it
#: had finished (the specification §2) — so a sweep that looks four times a second costs the page nothing
#: and stops competing within a fraction of a second.
PAGE_POLL_S = 0.25

#: How long a page's mark is believed without being touched. The page's work writes the mark when it
#: starts and clears it in a `finally`; this belt is for the one case a `finally` cannot cover — the
#: server was killed mid-build — and the pid check below catches that one first. `CLAIM_STALE_S`'s
#: own rule, for the same reason: a number in a file is not a process.
PAGE_STALE_S = 300.0

#: How long after a page's work ends the sweep still yields. The driver's visit is a burst — Lines,
#: then a glance, then a tab, then the ideal ticked — and a sweep that starts again in the seconds
#: between two of them is exactly the contention this rule exists to stop. Five seconds is longer
#: than the rig's 1.3-1.5 s pages and shorter than any item of the sweep, so a visit of ten pages
#: costs the sweep one item's delay and costs the driver nothing.
PAGE_LINGER_S = 5.0

#: `SIMCOACH_PAGE_FIRST=0` turns the rule off. It is the rig's A/B switch: the same page, on the same
#: pool, with the sweep yielding to it and with the sweep ignoring it (the specification §2 asks for the
#: number). `SIMCOACH_IDEAL_CHUNK` is the same shape.
PAGE_FIRST_SETTING = "SIMCOACH_PAGE_FIRST"

#: The thread's own state: how deep it is inside the sweep (a page mark raised *by* the sweep would
#: stop the sweep) and how deep it is inside a page (a nested mark is not a new page).
_SERVING = threading.local()


def page_first_enabled() -> bool:
    """Is the page put before the sweep's own work? Anything but a plain "0"/"no"/"off"/"false" is
    on (`core.serve.ideal_chunk_enabled`'s rule: a typo must not change what the app does)."""
    return os.environ.get(PAGE_FIRST_SETTING, "").strip().lower() not in ("0", "no", "off", "false")


def page_path() -> Path:
    """Where the mark lives — beside the sweep's claims, `<project root>/.cache/warm/page.json`.

    Beside the claim on purpose: it is one small file in the folder the app already keeps two-process
    records in, a test can point both at a folder of its own (`set_claim_directory`), and each
    install has its own `.cache` — so one install's page never holds another install's sweep.
    """
    return claim_directory() / "page.json"


def _write_page(record: dict[str, Any]) -> None:
    """Write the mark, never fatally: a mark that cannot be written is a slower sweep, never a page
    that fails (§13 D1 — the page is the thing the driver is waiting for)."""
    path = page_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(record), encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        return


def page_state(now: float | None = None) -> dict[str, Any] | None:
    """The page being built **right now** (or one that finished within `PAGE_LINGER_S`), or `None`.

    Three things must be true, in the order a sweep would ask them: the record is ours (`v`), the
    process that wrote it is still there (`_pid_running` — a killed server's mark is not a page), and
    it is either busy or recent (`PAGE_LINGER_S`), within `PAGE_STALE_S` whatever it says.
    """
    if not page_first_enabled():
        return None
    record = _read_record(page_path())
    if not isinstance(record, dict) or record.get("v") != 1:
        return None
    try:
        at = float(record.get("at"))
    except (TypeError, ValueError):
        return None
    age = (time.time() if now is None else float(now)) - at
    if age > PAGE_STALE_S:
        return None
    if not record.get("busy") and age > PAGE_LINGER_S:
        return None
    if not _pid_running(record.get("pid")):
        return None
    return record


def page_busy(now: float | None = None) -> bool:
    """Is a page being built (or did one just finish)? The sweep's one question."""
    return page_state(now) is not None


def page_building(folder: str | Path | None) -> bool:
    """Is a **page** building `folder`'s own work right now? (`False` for a drive it is not on.)

    The sweep asks this before it builds a drive's ideal line: a page already building that line
    keeps the chunk itself, and two processes splicing the same sixteen laps at the same time is
    the cost the rig measured as *"Lines 9.0 s, with the ideal 23.2 s and then 35.9 s"*.
    """
    state = page_state()
    if state is None or folder is None:
        return False
    return str(state.get("folder") or "") == Path(folder).name


@contextmanager
def serving_page(what: str = "a page", folder: "str | Path | None" = None) -> Any:
    """Mark this process as building a page: `what` names the work, for the sweep's wait message.

    **Why this exists** (v0.3.30). The rig's numbers for one click: Lines **9.0 s**, with the
    ideal **23.2 s** and then **35.9 s**, *"the warm-up was still running 8 minutes later; then the
    pages were 1.3-1.5 s"*. The sweep is a process at idle priority and does not hold a lock the page
    wants — what it holds is the machine: the same `build_line`, the same sixteen laps' traces, the
    same disk. So the page publishes what it is doing, and the sweep yields between its own items
    (`wait_for_page`). Nothing is shared but a small JSON file beside the claims, which is the one
    thing two processes on this app already do (`Claim`).

    Inside the sweep it marks nothing (`in_sweep`): the sweep's own renders are exactly what must not
    stop the sweep. Nested marks are one page, not two (the outermost owns the record).

    **The page times itself** (v0.3.32): the outermost mark records how long the page took and
    whether a sweep was alive at both ends of it (`remember_page`), which is the number the rig's step 4
    could not get — *"every page that stalls must be counted"*. That is written even when the page-first
    rule is switched off, because it is the page's own measurement and not a part of the rule being
    A/B-tested.
    """
    depth = getattr(_SERVING, "page", 0)
    if depth == 0:
        began = time.perf_counter()
        sweeping_at_start = live_claim() is not None
        marking = page_first_enabled() and not in_sweep()
        _SERVING.page = 1                  # a mark *inside* this one is the same page (v0.3.30)
        if marking:
            page_started(what, folder=folder)
        try:
            yield
        finally:
            _SERVING.page = 0
            if marking:
                page_finished(what, folder=folder)
            if not in_sweep():
                try:
                    remember_page(what, time.perf_counter() - began, folder=folder,
                                  sweep_live=sweeping_at_start and live_claim() is not None)
                except Exception:       # a record that cannot be written is not a page that failed
                    pass
        return
    _SERVING.page = depth + 1
    try:
        yield
    finally:
        _SERVING.page = depth


def page_started(what: str = "a page", folder: "str | Path | None" = None) -> None:
    """Write the mark: this pid is building `what`, now — for `folder` when the work is one drive's.

    `folder` is the sweep's question (v0.3.30): if the page is building **this** drive's ideal
    line, the sweep must not build the identical line beside it (`_warm_page`). It is the drive's
    own name, never a path, because the two processes see the same pool by two spellings.
    """
    record: dict[str, Any] = {"v": 1, "pid": os.getpid(), "at": time.time(), "busy": True,
                              "what": what}
    if folder is not None:
        record["folder"] = Path(folder).name
    _write_page(record)


def page_finished(what: str = "a page", folder: "str | Path | None" = None) -> None:
    """Clear the mark (and leave the time it ended, which `PAGE_LINGER_S` reads)."""
    record: dict[str, Any] = {"v": 1, "pid": os.getpid(), "at": time.time(), "busy": False,
                              "what": what}
    if folder is not None:
        record["folder"] = Path(folder).name
    _write_page(record)


# ----------------------------------------------------------------------------------------------------
# The page's own account of itself — the half the rig's step 4 could not read (v0.3.32)
# ----------------------------------------------------------------------------------------------------
# The rig, 2026-12-08 (the specification §6b): *"during the 114 s History and a 36.27 s Report, `warm.priority.page`
# recorded **no wait** (`waits 1, waited_s 0.0` at best …). Every page that stalls must be counted, and
# `waited_s` must be the seconds it really waited."*
#
# Two different things were being asked for, and v0.3.31 only had the first:
#
# 1. **The sweep's account** — how often *it* stood still for a page (`page_waits`, `waited_s`). That
#    number existed but was unreadable while it mattered: the running sweep publishes it in its claim
#    under `page_waits`/`page_waited_s`, and `priority_state` copied the **file's** names
#    (`page_waits`, `waited_s`) out of the claim — so `waits` came from the live claim and `waited_s`
#    from a file the sweep writes only when it finishes. `waits 1, waited_s 0.0` is exactly that; the
#    8.58 s the rig read at the *end* of the sweep is the same counter, read after it had been filed.
#    Fixed by writing both names into the claim (`yield_to_pages` below) and by reading either.
# 2. **The page's account** — how long the page itself took, and whether a sweep was running while it
#    did. v0.3.31 had no such number at all: the 114 s History was the page computing facts nobody had
#    stored, and the 36.27 s Report was the same fault during a sweep — neither was the sweep waiting,
#    so a counter of the sweep's waits could never have seen them. This is that number, and it is
#    written by the **page**, to a file of its own so the two accounts cannot be confused.

#: A page slower than this is one the rig should be able to read by name. Two seconds: the rig's quiet
#: pages measure 0.70–1.38 s and 1.11 s for a new drive's Lines, so a page over two is a page that
#: stalled, and a threshold under the quiet figure would count every visit as a stall.
PAGE_SLOW_S = 2.0

#: How many finished pages the record keeps. Enough for a visit — Lines, Report, Graphs, History — and
#: small enough that the file stays under a kilobyte (it is one write per page, on the driver's disk).
PAGE_LOG_KEPT = 12

PAGE_LOG_NAME = "pages.json"


def page_log_path() -> Path:
    """Where the pages' own account lives: `<.cache>/warm/pages.json`, beside `page.json`."""
    return claim_directory() / PAGE_LOG_NAME


def _read_page_log() -> dict[str, Any]:
    record = _read_record(page_log_path())
    if not isinstance(record, dict) or record.get("v") != 1:
        return {"v": 1, "pages": 0, "stalled": 0, "stalled_s": 0.0, "stalled_sweep_s": 0.0,
                "max_s": 0.0, "max_what": None, "last": []}
    return record


def remember_page(what: str, took_s: float, *, folder: "str | Path | None" = None,
                  sweep_live: bool = False) -> None:
    """File one finished page: how long it took and whether a sweep was running while it did.

    One read-modify-write per page visit and never fatal (§13 D1: a page is the thing the driver is
    waiting for — a record of it that cannot be written is worth less than the page). `sweep_live` is
    the sweep's presence at **both** ends of the page, so `stalled_sweep_s` never credits a page with a
    sweep that started after it or died during it.
    """
    record = _read_page_log()
    took = round(max(0.0, float(took_s)), 3)
    record["pages"] = int(record.get("pages") or 0) + 1
    entry = {"what": str(what or "a page"), "took_s": took, "at": round(time.time(), 1),
             "sweep_live": bool(sweep_live)}
    if folder is not None:
        entry["folder"] = Path(folder).name
    last = list(record.get("last") or [])
    last.append(entry)
    record["last"] = last[-PAGE_LOG_KEPT:]
    if took >= PAGE_SLOW_S:
        record["stalled"] = int(record.get("stalled") or 0) + 1
        record["stalled_s"] = round(float(record.get("stalled_s") or 0.0) + took, 2)
        if sweep_live:
            record["stalled_sweep_s"] = round(float(record.get("stalled_sweep_s") or 0.0) + took, 2)
        if took >= float(record.get("max_s") or 0.0):
            record["max_s"] = took
            record["max_what"] = str(what or "a page")
            record["max_at"] = entry["at"]
    try:
        path = page_log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        return


def read_page_log() -> dict[str, Any]:
    """The pages' own account, as `priority_state`'s `page.stalled_*` fields read it."""
    return _read_page_log()


@contextmanager
def sweeping() -> Any:
    """Mark this thread as the sweep's own work: a `serving_page` inside it marks nothing."""
    depth = getattr(_SERVING, "sweep", 0)
    _SERVING.sweep = depth + 1
    try:
        yield
    finally:
        _SERVING.sweep = depth


def in_sweep() -> bool:
    """Is this thread inside `warm_laps`'s own build (where a page mark would stop the sweep)?"""
    return getattr(_SERVING, "sweep", 0) > 0


def wait_for_page(*, poll_s: float | None = None, stop: "Callable[[], bool] | None" = None,
                  claim: "Claim | None" = None,
                  say: "Callable[[str], None] | None" = None) -> bool:
    """Wait until no page is being built. `True` when the machine is free (or `stop` says so).

    The sweep's own answer to a page, the shape `wait_for_track` already has: the sweep has no
    deadline but the next page, so waiting is the honest thing to do — the work it would do now is the
    work the page is doing. The claim is touched while waiting, so a sweep that is waiting still
    counts as alive and a second window does not start a third one.
    """
    poll = PAGE_POLL_S if poll_s is None else float(poll_s)
    said = False
    while True:
        if stop is not None and stop():
            return False
        state = page_state()
        if state is None:
            return True
        if not said and say is not None:
            say(f"a page is being built ({state.get('what') or 'a page'}); the sweep waits for it")
            said = True
        if claim is not None:
            claim.heartbeat()
        time.sleep(poll)


# ------------------------------------------------------------------------------------------------
# pass 1: the pool's summaries
# ------------------------------------------------------------------------------------------------
def store_pool(folders: Sequence[Path] | None = None, *, pause_s: float = 0.0,
               stop: "Callable[[], bool] | None" = None) -> dict[str, Any]:
    """Keep `core.session.summary`'s answer for every finished folder — including a folder with none.

    A page over one drive asks the whole pool for its personal best and for its ideal lap, and both
    of those walk `laps.pb._corpus`, which is `summary` per folder. `summary` keeps its own answer
    for a folder the reader could judge; for a folder with **no readable rows** (the rig's 12 empty
    native folders: a 424-byte stream, no `laps/`) it answers from `session.json` and does not keep
    it, because "that answer changes with every flush". A finished folder's does not, and its
    identity (`core.session._folder_key`: `session.json` and the stream, by size and mtime) changes
    the moment it is written to again — so the answer is kept here, under the same identity, and a
    page stops classifying that folder a second time.

    Returns `{"stored", "kept", "skipped"}`: what this pass wrote, what was already stored, and what
    could not be read at all (one folder never costs the sweep, §13 D1).
    """
    from core import serve, verdicts
    from core.session import _folder_key, list_session_folders, stored_answer, summary

    if folders is None:
        folders = list_session_folders(serve.SESSIONS_DIR)
    done = {"stored": 0, "kept": 0, "skipped": 0}
    for folder in list(folders):
        if stop is not None and stop():
            done["skipped"] += 1
            break
        folder = Path(folder)
        try:
            if (folder / "session.inprogress").exists():     # being recorded: nothing to keep
                done["skipped"] += 1
                continue
            if stored_answer(folder) is not None:
                done["kept"] += 1
                continue
            answer = summary(folder)                         # the lean read, once
            if isinstance(answer, dict) and "lap_details" in answer:
                verdicts.put(folder, _folder_key(folder), answer)
                done["stored"] += 1
            else:
                done["skipped"] += 1
        except Exception:                                    # one folder never costs the sweep
            done["skipped"] += 1
        if pause_s:
            time.sleep(pause_s)
    return done


# ------------------------------------------------------------------------------------------------
# pass 2: facts, column stores, the drive's page record, the ideal
# ------------------------------------------------------------------------------------------------
def _lap_facts(folder: Path) -> int:
    """Give one folder its per-lap facts; the number of laps the folder holds."""
    from laps import facts

    entry = facts.of_folder(folder)                # reads the records, builds the misses
    return 0 if entry is None else len(entry.laps)


def _column_stores(folder: Path) -> int:
    """Build the column store of each text lap that has none — what a page inflates instead of text.

    A lap of this build **is** a record (`laps/lap_NNN.colz`, SCC2) and needs nothing; an older drive
    is a text lap plus a store built from it, and building it is 0.3 s of parsing that a first Lines
    page with the ideal otherwise pays (measured on the `j4/rigpool` copies: two such laps, 0.60 s
    inside a 1.0 s ideal chunk). A store that cannot be built (a read-only install, a lap mid-write)
    is skipped: the reader falls back to the text exactly as it did before.
    """
    from laps import columns as lap_columns

    built = 0
    try:
        paths = lap_columns.lap_files(Path(folder) / "laps")
    except OSError:
        return 0
    for path in paths:
        if lap_columns.is_record(path):
            continue                                # a recorded lap is already its own store
        try:
            if lap_columns.store_path(path).is_file():
                continue                            # built by the recorder, or by an earlier sweep
            lap_columns.load(path)
            built += 1
        except Exception:                           # a store is an accelerator, never the answer
            continue
    return built


def _warm_page(folder: Path) -> bool:
    """Keep this drive's ideal line — the expensive half of its Lines page (G54).

    The rig's measurement is of **one page**: *"the first chunk of a Lines page with the ideal
    arrives in 0.4-0.7 s; the ideal chunk then takes about 2.6 s more, every time"* (rig 2026-12-05,
    step 9). The chunk is a property of a finished drive and of the ideal measured over the pool, so
    it can be worked out before the driver clicks — and `core.serve` keeps it (`ideal_chunk`) under
    that identity.

    **v0.3.30: it asks for the line, not for the page.** Until now this rendered the whole Lines page
    and threw all of it away except the second half — the tick boxes, the legend, the payload, the
    gain map (`analysis.charts.gain_map`), the replay's clock — on the machine the driver is about to
    open a page on, which is the contention the specification §2 is about. `session_ideal_fragment` is the
    same second half through the same kept chunk, and nothing else. The first visit is unchanged: the
    page finds the chunk (`serve.ideal_chunk`), exactly as it did.

    A drive whose line cannot be drawn is counted and skipped, never fatal; a drive a **page** is
    building at this moment is skipped too (`page_building`), because that page keeps the chunk.
    """
    from core import serve

    folder = Path(folder)
    previous = serve.SESSIONS_DIR
    try:
        # the page is asked for the drive the way the browser asks for it — by its name in the pool
        # `core.serve` serves. The worker is a process of its own and is pointed at one pool
        # (`core.warm_worker`), so the pool is set here for the length of the ask and put back:
        # nothing else in this process reads it while the sweep runs.
        if folder.parent != Path(previous):
            serve.SESSIONS_DIR = folder.parent
        # the sweep's own work is never a page (`core.warm.serving_page` is a no-op inside this):
        # a mark raised here would stop the sweep on its own render, which is what the mark exists
        # to prevent a *page* from waiting for.
        if page_building(folder):
            #: the driver's page is building **this drive's** line right now (v0.3.30): the
            #: identical `build_line` twice on one machine is the contention the mark exists to
            #: stop, and the page keeps the chunk itself (`serve.ideal_chunk`) — so the sweep does
            #: not. Nothing is lost: the chunk the sweep would have kept is kept by the page.
            return False
        with sweeping():
            serve.session_ideal_fragment(folder.name)
        return True
    except Exception:                                      # a page that cannot be warmed is a slow page
        return False
    finally:
        serve.SESSIONS_DIR = previous


# ------------------------------------------------------------------------------------------------
# LOCAL FIX L28 (rig 2026-12-10, the driver's request): the worker count is chosen at start
# ------------------------------------------------------------------------------------------------
#: `SIMCOACH_WARM_WORKERS=N` (or `start.bat --warm-workers N`): how many processes share a rebuild.
#: Unset or `auto` is a quarter of the logical cores, at most 8 (4 on the rig's 8 cores / 16
#: threads). One means the sweep as it always was. Measured on the rig: a full rebuild is per-drive
#: work for three quarters of its time (the drive's page record and its verdicts), and that part is
#: what the helpers share; the ideal lap and the kept Lines piece stay with the one sweep, because
#: the ideal's record is one file per car and track.
WORKERS_SETTING = "SIMCOACH_WARM_WORKERS"

#: Fewer drives than this owe an answer: no helper is started (a restart with nothing to redo, or
#: the few drives after one session, cost less than starting processes).
HELPERS_MIN_DRIVES = 4

#: How often the sweep looks at its helpers' progress, and keeps its claim alive meanwhile.
HELPERS_POLL_S = 5.0


def worker_count() -> int:
    """How many processes may share a rebuild: the driver's number, or a quarter of the cores."""
    text = os.environ.get(WORKERS_SETTING, "").strip().lower()
    if text and text != "auto":
        try:
            return max(1, min(32, int(text)))
        except ValueError:
            pass
    return max(1, min(8, (os.cpu_count() or 4) // 4))


def game_running() -> bool:
    """Is a game this build knows running? Then the sweep stays one idle process. Never raises."""
    try:
        from ingest import simhub

        names = simhub.process_names()
        if names is None:
            return False
        return any(simhub.game_in(names, game) for game in simhub.GAME_PROCESS_TOKENS)
    except Exception:
        return False


#: LOCAL FIX L40 (rig 2026-12-10): **Windows' background mode only while a game runs.** The mode
#: lowers memory and disk priority as well as CPU, so the sweep never takes the disk from the game —
#: and it slows a rebuild: the same 40-drive rebuild by the one worker, started with the app's own
#: flags, took **271 s / 269 s** in background mode and **158 s / 157 s** at the Idle priority class
#: (two runs each on a quiet rig, 2026-12-10). With no game there is
#: nothing to protect, so the worker starts at idle priority and enters background mode the moment a
#: game appears (checked before every drive). It never leaves it again in that run.
_BACKGROUND = {"on": False}


def follow_game() -> bool:
    """Enter background mode if a game has appeared. `True` when this call switched. Never raises."""
    if _BACKGROUND["on"]:
        return False
    try:
        if not game_running():
            return False
        from ingest.facts_worker import _go_idle

        _go_idle(True)
        _BACKGROUND["on"] = True
        return True
    except Exception:
        return False


def _run_helpers(todo: Sequence[Path], count: int, *, claim: "Claim | None" = None,
                 tick: "Callable[[], None] | None" = None, pages: bool = False,
                 finished: "dict[str, bool] | None" = None) -> int:
    """Share `todo` among `count` helper processes and wait for them. Returns how many started.

    `pages=True` (LOCAL FIX L50) is the second kind of helper: it keeps each of its drives' Lines
    piece (`_warm_page`) and nothing else, and writes down which drives it finished and whether
    each has a line. `finished` is filled from those notes — `{folder: has a line}` — so the sweep
    builds, itself, the piece of any drive no helper reported.

    Each helper is `core.warm_worker --helper-list <file>`: idle priority, no window, and only the
    per-drive work of its own drives (facts, column stores, page record, verdicts) — no ideal, no
    Lines piece, no claim. A helper stops by itself after the drive in hand when a recording starts
    or the game appears. A helper that cannot start costs nothing: its drives are still in the
    sweep's own loop, which runs after this and builds whatever is left.
    """
    groups = [list(todo[index::count]) for index in range(count)]
    root = Path(__file__).resolve().parent.parent
    started: list[tuple["subprocess.Popen", Path]] = []
    for index, group in enumerate(groups):
        if not group:
            continue
        listing = claim_directory() / f"helper-{os.getpid()}-{index}.json"
        try:
            listing.parent.mkdir(parents=True, exist_ok=True)
            listing.write_text(json.dumps([str(folder) for folder in group]), encoding="utf-8")
            plan = no_window.launch(WORKER_MODULE, "--helper-list", listing,
                                    *(("--helper-pages",) if pages else ()))
            kwargs: dict[str, Any] = {"cwd": str(root), "stdin": subprocess.DEVNULL,
                                      "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                                      "close_fds": True}
            if plan["creationflags"]:                        # pragma: no cover - Windows only
                kwargs["creationflags"] = plan["creationflags"]
            started.append((subprocess.Popen(plan["argv"], env=plan["env"], **kwargs), listing))
        except OSError:
            continue
    # LOCAL FIX L79: the end of the helpers is seen within half a second (it was up to five, twice
    # in every warm-up); the claim and the progress are still touched every `HELPERS_POLL_S`.
    due = time.monotonic() + HELPERS_POLL_S
    while any(process.poll() is None for process, _listing in started):
        time.sleep(min(0.5, HELPERS_POLL_S))
        if time.monotonic() < due:
            continue
        due = time.monotonic() + HELPERS_POLL_S
        if claim is not None:
            claim.heartbeat()
        if tick is not None:
            try:
                tick()
            except Exception:
                pass
    for _process, listing in started:
        if finished is not None:
            note = _read_record(listing.with_suffix(".out"))
            for name, answer in ((note or {}).get("finished") or {}).items():
                finished[str(name)] = bool(answer)
        for path in (listing, listing.with_suffix(".out")):
            try:
                path.unlink()
            except OSError:
                pass
    return len(started)


# ------------------------------------------------------------------------------------------------
# LOCAL FIX L31 (rig 2026-12-10): a start-up with nothing new does not walk the pool
# ------------------------------------------------------------------------------------------------
#: A sweep that ran to its end writes one line: a digest of every folder of the pool (its
#: `session.json` and stream by size and time, and when its `laps` directory last changed) and of the
#: rule generations the stored answers were made by. The next start compares: the same digest and no
#: drive owing an answer means nothing has moved since a complete sweep, so there is nothing to do.
#: Measured on the rig before this: 34.6 s of one core at every start (the ideal step 16.7 s and the
#: Lines step 10.7 s), to confirm 90 drives that were already done.
def sweep_stamp_path(pool: str | Path | None = None) -> Path:
    # not `*.json`: every `.json` in this folder that is not a priority report is a **claim**
    # (`tests/test_parallel_claims.py` counts them that way), and this is not one
    return claim_path(pool).with_suffix(".swept")


def _sweep_digest(order: Sequence[Path], flags: Sequence[Any]) -> str:
    """What a complete sweep was a sweep **of**: the pool as it stood, and the rules it used."""
    from core import driver as _driver
    from core import serve as _serve
    from core.session import _folder_key
    from analysis import theory as _theory
    from laps import facts as _facts

    def _laps(folder: Path) -> Any:
        try:
            return (Path(folder) / "laps").stat().st_mtime_ns
        except OSError:
            return None

    rules = (_facts.FACTS_VERSION, _facts.RULES_VERSION, _facts.DRIVE_VERSION, _facts.DRIVE_RULES,
             _theory.RULES, _theory.IDEAL_VERSION, _theory.STORE_VERSION,
             _serve.IDEAL_CHUNK_VERSION, _serve.IDEAL_ANSWER_VERSION, _serve.IDEAL_RULES_GENERATION)
    folders = sorted(order, key=lambda path: Path(path).name)
    body: tuple[Any, ...] = (rules, tuple(flags),
                             tuple((Path(folder).name, _folder_key(Path(folder)), _laps(Path(folder)))
                                   for folder in folders))
    # whose drives they are, and only when one has a name: a pool with none keeps the stamp it has
    named = tuple((Path(folder).name, _driver.stamp(folder)) for folder in folders
                  if _driver.stamp(folder) is not None)
    if named:
        body += (named,)
    return hashlib.sha1(repr(body).encode("utf-8", "replace")).hexdigest()


def _read_sweep_stamp(pool: str | Path | None) -> str | None:
    record = _read_record(sweep_stamp_path(pool))
    return None if not record else str(record.get("digest") or "") or None


def _write_sweep_stamp(pool: str | Path | None, digest: str) -> None:
    path = sweep_stamp_path(pool)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"v": 1, "digest": digest, "at": round(time.time(), 1)}),
                       encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def redo_reason(folder: Path) -> str | None:
    """Why the sweep owes this drive an answer — `None` when it does not.

    The question History's *"updating N of 96 drives"* counts, in words. It is the **drive record**
    that is asked (`laps.facts.drive_freshness`), because that record is the answer every page of the
    drive reads; a lap whose facts are older than a current record is redone when the record is
    rebuilt, and the record's own key cannot say otherwise. One small JSON read per drive, once per
    sweep.

    **A drive with no readable lap owes nothing** (measured in v0.3.33). It can never be given
    a record — there is no lap to make one from — so it stayed `fresh: False` for ever and was in the
    sweep's `pending` set on every pass: on a 90-drive pool, 26 of them owed an answer at the start
    of every sweep and the sweep never converged (26 → 113 s → 26 → 137 s, indefinitely). The rig's
    own step 3 describes the same folders from the other side: 23 session folders with 0 or 1 lap,
    and no `facts.scb`. A lap-less drive is skipped, not retried.

    **A few old drives can owe an answer when new ones arrive, and here is the sentence for it**:
    a SimHub window's record holds the native recording's verdict, so its key carries the number of
    native windows of its car and track (`laps.facts.drive_twins`). Two new native windows of that
    car and track expire the record of every window of it that named no twin — their own files do
    not move, and nothing else about them changed. And while one of those native windows is still
    being written, no record is kept for them at all (`analysis.report.twin_recording`), so they are
    answered again at every pass until it closes. A drive of another car and track, a native drive
    (its own count is 0), and a window whose record names its twin (it follows that folder only) do
    not owe for either reason. A person can read all of this for the drives on a PC with
    `python -m tools.sweep_reasons`.
    """
    try:
        from laps import facts

        if not facts.laps_of(folder):
            return None
        state = facts.drive_freshness(folder)
        if state["fresh"]:
            return None
        if not state["stored"]:
            #: A window of a car and track whose native recording is still open is answered and
            #: **not kept** (`analysis.report.page_report`), so it has no record to be stale: say
            #: that, rather than "there is no record of it yet", which would send a person looking
            #: for a write that is deliberately not made.
            try:
                from analysis.report import twin_recording

                recording = twin_recording(folder)
            except Exception:           # a report that cannot be asked is no reason to fail here
                recording = None
            if recording:
                shared = "a native recording of its car and track is still being written"
                return f"{shared} ({recording}), so its answer is not kept yet"
        return state.get("why") or "its record is not this build's answer"
    except Exception:                       # a drive that cannot be read is one to try
        return "it cannot be read"


def _needs_redo(folder: Path) -> bool:
    """Does this drive owe the sweep an answer? `redo_reason(folder) is not None` — one rule."""
    return redo_reason(folder) is not None


def warm_laps(folders: Sequence[Path] | None = None, *, pause_s: float | None = PAUSE_S,
              ideals: bool = True, reports: bool = True, stores: bool = True,
              pool: bool = True, stop: "Callable[[], bool] | None" = None,
              defer_while_recording: bool = False, pages: bool = False,
              claim: "Claim | None" = None, workers: int = 1) -> dict[str, Any]:
    """Give every folder on disk everything a page would ask it for, and the pool its summaries.

    `folders=None` is every folder `core.serve.SESSIONS_DIR` lists, newest first, because the drive
    the driver opens next is almost always the one just recorded. The return value is the sweep's
    own account: `{"folders", "laps", "ideals", "reports", "stores", "pool", "pages", "skipped",
    "deferred", "seconds", "warm"}`.

    `defer_while_recording=True` is the rule this release is built on (rig 2026-12-05: 11 minutes of
    CPU at start-up, *"and the driver may start driving"*): a sweep asked for while a folder is
    being written does **nothing at all** and says which drive it yielded to. It is off by default
    so an explicit call (a test, `--pages` on a finished pool) still means what it says; the worker
    passes it, after `wait_for_track` has already waited the drive out.

    `pages=True` also renders each drive's Lines page with the ideal (`_warm_page`), which is what
    keeps the answer of a page's expensive second half before the driver opens it.

    **Every drive it reaches also keeps its ideal's own answer** (`done["ideal_answers"]`, the rig's
    item 7): the digest `analysis.theory.answer_digest` names and the laps it was drawn from, in the
    drive's container, so a page's ideal half answers a new process without the theory.

    **The newest drive is built first, then the pool pass, then the rest** (v0.3.27 — the order is
    in the body, with the rig's number). It used to be pool-first, which meant no drive had a record
    at all until every folder had been classified: the driver's first page after an install paid for
    it, on a machine where the sweep was doing the same work in another process.
    """
    from core import session as session_mod

    if folders is None:
        folders = session_mod.list_session_folders(_sessions_dir())
    order = list(folders)
    #: The newest drive first: its folder name starts with the date, so the name's own order is it.
    order.sort(key=lambda path: Path(path).name, reverse=True)
    done: dict[str, Any] = {"folders": 0, "laps": 0, "ideals": 0, "ideal_answers": 0, "reports": 0,
                            "verdicts": 0, "stores": 0,
                            "remeasured": 0, "dropped": 0,
                            "pool": 0, "pages": 0, "skipped": 0, "deferred": [], "seconds": 0.0,
                            #: v0.3.30: how often and how long this sweep got out of the driver's
                            #: way. The rig's item 4 is a page-vs-sweep measurement; this is the
                            #: sweep's own side of it (`core.warm.page_state` is the page's side).
                            "page_waits": 0, "waited_s": 0.0,
                            #: the page of the **last** wait, and when it ended — `/api/live/state`'s
                            #: `warm.priority.page` (v0.3.31; step 7b asked for them by name)
                            "page_last": None, "page_at": None,
                            #: v0.3.32: how many drives had no answer of this build's when the
                            #: sweep started, and how many it has given one since. History prints
                            #: "updating 12 of 96 drives" from these (`redo_state`).
                            "of": 0, "done": 0,
                            "helpers": 0,                  # LOCAL FIX L28: helper processes used
                            "unchanged": False,            # LOCAL FIX L31: nothing moved, no walk
                            "warm": True}
    #: Which drives the sweep owes an answer — the number History reports. A drive whose page record
    #: is this build's is current (its facts are older only if a rule changed under a record written
    #: after them, which the record's own key cannot say; the laps are then redone as `build` asks
    #: for them, and the answer is unchanged). Asked before the first drive, so "12 of 96" is the
    #: work this sweep was asked for and not a number that grows behind it.
    #: **one look at the pool for the whole question** (v0.3.35): a drive's record now says whether the
    #: pool holds a native window of its car/track/layout (`laps.facts.drive_key`'s `twins`), so asking
    #: 90 drives outside a walk pays 90 walks of the folder — measured 93 ms against 5 ms inside one,
    #: and a walk on the rig's 7 200 rpm disk is not 1 ms. `core.session.one_walk` is the rule every
    #: page already follows.
    from core.session import one_walk

    with one_walk():
        pending = {str(Path(folder)) for folder in order if _needs_redo(Path(folder))}
    done["of"] = len(pending)
    if claim is not None:
        remember_redo(done, pool=_pool_of(order), newest=(Path(order[0]).name if order else None))

    counted: set[str] = set()              # LOCAL FIX L28: drives already counted as done
    #: LOCAL FIX L50 (rig 2026-12-10): when helpers share a rebuild, the Lines piece of every drive
    #: is left for them too. It is per-drive work that reads the pool's ideal and writes one file of
    #: its own, and it was 33-35 s of a 132 s rebuild done by the one sweep while six helpers had
    #: already finished. The ideal lap itself stays with the sweep (one record per car and track),
    #: so the pieces are kept only after the sweep's own loop has brought every ideal up to date.
    defer_pages = {"on": False}
    page_todo: list[Path] = []
    started = time.perf_counter()
    # LOCAL FIX L31: only the app's own whole-pool sweep (it holds the claim) may skip, or stamp
    stamp_flags = (bool(ideals), bool(reports), bool(stores), bool(pool), bool(pages))
    complete = {"yes": True}
    if claim is not None and not pending and order:
        try:
            if _read_sweep_stamp(_pool_of(order)) == _sweep_digest(order, stamp_flags):
                done["unchanged"] = True
                done["skipped"] = len(order)
                done["seconds"] = round(time.perf_counter() - started, 1)
                remember_redo(done, pool=_pool_of(order), finished=True,
                              newest=(Path(order[0]).name if order else None))
                LAST.clear()
                LAST.update(done)
                return done
        except Exception:                      # a stamp that cannot be read is a sweep that runs
            pass
    if defer_while_recording:
        live = recording_folders(order)
        if live:
            # nothing is built: a page that needs an answer builds that one answer itself, exactly
            # as it did before this module existed (`laps.facts.read` misses, `laps.facts.write`
            # fills) — the game keeps the machine, and the sweep comes back when the drive is over
            done["skipped"] = len(order)
            done["deferred"] = [str(folder) for folder in live]
            done["seconds"] = round(time.perf_counter() - started, 1)
            LAST.clear()
            LAST.update(done)
            return done
    ideal_lap = None
    if ideals:
        from core import ideal_overlay
        ideal_lap = ideal_overlay.ideal_lap

    def yield_to_pages() -> bool:
        """Get out of the driver's way: wait while a page is being built (v0.3.30).

        Called before each expensive item of `build()`, never inside one: a folder's own work is
        bounded by seconds, the page's wait is not bounded at all, and the page is the thing someone
        is looking at. Returns `False` when `stop` says to give up (the app is closing).

        The count is the sweep's account of it (`done["page_waits"]`, `done["waited_s"]`): the rig's
        step 4 reads it beside `warm.priority`, and the A/B in this release's report is the same number
        with `SIMCOACH_PAGE_FIRST=0`.

        **And the rig can read it while it happens** (v0.3.31 — step 7b was *"`warm.priority` has
        no `page` or `yielded` counters, so the rig cannot see the sweep giving way"*). The counters
        live in two places for two reasons: the claim record, which `Claim.describe` rewrites on the
        spot and which `/api/live/state` reads from the other process while the sweep is running, and
        `<pool>.priority.json`, which outlives the claim (`remember_page_counters` at the end of
        `warm_laps`) so a finished sweep can still be asked what it gave way to.
        """
        if not page_first_enabled():
            return True
        started = time.perf_counter()
        state = page_state()
        free = wait_for_page(stop=stop, claim=claim)
        waited = time.perf_counter() - started
        if waited >= (PAGE_POLL_S / 2.0):                 # a free look is not a wait
            done["page_waits"] += 1
            done["waited_s"] = round(float(done["waited_s"]) + waited, 2)
            done["page_last"] = str((state or {}).get("what") or "a page")
            done["page_at"] = round(time.time(), 1)
            if claim is not None:
                # **Both names** (v0.3.32): the reference document and this function's reader call
                # it `waited_s`, and the claim used to carry it only as `page_waited_s` — so a reader of
                # a *running* sweep got `waits` from the claim and `waited_s` from a file that the sweep
                # writes when it ends, which is how the rig read `waits 1, waited_s 0.0` beside a real
                # 8.58 s. One write, two spellings, so no reader can see half a number again.
                claim.describe(page_waits=done["page_waits"], page_waited_s=done["waited_s"],
                               waited_s=done["waited_s"],
                               page_last=done["page_last"], page_at=done["page_at"])
        return free

    def build(folder: Path) -> None:
        """Everything one finished folder needs — the body of the sweep, once per drive."""
        if stop is not None and stop():
            done["skipped"] += 1
            complete["yes"] = False
            return
        folder = Path(folder)
        if claim is not None:
            follow_game()                      # LOCAL FIX L40: a game appeared — give it the disk
        try:
            # LOCAL FIX L24 (rig 2026-12-09): one look at the sessions folder per drive. Outside a
            # walk the ideal step listed the whole pool thousands of times (1.36 million stat calls,
            # 65-94 s per Nordschleife drive, 760 s of a 784 s sweep); inside one it is 0.4 s.
            # The sweep writes only under `.cache`, never a session folder, so one view per drive
            # cannot go stale within that drive's work.
            with one_walk():
                _build_one(folder)
        except Exception:                                     # one folder never costs the sweep
            done["skipped"] += 1
            complete["yes"] = False
        finally:
            #: v0.3.32: the drive was owed an answer when the sweep began, and now it has one —
            #: a drive that is being recorded, or could not be read, is counted as tried (the next
            #: start asks again). `finally` on purpose: every early `return` above is one drive done.
            if str(folder) in pending and str(folder) not in counted:
                counted.add(str(folder))
                done["done"] += 1
                if claim is not None:
                    remember_redo(done, pool=_pool_of(order),
                                  newest=(Path(order[0]).name if order else None))
                    claim.describe(redo_done=done["done"], redo_of=done["of"])
            if claim is not None:
                claim.heartbeat()                             # still working, still alive
            if pause_s:
                time.sleep(pause_s)


    def _build_one(folder: Path) -> None:
        """One drive's work: facts, its column stores, its page record, its ideal, its kept line."""
        if (folder / "session.inprogress").exists():      # being recorded: nothing to keep
            done["skipped"] += 1
            complete["yes"] = False
            return
        laps = _lap_facts(folder)
        if not laps:
            # LOCAL FIX L23 (rig 2026-12-09): a drive whose laps give no facts (a one-lap or part-lap
            # drive) still has lap files, so `_needs_redo` counts it until it has a page record.
            # Returning here without one put 16 such drives back on the list at every start. The
            # record is built and kept (0.3-4.6 s each, once), and the drive is then answered.
            try:
                from laps import facts as _facts_l23

                if reports and _facts_l23.laps_of(folder):
                    from analysis.report import page_report

                    page_report(folder)
                    done["reports"] += 1
            except Exception:                  # a record that cannot be built costs a slow page
                pass
            done["skipped"] += 1
            return
        done["folders"] += 1
        done["laps"] += laps
        #: **A record no measurement made is measured again here, in the sweep** (v0.3.35). `migrate` in
        #: v0.3.32–v0.3.34 re-encoded a container's records without their span (`pack_facts` read
        #: `span`, a decoded record answers `start_m`/`end_m`), and a wrong record that never moves keeps
        #: its hash — so the span is read, and the lap measured again. One 25 km lap costs **55–79 ms**
        #: on a 4-core machine (a 1.4 km synthetic lap, 7 ms), so a store with many of them is a minute of
        #: work the first page must not wait for: `laps.facts.adopt_all` only counts them at start-up.
        try:
            from laps import facts as _facts

            spans = _facts.repair_spans(folder)
        except Exception:                  # a store is an acceleration, never the sweep's failure
            spans = {"laps": [], "dropped": []}
        done["remeasured"] += len(spans["laps"])
        done["dropped"] += len(spans["dropped"])
        if stores:
            if not yield_to_pages():
                done["skipped"] += 1
                complete["yes"] = False
                return
            try:
                done["stores"] += _column_stores(folder)
            except Exception:
                pass
        if reports:

            #: The drive's page record (G54): the rig's first visit to a drive is 1–15 s, and all
            #: of it is one `build_report`. Building it here means the driver's click reads it
            #: (`laps.facts.read_drive`, 0.15 s) instead of paying for it, and a drive being
            #: recorded is already skipped above, so a record is only ever made of a finished one.
            if not yield_to_pages():
                done["skipped"] += 1
                complete["yes"] = False
                return
            try:
                from analysis.report import page_report

                page_report(folder)
                done["reports"] += 1
            except Exception:                  # a record that cannot be built costs a slow page
                pass
            #: **The drive's verdicts go into its own container here** (v0.3.35, the driver's choice of
            #: one store). `_store_folder` writes them when a **lean read** works an answer out, and
            #: until now the only lean reads were a page that had nothing stored and the pool ideal's
            #: own pass — so on the rig **1 of 86** containers had them, and History was served by the
            #: flat `.cache/verdicts` folder instead. Measured here on the 90-drive pool: warming three
            #: drives left 43 containers answering, because only those 43 were ever classified. This is
            #: that classify, once per drive, in the sweep — the work History used to do on a page.
            #: **The store is moved to the drive's identity name before anything reads it** (v0.3.35).
            #: An install that gives the store a new naming must not redo every answer, so the old
            #: path-hash folder is renamed — with its record hashes compared before and after — and only
            #: then read. A drive whose old folder is a duplicate, or holds different records, is left
            #: alone here and named for the duplicate merge (`tools/store_identity.py`).
            try:
                moved = facts.adopt_identity(folder)
                if moved.get("moved"):
                    done["stores"] = done.get("stores", 0) + 1
            except Exception:                  # a store that cannot be moved is read as it stands
                pass
            try:
                from laps.read import classify_folder

                classify_folder(folder, lean=True)
                done["verdicts"] = done.get("verdicts", 0) + 1
            except Exception:                  # a drive whose rows cannot be read answers as before
                pass
        if ideal_lap is not None:
            #: The ideal is the pool's answer, not the drive's: it is what the Lines tab draws
            #: and what the Report tab's "vs the ideal" line compares with, and the rig measured
            #: it as the slowest single ask of a first visit (18.9 s on 19:55-3). A drive with
            #: no ideal (an out-lap-only folder, 24 of the rig's 37) answers `None` and is not
            #: counted: nothing was warmed because there is nothing to warm.
            if not yield_to_pages():
                done["skipped"] += 1
                complete["yes"] = False
                return
            if ideal_lap(folder) is not None:
                done["ideals"] += 1
                #: **and the answer itself is kept** (the rig's item 7): the digest, the laps the
                #: ideal was drawn from and `lean` — one record in the drive's own container
                #: (`core.serve.keep_ideal_answer`, `laps.factstore`'s kind `IDEAL`), so a Lines
                #: page's ideal half in a **new process** answers from it without walking the pool
                #: (`analysis.theory.theoretical_best` on every visit was 0.071 s of the 0.165 s warm
                #: render here, and the rig's Lines page is 0.76/0.98 s). The person's ruling is
                #: that this is made **during warm-up, not on the first visit** — which is why it is
                #: written here and never from a page (`core.serve.may_keep_ideal_answer`).
                try:
                    from core import serve as _serve

                    done["ideal_answers"] = (done.get("ideal_answers", 0)
                                             + (1 if _serve.keep_ideal_answer(folder) else 0))
                except Exception:          # a record that cannot be written costs a slow page
                    pass
        if pages:
            #: G54: the page the driver actually clicks, asked for here — its second half is
            #: the ideal chunk the rig measured at 2.6 s *every time* a Lines page was opened
            #: (rig 2026-12-05, step 9). It is answered once, here, and kept; a drive whose
            #: page cannot be rendered is one slow page and nothing else.
            #: v0.3.30: it is asked as **the ideal's own half** now
            #: (`core.serve.session_ideal_fragment`), which is the same kept chunk without
            #: rendering a page nobody looked at — the shell, the gain map and the replay of a
            #: page that is never sent. The sweep competes with the driver's own page for the
            #: machine, and the part it does not need to compete with is gone.
            if defer_pages["on"]:
                page_todo.append(folder)           # LOCAL FIX L50: the helpers keep it, below
                return
            if not yield_to_pages():
                done["skipped"] += 1
                complete["yes"] = False
                return
            if _warm_page(folder):
                done["pages"] += 1

    #: **The drive the driver is about to open comes first** (v0.3.27). The rig's first page after an
    #: install is the one for the drive just recorded, and it took 138.8 s while the sweep was still
    #: in its pool pass: with `store_pool` first, *nothing at all* was ready for any drive until the
    #: whole pool had been classified (55.2 s of the rig's install page was that pass; of the 199.9 s
    #: page measured here on the converted `j4/rigpool` it was 91.1 s). A page may never wait for the
    #: sweep, so the sweep gives it something to read: the newest folder's facts, page record, ideal
    #: and kept Lines chunk first, then the pool pass — which the record's own `laps.pb` walk has
    #: already filled with most folders' answers, so it is no longer quadratic — then the rest.
    rest = order
    if order:
        build(order[0])
        rest = order[1:]
    if pool:
        #: The pool pass after the newest drive: the drive's own page record asks `laps.pb` for its
        #: siblings (`analysis.report._record_answers`), which stores most folders' answers as it
        #: goes, so this pass is mostly `stored_answer` hits by the time it runs — and a folder the
        #: record's walk could not answer (the rig's 12 empty native folders) is kept here.
        try:
            done["pool"] = store_pool(order, pause_s=0.0, stop=stop)["stored"]
        except Exception:
            done["pool"] = 0
    # LOCAL FIX L28: the drives that owe an answer are shared among helper processes first — their
    # own per-drive work only. The loop below then finds those records made and adds the ideal and
    # the Lines piece, and builds anything a helper left. Not while a game runs, and not for a few.
    if workers > 1 and not (stop is not None and stop()):
        todo = [Path(folder) for folder in rest if str(Path(folder)) in pending]
        if len(todo) >= HELPERS_MIN_DRIVES and not game_running():
            def tick() -> None:
                moved = False
                for folder in todo:
                    if str(folder) not in counted and not _needs_redo(folder):
                        counted.add(str(folder))
                        done["done"] += 1
                        moved = True
                if moved and claim is not None:
                    remember_redo(done, pool=_pool_of(order),
                                  newest=(Path(order[0]).name if order else None))
                    claim.describe(redo_done=done["done"], redo_of=done["of"])

            done["helpers"] = _run_helpers(todo, min(int(workers), len(todo)), claim=claim, tick=tick)
            tick()
            defer_pages["on"] = bool(done["helpers"]) and bool(pages)
    for folder in rest:
        build(folder)
    if page_todo:
        # LOCAL FIX L50: every ideal is up to date now; the helpers keep the Lines pieces. A drive no
        # helper reported (it stopped for a recording or the game, or could not start) is done here.
        defer_pages["on"] = False
        reported: dict[str, bool] = {}
        if not (stop is not None and stop()) and not game_running():
            _run_helpers(page_todo, min(int(workers), len(page_todo)), claim=claim, pages=True,
                         finished=reported)
        for folder in page_todo:
            answer = reported.get(str(folder))
            if answer is None:
                if not yield_to_pages():
                    done["skipped"] += 1
                    complete["yes"] = False
                    continue
                answer = _warm_page(folder)
            if answer:
                done["pages"] += 1
    done["seconds"] = round(time.perf_counter() - started, 1)
    #: The sweep's own account of giving way, filed where it outlives the claim (v0.3.31):
    #: `Claim.release` deletes the live record at the end, and the rig asks after the sweep is over.
    #: **Only a sweep that yielded files it** — a sweep that never met a page has nothing to say
    #: (`priority_state` answers `waits: 0` for it anyway), a `warm_laps` a test or the thread-mode
    #: sweep runs without a claim has no priority record to write beside, and neither may create a
    #: file in the app folder's `.cache` (the rig's own finding: the suite must not write the app's).
    if claim is not None and done["page_waits"]:
        remember_page_counters(done, pool=_pool_of(order))
    if claim is not None and complete["yes"] and order and not (stop is not None and stop()):
        # LOCAL FIX L31: this sweep reached every drive — say what it was a sweep of
        try:
            with one_walk():
                if not any(_needs_redo(Path(folder)) for folder in order):
                    _write_sweep_stamp(_pool_of(order), _sweep_digest(order, stamp_flags))
        except Exception:
            pass
    if claim is not None:
        #: the redo is over: `of` drives needed an answer when it began, `of` have one now (a drive
        #: that could not be read is counted too — it was tried, and the next start asks again).
        #: A page that asked while the sweep ran shows "updating" no more; `finished` says so even
        #: after the claim is released, so History can tell "done" from "never ran".
        remember_redo(done, pool=_pool_of(order), finished=True,
                      newest=(Path(order[0]).name if order else None))
    LAST.clear()
    LAST.update(done)
    return done


# ------------------------------------------------------------------------------------------------
# starting it: a thread here, or (by default) a process of its own
# ------------------------------------------------------------------------------------------------
def start_warm_laps(folders: Sequence[Path] | None = None, *,
                    pause_s: float | None = PAUSE_S) -> "threading.Thread | None":
    """Start the one facts sweep of **this** process (idempotent: a second call returns the first).

    A daemon thread: it must never hold the app open, and the server's shutdown does not wait for
    it. `None` when the sweep is switched off (`SIMCOACH_WARM=0`). This is what a test and a
    `SIMCOACH_WARM=thread` start-up call; the app itself spawns `core.warm_worker` instead
    (`start_warm`), because a thread here shares the interpreter lock with the recorder's loop.
    """
    global _WARM_THREAD
    if not enabled():
        return None
    with _LOCK:
        if _WARM_THREAD is not None and _WARM_THREAD.is_alive():
            return _WARM_THREAD
        thread = threading.Thread(target=warm_laps, args=(folders,), kwargs={"pause_s": pause_s},
                                  name="facts-warm", daemon=True)
        _WARM_THREAD = thread
        thread.start()
        return thread


def spawn_worker(folders: Sequence[Path] | None = None) -> "subprocess.Popen | None":
    """Start `core.warm_worker` on this install's sessions folder. Never blocks, never waits.

    The flags are `ingest.recorder._spawn_worker`'s (the same shape for the same reason): no pipe to
    read, no `wait()`, `IDLE_PRIORITY_CLASS` so the child yields the CPU to the game, and a detached
    process so closing this window does not kill a sweep a page will want. On this machine the child
    lowers its own priority as well (`core.warm_worker._go_idle`).

    `LAST_SPAWN` keeps what was asked and which pid was started, so `/api/live/state`'s
    `warm.priority` answers in the second before the child has filed its own report (v0.3.27).

    `None` when the sweep is off, when it is switched to a thread (`SIMCOACH_WARM=thread`), when a
    worker this process started is still running, or when the interpreter cannot be spawned at all —
    a sweep that cannot start costs a slow page and nothing else.
    """
    global _WORKER
    if not enabled() or in_process():
        return None
    with _LOCK:
        if _WORKER is not None and _WORKER.poll() is None:
            return _WORKER
        root = Path(__file__).resolve().parent.parent
        kwargs: dict[str, Any] = {"cwd": str(root), "stdin": subprocess.DEVNULL,
                                  "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                                  "close_fds": True}
        #: G56, rig 2026-12-06: the first warm-up after an install had a visible window, because
        #: `sys.executable` in a venv is the launcher and the no-window flags stop at it (the
        #: recorder's spawn had the same fault; both are `core.no_window`'s now, in one place).
        try:
            plan = no_window.launch(WORKER_MODULE, *(Path(folder) for folder in (folders or ())))
            flags = plan["creationflags"]
            if flags:                                        # pragma: no cover - Windows only
                kwargs["creationflags"] = flags
            _WORKER = subprocess.Popen(plan["argv"], env=plan["env"], **kwargs)
        except OSError as exc:                               # no interpreter, no permission
            _WORKER = None
            LAST_SPAWN.clear()
            #: `NoSafeInterpreter` arrives here too (v0.3.28): a venv whose base interpreter is not
            #: there is not started through the launcher, because that is the process that makes the
            #: window. The page reads this as "the sweep did not start", which is what happened.
            LAST_SPAWN.update({"asked": asked_priority(), "error": type(exc).__name__})
            return _WORKER
        LAST_SPAWN.clear()
        LAST_SPAWN.update({"pid": _WORKER.pid, "at": round(time.time(), 1),
                           "flags": flags, "asked": asked_priority(),
                           "started": round(time.time(), 1),
                           #: the rig's next check reads this out of `/api/live/state` and says
                           #: which interpreter the sweep got, instead of trusting Task Manager
                           "executable": plan["executable"], "why": plan["why"]})
        return _WORKER



def start_warm(folders: Sequence[Path] | None = None) -> Any:
    """Start the sweep the way this build wants it: its own process, or a thread when asked.

    The one call `core.serve`'s start-up makes. Returns what was started (`subprocess.Popen` by
    default, a `threading.Thread` under `SIMCOACH_WARM=thread`) so a test can say which it got, and
    `None` when the sweep is off.
    """
    if not enabled():
        return None
    if in_process():
        return start_warm_laps(folders)
    return spawn_worker(folders)


def _sessions_dir() -> Path:
    """`core.serve.SESSIONS_DIR`, read at call time — a test (and `start.bat`) points it elsewhere."""
    from core import serve
    return serve.SESSIONS_DIR
