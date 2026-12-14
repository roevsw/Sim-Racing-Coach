"""G21 — the Session tab's three animations: the progress table drawing in (9), the sector
grid flashing its purple, green and yellow (11), and the ★ glint on the lap strip (4).

The release's contract (FIX-LIST G21, the driver's request of 2026-12-01) is what these tests pin:

* **an animation is an entrance, never the drawing.** The panels are the page's own markup and its
  own numbers; the block lends them inline styles for under a second and then takes every one of
  them away, so the last frame is the still page. With `off`, with `calm` (neither animation
  teaches anything, so `calm` keeps neither) or with `prefers-reduced-motion: reduce`, nothing is
  touched at all and the page is complete the moment it arrives — no inline opacity anywhere.
* **the switch is asked**, by name: `simcoachMotionOn('progress', false)` and
  `simcoachMotionOn('sectors', false)`. `false` is the caller's own declaration that this teaches
  nothing, which is what keeps it out of Calm.
* **and it is asked in the first frame**, not while the parser is still in the body: `_page` prints
  the asking side after `{body}`, so `window.simcoachMotionOn` does not exist yet when this block
  runs. The block therefore writes nothing at parse time and asks in its one deciding frame; a page
  whose switch says no asks that frame and writes no style at all, and a page that carries no asking
  side (an older frame) draws nothing rather than guessing. Two tests catch that mistake, which
  a first version of this block had and a later check found:
  `test_nothing_is_written_until_the_switch_has_answered` and
  `test_a_page_with_no_asking_side_draws_nothing`.
* **short, once, and no new timer.** One frame at a time, none after the last, none at all while
  `document.hidden`, and no `setInterval`/`setTimeout` in the block (the page's own 2 s poll stays
  the only interval — `test_g21_motion.py::test_the_page_poll_is_not_made_more_frequent`).
* **the ★ is the shared `.glint` span.** The CSS lives in `core.serve._MOTION_CSS` (the shared region, the
  one stylesheet every page already carries): this tab adds the class to its own ★ and nothing else.

The pure-Python half runs everywhere, including the rig, where `quickjs` is not installed: it reads
the served page and the measured data and compares them number for number. The executed half builds
a small DOM from the *served page* — the same row and cell counts, the same backgrounds — runs the
page's own `<script>` block in quickjs, pumps `requestAnimationFrame` by hand and compares the states
before, during and after. A skipped executed half on the rig is honest; here it must run.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest
from real_drives import drive, needs

from ingest.synthetic import SyntheticTrack, write_session

#: 13 laps, 168 MB: the sector grid the driver actually reads — 13 rows of 200 m micro-sectors.
DRIVE_1603 = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")

#: The one line that finds the Session tab's block among the page's scripts.
MARKER = "simcoachMotionOn(name, false)"


# --------------------------------------------------------------------------------------- fixtures
def _later_drive(folder: Path, date_utc: str) -> Path:
    """A second drive of the same track and car, the same laps, its own date — a second row.

    `write_session` stamps one date; the progress table lists every sibling session of this track
    and car, so a copy with its own `date_utc` is what gives the table two rows to draw in. Two
    sessions of one source are never folded into one row (`analysis.series._same_drive`).
    """
    target = folder.parent / ("2026-01-0%s_0000_ams2_test-ring_f-hit-g1" % date_utc[9:10])
    shutil.copytree(folder, target)
    meta = json.loads((target / "session.json").read_text(encoding="utf-8"))
    meta["date_utc"] = date_utc
    (target / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return target


@pytest.fixture(scope="module")
def base(tmp_path_factory) -> Path:
    """One track, two drives of it: the progress table has two rows and the grid has real cells."""
    folder = tmp_path_factory.mktemp("g21m3")
    first = write_session(folder, SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=10),
                          laps=3, hz=30.0)
    _later_drive(first, "2026-01-05T00:00:00Z")
    return folder


@pytest.fixture()
def client(base, monkeypatch):
    """`(TestClient, serve, the session's folder name)` over the two synthetic drives."""
    from fastapi.testclient import TestClient

    from core import serve

    session = sorted(path.name for path in base.iterdir() if (path / "session.json").is_file())[0]
    previous_sessions, previous_service = serve.SESSIONS_DIR, serve._service
    serve.SESSIONS_DIR, serve._service = base, None
    serve._REPORT_CACHE.clear()
    try:
        yield TestClient(serve.app), serve, session
    finally:
        serve.SESSIONS_DIR, serve._service = previous_sessions, previous_service
        serve._REPORT_CACHE.clear()


@pytest.fixture()
def page(client) -> str:
    test_client, _serve, session = client
    response = test_client.get(f"/session/{session}?tab=session")
    assert response.status_code == 200
    return response.text


def _blocks(page: str) -> list[str]:
    return re.findall(r"<script>(.*?)</script>", page, re.S)


def _entrance(page: str) -> str:
    """The Session tab's own entrance block, as the browser receives it."""
    found = [code for code in _blocks(page) if MARKER in code]
    assert len(found) == 1, f"the Session tab carries {len(found)} entrance blocks"
    return found[0]


