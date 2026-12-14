"""The session page's four tabs (FIX-LIST G2) — the driver's layout, pinned.

The driver agreed the layout on 2026-11-29 and it is not ours to change:
**Report** as before / **Graphs** / **Lines** / **Session**; the Graphs tab starts with the best lap
and the most recent valid one, any other lap is tickable; one continuous distance axis with zoom and
quick buttons to named sections; the Lines tab opens on the corner that lost the most.

The fixture is synthetic because it is fast and its corners are known; the real drives are exercised
by the release check on the rig, where `.scratch/rig/` exists. What is tested here is the contract
the page will be judged against on the rig, not the pixels: the drawing is JavaScript, and all a
server test can honestly say about it is that it parses and that the numbers it draws are shipped.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import pytest
from real_drives import drive, needs

from ingest.synthetic import SyntheticTrack, write_session

TABS = ("report", "graphs", "lines", "session")


def _payload(page: str, name: str) -> dict:
    """The JSON a tab embeds for its script: `const DATA = {...};` / `const LINES = {...};`."""
    match = re.search(r"const " + name + r" = (\{.*?\});", page, re.S)
    assert match, f"the page carries no {name} payload"
    return json.loads(match.group(1))


@pytest.fixture(scope="module")
def session_folder(tmp_path_factory) -> Path:
    """Four laps of a short ring, the first one spun — so the best is not the last."""
    base = tmp_path_factory.mktemp("tabs")
    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=12, corner_radius_m=20.0)
    return write_session(base, track, laps=4, spin_lap=1, hz=30.0)


@pytest.fixture
def session_id(session_folder) -> str:
    """The session folder's name — the id the page is asked for.

    Not `next(iter(SESSIONS_DIR))`: one test adds a second folder to the same directory, and which
    one comes first is the filesystem's business, not the test's.
    """
    return session_folder.name


@pytest.fixture
def client(session_folder, monkeypatch):
    from fastapi.testclient import TestClient

    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", session_folder.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    return TestClient(serve.app), serve


def _get(client_tuple, url: str) -> str:
    client, _serve = client_tuple
    response = client.get(url)
    assert response.status_code == 200, f"{url} -> {response.status_code}"
    return response.text


def test_the_four_tabs_are_there_and_each_one_renders(client, session_id) -> None:
    client_obj, serve = client
    session_id = next(iter(serve.SESSIONS_DIR.iterdir())).name
    for tab in TABS:
        page = _get(client, f"/session/{session_id}?tab={tab}")
        links = re.findall(r"<a class='tab[^']*' href='([^']+)'[^>]*>", page)
        assert len(links) == len(TABS), f"{tab}: {len(links)} tabs"
        assert [link.split("tab=")[1] for link in links] == list(TABS)
        assert "class='tab on'" in page and f"tab={tab}'" in page


def test_graphs_start_with_the_best_lap_and_the_newest_valid_one(client, session_id) -> None:
    _client_obj, serve = client
    page = _get(client, f"/session/{session_id}?tab=graphs")
    data = _payload(page, "DATA")
    report = serve.analysis_report(session_id)
    timed_valid = [lap["number"] for lap in report["laps"]
                   if lap.get("type") == "timed" and lap.get("valid")]
    assert data["laps"], "the Graphs tab drew no lap"
    assert data["laps"][0]["number"] == report["reference_lap"]
    if len(timed_valid) > 1:
        assert data["laps"][-1]["number"] == max(timed_valid)
    for lap in data["laps"]:                      # an invalid lap is never drawn by default
        assert lap["number"] in timed_valid or lap["number"] == report["reference_lap"]


def test_the_laps_query_picks_the_laps_the_driver_ticked(client, session_id) -> None:
    _client_obj, serve = client
    page = _get(client, f"/session/{session_id}?tab=graphs&laps=1,3")
    data = _payload(page, "DATA")
    assert [lap["number"] for lap in data["laps"]] == [1, 3]
    # one box per timed lap; the all-time best is a box of its own (G33), marked `pbbox` — but only
    # while it is another lap: this session is the only drive in its folder, so its best lap *is* the
    # PB and the box is not offered a second time (G35c, `_pb_own_drive`). Where the PB is another
    # drive's lap, `test_g33_placement` pins the box.
    assert page.count("type='checkbox' name='laps'") == 4
    assert page.count("type='checkbox' name='withpb'") == 0
    assert "pbbox" not in page, "the PB box is offered on the drive that holds the PB"
    assert page.count(" checked") == 2


def test_every_chart_gets_a_full_series_of_numbers(client, session_id) -> None:
    _client_obj, serve = client
    data = _payload(_get(client, f"/session/{session_id}?tab=graphs"), "DATA")
    keys = [chart[0] for chart in data["charts"]]
    assert keys == ["delta_s", "speed_kmh", "pedals", "gear", "rpm", "steering"]
    for lap in data["laps"]:
        distances = lap["distance_m"]
        assert len(distances) == 1500
        assert all(b > a for a, b in zip(distances, distances[1:])), "distance is not monotone"
        for channel in ("speed_kmh", "brake", "throttle", "gear", "rpm", "steering"):
            values = lap["channels"][channel]
            assert sum(1 for value in values if value is not None) >= len(values) - 1, channel
        # the delta is what the cursor reads out; it must exist for every point of every lap
        assert sum(1 for value in lap["delta_s"] if value is not None) == len(distances)


def test_the_waterfall_adds_up_to_the_lap(client, session_id) -> None:
    """G2 graph 7: "the residual-0.0 breakdown drawn" — so the bars are the lap, not a selection."""
    _client_obj, serve = client
    page = _get(client, f"/session/{session_id}?tab=graphs")
    report = serve.analysis_report(session_id)
    lap_number = int(re.search(r"Time lost per corner — lap (\d+)", page).group(1))
    entry = next(item for item in report["per_lap"] if item["number"] == lap_number)
    corners = [corner for corner in entry["corners"] if corner.get("entry_m") is not None]
    expected = sum((corner.get("time_lost_s") or 0.0) + (corner.get("carry_lost_s") or 0.0)
                   for corner in corners)
    lost, gained, total = (float(value) for value in
                           re.findall(r"<b>([+-][\d.]+) s</b>", page)[:3])
    assert total == pytest.approx(expected, abs=0.01)
    assert lost + gained == pytest.approx(total, abs=0.01)
    bars = re.findall(r"<button class='bar' data-zoom='([\d.]+):([\d.]+)'", page)
    assert len(bars) == len(corners)
    starts = [float(start) for start, _end in bars]
    assert starts == sorted(starts), "the bars are ranked, not in lap order"


def test_the_lines_tab_opens_on_the_corner_that_lost_the_most(client, session_id) -> None:
    _client_obj, serve = client
    page = _get(client, f"/session/{session_id}?tab=lines")
    lines = _payload(page, "LINES")
    report = serve.analysis_report(session_id)
    worst = serve._worst_corner(report, lines["laps"][-1]["number"])
    assert worst is not None, "the fixture has no corner losses to open on"
    assert lines["focus"]["label"] == worst["label"]
    _vx, _vz, width, height = lines["view"]
    assert width < report["track_length_m"] and height < report["track_length_m"], (
        "the map opened on the whole lap instead of the corner")
    offsets = [offset for lap in lines["laps"] for offset in lap["offset_m"] if offset is not None]
    assert offsets, "no line difference in metres was shipped"


def test_a_session_without_positions_says_so(client, session_folder) -> None:
    """B7: SimHub records no x/z for AMS2. A sentence, not a traceback."""
    import shutil

    _client_obj, serve = client
    bare = session_folder.parent / "no-positions"
    if bare.exists():
        shutil.rmtree(bare)
    shutil.copytree(session_folder, bare)          # a copy: the shared fixture is not touched
    for path in (bare / "laps").glob("lap_*.csv"):
        rows = list(csv.reader(path.open(encoding="utf-8", newline="")))
        drop = [index for index, name in enumerate(rows[0]) if name in ("x_m", "z_m")]
        with path.open("w", encoding="utf-8", newline="") as handle:
            for row in rows:
                handle.write(",".join(cell for index, cell in enumerate(row)
                                      if index not in drop) + "\n")
    serve._REPORT_CACHE.clear()
    page = _get(client, f"/session/{bare.name}?tab=lines")
    assert "No x/z positions" in page
    assert "lineview" not in page


def test_the_session_tab_carries_the_tables_and_the_lap_strip(client, session_id) -> None:
    _client_obj, serve = client
    page = _get(client, f"/session/{session_id}?tab=session")
    assert "Lap times over the session" in page          # G2 graph 9
    assert page.count("class='laprow") >= 4
    assert "id='grip'" in page                           # G2 graph 12
    assert "Tyre temperatures" in page                   # G2 graph 14
    assert re.search(r"<td>\d → \d</td>", page)          # G2 graph 13


def test_an_unknown_track_still_gets_zoom_buttons(client, session_id) -> None:
    """No corner table for "Test Ring", so the quick buttons are the detected sections."""
    _client_obj, serve = client
    page = _get(client, f"/session/{session_id}?tab=graphs")
    assert "whole lap" in page
    assert re.search(r"data-zoom='\d+:\d+'>S\d\d<", page), "no section buttons on an unnamed track"


def test_the_shipped_scripts_parse_as_javascript(client, session_id) -> None:
    """Every `<script>` the page emits is parsed by a JS engine, so a broken tab cannot ship blank.

    Skipped when `quickjs` is not installed: it is a development check, not a runtime dependency.
    """
    quickjs = pytest.importorskip("quickjs")
    _client_obj, serve = client
    for tab in TABS:
        page = _get(client, f"/session/{session_id}?tab={tab}")
        for index, code in enumerate(re.findall(r"<script>(.*?)</script>", page, re.S)):
            try:
                quickjs.Context().eval(code)
            except quickjs.JSException as error:
                if "ReferenceError" in str(error) or "not defined" in str(error):
                    continue                          # browser-only names: the syntax is fine
                raise AssertionError(f"{tab} script {index}: {error}") from error


# ------------------------------------------------------------------- G5a/G5b/G2b (v0.3.5, rig)
def test_every_tab_with_the_lap_boxes_can_tick_them(client, session_id) -> None:
    """G5b: the handler used to live in the Graphs script only, so Lines ignored its boxes."""
    _client_obj, serve = client
    for tab in ("graphs", "lines"):                 # the two tabs that compare laps
        page = _get(client, f"/session/{session_id}?tab={tab}")
        assert "id='lapform'" in page
        assert "form.addEventListener('change'" in page, f"{tab} has no lap-tick handler"
        assert page.count("id='lapform'") == 1
        assert "up to 6 laps" in page, f"{tab} does not say how many laps fit"


def test_a_seventh_lap_is_refused_on_the_page(client, session_id) -> None:
    _client_obj, _serve = client
    page = _get(client, f"/session/{session_id}?tab=graphs")
    assert "const MAX = 6" in page
    assert "laps is the maximum" in page


def test_the_legend_names_every_drawn_lap(client, session_id) -> None:
    """G2b: the checkboxes did not say which colour was which lap."""
    _client_obj, serve = client
    report = serve.analysis_report(session_id)
    for tab, payload_name in (("graphs", "DATA"), ("lines", "LINES")):
        page = _get(client, f"/session/{session_id}?tab={tab}")
        drawn = [lap["number"] for lap in _payload(page, payload_name)["laps"]]
        items = re.findall(r"class='legenditem'.*?lap (\d+)", page, re.S)
        assert [int(number) for number in items] == drawn, f"{tab} legend vs drawn laps"
        assert page.count("class='swatch'") == len(drawn)


def test_the_graphs_carry_corner_names_for_the_distance_axis(client, session_id) -> None:
    _client_obj, _serve = client
    data = _payload(_get(client, f"/session/{session_id}?tab=graphs"), "DATA")
    assert "id='axisnames'" in _get(client, f"/session/{session_id}?tab=graphs")
    corners = data["corners"]
    assert corners, "no corner names for the distance axis"
    assert [item["d"] for item in corners] == sorted(item["d"] for item in corners)
    # an unnamed track is all T<n>, so this fixture proves the fallback; the real drives are named
    assert all(isinstance(item["label"], str) and item["label"] for item in corners)


def test_whole_lap_really_redraws_the_whole_track(client, session_id) -> None:
    """G5a: the camera used to come from `LINES.view`, which is the worst corner's window."""
    _client_obj, _serve = client
    page = _get(client, f"/session/{session_id}?tab=lines")
    assert "whole ? LINES.view" not in page, "the whole-lap camera is the focus window again"
    assert "function wholeView()" in page and "setView(wholeView())" in page
    lines = _payload(page, "LINES")
    assert lines["focus"] and lines["focus"]["from_m"] < lines["focus"]["to_m"]
    assert "data-line='0:0'" in page


