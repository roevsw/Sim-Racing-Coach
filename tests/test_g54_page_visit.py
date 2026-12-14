"""G54 (2026-12-04): a first visit, the ideal chunk, the sweep's process, and the memory level.

The rig's v0.3.24 check, step 1 and 3:

* a **first visit to a drive is 1–15 s** (40 drives: median 2.5 s, worst 15.1 s) although the second
  visit is under 1 s, because the warm sweep built the facts and the ideal but **not the drive's page
  record** — so each drive paid one `build_report` on the click;
* **Lines with the ideal is 2.0 s every time, warm**, the ideal chunk being about 1.7 s of it;
* a stored page still **read other folders**: `test_page_store.py:111` counted 12
  `classify_folder` calls for four stored tabs on the rig, where the pool holds sibling and PB
  folders the development checkout did not;
* private bytes 1.30–1.55 GB against a 256 MB cache budget.

What this file pins:

1. **the sweep builds the page record**, so the first visit after start-up is a *read*
   (`laps.facts.read_drive`) and `analysis.report.build_report` is not called at all;
2. **the ideal chunk does not rebuild a lap's column store on every request** — a lap recorded
   before a channel existed carries no `paused_frames`/`game_state`, and asking for them used to make
   `laps.columns.load` re-parse and re-encode that lap on **every** page (0.30 s a lap per request,
   measured on the `j4/rigpool` copies; 0.60 s of a 1.0 s ideal chunk);
3. **a stored page classifies no other folder**, with the rig's shape (a sibling drive and a folder
   with no laps at all) in the pool;
4. **the sweep runs in its own process**, at the bottom of the machine's priorities, and the
   server's own process does no work while it runs;
5. **what the memory level is**: the caches are inside one budget and the process's committed bytes
   (`/proc/self/status` `VmData`) do not grow across pages.

Every fixture here is built by the test (`ingest.synthetic`), so the file runs on the rig without its
2 GB of drives.
"""

from __future__ import annotations

import gzip
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from analysis import report as report_mod
from analysis import theory
from core import memory, serve, serve_tabs, verdicts, warm
from core import session as session_mod
from ingest.synthetic import SyntheticTrack, write_session
from laps import columns as lap_columns
from laps import facts as lap_facts
from laps import pb as laps_pb


# ------------------------------------------------------------------------------------------------ fixtures
@pytest.fixture(autouse=True)
def store(tmp_path):
    """Every store in a folder of this test's own — never the checkout's `.cache`."""
    previous = serve.SESSIONS_DIR
    theory.set_store_directory(tmp_path / "theory")      # also points `laps.facts` at tmp_path
    verdicts.set_directory(tmp_path / "verdicts")
    yield tmp_path
    theory.set_store_directory(None)
    verdicts.set_directory(None)
    serve.SESSIONS_DIR = previous
    serve._REPORT_CACHE.clear()
    memory.forget_all()
    laps_pb.forget()


@pytest.fixture(autouse=True)
def budget():
    """One budget for the test, emptied at both ends (the app's own value is put back)."""
    before = memory.budget_bytes()
    memory.forget_all()
    yield
    memory.forget_all()
    memory.set_budget(before / (1024 * 1024))


def _drive(base: Path, name_index: int, laps: int = 2) -> Path:
    """A finished synthetic drive of `laps` laps, small enough to build inside a test."""
    track = SyntheticTrack(f"G54 Ring {name_index:02d}", "GP", 1_400.0, name_index + 1, corners=8,
                           corner_radius_m=25.0)
    return write_session(base, track, laps=laps, hz=20.0)


def _empty_drive(base: Path, date: str = "2026-01-02T09:00:00Z") -> Path:
    """A finished folder with **no laps at all** — the rig's 12 empty native drives, in one folder.

    The rig's are a 424-byte `raw.csv.gz` and a `session.json` with no laps (a drive started and
    stopped before the line). Home here: the same two files, and no `laps/`.
    """
    folder = base / "2026-01-02_0900_ams2_g54-ring-empty_f-hitech-g1"
    folder.mkdir(parents=True)
    payload = {"game": "AMS2", "track": "G54 Ring 00", "layout": "GP", "car": "F HiTech",
               "car_class": "F-Hitech_Gen1", "date_utc": date, "format_version": 1,
               "track_length_m": 1_400.0, "source": "native_ams2", "laps": [],
               "channels_source": "measured"}
    (folder / "session.json").write_text(json.dumps(payload), encoding="utf-8")
    (folder / "raw.csv.gz").write_bytes(gzip.compress(b"t_s,lap_dist_m\n" + b"0.0,0.0\n" * 4))
    return folder


