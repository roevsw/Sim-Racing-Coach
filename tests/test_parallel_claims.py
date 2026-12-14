"""One claim per worker: two sweeps at once must not steal each other's pool (the `-n auto` work).

**The mechanism.** `core.warm.take_claim` creates one file per pool with `O_CREAT | O_EXCL`
(`core/warm.py`), and `core/warm_worker` is the sweep `core.serve`'s start-up spawns. `live_claim`
believes a claim while the **pid** in it exists and its heartbeat is younger than `CLAIM_STALE_S`
(300 s). That is the whole of the exclusion: it is per *claim file*, not per machine, and the claim
file is `claim_directory()/sha1(pool)` — `claim_directory()` being `core.state.cache_directory("warm")`,
i.e. under `SIMCOACH_STATE_ROOT`.

So the parallel-safety argument is one sentence long, and these tests are it: **each `pytest -n auto`
worker has its own state root, so each has its own claim directory, so no two workers can ever name
the same claim file** — the pool is the same folder and the hash is the same string, but the directory
above it is not. What would break it is one shared state root: then the sweep of worker 0 blocks the
sweep of worker 1, and the loser does not fail — it prints one line, exits 0 and builds **nothing**,
which is the shape of a green run with half the answers missing.

**What is proved, in the order the claim is taken.** A claim in one directory is invisible in another
at the API level (no processes, 10 ms); a real `python -m core.warm_worker` refuses a pool whose claim
is held by *this process* and names its pid (the deterministic half — no race is relied on, so the
test cannot flake); and a second real worker with its own state root warms the same pool *at the same
time*, leaving the first worker's claim exactly as it was. Both children are started before either is
read, so the two sweeps really do overlap.

`ingest`'s folder lock (`session.lock`) needs no such argument and gets a test saying why: it lives
**inside** the session folder (`ingest.lock.lock_path`), so two workers' folders cannot share it, and
the kernel drops it when its holder dies (`flock`), so there is no claim a dead worker can leave
behind. Every lock test in `tests/test_folder_lock.py` builds its folder under `tmp_path`, which is
already per worker.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import children
from core import warm
from ingest.lock import LOCK_NAME, lock_path, try_acquire
from ingest.synthetic import SyntheticTrack, write_session

REPO = Path(__file__).resolve().parent.parent


def _pool(base: Path, drives: int = 1, laps: int = 2) -> Path:
    """A `sessions` folder of small finished drives — the pool a claim is about."""
    pool = base / "pool"
    pool.mkdir(parents=True, exist_ok=True)
    for index in range(drives):
        track = SyntheticTrack(f"Claim Ring {index:02d}", "GP", 1_400.0, index + 1, corners=8,
                               corner_radius_m=25.0)
        write_session(pool, track, laps=laps, hz=20.0)
    return pool


def _claims(root: Path) -> list[Path]:
    """The claim files under one state root — `core.state.cache_directory("warm")` and nothing else."""
    directory = root / ".cache" / "warm"
    return sorted(path for path in directory.glob("*.json")
                  if not path.name.endswith(".priority.json")) if directory.is_dir() else []


def _sweep(folder: Path, root: Path, *args: str) -> subprocess.Popen:
    """A real `python -m core.warm_worker` over one drive of a pool, keeping its stores under `root`.

    The argument is a **session folder**, and the worker's pool is its parent
    (`core.warm._pool_of`) — which is why the claim this test defends is taken on that parent and not
    on the folder itself. A worker handed the pool folder instead would take its claim on the pool's
    own parent and prove nothing.

    `--no-ideals --no-reports --no-pages` keeps the sweep to the two answers that make it a sweep
    (the pool's summaries and each lap's facts): the test is about the claim, and a page record and an
    ideal lap cost ten seconds a drive on this machine for no extra proof. The child is started
    through `tests/children.py`, so it carries this test's tag and is put in its own process group —
    the guard at the end of the session and this test both rely on that.
    """
    environment = {**os.environ, "SIMCOACH_STATE_ROOT": str(root)}
    environment.pop("SIMCOACH_WARM", None)             # the sweep is on: the default
    return children.spawn([sys.executable, "-m", "core.warm_worker", *args, str(folder)],
                          cwd=str(REPO), env=environment, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")


def _wait_for(predicate, timeout: float, interval: float = 0.02):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        answer = predicate()
        if answer:
            return answer
        time.sleep(interval)
    return None


def test_a_claim_in_one_state_root_is_invisible_in_another(tmp_path) -> None:
    """The API-level statement, without a process: same pool, two claim directories, two claims.

    This is the fact the whole argument rests on, and it is worth its own test because it is the one
    that can be broken by a change nobody would notice — a claim directory moved back to a module
    constant, or `claim_path` keyed on something the state root does not reach.
    """
    pool = _pool(tmp_path)
    one, two = tmp_path / "state-one" / ".cache" / "warm", tmp_path / "state-two" / ".cache" / "warm"
    assert one != two
    previous = warm.claim_directory()
    held = other = None
    try:
        warm.set_claim_directory(one)
        held = warm.take_claim(pool)
        assert held is not None, "the first worker did not get its own pool"
        assert held.path.parent == one and warm.live_claim(pool) is not None
        warm.set_claim_directory(two)                  # … what a second worker's root does
        assert warm.live_claim(pool) is None, (
            "a second worker's root saw the first worker's claim: the claim directory is not per root")
        other = warm.take_claim(pool)
        assert other is not None, "the second worker was refused a pool only it can see"
        assert other.path.parent == two
        warm.set_claim_directory(one)
        assert warm.live_claim(pool)["pid"] == os.getpid(), (
            "the first worker's own claim was changed by the second worker taking its own")
    finally:
        for claim in (held, other):
            if claim is not None:
                claim.release()
        warm.set_claim_directory(previous)
    assert not one.exists() or not list(one.glob("*.json")), "a released claim left a file behind"
    assert not two.exists() or not list(two.glob("*.json")), "a released claim left a file behind"


def test_two_sweeps_at_once_never_steal_each_other_s_claim(tmp_path) -> None:
    """The proof in processes: one pool, a live claim held here, and two real sweeps started at once.

    * the sweep whose state root is the one this process is holding a claim in **refuses the pool and
      says whose it is** — and refuses it because the claim is live (this process's pid is, by
      definition, a running process), not because a file happened to be left over;
    * the sweep of a second worker — its own `SIMCOACH_STATE_ROOT`, exactly as `pytest -n auto` gives
      every worker — **warms the same pool while that claim is live**, which is the assertion the
      release needs. If the claim directory were one per session, this child would exit 0 having built
      nothing, and the run would be green with half the answers missing;
    * and the first claim is still *this process's* when it is over: nobody stole it.
    """
    pool = _pool(tmp_path)
    shared, own = tmp_path / "state-shared", tmp_path / "state-worker-2"
    previous = warm.claim_directory()
    warm.set_claim_directory(shared / ".cache" / "warm")
    held = warm.take_claim(pool)
    assert held is not None, "this process could not take the pool it is about to defend"
    assert _wait_for(lambda: _claims(shared), timeout=10.0), "the claim file was not written"
    first = second = None
    try:
        #: Both children are started **before** either is read, so the two sweeps overlap.
        drive = next(path for path in sorted(pool.iterdir()) if path.is_dir())
        refuses = _sweep(drive, shared)
        warms = _sweep(drive, own)
        first, second = refuses, warms
        #: Its claim is written before its first answer and released when it exits, so it has to be
        #: looked at now, while the worker is running — not after `communicate()` returns.
        taken = _wait_for(lambda: _claims(own), timeout=300.0)
        refused_out, refused_err = refuses.communicate(timeout=600)
        warmed_out, warmed_err = warms.communicate(timeout=600)

        assert refuses.returncode == 0, refused_err
        assert "another sweep is already warming this pool" in refused_err, (
            f"the sweep of the state root whose claim is live did not refuse the pool:\n"
            f"{refused_out}{refused_err}")
        assert f"pid {os.getpid()}" in refused_err, (
            f"the refusal does not name the pid holding the claim:\n{refused_err}")
        assert "warmed" not in refused_out, (
            f"the refusing sweep did work anyway:\n{refused_out}")

        assert warms.returncode == 0, warmed_err
        assert "another sweep is already warming this pool" not in warmed_err, (
            f"a second worker was turned away from a pool only its own state root can see:\n"
            f"{warmed_err}")
        assert "warmed 1 folder(s)" in warmed_out, (
            f"the second worker did not sweep the pool:\n{warmed_out}{warmed_err}")
        assert taken, "the second worker never wrote a claim of its own"
        #: The name is the same hash of the same pool — it is the *directory* the state root puts it
        #: in that differs. That is the whole mechanism, in two paths.
        assert taken[0].name == held.path.name, (
            f"the two claims are for different pools: {taken[0].name} against {held.path.name}")
        assert taken[0].parent != held.path.parent, (
            "both workers used one claim directory: the name is the pool, so they would collide")

        assert warm.live_claim(pool) is not None, "the live claim was taken away while it was held"
        assert warm.live_claim(pool)["pid"] == os.getpid(), (
            f"the live claim now names pid {warm.live_claim(pool)['pid']}, not this process")
    finally:
        for child in (first, second):
            if child is not None and child.poll() is None:      # a failure above must not leak one
                child.kill()
                child.wait(timeout=60)
        held.release()
        warm.set_claim_directory(previous)
    assert not _claims(own), "the second worker's claim outlived it: a released claim leaves no file"
    assert not _claims(shared), "the released claim left a file behind"


def test_a_folder_lock_is_inside_the_folder_so_workers_cannot_share_it(tmp_path) -> None:
    """`ingest`'s half: `session.lock` lives in the session folder, and `flock` dies with its owner.

    Two workers cannot collide on it without sharing a *drive folder*, which is the isolation guard's
    subject and not a lock's: every lock test builds its folder under `tmp_path` (`pytest` gives each
    worker its own), and `ingest.lock.try_acquire` is `O_CREAT|O_EXCL` + `flock(LOCK_EX|LOCK_NB)`, so
    the kernel drops the lock when the holder exits. The second half is what makes a *killed* worker
    safe: there is no claim left for a `CLAIM_STALE_S`-style timeout to expire.
    """
    pool = _pool(tmp_path, drives=2)
    one, two = sorted(path for path in pool.iterdir() if path.is_dir())[:2]
    assert one != two
    assert lock_path(one) == one / LOCK_NAME and lock_path(two) == two / LOCK_NAME
    assert lock_path(one) != lock_path(two)
    first, second = try_acquire(one), try_acquire(two)
    try:
        assert first.held and second.held, (
            f"a lock in one session folder blocked another folder: {first.note!r} {second.note!r}")
        assert try_acquire(one).held is False, (
            "two repairers were given the same session folder: the lock is not exclusive")
    finally:
        first.release()
        second.release()
    assert not lock_path(one).exists() and not lock_path(two).exists()
