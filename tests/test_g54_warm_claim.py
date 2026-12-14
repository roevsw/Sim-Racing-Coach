"""G54 (2026-12-05): one sweep per pool, never while a drive is on track, and the ideal chunk
paid once.

The rig's v0.3.25 check, step 1 and step 9:

* **two warm-up processes**, *"one per window, same pool. Both ran from 15 s to about 655 s after
  start, about 565 s of CPU each, and peaked at 1,096 and 1,169 MB private"*;
* **Lines with the ideal is 3.0-3.3 s warm** (v0.3.24 2.0 s): the first chunk arrives in 0.4-0.7 s
  and *"the ideal chunk then takes about 2.6 s more, every time"*; Sebring's quarter-length lap
  1.0-1.2 s;
* and the sweep is 11 minutes of CPU at start-up *"and the driver may start driving"*.

What this file pins, in the order the three fixes were made:

1. **one claim per pool** — a second sweep on the same `sessions` folder does nothing and says so,
   in this process and in a real `python -m core.warm_worker`; a claim whose worker died (or whose
   heartbeat is older than `CLAIM_STALE_S`, the pid-reuse belt) is taken over; a worker on a
   **different** pool still runs;
2. **the sweep never starts while a drive is on track** — `ingest.lifecycle.is_recording`'s rule
   (marker **and** a live pid, so a killed recorder's marker is not a recording): a sweep asked for
   then builds nothing at all and names the drive, and it sweeps the folder once the marker is gone;
   `wait_for_track` waits, or gives up when it is told to;
3. **the ideal chunk is kept under what it is a function of** — the drive's identity, its lap files,
   the ideal's own content digest (`analysis.theory.answer_digest`), the ticked laps, the pool's
   listing and the deciding modules: the second page of the same drive builds no line at all, a
   process that lost its memory (`serve._IDEAL_CHUNKS.clear()`) still answers from the disk record
   without building it, a **different ideal** builds a new one, and `SIMCOACH_IDEAL_CHUNK=0` turns
   the whole thing off.

Every fixture is a synthetic drive built by the test (`ingest.synthetic`), so the file runs on the
rig without its 2 GB of drives.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
import time
import types
from pathlib import Path

import pytest

from analysis import theory
from core import memory, serve, verdicts, warm
from core import ideal_overlay
from ingest import lifecycle
import real_drives
from ingest.synthetic import SyntheticTrack, simulate, write_session
from laps import factstore
from laps import facts as lap_facts
from laps import pb as laps_pb
from test_g44_ideal_line import CORNER, RING as G44_RING, STRAIGHT
from test_g44_ideal_line import _conditions, _write

#: A short ring; two laps of it make a drive whose ideal lap may be quoted (two measurements a
#: sector, so nothing is `thin`) and whose sectors all have x/z, so the line draws.
RING = SyntheticTrack("G54 Warm Ring", "GP", 1_400.0, 5, corners=8, corner_radius_m=25.0)



# ------------------------------------------------------------------------------------------------ fixtures
@pytest.fixture(autouse=True)
def store(tmp_path):
    """Every store in a folder of this test's own — never the app folder's `.cache`."""
    previous_sessions = serve.SESSIONS_DIR
    previous_claims = warm.claim_directory()
    theory.set_store_directory(tmp_path / "theory")       # also points `laps.facts` at tmp_path
    verdicts.set_directory(tmp_path / "verdicts")
    warm.set_claim_directory(tmp_path / "warm")
    serve.set_ideal_chunk_directory(tmp_path / "chunks")
    yield tmp_path
    theory.set_store_directory(None)
    verdicts.set_directory(None)
    warm.set_claim_directory(None)
    serve.set_ideal_chunk_directory(None)
    serve.SESSIONS_DIR = previous_sessions
    del previous_claims
    serve._REPORT_CACHE.clear()
    memory.forget_all()
    laps_pb.forget()


def _drive(base: Path, number: int = 1, laps: int = 2) -> Path:
    """A finished synthetic drive of `laps` laps, in a folder of its own."""
    track = SyntheticTrack(f"G54 Warm Ring {number:02d}", "GP", 1_400.0, number + 1, corners=8,
                           corner_radius_m=25.0)
    return write_session(base, track, laps=laps, hz=20.0)


@pytest.fixture()
def ideal_pool(tmp_path):
    """Two native drives of one car and track whose speed profiles cross.

    One drive alone cannot have a **trusted** ideal lap: every sector's best would be its own best
    lap, the sum would not beat the personal best, and G35d refuses to quote it — so no line is
    offered and there is no chunk to keep. Two drives (the fixture `test_g44_ideal_line` uses, the
    same track and car, one quick on the straights and one out of the corners) splice into an ideal
    lap that is quicker than either, which is what a Lines page draws.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    corner = _write(base, simulate(G44_RING, laps=1, hz=20.0, **CORNER),
                    date_utc="2026-12-01T10:00:00Z")
    straight = _write(base, simulate(G44_RING, laps=1, hz=20.0, **STRAIGHT),
                      date_utc="2026-12-01T12:00:00Z")
    _conditions(corner, label="dry", temp_band="cold")
    _conditions(straight, label="dry", temp_band="cold")
    theory.forget()
    laps_pb.forget()
    return base, straight, corner


def _render(folder: Path, tab: str = "lines", **kwargs) -> str:
    """One page, the way the server sends it — and, when the ideal is asked for, the line it fetches.

    Until v0.3.30 the page's second chunk was the ideal's line and this returned both halves at once.
    The rig's 2026-12-07 check (item 4) split them: the page goes out with the laps and the row saying
    `building the ideal…`, and the line arrives from `GET /session/<id>/ideal`
    (`core.serve_tabs._ideal_fetch_js`). A reader that wants what the browser draws asks the same
    address with the same query — the two answers together are the bytes this function used to
    return, which is what every assertion below is about. The chunk these tests count is the one
    under `slot="address"`, because that is where the splice is built now.
    """
    previous = serve.SESSIONS_DIR
    serve.SESSIONS_DIR = folder.parent
    serve._REPORT_CACHE.clear()
    try:
        page = serve.session_page(folder.name, tab=tab, **kwargs)
        if tab == "lines" and kwargs.get("withideal"):
            page += serve.session_ideal_fragment(folder.name)
        return page
    finally:
        serve.SESSIONS_DIR = previous


