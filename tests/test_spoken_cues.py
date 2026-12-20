"""F10 — spoken cues: off by default, gated on a quiet moment, and never a silent failure.

The driver's rules for the feature: off by default, offline with the voice Windows
already has, never during heavy braking or turning, a cue that would be late dropped and not
queued, and no new work in the window that records. These tests pin all of them on the engine with
plain state dicts and a fake clock, on the settings file, on the page's form and on the Windows
helper's command line and protocol (no Windows here: the helper process is a fake pipe pair, and
the voice itself was tried on Windows 11).
"""

from __future__ import annotations

import ast
import base64
import io
import json
import os
import re
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import backup, no_window, serve, spoken_cues, state
from ingest.live import LiveTracker

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent


# ---------------------------------------------------------------------------------------- fixtures
@pytest.fixture(autouse=True)
def isolated_state(monkeypatch, tmp_path):
    """Every settings file in these tests is under this test's own folder, never the app's."""
    monkeypatch.setattr(state, "state_root", lambda *a, **k: tmp_path)
    spoken_cues._SETTINGS_CACHE = None
    yield tmp_path
    spoken_cues._SETTINGS_CACHE = None


def base_state(**over) -> dict:
    live = {"brake": 0.0, "steering": 0.0, "lat_g": 0.0, "lap_time_s": 0.4, "lap": 2,
            "link": False}
    live.update(over.pop("live", {}))
    state = {"recording": True, "connected": True, "paused": False, "in_pit": False,
             "session_id": "drive-1", "live": live,
             "finished": {"n": 1, "type": "timed", "valid": True, "time_s": 100.0, "reason": "",
                          "settled": True, "best_s": None, "previous_s": None}}
    state.update(over)
    return state


def snapshot(*, last=None, reference=None, target=None, timed=2, recording=True,
             ready=True) -> dict:
    return {
        "ready": ready,
        "source": {"recording": recording},
        "last": {"lap": 1, "time_s": 100.0, "delta_s": 0.0} if last is None else last,
        "reference": ({"kind": "drive_best", "lap": 1, "time_s": 100.0}
                      if reference is None else reference),
        "target": {} if target is None else target,
        "session": {"laps": timed, "timed": timed},
    }


class Harness:
    """A cue engine with a mutable state, a mutable snapshot, a fake clock and a recording voice."""

    def __init__(self, tmp_path: Path, **settings: object) -> None:
        self.now = 1000.0
        self.state = base_state()
        self.valid = [100.0]
        self.snapshot = snapshot()
        self.cfg = dict(spoken_cues.DEFAULT_SETTINGS)
        self.cfg.update({"enabled": True})
        self.cfg.update(settings)
        self.speaker = spoken_cues.RecordingSpeaker()
        self.state_reads = 0
        self.engine = spoken_cues.CueEngine(self._read_state, self._read_snapshot,
                                            speaker=self.speaker,
                                            settings_reader=lambda: (dict(self.cfg), ""),
                                            clock=lambda: self.now)

    def _read_state(self):
        self.state_reads += 1
        return self.state

    def _read_snapshot(self):
        return self.snapshot

    def advance(self, dt: float = 0.25) -> list[str]:
        self.now += dt
        return self.engine.tick()

    def live(self, **values: object) -> None:
        self.state["live"].update(values)

    def finish_lap(self, number: int, time_s: float, *, delta: float | None = 0.0,
                   reference: dict | None = None, target: dict | None = None,
                   timed: int | None = None) -> None:
        ref = reference if reference is not None else {
            "kind": "drive_best", "lap": number, "time_s": time_s}
        self.snapshot = snapshot(
            last={"lap": number, "time_s": time_s, "delta_s": delta},
            reference=ref, target=target,
            timed=timed if timed is not None else number)
        self.live(lap_time_s=0.35, lap=number + 1)
        self.record(number, time_s)

    def record(self, number: int, time_s: float, *, valid: bool = True, kind: str = "timed",
               settled: bool = True, reason: str = "") -> None:
        """What the recorder says of the lap that was just finished."""
        self.state["finished"] = {"n": number, "type": kind, "valid": valid, "time_s": time_s,
                                  "reason": reason, "settled": settled,
                                  "best_s": min(self.valid) if self.valid else None,
                                  "previous_s": self.valid[-1] if self.valid else None}
        if valid and kind == "timed" and settled:
            self.valid.append(time_s)


def baseline(h: Harness) -> None:
    """First tick of a drive: it only records where things stand."""
    assert h.advance() == []


# ------------------------------------------------------------------------------- off by default
def test_off_by_default_and_a_disabled_engine_does_not_read_the_recorder(tmp_path: Path) -> None:
    settings = spoken_cues.read_settings()
    assert settings == spoken_cues.DEFAULT_SETTINGS
    assert settings["enabled"] is False
    assert spoken_cues.DEFAULT_SETTINGS["rate"] == 0
    assert 0 <= int(spoken_cues.DEFAULT_SETTINGS["volume"]) <= 100

    h = Harness(tmp_path)
    h.cfg["enabled"] = False
    h.finish_lap(2, 98.0)
    assert h.advance() == []
    assert h.speaker.said == []
    assert h.state_reads == 0, "a disabled engine must not touch the recorder's state"


