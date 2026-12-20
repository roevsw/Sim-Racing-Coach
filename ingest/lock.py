"""One repairer per folder (F5, rig v0.3.3 §1).

What went wrong on the rig: two Sim Coach instances started 6 s apart both ran
`ingest.lifecycle.repair_at_start` over the same interrupted session. Nothing stopped the second
from inspecting and repairing a folder the first was inside, and `ingest.recover.rewrite_raw` opened
`raw.csv.gz` with mode `"wb"` — truncate in place. So the second repairer shortened the file while
the first still held a handle at its old offset; the first's next write landed *past* the end of the
shorter file and the folder came back with a run of NUL bytes and then a deflate fragment with no
header. Lap files rewritten 22:38:44-46, raw at 22:38:50; the same fingerprint damaged the 1438
native session 13.5 s into its life.

Two defects, two fixes. This module is the first:

  * **mutual exclusion** — one owner per session folder, taken before the folder is inspected and
    held until the repair (or the recording) is finished. A folder whose lock a live process holds
    is skipped, never repaired: the second instance has nothing to add and nothing to wait for.
  * **no in-place rewrite of `raw.csv.gz`** — `ingest.recover.rewrite_raw` writes a temp file in the
    same folder, fsyncs it and `os.replace`s it. That fix stands on its own: even a repairer that
    *does* get in cannot make a live writer's handle point into a truncated file.

The lock is `session.lock` inside the session folder. Two layers, because each covers what the other
cannot:

  * **the carrier** — `os.open(O_CREAT | O_EXCL)` on POSIX: creating it *is* the claim, atomically,
    and it holds the holder's pid and the time it took the lock so a human and the log can say who.
    Never replace this with `open(..., "w")`; O_EXCL is the whole point.
  * **the enforcement** — `fcntl.flock(LOCK_EX | LOCK_NB)` on POSIX, `msvcrt.locking(LK_NBLCK, 1)`
    (an exclusive byte range, mandatory on Windows: a second process's write into the locked range
    fails with `ERROR_LOCK_VIOLATION`) on Windows. The kernel drops both when the holder exits, so a
    killed Sim Coach never leaves a folder nobody may repair. A pid file alone would: after a crash
    the pid is dead, `repair_at_start` skips, and if that pid is later reused by an unrelated process
    the skip never ends. The OS lock is what decides; the pid is what gets printed. The Windows range
    sits at `LOCK_OFFSET`, far beyond the pid text — see that constant for why (F6a).

`try_acquire` never blocks. There is no timeout and no queue: the loser of a race prints one line
and moves to the next folder (`ingest.lifecycle.repair_at_start`).

Windows API, part by part:

* carrier + ownership: `msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)` — `LockFile`, one byte, non-blocking,
  from file position `LOCK_OFFSET` (byte 1,000,000), *never* byte 0: a Windows byte-range lock is
  mandatory for readers too, so a lock on byte 0 also made the carrier's own pid text unreadable from
  any other handle (F6a, rig 2026-11-30 — `read_holder()` returned `Holder()` for a live holder);
* release: `msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)` — `UnlockFile` on the same range (the file position
  must be moved back first), then `os.close` — `CloseHandle`;
* **an unlock of a range that is not locked raises on Windows.** The rig's v0.3.5 probe measured
  `PermissionError [Errno 13]` from `UnlockFile` on a byte range the process never locked (Windows
  answers `ERROR_NOT_LOCKED`; the CRT reports it as `EACCES`). POSIX `flock(fd, LOCK_UN)` on a
  descriptor that holds nothing is a silent no-op, so this difference is invisible on Linux. Every
  release path here therefore unlocks **only what it locked** (`Lock.locked`), never unlocks twice
  (`Lock._fd` is cleared under a guard before anything is done with it), and swallows an `OSError`
  from the unlock anyway — `Lock.release()` must not be able to raise: it runs in `finally` paths of a
  repair and of a recording close;
* liveness (who to name in the log): `ingest.lifecycle.pid_is_running`, which uses
  `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION)` + `GetExitCodeProcess` — *not* `os.kill(pid, 0)`,
  which on Windows is `CTRL_C_EVENT` and would stop the other instance (LOCAL FIX L2).
"""

