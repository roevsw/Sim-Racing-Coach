"""History costs a small constant per folder, not the square of the pool (v0.3.31).

**The rig's number** (2026-12-07 rig check, item 1): History **30.3 s every time with the PC idle**
over **89 folders**, and its cProfile named the cause — `list_session_folders` called **1,153 times
in one render**, `is_drive` **102,617**, **379,147 `stat` calls (14.8 s)** and 70,333 `listdir` on
the HDD. `laps.pb._window_indexes` walked a sessions folder twice (`list_session_folders`, then
`_native_signature`, which walks again) **before** it looked at its cache, and it is called once per
candidate folder — so the cost of one render was the square of the pool. At the base commit here the
same render on 90 folders was **3.06 s, 668,015 `stat`, 964 walks**; two folders of that were the
answer about one folder, ten times over.

**What is asserted, and why it is a count and not a time.** The rig's disk is a 95 %-full HDD and
ours is an SSD, so seconds do not travel: one `stat` on the rig cost 39 µs in its own profile and
costs 4 µs here. The number that travels is **how many syscalls one render makes** — the same call
sites run on Windows (`nt.stat` is `os.stat`), and a page whose cost per folder is constant is a page
that stays fast when the driver records forty more drives.

Measured here on a 90-folder synthetic pool (one recorded drive hard-linked into 90 folders, half
of them `native_ams2` and half `synthetic`, so `laps.pb._record_candidates` has natives to consider —
the shape of the rig's pool):

=========================================  =========  =========  ==========  ==========
case                                       wall time  `stat`     `scandir`   per folder
=========================================  =========  =========  ==========  ==========
90 folders, first render (cold verdicts)   **1.77 s**    3,691        360          45.0
90 folders, second render (warm)           **0.11 s**    2,701        360          34.0
20 folders, second render (warm)             0.01 s       601         80          34.1
=========================================  =========  =========  ==========  ==========

The per-folder constant is the same at 20 folders as at 90 — that is the whole claim, and it is what
the bound below reads. The fix is `core.session.one_walk`: one request takes **one** look at the
pool (its listing, each folder's identity, each folder's answer) and every page in that request
reads that look.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

import pytest
from core import serve
from core import session as sessions
from core import verdicts
from core import warm
from ingest.synthetic import SyntheticTrack, write_session
from laps import pb

#: The rig has 89 folders; one more costs one more constant.
POOL = 90
SMALLER = 20

#: **The bound, per folder, for one History render.** Measured 34 (warm) and 45 (cold) above; 80 is
#: twice the measured constant and a seventh of what the base commit spent (7,422 per folder on the
#: 90-folder pool: 668,015 ÷ 90). A pool that is walked once per folder cannot approach it; a pool
#: that is walked once per folder *per folder* passes it on the second drive.
PER_FOLDER = 80

#: How much slack the growth ratio allows **over the folder ratio** — not an absolute number.
#:
#: A page walked once per folder costs `(POOL/SMALLER) x` the syscalls of the small pool, plus the
#: constant of its own one walk; a page walked once per folder *per folder* costs
#: `(POOL/SMALLER)^2`. Written as an absolute ratio (`6.0` was the first shape) the bound moves with
#: the machine, because the constant amortises differently at 20 and at 90 folders: measured on the
#: merged tree the ratio came out **6.13** while every per-folder number was one walk (30.1 at 20
#: folders against 41.0 at 90, both inside the per-folder assertion below). So the bound is the folder
#: ratio with half again on top — 4.5 x 1.5 = 6.75 here, which the quadratic base commit (20x) cannot
#: pass and a constant-sized walk overhead cannot fail.
GROWTH_SLACK = 1.5


# ---------------------------------------------------------------------------------------- fixtures
def _copy_of(recorded: Path, target: Path, *, index: int) -> Path:
    """One drive of the pool: `recorded`'s bytes, hard-linked, with its own date and source.

    Hard links, because a 90-folder pool of real bytes would be 400 MB in a test; `session.json` is
    unlinked before it is rewritten so each folder states its own date and no two folders are one
    drive. Half the pool is `native_ams2` and half `synthetic`: that is the rig's mix of native and
    SimHub windows, and it is what makes `laps.pb._record_candidates` do its work (a folder that is
    not native asks the natives of its car/track/layout whether one of them is the record).
    """
    name = f"2026-01-{1 + index // 24:02d}_{index % 24:02d}00_ams2_ring_gp_f-hit-g1"
    folder = target / name
    shutil.copytree(recorded, folder, copy_function=os.link)
    meta_path = folder / "session.json"
    payload = json.loads(meta_path.read_text(encoding="utf-8"))
    meta_path.unlink()
    payload["date_utc"] = f"2026-01-{1 + index // 24:02d}T{index % 24:02d}:00:00Z"
    payload["source"] = "native_ams2" if index % 2 == 0 else "synthetic"
    payload["session_id"] = name
    meta_path.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    return folder


@pytest.fixture(scope="module")
def recorded(tmp_path_factory) -> Path:
    """One real recording, written through the real `Recorder` — what every folder of the pool is.

    The recorder itself writes (`laps.facts` keeps what it measured), so the stores are pointed at this
    fixture's own folder **before** it records: a fixture that leaves an empty `.cache/facts/<drive>` in
    the app folder is the same defect the rig found in v0.3.30, one folder smaller.
    """
    from analysis import theory

    base = tmp_path_factory.mktemp("recorded")
    theory.set_store_directory(base / "theory")          # also `laps.facts`
    try:
        folder = write_session(base / "recorded",
                               SyntheticTrack("Ring", "GP", 1_400.0, 3, corners=8,
                                              corner_radius_m=25.0),
                               laps=2, hz=20.0)
    finally:
        theory.set_store_directory(None)
    assert (folder / "laps").is_dir(), "the fixture drive has no lap files"
    return folder


@pytest.fixture(scope="module")
def pool(recorded, tmp_path_factory) -> Path:
    """`POOL` drives in one sessions folder — the rig's History page, small enough to build here."""
    base = tmp_path_factory.mktemp("sessions")
    for index in range(POOL):
        _copy_of(recorded, base, index=index)
    assert len(list(base.iterdir())) == POOL
    return base


