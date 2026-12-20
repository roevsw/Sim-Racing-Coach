"""The second screen: a read-only listener for a tablet, a phone or a kiosk window.

The driver's item 7 (2026-12-07) approved `docs/reference/second-screen-and-ddu.md` and asked for all
the ways built. This module is **A**: the app's own process answers a second port, carrying a page
written for a small screen (`core/live_page.py`) and one JSON poll. **E1** (a kiosk window on a second
monitor) is the button this module puts in the app's own page chrome; **C** (SimHub's Dash Studio for a
real DDU) is the how-to in the reference document, and needs no code.

**No new process.** The listener is a socket in this process, served by one extra thread that sleeps
in `epoll_wait`/`select` until a packet arrives; nothing is spawned, nothing is imported twice, and the
recorder's own threads are untouched. Measured on this machine (one drive, one tablet-shaped poll):
the thread is **1**, the poll costs **< 1 ms of CPU** and **under 1 kB** on the wire, and connecting a
second device adds no thread at all. The rig's measurement steps are in the reference document.
The one program it ever starts is the driver's own browser, on the driver's click on this PC
(`open_app_window`, 2026-12-15, below): never for a poll, a page or a tablet.

**What it can do, and what it cannot.** The route table is written out below by hand — `/`, `/pair`,
`/live`, `/report`, `/tips`, `/api/tips`, `/api/live/state`, `/api/second-screen`, `/wake.mp4`, the
home-screen install files (`/manifest.webmanifest`, `/sw.js`, the three icons) — and every one of them is
a **read**; the two routes that are not are named next. `/report` is the drive report on a
phone or tablet (`core/phone_report.py`): a finished drive, every lap with the best lap marked, the
ideal lap, the corners that cost most and the speed, throttle and brake of the best lap, built off
this listener's request path and cached, so it reads the same with the game closed. There is no route
that deletes a lap, imports a zip or ends a session, and there cannot be: those are POSTs of
`core.serve.app`, and this listener never sees that app object. A method
that is not GET or HEAD is answered **405 with a sentence**, not with the app's table, so the refusal
says what happened. `tests/test_second_screen.py` walks every POST route of `core.serve.app` and proves
this listener does not answer it.

**The two routes that are not a read.** The first (v0.3.31, the driver's item 2c): the token is kept on
disk now, so a paired device survives a restart — which means something has to be able to *stop* using
it. `POST /forget` mints a new token: it is POST (a prefetch, a link or an `<img>` cannot send it), it
answers **loopback peers only** (the control is on the driver's own PC, not on a tablet), and it needs
the current token like every other route. The second (2026-12-15): `POST /window` opens this listener's
own `127.0.0.1` live page in a window of its own on this PC, with the same three locks; it writes
nothing, and what it starts is fixed (`open_app_window`). Those two are the whole of it, and the
sentence on the refusal route still holds for reads. Why keeping the token is safe at all: the listener is private-peers-only (the peer rule, not the
token, is what keeps the internet out — the rig's `python.exe` is Allow on the Public profile and a
public address still gets a 403), it never writes anything but that token, and the token file is
`0600` where the platform has file modes, inside the install's own `.cache`.

**Who may reach it.** Private-network peers only: loopback, RFC1918 (10/8, 172.16/12, 192.168/16),
the link-local ranges and IPv6's ULA/link-local. Anything else gets a 403 with the sentence that names
the address and the rule — the listener is not a way to publish the driver's telemetry to the internet,
and a home router that forwards the port would fail closed. A **token** is required on every route,
compared with `secrets.compare_digest`, and the pairing page (the QR the driver scans) only renders
behind it.

**The address, honestly (v0.3.31, the driver's item 2a).** The rig's PC had **no private address on its
cable** — Ethernet was 203.0.113.191, a public address — so the footer and the QR said
`http://127.0.0.1:8787/live?t=…`, the driver scanned it, typed it on the tablet, and nothing worked (the
listener answered 403 through the public address, which was right and useless to read). Now: with no
address a tablet can use there is **no QR at all**, the footer carries **one sentence** saying what is
wrong and what to do, and the pairing page — which is where "look again" lives — re-reads the machine's
addresses every ten seconds and reloads itself when one appears. The QR is rebuilt when the address it
encodes changes, so it cannot point at a host the machine has left.

**Why a hand-written route table instead of a second FastAPI app.** A second `uvicorn.Server` in the
same event loop installs its own SIGINT/SIGTERM handlers (`Server.capture_signals`), so Ctrl+C would
stop the display and leave the recorder running — the wrong half. Mounting the app's own router on
another bind publishes the write routes, which is exactly what the driver asked not to happen. 120
lines of `asyncio.start_server` with a dict of GET routes has neither problem, has no dependency, and
is tested by calling `handle()` directly.

Two rules carried over from the app: `Path.parts` and never a substring test on a path, and everything
that goes into a page is escaped (the page itself sets text with `textContent`, so a track name can
never become markup).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import html
import ipaddress
import json
import os
import plistlib
import re
import secrets
import socket
import ssl
import threading
import time
import uuid
from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import parse_qs, unquote

from core import live_page, no_window, phone_app, phone_report, target_time

#: The second port: the app's own port plus 20 (8765 live -> 8787, 8766 replay -> 8788), above the
#: twenty `core.serve._free_port` scans, so two app instances never fight over the second screen.
DEFAULT_PORT = 8787
PORT_TRIES = 20

#: The token: 18 random bytes, 24 URL-safe characters. Long enough that guessing it over Wi-Fi is not
#: a thing anyone does, short enough that the QR stays a version 3 symbol at level M.
TOKEN_BYTES = 18
TOKEN_CHARS = 24

#: The poll the page runs, and the same number the app's own run page uses (`core/serve.py:812`).
POLL_MS = live_page.POLL_MS

#: **What a page may say it is holding its screen with** (v0.3.34). The page sends this with the poll
#: it already makes (`?hold=`), the listener records it per peer, and `/api/second-screen` reports it —
#: so the rig can read what a device is *really* holding without asking the driver to look at a screen
#: and describe it. Two values mean a hold and every other spelling means "nothing":
#:
#: * `wake lock` — a Screen Wake Lock sentinel is held: the one hold a page can prove;
#: * `clip` — the wake clip is **playing unmuted**: the state a platform counts as playback (the rig's
#:   v0.3.33 fault was a page that hid its line on a *tap*, whether or not playback ever started);
#: * `""` — the page is up and nothing is holding the screen. That is a **report**, not silence:
#:   `hold_by: None` means no page has told this listener anything since it started.
HOLD_LABELS: dict[str, str] = {"wake": "wake lock", "wake lock": "wake lock", "wakelock": "wake lock",
                               "clip": "clip", "video": "clip",
                               "": "", "none": "", "nothing": "", "no": ""}

#: How long a page's own report is believed. The page polls every 2 s and sends its state with the poll,
#: so a report older than three polls is a page that has stopped — a closed tab, a screen that slept, a
#: browser that was killed — and a page that is not there is not holding anything.
HOLD_STALE_S = 3 * POLL_MS / 1000.0

#: The request head is a GET line and a few headers; anything longer is not a browser asking.
MAX_REQUEST = 8192
REQUEST_TIMEOUT_S = 5.0

#: **How often the poll's answer is rebuilt, off the request path** (v0.3.32). The listener is one
#: event loop on one thread, so anything slow inside `handle()` is paid by *every* poll behind it — and
#: two things in the old path were slow by design: `service.state()` takes the recorder's lock (which the
#: frame thread holds across a blocking `_pending.put`), and `IdealCache.for_session` may build the
#: ideal lap, whose own docstring admits **85.6 s** on the 37-drive pool. The rig read the result of
#: that as `poll_max_s 170.99` with `poll_last_s 0.0015`, an average of 0.87 s over 651 polls.
#:
#: So the work moved: a **state thread** reads the recorder's state four times a second and an **ideal
#: thread** builds the ideal line when it is due, and a poll is the JSON of the two last snapshots. A
#: poll can no longer take a second, and the page says how old its numbers are (`state_age_s`) instead of
#: pretending they are fresh.
STATE_REFRESH_S = 0.25

#: A poll slower than this is one the rig should be able to see by name, not only in a maximum.
POLL_SLOW_S = 0.1

#: Where a certificate for the https listener lives when one is present: two PEM files in the install's
#: own `.cache`, beside the token. `docs/reference/second-screen-and-ddu.md` says how to make them and
#: what the driver must do on each device; with no certificate the listener is exactly what it was.
TLS_DIRECTORY_NAME = "tls"
TLS_CERT_FILE = "cert.pem"
TLS_KEY_FILE = "key.pem"

#: The ideal line is rebuilt when the drive gains a lap, and never more often than this: a page that
#: was left open on a paused game must not re-ask every two seconds.
IDEAL_TTL_S = 120.0

#: **The load promise, in one number.** The ideal lap's *first* build for a drive is 0.3-15 s on this
#: machine (the rig measured 23.2 s on a Lines page after a drive); its warm build is 0.02 s. On a
#: drive that has already been swept the warm path is the one taken, but the second screen cannot know
#: in advance which it is about to pay, so it measures the one it got: a build slower than this puts
#: the reference away for the rest of that drive (the page then says why, and the delta is simply not
#: shown) instead of paying it again every lap.
IDEAL_BUDGET_S = 1.0

#: A sector edge two folders disagree about is smaller than this on this app's data (`theory.EDGE_M`).
EDGE_SLACK_M = 0.5


# ------------------------------------------------------------------------------------------------ QR
#: The dark/light pattern of a QR symbol is not a picture: it is the encoded bytes, and a wrong table
#: entry produces a code that scans as nothing. The tables below are the QR Code Model 2 numbers
#: (codewords per block, blocks per version, alignment centres) for versions 1-10 at every correction
#: level — the range a URL of this shape needs, with room to spare. `tests/test_second_screen.py`
#: decodes every one of the 40 (version, level) symbols with a real decoder when one is installed.
_ECC_PER_BLOCK = {
    "L": {1: 7, 2: 10, 3: 15, 4: 20, 5: 26, 6: 18, 7: 20, 8: 24, 9: 30, 10: 18},
    "M": {1: 10, 2: 16, 3: 26, 4: 18, 5: 24, 6: 16, 7: 18, 8: 22, 9: 22, 10: 26},
    "Q": {1: 13, 2: 22, 3: 18, 4: 26, 5: 18, 6: 24, 7: 18, 8: 22, 9: 20, 10: 24},
    "H": {1: 17, 2: 28, 3: 22, 4: 16, 5: 22, 6: 28, 7: 26, 8: 26, 9: 24, 10: 28},
}
_BLOCKS = {
    "L": {1: 1, 2: 1, 3: 1, 4: 1, 5: 1, 6: 2, 7: 2, 8: 2, 9: 2, 10: 4},
    "M": {1: 1, 2: 1, 3: 1, 4: 2, 5: 2, 6: 4, 7: 4, 8: 4, 9: 5, 10: 5},
    "Q": {1: 1, 2: 1, 3: 2, 4: 2, 5: 4, 6: 4, 7: 6, 8: 6, 9: 8, 10: 8},
    "H": {1: 1, 2: 1, 3: 2, 4: 4, 5: 4, 6: 4, 7: 5, 8: 6, 9: 8, 10: 8},
}
_ALIGN = {
    1: (), 2: (6, 18), 3: (6, 22), 4: (6, 26), 5: (6, 30), 6: (6, 34),
    7: (6, 22, 38), 8: (6, 24, 42), 9: (6, 26, 46), 10: (6, 28, 50),
}


def _raw_modules(version: int) -> int:
    """The data-bit capacity of a version before error correction, by the spec's own arithmetic."""
    result = (16 * version + 128) * version + 64
    if version >= 2:
        count = version // 7 + 2
        result -= (25 * count - 10) * count - 55
        if version >= 7:
            result -= 36
    return result


def _data_codewords(version: int, level: str) -> int:
    return _raw_modules(version) // 8 - _ECC_PER_BLOCK[level][version] * _BLOCKS[level][version]


