"""G21's other ten — the Graphs/Lines animations: the gain map sweeps, the traces draw in, the ★.

The driver's list (FIX-LIST G21, 2026-12-01) for the Graphs and Lines tabs, and what each is:

* **(2) the gain map sweeps round from the start line, once.** The Lines tab's coloured map, the
  second of the four animations Calm keeps: it asks `gainmap` with `teaches: true`, so `calm` runs it,
  `off` does not, and `prefers-reduced-motion` runs it and nothing else;
* **(7) the Graphs traces draw left to right, in about a second.** Decoration, so `full` only: it asks
  `traces` and `calm` refuses it;
* **(4) the ★ glint on the Graphs/Lines legend.** The star the server prints for the lap to chase
  (G25) wears the switch's `.glint` class; the glint itself is the shared stylesheet's, so this file
  pins the class and the words around it, not the animation.

The contract this release is the same for all ten, and it is what most of these tests are about: an
animation is an **entrance**. With the switch off, with `calm` and no name of yours, and with reduced
motion, the page is exactly what it is today — complete, at once, the same numbers — and when it does
run its last frame lands on today's drawing with nothing of the entrance left behind.

What is pinned:

* **the switch is asked, by name, on the page that animates**: `('traces', false)` on Graphs,
  `('gainmap', true)` on Lines, each in the tab body's own `<script>` and not in the page's frame, and
  neither page asks for the other's;
* **the still drawing is complete before any frame**: at load — before a frame is drawn, which is all
  the first paint can show — nothing is hidden, and the gain map's corner names are already there;
* **the first frame is not the last**: every run is hidden at the first frame and the map is drawn in
  driven order, the run at the start line well before the run at the end of the lap; every trace is
  hidden at the left end;
* **the last frame is the still drawing, attribute for attribute**: the same paths, in the same
  order, with the same `d`, stroke, width, dash pattern and corner names as the page drawn with the
  switch off, and no `stroke-dashoffset` left anywhere;
* **it is once per page load**: a second drawing (a zoom, another lap's button) is never animated,
  and one that arrives while the entrance runs takes the entrance away rather than drawing twice;
* **nothing was added but the one class**: the Graphs and Lines pages with the glint taken out of the
  legend are byte for byte the pages v0.3.12 served, so no colour, shape, size or number moved — the
  driver's own words: *"the graphs are really beautiful, don't break them."*

The executed half needs `quickjs`, a development extra exactly like `tests/test_g18_logo.py`: on the
rig those tests skip and the reading half still runs. A page script that would draw nothing, or a
`const` read before its line, throws inside `eval` here and fails the test rather than the driver.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from core import serve, serve_tabs
from ingest.synthetic import SyntheticTrack, write_session

TABS = ("graphs", "lines")


@pytest.fixture(scope="module")
def folder(tmp_path_factory) -> Path:
    """Three laps of a short ring in position space: the Lines map needs x/z to have anything."""
    base = tmp_path_factory.mktemp("g21m2")
    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=12, corner_radius_m=20.0)
    return write_session(base, track, laps=3, spin_lap=1, hz=30.0)


@pytest.fixture()
def client(folder, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(serve, "SESSIONS_DIR", folder.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    yield TestClient(serve.app)
    serve._REPORT_CACHE.clear()


def _page(client, folder, tab: str) -> str:
    response = client.get(f"/session/{folder.name}?tab={tab}")
    assert response.status_code == 200, f"{tab} -> {response.status_code}"
    return response.text


def _payload(page: str, name: str) -> dict:
    """The JSON a tab embeds for its script: `const LINES = {…};` and friends, in a block of its own.

    The Graphs tab is the exception: its payload is the first two lines of the script that draws the
    charts (`const DATA = …;\nconst COLOURS = …`), so `_data` reads that one.
    """
    found = re.search(r"const " + name + r" = (\{.*?\});</script>", page, re.S)
    assert found, f"the page carries no `const {name}`"
    return json.loads(found.group(1))


def _data(page: str) -> dict:
    """The Graphs tab's payload, which is the head of the chart script rather than a block of its own."""
    found = re.search(r"const DATA = (\{.*?\});\nconst COLOURS = ", page, re.S)
    assert found, "the Graphs page carries no `const DATA`"
    return json.loads(found.group(1))


