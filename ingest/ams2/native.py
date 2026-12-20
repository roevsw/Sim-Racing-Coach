"""Automobilista 2 native source, Windows only.

Why this file does not use the `mmap` module: on Windows `mmap.mmap(-1, size, tagname=...)` calls
`CreateFileMappingW`, which *creates* the section when the name is free (CPython v3.12.10
Modules/mmapmodule.c:1553 does not check `ERROR_ALREADY_EXISTS`, unlike its file-backed path at
:558-573). With AMS2 closed that would succeed on zero pages, our process would own `$pcars2$`, and
the game's own `CreateFileMapping` would then attach to *our* object. We therefore only ever
`OpenFileMappingW` — never create — and close the handle as soon as frames stop arriving so the name
is free again when the game restarts.
"""

from __future__ import annotations

import ctypes
import os
import time

from core.contract import AdapterConfig, ChannelMap, Frame, SourceStatus

from ingest.ams2 import shm

SECTION_NAME = "$pcars2$"
FILE_MAP_READ = 0x0004
STALE_SECONDS = 2.0      # no new sequence number for this long: drop the handle
REOPEN_INTERVAL = 1.0    # try to (re)open at most this often
MAX_READS_PER_POLL = 4   # retries while the writer is mid-update


def _win32():
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.OpenFileMappingW.restype = wintypes.HANDLE
    kernel32.MapViewOfFile.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t
    ]
    kernel32.MapViewOfFile.restype = ctypes.c_void_p
    kernel32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
    kernel32.UnmapViewOfFile.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


_TIMER_RAISED = False


def _raise_timer_resolution() -> None:
    """Windows rounds every wait up to the system timer tick — 15.6 ms by default.

    Measured on the rig: `Event.wait(4 ms)` produced a 31 ms cycle, so a 64 Hz writer was sampled at
    32 Hz and half the frames were never seen. One millisecond resolution makes the poll loop mean what
    it says.
    """
    global _TIMER_RAISED
    try:
        import ctypes

        ctypes.windll.winmm.timeBeginPeriod(1)
        _TIMER_RAISED = True
    except Exception:
        _TIMER_RAISED = False


def _restore_timer_resolution() -> None:
    global _TIMER_RAISED
    if not _TIMER_RAISED:
        return
    try:
        import ctypes

        ctypes.windll.winmm.timeEndPeriod(1)
    except Exception:
        pass
    _TIMER_RAISED = False


