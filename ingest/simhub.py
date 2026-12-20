"""The SimHub bridge receiver — a `SourceAdapter` over UDP loopback (CONTRACT.md §11, v0.2).

SimHub runs a C# plugin (CONTRACT §11, `simhub/`) that reads any game it supports and puts one JSON
object per datagram on `127.0.0.1`. This file is the other end: it turns those datagrams into the
same `Frame`s `ingest/ams2/native.py` produces, so laps, analysis and the coach never learn that the
source changed (§1: below the adapter, nothing knows what game it is reading).

Units, and who converts them
----------------------------
§4 A3 says an adapter converts units and declares provenance, and the service never assumes. There
are two plugin builds in the field: the v0.1.28 one, which forwards SimHub's raw values, and the
v0.1.29 one, which converts at source. A `hello` that says `"units":"canonical"` is the second kind;
anything else — including the old build, which sends no `units` key at all — is raw SimHub and is
normalised **here**, so neither build records a wrong column. The measured raw conventions (rig,
2026-11-29, same lap through both sources) are in `_RAW_SCALE`: throttle/brake are 0–100, the two
accelerations are m/s², and `long_g` is inverted. `provenance()` says which side did it.

Three kinds of input must never reach a `Frame`:

* **an unknown channel name.** `Frame.__post_init__` raises on a name that is not canonical, and a
  raise here would kill the recorder thread over a typo in the plugin, so unknown keys are counted
  and dropped (§4 A1: only a programming error raises, and a plugin is not one of ours).
* **a non-finite number.** `json` accepts `NaN`/`Infinity`, and an infinity in a CSV cell is poison
  for every module downstream; such a value is dropped, which makes the channel a gap, not a zero (§3).
* **a datagram that is not ours.** A truncated object, a wrong `v`, a byte string from something else
  on the port: each is counted, surfaced in `status().message`, and skipped.

Timestamps
----------
`t_s` is ours (§16 N4), but the *intervals* are the plugin's: a datagram carries `t`, the plugin's
own monotonic millisecond clock (`.NET Stopwatch`, i.e. QueryPerformanceCounter — the same system-wide
counter as Python's `time.perf_counter()`, which is why its step size is sub-microsecond and not the
15.6 ms `GetTickCount64` tick). We therefore keep the plugin's intervals and rebase them onto our own
session clock at the first frame. That matters: the alternative — stamping `t_s` with the arrival
time in this process — would fold every scheduling hiccup of SimHub or of this thread into the lap
time. If the plugin is unloaded and reloaded, its clock restarts at zero; a `t` that goes backwards
rebases the origin instead of rewinding `t_s` (§4 A8 wants strictly increasing).

Pause
-----
A pause is carried explicitly, not inferred from a gap. SimHub keeps calling `DataUpdate` while the
game is paused — measured on the rig: the SimHub instance's out-lap was 79.4 s against native's
2.0 s, because the frozen frames were recorded as driven time. The v0.1.29 plugin therefore puts
`"paused"`/`"in_menu"` at the top of each frame (§11, additive), and this adapter copies them to
`status().paused`, which is the flag `ingest/service.py::_consume` already gates on for native. An
old plugin sends neither key; the adapter then behaves as before — no pause detected — and the
`hello` says so (§4 A3: declare what was done, do not guess).

Windows notes (the rig is Windows 11; none of this is exercised on Linux CI)
---------------------------------------------------------------------------
* `SO_REUSEADDR` is **not** set. On Windows it behaves like `SO_REUSEPORT` elsewhere: a second socket
  may bind the same port and take datagrams away from the first. Without it a double start gets
  `WSAEADDRINUSE` (10048) and `status().error == "bind-failed"`, which the driver can read (§4 A6).
* A UDP socket on Windows can surface `WSAECONNRESET` (10054) from a pending ICMP port-unreachable;
  CPython turns that into `ConnectionResetError` out of `recvfrom`. This socket never sends, so it
  should not happen — it is still treated as "no data", because a game condition must not raise (§4 A1).
* `setblocking(False)` makes an empty socket raise `BlockingIOError` (WSAEWOULDBLOCK), which is the
  normal end of a poll, not an error.
* No `time.monotonic()` anywhere for frame time: on Windows it is `GetTickCount64` rounded to the
  15.6 ms timer tick. `time.perf_counter()` is used, as `ingest/ams2/native.py` does.

The game's process, and the window that would not end (v0.3.31)
---------------------------------------------------------------
The rig, 2026-12-07: **AMS2 was closed and the SimHub window kept recording**; the native window ended
by itself and the driver ended the SimHub one by hand. The two windows learn a different fact:

* the **native** adapter reads AMS2's shared memory, so the game's exit takes the section with it
  (`OpenFileMappingW` fails, `status.connected` false) and `ingest/service.py::_reap_idle` closes the
  folder after five idle polls;
* the **SimHub** adapter reads a socket, and a socket cannot see a process. Its `connected` means "the
  bridge is alive", which is a different sentence from "the game is running". The bridge's own
  `DataUpdate` returns before sending anything when `data.GameRunning` is false
  (`simhub/SimCoachBridge.cs`), so a dead game *should* look like silence — but silence is also what a
  pause menu looks like (`GameRunning` is false there too), which is why `PAUSE_DROPOUT_S` waits two
  minutes, and on the rig the bridge kept sending, so the window never ended at all.

So the adapter asks the operating system the question only the native side got for free:
`game_present()` — is the game's own process in the table — throttled to one look every
`GAME_PROBE_S`, with `None` for "this game's executable is not one I know" (a game id with no entry in
`GAME_PROCESS_TOKENS`). **The question is only asked on Windows** (`os.name == "nt"`): that is the
machine the game runs on, and a POSIX `SimHubAdapter` is a test or a replay with no game process to
find. `probe=` exists so a test can answer it without a game — the decision is `ingest/service.py`'s,
and it is the same decision on either platform.

Wire format helpers at the bottom (`encode_frame`, `encode_hello`, `encode_bye`) exist so the tests —
and the C# plugin's author — have one executable definition of §11 to build against. They are the
inverse of the decoder and are not used by the adapter itself.
"""