def _progress_rows(page: str) -> list[str]:
    """The progress table's data rows, header excluded."""
    start = page.index("<table id='progress'>")
    table = page[start:page.index("</table>", start)]
    return re.findall(r"<tr>(.*?)</tr>", table, re.S)[1:]


def _grid(page: str) -> list[list[tuple[str, str]]]:
    """Every sector row with its cells as `(background, title)`, in page order."""
    rows = []
    for row in re.findall(r"<div class='sectorrow'>.*?</div></div>", page, re.S):
        rows.append(re.findall(r"<span class='sector' style='background:([^']*)' title='([^']*)'",
                               row))
    return rows


def _strip(page: str) -> list[tuple[int, str]]:
    """The lap strip's rows: `(lap number, the glint span after it, or "")`.

    Only the strip's anchors start this way — the sector grid below it uses the same `lapno` span
    with no star in it (G25).
    """
    return [(int(number), star or "") for number, star in re.findall(
        r"<a class='laprow[^']*' href='[^']*' title='[^']*'><span class='lapno'>(\d+)"
        r"( <span class='glint'>★</span>)?", page)]


# ------------------------------------------------------------------ 1. what the page carries
def test_the_session_page_carries_the_entrance_inside_its_own_body(page) -> None:
    """One block, inside the Session body, after the two panels it animates — not in the frame."""
    code = _entrance(page)
    body = page.index("<div class='tabbody'>")
    assert page.count(code) == 1, "the entrance script is on the page twice"
    assert page.index(code) > body, "the entrance script is not inside the Session body"
    assert page.index(code) > page.index("class='sectorrow'"), "the block runs before the grid"
    assert page.index(code) > page.index("<table id='progress'>"), "the block runs before the table"
    assert page.index(code) < page.index("</body>"), "the block is outside the page"


def test_the_two_animations_ask_the_switch_by_name(page) -> None:
    """`progress` and `sectors`, each with `teaches = false`: they are decoration, not lessons."""
    code = _entrance(page)
    assert "window.simcoachMotionOn(name, false)" in code, \
        "the block does not ask the switch's asking side"
    assert "motionOn('progress')" in code, "the progress table asks nothing"
    assert "motionOn('sectors')" in code, "the sector grid asks nothing"
    for other in ("'glint'", "'replay'", "'gainmap'", "'cursor'", "'cardot'", "'waiting'"):
        assert other not in code, f"the Session entrance asks about {other}"
    # one authority: the block never reads the attribute or the media query itself
    assert "data-motion" not in code, "the block reads the switch's attribute instead of asking"
    assert "matchMedia" not in code, "the block answers reduced motion itself"


