"""No test binds a port it wrote down, and two workers cannot be given the same one.

**The specification said ports break under workers.** In this tree it is *half* true, and the half matters:
`tests/test_second_screen.py` started two listeners on the app's own second-screen port (**8787**, the
`a_screen()` default) instead of asking the kernel for one. `tests/RIG-SET.md` §7 said the opposite —
*"the `8787` strings are assertions about the footer, not binds"* — and a `socket.bind` recorder over
the socket-touching files (40 binds, 2026-12-10, the development machine) found **two binds of `0.0.0.0:8787`**, one
per test, and no other fixed port in `tests/` except v01's `_free_port` probe, which closes at once.
The replay server is not reachable from here at all: no test starts `core.serve`
(`grep -n "core\\.serve" tests/` finds imports and docstrings, never a `Popen`; the one 8766 bind is
that probe).

**Why that was not red, and why it is not safety.** `SecondScreen._serve` walks twenty candidate ports
from the one it was given (`PORT_TRIES`), so losing 8787 is not an error: measured with 8787 held,
both tests passed and both bound **8788** — a *replay* instance's second-screen port, and the next
worker's neighbour. What protects this suite is twenty ports of slack, not isolation, and under
`-n auto` whether the two tests overlap is the scheduler's decision. A green run whose listener answers
on a number it did not name is a test that is not isolated yet.

**What this file asserts.**

* **two listeners in one process** get two distinct ports, both on a real socket, both answering;
* **two listeners in two processes** — the xdist shape — get two distinct ports and both answer; the
  two children are alive at the same moment, so this is concurrency and not a sequence;
* **a named port is refused** by `tests/ports.py`'s helper, and when a screen is started on one anyway
  it answers on a port that is **not** the one it named (the 8787 → 8788 measurement, made
  deterministic with a port this process holds);
* **the audit** — no test file starts a screen built with a port it wrote down, and no test binds a
  fixed port. Two static checks over `tests/`, with the inventory printed, because the failure this
  file is about came back after a document said it could not.
* **the app's own numbers are unchanged** — 8765, 8766, 8787, 8788 and the `+20` rule in `serve.main`
  — so a test's ephemeral port cannot hide a change in what the app actually opens.

**What it cannot assert.** That no port a *worker* holds is taken by another: the kernel guarantees
that for an ephemeral bind, and the proof of the guarantee is the two-process test above. And nothing
here is a Windows claim: `tests/RIG-SET.md` says a Windows run is the only thing that can make one.
"""

from __future__ import annotations

import ast
import functools
import json
import subprocess
import sys
from pathlib import Path

import pytest

import ports

from core import second_screen, serve

REPO = Path(__file__).resolve().parents[1]
TESTS = REPO / "tests"
TOKEN = "t" * second_screen.TOKEN_CHARS

#: How a screen is built, in this tree, and which argument is its port. `a_screen` is
#: `tests/test_second_screen.py`'s own builder, `a_listener`/`running` are `tests/ports.py`'s.
SCREEN_BUILDERS = {"SecondScreen": "port", "a_screen": "port", "a_listener": "port", "running": None}

#: Every call in `tests/` that can bind a socket, and where its port comes from (0 = the first
#: positional, or a keyword of that name). `free_port` only probes, `_free_port` is the app's own.
BINDERS = {"SecondScreen": "port", "start_in_process": "port", "SimHubAdapter": "port",
           "free_port": "port", "_free_port": "port", "bind": "1"}

#: The app's own ports: a test may *say* these (the footer's text is about them, and
#: `tests/test_v01.py` pins their values) and may not bind one.
WRITTEN_DOWN = {str(port) for port in ports.APP_PORTS}

#: The call sites in `tests/` that name an app port and may, with the reason. One, and it holds
#: nothing: `_free_port` binds, reads its answer and closes before the next statement, and v01's
#: assertion is `>= REPLAY_PORT` — true whether or not the port was free, so two workers probing at
#: the same instant cannot make it red. That is the difference between this and a listener.
JUDGED_NAMED = {("test_v01.py", "test_replay_does_not_want_the_live_port")}

