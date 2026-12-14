"""A Windows that runs on Linux: the tick, the priority classes, and the failures (v0.3.26).

Why this file exists. The rig's v0.3.25 run (the rig check of 2026-12-05) put two of its twelve
Windows failures down to the platform: the facts worker's child read back as priority class `0x20`
("`PROCESS_MODE_BACKGROUND_BEGIN` does not take effect") and the frame loop "measured **56 asks a
second** … below the game's 60 Hz". Neither question can be answered by a test that only runs on
Windows, and the development machine has none. So the platform is modelled, honestly and with a source for
every constant:

* **a wait costs whole ticks.** MSDN `Sleep`: *"The system clock 'ticks' at a constant rate. If
  dwMilliseconds is less than the resolution of the system clock, the thread may sleep for less than
  the specified length of time"* — 15.625 ms (64 Hz) by default, and `timeBeginPeriod(1)` is what
  changes it (*"Setting a higher resolution can improve the accuracy of time-out intervals in wait
  functions"*). `Sleep(0)` does **not** wait for a tick: *"A value of zero causes the thread to
  relinquish the remainder of its time slice"* and it returns immediately when nothing else is ready.
* **ctypes' own defaults are the bug.** A function's `restype` is `ctypes.c_int` until someone
  declares it (`ctypes.CDLL(None).getpid.restype` is `<class 'ctypes.c_int'>` on this machine), and an
  argument with no `argtypes` is passed as a C `int`. So `GetCurrentProcess()`'s pseudo handle
  `(HANDLE)-1` arrives at the next call as `0x00000000FFFFFFFF`, which is not a handle.
  `tests/memprobe.py` records the same bug from the v0.3.9 rig run: `GetProcessMemoryInfo` with the
  truncated pseudo handle "failed, and the zeroed PROCESS_MEMORY_COUNTERS was then read as a peak of
  0". The harness reproduces it on request (`FakeWindows.handles_are_declared = False`), which is how
  a test can show both the bug and the fix on this machine.
* **the priority API's real shape**, from MSDN: `PROCESS_MODE_BACKGROUND_BEGIN` (0x00100000) *"can be
  specified only if hProcess is a handle to the current process. The function fails if the process is
  already in background processing mode"* (`ERROR_PROCESS_MODE_ALREADY_BACKGROUND`, 402);
  `PROCESS_MODE_BACKGROUND_END` *"fails if the process is not in background processing mode"*
  (`ERROR_PROCESS_MODE_NOT_BACKGROUND`, 403); a job object with `JOB_OBJECT_LIMIT_PRIORITY_CLASS`
  means *"Processes and threads cannot modify their priority class"* (`ERROR_ACCESS_DENIED`, 5).
  `GetPriorityClass` documents **six class values and no mode bits** — which is why `0x20` is not
  evidence that the mode failed, and why the harness gives `SetPriorityClass(…, …_END)` as the probe
  that can tell the two apart.
* **the rig measured both halves on 2026-12-05**, and the v0.3.26 probe asked the wrong question
  (the rig's v0.3.26 pytest log): a child that had already entered the mode through
  `ingest.facts_worker._go_idle` got **`BEGIN 0 (error 402)`** from a second `…_BEGIN` — MSDN's
  failure, on the platform — while a fresh process got `BEGIN 1, END 1, BEGIN 1`. That last call
  came *after* a successful `…_END`, so it is a first BEGIN and not a double anything: v0.3.26's
  probe called it `begin_again` and asserted 402, and the rig failed the test with *"a double BEGIN
  was accepted"* when nothing double had happened. The fake's model was right; the probe's sequencing
  was wrong. Both sentences are now pinned below (`judge_priority_probe`,
  `test_the_fake_repeats_the_rigs_begin_end_sequence`) against the rig's own numbers, so the fake
  cannot drift from the measurement and the assertion cannot ask for the wrong sequence again.

What this is not: a Windows, and not a scheduler. A test that passes here proves a **rule** — this
many asks per tick, this class asked for and read back, this call refused with this error — and never
that the rig's machine behaves so. `docs/reference/win32-audit.md` says, for each Win32 site in the
tree, what is declared, what is not, and what a Windows run still has to confirm.
"""

from __future__ import annotations

import ctypes
import os
import pathlib
from typing import Any, Callable

import pytest

#: The repository this file lives in: a child process has to `import ingest.facts_worker` from it.
ROOT_FOR_CHILD = pathlib.Path(__file__).resolve().parents[1]

# ------------------------------------------------------------------------------------------------
# The constants of the machine being modelled, each where it comes from
# ------------------------------------------------------------------------------------------------

#: `GetCurrentProcess()` is *"a special constant, currently (HANDLE)-1"* (MSDN, GetCurrentProcess).
PSEUDO_PROCESS = 0xFFFFFFFFFFFFFFFF
PSEUDO_THREAD = 0xFFFFFFFFFFFFFFFE

#: The six values `GetPriorityClass` documents (MSDN), and the two `SetPriorityClass` mode flags.
NORMAL_PRIORITY_CLASS = 0x00000020
IDLE_PRIORITY_CLASS = 0x00000040
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
ABOVE_NORMAL_PRIORITY_CLASS = 0x00008000
HIGH_PRIORITY_CLASS = 0x00000080
REALTIME_PRIORITY_CLASS = 0x00000100
PROCESS_MODE_BACKGROUND_BEGIN = 0x00100000
PROCESS_MODE_BACKGROUND_END = 0x00200000
THREAD_MODE_BACKGROUND_BEGIN = 0x00010000
PROCESS_CLASSES = (NORMAL_PRIORITY_CLASS, IDLE_PRIORITY_CLASS, BELOW_NORMAL_PRIORITY_CLASS,
                   ABOVE_NORMAL_PRIORITY_CLASS, HIGH_PRIORITY_CLASS, REALTIME_PRIORITY_CLASS)

#: `WinError.h`, as the system error codes page lists them (0-499): the codes that tell one cause of
#: a refused `SetPriorityClass` from another. A log line must print these, not "failed".
ERROR_ACCESS_DENIED = 5             # a job object limits the priority class (JOB_OBJECT_LIMIT_PRIORITY_CLASS)
ERROR_INVALID_HANDLE = 6            # the handle was truncated, or is not a handle at all
ERROR_INVALID_PARAMETER = 87        # no such process, for OpenProcess
ERROR_PROCESS_MODE_ALREADY_BACKGROUND = 402
ERROR_PROCESS_MODE_NOT_BACKGROUND = 403
ERROR_THREAD_MODE_ALREADY_BACKGROUND = 400
ERROR_THREAD_MODE_NOT_BACKGROUND = 401

#: One tick of the default system timer: 1/64 s. MSDN `Sleep`, and `docs/reference/timing.md` C10.
WIN_TIMER_TICK_S = 0.015625

#: What the rig's own failing measurement leaves after one tick: 1 / 56 asks a second = 17.857 ms a
#: cycle, against a 15.625 ms tick — so 2.23 ms of the loop's own work (the read, the drain, the
#: bookkeeping) per ask. Not measured on the development machine; every test that uses it is about which of the
#: two terms dominates, never about the 2.2 ms itself.
ASK_COST_S = 0.0022


# ------------------------------------------------------------------------------------------------
# The fake platform
# ------------------------------------------------------------------------------------------------