def test_the_lines_carry_brake_turn_in_apex_and_exit_marks(client, session_id) -> None:
    """G2b: the four marks of graph 15 were data-only in v0.3.4."""
    _client_obj, _serve = client
    lines = _payload(_get(client, f"/session/{session_id}?tab=lines"), "LINES")
    kinds = {mark["kind"] for lap in lines["laps"] for mark in (lap.get("marks") or [])}
    assert kinds == {"brake", "turn_in", "apex", "exit"}
    for lap in lines["laps"]:
        assert lap["marks"], f"lap {lap['number']} has no marks"
        for mark in lap["marks"]:
            assert 0 <= mark["d"] < 10_000


def test_the_axis_arithmetic_is_sane(client, session_id) -> None:
    """The distance axis and the value labels, evaluated as JavaScript (G2b).

    The page cannot be looked at from here, but the arithmetic behind the axis can be run: the tick
    step, the label text and the pixel position of a distance are pure functions. v0.3.5 shipped a
    step multiplied by ten that left exactly one label on a 25 km lap; this is the test that would
    have caught it.
    """
    quickjs = pytest.importorskip("quickjs")
    from core import serve_tabs

    script = serve_tabs._script({"charts": [], "from_m": 0.0, "to_m": 1.0, "laps": [], "corners": []})
    step_block = script[script.index("function niceStep"):script.index("function drawDistanceAxis")]
    left_block = script[script.index("function axisLeft"):script.index("function drawDistanceAxis")]
    ctx = quickjs.Context()
    ctx.eval("var state = {from: 0, to: 25389.5};")
    ctx.eval(step_block)
    ctx.eval(left_block)
    assert ctx.eval("niceStep(25389.5, 6)") == 5000          # a tick every 5 km
    assert ctx.eval("niceStep(500, 6)") == 100               # every 100 m when zoomed
    assert ctx.eval("formatAxis(0, 'speed_kmh', 'line')") == "0 km/h"
    assert ctx.eval("formatAxis(12600, 'rpm', 'line')") == "12.6k rpm"
    assert ctx.eval("formatAxis(-1.5, 'delta_s', 'delta')") == "-1.5 s"
    assert ctx.eval("formatAxis(0.5, 'pedals', 'dual')") == "50%"
    assert ctx.eval("formatAxis(3, 'gear', 'step')") == "3"
    # the first and last chart point sit on the 8 px pad of a 980-unit viewBox
    assert abs(ctx.eval("axisLeft(0)") - (8 / 980 * 100)) < 1e-6
    assert abs(ctx.eval("axisLeft(25389.5)") - (972 / 980 * 100)) < 1e-6


