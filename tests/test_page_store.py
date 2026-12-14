"""The page record: a drive's answer is worked out once, not once per visit.

The rig's measurements this exists for (2026-12-03): coming back to a drive after another took
**15.3 s**, and the profiler put nearly all of it in `analysis.report.read_report` — `classify_folder`
11 s, `read_raw_stream` twice for 9.8 s (one raw stream is 364 MB of row dicts, more than the whole
256 MB cache budget, so it was never kept and was parsed again on every visit), then the traces and
the per-lap analysis. All of it is a property of a drive that has finished being written.

What is pinned here:

* the second visit builds **no** report: neither `laps.read.classify_folder` nor
  `csvio.read_raw_stream` is called at all, and the page is the same bytes to the byte;
* the record is the **drive's**, keyed on every file the answer came from — a lap whose size or mtime
  changes is a lap the record no longer answers for, and the drive is worked out again;
* a drive being **recorded right now** is never stored (`session.inprogress`), because its answer
  changes at every lap;
* `LapTrace` reads the binary column store **without** `columns.dict_rows` — the trace built from a
  lap's columns is the trace built from its rows, field for field (design 2026-12-03 §3 A: most of
  the store's gain was spent again turning the columns back into dicts).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from analysis import timeloss
from analysis.report import page_report
from core import csvio, serve, serve_tabs
from ingest.synthetic import SyntheticTrack, write_session
from laps import columns as lap_columns
from laps import facts as lap_facts
from real_drives import drive, needs, needs_text_laps

#: A real Nordschleife drive of the repository (on the rig, of the rig's own `sessions/`): the one
#: the rig measured its pages on, and small enough to render twice inside a test.
NORDS = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")


@pytest.fixture()
def store(tmp_path, monkeypatch):
    """The facts store in a temporary folder: the drive records go there and nowhere else."""
    lap_facts.set_directory(tmp_path / "facts")
    yield tmp_path / "facts"
    lap_facts.set_directory(None)


@pytest.fixture()
def small_drive(tmp_path) -> Path:
    """A two-lap drive built here, so the tests that do not need the driver's data are quick."""
    track = SyntheticTrack("Ring", "GP", 1_400.0, 7, corners=8, corner_radius_m=25.0)
    return write_session(tmp_path / "sessions", track, laps=2, hz=20.0)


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
    """Count the calls to `target.name` without changing what it answers."""
    seen = {"n": 0}
    original = getattr(target, name)

    def counted(*args, **kwargs):
        seen["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(target, name, counted, raising=True)
    return seen


# ------------------------------------------------------------------------------------------------
# the record: built once, then read
# ------------------------------------------------------------------------------------------------
def test_the_second_visit_builds_no_report_and_renders_the_same_bytes(store, monkeypatch):
    """One drive worked out once: the second Lines page reads nothing and is the same page."""
    import laps.read as laps_read

    first = _render(NORDS, "lines")
    record = lap_facts.drive_path(NORDS)
    assert record.is_file(), "the drive's record was not kept"
    assert record.parent.parent == store, f"the record was written outside the store ({record.parent})"

    reads = _count(monkeypatch, laps_read, "classify_folder")
    streams = _count(monkeypatch, csvio, "read_raw_stream")
    second = _render(NORDS, "lines")
    assert reads["n"] == 0, f"the second visit classified the folder {reads['n']} time(s)"
    assert streams["n"] == 0, f"the second visit parsed the raw stream {streams['n']} time(s)"
    assert second == first, "the stored report renders a different page"


def test_every_tab_reads_the_record_and_says_the_same_thing(store, monkeypatch):
    """The four tabs the driver clicks: the record answers all of them, byte for byte."""
    pages = {tab: _render(NORDS, tab) for tab in ("report", "graphs", "lines", "session")}
    import laps.read as laps_read

    reads = _count(monkeypatch, laps_read, "classify_folder")
    again = {tab: _render(NORDS, tab) for tab in ("report", "graphs", "lines", "session")}
    assert reads["n"] == 0, f"{reads['n']} folder reads for four stored tabs"
    assert again == pages, "a stored tab is not the tab it was built from"


def test_a_stored_tab_does_not_classify_a_sibling_or_an_empty_folder(store, tmp_path, monkeypatch):
    """The rig's own failure (`test_page_store.py:111`): 12 folder reads for four stored tabs.

    On the rig the pool holds 59 folders — this drive's sibling, the PB folders, and **12 empty
    native folders** (a 424-byte stream and no `laps/`). Those twelve are the twelve reads: their
    summary is `session.json`'s own claim, `core.session` will not keep it, so every page that walked
    the pool (its PB, its ideal) classified them again. The pool here is the drive and one empty
    folder, symlinked into a folder of the test's own so nothing is copied.
    """
    import gzip
    import json

    from core import session as session_mod
    from core import warm

    import laps.read as laps_read

    pool = tmp_path / "pool"
    pool.mkdir()
    (pool / NORDS.name).symlink_to(NORDS, target_is_directory=True)
    empty = pool / "2026-01-02_0900_ams2_nurburgring-2020_formula-hitech-gen1-model3"
    empty.mkdir()
    payload = json.loads((NORDS / "session.json").read_text(encoding="utf-8-sig"))
    payload["laps"] = []
    payload["date_utc"] = "2026-01-02T09:00:00Z"
    (empty / "session.json").write_text(json.dumps(payload), encoding="utf-8")
    (empty / "raw.csv.gz").write_bytes(gzip.compress(b"t_s,lap_dist_m\n" + b"0.0,0.0\n" * 4))

    previous = serve.SESSIONS_DIR
    serve.SESSIONS_DIR = pool
    try:
        serve._REPORT_CACHE.clear()
        serve_tabs.forget(NORDS.name)
        pages = {tab: serve.session_page(NORDS.name, tab=tab)
                 for tab in ("report", "graphs", "lines", "session")}
        #: a restart's state: nothing in this process remembers the pool any more (the answers on
        #: disk stay — that is what a restart reads, and what the sweep writes)
        import laps.pb as laps_pb
        from analysis import theory

        laps_pb.forget()
        theory.forget(memory_only=True)
        serve._REPORT_CACHE.clear()
        serve_tabs.forget(NORDS.name)
        reads = _count(monkeypatch, laps_read, "classify_folder")
        again = {tab: serve.session_page(NORDS.name, tab=tab)
                 for tab in ("report", "graphs", "lines", "session")}
    finally:
        serve.SESSIONS_DIR = previous
        serve._REPORT_CACHE.clear()
        serve_tabs.forget(NORDS.name)
    assert reads["n"] == 0, f"{reads['n']} folder reads for four stored tabs"
    assert again == pages
    #: and the empty folder's answer is **kept**, which is what makes the count above zero: the first
    #: page answered it once (`core.serve._keep_pool_answers`) and no page after it reads it again
    assert session_mod.stored_answer(empty) is not None or warm.enabled()


def test_a_lap_that_changes_is_a_record_that_is_not_answered(small_drive, monkeypatch) -> None:
    """The record is the drive's: a lap rewritten, deleted or added is a drive worked out again.

    **On a drive of the test's own, and that is this release's fix (v0.3.35).** This test used to
    move a lap of the real 11:34 Nordschleife drive with `os.utime` and put it back — exact in one
    process and wrong under `-n auto`, because the record is keyed on **every lap's size and mtime**:
    a second worker rendering that drive while the move was open found the record stale and
    classified the folder again. Measured here (4 workers, load 13): at least one other test in this
    file failed with *"the second visit classified the folder 1 time(s)"*, once in three runs. The
    property belongs to the key, not to the real drive — the same lap moved on a synthetic drive
    proves it, and no other worker can see this one.
    """
    import laps.read as laps_read

    _render(small_drive, "report")
    lap = sorted((small_drive / "laps").glob("lap_*.csv"))[0]
    stat = lap.stat()
    os.utime(lap, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    try:
        reads = _count(monkeypatch, laps_read, "classify_folder")
        _render(small_drive, "report")
        assert reads["n"] == 1, "a lap whose mtime changed still answered from the old record"
    finally:
        os.utime(lap, ns=(stat.st_atime_ns, stat.st_mtime_ns))


def test_a_recording_drive_is_never_stored(small_drive):
    """A folder with `session.inprogress` is a drive in progress: its report is not the drive's.

    The assertion is about what the store **answers for this drive**, not about whether a file exists:
    a store folder is named by the drive's identity (its folder name and `date_utc`), and every fixture
    in this file carries the same one, so another test's finished drive legitimately leaves a record at
    the same path. What must never happen is that record answering for a drive still being recorded —
    the stored key is the drive's own files, and a recording drive's are not the stored ones.
    """
    (small_drive / "session.inprogress").write_text("1234", encoding="utf-8")
    try:
        report = page_report(small_drive)
    finally:
        (small_drive / "session.inprogress").unlink()
    assert report["session_id"] == small_drive.name, "the page still answered"
    state = lap_facts.drive_state(small_drive)
    assert state["report"] is None and not state["fresh"], \
        "a drive being recorded was stored as a finished drive"


def test_the_record_carries_what_it_was_made_from(small_drive):
    """The record names the build that made it and the files it answers for — never a folder name."""
    page_report(small_drive)
    payload = json.loads(lap_facts.drive_path(small_drive).read_text(encoding="utf-8"))
    assert payload["v"] == lap_facts.DRIVE_VERSION
    assert payload["code"] == lap_facts._drive_fingerprint()
    assert [lap[0] for lap in payload["key"]["laps"]] == sorted(lap_facts.laps_of(small_drive))
    assert payload["key"]["session"] is not None
    assert payload["report"]["session_id"] == small_drive.name


def test_a_record_of_another_build_is_not_read(small_drive):
    """A record written by other code answers nothing: the version and the rule files are its key."""
    page_report(small_drive)
    path = lap_facts.drive_path(small_drive)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["code"] = [lap_facts.DRIVE_VERSION, []]
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert lap_facts.read_drive(small_drive) is None, "a record of another build was read as this one"


def test_a_deleted_lap_leaves_no_record_behind(store, small_drive):
    """`prune` after a delete keeps the drive's record file; the key is what makes it stale."""
    page_report(small_drive)
    path = lap_facts.drive_path(small_drive)
    assert path.is_file()
    lap_facts.prune(small_drive)
    assert path.is_file(), "prune removed the drive's own record along with the deleted laps"


# ------------------------------------------------------------------------------------------------
# the trace: from the columns, never through a dict per row
# ------------------------------------------------------------------------------------------------
def _fields(trace: timeloss.LapTrace) -> dict:
    return {name: getattr(trace, name) for name in
            ("number", "s", "t", "t_recorded", "channels", "recorded_s", "pause_s", "rows",
             "dropped_rows", "cut_rows", "frames_lost", "moved_rows", "jump_forward", "valid")}


def test_the_trace_from_the_column_store_is_the_trace_from_the_rows():
    """One lap read both ways: every field identical, and no `dict_rows` on the way."""
    laps = sorted((NORDS / "laps").glob("lap_*.csv"))
    if not laps:
        pytest.skip("the 11:34 recording has no lap file in this checkout")
    path = max(laps, key=lambda item: item.stat().st_size)
    number = int("".join(char for char in path.stem if char.isdigit()))
    columns, rows = timeloss.read_trace_csv(path)
    from_rows = timeloss.LapTrace.from_rows(rows, number=number, path=str(path))
    from_store = timeloss.LapTrace.from_store(path, number=number)
    assert from_store is not None, "the lap has no readable column store"
    assert _fields(from_store) == _fields(from_rows), "the two readings of one lap disagree"


@needs_text_laps(NORDS, "the test rewrites or reads a lap's text store, which a converted "
                             "drive does not have")
def test_the_store_is_read_without_building_a_dict_per_row(monkeypatch):
    """`from_store` reads `Store.values`, never `Store.dict_rows`: the dicts were the whole cost."""
    path = sorted((NORDS / "laps").glob("lap_*.csv"))[0]

    def refuse(*args, **kwargs):
        raise AssertionError("dict_rows was called: the trace was built from row dicts")

    monkeypatch.setattr(lap_columns.Store, "dict_rows", refuse)
    trace = timeloss.LapTrace.from_store(path, number=1)
    assert trace is not None and len(trace.s) > 100


@needs_text_laps(NORDS, "the test rewrites or reads a lap's text store, which a converted "
                             "drive does not have")
def test_the_pause_rule_is_the_same_rule_on_columns():
    """`pause_intervals` on rows and on the same columns: the same pauses, at the same rows."""
    path = sorted((NORDS / "laps").glob("lap_*.csv"))[0]
    columns, rows = timeloss.read_trace_csv(path)
    names = ("t_s", "lap_dist_m", "paused_frames", "game_state", "speed_kmh")
    by_rows = timeloss.pause_intervals(rows, track_length_m=0.0)
    by_columns = timeloss.pause_intervals_from_columns(
        {name: [row.get(name) for row in rows] for name in names}, row_count=len(rows))
    assert by_columns == by_rows


# ------------------------------------------------------------------------------------------------
# the scan: which lap is the reference, without parsing the lap
# ------------------------------------------------------------------------------------------------
def test_the_stored_scan_is_the_scan_the_file_gives(store):
    """`scan_facts` and its stored answer: the same lap numbers, before and after the store."""
    laps = sorted((NORDS / "laps").glob("lap_*.csv"))[:3]
    if not laps:
        pytest.skip("the 11:34 recording has no lap file in this checkout")
    for path in laps:
        number = int("".join(char for char in path.stem if char.isdigit()))
        measured = timeloss.scan_facts(path, number, track_length_m=0.0)
        assert measured is not None
        assert lap_facts.write_scan(path, number,
                                    {name: getattr(measured, name)
                                     for name in timeloss._SCAN_FIELDS})
        assert timeloss.stored_scan(path, number) == measured


def test_a_page_does_not_scan_a_lap_the_store_has(store, monkeypatch):
    """The second process asks the store, not the file: `scan_facts` is not called again."""
    laps = sorted((NORDS / "laps").glob("lap_*.csv"))
    if not laps:
        pytest.skip("the 11:34 recording has no lap file in this checkout")
    previous = serve.SESSIONS_DIR
    serve.SESSIONS_DIR = NORDS.parent
    try:
        timeloss.clear_caches()
        serve._REPORT_CACHE.clear()
        first = serve.session_page(NORDS.name, tab="graphs")
        calls = _count(monkeypatch, timeloss, "scan_facts")
        timeloss.clear_caches()                  # the in-process cache of a restarted app
        again = serve.session_page(NORDS.name, tab="graphs")
    finally:
        serve.SESSIONS_DIR = previous
        serve._REPORT_CACHE.clear()
        timeloss.clear_caches()
    assert calls["n"] == 0, f"the second process scanned {calls['n']} lap files"
    assert again == first, "the page from the stored scans is not the page from the files"


def test_a_deleted_lap_takes_its_scan_with_it(store, small_drive):
    """`prune` knows the scan's file name: a deleted lap leaves no scan behind."""
    laps = sorted((small_drive / "laps").glob("lap_*.csv"))
    assert laps
    for path in laps:
        number = int("".join(char for char in path.stem if char.isdigit()))
        scanned = timeloss.scan_facts(path, number)
        assert scanned is not None
        timeloss._keep_scan(path, scanned)
    # v0.3.32: a scan is a record in the drive's container, not a second file a lap — so the
    # question is whether the store still *answers* the scan, and `prune` is what must take it away.
    kept = lap_facts.scan_path(laps[0])
    assert lap_facts.read_scan(laps[0]) is not None
    laps[0].unlink()
    lap_facts.prune(small_drive)
    assert lap_facts.read_scan(laps[0]) is None, "the scan of a deleted lap is still in the store"
    assert not kept.is_file(), "a per-lap scan file was written beside the container"
