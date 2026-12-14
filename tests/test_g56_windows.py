"""G56 — the two Windows rules, checked on Linux with a fake `kernel32` and a fake timer (rig 2026-12-05).

Neither rule can be *run* here, and this file does not pretend otherwise. What it can do is pin the
bookkeeping each rule depends on, which is where v0.3.25 actually failed:

* **the priority class.** `_go_idle()` asked for `PROCESS_MODE_BACKGROUND_BEGIN` and never read the
  class back, so a refused call looked exactly like a granted one and the rig's child ran at
  `NORMAL_PRIORITY_CLASS` (`0x20`) for a whole drive with nothing said. The fake below is a
  `kernel32` whose five calls (`GetCurrentProcess`, `GetPriorityClass`, `SetPriorityClass`,
  `GetCurrentThread`, `GetThreadPriority`, `SetThreadPriority`) return what a machine can return —
  including the rig's own `0x20`, and `ERROR_PROCESS_MODE_ALREADY_BACKGROUND`. It also *records*
  every call, so the test can assert that `argtypes`/`restype` were declared (the truncation class of
  bug: `GetCurrentProcess` is `(HANDLE)-1`, and a `c_int` restype makes it `0xFFFFFFFF`);
* **the ask rate.** A Windows `Event.wait` is rounded up to the system timer's quantum — 15.6 ms
  unless the process raised it — and the rig measured the loop asking **56** times a second against a
  60 Hz game. The fake timer here quantises a wait to a granularity and adds a per-ask cost, so the
  loop's rule (`_poll_period` + `asked_per_second`) is checked against the rig's number and against
  the number `timeBeginPeriod(1)` buys.

The one thing this file must never become is a claim that Windows works. The two tests that would
say so are `skipif(os.name != "nt")` and live in `tests/test_g56_freeze.py`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from core.contract import SessionMeta
from ingest import facts_worker
from ingest import service as service_mod
from ingest.facts_worker import _go_idle, priority_line, read_priority_report, write_priority_report
from ingest.recorder import Recorder
from ingest.service import RecorderService, asked_per_second, timer_granularity_s

#: The rig's own numbers, in the order it measured them.
RIG_CHILD_CLASS = 0x20               # NORMAL_PRIORITY_CLASS: what `GetPriorityClass` said
RIG_ASKS_PER_SECOND = 56.0           # `test_frame_cost.py:230` on Windows
WINDOWS_QUANTUM_S = 0.0156           # 64 Hz, the default system timer (1/64.0 s)
GAME_HZ = 60.0


# ------------------------------------------------------------------------------------------------
# A kernel32 that answers, records, and can refuse
# ------------------------------------------------------------------------------------------------

class FakeKernel32:
    """The six entry points `_go_idle` uses, with the answers a Windows machine can give.

    `class_` is what `GetPriorityClass` reports; `begin_ok`/`idle_ok`/`thread_ok` decide the three
    calls; `error` is what `get_last_error` says after a refusal. Every call is appended to `calls`
    together with its arguments, and every entry point remembers the `argtypes`/`restype` that were
    declared on it, so a test can prove they were declared at all.
    """

    def __init__(self, *, class_: int = RIG_CHILD_CLASS, begin_ok: bool = False,
                 idle_ok: bool = True, thread_ok: bool = True, error: int = 5,
                 background_bit_after_begin: bool = True,
                 class_after_begin: int | None = None, mode_takes: bool = True) -> None:
        self.class_ = int(class_)
        #: what `GetPriorityClass` reports once a granted begin has happened — `None` means "the idle
        #: class", and a value is how a **job object** forcing a class is simulated
        self.class_after_begin = class_after_begin
        #: is the process in background mode? The fake answers the END probe from this, so the probe is
        #: modelled as MSDN documents it rather than as this code hopes it behaves
        self.in_background = False
        #: does a granted BEGIN actually enter the mode? `False` is a job object or a policy that
        #: accepts the request and refuses the state — the only way the END probe can contradict it
        self.mode_takes = mode_takes
        self.begin_ok = begin_ok
        self.idle_ok = idle_ok
        self.thread_ok = thread_ok
        self.error = error
        self.background_bit_after_begin = background_bit_after_begin
        self.calls: list[tuple[str, tuple]] = []
        self.handle_seen: list[object] = []
        # plain functions, not bound methods: ctypes sets `argtypes`/`restype` as attributes on the
        # function object, and a bound method refuses them (`AttributeError`), which would make this
        # fake stricter than the real DLL rather than as strict
        self.GetCurrentProcess = lambda *args: self._get_current_process(*args)
        self.GetPriorityClass = lambda *args: self._get_priority_class(*args)
        self.SetPriorityClass = lambda *args: self._set_priority_class(*args)
        self.GetCurrentThread = lambda *args: self._get_current_thread(*args)
        self.GetThreadPriority = lambda *args: self._get_thread_priority(*args)
        self.SetThreadPriority = lambda *args: self._set_thread_priority(*args)

    # -- the six calls ------------------------------------------------------------------
    def _get_current_process(self, *args):
        self.calls.append(("GetCurrentProcess", args))
        # the real pseudo-handle, at full width: 2**64 - 1, exactly what a 64-bit HANDLE restype
        # returns. A c_int restype would give -1 or 0xFFFFFFFF here, and that is the bug.
        return (1 << 64) - 1

    def _get_priority_class(self, handle, *args):
        self.calls.append(("GetPriorityClass", (handle,)))
        self.handle_seen.append(handle)
        return self.class_

    def _set_priority_class(self, handle, value, *args):
        self.calls.append(("SetPriorityClass", (handle, value)))
        self.handle_seen.append(handle)
        background = value == facts_worker.PROCESS_MODE_BACKGROUND_BEGIN
        if background:
            if not self.begin_ok:
                return 0
            if self.mode_takes:
                self.in_background = True
            if self.class_after_begin is not None:
                self.class_ = int(self.class_after_begin)
            elif self.background_bit_after_begin:
                self.class_ = facts_worker.IDLE_PRIORITY_CLASS | facts_worker.PROCESS_MODE_BACKGROUND_BEGIN
            else:
                self.class_ = facts_worker.IDLE_PRIORITY_CLASS
            return 1
        if value == facts_worker.PROCESS_MODE_BACKGROUND_END:
            if not self.in_background:
                self.error = facts_worker.ERROR_PROCESS_MODE_NOT_BACKGROUND
                return 0
            self.in_background = False
            return 1
        if value == facts_worker.IDLE_PRIORITY_CLASS:
            if not self.idle_ok:
                return 0
            self.class_ = facts_worker.IDLE_PRIORITY_CLASS
            return 1
        return 1

    def _get_current_thread(self, *args):
        self.calls.append(("GetCurrentThread", args))
        self.handle_seen.append((1 << 64) - 2)
        return (1 << 64) - 2

    def _get_thread_priority(self, handle, *args):
        self.calls.append(("GetThreadPriority", (handle,)))
        return -15 if self.thread_ok else 0

    def _set_thread_priority(self, handle, value, *args):
        self.calls.append(("SetThreadPriority", (handle, value)))
        return 1 if self.thread_ok else 0

    # -- the error channel --------------------------------------------------------------
    def get_last_error(self) -> int:
        return self.error


def _declared(function) -> tuple[bool, bool]:
    """Were `argtypes` and `restype` set on this entry point? (`None` means 'left to ctypes'.)"""
    return (getattr(function, "argtypes", None) is not None,
            getattr(function, "restype", None) is not None)


# ------------------------------------------------------------------------------------------------
# 1. the priority class: declared, read back, and reported
# ------------------------------------------------------------------------------------------------

def test_every_win32_call_declares_its_argtypes_and_restype() -> None:
    """The truncation class of bug this project has paid for once already.

    `GetCurrentProcess()` returns `(HANDLE)-1`. With `restype` left at the ctypes default that value
    arrives as `0xFFFFFFFF` (32 bits), and passing it to a `HANDLE` parameter is a call on a handle
    that does not exist. This asserts that all six calls are declared — and that the pseudo-handle
    arrives at full width, which is what the declaration buys.
    """
    fake = FakeKernel32()
    _go_idle(kernel32=fake)
    for name in ("GetCurrentProcess", "GetPriorityClass", "SetPriorityClass",
                 "GetCurrentThread", "GetThreadPriority", "SetThreadPriority"):
        argtypes, restype = _declared(getattr(fake, name))
        assert argtypes, f"{name} has no argtypes: ctypes would pass every argument as a c_int"
        assert restype, f"{name} has no restype: ctypes would read a HANDLE as a c_int"
    assert set(fake.handle_seen) == {(1 << 64) - 1, (1 << 64) - 2}, (
        "the pseudo-handles were not passed at full width: " + repr(set(fake.handle_seen)))


def test_the_background_mode_is_what_is_reported_when_it_takes() -> None:
    """When the mode takes, the dict says `background` and carries the class that proved it."""
    fake = FakeKernel32(begin_ok=True)
    report = _go_idle(kernel32=fake)
    assert report["mode"] == "background" and report["ok"] is True, report
    assert report["priority_class"] == (facts_worker.IDLE_PRIORITY_CLASS
                                        | facts_worker.PROCESS_MODE_BACKGROUND_BEGIN), report
    assert report["error"] is None, report
    assert report["asked"] == "background"
    # the read-back is the proof: it is the call that v0.3.25 never made
    assert ("GetPriorityClass", ((1 << 64) - 1,)) in fake.calls


def test_a_refused_background_mode_reports_the_rigs_class_and_the_error_code() -> None:
    """The rig's own box: `0x20`, an error code, and a fallback that did take.

    Every value here is one the rig saw or MSDN documents: `GetPriorityClass` = `0x20`
    (`NORMAL_PRIORITY_CLASS`), a refusal with a Windows error, the class fallback to
    `IDLE_PRIORITY_CLASS` (`0x40`) and the thread half (`THREAD_MODE_BACKGROUND_BEGIN`, read back as
    `THREAD_PRIORITY_IDLE` = -15). The dict must say both what was achieved and what was refused —
    that is the line the recorder puts in `session.json`.
    """
    fake = FakeKernel32(class_=RIG_CHILD_CLASS, begin_ok=False, idle_ok=True, thread_ok=True,
                        error=5)
    report = _go_idle(kernel32=fake)
    assert report["mode"] == "idle", report
    assert report["priority_class"] == facts_worker.IDLE_PRIORITY_CLASS, report
    assert report["error"] == 5, "the Windows error code was not kept"
    assert report["thread"] == {"mode": "background", "priority": -15, "error": None}, report
    assert report["ok"] is False, "only background mode was asked for, so idle is not 'ok'"
    line = priority_line(report)
    assert "asked for background" in line and "got idle" in line and "error 5" in line, line


def test_a_machine_that_refuses_everything_says_none_and_keeps_both_errors() -> None:
    """`mode: none` is a real answer, and the only one a locked-down machine may give."""
    fake = FakeKernel32(class_=RIG_CHILD_CLASS, begin_ok=False, idle_ok=False, thread_ok=False,
                        error=87)
    report = _go_idle(kernel32=fake)
    assert report["mode"] == "none" and report["ok"] is False
    assert report["priority_class"] == RIG_CHILD_CLASS
    assert report["error"] == 87
    assert report["thread"]["error"] == 87
    assert "0x20" in report["note"], report["note"]


def test_already_in_background_mode_is_not_a_failure() -> None:
    """MSDN: `SetPriorityClass(..., BEGIN)` **fails** when the process is already in background mode.

    `ERROR_PROCESS_MODE_ALREADY_BACKGROUND` (402) is the mode being on. Reporting it as a failure
    would put a scary line in `session.json` for the one state that is exactly right, and would send
    the next session to the weaker fallback for no reason.
    """
    fake = FakeKernel32(begin_ok=False, error=facts_worker.ERROR_PROCESS_MODE_ALREADY_BACKGROUND,
                        class_=facts_worker.IDLE_PRIORITY_CLASS | 0x00100000)
    report = _go_idle(kernel32=fake)
    assert report["mode"] == "background" and report["ok"] is True, report
    assert report["error"] is None, "a documented 'already there' must not be reported as a failure"


def test_a_granted_mode_is_background_and_the_class_reads_idle() -> None:
    """A granted `PROCESS_MODE_BACKGROUND_BEGIN` leaves the class at **idle**, and that is success.

    `GetPriorityClass` documents six return values (0x20, 0x40, 0x80, 0x100, 0x4000, 0x8000) and **no
    background bit** — so the read-back can never carry 0x00100000, and a rule that demanded it would
    call a working mode a failure (the mirror of v0.3.25's bug, which called a failing one a success).
    The call's own return value is the verdict; the class is the evidence beside it. Background mode
    lowers the scheduling to idle, so 0x40 is what "it worked" looks like from here.
    """
    fake = FakeKernel32(begin_ok=True, background_bit_after_begin=False)
    report = _go_idle(kernel32=fake)
    assert report["mode"] == "background" and report["ok"] is True, report
    assert report["confirmed"] is True, report
    assert report["priority_class"] == facts_worker.IDLE_PRIORITY_CLASS, report
    assert report["note"] == "", report


def test_a_granted_mode_whose_class_is_not_idle_is_reported_but_not_failed() -> None:
    """A job object can force the class and override the request; that is a note, not a failure.

    The request succeeded (the call said so), the scheduler is in background mode, and the class
    reading back as NORMAL is the one thing a job object's `JOB_OBJECT_LIMIT_PRIORITY_CLASS` does. The
    sentence goes into `session.json` so the rig can see it; the run is not called broken for it.
    """
    fake = FakeKernel32(begin_ok=True, background_bit_after_begin=False,
                        class_after_begin=RIG_CHILD_CLASS)      # a job object forcing the class
    report = _go_idle(kernel32=fake)
    assert report["mode"] == "background" and report["ok"] is True, report
    # the class is reported, and it is *not* evidence either way: the END probe confirmed the mode, so
    # the 0x20 is information, not a warning (this is the rig's own number, from a working mode)
    assert report["priority_class"] == RIG_CHILD_CLASS, report
    assert report["confirmed"] is True and report["note"] == "", report


def test_a_mode_that_the_end_probe_contradicts_is_reported_as_unproven() -> None:
    """BEGIN said yes and END says no: the mode cannot be shown, so the report says so.

    What a job object or a policy can do: accept the request and refuse to enter the mode. The run is
    not called broken (the process still asks for the idle class), but `session.json` carries one
    sentence, and the next rig run has the two codes side by side.
    """
    fake = FakeKernel32(begin_ok=True, background_bit_after_begin=False, mode_takes=False)
    report = _go_idle(kernel32=fake)
    assert report["mode"] == "background" and report["ok"] is True, report
    assert report["confirmed"] is False, report
    assert "probe" in report["note"], report["note"]


def test_a_refused_mode_falls_back_to_the_idle_class_and_says_so() -> None:
    """The rig's `0x20` with a refusal: the CPU half is asked for explicitly and read back.

    This is the shape v0.3.25 had no way to see: the request was refused (error 5), the parent's
    creation flag had not arrived, and the child ran at NORMAL for a whole drive with nothing said.
    Now the fallback asks for `IDLE_PRIORITY_CLASS` itself, reads it back, and the report carries the
    error code so the next rig run can say *why* the mode was refused.
    """
    fake = FakeKernel32(begin_ok=False, error=5, class_=RIG_CHILD_CLASS)
    report = _go_idle(kernel32=fake)
    assert report["error"] == 5, report
    assert report["mode"] == "idle", report
    assert report["ok"] is False, "what was asked for is background mode, and this is not it"
    assert report["priority_class"] == facts_worker.IDLE_PRIORITY_CLASS, report
    assert "0x" in report["note"], report


def test_the_ab_arm_changes_nothing_and_says_so() -> None:
    """`--no-background` is the rig's control arm: it must not touch the machine at all."""
    fake = FakeKernel32()
    report = _go_idle(background=False, kernel32=fake)
    assert fake.calls == [], f"the A/B arm made Win32 calls: {fake.calls}"
    assert report["mode"] == "none" and report["asked"] == "none" and report["ok"] is True


def test_the_report_file_carries_the_dict_and_is_removed_when_read(monkeypatch,
                                                                 tmp_path: Path) -> None:
    """How the child's sentence reaches the parent with no pipe and no wait.

    The child writes `%TEMP%/simcoach-priority-<its pid>.json`; the parent knows the pid the moment
    `Popen` returns, reads the file when it reaps the child, and unlinks it. Nothing blocks, and a
    file nobody reads is the only loss.
    """
    monkeypatch.setattr(facts_worker.tempfile, "gettempdir", lambda: str(tmp_path))
    report = {"mode": "idle", "priority_class": facts_worker.IDLE_PRIORITY_CLASS, "error": 5,
              "thread": {"mode": "background", "priority": -15, "error": None},
              "asked": "background", "ok": False, "note": "the class reads back as 0x40"}
    pid = os.getpid()
    path = write_priority_report(report, pid=pid)
    assert path is not None and path.is_file()
    assert json.loads(path.read_text(encoding="utf-8"))["mode"] == "idle"
    assert read_priority_report(pid) == report
    assert not path.exists(), "a report that has been read must not be read again"


def test_the_recorder_puts_a_failed_priority_report_in_the_sessions_warnings(tmp_path: Path,
                                                                          monkeypatch) -> None:
    """The whole point of the file: the rig's `session.json` says the mode did not take.

    The recorder is started with no worker (`worker=False` is not used here — the spawn is stubbed),
    reaps a child whose report says `idle`, and must append exactly one sentence to `warnings`.
    """
    monkeypatch.setattr(facts_worker.tempfile, "gettempdir", lambda: str(tmp_path))
    report = {"mode": "idle", "priority_class": facts_worker.IDLE_PRIORITY_CLASS, "error": 5,
              "thread": {"mode": "background", "priority": -15, "error": None},
              "asked": "background", "ok": False, "note": "the class reads back as 0x40"}
    pid = 4242
    write_priority_report(report, pid=pid)

    class _Exited:
        def __init__(self):
            self.pid = pid

        def poll(self):
            return 0                     # it has exited: the parent may look now

    # the close at the end of this test would otherwise start a real child, which belongs to no
    # measurement here (`test_g56_freeze.py` has the one that measures a child)
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **kwargs: _Exited())

    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker="now")
    try:
        recorder._worker = _Exited()
        recorder._worker_lap = None
        recorder._reap_worker()
        assert any("facts_worker priority" in warning for warning in recorder.meta.warnings), \
            recorder.meta.warnings
        assert any("error 5" in warning for warning in recorder.meta.warnings)
        assert not facts_worker.priority_report_path(pid).exists()
    finally:
        recorder.close()


