"""No child process outlives the test that started it (the `pytest -n auto` work).

**The fault this is about.** The suite starts real processes — `core.warm.spawn_worker` runs
`python -m core.warm_worker`, `tests/test_folder_lock.py` starts three repairers at once,
`test_no_window.py` measures a real child's priority class, `test_g56_freeze.py` starts hogs. In
one pytest process a child left running is untidy. Under `pytest -n auto` it is a fault in *other*
workers' tests: four workers share four cores, and a survivor

* holds a claim — `core.warm.live_claim` believes a claim whose **pid** exists, so a leaked sweep
  keeps its pool busy for up to `CLAIM_STALE_S` (300 s) while the tests that ask for that pool are
  quietly told "another sweep is already warming this pool" and build nothing;
* writes into a state root its test has already removed (`tests/conftest.py`'s `state_root`
  teardown), or into the next run's root;
* takes a quarter of the machine from every test still to run — and the tests that measure against a
  real clock are the ones that notice.

**What is proved here, in order.** The census a `/proc` walk answers is cheap enough to run at the
end of a worker (1.8 ms measured on the development machine); it finds a child *and its grandchildren* because they
inherit the tag; it does **not** find a process tagged for another test, so a survivor is
attributable; it does not count a process that has ended; and the guard really fails a session that
leaks — proved by running a nested pytest session whose one test deliberately leaves a `sleep`
behind, and reading the failure it gets.

The two-process sweep tests — a second worker on the same state root leaves the pool alone, and two
workers with their own state roots both warm it — are `tests/test_parallel_claims.py`.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

import children

TESTS = Path(__file__).resolve().parent
REPO = TESTS.parent


def _wait_for(predicate, timeout: float, interval: float = 0.02):
    """Poll `predicate` until it answers something true, or fail the test with the timeout in it."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        answer = predicate()
        if answer:
            return answer
        time.sleep(interval)
    return None


def test_the_census_is_cheap_enough_to_run_at_the_end_of_every_worker() -> None:
    """A guard that costs a second a test would be worse than the leak. Measured, and printed."""
    if not children.available():
        pytest.skip("no `/proc` on this machine: the census is inert here (the rig's Windows run)")
    cost = children.measured_census_cost(samples=20)
    processes = sum(1 for entry in os.scandir("/proc") if entry.name.isdigit())
    print(f"\n/proc walk: {cost * 1000:.2f} ms over {processes} processes "
          f"(the guard runs once per worker, not once per test)")
    assert cost < 0.050, f"one /proc walk costs {cost * 1000:.0f} ms: too much for a per-test guard"


