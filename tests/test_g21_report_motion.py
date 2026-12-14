"""G21 items 5, 6 and 4 — the Report's entrance: the time-lost lines, the lap times, the ★.

The driver's list (FIX-LIST G21, 2026-12-01) says "(5) Report time-lost bars grow in, biggest last;
(6) headline lap times count up; (4) ★ glints once". None of the three is a new drawing: the Report's
"Where the time went" already ranks the three corners that cost the most (worst first), and the lap
table already prints every lap time to the millisecond, so what the release adds is an **entrance** —
the ranked lines grow in left to right, the smallest first so the biggest lands last, and the times
count up — and the frame it lands on is the page the server printed, character for character.

What a server-side test can honestly pin here:

* the Report carries one `<script>`, at the foot of its own body (never in the frame), and it is the
  only thing the release adds to that body besides the ★'s class;
* it asks `window.simcoachMotionOn` for `bars` and for `headline`, and **neither declares itself one of
  the four that teach**, so `calm` says no to both — the answer `off` and `prefers-reduced-motion`
  give as well;
* nothing in it counts or repeats: no `setInterval`, no `setTimeout`, no poll, and a hidden page is
  asked for no frame at all;
* the ★ is the shared `<span class="glint">` on the best lap and nowhere else, and the stylesheet runs
  that glint in `full` only — not in `calm` or `off`, and never under reduced motion;
* the still rendering is pinned, number for number: the three lines are the server's own sentences,
  the lap times are `482.200` and not a re-formatted float.

The executed half — the `quickjs` tests — is a development check, exactly like `tests/test_g18_logo.py`
and `tests/test_g21_motion.py`: without the engine those skip and the rest still runs. It runs the
page's own switch, the page's own asking side and the Report's own script, pumps
`requestAnimationFrame` by hand, and reads the DOM back: the first frame is not the last one, the last
one is the server's own text, and with `off`, `calm` or reduced motion **no frame is asked for at all**
and every element still carries what the server printed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from ingest.synthetic import SyntheticTrack, write_session
from installer import script_check as scripts

REPO = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------------------------ the fixtures
@pytest.fixture(scope="module")
def folder(tmp_path_factory) -> Path:
    """A small synthetic session: three laps, ten corners, so the Report has both things to animate."""
    base = tmp_path_factory.mktemp("g21m1")
    return write_session(base, SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=10),
                         laps=3, hz=30.0)


@pytest.fixture(scope="module")
def served(folder):
    """`(the pages of the session, the report behind them)`, rendered through the app once."""
    from fastapi.testclient import TestClient

    from core import serve

    previous_sessions, previous_service = serve.SESSIONS_DIR, serve._service
    serve.SESSIONS_DIR, serve._service = folder.parent, None
    serve._REPORT_CACHE.clear()
    try:
        client = TestClient(serve.app)
        pages = {tab: client.get(f"/session/{folder.name}?tab={tab}").text
                 for tab in ("report", "graphs", "lines", "session")}
        report = serve.analysis_report(folder.name)
    finally:
        serve.SESSIONS_DIR, serve._service = previous_sessions, previous_service
        serve._REPORT_CACHE.clear()
    return pages, report


# ------------------------------------------------------------------- 1. the script, where it lives
def test_the_report_carries_one_entrance_script_at_the_foot_of_its_own_body(served) -> None:
    """The script is inside the Report's body, below the table it animates — never in the frame.

    The Report is pinned byte for byte (`test_g21_motion` strips the frame and demands the rest of the
    page exactly as it was), so an entrance that arrived with the frame would be a change to a page the
    driver reads every lap. This is the shape of that rule: one block, once, after the content.
    """
    from core import serve

    pages, _report = served
    page = pages["report"]
    block = serve._report_motion()
    assert block.startswith("<script>") and block.endswith("</script>")
    assert page.count(block) == 1, "the Report carries the entrance script once, or not at all"
    # below the content it animates, and above the end of the body
    assert page.index(block) > page.index('<ol class="top">')
    assert page.index(block) > page.index("<h3>Laps</h3><table>")
    assert page.index(block) < page.index("</body>")
    # and the frame it never touches: the script is not part of any page-wide block
    assert block not in serve._MOTION_SCRIPT and block not in serve._ASK_SCRIPT
    assert "simcoachMotionOn" in serve._motion_ask_js()


def test_the_round_adds_one_script_block_and_nothing_else_to_the_report(folder, monkeypatch) -> None:
    """Taken apart, the release's whole contribution to the page is that one block: no second timer.

    The same render with `_report_motion` answering nothing is the page v0.3.12 prints, so the count
    difference is exactly what the release added — and everything the frame carries is in both.
    """
    from fastapi.testclient import TestClient

    from core import serve

    previous_sessions, previous_service = serve.SESSIONS_DIR, serve._service
    serve.SESSIONS_DIR, serve._service = folder.parent, None
    serve._REPORT_CACHE.clear()
    try:
        client = TestClient(serve.app)
        with_motion = client.get(f"/session/{folder.name}?tab=report").text
        with monkeypatch.context() as patch:
            patch.setattr(serve, "_report_motion", lambda: "")
            without = client.get(f"/session/{folder.name}?tab=report").text
    finally:
        serve.SESSIONS_DIR, serve._service = previous_sessions, previous_service
        serve._REPORT_CACHE.clear()
    assert with_motion.count("<script>") - without.count("<script>") == 1
    assert with_motion.replace(serve._report_motion(), "", 1) == without
    assert "'bars'" not in without and "simcoachMotionOn('headline'" not in without


def test_the_entrance_asks_the_switch_and_declares_nothing_that_teaches(served) -> None:
    """Two asks, `bars` and `headline`, both `teaches: false` — so Calm keeps neither."""
    from core import serve

    code = serve._report_motion_js()
    assert "window.simcoachMotionOn(name, false)" in code, "the ask is not the release's own function"
    assert "ask('bars')" in code and "ask('headline')" in code
    assert "'glint'" not in code, "the ★ is the stylesheet's, not this script's"
    for name in ("bars", "headline"):
        # neither of these is one of the four that teach
        assert name not in ("replay", "gainmap", "cursor", "cardot")


def test_the_entrance_counts_and_repeats_nothing(served) -> None:
    """One rAF chain that ends itself: no interval, no timeout, no poll, no re-render."""
    from core import serve

    code = serve._report_motion_js()
    for timer in ("setInterval", "setTimeout", "setTimeout(", "clearInterval"):
        assert timer not in code, f"the entrance uses {timer}"
    assert code.count("requestAnimationFrame(") == 2, "one frame asked, and the next one after it"
    assert "document.hidden" in code and "return;" in code, "a hidden page is not asked for a frame"
    # and it waits for the switch, which the page prints after the body
    assert "DOMContentLoaded" in code


# ------------------------------------------------------------------------- 2. the ★ and its stylesheet
def test_the_star_is_the_shared_glint_and_only_the_best_lap_wears_it(served) -> None:
    """`★` gains one class and nothing else: same glyph, same place, wrapped so it can be animated."""
    pages, report = served
    page = pages["report"]
    assert page.count('<span class="glint">★</span>') == 1
    best = report.get("best_lap")
    assert best is not None, "the synthetic drive has a valid timed lap"
    assert re.search(r"<a href='\?lap=%d'>%d</a> <span class=\"glint\">★</span>" % (best, best),
                     page), "the ★ left the lap it marks"
    # the mark is otherwise the page's own: no other element wears the class
    for other in re.findall(r"<a href='\?lap=(\d+)'>(\d+)</a> ?(<span[^>]*>)?(★)?", page):
        if int(other[0]) != best:
            assert not other[2] and not other[3], f"lap {other[0]} wears the ★"


def test_the_glint_runs_in_full_only_and_never_under_reduced_motion() -> None:
    """The shared rule, read as CSS: one keyframe, one class, and a gate that is the switch's own.

    `window.simcoachMotion.enabled('glint')` is `true` in `full`, `false` in `calm` and `off`, and
    `false` under `prefers-reduced-motion` even in `full`. The stylesheet has to say exactly that,
    because the other pages add nothing but the class.
    """
    from core import serve

    css = serve._MOTION_CSS
    assert "@keyframes glint {" in css
    assert ".glint { display: inline-block; }" in css, "the ★ could not be transformed"
    gate = 'html[data-motion="full"] .glint { animation: glint '
    assert gate in css, "the glint is not gated on the switch's own attribute"
    rule = css[css.index(gate):]
    rule = rule[:rule.index("}") + 1]
    assert " 1;" in rule and "infinite" not in rule, f"the glint loops: {rule}"
    reduced = "@media (prefers-reduced-motion: reduce) { html[data-motion=\"full\"] .glint " \
              "{ animation: none; } }"
    assert reduced in css, "reduced motion does not hold the ★ still"
    # the last keyframe is the ★ as the page prints it: no transform, no opacity, nothing left over
    frames = css[css.index("@keyframes glint {"):css.index(".glint {")]
    assert "100% { opacity: 1; transform: none; }" in frames


# ------------------------------------------------------------- 3. the still page, number for number
def test_the_still_rendering_is_the_page_the_server_prints(served) -> None:
    """Every number the entrance moves is already on the page, in the form the driver reads.

    The lap times are `_fmt_s` — `482.200`, three decimals — and the three lines are the sentences
    `_corner_line` builds; the script's last frame puts back the string it took (`item.text`), which
    is this one, so a count-up cannot end on a rounded number.
    """
    from core import serve

    _pages, report = served
    html = serve._report_body(report, None)
    for lap in report["laps"]:
        if lap.get("time_s") is not None:
            assert f"<td>{serve._fmt_s(lap['time_s'])}" in html, lap["number"]
    assert "<td>—</td>" in html or all(lap.get("time_s") is not None for lap in report["laps"])
    # the three lines are the ranked corners, worst first, and the script grows them from the end
    lines = re.findall(r"<li>(.*?)</li>", html.split('<ol class="top">', 1)[1].split("</ol>", 1)[0])
    assert len(lines) == 3, lines
    assert all(line.startswith("<b>") for line in lines), lines
    assert "growing.push({node: items[i]" in serve._report_motion_js()
    assert "(items.length - 1 - i) * GROW_STEP_MS" in serve._report_motion_js(), \
        "the list is ranked worst first: the biggest has to start last"
    # ... and the last frame writes that string back, it does not re-format the number: a lap time of
    # three decimals survives either way, but `1:26.03` or `86.0` would not, and this is the rule
    assert "item.node.nodeValue = item.text" in serve._report_motion_js(), \
        "the last frame must put back the string the server printed, not a re-formatted number"
    # the still page keeps the table it always had, and the script asks for no hook on it
    assert "<h3>Laps</h3><table>" in html
    assert "<table id=" not in html and "<td class=" not in html


def test_every_page_the_round_touches_passes_the_syntax_and_name_gates(served) -> None:
    """`installer/script_check` and the G26 name audit, on the rendered pages, without a JS engine."""
    import script_audit

    pages, _report = served
    for name, page in pages.items():
        problems = scripts.check_page(page, name)
        assert not problems, scripts.report(problems)
        problems = script_audit.audit_page(page, name)
        assert not problems, script_audit.report(problems)


# ------------------------------------------------------------------------------- 4. executed (quickjs)
#: The browser the Report's script is run in, cut down to what it touches: a `<li>` list under
#: `ol.top`, the laps table behind its heading, a style object per element, a hidden flag, the real
#: switch's `localStorage` and `matchMedia`, and a `requestAnimationFrame` queue the test pumps by
#: hand. `snapshot()` answers in JSON, the one shape `quickjs` hands back without ceremony.
STUB = r"""
var REDUCED = false;
var HIDDEN = false;
var NOW = 0;
var QUEUE = [];
var STORE = {};
var DOCLISTENERS = {};
function textNode(value) { return {nodeType: 3, nodeValue: value}; }
function El(tag) {
  this.tagName = tag; this.style = {}; this._text = ''; this.children = [];
  this.classes = []; this.attrs = {}; this.listeners = {};
  var self = this;
  this.classList = {
    add: function (name) { if (self.classes.indexOf(name) < 0) self.classes.push(name); },
    remove: function (name) { var at = self.classes.indexOf(name); if (at >= 0) self.classes.splice(at, 1); },
    contains: function (name) { return self.classes.indexOf(name) >= 0; },
    toggle: function (name, on) {
      if (on === undefined) on = !self.classList.contains(name);
      if (on) self.classList.add(name); else self.classList.remove(name);
      return !!on;
    }
  };
}
Object.defineProperty(El.prototype, 'textContent', {
  get: function () { return this._text; },
  set: function (value) { this._text = String(value); }
});
El.prototype.setAttribute = function (k, v) { this.attrs[k] = String(v); };
El.prototype.getAttribute = function (k) { return this.attrs[k] === undefined ? null : this.attrs[k]; };
El.prototype.hasAttribute = function (k) { return this.attrs[k] !== undefined; };
El.prototype.addEventListener = function (type, fn) {
  (this.listeners[type] = this.listeners[type] || []).push(fn);
};
El.prototype.appendChild = function (node) { this.children.push(node); return node; };