# ------------------------------------------------------------------------------------------------
# 2. the ask rate: 15.6 ms of timer against a 60 Hz game
# ------------------------------------------------------------------------------------------------

def _fake_timer(quantum_s: float):
    """A `sleep`/`clock` pair that behaves like a Windows timer.

    `sleeper(t)` takes `max(t, quantum)` — that is the quantisation, and it is why a 4 ms back-off
    costs 15.6 ms — and `clock` is the fake wall clock. The *ask's* own cost is added by the caller,
    once per ask: the rig's 17.8 ms per ask is 15.6 ms of quantum plus about 2.2 ms of asking, and
    that sum is what the measured 56 asks a second is made of.
    """
    now = [0.0]

    def clock() -> float:
        return now[0]

    def sleeper(seconds: float) -> None:
        now[0] += max(float(seconds), quantum_s)

    return sleeper, clock, now


def _loop_asks(period_rule, *, quantum_s: float, overhead_s: float, seconds: float,
               source_hz: float = GAME_HZ) -> tuple[int, float]:
    """Ask a source at `source_hz` with the real `_poll_period` rule on a fake timer.

    Returns the number of asks and the time that passed. A frame arrives on an ask when the source
    has published since the last one — the same rule `test_frame_cost.py` measures for real.
    """
    sleeper, clock, now = _fake_timer(quantum_s)
    service = RecorderService(_NoSource(), Path("."))
    asks, quiet, next_frame = 0, 0, 0.0
    service._quantum_s = quantum_s
    while now[0] < seconds:
        now[0] += overhead_s                      # the ask itself
        asks += 1
        got = now[0] >= next_frame
        if got:
            next_frame = max(next_frame + 1.0 / source_hz, now[0])
        quiet = 0 if got else quiet + 1
        sleeper(period_rule(service, True, quiet))
    return asks, now[0]