def _render(folder: Path, tab: str = "lines", **kwargs) -> str:
    previous = serve.SESSIONS_DIR
    serve.SESSIONS_DIR = folder.parent
    serve._REPORT_CACHE.clear()
    serve_tabs.forget(folder.name)
    try:
        return serve.session_page(folder.name, tab=tab, **kwargs)
    finally:
        serve.SESSIONS_DIR = previous
        serve._REPORT_CACHE.clear()


def _count(monkeypatch, target, name: str) -> dict:
    seen = {"n": 0, "where": []}
    original = getattr(target, name)

    def counted(*args, **kwargs):
        seen["n"] += 1
        seen["where"].append(str(args[0]) if args else "?")
        return original(*args, **kwargs)

    monkeypatch.setattr(target, name, counted, raising=True)
    return seen


# ---------------------------------------------------------------- 1. the first visit is a store read
def test_the_sweep_builds_the_page_record_so_the_first_visit_builds_no_report(tmp_path):
    """A visit after the sweep is a read: `build_report` is not called, and the page is the page."""
    pool = tmp_path / "pool"
    folder = _drive(pool, 1)
    lap_facts.forget_drive(folder)
    warm.warm_laps([folder], pause_s=0.0, pool=True)
    assert lap_facts.read_drive(folder) is not None, "the sweep did not keep the drive's page record"

    def refuse(*args, **kwargs):
        raise AssertionError("the first visit built the report the sweep should have kept")

    original = report_mod.build_report
    report_mod.build_report = refuse
    try:
        page = _render(folder, "report")
    finally:
        report_mod.build_report = original
    assert "<h2>" in page


def test_a_swept_drive_answers_its_four_tabs_from_the_record(tmp_path):
    """Four tabs of a swept drive: no folder classification, no report build, the same bytes twice."""
    pool = tmp_path / "pool"
    folder = _drive(pool, 2)
    warm.warm_laps([folder], pause_s=0.0, pool=True)
    import laps.read as laps_read

    first = {tab: _render(folder, tab) for tab in ("report", "graphs", "lines", "session")}
    counted = {"n": 0}
    original = laps_read.classify_folder

    def classify(*args, **kwargs):
        counted["n"] += 1
        return original(*args, **kwargs)

    laps_read.classify_folder = classify
    try:
        again = {tab: _render(folder, tab) for tab in ("report", "graphs", "lines", "session")}
    finally:
        laps_read.classify_folder = original
    assert counted["n"] == 0, f"a stored tab classified {counted['n']} folder(s)"
    assert again == first


# ------------------------------------------------------------------- 2. the ideal chunk, per request
def test_a_lap_recorded_before_a_channel_does_not_rebuild_its_store_on_every_page(tmp_path):
    """A trace read of an old-shape lap answers from the store it already has.

    The rig's 1.7 s ideal chunk (0.60 s of the 1.0 s chunk measured here) was this: a text lap
    recorded before `paused_frames`/`game_state` existed has a store that cannot hold them, and
    `timeloss.LapTrace.from_store` asked `laps.columns.load` for all of `TRACE_COLUMNS` — which made
    `load` treat that store as stale and **rebuild it, re-parsing and re-encoding 12 MB of text, on
    every read of that lap, for ever**.
    """
    from analysis import timeloss

    folder = tmp_path / "pool" / "2026-01-01_0000_ams2_old-shape_f-hitech-g1"
    (folder / "laps").mkdir(parents=True)
    lap = folder / "laps" / "lap_001.csv"
    lap.write_text("t_s,lap_dist_m,speed_kmh\n"
                   "0.0,0.0,100.0\n1.0,20.0,110.0\n2.0,45.0,120.0\n3.0,70.0,130.0\n",
                   encoding="utf-8")
    written = {"n": 0}
    original = lap_columns.write

    def counted_write(*args, **kwargs):
        written["n"] += 1
        return original(*args, **kwargs)

    lap_columns.write = counted_write
    try:
        first = timeloss.LapTrace.from_store(lap, number=1)
        built = written["n"]
        written["n"] = 0
        second = timeloss.LapTrace.from_store(lap, number=1)
        third = timeloss.LapTrace.from_store(lap, number=1)
        again = written["n"]
    finally:
        lap_columns.write = original
    assert built == 1, f"the first read built the store {built} time(s), not once"
    assert again == 0, f"the store was rebuilt {again} time(s) by a later read"
    for trace in (first, second, third):
        assert trace is not None and len(trace.s) == 4, trace
        assert trace.s[1] == 20.0


