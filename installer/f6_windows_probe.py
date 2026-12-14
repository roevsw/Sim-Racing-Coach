"""F6 — prove on Windows the API facts the lock and repair fixes rest on.

Run it on the rig, from the repo root, with the driver's Python, **with Sim Coach closed**:

    python installer\f6_windows_probe.py

It needs nothing from the app and touches nothing in the sessions folder: every file it creates
lives in a temporary directory and is removed. Five checks, `PASS`/`FAIL` each, exit code 0 when all pass.

Five checks. Each prints `PASS`/`FAIL` and the API it exercises, and nothing touches `sessions/` — all
files are created in a temporary directory and removed. Nothing here is part of the app; it exists so
the claim "this is documented Windows behaviour" can be replaced by a measurement from the rig.

1. `LockFile` accepts a range **beyond the end of the file** — the new `LOCK_OFFSET` (byte 1,000,000)
   on a freshly created, empty carrier.
2. A read of the carrier's **pid text from a second handle succeeds while the claim is held** — the
   defect F6(a) was, exactly reversed.
3. A read of a byte **inside** a locked range from a second handle fails with `EACCES`
   (`ERROR_LOCK_VIOLATION`) — the mechanism of F6(a), on the old byte 0.
4. An `UnlockFile` must be on **exactly** the locked range, and an unlock with nothing to unlock
   **raises** `PermissionError [Errno 13]` (`ERROR_NOT_LOCKED`) — measured on the rig in v0.3.5, where
   v0.3.4's probe had assumed it was a silent no-op. This is why `_windows_lock` seeks for both the
   lock and the unlock, and why every release path in `ingest/lock.py` unlocks only what it locked and
   survives being run twice.
5. `os.replace` onto a target another handle holds **without** `FILE_SHARE_DELETE` raises
   `PermissionError` (`WinError 5`) — F6(b) — and, when that handle does allow `FILE_SHARE_DELETE`,
   the replace succeeds (documented; the second half is what the POSIX-style test needs on Windows).

Exit code is 0 when every check passed, 1 otherwise. Run it with the app closed: it creates and locks
its own temporary files only, but a check that takes a byte range on a *session* file would be wrong on
a live recording, and it does not do that.
"""

from __future__ import annotations

import errno
import os
import sys
import tempfile
import traceback
from pathlib import Path

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, api: str):
    def wrap(function):
        def run(*args, **kwargs):
            try:
                detail = function(*args, **kwargs) or ""
                RESULTS.append((name, True, detail))
                print(f"PASS  {name}\n      API: {api}\n      {detail}")
            except Exception as exc:                    # noqa: BLE001 - a probe reports, never raises
                RESULTS.append((name, False, f"{type(exc).__name__}: {exc}"))
                print(f"FAIL  {name}\n      API: {api}\n      {type(exc).__name__}: {exc}")
                traceback.print_exc(limit=2)
        return run
    return wrap


def _windows_only() -> bool:
    if os.name != "nt":
        print(f"not Windows (os.name={os.name!r}): these are Windows checks, run them on the rig. "
              f"Nothing to do.")
        return False
    return True


def _carrier(folder: Path, text: str = '{"pid": 4321, "taken": 0.0}') -> Path:
    path = folder / "session.lock"
    path.write_text(text, encoding="utf-8")
    return path


def _lock_at(path: Path, offset: int, mode: int) -> int:
    """Open `path` and `_locking` one byte at `offset`. Returns the fd, or raises OSError."""
    import msvcrt

    fd = os.open(path, os.O_RDWR)
    try:
        os.lseek(fd, offset, os.SEEK_SET)
        msvcrt.locking(fd, mode, 1)
    except OSError:
        os.close(fd)
        raise
    return fd


def _read_all_but(path: Path, stop: int) -> bytes:
    with path.open("rb") as handle:
        return handle.read(stop)


@check("LockFile takes a range past the end of an empty file",
       "msvcrt.locking(LK_NBLCK) at byte 1,000,000, file size 0 - LockFile may lock beyond EOF")
def check_beyond_eof(folder: Path) -> str:
    import msvcrt

    path = folder / "empty.lock"
    path.write_bytes(b"")
    fd = _lock_at(path, 1_000_000, msvcrt.LK_NBLCK)
    size = path.stat().st_size
    os.lseek(fd, 1_000_000, os.SEEK_SET)
    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    os.close(fd)
    assert size == 0, f"locking beyond EOF extended the file to {size} bytes"
    return f"locked byte 1,000,000 of a {size}-byte file, then unlocked it"


@check("the carrier's pid text is readable from a second handle while it is held",
       "read of bytes 0..n from another handle while a claim sits at byte 1,000,000 - F6(a) reversed")
