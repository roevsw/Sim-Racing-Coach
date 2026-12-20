"""A4(d): the speed budget as tests — six pages, one fixture each, and the number that fails a release.

**Why this file.** The driver's specification (v0.3.33, item A4(d)): *"a speed budget as tests"*, so that a
release which makes a page slower is told by the suite and not by the rig three days later. The shape is
`tests/test_suite_budget.py`'s: a measured number in the file, a test that fails when the app stops
keeping it, and a failure message that names the fix. What that file is to the *set's ten minutes*, this
one is to the *six subjects the specification names*:

| subject | measured here (2026-12-08, 8eb0f99) | budget (CPU) | work behind it |
|---|---|---|---|
| cold History, empty store, no sweep | **403 ms** | 1,000 ms | 990,966 `classify._num` calls (34 a row) |
| warm History | **3.8 ms** | 9.5 ms | 259 `stat` calls a render |
| a 28-lap Report | **6.3 ms** | 15.5 ms | 173 `stat` calls |
| Lines with the ideal | **19.0 ms** | 46 ms | 257 `stat` calls, the ideal drawn |
| a full store read (36 laps) | **9.5 ms** | 23 ms | 25,200 line points, 0.38 µs of CPU a point |
| `/api/sessions` | **2.1 ms** | 5 ms | 16 `stat` calls |

**What the fixture is, and what it is not.** Five synthetic drives written through the app's own
`ingest.recorder.Recorder` at the app's own row shape: two 4-lap drives on a 1.4 km circuit and one
28-lap drive on it — **36 laps, 29,124 rows, 3.4 MB of store**, built in about 3 s. Every drive is written `source="native"` because only a native folder has x/z for the Lines
tab (`laps.pb.NATIVE_SOURCES`), so the ideal line is really offered and really drawn.

That is a *cheap* fixture on purpose — the specification says so — and it cannot speak for the rig's absolute
seconds: a real Nordschleife lap is 22,233 rows against this fixture's 809, and the rig's pool is 260
laps against 36. So each test asserts two things:

* **the cost** on this fixture in CPU seconds — the clock is the one measurement six heavy jobs on four
  cores cannot inflate (measured: the cold page's wall clock 0.73 s quiet and 1.92 s under load 11.9,
  its CPU 0.71 s in both) — which is what catches a page that went from one pass to three;
* **the work** — `classify._num` calls a cold render, `stat` calls a render, `decode_line` calls a store
  read, line points materialised. The work *is* transferable: measured on this machine, a lap of the
  rig's own pool (`.scratch/j4/rigpool/sessions/2026-11-05_1200_automobi_...`, 55,455 rows) and a lap of
  this fixture (36 laps, 29,124 rows) both cost **34.0 `classify._num` calls a row**, and the rig's own
  cold History profile (178 M calls over 5,132,020 rows) is 34.7. A budget on `_num` a row is therefore a budget the rig's
  machine would answer the same way, and the wall-clock half of each test is what the rig's own
  `-m load` run can replace with its numbers.

**Where the rig's numbers stand beside these** (from the v0.3.32 rig check of 2026-12-08): History 0.61 s
warm and 51 s cold with no sweep on 37 drives; a 28-lap Report 0.87 s; Lines 0.57 s; `/api/sessions`
0.388 s; a full store read 1,233 ms of which `decode_line` is 1,025 ms. Every one of those is 20-100x
this file's number because the data is 27x longer a lap and 6x more laps — and the two things that do
*not* scale with data (a render's `stat` count, a row's `_num` count) are the same here as there, which
is why both are asserted.

**What a failure means, and the fix it names.** Each test's message carries the measured number, the
budget, the ratio, and the module the last measurement named as the cost: `laps/classify.py`'s per-cell
`_num` loop for the cold page, `laps/facts.py`'s `unpack_facts` tuples for the store read, the pool walk
(`core.session.list_session_folders`) for the warm pages. A release that cannot meet the budget is a release
that has to decide between the budget and the change — which is the point of writing it down.

**The two targets that are not budgets yet**, because their work has not landed: A2 (a cold History
must cost about what a warm one does — the answer is made when the lap is saved) and A3 (a store read
must not materialise a line nobody draws). Both are in this file as `xfail(strict=False)` tests with the
number they would have to reach: they run, they print, and when a release meets one the log says `XPASS`
with the sentence "promote this to a budget" instead of failing a release for an improvement.

**The clock, and why v0.3.34 failed on the rig with every number a multiple of 15.625 ms.** Windows
updates a process's CPU time on the scheduler's tick, and `time.process_time()` is `GetProcessTimes`
there, so the file's figures were 0.0156, 0.0312, 0.0469, 0.0625 s whatever the page cost — a 3.8 ms
warm History read as 0.0156 s and failed a 9.5 ms budget, and a 28-lap Report read as 0.0156 s against
15.5 ms. `time.thread_time` is `GetThreadTimes` and is updated on the same tick, so it buys no digit.
The fix here is not a smaller number for the budgets (that would only move the cliff) and not a
Windows-only clock: `_cpu_quantum_s` **measures** the step of the clock in use, `_cost_of` calls the
subject enough times that one measurement spans four of them, and divides. On the rig that is 16-32
renders a measurement and a resolution of 3.9 ms instead of 15.625 ms; on the development machine the step is a few
microseconds and everything is still one call a measurement, so the numbers in `BUDGET` are unchanged. The test that
holds it is `test_a_coarse_cpu_clock_still_measures_a_cost_under_one_step`, which installs a clock that
moves in 15.625 ms steps and asserts a 4 ms call reads as 4 ms: on the file as v0.3.35 shipped it, that
call read 0.0 s (the `min` of five readings) or 0.015625 s, and the test fails.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

try:                                    # POSIX only - and this line is what stopped the rig's
    import resource                     # Windows run at collection (v0.3.33: `pytest -m rig` died
except ImportError:                     # 15.6 s in with `ModuleNotFoundError: No module named
    resource = None                     # 'resource'`), so the release's own budget never ran there.

import pytest
from fastapi.testclient import TestClient

import laps.classify as classify
import laps.pb as laps_pb
import laps.read as laps_read
from analysis import theory
from core import memory, serve, verdicts, warm
from core.serve import _IDEAL_CHUNKS
from core.contract import CANONICAL_COLUMNS, Frame, SessionMeta
from ingest.recorder import Recorder
from ingest.synthetic import G, SyntheticTrack, simulate
from laps import facts

REPO = Path(__file__).resolve().parents[1]

#: The circuit the fixture is written on: 1.4 km, eight corners, 809 rows a lap at 20 Hz, 700 line
#: points. Not a real track and not meant to be: what has to be real is the *shape* — rows, laps,
#: corners, 200 m sectors, a native source, three drives on one circuit so an ideal lap can be summed
#: out of them. A second, longer circuit was in the first version of this file and cost 3 s of the
#: fixture to measure nothing the first one did not (the file's own time is part of the standing set's
#: ten minutes); the laps' length is the one thing the rig has that a cheap fixture cannot copy, and
#: the module docstring says what that costs this file's numbers.
RINGSIDE = SyntheticTrack("Ringside", "GP", 1_400.0, 1, corners=8, corner_radius_m=25.0)

#: The fixture, as one list: `(track, laps, date)`. The dates are distinct and hours apart on purpose —
#: two folders with the same car, track *and* afternoon are one drive recorded twice (`laps.pb`
#: `_same_drive`), and a pool of five "copies" is a pool whose pages do different work (measured: the
#: cold History of this pool with every date equal was 0.77 s and 1.95 M `_num` calls because each drive
#: was read again as its own copy; with distinct dates it is 0.73 s and the same 1.95 M).
DRIVES: tuple[tuple[SyntheticTrack, int, str], ...] = (
    (RINGSIDE, 4, "2026-02-02T09:00:00Z"),
    (RINGSIDE, 4, "2026-02-03T09:00:00Z"),
    (RINGSIDE, 28, "2026-02-04T09:00:00Z"),      # the 28-lap drive the Report is budgeted on
)

#: The numbers, all **this machine's** (4 cores, 2026-12-08, `python -m pytest
#: tests/test_speed_budget.py -s -q`; each test prints its own on every run and the rig's `-m load` run
#: is where its numbers get written down). `measured_cpu_s` is CPU seconds — this process's user +
#: system time, which is the instrument `_cpu_now` explains; `budget_cpu_s` is 2.4x it, and a budget
#: more than 3x its own measurement is a budget that cannot bite
#: (`test_the_budgets_are_tight_enough_to_bite`). The `work` counts are exact and need no clock at
#: all — they are the half of each budget that a busy machine cannot change, and the half the app's
#: two open rules (A2: no page builds an answer; A3: no line is built that nobody draws) are about.
#:
#: LOCAL FIX L59 (rig 2026-12-10, on the driver's word): **the times below are the rig's own.** The
#: numbers above this note's were measured on the machine the file was written on, and the rig is the
#: machine the app is developed and tested on now; on it three of them could not pass whatever the
#: app did (a full store read: 23.4 ms in five runs of five against a 23.0 ms budget). Each
#: `measured_cpu_s` is the middle of five runs of this file alone on a quiet rig (Windows 11, the
#: CPU clock stepping 15.625 ms, so a reading moves in quarters of a step divided by the batch):
#:
#: | subject | rig, five runs (ms) | was: measured / budget (ms) |
#: |---|---|---|
#: | cold history | 562.5, 578.1, 578.1, 593.8, 609.4 | 403 / 1,000 |
#: | warm history | 7.81 x5 | 3.8 / 9.5 |
#: | a 28-lap report | 7.81 x5 | 6.3 / 15.5 |
#: | lines with the ideal | 23.44, 31.25 x4 | 19 / 52 |
#: | a full store read | 23.44 x5 | 9.5 / 23 |
#: | /api/sessions | 3.91 x5 | 2.1 / 5 |
#:
#: `budget_cpu_s` is 2.4x the measurement, the rule stated above, unchanged. The `work` counts are
#: not touched: they are the half no machine changes. A budget fails here from now on only when the
#: app does more work on the rig — which is what the file is for. On another machine the times have
#: to be measured again (`python -m pytest tests/test_speed_budget.py -s -q` prints every one).
#:
#: LOCAL FIX L61 (rig 2026-12-10, on the driver's word): **the work counts are what the app does
#: today.** They had been left at the numbers of the releases that wrote them while the app's own
#: work fell, so a page could do nine times today's work and pass. The counts are exact — the same
#: in eight runs of this file out of eight on the rig, and they do not depend on the machine:
#:
#: | subject | count today | limit was |
#: |---|---|---|
#: | cold history, `classify._num` calls | 1,350 | 990,966 |
#: | warm history, `stat` calls a render | 28 | 259 |
#: | a 28-lap report, `stat` calls | 30 | 173 |
#: | lines with the ideal, `stat` calls | 139 | 283 |
#: | /api/sessions, `stat` calls | 16 | 16 |
#:
#: A change that needs one more has to say so here and raise the number — that is the check.
BUDGET: dict[str, dict[str, Any]] = {
    "cold history": {
        "measured_cpu_s": 0.578,
        "budget_cpu_s": 1.39,
        "work": {"classify_num_calls": 1_350, "rows": 29_124},
        "fixture": "the 3-drive pool, `facts`/`verdicts` at an empty state root, no sweep claim",
        "command": "GET /history (first render in the process)",
        "fix": "laps/classify.py's per-cell `_num` loop over the raw rows (34 calls a row: the "
               "measured cost of the whole cold page)",
    },
    "warm history": {
        "measured_cpu_s": 0.0078,
        "budget_cpu_s": 0.0188,
        #: v0.4.3: 28 → **31**, 30 → **33**, 139 → **142**, 16 → **19** — one `stat` a drive for the
        #: optional `driver.json` sidecar (`core.driver.stamp`, asked once per folder per request
        #: inside `one_walk`). Three drives, three stats; CPU did not move.
        "work": {"stat_calls": 31},
        "fixture": "the 3-drive pool with every answer the sweep builds",
        "command": "GET /history, 30 times, least CPU",
        "fix": "core.session.list_session_folders — a render asks the pool once (one walk); a second "
               "walk per folder is the rig's 379,147 stat calls",
    },
    "a 28-lap report": {
        "measured_cpu_s": 0.0078,
        "budget_cpu_s": 0.0188,
        "work": {"stat_calls": 33},
        "fixture": "the 28-lap Ringside drive, after the warm-up",
        "command": "GET /session/<28-lap drive>?tab=report, 20 times, least CPU",
        "fix": "core.serve.analysis_report / laps.facts.read_drive — a page reads the drive's record; "
               "a page that builds it is the rig's 36.27 s Report during a sweep",
    },
    "lines with the ideal": {
        "measured_cpu_s": 0.0313,
        "budget_cpu_s": 0.075,
        #: v0.3.35: 257 → **283**, measured 282 on the 12-drive fixture. The 25 extra `stat` calls are
        #: `core.serve._family_keys` — one `_folder_key` a drive of the family, read once per process to
        #: name **"this drive has no ideal"** so an empty answer is kept (the rig's 16:04 drive: 63.82 s,
        #: then 2.34 s, empty both times, item 4). The page that pays it is the one whose ideal is not
        #: yet answered in this process; on the rig that is one render after a start, and the alternative
        #: is 63.8 s every time. CPU moved 19.0 → 19.0 ms, so the budget rises with the count, not the
        #: time.
        "work": {"stat_calls": 142},
        "fixture": "a 4-lap Ringside drive, after the warm-up; the ideal is offered (`plan.open`)",
        "command": "GET /session/<drive>?tab=lines&withideal=1, 20 times, least CPU",
        "fix": "core.ideal_overlay / analysis.timeloss — the line's own builder. It costs 2.9-3.0 s "
               "on the rig when the ideal is ticked, so this is the page a release must not make slower",
    },
    "a full store read": {
        "measured_cpu_s": 0.0234,
        "budget_cpu_s": 0.0563,
        "work": {"line_points": 25_200, "us_a_point": 0.38, "decode_line_calls": 0},
        "fixture": "the 3-drive pool's whole facts store (36 lap records), memory cache dropped first",
        "command": "for every folder: laps.facts.of_folder(folder, build=False), 5 times, least CPU",
        "fix": "laps/facts.py `unpack_facts` — the `(distance, x, z)` tuples a lap materialises. A line "
               "nobody draws should cost nothing (A3); today it is 0.19 us a point",
    },
    "/api/sessions": {
        "measured_cpu_s": 0.0039,
        "budget_cpu_s": 0.0094,
        "work": {"stat_calls": 19},
        "fixture": "the 3-drive pool with every answer the sweep builds",
        "command": "GET /api/sessions, 30 times, least CPU",
        "fix": "core.serve.list_sessions — it renders inside `one_walk()` (4.20 s -> 0.06 s on the 90-"
               "drive pool); a route that walks per folder is that 4.20 s back",
    },
}


# --------------------------------------------------------------------------------------------- fixture
def _write(base: Path, track: SyntheticTrack, *, laps: int, date_utc: str, source: str = "native",
           hz: float = 20.0) -> Path:
    """One session folder, written the way `ingest.synthetic.write_session` writes it.

    The only difference is `source`: the fixtures of the app's own tests write `"synthetic"`, and a
    folder that is neither `native` nor `native_ams2` has no x/z as far as the Lines tab is concerned
    (`laps.pb.NATIVE_SOURCES`), so the ideal line is summed out of it and then refused — measured here:
    with `source="synthetic"` the ideal is 40.4 s and `serve_tabs.ideal_plan(...).open` is False, and
    the page's `?withideal=1` differs from the plain page by 48 bytes instead of 1,210.
    """
    rows = simulate(track, laps=laps, hz=hz)
    meta = SessionMeta(track=track.name, layout=track.layout, car="F-HIT G1", car_class="F-HIT",
                       date_utc=date_utc, game="AMS2", source=source, sample_hz=hz,
                       track_length_m=track.length_m)
    channels = {
        "game": "AMS2", "source": source, "sample_hz": hz, "distance_source": "synthetic",
        "channels": {name: True for name in CANONICAL_COLUMNS[1:]},
        "wheel_rps_unit": "rev_per_s_synthetic", "gravity_m_s2": G,
        "steering_sign_applied": 1, "note": "synthetic fixture with known ground truth",
    }
    recorder = Recorder(Path(base), meta, channels)
    for row in rows:
        recorder.add(Frame(t_s=row["t_s"], values={key: value for key, value in row.items()
                                                   if key not in ("t_s", "lap")}, lap=row["lap"]))
    return recorder.close().root


def _folders(pool: Path) -> list[Path]:
    """Every drive of the pool, newest first — the order every page walks it in."""
    return sorted((path for path in pool.iterdir() if (path / "session.json").is_file()), reverse=True)


def _laps(folder: Path) -> int:
    return len(list((folder / "laps").glob("lap_*.csv")))


def _rows(folder: Path) -> int:
    return sum(sum(1 for _ in open(lap, encoding="utf-8", errors="replace")) - 1
               for lap in sorted((folder / "laps").glob("lap_*.csv")))


@pytest.fixture(scope="module")
def pool(tmp_path_factory) -> Path:
    """The five drives, built once for the whole file (about 5 s here; 20 s on the rig's disk)."""
    base = tmp_path_factory.mktemp("speed-pool")
    for track, laps, date_utc in DRIVES:
        _write(base, track, laps=laps, date_utc=date_utc)
    folders = _folders(base)
    assert len(folders) == len(DRIVES), [folder.name for folder in folders]
    assert sum(_laps(folder) for folder in folders) == sum(laps for _, laps, _ in DRIVES)
    return base


#: The module-level store overrides, each with the setter that puts it back: a *setter* deletes what
#: it points at (`laps.facts.set_directory` calls `forget()`, which unlinks the records), so a test that
#: re-pointed a store at the warm fixture would delete the warm fixture — measured here, the first
#: version of this file did exactly that and the store read answered 0 of the laps. The state root is an
#: environment variable instead (`core.state.state_root` reads it on every call), and switching it
#: deletes nothing.
OVERRIDES = (
    ("laps.facts", "_DIRECTORY", "set_directory"),
    ("analysis.theory", "_STORE_DIRECTORY", "set_store_directory"),
    ("core.verdicts", "_DIRECTORY", "set_directory"),
    ("core.serve", "_IDEAL_CHUNK_DIRECTORY", "set_ideal_chunk_directory"),
    ("core.warm", "_CLAIM_DIRECTORY", "set_claim_directory"),
)


def _drop_overrides() -> None:
    """Put back any store a leaked test pointed elsewhere, so the state root decides again."""
    import importlib

    for module_name, attribute, setter in OVERRIDES:
        module = importlib.import_module(module_name)
        if getattr(module, attribute, None) is not None:
            getattr(module, setter)(None)


def test_the_fixture_is_the_one_the_budgets_were_measured_on(pool) -> None:
    """The fixture's own shape, asserted before anything is measured on it.

    Three drives, 36 laps, 29,124 rows, 700 line points a lap. Every number in `BUDGET` is a number
    *about this fixture*, so a fixture that quietly changes shape (one fewer drive, a different sample
    rate) would leave six budgets answering a different question — and a budget nobody can interpret is
    worse than no budget. This test asks the fixture first, which also makes it the test the fixture's
    build (about 3 s here) is charged to, instead of the cold page's own measurement.
    """
    folders = _folders(pool)
    assert len(folders) == 3, [folder.name for folder in folders]
    assert sorted(_laps(folder) for folder in folders) == [4, 4, 28]
    assert sum(_laps(folder) for folder in folders) == 36
    rows = sum(_rows(folder) for folder in folders)
    assert 20_000 < rows < 40_000, rows
    source = json.loads((folders[0] / "session.json").read_text(encoding="utf-8"))["source"]
    assert source == "native", (
        f"the fixture's recordings say source={source!r}: only a native folder has x/z for the Lines "
        f"tab, and the ideal would be summed and then refused")
    print(f"\n[speed] fixture: {len(folders)} drives, {sum(_laps(f) for f in folders)} laps, "
          f"{rows:,} rows, {len(json.loads((folders[0] / 'session.json').read_text(encoding='utf-8')))}"
          f" keys in session.json")


@contextmanager
def _state_root(root: Path) -> Iterator[Path]:
    """Keep every store the app has in `root`, and forget everything the last test kept in memory.

    A page's answer can come from five places — the facts store, the verdict store, the theory's grid
    store, the kept ideal chunk and a process-wide `core.memory` cache — and a budget measured while any
    of them still held an earlier test's work would be a budget about nothing. The stores follow
    `SIMCOACH_STATE_ROOT` (`core.state`), so this switches them without deleting a byte of a root the
    warm fixture built; the memory caches are emptied by hand because they are keyed on a folder's
    fingerprint and not on the store's path.
    """
    _drop_overrides()
    previous_root = os.environ.get("SIMCOACH_STATE_ROOT")
    previous_sessions = serve.SESSIONS_DIR
    os.environ["SIMCOACH_STATE_ROOT"] = str(root)
    assert facts.directory().parent.parent == Path(root), (
        f"the facts store is at {facts.directory()}, not under {root}: a module-level override "
        f"survived `_drop_overrides`")
    theory.forget(memory_only=True)
    verdicts.forget()
    laps_read.clear_cache()
    laps_pb.forget()
    memory.forget_all()
    facts.forget(memory_only=True)
    serve._REPORT_CACHE.clear()
    _IDEAL_CHUNKS.clear()
    try:
        yield root
    finally:
        if previous_root is None:
            os.environ.pop("SIMCOACH_STATE_ROOT", None)
        else:
            os.environ["SIMCOACH_STATE_ROOT"] = previous_root
        serve.SESSIONS_DIR = previous_sessions
        theory.forget(memory_only=True)
        verdicts.forget()
        laps_read.clear_cache()
        laps_pb.forget()
        memory.forget_all()
        facts.forget(memory_only=True)
        serve._REPORT_CACHE.clear()
        _IDEAL_CHUNKS.clear()


@pytest.fixture()
def cold_store(tmp_path) -> Path:
    """An empty state root of its own, one per test, so two cold pages are both cold.

    One per test and not one per file: the cold page writes what it works out into its root's verdict
    store, so a second cold page in the same root would answer from the first one's work.
    """
    return tmp_path / "cold"


@pytest.fixture(scope="module")
def warm_store(pool, tmp_path_factory) -> Path:
    """The pool's answers, built **once** by the app's own sweep (`core.warm.warm_laps`).

    Built here and not by each test: it is what an install does, it costs about 7 s of the file's own
    time, and every warm page in the file reads what it leaves behind. The cold page uses `cold_store`,
    which this fixture never touches.
    """
    root = tmp_path_factory.mktemp("speed-warm")
    with _state_root(root):
        serve.SESSIONS_DIR = pool
        account = warm.warm_laps(_folders(pool), pause_s=0.0)
    assert account.get("laps") == sum(laps for _, laps, _ in DRIVES), account
    return root


@contextmanager
def _page_client(pool: Path, root: Path) -> Iterator[TestClient]:
    """A client for the app, with the stores at `root` and nothing of an earlier test in memory."""
    with _state_root(root):
        serve.SESSIONS_DIR = pool
        with TestClient(serve.app) as client:
            yield client


class counted:
    """Count calls of one attribute for the length of a `with` (`counted(laps.classify, "_num")`)."""

    def __init__(self, module: Any, name: str) -> None:
        self.module, self.name = module, name
        self.original = getattr(module, name)
        self.calls = 0

    def __enter__(self) -> "counted":
        original, owner = self.original, self

        def wrapper(*args: Any, **kwargs: Any) -> Any:
            owner.calls += 1
            return original(*args, **kwargs)

        wrapper.__name__ = getattr(original, "__name__", "wrapper")
        setattr(self.module, self.name, wrapper)
        return self

    def __exit__(self, *exc: Any) -> bool:
        setattr(self.module, self.name, self.original)
        return False


class counted_stats:
    """Count `Path.stat` — the syscall the rig's HDD makes expensive (379,147 in one History render)."""

    def __enter__(self) -> "counted_stats":
        self.original = Path.stat
        self.calls = 0
        owner, original = self, self.original

        def stat(path: Path, *args: Any, **kwargs: Any) -> Any:
            owner.calls += 1
            return original(path, *args, **kwargs)

        Path.stat = stat
        return self

    def __exit__(self, *exc: Any) -> bool:
        Path.stat = self.original
        return False


def _child_cpu_s() -> float:
    """The CPU seconds this process's **children** have used — 0 where there is no `resource`.

    Nothing in this file starts a child (`TestClient` runs the app in a thread of *this* process), so
    a page's work is all in `time.process_time()`. The children's half is kept because it cost one
    call on POSIX and because a test that *did* start a child should not silently charge it to nobody.

    **On Windows it is 0, and that is a real limit.** There is no `resource` there. A child's CPU on
    Windows needs `psutil.Process(pid).children()` + `.cpu_times()` for every child (a new package,
    and the driver has not decided on new packages), or `GetProcessTimes` on a handle opened per child
    with `ctypes` (`OpenProcess` + `PROCESS_QUERY_LIMITED_INFORMATION`) — about twenty lines, and the
    handle has to be alive. Neither is added here: this file starts nothing, so the process's own CPU
    is the whole measurement and it is exact on both platforms.
    """
    if resource is None:
        return 0.0
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    return children.ru_utime + children.ru_stime


def _cpu_now() -> float:
    """This process's CPU seconds so far — user and system, this process and its children.

    `TestClient` runs the app in a thread of *this* process, so a page's work is all in here. CPU time
    and not the clock is the instrument because of what the machine did to this file: on a quiet minute
    the cold History's wall clock was 0.73 s; with six heavy jobs on four cores (load average 11.9) the
    same page's wall clock was **1.92 s while its CPU was 0.71 s** — and every other subject moved the
    same way (warm History 7.7 ms wall against 4.3 ms CPU, the 28-lap Report 10.3 against 6.2). A
    wall-clock budget would fail on a busy machine and pass a real regression on a quiet one.

    **The source is `time.process_time()`, which is the same number on both platforms** — on Windows
    `GetProcessTimes` (kernel + user, all threads), on POSIX `clock_gettime(CLOCK_PROCESS_CPUTIME_ID)`,
    which is `RUSAGE_SELF`'s user + system to within the clock's resolution (measured here 2026-12-09:
    15.388 ms against 15.385 ms of `getrusage` over the same work, three trials, every difference
    under 0.005 ms). v0.3.33 read it through `resource` alone, and the rig could not import this file.

    **A reading is not a resolution.** On Windows this clock is updated on the scheduler's tick —
    15.625 ms — so the rig's figures were every one an exact multiple of it (v0.3.34: 0.0156, 0.0312,
    0.0469, 0.0625 s) whatever the page really cost, and a 3.8 ms render was reported as a whole step.
    `_cpu_quantum_s` measures that step and `_cost_of` batches the call until one measurement spans
    four of them; nothing here assumes a step, and this function is still the only clock the budgets
    are read from.
    """
    return time.process_time() + _child_cpu_s()


#: How many steps of the CPU clock one measurement must span, the largest batch it may take, and the
#: fewest measurements a batched subject is timed over. Four: a span is the difference of two *floored*
#: readings, so it can be one step more than the work in it — a measurement that spans four steps
#: therefore over-reports by at most a quarter of a step (3.9 ms of the rig's 15.625 ms clock, 2 us of
#: the development machine's 8), which is inside every budget's 2.4x room. The cap is what stops a subject that costs
#: far less than one step from batching forever: at 256 calls a step is an error of a 256th of itself.
_BATCH_STEPS = 4
_MAX_BATCH = 256
_LEAST_MEASUREMENTS = 3

#: The step of the CPU clock in use, in seconds, once `_cpu_quantum_s` has measured it.
_CPU_QUANTUM: float | None = None


def _cpu_quantum_s() -> float:
    """The smallest step this process's CPU clock can show, in seconds — **measured**, not assumed.

    Read the CPU clock in a tight loop until it moves twice in the same step, and answer that step. On
    the development machine it is a few microseconds — 8.4 us measured inside a pytest run here, the reading being two
    `getrusage` calls whose own cost is the floor — and nothing in this file needs batching. On the rig's Windows it is **15.625 ms**: `time.process_time`
    is `GetProcessTimes` there, and Windows updates a process's CPU time on the scheduler's tick — the
    rig's v0.3.34 log has every figure an exact multiple of it (0.0156, 0.0312, 0.0469, 0.0625 s), and
    that is why a 3.8 ms warm History was reported as 0.0156 s and failed a 9.5 ms budget.

    The step is measured and not written down as `1/64` on `nt`, because the value this file needs is
    the value of *the clock it is actually reading*: the fallback below (`1/64` on Windows, 1 us
    elsewhere) only answers a clock that did not move at all over 50 ms of readings, which no real
    clock does.
    """
    global _CPU_QUANTUM
    if _CPU_QUANTUM is None:
        smallest, seen, reads = None, 0, 0
        previous = _cpu_now()
        deadline = time.perf_counter() + 0.05       # three steps of a 15.625 ms clock
        while reads < 200_000 and time.perf_counter() < deadline:
            now = _cpu_now()
            reads += 1
            moved = now - previous
            previous = now
            if moved > 0:
                if smallest is None or moved < smallest:
                    smallest, seen = moved, 1
                elif moved == smallest:
                    seen += 1
                # a fine clock answers at once; a coarse one has to be seen twice to be believed, and
                # after 2,000 readings the smallest step seen is the answer even if nothing repeated
                if smallest <= 1e-5 or seen >= 2 or reads >= 2_000:
                    break
        _CPU_QUANTUM = smallest if smallest else (1 / 64 if os.name == "nt" else 1e-6)
    return _CPU_QUANTUM


class _Cost(tuple):
    """`(cpu_s, wall_s, answer)` — beside what the number was taken of.

    A tuple, so that every `cpu, wall, answer = _cost_of(...)` in this file still reads the way it did,
    and with the batch beside it so the report and a failure message can say how the number was taken.
    """

    def __new__(cls, cpu: float, wall: float, answer: Any, *, batch: int, calls: int,
                measurements: int, span: float) -> "_Cost":
        self = super().__new__(cls, (cpu, wall, answer))
        self.batch, self.calls = batch, calls
        self.measurements, self.span = measurements, span
        return self


def _cost_of(repeat: int, call: Callable[[], Any]) -> _Cost:
    """The **least CPU** (and the least wall clock) of `repeat` measurements, and the last answer.

    The least and not the average: a page's first render in a fresh process builds caches the next ones
    read, so an average charges that cold work to the page's steady cost — measured here, an average of
    4.6 ms against a least of 4.3 ms for the warm History. The wall clock is returned beside the CPU
    time only so the report can print both (and so a reader can see what the machine was doing); the
    budget is on the CPU, which is the number a neighbour's work does not change.

    **How many calls one measurement is** (v0.3.35, the rig's Windows finding). A finer clock is not
    open to this file: `time.process_time` is `GetProcessTimes` on Windows and `time.thread_time` is
    `GetThreadTimes`, and Windows updates both on the same 15.625 ms scheduler tick, so neither buys a
    digit; `QueryThreadCycleTime`/`QueryProcessCycleTime` answer in CPU cycles, which need a frequency
    that moves with the P-state to become seconds (and the thread one counts one thread, where
    `TestClient` runs the app in another). So the fix is the *batch*: `_cpu_quantum_s` measures the
    step of the clock in use, one measurement calls the subject enough times to span four steps, and
    the span is divided by the calls in it. The resolution becomes a quarter of a step on any platform,
    with no Windows-only code and nothing that has to be believed without a Windows run — and on a
    machine whose clock is fine (the development machine: a few microseconds) everything still costs one call a
    measurement, so the numbers in `BUDGET` are the numbers this file measured before.

    `repeat == 1` is never sized: the one caller is the cold History, whose *first* render in the
    process is the thing being measured, and it costs 400 ms — 26 steps of the rig's clock.
    """
    step = _BATCH_STEPS * _cpu_quantum_s()
    batch, sized = 1, repeat == 1
    cpus: list[float] = []
    walls: list[float] = []
    spans: list[float] = []
    calls, answer = 0, None
    wanted = repeat
    while len(cpus) < wanted:
        before, started = _cpu_now(), time.perf_counter()
        for _ in range(batch):
            answer = call()
        calls += batch
        span, wall = _cpu_now() - before, time.perf_counter() - started
        if not sized and span < step and batch < _MAX_BATCH:
            # this batch did not span four steps of the clock (a page faster than one step reads as no
            # movement at all): size the batch from what it did show and try again — this try is not a
            # measurement, and the page it called is idempotent, which is why `repeat == 1` never comes
            # here.
            grew = batch * math.ceil(step / span) if span > 0 else 0
            batch = min(_MAX_BATCH, max(batch * 2, grew))
            continue
        sized = True
        cpus.append(span / batch)
        walls.append(wall / batch)
        spans.append(span)
        if batch > 1:
            # the batch is what buys the resolution, so the number of measurements is what gives way:
            # a coarse clock must not turn a 30-render budget into 500 renders of the file's own time.
            wanted = min(repeat, max(_LEAST_MEASUREMENTS, repeat // batch))
    return _Cost(min(cpus), min(walls), answer, batch=batch, calls=calls,
                 measurements=len(cpus), span=min(spans))


def _fewest_stats(repeat: int, call: Callable[[], Any]) -> int:
    """The **fewest** `stat` calls any one render made, over `repeat` renders.

    The fewest and not the average, for the same reason as `_cost_of`'s least: a page's first render in a
    fresh process builds the caches the next ones read (`laps.pb`'s native index, the report's record),
    so an average over ten renders charges render one's cold work to the page's steady cost — measured
    here, an average of 366 where every warm render made 183. A regression that walks the pool twice
    shows up in the fewest too: it is the same walk, repeated.
    """
    counts = []
    for _ in range(repeat):
        with counted_stats() as stats:
            call()
        counts.append(stats.calls)
    return min(counts)


def _report(name: str, cost: _Cost, *, work: dict[str, float] | None = None) -> None:
    """One line per subject, on every run: the number the next release reads."""
    entry = BUDGET[name]
    cpu, wall = cost[0], cost[1]
    used = "" if not work else "  " + "  ".join(f"{key} {value:,.2f}" for key, value in work.items())
    taken = "" if cost.batch == 1 else f", {cost.batch} calls a measurement"
    print(f"\n[speed] {name}: {cpu * 1000:.2f} ms of CPU ({wall * 1000:.2f} ms of wall clock{taken}) "
          f"against a {entry['budget_cpu_s'] * 1000:.2f} ms CPU budget, recorded at "
          f"{entry['measured_cpu_s'] * 1000:.2f} ms{used}")


def _failed(name: str, cost: _Cost) -> str:
    entry = BUDGET[name]
    cpu, wall = cost[0], cost[1]
    return (f"{name} took {cpu:.4f} s of CPU on this file's fixture ({entry['fixture']}) "
            f"({wall:.4f} s of wall clock), over its {entry['budget_cpu_s']:.4f} s CPU budget — "
            f"recorded at {entry['measured_cpu_s']:.4f} s when the budget was written, so this release "
            f"made it {cpu / max(entry['measured_cpu_s'], 1e-9):.1f}x more expensive. The number is "
            f"the least of {cost.measurements} measurement(s) of {cost.batch} call(s) each — the CPU "
            f"clock's step here is {_cpu_quantum_s() * 1000:.3f} ms, and one measurement spans "
            f"{_BATCH_STEPS} of them, so the batch is the measurement's resolution and a call is never "
            f"charged one whole step. The last measurement named: {entry['fix']}. Re-measure with "
            f"`python -m pytest tests/test_speed_budget.py -s -q` (the [speed] line prints every "
            f"subject); if the change is right and the cost is acceptable, raise the number here and "
            f"in BUDGET, with the new measurement in the same commit.")


# ---------------------------------------------------------------------------------------- the budget
def test_cold_history_makes_no_answer_it_has_to_work_out_again(pool, cold_store) -> None:
    """`GET /history` with an empty store and no sweep: the page the driver waited 51 s for.

    This is the one budget the specification puts a target on (A2: *the answer is made when the lap is saved*),
    so it is held to the work as well as the seconds: the cold page classifies every lap from its raw
    rows, and that loop is `laps/classify.py`'s `_num` — 34 calls a row, measured on this fixture and on
    the rig's own pool alike. The budget is the call count, and it cannot be met by a faster machine.
    """
    with _page_client(pool, cold_store) as client:
        assert not warm.redo_live(pool), (
            "a sweep claim is live for this pool: the page would answer from the sweep's work and this "
            "would not be a cold page. Nothing in this file starts one; a claim left behind by another "
            "run in the same state root is the cause")
        with counted(classify, "_num") as calls:
            cost = _cost_of(1, lambda: client.get("/history").content)
        cpu, wall, page = cost
        rows = sum(_rows(folder) for folder in _folders(pool))
        _report("cold history", cost, work={"classify._num": calls.calls,
                                            "a row": calls.calls / max(rows, 1)})
        assert page, "the cold History was empty: the fixture did not reach the page"
        budget = BUDGET["cold history"]
        assert calls.calls <= budget["work"]["classify_num_calls"], (
            f"a cold History made {calls.calls:,} `laps.classify._num` calls over {rows:,} rows "
            f"({calls.calls / max(rows, 1):.1f} a row), over the "
            f"{budget['work']['classify_num_calls']:,} this budget allows — the page is working a "
            f"lap's rows out value by value again. The rule is A2's: the answer is made when the lap "
            f"is saved, and a page never makes it. {budget['fix']}")
        assert cpu <= budget["budget_cpu_s"], _failed("cold history", cost)


def test_warm_history_answers_from_what_is_stored(pool, warm_store) -> None:
    """`GET /history` with every answer built: a few small reads and one walk of the pool."""
    with _page_client(pool, warm_store) as client:
        render = lambda: client.get("/history").content
        render()                                  # the first render, so the timing is the warm one
        cost = _cost_of(30, render)
        cpu, wall, page = cost
        stats = _fewest_stats(5, render)
        _report("warm history", cost, work={"stat": stats})
        assert page, "the warm History was empty"
        budget = BUDGET["warm history"]
        assert stats <= budget["work"]["stat_calls"], (
            f"a warm History made {stats:,.0f} `stat` calls a render over "
            f"{len(_folders(pool))} drives (the budget is {budget['work']['stat_calls']}): the pool is "
            f"being walked more than once per render. {budget['fix']}")
        assert cpu <= budget["budget_cpu_s"], _failed("warm history", cost)


def test_a_28_lap_report_reads_the_drive_it_prints(pool, warm_store) -> None:
    """A 28-lap drive's Report after the warm-up: the page the driver complained about (`36.27 s`)."""
    big = max(_folders(pool), key=_laps)
    assert _laps(big) == 28, f"the fixture's long drive has {_laps(big)} laps, not 28"
    with _page_client(pool, warm_store) as client:
        render = lambda: client.get(f"/session/{big.name}", params={"tab": "report"}).content
        render()
        cost = _cost_of(20, render)
        cpu, wall, page = cost
        stats = _fewest_stats(5, render)
        _report("a 28-lap report", cost, work={"stat": stats})
        assert b"<table" in page, "the Report printed no lap table"
        budget = BUDGET["a 28-lap report"]
        assert stats <= budget["work"]["stat_calls"], (
            f"the 28-lap Report made {stats:,.0f} `stat` calls a render, over the "
            f"{budget['work']['stat_calls']} budget: it is reading the pool again. {budget['fix']}")
        assert cpu <= budget["budget_cpu_s"], _failed("a 28-lap report", cost)


def test_lines_with_the_ideal_draws_the_line_it_offers(pool, warm_store) -> None:
    """The Lines tab with the ideal ticked — the rig's 2.9-3.0 s page, and the one that must stay cheap.

    The test asserts first that the fixture really offers an ideal and the page really carries it: a
    budget met by *not drawing the line* would be the worst kind of green test, and this file learned it
    the hard way (a pool written `source="synthetic"` is a pool with no drawable ideal at all).
    """
    ring = next(folder for folder in _folders(pool)
                if "ringside" in folder.name.lower() and _laps(folder) == 4)
    with _page_client(pool, warm_store) as client:
        plain = client.get(f"/session/{ring.name}", params={"tab": "lines"}).content
        ticked = client.get(f"/session/{ring.name}",
                            params={"tab": "lines", "withideal": 1}).content
        assert len(ticked) > len(plain) + 500, (
            f"`?withideal=1` carries {len(ticked) - len(plain)} more bytes than the plain Lines page: "
            f"the ideal line is not being drawn, and this budget would be measuring a page without it")
        render = lambda: client.get(f"/session/{ring.name}",
                                    params={"tab": "lines", "withideal": 1}).content
        cost = _cost_of(20, render)
        cpu, wall, _page = cost
        stats = _fewest_stats(5, render)
        _report("lines with the ideal", cost, work={"stat": stats})
        budget = BUDGET["lines with the ideal"]
        assert stats <= budget["work"]["stat_calls"], (
            f"Lines with the ideal made {stats:,.0f} `stat` calls a render, over the "
            f"{budget['work']['stat_calls']} budget: it is walking the pool again for the ideal's "
            f"candidates. {budget['fix']}")
        assert cpu <= budget["budget_cpu_s"], _failed("lines with the ideal", cost)


def test_a_full_store_read_builds_the_answers_a_page_asks_for(pool, warm_store) -> None:
    """Every drive's facts read back from the store, with the memory cache dropped before each read.

    The rig's number: a full store read is 1,233 ms, of which `decode_line` is 1,025 ms — one Python
    step per stored centimetre. That store is the *old* per-lap JSON; this build's container comes back
    through `laps.factstore.unpack_facts` and costs 0.19 us a point for the tuples it builds. So the
    budget is per point as well as in seconds: a read that starts building lines it does not draw shows
    up as us a point, whatever the pool's size.
    """
    folders = _folders(pool)
    total = sum(laps for _, laps, _ in DRIVES)

    def read_all() -> int:
        found = 0
        for folder in folders:
            entry = facts.of_folder(folder, build=False)
            found += 0 if entry is None else len(entry.laps)
        return found

    with _page_client(pool, warm_store):
        answered = read_all()
        assert answered == total, (
            f"the store answered {answered} of {total} laps: this pool's facts were not built by the "
            f"warm-up, so the read below is not a store read")

        def read_cold() -> int:
            facts.forget(memory_only=True)          # the memory cache, never the records
            return read_all()

        with counted(facts, "decode_line") as calls:
            cost = _cost_of(5, read_cold)
        cpu, wall, _ = cost
        points = 0
        for folder in folders:
            entry = facts.of_folder(folder, build=False)
            points += sum(len(lap_facts.line) for lap_facts in entry.laps.values())
        micro = cpu * 1e6 / max(points, 1)
        _report("a full store read", cost,
                work={"points": points, "us a point": micro, "decode_line": calls.calls / cost.calls})
        budget = BUDGET["a full store read"]
        assert points >= budget["work"]["line_points"] * 0.5, (
            f"the fixture's store holds {points:,} line points, not the "
            f"{budget['work']['line_points']:,} it had when the budget was written: the read below is "
            f"measuring less than it did")
        assert cpu <= budget["budget_cpu_s"], _failed("a full store read", cost)


def test_api_sessions_answers_the_whole_pool_once(pool, warm_store) -> None:
    """`/api/sessions`: the route nobody had timed (4.20 s without the walk, 0.06 s with it)."""
    with _page_client(pool, warm_store) as client:
        render = lambda: client.get("/api/sessions").content
        render()
        cost = _cost_of(30, render)
        cpu, wall, body = cost
        stats = _fewest_stats(5, render)
        _report("/api/sessions", cost, work={"stat": stats})
        assert json.loads(body), "the route answered no drives"
        budget = BUDGET["/api/sessions"]
        assert stats <= budget["work"]["stat_calls"], (
            f"`/api/sessions` made {stats:,.0f} `stat` calls a call, over the "
            f"{budget['work']['stat_calls']} budget: it is walking the pool per folder again, which is "
            f"the route's 4.20 s. {budget['fix']}")
        assert cpu <= budget["budget_cpu_s"], _failed("/api/sessions", cost)


# ------------------------------------------------------------------------------- the open targets
@pytest.mark.xfail(strict=False, reason=(
    "A2's target, open at 8eb0f99: a cold History builds every lap from its raw rows (0.40 s of CPU "
    "here) where a warm one reads what is stored (3.4 ms). When this passes, promote it: give cold "
    "history a budget_cpu_s of 1.5x its own measured number and delete the xfail."))
def test_target_a_cold_history_costs_about_what_a_warm_one_does(pool, cold_store) -> None:
    """*The answer is made when the lap is saved.* A page that finds no answer must not make one.

    The number: the rig's 51 s cold against 0.61 s warm. The target is not "faster" — it is that the
    page's own work stops depending on how many laps the pool holds, so a cold page is within a small
    multiple of a warm one on the same machine (4x and 0.15 s of fixed work are the allowances: build
    the HTML, walk the pool, read the records).
    """
    with _page_client(pool, cold_store) as client:
        cold, _cold_wall, _ = _cost_of(1, lambda: client.get("/history").content)
        warm_cpu, _warm_wall, _ = _cost_of(10, lambda: client.get("/history").content)
    print(f"\n[speed] target: a cold History is {cold * 1000:.1f} ms of CPU against a warm one's "
          f"{warm_cpu * 1000:.1f} ms")
    assert cold <= 4 * warm_cpu + 0.15, (
        f"a cold History costs {cold:.3f} s of CPU against a warm one's {warm_cpu:.4f} s: the page is "
        f"still making the answer the sweep is supposed to have made")


@pytest.mark.xfail(strict=False, reason=(
    "A3's target, open at 8eb0f99: `laps.facts.unpack_facts` materialises every lap's "
    "`(distance, x, z)` tuples inside the store read (0.32-0.39 us of CPU a point here, 1,025 ms of "
    "the rig's 1,233 ms read on the old store). When a store read costs no more than the cumsum, "
    "promote this to a budget of 0.05 us a point."))
def test_target_a_store_read_does_not_build_a_line_nobody_draws(pool, warm_store) -> None:
    """A store read hands back the lap's facts; only a page that draws the line should pay for it."""
    folders = _folders(pool)

    def read_cold() -> int:
        facts.forget(memory_only=True)
        found = 0
        for folder in folders:
            entry = facts.of_folder(folder, build=False)
            found += 0 if entry is None else len(entry.laps)
        return found

    with _page_client(pool, warm_store):
        read_cold()
        cpu, wall, found = _cost_of(7, read_cold)
        points = 0
        for folder in folders:
            entry = facts.of_folder(folder, build=False)
            points += sum(len(lap_facts.line) for lap_facts in entry.laps.values())
    micro = cpu * 1e6 / max(points, 1)
    print(f"\n[speed] target: a store read is {micro:.3f} us of CPU a line point "
          f"({cpu * 1000:.1f} ms for {points:,} points, {found} laps)")
    assert micro <= 0.05, (
        f"a full store read costs {micro:.2f} us a line point: the read is building the drawing line "
        f"for every lap, drawn or not")


# ---------------------------------------------------------------------------------------------- the clock

class _CoarseClock:
    """A clock that moves in steps, the way a process's CPU time does on Windows.

    The rig's v0.3.34 log is the specification: 0.0156, 0.0312, 0.0469, 0.0625 s — every CPU figure an
    exact multiple of 15.625 ms, the tick Windows updates `GetProcessTimes` on, which is the clock
    `time.process_time()` reads there. This class is that clock with no Windows in it: `now()` answers
    the **floored** accumulated time, so two readings a millisecond apart are equal and a reading taken
    just after a step is a whole step above the one before; `work()` is a call whose own cost is real
    and below a step; and every reading costs `read` seconds, as reading a clock does.
    """

    def __init__(self, step: float = 0.015625, read: float = 5e-6) -> None:
        self.step, self.read = step, read
        self.seconds, self.reads = 0.0, 0

    def now(self) -> float:
        self.reads += 1
        self.seconds += self.read
        return (self.seconds // self.step) * self.step

    def work(self, seconds: float) -> Callable[[], float]:
        def call() -> float:
            self.seconds += seconds
            return seconds
        return call


def test_the_clock_s_step_is_measured_and_not_assumed(monkeypatch) -> None:
    """`_cpu_quantum_s` answers the step of the clock in front of it, whichever platform that is.

    Two clocks, one function: the development machine's (a microsecond or two, so nothing needs batching) and the one
    the rig's v0.3.34 log describes (15.625 ms, so everything does). A file that wrote `if os.name ==
    "nt": step = 1/64` would answer the second without ever having seen it; measuring it is what makes
    the coarse-clock test below a test of the code this file runs on the rig and not a test of a
    constant.
    """
    here = sys.modules[__name__]
    real = here._cpu_quantum_s()
    # LOCAL FIX L59 (rig 2026-12-10): on Windows this clock **is** coarse — `GetProcessTimes` moves on
    # the scheduler's tick, which the module docstring itself says (15.625 ms on the rig, measured
    # here as exactly 0.015625). The bound used to be "under a millisecond" on every platform, so the
    # test could never pass on the machine whose clock the file was rewritten for. A step of up to
    # 20 ms is a plausible Windows tick; anywhere else the bound is the one it was.
    plausible = 0.02 if os.name == "nt" else 1e-3
    assert 0 < real < plausible, (
        f"this machine's CPU clock answers in steps of {real} s, which is not a plausible step for "
        f"this platform's process clock (under {plausible} s): the probe is reading something else")
    clock = _CoarseClock()
    monkeypatch.setattr(here, "_cpu_now", clock.now)
    monkeypatch.setattr(here, "_CPU_QUANTUM", None)
    coarse = here._cpu_quantum_s()
    assert coarse == clock.step, (
        f"the probe answered {coarse!r} for a clock that moves in {clock.step!r} s steps: `_cost_of` "
        f"sizes its batch on this number")
    print(f"\n[speed] clock: {real * 1e6:.2f} us a step under this file, and {coarse * 1000:.3f} ms "
          f"for a clock that moves in the rig's v0.3.34 steps")


def test_a_coarse_cpu_clock_still_measures_a_cost_under_one_step(monkeypatch) -> None:
    """A page that costs less than one step of the CPU clock is reported as costing less than one step.

    **This is the rig's v0.3.34 failure, on Linux, with no Windows in it.** The rig's CPU time moves in
    15.625 ms steps, so `test_warm_history_answers_from_what_is_stored` measured 0.0156 s against a
    9.5 ms budget and `test_a_28_lap_report_reads_the_drive_it_prints` 0.0156 s against 15.5 ms — both
    pages cost a fraction of a step, and the file as v0.3.35 shipped it reported the step itself. With
    the clock below installed, the two workloads cost 4 ms and 9 ms of *that* clock's time: both under
    a step, both measured five times as this file measures every budget. An unbatched `_cost_of`
    answers 0.0 or 0.015625 s for each (and the `min` of five finds the 0.0), so `0 < fast` — the first
    assertion here — is what fails without the batch; the two `approx` assertions are what fails if the
    batch is sized from the wrong step.
    """
    here = sys.modules[__name__]
    clock = _CoarseClock()
    monkeypatch.setattr(here, "_cpu_now", clock.now)
    monkeypatch.setattr(here, "_CPU_QUANTUM", None)
    assert here._cpu_quantum_s() == clock.step, "the step was not measured from the clock in use"

    fast = _cost_of(5, clock.work(0.004))
    slow = _cost_of(5, clock.work(0.009))
    print(f"\n[speed] a {clock.step * 1000:.3f} ms clock: a 4.0 ms call reads "
          f"{fast[0] * 1000:.2f} ms ({fast.batch} calls a measurement) and a 9.0 ms call "
          f"{slow[0] * 1000:.2f} ms ({slow.batch})")
    assert 0 < fast[0] < clock.step, (
        f"a call that costs 4 ms of a clock that moves in {clock.step} s steps was measured at "
        f"{fast[0]!r} s: the file has reported the clock's step, or nothing, as the page's cost — the "
        f"rig's v0.3.34 failure")
    assert 0 < slow[0] < clock.step, (
        f"a call that costs 9 ms of a {clock.step} s clock was measured at {slow[0]!r} s")
    assert fast[0] < slow[0], (
        f"4 ms of work and 9 ms of work are not distinguishable on this clock ({fast[0]!r} against "
        f"{slow[0]!r}): the measurement is coarser than the difference between the pages")
    assert fast[0] == pytest.approx(0.004, rel=0.4), fast[0]
    assert slow[0] == pytest.approx(0.009, rel=0.4), slow[0]


def test_the_warm_history_budget_survives_the_rig_s_clock(monkeypatch, pool, warm_store) -> None:
    """The rig's clock, under this file's own page: `/history` is measured at its cost, not at a tick.

    The synthetic test above proves the instrument on a workload only its own clock moves; this one
    puts the rig's clock — 15.625 ms steps, floored exactly as `GetProcessTimes` floors — under the
    real page and compares the number with the same page measured through this machine's clock. Through the
    rig's clock, the file as v0.3.35 shipped it answered 0.0 s or 0.015625 s for this render: 0.0
    passes the budget by measuring nothing, and 0.015625 s fails a 9.5 ms one, which is the rig's log.
    """
    here = sys.modules[__name__]
    tick = 0.015625
    budget = BUDGET["warm history"]
    with _page_client(pool, warm_store) as client:
        render = lambda: client.get("/history").content
        render()
        exact = _cost_of(10, render)
        precise = here._cpu_now
        monkeypatch.setattr(here, "_cpu_now", lambda: (precise() // tick) * tick)
        monkeypatch.setattr(here, "_CPU_QUANTUM", None)
        coarse = _cost_of(10, render)
    print(f"\n[speed] /history through a {tick * 1000:.3f} ms clock: {coarse[0] * 1000:.2f} ms "
          f"({coarse.batch} renders a measurement) against {exact[0] * 1000:.2f} ms through this "
          f"machine's")
    assert coarse.batch > 1, (
        "the render was not batched on a clock that moves in 15.625 ms steps: one measurement cannot "
        "resolve a page that costs a quarter of a step")
    assert 0 < coarse[0] < tick, (
        f"`/history` costs a few milliseconds and was measured at {coarse[0]!r} s through a clock that "
        f"moves in {tick} s steps: the reported cost is the clock's step, or nothing")
    # a batched measurement is a *mean* of `batch` renders, where `exact` is the least of ten single
    # ones, so the two agree to within a factor of two on a busy machine and to within a quarter of a
    # step always — the point of the assertion is that the number is the page's cost at all, which a
    # whole step (5x here) and a zero both fail.
    assert coarse[0] == pytest.approx(exact[0], rel=1.0), (coarse[0], exact[0])
    assert coarse[0] <= budget["budget_cpu_s"], (
        f"`/history` measured {coarse[0]:.4f} s through the rig's clock against its "
        f"{budget['budget_cpu_s']} s budget — the rig's v0.3.34 failure")


def test_a_measurement_spans_several_steps_of_the_clock_in_use(monkeypatch) -> None:
    """The batch is sized from the step, and the number reported is span over calls.

    A controlled clock of 10 us a step (`_CoarseClock`, the same one the two tests above use), not
    the machine's own. The old version pinned `_CPU_QUANTUM` to 10 us while timing `sum(range(20))`
    on the real clock: on Windows `time.process_time` moves in scheduler ticks (15.625 ms on the
    rig), so a 256-call batch of a few hundred nanoseconds is still under one step and the span is
    either 0 or one whole step depending on where the batch lands against the tick — the ~1 in 10
    failure `TEST-RESULTS.txt` names. Nothing about `_cost_of` is platform-dependent: on a clock
    whose step is the pinned one, a call costing 0.4 us of it must be batched past four steps, and
    the reported number must be that call's cost.
    """
    here = sys.modules[__name__]
    step = 1e-5
    call_cost = 0.4e-6                  # a few hundred nanoseconds of the controlled clock
    clock = _CoarseClock(step=step, read=0.0)
    monkeypatch.setattr(here, "_cpu_now", clock.now)
    monkeypatch.setattr(here, "_CPU_QUANTUM", step)

    cost = _cost_of(5, clock.work(call_cost))
    span_wanted = _BATCH_STEPS * step
    assert cost.batch > 1, (
        f"a call of {call_cost * 1e6:.1f} us was measured {cost.batch} call(s) a measurement on a "
        f"clock whose step was pinned to {step} s: the batch was not sized from the step")
    if cost.batch < _MAX_BATCH:
        assert cost.span >= span_wanted, (
            f"one measurement spans {cost.span * 1e6:.1f} us of a clock whose step is {step * 1e6:.1f} "
            f"us, under the {_BATCH_STEPS} steps the batch is sized for")
    else:
        assert cost.batch == _MAX_BATCH
    assert cost[0] == pytest.approx(cost.span / cost.batch), (cost[0], cost.span, cost.batch)
    assert cost[0] == pytest.approx(call_cost, rel=0.25), (
        f"a call costing {call_cost * 1e6:.1f} us of the clock was reported as {cost[0] * 1e6:.2f} "
        f"us ({cost.batch} calls a measurement, span {cost.span * 1e6:.1f} us): the report is not "
        f"the call's cost")


def test_every_budget_is_measurable_on_a_clock_of_any_step() -> None:
    """A budget smaller than one step of the clock is still measurable — the batch, not the budget, grows.

    The rig's tightest budget is `/api/sessions`' 5 ms against a 15.625 ms step: `_cost_of` spans four
    steps and divides, so the step never has to be smaller than the subject. What would defeat it is a
    subject so cheap that the batch hits `_MAX_BATCH` before it spans four steps, so this asks each
    budget's own recorded measurement what batch this clock's step would need and requires it to be
    inside the cap. On the development machine (2 us) every answer is 1; on the rig's clock the largest is about 30.
    """
    step = _BATCH_STEPS * _cpu_quantum_s()
    for name, entry in BUDGET.items():
        needed = math.ceil(step / entry["measured_cpu_s"])
        assert needed <= _MAX_BATCH, (
            f"{name} was recorded at {entry['measured_cpu_s']} s, and a clock whose step is "
            f"{_cpu_quantum_s()} s needs {needed} calls a measurement to span {_BATCH_STEPS} of them — "
            f"over the {_MAX_BATCH} cap, where the error stops shrinking with the batch")


# ------------------------------------------------------------------------------- the file itself

def test_this_file_is_collectable_where_there_is_no_resource_module(monkeypatch) -> None:
    """Windows has no `resource`: this module must import, and measure, with the module blocked.

    The rig's v0.3.33 log: `tests/test_speed_budget.py:62 import resource` →
    `ModuleNotFoundError: No module named 'resource'`, `pytest -m rig` stopped at collection after
    15.6 s, and the release's own speed budget never ran on the machine it exists for. A Linux run can
    see that fault with one line — `sys.modules["resource"] = None` makes `import resource` raise
    ImportError, which is CPython's own rule for a module that is not there — so this test does what
    pytest does on Windows: **collects** the file again (a fresh exec of the whole module) and then
    uses the instrument it produced.

    It is in this file and not in a new one on purpose: the guard belongs next to the import it
    guards, and a reader of the change sees both in one diff.
    """
    monkeypatch.setitem(sys.modules, "resource", None)      # the module is gone, as on Windows
    import importlib.util
    spec = importlib.util.spec_from_file_location("the_speed_budget_without_resource", __file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)                          # collection: the module runs top to bottom
    assert module.resource is None, "the guarded import did not answer `None` with `resource` blocked"
    before = module._cpu_now()
    # Windows' CPU clock moves in 15.625 ms steps, and 200,000 multiplications are about 6 ms of CPU
    # here — under a step, so the reading can be the one before. Ask until it moves (in batches, so a
    # fine clock still answers on the first one) and fail only if it never does.
    for _ in range(40):
        for index in range(100_000):
            index * index
        if module._cpu_now() > before:
            break
    else:
        after = module._cpu_now()
        raise AssertionError(
            f"the CPU clock did not move over 4,000,000 multiplications ({before:.4f} -> {after:.4f}): "
            f"it is not this process's CPU time")
    assert module._child_cpu_s() == 0.0, (
        "a machine with no `resource` cannot report a child's CPU: it must answer 0, and the docstring "
        "of `_child_cpu_s` says what a child would need on Windows")

def test_the_six_speed_subjects_all_have_a_budget() -> None:
    """Every subject the specification names is here, with a fixture, a command, a number and a fix.

    The specification's words: *"Include: cold History with no sweep, warm History, a 28-lap Report, Lines with
    the ideal, a full store read, `/api/sessions`."* A subject that quietly loses its budget is an
    item nobody would notice breaking — the failure `tests/test_suite_budget.py` guards for the
    standing set, one level down.
    """
    wanted = {"cold history", "warm history", "a 28-lap report", "lines with the ideal",
              "a full store read", "/api/sessions"}
    assert set(BUDGET) == wanted, (f"the budget table names {sorted(BUDGET)}, the specification names "
                                   f"{sorted(wanted)}")
    for name, entry in BUDGET.items():
        for key in ("measured_cpu_s", "budget_cpu_s", "fixture", "command", "fix", "work"):
            assert entry.get(key), f"{name} has no {key}"
        assert entry["measured_cpu_s"] > 0, f"{name}: no measurement"
        assert entry["budget_cpu_s"] > entry["measured_cpu_s"], (
            f"{name}: the budget {entry['budget_cpu_s']} s is not above the measurement "
            f"{entry['measured_cpu_s']} s")


def test_the_budgets_are_tight_enough_to_bite() -> None:
    """A budget of a minute would always pass. The rule: at most 3x the number it was measured at.

    Three and not two: the cheapest subject here is 2 ms, six heavy jobs share this machine's four cores,
    and a bound a busy minute can break is a bound the next release would delete. Three is still a bound
    — a page that went from one pass to four fails, and so does the 2x the rig's History moved between
    v0.3.30 and v0.3.31. This is the test that keeps the file honest two releases from now: the
    temptation when a page gets slower is to raise the number until the suite is green, and the only
    defence is a bound on the raising. A release that wants more than 3x has to say why in this file,
    where the next reader sees it — and the measurement (`measured_s`) has to move with it.
    """
    for name, entry in BUDGET.items():
        ratio = entry["budget_cpu_s"] / entry["measured_cpu_s"]
        assert ratio <= 3.0, (
            f"{name}'s budget is {ratio:.1f}x its own measurement ({entry['budget_cpu_s']} s against "
            f"{entry['measured_cpu_s']} s): a budget that loose cannot tell a slow release from a fast "
            f"one")


def test_this_file_is_in_the_standing_set_that_the_rig_runs() -> None:
    """`pytest -m rig` must run these: a budget nothing runs is a comment.

    `tools/rig_set.py`'s `MUST` names this file, and the specification's rule is that `-m rig` stays inside its
    ten minutes. What this test can assert here is the half that is a file: the must-have list names it,
    and `tests/rig-set.txt` (the generated set) carries at least one of its tests. The ten minutes
    themselves are `tests/test_suite_budget.py`'s arithmetic and the rig's own `--measure` run.
    """
    import sys
    sys.path.insert(0, str(REPO / "tools"))
    import rig_set  # noqa: E402  (the selection, not a copy of it)

    named = [pattern for pattern in rig_set.MUST if "test_speed_budget.py" in pattern]
    assert named, "tools/rig_set.py's MUST does not name tests/test_speed_budget.py"
    here = f"tests/{Path(__file__).name}"
    chosen = [name for name in rig_set.read_rig_set() if name.startswith(f"{here}::")]
    assert chosen, (
        f"{here} is a must-have and no test of it is in tests/rig-set.txt: run "
        f"`python tools/rig_set.py --measure --missing`, then `--select`")
    timed = rig_set.load_profile()["seconds"]
    unmeasured = [name for name in chosen if name.split("::", 1)[0] not in timed]
    assert not unmeasured, (
        f"the standing set names tests of this file that have never been timed: {unmeasured} - an "
        f"untimed test is a test nobody decided about. Run `python tools/rig_set.py --measure "
        f"--missing`, then `--select`")