@pytest.fixture()
def store(tmp_path):
    """Every store in a folder of this test's own — never the app folder's `.cache`.

    The same five the page-first deck points at its own folder: the verdict store, the theory store
    (which is also `laps.facts`'s), the kept ideal chunks, the sweep's claims and its page mark. A
    **page** writes two of those by itself (`core.serve_tabs._page_work` raises the mark, the ideal is
    kept in a chunk), so a test that renders one without this would leave `page.json` in the app folder —
    which is exactly what the rig found the suite doing in v0.3.30.
    """
    from analysis import theory
    from core import memory

    previous = (serve.SESSIONS_DIR, warm.claim_directory(), verdicts.directory())
    theory.set_store_directory(tmp_path / "theory")       # also points `laps.facts` at tmp_path
    verdicts.set_directory(tmp_path / "verdicts")
    verdicts.clear()
    warm.set_claim_directory(tmp_path / "warm")
    serve.set_ideal_chunk_directory(tmp_path / "chunks")
    try:
        yield verdicts.directory()
    finally:
        theory.set_store_directory(None)
        verdicts.forget()
        verdicts.set_directory(previous[2])
        warm.set_claim_directory(previous[1])
        serve.set_ideal_chunk_directory(None)
        serve.SESSIONS_DIR = previous[0]
        serve._REPORT_CACHE.clear()
        memory.forget_all()
        pb.forget()


class Counter:
    """`os.stat`/`os.scandir`/`os.listdir` calls made **under one folder**, as one number.

    Paths outside `root` are not counted: pytest, the interpreter and the temp directory do their own
    syscalls while a test runs, and a count that included them would measure the machine instead of
    the page. Every call site this counts runs on Windows too (`Path.stat` is `os.stat` there).
    """

    NAMES = ("stat", "scandir", "listdir")

    def __init__(self, root: Path, monkeypatch) -> None:
        self.root = str(root)
        self.counts = {name: 0 for name in self.NAMES}
        for name in self.NAMES:
            monkeypatch.setattr(os, name, self._wrap(name, getattr(os, name)))

    def _wrap(self, name: str, real):
        def counted(path=".", *args, **kwargs):
            try:
                text = os.fspath(path)
            except TypeError:
                text = ""
            if text.startswith(self.root):
                self.counts[name] += 1
            return real(path, *args, **kwargs)
        return counted

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    def __str__(self) -> str:
        return (f"{self.total} ({', '.join(f'{name} {self.counts[name]}' for name in self.NAMES)})")


@pytest.fixture()
def walked(monkeypatch):
    """Count `core.session.is_drive` — one call per folder per walk of a sessions folder.

    This is the rig's own number (`is_drive` 102,617 times in one History render of 89 folders): it
    is the honest count of *walks*, because a walk is `iterdir` plus `is_drive` on every entry.
    """
    counted = {"n": 0}
    original = sessions.is_drive

    def counting(root):
        counted["n"] += 1
        return original(root)

    monkeypatch.setattr(sessions, "is_drive", counting)
    return counted