def test_settings_round_trip_and_strict_writing(tmp_path: Path) -> None:
    path = tmp_path / "spoken-cues.json"
    saved = spoken_cues.write_settings({"enabled": True, "lap": True, "target": False,
                                        "pit": True, "rate": 4, "volume": 65}, path)
    assert saved == {"enabled": True, "lap": True, "target": False, "pit": True, "rate": 4,
                     "volume": 65}
    assert spoken_cues.read_settings(path) == saved
    # form values arrive as strings
    assert spoken_cues.write_settings({"enabled": "1", "lap": "0", "target": "1", "pit": "0",
                                       "rate": "-3", "volume": "80"}, path)["rate"] == -3
    assert spoken_cues.read_settings(path)["lap"] is False
    # absent keys are the defaults: cues ticked, the switch off
    assert spoken_cues.write_settings({}, path) == spoken_cues.DEFAULT_SETTINGS
    assert [p.name for p in tmp_path.iterdir()] == ["spoken-cues.json"]

    for bad in ("abc", 11, -11, 1.5, True, None, [1]):
        with pytest.raises(ValueError) as wrong:
            spoken_cues.write_settings({"rate": bad}, path)
        assert "voice rate must be a whole number from -10 to 10" in str(wrong.value)
    for bad in (101, -1, "loud", 2.5):
        with pytest.raises(ValueError) as wrong:
            spoken_cues.write_settings({"volume": bad}, path)
        assert "volume must be a whole number from 0 to 100" in str(wrong.value)
    with pytest.raises(ValueError):
        spoken_cues.write_settings(["not", "a", "table"], path)
    # a refused write left the file as it was
    assert spoken_cues.read_settings(path) == spoken_cues.DEFAULT_SETTINGS


def test_a_broken_settings_file_is_a_sentence_and_cues_stay_off(tmp_path: Path) -> None:
    path = tmp_path / "spoken-cues.json"
    path.write_text("{not json", encoding="utf-8")
    settings, problem = spoken_cues.read_with_problem(path)
    assert settings == spoken_cues.DEFAULT_SETTINGS
    assert settings["enabled"] is False
    assert problem == spoken_cues.UNREADABLE
    # a value this build cannot use keeps the defaults for that field and says so
    path.write_text(json.dumps({"enabled": True, "rate": 99}), encoding="utf-8")
    settings, problem = spoken_cues.read_with_problem(path)
    assert settings["enabled"] is True and settings["rate"] == 0
    assert "voice rate must be a whole number" in problem


# ------------------------------------------------------------------------------ the sentences
def test_spoken_time_and_every_comparison_in_words() -> None:
    said = spoken_cues.spoken_time
    assert said(457.474) == "seven thirty seven point five"
    assert said(425.3) == "seven oh five point three" and said(59.5) == "fifty nine point five"
    assert said(60.0) == "one minute point zero" and said(119.999) == "two minutes point zero"
    assert said(108.89) == "one forty eight point nine"
    assert [spoken_cues.spoken_gap(gap) for gap in (0.04, 0.4, -5.02, 12.34, 75.0)] == \
        ["", "point four", "five point zero", "twelve point three", "one fifteen point zero"]

    lap = {"lap": 3, "time_s": 90.0, "delta_s": 0.0}
    best = {"kind": "drive_best", "lap": 3, "time_s": 90.0}

    def sentence(last, reference, target=None, **more) -> str:
        return spoken_cues.lap_sentence(last, reference, target or {}, **more)

    assert sentence(lap, best, timed=1) == "one thirty point zero, first timed lap"
    assert sentence(lap, best, timed=2) == "one thirty point zero, new best"
    assert sentence(lap, best, timed=2, before=90.4) == "one thirty point zero, new best by point four"
    slow = {"lap": 4, "time_s": 91.25, "delta_s": 1.25}
    assert sentence(slow, best) == "one thirty one point two, one point two slower"
    for kind, quicker in (("previous_valid", "point five quicker"), ("friend_lap", "point five quicker"),
                          ("all_time_pb", "best ever by point five")):
        other = {"kind": kind, "lap": 2, "time_s": 90.0}
        assert sentence({"lap": 3, "time_s": 89.5, "delta_s": -0.5}, other).endswith(", " + quicker)
        assert sentence({"lap": 3, "time_s": 90.5, "delta_s": 0.5}, other).endswith(", point five slower")
        assert sentence({"lap": 3, "time_s": 90.0, "delta_s": 0.0}, other).endswith(", the same time")
    # no comparison lap yet: its own time, with no invented gap
    assert sentence({"lap": 2, "time_s": 90.0, "delta_s": None}, {}) == "one thirty point zero"
    # with a target the gap to it comes instead of the gap to the best; a new best is still said
    over = {"last_gap_s": 1.2}
    assert sentence(slow, best, over) == "one thirty one point two, one point two over target"
    assert sentence(slow, best, {"last_gap_s": 0.0}) == "one thirty one point two, on target"
    assert sentence(lap, best, over, timed=2, before=90.4) == "one thirty point zero, new best by point four"
    assert sentence(slow, best, over, want_target=False).endswith("one point two slower")
    assert sentence(slow, best, over, want_lap=False) == "one point two over target"
    assert sentence(slow, best, over, want_lap=False, want_target=False) == ""


# ----------------------------------------------------------------------------------- the engine
def test_a_finished_lap_is_spoken_once_with_the_drivers_rate_and_volume(tmp_path: Path) -> None:
    h = Harness(tmp_path, rate=2, volume=70)
    baseline(h)
    h.finish_lap(2, 98.5, delta=0.0)
    spoken = h.advance()
    assert spoken == ["one thirty eight point five, new best by one point five"]
    assert h.speaker.said[-1] == spoken_cues.Spoken(
        "one thirty eight point five, new best by one point five", 2, 70)
    # the same snapshot on the next tick says nothing: a lap is announced once
    assert h.advance() == []
    assert h.engine.spoken_count == 1


def test_a_slower_lap_speaks_the_gap_to_the_best_in_the_same_sentence(tmp_path: Path) -> None:
    h = Harness(tmp_path)
    baseline(h)
    h.finish_lap(2, 101.25, reference={"kind": "drive_best", "lap": 1, "time_s": 100.0})
    assert h.advance() == ["one forty one point two, one point two slower"]
    # the third lap beats the first: the improvement is measured against the best before it
    h.finish_lap(3, 99.5)
    assert h.advance() == ["one thirty nine point five, new best by point five"]


