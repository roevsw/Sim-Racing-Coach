"""G18 — the mark before "Sim Coach": one canvas, three scenes, nothing fetched.

The driver's request (FIX-LIST G18, 2026-11-30) is a small, quiet, monochrome cloud of dots cycling
through three racing scenes made of the *same* dots — a racing line, a car with a speed trail, a
wheel turning — morphing from one into the next for ever, about the height of the title, drawn in
code (no video, nothing from the internet), in the colour-mode colours (G11), one still frame when
Windows asks for reduced motion, and next to no CPU.

What a server-side test can honestly pin:

* the markup is in the header of **every** page, once, before the title, and nothing else in the
  header moved;
* the script carries no URL, no image, video, font or request of any kind, and the canvas no source;
* the three scenes exist, are the three the driver asked for, and the cycle wraps from the third
  back to the first;
* with `prefers-reduced-motion` the script draws exactly one frame and never asks for another;
* each scene really is the shape it claims — a closed circuit sampled denser in the corners, a
  fading trail, a rim — and the dots never leave the canvas.

The last four are **executed**, not read, wherever a JavaScript engine is installed: `quickjs` is a
development extra, so — exactly like `tests/test_tabs.py`'s parse check — that part is a skip on the
rig and the rest still runs. Nothing here can judge the look: the driver does that.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from real_drives import drive, require

from ingest.synthetic import SyntheticTrack, write_session
from installer import script_check as scripts

REPO = Path(__file__).resolve().parents[1]
TABS = ("report", "graphs", "lines", "session")

#: The browser the mark is drawn in, cut down to what the script touches: one canvas, a 2-D context
#: that records each dot it fills, `matchMedia` so the reduced-motion branch can be chosen, and a
#: `requestAnimationFrame` queue the test pumps by hand. `pump` answers with JSON, because that is
#: the one shape `quickjs` hands back to Python without ceremony.
STUB = r"""
var REDUCED = false;
var FRAMES = [];            // [x, y, radius, alpha] of every dot of the last frame drawn
var FRAME_COUNT = 0;        // how many frames were drawn at all
var QUEUE = [];             // the frames the page has asked for
var NOW = 0;
var CTX = {
  globalAlpha: 1, fillStyle: '', path: null,
  setTransform: function () {},
  clearRect: function () { FRAME_COUNT += 1; },
  beginPath: function () { this.path = null; },
  arc: function (x, y, r) { this.path = [x, y, r]; },
  fill: function () {
    if (this.path) FRAMES.push([this.path[0], this.path[1], this.path[2], this.globalAlpha,
                                this.fillStyle]);   // L13: the colour each dot was filled with
  }
};
var MARK = {
  width: 44, height: 44, clientWidth: 21.6,
  getContext: function () { return CTX; }
};
var document = {
  readyState: 'complete',
  getElementById: function (id) { return id === 'logomark' ? MARK : null; },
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
function pump(step, count) {
  var drawn = [];
  for (var i = 0; i < count; i += 1) {
    if (!QUEUE.length) break;
    var callback = QUEUE.shift();
    NOW += step;
    FRAMES = [];
    callback(NOW);
    if (FRAMES.length) drawn.push(FRAMES);
  }
  return JSON.stringify(drawn);
}
"""


def _run(reduced: bool = False, step: int = 40, ticks: int = 320):
    """Load the shipped script into the stub browser and pump its frame queue.

    Answers `(first, drawn)`: `first` is what happened on load (frames drawn, frames asked for,
    dots in the last frame), `drawn` is one entry per frame the loop drew, each a list of
    `[x, y, radius, alpha]`. A pumped frame is drawn at `step * (index + 1)` milliseconds.
    """
    quickjs = pytest.importorskip("quickjs")
    from core.serve import _logo_js

    context = quickjs.Context()
    context.eval(STUB)
    context.eval("REDUCED = %s;" % ("true" if reduced else "false"))
    context.eval(_logo_js())
    first = {"frames": context.eval("FRAME_COUNT"),
             "queued": context.eval("QUEUE.length"),
             "dots": context.eval("FRAMES.length")}
    drawn = json.loads(str(context.eval("pump(%d, %d)" % (step, ticks))))
    return first, drawn


def _gaps(frame) -> list[float]:
    """Distance from each dot of the cloud to the next one, round the ring."""
    out = []
    for index, dot in enumerate(frame):
        x, y = dot[0], dot[1]
        nx, ny = frame[(index + 1) % len(frame)][:2]
        out.append(((nx - x) ** 2 + (ny - y) ** 2) ** 0.5)
    return out


@pytest.fixture(scope="module")
def folder(tmp_path_factory) -> Path:
    base = tmp_path_factory.mktemp("g18")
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


# --------------------------------------------------------------------- the markup, where it has to be
def test_the_mark_is_in_the_header_of_every_page_just_before_the_title(pages) -> None:
    """One canvas, inside the `h1`, before "Sim Coach" — on the run page, History and all four tabs.

    G24 adds a second canvas, the wheel's growth layer. It is in the body, never in the header (so the
    header line cannot move while the wheel grows), and it is not the mark: this test counts both and
    says where each of them sits.
    """
    wanted = ('<canvas class="logomark" id="logomark" width="44" height="44" aria-hidden="true">'
              '</canvas>')
    for name, page in pages.items():
        assert page.count(wanted) == 1, name
        assert page.count("<canvas") == 2, name          # the mark, and G24's growth layer
        assert page.count('<body>\n<canvas class="logogrow" id="logogrow" aria-hidden="true">'
                          '</canvas>\n') == 1, name    # in the body, before anything that can move
        header = page[page.index("<h1>") + 4:page.index("</h1>")]
        assert wanted in header, name
        assert header.index(wanted) < header.index("Sim Coach"), name


def test_nothing_else_in_the_header_changed(pages) -> None:
    """The whole header line, pinned: the link, the mark, the title, the version — nothing moved."""
    from core import serve

    wanted = ('<h1><a href="/" style="color:inherit;text-decoration:none">'
              '<canvas class="logomark" id="logomark" width="44" height="44" aria-hidden="true">'
              '</canvas>Sim Coach</a> <span class="muted">v' + serve.APP_VERSION + '</span></h1>')
    for name, page in pages.items():
        assert wanted in page, name


def test_the_mark_is_the_height_of_the_title_in_the_page_colour(pages) -> None:
    """A quiet square next to the title, painted in the page's text colour, so G11's three modes
    need no second drawing: white keeps --fg dark, grey and dark keep it readable."""
    page = pages["main"]
    start = page.index(".logomark {")
    rule = page[start:start + 240]
    assert "width: 1.35rem" in rule and "height: 1.35rem" in rule, rule
    assert "color: var(--fg)" in rule, rule
    assert "--fg: #1d1d1f" in page and "--fg: #e8e8ec" in page, "the G11 modes are not in the page"


# ------------------------------------------------------------------------ nothing fetched, ever
def test_the_mark_fetches_nothing_from_anywhere() -> None:
    """No URL, no image, no video, no font, no request: the mark is drawn from numbers."""
    from core import serve

    code = serve._logo_js()
    assert code.strip(), "the logo script is empty"
    for forbidden in ("http", "https", "www.", "//cdn", "fetch(", "XMLHttpRequest", "import(",
                      ".src", "url(", "new Image", "navigator", "WebSocket", "data:", "<img"):
        assert forbidden not in code, forbidden
    assert "src" not in serve._logo_html()
    for page in (serve._page("", ""),):
        assert "<img" not in page and "<video" not in page and "<iframe" not in page
        assert "<link" not in page


def test_no_page_of_the_app_points_at_the_internet(pages) -> None:
    """The whole page, not just the mark: no image, video, frame or stylesheet from anywhere."""
    for name, page in pages.items():
        for forbidden in ("<img", "<video", "<iframe", "<link"):
            assert forbidden not in page, (name, forbidden)
        assert "src=" not in page, name


# --------------------------------------------------------------------- three scenes, morphing, forever
def test_the_three_scenes_the_driver_asked_for_are_the_cycle() -> None:
    """Racing line -> car with trail -> wheel -> racing line: the next scene after the third is the
    first, and no code ever ends the loop."""
    from core import serve

    code = serve._logo_js()
    for scene in ("sceneLine", "sceneCar", "sceneWheel"):
        assert "function " + scene in code, scene
    assert "const SCENES = [sceneLine, sceneCar, sceneWheel];" in code, "the cycle is not three scenes"
    assert "(index + 1) % 3" in code, "the cycle does not wrap from the wheel back to the line"
    assert "MORPH" in code and "function smooth(" in code, "the scenes do not morph into each other"
    assert "requestAnimationFrame" in code, "nothing animates"
    assert "cancelAnimationFrame" not in code, "the loop can be stopped: it is endless"


def test_the_still_frame_is_drawn_before_reduced_motion_is_asked() -> None:
    """`prefers-reduced-motion` must still show the mark: one frame, then no frame request."""
    from core import serve

    code = serve._logo_js()
    begin = code[code.index("function begin()"):]
    assert "prefers-reduced-motion" in code, "the OS's reduced-motion setting is not read"
    assert "draw(0)" in begin, "the first frame is not drawn on load"
    assert begin.index("draw(0)") < begin.index("if (calm()) return;"), \
        "the still frame is drawn after the reduced-motion check"
    assert "query.addEventListener" in code, "a change of the OS setting is not followed"


# ------------------------------------------------------------- the same thing on a real recording
def test_the_mark_is_on_the_page_of_a_real_drive(tmp_path) -> None:
    """The rig's own Imola folder, rendered through the app: the header is the header on every page,
    so the mark must be there too — and the page must still carry nothing from the internet.

    The folder is the drive the development checkout carries under `.scratch/` and the rig keeps in `sessions/`
    (`tests/real_drives.py` looks in both), so a machine with neither skips this one test and nothing
    else.
    """
    from fastapi.testclient import TestClient

    from core import serve

    folder = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
    require(folder, "the 2026-11-30 Imola native recording")

    previous_sessions, previous_service = serve.SESSIONS_DIR, serve._service
    serve.SESSIONS_DIR, serve._service = folder.parent, None
    serve._REPORT_CACHE.clear()
    try:
        page = TestClient(serve.app).get(f"/session/{folder.name}?tab=report").text
    finally:
        serve.SESSIONS_DIR, serve._service = previous_sessions, previous_service
        serve._REPORT_CACHE.clear()

    assert 'id="logomark"' in page
    header = page[page.index("<h1>") + 4:page.index("</h1>")]
    assert header.index('id="logomark"') < header.index("Sim Coach")
    assert scripts.check_page(page, "imola") == [], scripts.report(
        scripts.check_page(page, "imola"))
    assert "<img" not in page and "src=" not in page


# --------------------------------------------------------------------------------- executed: quickjs
def test_with_reduced_motion_the_mark_is_one_still_frame_and_nothing_is_requested() -> None:
    first, drawn = _run(reduced=True, step=16, ticks=40)
    assert first["frames"] == 1, "reduced motion drew %d frames" % first["frames"]
    assert first["dots"] == 26, "the still frame has %d dots" % first["dots"]
    assert first["queued"] == 0, "reduced motion asked for another frame"
    assert drawn == [], "reduced motion kept animating"


def test_the_loop_draws_the_cloud_and_keeps_to_a_quiet_frame_rate() -> None:
    """4.8 s at a 60 Hz page: every dot drawn each time, and at most ~25 frames a second."""
    first, drawn = _run(reduced=False, step=16, ticks=300)
    assert first["frames"] == 1 and first["queued"] == 1, "the animation did not start"
    assert len(drawn) >= 60, "only %d frames in 4.8 s" % len(drawn)
    assert len(drawn) <= 25 * 4.8 + 2, "%d frames in 4.8 s is more than 25 a second" % len(drawn)
    assert all(len(frame) == 26 for frame in drawn), "a frame lost dots"


def test_every_dot_stays_inside_the_canvas() -> None:
    """A dot drawn past the edge is a crop: the whole cloud has to fit in the 24 x 24 box."""
    _first, drawn = _run(step=40, ticks=320)
    assert drawn
    for frame in drawn:
        for dot in frame:
            x, y, radius, alpha = dot[0], dot[1], dot[2], dot[3]
            assert -0.001 <= x - radius and x + radius <= 24.001, (x, radius)
            assert -0.001 <= y - radius and y + radius <= 24.001, (y, radius)
            assert 0.0 <= alpha <= 1.0, alpha
            assert 0.0 < radius <= 1.5, radius


def test_the_three_scenes_are_the_shapes_they_claim() -> None:
    """Sampled one second into each scene (HOLD + MORPH = 3.6 s, so frame k is 40 ms later each time):
    (1) a closed circuit, denser in the corners than on the straights; (2) one car dot with a trail
    that fades and a leader larger than the rest; (3) a rim of dots round the centre."""
    _first, drawn = _run(step=40, ticks=320)
    # frame k is drawn at 40 * (k + 1) ms: scene 1 holds 0-2.6 s, scene 2 3.6-6.2 s, scene 3 7.2-9.8 s
    line, car, wheel = drawn[24], drawn[99], drawn[189]     # ms 1000, 4000, 7600

    xs = [dot[0] for dot in line]
    ys = [dot[1] for dot in line]
    assert max(xs) - min(xs) > 0.6 * 24 and max(ys) - min(ys) > 0.6 * 24, "the circuit is a smudge"
    gaps = _gaps(line)
    assert max(gaps) > 1.6 * min(gaps), \
        "the samples are evenly spaced: they do not bunch in the corners (%.2f..%.2f)" % (
            min(gaps), max(gaps))

    head = [dot[3] for dot in car[:12]]
    assert head == sorted(head, reverse=True), "the trail does not fade behind the car"
    assert car[0][3] > 0.8 > car[-1][3], "there is no bright car dot and no fading tail"
    assert car[0][2] > car[1][2], "the car dot is no bigger than its trail"

    on_the_rim = [dot for dot in wheel
                  if abs(((dot[0] - 12) ** 2 + (dot[1] - 12) ** 2) ** 0.5 - 8.3) < 0.01]
    assert len(on_the_rim) >= 12, "the wheel has no rim (%d dots on it)" % len(on_the_rim)


def test_the_mark_is_one_of_the_scripts_the_syntax_gate_checks(pages) -> None:
    """The mark's block goes through `installer/script_check.py` like every other: no native dialog,
    no string closed by a newline, balanced braces."""
    for name, page in pages.items():
        problems = scripts.check_page(page, name)
        assert not problems, scripts.report(problems)


def test_the_wheel_spokes_carry_blue_and_red() -> None:
    """L13 (driver, 2026-12-01): two spokes of the wheel are blue and red, the third the page colour.

    The wheel is the third scene, so the frame to look at is one well inside it (each scene holds
    2.6 s and the wheel is 7.2–10.8 s into the cycle). Every dot carries its own fill colour (the
    script sets `fillStyle` per dot, one fill per dot), so the stub records it and the colours can be
    read back: `dotColour()` mixes the page colour (29,29,29 here) toward the spoke's RGB.
    """
    _first, drawn = _run(step=40, ticks=225)          # 40 ms x 225 = 9.0 s: inside the wheel's hold
    wheel = next((frame for frame in reversed(drawn) if len(frame) >= 20), None)
    assert wheel is not None, "the wheel frame was never drawn"
    colours = [dot[4] for dot in wheel]
    def rgb(text: str) -> tuple[int, int, int]:
        numbers = [int(part) for part in text.replace("rgba(", "").replace("rgb(", "")
                   .replace(")", "").split(",")[:3]]
        return numbers[0], numbers[1], numbers[2]
    parsed = [rgb(text) for text in colours]
    blue = [c for c in parsed if c[2] > c[0] + 40 and c[2] > c[1] + 40]
    red = [c for c in parsed if c[0] > c[1] + 40 and c[0] > c[2] + 40]
    assert blue, f"no blue spoke in the wheel frame: {parsed}"
    assert red, f"no red spoke in the wheel frame: {parsed}"
    # the third spoke stays the page's own colour: one fill per dot, and most dots are still the page
    assert sum(1 for c in parsed if c == (29, 29, 29)) >= 10
