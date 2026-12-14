"""G21 item 13 — the waiting note: "reading your laps…" when the server is the slow part.

The driver asked for a small overlay with the logo while a page the driver asked for is being built, so that
a slow tab is not a blank window. The rule that makes it safe is the one this file pins:

* it is armed by *their* click (or a form submit) and appears only after 600 ms, so a page that arrives
  in the usual 80 ms shows nothing at all;
* it is taken away when the page goes away, on Escape, on a 20 s safety timer, and the moment the
  page becomes hidden — **no timer is left running on a page nobody is looking at**;
* under `off` it still appears (it is information, not decoration) but nothing fades; so does a
  `prefers-reduced-motion` window, because reduce never buys more than `calm`;
* it can never be clicked on: `pointer-events: none`.

The behaviour is executed in `quickjs`, with time under the test's control (`setTimeout` is the
stub's) and a cut-down DOM, because the whole point is *when* it appears.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ingest.synthetic import SyntheticTrack, write_session

TABS = ("report", "graphs", "lines", "session")


@pytest.fixture(scope="module")
def session_folder(tmp_path_factory) -> Path:
    base = tmp_path_factory.mktemp("waiting")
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


def test_every_page_carries_the_note_once_and_it_cannot_be_clicked(client, session_folder) -> None:
    """The same small strip of markup on every page, hidden, and out of the pointer's way."""
    urls = ["/", "/history"] + [f"/session/{session_folder.name}?tab={tab}" for tab in TABS]
    for url in urls:
        page = client.get(url).text
        assert page.count('<div id="waiting"') == 1, url
        assert 'id="waiting" class="waiting" role="status" aria-live="polite" hidden' in page, url
        assert "reading your laps" in page, url
        assert "pointer-events: none" in page.split("<style>")[1].split("</style>")[0], url
        assert ".waiting[hidden] { display: none; }" in page, url


def test_the_note_is_not_a_second_logo_canvas(client, session_folder) -> None:
    """One canvas on the page (`#logomark`): the note draws its wheel as SVG, so nothing is fetched
    and nothing draws on a frame loop of its own."""
    page = client.get(f"/session/{session_folder.name}?tab=report").text
    assert page.count('id="logomark"') == 1
    assert page.count("waitwheel") == 2            # the CSS class and the svg that uses it
    assert 'class="waitwheel"' in page
    assert "requestAnimationFrame" not in page.split('class="waiting"')[1].split("</div>")[0]


STUB = r"""
var MOTION = 'full';
var REDUCED = false;
var TIMERS = [];
var NEXT_ID = 1;
var setTimeout = function (fn, ms) {
  TIMERS.push({id: NEXT_ID, fn: fn, ms: ms || 0, done: false});
  return NEXT_ID++;
};
var clearTimeout = function (id) {
  for (var i = 0; i < TIMERS.length; i++) if (TIMERS[i].id === id) TIMERS[i].done = true;
};
function runTimers(upTo) {
  // every pending timer due within `upTo` ms, in order, including one a timer arms itself
  var ran = [];
  for (var round = 0; round < 50; round++) {
    var picked = null;
    for (var i = 0; i < TIMERS.length; i++) {
      var t = TIMERS[i];
      if (!t.done && t.ms <= upTo) { picked = t; break; }
    }
    if (!picked) break;
    picked.done = true;
    picked.fn();
    ran.push(picked.ms);
  }
  return JSON.stringify(ran);
}
function Node(tag) {
  this.tag = tag; this.children = []; this.hidden = false; this.id = ''; this.className = '';
  this.textContent = ''; this.attrs = {}; this.classes = []; this.listeners = {}; this.target = '';
  var self = this;
  this.classList = {
    add: function (name) { if (self.classes.indexOf(name) < 0) self.classes.push(name); },
    remove: function (name) { var at = self.classes.indexOf(name); if (at >= 0) self.classes.splice(at, 1); },
    contains: function (name) { return self.classes.indexOf(name) >= 0; },
    toggle: function (name, on) {
      if (on === undefined) on = !this.contains(name);
      if (on) this.add(name); else this.remove(name);
      return !!on;
    }
  };
}
Node.prototype.setAttribute = function (name, value) { this.attrs[name] = value; };
Node.prototype.getAttribute = function (name) { return this.attrs[name] === undefined ? null : this.attrs[name]; };
Node.prototype.hasAttribute = function (name) { return this.attrs[name] !== undefined; };
Node.prototype.appendChild = function (child) { this.children.push(child); return child; };
Node.prototype.addEventListener = function (type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); };
Node.prototype.closest = function (selector) { return this.isLink ? this : null; };
Node.prototype.contains = function (node) { return node === this; };
var BOX = new Node('div');
BOX.hidden = true;                 // the served markup carries the `hidden` attribute
var BODY = new Node('body');
var DOCLISTENERS = {};
var WINLISTENERS = {};
var doc = {
  hidden: false,
  documentElement: {getAttribute: function (name) { return name === 'data-motion' ? MOTION : null; }},
  body: BODY,
  getElementById: function (id) { return id === 'waiting' ? BOX : null; },
  addEventListener: function (type, fn) { (DOCLISTENERS[type] = DOCLISTENERS[type] || []).push(fn); },
  createElement: function (tag) { return new Node(tag); },
  createElementNS: function (ns, tag) { return new Node(tag); }
};
var document = doc;
var window = {
  matchMedia: function (query) { return {matches: REDUCED, media: query}; },
  addEventListener: function (type, fn) { (WINLISTENERS[type] = WINLISTENERS[type] || []).push(fn); }
};
var location = {pathname: '/session/S', search: ''};
function fire(where, type, event) {
  var table = where === 'document' ? DOCLISTENERS : WINLISTENERS;
  var list = table[type] || [];
  event = event || {};
  for (var i = 0; i < list.length; i++) list[i](event);
  return list.length;
}
function link(href) {
  var node = new Node('a');
  node.isLink = true;
  node.attrs.href = href;
  return node;
}
function click(href, extra) {
  var event = {button: 0, target: link(href), defaultPrevented: false};
  if (extra) for (var name in extra) event[name] = extra[name];
  fire('document', 'click', event);
  return event;
}
function shown() {
  return JSON.stringify({shown: !BOX.hidden, animated: BOX.classList.contains('in'),
                         armed: TIMERS.filter(function (t) { return !t.done; }).length});
}
"""