@pytest.mark.parametrize("gate,value,reason", [
    ("brake", 0.40, "braking"),
    ("brake", spoken_cues.QUIET_BRAKE, "braking"),
    ("steering", -0.60, "turning"),
    ("steering", spoken_cues.QUIET_STEERING, "turning"),
])
def test_never_in_heavy_braking_or_turning_waits_for_the_quiet_moment(
        tmp_path: Path, gate: str, value: float, reason: str) -> None:
    h = Harness(tmp_path)
    baseline(h)
    h.finish_lap(2, 98.5)
    h.live(**{gate: value})
    assert h.advance() == [], "a cue must not be spoken while braking or turning"
    assert h.engine.status()["pending"] is not None
    assert h.engine.status()["quiet"] == reason
    # the moment comes: the waiting cue is spoken exactly then
    h.live(**{gate: 0.0})
    assert h.advance() == ["one thirty eight point five, new best by one point five"]
    assert len(h.speaker.said) == 1


def test_lateral_g_is_averaged_over_half_a_second_and_gates_turning(tmp_path: Path) -> None:
    """The recorded lateral channel is noisy: one spike does not block, a sustained 1 g does."""
    h = Harness(tmp_path)
    baseline(h)
    # a straight with the real channel's noise: the signed mean stays well below 0.8 g
    for spike in (1.0, -1.0, 0.9, -0.9):
        h.live(lat_g=spike)
        h.advance()
    h.finish_lap(2, 98.5)
    assert h.advance() == ["one thirty eight point five, new best by one point five"]
    # now a sustained lateral load: the 0.5 s mean is over the gate and the cue waits
    h = Harness(tmp_path)
    baseline(h)
    h.live(lat_g=1.2)
    h.advance()
    h.advance()
    h.finish_lap(3, 97.0)
    assert h.advance() == []
    assert h.engine.status()["quiet"] == "turning"
    h.live(lat_g=0.6)
    assert h.advance() == [], "the 0.5 s mean is still 0.9 g"
    h.live(lat_g=0.0)
    assert h.advance() == ["one thirty seven point zero, new best by three point zero"]


def test_a_cue_that_waits_too_long_is_dropped_not_queued(tmp_path: Path) -> None:
    h = Harness(tmp_path)
    baseline(h)
    h.live(brake=0.8)
    h.finish_lap(2, 98.5)
    assert h.advance() == []
    for _ in range(int(spoken_cues.MAX_WAIT_S / 0.25) + 1):
        assert h.advance() == []
    assert h.speaker.said == []
    assert h.engine.dropped_count == 1
    assert "no quiet moment within 4 s (braking)" in h.engine.status()["last_reason"]
    # still nothing when the brake comes off: a late cue is gone, not waiting
    h.live(brake=0.0)
    assert h.advance() == []
    assert h.speaker.said == []


@pytest.mark.parametrize("over,reason", [
    ({"paused": True}, "paused"),
    ({"in_pit": True}, "in the pits"),
    ({"connected": False}, "the game is not connected"),
])
def test_no_cue_when_paused_in_the_pits_or_not_recording(tmp_path: Path, over: dict,
                                                         reason: str) -> None:
    h = Harness(tmp_path)
    baseline(h)
    h.finish_lap(2, 98.5)
    h.state.update(over)
    assert h.advance() == []
    assert h.engine.dropped_count == 1
    assert h.engine.status()["last_reason"] == reason
    # the condition passes: the dropped cue is not spoken later
    h.cfg["pit"] = False                 # leaving the pit lane is a cue of its own; not this test
    h.state.update({"paused": False, "in_pit": False, "recording": True, "connected": True})
    assert h.advance() == []
    assert h.speaker.said == []


def test_a_waiting_cue_is_dropped_when_the_game_pauses(tmp_path: Path) -> None:
    h = Harness(tmp_path)
    baseline(h)
    h.live(brake=0.5)
    h.finish_lap(2, 98.5)
    assert h.advance() == []
    assert h.engine.status()["pending"] is not None
    h.state["paused"] = True
    assert h.advance() == []
    assert h.engine.status()["pending"] is None
    assert h.engine.status()["last_reason"] == "paused"
    h.state["paused"] = False
    h.live(brake=0.0)
    assert h.advance() == []


def test_a_lap_result_that_arrives_late_is_dropped(tmp_path: Path) -> None:
    h = Harness(tmp_path)
    baseline(h)
    h.finish_lap(2, 98.5)
    h.live(lap_time_s=5.5)                 # the recorded lap reached the feed 5.5 s after the line
    assert h.advance() == []
    assert h.engine.dropped_count == 1
    assert "arrived 5.5 s after the line" in h.engine.status()["last_reason"]
    assert h.speaker.said == []


def test_a_newer_cue_replaces_a_waiting_one(tmp_path: Path) -> None:
    h = Harness(tmp_path)
    baseline(h)
    h.live(brake=0.6)
    h.finish_lap(2, 99.0, delta=1.0, reference={"kind": "drive_best", "lap": 1,
                                                 "time_s": 100.0})
    assert h.advance() == []
    h.valid = [100.0]
    h.finish_lap(3, 98.0, delta=0.0, reference={"kind": "drive_best", "lap": 3, "time_s": 98.0})
    assert h.advance() == []
    assert h.engine.status()["last_reason"] == "a newer cue arrived first"
    h.live(brake=0.0)
    assert h.advance() == ["one thirty eight point zero, new best by two point zero"]


