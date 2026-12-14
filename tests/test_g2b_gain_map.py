"""G2b remainder, graph 6 — the track map coloured by the time a lap gained or lost.

The driver's list (FIX-LIST G2, part B, item 6) asks for a **2D map of the lap coloured by time
gained/lost against the reference**: green where the lap gains, red where it loses, neutral where it
is level, a legend in seconds, the corner names on it, and the same zoom/pan as the Lines tab. A
session without x/z must still get a map — the straight strip the pop-up map already falls back to
(B7: SimHub records no position for AMS2).

What is pinned here, in the order the acceptance asks for it:

* **the colours follow the sign of the delta over distance.** On the real Monza drive, every band the
  map draws is compared with the change of the shipped gap (`delta_s`) across the 100 m the colour
  stands for: a stretch where the lap pulled time back is green, a stretch where it gave time away is
  red, and a stretch within a hundredth of a second is the neutral band. The band is *recomputed* from
  the gap series, not read back from the band that was shipped.
* **the legend names the range in seconds** — the saturation value the server measured and the "level"
  band, formatted with two decimals, plus the stretch the colour covers.
* **a session without positions still produces a map**: a copy of the synthetic session with the
  `x_m`/`z_m` columns removed gets the straight strip, coloured by gain, with the names on it — and
  the sentence that says why there is no line stays on the page.
* **the drawing really runs.** The page's own scripts are executed in quickjs against a small DOM and
  the paths they emit are compared, colour for colour, with the bands computed in Python — so a script
  that would draw nothing (the rig cannot run JavaScript in p.) fails here rather than on the rig. The
  test skips where quickjs is not installed, like the project's other script test.
* **no other tab changes**: Report, Graphs and Session carry none of the new markup, and the global
  stylesheet gains no rule for it (the panel's few styles live inside the Lines body).

The real recordings are the rig's (.scratch here, `sessions/` on the rig) and are skipped where
neither exists; the synthetic session always runs.
"""

from __future__ import annotations

import bisect
import csv
import json
import re
import shutil
from pathlib import Path

import pytest

from analysis import charts
from core import serve_tabs
from real_drives import drive, needs
from ingest.synthetic import SyntheticTrack, write_session

REPO = Path(__file__).resolve().parents[1]

#: The rig's own recordings, found by name: `sessions/<name>/` first, then the `.scratch` copies.
MONZA_FOLDER = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")
SIMHUB_FOLDER = drive("2026-11-29_1901_ams2_nurburgring-2020_formula-hitech-gen1-model3")
needs_monza = needs(MONZA_FOLDER, "the 28-lap Monza drive")
needs_simhub = needs(SIMHUB_FOLDER, "the 1901 SimHub drive")


# ------------------------------------------------------------------------------------------ helpers
def _payload(page: str, name: str) -> dict:
    """The JSON a tab embeds for its script: `const GAIN = {...};`."""
    match = re.search(r"const " + name + r" = (\{.*?\});</script>", page, re.S)
    assert match, f"the page carries no {name} payload"
    return json.loads(match.group(1))


@pytest.fixture(scope="module")
def synthetic(tmp_path_factory) -> Path:
    """Four laps of a short ring, the first one spun: an invalid lap with a real time loss in it."""
    base = tmp_path_factory.mktemp("gain-map")
    return write_session(base, SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=12,
                                              corner_radius_m=20.0), laps=4, spin_lap=1, hz=30.0)


@pytest.fixture
def client_for(monkeypatch):
    """A TestClient pointed at one session folder."""
    from fastapi.testclient import TestClient

    def _make(folder: Path):
        from core import serve
        monkeypatch.setattr(serve, "SESSIONS_DIR", folder.parent)
        monkeypatch.setattr(serve, "_service", None)
        serve._REPORT_CACHE.clear()
        return TestClient(serve.app)

    return _make


def _lines_page(client, folder: Path, query: str = "") -> str:
    response = client.get(f"/session/{folder.name}?tab=lines{query}")
    assert response.status_code == 200
    return response.text


