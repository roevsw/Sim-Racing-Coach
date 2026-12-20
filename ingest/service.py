"""The always-on recorder: no setup, no car or track setting.

The service polls whatever source adapter it was given. When frames arrive and the car is on track it
opens a session folder; when the car, track, layout or game changes it closes that folder and opens a
new one. Nothing here knows what AMS2 is.
"""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from core.contract import CANONICAL_COLUMNS, AdapterConfig, Frame, SessionMeta, SourceAdapter
from ingest.live import LiveTracker, with_recorded_laps
from ingest.recorder import Recorder

class _DeadAdapter:
    """Stands in for a source that failed to open, so the page can say why."""

    source_id = "dead"

    def __init__(self, message: str) -> None:
        from core.contract import SourceStatus

        self._status = SourceStatus(connected=False, error="open-failed", message=message)

    def read(self):
        return []

    def status(self):
        return self._status

    def channels(self):
        return {}

    def provenance(self):
        return {}

    def close(self):
        return None


def drain_evidence(adapter: SourceAdapter) -> list[dict]:
    """The §16 N2 evidence for the frames of the last `read()`, or [] for a source without one.

    Optional by design: replay and synthetic have no `mSequenceNumber` to report, and a silent
    source must not break the loop that records a live game.
    """
    drain = getattr(adapter, "drain_evidence", None)
    if drain is None:
        return []
    try:
        return list(drain() or [])
    except Exception:
        return []


POLL_RECORDING_S = 0.001
POLL_IDLE_S = 0.25
#: ...and how slowly the loop may ask a source that has nothing new (G56, rig 2026-12-04).
#:
#: The rig's own log separates the window's steady CPU into two arms: **14.9 % of a core while the
#: game was paused** — where this service writes no row at all, because it drops every frame a paused
#: game publishes — and **20.4 % while driving**. So ~15 points of it are paid *per poll*, not per
#: row, and the poll is `POLL_RECORDING_S` = 1 ms: ~900 asks a second to a source that publishes at
#: 37–60 Hz, i.e. 25 empty polls for every frame. What one of those asks costs is the one number in
#: this loop that is the platform's, not ours (a timed wait is 16 µs of CPU here and ~180 µs on the
#: rig by that log), and the fix does not need to know: ask less often.
#:
#: The rule is self-tuning and has no contract to change. Three asks in a row that brought no frame
#: mean the source is slower than this loop, so the next ask waits `POLL_RECORDING_MAX_S`; one frame
#: puts it back on 1 ms at once. A source that hands over a frame on **every** ask (a replay at
#: `replay_speed=0`, a synthetic feed, every test that drives this service) never sees the long poll,
#: so nothing that used to arrive can be missed: 4 ms is still four asks per frame at 60 Hz.
POLL_RECORDING_MAX_S = 0.004
POLL_QUIET_POLLS = 3
CHANNEL_KEYS = CANONICAL_COLUMNS[1:]
#: **Which sources can report the game's own pit state** (G56, rig 2026-12-05). `SourceStatus.in_pit`
#: has a default of `False`, so "the source did not say" and "the source said no" are the same value
#: unless the service knows the adapter. It does: `native_ams2` reads `mPitModes` out of AMS2's shared
#: memory block (`ingest/ams2/shm.py`, one entry per car), which is the game's own pit state and the
#: only thing the recorder may defer on. Everything else — a replay file, a synthetic feed, the SimHub
#: bridge, any test adapter — has no such channel, is passed `None` instead of a fabricated `False`,
#: and its after-work therefore waits until the session ends (`Recorder.vehicle_state`). That is the
#: documented, tested behaviour, not a fallback: a slower page is always the right trade.
PIT_STATE_SOURCES: frozenset[str] = frozenset({"native_ams2"})


def pit_state(status: object) -> dict[str, Any]:
    """The game's own pit state, as the page and the overlay read it: four values, unknown is `None`.

    Every value is the source's own word (`SourceStatus.pit_lane`, `.pit_box`, `.pit_limiter`,
    `.pit_mode`), never inferred from a distance or a speed — the same rule as `in_pit` (G56). A
    source that does not report the pits leaves all four `None`, and the caller says so in words; a
    source that reports them answers `True`/`False`, and `False` here means the game said no.

    A stub adapter in a test has no such attributes at all; `getattr` makes that "cannot say" rather
    than an `AttributeError` on the page.
    """
    return {"lane": getattr(status, "pit_lane", None),
            "box": getattr(status, "pit_box", None),
            "limiter": getattr(status, "pit_limiter", None),
            "mode": getattr(status, "pit_mode", None)}

#: The timer quantum this loop wants, in milliseconds (G56): `winmm.timeBeginPeriod`. A Windows
#: `Event.wait`/`sleep` is rounded up to the system timer's granularity, 15.6 ms by default, so a loop
#: that asks every 1 ms is really asking 64 times a second — and the rig measured **56** asks/s
#: (`test_frame_cost.py:230`), i.e. an effective period of 17.8 ms: 15.6 ms of timer plus ~2.2 ms
#: of ask. A game publishing at 60 Hz is published faster than that loop can ask, so frames can be
#: missed with nothing said. `timeBeginPeriod(1)` makes the quantum 1 ms for as long as the recorder
#: runs and is released afterwards; with it the 4 ms back-off below is 4 ms and the loop asks ~250
#: times a second. Raising the resolution is the game's own habit and costs this process nothing at
#: 37–60 asks a second; the *poll* is what the rig's 14.9 %-while-paused number was.
TIMER_PERIOD_MS = 1
#: How many asks a second the loop insists on per frame of the source, so one missed wake cannot cost
#: a row. Below this the loop says so (`state()["poll"]["shortfall"]`, and the session's warnings at
#: its close) instead of quietly losing frames.
POLL_ASK_MARGIN = 1.5

#: The four fields a session's identity is made of (G8c). `game`, `track` and `car` name the folder
#: (`core.contract.session_folder_name`) and `layout` is the fourth element of the recorder's own
#: identity key (`_key`), so a session opened before all four are known is a session that will be
#: closed and reopened the moment the last one arrives — which is exactly what the rig got on
#: 2026-11-30: an empty SimHub folder (435-byte raw stream, no laps) beside the real one, 4 s later,
#: after the bridge's `TrackConfig` had caught up. The page's live line names the field that is
#: still missing (`state()["identity_missing"]`), so a driver whose game never sends one sees why
#: nothing is being written instead of finding an empty session on History.
IDENTITY_FIELDS: tuple[str, ...] = ("game", "track", "layout", "car")

#: **Fewer rows than this, with no lap at all, is not a drive** (v0.3.35, the rig's §5).
#:
#: `2026-12-09_1051_…` was opened when the session's identity changed a moment after it opened and was
#: closed with **1 row and 0 laps** — and History listed it as a drive. The person's rule: *"A one-row
#: session should not become a drive."* The app asks its source at least four times a second when it has
#: nothing to give (`POLL_IDLE_S` is 250 ms), so five rows is under 100 ms of a live source: no car
#: covers the 20 m a stint needs, and a folder that ended before its first lap began has nothing to show.
MIN_DRIVE_ROWS = 5

#: **How the close deletes a folder it judged empty** (rig 2026-12-17). On Windows a file another
#: process holds open cannot be deleted: the rig's delete removed `channels.json` and `laps/` and stopped
#: at `session.json`, and the folder stayed in History as a drive (`2026-12-17_0559_…model3`, one SimHub
#: row from the loading screen). A reader holds `session.json` for the moment it takes to read it, so
#: the delete is tried again `EMPTY_DELETE_TRIES` times, `EMPTY_DELETE_WAIT_S` apart (about 1.75 s in
#: all, on the closer thread). A folder still there after that is marked `ingest.lifecycle.DISCARD`, the
#: live page says so, and the next start deletes it (`ingest.lifecycle.remove_discarded`).
EMPTY_DELETE_TRIES = 8
EMPTY_DELETE_WAIT_S = 0.25


def _remove_empty_folder(root: Path, *, tries: int | None = None,
                         wait_s: float | None = None) -> str | None:
    """Delete a folder the close judged empty. `None` when it is gone; otherwise what happened."""
    import shutil

    from ingest.lifecycle import DISCARD

    tries = EMPTY_DELETE_TRIES if tries is None else max(1, int(tries))
    wait_s = EMPTY_DELETE_WAIT_S if wait_s is None else max(0.0, float(wait_s))
    last: OSError | None = None
    for attempt in range(tries):
        if attempt:
            time.sleep(wait_s)
        try:
            shutil.rmtree(root)
            return None
        except FileNotFoundError:
            if not Path(root).exists():
                return None
        except OSError as exc:
            last = exc
    if not Path(root).exists():
        return None
    why = f"{type(last).__name__}: {last}" if last is not None else "still there"
    try:
        (Path(root) / DISCARD).write_text(why + "\n", encoding="utf-8")
    except OSError as exc:
        return (f"{Path(root).name} could not be deleted after {tries} tries ({why}), and the mark "
                f"for the next start could not be written either ({type(exc).__name__}: {exc}): "
                f"delete it by hand")
    return (f"{Path(root).name} could not be deleted after {tries} tries ({why}): "
            f"the next start deletes it")

