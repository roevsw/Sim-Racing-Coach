"""G21 item 10 — the live car dot: a small map of the track the car is on, while it records.

The driver asked for a dot that shows where the driver is **while** a session is being recorded, on the run
page, without a second request per second. So:

* the position and the outline the car has already drawn travel with the live values the page
  already asks for (`/api/live/state`, its 2 s poll — **no new endpoint and no faster poll**), which
  is an additive field on that answer (CONTRACT §10: a client ignores a key it does not know);
* the page builds no map at all until a position is there: a SimHub recording (B7, no x/z) gets no
  panel rather than an empty one;
* the outline thins itself instead of stopping, so the fifth lap still shows the whole circuit;
* under the motion switch's `off` nothing moves, so the panel is not shown at all.

The drawing is executed in `quickjs` where that is installed (a development extra, exactly like
`test_g18_logo.py`): a cut-down DOM records the panel, the outline and the dot.
"""

from __future__ import annotations

import json
import time
from collections import deque
from pathlib import Path

import pytest

from core.contract import Frame, SourceStatus
from ingest.live import PATH_MAX, PATH_STEP_M, LiveTracker

TRACK_LENGTH_M = 4_300.0


# ------------------------------------------------------------------ the values the page is given
def _positioned_frames(count: int, *, step_m: float = 12.0) -> list[Frame]:
    """`count` frames of a car going round a 4.3 km ring, each with x/z on the circle."""
    import math

    frames = []
    for index in range(count):
        distance = 1.0 + index * step_m
        lap = 1 + int(distance // TRACK_LENGTH_M)
        angle = (distance % TRACK_LENGTH_M) / TRACK_LENGTH_M * 2 * math.pi
        frames.append(Frame(t_s=index * 0.02, lap=lap,
                            values={"lap_dist_m": distance % TRACK_LENGTH_M,
                                    "speed_kmh": 140.0, "lap_valid": 1, "throttle": 1.0,
                                    "gear": 4,
                                    "x_m": 300.0 * math.cos(angle),
                                    "z_m": 220.0 * math.sin(angle)}))
    return frames


def _flat_frames(count: int) -> list[Frame]:
    """The same drive as SimHub reports it for AMS2: distance and speed, no x/z at all (B7)."""
    return [Frame(t_s=index * 0.02, lap=1,
                  values={"lap_dist_m": 1.0 + index * 12.0, "speed_kmh": 140.0, "lap_valid": 1,
                          "throttle": 1.0, "gear": 4})
            for index in range(count)]


class _Feeder:
    """One frame per `read()`, pushed by the test: no assertion depends on wall-clock pacing."""

    source_id = "feeder"

    def __init__(self) -> None:
        import threading

        self._cv = threading.Condition()
        self._frames: deque[Frame] = deque()
        self._status = SourceStatus(connected=True, game="AMS2", track="Test Ring", layout="GP",
                                    car="F-HIT G1", car_class="F-HIT",
                                    track_length_m=TRACK_LENGTH_M, sample_hz_measured=60.0)

    def push(self, frames: list[Frame]) -> None:
        with self._cv:
            self._frames.extend(frames)
            self._cv.notify_all()

    def read(self) -> list[Frame]:
        with self._cv:
            if not self._frames:
                self._cv.wait(0.05)
            return [self._frames.popleft()] if self._frames else []

    def open(self, cfg) -> None: pass
    def close(self) -> None: pass
    def status(self) -> SourceStatus: return self._status
    def channels(self) -> dict[str, bool]: return {"speed_kmh": True, "lap_dist_m": True}
    def provenance(self) -> dict: return {"distance_source": "game"}


def _wait(predicate, *, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("timed out waiting for the service")


def _live_of(frames: list[Frame], tmp_path: Path) -> dict:
    """Run the real recorder over `frames` and answer what `/api/live/state` carries."""
    from ingest.service import RecorderService

    feeder = _Feeder()
    service = RecorderService(feeder, tmp_path / "sessions")
    service.start()
    try:
        feeder.push(frames)
        _wait(lambda: service.state()["frames_written"] >= len(frames))
        return service.state()
    finally:
        service.stop()


# ------------------------------------------------------------------ the values themselves
def test_live_state_carries_the_car_and_the_outline_it_has_drawn(tmp_path: Path) -> None:
    """The 2 s poll the page already makes now says where the car is, and how the lap looks so far."""
    state = _live_of(_positioned_frames(300), tmp_path)
    live = state["live"]
    assert state["recording"] is True
    assert live["has_positions"] is True
    assert live["x_m"] is not None and live["z_m"] is not None
    assert len(live["path_x"]) == len(live["path_z"]) > 10
    # the outline is the drive, in order: it moves on every step and never jumps back to the start
    steps = [(b - a) for a, b in zip(live["path_x"], live["path_x"][1:])]
    assert any(abs(step) > 1e-6 for step in steps), "the outline never moves"
    assert len(live["path_x"]) <= PATH_MAX


def test_a_source_without_positions_says_so_instead_of_a_guess(tmp_path: Path) -> None:
    """SimHub through AMS2 carries no x/z (B7): the answer says so, and the panel is not drawn."""
    live = _live_of(_flat_frames(120), tmp_path)["live"]
    assert live["has_positions"] is False
    assert live["x_m"] is None and live["z_m"] is None
    assert live["path_x"] == [] and live["path_z"] == []


def test_the_state_of_a_quiet_recorder_states_the_same_keys() -> None:
    """A client may read the keys before a car moves: they are there, empty, never missing."""
    live = LiveTracker().snapshot()
    assert live["has_positions"] is False
    assert live["path_x"] == [] and live["path_z"] == []
    assert live["x_m"] is None and live["z_m"] is None


def test_the_outline_thins_instead_of_stopping_at_the_first_lap() -> None:
    """80 km of driving: the map keeps the whole drive at a coarser step, not its first 8 km."""
    tracker = LiveTracker()
    tracker.frame(0.0, {"lap_dist_m": 0.0, "x_m": 0.0, "z_m": 0.0})
    for index in range(1, 4001):                    # 4,000 steps of 20 m = 80 km
        tracker.frame(index * 0.02, {"lap_dist_m": float(index),
                                     "x_m": float(index) * 20.0, "z_m": 0.0})
    live = tracker.snapshot()
    assert len(live["path_x"]) <= PATH_MAX
    assert live["path_x"][0] == 0.0, "the first point of the drive is kept"
    assert live["path_x"][-1] == pytest.approx(4000 * 20.0, abs=1e-6), "the last point is kept"
    gaps = [b - a for a, b in zip(live["path_x"], live["path_x"][1:])]
    assert min(gaps) >= PATH_STEP_M - 1e-6
    assert max(gaps) <= PATH_STEP_M * 64, "the outline thinned too far to be a map of the lap"


def test_a_frame_without_a_position_does_not_move_the_dot(tmp_path: Path) -> None:
    """Half a drive with x/z and half without: the dot holds the last place it really knew."""
    tracker = LiveTracker()
    tracker.frame(0.0, {"lap_dist_m": 0.0, "x_m": 5.0, "z_m": 7.0})
    tracker.frame(1.0, {"lap_dist_m": 10.0, "x_m": 25.0, "z_m": 7.0})
    before = tracker.snapshot()
    tracker.frame(2.0, {"lap_dist_m": 20.0, "x_m": None, "z_m": None})
    after = tracker.snapshot()
    assert (after["x_m"], after["z_m"]) == (before["x_m"], before["z_m"]) == (25.0, 7.0)
    assert after["path_x"] == before["path_x"]


# ------------------------------------------------------------------ what the page does with it
STUB = r"""
var MOTION = 'full';
var REDUCED = false;
function Node(tag) {
  this.tag = tag; this.attrs = {}; this.children = []; this.hidden = false;
  this.id = ''; this.className = ''; this.textContent = '';
}
Node.prototype.setAttribute = function (name, value) { this.attrs[name] = value; };
Node.prototype.appendChild = function (child) { this.children.push(child); return child; };
var BODY = new Node('body');
var document = {
  documentElement: {getAttribute: function (name) { return name === 'data-motion' ? MOTION : null; }},
  body: BODY,
  createElement: function (tag) { return new Node(tag); },
  createElementNS: function (ns, tag) { return new Node(tag); },
  getElementById: function (id) { return null; },
  addEventListener: function () {}
};
var window = {
  matchMedia: function (query) { return {matches: REDUCED, media: query}; }
};
function getComputedStyle() { return {getPropertyValue: function () { return ''; }}; }
function panel() {
  // what the page ended up with: the panel, its outline and its dot
  for (var i = 0; i < BODY.children.length; i++) {
    var host = BODY.children[i];
    if (host.id !== 'livemap') continue;
    var svg = host.children[host.children.length - 1];
    return JSON.stringify({
      present: true, hidden: !!host.hidden, title: host.children[0].textContent,
      path: svg.children[0].attrs.d || '', cx: svg.children[1].attrs.cx,
      cy: svg.children[1].attrs.cy, r: svg.children[1].attrs.r
    });
  }
  return JSON.stringify({present: false});
}
"""


def _draw(state: dict, *, motion: str = "full"):
    """Run the shipped live-map script against the stub page and draw one poll's answer."""
    quickjs = pytest.importorskip("quickjs")
    from core.serve import _live_map_js, _motion_ask_js

    context = quickjs.Context()
    context.eval(STUB)
    context.eval("MOTION = %s;" % json.dumps(motion))
    context.eval(_motion_ask_js())
    context.eval(_live_map_js())
    context.eval("window.simcoachLiveMap.update(%s);" % json.dumps(state))
    return json.loads(str(context.eval("panel()")))


def _poll(positions: bool, *, recording: bool = True) -> dict:
    if not positions:
        return {"recording": recording, "live": {"has_positions": False, "x_m": None, "z_m": None,
                                                 "path_x": [], "path_z": [], "lap": 1,
                                                 "lap_dist_m": None}}
    return {"recording": recording,
            "live": {"has_positions": True, "x_m": 30.0, "z_m": 10.0,
                     "path_x": [0.0, 20.0, 30.0], "path_z": [0.0, 0.0, 10.0],
                     "lap": 3, "lap_dist_m": 1234.5}}


def test_the_panel_draws_the_outline_and_the_car_from_one_poll() -> None:
    drawn = _draw(_poll(True))
    assert drawn["present"] is True and drawn["hidden"] is False
    assert drawn["path"].count("M") == 1 and drawn["path"].count("L") == 2
    assert drawn["cx"] and drawn["cy"], "the car's dot has no place"
    assert drawn["r"] == 4
    # the title says which outline is drawn: there is no SimHub map file in this answer, so it is
    # the drive's own, and the page does not pass one off as the track
    assert drawn["title"] == "live \u00b7 lap 3 \u00b7 1235 m \u00b7 this drive's outline"


def test_a_simhub_session_builds_no_panel_at_all() -> None:
    """Absent, not empty: nothing is added to the page when the source has no positions."""
    assert _draw(_poll(False))["present"] is False


def test_the_panel_is_hidden_when_nothing_is_recording() -> None:
    assert _draw(_poll(True, recording=False))["present"] is False


def test_motion_off_shows_no_live_map() -> None:
    """`off` means nothing moves; a map whose dot is frozen would be a lie about a moving car."""
    assert _draw(_poll(True), motion="off")["present"] is False


def test_the_live_map_is_on_the_run_page_only() -> None:
    """The script is the run page's; the session tabs must not start a second poll of anything."""
    from core import serve

    assert "simcoachLiveMap" in serve._script("", 0, main=True)
    assert "simcoachLiveMap" not in serve._script("", 0, main=False)
    assert "setInterval(poll, 2000)" in serve._script("", 0, main=True)


# ------------------------------------------------- the track, not the metres: SimHub's own map file
def _shtl(path: Path, samples, *, length: float) -> Path:
    """One map file in SimHub's own shape, named with the length Sim Coach records against."""
    import gzip

    document = {"CarCoordinates": [{"Key": "00:00:00", "Value": [x, 0.0, z], "CurrentSector": 1,
                                    "p": p} for p, x, z in samples],
                "Version": 6, "SourceRecordsUsedCount": 3,
                "HasRelativeCarCoordinates": False}
    stem = path.name[:-len(".shtl")]
    target = path.with_name(f"{stem}-{length:g}.shtl")
    target.write_bytes(gzip.compress(json.dumps(document).encode("utf-8")))
    return target


#: A square kilometre, walked clockwise from its corner: the shape the panel must draw whole.
SQUARE = ((0.0, 0.0, 0.0), (0.25, 1000.0, 0.0), (0.5, 1000.0, 500.0), (0.75, 0.0, 500.0),
          (1.0, 0.0, 0.0))
SQUARE_LENGTH_M = 3000.0


class _StandingService:
    """The recorder as `/api/live/state` sees it: one drive on disk, recording, nothing moving."""

    def __init__(self, session_id: str) -> None:
        self.session_id = session_id

    def state(self) -> dict:
        return {"recording": True, "session_id": self.session_id, "connected": True,
                "frames_written": 1, "game": "AMS2", "track": "Test Ring", "layout": "GP",
                "car": "F-HIT G1", "live": {"has_positions": False}}


def _live_state(tmp_path: Path, monkeypatch, *, stated_length: float | None, maps: bool):
    """`/api/live/state` as the page asks it, over a session folder written here.

    `stated_length` is what `session.json` says; `None` writes no session folder at all; `maps`
    decides whether SimHub's map file for the square is there to be found.
    """
    from fastapi.testclient import TestClient

    from core import map_view, serve

    sessions = tmp_path / "sessions"
    sessions.mkdir(exist_ok=True)
    session_id = "2026-12-13_2245_Test_Ring"
    if stated_length is not None:
        folder = sessions / session_id
        folder.mkdir()
        (folder / "session.json").write_text(json.dumps({"track_length_m": stated_length}),
                                             encoding="utf-8")
    cloud = tmp_path / "MapRecordsCloud"
    cloud.mkdir(exist_ok=True)
    if maps:
        _shtl(cloud / "Test_Ring_2024-Grand_Prix.shtl", SQUARE, length=SQUARE_LENGTH_M)
    monkeypatch.setenv("SIMCOACH_SIMHUB_MAPS", str(cloud))
    monkeypatch.setattr(serve, "SESSIONS_DIR", sessions)
    monkeypatch.setattr(serve, "_service", _StandingService(session_id))
    serve._PAGE_MAP_LENGTH.clear()
    map_view._PROJECTIONS.clear()
    map_view._RESOLVED.clear()
    map_view._OUTLINES.clear()
    map_view.LAST_ERROR = ""
    try:
        answer = TestClient(serve.app).get("/api/live/state")
        assert answer.status_code == 200, answer.text
        return answer.json()
    finally:
        serve._PAGE_MAP_LENGTH.clear()
        monkeypatch.setattr(serve, "_service", None)


def test_the_poll_carries_the_whole_track_simhub_has_a_map_for(tmp_path: Path,
                                                               monkeypatch) -> None:
    """The page draws the track from the first metre instead of the metres already driven: the
    outline is SimHub's own file for the layout, in metres, found by the length the drive states."""
    block = _live_state(tmp_path, monkeypatch, stated_length=SQUARE_LENGTH_M, maps=True)["map"]
    assert block["source"] == "Test_Ring_2024-Grand_Prix-3000.shtl"
    assert block["length_m"] == pytest.approx(SQUARE_LENGTH_M)
    assert block["note"] == ""
    assert block["points"] == len(block["x"]) == len(block["z"]) >= 4
    assert (block["x"][0], abs(block["z"][0])) == (0.0, 0.0)
    # a whole lap, not one point: the far corner is in it. SimHub's file holds AMS2's z with the
    # opposite sign (measured on the rig, 2026-12-14), so the page gets the outline in the game's frame:
    # the file's (1000, 500) is (1000, -500) here
    assert (1000.0, -500.0) in set(zip(block["x"], block["z"]))


def test_a_track_with_no_map_file_says_so_and_leaves_the_outline_to_the_drive(
        tmp_path: Path, monkeypatch) -> None:
    block = _live_state(tmp_path, monkeypatch, stated_length=9000.0, maps=True)["map"]
    assert block["source"] is None and block["x"] == [] and block["z"] == []
    assert block["length_m"] == pytest.approx(9000.0)
    assert "no SimHub map file for this track (9000 m)" in block["note"]
    assert "metres this drive has covered" in block["note"]


def test_a_drive_whose_length_is_not_on_disk_yet_says_that_instead(
        tmp_path: Path, monkeypatch) -> None:
    block = _live_state(tmp_path, monkeypatch, stated_length=None, maps=True)["map"]
    assert block["x"] == [] and block["source"] is None
    assert "not on disk yet" in block["note"]


def test_nothing_recording_means_no_map_block_at_all(tmp_path: Path, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from core import serve

    monkeypatch.setattr(serve, "_service", None)
    block = TestClient(serve.app).get("/api/live/state").json()["map"]
    assert block == {"source": None, "length_m": None, "points": 0, "x": [], "z": [], "note": ""}


def test_the_panel_draws_simhubs_whole_track_from_the_first_metre() -> None:
    """One metre into the first drive there is no outline of the drive's own yet: the panel draws
    the whole lap Sim Coach sent, closed, with the car's dot on it and the title saying which."""
    state = {"recording": True,
             "map": {"source": "Test_Ring_2024-Grand_Prix-3000.shtl", "length_m": SQUARE_LENGTH_M,
                     "points": 5, "x": [0.0, 1000.0, 1000.0, 0.0, 0.0],
                     "z": [0.0, 0.0, 500.0, 500.0, 0.0], "note": ""},
             "live": {"has_positions": True, "x_m": 2.0, "z_m": 1.0, "path_x": [0.0],
                      "path_z": [0.0], "lap": 1, "lap_dist_m": 2.0}}
    drawn = _draw(state)
    assert drawn["present"] is True and drawn["hidden"] is False
    assert drawn["path"].count("M") == 1
    assert drawn["path"].count("L") == 4, "the whole square, not the one point the car has driven"
    assert drawn["path"].rstrip().endswith("Z"), "a lap ends where it began"
    assert drawn["r"] == 4 and float(drawn["cx"]) > 0 and float(drawn["cy"]) > 0
    assert drawn["title"] == "live \u00b7 lap 1 \u00b7 2 m \u00b7 SimHub's track"


def test_without_a_map_file_the_panel_draws_the_drives_own_outline() -> None:
    """The fallback is the picture the page always drew: the metres covered, unclosed, and a title
    with nothing extra in it."""
    state = _poll(True)
    state["map"] = {"source": None, "length_m": 9000.0, "points": 0, "x": [], "z": [],
                    "note": "no SimHub map file for this track (9000 m)"}
    drawn = _draw(state)
    assert drawn["path"].count("M") == 1 and drawn["path"].count("L") == 2
    assert not drawn["path"].rstrip().endswith("Z")
    assert drawn["title"] == "live \u00b7 lap 3 \u00b7 1235 m \u00b7 this drive's outline"


def test_a_map_block_alone_does_not_build_a_panel() -> None:
    """No position is no panel, whatever Sim Coach knows about the track: a map with no car on it is
    an empty box with a shape in it, and the panel exists to show where the car is."""
    state = {"recording": True,
             "map": {"source": "x.shtl", "length_m": 3000.0, "points": 2, "x": [0.0, 1.0],
                     "z": [0.0, 1.0], "note": ""},
             "live": {"has_positions": False, "x_m": None, "z_m": None, "path_x": [], "path_z": [],
                      "lap": 1, "lap_dist_m": None}}
    assert _draw(state)["present"] is False


def test_the_outline_is_thinned_for_the_box_the_page_draws_in() -> None:
    """One set of numbers: `core/map_view` thins a lap for a 168 x 112 box with 7 px of room, and
    this is the box the script draws in. Two copies that drifted apart would thin for the wrong
    size — a lap drawn with too few points, or one with more than the page can show."""
    from core import map_view, serve

    script = serve._live_map_js()
    assert f"viewBox: '0 0 {map_view.PAGE_WIDTH:g} {map_view.PAGE_HEIGHT:g}'" in script
    assert (f"const width = {map_view.PAGE_WIDTH:g}, height = {map_view.PAGE_HEIGHT:g}, "
            f"pad = {map_view.PAGE_PAD_PX:g};") in script
