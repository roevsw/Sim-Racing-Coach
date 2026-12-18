"""A test run's own root for everything the app keeps between runs — and the guard that proves it.

**The rig's finding** (the v0.3.30 rig check of 2026-12-07, step 9): during pytest
`D:\\sim-coach\\.cache\\warm\\page.json` held pytest's own pid (21448) with a real drive's folder in it,
and *"five old drive folders' change time became 03:53 though no file inside them changed"*.

**Measured here** with a `sys.addaudithook` recorder over the 31 test modules that use a real drive
*and* call a writer (the app folder's own copies under `.scratch/`, the same bytes the rig keeps in
`sessions/`): 4,578 writes into `<repo>/.cache/facts`, 603 into `.cache/verdicts`, 450 into
`.cache/warm`, 132 into `.cache/ideal`, 12 into `.cache/ideal-chunk`, and — the drive folders' change
times — a `.colz` store **rebuilt beside a real drive's text lap** by ten tests, three audit events a
lap (a temporary file created in the folder, removed, and renamed onto `lap_NNN.colz`). Not one of
those ten tests names a store: they read an ideal or a page of a real drive, and `laps.columns.load`
builds the store on the first read.

**What this file does.**

* It names a root for the session, `core.state.STATE_ROOT_SETTING` = `SIMCOACH_STATE_ROOT`, before
  the first test module is imported. Every store the app keeps between runs follows it: the sweep's
  claims and the page mark beside them, the measured grids, the stored ideal, each lap's facts, the
  verdict store, the kept ideal chunk, and the store built beside a text lap
  (`laps.columns.store_path`). A **child process** inherits the variable, which is why it is one and
  not only the setters the tree already has — `core.warm.spawn_worker` starts
  `python -m core.warm_worker`, and a sweep that writes the install's `.cache` is the same defect one
  process further out.
* It **guards** the two trees the rig named — `sessions/` and `.cache/` — plus the app's own source
  files' modification times, which two tests in `test_g54_warm_claim.py` move with `os.utime` to
  prove a fingerprint and put back. The snapshot is taken before collection and compared in
  `pytest_sessionfinish`, which prints what moved and fails the run; `tests/test_isolation.py` is the
  same check as a test that names a nodeid.
* **It gives every xdist worker its own root** (v0.3.35). The root is named in `pytest_configure`
  — before collection, and before the first test module is imported — and a worker appends its own id
  (`…-gw3`), taken from `config.workerinput` and not from `PYTEST_XDIST_WORKER`: xdist sets that
  variable in the worker's environment, every process the worker starts inherits it, and the suite
  does start pytest in subprocesses. So a worker's stores are its own and a report can say which
  worker wrote what. The **verdict is the controller's**: it snapshots before the first worker starts
  and compares after the last one is gone, so a leak is reported once instead of once per worker, and
  a rule file's date that another worker moved and put back is not a failure. A worker still fails at
  once on a store it finds under the app folder.

Run the suite with Sim Coach closed and the car not driving (`RIG-STEPS.md` step 9 says so too): the
app writes these trees itself when it records, and no snapshot can tell its writes from a test's.
A **new drive folder** appearing under `sessions/` is reported and not failed for that reason — a
test never opens a session, and the driver's next drive may well land there — but anything that
changes *inside* a drive folder that was already there is exactly the finding above, and fails.

Nothing here changes what the app does: with `SIMCOACH_STATE_ROOT` unset every default is the path it
always was.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import pytest

#: The app folder this run is reading: `sessions/` and `.cache/` below it are the driver's own files.
REPO = Path(__file__).resolve().parent.parent

#: The xdist worker this process is — `""` when it is not one (a serial run, or the controller of an
#: `-n` run). Set in `pytest_configure` from `config.workerinput` and **not** from
#: `PYTEST_XDIST_WORKER`: xdist sets that variable in the worker's own environment, everything the
#: worker starts inherits it, and a pytest a test runs in a subprocess would then believe it is a
#: worker of its parent's run — and share, and at its own end delete, its parent's stores.
WORKER = ""

#: True on the controller of an `-n` run: the one process whose end-of-run verdict is the run's.
DISTRIBUTED = False

#: Where this process keeps every store: the run's root, or the run's root with this worker's id on
#: the end (`…-gw3`). Named in `pytest_configure` — before collection, so a store built while a test
#: module is imported is inside it too — and created there, so a process that runs no test leaves no
#: directory behind.
STATE_ROOT = Path()

#: **The children** (`tests/children.py`, one half of the `-n auto` work): the census of the
#: processes this pytest process starts. Planted here, before the first test module is imported, so a
#: child started while pytest is still collecting is tagged `<run>/<worker>|<session>` rather than
#: belonging to no one; `pytest_runtest_setup` below re-plants it per test, so a survivor names the
#: test that started it. Under `-n auto` this is the only thing that notices a child left behind:
#: each worker owns a quarter of the machine and a leaked `python -m core.warm_worker` holds a claim
#: whose pid is still alive (`core.warm.live_claim`), writes into a state root its test has removed,
#: and takes a core from the tests still to run. **The root it writes under is the worker's own**
#: (v0.3.35): `SIMCOACH_STATE_ROOT` is named per process in `pytest_configure` below, which is
#: still before collection, so a child planted here inherits its worker's root and no other's.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import children                                                       # noqa: E402

#: Did a test run in this process? The controller of an `-n auto` run runs none and has no children of
#: its own, so it has nothing to say about them (`pytest_sessionfinish` uses this).
RAN_A_TEST = False

#: The tag this process carries before the first test (and what every child it starts inherits until
#: `pytest_runtest_setup` names the test): `<run>/<worker>|<session>`.
PLANTED = children.plant("<session>")

#: The trees the rig's finding is about: a test may read them and may not write them.
#: **How long the warm-up may go without moving before the suite refuses** (v0.3.34). It is not a limit on
#: the wait — the driver's rule is that nothing here gets a clock — it is the test for *stuck*: a warm-up
#: that is working is waited for however long it takes, and `redo_state`'s "done of of" says that it is.
APP_STALL_S = 300.0

GUARDED = (REPO / ".cache", REPO / "sessions")

#: The app's own sources: a test may move a rule file's time to prove a fingerprint (two do) and must
#: put it back. Only `*.py` at the top of these folders — pytest's own `__pycache__` is not ours.
SOURCE_DIRS = tuple(REPO / name for name in ("core", "laps", "analysis", "ingest", "ui", "simhub"))


def drive_roots() -> "tuple[Path, ...]":
    """The drive folders this app folder reads — `tests/real_drives.py`'s six `.scratch` roots.

    They are the same rule as `sessions/` seen from the other side. On the rig the driver's drives
    live in `sessions/` and the guard below catches a test that writes into one; here the copies live
    under `.scratch/`, outside every tree this file was watching, so a test that moved a real lap's
    date was invisible to the guard **and** visible to every other worker — which is how this release
    found it (v0.3.35): `tests/test_page_store.py` moved a Nordschleife lap's mtime across a
    page render and a different worker's second visit then rebuilt a record, once in three runs.
    An app folder with no copies guards nothing extra; the module is the list, so a seventh root is
    guarded the day it is added. The rig's frozen copy (`real_drives.FROZEN`, 2026-12-18) is the one a
    test about a named drive reads first, so it is guarded like `sessions/` itself.
    """
    try:
        import real_drives
    except Exception:                                    # noqa: BLE001 — see the docstring
        return ()
    roots = tuple(real_drives.ROOTS) + (getattr(real_drives, "FROZEN", None),)
    return tuple(Path(root) for root in roots if root is not None and Path(root).is_dir())


def worker_root(worker: str, named: str = "", make=None) -> Path:
    """The root this process names: the run's with the worker's id on the end, or one of its own.

    The rule `pytest_configure` applies, in one function so a test can pin it:

    * **a worker** (`worker` is `gw3`) appends its id to the root the run named — `…-gw3`. Sibling,
      not child: the run's root and the worker's must be removable by the processes that own them
      without either reaching into the other.
    * **a process that is not a worker** gets a fresh folder of its own, *even when `named` is set*.
      That is the case a subprocess is: `PYTEST_XDIST_WORKER` and `SIMCOACH_STATE_ROOT` are both in
      its environment because its parent is a worker, and taking either would make it share its
      parent's stores — and delete them at its own `pytest_sessionfinish`.
    """
    make = make or (lambda: tempfile.mkdtemp(prefix="simcoach-state-", dir=tempfile.gettempdir()))
    if not worker:
        return Path(make())
    base = named or make()
    return Path(base).with_name(Path(base).name + "-" + worker)


@pytest.hookimpl(trylast=True)
def pytest_configure(config) -> None:
    """Name this process's root: the run's, or the run's with this worker's id on the end.

    The rig's finding is a test writing into the install's own `.cache`, and the indirection that
    stops it is one environment variable (`core.state.STATE_ROOT_SETTING`) read by every store the app
    keeps between runs. Under `-n auto` there are as many roots as there are worker processes, and
    naming them *here* rather than at module import is what makes the naming true:

    * **a worker's is the run's with its id appended** (`simcoach-state-ab12cd34-gw3`), so a report
      and `tests/test_isolation.py` can say which process a store belongs to instead of trusting that
      two `mkdtemp` calls happened to answer different names;
    * **a process that is not a worker makes its own**, even though it inherits the variable — the
      suite runs `pytest` in subprocesses (`tests/test_suite_budget.py` collects that way), and one
      that took its parent's root would share its stores and then, at its own `pytest_sessionfinish`,
      delete the directory its parent is still using. `config.workerinput` exists only in a process
      xdist actually started, which is exactly the question being asked;
    * **the directory is made here and not at import**, so a root belongs to a process that got as far
      as configuring a run: today `-n 4` creates five roots per run and removes only the ones a test
      happened to run in, leaving the controller's and every idle worker's behind in TMPDIR.

    This runs before collection: a store built while a test module is being imported is inside the
    root too, which is the property the module-level `mkdtemp` was there for.
    """
    global STATE_ROOT, WORKER, DISTRIBUTED
    WORKER = str(getattr(config, "workerinput", {}).get("workerid", ""))
    #: `dsession` is registered by xdist only on the controller of a run that is distributing, and in
    #: a worker that plugin is absent (the worker's `pytest_configure` clears `numprocesses`).
    #: `trylast` above is what makes this readable: xdist's own `pytest_configure` registers it, and a
    #: conftest's hook runs before a plugin's, so without `trylast` this is False on the controller —
    #: measured, and it is why a killed worker's root went unreported in the first version.
    DISTRIBUTED = config.pluginmanager.hasplugin("dsession")
    named = os.environ.get("SIMCOACH_STATE_ROOT", "").strip()
    STATE_ROOT = worker_root(WORKER, named)
    STATE_ROOT.mkdir(parents=True, exist_ok=True)
    os.environ["SIMCOACH_STATE_ROOT"] = str(STATE_ROOT)
    #: LOCAL FIX L87: the app answers only requests addressed to this PC (127.0.0.1 / localhost), and
    #: FastAPI's test client addresses its requests to `testserver` — the one extra name a test run adds
    os.environ["SIMCOACH_TEST_HOSTS"] = "testserver"
    #: **The app must be quiet before the guard can mean anything** (v0.3.34, the driver's rule). The
    #: guard's whole claim is "nothing under the app folder moved during this run", and the app's own
    #: warm-up and a drive being recorded both move `.cache/` and `sessions/` — the driver's real store.
    #: Excusing those writes would turn the guard off exactly where it matters, so instead the suite
    #: **waits** for a warm-up to finish and **refuses** to start while a session is being recorded.
    #: Only the controller asks: a worker inherits a run that has already passed this gate.
    if not WORKER:
        if os.environ.get("SIMCOACH_SKIP_APP_GATE"):
            #: **Never set on the rig** (RIG-STEPS says so): it is for a machine where no app can run, and
            #: a run that uses it must say so in a line a person reading the log cannot miss — a guard
            #: silently switched off is the thing this whole argument is about.
            print("\n[conftest] SIMCOACH_SKIP_APP_GATE is set: the app-quiet precondition is SKIPPED and "
                  "the guard will judge whatever it finds. This must never be set on the rig.")
        else:
            reason = wait_for_a_quiet_app()
            if reason:
                raise pytest.UsageError(f"the suite did not start: {reason}")


def snapshot(roots: "tuple[Path, ...] | None" = None,
             source_dirs: "tuple[Path, ...] | None" = None) -> dict[str, tuple[int, int, str]]:
    """Every path this run must not change, with `(mtime_ns, size, kind)` — folders included.

    A folder's own mtime is the rig's fingerprint: adding, renaming or removing a child moves it, and
    a store rebuilt with the bytes it already had moves nothing else. `roots` and `source_dirs` are
    arguments so `tests/test_isolation.py` can prove the comparison on a folder of its own without
    touching the app folder, and `differences` is where a drive folder that simply *appeared* is told
    apart from one that changed. `None` means the run's own list: `GUARDED` plus the drive folders
    this app folder reads (`drive_roots`).
    """
    if roots is None:
        roots = GUARDED + drive_roots()
    if source_dirs is None:
        source_dirs = SOURCE_DIRS
    seen: dict[str, tuple[int, int, str]] = {}

    def note(path: Path) -> None:
        try:
            stat = path.stat()
        except OSError:                                  # gone between the walk and the stat
            return
        seen[str(path)] = (int(stat.st_mtime_ns), int(stat.st_size),
                           "dir" if path.is_dir() else "file")

    for root in roots:
        if not root.exists():
            continue
        note(root)
        for path in sorted(root.rglob("*")):
            note(path)
    for folder in source_dirs:
        for path in sorted(folder.glob("*.py")):
            note(path)
    return seen


def app_writing_reason() -> str | None:
    """None when nothing of the app is writing; otherwise the sentence that explains what is.

    **This is a precondition, not an excuse** (v0.3.34, the driver's correction). The first version of
    this helper excused every change under `.cache/` and `sessions/` while the app was writing, which
    turns the guard off over the driver's real store exactly when a faulty test could damage it. The
    rule is the opposite: the suite **waits** for the app's warm-up to finish, and **refuses** to start
    while a session is being recorded, and then judges every write strictly.

    The two questions are the app's own and are asked by the modules that own them: a live sweep claim
    (`core.warm.live_claim` — a pid that is running and a heartbeat that is not stale) and a session
    being recorded (`ingest.lifecycle.is_recording` — the marker's pid is alive). Both hold on Windows.
    """
    sessions = REPO / "sessions"
    try:
        from core import warm

        claim = warm.live_claim(sessions)
        if claim is not None:
            return f"a warm-up is running (pid {claim.get('pid')})"
    except Exception:                       # a build without the sweep cannot be warming anything
        pass
    try:
        from ingest import lifecycle

        for folder in sorted(sessions.glob("*")):
            if folder.is_dir() and lifecycle.is_recording(folder):
                return f"a session is being recorded ({folder.name})"
    except Exception:
        return None
    return None


def _redo_progress() -> tuple[int, int] | None:
    """`(done, of)` for the sweep in progress, or None when it cannot say (v0.3.34).

    `core.warm.redo_state` files its own numbers — how many drives owe an answer and how many it has
    given one — in the priority report the sweep keeps. A wait that cannot see progress cannot tell a
    long warm-up from a stuck one, and the driver's rule is that a test is never given a time limit: the
    warm-up waits while it is *moving*.
    """
    try:
        from core import warm

        state = warm.redo_state(REPO / "sessions") or {}
        done, total = state.get("done"), state.get("of")
        if isinstance(done, int) and isinstance(total, int):
            return (done, total)
    except Exception:
        return None
    return None


def wait_for_a_quiet_app(*, stall_s: float | None = None, poll_s: float = 2.0,
                         say=None) -> str | None:
    """Wait for the warm-up **while it makes progress**; refuse during a recording, or when it stalls.

    **No time limit on the wait** (the driver's rule: never put a clock on a test). The first warm-up of
    a new build may legitimately be long — v0.3.34's first one writes a verdict record into every drive's
    container — so what is watched is *progress*, not the clock: `redo_state`'s `done of of` is printed
    as it moves, and the suite refuses only when that number has not moved for `APP_STALL_S`. A warm-up
    that is working is waited for however long it takes; a warm-up that has stopped is a fault the person
    has to see, and a suite that waited for ever would hide it.
    """
    stall = APP_STALL_S if stall_s is None else stall_s
    note = print if say is None else say
    last_seen: int | None = None
    last_move = time.monotonic()
    while True:
        reason = app_writing_reason()
        if reason is None:
            if last_seen is not None:
                note("[conftest] the warm-up finished — the guard starts from a quiet app")
            return None
        if reason.startswith("a session is being recorded"):
            return (f"{reason}: stop the session (or the app) before running the suite — the guard "
                    f"cannot tell the app's writes from a test's, and it will not excuse either")
        progress = _redo_progress()
        if progress is None:
            if time.monotonic() - last_move >= stall:
                return (f"{reason}, and it cannot say how far it has got: nothing has been readable for "
                        f"{stall:.0f} s — let it finish (`warm.priority.page`) and run the suite again")
        elif progress[0] != last_seen:
            last_seen = progress[0]
            last_move = time.monotonic()
            note(f"[conftest] warm-up {progress[0]} of {progress[1]} drives — waiting for it")
        elif time.monotonic() - last_move >= stall:
            return (f"{reason} and it has not moved for {stall:.0f} s (stuck at {progress[0]} of "
                    f"{progress[1]} drives): a warm-up that is working is waited for, a stopped one is "
                    f"a fault — see `warm.priority.page`")
        time.sleep(poll_s)


def differences(before: dict[str, tuple[int, int, str]],
                after: dict[str, tuple[int, int, str]]) -> tuple[list[str], list[str]]:
    """`(changed, new drive folders)`: what moved, and the drive folders that were not there before.

    A changed path is anything added, removed or re-stated differently — including the `.cache` root
    itself, because a folder whose mtime moved is the rig's own sentence.

    **A path is compared as a `Path`, never as a string prefix** (v0.3.32). The rig's v0.3.31 run
    failed `test_isolation.py:200` with one added path, a new drive folder's own `session.json`: the
    test builds its keys as `str(REPO / "sessions") + "/…"`, so on Windows a key is a mix of the
    platform's separator and `/`, while `differences` asked `path.startswith(drive + os.sep)` on the
    same string — and a prefix that ends in the platform separator never matches a string that
    continues with `/`. The guard then called a new drive's own file an added *file*, and failed a run
    that had written nothing — while the real guard was right all along (the rig's step 5 passed).
    `Path` normalises both separators on the platform that has two, so the comparison is one rule on
    both platforms and a key may be written either way; on Linux the two separators are the same
    character and the old line happened to work, which is why only a Windows run could find this.
    directory that appeared directly under `sessions/`: the app opens one when the driver drives, and
    a session starting is not a test's write, so it is reported apart and never failed. Everything
    under a new drive folder belongs to that drive and is not listed again; a change *inside* a drive
    folder that was already there is the rig's finding and is a change.
    """
    sessions_root = REPO / "sessions"
    new_drives = sorted(path for path in set(after) - set(before)
                        if after[path][2] == "dir" and Path(path).parent == sessions_root)
    inside_new = {path for path in after
                  if any(Path(path) == Path(drive) or Path(drive) in Path(path).parents
                         for drive in new_drives)}
    changed: list[str] = []
    for path in sorted(set(before) | set(after)):
        if path in new_drives or path in inside_new:
            continue
        if path not in before:
            changed.append(f"added    {path}")
        elif path not in after:
            changed.append(f"removed  {path}")
        elif before[path] != after[path]:
            changed.append(f"changed  {path}")
    return changed, new_drives


def changed_path(line: str) -> str:
    """The path in a line `differences` made — `added    <path>`, `changed  <path>`, `removed  <path>`."""
    return line.split(None, 1)[1]


def source_change(line: str, source_dirs: "tuple[Path, ...]" = SOURCE_DIRS) -> bool:
    """Is this the one difference two tests legitimately make and then undo: a rule file's **date**?

    `tests/test_g54_warm_claim.py` and `tests/test_facts_version.py` move a rule file's mtime with
    `os.utime` to prove that a stored answer is keyed on a rule version and not on a file date, and
    put it back in a `finally`. In one process nothing can see the moved value but the test itself; on
    `-n auto` another worker can, and would report a change its own run then disproves. Only the
    `changed` line of a `.py` directly inside one of `SOURCE_DIRS` is that: an *added* or *removed*
    file under a source folder is a test writing into the app, and anything under `.cache` or
    `sessions` is the rig's finding itself.
    """
    kind, _, rest = line.partition(" ")
    path = Path(rest.strip())
    return (kind == "changed" and path.suffix == ".py"
            and any(path.parent == Path(folder) for folder in source_dirs))


def settled(before: dict[str, tuple[int, int, str]], tries: int = 4, delay: float = 0.25,
            roots: "tuple[Path, ...] | None" = None,
            source_dirs: "tuple[Path, ...] | None" = None) -> tuple[list[str], list[str]]:
    """`differences`, but only for what is **still** different once the tree has stopped moving.

    A worker on `-n auto` reads `.cache/`, `sessions/` and the app's sources while the other workers
    run, and a rule file's date is moved and put back mid-run by the two tests `source_change` names.
    Snapshotting once in that window reports a difference the run itself disproves. A difference that
    a *third* party undoes is not a leak — nothing in this suite removes a store it wrote into the
    app folder — so a difference is reported only after it survives `tries` snapshots `delay` apart, and
    a store written into the driver's files survives all of them. The cost is paid only when there is
    something to explain: a clean check takes one snapshot, exactly as before.
    """
    after = snapshot(roots, source_dirs)
    changed, new_drives = differences(before, after)
    for _ in range(max(tries - 1, 0)):
        if not changed:
            break
        time.sleep(delay)
        after = snapshot(roots, source_dirs)
        changed, new_drives = differences(before, after)
    return changed, new_drives


def verdict(changed: list[str], new_drives: list[str],
            source_dirs: "tuple[Path, ...]" = SOURCE_DIRS) -> "tuple[list[str], list[str]]":
    """`(what fails this process, what it only reports)` — the one policy, for the hook and the test.

    **A serial run** reports nothing only: the process that snapshotted is the process that ran every
    test, so a difference is that run's and it fails (`tests/test_isolation.py` keeps failing on the
    same rule, so the two agreeing is a property and not a coincidence).

    **A worker of an `-n` run** fails at once on a store it finds under the app folder — anything added,
    removed or changed under `sessions/` or `.cache/`, and any file added or removed under a source
    folder — because no other process does that and the rig's finding is exactly that write. A rule
    file's **date** it only reports: `tests/test_g54_warm_claim.py` and `tests/test_facts_version.py`
    move one for a moment and put it back, and a worker cannot tell that from a leak it is looking at
    from the side. The two of them agree again when the run is over, and the controller — which
    snapshotted before the first worker started — is where that is decided.

    **The controller** fails on everything, sources included: by the time it compares, every worker is
    gone and every date those two tests moved has been put back, so a difference here is a difference
    the run left behind.
    """
    if not WORKER:
        return changed, []
    stores = [line for line in changed if not source_change(line, source_dirs)]
    dates = [line for line in changed if source_change(line, source_dirs)]
    return stores, dates


def _root_is_ours() -> bool:
    """Only ever delete a folder this file named: `pytest_configure` may never have run."""
    return STATE_ROOT.name.startswith("simcoach-state-")


def clean_up() -> None:
    """Remove this process's root, and say if a worker's outlived the worker that owned it.

    A worker removes its own `…-gw3`; the controller removes the run's. Neither can remove the other's
    — the two are siblings, not nested — which is why a worker that died without a
    `pytest_sessionfinish` leaves a root the controller can only *report*: it holds the evidence of
    why it died, and deleting it is not the controller's call.
    """
    if not _root_is_ours():
        return

    leftovers = (sorted(STATE_ROOT.parent.glob(STATE_ROOT.name + "-gw*"))
                 if DISTRIBUTED and not WORKER else [])
    shutil.rmtree(STATE_ROOT, ignore_errors=True)
    for folder in leftovers:
        print(f"\n[conftest] a worker's root outlived its worker and was left to look at: {folder}")


def report(changed: list[str], new_drives: list[str]) -> str:
    """The failure text: what moved, where it should have gone, and what to check first."""
    lines = ["",
             "=" * 96,
             "THE TEST RUN WROTE INTO THE APP'S OWN FILES — this run fails on purpose (v0.3.31).",
             "=" * 96,
             "The rig's finding (v0.3.30 step 9): during pytest `.cache\\warm\\page.json` held pytest's",
             "own pid and five old drive folders' change time moved. Something under the app folder",
             "changed during this run:", ""]
    lines += ["  " + line for line in changed[:40]]
    if len(changed) > 40:
        lines.append(f"  … and {len(changed) - 40} more")
    for folder in new_drives:
        lines.append(f"  (a new drive folder, not counted: {folder})")
    lines += ["",
              "Every store the app keeps between runs belongs under this run's own root, which",
              f"`core.state` names: {STATE_ROOT}",
              "If Sim Coach was open and recording while this ran, close it and run again — the app",
              "writes these trees itself; no snapshot can tell its writes from a test's.", ""]
    return "\n".join(lines)


#: Taken before collection: a store built while pytest imports the test modules is caught too.
BEFORE = snapshot()


# ---------------------------------------------------------------------------------------------------
# the marker policy, and the standing set (`tests/markers.txt`, `tests/rig-set.txt`)
# ---------------------------------------------------------------------------------------------------

def pytest_runtest_setup(item) -> None:
    """Tag every child this test starts with `<run>/<worker>|<nodeid>`, so a survivor names the test.

    **Why an environment variable and not a `Popen` wrapper.** The tag is inherited by every
    descendant, so it covers a child started by the app's own code (`core.warm.spawn_worker`) and a
    grandchild, neither of which a wrapper around `subprocess.Popen` would see; and three test files
    in this suite replace `subprocess.Popen` to prove what the app passes it
    (`test_g56_freeze.py`, `test_no_window.py`), one of them asserting
    `isinstance(child, subprocess.Popen)`, so a wrapper class would be a load-bearing change to tests
    that are about something else.

    **Why not fail here, per test.** A fixture whose scope is a module may start a process that
    lives for that module and is stopped when the module's last test finishes; that child is alive at
    every one of its tests' teardowns and is not a leak. The census runs once, at the end of this
    worker's session (`no_child_outlives_the_session`), when every scope has been torn down.
    """
    global RAN_A_TEST
    RAN_A_TEST = True
    children.plant(item.nodeid)


def pytest_collection_modifyitems(config, items) -> None:      # noqa: ARG001
    """Put `slow`/`load`/`windows-only`/`rig` on the tests the two data files name, at collection.

    **Why here and not a decorator.** A marker is a fact about a test that the *measurement* decides
    (v0.3.32): `slow` is a measured duration, `load` is a test that loads the machine, and `rig`
    is membership of a set that is rebuilt from the profile every release. Thirty decorators across
    twenty test files would be thirty places for the fact to rot, and many of those files change
    in one release - so the policy is `tests/markers.txt`, one generated file, and this
    hook is the only thing that reads it.

    **Why it works for `-m` at all.** pytest's own `-m` filter runs as a `pytest_collection_modifyitems`
    hook too, and a conftest's hook runs before a builtin plugin's (hooks are LIFO by registration and
    a conftest is registered last), so a marker added here is visible to `-m`. That is what
    `tests/test_suite_budget.py` proves by collecting with `-m slow` and `-m rig` and counting.

    **What it says when the set has rotted.** A nodeid in `rig-set.txt` that no collected test answers
    is printed once, by name: a renamed test must not quietly leave the standing set short, and the
    fix is `python tools/rig_set.py --select`.
    """
    import sys
    sys.path.insert(0, str(REPO / "tools"))
    from rig_set import matching, read_markers, read_rig_set

    policy = read_markers()
    standing = read_rig_set()
    seen = 0
    for item in items:
        nodeid = item.nodeid
        for marker, pattern in policy:
            if matching(pattern, nodeid):
                item.add_marker(marker)
        if nodeid in standing:
            item.add_marker("rig")
            seen += 1
    #: only a run that asked for whole files can say a nodeid has rotted: `pytest tests/x.py::one_test`
    #: collects one item of a file that holds thirty, and every other rig-set nodeid in it would be
    #: reported as gone (measured here: a single-test run of `test_g56_freeze.py` claimed one).
    targeted = any("::" in argument for argument in getattr(config.args, "__iter__", lambda: ())()
                   if isinstance(argument, str))
    collected_files = {item.nodeid.split("::", 1)[0] for item in items}
    present = {item.nodeid for item in items}
    missing = [] if targeted else [name for name in standing
                                   if name.split("::", 1)[0] in collected_files
                                   and name not in present]
    if missing:
        print(f"\n[conftest] tests/rig-set.txt names {len(missing)} test(s) that no longer exist: "
              f"{missing[:6]} - run `python tools/rig_set.py --select`")
    if items and not policy:
        print("\n[conftest] tests/markers.txt is missing: no test carries slow/load/windows-only")


@pytest.fixture(scope="session", autouse=True)
def state_root() -> Path:
    """The root this session keeps its stores in — and the check that the app agrees with it.

    Autouse and session-wide: it runs before the first test, whatever that test is, and one assertion
    says the whole indirection is wired — `core.state` names this folder, the sweep's claims and the
    page mark are under it, and the measured grids, the facts, the verdicts and the kept chunk too.
    A store that still answered with the install's own `.cache` here would be a store this run is
    writing into the driver's files.

    On `-n auto` this is **this worker's** root: `pytest_configure` put the worker's id on the end of
    the run's, and the assertions below hold for the name as well, so a worker that somehow shares
    another's root cannot pass this fixture.
    """
    from analysis import theory
    from core import serve, state, verdicts, warm
    from laps import facts

    assert STATE_ROOT != REPO / ".cache" and not STATE_ROOT.is_relative_to(REPO / ".cache"), (
        f"this run's root is the install's own .cache ({STATE_ROOT}): every store it keeps would be "
        f"written into the driver's files, which is the finding this guard exists for")
    assert not STATE_ROOT.is_relative_to(REPO / "sessions"), (
        f"this run's root is inside the driver's sessions ({STATE_ROOT})")
    if WORKER:
        assert STATE_ROOT.name.endswith("-" + WORKER), (
            f"this process is worker {WORKER} and its root is {STATE_ROOT}: a per-worker root has to "
            f"say which worker it belongs to, or no report can")
    assert state.state_root() == STATE_ROOT, (
        f"core.state answers {state.state_root()}, this session's root is {STATE_ROOT}: the "
        f"environment variable is set but something reset it")
    for name, answered in (("claims + page mark", warm.claim_directory()),
                           ("measured grids", theory.store_directory()),
                           ("each lap's facts", facts.directory()),
                           ("the verdict store", verdicts.directory()),
                           ("the kept chunk", serve.ideal_chunk_directory())):
        assert Path(answered).is_relative_to(STATE_ROOT), (
            f"{name}: {answered} is not under this run's root {STATE_ROOT}")
    STATE_ROOT.mkdir(parents=True, exist_ok=True)
    try:
        yield STATE_ROOT
    finally:
        if _root_is_ours():
            shutil.rmtree(STATE_ROOT, ignore_errors=True)     # a folder one command rebuilds


@pytest.fixture(scope="session", autouse=True)
def no_child_outlives_the_session(state_root: Path) -> None:      # noqa: ARG001
    """The guard at the end of this **worker's** session: no process it started may still be running.

    `state_root` is asked for on purpose: fixture teardown is the reverse of setup, so this guard is
    torn down *before* the state root is removed — the survivors it finds are still writing into a
    folder that exists, and the folder is removed after them, not under them.

    **What it catches** (`tests/children.py` has the whole argument): a test that spawns a sweep,
    a repairer or a stand-in recorder and does not wait for it. Under `-n auto` four of those are
    four competitors for four cores, one of them holds a `core/warm` claim that only its pid keeps
    alive (`CLAIM_STALE_S` = 300 s of "another sweep is already warming this pool"), and it writes
    into the state root of a worker whose tests have finished with it.

    **Grace, then kill, then fail.** A child that was told to stop and finishes within
    `children.GRACE_S` is not a leak; one still running after that is killed (so this run can finish
    and the other workers are not slowed by a corpse) and named in the failure, with the test that
    started it. The run fails because a leak is a defect that must be fixed at the test, not a
    nuisance to be tolerated once per release.
    """
    yield
    message = children.finish()
    if message:
        pytest.fail(message, pytrace=False)


# ------------------------------------------------------------------------------------------------
# The real drives' answers, one build a session (v0.3.35)
# ------------------------------------------------------------------------------------------------
#
# `shared_report` and `shared_verdicts` are the **session**-scoped halves of `tests/RIG-SET.md` §9's
# finding: six modules ask the same two 2026-11-29 drives for the same report and the same verdicts,
# and a module-scoped fixture pays for its answer once per module. `tests/shared_drives.py` is the
# rule (one build per folder per process) and the argument; the module fixtures keep their own skip
# conditions and ask these instead of calling the builder.
#
# They are fixtures of **this** file and not of `shared_drives.py` because pytest only finds a
# fixture in a conftest or a plugin, and six test modules cannot each own one. The imports are inside
# the fixture bodies on purpose: this file is imported before the first test module, and
# `analysis.report`/`laps.read` drag in the app on a machine that may be about to skip every real
# drive.


@pytest.fixture(scope="session")
def shared_report():
    """`analysis.report.build_report`, once per drive per run: ask the same drive twice, build once.

    The object is **shared** between the modules that ask for it (see `tests/shared_drives.py`): a
    test may read it and must not mutate it. `tests/test_shared_drives.py` pins that no module-scoped
    fixture in this tree builds a report for a drive another one also builds.
    """
    from analysis.report import build_report

    import shared_drives

    return shared_drives.Pool(build_report, "report")


@pytest.fixture(scope="session")
def shared_verdicts():
    """`laps.read.classify_folder`, once per drive per run — the same rule as `shared_report`."""
    from laps.read import classify_folder

    import shared_drives

    return shared_drives.Pool(classify_folder, "verdicts")


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session, exitstatus) -> None:      # noqa: ARG001
    """The guard at the end of the run: say what moved and make the run fail.

    A session-level failure and not only a test, because the test that checks it may have run before
    the write (the suite's order is the file order, and a leak is not polite about that). The message
    prints every path that changed so the fix is one look, not a bisect.

    **The children, second look**: `no_child_outlives_the_session` is the guard that *fails* a
    worker, and it runs while the state root still exists. This is the belt for the same question one
    step later — after every scope has been torn down and the state root is gone, which is exactly
    when a survivor is writing into a folder nobody owns. It prints the good case too, because the
    fact a `-n auto` log has to show is *that the worker checked*, not only that nothing was found.
    Under `-n auto` xdist captures a worker's session-level output, so the line appears in a green run
    only with `-s` (or in the failure report); a serial run prints it once, which is what
    `tests/RIG-SET.md` quotes. The controller of an `-n auto` run runs no test and prints nothing.

    **`trylast` is what makes this the last word under `-n auto`.** xdist's own `pytest_sessionfinish`
    shuts the workers down, and it is registered before this file is loaded, so without `trylast` a
    controller would compare its snapshot while workers were still writing. With it, the controller's
    comparison happens after the last worker is gone — one verdict for the run, from the process whose
    `session.exitstatus` is the run's exit code. A worker's verdict is printed with the worker's name
    in it, and a worker's `session.exitstatus` is not the run's (xdist reads it only for an interrupt),
    which is why the controller's check is the one that has to be complete.
    """
    try:
        if RAN_A_TEST and children.available():
            left = children.census(children.prefix())
            if left:
                children.reap(children.prefix())
                print(children.report(children.prefix(), left))
                session.exitstatus = pytest.ExitCode.TESTS_FAILED
            else:
                print(f"\n[conftest] {children.worker()}: no child process outlived this worker "
                      f"(census of /proc, {children.TAG})")
        changed, new_drives = settled(BEFORE)
        fails, dates = verdict(changed, new_drives)
        for line in dates:
            print(f"\n[conftest] {WORKER} saw a rule file's date moved during the run "
                  f"({changed_path(line)}) — tests put it back, and the run's controller decides "
                  f"whether it came back")
        for folder in new_drives:
            print(f"\n[conftest] a new drive folder appeared during the run: {folder}")
        if fails:
            print(report(fails, []))
            if WORKER:
                print(f"[conftest] {WORKER} found this; the controller of the run fails it too.")
            else:
                session.exitstatus = pytest.ExitCode.TESTS_FAILED
    finally:
        clean_up()
