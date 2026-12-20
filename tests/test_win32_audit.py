"""The audit's inventory, checked against the tree (v0.3.26).

`docs/reference/win32-audit.md` lists every place this tree talks to Windows, one row per site, with
whether the call declares its handle types and whether a failure can be seen. An audit that is not
re-derived is out of date the next time someone adds a `ctypes` call, so the list is pinned here:
`WIN32_CALLS` is what the tree contains today, and a new `SetPriorityClass`, `windll` or
`msvcrt.locking` anywhere in `core/ ingest/ laps/ analysis/ installer/ tests/` fails this test until
it is added to the list **and** named in the audit.

Two tests, both static (they read source, they run nothing): the inventory matches, and the document
names every file and call in it. Nothing here needs Windows — which is the point: the *inventory* is
a Windows question a Linux machine can keep honest.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]

#: Every Win32/CRT entry point the audit judges. `WinDLL`/`windll` are in the list because the way a
#: DLL is loaded decides what `get_last_error()` means, which is half of §2 of the audit.
WATCHED = frozenset({
    "WinDLL", "windll",
    "GetCurrentProcess", "GetCurrentThread", "SetPriorityClass", "GetPriorityClass",
    "SetThreadPriority", "GetThreadPriority", "OpenProcess", "GetExitCodeProcess", "CloseHandle",
    "CreateFileW", "OpenFileMappingW", "MapViewOfFile", "UnmapViewOfFile", "GetProcessMemoryInfo",
    "timeBeginPeriod", "timeEndPeriod", "locking", "open_osfhandle",
    # v0.3.29: the Toolhelp32 snapshot — the process walk that replaced the rig's 1–2 s PowerShell
    # one. Watched like every other entry point, because a walk that reads `PROCESSENTRY32W` through a
    # wrong declaration answers `{}` and takes a test down with it.
    "CreateToolhelp32Snapshot", "Process32FirstW", "Process32NextW",
    # v0.3.30: when a process was created. A pid is not an identity — Windows hands a dead
    # process's pid to the next one — so the walk asks `GetProcessTimes` (through `OpenProcess`) before
    # it follows an edge. Watched like the rest because a `restype` left at ctypes' default truncates
    # the handle the creation time is read through.
    "GetProcessTimes",
})

#: file → the entry points that file uses. This is the audit's table, as data. `tests/test_win32_fake.py`
#: is the harness itself: it names these calls because it models them, and nothing else in `tests/`
#: is allowed to.
WIN32_CALLS: dict[str, frozenset[str]] = {
    "core/csvio.py": frozenset({"WinDLL", "CreateFileW", "CloseHandle", "open_osfhandle"}),
    # 2026-12-15: the second screen's app window — user32 to find the live window, bring it forward
    # and give it its size (row 28)
    "core/second_screen.py": frozenset({"WinDLL"}),
    # 2026-12-20: asks Windows whether it knows a picture server's root certificate (row 29)
    "core/satellite.py": frozenset({"WinDLL"}),
    # LOCAL FIX L76 (rig 2026-12-11): the opt-in per-thread CPU log (`OpenThread`, `GetThreadTimes`)
    "core/serve.py": frozenset({"WinDLL", "CloseHandle"}),
    "ingest/ams2/native.py": frozenset({"WinDLL", "windll", "OpenFileMappingW", "MapViewOfFile",
                                        "UnmapViewOfFile", "CloseHandle", "timeBeginPeriod",
                                        "timeEndPeriod"}),
    "ingest/dump_shm.py": frozenset({"OpenFileMappingW", "MapViewOfFile", "UnmapViewOfFile",
                                     "CloseHandle"}),
    # v0.3.26: the read-back (GetPriorityClass) and the thread's own priority (GetThreadPriority) are
    # what make the mode a fact rather than a request — every one of them declared
    "ingest/facts_worker.py": frozenset({"WinDLL", "GetCurrentProcess", "GetPriorityClass",
                                         "SetPriorityClass", "GetCurrentThread",
                                         "GetThreadPriority", "SetThreadPriority"}),
    "ingest/lifecycle.py": frozenset({"WinDLL", "OpenProcess", "GetExitCodeProcess", "CloseHandle"}),
    "ingest/lock.py": frozenset({"locking"}),
    # v0.3.26: the frame loop raises the system timer for the duration of a service (G56, the rig's
    # 56 asks a second) — winmm's two calls, declared, and released in a finally
    "ingest/service.py": frozenset({"WinDLL", "timeBeginPeriod", "timeEndPeriod"}),
    "installer/f6_windows_probe.py": frozenset({"locking"}),
    # v0.3.29: the process walk. `CreateToolhelp32Snapshot` + `Process32FirstW`/`Process32NextW`
    # over a declared `PROCESSENTRY32W`, `CloseHandle` in a `finally` — the rig's step 4 asked this
    # question with a 1–2 s PowerShell call and the worker was gone before the answer came back.
    # v0.3.30: the same walk asks when each process was created — `OpenProcess` with
    # `PROCESS_QUERY_LIMITED_INFORMATION`, `GetProcessTimes` for `ftCreationTime`, and the handle
    # closed on every path — so that a `rundll32` whose old parent's pid was reused is not followed.
    "core/warm.py": frozenset({"WinDLL", "CreateToolhelp32Snapshot", "Process32FirstW",
                               "Process32NextW", "CloseHandle", "OpenProcess", "GetProcessTimes",
                               "GetExitCodeProcess"}),
    "tests/memprobe.py": frozenset({"WinDLL", "GetCurrentProcess"}),
    "tests/test_f6_probe.py": frozenset({"locking"}),
    "tests/test_folder_lock.py": frozenset({"locking"}),
    # v0.3.26: the fake kernel32 that lets the priority rules be checked on Linux — it names the six
    # entry points because it models them, exactly as test_win32_fake.py does
    "tests/test_g56_windows.py": frozenset({"GetCurrentProcess", "GetCurrentThread", "GetPriorityClass",
                                            "GetThreadPriority", "SetPriorityClass", "SetThreadPriority"}),
    "tests/test_memprobe.py": frozenset({"GetCurrentProcess", "GetProcessMemoryInfo"}),
    # v0.3.30: the timeout report. When an arm's worker outlives its 120 s the sentence says
    # whether the child ever got the CPU — its `GetProcessTimes` kernel + user time, read through
    # `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION)` and closed on both paths. A local copy of the
    # three calls rather than an import, because the test file must be able to report on a *failing*
    # run of the module it would otherwise lean on. The real calls are row 25's.
    "tests/test_g56_freeze.py": frozenset({"WinDLL", "OpenProcess", "GetProcessTimes",
                                              "GetExitCodeProcess", "CloseHandle"}),
    "tests/test_win32_fake.py": frozenset({"CloseHandle", "GetCurrentProcess", "GetCurrentThread",
                                           "GetPriorityClass", "GetThreadPriority", "OpenProcess",
                                           "SetPriorityClass", "SetThreadPriority", "timeBeginPeriod",
                                           "timeEndPeriod"}),
    # v0.3.28: the window probe — user32 for `EnumWindows`, `GetForegroundWindow` and the three
    # calls that name a window's process and title, all with `argtypes`/`restype` declared. It reads no
    # error code: it answers "does this process tree own a visible window", and the test that runs it
    # is the rig's (it skips without Windows), so there is no failure path to report here.
    # v0.3.29: the four tlhelp32 names are a **fake** kernel32 — the model that lets
    # `core/warm.py`'s Windows walk run on Linux (`_FakeKernel32`), named here because it models them,
    # exactly as `tests/test_g56_windows.py`'s fake names its six. The real calls are row 24.
    # v0.3.30: and the fake models the two creation-time calls as well, so the whole Windows
    # walk — snapshot, rows, two times per edge, the answer — runs on Linux against the platform
    # model. The real calls are row 25.
    "tests/test_no_window.py": frozenset({"WinDLL", "CreateToolhelp32Snapshot", "Process32FirstW",
                                          "Process32NextW", "CloseHandle", "OpenProcess",
                                          "GetProcessTimes", "GetExitCodeProcess"}),
}

#: The rows of the audit that are about how the tree *behaves* on Windows without calling into it: a
#: `creationflags`, a `msvcrt`-free `os.name` branch, an atomic replace. Each has to stay in the audit
#: even though the scan above cannot see it.
WINDOWS_BRANCHES = ("core/serve.py", "ingest/convert.py", "ingest/recorder.py", "ingest/recover.py")

#: Where the inventory is allowed to look. `docs/reference/tools/` is deliberately not a directory
#: this project keeps code in (a test-like tool there is a trap for `pytest`, which collects
#: `tests/`), and `.scratch/` is the rig's, not ours.
SEARCHED = ("core", "ingest", "laps", "analysis", "installer", "tests")


def _sites(path: pathlib.Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in WATCHED:
            found.add(node.attr)
    return found


def _inventory() -> dict[str, set[str]]:
    inventory: dict[str, set[str]] = {}
    for folder in SEARCHED:
        for path in sorted((ROOT / folder).rglob("*.py")):
            if ".venv" in path.parts:
                continue
            sites = _sites(path)
            if sites:
                inventory[path.relative_to(ROOT).as_posix()] = sites
    return inventory


def test_the_inventory_of_win32_calls_is_the_one_the_audit_judged() -> None:
    """A new Win32 call is a new question, and the audit has not judged it yet."""
    inventory = _inventory()
    unlisted = sorted(set(inventory) - set(WIN32_CALLS))
    gone = sorted(set(WIN32_CALLS) - set(inventory))
    assert not unlisted, (
        "these files talk to Windows and docs/reference/win32-audit.md does not judge them: "
        f"{unlisted}")
    assert not gone, f"these files are in the audit's inventory and use no Win32 call now: {gone}"
    for name, expected in WIN32_CALLS.items():
        if not expected:
            continue
        assert inventory[name] == set(expected), (
            f"{name}: the audit lists {sorted(expected)}, the tree uses {sorted(inventory[name])}")
    counted = sum(len(sites) for sites in inventory.values())
    print(f"{len(inventory)} files, {counted} Windows entry points, all judged in the audit")


def test_the_audit_names_every_file_and_every_call_it_lists() -> None:
    document = (ROOT / "docs" / "reference" / "win32-audit.md").read_text(encoding="utf-8")
    missing: list[str] = []
    for name, sites in WIN32_CALLS.items():
        if name not in document:
            missing.append(name)                       # the file itself is not in the table
        for site in sorted(sites):
            if site not in document:
                missing.append(f"{name}:{site}")
    assert not missing, f"docs/reference/win32-audit.md does not mention: {missing}"


@pytest.mark.parametrize("name", WINDOWS_BRANCHES)
def test_a_windows_branch_the_audit_judges_is_still_there(name: str) -> None:
    """The rows that are not a Win32 call are a branch whose *behaviour* differs on Windows: a
    `creationflags`, an `os.name` choice, an atomic replace. The audit judges them too."""
    source = (ROOT / name).read_text(encoding="utf-8")
    assert ("os.name" in source or "creationflags" in source or "os.replace" in source
            or "_replace" in source), \
        f"{name} has no Windows branch and no atomic replace: why is it in the inventory?"
    document = (ROOT / "docs" / "reference" / "win32-audit.md").read_text(encoding="utf-8")
    assert name in document, f"docs/reference/win32-audit.md does not mention {name}"
