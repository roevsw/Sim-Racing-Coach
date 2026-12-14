"""G56 second half — what the native window really spends its core on (rig 2026-12-04).

The rig measured 20.4 % of a core in the native window while driving, against the earlier claim of
0.24 % (74 µs a frame at 32 Hz), and it had been the same 20 % in v0.3.23: *"'It is Windows' is not
an answer"*. These tests are the measurement, kept as a test so the next rig check has a baseline on
a machine that is not the rig, and so a regression of the kind v0.3.24 fixed (a `session.json`
rewrite per frame) fails here in seconds instead of costing a drive.

The breakdown they pin, measured on this machine with the 16:03 Nordschleife drive's own rows
(19 996 of them, `REPORT.md` has the whole table):

* `Recorder.add` — the recorder's whole per-frame Python, including the row dict and the queue —
  **49 µs a frame**, 0.18 % of a core at 37 Hz. That is the number the earlier 0.24 % was about;
* the same recorder fed at a paced 37 Hz — **226 µs a frame**, 0.83 % of a core, because the pacing
  itself (a sleep and a wake per frame) is inside the measurement;
* the source's own parse of one 20 700-byte snapshot — `ingest.ams2.shm.parse`, **10.7 µs**;
* the whole `RecorderService` loop with a 37 Hz source — **2.1 %** of a core, and **1.7 %** of it
  with the game paused (no row written at all): the constant term is the loop's asking, which is
  what `_poll_period` now stops it doing 900 times a second;
* one `/api/live/state` — 3.5 ms, and the page asks every 2 s: **0.2 %** of a core.

So on this machine the recorder is not the 20.4 %, the page is not, and the one term that is a
polling thread is. The rig's own arms say the same thing (14.9 % while paused, where this service
writes nothing), and `ingest/service.py:POLL_RECORDING_MAX_S` is where that was answered.
"""

from __future__ import annotations

import statistics
import time
from pathlib import Path

import pytest

from core.contract import Frame, SessionMeta, SourceStatus
from ingest import service as service_mod
from ingest.recorder import Recorder
from ingest.service import RecorderService

HZ = 37.0


# ------------------------------------------------------------------------------------------------
# fixtures and a paced source
# ------------------------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _no_after_work(monkeypatch):
    """Nothing in this file is about the facts worker, and a child process left running after the
    deck would land in the next measurement (and in the next test file's). The switch is G56's own:
    `SIMCOACH_FACTS_WORKER=off` starts no worker at all."""
    monkeypatch.setenv("SIMCOACH_FACTS_WORKER", "off")

def _meta(**overrides) -> SessionMeta:
    payload = dict(track="Test Ring", layout="GP", car="F-HIT", car_class="F-HIT",
                   date_utc="2026-01-01T00:00:00Z", game="AMS2", source="synthetic",
                   sample_hz=HZ, track_length_m=4_000.0)
    payload.update(overrides)
    return SessionMeta(**payload)


def _real_rows() -> list[dict]:
    """A real lap's rows, as floats — or an empty list when the checkout has no such drive.

    The drive is named through `real_drives.drive()` and the literal is passed to it here, so this
    module finds the drive in `sessions/` on the rig as well as in `.scratch/` here
    (`tests/test_real_drives.py` refuses a folder name written anywhere else).
    """
    from real_drives import drive
    from laps.columns import lap_file_of

    folder = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
    if folder is None:
        return []
    lap = lap_file_of(Path(folder) / "laps" / "lap_003.csv")
    if not lap.is_file():
        return []
    from core import csvio
    _columns, rows = csvio.read_csv(lap)
    out = []
    for row in rows:
        clean = {}
        for key, value in row.items():
            if value is None or value == "":
                clean[key] = None
                continue
            try:
                clean[key] = float(value)
            except ValueError:
                clean[key] = value
        out.append(clean)
    return out


def _frames(rows: list[dict]) -> list[Frame]:
    return [Frame(t_s=float(row["t_s"]),
                  values={k: v for k, v in row.items()
                          if k not in ("t_s", "lap") and k not in ("seq", "seq_delta",
                                                                  "paused_frames", "game_state")},
                  lap=row.get("lap")) for row in rows]