def _counted_build(monkeypatch) -> dict:
    """Count `core.ideal_overlay.build_line` — the ideal chunk's expensive half."""
    seen = {"n": 0}
    original = ideal_overlay.build_line

    def counted(*args, **kwargs):
        seen["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(ideal_overlay, "build_line", counted, raising=True)
    return seen


def _chunk_files() -> list[Path]:
    directory = serve.ideal_chunk_directory()
    return sorted(directory.glob("*.json")) if directory.exists() else []


# ------------------------------------------------------------------- 1. one sweep per pool: the claim
def test_a_second_sweep_on_the_same_pool_will_not_start(tmp_path):
    """The rig's two windows, one pool: the second `take_claim` answers `None` and does nothing."""
    pool = tmp_path / "sessions"
    pool.mkdir()
    first = warm.take_claim(pool)
    assert first is not None, "the first sweep did not get the pool"
    assert warm.live_claim(pool) is not None
    assert warm.take_claim(pool) is None, "a second sweep took a pool another one is warming"
    first.release()
    assert warm.live_claim(pool) is None
    second = warm.take_claim(pool)
    assert second is not None, "the pool was never given back"
    second.release()


def test_a_dead_workers_claim_is_taken_over(tmp_path):
    """A worker that was killed leaves a record whose pid is gone: the next sweep runs."""
    pool = tmp_path / "sessions"
    pool.mkdir()
    record = warm.claim_path(pool)
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"v": 1, "pid": 999_999, "touched": time.time(),
                                 "sessions": str(pool)}), encoding="utf-8")
    assert warm.live_claim(pool) is None
    claim = warm.take_claim(pool)
    assert claim is not None, "a dead sweep's claim kept the next one out"
    claim.release()


def test_a_stale_heartbeat_from_a_live_pid_is_not_believed(tmp_path):
    """The pid-reuse belt: our own pid, a heartbeat older than `CLAIM_STALE_S`, is not a sweep."""
    pool = tmp_path / "sessions"
    pool.mkdir()
    record = warm.claim_path(pool)
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"v": 1, "pid": os.getpid(),
                                 "touched": time.time() - warm.CLAIM_STALE_S - 60,
                                 "sessions": str(pool)}), encoding="utf-8")
    assert warm.live_claim(pool) is None
    claim = warm.take_claim(pool)
    assert claim is not None
    claim.release()


def test_a_worker_on_another_pool_still_runs(tmp_path):
    """A claim is per `sessions` folder: a second install (or a replay) is not turned away."""
    one = tmp_path / "one"
    two = tmp_path / "two"
    one.mkdir()
    two.mkdir()
    held = warm.take_claim(one)
    assert held is not None
    try:
        assert warm.live_claim(two) is None
        other = warm.take_claim(two)
        assert other is not None, "a sweep on another pool was refused"
        other.release()
    finally:
        held.release()


def test_the_worker_says_another_sweep_has_the_pool(tmp_path, monkeypatch, capsys):
    """`core.warm_worker.main` — the code the app starts — exits 0 without building anything.

    (`_go_idle` is stubbed: it `nice`s the process, and this one is the test runner. The two-process
    shape itself was measured by hand: two `python -m core.warm_worker` started 3 s apart on a
    2-drive pool — one warmed it, the other printed this line and exited 0.)
    """
    from core import warm_worker

    pool = tmp_path / "sessions"
    pool.mkdir()
    folder = _drive(pool, 1)
    # LOCAL FIX L40: the worker says whether it wants background mode (only while a game runs)
    monkeypatch.setattr(warm_worker, "_go_idle", lambda *_background: None, raising=True)
    held = warm.take_claim(pool)
    assert held is not None
    try:
        code = warm_worker.main([str(folder)])
    finally:
        held.release()
    said = capsys.readouterr()
    assert code == 0
    assert "already warming this pool" in said.err, said.err
    assert lap_facts.read_drive(folder) is None, "the second sweep built the first one's work"


# ------------------------------------------------------- 2. never while a drive is on track
def test_the_sweep_builds_nothing_while_a_drive_is_recorded(tmp_path):
    """A sweep asked for with a live recording marker does nothing, and names the drive it yielded to."""
    pool = tmp_path / "sessions"
    pool.mkdir()
    folder = _drive(pool, 2)
    other = _drive(pool, 3)
    lifecycle.write_marker(folder)                    # as the recorder writes it: our own pid, live
    try:
        assert lifecycle.is_recording(folder) is True
        assert warm.recording_folders(pool) == [folder]
        done = warm.warm_laps([folder, other], pause_s=0.0, defer_while_recording=True)
    finally:
        lifecycle.clear_marker(folder)
    assert done["deferred"] == [str(folder)]
    assert done["folders"] == 0 and done["reports"] == 0 and done["ideals"] == 0
    assert lap_facts.read_drive(folder) is None, "the sweep built a drive that was being recorded"
    assert lap_facts.read_drive(other) is None, "the sweep warmed anything at all"

    done = warm.warm_laps([folder], pause_s=0.0, defer_while_recording=True)
    assert done["deferred"] == [] and done["folders"] == 1
    assert lap_facts.read_drive(folder) is not None, "the sweep never built the drive after the marker"


def test_a_killed_recorders_marker_is_not_a_recording(tmp_path):
    """`ingest.lifecycle`'s rule: the marker of a dead pid is the interrupted folder `recover` fixes."""
    pool = tmp_path / "sessions"
    pool.mkdir()
    folder = _drive(pool, 4)
    other = _drive(pool, 5)
    lifecycle.marker_path(folder).write_text(json.dumps({"pid": 999_999, "opened": time.time()}),
                                             encoding="utf-8")
    assert lifecycle.is_recording(folder) is False
    assert warm.recording_folders(pool) == []
    done = warm.warm_laps([folder, other], pause_s=0.0, defer_while_recording=True)
    assert done["deferred"] == [], "a dead recorder's marker postponed the whole sweep"
    assert done["folders"] == 1 and done["reports"] == 1
    assert lap_facts.read_drive(other) is not None
    # the interrupted folder is the one `ingest.recover` repairs at start-up: the sweep leaves it
    # alone (its marker is still there), and that is one folder, not the pool
    assert lap_facts.read_drive(folder) is None


def test_wait_for_track_waits_until_the_marker_is_gone(tmp_path):
    """The worker's answer to a drive that started: wait, then sweep (`TRACK_POLL_S` is overridden)."""
    pool = tmp_path / "sessions"
    pool.mkdir()
    folder = _drive(pool, 5)
    lifecycle.write_marker(folder)
    worker = threading.Timer(0.05, lambda: lifecycle.clear_marker(folder))
    worker.start()
    try:
        assert warm.wait_for_track([folder], poll_s=0.01) is True
    finally:
        worker.cancel()
        lifecycle.clear_marker(folder)
    assert warm.recording_folders(pool) == []


