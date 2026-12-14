"""The peak-memory measurement: a real number on this machine, or a skip that says why it has none.

`tests/test_report_memory.py` judges the Report page's memory claim by measuring one build's peak in
a fresh process. Two things have to hold for that judgement to be fair, and the v0.3.9 rig check
found the first of them broken: on Windows the test read "peak 0 MB is not below 75 % of 0 MB" and
accused the page, although nothing had been measured at all — `GetProcessMemoryInfo` was called with
a handle ctypes had already truncated to 32 bits, the call failed, and the zeroed structure was read
as a number.

So: the number is the child's own high-water mark, a failed call is `Unavailable` and never 0 MB, and
two runs without a number make the test skip with the reason (`memprobe.unjudgeable`). These tests
pin that contract. The Windows callee is exercised through a stand-in that behaves as Windows does
where it matters — the development machine is not Windows, so nothing here claims the real API was run.
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

import pytest

import memprobe

#: The folder this file is in: the child gets it on its path, the way `_measure` passes it.
TESTS = Path(__file__).resolve().parent


# ------------------------------------------------------------------------------------------------
# the measurement on this machine
# ------------------------------------------------------------------------------------------------
def test_this_machine_reports_its_own_peak_memory():
    """A number in MB, read the cheapest way this platform allows (`VmHWM` on Linux)."""
    kind = memprobe.choose_kind()
    if sys.platform.startswith("linux"):
        assert kind == "VmHWM", f"Linux has /proc/self/status; chose {kind} instead"
    peak = memprobe.peak_mb(kind)
    assert peak > 1.0, f"{kind} read {peak} MB for a process that is already running"
    assert memprobe.read_peak(kind) == {"how": kind, "peak_mb": peak}


def test_the_peak_is_this_process_and_not_the_process_that_started_it():
    """256 MB allocated in a fresh child has to show up in *that child's* peak.

    This is the whole reason `ru_maxrss` is not used: a child forked by a test runner inherits the
    parent's high-water mark, so a small render started by a big pytest process reported the parent's
    peak (983 MB from a run whose own peak was 538 MB — measured). `VmHWM` is the per-mm mark, and it
    is the process's own: a fresh interpreter starts near nothing and grows by the block.
    """
    if not sys.platform.startswith("linux"):
        pytest.skip("VmHWM is Linux's per-mm high-water mark; this machine measures another way")
    script = ("import json, sys\n"
              "sys.path.insert(0, sys.argv[1])\n"
              "import memprobe\n"
              "before = memprobe.vmhwm_mb()\n"
              "block = bytearray(256 * 1024 * 1024)\n"
              "block[::4096] = b'\\x01' * (len(block) // 4096)\n"   # touch every page
              "print(json.dumps([before, memprobe.vmhwm_mb()]))\n")
    finished = subprocess.run([sys.executable, "-c", script, str(TESTS)],
                              capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert finished.returncode == 0, finished.stderr[-2000:]
    before, after = json.loads(finished.stdout.strip().splitlines()[-1])
    assert before < 100.0, f"a fresh interpreter started at {before:.0f} MB, which is not small"
    assert after - before > 200.0, f"the peak grew by {after - before:.0f} MB for a 256 MB block"


def test_a_kind_that_reads_zero_is_no_measurement(monkeypatch):
    """A call that answers 0 is reported as "not measured", never as a small peak."""
    monkeypatch.setattr(memprobe, "vmhwm_mb", lambda: 0.0)
    record = memprobe.read_peak("VmHWM")
    assert record["how"] == "none" and record["peak_mb"] is None
    assert "0.0 MB" in record["why"] and "no measurement" in record["why"]


def test_this_machine_has_no_windows_call_and_says_so():
    """On a machine without the API the answer is "unavailable, because …", not an exception or 0."""
    if os.name == "nt":
        pytest.skip("this is the machine the Windows call is for")
    with pytest.raises(memprobe.Unavailable) as caught:
        memprobe.peak_mb("PeakWorkingSetSize")
    assert "Windows DLL" in str(caught.value), str(caught.value)


def test_a_failing_kind_says_why_instead_of_raising(monkeypatch):
    def broken():
        raise memprobe.Unavailable("GetProcessMemoryInfo failed (windows error 6)")

    monkeypatch.setattr(memprobe, "windows_peak_mb", broken)
    record = memprobe.read_peak("PeakWorkingSetSize")
    assert record == {"how": "none", "peak_mb": None,
                      "why": "GetProcessMemoryInfo failed (windows error 6)"}


# ------------------------------------------------------------------------------------------------
# the Windows call, through a stand-in that behaves as Windows does where it matters
# ------------------------------------------------------------------------------------------------
class _FakeFunction:
    """What ctypes hands back for a DLL function: callable, with `argtypes` and `restype` to set."""

    def __init__(self, call):
        self._call = call
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self._call(*args)


class _FakeDLL:
    """Just enough of a ctypes DLL: the functions it was given, and AttributeError for the rest."""

    def __init__(self, **functions):
        self._functions = functions

    def __getattr__(self, name):
        try:
            return self._functions[name]
        except KeyError:
            raise AttributeError(name) from None


def fake_windows(*, peak_bytes: int, succeeds: bool = True):
    """kernel32 and psapi as Windows answers them, plus what the call was told.

    `GetCurrentProcess()` is the pseudo-handle -1, and ctypes' default `c_int` restype cuts it to 32
    bits — which is how the rig got 0 MB: the truncated handle made the call fail and the zeroed
    structure was read as a peak. This stand-in answers the full handle only when the restype was
    declared, refuses a truncated one, and leaves `PeakWorkingSetSize` at zero when it refuses.
    """
    seen: dict = {"handle": None, "cb": None}
    current = _FakeFunction(lambda *args: None)          # its `restype` is what is under test

    def get_current_process(*_args):
        seen["handle"] = -1 if current.restype is None else 0xFFFFFFFFFFFFFFFF
        return seen["handle"]

    current._call = get_current_process

    def get_process_memory_info(handle, pointer, size):
        seen["cb"] = size
        if not succeeds or handle == -1:
            return 0                                    # failure: the structure stays zeroed
        address = ctypes.cast(pointer, ctypes.c_void_p).value
        memprobe.process_memory_counters().from_address(address).PeakWorkingSetSize = peak_bytes
        return 1

    return (_FakeDLL(GetCurrentProcess=current),
            _FakeDLL(GetProcessMemoryInfo=_FakeFunction(get_process_memory_info)), seen)


def test_the_windows_probe_declares_the_handle_and_reads_the_counters():
    """512 MB through the API, and the declarations that make the real call answer at all."""
    kernel32, psapi, seen = fake_windows(peak_bytes=512 * 1024 * 1024)
    assert memprobe.windows_peak_mb(kernel32, psapi) == pytest.approx(512.0)
    assert seen["handle"] == 0xFFFFFFFFFFFFFFFF, "the handle was truncated before the call"
    assert kernel32.GetCurrentProcess.restype is wintypes.HANDLE
    assert psapi.GetProcessMemoryInfo.argtypes is not None
    assert psapi.GetProcessMemoryInfo.restype is wintypes.BOOL
    assert seen["cb"] == ctypes.sizeof(memprobe.process_memory_counters())


def test_a_failed_windows_call_is_unavailable_and_never_a_zero():
    """The rig's 0 MB, reproduced: the function exists, the call fails, the answer is "unknown"."""
    kernel32, psapi, _ = fake_windows(peak_bytes=0, succeeds=False)
    with pytest.raises(memprobe.Unavailable) as caught:
        memprobe.windows_peak_mb(kernel32, psapi)
    assert "failed" in str(caught.value)