def _gap_at(row: dict, distance: float) -> float | None:
    """The lap's gap to the reference at `distance`, interpolated from the shipped `delta_s`."""
    grid, gaps = row["distance_m"], row["delta_s"]
    if not grid:
        return None
    if distance <= grid[0]:
        return gaps[0]
    if distance >= grid[-1]:
        return gaps[-1]
    index = bisect.bisect_right(grid, distance) - 1
    x0, x1, y0, y1 = grid[index], grid[index + 1], gaps[index], gaps[index + 1]
    if y0 is None or y1 is None:
        return None
    if x1 <= x0:
        return y0
    return y0 + (y1 - y0) * (distance - x0) / (x1 - x0)


def _runs(row: dict, view: list[float]) -> list[int]:
    """The bands of the paths the drawing must emit, in order, for one camera.

    The drawing joins neighbouring points of one band into a single path and starts a new one where
    the band changes or the line leaves the window `core/serve_tabs._gain_script` keeps (`inside`,
    which allows one extra window on each side so panning does not pop).
    """
    vx, vz, vw, vh = view
    inside = (lambda x, z: x >= vx - vw and x <= vx + 2 * vw and z >= vz - vh and z <= vz + 2 * vh)
    out: list[int] = []
    previous = None
    for index in range(len(row["distance_m"]) - 1):
        x0, z0 = row["x_m"][index], row["z_m"][index]
        x1, z1 = row["x_m"][index + 1], row["z_m"][index + 1]
        band = row["band"][index]
        if None in (x0, z0, x1, z1, band) or not inside(x0, z0) or not inside(x1, z1):
            previous = None
            continue
        if previous != band:
            out.append(band)
            previous = band
    return out


#: A DOM small enough for the Lines tab's two scripts: elements with attributes, children, a text
#: body and the handful of listeners `ZoomPan` binds. Nothing is rendered; what the script *asked* to
#: draw is what the test reads.
DOM = r"""
var __byId = {};
function __el(tag) {
  return {
    tagName: tag, attrs: {}, children: [], _text: '', _html: '', style: {}, dataset: {}, hidden: false,
    classList: {add: function () {}, remove: function () {}, toggle: function () {},
                contains: function () { return false; }},
    setAttribute: function (k, v) { this.attrs[k] = String(v); },
    getAttribute: function (k) { return this.attrs[k]; },
    appendChild: function (node) { this.children.push(node); node.parentNode = this; return node; },
    // G21 item 3: the Lines tab also carries the linked cursor, which asks an SVG element for one
    // child by class and takes it away again — both ordinary DOM methods, absent from this stub.
    removeChild: function (node) {
      var at = this.children.indexOf(node);
      if (at >= 0) this.children.splice(at, 1);
      return node;
    },
    querySelector: function () { return null; },
    remove: function () {},
    addEventListener: function () {},
    getBoundingClientRect: function () { return {left: 0, top: 0, width: 980, height: 520}; },
    querySelectorAll: function () { return []; },
    set innerHTML(v) { this.children = []; this._html = v; },
    get innerHTML() { return this._html; },
    set textContent(v) { this._text = String(v); },
    get textContent() { return this._text; }
  };
}
var document = {
  documentElement: __el('html'),
  getElementById: function (id) { if (!__byId[id]) { __byId[id] = __el('div'); } return __byId[id]; },
  createElement: function (tag) { return __el(tag); },
  createElementNS: function (ns, tag) { var node = __el(tag); node.ns = ns; return node; },
  querySelectorAll: function () { return []; },
  addEventListener: function () {},
  body: __el('body')
};
var window = globalThis;
window.document = document;
window.addEventListener = function () {};
var localStorage = {getItem: function () { return null; }, setItem: function () {}};
window.localStorage = localStorage;
function getComputedStyle() { return {getPropertyValue: function () { return ''; }}; }
"""


def _draw(page: str):
    """Run the tab's own scripts against `DOM` and return (context, what it drew on the gain map)."""
    quickjs = pytest.importorskip("quickjs")
    context = quickjs.Context()
    context.eval(DOM)
    blocks = re.findall(r"<script>(.*?)</script>", page, re.S)
    wanted = [code for code in blocks
              if ("const LINES" in code or "const GAIN" in code or "function ZoomPan" in code
                  or "gainSync" in code or "function wholeView" in code)]
    assert len(wanted) >= 3, f"the Lines tab's scripts are not on the page ({len(wanted)} found)"
    for code in wanted:
        context.eval(code)
    context.eval("if (typeof resetView === 'function') resetView();")   # the driver's "whole lap"
    drawn = context.eval(
        "JSON.stringify(__byId['gainmap'].children.map(function (node) {"
        " return {tag: node.tagName, stroke: node.attrs.stroke, text: node.textContent}; }))")
    return context, json.loads(drawn)