class _NoSource:
    """Only what `RecorderService.__init__` touches."""

    source_id = "synthetic"

    def status(self):
        from core.contract import SourceStatus

        return SourceStatus(connected=False)


def test_the_rigs_56_asks_a_second_is_the_quantum_plus_the_ask() -> None:
    """The number the rig measured, reproduced arithmetically and by simulation.

    `1 / (0.0156 + 0.0022) = 56.2` — the rig's 56 — and the loop's own 4 ms back-off makes no
    difference at all, because a 4 ms wait on a 15.6 ms timer *is* a 15.6 ms wait. That is why the
    fix is the timer resolution and not the back-off.
    """
    assert asked_per_second(service_mod.POLL_RECORDING_MAX_S, WINDOWS_QUANTUM_S) == pytest.approx(64.1, abs=0.1)
    assert 1.0 / (WINDOWS_QUANTUM_S + 0.0022) == pytest.approx(RIG_ASKS_PER_SECOND, abs=0.2)
    asks, elapsed = _loop_asks(lambda service, recording, quiet: service._poll_period(recording, quiet),
                               quantum_s=WINDOWS_QUANTUM_S, overhead_s=0.0022, seconds=20.0)
    rate = asks / elapsed
    print(f"a 15.6 ms quantum: {rate:.1f} asks a second for a {GAME_HZ:.0f} Hz source")
    assert rate == pytest.approx(RIG_ASKS_PER_SECOND, abs=1.5), (
        f"{rate:.1f} asks a second does not reproduce the rig's {RIG_ASKS_PER_SECOND:.0f}")