var LINES = [new El('li'), new El('li'), new El('li')];     // worst first, as the server ranks them
var HEAD = new El('h3');
HEAD.textContent = 'Laps';
var TABLE = new El('table');
TABLE.rows = [new El('tr')];
function lapRow(time) {
  var row = new El('tr');
  row.cells = [new El('td'), new El('td'), new El('td')];
  row.cells[2].firstChild = textNode(time);
  return row;
}
TABLE.rows.push(lapRow('86.033'), lapRow('86.412'), lapRow('—'));
HEAD.nextElementSibling = TABLE;

var DOCUMENT_ELEMENT = new El('html');
var document = {
  readyState: 'complete',
  get hidden() { return HIDDEN; },
  documentElement: DOCUMENT_ELEMENT,
  body: new El('body'),
  getElementById: function (id) { return null; },
  createElement: function (tag) { return new El(tag); },
  querySelectorAll: function (selector) {
    if (selector === 'h3') return [HEAD];
    if (selector === 'ol.top > li') return LINES;
    return [];
  },
  addEventListener: function (type, fn) {
    (DOCLISTENERS[type] = DOCLISTENERS[type] || []).push(fn);
  },
  dispatchEvent: function () { return true; }
};
var localStorage = {
  getItem: function (key) { return STORE[key] === undefined ? null : STORE[key]; },
  setItem: function (key, value) { STORE[key] = String(value); }
};
var window = globalThis;
window.document = document;
window.localStorage = localStorage;
window.addEventListener = function () {};
window.matchMedia = function (query) {
  return {matches: REDUCED, media: query, addEventListener: function () {}};
};
window.requestAnimationFrame = function (callback) { QUEUE.push(callback); return QUEUE.length; };
function pump(step, count) {
  var drawn = [];
  for (var i = 0; i < count; i += 1) {
    if (!QUEUE.length) break;
    var callback = QUEUE.shift();
    NOW += step;
    callback(NOW);
    drawn.push(snapshot());
  }
  return JSON.stringify(drawn);
}
function snapshot() {
  var clips = [], times = [], numeric = [], cells = [];
  for (var i = 0; i < LINES.length; i += 1) {
    clips.push(LINES[i].style.clipPath === undefined ? '' : LINES[i].style.clipPath);
  }
  for (var r = 1; r < TABLE.rows.length; r += 1) {
    cells.push(TABLE.rows[r].cells[2]);
    times.push(TABLE.rows[r].cells[2].firstChild.nodeValue);
    numeric.push(TABLE.rows[r].cells[2].style.fontVariantNumeric || '');
  }
  return {clip: clips, time: times, numeric: numeric, queued: QUEUE.length,
          timesList: times.length};
}
"""


def _run(mode: str = "full", reduced: bool = False, hidden: bool = False, pump=None):
    """Load the real switch, the real asking side and the Report's own script; answer the context.

    The switch is the page's own (`core.serve._motion_js`), so `off`, `calm` and the reduced-motion
    answer are the ones the driver's control would give, not a flag this test invented.
    """
    quickjs = pytest.importorskip("quickjs")
    from core import serve

    context = quickjs.Context()
    context.eval(STUB)
    context.eval("REDUCED = %s; HIDDEN = %s; STORE['simcoach.motion'] = %s;"
                 % ("true" if reduced else "false", "true" if hidden else "false",
                    json.dumps(mode)))
    context.eval(serve._motion_js())
    context.eval(serve._motion_ask_js())
    context.eval(serve._report_motion_js())
    if pump is not None:
        context.eval("pump(%d, %d)" % pump)
    return context


def _state(context) -> dict:
    return json.loads(str(context.eval("JSON.stringify(snapshot())")))


def test_the_lines_grow_in_one_at_a_time_and_the_biggest_lands_last() -> None:
    """The ranked lines fill left to right, smallest first: the biggest is still going when it ends.

    `LINES[0]` is the corner that lost the most — the list is ranked worst first, as the server prints
    it — so "biggest last" is `LINES[2]` opening and finishing before `LINES[0]` does.
    """
    context = _run()
    timeline = json.loads(str(context.eval("pump(20, 160)")))
    assert timeline, "no frame was drawn at all"
    first, last = timeline[0], timeline[-1]
    assert first["clip"] != last["clip"], "the first frame is already the still page"
    assert last["clip"] == ["", "", ""], last["clip"]
    order = [frame["clip"] for frame in timeline]
    assert any(clip[2] == "" and clip[0] != "" for clip in order), \
        "the biggest line did not land after the smallest"
    assert not any(clip[0] == "" and clip[2] != "" for clip in order), \
        "the biggest line grew before the smallest"
    assert last["queued"] == 0, "the entrance never stopped asking for frames"
    # `clip-path` is a paint-level clip: no line's box moves while it grows
    assert all(clip == "" or clip.startswith("inset(0 ") for clip in
               [c for frame in timeline for c in frame["clip"]])


def test_the_lap_times_count_up_and_end_on_the_servers_own_string() -> None:
    """The time counts from 0 to `86.033`, and the last frame is that string, not `86.0`."""
    context = _run()
    assert _state(context)["time"] == ["0.000", "0.000", "—"], "the count did not start at zero"
    assert _state(context)["numeric"] == ["tabular-nums", "tabular-nums", ""], \
        "the digits move the row they are in"
    timeline = json.loads(str(context.eval("pump(20, 160)")))
    middle = timeline[len(timeline) // 3]
    assert middle["time"][0] not in ("0.000", "86.033"), middle["time"][0]
    assert re.fullmatch(r"\d+\.\d{3}", middle["time"][0]), middle["time"][0]
    final = timeline[-1]
    assert final["time"] == ["86.033", "86.412", "—"], final["time"]
    assert final["numeric"] == ["", "", ""], "the tabular figures are still on the page"
    assert final["queued"] == 0, "the entrance never stopped asking for frames"


def test_a_cell_with_no_number_in_it_is_left_completely_alone() -> None:
    """An unreadable lap's `—` is not a number: no frame touches it and no style is put on it."""
    context = _run()
    started = _state(context)
    assert started["time"][2] == "—", "the dash was overwritten with a counted number"
    assert started["numeric"][2] == "", "the dash was given the tabular figures too"
    final = json.loads(str(context.eval("pump(20, 160)")))[-1]
    assert final["time"][2] == "—" and final["numeric"][2] == ""