# ------------------------------------------------------------------ graph 6 on the real Monza drive
@needs_monza
def test_the_coloured_map_is_drawn_from_the_real_drive(client_for) -> None:
    """The Monza native drive: a real line, real gains and losses, both colours on the page."""
    page = _lines_page(client_for(MONZA_FOLDER), MONZA_FOLDER)
    assert "id='gainmap'" in page and "id='gainpanel'" in page
    payload = _payload(page, "GAIN")
    assert payload["reference"] == 14, payload["reference"]
    assert [row["number"] for row in payload["laps"]] == [14, 20]
    drawn = next(row for row in payload["laps"] if row["number"] == 20)
    assert drawn["strip"] is False and len(drawn["distance_m"]) == 1500
    assert any(x is not None for x in drawn["x_m"]) and any(z is not None for z in drawn["z_m"])
    bands = set(drawn["band"])
    assert 1 in bands or 2 in bands, "no green stretch on a lap that is faster somewhere"
    assert -1 in bands or -2 in bands, "no red stretch on a lap that is slower somewhere"
    assert drawn["total_s"] == pytest.approx(4.375, abs=0.01)
    assert "lap 20: 4.375 s behind lap 14 at the line" in page


@needs_monza
def test_the_colours_follow_the_sign_of_the_delta_over_distance(client_for) -> None:
    """Green where the gap to the reference shrinks over the stretch, red where it grows.

    The band is recomputed from the shipped gap series (`delta_s`), interpolated at the two ends of
    the 100 m each colour stands for — a second route to the same number, so a sign flip in the gain
    series or a palette mixed up in the drawing cannot pass. The gap series is the same row data
    decimated to 1,500 points (21 m on this 5.8 km lap), so the second route lands within a few
    hundredths of a second of the first; a stretch whose recomputed gain is smaller than 80 ms is not
    evidence about a sign and is only asked to be close.
    """
    page = _lines_page(client_for(MONZA_FOLDER), MONZA_FOLDER)
    payload = _payload(page, "GAIN")
    window, level, scale = payload["window_m"], payload["level_s"], payload["scale_s"]
    assert window == 100.0 and level == 0.02
    checked, greens, reds, levels = 0, 0, 0, 0
    for row in payload["laps"]:
        if row["number"] == payload["reference"]:
            continue
        for distance, band, gain in zip(row["distance_m"], row["band"], row["gain_s"]):
            # 1. the colour agrees with the number it was given
            if band is None:
                assert gain is None
                continue
            if band > 0:
                assert gain > level, (distance, band, gain)
                greens += 1
            elif band < 0:
                assert gain < -level, (distance, band, gain)
                reds += 1
            else:
                assert abs(gain) <= level, (distance, band, gain)
                levels += 1
            # 2. and that number is the change of the gap across the stretch, from the gap series:
            #    the gap *falling* is the lap pulling time back, and that is the green band
            before, after = _gap_at(row, distance - window / 2), _gap_at(row, distance + window / 2)
            if before is None or after is None:
                continue
            measured = before - after
            assert gain == pytest.approx(measured, abs=0.05), (distance, gain, measured)
            if measured > 0.08:
                assert band > 0, (distance, band, measured)
            elif measured < -0.08:
                assert band < 0, (distance, band, measured)
            checked += 1
    assert checked > 500, f"only {checked} stretches were checked"
    assert greens > 50 and reds > 50 and levels > 50, (greens, reds, levels)


@needs_monza
def test_the_legend_names_the_range_in_seconds(client_for) -> None:
    """The legend is the driver's key: what green means, what red means, and in how many seconds."""
    page = _lines_page(client_for(MONZA_FOLDER), MONZA_FOLDER)
    payload = _payload(page, "GAIN")
    scale, level = payload["scale_s"], payload["level_s"]
    assert 0.05 <= scale <= 0.5, scale
    for text in (f"gained {scale:.2f} s or more", f"lost {scale:.2f} s or more",
                 f"level, within {level:.2f} s", f"over each {payload['window_m']:.0f} m:"):
        assert text in page, text
    for band in ("2", "1", "0", "-1", "-2"):
        assert f"background:{payload['colours'][band]}" in page, band
    # the five swatches are the legend, and they are not the lap legend's swatches (G2b's own class)
    assert page.count("class='gswatch'") == 5
    assert page.count("class='swatch'") == len(payload["laps"])


