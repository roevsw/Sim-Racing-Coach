"""The live status line when the game is closed: plain words, not `paused` or `error: stale`.

v0.4.5 read `AMS2 · paused · error: stale` on the run page with AMS2 closed — after a drive, and
right after a restart of the app, because AMS2's shared-memory section outlives the game as a
frozen snapshot. The same words reached the small live page (`v-state` in `core/live_page.py`), the
second screen's payload (`core/second_screen.py::live_payload`) and the overlay feed's `source`
block.

What this file pins:

* a released section keeps no pause state and no error code; the sentence says the game is not
  running;
* `RecorderService.state()` never claims `paused` without a connection, carries `game_running` so
  the pages can say the plain sentence, and drops an absence code once the process table has said
  the game is gone;
* the run page's `#livetext`, the live page's `v-state` and the second-screen payload all show the
  plain sentence (the pages are executed in quickjs where it is installed; the state and the
  script text are checked everywhere);
* the overlay feed's `source` block built from that state carries no pause claim, no error, and the
  plain sentence;
* the native adapter still holds a session open while a game paused in a menu publishes nothing
  (`paused_when_released`) — the rule `_reap_idle` had from `status.paused` before `_release`
  cleared it.
"""

from __future__ import annotations

import ctypes
import json
import struct
import sys
import time
import types
from pathlib import Path

import pytest

import ingest.ams2.native as native_module
from core import live_page, overlay_feed, second_screen, serve
from core.contract import Frame, SessionMeta, SourceStatus
from ingest import service as service_module
from ingest.ams2 import shm
from ingest.ams2.native import AMS2Adapter, STALE_SECONDS
from ingest.recorder import Recorder
from ingest.service import RecorderService
from ingest.simhub import SimHubAdapter

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_live_page import _run as _run_live_page, text as _live_text  # noqa: E402


class _Section:
    """A `$pcars2$` section in this process's own memory: the real `shm.parse`, no Windows."""

    def __init__(self, **blob_args) -> None:
        blob = bytes(shm.build_blob(**blob_args))
        self.buffer = ctypes.create_string_buffer(blob, len(blob))   # keeps the address alive
        self.address = ctypes.addressof(self.buffer)
        self.size = len(blob)
        self.unmapped = 0
        self.closed = 0

    def UnmapViewOfFile(self, ptr):
        self.unmapped += 1
        return 1

    def CloseHandle(self, handle):
        self.closed += 1
        return 1


def _adapter_with_section(monkeypatch, *, game_state: int = 3, present: bool = False):
    """A native adapter holding a real `$pcars2$` blob in local memory (the section outlives the
    game), with the process table's answer set to `present`."""
    section = _Section(game_state=game_state, track="Nurburgring", layout="Nordschleife",
                       car="Formula HiTech", sequence=42)
    asked: list[str | None] = []

    def probe(game):
        asked.append(game)
        return present

    adapter = AMS2Adapter(probe=probe)
    # `read()` has a platform gate of its own; this keeps it local to the adapter and the test
    monkeypatch.setattr(native_module, "os", types.SimpleNamespace(name="nt"))
    adapter._kernel32 = section
    adapter._ptr = section.address
    adapter._size = section.size
    adapter._handle = object()              # the handle `_try_open` would hold
    adapter._game_seen = True               # mapped once in this run: a restart
    adapter._last_sequence = None
    adapter._last_change = time.perf_counter()
    return adapter, section, asked


def _native_after_release(tmp_path: Path, monkeypatch, *, game_state: int = 3,
                          present: bool = False, advance: bool = True):
    """A native section, two seconds without a new frame, and the process table's answer.

    `advance` makes the game publish one frame of its own (the section is alive); without it the
    section stays frozen from an earlier session, as after a restart with AMS2 closed.
    """
    adapter, section, asked = _adapter_with_section(monkeypatch, game_state=game_state,
                                                    present=present)
    assert adapter.read() == [], "the first sight of a section published a frame"
    assert adapter.status().connected is False and adapter.status().paused is False
    if advance:
        struct.pack_into("<I", section.buffer, shm.FIELDS["mSequenceNumber"][0], 44)
        frames = adapter.read()
        assert len(frames) == 1
        assert adapter.status().connected is True
        assert adapter.status().paused is (game_state != shm.GAME_PLAYING)
    adapter._last_change = time.perf_counter() - STALE_SECONDS - 0.05
    assert adapter.read() == []             # no new sequence for 2 s: released
    service = RecorderService(adapter, tmp_path / "sessions")
    service._reap_idle([])                  # the frame loop asks the process table
    return adapter, service, section, asked


