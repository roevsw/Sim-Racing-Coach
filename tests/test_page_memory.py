"""2026-12-04 — where the 1.84 GB goes, and the first page after the install.

The rig's v0.3.23 check: the native window was at **1.33 GB working set / 1.84 GB private** after
a few pages while every cache was supposed to be inside one 256 MB budget, and the first page after
the install took **237 s once** ("facts built"). Measured on the development machine with a rig-shaped pool
(37 Nordschleife folders, 164 laps, 16:03-2 with 17 laps):

* **the 1.5 GB peak is one page building the Report** — `csvio.read_raw_stream` of the 54 MB
  `raw.csv.gz` into 144 194 row dicts (696 MB of RSS by itself, 467 MB as a cache entry, which is
  larger than the whole budget), then 17 `LapTrace`s (200 MB) and the per-lap work on top;
* **the ~750 MB that stays** after the page is not live objects: the process's Python objects after
  `build_report` returns and is dropped are 26 MB of dicts and 17 MB of tuples (`probe_live`),
  so what is left is heap the allocator does not give back — which is why a second page starts from
  the first page's high-water mark;
* **the page's answers themselves were not bounded at all**: `series._CACHE` (a `Session` is 200 MB
  on the 17-lap drive, and four of them were "the count"), `serve_tabs._MEASURE_CACHE` (no bound),
  `theory._GRIDS` (24), `laps.read._LEAN_CACHE` (256 folders — a number that grows with the pool),
  `serve._REPORT_CACHE` (unsized), and `laps.facts` had a *second* 64 MB budget beside the process's.

What this file pins:

1. **every cache is a `core.memory` cache** and a `dict`, so a plain dict cannot come back;
2. **the whole process stays inside the budget** after a page (plus the one entry just put, which is
   the existing rule), however many folders the pool has;
3. **the start-up sweep** (`core.warm`) fills the facts and the stored ideal for every folder
   **off the page**, so the first page after an install is a normal page; a page whose folder is
   not swept builds it itself, so a miss costs time and never an answer;
4. the sweep is a daemon thread, skips a folder being recorded, never raises, and can be switched
   off (`SIMCOACH_WARM=0`).

The numbers on the real pool are in `RIG-STEPS.md` (this file keeps the structure, so it runs on the
rig without the 2 GB of drives: the fixtures here are `ingest.synthetic` sessions).
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

import pytest

from core import memory, serve, warm
from core import session as session_mod
from ingest.synthetic import SyntheticTrack, write_session
from laps import facts as facts_mod, read as laps_read
from laps import factstore
from analysis import series, theory
from core import serve_tabs


# ------------------------------------------------------------------------------------------------ fixtures
@pytest.fixture(autouse=True)
def budget():
    """A budget of this test's own, and every cache emptied at both ends."""
    before = memory.budget_bytes()
    memory.forget_all()
    yield
    memory.forget_all()
    memory.set_budget(before / (1024 * 1024))


@pytest.fixture(autouse=True)
def store(tmp_path):
    """The caches on disk in a folder of this test's own, never the checkout's `.cache`."""
    previous_serve = serve.SESSIONS_DIR
    theory.set_store_directory(tmp_path / "theory")          # also points `laps.facts` at tmp
    yield tmp_path
    theory.set_store_directory(None)
    serve.SESSIONS_DIR = previous_serve
    serve._REPORT_CACHE.clear()
    serve_tabs.forget("")


def _pool(base: Path, count: int) -> list[Path]:
    """`count` finished synthetic drives, one track each, two laps, small enough to build here."""
    folders = []
    for index in range(count):
        track = SyntheticTrack(f"Mem Ring {index:02d}", "GP", 1_400.0, index + 1, corners=8,
                               corner_radius_m=25.0)
        folders.append(write_session(base, track, laps=2, hz=20.0))
    assert len(folders) == count, [str(folder) for folder in folders]
    return folders


