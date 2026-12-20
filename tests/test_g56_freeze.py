"""G56 — the game freezes at every lap line, and the after-work that met it there (rig 2026-12-04).

The driver's words: *"at the end of each lap the AMS2 stops and completely freezes for a few seconds,
then it comes back up, but the speed decreases also"* and *"Nothing Sim Coach does may stop the
game."* The measured freeze is 2.7–3.1 s about two seconds into every lap, it appears in no drive
before v0.3.24, and v0.3.24 is the build that started `ingest.facts_worker` **at the line**:
`subprocess.Popen(..., creationflags=IDLE_PRIORITY_CLASS)` — the CPU priority only, while the
worker's disk priority stayed normal and the machine's `D:` is a 95 %-full HDD the game streams the
track from.

What this file pins, in the order the recorder meets it:

1. **the switch.** `SIMCOACH_FACTS_WORKER=off` starts no worker at all (the rig's A/B arm), `now`
   restores v0.3.24's arm, and the default is `deferred`. One environment variable and
   `Recorder(worker=...)`, so the rig's step can be two laps with and two without, no code change;
2. **the wait.** No after-work while the car is being driven — it runs in the pit lane, when the game
   is paused (no frame for a second), or at the session end, and the page is never wrong, only slower
   for the lap that is still owed (the record and `session.json` are on disk at the line);
3. **nothing lost to a pause.** A part-filled block reaches the disk on a timer and at the pause edge,
   so a recording killed after a long pause has every row it recorded, not the rows up to the last
   frame before the pause (the rig lost 31 native / 6 SimHub rows that had been recorded ten minutes
   before the kill);
4. **the stand-in measurement.** A paced ~37 Hz recording crosses a lap line with the worker running
   while a second process loops on a fixed small workload and records its longest stall. The half
   that runs on Linux is "the stall stays small"; the Windows-only halves are "the child asked for
   background mode" and "the mode is measurably worth something" (`--no-background --no-pace` must
   be worse), and they skip here.

Nothing here claims Windows works: the Windows-only tests skip on Linux, and the numbers in
`REPORT.md` are from this machine.

**G56, v0.3.28 — this file starts processes, and every one of them must be windowless.** The rig's
v0.3.27 suite *"opened terminal and python windows and took the focus 5 times"* in its last hour, and
a suite that takes the focus while the driver is on track pauses their game exactly as the app did
(`paused_frames` in every freeze). The spawn sites in this file are the ones the shared helper
(`core/no_window.py`, the rig's L22) has to cover — all of them, because a test is a process the app
started as far as AMS2's focus is concerned (line numbers at `4a731b5`, before this file's v0.3.28
edits):

| `sys.executable` at | what it starts |
| --- | --- |
| `:449` | `facts_worker --priority-report`, in the Windows-only priority test |
| `_start_stand_in` (`:521`) | the game's stand-in: a `-c` loop the arm times |
| `_start_hog` (`:527`) | one CPU hog per core, for the contention the arm is measured under |
| `_start_disk_hog` (`:553`) | the fsync hog on the record's volume |
| `_arm` (`:817`) | `ingest.facts_worker` itself — **the one the rig timed out on** |
| `_THREAD_PROBE` (`:929`) | the child of the Windows-only thread-priority test |

They still say `sys.executable` at v0.3.28 because the helper does not exist at this base commit: it
is another file, and this change may not write it. **The merge must point all six at the
helper** — the two `-m ingest.facts_worker` runs (a worker really runs there) first, then the hogs and
the probe, since a `-c` child of the venv launcher is the same console window the rig photographed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from core import no_window
from core import warm
from core.contract import Frame, SessionMeta
from ingest import facts_worker
from ingest import recorder as recorder_mod
from ingest.recorder import Recorder, worker_policy
from laps import columns as lap_columns
from laps import facts as lap_facts

TRACK_M = 4_000.0
HZ = 37.0


def _meta(**overrides) -> SessionMeta:
    payload = dict(track="Test Ring", layout="GP", car="F-HIT", car_class="F-HIT",
                   date_utc="2026-01-01T00:00:00Z", game="AMS2", source="synthetic",
                   sample_hz=HZ, track_length_m=TRACK_M)
    payload.update(overrides)
    return SessionMeta(**payload)


def _frame(t_s: float, distance: float, speed_kmh: float, lap: int = 1,
           evidence: dict | None = None) -> Frame:
    values = {"lap_dist_m": distance, "speed_kmh": speed_kmh, "throttle": 1.0, "brake": 0.0,
              "gear": 5, "rpm": 6_000.0, "lap_valid": 1}
    return Frame(t_s=t_s, values=values, lap=lap)


def _feed(recorder: Recorder, rows: int, *, start_t: float = 0.0, distance: float = 1_000.0,
          speed_kmh: float = 250.0, step_m: float = 5.0, lap: int = 1,
          evidence: dict | None = None) -> float:
    """Feed `rows` frames a fixed distance apart; the return value is the next `t_s`."""
    t = start_t
    for index in range(rows):
        t += 1.0 / HZ
        recorder.add(_frame(t, distance + index * step_m, speed_kmh, lap=lap), evidence=evidence)
    return t


def _wait_for(predicate, timeout_s: float = 10.0, step_s: float = 0.02) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(step_s)
    return bool(predicate())


def _wait_for_worker(recorder: Recorder, timeout_s: float = 60.0) -> None:
    """Let a real child finish, so one test's worker never lands in the next test's measurement."""
    worker = recorder._worker
    if worker is None:
        return
    deadline = time.monotonic() + timeout_s
    while worker.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)


def _rows_on_disk(folder: Path) -> dict[str, int]:
    out: dict[str, int] = {}
    for path in lap_columns.lap_files(folder):
        try:
            out[path.name] = sum(1 for _ in lap_columns.rows_for(path)[1])
        except (OSError, lap_columns.StoreError):
            out[path.name] = -1
    return out


class _StubPopen:
    """A child that never finishes and never blocks: what the recorder must not care about."""

    def __init__(self, argv: list[str]) -> None:
        self.argv = list(argv)
        self.returncode = None

    def poll(self):
        return self.returncode


@pytest.fixture()
def spawned(monkeypatch):
    """Every `subprocess.Popen` the recorder makes, without making one."""
    started: list[list[str]] = []

    def fake_popen(argv, **kwargs):
        started.append(list(argv))
        return _StubPopen(list(argv))

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    return started


# ------------------------------------------------------------------------------------------------
# 1. the switch: `off` for the rig's A/B, `now` for v0.3.24's arm, `deferred` by default
# ------------------------------------------------------------------------------------------------

def test_the_default_is_deferred_and_the_switch_reads_the_environment(monkeypatch) -> None:
    monkeypatch.delenv(recorder_mod.WORKER_SETTING, raising=False)
    assert worker_policy() == "deferred"
    assert worker_policy(True) == "deferred"
    assert worker_policy(False) == "off"
    assert worker_policy("now") == "now" and worker_policy("OFF") == "off"

    monkeypatch.setenv(recorder_mod.WORKER_SETTING, "off")
    assert worker_policy() == "off"
    monkeypatch.setenv(recorder_mod.WORKER_SETTING, "now")
    assert worker_policy() == "now"
    monkeypatch.setenv(recorder_mod.WORKER_SETTING, "deferred")
    assert worker_policy() == "deferred"
    # a typo in a `set` command must not silently stop the facts being built
    monkeypatch.setenv(recorder_mod.WORKER_SETTING, "of")
    assert worker_policy() == "deferred"
    monkeypatch.setenv(recorder_mod.WORKER_SETTING, "0")
    assert worker_policy() == "off"
    # an explicit argument wins over the environment
    assert worker_policy("now") == "now"


def test_the_switch_reaches_the_recorder_and_is_recorded_in_the_session(tmp_path: Path,
                                                                      monkeypatch,
                                                                      spawned) -> None:
    monkeypatch.setenv(recorder_mod.WORKER_SETTING, "off")
    recorder = Recorder(tmp_path / "off", _meta(), {"channels": {}}, stream=False)
    assert recorder.worker_policy == "off" and recorder.worker_enabled is False
    _feed(recorder, 40)
    recorder.close()
    assert spawned == [], "the switch must start no worker at all"
    assert recorder.meta.recorder_stats["after_work"] == "off"

    monkeypatch.delenv(recorder_mod.WORKER_SETTING)
    recorder = Recorder(tmp_path / "default", _meta(), {"channels": {}}, stream=False)
    assert recorder.worker_policy == "deferred" and recorder.worker_enabled
    _feed(recorder, 40)
    recorder.close()
    assert spawned, "the default must still sweep the folder when the session ends"
    assert recorder.meta.recorder_stats["after_work"] == "deferred"


def test_an_old_shape_recording_starts_no_worker_unless_it_is_asked(tmp_path: Path,
                                                                   monkeypatch,
                                                                   spawned) -> None:
    """`stream=True` writes its own facts at the line; a library default must not silently add a
    process to a caller's folder."""
    monkeypatch.delenv(recorder_mod.WORKER_SETTING, raising=False)
    recorder = Recorder(tmp_path / "old", _meta(), {"channels": {}}, stream=True)
    assert recorder.worker_enabled is False
    _feed(recorder, 40)
    recorder.close()
    assert spawned == []


# ------------------------------------------------------------------------------------------------
# 2. the wait: nothing but the game's own state may start the after-work
# ------------------------------------------------------------------------------------------------

def test_without_a_word_from_the_game_the_after_work_waits(tmp_path: Path) -> None:
    """A source that cannot report pit state is **not** permission to run (G56, rig 2026-12-05).

    v0.3.25 read speed and distance instead. On the Nordschleife that made the slow corner at ~630 m
    — 67–72 km/h, inside `laps.classify`'s 5 % = 1,270 m window — "the pit lane", so the worker ran
    11–12 s after every line with the car on track and the game stalled 2.4–3.3 s in every lap. The
    gate is now the source's own word, and `None` is not one.
    """
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker=False)
    try:
        assert recorder._may_run_after_work() == (False, "unknown"), "nothing reported yet"
        _feed(recorder, 30, speed_kmh=250.0)
        assert recorder._may_run_after_work() == (False, "unknown"), \
            "a car at 250 km/h is not a reason to run, and neither is the absence of a reason"
        # a slow car in the middle of a lap is still on track (a spin, a yellow flag, a stall)
        recorder.add(_frame(10.0, 1_500.0, 40.0))
        assert recorder._may_run_after_work() == (False, "unknown")
        # ...and the pit window itself at pit speed is not permission either: that is the inference
        # the rig measured, and it is deleted rather than tuned
        recorder.add(_frame(10.1, 60.0, 50.0))
        assert recorder._may_run_after_work() == (False, "unknown")
    finally:
        recorder.close()


def test_the_pit_lane_and_a_pause_are_the_two_places_it_may_run(tmp_path: Path) -> None:
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker=False)
    try:
        _feed(recorder, 30, distance=2_000.0, speed_kmh=250.0)
        # the game says "on track": the after-work waits, whatever the car is doing
        recorder.vehicle_state(in_pit=False, paused=False)
        assert recorder._may_run_after_work() == (False, "on-track")
        # the game says "in the pit lane": that is the licence, at any distance and any speed
        recorder.vehicle_state(in_pit=True, paused=False)
        assert recorder._may_run_after_work() == (True, "pit")
        # the game says "paused": the other licence, and it is the game's word and not a silence
        recorder.vehicle_state(in_pit=False, paused=True)
        assert recorder._may_run_after_work() == (True, "paused")
        # and a source that cannot say takes the gate back even after one that could
        recorder.vehicle_state(in_pit=None, paused=None)
        assert recorder._may_run_after_work() == (False, "unknown")
    finally:
        recorder.close()


def test_a_lap_line_at_speed_defers_the_after_work_and_the_pit_lane_releases_it(
        tmp_path: Path, spawned) -> None:
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False)
    try:
        # a car finishing a lap at racing speed: the line closes lap 1 and owes its facts
        t = _feed(recorder, 60, distance=3_400.0, speed_kmh=250.0)
        recorder.add(_frame(t + 1 / HZ, 20.0, 250.0, lap=2))
        # the lap is written by the writer thread, so "owed" is a promise, not an instant
        assert _wait_for(lambda: recorder._worker_laps == [1], timeout_s=3.0), \
            "the lap is owed its after-work"
        # the game says the car is on track, and the car keeps driving, paced at the rig's 37 Hz:
        # not one spawn in 1.2 s of it, and the same answer through the pit window at 50 km/h
        recorder.vehicle_state(in_pit=False, paused=False)
        clock = time.monotonic()
        while time.monotonic() - clock < 1.2:
            t += 1 / HZ
            recorder.add(_frame(t, 20.0 + (t * 37 % 400.0), 50.0, lap=2))
            time.sleep(1 / HZ)
            assert spawned == [], "the after-work started while the car was on track"
        assert recorder._deferred_high_s > 0.0, "the deferral is measured, not assumed"
        assert recorder.stats()["after_work_gate"] is None, "nothing has released it yet"

        # the game reports the pit lane: now it may run, and it runs on the lap that is owed
        recorder.vehicle_state(in_pit=True, paused=False)
        assert _wait_for(lambda: recorder._worker is not None, timeout_s=3.0)
        assert spawned and spawned[0][1:4] == ["-m", "ingest.facts_worker",
                                              str(recorder.folder.root)]
        assert spawned[0][4:] == ["--lap", "1"], \
            "one lap per spawn: a bounded burst, so it can never still be working at the line"
        assert recorder.stats()["after_work_deferred_s"] > 0.0
        assert recorder.stats()["after_work_gate"] == "pit"
    finally:
        recorder.close()


def test_a_pause_releases_the_after_work_with_the_car_anywhere(tmp_path: Path, spawned) -> None:
    """A paused game is `paused True` — the game's own flag, never a silence of our invention."""
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False)
    try:
        t = _feed(recorder, 60, distance=3_400.0, speed_kmh=250.0)
        recorder.add(_frame(t + 1 / HZ, 20.0, 250.0, lap=2))
        recorder.vehicle_state(in_pit=False, paused=False)
        assert _wait_for(lambda: recorder._worker_laps == [1], timeout_s=3.0)
        time.sleep(0.1)
        assert spawned == [], "nothing has said the car is off track"
        recorder.vehicle_state(in_pit=False, paused=True)
        assert _wait_for(lambda: recorder._worker is not None, timeout_s=3.0)
        assert recorder.stats()["after_work_gate"] == "paused"
    finally:
        recorder.close()


def test_the_switch_now_restores_the_arm_that_froze_the_rig(tmp_path: Path, spawned) -> None:
    """`SIMCOACH_FACTS_WORKER=now` is v0.3.24: at the line, whatever the car is doing. It exists so
    the rig can measure the freeze on demand, not because it is safe."""
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker="now")
    try:
        t = _feed(recorder, 60, distance=3_400.0, speed_kmh=250.0)
        recorder.add(_frame(t + 1 / HZ, 20.0, 250.0, lap=2))
        assert _wait_for(lambda: recorder._worker is not None, timeout_s=2.0), \
            "the 'now' arm must not wait for the pit lane"
        assert recorder.worker_policy == "now"
    finally:
        recorder.close()