from __future__ import annotations

import errno
import json
import os
import random
import socket
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

#: Where the claim lives: inside the session folder, so it travels with the folder and needs no
#: second registry that could disagree with the disk. Never a session artefact — `ingest.export`
#: leaves it out of zips, and `release()` unlinks it.
LOCK_NAME = "session.lock"

#: Where the Windows byte-range lock sits — byte 1,000,000, nowhere near the payload (FIX-LIST F6a).
#:
#: `msvcrt.locking` is `LockFile`, and a Windows byte-range lock is *mandatory*: while a process holds
#: the range, a **read** of a byte in it through any other handle fails with `ERROR_LOCK_VIOLATION`
#: (the CRT reports it as `EACCES`), not only a write. Locking byte 0 therefore made the carrier's own
#: pid text unreadable — the rig's v0.3.4 Windows run measured `read_holder()` returning
#: `Holder(pid=None, raw='')` for a live holder, so the skip line could not name the process and seven
#: tests failed. The fix is the one the fix list suggests: keep the lock, move it off the text.
#:
#: The carrier is always truncated and rewritten at offset 0 by `_write_holder` and holds ~100 bytes
#: of JSON (`pid`, `taken`, `host`, `tool`), so no byte it can ever contain is near this offset.
#: `LockFile` may lock a range **beyond the end of the file** (winbase.h, LockFile: "Locking a region
#: that extends beyond the end of the file is not an error"), which is what lets a freshly created,
#: still empty carrier take the same lock. A filesystem that refuses the range (some SMB servers)
#: returns an error `_lock_fd` does not recognise as "held", so it answers `None` and `try_acquire`
#: falls back to the pid-and-age rule — the same fallback as before, nothing new to trust.
LOCK_OFFSET = 1_000_000

#: One byte is enough: the range *is* the claim, and a range cannot be taken twice.
LOCK_BYTES = 1


#: A carrier that exists but cannot be parsed yet is a holder mid-write (the file is created empty and
#: the pid lands microseconds later). Younger than this, it is treated as *live*, not stale, so a
#: racing second repairer cannot steal a lock that has just been taken.
UNREADABLE_GRACE_S = 10.0

#: How often we may try to create-or-steal before giving up. Each release is one syscall pair, so the
#: only reason to repeat is another process taking the lock between them.
ATTEMPTS = 20
DELAY_S = 0.02


@dataclass(frozen=True)
class Holder:
    """Who the carrier says holds the folder — for the message, never for the decision."""

    pid: int | None = None
    taken: float | None = None
    host: str = ""
    raw: str = ""

    def sentence(self) -> str:
        if self.pid is None:
            return f"another Sim Coach holds {LOCK_NAME}"
        when = ""
        if self.taken:
            when = f" since {time.strftime('%H:%M:%S', time.localtime(self.taken))}"
        return f"Sim Coach pid {self.pid}{when} holds {LOCK_NAME}"


