"""G56 — the after-work's licence is the game's own state, and nothing else (rig 2026-12-05).

The rig's A/B, measured in the records of two Nordschleife drives:

* `SIMCOACH_FACTS_WORKER=off`: 3 laps and a part lap, **no stall** (biggest clock step in a lap's
  first 10 s 0.034–0.064 s);
* default (`deferred`): 4 laps and a part lap, **a 2.4–3.3 s stall at ~630 m in every lap**, 11–12 s
  after the line — lap 2: 3.34 s from t 11.07 → 14.41 s while the car moved 631 → 643 m at 67 km/h
  — and the same moment the previous lap's record was rewritten 6.7 MB → 2.0 MB.

The cause was an inference: `ingest/recorder.py:_car_on_track` called the car "in the pit lane" when
`_in_pit_lane(speed, distance, length)` held — `laps.classify`'s window, within 5 % of the lap of the
line (`pit_window_fraction` 0.05, so **1,270 m** on the 25,389 m Nordschleife) at no more than 80 km/h
(`pit_speed_kmh`). The slow corner at ~630 m is taken at 67–72 km/h. A car in a corner is not in the
pit lane, and no threshold of ours gets to decide that: the game publishes `mPitModes`
(`ingest/ams2/shm.py`), `SourceStatus.in_pit` carries it, and `/api/live/state` already shows it.

What this file pins:

1. **a whole fast lap of the rig's own shape starts no worker**, corner included — on the driver's
   own 16:03 Nordschleife lap when the repository has it, and on a synthetic 25 km lap shaped like it
   when it does not;
2. **a source that cannot report pit state never runs the after-work** until the session ends
   (`after_work_gate` is `None` during the drive and `"end"` after the close) — replay, synthetic and
   the SimHub bridge are named in `ingest.service.PIT_STATE_SOURCES`'s comment, and the tests here
   say the same thing;
3. **the game's flag does reach the recorder**: `native_ams2`'s `in_pit` is passed through, and the
   same flag from a bridge that cannot report it is passed as `None`, not as a fabricated `False`.
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import pytest

import real_drives
from core import csvio
from core.contract import Frame, SessionMeta, SourceStatus
from ingest import service as service_mod
from ingest.recorder import Recorder
from ingest.service import RecorderService
from laps.columns import lap_file_of

#: The rig's track: the 25,389 m Nordschleife, where 5 % is 1,270 m and the slow corner is at 630 m.
NURBURGRING_M = 25_389.0
PIT_WINDOW_M = 0.05 * NURBURGRING_M          # 1,269.5 m — the window that used to be the bug
HZ = 60.0

REAL_DRIVE = real_drives.drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")


def _meta(**overrides) -> SessionMeta:
    payload = dict(track="Nordschleife", layout="", car="F-HIT", car_class="F-HIT",
                   date_utc="2026-01-01T00:00:00Z", game="AMS2", source="synthetic",
                   sample_hz=HZ, track_length_m=NURBURGRING_M)
    payload.update(overrides)
    return SessionMeta(**payload)


class _StubPopen:
    """A child that never exits: the recorder must not care, and the test counts the spawns."""

    pid = 0

    def __init__(self, argv):
        self.argv = list(argv)
        self.returncode = None

    def poll(self):
        return self.returncode


@pytest.fixture()
def spawned(monkeypatch) -> list[list[str]]:
    started: list[list[str]] = []

    def fake_popen(argv, **kwargs):
        started.append(list(argv))
        return _StubPopen(argv)

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    return started


def _frame(t_s: float, distance: float, speed_kmh: float, lap: int) -> Frame:
    return Frame(t_s=t_s, values={"lap_dist_m": distance, "speed_kmh": speed_kmh, "throttle": 1.0,
                                 "brake": 0.0, "gear": 5, "rpm": 6_000.0, "lap_valid": 1},
                 lap=lap)


def _rig_shaped_lap(rows: int = 1_400) -> list[dict]:
    """A lap shaped like the rig's: 60–270 km/h, and the slow corner at 630 m inside the pit window.

    The corner is the point of the fixture. It is at 630 m — well inside 5 % of 25,389 m — and it is
    taken at 67 km/h, which is under `pit_speed_kmh` 80. Both of the old test's conditions hold there
    and the car is on the road, which is exactly what the inference could not tell.
    """
    out: list[dict] = []
    step = NURBURGRING_M / rows
    for index in range(rows):
        distance = index * step
        if 560.0 <= distance <= 760.0:
            speed = 67.0                      # the slow corner, in the corner of the pit window
        elif distance < 400.0 or distance > NURBURGRING_M - 400.0:
            speed = 60.0                      # the pit straight
        else:
            speed = 270.0 - 130.0 * abs(((distance / 2_000.0) % 2.0) - 1.0)
        out.append({"t_s": index / HZ, "lap_dist_m": distance, "speed_kmh": speed})
    return out


def _real_lap_rows() -> list[dict]:
    """The driver's own lap 3 of the 16:03 Nordschleife drive, as floats — or [] if absent."""
    folder = real_drives.drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
    if folder is None:
        return []
    path = lap_file_of(Path(folder) / "laps" / "lap_003.csv")
    if not path.is_file():
        return []
    _columns, rows = csvio.read_csv(path)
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