def render(folder: Path, table: Path) -> float:
    """One History render against `folder` with the caches pointed at `table`; returns its seconds."""
    previous = serve.SESSIONS_DIR
    serve.SESSIONS_DIR = folder
    try:
        started = time.perf_counter()
        html = serve.history()
        took = time.perf_counter() - started
    finally:
        serve.SESSIONS_DIR = previous
    assert "History" in html
    return took


# ------------------------------------------------------------------- the cost of one History render
def test_history_costs_a_small_constant_per_folder(pool, store, monkeypatch, walked) -> None:
    """One render of 90 folders: a small constant per folder, and **one** walk of the pool.

    The rig's History was 30.3 s every time with the PC idle; 1,153 walks of its 89 folders per
    render, 102,617 `is_drive` calls. Here: one walk (90 `is_drive`), and every syscall under the pool
    counted — the number a Windows machine reproduces, where seconds do not.
    """
    render(pool, verdicts.directory())                      # the first render fills the verdict store
    walked["n"] = 0
    counter = Counter(pool, monkeypatch)
    took = render(pool, verdicts.directory())
    files = 1                                               # History's own output, not the pool's
    per_folder = (counter.total - files) / POOL
    print(f"\nHistory, {POOL} folders, warm: {took:.2f} s, {counter} syscalls under the pool "
          f"= {per_folder:.1f} per folder, {walked['n']} is_drive calls")
    assert per_folder <= PER_FOLDER, (
        f"one History render over {POOL} folders made {counter} syscalls under the pool — "
        f"{per_folder:.1f} per folder, and the bound is {PER_FOLDER}. The base commit (v0.3.30) "
        f"spends 13,321 per folder on this very fixture (7,422 on a 90-folder pool of real drives): "
        f"laps/pb.py walks the sessions folder once per candidate folder instead of once per "
        f"request (`core.session.one_walk`).")
    assert walked["n"] <= 2 * POOL, (
        f"the render walked the sessions folder {walked['n']} times for {POOL} folders "
        f"({walked['n'] / POOL:.1f} per folder): a page must take one look at the pool, "
        f"not one per folder it prints (rig: 1,153 walks, 102,617 is_drive calls)")
    assert took < 15.0, f"a warm History render of {POOL} folders took {took:.1f} s"


def test_history_cost_grows_with_the_pool_not_with_its_square(recorded, pool, store,
                                                             monkeypatch, tmp_path) -> None:
    """Four and a half times the folders may not cost twenty times the syscalls.

    The property behind the rig's 30.3 s: `_window_indexes` walked the pool once **per candidate
    folder**, so a pool of *n* folders cost *n²*. Written as a ratio so no number is pinned to this
    machine or to the repository's drives.
    """
    small = tmp_path / "small"
    small.mkdir()
    for index in range(SMALLER):
        _copy_of(recorded, small, index=index)
    render(small, verdicts.directory())
    counter = Counter(small, monkeypatch)
    render(small, verdicts.directory())
    small_total = counter.total

    #: **the pool's first render, not counted — and this line is a fix of v0.3.35.** Both pools
    #: are compared on their *second* visit (that is what the table in this file's docstring measured)
    #: and the small pool is warmed above; the big one used to be counted on its first, cold render,
    #: which only worked because an earlier test in this file had rendered the same module-scoped pool
    #: first. Under `-n auto` the tests of one file are not one process's, so nothing may lean on that
    #: (measured: 4 workers, cold pool, 53.0 syscalls per folder against 30.1 warm — growth 7.9x for
    #: 4.5x the folders, over the 6.75x this file allows, while every per-folder number was fine).
    render(pool, verdicts.directory())
    counter = Counter(pool, monkeypatch)
    render(pool, verdicts.directory())
    large_total = counter.total

    growth = large_total / max(1, small_total)
    per_small = small_total / SMALLER
    per_large = large_total / POOL
    print(f"\n{SMALLER} folders: {small_total} syscalls ({per_small:.1f} per folder); "
          f"{POOL} folders: {large_total} syscalls ({per_large:.1f} per folder); "
          f"growth {growth:.2f}× for {POOL / SMALLER:.1f}× the folders")
    allowed = GROWTH_SLACK * (POOL / SMALLER)
    assert growth <= allowed, (
        f"{POOL} folders cost {growth:.2f}× the syscalls of {SMALLER} "
        f"({large_total} vs {small_total}) for {POOL / SMALLER:.1f}× the folders, more than the "
        f"{allowed:.2f}× a walk once per folder allows — the cost is growing faster than the pool. "
        f"The base commit was quadratic here: 90 folders, 668,015 stat calls.")
    assert per_large <= 1.6 * per_small + 10, (
        f"the per-folder cost rose from {per_small:.1f} to {per_large:.1f} syscalls as the pool "
        f"grew: a page's cost per folder must not depend on how many folders there are")