#: **What re-arms a session the driver ended from the page** (v0.3.30, rig 2026-12-06 20:13).
#:
#: The rig's report: three minutes after `POST /api/session/end` closed the PB drive, with AMS2 still
#: open and *paused*, the **SimHub window opened `2026-12-06_1913…` and recorded** — the native window
#: did not. `_detach_current` sets `self._key = None`, so the next frame that carries a known identity
#: is a frame with no recorder and no key, i.e. a new session, and the SimHub bridge kept publishing
#: while the game was paused. The native window was saved by its own pause flag (`_consume` drops every
#: paused frame), which is exactly the difference between the two windows: the pause is a *source*
#: fact, and the driver's "end this session" is not. A bridge build that does not carry `paused`
#: (v0.1.28, and every build before contract 1.5 — see `ingest/simhub.py`) sends no such flag at all,
#: and a frozen game still publishes a frame whenever any one value moves by one digit.
#:
#: So the service latches the end itself, and re-arms on **the car's own motion or a new identity**:
#:
#:   * the identity moved — a different game, track, layout or car is a different session, and the
#:     frame that says so opens a folder at once (`_stopped_rearm` "identity");
#:   * the game's own lap counter moved — a lap line cannot be crossed by a car that is not moving, so
#:     a new lap means the next stint has begun (`"lap"`);
#:   * the car travelled `REOPEN_MOVE_M` from where it stood at the end, **and** the speed channel on
#:     that frame is at least `REOPEN_SPEED_KMH` (`"moved"`).
#:
#: The distance is the load-bearing one, and it is why the predicate is a distance and not a speed: the
#: 2026-11-29 11:34 drive on this tree carries a 16.5 s hole in which the car moved 2 m while the speed
#: channel still said 67 km/h — *a frozen frame republishes the speed it had*
#: (`tests/test_g56_diagnostics.py::attribute`, "a pause with its speed latched"). A paused game
#: therefore **cannot** satisfy the distance test, whatever its speed channel says, because the number
#: it republishes is the number the anchor already holds. The speed test is there for the other way a
#: distance jumps without travel: a reset, a teleport to the pit box or a restart puts the car hundreds
#: of metres away with the speed at zero, and that is not "the car moved again". `20 m` is about half a
#: second of a pit-lane exit and far above the centimetres a paused SimHub frame drifts by; the cost of
#: it is that the first ~20 m of the new stint are not recorded, which is the price of never writing a
#: folder the driver did not ask for.
#:
#: The case chosen **not** to reopen on, deliberately: an ended session whose car is at rest in the pit
#: box for ever — a new stint on the same car, track and layout that begins with no movement and no
#: lap change writes no folder until the car rolls. The other one is a source with no `lap_dist_m`:
#: with no distance there is nothing a pause cannot also fake, so such a source re-arms on a new
#: identity or a new lap only, and `state()["ended"]` says so.
REOPEN_MOVE_M = 20.0
REOPEN_SPEED_KMH = 10.0

#: **How long the game's process has to be gone before the window ends** (v0.3.31).
#:
#: The rig, 2026-12-07: *"the SimHub window keeps recording after AMS2 is closed"* — the native window
#: ended by itself (its shared-memory section went with the game) and the driver ended the SimHub one
#: by hand, twenty minutes later. A socket cannot see a process, so the SimHub adapter asks the
#: operating system (`ingest/simhub.py::game_present`) and this is the patience: the answer must be
#: **absent for ten seconds**, sampled at most every two (`GAME_PROBE_S`), before a session is closed.
#:
#: Why a duration and not one answer: a process table is read while the machine is busy, and the game
#: is routinely restarted during a session (a crash, a track reload), which is a new identity and a new
#: folder anyway — a single reading that says "gone" while the game is coming back would split one
#: stint into two folders for nothing. Ten seconds of absence is longer than any restart and shorter
#: than a driver's patience with a page that says "recording" while the game is closed.
#:
#: **The cost, stated:** a real exit is noticed up to `GAME_GONE_S + GAME_PROBE_S` = 12 s late, and the
#: window then *holds* (it does not reopen) until the car moves `REOPEN_MOVE_M` or the session
#: identity changes — so a game that is restarted onto the same track, layout and car starts recording
#: again when the car rolls, not when the game boots. The predicate never fires for a paused game: a
#: pause is a *state* of a process that is still there, which is exactly the line the rig's two windows
#: drew between them.
GAME_GONE_S = 10.0

#: What the page prints when the game's process has been gone past `GAME_GONE_S` and the source still
#: calls itself connected (v0.3.32, the rig's §6e). A sentence, because "not connected" beside a game
#: name is the confusing half of the rig's report: the bridge was alive, the game was not. Plain
#: words, and the same sentence the page uses when a native section has gone quiet and the process
#: table says the game is not there.
GAME_GONE_SENTENCE = "the game is not running"


#: The Windows timer resolution, asked for once per `RecorderService` and released on the way out.
#: `timeBeginPeriod`/`timeEndPeriod` are `winmm.dll`'s (MMSYSTEM.H): `UINT timeBeginPeriod(UINT)`,
#: returning `TIMERR_NOERROR` (0) or `TIMERR_NOCANDO` (97). Both are declared here like every other
#: Win32 call in this tree: a `UINT` left to ctypes' default is a `c_int`, which is right by
#: accident, and being right by accident is how the priority class was lost in v0.3.25.
TIMERR_NOERROR = 0


def raise_timer_resolution(period_ms: int = TIMER_PERIOD_MS) -> dict[str, Any]:
    """Ask Windows for a 1 ms timer, and say whether it was granted (G56, rig 2026-12-05).

    On every other platform this is a no-op that reports the plain truth ("nothing to ask"), because
    `Event.wait(0.001)` there is a `clock_nanosleep` and there is no quantisation to buy down.

    The result travels in `state()["poll"]`, so the rig's log can say which quantum the loop was
    really running on instead of assuming 1 ms. A refusal is not fatal: the loop still asks, just at
    whatever the system timer gives (15.6 ms → 64 asks/s), and `poll_report` then says whether that
    was enough for the source's rate.
    """
    report: dict[str, Any] = {"requested_ms": int(period_ms), "method": "none", "granted": False,
                              "error": None}
    if os.name != "nt":                              # pragma: no cover - covered by the report below
        report["method"] = "none-needed"
        return report
    try:                                             # pragma: no cover - Windows only
        import ctypes

        winmm = ctypes.WinDLL("winmm", use_last_error=True)  # type: ignore[attr-defined]
        winmm.timeBeginPeriod.argtypes = [ctypes.c_uint32]
        winmm.timeBeginPeriod.restype = ctypes.c_uint32
        winmm.timeEndPeriod.argtypes = [ctypes.c_uint32]
        winmm.timeEndPeriod.restype = ctypes.c_uint32
        code = int(winmm.timeBeginPeriod(int(period_ms)))
    except (OSError, AttributeError) as exc:          # pragma: no cover - Windows only
        report["error"] = f"{type(exc).__name__}: {exc}"
        return report
    report["method"] = "winmm"
    report["granted"] = code == TIMERR_NOERROR
    report["error"] = None if report["granted"] else f"timeBeginPeriod returned {code}"
    return report


def release_timer_resolution(report: dict[str, Any] | None) -> None:
    """Give the timer resolution back. Idempotent, never raises, and a no-op off Windows."""
    if not report or report.get("method") != "winmm" or not report.get("granted"):
        return
    if os.name != "nt":                              # pragma: no cover - defensive
        return
    try:                                             # pragma: no cover - Windows only
        import ctypes

        winmm = ctypes.WinDLL("winmm", use_last_error=True)  # type: ignore[attr-defined]
        winmm.timeEndPeriod.argtypes = [ctypes.c_uint32]
        winmm.timeEndPeriod.restype = ctypes.c_uint32
        winmm.timeEndPeriod(int(report.get("requested_ms") or TIMER_PERIOD_MS))
    except (OSError, AttributeError):                 # pragma: no cover - nothing left to do
        pass


