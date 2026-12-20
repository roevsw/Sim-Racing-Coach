"""G56/v0.3.28 — no window, no focus, for every process the app starts.

Two releases of "the game freezes at the lap line" were diagnosed in this tree as disk contention. The
rig proved that wrong on 2026-12-06: every freeze it recorded carries `paused_frames` (80–117 at
~630 m in v0.3.25; 336 and 111 in the pit lane in v0.3.26), and the cause is a **console window**.
`ingest/recorder.py` and `core/warm.py` started their workers with `sys.executable`, which in a venv is
CPython's *redirector*: `CREATE_NO_WINDOW | DETACHED_PROCESS` stop at the redirector, and the real
`python.exe` it starts — `CreateProcessW(..., dwCreationFlags = 0, ...)`, `PC/launcher.c` — is a
console program given no flags, so Windows hands it a fresh console, that console takes the foreground,
and AMS2 pauses itself. With the rig's L22 (start the base interpreter and name the venv in
`__PYVENV_LAUNCHER__`) a real drive kept AMS2 in the foreground from 02:40:43 to 02:52:43 while the
worker ran four times.

Four things are pinned here:

1. **the decision** — `core.no_window.resolve()` starts the base interpreter exactly when
   `sys.executable` is a redirector, names the venv in the child's environment, and refuses to start
   the redirector at all when its base is missing (the window, not the worker, is the thing to avoid).
   This machine is neither Windows nor a venv (`sys.executable == sys._base_executable`), so the
   Windows branch is driven here with `resolve()`'s keyword arguments and with a fake `sys`;
2. **the two spawn sites** start what the helper picked — argv, environment and `creationflags` —
   proved with a `Popen` that starts nothing;
3. **the inventory** — every `subprocess` spawn in the app is in `core.no_window.SPAWNS` with a
   verdict, no file outside the helper reads `sys.executable`, and no spawn anywhere passes a
   `creationflags` to `sys.executable`: that pair *is* the fault this release is about, because the
   flags stop at the redirector. `tests/` has its own table, checked the same way;
4. **the Windows half** — the rig's `rig-flash-test.py` model: start each worker exactly as the app
   does, then assert that no visible top-level window belongs to its process tree and that
   `GetForegroundWindow` did not change. It skips here, and its skip reason is what the rig must show.

Nothing in this file claims Windows works. The two Windows tests are the run the rig owes.
"""

from __future__ import annotations

import ast
import ctypes
import json
import os
import pathlib
import subprocess
import sys
import time

import pytest

from core import no_window
from core import warm
from core.contract import Frame, SessionMeta
from ingest import recorder as recorder_mod
from ingest.recorder import Recorder
from laps import columns as lap_columns

ROOT = pathlib.Path(__file__).resolve().parents[1]

#: What the rig's machine looks like: the venv's python is the redirector, the base one is the real
#: interpreter `pyvenv.cfg`'s `home` points at. Both are strings, because the decision is about
#: *paths*; neither needs to exist for it to be judged (`exists=` is what says so).
VENV_PYTHON = r"C:\sim-coach\.venv\Scripts\python.exe"
BASE_PYTHON = r"C:\Users\driver\AppData\Local\Programs\Python\Python312\python.exe"

#: The spawn functions `subprocess` exposes, by the name a call site uses.
SPAWN_CALLS = frozenset({"Popen", "run", "check_output", "check_call", "call"})

#: The other ways a python process starts one, which a scan for `subprocess` cannot see. `webbrowser`
#: is the one that matters: on Windows it is `ShellExecuteW` on the page's URL, so it starts the
#: driver's browser — a window that comes to the foreground by design. `core/serve.py:main` is the
#: only place allowed to, and `test_the_page_is_opened_once_at_start_up_and_nowhere_else` is why the
#: rest of this table has to exist: a page that opened a browser while the game ran would be the
#: freeze this release is about, with the app's own name on it.
PROCESS_STARTERS: dict[str, frozenset[str]] = {
    "webbrowser": frozenset({"open"}),
    "os": frozenset({"startfile", "system", "popen", "spawnl", "spawnv", "spawnve", "posix_spawn"}),
    "asyncio": frozenset({"create_subprocess_exec", "create_subprocess_shell"}),
    "multiprocessing": frozenset({"Process", "Pool"}),
}

#: ...and the Win32 entry point a `ctypes` call would reach for (`webbrowser` itself uses it).
CTYPES_STARTERS = frozenset({"ShellExecuteW", "ShellExecuteA", "CreateProcessW", "CreateProcessA",
                             "WinExec"})

#: Every test file that starts a process, and the verdict (the app's own table is
#: `core.no_window.SPAWNS`; this is the suite's, and the rig counted *five* windows from the suite in
#: its last hour, so a new one is a decision). **A plain spawn is not window-free by construction**: it
#: has no `creationflags`, so on Windows the venv redirector hands its child the console *pytest*
#: already owns and nothing new is created — which is only true while pytest runs in a console. Give a
#: spawn the helper if it has to be window-free on its own; that is what the app's two do.
TEST_PYTHON_SPAWNS: dict[str, str] = {
    "tests/test_encoding.py": "plain `run`, no flags: a child writes a probe file so this file can "
                              "read back what it wrote in a given encoding",
    "tests/test_empty_folder_delete.py": "plain `Popen`, no flags: a child holds a folder's "
                                         "`session.json` open while the close tries to delete it",
    "tests/test_folder_lock.py": "plain `Popen`/`run`, no flags: a second holder of the folder claim, "
                                 "and the script it starts takes the lock itself",
    #: v0.3.34: the covering-list/smoke-set proof runs pytest as a child **twice** (serial and with
    #: workers) and compares the answers — a test measuring the selection, so it starts a python the way
    #: `tools/rig_set.py` does, with no window question to answer: a test process may start a process.
    "tests/test_parallel_selection.py": "plain `run` of pytest itself, no flags: the serial arm and the "
                                        "`-n` arm of one selection, compared by junit answers",
    "tests/test_g54_page_visit.py": "through the app (`warm.spawn_worker`), so it is the helper's "
                                    "spawn and this file reads `/proc/<pid>/cmdline` of the real child",
    "tests/test_g56_stats.py": "plain `run`, no flags: a child is killed mid-block so the stats after "
                               "a kill can be read",
    "tests/test_g56_windows.py": "plain `run`, no flags: the priority probe, Windows-only",
    "tests/test_g56_freeze.py": "`_arm`'s worker goes through `core.no_window.launch`; the "
                                   "stand-in and the hogs are plain `Popen` with no flags, and a separate change owns "
                                   "the rest of the file's spawns",
    "tests/test_memory.py": "plain `run`, no flags: a child measures its own memory",
    # v0.4.3: the overlay plugin's installer test runs `cmd /c install-overlays.bat` on Windows only —
    # cmd is a console program like any other batch host, it inherits the console pytest already owns
    # and it is never started with a window flag.
    "tests/test_overlay_plugin.py": "plain `run` of cmd.exe, Windows only, no flags: the copy loop of "
                                    "install-overlays.bat is the subject, and cmd inherits pytest's console",
    # the overlay checker in a child whose stdout is cp1252: a console-encoding probe, not a window
    "tests/test_windows_tools.py": "plain `run`, no flags: a child runs tools/overlay/ncalc.py --check "
                                   "with PYTHONIOENCODING=cp1252 to prove the arrow prints on a cp1252 console",
    "tests/test_memprobe.py": "plain `run`, no flags: the same, through `tests/memprobe.py`",
    "tests/test_names.py": "plain `run`, no flags: one child per name question",
    # v0.3.34: the certificate tests run `openssl` — the app's own `make_certificate` command, made the
    # way the how-to tells the driver to, plus v0.3.33's command to prove the report catches it. Both are
    # spawned with `no_window.hidden_console_flags()`, because `openssl.exe` is a console program on
    # Windows; a test that skipped the flag could put a console window in front of the game.
    "tests/test_second_screen.py": "through `core.second_screen.make_certificate` and one plain `run` "
                                   "of `openssl req`, both with `hidden_console_flags()`",
    "tests/test_page_scripts.py": "plain `run`, no flags: a page's inline script is run by node",
    # the parallel work: two listeners in two processes, which is the proof that two workers
    # cannot be given the same port. A plain `Popen` of this interpreter with no flags — the child
    # starts `core.second_screen`, prints its port and sleeps; nothing there can open a window, and
    # the child is always terminated in a `finally`.
    "tests/test_ports.py": "plain `Popen`, no flags: two child listeners print the ports the kernel "
                           "gave them, and the parent fetches from both",
    "tests/test_report_memory.py": "plain `run`, no flags: a child builds a report and reports its peak",
    "tests/test_series.py": "plain `run`, no flags: a child answers one series question",
    "tests/test_v0335_store_identity.py": "plain `run`, no flags: a second process adopts the same "
                                          "store at the same moment, which is the two-window start-up",
    "tests/test_v01.py": "plain `Popen`, no flags: a child the folder lock must see as a second holder",
    "tests/test_win32_fake.py": "plain `run`, no flags: the fake kernel32 is exercised in a child so a "
                                "real Windows DLL cannot be loaded by mistake",
    # v0.3.31: the live-page test decodes the NoSleep clip with `ffmpeg` when the machine has it —
    # a probe of a file, not a window; it skips where ffmpeg is absent (the rig has none), and the
    # clip's boxes are asserted either way.
    "tests/test_live_page.py": "plain `run`, no flags: `ffmpeg` decodes the 1 619-byte wake clip to "
                               "prove it is a real MP4, and skips when ffmpeg is not installed",
    "tests/test_no_window.py": "the inventory and the decision; its one real spawn is this "
                               "interpreter, started through `no_window.launch_argv`",
    # v0.3.32: the budget test asks `git` which files the last commit touched — not a Python child,
    # so no interpreter and no window; the mapping itself is the subject, and it skips where the
    # install has no `.git` (the rig's own copy has none).
    "tests/test_suite_budget.py": "plain `run` of `git diff`, no flags: a history question, not a "
                                  "Python child — nothing here can open a window",
    # v0.3.35: the proof that two workers cannot read each other's stores starts a nested
    # `pytest -n 2` of the same `tests/` and reads two report files back from it; its second nested
    # run holds a rule file's date in one worker while the other runs the guard. Plain `run`, no
    # flags: it runs inside pytest, so on Windows the child inherits the console pytest already owns
    # and no new one is created.
    "tests/test_isolation.py": "plain `run`, no flags: two nested `pytest -n 2` runs of this file's "
                               "own inner tests, each worker writing a report file this file reads back",
    # v0.3.34: the two files of the `pytest -n auto` work. Both start children through
    # `tests/children.py`, which is a plain `Popen` with no `creationflags` on Windows (its census is
    # `/proc`'s and is inert there) and `start_new_session` on POSIX — a session, not a window.
    "tests/children.py": "the suite's one spawn helper (`children.spawn`): plain `Popen` with no "
                         "`creationflags` on Windows — its `/proc` census is inert there — and a "
                         "session of its own on POSIX so the orphan guard's kill is complete",
    "tests/test_no_orphans.py": "through `children.spawn` (plain `Popen` on Windows): the children "
                                "that prove the orphan census finds, attributes and kills",
    "tests/test_parallel_claims.py": "through `children.spawn` (plain `Popen` on Windows): the two "
                                     "real `core.warm_worker` sweeps that must not steal a claim",
    # v0.4.4: the tips test runs one child to prove that importing `analysis.tips` loads no server
    # module; a plain `run` with no flags, so the child inherits pytest's console like the rest.
    "tests/test_tips.py": "plain `run`, no flags: a child imports `analysis.tips` and prints "
                             "whether `core.serve` is in `sys.modules`",
}