@dataclass
class Lock:
    """A claim on one session folder. `bool(lock)` is True only when this process owns it."""

    folder: Path
    path: Path
    held: bool = False
    holder: Holder | None = None
    created: bool = False
    note: str = ""
    #: Did we actually take the OS byte range? False when `_lock_fd` answered `None` (a filesystem
    #: with no usable lock, e.g. some SMB mounts) — the claim then rests on the pid-and-age rule, and
    #: there is nothing for `release()` to unlock. On Windows asking anyway is what raises
    #: `PermissionError` (G10d), so the release must not ask.
    locked: bool = True
    _fd: int | None = field(default=None, repr=False)
    #: Serialises `release()`: the page and the recorder both run it from a thread pool, and a second
    #: thread must find `_fd` already cleared rather than close the same descriptor twice.
    _guard: Any = field(default_factory=threading.Lock, repr=False, compare=False)

    def __bool__(self) -> bool:
        return self.held

    def release(self) -> None:
        """Drop the claim: unlock, close, unlink the carrier. Idempotent and never raises.

        Three properties, each of which was a way to fail on Windows (FIX-LIST G10d):

        * **twice is safe** — `_fd` is taken out of the object under `_guard` before anything is done
          with it, so a second call (or `__exit__` after an explicit `release()`) finds `None` and
          returns. `UnlockFile` on a range that is not locked raises `PermissionError [Errno 13]`
          (measured by `installer/f6_windows_probe.py` check 4), and `os.close` on a closed descriptor
          raises too; neither is reachable now.
        * **after a failed claim is safe** — `Lock.locked` is False when no OS lock was taken (the
          "no kernel lock on this filesystem" fallback), and an unlock is not attempted.
        * **a second, unrelated failure cannot escape** — the unlock, the close and the unlink are
          each guarded, because this runs in the `finally` of a repair and of a recording close: a
          repair that did its work and then raised in its own teardown reads as a failed repair.

        The order is the platform's, unchanged: on Windows unlock → close → unlink (the handle must be
        closed before the file can be deleted); on POSIX unlink while the lock is still held → unlock
        → close, so a process that opened the inode before we removed it is caught by
        `try_acquire`'s identity check.
        """
        with self._guard:
            fd, self._fd = self._fd, None
            locked, self.locked = self.locked, False
            if fd is None:
                return
            if os.name == "nt":
                # Windows keeps a file open against deletion unless the handle asked for
                # FILE_SHARE_DELETE, and `os.open` does not: unlock, close, *then* remove. The unlock
                # must be on the same byte range as the lock (`_windows_lock` seeks to `LOCK_OFFSET`),
                # or the claim survives until the handle closes. A racing acquirer that gets in between
                # keeps the carrier alive and unlink fails harmlessly — the OS lock, not the file's
                # existence, is what decides who owns the folder.
                if locked:
                    _unlock_fd(fd)                                  # UnlockFile
                _close_quietly(fd)                                  # CloseHandle
                self.held = False
                try:
                    self.path.unlink()
                except OSError:
                    pass
                return
            # POSIX: unlink *while still holding* the lock, so a process that opened this inode before
            # we removed it is caught by the identity check in `try_acquire` and retries.
            try:
                here, there = os.fstat(fd), self.path.stat()
                if (here.st_dev, here.st_ino) == (there.st_dev, there.st_ino):
                    self.path.unlink()
            except OSError:
                pass
            if locked:
                _unlock_fd(fd)
            _close_quietly(fd)
            self.held = False

    def __enter__(self) -> "Lock":
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()


def lock_path(folder: Path) -> Path:
    return Path(folder) / LOCK_NAME


def read_holder(path: Path) -> Holder:
    """The carrier's content, as far as it can be read. Never raises: this only shapes a message.

    On Windows this works *while the carrier is held* only because the lock is at `LOCK_OFFSET`: a
    mandatory byte-range lock covers reads too, so this function used to return an empty `Holder()`
    for every live holder (F6a). It reads from offset 0 and stops at the end of the file, so it never
    touches a byte the lock could protect.
    """
    path = Path(path)
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return Holder()
    try:
        payload = json.loads(raw)
    except ValueError:
        return Holder(raw=raw)
    if not isinstance(payload, dict):
        return Holder(raw=raw)
    pid, taken = payload.get("pid"), payload.get("taken")
    return Holder(pid=pid if isinstance(pid, int) else None,
                  taken=float(taken) if isinstance(taken, (int, float)) else None,
                  host=str(payload.get("host") or ""), raw=raw)


# ------------------------------------------------------------------------------------------------
# the enforcement layers
# ------------------------------------------------------------------------------------------------
def _windows_lock(fd: int, mode: int) -> None:
    """One `LockFile`/`UnlockFile` on the carrier: the byte range `LOCK_OFFSET .. LOCK_OFFSET+1`.

    `msvcrt.locking` acts on the range that starts at the *current file position*, so both the lock and
    the unlock have to seek there first — an unlock at offset 0 unlocks nothing and leaves the claim
    behind for as long as the handle lives (the kernel drops it at `CloseHandle`, so the folder would
    stay claimed until the process exits). Raising `OSError` is the caller's business.
    """
    import msvcrt

    os.lseek(fd, LOCK_OFFSET, os.SEEK_SET)
    msvcrt.locking(fd, mode, LOCK_BYTES)


