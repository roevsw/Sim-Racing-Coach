"""What the recorder may cost the drive, measured at the rig's own 42.7 Hz (rig 2026-12-05).

The rig's numbers, and what each one is answered with here:

* **a 0.89 s gap at 296 km/h in lap 2**, `updates_missed` 185 on 78 297 rows (~0.2 %), and
  `lap_write_ms` **1.2-1.36 s** (`max_lap_write_ms` 1 308). Is the lap write the cause? Measured on
  this machine, at 42.7 Hz, with the lap close made to cost the rig's 1.308 s of **GIL-bound Python**:
  no frame is lost and the producer never waits (`test_a_lap_write_of_a_second_and_a_third...`). What
  *does* cost frames is a **session boundary**: `RecorderService` closed the folder on the frame
  thread, and that close is the writer join, an fsync and a `Popen` — **2.53 s, 107 rows** in
  `scripts/measure_gap.py`'s `linechange` arm. It is off the frame thread now
  (`test_a_session_boundary_mid_drive_costs_no_frame`), and `recorder_stats.max_row_gap_s` /
  `row_gaps_over_100ms` state the drive's own holes so the next rig check *names* the stall.
* **`recorder_stats` empty after a kill** although the worker ran at the pause: the block was written
  at lap closes only. It is written when the gate opens and when the worker is reaped
  (`test_the_stats_say_the_gate_and_the_run_before_the_next_lap`).
* **`poll.shortfall: true` while paused** (period 250 ms, 4 asks/s, margin 0.07): `POLL_IDLE_S` is what
  the loop does when nothing is recorded, so there was nothing to keep up with. A shortfall now means
  "rows may be lost" and nothing else (`test_no_shortfall...`).
* **the text-path writer's `FileNotFoundError ... laps/lap_001.csv.tmp`**: the last *fixed* `*.tmp`
  name in the tree, where the tree's own rule (`core.session.write_json_atomic`) is pid + thread id.
  `test_the_lap_temp_name_carries...` pins the name; `test_the_text_path_lap_file...` pins the
  directory that went away.

Every test runs on files under `tmp_path`; nothing here needs a real drive and nothing here claims
anything about Windows (none of it was run on Windows).
"""

from __future__ import annotations

import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from core.contract import Frame, SessionMeta, SourceStatus
from core.session import read_json
from ingest import recorder as recorder_mod
from ingest.recorder import MAX_PENDING_BLOCKS, ROW_GAP_WARN_S, Recorder
from ingest.service import POLL_IDLE_S, RecorderService

#: The rig's source rate on 2026-12-05 (42.7 Hz, 78 297 rows in five laps).
HZ = 42.7
#: A short lap, so three of them are 8.4 s of wall clock and every one still crosses a line.
LAP_ROWS = 120
LAP_M = 600.0


@pytest.fixture(autouse=True)
def _no_after_work(monkeypatch):
    """No child process anywhere in this file except the one test that fakes it: a real worker would
    land in the next measurement and it is not what any of these tests are about."""
    monkeypatch.setenv("SIMCOACH_FACTS_WORKER", "off")


def _meta(**overrides) -> SessionMeta:
    payload = dict(track="Pace Ring", layout="GP", car="F-HIT", car_class="F-HIT",
                   date_utc="2026-01-01T00:00:00Z", game="AMS2", source="synthetic",
                   sample_hz=HZ, track_length_m=LAP_M)
    payload.update(overrides)
    return SessionMeta(**payload)


def _rows(laps: int = 3, rows_per_lap: int = LAP_ROWS) -> list[dict]:
    """`laps` laps of `rows_per_lap` rows, each lap covering `LAP_M` metres and ending in a wrap."""
    out = []
    for lap in range(1, laps + 1):
        for index in range(rows_per_lap):
            out.append({"t_s": (index + (lap - 1) * rows_per_lap) / HZ,
                        "lap": lap,
                        "lap_dist_m": index * LAP_M / rows_per_lap,
                        "speed_kmh": 180.0, "throttle": 1.0, "brake": 0.0, "gear": 5,
                        "rpm": 6_000.0, "lap_valid": 1})
    return out


