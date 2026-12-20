"""The one place Sim Coach starts a process: no console, no focus, on any platform (v0.3.28).

The driver's rule, now first among equals: **Sim Coach never shows a window or takes the focus while
the game runs** — on track, in the pits or paused. It is first because two releases of "the game freezes
at the lap line" were diagnosed as disk contention and the real cause was a console window: every
freeze the rig recorded carries `paused_frames` (80–117 at ~630 m, then 336 and 111 in the pit lane),
and a window that takes the foreground makes AMS2 pause itself. The rig's
v0.3.27 check of 2026-12-06 says it in one line: the pit-lane and pause stops were
*"gone, but only with the rig's L22"*.

**Why `sys.executable` is the wrong file to start on Windows.** In a venv `sys.executable` is
`<venv>\\Scripts\\python.exe`, and on Windows that is not an interpreter: it is CPython's *venv
redirector* (`PC/launcher.c`, `VENV_REDIRECT`), which reads `pyvenv.cfg` and then starts the real
`python.exe` with

    SetEnvironmentVariableW(L"__PYVENV_LAUNCHER__", argv0);   /* smuggle our original path through */
    CreateProcessW(NULL, cmdline, NULL, NULL, TRUE, 0, NULL, NULL, &si, &pi);

— `dwCreationFlags = 0`, with the environment inherited (CPython 3.12.8, `PC/launcher.c` lines 1956
and 810). `CREATE_NO_WINDOW | DETACHED_PROCESS` reach the *redirector* and stop there, because it
passes no flags of its own; the real `python.exe` is a console program started with none, so Windows
gives it a fresh console window, that window takes the foreground, and the game pauses. The rig
proved it in forty lines (`rig-flash-test.py`: the same stand-in through the launcher shows a visible
window and moves the foreground; the base `python.exe` with the same flags opens nothing at all).

**What this module does instead** — the rig's L22, in one place. Start the real interpreter and tell
it where the venv is, which is exactly what the redirector would have done, without the redirector:

* `sys._base_executable` (the real `python.exe`) is started **with the flags**, so
  `DETACHED_PROCESS` reaches the console program itself and it is never given a console (MSDN on
  `CREATE_NO_WINDOW`: it *"is ignored if … used with either `CREATE_NEW_CONSOLE` or
  `DETACHED_PROCESS`"* — the detached flag is the one that acts, and it is also what keeps the worker
  alive when the app's own console closes, which is why this tree has always passed it);
* `__PYVENV_LAUNCHER__ = <venv>\\Scripts\\python.exe` in the child's environment makes CPython's
  `getpath` set the child's `sys.executable` to the venv python, take `sys._base_executable` from the
  image it is really running, and read `pyvenv.cfg` next to that path — so `sys.prefix` is still the
  venv and `import numpy` still works (`Modules/getpath.py` 3.12, `ENV___PYVENV_LAUNCHER__`, lines
  302–320 and 344–360). This is the redirector's own trick, used without the redirector;
* nothing else changes: same flags, same argv, same `cwd`, same `DEVNULL`, no pipe, no wait.

The rig proved the whole thing end to end: with L22 a real drive kept AMS2 in the foreground from
02:40:43 to 02:52:43 while the worker ran four times (gate `pit`, and `paused` in SimHub), and the
driver's verdict was *"the fix went well"*. **No Windows run has happened for this file**:
`tests/test_no_window.py`'s Windows half is the run the rig owes, and it skips here naming what it
must show.

Two spawn sites use this module — `ingest.recorder._spawn_worker` and `core.warm.spawn_worker` — and
`SPAWNS` below is every other place the app can start a process, with the verdict. The inventory half
of `tests/test_no_window.py` re-derives that table from the source, so a new `subprocess` spawn in
`core/ ingest/ laps/ analysis/ installer/` cannot appear without a verdict here — and it keeps the
suite's own spawns in a table of its own (a test may start python; the app may not start it loosely). That is the shape of
`tests/test_win32_audit.py`'s inventory, and for the same reason: a spawn that is not judged is a
window nobody looked for.
"""

from __future__ import annotations

import os
import sys
from typing import Any, Callable, Sequence