def test_wait_for_track_gives_up_when_asked_to_stop(tmp_path):
    """A worker told to stop (the app closed) does not sit in the wait for ever."""
    pool = tmp_path / "sessions"
    pool.mkdir()
    folder = _drive(pool, 6)
    lifecycle.write_marker(folder)
    try:
        assert warm.wait_for_track([folder], poll_s=0.01, stop=lambda: True) is False
    finally:
        lifecycle.clear_marker(folder)


# ------------------------------------------------------------- 3. the ideal chunk, paid once
def test_the_ideal_chunk_is_drawn_once_and_the_page_is_the_same_bytes(ideal_pool, monkeypatch):
    """Two visits, one `build_line`: the second page is the first one's bytes, from the kept chunk."""
    _pool, folder, _other = ideal_pool
    seen = _counted_build(monkeypatch)
    first = _render(folder, tab="lines", withideal=1)
    assert seen["n"] == 1, "the first visit did not draw the line"
    assert "ideal" in first
    assert _chunk_files(), "the ideal chunk was not kept"
    second = _render(folder, tab="lines", withideal=1)
    assert seen["n"] == 1, f"the second visit drew the line again ({seen['n']} builds)"
    assert second == first


def test_a_kept_chunk_answers_after_a_restart_without_building_the_line(ideal_pool, monkeypatch):
    """The disk record is the difference between a cold start and a warm one (the rig's 2.6 s)."""
    _pool, folder, _other = ideal_pool
    first = _render(folder, tab="lines", withideal=1)
    serve._IDEAL_CHUNKS.clear()                        # what a new process starts with
    memory.forget_all()

    def refuse(*args, **kwargs):
        raise AssertionError("the kept chunk was not used: the line was built again")

    monkeypatch.setattr(ideal_overlay, "build_line", refuse, raising=True)
    again = _render(folder, tab="lines", withideal=1)
    assert again == first


def test_a_different_ideal_draws_a_new_chunk(ideal_pool, monkeypatch):
    """The ideal's content is part of the chunk's identity: a different sum is a different line."""
    _pool, folder, _other = ideal_pool
    seen = _counted_build(monkeypatch)
    _render(folder, tab="lines", withideal=1)
    assert seen["n"] == 1
    _render(folder, tab="lines", withideal=1)
    assert seen["n"] == 1
    real = theory.answer_digest
    monkeypatch.setattr(theory, "answer_digest",
                        lambda where: "another ideal" if Path(where) == folder else real(where),
                        raising=True)
    _render(folder, tab="lines", withideal=1)
    assert seen["n"] == 2, "a different ideal answered with the old line"


def test_an_install_that_ships_the_same_bytes_does_not_expire_the_measured_grids(tmp_path):
    """`analysis.theory` keys a grid on a **rule version**, not on its files' dates (v0.3.32).

    The history this test has measured across the releases, because it is the same defect each time:

    * v0.3.27 — the fingerprint was `(size, mtime)`, so an install that rewrote the four rule files
      with the same bytes and a new mtime expired every stored sector grid and every stored ideal-lap
      record: the first page after an install re-measured all 62 drives' grids and re-read every lap's
      facts (the Lines tab's 53.4 s of a 66.9 s page on the converted `j4/rigpool`);
    * v0.3.32 — even the content digest that replaced it expires every answer when a **comment** in
      one of the files moves, and it is not the rule the release's finding asks for (*a stored answer
      for a given version stays valid*). The key is `theory.RULES`, an integer, and the guard against
      a forgotten bump is `tests/test_facts_version.py`'s checked-in answers.

    So the property pinned here is the whole of it: the fingerprint is one integer, it is the same
    after an install's new mtimes, and a record written by the previous digest scheme is still
    **accepted** (the migration that keeps this install from throwing away the rig's answers).
    """
    root = Path(theory.__file__).resolve().parent.parent
    files = [root / name for name in
             ("analysis/series.py", "analysis/theory.py", "analysis/drivable.py", "laps/pb.py")]
    theory._FINGERPRINT = None
    before = theory._fingerprint()
    assert isinstance(before, int) and before == theory.RULES, before
    legacy = [theory.STORE_VERSION,
              [[name, (root / name).stat().st_size,
                hashlib.sha1((root / name).read_bytes()).hexdigest()[:40]] for name in
               ("analysis/series.py", "analysis/theory.py", "analysis/drivable.py", "laps/pb.py")]]
    assert theory._code_matches(legacy), "a v0.3.31 grid record is thrown away by this install"
    stamps = [path.stat().st_mtime_ns for path in files]
    try:
        for path, stamp in zip(files, stamps):
            os.utime(path, ns=(stamp, stamp + 5_000_000_000))     # the install's new mtime
        theory._FINGERPRINT = None
        after = theory._fingerprint()
    finally:
        for path, stamp in zip(files, stamps):
            os.utime(path, ns=(stamp, stamp))
        theory._FINGERPRINT = None
    assert after == before, "a new mtime expired every measured grid"


def test_the_kept_chunk_can_be_switched_off(ideal_pool, monkeypatch):
    """`SIMCOACH_IDEAL_CHUNK=0` — a rig measuring the cold chunk on purpose."""
    _pool, folder, _other = ideal_pool
    seen = _counted_build(monkeypatch)
    monkeypatch.setenv(serve.IDEAL_CHUNK_SETTING, "0")
    _render(folder, tab="lines", withideal=1)
    _render(folder, tab="lines", withideal=1)
    assert seen["n"] == 2
    assert _chunk_files() == []


def test_an_install_that_ships_the_same_bytes_keeps_the_drawn_line(ideal_pool, monkeypatch):
    """The kept chunk survives an install that rewrites the rule files with the same bytes.

    v0.3.26 keyed the chunk on those files' **size and mtime**, so every install (the driver's is a
    new folder with the same rules) expired every chunk and each drive's first Lines page paid the
    cold line again — `core.verdicts` had the same defect and stopped paying it in v0.3.26.
    """
    _pool, folder, _other = ideal_pool
    seen = _counted_build(monkeypatch)
    _render(folder, tab="lines", withideal=1)
    assert seen["n"] == 1
    rules = [serve.ROOT / name for name in serve.IDEAL_CHUNK_RULES]
    stamps = [path.stat().st_mtime_ns for path in rules]
    try:
        for path, stamp in zip(rules, stamps):
            os.utime(path, ns=(stamp, stamp + 5_000_000_000))     # an install's new mtime
        serve._IDEAL_CHUNK_FINGERPRINT = None
        _render(folder, tab="lines", withideal=1)
    finally:
        for path, stamp in zip(rules, stamps):
            os.utime(path, ns=(stamp, stamp))
        serve._IDEAL_CHUNK_FINGERPRINT = None
    assert seen["n"] == 1, f"an install's new mtime expired the chunk ({seen['n']} builds)"


