"""G21 item 5, the bars — the Graphs waterfall's corner bars grow in, the biggest last.

The driver's list says "the time-lost bars grow in, biggest last". The Report has no bar (its three
ranked lines are `tests/test_g21_report_motion.py`'s), and the bars are the corner waterfall on
Graphs: one `<button class="bar">` per corner, in lap order, its height the loss it draws. This is
the one animation of the ten that no earlier part of G21 covered, so it was built at the merge.

What is pinned here:

* **it is an entrance on the page's own buttons.** The server's markup is untouched: no bar carries
  `grow` or `--grow` in the HTML — the tab's script gives each one its place in the queue, and the
  switch's stylesheet (`serve._MOTION_CSS`, gated on `data-motion="full"`) does the growing;
* **smallest first, biggest last**: the queue is the bars ranked by their own height, so the bar that
  draws the biggest loss is the one that lands last;
* **told no, nothing happens**: `calm`, `off`, reduced motion or a window that is not on screen take
  the two properties off again before the first paint, and the page is the page it was;
* **no second interval, no second motion global**, and the page passes the script gates.

The executed half needs `quickjs`, a development extra exactly like `tests/test_g18_logo.py`: on the
rig those skip and the reading half still runs.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from core import serve, serve_tabs
from ingest.synthetic import SyntheticTrack, write_session
from installer import script_check as scripts


@pytest.fixture(scope="module")
def folder(tmp_path_factory) -> Path:
    """A short ring with corners: the waterfall needs laps whose corners carry a distance."""
    base = tmp_path_factory.mktemp("g21bars")
    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 4, corners=10, corner_radius_m=20.0)
    return write_session(base, track, laps=3, spin_lap=1, hz=30.0)


@pytest.fixture()
def client(folder, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(serve, "SESSIONS_DIR", folder.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    yield TestClient(serve.app)
    serve._REPORT_CACHE.clear()


def _page(client, folder, tab: str = "graphs") -> str:
    response = client.get(f"/session/{folder.name}?tab={tab}")
    assert response.status_code == 200, f"{tab} -> {response.status_code}"
    return response.text


def _blocks(page: str) -> list[str]:
    return re.findall(r"<script>(.*?)</script>", page, re.S)


# --------------------------------------------------------------------------- the page, as it arrives
def test_the_graphs_page_carries_one_bars_entrance_at_the_foot_of_its_body(client, folder) -> None:
    """One script, once, after the bars it is about — and it is the tab's, not the frame's."""
    page = _page(client, folder)
    found = [code for code in _blocks(page) if "simcoachMotionOn('bars'" in code]
    assert len(found) == 1, f"the bars' entrance is in {len(found)} script blocks"
    assert page.index(found[0]) > page.index("<div class='bars'>"), "the entrance runs before the bars"
    assert page.count("simcoachMotionOn('bars'") == 1


def test_the_bars_are_asked_for_by_name_and_teach_nothing(client, folder) -> None:
    """`bars` is a decoration: `calm` must not run it, and only `full` does."""
    code = [c for c in _blocks(_page(client, folder)) if "simcoachMotionOn('bars'" in c][0]
    assert "simcoachMotionOn('bars', false)" in code, "the entrance does not declare teaches: false"
    assert "setInterval" not in code and "setTimeout" not in code
    assert "requestAnimationFrame(" in code
    assert "document.hidden" in code


def test_the_server_prints_no_entrance_on_any_bar(client, folder) -> None:
    """The still page is the page: the queue is the script's, and the markup has none of it."""
    page = _page(client, folder)
    bars = re.findall(r"<button class='bar'[^>]*>", page)
    assert len(bars) >= 3, f"the waterfall drew {len(bars)} bars"
    for bar in bars:
        assert "grow" not in bar, bar[:120]
        assert "--grow" not in bar, bar[:120]
    assert "class='grow'" not in page


def test_each_bar_is_a_button_that_still_zooms_the_charts(client, folder) -> None:
    """Nothing about what a bar *does* moved: it is still a zoom button with its own value."""
    page = _page(client, folder)
    bars = re.findall(r"<button class='bar'[^>]*>", page)
    assert all("data-zoom='" in bar for bar in bars), "a bar lost its zoom target"
    assert page.count("<span class='bar-value'>") == len(bars), "a bar lost its value"
    assert page.count("<div class='bar-body' style='height:") == len(bars)


def test_the_stylesheet_gates_the_growth_on_full_and_still_under_reduced_motion() -> None:
    """The rule that turns the queue into an animation — and the two ways it must not."""
    css = serve._MOTION_CSS
    assert "@keyframes bargrow" in css
    assert 'html[data-motion="full"] .bars button.bar.grow .bar-body' in css
    assert "animation-delay: calc(var(--grow, 0) * 45ms)" in css
    assert "animation: bargrow .34s" in css
    assert "animation: none" in css, "no reduced-motion rule: the OS setting would be ignored"
    reduce_at = css.index("prefers-reduced-motion: reduce")
    assert "bargrow" in css[reduce_at:], "the reduced-motion rule does not name the growth"
    assert "scaleY(1)" in css, "the last keyframe is not the bar the page printed"