#: The three flags `ingest.recorder._spawn_worker` and `core.warm.spawn_worker` have always passed, in
#: one place now so the two cannot drift (two copies is how the last two releases' Win32 bugs happened).
#: `IDLE_PRIORITY_CLASS` is the CPU half only — the child finishes the job with
#: `SetPriorityClass(..., PROCESS_MODE_BACKGROUND_BEGIN)` as its first act (`ingest/facts_worker.py`),
#: and this stays so a child that fails to raise itself is still at idle CPU, never at normal.
IDLE_PRIORITY_CLASS = 0x00000040
CREATE_NO_WINDOW = 0x08000000          # ignored when combined with DETACHED_PROCESS; see the docstring
DETACHED_PROCESS = 0x00000008          # no console at all — the flag that actually acts
NO_WINDOW_FLAGS = IDLE_PRIORITY_CLASS | CREATE_NO_WINDOW | DETACHED_PROCESS

#: `CREATE_NO_WINDOW` on its own, for a console program the app **waits on** and reads the output of.
#: `core.second_screen.make_certificate` runs `openssl` that way. The flags above are the wrong shape
#: for it: `CREATE_NO_WINDOW` is *ignored* when combined with `DETACHED_PROCESS` (the note at
#: `CREATE_NO_WINDOW` above), a detached child is one nobody waits on, and `IDLE_PRIORITY_CLASS` would
#: turn a one-second `openssl` into five. What is kept is the half the driver's rule is about: on
#: Windows `openssl.exe` is a console program, and a console child started without this flag gets a
#: console window of its own — a window can take the foreground, and AMS2 pauses itself when it does.
CONSOLE_HIDDEN = CREATE_NO_WINDOW


def hidden_console_flags() -> int:
    """`CONSOLE_HIDDEN` where a console window could appear, `0` where there is no such thing.

    `0` is not a placeholder: `subprocess` takes `creationflags=0` on every platform, so one call site
    reads the same on both and the value that matters is decided in one place.
    """
    return CONSOLE_HIDDEN if os.name == "nt" else 0

#: The variable the venv redirector sets before it starts the base interpreter (`PC/launcher.c`), and
#: the one CPython's `getpath` reads to decide that this process is running in a venv.
LAUNCHER_VARIABLE = "__PYVENV_LAUNCHER__"

#: A sentinel for "the caller did not say", so `None` means "there is no such thing here".
_UNSET: Any = object()


class NoSafeInterpreter(OSError):
    """No interpreter can be started without risking a console window, so none is started.

    An `OSError` on purpose: both spawn sites already catch that (a spawn that cannot happen costs a
    slow page, never a lap) and the message reaches `session.json`'s `warnings` or `LAST_SPAWN`. The
    case is a venv whose `pyvenv.cfg` names a base `python.exe` that is not there: the redirector
    would fail on it too (its own `RC_NO_PYTHON`), so nothing is lost but the noise of a window.
    """


def _same_program(first: str, second: str) -> bool:
    """Are these two Windows paths the same file? On NTFS neither case nor the separator counts.

    Deliberately not `os.path.normcase`: that is the Windows answer on the machine the decision runs
    on, and the identity function on the machine this is tested on — and the branch that matters never
    runs there. Comparing case-folded, backslash-separated paths is the Windows rule on both.
    """
    return str(first).replace("/", "\\").casefold() == str(second).replace("/", "\\").casefold()


def resolve(*, python: str | None = None, base: Any = _UNSET,
            exists: Callable[[str], bool] | None = None,
            on_windows: bool | None = None) -> dict[str, Any]:
    """Which interpreter a child should start, and why — `{"executable", "why", "launcher", "note"}`.

    `why` is one of

    * `"posix"` — not Windows: the venv's `python` is a symlink to the real interpreter, nothing is
      spawned to run it, so there is no window to make and nothing is substituted;
    * `"base"` — Windows, and `sys.executable` is already the real interpreter (`sys._base_executable`
      is absent, empty or the same file), which is the case on a non-venv install;
    * `"venv-launcher"` — Windows, and `sys.executable` is a venv redirector: start
      `sys._base_executable` instead and put `__PYVENV_LAUNCHER__` in the child's environment.

    Raises `NoSafeInterpreter` when the redirector's target is missing, because then the only
    remaining choice is the process that makes the window.

    The four keyword arguments exist so a Linux machine can drive the Windows decision (and so
    `tests/test_no_window.py` can fake a `sys`); every caller in the tree passes none of them and
    gets the live answer.
    """
    python = sys.executable if python is None else python
    if on_windows is None:
        on_windows = os.name == "nt"
    if not on_windows:
        return {"executable": python, "why": "posix", "launcher": None,
                "note": "not Windows: the venv's python is a symlink, not a redirector"}
    base = getattr(sys, "_base_executable", None) if base is _UNSET else base
    if not base or _same_program(base, python):
        return {"executable": python, "why": "base", "launcher": None,
                "note": "the interpreter this process runs is the real one: start it directly"}
    exists = os.path.exists if exists is None else exists
    if not exists(base):
        raise NoSafeInterpreter(
            f"the venv launcher {python} starts {base}, which is not there: starting the launcher "
            f"would be a console window and no worker, so nothing is started")
    return {"executable": base, "why": "venv-launcher", "launcher": python,
            "note": f"the venv python {python} is a redirector: start {base} and name the venv"}