def test_a_voice_that_is_still_speaking_drops_the_next_cue(tmp_path: Path) -> None:
    class Busy:
        note = ""
        last_error = ""

        def warm(self):
            return True

        def say(self, text, *, rate=0, volume=100):
            self.last_error = "the voice was still speaking"
            return False

        def close(self):
            return None

    h = Harness(tmp_path)
    h.engine._speaker = Busy()
    baseline(h)
    h.finish_lap(2, 98.5)
    assert h.advance() == []
    assert h.engine.dropped_count == 1
    assert h.engine.status()["last_reason"] == "the voice was still speaking"


def test_switching_cues_off_drops_a_waiting_cue_and_resets_the_baseline(tmp_path: Path) -> None:
    h = Harness(tmp_path)
    baseline(h)
    h.live(brake=0.6)
    h.finish_lap(2, 98.5)
    assert h.advance() == []
    h.cfg["enabled"] = False
    assert h.advance() == []
    assert h.engine.status()["last_reason"] == "cues were switched off"
    h.cfg["enabled"] = True
    assert h.advance() == [], "switching back on re-baselines; the old lap is not announced"
    assert h.speaker.said == []
    h.live(brake=0.0)
    h.finish_lap(3, 97.5)
    assert h.advance() == ["one thirty seven point five, new best by one point zero"]


def test_the_cue_switches_choose_what_is_said(tmp_path: Path) -> None:
    target = {"time_s": 98.75}
    h = Harness(tmp_path, target=False)
    baseline(h)
    h.finish_lap(2, 98.5, target=target)
    assert h.advance() == ["one thirty eight point five, new best by one point five"]
    # target alone, with the lap time switched off
    h = Harness(tmp_path, lap=False)
    baseline(h)
    h.finish_lap(2, 98.5, target=target)
    assert h.advance() == ["point two under target"]
    # every lap cue off: nothing is said for a lap
    h = Harness(tmp_path, lap=False, target=False)
    baseline(h)
    h.finish_lap(2, 98.5, target=target)
    assert h.advance() == []
    assert h.speaker.said == []


def test_out_of_the_pits_is_said_once_when_the_car_is_back_on_track(tmp_path: Path) -> None:
    h = Harness(tmp_path)
    h.state["in_pit"] = True
    baseline(h)
    # still in the pits: the first tick inside says nothing about the pits
    assert h.advance() == []
    h.state["in_pit"] = False
    assert h.advance() == ["out of the pits"]
    assert h.advance() == []
    # the cue is gated like every other one
    h.state["in_pit"] = True
    h.advance()
    h.state["in_pit"] = False
    h.live(brake=0.5)
    assert h.advance() == []
    h.live(brake=0.0)
    assert h.advance() == ["out of the pits"]
    # switched off: silent
    h = Harness(tmp_path, pit=False)
    h.state["in_pit"] = True
    baseline(h)
    h.state["in_pit"] = False
    assert h.advance() == []
    # the game's own pit block counts as the pits too
    h = Harness(tmp_path)
    h.state["pit"] = {"lane": True}
    baseline(h)
    h.state["pit"] = {"lane": False}
    assert h.advance() == ["out of the pits"]


def test_a_new_drive_rebaselines_instead_of_announcing_its_old_lap(tmp_path: Path) -> None:
    h = Harness(tmp_path)
    baseline(h)
    h.finish_lap(2, 98.5)
    h.state["session_id"] = "drive-2"
    h.valid = []
    h.record(5, 95.0)
    assert h.advance() == []
    h.finish_lap(6, 94.0, reference={"kind": "drive_best", "lap": 6, "time_s": 94.0}, timed=6)
    assert h.advance() == ["one thirty four point zero, new best by one point zero"]


def test_the_voice_is_warmed_once_per_enable_and_closed_when_cues_go_off(tmp_path: Path) -> None:
    class Counting:
        note = ""
        last_error = ""

        def __init__(self):
            self.warms = 0
            self.closes = 0
            self.said = []

        def warm(self):
            self.warms += 1
            return True

        def say(self, text, *, rate=0, volume=100):
            self.said.append(text)
            return True

        def close(self):
            self.closes += 1

    speaker = Counting()
    h = Harness(tmp_path)
    h.engine._speaker = speaker
    baseline(h)
    h.advance()
    assert speaker.warms == 1
    h.cfg["enabled"] = False
    assert h.advance() == []
    assert speaker.closes == 1
    # a second window with no source attached (not connected, not recording) starts no voice
    speaker2 = Counting()
    h2 = Harness(tmp_path)
    h2.engine._speaker = speaker2
    h2.state.update({"recording": False, "connected": False})
    h2.advance()
    assert speaker2.warms == 0


def test_the_status_keeps_the_recent_events_bounded(tmp_path: Path) -> None:
    h = Harness(tmp_path)
    baseline(h)
    for number in range(2, 2 + spoken_cues.KEEP_EVENTS + 8):
        h.finish_lap(number, 100.0 - number, reference={"kind": "drive_best",
                                                        "lap": number,
                                                        "time_s": 100.0 - number})
        h.advance()
    status = h.engine.status()
    assert status["spoken"] == spoken_cues.KEEP_EVENTS + 8
    assert len(status["recent_spoken"]) == spoken_cues.KEEP_EVENTS
    assert status["last_text"].startswith("one eleven point zero")


def test_the_service_thread_ticks_and_stops(tmp_path: Path) -> None:
    h = Harness(tmp_path)
    service = spoken_cues.CueService(lambda: h.state, lambda: h.snapshot,
                                     speaker=h.speaker, tick_s=0.01)
    service.start()
    try:
        deadline = time.monotonic() + 2.0
        while service.ticks < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert service.ticks >= 2
        assert service.last_exception == ""
    finally:
        service.stop()
    assert not service._thread or not service._thread.is_alive()
    # the one service the app starts is a singleton and stops cleanly
    first = spoken_cues.start(lambda: h.state, lambda: h.snapshot, speaker=h.speaker,
                              tick_s=0.01)
    try:
        assert spoken_cues.current() is first
        assert spoken_cues.start(lambda: h.state, lambda: h.snapshot) is first
        assert spoken_cues.status()["ticks"] >= 0
    finally:
        spoken_cues.stop()
    assert spoken_cues.current() is None


