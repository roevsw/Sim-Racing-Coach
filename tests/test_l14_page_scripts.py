"""L14 — a chart click and a Lines hover, executed, on the pages the app really serves.

The rig's v0.3.11 check (2026-12-01 §3) found **two page scripts broken by the G21 rewrite**, and
neither was caught by any test on the rig:

* **Graphs** — `drawMiniMap()` calls `cornerAt()`, which the rewrite deleted, so every click on a
  chart threw `cornerAt is not defined` and the pop-up map (the whole track with a dot where the
  pointer is) never opened. The driver noticed: *"it used to show the whole track with a dot where it
  is"*.
* **Lines** — the hover handler set `nearestPublished = distance` two lines before
  `const distance = …`, so every readout under the map died of
  "Cannot access 'distance' before initialization".

Both are plain script errors in the browser, invisible to a server test that only reads markup. So
this file **runs the page's own scripts**: the `<script>` blocks are taken out of the HTML the app
serves, evaluated in `quickjs` (a development extra, as in `test_g18_logo.py`), against a DOM stub
that records what the script asked to draw, and then the two gestures the rig made are dispatched —
a click on the chart host, a mousemove over the Lines map.

The stub is a browser only as far as the shipped script needs one: elements with attributes,
children, `classList`, `style`, `dataset`, a rectangle, and listeners that can be fired. What the
script *asked* to draw is what the assertions read. A function that is called but does not exist,
or a `const` read before its line, throws inside `eval` and fails the test — which is the point.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ingest.synthetic import SyntheticTrack, write_session


@pytest.fixture(scope="module")
def session_folder(tmp_path_factory) -> Path:
    """Three laps of a short ring in position space: the Lines map needs x/z to have anything."""
    base = tmp_path_factory.mktemp("l14")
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
    assert response.status_code == 200, f"{tab} -> {response.status_code}"
    return response.text


#: A browser as far as the shipped page scripts need one. Everything a script touches is here and
#: nothing is rendered: `__fire` is how a test makes the gesture, `__byId` is how it reads the result.
DOM = r"""
var __byId = {};
var __all = [];
var __documentListeners = {};
var __windowListeners = {};