def child_environment(decision: dict[str, Any],
                      environ: dict[str, str] | None = None) -> dict[str, str] | None:
    """The child's environment, or `None` for "inherit ours unchanged".

    Only the redirector case adds anything: `__PYVENV_LAUNCHER__` pointing at the venv python, so the
    base interpreter we started sets `sys.executable` and `sys.prefix` the venv's way. A full copy of
    the environment is passed with it (`Popen(env=...)` replaces, it does not merge), which is what
    the redirector does too — it passes `NULL` and the child inherits.
    """
    launcher = decision.get("launcher")
    if not launcher:
        return None
    env = dict(os.environ if environ is None else environ)
    env[LAUNCHER_VARIABLE] = str(launcher)
    return env


def launch(module: str, *args: Any, **resolved: Any) -> dict[str, Any]:
    """Everything `subprocess.Popen` needs to start `python -m <module> …` with no window.

    Returns `argv`, `env` and `creationflags` beside `resolve()`'s own keys, so a caller merges two
    values and a report can show the rest: `{"executable": …, "why": …}` is the answer the specification
    asks for, and `describe()` turns it into the sentence for a report or a `session.json` warning.
    """
    decision = resolve(**resolved)
    argv = [str(decision["executable"]), "-m", str(module)] + [str(arg) for arg in args]
    plan: dict[str, Any] = dict(decision)
    plan["argv"] = argv
    plan["env"] = child_environment(decision)
    plan["creationflags"] = 0 if decision["why"] == "posix" else NO_WINDOW_FLAGS
    return plan


def launch_argv(*argv: Any, **resolved: Any) -> dict[str, Any]:
    """The same plan for a child that is not `-m module` — `-c <code>`, a script path, a probe.

    The app itself only ever starts a module; this exists so a test — including the one the rig runs —
    can start a python *the same way the app would* and look at what it got, instead of typing
    `sys.executable` again and re-opening the window this module exists to close.
    """
    decision = resolve(**resolved)
    plan: dict[str, Any] = dict(decision)
    plan["argv"] = [str(decision["executable"])] + [str(arg) for arg in argv]
    plan["env"] = child_environment(decision)
    plan["creationflags"] = 0 if decision["why"] == "posix" else NO_WINDOW_FLAGS
    return plan


def launch_program(argv: Sequence[str]) -> dict[str, Any]:
    """The plan for a console program that is not this interpreter — Windows' own PowerShell voice.

    The same question `launch()` answers for a Python worker, asked of a program that is itself a
    console executable (`powershell.exe`, the voice helper of `core.spoken_cues`). There is no venv
    redirector to step around: the program is the program, so `CREATE_NO_WINDOW` alone is what
    keeps a console window from appearing — and a window can take the foreground, which makes
    AMS2 pause itself. `DETACHED_PROCESS` is not passed: it is ignored next to
    `CREATE_NO_WINDOW`, and the caller hands the helper pipes for the cue sentences, so it is
    started in the foreground of nobody, attached to those pipes. The environment is inherited
    (`env=None`) and nothing here starts anything: the caller calls `subprocess.Popen`.
    """
    parts = [str(part) for part in argv]
    if not parts:
        raise ValueError("a program needs at least its executable")
    return {"executable": parts[0], "why": "program", "launcher": None,
            "note": "a console program started with CREATE_NO_WINDOW: no console window",
            "argv": parts, "env": None, "creationflags": hidden_console_flags()}


def describe(plan: dict[str, Any]) -> str:
    """One sentence naming the interpreter that was started and why — for a report, not a page."""
    return f"{plan.get('executable')} ({plan.get('why')}): {plan.get('note')}"


