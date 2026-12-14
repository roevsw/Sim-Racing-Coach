"""G24 — the mark's wheel grows, every cycle, ten times the box around its hub.

The driver's request (FIX-LIST G24, 2026-12-01, after the v0.3.11 rig check): after the wheel scene has
drawn its spokes the wheel **grows gradually (~1.5 s) to ten times the box** — about 220 px at the
header size — **holds a moment** so the blue and the red spoke read, **shrinks back just as gradually**,
and the cycle carries on: dot circuit → car → wheel → grow → hold → shrink → …. Every cycle, not once
and not on hover.

Two things the driver was explicit about, and what pins them here:

* **The hub does not move.** The mark sits at the top left of the page, so the part of the big wheel
  past the top (and on a narrow window the left) edge of the window is cut off, and *that crop is the
  effect*: nothing may move or shrink the wheel to fit. The growth is therefore drawn in a layer of its
  own (`#logogrow`), a fixed box whose centre is the mark's centre — the executed test reads the layer's
  place back and finds it unchanged from the first growth frame to the last, and the layer's top above
  the window's top edge.
* **A see-through layer that takes no clicks.** `.logogrow` is `pointer-events: none` and sits behind
  the page's own text; it carries no background, so the page shows through it.

The growth is part of the logo, so it plays in every motion mode (L15: the logo always animates; only
the OS `prefers-reduced-motion` setting stills it into one frame). The wheel's scene is longer than the
other two by the growth, so the cycle is 3.6 s longer: 10.8 s → 14.4 s.

The measurements are **executed**, not read: the shipped `_logo_js()` runs in a stub browser that
records every dot it fills and the transform it filled it under, and the frames are pumped by hand. A
machine without `quickjs` skips those three tests and the rest (markup, stylesheet, code shape) still
runs — which is what the rig has.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from ingest.synthetic import SyntheticTrack, write_session
from installer import script_check as scripts

REPO = Path(__file__).resolve().parents[1]
TABS = ("report", "graphs", "lines", "session")

#: The browser the growth is drawn in, cut down to what the mark's script touches: the mark's canvas
#: and the growth layer, a 2-D context each that records every dot it fills (and the transform it was
#: filled under), `matchMedia` so the reduced-motion branch can be chosen, and a
#: `requestAnimationFrame` queue the test pumps by hand. `pump` answers with JSON, because that is the
#: one shape `quickjs` hands back to Python without ceremony.
#:
#: Every snapshot is `[ms, dots on the mark, dots on the growth layer, the layer's transform scale,
#: the layer's css left/top/width, the layer's bitmap width, clears]` plus, when the layer drew, the
#: hub's place in device pixels, the first rim dot's distance from the layer's centre, and the colours.
STUB = r"""
var REDUCED = false;
var MARK_DOTS = [];          // [x, y, radius, alpha, colour] of every dot the mark filled
var BIG_DOTS = [];           // the same, for the growth layer, in the units `arc` was given
var MARK_FRAMES = 0;
var BIG_CLEARS = 0;
var QUEUE = [];
var NOW = 0;
var MARK_CTX = {
  globalAlpha: 1, fillStyle: '', path: null,
  setTransform: function () {},
  clearRect: function () { MARK_FRAMES += 1; },
  beginPath: function () { this.path = null; },
  arc: function (x, y, r) { this.path = [x, y, r]; },
  fill: function () {
    if (this.path) MARK_DOTS.push([this.path[0], this.path[1], this.path[2], this.globalAlpha,
                                   this.fillStyle]);
  }
};
var BIG_CTX = {
  globalAlpha: 1, fillStyle: '', path: null, tf: [1, 0, 0, 1, 0, 0],
  setTransform: function (a, b, c, d, e, f) { this.tf = [a, b, c, d, e, f]; },
  clearRect: function () { BIG_CLEARS += 1; },
  beginPath: function () { this.path = null; },
  arc: function (x, y, r) { this.path = [x, y, r]; },
  fill: function () {
    if (this.path) BIG_DOTS.push([this.path[0], this.path[1], this.path[2], this.globalAlpha,
                                  this.fillStyle]);
  }
};
var MARK = {
  width: 44, height: 44, clientWidth: 21.6,
  getContext: function () { return MARK_CTX; },
  getBoundingClientRect: function () { return {left: 100, right: 121.6, top: 40, bottom: 61.6}; }
};
var LAYER = {width: 0, height: 0, style: {}, getContext: function () { return BIG_CTX; }};
var document = {
  readyState: 'complete',
  getElementById: function (id) {
    if (id === 'logomark') return MARK;
    if (id === 'logogrow') return LAYER;
    return null;
  },
  addEventListener: function () {}
};
var window = {
  devicePixelRatio: 2,
  matchMedia: function (query) {
    return {matches: REDUCED, media: query, addEventListener: function () {}};
  },
  getComputedStyle: function () { return {color: 'rgb(29, 29, 29)'}; },
  requestAnimationFrame: function (callback) { QUEUE.push(callback); return QUEUE.length; }
};
function snapshot() {
  var tf = BIG_CTX.tf, a = tf[0];
  var out = {ms: NOW, mark: MARK_DOTS.length, big: BIG_DOTS.length, k: a,
             left: LAYER.style.left, top: LAYER.style.top, size: LAYER.style.width,
             px: LAYER.width, cleared: BIG_CLEARS, hub: null, rim: null, colours: [],
             radii: []};
  if (BIG_DOTS.length) {
    var i;
    for (i = 0; i < BIG_DOTS.length; i += 1) {
      out.colours.push(BIG_DOTS[i][4]);
      out.radii.push(BIG_DOTS[i][2] * a);
    }
    if (BIG_DOTS.length > 21) {
      var hub = BIG_DOTS[21];
      out.hub = [a * hub[0] + tf[4], a * hub[1] + tf[5]];
      var c = LAYER.width / 2;
      out.rim = Math.pow(Math.pow(a * BIG_DOTS[0][0] + tf[4] - c, 2)
                         + Math.pow(a * BIG_DOTS[0][1] + tf[5] - c, 2), 0.5);
    }
  }
  return out;
}
function pump(step, count, start) {
  var out = [];
  NOW = start || 0;
  for (var i = 0; i < count; i += 1) {
    if (!QUEUE.length) break;
    var callback = QUEUE.shift();
    NOW += step;
    MARK_DOTS = []; BIG_DOTS = []; BIG_CLEARS = 0;
    callback(NOW);
    out.push(snapshot());
  }
  return JSON.stringify(out);
}
function report() {
  return JSON.stringify({frames: MARK_FRAMES, queued: QUEUE.length, dots: MARK_DOTS.length,
                         layer: LAYER.width});
}
"""


def _run(reduced: bool = False, step: int = 40, ticks: int = 400, start: int = 0):
    """Load the shipped mark into the stub browser and pump its frame queue.

    Answers `(first, frames)`: `first` is what happened on load (frames drawn, frames asked for, dots
    in the last frame, the layer's bitmap), `frames` is one snapshot per pumped frame, drawn at
    `start + step * (index + 1)` milliseconds. `start` moves the sampling off the grid the page's own
    40 ms frame limit puts it on, which is how one frame can be caught 2 ms before a growth ends.
    """
    quickjs = pytest.importorskip("quickjs")
    from core.serve import _logo_js

    context = quickjs.Context()
    try:
        context.eval(STUB)
    except Exception:                                    # a stub that no longer parses is a test fault
        raise
    context.eval("REDUCED = %s;" % ("true" if reduced else "false"))
    context.eval(_logo_js())
    first = json.loads(str(context.eval("report()")))
    frames = json.loads(str(context.eval("pump(%d, %d, %d)" % (step, ticks, start))))
    return first, frames


def _drawn(frames):
    """The frames on which the growth layer held dots."""
    return [frame for frame in frames if frame["big"]]


def _colours(frame):
    """`(blue, red, page)` counts of the growth layer's dots, read from the fills themselves."""
    def rgb(text):
        numbers = [int(part) for part in text.replace("rgba(", "").replace("rgb(", "")
                   .replace(")", "").split(",")[:3]]
        return numbers[0], numbers[1], numbers[2]

    parsed = [rgb(text) for text in frame["colours"]]
    blue = [c for c in parsed if c[2] > c[0] + 40 and c[2] > c[1] + 40]
    red = [c for c in parsed if c[0] > c[1] + 40 and c[0] > c[2] + 40]
    page = [c for c in parsed if c == (29, 29, 29)]
    return len(blue), len(red), len(page)


@pytest.fixture(scope="module")
def folder(tmp_path_factory) -> Path:
    base = tmp_path_factory.mktemp("g24")
    return write_session(base, SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=10),
                         laps=3, hz=30.0)