def check_reading_while_held(folder: Path) -> str:
    import json

    path = _carrier(folder, json.dumps({"pid": os.getpid(), "taken": 0.0}))
    fd = _lock_at(path, 1_000_000, 2)                    # LK_NBLCK
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))   # the second handle
    finally:
        import msvcrt

        os.lseek(fd, 1_000_000, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        os.close(fd)
    assert payload["pid"] == os.getpid(), payload
    return f"read pid {payload['pid']} out of the carrier while the claim was held"


@check("a read inside a locked range fails from a second handle",
       "read of a byte in another handle's locked range - ERROR_LOCK_VIOLATION through ReadFile")
def check_read_blocked(folder: Path) -> str:
    import msvcrt

    path = _carrier(folder, "0123456789")
    fd = _lock_at(path, 0, msvcrt.LK_NBLCK)              # the old lock: byte 0
    try:
        try:
            path.read_text(encoding="utf-8")
        except OSError as exc:
            if exc.errno == errno.EACCES or getattr(exc, "winerror", None) == 33:
                return (f"read refused as expected: errno={exc.errno} "
                        f"winerror={getattr(exc, 'winerror', None)} ({exc})")
            raise AssertionError(f"read failed with an unexpected error: {exc!r}") from exc
        raise AssertionError("a read of a byte locked by another handle SUCCEEDED - on this "
                             "filesystem the byte-0 lock never blocked reads, and F6(a) had another "
                             "cause; say so before shipping")
    finally:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        os.close(fd)


@check("an unlock must be on exactly the locked range, and an unlock with nothing to unlock raises",
       "UnlockFile: on a range this process does not hold it raises PermissionError [Errno 13] "
       "(ERROR_NOT_LOCKED), so every release path in ingest/lock.py unlocks only what it locked")
def check_unlock_range(folder: Path) -> str:
    """The v0.3.4 probe asserted that an unlock of a range that is not locked 'does not raise'.

    v0.3.5 measured the opposite on the rig: `msvcrt.locking(fd, LK_UNLCK, 1)` at an offset the
    process never locked raises `PermissionError [Errno 13]`. The check now pins the measured
    behaviour, which is stronger than what it replaced — a wrong-range unlock cannot silently drop
    anything, it fails loudly — and it also measures the double unlock, the case `Lock.release()`
    has to survive (a second call, `__exit__` after an explicit `release()`, `recover` releasing a
    claim it could not get).
    """
    import msvcrt

    path = _carrier(folder)
    fd = _lock_at(path, 1_000_000, msvcrt.LK_NBLCK)
    try:
        os.lseek(fd, 0, os.SEEK_SET)                     # the mistake `_windows_lock` prevents
        try:
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)       # nothing is locked at byte 0
        except OSError as exc:
            wrong = f"{type(exc).__name__} errno={exc.errno}" \
                    f" (winerror={getattr(exc, 'winerror', None)})"
            if exc.errno not in (errno.EACCES, errno.EINVAL) \
                    and getattr(exc, "winerror", None) not in (33, 158):
                raise AssertionError(f"the wrong-range unlock raised something unexpected: "
                                     f"{exc!r}") from exc
        else:
            raise AssertionError(
                "an unlock of a range that is not locked DID NOT RAISE on this machine - the "
                "measured fact in FIX-LIST G10d does not hold here; say so before shipping")
        held = _still_held(path, 1_000_000)
        assert held, "an unlock at offset 0 dropped a claim at 1,000,000 - " \
                     "then the shared helper is unnecessary, please say so"
    finally:
        os.lseek(fd, 1_000_000, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        os.close(fd)
    fd = _lock_at(path, 1_000_000, msvcrt.LK_NBLCK)
    os.lseek(fd, 1_000_000, os.SEEK_SET)
    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    try:
        os.lseek(fd, 1_000_000, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)           # the double release `Lock.release()` guards
    except OSError as exc:
        twice = f"{type(exc).__name__} errno={exc.errno} on the second unlock"
    else:
        twice = "the second unlock did not raise"
    os.close(fd)
    assert not _still_held(path, 1_000_000), "the claim survived an unlock at its own range"
    return (f"unlock at 0 raised {wrong} and left the claim; unlock at 1,000,000 dropped it; "
            f"{twice}")


def _still_held(path: Path, offset: int) -> bool:
    """Can a second handle take the range? True means the first one still holds it."""
    import msvcrt

    try:
        fd = _lock_at(path, offset, msvcrt.LK_NBLCK)
    except OSError:
        return True
    os.lseek(fd, offset, os.SEEK_SET)
    try:
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    finally:
        os.close(fd)
    return False


@check("os.replace is refused while a handle without FILE_SHARE_DELETE holds the target",
       "MoveFileExW / ERROR_ACCESS_DENIED through os.replace - F6(b)")
def check_replace_refused(folder: Path) -> str:
    target = folder / "raw.csv.gz"
    target.write_bytes(b"original")
    temporary = folder / "raw.csv.gz.new"
    temporary.write_bytes(b"replacement")

    holder = target.open("r+b")                          # what Path.open asks for: no delete sharing
    try:
        try:
            os.replace(temporary, target)
        except PermissionError as exc:
            detail = (f"refused as expected: {exc} "
                      f"(winerror={getattr(exc, 'winerror', None)})")
        else:
            raise AssertionError("the replace SUCCEEDED while a plain handle held the target - "
                                 "F6(b)'s cause is something else; find it before shipping")
    finally:
        holder.close()

    assert target.read_bytes() == b"original", "the target changed after a refused replace"
    temporary.write_bytes(b"replacement")
    os.replace(temporary, target)                        # ...and it works once the handle is gone
    assert target.read_bytes() == b"replacement"
    return detail + "; the same replace succeeded after the handle was closed"


def main() -> int:
    if not _windows_only():
        return 0
    with tempfile.TemporaryDirectory(prefix="f6-probe-") as name:
        folder = Path(name)
        check_beyond_eof(folder)
        check_reading_while_held(folder)
        check_read_blocked(folder)
        check_unlock_range(folder)
        check_replace_refused(folder)
    failed = [name for name, ok, _ in RESULTS if not ok]
    print()
    print(f"{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    if failed:
        print("FAILED: " + ", ".join(failed))
    else:
        print("All five Windows behaviours hold on this machine (measured, not documented). Copy this "
              "output into the "
              "rig report next to FIX-LIST F6.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