# ------------------------------------------------------------------------------------------------
# 1. the decision: which interpreter, and why
# ------------------------------------------------------------------------------------------------
def test_a_venv_launcher_is_replaced_by_the_base_interpreter() -> None:
    """The rig's case, and the one that froze the game: `sys.executable` is the redirector.

    The child must be the base `python.exe` — the only console program in the pair, so the only one the
    flags can silence — and it must be told where the venv is, or `sys.prefix` would be the base
    install and `import numpy` would fail. The rig's one-process worker run proved it does not.
    """
    decision = no_window.resolve(python=VENV_PYTHON, base=BASE_PYTHON, exists=lambda _: True,
                                 on_windows=True)
    assert decision["executable"] == BASE_PYTHON
    assert decision["why"] == "venv-launcher"
    assert decision["launcher"] == VENV_PYTHON, "the venv python was not named for the child"
    assert BASE_PYTHON in no_window.describe(decision)

    plan = no_window.launch("ingest.facts_worker", r"sessions\drive", python=VENV_PYTHON,
                            base=BASE_PYTHON, exists=lambda _: True, on_windows=True)
    assert plan["argv"] == [BASE_PYTHON, "-m", "ingest.facts_worker", r"sessions\drive"]
    assert plan["creationflags"] == no_window.NO_WINDOW_FLAGS, (
        "the flags must reach the interpreter that is actually started")
    assert plan["env"][no_window.LAUNCHER_VARIABLE] == VENV_PYTHON


def test_the_child_keeps_the_parent_s_environment_and_gains_only_the_launcher_name() -> None:
    """`Popen(env=...)` *replaces* the child's environment, so the copy has to be complete."""
    environ = {"PATH": r"C:\Windows", "SIMCOACH_FACTS_WORKER": "deferred"}
    decision = no_window.resolve(python=VENV_PYTHON, base=BASE_PYTHON, exists=lambda _: True,
                                 on_windows=True)
    child = no_window.child_environment(decision, environ)
    assert child["PATH"] == environ["PATH"] and child["SIMCOACH_FACTS_WORKER"] == "deferred"
    assert child[no_window.LAUNCHER_VARIABLE] == VENV_PYTHON
    assert environ == {"PATH": r"C:\Windows", "SIMCOACH_FACTS_WORKER": "deferred"}, (
        "the helper changed the caller's own environment")


def test_the_base_interpreter_is_started_as_it_is_when_sys_executable_is_already_it() -> None:
    """A non-venv install: nothing to substitute, and no environment to hand over."""
    decision = no_window.resolve(python=BASE_PYTHON, base=BASE_PYTHON, on_windows=True)
    assert decision["executable"] == BASE_PYTHON
    assert decision["why"] == "base"
    assert decision["launcher"] is None
    plan = no_window.launch("core.warm_worker", on_windows=True, python=BASE_PYTHON, base=BASE_PYTHON)
    assert plan["env"] is None, "an environment was passed where inheriting ours is correct"
    assert plan["creationflags"] == no_window.NO_WINDOW_FLAGS

    #: `sys._base_executable` absent (an interpreter that does not publish it): the interpreter in
    #: hand is the answer, and it is the same one.
    assert no_window.resolve(python=BASE_PYTHON, base=None, on_windows=True)["why"] == "base"


def test_the_same_program_in_another_case_or_separator_is_not_a_redirector() -> None:
    """NTFS does not care about case or which slash was typed, so neither may this decision.

    `os.path.normcase` is the Windows answer and the identity function on Linux — which is where this
    test runs — so the comparison is written for the platform the decision is *about*.
    """
    asked: list[str] = []

    def exists(path: str) -> bool:
        asked.append(path)
        return False

    decision = no_window.resolve(python=r"C:\Sim-Coach\.venv\Scripts\PYTHON.EXE",
                                 base=r"c:/sim-coach/.venv/Scripts/python.exe",
                                 exists=exists, on_windows=True)
    assert decision["why"] == "base", decision
    assert asked == [], "a path that is the same file was looked up on disk anyway"


def test_a_redirector_whose_base_interpreter_is_missing_starts_nothing() -> None:
    """The only other choice is the process that makes the window, so there is no other choice.

    The redirector would fail on a missing base anyway (its own `RC_NO_PYTHON`), so nothing is lost but
    the noise — and the refusal reaches `session.json` as `facts_worker:NoSafeInterpreter`, because
    both spawn sites already catch `OSError`, and a spawn that cannot happen costs a slow page.
    """
    with pytest.raises(no_window.NoSafeInterpreter) as refused:
        no_window.resolve(python=VENV_PYTHON, base=BASE_PYTHON, exists=lambda _: False,
                          on_windows=True)
    assert isinstance(refused.value, OSError), "the spawn sites catch `OSError`; this must be one"
    assert VENV_PYTHON in str(refused.value) and BASE_PYTHON in str(refused.value)


def test_here_the_answer_is_posix_and_the_venv_question_does_not_arise() -> None:
    """This machine: `sys.executable == sys._base_executable`, and the venv's python is a symlink.

    The branch the rig needs cannot be reached on Linux, which is why the tests above drive it with
    arguments and a fake `sys` — and why the honest claim here is "the decision is right", never "the
    window is gone".
    """
    decision = no_window.resolve()
    if os.name == "nt":                                     # pragma: no cover - Windows only
        assert decision["why"] in ("base", "venv-launcher"), decision
    else:
        assert decision["executable"] == sys.executable
        assert decision["why"] == "posix"
        assert decision["launcher"] is None
        assert no_window.launch("ingest.facts_worker")["creationflags"] == 0
        assert sys.executable == sys._base_executable, (
            "this app folder's Python is a venv after all: the fake-sys test below is then the Windows half")


def test_the_decision_reads_this_process_s_own_sys(monkeypatch, tmp_path) -> None:
    """The keyword arguments are for a test; the tree gets the live `sys`, and this proves it.

    `sys.executable` and `sys._base_executable` are replaced with a redirector and a base that really
    exists on this disk, so `resolve()`'s default `exists` is the one that decides.
    """
    base = tmp_path / "python.exe"
    base.write_bytes(b"")
    monkeypatch.setattr(sys, "executable", VENV_PYTHON)
    monkeypatch.setattr(sys, "_base_executable", str(base), raising=False)
    decision = no_window.resolve(on_windows=True)
    assert decision["executable"] == str(base)
    assert decision["why"] == "venv-launcher"
    assert decision["launcher"] == VENV_PYTHON
    monkeypatch.setattr(sys, "_base_executable", VENV_PYTHON, raising=False)
    assert no_window.resolve(on_windows=True)["why"] == "base"


def test_the_child_that_is_started_still_runs_in_this_interpreter() -> None:
    """The other half of L22: a worker that cannot import numpy is not a fix for anything.

    Run for real here, where the plan is "this interpreter, no environment change" — the claim is that
    starting a child through the helper's plan changes nothing about *where* it runs. What the rig
    must add is the Windows half: `sys.prefix` is the venv and `import numpy` succeeds, from a base
    `python.exe` started with `__PYVENV_LAUNCHER__` set.
    """
    plan = no_window.launch_argv(
        "-c", "import json, sys; print(json.dumps({'executable': sys.executable, "
              "'prefix': sys.prefix, 'base': getattr(sys, '_base_executable', None)}))")
    finished = subprocess.run(plan["argv"], env=plan["env"], creationflags=plan["creationflags"],
                              capture_output=True, text=True, encoding="utf-8", timeout=180,
                              check=True)
    child = json.loads(finished.stdout.strip().splitlines()[-1])
    assert child["prefix"] == sys.prefix, (child, sys.prefix)
    assert child["executable"] == sys.executable, (child, sys.executable)


# ------------------------------------------------------------------------------------------------
# 2. the two spawn sites: what the helper picked is what is started
# ------------------------------------------------------------------------------------------------
class _StubProcess:
    """A child that has already exited: the spawn is recorded, nothing runs, nothing waits."""

    def __init__(self, argv, **kwargs) -> None:
        self.argv = list(argv)
        self.kwargs = dict(kwargs)
        self.pid = 4242

    def poll(self):
        return 0

    def wait(self, timeout=None):
        return 0


class _StubSubprocess:
    """What `ingest.recorder.subprocess` / `core.warm.subprocess` is replaced with for one test.

    Replacing the module *in the spawn site*, and not `subprocess.Popen` itself, keeps the fake local:
    another module's spawn in the same session, and subprocess's real constants, are untouched.
    """

    DEVNULL = subprocess.DEVNULL
    calls: list["_StubProcess"] = []

    @classmethod
    def Popen(cls, argv, **kwargs):
        process = _StubProcess(argv, **kwargs)
        cls.calls.append(process)
        return process


@pytest.fixture()
def fake_subprocess():
    _StubSubprocess.calls = []
    return _StubSubprocess


@pytest.fixture()
def canned_plan():
    """A plan that could only come from the helper: a base interpreter, and a venv to name."""
    return {"executable": BASE_PYTHON, "why": "venv-launcher", "launcher": VENV_PYTHON,
            "note": "canned by the test",
            "argv": [BASE_PYTHON, "-m", "ingest.facts_worker"],
            "env": {no_window.LAUNCHER_VARIABLE: VENV_PYTHON, "PATH": r"C:\Windows"},
            "creationflags": no_window.NO_WINDOW_FLAGS}