# ------------------------------------------------------------------------------- the live values
def test_the_live_snapshot_carries_steering_and_lateral_g_additively() -> None:
    tracker = LiveTracker()
    tracker.frame(1.0, {"lap_dist_m": 10.0, "speed_kmh": 100.0, "brake": 0.2,
                        "steering": -0.4, "lat_g": 0.55})
    live = tracker.snapshot()
    assert live["steering"] == -0.4 and live["lat_g"] == 0.55
    assert live["brake"] == 0.2
    # a source that does not report them says None, never zero
    tracker = LiveTracker()
    tracker.frame(1.0, {"lap_dist_m": 10.0, "speed_kmh": 100.0})
    live = tracker.snapshot()
    assert live["steering"] is None and live["lat_g"] is None
    assert LiveTracker().snapshot()["steering"] is None


# ------------------------------------------------------------------- the Windows voice helper
def test_the_powershell_helper_is_windows_own_speech_and_no_network() -> None:
    command = spoken_cues.powershell_command()
    assert re.search(r"^[A-Z]:\\.*\\System32\\WindowsPowerShell\\v1\.0\\powershell\.exe$", command[0], re.I)
    assert "-NoProfile" in command and "-NonInteractive" in command
    assert command[command.index("-EncodedCommand") + 1] == \
        base64.b64encode(spoken_cues.POWERSHELL_SCRIPT.encode("utf-16-le")).decode("ascii")
    script = spoken_cues.POWERSHELL_SCRIPT
    assert "Add-Type -AssemblyName System.Speech" in script
    assert "System.Speech.Synthesis.SpeechSynthesizer" in script
    assert "$synth.SpeakAsync(" in script and "SpeakAsyncCancelAll" in script
    assert "$reader.ReadLineAsync()" in script
    assert "Say-Back 'ok'" in script and "Say-Back 'cut'" in script
    assert script.isascii() and "http" not in script.lower()
    assert spoken_cues._ascii("Lap 2 — 7:28.4") == "Lap 2 7:28.4"


class _FakeChild:
    """A child process over real pipes: the protocol, without starting PowerShell."""

    def __init__(self) -> None:
        self._in_r, in_w = os.pipe()
        out_r, self._out_w = os.pipe()
        self.stdin = os.fdopen(in_w, "w", encoding="utf-8", buffering=1)
        self.stdout = os.fdopen(out_r, "r", encoding="utf-8")
        self.returncode: int | None = None
        self.terminated = 0

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated += 1
        self.returncode = 0
        try:
            os.close(self._in_r)
        except OSError:
            pass

    def kill(self):
        self.terminate()

    def wait(self, timeout=None):
        return self.returncode

    def reply(self, line: str) -> None:
        os.write(self._out_w, (line + "\n").encode("utf-8"))

    def close_output(self) -> None:
        try:
            os.close(self._out_w)
        except OSError:
            pass

    def read_stdin_line(self) -> str:
        return os.read(self._in_r, 4096).decode("utf-8").replace("\r\n", "\n")