# ------------------------------------------------------------------------------ 1. no unbounded dict
def test_every_cache_in_the_app_is_a_dict_bounded_in_bytes():
    """A cache is a `dict` with a byte charge — and the count constants are gone, not ignored."""
    assert isinstance(series._CACHE, memory.ByteCache)
    assert isinstance(series._CACHE, dict), "a page can still write it with `cache[key] = …`"
    for cache in (series._CACHE, series._COLUMN_CACHE, theory._GRIDS, theory._CACHE,
                  laps_read._CACHE, laps_read._LEAN_CACHE, facts_mod._CACHE, serve._REPORT_CACHE,
                  serve_tabs._SERIES_CACHE, serve_tabs._MEASURE_CACHE):
        assert isinstance(cache, memory.ByteCache), cache
        assert cache in memory._CACHES, cache.name
    for module, names in ((theory, ("GRID_ENTRIES", "CACHE_ENTRIES")),
                          (laps_read, ("_LEAN_CACHE_FOLDERS",)),
                          (facts_mod, ("CACHE_BYTES", "_SIZES", "_ORDER"))):
        for name in names:
            assert not hasattr(module, name), f"{module.__name__}.{name} is still a count"


def test_a_page_answer_is_charged_what_it_costs_and_evicted_when_the_budget_needs_it():
    """One `Session` is every lap of a drive: a small budget keeps one answer, not four."""
    memory.set_budget(1)
    memory.forget_all()
    value = {"laps": [0.0] * 400_000}                  # one drive's traces, in shape
    assert memory.nbytes_of(value, 16) > 2 * memory.budget_bytes(), "the fixture is not over budget"
    for index in range(4):
        series._CACHE[("drive", index)] = value
    assert len(series._CACHE) == 1, f"{len(series._CACHE)} entries against a 1 MB budget"
    assert series._CACHE.get(("drive", 3)) is value, "the newest answer is still here"
    assert series._CACHE.get(("drive", 0)) is None, "the oldest was given back"
    assert series._CACHE.bytes == memory.nbytes_of(value, 16)


def test_the_measure_cache_that_had_no_bound_is_bounded_now():
    """`serve_tabs._MEASURE_CACHE` grew with the folders opened; now it is in the one budget."""
    memory.set_budget(4)
    memory.forget_all()
    value = {"points": [1.0] * 40_000}
    one = memory.nbytes_of(value, 64)
    for index in range(40):
        serve_tabs._MEASURE_CACHE[("folder", index, "grip")] = value
    assert memory.total_bytes() <= memory.budget_bytes() + one, memory.total_bytes()
    assert len(serve_tabs._MEASURE_CACHE) <= 40 and len(serve_tabs._MEASURE_CACHE) < 20, \
        f"{len(serve_tabs._MEASURE_CACHE)} of 40 answers kept a 4 MB budget"


def test_a_page_is_one_ask_so_nothing_is_evicted_between_its_panels():
    """`memory.hold()` around a page: the page's own working set is not a cache miss.

    Measured on the development machine, Session tab of the 13-lap 16:03 drive: every lap was parsed **twice**
    when the budget was applied between two panels, and once with the page pinned
    (`tests/test_g10a_session_tab.py` is that measurement).
    """
    memory.set_budget(1)
    memory.forget_all()
    with memory.hold():
        for index in range(5):
            series._CACHE[index] = {"laps": [0.0] * 100_000}
        assert len(series._CACHE) == 5, "an entry was evicted in the middle of one ask"
    assert len(series._CACHE) == 1, "the trim after the ask keeps the newest answer"
    assert memory.total_bytes() <= memory.budget_bytes() + memory.nbytes_of(series._CACHE[4], 16)


# ------------------------------------------------------------------- 2. a page does not grow with the pool
def _page_caches(store: Path, folders: list[Path]) -> dict[str, int]:
    """Render one drive's Report page with the pool of `folders`, and say what stays in memory."""
    serve.SESSIONS_DIR = store
    serve._REPORT_CACHE.clear()
    serve_tabs.forget("")
    html = serve.session_page(folders[0].name, tab="report")
    assert "<h2>" in html, "the page rendered"
    return {cache.name: cache.bytes for cache in memory._CACHES if cache.bytes}


def test_the_page_working_set_does_not_grow_with_the_number_of_folders(store, tmp_path):
    """1 folder and 8 folders: the same page keeps the same order of memory, inside the budget."""
    one = _pool(tmp_path / "one", 1)
    many = _pool(tmp_path / "many", 8)
    small = _page_caches(tmp_path / "one", one)
    big = _page_caches(tmp_path / "many", many)
    assert memory.total_bytes() <= memory.budget_bytes(), memory.total_bytes()
    assert big.get("serve.report", 0) <= 3 * max(small.get("serve.report", 0), 1)
    #: the lean verdicts are one small answer per folder and are charged; the page's *answers* are
    #: not multiplied by the pool (the 8-folder pool may hold a few more, not eight times more of
    #: the big ones).
    for name in ("series.session", "serve_tabs.measure", "theory.grid"):
        assert big.get(name, 0) <= small.get(name, 0) + 4 * 1024 * 1024, name