def test_the_entrance_adds_no_timer_and_no_second_motion_global(page) -> None:
    """The recorder's cost: one frame at a time. The page's 2 s poll stays the only interval."""
    code = _entrance(page)
    for timer in ("setInterval", "setTimeout", "setImmediate"):
        assert timer not in code, f"the entrance uses {timer}"
    assert "window.simcoachMotion =" not in code, "a second motion global"
    assert "window.simcoachMotionOn =" not in code, "the asking side is rewritten here"
    assert "requestAnimationFrame" in code and "cancelAnimationFrame" in code
    assert "document.hidden" in code, "the page would ask for frames while it is hidden"


def test_the_entrance_writes_no_number_no_colour_and_no_element(page) -> None:
    """It lends the page opacity and a few pixels; it never draws. Colour and number stay the
    server's, and it reads no layout back (no forced reflow on a page the recorder shares)."""
    code = _entrance(page)
    for forbidden in ("innerHTML", "textContent", "createElement", "appendChild", "className",
                      "classList", "var(--s-", "#", "style.background", "getBoundingClientRect"):
        assert forbidden not in code, f"the entrance touches {forbidden}"
    assert "rgb(" not in code and "px;background" not in code


# --------------------------------------------------------- 2. the still rendering, number by number
def _progress_numbers(folder: Path) -> list[tuple[str, float, int]]:
    """`(session name, best lap in seconds, laps driven)` from the series the tab prints."""
    from analysis import series

    data = series.build(folder, "progress")          # the very call `_series_cached` makes
    columns = {entry["label"]: entry["values"] for entry in data["series"]}
    return [(name, float(columns["best lap"][index]), int(columns["laps driven"][index]))
            for index, name in enumerate(data["x"]["values"])]


def test_the_progress_table_is_todays_table_row_for_row(base, client, page) -> None:
    """The numbers the page prints are the ones `analysis.series` measured, to three decimals."""
    _test_client, _serve, session = client
    rows = _progress_numbers(base / session)
    assert len(rows) >= 2, "one row proves nothing about the stagger"
    printed = _progress_rows(page)
    assert len(printed) == len(rows), (len(printed), len(rows))
    for markup, (name, time_s, laps) in zip(printed, rows):
        assert f"<td>{'%.3f' % time_s}" in markup, (markup, time_s)
        assert f"<td>{laps}</td>" in markup, (markup, laps)
        assert f"{name}</td>" in markup, (markup, name)
    # the entrance is not in the HTML: with the switch off the table is complete, with nothing to undo
    table = page[page.index("<table id='progress'>"):page.index(
        "</table>", page.index("<table id='progress'>"))]
    assert "opacity" not in table and "transform" not in table, table[:400]
    assert "style=" not in table, "the still table carries an inline style"


def test_the_sector_grid_is_todays_grid_cell_for_cell(base, client, page) -> None:
    """Every cell keeps the colour and the time the measurement gave it, and no style of ours."""
    from analysis import series

    _test_client, _serve, session = client
    folder = base / session
    data = series.build(folder, "sector_grid")       # the very call `_series_cached` makes
    assert data.get("available") and data.get("marks"), "the fixture has no sector grid"
    laps, sectors = list(data["meta"]["laps"]), int(data["meta"]["sectors"])
    drawn = _grid(page)
    assert len(drawn) == len(laps), (len(drawn), len(laps))
    by_key = {(mark["lap"], mark["sector"]): mark for mark in data["marks"]}
    colours = {"purple": "var(--s-purple)", "green": "var(--s-green)",
               "yellow": "var(--s-yellow)", None: "var(--sector-none)"}
    for number, row in zip(laps, drawn):
        assert len(row) == sectors, (number, len(row), sectors)
        for sector, (background, title) in enumerate(row, start=1):
            mark = by_key.get((number, sector)) or {}
            assert background == colours[mark.get("colour")], (number, sector, background)
            assert title.startswith(f"lap {number} sector {sector} "), (number, sector, title)
            if mark.get("time_s") is not None:
                assert f"{float(mark['time_s']):.3f} s" in title, (number, sector, title)
            assert "opacity" not in background and "transform" not in background
    # the page's count is the measurement's: one row per lap the grid measured
    assert len(drawn) == len(data["meta"]["laps"])