def _closed_state(tmp_path: Path, monkeypatch):
    """The restart case: a frozen section from an earlier session, the game closed."""
    adapter, service, section, asked = _native_after_release(tmp_path, monkeypatch, advance=False)
    state = service.state()
    service.stop()
    return state, adapter, section, asked


# ------------------------------------------------------------------ the native adapter's status
def test_a_released_section_keeps_no_pause_and_no_stale_error(tmp_path, monkeypatch) -> None:
    adapter, service, section, asked = _native_after_release(tmp_path, monkeypatch, advance=False)
    try:
        assert asked == ["AMS2"], "the process table was not asked after the section was released"
        status = adapter.status()
        assert status.connected is False
        assert status.paused is False, "a closed section still claimed the game was paused"
        assert status.in_pit is False
        assert status.error is None, f"a closed game left the source error {status.error!r}"
        assert status.message and "not running" in status.message, status.message
        assert adapter.paused_when_released() is False, (
            "a frozen section that never published a frame claimed the game was paused")
        assert section.unmapped == 1 and section.closed == 1, (section.unmapped, section.closed)
        state = service.state()
        assert state["connected"] is False
        assert state["paused"] is False
        assert state["error"] is None
        assert state["game_running"] is False
        assert state["message"] == service_module.GAME_GONE_SENTENCE == "the game is not running"
    finally:
        service.stop()


def test_a_live_section_publishes_its_first_frame_when_the_writer_moves(monkeypatch) -> None:
    """The other half of first sight: a game that is publishing connects on its next update."""
    section = _Section(game_state=shm.GAME_PLAYING, sequence=42)
    adapter = AMS2Adapter(probe=lambda game: True)
    monkeypatch.setattr(native_module, "os", types.SimpleNamespace(name="nt"))
    adapter._kernel32 = section
    adapter._ptr = section.address
    adapter._size = section.size
    adapter._handle = object()
    adapter._game_seen = True
    adapter._last_sequence = None
    adapter._last_change = time.perf_counter()
    assert adapter.read() == [], "the first sight of a section published a frame"
    assert adapter.status().connected is False
    struct.pack_into("<I", section.buffer, shm.FIELDS["mSequenceNumber"][0], 44)
    frames = adapter.read()
    assert len(frames) == 1, "the game published a new frame and was not read"
    assert adapter.status().connected is True
    assert adapter.status().paused is False


def test_a_section_that_never_published_says_the_game_is_not_running_in_plain_words(monkeypatch) -> None:
    """`_try_open` with no `$pcars2$` at all: no short code on the page, a plain sentence."""
    class _NoSection:
        @staticmethod
        def OpenFileMappingW(*args):
            return 0

    monkeypatch.setattr(ctypes, "get_last_error", lambda: 2, raising=False)
    adapter = AMS2Adapter()
    adapter._kernel32 = _NoSection()
    assert adapter._try_open() is False
    status = adapter.status()
    assert status.error is None, f"a closed game left the source error {status.error!r}"
    assert status.connected is False and status.paused is False
    sentence = status.message or ""
    assert sentence.startswith("the game is not running"), sentence
    assert "$pcars2$" in sentence and "Shared Memory" in sentence, sentence


def test_the_simhub_adapter_clears_paused_when_its_socket_closes() -> None:
    adapter = SimHubAdapter(0)
    adapter._status.connected = True
    adapter._status.paused = True
    adapter.close()
    assert adapter.status().connected is False
    assert adapter.status().paused is False


# --------------------------------------------------------------------- the service's state
def test_the_service_state_never_claims_paused_without_a_connection(tmp_path) -> None:
    """A source that still says `paused` and `error: stale` with no connection is not believed."""
    class _Frozen:
        source_id = "native"

        def __init__(self) -> None:
            self._status = SourceStatus(game="AMS2", track="Ring", layout="GP", car="C",
                                        car_class="K", paused=True, connected=False,
                                        error="stale", message="no new frame for 2 s")

        def status(self):
            return self._status

        def read(self):
            return []

        def channels(self):
            return {}

        def provenance(self):
            return {}

        def game_present(self):
            return False

    service = RecorderService(_Frozen(), tmp_path / "sessions")
    try:
        service._reap_idle([])
        state = service.state()
        assert state["connected"] is False
        assert state["paused"] is False, "the page still claimed a pause with nothing connected"
        assert state["in_pit"] is False
        assert state["error"] is None, "an absence code was still reported as an error"
        assert state["game_running"] is False
        assert state["message"] == "the game is not running"
    finally:
        service.stop()