# ------------------------------------------------------------------ 3. the first page after the install
def test_the_warm_sweep_fills_every_folder_facts_and_ideal(store, tmp_path):
    """`warm.warm_laps` gives each folder its per-lap facts, its page record and its stored ideal."""
    folders = _pool(tmp_path / "pool", 3)
    report = warm.warm_laps(folders, pause_s=0.0)
    assert report["folders"] == 3, report
    assert report["laps"] == 6, report
    assert report["skipped"] == 0, report
    #: v0.3.25 (G54): one drive's **page record** too, which is what a first visit used to pay for
    #: (the rig: 1–15 s, median 2.5). One `_drive.json` a folder beside the laps' own records.
    assert report["reports"] == 3, report
    #: `theory.set_store_directory` puts the facts next to the grids, so this test's records are in
    #: the temporary folder and never in the checkout's `.cache`
    assert facts_mod.directory() == store / "facts", facts_mod.directory()
    #: v0.3.32: a drive's per-lap records live in **one container** for the drive
    #: (`laps/factstore.py`, `facts.scb`), not in one JSON a lap. Asking for `lap_*.json` after that
    #: change counted nothing and the test would have passed on a sweep that wrote no lap at all —
    #: so the question is asked of the store itself: a container a drive, and every lap of the pool
    #: reading back out of it. `facts.read` is the read path a page uses and it measures nothing.
    containers = list(facts_mod.directory().glob(f"**/*{factstore.SUFFIX}"))
    assert len(containers) == 3, [str(path) for path in containers]
    stored = [facts_mod.read(lap_path) for folder in folders
              for lap_path in facts_mod.laps_of(folder).values()]
    assert len(stored) == 6, f"the pool is 3 drives of 2 laps, not {len(stored)}"
    assert all(item is not None for item in stored), "the sweep left a lap with no record"
    drives = list(facts_mod.directory().glob(f"**/{facts_mod.DRIVE_FILE}"))
    assert len(drives) == 3, [str(path) for path in drives]
    for folder in folders:
        assert facts_mod.read_drive(folder) is not None, f"no page record for {folder.name}"
    assert report["seconds"] >= 0.0


def _counting_facts_writes():
    """A `facts.write` that remembers every call, and the way to put the real one back."""
    writes: list[str] = []
    original = facts_mod.write

    def counted(path, *args, **kwargs):
        writes.append(Path(path).name)
        return original(path, *args, **kwargs)

    facts_mod.write = counted
    return writes, lambda: setattr(facts_mod, "write", original)


def test_the_sweep_builds_the_facts_and_a_page_after_it_builds_none(store, tmp_path):
    """The sweep is what builds them; a page that follows reads the records and writes nothing."""
    folders = _pool(tmp_path / "pool", 2)
    #: the synthetic recorder writes a lap's facts when the lap closes, so a cold store is made here
    #: by deleting them — the same thing a rig's first install starts from
    facts_mod.forget()
    writes, restore = _counting_facts_writes()
    try:
        warm.warm_laps(folders, pause_s=0.0)
        during = list(writes)
        writes.clear()
        serve.SESSIONS_DIR = folders[0].parent
        serve._REPORT_CACHE.clear()
        serve.session_page(folders[0].name, tab="lines", withideal=1)
        after = list(writes)
    finally:
        restore()
    assert len(during) == 4, f"the sweep built {len(during)} of the four laps' facts"
    assert after == [], f"a page after the sweep rebuilt {len(after)} records: {after}"


