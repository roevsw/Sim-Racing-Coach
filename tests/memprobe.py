"""How a child process reads **its own** peak memory, on the platform it is running on.

`tests/test_report_memory.py` renders one page in a fresh process and compares that process's peak
memory with the peak of the same page built the old way (two parses of `raw.csv.gz`). For the number
to mean anything it has to be

* **the child's own high-water mark.** `resource.getrusage(...).ru_maxrss` is no good: a child forked
  by a test runner inherits the parent's high-water mark, so a small render started by a big pytest
  process reports the parent's peak (983 MB from a run whose own peak was 538 MB — measured). The
  kernel's per-mm `/proc/self/status` `VmHWM` is not inherited.
* **a measurement, not a zero.** The v0.3.9 rig check found `test_report_memory` failing on Windows
  with "peak 0 MB is not below 75 % of 0 MB". `GetProcessMemoryInfo` was called with
  `GetCurrentProcess()`'s pseudo-handle by a ctypes function whose `restype` was still the default
  `c_int`: the 64-bit handle -1 was cut to 32 bits, the call failed, and the zeroed
  `PROCESS_MEMORY_COUNTERS` was then read as a peak of 0. So: declare the handle, check the call's
  `BOOL`, and answer **unavailable** — never a number — when a call fails.

`None` is a real answer here ("this machine cannot measure this way"), and the caller's job is to
skip with the reason rather than accuse the code it was measuring. `unjudgeable()` is that sentence.
"""

from __future__ import annotations

from typing import Any

#: Bytes in a megabyte, as the measurement and every message in this file mean it.
MB = 1024.0 * 1024.0

#: The kinds of measurement, cheapest and most exact first.
KINDS = ("VmHWM", "PeakWorkingSetSize", "tracemalloc")

#: The kinds that read the process's resident memory rather than Python's own allocations.
RSS_KINDS = ("VmHWM", "PeakWorkingSetSize")


class Unavailable(Exception):
    """This process cannot measure its own peak memory this way, and says why."""


def vmhwm_mb() -> float:
    """`VmHWM` of this process from `/proc/self/status`, in MB: the kernel's per-mm high-water mark."""
    try:
        with open("/proc/self/status", encoding="ascii", errors="replace") as handle:
            for line in handle:
                if line.startswith("VmHWM:"):
                    return float(line.split()[1]) / 1024.0          # the line is in kB
    except OSError as error:
        raise Unavailable(f"/proc/self/status cannot be read here ({error})") from error
    raise Unavailable("no VmHWM line in /proc/self/status")


def process_memory_counters():
    """The `PROCESS_MEMORY_COUNTERS` structure ctypes needs, or None where ctypes has no `wintypes`."""
    try:
        import ctypes
    except Exception:                                               # pragma: no cover - platform
        return None

    #: The C structure as Windows defines it: `DWORD` is 32 bits there but `ctypes.c_ulong` (what
    #: `wintypes.DWORD` is) is 64 bits elsewhere, so the fields are spelled out. `SIZE_T` is
    #: pointer-sized, which is `c_size_t` everywhere. 72 bytes on 64-bit, 40 on 32-bit.
    class Counters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_uint32),
            ("PageFaultCount", ctypes.c_uint32),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    return Counters


def windows_dlls():
    """kernel32, and psapi when it loads: the call lives in kernel32 since Windows 7.

    `use_last_error` is what makes a failed call able to say why. psapi is the older home of the
    same function and may be absent; kernel32's `K32GetProcessMemoryInfo` is enough on its own.
    """
    import ctypes

    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    except (AttributeError, OSError) as error:
        raise Unavailable(f"no Windows DLL loader on this machine ({error})") from error
    try:
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
    except (AttributeError, OSError):
        psapi = None                                    # kernel32 exports the same call
    return kernel32, psapi