class _Paced:
    """A source that publishes one frame per `1/HZ` slot of the wall clock, with AMS2's own evidence.

    The slot clock is the point: the source publishes whether or not anybody asks, so a loop that
    stalls really does miss slots. `seq_delta` is what `ingest/ams2/native.py` reports (a seqlock
    advances by 2 per update, `writes_between` halves it), and `Recorder` sums it into
    `updates_missed` — the rig's 0.2 % is this counter.
    """

    source_id = "synthetic"

    def __init__(self, rows: list[dict], *, paused: bool = False, rename_after: float | None = None,
                 hz: float = HZ) -> None:
        self.rows = rows
        self.hz = hz
        self.index = 0
        self.asked = 0
        self.paused = paused
        self.rename_after = rename_after
        self._t0 = 0.0
        self._slot = -1
        self._accepted = -1
        self._evidence: list[dict] = []
        self._status = SourceStatus(connected=True, game="AMS2", track="Pace Ring", layout="GP",
                                    car="F-HIT", car_class="F-HIT", paused=paused, lap=1,
                                    track_length_m=LAP_M, sample_hz_measured=hz)

    def open(self, cfg=None) -> None:
        self._t0 = time.perf_counter()

    def read(self):
        self.asked += 1
        slot = int((time.perf_counter() - self._t0) * self.hz)
        if slot <= self._slot:
            return []
        self._slot = slot
        row = self.rows[self.index % len(self.rows)]
        self.index += 1
        sequence = 2 * (slot + 1)                     # the game's seqlock: 2 per published update
        delta = None if self._accepted < 0 else (sequence - self._accepted) // 2
        self._accepted = sequence
        self._evidence.append({"seq": sequence, "seq_delta": delta, "game_state": 1})
        values = {k: v for k, v in row.items() if k not in ("t_s", "lap")}
        return [Frame(t_s=row["t_s"], values=values, lap=row["lap"])]

    def status(self):
        self._status.paused = self.paused
        if self.rename_after is not None and time.perf_counter() - self._t0 >= self.rename_after:
            self._status.car = "F-HIT B"               # the game renames what it is driving
        return self._status

    def drain_evidence(self):
        out, self._evidence = self._evidence, []
        return out

    def channels(self):
        return {}

    def provenance(self):
        return {}

    def close(self) -> None:
        return None


class _Noise:
    """One thread that asks to be woken every 4 ms and records the worst it got (the machine's floor).

    The loop under test asks its source every 1-4 ms; on a box shared with four other heavy jobs the
    operating system deschedules it, and that is the one cause a test in a single process cannot
    remove. Measuring it in the same process, at the same time, is what keeps the assertion above
    about the *recorder* rather than about the load.
    """

    def __init__(self, period_s: float = 0.004) -> None:
        self.period_s = period_s
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="frame-noise", daemon=True)
        self.worst = 0.0
        self._thread.start()

    def _run(self) -> None:
        last = time.perf_counter()
        while not self._stop.wait(self.period_s):
            now = time.perf_counter()
            self.worst = max(self.worst, now - last)
            last = now

    def stop(self) -> float:
        self._stop.set()
        self._thread.join(timeout=2.0)
        return self.worst


def _wake_noise(period_s: float = 0.004) -> _Noise:
    return _Noise(period_s)


def _folders(base: Path) -> list[Path]:
    return sorted(path for path in base.iterdir() if (path / "session.json").is_file())


def _stats(folder: Path) -> dict:
    return read_json(folder / "session.json").get("recorder_stats") or {}


def _wait_for(check, timeout_s: float = 15.0, what: str = ""):
    deadline = time.monotonic() + timeout_s
    last = None
    while time.monotonic() < deadline:
        last = check()
        if last:
            return last
        time.sleep(0.02)
    raise AssertionError(f"timed out waiting for {what or 'the condition'}: {last!r}")


# ------------------------------------------------------------------------------------------------
# 1. a paced drive at the rig's own rate loses nothing
# ------------------------------------------------------------------------------------------------