def test_an_invalid_lap_is_hidden_from_the_grid_by_the_server_and_not_by_us(client) -> None:
    """The filter is the server's (G13): the block never hides, greys or re-colours a cell."""
    test_client, _serve, session = client
    shown = test_client.get(f"/session/{session}?tab=session&hide=0").text
    hidden = test_client.get(f"/session/{session}?tab=session&hide=1").text
    assert _grid(shown) and _grid(hidden)
    assert len(_grid(hidden)) <= len(_grid(shown))
    for page in (shown, hidden):
        code = _entrance(page)
        assert "display" not in code
        assert "hidden" not in code.replace("document.hidden", "")


# ------------------------------------------------------------------- 3. the ★ is a glint span
def test_the_session_strip_stars_the_best_lap_inside_the_glint_span(client, page) -> None:
    """Item 4: one ★, on the best lap's row, in the shared `.glint` span — and the row still reads
    `n ★`. The progress table's own ★ marks another session's best lap, not the lap to chase on
    this tab, and is deliberately left alone."""
    _test_client, serve, session = client
    report = serve.analysis_report(session)
    assert page.count("class='glint'") == 1, page.count("class='glint'")
    starred = [number for number, star in _strip(page) if star]
    assert starred == [report["best_lap"]], (starred, report["best_lap"])
    assert dict(_strip(page))[report["best_lap"]] == " <span class='glint'>★</span>"
    for number, star in _strip(page):
        if number != report["best_lap"]:
            assert star == "", (number, star)
    # the same rows as the report's own laps with a printed time
    assert len(_strip(page)) == len([lap for lap in report["laps"] if lap.get("time_s")])


def test_the_glint_class_is_the_shared_one_and_the_session_brings_no_style_of_its_own(page) -> None:
    """The animation is `serve._MOTION_CSS`'s (the shared region, on every page): the Session tab only
    puts the class on its ★. Where that stylesheet is on the build, this also pins the seam it must
    keep: the glint runs in `full` only and `prefers-reduced-motion` stills it."""
    from core import serve

    code = _entrance(page)
    assert "glint" not in code, "the Session tab animates the ★ itself"
    assert "@keyframes" not in code
    if ".glint" in serve._MOTION_CSS:                      # the shared stylesheet, once merged
        assert "@keyframes" in serve._MOTION_CSS
        assert 'html[data-motion="full"] .glint' in serve._MOTION_CSS, \
            "the glint is not gated to full"
        assert "prefers-reduced-motion: reduce" in serve._MOTION_CSS, \
            "the glint is not stilled by reduced motion"