from __future__ import annotations

import json
import math
import os
import socket
import sys
import time

from core.contract import (
    CHANNELS,
    INTEGER_CHANNELS,
    AdapterConfig,
    ChannelMap,
    Frame,
    SourceStatus,
)

#: §11 fixes v1 of the wire format.
WIRE_VERSION = 1

#: §11's port. The app's own HTTP port is 8765 (`core/serve.py`), so the bridge never collides with it.
DEFAULT_PORT = 8766

#: §11 says a datagram is at most 1400 bytes. Measured against the driver's own recording, a full
#: AMS2 frame is larger: 64 of the 70 channels present, compact JSON, 6 significant digits = **1450
#: bytes**, and all 70 populated = 1820. 1400 is a path-MTU figure for a network; this transport is
#: loopback, where the datagram limit is 65 507. The receiver therefore accepts up to `MAX_DATAGRAM_BYTES`
#: and counts (does not reject) anything above the §11 figure, so a contract 1.1 can settle the number
#: with the measurement in front of it. The measurement is reproduced in the report.
CONTRACT_DATAGRAM_BYTES = 1400
MAX_DATAGRAM_BYTES = 8192
RECV_BUFFER = 65_507            # the largest UDP payload there is; anything bigger is already lost

#: No datagram for this long and the bridge is gone (§4 A5 asks for a heartbeat within 2 s to decide
#: that SimHub is the source, so the receiver's own patience is half of that).
DROPOUT_S = 1.5
#: A bridge that is quiet because the game is paused is not a bridge that is gone. While paused the
#: only datagram may be the 1 s hello, and a pause menu can stop even that (`GameRunning` false), so
#: the patience while `status.paused` is minutes, not seconds — otherwise `_reap_idle` closes the
#: folder and one session becomes one folder per pause. A game closed while paused still ends, late.
PAUSE_DROPOUT_S = 120.0
REOPEN_INTERVAL_S = 1.0         # §4 A6: retry a failed bind once a second
MAX_DATAGRAMS_PER_READ = 2000   # a bound on one poll, so a flood cannot starve the writer thread
INTERVALS_KEPT = 240            # the same window `ingest/ams2/native.py` keeps for the rate

_CHANNEL_SET = frozenset(CHANNELS)
_INTEGER_CHANNELS = frozenset(INTEGER_CHANNELS)

#: **Which process is the game's own** (v0.3.31), per game id `GAME_ALIASES` can produce. A token
#: is matched against the executable name, casefolded: AMS2 ships `AMS2AVX.exe`
#: (`…\Steam\steamapps\common\Automobilista 2\AMS2AVX.exe`, named in the game's own crash reports and
#: in the community shared-memory bridges), and `AMS2.exe` is the other spelling in circulation — both
#: carry `ams2`. `automobilista` is the folder's name and a second belt on the same trousers. A game
#: that is not listed here is answered `None` — "unknown" — and **never** "absent": a wrong name would
#: end a live window, and no test on this machine can tell the two apart. Adding a game is adding its
#: executable's token here, and the rig's own Task Manager is what confirms it.
GAME_PROCESS_TOKENS: dict[str, tuple[str, ...]] = {"AMS2": ("ams2", "automobilista")}

#: How often `game_present()` may look at the process table. The table is a `CreateToolhelp32Snapshot`
#: on Windows (one copy of the system's process list, ~0.5 ms measured by `core.warm`) and a walk of
#: `/proc` here; once every two seconds is invisible either way, and `ingest/service.py` needs
#: `GAME_GONE_S` of absence before it ends a window, so this is the resolution of that clock.
GAME_PROBE_S = 2.0

#: `hello.units` — who applied the unit table. Absent means `UNITS_RAW`: the v0.1.28 plugin build,
#: and every build before it, forwards SimHub's own numbers.
UNITS_RAW = "simhub"
UNITS_CANONICAL = "canonical"