def _lock_fd(fd: int) -> bool | None:
    """Try to take the OS lock on `fd`.

    `True` — we hold it. `False` — another handle holds it (a live process). `None` — this platform
    or this filesystem has no usable lock (some SMB/NFS mounts), and the caller must fall back to
    reading the pid out of the carrier.
    """
    if os.name == "nt":
        import msvcrt

        try:
            _windows_lock(fd, msvcrt.LK_NBLCK)          # LockFile, LOCK_OFFSET, non-blocking
            return True
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EDEADLK):
                return False
            return None
    try:
        import fcntl
    except ImportError:                        # pragma: no cover - not this platform's job
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EAGAIN):
            return False
        return None


def _unlock_fd(fd: int) -> None:
    """Drop the OS lock on `fd`, and never raise: a release path that fails is a failed repair.

    On Windows this is `UnlockFile` on `LOCK_OFFSET` — and on a byte range the process does **not**
    hold it raises `PermissionError [Errno 13]` (`ERROR_NOT_LOCKED`): the rig's v0.3.5 probe measured
    exactly that (FIX-LIST G10d). POSIX `flock(LOCK_UN)` on a descriptor holding nothing is a silent
    no-op, which is why this asymmetry never showed up on Linux. Callers check `Lock.locked` first so
    an unlock is only attempted on a range this process took; the `except OSError` is the second net,
    for a claim the kernel dropped underneath us (a closed handle, a filesystem that changed its mind).
    """
    if os.name == "nt":
        import msvcrt

        try:
            _windows_lock(fd, msvcrt.LK_UNLCK)          # UnlockFile, the same byte range
        except OSError:                                # pragma: no cover - nothing to unlock
            pass
        return
    try:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_UN)
    except (ImportError, OSError):             # pragma: no cover
        pass


def _close_quietly(fd: int) -> None:
    """`CloseHandle`/`close(2)`, without letting a teardown raise.

    A descriptor that another thread already closed (`EBADF`) or that Windows refuses to close is not
    a reason for a repair to report failure after it has done its work: the kernel releases whatever
    is left when the process exits.
    """
    try:
        os.close(fd)
    except OSError:                                # pragma: no cover - a double close, or a dead fd
        pass


def _same_file(fd: int, path: Path) -> bool:
    """Is the path still the file this handle locked? False means we locked an unlinked inode."""
    try:
        here, there = os.fstat(fd), path.stat()
    except OSError:
        return False
    return (here.st_dev, here.st_ino) == (there.st_dev, there.st_ino)


def _write_holder(fd: int) -> None:
    """Write the pid text at offset 0. It never reaches `LOCK_OFFSET`, which is the point of F6a."""
    payload = json.dumps({"pid": os.getpid(), "taken": time.time(),
                          "host": socket.gethostname(), "tool": "sim-coach"}, sort_keys=True)
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        os.ftruncate(fd, 0)
        os.write(fd, payload.encode("utf-8"))
        os.fsync(fd)                           # the carrier must survive the crash it describes
    except OSError:
        # a full disk: the caller gets the error and no lock, so nothing may go on holding it
        _unlock_fd(fd)
        _close_quietly(fd)
        raise


def _pid_is_running(pid: int) -> bool | None:
    """Lazy import: `ingest.lifecycle` imports this module, and the liveness probe lives there
    (LOCAL FIX L2 — on Windows `os.kill(pid, 0)` is `CTRL_C_EVENT`, not a probe)."""
    from ingest.lifecycle import pid_is_running

    return pid_is_running(pid)


def _age_s(path: Path) -> float | None:
    try:
        return max(0.0, time.time() - path.stat().st_mtime)
    except OSError:
        return None


# ------------------------------------------------------------------------------------------------
# acquire
# ------------------------------------------------------------------------------------------------
def wait_acquire(folder: Path, wait_s: float, *, refusal_s: float = 1.0) -> Lock:
    """`try_acquire` again and again while another window holds the folder, for `wait_s` at most.

    Windows also refuses for an instant while the other window's carrier is being deleted: nobody is
    named then, just as with a folder that can never be written. Only a refusal that goes on for
    `refusal_s` is the second.
    """
    started = time.monotonic()
    nobody_since: float | None = None
    while True:
        held = try_acquire(folder)
        now = time.monotonic()
        if held.held or now - started > wait_s:
            return held
        if held.holder is None:
            nobody_since = now if nobody_since is None else nobody_since
            if now - nobody_since > refusal_s:
                return held
        else:
            nobody_since = None
        time.sleep(0.03)