class _FakeFunction:
    """One entry point of a DLL, with ctypes' defaults, its conversions, and its mistakes.

    `restype` starts as `ctypes.c_int` because that is what ctypes really does, and a caller that
    forgets to declare it gets the C `int` conversion of the 64-bit return value — the pseudo-handle
    truncation class of bug. `argtypes` starts as `None`, which passes a Python int as a C `int`.
    """

    def __init__(self, windows: "FakeWindows", name: str, impl: Callable[..., Any]) -> None:
        self._windows = windows
        self.name = name
        self._impl = impl
        self.restype: Any = ctypes.c_int
        self.argtypes: Any = None

    # -- the two conversions ctypes performs ----------------------------------------------
    @staticmethod
    def _as_int(value: Any) -> int:
        """A Python int, a `c_void_p`, or any other ctypes scalar, as the number it carries."""
        if isinstance(value, ctypes.c_void_p):
            raw = value.value
            return PSEUDO_PROCESS if raw is None else int(raw)
        if not isinstance(value, int) and hasattr(value, "value"):
            return int(value.value)                                   # a c_int/c_uint32/c_bool
        return int(value)

    def _incoming(self, position: int, value: Any) -> Any:
        if self.argtypes is None:
            if isinstance(value, ctypes.c_void_p):        # a declared c_void_p is already a pointer
                return self._as_int(value)
            return int(ctypes.c_int(self._as_int(value)).value) & 0xFFFFFFFF   # C int, zero-extended
        declared = self.argtypes[position]
        if declared in (ctypes.c_void_p, ctypes.c_uint64):
            return int(ctypes.c_uint64(self._as_int(value)).value)
        if declared in (ctypes.c_uint32, ctypes.c_int):
            return int(declared(self._as_int(value)).value) & 0xFFFFFFFF
        return value

    def _outgoing(self, value: Any) -> Any:
        if self.restype is None or value is None:
            return value
        if self.restype is ctypes.c_void_p:
            return int(ctypes.c_uint64(int(value)).value)
        return int(self.restype(int(value)).value)                     # c_int by default: truncates

    def __call__(self, *args: Any) -> Any:
        received = tuple(self._incoming(position, value) for position, value in enumerate(args))
        self._windows.calls.append((self.name, received))
        return self._outgoing(self._impl(*received))


class _FakeDLL:
    """A `WinDLL`: attributes are functions, and `use_last_error` is remembered per load."""

    def __init__(self, windows: "FakeWindows", name: str, table: dict[str, Callable[..., Any]]) -> None:
        self._windows = windows
        self.name = name
        for entry, impl in table.items():
            setattr(self, entry, _FakeFunction(windows, entry, impl))