def _blocks(page: str) -> list[str]:
    return re.findall(r"<script>(.*?)</script>", page, re.S)


def _block_with(page: str, needle: str) -> str:
    """The one `<script>` block of the page that carries `needle`."""
    found = [code for code in _blocks(page) if needle in code]
    assert len(found) == 1, f"{needle!r} is in {len(found)} blocks"
    return found[0]


# ---------------------------------------------------------------- 1. the ask, on the page that animates
def test_the_graphs_page_asks_for_its_traces_in_the_body(client, folder) -> None:
    """`traces` is decoration, so it asks with `teaches: false`: `calm` and `off` refuse it."""
    page = _page(client, folder, "graphs")
    code = _block_with(page, "window.simcoachMotionOn('traces', false)")
    assert "function drawChart(" in code, "the ask is not in the script that draws the charts"
    assert page.index("<div class='tabbody'>") < page.index(code), \
        "the ask reached the page's frame instead of the Graphs body"
    assert "simcoachMotionOn('gainmap'" not in page, "the Graphs page asks for the Lines animation"
    # one drawing per load, and one interval on the page (the two-second poll) as before
    assert page.count("setInterval") == 1, "a second timer reached the Graphs page"


def test_the_lines_page_asks_for_its_gain_map_as_one_that_teaches(client, folder) -> None:
    """`gainmap` is one of the four Calm keeps, so it asks with `teaches: true`."""
    page = _page(client, folder, "lines")
    code = _block_with(page, "window.simcoachMotionOn('gainmap', true)")
    assert "id='gainmap'" in code or "runsOf" in code, "the ask is not in the gain map's own script"
    assert page.index("<div class='tabbody'>") < page.index(code), \
        "the ask reached the page's frame instead of the Lines body"
    assert "simcoachMotionOn('traces'" not in page, "the Lines page asks for the Graphs animation"
    assert page.count("setInterval") == 1, "a second timer reached the Lines page"


def test_the_switches_own_vocabulary_is_the_one_that_was_shipped() -> None:
    """The two names are the ones `_motion_js` already knows: `gainmap` teaches, `traces` does not."""
    from core.serve import _motion_js

    teaching = re.search(r"TEACH = \{([^}]*)\}", _motion_js())
    assert teaching, "the switch no longer lists the four Calm keeps"
    assert "gainmap: true" in teaching.group(1), "the gain map is no longer one of the four"
    assert "traces" not in teaching.group(1), "the traces were added to Calm"


# ------------------------------------------------------------------ 2. the star, and nothing else moved
def test_the_legend_star_wears_the_glint_and_says_the_same_words(client, folder) -> None:
    """G21 item 4: the ★ keeps its lap, its time and its place; it only gains the switch's class."""
    report = serve.analysis_report(folder.name)
    best = report.get("best_lap")
    assert best is not None, "the synthetic session has no lap to chase"
    row = next(lap for lap in report["laps"] if lap["number"] == best)
    assert row.get("valid") and row.get("time_s") is not None, row
    for tab in TABS:
        page = _page(client, folder, tab)
        assert page.count("class='glint'") == 1, f"{tab}: the legend has no glint, or more than one"
        assert f"lap {best} <span class='glint'>★</span>" in page, f"{tab}: the ★ left its lap"
        assert f"<span class='muted'>{float(row['time_s']):.3f} s</span>" in page, \
            f"{tab}: the legend lost the lap's time"
        assert "lap 1 ★" not in page and "★ lap 1" not in page, f"{tab}: the spun lap wears a ★"