def test_a_frozen_bridge_whose_game_has_gone_says_it_in_plain_words(tmp_path, monkeypatch) -> None:
    """The SimHub window's frozen car: its process table answer outranks the bridge's last hello."""
    monkeypatch.setattr(service_module, "GAME_GONE_S", 0.05)

    class _FrozenBridge:
        source_id = "simhub"

        def __init__(self) -> None:
            self._status = SourceStatus(game="AMS2", track="Ring", layout="GP", car="C",
                                        car_class="K", paused=True, connected=True,
                                        message="SimHub bridge on 127.0.0.1:8766 · AMS2 C at Ring")

        def status(self):
            return self._status

        def read(self):
            return [Frame(t_s=1.0, values={"speed_kmh": 0.0}, lap=2)]

        def channels(self):
            return {}

        def provenance(self):
            return {}

        def game_present(self):
            return False

    service = RecorderService(_FrozenBridge(), tmp_path / "sessions")
    try:
        service._reap_idle([Frame(t_s=1.0, values={"speed_kmh": 0.0}, lap=2)])
        early = service.state()
        assert early["connected"] is True, "the session is held for GAME_GONE_S, as it always was"
        assert early["game_running"] is False, "the process table already said the game is gone"
        assert early["paused"] is True, "the bridge still calls itself paused while it is connected"
        time.sleep(0.06)
        service._reap_idle([Frame(t_s=1.0, values={"speed_kmh": 0.0}, lap=2)])
        late = service.state()
        assert late["connected"] is False
        assert late["paused"] is False, "a dead game cannot still be paused"
        assert late["error"] is None
        assert late["game_running"] is False
        assert late["message"] == "the game is not running"
    finally:
        service.stop()


def test_a_simhub_window_with_no_bridge_says_what_it_is_listening_for(tmp_path) -> None:
    """A SimHub window whose bridge has not been heard: the plain sentence, no error, no pause."""
    from core.contract import AdapterConfig

    adapter = SimHubAdapter(0)
    adapter.open(AdapterConfig())
    try:
        service = RecorderService(adapter, tmp_path / "sessions")
        try:
            state = service.state()
        finally:
            service.stop()
        assert state["connected"] is False
        assert state["paused"] is False
        assert state["error"] is None
        assert state["game_running"] is None
        assert state["message"].startswith("listening on 127.0.0.1:"), state["message"]
        line = _run_page_status(state)
        assert line == state["message"], line
        assert "error" not in line and "paused" not in line, line
    finally:
        adapter.close()


def test_a_connected_paused_game_still_says_paused() -> None:
    state = {"recording": True, "connected": True, "game": "AMS2", "track": "Ring", "car": "C",
             "paused": True, "error": None, "message": None, "game_running": True, "live": {}}
    line = _run_page_status(state)
    assert line.startswith("recording") and "paused" in line, line


def test_the_overlay_feeds_source_block_carries_the_plain_sentence(tmp_path, monkeypatch) -> None:
    state, adapter, section, asked = _closed_state(tmp_path, monkeypatch)
    feed = overlay_feed.Feed(lambda: state, sessions_dir=lambda: tmp_path / "sessions")
    feed.refresh(now_s=1000.0)
    answer = feed.answer(now_s=1000.0)
    source = answer["source"]
    assert source["recording"] is False
    assert source["connected"] is False
    assert source["paused"] is False, source
    assert source["error"] is None, source
    assert source["message"] == "the game is not running", source


# ------------------------------------------------------------------------------ the pages
def _run_page_status(state: dict) -> str:
    """Evaluate the run page's own `poll()` against a stub DOM and return `#livetext`."""
    quickjs = pytest.importorskip("quickjs")
    script = serve._script("", 0, main=False)
    block = script[:script.index("document.getElementById('endsession')")]
    stub = """
var nodes = {};
function node(id) { if (!nodes[id]) nodes[id] = {textContent: '', className: ''}; return nodes[id]; }
var document = {getElementById: function (id) { return node(id); }};
var STATE = __STATE__;
function fetch(url) {
  return {then: function (ok) {
    var response = {ok: true, json: function () {
      return {then: function (get) { get(STATE); return this; }};
    }};
    ok(response);
    return this;
  }};
}
function setTimeout() { return 0; }
""".replace("__STATE__", json.dumps(state))
    context = quickjs.Context()
    context.eval(stub)
    context.eval(block)
    context.eval("poll();")
    for _ in range(50):
        if not context.execute_pending_job():
            break
    return context.eval("nodes['livetext'].textContent")