def test_a_new_folder_in_the_pool_does_not_expire_the_kept_chunk(ideal_pool, monkeypatch):
    """The rig's own shape (v0.3.27): a drive is recorded every day, first visits must stay cheap.

    v0.3.26 keyed the kept line on the **names of every folder in the pool**, so one new folder moved
    every chunk's key: the rig measured *"First visits still 4-6 s (19:55-2 6.1 s, 20:29-2 5.5 s, 4
    Dec -2 4.6 s)"* although the pages themselves were warm. The line is a function of the laps that
    drew its sectors, and of nothing else, so a folder that drew none cannot move the key.

    Three folders are added after the first page: an empty drive (the rig's twelve empty native
    folders), a drive of a **different track** (it cannot draw a sector of this one), and a drive of
    this track whose laps are all **slower** — the ideal's choice does not move, so its digest does
    not either. The second visit must build no line.
    """
    pool, folder, other = ideal_pool
    seen = _counted_build(monkeypatch)
    _render(folder, tab="lines", withideal=1)
    assert seen["n"] == 1
    digest_before = theory.answer_digest(folder)
    key_before = serve.ideal_chunk_key(folder, [], with_ideal=True, digest=digest_before)
    assert key_before is not None

    # an empty drive: `session.json` and a stream, no laps (the rig's 12 empty native folders)
    empty = pool / "2026-12-06_0900_ams2_g54-ring-empty_f-hitech-g1"
    empty.mkdir()
    (empty / "session.json").write_text(json.dumps(
        {"game": "AMS2", "track": "G54 Ring 00", "layout": "GP", "car": "F HiTech",
         "car_class": "F-Hitech_Gen1", "date_utc": "2026-12-06T09:00:00Z", "format_version": 1,
         "track_length_m": 1_400.0, "source": "native_ams2", "laps": [],
         "channels_source": "measured"}), encoding="utf-8")
    # another track: no sector of this track's ideal can come from it
    write_session(pool, SyntheticTrack("G54 Other Ring", "GP", 900.0, 21, corners=6,
                                       corner_radius_m=30.0), laps=2, hz=20.0)
    # this track, driven slowly and gently: every sector is measured, none of them wins
    _write(pool, simulate(G44_RING, laps=1, hz=20.0, v_max_kmh=200.0, brake_g=0.5, accel_g=0.3,
                          lat_g=0.8), date_utc="2026-12-06T11:00:00Z")
    laps_pb.forget()
    theory.forget(memory_only=True)
    serve._IDEAL_CHUNKS.clear()                    # the rig's visit is a process that has no memory
    memory.forget_all()

    _render(folder, tab="lines", withideal=1)
    digest_after = theory.answer_digest(folder)
    assert digest_after == digest_before, (
        "the added drives changed the ideal itself — the fixture stopped testing what it claims")
    key_after = serve.ideal_chunk_key(folder, [], with_ideal=True, digest=digest_after)
    assert key_after == key_before, "a folder that drew no sector moved the chunk's key"
    assert seen["n"] == 1, f"the first visit after a new folder drew the line again ({seen['n']})"


def test_the_chunk_s_key_names_the_laps_that_drew_it_and_a_rewritten_lap_moves_it(ideal_pool):
    """What the key is made of: the contributing laps, by fingerprint — nothing about the pool.

    A lap the line quotes, rewritten in place (its sector times unchanged, its bytes new), must move
    the key: the drawn line quotes its positions. A lap that drew nothing must not.
    """
    pool, folder, other = ideal_pool
    _render(folder, tab="lines", withideal=1)
    contributors = theory.contributors(folder)
    assert contributors, "the ideal recorded no contributing lap"
    assert all(len(entry) == 4 for entry in contributors), contributors
    drive_names = {entry[0] for entry in contributors}
    assert drive_names <= {folder.name, other.name}, drive_names
    key = serve.ideal_chunk_key(folder, [], with_ideal=True, digest=theory.answer_digest(folder))

    # a lap that drew a sector: touch its bytes (the same values, a new mtime, as a rewrite would)
    drive, number, _size, _mtime = contributors[0]
    lap = lap_facts.laps_of(pool / drive)[int(number)]
    lap.write_bytes(lap.read_bytes())
    os.utime(lap, (time.time() + 5, time.time() + 5))
    laps_pb.forget()
    theory.forget(memory_only=True)
    _render(folder, tab="lines", withideal=1)
    moved = serve.ideal_chunk_key(folder, [], with_ideal=True, digest=theory.answer_digest(folder))
    assert moved != key, "a contributing lap was rewritten and the key did not move"



def test_the_sweep_keeps_the_drive_s_lines_page(ideal_pool):
    """`pages=True`: the sweep renders the page the driver clicks, so the first visit is a read."""
    pool, folder, other = ideal_pool
    done = warm.warm_laps([folder, other], pause_s=0.0, pages=True)
    assert done["pages"] == 2, done
    assert len(_chunk_files()) == 2, "the sweep did not keep both drives' Lines pages"


# ------------------------------------------- 4. what the spawn kept is what `warm.priority` says
# The rig, 2026-12-06, RIG-STEPS step 2: *"`warm.priority` has no `executable` / `why`. `spawn_worker`
# stores them in `LAST_SPAWN`, but `priority_state()` copies only `pid`, `asked` and `started` from it
# (`core/warm.py:462-465`)."* The recorder's own `worker_interpreter` answered the same question
# (`why: venv-launcher`, the base `Python312\python.exe`), so the information existed in both places
# and the one function the rig read dropped it — the app could say which pid it had started and not
# which interpreter that was, which is the half G56 is about.
#
# The two fields are the report; the **rule** is that a field of `LAST_SPAWN` cannot be dropped by
# accident again, so the test below fails by name on whatever is missing rather than on a list of two.
class _FakeProcess:
    """A `Popen` that starts nothing — the sweep's spawn judged by what it was handed."""

    def __init__(self, argv, **kwargs) -> None:
        self.argv = list(argv)
        self.kwargs = kwargs
        self.pid = 4_242
        self.returncode = None

    def poll(self):                                   # `spawn_worker` asks whether it is still running
        return None

    def wait(self, timeout=None):
        return 0