def test_the_only_thing_the_two_pages_added_is_the_glint(client, folder, monkeypatch) -> None:
    """Take the class and its span out of the legend and the page is v0.3.12's, byte for byte.

    This is the driver's own condition — *"don't break them"*: no colour, shape, size or number on
    the Graphs and Lines pages may move for this release. The glint is one class in the server's
    markup; what is left when it is taken out is the page that was there before the release.
    """
    before = {tab: _page(client, folder, tab) for tab in TABS}
    legacy = serve_tabs.lap_legend

    def v0312_legend(laps, report):
        return legacy(laps, report).replace(" <span class='glint'>★</span>", " ★")

    monkeypatch.setattr(serve_tabs, "lap_legend", v0312_legend)
    for tab in TABS:
        page = _page(client, folder, tab)
        assert "class='glint'" not in page
        assert page == before[tab].replace(" <span class='glint'>★</span>", " ★"), \
            f"{tab}: something besides the ★ glint changed on the page"


def test_the_still_numbers_of_both_pages_are_the_ones_the_server_computed(client, folder) -> None:
    """The numbers the animation must land on: the payloads and the sentences, exactly."""
    report = serve.analysis_report(folder.name)
    graphs = _page(client, folder, "graphs")
    data = _data(graphs)
    order = [lap["number"] for lap in report["laps"]]
    numbers = [lap["number"] for lap in data["laps"]]
    assert numbers, "the Graphs page drew no lap at all"
    assert numbers == [number for number in order if number in set(numbers)], \
        "the Graphs page draws its laps out of the report's order"
    assert data["reference"] == report["reference_lap"]
    assert data["best"] == report.get("best_lap")
    assert data["charts"] == [list(chart) for chart in serve_tabs.DISTANCE_CHARTS]
    for lap in data["laps"]:
        assert lap["distance_m"][0] == pytest.approx(0.0, abs=1e-6)
        assert lap["distance_m"][-1] == pytest.approx(4_300.0, rel=0.02), lap["number"]
    for name, title, unit, mode in serve_tabs.DISTANCE_CHARTS:
        assert title in graphs, f"the chart {name} lost its title"

    lines = _page(client, folder, "lines")
    gain = _payload(lines, "GAIN")
    assert gain["reference"] == report.get("reference_lap")
    assert gain["window_m"] and gain["scale_s"] and gain["level_s"] is not None
    assert f"over each {float(gain['window_m']):.0f} m:" in lines
    assert f"gained {float(gain['scale_s']):.2f} s or more" in lines
    assert f"level, within {float(gain['level_s']):.2f} s" in lines
    shown = next(lap for lap in gain["laps"] if lap["number"] == gain["lap"])
    total = shown.get("total_s")
    if total is None:
        assert f"lap {shown['number']}: no time at the end of the lap to compare" in lines
    elif abs(total) < 0.005:
        assert f"lap {shown['number']}: level with lap {gain['reference']} at the line" in lines
    else:
        assert (f"lap {shown['number']}: {abs(total):.3f} s "
                f"{'behind' if total > 0 else 'ahead of'} lap {gain['reference']} at the line") in lines