def test_a_named_corner_is_named_on_its_bar() -> None:
    """G2b(6): the bars said `T37` even where the corner has a name; only the tooltip had it."""
    from core.serve_tabs import _waterfall

    report = {"laps": [{"number": 2, "delta_s": 1.5}],
              "per_lap": [{"number": 2, "corners": [
                  {"id": 37, "label": "T37", "name": "Adenauer Forst 2", "entry_m": 9000.0,
                   "exit_m": 9100.0, "time_lost_s": 0.4, "carry_lost_s": 0.1},
                  {"id": 38, "label": "T38", "name": None, "entry_m": 9500.0, "exit_m": 9560.0,
                   "time_lost_s": 0.2, "carry_lost_s": 0.0}]}]}
    page = _waterfall(report, 2)
    labels = re.findall(r"<span class='bar-label'>(.*?)</span>", page)
    assert labels == ["Adenauer Forst 2", "T38"]
    assert "Adenauer Forst 2 at 9000 m" in page


RIG_1134 = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")


@needs(RIG_1134, "the 2026-11-29 11:34 recording")
def test_the_waterfall_prints_where_the_name_stands(monkeypatch) -> None:
    """G2b(6): `Kallenhard 1 at 10502 m` — the table's apex, not the measured window entry."""
    from fastapi.testclient import TestClient

    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", RIG_1134.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    client = TestClient(serve.app)
    page = client.get(f"/session/{RIG_1134.name}?tab=graphs&laps=2,3").text
    tips = [tip for tip in re.findall(r"title='([^']*)'", page) if tip.startswith("Kallenhard 1 ")]
    assert tips, "no Kallenhard 1 bar on the waterfall"
    assert tips[0].startswith("Kallenhard 1 at 10502 m"), tips[0]
    assert "10204 m" not in tips[0]                  # the window entry, not the name's place
    report_page = client.get(f"/session/{RIG_1134.name}?tab=report&lap=2").text
    assert "<td>Kallenhard 1</td><td>10502 m</td>" in report_page


