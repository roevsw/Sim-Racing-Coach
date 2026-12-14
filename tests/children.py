"""The child processes a test starts — and the census that says none of them outlived the run.

**Why this file exists** (v0.3.34, the `pytest -n auto` work). The suite has always started
real processes: `core.warm.spawn_worker` is `python -m core.warm_worker`, `ingest.facts_worker` is
another, `tests/test_folder_lock.py` starts three repairers at once, `test_no_window.py` measures a
real child's priority, `test_g56_freeze.py` starts hogs. Under one pytest process a leaked child
was a nuisance: it showed up in `ps` after the run and nobody looked.

Under `pytest -n auto` a leaked child is a *fault in another worker's test*, because the four
workers share one machine and one set of files:

* it holds a claim. `core.warm.take_claim` believes a claim is live while the **pid** in the record
  exists (`core.warm.live_claim`), so a leaked sweep keeps a pool busy for up to `CLAIM_STALE_S` —
  the next test that asks for that pool is told "another sweep is already warming this pool" and
  quietly builds nothing;
* it writes. A child inherits `SIMCOACH_STATE_ROOT` (that is why `tests/conftest.py` sets it), and a
  worker that has finished its last test removes that root (`state_root`'s teardown). A survivor is
  then writing into a folder somebody deleted, or into a *later* run's root if a name is reused;
* it burns a core. The driver's machine is 4 cores and `-n auto` means "all of them": one
  `while True` from `test_g56_freeze.py` left behind is 25 % of the machine for the rest of the
  run, and the tests that measure against a real clock (`-m load`) are the ones that suffer.

**How a child is found without a registry.** Every process carries its environment, and `/proc` will
show it to its owner. `tests/conftest.py` puts `SIMCOACH_TEST_TAG=<run>/<worker>|<nodeid>` into this
process's environment before each test, so *any* child a test starts inherits a tag that names the
test — including a grandchild, including a child started by the app rather than by the test, and
including one started through a `Popen` this file never saw. No wrapping of `subprocess.Popen` is
needed, which matters: three test files replace `subprocess.Popen` to prove what the app passes it
(`test_g56_freeze.py`'s `_StubPopen`, `test_no_window.py`'s spawn sites) and one asserts
`isinstance(child, subprocess.Popen)`, so a wrapper class would be a load-bearing change to tests
that are about something else.

**What is not covered, and says so.** A child started with a *replaced* environment (a test passes
`env=` built from scratch) loses the tag and is invisible here — `test_no_window.py` builds such an
environment on purpose (`Popen(env=...)` replaces it, and that is the fact under test). `spawn()`
below plants the tag in the environment it hands the child, so a test that uses it is covered even
then; the census never claims more than it can see. On a machine with no `/proc` (Windows) the
census answers `{}` and the guard is inert — the Windows half is a Windows run's, as everywhere else.

**`<run>` is not a decoration** (`RUN` below): `/proc/<pid>/environ` is the environment a process was
*exec'd* with, so an xdist worker still shows the tag its controller planted, and a census that
matched on `<worker>|<nodeid>` alone would call every worker of the run a child of the controller. The
first version of this file did, and a nested pytest session inside a test killed both xdist workers of
its own run. A per-process run id is what tells "a child of mine" from "a process that inherited my
parent's environment".

**What it costs.** One `/proc` walk per *test session* (`tests/conftest.py`'s `no_child_outlives_…`
fixture), plus one `/proc` walk per test only when a run is asked for the price by
`tests/test_no_orphans.py`. Measured on Linux (47 processes, 2026-12-09): **1.8 ms** a walk.
"""

from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Any, Mapping, Sequence

__all__ = ["TAG", "RUN", "available", "worker", "prefix", "plant", "current", "census", "describe",
           "reap", "kill", "spawn", "report", "finish", "alive", "PROC"]

#: The variable every child inherits: `<run>/<worker>|<nodeid>`, e.g.
#: `8123-ab12cd34/gw2|tests/test_crash.py::test_x`.
TAG = "SIMCOACH_TEST_TAG"

#: **This pytest process's own name in that tag** — `pid` + a random suffix, made when this process
#: imports this module. It is not inherited, and that is the whole point of it:
#: `/proc/<pid>/environ` is the environment a process was **exec'd** with, not what it has now
#: (POSIX `setenv` writes elsewhere; the `/proc` file is the copy on the initial stack). So an xdist
#: *worker* still shows the environment of the controller that spawned it — including whatever tag
#: the controller planted — and a census that matched on `<worker>|<nodeid>` alone would find the
#: controller's tag on every worker of the run. Measured here, 2026-12-09, the hard way: a nested
#: pytest session (a test that runs pytest) censused `main|` — the controller's tag — and killed
#: both xdist workers of its own run, which xdist reported as `node down: Not properly terminated`.
#: A per-process run id makes "a child of this process" and "a process that inherited my parent's
#: environment" two different things, which is what the census has to be able to tell apart.
RUN = f"{os.getpid()}-{os.urandom(4).hex()}"