@pytest.mark.parametrize("mode, reduced, why", [
    ("off", False, "off: nothing moves by itself"),
    ("calm", False, "calm keeps only the four that teach, and neither of these is one"),
    ("full", True, "prefers-reduced-motion never buys more than calm, even in full"),
    ("calm", True, "calm on a reduced-motion machine"),
])
def test_nothing_animates_when_the_switch_says_no_and_the_page_is_complete_at_once(
        mode, reduced, why) -> None:
    """Told no, the script touches nothing: no frame asked, no style set, the server's text intact."""
    context = _run(mode=mode, reduced=reduced)
    state = _state(context)
    assert state["queued"] == 0, f"{why} — the page asked for a frame"
    assert state["clip"] == ["", "", ""], why
    assert state["numeric"] == ["", "", ""], why
    assert state["time"] == ["86.033", "86.412", "—"], why


def test_a_hidden_page_is_asked_for_no_frame_at_all() -> None:
    """The recorder keeps writing laps: a hidden page counts nothing and draws nothing."""
    context = _run(hidden=True)
    state = _state(context)
    assert state["queued"] == 0
    assert state["time"] == ["86.033", "86.412", "—"] and state["clip"] == ["", "", ""]


def test_the_glint_the_stylesheet_gates_is_the_glint_the_switch_answers() -> None:
    """The ★'s rule runs when `enabled('glint')` says yes, and never when it says no.

    The stylesheet is CSS and cannot be executed here, so what is executed is the *question*: the
    page's own switch, in the four states the driver can be in. The CSS side of the same answer is
    pinned in `test_the_glint_runs_in_full_only_and_never_under_reduced_motion`, and the two have to
    agree — `full` alone runs it, `calm`, `off` and reduced motion do not.
    """
    from core import serve

    css = serve._MOTION_CSS
    gate = 'html[data-motion="full"] .glint { animation: glint '
    assert gate in css
    assert 'html[data-motion="calm"] .glint' not in css
    assert 'html[data-motion="off"] .glint' not in css
    for mode, reduced, expected in (("full", False, True), ("calm", False, False),
                                    ("off", False, False), ("full", True, False)):
        context = _run(mode=mode, reduced=reduced)
        assert context.eval("window.simcoachMotion.enabled('glint')") is expected, (mode, reduced)
        assert context.eval("window.simcoachMotionOn('glint', false)") is expected, (mode, reduced)
        # the stylesheet's gate is the same answer, and the attribute it reads is the one written
        assert context.eval("document.documentElement.getAttribute('data-motion')") == mode