# ------------------------------------------------------------- G5d/G5e/G5f/G5g/G6 (v0.3.6, rig)
def test_the_tab_links_keep_the_ticked_laps(client, session_id) -> None:
    """G5g: the links carried `?lap=` only, so every tab fell back to the default pair."""
    _client_obj, _serve = client
    page = _get(client, f"/session/{session_id}?tab=graphs&laps=1,3")
    links = re.findall(r"<a class='tab[^']*' href='([^']+)'[^>]*>", page)
    assert len(links) == 4
    for link in links:
        assert "laps=1,3" in link, link


def test_the_lap_selection_is_remembered_in_the_browser(client, session_id) -> None:
    _client_obj, _serve = client
    page = _get(client, f"/session/{session_id}?tab=graphs&laps=1,3")
    assert "simcoach.laps." in page
    assert "localStorage.setItem(key" in page
    assert "keep" in page                       # the guard against a restore loop


def test_the_lap_tables_are_newest_first(client, session_id) -> None:
    """G6: after a few laps the newest lap was at the bottom of every list."""
    _client_obj, _serve = client
    report_page = _get(client, f"/session/{session_id}?tab=report")
    report_numbers = [int(value) for value in re.findall(r"<a href='\?lap=(\d+)'>", report_page)]
    assert report_numbers, "no lap rows on the report"
    assert report_numbers == sorted(report_numbers, reverse=True), report_numbers
    session_page = _get(client, f"/session/{session_id}?tab=session")
    session_numbers = [int(value) for value in
                       re.findall(r"<td>(\d+)</td><td>(?:timed|in|out)</td>", session_page)]
    assert session_numbers, "no lap rows on the session tab"
    assert session_numbers == sorted(session_numbers, reverse=True), session_numbers