def test_a_paced_42_hz_drive_of_three_laps_loses_no_row(tmp_path: Path) -> None:
    """The rig's budget is zero, not 0.2 %: three laps at 42.7 Hz, and every lost row inside a hole.

    The source publishes on its own clock (see `_Paced`), so a stall of the recording loop shows up
    twice: as a hole between two rows (`max_row_gap_s`, `row_gap_total_s`) and as rows the source
    published that no row covers (`updates_missed`). **What this can and cannot prove on a given
    machine:** the queue's side is exact — the producer never waits and the queue's high-water stays
    at a few blocks — but a loop thread can be descheduled by the operating system, and on a loaded
    box it is. So the invariant asserted here is the one that matters and holds either way: *no row is
    lost outside a measured hole* (`updates_missed <= row_gap_total_s * HZ + holes`). Measured with an
    idle machine (report of 2026-12-05): 0 missed, 0 holes, high-water 2 of `MAX_PENDING_BLOCKS`.
    """
    rows = _rows(laps=3)
    adapter = _Paced(rows)
    #: what this machine does to a thread that asks to be woken every 4 ms — the noise floor the
    #: assertion above is written against. One extra thread, printing only (never asserted: it is the
    #: machine, not the recorder, and the next rig check is where that number matters).
    noise = _wake_noise()
    service = RecorderService(adapter, tmp_path)
    service.start()
    try:
        _wait_for(lambda: service.state()["frames_written"] >= len(rows) - 1, 30.0,
                  "the drive to be recorded")
        noise_worst = noise.stop()
    finally:
        service.stop()
    folders = _folders(tmp_path)
    assert len(folders) == 1, [path.name for path in folders]
    stats = _stats(folders[0])
    print(f"published {adapter.index}, rows {stats['rows']}, "
          f"updates_missed {stats['updates_missed']}, "
          f"max_row_gap_s {stats['max_row_gap_s']}, gaps>100ms {stats['row_gaps_over_100ms']}, "
          f"queue high-water {stats['pending_high_water']}/{MAX_PENDING_BLOCKS}, "
          f"producer_blocked_s {stats['producer_blocked_s']}, blocks {stats['blocks']}")
    print(f"this machine's own 4 ms wake latency: worst {noise_worst * 1e3:.0f} ms")
    # 1. every frame the service read became a row: the recorder drops nothing it is handed
    assert stats["rows"] == adapter.index, (
        f"the source handed over {adapter.index} frames and {stats['rows']} became rows")
    # 2. every row the source published and the recorder never saw is inside a measured hole of the
    #    row stream — a hole of `g` seconds can hold `g * HZ` slots and one rounding either way
    hidden = int(round(stats["row_gap_total_s"] * HZ)) + 2 * max(1, stats["row_gaps_over_100ms"])
    assert stats["updates_missed"] <= hidden, (
        f"{stats['updates_missed']} rows were lost but the drive's holes "
        f"({stats['row_gap_total_s']} s in {stats['row_gaps_over_100ms']} of them) can only hold "
        f"{hidden}: the recorder dropped rows the source had published")
    # the queue was never the reason: a lap write is one job, and a block a second is one more
    assert stats["pending_high_water"] <= MAX_PENDING_BLOCKS // 4, stats
    assert stats["producer_blocked_s"] == 0.0, stats
    assert stats["blocks"] >= 3, stats


# ------------------------------------------------------------------------------------------------
# 2. a lap write cannot cost a frame (the rig's 1.308 s, made GIL-bound on purpose)
# ------------------------------------------------------------------------------------------------

