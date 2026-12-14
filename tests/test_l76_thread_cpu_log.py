"""LOCAL FIX L76 (rig 2026-12-11): the per-thread CPU log is off unless its setting names a file.

LOCAL FIX L81 (rig 2026-12-11): the log counts the recorder's asks and exact cycles, and with
`SIMCOACH_WAIT_AB=1` alternates the recorder's short wait from one line to the next.
"""

from __future__ import annotations

import os
import threading
import time

import pytest

from core import serve
from ingest import service as service_mod


def _running() -> bool:
    return any(thread.name == "thread-cpu-log" for thread in threading.enumerate())


@pytest.mark.parametrize("value", [None, "", "   "])
def test_nothing_is_started_without_the_setting(monkeypatch, value):
    if value is None:
        monkeypatch.delenv(serve.THREAD_CPU_LOG_SETTING, raising=False)
    else:
        monkeypatch.setenv(serve.THREAD_CPU_LOG_SETTING, value)
    serve._start_thread_cpu_log()
    assert not _running()


@pytest.mark.skipif(os.name != "nt", reason="GetThreadTimes is Windows'")
def test_a_busy_thread_is_seen_to_use_cpu():
    def seconds() -> float:
        return sum(used for (_, name), used in serve._thread_cpu_seconds().items()
                   if name == threading.current_thread().name)

    before, until = seconds(), time.perf_counter() + 0.3
    while time.perf_counter() < until:
        sum(range(1000))
    assert seconds() - before > 0.05


@pytest.mark.skipif(os.name != "nt", reason="QueryThreadCycleTime is Windows'")
def test_the_cycles_of_a_busy_thread_grow():
    me = threading.get_native_id()
    before, until = serve._thread_cycles(me), time.perf_counter() + 0.2
    while time.perf_counter() < until:
        sum(range(1000))
    assert serve._thread_cycles(me) - before > 10_000_000     # 0.2 s busy is hundreds of millions


@pytest.mark.skipif(os.name != "nt", reason="OpenThread is Windows'")
def test_a_thread_that_cannot_be_asked_says_why():
    with pytest.raises(OSError):
        serve._thread_cycles(0)                       # no thread has the id 0


class _Recorder(threading.Thread):
    """Stands in for `RecorderService`: the same thread name, the two L81 attributes, a busy loop."""

    def __init__(self) -> None:
        super().__init__(daemon=True, name=serve.RECORDER_THREAD_NAME)
        self.asks_total = 0
        self.wait_on_event = True                         # the real default since L82
        self.done = threading.Event()

    def run(self) -> None:
        while not self.done.is_set():
            self.asks_total += 1
            time.sleep(0.001)


@pytest.mark.skipif(os.name != "nt", reason="the log is Windows'")
@pytest.mark.parametrize("alternate", [False, True])
def test_the_log_counts_asks_and_cycles_and_alternates_only_when_asked(monkeypatch, tmp_path,
                                                                        alternate):
    monkeypatch.setattr(serve, "THREAD_CPU_LOG_EVERY_S", 0.4)
    if alternate:
        monkeypatch.setenv(serve.WAIT_AB_SETTING, "1")
    else:
        monkeypatch.delenv(serve.WAIT_AB_SETTING, raising=False)
    recorder = _Recorder()
    monkeypatch.setattr(serve, "_service", recorder)
    monkeypatch.setattr(serve, "service_state", lambda: {"recording": False, "live": {}})
    recorder.start()
    log, stop = tmp_path / "cpu.log", threading.Event()
    writer = threading.Thread(target=serve._thread_cpu_log, args=(log, stop), daemon=True)
    try:
        writer.start()
        deadline = time.perf_counter() + 10.0
        while time.perf_counter() < deadline and (
                not log.exists() or len(log.read_text(encoding="utf-8").splitlines()) < 3):
            time.sleep(0.05)
    finally:
        stop.set()
        writer.join(5.0)
        recorder.done.set()
        recorder.join(5.0)
    lines = log.read_text(encoding="utf-8").splitlines()[:3]
    assert len(lines) == 3, lines
    assert not any("error=" in line or "LOOK FAILED" in line for line in lines), lines
    for line in lines:
        assert "asks_per_s=" in line and "recorder_Mcycles_per_s=" in line, line
        assert "recorder_cycles_per_ask=" in line and "recorder_charged_us_per_ask=" in line, line
        asks = int(line.split("asks_per_s=")[1].split(";")[0])
        assert 100 <= asks <= 1100, line                  # a 1 ms sleep loop: hundreds a second
    waits = [line.split("wait=")[1].split(",")[0] for line in lines]
    assert waits == (["event", "sleep", "event"] if alternate else ["event"] * 3), waits
    assert not writer.is_alive()


class _Quiet:
    """A source that is there and publishes nothing: the loop asks it and waits, over and over."""

    source_id = "quiet"

    def open(self, cfg) -> None: pass
    def close(self) -> None: pass
    def read(self) -> list: return []
    def channels(self) -> dict[str, bool]: return {}

    def status(self):
        from core.contract import SourceStatus

        return SourceStatus(connected=True, sample_hz_measured=60.0)


def test_a_real_recorder_counts_its_asks_and_waits_on_its_stop_event_by_default(tmp_path):
    """LOCAL FIX L82: on track `Event.wait` asked 64 times a second and `time.sleep` 277–299, for
    about twice the recorder's CPU and no fewer missed updates — the event is the default again."""
    recorder = service_mod.RecorderService(_Quiet(), tmp_path)
    assert recorder.wait_on_event is True and recorder.asks_total == 0
    assert recorder.name == serve.RECORDER_THREAD_NAME
    recorder.start()
    try:
        deadline = time.perf_counter() + 10.0
        while time.perf_counter() < deadline and recorder.asks_total < 3:
            time.sleep(0.02)
        assert recorder.asks_total >= 3
    finally:
        recorder.stop()
    assert recorder.wait_on_event is True                 # nothing but the opt-in A/B changes it