def windows_peak_mb(kernel32: Any = None, psapi: Any = None) -> float:
    """`PeakWorkingSetSize` of this process, in MB, through `GetProcessMemoryInfo`.

    The handle is declared (`restype = HANDLE`) before the call: Windows' `GetCurrentProcess()` is
    the pseudo-handle -1, and ctypes' default `c_int` restype cuts it to 32 bits, so the API below
    refuses it and leaves the structure at zero — which is exactly the 0 MB the rig reported. The
    call's `BOOL` is checked for the same reason: a zeroed structure is not a measurement.
    """
    import ctypes
    from ctypes import wintypes

    if kernel32 is None:
        kernel32, psapi = windows_dlls()
    counters_type = process_memory_counters()
    if counters_type is None:
        raise Unavailable("ctypes has no wintypes on this machine")
    get_info = getattr(kernel32, "K32GetProcessMemoryInfo", None)
    if get_info is None and psapi is not None:
        get_info = getattr(psapi, "GetProcessMemoryInfo", None)
    if get_info is None:
        raise Unavailable("neither K32GetProcessMemoryInfo nor GetProcessMemoryInfo is exported")

    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    get_info.argtypes = [wintypes.HANDLE, ctypes.POINTER(counters_type), wintypes.DWORD]
    get_info.restype = wintypes.BOOL

    counters = counters_type()
    counters.cb = ctypes.sizeof(counters_type)
    handle = kernel32.GetCurrentProcess()
    if not get_info(handle, ctypes.byref(counters), counters.cb):
        error = getattr(ctypes, "get_last_error", lambda: 0)()
        raise Unavailable(f"GetProcessMemoryInfo failed (windows error {error})")
    if counters.PeakWorkingSetSize <= 0:
        raise Unavailable("GetProcessMemoryInfo returned a peak of 0 bytes")
    return counters.PeakWorkingSetSize / MB


def tracemalloc_mb() -> float:
    """The peak Python allocation traced since `tracemalloc.start()`, in MB: the portable last resort.

    It sees Python's allocator only (C buffers of a page are under-counted) and is ~8x slower, which
    is why it is never the first choice — but it exists everywhere Python does.
    """
    import tracemalloc

    if not tracemalloc.is_tracing():
        raise Unavailable("tracemalloc was not started before the work")
    peak = tracemalloc.get_traced_memory()[1] / MB
    if peak <= 0:
        raise Unavailable("tracemalloc traced nothing")
    return peak


def peak_mb(kind: str) -> float:
    """The peak in MB for one kind, or `Unavailable` saying why this process has none."""
    if kind not in KINDS:
        raise Unavailable(f"unknown peak kind {kind!r}; this file knows {', '.join(KINDS)}")
    if kind == "VmHWM":
        return vmhwm_mb()
    if kind == "PeakWorkingSetSize":
        return windows_peak_mb()
    if kind == "tracemalloc":
        return tracemalloc_mb()
    raise Unavailable(f"unknown peak kind {kind!r}")


def choose_kind() -> str:
    """The first kind that answers **now**, probed with a real call before the work starts.

    A probe that only asked whether the function exists would have chosen Windows' broken call
    again: the rig's 0 MB came from a function that existed and failed. `tracemalloc` is started
    here when it is the one chosen, so it has to be chosen before the work, not after it.
    """
    for kind in RSS_KINDS:
        try:
            if peak_mb(kind) > 0:
                return kind
        except Unavailable:
            continue
    import tracemalloc

    tracemalloc.start()
    return "tracemalloc"


def read_peak(kind: str) -> dict:
    """`{"how": kind, "peak_mb": number}` after the work, or `{"how": "none", "peak_mb": None, "why"}`."""
    try:
        value = peak_mb(kind)
    except Unavailable as reason:
        return {"how": "none", "peak_mb": None, "why": str(reason)}
    if value <= 0:
        return {"how": "none", "peak_mb": None,
                "why": f"{kind} read {value:.1f} MB, which is no measurement"}
    return {"how": kind, "peak_mb": value}


def unjudgeable(before: dict, after: dict) -> str | None:
    """Why these two measurements cannot be compared here, or None when they can.

    A missing peak, a peak of 0 and a run that measured nothing at all are the same thing — *not
    measured* — so the caller skips with this sentence instead of failing a ratio against numbers
    that do not exist. A peak of 0 from a working call is not possible (a live process has pages),
    which is why it counts as no measurement rather than as a very small one. Two runs measured in
    two different ways (`VmHWM` against `PeakWorkingSetSize`, say) are not comparable either.
    """
    if before.get("how") != after.get("how"):
        return ("the two runs were measured differently "
                f"({before.get('how')} and {after.get('how')}), so their peaks cannot be compared "
                "on this machine")
    if before.get("how") == "none" or after.get("how") == "none":
        why = before.get("why") or after.get("why") or "no peak-memory measurement"
        return ("peak memory cannot be measured on this machine, so the memory claim cannot be "
                f"judged here: {why}")
    if before.get("peak_mb") is None or after.get("peak_mb") is None:
        return ("peak memory cannot be measured on this machine: a run reported no number "
                f"(before {before.get('peak_mb')!r}, after {after.get('peak_mb')!r})")
    if before["peak_mb"] <= 0 or after["peak_mb"] <= 0:
        return ("peak memory cannot be measured on this machine: the runs read "
                f"{before['peak_mb']:.0f} MB and {after['peak_mb']:.0f} MB, and a peak of 0 is not "
                "a measurement")
    return None