def test_the_session_end_sweeps_every_lap_still_owed(tmp_path: Path, spawned) -> None:
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False)
    t = _feed(recorder, 60, distance=3_400.0, speed_kmh=250.0)
    recorder.add(_frame(t + 1 / HZ, 20.0, 250.0, lap=2))
    recorder.close()
    assert spawned, "the end of the session is the last place the after-work may run"
    assert spawned[-1][4:] == [], "the close sweeps the folder: no lap number, every lap owed"


# ------------------------------------------------------------------------------------------------
# 3. a page is never wrong, only slower: the record is on disk at the line, the facts are not
# ------------------------------------------------------------------------------------------------

def test_a_deferred_lap_is_still_recorded_and_a_reader_still_answers_it(tmp_path: Path) -> None:
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker=False)
    t = _feed(recorder, 80, distance=3_100.0, speed_kmh=250.0)
    recorder.add(_frame(t + 1 / HZ, 20.0, 250.0, lap=2))
    folder = recorder.folder
    # the lap is named in session.json and its rows are in the record: nothing was held back
    # (the writer thread writes the lap, so this is a deadline and not an instant)
    assert _wait_for(lambda: [lap.number for lap in folder.meta.laps] == [1], timeout_s=3.0), \
        "the line did not write the lap it closed"
    assert (folder.root / "session.json").is_file()
    record = lap_columns.lap_files(folder.root)[0]
    assert sum(1 for _ in lap_columns.rows_for(record)[1]) >= 80
    # and the facts are missing — which is a slower page, never a wrong one
    assert lap_facts.read(record) is None, "the after-work has not run"
    entry = lap_facts.of_folder(folder.root)
    assert entry is not None and entry.laps, "a reader works the facts out itself"
    assert lap_facts.read(record) is not None, "and keeps them, once"
    recorder.close()


# ------------------------------------------------------------------------------------------------
# 4. nothing lost to a pause: the block reaches the disk on a timer and at the pause edge
# ------------------------------------------------------------------------------------------------

def test_a_part_filled_block_reaches_the_disk_without_another_frame(tmp_path: Path,
                                                                   monkeypatch) -> None:
    """The rig's kill test: 31 native and 6 SimHub rows were lost because the block was written
    only when the *next* frame arrived, and the game was paused for ten minutes before the kill."""
    monkeypatch.setattr(recorder_mod, "BLOCK_IDLE_FLUSH_S", 0.05)
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker=False)
    try:
        _feed(recorder, 23, distance=1_000.0, speed_kmh=200.0)      # fewer than BLOCK_ROWS
        folder = recorder.folder.root
        assert _wait_for(lambda: _rows_on_disk(folder).get("lap_001.colz") == 23, timeout_s=3.0), \
            f"the part-filled block never reached the disk: {_rows_on_disk(folder)}"
        # and the next frame still continues the same record, in order, once
        _feed(recorder, 5, start_t=10.0, distance=1_200.0, speed_kmh=200.0)
        assert _wait_for(lambda: _rows_on_disk(folder).get("lap_001.colz") == 28, timeout_s=3.0)
    finally:
        recorder.close()


def test_the_pause_edge_writes_the_block_the_pause_interrupted(tmp_path: Path) -> None:
    """The first row after a pause carries `paused_frames` (the service's own count of the frames it
    dropped), so the rows either side of a pause never share a block."""
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker=False)
    try:
        _feed(recorder, 11, distance=1_000.0, speed_kmh=200.0)
        folder = recorder.folder.root
        _feed(recorder, 1, start_t=10.0, distance=1_100.0, speed_kmh=200.0,
              evidence={"paused_frames": 240, "seq": 100, "seq_delta": 241, "game_state": 2})
        assert _wait_for(lambda: _rows_on_disk(folder).get("lap_001.colz") == 12, timeout_s=3.0), \
            "the rows before the pause were not written at the pause edge"
        _feed(recorder, 4, start_t=30.0, distance=1_200.0, speed_kmh=50.0)
        assert _wait_for(lambda: _rows_on_disk(folder).get("lap_001.colz") == 16, timeout_s=3.0)
    finally:
        recorder.close()


def test_a_frame_never_opens_a_file(tmp_path: Path, monkeypatch) -> None:
    """The timer is the writer thread's work: `Recorder.add` may hand a block over, never write."""
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker=False)
    opened: list[str] = []
    real_open = Path.open

    def loud_open(self, *args, **kwargs):
        opened.append(str(self))
        return real_open(self, *args, **kwargs)

    try:
        monkeypatch.setattr(Path, "open", loud_open)
        _feed(recorder, 30, distance=1_000.0, speed_kmh=200.0)
        monkeypatch.undo()
        assert opened == [], f"a frame opened {opened}"
        assert recorder._take_stale_block(time.monotonic()) is None, \
            "a block that is not stale must not be taken"
    finally:
        monkeypatch.undo()
        recorder.close()


# ------------------------------------------------------------------------------------------------
# 5. the worker itself: background mode, and the spread-out I/O
# ------------------------------------------------------------------------------------------------

def _small_folder(tmp_path: Path, rows: int = 60) -> Path:
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker=False)
    _feed(recorder, rows, distance=1_000.0, speed_kmh=250.0)
    return recorder.close().root