def test_a_lap_write_of_a_second_and_a_third_costs_no_frame(tmp_path: Path, monkeypatch) -> None:
    """`max_lap_write_ms` was 1 308 on the rig; here the lap close is made to cost exactly that.

    The work is pure Python on purpose (`classify`/`classify_lap`/`summarise_conditions` are), because
    a `sleep` would give the interpreter lock back and prove nothing. While that burst runs on the
    writer thread the producer keeps its 42.7 Hz cadence: the queue takes the blocks (one a second)
    and the producer never waits, which is what `pending_high_water` and `producer_blocked_s` say.
    """
    real = recorder_mod.summarise_conditions
    fired: list[float] = []

    def slow(rows):
        out = real(rows)
        if not fired:
            spent = time.perf_counter()
            end = spent + 1.308                        # the rig's max_lap_write_ms
            total = 0
            while time.perf_counter() < end:           # GIL-bound, like the classifier
                for index in range(2000):
                    total += index * index
            fired.append(time.perf_counter() - spent)
        return out

    monkeypatch.setattr(recorder_mod, "summarise_conditions", slow)
    rows = _rows(laps=2)
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker=False)
    frames = [Frame(t_s=row["t_s"], values={k: v for k, v in row.items() if k not in ("t_s", "lap")},
                    lap=row["lap"]) for row in rows]
    started = time.perf_counter()
    worst_late = 0.0
    try:
        for index, frame in enumerate(frames):
            target = started + index / HZ
            delay = target - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            worst_late = max(worst_late, time.perf_counter() - target)
            recorder.add(frame)
        time.sleep(0.2)                                # let the writer finish the injected burst
    finally:
        folder = recorder.close()
    stats = _stats(folder.root) if (folder.root / "session.json").is_file() else recorder.meta.recorder_stats
    assert fired, "the injected lap-close burst never ran, so this test proves nothing"
    print(f"lap close {fired[0] * 1e3:.0f} ms, max_lap_write_ms {stats['max_lap_write_ms']}, "
          f"queue high-water {stats['pending_high_water']}/{MAX_PENDING_BLOCKS}, "
          f"producer_blocked_s {stats['producer_blocked_s']}, max_row_gap_s {stats['max_row_gap_s']}, "
          f"the producer's own worst pacing lateness {worst_late * 1e3:.0f} ms")
    assert stats["max_lap_write_ms"] >= 1_300.0, stats
    assert stats["rows"] == len(frames), (
        f"the recorder was handed {len(frames)} rows and kept {stats['rows']}")
    assert stats["producer_blocked_s"] == 0.0, (
        f"the producer waited {stats['producer_blocked_s']} s for room: the queue is too small for a "
        f"lap write")
    assert stats["pending_high_water"] <= MAX_PENDING_BLOCKS, stats
    # The causes that can lengthen a hole here are two, and this test measures both: the operating
    # system descheduling the producer (its own pacing lateness) and the lap close's GIL-bound Python,
    # which the producer thread cannot run through (one interpreter-lock slice per hand-off, tens of
    # milliseconds). The bound is therefore the lateness plus a GIL allowance, and the claim that
    # matters — that no frame is *lost* — is the assertion above it (`rows == len(frames)`, nothing in
    # the queue, the producer never waited). Measured on a loaded 4-core box: 29 ms hole against 5 ms
    # of lateness, and no row lost.
    gil_allowance = 0.06
    assert stats["max_row_gap_s"] <= worst_late + gil_allowance, (
        f"a {stats['max_row_gap_s']} s hole while the lap write ran, the producer itself was "
        f"{worst_late * 1e3:.0f} ms late and the GIL allowance is {gil_allowance * 1e3:.0f} ms")


# ------------------------------------------------------------------------------------------------
# 3. a session boundary does not stall the frame loop
# ------------------------------------------------------------------------------------------------

def test_a_session_boundary_mid_drive_costs_no_frame(tmp_path: Path, monkeypatch) -> None:
    """The game renames the car mid-drive: the folder is closed **off the frame thread**.

    `RecorderService._consume` used to run `Recorder.close()` — the writer join (a lap write in
    flight is 1.2-1.36 s on the rig), a `session.json` write and fsync, and the after-work's
    `Popen` — as the price of one frame. Measured here before the change, in
    `scripts/measure_gap.py`'s `linechange` arm: **2.53 s of a stalled loop, 107 rows**. The close is
    made to cost 0.6 s here, and no row may be lost to it.
    """
    real_close = Recorder.close
    closed: list[float] = []

    def slow_close(self, **kwargs):
        spent = time.perf_counter()
        time.sleep(0.6)                                # a writer join on a slow disk, made certain
        try:
            return real_close(self, **kwargs)
        finally:
            closed.append(time.perf_counter() - spent)

    monkeypatch.setattr(Recorder, "close", slow_close)
    noise = _wake_noise()
    rows = _rows(laps=3)
    adapter = _Paced(rows, rename_after=1.0)
    service = RecorderService(adapter, tmp_path)
    service.start()
    try:
        _wait_for(lambda: len([p for p in tmp_path.iterdir()
                               if (p / "channels.json").is_file()]) >= 2, 20.0, "the second folder")
        # LOCAL FIX L68: let the second folder take a drive's worth of rows — one that is stopped
        # with fewer than `MIN_DRIVE_ROWS` is not a drive and leaves no folder
        time.sleep(0.5)
    finally:
        noise_worst = noise.stop()
        service.stop()
    folders = _folders(tmp_path)
    assert len(folders) >= 2, [path.name for path in folders]
    assert closed and closed[0] >= 0.6, closed
    total_missed = 0
    worst_gap = 0.0
    for folder in folders:
        stats = _stats(folder)
        total_missed += int(stats.get("updates_missed") or 0)
        worst_gap = max(worst_gap, float(stats.get("max_row_gap_s") or 0.0))
        assert not (folder / "session.inprogress").exists(), (
            f"{folder.name} is still marked in progress after stop()")
    print(f"{len(folders)} folders, close {closed[0] * 1e3:.0f} ms, updates_missed {total_missed}, "
          f"max_row_gap_s {worst_gap}, this machine's 4 ms wake latency {noise_worst * 1e3:.0f} ms")
    assert worst_gap <= noise_worst + 0.05, (
        f"a {worst_gap} s hole across the boundary, and this machine's own threads were only "
        f"{noise_worst * 1e3:.0f} ms late: {folders}")
    assert total_missed <= 2, f"{total_missed} rows were lost at a session boundary"