def _feed_lap(recorder: Recorder, rows: list[dict], *, lap: int, paced: bool = False) -> None:
    """Feed one lap's rows with the game saying "on track" at every one of them."""
    from core.contract import EVIDENCE_COLUMNS

    for row in rows:
        # the evidence columns describe the reader, not the drive: a Frame never carries them
        values = {k: v for k, v in row.items()
                  if k not in ("t_s", "lap") and k not in EVIDENCE_COLUMNS}
        recorder.vehicle_state(in_pit=False, paused=False)     # the game's word, once a frame
        recorder.add(Frame(t_s=float(row["t_s"]), values=values, lap=lap))
        if paced:
            time.sleep(1.0 / HZ)


def _wait_for(predicate, timeout_s: float = 5.0, step_s: float = 0.02) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(step_s)
    return bool(predicate())


# ------------------------------------------------------------------------------------------------
# 1. a whole fast lap through the pit-window corner starts no worker
# ------------------------------------------------------------------------------------------------

def test_a_whole_lap_of_the_rigs_shape_starts_no_worker(tmp_path: Path, spawned) -> None:
    """60–270 km/h, the 67 km/h corner at 630 m, the line crossed into a second lap: zero spawns.

    v0.3.25 would have started the worker at the corner *and* deferred until the next 80 km/h
    moment, which on the Nordschleife is the corner again — 11–12 s after the line, which is where
    the rig measured the freeze.
    """
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False)
    try:
        rows = _rig_shaped_lap()
        _feed_lap(recorder, rows, lap=1)
        # ...and over the line, which closes lap 1 and owes its after-work
        _feed_lap(recorder, rows[:300], lap=2)
        assert _wait_for(lambda: recorder._worker_laps == [1], timeout_s=5.0), \
            "the lap is owed its after-work, so the test is measuring the right thing"
        # the writer thread is asked the gate after every batch of jobs, and every half second while
        # the queue is empty: give it more than that half second, then look
        time.sleep(0.8)
        assert spawned == [], f"a worker started with the car on track: {spawned}"
        assert recorder.stats()["after_work_deferred_s"] > 0.0, \
            "the deferral is measured, not assumed"
        assert recorder.stats()["after_work_gate"] is None, "nothing has released it"

        # the game says the car is in the pit lane — now it may run, on the lap that is owed
        recorder.vehicle_state(in_pit=True, paused=False)
        assert _wait_for(lambda: recorder._worker is not None, timeout_s=5.0)
        assert len(spawned) == 1 and spawned[0][4:] == ["--lap", "1"], spawned
        assert recorder.stats()["after_work_gate"] == "pit"
    finally:
        recorder.close()