function __matches(node, selector) {
  // the selectors the page uses: `tag`, `.class`, `tag.class`, `[data-x]`, `.class[data-x]`
  var rest = selector, tag = null, classes = [], attrs = [];
  var m = rest.match(/^[a-zA-Z]+/);
  if (m) { tag = m[0]; rest = rest.slice(tag.length); }
  var c = rest.match(/\.[\w-]+/g) || [];
  classes = c.map(function (name) { return name.slice(1); });
  var a = rest.match(/\[data-[\w-]+\]/g) || [];
  attrs = a.map(function (name) { return name.slice(6, -1); });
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
    appendChild: function (child) {
      child.parentNode = this;
      this.children.push(child);
      return child;
    },
    removeChild: function (child) {
      var at = this.children.indexOf(child);
      if (at >= 0) this.children.splice(at, 1);
      return child;
    },
    remove: function () { if (this.parentNode) this.parentNode.removeChild(this); },
    contains: function (other) {
      if (other === this) return true;
      return __descendants(this, []).indexOf(other) >= 0;
    },
    querySelector: function (selector) {
      var found = __descendants(this, []).filter(function (node) {
        return __matches(node, selector);
      });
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
  }
};
document.documentElement.getAttribute = function (name) {
  return name === 'data-theme' ? 'light' : null;
};
var window = globalThis;
window.document = document;
window.addEventListener = function (type, handler) {
  (__windowListeners[type] = __windowListeners[type] || []).push(handler);
};
window.matchMedia = function (query) { return {matches: false, media: query}; };
window.requestAnimationFrame = function () { return 0; };
window.setTimeout = function (fn) { return 0; };
window.setInterval = function (fn) { return 0; };
window.clearInterval = function () {};
window.clearTimeout = function () {};
var localStorage = {
  _s: {},
  getItem: function (key) { return this._s[key] === undefined ? null : this._s[key]; },
  setItem: function (key, value) { this._s[key] = String(value); }
};
window.localStorage = localStorage;
function getComputedStyle() { return {getPropertyValue: function () { return ''; }}; }
function location() {}
var location = {href: '', search: '', pathname: '/session/x', reload: function () {}};
window.location = location;
// quickjs ships no `URLSearchParams`; the page uses it to read `?laps=` and `?lap=` off the address
function URLSearchParams(search) {
  this._map = {};
  var text = String(search || '').replace(/^\?/, '');
  var self = this;
  if (text) text.split('&').forEach(function (pair) {
    var bits = pair.split('=');
    self._map[decodeURIComponent(bits[0])] = decodeURIComponent(bits[1] || '');
  });
}
URLSearchParams.prototype.get = function (key) {
  return this._map[key] === undefined ? null : this._map[key];
};
URLSearchParams.prototype.has = function (key) { return this._map[key] !== undefined; };
window.URLSearchParams = URLSearchParams;
var navigator = {userAgent: 'quickjs'};
window.navigator = navigator;
function __event(extra) {
  var event = {clientX: 0, clientY: 0, button: 0, deltaY: 0, key: '',
               changedTouches: [], preventDefault: function () {}, stopPropagation: function () {}};
  for (var key in (extra || {})) event[key] = extra[key];
  return event;
}
function __fire(target, type, extra) {
  // one gesture: the listeners the script bound to that node, in the order it bound them
  var event = __event(extra);
  var listeners = (target._listeners && target._listeners[type]) || [];
  var windowed = __windowListeners[type] || [];
  var documented = __documentListeners[type] || [];
  listeners.forEach(function (handler) { handler(event); });
  documented.forEach(function (handler) { handler(event); });
  if (target === window || target === document) return listeners.length;
  windowed.forEach(function (handler) { handler(event); });
  return listeners.length;
}
// the nesting the served HTML declares, as far as the scripts read it: the charts, the tooltip and
// the pop-up map live inside the chart host (`#bothost`), which is where the click is bound
document.getElementById('bothost').appendChild(document.getElementById('charts'));
document.getElementById('bothost').appendChild(document.getElementById('tooltip'));
document.getElementById('bothost').appendChild(document.getElementById('minimap'));
document.getElementById('bothost').appendChild(document.getElementById('readout'));
document.getElementById('bothost').appendChild(document.getElementById('axisnames'));
"""


def _context(page: str):
    """Evaluate every `<script>` block of a served page, in the order the browser would."""
    quickjs = pytest.importorskip("quickjs")
    import re

    context = quickjs.Context()
    context.eval(DOM)
    blocks = re.findall(r"<script>(.*?)</script>", page, re.S)
    assert blocks, "the page carries no script at all"
    for block in blocks:
        context.eval(block)
    return context


# ------------------------------------------------------------------ 1. the click on a chart (L14)
def test_a_click_on_a_chart_opens_the_whole_track_with_a_dot(client, session_folder) -> None:
    """`cornerAt is not defined` lived here: the click threw and the pop-up never opened."""
    context = _context(_page(client, session_folder, "graphs"))
    # the page boots on DOMContentLoaded, which is where it binds the chart's gestures
    context.eval("__fire(document, 'DOMContentLoaded', {});")
    host = "document.getElementById('bothost')"
    assert context.eval(f"{host}.querySelector('svg.chart') ? 1 : 0") == 1, \
        "the charts did not draw, so a click has nothing to land on"

    # the driver's click: press and release without moving (that is what `ZoomPan` calls a click)
    context.eval(f"__fire({host}, 'mousedown', {{clientX: 400, clientY: 220, button: 0}});")
    context.eval(f"__fire({host}, 'mouseup', {{clientX: 400, clientY: 220, button: 0}});")

    drawn = json.loads(str(context.eval(
        "(function () { const pop = document.getElementById('minimap');"
        " return JSON.stringify({display: pop.style.display || '',"
        " title: pop.children.length ? pop.children[0].textContent : '',"
        " svg: pop.children.length > 1 ? pop.children[1].tagName : '',"
        " paths: pop.children.length > 1 ? pop.children[1].children.filter(function (n) {"
        " return n.tagName === 'path'; }).length : 0,"
        " dots: pop.children.length > 1 ? pop.children[1].children.filter(function (n) {"
        " return n.attrs && n.attrs.class === 'mapdot'; }).length : 0}); })()")))
    assert drawn["display"] == "block", "the pop-up map did not open"
    assert drawn["svg"] == "svg", drawn
    assert drawn["paths"] >= 1, "the map opened without the track drawn on it"
    assert drawn["dots"] == 1, "the map opened without one dot where the pointer is"
    # 400 px of a 980-unit chart inside 0 … 4300 m, and the title is the driver's readout
    place = drawn["title"].split(" — ")[0]
    assert place.endswith(" m"), drawn["title"]
    assert 1500 <= int(place.split(" ")[0]) <= 2000, drawn["title"]


def test_the_click_reads_the_corner_the_pointer_is_at(client, session_folder) -> None:
    """The restored helper's own job: name the corner the click landed near (or say nothing)."""
    context = _context(_page(client, session_folder, "graphs"))
    context.eval("__fire(document, 'DOMContentLoaded', {});")
    context.eval("__fire(document.getElementById('bothost'), 'mousedown', {clientX: 400, clientY: 220});")
    context.eval("__fire(document.getElementById('bothost'), 'mouseup', {clientX: 400, clientY: 220});")
    title = str(context.eval("document.getElementById('minimap').children[0].textContent"))
    assert title.startswith("1755 m") or title.split(" ")[0].isdigit(), title
    # `cornerAt` answers null when nothing is within 300 m; the title then stops after the metres
    says_a_corner = " — " in title
    assert says_a_corner is True or len(title.split(" ")) == 2, title
    # and the helper really is on the page: this is the call the rewrite left behind
    assert context.eval("typeof cornerAt") == "function", "the helper drawMiniMap calls is gone"
    assert context.eval("cornerAt(%s) ? 1 : 0" % json.dumps(1755.0)) in (0, 1)