def timer_granularity_s(tries: int = 8, sleeper: Callable[[float], None] = time.sleep,
                        clock: Callable[[], float] = time.perf_counter) -> float:
    """How long the shortest wait this process can ask for really takes, in seconds.

    The rig's number, reproduced: `Event.wait(0.001)` on Windows without `timeBeginPeriod` takes
    15.6 ms, and a loop built on it asks 64 times a second — 56, measured, once the ask's own work is
    added. Measuring it instead of assuming it is the whole point: the same code then asks at ~250/s
    on a machine whose quantum is 1 ms and says so when it cannot.

    The *minimum* of `tries` waits is taken, because every error this can make is an over-estimate (a
    scheduler hiccup lengthens a wait; nothing shortens one).

    `sleeper`/`clock` are injectable for the tests: `tests/test_g56_poll.py` drives this with a fake
    15.6 ms quantum so the rule is checked on Linux too.
    """
    wait_s = 0.0005
    best = float("inf")
    for _ in range(max(1, int(tries))):
        started = clock()
        sleeper(wait_s)
        best = min(best, clock() - started)
    return max(best, 1e-6)


def asked_per_second(period_s: float, quantum_s: float) -> float:
    """What a sleep-driven ask loop really achieves: one ask per whichever is longer.

    The loop cannot ask more often than its own period, and it cannot ask more often than the timer's
    quantum, so the rate is `1 / max(period, quantum)`. At a 15.6 ms quantum this is 64 a second
    whatever the period is — which is why the quantum, not the period, is what the poll fix buys down.
    """
    return 1.0 / max(float(period_s), float(quantum_s), 1e-6)


#: How long a **paused** game must name another track before the open session is closed for it. While
#: the car drives, the first frame that names another track ends the session; a paused frame used to
#: be dropped before that question was asked, so the old drive stayed open until the car moved on the
#: new track. A source fills its names one by one while a track loads, so one reading is not enough.
TRACK_CHANGE_S = 3.0

#: What the page says between the two.
TRACK_CLOSED_SENTENCE = ("the track changed: the last session is closed, and a new one starts when the "
                         "car drives")

#: How long the page says that a new session started because the track or the car changed.
CHANGED_NOTICE_S = 120.0


def changed_sentence(before: tuple | None, after: tuple) -> str:
    """"track changed: a new session started", from two session keys; "" when neither changed."""
    if not before or before == after:
        return ""
    what = " and ".join(name for name, moved in (("track", before[:3] != after[:3]),
                                                 ("car", before[3:] != after[3:])) if moved)
    return f"{what} changed: a new session started"


def identity_missing(status) -> list[str]:
    """Which parts of the session's identity the source has not named yet (G8c).

    Empty text is a missing value here, exactly as it is on disk (§3): `""` and `None` are the two
    ways a source says "I do not know", and neither may become the `unknown-track` /
    `unknown-layout` fallbacks `_open` would otherwise write.
    """
    missing: list[str] = []
    for name in IDENTITY_FIELDS:
        value = getattr(status, name, None)
        if value is None or not str(value).strip():
            missing.append(name)
    return missing


def _holding_message(missing: list[str]) -> str | None:
    """The live line while frames are held for an identity (G8c), or `None` when nothing is held."""
    if not missing:
        return None
    if len(missing) == 1:
        what = missing[0]
    else:
        what = ", ".join(missing[:-1]) + " or " + missing[-1]
    return (f"the game has not named the {what} yet: no session is opened and nothing is written "
            f"until it does (a session opened before its identity is known becomes the empty "
            f"folder on History)")