def _helper_is(canned_plan, module: str):
    """Stand in for `no_window.launch` with `canned_plan`, keeping the real argv for inspection."""
    asked: list[tuple[str, tuple]] = []

    def fake_launch(module_name, *args, **resolved):
        assert module_name == module, module_name
        assert not resolved, (
            f"the spawn site overrode the decision ({sorted(resolved)}): it must take the live one")
        asked.append((module_name, args))
        plan = dict(canned_plan)
        plan["argv"] = [plan["executable"], "-m", module_name, *[str(arg) for arg in args]]
        return plan

    return fake_launch, asked


def _meta() -> SessionMeta:
    return SessionMeta(track="Test Ring", layout="GP", car="F-HIT", car_class="F-HIT",
                       date_utc="2026-01-01T00:00:00Z", game="AMS2", source="synthetic",
                       sample_hz=30.0, track_length_m=4_000.0)


def _feed(recorder: Recorder, rows: int) -> None:
    """A few frames, so a closed recorder has a folder and nothing else."""
    for index in range(rows):
        recorder.add(Frame(t_s=index / 30.0, lap=1,
                           values={"lap_dist_m": 10.0 * index, "speed_kmh": 200.0,
                                   "throttle": 1.0, "brake": 0.0, "gear": 5, "rpm": 6_000.0,
                                   "lap_valid": 1}))


def test_the_recorder_starts_what_the_helper_picked(monkeypatch, tmp_path, fake_subprocess,
                                                    canned_plan) -> None:
    """`_spawn_worker` — the spawn the rig's freeze came from: at the lap line, at a pause, at the end."""
    fake_launch, asked = _helper_is(canned_plan, "ingest.facts_worker")
    monkeypatch.setattr(no_window, "launch", fake_launch)
    monkeypatch.setattr(recorder_mod, "subprocess", fake_subprocess)
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker="now")
    try:
        _feed(recorder, 5)
        recorder._spawn_worker(lap=3)
        worker = recorder._worker
        assert worker is not None, "the recorder did not start a worker at all"
        assert asked and asked[0][0] == "ingest.facts_worker"
        assert worker.argv == [BASE_PYTHON, "-m", "ingest.facts_worker",
                               str(recorder.folder.root), "--lap", "3"], worker.argv
        assert worker.kwargs["env"] == canned_plan["env"], (
            "the child was not told where the venv is: L22 is not in the argv alone")
        assert worker.kwargs["creationflags"] == no_window.NO_WINDOW_FLAGS
        assert worker.kwargs["cwd"] == str(ROOT)
        assert recorder.last_spawn is not None and recorder.last_spawn["why"] == "venv-launcher"
        assert recorder.stats()["worker_interpreter"]["executable"] == BASE_PYTHON, (
            "session.json must show which interpreter ran the worker")
    finally:
        recorder.worker_enabled = False             # the rest of `close()` is not this test's
        recorder._worker = None
        recorder.close()


def test_the_sweep_starts_what_the_helper_picked(monkeypatch, tmp_path, fake_subprocess,
                                                 canned_plan) -> None:
    """`core.warm.spawn_worker` — the first warm-up after an install, the rig's other window."""
    fake_launch, _asked = _helper_is(canned_plan, warm.WORKER_MODULE)
    monkeypatch.setattr(no_window, "launch", fake_launch)
    monkeypatch.setattr(warm, "subprocess", fake_subprocess)
    monkeypatch.setattr(warm, "_WORKER", None)
    monkeypatch.delenv(warm.SETTING, raising=False)
    warm.LAST_SPAWN.clear()
    try:
        child = warm.spawn_worker([tmp_path / "pool"])
        assert child is not None, "the sweep did not start"
        assert child.argv == [BASE_PYTHON, "-m", warm.WORKER_MODULE, str(tmp_path / "pool")], child.argv
        assert child.kwargs["env"] == canned_plan["env"]
        assert child.kwargs["creationflags"] == no_window.NO_WINDOW_FLAGS
        assert warm.LAST_SPAWN["why"] == "venv-launcher"
        assert warm.LAST_SPAWN["executable"] == BASE_PYTHON
    finally:
        warm.LAST_SPAWN.clear()


def test_a_spawn_that_cannot_be_safe_is_a_warning_and_not_a_worker(monkeypatch, tmp_path) -> None:
    """`NoSafeInterpreter` travels the path a failed spawn already travels: a slow page, no crash."""
    def refuse(*_args, **_kwargs):
        raise no_window.NoSafeInterpreter("no base interpreter")

    monkeypatch.setattr(no_window, "launch", refuse)
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker="now")
    try:
        recorder._spawn_worker(lap=1)
        assert recorder._worker is None
        assert "facts_worker:NoSafeInterpreter" in recorder.meta.warnings, recorder.meta.warnings
    finally:
        recorder.worker_enabled = False
        recorder._worker = None
        recorder.close()
    monkeypatch.setattr(warm, "_WORKER", None)
    monkeypatch.delenv(warm.SETTING, raising=False)
    warm.LAST_SPAWN.clear()
    assert warm.spawn_worker([tmp_path]) is None
    assert warm.LAST_SPAWN.get("error") == "NoSafeInterpreter", warm.LAST_SPAWN


