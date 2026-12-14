"""The guard the rig asked for: a test run may not write into the app's own files.

The rig's finding (the v0.3.30 rig check of 2026-12-07, step 9): during pytest
`D:\\sim-coach\\.cache\\warm\\page.json` held pytest's own pid (21448) with a real drive's folder in it,
and *"five old drive folders' change time became 03:53 though no file inside them changed"*.
`tests/conftest.py` points every store the app keeps at one folder for the session and takes a
snapshot of `sessions/`, `.cache/` and the app's own sources before collection; this file is that
check as a test, the writers this suite actually uses driven by hand, and the proof that the guard
sees a change at all.

Six claims:

  A. nothing under the app folder moved during this run (the snapshot `tests/conftest.py` took);
  B. the writers the suite uses — the page mark, the claim a sweep takes, a page render, a summary,
     the store built beside a text lap — write under this run's root and nowhere else;
  C. the comparison behind A sees an added, a removed and a changed path, and reports a **new drive
     folder** apart from a change (proved on a folder of the test's own);
  D. the driver's own rule is untouched: with the session's setting removed, a store goes back
     beside the lap, exactly as it always did;
  E. **the root is this process's** (v0.3.35): a worker's is the run's with the worker's id on
     the end, the install's own `.cache` is never it, and the one difference a worker must *not* fail
     on — a rule file's date, moved by a test in another worker and put back — is reported only;
  F. **two workers cannot see each other's stores** (E's counterpart, and the claim `-n auto` rests
     on): two real worker processes of a nested run each write a store with the app's own writer and
     each is shown to hold none of the other's;
  G. **a rule file's date another worker holds is reported and never fails a run** (a known hazard, and
     the reason the sources are the controller's to judge): `test_facts_version.py` moves **every**
     rule file's mtime at line 228 and restores it in a `finally`, and one worker's window is another
     worker's snapshot. Two real workers of a nested run: one holds `core/state.py`'s date, the other
     runs the guard and must come out green with the difference **reported**.

Measured before this file existed, over the 31 test modules that use a real drive and call a writer:
4 578 writes into `<repo>/.cache/facts`, 603 into `.cache/verdicts`, 450 into `.cache/warm`, 132 into
`.cache/ideal`, 12 into `.cache/ideal-chunk`, and a `.colz` store rebuilt in
`.scratch/rig/2026-11-29_1134_…/laps/` by ten tests — the drive folders' change times.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import conftest
from real_drives import drive, needs, require, require_text_laps

REPO = Path(__file__).resolve().parent.parent

#: The drive the rig's own finding is about: text laps (`lap_NNN.csv`), so a read of it is what
#: builds a store beside the lap unless this run's root takes it.
NURB_1134 = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")

#: The test claim F runs, in two workers of a nested run of its own. Selected by node id so the outer
#: test cannot be collected by the child, and skipped unless that run set the directory it reports to.
TWO_WORKERS = "tests/test_isolation.py::test_a_worker_cannot_read_another_workers_stores"

#: Claim G's two: the same shape, one node id each, so `-n 2` runs them in two workers.
DATE_WORKERS = ("tests/test_isolation.py::test_a_worker_holds_a_rule_files_date",
                "tests/test_isolation.py::test_the_guard_reports_a_date_another_worker_holds")

#: The rule file claim G moves: any `*.py` at the top of a `SOURCE_DIRS` folder is what the guard
#: compares, and this one is not imported by anything the two inner tests call.
RULE_FILE = REPO / "core" / "state.py"


# ------------------------------------------------------------------------------------ A. the guard
def test_the_run_has_not_written_into_the_apps_own_files() -> None:
    """`sessions/`, `.cache/` and the app's sources are the driver's files: unchanged, or this fails.

    The snapshot behind this was taken in `tests/conftest.py` **before collection**, so a store a test
    module built while it was being imported is caught too, and `pytest_sessionfinish` makes the run
    fail at the end whatever order the files ran in. This test is the same check with a nodeid and a
    list of what moved, which is what a person needs; the session hook is what cannot be skipped.

    **On `-n auto` the failure is this worker's, and a rule file's date is not.** Every store this
    process writes is under its own root (`…-gw3`), so a difference under the app folder is a leak
    whatever produced it; but two tests in other workers move a rule file's mtime to prove a
    fingerprint and put it back (`conftest.source_change`), and a worker that failed a run in that
    window would be reporting a difference the run itself disproves. Those are printed here and
    decided by the controller, which compares before the first worker with after the last.
    """
    fails, dates = conftest.verdict(*conftest.settled(conftest.BEFORE))
    for line in dates:
        print(f"\n[isolation] {conftest.WORKER} saw {line} — a rule file's date, which the test that "
              f"moved it puts back; the run's controller decides whether it came back")
    assert not fails, conftest.report(fails, [])
    # a drive folder the app opened during the run is reported, never failed (see conftest)


# --------------------------------------------------------------------------------- B. the writers
def test_the_writers_this_suite_uses_land_under_this_runs_root() -> None:
    """Every writer the leak was made of, driven here, writes under the session's root and nowhere else.

    The five writers named in the rig's finding: the **page mark** (`warm.page_started` — the file
    that held pytest's own pid), the **claim** a sweep takes (`warm.Claim`, what
    `warm.spawn_worker`'s child writes), a **page render** (which publishes the mark and answers from
    the verdict store and the facts), a **summary** (`core.session.summary`, the verdict store), and
    the **store beside a text lap** (`laps.columns.load` of a drive recorded before G55 — the write
    that moved five drive folders' change time). Each is asserted twice: the file it wrote exists
    under this run's root, and the app folder did not move.
    """
    from analysis import theory
    from core import serve, warm
    from core import session as sessions
    from laps import columns

    before = conftest.snapshot()
    folder = require(NURB_1134, "the 11:34 Nordschleife drive")
    require_text_laps(folder, "the 11:34 Nordschleife drive")

    # 1. the page mark — the file the rig found holding pytest's own pid
    warm.page_started("the isolation test", folder=folder)
    mark = warm.page_path()
    assert mark.is_file(), f"the page mark was not written at all ({mark})"
    payload = json.loads(mark.read_text(encoding="utf-8"))
    assert payload["pid"] == os.getpid() and payload["busy"] is True, payload
    assert mark.parent.parent == conftest.STATE_ROOT / ".cache", mark

    # 2. the claim a sweep takes for a pool — the file `warm.spawn_worker`'s child creates
    claim = warm.take_claim(folder.parent)
    assert claim is not None and claim.path.is_file(), (
        f"the claim was not written at all ({warm.claim_path(folder.parent)})")
    try:
        claim.describe(why="isolation test", yielded=0)
        assert claim.path.parent.parent == conftest.STATE_ROOT / ".cache", claim.path
    finally:
        claim.release()

    # 3. a page render, and the summary behind every row of History
    previous = serve.SESSIONS_DIR
    serve.SESSIONS_DIR = folder.parent
    try:
        page = serve.session_page(folder.name, tab="session")
        assert "<html" in page.lower(), "the page did not render"
        answer = sessions.summary(folder)
        assert answer.get("name") or answer.get("laps") is not None, answer
    finally:
        serve.SESSIONS_DIR = previous
    from core import verdicts as verdict_cache

    assert any(verdict_cache.directory().glob("*.json")), (
        f"the render wrote no verdict record anywhere ({verdict_cache.directory()}) — "
        f"the guard below would prove nothing")

    # 4. the store beside a text lap: a read builds it, and it may not be built in the drive folder
    lap = folder / "laps" / "lap_001.csv"
    beside = lap.with_suffix(".colz")
    stamp = (beside.stat().st_mtime_ns, beside.stat().st_size) if beside.is_file() else None
    store = columns.store_path(lap)
    assert store.is_relative_to(conftest.STATE_ROOT), (
        f"the store for a real drive's lap is still beside the lap: {store}")
    columns.load(lap)
    assert store.is_file(), f"the read built no store under this run's root ({store})"
    now = (beside.stat().st_mtime_ns, beside.stat().st_size) if beside.is_file() else None
    assert now == stamp, f"a store was written beside the driver's own lap: {beside}"

    # and the whole run's fingerprints: the stores answered from this run's root, not the install's
    assert theory.store_directory().is_relative_to(conftest.STATE_ROOT), theory.store_directory()
    assert not conftest.STATE_ROOT.is_relative_to(REPO / ".cache"), conftest.STATE_ROOT
    if conftest.WORKER:
        assert conftest.STATE_ROOT.name.endswith("-" + conftest.WORKER), (
            f"worker {conftest.WORKER}'s root is {conftest.STATE_ROOT}: it does not say which worker "
            f"it belongs to, so a leak in one worker's log could not be pinned on that worker")

    fails, dates = conftest.verdict(*conftest.settled(before))
    for line in dates:
        print(f"\n[isolation] {conftest.WORKER} saw {line} — a rule file's date another worker moved "
              f"and put back; the run's controller decides whether it came back")
    assert not fails, conftest.report(fails, [])


def test_the_page_mark_of_a_previous_run_is_not_read_as_this_one(tmp_path) -> None:
    """A mark under this run's root is this run's: nothing here can see the install's own mark.

    The rig's `.cache\\warm\\page.json` was a **stale** file a test had written: the sweep of the real
    app reads that path, so a test's mark could stop the driver's sweep (or the reverse). One root
    per run is what makes that impossible, and this says so in one line.
    """
    from core import warm

    assert warm.page_path().parent.parent == conftest.STATE_ROOT / ".cache", warm.page_path()
    assert not warm.page_path().is_relative_to(REPO / ".cache"), warm.page_path()
    # a sweep asked about any pool hashes it into this run's folder, never the install's
    assert warm.claim_path(tmp_path / "pool").parent == warm.claim_directory()
    assert warm.claim_path(tmp_path / "pool").is_relative_to(conftest.STATE_ROOT)


# ------------------------------------------------------------------------------- C. the guard works
def test_the_guard_sees_an_added_a_removed_and_a_changed_path(tmp_path) -> None:
    """The guard would fail for a real write — proved on a tree of this test's own.

    Without this, claim A is only "the comparison answered no", which a function that always
    answered "no difference" would satisfy as well. A folder's **own** mtime is included on purpose:
    the rig's five folders moved no file, only the folder (a store written to a temporary name in it
    and renamed onto its target moves nothing a reader would call changed).
    """
    tree = tmp_path / "tree"
    (tree / "drive").mkdir(parents=True)
    kept = tree / "drive" / "session.json"
    kept.write_text("{}", encoding="utf-8")
    gone = tree / "drive" / "raw.csv.gz"
    gone.write_text("x", encoding="utf-8")

    before = conftest.snapshot((tree,), ())

    (tree / "drive" / "lap_001.colz").write_text("new", encoding="utf-8")   # added
    gone.unlink()                                                           # removed
    os.utime(kept, ns=(kept.stat().st_atime_ns, kept.stat().st_mtime_ns + 5_000_000_000))
    after = conftest.snapshot((tree,), ())

    changed, _new = conftest.differences(before, after)
    text = "\n".join(changed)
    assert "added" in text and "lap_001.colz" in text, changed
    assert "removed" in text and "raw.csv.gz" in text, changed
    assert "changed" in text and "session.json" in text, changed
    assert str(tree / "drive") in text, "the folder's own mtime must be in the comparison"

    # and an unchanged tree answers with nothing at all
    steady = conftest.snapshot((tree,), ())
    assert conftest.differences(steady, conftest.snapshot((tree,), ()))[0] == []


def test_a_new_drive_folder_is_reported_and_not_a_change() -> None:
    """A folder that **appears** under `sessions/` is the app's, and reported apart.

    The driver may start a session while the suite runs (`RIG-STEPS.md` step 9 asks them not to, but a
    snapshot cannot be trusted to notice only tests): a new `sessions/<drive>/` is named, and
    everything under it belongs to that drive. A change inside a drive folder that was **already**
    there — the rig's own finding — is a change and fails.
    """
    root = str(REPO / "sessions")
    kept = f"{root}/2026-01-01_0000_kept"
    fresh = f"{root}/2026-01-01_0100_new"
    before = {root: (1, 2, "dir"), kept: (3, 4, "dir"), f"{kept}/session.json": (5, 6, "file")}
    after = dict(before)
    after[fresh] = (7, 8, "dir")
    after[f"{fresh}/session.json"] = (9, 10, "file")          # a new drive's own files
    changed, new = conftest.differences(before, after)
    assert changed == [], changed
    assert new == [fresh], new

    # the rig's finding: nothing added, nothing removed, and a drive folder that was already there
    # has a new modification time
    after = dict(before, **{kept: (3, 4 + 1, "dir")})
    changed, new = conftest.differences(before, after)
    assert changed == [f"changed  {kept}"], changed
    assert new == [], new


# ------------------------------------------------------------------- D. the driver's own rule stays
def test_a_store_for_a_lap_beside_the_app_goes_back_to_the_lap_when_no_root_is_named(
        tmp_path, monkeypatch) -> None:
    """With the setting gone, `store_path` is `with_suffix` again — the app's rule, unchanged.

    The redirect is for a **test run**, not for the app: a driver's drive keeps exactly the files the
    recorder wrote, and the store the reader builds for a text lap goes beside it, as it always has.
    """
    from laps import columns

    lap = tmp_path / "laps" / "lap_004.csv"
    lap.parent.mkdir(parents=True)
    lap.write_text("t_s\n1\n", encoding="utf-8")
    monkeypatch.delenv("SIMCOACH_STATE_ROOT")
    assert columns.store_path(lap) == lap.with_suffix(".colz"), columns.store_path(lap)
    # a record's own path is itself, with or without the setting
    monkeypatch.setenv("SIMCOACH_STATE_ROOT", str(conftest.STATE_ROOT))
    assert columns.store_path(lap.with_suffix(".colz")) == lap.with_suffix(".colz")
    # and with the setting, a store built from text goes to the run's own folder — the same answer
    # on the development PC (whose TMPDIR is inside the app folder) and on the rig (whose is not)
    assert columns.store_path(lap).is_relative_to(conftest.STATE_ROOT), columns.store_path(lap)


# ------------------------------------------------------- E. the root is this process's (`-n auto`)
def test_the_root_of_this_process_is_named_after_its_worker() -> None:
    """A worker's root is the run's with the worker's id on the end; a serial run's has none.

    What the rest of this file leans on. `conftest.STATE_ROOT` is the folder every store of *this
    process* is written to, and under `-n auto` that has to be one folder per worker or two workers
    share a page mark, a claim and every measured grid — the failure v0.3.31's single root was
    designed against, one process further out.

    The environment is checked against the process on purpose: `PYTEST_XDIST_WORKER` is set by xdist
    in a worker and inherited by **everything the worker starts**, so it answers "was I started by a
    worker", not "am I a worker". `conftest.WORKER` is `config.workerinput`, which only a process
    xdist itself started has; the nested run in claim F is the case where the two disagree.
    """
    from core import state

    assert state.state_root() == conftest.STATE_ROOT, state.state_root()
    if conftest.WORKER:
        assert os.environ.get("PYTEST_XDIST_WORKER") == conftest.WORKER, (
            f"this process is worker {conftest.WORKER!r} and its environment says "
            f"{os.environ.get('PYTEST_XDIST_WORKER')!r}")
        assert conftest.STATE_ROOT.name.endswith("-" + conftest.WORKER), conftest.STATE_ROOT
    else:
        assert "-gw" not in conftest.STATE_ROOT.name, conftest.STATE_ROOT
    # the install's own `.cache` is never this run's root, worker or not: that folder is the rig's
    assert conftest.STATE_ROOT != REPO / ".cache", conftest.STATE_ROOT
    assert not conftest.STATE_ROOT.is_relative_to(REPO / ".cache"), conftest.STATE_ROOT


def test_an_inherited_worker_id_does_not_hand_a_subprocess_its_parents_root(tmp_path) -> None:
    """The rule behind claim E, pinned where it can be: `conftest.worker_root`.

    Two processes, two answers, and the second is the one that would have been a disaster. A pytest a
    test starts inherits `PYTEST_XDIST_WORKER` **and** `SIMCOACH_STATE_ROOT` from the worker that
    started it — that is what an environment is — so a conftest that believed either would hand the
    subprocess its parent's stores, and the subprocess's `pytest_sessionfinish` would delete the
    directory the parent is still writing into. `config.workerinput` exists only in a process xdist
    started, which is why `pytest_configure` asks that and not the variable.
    """
    made: list[str] = []

    def make() -> str:
        made.append(str(tmp_path / f"fresh{len(made)}"))
        return made[-1]

    parent = str(tmp_path / "simcoach-state-abc123")
    # a worker of a run: the run's root with its id on the end, and nothing new created
    assert conftest.worker_root("gw3", parent, make) == Path(parent + "-gw3")
    assert made == [], made
    # a worker whose controller named nothing still gets a name that says which worker it is
    assert conftest.worker_root("gw7", "", make).name.endswith("-gw7"), made
    # a pytest started by a test: no worker id, so a root of its own — not the parent's, not its -gwN
    subprocess_root = conftest.worker_root("", parent, make)
    assert str(subprocess_root) == made[-1], (subprocess_root, made)
    assert subprocess_root != Path(parent) and subprocess_root != Path(parent + "-gw3")


def _named_path(line: str) -> Path:
    """The path a `differences` line names, read as a `Path` — on **either** platform's separator.

    **The rig's failure, v0.3.34 item 6** (`pytest-covering-rerun-failed-v0.3.34.log`): `differences`
    writes `changed  <path>` with `str(path)`, so one write is `changed  C:\\…\\checkout\\.cache\\facts`
    on the rig and `changed  …/checkout/.cache/facts` here. This file asked whether a line **ended
    with** the literal `.cache/facts`, wrote it with `/`, and on Windows no line ever did: a run went
    red for a guard that had reported the write exactly right. `Path` reads both separators on the
    platform that has two, which is `conftest.differences`' own rule — a path is compared as a `Path`,
    never as a string prefix (v0.3.32, the same defect one place over).

    `\\` in a line `differences` wrote is always a separator: it comes from `str(Path)` of a path under
    the app folder, and no name in the app folder holds one. So reading the line back is a `Path` with the
    separators normalised, and the comparison is one rule on both platforms.
    """
    return Path(conftest.changed_path(line).replace("\\", "/"))


def test_a_rule_files_date_is_the_one_difference_a_worker_reports_and_does_not_fail(
        tmp_path, monkeypatch) -> None:
    """A moved-and-put-back date is not a leak; a store written into the app folder is.

    Proved on a tree of this test's own, because the real window is a moment long. `conftest.verdict`
    splits a difference into what a worker fails on and what it only reports, and the two tests that
    move a rule file's date (`test_g54_warm_claim.py`, `test_facts_version.py`) are exactly the
    second part: they move the file, read a fingerprint, and put the date back in a `finally`.
    Anything under `.cache` — the rig's finding — is never in the reported part, and neither is a file
    *added* to a source folder (that is a test writing into the app, not a date).

    The tree is the store **v0.3.35** keeps: `.cache/facts/<drive>-<hash>/` named by the drive's
    identity, every lap's records in one `facts.scb`, the drive's own `_drive.json` beside it. The two
    writes the rig found are staged in that shape — the container rewritten in place (the rig's "a
    `facts.scb` changed") and a file appearing in the folder — because those are what a test leaking
    into the app folder looks like now, and both must fail and never be reported as a date.
    """
    from laps import facts

    tree = tmp_path / "checkout"
    sources = tree / "core"
    sources.mkdir(parents=True)
    rule = sources / "rules.py"
    rule.write_text("RULES = 1\n", encoding="utf-8")
    #: the name is asked of the app, not written down here, so the tree goes on being the store the
    #: guard is about if the naming rule moves again
    store = (tree / ".cache" / "facts"
             / facts.drive_identity(tree / "sessions" / "2026-11-29_1400_ams2_test-ring_f-hit-g1"))
    store.mkdir(parents=True)
    container = store / "facts.scb"
    container.write_bytes(b"\x00" * 16)
    (store / "_drive.json").write_text("{}", encoding="utf-8")
    roots, dirs = (tree / ".cache",), (sources,)

    before = conftest.snapshot(roots, dirs)
    stamp = rule.stat().st_mtime_ns
    os.utime(rule, ns=(stamp, stamp + 5_000_000_000))          # the install's new mtime
    moved, _new = conftest.differences(before, conftest.snapshot(roots, dirs))
    assert moved and all(conftest.source_change(line, dirs) for line in moved), moved
    monkeypatch.setattr(conftest, "WORKER", "gw2", raising=True)   # the policy is the worker's
    fails, dates = conftest.verdict(moved, [], dirs)
    assert fails == [] and dates == moved, (fails, dates)
    # put back: the difference is gone, which is why the controller never sees it
    os.utime(rule, ns=(stamp, stamp))
    assert conftest.differences(before, conftest.snapshot(roots, dirs))[0] == []

    # a store written into the app folder is a failure, never a report
    (store / "another.json").write_text("{}", encoding="utf-8")
    written, _new = conftest.differences(before, conftest.snapshot(roots, dirs))
    fails, dates = conftest.verdict(written, [], dirs)
    # the file, and the folder whose mtime it moved: both are the rig's finding, neither is a date
    assert dates == [] and len(fails) == 2, (fails, dates)
    assert any(line.startswith("added") and _named_path(line).name == "another.json"
               for line in fails), fails
    assert any(line.startswith("changed") and _named_path(line) == store for line in fails), fails
    (store / "another.json").unlink()

    # the records rewritten in place — the rig's "a `facts.scb` changed" — is a change of a file inside
    # a store that was already there: the same finding, and never a reported date either
    settled = conftest.snapshot(roots, dirs)            # after the file above was removed again
    container.write_bytes(b"\x00" * 32)                 # one path, different bytes: a re-measured lap
    rewritten, _new = conftest.differences(settled, conftest.snapshot(roots, dirs))
    fails, dates = conftest.verdict(rewritten, [], dirs)
    assert dates == [] and len(fails) == 1, (fails, dates)
    assert _named_path(fails[0]) == container, fails

    # and a **new file** in a source folder is a write, not a date
    (sources / "extra.py").write_text("x = 1\n", encoding="utf-8")
    added, _new = conftest.differences(before, conftest.snapshot(roots, dirs))
    fails, dates = conftest.verdict(added, [], dirs)
    assert any(_named_path(line).name == "extra.py" for line in fails), (fails, dates)
    assert all("extra.py" not in line for line in dates), dates


def test_a_windows_differences_line_names_the_same_store_as_a_posix_one(monkeypatch) -> None:
    """The rig's failure (v0.3.34 item 6) reproduced where a POSIX box can see it.

    What the rig printed (`pytest-covering-rerun-failed-v0.3.34.log`, `tests\\test_isolation.py:375`)::

        assert any(line.startswith("changed") and line.endswith(".cache/facts") for line in fails)
        AssertionError: ['changed  C:\\…\\checkout\\.cache\\facts',
                         'added    C:\\…\\checkout\\.cache\\facts\\another.json']

    The guard was right — the write was reported, as the added file **and** as the folder whose time
    it moved — and the check was a string suffix written with `/`. `differences` renders a path with
    `str(path)`, so the rig's line ends `\\.cache\\facts` and the test could never pass there. The test
    itself cannot fail here for that reason (on Linux the two renderings are the same character), so
    the rig's own two paths are handed to the real `differences` here, rendered the way Windows
    renders them, and read back with `Path`: that is the comparison the fixed test uses, and the one
    that holds on both platforms.
    """
    from laps import facts

    #: the rig's own folder, from the log's tmp_path
    checkout = Path("C:/Users/driver/AppData/Local/Temp/pytest-of-driver/pytest-103/"
                    "test_a_rule_files_date_is_the_0/checkout")
    store = (checkout / ".cache" / "facts"
             / facts.drive_identity(checkout / "sessions" / "2026-11-29_1400_ams2_test-ring_f-hit-g1"))
    windows = str(store).replace("/", "\\")           # `str(Path)` on Windows: the rig's line

    changed, new_drives = conftest.differences({windows: (1, 2, "dir")}, {windows: (1, 3, "dir")})
    assert new_drives == [] and changed == [f"changed  {windows}"], (changed, new_drives)

    #: the rig's check, on the rig's line: a suffix written with `/` never matches it — the failure
    assert not changed[0].endswith(".cache/facts"), changed[0]
    #: and the rule the fixed test follows: the line's path is read as a `Path`, separators and all
    assert _named_path(changed[0]) == store, (_named_path(changed[0]), store)
    assert conftest.source_change(changed[0]) is False, (
        "a store under `.cache` is the rig's finding, never the rule file's date")
    #: and the worker **did** report it: on the rig the policy was right and the run was red for the
    #: reader, so what the policy says about the rig's own line is asserted rather than assumed
    monkeypatch.setattr(conftest, "WORKER", "gw2", raising=True)   # the policy is the worker's
    assert conftest.verdict(changed, new_drives, ()) == (changed, []), (
        "a store the rig wrote into the app folder is a failure of the run, never a reported date")


# --------------------------------------------- F. two workers cannot see each other's stores
@pytest.mark.parametrize("label", ["first", "second"])
def test_a_worker_cannot_read_another_workers_stores(label, tmp_path) -> None:
    """One worker of the nested run claim F starts: write a store, then read nothing of the other's.

    Skipped unless claim F's run asked for it (`SIMCOACH_M1_REPORTS`), which is also what keeps this
    test from running in the whole suite where the other parametrisation may be in another worker of
    a different run: a barrier between two processes has one meaning and it is the nested run's.

    The store is real — the page mark a sweep publishes, `core.warm.page_started`, the file the rig
    found holding pytest's own pid — plus one record named by this process's pid under the facts
    directory the app keeps. Both are at the **same relative path** in every root, which is the whole
    point: two workers that shared a root would overwrite each other's mark and see each other's
    pid, and each assertion below is one way of saying they do not.
    """
    directory = os.environ.get("SIMCOACH_M1_REPORTS", "").strip()
    if not directory:
        pytest.skip("only meaningful inside the two-worker run this file starts (claim F)")
    from core import state, warm
    from laps import facts

    root = conftest.STATE_ROOT
    assert state.state_root() == root, state.state_root()
    assert conftest.WORKER, "the nested run did not start this test in an xdist worker"
    warm.page_started(f"isolation, {conftest.WORKER}", folder=tmp_path)
    mark = warm.page_path()
    payload = json.loads(mark.read_text(encoding="utf-8"))
    assert payload["pid"] == os.getpid(), payload
    assert mark.parent.parent == root / ".cache", mark
    facts.directory().mkdir(parents=True, exist_ok=True)
    mine = facts.directory() / f"worker-{os.getpid()}.json"
    mine.write_text(json.dumps({"pid": os.getpid(), "worker": conftest.WORKER}), encoding="utf-8")

    report = Path(directory) / f"{label}.json"
    report.write_text(json.dumps({
        "worker": conftest.WORKER, "pid": os.getpid(), "root": str(root), "mark": payload,
        "store": str(mine.relative_to(root)),
        "listing": sorted(str(path.relative_to(root)) for path in root.rglob("*")),
    }), encoding="utf-8")

    # wait for the other worker's report, then check the other direction on this side
    other = None
    for _ in range(400):                                     # 20 s, and then it is a finding
        others = [path for path in Path(directory).glob("*.json") if path != report]
        if others:
            other = json.loads(others[0].read_text(encoding="utf-8"))
            break
        time.sleep(0.05)
    assert other is not None, (
        f"worker {conftest.WORKER} never saw the other worker's report: the two parametrisations "
        f"did not run in two workers of the nested `-n 2` run, so two workers' stores were not proved")
    assert other["root"] != str(root), (
        f"worker {conftest.WORKER} and worker {other['worker']} share the root {root}: the whole "
        f"per-worker indirection is not in force")
    assert other["pid"] != os.getpid(), other
    mine_listing = sorted(str(path.relative_to(root)) for path in root.rglob("*"))
    assert other["store"] not in mine_listing, (
        f"worker {conftest.WORKER} can see worker {other['worker']}'s store in its own root: "
        f"{other['store']} in {mine_listing}")
    assert not (root / other["store"]).exists(), root / other["store"]
    assert str(other["pid"]) not in json.dumps(mine_listing), (
        f"worker {other['worker']}'s pid ({other['pid']}) is in worker {conftest.WORKER}'s root "
        f"{root}: the two are writing the same folder")


def test_two_workers_cannot_see_each_others_stores(tmp_path) -> None:
    """Claim F: a nested `-n 2` run, and the two workers in it prove the stores are apart.

    `tests/conftest.py` gives every worker its own root, and `test_a_worker_cannot_read_another_workers_stores`
    is only a claim until two *real* worker processes have tried to read each other. This starts them
    — the same interpreter, the same `tests/`, `-n 2` and one nodeid — and reads back the two reports
    the workers wrote. Four things are asserted here that a single process cannot:

    * the two tests ran in **two different workers** (a nested run that put both in one would prove
      nothing, and says so by name);
    * their roots are different, and each one's name is the run's with its own worker's id;
    * neither worker's pid appears anywhere under the other's root (proved inside each worker, from
      the side that can see it);
    * both roots are **gone** when the run is: the controller's root and each worker's are removed by
      the process that made them, so `-n auto` leaves nothing in TMPDIR. Before v0.3.35 each run
      created one root per worker plus the controller's and removed only the ones a test ran in.
    """
    reports = tmp_path / "reports"
    reports.mkdir()
    environment = dict(os.environ, SIMCOACH_M1_REPORTS=str(reports),
                       PYTHONPATH=str(REPO) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    run = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-n", "2", TWO_WORKERS]
    started = time.monotonic()
    process = subprocess.run(run, cwd=str(REPO), env=environment, text=True,
                             encoding="utf-8", errors="replace", capture_output=True, timeout=300)
    took = time.monotonic() - started
    said = (process.stdout or "") + (process.stderr or "")
    assert process.returncode == 0, (
        f"the nested `-n 2` run of {TWO_WORKERS} failed ({took:.1f} s):\n{said[-4000:]}")
    found = sorted(reports.glob("*.json"))
    assert len(found) == 2, (
        f"the nested run wrote {len(found)} report(s) ({[path.name for path in found]}) instead of "
        f"two:\n{said[-2000:]}")
    first, second = (json.loads(path.read_text(encoding="utf-8")) for path in found)
    assert first["worker"] != second["worker"], (
        f"both workers were {first['worker']}: the nested run did not distribute the two "
        f"parametrisations, so nothing here proves anything")
    assert first["root"] != second["root"], (first["root"], second["root"])
    for mine, other in ((first, second), (second, first)):
        assert mine["root"].endswith("-" + mine["worker"]), (
            f"worker {mine['worker']}'s root is {mine['root']}: the run's root with the worker's id "
            f"on the end is the rule")
        assert other["store"] not in mine["listing"], (other["store"], mine["listing"])
        assert str(other["pid"]) not in json.dumps(mine["listing"]), (other["pid"], mine["listing"])
        assert not Path(mine["root"]).exists(), (
            f"worker {mine['worker']}'s root was left behind: {mine['root']}")
    print(f"\n[isolation] two workers, roots {first['root']} and {second['root']}, {took:.1f} s")


# ------------------------- G. a rule file's date another worker holds (a known hazard, `-n auto`)
def test_a_worker_holds_a_rule_files_date(tmp_path) -> None:
    """Claim G, holder: move `core/state.py`'s date for as long as the other worker is looking.

    Skipped unless claim G's run asked for it (`SIMCOACH_M1_DATES`), the same rule as claim F's inner
    tests: it only means something beside a worker that is running the guard.

    The move is **exactly what `tests/test_facts_version.py:228` does** to every rule file (and
    `test_g54_warm_claim.py` to four of them): set the mtime, prove a stored answer is keyed on a rule
    version and not on a file date, put it back in a `finally`. In one process nothing can see the
    moved value but the test itself. On `-n auto` another worker's guard snapshots those files
    whenever it likes, and *that* is the hazard: a run that failed there would fail with every test
    green, for a difference the run itself disproves a moment later.
    """
    directory = os.environ.get("SIMCOACH_M1_DATES", "").strip()
    if not directory:
        pytest.skip("only meaningful inside the two-worker run this file starts (claim G)")
    assert conftest.WORKER, "the nested run did not start this test in an xdist worker"
    directory = Path(directory)
    deadline = time.monotonic() + 20
    while not (directory / "start").exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert (directory / "start").exists(), (
        f"worker {conftest.WORKER} waited for the other worker's `start` and it never came: the two "
        f"inner tests did not run in two workers, so the hazard was not staged")
    stamp = RULE_FILE.stat().st_mtime_ns
    try:
        os.utime(RULE_FILE, ns=(stamp, stamp + 5_000_000_000))
        (directory / "held").write_text(json.dumps({"worker": conftest.WORKER, "pid": os.getpid(),
                                                    "rule": str(RULE_FILE)}), encoding="utf-8")
        deadline = time.monotonic() + 20
        while not (directory / "checked").exists() and time.monotonic() < deadline:
            time.sleep(0.02)
    finally:
        os.utime(RULE_FILE, ns=(stamp, stamp))
    (directory / "restored").write_text(json.dumps({"worker": conftest.WORKER, "pid": os.getpid(),
                                                    "stamp": stamp}), encoding="utf-8")


def test_the_guard_reports_a_date_another_worker_holds(tmp_path) -> None:
    """Claim G, checker: run the guard while another worker holds a rule file's date.

    What it asserts is the policy `-n auto` needs, in two live processes rather than on a synthetic
    tree: **the difference is reported and nothing fails.** The controller of the run is the only
    process that may fail on a `SOURCE_DIRS` date — it snapshots before the first worker starts and
    compares after the last one is gone, when every `finally` has put every date back — so a worker
    that failed here would be reddening a run for a write that has already been undone.
    """
    directory = os.environ.get("SIMCOACH_M1_DATES", "").strip()
    if not directory:
        pytest.skip("only meaningful inside the two-worker run this file starts (claim G)")
    assert conftest.WORKER, "the nested run did not start this test in an xdist worker"
    directory = Path(directory)
    (directory / "start").write_text(json.dumps({"worker": conftest.WORKER, "pid": os.getpid()}),
                                     encoding="utf-8")
    deadline = time.monotonic() + 20
    while not (directory / "held").exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert (directory / "held").exists(), (
        f"worker {conftest.WORKER} waited for the other worker's `held` and it never came")
    fails, dates = conftest.verdict(*conftest.settled(conftest.BEFORE))
    #: released before the assertions: the holder waits for this file, and an assertion that fails
    #: first would leave it holding the date until its own 20 s deadline
    (directory / "checked").write_text("1", encoding="utf-8")
    (directory / "report").write_text(json.dumps({"worker": conftest.WORKER,
                                                  "fails": fails, "dates": dates}), encoding="utf-8")
    assert not fails, conftest.report(fails, [])
    assert dates, ("the guard saw no difference at all: the other worker's window was missed, so this "
                   "run proved nothing about the hazard")
    assert any(str(RULE_FILE) in line for line in dates), dates
    assert all(conftest.source_change(line) for line in dates), dates


def test_a_rule_files_date_held_by_another_worker_is_reported_and_never_fails_run(tmp_path) -> None:
    """Claim G, the good shape: two real workers, one holding a rule file's date, the run is green.

    `tests/test_facts_version.py` moves every rule file's mtime and restores it in a `finally`, and
    `tests/conftest.py`'s guard reads those mtimes in **every** process — so on `-n auto` one worker's
    window is another worker's snapshot, and a session-level failure there would be a run that is red
    with every test green. Per-worker state roots do not touch this: the files are the app folder's.

    What is asserted: the nested `-n 2` run of the two inner tests **exits 0**; the checker's worker
    *did* see the date (`dates` non-empty, the rule file named in it) and failed nothing; the holder
    restored the date; and the two ran in different workers. The last assertion is the run's own
    summary of the design: `conftest.verdict` is what decides, and a worker's part of it is a report.
    """
    directory = tmp_path / "dates"
    directory.mkdir()
    before = RULE_FILE.stat().st_mtime_ns
    environment = dict(os.environ, SIMCOACH_M1_DATES=str(directory),
                       PYTHONPATH=str(REPO) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    run = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-n", "2", *DATE_WORKERS]
    started = time.monotonic()
    process = subprocess.run(run, cwd=str(REPO), env=environment, text=True, encoding="utf-8",
                             errors="replace", capture_output=True, timeout=300)
    took = time.monotonic() - started
    said = (process.stdout or "") + (process.stderr or "")
    assert process.returncode == 0, (
        f"the nested `-n 2` run of claim G failed ({took:.1f} s): a rule file's date held by one "
        f"worker must be reported and never fail a worker:\n{said[-4000:]}")
    report = json.loads((directory / "report").read_text(encoding="utf-8"))
    held = json.loads((directory / "held").read_text(encoding="utf-8"))
    assert (directory / "checked").exists() and (directory / "restored").exists(), (
        f"the two inner tests did not both finish:\n{sorted(p.name for p in directory.iterdir())}")
    assert report["worker"] != held["worker"], (
        f"both inner tests ran in worker {report['worker']}: the nested run did not distribute them, "
        f"so nothing here proves anything")
    assert report["fails"] == [], report["fails"]
    assert report["dates"] and any(str(RULE_FILE) in line for line in report["dates"]), report
    assert RULE_FILE.stat().st_mtime_ns == before, (
        f"the holder did not restore {RULE_FILE}'s date: {RULE_FILE.stat().st_mtime_ns} against "
        f"{before}")
    print(f"\n[isolation] {report['worker']} saw {len(report['dates'])} date(s) held by "
          f"{held['worker']} and failed nothing, {took:.1f} s")


def test_the_suite_refuses_during_a_recording_and_waits_for_a_warm_up(monkeypatch) -> None:
    """The guard stays fatal; the **precondition** keeps it honest, and it has no clock (v0.3.34).

    Three rules, and they are the whole policy: **wait** while the warm-up is moving (however long it
    takes — the driver's "no time limits on tests"), **refuse at once** during a recording (a drive does
    not end), and **refuse when progress stops**, because a warm-up that is working is not the same thing
    as one that has silently died.
    """
    import conftest

    monkeypatch.setattr(conftest, "app_writing_reason", lambda: None)
    assert conftest.wait_for_a_quiet_app(stall_s=0.0, say=lambda _line: None) is None

    monkeypatch.setattr(conftest, "app_writing_reason", lambda: "a session is being recorded (x)")
    said = conftest.wait_for_a_quiet_app(stall_s=30.0, say=lambda _line: None)
    assert said and "stop the session" in said, said
    assert "did not finish" not in said and "not moved" not in said, "a recording is refused, never waited"

    #: a warm-up that keeps moving is waited for **without any limit**: the clock here is frozen, and the
    #: answer still comes from progress
    calls = {"n": 0}

    def moving():
        calls["n"] += 1
        return "a warm-up is running (pid 1)" if calls["n"] < 5 else None

    monkeypatch.setattr(conftest, "app_writing_reason", moving)
    monkeypatch.setattr(conftest, "_redo_progress", lambda: (calls["n"], 93))
    monkeypatch.setattr(conftest.time, "monotonic", lambda: 0.0)
    monkeypatch.setattr(conftest.time, "sleep", lambda _s: None)
    said: list[str] = []
    assert conftest.wait_for_a_quiet_app(stall_s=1.0, say=said.append) is None
    assert any("warm-up" in line and "of 93" in line for line in said), said
    assert any("finished" in line for line in said), said

    #: the same warm-up, standing still: refused, with the number it is stuck on
    monkeypatch.setattr(conftest, "app_writing_reason", lambda: "a warm-up is running (pid 1)")
    monkeypatch.setattr(conftest, "_redo_progress", lambda: (7, 93))
    monkeypatch.setattr(conftest, "APP_STALL_S", 0.0)
    said = conftest.wait_for_a_quiet_app(say=lambda _line: None)
    assert said and "not moved" in said and "7 of 93" in said, said


def test_a_new_folder_under_the_install_s_cache_fails_the_run() -> None:
    """The driver's condition on d366f6b (v0.3.35): with identity keys a copied drive shares its store,
    so a test that reads a **real** drive with the install's root would write into the real `.cache`. The
    guard must fail that, for a folder as much as for a file.

    The 1 690 folders the rig found for one test drive are proof this happened; the two questions here are
    whether the guard *sees* an added folder under `.cache` and whether it fails a run for it.
    """
    from conftest import differences, verdict

    cache = conftest.REPO / ".cache" / "facts"
    before = {str(cache): (1, 1, "dir")}
    after = {str(cache): (1, 2, "dir"), str(cache / "2026-01-01_0000_ams2_test-ring_f-hit-g1-abc123"):
             (1, 3, "dir")}
    changed, new_drives = differences(before, after)
    assert changed, "an added folder under the install's .cache was not seen at all"
    fails, _reported = verdict(changed, new_drives)
    assert fails == changed, "a new folder under the install's .cache did not fail the run"