class AMS2Adapter:
    """Source adapter over the `$pcars2$` section (CONTRACT.md §4)."""

    source_id = "native_ams2"

    def __init__(self, rps_divisor: float = 1.0, *, probe=None) -> None:
        #: The process-table look, handed in like `ingest.simhub.SimHubAdapter` takes its own, so the
        #: rule can be measured where the game is not (`tests/test_g20_recording_stream.py`).
        self._probe = probe
        self._probe_at: float | None = None
        self._probe_answer: bool | None = None
        #: Has `$pcars2$` been mapped at least once in this run? The gate on `game_present` below: a
        #: window that has never seen the game must not claim it has gone.
        self._game_seen = False
        self._kernel32 = None
        self._handle = None
        self._ptr = None
        self._size = 0
        self._status = SourceStatus(game="AMS2")
        self._status.message = "not opened yet"
        self._t0 = 0.0
        self._last_sequence: int | None = None
        self._last_change = 0.0
        #: When a **new** sequence was last parsed (v0.3.35). `_last_change` is refreshed by every
        #: successful `_try_open`, so it says "we mapped the section", not "the game is publishing";
        #: the frozen section AMS2 leaves behind would answer the second question with an old number
        #: for ever. `game_present` asks this one.
        self._last_frame_at: float | None = None
        self._last_open_attempt = 0.0
        self._frames = 0
        self._intervals: list[float] = []
        self._prev_frame_time: float | None = None
        self._rps_divisor = rps_divisor
        self._compound_codes: dict[str, int] = {}
        self._evidence: list[dict] = []      # §16 N2, one entry per frame the last read() returned
        self._last_evidence_seq: int | None = None
        #: The last accepted frame's pause flag, kept across `_release`: a closed section has no
        #: pause state of its own, but the service uses this to keep a session open while a game
        #: paused in a menu publishes nothing (`paused_when_released`).
        self._last_frame_paused = False
        self._channels: ChannelMap = {name: True for name in shm.__dict__.get("_CHANNEL_NAMES", ())}

    # -- lifecycle ---------------------------------------------------------------------
    def open(self, cfg: AdapterConfig | None = None) -> None:
        cfg = cfg or AdapterConfig()
        self._rps_divisor = float(cfg.settings.get("rps_divisor", self._rps_divisor) or 1.0)
        # perf_counter is QueryPerformanceCounter; time.monotonic() on Windows is GetTickCount64,
        # which rounds every timestamp to the 15.625 ms timer tick. The rig's recording showed it:
        # all 52,800 t_s values sat on that lattice and 140 consecutive pairs had dt = 0.
        self._t0 = time.perf_counter()
        self._last_change = self._t0
        self._last_sequence = None
        if os.name != "nt":
            self._status.connected = False
            self._status.error = "not-windows"
            self._status.message = "AMS2 shared memory is Windows-only; use replay on this machine"
            return
        self._kernel32 = _win32()
        _raise_timer_resolution()
        self._status.message = None     # a fresh open has not failed; the first frame speaks
        self._try_open()

    def close(self) -> None:
        self._release()
        _restore_timer_resolution()

    # -- reading -----------------------------------------------------------------------
    def read(self) -> list[Frame]:
        if self._kernel32 is None or os.name != "nt":
            return []
        now = time.perf_counter()
        if self._handle is None:
            if now - self._last_open_attempt < REOPEN_INTERVAL:
                return []
            self._last_open_attempt = now
            if not self._try_open():
                return []

        for _ in range(MAX_READS_PER_POLL):
            sequence = self._sequence()
            if sequence is None:
                self._release()
                return []
            if sequence % 2:  # writer is mid-update
                time.sleep(0.0005)
                continue
            blob = ctypes.string_at(self._ptr, self._size)
            if self._sequence() != sequence:
                continue  # torn: the writer moved while we copied
            if self._last_sequence is None:
                # First sight of a freshly mapped section: one static sequence number is not proof
                # of a live game, because the section outlives the game as a frozen snapshot (a
                # restart of the app maps it). Hold until the writer moves — the next update
                # publishes the first frame — and let `_expire_if_stale` release a section that
                # never does.
                self._last_sequence = sequence
                self._last_change = now
                return []
            if sequence == self._last_sequence:
                self._expire_if_stale(now)
                return []
            try:
                snapshot = shm.parse(blob, rps_divisor=self._rps_divisor)
            except shm.UnsupportedVersion as exc:
                self._status.error = "unsupported-version"
                self._status.message = str(exc)
                self._release()
                return []
            except ValueError as exc:
                self._status.error = "short-section"
                self._status.message = str(exc)
                self._release()
                return []

            for wheel, name in zip(shm.WHEELS, snapshot.compounds):
                if name:
                    code = self._compound_codes.setdefault(name, len(self._compound_codes) + 1)
                    snapshot.values[f"tyre_compound_code_{wheel}"] = code
            self._last_sequence = sequence
            self._last_change = now
            self._last_frame_at = now
            self._record_evidence(sequence, snapshot.game_state, snapshot.last_lap_time_s)
            self._publish(snapshot, now, sequence)
            return [
                Frame(
                    t_s=now - self._t0,
                    values=dict(snapshot.values),
                    lap=snapshot.current_lap,
                )
            ]

        self._expire_if_stale(now)
        return []

    def status(self) -> SourceStatus:
        return self._status

    def game_present(self) -> bool | None:
        """Is AMS2's **process** still there? — the same rule the SimHub window uses (v0.3.34).

        The rig, 2026-12-08 §8: both sessions were ended from the page, then AMS2 was closed. The
        SimHub window said *"the game's process is gone: the window has let go of it"* at 10.4 s; the
        native window went `connected: false` at 0.1 s and kept the old sentence — *"the session was
        ended from the page … nothing is recorded until the car moves 20 m"* — about a car that no
        longer existed. One rule for both windows: `ingest.simhub.game_process_present`, i.e. the
        operating system's own process table, waited on for `ingest.service.GAME_GONE_S`.

        **Why not `connected`:** the section going away is not the game going away. A game paused in
        its menus stops publishing, and `_expire_if_stale` drops the handle after `STALE_SECONDS` —
        the rig's own rule is that a pause is a state of a process that is *still there* (that is the
        line the two windows drew on 2026-12-07). The process table answers the question the sentence
        asks, and answers it the same way for both sources.

        **Why not "the section is mapped" either** (v0.3.35, rig §5): the section *outlives* the game
        as a frozen snapshot, and our own mapping keeps its name alive, so a re-open succeeds after
        AMS2 has exited. The rig's native window answered "present" for ever on that evidence, the
        service's clock never started, and its page never said the game had gone. So a mapped section
        is evidence only while it has published a frame within `STALE_SECONDS`; after that the process
        table is asked, exactly as for a section that has gone.

        `None` — unknown — in three cases, all of them "do not end a window": before `$pcars2$` has
        ever been mapped in this run (`_game_seen`: a window that has never seen the game must not say
        it has gone — the adapter's own sentence, *"start AMS2 and set Options → System → Shared
        Memory…"*, is the one that helps a driver starting up), a platform whose process table this
        build cannot read (`game_process_present` answers `None` off Windows, so a replay, a synthetic
        feed and the Linux test suite never fire it), and a game id with no executable token.

        The walk is throttled to `GAME_PROBE_S` and, unlike the SimHub adapter's, only runs while the
        section is **not** mapped: while it is, the game is plainly there and the frame loop pays a
        boolean rather than a system-wide table.
        """
        from ingest.simhub import GAME_PROBE_S, game_process_present

        if self._handle is not None:
            self._game_seen = True
            #: **a mapped section is not a process** (v0.3.35, the rig's §5). AMS2 leaves `$pcars2$`
            #: behind as a frozen snapshot, and our own mapping keeps the name alive, so `_try_open`
            #: keeps succeeding after the game has exited — the rig's native window therefore answered
            #: "present" for ever, `_game_has_gone` never started its clock, and the page never said
            #: *"the game's process is gone"*. A section that has published a frame within
            #: `STALE_SECONDS` is a live game; anything older is a snapshot, and the process table
            #: answers for it below.
            recent = (self._last_frame_at is not None
                      and time.perf_counter() - self._last_frame_at <= STALE_SECONDS)
            if recent:
                return True
        if not self._game_seen:
            return None
        now = time.perf_counter()
        if self._probe_at is not None and now - self._probe_at < GAME_PROBE_S:
            return self._probe_answer
        self._probe_at = now
        try:
            answer = (self._probe or game_process_present)(self._status.game or "AMS2")
        except Exception:                  # a probe must never take the frame loop down
            answer = None
        self._probe_answer = answer
        return answer

    def drain_evidence(self) -> list[dict]:
        """§16 N2: one `{seq, seq_delta, game_state}` per Frame the last `read()` returned.

        The service pairs it with the frames by position, folds the deltas across the frames it
        drops (the paused gate), and hands the result to `Recorder.add`. Empty for a source that has
        no frame counter, which is `[]` here only if `read()` returned nothing.
        """
        out, self._evidence = self._evidence, []
        return out

    @staticmethod
    def writes_between(previous: int | None, sequence: int) -> int | None:
        """Writer updates between two accepted frames.

        `mSequenceNumber` advances by 2 per update, so 2 between accepted frames means "the next
        frame, nothing missed" (delta 1) and 10 means four updates happened that were never read.
        None means the chain is broken — the first frame, or a counter that went *backwards*
        because the game recreated the section; a delta across that is a lie, not a measurement.
        """
        if previous is None or sequence < previous:
            return None
        return (sequence - previous) // 2

    def _record_evidence(self, sequence: int, game_state: int,
                         last_lap_time_s: float | None = None) -> None:
        self._evidence.append({
            "seq": int(sequence),
            "seq_delta": self.writes_between(self._last_evidence_seq, sequence),
            "game_state": int(game_state),
            # LOCAL FIX L66: the game's own time for the lap that last finished; never a channel,
            # it travels beside the frame like the rest of this record
            "game_last_lap_s": last_lap_time_s,
        })
        self._last_evidence_seq = int(sequence)

    def provenance(self) -> dict:
        return {
            "distance_source": "game",
            "wheel_rps_unit": "unverified",
            "gravity_m_s2": 9.81,
            "steering_sign_applied": 1,   # none applied: AMS2 is already positive to the right
            "lap_validity": "game",
            "compound_codes": dict(self._compound_codes),
        }

    def channels(self) -> ChannelMap:
        return dict(self._channels) if self._channels else {name: True for name in ("speed_kmh", "lap_dist_m")}

    # -- internals ---------------------------------------------------------------------
    def _try_open(self) -> bool:
        self._status.connected = False
        handle = self._kernel32.OpenFileMappingW(FILE_MAP_READ, False, SECTION_NAME)
        if not handle:
            code = ctypes.get_last_error()
            # A missing section is not a fault of the app: AMS2 is closed, or its Shared Memory
            # option names another game. The sentence says both in plain words (the old short code
            # `no-section` read as an error on the page while the game was simply closed).
            self._status.error = None
            self._status.message = (
                f"the game is not running, or AMS2's shared memory is switched off: {SECTION_NAME} "
                f"is not published (winerror {code}). Start AMS2 and set Options -> System -> "
                f"Shared Memory to 'Project CARS 2'."
            )
            return False
        pointer = None
        size = 0
        for candidate in (shm.SIZE, shm.MIN_SIZE):
            pointer = self._kernel32.MapViewOfFile(handle, FILE_MAP_READ, 0, 0, candidate)
            if pointer:
                size = candidate
                break
        if not pointer:
            self._kernel32.CloseHandle(handle)
            self._status.error = "section-too-small"
            self._status.message = f"the section is smaller than {shm.MIN_SIZE} bytes"
            return False
        self._handle, self._ptr, self._size = handle, pointer, size
        self._game_seen = True          # `game_present` may answer "gone" only after this
        self._probe_at = None
        self._last_change = time.perf_counter()
        #: **a re-open says nothing** (v0.3.35): the section outlives the game as a frozen snapshot, so
        #: re-mapping it every `REOPEN_INTERVAL` used to clear *"no new frame for 2 s; is the game still
        #: running?"* on the next poll — the rig's native window read an empty message for the whole
        #: minute while its game sat in the menu and then died. The sentence is cleared by the first
        #: **published frame** (`_publish`), which is the only thing that proves there is a game.
        return True

    def _release(self) -> None:
        if self._ptr and self._kernel32:
            self._kernel32.UnmapViewOfFile(self._ptr)
        if self._handle and self._kernel32:
            self._kernel32.CloseHandle(self._handle)
        self._ptr = None
        self._handle = None
        self._size = 0
        self._status.connected = False
        #: **a closed section has no pause state and no pit state.** The last frame's pause flag and
        #: pit lane are facts about a game that is no longer being read: keeping them left "paused"
        #: and "pit limiter" lit on the page and an overlay after the game was closed. `None` is
        #: "cannot say", which is what the page prints; the pause hold the service needs is kept
        #: apart in `paused_when_released`.
        self._status.paused = False
        self._status.in_pit = False
        self._status.pit_lane = None
        self._status.pit_box = None
        self._status.pit_limiter = None
        self._status.pit_mode = None

    def paused_when_released(self) -> bool:
        """Did the last published frame say the game was paused (or in a menu)?

        `_release` clears `SourceStatus.paused` because a closed section has no pause state, but
        AMS2 can stop publishing while it sits in a menu. `ingest.service._reap_idle` asks this so
        a quiet section does not close a session that belongs to a game still running; the process
        table (`game_present`) is what may end a paused session.
        """
        return self._last_frame_paused

    def _sequence(self) -> int | None:
        if not self._ptr:
            return None
        try:
            return int(ctypes.c_uint32.from_address(self._ptr + 7320).value)
        except (TypeError, ValueError):
            return None

    def _expire_if_stale(self, now: float) -> None:
        if self._handle is not None and now - self._last_change > STALE_SECONDS:
            # The section can outlive the game as a frozen snapshot, and holding the handle keeps
            # the name alive. Drop it and let the next poll re-open.
            self._release()
            # No error code: two seconds without a new frame is either a game sitting in a menu or
            # a game that has quit, and the process table (`game_present`) tells the two apart.
            self._status.error = None
            self._status.message = (
                "no new frame from AMS2 for 2 s: the game is paused in a menu, or it is not running"
            )

    def _publish(self, snapshot, now: float, sequence: int) -> None:
        status = self._status
        status.connected = True
        status.error = None             # a frame is the proof a re-open is not: see `_try_open`
        status.message = None
        status.game = "AMS2"
        status.track = snapshot.track_location
        status.layout = snapshot.track_variation
        status.car = snapshot.car_name
        status.car_class = snapshot.car_class
        status.paused = snapshot.game_state != shm.GAME_PLAYING
        self._last_frame_paused = status.paused
        status.in_pit = snapshot.in_pit
        #: the pits, as the game publishes them (see `ingest/ams2/shm.py`): `None` only when the
        #: reading itself cannot say, which is what the page and the overlay turn into a sentence
        status.pit_lane = snapshot.pit_lane
        status.pit_box = snapshot.pit_box
        status.pit_limiter = snapshot.pit_limiter
        status.pit_mode = snapshot.pit_mode
        status.lap = snapshot.current_lap
        status.track_length_m = snapshot.track_length_m or status.track_length_m
        status.frames_total = self._frames + 1
        status.last_frame_mono = now
        self._frames += 1
        if self._prev_frame_time is not None:
            interval = now - self._prev_frame_time
            if interval > 0:
                self._intervals.append(interval)
                if len(self._intervals) > 240:
                    self._intervals.pop(0)
        self._prev_frame_time = now
        # the mean period, not 1/median: with a coarse clock the median step is 1 or 2 ticks and
        # 1/median is off by up to a factor of two (it read 32.3 Hz on a 37.6 Hz recording)
        # driving time only: a pause or a stalled frame is not a sample interval (A2c)
        driving = [i for i in self._intervals if i < 0.5]
        if len(driving) >= 8:
            status.sample_hz_measured = round(len(driving) / sum(driving), 2)
        # a jump of more than one write between accepted frames means frames were never seen
        if self._last_sequence is not None and sequence > self._last_sequence + 2:
            status.writes_skipped += (sequence - self._last_sequence) // 2 - 1