@pytest.fixture(scope="module")
def pages(folder) -> dict[str, str]:
    """Every page the app serves, as the browser receives it."""
    from fastapi.testclient import TestClient

    from core import serve

    previous_sessions, previous_service = serve.SESSIONS_DIR, serve._service
    serve.SESSIONS_DIR, serve._service = folder.parent, None
    serve._REPORT_CACHE.clear()
    try:
        client = TestClient(serve.app)
        rendered = {"main": client.get("/").text, "history": client.get("/history").text}
        for tab in TABS:
            rendered[tab] = client.get(f"/session/{folder.name}?tab={tab}").text
    finally:
        serve.SESSIONS_DIR, serve._service = previous_sessions, previous_service
        serve._REPORT_CACHE.clear()
    return rendered


# ------------------------------------------------------------------ the layer, on every page
def test_every_page_carries_the_growth_layer_once_and_out_of_the_pointer_s_way(pages) -> None:
    """One second canvas, in the body, transparent, `pointer-events: none`, behind the page's text.

    Nothing about it is clickable and nothing about it covers a control: the layer is `position: fixed`
    with `pointer-events: none`, it has no background of its own (the page shows through it), and its
    `z-index: -1` puts it behind the page's own text — a wheel grown under the header, never over a
    button.
    """
    wanted = '<canvas class="logogrow" id="logogrow" aria-hidden="true"></canvas>'
    for name, page in pages.items():
        assert page.count(wanted) == 1, name
        assert page.count('id="logogrow"') == 1, name
        rule = page[page.index(".logogrow {"):]
        rule = rule[:rule.index("}") + 1]
        assert "position: fixed" in rule, rule
        assert "pointer-events: none" in rule, rule
        assert "z-index: -1" in rule, rule
        assert "background" not in rule, rule          # see-through: the page shows through it
        assert "position: fixed" in rule and "display: block" in rule, rule
        assert "color: var(--fg)" in rule, "the three colour modes must reach the wheel too"