def _gf_mul(x: int, y: int) -> int:
    """Multiplication in GF(2^8) with the QR polynomial 0x11D."""
    z = 0
    for i in range(7, -1, -1):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree: int) -> list[int]:
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _gf_mul(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _gf_mul(root, 0x02)
    return result


def _rs_remainder(data: list[int], divisor: list[int]) -> list[int]:
    result = [0] * len(divisor)
    for value in data:
        factor = value ^ result.pop(0)
        result.append(0)
        for i, coefficient in enumerate(divisor):
            result[i] ^= _gf_mul(coefficient, factor)
    return result


def _bits(value: int, length: int) -> list[int]:
    return [(value >> i) & 1 for i in range(length - 1, -1, -1)]


def _codewords(payload: bytes, version: int, level: str) -> list[int]:
    """Byte mode, one block chain, interleaved: the data and its Reed-Solomon check bytes."""
    capacity = _data_codewords(version, level) * 8
    bits = _bits(0b0100, 4) + _bits(len(payload), 8 if version <= 9 else 16)
    for byte in payload:
        bits += _bits(byte, 8)
    if len(bits) > capacity:
        raise ValueError(f"{len(payload)} bytes do not fit a version {version}-{level} symbol")
    bits += [0] * min(4, capacity - len(bits))
    bits += [0] * (-len(bits) % 8)
    data = [int("".join(str(bit) for bit in bits[i:i + 8]), 2) for i in range(0, len(bits), 8)]
    added = 0
    while len(data) < _data_codewords(version, level):
        data.append((0xEC, 0x11)[added % 2])
        added += 1
    blocks = _BLOCKS[level][version]
    ecc_length = _ECC_PER_BLOCK[level][version]
    total = _data_codewords(version, level)
    short_length = total // blocks
    short_blocks = blocks - total % blocks
    divisor = _rs_divisor(ecc_length)
    payloads: list[list[int]] = []
    checks: list[list[int]] = []
    at = 0
    for index in range(blocks):
        size = short_length + (0 if index < short_blocks else 1)
        chunk = data[at:at + size]
        at += size
        payloads.append(chunk)
        checks.append(_rs_remainder(chunk, divisor))
    out: list[int] = []
    for index in range(short_length + 1):
        for block in payloads:
            if index < len(block):
                out.append(block[index])
    for index in range(ecc_length):
        for block in checks:
            out.append(block[index])
    return out


class _Symbol:
    """One QR symbol while it is built: the modules, which of them are function patterns, and the
    penalty the spec scores a mask with."""

    def __init__(self, version: int, level: str):
        self.version = version
        self.level = level
        self.size = version * 4 + 17
        self.mods = [[False] * self.size for _ in range(self.size)]
        self.fixed = [[False] * self.size for _ in range(self.size)]

    def put(self, row: int, col: int, dark: bool) -> None:
        self.mods[row][col] = dark
        self.fixed[row][col] = True

    def patterns(self) -> None:
        size = self.size
        for i in range(size):
            self.put(6, i, i % 2 == 0)
            self.put(i, 6, i % 2 == 0)
        for row, col in ((3, 3), (3, size - 4), (size - 4, 3)):
            for dr in range(-4, 5):
                for dc in range(-4, 5):
                    if 0 <= row + dr < size and 0 <= col + dc < size:
                        self.put(row + dr, col + dc, max(abs(dr), abs(dc)) not in (2, 4))
        centres = _ALIGN[self.version]
        for row in centres:
            for col in centres:
                if (row, col) in ((6, 6), (6, size - 7), (size - 7, 6)):
                    continue
                for dr in range(-2, 3):
                    for dc in range(-2, 3):
                        self.put(row + dr, col + dc, max(abs(dr), abs(dc)) != 1)
        self.format_bits(0)
        self.version_bits()

    def format_bits(self, mask: int) -> None:
        level_bits = {"L": 1, "M": 0, "Q": 3, "H": 2}[self.level]
        data = (level_bits << 3) | mask
        remainder = data
        for _ in range(10):
            remainder = (remainder << 1) ^ ((remainder >> 9) * 0x537)
        bits = ((data << 10) | remainder) ^ 0x5412
        size = self.size
        for i in range(6):
            self.put(i, 8, (bits >> i) & 1 != 0)
        self.put(7, 8, (bits >> 6) & 1 != 0)
        self.put(8, 8, (bits >> 7) & 1 != 0)
        self.put(8, 7, (bits >> 8) & 1 != 0)
        for i in range(9, 15):
            self.put(8, 14 - i, (bits >> i) & 1 != 0)
        for i in range(8):
            self.put(8, size - 1 - i, (bits >> i) & 1 != 0)
        for i in range(8, 15):
            self.put(size - 15 + i, 8, (bits >> i) & 1 != 0)
        self.put(size - 8, 8, True)          # the dark module, always dark, never data

    def version_bits(self) -> None:
        if self.version < 7:
            return
        remainder = self.version
        for _ in range(12):
            remainder = (remainder << 1) ^ ((remainder >> 11) * 0x1F25)
        bits = (self.version << 12) | remainder
        size = self.size
        for i in range(18):
            dark = (bits >> i) & 1 != 0
            self.put(size - 11 + i % 3, i // 3, dark)
            self.put(i // 3, size - 11 + i % 3, dark)

    def data(self, codewords: Sequence[int]) -> None:
        size = self.size
        index = 0
        right = size - 1
        while right >= 1:
            if right == 6:
                right = 5
            upward = ((right + 1) & 2) == 0
            for step in range(size):
                for offset in range(2):
                    col = right - offset
                    row = (size - 1 - step) if upward else step
                    if not self.fixed[row][col] and index < len(codewords) * 8:
                        self.mods[row][col] = (codewords[index >> 3] >> (7 - (index & 7))) & 1 != 0
                        index += 1
            right -= 2

    def mask(self, number: int) -> None:
        for row in range(self.size):
            for col in range(self.size):
                if not self.fixed[row][col] and _mask_bit(number, row, col):
                    self.mods[row][col] = not self.mods[row][col]

    def penalty(self) -> int:
        """The spec's four rules, so the chosen mask is the one a decoder finds easiest too."""
        size = self.size
        score = 0
        rows = [list(line) for line in self.mods]
        cols = [[self.mods[row][col] for row in range(size)] for col in range(size)]
        for line in rows + cols:
            run = 1
            for i in range(1, size):
                if line[i] == line[i - 1]:
                    run += 1
                else:
                    if run >= 5:
                        score += 3 + (run - 5)
                    run = 1
            if run >= 5:
                score += 3 + (run - 5)
            text = "".join("1" if value else "0" for value in line)
            for pattern in ("10111010000", "00001011101"):
                at = text.find(pattern)
                while at >= 0:
                    score += 40
                    at = text.find(pattern, at + 1)
        for row in range(size - 1):
            for col in range(size - 1):
                if (self.mods[row][col] == self.mods[row][col + 1] ==
                        self.mods[row + 1][col] == self.mods[row + 1][col + 1]):
                    score += 3
        dark = sum(sum(1 for value in line if value) for line in self.mods)
        total = size * size
        steps = (abs(dark * 20 - total * 10) + total - 1) // total - 1
        if steps > 0:
            score += steps * 10
        return score


def _mask_bit(number: int, row: int, col: int) -> bool:
    product = row * col
    if number == 0:
        return (row + col) % 2 == 0
    if number == 1:
        return row % 2 == 0
    if number == 2:
        return col % 3 == 0
    if number == 3:
        return (row + col) % 3 == 0
    if number == 4:
        return (row // 2 + col // 3) % 2 == 0
    if number == 5:
        return product % 2 + product % 3 == 0
    if number == 6:
        return (product % 2 + product % 3) % 2 == 0
    return ((row + col) % 2 + product % 3) % 2 == 0


def qr_matrix(text: str, *, level: str = "M", version: int | None = None) -> list[list[bool]]:
    """The modules of `text` encoded as a QR symbol: byte mode, the smallest version that fits."""
    payload = text.encode("utf-8")
    if version is None:
        for candidate in range(1, 11):
            count_bits = 8 if candidate <= 9 else 16
            if 4 + count_bits + 8 * len(payload) <= _data_codewords(candidate, level) * 8:
                version = candidate
                break
        else:
            raise ValueError(f"{len(payload)} bytes are longer than a version 10 symbol")
    codewords = _codewords(payload, version, level)
    best: tuple[int, _Symbol] | None = None
    for number in range(8):
        symbol = _Symbol(version, level)
        symbol.patterns()
        symbol.data(codewords)
        symbol.mask(number)
        symbol.format_bits(number)      # the format bits name the mask: drawn after it is chosen
        score = symbol.penalty()
        if best is None or score < best[0]:
            best = (score, symbol)
    assert best is not None
    return best[1].mods


def qr_svg(text: str, *, level: str = "M", scale: int = 4, border: int = 4) -> str:
    """The symbol as one `<path>`: no font, no image, no dependency — it scales on any screen."""
    modules = qr_matrix(text, level=level)
    size = len(modules)
    span = size + 2 * border
    parts = []
    for row in range(size):
        run = 0
        for col in range(size + 1):
            dark = col < size and modules[row][col]
            if dark:
                run += 1
            elif run:
                parts.append(f"M{col - run + border} {row + border}h{run}v1h-{run}z")
                run = 0
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {span} {span}" '
            f'width="{span * scale}" height="{span * scale}" role="img" '
            f'aria-label="QR code: {html.escape(text, quote=True)}" shape-rendering="crispEdges">'
            f'<rect width="{span}" height="{span}" fill="#fff"/>'
            f'<path d="{"".join(parts)}" fill="#000"/></svg>')


# ----------------------------------------------------------------------------------- the peer rule
#: The sentence a peer that is not on the private network is refused with. It names the address and
#: the rule, because a bare 403 on a tablet looks like a broken app rather than a decision.
PEER_REFUSAL = ("the second screen answers private-network addresses only (this machine, 10/8, "
                "172.16/12, 192.168/16, link-local), and {peer} is not one of them")


#: The three RFC1918 blocks and IPv6's unique-local block — named one by one, because
#: `ipaddress.IPv4Address.is_private` means "anything not globally reachable" (it answers True for the
#: TEST-NET and benchmark ranges too), and the sentence a refused peer reads names the actual rule.
PRIVATE_NETWORKS = tuple(ipaddress.ip_network(text) for text in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"))


def is_private_peer(host: str) -> bool:
    """Loopback, RFC1918, link-local, or IPv6 ULA — and nothing else.

    `ipaddress` is the authority, not a string prefix test: `192.168.1.5.evil.example` and
    `10.0.0.1` look alike to a `startswith`, and only one of them is an address. An IPv4-mapped IPv6
    peer (`::ffff:192.168.1.5`, which a dual-stack socket reports) is judged as the IPv4 it maps, and
    a zone (`fe80::1%en0`) loses its zone before the check.
    """
    text = str(host or "").split("%")[0]
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if address.is_unspecified or address.is_multicast:
        return False
    if address.is_loopback or address.is_link_local:
        return True
    return any(address in network for network in PRIVATE_NETWORKS
               if network.version == address.version)


# ----------------------------------------------------------------------------------- the reference
@dataclass(frozen=True)
class IdealLine:
    """The ideal lap as a distance -> time curve: the edges of its 200 m sectors and the times there.

    The page's delta is the driver's own lap clock minus this curve at the same distance, so it is
    only offered when the ideal is a whole lap of one chain (`complete`) and the sum is one the app
    would print (`trusted`); otherwise the page says which of the two is missing.
    """

    time_s: float
    edges_m: tuple[float, ...]
    times_s: tuple[float, ...]
    complete: bool
    trusted: bool
    sectors: int
    note: str = ""


def line_from_ideal(ideal: Any) -> IdealLine | None:
    """`analysis.theory`'s answer, as the curve the live page reads — or None with the reason."""
    sectors = list(getattr(ideal, "sectors", ()) or ())
    if not sectors:
        return None
    edges = [float(sectors[0].from_m)]
    times = [0.0]
    for sector in sectors:
        edges.append(float(sector.to_m))
        times.append(times[-1] + float(sector.time_s))
    joined = True
    for before, after in zip(sectors, sectors[1:]):
        if abs(float(after.from_m) - float(before.to_m)) > EDGE_SLACK_M:
            joined = False
    complete = bool(getattr(ideal, "complete", True)) and joined
    note = "" if complete else "the ideal lap does not cover the whole track yet"
    return IdealLine(time_s=float(getattr(ideal, "time_s", times[-1])),
                     edges_m=tuple(edges), times_s=tuple(times), complete=complete,
                     trusted=bool(getattr(ideal, "trusted", True)),
                     sectors=len(sectors), note=note)


def delta_at(line: IdealLine, distance_m: float, lap_time_s: float) -> float | None:
    """Lap clock minus the ideal's clock at `distance_m`; negative means ahead of the ideal.

    Between two sector edges the ideal's time is interpolated linearly — a second-order error of a
    few hundredths on a 200 m sector, and the page says "sector n of N" beside it, so the number is
    read as the sector-scale delta it is and never as a per-metre one.
    """
    if not line.complete or not line.trusted or len(line.edges_m) < 2:
        return None
    distance = min(max(float(distance_m), line.edges_m[0]), line.edges_m[-1])
    index = min(max(bisect_right(line.edges_m, distance) - 1, 0), len(line.edges_m) - 2)
    span = line.edges_m[index + 1] - line.edges_m[index]
    share = 0.0 if span <= 0 else (distance - line.edges_m[index]) / span
    ideal_time = line.times_s[index] + share * (line.times_s[index + 1] - line.times_s[index])
    return float(lap_time_s) - ideal_time


def sector_at(line: IdealLine, distance_m: float) -> tuple[int, int, float, float]:
    """`(which sector, how many, from_m, to_m)` — 1-based, the way a driver counts sectors."""
    index = min(max(bisect_right(line.edges_m, float(distance_m)) - 1, 0), len(line.edges_m) - 2)
    return index + 1, len(line.edges_m) - 1, line.edges_m[index], line.edges_m[index + 1]


#: The cold-build guard. `theoretical_best`'s first answer for a track nobody has built reads every
#: contributing drive's facts — measured here: **85.6 s** for the 37-drive pool in
#: `.scratch/j4/rigpool/sessions` (7.3 s for a converted pool of eight drives), against
#: **0.09 s** once that record exists. The start-up sweep (`core.warm`) builds exactly that in another
#: process at idle priority; a display must not do it in the process that records, and must not make a
#: tablet's poll wait 85 s. So the second screen asks for the ideal only when the stored ideal for this
#: car + track + layout already holds **another drive of the pool**: the pool is warm then, and the
#: build reads only the live drive's own laps.
def pool_is_warm(folder: Path, *, directory: Path | None = None) -> bool:
    """Is there a stored ideal for this drive's car+track+layout that already holds another drive?

    The record is `analysis/theory.py`'s own (`<project root>/.cache/ideal/<hash>.json`, one per
    identity and condition scope) and its `scope` is exactly `[car, track, layout]` from the drives'
    `session.json`, so this is a read of files the app already writes — never a second rule about
    which laps may be compared. A drive on its own in the record is *not* warm (that is exactly the
    case the build would pay for), and a record that cannot be read is not warm either: the answer
    only ever errs towards waiting.
    """
    from analysis import theory
    from core.session import read_json

    try:
        answer = read_json(folder / "session.json") or {}
    except (OSError, ValueError):
        return False
    identity = [str(answer.get(key) or "") for key in ("car", "track", "layout")]
    if not all(identity):
        return False
    store = Path(directory) if directory is not None else theory.ideal_directory()
    if not store.is_dir():
        return False
    here = folder.resolve()
    for path in store.glob("*.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(record, dict) or record.get("scope") != identity:
            continue
        others = [Path(name) for name in (record.get("folders") or {}) if Path(name) != here]
        if others:
            return True
    return False


#: LOCAL FIX L85: how many earlier drives of the family the second screen asks for their ideal before it
#: says there is none. The SimHub window of a drive is its own folder, so two tries can be one drive.
HISTORY_TRIES = 3


def history_ideal(folder: Path) -> tuple[Any, Path | None]:
    """The stored history's ideal lap for `folder`'s car + track + layout: `(ideal, from which drive)`.

    LOCAL FIX L85 (rig 2026-12-12, the driver: *"just use the one from history, the best one"*). The
    live drive's own ideal is `theoretical_best(folder)`, which is built **in the conditions the drive
    was driven in** — and a drive whose only lap is the out-lap has no lap to say what those are, so it
    answers "no line" (`analysis/theory.py:1523-1526`). The record the ideal is summed from is the
    stored history either way, so this asks the most recent **earlier** drive of the same family for
    its ideal: the best sectors of every drive of this car and track, in the conditions that drive was
    driven in. Measured on a copy of the drive of 2026-12-12 00:40 holding only its out-lap: 7:01.371,
    127 sectors, whole and trusted, 0.98 s the first time and 0.04 s after.

    `(None, None)` when none of the `HISTORY_TRIES` most recent earlier drives has an ideal.
    """
    from analysis import theory
    from core import ideal_overlay

    here = Path(folder)
    earlier = sorted((other for other in theory.family(here, ideal_overlay.report_folders())
                      if other.name < here.name), key=lambda other: other.name, reverse=True)
    for other in earlier[:HISTORY_TRIES]:
        ideal = ideal_overlay.ideal_lap(other)
        if ideal is not None:
            return ideal, other
    return None, None


class IdealCache:
    """`theoretical_best`'s answer for one drive, rebuilt when the drive gains a lap — with a budget.

    Why this is not simply asked every poll: `ideal_overlay.ideal_lap` is the call the Lines page
    makes, and on a drive nobody has swept yet its first answer is seconds of work. Measured on a
    converted pool of eight Nordschleife/Imola/Monza drives: **7.3 s cold**, 0.009 s warm;
    on the rig the same call inside a Lines page was 23.2 s. A second screen must not do that on a
    poll, and must not do it again every lap on a machine that cannot afford it.

    So the line is kept, and asked for again only when (a) the drive changed, (b) a lap finished **and
    the last build was cheaper than `IDEAL_BUDGET_S`**, or (c) `IDEAL_TTL_S` has passed — whichever
    comes first. A build over the budget is *timed*: it puts the retry on the two-minute clock alone
    (`_slow`), and the page says what happened instead of the app paying it again every lap.

    **LOCAL FIX L65 (rig 2026-12-11) — two changes, from one measured drive.** Both windows ran at
    about 100 % of a core for 2 min 19 s at a time, every two minutes, from lap 2 of a Nordschleife
    drive until it ended (9 min 28 s of a 23 min 35 s drive, and on into the pause), and the native
    recording's gaps over 0.1 s went 1 → 3 → 12 a lap.

    1. **The build takes one look at the sessions folder** (`core.session.one_walk`), as every page
       and the warm-up do. It did not, so each of its questions listed the whole pool again: the same
       build measured 83.0 s and 1,334,039 file checks outside `one_walk`, and 0.93 / 0.91 s and
       1,452 file checks inside it — the same ideal, sector for sector.
    2. **A line built for a drive is kept until that drive ends** (the driver's decision, 2026-12-11:
       *"use stored"*). The recording process shares its interpreter with the recorder's loop, so it
       builds the line once — the ideal as it stood when the drive began — and the laps of the drive
       being driven join the ideal after it, when the warm-up runs. Rule (b) and rule (c) above now
       apply only while there is **no** line (nothing could be built yet); once there is one, only
       (a) asks again.

    **LOCAL FIX L83 (rig 2026-12-12):** a build that *ran* and answered "no line" is asked again only
    when the drive gains a lap (and, for a slow one, the two minutes have passed too) — never on the
    clock alone, which rebuilt the same "no line" every two minutes on the lap after the out-lap. The
    clock still re-asks the cheap "is the pool warm yet" question.

    **LOCAL FIX L85 (rig 2026-12-12):** when the drive's own build has no line — its only lap is the
    out-lap — the stored history's ideal stands for it (`history_ideal`): the most recent earlier drive
    of this car and track, asked for its ideal. That line is kept for the drive like any other (L65);
    `source` names the drive it was summed for.
    """

    def __init__(self, build: Callable[[Path], Any] | None = None,
                 warm_gate: Callable[[Path], bool] | None = None,
                 history: Callable[[Path], tuple[Any, Path | None]] | None = None) -> None:
        self._build = build
        self._warm = warm_gate or pool_is_warm
        #: LOCAL FIX L85: where a drive with no timed lap of its own gets its line. The app's own
        #: cache (no `build` given) asks the stored history; a cache built with its own `build` (the
        #: tests) asks nothing unless it is handed one.
        self._history = history if history is not None else (history_ideal if build is None else None)
        #: LOCAL FIX L85: the drive the kept line was summed for — this one, or an earlier one.
        self.source: str | None = None
        self.key: tuple[str, int] | None = None
        self.line: IdealLine | None = None
        self.at = 0.0
        self.build_s: float | None = None
        self.builds = 0
        self.note = ""
        self._slow = False
        #: LOCAL FIX L83: the lap count at which a build last answered "no line" (None = it did not).
        self._none_at: int | None = None

    def for_session(self, folder: Path | None, laps_done: int) -> IdealLine | None:
        if folder is None or not folder.exists():
            self.note = "no session folder to build an ideal lap from"
            return None
        now = time.perf_counter()
        key = (folder.name, int(laps_done))
        if self.key is not None:
            same_drive = self.key[0] == key[0]
            if same_drive and self.line is not None:
                return self.line                 # LOCAL FIX L65: built once for this drive, and kept
            # LOCAL FIX L83 (rig 2026-12-12): a build that answered "no line" is asked again when the
            # drive gains a lap, not on the two-minute clock. Until the drive has a lap of its own to
            # compare, the answer is "no line" — on the lap after the out-lap the clock rebuilt it every
            # two minutes in both windows (drive of 2026-12-12 00:40: 00:50:22, 00:52:25, 00:54:23,
            # each 19–34 % of a core over a 5 s reading in both, and a 0.12–0.14 s gap with 4–5 lost
            # updates in the native recording), and nothing the answer depends on changes between two laps.
            if same_drive and self._none_at is not None and self._none_at == key[1]:
                return self.line
            if same_drive and now - self.at < IDEAL_TTL_S and (self._slow or self.key[1] == key[1]):
                return self.line
            if not same_drive:
                self.line = None
                self._slow = False
                self.build_s = None
                self._none_at = None
        if not self._warm(folder):
            # see `pool_is_warm`: the cold build is 85.6 s on the rig-shaped pool and belongs to the
            # start-up sweep, not to the process that is recording a drive
            self.note = ("the ideal lap for this track has not been built yet — the start-up sweep "
                         "builds it, and the delta appears here once it has")
            self.key, self.at = key, now
            return self.line
        build = self._build
        if build is None:
            from core import ideal_overlay

            build = ideal_overlay.ideal_lap
        started = time.perf_counter()
        from core.session import one_walk

        source: Path | None = folder
        history_failed = ""
        with one_walk():                  # LOCAL FIX L65: one look at the pool for the whole build
            try:
                ideal = build(folder)
            except Exception:             # a reference that cannot be built is not an error on a page
                ideal = None
            line = line_from_ideal(ideal) if ideal is not None else None
            if line is None and self._history is not None:
                # LOCAL FIX L85: this drive has no line of its own yet (its only lap is the out-lap,
                # so there are no conditions to build in) — the stored history's ideal stands for it
                try:
                    ideal, source = self._history(folder)
                    line = line_from_ideal(ideal) if ideal is not None else None
                except Exception as exc:  # said on the page below, never passed over
                    line, history_failed = None, f"{type(exc).__name__}: {exc}"
        took = time.perf_counter() - started
        self.build_s = round(took, 3)
        self.builds += 1
        self.key = key
        self.at = time.perf_counter()
        self._slow = took > IDEAL_BUDGET_S
        self.line = line
        self.source = (source.name if source is not None else None) if line is not None else None
        self._none_at = key[1] if self.line is None else None          # LOCAL FIX L83
        if self._slow and self.line is not None:
            self.note = (f"the ideal lap took {took:.1f} s to build on this machine; it is kept for "
                         f"the rest of this drive")
        elif self._slow:
            self.note = (f"the ideal lap took {took:.1f} s to build on this machine, so this page "
                         f"asks again after the next lap, at most every two minutes, while this "
                         f"drive is recording")
        else:
            self.note = "" if self.line is not None else "no ideal lap to compare with yet"
        if history_failed:
            self.note = f"the ideal lap of your earlier drives could not be read: {history_failed}"
        if self.line is not None and self.line.note:
            self.note = self.line.note
        return self.line


# ---------------------------------------------------------------------------------------- the answer
def _default_state() -> dict[str, Any]:
    """`core.serve.service_state()` — the recorder's live state, read in this process, never over HTTP."""
    from core import serve

    return serve.service_state()


def _session_folder(sessions_dir: Path | None, session_id: str | None) -> Path | None:
    """The live drive's folder, as a *path*, refusing anything that is not one folder name.

    `sessions_dir` is handed in by `main()` rather than read from `core.serve`, because of the way the
    app is started (`start.bat`: `python -m core.serve`): the running module is `__main__` and
    `import core.serve` is a **second copy** of it whose globals are somebody else's. Measured in
    development before the fix, a replay started that way answered `recording: false` on the second
    screen while the app was recording.
    """
    if not session_id:
        return None
    if sessions_dir is None:
        from core import serve

        sessions_dir = serve.SESSIONS_DIR
    candidate = Path(session_id)
    if candidate.is_absolute() or len(candidate.parts) != 1 or session_id in (".", ".."):
        return None
    folder = Path(sessions_dir) / candidate
    return folder if (folder / "session.json").is_file() else None


def live_payload(raw: dict[str, Any], *, ideal: IdealLine | None, ideal_note: str,
                 build_s: float | None, target_settings: Mapping[str, Any] | None = None,
                 target_problem: str = "") -> dict[str, Any]:
    """The poll's answer: the recorder's live state trimmed to what the small page draws, plus the
    ideal's line as one delta and the driver's target lap time with its projected gap.

    `target_settings` is `core.target_time.read_with_problem`'s answer, read by the state thread
    (never on the poll's request path); a test may hand one in. The gap to the target is projected
    from the same ideal lap the delta is measured against: the ideal's own total, plus the delta.

    Trimmed on purpose: `core.serve`'s own `/api/live/state` carries the live map's outline (up to
    400 points, several kB) and the warm-up's priority block, and the whole point of this page is that
    a tablet poll costs nothing. Measured here: 2 264 B for the app's answer, **under 1 kB** for this
    one.
    """
    live = raw.get("live") or {}
    crossings = [entry for entry in (live.get("crossings") or []) if isinstance(entry, dict)]
    timed = [entry for entry in crossings if entry.get("type") == "timed" and
             isinstance(entry.get("lap_time_s"), (int, float))]
    last = timed[-1] if timed else None
    #: a lap the recorder calls invalid is nobody's best; one it has not judged yet has no `valid`
    best = min((entry for entry in timed if entry.get("valid") is not False),
               key=lambda entry: float(entry["lap_time_s"]), default=None)
    lap_number = live.get("lap")
    lap_time = live.get("lap_time_s")
    distance = live.get("lap_dist_m")
    lap: dict[str, Any] = {"n": lap_number,
                           "time_s": lap_time,
                           "dist_m": distance,
                           "sector": None, "sectors": None, "from_m": None, "to_m": None}
    delta: float | None = None
    if ideal is not None and distance is not None:
        which, how_many, from_m, to_m = sector_at(ideal, float(distance))
        lap.update(sector=which, sectors=how_many, from_m=from_m, to_m=to_m)
    note = ""
    if not raw.get("recording"):
        note = "not recording"
    elif lap_number is None or lap_time is None or distance is None:
        note = "no lap in progress"
    elif live.get("link"):
        note = "from the finish to the start: the next lap has not begun"
    elif int(lap_number) < 2:
        # the first lap of a drive can be an out lap, which starts wherever the car left the pits:
        # a delta against the ideal's start would be a big number that means nothing
        note = "the first lap of a drive can be an out lap"
    elif ideal is None:
        note = ideal_note or "no ideal lap to compare with yet"
    elif not ideal.complete:
        note = ideal.note or "the ideal lap does not cover the whole track yet"
    elif not ideal.trusted:
        note = "the ideal lap is not a number the app would print"
    else:
        delta = delta_at(ideal, float(distance), float(lap_time))
    where = {key: raw.get(key) for key in ("game", "track", "layout", "car", "car_class")}
    #: the target lap time for this car, track and layout and the gap projected from the ideal lap:
    #: the delta already computed plus the ideal lap's own margin over the target (see
    #: `core.target_time`); before a lap starts, or with no ideal lap, the block says why
    target_for_lap = target_time.target_for(target_settings, where)
    gap_s: float | None = None
    if delta is not None and ideal is not None and target_for_lap is not None:
        gap_s = delta + float(ideal.time_s) - target_for_lap
    target_block = target_time.block(
        target_settings, where, gap_s=gap_s,
        gap_why=note or "no gap to the target yet",
        last_time_s=(float(last["lap_time_s"]) if last is not None else None),
        source="ideal lap", problem=target_problem)
    connected = bool(raw.get("connected"))
    return {
        "poll_ms": POLL_MS,
        "server_time_s": round(time.time(), 3),
        "recording": bool(raw.get("recording")),
        "connected": connected,
        #: No pause claim without a connection; `game_running` is False once the process table
        #: has said the game is gone (the page prints that in plain words).
        "paused": bool(raw.get("paused")) and connected,
        "game_running": raw.get("game_running"),
        "quiet_menu": bool(raw.get("quiet_menu")),
        "in_pit": bool(raw.get("in_pit")) and connected,
        "session_id": raw.get("session_id"),
        "message": raw.get("changed") or raw.get("message") or "",
        "error": raw.get("error") or "",
        **where,
        "lap": lap,
        "last": ({"n": last.get("n"), "time_s": last.get("lap_time_s")} if last else None),
        "best": ({"n": best.get("n"), "time_s": best.get("lap_time_s")} if best else None),
        "target": target_block,
        "ideal": ({"time_s": round(ideal.time_s, 3), "sectors": ideal.sectors,
                   "complete": ideal.complete, "trusted": ideal.trusted,
                   "build_s": build_s, "note": ideal.note} if ideal is not None else None),
        "delta_s": None if delta is None else round(delta, 3),
        "delta_note": note,
        "live": {"speed_kmh": live.get("speed_kmh"),
                 "condition_label": live.get("condition_label")},
        "elements": list(live_page.element_keys()),
    }


# ---------------------------------------------------------------------------------------- transport
@dataclass(frozen=True)
class Response:
    """One answer: the status, the bytes, and the headers that are the same on every route."""

    status: int
    body: bytes = b""
    content_type: str = "text/html; charset=utf-8"
    extra: tuple[tuple[str, str], ...] = ()

    def headers(self) -> list[tuple[str, str]]:
        rows = {"Content-Type": self.content_type,
                "Content-Length": str(len(self.body)),
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Connection": "close"}
        if self.status == 405:
            rows["Allow"] = "GET, HEAD"
        for name, value in self.extra:      # an extra may replace a header (a cacheable clip, an Allow)
            rows[name] = value
        return list(rows.items())


REASONS = {200: "OK", 204: "No Content", 400: "Bad Request", 401: "Unauthorized",
           403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed",
           408: "Request Timeout", 500: "Internal Server Error"}


def _text_page(title: str, sentence: str, *, status: int) -> Response:
    body = (f"<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<title>Sim Coach · {html.escape(title)}</title></head><body>"
            f"<h1>{html.escape(title)}</h1><p>{html.escape(sentence)}</p></body></html>\n")
    return Response(status, body.encode("utf-8"))


#: The routes this listener answers with GET and HEAD, and every one of them **reads** (the two that are
#: not a read are `WRITE_ROUTES`, below). A route that writes cannot be added here without that sentence
#: being false, and `tests/test_second_screen.py` walks the app's own POST routes to prove none of them
#: is reachable. `/wake.mp4` is the NoSleep clip ("Keep the screen
#: on", v0.3.31): constant bytes, so it is a read like the rest.
ROUTES: dict[str, str] = {
    "/": "pairing",
    "/pair": "pairing",
    "/live": "live",
    # the finished drive's report (`core/phone_report.py`): read-only like the rest, one drive named by
    # `?s=<session>` or the newest finished one, and another lap's corners by `?lap=<number>`
    "/report": "report",
    # the tips of a finished drive, in plain words — the top three and one sentence for a corner
    # the driver picks, read from the drive's stored report (CONTRACT §8). A read like the rest: it
    # opens no drive for writing, builds no report, and answers the newest finished drive (or the
    # `session` it names).
    "/tips": "tips",
    "/api/tips": "tips_json",
    "/api/live/state": "state",
    "/api/second-screen": "facts",
    "/wake.mp4": "wake",
    # **The certificate, so a device can trust it once** (v0.3.32, rebuilt in v0.3.34). Only answered
    # when the listener has one: on plain http there is nothing to install, and a 404 is the truth. The
    # bytes are public (a certificate is), but the route still takes the token like every other one — a
    # listener that answers one thing without it is a listener that can be found by a port scan and then
    # talked to.
    #
    # Three forms, because the three devices want different ones (the rig, 2026-12-08: `/setup.crt` as
    # PEM was *shown* on the iPad, so there was no "Profile Downloaded" and §2.3's steps had nothing to
    # act on): **PEM** for `openssl` and Android's file picker, **DER** (`.cer`) for the install prompt on
    # both platforms, and an **Apple profile** (`.mobileconfig`) for iPadOS/iPhone, which is what puts a
    # profile in Settings → General → VPN & Device Management.
    "/setup.crt": "certificate",
    "/setup.cer": "certificate_der",
    "/setup.mobileconfig": "certificate_profile",
    # **The home-screen install files**: the web app manifest, the three icons drawn from the
    # app's own wheel mark and the service worker that keeps the page shell on the device. They are
    # reads like the rest — a file the device fetches — and every one still takes the token, which
    # is why the pages' links and the manifest's own `start_url` and `src` carry `?t=`. Built by
    # `core/phone_app.py`; the manifest and the service worker are served for every listener, and
    # the offline shell registers only where the browser has a secure context (an https listener).
    "/manifest.webmanifest": "manifest",
    "/sw.js": "service_worker",
    "/icon-192.png": "icon",
    "/icon-512.png": "icon",
    "/apple-touch-icon.png": "icon",
}

#: The two routes that are not a read, and the three things each requires: POST (so no link, prefetch
#: or `<img>` can send it), a **loopback** peer (so a tablet cannot send it either) and the current token.
#: `/forget` is how the driver stops trusting a device that has the token, now that the token outlives a
#: restart (v0.3.31 item 2c). `/window` (rig 2026-12-15) opens the live page in a window of its own on
#: this PC: the driver opened the second screen from the pairing page's address link, which is a plain
#: link and so became one more tab of the browser window the app is in.
WRITE_ROUTES: dict[str, str] = {"/forget": "forget", "/window": "window"}

#: What a GET of `/window` is answered with, and what a tablet's POST to it is answered with.
WINDOW_NEEDS_POST = (
    "opening the live page in a window of its own starts the browser on this PC, so it is a POST and "
    "never a GET: a link, a bookmark or an <img> must not be able to do it. Click the address or the "
    "“Open a kiosk window” button on the pairing page on this PC.\n")
WINDOW_IS_LOCAL = (
    "opening a window is a control on this computer, not on a device: {peer} is not this machine, so "
    "nothing was opened. On a tablet or a phone, open the address itself.\n")

#: What a GET of `/forget` is answered with: a 405 that says what to do instead.
FORGET_NEEDS_POST = (
    "forgetting the paired devices mints a new token, so it is a POST and never a GET: a link, a "
    "bookmark or an <img> that could rotate the token would lock the driver out by accident. Press the "
    "\u201cforget all devices\u201d button on the pairing page on this PC.\n")

#: What a tablet's POST to it is answered with. The control is the driver's, on the machine the token
#: belongs to; a device that has been forgotten must not be able to un-forget itself.
FORGET_IS_LOCAL = (
    "forgetting the paired devices is a control on this computer, not on a device: {peer} is not this "
    "machine, so nothing was changed. Press it on the pairing page in the app's own window.\n")


def mint_token() -> str:
    """A fresh token for this run: 18 random bytes, URL-safe, compared in constant time."""
    return secrets.token_urlsafe(TOKEN_BYTES)[:TOKEN_CHARS]


#: How long a looked-up address list is used before asking again. The footer of *every* page shows the
#: address, so this is not allowed to be a `getaddrinfo` per render; a laptop that changes network
#: (Wi-Fi to Ethernet) gets the new one within half a minute, and the pairing page — which is the place
#: the driver goes when an address is wrong — asks again on every load and every ten seconds after it.
ADDRESS_TTL_S = 30.0
#: `{"private": [...], "other": [...]}` as last probed. `other` is what the sentence names when there is
#: no `private`: the rig's PC answered **203.0.113.191**, a *public* address, and saying so is what turns
#: "the tablet cannot open it" into "this PC is not on the tablet's network".
_ADDRESSES: dict[str, list[str]] = {"private": [], "other": []}
_ADDRESSES_AT = 0.0

#: The one sentence a page carries when this PC has no address a tablet can reach. In *one sentence*:
#: what is wrong, and what to do. The rig's driver spent a release on this — the footer said
#: `http://127.0.0.1:8787/live?t=…` with no explanation, and `127.0.0.1` is this PC, not their tablet.
NO_TABLET_ADDRESS = (
    "This PC has no private-network address{extra}, so a tablet or phone cannot reach the second "
    "screen — join the Wi-Fi the tablet uses on this PC, then press \u201clook again\u201d (no restart "
    "is needed).")


def no_tablet_address_sentence() -> str:
    """`NO_TABLET_ADDRESS`, naming the address that is not one when something was found at all.

    The public address is worth naming: *"203.0.113.191 is not one"* is a fact the driver can act on
    (that is their cable, and the tablet is on the Wi-Fi), while *"no private address"* alone reads like a
    bug in the app.
    """
    other = other_addresses()
    if not other:
        return NO_TABLET_ADDRESS.format(extra="")
    if len(other) == 1:
        return NO_TABLET_ADDRESS.format(extra=f" ({other[0]} is not one)")
    return NO_TABLET_ADDRESS.format(extra=" (" + ", ".join(other) + " are not ones)")


def address_report(*, fresh: bool = False) -> dict[str, list[str]]:
    """This machine's IPv4 addresses, in two lists: what a tablet can use, and what it cannot.

    The first probe is what the kernel would use to reach the home network (`connect` on a UDP socket
    sends no packet — it only asks the routing table), then whatever the host name resolves to.

    **`private`** is what a tablet on the home network can open: RFC1918 and IPv6's unique-local. Loopback
    is never in it (that is this PC) and neither is link-local (169.254/16 is what Windows gives an
    adapter with no DHCP — a tablet cannot use it either, and a QR pointing at it would be the same lie
    the rig got). **`other`** is everything else that was found, and its only job is the sentence above.

    An empty answer is cached like a full one: a machine with no network at all must not pay a
    `getaddrinfo` on every page render just because its list is empty.
    """
    global _ADDRESSES, _ADDRESSES_AT
    now = time.monotonic()
    if not fresh and _ADDRESSES_AT and now - _ADDRESSES_AT < ADDRESS_TTL_S:
        return {"private": list(_ADDRESSES["private"]), "other": list(_ADDRESSES["other"])}
    found: list[str] = []
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))       # TEST-NET-1: a route lookup, never a connection
        found.append(probe.getsockname()[0])
    except OSError:
        pass
    finally:
        probe.close()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(str(info[4][0]))
    except OSError:
        pass
    private: list[str] = []
    other: list[str] = []
    for address in found:
        if address in private or address in other:
            continue
        try:
            parsed = ipaddress.ip_address(address)
        except ValueError:
            continue
        if parsed.is_loopback or parsed.is_unspecified or parsed.is_multicast:
            continue
        if not parsed.is_link_local and is_private_peer(address):
            private.append(address)
        else:
            other.append(address)
    _ADDRESSES, _ADDRESSES_AT = {"private": private, "other": other}, now
    return {"private": list(private), "other": list(other)}


def local_addresses(*, fresh: bool = False) -> list[str]:
    """This machine's private IPv4 addresses, the one the tablet can use first — loopback never in it."""
    return address_report(fresh=fresh)["private"]


def other_addresses(*, fresh: bool = False) -> list[str]:
    """IPv4 addresses this machine has that a tablet cannot use (public, link-local) — for the sentence."""
    return address_report(fresh=fresh)["other"]


def is_loopback_peer(host: str) -> bool:
    """Is this the machine itself? The forget control answers here and nowhere else."""
    text = str(host or "").split("%")[0]
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return bool(address.is_loopback)


#: The token file: `<project root>/.cache/second_screen/token`, beside the warm claims and the ideal
#: records — the same per-install `.cache` the app already owns, never inside a drive's folder. The rig
#: saw a token on the wire in every address, so it is a secret like the session folder's own name: mode
#: 0600 where the platform has modes, and Windows' ACLs are the driver's account's either way.
TOKEN_DIRECTORY: Path | None = None
TOKEN_FILE = "token"


def token_path() -> Path:
    """Where the token is kept between runs. `set_token_directory` is what a test moves it with."""
    directory = TOKEN_DIRECTORY
    if directory is None:
        directory = Path(__file__).resolve().parent.parent / ".cache" / "second_screen"
    return Path(directory) / TOKEN_FILE


def set_token_directory(directory: str | Path | None) -> None:
    """Point the token store somewhere else — a temporary folder, for a test. `None` = the app's own."""
    global TOKEN_DIRECTORY
    TOKEN_DIRECTORY = Path(directory) if directory is not None else None


# ---------------------------------------------------------------------------------- the secure context
# **Why there is any TLS in a local app (v0.3.32).** The driver's phone and tablet went dark mid-drive
# while the page said it was holding the screen. The API that actually holds a screen,
# `navigator.wakeLock`, is only exposed in a **secure context** — https, or localhost — and
# `http://192.168.1.155:8787` is neither, so the page had no hold and no way to get one. A PWA does not
# help by itself: a service worker (and therefore an installed PWA) *also* needs a secure context, so
# the origin has to be secure first, whatever else the driver does.
#
# The listener is the half of that this file owns: two PEM files in the install's own `.cache`, found
# automatically, and `https` in every address the app prints. Nothing is generated here — a certificate
# is a decision about the driver's own machine and their devices, and Python's standard library has no
# key generation (the alternative was a new package; the driver wants fewer, not more). `make_certificate`
# below is the one command, run only when someone asks for it, and it uses `openssl` if the machine has
# one (Git for Windows ships it; Windows 11 itself does not).
TLS_DIRECTORY: Path | None = None

#: **The longest validity iOS accepts, and one reason v0.3.33's certificate was refused.** Apple's own
#: page ("Requirements for trusted certificates in iOS 13 and macOS 10.15", support.apple.com/103769,
#: read 2026-12-09): a TLS server certificate issued after 2019-07-01 must carry an ExtendedKeyUsage
#: with id-kp-serverAuth **and have a validity period of 825 days or fewer**, sign with SHA-2, use an RSA
#: key of at least 2048 bits, and present the name in the Subject Alternative Name (a CommonName is not
#: trusted). "Connections to TLS servers violating these new requirements will fail", with no way past
#: it in Safari. The 398-day rule for *public* CAs has a carve-out for a root the driver added themselves;
#: **this one has none** — a private root's leaf is refused at 826 days and accepted at 825.
MAX_TLS_DAYS = 825

#: What `make_certificate` asks for when nobody says otherwise: the cap itself, so a driver who makes a
#: certificate once has to know none of the above. v0.3.33 asked for 3650; the rig's iPad is what said no.
DEFAULT_TLS_DAYS = MAX_TLS_DAYS


def tls_directory() -> Path:
    """Where the certificate lives: `<project root>/.cache/second_screen/tls`, beside the token."""
    if TLS_DIRECTORY is not None:
        return Path(TLS_DIRECTORY)
    return Path(__file__).resolve().parent.parent / ".cache" / "second_screen" / TLS_DIRECTORY_NAME


def set_tls_directory(directory: str | Path | None) -> None:
    """Point the certificate store somewhere else — a temporary folder, for a test."""
    global TLS_DIRECTORY
    TLS_DIRECTORY = Path(directory) if directory is not None else None


def certificate_paths(directory: str | Path | None = None) -> tuple[Path, Path]:
    base = Path(directory) if directory is not None else tls_directory()
    return base / TLS_CERT_FILE, base / TLS_KEY_FILE


def find_certificate(directory: str | Path | None = None) -> tuple[Path, Path] | None:
    """The certificate and key if **both** are there and readable, else `None`.

    Both or neither: half a certificate is not a listener, and a pair that cannot be read is answered
    by `_serve` with the plain-http listener plus the reason in `error` — never by no listener at all.
    """
    certificate, key = certificate_paths(directory)
    try:
        if certificate.is_file() and key.is_file() and certificate.stat().st_size and key.stat().st_size:
            return certificate, key
    except OSError:
        return None
    return None


def certificate_der(certificate: str | Path) -> bytes:
    """The certificate as DER — the form a device installs — decoded from the PEM the listener loads.

    One file on disk (the PEM pair `ssl` wants) and three ways to hand it over: this DER (the install
    prompt on Android and the `.cer` iPadOS opens as a profile), an Apple profile
    (`certificate_profile`), and the PEM itself for `openssl` and Android's file picker. Nothing is
    written: the DER is decoded on the way out, so there is no second copy of the certificate to keep in
    step with the first. A file that is already DER is passed through rather than mangled.
    """
    data = Path(certificate).read_bytes()
    if data[:1] == b"\x30":                      # 0x30 opens a DER SEQUENCE: already a certificate
        return data
    body = "".join(line.strip() for line in data.decode("ascii", "replace").splitlines()
                   if line.strip() and not line.strip().startswith("-----"))
    return base64.b64decode(body)


def certificate_profile(certificate: str | Path, *, name: str = "Sim Coach") -> bytes:
    """An Apple configuration profile that installs the certificate as a root, as XML.

    **Why a profile and not the PEM** (the rig, 2026-12-08). `GET /setup.crt` served the certificate as
    PEM, and on the iPad that *displayed* it: no profile prompt, nothing under Settings → General →
    VPN & Device Management, so §2.3's "install it, then trust it" had nothing to act on. iPadOS
    installs a certificate from a `.mobileconfig` (or a DER `.cer`) **served as a download**: it says
    "Profile Downloaded", and Settings → General → VPN & Device Management is where it is then installed.
    This is that file — `com.apple.security.root` is the payload type a root certificate goes in, and its
    `PayloadContent` is the DER (`plistlib` writes it as `<data>`, base64).

    The identifiers are derived from the certificate's own SHA-256: installing the same profile twice
    replaces it instead of leaving two, and a **new** certificate is a new profile, so an old profile
    cannot go on vouching for a key that is gone.
    """
    der = certificate_der(certificate)
    digest = hashlib.sha256(der).hexdigest()
    profile = {
        "PayloadType": "Configuration",
        "PayloadVersion": 1,
        "PayloadIdentifier": f"local.simcoach.second-screen.{digest[:12]}",
        "PayloadUUID": str(uuid.UUID(digest[:32])),
        "PayloadDisplayName": name,
        "PayloadDescription": ("Trusts this PC's Sim Coach listener, so the second screen can hold "
                              "this device's screen awake."),
        "PayloadOrganization": "Sim Coach",
        "PayloadRemovalDisallowed": False,
        "PayloadContent": [{
            "PayloadType": "com.apple.security.root",
            "PayloadVersion": 1,
            "PayloadIdentifier": f"local.simcoach.second-screen.root.{digest[:12]}",
            "PayloadUUID": str(uuid.UUID(digest[32:64])),
            "PayloadDisplayName": name,
            "PayloadCertificateFileName": "simcoach.cer",
            "PayloadContent": der,
        }],
    }
    return plistlib.dumps(profile, fmt=plistlib.FMT_XML, sort_keys=False)


def certificate_report(certificate: str | Path) -> dict[str, Any]:
    """What the certificate on disk **actually says**, read back against Apple's rules.

    Not a description of what `make_certificate` asked openssl for: the file that was written is read
    again and decoded — `ssl`'s own parser gives the subject alternative names and the two dates, and
    `openssl x509 -text` (the tool that made it is on the machine that made it) gives the signature
    algorithm and the extensions. Every check is a rule a real device enforces, and each one is a reason
    the rig's v0.3.33 certificate was refused:

    * 825 days or fewer (`MAX_TLS_DAYS`) — it asked for 3650;
    * `CA:TRUE`, so a device will install it as a root at all;
    * `keyUsage` with `Certificate Sign`, `Digital Signature` and `Key Encipherment`;
    * `extendedKeyUsage serverAuth`, required by Apple on a certificate issued after 2019-07-01;
    * the names in the **Subject Alternative Name**, never in the CommonName;
    * a SHA-2 signature and an RSA key of at least 2048 bits.

    `ok` is `problems == []`, and a problem is a sentence the driver can act on. A machine without
    `openssl` still decodes the dates and the names (CPython's parser) and then says which checks it
    could not make instead of claiming them.
    """
    certificate = Path(certificate)
    report: dict[str, Any] = {"certificate": str(certificate), "days": None, "not_before": "",
                              "not_after": "", "names": [], "signature": "", "ca": None,
                              "server_auth": None, "key_usage": "", "ok": False, "problems": [],
                              "extensions": {}, "checked": []}
    problems: list[str] = report["problems"]
    try:
        decoded = ssl._ssl._test_decode_cert(str(certificate))       # CPython's own decoder
    except (OSError, ValueError, AttributeError) as exc:
        problems.append(f"the certificate could not be decoded ({type(exc).__name__}: {exc})")
        return report
    names = []
    for kind, value in decoded.get("subjectAltName", ()):
        names.append(f"DNS:{value}" if kind == "DNS" else f"IP:{value}")
    report["names"] = names
    report["not_before"] = decoded.get("notBefore", "")
    report["not_after"] = decoded.get("notAfter", "")
    format_ = "%b %d %H:%M:%S %Y %Z"
    try:
        started = datetime.strptime(report["not_before"], format_)
        finished = datetime.strptime(report["not_after"], format_)
        report["days"] = int((finished - started).days)
    except ValueError:
        problems.append("the certificate's two dates could not be read")
    if report["days"] is not None:
        report["checked"].append("validity")
        if report["days"] > MAX_TLS_DAYS:
            problems.append(f"it is valid for {report['days']} days: iOS accepts {MAX_TLS_DAYS} at "
                            f"most and refuses the connection (make it again with the one command)")
    if not any(name.startswith(("DNS:", "IP:")) for name in names):
        problems.append("it carries no subject alternative name, and a device checks the address it "
                        "opened (a CommonName is not trusted)")
    else:
        report["checked"].append("subject alternative name")
    import shutil
    import subprocess
    openssl = shutil.which("openssl")
    if openssl is None:
        problems.append("openssl is not on this machine, so the extensions and the signature could "
                        "not be checked (the dates and names above were)")
        return report
    try:
        done = subprocess.run([openssl, "x509", "-noout", "-text", "-in", str(certificate)],
                              capture_output=True, timeout=60,
                              creationflags=no_window.hidden_console_flags())
    except (OSError, subprocess.SubprocessError) as exc:
        problems.append(f"openssl could not read the certificate back ({type(exc).__name__}: {exc})")
        return report
    text = (done.stdout or b"").decode("utf-8", "replace")
    if done.returncode != 0 or not text:
        problems.append("openssl could not read the certificate back: " +
                        ((done.stderr or b"").decode("utf-8", "replace").strip() or "no answer"))
        return report
    #: **how many times each extension appears** (v0.3.35). A machine's own `openssl.cnf` can add an
    #: extension beside the app's, and a duplicated `basicConstraints` is exactly the sort of file that
    #: `openssl x509 -text` prints happily and `ssl.load_cert_chain` refuses (`[X509V3:
    #: INVALID_CERTIFICATE]`, the rig's v0.3.34 run). Counted rather than assumed.
    counts = {name: len(re.findall(pattern, text)) for name, pattern in (
        ("basicConstraints", r"X509v3 Basic Constraints:"),
        ("keyUsage", r"X509v3 Key Usage:"),
        ("extendedKeyUsage", r"X509v3 Extended Key Usage:"),
        ("subjectAltName", r"X509v3 Subject Alternative Name:"))}
    report["extensions"] = counts
    doubled = sorted(name for name, count in counts.items() if count > 1)
    if doubled:
        problems.append("the certificate carries more than one " + ", ".join(doubled) + ": something "
                        "added an extension beside the ones asked for (a machine's own openssl.cnf "
                        "does this), and Python refuses such a file ([X509V3: INVALID_CERTIFICATE])")
    #: **nothing else may be in it** (v0.3.35): with the old command the machine's `openssl.cnf` reached
    #: the certificate — measured here, a config's `[v3_ca]` added `nameConstraints` and a Netscape
    #: comment beside the four the app asked for, and a name constraint is not harmless: an Apple device
    #: checks the address it opened against it and refuses a certificate that does not permit it.
    block = ""
    at = text.find("X509v3 extensions:")
    if at >= 0:
        stop = text.find("\n    Signature Algorithm", at)
        block = text[at:stop if stop > at else len(text)]
    ends = [title.strip() for title in
            re.findall(r"^ {12}([A-Za-z0-9][^:\n]{0,60}):", block, flags=re.MULTILINE)]
    beyond = sorted({title[7:] if title.startswith("X509v3 ") else title for title in ends}
                    - {"Basic Constraints", "Key Usage", "Extended Key Usage",
                       "Subject Alternative Name", "Subject Key Identifier",
                       "Authority Key Identifier"})
    report["other_extensions"] = beyond
    if beyond:
        problems.append("it carries extension(s) the app never asked for: " + ", ".join(beyond)
                        + " — a machine's own openssl.cnf does this, and a name constraint can make a "
                          "device refuse the certificate")
    signature = re.search(r"Signature Algorithm:\s*(\S+)", text)
    report["signature"] = signature.group(1) if signature else ""
    if report["signature"].lower().startswith("sha") and not report["signature"].lower().startswith("sha1"):
        report["checked"].append("signature")
    else:
        problems.append(f"the signature algorithm is {report['signature'] or 'missing'}: iOS wants "
                        f"SHA-2")
    if re.search(r"Public-Key:\s*\((\d+) bit\)", text) and int(
            re.search(r"Public-Key:\s*\((\d+) bit\)", text).group(1)) >= 2048:
        report["checked"].append("key size")
    else:
        problems.append("the key is smaller than 2048 bits: iOS refuses it")
    report["ca"] = "CA:TRUE" in text
    if report["ca"]:
        report["checked"].append("CA:TRUE")
    else:
        problems.append("basicConstraints does not say CA:TRUE, so a device will not install it as a "
                        "root (Android's \"install a CA certificate\" refuses it)")
    report["key_usage"] = ""
    found_usage = re.search(r"Key Usage:[^\n]*\n\s*([^\n]+)", text)
    if found_usage:
        report["key_usage"] = found_usage.group(1).strip()
    missing = [word for word in ("Certificate Sign", "Digital Signature", "Key Encipherment")
               if word not in report["key_usage"]]
    if missing:
        problems.append("the key usage is missing " + ", ".join(missing) + " (a root that never "
                        "signs and a server that cannot key-encipher are not this pair's jobs)")
    else:
        report["checked"].append("key usage")
    report["server_auth"] = "TLS Web Server Authentication" in text
    if report["server_auth"]:
        report["checked"].append("serverAuth")
    else:
        problems.append("extendedKeyUsage does not name serverAuth, which Apple requires on a "
                        "certificate issued after 2019-07-01")
    report["ok"] = not problems
    return report


def _certificate_config(names: Sequence[str], *, common_name: str = "Sim Coach") -> str:
    """The one `openssl req` configuration this app uses — and the only file openssl reads for it.

    **Why a file of our own** (v0.3.35, the rig's fault 1). `openssl req` reads a configuration from
    `OPENSSL_CONF` or from the path the binary was compiled with — Git for Windows ships one — and
    anything its `[req] x509_extensions` names is applied to the request. Handing it this file instead
    means the certificate is the one the app wrote: the same four extensions, on every machine, with
    nothing of the machine's beside them. A **duplicated** `basicConstraints` is one of the ways a file
    reads fine under `openssl x509 -text` and is refused by Python (`[X509V3: INVALID_CERTIFICATE]`,
    which is what the rig's v0.3.34 run hit), so the fewer hands on the extension list the better.
    """
    dns: list[str] = []
    ips: list[str] = []
    for name in names:
        kind, _, value = str(name).partition(":")
        (ips if kind.upper() == "IP" else dns).append(value)
    lines = ["# Sim Coach's own openssl configuration, written by core/second_screen.make_certificate.",
             "# Nothing from this machine's openssl.cnf can add an extension to the certificate.",
             "[req]", "distinguished_name = simcoach_dn", "prompt = no",
             "x509_extensions = simcoach_ext", "",
             "[simcoach_dn]", f"CN = {common_name}", "",
             "[simcoach_ext]",
             "basicConstraints = critical, CA:TRUE",
             "keyUsage = critical, digitalSignature, keyEncipherment, keyCertSign",
             "extendedKeyUsage = serverAuth",
             "subjectAltName = @simcoach_names", "",
             "[simcoach_names]"]
    lines += [f"DNS.{index} = {name}" for index, name in enumerate(dns, start=1)]
    lines += [f"IP.{index} = {name}" for index, name in enumerate(ips, start=1)]
    return "\n".join(lines) + "\n"


def certificate_loads(certificate: str | Path, key: str | Path) -> tuple[bool, str]:
    """Can `ssl` load this pair for a TLS server? — **the call the listener makes**, made once here.

    v0.3.35, the rig's fault 1: `make_certificate` asked `openssl` for a file and then checked it with
    `openssl`'s own reader, and the rig's Python refused the very file it had just made
    (`ssl.SSLError: [X509V3: INVALID_CERTIFICATE]` on `load_cert_chain`). A certificate nothing can
    serve is not a certificate, so the generation is judged by the call that will use it. Answers
    `(True, "")` or `(False, "<exception>: <text>")` — the platform's own words, which is what a rig
    report needs.
    """
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(certificate), str(key))
    except (OSError, ValueError, ssl.SSLError) as exc:
        return False, f"{type(exc).__name__}: {exc}"
    return True, ""


def make_certificate(addresses: Sequence[str] | None = None, *, days: int = DEFAULT_TLS_DAYS,
                     directory: str | Path | None = None) -> dict[str, Any]:
    """Make the self-signed certificate the devices trust once, with `openssl`, and say what happened.

    This is **not** called by the app: it is the one command behind the https route in
    `docs/reference/second-screen-and-ddu.md`, exposed here so the command and the app cannot disagree
    about where the files go or what is in them. Everything in it is a rule a device enforces, and each
    one was a reason a real device refused v0.3.33's certificate:

    * **825 days** (`MAX_TLS_DAYS`, the cap iOS applies to a private root too) — v0.3.33 asked for
      3650, and the iPad would not trust the listener;
    * **`basicConstraints critical, CA:TRUE`** — without it the file is not a root a device will install
      as one, and Android's "install a CA certificate" rejects it;
    * **`keyUsage critical, digitalSignature, keyEncipherment, keyCertSign`** and **`extendedKeyUsage
      serverAuth`** — Apple requires the serverAuth OID on any certificate issued after 2019-07-01;
    * **subject alternative names**: `simcoach.local`, `localhost` and `127.0.0.1` (the kiosk window on
      this PC) always, plus **this PC's own addresses** — `addresses`, and `None` means "read them from
      this machine", which is what a driver typing one command wants. Apple does not trust a
      CommonName, and a device checks the address the driver opened;
    * **sha256** for the signature, with an RSA key of 2048 bits.

    **The extensions live in a configuration file of the app's own** (`_certificate_config`), passed as
    `-config` (v0.3.35): `openssl req` otherwise reads the machine's `openssl.cnf` — Git for Windows
    ships one — and its `[req] x509_extensions` would add extensions beside the ones asked for.

    **The file is then judged by the call the listener makes** (`certificate_loads`), not by the tool
    that made it: the rig's v0.3.34 run made a certificate `openssl` read happily and
    `ssl.SSLContext.load_cert_chain` refused (`[X509V3: INVALID_CERTIFICATE]`).

    `days` is **clamped** to `MAX_TLS_DAYS` rather than obeyed: a certificate this app makes is one iOS
    accepts, so a request for ten years comes back as 825 days with `clamped` saying so.

    Answers `{"ok", "directory", "certificate", "key", "config", "names", "days", "days_asked",
    "clamped", "command", "openssl", "loads", "load_error", "error", "report"}`, where `report` is
    `certificate_report`'s reading of the file that was written — the command is not trusted to have
    done what it was asked — and `loads`/`load_error` are `certificate_loads`'s answer, in the
    platform's own words. Never raises: a machine with no `openssl` keeps the clip fallback, which is a
    sentence and not a stack trace.
    """
    import shutil
    import subprocess

    certificate, key = certificate_paths(directory)
    config = certificate.parent / "simcoach.cnf"
    if addresses is None:
        addresses = local_addresses()
    names = ["DNS:simcoach.local", "DNS:localhost", "IP:127.0.0.1"]
    for address in addresses:
        text = str(address or "").strip()
        if not text:
            continue
        try:
            ipaddress.ip_address(text)
        except ValueError:
            names.append(f"DNS:{text}")
        else:
            names.append(f"IP:{text}")
    wanted = int(days)
    used = max(1, min(wanted, MAX_TLS_DAYS))
    command = ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256",
               "-days", str(used), "-keyout", str(key), "-out", str(certificate),
               "-config", str(config), "-subj", "/CN=Sim Coach"]
    answer: dict[str, Any] = {"ok": False, "directory": str(certificate.parent),
                              "certificate": str(certificate), "key": str(key),
                              "config": str(config), "names": names,
                              "days": used, "days_asked": wanted, "clamped": used != wanted,
                              "command": " ".join(command), "openssl": "",
                              "loads": False, "load_error": "not tried", "error": "", "report": None}
    openssl = shutil.which("openssl")
    if openssl is None:
        answer["error"] = ("openssl was not found on this machine, so no certificate was made. The "
                           "second screen stays on http, where the live page keeps its one line while "
                           "nothing holds the screen — and the clip it plays is the fallback. Git for "
                           "Windows ships an openssl; Windows 11 itself does not.")
        return answer
    try:
        certificate.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(_certificate_config(names), encoding="utf-8", newline="\n")
        #: `creationflags=no_window.hidden_console_flags()` is `CREATE_NO_WINDOW` (0x08000000) on
        #: Windows and 0 elsewhere. `openssl.exe` is a console program: started without it, it gets a
        #: console window, and a window that takes the foreground makes AMS2 pause itself — the rule
        #: this whole app is built around. Nothing in the app calls this function (only a person, from
        #: the command in `docs/reference/second-screen-and-ddu.md`, and a test), and a person who runs
        #: it while the game is up must not lose the window either.
        done = subprocess.run([openssl] + command[1:], capture_output=True, timeout=120,
                              creationflags=no_window.hidden_console_flags())
        version = subprocess.run([openssl, "version"], capture_output=True, timeout=60,
                                 creationflags=no_window.hidden_console_flags())
        answer["openssl"] = (version.stdout or b"").decode("utf-8", "replace").strip()
    except (OSError, subprocess.SubprocessError) as exc:
        answer["error"] = f"{type(exc).__name__}: {exc}"
        return answer
    if done.returncode != 0 or not (certificate.is_file() and key.is_file()):
        answer["error"] = (done.stderr or b"").decode("utf-8", "replace").strip() or (
            f"openssl answered {done.returncode}")
        return answer
    reading = certificate_report(certificate)
    answer["report"] = reading
    #: **the listener's own call, made here** (v0.3.35): a file the app cannot serve is not a
    #: certificate, however happily `openssl` reads it back
    answer["loads"], answer["load_error"] = certificate_loads(certificate, key)
    answer["ok"] = bool(reading["ok"]) and bool(answer["loads"])
    if not answer["ok"]:
        problems = list(reading["problems"])
        if not answer["loads"]:
            problems.append("Python will not load it as a server certificate ("
                            + str(answer["load_error"]) + ")")
        answer["error"] = "; ".join(problems)
    return answer


def read_token(path: str | Path) -> str:
    """The token from disk, or `""` for anything that is not one.

    A file that is missing, unreadable or not shaped like a token is not an error: it means "mint one".
    The shape is checked because this file is the one thing a person can edit by hand, and a token with
    a newline or a space in it would break the compare rather than pairing.
    """
    try:
        text = Path(path).read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return ""
    if not 8 <= len(text) <= 64 or not all(character.isalnum() or character in "-_" for character in text):
        return ""
    return text


def write_token(path: str | Path, token: str) -> None:
    """Put the token on disk atomically and, where the platform has file modes, private to this user.

    Written to a sibling and `os.replace`d over the old one: a kill test or a power cut must never leave
    half a token behind, because half a token is a device that has to pair again with no explanation.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".new")
    handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(handle, (token + "\n").encode("utf-8"))
    finally:
        os.close(handle)
    try:
        os.chmod(temporary, 0o600)           # Windows has no mode to set; this is for the other platforms
    except OSError:
        pass
    os.replace(temporary, path)


class SecondScreenUnavailable(RuntimeError):
    """The listener could not bind. `main()` says so and runs without it — never no app at all."""


class SecondScreen:
    """The listener, its token, its route table and the one cache the poll reads."""

    def __init__(self, *, port: int = DEFAULT_PORT, host: str = "0.0.0.0",
                 token: str | None = None, state: Callable[[], dict[str, Any]] | None = None,
                 sessions_dir: str | Path | None = None,
                 ideal: IdealCache | None = None,
                 report_cache: "phone_report.PhoneReportCache | None" = None,
                 token_file: str | Path | None = None,
                 certificate: tuple[str | Path, str | Path] | None = None,
                 targets: Callable[[], tuple[Mapping[str, Any], str]] | None = None) -> None:
        #: `token_file` is None for a measurement, a kiosk and every test: a token in memory, gone with
        #: the process. `main()` passes the app's own path so a paired tablet survives a restart (v0.3.31
        #: item 2c) — and when the file has no usable token, the minted one is written there at once, so
        #: a device that pairs now is not forgotten by the next start.
        self._token_file = Path(token_file) if token_file is not None else None
        #: `(certificate, key)`, both PEM, or None for plain http (v0.3.32). The reason it exists is the
        #: driver's screen going dark: `navigator.wakeLock` needs a **secure context**, and
        #: `http://192.168.1.155:8787` is not one. This is the listener's half of that fix; the
        #: certificate itself is the driver's (one file the device trusts once), and with no certificate
        #: the listener behaves exactly as it did.
        self._certificate = (str(certificate[0]), str(certificate[1])) if certificate else None
        stored = read_token(self._token_file) if (token is None and self._token_file is not None) else ""
        self.token = token or stored or mint_token()
        if token is None and self._token_file is not None and not stored:
            try:
                write_token(self._token_file, self.token)
            except OSError:
                # a token that cannot be kept is not a reason to lose the listener: it lives in memory
                # for this run, `token_on_disk` says so, and the driver's page still pairs
                self._token_file = None
        self.port = int(port)
        self.host = host
        self.error = ""
        self.polls = 0
        self.poll_bytes = 0
        #: The poll's own wall clock, measured inside the listener: `poll_last_s` is the last one,
        #: `poll_total_s` the running total and `poll_max_s` the worst one. `poll_cpu_s`/
        #: `poll_cpu_total_s` are the v0.3.30 names of the same two numbers — the reference document and
        #: the rig's step 8d call them that, and they were never CPU time: they are the wall clock from
        #: the request head to the answer.
        #:
        #: **v0.3.32 splits the number** (the rig's step 10d read `poll_max_s 170.99` against a last poll
        #: of 1.5 ms). `poll_wait_s` is accept → request head: the tablet's own socket, a sleeping radio,
        #: nothing this listener did. `poll_last_s`/`poll_max_s` are head → answer: this process's work,
        #: and after v0.3.32 that is the JSON of a snapshot, never a build. `poll_max_at` says when the
        #: worst one was, so a maximum can be looked up instead of guessed at.
        self.poll_last_s = 0.0
        self.poll_total_s = 0.0
        self.poll_max_s = 0.0
        self.poll_max_at: float | None = None
        self.poll_wait_s = 0.0
        self.poll_max_wait_s = 0.0
        self.poll_slow = 0
        self.poll_timeouts = 0
        self.poll_bytes_total = 0
        self.poll_cpu_s = 0.0
        self.poll_cpu_total_s = 0.0
        #: The two snapshots a poll is answered from, and the threads that keep them.
        self._raw: dict[str, Any] = {}
        self._raw_at = 0.0
        self._raw_took = 0.0
        self._raw_reads = 0
        #: the driver's target lap times, read beside the recorder's state (cached on the file's
        #: stamp in `core.target_time`), and the sentence when the file could not be used
        self._targets = targets or target_time.read_with_problem
        self._target_settings: dict[str, Any] = {}
        self._target_problem = ""
        self._ideal_line: IdealLine | None = None
        self._ideal_note = ""
        self._ideal_at = 0.0
        self._ideal_took: float | None = None
        self._ideal_key: tuple[str, int] | None = None
        self._readers: list[threading.Thread] = []
        self._reader_stop: threading.Event | None = None
        self.ideal_builds = 0
        self.forgotten = 0               # how many times the paired devices were forgotten this run
        #: What each device's page last said it was holding its screen with (v0.3.34), keyed by peer.
        #: Written only from `handle()`, which runs on the listener's one event-loop thread, so there is
        #: no lock — and only in memory: a restart means "no page has said anything yet", which is true.
        self._holds: dict[str, dict[str, Any]] = {}
        #: A report's own order (v0.3.35): **the newest report wins, not the smallest age**. On Windows
        #: `time.monotonic()` advances in the 15.625 ms timer tick, so two reports inside one tick carry
        #: the *same* `at` — and the rig's listener then answered with the older device's "wake lock"
        #: where the newer one had said "clip". One counter, taken on the listener's one thread.
        self._hold_seq = 0
        self.hold_reports = 0
        self._state = state or _default_state
        self._sessions_dir = Path(sessions_dir) if sessions_dir is not None else None
        self._ideal = ideal or IdealCache()
        #: The drive report's built payloads (`core/phone_report.py`). Its worker thread is started by
        #: the first report request and never by `start()`, so a listener nobody asks for a report still
        #: adds the three threads `test_the_listener_adds_three_threads_and_no_process` counts.
        self._report_cache = (report_cache if report_cache is not None
                              else phone_report.PhoneReportCache(sessions_dir=self._sessions_dir))
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server: asyncio.AbstractServer | None = None
        self._stop_event: asyncio.Event | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        #: The QR's SVG **and the address it encodes**. Encoding one costs 3.8 ms and 4.3 kB, so it is
        #: drawn once per address rather than per render — but keyed by the address, because the rig's
        #: footer kept showing the symbol of an address the machine had left (v0.3.31 item 2a).
        self._qr_for: tuple[str, str] | None = None

    # -- what the driver is shown -------------------------------------------------------------
    @property
    def scheme(self) -> str:
        """`https` when the listener has a certificate, `http` when it does not. One place, because
        every address the app prints, draws as a QR or opens carries it."""
        return "https" if self._certificate else "http"

    def urls(self, host: str) -> dict[str, str]:
        base = f"{self.scheme}://{host}:{self.port}"
        return {"pair": f"{base}/pair?t={self.token}",
                "live": f"{base}/live?t={self.token}",
                "report": f"{base}/report?t={self.token}"}

    def qr_markup(self) -> str:
        """The live address as a QR symbol, as SVG — or `""` when no tablet could use an address.

        **Never a QR for `127.0.0.1`** (the rig, 2026-12-07): a symbol is an instruction to scan, and
        scanning the loopback address tells a tablet to open *itself*. With no private address there is
        nothing to draw, so nothing is drawn and the footer carries the sentence instead.
        """
        address = self.tablet_address()
        if address is None:
            self._qr_for = None
            return ""
        if self._qr_for is None or self._qr_for[0] != address:
            self._qr_for = (address, qr_svg(self.urls(address)["live"]))
        return self._qr_for[1]

    def tablet_address(self) -> str | None:
        """The address the QR and the footer's text are about: `None` when there is not one."""
        addresses = self.addresses()
        return addresses[0] if addresses else None

    def primary_address(self) -> str:
        """The first address a tablet can use, or loopback when there is none — for a *local* link only.

        The kiosk window on this machine is the one thing `127.0.0.1` is good for, so it stays the
        fallback here; anything shown as an address for a *device* goes through `tablet_address()`.
        """
        return self.tablet_address() or "127.0.0.1"

    def addresses(self) -> list[str]:
        return local_addresses()

    def facts(self, *, fresh: bool = False) -> dict[str, Any]:
        """What this run's address, port and poll actually are — the numbers the rig's step 8d reads.

        Every field is a measurement or a decision, never a claim: `addresses` is empty when there is no
        address a tablet can use (and `other_addresses` then says what there is instead), `polls` and the
        three `poll_*_s` fields are this listener's own counters, and `token_on_disk` says whether a
        restart will keep the token.
        """
        report = address_report(fresh=fresh)
        addresses = report["private"]
        return {"port": self.port,
                "scheme": self.scheme,
                "secure_context": self.scheme == "https",
                "addresses": addresses,
                "other_addresses": report["other"],
                "tablet_url": (self.urls(addresses[0])["live"] if addresses else None),
                "pair_url": self.urls("127.0.0.1")["pair"],
                "live_url_local": self.urls("127.0.0.1")["live"],
                "live_urls": {address: self.urls(address)["live"] for address in addresses},
                "poll_ms": POLL_MS,
                "poll_last_s": self.poll_last_s,
                "poll_total_s": self.poll_total_s,
                "poll_max_s": self.poll_max_s,
                "poll_max_at": self.poll_max_at,
                "poll_wait_s": self.poll_wait_s,
                "poll_max_wait_s": self.poll_max_wait_s,
                "poll_slow": self.poll_slow,
                "poll_timeouts": self.poll_timeouts,
                "state_age_s": self.state_age_s(),
                "state_read_ms": round(self._raw_took * 1000.0, 2),
                "state_reads": self._raw_reads,
                "ideal_build_s": self._ideal_took,
                # LOCAL FIX L85: the drive the kept line was summed for (an earlier one = history's)
                "ideal_from": getattr(self._ideal, "source", None),
                "ideal_at": (round(self._ideal_at, 1) if self._ideal_at else None),
                "polls": self.polls,
                "poll_bytes_last": self.poll_bytes,
                "poll_bytes_total": self.poll_bytes_total,
                "poll_note": ("`poll_last_s`/`poll_max_s` are wall clock from the request head to the "
                              "answer being built: this listener's own work, and it is a snapshot of "
                              "`state_age_s` seconds ago, never a build. `poll_wait_s` is the other "
                              "half — accept to request head — which is the tablet's socket and radio, "
                              "and the socket and the radio are not in either number."),
                "token_chars": len(self.token),
                "token_on_disk": self._token_file is not None,
                "hold": self.hold_report(),
                "forgotten": self.forgotten}

    # -- what the page says it is holding ------------------------------------------------
    def note_hold(self, reported: str, *, peer: str = "") -> None:
        """Record what the page that just polled says is holding its own screen.

        Called from `handle()` for the poll, so it costs **no extra request** and can be no older than
        one poll (`POLL_MS`). It is the only thing a GET writes, and what it writes is the caller's word
        about the caller's own screen: it changes nothing the app records, cannot delete or end anything,
        and expires (`HOLD_STALE_S`) — a device that stops polling stops being believed. The alternative
        was a POST, which would have meant either a second request per poll (the page's cost promise) or
        a writable route on a listener whose whole point is that it has none.

        `reported` is what the page sent; `HOLD_LABELS` maps every spelling of "a wake lock" and "the
        clip" to the two names `hold_report` reports, and anything else to `""` — a page cannot talk its
        way into being believed about a mechanism this file has never heard of.
        """
        label = HOLD_LABELS.get(str(reported or "").strip().lower(), "")
        self._hold_seq += 1
        self._holds[str(peer or "")] = {"by": label, "at": time.monotonic(), "seq": self._hold_seq,
                                        "reports": self._holds.get(str(peer or ""), {}).get("reports", 0) + 1}
        self.hold_reports += 1

    def hold_report(self, *, now: float | None = None) -> dict[str, Any]:
        """What the pages have said they are holding, and whether that is still fresh.

        `by` is `wake lock`, `clip` or `""`: the **newest** report that names a hold (by its own
        sequence, never by age — two reports can share one Windows timer tick), and when none does, the
        newest report at all (which is `""`). `None` means no page has said anything since
        this listener started — three different things, kept apart on purpose. `devices` is every peer
        that has reported, with its age, its sequence and its own answer, so a rig with a tablet **and**
        a phone reads both instead of whichever polled last, and one device saying "nothing" cannot
        cancel the other device's hold. `note` says, in one sentence, how much this is worth: the
        listener cannot see a device's screen, so it is the page's own word, and `stale_after_s` is how
        long that word is good for.
        """
        moment = time.monotonic() if now is None else now
        devices = []
        ages: dict[str, float] = {}
        for peer, seen in sorted(self._holds.items()):
            age = max(0.0, moment - float(seen.get("at", moment)))
            ages[peer] = age
            devices.append({"peer": peer, "by": seen.get("by", ""), "age_s": round(age, 2),
                            "reports": seen.get("reports", 0), "fresh": age <= HOLD_STALE_S,
                            "seq": int(seen.get("seq", 0))})
        fresh = [row for row in devices if row["fresh"]]
        holding = [row for row in fresh if row["by"]]
        #: **the newest report that names a hold**, by the sequence the report was taken in — not the
        #: smallest age: two reports inside one Windows timer tick (15.625 ms) have the same `at`, and
        #: `age_s` rounds both to 0.0, so ordering by age answered the rig with an older report (v0.3.35,
        #: the listener's `clip`/`wake lock` disagreement).
        best = max(holding or fresh, key=lambda row: row["seq"], default=None)
        return {"by": None if best is None else best["by"],
                "peer": None if best is None else best["peer"],
                "age_s": None if best is None else best["age_s"],
                "holds_screen": bool(holding),
                "reports": self.hold_reports,
                "stale_after_s": HOLD_STALE_S,
                "devices": devices,
                "note": ("reported by the page itself, in its own poll: the listener cannot see a "
                         "device's screen. `by` is `wake lock` (a Screen Wake Lock sentinel is held), "
                         "`clip` (the wake clip is playing unmuted, which the page never reports on an "
                         "iPad or iPhone — the rig's iPad said so for five minutes while it slept) or "
                         "'' for nothing; `None` means no page has reported since this listener "
                         "started. `devices` is the newest report per device, `seq` its order.")}

    # -- lifecycle ----------------------------------------------------------------------------
    def start(self, timeout: float = 5.0) -> "SecondScreen":
        if self._thread is not None:
            return self
        try:
            # the imports a poll needs, paid once at start instead of by the first tablet poll, **and
            # the first snapshot**: a poll must never be the thing that waits for the recorder
            # (v0.3.32 — the rig's 170.99 s poll), so one answer exists before the first tablet asks.
            self.read_state()
        except Exception:
            pass
        try:
            self.qr_markup()          # 3.8 ms once, so the page footer never pays for it
        except Exception:
            self._qr_for = None
        self._start_readers()
        self._thread = threading.Thread(target=self._run, name="simcoach-second-screen",
                                        daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout):
            raise SecondScreenUnavailable("the listener did not come up in time")
        if self._server is None:
            raise SecondScreenUnavailable(self.error or "the listener did not bind")
        return self

    def stop(self) -> None:
        self._stop_readers()
        self._report_cache.stop()
        loop, stop, thread = self._loop, self._stop_event, self._thread
        if loop is not None and stop is not None:
            loop.call_soon_threadsafe(stop.set)
        if thread is not None:
            thread.join(timeout=2.0)
        self._thread = None

    # -- the snapshots a poll is answered from (v0.3.32) ---------------------------------------
    def _start_readers(self) -> None:
        """Start the two threads that own the expensive half of a poll.

        **Why two and not one** (v0.3.32): the recorder's state is cheap and must stay fresh (the lap
        clock is on screen), and the ideal line can take a minute and a half to build on a cold pool
        (`IdealCache`'s own measured 85.6 s). One thread doing both would freeze the clock for as long
        as the build — which is the fault, not the fix. So `state` refreshes at `STATE_REFRESH_S` and
        `ideal` builds when the drive's lap count moves or `IDEAL_TTL_S` passes, and the two never wait
        for each other.
        """
        if self._reader_stop is not None:
            return
        self._reader_stop = threading.Event()
        for name, target in (("simcoach-screen-state", self._state_loop),
                             ("simcoach-screen-ideal", self._ideal_loop)):
            thread = threading.Thread(target=target, name=name, daemon=True)
            thread.start()
            self._readers.append(thread)

    def _stop_readers(self) -> None:
        if self._reader_stop is not None:
            self._reader_stop.set()
        for thread in self._readers:
            thread.join(timeout=1.0)
        self._readers = []
        self._reader_stop = None

    def _state_loop(self) -> None:
        assert self._reader_stop is not None
        while not self._reader_stop.wait(STATE_REFRESH_S):
            self.read_state()

    def _ideal_loop(self) -> None:
        assert self._reader_stop is not None
        while not self._reader_stop.wait(STATE_REFRESH_S):
            try:
                self.read_ideal()
            except Exception:            # an ideal that cannot be built is not a dead listener
                pass

    def read_state(self) -> dict[str, Any]:
        """Read the recorder's state once and keep it. A slow read costs the *next* snapshot, never a
        poll: `state_age_s` is what the page is told instead."""
        started = time.perf_counter()
        try:
            raw = self._state() or {}
        except Exception:                # a state that cannot be read is a state, never a 500
            raw = dict(self._raw) or {"error": "the recorder's state could not be read"}
        self._raw_took = time.perf_counter() - started
        self._raw = raw
        self._raw_at = time.time()
        self._raw_reads += 1
        try:
            self._target_settings, self._target_problem = target_time.read_pair(self._targets)
        except Exception as exc:          # a target file that cannot be read is a sentence
            self._target_settings, self._target_problem = target_time.DEFAULT_SETTINGS, \
                f"the target lap times could not be read ({type(exc).__name__})"
        return raw

    def read_ideal(self) -> IdealLine | None:
        """Ask `IdealCache` for the live drive's line — the call that may build for a minute and a half.

        Called from the ideal thread only, never from a request. The cache's own rule is unchanged
        (same drive, same lap count, `IDEAL_TTL_S`), so this is a no-op on almost every tick.
        """
        raw = self._raw
        if not (raw.get("recording") and int((raw.get("live") or {}).get("lap") or 0) >= 2):
            return self._ideal_line
        folder = _session_folder(self._sessions_dir, raw.get("session_id"))
        before = self._ideal.builds
        self._ideal_line = self._ideal.for_session(
            folder, len((raw.get("live") or {}).get("crossings") or []))
        self._ideal_note = self._ideal.note
        self._ideal_at = time.time()
        self.ideal_builds = self._ideal.builds
        if self._ideal.builds != before:
            self._ideal_took = self._ideal.build_s
        return self._ideal_line

    def state_age_s(self) -> float | None:
        """How old the numbers in a poll are. `None` = no snapshot has been taken yet."""
        if not self._raw_at:
            return None
        return round(max(0.0, time.time() - self._raw_at), 2)

    def _run(self) -> None:
        try:
            asyncio.run(self._serve())
        except Exception as exc:                      # a listener that dies says why, once
            self.error = f"{type(exc).__name__}: {exc}"
            self._ready.set()

    async def _serve(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop_event = asyncio.Event()
        last = ""
        ssl_context: ssl.SSLContext | None = None
        if self._certificate is not None:
            try:
                ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                ssl_context.minimum_version = ssl.TLSVersion.TLSv1_2
                ssl_context.load_cert_chain(self._certificate[0], self._certificate[1])
            except (OSError, ValueError, ssl.SSLError) as exc:
                # a certificate that will not load is said plainly once, and the listener still comes
                # up on http: a second screen that is reachable is worth more than one that is secure
                self.error = f"the certificate could not be used ({type(exc).__name__}: {exc})"
                ssl_context = None
                self._certificate = None
        for candidate in range(self.port, self.port + PORT_TRIES):
            try:
                self._server = await asyncio.start_server(self._client, self.host, candidate,
                                                          limit=MAX_REQUEST, ssl=ssl_context)
            except OSError as exc:
                last = str(exc)
                continue
            sockets = self._server.sockets or ()
            self.port = int(sockets[0].getsockname()[1]) if sockets else candidate
            break
        if self._server is None:
            self.error = (f"no free port between {self.port} and {self.port + PORT_TRIES - 1} "
                          f"on {self.host}: {last}")
            self._ready.set()
            return
        self._ready.set()
        assert self._stop_event is not None
        try:
            await self._stop_event.wait()
        finally:
            self._server.close()

    async def _client(self, reader: asyncio.StreamReader,
                      writer: asyncio.StreamWriter) -> None:
        """One request, one answer, close. No keep-alive: a poll every two seconds is one connection
        every two seconds, and a connection that is already closed cannot be a place a mistake hides.

        **The clock is split in two (v0.3.32).** The rig read `poll_max_s 170.99` next to
        `poll_last_s 0.0015` and asked what a 171 s poll was. The old number started at *accept* and
        ended after `handle()`, so it contained two unrelated things: how long the tablet's socket took
        to send its request head (up to `REQUEST_TIMEOUT_S`, and a sleeping phone's radio is exactly the
        thing that does this), and how long this listener's one thread spent answering — which, before
        v0.3.32, could be a `service.state()` waiting on the recorder's lock or an
        `IdealCache.for_session` **building** the ideal lap (85.6 s, its own measurement). A number made
        of those three is not a measurement of anything.

        So: `poll_wait_s` is accept → head (the device's, named and not counted as a poll),
        `poll_last_s`/`poll_max_s` are head → answer (this process's own work, which is now the JSON of
        a snapshot), and `poll_max_at` says when the worst one was. `poll_slow` counts the polls over
        `POLL_SLOW_S` so a page that stalls is visible by name and not only through a maximum.
        """
        peer = writer.get_extra_info("peername")
        host = str(peer[0]) if peer else ""
        started = time.perf_counter()
        method, target = "GET", ""
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), REQUEST_TIMEOUT_S)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError,
                OSError):
            # nothing arrived: that is the socket, not this listener's work. Counted on its own so a
            # device that goes to sleep with a connection open leaves a trace instead of a mystery.
            self.poll_timeouts += 1
            self.poll_wait_s = round(time.perf_counter() - started, 6)
            self.poll_max_wait_s = round(max(self.poll_max_wait_s, self.poll_wait_s), 6)
            response = Response(408, b"the request head never arrived\n", "text/plain")
        else:
            waited = time.perf_counter() - started
            self.poll_wait_s = round(waited, 6)
            self.poll_max_wait_s = round(max(self.poll_max_wait_s, waited), 6)
            first = head.split(b"\r\n", 1)[0].decode("latin-1")
            pieces = first.split(" ")
            method = pieces[0].upper() if pieces else ""
            target = pieces[1] if len(pieces) >= 2 else ""
            try:
                response = self.handle(method, target, host)
            except Exception:                     # a poll must never take the listener down
                response = _text_page("second screen",
                                      "the page could not be built; the app is unaffected", status=500)
            if target.split("?")[0] == "/api/live/state":
                # counted before the bytes go out: the numbers are the route's work, and a reader that
                # closes as soon as it has the body must not race the accounting
                cost = time.perf_counter() - (started + waited)
                self.polls += 1
                self.poll_bytes = len(response.body)
                self.poll_bytes_total += len(response.body)
                self.poll_last_s = round(cost, 6)
                self.poll_total_s = round(self.poll_total_s + cost, 6)
                if cost >= self.poll_max_s:
                    self.poll_max_s = round(cost, 6)
                    self.poll_max_at = round(time.time(), 1)
                if cost >= POLL_SLOW_S:
                    self.poll_slow += 1
                self.poll_cpu_s = self.poll_last_s        # the v0.3.30 names, kept for the reference
                self.poll_cpu_total_s = self.poll_total_s
        body = b"" if method == "HEAD" else response.body
        lines = [f"HTTP/1.1 {response.status} {REASONS.get(response.status, 'OK')}"]
        lines += [f"{name}: {value}" for name, value in response.headers()]
        writer.write(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + body)
        try:
            await writer.drain()
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    # -- the routes ---------------------------------------------------------------------------
    def handle(self, method: str, target: str, peer: str) -> Response:
        """The whole of what the second screen answers, as a pure function of the request.

        Pure so that the test is the code: `tests/test_second_screen.py` calls this with every POST
        path of `core.serve.app` and gets the 405 or the 404, never a write.
        """
        if not is_private_peer(peer):
            return _text_page("second screen", PEER_REFUSAL.format(peer=peer or "an unknown peer"),
                              status=403)
        method = (method or "").upper()
        path, _, query = (target or "").partition("?")
        path = unquote(path)
        params = parse_qs(query, keep_blank_values=True)
        given = (params.get("t") or [""])[0]
        if path in WRITE_ROUTES:
            # The two writes, and the three things each takes: POST, this machine, and the token. The
            # order is the order of the sentences: a GET is told what to do instead, a tablet is told
            # the control is not on the tablet, and only a request that is both is asked for the token.
            window = WRITE_ROUTES[path] == "window"
            if method != "POST":
                needs_post = WINDOW_NEEDS_POST if window else FORGET_NEEDS_POST
                return Response(405, needs_post.encode("utf-8"), "text/plain",
                                extra=(("Allow", "POST"),))
            if not is_loopback_peer(peer):
                is_local = WINDOW_IS_LOCAL if window else FORGET_IS_LOCAL
                return Response(403, is_local.format(peer=peer or "an unknown peer")
                                .encode("utf-8"), "text/plain")
            if not secrets.compare_digest(str(given), self.token):
                return _text_page("second screen",
                                  "this address needs the token the app printed and showed as a QR "
                                  "code (the address ends in ?t=…). Open the app's own page, and open "
                                  "\"second screen\" in its footer: the code is there.", status=401)
            if window:
                # this run's own live page on 127.0.0.1, in a window of its own; nothing the request
                # names is opened, and why it could not is the whole answer
                try:
                    opened = self.open_window()
                except AppWindowRefused as exc:
                    return Response(409, f"{exc}\n".encode("utf-8"), "text/plain")
                except OSError as exc:
                    return Response(500, f"the browser could not be started: {exc}\n".encode("utf-8"),
                                    "text/plain")
                return Response(200, json.dumps(opened).encode("utf-8"), "application/json")
            self.forget_devices()
            return Response(200, self.pairing_html(peer=peer, forgotten=True).encode("utf-8"))
        if method not in ("GET", "HEAD"):
            return Response(405, (f"the second screen is read-only: {method} is not a method it "
                                  f"answers. Nothing here deletes, imports or ends a session.\n"
                                  ).encode("utf-8"), "text/plain")
        if not secrets.compare_digest(str(given), self.token):
            return _text_page("second screen",
                              "this address needs the token the app printed and showed as a QR "
                              "code (the address ends in ?t=…). Open the app's own page, and open "
                              "\"second screen\" in its footer: the code is there.", status=401)
        route = ROUTES.get(path)
        if route is None:
            return _text_page("second screen",
                              f"the second screen has no {path}. It serves the pairing page, /live, "
                              f"/report, /tips, /api/tips, /api/live/state, /api/second-screen, "
                              f"/wake.mp4, the home-screen manifest, its icons and /sw.js, and "
                              f"nothing else.",
                              status=404)
        if route == "pairing":
            return Response(200, self.pairing_html(
                fresh=True, peer=peer, forgotten=bool(params.get("forgotten"))).encode("utf-8"))
        if route == "live":
            hidden = live_page.hidden_from((params.get("hide") or [None])[0])
            pinned = (params.get("hide") or [None])[0] is not None
            theme = (params.get("theme") or [phone_app.DEFAULT_THEME])[0]
            wrong = phone_app.theme_error(theme)
            if wrong:
                return Response(400, wrong.encode("utf-8"), "text/plain")
            return Response(200, live_page.render(hide=hidden if pinned else None,
                                                  token=self.token, theme=theme).encode("utf-8"))
        if route == "manifest":
            theme = (params.get("theme") or [phone_app.DEFAULT_THEME])[0]
            wrong = phone_app.theme_error(theme)
            if wrong:
                return Response(400, wrong.encode("utf-8"), "text/plain")
            return Response(200, phone_app.manifest_json(self.token, theme=theme),
                            "application/manifest+json; charset=utf-8")
        if route == "service_worker":
            return Response(200, phone_app.service_worker().encode("utf-8"),
                            "text/javascript; charset=utf-8")
        if route == "icon":
            size = phone_app.ICON_ROUTES[path]
            return Response(200, phone_app.icon(size), "image/png",
                            extra=(("Cache-Control", "private, max-age=86400"),))
        if route in ("tips", "tips_json"):
            return self.tips_answer(params, as_json=(route == "tips_json"))
        if route == "facts":
            fresh = (params.get("fresh") or [""])[0] not in ("", "0")
            return Response(200, json.dumps(self.facts(fresh=fresh)).encode("utf-8"),
                            "application/json")
        if route == "report":
            return self.report_response(params, token=given)
        if route == "wake":
            # the NoSleep clip: constant bytes, so it is cacheable (the token in the address is stable
            # across a restart now), and 1 619 B once per page load rather than in every page
            return Response(200, live_page.wake_video(), live_page.WAKE_VIDEO_TYPE,
                            extra=(("Cache-Control", "private, max-age=3600"),))
        if route == "certificate":
            certificate, _key = self._certificate or ("", "")
            try:
                data = Path(certificate).read_bytes()
            except (OSError, ValueError):
                return _text_page("second screen",
                                  "this listener has no certificate: it is on http, where the live "
                                  "page shows the one line naming what to do instead of holding the "
                                  "screen.", status=404)
            # `application/x-x509-ca-cert` is the type both Android Chrome and iOS open as an
            # installable certificate; the file name is what the driver sees in the download list
            return Response(200, data, "application/x-x509-ca-cert",
                            extra=(("Content-Disposition", 'attachment; filename="simcoach.crt"'),))
        if route in ("certificate_der", "certificate_profile"):
            certificate, _key = self._certificate or ("", "")
            try:
                if route == "certificate_der":
                    # the DER: the form iOS and Android install from, and the one an iPadOS "Profile
                    # Downloaded" prompt is about
                    data = certificate_der(certificate)
                    kind = "application/x-x509-ca-cert"
                    filename = "simcoach.cer"
                else:
                    # the Apple profile: `com.apple.security.root`, installed under VPN & Device
                    # Management and trusted once in Certificate Trust Settings
                    data = certificate_profile(certificate)
                    kind = "application/x-apple-aspen-config"
                    filename = "simcoach.mobileconfig"
            except (OSError, ValueError, AttributeError, binascii.Error):
                return _text_page("second screen",
                                  "this listener has no certificate: it is on http, where the live "
                                  "page shows the one line naming what to do instead of holding the "
                                  "screen.", status=404)
            return Response(200, data, kind,
                            extra=(("Content-Disposition", f'attachment; filename="{filename}"'),))
        # The poll, and the one thing a GET here records: what the page that asked says it is holding
        # (v0.3.34). See `note_hold` — it is the caller's word about the caller's own screen, it cannot
        # change anything the app does, and it expires. It rides the poll the page already sends, so
        # reporting the state costs no extra request and can be no older than one poll.
        self.note_hold((params.get("hold") or [""])[0], peer=peer)
        return Response(200, json.dumps(self.state_payload()).encode("utf-8"), "application/json")

    def report_response(self, params: dict[str, list[str]], *, token: str) -> Response:
        """The drive report on a phone or tablet (`core/phone_report.py`) — a finished drive, read
        only, and never built on this listener's thread.

        `?s=<session>` picks a drive; without it the newest finished drive is served, so the page a
        phone keeps open is the drive that just ended (and a drive still being recorded says so and
        refreshes until it closes). `?lap=<n>` picks the lap whose corners are shown.
        `?download=1` answers the same report as one self-contained HTML file to save
        (`core.report_file`): no link to the server and no external URL, so it opens offline. The
        payload is answered from `PhoneReportCache` — memory or the cache folder under the state
        root — and a miss starts one background build and answers a short page that refreshes
        itself; the listener's thread never runs the report build.
        """
        sessions = self._report_cache.sessions_folder()
        wanted = (params.get("s") or [""])[0]
        if wanted:
            folder = _session_folder(sessions, wanted)
            if folder is None:
                return Response(404, phone_report.render_notice(
                    "drive report",
                    "there is no drive by that name on this PC. Open the report without a drive "
                    "name for the newest finished one.",
                    token=token, back="/report").encode("utf-8"))
        else:
            folder = phone_report.latest_finished(sessions)
            if folder is None:
                return Response(200, phone_report.render_notice(
                    "drive report",
                    "no finished drive yet: record a drive and its report appears here. This "
                    "page works with the game closed.",
                    token=token).encode("utf-8"))
        if (folder / "session.inprogress").exists():
            return Response(200, phone_report.render_notice(
                "drive report",
                "this drive is still being recorded: the report is for a finished drive, and this "
                "page refreshes itself once the drive has closed.",
                token=token, refresh_s=5).encode("utf-8"))
        lap_text = (params.get("lap") or [""])[0]
        lap = int(lap_text) if lap_text.isascii() and lap_text.isdigit() and len(lap_text) < 6 else None
        # `download=1` is the same report as one self-contained HTML file (`core.report_file`): the
        # phone page's own button, served here so a phone can save it and open it offline later.
        download = (params.get("download") or [""])[0] in ("1", "true")
        payload, state = self._report_cache.status(folder, lap)
        if payload is not None:
            if download:
                from core import report_file

                page = report_file.page(payload)
                name = report_file.filename(payload)
                return Response(200, page.encode("utf-8"), "text/html; charset=utf-8",
                                extra=(("Content-Disposition",
                                        f'attachment; filename="{name}"'),))
            recent = self._report_cache.recent()
            return Response(200, phone_report.render(payload, token=token, recent=recent,
                                                       lap=lap).encode("utf-8"))
        if state == "failed":
            detail = self._report_cache.failure(folder, lap) or "unknown error"
            return Response(200, phone_report.render_notice(
                "drive report",
                "the report could not be built for this drive: " + detail
                + ". This page tries again by itself.",
                token=token, refresh_s=15, back="/report").encode("utf-8"))
        return Response(200, phone_report.render_notice(
            "drive report",
            "the report is being prepared on this PC; this page refreshes itself in a moment.",
            token=token, refresh_s=2).encode("utf-8"))

    def tips_answer(self, params: dict[str, list[str]], *, as_json: bool = False) -> Response:
        """A finished drive's tips in plain words, read from the drive's stored report.

        Read-only like every other GET here: it names a drive (the newest finished one, or the
        `session` the address carries), reads that drive's stored record (`analysis.tips`) and
        answers the page (`core.tips_page`) or the same payload as JSON. It never builds a report
        — a drive whose record is not ready says so — and the tokens and private-peer rules are
        the ones every route already went through in `handle()`.
        """
        from analysis import tips as tips_mod
        from core import tips_page

        sessions_dir = self._sessions_dir
        if sessions_dir is None:
            from core import serve

            sessions_dir = serve.SESSIONS_DIR
        # `session` is this route's own name; `s` is the shorter one the phone pages use
        wanted = ((params.get("session") or params.get("s") or [""])[0]).strip()
        corner = (params.get("corner") or [""])[0].strip() or None
        if wanted:
            folder = _session_folder(sessions_dir, wanted)
            if folder is None:
                return _text_page("tips", "there is no finished drive with that name on this PC.",
                                  status=404)
        else:
            folder = tips_mod.newest_drive(sessions_dir)
        if folder is None:
            payload: dict[str, Any] = {
                "ready": False, "session_id": None, "track": None, "layout": None, "car": None,
                "date_utc": None, "tips": [], "corners": [], "corner": None, "unsupported": [],
                "note": "no finished drive yet",
            }
        else:
            payload = dict(tips_mod.drive_tips(folder, corner=corner))
        if as_json:
            return Response(200, json.dumps(payload).encode("utf-8"), "application/json",
                            extra=(("Cache-Control", "no-store"),))
        recent = tips_mod.recent_drives(sessions_dir, limit=5) if folder is not None else []
        session_id = str(payload.get("session_id") or "")
        # the full drive report, when this listener serves one (`/report`); nothing when it does not
        report_href = (f"/report?t={self.token}&s={session_id}"
                       if session_id and "/report" in ROUTES else "")
        page = tips_page.render(payload, token=self.token, sessions=recent, report_href=report_href)
        return Response(200, page.encode("utf-8"), "text/html; charset=utf-8",
                        extra=(("Cache-Control", "no-store"),))

    def open_window(self) -> dict:
        """This listener's live page in a window of its own on this PC (`open_app_window`).

        The second of the two writes (`WRITE_ROUTES`), and the same three locks as the first: a POST,
        from this machine, with the token. What it can do is fixed: start this PC's own browser on this
        listener's own `127.0.0.1` live address, or bring that window forward when it is already open.
        """
        return open_app_window(screen=self)

    def forget_devices(self) -> str:
        """Mint a new token, write it to disk and hand it back: every paired device must pair again.

        Why this is safe for a listener that is read-only and private-peers-only: the token is the only
        thing a paired device holds, the listener still refuses every peer outside the private ranges
        (so a token that leaks off the LAN is worth nothing), and the one thing the listener ever writes
        to disk is this token. What it costs: the address the driver has open in a kiosk window or a bookmark stops
        working until it is reloaded from the app's own footer, and any device that was paired must scan
        the code again. That is the point of it, and it is why it is a button and not a schedule.
        """
        self.token = mint_token()
        self._qr_for = None
        self.forgotten += 1
        if self._token_file is not None:
            try:
                write_token(self._token_file, self.token)
            except OSError:
                self._token_file = None      # says it plainly afterwards: this run's token is not kept
        return self.token

    def state_payload(self) -> dict[str, Any]:
        """The poll's answer: the last snapshot of the recorder's state and of the ideal's line.

        **Nothing is computed on the request path when the app is running** (v0.3.32). The state thread
        refreshes `self._raw` every `STATE_REFRESH_S` and the ideal thread keeps `self._ideal_line`;
        this function reads the two and adds how old they are (`state_age_s`), so the page can say its
        numbers are a quarter of a second old instead of pretending otherwise. Before this, the same
        work ran inside `handle()` on the listener's only thread — the rig's `poll_max_s 170.99`.

        A `SecondScreen` whose readers were never started (every test that calls `handle()` directly,
        and the first 250 ms of a run) reads both synchronously, because there is no thread to have done
        it: that is the path a test measures, and it is why the readers are a separate object and not
        hidden inside this method.
        """
        reading = self._reader_stop is None
        raw = self.read_state() if (reading or not self._raw) else self._raw
        if reading:
            self.read_ideal()
        payload = live_payload(raw, ideal=self._ideal_line, ideal_note=self._ideal_note,
                               build_s=self._ideal_took,
                               target_settings=self._target_settings or target_time.DEFAULT_SETTINGS,
                               target_problem=self._target_problem)
        payload["state_age_s"] = self.state_age_s()
        return payload

    def pairing_html(self, *, fresh: bool = False, peer: str = "", forgotten: bool = False) -> str:
        """The one page the driver shows on the laptop: the address, the QR, and what it is.

        `fresh` re-reads this machine's addresses — the pairing page is where "look again" lands and
        where the driver already is when an address is wrong, so it is the one page allowed to pay a
        lookup per load. `peer` decides whether the **forget all devices** control is shown at all: it
        is a loopback control, and a page opened on a tablet has no business offering it. `forgotten`
        is what the page says after it has been pressed — including that the address that opened it is
        now the old token.
        """
        addresses = local_addresses(fresh=fresh)
        live_local = self.urls("127.0.0.1")["live"]
        pair = self.urls("127.0.0.1")["pair"]
        #: **On this PC a click on the live page's address opens a window of its own** (rig 2026-12-15).
        #: The driver opened the second screen from here: the footer's fold-out, this page, the address.
        #: The address was a plain link, so the live page became one more tab of the browser window the
        #: app is in, when what was wanted was a window that can be moved to another monitor. For this
        #: machine the links below are marked, and the page's script sends them to `/window` instead;
        #: on a tablet or a phone they stay plain links, which is right there.
        local = is_loopback_peer(peer)
        own = ' class="ownwindow"' if local else ""
        cards = []
        for address in addresses:
            live = self.urls(address)["live"]
            cards.append(f'<p class="address"><a{own} href="{html.escape(live, quote=True)}">'
                         f'{html.escape(live)}</a></p>'
                         f'<div class="qr">{qr_svg(live)}</div>')
        if not cards:
            # No QR here, on purpose (v0.3.31 item 2a): a symbol is an instruction to scan, and the only
            # address left is 127.0.0.1 — which on a tablet is the tablet itself.
            cards.append(f'<p class="problem">{html.escape(no_tablet_address_sentence())}</p>'
                         f'<p class="note">The <a href="{html.escape(pair, quote=True)}">look again</a> '
                         f'link at the top of this page re-reads the address; so does this page every '
                         f'ten seconds while it is open.</p>')
        # The drive report has a code of its own: it was one word in a sentence here and one more inside
        # the closed line of the footer, and the driver could not find it.
        report_here = html.escape(self.urls("127.0.0.1")["report"] if local
                                  else f"/report?t={self.token}", quote=True)
        report_code = ""
        if addresses:
            report = self.urls(addresses[0])["report"]
            report_code = (f'<p class="address"><a href="{html.escape(report, quote=True)}">'
                           f'{html.escape(report)}</a></p><div class="qr">{qr_svg(report)}</div>')
        report_part = (
            '<h2 id="report">The drive report on your phone</h2>'
            '<p>Your newest finished drive: the laps, your ideal lap, the corners that cost most, and the '
            'best lap\u2019s speed, throttle and brake. The game may be closed. '
            + ('Point the phone\u2019s camera at <strong>this</strong> code, with the phone on the same '
               'Wi-Fi as this PC, or ' if addresses else 'On this PC, ')
            + f'<a href="{report_here}">open it here</a>.</p>' + report_code)
        forget = ""
        if is_loopback_peer(peer):
            forget = f"""
<h2>Paired devices</h2>
<p class="note">The token in every address above is kept in <code>.cache/second_screen/token</code> on
this PC, so a tablet that has paired keeps working after a restart. <strong>Forget all devices</strong>
mints a new one: every tablet and phone must scan the code again, and any window open on the old
address stops working until it is reloaded from the app's own footer.</p>
<form method="post" action="/forget?t={html.escape(self.token, quote=True)}">
<button type="submit">forget all devices</button>
<span class="note">— a POST from this computer only; nothing on a tablet can press it.</span></form>"""
        else:
            forget = """
<p class="note">Pairing is kept on the PC, so this page will not ask you to scan again after a restart.
The address, the code and every control here are read-only from a device.</p>"""
        banner = ""
        if forgotten:
            banner = ('<p class="problem">All devices forgotten: the token is new, so every tablet and '
                      'phone must scan again. The address that opened this page is the old one — the '
                      'links and the code below are the new one.</p>')
        # **The screen that stays awake, and what it takes** (v0.3.32). This page is where the driver
        # sets the second screen up, so it is the one page allowed to explain; the live page itself
        # shows one line and no mechanism. Two honest states, no third: either the listener has a
        # certificate (https, and a secure context, so `navigator.wakeLock` exists and the screen is
        # really held), or it does not (http, no wake lock, and the device's own timeout is the only
        # thing that keeps the screen on).
        token_q = html.escape(self.token, quote=True)
        if self._certificate:
            keep = (
                '<p class="note">This listener has a certificate, so the addresses above are '
                '<strong>https</strong> and the page can hold the screen with the browser\u2019s own '
                'wake lock. A device that has never seen this certificate trusts it <strong>once</strong>:'
                '</p><ul class="note">'
                f'<li><strong>iPad / iPhone:</strong> tap <a href="/setup.mobileconfig?t={token_q}">the '
                f'profile</a> (or <a href="/setup.cer?t={token_q}">the .cer</a>) and allow the '
                'download. iPadOS says \u201cProfile Downloaded\u201d: Settings \u2192 General \u2192 '
                'VPN &amp; Device Management \u2192 Sim Coach \u2192 Install, then Settings \u2192 '
                'General \u2192 About \u2192 Certificate Trust Settings \u2192 <strong>Sim Coach'
                '</strong> \u2192 full trust.</li>'
                f'<li><strong>Android:</strong> tap <a href="/setup.cer?t={token_q}">the .cer</a>, then '
                'Settings \u2192 Security \u2192 Encryption &amp; credentials \u2192 Install a '
                'certificate \u2192 CA certificate (Chrome may offer to install it directly) and pick '
                'the downloaded file. <code>.crt</code> is the same certificate as PEM, for a picker '
                'that wants one.</li></ul>'
                '<p class="note">Then open the <strong>https</strong> address above: the browser shows no '
                'warning, and the live page holds the screen. What is holding it is in '
                '<code>/api/second-screen</code> under <code>hold</code>, reported by the page itself '
                'in its own poll.</p>')
        else:
            keep = (
                '<p class="note">This listener is on <strong>http</strong>, which a browser does not '
                'count as secure: it cannot use the wake lock, so the live page keeps one line while '
                'nothing holds the screen (its clip is the fallback). To make https the second '
                'screen\u2019s normal way, run this once on this PC and restart the app:</p>'
                '<pre>python -c "from core import second_screen; '
                'print(second_screen.make_certificate())"</pre>'
                '<p class="note">It writes <code>.cache/second_screen/tls/cert.pem</code> and '
                '<code>key.pem</code> \u2014 valid for 825 days, for <code>simcoach.local</code> and this '
                'PC\u2019s own address \u2014 and then this page grows a one-tap way to trust it on each '
                'device, and the addresses above become https.</p>')
        if local:
            own_note = ('<p class="note">On this PC, a click on the address, on the small live page link '
                        'or on the kiosk button opens the live page in a window of its own, apart from '
                        'this one, which can be moved to another monitor. '
                        '<strong id="windowsaid" role="status"></strong></p>')
            open_script = """
  var said = document.getElementById('windowsaid');
  function ownWindow(event) {
    if (event) event.preventDefault();
    if (said) said.textContent = '';
    fetch('/window?t=' + encodeURIComponent(token), {method: 'POST', cache: 'no-store'})
      .then(function (answer) {
        if (answer.ok) return null;
        return answer.text().then(function (why) {
          // the refusals of this route are one plain sentence; anything else is named by its status
          var plain = why && why.charAt(0) !== '<';
          throw new Error(plain ? why : ('the second screen answered ' + answer.status));
        });
      })
      .catch(function (error) {
        if (said) said.textContent = 'No window was opened: ' + error.message;
      });
  }
  var links = document.querySelectorAll('a.ownwindow');
  for (var i = 0; i < links.length; i++) links[i].addEventListener('click', ownWindow);
  var button = document.getElementById('kiosk');
  if (button) button.addEventListener('click', ownWindow);"""
        else:
            own_note = ""
            open_script = """
  var button = document.getElementById('kiosk');""" + OPEN_WINDOW_SCRIPT + """
  if (button) {
    button.addEventListener('click', function () {
      openSecondScreen(button.getAttribute('data-url'));
    });
  }"""
        return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sim Coach · second screen</title>
{phone_app.head_tags(self.token)}
<style>
 body {{ font: 15px/1.5 system-ui, sans-serif; margin: 1.5rem; color: #1d1d1f; background: #fff;
        max-width: 44rem; }}
 h1 {{ font-size: 1.2rem; }}
 h2 {{ font-size: 1rem; margin-top: 1.6rem; }}
 .address {{ font-size: .8rem; word-break: break-all; }}
 .qr svg {{ width: 15rem; height: 15rem; }}
 .note {{ color: #6b6b70; font-size: .85rem; }}
 .problem {{ background: #fff5f5; border: 1px solid #ffd0d0; border-radius: 6px; padding: .6rem .8rem; }}
 button {{ font: inherit; padding: .3rem .8rem; border: 1px solid #e6e6ea; border-radius: 6px;
           background: #fafafa; cursor: pointer; }}
</style></head><body>
<h1>Second screen — read-only</h1>
<p><a href="{html.escape(pair, quote=True)}">look again</a> — this page re-reads this PC's address on
every load, and every ten seconds while it is open, so a cable or Wi-Fi change shows up here without a
restart.</p>
{banner}
{keep}
{phone_app.install_note(secure=bool(self._certificate))}
<p>Point the tablet's or phone's camera at the code, or open the address below. Both carry this
run's token, and both open the <a{own} href="{html.escape(live_local, quote=True)}">small live page</a>;
the finished drive is at <a href="/report?t={token_q}">the drive report</a>.</p>
{own_note}
{''.join(cards)}
{report_part}
<h2>On this PC</h2>
<p><button id="kiosk" data-url="{html.escape(live_local, quote=True)}">Open a kiosk window</button>
<span class="note">— for the second monitor on the rig; the same window can be opened as
<code>msedge --app=&lt;address&gt;</code>. It uses 127.0.0.1, which is this PC and not a tablet.</span></p>
{forget}
<p class="note">What this exposes: the numbers the small page draws — the lap, last, best, the delta to
your ideal, the sector, speed, and whether the recorder is writing — and the drive report: a finished
drive's laps, its ideal lap, its costliest corners and the best lap's speed, throttle and brake, its tips,
and the names of the newest drives.
What it does not: there is no
address here that deletes a lap, imports a zip or ends a session — those are POSTs of the app's own
window, and this listener answers GET and HEAD only. There are two exceptions, both POSTs that answer
this computer only: the forget button above, and all it does is replace the token; and opening the
live page in a window of its own on this PC, and all it does is start this PC's browser on the address
above. Peers outside your private network are refused, and every address needs the token above.</p>
<script>
(function () {{
  // "notice a new address without a restart": this page is where the driver looks when an address is
  // wrong, so it is the page that checks. Ten seconds is a person's patience, not a poll: it reads one
  // small JSON document, and it reloads only when the address list actually changed.
  var token = (new URLSearchParams(location.search)).get('t') || '';
  var shown = {json.dumps(addresses)};
  function again() {{
    fetch('/api/second-screen?fresh=1&t=' + encodeURIComponent(token), {{cache: 'no-store'}})
      .then(function (answer) {{ return answer.ok ? answer.json() : null; }})
      .then(function (facts) {{
        if (!facts) return;
        if (JSON.stringify(facts.addresses) !== JSON.stringify(shown)) location.reload();
      }})
      .catch(function () {{}});
    setTimeout(again, 10000);
  }}
  setTimeout(again, 10000);
{open_script}
}})();
</script>
</body></html>"""


# ------------------------------------------------------------------------------------ one per run
_current: "SecondScreen | None" = None


def current() -> "SecondScreen | None":
    return _current


def start_in_process(*, port: int = DEFAULT_PORT,
                     state: Callable[[], dict[str, Any]] | None = None,
                     sessions_dir: str | Path | None = None,
                     persist_token: bool = False,
                     token_file: str | Path | None = None,
                     certificate: tuple[str | Path, str | Path] | None = None) -> "SecondScreen | None":
    """Start the listener once for this run; a second call is the same listener.

    Never raises: an app that cannot open its second screen is still the app that records the drive.
    `main()` prints the failure with the address it wanted, and the page's chrome simply has no
    button (a page that cannot reach it must not offer it).

    `state` and `sessions_dir` are passed **by the caller** because `start.bat` runs
    `python -m core.serve`: the recorder lives in that copy of the module, and `import core.serve`
    inside this one is a second copy whose `_service` is None. Handing over `service_state` and
    `SESSIONS_DIR` is what makes the small screen see the drive that is being recorded.

    **`persist_token` is off by default** (v0.3.31 item 2c), and that default is the point: a
    measurement, a kiosk and every test get a token in memory, so no test can write the app folder's own
    `.cache` by starting a listener (the rig's pytest run was found holding a real drive's `.cache`).
    `main()` passes `True`, and that is the only caller that should — a token that outlives the process
    is a decision about the driver's own machine, not a default for a library call.

    **The certificate is looked for only when the app itself starts** (v0.3.32: the app's own call is
    the one that passes `persist_token` on, so the rule is the same one and the same reason). A driver
    who wants `navigator.wakeLock` on their tablet (and therefore a screen that stays awake) puts
    `cert.pem` and `key.pem` in `.cache/second_screen/tls/` and restarts; nothing in this file
    generates a key on its own, and a test never picks up a certificate it did not ask for.
    """
    global _current
    if _current is not None:
        return _current
    if token_file is None and persist_token:
        token_file = token_path()
    if certificate is None and persist_token:
        certificate = find_certificate()
    # this listener lives in the window that records: the drive report is built in a process of its own
    reports = phone_report.PhoneReportCache(sessions_dir=sessions_dir, own_process=True)
    screen = SecondScreen(port=port, state=state, sessions_dir=sessions_dir, token_file=token_file,
                          certificate=certificate, report_cache=reports)
    try:
        screen.start()
    except Exception as exc:
        print(f"[Sim Coach] second screen: not started ({exc})")
        return None
    _current = screen
    return screen


def stop_current() -> None:
    global _current
    if _current is not None:
        _current.stop()
        _current = None


def chrome() -> str:
    """The app's own page footer: one click to the kiosk window, and the address/QR page.

    This is the **E1** the driver asked for ("a one-click way to open it from the app") and the way the driver
    never types an IP. It returns nothing when the listener is not running, so every page of a test
    client (and of an app whose port was taken) is byte for byte the page it was before.

    **v0.3.31 item 2a: the footer tells the truth.** On the rig this PC had no private address on its
    cable (Ethernet was 203.0.113.191, a *public* one), and the footer said
    `second screen 127.0.0.1:8787` with a scannable QR code and no explanation — the driver scanned it,
    typed it on the tablet, and nothing worked. Three things changed here:

    * with no address a tablet can use there is **no QR at all** (a symbol is an instruction to scan,
      and `127.0.0.1` on a tablet is the tablet);
    * the summary says so in words and the details carry **one sentence**: what is wrong, and what to do;
    * a **look again** link opens the pairing page, which re-reads the address on every load and every
      ten seconds after it — so joining the Wi-Fi the tablet uses needs no restart, only a look.

    The kiosk button stays either way: it opens `127.0.0.1` on *this* machine, which is right whatever
    the network is doing.
    """
    screen = _current
    if screen is None:
        return ""
    live = html.escape(screen.urls("127.0.0.1")["live"], quote=True)
    pair = html.escape(screen.urls("127.0.0.1")["pair"], quote=True)
    report = html.escape(screen.urls("127.0.0.1")["report"], quote=True)
    button = (f' · <button id="secondscreen" data-url="{live}"'
              ' title="a read-only live page on a second screen: a tablet, a phone or a DDU">'
              'Second screen</button><span id="secondscreensaid" role="status"></span>'
              f' · <a href="{pair}#report" target="_blank" rel="noopener"'
              ' title="the newest finished drive on your phone: opens the QR code to scan">'
              'Drive report on your phone</a>')
    tablet = screen.tablet_address()
    if tablet is None:
        sentence = html.escape(no_tablet_address_sentence())
        return (button
                + ' · <details class="secondscreen" style="display:inline-block">'
                '<summary title="the second screen: this PC has no address a tablet can use">'
                'second screen: no address a tablet can reach</summary>'
                # a `<span>` and not a `<p>`: this fragment lands inside the page footer's own `<p>`,
                # where a block element would be closed by the parser
                f'<span style="display:block;max-width:22rem;margin:.4rem 0;font-size:.85rem">'
                f'{sentence}</span>'
                f'<a href="{pair}" target="_blank" rel="noopener">look again</a>'
                f' · <a href="{report}">drive report</a>'
                '</details>')
    # The address is the footer's own text and the QR code is right behind it: the driver's browser
    # window shows both, so a tablet's camera reads the code without them typing an IP. It is a
    # `<details>` (no script, no layout shift until it is opened) and the symbol is pasted from
    # `qr_markup()`, drawn once per **address** — so a machine that changes network cannot keep showing
    # the symbol of an address it has left. The pairing page is the same thing bigger, and is also the
    # "look again" control.
    address = html.escape(f"{tablet}:{screen.port}")
    qr = screen.qr_markup()
    return (button
            + ' · <details class="secondscreen" style="display:inline-block">'
            '<summary title="the second screen: point the tablet or phone at this address and its'
            ' QR code">'
            f'second screen {address}</summary>'
            f'<span style="display:block;width:9rem;height:9rem">{qr}</span>'
            f'<a href="{pair}" target="_blank" rel="noopener">look again · what it exposes</a>'
            f' · <a href="{report}">drive report</a>'
            '</details>')


#: **The kiosk button's popup, for a device that is not this PC** (2026-12-15). A *named* target
#: (`'simcoach-second-screen'`, as it was) is reused by the browser wherever that name lives: once a tab
#: carries it, every later click loads the live page into that tab, and the size asked for is ignored —
#: reproduced in Chrome 158 with a throw-away profile. `'_blank'` never names a tab, so the size makes it
#: a popup; the window opened by this page is remembered, and a second click brings it to the front
#: instead of opening another. On this PC neither the footer button nor the pairing page uses this:
#: both ask for an app window (`open_app_window`).
OPEN_WINDOW_SCRIPT = """
  var opened = null;
  function openSecondScreen(url) {
    if (opened && !opened.closed) { opened.focus(); return; }
    opened = window.open(url, '_blank', 'popup,width=520,height=1024');
  }"""

#: Where the footer button asks the app to open the live page as a window of its own.
OPEN_APP_WINDOW_PATH = "/api/second-screen/open"


def chrome_script() -> str:
    """The one click: the app opens the live page as an app window of its own (`open_app_window`).

    A refusal is said beside the button, in the app's words; nothing opens in its place.
    """
    if _current is None:
        return ""
    return """
(function () {
  var button = document.getElementById('secondscreen');
  if (!button) return;
  var said = document.getElementById('secondscreensaid');
  button.addEventListener('click', function () {
    if (said) said.textContent = '';
    fetch('""" + OPEN_APP_WINDOW_PATH + """', {method: 'POST', cache: 'no-store'})
      .then(function (answer) {
        if (answer.ok) return null;
        return answer.json().then(function (body) {
          throw new Error((body && body.detail) || ('the app answered ' + answer.status));
        }, function () {
          throw new Error('the app answered ' + answer.status);
        });
      })
      .catch(function (error) {
        if (said) said.textContent = ' ' + error.message;
      });
  });
})();
"""


#: The browsers that can open a page as an app window (`--app=<address>`: a window of its own, with no
#: tabs and no address bar), in the order they are looked for.
APP_WINDOW_BROWSERS = ("chrome.exe", "msedge.exe")
#: The size asked for: a phone's shape, the same as the pairing page's popup.
APP_WINDOW_SIZE = (520, 1024)
#: Windows' own process flags, by number so this module imports on any platform: no console, and its
#: own process group, so the browser is not tied to the app's console.
_DETACHED_PROCESS = 0x00000008
_CREATE_NEW_PROCESS_GROUP = 0x00000200


class AppWindowRefused(Exception):
    """The live page could not be opened as a window of its own; the message says why, for the page."""


#: The live page's own `<title>` (`live_page`), which is the whole title of its app window: a tab of an
#: ordinary browser window carries the browser's name after it (`… - Google Chrome`), an app window does
#: not. That is how the app tells its own live window from a tab showing the same page.
#: **What the title cannot tell:** which listener a live window belongs to. Two apps running on one PC
#: (the native window and the SimHub one) give their live pages the same title, so a click in one, while
#: the other's live window is open, brings that window forward and opens none of its own.
LIVE_PAGE_TITLE = "Sim Coach · live"
#: The window class of Chrome's and Edge's top-level windows (both are Chromium).
_BROWSER_WINDOW_CLASS = "Chrome_WidgetWin_1"
#: How long the app watches for the new window to give it its size. On the rig, with the browser
#: already running, the window was there and sized when it was looked for 3 s after the click; how much
#: sooner was not measured, and a browser that has to start first was not measured either.
APP_WINDOW_WAIT_S = 10.0
_SW_MINIMIZE, _SW_RESTORE = 6, 9
_SWP_NOMOVE, _SWP_NOZORDER, _SWP_NOACTIVATE = 0x0002, 0x0004, 0x0010


def _user32() -> tuple[Any, Any]:
    """user32 with every call this module makes declared (`docs/reference/win32-audit.md`, row 28)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    each = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    declared = {
        "EnumWindows": ([each, wintypes.LPARAM], wintypes.BOOL),
        "IsWindowVisible": ([wintypes.HWND], wintypes.BOOL),
        "GetWindowTextW": ([wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
        "GetClassNameW": ([wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
        "IsIconic": ([wintypes.HWND], wintypes.BOOL),
        "ShowWindow": ([wintypes.HWND, ctypes.c_int], wintypes.BOOL),
        "SetForegroundWindow": ([wintypes.HWND], wintypes.BOOL),
        "GetForegroundWindow": ([], wintypes.HWND),
        "SetWindowPos": ([wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                          ctypes.c_int, wintypes.UINT], wintypes.BOOL),
    }
    for name, (argtypes, restype) in declared.items():
        function = getattr(user32, name)
        function.argtypes, function.restype = argtypes, restype
    return user32, each


def live_app_windows() -> list[int]:
    """The visible app windows showing the live page (their handles), newest first as Windows lists them."""
    if os.name != "nt":
        return []
    import ctypes

    user32, each = _user32()
    found: list[int] = []

    def visit(hwnd, _param):
        if user32.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(256)
            kind = ctypes.create_unicode_buffer(64)
            user32.GetWindowTextW(hwnd, title, 256)
            user32.GetClassNameW(hwnd, kind, 64)
            if title.value == LIVE_PAGE_TITLE and kind.value == _BROWSER_WINDOW_CLASS:
                found.append(int(hwnd))
        return True

    user32.EnumWindows(each(visit), 0)
    return found


def bring_forward(hwnd: int) -> bool:
    """Show an open live window again, in front, and say whether it **is** in front afterwards.

    Windows lets a background process take the foreground only in some cases, so when it refuses, the
    window is minimised and restored, which shows it. The answer is asked of Windows
    (`GetForegroundWindow`), not assumed from the calls having been made: a click that changed nothing
    on screen must not be answered as if it had.
    """
    user32, _each = _user32()
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, _SW_RESTORE)
    if not user32.SetForegroundWindow(hwnd):
        user32.ShowWindow(hwnd, _SW_MINIMIZE)
        user32.ShowWindow(hwnd, _SW_RESTORE)
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline:
        if int(user32.GetForegroundWindow() or 0) == int(hwnd):
            return True
        time.sleep(0.05)
    return False


def _size_the_new_window(before: set[int], *, wait_s: float = APP_WINDOW_WAIT_S) -> None:
    """Give the app window its size when it appears. A browser that is already running ignores
    `--window-size` and opens the window at its own size (measured: 1705 × 1372 on the rig), and it does
    not remember a size set from outside either, so the app sets it each time it opens one."""
    width, height = APP_WINDOW_SIZE
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        new = [hwnd for hwnd in live_app_windows() if hwnd not in before]
        if new:
            import ctypes

            user32, _each = _user32()
            for hwnd in new:
                if not user32.SetWindowPos(hwnd, None, 0, 0, width, height,
                                           _SWP_NOMOVE | _SWP_NOZORDER | _SWP_NOACTIVATE):
                    print(f"[Sim Coach] second screen: Windows did not set the live window's size "
                          f"(error {ctypes.get_last_error()}), so it keeps the browser's own")
            return
        time.sleep(0.1)
    print(f"[Sim Coach] second screen: no live window appeared within {wait_s:.0f} s of starting the "
          "browser, so its size was left to the browser")


def app_window_browser() -> str | None:
    """Chrome's or Edge's path as Windows registers it (`App Paths`), or `None` when neither is there."""
    if os.name != "nt":
        return None
    import winreg

    for program in APP_WINDOW_BROWSERS:
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(root, "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\App Paths\\"
                                    + program) as key:
                    path = str(winreg.QueryValue(key, None)).strip().strip('"')
            except OSError:
                continue
            if path and Path(path).is_file():
                return path
    return None


def open_app_window(*, screen: "SecondScreen | None" = None, browser: str | None = None,
                    popen: Callable[..., Any] | None = None,
                    windows: Callable[[], list[int]] = live_app_windows,
                    forward: Callable[[int], bool] = bring_forward,
                    size_later: Callable[[set[int]], None] | None = None) -> dict:
    """Open this run's live page in an **app window of its own** (rig 2026-12-15).

    The driver asked for the second screen as an independent window, moved apart from the app's. What
    the driver had was a tab: the live page opened from the pairing page's address link, a plain link,
    beside the other tabs of the browser window the app is in. An app window is the browser started
    with `--app=<address>`: a window of its own, with no tab strip and no address bar — the driver saw
    one and chose it. It runs on the driver's click only, opens this run's own live address
    on 127.0.0.1 and nothing a request names, and is the driver's own browser and profile, so a
    certificate already trusted there stays trusted. `AppWindowRefused` says why when it cannot.

    A live window that is already open is **brought to the front** instead of a second one opening
    (measured: each start of the browser opened one more). A new one is given its size when it appears
    (`_size_the_new_window`), on a thread of its own so the click is answered at once.

    Two controls ask for it, and both do exactly this: the app's footer button (`core.serve`, for the
    listener the app started) and the pairing page on this PC (`SecondScreen.open_window`, for itself).
    """
    screen = screen if screen is not None else _current
    if screen is None:
        raise AppWindowRefused("the second screen is not running in this app, so there is no live page "
                               "to open")
    already = windows()
    if already:
        if forward(already[0]):
            return {"opened": False, "shown": True}
        raise AppWindowRefused("the live page is already open in a window of its own, and Windows did "
                               "not bring that window to the front: look for “Sim Coach · "
                               "live” on the taskbar")
    program = browser or app_window_browser()
    if not program:
        raise AppWindowRefused("neither Chrome nor Edge is installed where Windows lists programs, so "
                               "the live page could not be opened on its own; the pairing page's "
                               "“small live page” link opens it in a tab")
    import subprocess

    start = popen or subprocess.Popen
    width, height = APP_WINDOW_SIZE
    argv = [program, f"--app={screen.urls('127.0.0.1')['live']}", f"--window-size={width},{height}"]
    extra: dict[str, Any] = {}
    if os.name == "nt":
        extra["creationflags"] = _DETACHED_PROCESS | _CREATE_NEW_PROCESS_GROUP
    start(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
          close_fds=True, **extra)
    if size_later is not None:
        size_later(set(already))
    elif os.name == "nt":
        threading.Thread(target=_size_the_new_window, args=(set(already),),
                         name="simcoach-screen-window", daemon=True).start()
    return {"opened": True, "browser": Path(program).name}