# ------------------------------------------------------- 4. executed: the entrance, in quickjs
#: A DOM cut down to what the Session entrance touches: a progress table with rows, sector rows
#: with cells, a document that records the frames asked for and the listeners bound to it. Every
#: row and cell is built from the served page's own markup, so the numbers under test are the
#: page's numbers.
STUB = r"""
var __byId = {};
var QUEUE = [];
var NEXT = 0;
var HANDLERS = {};
var NOW = 0;
var REDUCED = false;
var MODE = 'full';
var ROWS = 0;               // the progress table's data rows, from the served page
var GRID = [];              // [[background, ...], ...] per sector row, from the served page
var progressRows = [];
var sectorRows = [];
function El(tag) {
  return {
    tagName: tag, attrs: {}, style: {}, _on: {},
    setAttribute: function (k, v) { this.attrs[k] = String(v); },
    getAttribute: function (k) { return k in this.attrs ? this.attrs[k] : null; },
    addEventListener: function (type, fn) { (this._on[type] = this._on[type] || []).push(fn); }
  };
}
function row(background) {
  var node = El('tr');
  if (background) node.style.background = background;
  return node;
}
function build() {
  progressRows = [];
  for (var r = 0; r < ROWS; r += 1) progressRows.push(row(null));
  __byId['progress'] = {rows: [El('tr')].concat(progressRows)};
  sectorRows = [];
  for (var g = 0; g < GRID.length; g += 1) {
    var cells = [];
    for (var c = 0; c < GRID[g].length; c += 1) cells.push(row(GRID[g][c]));
    sectorRows.push({cells: cells, querySelectorAll: function (selector) {
      return selector === '.sector' ? this.cells : [];
    }});
  }
}
var document = {
  hidden: false,
  documentElement: El('html'),
  getElementById: function (id) { return __byId[id] === undefined ? null : __byId[id]; },
  querySelectorAll: function (selector) {
    return selector === '.sectorrow' ? sectorRows : [];
  },
  addEventListener: function (type, fn) { (HANDLERS[type] = HANDLERS[type] || []).push(fn); }
};
var window = globalThis;
window.document = document;
window.matchMedia = function (query) {
  return {matches: REDUCED, media: query, addEventListener: function () {}};
};
window.requestAnimationFrame = function (callback) {
  NEXT += 1;
  QUEUE.push([NEXT, callback]);
  return NEXT;
};
window.cancelAnimationFrame = function (id) {
  QUEUE = QUEUE.filter(function (pair) { return pair[0] !== id; });
};
function pump(step, count) {
  var ran = 0;
  for (var i = 0; i < count; i += 1) {
    if (!QUEUE.length) break;
    var pair = QUEUE.shift();
    NOW += step;
    pair[1](NOW);
    ran += 1;
  }
  return ran;
}
function copy(style) {
  // a CSSStyleDeclaration drops a property set to '': so does this, which is what "no inline style
  // left behind" means for the still page
  var out = {};
  for (var key in style) { if (style[key] !== '') out[key] = style[key]; }
  return out;
}
function state() {
  var out = {rows: [], cells: []};
  for (var r = 0; r < progressRows.length; r += 1) out.rows.push(copy(progressRows[r].style));
  for (var g = 0; g < sectorRows.length; g += 1) {
    for (var c = 0; c < sectorRows[g].cells.length; c += 1) {
      out.cells.push(copy(sectorRows[g].cells[c].style));
    }
  }
  return JSON.stringify(out);
}
function fire(type) {
  var list = HANDLERS[type] || [];
  for (var i = 0; i < list.length; i += 1) list[i]({type: type});
}
"""


def _stub(page: str, *, mode: str = "full", reduced: bool = False,
          hidden: bool = False, ask: bool = True):
    """Load the stub and the page's own entrance block in the order `_page` really emits them.

    `core.serve._page` prints the asking side (`simcoachMotionOn`) **after** the body, so the block
    runs first and only meets that function in its first animation frame — that is the order built
    here, and `ask=False` is the page of an older build, which carries no asking side at all.
    """
    quickjs = pytest.importorskip("quickjs")
    from core import serve

    rows = len(_progress_rows(page))
    grid = [[background for background, _title in row] for row in _grid(page)]
    assert rows and grid, "the fixture has no panel to animate"
    context = quickjs.Context()
    context.eval(STUB)
    context.eval("ROWS = %d; GRID = %s; build();" % (rows, json.dumps(grid)))
    context.eval("MODE = %s; REDUCED = %s; document.hidden = %s;"
                 % (json.dumps(mode), "true" if reduced else "false",
                    "true" if hidden else "false"))
    context.eval("document.documentElement.setAttribute('data-motion', MODE);")
    before = _styles(context)
    context.eval(_entrance(page))                     # the body, as the parser reaches it
    if ask:
        context.eval(serve._motion_ask_js())          # the asking side, after the body
    return context, before


def _styles(context) -> dict:
    return json.loads(str(context.eval("state()")))


def _ran(context) -> int:
    """Pump every frame the page asked for; the count is how many it needed."""
    return int(context.eval("pump(16.7, 200)"))