def test_the_layer_is_in_the_body_and_never_in_the_header(pages) -> None:
    """The header is byte for byte v0.3.11's: the wheel grows around the mark, it is not part of it."""
    from core import serve

    header = ('<h1><a href="/" style="color:inherit;text-decoration:none">'
              '<canvas class="logomark" id="logomark" width="44" height="44" aria-hidden="true">'
              '</canvas>Sim Coach</a> <span class="muted">v' + serve.APP_VERSION + '</span></h1>')
    for name, page in pages.items():
        assert page.count(header) == 1, name
        assert 'id="logogrow"' not in page[page.index("<h1>"):page.index("</h1>")], name
        assert page.index('id="logogrow"') < page.index('class="themes"'), name


def test_the_mark_s_one_canvas_is_untouched_by_the_growth(pages) -> None:
    """The mark is still one 44 px canvas laid out by `.logomark`, so the header cannot move: the
    growth is a second, fixed box, and the mark's own box is exactly as v0.3.11 left it."""
    for name, page in pages.items():
        rule = page[page.index(".logomark {"):]
        rule = rule[:rule.index("}") + 1]
        assert "width: 1.35rem" in rule and "height: 1.35rem" in rule, rule
        assert "position" not in rule, rule


# ------------------------------------------------------------------------- the growth's shape
def test_the_growth_is_the_lengths_the_driver_asked_for() -> None:
    """~1.5 s up, a hold so the blue and red read, ~1.5 s back, ten times the box, every cycle.

    The wheel's scene is longer than the other two by exactly that, so the cycle is 3.6 s longer than
    the 10.8 s it was (2.6 s hold + 1 s morph, three scenes): about 14.4 s.
    """
    from core import serve

    code = serve._logo_js()
    for name, value in (("GROW", 1500), ("BIG_HOLD", 600), ("SHRINK", 1500), ("BIGS", 10)):
        found = re.search(r"const %s = (\d+);" % name, code)
        assert found, name
        assert int(found.group(1)) == value, (name, found.group(1))
    assert "const HOLD = 2600;" in code and "const MORPH = 1000;" in code, "the scenes moved"
    assert "const SPAN = HOLD + MORPH;" in code
    assert "const CYCLE = 3 * SPAN + BIG;" in code, "the cycle does not hold the growth"
    assert "const WHEEL_HOLD = HOLD + BIG;" in code, "the wheel does not hold through the growth"
    # 2.6 + 1.0 per scene, three of them, plus the growth = 14.4 s: 3.6 s longer than the 10.8 s
    assert (3 * (2600 + 1000) + 1500 + 600 + 1500) - 3 * (2600 + 1000) == 3600