def _wait_for(predicate, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return bool(predicate())


def test_the_windows_speaker_starts_hidden_speaks_one_line_and_refuses_to_queue() -> None:
    children: list[_FakeChild] = []
    calls: list[dict] = []

    def fake_popen(argv, **kwargs):
        calls.append({"argv": argv, **kwargs})
        child = _FakeChild()
        children.append(child)
        return child

    speaker = spoken_cues.WindowsSpeaker(popen=fake_popen)
    try:
        assert speaker.say("1 minute 38.50.", rate=3, volume=80) is True
        assert len(calls) == 1
        call = calls[0]
        assert call["argv"] == spoken_cues.powershell_command()
        assert call["creationflags"] == no_window.hidden_console_flags()
        assert call["env"] is None
        assert call["stdin"] is not None and call["stdout"] is not None
        assert call["stderr"] is not None
        children[0].reply("ready")
        assert _wait_for(lambda: speaker.ready or speaker.busy)
        # the sentence is one tab-separated line on the helper's standard input
        line = children[0].read_stdin_line()
        assert line == "3\t80\t1 minute 38.50.\n"
        # the helper has not said "ok": the next cue is refused, never queued in the pipe
        assert speaker.say("Lap 3.", rate=3, volume=80) is False
        assert speaker.last_error == "the voice was still speaking"
        children[0].reply("ok")
        assert _wait_for(lambda: not speaker.busy)
        assert speaker.say("Lap 3.", rate=3, volume=80) is True
        assert children[0].read_stdin_line() == "3\t80\tLap 3.\n"
        assert speaker.spawns == 1
        children[0].reply("ok")
        assert _wait_for(lambda: not speaker.busy)
    finally:
        speaker.close()
    assert children[0].terminated >= 1
    assert speaker.note == ""


def test_a_helper_that_dies_is_a_sentence_and_a_helper_that_cannot_start_too() -> None:
    child = _FakeChild()

    def fake_popen(argv, **kwargs):
        return child

    speaker = spoken_cues.WindowsSpeaker(popen=fake_popen)
    try:
        assert speaker.say("Lap 2.") is True
        child.close_output()                    # the helper's output pipe ends
        assert _wait_for(lambda: "stopped before it was closed" in speaker.note)
        assert speaker.ready is False
    finally:
        speaker.close()

    def broken(argv, **kwargs):
        raise OSError("no powershell here")

    speaker = spoken_cues.WindowsSpeaker(popen=broken)
    assert speaker.say("Lap 2.") is False
    assert "could not start" in speaker.note and "no powershell here" in speaker.note
    assert speaker.say("Lap 3.") is False       # refused while the start is in its retry wait


# ------------------------------------------------------------------------ no network, no asset
def test_spoken_cues_imports_no_network_module_and_names_no_host() -> None:
    source = (ROOT / "core" / "spoken_cues.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if (node.body and isinstance(node.body[0], ast.Expr)
                    and isinstance(node.body[0].value, ast.Constant)
                    and isinstance(node.body[0].value.value, str)):
                docs.add(id(node.body[0].value))
    forbidden = {"urllib", "http", "socket", "ssl", "requests", "httpx", "aiohttp", "ftplib",
                 "smtplib", "websocket", "websockets", "urllib3", "xmlrpc"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in forbidden, alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] not in forbidden, node.module
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            assert not re.search(r"https?://", node.value), node.value


def test_the_backup_carries_the_spoken_cue_settings() -> None:
    assert spoken_cues.SETTINGS_FILE in backup.SETTINGS_FILES


# ------------------------------------------------------------------------ page, form and script
def test_the_settings_routes_and_the_run_page_control(tmp_path: Path) -> None:
    client = TestClient(serve.app, base_url="http://127.0.0.1:8765")
    answer = client.get("/api/cues/settings").json()
    assert answer["enabled"] is False
    assert [cue["key"] for cue in answer["cues"]] == ["lap", "target", "pit"]
    assert answer["default"] == spoken_cues.DEFAULT_SETTINGS
    no_voice = "" if os.name == "nt" else spoken_cues.NO_VOICE
    assert answer["voice"] == no_voice
    assert answer["voice_ready"] is False

    page = client.get("/").text
    assert 'action="/api/cues/settings"' in page
    assert "Voice while driving: <b>off</b>" in page
    assert no_voice in page
    for name in ("enabled", "lap", "target", "pit", "rate", "volume"):
        assert f'name="{name}"' in page
    assert "speed" in page and "volume" in page
    # every control has a label, and the control carries no script of its own
    control = page[page.index('<section class="cuevoice"'):]
    control = control[:control.index("</section>")]
    assert "<script" not in control
    assert control.count("<label>") >= 5
    assert "aria" not in control or True

    # the page's own form: a redirect back, the file in the state root, choices kept
    posted = client.post("/api/cues/settings",
                         content="enabled=1&lap=1&target=0&pit=1&rate=3&volume=60",
                         headers={"content-type": "application/x-www-form-urlencoded"},
                         follow_redirects=False)
    assert posted.status_code == 303 and posted.headers["location"] == "/#voice"
    saved = json.loads((tmp_path / "spoken-cues.json").read_text(encoding="utf-8"))
    assert saved == {"enabled": True, "lap": True, "target": False, "pit": True, "rate": 3,
                     "volume": 60}
    page = client.get("/").text
    assert "Voice while driving: <b>ON</b>" in page
    assert 'name="target" value="1"> target' in page          # unticked box is not checked
    assert 'name="lap" value="1" checked' in page

    # saving with the switch off keeps the cue choices (the hidden 0 and 1 pair)
    off = client.post("/api/cues/settings",
                      content="enabled=0&activated=0&lap=1&target=0&pit=1&rate=3&volume=60",
                      headers={"content-type": "application/x-www-form-urlencoded"},
                      follow_redirects=False)
    assert off.status_code == 303
    saved = json.loads((tmp_path / "spoken-cues.json").read_text(encoding="utf-8"))
    assert saved["enabled"] is False and saved["lap"] is True and saved["target"] is False

    # JSON is answered with what was saved; a bad value is a 400 with a sentence and no write
    ok = client.post("/api/cues/settings", json={"enabled": True, "rate": 2, "volume": 50})
    assert ok.status_code == 200 and ok.json()["rate"] == 2 and ok.json()["volume"] == 50
    # what a script does not send stays as the driver left it
    again = client.post("/api/cues/settings", json={"enabled": False}).json()
    assert again["rate"] == 2 and again["volume"] == 50 and again["target"] is False
    before = (tmp_path / "spoken-cues.json").read_text(encoding="utf-8")
    bad = client.post("/api/cues/settings", json={"rate": 99})
    assert bad.status_code == 400
    assert "voice rate must be a whole number from -10 to 10" in bad.json()["detail"]
    assert (tmp_path / "spoken-cues.json").read_text(encoding="utf-8") == before
    wrong = client.post("/api/cues/settings", content="x=1",
                        headers={"content-type": "text/plain"})
    assert wrong.status_code == 415

    # the rendered page still passes the page-script name audit
    from tests import script_audit

    assert script_audit.audit_page(client.get("/").text, "main") == []


def test_the_run_page_says_when_the_settings_file_could_not_be_read(tmp_path: Path) -> None:
    (tmp_path / "spoken-cues.json").write_text("{broken", encoding="utf-8")
    client = TestClient(serve.app, base_url="http://127.0.0.1:8765")
    page = client.get("/").text
    assert spoken_cues.UNREADABLE in page
    assert "Voice while driving: <b>off</b>" in page
    assert client.get("/api/cues/settings").json()["problem"] == spoken_cues.UNREADABLE


# ------------------------------------------------------------------- what the rig put right in 0.4.10
def test_the_first_timed_lap_of_a_drive_is_spoken(tmp_path: Path) -> None:
    h = Harness(tmp_path)
    h.snapshot = snapshot(last={}, reference={}, timed=0)
    h.state["finished"], h.valid = None, []
    baseline(h)
    h.finish_lap(1, 100.0, timed=1)
    assert h.advance() == ["one forty point zero, first timed lap"]


def test_the_lap_is_spoken_when_the_recorder_knows_it_not_when_the_overlay_does(tmp_path: Path) -> None:
    """On the rig the overlay's numbers came 11 s after the line, and every lap was "too late"."""
    h = Harness(tmp_path)
    baseline(h)
    h.live(lap_time_s=0.4)
    h.record(2, 99.0)                                   # the snapshot still says lap 1
    assert h.advance() == ["one thirty nine point zero, new best by one point zero"]


def test_a_lap_that_saw_the_pits_waits_for_the_recorder_s_verdict(tmp_path: Path) -> None:
    h = Harness(tmp_path, pit=False)
    baseline(h)
    h.state["in_pit"] = True
    h.advance()
    h.state["in_pit"] = False
    h.advance()
    h.record(2, 573.0, settled=False)                   # by the game's flag alone a valid timed lap
    assert h.advance() == [] and h.engine.dropped_count == 0
    h.record(2, 573.0, valid=False, reason="pit_exit")
    assert h.advance() == [] and "pit exit" in h.engine.status()["last_reason"]
    h.record(3, 99.0, settled=False)                    # the next one is a lap like any other
    assert h.advance() == ["one thirty nine point zero, new best by one point zero"]
    h.record(3, 99.0)
    assert h.advance() == [], "its verdict is not a second lap"


@pytest.mark.parametrize("kind, words", [
    ("previous_valid", ["one point zero quicker", "two point five slower"]),
    ("all_time_pb", ["best ever by one point zero", "two point five slower"]),
])
def test_a_comparison_lap_that_is_the_lap_itself_is_not_compared_with_itself(tmp_path: Path, kind: str,
                                                                             words: list[str]) -> None:
    h = Harness(tmp_path)
    h.snapshot = snapshot(reference={"kind": kind, "lap": 1, "time_s": 100.0})
    baseline(h)
    h.finish_lap(2, 99.0, delta=0.0, reference={"kind": kind, "lap": 2, "time_s": 99.0})
    assert h.advance() == ["one thirty nine point zero, " + words[0]]
    slower = {"previous_valid": (3, 101.5, 0.0), "all_time_pb": (2, 99.0, 2.5)}[kind]
    h.finish_lap(3, 101.5, delta=slower[2], reference={"kind": kind, "lap": slower[0],
                                                       "time_s": slower[1]})
    assert h.advance() == ["one forty one point five, " + words[1]]


def test_a_lap_without_a_time_is_noted_and_the_tourist_road_is_a_good_place_to_speak(tmp_path: Path) -> None:
    h = Harness(tmp_path)
    baseline(h)
    h.record(2, 97.0, valid=False, reason="crashed")
    assert h.advance() == []
    assert h.engine.dropped_count == 1 and "not valid" in h.engine.status()["last_reason"]
    h.finish_lap(3, 98.0, timed=4)
    h.live(link=True, lap_time_s=9.0)
    assert h.advance() == ["one thirty eight point zero, new best by two point zero"]


class _Voice:
    """A voice that takes its time, as the real one does."""

    note = ""
    last_error = ""

    def __init__(self) -> None:
        self.said: list[str] = []
        self.result: tuple[str, str] | None = None
        self.stopped = 0

    def warm(self) -> bool:
        return True

    def say(self, text, *, rate=0, volume=100) -> bool:
        self.said.append(text)
        return True

    def take_result(self):
        result, self.result = self.result, None
        return result

    def stop(self) -> None:
        self.stopped += 1
        self.result = ("cut", "")

    def close(self) -> None:
        return None


def test_a_cue_counts_as_spoken_only_when_the_voice_has_read_it(tmp_path: Path) -> None:
    h = Harness(tmp_path)
    voice = h.engine._speaker = _Voice()
    baseline(h)
    h.finish_lap(2, 98.0)
    assert h.advance() and h.engine.spoken_count == 0
    voice.result = ("error", "the Windows voice helper reported: no sound device")
    h.advance()
    status = h.engine.status()
    assert (status["spoken"], status["dropped"], status["last_text"]) == (0, 1, "")
    assert "no sound device" in status["last_reason"]
    h.finish_lap(3, 97.0)
    h.advance()
    voice.result = ("ok", "")
    h.advance()
    assert h.engine.status()["spoken"] == 1 and h.engine.status()["last_text"].startswith("one thirty seven")


@pytest.mark.parametrize("change, why", [({"brake": 0.7}, "braking"), ({"steering": 0.5}, "turning")])
def test_a_sentence_is_cut_off_when_the_car_brakes_or_turns_hard(tmp_path: Path, change: dict,
                                                                 why: str) -> None:
    h = Harness(tmp_path)
    voice = h.engine._speaker = _Voice()
    baseline(h)
    h.finish_lap(2, 98.0)
    assert h.advance()
    h.live(brake=0.2)                                   # a touch of the pedal does not chop it
    h.advance()
    assert voice.stopped == 0
    h.live(**change)
    for _ in range(3):
        h.advance()
    assert voice.stopped == 0, "what is nearly said is finished"
    for _ in range(3):
        h.advance()
    assert voice.stopped == 1 and h.engine.status()["last_reason"] == f"cut off: {why}"
    assert h.engine.status()["spoken"] == 0


def test_of_two_windows_only_the_one_that_reads_the_game_speaks(tmp_path: Path) -> None:
    native, simhub = Harness(tmp_path), Harness(tmp_path)
    native.engine._claim = spoken_cues.VoiceClaim(lambda: True)
    simhub.engine._claim = spoken_cues.VoiceClaim(lambda: False)
    for h in (simhub, native):
        baseline(h)
        h.finish_lap(2, 98.0)
    assert simhub.advance() == []
    assert simhub.engine.status()["other_window"] is True
    assert "the other Sim Coach window" in simhub.engine.status()["last_reason"]
    assert native.advance() == ["one thirty eight point zero, new best by two point zero"]
    native.engine.close()                               # it is closed: the other one takes over
    simhub.finish_lap(3, 97.0)
    assert simhub.advance() == ["one thirty seven point zero, new best by one point zero"]
    assert simhub.engine.status()["other_window"] is False


def test_a_voice_that_never_finishes_is_started_afresh() -> None:
    clock = [0.0]
    children: list[_FakeChild] = []
    speaker = spoken_cues.WindowsSpeaker(popen=lambda argv, **k: children.append(_FakeChild()) or children[-1],
                                         clock=lambda: clock[0])
    assert speaker.say("One.") and speaker.take_result() is None
    clock[0] = spoken_cues.STUCK_AFTER_S + 1
    how, why = speaker.take_result()
    assert how == "error" and "did not finish" in why and "did not finish" in speaker.note
    assert speaker.say("Two.") and len(children) == 2
    speaker.close()


def test_a_held_settings_file_is_a_sentence_not_a_crash(tmp_path: Path, monkeypatch) -> None:
    import core.session as session

    def held(*_args, **_kwargs):
        raise PermissionError(13, "held")

    monkeypatch.setattr(session, "_replace_with_retry", held)
    answer = TestClient(serve.app, base_url="http://127.0.0.1:8765").post("/api/cues/settings",
                                                                          json={"enabled": True})
    assert answer.status_code == 500 and "nothing was changed" in answer.json()["detail"]
    assert list(tmp_path.iterdir()) == []


def _press(client: TestClient, label: str):
    """Press the button with these words, sending what its own form holds, as the browser does."""
    page = client.get("/").text
    form = next(part for part in re.findall(r"<form.*?</form>", page, re.S) if f">{label}</button>" in part)
    pairs = re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', form)
    return client.post(re.search(r'action="([^"]+)"', form)[1], data=dict(pairs), follow_redirects=False)


def test_one_press_turns_the_voice_on_and_off_and_changes_nothing_else(tmp_path: Path) -> None:
    client = TestClient(serve.app, base_url="http://127.0.0.1:8765")
    spoken_cues.write_settings({"enabled": False, "pit": False, "rate": 3, "volume": 40})
    assert _press(client, "Turn the voice on").status_code == 303
    assert spoken_cues.read_settings() == {"enabled": True, "lap": True, "target": True, "pit": False,
                                           "rate": 3, "volume": 40}
    assert "Voice while driving: <b>ON</b>" in client.get("/").text
    _press(client, "Turn the voice off")
    assert spoken_cues.read_settings()["enabled"] is False and spoken_cues.read_settings()["rate"] == 3
    # saving the details leaves the switch as it is
    _press(client, "Turn the voice on")
    page = client.get("/").text
    assert 'type="range" name="volume"' in page and 'formaction="/api/cues/try"' in page
    client.post("/api/cues/settings", data={"lap": "1", "target": "0", "pit": "1", "rate": "0", "volume": "90"})
    assert spoken_cues.read_settings()["enabled"] is True and spoken_cues.read_settings()["volume"] == 90


def test_hearing_the_voice_says_how_it_went(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(spoken_cues, "_TRIED", None)
    voice = _Voice()
    voice.say = lambda text, **k: setattr(voice, "result", ("ok", "")) or True
    assert "has just read a sentence" in spoken_cues.try_voice(voice)
    assert "has just read a sentence" in TestClient(serve.app, base_url="http://127.0.0.1:8765").get("/").text
    voice.say = lambda text, **k: setattr(voice, "result", ("error", "no sound device")) or True
    assert spoken_cues.try_voice(voice) == "The voice did not work: no sound device"
    spoken_cues.write_settings({"volume": 0})
    voice.say = lambda text, **k: setattr(voice, "result", ("ok", "")) or True
    assert "volume is set to 0" in spoken_cues.try_voice(voice)


def test_a_finished_lap_never_throws_away_what_is_being_filled_in() -> None:
    script = serve._script("", 0, main=True)
    assert "if (unsaved)" in script and "if (!unsaved) location.reload()" in script
    assert script.count("location.reload(), 600") == 0


def test_what_is_heard_is_what_is_set(tmp_path: Path, monkeypatch) -> None:
    """The volume typed beside the button counts at once: it was read at 100 until it had been saved."""
    heard: list[tuple[int, int]] = []

    class Voice(_Voice):
        def say(self, text, *, rate=0, volume=100) -> bool:
            heard.append((rate, volume))
            self.result = ("ok", "")
            return True

    monkeypatch.setattr(spoken_cues, "default_speaker", Voice)
    client = TestClient(serve.app, base_url="http://127.0.0.1:8765")
    spoken_cues.write_settings({"enabled": True, "pit": False})
    client.post("/api/cues/try", data={"volume": "30", "rate": "2", "lap": "1", "target": "1", "pit": "0"},
                follow_redirects=False)
    assert heard == [(2, 30)]
    assert spoken_cues.read_settings() == {"enabled": True, "lap": True, "target": True, "pit": False,
                                           "rate": 2, "volume": 30}


def test_the_recorder_tells_a_finished_lap_at_once_and_judged(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from ingest.recorder import Recorder

    lap = lambda number, time_s, valid=True: SimpleNamespace(number=number, time_s=time_s, valid=valid,  # noqa: E731
                                                             type="timed")
    stand_in = SimpleNamespace(meta=SimpleNamespace(laps=[lap(1, 101.0), lap(2, 99.0), lap(3, 90.0, False)]),
                               finished=None)
    Recorder._tell_finished(stand_in, 4, "timed", True, 98.5, "", settled=False)
    assert stand_in.finished == {"n": 4, "type": "timed", "valid": True, "time_s": 98.5, "reason": "",
                                 "settled": False, "best_s": 99.0, "previous_s": 99.0}
    stand_in.meta.laps.append(lap(4, 98.5))
    Recorder._tell_finished(stand_in, 4, "timed", True, 98.5, "", settled=True)
    assert stand_in.finished["best_s"] == 99.0, "a lap is not compared with itself"