def _synthetic_frames(count: int = 400) -> list[Frame]:
    return [Frame(t_s=index / HZ,
                  values={"lap_dist_m": (index * 2.0) % 4_000.0, "speed_kmh": 200.0,
                          "throttle": 1.0, "brake": 0.0, "gear": 5, "rpm": 6_000.0,
                          "lap_valid": 1},
                  lap=1 + index * 2 // 4_000) for index in range(count)]


class _Paced:
    """A source that publishes one frame every `1/hz` seconds and counts how often it is asked."""

    source_id = "synthetic"

    def __init__(self, frames: list[Frame], *, hz: float = HZ, every_read: bool = False) -> None:
        self.frames = frames
        self.index = 0
        self.reads = 0
        self.hz = hz
        self.every_read = every_read
        self.paused = False
        self._next = 0.0
        self._status = SourceStatus(connected=True, game="AMS2", track="Test Ring", layout="GP",
                                    car="F-HIT", car_class="F-HIT", paused=False, lap=1,
                                    track_length_m=4_000.0, sample_hz_measured=hz)

    def open(self, cfg=None) -> None:
        self._next = time.perf_counter()

    def read(self):
        self.reads += 1
        self._status.paused = self.paused
        now = time.perf_counter()
        if not self.every_read and now < self._next:
            return []
        self._next = max(self._next + 1.0 / self.hz, now)
        frame = self.frames[self.index % len(self.frames)]
        self.index += 1
        return [Frame(t_s=now, values=frame.values, lap=1)]

    def status(self):
        return self._status

    def channels(self):
        return {}

    def provenance(self):
        return {}

    def close(self) -> None:
        return None


def _run(adapter: _Paced, base: Path, seconds: float) -> RecorderService:
    service = RecorderService(adapter, base)
    service.start()
    time.sleep(seconds)
    service.stop()
    return service


# ------------------------------------------------------------------------------------------------
# 1. the recorder's own per-frame Python
# ------------------------------------------------------------------------------------------------

def test_a_frame_of_real_rows_costs_microseconds(tmp_path: Path) -> None:
    """`Recorder.add` with a real lap's 20 000 rows: the number the earlier 0.24 % was about.

    The bound is 1 ms a frame — twenty times what this machine measures and still only 3.7 % of a
    core at 37 Hz. It is there to catch the failure v0.3.24 fixed (`session.json` rewritten 0.688
    times a frame), which cost milliseconds a frame on the rig's disk, not to pin a machine speed.
    """
    rows = _real_rows()
    if not rows:
        pytest.skip("this checkout has no 16:03 Nordschleife drive to measure with")
    frames = _frames(rows[:4_000])
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker=False)
    try:
        started = time.process_time()
        for frame in frames:
            recorder.add(frame)
        per_frame = (time.process_time() - started) / len(frames)
    finally:
        recorder.close()
    print(f"Recorder.add: {per_frame * 1e6:.1f} us a frame with real rows "
          f"({per_frame * HZ * 100:.2f} % of a core at 37 Hz)")
    assert per_frame < 0.001, f"{per_frame * 1e6:.0f} us a frame"


def test_a_paced_recording_of_real_rows_stays_under_a_percent_of_a_core(tmp_path: Path) -> None:
    """The same, fed at the rig's own cadence on the wall clock (a sleep and a wake per frame)."""
    rows = _real_rows()
    if not rows:
        pytest.skip("this checkout has no 16:03 Nordschleife drive to measure with")
    frames = _frames(rows)
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker=False)
    seconds, count = 6.0, 0
    try:
        started, clock = time.process_time(), time.monotonic()
        while time.monotonic() - clock < seconds:
            frame = frames[count % len(frames)]
            recorder.add(Frame(t_s=frame.t_s + count / HZ, values=frame.values, lap=frame.lap))
            count += 1
            time.sleep(1 / HZ)
        share = (time.process_time() - started) / seconds * 100.0
    finally:
        recorder.close()
    print(f"a paced recording: {share:.2f} % of a core, {count} frames in {seconds} s")
    assert count > seconds * HZ * 0.5, "the loop did not keep up with its own pacing"
    assert share < 5.0, f"{share:.2f} % of a core for a paced recording"