def test_a_real_drives_facts_are_built_once_and_read_after(store, tmp_path):
    """On a real drive: one cold ask builds every lap's record; nothing after it builds them again.

    The 11:34 Nordschleife drive is copied into a folder of this test's own (its `session.json` and
    its lap files, not the 8.9 MB stream), so the pool the sweep and the page see is exactly these
    laps — the number does not depend on how many drives the machine's `sessions\\` holds, which is
    the trap the rig check of v0.3.23 named.
    """
    from real_drives import drive

    source = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
    if not source.is_dir():
        pytest.skip("the 11:34 Nordschleife drive is not in this checkout")
    pool = tmp_path / "pool"
    target = pool / source.name
    (target / "laps").mkdir(parents=True)
    for name in ("session.json", "channels.json"):
        if (source / name).is_file():
            (target / name).write_bytes((source / name).read_bytes())
    # the app's own lap files: `lap_NNN.colz` on a drive `ingest.convert` converted, `lap_NNN.csv`
    # on a text one (the rig's drives are converted since v0.3.25)
    from laps import columns as lap_columns

    laps = lap_columns.lap_files(source)
    for path in laps:
        (target / "laps" / path.name).write_bytes(path.read_bytes())
    writes, restore = _counting_facts_writes()
    try:
        facts_mod.forget()                     # the cold store a first install starts from
        entry = facts_mod.of_folder(target)    # the ask a page makes
        cold = list(writes)
        writes.clear()
        warm.warm_laps([target], pause_s=0.0)  # the start-up sweep over the same drive
        swept = list(writes)
        writes.clear()
        serve.SESSIONS_DIR = pool
        serve._REPORT_CACHE.clear()
        serve.session_page(target.name, tab="lines", withideal=1)
        after = list(writes)
    finally:
        restore()
    assert entry is not None and len(entry.laps) == len(laps)
    assert len(cold) == len(laps), f"the cold ask built {len(cold)} of {len(laps)} laps"
    assert swept == [], f"the sweep rebuilt {len(swept)} records the cold ask had written"
    assert after == [], f"the page rebuilt {len(after)} records: {after}"


def test_the_sweep_leaves_a_recording_alone_and_never_raises(store, tmp_path):
    """A folder being recorded is skipped, and a folder that is not a session is skipped, not fatal."""
    folders = _pool(tmp_path / "pool", 2)
    (folders[0] / "session.inprogress").write_text("{}", encoding="utf-8")
    facts_mod.forget()                     # a cold store: the sweep is the only thing that writes
    writes, restore = _counting_facts_writes()
    try:
        report = warm.warm_laps(folders + [tmp_path / "not-a-session"], pause_s=0.0)
        touched = list(writes)
    finally:
        restore()
    assert report["folders"] == 1, report
    assert report["skipped"] == 2, report
    assert all(name.startswith("lap_") for name in touched), touched
    assert len(touched) == 2, f"only the finished drive's two laps: {touched}"
    being_recorded = sorted((folders[0] / "laps").glob("lap_*.csv"))
    assert being_recorded and all(facts_mod.read(path) is None for path in being_recorded), \
        "the sweep built facts for a folder being recorded"


def test_the_sweep_is_a_daemon_thread_and_can_be_switched_off(monkeypatch):
    """`start_warm_laps` is idempotent, never holds the app open, and honours `SIMCOACH_WARM=0`."""
    monkeypatch.setenv(warm.SETTING, "0")
    assert warm.enabled() is False
    assert warm.start_warm_laps([]) is None, "a switched-off sweep must not start a thread"
    monkeypatch.delenv(warm.SETTING)
    assert warm.enabled() is True
    started = warm.start_warm_laps([])
    assert isinstance(started, threading.Thread)
    assert started.daemon is True
    started.join(timeout=30)
    assert warm.start_warm_laps([]) is started or not started.is_alive()


def test_the_page_reads_the_facts_the_recorder_stored_not_the_csv():
    """`facts.of_lap` is the only door, and a stored record answers without measuring the lap."""
    from real_drives import drive
    folder = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
    if not folder.is_dir():
        pytest.skip("the 11:34 Nordschleife drive is not in this checkout")
    from laps import columns as lap_columns

    lap = lap_columns.lap_files(folder)[0]
    measured = facts_mod.write(lap, lap=1, declared_m=0.0)
    assert measured is not None
    assert facts_mod.read(lap) is not None
    calls: list[str] = []
    original = facts_mod.measure
    facts_mod.measure = lambda *args, **kwargs: calls.append("measured") or original(*args, **kwargs)
    try:
        again = facts_mod.of_lap(lap)
    finally:
        facts_mod.measure = original
    assert calls == [], "a stored record was measured again"
    assert again is not None and again.span_m > 1000.0