def test_the_run_page_status_line_says_the_game_is_not_running(tmp_path, monkeypatch) -> None:
    state, adapter, section, asked = _closed_state(tmp_path, monkeypatch)
    line = _run_page_status(state)
    assert line == "the game is not running", line
    assert "paused" not in line and "error" not in line, line


def test_the_run_page_status_line_is_driven_by_game_running_in_the_script_everywhere() -> None:
    """The text half of the test above, for a machine without quickjs."""
    script = serve._script("", 0, main=False)
    assert "if (s.game_running === false)" in script
    assert "line = 'the game is not running';" in script
    # the raw code and the last track/car are only printed when the source is connected
    assert "if (s.connected) {" in script
    assert "if (s.game) bits.push(s.game);\n    if (s.track) bits.push(s.track);" not in script


def test_the_live_page_state_row_says_the_game_is_not_running(tmp_path, monkeypatch) -> None:
    state, adapter, section, asked = _closed_state(tmp_path, monkeypatch)
    context = _run_live_page(live_page.render())
    context.eval("paint(" + json.dumps(state) + ");")
    assert _live_text(context, "v-state") == "the game is not running"
    assert _live_text(context, "n-state") == ""
    # the v0.4.5 shape, fed straight to the page: plain words when game_running says it is gone
    old = {"connected": False, "paused": True, "error": "stale", "game": "AMS2",
           "message": "no new frame for 2 s; is the game still running?", "game_running": False}
    context.eval("paint(" + json.dumps(old) + ");")
    assert _live_text(context, "v-state") == "the game is not running"
    assert "error" not in _live_text(context, "v-state")


def test_the_live_page_state_row_is_driven_by_game_running_in_the_script_everywhere() -> None:
    page = live_page.render()
    assert "(s.game_running === false) ? 'the game is not running'" in page
    assert "put('n-state', s.game_running === false ? '' : (s.message || ''));" in page


def test_the_second_screen_payload_carries_the_plain_sentence_and_no_pause(tmp_path, monkeypatch) -> None:
    state, adapter, section, asked = _closed_state(tmp_path, monkeypatch)
    payload = second_screen.live_payload(state, ideal=None, ideal_note="", build_s=None)
    assert payload["connected"] is False
    assert payload["paused"] is False
    assert payload["game_running"] is False
    assert payload["error"] == ""
    assert payload["message"] == "the game is not running"
    # even a raw state that still claims a pause is not passed on without a connection
    raw = {"connected": False, "paused": True, "recording": False, "error": "stale",
           "message": "no new frame for 2 s", "game": "AMS2"}
    again = second_screen.live_payload(raw, ideal=None, ideal_note="", build_s=None)
    assert again["paused"] is False


# ------------------------------------------------------------------ the pause hold survives
def test_a_paused_menu_keeps_its_session_after_the_section_is_released(tmp_path, monkeypatch) -> None:
    """`_release` clears `paused`; the hold `_reap_idle` had from it must survive in the adapter."""
    adapter, service, section, asked = _native_after_release(tmp_path, monkeypatch, game_state=3,
                                                              present=True)
    meta = SessionMeta(track="Nurburgring", layout="Nordschleife", car="Formula HiTech",
                       car_class="K", date_utc="2026-01-01T00:00:00Z", game="AMS2",
                       source="native_ams2", sample_hz=45.0, track_length_m=20_832.0)
    try:
        assert adapter.status().paused is False, "the released section still claimed a pause"
        assert service._paused_after_release() is True, (
            "the loop no longer treats a released paused section as a pause")
        service._recorder = Recorder(tmp_path / "sessions2", meta, {"channels": {}})
        service._recorder.add(Frame(t_s=0.0, values={"speed_kmh": 1.0, "lap_dist_m": 1.0}))
        for _ in range(6):
            service._reap_idle([])
        assert service._recorder is not None, (
            "a game paused in a menu lost its session when the section was released")
    finally:
        service.stop()

    # ...and a section released after an unpaused frame still closes on the dropout rule
    adapter2, service2, section2, asked2 = _native_after_release(tmp_path, monkeypatch,
                                                                  game_state=2, present=True)
    try:
        assert adapter2.paused_when_released() is False
        service2._recorder = Recorder(tmp_path / "sessions3", meta, {"channels": {}})
        service2._recorder.add(Frame(t_s=0.0, values={"speed_kmh": 1.0, "lap_dist_m": 1.0}))
        for _ in range(6):
            service2._reap_idle([])
        assert service2._recorder is None, "a source that stopped delivering frames never closed"
    finally:
        service2.stop()
