"""Every port a test binds is one the kernel chose — a number a test writes down is the fault.

**The finding, measured (Linux, 2026-12-10, base `f2d9f61`).** `tests/test_second_screen.py` is
the only file that starts a real listener, and two of its tests started it on `a_screen()`'s default,
`second_screen.DEFAULT_PORT` = **8787**, which is the app's own second-screen port:

* `test_the_live_page_is_pointed_at_the_clip_by_its_own_address_and_token`;
* `test_the_poll_reports_its_own_cost_in_api_second_screen`.

`tests/RIG-SET.md` §7 says the opposite — *"the `8787` strings are assertions about the footer, not
binds"* — and it is wrong. A `socket.bind` recorder over the socket-touching test files counted 40
binds in `test_second_screen.py` + `test_simhub.py`: 37 of them `port=0`, two of **`0.0.0.0:8787`**,
one `127.0.0.1:8766` (v01's `_free_port` probe, which closes before the next statement). Nothing else
in `tests/` binds a fixed port: every other test uses `TestClient` (no socket), `SimHubAdapter(0)` or
a child process that binds nothing.

**Why that is not red today, and is still wrong.** `SecondScreen._serve` walks `self.port` to
`self.port + PORT_TRIES - 1` — twenty candidates — so a test that loses 8787 does not fail: it binds
8788. Measured with 8787 held by another process, both tests passed and both bound **8788**, a replay
instance's own second-screen port (`8787 + (8766 - 8765)`). Only exhausting the window turns the
shift into a failure (`SecondScreenUnavailable: no free port between 8787 and 8806`). So what stands
between this suite and a red run here is *twenty ports of slack and two tests that rarely overlap* —
and under `-n auto` whether they overlap is the scheduler's decision, not the tree's. A test whose
listener silently answers on a port it did not name is a test that is not isolated, even when it is
green.

**The rule this module is.** A test never writes a port down. It asks for `EPHEMERAL` (0) and reads
the number back from the socket the kernel bound (`screen.port`, `adapter.port()`, `sock.getsockname()`).
`free_port` exists for the one caller that must *name* a port before something else binds it (a child
process's argv, a settings string), and its docstring says why it is second best. `running` is how this
tree starts a screen, and it **refuses** a screen that names its own port, so the fault is a sentence
at the door and not a mystery in a worker log.

**What is proven, and where** (`tests/test_ports.py`): two listeners in one process get two distinct
ports and both answer over a real socket; two listeners in *two* processes get two distinct ports and
both answer; a screen that names a port is refused by the helper and, when started anyway, answers on
a port that is not the one it named; and no test in `tests/` starts a screen built with a port it wrote
down.
"""

from __future__ import annotations

import socket
import urllib.request
from contextlib import contextmanager
from typing import Iterator

EPHEMERAL = 0
"""The one port number a test may write down: *the kernel decides, and the socket says which*."""

#: The app's own ports (`core/serve.py`, `core/second_screen.py`). A test may say them — the footer's
#: text is about them, and `tests/test_v01.py` pins their values — but no test may **bind** one.
APP_PORTS = (8765, 8766, 8787, 8788)


def free_port(host: str = "127.0.0.1") -> int:
    """A port that is free *now*, for a caller that must name one before the bind happens.

    Second best, deliberately: between this call and the caller's own bind the kernel may hand the
    same number to another process, and under `-n auto` there are always such intervals. Prefer
    `EPHEMERAL` and read the port back from the socket; this exists for an argv or a settings string
    that cannot carry "0" (`core.serve._free_port` has the same window and the same caveat).
    """
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind((host, EPHEMERAL))
        return int(probe.getsockname()[1])
    finally:
        probe.close()


@contextmanager
def occupied(host: str = "0.0.0.0") -> Iterator[int]:
    """A port this process holds for the length of the block — the open app, in a test.

    `0.0.0.0` because that is what a listener binds (`SecondScreen(host=…)`), so this is the same
    collision the driver's own second screen makes when the suite runs while the app is open.
    """
    held = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        held.bind((host, EPHEMERAL))
        held.listen(1)
        yield int(held.getsockname()[1])
    finally:
        held.close()


def a_listener(**kwargs):
    """A screen that will take whatever port the kernel gives it, and nothing else.

    `state` defaults to a drive that is not recording: enough for the routes the proofs read, and
    nothing that reads this machine.
    """
    from core import second_screen

    kwargs.setdefault("port", EPHEMERAL)
    kwargs.setdefault("token", "t" * second_screen.TOKEN_CHARS)
    kwargs.setdefault("state", lambda: {"recording": False, "live": {}})
    return second_screen.SecondScreen(**kwargs)


@contextmanager
def running(screen) -> Iterator:
    """Start `screen` on the kernel's port, hand it over already listening, stop it afterwards.

    Refuses a screen that names its own port: that is the fault this module exists for, and a helper
    that silently accepted it would be the place it came back. `SecondScreen.start` never fails on a
    *lost* port anyway — it walks twenty candidates — so a named port does not even buy a clear error,
    it buys a listener on a number nobody asked for.
    """
    if int(screen.port) != EPHEMERAL:
        raise ValueError(
            f"this screen names its own port ({screen.port}): a test must ask for EPHEMERAL and read "
            f"`screen.port` back, or two workers bind the same number and one of them moves to the "
            f"neighbour without saying so (see tests/ports.py)")
    screen.start()
    try:
        if int(screen.port) == EPHEMERAL:
            raise AssertionError("the listener came up without a port: the kernel assigned none")
        yield screen
    finally:
        screen.stop()


def answer(url: str, timeout: float = 5.0) -> bytes:
    """The body of one real request over a real socket — no `TestClient`, no in-process shortcut."""
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.read()