#: Raw SimHub value × this = the contract's unit. Measured on the rig 2026-11-29 (the same lap through
#: native and the bridge): throttle/brake spread ratio 99.98 / 99.73 against a contract of 0–1;
#: `AccelerationSway` ratio 9.81 with the sign correct; `AccelerationSurge` ratio 9.77 with
#: **correlation −0.977** — m/s² and inverted. `clutch` follows SimHub's same percentage convention;
#: it was not part of that comparison, so it is the one entry here the rig has not confirmed.
_RAW_SCALE: dict[str, float] = {
    "throttle": 0.01,
    "brake": 0.01,
    "clutch": 0.01,
    "lat_g": 1.0 / 9.81,
    "long_g": -1.0 / 9.81,
}

#: §11 wants a number where SimHub has text: its `Gear` is `"N"`, `"R"`, `"1"`…`"6"` (B5).
_GEAR_TEXT = {"n": 0, "r": -1}

#: SimHub's `GameName` against the id the native adapter publishes (B2; measured `Automobilista2`
#: vs `AMS2`). Keys are compared casefolded, with runs of whitespace collapsed. A name that is not
#: listed is kept as the bridge sent it: guessing another game's native id would be worse than a
#: folder prefix the driver can see and the changelog can explain.
GAME_ALIASES = {
    "automobilista2": "AMS2",
    "automobilista 2": "AMS2",
    "ams2": "AMS2",
}



# ------------------------------------------------------------------------------------------------
# Decoding helpers
# ------------------------------------------------------------------------------------------------


def _finite(value: object) -> float | int | None:
    """A JSON number, or None when it is missing or not a number at all.

    `bool` is an `int` in Python and JSON `true`/`false` is how a C# plugin would naturally send a
    flag, so booleans are accepted and become 0/1. Anything else — a string, a list, `null`, NaN,
    +infinity — is *missing*, never 0 (§3: zero is a measurement).
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    return None


def coerce_gear(value: object) -> int | None:
    """Gear as a number: `N`→0, `R`→−1, `"3"`→3 (B5). Nothing else is a gear."""
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.casefold() in _GEAR_TEXT:
            return _GEAR_TEXT[text.casefold()]
        try:
            number = float(text)
        except ValueError:
            return None
        return int(round(number)) if math.isfinite(number) else None
    number = _finite(value)
    return None if number is None else int(round(number))


def coerce_channel(name: str, value: object) -> float | int | None:
    """One canonical channel's value, or None if the payload cannot be believed."""
    if name == "gear":
        return coerce_gear(value)
    number = _finite(value)
    if number is None:
        return None
    if name in _INTEGER_CHANNELS:
        return int(round(number))
    return float(number)


def normalise_units(values: dict[str, float | int | None], units: str) -> None:
    """Apply `_RAW_SCALE` in place unless the plugin already did (§4 A3)."""
    if units == UNITS_CANONICAL:
        return
    for name, scale in _RAW_SCALE.items():
        value = values.get(name)
        if value is not None:
            values[name] = float(value) * scale