# ------------------------------------------------ 3. executed: the two entrances, in quickjs
#: A browser as far as the Graphs and Lines pages need one: elements with attributes, children,
#: `classList`, a rectangle and listeners, `localStorage` for the switch's setting, and a
#: `requestAnimationFrame` queue the test pumps by hand (`pump(step, count)` answers how many frames
#: it drew). `getTotalLength` is the SVG geometry the entrances measure a line with; it answers a
#: length that grows with the samples the path was drawn from, so no two lines are the same length.
DOM = r"""
var __byId = {};
var __all = [];
var __documentListeners = {};
var __windowListeners = {};
var QUEUE = [];
var NOW = 0;
var REDUCED = false;

function __matches(node, selector) {
  // the selectors the pages use: `tag`, `.class`, `tag.class`, `[data-x]`
  var rest = selector, tag = null, classes = [], attrs = [];
  var m = rest.match(/^[a-zA-Z]+/);
  if (m) { tag = m[0]; rest = rest.slice(tag.length); }
  classes = (rest.match(/\.[\w-]+/g) || []).map(function (name) { return name.slice(1); });
  attrs = (rest.match(/\[data-[\w-]+\]/g) || []).map(function (name) { return name.slice(6, -1); });
  if (tag && node.tagName !== tag) return false;
  var own = String(node.className || node.attrs['class'] || '').split(/\s+/);
  for (var i = 0; i < classes.length; i++) if (own.indexOf(classes[i]) < 0) return false;
  for (var j = 0; j < attrs.length; j++) {
    var key = attrs[j].replace('data-', '').replace(/-(\w)/g, function (s, x) { return x.toUpperCase(); });
    if (node.dataset[attrs[j]] === undefined && node.dataset[key] === undefined) return false;
  }
  return true;
}
function __descendants(node, out) {
  for (var i = 0; i < node.children.length; i++) {
    out.push(node.children[i]);
    __descendants(node.children[i], out);
  }
  return out;
}
function __el(tag) {
  var node = {
    tagName: tag, attrs: {}, children: [], style: {}, dataset: {}, hidden: false,
    className: '', id: '', title: '', parentNode: null,
    _text: '', _html: '', _listeners: {},
    classList: {
      add: function (name) {
        var own = String(node.className || '').split(/\s+/).filter(Boolean);
        if (own.indexOf(name) < 0) own.push(name);
        node.className = own.join(' ');
      },
      remove: function (name) {
        node.className = String(node.className || '').split(/\s+/)
          .filter(function (item) { return item && item !== name; }).join(' ');
      },
      toggle: function (name, on) {
        var has = String(node.className || '').split(/\s+/).indexOf(name) >= 0;
        var want = (on === undefined) ? !has : !!on;
        if (want) node.classList.add(name); else node.classList.remove(name);
        return want;
      },
      contains: function (name) {
        return String(node.className || '').split(/\s+/).indexOf(name) >= 0;
      }
    },
    setAttribute: function (key, value) {
      this.attrs[key] = String(value);
      if (key === 'class') this.className = String(value);
      if (key === 'id') this.id = String(value);
    },
    getAttribute: function (key) { return this.attrs[key] === undefined ? null : this.attrs[key]; },
    removeAttribute: function (key) { delete this.attrs[key]; },
    appendChild: function (child) { child.parentNode = this; this.children.push(child); return child; },
    removeChild: function (child) {
      var at = this.children.indexOf(child);
      if (at >= 0) this.children.splice(at, 1);
      return child;
    },
    remove: function () { if (this.parentNode) this.parentNode.removeChild(this); },
    contains: function (other) { return other === this || __descendants(this, []).indexOf(other) >= 0; },
    querySelector: function (selector) {
      var found = __descendants(this, []).filter(function (node) { return __matches(node, selector); });
      return found.length ? found[0] : null;
    },
    querySelectorAll: function (selector) {
      return __descendants(this, []).filter(function (node) { return __matches(node, selector); });
    },
    addEventListener: function (type, handler) {
      (this._listeners[type] = this._listeners[type] || []).push(handler);
    },
    getBoundingClientRect: function () {
      return {left: 0, top: 0, width: 980, height: 520, right: 980, bottom: 520};
    },
    getTotalLength: function () {
      return 10 * ((String(this.attrs.d || '').match(/[ML]/g) || []).length || 1);
    },
    clientWidth: 980, clientHeight: 520,
    set innerHTML(value) { this.children = []; this._html = String(value); },
    get innerHTML() { return this._html; },
    set textContent(value) { this._text = String(value); },
    get textContent() { return this._text; }
  };
  __all.push(node);
  return node;
}
var document = {
  hidden: false,
  documentElement: __el('html'),
  body: __el('body'),
  getElementById: function (id) {
    if (!__byId[id]) { __byId[id] = __el('div'); __byId[id].id = id; }
    return __byId[id];
  },
  createElement: function (tag) { return __el(tag); },
  createElementNS: function (ns, tag) { var node = __el(tag); node.ns = ns; return node; },
  querySelectorAll: function (selector) {
    return __all.filter(function (node) { return __matches(node, selector); });
  },
  addEventListener: function (type, handler) {
    (__documentListeners[type] = __documentListeners[type] || []).push(handler);
  },
  removeEventListener: function () {},
  dispatchEvent: function () { return true; }
};
var window = globalThis;
window.document = document;
window.addEventListener = function (type, handler) {
  (__windowListeners[type] = __windowListeners[type] || []).push(handler);
};
window.matchMedia = function (query) {
  return {matches: REDUCED, media: query, addEventListener: function () {}};
};
window.setTimeout = function () { return 0; };
window.clearTimeout = function () {};
window.setInterval = function () { return 0; };
window.clearInterval = function () {};
window.requestAnimationFrame = function (callback) { QUEUE.push(callback); return QUEUE.length; };
window.cancelAnimationFrame = function (handle) { QUEUE[handle - 1] = null; };
function queued() { return QUEUE.filter(Boolean).length; }
function pump(step, count) {
  // one frame at a time, in the order the page asked for them, at `step` ms apart
  var ran = 0;
  for (var i = 0; i < count; i += 1) {
    var pending = null;
    for (var k = 0; k < QUEUE.length; k += 1) { if (QUEUE[k]) { pending = QUEUE[k]; QUEUE[k] = null; break; } }
    if (!pending) break;
    NOW += step;
    pending(NOW);
    ran += 1;
  }
  return ran;
}
var localStorage = {
  _s: {},
  getItem: function (key) { return this._s[key] === undefined ? null : this._s[key]; },
  setItem: function (key, value) { this._s[key] = String(value); }
};
window.localStorage = localStorage;
function getComputedStyle() { return {getPropertyValue: function () { return ''; }}; }
var location = {href: '', search: '', pathname: '/session/x', reload: function () {}};
window.location = location;
function URLSearchParams(search) { this._map = {}; }
URLSearchParams.prototype.get = function () { return null; };
URLSearchParams.prototype.has = function () { return false; };
window.URLSearchParams = URLSearchParams;
var navigator = {userAgent: 'quickjs'};
window.navigator = navigator;
function CustomEvent(type, options) { this.type = type; this.detail = (options || {}).detail; }
window.CustomEvent = CustomEvent;
function __fire(target, type, extra) {
  var event = {type: type, currentTarget: target, key: '', clientX: 0, clientY: 0, button: 0,
               preventDefault: function () {}, stopPropagation: function () {}};
  for (var key in (extra || {})) event[key] = extra[key];
  var listeners = (target._listeners && target._listeners[type]) || [];
  for (var i = 0; i < listeners.length; i += 1) listeners[i](event);
  var documented = __documentListeners[type] || [];
  for (var j = 0; j < documented.length; j += 1) documented[j](event);
  return true;
}
// the nesting the served HTML declares, as far as the scripts read it
document.getElementById('bothost').appendChild(document.getElementById('charts'));
document.getElementById('bothost').appendChild(document.getElementById('tooltip'));
document.getElementById('bothost').appendChild(document.getElementById('minimap'));
document.getElementById('bothost').appendChild(document.getElementById('readout'));
document.getElementById('bothost').appendChild(document.getElementById('axisnames'));
"""