def test_raising_the_timer_resolution_makes_the_loop_ask_far_faster_than_the_game() -> None:
    """`timeBeginPeriod(1)`: the same loop, the same back-off, 1 ms of timer instead of 15.6 ms.

    At least `POLL_ASK_MARGIN` asks per frame is what the loop promises; here it gets four.
    """
    asks, elapsed = _loop_asks(lambda service, recording, quiet: service._poll_period(recording, quiet),
                               quantum_s=0.001, overhead_s=0.0002, seconds=5.0)
    rate = asks / elapsed
    print(f"a 1 ms quantum: {rate:.0f} asks a second for a {GAME_HZ:.0f} Hz source")
    assert rate > GAME_HZ * service_mod.POLL_ASK_MARGIN, (
        f"{rate:.0f} asks a second is not {service_mod.POLL_ASK_MARGIN}× a {GAME_HZ:.0f} Hz source")
    assert asked_per_second(0.004, 0.001) == pytest.approx(250.0, abs=0.1)


def test_the_quantum_is_measured_not_assumed() -> None:
    """`timer_granularity_s` reads the shortest wait the machine really gives.

    Injected here, because this machine's quantum is 1 ms and the question is about a machine whose
    quantum is 15.6 ms. The minimum of several waits is the estimate: every error it can make is an
    over-estimate, since a scheduler hiccup lengthens a wait and nothing shortens one.
    """
    sleeper, clock, _now = _fake_timer(WINDOWS_QUANTUM_S)
    assert timer_granularity_s(tries=4, sleeper=sleeper, clock=clock) == pytest.approx(
        WINDOWS_QUANTUM_S, abs=1e-9)
    sleeper, clock, _now = _fake_timer(0.001)
    assert timer_granularity_s(tries=4, sleeper=sleeper, clock=clock) == pytest.approx(0.001, abs=1e-9)


