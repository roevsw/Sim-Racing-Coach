"""G21 item 3 — the linked cursor: one distance, the graph and the track map.

The driver asked for a cursor that is linked both ways: hovering a graph shows the same place on the
track map, hovering the map moves the graph cursor, a click pins it, Escape (or a click elsewhere)
lets it go — and the page is never reloaded to do it.

The Graphs tab carries both surfaces (the charts and the G5d pop-up map of the circuit); the Lines
tab carries the map and its gain map. What has to be shared is the **distance**, so that is the one
piece this file tests on its own (`window.simcoachCursor`): every surface subscribes, the pin is
remembered per session so the Lines map opens where the graph was left, and `off` in the motion
switch stops the cursor following the pointer (the moving part) while a click still shows the map.

The arithmetic that puts the dot on the line — the map's own projection and its inverse — is run in
`quickjs` against the payload the page really ships.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from ingest.synthetic import SyntheticTrack, write_session

TABS = ("report", "graphs", "lines", "session")


@pytest.fixture(scope="module")
def session_folder(tmp_path_factory) -> Path:
    base = tmp_path_factory.mktemp("cursor")
    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=12, corner_radius_m=20.0)
    return write_session(base, track, laps=3, spin_lap=1, hz=30.0)


@pytest.fixture
def client(session_folder, monkeypatch):
    from fastapi.testclient import TestClient

    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", session_folder.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    return TestClient(serve.app)


def _page(client, session_folder, tab: str) -> str:
    response = client.get(f"/session/{session_folder.name}?tab={tab}")
    assert response.status_code == 200
    return response.text


# ------------------------------------------------------------------ the one shared distance
STUB = r"""
// a browser-shaped stub: `window` is the global object, so `window.simcoachCursor` is reachable as
// `simcoachCursor`, exactly as in the page
var window = globalThis;
var MOTION = 'full';
var REDUCED = false;
var STORE = {};
var localStorage = {
  getItem: function (name) { return STORE[name] === undefined ? null : STORE[name]; },
  setItem: function (name, value) { STORE[name] = String(value); }
};
var location = {pathname: '/session/2026-12-01_1200_ams2_test-ring_formula-hitech-gen1-model3',
                search: '?tab=graphs'};
var document = {
  documentElement: {getAttribute: function (name) {
    return name === 'data-motion' ? MOTION : null;
  }}
};
window.matchMedia = function (query) { return {matches: REDUCED, media: query}; };
var SEEN = [];
function record() {
  window.simcoachCursor.onChange(function (distance, from, pinned) {
    SEEN.push({d: distance, from: from, pinned: pinned});
  });
}
function seen() { return JSON.stringify(SEEN); }
"""


def _cursor(*, motion: str = "full", reduced: bool = False, store: dict | None = None,
            pathname: str | None = None):
    quickjs = pytest.importorskip("quickjs")
    from core.serve import _motion_ask_js
    from core.serve_tabs import _cursor_js

    context = quickjs.Context()
    context.eval(STUB)
    context.eval("MOTION = %s; REDUCED = %s;" % (json.dumps(motion), "true" if reduced else "false"))
    if store:
        for name, value in store.items():
            context.eval("STORE[%s] = %s;" % (json.dumps(name), json.dumps(str(value))))
    if pathname:
        context.eval("location.pathname = %s;" % json.dumps(pathname))
    context.eval(_motion_ask_js())
    context.eval(_cursor_js())
    context.eval("record();")
    return context


def _seen(context) -> list[dict]:
    return json.loads(str(context.eval("seen()")))


def test_a_moved_cursor_reaches_every_surface_once() -> None:
    context = _cursor()
    context.eval("simcoachCursor.set(1200, 'chart');")
    context.eval("simcoachCursor.set(1200, 'chart');")          # the same metre: no second drawing
    context.eval("simcoachCursor.set(1210, 'chart');")
    assert _seen(context) == [{"d": 1200, "from": "chart", "pinned": False},
                              {"d": 1210, "from": "chart", "pinned": False}]


def test_the_other_direction_arrives_with_its_own_name() -> None:
    context = _cursor()
    context.eval("simcoachCursor.set(800, 'map');")
    assert _seen(context)[-1]["from"] == "map"
    assert context.eval("simcoachCursor.state().distance") == 800


def test_a_click_pins_and_remembers_the_distance_for_this_session() -> None:
    context = _cursor()
    context.eval("simcoachCursor.pin(1500, 'chart');")
    context.eval("simcoachCursor.pin(1520, 'map');")
    assert context.eval("simcoachCursor.state().pinned") is True
    key = "simcoach.cursor.2026-12-01_1200_ams2_test-ring_formula-hitech-gen1-model3"
    assert context.eval("STORE[%s]" % json.dumps(key)) == "1520"
    assert _seen(context)[-1] == {"d": 1520, "from": "map", "pinned": True}


def test_the_pinned_distance_is_where_the_other_tab_opens() -> None:
    """A pin made on Graphs is the distance the Lines map restores — the link across the two tabs."""
    key = "simcoach.cursor.2026-12-01_1200_ams2_test-ring_formula-hitech-gen1-model3"
    lines = _cursor(store={key: "2420"}, pathname="/session/"
                    "2026-12-01_1200_ams2_test-ring_formula-hitech-gen1-model3")
    assert lines.eval("simcoachCursor.restore()") == 2420


def test_escape_releases_it_and_says_so() -> None:
    context = _cursor()
    context.eval("simcoachCursor.pin(900, 'lineview');")
    context.eval("simcoachCursor.release();")
    assert context.eval("simcoachCursor.state().pinned") is False
    assert _seen(context)[-1] == {"d": 900, "from": "release", "pinned": False}


def test_off_stops_the_cursor_following_but_a_click_still_shows_the_map() -> None:
    """`off` means nothing moves; the click that pins the map is the driver's own action, not motion."""
    context = _cursor(motion="off")
    context.eval("simcoachCursor.set(1000, 'chart');")
    assert _seen(context) == []
    context.eval("simcoachCursor.pin(1000, 'chart');")
    assert len(_seen(context)) == 1