# ------------------------------------------------------------------------------------------------
# 4. `poll.shortfall` means "rows may be lost", and nothing else
# ------------------------------------------------------------------------------------------------

def test_no_shortfall_is_reported_while_nothing_is_recorded(tmp_path: Path) -> None:
    """The rig's paused arm: `period 250 ms, 4 asks/s, margin 0.07, shortfall: true`.

    `POLL_IDLE_S` is what the loop does when no row is wanted, so a 4 asks/s rate against a 42.7 Hz
    source is the CPU saving G56 bought, not a fault. A shortfall is raised only while a session is
    open — i.e. while a missed row is a lost row.
    """
    adapter = _Paced(_rows(laps=1), paused=True)
    service = RecorderService(adapter, tmp_path)
    service.start()
    try:
        time.sleep(1.0)
        report = service.state()["poll"]
        assert report["recording"] is False
        assert report["period_ms"] == round(POLL_IDLE_S * 1000.0, 2), report
        assert report["margin"] < 1.0, report
        assert report["shortfall"] is False, report
        assert not _folders(tmp_path), "a paused game opened a folder"
    finally:
        service.stop()


def test_a_shortfall_is_raised_only_while_rows_are_being_written(tmp_path: Path) -> None:
    """The same numbers with a session open *are* a shortfall — and reach the drive's warnings once.

    The warning used to be recomputed at the close, where `self._recorder` is already None and
    `self._period_s` is whatever the loop did last: a drive that ended while the game was paused wrote
    "4 asks a second" into its own `session.json`. The latch is set by the window that measured it.
    """
    service = RecorderService(_Paced([]), tmp_path)
    service._asks_per_s = 4.0
    service._period_s = POLL_IDLE_S
    service._quantum_s = 0.0156
    service._recorder = object()                       # a session is open; the report only asks whether
    assert service.poll_report()["shortfall"] is True, service.poll_report()

    class _Recorder:
        class meta:                                   # noqa: N801 - a stand-in, nothing more
            warnings: list[str] = []

    stand_in = _Recorder()
    service._note_poll_shortfall(stand_in)             # nothing was measured while recording
    assert stand_in.meta.warnings == [], stand_in.meta.warnings
    service._shortfall_seen = True
    service._shortfall_worst = (4.0, 42.7)
    service._note_poll_shortfall(stand_in)
    assert len(stand_in.meta.warnings) == 1, stand_in.meta.warnings
    assert "4 asks a second for a 43 Hz source" in stand_in.meta.warnings[0], stand_in.meta.warnings
    service._note_poll_shortfall(stand_in)             # once per drive, not once per close
    assert len(stand_in.meta.warnings) == 1, stand_in.meta.warnings


# ------------------------------------------------------------------------------------------------
# 5. the text-path writer: its tmp name, and a directory that went away
# ------------------------------------------------------------------------------------------------

def test_the_lap_temp_name_carries_the_pid_and_the_thread(tmp_path: Path, monkeypatch) -> None:
    """The rig's `FileNotFoundError ... laps/lap_001.csv.tmp` was a **fixed** tmp name.

    This was the last unqualified `*.tmp` in the tree; `core.session.write_json_atomic` states the
    reason in full ("they used to share one tmp name, so one call could replace the file the other was
    still filling"). The name is this process's and this thread's now, and this pins it.
    """
    seen: list[str] = []
    real = recorder_mod._replace_with_retry

    def spy(tmp, path, **kwargs):
        seen.append(Path(tmp).name)
        return real(tmp, path, **kwargs)

    monkeypatch.setattr(recorder_mod, "_replace_with_retry", spy)
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=True, worker=False)
    for row in _rows(laps=1):
        recorder.add(Frame(t_s=row["t_s"], values={k: v for k, v in row.items()
                                                  if k not in ("t_s", "lap")}, lap=row["lap"]))
    folder = recorder.close()
    assert seen, "no lap text file was written, so this test proves nothing"
    assert (folder.root / "laps" / "lap_001.csv").is_file()
    for name in seen:
        assert re.fullmatch(r"lap_\d{3}\.csv\.\d+-\d+\.tmp", name), seen
    assert not list((folder.root / "laps").glob("*.tmp")), "a tmp file was left behind"