#: The two sites in **this** file that name or start a screen on a port on purpose, and why each is
#: safe: the first builds one that is never started (the helper must refuse it before anything binds),
#: the second starts one on a port this process already holds, and the whole point is where it lands.
#: Neither holds an app port while another worker could want it — that is the property being proved.
JUDGED_STARTS = {("test_ports.py", "test_a_written_down_port_is_not_the_port_a_listener_gets", "screen")}
JUDGED_BINDS = {("test_ports.py", "test_the_helper_refuses_a_screen_that_names_its_own_port")}


# ------------------------------------------------------------------------------ two at once, one process
def test_two_listeners_in_one_process_get_two_ports_and_both_answer() -> None:
    """The module singleton is `start_in_process`'s; a plain `SecondScreen` is one per test.

    Two of them at the same time is what `-n auto` never asks for and a *file* of tests always does:
    the two tests that used to bind 8787 both live in one file, so a worker running that file alone
    would have had them in sequence — and twenty ports of slack, not isolation, is what made it pass.
    """
    with ports.running(ports.a_listener()) as first:
        with ports.running(ports.a_listener()) as second:
            assert first.port != second.port, "the kernel gave the same port to two live sockets"
            for screen in (first, second):
                facts = json.loads(ports.answer(
                    f"http://127.0.0.1:{screen.port}/api/second-screen?t={screen.token}"))
                assert facts["port"] == screen.port, "the listener's own answer names another port"
                assert facts["polls"] == 0 and facts["token_on_disk"] is False
                assert str(screen.port) not in WRITTEN_DOWN, "a listener landed on an app port"


# ---------------------------------------------------------------------------- two at once, two processes
_CHILD = """
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
from core import second_screen
screen = second_screen.SecondScreen(port=0, token=sys.argv[2],
                                    state=lambda: {"recording": False, "live": {}})
screen.start()
print(json.dumps({"pid": os.getpid(), "port": screen.port}), flush=True)
time.sleep(float(sys.argv[3]))
"""