@needs_monza
def test_the_map_keeps_every_element_the_lines_tab_had(client_for) -> None:
    """The driver's layout: the second track view is added under the first, nothing is removed."""
    page = _lines_page(client_for(MONZA_FOLDER), MONZA_FOLDER)
    for identifier in ("id='lineview'", "id='lineinfo'", "id='zoomslider'", "id='zoomin'",
                       "id='zoomout'", "id='zoomreset'", "id='lapform'", "id='cornerfold'",
                       "data-line='0:0'", "function ZoomPan", "const LINES = "):
        assert identifier in page, identifier
    assert page.index("id='lineview'") < page.index("id='gainmap'"), "the new map is above the old one"
    # the line legend still names every drawn lap, and the new legend does not join it
    assert page.count("class='legenditem' data-lap=") == 2
    assert '"offset_m"' in page, "the line difference in metres is still shipped"


# ------------------------------------------------------------- no positions: the straight strip
def test_a_session_without_positions_still_produces_a_map(client_for, synthetic, tmp_path) -> None:
    """B7: SimHub records no x/z. The sentence says so, and the strip still shows where time went."""
    bare = tmp_path / "no-positions"
    shutil.copytree(synthetic, bare)
    for path in (bare / "laps").glob("lap_*.csv"):
        rows = list(csv.reader(path.open(encoding="utf-8", newline="")))
        drop = [index for index, name in enumerate(rows[0]) if name in ("x_m", "z_m")]
        with path.open("w", encoding="utf-8", newline="") as handle:
            for row in rows:
                handle.write(",".join(cell for index, cell in enumerate(row)
                                      if index not in drop) + "\n")
    page = _lines_page(client_for(bare), bare)
    assert "No x/z positions" in page and "lineview" not in page
    payload = _payload(page, "GAIN")
    assert payload["strip"] is True and payload["laps"]
    for row in payload["laps"]:
        assert row["strip"] is True, row["number"]
        assert row["x_m"] == pytest.approx(row["distance_m"]), "the strip is not the distance axis"
        assert set(row["z_m"]) == {0.0}, "the strip is not straight"
        assert len(row["band"]) == len(row["distance_m"]) > 10
    assert "straight strip" in page, "the page does not say the map is a strip"


@needs_simhub
def test_the_simhub_folder_gets_the_strip_and_the_reference_says_so(client_for) -> None:
    """The 1901 SimHub drive has no x/z at all: a strip, neutral on the reference, names on it.

    G53 (rig 2026-12-03 §2 A): with the record beside it this drive has **two** valid timed laps — its
    own lap 6 and lap 5, which the native 16:03 recording states the game accepted — so the map opens
    on the newer of them, which is the Lines tab's rule for every drive, and the reference is the
    drive's own (lap 5, the Report's). The assertion's own message is the check: the lap the map opens
    on is a lap it draws, and the reference's row says it is the reference.
    """
    page = _lines_page(client_for(SIMHUB_FOLDER), SIMHUB_FOLDER)
    payload = _payload(page, "GAIN")
    assert payload["strip"] is True
    drawn = [row["number"] for row in payload["laps"]]
    assert payload["lap"] in drawn, "the map opened on a lap that is not drawn"
    assert payload["reference"] in drawn, "the map's reference is not one of the laps it draws"
    assert "is the reference: there is nothing to compare it with" in page
    assert payload["names"], "no corner names on the strip"


# ---------------------------------------------------------------- the drawing, in a JavaScript engine
def test_the_drawing_paints_every_band_it_was_given(client_for, synthetic) -> None:
    """The page's own script, executed: one path per run of one band, in the palette's colour."""
    page = _lines_page(client_for(synthetic), synthetic, "&laps=1,2")
    payload = _payload(page, "GAIN")
    context, drawn = _draw(page)
    paths = [node for node in drawn if node["tag"] == "path"]
    assert paths, "the script drew no segment at all"
    row = next(item for item in payload["laps"] if item["number"] == payload["lap"])
    expected = _runs(row, payload["view"])
    assert [payload["colours"][str(band)] for band in expected] == [node["stroke"] for node in paths]
    assert len(set(node["stroke"] for node in paths)) >= 2, "the map is one colour"
    texts = [node["text"] for node in drawn if node["tag"] == "text"]
    assert texts, "no corner name was drawn on the map"
    assert all(isinstance(name, str) and name for name in texts)
    assert context.eval("__byId['gainlaptotals'].textContent").startswith("lap 1:")


