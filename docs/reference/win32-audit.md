# Windows in this tree: what every Win32 call relies on, and what a Windows run still has to confirm

**v0.3.26.** The development copy has no Windows and nothing here was run on one. Everything below is
read from the tree at `cc5c351` and checked against MSDN; where a claim needs the rig, it says so and
names the command that would settle it. **v0.3.29** adds row 24 and §1a: the process walk the
rig's step 4 asks with — `CreateToolhelp32Snapshot` instead of the PowerShell `Get-CimInstance` that
took 1–2 s and missed the worker entirely. The model that lets the *rules* be tested here is
`tests/test_win32_fake.py` (`FakeWindows`), and `tests/test_win32_audit.py` keeps the inventory below
in step with the tree; the rules themselves are in `ingest/service.py` (the ask rate) and
`ingest/facts_worker.py` / `core/warm_worker.py` (the background mode).

Two questions from the rig's v0.3.25 check drive the document:

1. *why would `SetPriorityClass(handle, PROCESS_MODE_BACKGROUND_BEGIN)` leave a child at `0x20`
   (NORMAL_PRIORITY_CLASS)?* — §2.
2. *why 56 asks a second against a 60 Hz game, and what does the loop guarantee?* — §3.

## 1. The inventory

Every site the tree talks to Windows, in the order of `rg -n 'ctypes|WinDLL|windll|creationflags|
msvcrt|SetPriorityClass|PROCESS_MODE|timeBeginPeriod|timeEndPeriod|os\.name'` over `core/ ingest/
laps/ analysis/ installer/ tests/`. "Declared" means `argtypes` **and** `restype` are set on the
ctypes function; "failure visible" means a caller can see the refusal in a log, a warning or a test.