def test_nothing_is_written_until_the_switch_has_answered(page) -> None:
    """The body runs before the asking side exists (`_page` prints it last): nothing is drawn yet.

    One frame is asked for, and that frame is the question. A block that wrote its first frame while
    parsing would animate a page whose switch says `off` — this is the ordering that prevents it.
    """
    context, before = _stub(page)
    assert context.eval("QUEUE.length") == 1, "the block did not ask for its one deciding frame"
    assert _styles(context) == before, "the block drew before the switch answered"
    context.eval("pump(16.7, 1)")
    assert _styles(context) != before, "the answer was yes (full) but nothing was drawn"
    assert context.eval("QUEUE.length") == 1, "the entrance is not running after a yes"


def test_a_page_with_no_asking_side_draws_nothing(page) -> None:
    """An older frame, or a block run alone: no `simcoachMotionOn` means no entrance, not "full".

    The page must never be drawn in on a guess — the still rendering is the safe answer.
    """
    context, before = _stub(page, ask=False)
    assert context.eval("QUEUE.length") == 1
    assert context.eval("pump(16.7, 3)") == 1, "a page without the switch kept asking for frames"
    assert context.eval("QUEUE.length") == 0
    assert _styles(context) == before, "a page without the switch was drawn in"


def test_in_full_the_first_frame_differs_from_the_last_which_is_the_still_page(page) -> None:
    """The entrance: a frame that is not the still page, then the still page — nothing left behind.

    The first frame is drawn in the deciding frame, before the first paint (so the panels are never
    painted at full opacity first), the last one clears every style the block set, and a cell's own
    `background` is never written at all.
    """
    context, before = _stub(page)
    assert context.eval("QUEUE.length") == 1, "the entrance did not ask for its deciding frame"
    assert context.eval("pump(16.7, 1)") == 1
    first = _styles(context)
    assert first["rows"] and first["cells"]
    for style in first["rows"]:
        assert "opacity" in style and float(style["opacity"]) < 1.0, style
        assert float(style["transform"].split("(")[1].rstrip("px)")) < 0, style
    for style, was in zip(first["cells"], before["cells"]):
        # the cell's colour is the page's: opacity is the only thing written on top of it
        assert set(style) == {"background", "opacity"}, style
        assert style["background"] == was["background"], style
        assert float(style["opacity"]) < 1.0, style
    assert [style.get("background") for style in first["cells"]] == \
        [style.get("background") for style in before["cells"]]
    # a middle frame: further along, still not the still page
    context.eval("pump(40, 4)")
    middle = _styles(context)
    assert float(middle["rows"][0]["opacity"]) > float(first["rows"][0]["opacity"])
    assert float(middle["rows"][0]["opacity"]) < 1.0
    # the end
    assert _ran(context) >= 1
    assert context.eval("QUEUE.length") == 0, "the entrance keeps asking for frames after the end"
    assert _styles(context) == before, "the last frame is not the still page"
    assert context.eval("pump(40, 5)") == 0
    assert _styles(context) == before, "the entrance wrote a style after its last frame"


def test_the_whole_entrance_is_short_and_runs_once(page) -> None:
    """Short and once: well under the 1.2 s the contract allows, and never again."""
    context, before = _stub(page)
    elapsed = 0.0
    for _step in range(200):
        if context.eval("QUEUE.length") == 0:
            break
        context.eval("pump(16.7, 1)")
        elapsed += 16.7
    assert context.eval("QUEUE.length") == 0, "the entrance never finished"
    assert 250.0 <= elapsed <= 1200.0, f"the entrance takes {elapsed:.0f} ms"
    assert _styles(context) == before, "the end of the entrance is not the still page"


def test_with_motion_off_nothing_moves_and_the_page_is_complete_at_once(page) -> None:
    """`off`: the one deciding frame writes nothing, asks for nothing more, and no style is set."""
    context, before = _stub(page, mode="off")
    assert context.eval("QUEUE.length") == 1, "the block did not ask its one deciding frame"
    assert _ran(context) == 1, "a page with motion off asked for more than its deciding frame"
    assert context.eval("QUEUE.length") == 0
    assert _styles(context) == before, "a page with motion off drew something"