def test_the_census_finds_a_child_and_the_grandchild_it_started(tmp_path) -> None:
    """A shell that starts a `sleep`: both carry this test's tag, so both are this test's children.

    The point is the grandchild. A wrapper around `subprocess.Popen` sees the shell and not the
    `sleep`; the tag is inherited, so the census sees the pair — and that is what makes the kill
    complete, because a leaked wrapper's own child is exactly the process that keeps a claim alive.
    """
    if not children.available():
        pytest.skip("no `/proc` on this machine: the census is inert here (the rig's Windows run)")
    mine = children.prefix("tests/test_no_orphans.py::test_the_census_finds_a_child_and_the_grandchild_it_started")
    shell = children.spawn(["/bin/sh", "-c", "sleep 60 & wait"], cwd=str(tmp_path),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        found = _wait_for(lambda: children.census(mine) if len(children.census(mine)) >= 2 else None,
                          timeout=30.0)
        assert found, (f"the shell ({shell.pid}) and the sleep it started were not both in the "
                       f"census: {children.census(mine)}")
        assert set(found) >= {shell.pid}, found
        for pid, (tag, cmdline) in found.items():
            assert tag == mine, f"pid {pid} carries {tag!r}, not this test's tag"
            assert children.describe(pid, tag, cmdline).startswith(f"pid {pid} started by ")
        killed = children.reap(mine, grace_s=0.0)
        assert shell.pid in killed, (f"the shell was not reaped: {killed}")
        assert len(killed) >= 2, f"the grandchild outlived the kill: {killed}"
        assert children.census(mine) == {}, children.census(mine)
    finally:
        children.reap(mine, grace_s=0.0)


def test_a_child_tagged_for_another_test_is_not_this_test_s(tmp_path) -> None:
    """The negative control: the census is filtered by tag, not a list of every process on the box.

    Without this, a guard that reported a neighbour's server as this worker's leak would fail a run
    that wrote nothing — the same shape of false positive the isolation guard had to be taught about
    (v0.3.32: a prefix that never matches).
    """
    if not children.available():
        pytest.skip("no `/proc` on this machine: the census is inert here (the rig's Windows run)")
    elsewhere = "gw-neighbour|tests/test_elsewhere.py::test_somebody_else_s_child"
    child = children.spawn([sys.executable, "-c", "import time; time.sleep(60)"],
                           cwd=str(tmp_path), env={**os.environ, children.TAG: elsewhere},
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    mine = children.prefix("tests/test_no_orphans.py::test_a_child_tagged_for_another_test_is_not_this_test_s")
    try:
        found = _wait_for(lambda: children.census(elsewhere), timeout=30.0)
        assert found and child.pid in found, f"the child was not censused under its own tag: {found}"
        assert child.pid not in children.census(mine), (
            "another test's child was counted as this test's: the census is not filtered by tag")
        assert "test_somebody_else_s_child" in children.report(elsewhere), (
            "the report does not name the test that started the child")
    finally:
        children.reap(elsewhere, grace_s=0.0)


def test_a_process_that_has_already_ended_is_not_a_survivor(tmp_path) -> None:
    """A finished child is not a leak — including the zombie `/proc` still lists until it is reaped.

    The suite's own `test_no_window.py` proves why this distinction is load-bearing on the app's
    side (a killed pid answers `OpenProcess` while a handle is open on Windows, and is a zombie on
    Linux). Here it decides whether a *guard* fires: a `Z` entry read as a survivor would fail a run
    for a child that did what it was told.
    """
    if not children.available():
        pytest.skip("no `/proc` on this machine: the census is inert here (the rig's Windows run)")
    mine = children.prefix("tests/test_no_orphans.py::test_a_process_that_has_already_ended_is_not_a_survivor")
    child = children.spawn([sys.executable, "-c", "pass"], cwd=str(tmp_path),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert child.wait(timeout=60) == 0
    #: Not reaped yet from `/proc`'s point of view if this is slow, which is the case worth covering.
    assert child.pid not in children.census(mine), (
        f"a child that exited ({child.pid}) was reported as a survivor")


#: A conftest for the nested session: the *same* two calls `tests/conftest.py` makes, loaded from
#: this app folder so a change to the mechanism is a change this test sees.
_NESTED_CONFTEST = '''\
import sys

sys.path.insert(0, {tests!r})

import pytest

import children


def pytest_runtest_setup(item):
    children.plant(item.nodeid)


@pytest.fixture(scope="session", autouse=True)
def no_child_outlives_the_session():
    yield
    message = children.finish()
    if message:
        pytest.fail(message, pytrace=False)
'''

#: One test that does what a careless one does: start a long child and never wait for it.
_NESTED_LEAK = '''\
import sys

import children


def test_leaks_a_child() -> None:
    children.spawn([sys.executable, "-c", "import time; time.sleep(120)"])
    assert True
'''


def test_the_guard_fails_a_session_that_leaks_a_child(tmp_path) -> None:
    """The proof that the guard is not decoration: a nested pytest run leaves a child, and fails.

    A nested session rather than a monkeypatched fixture, because the half worth proving is the
    wiring — a `pytest_runtest_setup` that tags, a session-scoped autouse fixture that censuses after
    every scope has been torn down, and a failure that names the test. All three are the real ones:
    the nested conftest calls `children.plant`/`children.finish`, the functions `tests/conftest.py`
    calls, and only the two-hook file is written here.
    """
    if not children.available():
        pytest.skip("no `/proc` on this machine: the census is inert here (the rig's Windows run)")
    root = tmp_path / "nested"
    root.mkdir()
    (root / "conftest.py").write_text(_NESTED_CONFTEST.format(tests=str(TESTS)), encoding="utf-8")
    (root / "test_leak.py").write_text(_NESTED_LEAK, encoding="utf-8")
    environment = {**os.environ, "PYTHONPATH": str(TESTS), "PYTEST_ADDOPTS": ""}
    #: The nested session must be a session of its own: a worker's own name would make its children
    #: look like this worker's, and this worker's guard would then reap them first.
    environment.pop("PYTEST_XDIST_WORKER", None)
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(root)],
                          cwd=str(REPO), env=environment, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=600,
                          stdin=subprocess.DEVNULL)
    output = done.stdout + done.stderr
    assert done.returncode != 0, f"the nested session passed with a leaked child:\n{output}"
    assert "A CHILD PROCESS OUTLIVED THE TESTS THAT STARTED IT" in output, output
    assert "test_leaks_a_child" in output, f"the failure does not name the leaking test:\n{output}"
    assert "time.sleep(120)" in output, f"the failure does not name the process:\n{output}"
    #: …and the guard's kill is a kill: the process it named in the failure is gone when it returns.
    #: The pid is read out of *its own* report rather than asked for again, because the nested session
    #: has a run id of its own (`children.RUN`) that this process cannot name — that separation is
    #: what stops a nested session from censusing (and killing) its parent's processes.
    survivors = re.findall(r"pid (\d+) started by ", output)
    assert survivors, f"the failure names no pid, so the kill cannot be checked:\n{output}"
    assert not [pid for pid in survivors if children.alive(int(pid))], (
        f"a process the guard reported ({survivors}) is still running")