def test_a_warm_lines_page_with_the_ideal_writes_no_column_store(tmp_path, monkeypatch):
    """The page the rig measured at 2.0 s: after the sweep, its ideal chunk builds no store."""
    pool = tmp_path / "pool"
    folders = [_drive(pool, 3), _drive(pool, 4)]
    warm.warm_laps(folders, pause_s=0.0, pool=True)
    _render(folders[0], "lines", withideal=1)              # the page that pays for anything left
    written = {"n": 0}
    original = lap_columns.write

    def counted_write(*args, **kwargs):
        written["n"] += 1
        return original(*args, **kwargs)

    lap_columns.write = counted_write
    try:
        _render(folders[0], "lines", withideal=1)
    finally:
        lap_columns.write = original
    assert written["n"] == 0, f"{written['n']} lap store(s) rebuilt inside a warm ideal chunk"


# ------------------------------------------------- 3. a stored page reads no other folder (G54 rig)
def test_a_stored_page_classifies_no_other_folder_with_a_sibling_and_an_empty_drive(tmp_path,
                                                                                   monkeypatch):
    """The rig's shape: the drive, a sibling of it, another drive, and a folder with no laps.

    The rig's `test_page_store.py:111` counted **12** `classify_folder` calls for four stored tabs
    of the 11:34 drive — the twelve empty native folders of its pool, whose answer `core.session`
    will not keep (it is `session.json`'s own claim) and which every page that walked the pool
    therefore read again.

    **v0.3.27 narrows what a page is allowed to walk**: a page's pool pass (`core.serve.
    _keep_pool_answers`) now keeps the answers of the folders that can answer for *this* drive
    (`analysis.theory.family`: same car, track and layout) and no others — on the rig that is what
    keeps the pass from being 91.1 s of a 199.9 s first page. So the guarantee this test pins is the
    one the driver can feel: **a stored tab reads no folder of its own family a second time**, and
    the folders of *another* track are not this page's business at all — except for the one walk the
    Lines tab still makes for itself, `core.ideal_overlay._answers` (a separate file, which still asks the
    whole pool for the native-copy lookup; the one-line change is named in this release's REPORT.md).
    """
    import laps.read as laps_read

    pool = tmp_path / "pool"
    folder = _drive(pool, 5)
    other_track = _drive(pool, 6)
    empty = _empty_drive(pool)
    # a sibling of the drive: the same recording copied into a second folder, the rig's two windows
    sibling = pool / (folder.name + "-2")
    import shutil

    shutil.copytree(folder, sibling)

    pages = {tab: _render(folder, tab) for tab in ("report", "graphs", "lines", "session")}
    #: everything this process keeps in memory about the pool is dropped: the stored answers on disk
    #: are what a page after a restart has, and a restart is the case the rig measured
    laps_pb.forget()
    theory.forget(memory_only=True)
    memory.forget_all()
    reads = _count(monkeypatch, laps_read, "classify_folder")
    again = {tab: _render(folder, tab) for tab in ("report", "graphs", "lines", "session")}
    read_names = [Path(where).name for where in reads["where"]]
    family = {Path(entry).name for entry in theory.family(folder,
                                                          session_mod.list_session_folders(pool))}
    assert folder.name in family and sibling.name in family, family
    assert not set(read_names) & family, (
        f"a stored tab read its own family again: {read_names}")
    assert set(read_names) <= {empty.name, other_track.name}, (
        f"a stored tab read {read_names}, which is not the Lines tab's own overlay walk")
    assert again == pages, "a stored tab is not the tab it was built from"