class RecorderService(threading.Thread):
    def __init__(self, adapter: SourceAdapter, base_dir: Path, cfg: AdapterConfig | None = None) -> None:
        super().__init__(daemon=True, name="sim-coach-recorder")
        self.adapter = adapter
        self.base_dir = Path(base_dir)
        self.cfg = cfg or AdapterConfig()
        self._stop_event = threading.Event()  # never `_stop`: that shadows Thread._stop()
        self._lock = threading.Lock()
        self._recorder: Recorder | None = None
        self._key: tuple | None = None
        self._last_folder: str | None = None
        #: The session the driver ended from the page, and where the car stood when it ended
        #: (`end_session` -> `_arm_stopped`). `None` means "no ended session is being held back", and
        #: that is the state of every service that has never had the button pressed. See
        #: `REOPEN_MOVE_M` for why the end is latched here and not in the source: the rig's SimHub
        #: window reopened a folder three minutes after the end, and a folder the driver did not ask
        #: for is a session on History and a lap in the next personal best (`_stopped_rearm`).
        self._stopped: dict[str, Any] | None = None
        #: When the game's process was first seen absent (`_game_has_gone`). `None` while it is there
        #: or while the source cannot say, so the clock restarts from the next absence.
        self._game_gone_since: float | None = None
        #: Folders this process opened, oldest first. Rig fix L6: the main page shows the drive(s) of
        #: the current run, and what "the current run" means is a fact only this process has — a
        #: folder's mtime cannot tell an old drive from one recorded now.
        self._run_sessions: list[str] = []
        self._frames_written = 0
        self._error: str | None = None
        self._idle_polls = 0
        #: G8c: the identity fields a source has not named yet while frames are arriving. Empty
        #: means "not holding anything back". Set and cleared by the frame thread under `_lock`.
        self._identity_hold: list[str] = []
        #: the identity of the session before the open one, and what the page says when it was another
        #: track or car: `(the sentence, when the new session opened)`
        self._previous_key: tuple | None = None
        self._changed: tuple[str, float] = ("", 0.0)
        #: another track named while the game is paused: `((game, track, layout), since when)`
        self._other_track: tuple[tuple, float] | None = None
        self._closed_for_track = False
        self._live = LiveTracker()
        # §16 N2, folded across the frames the paused gate throws away: `_ev_writes` counts writer
        # updates since the last row that reached the file, `_ev_paused` how many of the frames in
        # between were read and dropped on purpose. `_ev_chain` is False until a row exists to
        # measure against, so the first row of a session carries an empty delta, not a zero.
        self._ev_writes = 0
        self._ev_paused = 0
        self._ev_chain = False
        #: G56, the poll rate (rig 2026-12-05). `_timer` is what `timeBeginPeriod` said; `_quantum_s`
        #: is how long the shortest wait really takes here, measured once at start; `_asks_per_s` is
        #: what the loop achieved over the last window, and `_shortfall_said` keeps the warning in
        #: `session.json` to one line per drive.
        self._timer: dict[str, Any] = {"requested_ms": TIMER_PERIOD_MS, "method": "none",
                                       "granted": False, "error": None}
        self._quantum_s = 0.0
        self._ask_window_start = 0.0
        self._ask_window_count = 0
        #: LOCAL FIX L81 (rig 2026-12-11): every ask since start, never reset — read by the opt-in
        #: per-thread CPU log so it can say what one ask costs. One add an ask.
        self.asks_total = 0
        #: LOCAL FIX L81/L82: True = every wait is the stop event's own `Event.wait` (the loop as it
        #: was before L74, and again since L82); False = the short waits are `time.sleep` (L74). Only
        #: the opt-in A/B of the CPU log (`SIMCOACH_WAIT_AB`) ever changes it.
        self.wait_on_event = True
        self._asks_per_s = 0.0
        self._period_s = POLL_RECORDING_S
        self._shortfall_said = False
        #: The shortfall as *measured*, not as recomputed at the close (rig 2026-12-05):
        #: `_note_poll_shortfall` used to call `poll_report()` there, where `self._recorder` is already
        #: None and `self._period_s` is whatever the loop did last — so a drive that ended while the
        #: game was paused wrote "4 asks a second" into its own `warnings`. The latch below is set by
        #: `_count_ask` only while a session is open, and keeps the worst numbers seen.
        self._shortfall_seen = False
        self._shortfall_worst: tuple[float, float] | None = None
        #: Closes taken off the frame thread (see `_close_current_soon`). `stop()` and `end_session()`
        #: wait for them, so "after stop() every folder is complete" still holds.
        self._closer_lock = threading.Lock()
        self._closers: list[threading.Thread] = []

    # -- lifecycle ---------------------------------------------------------------------
    def run(self) -> None:
        # G56 (rig 2026-12-05): a Windows `Event.wait` is rounded up to the system timer's quantum,
        # 15.6 ms by default, and the rig measured 56 asks a second against a 60 Hz game. Ask for a
        # 1 ms timer for as long as this loop lives, measure what it really got, and give it back on
        # the way out — including the way out where the source failed to open.
        self._timer = raise_timer_resolution()
        # Only Windows quantises a wait. Measuring it is eight short sleeps there and nothing here,
        # and doing it only there keeps the first ask of a Linux source at the 1 ms it always was.
        self._quantum_s = timer_granularity_s() if os.name == "nt" else 0.0
        try:
            self._run()
        finally:
            release_timer_resolution(self._timer)

    def _run(self) -> None:
        try:
            self.adapter.open(self.cfg)
        except Exception as exc:  # a broken source must be visible, not a dead thread
            self._error = f"open: {type(exc).__name__}: {exc}"
            self.adapter = _DeadAdapter(str(exc))
            return
        quiet_polls = 0
        self._ask_window_start = time.perf_counter()
        # rig 2026-12-05: the loop asks **once** before it may honour a stop. A service that was
        # started and stopped at once recorded nothing at all — on Windows the thread had not been
        # scheduled when the stop arrived, and `tests/test_v01.py`'s foreign drive was lost to it.
        first = True
        while first or not self._stop_event.is_set():
            first = False
            recording = self._recorder is not None
            try:
                frames = self.adapter.read()
                self._count_ask(time.perf_counter())
            except Exception as exc:  # never let the loop die on a source hiccup
                self._error = f"{type(exc).__name__}: {exc}"
                frames = []
            evidence = drain_evidence(self.adapter)
            for index, frame in enumerate(frames):
                self._consume(frame, evidence[index] if index < len(evidence) else None)
            paused = bool(self.adapter.status().paused) or self._paused_after_release()
            self._live.poll(time.perf_counter(), paused)
            if paused:
                self._close_for_another_track(time.perf_counter())
            self._reap_idle(frames)
            # G56: an empty ask three times running means this source is slower than this loop (the
            # game publishes at 37–60 Hz against a 1 ms poll), so wait longer — a frame puts it back
            # on the 1 ms floor, which is why a fast source is polled exactly as it was before.
            quiet_polls = 0 if frames else quiet_polls + 1
            # while the game is **not paused** the rows are wanted whether or not a folder is open
            # at this instant — a session boundary must not drop the loop to `POLL_IDLE_S` and lose
            # the ten frames one such ask covers at 42.7 Hz. While it is paused nothing is written
            # either way, so the rig's 250 ms paused arm is what it always was.
            self._period_s = self._poll_period(recording, quiet_polls,
                                               wanted=bool(frames) and not paused)
            # LOCAL FIX L82 (rig 2026-12-12): the wait is the stop event's again. L74 made the short
            # waits `time.sleep`, cheaper a wait offline; on track it was the opposite. The drive of
            # 2026-12-11 23:33, the two waits alternated every 30 s (L81), 31 and 30 half-minutes:
            # `Event.wait` asked 64 times a second (native and SimHub), `time.sleep` 277 / 299; the
            # recorder thread used 3.7 / 4.9 % of a core against 6.9 / 8.5 %; the native window missed
            # 34 game updates in 30,554 rows (1.11 per 1,000) against 61 in 29,782 (2.05). In these
            # windows `Event.wait(0.001)` returns after about 15.6 ms (64 a second), `time.sleep`
            # after about 3.6 ms — more asks, each costing CPU, and no update caught that the slower
            # loop lost. `time.sleep` stays only for the measuring A/B.
            if self._period_s <= POLL_RECORDING_MAX_S and not self.wait_on_event:
                time.sleep(self._period_s)
            else:
                self._stop_event.wait(self._period_s)
        self._drain_last_frame()      # the rows the game published during the final wait
        self._close_current()
        self._wait_for_closers()

    def _poll_period(self, recording: bool, quiet_polls: int, *, wanted: bool = False) -> float:
        """How long the frame loop sleeps before asking the source again (G56).

        Not a free-running constant any more: while a drive is being recorded, the loop asks at 1 ms
        only as long as asking is bringing frames. See `POLL_RECORDING_MAX_S` for the rig's numbers
        (14.9 % of a core while paused, where no row is written, so the cost is the asking).

        **The period is only half of it** (rig 2026-12-05): a wait shorter than the system timer's
        quantum costs the quantum, so a 15.6 ms machine turns this 4 ms back-off into a 15.6 ms ask
        and the loop asks 64 times a second — **56**, measured, once the ask's own work is counted.
        That is why `run()` raises the resolution before the first ask, and why `poll_report()`
        compares the *achieved* rate with the source's rate instead of trusting the number returned
        here: what this function returns is what the loop asks for, and a quantum it cannot reach is
        the machine's answer, not this loop's.
        """
        # `wanted` is one half of the rule (rig 2026-12-05): a source that is publishing frames while
        # the game is *not paused* is a car being driven, and a car being driven must be asked at the
        # fast cadence whether or not a folder happens to be open at that instant — the frames a
        # boundary costs are the same frames. `POLL_IDLE_S` is for a source with nothing to give: a
        # paused game (the rig's 14.9 %-of-a-core arm, where no row is written either way) or a game
        # that has closed.
        if not (recording or wanted):
            return POLL_IDLE_S
        return POLL_RECORDING_MAX_S if quiet_polls >= POLL_QUIET_POLLS else POLL_RECORDING_S

    def _count_ask(self, now: float) -> None:
        """The achieved ask rate, over windows of about two seconds. Two attribute writes an ask.

        The window's close is also where a **shortfall is latched** (rig 2026-12-05): a shortfall
        means "rows may be lost", so it may only be raised by a window in which rows were being
        written. The worst window is kept, not the last one, because the drive's `warnings` must carry
        the rate that actually cost rows rather than whatever the loop happened to be doing at the
        close. One division per two seconds, on the frame thread.
        """
        self._ask_window_count += 1
        self.asks_total += 1
        span = now - self._ask_window_start
        if span >= 2.0:
            self._asks_per_s = self._ask_window_count / span
            self._ask_window_start = now
            self._ask_window_count = 0
            if self._recorder is not None:
                hz = self.source_hz()
                asks = self._asks_per_s
                if hz and asks and asks / hz < POLL_ASK_MARGIN:
                    self._shortfall_seen = True
                    worst = self._shortfall_worst
                    if worst is None or asks / hz < worst[0] / worst[1]:
                        self._shortfall_worst = (asks, hz)      # the lowest margin of the drive

    def source_hz(self) -> float:
        """The rate the source says it publishes at, or 60 Hz when it does not say (`poll_report`)."""
        try:
            hz = float(self.adapter.status().sample_hz_measured or 0.0)
        except Exception:                             # pragma: no cover - a stub status
            hz = 0.0
        return hz if hz >= 10.0 else 60.0

    def poll_report(self) -> dict[str, Any]:
        """What the ask loop really achieved, against what the source really publishes (G56).

        The rig's question — *"56 asks a second … below the game's 60 Hz, so frames can be missed"* —
        has one honest answer per drive, and this is it: the quantum the timer was granted, the period
        the loop chose, the asks it actually made, the source's own rate, the ratio, and whether the
        ratio is under `POLL_ASK_MARGIN` (in which case the loop says it cannot keep up instead of
        losing frames quietly). It is in `state()["poll"]` for the live page and in the session's
        `warnings` at the close when it fell short.
        """
        hz = self.source_hz()
        asks = self._asks_per_s
        achievable = asked_per_second(self._period_s, self._quantum_s)
        rate = asks or achievable
        margin = rate / hz if hz else 0.0
        recording = self._recorder is not None
        return {"quantum_ms": round(self._quantum_s * 1000.0, 2) if self._quantum_s else None,
                "period_ms": round(self._period_s * 1000.0, 2),
                "asks_per_s": round(rate, 1),
                "achievable_per_s": round(achievable, 1),
                "source_hz": round(hz, 1),
                "margin": round(margin, 2),
                # **A shortfall means "rows may be lost", and nothing else** (rig 2026-12-05). The
                # rig's paused arm read `period 250 ms, 4 asks/s, margin 0.07, shortfall: true` — true,
                # and meaningless: `POLL_IDLE_S` is what the loop does when nothing is being recorded,
                # so there was nothing to keep up with. It is raised only while a session is open, and
                # the paused period is the CPU saving G56 bought, not a fault.
                "recording": recording,
                "shortfall": bool(recording and rate and margin < POLL_ASK_MARGIN),
                "latched": self._shortfall_seen,
                "timer": dict(self._timer)}

    def stop(self) -> None:
        """Stop the loop and leave every folder it closed complete. Joins the frame thread and then
        the close threads (a close is off the frame path, and "after stop() the folder is
        finished" is the contract the tests and `end_session()` are written against)."""
        self._stop_event.set()
        if self.is_alive():
            self.join(timeout=5.0)
        self._wait_for_closers()

    def end_session(self, *, timeout_s: float = 15.0) -> dict[str, Any]:
        """Close the current session now, exactly as any other close does (A16).

        Same path as `stop()` and the game-changed branch: `Recorder.close()` writes the partial
        lap, the final `session.json`, `recorder_stats`, and removes `session.inprogress` last. The
        folder is finished when this returns, and **nothing opens another one until the car moves
        `REOPEN_MOVE_M` from where it stood or the session identity changes** (see `REOPEN_MOVE_M`): the
        rig's SimHub window opened `2026-12-06_1913…` three minutes after this call, with the game
        paused, because a frame with a known identity and no recorder used to be a new session.

        The lock is taken with a timeout because the frame thread holds it for the whole of
        `_consume`: if the writer thread died mid-batch, `_Pending.put` never returns and the frame
        thread never yields. A button that hangs the server for two minutes is worse than an answer
        that says the recorder is stuck; `recover.bat` is the repair for that folder.
        """
        if not self._lock.acquire(timeout=timeout_s):
            return {"ok": False, "ended": False, "session_id": self._last_folder,
                    "error": "recorder-busy: the frame thread has not yielded; close the app and "
                             "run recover.bat on the folder"}
        try:
            # ...where the car stood *now*, before the close: `_detach_current` resets `self._live`
            # and drops `self._key`, and after that the anchor cannot be taken any more.
            self._arm_stopped()
            result = self._close_current_locked()
            if not result.get("ended"):
                # nothing was open: there is no session to keep ended, and the page's answer said so
                self._stopped = None
        finally:
            self._lock.release()
        # ...and any close a frame boundary handed to the closer thread (`_close_current_soon`), so
        # the button's answer describes folders that are finished, not folders that are finishing.
        self._wait_for_closers(timeout_s)
        return result

    # -- the ended session (v0.3.30) ---------------------------------------------------
    def _arm_stopped(self) -> None:
        """Remember the session the driver ended and where the car stood. Call with `_lock` held.

        Nothing is armed when no session is open: "end" of nothing is not a session to hold back
        (`end_session` clears the latch again on that answer, because `_arm_stopped` runs before the
        close and the close is what says whether anything was there).

        The anchor is the **recorded** car — `self._live` holds the values of the last frame that
        reached the recorder — and not the live page's: a paused or refused frame never became a row,
        so the row's own distance is the one the file ends on and the one the next server of rows has
        to move away from. `lap` is the game's own counter as the source last reported it
        (`SourceStatus.lap`, set by `ingest/ams2/native.py` and `ingest/simhub.py`).
        """
        if self._recorder is None:
            return
        try:
            status = self.adapter.status()
            lap = status.lap
        except Exception:                              # pragma: no cover - a stub adapter
            lap = None
        self._stopped = {
            "session_id": self._recorder.folder.name,
            "key": self._key,
            "lap": lap,
            "lap_dist_m": self._live.lap_dist_m,
            "speed_kmh": self._live.speed_kmh,
            "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            #: frames that arrived after the end and opened nothing — the number that says the latch
            #: is working, on the page and in `tests/test_g20_recording_stream.py`
            "held": 0,
        }

    def _stopped_rearm(self, key: tuple, frame: Frame, status) -> str | None:
        """Why this frame re-arms the ended session, or `None` to keep it ended. See `REOPEN_MOVE_M`."""
        stopped = self._stopped
        if stopped is None:
            return "nothing was ended"
        if key != stopped.get("key"):
            return "identity"
        lap = status.lap if status.lap is not None else frame.lap
        anchor_lap = stopped.get("lap")
        if lap is not None and anchor_lap is not None and int(lap) != int(anchor_lap):
            return f"lap {int(anchor_lap)} → {int(lap)}"
        anchor = stopped.get("lap_dist_m")
        distance = frame.values.get("lap_dist_m")
        if distance is None or anchor is None:
            # no distance channel: a paused game is indistinguishable from a moving one here, so only
            # the lap counter and the identity may re-arm (see `REOPEN_MOVE_M`)
            return None
        moved = float(distance) - float(anchor)
        if abs(moved) < REOPEN_MOVE_M:
            return None
        speed = frame.values.get("speed_kmh")
        if speed is not None and float(speed) < REOPEN_SPEED_KMH:
            # a jump with the car standing still: a reset, a restart or a teleport to the pit box —
            # not travel, so it does not re-arm. It does **move the anchor**: the car really is where
            # the game now says it is, and the 20 m that re-arms the next stint must be 20 m driven
            # from *there*, not 20 m past a position the car has left behind. Without this a reset to
            # the pit box would keep the latch down for half a lap of the new stint.
            stopped["lap_dist_m"] = float(distance)
            stopped["lap"] = lap if lap is not None else stopped.get("lap")
            stopped["speed_kmh"] = None if speed is None else float(speed)
            stopped["resets"] = int(stopped.get("resets") or 0) + 1
            return None
        return f"moved {moved:.0f} m"

    def _stopped_message(self) -> str | None:
        """The one line the live page shows while an ended session is held back (or None)."""
        stopped = self._stopped
        if stopped is None:
            return None
        why = stopped.get("why") or f"the session was ended from the page at {stopped['at']}"
        if stopped.get("lap_dist_m") is None:
            return (f"{why}: nothing is recorded until the session changes (a new track, layout, car "
                    f"or game) — this source carries no lap distance, so the car moving again cannot "
                    f"be seen ({stopped['held']} frame(s) held so far)")
        where = f"{stopped['lap_dist_m']:.0f} m"
        if stopped.get("lap") is not None:
            where = f"lap {stopped['lap']}, {where}"
        return (f"{why} ({where}): nothing is recorded until the car moves {REOPEN_MOVE_M:.0f} m "
                f"from there or the session changes ({stopped['held']} frame(s) held so far)")

    def _close_for_another_track(self, now: float) -> None:
        """Close the open session once a paused game has named another track for `TRACK_CHANGE_S`.

        Only the track (game, track and layout). Another **car** still ends the session, on the first
        frame the car drives: a menu can show a car that is never driven.
        """
        with self._lock:
            status = self.adapter.status()
            place = (status.game, status.track, status.layout)
            # a menu that has gone quiet is still the paused game it was (`paused_when_released`)
            paused = bool(status.paused) or self._paused_after_release()
            if (self._recorder is None or self._key is None or not paused
                    or place == self._key[:3] or identity_missing(status)):
                self._other_track = None
                return
            if self._other_track is None or self._other_track[0] != place:
                self._other_track = (place, now)
                return
            if now - self._other_track[1] < TRACK_CHANGE_S:
                return
            self._other_track = None
            self._closed_for_track = True
            self._close_current_soon()

    def _paused_after_release(self) -> bool:
        """Did the source's last frame say paused, for a section it has since released?

        A source that clears `paused` when it lets go of its section (a closed section has no pause
        state) answers `paused_when_released`; the loop still treats that as a pause and not as a
        departure. An adapter without the method answers nothing: `False`.
        """
        ask = getattr(self.adapter, "paused_when_released", None)
        if not callable(ask):
            return False
        try:
            return bool(ask())
        except Exception:                  # a source that cannot answer holds nothing
            return False

    def _reap_idle(self, frames: list[Frame]) -> None:
        """Close the session when the game stops delivering frames (quit, stale section).

        ...and when the game's own **process** is gone, which is a different fact and the one the
        SimHub window could not see (v0.3.31, rig 2026-12-07: *"the SimHub window keeps recording after
        AMS2 is closed"*). It is asked first because it is the only rule here that may fire **while
        frames are still arriving**: the bridge keeps publishing a frozen car after the game has
        exited, so `frames` is never empty and the dropout rule below never runs.
        """
        status = self.adapter.status()
        #: **Ask even when nothing is being recorded** (v0.3.32, the rig's §6e). The rig's SimHub
        #: window had been ended from the page, so `self._recorder` was None from 01:57:10Z; the clock
        #: below therefore never started, and `/api/live/state` went on saying `connected: true, game
        #: AMS2` for **1 min 56 s** after AMS2 had exited — what finally moved was the bridge's 1.5 s
        #: datagram dropout, which is the socket and not the game. The question is about the *game*,
        #: so it is asked whether or not a session is open; `state()` reads the same clock without
        #: advancing it (`_game_gone_holding`).
        gone = self._game_has_gone()
        if gone and self._recorder is not None:
            self._end_because_the_game_is_gone()
            return
        if frames:
            self._idle_polls = 0
            return
        if self._recorder is None:
            # G8c: nothing is arriving, so nothing is being held back any more: the live line goes
            # back to what the source itself says (a game that quit must not leave "no session is
            # opened until it names the layout" on the page for ever).
            self._identity_hold = []
            return
        if status.connected:
            return
        if status.paused:
            #: **a paused game is there** (v0.3.35, the rig's §8). Its section stops advancing in a
            #: menu — AMS2 writes nothing while the game sits in one — so `connected` goes false and
            #: this rule closed the session after five quiet polls. The page then asked for an end
            #: and got `"ended": false`, which was true and useless: the window had stopped recording
            #: on its own, mid-stint, for a game that was still running. The **gone** rule above is
            #: what may end a paused session, and it asks the process table, which is the only thing
            #: that can tell a menu from a dead game.
            return
        if self._paused_after_release():
            #: A source that releases its section on silence clears `paused` (a closed section has no
            #: pause state — `ingest.ams2.native.AMS2Adapter._release`) and answers
            #: `paused_when_released` from the last frame instead. The hold is the same rule: a game
            #: paused in a menu is not a departure.
            return
        self._idle_polls += 1
        if self._idle_polls >= 5:
            self._close_current()
            self._idle_polls = 0

    def _game_has_gone(self) -> bool:
        """Has the game's process been absent for `GAME_GONE_S`? A source may not be able to say.

        `game_present` is an optional adapter capability, like `drain_evidence`: the native adapter
        does not need it (its shared-memory section is the game's own presence and `connected` already
        says so), a replay and a synthetic feed have no game, and only the SimHub bridge — the one
        source that can outlive its game — answers it. Anything other than a clear `False` clears the
        clock: a source that cannot say must never end a window.
        """
        ask = getattr(self.adapter, "game_present", None)
        if ask is None:
            self._game_gone_since = None
            return False
        try:
            present = ask()
        except Exception:                  # a probe must never take the frame loop down
            present = None
        if present is not False:
            self._game_gone_since = None
            return False
        now = time.perf_counter()
        if self._game_gone_since is None:
            self._game_gone_since = now
            return False
        return (now - self._game_gone_since) >= GAME_GONE_S

    def _game_gone_holding(self) -> bool:
        """Has the game been absent longer than `GAME_GONE_S`? **Read-only**: it never starts the clock.

        `_game_has_gone` is the frame loop's question and it advances the clock; this one exists for
        `state()`, which a page reads. A page must be able to say "the game has gone" (the rig's
        2026-12-08 §6e: the SimHub window read `connected: true, game AMS2` for **1 min 56 s** after
        AMS2 had exited) without a request deciding anything, and a state read that advanced the clock
        would make the page the thing that ends a session.
        """
        if self._game_gone_since is None:
            return False
        return (time.perf_counter() - self._game_gone_since) >= GAME_GONE_S

    def _end_because_the_game_is_gone(self) -> None:
        """End the open session and hold the window, exactly as the page's "end" button does.

        The close is the ordinary one (`Recorder.close()`: the partial lap, `session.json` with
        `recorder_stats`, the marker removed last), and the latch is v0.3.30's `_stopped` — the same
        machinery the driver's own end uses, which is what stops the next frame from opening a folder
        it did not ask for. `why` is what the page prints, so a window that ended by itself says so
        instead of reading like something the driver did.
        """
        if not self._lock.acquire(timeout=5.0):
            return
        try:
            self._arm_stopped()
            if self._stopped is not None:
                try:
                    game = self.adapter.status().game or "the game"
                except Exception:          # pragma: no cover - a status that cannot be read
                    game = "the game"
                self._stopped["why"] = f"{game} is no longer running"
            self._close_current_locked()
        finally:
            self._lock.release()
        self._wait_for_closers()
        #: **the clock keeps running** (v0.3.35, the rig's §5). It used to be cleared here, "the next
        #: session has its own clock", and the page then fell back to the *ended* sentence — so the
        #: sentence the driver needs (*"the game's process is gone"*) waited for a **second** ten
        #: seconds: the rig read it at 21–23 s where the target is 12. `_game_has_gone` clears the clock
        #: the moment the source says the game is there again, which is the only thing that should.

    # -- state -------------------------------------------------------------------------
    def state(self) -> dict[str, Any]:
        with self._lock:
            status = self.adapter.status()
            # what the page shows: the fields being held *now* if a frame is waiting on them, else
            # what the source has not named yet — information either way, and only a hold while
            # frames are actually arriving and being dropped on the floor (G8c)
            missing = list(self._identity_hold) or identity_missing(status)
            #: v0.3.32 (the rig's §6e): a game whose process has been gone past `GAME_GONE_S` is not
            #: "connected", whatever the bridge still published before it was stopped. The clock is
            #: read, not advanced (`_game_gone_holding`), so opening a page cannot end anything.
            gone = self._game_gone_holding()
            connected = bool(status.connected) and not gone
            #: The process table has already said the game is absent (`_game_gone_since` is
            #: running): a frozen bridge can still call itself connected until `GAME_GONE_S`, and
            #: a native section is released before the patience ends. Either way the page must not
            #: call the game connected or paused, nor hand it a source code about a stale section.
            game_gone = gone or self._game_gone_since is not None
            #: True while the source is delivering frames, False once the process table has said
            #: the game is gone, None when the source cannot say (a SimHub window that has never
            #: heard a hello). The pages turn it into plain words.
            game_running = False if game_gone else (True if connected else None)
            return {
                "recording": self._recorder is not None,
                "session_id": self._recorder.folder.name if self._recorder else self._last_folder,
                "frames_written": self._frames_written,
                #: the lap finished last, the moment its time is known, and how many `session.json` names
                "finished": self._recorder.finished if self._recorder else None,
                "laps_written": self._recorder.laps_written if self._recorder else None,
                "connected": connected,
                "game": status.game,
                "track": status.track,
                "layout": status.layout,
                "car": status.car,
                "car_class": status.car_class,
                #: No pause claim without a connection: a released section keeps no pause state,
                #: and the page must not print "paused" beside a game that is not being read.
                "paused": bool(status.paused) and connected,
                "in_pit": bool(status.in_pit) and connected,
                "game_running": game_running,
                #: a drive is open and the game, paused, has stopped publishing: it is in a menu and
                #: the drive stays open. Said on its own, because `connected` and `paused` are false
                "quiet_menu": (self._recorder is not None and not connected and not game_gone
                               and self._paused_after_release()),
                #: the pits as the game publishes them (`ingest/ams2/shm.py`): pit lane, pit box, pit
                #: limiter and the game's own mode value. `None` is "this source cannot say", and the
                #: overlay feed turns it into a sentence instead of drawing a made-up `off`.
                "pit": pit_state(status),
                "lap": status.lap,
                "sample_hz": status.sample_hz_measured,
                #: **The game's absence outranks the ended session** (v0.3.33, the rig's B6). The rig
                #: ended a session from the page, closed AMS2, and read `connected: false` at 10.1 s
                #: with the message still *"the session was ended from the page … nothing is recorded
                #: until the car moves 20 m"* — true, and about a car that no longer exists. The
                #: ended fact stays in `ended` (below) for anything that asks it; the one line the
                #: page shows says the thing the driver needs to know first. A source that has
                #: released its section (not connected) says the game is not running as soon as the
                #: process table confirms it; a frozen bridge that still calls itself connected waits
                #: for `GAME_GONE_S`, which is when its session is let go.
                "message": (_holding_message(self._identity_hold)
                            or (GAME_GONE_SENTENCE
                                if (game_gone and (gone or not status.connected))
                                else self._stopped_message())
                            or (TRACK_CLOSED_SENTENCE if self._closed_for_track else None)
                            or status.message),
                #: "track changed: a new session started", for `CHANGED_NOTICE_S` after it did
                "changed": (self._changed[0] if self._recorder is not None and
                            time.perf_counter() - self._changed[1] < CHANGED_NOTICE_S else ""),
                "identity_missing": missing,
                "run_sessions": list(self._run_sessions),
                # v0.3.30: the session the driver ended, and why nothing is being written since —
                # `None` unless the button was pressed and nothing has re-armed it (`REOPEN_MOVE_M`)
                "ended": (None if self._stopped is None else {
                    key: self._stopped.get(key)
                    for key in ("session_id", "lap", "lap_dist_m", "speed_kmh", "at", "held",
                                "resets", "why")}),
                #: No source code about an absent game: "stale" and "dropout" describe a game that
                #: is closed, which the plain sentence says; a real app error still wins.
                "error": self._error or (None if game_gone else status.error),
                # G56: what the ask loop achieved, against what the source publishes — the rig's
                # "56 asks a second against a 60 Hz game" answered on the page and in the log
                "poll": self.poll_report(),
                "live": self._live_with_conditions(),
            }

    # -- internals ---------------------------------------------------------------------
    def _live_with_conditions(self) -> dict[str, Any]:
        """A6: the label and the names the overlay will show, derived from the live values."""
        from laps.conditions import weather_label

        live = self._live.snapshot()
        table: dict[int, str] = {}
        provenance = getattr(self.adapter, "provenance", None)
        if callable(provenance):
            codes = (provenance() or {}).get("compound_codes")
            if isinstance(codes, dict):
                table = {code: name for name, code in codes.items()}
        live["condition_label"] = weather_label(live.get("rain_density"), None)
        live["compound_name"] = table.get(live.get("compound_code"))
        recorder = self._recorder
        if recorder is not None:
            live["crossings"] = with_recorded_laps(live.get("crossings") or [], tuple(recorder.meta.laps))
        return live

    def _consume(self, frame: Frame, evidence: dict | None = None) -> None:
        status = self.adapter.status()
        now = time.perf_counter()
        if status.paused:
            self._note_dropped(evidence)
            # AMS2 keeps bumping mSequenceNumber while paused, and the data does not change:
            # writing those frames produced a frozen "lap" at the pit wall. The live clock stops here
            # too — a pause is not time on track.
            self._live.paused_frame(now)
            # G56: no row is written while paused, but this is exactly the moment the after-work may
            # run — the game is not driving the car. The recorder is told on the *writer's* next
            # `_maybe_spawn_worker`, which keeps asking while the queue is empty.
            self._report_vehicle_state(status, paused=True)
            return
        key = (status.game, status.track, status.layout, status.car)
        with self._lock:
            if self._recorder is not None and key != self._key:
                # the identity moved, so this folder is finished — but its close is the writer
                # join, the `session.json` fsync and a child process, and the car is on track. Hand
                # it to the closer thread and open the next folder on this frame; measured at 2.53 s
                # on the frame thread, 107 rows of a 42.7 Hz source.
                self._close_current_soon()
            if self._recorder is None:
                if status.paused or not status.connected:
                    return
                if self._stopped is not None:
                    # v0.3.30: the driver ended this session from the page, and a frame with a known
                    # identity is not by itself a new session (see `REOPEN_MOVE_M`). A held-back frame
                    # is counted, not written, and the live page says why (`_stopped_message`).
                    if self._stopped_rearm(key, frame, status) is None:
                        self._stopped["held"] = int(self._stopped.get("held") or 0) + 1
                        return
                    self._stopped = None
                missing = identity_missing(status)
                if missing:
                    # G8c: no folder before the identity is known. This frame is not written to a
                    # session with an `unknown-track` name that a later frame would then close
                    # again; it is held (nothing on disk), and the page says what is missing.
                    self._identity_hold = missing
                    return
                if frame.values.get("lap_dist_m") is None:
                    # ...and no folder for a frame the game does not locate on a track: a row with
                    # no distance cannot say where the car is, so it cannot open a session either.
                    return
                self._open(key, status)
            try:
                self._recorder.update_from_source(  # type: ignore[union-attr]
                    track_length_m=status.track_length_m, sample_hz=status.sample_hz_measured
                )
                # G56: the game's own pit state — never inferred from distance and speed. `None` when
                # this source cannot report one (`PIT_STATE_SOURCES`), which is not `False`.
                self._report_vehicle_state(status, paused=False)
                folded = self._take_evidence(evidence)
                crossed = self._recorder.add(frame, evidence=folded)  # type: ignore[union-attr]
                self._live.frame(now, dict(frame.values))
                if crossed:
                    self._live.crossing(now, dict(frame.values),
                                        short=bool(getattr(self._recorder, "last_lap_short", False)))
            except Exception as exc:
                self._error = f"recorder: {type(exc).__name__}: {exc}"
                self._close_current_soon()     # off the frame thread, and it can raise nothing
                return
            self._frames_written += 1

    def _report_vehicle_state(self, status, *, paused: bool) -> None:
        """Hand the recorder the game's own word on the car (G56, rig 2026-12-05).

        `in_pit` is passed only for a source that really reports one (`PIT_STATE_SOURCES`): passing
        the `SourceStatus` default of `False` for a replay or a synthetic feed would be inventing the
        one fact this whole item is about. A missing pit channel becomes `None` — "cannot say" — and
        the recorder then holds the after-work until the session ends.

        Called from the frame thread, which is the recorder's own producer thread. The two attribute
        writes behind it are the whole cost of the gate per frame; the *decision* is made on the
        writer thread, so nothing here can start a process from the frame path.
        """
        recorder = self._recorder
        if recorder is None:
            return
        in_pit = None
        try:
            source_id = str(getattr(self.adapter, "source_id", "") or "")
        except Exception:                             # pragma: no cover - a stub adapter
            source_id = ""
        if source_id in PIT_STATE_SOURCES:
            in_pit = bool(status.in_pit)
        recorder.vehicle_state(in_pit=in_pit, paused=bool(paused))

    def _open(self, key: tuple, status) -> None:
        meta = SessionMeta(
            track=status.track or "unknown-track",
            layout=status.layout or "unknown-layout",
            car=status.car or "unknown-car",
            car_class=status.car_class or "",
            date_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            game=status.game or "unknown",
            source=self.adapter.source_id,
            sample_hz=float(status.sample_hz_measured or 60.0),
            track_length_m=float(status.track_length_m or 0.0),
        )
        availability = dict(getattr(self.adapter, "channels", lambda: {})() or {})
        provenance = dict(getattr(self.adapter, "provenance", lambda: {})() or {})
        channels = {
            "game": meta.game,
            "source": meta.source,
            "sample_hz": meta.sample_hz,
            "distance_source": provenance.get("distance_source", "unknown"),
            # unknown means unknown: a channel the adapter does not claim is recorded as absent the
            # first time, then corrected from the data when the session closes (CONTRACT §3)
            "channels": {name: bool(availability.get(name, False)) for name in CHANNEL_KEYS},
            "lap_validity": provenance.get("lap_validity", "unknown"),
        }
        for extra_key, value in provenance.items():
            channels.setdefault(extra_key, value)  # never reuse `key`: it is the session identity
        # G55: the app records the **record** (one block-appended binary file per lap, no text and no
        # raw stream): `stream=False` is what makes a lap line cost 27 ms instead of 889, and what
        # makes a driven hour take 13 MB instead of 101.8. `stream=True` stays the shape a drive
        # recorded before this build has, and what `ingest.recover`/`ingest.convert` work on.
        # rig 2026-12-06: `frame_writes=False`, because the thread that calls this is the frame
        # loop. A metadata change the game reports is adopted here and **written by the writer
        # thread**; measured on the Monza drive, paced at its own 38.93 Hz, the frame thread was
        # writing `session.json` 12 times in 120 s and 1.32 s of the loop went into those writes once
        # the Windows replace ladder (`core.session._replace_with_retry`) was in play. That is a hole
        # in the drive the diagnostics can only report as "the game published and we did not read".
        self._recorder = Recorder(self.base_dir, meta, channels, stream=False, frame_writes=False)
        self._run_sessions.append(self._recorder.folder.name)
        self._live = LiveTracker()
        self._key = key
        self._changed = (changed_sentence(self._previous_key, key), time.perf_counter())
        self._closed_for_track = False
        self._stopped = None           # a folder is open again: there is nothing left to hold back
        self._identity_hold = []
        self._frames_written = 0
        self._ev_writes, self._ev_paused, self._ev_chain = 0, 0, False

    # -- §16 N2 evidence ----------------------------------------------------------------
    def _note_dropped(self, evidence: dict | None) -> None:
        """A frame that will not become a row still advances the counter chain.

        **Every writer update the pause ate, not one per returned frame** (v0.3.32). The rig's
        2026-12-08 drive read `updates_missed_split {after_pause: 74}` and `updates_missed_largest` 50,
        where v0.3.31 promised `after_pause` ≈ 0 — and the arithmetic says why. `seq_delta` is how many
        times the **game** wrote since the last read; `_ev_paused` used to be `+1` per *frame this loop
        returned*, and one read after a back-off returns **one** frame carrying fifty updates (the
        shared section holds only the newest state). So a paused stretch the loop asked slowly through
        was reported as up to 50 lost rows that were never wanted: `add()` subtracts
        `paused_frames` from the counter's advance, and the pause had been counted as 1.

        The frame a pause drops is the frame the recorder is told not to write, so the pause's own
        updates are exactly `delta` of them. `_ev_paused` now says that, the subtraction is exact, and
        `after_pause` goes back to meaning what its name says: the misses **left after** the pause's
        own writes were accounted for.
        """
        if not evidence:
            return
        delta = evidence.get("seq_delta")
        # a frame always stands for at least its own update, even when the source cannot say how many
        self._ev_paused += int(delta) if delta else 1
        if delta is not None:
            self._ev_writes += delta

    def _take_evidence(self, evidence: dict | None) -> dict | None:
        """Fold this frame with everything dropped since the last row, then start a new chain."""
        if not evidence:
            return None
        delta = evidence.get("seq_delta")
        if delta is not None:
            self._ev_writes += delta
        folded = {
            "seq": evidence.get("seq"),
            "seq_delta": self._ev_writes if self._ev_chain else None,
            "paused_frames": self._ev_paused,
            "game_state": evidence.get("game_state"),
            "game_last_lap_s": evidence.get("game_last_lap_s"),       # LOCAL FIX L66
        }
        self._ev_writes, self._ev_paused, self._ev_chain = 0, 0, True
        return folded

    def _note_poll_shortfall(self, recorder) -> None:
        """Say it in `session.json` when the loop could not ask as often as the source publishes.

        The rig's own words (2026-12-05): *"the frame loop asks only 56 times a second"*, against a
        60 Hz game. A driver cannot act on that from a page, so it belongs in the session's
        `warnings`, once per drive, before the close writes the file. `recorder_stats.updates_missed`
        is the other half of the same answer: the rows the source published that never became rows.
        """
        if not self._shortfall_seen or self._shortfall_said:
            return
        self._shortfall_said = True
        # the *worst window that was measured while rows were being written*, not whatever the loop
        # was doing at the close (rig 2026-12-05: the paused arm's 4 asks/s was written into a
        # finished drive's warnings by the old recomputation here)
        asks, hz = self._shortfall_worst or (self._asks_per_s, self.source_hz())
        quantum = self.poll_report()["quantum_ms"]
        recorder.meta.warnings.append(
            f"poll: {asks:.0f} asks a second for a {hz:.0f} Hz "
            f"source (quantum {'unknown' if quantum is None else f'{quantum:.1f}'} ms); rows the "
            f"source published and this loop never asked for are counted in "
            f"recorder_stats.updates_missed")

    def _close_current(self) -> None:
        with self._lock:
            self._close_current_locked()

    def _close_current_soon(self) -> None:
        """Finish the open session **off the frame thread**. Called with `self._lock` held.

        `_consume` and `_reap_idle` run on the frame thread, and the close behind them is the writer
        join (a lap write in flight is 1.2-1.36 s on the rig), a `session.json` write and fsync, and
        the after-work's `Popen`. Measured on this machine: **2.53 s of a stalled frame loop, 107 rows
        of a 42.7 Hz source** (arm `linechange` of `scripts/measure_gap.py`). Those rows belong to the
        drive, so the frame thread detaches and returns; the folder is closed in full by a thread of
        its own, and `stop()`/`end_session()` wait for it, so no folder is left half-closed behind a
        page.
        """
        recorder = self._detach_current()
        if recorder is None:
            return

        def run() -> None:
            try:
                self._finish_close(recorder)
            except Exception as exc:       # a close may never take a thread down silently
                self._error = f"close: {type(exc).__name__}: {exc}"

        thread = threading.Thread(target=run, name="sim-coach-closer", daemon=True)
        with self._closer_lock:
            self._closers.append(thread)
        thread.start()

    def _wait_for_closers(self, timeout_s: float = 120.0) -> None:
        """Wait for every close handed to the closer thread, and forget them. Never raises."""
        with self._closer_lock:
            threads, self._closers = self._closers, []
        for thread in threads:
            thread.join(timeout=timeout_s)

    def _drain_last_frame(self) -> None:
        """Take the frames the game published during the loop's final wait (rig 2026-12-05).

        The loop sleeps between asks and the game does not, so a stop lost the rows published between
        the last ask and the close — measured at 9-11 rows of a 42.7 Hz source on every stop, and
        `updates_missed` cannot see them because no later row of that session ever arrives to carry the
        delta. One last read closes the hole. It may only *append*: a frame that would open a session
        is never consumed here, so a service that recorded nothing does not create a folder on its way
        out (C4's empty folder, the identity hold, and `_is_empty` all still apply — same code path).
        """
        if self._recorder is None:
            return
        try:
            frames = self.adapter.read()
        except Exception:                  # a source that fails on the way out costs no row
            return
        evidence = drain_evidence(self.adapter)
        for index, frame in enumerate(frames):
            if self._recorder is None:
                break                      # a frame closed the folder: there is nothing to append to
            self._consume(frame, evidence[index] if index < len(evidence) else None)

    def _close_current_locked(self) -> dict[str, Any]:
        """Run `Recorder.close()` and detach, whatever it does (A16, A10).

        Detaching *before* the close is not tidiness: `Recorder.close()` can raise (a writer thread
        that died on a full disk), and a recorder left attached after that answers every later
        `add()` with "recorder already closed" — which the frame loop catches by closing it again,
        which raises again. One bad lap write used to end the recorder thread and the session with
        it. Now the error lands in `state()["error"]` and on the marker, which is exactly the
        predicate `recover.bat` and `repair_at_start` act on.
        """
        recorder = self._detach_current()
        if recorder is None:
            return {"ok": True, "ended": False, "session_id": self._last_folder}
        return self._finish_close(recorder)

    def _detach_current(self) -> Recorder | None:
        """Take the recorder out of the frame path and remember it — the *cheap* half of a close.

        A session boundary is decided by a frame, so it happens on the frame thread, and everything
        below it in `_finish_close` is slow: the writer thread is joined (it may be in the middle of
        a lap's write — the rig measures 1.2-1.36 s for that), `session.json` is written and fsynced,
        and the after-work is a new process. Measured here at **2.53 s on the frame thread, 107 rows
        of a 42.7 Hz source** (the v0.3.27 gap measurement, arm `linechange`).
        Those rows are the drive's, so the frame thread only detaches; see `_close_current_soon`.
        """
        if self._recorder is None:
            return None
        recorder, self._recorder = self._recorder, None
        self._previous_key, self._key = self._key, None
        self._live = LiveTracker()        # no session, no live lap clock
        self._last_folder = recorder.folder.name
        return recorder

    def _finish_close(self, recorder: Recorder) -> dict[str, Any]:
        """The slow half: `Recorder.close()` and what follows it. Never called from the frame path."""
        self._note_poll_shortfall(recorder)
        result: dict[str, Any] = {"ok": True, "ended": True, "session_id": recorder.folder.name}
        try:
            # the after-work waits until the folder is known to stay (rig 2026-12-17, see below)
            folder = recorder.close(after_work=False)
        except Exception as exc:
            self._error = f"close: {type(exc).__name__}: {exc}"
            result.update({"ok": False, "error": self._error,
                           "path": str(recorder.folder.root)})
            return result
        self._last_folder = folder.name
        result.update({"path": str(folder.root), "laps": len(folder.meta.laps),
                       "rows": (folder.meta.recorder_stats or {}).get("rows")})
        if not self._is_empty(folder):
            recorder.start_after_work()
            return result
        # C4 (rig 2026-11-29): a SimHub instance opened a folder 4 s before the identity was known
        # and left an empty one behind — noise in History, and nothing in it to lose. Delete it and
        # forget the name, so the page never counts a drive that recorded nothing.
        failure = _remove_empty_folder(folder.root)
        if failure is not None:
            self._error = f"empty-session cleanup: {failure}"
            result.update({"empty_left": True})
            return result
        result.update({"removed_empty": True, "path": None})
        self._last_folder = None
        if self._run_sessions and self._run_sessions[-1] == folder.name:
            self._run_sessions.pop()
        return result

    @staticmethod
    def _is_empty(folder) -> bool:
        """True when the session holds nothing that could be a drive: no lap, and fewer than
        `MIN_DRIVE_ROWS` rows.

        C4 (rig 2026-11-29) deleted a folder with **no** rows; the rig's v0.3.34 check found the other
        end of the same fault — a folder with **1 row and 0 laps**, opened when the session's identity
        changed a moment after it opened, and left in History as a drive (its §5). A row is a frame the
        source published while the app was not told it was paused, and five of them is under 100 ms of a
        live source: nothing that short is a stint.
        """
        rows = (folder.meta.recorder_stats or {}).get("rows")
        if not isinstance(rows, int) or rows >= MIN_DRIVE_ROWS:
            # a close that cannot count its rows is **not** evidence of nothing: keep the folder
            return False
        try:
            from laps import columns as _columns

            # LOCAL FIX L68 (rig 2026-12-11): the rule above never fired for a recording in the
            # record format, which is every recording since G55. The close writes the last, partial
            # lap as a record file, so "any lap record on disk" was true for the one-row session too
            # and the folder stayed: `2026-12-10_2237_…model3` and `2026-12-11_0027_…model3`, each
            # one SimHub frame published while the track loaded, 3 s before the drive's own folder
            # opened. What decides is **how many rows the disk holds**, counted from the files
            # themselves: the counter above and the disk must both say fewer than `MIN_DRIVE_ROWS`.
            # A lap file that cannot say how many rows it holds is not evidence of nothing.
            on_disk = 0
            for path in _columns.lap_files(folder.root / "laps"):
                state = _columns.record_state(path)
                if not state.get("record"):
                    continue
                held = state.get("rows")
                if not isinstance(held, int):
                    return False
                on_disk += held
            if on_disk >= MIN_DRIVE_ROWS:
                return False
        except Exception:
            return False
        return True