def _a_child(seconds: float = 30.0) -> subprocess.Popen:
    """One worker's worth: its own process, its own listener, its own port, and its port on stdout."""
    return subprocess.Popen([sys.executable, "-c", _CHILD, str(REPO), TOKEN, str(seconds)],
                            cwd=str(REPO), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8")


def _its_port(child: subprocess.Popen) -> dict:
    line = child.stdout.readline()
    assert line.strip(), f"the child never said its port: {child.stdout.read()!r}"
    return json.loads(line)


def test_two_listeners_in_two_processes_get_two_ports_and_both_answer() -> None:
    """The xdist shape, with two real processes: distinct ports, both answering, both still alive.

    Both children are started before either is asked anything, so the two listeners are open at the
    same moment — this is concurrency, not two runs in a row. What it proves is the only property a
    worker needs: the kernel never hands a bound port to a second binder, so an *ephemeral* port
    cannot be another worker's, and a *written-down* one always can.
    """
    children: list[subprocess.Popen] = []
    try:
        for _ in range(2):
            children.append(_a_child())
        said = [_its_port(child) for child in children]
        assert all(child.poll() is None for child in children), "a child died before it was asked"
        assert len({said[0]["port"], said[1]["port"]}) == 2, said
        assert len({said[0]["pid"], said[1]["pid"]}) == 2, said
        for one in said:
            assert str(one["port"]) not in WRITTEN_DOWN, one
            facts = json.loads(ports.answer(
                f"http://127.0.0.1:{one['port']}/api/second-screen?t={TOKEN}"))
            assert facts["port"] == one["port"], "the answer came from a listener on another port"
    finally:
        for child in children:
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:            # a child that will not die is a finding
                child.kill()
                child.wait(timeout=10)


# ----------------------------------------------------------------------- a port a test wrote down
def test_the_helper_refuses_a_screen_that_names_its_own_port() -> None:
    """`ports.running` is the only way this tree starts a screen, and it says no at the door.

    Without this the rule is a comment: the fault of this release was one default argument, and a helper
    that accepted `port=8787` would be the same default argument with a new home.
    """
    screen = second_screen.SecondScreen(port=second_screen.DEFAULT_PORT, token=TOKEN,
                                       state=lambda: {"recording": False, "live": {}})
    with pytest.raises(ValueError) as refused:
        with ports.running(screen):
            pytest.fail("the helper started a screen on a port the test wrote down")
    assert "EPHEMERAL" in str(refused.value) and str(second_screen.DEFAULT_PORT) in str(refused.value)
    assert screen._thread is None, "the refusal must happen before anything binds"


def test_a_written_down_port_is_not_the_port_a_listener_gets() -> None:
    """The measured fault, made deterministic: ask for a port that is held and answer on the next one.

    This is what 8787 did when the app was open (or another worker had it): the listener walked to
    8788 and the test stayed green. `PORT_TRIES` is the app's own concession to a taken port and it is
    not a test's; a test that gets a number it did not name is not isolated, so the fix is not a
    bigger window — it is `EPHEMERAL`, where the number is read back from the socket that holds it.
    """
    with ports.occupied() as held:
        screen = second_screen.SecondScreen(port=held, token=TOKEN,
                                           state=lambda: {"recording": False, "live": {}})
        screen.start()
        try:
            assert screen.port != held, "the held port was handed out twice"
            assert screen.port == held + 1, (screen.port, held)   # the walk, and only one step of it
        finally:
            screen.stop()


# ------------------------------------------------------------------------------------ the two audits
def _port_argument(call: ast.Call, how: str | None) -> ast.expr | None:
    """The expression a call passes as its port, by keyword or by the position `how` names."""
    for keyword in call.keywords:
        if keyword.arg == "port":
            return keyword.value
    if how == "port":
        return call.args[0] if call.args else None
    if how == "1" and len(call.args) > 1 and isinstance(call.args[1], ast.Tuple):
        elements = call.args[1].elts
        return elements[1] if len(elements) > 1 else None
    return None


def _callee(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _test_modules() -> list[Path]:
    return sorted(TESTS.glob("*.py"))


@functools.lru_cache(maxsize=None)
def _calls(path: Path):
    """Every call in one test module, with the function it lives in — the audit's unit is a function.

    Parsed once per process: the two audits below both walk every test module, and a second parse of
    a hundred files is a second of the standing set's budget for the same answer.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    for function in [node for node in ast.walk(tree)
                     if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        for node in ast.walk(function):
            if isinstance(node, ast.Call):
                found.append((function, node))
    return found


def test_no_test_starts_a_screen_on_a_port_it_wrote_down() -> None:
    """The audit that keeps the fault gone: a screen that names a port is never started.

    Judged by resolving, inside one function, every name a `.start()` is called on to the call that
    built it. A screen built by `a_screen`/`SecondScreen`/`ports.a_listener`/`ports.running` is judged;
    a name built by anything else (`service`, `worker`, `thread`) is printed as *not a screen*, so the
    inventory is visible and a reviewer can see the audit looked at it. `ports.py`'s own `running` is
    in that list — its screen is a *parameter* — and what guards the helper is
    `test_the_helper_refuses_a_screen_that_names_its_own_port` below, not this walk.
    """
    started: list[str] = []
    not_a_screen: set[str] = set()
    judged = 0
    for path in _test_modules():
        for function, call in _calls(path):
            if not (isinstance(call.func, ast.Attribute) and call.func.attr == "start"
                    and isinstance(call.func.value, ast.Name)):
                continue
            name = call.func.value.id
            builders = [node.value for node in ast.walk(function)
                        if isinstance(node, ast.Assign) and len(node.targets) == 1
                        and isinstance(node.targets[0], ast.Name) and node.targets[0].id == name
                        and isinstance(node.value, ast.Call)
                        and _callee(node.value.func) in SCREEN_BUILDERS]
            if not builders:
                not_a_screen.add(f"{path.name}:{call.func.lineno} {name}")
                continue
            built = builders[-1]
            argument = _port_argument(built, SCREEN_BUILDERS[_callee(built.func)])
            if argument is None:
                started.append(f"{path.name}:{call.lineno} {name} <- {_callee(built.func)}()")
            elif ast.unparse(argument) not in ("0", "ports.EPHEMERAL", "EPHEMERAL"):
                if (path.name, function.name, name) in JUDGED_STARTS:
                    judged += 1
                else:
                    started.append(f"{path.name}:{call.lineno} {name} <- "
                                   f"{_callee(built.func)}({ast.unparse(argument)})")
    print(f"\n[ports] screens started on a port this tree chose: "
          f"{'none that names a port' if not started else started} · judged sites: {judged}"
          f" · started names that are not screens: {sorted(not_a_screen)}")
    assert not started, (
        "a test starts a listener on a port it wrote down; under `-n auto` another worker can hold that "
        "number and the listener then answers on its neighbour (measured: 8787 -> 8788) without saying "
        "so. Build the screen with `tests/ports.py` and start it with `ports.running(...)`: " + str(started))


def test_no_test_binds_a_fixed_port() -> None:
    """The blunter audit: no call in `tests/` binds a port number or an app port, with one exception.

    Written as an inventory of every call that can bind — `SecondScreen`, `start_in_process`, the two
    `SimHubAdapter`s, `.bind(`, and both `free_port`s — and judged by the port expression. A literal
    that is not `0`, or a name whose text is one of the app's own ports, is the fault; `test_v01.py`'s
    probe is the one judged site (`JUDGED_NAMED`) and it holds no socket.
    """
    sites: list[tuple[str, str, str]] = []
    faults: list[str] = []
    for path in _test_modules():
        for function, call in _calls(path):
            callee = _callee(call.func)
            if callee not in BINDERS:
                continue
            argument = _port_argument(call, BINDERS[callee])
            text = ast.unparse(argument) if argument is not None else ""
            sites.append((path.name, function.name, f"{ast.unparse(call.func)}({text})"))
            if argument is None:
                continue                                   # no port: the builder's own default
            numbers = [node.value for node in ast.walk(argument)
                       if isinstance(node, ast.Constant) and isinstance(node.value, int)]
            if any(number != 0 for number in numbers):
                faults.append(f"{path.name}:{call.lineno} {callee}({text})")
            elif any(word in text for word in WRITTEN_DOWN | {"DEFAULT_PORT", "REPLAY_PORT"}):
                if ((path.name, function.name) not in JUDGED_NAMED
                        and (path.name, function.name) not in JUDGED_BINDS):
                    faults.append(f"{path.name}:{call.lineno} {callee}({text})")
    print(f"\n[ports] {len(sites)} call(s) in tests/ can bind a socket; judged by port expression: "
          f"{sorted({site[2] for site in sites})}")
    assert not faults, (
        "a test names the port it binds: " + str(faults) + ". Ask for `ports.EPHEMERAL` and read the "
        "port back from the socket (`screen.port`, `adapter.port()`); `tests/ports.py` says why.")


# ------------------------------------------------------------------------------ the app is unchanged
def test_the_app_s_own_ports_are_still_the_numbers_their_callers_say() -> None:
    """A test's ephemeral port must not be able to hide a change in what the app itself opens.

    `second_screen.DEFAULT_PORT` is 8787 and `serve.main` gives a listener `DEFAULT_PORT + (port -
    DEFAULT_PORT)`, so a live app is 8765 → 8787 and a replay 8766 → 8788. Those two numbers are the
    app's; this file is about the tests never taking them, not about moving them.
    """
    assert (serve.DEFAULT_PORT, serve.REPLAY_PORT) == (8765, 8766)
    assert second_screen.DEFAULT_PORT == 8787
    assert second_screen.DEFAULT_PORT - serve.DEFAULT_PORT == 22, "8787 is 8765 + 22, not + 20"
    source = ast.unparse(ast.parse(Path(serve.__file__).read_text(encoding="utf-8")))
    assert "second_screen.DEFAULT_PORT + (args.port - DEFAULT_PORT)" in source, (
        "a replay's second screen is 8788 because of this line; it moved, so say where it went")
    #: `second_screen.py`'s own comment says "plus 20"; the arithmetic is 22 (8765 -> 8787). The
    #: numbers are what this file judges against, and a replay's second screen is the offset applied
    #: to 8766 — 8788 either way, because it is the same offset and not a second constant.
    assert second_screen.DEFAULT_PORT + (serve.REPLAY_PORT - serve.DEFAULT_PORT) == 8788
    assert sorted(ports.APP_PORTS) == [8765, 8766, 8787, 8788]


def test_the_rig_owns_no_port_this_tree_does_not_name() -> None:
    """`APP_PORTS` is the list the two audits judge against: it must name every port the app opens."""
    imported = {serve.DEFAULT_PORT, serve.REPLAY_PORT, second_screen.DEFAULT_PORT,
                second_screen.DEFAULT_PORT + (serve.REPLAY_PORT - serve.DEFAULT_PORT)}
    assert imported == set(ports.APP_PORTS), (imported, ports.APP_PORTS)


# --------------------------------------------------------------------------- the two e2e servers
def test_no_test_starts_the_app_or_a_replay() -> None:
    """The specification's "replay server": no test starts one, and this pins that so a new one has a verdict.

    `grep` over `tests/` finds `core.serve` in imports and docstrings and never in a `Popen`; the
    second-screen listener above is the only real server the suite runs. That is why "ports break under
    `-n auto`" was half true in this tree — and the half that *would* break is worth naming before
    somebody writes it: `core.serve.main`'s port selection is a **probe**, not a reservation
    (`_free_port` binds, reads the answer and closes before `uvicorn.run` binds), so two workers
    starting the app inside that window can be handed the same number; and `--port 0` is not an
    escape either (see the arithmetic below). A test that starts the app must therefore take a port
    that is free *and hold it*, or the app needs a "0 means ask the kernel and print what you got"
    of its own — which is a change under `core/` and not this release's.
    """
    starters: list[str] = []
    for path in _test_modules():
        for function, call in _calls(path):
            if _callee(call.func) not in ("Popen", "run", "call", "check_output"):
                continue
            for node in ast.walk(call):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and (
                        node.value == "core.serve" or node.value.startswith("-m core.serve")
                        or "core.serve" in node.value.split()):
                    starters.append(f"{path.name}:{node.lineno} {node.value!r}")
    assert not starters, (
        "a test starts the app itself: " + str(starters) + ". `_free_port` is a probe and `--port 0` "
        "breaks the second screen's offset (see this test's docstring); a listener per test is "
        "`tests/ports.py`, and an app is a decision this release does not make")


def test_the_app_s_port_selection_is_a_probe_not_a_reservation() -> None:
    """Why a test may not simply hand the app a port: the app's own choice is not held.

    Three facts, all read off the app and none of them a bind of anything: `_free_port` answers its
    *preferred* port unchanged when it is free (so it is a reservation nobody keeps), and the second
    screen's port is `DEFAULT_PORT + (port - DEFAULT_PORT)` — which is 22 when the app is asked for
    port 0, a privileged port, so "ask for 0" is not available to a caller either.
    """
    assert serve._free_port(0) == 0, "_free_port is a probe: it answers what it was asked for"
    assert second_screen.DEFAULT_PORT + (0 - serve.DEFAULT_PORT) == 22, (
        "the second screen's offset rule applied to port 0 lands on 22, so a caller cannot pass 0")