| # | site | the call | declared | on failure | visible |
|---|---|---|---|---|---|
| 1 | `ingest/ams2/native.py:_win32` | `OpenFileMappingW`, `MapViewOfFile`, `UnmapViewOfFile`, `CloseHandle` | **yes**, all four, `HANDLE`/`c_void_p`/`BOOL` | `open()` records `status.error` and a message; `read()` reports `ERROR_FILE_NOT_FOUND` as "not published" | yes — `/api/live/state`, the page's source line |
| 2 | `ingest/ams2/native.py:_raise_timer_resolution` | `winmm.timeBeginPeriod(1)` | **no** — `ctypes.windll.winmm`, no `argtypes`, `restype` default `c_int` | return value ignored; `except Exception: pass`, `_TIMER_RAISED=False` | **no** — nothing logs whether the resolution was granted (§3.3) |
| 3 | `ingest/ams2/native.py:_restore_timer_resolution` | `winmm.timeEndPeriod(1)` | **no** | exception swallowed | **no** |
| 4 | `ingest/lifecycle.py:_win_pid_is_running` | `OpenProcess`, `GetExitCodeProcess`, `CloseHandle` | `OpenProcess` **yes** (`HANDLE`, `(DWORD,BOOL,DWORD)`); `GetExitCodeProcess` `argtypes` yes, `restype` not declared (default `c_int` is a correct `BOOL`); `CloseHandle` `argtypes` yes | error 87 → "no such process", 5 → "exists, owns it", anything else → `None` (the caller falls back to staleness) | yes — the marker is deliberately kept |
| 5 | `ingest/facts_worker.py:_go_idle` | `GetCurrentProcess`, `GetPriorityClass`, `SetPriorityClass`, `GetCurrentThread`, `GetThreadPriority`, `SetThreadPriority` | **yes**, all six, `HANDLE`/`DWORD`/`BOOL`/`int` declared on every one (v0.3.26; v0.3.25 declared `GetCurrentProcess.restype` only, and its fallback asked about the truncated thread handle `0xFFFFFFFE`) | the mode's return value, `get_last_error()`, the class after the call and the thread's own priority all travel in the child's report — printed by `--priority-report`, left in a temp file for the recorder, and one sentence in `session.json` when the mode did not take | **yes** (v0.3.26) — this is the rig's `0x20` (§2) |
| 6 | `core/warm_worker.py:_go_idle` | none of its own since v0.3.26 — it calls `ingest.facts_worker._go_idle` | **n/a** (one implementation; see #5) | a refusal prints one sentence on stderr when the module is run by hand | yes, through #5's report |
| 7 | `ingest/recorder.py:_spawn_worker` (919–925) | `Popen(creationflags=IDLE_PRIORITY_CLASS|CREATE_NO_WINDOW|DETACHED_PROCESS)` | n/a (flags) | `OSError` → `meta.warnings.append("facts_worker:…")` | yes, in `session.json` |
| 8 | `core/warm.py:spawn_worker` (323–326) | the same three flags | n/a | `OSError` → `_WORKER = None`, silent (a sweep is never fatal) | partly: the page stays slow |
| 9 | `core/csvio.py:_kernel32_create_file` | `CreateFileW`, `CloseHandle` | **yes** — `CreateFileW.restype = HANDLE`, full `argtypes`; `CloseHandle.argtypes` | `INVALID_HANDLE_VALUE` checked with the 64-bit mask, `get_last_error()` turned into `OSError`; `open_osfhandle` failure closes the handle | yes — the error reaches the recorder's warnings |
| 10 | `core/csvio.py:_to_python_fd` | `msvcrt.open_osfhandle` | n/a (CRT) | `OSError` propagates, handle already closed by the caller | yes |
| 11 | `ingest/lock.py` (246–305) | `msvcrt.locking(LK_NBLCK)`, seek, `msvcrt.locking(LK_UNLCK)` | n/a (CRT) | `OSError` → the lock is "held by someone else"; every release path unlocks only what it locked | yes — and measured on the rig by `installer/f6_windows_probe.py` |
| 12 | `ingest/dump_shm.py` | `_win32()`'s calls, `ctypes.string_at`, `c_uint32.from_address`, `get_last_error` | inherited from `_win32()` — yes | "not published (winerror N)"; a mapping that is too small returns 1 | yes (a diagnostic) |
| 13 | `ingest/service.py` frame loop | `threading.Event.wait(period)` | n/a | `_poll_period` has no way to say "cannot keep up" | **no** (§3) |
| 13a | `ingest/service.py:raise_timer_resolution` (v0.3.26) | `winmm.timeBeginPeriod(1)` / `timeEndPeriod(1)` | **yes** — `WinDLL("winmm", use_last_error=True)`, `argtypes [c_uint32]`, `restype c_uint32` on both | the code is returned in `state()["poll"]["timer"]["error"]` and `granted`; released in a `finally` | yes — `/api/live/state` and one sentence in `session.json` when the ask rate is short |
| 13b | `ingest/service.py:timer_granularity_s` (v0.3.26) | eight tiny `time.sleep` calls, timed | n/a | an over-estimate at worst (the *minimum* is taken) | yes — the measured quantum is in `state()["poll"]` |
| 14 | `ingest/recorder.py` writer thread | `Condition.wait(0.05)` | n/a | not latency-critical | n/a |
| 15 | `core/serve.py:3503` | `os.name != "nt"` → the bridge is the only live source | n/a | documented on the page | n/a |
| 16 | `ingest/convert.py:default_backup_root` | `os.name == "nt"` → `%LOCALAPPDATA%`, else `~/.sim-coach-backups` | n/a | falls back to `Path.home()` when the variable is unset | n/a |
| 17 | `ingest/recover.py:_fsync_dir` | `os.name == "nt"` → no directory fsync (`FlushFileBuffers` needs a handle) | n/a | correct: NTFS's rename is journaled; the comment says so | n/a |
| 18 | `analysis/theory.py`, `analysis/gazetteer.py` (`os.replace`), `laps/columns.py`, `core/manage.py` (through `core.session._replace_with_retry`) | `os.replace` — atomic replace | n/a | 20 tries, 20 ms apart, then in place — except where `in_place=False` | yes (see #20) |
| 19 | `tests/memprobe.py` | `GetProcessMemoryInfo` | **yes** — `restype`, `argtypes`, `BOOL` checked | answers `None`/`Unavailable`, never a zero | yes — this file is the project's own record of the truncation bug |
| 20 | `installer/f6_windows_probe.py` | `msvcrt.locking`, `os.replace` | n/a | five `PASS`/`FAIL` checks, exit 1 on a failure | yes — the rig runs it |
| 21 | `tests/test_f6_probe.py`, `tests/test_folder_lock.py` | `msvcrt.locking` in the tests that stand in for a second holder | n/a | the tests skip where `msvcrt` is absent, and assert the holder's behaviour where it is not | yes |
| 21a | `tests/test_g56_windows.py` (v0.3.26) | a **fake** `kernel32`: the six entry points `_go_idle` uses, plus a fake 15.6 ms timer | n/a — it is not a DLL | it answers, refuses with a code, or reports the rig's `0x20`, and records every call | yes — the tests assert on what the fake recorded |
| 22 | `tests/test_memprobe.py` | `GetCurrentProcess`, `GetProcessMemoryInfo` through `memprobe` | **yes**, by `memprobe`'s own helpers | `Unavailable` with the reason; the test skips rather than accusing the code | yes |
| 23 | `tests/test_no_window.py` (v0.3.28) | `user32` through `WinDLL("user32", use_last_error=True)`: `EnumWindows`, `GetForegroundWindow`, `GetWindowThreadProcessId`, `IsWindowVisible`, `GetWindowTextW` | **yes** — `argtypes`/`restype` on all five, `HWND` as `c_void_p` | no error to report: a probe that answers "which visible windows belong to this process tree, and did the foreground move"; it skips where there is no Windows to ask. **v0.3.29:** the tree it walks is row 24's now (the PowerShell walk it used is gone), and its own windows are still these five. The file also names row 24's four entry points — as a **fake** `kernel32` (`_FakeKernel32`, `_Entry`) that runs the real Windows walk on Linux, the same shape `tests/test_g56_windows.py` uses for the priority calls | yes — its two Windows tests are the rig's G56 no-window run, and they print the tree and the windows they saw; the fake's tests run everywhere |
| 24 | `core/warm.py:process_tree` (v0.3.29) | `CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)`, `Process32FirstW`, `Process32NextW` over a **declared** `PROCESSENTRY32W`, `CloseHandle` | **yes** — `WinDLL("kernel32", use_last_error=True)`; `HANDLE`/`BOOL`/`DWORD` (`argtypes` **and** `restype`) on all four. The structure is built from fixed-width types (`c_uint32`, `c_int32`, `c_size_t` for `ULONG_PTR`, `c_uint16 × 260` for `WCHAR[MAX_PATH]`) so that its layout is the C compiler's on the interpreter that runs it: `sizeof` 568 on a 64-bit build and 556 on a 32-bit one, `szExeFile` at 44/36, `th32ParentProcessID` at 32/24 (`tests/test_no_window.py::test_the_process_entry_is_the_header_s_structure` asserts exactly those numbers) | `INVALID_HANDLE_VALUE` from the snapshot, masked to 64 bits the way `core/csvio.py` masks it, becomes `OSError(winerror)`; `ERROR_BAD_LENGTH` (MSDN lists it under this function) gets **one** retry, then the same `OSError`; `Process32NextW` stopping for any code but `ERROR_NO_MORE_FILES` is an `OSError`; `CloseHandle` runs in a `finally`. `process_tree` itself never raises — it answers with the rows it got and puts the error in `LAST_PROCESS_WALK` | yes — not on the page, but in the test's own output and in its failure message: `{"root", "rows", "pids", "seconds", "error", "creation"}`, printed by `test_the_process_walk_sees_a_live_child_and_is_fast` and by the rig's step 4 run |
| 25 | `core/warm.py:_process_started_windows` (v0.3.30) | `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid)`, `GetExitCodeProcess` (v0.3.31: gone, *or exited*), `GetProcessTimes` for `ftCreationTime`, `CloseHandle` | **yes** — `WinDLL("kernel32", use_last_error=True)`; `OpenProcess.restype = HANDLE` with `argtypes (DWORD, BOOL, DWORD)`; `GetProcessTimes.restype = BOOL` with four `POINTER(FILETIME)`; `CloseHandle` declared as in row 24. The `FILETIME` is two `c_uint32`s (offsets 0 and 4, `sizeof` 8) for row 24's reason: `wintypes.DWORD` is `c_ulong`, which is 8 bytes on the machine that runs the Linux tests, so the high half would be read from the wrong 32 bits | `OpenProcess` answering NULL (87, `ERROR_INVALID_PARAMETER`, for a pid that has gone; 5, `ERROR_ACCESS_DENIED`, for one this user may not look at) and a `GetProcessTimes` that returns FALSE both become **`None` = "cannot say"*, and a `GetExitCodeProcess` that is anything but `STILL_ACTIVE` (259) — the rig's `test_no_window.py:1050`, an exited child answering while `Popen`'s handle kept it alive — become **`None` = "gone, or exited"**, and the walk then *keeps* the edge: the rule may only remove what it can disprove. `CloseHandle` runs in a `finally`, and `_process_started` never raises | yes — `process_tree` puts `{"judged", "reused", "unreadable"}` in `LAST_PROCESS_WALK["creation"]` beside the cost, and `tests/test_no_window.py::test_the_windows_creation_time_is_read_with_declared_calls` runs the real function against the fake kernel32 on Linux |
| 26 | `tests/test_g56_freeze.py:_process_cpu_s` (v0.3.31) | `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid)`, `GetProcessTimes` for `ftKernelTime` + `ftUserTime`, `GetExitCodeProcess`, `CloseHandle` | **yes** — the same declarations as row 25, plus `GetExitCodeProcess` with `LPDWORD` spelled `POINTER(c_uint32)` for row 25's reason (`wintypes.DWORD` is `c_ulong`, 8 bytes on the machine that runs the Linux tests) | `OpenProcess` NULL and a refused `GetProcessTimes` are `None` = "could not be read on this machine", which keeps the sentence's "never given the machine" branch honest; `CloseHandle` runs in a `finally`. **An exited process is read, not refused**: its CPU time is final and is the best evidence a deadline sentence can have, so `GetExitCodeProcess` is asked *after* the times and only fills `{"exited", "code"}` — the opposite of row 25, where an exited process must answer `None` because a creation time of a dead process judges no edge | yes — printed by the sentence itself (`0.50 s of CPU across the 2 processes it started`), and `LAST_CHILD_CPU` carries `{"total_s", "processes", "pids", "exited", "walk"}` for a test to read |
| 27 | `core/serve.py:_thread_cpu_seconds` (LOCAL FIX L76, rig 2026-12-11) and `core/serve.py:_thread_cycles` (LOCAL FIX L81) | `OpenThread(THREAD_QUERY_INFORMATION | THREAD_QUERY_LIMITED_INFORMATION, FALSE, tid)`, `GetThreadTimes`, `CloseHandle`; L81: `OpenThread(THREAD_QUERY_LIMITED_INFORMATION, FALSE, tid)`, `QueryThreadCycleTime`, `CloseHandle` — only when `SIMCOACH_THREAD_CPU_LOG` names a file | **yes** — `WinDLL("kernel32", use_last_error=True)`; `HANDLE`/`BOOL`/`DWORD`, four `FILETIME*` and one `ULONG64*` declared | a thread that cannot be opened is left out of that line; a cycle count that cannot be read is written as `recorder_cycles=LOOK FAILED <Windows' reason>`; any other failure writes `error=` into the log and the log goes on | yes — in the log file |
| 28 | `core/second_screen.py:live_app_windows`, `bring_forward`, `_size_the_new_window` (rig 2026-12-15) | `user32` through `WinDLL("user32", use_last_error=True)`: `EnumWindows`, `IsWindowVisible`, `GetWindowTextW`, `GetClassNameW` to find the live page's app window; `IsIconic`, `ShowWindow`, `SetForegroundWindow` to bring it forward and `GetForegroundWindow` to see that it is; `SetWindowPos` to give a new one its 520 × 1024 size — only on the driver's click of the footer's Second screen button or of the pairing page on this PC | **yes** — `argtypes`/`restype` on all nine, `HWND`/`BOOL`/`UINT` | a refused `SetForegroundWindow` falls to minimise-and-restore, and a window that is still not in front is answered as a 409 with a sentence naming the taskbar; a window that does not appear within 10 s, or a `SetWindowPos` that fails (with `get_last_error()`), is said on the app's console | yes — beside the control, or on the console |
| 29 | `core/satellite.py:_windows_knows` (rig 2026-12-20) | `crypt32` through `WinDLL("crypt32", use_last_error=True)`: `CertCreateCertificateContext`, `CertGetCertificateChain`, `CertFreeCertificateChain`, `CertFreeCertificateContext` — once per picture server and run of the app, and only after Python has refused that server's certificate because its root is not among the ones it loaded; building the chain is what makes Windows fetch a root it knows | **yes** — `argtypes` on all four and `restype` `c_void_p` on the one that answers a pointer; `CERT_CHAIN_PARA` and the head of `CERT_TRUST_STATUS` are built from `DWORD`s and one pointer, `cbSize` filled with `sizeof` | a NULL context, a `CertGetCertificateChain` that returns FALSE and any exception are all `False` = "Windows does not know it", and the refusal stands as it was; both handles are freed. Nothing is trusted on this answer alone: the connection is made again and checked in full | yes — the refusal is the sentence on the picture page |

### 1a. Why the process walk is a snapshot and not a shell (row 24, v0.3.29)

The rig's step 4 failed on a **measurement**, not on a window:
`test_a_worker_starts_with_no_window_and_no_focus_change` saw `windows []`, `foreground moved []` —
and then `processes {}`, and failed `len(processes) == 1`. The walk behind that number was
`powershell -Command "Get-CimInstance Win32_Process | Select-Object … | ConvertTo-Json"`, **1–2 s on
the rig**, and `ingest.facts_worker` (one lap's compaction) had exited before the first answer came
back. Keeping every process ever seen does not help when every answer is empty.

So the walk is one kernel call now: `CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)`, then
`Process32FirstW`/`Process32NextW` until `ERROR_NO_MORE_FILES`, then `CloseHandle`. What MSDN says, and
what this row depends on:

* `CreateToolhelp32Snapshot` returns a `HANDLE`; **`INVALID_HANDLE_VALUE`** on failure, *"Possible
  error codes include `ERROR_BAD_LENGTH`"*, and *"to destroy the snapshot, use the `CloseHandle`
  function"*;
* `PROCESSENTRY32W.dwSize`: *"Before calling the `Process32First` function, set this member to
  `sizeof(PROCESSENTRY32)` … If you do not initialize `dwSize`, `Process32First` fails"*;
* `Process32FirstW`/`Process32NextW` return `TRUE`/`FALSE`, and `ERROR_NO_MORE_FILES` is how the
  enumeration ends — and how "no processes at all" is reported, which is why an empty table is
  accepted and an empty *answer* is not silently the same thing;
* `szExeFile` is the image **name** (`python.exe`), which is what the test compares — *not* a path, so
  a walk that returns one process cannot be mistaken for a redirector plus its child by accident.

The failure path is the half that made the rig's report unreadable: a refused snapshot is an
`OSError` carrying the Win32 number, `ERROR_BAD_LENGTH` gets exactly one retry (the code a copy taken
while a process starts or stops comes back with — and a machine running AMS2 is such a machine), and
`process_tree` never raises: it records `{"error": …}` in `LAST_PROCESS_WALK` beside the cost in
seconds, and the test prints that whether it passes or fails.

**This row is not only read.** `ctypes.get_last_error` and `WinDLL(..., use_last_error=True)` exist
**only on Windows**, so `_process_table_windows` is behind `os.name == "nt"` and would otherwise never
execute on the development copy — the same hole `§2.6` describes for `core/warm_worker.py`'s old `_go_idle`.
`tests/test_no_window.py` closes it with a fake `kernel32` (`_FakeKernel32`, three tests): the real
function runs against a modelled platform, and the tests assert the declarations on all four entry
points, that `dwSize` is filled before `Process32FirstW`, that the rows come back through the
structure's own offsets, that `ERROR_BAD_LENGTH` is retried exactly once, that `CloseHandle` runs on
every path including the failing one, and that 5 (`ERROR_ACCESS_DENIED`) and 87
(`ERROR_INVALID_PARAMETER` on `Process32FirstW`) come out as an `OSError` naming the call. What it
cannot show is that Windows returns those numbers — that is item 7 of §5.

### 1b. A pid is not an identity (row 25, v0.3.30)

The rig's first `tests/test_no_window.py` run of v0.3.29 failed like this: *"the walk found
`{24300: python.exe, 23612: rundll32.exe}`. That `rundll32` was an orphan whose old parent PID Windows
had reused."* The PC was running ~470 orphaned `rundll32.exe` (NVIDIA's crash loop), and Windows hands a
dead process's pid to the next process it creates. So `th32ParentProcessID` in a row is the number a
child was **given**, not an identity: by the time the walk reads it, it can belong to somebody else, and
the tree grows a stranger. `len(processes) == 1` is exactly what that breaks.

The fix reads the one thing a pid cannot lend: **when a process was created**. A process is created
after the process that creates it, so a "child" created before its "parent" is not a child of it. MSDN:

* `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid)` — *"If the function fails, the return
  value is NULL"*, and `PROCESS_QUERY_LIMITED_INFORMATION` (`0x1000`) is the right Vista added so that a
  process can be asked about without `PROCESS_VM_READ`; a pid that has gone answers **87**;
* `GetProcessTimes` — *"`lpCreationTime`: a pointer to a FILETIME structure that receives the creation
  time of the process"*; the other three out-pointers are handed over too, because the signature takes
  four and passing `NULL` would be this tree guessing at an API;
* `FILETIME` is two `DWORD`s of 100 ns ticks since 1601-01-01 UTC, the low half first.

The rule, in `core/warm._tree_from_rows`: drop an edge when the child's creation time is **more than
`REUSED_PID_MARGIN_TICKS` (one second)** before its parent's. Three deliberate limits, each of which the
tests measure:

* **keep what cannot be read** — a parent that has exited (87) or a handle refused (5) is `None`, and
  the edge stays: the rule may only remove what it can disprove, and a walk that lost a live worker
  would be a worse bug than the one being fixed;
* **drop the stranger's subtree with it** — its children belong to *its* tree, not this one;
* **the margin** — `ftCreationTime` is wall clock, so a backwards step inside one worker's start would
  make a real child look older; one second is not a case worth modelling, and the rig's `rundll32` was
  minutes older. On Linux the same fact is `/proc/<pid>/stat` field 22 (`starttime`, ticks since boot,
  which cannot step at all), converted to the same units — that is what makes the rule *measurable*
  here: `tests/test_no_window.py::test_the_creation_time_rule_is_measured_on_this_machine_s_processes`
  reads a real parent and a real child, keeps the pair, and inverts exactly those numbers.

The same two calls, in the same access right, are in `tests/test_g56_freeze.py`: when the yield
A/B's worker outlives its 120 s deadline, the failure sentence carries the child's own CPU time, which
is what separates *"it was never given the machine"* (the rig's v0.3.29 run, with NVIDIA's service
crash-looping) from *"it was working and the arm allows it no more time"*. It reads `GetProcessTimes`' kernel + user time, and it does so for **the process and
everything it started** (v0.3.31): the rig's `:1252` measured *"a child spinning a loop ... 0.00 s of
CPU"* because `sys.executable` in a venv is the redirector that waits, and the spinning is one process
below it. There is nothing to prove about Windows there beyond what rows 25 and 26 already say: the
same `OpenProcess`, the same `GetProcessTimes`, the same closed handle.

**What the rig's step 4 must show.** The next run should print `creation` in `LAST_PROCESS_WALK` beside
the walk's cost — with `judged >= 1`, `reused: []`, and the walk still answering one process for a
worker. If a `rundll32` (or anything else that is not the worker) is in the tree again, `reused` names
it and the fix was in the wrong place. If `judged` is 0 on every walk, `OpenProcess` is being refused for
the app's own child: the tree would then be exactly v0.3.29's, and the report says so.
The sweep's remaining hits are prose, not calls, and they are the tree's own writing on this:
`docs/reference/timing.md` C10 (the default tick, `timeBeginPeriod`'s 2004 change, and
`CREATE_WAITABLE_TIMER_HIGH_RESOLUTION` — it agrees with §3 and is worth reading before changing the
loop), `docs/reference/udp-fallback.md` (the `mmap` tagname that would *create* the section —
`ingest/ams2/native.py`'s docstring explains why it never does), `RIG-STEPS.md` step 10 and
`CHANGELOG.md` (the rig's instructions and the release notes: not ours to edit), and
`tests/SKIPS-ON-THE-RIG.md` (the register of what only Windows can test — any new Windows-only claim
belongs there as well as here).

Two "not declared" entries are worth naming as a *class*: #2/#3 and #6. Both call a Win32 function
through a bare `ctypes.windll`, where the return value's type is `c_int` and every argument is a C
`int` (§2.2).

### 1c. Gone, *or exited* — and why the CPU read says the opposite (rows 25 and 26, v0.3.31)

The rig's v0.3.30 suite produced the pair that this section exists for, from two tests in the same run:

* `test_no_window.py:1050`: *"a pid that has gone answered with a time"* —
  `warm._process_started(13656)` answered `134410946369702121` for a `Popen` that had been **killed and
  waited for**. An exited process keeps answering `OpenProcess`/`GetProcessTimes` while **any** handle
  to it is open, and `Popen` holds one;
* `test_g56_freeze.py:1252`: *"a child spinning a loop measured 0.00 s of CPU"* — the CPU read was
  right about the process it asked and wrong about which process it should have asked.

So the same fact — a process that has ended still answers — has **two opposite uses**:

| question | the answer for an exited process | why |
| --- | --- | --- |
| "when was this pid created", to judge a parent edge (row 25) | **`None`** — gone, or exited | a creation time of a dead process disproves no edge, and Windows reuses a pid only when nothing is left of the old process; `_tree_from_rows` then *keeps* the edge, which is the safe direction |
| "how much CPU did this child use", to write a deadline sentence (row 26) | **the final number**, plus `exited: true` | the deadline fired, so the run is over: the CPU it used is the best evidence there is, and refusing it would report "could not be read" for the one case the sentence exists for |

`GetExitCodeProcess` is the question in both. It needs the access right `GetProcessTimes` already
asks for (`PROCESS_QUERY_LIMITED_INFORMATION`), so nothing new is asked of the machine, and it is asked
**first** in row 25 (a dead pid costs one call) and **second** in row 26 (the times are what matter).
On Linux both are measured: `/proc/<pid>/stat` field 3 is `Z` for a zombie that is still in the table —
the same case, without a handle.

**What the rig must show.** `test_no_window.py::test_a_process_that_has_exited_is_not_a_pid_to_judge_an_edge_by`
passes there as well as here (it kills a real child and reads `/proc` before reaping it), and on the
rig's next full run `test_no_window.py:1050` passes; the sentence printed by any timed-out arm that
ended within its deadline instead reads *"It had already ended (exit code N) ... so that CPU number is
final and this is not a starvation."*

## 2. Why `PROCESS_MODE_BACKGROUND_BEGIN` left the child at `0x20`

`tests/test_g56_freeze.py:413` at v0.3.25 read the child's class with

```python
k.GetCurrentProcess.restype = ctypes.c_void_p
print(k.GetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess())) & 0xFFFFFFFF)
```

got `0x20`, and the assertion `got & 0x00100000` failed. `0x20` is `NORMAL_PRIORITY_CLASS`. Five
causes are possible, they are **not** distinguished by that number, and each has its own probe.

### 2.1 `GetPriorityClass` does not report the mode — the leading explanation

MSDN, `GetPriorityClass`: the return value is *"the priority class of the specified process"*, and the
documented set is exactly six values — `ABOVE_NORMAL` `0x8000`, `BELOW_NORMAL` `0x4000`, `HIGH`
`0x80`, `IDLE` `0x40`, `NORMAL` `0x20`, `REALTIME` `0x100`. **No mode bit is ever returned.** The mode
is a separate resource-scheduling state (`PROCESS_MODE_BACKGROUND_BEGIN` "lowers the resource
scheduling priorities of the process and its threads"; the counterpart "restores … as they were
before"), and `GetPriorityClass` says nothing about it.

So a process that (a) was created at `NORMAL_PRIORITY_CLASS` and (b) successfully entered background
mode reports **`0x20`**. That is the rig's number, exactly, and it means the child may well have been
in background mode. The test's assertion `got & 0x00100000` could not have passed for any process
whose class was never set to a different class — it asserts on a value the API does not produce.

`FakeWindows` makes both worlds produce `0x20`
(`tests/test_win32_fake.py::test_the_rigs_0x20_comes_from_both_a_call_that_worked_and_one_that_did_not`),
which is the point: **the class read-back cannot answer this question.**

**The probe that can, and that is documented:** call `SetPriorityClass(h, PROCESS_MODE_BACKGROUND_END)`.
MSDN: the `…_END` value *"can be specified only if hProcess is a handle to the current process. The
function fails if the process is not in background processing mode"* — `ERROR_PROCESS_MODE_NOT_BACKGROUND`
(403, `WinError.h`). So:

| probe | in background mode | not in background mode |
|---|---|---|
| `SetPriorityClass(h, PROCESS_MODE_BACKGROUND_BEGIN)` | fails, `ERROR_PROCESS_MODE_ALREADY_BACKGROUND` (402) — MSDN: *"The function fails if the process is already in background processing mode"* | succeeds (1) |
| `SetPriorityClass(h, PROCESS_MODE_BACKGROUND_END)` | succeeds (1) | fails, 403 |
| `GetPriorityClass(h)` | the class it had — `0x20` if nobody set one | the class it had — also `0x20` |
| memory priority, `GetProcessInformation(h, ProcessMemoryPriority, …)` | expected Very Low (1); **not stated on the SetPriorityClass page** — measure, do not assume | whatever it was (5 by default) |
| thread base priority, `GetThreadPriority(GetCurrentThread())` | expected `THREAD_PRIORITY_LOWEST`; also not stated on that page | as created |

The sequence for `_go_idle`'s report is therefore: **ask → read the returned `BOOL` → on 1, probe with
`…_END` and `…_BEGIN` again (or simply believe the `BOOL` and say so) → on 0, read
`ctypes.get_last_error()` before anything else, fall back to `IDLE_PRIORITY_CLASS`, read *that* back
with `GetPriorityClass`, and report both numbers.** The report the harness checks
(`tests/test_win32_fake.py:idle_with_a_report`) is
`{"priority_class": int|None, "error": int|None, "mode": "background"|"idle"|"none", "thread": …}`.

### 2.2 a truncated pseudo-handle

`GetCurrentProcess()` returns *"a special constant, currently (HANDLE)-1"* — 64 bits of `0xFF`. ctypes'
default return type is `ctypes.c_int` (`ctypes.CDLL(None).getpid.restype` is `<class 'ctypes.c_int'>`
here), so a call without `restype` hands back the Python `-1`; an argument without `argtypes` is then
passed as a C `int`, which on x64 reaches the kernel as `0x00000000FFFFFFFF`, not `(HANDLE)-1`. The
call fails with `ERROR_INVALID_HANDLE` (6). `tests/memprobe.py`'s docstring records the same bug from
the v0.3.9 rig (a `GetProcessMemoryInfo` "peak of 0 MB").

Confirm: `ctypes.get_last_error() == 6`, or print the argument the call received. In `core/warm_worker.py`
this is not hypothetical: `ctypes.windll.kernel32` with nothing declared does exactly this, on the
process handle, on both calls (§2.4).

### 2.3 a job object that limits the priority class

`JOB_OBJECT_LIMIT_PRIORITY_CLASS` (`0x00000020`, `JOBOBJECT_BASIC_LIMIT_INFORMATION`): *"Causes all
processes associated with the job to use the same priority class … **Processes and threads cannot
modify their priority class.** The calling process must enable the SE_INC_BASE_PRIORITY_NAME
privilege."* Every `SetPriorityClass` then fails with `ERROR_ACCESS_DENIED` (5) — including the
`…_END` probe, so it is distinguishable from §2.5.

Confirm with:

```python
import ctypes
from ctypes import wintypes
k = ctypes.WinDLL("kernel32", use_last_error=True)
k.IsProcessInJob.argtypes = (wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL))
h = k.GetCurrentProcess()                     # restype must be c_void_p; see §2.2
in_job = wintypes.BOOL()
print("in a job:", bool(k.IsProcessInJob(h, None, ctypes.byref(in_job))), in_job.value)
# and QueryInformationJobObject(hJob, JobObjectExtendedLimitInformation, …).LimitFlags & 0x20
```

A launcher, a terminal, an IDE's task runner or a sandbox can all put a process in such a job. Nothing
in this tree creates one.

### 2.4 the mode is already on, or a thread is already in it

* A second `…_BEGIN` fails (`ERROR_PROCESS_MODE_ALREADY_BACKGROUND`, 402). If `_go_idle` is called
  twice in one process — by `main()` and by a retry, or by an importer — the *second* call reports
  failure while the mode is on. MSDN's own example has a branch for exactly that error.
* MSDN: *"Do not call SetPriorityClass to enter background processing mode after a thread in the
  process has called SetThreadPriority to enter background processing mode."* v0.3.25's `_go_idle`
  does the reverse (process mode, then thread mode as a fallback), which is the documented order, but
  a fallback that succeeds leaves the thread in thread-mode and the process is then not in process
  mode — `…_END` on the *process* would fail. Report the thread's state separately.

### 2.5 a policy: no privilege, or a restricted token

`SetPriorityClass` needs `PROCESS_SET_INFORMATION` on the handle (the pseudo handle has
`PROCESS_ALL_ACCESS`); raising *above* normal needs `SE_INC_BASE_PRIORITY_NAME`, which *background*
mode does not. A restricted token or an AppContainer would fail with `ERROR_ACCESS_DENIED`, the same
code as §2.3 — tell them apart with `IsProcessInJob` above.

### 2.6 What `core/warm_worker.py` got for all this: nothing (fixed in v0.3.26)

`core/warm_worker.py:_go_idle` at v0.3.25 is the plain form of §2.2:

```python
kernel32 = ctypes.windll.kernel32          # no use_last_error, so get_last_error is meaningless
handle = kernel32.GetCurrentProcess()      # restype default c_int -> -1
if not kernel32.SetPriorityClass(handle, PROCESS_MODE_BACKGROUND_BEGIN):   # c_int -1 -> 0xFFFFFFFF
    kernel32.SetPriorityClass(handle, IDLE_PRIORITY_CLASS)                 # same truncated handle
```

Both calls are refused with `ERROR_INVALID_HANDLE` and the exception handler above them never sees a
thing, because ctypes does not raise on a `BOOL` of 0. The process keeps whatever class
`core/warm.py`'s `spawn_worker` (`creationflags=0x40`) gave it — so the **CPU** half of the sweep's idle priority
is real and the **I/O and memory** half — the half the rig's 95 %-full HDD needed — was never asked
for. That is a finding for another file, not a measurement error: this one can be fixed on Linux, by
inspection, and shown here with the harness
(`test_the_rigs_0x20_comes_from_both_a_call_that_worked_and_one_that_did_not`).

### 2.7 The shape `_go_idle` should have (for another file, not this one)

Everything §2 says, in the order that answers the question and reports it. The harness's
`idle_with_a_report` is the same algorithm with the fake in place of the kernel, and
`tests/test_win32_fake.py` checks the report against what the platform holds.

```python
PROCESS_MODE_BACKGROUND_BEGIN = 0x00100000
PROCESS_MODE_BACKGROUND_END = 0x00200000
IDLE_PRIORITY_CLASS = 0x00000040


def _go_idle(background: bool = True) -> dict[str, object]:
    """Lower this process's CPU, I/O and memory priority — and say what was achieved."""
    report: dict[str, object] = {"priority_class": None, "error": None, "mode": "none",
                                 "thread": None}
    if not background:
        return report                               # the A/B arm: measure the mode's worth
    if os.name != "nt":
        try:
            os.nice(19)
            report["mode"] = "idle"                 # the POSIX half: one class, always available
        except (OSError, AttributeError):
            pass
        return report
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetCurrentProcess.restype = wintypes.HANDLE           # NOT the c_int default: see §2.2
    k.SetPriorityClass.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    k.SetPriorityClass.restype = wintypes.BOOL
    k.GetPriorityClass.argtypes = (wintypes.HANDLE,)
    k.GetPriorityClass.restype = wintypes.DWORD
    handle = k.GetCurrentProcess()                          # the pseudo handle, (HANDLE)-1
    if k.SetPriorityClass(handle, PROCESS_MODE_BACKGROUND_BEGIN):
        report["mode"] = "background"
    else:
        report["error"] = ctypes.get_last_error()            # 402 already on, 5 a job, 6 the handle
        if k.SetPriorityClass(handle, IDLE_PRIORITY_CLASS):  # the CPU half still works in a job?
            report["mode"] = "idle"
            report["error"] = None
        else:
            report["error"] = report["error"] or ctypes.get_last_error()
    report["priority_class"] = k.GetPriorityClass(handle) or None     # 0 == the call failed
    return report
```

The worker then prints one line on stderr — `json.dumps(report)` under `--priority-report`, or always,
it is a line per process — and the recorder puts it in `session.json`'s `warnings` when
`report["mode"]` is not what it asked for. `report["priority_class"]` is the number to compare against
`0x20`/`0x40` in the rig's log, and `report["error"]` is the number that names the cause.

Two uses of the END probe worth knowing: it is what proves the mode *took* when the class cannot
(§2.1), and it is what restores the process in a test that entered the mode on purpose. A worker that
exits with the mode still on is fine — MSDN's own example says the priorities are restored when the
process exits.

## 3. The ask rate: 56 asks a second, and what the loop guarantees

### 3.1 Where 56 comes from

`RecorderService.run` asks the source, then waits: `POLL_RECORDING_S` = 1 ms while frames arrive,
`POLL_RECORDING_MAX_S` = 4 ms after `POLL_QUIET_POLLS` = 3 empty asks (`ingest/service.py:180–190`).
On Windows a timed wait is quantised to the system tick — MSDN `Sleep`: *"The system clock 'ticks' at
a constant rate. If dwMilliseconds is less than the resolution of the system clock, the thread may
sleep for less than the specified length of time"*; the default tick is 15.625 ms (64 Hz, `Sleep`'s
15.6 ms and `docs/reference/timing.md` C10).

**So the back-off is not what costs the asks: the floor is 1 ms and 1 ms already costs a tick.** Every
floor from 1 ms to 4 ms lands on the same 15.625 ms, and the loop's rate is
`1 / (15.625 ms + the loop's own work per ask)`. The rig measured 56 a second, i.e. 17.86 ms a cycle
→ 2.23 ms of work per ask. `tests/test_win32_fake.py` reproduces that number on this machine
(`test_the_rigs_56_asks_a_second_is_one_tick_plus_the_loops_own_work`: **56.1 asks a second**, and the
same 56.1 for floors of 1, 2 and 4 ms).

### 3.2 What the loop guarantees, and what it does not

* **At 37 Hz it is fine, and at the rig's measured rate it lost nothing.** The rig's two arms recorded
  19,033 rows / 467.9 s and 18,776 / 466.7 s — 40.7 and 40.2 rows a second — against 56 asks a
  second. A 56-ask loop samples a 40 Hz source about 1.4 times per frame.
* **At 60 Hz it is not enough.** 56 < 60: the loop can be asking 17.86 ms apart while the game
  publishes every 16.67 ms, and a sequence number that is replaced between two asks is never seen.
  The test that failed (`test_frame_cost.py:230`, "56 asks a second: the loop stopped listening")
  is the one place this showed up, and it is the honest measure of the *unraised* case.
* **Nothing in the loop can say it cannot keep up.** `_poll_period` returns a number; there is no
  counter of missed sequence numbers and no report of the achieved rate. The rule the specification asks for
  ("at least the game's rate, **or** the loop must say it cannot keep up") needs one of the two.

### 3.3 Three levers, and the tree has already written this one down

`docs/reference/timing.md` is the project's own research on exactly this and it is worth reading before
the rule changes: **C10** (the tick, `timeBeginPeriod`'s 2004 change and its Windows 11 caveat),
**C11** (`CreateWaitableTimerExW` with `CREATE_WAITABLE_TIMER_HIGH_RESOLUTION`), **D3** ("poll faster
than the writer and de-duplicate", 4 ms for a 60 Hz writer, and *"do not call `timeBeginPeriod`: it
does not improve the counter and costs system-wide power/scheduler behaviour"*) and **D4** (the
arithmetic of what a 10–16 ms tick does to a 16.667 ms sleep: 50 Hz, 83 % of the frames observed).
This section does not overrule any of that; it puts a number on what the harness can and cannot show.

| lever | asks a second at a 1 ms floor | what it costs | what the harness shows |
|---|---|---|---|
| nothing (the shape at v0.3.25, `Event.wait(1 ms)`) | **56.1** | nothing | `1/(tick + 2.2 ms)`; the floor is irrelevant (§3.1) |
| `timeBeginPeriod(1)` (`ingest/ams2/native.py:_raise_timer_resolution`) | **312.5** | the tick is raised for this process (global before Win10 2004, per-caller after; a *window-owning* process that is occluded on Windows 11 is not guaranteed it) | `tick_s` changes, so every wait does; `timer_raised == [1]` |
| `CreateWaitableTimerExW(CREATE_WAITABLE_TIMER_HIGH_RESOLUTION)` (timing.md C11) | **312.5** | per-handle; no system setting touched | `timer_raised == []`, `tick_s` unchanged — but **not** the expiry jitter, which only the rig can measure (C11's "driver must confirm") |
| `Sleep(0)` / `SwitchToThread()` as the back-off | unbounded, at 100 % of a core | steals CPU from the game — the one thing a recorder must not do | `wait(0)` costs 0 |

The honest recommendation for `ingest/service.py` is the tree's own: keep de-duplicating on the
sequence number, and if the floor must be below a tick, wait on a high-resolution timer handle rather
than on `Event.wait` — because `Event.wait` and `time.sleep` are `WaitForSingleObjectEx`/`Sleep` with a
millisecond timeout and cannot use C11 at all. `timeBeginPeriod(1)` is the cheap half-measure already
in the tree; it works for the native source and is not a fix for timestamp accuracy (C10's last
quotation). Whichever is chosen, the loop must be able to *say* that it is behind: a count of asks,
of frames, and of sequence numbers skipped, reported once a session.

`FakeWindows` models all four (`waitable_timer=True`, `winmm.timeBeginPeriod`, `wait(0)`), so a rule
can be measured here before it is measured on the rig — and the two rates it produces (56.1 and 312.5)
are the ones to look for in the rig's log.

## 4. Smaller findings, each with its fix in view

* **`ingest/facts_worker.py:_go_idle`**: `GetCurrentThread()` has no `restype`, so the fallback asks
  about `0xFFFFFFFE` and is refused (`ERROR_INVALID_HANDLE`); `SetThreadPriority` has no `argtypes`.
  The harness shows it. Fix: declare both, and prefer the specification's fallback (read back, then
  `IDLE_PRIORITY_CLASS`) over a thread mode the report cannot describe.
* **`ingest/ams2/native.py:_raise_timer_resolution`**: `ctypes.windll.winmm` (no `use_last_error`), no
  `argtypes`/`restype`, return value dropped, exception swallowed. Fix: `WinDLL("winmm",
  use_last_error=True)`, `timeBeginPeriod.argtypes = (UINT,)`, check `TIMERR_NOERROR` (0), and put
  the answer somewhere a log can see (the same `priority_report` line would do).
* **`ingest/recorder.py:919` / `core/warm.py:323`**: `CREATE_NO_WINDOW` is *ignored* when combined
  with `DETACHED_PROCESS` (MSDN, Process Creation Flags: *"This flag is ignored if the application is
  not a console application, or if it is used with either CREATE_NEW_CONSOLE or DETACHED_PROCESS"*).
  Harmless, but the comment reads as if both do something; `DETACHED_PROCESS` alone is the one that
  matters. Neither flag guarantees the class: a job with `JOB_OBJECT_LIMIT_PRIORITY_CLASS` overrides
  it (§2.3), which is another reason the read-back has to be reported.
* **`ingest/dump_shm.py`**: `time.sleep(0.002)` between polls is a 15.6 ms wait on its target
  platform; it is a diagnostic, and its `--seconds` then means "a few dozen snapshots", not
  "5 s at 2 ms". Worth a sentence in its help text, not a change.
* **`core/csvio.py`**: the one place in the tree whose Win32 call is written exactly as MSDN shows —
  `restype` a `HANDLE`, full `argtypes`, `INVALID_HANDLE_VALUE` masked to 64 bits, `get_last_error()`
  turned into an `OSError` with the number, `CloseHandle` on every failure path. `wintypes.DWORD` is
  `c_ulong` (8 bytes) off Windows, but these declarations only run where it is 4.
* **`ingest/lock.py` / `installer/f6_windows_probe.py`**: `msvcrt.locking` acts at the current file
  position, Windows locks are mandatory, and an `UnlockFile` with nothing locked *raises*. The code
  seeks before both the lock and the unlock and every release path tolerates being run twice; the
  probe exists precisely so that "documented" can become "measured".
* **`os.replace`** (`analysis/*`, `core/manage.py`, `laps/columns.py`): on Windows this is
  `MoveFileEx(REPLACE_EXISTING)` and fails with `ERROR_ACCESS_DENIED` (reported as `PermissionError`,
  `WinError 5`) while another handle holds the target without `FILE_SHARE_DELETE` — Explorer's
  preview pane and Defender both can. `core.session._replace_with_retry` (20 × 20 ms) covers it, and
  `installer/f6_windows_probe.py` check 5 measures it; `in_place=False` keeps `raw.csv.gz` from being
  overwritten in place when the retries run out.
* **`ingest/convert.py:default_backup_root`**: `%LOCALAPPDATA%\sim-coach-backups` on Windows, and the
  rig's default is exactly that — the v0.3.25 test that expected `.sim-coach-backups` was the thing
  out of step (another item). Nothing Win32 about it.
* **`tests/memprobe.py`**: read it before writing any new Win32 call in a test. It is this project's
  own account of what the truncated pseudo handle costs and it does the opposite of everything #5/#6
  get wrong.

## 5. What is not verified here

Nothing in this document was run on Windows. The open items, each with the command or test that would
close it:

1. **Did v0.3.25's `facts_worker` child really enter background mode?** Run in the child, after
   `_go_idle()`: `SetPriorityClass(h, PROCESS_MODE_BACKGROUND_END)` and print its result and
   `ctypes.WinError(ctypes.get_last_error())`; print `GetPriorityClass(h)` too. §2.1 predicts 1 and
   `0x20`. This is one line and it settles the rig's question.
2. **The memory and I/O halves.** `GetProcessInformation(h, ProcessMemoryPriority, …)` before and
   after `…_BEGIN` — MSDN does not state the mapping, so measure it (expected 5 → 1).
3. **The ask rate on a *raised* timer.** The harness says 312 a second at a 1 ms tick with 2.2 ms of
   work. The rig's own number for that case is missing: `test_frame_cost.py:230` runs the
   synthetic adapter, which never calls `timeBeginPeriod`. A test or a drive that raises the tick
   first would show whether the native source's 56 was 56 all along or 300.
4. **Whether Windows 11's occluded-window rule bites the recorder.** MSDN's `timeBeginPeriod` note is
   about *window-owning* processes. The recorder owns no window; confirm that whatever starts it
   (`simcoach.bat`, `start.bat`, a shortcut) does not either, or that the tick stays 1 ms while
   AMS2 is in the foreground (measure `Event.wait(1 ms)` in the loop and print the achieved rate).
5. **The job-object question** (§2.3) on the rig: `IsProcessInJob` for both windows and the two
   workers.
6. **`core/warm_worker.py`'s idle priority** — the code fix is separate; the measurement that it took is
   the same `…_END` probe, and the sweep's own log line should carry the reported class.

7. **The process walk (v0.3.29, row 24): does `CreateToolhelp32Snapshot` answer in milliseconds on
   the rig, and does the worker's tree have one process in it?** `python -m pytest
   tests/test_no_window.py -q -k "walk or process or no_window" -s` prints
   `the walk: {'root': …, 'rows': …, 'pids': …, 'seconds': …, 'error': None}` for the live-child test
   (expect `seconds` well under 0.25 and `error: None`) and, for each worker,
   `processes {<pid>: 'python.exe'} … walk {…}`. **Expect:** one entry, `python.exe`, no
   `venvlauncher`/redirector, `seconds` in single-digit milliseconds. If it reads `{}` instead, the
   `error` field is the whole answer (5/`ERROR_ACCESS_DENIED`, 24/`ERROR_BAD_LENGTH` after the retry,
   or `Process32NextW`'s code) and the number belongs in the report. This is the one item here that a
   Linux machine can *almost* settle: `core/warm.py` answers the same question from `/proc` here, so
   the closure (root + descendants, transitive) is already measured; only the Toolhelp half is the
   rig's.
8. **`core/warm.py`'s structure on the rig's interpreter.** `python -c "import ctypes; from core
   import warm; print(ctypes.sizeof(warm.PROCESSENTRY32W))"` must print **568** in the rig's 64-bit
   Python 3.12 (556 in a 32-bit one). If it does not, the `_fields_` table and the header disagree and
   every tree the walk answers is wrong — the test asserts the same numbers here, on a 64-bit Linux
   interpreter, so a difference would be the interpreter's, not the header's.

## 6. Using the harness

```python
from test_win32_fake import (FakeWindows, ASK_COST_S, WIN_TIMER_TICK_S, PROCESS_MODE_BACKGROUND_BEGIN,
                             idle_with_a_report, read_class_the_rigs_way)

windows = FakeWindows(handles_are_declared=False)      # the v0.3.25 shape, truncation and all
report = idle_with_a_report(windows.kernel32, lambda: windows.last_error)
print(report, windows.priority_calls())
```

`FakeWindows(...)` knobs: `tick_s`, `priority_class`, `background`, `job_limits_priority`,
`set_priority_result`/`set_priority_error`, `time_begin_period_result`, `handles_are_declared`.
Read back: `clock`, `wakes`, `waits`, `calls`, `priority_calls(name)`, `timer_raised`,
`timer_released`, `last_error`, and `asks_per_second(period_for_each_ask)`.

It is a model of the *platform*, not of this tree's code: a test that passes against it proves the
rule ("this many asks per tick", "this class asked for and read back", "this call refused with this
error") and nothing about the rig's Windows.