PROC = Path("/proc")

#: How long a survivor is given to finish on its own before it is killed. A child that was told to
#: stop and is on its way out is not a leak, and the difference matters: `test_g56_freeze.py`
#: starts a stand-in recorder that exits on its own 0.3 s after its watchdog fires.
GRACE_S = 2.0


def available() -> bool:
    """Can this machine answer "what is that process's environment?" — `/proc` on POSIX, not on nt."""
    try:
        return PROC.is_dir() and (PROC / str(os.getpid()) / "environ").is_file()
    except OSError:                                   # pragma: no cover - a machine this odd
        return False


def worker() -> str:
    """Which pytest process this is: `gw0`, `gw1`… under `-n auto`, `main` for a plain run.

    `PYTEST_XDIST_WORKER` is set by xdist in each worker and in nobody else, which is exactly the
    fact `tests/conftest.py` needs to keep one worker's census apart from another's.
    """
    return os.environ.get("PYTEST_XDIST_WORKER") or "main"


def prefix(nodeid: str | None = None) -> str:
    """The tag prefix that names a child of **this process**: this run, this worker, this test.

    `prefix()` is "anything this worker started", `prefix(nodeid)` is "anything this test started".
    """
    return f"{RUN}/{worker()}|" + (nodeid or "")


def current() -> str | None:
    """The tag this process carries (what its children will inherit), if any."""
    return os.environ.get(TAG)


def plant(value: str) -> str | None:
    """Tag this process — `value` is a nodeid or `<session>`; answer the tag it had before.

    Every child started from here on inherits `prefix(value)`, which names this run, this worker and
    (for a test) the test itself.
    """
    previous = os.environ.get(TAG)
    os.environ[TAG] = f"{prefix()}{value}"
    return previous


def _fields(pid: int) -> tuple[dict[str, str], str]:
    """One process's environment and command line, as `/proc` tells them to their owner."""
    environment: dict[str, str] = {}
    try:
        blob = (PROC / str(pid) / "environ").read_bytes()
    except OSError:                                   # gone, or not ours to read
        return {}, ""
    for field in blob.split(b"\0"):
        if not field:
            continue
        name, _, value = field.partition(b"=")
        environment[name.decode("utf-8", "replace")] = value.decode("utf-8", "replace")
    try:
        raw = (PROC / str(pid) / "cmdline").read_bytes()
    except OSError:
        raw = b""
    return environment, raw.replace(b"\0", b" ").decode("utf-8", "replace").strip()


def census(prefix: str) -> dict[int, tuple[str, str]]:
    """`pid -> (tag, command line)` for every live process whose tag starts with `prefix`.

    This process is never in the answer, and neither is a zombie: a child that has ended but not
    been reaped still has a `/proc` entry, and telling that apart from a live one is `poll()`'s job,
    not a screenshot's — `stat`'s third field is `Z` for exactly that case.

    `prefix` is what `prefix()`/`prefix(nodeid)` answers: this run, this worker, this test. The run
    id is what keeps a process that merely inherited its parent's environment (`/proc` still shows
    the environment a process was exec'd with) out of the answer — the trap that cost two workers
    their run before `RUN` existed.
    """
    mine, found = os.getpid(), {}
    if not available():
        return found
    for entry in os.scandir(PROC):
        name = entry.name
        if not name.isdigit():
            continue
        pid = int(name)
        if pid == mine:
            continue
        try:                                          # a zombie is not a live child
            stat = (PROC / name / "stat").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        tail = stat.rpartition(")")[2].split()
        if tail and tail[0] in ("Z", "X"):
            continue
        environment, cmdline = _fields(pid)
        tag = environment.get(TAG)
        if tag and tag.startswith(prefix):
            found[pid] = (tag, cmdline)
    return found


def describe(pid: int, tag: str, cmdline: str) -> str:
    """One survivor, in the sentence a person can act on: who it is and which test started it."""
    origin = tag.split("|", 1)[1] if "|" in tag else tag
    command = cmdline or "(no command line: between fork and exec, or gone)"
    if len(command) > 160:
        command = command[:157] + "…"
    return f"pid {pid} started by {origin}: {command}"


def report(prefix: str, survivors: Mapping[int, tuple[str, str]] | None = None) -> str:
    """The paragraphs a leaked child is worth: what survives, which test started it, why it matters."""
    found = census(prefix) if survivors is None else dict(survivors)
    if not found:
        return ""
    lines = [
        "",
        "=" * 96,
        "A CHILD PROCESS OUTLIVED THE TESTS THAT STARTED IT — this is a parallel-safety fault.",
        "=" * 96,
        f"Found {len(found)} process(es) still running with the tag `{TAG}` of this pytest process:",
        "",
    ]
    lines += ["  " + describe(pid, tag, cmdline) for pid, (tag, cmdline) in sorted(found.items())]
    lines += [
        "",
        "Under `pytest -n auto` this is not one test's mess: the child holds a claim its pid keeps",
        "alive (`core.warm.live_claim`), writes into a state root its test has already removed, and",
        "takes a core from every other worker. The fix is one of:",
        "",
        "  * the test's own teardown (`child.wait()`, or a `finally:` that kills it) — the usual one;",
        "  * `tests.children.spawn(...)`, which puts the child in its own process group and plants the",
        "    tag even when the test passes its own `env=`;",
        "  * a module/session fixture that stops what it started when its scope ends.",
        "",
        "They have been killed now (so this run can finish), and every one of them is named above.",
        "",
    ]
    return "\n".join(lines)