#: Every place in the app that can start a process, and the verdict. `helper` — builds its argv, env
#: and flags with `launch()` in this module. `by-hand` — a tool a person runs at their own prompt, on
#: no recording path, so a window it opened would be one they asked for. `browser` — the page's own
#: URL handed to the driver's default browser, which takes the focus on purpose and is the driver's to
#: allow or not. Checked against the tree by `tests/test_no_window.py`: a file that starts a process
#: and is not in this table fails there, so does a file that reads
#: `sys.executable`/`sys._base_executable` and is not this module, and so does a browser anywhere but
#: `core.serve.main`.
SPAWNS: dict[str, str] = {
    "core/career.py": "helper — `start_build` starts `core.career_worker` when the Career page is opened "
                      "before its snapshot for the pool on disk exists; detached, no pipe, no wait",
    "core/leaderboard.py": "helper — `start_build` starts `core.leaderboard_worker` when the "
                           "leaderboard page is opened before its snapshot for the pool on disk "
                           "exists; detached, no pipe, no wait",
    "core/phone_report.py": "helper — `build_elsewhere` starts `core.phone_report_worker` when a phone "
                            "asks for a drive report that is not kept yet",
    "core/warm.py": "helper — `spawn_worker` starts `core.warm_worker` at the app's start-up",
    "ingest/recorder.py": "helper — `_spawn_worker` starts `ingest.facts_worker` at the lap line, "
                          "at a pause and at the session end: the spawn the rig's freeze came from",
    "ingest/tools/regen_offsets.py": "by-hand — `curl` and `gcc` from the maintainer's shell to "
                                     "regenerate `ingest/ams2/offsets.py`; not imported by the app",
    # v0.3.28: added after the win32 audit's own question — "is every process the app can start in the
    # table?" — was asked of this module in review. The table judged `subprocess` and `sys.executable`
    # and could not see this one, which is the only spawn in the tree that is *meant* to take the
    # focus. It stays as it is: on Windows `webbrowser.open` is `ShellExecuteW` on the page's URL, the
    # browser brings its own window forward whatever `nShowCmd` says, and that is acceptable **because
    # it runs in `main()`, on a person's act** — the driver starting or restarting Sim Coach — and only
    # when `--no-browser` is not passed (`start.bat` hands its arguments through). Whether the page
    # should stop opening itself is the driver's decision, not this release's.
    "core/serve.py": "browser — `main()` opens the page in the default browser at start-up, on a "
                     "person's act, unless `--no-browser`; unchanged in v0.3.28",
    # v0.3.32: the https route's certificate. The app never calls it — `make_certificate` is the one
    # command in `docs/reference/second-screen-and-ddu.md`, run when the driver asks for a secure
    # context — and it is spawned with `no_window.CONSOLE_HIDDEN` (`CREATE_NO_WINDOW`) so that running
    # it while AMS2 is up cannot put a console window in front of the game.
    # 2026-12-15: the footer's Second screen button and the pairing page on this PC. The driver asked
    # for the live page as a window of its own (it had opened as a tab, from the pairing page's address
    # link), so the app starts the browser with `--app=<live address>`. Like the page at start-up, it
    # takes the focus on purpose and only on a person's act: the driver's click on the app's own page
    # or on the pairing page on this PC, never a request path of the recorder, the warm-up or a worker.
    "core/second_screen.py": "browser — `open_app_window` starts Chrome or Edge with `--app=` on the "
                             "driver's click of the footer's Second screen button or of the pairing "
                             "page on this PC, detached from the app's console; by-hand — `make_certificate` runs `openssl` to mint the "
                             "certificate the https listener finds; nothing in the app calls it, and "
                             "it carries `no_window.CONSOLE_HIDDEN` so it cannot show a console window",
    # v0.4.10: the spoken cue voice. One `powershell.exe` helper per app run, started only when
    # the driver switches spoken cues on, through `launch_program` (CREATE_NO_WINDOW alone, never
    # DETACHED_PROCESS): a console program that is not this interpreter, with pipes for the cue
    # sentences and a hidden window, so it cannot take the foreground from the game.
    "core/spoken_cues.py": "program — `WindowsSpeaker` starts `powershell.exe` (System.Speech) "
                           "through `no_window.launch_program`; no console window (CREATE_NO_WINDOW), "
                           "started only when spoken cues are switched on and closed when they are "
                           "switched off or the app stops",
}