def test_calm_and_a_reduced_motion_window_keep_the_cursor() -> None:
    """The linked cursor is one of the four that teach, so calm keeps it — and reduce is at least calm."""
    for motion, reduced in (("calm", False), ("full", True), ("calm", True)):
        context = _cursor(motion=motion, reduced=reduced)
        context.eval("simcoachCursor.set(1000, 'chart');")
        assert len(_seen(context)) == 1, (motion, reduced)


# ------------------------------------------------------------------ the arithmetic of the dot
GEOMETRY = ("const MAPBOX", "function drawMiniMap")


def _geometry(payload: dict | None = None):
    """The pop-up map's projection and its inverse (x/z → pixels, pixels → distance), executed."""
    quickjs = pytest.importorskip("quickjs")
    from core import serve_tabs

    script = serve_tabs._GRAPH_JS
    block = script[script.index(GEOMETRY[0]):script.index(GEOMETRY[1])]
    assert "function mapFrame" in block and "function mapDistanceAt" in block
    context = quickjs.Context()
    context.eval("var DATA = {map: %s, from_m: 0, to_m: 4300};"
                 % json.dumps(payload or _ring_map()))
    context.eval(block)
    return context


def _ring_map(points: int = 120, radius: float = 300.0) -> dict:
    xs, zs, ds = [], [], []
    for index in range(points):
        angle = index / points * 2 * math.pi
        xs.append(round(radius * math.cos(angle), 1))
        zs.append(round(radius * math.sin(angle), 1))
        ds.append(round(index / points * 4300.0, 1))
    return {"x": xs, "z": zs, "distance": ds}


def test_a_distance_becomes_a_point_on_the_line_and_comes_back() -> None:
    """The two directions are the same arithmetic: a point put on a sample comes back as it went.

    A distance between two samples comes back as the nearer sample's — that is what a dot on a
    polyline is, and the error can never be more than half the sample spacing.
    """
    payload = _ring_map()
    context = _geometry(payload)
    round_trip = ("(function (d) { const f = mapFrame(); const p = mapPointAt(f, d);"
                  " return mapDistanceAt(f, p.x, p.y); })")
    for index in (0, 17, 60, 119):
        distance = payload["distance"][index]
        assert context.eval(round_trip + "(%r)" % distance) == pytest.approx(distance, abs=0.05)
    spacing = payload["distance"][1] - payload["distance"][0]
    for distance in (700.0, 2150.0, 4200.0):
        assert context.eval(round_trip + "(%r)" % distance) == pytest.approx(distance,
                                                                           abs=spacing / 2 + 0.05)


def test_every_dot_lands_inside_the_little_map() -> None:
    context = _geometry()
    inside = context.eval(
        "(function () { const f = mapFrame(); let ok = true;"
        " for (let d = 0; d <= 4300; d += 25) { const p = mapPointAt(f, d);"
        " if (!p || p.x < 0 || p.x > 190 || p.y < 0 || p.y > 130) ok = false; }"
        " return ok; })()")
    assert inside is True


def test_a_pointer_half_way_round_the_map_is_half_way_round_the_lap() -> None:
    context = _geometry()
    middle = context.eval(
        "(function () { const f = mapFrame(); const p = mapPointAt(f, 2150);"
        " return mapDistanceAt(f, p.x, p.y); })()")
    assert 2050 <= middle <= 2250


def test_a_session_without_positions_falls_back_to_the_distance_strip() -> None:
    """SimHub (no x/z): there is no line to put a dot on, so the map is the straight strip (G5d)."""
    context = _geometry({"x": [], "z": [], "distance": []})
    assert context.eval("mapFrame() === null") is True