#: What the two drawings are, attribute by attribute, for the comparison of the last frame with the
#: page drawn under `off`. `dash`/`offset` are `null` when the attribute is not there at all.
_READ_GAIN = (
    "(function () { var out = []; var map = document.getElementById('gainmap');"
    " for (var i = 0; i < map.children.length; i += 1) { var node = map.children[i];"
    " out.push({tag: node.tagName, d: node.attrs.d || '', stroke: node.attrs.stroke || '',"
    " width: node.attrs['stroke-width'] || '', opacity: node.attrs.opacity || '',"
    " text: node.textContent || '',"
    " dash: node.attrs['stroke-dasharray'] === undefined ? null : node.attrs['stroke-dasharray'],"
    " offset: node.attrs['stroke-dashoffset'] === undefined ? null : node.attrs['stroke-dashoffset']}); }"
    " return JSON.stringify(out); })()")
_READ_CHARTS = (
    "(function () { var out = []; var host = document.getElementById('charts');"
    " function walk(node) { for (var i = 0; i < node.children.length; i += 1) { var kid = node.children[i];"
    " if (kid.tagName === 'path') { out.push({d: kid.attrs.d || '', stroke: kid.attrs.stroke || '',"
    " width: kid.attrs['stroke-width'] || '', fill: kid.attrs.fill || '',"
    " dash: kid.attrs['stroke-dasharray'] === undefined ? null : kid.attrs['stroke-dasharray'],"
    " offset: kid.attrs['stroke-dashoffset'] === undefined ? null : kid.attrs['stroke-dashoffset']}); }"
    " walk(kid); } } walk(host); return JSON.stringify(out); })()")