def test_the_text_path_lap_file_is_written_after_its_directory_went_away(tmp_path: Path) -> None:
    """A directory removed under the writer costs one retry, not the session (the specification's second cause).

    `laps/` is created before the tmp is opened now, and a tmp that goes away under the write is
    written again from the text still in memory. The rig's failure ended the *session*
    (`RuntimeError: writer: ...` from `close()`), which is the part worth a test: a lost lap must be
    loud, and it must not take the rest of the drive with it.
    """
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=True, worker=False)
    for row in _rows(laps=1):                          # one lap: everything is written at the close
        recorder.add(Frame(t_s=row["t_s"], values={k: v for k, v in row.items()
                                                  if k not in ("t_s", "lap")}, lap=row["lap"]))
    shutil.rmtree(recorder.folder.root / "laps")       # a cleaner, a converter, the driver
    folder = recorder.close()
    lap = folder.root / "laps" / "lap_001.csv"
    assert lap.is_file(), "the lap text was not rebuilt into a directory that had gone away"
    assert lap.read_text(encoding="utf-8").startswith(",") or lap.stat().st_size > 0
    assert not (folder.root / "session.inprogress").exists()


# ------------------------------------------------------------------------------------------------
# 6. `recorder_stats` at the worker, not only at a lap
# ------------------------------------------------------------------------------------------------

def test_the_stats_say_the_gate_and_the_run_before_the_next_lap(tmp_path: Path,
                                                               monkeypatch) -> None:
    """The rig's kill test read `after_work_gate: null` and `after_work_runs: 0` *after the worker ran*.

    The block was written at lap closes only, and the after-work never runs at a lap close — it runs at
    a pause or in the pit lane. It is written when the gate opens and when the worker is reaped, on the
    writer thread, while the car is off track.
    """
    started: list[list[str]] = []

    class _Stub:
        """A worker that has already exited: the recorder must count it without waiting for it."""

        pid = 0

        def poll(self):
            return 0

        def wait(self, *args, **kwargs):           # pragma: no cover - the failure this is for
            raise AssertionError("the recorder waited for the facts worker")

        def communicate(self, *args, **kwargs):    # pragma: no cover
            raise AssertionError("the recorder talked to the facts worker")

    def fake_popen(argv, **kwargs):
        started.append(list(argv))
        return _Stub()

    monkeypatch.delenv("SIMCOACH_FACTS_WORKER", raising=False)
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False)
    try:
        # two laps' rows, one of them closed: a lap is owed to the after-work at the line
        for row in _rows(laps=2)[:LAP_ROWS + 10]:
            recorder.add(Frame(t_s=row["t_s"], values={k: v for k, v in row.items()
                                                      if k not in ("t_s", "lap")}, lap=row["lap"]))
        # ...and now the game pauses, which is the gate: the writer thread asks every half second
        recorder.vehicle_state(in_pit=None, paused=True)
        payload = _wait_for(
            lambda: read_json(recorder.folder.root / "session.json")
            if (read_json(recorder.folder.root / "session.json") or {}).get("recorder_stats", {})
            .get("after_work_runs") else None,
            15.0, "the worker's run to reach session.json",
        )
        marker_while_live = (recorder.folder.root / "session.inprogress").exists()
    finally:
        recorder.close()
    stats = payload["recorder_stats"]
    assert started, "no worker was started at all"
    print(f"started {started[0][4:]}, gate {stats['after_work_gate']}, "
          f"runs {stats['after_work_runs']}, laps {stats['after_work_laps']}")
    assert stats["after_work_gate"] == "paused", stats
    assert stats["after_work_runs"] >= 1, stats
    assert stats["after_work_laps"] >= 1, stats
    assert marker_while_live, (
        "the point of the test is that this block is on the disk *while* the drive is live")