def test_a_paused_lap_does_not_print_its_pause_twice() -> None:
    """G10b: the validity column already carries the pause, with its own number."""
    from core.serve import _happened_cell

    lap = {"number": 5, "reason": "paused",
           "not_a_lap": "the recording stood still for 171 s inside this lap"}
    assert _happened_cell({"per_lap": []}, lap) == ""
    other = {"number": 6, "reason": None, "not_a_lap": "not a full lap"}
    assert _happened_cell({"per_lap": []}, other) == "not a full lap"


def test_the_graphs_carry_the_popup_map_and_the_zoom_controls(client, session_id) -> None:
    _client_obj, _serve = client
    page = _get(client, f"/session/{session_id}?tab=graphs")
    data = _payload(page, "DATA")
    assert data["map"]["x"] and data["map"]["distance"], "no circuit for the pop-up map"
    assert len(data["map"]["x"]) <= 500, "the pop-up map is not decimated"
    for ident in ("id='zoomslider'", "id='zoomin'", "id='zoomout'", "id='zoomreset'",
                  "id='tooltip'", "id='minimap'"):
        assert ident in page, ident
    assert "function ZoomPan" in page, "the shared zoom/pan engine is not on the page"
    assert "showMiniMap" in page and "showTooltip" in page


def test_the_lines_map_has_free_zoom_and_pan(client, session_id) -> None:
    _client_obj, _serve = client
    page = _get(client, f"/session/{session_id}?tab=lines")
    assert "dragPans: true" in page, "the map does not pan by dragging"
    assert "wantsBox: (event) => event.shiftKey" in page, "shift-drag is not the zoom box"
    assert "id='zoomslider'" in page
    assert "function ZoomPan" in page
    assert "touchstart" in page and "touchmove" in page, "no pinch on a tablet"


def test_a_legend_entry_can_hide_its_lap(client, session_id) -> None:
    _client_obj, _serve = client
    page = _get(client, f"/session/{session_id}?tab=graphs")
    assert page.count("class='legenditem' data-lap=") >= 2
    # G33: a hidden lap is keyed on the entry's own id, so the PB entry (which has its own key) is
    # never hidden together with a lap of this drive that happens to share its number
    assert "state.hidden.add(id)" in page
    assert "state.hidden.has(lap.key || lap.number)" in page


def test_a_session_lap_opens_in_graphs(client, session_id) -> None:
    """G5e: the Session tab's lap rows are the way into a comparison."""
    _client_obj, _serve = client
    page = _get(client, f"/session/{session_id}?tab=session")
    assert re.search(r"<a class='laprow[^']*' href='\?laps=\d+,\d+&tab=graphs'", page)
    assert "id='gripinfo'" in page, "the grip circle has no readout"