def _run(page: str, mode: str = "full", hidden: bool = False, ready: bool = False,
         reduced: bool = False):
    """Load one served page into the stub browser, every `<script>` in the order the browser loads.

    `mode` is the driver's setting, put in the browser's storage before the page's head script reads
    it; `ready` fires `DOMContentLoaded`, which is where the Graphs tab draws; `hidden` makes it a
    window that is not on screen; `reduced` is the operating system's `prefers-reduced-motion: reduce`.
    Nothing is pumped: the caller pumps the frame queue by hand.
    """
    quickjs = pytest.importorskip("quickjs")
    context = quickjs.Context()
    context.eval(DOM)
    context.eval("localStorage.setItem('simcoach.motion', '%s');" % mode)
    context.eval("document.hidden = %s;" % ("true" if hidden else "false"))
    context.eval("REDUCED = %s;" % ("true" if reduced else "false"))
    for block in re.findall(r"<script>(.*?)</script>", page, re.S):
        context.eval(block)
    if ready:
        context.eval("__fire(document, 'DOMContentLoaded', {});")
    return context


def _gain(context) -> list[dict]:
    return json.loads(str(context.eval(_READ_GAIN)))


def _charts(context) -> list[dict]:
    return json.loads(str(context.eval(_READ_CHARTS)))


def _length(row: dict) -> float:
    return float(str(row["dash"]).split()[0])


def _fractions(rows: list[dict]) -> list[float]:
    """How much of each line is on the page: 0 is still to draw, 1 is drawn whole."""
    out = []
    for row in rows:
        if row["offset"] is None:
            out.append(1.0)
        else:
            out.append(1.0 - float(row["offset"]) / _length(row))
    return out


# ---------------------------------------------------------------------- the gain map, item (2)
def test_the_gain_map_is_whole_before_the_first_frame_and_then_sweeps(client, folder) -> None:
    """An entrance, never the drawing: the map is complete at load, and the sweep starts after it.

    Whatever the first paint could show is the whole map — that is what makes `off`, `calm` without
    the name and reduced motion the page as it is today. The frame the script asks for is where the
    switch is read, and only then does a run disappear to be drawn again.
    """
    page = _page(client, folder, "lines")
    still = _run(page, "off")
    still_map = _gain(still)
    runs = [row for row in still_map if row["tag"] == "path"]
    names = [row for row in still_map if row["tag"] == "text"]
    assert runs, "the still map has no coloured run on it"
    assert names, "the still map has no corner name on it — nothing to lose on the way"
    assert all(row["offset"] is None and row["dash"] is None for row in runs)

    context = _run(page, "full")
    assert _gain(context) == still_map, "the map is not the whole map before the entrance starts"

    context = _run(page, "full")
    context.eval("pump(40, 1)")
    first = [row for row in _gain(context) if row["tag"] == "path"]
    assert len(first) == len(runs), "the first frame lost runs instead of hiding them"
    assert all(row["offset"] is not None for row in first), "a run was left drawn on the first frame"
    assert all(float(row["offset"]) == _length(row) for row in first)
    assert _fractions(first) == [0.0] * len(first), "the first frame already shows part of the map"

    context.eval("pump(40, 4)")
    middle = [row for row in _gain(context) if row["tag"] == "path"]
    fractions = _fractions(middle)
    assert 0 < sum(fractions) < len(fractions), \
        f"the sweep is not mid-way 200 ms in: {sum(fractions):.2f} of {len(fractions)} runs"
    assert fractions == sorted(fractions, reverse=True), \
        "the runs are not drawn in the order the lap was driven"
    if len(fractions) > 1:
        assert fractions[-1] < fractions[0], \
            "the run at the end of the lap was drawn before the run at the start line"

    context.eval("pump(40, 300)")
    assert _gain(context) == still_map, "the sweep did not land on the whole map"
    assert context.eval("queued()") == 0, "the sweep kept asking for frames after its last one"