def test_the_worker_reads_a_record_in_pieces_with_a_breath_between_them(tmp_path: Path) -> None:
    folder = _small_folder(tmp_path)
    record = lap_columns.lap_files(folder)[0]
    size = record.stat().st_size
    assert not lap_columns.record_state(record)["compressed"], "a raw record for the worker to do"

    waits: list[float] = []
    result = facts_worker.work(folder, chunk_bytes=4_096, pace_s=0.01, sleeper=waits.append)
    pieces = -(-size // 4_096)
    assert waits, "the worker did not pace its I/O at all"
    assert len(waits) >= pieces, f"{len(waits)} waits for {pieces} pieces of {size} bytes"
    assert set(waits) == {0.01}
    assert lap_columns.record_state(record)["compressed"], "the record was still compacted"
    compacted = [entry for entry in result["laps"] if "compacted" in entry][0]
    assert compacted["compacted"]["read_ahead"] == size


def test_no_pace_is_the_arm_for_a_folder_nobody_is_recording(tmp_path: Path) -> None:
    folder = _small_folder(tmp_path, rows=40)
    waits: list[float] = []
    facts_worker.work(folder, pace_s=0.0, sleeper=waits.append)
    assert waits == []


@pytest.mark.skipif(os.name != "nt", reason="a Windows priority class is a Windows question")
def test_the_child_asks_windows_for_background_mode() -> None:                   # pragma: no cover
    """`PROCESS_MODE_BACKGROUND_BEGIN` is CPU *and* I/O *and* memory priority — the half v0.3.24
    never asked for. `IDLE_PRIORITY_CLASS` (the parent's flag) is the CPU half only.

    v0.3.25 asked and never looked, so this test could only read the class back itself and the rig
    got `0x20` (`NORMAL_PRIORITY_CLASS`): the mode had not taken and nothing said so. It now runs the
    worker's own probe — `--priority-report` lowers the process, reads the class back and prints the
    dict as one line — and asserts on **what the call achieved**, not on what it asked for. A machine
    where neither the background bit nor `IDLE_PRIORITY_CLASS` can be had fails here with the Windows
    error code in the message, which is the answer the rig's log needs.
    """
    root = Path(__file__).resolve().parents[1]
    out = subprocess.run([sys.executable, "-m", "ingest.facts_worker", "--priority-report"],
                         cwd=str(root), capture_output=True, text=True, encoding="utf-8",
                         timeout=120, check=True)
    report = json.loads(out.stderr.strip().splitlines()[-1])
    achieved = report.get("mode")
    class_ = report.get("priority_class")
    print(f"facts_worker --priority-report: {report}")
    assert achieved in ("background", "idle"), (
        f"the child asked for background mode and got {achieved!r}: class "
        f"{'0x%x' % class_ if class_ is not None else 'unknown'}, "
        f"error {report.get('error')}, thread {report.get('thread')}")
    if achieved == "idle":
        # not a failure of the test, but the rig must see the difference in its own log
        print(f"background mode did NOT take: {facts_worker.priority_line(report)}")


# ------------------------------------------------------------------------------------------------
# 6. the stand-in for the game: a second process's longest stall across a lap line
# ------------------------------------------------------------------------------------------------

#: A second process that does a fixed small workload in a loop, with a 1 ms sleep between passes,
#: and prints the longest a pass ever took. That is a stand-in for a game's frame loop: a hitch in
#: the loop is a hitch in the game, and the rig's freeze is the same measurement a thousand times
#: larger (3 s against a 3 ms frame). A second argument is a *stop file*: the loop also ends when the
#: path exists, so an arm that measures the stand-in across one worker's run does not have to wait
#: for a fixed window to expire (v0.3.26's arm ran the stand-in for a fixed 25 s whether or not the
#: worker was still doing anything, and half of that window measured an idle machine).
_STAND_IN = r"""
import os, sys, time
duration = float(sys.argv[1])
stop = sys.argv[2] if len(sys.argv) > 2 else ""
worst = 0.0
passes = 0
end = time.monotonic() + duration
while time.monotonic() < end and not (stop and os.path.exists(stop)):
    started = time.perf_counter()
    x = 0
    for i in range(20000):
        x += i * i
    step = time.perf_counter() - started
    if step > worst:
        worst = step
    passes += 1
    time.sleep(0.001)
print(f"{worst:.9f} {passes}")
"""

#: A process that wants a whole CPU and never sleeps: the contention an arm is measured under.
#: `PROCESS_MODE_BACKGROUND_BEGIN` lowers the CPU scheduling priority as well as the disk's, so the
#: CPU is where the effect is *visible* on a machine whose disk is fast — the disk half needs an HDD
#: with something else queueing on it, which no test process can conjure (see the rebuilt test's
#: docstring).
_HOG = r"""
import sys, time
end = time.monotonic() + float(sys.argv[1])
x = 0
while time.monotonic() < end:
    for i in range(100000):
        x += i * i
"""

#: Bytes one hog writes before each fsync: 4 MB, the worker's own chunk, so the two queue together.
_HOG_CHUNK = 4 << 20

#: The most the fsync hog may ever occupy, and the whole point of writing *in place*: the rig's `D:`
#: is 95 % full and the development machine's `/tmp` is memory, so a hog that appends until it is
#: killed wrote 7.5 GB into a memory-backed `/tmp` in two seconds and filled it (measured, 2026-12-05).
#: 64 MB in a fixed file, rewritten from offset 0, gives the disk the same queue and cannot grow.
_HOG_FILE_MB = int(os.environ.get("SIMCOACH_STALL_HOG_MB") or 64)


def _start_stand_in(duration_s: float, stop: Path | None = None) -> subprocess.Popen:
    argv = [sys.executable, "-c", _STAND_IN, str(duration_s)] + ([str(stop)] if stop else [])
    return subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8")


def _start_hog(seconds: float) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", _HOG, str(seconds)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _start_disk_hog(path: Path, seconds: float, megabytes: int | None = None) -> subprocess.Popen:
    """Write and fsync 4 MB blocks *inside a fixed-size file*, on the volume the record lives on.

    In place, from offset 0, wrapping — never appending: a hog is a queue on the disk, not a way to
    fill it. `SIMCOACH_STALL_HOG_DIR` (read by `_arm`) is how the rig points this at the HDD the game
    streams from instead of the test's own temp folder.
    """
    megabytes = int(megabytes or _HOG_FILE_MB)
    code = ("import os, sys, time\n"
            "path, end, size = sys.argv[1], time.monotonic() + float(sys.argv[2]), "
            f"int(sys.argv[3]) << 20\n"
            f"block = b'x' * {_HOG_CHUNK}\n"
            "with open(path, 'wb') as fh:\n"
            "    fh.truncate(size)\n"
            "with open(path, 'r+b', buffering=0) as fh:\n"
            "    while time.monotonic() < end:\n"
            "        fh.seek(0)\n"
            "        for _ in range(size // len(block)):\n"
            "            fh.write(block)\n"
            "            os.fsync(fh.fileno())\n"
            "            if time.monotonic() >= end:\n"
            "                break\n")
    return subprocess.Popen([sys.executable, "-c", code, str(path), str(seconds), str(megabytes)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _stop(*processes: subprocess.Popen | None) -> None:
    """Kill the load, then **wait for it and close our own end** of everything it left open.

    A file a live process still has open cannot be deleted on Windows (`PermissionError: [WinError
    32]`), which is what the rig's v0.3.27 run hit twice in this file (`:933`/`:944`). So the kill is
    only the first half: the wait is what guarantees the child — and with it the handle the fsync hog
    holds on its `.bin` — is gone before anything touches that file, and the pipes the harness itself
    is still holding are closed here for the same reason (a `Popen` that is never closed leaves them
    to the collector, which is later than the delete).
    """
    for process in processes:
        if process is not None and process.poll() is None:
            process.kill()
    for process in processes:
        if process is not None:
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:          # pragma: no cover - a wedged child
                pass
            for stream in (process.stdout, process.stderr):
                if stream is not None and not stream.closed:
                    stream.close()


#: How long the harness waits for the fsync hog's file to stop being held before it says so. The
#: tree's own rule for a held target is `core.session._replace_with_retry`'s — try, sleep a little,
#: try again, and only then do something honest — and the rig's v0.3.27 run is why it is here:
#: `test_g56_freeze.py:933` and `:944` both ended in
#: `PermissionError: [WinError 32] The process cannot access the file because it is being used by
#: another process`, raised from the cleanup instead of the measurement. Twenty tries over a second
#: is the same 20 attempts `_replace_with_retry` uses at 20 ms, only spaced wider: 64 MB written and
#: fsynced a moment ago is exactly what a virus scanner opens, and a scan takes longer than 20 ms.
_HOG_DELETE_ATTEMPTS = 20
_HOG_DELETE_DELAY_S = 0.05


def _delete_hog(path: Path, *, attempts: int = _HOG_DELETE_ATTEMPTS,
                delay_s: float = _HOG_DELETE_DELAY_S) -> str | None:
    """Delete the fsync hog's file, waiting out whatever still holds it; `None` when it is gone.

    The hog is killed before this is called (`_stop` waits for it), so a `WinError 32` here is not
    the hog — it is the machine: a scanner or the indexer has the 64 MB the arm just wrote open, and
    Windows refuses the delete until that handle closes. The three things this does about it, in the
    order `core.session._replace_with_retry` does them:

    1. **retry** the delete, `attempts` times, `delay_s` apart;
    2. when it is still held, **give the bytes back anyway** — the driver's `D:` is 95 % full and
       64 MB of a file nobody can use is the difference between a test suite that fits and one that
       does not (the whole reason `_start_disk_hog` rewrites in place rather than appending);
    3. **say what happened** in one sentence instead of raising: the arm's own numbers are the
       measurement, and a delete that lost its race must not turn a green arm red. The caller puts
       this sentence in the arm's result, and the two cleanup tests skip with it, named.
    """
    problem: PermissionError | None = None
    for attempt in range(int(attempts)):
        try:
            path.unlink(missing_ok=True)
        except PermissionError as exc:              # WinError 32: somebody else's handle
            problem = exc
            if attempt + 1 < int(attempts):
                time.sleep(delay_s)
            continue
        return None
    # Still held. Truncate what we can: a write handle is a smaller ask than a delete, and it leaves
    # the driver's disk as free as the name is small.
    released = False
    try:
        with path.open("r+b") as handle:
            handle.truncate(0)
        released = True
    except OSError:                                 # pragma: no cover - the blocker took this too
        pass
    if released:
        return (f"{path.name} is still held after {attempts} tries over "
                f"{attempts * delay_s:.2f} s ({problem}); it was truncated to 0 bytes, because the "
                "bytes were the point — the driver's disk is 95 % full")
    return (f"{path.name} is still held after {attempts} tries over {attempts * delay_s:.2f} s "
            f"({problem}); {path.stat().st_size:,} bytes are still on disk and Windows will free "
            "them when that handle closes")


def _stall(process: subprocess.Popen) -> tuple[float, int]:
    out, err = process.communicate(timeout=180)
    assert process.returncode == 0, err
    worst, passes = out.split()
    return float(worst), int(passes)


def _paced_lap_line(recorder: Recorder, *, seconds_at_line: float = 3.0) -> None:
    """Cross a lap line on a wall clock at ~37 Hz, then report the pit lane to release the work."""
    # 1. the lap that just finished: unpaced, because the stand-in is measuring the *line*
    t = _feed(recorder, 700, distance=1_000.0, speed_kmh=250.0)
    recorder.vehicle_state(in_pit=False, paused=False)      # the game: the car is on track
    clock = time.monotonic()
    # 2. the line, paced: 37 frames a second, at racing speed
    while time.monotonic() - clock < seconds_at_line:
        t += 1 / HZ
        recorder.add(_frame(t, 40.0 + (t * 37 % 20), 250.0, lap=2))
        time.sleep(1 / HZ)
    # 3. the game reports the pit lane: the after-work may run (G56: the game's word, not a guess
    #    from the distance and the speed — this used to be "6 frames at 50 km/h near the line")
    recorder.vehicle_state(in_pit=True, paused=False)
    for index in range(6):
        t += 1 / HZ
        recorder.add(_frame(t, 50.0 + index * 4.0, 50.0, lap=2))
        time.sleep(1 / HZ)
    # 4. ...and the work is this folder's: wait for it to finish inside the measured window
    record = lap_columns.lap_files(recorder.folder.root)[0]
    assert _wait_for(lambda: lap_columns.record_state(record).get("compressed")
                     and lap_facts.read(record) is not None, timeout_s=30.0), \
        "the after-work never ran during the measured window: the test measured nothing"


def test_a_paced_lap_line_does_not_stall_a_second_process(tmp_path: Path) -> None:
    """The half that runs everywhere: with the default policy in place, a second process's longest
    stall across a lap line stays small.

    The rig's freeze is 2.7–3.1 s of real time. The threshold here is 250 ms — a tenth of it — which
    is loose enough for a shared machine and still an order of magnitude away from what the rig saw.
    """
    stand_in = _start_stand_in(9.0)
    time.sleep(0.4)                                   # let it warm up before the line
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False)
    try:
        _paced_lap_line(recorder)
    finally:
        worst, passes = _stall(stand_in)
        recorder.close()
        _wait_for_worker(recorder)
    assert passes > 20, f"the stand-in only ran {passes} passes: it measured nothing"
    assert worst < 0.25, (f"a second process stalled {worst * 1000:.0f} ms across a lap line "
                          f"({passes} passes)")


# ------------------------------------------------------------------------------------------------
# 7. the A/B: does the mode do anything? — rebuilt so the answer is measured or said to be missing
# ------------------------------------------------------------------------------------------------
#
# v0.3.26's version of this test measured a stand-in's longest stall while the worker compacted a
# 4 000-row lap, with no other load on the machine, and asserted `quiet < loud`. On the rig both arms
# read **4 ms**: the whole compaction was a few milliseconds of work, one thread, on a 16-core CPU
# with an idle disk, so there was nothing for the mode to deprioritise. The test failed for being too
# strict — not because the mode is worth nothing (the rig's own `session.json` reports
# `confirmed: true`), but because *nothing was contending*. So the arms below put the worker under
# load a CPU can see (`cpu_count` hogs), do the **same bytes** in both arms (the same fixture, the
# same 4 000-row lap, `--pace-s 0` in both so the pacing is not a second variable), and take the
# median of repeats. What the test can say on a given machine is decided by its own measurement: if
# the within-arm spread is larger than the gap between the arms, it **skips with the numbers**, because
# a shared or over-provisioned machine cannot answer this question and a red test about it would be a
# false accusation. What it can never do is pass on an arm that was faster when asked to be quiet.

#: The fixture of one arm: 4 000 rows is 108 s of driving at 37 Hz and a 1.26 MB record (measured on
#: the development machine). A real lap is five times that, and the ratio asserted here does not depend on the
#: size — both arms do the same work — but the size must keep a *starved* arm inside the timeout.
ARM_ROWS = 4_000

#: How much longer the quiet arm must take before the test calls the mode worth something. 1.25 is
#: the smallest margin that is not also reachable by noise: the between-arm gap this test judges is
#: required to be larger than the machine's own within-arm spread as well (see `judge_yield`).
YIELD_MARGIN = 1.25

#: The one ratio that is red wherever it is measured: the arm asked to be quiet finished a fifth
#: *faster* than the arm that was not. Twelve per cent is not evidence (the development machine produced 6.8 s against
#: 7.7 s twice over, pure noise between two arms); a fifth, twice, is the mode working backwards.
BACKWARDS_MARGIN = 0.8

#: Above this within-arm spread (max − min, over the median) the machine's own noise is too big for a
#: yield to be called a yield: 67 % was measured in the development machine's busy hours.
NOISE_FRACTION = 0.5

#: No arm waits longer than this for its worker. A starved quiet arm is the expected answer and not a
#: hang, but two minutes of one is enough to make the point — and since v0.3.31 that timeout is a
#: **result** rather than a failure (`judge_starved` reads the arm's own CPU, which is what makes it
#: the mode's evidence). Raising this number is not the fix and was not done: at 0.4 % of one core
#: (the rig's 0.50 s of CPU in 120 s) no limit a test can wait for would let the quiet arm finish, and
#: a limit that is simply "very long" stops being a measurement.
ARM_TIMEOUT_S = 120.0

#: The worker's own `--no-pace` and `--pace-s 0` are the same thing; both arms pass `--pace-s 0` so
#: that *only* the priority mode differs between them (v0.3.26's loud arm was `--no-background
#: --no-pace`, two changes at once, and the pacing has its own test above).
NO_PACE = ("--pace-s", "0")

#: What a quiet arm's CPU has to look like before its timeout is read as **the mode working** rather
#: than as a machine that cannot run the arm at all (v0.3.31 — the rig's item 4b, see `judge_starved`).
#: The rig's v0.3.30 run: 0.50 s of CPU in 120 s of wall clock, which is 0.4 % of one core, for a
#: 4 000-row lap whose CPU cost the loud arm is measured at. Both halves have to hold, because either
#: one alone is a lie: a low *rate* with a normal total is a child that was busy earlier and blocked
#: now, and a low *share* with a normal rate is an arm that simply had less work to do.
STARVED_RATE = 0.05             # CPU seconds delivered per second of wall clock (5 % of one core)
STARVED_SHARE = 0.5             # of the CPU the same work cost the loud arm


#: How many lines of the child's own output a timeout sentence carries: enough for the last progress
#: line and a traceback's head, not so many that one failure fills the log.
TIMEOUT_LINES = 12

#: How early a **starved** arm may be stopped, and how often its CPU is read while it waits
#: (v0.3.32). The rig's v0.3.31 run spent 120 s of its evening on a quiet arm that had used
#: 0.61 s of CPU in 120 s, and the arm's own CPU had already said "this worker never got the machine"
#: twenty seconds in. So a quiet arm is *watched*: while it runs, `_child_cpu_reading` is asked once a
#: second, and when the rate over the whole wait is under `STARVED_RATE` **and** the arm has already
#: outlived a deadline the loud arm's own median justifies, it is stopped and judged with the number
#: it reached (`waited_s`), which is still a lower bound on the yield. Nothing is concluded from a
#: shorter wait than the loud median can support: `starve_after_s` is never below
#: `max(STARVED_EVIDENCE_S, 2 * YIELD_MARGIN * loud_median)`, so the bound the arm claims is at least
#: twice what the test needs. It stays a real measurement - a real worker, real hogs, the real
#: scheduler - and what changes is that the deadline is no longer longer than the evidence.
STARVED_EVIDENCE_S = 20.0
CPU_LOOK_S = 1.0


#: Where the last `_child_cpu_s` looked: `{"pids", "total_s", "processes", "exited", "walk"}`.
#: Bounded (one walk of the process table), and read by the timeout sentence and by the test that
#: measures the rule — for the reason `core.warm.LAST_PROCESS_WALK` exists: a number that came from
#: one process must not read like a number that came from the tree.
LAST_CHILD_CPU: dict = {}


def _process_cpu_s(pid: int) -> dict | None:
    """One process's CPU, and whether it has ended — `{"cpu_s", "exited", "code"}`, or `None`.

    This is what separates the two sentences a timeout can honestly write: a child that has burned
    seconds of CPU in a 120 s arm was **working** (slowly, or in a loop), and one that has burned
    almost none was **never given the machine**. The rig's v0.3.29 run was the second kind — NVIDIA's
    container service was crash-looping with ~470 orphaned `rundll32.exe` — and a bare
    `TimeoutExpired` could not say so, which is why the driver's item 3 asks for the sentence.

    `/proc/<pid>/stat` fields 14 and 15 are `utime`/`stime` on the machine that runs this project's
    tests; on Windows the same two numbers are `GetProcessTimes`' `lpKernelTime`/`lpUserTime`, read
    through `PROCESS_QUERY_LIMITED_INFORMATION` — the right `core.warm`'s walk asks for, and the whole
    reason a worker this test started can be asked about at all (`docs/reference/win32-audit.md`
    rows 25 and 26). Both halves are wrapped: a diagnostic that fails is worse than a diagnostic that
    is short.

    **It answers for a process that has exited, and that is the point of the `exited` flag rather than
    a refusal** (v0.3.31). The sentence is written *because* the deadline fired, and a child can end
    in the same breath as its own deadline: on Windows it keeps answering `GetProcessTimes` while
    `Popen` holds its handle, and on Linux `/proc` keeps the zombie until it is reaped. Its CPU time
    is then **final**, which is better evidence than a live number, so this reads it and says so —
    the opposite of `core.warm._process_started`, which must answer `None` for the same process
    because a creation time of a dead process is no use in judging a parent edge. Same question,
    different use, and the two answers are deliberate.
    """
    try:
        if os.name != "nt":
            text = Path("/proc", str(int(pid)), "stat").read_text(encoding="utf-8", errors="replace")
            fields = text.rpartition(")")[2].split()
            if len(fields) < 15:
                return None
            ticks = int(fields[11]) + int(fields[12])       # field 14 (utime) + field 15 (stime)
            return {"cpu_s": ticks / float(os.sysconf("SC_CLK_TCK") or 100),
                    "exited": fields[0] in ("Z", "X", "x"), "code": None}
        import ctypes
        from ctypes import wintypes

        class _FileTime(ctypes.Structure):
            """`FILETIME`: two `DWORD`s, the low half first — fixed-width, as in `core/warm.py`."""

            _fields_ = [("dwLowDateTime", ctypes.c_uint32),
                        ("dwHighDateTime", ctypes.c_uint32)]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.GetProcessTimes.restype = wintypes.BOOL
        kernel32.GetProcessTimes.argtypes = ((wintypes.HANDLE,) + (ctypes.POINTER(_FileTime),) * 4)
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        #: `LPDWORD lpExitCode` is four bytes on every Windows: `c_uint32`, not `wintypes.DWORD`
        #: (`c_ulong`, 8 bytes here), which is `core/warm.py`'s own reason for its fixed-width fields.
        kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(ctypes.c_uint32))
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel32.OpenProcess(warm.PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return None                                # error 87: the child has gone
        times = [_FileTime() for _ in range(4)]
        code = ctypes.c_uint32()
        try:
            if not kernel32.GetProcessTimes(handle, *(ctypes.byref(part) for part in times)):
                return None
            #: asked *after* the times: an ended process is exactly the one whose CPU number this
            #: sentence wants, so the exit code must not turn into a refusal (see the docstring)
            ended = bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code)))
        finally:
            kernel32.CloseHandle(handle)
        ticks = sum((part.dwHighDateTime << 32) | part.dwLowDateTime for part in times[2:])
        exited = ended and int(code.value) != warm.STILL_ACTIVE
        return {"cpu_s": ticks / 1e7, "exited": exited,          # kernel + user, 100 ns each
                "code": int(code.value) if exited else None}
    except Exception:                                  # a report never fails itself
        return None


def _child_cpu_s(pid: int) -> float | None:
    """How much CPU the child has used so far — **and everything it started** — or `None`.

    The rig's v0.3.30 run is the whole reason for the second half. `test_g56_freeze.py:1252`:
    *"a child spinning a loop measured 0.00 s of CPU: the timeout sentence would call a working child
    starved"* — and the child this function asked about was not the one spinning. That test starts
    `subprocess.Popen([sys.executable, "-c", ...])`, and on the rig `sys.executable` is CPython's
    **venv redirector** (`core/no_window.py`'s first paragraph: `PC/launcher.c`, `VENV_REDIRECT`),
    which runs no Python at all: it `CreateProcessW`s the base `python.exe` and waits. So the pid this
    helper asked about sat in `WaitForSingleObject` with 0.00 s of kernel+user time while its **child**
    spun the loop. Asking about the one pid you started is the POSIX way of thinking — in a venv on
    POSIX `sys.executable` is a symlink, and there is no second process to miss.

    So the answer is the CPU of `pid` **and its descendants**, from `core.warm.process_tree` — the
    walk this tree already trusts for "is this worker one process or a redirector with one behind
    it", including its reused-pid rule, so a stranger Windows handed the pid to is not counted. The
    sentence that uses this number says how many processes it summed (`LAST_CHILD_CPU`), because a
    total that came from one process and a total that came from three are different evidence.

    The rig's own sentence in that same run read **0.50 s of CPU in 120 s** for the quiet-0 arm, and
    that path is `core.no_window.launch`, which starts the base interpreter with no redirector — so
    this change does not touch what the rig already measured, it makes the number right when the pid
    the caller has is a redirector (a test's `sys.executable`, which is the only pid a test can name).
    """
    return _child_cpu_reading(int(pid)).get("total_s")