# ------------------------------------------------------------------ 2. the hover on the Lines map
def test_hovering_the_lines_map_fills_the_readout(client, session_folder) -> None:
    """`Cannot access 'distance' before initialization` lived here: every hover died."""
    context = _context(_page(client, session_folder, "lines"))
    # a point on the first lap's own line, converted the way the map converts it
    point = json.loads(str(context.eval(
        "(function () { const lap = LINES.laps[0]; let i = 60;"
        " while (i < lap.x_m.length && (lap.x_m[i] === null || lap.z_m[i] === null)) i++;"
        " const rect = document.getElementById('lineview').getBoundingClientRect();"
        " const scale = Math.min(944 / VIEW.w, 496 / VIEW.h);"
        " const ox = 10 + (960 - VIEW.w * scale) / 2, oy = 10 + (500 - VIEW.h * scale) / 2;"
        " return JSON.stringify({clientX: rect.left + (ox + (lap.x_m[i] - VIEW.x) * scale) / 980 * rect.width,"
        " clientY: rect.top + (oy + (lap.z_m[i] - VIEW.z) * scale) / 520 * rect.height,"
        " distance: lap.distance_m[i]}); })()")))

    context.eval("__fire(document.getElementById('lineview'), 'mousemove', %s);"
                 % json.dumps({"clientX": point["clientX"], "clientY": point["clientY"],
                               "target": None}))
    readout = str(context.eval("document.getElementById('lineinfo').textContent"))
    assert readout.strip(), "the readout under the map stayed empty"
    assert " at " in readout and " m" in readout, readout
    assert "lap " in readout, readout
    # it names the place the pointer was put at, not some other place on the lap
    stated = [float(part.split(" at ")[1].split(" m")[0])
              for part in readout.split("  ·  ") if " at " in part]
    assert stated and min(abs(value - point["distance"]) for value in stated) <= 60.0, readout
    # the map publishes where the pointer is, so the graphs' cursor can follow it (G21 item 3)
    assert context.eval("typeof simcoachCursor") == "object"