# ------------------------------------------------------------------- the pages take one look
def test_a_page_asks_the_pool_once(pool, store, monkeypatch) -> None:
    """The Lines page of one drive holds **one** walk, not one per panel (the rig's 1,153 → 1)."""
    folder = next(path for path in sorted(pool.iterdir()))
    previous = serve.SESSIONS_DIR
    serve.SESSIONS_DIR = pool
    try:
        walked = {"n": 0}
        original = sessions.is_drive

        def counting(root):
            walked["n"] += 1
            return original(root)

        monkeypatch.setattr(sessions, "is_drive", counting)
        serve.session_page(folder.name, tab="lines")
        assert walked["n"] <= 4 * POOL, (
            f"one Lines page walked the pool {walked['n']} times for {POOL} folders "
            f"({walked['n'] / POOL:.1f} per folder): the page, its ideal and its pool answers are "
            f"one look at the disk (`core.session.one_walk`)")
    finally:
        serve.SESSIONS_DIR = previous


def test_a_streamed_page_leaves_no_walk_in_the_thread_that_pulled_it(pool, store) -> None:
    """A streaming response is pulled by whichever thread the server has free.

    `session_page_parts` therefore takes its walk around the **building** of a chunk and not around
    the `yield`: a walk held across a `yield` would be left behind in the stack of the thread that
    built the first half, and every later request on that thread would answer from it. Here the two
    halves are pulled from two threads and neither is left holding anything.
    """
    folder = next(path for path in sorted(pool.iterdir()))
    previous = serve.SESSIONS_DIR
    serve.SESSIONS_DIR = pool
    seen: list[bool] = []
    try:
        parts = serve.session_page_parts(folder.name, tab="lines")

        def pull() -> str | None:
            try:
                return next(parts)
            except StopIteration:
                return None

        import threading

        for index in range(2):
            box: dict = {}

            def worker(index=index, box=box):
                box["part"] = pull()
                box["walk"] = sessions.current_walk()      # this thread's own stack, after the pull

            thread = threading.Thread(target=worker)
            thread.start()
            thread.join()
            seen.append(box["walk"] is None)
            assert box["part"] is not None, f"the page sent no chunk {index}"
        assert all(seen), "a walk was left in the stack of the thread that pulled a chunk"
        assert pull() is None, "the page sent more than its two halves"
        assert sessions.current_walk() is None
    finally:
        serve.SESSIONS_DIR = previous


def test_a_walk_that_is_never_closed_expires(pool, store, monkeypatch) -> None:
    """The belt for a generator nobody closed: an old walk is not a walk any more.

    `one_walk`'s `finally` clears the stack, and this covers the one case it cannot: a request that
    is abandoned with a walk open. `MAX_WALK_S` is the point past which the disk answers again.
    """
    # Below zero, not zero: the clock moves in steps of about 16 ms on Windows, and a walk asked
    # about within one step is 0 s old, which is not more than 0.
    monkeypatch.setattr(sessions, "MAX_WALK_S", -1.0)
    with sessions.one_walk():
        sessions.list_session_folders(pool)
        assert sessions.current_walk() is None, (
            "a walk older than MAX_WALK_S still answered — a thread could go on reading a snapshot "
            "of a pool that has moved")


def test_a_reader_outside_a_page_still_sees_the_disk(pool, store) -> None:
    """The walk is opt-in: a folder made a moment ago is listed a moment later.

    This is what a test (and the recorder) relies on — `one_walk` must never turn `summary` or
    `list_session_folders` into a cache for a caller that did not ask for one look.
    """
    source = sorted(pool.iterdir())[0]
    before = len(sessions.list_session_folders(pool))
    made = pool / "2030-01-01_0000_ams2_ring_gp_f-hit-g1"
    shutil.copytree(source, made, copy_function=os.link)
    try:
        assert made in sessions.list_session_folders(pool)
        assert len(sessions.list_session_folders(pool)) == before + 1
        with sessions.one_walk():
            assert made in sessions.list_session_folders(pool)
            assert sessions.list_session_folders(pool) is not None
    finally:
        shutil.rmtree(made)
    assert made not in sessions.list_session_folders(pool)