def test_the_map_and_the_line_view_share_one_camera(client_for, synthetic) -> None:
    """`whole lap` on the line view redraws the coloured map at the whole lap — one camera, not two."""
    page = _lines_page(client_for(synthetic), synthetic, "&laps=1,2")
    payload = _payload(page, "GAIN")
    assert "window.gainSync(VIEW)" in page, "the line view does not push its camera to the gain map"
    assert "zoomAt: (factor, fx, fy) => { zoomAt(factor, fx, fy); }" in page, \
        "the gain map moves its own camera instead of the line view's"
    row = next(item for item in payload["laps"] if item["number"] == payload["lap"])
    _context, drawn = _draw(page)                     # the shim's last call is `resetView()`
    paths = [node for node in drawn if node["tag"] == "path"]
    expected = _runs(row, payload["view"])            # the whole lap, the camera `resetView` sets
    assert [payload["colours"][str(band)] for band in expected] == [node["stroke"] for node in paths]


# ---------------------------------------------------------------- nothing else on the page moves
@needs_monza
def test_the_other_three_tabs_carry_none_of_it(client_for) -> None:
    """Report, Graphs and Session are the pages the driver already knows: not one byte of this."""
    client = client_for(MONZA_FOLDER)
    for tab in ("report", "graphs", "session"):
        page = client.get(f"/session/{MONZA_FOLDER.name}?tab={tab}").text
        # the bare word `gainmap` now appears in the motion switch's vocabulary on every page
        # (G21 names it as one of the four that teach), so the markers are the panel's own markup
        for marker in ("id='gainmap'", "id='gainpanel'", "class='gswatch'", "gainlegend", "gainSync"):
            assert marker not in page, f"{tab} carries {marker}"
    shell = __import__("core.serve", fromlist=["_page"])._page("", "")
    for marker in ("id='gainmap'", "id='gainpanel'", "class='gswatch'", "#gainpanel"):
        assert marker not in shell, f"the shared stylesheet gained a rule for {marker}"


def test_only_the_lines_tab_reads_the_gain_map(client_for, synthetic, monkeypatch) -> None:
    """Report, Graphs and Session cannot change: they never read graph 6 at all."""
    from analysis import charts

    client = client_for(synthetic)

    def deny(*_args, **_kwargs):
        raise AssertionError("graph 6 was read for a page that does not draw it")

    monkeypatch.setattr(charts, "gain_map", deny)
    for tab in ("report", "graphs", "session"):
        assert client.get(f"/session/{synthetic.name}?tab={tab}").status_code == 200, tab
    with pytest.raises(AssertionError, match="does not draw it"):
        client.get(f"/session/{synthetic.name}?tab=lines")


def test_the_gain_series_is_a_pure_reading(synthetic) -> None:
    """Graph 6 reads the same traces as the other graphs and changes none of their numbers."""
    before = json.dumps([charts.lines(synthetic, [1, 2]), charts.distance_series(synthetic, [1, 2])],
                        sort_keys=True)
    gain = charts.gain_map(synthetic, [1, 2])
    after = json.dumps([charts.lines(synthetic, [1, 2]), charts.distance_series(synthetic, [1, 2])],
                       sort_keys=True)
    assert before == after, "drawing the coloured map changed what the other graphs ship"
    assert gain["reference"] == 2 and [row["number"] for row in gain["laps"]] == [1, 2]
    again = charts.gain_map(synthetic, [1, 2])
    assert again == gain, "the same folder gives a different map the second time"


def test_the_band_a_gain_gets_has_one_definition() -> None:
    """The words in the legend and the colours on the map are the same thresholds."""
    level, scale = 0.02, 0.30
    assert [charts.gain_band(gain, level, scale) for gain in
            (-0.60, -0.30, -0.021, -0.02, 0.0, 0.02, 0.021, 0.30, 0.60)] == \
        [-2, -2, -1, 0, 0, 0, 1, 2, 2]
    assert charts.gain_band(None, level, scale) is None
    # a band with no gain must not be painted as level: the gap is a hole in the rows, not a zero
    assert None not in [charts.gain_band(0.0, level, scale)]