def try_acquire(folder: Path, *, attempts: int = ATTEMPTS, delay_s: float = DELAY_S) -> Lock:
    """Claim `folder`, or return the reason we could not. Never blocks, never waits for a timeout.

    Per release:

    1. `os.open(O_CREAT | O_EXCL)` — if it works the folder is ours: take the OS lock on the fresh
       carrier and write our pid into it.
    2. If it exists, open it *without* O_EXCL and try the OS lock:
       * held → a live process is inside: return `held=False` with its pid. Nothing is touched.
       * free → the previous holder is gone (the kernel drops locks when a process dies), so the
         carrier is stale and may be taken over: rewrite it with our pid.
    3. If the filesystem cannot lock at all, fall back to the carrier's pid and age.

    The loser never unlinks anything; only `release()` removes the carrier, and only after checking
    that the file it is about to remove is still the one it locked.
    """
    folder = Path(folder)
    path = lock_path(folder)
    holder: Holder | None = None
    for _ in range(max(1, attempts)):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o644)
        except FileExistsError:
            fd = None
        except OSError as exc:                 # a folder we may not write to: say so, do not guess
            return Lock(folder, path, held=False, note=f"cannot create {LOCK_NAME}: {exc}")
        if fd is not None:
            locked = _lock_fd(fd)
            if locked is False:                # impossible in practice; be safe rather than sorry
                os.close(fd)
                continue
            if locked is True and not _same_file(fd, path):
                _unlock_fd(fd)
                os.close(fd)
                continue
            _write_holder(fd)
            return Lock(folder, path, held=True, created=True, _fd=fd, locked=locked is True,
                        note="" if locked else "no kernel lock on this filesystem")
        # the carrier already exists: somebody may be inside
        try:
            fd = os.open(path, os.O_RDWR)
        except FileNotFoundError:
            continue                            # vanished between the two calls: create again
        except OSError as exc:
            return Lock(folder, path, held=False, note=f"cannot open {LOCK_NAME}: {exc}")
        locked = _lock_fd(fd)
        if locked is True:
            if not _same_file(fd, path):
                _unlock_fd(fd)
                os.close(fd)
                continue                        # we locked an inode nobody can find any more
            _write_holder(fd)                   # the previous holder died: take the carrier over
            return Lock(folder, path, held=True, created=False, _fd=fd)
        os.close(fd)
        holder = read_holder(path) if locked is False else holder
        if locked is False:
            return Lock(folder, path, held=False, holder=holder, note=holder.sentence())
        # no kernel lock available here: the carrier's pid is all we have
        holder = read_holder(path)
        age = _age_s(path)
        running = _pid_is_running(holder.pid) if holder.pid else None
        if running is True:
            return Lock(folder, path, held=False, holder=holder, note=holder.sentence())
        if running is None and age is not None and age < UNREADABLE_GRACE_S:
            return Lock(folder, path, held=False, holder=holder,
                        note=f"{LOCK_NAME} is younger than {UNREADABLE_GRACE_S:.0f} s and unreadable")
        # stale, and nothing here can enforce anything: break it by hand and try again
        try:
            here = path.stat()
            if (here.st_dev, here.st_ino) == (path.stat().st_dev, path.stat().st_ino):
                path.unlink()
        except OSError:
            pass
        time.sleep(delay_s * (1.0 + random.random()))
    return Lock(folder, path, held=False, holder=holder,
                note=f"could not take {LOCK_NAME} in {attempts} attempt(s)")


@contextmanager
def folder_lock(folder: Path) -> Iterator[Lock]:
    """`with folder_lock(folder) as lock:` — `lock.held` is the only thing to branch on."""
    lock = try_acquire(folder)
    try:
        yield lock
    finally:
        lock.release()


def describe(folder: Path) -> str:
    """One line for a log or the driver: who holds this folder, or that nobody does."""
    path = lock_path(folder)
    if not path.exists():
        return f"no {LOCK_NAME}"
    return read_holder(path).sentence()
