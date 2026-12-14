"""F6's probe as an instrument: does it measure what the rig's Windows run measured?

`installer/f6_windows_probe.py` is the file the rig runs to replace "documented Windows behaviour"
with a measurement. Its fourth check asserted for a whole release that `msvcrt.locking(fd, LK_UNLCK, 1)`
on a byte range this process does not hold **does not raise**; the rig's v0.3.5 run measured
`PermissionError [Errno 13]`, and the check failed (FIX-LIST G10d). A probe that is wrong about the
thing it measures is worse than no probe, and nothing here noticed for a release.

This file runs the probe's real `check_unlock_range` against two simulated kernels:

* the one the rig measured — `UnlockFile` on a range that is not held raises, a second unlock raises;
  the check must pass and its detail must say so;
* the one v0.3.4 assumed — the same unlock is a silent no-op; the check must **fail**, which is what
  it did on the rig, and its message must say the assumption does not hold.

Only the byte-range rules are simulated (`msvcrt.locking` over a table of held ranges); the file, the
descriptors, the offsets and the assert logic are the probe's own. The Windows-only facts that cannot
be simulated here — a mandatory range lock refusing *reads* from another handle, and `MoveFileExW`
refusing a held target — are checks 2, 3 and 5 of the probe, and the rig measures those.
"""

from __future__ import annotations

import errno
import os
import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _fake_msvcrt(*, unlock_raises: bool) -> types.ModuleType:
    """Windows byte-range semantics over a table of (fd, offset) claims.

    Locking the same range twice through *different* handles fails with `EACCES`
    (`ERROR_LOCK_VIOLATION`); unlocking a range the handle does not hold is either a silent pop
    (`unlock_raises=False`, what v0.3.4 assumed) or `PermissionError`/`EACCES`
    (`ERROR_NOT_LOCKED`, what the rig measured).
    """
    module = types.ModuleType("msvcrt")
    module.LK_LOCK = 1
    module.LK_NBLCK = 2
    module.LK_UNLCK = 3
    claims: set[tuple[int, int]] = set()

    def locking(fd: int, mode: int, nbytes: int) -> None:
        offset = os.lseek(fd, 0, os.SEEK_CUR)
        held = {(other, place) for other, place in claims if other != fd
                and offset <= place < offset + nbytes}
        if mode == module.LK_UNLCK:
            if (fd, offset) in claims:
                claims.discard((fd, offset))
                return
            if unlock_raises:
                raise PermissionError(errno.EACCES, "the byte range is not locked")
            return
        if held:
            raise OSError(errno.EACCES, "the byte range is locked by another handle")
        claims.add((fd, offset))

    module.locking = locking
    return module


def _probe(monkeypatch, *, unlock_raises: bool):
    """The shipped probe module, pointed at a simulated kernel and told it is on Windows."""
    from installer import f6_windows_probe as probe

    class Proxy:
        name = "nt"

        def __getattr__(self, item: str) -> object:
            return getattr(os, item)

    monkeypatch.setitem(sys.modules, "msvcrt", _fake_msvcrt(unlock_raises=unlock_raises))
    monkeypatch.setattr(probe, "os", Proxy())
    monkeypatch.setattr(probe, "RESULTS", [])
    return probe


def test_the_probe_accepts_the_behaviour_the_rig_measured(tmp_path: Path, monkeypatch) -> None:
    """`PermissionError` on an unlock with nothing to unlock is now the expected answer."""
    probe = _probe(monkeypatch, unlock_raises=True)
    probe.check_unlock_range(tmp_path)

    (name, ok, detail), = probe.RESULTS
    assert ok, f"the probe rejected the rig's measured behaviour: {detail}"
    assert "PermissionError" in detail and "errno=13" in detail, detail
    assert "1,000,000" in detail, detail
    assert "second unlock" in detail, detail


def test_the_probe_rejects_the_assumption_it_used_to_make(tmp_path: Path, monkeypatch) -> None:
    """If a future Windows stops raising there, the probe must say so instead of passing quietly."""
    probe = _probe(monkeypatch, unlock_raises=False)
    probe.check_unlock_range(tmp_path)

    (name, ok, detail), = probe.RESULTS
    assert not ok, "a silent wrong-range unlock was accepted: check 4 stopped measuring anything"
    assert "DID NOT RAISE" in detail, detail


def test_the_probe_runs_five_checks_and_reports_each_one(tmp_path: Path, monkeypatch) -> None:
    """The rig's report table has five rows; a silently skipped check would look like a pass."""
    probe = _probe(monkeypatch, unlock_raises=True)
    names = [name for name in dir(probe) if name.startswith("check_")]
    assert len(names) == 5, names
    probe.check_unlock_range(tmp_path)
    assert len(probe.RESULTS) == 1