# ------------------------------------------------------------------------------------------------
# 3. the inventory: nothing spawns without a verdict
# ------------------------------------------------------------------------------------------------
def _sites(path: pathlib.Path) -> tuple[bool, set[str], set[str], list[int]]:
    """`(reads sys.executable, subprocess calls, other process starters, lines flagging a spawn)`.

    From the source and not from a grep: a grep cannot tell a call from the sentence explaining it, and
    this file's own docstring is full of `sys.executable` (and `tests/test_encoding.py` carries
    `'webbrowser.open(url)'` as a *string*). A *flagged* spawn is one that passes `creationflags`
    while starting `sys.executable` — the exact fault, because the flags stop at the redirector. The
    one thing a scan cannot see is `getattr(sys, "executable")`; there is none in the tree, and a
    reader who adds one has left the shape this test knows how to check.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    reads, calls, launches, flagged = False, set(), set(), []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            owner = node.value
            if (node.attr in ("executable", "_base_executable")
                    and isinstance(owner, ast.Name) and owner.id == "sys"):
                reads = True
            if node.attr in SPAWN_CALLS and isinstance(owner, ast.Name) and owner.id == "subprocess":
                calls.add(node.attr)
            if isinstance(owner, ast.Name) and node.attr in PROCESS_STARTERS.get(owner.id, ()):
                launches.add(f"{owner.id}.{node.attr}")
            if node.attr in CTYPES_STARTERS:
                launches.add(node.attr)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in SPAWN_CALLS):
            starts_python = any(
                isinstance(inner, ast.Attribute) and inner.attr == "executable"
                and isinstance(inner.value, ast.Name) and inner.value.id == "sys"
                for arg in node.args for inner in ast.walk(arg))
            names = {keyword.arg for keyword in node.keywords if keyword.arg}
            if starts_python and "creationflags" in names:
                flagged.append(node.lineno)
    return reads, calls, launches, flagged


def _python_files(*folders: str) -> list[pathlib.Path]:
    return [path for folder in folders for path in sorted((ROOT / folder).rglob("*.py"))
            if ".venv" not in path.parts]


APP_FOLDERS = ("core", "ingest", "laps", "analysis", "installer")


def test_every_spawn_in_the_app_is_in_the_helper_s_table() -> None:
    """A new spawn in the app is a new window question, and `SPAWNS` has not judged it yet."""
    derived: dict[str, set[str]] = {}
    for path in _python_files(*APP_FOLDERS):
        _reads, calls, launches, _flagged = _sites(path)
        if calls or launches:
            derived[path.relative_to(ROOT).as_posix()] = calls | launches
    listed = set(no_window.SPAWNS)
    assert set(derived) - listed == set(), (
        "these call `subprocess` and `core/no_window.SPAWNS` has no verdict for them: "
        f"{sorted(set(derived) - listed)}")
    assert listed - set(derived) == set(), (
        "`core/no_window.SPAWNS` still judges files that spawn nothing: "
        f"{sorted(listed - set(derived))}")
    for name, verdict in no_window.SPAWNS.items():
        assert verdict.startswith(("helper", "by-hand", "browser", "program")), (
            f"{name}: {verdict!r}")
        source = (ROOT / name).read_text(encoding="utf-8")
        if verdict.startswith("helper"):
            assert "no_window.launch(" in source, (
                f"{name} is listed as using the helper and does not call it")
        #: v0.4.10: a console program that is not this interpreter (the spoken cue voice's
        #: `powershell.exe`) goes through `launch_program`, which carries CREATE_NO_WINDOW
        #: and no DETACHED_PROCESS — the same flag `second_screen.make_certificate` gives
        #: openssl, but started by the app while it runs, so the file is in this table.
        if verdict.startswith("program"):
            assert "no_window.launch_program(" in source, (
                f"{name} is listed as starting a console program and does not call "
                f"`no_window.launch_program`")
    print(f"{len(derived)} spawning files in the app, all judged: "
          f"{ {name: sorted(calls) for name, calls in derived.items()} }")


def test_the_one_console_spawn_the_app_waits_on_carries_the_hidden_console_flag(monkeypatch) -> None:
    """`openssl` in `core/second_screen.py` is spawned with `CREATE_NO_WINDOW`, and with nothing else.

    `make_certificate` is the one place the app starts a **non-Python** program. On Windows `openssl.exe`
    is a console program: started without `CREATE_NO_WINDOW`, it gets a console window, and a window can
    take the foreground — which makes AMS2 pause itself. That is the driver's rule, and the one defect
    of this class this project has already paid for (the v0.3.28 freeze: a console window nobody asked
    for). The worker's `NO_WINDOW_FLAGS` are the wrong answer here, because `CREATE_NO_WINDOW` is
    *ignored* when combined with `DETACHED_PROCESS` — so the flag would be present in the source and
    absent from the process, which is worse than not writing it.
    """
    tree = ast.parse((ROOT / "core" / "second_screen.py").read_text(encoding="utf-8"))
    calls = [node for node in ast.walk(tree)
             if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
             and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess"
             and node.func.attr in SPAWN_CALLS]
    #: **Two** since v0.3.34, and both are the same program: `make_certificate` runs `openssl req` to
    #: write the certificate, and `certificate_report` runs `openssl x509 -text` to read it back — the
    #: file is checked against Apple's rules instead of trusting the command that made it. The property
    #: this test guards is the flag on **every** console program the app starts, not how many there are.
    assert len(calls) >= 1, "no openssl spawn found at all"
    for call in calls:
        keywords = {keyword.arg: keyword.value for keyword in call.keywords if keyword.arg}
        assert "creationflags" in keywords, (
            f"the openssl spawn at line {call.lineno} can put a console window in front of the game")
        assert ast.unparse(keywords["creationflags"]) == "no_window.hidden_console_flags()", (
            f"line {call.lineno}: " + ast.unparse(keywords["creationflags"]))
        #: waited on and read, which is why it is not the worker's detached shape
        assert "capture_output" in keywords, (call.lineno, sorted(keywords))

    assert no_window.CONSOLE_HIDDEN == 0x08000000, "CREATE_NO_WINDOW is 0x08000000"

    class _Platform:
        def __init__(self, name: str) -> None:
            self.name = name

    monkeypatch.setattr(no_window, "os", _Platform("nt"))
    assert no_window.hidden_console_flags() == no_window.CONSOLE_HIDDEN
    monkeypatch.setattr(no_window, "os", _Platform("posix"))
    assert no_window.hidden_console_flags() == 0, "0 is what `subprocess` takes everywhere else"


def test_only_the_helper_reads_sys_executable_in_the_app() -> None:
    """`sys.executable` outside `core/no_window.py` is the fault, one import away from coming back."""
    readers = [path.relative_to(ROOT).as_posix() for path in _python_files(*APP_FOLDERS)
               if _sites(path)[0]]
    assert readers == ["core/no_window.py"], (
        f"these read `sys.executable` and must go through `core.no_window` instead: {readers}")


def _enclosing_function(tree: ast.Module, lineno: int) -> str | None:
    """The innermost function whose body contains `lineno` (ast.walk is outer-first, so last wins)."""
    found = None
    for node in ast.walk(tree):
        if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.lineno <= lineno <= (node.end_lineno or node.lineno)):
            found = node.name
    return found


def test_the_page_is_opened_once_at_start_up_and_nowhere_else() -> None:
    """`webbrowser.open` is the one process the app starts that is *meant* to take the focus.

    On Windows it is `ShellExecuteW` on the page's URL, and the browser brings its own window forward —
    which is acceptable **only** because of where the call is: inside `main()`, at start-up, on a
    person's act (the driver starting or restarting Sim Coach), and only when `--no-browser` is not
    given (`start.bat` hands its arguments through, so the rig can switch it off). This test pins the
    call site, because a browser opened from a request path, the warm-up or a worker would be exactly
    the freeze v0.3.28 is about — with the app's own name on it — and nothing in the audit above would
    have seen it: `webbrowser` is not `subprocess`, and the first version of this file's inventory was
    blind to it (found in review, 2026-12-06).
    """
    source = (ROOT / "core" / "serve.py").read_text(encoding="utf-8")
    tree = ast.parse(source, filename="core/serve.py")
    uses = [node.lineno for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and node.attr == "open"
            and isinstance(node.value, ast.Name) and node.value.id == "webbrowser"]
    assert len(uses) == 1, f"`webbrowser` is used at lines {uses}: one call site only"
    owner = _enclosing_function(tree, uses[0])
    assert owner == "main", (
        f"`webbrowser.open` is called from {owner!r}: it belongs in `main()`, at start-up, on a "
        f"person's act — never on a request path, in the warm-up or in a worker")
    assert "--no-browser" in source, (
        "the driver can no longer switch the page off: `--no-browser` is the only way, and "
        "`start.bat` passes its arguments through to it")
    for path in _python_files(*APP_FOLDERS):
        _reads, _calls, launches, _flagged = _sites(path)
        if launches:
            assert path.relative_to(ROOT).as_posix() == "core/serve.py", (
                f"{path.relative_to(ROOT).as_posix()} starts {sorted(launches)}: a process the app "
                f"opens by itself. The only one allowed is the page in `core.serve.main`")


def test_no_spawn_passes_the_no_window_flags_to_the_venv_launcher() -> None:
    """The exact fault, as source: `creationflags` on a `sys.executable` spawn, anywhere in the tree.

    The flags stop at the redirector, so a spawn with both is a console window waiting for a drive. It
    was the app's own shape until v0.3.28, and it was `test_g56_freeze.py`'s worker arm on the rig
    (the `TimeoutExpired`); a test that runs the app's spawn runs this shape too, which is how the
    suite opened windows while it ran. `core/no_window.launch()` is the way to avoid it.
    """
    offenders = []
    for path in _python_files(*APP_FOLDERS, "tests"):
        for line in _sites(path)[3]:
            offenders.append(f"{path.relative_to(ROOT).as_posix()}:{line}")
    assert not offenders, (
        "these start `sys.executable` with `creationflags`: on Windows the venv launcher takes the "
        f"flags and its child opens a console window — use `core.no_window.launch()`: {offenders}")


def test_a_test_that_asks_for_no_window_is_in_the_table() -> None:
    """`tests/` may start python; the ones that take a window decision say so in one place."""
    derived: dict[str, set[str]] = {}
    for path in _python_files("tests"):
        name = path.relative_to(ROOT).as_posix()
        _reads, calls, _launches, _flagged = _sites(path)
        if calls:
            derived[name] = calls
        source = path.read_text(encoding="utf-8")
        if any(word in source for word in ("CREATE_NO_WINDOW", "DETACHED_PROCESS", "NO_WINDOW_FLAGS")):
            assert name in TEST_PYTHON_SPAWNS, (
                f"{name} asks for a no-window flag and this file has no verdict for it")
    stale = set(TEST_PYTHON_SPAWNS) - set(derived)
    assert not stale, f"`TEST_PYTHON_SPAWNS` judges test files that spawn nothing now: {sorted(stale)}"
    unlisted = sorted(set(derived) - set(TEST_PYTHON_SPAWNS))
    assert not unlisted, (
        "these test files start a process and `TEST_PYTHON_SPAWNS` has no verdict for them "
        f"(a window question, and a line of why): {unlisted}")
    print(f"{len(derived)} test files spawn a process, every one judged")


# ------------------------------------------------------------------------------------------------
# 3b. the process walk: what the rig's step 4 asks, answered in a millisecond (v0.3.29)
# ------------------------------------------------------------------------------------------------
# The rig, 2026-12-06: *"`test_no_window.py:691` fails on Windows, and not because of a window … it
# saw windows `[]`, foreground moved `[]`, then `processes {}` and asserts `len == 1`. `process_tree()`
# runs PowerShell `Get-CimInstance`, which takes 1–2 s, and the worker has exited before the first
# walk returns."* The four tests below are the walk itself: the structure it reads (a wrong padding
# DWORD would make every tree the root alone), the closure it answers with, the one that would have
# caught the rig's failure on a machine with a live child — it finds a process that is there, quickly
# enough to be there to find — and the source rule that there is one walk and no shell in it.
def test_the_process_entry_is_the_header_s_structure() -> None:
    """`PROCESSENTRY32W` is the C structure MSDN documents, padding and all — on any interpreter.

    The walk reads `th32ProcessID`, `th32ParentProcessID` and `szExeFile` **through** this layout, so
    a `_fields_` table that is one padding DWORD out reads a neighbouring number as the parent pid,
    every tree comes back as its root alone, and `len(processes) == 1` passes for the wrong reason.
    The expected rows are the C compiler's for a 32-bit and a 64-bit build (MSDN's member list:
    `DWORD, DWORD, DWORD, ULONG_PTR, DWORD, DWORD, DWORD, LONG, DWORD, WCHAR[MAX_PATH]`): only
    `ULONG_PTR` moves between them, and `szExeFile` is 520 bytes of UTF-16 in both.
    """
    pointer = ctypes.sizeof(ctypes.c_void_p)
    expected = {
        4: {"dwSize": 0, "cntUsage": 4, "th32ProcessID": 8, "th32DefaultHeapID": 12,
            "th32ModuleID": 16, "cntThreads": 20, "th32ParentProcessID": 24, "pcPriClassBase": 28,
            "dwFlags": 32, "szExeFile": 36, "sizeof": 556},
        8: {"dwSize": 0, "cntUsage": 4, "th32ProcessID": 8, "th32DefaultHeapID": 16,
            "th32ModuleID": 24, "cntThreads": 28, "th32ParentProcessID": 32, "pcPriClassBase": 36,
            "dwFlags": 40, "szExeFile": 44, "sizeof": 568},
    }[pointer]
    got = {name: getattr(warm.PROCESSENTRY32W, name).offset
           for name, _type in warm.PROCESSENTRY32W._fields_}
    got["sizeof"] = ctypes.sizeof(warm.PROCESSENTRY32W)
    assert got == expected, f"PROCESSENTRY32W on a {pointer * 8}-bit interpreter: {got}"

    #: and the name field decodes as the UTF-16 it is: the rig's answer is the *image*, `python.exe`
    entry = warm.PROCESSENTRY32W()
    entry.szExeFile[:11] = [ord(character) for character in "python.exe\x00"]
    assert warm._wchar_text(entry.szExeFile) == "python.exe"
    assert warm.MAX_PATH == 260, "WCHAR[MAX_PATH]: 260 code units, not 259 and not 261"


def test_the_tree_walk_is_the_root_and_its_descendants() -> None:
    """The closure the rig's PowerShell walk did, rule for rule — and the dead-root case.

    `pids` started at the root and grew by `ParentProcessId in pids`, the answer was every table row
    whose pid had been collected, and that is what this must keep: the rig's numbers came from that
    walk, and a fix that changes the rule would change what the numbers mean. The second case is the
    one the rig hit: a **root that has exited** is not a root with no children — the redirector's child
    is still in the table and still names its parent — so the closure must start from the root's *pid*
    and not from its row.
    """
    rows = [(100, 1, "pytest.exe"), (200, 100, "python.exe"), (201, 200, "python.exe"),
            (202, 201, "cmd.exe"), (300, 1, "AMS2.exe")]
    assert warm._tree_from_rows(rows, 200) == {200: "python.exe", 201: "python.exe",
                                              202: "cmd.exe"}, "a descendant two hops down is missing"
    assert 100 not in warm._tree_from_rows(rows, 200), "the parent is not a descendant"
    assert warm._tree_from_rows(rows, 300) == {300: "AMS2.exe"}, "another tree is not this one"
    assert warm._tree_from_rows([(201, 200, "python.exe"), (202, 201, "cmd.exe")], 200) == {
        201: "python.exe", 202: "cmd.exe"}, "the root's row is gone and its children were dropped"
    assert warm._tree_from_rows([], 200) == {}, "an empty table answered with a process"


def test_the_process_walk_sees_a_live_child_and_is_fast() -> None:
    """A child started the way the app starts one, found by the walk, with the cost in the report.

    This is the rig's failure in the form a test can assert on any machine: v0.3.28's walk took 1–2 s
    and answered `{}` because the worker was gone. Here the child sleeps for ten seconds, so a slow
    walk would still find it — the point of the assertion is the **other** half: `seconds < 0.25`,
    printed, so a walk that has regressed to a shell pipeline fails here instead of on the rig. On
    Windows this is `CreateToolhelp32Snapshot`'s path, which is what the rig's step 4 will run.
    """
    plan = no_window.launch_argv("-c", "import time; time.sleep(10)")
    child = subprocess.Popen(plan["argv"], env=plan["env"], stdin=subprocess.DEVNULL,
                             creationflags=plan["creationflags"])
    try:
        deadline = time.monotonic() + 10.0
        tree: dict[int, str] = {}
        while time.monotonic() < deadline:
            tree = warm.process_tree(os.getpid())
            if child.pid in tree:
                break
            time.sleep(0.02)
        print(f"the walk: {warm.LAST_PROCESS_WALK} — {len(tree)} process(es) under {os.getpid()}")
        assert warm.LAST_PROCESS_WALK["error"] is None, (
            f"the walk failed: {warm.LAST_PROCESS_WALK} (Windows refusing "
            f"CreateToolhelp32Snapshot is this message with an OSError in it)")
        assert child.pid in tree, (
            f"a live child ({child.pid}) is not in the walk of {os.getpid()}: {tree} — "
            f"{warm.LAST_PROCESS_WALK}")
        assert "python" in tree[child.pid].lower(), (tree[child.pid], warm.LAST_PROCESS_WALK)
        assert warm.LAST_PROCESS_WALK["seconds"] < 0.25, (
            f"the walk took {warm.LAST_PROCESS_WALK['seconds']} s: a worker lives a second on the "
            f"rig, which is why the 1–2 s PowerShell walk answered `{{}}`")
        #: v0.3.30: the walk now asks when each process was created before it follows an edge. This
        #: child is real and was created after its parent, so the rule has to have judged the edge
        #: and refused nothing — a unit mistake would drop exactly this child, on every platform.
        creation = warm.LAST_PROCESS_WALK["creation"]
        assert creation["judged"] >= 1, (
            f"the creation-time rule judged no edge: {creation} — a walk that cannot read /proc's "
            f"start time is not measuring the rule at all")
        # LOCAL FIX L73 (rig 2026-12-11): the question is whether **this child** was refused, not
        # whether the walk refused anything. In a 6-worker run this failed once with
        # `reused: [23116, 7044]` for child 5680 — two unrelated processes whose stated parent pid
        # is a number this test's process now carries (Windows reuses pids; refusing those edges is
        # exactly the rule working). The child itself was found, which is what is asserted above.
        assert child.pid not in creation["reused"], (
            f"a real live child was refused as a reused pid: {creation} for child {child.pid} — "
            f"{warm.LAST_PROCESS_WALK}")
    finally:
        child.kill()
        child.wait(timeout=60)


def test_the_process_table_is_read_from_one_snapshot_in_the_app() -> None:
    """The one walk is the app's own `core.warm.process_tree`, and it is a snapshot, not a shell.

    Two halves, one rule. **The walk must be the app's**: a test that answers "did this worker open a
    window" with a helper the test wrote itself is testing its own helper; `core/warm.py` is where the
    rig's next step 4 run reads it from, and v0.3.28 had no such function at all (each test file that
    wanted one wrote its own PowerShell call). **It must not start PowerShell**: v0.3.28's answer to
    "which processes did this worker start" was `powershell … Get-CimInstance Win32_Process | … |
    ConvertTo-Json`, and the rig measured what that costs — 1–2 s, longer than the worker lived, so
    the answer was `{}`. The scan is over `subprocess` calls (the tree's own inventory, `SPAWN_CALLS`)
    and their **string arguments**, so this file's prose can say `Get-CimInstance` and the code cannot.
    """
    assert callable(getattr(warm, "process_tree", None)), (
        "`core.warm.process_tree` does not exist: the walk a test uses to decide whether a window "
        "appeared must be the app's own code, in one place, and not a helper each test writes")
    offenders: list[str] = []
    for path in _python_files(*APP_FOLDERS, "tests"):
        parsed = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(parsed):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in SPAWN_CALLS):
                continue
            words = " ".join(
                inner.value for argument in node.args for inner in ast.walk(argument)
                if isinstance(inner, ast.Constant) and isinstance(inner.value, str)).lower()
            if "powershell" in words or "ciminstance" in words:
                offenders.append(f"{path.relative_to(ROOT).as_posix()}:{node.lineno}")
    assert not offenders, (
        "the process table is read by starting PowerShell again "
        f"({offenders}): use `core.warm.process_tree` — one CreateToolhelp32Snapshot, which is the "
        "only walk fast enough to see the worker the rig's step 4 is about")


# ------------------------------------------------------------------------------------------------
# 3c. the walk's Windows branch, executed here against a fake kernel32 (v0.3.29)
# ------------------------------------------------------------------------------------------------
# Everything in 3b runs on this machine's `/proc`; `_process_table_windows` — the code the rig's step 4
# will actually run — would otherwise never execute here at all, and "written by inspection" is what
# the specification says is not enough. The tree already answers that with a fake kernel32
# (`tests/test_win32_fake.py` for `_go_idle`, `tests/test_g56_windows.py` for the two priority calls),
# and the rule is the same one: model the **platform**, then run the **real** code against it. What
# these three tests prove about `core/warm.py`: the four entry points are declared (`argtypes` **and**
# `restype`), `dwSize` is filled before the first call (MSDN: it fails otherwise), the rows come back
# through `PROCESSENTRY32W`'s own offsets, `ERROR_BAD_LENGTH` is retried exactly **once**,
# `CloseHandle` runs on every path, and a refusal is an `OSError` naming the call that failed while
# `process_tree` itself answers with `{}` and the reason in `LAST_PROCESS_WALK`.
#
# `ctypes.get_last_error` and `WinDLL(..., use_last_error=True)` exist **only on Windows**, which is
# why this file adds the function to `ctypes` for the length of a test (`raising=False`) — and why
# `_process_table_windows` is behind `os.name == "nt"` rather than merely behind a `try`.
class _Entry:
    """One `kernel32` function as ctypes exposes it: callable, with `restype`/`argtypes` settable."""

    def __init__(self, function) -> None:
        self.function = function
        self.restype = None
        self.argtypes = None

    def __call__(self, *args):
        return self.function(*args)


class _FakeKernel32:
    """The tlhelp32 walk **and** the two creation-time calls, over a table of `(pid, parent, name)`.

    v0.3.30 added the creation times: `OpenProcess`/`GetProcessTimes` on both ends of every
    parent → child edge, so that a pid Windows has handed on is not followed (`core/warm.py` says
    why). The fake models those three calls as Windows documents them — `OpenProcess` answers
    **NULL** on failure (not `INVALID_HANDLE_VALUE`, which is the snapshot's answer), the access
    right is recorded so the test can assert `PROCESS_QUERY_LIMITED_INFORMATION` was asked for, and
    the handle it hands out is a number this test can name.
    """

    def __init__(self, rows, *, refuse_snapshots: int = 0, snapshot_error: int = 24,
                 first_error: int = 0, next_error: int = 0, handle: int = 0x4242,
                 created: dict[int, int] | None = None, refuse_open: tuple[int, ...] = (),
                 refuse_times: tuple[int, ...] = (), exited: dict[int, int] | None = None) -> None:
        self.rows = list(rows)
        self.refuse_snapshots = refuse_snapshots
        self.snapshot_error = snapshot_error
        self.first_error = first_error
        self.next_error = next_error
        self.handle = handle
        #: `pid -> creation time in FILETIME ticks`; a pid with no entry is created at 0, which is
        #: older than everything and therefore an edge the rule keeps. `refuse_open` is the pid that
        #: has gone by the time the walk asks (Windows: error 87), `refuse_times` a handle that
        #: cannot answer (error 5, access denied), and `exited` the pid whose process has **ended**
        #: while a handle to it is still open — the rig's v0.3.30 `test_no_window.py:1050`, where
        #: `_process_started` answered with a time for a child that had been killed and waited.
        self.created = dict(created or {})
        self.refuse_open = set(refuse_open)
        self.refuse_times = set(refuse_times)
        self.exited = dict(exited or {})
        self.opened: list[tuple[int, int]] = []
        self.creation_calls = 0
        self.exit_calls = 0
        self.last_error = 0
        self.snapshots = 0
        self.calls: list[tuple[str, int]] = []
        self.closed: list[int] = []
        self.dw_sizes: list[int] = []
        self.index = -1
        self.CreateToolhelp32Snapshot = _Entry(self.create)
        self.Process32FirstW = _Entry(self.first)
        self.Process32NextW = _Entry(self.next)
        self.CloseHandle = _Entry(self.close)
        self.OpenProcess = _Entry(self.open_process)
        self.GetProcessTimes = _Entry(self.get_process_times)
        self.GetExitCodeProcess = _Entry(self.get_exit_code)

    @staticmethod
    def process_handle(pid: int) -> int:
        """The number this fake answers `OpenProcess` with, so a test can name it."""
        return 0x10000 + int(pid)

    def open_process(self, access: int, inherit: int, pid: int) -> int:
        self.calls.append(("OpenProcess", access))
        self.opened.append((int(access), int(pid)))
        if int(pid) in self.refuse_open:
            self.last_error = 87                   # ERROR_INVALID_PARAMETER: "no such process"
            return 0                                # MSDN: OpenProcess answers NULL on failure
        self.last_error = 0
        return self.process_handle(pid)

    def get_process_times(self, process, created, exited, kernel, user) -> int:
        """Fill the four out-pointers — the creation time is the first, and the one that is read."""
        self.calls.append(("GetProcessTimes", 0))
        self.creation_calls += 1
        pid = int(process) - 0x10000
        if pid in self.refuse_times:
            self.last_error = 5                     # ERROR_ACCESS_DENIED
            return 0
        ticks = int(self.created.get(pid, 0))
        first = _pointed_to(created)
        first.dwLowDateTime = ticks & 0xFFFFFFFF
        first.dwHighDateTime = ticks >> 32
        self.last_error = 0
        return 1

    def get_exit_code(self, process, code) -> int:
        """`GetExitCodeProcess`: the pid's exit code, or `STILL_ACTIVE` while it is running.

        Modelled as MSDN documents it (`BOOL GetExitCodeProcess(HANDLE, LPDWORD)`), with the one
        thing the rig taught: a process that has **ended** answers here too, for as long as a handle
        to it is open, and its code is anything but `STILL_ACTIVE`.
        """
        self.calls.append(("GetExitCodeProcess", 0))
        self.exit_calls += 1
        pid = int(process) - 0x10000
        _pointed_to(code).value = int(self.exited.get(pid, warm.STILL_ACTIVE))
        self.last_error = 0
        return 1

    def create(self, flags: int, pid: int) -> int:
        self.snapshots += 1
        self.calls.append(("CreateToolhelp32Snapshot", flags))
        if self.refuse_snapshots > 0:
            self.refuse_snapshots -= 1
            self.last_error = self.snapshot_error
            return ctypes.c_void_p(-1).value            # INVALID_HANDLE_VALUE, as MSDN says
        self.last_error = 0
        self.index = -1
        return self.handle

    def first(self, snapshot, pointer) -> int:
        self.calls.append(("Process32FirstW", snapshot))
        entry = _pointed_to(pointer)
        self.dw_sizes.append(int(entry.dwSize))
        if self.first_error:
            self.last_error = self.first_error
            return 0
        self.index = 0
        if not self.rows:
            self.last_error = warm.ERROR_NO_MORE_FILES
            return 0
        _fill(entry, self.rows[0])
        self.last_error = 0
        return 1

    def next(self, snapshot, pointer) -> int:
        self.calls.append(("Process32NextW", snapshot))
        entry = _pointed_to(pointer)
        if self.next_error:
            self.last_error = self.next_error
            return 0
        self.index += 1
        if self.index >= len(self.rows):
            self.last_error = warm.ERROR_NO_MORE_FILES
            return 0
        _fill(entry, self.rows[self.index])
        self.last_error = 0
        return 1

    def close(self, snapshot) -> int:
        self.closed.append(snapshot)
        return 1


def _pointed_to(pointer):
    """The structure a `ctypes.byref(entry)` points at (`CArgObject._obj`; `pointer` also accepted)."""
    return getattr(pointer, "_obj", pointer)


def _fill(entry, row) -> None:
    """Write one `(pid, parent, name)` row into a `PROCESSENTRY32W`, its name as UTF-16."""
    pid, parent, name = row
    entry.th32ProcessID = pid
    entry.th32ParentProcessID = parent
    entry.szExeFile[:len(name) + 1] = [ord(character) for character in name + "\x00"]


def _fake_windows(monkeypatch, fake: _FakeKernel32) -> _FakeKernel32:
    """Point `core.warm`'s kernel32 at `fake` for one test, and give ctypes a `get_last_error`."""
    monkeypatch.setattr(ctypes, "WinDLL", lambda *args, **kwargs: fake, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: fake.last_error, raising=False)
    return fake


TABLE = [(100, 1, "pytest.exe"), (200, 100, "python.exe"), (201, 200, "python.exe"),
         (202, 201, "cmd.exe"), (300, 1, "AMS2.exe")]


def test_the_windows_walk_reads_the_table_through_the_declared_structure(monkeypatch) -> None:
    """The real `_process_table_windows`, against a fake kernel32: rows, `dwSize`, declarations, close.

    The declaration check is the audit's own question (row 24): a `restype` left at ctypes' default
    `c_int` truncates `CreateToolhelp32Snapshot`'s handle on a 64-bit Windows, which is exactly the bug
    `tests/memprobe.py` records from the v0.3.9 rig. `argtypes` and `restype` on all four is what the
    row claims, so it is asserted here rather than only read.
    """
    fake = _fake_windows(monkeypatch, _FakeKernel32(TABLE))
    rows = warm._process_table_windows()
    assert rows == TABLE, rows
    assert fake.snapshots == 1, "one snapshot per walk, not one per process"
    assert [call[0] for call in fake.calls] == (["CreateToolhelp32Snapshot", "Process32FirstW"]
                                                + ["Process32NextW"] * len(TABLE)), fake.calls
    assert fake.dw_sizes == [ctypes.sizeof(warm.PROCESSENTRY32W)], (
        f"Process32FirstW was handed dwSize {fake.dw_sizes}: MSDN says it fails without the real one")
    assert fake.closed == [fake.handle], "the snapshot handle was not closed"
    for name in ("CreateToolhelp32Snapshot", "Process32FirstW", "Process32NextW", "CloseHandle"):
        entry = getattr(fake, name)
        assert entry.restype is not None and entry.argtypes is not None, (
            f"{name} was called with ctypes' defaults: restype {entry.restype}, argtypes "
            f"{entry.argtypes} (docs/reference/win32-audit.md row 24)")


def test_the_windows_walk_retries_bad_length_once(monkeypatch) -> None:
    """`ERROR_BAD_LENGTH` is the code a snapshot taken while a process starts/stops returns: one retry.

    Twice is the whole of the rule (`_process_table_windows`'s loop is `(1, 2)`): a walk that retried
    for ever would spin on a machine that is starting processes, and one that did not retry at all
    would answer `{}` at exactly the moment the test cares about.
    """
    fake = _fake_windows(monkeypatch, _FakeKernel32(TABLE, refuse_snapshots=1))
    assert warm._process_table_windows() == TABLE
    assert fake.snapshots == 2, f"{fake.snapshots} snapshots for one bad-length refusal"
    fake = _fake_windows(monkeypatch, _FakeKernel32(TABLE, refuse_snapshots=2))
    with pytest.raises(OSError) as caught:
        warm._process_table_windows()
    assert caught.value.errno == warm.ERROR_BAD_LENGTH, caught.value
    assert "CreateToolhelp32Snapshot" in str(caught.value), str(caught.value)
    assert fake.snapshots == 2, f"{fake.snapshots} snapshots: the retry became a loop"


def test_a_refused_walk_answers_with_the_error_and_not_an_exception(monkeypatch) -> None:
    """A refusal is a `{}` with a reason — the thing v0.3.28's report did not have.

    Two refusals with different numbers, because they mean different faults: **5** is access denied
    (a policy or a job object), **87** on `Process32FirstW` is the `dwSize`/`argtypes` fault the fake
    above is designed to catch, and the message names the call so the rig's report cannot send its
    reader to the wrong half of the file.
    """
    _fake_windows(monkeypatch, _FakeKernel32(TABLE, refuse_snapshots=1, snapshot_error=5))
    #: `process_tree` picks the Windows table when `os.name` says so; this is the tree's own technique
    #: for a Windows branch (`tests/test_v01.py` does the same to `ingest.lifecycle`). Nothing in the
    #: Windows walk builds a `Path` — which is what `tests/test_folder_lock.py` warns about — so the
    #: patch is safe for the length of one call.
    monkeypatch.setattr(warm.os, "name", "nt")
    assert warm.process_tree(200) == {}, "a refused walk answered with a process"
    assert "5" in (warm.LAST_PROCESS_WALK["error"] or ""), warm.LAST_PROCESS_WALK
    assert warm.LAST_PROCESS_WALK["rows"] == 0 and warm.LAST_PROCESS_WALK["pids"] == 0

    fake = _fake_windows(monkeypatch, _FakeKernel32(TABLE, first_error=87))
    with pytest.raises(OSError) as caught:
        warm._process_table_windows()
    assert caught.value.errno == 87 and "Process32FirstW" in str(caught.value), str(caught.value)
    assert fake.closed == [fake.handle], "a failed first read left the snapshot open"
    assert warm.process_tree(200) == {} and "87" in (warm.LAST_PROCESS_WALK["error"] or ""), (
        warm.LAST_PROCESS_WALK)


# ------------------------------------------------------------------------------------------------
# 3d. a pid is not an identity: the reused-parent rule (v0.3.30)
# ------------------------------------------------------------------------------------------------
# The rig's v0.3.29 step 4, first run: *"the walk found `{24300: python.exe, 23612: rundll32.exe}`.
# That `rundll32` was an orphan whose old parent PID Windows had reused."* The PC was running ~470
# orphaned `rundll32.exe` from NVIDIA's crash loop, and Windows hands a dead process's pid to the next
# process it creates — so `th32ParentProcessID` in a row can name a process that has nothing to do with
# the child. A process's **creation time** cannot be reused: a child is always created after its
# parent, so `core/warm._tree_from_rows` drops an edge whose child was created more than
# `REUSED_PID_MARGIN_TICKS` before its parent — and keeps every edge it cannot disprove, because a walk
# that lost a live worker would break the `len(processes) == 1` the walk exists for.
#
# The three tests below are: the rig's own table (the rule), this machine's own processes (the
# measurement — `/proc/<pid>/stat` field 22 is the same fact as `ftCreationTime`), and the Windows call
# sequence against the fake kernel32 above (the code the rig will run, executed here).
def test_the_rig_s_reused_pid_is_not_a_child_of_the_walk() -> None:
    """The rig's `{24300: python.exe, 23612: rundll32.exe}` — the answer is one process, one line.

    The `rundll32` was created an hour before the `python.exe` it names as its parent, which is the
    whole of the evidence needed: a process cannot be created by a process that does not exist yet.
    The rule is tried at its edges here as well, because each side of it is a different mistake: a
    margin that is too tight drops real children (a real child's own numbers are in the next test), a
    margin that is too loose lets the orphan back in, and a rule that drops what it cannot *see* would
    lose a worker whose parent has already exited.
    """
    hour = 3600 * warm.FILETIME_TICKS_PER_SECOND
    table = [(24300, 1, "python.exe"), (23612, 24300, "rundll32.exe")]
    when = {24300: 5000 * hour, 23612: 4000 * hour}
    audit: dict = {}
    assert warm._tree_from_rows(table, 24300, started=when.get, audit=audit) == {
        24300: "python.exe"}, "the orphan whose pid was reused is still in the worker's tree"
    assert audit["reused"] == [23612] and audit["judged"] == 1, audit

    # the stranger's own children belong to the stranger: the tree must not grow a branch from it
    with_child = table + [(23613, 23612, "cmd.exe")]
    when[23613] = 4000 * hour + 10
    audit = {}
    assert warm._tree_from_rows(with_child, 24300, started=when.get, audit=audit) == {
        24300: "python.exe"}, "a dropped process's own child was grafted back in"
    assert audit["reused"] == [23612], audit

    # exactly one margin of backwards step is still a child (a clock correction is not a reused pid);
    # one tick earlier than that is not
    real = [(200, 1, "python.exe"), (201, 200, "python.exe")]
    at = {200: 9000 * hour, 201: 9000 * hour - warm.REUSED_PID_MARGIN_TICKS}
    assert warm._tree_from_rows(real, 200, started=at.get) == {200: "python.exe",
                                                              201: "python.exe"}, \
        "a child exactly one margin earlier was dropped: this rule would lose a real worker"
    at[201] = 9000 * hour - warm.REUSED_PID_MARGIN_TICKS - 1
    assert warm._tree_from_rows(real, 200, started=at.get) == {200: "python.exe"}, \
        "a child created one tick more than the margin before its parent survived"

    # what the walk cannot measure it does not remove, and without `started` it is v0.3.29's answer
    audit = {}
    assert warm._tree_from_rows(table, 24300, started=lambda pid: None, audit=audit) == {
        24300: "python.exe", 23612: "rundll32.exe"}, "the rule dropped an edge it could not judge"
    assert audit["unreadable"] == 2 and audit["reused"] == [] and audit["judged"] == 0, audit
    assert warm._tree_from_rows(table, 24300) == {24300: "python.exe",
                                                  23612: "rundll32.exe"}, \
        "with no creation clock the walk must be the rule v0.3.29 had, organ for organ"


def test_the_creation_time_rule_is_measured_on_this_machine_s_processes() -> None:
    """The rule on real processes: `/proc`'s start time is positive, ordered, and the same unit.

    `ftCreationTime` and `starttime` are the same fact in two clocks, and the margin is a number of
    **seconds** — so the thing that can be wrong here is the *unit*: a `/proc` tick converted wrongly
    would make every real child look older than its parent, and on the rig that would be every worker
    the app starts. So this measures a real parent and a real child here: the child's number is
    larger, the tree keeps both, and inverting exactly those two real numbers is what a reused pid
    looks like to the rule. A pid that is gone answers `None` (Windows' error 87), not zero.
    """
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"])
    try:
        parent_at = warm._process_started(os.getpid())
        child_at = warm._process_started(child.pid)
        print(f"creation times: parent {parent_at}, child {child_at} "
              f"({warm._POSIX_TICK_TICKS} ticks per 100 ns)")
        assert parent_at and child_at, "this machine cannot read /proc's start time"
        assert child_at > parent_at, (
            f"a child started after its parent reads an earlier creation time: {child_at} against "
            f"{parent_at} — the unit is wrong, and on the rig that would drop every worker")
        audit: dict = {}
        rows = [(os.getpid(), 1, "python"), (child.pid, os.getpid(), "python")]
        assert warm._tree_from_rows(rows, os.getpid(), started=warm._process_started,
                                    audit=audit) == {os.getpid(): "python",
                                                     child.pid: "python"}, (audit,)
        assert audit["judged"] == 1 and audit["reused"] == [], audit
        # …and now the rig's rundll32, built from those same real numbers: the child's time is more
        # than one margin **before** its parent's. (The two numbers this machine just measured are 28
        # ms apart, which the rule keeps on purpose — a real child is never refused for a small
        # difference, and a clock that steps back a little is not a reused pid.)
        swapped = {os.getpid(): child_at,
                   child.pid: child_at - warm.REUSED_PID_MARGIN_TICKS - 1}
        audit = {}
        assert warm._tree_from_rows(rows, os.getpid(), started=swapped.get, audit=audit) == {
            os.getpid(): "python"}, audit
        assert audit["reused"] == [child.pid], audit
    finally:
        child.kill()
        child.wait(timeout=60)
    assert warm._process_started(child.pid) is None, "a pid that has gone answered with a time"
    assert warm._process_started(2 ** 31 - 1) is None, "an impossible pid answered with a time"


def _proc_state(pid: int, child: "subprocess.Popen | None" = None) -> str:
    """Is this process still running? `"Z"`/`"X"` when it has ended, `"R"` when it has not.

    The letters are `/proc`'s (field 3 of `/proc/<pid>/stat`, `proc(5)`: `Z` a zombie "terminated but
    not reaped", `X` dead) because the test below reads them, and `""` is "this machine will not say".

    **Windows needs its own branch** (v0.3.32, the rig's v0.3.31 item 5): the rig ran this test and got
    *"the killed child never reached a zombie state (state '')"* — there is no `/proc` there and no
    zombie either, so `_proc_state` answered `""` for ever. The Windows question has the same answer
    with a different instrument: `Popen.poll` is a zero-timeout `WaitForSingleObject` on the process
    handle, which is nonzero exactly when the process has ended, and it is **not**
    `warm._process_started` — the function this test is about — so the test does not use its own
    subject to decide what it is looking at. `"X"` is what it returns then: ended, and still answerable
    while the handle is open, which is Windows' own version of the zombie above.
    """
    if os.name == "nt":                                        # pragma: no cover - the rig's half
        if child is None:
            return ""
        return "R" if child.poll() is None else "X"
    try:
        text = pathlib.Path("/proc", str(int(pid)), "stat").read_text(encoding="utf-8",
                                 errors="replace")
    except OSError:
        return ""
    fields = text.rpartition(")")[2].split()
    return fields[0] if fields else ""


def test_a_process_that_has_exited_is_not_a_pid_to_judge_an_edge_by() -> None:
    """The rig's `test_no_window.py:1050` measured on this machine's own processes: exited is gone.

    The rig's v0.3.30 run: *"a pid that has gone answered with a time"* — `warm._process_started`
    returned a creation time for a `Popen` that had been killed and waited, and the docstring of the
    test above says a pid that is gone answers `None`. It was right about *linux* and wrong about
    *Windows*: an exited process keeps answering `OpenProcess`/`GetProcessTimes` for as long as any
    handle to it is open, and `Popen` holds one — so "the file is not there" is not the whole of it.

    On Linux the same case is a **zombie**: `/proc/<pid>/stat` is still there after the process has
    ended, and still there with the same `starttime`, until it is reaped. So this kills a real child
    and reads the answer **before** reaping it (`Popen.poll` would reap it, which is why the loop
    below reads `/proc` itself) — the case that must answer `None` and did not, on either platform,
    at v0.3.30. The rule is not weakened by that: `_tree_from_rows` keeps every edge it cannot
    disprove, so an exited parent costs the walk nothing, and a *live* stranger is still dropped by
    the creation time (the test above).
    """
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert warm._process_started(child.pid) is not None, (
            "a live child answered with no creation time: this machine's /proc cannot be read, and "
            "the rest of this test would measure nothing")
        child.kill()
        deadline, state = time.monotonic() + 30.0, ""
        while time.monotonic() < deadline:
            state = _proc_state(child.pid, child)
            if state in ("Z", "X"):
                break
            time.sleep(0.02)
        assert state in ("Z", "X"), (
            f"the killed child never reached a zombie state (state {state!r}): this test would not "
            "measure anything")
        assert warm._process_started(child.pid) is None, (
            f"a process that has exited (state {state!r}) answered with a creation time: on Windows "
            "this is the rig's `test_no_window.py:1050`, where the `Popen` object's open handle is "
            "what keeps the process answering OpenProcess/GetProcessTimes")
    finally:
        child.wait(timeout=60)
    assert warm._process_started(child.pid) is None, "a pid that has gone answered with a time"


def test_the_windows_creation_time_is_read_with_declared_calls(monkeypatch) -> None:
    """The real `_process_started_windows`, against the fake kernel32: access, close, halves, refusal.

    Four things the rig's `GetProcessTimes` has to get right, all of them this file's own history:
    the access right is `PROCESS_QUERY_LIMITED_INFORMATION` (Vista's right for asking about a process
    this one did not start — `PROCESS_VM_READ` would fail on the game's own processes), the handle is
    **closed** on both paths, the creation time is two 32-bit halves put back together (a `DWORD`
    read as `c_ulong` is the 64-bit truncation `tests/memprobe.py` records), and a refusal answers
    `None` rather than a zero — zero is 1601, which would make every process older than every other.
    """
    assert [warm.FILETIME.dwLowDateTime.offset, warm.FILETIME.dwHighDateTime.offset,
            ctypes.sizeof(warm.FILETIME)] == [0, 4, 8], "FILETIME is two DWORDs, low half first"
    ticks = (0x12345 << 32) | 0x89ABCDEF              # above 2 ** 32: both halves carry information
    fake = _fake_windows(monkeypatch, _FakeKernel32(TABLE, created={201: ticks}))
    assert warm._process_started_windows(201) == ticks, "the two halves were not put back together"
    assert fake.opened == [(warm.PROCESS_QUERY_LIMITED_INFORMATION, 201)], fake.opened
    assert warm.PROCESS_QUERY_LIMITED_INFORMATION == 0x1000, "winnt.h: PROCESS_QUERY_INFORMATION is 0x400"
    assert fake.closed == [fake.process_handle(201)], (
        f"CloseHandle got {fake.closed}: a process handle that is not closed is a handle leaked on "
        "every walk the rig's step 4 runs")
    for name in ("OpenProcess", "GetExitCodeProcess", "GetProcessTimes", "CloseHandle"):
        entry = getattr(fake, name)
        assert entry.restype is not None and entry.argtypes is not None, (
            f"{name} was called with ctypes' defaults: restype {entry.restype}, argtypes "
            f"{entry.argtypes} (docs/reference/win32-audit.md row 25)")
    assert fake.calls.count(("GetExitCodeProcess", 0)) == 1, (
        f"the handle's exit code was asked {fake.exit_calls} times for one creation time: it is the "
        f"question that tells a live pid from an exited one (row 26)")

    # a pid that has gone: OpenProcess answers NULL, and the walk must answer "I cannot say"
    fake = _fake_windows(monkeypatch, _FakeKernel32(TABLE, refuse_open=(23612,)))
    assert warm._process_started_windows(23612) is None, "a pid that has gone answered with a time"
    assert fake.last_error == 87, fake.last_error
    assert fake.closed == [], "there was no handle to close"
    # …and a handle that cannot answer is the same answer, with the handle still closed
    fake = _fake_windows(monkeypatch, _FakeKernel32(TABLE, refuse_times=(201,)))
    assert warm._process_started_windows(201) is None
    assert fake.closed == [fake.process_handle(201)], fake.closed

    # …and a process that has **exited** while a handle to it is open answers `GetProcessTimes` too
    # (that is the rig's v0.3.30 failure), so the exit code is what must be asked, and asked first:
    # this must be `None`, and no creation time may even be read for it
    fake = _fake_windows(monkeypatch, _FakeKernel32(TABLE, created={201: ticks}, exited={201: 0}))
    assert warm._process_started_windows(201) is None, (
        "an exited process answered with a creation time: this is the rig's "
        "`test_no_window.py:1050`, and `Popen` keeps the handle open that lets it answer")
    assert fake.creation_calls == 0, (
        f"GetProcessTimes was called {fake.creation_calls} times for a process that had ended: the "
        f"exit code is the cheaper question and the one that settles it")
    assert fake.closed == [fake.process_handle(201)], "the handle of an exited process was not closed"
    assert warm.STILL_ACTIVE == 259, "winbase.h: STILL_ACTIVE is 259"


def test_the_windows_walk_refuses_a_reused_pid_end_to_end(monkeypatch) -> None:
    """`process_tree` on Windows, with the rig's table: one process, and the report says which went.

    The whole path the rig's step 4 will run — the snapshot, the rows, the two creation times per
    edge, the answer — with the table the rig actually produced and the platform modelled by the fake
    kernel32. The control is the same table with a child created **after** its parent: two processes,
    nothing refused, because a rule that always refuses would pass this test's first half and break
    the `len(processes) == 1` assertion the walk exists for.
    """
    hour = 3600 * warm.FILETIME_TICKS_PER_SECOND
    table = [(24300, 1, "python.exe"), (23612, 24300, "rundll32.exe")]
    _fake_windows(monkeypatch, _FakeKernel32(table, created={24300: 5000 * hour,
                                                             23612: 4000 * hour}))
    monkeypatch.setattr(warm.os, "name", "nt")
    tree = warm.process_tree(24300)
    print(f"the rig's table: {tree} — {warm.LAST_PROCESS_WALK}")
    assert tree == {24300: "python.exe"}, tree
    assert warm.LAST_PROCESS_WALK["error"] is None, warm.LAST_PROCESS_WALK
    assert warm.LAST_PROCESS_WALK["creation"] == {"judged": 1, "reused": [23612],
                                                  "unreadable": 0}, warm.LAST_PROCESS_WALK

    _fake_windows(monkeypatch, _FakeKernel32(table, created={24300: 4000 * hour,
                                                             23612: 4000 * hour + 10}))
    tree = warm.process_tree(24300)
    assert tree == {24300: "python.exe", 23612: "rundll32.exe"}, (
        f"a worker's real child was refused by the creation-time rule: {tree} — "
        f"{warm.LAST_PROCESS_WALK}")
    assert warm.LAST_PROCESS_WALK["creation"]["reused"] == [], warm.LAST_PROCESS_WALK


# ------------------------------------------------------------------------------------------------
# 4. the Windows half: the window and the focus, on the machine that has them
# ------------------------------------------------------------------------------------------------
#: `skipif`'s reason is the run the rig owes: it names every claim this file cannot make here.
WINDOWS_ONLY = pytest.mark.skipif(os.name != "nt", reason=(
    "Windows only — nothing on Linux has a console window to show. What the rig must show, and what "
    "`test_a_worker_starts_with_no_window_and_no_focus_change` asserts there: each worker makes "
    "exactly ONE process whose image is the base python.exe (no venv redirector in the tree); NO "
    "visible top-level window belongs to any process in that tree; GetForegroundWindow is the same "
    "handle before and after; and the child still imports numpy with sys.prefix the venv."))


@WINDOWS_ONLY
def test_a_worker_starts_with_no_window_and_no_focus_change(tmp_path,
                                                            monkeypatch) -> None:  # pragma: no cover
    """The rig's `rig-flash-test.py`, run against the app's own two spawns instead of a stand-in.

    Exactly as the app starts them: the recorder's `_spawn_worker` on a real folder, and
    `core.warm.spawn_worker` on a real lap. While each child is alive, every visible top-level window
    of every process in its tree is listed, and the foreground window is compared with the one taken
    before the spawn. A console window shows up here as `(pid, 'python.exe', 'C:\\…\\python.exe')` —
    which is what the rig circled before L22.
    """
    import ctypes.wintypes as wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.IsWindowVisible.argtypes = (wintypes.HWND,)
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user32.GetWindowTextW.restype = ctypes.c_int
    enum_windows = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def foreground() -> int:
        return int(user32.GetForegroundWindow() or 0)

    def process_tree(root: int) -> dict[int, str]:
        """`pid -> image name` for `root` and its descendants — `core.warm.process_tree`.

        v0.3.28 asked this with PowerShell's `Get-CimInstance Win32_Process | … | ConvertTo-Json`,
        which is 1–2 s on the rig: the worker had exited before the first answer came back, so
        `processes` was `{}` and `len(processes) == 1` failed on a worker that had started exactly one
        process. The walk is `core.warm.process_tree`'s now — one `CreateToolhelp32Snapshot` — and it
        is measured in `test_the_process_walk_sees_a_live_child_and_is_fast` rather than in this test,
        which only needs the answer. `core/warm.py` carries the long version, with MSDN's own
        sentences and `docs/reference/win32-audit.md`'s new row.
        """
        return warm.process_tree(root)

    def visible_windows(names: dict[int, str]) -> list[tuple[int, str, str]]:
        found: list[tuple[int, str, str]] = []

        def callback(handle, _param):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
            if pid.value in names and user32.IsWindowVisible(handle):
                title = ctypes.create_unicode_buffer(256)
                user32.GetWindowTextW(handle, title, 256)
                found.append((pid.value, names[pid.value], title.value))
            return True

        user32.EnumWindows(enum_windows(callback), 0)
        return found

    def watch(spawn, what: str) -> dict:
        """Start `spawn()`, watch its tree for as long as it lives, and report what was seen.

        Every walk's answer is **merged** into `names`, not assigned over it. The old walk took 1–2 s
        and the last one to return was the one the test reported, so a worker that exited in between
        was reported as `{}`; with a walk that takes a millisecond the race is much smaller, and
        merging removes it: a pid that was seen once was there, whatever the next copy of the table
        says. `warm.LAST_PROCESS_WALK` (the cost and any error of the last walk) goes into the failure
        message, so a `{}` on the rig says whether Windows refused the snapshot.
        """
        before = foreground()
        child = spawn()
        assert child is not None, f"{what}: nothing was started"
        seen: list[tuple[int, str, str]] = []
        moved: list[int] = []
        names: dict[int, str] = {}
        deadline = time.monotonic() + 15.0
        try:
            while time.monotonic() < deadline:
                names.update(process_tree(child.pid))
                seen.extend(visible_windows(names))
                now = foreground()
                if now != before:
                    moved.append(now)
                if child.poll() is not None:
                    break
                time.sleep(0.02)
        finally:
            assert child.wait(timeout=180) == 0, f"{what}: the worker failed"
        return {"what": what, "windows": seen, "moved": moved, "processes": names,
                "walk": dict(warm.LAST_PROCESS_WALK)}

    monkeypatch.delenv(warm.SETTING, raising=False)       # the sweep must be the spawning arm
    monkeypatch.setattr(warm, "_WORKER", None)

    #: A real lap for the worker to compact, so the child lives long enough to be looked at.
    builder = Recorder(tmp_path / "fixture", _meta(), {"channels": {}}, stream=False, worker=False)
    _feed(builder, 600)
    folder = builder.close().root
    assert lap_columns.lap_files(folder), "the fixture wrote no lap"

    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker="now")
    _feed(recorder, 40)

    def spawn_recorder():
        recorder._spawn_worker(lap=1)
        return recorder._worker

    try:
        for what, spawn in (("ingest.recorder._spawn_worker", spawn_recorder),
                            ("core.warm.spawn_worker", lambda: warm.spawn_worker([folder]))):
            result = watch(spawn, what)
            print(f"{what}: processes {result['processes']}, visible windows {result['windows']}, "
                  f"foreground moved to {result['moved']}, walk {result['walk']}")
            assert result["windows"] == [], (
                f"{what} gave its process tree a visible window: {result['windows']} — this is the "
                f"freeze the rig recorded (`paused_frames`), back again")
            assert result["moved"] == [], (
                f"{what} took the foreground (now {result['moved']}): the game pauses itself when "
                f"that happens")
            assert len(result["processes"]) == 1, (
                f"{what} started a process tree, not a process: {result['processes']} — the venv "
                f"redirector is still in the way. The walk that took that answer: {result['walk']} "
                f"(v0.3.29 replaced the 1–2 s PowerShell walk with this one; if `error` is set, "
                f"Windows refused the snapshot and the number is the whole answer)")
    finally:
        recorder.worker_enabled = False
        recorder._worker = None
        recorder.close()


@WINDOWS_ONLY
def test_the_worker_runs_in_the_venv_and_can_import_numpy() -> None:            # pragma: no cover
    """L22's other half, on the machine where the substitution actually happens.

    The base `python.exe` is started for real, told where the venv is through `__PYVENV_LAUNCHER__`;
    the child must answer with the venv's `sys.prefix`, and numpy must import there — a sweep that
    cannot import numpy is a slower page at best, and a worker that cannot start is no worker.
    """
    plan = no_window.launch_argv(
        "-c", "import json, sys; import numpy; print(json.dumps({'executable': sys.executable, "
              "'prefix': sys.prefix, 'base': getattr(sys, '_base_executable', None), "
              "'numpy': numpy.__version__}))")
    assert plan["why"] in ("venv-launcher", "base"), plan
    if plan["why"] == "venv-launcher":
        assert plan["executable"] != sys.executable, (
            "the base interpreter was not the one started: the redirector still makes the window")
    finished = subprocess.run(plan["argv"], env=plan["env"], creationflags=plan["creationflags"],
                              capture_output=True, text=True, encoding="utf-8", timeout=180,
                              check=True)
    child = json.loads(finished.stdout.strip().splitlines()[-1])
    print(f"the child: {child}")
    assert child["prefix"] == sys.prefix, (child, sys.prefix)
    assert child["executable"] == sys.executable, (child, sys.executable)