def test_warm_priority_carries_every_field_the_spawn_kept(tmp_path, monkeypatch) -> None:
    """`/api/live/state` → `warm.priority` answers `executable` and `why`, and nothing else is lost.

    A field that is *present and `None`* is the same fault with a different spelling, so the two the
    rig asked for are checked by value as well as by name. Everything else is checked by name alone:
    `set(LAST_SPAWN) <= set(state)`, which is the one line that stops the next field from disappearing.
    """
    from core import no_window

    pool = tmp_path / "sessions"
    pool.mkdir()
    plan = {"executable": r"C:\Users\driver\AppData\Local\Programs\Python\Python312\python.exe",
            "why": "venv-launcher", "launcher": r"C:\sim-coach\.venv\Scripts\python.exe",
            "note": "canned by the test", "env": {}, "creationflags": 0x08000000}

    def launch(module, *args, **_resolved):
        assert module == warm.WORKER_MODULE, module
        return dict(plan, argv=[plan["executable"], "-m", module, *[str(arg) for arg in args]])

    monkeypatch.setattr(no_window, "launch", launch)
    monkeypatch.setattr(warm, "subprocess", types.SimpleNamespace(Popen=_FakeProcess,
                                                                  DEVNULL=subprocess.DEVNULL))
    monkeypatch.setattr(warm, "_WORKER", None)
    monkeypatch.delenv(warm.SETTING, raising=False)
    warm.LAST_SPAWN.clear()
    try:
        child = warm.spawn_worker([pool])
        assert child is not None, "the sweep did not start"
        state = warm.priority_state(pool)
        #: The rule first, so a regression fails **by name** and says what was lost: on the base
        #: commit this is `['at', 'executable', 'flags', 'pid', 'why']` — the two the rig asked for
        #: and three more it never got to ask about.
        dropped = sorted(set(warm.LAST_SPAWN) - set(state))
        assert not dropped, (
            f"`spawn_worker` kept {dropped} and `warm.priority` does not answer with them — the rig "
            f"asked for `executable` and `why` and got neither (RIG-STEPS step 2): {state}")
        assert state["executable"] == plan["executable"], state.get("executable")
        assert state["why"] == "venv-launcher", state.get("why")
        print(f"warm.priority carries {sorted(warm.LAST_SPAWN)}")

        #: and a machine with no sweep still answers with every key, so a caller never has to guess
        warm.LAST_SPAWN.clear()
        quiet = warm.priority_state(pool)
        for key in ("asked", "mode", "confirmed", "priority_class", "error", "note", "running",
                    "worker_pid", "started", "executable", "why", "workers", "claim"):
            assert key in quiet, f"`warm.priority` omits {key} when nothing was spawned: {quiet}"
        assert quiet["executable"] is None and quiet["why"] is None, quiet
    finally:
        warm.LAST_SPAWN.clear()

def test_a_drive_with_no_lap_is_not_a_drive_the_sweep_owes(tmp_path):
    """A lap-less folder must not be in the sweep's `pending` for ever (found in v0.3.33).

    On a 90-drive pool, 26 folders with no readable lap were `_needs_redo` at the start of every
    sweep: a drive with no lap can never be given a drive record, so it was redone on every pass
    (26 → 113 s → 26 → 137 s, indefinitely) and the sweep never converged. The rig sees the same
    folders as the 23 session folders with 0 or 1 lap and no `facts.scb`.
    """
    from core import warm
    from core.session import SESSION_JSON

    folder = tmp_path / "2026-01-01_0000_ams2_empty-ring_f-hit"
    (folder / "laps").mkdir(parents=True)
    (folder / SESSION_JSON).write_text('{"game": "ams2", "track": "Empty Ring"}', encoding="utf-8")
    assert not warm._needs_redo(folder), "a drive with no lap owes the sweep an answer it cannot make"


# ------------------------------------------------- 4. an empty ideal is an answer too (v0.3.35)
def _no_ideal_drive(base: Path) -> Path:
    """One lap of a short ring, **invalid**: `laps.pb.qualifying` refuses it, so there is nothing to add
    up — the shape of the rig's 16:04 drive (a drive whose laps may not be compared answers empty)."""
    import json

    from core import session as session_mod

    folder = write_session(base, SyntheticTrack("G54 No Ideal Ring", "GP", 1_400.0, 5, corners=8,
                                                corner_radius_m=25.0), laps=1, hz=20.0)
    previous = serve.SESSIONS_DIR
    serve.SESSIONS_DIR = base
    try:
        assert ideal_overlay.ideal_lap(folder) is not None, "the fixture has no ideal lap to refuse"
        payload = json.loads((folder / "session.json").read_text(encoding="utf-8"))
        payload["laps"][0]["valid"] = False
        session_mod.write_json_atomic(folder / "session.json", payload)
        laps_pb.forget()
        theory.forget(memory_only=True)
        assert ideal_overlay.ideal_lap(folder) is None, "an invalid lap still had an ideal"
    finally:
        serve.SESSIONS_DIR = previous
    return folder