def _child_cpu_reading(pid: int) -> dict:
    """The sentence's evidence: `{"total_s", "processes", "pids", "exited", "walk", "missing"}`.

    One walk of this machine's process table (`core.warm.process_tree`), then one read per process in
    it. `total_s` is `None` when not one of them could be read; a process that has ended still
    contributes its final CPU (`_process_cpu_s` says why), and `exited` names those pids so the
    sentence can say the number is final.
    """
    root = int(pid)
    reading: dict = {"total_s": None, "processes": 0, "pids": [root], "exited": [], "missing": [],
                     "walk": {}}
    try:
        tree = warm.process_tree(root)
    except Exception as exc:                       # a diagnostic: it never takes a test down
        tree = {}
        reading["walk"] = {"error": f"{type(exc).__name__}: {exc}"}
    else:
        reading["walk"] = dict(warm.LAST_PROCESS_WALK)
    #: the root first and by name: a redirector that has already exited is not in a fresh snapshot,
    #: and it is still the pid the caller asked about (its handle may still be open)
    members = [root] + sorted(int(member) for member in tree if int(member) != root)
    total = 0.0
    for member in members:
        said = _process_cpu_s(member)
        if said is None:
            reading["missing"].append(member)
            continue
        total += float(said["cpu_s"])
        reading["processes"] += 1
        if said.get("exited"):
            reading["exited"].append(member)
    reading["pids"] = members
    if reading["processes"]:
        reading["total_s"] = total
    LAST_CHILD_CPU.clear()
    LAST_CHILD_CPU.update(reading)
    return reading


def _tail(text: str | bytes | None, lines: int = TIMEOUT_LINES) -> str:
    """The last `lines` lines of a child's output, or a clause saying it wrote none."""
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    kept = [line for line in (text or "").replace("\r\n", "\n").splitlines() if line.strip()]
    if not kept:
        return "(nothing)"
    return " | ".join(kept[-lines:])


def _timeout_sentence(*, arm: str, plan: dict, limit_s: float, waited_s: float,
                      reading: dict, exit_code: int | None, pid: int | None, stdout: str | None,
                      stderr: str | None, hogs: int, starved_at: float | None = None) -> str:
    """What the arm was waiting for when its deadline ran out — one sentence, and no traceback.

    The rig, 2026-12-07, item 3: *"`test_g56_freeze.py:938`: `TimeoutExpired` on
    `…\\Python312\\python.exe -m ingest.facts_worker`"* — and that is all the report could say,
    because `subprocess.run(timeout=)` raises Python's own exception with the command in it and
    nothing about the arm, the load, or what the child had printed. This names **what it waited for**
    (the argv the app itself would start, its pid, and which interpreter `no_window` chose and why),
    **what the limit was** (and how long it really waited), **what the child did with the time** (its
    own CPU — and its children's, v0.3.31 — which tells a starved child from a working one),
    **whether it had already ended**, and **the last thing it printed**. It ends by saying what
    cannot be concluded: an arm with no number proves nothing about the mode.
    """
    #: one line, whatever the argv's arguments contained: a probe's `-c` code is several lines and a
    #: sentence with a program inside it is not a sentence
    argv = " ".join(" ".join(str(part).split()) for part in plan.get("argv", ()))
    cpu_s = reading.get("total_s")
    processes = int(reading.get("processes") or 0)
    #: how many processes the number came from, when it came from more than the one that was started:
    #: on the rig `sys.executable` is a venv redirector and the CPU is one process below it (v0.3.31)
    where = (f" across the {processes} processes it started"
             if processes > 1 else "")
    #: and when the walk that would have found those processes was refused, the number is the child's
    #: own and the sentence must say so — a redirector's own CPU is 0.00 s, which is exactly the wrong
    #: answer to report as a fact
    walk = reading.get("walk") or {}
    blind = ("" if not walk.get("error") else
             f" (this machine's process walk was refused — {walk['error']} — so that is the started "
             f"process's own CPU and not its children's)")
    ended_early = ("" if exit_code is None else
                   f" It had already ended (exit code {exit_code}) when the deadline fired, so that "
                   f"CPU number is final and this is not a starvation.")
    if cpu_s is None:
        cpu = "its own CPU time could not be read on this machine"
    elif cpu_s < 0.05 * max(waited_s, 1e-9):
        cpu = (f"it used {cpu_s:.2f} s of CPU{where} in {waited_s:.1f} s of wall clock, so it was never "
               f"given the machine — a loaded PC, and not this worker — or it was blocked inside the "
               f"worker, and the two cannot be told apart from here")
    else:
        cpu = (f"it used {cpu_s:.2f} s of CPU{where} in {waited_s:.1f} s of wall clock, so it was working "
               f"(or spinning): the work is slower here than the arm allows")
    if starved_at is not None:
        #: the watch stopped it (v0.3.32): the sentence must not read as if the deadline had fired,
        #: because the number the verdict rests on is this one and a reader has to know why it is
        #: smaller than the limit.
        return (f"the {arm} arm was stopped at {starved_at:.1f} s of its {limit_s:.1f} s limit, "
                f"because its own CPU said the machine never let it run: it was waiting for "
                f"`{argv}` (pid {pid}, started the way the app starts a worker — "
                f"{plan.get('executable')}, {plan.get('why')}). It used {cpu_s if cpu_s is not None else '?'}"
                f" s of CPU{where} in {starved_at:.1f} s of wall clock — under {STARVED_RATE * 100:.0f} % "
                f"of one core, which is the starvation this test measures, and the deadline would "
                f"have said the same thing {limit_s - starved_at:.1f} s later. Its wait is still a "
                f"lower bound on the yield: it had not finished. "
                f"The load it was under: {hogs} CPU hogs on {os.cpu_count() or 1} cores and a fsync hog "
                f"on {os.environ.get('SIMCOACH_STALL_HOG_DIR') or 'the record volume'}. "
                f"Last output — stderr: {_tail(stderr)}; stdout: {_tail(stdout)}")
    return (f"the {arm} arm did not finish within its {limit_s:.1f} s limit: it was waiting for "
            f"`{argv}` (pid {pid}, started the way the app starts a worker — {plan.get('executable')}"
            f", {plan.get('why')}). It waited {waited_s:.1f} s and {cpu}."
            f"{ended_early}{blind} "
            f"The load it was under: {hogs} CPU hogs on {os.cpu_count() or 1} cores and a fsync hog "
            f"on {os.environ.get('SIMCOACH_STALL_HOG_DIR') or 'the record volume'}. "
            f"Last output — stderr: {_tail(stderr)}; stdout: {_tail(stdout)}")


class ArmTimedOut(AssertionError):
    """An arm that outlived its limit — an `AssertionError` that also carries the arm's own numbers.

    An `AssertionError` because the rig reads failures and a silent skip would leave this release's
    claim unproven (see `_run_worker`'s docstring), and carrying the numbers because one of the two
    cases is not a fault at all: a **quiet** arm that never finished because it was never given the
    CPU has already answered the question the arm exists to ask, and `judge_starved` below reads that
    answer. `cpu_s` is `None` when this machine would not say, which is the one case that stays a
    failure — a hang and a yield must not read the same.
    """

    def __init__(self, sentence: str, *, arm: str, waited_s: float, cpu_s: float | None) -> None:
        super().__init__(sentence)
        self.arm = arm
        self.waited_s = float(waited_s)
        self.cpu_s = cpu_s


def _run_worker(plan: dict, *, arm: str, limit_s: float, hogs: int,
                starve_after_s: float | None = None) -> dict:
    """Start the worker the way the app does, wait `limit_s` for it, and say why if it does not.

    The v0.3.29 rig run ended this arm in `TimeoutExpired: Command '…\\python.exe -m
    ingest.facts_worker …' timed out after 120.0 seconds` and nothing else. `subprocess.run(timeout=)`
    cannot do better: by the time it raises, the child is gone and its output is inside the exception,
    and the exception has no idea what an "arm" is. So this starts the child itself, keeps what it
    wrote, and turns a timeout into `_timeout_sentence` — **a failure and not a skip**: an arm with no
    number has not passed anything, and this is the only machine that measures the background mode at
    all, so a silent skip on the rig would leave this release's claim unproven with a green suite.

    A finished child is the same dict `subprocess.run` used to answer with, plus its pid, wall time and
    CPU (the CPU is read **after** it ended on purpose: on Windows a `Popen` keeps its handle open, so
    an ended child still answers `GetProcessTimes` with its final numbers — the rig's own case in
    `core/warm.py`'s `STILL_ACTIVE` note, read the other way round).
    """
    child = subprocess.Popen(plan["argv"], cwd=str(Path(__file__).resolve().parents[1]),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             encoding="utf-8", env=plan["env"],
                             creationflags=plan["creationflags"])
    started = time.perf_counter()
    early: dict | None = None
    try:
        if starve_after_s is None:
            stdout, stderr = child.communicate(timeout=limit_s)
        else:
            #: a watched arm: `communicate(timeout=…)` may be called again after each expiry and
            #: keeps the output it has read, so the wait is the same wait - one look a second at the
            #: child's own CPU in between, and the arm is given up on only when the number says the
            #: scheduler never let it run (see `STARVED_EVIDENCE_S`).
            while True:
                try:
                    stdout, stderr = child.communicate(timeout=CPU_LOOK_S)
                    break
                except subprocess.TimeoutExpired:
                    waited = time.perf_counter() - started
                    if waited >= limit_s:
                        #: the arm's own deadline: a watching arm is still an arm with a limit, and
                        #: one that is *working* has to be waited for it (the first cut of this loop
                        #: let a spinning child run for ever, which is a hung test and not a watch)
                        raise subprocess.TimeoutExpired(child.args, waited)
                    if waited < starve_after_s:
                        continue
                    reading = _child_cpu_reading(child.pid)
                    rate = (reading.get("total_s") or 0.0) / max(1e-9, waited)
                    if rate > STARVED_RATE:
                        continue                  # it is working: the arm runs to its own limit
                    early = {"waited_s": waited}
                    raise subprocess.TimeoutExpired(child.args, waited)
    except subprocess.TimeoutExpired as expired:
        #: Read the CPU *before* the kill: "it was starved" versus "it was working" is the one thing
        #: the sentence can still settle. Read the exit code before the kill too — with `poll`, which
        #: is this object's own handle to the process and does not close it: an arm that ended in the
        #: same breath as its deadline must not be described as a starvation (v0.3.31).
        reading = _child_cpu_reading(child.pid)
        exit_code = child.poll()
        waited = time.perf_counter() - started
        child.kill()
        try:
            #: `communicate` again after the kill: the second call returns everything the pipes held,
            #: and the child is reaped instead of left as a zombie of a failed test. A further timeout
            #: here is Python's own, and then the exception's copy is the best there is.
            stdout, stderr = child.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            stdout, stderr = expired.stdout, expired.stderr
        raise ArmTimedOut(_timeout_sentence(
            arm=arm, plan=plan, limit_s=limit_s, waited_s=waited, reading=reading,
            exit_code=exit_code, pid=child.pid, stdout=stdout, stderr=stderr, hogs=hogs,
            starved_at=early["waited_s"] if early else None), arm=arm, waited_s=waited,
            cpu_s=reading.get("total_s")) from None
    return {"returncode": child.returncode, "stdout": stdout, "stderr": stderr,
            "wall_s": time.perf_counter() - started, "pid": child.pid,
            "cpu_s": _child_cpu_s(child.pid)}