def test_the_counters_structure_is_the_windows_one():
    """The fields in order, `cb` first and 4 bytes wide: a wrong layout fills nothing."""
    counters = memprobe.process_memory_counters()
    assert [name for name, _ in counters._fields_] == [
        "cb", "PageFaultCount", "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
        "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage",
        "PagefileUsage", "PeakPagefileUsage"]
    assert (counters.cb.offset, counters.PageFaultCount.offset) == (0, 4)
    assert counters.PeakWorkingSetSize.offset == 8
    assert counters.cb.size == 4, "DWORD is 32 bits on Windows whatever c_ulong is here"
    assert ctypes.sizeof(counters) == 8 + 8 * ctypes.sizeof(ctypes.c_size_t)


# ------------------------------------------------------------------------------------------------
# the judgement the memory test makes on the two numbers
# ------------------------------------------------------------------------------------------------
def test_two_real_peaks_are_compared():
    """1 213 MB before and 539 MB after is a judgement this machine can make."""
    assert memprobe.unjudgeable({"how": "VmHWM", "peak_mb": 1213.0},
                               {"how": "VmHWM", "peak_mb": 539.0}) is None


def test_two_zero_peaks_are_not_compared_they_are_skipped():
    """The rig's exact sentence: 0 MB is not a measurement, so the test must not accuse the page."""
    reason = memprobe.unjudgeable({"how": "PeakWorkingSetSize", "peak_mb": 0.0},
                                  {"how": "PeakWorkingSetSize", "peak_mb": 0.0})
    assert reason is not None
    assert "cannot be measured" in reason and "a peak of 0 is not a measurement" in reason