class FakeWindows:
    """The piece of Windows these two rules need: a tick, a priority class, and a way to fail.

    One `FakeWindows` is one process's view: its own handle is the pseudo handle, its class is
    `priority_class`, and `background` is the mode (`PROCESS_MODE_BACKGROUND_BEGIN`), which is *not*
    a class and is not reported by `GetPriorityClass` (MSDN documents six values for that call and
    none of them is a mode).
    """

    def __init__(
        self,
        *,
        tick_s: float = WIN_TIMER_TICK_S,
        priority_class: int = NORMAL_PRIORITY_CLASS,
        background: bool = False,
        job_limits_priority: bool = False,
        set_priority_result: bool | None = None,
        set_priority_error: int = ERROR_ACCESS_DENIED,
        time_begin_period_result: int = 0,
        waitable_timer: bool = False,
        handles_are_declared: bool = True,
    ) -> None:
        self.tick_s = float(tick_s)
        self.priority_class = int(priority_class)
        self.background = bool(background)
        #: A job's `JOB_OBJECT_LIMIT_PRIORITY_CLASS`: every priority call is refused, mode or class.
        self.job_limits_priority = bool(job_limits_priority)
        #: Force `SetPriorityClass` to fail (None means "follow the rules above").
        self.set_priority_result = set_priority_result
        self.set_priority_error = int(set_priority_error)
        #: `timeBeginPeriod`'s MMRESULT: 0 is TIMERR_NOERROR, 97 is TIMERR_NOCANDO.
        self.time_begin_period_result = int(time_begin_period_result)
        #: A wait on a `CreateWaitableTimerExW(CREATE_WAITABLE_TIMER_HIGH_RESOLUTION)` handle — MSDN:
        #: *"Use this value for time-critical situations when short expiration delays on the order of
        #: a few milliseconds are unacceptable"* (the tree's `docs/reference/timing.md` C11). It costs
        #: what it asks for and touches no system setting. The fake does **not** model its expiry
        #: jitter; that has to be measured on the rig (timing.md C11's "driver must confirm").
        self.waitable_timer = bool(waitable_timer)
        #: False is the v0.3.25 shape: nobody declares `restype`/`argtypes`, so the pseudo handle is
        #: truncated. True declares them, the way every Win32 call in this tree should be written.
        self.handles_are_declared = bool(handles_are_declared)

        self.clock = 0.0
        self.wakes = 0
        self.waits: list[float] = []
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.timer_raised: list[int] = []
        self.timer_released: list[int] = []
        self.last_error = 0
        self._handles = {PSEUDO_PROCESS, PSEUDO_THREAD}
        self.kernel32 = _FakeDLL(self, "kernel32", {
            "GetCurrentProcess": self._get_current_process,
            "GetCurrentThread": self._get_current_thread,
            "SetPriorityClass": self._set_priority_class,
            "GetPriorityClass": self._get_priority_class,
            "SetThreadPriority": self._set_thread_priority,
            "GetThreadPriority": self._get_thread_priority,
            "OpenProcess": self._open_process,
            "CloseHandle": self._close_handle,
        })
        self.winmm = _FakeDLL(self, "winmm", {
            "timeBeginPeriod": self._time_begin_period,
            "timeEndPeriod": self._time_end_period,
        })
        if self.handles_are_declared:
            self.declare()

    # -- declaring, the way the tree's good Win32 code does it -----------------------------
    def declare(self) -> None:
        k = self.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.GetCurrentThread.restype = ctypes.c_void_p
        k.SetPriorityClass.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
        k.SetPriorityClass.restype = ctypes.c_int
        k.GetPriorityClass.argtypes = (ctypes.c_void_p,)
        k.GetPriorityClass.restype = ctypes.c_uint32
        k.SetThreadPriority.argtypes = (ctypes.c_void_p, ctypes.c_int)
        k.SetThreadPriority.restype = ctypes.c_int
        k.GetThreadPriority.argtypes = (ctypes.c_void_p,)
        k.GetThreadPriority.restype = ctypes.c_int
        k.OpenProcess.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32)
        k.OpenProcess.restype = ctypes.c_void_p
        k.CloseHandle.argtypes = (ctypes.c_void_p,)
        k.CloseHandle.restype = ctypes.c_int
        self.winmm.timeBeginPeriod.argtypes = (ctypes.c_uint32,)
        self.winmm.timeBeginPeriod.restype = ctypes.c_uint32
        self.winmm.timeEndPeriod.argtypes = (ctypes.c_uint32,)
        self.winmm.timeEndPeriod.restype = ctypes.c_uint32

    # -- the clock -------------------------------------------------------------------------
    def _cost(self, seconds: float) -> float:
        """What a requested wait really costs: whole ticks, and never less than one of them."""
        if seconds <= 0:                                  # Sleep(0): the rest of the slice, no tick
            return 0.0
        ticks = -(-seconds // self.tick_s)                # ceil, the way a timer queue rounds up
        return float(ticks) * self.tick_s

    def wait(self, seconds: float) -> float:
        """Wait like `Event.wait`/`Sleep`, count the wake, and return what it cost."""
        cost = float(seconds) if (self.waitable_timer and seconds > 0) else self._cost(seconds)
        self.clock += cost
        self.waits.append(seconds)
        self.wakes += 1
        return cost

    def spend(self, seconds: float) -> None:
        """Time the loop spends working rather than waiting (an ask, a read, a bookkeeping pass)."""
        self.clock += max(0.0, float(seconds))

    # -- the process's handle and its priority --------------------------------------------
    def _valid(self, handle: Any) -> bool:
        return isinstance(handle, int) and (handle in self._handles or handle == PSEUDO_PROCESS)

    def _get_current_process(self) -> int:
        return PSEUDO_PROCESS

    def _get_current_thread(self) -> int:
        return PSEUDO_THREAD

    def _set_priority_class(self, handle: Any, wanted: int) -> int:
        if not self._valid(handle) or handle != PSEUDO_PROCESS:
            # "PROCESS_MODE_BACKGROUND_BEGIN … can be specified only if hProcess is a handle to the
            # current process"; and a handle that does not exist is ERROR_INVALID_HANDLE.
            self.last_error = ERROR_INVALID_HANDLE
            return 0
        if self.set_priority_result is False:
            self.last_error = self.set_priority_error
            return 0
        if self.job_limits_priority:
            # MSDN, JOB_OBJECT_LIMIT_PRIORITY_CLASS: "Processes and threads cannot modify their
            # priority class."
            self.last_error = ERROR_ACCESS_DENIED
            return 0
        if wanted == PROCESS_MODE_BACKGROUND_BEGIN:
            if self.background:
                # The rig measured this exact call on 2026-12-05: a child already in the mode got
                # `BEGIN 0 (error 402)`. MSDN's sentence and the machine agree, so a double BEGIN
                # here is a refusal and not a success.
                self.last_error = ERROR_PROCESS_MODE_ALREADY_BACKGROUND
                return 0
            self.background = True
            return 1
        if wanted == PROCESS_MODE_BACKGROUND_END:
            if not self.background:
                self.last_error = ERROR_PROCESS_MODE_NOT_BACKGROUND
                return 0
            self.background = False
            return 1
        if wanted in PROCESS_CLASSES:
            self.priority_class = int(wanted)
            return 1
        self.last_error = ERROR_INVALID_PARAMETER
        return 0

    def _get_priority_class(self, handle: Any) -> int:
        if not self._valid(handle):
            self.last_error = ERROR_INVALID_HANDLE
            return 0
        # The six documented values, and nothing about the mode: this is why the rig's 0x20 cannot
        # be read as "background mode did not take".
        return self.priority_class

    def _set_thread_priority(self, handle: Any, wanted: int) -> int:
        if not self._valid(handle):
            self.last_error = ERROR_INVALID_HANDLE
            return 0
        if wanted == THREAD_MODE_BACKGROUND_BEGIN:
            self.last_error = ERROR_THREAD_MODE_ALREADY_BACKGROUND
            return 0
        self.last_error = ERROR_THREAD_MODE_NOT_BACKGROUND
        return 0

    def _get_thread_priority(self, handle: Any) -> int:
        if not self._valid(handle):
            self.last_error = ERROR_INVALID_HANDLE
            return 0
        return 0

    def _open_process(self, access: int, inherit: int, pid: int) -> int:
        if pid <= 0:
            self.last_error = ERROR_INVALID_PARAMETER
            return 0
        handle = 0x1000 + pid
        self._handles.add(handle)
        return handle

    def _close_handle(self, handle: Any) -> int:
        self._handles.discard(handle)
        return 1

    # -- the platform's two global switches ----------------------------------------------
    def _time_begin_period(self, period: int) -> int:
        if self.time_begin_period_result:
            return self.time_begin_period_result                     # TIMERR_NOCANDO: refused
        self.timer_raised.append(int(period))
        self.tick_s = max(0.001, int(period) / 1000.0)
        return 0

    def _time_end_period(self, period: int) -> int:
        self.timer_released.append(int(period))
        self.tick_s = WIN_TIMER_TICK_S
        return 0

    # -- what the tests read ---------------------------------------------------------------
    def priority_calls(self, entry: str = "SetPriorityClass") -> list[tuple[Any, ...]]:
        return [args for name, args in self.calls if name == entry]

    def asks_per_second(self, requested_period: Callable[[], float], seconds: float = 60.0,
                        cost_s: float = ASK_COST_S) -> float:
        """Run a sleep-driven ask loop for `seconds` of this fake's clock and return its ask rate.

        One iteration is: ask (the loop's own work, `cost_s`), then wait `requested_period()` — the
        shape of `RecorderService.run`: `adapter.read()`, then `_stop_event.wait(period)`.
        """
        start = self.clock
        asks = 0
        while self.clock < start + seconds:
            asks += 1
            self.spend(cost_s)
            self.wait(requested_period())
            asks_seen = asks
            if asks_seen > 1_000_000:      # a rule that waits for nothing is a spin: say so, not hang
                return float("inf")
        return asks / (self.clock - start)


# ------------------------------------------------------------------------------------------------
# The two shapes of `_go_idle`: v0.3.25's, and the one the specification asks for
# ------------------------------------------------------------------------------------------------

def idle_as_v0325_took_it(kernel32: Any) -> None:
    """`ingest/facts_worker.py:_go_idle` at v0.3.25, exactly: declared handle, no read-back.

    This mirrors the tree's lines — `GetCurrentProcess.restype = c_void_p`, the handle wrapped in
    `c_void_p` for the write — and leaves out the two that are missing: no `argtypes` on
    `SetPriorityClass`, no `GetCurrentThread.restype`, and nothing read back or reported.
    """
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    handle = kernel32.GetCurrentProcess()
    if kernel32.SetPriorityClass(ctypes.c_void_p(handle), PROCESS_MODE_BACKGROUND_BEGIN):
        return
    kernel32.SetThreadPriority(kernel32.GetCurrentThread(), THREAD_MODE_BACKGROUND_BEGIN)


def idle_as_warm_worker_took_it(kernel32: Any) -> None:
    """`core/warm_worker.py:_go_idle` at v0.3.25: `ctypes.windll.kernel32`, nothing declared at all.

    Every Win32 call there goes through a bare `windll` with no `restype` and no `argtypes`, so the
    pseudo handle is cut to 32 bits before `SetPriorityClass` sees it and both attempts — the mode
    and the idle fallback — ask about a handle that does not exist.
    """
    handle = kernel32.GetCurrentProcess()
    if not kernel32.SetPriorityClass(handle, PROCESS_MODE_BACKGROUND_BEGIN):
        kernel32.SetPriorityClass(handle, IDLE_PRIORITY_CLASS)


def read_class_the_rigs_way(kernel32: Any) -> int:
    """The read-back `tests/test_g56_freeze.py:413` performs: `GetPriorityClass` on the process."""
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.GetPriorityClass.argtypes = (ctypes.c_void_p,)
    kernel32.GetPriorityClass.restype = ctypes.c_uint32
    return kernel32.GetPriorityClass(ctypes.c_void_p(kernel32.GetCurrentProcess())) & 0xFFFFFFFF


def idle_with_a_report(kernel32: Any, get_last_error: Callable[[], int]) -> dict[str, Any]:
    """The shape the specification asks `_go_idle` to have: declare, try, read back, fall back, report.

    `{"priority_class": int|None, "error": int|None, "mode": "background"|"idle"|"none", "thread": ...}`
    — every field answered by the platform, not assumed.
    """
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.GetCurrentThread.restype = ctypes.c_void_p
    kernel32.SetPriorityClass.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
    kernel32.SetPriorityClass.restype = ctypes.c_int
    kernel32.GetPriorityClass.argtypes = (ctypes.c_void_p,)
    kernel32.GetPriorityClass.restype = ctypes.c_uint32
    kernel32.SetThreadPriority.argtypes = (ctypes.c_void_p, ctypes.c_int)
    kernel32.SetThreadPriority.restype = ctypes.c_int
    report: dict[str, Any] = {"priority_class": None, "error": None, "mode": "none", "thread": None}
    handle = kernel32.GetCurrentProcess()
    if kernel32.SetPriorityClass(handle, PROCESS_MODE_BACKGROUND_BEGIN):
        report["mode"] = "background"
    else:
        report["error"] = get_last_error()
        if kernel32.SetPriorityClass(handle, IDLE_PRIORITY_CLASS):
            report["mode"] = "idle"
            report["error"] = None
    report["priority_class"] = kernel32.GetPriorityClass(handle) or None
    return report


# ------------------------------------------------------------------------------------------------
# 1. the clock: a wait is whole ticks
# ------------------------------------------------------------------------------------------------

def test_a_sleep_costs_whole_ticks_and_every_wake_is_counted() -> None:
    windows = FakeWindows()
    assert windows.wait(0.001) == pytest.approx(WIN_TIMER_TICK_S)      # 1 ms is one tick, not one ms
    assert windows.wait(0.004) == pytest.approx(WIN_TIMER_TICK_S)      # the tree's 4 ms back-off too
    assert windows.wait(0.017) == pytest.approx(2 * WIN_TIMER_TICK_S)  # 17 ms is two ticks
    assert windows.wait(0.0) == 0.0                                    # Sleep(0) waits for no tick
    assert windows.wakes == 4
    assert windows.clock == pytest.approx(4 * WIN_TIMER_TICK_S)
    print(f"4 waits cost {windows.clock * 1000:.3f} ms of clock and woke {windows.wakes} times")


def test_the_timer_resolution_is_what_the_same_wait_pays() -> None:
    windows = FakeWindows()
    first = windows.wait(0.001)
    assert windows.winmm.timeBeginPeriod(1) == 0, "TIMERR_NOERROR"
    second = windows.wait(0.001)
    assert windows.winmm.timeEndPeriod(1) == 0
    third = windows.wait(0.001)
    assert first == pytest.approx(WIN_TIMER_TICK_S)
    assert second == pytest.approx(0.001), "a raised timer makes a 1 ms wait mean 1 ms"
    assert third == pytest.approx(WIN_TIMER_TICK_S), "and releasing it puts the tick back"
    assert windows.timer_raised == windows.timer_released == [1]
    print(f"1 ms wait: {first * 1e3:.3f} ms, raised {second * 1e3:.3f} ms, released "
          f"{third * 1e3:.3f} ms")


# ------------------------------------------------------------------------------------------------
# 2. the handle: ctypes' defaults are the truncation bug, and the declarations are the fix
# ------------------------------------------------------------------------------------------------

def test_a_pseudo_handle_is_truncated_without_restype_and_the_call_says_invalid_handle() -> None:
    """The class of bug `tests/memprobe.py` records from the v0.3.9 rig run, on request."""
    windows = FakeWindows(handles_are_declared=False)
    kernel32 = windows.kernel32
    handle = kernel32.GetCurrentProcess()
    assert handle == -1, "without restype, GetCurrentProcess returns c_int -1, not (HANDLE)-1"
    assert not kernel32.SetPriorityClass(handle, PROCESS_MODE_BACKGROUND_BEGIN)
    assert windows.last_error == ERROR_INVALID_HANDLE
    assert windows.priority_calls()[-1] == (0xFFFFFFFF, PROCESS_MODE_BACKGROUND_BEGIN), \
        "the kernel was asked about 0xFFFFFFFF, not (HANDLE)-1"
    assert windows.priority_class == NORMAL_PRIORITY_CLASS
    assert not windows.background
    print(f"undeclared: handle {handle & 0xFFFFFFFF:08X} -> SetPriorityClass "
          f"{windows.priority_calls()[-1][0]:#010x}, error {windows.last_error}")


def test_declaring_restype_and_argtypes_is_what_makes_the_pseudo_handle_work() -> None:
    windows = FakeWindows(handles_are_declared=True)
    kernel32 = windows.kernel32
    handle = kernel32.GetCurrentProcess()
    assert handle == PSEUDO_PROCESS
    assert kernel32.SetPriorityClass(handle, PROCESS_MODE_BACKGROUND_BEGIN)
    assert windows.priority_calls()[-1] == (PSEUDO_PROCESS, PROCESS_MODE_BACKGROUND_BEGIN)
    assert windows.background
    print(f"declared: handle {handle:#018x}, class read back "
          f"{kernel32.GetPriorityClass(handle):#04x}, in background {windows.background}")


# ------------------------------------------------------------------------------------------------
# 3. the rig's question: why would a child read back as 0x20?
# ------------------------------------------------------------------------------------------------

def test_a_process_in_background_mode_reports_its_class_and_not_the_mode() -> None:
    """`GetPriorityClass` documents six values and no mode bit: 0x20 proves nothing either way."""
    windows = FakeWindows(priority_class=NORMAL_PRIORITY_CLASS)
    kernel32 = windows.kernel32
    handle = kernel32.GetCurrentProcess()
    before = kernel32.GetPriorityClass(handle)
    assert kernel32.SetPriorityClass(handle, PROCESS_MODE_BACKGROUND_BEGIN)
    after = kernel32.GetPriorityClass(handle)
    assert (before, after) == (NORMAL_PRIORITY_CLASS, NORMAL_PRIORITY_CLASS)
    assert windows.background, "the mode is on, and the class says nothing about it"
    # …and the probe that does distinguish it is the documented one: END fails unless BEGIN took.
    assert kernel32.SetPriorityClass(handle, PROCESS_MODE_BACKGROUND_END) == 1
    assert kernel32.SetPriorityClass(handle, PROCESS_MODE_BACKGROUND_END) == 0
    assert windows.last_error == ERROR_PROCESS_MODE_NOT_BACKGROUND
    print(f"class before {before:#04x}, after {after:#04x}, END probe: "
          f"{ERROR_PROCESS_MODE_NOT_BACKGROUND} once the mode is off")


def test_the_rigs_0x20_comes_from_both_a_call_that_worked_and_one_that_did_not() -> None:
    """The rig's number, twice, from opposite realities — which is the whole finding.

    `facts_worker`'s shape (declared pseudo handle, mode asked for) **succeeded** in this model and
    still reads `0x20`, because `GetPriorityClass` documents six class values and no mode bit.
    `warm_worker`'s shape (nothing declared) asked about the truncated handle `0xFFFFFFFF`, was
    refused with `ERROR_INVALID_HANDLE`, and reads `0x20` as well. A test that asserts on the class
    cannot tell these apart; the recorded calls can, and so can the `PROCESS_MODE_BACKGROUND_END`
    probe (403 = the mode was never on).
    """
    took = FakeWindows(priority_class=NORMAL_PRIORITY_CLASS)
    idle_as_v0325_took_it(took.kernel32)
    took_class = read_class_the_rigs_way(took.kernel32)

    did_not = FakeWindows(priority_class=NORMAL_PRIORITY_CLASS, handles_are_declared=False)
    idle_as_warm_worker_took_it(did_not.kernel32)
    did_not_class = read_class_the_rigs_way(did_not.kernel32)

    assert (took_class, did_not_class) == (0x20, 0x20), "the rig's own number, from both shapes"
    # …and a parent that asked CreateProcess for IDLE_PRIORITY_CLASS keeps exactly that class: the
    # failed mode call changes nothing, so the child's *CPU* half survives and only the disk and
    # memory half is missing (`core/warm.py:324` passes 0x00000040).
    created_idle = FakeWindows(priority_class=IDLE_PRIORITY_CLASS, handles_are_declared=False)
    idle_as_warm_worker_took_it(created_idle.kernel32)
    assert read_class_the_rigs_way(created_idle.kernel32) == IDLE_PRIORITY_CLASS
    assert not created_idle.background
    assert took.background, "the first shape asked about (HANDLE)-1 and the mode is on"
    assert not did_not.background, "the second asked about 0xFFFFFFFF: nothing happened"
    assert took.priority_calls() == [(PSEUDO_PROCESS, PROCESS_MODE_BACKGROUND_BEGIN)]
    assert did_not.priority_calls() == [(0xFFFFFFFF, PROCESS_MODE_BACKGROUND_BEGIN),
                                        (0xFFFFFFFF, IDLE_PRIORITY_CLASS)]
    assert did_not.last_error == ERROR_INVALID_HANDLE
    # …and `facts_worker`'s thread fallback, when it is reached, asks about 0xFFFFFFFE for the same
    # reason: `GetCurrentThread()` declares no `restype` either, so the fallback fails silently too.
    fallback = FakeWindows(handles_are_declared=False)
    fallback.kernel32.SetPriorityClass._impl = lambda handle, wanted: 0
    idle_as_v0325_took_it(fallback.kernel32)
    assert fallback.priority_calls("SetThreadPriority") == [
        (0xFFFFFFFE, THREAD_MODE_BACKGROUND_BEGIN)]
    assert fallback.last_error == ERROR_INVALID_HANDLE
    assert not fallback.background
    assert took.priority_calls("SetThreadPriority") == []
    # The probe that separates them, and the only one that does.
    assert took.kernel32.SetPriorityClass(ctypes.c_void_p(PSEUDO_PROCESS),
                                          PROCESS_MODE_BACKGROUND_END) == 1
    assert did_not.kernel32.SetPriorityClass(ctypes.c_void_p(PSEUDO_PROCESS),
                                             PROCESS_MODE_BACKGROUND_END) == 0
    assert did_not.last_error == ERROR_PROCESS_MODE_NOT_BACKGROUND
    print(f"facts_worker shape: class {took_class:#04x}, mode on, END probe 1; "
          f"warm_worker shape: class {did_not_class:#04x}, mode off, END probe 0 "
          f"({ERROR_PROCESS_MODE_NOT_BACKGROUND})")


def test_a_job_that_limits_the_priority_class_refuses_mode_and_class_with_access_denied() -> None:
    windows = FakeWindows(job_limits_priority=True)
    kernel32 = windows.kernel32
    handle = kernel32.GetCurrentProcess()
    assert not kernel32.SetPriorityClass(handle, PROCESS_MODE_BACKGROUND_BEGIN)
    first = windows.last_error
    assert not kernel32.SetPriorityClass(handle, IDLE_PRIORITY_CLASS)
    second = windows.last_error
    assert (first, second) == (ERROR_ACCESS_DENIED, ERROR_ACCESS_DENIED)
    assert not windows.background and windows.priority_class == NORMAL_PRIORITY_CLASS
    assert not kernel32.SetPriorityClass(handle, PROCESS_MODE_BACKGROUND_END)
    assert windows.last_error == ERROR_ACCESS_DENIED, "a limited job refuses the probe as well"
    print(f"job-limited: BEGIN {first}, IDLE {second}, END "
          f"{ERROR_ACCESS_DENIED} — never {ERROR_PROCESS_MODE_NOT_BACKGROUND}")


def test_the_priority_calls_are_recorded_with_their_arguments() -> None:
    windows = FakeWindows()
    kernel32 = windows.kernel32
    handle = kernel32.GetCurrentProcess()
    kernel32.SetPriorityClass(handle, PROCESS_MODE_BACKGROUND_BEGIN)
    kernel32.SetPriorityClass(handle, IDLE_PRIORITY_CLASS)
    kernel32.SetThreadPriority(kernel32.GetCurrentThread(), THREAD_MODE_BACKGROUND_BEGIN)
    assert windows.priority_calls() == [(PSEUDO_PROCESS, PROCESS_MODE_BACKGROUND_BEGIN),
                                        (PSEUDO_PROCESS, IDLE_PRIORITY_CLASS)]
    assert windows.priority_calls("SetThreadPriority") == [(PSEUDO_THREAD, THREAD_MODE_BACKGROUND_BEGIN)]
    assert [name for name, _ in windows.calls] == ["GetCurrentProcess", "SetPriorityClass",
                                                   "SetPriorityClass", "GetCurrentThread",
                                                   "SetThreadPriority"]


# ------------------------------------------------------------------------------------------------
# 4. worked example: `_go_idle` must report the class the platform holds
# ------------------------------------------------------------------------------------------------

def test_a_go_idle_that_reports_what_it_achieved_agrees_with_the_platform() -> None:
    windows = FakeWindows(priority_class=NORMAL_PRIORITY_CLASS)
    report = idle_with_a_report(windows.kernel32, lambda: windows.last_error)
    assert report["mode"] == "background"
    assert report["priority_class"] == windows.kernel32.GetPriorityClass(PSEUDO_PROCESS)
    assert report["error"] is None
    print(f"report {report} — the platform holds class {windows.priority_class:#04x}, "
          f"background {windows.background}")


def test_a_go_idle_that_falls_back_reports_the_fallback_and_the_error_that_made_it() -> None:
    for limited, expected_mode, expected_error in ((True, "none", ERROR_ACCESS_DENIED),):
        windows = FakeWindows(job_limits_priority=limited)
        report = idle_with_a_report(windows.kernel32, lambda: windows.last_error)
        assert report["mode"] == expected_mode
        assert report["error"] == expected_error
        assert report["priority_class"] == windows.priority_class == NORMAL_PRIORITY_CLASS
        print(f"job-limited: report {report}")
    # A platform where BEGIN is refused but the class can still be taken: mode "idle", read back.
    windows = FakeWindows(set_priority_result=True)
    original = windows._set_priority_class

    def only_the_mode_fails(handle: int, wanted: int) -> int:
        if wanted == PROCESS_MODE_BACKGROUND_BEGIN:
            windows.last_error = ERROR_ACCESS_DENIED
            return 0
        return original(handle, wanted)

    windows._set_priority_class = only_the_mode_fails
    windows.kernel32.SetPriorityClass._impl = only_the_mode_fails
    windows.last_error = 0
    report = idle_with_a_report(windows.kernel32, lambda: windows.last_error)
    assert report["mode"] == "idle", report
    assert report["priority_class"] == IDLE_PRIORITY_CLASS
    assert windows.priority_class == IDLE_PRIORITY_CLASS
    print(f"mode refused, class taken: report {report}")


# ------------------------------------------------------------------------------------------------
# 5. worked example: the frame loop's ask rate at a 15.6 ms tick
# ------------------------------------------------------------------------------------------------

def test_the_rigs_56_asks_a_second_is_one_tick_plus_the_loops_own_work() -> None:
    windows = FakeWindows()
    rate = windows.asks_per_second(lambda: 0.001)          # the tree's 1 ms floor: one tick anyway
    assert 55.0 <= rate <= 57.0, f"{rate:.1f} asks a second"
    print(f"a sleep-driven loop at a {WIN_TIMER_TICK_S * 1e3:.3f} ms tick: {rate:.1f} asks a second "
          f"({1000.0 / rate:.2f} ms a cycle = {WIN_TIMER_TICK_S * 1e3:.3f} + "
          f"{ASK_COST_S * 1e3:.2f} ms of work)")


def test_no_sleep_shorter_than_a_tick_gets_a_sleep_driven_loop_past_60_hz() -> None:
    """The finding for the service loop: the back-off is not what costs the asks — the tick is.

    Every floor from 1 ms to 4 ms pays one tick, so the ask rate is 1 / (tick + work) whatever the
    rule says; only the timer resolution changes the tick. That is `docs/reference/timing.md` C10's
    point and the rig's 56: *"a Windows `Event.wait`/`sleep` is quantised to ~15.6 ms unless the timer
    resolution is raised"*.
    """
    for floor in (0.001, 0.002, 0.004):
        windows = FakeWindows()
        rate = windows.asks_per_second(lambda floor=floor: floor)
        assert rate < 60.0, f"a {floor * 1e3:.1f} ms floor reached {rate:.1f} asks a second"
    raised = FakeWindows()
    assert raised.winmm.timeBeginPeriod(1) == 0
    fixed = raised.asks_per_second(lambda: 0.001)
    assert fixed >= 60.0, f"{fixed:.1f} asks a second with the timer raised"
    print(f"floors 1/2/4 ms at the default tick: all {rate:.1f} asks a second (< 60 Hz); "
          f"timer raised to 1 ms: {fixed:.1f} asks a second")


def test_a_high_resolution_timer_reaches_the_same_rate_and_touches_no_system_setting() -> None:
    """The tree's own `docs/reference/timing.md` C11 names the primitive; this is what it buys.

    `CreateWaitableTimerExW(CREATE_WAITABLE_TIMER_HIGH_RESOLUTION)` is documented *"for time-critical
    situations when short expiration delays on the order of a few milliseconds are unacceptable"*, it
    is per-handle (so no global power/scheduler cost, C10's objection to `timeBeginPeriod`), and
    Python's `Event.wait`/`time.sleep` cannot use it — a loop that wants it must wait on the timer
    handle itself. The rate it reaches here is the raised-timer rate; the difference the harness can
    show is that nothing global was touched, and the difference it cannot show is the jitter.
    """
    hi_res = FakeWindows(waitable_timer=True)
    fast = hi_res.asks_per_second(lambda: 0.001)
    raised = FakeWindows()
    raised.winmm.timeBeginPeriod(1)
    same = raised.asks_per_second(lambda: 0.001)
    assert fast == pytest.approx(same), f"{fast:.1f} against {same:.1f} asks a second"
    assert fast >= 60.0
    assert hi_res.timer_raised == [] and hi_res.tick_s == WIN_TIMER_TICK_S, \
        "the high-resolution timer must not change the system tick"
    assert raised.timer_raised == [1]
    print(f"1 ms floor: {fast:.1f} asks a second on a high-resolution timer (no global change), "
          f"{same:.1f} with timeBeginPeriod(1) (tick {raised.tick_s * 1e3:.3f} ms)")


def test_the_tree_poll_rule_under_both_ticks_and_what_it_does_not_say() -> None:
    """The tree's own rule (`RecorderService._poll_period`) on the fake clock.

    The rule is a *floor*, so the loop's rate is `1 / (tick + work)` when the floor is below a tick:
    at the default tick it is the rig's 56 asks a second, below a 60 Hz source; with the timer raised
    it is hundreds. The rule itself cannot tell anyone that — nothing in `ingest/service.py` reports
    the ask rate it achieved, so the rig had to measure it in a test. If such a report is added, this
    test starts checking it instead of saying so.
    """
    from ingest import service as service_mod

    def tree_rule() -> float:
        """The rule as `run()` calls it, or — if it is reshaped — the floor it starts from."""
        try:
            return service_mod.RecorderService._poll_period(None, True, 0)   # a source that answers
        except TypeError:                                              # a rule with another shape
            return service_mod.POLL_RECORDING_S

    plain, raised = FakeWindows(), FakeWindows()
    raised.winmm.timeBeginPeriod(1)
    slow, fast = plain.asks_per_second(tree_rule), raised.asks_per_second(tree_rule)
    print(f"tree rule: {slow:.1f} asks a second at {WIN_TIMER_TICK_S * 1e3:.3f} ms, "
          f"{fast:.1f} at 1 ms")
    assert service_mod.POLL_RECORDING_S <= service_mod.POLL_RECORDING_MAX_S <= WIN_TIMER_TICK_S
    assert slow < 60.0 < fast
    # The half of the rule the arithmetic cannot check: the loop must *say* it cannot keep up. The
    # report is `RecorderService.poll_report()` (v0.3.26/v0.3.27), and its `shortfall` is what the live
    # page and the session's warnings carry. Here the service is not recording, so the report must not
    # claim a shortfall (rig 2026-12-05: the paused 4 asks/s was answering a question nobody asked);
    # the recording arm's shortfall is `tests/test_g56_windows.py`'s.
    class _Source:
        def status(self):
            from core.contract import SourceStatus

            return SourceStatus(connected=True, sample_hz_measured=42.7)

    probe = service_mod.RecorderService.__new__(service_mod.RecorderService)
    probe.adapter = _Source()
    probe._recorder = None
    probe._asks_per_s = 56.2
    probe._period_s = WIN_TIMER_TICK_S
    probe._quantum_s = WIN_TIMER_TICK_S
    probe._shortfall_seen = False
    probe._timer = {"method": "none-needed", "granted": False}
    report = probe.poll_report()
    print(f"tree report while nothing records: {report}")
    assert report["asks_per_s"] and report["source_hz"], report
    assert report["recording"] is False and report["shortfall"] is False, report
    # ... and at the tick the rig measured, the report must be able to call 56 asks against 60 Hz short
    probe._recorder = object()
    probe._asks_per_s = slow
    probe.adapter = type("S", (_Source,), {"status": lambda self: __import__(
        "core.contract", fromlist=["SourceStatus"]).SourceStatus(connected=True, sample_hz_measured=60.0)})()
    assert probe.poll_report()["shortfall"] is True, probe.poll_report()


# ------------------------------------------------------------------------------------------------
# 6. Windows only: the two probes that settle the question on the rig
# ------------------------------------------------------------------------------------------------
#
# These two skip here (`os.name != "nt"`) and are the point of the whole exercise there: the first
# calibrates the model above against the rig's own kernel, the second answers the rig's `0x20`
# question for the facts worker without touching another file. Both print their numbers, so the rig's
# log carries the answer even when the assertion passes.

WINDOWS_ONLY = pytest.mark.skipif(
    os.name != "nt",
    reason="a priority class is a Windows question: nothing here can be measured on this platform")

_PROBE = r"""
import ctypes, json
from ctypes import wintypes

k = ctypes.WinDLL("kernel32", use_last_error=True)
k.GetCurrentProcess.restype = wintypes.HANDLE
k.SetPriorityClass.argtypes = (wintypes.HANDLE, wintypes.DWORD)
k.SetPriorityClass.restype = wintypes.BOOL
k.GetPriorityClass.argtypes = (wintypes.HANDLE,)
k.GetPriorityClass.restype = wintypes.DWORD

BEGIN, END = 0x00100000, 0x00200000
h = k.GetCurrentProcess()
out = {}

def call(wanted):
    ok = int(k.SetPriorityClass(h, wanted))
    return ok, (0 if ok else int(ctypes.get_last_error()))

# A known state first: …_END is the documented probe, and a process that starts in the mode (a runner
# may have put it there) must not turn this sequence into "already in the mode". The answer is
# recorded, not asserted: a job object that forbids the priority class refuses both calls.
out["end_before"], out["end_before_error"] = call(END)
out["class_before"] = int(k.GetPriorityClass(h))
out["begin"], out["begin_error"] = call(BEGIN)
out["class_after"] = int(k.GetPriorityClass(h))
# The **double BEGIN**: a second …_BEGIN while the mode is still on. That is the call MSDN says fails
# with ERROR_PROCESS_MODE_ALREADY_BACKGROUND, and the call v0.3.26 never made — its "begin_again" came
# after an …_END, so the rig's "a double BEGIN was accepted" was measuring a first BEGIN.
out["begin_in_mode"], out["begin_in_mode_error"] = call(BEGIN)
# …_END: succeeds only while the mode is on (1); 403 when it is not.
out["end"], out["end_error"] = call(END)
# …_BEGIN after that …_END: the mode was left, so this one must be accepted. The rig measured 1.
out["begin_after_end"], out["begin_after_end_error"] = call(BEGIN)
if out["begin_after_end"]:
    k.SetPriorityClass(h, END)               # leave the process as this probe found it
print(json.dumps(out))
"""


def judge_priority_probe(data: dict) -> str:
    """One probe's numbers in, one sentence out; an `AssertionError` if the model is contradicted.

    The rules, each with where it comes from:

    * **the class does not move when the mode is entered** — `GetPriorityClass` documents six class
      values and no mode bit (rig: `32 -> 32`);
    * **a second `…_BEGIN` while the mode is on is refused with 402** — MSDN's *"The function fails if
      the process is already in background processing mode"*, and the rig's own child line, which was
      already in the mode when it probed: `BEGIN 0 (error 402)`;
    * **`…_END` succeeds while the mode is on** (1) — the documented probe that separates the mode
      from the class;
    * **a `…_BEGIN` after a successful `…_END` succeeds** (1) — the mode was left, so that is a first
      BEGIN and not a second one. This is the assertion v0.3.26 got wrong: its `begin_again` was
      measured after an `…_END` and required to be 402, and the rig's run failed the test with "a
      double BEGIN was accepted" when the probe had already ended the mode.

    A job object's `ERROR_ACCESS_DENIED` and a process that was already in the mode at the start are
    recorded rather than judged: they answer "what is this machine set to", not "is the model right".
    """
    measured = (f"the rig: class {data['class_before']:#04x} -> {data['class_after']:#04x}, "
                f"pre-probe END {data['end_before']} (error {data['end_before_error']}), "
                f"BEGIN {data['begin']} (error {data['begin_error']}), BEGIN again in the mode "
                f"{data['begin_in_mode']} (error {data['begin_in_mode_error']}), END {data['end']} "
                f"(error {data['end_error']}), BEGIN after that END {data['begin_after_end']} "
                f"(error {data['begin_after_end_error']})")
    if data["begin"]:
        assert data["class_after"] == data["class_before"], (
            "the class moved when the mode was entered — GetPriorityClass does report something: "
            f"{data}")
        assert (data["begin_in_mode"] == 0
                and data["begin_in_mode_error"] == ERROR_PROCESS_MODE_ALREADY_BACKGROUND), (
            "a second BEGIN while the mode was on was not refused with 402: MSDN and the rig's own "
            f"child both say it is — the fake's model would be wrong: {data}")
        assert data["end"] == 1, f"BEGIN took and END was refused: {data}"
        assert data["begin_after_end"] == 1 and data["begin_after_end_error"] == 0, (
            "a BEGIN after a successful END was refused although the mode had been left: "
            f"{data}")
    elif data["begin_error"] == ERROR_PROCESS_MODE_ALREADY_BACKGROUND:
        assert data["end"] == 1, "already in the mode and END was refused too"
    elif data["begin_error"] == ERROR_ACCESS_DENIED:
        assert data["end"] == 0 and data["end_error"] == ERROR_ACCESS_DENIED, (
            "a refused mode with no job check: run the audit's IsProcessInJob snippet")
    else:
        assert data["end"] == 0, f"BEGIN failed but END succeeded — nothing says what is on: {data}"
    return measured


#: The rig's own probe output, from the rig's v0.3.26 pytest log (2026-12-05), in this
#: file's field names. What it printed was
#:     {'class_before': 32, 'begin': 1, 'begin_error': 0, 'class_after': 32, 'end': 1,
#:      'end_error': 0, 'begin_again': 1, 'begin_again_error': 0}
#: — and that `begin_again` came **after** the `end`, so it is `begin_after_end` here. The double
#: BEGIN (`begin_in_mode`) is the call v0.3.26 never made; its answer is the other line of the same
#: log, from the child that `_go_idle` had already put in the mode: `BEGIN 0 (error 402)`. `end_before`
#: was not measured then; it is the known-state step this probe now starts with, and 1 is what a
#: process neither in the mode nor in a job gets.
RIG_PROBE_2026_12_05 = dict(
    class_before=NORMAL_PRIORITY_CLASS, end_before=1, end_before_error=0,
    begin=1, begin_error=0, class_after=NORMAL_PRIORITY_CLASS,
    begin_in_mode=0, begin_in_mode_error=ERROR_PROCESS_MODE_ALREADY_BACKGROUND,
    end=1, end_error=0, begin_after_end=1, begin_after_end_error=0)


@WINDOWS_ONLY
def test_the_rig_can_be_asked_whether_the_class_reports_the_mode() -> None:      # pragma: no cover
    """Calibrate this harness against the rig: END, BEGIN, a second BEGIN, END, BEGIN again.

    What §2 of the audit predicts, and what the rig's v0.3.26 log already measured on this platform:
    `class_after == class_before` (the mode is not a class); a **second** `…_BEGIN` while the mode is
    on is refused with `ERROR_PROCESS_MODE_ALREADY_BACKGROUND` (the rig's child: `BEGIN 0 (error
    402)`); `…_END` succeeds while the mode is on; and a `…_BEGIN` **after** that `…_END` succeeds —
    the rig measured 1, and v0.3.26 called that call a "double BEGIN" and demanded 402, which is why
    this test was red on a build that was right. `judge_priority_probe` holds the rules; this test only
    runs them against the machine and prints what it found.
    """
    import json
    import subprocess
    import sys

    out = subprocess.run([sys.executable, "-c", _PROBE], capture_output=True, text=True,
                         encoding="utf-8", timeout=120)
    assert out.returncode == 0, f"the probe failed: {out.stderr[-2000:]}"
    data = json.loads(out.stdout.strip().splitlines()[-1])
    measured = judge_priority_probe(data)
    # A skip, not a pass, so the rig's own `-q` log carries the numbers: a log line that says
    # "skipped" and holds the measurement is worth more than a silent green.
    pytest.skip(measured)


def test_the_judge_accepts_the_rigs_own_numbers_and_refuses_the_model_it_disproved() -> None:
    """The Windows probe's rules, decided here on the numbers the rig printed on 2026-12-05.

    Without this, the only thing that can check `judge_priority_probe` is a Windows machine — which is
    how a wrong rule (BEGIN-after-END must be refused) sat in a test that could not run here and cost
    the rig's run a failure. The three contradictions below are the ones a model can hold wrongly.
    """
    sentence = judge_priority_probe(RIG_PROBE_2026_12_05)
    assert "BEGIN again in the mode 0 (error 402)" in sentence, sentence
    assert "BEGIN after that END 1" in sentence, sentence
    # 1. "a second BEGIN while the mode is on succeeds" — the model the rig's child refused (402).
    with pytest.raises(AssertionError, match="second BEGIN"):
        judge_priority_probe(dict(RIG_PROBE_2026_12_05, begin_in_mode=1,
                                  begin_in_mode_error=0))
    # 2. v0.3.26's own rule: "a BEGIN after a successful END is refused with 402". The rig measured 1.
    with pytest.raises(AssertionError, match="after a successful END"):
        judge_priority_probe(dict(RIG_PROBE_2026_12_05, begin_after_end=0,
                                  begin_after_end_error=ERROR_PROCESS_MODE_ALREADY_BACKGROUND))
    # 3. "the class reports the mode" — then entering it would move the class, and it does not.
    with pytest.raises(AssertionError, match="class moved"):
        judge_priority_probe(dict(RIG_PROBE_2026_12_05, class_after=IDLE_PRIORITY_CLASS))
    # 4. and a BEGIN that failed for a reason nobody knows, with a successful END, says nothing is on.
    with pytest.raises(AssertionError, match="nothing says what is on"):
        judge_priority_probe(dict(RIG_PROBE_2026_12_05, begin=0, begin_error=ERROR_INVALID_HANDLE,
                                  begin_in_mode=0, begin_in_mode_error=ERROR_INVALID_HANDLE,
                                  end=1, begin_after_end=0))
    print(sentence)


def test_the_probe_script_itself_runs_against_the_fake(monkeypatch) -> None:
    """The probe is a string of source that only a Windows machine executes — so run it here.

    `ctypes.WinDLL` is replaced with the fake's `kernel32`, and the probe then does exactly what it
    will do on the rig: declare, END, BEGIN, BEGIN again, END, BEGIN again, print. If a field name,
    an argument declaration or the order of the calls in `_PROBE` and `judge_priority_probe` ever
    disagree, this test is the one that says so on Linux; on Windows it would be an assertion in the
    middle of the rig's run.
    """
    import json

    windows = FakeWindows()
    monkeypatch.setattr(ctypes, "WinDLL", lambda *args, **kwargs: windows.kernel32, raising=False)
    #: `ctypes.get_last_error` is a Windows-only attribute too; the fake keeps the code in `last_error`
    #: exactly as a `use_last_error=True` WinDLL does.
    monkeypatch.setattr(ctypes, "get_last_error", lambda: windows.last_error, raising=False)
    namespace: dict[str, Any] = {"__name__": "win32_probe_under_test"}
    exec(compile(_PROBE, "<probe>", "exec"), namespace)          # noqa: S102 - the point of the test
    data = namespace["out"]
    assert data["begin"] == 1 and data["end"] == 1 and data["begin_after_end"] == 1
    assert data["begin_in_mode"] == 0 and data["begin_in_mode_error"] == 402
    assert data["class_after"] == data["class_before"] == NORMAL_PRIORITY_CLASS
    sentence = judge_priority_probe(data)
    assert "BEGIN after that END 1" in sentence, sentence
    print(sentence)


def test_the_fake_repeats_the_rigs_begin_end_sequence() -> None:
    """The fake's state machine against the rig's numbers, on this machine.

    The sequence is the probe's: BEGIN, BEGIN again while in the mode, END, BEGIN again. The rig says
    `1, 0 (error 402), 1, 1`; the fake must say the same, or the audits written against it are about a
    platform nobody has. (It already did: the v0.3.26 failure was the test's sequencing, not this.)
    """
    windows = FakeWindows()
    kernel32 = windows.kernel32
    handle = kernel32.GetCurrentProcess()
    begin = kernel32.SetPriorityClass(handle, PROCESS_MODE_BACKGROUND_BEGIN)
    in_mode = kernel32.SetPriorityClass(handle, PROCESS_MODE_BACKGROUND_BEGIN)
    in_mode_error = windows.last_error
    end = kernel32.SetPriorityClass(handle, PROCESS_MODE_BACKGROUND_END)
    after_end = kernel32.SetPriorityClass(handle, PROCESS_MODE_BACKGROUND_BEGIN)
    assert (begin, in_mode, in_mode_error, end, after_end) == (1, 0, 402, 1, 1), (
        f"the fake says BEGIN {begin}, in-mode {in_mode} (error {in_mode_error}), END {end}, "
        f"after-END {after_end}; the rig says 1, 0 (402), 1, 1")
    assert windows.background, "the BEGIN after END put the mode back on"
    assert kernel32.GetPriorityClass(handle) == NORMAL_PRIORITY_CLASS, (
        "and the class still says nothing about it")


@WINDOWS_ONLY
def test_the_facts_workers_go_idle_answers_the_rigs_0x20_question() -> None:    # pragma: no cover
    """Run the tree's own `_go_idle` in a child, then probe it: the answer the rig could not get.

    The child imports `ingest.facts_worker` and calls `_go_idle()` exactly as `main()` does, then
    reports the class, the END probe and every error code. If `_go_idle` has grown the report the
    specification asks for, its fields must agree with the platform's own answers; if it still returns
    `None`, the probe alone answers the question and this test says which half is missing.
    """
    import json
    import subprocess
    import sys

    code = ("import json\n"
            "from ingest import facts_worker\n"
            "report = facts_worker._go_idle()\n"
            "print(json.dumps({'report': report if isinstance(report, dict) else None}))\n")
    child = subprocess.run([sys.executable, "-c", code + _PROBE], capture_output=True, text=True,
                           encoding="utf-8", timeout=180, cwd=str(ROOT_FOR_CHILD))
    assert child.returncode == 0, f"the child failed: {child.stderr[-2000:]}"
    lines = [line for line in child.stdout.strip().splitlines() if line.strip()]
    report = json.loads(lines[0])
    data = json.loads(lines[-1])
    measured = (f"the child: report {report}; class {data['class_before']:#04x} -> "
                f"{data['class_after']:#04x}, BEGIN {data['begin']} "
                f"(error {data['begin_error']}), END {data['end']} (error {data['end_error']})")
    if data["begin"] or data["begin_error"] == ERROR_PROCESS_MODE_ALREADY_BACKGROUND:
        assert data["end"] == 1, "the child is in background mode and END was refused"
    mode = (report["report"] or {}).get("mode")
    if mode is not None:
        assert (mode == "background") == bool(data["end"]), (
            "the report and the platform disagree about the mode: " f"{report} {data}")
    else:
        pytest.skip("_go_idle returns no report yet (a separate file), so the rule 'it must report what "
                    "it achieved' is unchecked; " + measured)
    pytest.skip(measured)