def test_the_loop_says_it_cannot_keep_up_instead_of_losing_frames_quietly(tmp_path: Path) -> None:
    """The second half of the rig's sentence: *"or the loop must say it cannot keep up"*.

    At a 15.6 ms quantum and a 60 Hz source the margin is 1.07 — under `POLL_ASK_MARGIN` — so the
    session's `warnings` carry the sentence, and `state()["poll"]["shortfall"]` says so **while a
    session is open**. That last clause is the correction from the rig's 2026-12-05 step 4: the
    paused arm read `period 250 ms, 4 asks/s, margin 0.07, shortfall: true`, which is true and
    meaningless — `POLL_IDLE_S` is the CPU saving, not a fault, and no row was being asked for. A
    shortfall means "rows may be lost", so it needs rows to lose. With the resolution raised the same
    rule is quiet.
    """
    service = RecorderService(_NoSource(), tmp_path)
    service._quantum_s = WINDOWS_QUANTUM_S
    service._period_s = service_mod.POLL_RECORDING_MAX_S
    report = service.poll_report()
    assert report["margin"] == pytest.approx(1.07, abs=0.02), report
    assert report["recording"] is False, report
    assert report["shortfall"] is False, (
        "nothing is being recorded, so there is nothing to keep up with: " + repr(report))

    recorder = Recorder(tmp_path / "warn", _meta(), {"channels": {}}, stream=False, worker=False)
    try:
        # ...the same numbers with a session open *are* a shortfall
        service._recorder = recorder
        assert service.poll_report()["shortfall"] is True, service.poll_report()

        service._quantum_s = 0.001
        assert service.poll_report()["shortfall"] is False

        # ...and the sentence itself, from the recorder the service hands it to, carrying the worst
        # window that was measured *while rows were being written* (the rig's 56 asks/s)
        service._quantum_s = WINDOWS_QUANTUM_S
        service._period_s = service_mod.POLL_RECORDING_MAX_S
        service._ask_window_start = 0.0
        service._asks_per_s = RIG_ASKS_PER_SECOND
        service._shortfall_seen = True
        service._shortfall_worst = (RIG_ASKS_PER_SECOND, GAME_HZ)
        service._note_poll_shortfall(recorder)
        line = [warning for warning in recorder.meta.warnings if warning.startswith("poll:")]
        assert line, recorder.meta.warnings
        assert "56 asks a second" in line[0] and "60 Hz" in line[0], line[0]
        service._note_poll_shortfall(recorder)          # once per drive, not once per close
        assert len([w for w in recorder.meta.warnings if w.startswith("poll:")]) == 1
    finally:
        recorder.close()