def test_calm_keeps_neither_animation_because_neither_teaches(page) -> None:
    """`calm` keeps the four that teach; the progress table and the sector grid are not among them."""
    context, before = _stub(page, mode="calm")
    assert context.eval("QUEUE.length") == 1
    assert _ran(context) == 1, "calm ran a decorative animation"
    assert context.eval("QUEUE.length") == 0
    assert _styles(context) == before


def test_reduced_motion_buys_no_more_than_calm_even_in_full(page) -> None:
    """`prefers-reduced-motion: reduce` answers like calm: the page is complete, and still."""
    context, before = _stub(page, mode="full", reduced=True)
    assert context.eval("QUEUE.length") == 1
    assert _ran(context) == 1, "reduced motion did not still the entrance"
    assert context.eval("QUEUE.length") == 0
    assert _styles(context) == before


def test_a_hidden_page_asks_for_nothing_and_a_page_hidden_half_way_is_finished(page) -> None:
    """The recorder's rule: no frame while the page is not on screen, and no half-drawn panel left
    behind when the driver switches away in the middle of it."""
    context, before = _stub(page, hidden=True)
    assert context.eval("QUEUE.length") == 0, "a hidden page asked for a frame"
    assert _styles(context) == before, "a hidden page was drawn in"
    assert _ran(context) == 0

    context, before = _stub(page)
    context.eval("pump(40, 3)")
    assert _styles(context) != before, "nothing was animating, so this test would prove nothing"
    context.eval("document.hidden = true; fire('visibilitychange');")
    assert context.eval("QUEUE.length") == 0, "a hidden page is still asking for frames"
    assert _styles(context) == before, "the panel was left half drawn"
    assert context.eval("pump(40, 5)") == 0


def test_turning_the_switch_off_finishes_the_entrance_at_once(page) -> None:
    """`off` means nothing moves — including an entrance that is half way through when it is set.

    The switch announces the change on the document (`motionchange`, `core.serve._motion_js`); the
    entrance answers by putting the page back to the still one and asking for no more frames.
    """
    context, before = _stub(page)
    context.eval("pump(40, 2)")
    assert _styles(context) != before, "nothing was animating, so this test would prove nothing"
    context.eval("document.documentElement.setAttribute('data-motion', 'calm'); fire('motionchange');")
    assert context.eval("QUEUE.length") == 0, "calm did not stop a running entrance"
    assert _styles(context) == before, "the panel was left half drawn"
    assert context.eval("pump(40, 5)") == 0


@needs(DRIVE_1603, "the 2026-11-29 16:03 drive")
def test_the_drivers_own_grid_is_drawn_in_under_a_second() -> None:
    """The 13-lap drive: 13 rows of progress and 13 × 21 sector cells, still under 1.2 s.

    The caps in the block are what make that true (40 ms a row up to 460, 16 ms a cell up to 440),
    so the longest table this tab can print is an entrance and not a wait.
    """
    from fastapi.testclient import TestClient

    from core import serve

    previous_sessions, previous_service = serve.SESSIONS_DIR, serve._service
    serve.SESSIONS_DIR, serve._service = DRIVE_1603.parent, None
    serve._REPORT_CACHE.clear()
    try:
        response = TestClient(serve.app).get(f"/session/{DRIVE_1603.name}?tab=session")
    finally:
        serve.SESSIONS_DIR, serve._service = previous_sessions, previous_service
        serve._REPORT_CACHE.clear()
    page = response.text
    grid = _grid(page)
    assert len(grid) >= 10 and all(len(row) > 10 for row in grid), (len(grid), len(grid[0]))
    context, before = _stub(page)
    elapsed = 0.0
    for _step in range(200):
        if context.eval("QUEUE.length") == 0:
            break
        context.eval("pump(16.7, 1)")
        elapsed += 16.7
    assert context.eval("QUEUE.length") == 0, "the entrance never finished on the real grid"
    assert elapsed <= 1200.0, f"the real grid takes {elapsed:.0f} ms"
    assert _styles(context) == before, "the real grid did not come back to the still page"