def test_the_growth_belongs_to_the_wheel_and_nothing_else_grows() -> None:
    """`scaleAt` is 1 outside the wheel's growth, and `drawGrow` draws the wheel's own scene only."""
    from core import serve

    code = serve._logo_js()
    start = code.index("function scaleAt(ms)")
    body = code[start:code.index("function wheelOn(ms)")]
    assert "WHEEL_AT + HOLD" in body, "the growth does not start where the wheel's hold ends"
    assert "smooth(" in body, "the growth is not eased"
    assert body.count("return 1;") >= 1, "the growth is not 1 outside its window"
    draw = code[code.index("function drawGrow(ms)"):code.index("// ---- when to draw")]
    assert "sceneWheel(ms)" in draw, "the layer does not draw the wheel"
    assert "sceneLine" not in draw and "sceneCar" not in draw, "something else grows"


def test_the_logo_still_animates_in_every_motion_mode_so_the_wheel_grows_in_all_of_them() -> None:
    """L15 (driver, 2026-12-01): the logo is always animated; only the OS setting stills it. The
    growth is guarded by `calm()` (which reads the OS setting), never by the page's motion switch."""
    from core import serve

    code = serve._logo_js()
    start = code.index("function switchedOn()")
    body = code[start:code.index("\n  }", start)]
    assert "return true;" in body, "the mark no longer animates in every motion mode"
    assert "query" not in body and "MOTION" not in body
    draw = code[code.index("    ctx.globalAlpha = 1;"):code.index("  // ---- G24")]
    assert "if (calm()) { forgetGrow(); } else { drawGrow(ms); }" in draw, \
        "the growth does not follow the OS setting the way the mark does"
    scale = code[code.index("function scaleAt(ms)"):code.index("function wheelOn(ms)")]
    assert "calm" not in scale and "switchedOn" not in scale, \
        "the growth is gated on the motion switch: L15 says the logo always animates"


def test_the_growth_layer_is_one_of_the_scripts_the_syntax_gate_checks(pages) -> None:
    """The page the growth ships on goes through `installer/script_check.py` like every other: no
    native dialog, no string closed by a newline, balanced braces."""
    for name, page in pages.items():
        problems = scripts.check_page(page, name)
        assert not problems, scripts.report(problems)


# ------------------------------------------------------------------------------ executed: quickjs
def test_the_wheel_grows_to_ten_times_at_its_hold_and_back_to_its_box_after_the_shrink() -> None:
    """The measurement the driver's request is about: pump a cycle and read the wheel's size back.

    The layer's transform scale is device pixels per box unit, so it *is* the wheel's size: at the
    mark's box it is 1.8 (432 device px / 24 units / 10 for the ten-times box), at the hold it is
    18 = ten times that. The rim dot's distance from the layer's centre confirms it geometrically.

    The page draws at most one frame per 40 ms, so the frames are pumped at 40 ms but started at 38 ms:
    the grid is then not a multiple of the growth's own 1.5 s + 0.6 s + 1.5 s, and the last frame
    before the shrink ends lands on ms 13398 — 2 ms before the model reaches exactly 1.0 at 13400.
    """
    first, frames = _run(step=40, ticks=400, start=38)   # 16 s: one whole 14.4 s cycle and a bit
    assert first["frames"] == 1 and first["queued"] == 1, "the animation did not start"
    assert all(frame["mark"] == 26 for frame in frames), "the mark lost dots"

    drawn = _drawn(frames)
    assert drawn, "the growth layer never drew anything"
    box = drawn[0]["k"]                                  # 432 device px / (24 units x 10)
    assert box > 0
    top = max(frame["k"] for frame in drawn)
    assert top / box == pytest.approx(10.0, rel=0.002), \
        "the wheel reached %.2f times its box, not ten" % (top / box)

    # the rim, in device pixels, grows by the same ten times: the same fact, measured as geometry
    base_rim = [frame["rim"] for frame in frames
                if frame["big"] and abs(frame["k"] - box) < 1e-9 and frame["ms"] < 9_800]
    hold = [frame for frame in drawn if abs(frame["k"] - top) < 1e-9]
    assert base_rim and hold, "the wheel's hold was never drawn"
    assert hold[0]["rim"] / base_rim[0] == pytest.approx(10.0, rel=0.002)

    # and it comes back: the last frame the layer drew is at the mark's own size again
    last = drawn[-1]
    assert last["ms"] > hold[-1]["ms"], "the wheel never shrank"
    assert last["k"] / box == pytest.approx(1.0, abs=0.005), \
        "the wheel came back to %.4f of its box, not 1" % (last["k"] / box)

    # the times the driver asked for, read off the frames: ~1.5 s up, a hold, ~1.5 s down
    growing = [frame["ms"] for frame in drawn if box * 1.02 < frame["k"] < top * 0.999]
    assert growing, "no frame caught the wheel between its box and its full size"
    up = (hold[0]["ms"] - growing[0]) / 1000.0
    assert 1.3 <= up <= 1.7, "the growth took %.2f s, not about 1.5 s" % up
    assert len(hold) * 0.040 >= 0.4, "the hold is too short to read the blue and red spokes"
    assert (last["ms"] - hold[-1]["ms"]) / 1000.0 <= 1.6, "the shrink is longer than about 1.5 s"

    # the layer is empty again before the dots leave for the racing line
    after = [frame for frame in frames if frame["ms"] > last["ms"]]
    assert after and all(frame["big"] == 0 for frame in after), \
        "the grown wheel is left on the page after the shrink"