def _page(*, motion: str = "full", reduced: bool = False):
    """The shipped waiting-screen script in the stub page, ready to be driven."""
    quickjs = pytest.importorskip("quickjs")
    from core.serve import _motion_ask_js, _wait_js

    context = quickjs.Context()
    context.eval(STUB)
    context.eval("MOTION = %s; REDUCED = %s;" % (json.dumps(motion), "true" if reduced else "false"))
    context.eval(_motion_ask_js())
    context.eval(_wait_js())
    return context


def _state(context) -> dict:
    return json.loads(str(context.eval("shown()")))


def test_a_fast_page_never_shows_the_note() -> None:
    """The usual page arrives in ~80 ms; the note waits 600 ms before it says anything."""
    context = _page()
    context.eval("click('?tab=graphs');")
    run = json.loads(str(context.eval("runTimers(599)")))
    assert run == [], "a timer fired before 600 ms"
    assert _state(context)["shown"] is False


def test_a_slow_page_shows_the_note_after_600_ms() -> None:
    context = _page()
    context.eval("click('?tab=lines');")
    context.eval("runTimers(600);")
    assert _state(context)["shown"] is True
    assert _state(context)["animated"] is True          # `full`: one short fade, then still


def test_off_still_says_it_is_working_but_does_not_fade() -> None:
    """Information, not decoration: under `off` the note appears and nothing moves."""
    context = _page(motion="off")
    context.eval("click('?tab=session');")
    context.eval("runTimers(600);")
    state = _state(context)
    assert state["shown"] is True
    assert state["animated"] is False


def test_a_reduced_motion_window_gets_no_fade_even_in_full() -> None:
    context = _page(reduced=True)
    context.eval("click('?tab=session');")
    context.eval("runTimers(600);")
    state = _state(context)
    assert state["shown"] is True and state["animated"] is False


def test_the_page_going_away_takes_the_note_and_its_timers_with_it() -> None:
    context = _page()
    context.eval("click('?tab=graphs');")
    context.eval("fire('window', 'pagehide', {});")
    assert _state(context) == {"shown": False, "animated": False, "armed": 0}


def test_escape_takes_it_away() -> None:
    context = _page()
    context.eval("click('?tab=graphs');")
    context.eval("runTimers(600);")
    assert _state(context)["shown"] is True
    context.eval("fire('document', 'keydown', {key: 'Escape'});")
    assert _state(context)["shown"] is False


def test_nothing_is_armed_while_the_page_is_hidden() -> None:
    """The recorder's rule: no timer of ours runs on a page nobody is looking at."""
    context = _page()
    context.eval("document.hidden = true; click('?tab=graphs');")
    assert _state(context)["armed"] == 0
    context.eval("runTimers(6000);")
    assert _state(context)["shown"] is False


def test_only_a_navigation_arms_it() -> None:
    """A ctrl-click (a new tab), a link to this very page, a `#` anchor: no note."""
    context = _page()
    for ignored in ("click('?tab=graphs', {ctrlKey: true});",
                    "click('#top');",
                    "fire('document', 'click', {button: 2, target: link('?tab=graphs')});",
                    "fire('document', 'submit', {defaultPrevented: true});"):
        context.eval(ignored)
    assert _state(context)["armed"] == 0
    context.eval("fire('document', 'submit', {});")           # a real form submit
    assert _state(context)["armed"] == 1