@real_drives.needs(REAL_DRIVE, "the 16:03 Nordschleife drive")
def test_a_whole_real_lap_starts_no_worker(tmp_path: Path, spawned) -> None:
    """The same, on the driver's own lap: 20,000 rows at the speed the rig measured the freeze at.

    No pacing here — a 25 km lap at 37 Hz is eight minutes of wall clock. The claim is about *where*
    the worker may start, and every frame of the lap is fed with the game saying "on track", so the
    answer is the same as it would be paced; the paced half is
    `tests/test_g56_freeze.py::test_a_lap_line_at_speed_defers_the_after_work_and_the_pit_lane_releases_it`.
    """
    rows = _real_lap_rows()
    assert rows, "the drive is present but its lap 3 could not be read"
    speeds = [float(row["speed_kmh"]) for row in rows if row.get("speed_kmh") is not None]
    assert min(speeds) < 80.0 and max(speeds) > 200.0, (min(speeds), max(speeds))
    windows = [float(row["lap_dist_m"]) for row in rows
               if row.get("lap_dist_m") is not None and float(row["speed_kmh"] or 0) < 80.0]
    assert windows and min(windows) < PIT_WINDOW_M, (
        f"the fixture stopped containing the corner the rig froze in: slowest rows at {windows[:3]}")

    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False)
    try:
        _feed_lap(recorder, rows, lap=1)
        _feed_lap(recorder, rows[:200], lap=2)
        assert _wait_for(lambda: recorder._worker_laps == [1], timeout_s=5.0)
        time.sleep(0.3)
        assert spawned == [], f"a worker started with the car on track: {spawned}"
    finally:
        recorder.close()


def test_a_paced_stint_through_the_corner_starts_no_worker(tmp_path: Path, spawned) -> None:
    """A wall-clock second of the corner itself, at the rig's own distance and speed.

    The corner is the one place v0.3.25 released the worker, so it is the one place worth pacing.
    """
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False)
    try:
        rows = [{"t_s": index / HZ, "lap_dist_m": 600.0 + index * 0.7, "speed_kmh": 67.0}
                for index in range(int(HZ * 1.2))]
        _feed_lap(recorder, rows, lap=1, paced=True)
        assert spawned == [], spawned
        assert recorder._may_run_after_work() == (False, "on-track")
    finally:
        recorder.close()


# ------------------------------------------------------------------------------------------------
# 2. a source that cannot report pit state waits for the session end
# ------------------------------------------------------------------------------------------------

class _Lapping:
    """A source that hands over a whole lap of the rig's shape and then keeps driving."""

    source_id = "synthetic"

    def __init__(self, *, in_pit: bool = False, paused: bool = False) -> None:
        self._frames = [_frame(row["t_s"], row["lap_dist_m"], row["speed_kmh"], 1)
                        for row in _rig_shaped_lap(600)]
        self._frames += [_frame(11.0 + index / HZ, 20.0 + index, 250.0, 2)
                         for index in range(120)]
        self._index = 0
        self._status = SourceStatus(connected=True, game="AMS2", track="Nordschleife",
                                    layout="GP", car="F-HIT", car_class="F-HIT", paused=paused,
                                    in_pit=in_pit, lap=1, track_length_m=NURBURGRING_M,
                                    sample_hz_measured=HZ)
        #: set to a frame count to pause the game once that many frames have been handed over
        self.pause_after = None

    def open(self, cfg=None) -> None:
        return None

    def read(self):
        if self.pause_after is not None and self._index >= self.pause_after:
            self._status.paused = True
        batch = self._frames[self._index:self._index + 30]
        self._index += len(batch)
        return batch

    def status(self):
        return self._status

    def channels(self):
        return {"speed_kmh": True, "lap_dist_m": True}

    def provenance(self):
        return {"distance_source": "synthetic"}

    def close(self) -> None:
        return None


def _run_service(adapter, base: Path, seconds: float, monkeypatch) -> RecorderService:
    started: list[list[str]] = []

    def fake_popen(argv, **kwargs):
        started.append(list(argv))
        return _StubPopen(argv)

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    service = RecorderService(adapter, base)
    service.start()
    time.sleep(seconds)
    service.stop()
    service.spawned = started                               # type: ignore[attr-defined]
    return service