def test_the_hub_never_moves_and_the_layer_is_cut_off_by_the_window(pages) -> None:
    """The driver's condition: the hub stays exactly on the logo's spot, so the big wheel is cropped
    by the window's top edge (and on a narrow window by its left) and nothing moves to fit it.

    The stub puts the mark's box at (100, 40)–(121.6, 61.6): its centre is (110.8, 50.8). The layer is
    ten times the mark's 21.6 px, so its box is 216 px and its top is 50.8 - 108 = -57.2 px — above
    the window's top edge, which is the crop. Read back on every frame of the growth: the hub is the
    layer's centre, the layer's place never changes, and it matches the mark's centre.
    """
    _first, frames = _run(step=40, ticks=400)
    drawn = _drawn(frames)
    assert drawn
    hub_x, hub_y = 110.8, 50.8
    ratio = 2.0
    for frame in drawn:
        assert frame["size"] == "216px", frame["size"]         # ten times the mark's 21.6 px
        assert float(frame["left"][:-2]) == pytest.approx(2.8, abs=1e-6), frame["left"]
        assert float(frame["top"][:-2]) == pytest.approx(-57.2, abs=1e-6), frame["top"]
        # the drawn wheel's centre is the layer's centre, which is the mark's centre on the page
        centre = (float(frame["left"][:-2]) + float(frame["size"][:-2]) / 2,
                  float(frame["top"][:-2]) + float(frame["size"][:-2]) / 2)
        assert centre == (pytest.approx(hub_x), pytest.approx(hub_y))
        page_hub = (frame["hub"][0] / ratio + float(frame["left"][:-2]),
                    frame["hub"][1] / ratio + float(frame["top"][:-2]))
        assert page_hub[0] == pytest.approx(hub_x, abs=0.01)
        assert page_hub[1] == pytest.approx(hub_y, abs=0.01)
    # the crop: the box reaches past the window's top edge, and nothing was moved to avoid it
    assert float(drawn[0]["top"][:-2]) < 0


def test_the_wheel_grows_on_every_cycle_and_carries_its_blue_and_red(pages) -> None:
    """Two cycles pumped: the wheel reaches ten times twice, 14.4 s apart, and the spokes keep the
    blue and the red L13 gave them — the growth is the same wheel, not a second drawing of it."""
    _first, frames = _run(step=40, ticks=760)             # 30.4 s: two cycles and a bit
    drawn = _drawn(frames)
    box = drawn[0]["k"]
    top = max(frame["k"] for frame in drawn)
    at_the_top = [frame["ms"] for frame in drawn if abs(frame["k"] - top) < 1e-9]
    # the frames at full size, grouped into one hold per cycle
    holds = []
    for ms in at_the_top:
        if not holds or ms - holds[-1][-1] > 1_000:
            holds.append([ms])
        else:
            holds[-1].append(ms)
    assert len(holds) == 2, "the wheel grew %d time(s) in two cycles" % len(holds)
    assert holds[1][0] - holds[0][0] == pytest.approx(14_400, abs=80), \
        "the cycle is %.1f s, not 14.4 s" % ((holds[1][0] - holds[0][0]) / 1000.0)
    assert top / box == pytest.approx(10.0, rel=0.002)
    for hold in holds:
        frame = next(frame for frame in drawn if frame["ms"] == hold[0])
        blue, red, page = _colours(frame)
        assert blue and red, "the grown wheel lost its blue or red spoke: %s" % (frame["colours"],)
        assert page >= 10, "the third spoke is no longer the page's own colour"
        assert frame["big"] == 26, "the wheel is not made of the same 26 dots"


def test_with_reduced_motion_the_wheel_grows_not_at_all() -> None:
    """The OS setting still wins: one still frame, and the growth layer stays empty for ever."""
    first, frames = _run(reduced=True, step=16, ticks=40)
    assert first["frames"] == 1 and first["dots"] == 26, "reduced motion drew %s" % first
    assert first["queued"] == 0, "reduced motion asked for another frame"
    assert first["layer"] == 0, "the growth layer was sized under reduced motion"
    assert frames == [], "reduced motion kept animating"