def test_with_the_switch_off_the_gain_map_is_complete_at_once(client, folder) -> None:
    """`off` moves nothing: the map is the still map at load, after the asking frame, and for ever."""
    page = _page(client, folder, "lines")
    still_map = _gain(_run(page, "off"))
    context = _run(page, "off")
    assert _gain(context) == still_map, "the map is not complete before the switch was even read"
    context.eval("pump(40, 6)")
    assert _gain(context) == still_map, "a frame of the entrance ran under `off`"
    assert context.eval("queued()") == 0


def test_calm_keeps_the_gain_map_because_it_teaches(client, folder) -> None:
    """`gainmap` is one of the four: `calm` runs it exactly as `full` does."""
    page = _page(client, folder, "lines")
    still_map = _gain(_run(page, "off"))
    context = _run(page, "calm")
    context.eval("pump(40, 1)")
    hidden = [row for row in _gain(context) if row["tag"] == "path" and row["offset"] is not None]
    assert hidden, "the gain map did not sweep under `calm`, and it is one of the four that teach"
    context.eval("pump(40, 300)")
    assert _gain(context) == still_map


def test_a_redraw_of_the_gain_map_is_never_animated(client, folder) -> None:
    """Once per page load: the driver's zoom (the line view pushes its camera here) is the page."""
    page = _page(client, folder, "lines")
    still_map = _gain(_run(page, "off"))
    context = _run(page, "full")
    context.eval("pump(40, 300)")
    assert _gain(context) == still_map
    context.eval("if (window.gainSync) window.gainSync([0, 0, 4300, 4300]);")
    assert not any(row["offset"] is not None for row in _gain(context)), "a redraw was animated"
    assert context.eval("queued()") == 0

    context = _run(page, "full")
    context.eval("pump(40, 3)")
    context.eval("if (window.gainSync) window.gainSync([0, 0, 4300, 4300]);")
    assert not any(row["offset"] is not None for row in _gain(context)), \
        "a redraw while the sweep ran kept its borrowed attributes"
    assert context.eval("queued()") == 0, "the sweep kept asking for frames after the redraw"


def test_reduced_motion_buys_no_more_than_calm(client, folder) -> None:
    """`reduce` in `full` is the four that teach: the gain map runs, the traces do not."""
    lines = _page(client, folder, "lines")
    still_map = _gain(_run(lines, "off"))
    context = _run(lines, "full", reduced=True)
    context.eval("pump(40, 1)")
    assert [row for row in _gain(context) if row["tag"] == "path" and row["offset"] is not None], \
        "the gain map was stilled by reduced motion, and it is one of the four that teach"
    context.eval("pump(40, 300)")
    assert _gain(context) == still_map

    graphs = _page(client, folder, "graphs")
    still_charts = _charts(_run(graphs, "off", ready=True))
    context = _run(graphs, "full", reduced=True, ready=True)
    assert _charts(context) == still_charts, "reduced motion did not still the traces"
    assert context.eval("queued()") == 0, "reduced motion asked for a frame"


def test_a_window_that_is_not_on_screen_gets_no_sweep(client, folder) -> None:
    """Nothing asks for a frame while the page is hidden, so nothing has to be put back."""
    page = _page(client, folder, "lines")
    still_map = _gain(_run(page, "off"))
    context = _run(page, "full", hidden=True)
    assert context.eval("queued()") == 0, "a hidden page asked for a frame"
    assert _gain(context) == still_map