def test_a_source_without_pit_state_runs_nothing_until_the_session_ends(tmp_path: Path,
                                                                      monkeypatch) -> None:
    """Synthetic, replay, SimHub: no pit channel, so `None`, so the worker waits for the close.

    The specification's words: *"A source that cannot report pit state (synthetic, replay) must be documented
    as 'never runs until the session ends', and its tests say so."* This is that test. The gate in
    `session.json` says `"end"`, which is how the rig can tell a source that cannot report from a
    drive that simply never went to the pits.
    """
    adapter = _Lapping()
    service = _run_service(adapter, tmp_path, 2.0, monkeypatch)
    spawned = service.spawned                                # type: ignore[attr-defined]
    assert service.state()["frames_written"] > 0, "the drive was recorded, so the gate was exercised"
    assert len(spawned) == 1, f"the session end is the only place it may run: {spawned}"
    assert spawned[0][4:] == [], "the close sweeps the folder: no lap number"
    folders = [p for p in tmp_path.iterdir() if (p / "session.json").is_file()]
    assert folders, "no session folder was written"
    from core.session import read_json

    stats = read_json(folders[0] / "session.json")["recorder_stats"]
    assert stats["after_work_gate"] == "end", stats
    assert stats["after_work_laps"] >= 1, stats


def test_the_native_ams2_flag_reaches_the_recorder_and_a_bridge_flag_does_not(tmp_path: Path,
                                                                            monkeypatch) -> None:
    """`SourceStatus.in_pit` is the game's, and only `native_ams2` really has one.

    `SourceStatus.in_pit` defaults to `False`, so passing it for an adapter that never fills it would
    be inventing the one fact this item is about. `PIT_STATE_SOURCES` is the list of adapters that
    fill it, and this test is the reason it exists.
    """
    seen: list[tuple] = []
    real = Recorder.vehicle_state

    def spy(self, *, in_pit, paused):
        seen.append((in_pit, paused))
        return real(self, in_pit=in_pit, paused=paused)

    monkeypatch.setattr(Recorder, "vehicle_state", spy)
    native = _Lapping(in_pit=True)
    native.source_id = "native_ams2"
    _run_service(native, tmp_path / "native", 1.0, monkeypatch)
    assert seen, "the service never told the recorder anything about the car"
    assert all(call[0] is True for call in seen), seen[:3]

    seen.clear()
    bridge = _Lapping(in_pit=True)
    bridge.source_id = "simhub"
    _run_service(bridge, tmp_path / "bridge", 1.0, monkeypatch)
    assert seen, "the service never told the recorder anything about the car"
    assert all(call[0] is None for call in seen), (
        "a bridge with no pit channel was reported as 'not in the pit lane': " + repr(seen[:3]))


def test_a_paused_game_is_reported_as_paused_even_though_no_row_is_written(tmp_path: Path,
                                                                        monkeypatch) -> None:
    """A paused game publishes frames and this service drops every one of them — the gate still hears.

    Without this the after-work would never run on a paused game, which is the one moment it is
    certainly safe: v0.3.25 got it from a silence ("no frame for a second"), and the silence rule is
    gone with the rest. The pause here arrives after a lap has been closed, so there is something
    owed; the worker must run on the game's flag alone, with the car still on the road.
    """
    adapter = _Lapping()
    adapter.pause_after = 630                               # the lap crossing is at frame 600
    service = _run_service(adapter, tmp_path, 2.0, monkeypatch)
    assert service.state()["frames_written"] > 0, "the drive was recorded, so the gate was exercised"
    spawned = service.spawned                                # type: ignore[attr-defined]
    assert spawned, "the pause released nothing, and a pause is a licence"
    assert spawned[0][4:] == ["--lap", "1"], spawned
    from core.session import read_json

    folders = [p for p in tmp_path.iterdir() if (p / "session.json").is_file()]
    assert folders
    stats = read_json(folders[0] / "session.json")["recorder_stats"]
    assert stats["after_work_gate"] == "paused", stats


def test_the_service_reports_the_pit_sources_it_knows() -> None:
    assert "native_ams2" in service_mod.PIT_STATE_SOURCES
    for other in ("replay", "synthetic", "simhub", "dead"):
        assert other not in service_mod.PIT_STATE_SOURCES, (
            f"{other} has no pit channel in this tree; listing it would fabricate the flag "
            f"`SourceStatus.in_pit` defaults to")