def test_an_empty_ideal_is_kept_and_the_second_ask_works_it_out_no_more(tmp_path, monkeypatch):
    """The rig's item 4 (v0.3.35): `/ideal` on the 16:04 drive answered **63.82 s**, then **2.34 s**,
    empty both times, and the requirement is one sentence — *"An empty answer costs nothing, every
    time. Store 'this drive has no ideal' as an answer."*

    An empty answer had no identity to be kept under (`answer_digest` is `None`), so every ask paid
    `ideal_lap` over the whole family again. The answer is now kept under the question's own identity —
    the drive, its laps and its family — so the second ask costs a dict lookup and an `""`.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    folder = _no_ideal_drive(base)
    serve.SESSIONS_DIR = base
    serve._REPORT_CACHE.clear()
    asks = {"n": 0}
    original = ideal_overlay.ideal_lap

    def counted(*args, **kwargs):
        asks["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(ideal_overlay, "ideal_lap", counted, raising=True)
    first = _render(folder, tab="lines", withideal=1)
    assert asks["n"] >= 1, "the empty answer was never worked out"
    assert serve.stored_no_ideal(folder) is not None, "the empty answer was not kept"
    assert _chunk_files(), "nothing was written to the chunk store"
    first_asks = asks["n"]
    second = _render(folder, tab="lines", withideal=1)
    assert asks["n"] == first_asks, (
        f"the empty answer was worked out again on the second ask ({asks['n'] - first_asks} more)")
    assert second == first, "the kept answer is not the page the first ask built"


def test_an_empty_ideal_is_a_new_question_when_a_drive_of_the_family_appears(tmp_path, monkeypatch):
    """The other half: the empty answer's key is the **family**, so a drive of the same car, track and
    layout moves it and the question is asked again. That is how an empty ideal becomes a real one."""
    import json
    import shutil

    from core import session as session_mod

    base = tmp_path / "sessions"
    base.mkdir()
    folder = _no_ideal_drive(base)
    serve.SESSIONS_DIR = base
    serve._REPORT_CACHE.clear()
    _render(folder, tab="lines", withideal=1)
    key_first = serve.no_ideal_key(folder)
    assert key_first is not None
    asks = {"n": 0}
    original = ideal_overlay.ideal_lap

    def counted(*args, **kwargs):
        asks["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(ideal_overlay, "ideal_lap", counted, raising=True)
    _render(folder, tab="lines", withideal=1)
    assert asks["n"] == 0, "the kept empty answer was not used"
    #: a second drive of the same car, track and layout — recorded later, in a folder of its own
    later = base / folder.name.replace("2026-01-01_0000", "2026-12-02_0900", 1)
    shutil.copytree(folder, later)
    payload = json.loads((later / "session.json").read_text(encoding="utf-8"))
    payload["date_utc"] = "2026-12-02T09:00:00Z"
    session_mod.write_json_atomic(later / "session.json", payload)
    laps_pb.forget()
    assert serve.no_ideal_key(folder) != key_first, (
        "a new drive of the family left the empty answer's key where it was")
    _render(folder, tab="lines", withideal=1)
    assert asks["n"] == 1, "the question after the new drive was answered from the old record"


# ------------------------------------------- 5. the ideal's own answer is kept (the rig's item 7)
# The rig's measurement is one number — **Lines 0.76 s first visit, 0.98 s second** on a quiet PC —
# and here a warm Lines render of the 16:04 drive is 0.165 s, of which `ideal_plan` →
# `ideal_overlay.ideal_lap` → `analysis.theory.theoretical_best` is **0.071 s**: the ideal's answer
# walked the pool again on every visit because it was only ever in this process' memory
# (`theory.LAST_ANSWER`). The person's ruling: *"yes, store the ideal digest. Build it like the
# verdict store: made during warm-up, not on the first visit; redone only when the drive's laps or
# rules change; checkable with a --verify; with a measured Lines revisit time."*
#
# So the answer is one record per drive in the container `laps.facts` already keeps for it
# (`laps.factstore`'s kind `IDEAL`, under lap `0`), and these tests pin the four things the ruling
# asks for: the sweep writes it, a page does not, a rewritten lap is a miss, and a revisit asks the
# theory nothing — on a synthetic pool and then, measured, on the rig's own Nordschleife.
def _counted_theory(monkeypatch) -> dict:
    """Count the theory's own ask — `ideal_overlay.theoretical_best`, which `ideal_lap` calls.

    The rig's empty-ideal test counts `ideal_overlay.ideal_lap`; this counts one level lower, because
    what the record exists to remove is the *walk*, and a plan answered from the container must reach
    neither.
    """
    seen = {"n": 0}
    original = ideal_overlay.theoretical_best

    def counted(*args, **kwargs):
        seen["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(ideal_overlay, "theoretical_best", counted, raising=True)
    return seen


def _restart() -> None:
    """What a **new process** sees: no report, no chunk in memory, no theory answer, no corpus."""
    serve._REPORT_CACHE.clear()
    serve._IDEAL_CHUNKS.clear()
    memory.forget_all()
    theory.LAST_ANSWER.clear()
    theory.LAST_SOURCES.clear()
    laps_pb.forget()


def _kept_answer(folder: Path) -> dict:
    """The sweep's own two lines: ask the ideal, then keep the answer (`core.warm._build_one`)."""
    assert ideal_overlay.ideal_lap(folder) is not None, "the fixture has no ideal to keep"
    assert serve.keep_ideal_answer(folder), "the record was not written into the drive's container"
    record = serve.stored_ideal_answer(folder)
    assert record is not None, "the record written is not the record this build can read"
    return record


def test_the_ideals_answer_is_kept_and_a_restart_asks_the_theory_no_more(ideal_pool, monkeypatch):
    """The record, the page that must not write it, and a revisit that costs no theory at all.

    The order is the person's ruling: the **sweep** keeps the answer, the **page** never does, and a
    process that has forgotten everything (the chunk in memory, the report, the theory's digest and
    its source list) answers `/ideal` from the record — the same bytes, with
    `analysis.theory.theoretical_best` not called once.
    """
    _pool, folder, _other = ideal_pool
    serve.SESSIONS_DIR = folder.parent
    seen = _counted_theory(monkeypatch)
    first = serve.session_ideal_fragment(folder.name)
    assert first, "the fixture's ideal line was not drawn"
    assert seen["n"] >= 1, "the first visit did not ask the theory"
    assert serve.stored_ideal_answer(folder) is None, (
        "a page wrote the ideal's answer — the ruling is that it is made during warm-up, not on the "
        "first visit")
    record = _kept_answer(folder)
    assert record["digest"] == theory.answer_digest(folder)
    assert record["lean"] is True
    assert [int(entry[1]) for entry in record["contributors"]] == [
        int(number) for _drive, number in sorted(set(theory.LAST_SOURCES[str(folder)]),
                                                 key=lambda pair: (str(pair[0]), pair[1]))], (
        "the record does not name the laps the ideal was drawn from")
    _restart()
    before = seen["n"]
    second = serve.session_ideal_fragment(folder.name)
    assert seen["n"] == before, (
        f"the revisit asked the theory again ({seen['n'] - before} more): the record was not used")
    assert second == first, "the record answered a different line from the one the first visit kept"