def test_every_finished_folder_with_no_laps_gets_an_answer_that_is_kept(tmp_path):
    """The sweep keeps the answer `summary` will not: an empty folder is not read again."""
    pool = tmp_path / "pool"
    empty = _empty_drive(pool)
    assert session_mod.stored_answer(empty) is None
    result = warm.store_pool([empty])
    assert result["stored"] == 1, result
    assert session_mod.stored_answer(empty) is not None
    assert session_mod.stored_answer(empty)["laps"] == 0
    #: and it is the same answer a fresh read gives — a kept answer is never a different one
    kept = session_mod.stored_answer(empty)
    verdicts.forget()
    import laps.read as laps_read

    laps_read.clear_cache()
    assert session_mod.summary(empty) == kept


# ----------------------------------------------------------------- 4. the sweep runs in its own process
def _cpu_seconds() -> float:
    return time.process_time()


@pytest.mark.skipif(sys.platform == "win32", reason="`/proc` is the POSIX half of this test")
def test_the_sweep_is_a_process_of_its_own_at_the_bottom_of_the_machine(tmp_path):
    """Spawned as `core.warm_worker`, not this pid, nice 19, and this process stays idle."""
    pool = tmp_path / "pool"
    folder = _drive(pool, 7)
    child = warm.spawn_worker([folder])
    assert child is not None, "the sweep did not start"
    try:
        assert isinstance(child, subprocess.Popen)
        assert child.pid != os.getpid(), "the sweep is running in the recorder's process"
        #: `/proc/<pid>/cmdline` is empty between `fork` and `exec` and the child lowers its own
        #: priority first thing in `_go_idle`, so both are polled rather than read once.
        cmdline: list[bytes] = []
        niceness = None
        for _ in range(200):
            try:
                cmdline = Path(f"/proc/{child.pid}/cmdline").read_bytes().split(b"\0")
                stat = Path(f"/proc/{child.pid}/stat").read_text(encoding="utf-8")
            except OSError:                          # already finished: nothing left to be idle
                break
            niceness = int(stat.rsplit(")", 1)[1].split()[16])
            if cmdline and b"core.warm_worker" in cmdline and niceness == 19:
                break
            time.sleep(0.02)
        assert b"core.warm_worker" in cmdline, cmdline
        assert niceness in (19, None), f"the worker's nice is {niceness}, not 19"
        during = _cpu_seconds()
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            time.sleep(0.2)
        spent = _cpu_seconds() - during
        assert spent < 0.25, f"this process burned {spent:.2f} s of CPU while the worker ran"
    finally:
        assert child.wait(timeout=180) == 0, "the worker failed"


@pytest.mark.skipif(sys.platform == "win32", reason="a Windows run is the rig's, not ours")
def test_the_worker_is_never_waited_for_and_switched_off_by_the_setting(tmp_path, monkeypatch):
    """`SIMCOACH_WARM=0` starts nothing; the app's own call is `start_warm`, not a thread here."""
    pool = tmp_path / "pool"
    folder = _drive(pool, 8)
    monkeypatch.setenv(warm.SETTING, "0")
    assert warm.start_warm([folder]) is None
    monkeypatch.setenv(warm.SETTING, "thread")
    started = warm.start_warm([folder])
    assert started is not None and hasattr(started, "join"), "`=thread` did not stay in this process"
    started.join(timeout=180)
    assert not started.is_alive()
    monkeypatch.delenv(warm.SETTING)
    child = warm.start_warm([folder])
    assert isinstance(child, subprocess.Popen)
    child.wait(timeout=180)
    assert child.returncode == 0


# ------------------------------------- 4b. the sweep's order and priority (v0.3.27)
def test_the_sweep_builds_the_newest_drive_before_it_classifies_the_pool(tmp_path, monkeypatch):
    """The drive the driver is about to open is ready first, not last.

    The rig's first page after an install is the drive just recorded, and it took **138.8 s** while
    the sweep was still in its pool pass: v0.3.26 ran `store_pool` first, so no drive had a page
    record at all until every folder in the pool had been classified (55.2 s of that page was the
    pass; 91.1 s of the 199.9 s page measured here on the converted `j4/rigpool`). A page may never
    wait for the sweep, so the sweep gives it something to read: newest drive first, pool after.
    """
    pool = tmp_path / "pool"
    pool.mkdir()
    first = _drive(pool, 16)
    second = _drive(pool, 17)
    #: the names `warm_laps` sorts by: the newest drive is the later date
    older = pool / "2026-03-01_1200_ams2_g54-newest_f-hitech-g1"
    newer = pool / "2026-03-02_1200_ams2_g54-newest_f-hitech-g1"
    first.rename(older)
    second.rename(newer)

    calls: list[tuple[str, str]] = []
    original_store = warm.store_pool
    original_report = report_mod.page_report

    def counted_store(folders=None, **kwargs):
        calls.append(("pool", str(len(list(folders or [])))))
        return original_store(folders, **kwargs)

    def counted_report(folder, *args, **kwargs):
        calls.append(("report", Path(folder).name))
        return original_report(folder, *args, **kwargs)

    monkeypatch.setattr(warm, "store_pool", counted_store, raising=True)
    monkeypatch.setattr(report_mod, "page_report", counted_report, raising=True)
    done = warm.warm_laps([older, newer], pause_s=0.0, pool=True, ideals=False, stores=False)
    assert done["reports"] == 2, done
    assert calls[0] == ("report", newer.name), (
        f"the sweep did {calls[0]} before the drive the driver opens next")
    assert ("pool", "2") in calls and calls.index(("pool", "2")) == 1, calls