def kill(pid: int) -> bool:
    """Kill one process and its process group, unless that group is ours. `True` if it was ours to kill."""
    try:
        group = os.getpgid(pid)
    except OSError:
        return False
    ours = os.getpgid(0)
    try:
        if group != ours:                             # a child in its own group: take the group
            os.killpg(group, signal.SIGKILL)
        else:                                         # never `killpg` our own group: that is us
            os.kill(pid, signal.SIGKILL)
        return True
    except OSError:
        return False


def reap(prefix: str, *, grace_s: float = GRACE_S) -> dict[int, tuple[str, str]]:
    """Wait `grace_s` for this worker's (or test's) children to go, kill the rest, answer the dead.

    The answer is what was still running **when the grace ran out** — empty is the good case. A
    process that was on its way out and finished inside the grace is not reported: under `-n auto`
    a false positive costs a whole run, and a child that exits 1.9 s after its test is not the
    defect this file is about.
    """
    deadline = time.monotonic() + max(0.0, grace_s)
    survivors = census(prefix)
    while survivors and time.monotonic() < deadline:
        time.sleep(0.02)
        survivors = census(prefix)
    if not survivors:
        return {}
    for pid in survivors:
        kill(pid)
    #: They are SIGKILLed, so a short wait is all a kernel needs to take the entries away; the
    #: answer stays the list found *before* the kill, because that is what a person must fix.
    killed = dict(survivors)
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and census(prefix):
        time.sleep(0.02)
    return killed


def spawn(argv: Sequence[str | os.PathLike[str]], **kwargs: Any) -> subprocess.Popen:
    """`subprocess.Popen`, in a process group of its own, carrying this test's tag.

    The group is what makes the kill above complete: a child that starts its own children (a shell,
    `python -m core.warm_worker` under a wrapper, the repairer script `test_folder_lock.py` writes)
    is one `killpg` away, and nothing a test starts can be signalled by a `killpg` that reaches the
    pytest process itself.

    The tag is planted in whatever environment the child is given — including a replaced one, unless
    the caller planted a tag of its own — so a child started here is always censused.
    """
    environment = dict(kwargs.pop("env", None) or os.environ)
    tag = current()
    if tag:
        #: `setdefault`, not `[]=`: a test that deliberately tags its child for *another* test (the
        #: negative control in `tests/test_no_orphans.py`) must keep the tag it asked for.
        environment.setdefault(TAG, tag)
    #: **POSIX only, on purpose**: a session of its own is what makes `killpg` complete here. On
    #: Windows this is a plain `Popen` with no `creationflags` — the census is inert there (no
    #: `/proc`), a new process *group* does not create a console but the venv redirector's handling of
    #: flags is exactly the trap `tests/test_no_window.py` records, and a Windows half that nobody ran
    #: is not claimed (`tests/test_no_window.py`'s table has this file's verdict and says so).
    flags: dict[str, Any] = {} if os.name == "nt" else {"start_new_session": True}
    return subprocess.Popen(list(argv), env=environment, **flags, **kwargs)


def finish(prefix_value: str | None = None) -> str:
    """The end-of-session check, as one call: `""` when nothing survived, else the failure text.

    Called by `tests/conftest.py`'s `no_child_outlives_the_session` (once per worker) and by
    `tests/test_no_orphans.py`'s nested run, so the mechanism a test proves is the mechanism the
    suite runs — not a copy of it.
    """
    prefix_value = prefix() if prefix_value is None else prefix_value
    if not available():
        return ""
    if not census(prefix_value):
        return ""
    survived = reap(prefix_value)
    return report(prefix_value, survived)


def alive(pid: int) -> bool:
    """Is that pid a running (not zombie) process? The check a test uses after a guard's kill."""
    try:
        stat = (PROC / str(int(pid)) / "stat").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    tail = stat.rpartition(")")[2].split()
    return bool(tail) and tail[0] not in ("Z", "X")


def measured_census_cost(samples: int = 20) -> float:
    """Seconds per `/proc` walk on this machine — the number `tests/test_no_orphans.py` prints.

    A guard that costs a second per test would be worse than the leak it catches, so the price is
    measured and printed rather than assumed.
    """
    start = time.perf_counter()
    for _ in range(max(1, samples)):
        census("<nobody>|")
    return (time.perf_counter() - start) / max(1, samples)