# ------------------------------------------------------------------------------------------------
# 2. the loop that asks the source: the one polling thread in the window
# ------------------------------------------------------------------------------------------------

def test_a_real_time_source_is_not_asked_nine_hundred_times_a_second(tmp_path: Path) -> None:
    """The rig: 14.9 % of a core while the game was paused, where this service writes no row at all.

    A source publishing at 37 Hz gets one frame per 27 ms; asking it at 1 ms is 25 empty asks for
    every frame, and the empty ask is the platform's cost, not ours. Three empty asks in a row now
    mean "wait 4 ms", and a frame puts the loop back on 1 ms at once.
    """
    adapter = _Paced(_synthetic_frames(), hz=HZ)
    _run(adapter, tmp_path, 2.0)
    per_second = adapter.reads / 2.0
    print(f"{per_second:.0f} asks a second for a 37 Hz source (was ~900 at a fixed 1 ms)")
    assert per_second < 600, f"{per_second:.0f} asks a second"
    assert per_second > 100, f"{per_second:.0f} asks a second: the loop stopped listening"


def test_a_paused_game_is_asked_the_same_slow_way(tmp_path: Path) -> None:
    """The rig's paused arm (14.9 % of a core) with every row dropped: nothing is written either
    way, so the asking is all that is left — and it is answered by the same rule.

    The recorder is opened first (a drive in progress) and *then* the game pauses: on the rig the
    pause happened mid-drive, and that is the arm whose 14.9 % of a core has to be explained.
    """
    adapter = _Paced(_synthetic_frames(), hz=HZ)
    service = RecorderService(adapter, tmp_path)
    service.start()
    try:
        time.sleep(1.0)
        assert service.state()["recording"], "no session opened, so there is nothing to pause"
        adapter.paused = True
        before = adapter.reads
        time.sleep(2.0)
        service.stop()
    finally:
        service.stop()
    per_second = (adapter.reads - before) / 2.0
    print(f"{per_second:.0f} asks a second for a paused game with the recorder open")
    assert per_second < 600, f"{per_second:.0f} asks a second"
    assert per_second > 50, f"{per_second:.0f} asks a second: the loop stopped listening"


def test_a_fast_source_is_still_asked_every_millisecond_and_loses_nothing(tmp_path: Path) -> None:
    """A replay at `replay_speed=0` (or any source that hands over a frame on every ask) must be
    polled exactly as often as before: one frame per ask means the loop never backs off."""
    frames = _synthetic_frames(300)
    adapter = _Paced(frames, every_read=True)
    service = _run(adapter, tmp_path, 1.0)
    stats = service.state()
    written = stats["frames_written"]
    print(f"{adapter.reads} asks, {adapter.index} frames offered, {written} written")
    assert adapter.reads >= adapter.index, "the loop asked less often than it was given frames"
    assert written == adapter.index, f"{adapter.index - written} frames were dropped"
    assert adapter.index > 200, "the source was slower than the test assumed"


def test_the_poll_rule_backs_off_only_after_three_empty_asks() -> None:
    service = RecorderService(_Paced([]), Path("."))
    assert service._poll_period(True, 0) == service_mod.POLL_RECORDING_S
    assert service._poll_period(True, service_mod.POLL_QUIET_POLLS - 1) == service_mod.POLL_RECORDING_S
    assert service._poll_period(True, service_mod.POLL_QUIET_POLLS) == service_mod.POLL_RECORDING_MAX_S
    assert service._poll_period(False, 0) == service_mod.POLL_IDLE_S
    assert service_mod.POLL_RECORDING_MAX_S <= 1.0 / 60.0 / 4.0 + 1e-9, \
        "a 60 Hz source must still be asked at least four times a frame"