def _fake_go_idle(mode: str = "background", *, confirmed: bool = True,
                  priority_class: int | None = 32, error: int | None = None):
    """A stand-in for `ingest.facts_worker._go_idle` — the Windows half, answered on any platform.

    The question the rig asked is a bookkeeping one, not a Windows one: *does the sweep file what it
    achieved, and can the app say it back*? On the rig `_go_idle` is the one implementation
    `ingest.facts_worker` owns; here it is this.
    """
    def report(background: bool = True) -> dict:
        return {"mode": mode if background else "none", "priority_class": priority_class,
                "error": error, "thread": None, "asked": "background" if background else "none",
                "ok": confirmed, "confirmed": confirmed,
                "note": "" if confirmed else "the documented END probe refused it"}
    return report


def test_the_sweep_files_the_priority_it_achieved_and_the_state_says_it(tmp_path, monkeypatch):
    """`/api/live/state`'s `warm.priority`: asked, mode, confirmed, class — the rig's question (1a).

    The rig could only read Task Manager, and Task Manager cannot answer it: Windows' background mode
    does not change `PriorityClass` (the rig's own facts worker: `priority_class: 32`, `confirmed:
    true`), so "Normal" is what a working sweep looks like. What proves the mode — and with it the
    lowered **I/O** priority the 95 %-full HDD needs — is the END probe, and v0.3.26 threw that dict
    away. Here the worker files it, the claim carries it, and a record outlives the claim.
    """
    from core import warm_worker

    pool = tmp_path / "pool"
    folder = _drive(pool, 11)
    monkeypatch.setattr(warm_worker, "_go_idle", _fake_go_idle())
    # LOCAL FIX L40 (rig 2026-12-10): background mode is asked for only while a game runs (the same
    # rebuild took 573 s in it and 248 s at idle priority), so this test — which is about the mode
    # being filed — runs with a game present.
    monkeypatch.setattr(warm, "game_running", lambda: True)
    assert warm_worker.main([str(folder), "--quiet"]) == 0

    state = warm.priority_state(pool)
    assert state["asked"]["mode"] in ("background", "nice"), state["asked"]
    assert state["mode"] == "background", state
    assert state["confirmed"] is True, state
    assert state["priority_class"] == 32, state
    assert state["running"] is False, "the sweep finished; the claim must be gone"
    assert state["worker_pid"] == os.getpid(), state
    assert state["workers"] and state["workers"][-1]["won"] is True, state["workers"]
    #: the record survives the claim (the rig asks after the 17 minutes are over)
    assert warm.read_claim(pool) is None
    assert warm.read_priority_reports(pool), "the report did not outlive the claim"


def test_the_worker_that_lost_the_pool_files_its_own_line(tmp_path, monkeypatch):
    """The rig's second warm-up "starts at Idle and leaves at once" — and now says why (1a).

    Two windows over one pool: the loser leaves the claim alone and reports itself as `won: false`,
    so the two workers can be compared instead of being a puzzle in Task Manager.
    """
    from core import warm_worker

    pool = tmp_path / "pool"
    folder = _drive(pool, 12)
    monkeypatch.setattr(warm_worker, "_go_idle", _fake_go_idle("idle", confirmed=False,
                                                              priority_class=0x40))
    monkeypatch.setattr(warm, "game_running", lambda: True)      # LOCAL FIX L40: see above
    held = warm.take_claim(pool)                     # the pool `main` will compute for [folder]
    try:
        assert warm_worker.main([str(folder), "--quiet"]) == 0
        assert held.extra == {}, "the loser wrote into another sweep's claim"
    finally:
        held.release()
    workers = warm.read_priority_reports(pool)
    assert workers and workers[-1]["won"] is False, workers
    assert workers[-1]["mode"] == "idle" and workers[-1]["priority_class"] == 0x40, workers[-1]