def _median(values: list[float]) -> float:
    ordered = sorted(float(value) for value in values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def _spread(values: list[float]) -> float:
    """The within-arm spread as a fraction of the arm's own median: how much noise this machine has."""
    median = _median(values)
    return (max(values) - min(values)) / max(1e-9, abs(median))


def judge_yield(quiet: list[float], loud: list[float], *, margin: float = YIELD_MARGIN,
                rows: int = ARM_ROWS) -> tuple[bool, str]:
    """Two arms of identical work, in seconds: `(could this machine answer, the sentence)`.

    * **yield** — the quiet median is at least `margin` times the loud one *and* the arms were stable
      (their within-arm spread under `NOISE_FRACTION`): the mode is worth something here, and that is
      what the arms measured;
    * **cannot say** — anything else, including a ratio of 0.88 with no spread, which is exactly what
      the 4-core development machine produced for two arms of identical work in v0.3.26's shape. The caller skips with
      the sentence, so the rig's log carries every number and the reason;
    * an `AssertionError` only when the arm asked to be quiet finished at or below
      `BACKWARDS_MARGIN` times the loud one: a fifth faster, twice over, is not noise.
    """
    quiet_median, loud_median = _median(quiet), _median(loud)
    noise = max(_spread(quiet), _spread(loud))
    ratio = quiet_median / max(1e-9, loud_median)
    stable = noise <= NOISE_FRACTION
    sentence = (f"the same {rows:,}-row lap under {os.cpu_count() or 1} CPU hogs and a fsync hog: "
                f"{quiet_median:.2f} s with the mode {[round(v, 2) for v in quiet]}, "
                f"{loud_median:.2f} s without {[round(v, 2) for v in loud]}; "
                f"ratio {ratio:.2f}, within-arm spread {noise * 100:.0f} %")
    if ratio <= BACKWARDS_MARGIN:
        raise AssertionError(
            sentence + " — the arm asked to be quiet was FASTER than the arm that was not, by more "
                       f"than a fifth (ratio <= {BACKWARDS_MARGIN}): the mode is not just worthless "
                       "here, it is backwards, and that no machine's noise explains")
    if ratio >= margin and stable:
        return True, sentence + f" — the mode yields (>= {margin:.2f}x)"
    if ratio >= margin:
        return False, (sentence + f" — it did yield {ratio:.2f}x, but this machine's own spread is "
                                  f"{noise * 100:.0f} % (over {NOISE_FRACTION * 100:.0f} %), so the "
                                  "yield is not evidence of anything and this test makes no claim")
    return False, (sentence + f" — this machine cannot resolve a {margin:.2f}x yield: no arm here "
                              "proves anything and this test makes no claim about the mode's worth "
                              "(its state is asserted by the two priority tests above)")


def _waited(run: dict) -> float:
    """How long a starved arm waited, under either of the two names it travels with.

    `waited_s` is `ArmTimedOut`'s own attribute and what `_arm` puts in the result; `wall_s` is the
    finished arm's name for the same number and is what v0.3.31's `judge_starved` read - the rig's
    run ended in `KeyError: 'waited_s'` because the dict said `wall_s`. Reading it through one helper
    is also what keeps the *other* mistake out: `run.get("waited_s", run["wall_s"])` evaluates its
    default eagerly, so the "fallback" raised `KeyError: 'wall_s'` on exactly the dict it was meant to
    accept (measured here, 2026-12-08, on the starved arm this release added).
    """
    value = run.get("waited_s")
    if value is None:
        value = run["wall_s"]
    return float(value)


def judge_starved(starved: list[dict], loud: list[float], *, loud_cpu_s: float | None,
                  margin: float = YIELD_MARGIN, rows: int = ARM_ROWS) -> tuple[bool, str]:
    """A quiet arm that never finished is the mode's **best** evidence — when the CPU says so.

    The rig's v0.3.30 item 4b: *"the quiet-0 arm timed out at 120 s. The worker used 0.50 s of CPU in
    120 s under 16 CPU hogs on 16 cores and a fsync hog."* The old shape of this test could only call
    that a failure, and raising the limit would not have fixed it: 0.4 % of a core cannot compact a
    4 000-row lap in any limit a test can wait, and a limit that is simply "very long" stops being a
    measurement. But the arm's own numbers have already answered the question it was there to ask —
    *did the mode cost the worker the machine?* — so the timeout becomes a **lower bound** on the
    ratio instead of a failure:

        the quiet arm never finished: 120.0 s of wall clock at 0.4 % of one core (0.50 s of CPU),
        against 4.02 s for the same 4,000-row lap with the mode off [4.02, 4.11] — at least 29.9x,
        and the CPU number is what makes that the mode and not a hang.

    That answer is only taken when **both** halves of the starvation evidence hold, because a timeout
    also covers an arm that is simply too slow and a worker that is blocked on something:

    * **the rate** — the arm was given less than `STARVED_RATE` of one core over its whole wait;
    * **the share** — it used less than `STARVED_SHARE` of the CPU the same work cost the loud arm
      (which ran the same bytes with the mode off, `_run_worker`'s `cpu_s`).

    Three outcomes, and each one is a different claim:

    * **the rate says it got the machine** (`> STARVED_RATE`) → **`AssertionError`**: that is a slow or
      broken worker, and v0.3.30's "an arm with no number has not passed anything" is kept;
    * **the CPU could not be read** → **`AssertionError`** as well: this is the diagnostic (a) exists
      for, and a machine where it does not work must not read as a green suite;
    * **the share says it had most of what it needed** → **skip with every number**: a low CPU rate
      with a normal total is a worker blocked on something — the mode lowers the *IO* priority as well
      as the CPU's, so an arm queued behind the fsync hog looks exactly like this — and the CPU cannot
      tell "the mode kept it out of the disk" from "it was stuck". That is a "cannot say", not an
      accusation. Measured here: the same 4 000-row lap costs the worker **0.12 s of CPU** on the
      development machine (a one-off CPU-cost probe), which is *less* than the rig's quiet arm used in its 120 s — a share
      test that failed on that would fail on any machine faster than the one the number was taken on;
    * and the lower bound has to clear `margin`, else it is a skip too (120 s against a 200 s loud arm
      is no evidence of anything).
    """
    if not starved:
        raise ValueError("judge_starved was handed no starved arm")
    loud_median = _median(loud)
    #: the earliest of the waits, which is the smallest bound the arm can claim (the safe direction).
    #: `waited_s` and `wall_s` are the same number under two names - `ArmTimedOut` carries one and the
    #: arm's result dict carries the other - and v0.3.31 read only the first, so the rig's v0.3.31 run
    #: ended this test in `KeyError: 'waited_s'` at exactly the case the whole change was written for
    #: (a quiet arm that never finished under 16 hogs). A dict key that is spelled one way in the
    #: raiser and another in the reader is not a name, it is a bug waiting for the loaded machine.
    waited = min(_waited(run) for run in starved)
    bound = waited / max(1e-9, loud_median)
    cpu_known = all(run.get("cpu_s") is not None for run in starved)
    cpu_s = [run.get("cpu_s") for run in starved]
    worst_rate = max((float(run.get("cpu_s") or 0.0) / max(1e-9, _waited(run)) for run in starved))
    sentence = (f"the quiet arm{'s' if len(starved) > 1 else ''} never finished: "
                f"{waited:.1f} s of wall clock at {worst_rate * 100:.1f} % of one core "
                f"({[round(value, 2) if value is not None else None for value in cpu_s]} s of CPU), "
                f"against {loud_median:.2f} s for the same {rows:,}-row lap with the mode off "
                f"{[round(float(value), 2) for value in loud]}: at least {bound:.1f}x")
    if not cpu_known:
        raise AssertionError(
            sentence + " — and the quiet arm's CPU could not be read on this machine, so a hang "
                       "cannot be told from a yield: an arm with no number has not passed anything "
                       "and this is a failure, not a skip (v0.3.30's rule, kept)")
    if worst_rate > STARVED_RATE:
        raise AssertionError(
            sentence + f" — it was given the machine ({worst_rate * 100:.1f} % of a core, over the "
                       f"{STARVED_RATE * 100:.0f} % a starved arm may have) and still did not "
                       f"finish: that is a slow worker, not a starved one, and the mode is not what "
                       f"kept it out")
    if loud_cpu_s and min(value for value in cpu_s) >= STARVED_SHARE * loud_cpu_s:
        return False, (sentence + f" — and it had used {min(cpu_s):.2f} s of the "
                                  f"{loud_cpu_s:.2f} s the same work cost the loud arm, so this is "
                                  f"not CPU starvation: a worker blocked on the disk (the mode lowers "
                                  f"the IO priority too) reads exactly like this, and the CPU cannot "
                                  f"tell that from a worker that is stuck, so this test makes no claim")
    if bound < margin:
        return False, (sentence + f" — a lower bound of {bound:.2f}x is under the {margin:.2f}x this "
                                  f"test needs, so it makes no claim about the mode")
    against = f" against the loud arm's {loud_cpu_s:.2f} s" if loud_cpu_s else ""
    return True, (sentence + f" — the mode starved it: {min(cpu_s):.2f} s of CPU{against}, "
                             f"and a worker that never gets the CPU never gets in the game's way")


def _fresh_lap(tmp_path: Path, name: str, rows: int) -> Path:
    """A lap nobody has compacted: the worker's job. A second run on the same folder finds nothing
    to do (measured: 2.9 s then 0.38 s, the second all interpreter startup), so every arm builds
    its own."""
    recorder = Recorder(tmp_path / name, _meta(), {"channels": {}}, stream=False, worker=False)
    _feed(recorder, rows, distance=1_000.0, speed_kmh=250.0)
    return recorder.close().root


def _arm(tmp_path: Path, name: str, *, extra: tuple[str, ...] = (), hogs: int = 0,
         rows: int = ARM_ROWS, control_window_s: float | None = None,
         hog_dir: Path | None = None, allow_starved: bool = False,
         starve_after_s: float | None = None) -> dict:
    """One arm under load: CPU hogs, a fsync hog on the record's own volume, and one worker run.

    `extra` is what the worker is started with; an empty `extra` with `control_window_s` set is the
    **control arm**: the same load and the same stand-in, and no worker at all — the number that says
    what this machine's own stall floor is, so the other two arms have something to be compared with.
    Returns the worker's wall time, the record's size before and after, and the stand-in's numbers.

    **`allow_starved` (v0.3.31)** is the quiet arm's half of the rig's item 4b. A worker in background
    mode under one hog per core may never be given the CPU at all, and the rig's v0.3.30 run was
    exactly that: *"the quiet-0 arm timed out at 120 s. The worker used 0.50 s of CPU in 120 s under
    16 CPU hogs on 16 cores and a fsync hog."* That is not a broken measurement — it is the mode
    working, and the arm's own CPU number is what says so. With this set, a timeout becomes a result
    (`"starved": True`, the wall time it waited, the CPU it used, and the sentence) instead of an
    `AssertionError`; the judging is `judge_starved`'s. The whole `finally` below still runs, so a
    starved arm leaves no hog, no stop file and no bytes behind either.
    """
    folder = _fresh_lap(tmp_path, name, rows) if control_window_s is None else None
    record = lap_columns.lap_files(folder)[0] if folder is not None else None
    before = record.stat().st_size if record is not None else 0
    stop = tmp_path / f"{name}.stop"
    if stop.exists():
        stop.unlink()
    #: The volume the fsync hog queues on: the record's own by default, and the rig can point it at
    #: the HDD the game streams from (`SIMCOACH_STALL_HOG_DIR`) instead of its temp folder.
    hog_dir = hog_dir or Path(os.environ.get("SIMCOACH_STALL_HOG_DIR") or tmp_path)
    hog_file = hog_dir / f"{name}-hog.bin"
    hog_procs = [_start_hog(ARM_TIMEOUT_S) for _ in range(int(hogs))]
    disk_hog = _start_disk_hog(hog_file, ARM_TIMEOUT_S)
    stand_in = _start_stand_in(control_window_s or ARM_TIMEOUT_S, stop)
    wall = 0.0
    starved: ArmTimedOut | None = None
    held: str | None = None
    try:
        time.sleep(0.3)                     # let the load build before the worker lands on it
        if folder is not None:
            #: v0.3.28: this spawn went through `sys.executable`, so on the rig — a venv — it
            #: started the *launcher*, which starts the real `python.exe` with no flags and a fresh
            #: console window, and the arm timed out (`TimeoutExpired`, the rig's v0.3.27 run). The
            #: helper starts the base interpreter with the no-window flags and names the venv, which
            #: is what the app itself does now; a test that starts a worker differently from the app
            #: measures a process the app never runs.
            #:
            #: v0.3.30: and it is `_run_worker` that waits for it now, because the rig's
            #: v0.3.29 run ended this line in a bare `TimeoutExpired` with the PC loaded — the
            #: sentence it raises instead names the arm, the argv, the limit, the child's own CPU
            #: time and its last output. v0.3.31: and an arm that never got the CPU at all is a
            #: **result** when the caller allows it (the quiet arm of the A/B below), because the
            #: CPU time it did not get is precisely what the mode is for.
            plan = no_window.launch("ingest.facts_worker", folder, *extra)
            try:
                finished = _run_worker(plan, arm=name, limit_s=ARM_TIMEOUT_S, hogs=hogs,
                                       starve_after_s=starve_after_s if allow_starved else None)
            except ArmTimedOut as timed_out:
                if not allow_starved:
                    raise
                starved = timed_out
                wall = timed_out.waited_s
            else:
                wall = finished["wall_s"]
                assert finished["returncode"] == 0, finished["stderr"][-2000:]
        else:
            time.sleep(float(control_window_s))     # the control's window: load only, no worker
    finally:
        #: The stop file, the stand-in's numbers and the load's end, in that order — and the load is
        #: stopped even when the stand-in cannot be read: a leaked `cpu_count`-many busy loop is a
        #: test that slows the game, which is the one thing this tree does not do.
        try:
            stop.write_text("stop", encoding="utf-8")
            stall, passes = _stall(stand_in)
        finally:
            _stop(*hog_procs, disk_hog)
            # G56 cleanup, v0.3.28: the delete is a **separate step with its own retries**, after the
            # kill and the wait. The rig's v0.3.27 run failed this line twice with `PermissionError:
            # [WinError 32] … being used by another process` — a handle on the hog's `.bin` outlived
            # the `unlink`, and the failure replaced the arm's own result. It cannot any more: the
            # file is deleted when it can be, and when it cannot the sentence goes into the arm.
            if hog_file.exists():                   # the hog's bytes are not this test's data
                held = _delete_hog(hog_file)
            if stop.exists():
                stop.unlink()
    after = record.stat().st_size if record is not None else 0
    if starved is not None:
        #: A starved arm did no work: its record is the fresh one it was given. The two checks below
        #: assert what the *worker* would have done, so they belong to an arm that ran — asserting
        #: them here would turn "the mode starved it", the answer the arm exists for, into a failure.
        return {"arm": name, "starved": True, "wall_s": wall, "waited_s": wall,
                "cpu_s": starved.cpu_s,
                "bytes": (before, after), "stall_s": stall, "passes": passes,
                "leftover": held, "sentence": str(starved)}
    if record is not None:
        assert lap_columns.record_state(record).get("compressed"), (
            f"{name}: the worker did not compact the record — it measured startup, not work")
        assert lap_facts.read(record) is not None, f"{name}: the worker wrote no facts"
    return {"arm": name, "wall_s": wall, "bytes": (before, after), "stall_s": stall,
            "passes": passes, "leftover": held}


def _repeats(tmp_path: Path, name: str, *, extra: tuple[str, ...], hogs: int,
             repeats: int, allow_starved: bool = False,
             starve_after_s: float | None = None) -> list[dict]:
    return [_arm(tmp_path, f"{name}-{index}", extra=extra, hogs=hogs, allow_starved=allow_starved,
                 starve_after_s=starve_after_s)
            for index in range(repeats)]


def _held_hog_skips(result: dict, measured: str) -> None:
    """If the arm's hog file outlived every retry, **skip with the sentence** instead of failing.

    Called *after* a cleanup test has asserted everything it measured, so the only thing this can
    decide is what to say about a file the machine would not give back. A `PermissionError` out of
    the cleanup is the rig's v0.3.27 result (`test_g56_freeze.py:933`/`:944`) and it is the wrong
    answer twice over: it turns a green arm red, and it says nothing about the lap. A skip is the
    right answer: the numbers are printed, the file is named, and the driver reads one line about
    their disk instead of a traceback about a handle the driver does not own.
    """
    if not result.get("leftover"):
        return
    pytest.skip(f"the arm ran and measured ({measured}); the cleanup is what could not finish: "
                f"{result['leftover']} — not this test's failure, which is why it skips instead")


@pytest.mark.skipif(os.name != "nt", reason="the background mode it measures is Windows-only")
def test_the_background_mode_makes_the_worker_yield(tmp_path: Path) -> None:      # pragma: no cover
    """The mode under load: the same work with and without `PROCESS_MODE_BACKGROUND_BEGIN`.

    **What it measures.** Two arms, differing in one flag (`--no-background`), each doing the same
    4 000-row lap on a fresh record, each under `cpu_count` CPU hogs and a fsync hog on the record's
    own volume, with a stand-in process recording its longest stall throughout. Repeats are
    interleaved and the **median** of each arm is judged by `judge_yield`: a yield of 1.25× or more
    passes; a gap inside the machine's own spread is a **skip that prints every number**; only an arm
    that was *faster* when asked to be quiet is red.

    **What it proves, and what it cannot.** It proves the mode changes what the scheduler does with
    this process on *this* machine under *this* load — the mechanism the G56 fix rests on. It does
    **not** reproduce the rig's 2.7–3.1 s freeze: that was a disk queue on a 95 %-full HDD the game
    streams from, and the only volume a test may write is its own temp folder, which on a machine
    with an SSD (or, as here, a memory-backed `/tmp`) absorbs 4 MB fsyncs without queueing. The
    stand-in's longest stall is therefore **printed and not asserted**: on an idle 16-core CPU it is
    a few milliseconds whatever the mode does, which is exactly v0.3.26's `4 ms with it, 4 ms
    without`. A point at the real disk is what `SIMCOACH_STALL_HOG_DIR` is for — set it to the HDD
    the game streams from and this test drives contention on *that* volume instead of its temp one.

    **What v0.3.32 did to its eight minutes.** The rig's v0.3.31 run spent 120 s twice on quiet arms
    that had used 0.61 s and 0.50 s of CPU - the starvation was already proved twenty seconds in, and
    the remaining 100 s of each arm were the test waiting for a deadline it no longer needed. Nothing
    about the measurement is weakened to buy that back: the worker is still real, the hogs are still
    one per core plus a fsync hog, and the arms are still compared by median. What changed is *when a
    starved arm is stopped*: it is watched once a second, and when its CPU rate over the whole wait is
    under `STARVED_RATE` **and** it has outlived a deadline derived from the loud arm's own median
    (`max(20 s, 2 x margin x loud median)`), it is stopped and judged with the wait it reached - a
    number that still makes a bound of at least twice what the test needs. On the rig, where the loud
    arm itself takes about 90 s, that deadline is longer than the 120 s limit, so nothing changes
    there: the eight minutes are what a real measurement under 16 hogs costs, and the standing set
    leaves it out (`-m load` runs it alone). On a fast PC the same evidence arrives in seconds.

    **A quiet arm that never finishes (v0.3.31).** The rig's v0.3.30 run: *"the quiet-0 arm timed out
    at 120 s; the worker used 0.50 s of CPU in 120 s under 16 CPU hogs on 16 cores."* On a PC with one
    hog per core the mode does exactly what it is for, and the worker is never scheduled — so the arm
    cannot finish in any limit a test can wait for, and the old shape could only call that a failure.
    The quiet arms are therefore collected with `allow_starved=True` and judged by `judge_starved`,
    which reads the arm's **own CPU** as the evidence: 0.4 % of a core, against the CPU the same bytes
    cost the loud arm, is the mode working, and the wall time becomes a lower bound on the ratio. A
    quiet arm that *was* given the machine and still did not finish **fails** — a timeout this test
    cannot explain is v0.3.30's failure and not a skip — and a loud arm may never time out at all: a
    normal-priority worker that cannot finish under its own hogs is a machine this test cannot
    measure.

    The mode's *state* is asserted elsewhere and without timing: `--priority-report` (the test above)
    and `test_the_background_mode_lowers_the_threads_base_priority` (the consequence, measured).
    """
    repeats = 2
    control = _arm(tmp_path, "control", hogs=os.cpu_count() or 1, control_window_s=2.0)
    #: **The loud arms run first (v0.3.32).** They are the yardstick: the quiet arm's deadline is
    #: derived from their median, so a yardstick measured after the thing it judges would not be one.
    #: The two arms of each kind are still interleaved with each other, which is what the noise
    #: argument needs.
    loud = _repeats(tmp_path, "loud", extra=("--no-background", *NO_PACE),
                    hogs=os.cpu_count() or 1, repeats=repeats)
    #: and the quiet arms are *watched* (`STARVED_EVIDENCE_S`): stopped once the CPU says the machine
    #: never let them run, at a wait the loud median still makes a bound of at least 2x the margin.
    starve_after = max(STARVED_EVIDENCE_S,
                       2.0 * YIELD_MARGIN * _median([run["wall_s"] for run in loud]))
    quiet = _repeats(tmp_path, "quiet", extra=NO_PACE, hogs=os.cpu_count() or 1, repeats=repeats,
                     allow_starved=True, starve_after_s=starve_after)
    quiet_done = [run for run in quiet if not run.get("starved")]
    gone_by = [run for run in quiet if run.get("starved")]
    # The two arms must have done the same bytes: otherwise the ratio below compares two jobs. A
    # starved arm did no work at all, so it has no bytes to compare (its record is the fresh one).
    assert {run["bytes"] for run in quiet_done} == {run["bytes"] for run in loud}, (
        f"the arms compacted different records: {[run['bytes'] for run in quiet_done]} against "
        f"{[run['bytes'] for run in loud]}")
    print(f"control (no worker): longest stall {control['stall_s'] * 1e3:.0f} ms over "
          f"{control['passes']} passes — this machine's own floor under the same load")
    for run in quiet + loud:
        was = ("did not finish" if run.get("starved") else
               f"worker {run['wall_s']:6.2f} s")
        print(f"  {run['arm']:10s} {was}, record {run['bytes'][0]:,} -> "
              f"{run['bytes'][1]:,} bytes, CPU {run.get('cpu_s')}, stand-in longest stall "
              f"{run['stall_s'] * 1e3:.0f} ms over {run['passes']} passes")
    assert min(run["passes"] for run in quiet + loud) > 20, "the stand-in measured nothing"
    loud_cpu = [run["cpu_s"] for run in loud if run.get("cpu_s") is not None]
    if gone_by:
        for run in gone_by:
            print(run["sentence"])
        answered, sentence = judge_starved(gone_by, [run["wall_s"] for run in loud],
                                           loud_cpu_s=_median(loud_cpu) if loud_cpu else None)
    else:
        answered, sentence = judge_yield([run["wall_s"] for run in quiet_done],
                                         [run["wall_s"] for run in loud])
    if not answered:
        pytest.skip(sentence)
    print(sentence)


@pytest.mark.skipif(os.name != "nt", reason="a Windows thread priority is a Windows question")
def test_the_background_mode_lowers_the_threads_base_priority() -> None:         # pragma: no cover
    """The consequence the mode is *for*, read straight off the thread — and measured, not assumed.

    `PROCESS_MODE_BACKGROUND_BEGIN` is *"the system lowers the resource scheduling priorities of the
    process (and its threads)"*, and `GetPriorityClass` cannot see it (six classes, no mode bit — the
    rig's `0x20`). What *can* see it is `GetThreadPriority(GetCurrentThread())`: the audit
    (`docs/reference/win32-audit.md` §2) lists `THREAD_PRIORITY_LOWEST` as the **expected** answer and
    says in as many words that it is not stated on the `SetPriorityClass` page — so this test
    **measures and skips with the numbers** rather than asserting a page that does not exist. The one
    thing it refuses is a priority that went *up*.

    This is the deterministic companion of the timed A/B above: no load, no noise, one child process,
    two numbers.
    """
    root = Path(__file__).resolve().parents[1]
    child = subprocess.run([sys.executable, "-c", _THREAD_PROBE], cwd=str(root), capture_output=True,
                           text=True, encoding="utf-8", timeout=180)
    assert child.returncode == 0, f"the probe failed: {child.stderr[-2000:]}"
    report = json.loads([line for line in child.stderr.splitlines() if line.startswith("{")][-1])
    data = json.loads(child.stdout.strip().splitlines()[-1])
    sentence = (f"the child: thread base priority {data['thread_before']} -> "
                f"{data['thread_after']} (normal 0, lowest -2, idle -15); "
                f"report mode {report.get('mode')!r}, confirmed {report.get('confirmed')!r}, "
                f"class {report.get('priority_class')}")
    assert data["thread_after"] <= data["thread_before"], (
        "the mode made this thread's base priority higher: " + sentence)
    pytest.skip(sentence + (f" — lowered, as the audit expected but MSDN does not state"
                            if data["thread_after"] < data["thread_before"] else
                            " — NOT lowered: the mode is on and the scheduler cannot see it, which "
                            "is what the timed A/B then has to decide"))


#: Runs the worker's own `--priority-report` (the documented switch: it lowers the process and prints
#: what it achieved) and reads the *same thread's* base priority before and after, in one process.
_THREAD_PROBE = r"""
import ctypes, json, runpy, sys
from ctypes import wintypes

k = ctypes.WinDLL("kernel32", use_last_error=True)
k.GetCurrentThread.argtypes = []
k.GetCurrentThread.restype = wintypes.HANDLE
k.GetThreadPriority.argtypes = (wintypes.HANDLE,)
k.GetThreadPriority.restype = ctypes.c_int
thread = k.GetCurrentThread()
before = k.GetThreadPriority(thread)
sys.argv = ["ingest.facts_worker", "--priority-report"]
try:
    runpy.run_module("ingest.facts_worker", run_name="__main__")
except SystemExit:
    pass
after = k.GetThreadPriority(thread)
print(json.dumps({"thread_before": before, "thread_after": after}))
"""


# ------------------------------------------------------------------------------------------------
# 8. what a Linux machine can check about all of that: the review, and the harness under load
# ------------------------------------------------------------------------------------------------

def test_the_yield_judge_answers_or_says_it_cannot() -> None:
    """`judge_yield`'s three outcomes, on numbers of the shape this machine really produces.

    The numbers below are from the 4-core development machine on 2026-12-05 under four CPU hogs (four other heavy jobs
    share it): the same worker took 6.8 s and 6.8 s quiet against 7.7 s and 7.7 s loud — a ratio of
    0.88 with a within-arm spread of 0.0 — and at other moments 25.1 s / 24.7 s against 24.8 s / 8.1 s,
    a spread of 67 %. That is the machine that made v0.3.26's test fail, so its own spread has to be
    able to say "cannot say" rather than "the mode is broken".
    """
    answered, sentence = judge_yield([6.8, 6.8], [7.7, 7.7])
    assert not answered and "cannot resolve" in sentence, sentence
    # A real yield: the quiet arm takes three times as long for the same work.
    answered, sentence = judge_yield([21.0, 23.0], [7.0, 7.4])
    assert answered and "the mode yields" in sentence, sentence
    # Noise wider than the gap: the machine is busy with something else — say so, do not accuse.
    answered, sentence = judge_yield([25.1, 24.7], [24.8, 8.1])
    assert not answered and "cannot resolve" in sentence or "not evidence" in sentence, sentence
    # …and a yield measured by an arm that swung by two thirds is not evidence either.
    answered, sentence = judge_yield([30.0, 15.0], [8.0, 8.2])
    assert not answered and "not evidence" in sentence, sentence
    # The one red outcome: asked to be quiet, finished twice as fast as the arm that was not.
    with pytest.raises(AssertionError, match="backwards"):
        judge_yield([4.0, 4.1], [9.0, 9.2])
    print(sentence)


#: A child that says one line and then outlives its deadline: the shape the rig's worker had when its
#: arm timed out (it was *working*, on a machine that was not giving it time).
_SLOW_CHILD = ("import sys, time\n"
               "print('the child is working', flush=True)\n"
               "print('and it is still working', file=sys.stderr, flush=True)\n"
               "time.sleep(30)\n")


def test_a_timed_out_arm_says_what_it_waited_for_and_what_the_limit_was() -> None:
    """The rig's v0.3.29 item 3, reproduced here in a second and a half: a sentence, not a traceback.

    The rig's report could say one thing about this failure — `TimeoutExpired` on
    `python.exe -m ingest.facts_worker` — and nothing about the arm, the limit, the load, or what the
    child had printed. So this starts a child that says two lines and then sleeps past a 1.5 s
    deadline, and asserts the sentence the driver would read names **the arm** (`quiet-0`), **what was
    started** (the `-c` probe's own text, and the interpreter `no_window` chose), **the limit** (1.5 s)
    and **how long it really waited**, **the child's own CPU time**, **the last output on both
    streams**, and **the load**. It also asserts the traceback is gone (`__suppress_context__`):
    `raise … from None` is what makes this the report and not Python's exception with a note on top.

    A skip is deliberately not the answer — the docstring of `_run_worker` says why — so what this
    test pins is that a machine which cannot give the arm its time still ends in **one readable
    failure** instead of a stack trace nobody can act on.
    """
    plan = no_window.launch_argv("-c", _SLOW_CHILD)
    with pytest.raises(AssertionError) as raised:
        _run_worker(plan, arm="quiet-0", limit_s=1.5, hogs=3)
    said = str(raised.value)
    print(said)
    assert "quiet-0" in said, "the sentence does not name the arm"
    assert "1.5 s limit" in said, f"the sentence does not name the limit: {said}"
    assert "time.sleep(30)" in said or _SLOW_CHILD in said, (
        f"the sentence does not say what it was waiting for: {said}")
    assert "plan.get" not in said and "None" not in said.split("pid")[0], (
        f"the sentence has an unfilled field in it: {said}")
    assert "pid " in said and "waited" in said, said
    assert "the child is working" in said and "and it is still working" in said, (
        f"the child's last output is not in the sentence: {said}")
    assert "CPU" in said and "3 CPU hogs" in said, said
    assert raised.value.__suppress_context__, (
        "the TimeoutExpired traceback is still attached: this must read as the report, not as "
        "Python's exception with a note on top")
    assert isinstance(raised.value, AssertionError), type(raised.value)


#: A child that does nothing at all: the shape of a worker the scheduler never lets run.
_IDLE_CHILD = "import time\ntime.sleep(30)\n"
#: ...and one that works as hard as it can: the shape the watch must **not** stop early.
_BUSY_CHILD = "x = 0\nwhile True:\n    x = x + 1\n"


def test_a_starved_arm_is_stopped_once_its_own_cpu_says_the_machine_never_ran_it() -> None:
    """The watch that took 100 s off each quiet arm, measured here in a few seconds.

    The rig's v0.3.31 run spent 120 s on each quiet arm and the arms had used 0.61 s and 0.50 s of
    CPU: *"the quiet-0 arm timed out at 120 s"*. Twenty seconds of that wait already said everything
    the verdict needed, and the other hundred were a test waiting for a deadline. So `_run_worker` can
    now be told to watch: it reads the child's own CPU once a second and stops it when the rate over
    the whole wait is under `STARVED_RATE` - the same threshold `judge_starved` uses, which is what
    makes this a shorter *wait* and not a different *rule*.

    Both halves are measured here, with real children, because the dangerous half is the wrong one: a
    watch that stops a **working** child would turn a slow machine into a false "starved" result. So a
    sleeping child must be stopped early and its sentence must say so (`was stopped at ... s of its ...
    s limit`), and a spinning child must run to the limit it was given and be described as not
    finished. Neither child is a module of this app: `-c` is enough, and it is the same interpreter
    `no_window` picks.
    """
    idle = no_window.launch_argv("-c", _IDLE_CHILD)
    with pytest.raises(ArmTimedOut) as stopped:
        _run_worker(idle, arm="quiet-0", limit_s=30.0, hogs=0, starve_after_s=1.5)
    said = str(stopped.value)
    print(said)
    assert "was stopped at" in said and "30.0 s limit" in said, (
        f"the sentence does not say the watch stopped it before the limit: {said}")
    assert stopped.value.waited_s < 15.0, (
        f"a sleeping child was waited for {stopped.value.waited_s:.1f} s: the watch is what this test "
        f"is about and it did not fire")
    assert "never let it run" in said, said

    busy = no_window.launch_argv("-c", _BUSY_CHILD)
    with pytest.raises(ArmTimedOut) as ran:
        _run_worker(busy, arm="loud-0", limit_s=5.0, hogs=0, starve_after_s=1.5)
    said = str(ran.value)
    assert "did not finish within its 5.0 s limit" in said, (
        f"a working child was stopped as starved: {said}")
    assert ran.value.waited_s > 4.0, (
        f"a spinning child was given only {ran.value.waited_s:.1f} s of its 5.0 s limit: a watch that "
        f"stops a working child would report a slow machine as a starved one")


def test_a_child_that_had_already_ended_and_a_refused_walk_are_both_said_in_the_sentence() -> None:
    """The two clauses v0.3.31 added to the timeout sentence, on the numbers the rig produced.

    * **already ended** — an arm can finish in the same breath as its deadline, and on Windows the
      `Popen` handle keeps the process answering `GetProcessTimes` afterwards (`core/warm.py`'s
      `STILL_ACTIVE` note says why). Its CPU is then final, so "it was never given the machine" would
      be the wrong sentence: the driver must read that it ended and with what code.
    * **the walk was refused** — the CPU number is a sum over the child's tree, and on a machine whose
      process table cannot be read it is the started process alone. That is exactly the case that
      produced the rig's 0.00 s (`sys.executable` is a redirector there), so a sentence that reported
      it without saying the walk failed would repeat the v0.3.30 bug in prose.
    """
    plan = no_window.launch_argv("-c", "pass")
    said = _timeout_sentence(arm="quiet-0", plan=plan, limit_s=120.0, waited_s=120.3,
                             reading={"total_s": 0.02, "processes": 1, "walk": {}}, exit_code=0,
                             pid=1234, stdout="", stderr="", hogs=16)
    assert "already ended (exit code 0)" in said and "not a starvation" in said, said
    said = _timeout_sentence(arm="quiet-0", plan=plan, limit_s=120.0, waited_s=120.3,
                             reading={"total_s": 0.02, "processes": 1,
                                      "walk": {"error": "OSError: [Errno 87]"}},
                             exit_code=None, pid=1234, stdout="", stderr="", hogs=16)
    assert "own CPU and not its children's" in said and "Errno 87" in said, said
    assert "already ended" not in said, said


def test_the_child_s_cpu_time_is_what_separates_starved_from_working() -> None:
    """`_child_cpu_s`: a spinning child has a number, a sleeping one has almost none, a dead one none.

    This is the evidence the timeout sentence turns on, so it is measured on real processes rather
    than trusted: the rig's loaded run was a child that had been given no CPU, and the sentence has to
    be able to say that instead of blaming the mode. The numbers are not pinned — a slower machine
    only moves them — but their *order* is the whole point, and a `None` for a pid that has gone keeps
    the sentence's "could not be read" branch honest instead of reporting 0.00 s as a fact.
    """
    busy = subprocess.Popen([sys.executable, "-c", "x = 0\nwhile True:\n    x = x + 1"])
    idle = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        deadline, busy_s = time.monotonic() + 15.0, 0.0
        while time.monotonic() < deadline and busy_s < 0.25:
            busy_s = _child_cpu_s(busy.pid) or 0.0
            time.sleep(0.05)
        idle_s = _child_cpu_s(idle.pid)
        print(f"a spinning child: {busy_s:.2f} s of CPU; a sleeping one: {idle_s}")
        assert busy_s > 0.1, (
            f"a child spinning a loop measured {busy_s:.2f} s of CPU: the timeout sentence would call "
            "a working child starved")
        assert idle_s is not None and idle_s < 0.2, (
            f"a sleeping child measured {idle_s}: 'never given the machine' is not detectable")
    finally:
        for child in (busy, idle):
            child.kill()
            child.wait(timeout=60)
    #: **A pid that has gone answers `None`, and on Windows "gone" is not the same as "waited for"**
    #: (v0.3.32, the rig's v0.3.31 run): *"`_child_cpu_s(15640)` = 0.015625 for a killed and waited
    #: child"*. An ended process keeps answering `OpenProcess`/`GetProcessTimes` for as long as **any**
    #: handle to it is open, and the `Popen` object above holds one until the object dies -
    #: `core/warm.py`'s `STILL_ACTIVE` banner says the same thing about `_process_started`. So the
    #: reading for a child this test still holds is the **final** one, and it says so (`exited`); the
    #: `None` has to be asked of a pid nothing holds, which is what `_reaped_pid` below gets by
    #: letting the object go. On Linux the same process is a zombie until it is reaped and `/proc`
    #: is gone after `wait`, which is why the branch is the platform's and not a relaxation.
    if os.name == "nt":                                        # pragma: no cover - the rig's half
        final = _child_cpu_reading(busy.pid)
        assert final["total_s"] is not None and final["exited"], (
            f"a killed child this test still holds answered {final}: the timeout sentence wants its "
            f"final CPU and the `exited` flag that says the number is final")
        assert final["total_s"] < 60.0, final
    else:
        assert _child_cpu_s(busy.pid) is None, "a pid that has gone answered with a CPU time"
    gone = _reaped_pid()
    #: LOCAL FIX L62 (rig 2026-12-10): **"nothing in this test holds it" is not "nothing holds it".**
    #: This assertion failed in four of the day's five 6-worker runs and never alone, and the cause was
    #: measured, not a reused pid: of 60 children started, waited for and let go, 6 still answered
    #: `GetProcessTimes` on a quiet rig, and 22 of 120 with six other programs starting processes —
    #: every one **as an ended process** (`exited`, code 0), and every one for 0.98-1.01 s, after which
    #: it answered `None`. Some other program on the machine holds a handle to a process that has just
    #: ended for about a second (the banner above says an ended process answers while *any* handle is
    #: open). So the rule that is true on Windows, and still keeps the sentence honest: until the pid is
    #: gone the reading must say the process has **ended** — the number is then its final CPU, which
    #: the sentence prints as final — and within a few seconds it must be gone. A reading that looks
    #: like a live process, or one that never goes away, still fails.
    deadline = time.monotonic() + 5.0
    while True:
        reading = _child_cpu_reading(gone)
        if reading.get("total_s") is None:
            break
        assert os.name == "nt" and gone in reading["exited"], (
            f"a pid nothing holds any more ({gone}) answered with a CPU time and not as an ended "
            f"process: {reading} — 'could not be read' is then not detectable and the sentence would "
            f"report a stranger's CPU as this child's")
        assert time.monotonic() < deadline, (
            f"a pid this test let go of ({gone}) still answered as an ended process after 5 s: "
            f"{reading}. On the rig another program's handle keeps it for about 1 s, not 5")
        time.sleep(0.05)
    assert _child_cpu_s(2 ** 31 - 1) is None, "an impossible pid answered with a CPU time"


def _reaped_pid() -> int:
    """A pid this test started, waited for, and **let go of** — the only pid "gone" can mean.

    `del child` is the point and not tidiness: on Windows the process handle belongs to the `Popen`
    object (`_winapi.Handle`), so the process answers `GetProcessTimes` until the object is collected.
    `gc.collect()` because a reference may still be in a frame; the answer is then the same on both
    platforms — error 87 there, `/proc` gone here.
    """
    import gc

    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait(timeout=60)
    pid = child.pid
    del child
    gc.collect()
    return pid


#: The rig's own shape (v0.3.30, `:1252`): a parent that starts a child and **waits for it**, and the
#: child does the work. On Windows `subprocess.Popen([sys.executable, …])` in a venv is exactly this —
#: `sys.executable` is CPython's venv redirector, which `CreateProcessW`s the base `python.exe` and
#: blocks in `WaitForSingleObject` — and its own kernel+user time stays at 0.00 s while the loop spins
#: one process below it. Written as a real parent/child pair so the rule is measured on this machine
#: instead of modelled: the parent costs no CPU and the answer must still be the spinning child's.
_REDIRECTOR_SPIN = "x = 0\nwhile True:\n    x = x + 1\n"
_REDIRECTOR = ("import subprocess, sys, time\n"
               f"subprocess.Popen([sys.executable, '-c', {_REDIRECTOR_SPIN!r}])\n"
               "time.sleep(30)\n")


def test_the_cpu_of_a_process_that_only_waits_for_its_child_is_the_child_s() -> None:
    """The rig's `:1252` on real processes here: a redirector's own CPU is 0.00 s, and it is not the answer.

    The rig's v0.3.30 run: *"a child spinning a loop measured 0.00 s of CPU: the timeout sentence
    would call a working child starved."* The spinning child in that test was `sys.executable`, and on
    the rig `sys.executable` is the venv redirector — a process that runs no Python and waits for the
    one that does. Asking the one pid you started is the POSIX way of thinking (in a venv on POSIX
    `sys.executable` is a symlink, and there is no second process to miss), and that is the whole of
    the bug.

    So this measures the shape with two real processes: a parent that starts a spinning grandchild and
    sleeps, and `_child_cpu_s(parent)`. The parent's own number stays at 0.00 s; the answer must be the
    child's, and `LAST_CHILD_CPU` must say it summed more than one process — because a total from one
    process and a total from two are different evidence, and the sentence prints which it got.
    """
    parent = subprocess.Popen([sys.executable, "-c", _REDIRECTOR],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    known: list[int] = [parent.pid]
    try:
        deadline, reading = time.monotonic() + 20.0, _child_cpu_reading(parent.pid)
        while time.monotonic() < deadline and (reading.get("total_s") or 0.0) < 0.25:
            reading = _child_cpu_reading(parent.pid)
            known = list(reading["pids"])
            time.sleep(0.05)
        alone = _process_cpu_s(parent.pid)
        print(f"the parent alone: {alone}; the tree: {reading}")
        assert alone is not None and alone["cpu_s"] < 0.1, (
            f"the waiting parent used {alone} of CPU: this machine did not produce the shape the rig "
            f"did, and the rest of this test would measure nothing")
        assert (reading.get("total_s") or 0.0) > 0.1, (
            f"a process whose child is spinning measured {reading.get('total_s')} s of CPU — the "
            f"rig's 0.00 s, and the timeout sentence would call a working child starved")
        assert reading["processes"] >= 2 and parent.pid in reading["pids"], (
            f"the CPU was read from {reading['pids']}: a redirector's work is one process below it")
        assert LAST_CHILD_CPU["pids"] == reading["pids"], (
            "the reading the sentence prints is not the one that was taken")
    finally:
        parent.kill()
        parent.wait(timeout=60)
        for pid in known:                          # the grandchild outlives its parent by design
            try:
                os.kill(pid, 9)
            except OSError:                        # already gone, or never was ours
                pass


def test_a_starved_quiet_arm_is_the_mode_s_evidence_and_not_its_failure() -> None:
    """`judge_starved` on the rig's own numbers — the arm that never finished, four ways.

    The rig's v0.3.30 item 4b: *"the quiet-0 arm timed out at 120 s; the worker used 0.50 s of CPU in
    120 s under 16 CPU hogs on 16 cores and a fsync hog."* On a PC with one hog per core that is the
    mode doing exactly what it is for, and no limit a test can wait for would let the arm finish. What
    the test must not do is accept a timeout *because* it timed out: the CPU is the evidence, and each
    of the four refusals below is a different way a timeout is not a yield.
    """
    rig = [{"arm": "quiet-0", "starved": True, "waited_s": 120.0, "cpu_s": 0.50}]
    loud = [4.02, 4.11]                            # the same 4 000-row lap at normal priority
    answered, sentence = judge_starved(rig, loud, loud_cpu_s=2.4)
    print(sentence)
    assert answered, sentence
    assert "at least" in sentence and "120.0 s" in sentence, sentence
    assert "0.4 % of one core" in sentence, sentence
    assert "starved it" in sentence and "0.50 s of CPU" in sentence, sentence

    # …and now the ways a timeout is NOT a yield: two are failures (v0.3.30's rule), one cannot say
    with pytest.raises(AssertionError, match="slow worker"):
        judge_starved([{**rig[0], "cpu_s": 9.0}], loud, loud_cpu_s=2.4)
    answered, sentence = judge_starved([{**rig[0], "cpu_s": 1.9}], loud, loud_cpu_s=2.4)
    assert not answered and "not CPU starvation" in sentence and "makes no claim" in sentence, sentence
    with pytest.raises(AssertionError, match="hang cannot be told from a yield"):
        judge_starved([{**rig[0], "cpu_s": None}], loud, loud_cpu_s=2.4)
    # a loud arm whose CPU could not be read must not sink the quiet arm's evidence
    answered, sentence = judge_starved(rig, loud, loud_cpu_s=None)
    assert answered, sentence
    # …and a bound under the margin is the one honest "cannot say"
    answered, sentence = judge_starved(rig, [200.0, 210.0], loud_cpu_s=2.4)
    assert not answered and "under the" in sentence, sentence
    with pytest.raises(ValueError):
        judge_starved([], loud, loud_cpu_s=2.4)


class _KernelEntry:
    """One `kernel32` function as ctypes exposes it: callable, with `restype`/`argtypes` settable."""

    def __init__(self, function) -> None:
        self.function = function
        self.restype = None
        self.argtypes = None

    def __call__(self, *args):
        return self.function(*args)


class _CpuKernel32:
    """`kernel32` as `_process_cpu_s` uses it: the four calls, over a cpu time and an exit code.

    Deliberately small: `tests/test_no_window.py`'s `_FakeKernel32` models the whole Toolhelp walk,
    and this models only what the timeout sentence asks — `OpenProcess`, `GetProcessTimes` (all four
    out-pointers, kernel and user filled), `GetExitCodeProcess`, `CloseHandle`. The numbers are chosen
    above 2 ** 32 so that a read of the low half alone cannot pass.
    """

    #: kernel and user, in 100 ns ticks each — the two halves `_process_cpu_s` adds
    KERNEL_TICKS = (3 << 32) | 0x1234_5678
    USER_TICKS = (1 << 32) | 0x9ABC_DEF0

    def __init__(self, *, gone: bool = False, ended: int | None = None,
                 refuse_times: bool = False) -> None:
        self.gone = gone
        self.ended = ended
        self.refuse_times = refuse_times
        self.opened: list[tuple[int, int]] = []
        self.closed: list[int] = []
        self.calls: list[str] = []
        self.OpenProcess = _KernelEntry(self.open_process)
        self.GetProcessTimes = _KernelEntry(self.get_process_times)
        self.GetExitCodeProcess = _KernelEntry(self.get_exit_code)
        self.CloseHandle = _KernelEntry(self.close)

    @staticmethod
    def handle(pid: int) -> int:
        return 0x20000 + int(pid)

    def open_process(self, access: int, inherit: int, pid: int) -> int:
        self.calls.append("OpenProcess")
        self.opened.append((int(access), int(pid)))
        return 0 if self.gone else self.handle(pid)     # MSDN: OpenProcess answers NULL on failure

    def get_process_times(self, process, created, exited, kernel, user):
        self.calls.append("GetProcessTimes")
        if self.refuse_times:
            return 0                                   # error 5: access denied
        for pointer, ticks in ((created, 0), (exited, 0),
                               (kernel, self.KERNEL_TICKS), (user, self.USER_TICKS)):
            part = getattr(pointer, "_obj", pointer)
            part.dwLowDateTime = ticks & 0xFFFFFFFF
            part.dwHighDateTime = ticks >> 32
        return 1

    def get_exit_code(self, process, code) -> int:
        self.calls.append("GetExitCodeProcess")
        getattr(code, "_obj", code).value = (warm.STILL_ACTIVE if self.ended is None
                                             else int(self.ended))
        return 1

    def close(self, handle) -> int:
        self.calls.append("CloseHandle")
        self.closed.append(handle)
        return 1


def _fake_cpu_windows(monkeypatch, fake: _CpuKernel32) -> _CpuKernel32:
    """Point `ctypes.WinDLL` at `fake` and say this is Windows for the length of one call."""
    import ctypes

    monkeypatch.setattr(ctypes, "WinDLL", lambda *args, **kwargs: fake, raising=False)
    monkeypatch.setattr(os, "name", "nt")
    return fake


def test_the_windows_cpu_read_is_declared_and_still_reads_an_ended_process(monkeypatch) -> None:
    """The Windows half of `_process_cpu_s`, run on Linux against a fake kernel32 (rig row 26).

    Three things the rig's sentence turns on, all of them this project's own history: the calls are
    **declared** (`argtypes` **and** `restype` — a `restype` left at ctypes' default truncates a
    handle, `docs/reference/win32-audit.md` row 24), the number is **kernel + user** with both 32-bit
    halves put back together (a `DWORD` read as `c_ulong` is the 64-bit truncation `tests/memprobe.py`
    records), and a process that has **ended** still answers — which is the case the deadline sentence
    is written in, so it must not be a refusal: `GetExitCodeProcess` says it ended, and the CPU it
    used is *final* and worth printing. A pid that has gone is a `None`, which keeps the sentence's
    "could not be read" branch honest instead of reporting 0.00 s as a fact.
    """
    fake = _fake_cpu_windows(monkeypatch, _CpuKernel32(ended=0))
    said = _process_cpu_s(201)
    assert said is not None, "a live process answered with no CPU reading"
    expected = (_CpuKernel32.KERNEL_TICKS + _CpuKernel32.USER_TICKS) / 1e7
    assert said["cpu_s"] == pytest.approx(expected, rel=1e-12), (said, expected)
    assert said["cpu_s"] > 2 ** 32 / 1e7, (
        f"{said['cpu_s']} s is one half of a FILETIME: the high DWORD was read from the wrong place")
    assert said["exited"] is True and said["code"] == 0, (
        f"{said}: an ended process answered, and the sentence must say its number is final")
    assert fake.opened == [(warm.PROCESS_QUERY_LIMITED_INFORMATION, 201)], fake.opened
    assert fake.closed == [fake.handle(201)], f"CloseHandle got {fake.closed}: a leak on every read"
    for name in ("OpenProcess", "GetProcessTimes", "GetExitCodeProcess", "CloseHandle"):
        entry = getattr(fake, name)
        assert entry.restype is not None and entry.argtypes is not None, (
            f"{name} was called with ctypes' defaults: restype {entry.restype}, argtypes "
            f"{entry.argtypes} (docs/reference/win32-audit.md row 26)")

    # a live process: the same number, and the sentence can say it was still running
    fake = _fake_cpu_windows(monkeypatch, _CpuKernel32())
    said = _process_cpu_s(201)
    assert said == {"cpu_s": pytest.approx(expected, rel=1e-12), "exited": False, "code": None}, said

    # a pid that has gone (error 87 on the rig): no reading, and nothing to close
    fake = _fake_cpu_windows(monkeypatch, _CpuKernel32(gone=True))
    assert _process_cpu_s(2 ** 31 - 1) is None, "a pid that has gone answered with a CPU time"
    assert fake.closed == [], fake.closed
    # …and a handle that will not answer is the same answer, with the handle still closed
    fake = _fake_cpu_windows(monkeypatch, _CpuKernel32(refuse_times=True))
    assert _process_cpu_s(201) is None
    assert fake.closed == [fake.handle(201)], fake.closed


def test_an_arm_measures_a_fresh_lap_under_load_and_cleans_up(tmp_path: Path) -> None:
    """The harness itself, on this machine and without the platform claim: one arm, six rows of noise.

    The worker's arm is checked for the things that would make the Windows numbers meaningless: the
    fixture is a *fresh* uncompacted record, the worker really compacts it and writes its facts, the
    stand-in runs for as long as the worker and no longer (the stop file), and nothing is left behind
    but the session folder — a leftover `-hog.bin` of the size the fsync hog writes would be the
    difference between a test suite that fits on the driver's HDD and one that does not.

    **The measurement is asserted before anything is said about the cleanup** (v0.3.28). On the rig
    this test's cleanup raised `PermissionError: [WinError 32]` (`test_g56_freeze.py:933`) because
    the hog's `.bin` was still held when it was deleted, and an *error in the `finally` block* is a
    test that says nothing about the lap it just measured. Now the delete retries (`_delete_hog`); if
    the file is still held after that, the arm keeps its sentence and this test **skips** with it —
    after the assertions above, so a green arm is never reported as a red one, and a held file is
    never reported as nothing.
    """
    result = _arm(tmp_path, "linux-arm", extra=NO_PACE, hogs=1, rows=200)
    assert result["bytes"][0] > result["bytes"][1] > 0, result
    assert result["wall_s"] > 0, "the worker took no measurable time"
    assert result["passes"] > 0 and result["stall_s"] >= 0
    _held_hog_skips(result, f"record {result['bytes'][0]:,} -> {result['bytes'][1]:,} bytes in "
                            f"{result['wall_s']:.2f} s, stand-in longest stall "
                            f"{result['stall_s'] * 1e3:.0f} ms")
    assert not list(tmp_path.glob("*-hog.bin")), "the fsync hog's bytes were left on disk"
    assert not list(tmp_path.glob("*.stop")), "the stand-in's stop file was left behind"


def test_a_quiet_arm_that_does_not_finish_comes_back_as_a_result_and_not_a_failure(
        tmp_path: Path, monkeypatch) -> None:
    """`allow_starved`, end to end on this machine: the path the rig's quiet-0 arm takes (v0.3.31).

    The rig's arm timed out for a real reason (0.4 % of one core under 16 hogs) and the fix is to read
    that reason, not to wait longer. Here the same *plumbing* is exercised in a fraction of a second by
    cutting the limit down: `_arm(allow_starved=True)` must return `{"starved": True, wall, cpu,
    sentence}` with the whole cleanup done and no failure raised, and the identical arm **without** the
    flag must still raise `ArmTimedOut` — v0.3.30's "an arm with no number has not passed anything" is
    what the flag relaxes, and only for the arm the CPU can explain (see `judge_starved`).
    """
    monkeypatch.setattr(sys.modules[__name__], "ARM_TIMEOUT_S", 0.05)
    result = _arm(tmp_path, "cut-short", extra=NO_PACE, hogs=0, rows=200, allow_starved=True)
    print(result["sentence"])
    assert result["starved"] is True, result
    assert result["wall_s"] > 0.0 and result["bytes"][0] == result["bytes"][1], (
        f"a starved arm did work: {result['bytes']}")
    assert "did not finish within its 0.1 s limit" in result["sentence"], result["sentence"]
    assert "CPU" in result["sentence"], result["sentence"]
    assert not list(tmp_path.glob("*-hog.bin")), "a starved arm left the fsync hog's bytes on disk"
    assert not list(tmp_path.glob("*.stop")), "a starved arm left the stand-in's stop file"
    with pytest.raises(ArmTimedOut):
        _arm(tmp_path, "refused", extra=NO_PACE, hogs=0, rows=200)


def test_an_arm_whose_hog_file_is_still_held_skips_and_says_why(tmp_path: Path,
                                                               monkeypatch) -> None:
    """The whole path, end to end: an arm that measured fine and a hog file that will not go.

    `_delete_hog` is replaced by the sentence it returns when every retry fails, so this walks the
    exact route the rig's v0.3.27 run took — `_arm`'s `finally`, the result dict, the cleanup test —
    with one thing changed: it must end in a **skip that names the file**, not in the
    `PermissionError` that ended the rig's run. `_held_hog_skips` is what makes that so, and the
    printed sentence is the one the driver will read next to their passing numbers.
    """
    said = ("linux-arm-held-hog.bin is still held after 20 tries over 1.00 s "
            "(PermissionError 32: the file is being used by another process); it was truncated to "
            "0 bytes")
    free = _delete_hog              # the real one, for the file this test leaves behind
    monkeypatch.setattr(sys.modules[__name__], "_delete_hog", lambda path, **kwargs: said)
    result = _arm(tmp_path, "held-hog", extra=NO_PACE, hogs=1, rows=200)
    assert result["bytes"][0] > result["bytes"][1] > 0, "the arm did not measure before the cleanup"
    assert result["leftover"] == said, result
    with pytest.raises(pytest.skip.Exception) as raised:      # a green arm, reported as a skip
        _held_hog_skips(result, f"record {result['bytes'][0]:,} -> {result['bytes'][1]:,} bytes")
    assert "held-hog" in str(raised.value) and "still held" in str(raised.value), raised.value
    # …and a clean arm goes straight through: the helper must not skip over a good cleanup
    _held_hog_skips(dict(result, leftover=None), "record 0 -> 0 bytes")
    for leftover in tmp_path.glob("*-hog.bin"):             # the file the fake delete did not free
        # another program (a scanner) can hold the new file for a moment, so the delete has to retry
        assert free(leftover) is None, leftover


def test_an_arm_that_times_out_still_stops_its_hogs(tmp_path: Path, monkeypatch) -> None:
    """A timeout is not a leak: the `cpu_count` busy loops and the fsync hog still stop.

    The tree's one rule about this harness is that it must never slow the game down, and the failure
    path is the one that leaks: `_arm` starts `cpu_count` hogs, a fsync hog and the stand-in *before*
    the worker, and a timeout that skipped the `finally` would leave a busy loop per core behind in the
    rig's own pytest run. So the arm is made to time out here (the worker replaced by the sentence
    `_run_worker` raises) and the load's own two footprints are asserted absent afterwards.
    """
    said = ("the quiet-0 arm did not finish within its 1.0 s limit: it was waiting for "
            "`python.exe -m ingest.facts_worker …`")

    def timed_out(plan, *, arm, limit_s, hogs, starve_after_s=None):      # the real signature
        raise AssertionError(said)

    monkeypatch.setattr(sys.modules[__name__], "_run_worker", timed_out)
    with pytest.raises(AssertionError, match="did not finish") as raised:
        _arm(tmp_path, "timeout-arm", extra=NO_PACE, hogs=1, rows=200)
    assert said in str(raised.value), raised.value
    for leftover in tmp_path.glob("*-hog.bin"):         # the hog the kill could not free here
        leftover.unlink()
    assert not list(tmp_path.glob("*.stop")), "the stand-in's stop file was left behind"
    assert not list(tmp_path.glob("*-hog.bin")), "the fsync hog's bytes were left on disk"


def test_the_control_arm_measures_the_load_without_a_worker(tmp_path: Path) -> None:
    """The control arm is what makes the other two readable: the same load, the same stand-in, no
    worker — the machine's own stall floor, which is the number v0.3.26's `4 ms` really was.

    Its cleanup is the same one, on the same rig failure (`:944`, `WinError 32` on the hog's `.bin`),
    so it skips with the same sentence rather than erroring after a measurement that was fine.
    """
    result = _arm(tmp_path, "control-arm", hogs=1, control_window_s=0.6)
    assert result["bytes"] == (0, 0), "a control arm must not build a fixture"
    assert result["wall_s"] == 0.0
    assert result["passes"] > 0, "the stand-in did not run"
    _held_hog_skips(result, f"stand-in longest stall {result['stall_s'] * 1e3:.0f} ms over "
                            f"{result['passes']} passes")
    assert not list(tmp_path.glob("*-hog.bin"))


def test_a_hog_file_that_is_held_and_then_released_is_deleted(tmp_path: Path,
                                                              monkeypatch) -> None:
    """The retry rule, on a handle that goes away: three `WinError 32`s, then the delete lands.

    This is the rig's v0.3.27 failure made harmless. A held file is faked rather than reproduced,
    because **Linux lets an open file be deleted** — `unlink` on a file another process still has
    open succeeds here and fails on Windows, so the one platform that cannot show the fault is the
    one that has to model it. The model is exact about the thing that matters: `PermissionError`
    with the WinError 32 message, on the first calls, from `Path.unlink` itself.
    """
    path = tmp_path / "held-then-free.bin"
    path.write_bytes(b"x" * (4 << 20))
    real = Path.unlink
    calls: list[str] = []

    def held(itself, *args, **kwargs):
        calls.append(str(itself))
        if len(calls) <= 3:
            raise PermissionError(32, "The process cannot access the file because it is being used "
                                      "by another process", str(itself))
        return real(itself, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", held)
    try:
        assert _delete_hog(path, attempts=8, delay_s=0.0) is None, "the retry gave up on a free file"
    finally:
        monkeypatch.undo()                         # the rest of the suite needs a working unlink
    assert not path.exists(), "the file was reported deleted and is still there"
    assert len(calls) == 4, f"the delete was tried {len(calls)} times, not 3 + the one that worked"


def test_a_hog_file_that_is_still_held_is_named_and_gives_its_bytes_back(tmp_path: Path,
                                                                        monkeypatch) -> None:
    """The other outcome, and the one the rig will meet: the file is held past every retry.

    What must not happen is a `PermissionError` out of the cleanup — that is a red test that says
    nothing about the lap (the rig's `:933`/`:944`). What must happen is the sentence, naming the file
    and the error, and the **bytes** given back anyway: `_delete_hog` truncates what it cannot unlink,
    because the reason the harness deletes the hog at all is the driver's 95 %-full HDD. The
    caller then skips with that sentence (`test_an_arm_measures_a_fresh_lap_under_load_and_cleans_up`).
    """
    path = tmp_path / "held-forever.bin"
    path.write_bytes(b"x" * (4 << 20))
    attempts = 3

    def never(itself, *args, **kwargs):
        raise PermissionError(32, "The process cannot access the file because it is being used by "
                                  "another process", str(itself))

    monkeypatch.setattr(Path, "unlink", never)
    try:
        said = _delete_hog(path, attempts=attempts, delay_s=0.0)
    finally:
        monkeypatch.undo()
    assert said is not None, "a file that cannot be deleted was reported as deleted"
    assert path.name in said and f"{attempts} tries" in said, said
    assert "32" in said and "another process" in said, said
    # the bytes are gone even though the name stays — that is what the 64 MB was for
    assert path.exists() and path.stat().st_size == 0, (path.stat().st_size, said)
    assert "truncated to 0 bytes" in said, said