# ------------------------------------------------------------- G11/G12/G13/G14 (v0.3.7, rig)
def test_hide_invalid_filters_what_is_shown_and_says_so(client, session_id) -> None:
    """G13: only valid laps in the table, and a line saying how many are hidden."""
    _client_obj, serve = client
    report = serve.analysis_report(session_id)
    shown = [lap["number"] for lap in report["laps"] if lap.get("valid")]
    everything = _get(client, f"/session/{session_id}?tab=report&hide=0")
    hidden = _get(client, f"/session/{session_id}?tab=report&hide=1")
    all_rows = re.findall(r"<a href='\?lap=(\d+)'>", everything)
    kept = re.findall(r"<a href='\?lap=(\d+)'>", hidden)
    assert len(all_rows) > len(kept), "hide=1 did not filter the lap table"
    assert sorted(int(n) for n in kept) == sorted(shown)
    note = re.search(r">(\d+) invalid lap\(s\) hidden — <a href='\?hide=0'>show all</a>", hidden)
    assert note and int(note.group(1)) == len(all_rows) - len(kept), note
    assert "show all</a>" not in everything


def test_hide_invalid_is_carried_across_the_tabs(client, session_id) -> None:
    _client_obj, _serve = client
    page = _get(client, f"/session/{session_id}?tab=graphs&hide=1")
    links = re.findall(r"<a class='tab[^']*' href='([^']+)'[^>]*>", page)
    assert links and all("hide=1" in link for link in links), links
    # the tick boxes follow the same filter
    report = _serve.analysis_report(session_id)
    timed_valid = {lap["number"] for lap in report["laps"]
                   if lap.get("type") == "timed" and lap.get("valid")}
    boxes = {int(n) for n in re.findall(r"name='laps' value='(\d+)'", page)}
    assert boxes == timed_valid, (boxes, timed_valid)


def test_the_hide_invalid_button_sits_next_to_end_session(client, session_id) -> None:
    _client_obj, _serve = client
    page = _get(client, f"/session/{session_id}?tab=report")
    assert 'id="endsession"' in page and 'id="hideinvalid"' in page
    assert page.index('id="endsession"') < page.index('id="hideinvalid"')
    assert "body.hide-invalid tr.bad" in page          # the CSS that filters the lists
    assert "simcoach.hide_invalid" in page             # remembered like the lap selection


def test_the_corner_buttons_fold_away(client, session_id) -> None:
    """G14: whole lap stays, the rest sits behind 'Corners (N) ▸', collapsed by default."""
    _client_obj, _serve = client
    for tab in ("graphs", "lines"):
        page = _get(client, f"/session/{session_id}?tab={tab}")
        match = re.search(r"<button id='cornerfold' data-count='(\d+)'[^>]*>Corners \((\d+)\) ▸</button>",
                          page)
        assert match, f"{tab}: no fold button"
        assert match.group(1) == match.group(2)
        assert "id='cornerbtns' hidden" in page, f"{tab}: not collapsed by default"
        assert "whole lap" in page
        assert "simcoach.fold." in page


def test_the_hover_box_moves_off_the_curve() -> None:
    """G12: placed clear of the chart under the cursor, ~85 % opaque where it overlaps another."""
    from core import serve_tabs

    js = serve_tabs._GRAPH_JS
    assert "G12" in js
    # LOCAL FIX L80: clear of the whole chart under the cursor (the old rule read the reference lap's
    # own time gap, which is always zero, so the box always covered the chart)
    assert "above >= 0 ? above : below" in js and "high ?" not in js
    report_css = __import__("core.serve", fromlist=["_page"])._page("", "")
    assert "opacity: .88" in report_css
    assert "backdrop-filter" not in report_css, "the driver asked for no heavy blur"


def test_three_colour_modes_and_a_remembered_choice(client, session_id) -> None:
    _client_obj, _serve = client
    page = _get(client, f"/session/{session_id}?tab=report")
    for mode in ("white", "grey", "dark"):
        assert f'data-theme="{mode}"' in page, mode
    assert page.count("data-theme=") == 3
    assert "html.theme-dark" in page and "html.theme-grey" in page
    assert "simcoach.theme" in page
    # the charts read their colours from the theme, and redraw when it changes
    graphs = _get(client, f"/session/{session_id}?tab=graphs")
    assert "function css(name, fallback)" in graphs
    assert "css('--grid'" in graphs and "css('--axis'" in graphs and "css('--cursor'" in graphs
    assert "addEventListener('themechange'" in graphs