def test_two_runs_measured_differently_are_not_compared():
    """A working set and a traced Python peak are different quantities: no ratio between them."""
    reason = memprobe.unjudgeable({"how": "PeakWorkingSetSize", "peak_mb": 512.0},
                                  {"how": "tracemalloc", "peak_mb": 90.0})
    assert reason is not None and "measured differently" in reason


def test_a_run_without_a_number_carries_the_reason_it_was_missing():
    record = {"how": "none", "peak_mb": None, "why": "no /proc/self/status on this machine"}
    reason = memprobe.unjudgeable(record, dict(record))
    assert reason is not None and "no /proc/self/status" in reason


def test_the_memory_test_skips_instead_of_failing_when_nothing_was_measured(monkeypatch):
    """The wiring, not just the sentence: the real test function skips on a machine that read 0 MB.

    These are the rig's two records (same page, same code, both peaks 0). With `VmHWM` on the development
    machine the same function fails a real 0 — that is why the check has to be "is there a number", not "is it
    below 75 %".
    """
    import test_report_memory

    nothing = {"seconds": 1.0, "peak_mb": 0.0, "how": "PeakWorkingSetSize", "bytes": 2,
               "sha256": "0" * 64}
    monkeypatch.setattr(test_report_memory, "_measure", lambda folder, mode: dict(nothing))
    with pytest.raises(pytest.skip.Exception) as caught:
        test_report_memory.test_the_monza_report_peaks_lower_and_builds_faster_than_the_two_parse_pipeline()
    assert "peak memory cannot be measured" in str(caught.value)


# ------------------------------------------------------------------------------------------------
# and the child process really reports one (a fresh interpreter, the way the memory test runs it)
# ------------------------------------------------------------------------------------------------
def test_the_child_process_reports_a_peak_and_the_page_it_built():
    """`_measure` in a real subprocess: a number, the kind it was read with, and the page's hash."""
    import test_report_memory
    from real_drives import drive, require

    folder = require(drive("2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3"),
                     "the old 1604 SimHub drive")
    record = test_report_memory._measure(folder, "shared")
    assert record["how"] != "none", record
    assert record["peak_mb"] > 1.0, f"{record['how']} read {record['peak_mb']} MB for a page build"
    assert record["seconds"] > 0
    assert len(record["sha256"]) == 64 and record["bytes"] > 0