def test_the_record_is_written_by_the_sweep_and_a_page_of_the_same_drive_is_the_same_bytes(
        ideal_pool, monkeypatch):
    """`core.warm.warm_laps` keeps it — the install path, not a page — and changes nothing a page draws."""
    _pool, folder, _other = ideal_pool
    serve.SESSIONS_DIR = folder.parent
    drawn = {"n": 0}
    original = ideal_overlay.build_line

    def counted(*args, **kwargs):
        drawn["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(ideal_overlay, "build_line", counted, raising=True)
    page = _render(folder, tab="lines", withideal=1)
    done = warm.warm_laps([folder], pause_s=0, pages=False,
                          stop=lambda: False)
    assert done["ideal_answers"] == 1, f"the sweep kept no ideal answer ({done['ideal_answers']})"
    record = serve.stored_ideal_answer(folder)
    assert record is not None, "the sweep's record is not one this build can read"
    #: **beside the verdicts, in the drive's own container** — the person's ruling — and not in a
    #: folder of its own: one file a drive, so a key that moves leaves no empty folder behind
    container = serve.ideal_answer_container(folder)
    assert container == lap_facts.container_path(folder / "laps" / "lap_001.csv", folder), container
    assert factstore.load(container, kind=factstore.IDEAL, lap=0) is not None
    assert factstore.load_all(container, kind=factstore.FACTS), "the drive has no facts in that file"
    #: the page is the same page: the record changes what a visit *costs*, never what it answers
    _restart()
    assert _render(folder, tab="lines", withideal=1) == page, "the record changed the page's bytes"
    assert drawn["n"] == 1, f"the revisit drew the line again ({drawn['n']} builds)"


def test_a_second_sweep_writes_nothing_at_all(ideal_pool):
    """The rig's item 1, from this store's side: **a restart with nothing new writes nothing**.

    The sweep reaches every drive on every pass, so an unconditional write here would move the date of
    every drive's container at every start — which is the shape of the fault the rig measured at 13
    minutes a start (the v0.3.34 rig check of 2026-12-09, §1: 10 drives whose only change was a sentence
    with "now" in it, and then their verdicts and ideals redone). A record that already says what the
    theory says is not written again, and the container's own date is the evidence.
    """
    _pool, folder, _other = ideal_pool
    serve.SESSIONS_DIR = folder.parent
    first = warm.warm_laps([folder], pause_s=0, pages=False, stop=lambda: False)
    assert first["ideal_answers"] == 1, first["ideal_answers"]
    container = serve.ideal_answer_container(folder)
    before = container.stat()
    content = container.read_bytes()
    second = warm.warm_laps([folder], pause_s=0, pages=False, stop=lambda: False)
    after = container.stat()
    assert container.read_bytes() == content, "the sweep rewrote a container that had not changed"
    assert (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns), (
        f"a second sweep moved the container's date: {before.st_mtime_ns} -> {after.st_mtime_ns} "
        f"(ideal answers written: {second['ideal_answers']})")
    assert second["ideal_answers"] == 1, (
        "the second sweep did not recognise the answer it already had")


def test_a_rewritten_lap_is_a_miss_and_the_theory_answers_again(ideal_pool, monkeypatch):
    """Both halves of "redone only when the drive's laps change": its own, and a contributing lap's.

    * a lap of **this** drive rewritten in place moves the record's stamp (`_lap_keys`);
    * a lap of a **contributing** drive rewritten in place does not touch this drive at all — it is
      `_contributors_stand`'s half, and it is the one the record's key cannot see.
    """
    _pool, folder, other = ideal_pool
    serve.SESSIONS_DIR = folder.parent
    _render(folder, tab="lines", withideal=1)
    record = _kept_answer(folder)
    assert serve.stored_ideal_answer(folder) is not None
    seen = _counted_theory(monkeypatch)
    own_lap = sorted(lap_facts.laps_of(folder).values())[0]
    stat = own_lap.stat()
    os.utime(own_lap, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    assert serve.stored_ideal_answer(folder) is None, (
        "a lap of the drive was rewritten and its record still looks fresh")
    _restart()
    before = seen["n"]
    assert serve.session_ideal_fragment(folder.name)
    assert seen["n"] > before, "the rewritten lap did not make the theory answer again"
    #: ...and the other half: a lap of another drive the ideal was drawn from
    _restart()
    record = _kept_answer(folder)
    drawn_from = [entry for entry in record["contributors"] if str(entry[0]) != folder.name]
    assert drawn_from, "the fixture's ideal is made of this drive only: nothing to rewrite elsewhere"
    elsewhere = folder.parent / str(drawn_from[0][0])
    their_lap = lap_facts.laps_of(elsewhere).get(int(drawn_from[0][1]))
    assert their_lap is not None
    stat = their_lap.stat()
    os.utime(their_lap, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    assert serve.read_ideal_answer(folder) is not None, "the record itself was dropped, not just missed"
    assert serve.ideal_answer_stamp(folder) is not None
    assert serve.stored_ideal_answer(folder) is None, (
        "a lap the ideal was drawn from was rewritten and the record still looks fresh")


def test_no_line_here_is_an_answer_too(tmp_path, monkeypatch):
    """A drive whose ideal **cannot be drawn here** answers the address with the kept empty answer.

    The rule the rig's item 4 set for "no ideal" (*"an empty answer costs nothing, every time"*) is the
    same answer one step later. `lonely` is one drive of one lap: every sector is measured once, so the
    sum may not be quoted (G35d) — and this drive *has* x/z, so `has_own_line` says yes and the drive
    cannot be spared the work that way. Before this it paid the theory **and its own whole report** on
    every ask; now the first ask keeps the empty answer under the kept ideal answer's identity
    (`core.serve.NO_LINE_SLOT`) and the next one answers before the report is built.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    folder = _write(base, simulate(G44_RING, laps=1, hz=20.0, **CORNER),
                    date_utc="2026-12-01T08:00:00Z")
    _conditions(folder, label="dry", temp_band="cold")
    serve.SESSIONS_DIR = base
    assert ideal_overlay.has_own_line(folder), "the fixture has no line of its own to measure against"
    record = _kept_answer(folder)
    assert record["digest"], "the refused sum is still an answer with an identity"
    seen = _counted_theory(monkeypatch)
    built = {"n": 0}
    original = serve.analysis_report

    def counted_report(session_id, *args, **kwargs):
        built["n"] += 1
        return original(session_id, *args, **kwargs)

    monkeypatch.setattr(serve, "analysis_report", counted_report, raising=True)
    first = serve.session_ideal_fragment(folder.name)
    assert first == "", "a sum the Report may not quote was drawn anyway"
    assert serve.stored_no_line(folder, record) is not None, "the empty answer was not kept"
    asked_first, reports_first = seen["n"], built["n"]
    assert reports_first, "the first ask never reached the drive's report"
    _restart()
    second = serve.session_ideal_fragment(folder.name)
    assert second == ""
    assert seen["n"] == asked_first, "the empty answer was worked out again"
    assert built["n"] == reports_first, "the empty answer was worked out after building the report again"


# ---------------------------------------- 6. the measured Lines revisit on the rig's own Nordschleife
#: **Through `real_drives.drive`, never a path built here** — on the rig the driver's own copy is in
#: `sessions/`, and a hand-built `.scratch` path would skip there (the rule `test_no_test_module_builds_
#: a_drive_path_itself` states).
NURB_1604 = real_drives.drive("2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3")
NURB_1603 = real_drives.drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")


def _nordschleife_pool() -> Path | None:
    """The pool the two windows of the 16:03/16:04 drive sit in, or `None` when this machine has not both.

    A pool that does not hold **both** windows is not this measurement's: the 16:04 drive is 16:03
    recorded through SimHub, so its ideal lap exists and its line is in the native one — which is the
    whole shape of the two answers below. `drive()` prefers `sessions/` (the rig's own) and falls back
    to `.scratch/`; the two windows must come from the **same** root, because the test sets
    `SESSIONS_DIR` to it.
    """
    first, second = Path(NURB_1604), Path(NURB_1603)
    if first.parent != second.parent:
        return None
    if not ((first / "session.json").is_file() and (second / "session.json").is_file()):
        return None
    return first.parent


def test_the_lines_revisit_on_the_real_nordschleife_asks_the_theory_no_more(tmp_path, monkeypatch):
    """The measured half of the ruling: **a Lines revisit costs no theory**.

    Measured here (`SIMCOACH_STATE_ROOT` in tmp, so every store is this test's own) on the two windows
    of the 2026-11-29 16:03 Nordschleife drive:

    * `2026-11-29_1604_…` (the SimHub window, the rig's item 7 drive): its ideal lap is the family's
      (7:20.678) and its line is in the native window, so `/ideal` owes an empty answer — and the walk
      that decided that was `analysis.theory.theoretical_best` on **every** visit;
    * `2026-11-29_1603_…-2` (the native window): `/ideal` answers the line, kept in the chunk store —
      and the theory was still asked on every visit, because the chunk's key wants a digest only the
      theory could name.

    Both now answer from the record the sweep keeps. The numbers this test prints (first visit,
    revisit, and the theory calls of each) are the measurement; the assertions are that a revisit asks
    the theory **not once**, answers the same bytes, and costs a fraction of the first visit.
    """
    pool = _nordschleife_pool()
    if pool is None:
        pytest.skip(f"neither {NURB_1604} nor {NURB_1603} is in .scratch or sessions/ "
                    f"on this machine")
    serve.SESSIONS_DIR = pool
    serve._REPORT_CACHE.clear()
    laps_pb.forget()
    theory.forget(memory_only=True)
    measured: dict[str, tuple[float, float, int, int]] = {}
    for folder in (Path(NURB_1604), Path(NURB_1603)):
        name = folder.name
        #: **the cold visit, before the record exists**: the walk the rig measured on every visit
        seen = _counted_theory(monkeypatch)
        _restart()
        started = time.perf_counter()
        cold = serve.session_ideal_fragment(name)
        cold_s = time.perf_counter() - started
        asked_cold = seen["n"]
        assert serve.stored_ideal_answer(folder) is None, (
            f"{name}: a page wrote the ideal's answer — the ruling is that it is made during warm-up")
        #: ...and the sweep keeps the answer, exactly as `core.warm._build_one` does
        record = _kept_answer(folder)
        assert record["digest"] == theory.answer_digest(folder)
        settled = seen["n"]
        _restart()
        started = time.perf_counter()
        first = serve.session_ideal_fragment(name)
        first_s = time.perf_counter() - started
        asked_first = seen["n"] - settled
        _restart()
        started = time.perf_counter()
        second = serve.session_ideal_fragment(name)
        revisit_s = time.perf_counter() - started
        asked_second = seen["n"] - settled - asked_first
        measured[name] = (cold_s, revisit_s, asked_cold, asked_second)
        assert first == second == cold, f"{name}: the record answered different bytes"
        assert asked_cold >= 1, f"{name}: the drive the sweep never reached asked no theory either"
        assert asked_first == 0, f"{name}: the kept answer still cost {asked_first} theory walk(s)"
        assert asked_second == 0, (
            f"{name}: the revisit asked the theory {asked_second} more time(s) — {cold_s:.3f} s cold, "
            f"{first_s:.3f} s from the record, {revisit_s:.3f} s revisited")
        #: a bound, not a ratio: the first visit builds a line (1.3 s here, 2.6 s on the rig) and the
        #: revisit answers a container and a kept chunk. Half a second is far above any machine's
        #: error on that and far below what a rebuild costs.
        assert revisit_s < 0.5, (
            f"{name}: a revisit cost {revisit_s:.3f} s — the measurement the ruling asks for is a Lines "
            f"revisit that costs no theory, and this one costs {asked_second} walks")
    for name, (cold_s, revisit_s, asked_cold, asked_second) in measured.items():
        print(f"[measured] {name}: cold {cold_s:.3f} s ({asked_cold} theory), "
              f"revisit {revisit_s:.3f} s ({asked_second} theory)")


# ------------------------------------------------- 7. the tool: report-only by default, `--fill` writes
def test_the_store_tool_verifies_reports_and_fills(tmp_path, capsys):
    """`tools/ideal_store.py` — the checkable half of the ruling (*"checkable with a --verify"*).

    Three states are named, because they mean three different things to the next sweep: **missing** (a
    drive the sweep never reached), **stale** (the identity moved: a lap of the drive, a rule file, or a
    lap the ideal was drawn from) and **wrong** (the identity is current and the digest is not the
    answer the theory gives now — the one case a record's own key cannot see). `--verify` writes
    nothing and exits 1 while anything is named; `--fill` is the install path.
    """
    import sys as _sys
    import json as _json

    _sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import ideal_store  # noqa: E402

    base = tmp_path / "sessions"
    base.mkdir()
    folder = _write(base, simulate(G44_RING, laps=1, hz=20.0, **CORNER),
                    date_utc="2026-12-01T08:00:00Z")
    _conditions(folder, label="dry", temp_band="cold")
    serve.SESSIONS_DIR = base
    assert ideal_store.main(["--verify", "--pool", str(base)]) == 1
    assert "missing" in capsys.readouterr().out, "a drive with no record was not named"
    assert ideal_store.main(["--fill", "--pool", str(base)]) == 0
    capsys.readouterr()
    assert ideal_store.main(["--verify", "--pool", str(base)]) == 0
    read = capsys.readouterr().out
    assert "1 ok" in read and "0 wrong" in read, read
    #: a **stale** record says so by name: the lap it was made from is not the file it names any more
    lap = sorted(lap_facts.laps_of(folder).values())[0]
    stat = lap.stat()
    os.utime(lap, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    assert ideal_store.main(["--verify", "--pool", str(base)]) == 1
    stale = capsys.readouterr().out
    assert "stale" in stale, stale
    #: ...and `--wrong` is the pool changing around the drive: the record's key is current and its
    #: digest is not. Simulated by rewriting the record with a digest that is not the theory's.
    assert ideal_store.main(["--fill", "--pool", str(base)]) == 0
    capsys.readouterr()
    record = serve.read_ideal_answer(folder)
    assert record is not None
    stamp, kept = record
    serve.keep_ideal_answer(folder, record={"digest": "0" * 40,
                                            "contributors": kept["contributors"], "lean": True})
    assert ideal_store.main(["--verify", "--pool", str(base)]) == 1
    wrong = capsys.readouterr().out
    assert "wrong" in wrong, wrong
    del _json