# ------------------------------------------------------------------ the Lines tab's dot
LINES_STUB = r"""
function Node(tag) {
  this.tag = tag; this.children = []; this.attrs = {}; this.textContent = '';
}
Node.prototype.setAttribute = function (name, value) { this.attrs[name] = value; };
Node.prototype.appendChild = function (child) {
  child.parentNode = this;                 // a real DOM has it; `drawCursorDot` replaces the old dot
  this.children.push(child);
  return child;
};
Node.prototype.removeChild = function (child) {
  const at = this.children.indexOf(child);
  if (at >= 0) this.children.splice(at, 1);
  return child;
};
Node.prototype.querySelector = function (selector) {
  const name = selector.replace('.', '');
  for (const child of this.children) if (child.attrs.class === name) return child;
  return null;
};
var map = new Node('svg');
var document = {
  createElementNS: function (ns, tag) { return new Node(tag); },
  getElementById: function (id) { return id === 'lineview' ? map : null; },
  addEventListener: function () {}
};
function dots() {
  return JSON.stringify(map.children.filter(function (node) {
    return node.attrs.class === 'cursor-dot';
  }).map(function (node) {
    return {cx: node.children[0].attrs.cx, cy: node.children[0].attrs.cy,
            title: node.children[2].textContent};
  }));
}
"""


def _lines(payload: dict):
    quickjs = pytest.importorskip("quickjs")
    from core import serve_tabs

    script = serve_tabs._lines_script()
    start = script.index("function boundsOf")
    end = script.index("function setView")
    context = quickjs.Context()
    context.eval(LINES_STUB)
    context.eval("var LINES = %s; var VIEW = null; var info = new Node('div');"
                 % json.dumps(payload))
    context.eval(script[start:end])
    return context


def _lines_payload(client, session_folder) -> dict:
    import re

    page = _page(client, session_folder, "lines")
    match = re.search(r"const LINES = (\{.*?\});", page, re.S)
    assert match, "the Lines tab carries no payload"
    return json.loads(match.group(1))


def test_the_dot_sits_on_the_reference_line_at_the_pinned_distance(client, session_folder) -> None:
    payload = _lines_payload(client, session_folder)
    assert payload["laps"] and payload["reference"] is not None
    context = _lines(payload)
    context.eval("drawCursorDot(1500);")
    drawn = json.loads(str(context.eval("dots()")))
    assert len(drawn) == 1, drawn
    assert drawn[0]["title"] == "1500 m"
    # the dot is the reference lap's own sample: compute the same place in Python
    lap = next(item for item in payload["laps"] if item["number"] == payload["reference"])
    index = min(range(len(lap["distance_m"])), key=lambda i: abs(lap["distance_m"][i] - 1500))
    view = context.eval("JSON.stringify(VIEW)")
    import json as _json

    camera = _json.loads(str(view))
    scale = min(944 / camera["w"], 496 / camera["h"])
    ox = 10 + (960 - camera["w"] * scale) / 2
    oy = 10 + (500 - camera["h"] * scale) / 2
    assert drawn[0]["cx"] == pytest.approx(ox + (lap["x_m"][index] - camera["x"]) * scale, abs=0.01)
    assert drawn[0]["cy"] == pytest.approx(oy + (lap["z_m"][index] - camera["z"]) * scale, abs=0.01)


def test_moving_the_cursor_moves_the_dot_instead_of_piling_them_up(client, session_folder) -> None:
    context = _lines(_lines_payload(client, session_folder))
    for distance in (200, 400, 600, 800):
        context.eval("drawCursorDot(%d);" % distance)
    assert len(json.loads(str(context.eval("dots()")))) == 1
    context.eval("drawCursorDot(null);")
    assert json.loads(str(context.eval("dots()"))) == []


# ------------------------------------------------------------------ what the pages ship
def test_the_graphs_tab_links_its_charts_to_the_map(client, session_folder) -> None:
    page = _page(client, session_folder, "graphs")
    assert "window.simcoachCursor" in page
    # the chart publishes, the map draws, the map publishes, the charts follow
    assert "simcoachCursor.set(distance, 'chart')" in page
    assert "simcoachCursor.set(distance, 'map')" in page
    assert "simcoachCursor.pin(distance, 'chart')" in page
    assert "drawCursor(fractionOf(distance))" in page
    # the pointer over the pinned map is the map's business, not the charts'
    assert "popup.classList.contains('pinned') && popup.contains(event.target)" in page
    # a pinned map takes the pointer, and Escape or a click away lets it go
    assert "#minimap.pinned" in page
    assert "simcoachCursor.release()" in page
    assert "event.key === 'Escape'" in page
    # ...and it opens where the driver left it
    assert "simcoachCursor.restore()" in page


def test_the_lines_tab_puts_the_cursor_on_the_line(client, session_folder) -> None:
    page = _page(client, session_folder, "lines")
    assert "window.simcoachCursor" in page
    assert "function drawCursorDot" in page
    assert "simcoachCursor.set(nearestPublished, 'lineview')" in page
    assert "simcoachCursor.pin(lap.distance_m[best], 'lineview')" in page
    assert "simcoachCursor.set(at, 'gain')" in page, "the gain map does not feed the one cursor"
    assert "simcoachCursor.restore()" in page


def test_the_two_tabs_that_have_nothing_to_link_carry_no_cursor_script(client, session_folder) -> None:
    """Report and Session are untouched by this item: no cursor module, no map, no listener."""
    for tab in ("report", "session"):
        page = _page(client, session_folder, tab)
        assert "simcoachCursor" not in page, tab