def test_every_page_of_the_round_passes_the_script_gates(client, folder) -> None:
    """The new block is syntax- and name-checked like every other page script (G26)."""
    for tab in ("report", "graphs", "lines", "session"):
        page = _page(client, folder, tab)
        problems = scripts.check_page(page, tab)
        assert not problems, scripts.report(problems)


# ------------------------------------------------------------------------------- executed (quickjs)
#: The bars, cut down to what the entrance touches: a button with a `.bar-body` of a given height,
#: a `classList`, a `style` that remembers the properties it is given, and a frame queue the test
#: pumps by hand.
STUB = r"""
var QUEUE = [];
var ALLOWED = true;
var HIDDEN = false;
var ASKS = [];
function Box(height) {
  this.style = {
    height: height,
    props: {},
    setProperty: function (key, value) { this.props[key] = String(value); },
    removeProperty: function (key) { delete this.props[key]; }
  };
  this.classes = [];
  var self = this;
  this.classList = {
    add: function (name) { if (self.classes.indexOf(name) < 0) self.classes.push(name); },
    remove: function (name) {
      var at = self.classes.indexOf(name);
      if (at >= 0) self.classes.splice(at, 1);
    },
    contains: function (name) { return self.classes.indexOf(name) >= 0; }
  };
}
function bar(height) {
  var body = new Box(height + 'px');
  var node = new Box('');
  node.querySelector = function (selector) { return selector === '.bar-body' ? body : null; };
  return node;
}
var BARS = [bar(10), bar(60), bar(30)];            // in lap order, as the server prints them
var document = {
  hidden: HIDDEN,
  querySelectorAll: function (selector) { return selector === '.bars button.bar' ? BARS : []; }
};
var window = globalThis;
window.document = document;
window.simcoachMotionOn = function (name, teaches) { ASKS.push([name, teaches]); return ALLOWED; };
window.requestAnimationFrame = function (callback) { QUEUE.push(callback); return QUEUE.length; };
function pump(count) {
  for (var i = 0; i < count; i += 1) {
    if (!QUEUE.length) break;
    var callback = QUEUE.shift();
    callback(0);
  }
  return snapshot();
}
function snapshot() {
  var out = [];
  for (var i = 0; i < BARS.length; i += 1) {
    out.push({grow: BARS[i].classList.contains('grow'),
              at: BARS[i].style.props['--grow'] === undefined ? null : BARS[i].style.props['--grow']});
  }
  return JSON.stringify({bars: out, queued: QUEUE.length, asks: ASKS});
}
"""


def _run(allowed: bool = True, hidden: bool = False):
    quickjs = pytest.importorskip("quickjs")
    context = quickjs.Context()
    context.eval(STUB)
    context.eval("ALLOWED = %s; HIDDEN = %s; document.hidden = %s;"
                 % ("true" if allowed else "false", "true" if hidden else "false",
                    "true" if hidden else "false"))
    context.eval(serve_tabs._waterfall_motion_js())
    return context


def _state(context) -> dict:
    return json.loads(str(context.eval("snapshot()")))


def test_the_bars_are_queued_smallest_first_so_the_biggest_lands_last() -> None:
    """Before the first frame every bar has its place, and the 60 px one is the last to land."""
    state = _state(_run())
    assert [row["grow"] for row in state["bars"]] == [True, True, True]
    assert [row["at"] for row in state["bars"]] == ["0", "2", "1"], \
        "the queue is not the bars ranked by their height (10 px first, 60 px last)"


def test_the_entrance_asks_the_switch_with_its_own_name_and_no_teaching() -> None:
    context = _run()
    context.eval("pump(1)")
    state = _state(context)
    assert state["asks"] == [["bars", False]], state["asks"]


def test_told_no_the_bars_are_the_page_it_printed_at_once() -> None:
    """`calm`, `off`, reduced motion: no class, no property, and not a frame asked for again."""
    context = _run(allowed=False)
    context.eval("pump(1)")
    state = _state(context)
    assert [row["grow"] for row in state["bars"]] == [False, False, False]
    assert [row["at"] for row in state["bars"]] == [None, None, None]
    assert state["queued"] == 0


def test_a_window_that_is_not_on_screen_keeps_the_bars_still() -> None:
    context = _run(hidden=True)
    context.eval("pump(1)")
    state = _state(context)
    assert [row["grow"] for row in state["bars"]] == [False, False, False]
    assert [row["at"] for row in state["bars"]] == [None, None, None]


def test_a_page_with_no_bars_asks_for_nothing() -> None:
    """A session with no corner breakdown draws no waterfall, and the entrance costs nothing."""
    quickjs = pytest.importorskip("quickjs")
    context = quickjs.Context()
    context.eval(STUB)
    context.eval("BARS.length = 0;")
    context.eval(serve_tabs._waterfall_motion_js())
    assert json.loads(str(context.eval("JSON.stringify(QUEUE.length)"))) == 0
    assert json.loads(str(context.eval("JSON.stringify(ASKS)"))) == []