def test_the_timer_resolution_report_is_honest_off_windows() -> None:
    """A no-op must say it was a no-op: the rig's log must not read `granted: true` here."""
    report = service_mod.raise_timer_resolution()
    if os.name == "nt":                                   # pragma: no cover - Windows only
        assert report["method"] == "winmm"
        assert report["requested_ms"] == service_mod.TIMER_PERIOD_MS
    else:
        assert report["method"] == "none-needed" and report["granted"] is False
        service_mod.release_timer_resolution(report)       # never raises, never touches winmm


def test_the_workers_priority_report_mode_prints_one_line_and_exits(tmp_path: Path) -> None:
    """`--priority-report` is the probe the rig can run by hand: one JSON line, no folder needed."""
    root = Path(__file__).resolve().parents[1]
    out = subprocess.run([sys.executable, "-m", "ingest.facts_worker", "--priority-report"],
                         cwd=str(root), capture_output=True, text=True, encoding="utf-8",
                         timeout=120, check=True)
    lines = [line for line in out.stderr.splitlines() if line.strip()]
    assert len(lines) == 1, lines
    report = json.loads(lines[0])
    for key in ("mode", "priority_class", "error", "thread", "asked", "ok"):
        assert key in report, report
    if os.name == "nt":                                   # pragma: no cover - Windows only
        assert report["mode"] in ("background", "idle", "none"), report
    else:
        assert report["mode"] == "nice", report


def _meta(**overrides) -> SessionMeta:
    payload = dict(track="Test Ring", layout="GP", car="F-HIT", car_class="F-HIT",
                   date_utc="2026-01-01T00:00:00Z", game="AMS2", source="synthetic",
                   sample_hz=37.0, track_length_m=4_000.0)
    payload.update(overrides)
    return SessionMeta(**payload)