# ------------------------------------------------------------------------ the traces, item (7)
def test_the_traces_draw_from_the_left_and_land_on_the_still_charts(client, folder) -> None:
    """Every trace is hidden at its left end and the last frame is the drawing of the still page."""
    page = _page(client, folder, "graphs")
    still = _run(page, "off", ready=True)
    still_charts = _charts(still)
    traces = [row for row in still_charts if row["stroke"] not in ("", "none")]
    assert len(traces) >= 6, f"the still page drew {len(traces)} traces, so there is nothing to draw in"
    assert all(row["offset"] is None for row in still_charts)

    context = _run(page, "full", ready=True)
    first = _charts(context)
    assert len(first) == len(still_charts), "the entrance is not on the same drawing as the still page"
    [row for row in first if row["stroke"] not in ("", "none")]
    hidden = [row for row in first if row["offset"] is not None]
    assert hidden, "nothing was hidden, so nothing draws in"
    assert all(row["stroke"] not in ("", "none") for row in hidden), \
        "the brake band (a fill, not a trace) was hidden: the drawing must not be half a chart"
    assert all(float(row["offset"]) == _length(row) for row in hidden), \
        "the first frame is not the traces at their left end"

    context.eval("pump(40, 5)")
    middle = _charts(context)
    part = [row for row in middle if row["offset"] is not None]
    assert part, "the entrance was over after five frames"
    for row in part:
        assert 0 < float(row["offset"]) < _length(row), \
            "a trace is not part-way through its own line: the drawing is not left to right"

    context.eval("pump(40, 300)")
    assert _charts(context) == still_charts, "the last frame is not the still drawing"
    assert context.eval("queued()") == 0, "the entrance kept asking for frames"


def test_the_traces_are_not_drawn_in_by_a_zoom_or_under_off(client, folder) -> None:
    """The page is drawn whole under `off`, and a second drawing is never animated."""
    page = _page(client, folder, "graphs")
    still_charts = _charts(_run(page, "off", ready=True))

    off = _run(page, "off", ready=True)
    assert _charts(off) == still_charts, "the page under `off` is not drawn whole at once"
    assert off.eval("queued()") == 0, "the page under `off` asked for a frame"

    calm = _run(page, "calm", ready=True)
    assert _charts(calm) == still_charts, "`calm` animated the traces, and they teach nothing"
    assert calm.eval("queued()") == 0, "`calm` asked for a frame for the traces"

    context = _run(page, "full", ready=True)
    context.eval("pump(40, 300)")
    assert _charts(context) == still_charts
    context.eval("setWindow(0, 1200);")                 # the driver zooms
    assert not any(row["offset"] is not None for row in _charts(context)), "a zoom was animated"
    assert context.eval("queued()") == 0

    context = _run(page, "full", ready=True)
    context.eval("pump(40, 2)")
    assert context.eval("queued()") == 1
    context.eval("setWindow(0, 1200);")                 # the driver zooms mid-entrance
    assert not any(row["offset"] is not None for row in _charts(context)), \
        "the redraw kept the entrance's borrowed attributes"
    assert context.eval("queued()") == 0, "the entrance kept asking for frames after the redraw"


def test_a_hidden_window_keeps_the_charts_still(client, folder) -> None:
    page = _page(client, folder, "graphs")
    still_charts = _charts(_run(page, "off", ready=True))
    context = _run(page, "full", ready=True, hidden=True)
    assert _charts(context) == still_charts, "a hidden page drew its charts in"
    assert context.eval("queued()") == 0, "a hidden page asked for a frame"


# ------------------------------------------------------------ 4. both pages still pass both gates
def test_every_page_the_round_touched_passes_the_script_gates(client, folder) -> None:
    """`installer/script_check` and `tests/script_audit` read the rendered pages, with no engine."""
    from installer import script_check as scripts
    from script_audit import audit_page

    for tab in TABS:
        page = _page(client, folder, tab)
        problems = scripts.check_page(page, tab)
        assert not problems, scripts.report(problems)
        named = audit_page(page, tab)
        assert not named, "\n".join(str(problem) for problem in named)