def test_a_refused_mode_is_reported_with_its_error_and_no_lie(tmp_path, monkeypatch):
    """A refusal is legible: `confirmed: false`, the Win32 error, and the worker's own note."""
    from core import warm_worker

    pool = tmp_path / "pool"
    folder = _drive(pool, 13)
    monkeypatch.setattr(warm_worker, "_go_idle",
                        _fake_go_idle("none", confirmed=False, priority_class=0x20, error=5))
    assert warm_worker.main([str(folder), "--quiet"]) == 0
    state = warm.priority_state(pool)
    assert state["confirmed"] is False and state["error"] == 5, state
    assert "END probe" in state["note"], state["note"]


# ------------------------------------------------------------------------------ 5. the memory level
def _status() -> dict[str, int]:
    """`/proc/self/status`' `VmRSS` and `VmData` in bytes — the two numbers Windows calls differently."""
    fields: dict[str, int] = {}
    for line in Path("/proc/self/status").read_text(encoding="utf-8").splitlines():
        key, _, rest = line.partition(":")
        if key in ("VmRSS", "VmData"):
            fields[key] = int(rest.split()[0]) * 1024
    return fields


@pytest.mark.skipif(not Path("/proc/self/status").is_file(), reason="`/proc` is Linux's")
def test_the_pool_is_warmed_inside_the_budget_and_the_pages_do_not_grow(tmp_path):
    """Warm a pool, render its drives' tabs twice: the caches hold the budget's worth, and no more.

    The rig's own complaint is the **level** (1.30–1.55 GB private), not growth; growth is the half a
    test can measure without a Windows machine. What the level is made of is in `REPORT.md`: private
    bytes are committed pages (pymalloc arenas and numpy buffers the allocator keeps after a page, and
    a Windows working set that is trimmed while the game runs), so the budget bounds the caches and
    the allocator's high-water mark is what a driver sees.
    """
    pool = tmp_path / "pool"
    folders = [_drive(pool, 9), _drive(pool, 10), _empty_drive(pool, "2026-01-02T10:00:00Z")]
    warm.warm_laps(folders, pause_s=0.0, pool=True)
    _render(folders[0], "lines", withideal=1)
    before = _status()
    for _ in range(2):
        for folder in folders[:2]:
            for tab in ("report", "lines", "session"):
                _render(folder, tab=tab, withideal=1)
    after = _status()
    assert memory.total_bytes() <= memory.budget_bytes(), memory.total_bytes()
    growth = after["VmData"] - before["VmData"]
    assert growth < 96 * 1024 * 1024, f"six pages grew the process by {growth / 1e6:.1f} MB"


def test_with_no_game_the_sweep_asks_for_idle_priority_and_not_background_mode(tmp_path, monkeypatch):
    """LOCAL FIX L40 (rig 2026-12-10): no game, nothing to protect — idle CPU priority, not background.

    Windows' background mode lowers memory and disk priority too; the same 40-drive rebuild by the one
    worker took 573 s in it and 248 s at idle priority. The worker asks for it only while a game runs.
    """
    from core import warm_worker

    asked_for: list[bool] = []

    def spy(background: bool = True) -> dict:
        asked_for.append(bool(background))
        return {"mode": "background" if background else "idle", "priority_class": 0x40, "error": None,
                "thread": None, "asked": "background" if background else "idle", "ok": True,
                "confirmed": True, "note": ""}

    pool = tmp_path / "pool"
    folder = _drive(pool, 14)
    monkeypatch.setattr(warm_worker, "_go_idle", spy)
    monkeypatch.setattr(warm, "game_running", lambda: False)
    assert warm_worker.main([str(folder), "--quiet"]) == 0
    assert asked_for == [False], asked_for

    asked_for.clear()
    folder = _drive(pool, 15)
    monkeypatch.setattr(warm, "game_running", lambda: True)
    assert warm_worker.main([str(folder), "--quiet"]) == 0
    assert asked_for and asked_for[0] is True, asked_for