def flag(value: object) -> bool | None:
    """A JSON truth value sent as a bool, a 0/1 number or a word; None if it is none of those."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().casefold()
        if text in ("1", "true", "yes", "on"):
            return True
        if text in ("0", "false", "no", "off"):
            return False
    return None


def process_names() -> list[str] | None:
    """Every process's executable name, or `None` when this platform will not say.

    The walk itself is `core.warm`'s — one implementation of "what is running", written for the
    interpreter-transparency rule and its audit (`docs/reference/win32-audit.md`), and a second copy
    here would be a second thing to get wrong. It is reached through `getattr` because it is that
    module's private half: if another release renames it, this answers **unknown** and the window-ending
    rule simply does not fire, which is the safe direction (a window that stays open is a nuisance; a
    window that closes under a driving car loses a stint).
    """
    from core import warm

    table = getattr(warm, "_process_table_windows" if os.name == "nt" else "_process_table_posix",
                    None)
    if table is None:
        return None
    try:
        return [str(row[2]) for row in table()]
    except (OSError, ValueError, IndexError, TypeError):
        return None


def game_in(names: list[str] | None, game: str | None) -> bool | None:
    """Is the game's process among these names? The **rule**, with the table handed in.

    Split out from the walk so it is the same rule on every platform and so it can be measured where
    the game is not: `tests/test_g20_recording_stream.py` runs it on the rig's own process names
    (`AMS2AVX.exe`, `SimHubWPF.exe`) without a Windows machine. `None` — this build does not know the
    game's executable (`GAME_PROCESS_TOKENS`) or the table could not be read — is "cannot say", and
    only a `False` from a real look may ever end a window.
    """
    if names is None:
        return None
    tokens = GAME_PROCESS_TOKENS.get(canonical_game(game) or "")
    if not tokens:
        return None
    for name in names:
        folded = str(name).casefold()
        if any(token in folded for token in tokens):
            return True
    return False


def game_process_present(game: str | None) -> bool | None:
    """Is the game's own process running? `True`, `False`, or `None` for "cannot say".

    **Windows only**: that is the machine the game runs on, and a POSIX `SimHubAdapter` is a test or
    a replay with no game process to find, so the question is not asked there (`None`). The rule
    itself is `game_in`, which is platform-free and is what the tests measure.
    """
    if os.name != "nt":
        return None
    return game_in(process_names(), game)


def canonical_game(name: str | None) -> str | None:
    """The identity key's game id: SimHub's spelling mapped to the native one (B2)."""
    if not name:
        return None
    text = name.strip()
    if not text:
        return None
    return GAME_ALIASES.get(" ".join(text.split()).casefold(), text)



class SimHubAdapter:
    """Source adapter for the SimHub bridge (§4, `source_id="simhub"`)."""

    source_id = "simhub"

    def __init__(self, port: int | None = None, *, probe=None) -> None:
        self._sock: socket.socket | None = None
        # port 0 asks the kernel for a free one — the tests use it to stay off 8766
        self._port = DEFAULT_PORT if port is None else int(port)
        self._status = SourceStatus(game=None)
        self._status.message = "SimHub bridge not opened yet"
        self._t0 = 0.0
        self._last_bind_attempt = 0.0
        self._last_datagram_at: float | None = None
        self._identity: dict[str, object] | None = None
        self._capabilities: dict[str, bool] = {}
        self._flag_capability: dict[str, bool] = {}
        self._compound_codes: dict[str, int] = {}
        self._observed: set[str] = set()
        self._unknown_channels: set[str] = set()
        self._counts: dict[str, int] = {}
        self._units = UNITS_RAW              # until a hello says the plugin converted
        self._units_declared: str | None = None
        self._game_reported: str | None = None
        self._prev_signature: tuple | None = None
        self._pause_seen = False
        self._evidence: list[dict] = []
        self._frames = 0
        self._intervals: list[float] = []
        self._prev_frame_t: float | None = None
        self._wire_base_ms: float | None = None
        self._last_wire_ms: float | None = None
        self._t_base_s = 0.0
        self._last_t_s: float | None = None
        self._bye = False
        #: v0.3.31: "is the game's own process running", asked of the operating system (see the
        #: module docstring). `probe` exists for a test — the decision made from the answer is
        #: `ingest/service.py`'s and is the same one on every platform.
        self._probe = probe if probe is not None else game_process_present
        self._probe_at: float | None = None
        self._probe_answer: bool | None = None

    # -- lifecycle ---------------------------------------------------------------------------
    def open(self, cfg: AdapterConfig | None = None) -> None:
        cfg = cfg or AdapterConfig()
        settings = cfg.settings or {}
        if settings.get("simhub_port"):
            self._port = int(settings["simhub_port"])  # type: ignore[arg-type]
        self._t0 = time.perf_counter()
        self._last_bind_attempt = 0.0
        self._try_bind()

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            finally:
                self._sock = None
        self._status.connected = False
        self._status.paused = False       # no socket, no pause state
        if not self._bye:
            self._status.message = "closed"

    # -- reading -----------------------------------------------------------------------------
    def read(self) -> list[Frame]:
        """Every complete frame that arrived since the last call; `[]` is normal (§4 A1)."""
        now = time.perf_counter()
        if self._sock is None:
            if now - self._last_bind_attempt >= REOPEN_INTERVAL_S:
                self._try_bind()
            if self._sock is None:
                return []

        frames: list[tuple[Frame, bool]] = []
        for _ in range(MAX_DATAGRAMS_PER_READ):
            try:
                data, _origin = self._sock.recvfrom(RECV_BUFFER)  # type: ignore[union-attr]
            except BlockingIOError:
                break                      # WSAEWOULDBLOCK: nothing pending, the normal case
            except ConnectionResetError:
                self._count("reset")       # Windows ICMP quirk, see the module docstring
                continue
            except OSError as exc:
                self._status.error = "recv-failed"
                self._status.message = f"UDP receive failed on 127.0.0.1:{self._port}: {exc}"
                self._status.connected = False
                break
            if not data:
                self._count("empty")
                continue
            decoded = self._decode(data, now)
            if decoded is not None:
                frames.append(decoded)

        if len(frames) > 1:
            frames.sort(key=lambda item: item[0].t_s)
        out: list[Frame] = []
        for frame, frozen in frames:
            if self._last_t_s is not None and frame.t_s <= self._last_t_s:
                self._count("duplicate")   # §4 A8: a tie is the same frame, and is dropped
                continue
            self._last_t_s = frame.t_s
            out.append(frame)
            # one evidence entry per returned frame, in order: the bridge has no writer counter, so
            # only the pause flag is evidence (§16 N2). `_note_dropped` folds it into the next row,
            # which is what lets `laps/split.py` subtract a pause the car's speed cannot reveal.
            self._evidence.append({"seq": None, "seq_delta": None, "game_state": None})
            self._publish_frame(frame, now, frozen)
        self._expire(now)
        return out

    def drain_evidence(self) -> list[dict]:
        """§16 N2: one entry per frame the last `read()` returned, in order.

        `seq`/`seq_delta` stay empty on purpose: SimHub's 60 Hz send rate is not the game's update
        rate, so a "writes missed" count would be a fiction. A missing key is unknown, not zero.
        """
        out, self._evidence = self._evidence, []
        return out

    def game_present(self) -> bool | None:
        """Is the game's own process in the process table? `None` when this build cannot say.

        Asked by `ingest/service.py::_reap_idle`, at most once per `GAME_PROBE_S`: the table is a
        system-wide copy and the frame loop asks this every poll. `None` — an unknown game, a refused
        walk, a platform with no game — is **not** "absent": only a `False` from a successful look may
        end a window, and the service waits `GAME_GONE_S` before it does even then.

        `status.game` is the bridge's own name for the game (`corrected` to the native id by
        `canonical_game`), and the process token table is keyed on that. A source that has not named a
        game yet is `None` too: there is nothing to look for.
        """
        try:
            game = self._status.game
        except Exception:                    # pragma: no cover - a status that cannot be read
            game = None
        if not game:
            return None
        now = time.perf_counter()
        if self._probe_at is not None and now - self._probe_at < GAME_PROBE_S:
            return self._probe_answer
        self._probe_at = now
        try:
            self._probe_answer = self._probe(game)
        except Exception:
            self._probe_answer = None
        return self._probe_answer

    def port(self) -> int:
        """The port actually bound (a requested 0 is resolved to the kernel's choice)."""
        return self._port

    def status(self) -> SourceStatus:
        """Cheap by construction: a cached dataclass, no socket call, no I/O (§4 A4)."""
        return self._status

    def channels(self) -> ChannelMap:
        """What the plugin says it can send, plus whatever actually arrived (§3)."""
        known = {name: True for name in self._observed}
        for name, present in self._capabilities.items():
            if name in _CHANNEL_SET:
                known.setdefault(name, bool(present))
        return known

    def provenance(self) -> dict:
        return {
            # the plugin forwards the game's own lap distance; it never derives it
            "distance_source": "game",
            # the wheel-speed unit is converted in the plugin, against the same §16 N8 evidence
            "wheel_rps_unit": "plugin",
            "gravity_m_s2": 9.81,
            "steering_sign_applied": 1,          # §R3 applied by the plugin, not again here
            "lap_validity": "game" if self._capabilities.get("lap_valid") else "unknown",
            # Appendix C keeps the compound names here, in channels.json: the lap file stays numeric
            "compound_codes": dict(self._compound_codes),
            "wire_format": f"simhub-json-v{WIRE_VERSION}",
            "unknown_channel_keys": sorted(self._unknown_channels),
            # §4 A3: say which side applied the unit table, so a wrong column can be traced to a
            # build rather than guessed at. `game_name_reported` keeps SimHub's own spelling (B2).
            "units_normalised_by": "plugin" if self._units == UNITS_CANONICAL else "receiver",
            # what the last hello *declared*, which is the only after-the-fact proof of which plugin
            # build was loaded — `units_normalised_by` says who converted, not who promised what
            "units_declared": self._units_declared,
            "game_name_reported": self._game_reported,
            "pause_carried": self._pause_seen,
            "flag_capability": dict(self._flag_capability),
        }

    # -- socket ------------------------------------------------------------------------------
    def _try_bind(self) -> bool:
        self._last_bind_attempt = time.perf_counter()
        if self._sock is not None:
            return True
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            # A Windows socket's receive buffer defaults to 64 kB (SO_RCVBUF, documented for
            # winsock), which is 44 ms of frames at 60 Hz x 1450 bytes — thin for a machine that is
            # also running the game. 1 MB is ~1.4 s of slack; the kernel clamps it to rmem_max.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
        except OSError:
            pass
        try:
            sock.bind(("127.0.0.1", self._port))
        except OSError as exc:
            sock.close()
            # 10048 is WSAEADDRINUSE: another instance of the receiver (or the port is taken).
            self._status.connected = False
            self._status.error = "bind-failed"
            self._status.message = (
                f"cannot listen on 127.0.0.1:{self._port} ({exc}). Another Sim Coach is probably "
                f"running; the bridge keeps sending, this receiver retries every second."
            )
            return False
        sock.setblocking(False)
        self._port = sock.getsockname()[1]     # resolves a requested port 0
        self._sock = sock
        self._status.error = None
        self._status.game = None
        self._status.paused = False
        self._status.message = (
            f"listening on 127.0.0.1:{self._port} for the SimHub bridge "
            f"(nothing heard yet)"
        )
        return True

    # -- one datagram ------------------------------------------------------------------------
    def _decode(self, data: bytes, now: float) -> tuple[Frame, bool] | None:
        if len(data) > MAX_DATAGRAM_BYTES:
            self._count("oversize")
            self._status.error = "oversize-datagram"
            self._status.message = (
                f"a {len(data)}-byte datagram from the bridge was dropped; this receiver accepts "
                f"{MAX_DATAGRAM_BYTES}"
            )
            return None
        if len(data) > CONTRACT_DATAGRAM_BYTES:
            self._count("over-contract-size")
        try:
            payload = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            # a truncated datagram lands here: `{"v":1,"t":12` is not JSON
            self._count("bad-datagram")
            self._status.error = "bad-datagram"
            self._status.message = f"{len(data)}-byte datagram is not JSON ({exc.__class__.__name__})"
            return None
        if not isinstance(payload, dict):
            self._count("bad-datagram")
            self._status.error = "bad-datagram"
            self._status.message = f"a datagram holds a {type(payload).__name__}, not a §11 object"
            return None

        version = payload.get("v")
        if version != WIRE_VERSION:
            self._count("wrong-version")
            self._status.error = "wrong-version"
            self._status.message = (
                f"the bridge sends wire format v{version!r}; this receiver speaks v{WIRE_VERSION}. "
                f"Is the plugin a newer build than the app?"
            )
            return None

        if "hello" in payload:
            self._accept_hello(payload, now)
            return None
        if "bye" in payload:
            self._accept_bye(now)
            return None
        if "s" not in payload:
            self._count("bad-datagram")
            self._status.error = "bad-datagram"
            self._status.message = f"a v{version} datagram has neither hello, bye nor s: {sorted(payload)}"
            return None
        return self._accept_frame(payload, now)

    def _accept_hello(self, payload: dict, now: float) -> None:
        hello = payload.get("hello")
        if not isinstance(hello, dict):
            self._count("bad-datagram")
            return
        identity = {
            "game": canonical_game(_text(hello.get("game"))),
            "track": _text(hello.get("track")),
            "layout": _text(hello.get("layout")),
            "car": _text(hello.get("car")),
            "car_class": _text(hello.get("car_class")),
        }
        reported = _text(hello.get("game"))
        self._game_reported = reported
        units = _text(hello.get("units"))
        # Anything that is not the new plugin's promise is treated as raw SimHub, which is what the
        # v0.1.28 build (and every build before it) sends. The receiver is the safe side of the bet.
        units_now = UNITS_CANONICAL if units and units.casefold() == UNITS_CANONICAL else UNITS_RAW
        if self._units_declared is not None and units_now != self._units_declared:
            # A plugin reload can swap a build mid-session, and the numbers before and after are not
            # in the same units: start the repeat signature again. A hello on its own must NOT reset
            # it — the plugin re-sends its last frame after every hello, and clearing here would let
            # one duplicate through per second, which for an old build (no pause flag) means one
            # frozen row per second for a whole pause.
            self._count("units-changed")
            self._prev_signature = None
        self._units = self._units_declared = units_now
        capabilities = hello.get("capabilities")
        self._capabilities = {
            str(name): bool(present) for name, present in (capabilities or {}).items()
            if str(name) in _CHANNEL_SET
        } if isinstance(capabilities, dict) else {}
        codes = hello.get("compound_codes")
        if isinstance(codes, dict):
            self._compound_codes = {
                str(name): int(code) for name, code in codes.items()
                if _finite(code) is not None
            }
        flags = hello.get("flags")
        # B3 evidence: whether the plugin's SimHub build exposes GamePaused/GameInMenu at all. Without
        # it, "the game was never paused" and "the property name is wrong" look identical on the rig.
        self._flag_capability = (
            {str(name): bool(present) for name, present in flags.items()}
            if isinstance(flags, dict) else {}
        )
        hz = _finite(hello.get("hz"))
        length = _finite(hello.get("track_length_m"))
        self._last_datagram_at = now
        self._bye = False
        status = self._status
        if identity["game"] is None:
            # The plugin's first hello (from Init) arrives before SimHub has seen a game, so `game`
            # is empty. A frame with no game name must not open a session called "unknown" (§4 A9),
            # so the identity is withheld and frames stay held until a hello names the game — the
            # same state as a frame that arrives before any hello at all.
            self._identity = None
            status.connected = False
            status.error = "no-game"
            status.message = (
                "the bridge is up and has not named a game yet; frames are held until a hello "
                "names one (start the game, or wait one second)"
            )
            return
        self._identity = identity
        status.connected = True
        status.game = identity["game"]
        status.track = identity["track"]
        status.layout = identity["layout"]
        status.car = identity["car"]
        status.car_class = identity["car_class"]
        if length:
            status.track_length_m = float(length)
        if hz and status.sample_hz_measured is None:
            # the declared rate fills the field only until frames can be timed (R7 wants the measured
            # one, and `update_from_source` keeps whatever it is given)
            status.sample_hz_measured = float(hz)
        status.error = None
        parts = [f"SimHub bridge on 127.0.0.1:{self._port}"]
        if hz:
            parts.append(f"declared {float(hz):g} Hz")
        if status.game:
            parts.append(f"{status.game} {status.car or '?'} at {status.track or '?'}")
        status.message = " · ".join(parts)

    def _accept_bye(self, now: float) -> None:
        self._last_datagram_at = now
        self._bye = True
        self._identity = None
        self._prev_signature = None
        status = self._status
        status.connected = False
        status.paused = False          # no plugin: there is nothing left to be paused
        status.error = None
        status.message = "the SimHub plugin unloaded (bye); waiting for hello"

    def _accept_frame(self, payload: dict, now: float) -> tuple[Frame, bool] | None:
        self._last_datagram_at = now
        self._bye = False
        values_in = payload.get("s")
        if not isinstance(values_in, dict):
            self._count("bad-datagram")
            self._status.error = "bad-datagram"
            self._status.message = f"a frame carries {type(values_in).__name__} as s, not an object"
            return None
        if self._identity is None:
            # §11 sends hello every second and on connect; a frame with no identity cannot open a
            # session with a track and a car, so it is held out until hello arrives (§4 A9).
            self._count("no-identity")
            self._status.error = "no-hello"
            self._status.message = "frames are arriving but no hello has named the game yet"
            return None

        values: dict[str, float | int | None] = {}
        for name, raw in values_in.items():
            if name not in _CHANNEL_SET:
                self._unknown_channels.add(str(name))
                self._count("unknown-channel")
                continue
            values[name] = coerce_channel(str(name), raw)
            if values[name] is not None:
                self._observed.add(str(name))
        if not values:
            self._count("empty-frame")
            return None
        normalise_units(values, self._units)
        if "lap_valid" not in values and not self._capabilities.get("lap_valid", False):
            values["lap_valid"] = 1          # R5: no invalidation channel means the lap counts as valid

        paused = flag(payload.get("paused"))
        in_menu = flag(payload.get("in_menu"))
        if paused is not None or in_menu is not None:
            self._pause_seen = True
        frozen = paused is True or in_menu is True
        status = self._status
        # B3: the native adapter's `paused` is game_state != playing; a menu is the same kind of
        # frozen. `_consume` gates on this, so a paused frame is counted and dropped, not written.
        # The flag is republished with every returned frame in `_publish_frame`, so `status()` after
        # `read()` is the flag of the last *returned* frame, not of a trailing repeat. It is still a
        # per-batch value when the service consumes frame by frame; the cost is bounded — at pause
        # onset `_consume` drops the batch's earlier live frames too, which is safe, and no frozen
        # frame can be written by mistake (the repeat filter removes those).
        status.connected = True
        status.error = None
        if status.message and status.message.startswith("frames are arriving"):
            status.message = None

        t_ms = _finite(payload.get("t"))
        lap = _finite(payload.get("lap"))    # optional, additive to §11: see the report
        lap_number = None if lap is None else int(lap)
        if lap_number is not None:
            status.lap = lap_number

        # B6: SimHub sends at 60 Hz while the game updates at ~45 Hz, and 14 % of the datagrams
        # repeat the previous one exactly (3,911 of 27,903 on the rig). A repeat carries no
        # information and would inflate the row count and the measured rate. The pause flags are
        # part of the signature, so an unpause is published even when the car has not moved yet —
        # otherwise a frozen `paused=True` could outlive the pause and silence the rest of a stint.
        if t_ms is not None and self._last_wire_ms is not None and t_ms < self._last_wire_ms:
            # the plugin was unloaded and reloaded: its clock restarted, so its first frame must be
            # published even if every value in it repeats the last one before the reload
            self._prev_signature = None
        # over the canonical channel list, not the dict as it arrived: a channel sent as NaN and the
        # same channel omitted are the same empty cell on disk (§3), so they are the same repeat
        signature = (tuple(values.get(name) for name in CHANNELS), lap_number, paused, in_menu)
        if signature == self._prev_signature:
            self._count("repeat")
            return None
        self._prev_signature = signature
        return Frame(t_s=self._stamp(t_ms, now), values=values, lap=lap_number), frozen

    # -- time --------------------------------------------------------------------------------
    def _stamp(self, t_ms: float | None, now: float) -> float:
        """The plugin's interval, on our session clock (§16 N4, §4 A8)."""
        session_now = now - self._t0
        if t_ms is None:
            self._count("no-timestamp")
            return session_now
        if self._wire_base_ms is None or (self._last_wire_ms is not None and t_ms < self._last_wire_ms):
            # first frame, or the plugin reloaded and its Stopwatch restarted at zero
            self._wire_base_ms = float(t_ms)
            self._t_base_s = session_now
        self._last_wire_ms = float(t_ms)
        return self._t_base_s + (float(t_ms) - self._wire_base_ms) / 1000.0

    def _publish_frame(self, frame: Frame, now: float, paused: bool = False) -> None:
        status = self._status
        status.paused = paused
        self._frames += 1
        status.frames_total = self._frames
        status.last_frame_mono = now
        if self._prev_frame_t is not None:
            interval = frame.t_s - self._prev_frame_t
            if interval > 0:
                self._intervals.append(interval)
                if len(self._intervals) > INTERVALS_KEPT:
                    self._intervals.pop(0)
        self._prev_frame_t = frame.t_s
        # mean rate over the window, never 1/median (R7), and driving time only: a pause or a stalled
        # bridge is not a sample interval (A2c)
        driving = [dt for dt in self._intervals if dt < 0.5]
        if len(driving) >= 8:
            status.sample_hz_measured = round(len(driving) / sum(driving), 2)
        if self._unknown_channels and not status.message:
            status.message = f"ignored unknown channel(s): {', '.join(sorted(self._unknown_channels))}"

    def _expire(self, now: float) -> None:
        status = self._status
        if self._last_datagram_at is None:
            return
        silent = now - self._last_datagram_at
        if status.connected and status.paused and silent <= PAUSE_DROPOUT_S:
            # see PAUSE_DROPOUT_S: near-silence during a pause is normal, not a departure
            if silent > DROPOUT_S and not (status.message or "").startswith("the game is paused"):
                status.message = (f"the game is paused or in a menu; no new datagram until it "
                                  f"resumes ({silent:.1f} s)")
            return
        if silent > DROPOUT_S and status.connected:
            status.connected = False
            status.paused = False          # nothing is arriving, so nothing confirms a pause
            self._prev_signature = None    # after a gap even an identical frame is news
            status.error = "dropout"
            status.message = (
                f"no datagram from the bridge for {silent:.1f} s; is SimHub running and the plugin "
                f"loaded? (gaps in a recording are normal; this is silence at the socket)"
            )

    def _count(self, what: str) -> None:
        self._counts[what] = self._counts.get(what, 0) + 1

    # -- diagnostics -------------------------------------------------------------------------
    def counters(self) -> dict[str, int]:
        """How many datagrams were skipped and why. Not part of §4; used by tests and `--listen`."""
        return dict(self._counts)


def _text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


# ------------------------------------------------------------------------------------------------
# The wire format, executable (CONTRACT §11). The plugin's C# must produce these bytes.
# ------------------------------------------------------------------------------------------------


def six_significant(value: object) -> float | int | None:
    """§11's rounding: 6 significant digits, written as a JSON number, None for missing."""
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    rounded = float(f"{number:.6g}")
    return int(rounded) if rounded.is_integer() and abs(rounded) < 2**53 else rounded


def encode_frame(
    t_ms: float,
    values: dict[str, object],
    *,
    version: int = WIRE_VERSION,
    lap: int | None = None,
    paused: bool | None = None,
    in_menu: bool | None = None,
) -> bytes:
    """One §11 data frame. Missing channels are omitted, never zero.

    `lap`, `paused` and `in_menu` are the additive top-level fields of contract 1.5 (§11): the game's
    lap counter, and the two frozen states the native adapter gets from `game_state`.
    """
    body = {
        str(name): six_significant(value)
        for name, value in values.items()
        if six_significant(value) is not None
    }
    payload: dict[str, object] = {"v": int(version), "t": round(float(t_ms), 3), "s": body}
    if lap is not None:
        payload["lap"] = int(lap)
    if paused is not None:
        payload["paused"] = bool(paused)
    if in_menu is not None:
        payload["in_menu"] = bool(in_menu)
    return json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")


def encode_hello(
    *,
    game: str = "AMS2",
    track: str | None = None,
    layout: str | None = None,
    car: str | None = None,
    car_class: str | None = None,
    hz: float | None = 60.0,
    capabilities: dict[str, bool] | None = None,
    track_length_m: float | None = None,
    compound_codes: dict[str, int] | None = None,
    units: str | None = None,
    flags: dict[str, bool] | None = None,
    version: int = WIRE_VERSION,
) -> bytes:
    """The §11 `hello`, which the plugin sends on connect and every second.

    `units="canonical"` is the v0.1.29 plugin's promise that it applied `_RAW_SCALE` itself; without
    it the receiver normalises, which is what an older plugin needs.
    """
    hello: dict[str, object] = {"game": game}
    for key, value in (("track", track), ("layout", layout), ("car", car), ("car_class", car_class)):
        if value is not None:
            hello[key] = value
    if hz is not None:
        hello["hz"] = float(hz)
    if capabilities is not None:
        hello["capabilities"] = {str(k): bool(v) for k, v in capabilities.items()}
    if track_length_m is not None:
        hello["track_length_m"] = float(track_length_m)   # additive to §11; see the report
    if compound_codes:
        hello["compound_codes"] = {str(k): int(v) for k, v in compound_codes.items()}
    if units is not None:
        hello["units"] = str(units)
    if flags is not None:
        hello["flags"] = {str(k): bool(v) for k, v in flags.items()}
    return json.dumps({"v": int(version), "hello": hello}, separators=(",", ":")).encode("utf-8")


def encode_bye(*, version: int = WIRE_VERSION) -> bytes:
    return json.dumps({"v": int(version), "bye": {}}, separators=(",", ":")).encode("utf-8")


# ------------------------------------------------------------------------------------------------
# Rig diagnostic: `python -m ingest.simhub --listen 5`
# ------------------------------------------------------------------------------------------------


def main(argv: list[str]) -> int:
    port = DEFAULT_PORT
    seconds = 5.0
    args = list(argv)
    if "--port" in args:
        port = int(args[args.index("--port") + 1])
    if "--listen" in args:
        seconds = float(args[args.index("--listen") + 1])
    adapter = SimHubAdapter(port)
    adapter.open(AdapterConfig())
    status = adapter.status()
    if status.error:
        print(f"simhub: {status.message}", file=sys.stderr)
        return 1
    print(f"listening on 127.0.0.1:{port} for {seconds:.0f} s — start SimHub and load the plugin")
    deadline = time.perf_counter() + seconds
    seen = 0
    while time.perf_counter() < deadline:
        for frame in adapter.read():
            seen += 1
            if seen <= 5:
                print(f"  t={frame.t_s:8.3f} s  {len(frame.values)} channels  "
                      f"speed={frame.values.get('speed_kmh')}")
        time.sleep(0.002)
    status = adapter.status()
    print(f"{seen} frames · {status.game} {status.car} at {status.track} · "
          f"{status.sample_hz_measured or 0:.2f} Hz · skipped {adapter.counters()}")
    if not seen:
        print(f"nothing arrived. {status.message}")
    adapter.close()
    return 0 if seen else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
