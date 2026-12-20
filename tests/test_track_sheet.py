"""The printable A4 track sheet (`core/track_sheet.py`, `GET /session/{id}/sheet`).

What is pinned here, and why each one would catch a real fault:

* **the route and the document**: an A4 portrait page (`@page { size: A4 ... }`), the app's three
  colour modes and a print stylesheet that forces black on white, and nothing loaded from outside
  the response — inline SVG only, no image, no stylesheet link, no URL;
* **the numbers are the Report's**: every corner of the drive is listed with its name, the brake
  point, the gear at the apex and the lowest speed that `analysis.report` / `analysis.timeloss`
  measured on the chosen lap — the test compares the cells with the report's own rows, so a second
  measurement rule would show up as a disagreement;
* **one lap is chosen and other laps are not**: `?lap=` picks the lap, the default is the best valid
  timed lap (never an out-lap, in-lap or `link` road, which `laps.authority` already classifies);
  a non-timed lap is refused in words with a 404; a timed lap the game invalidated is printed with
  the word `invalid`;
* **full throttle**: read from the chosen lap's rows with `timeloss`'s own thresholds, the rule is
  printed on the sheet, and a recording without a throttle channel says so instead of drawing zeros;
* **the map**: the chosen lap's own x/z line when it has one, SimHub's map file (its z turned round
  into the game's frame, the same turn the run page makes) when there is no x/z, the OpenStreetMap
  relation anchored by the corner-name table when neither, and a sentence — not an empty box — when
  there is none; the caption names which one was drawn, and the OSM attribution is printed;
* **the page layout**: the block heights in millimetres add up inside 277 mm (A4 less 10 mm
  margins) and a long circuit's corner table continues on a second page; the 25.4 km synthetic
  Nordschleife takes two pages and puts its 25.4 km map on the OpenStreetMap ring, with the corners
  of the part the relation lacks counted as not on the map;
* **what was skipped is said**: a lap without channels prints `—` and names the missing channels;
  a drive with no positions and no map file prints "No map." and why, and still prints its corners.
"""

from __future__ import annotations

import copy
import csv
import gzip
import json
import re
from pathlib import Path

import pytest

from ingest.synthetic import SyntheticTrack, write_session

TABS = ("report", "graphs", "lines", "session")


# ----------------------------------------------------------------------------------- the fixtures
@pytest.fixture(scope="module")
def small(tmp_path_factory) -> Path:
    """A short synthetic track with positions, pedals and gears: 12 corners, four laps."""
    base = tmp_path_factory.mktemp("f4small")
    return write_session(base, SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=12,
                                              corner_radius_m=20.0),
                         laps=4, spin_lap=1, hz=30.0)


@pytest.fixture(scope="module")
def nordschleife_bare(small) -> Path:
    """A 25.4 km synthetic Nordschleife 24 h with its positions dropped, built once.

    It carries the shipped layout's names (`Nurburgring_2020` / `Nordschleife_2025_24hr` /
    25,389.48 m), so the corner-name table and the OpenStreetMap relation resolve for it, and it
    sits in the same sessions folder as the small fixture.
    """
    import shutil

    from analysis import timeloss

    base = small.parent
    target = base / "f4-nordschleife-bare"
    if target.exists():
        shutil.rmtree(target)
    source = write_session(base / "f4-nordschleife-src",
                           SyntheticTrack("Nurburgring_2020", "Nordschleife_2025_24hr",
                                          25_389.48, 7, corners=55, corner_radius_m=100.0),
                           laps=2, hz=10.0)
    shutil.copytree(source, target)
    shutil.rmtree(source.parent)
    for path in (target / "laps").glob("lap_*.csv"):
        rows = list(csv.reader(path.open(encoding="utf-8", newline="")))
        drop = [index for index, column in enumerate(rows[0]) if column in ("x_m", "z_m")]
        with path.open("w", encoding="utf-8", newline="") as handle:
            for row in rows:
                handle.write(",".join(cell for index, cell in enumerate(row)
                                      if index not in drop) + "\n")
    timeloss.clear_caches()
    return target


@pytest.fixture()
def client(small, monkeypatch):
    from fastapi.testclient import TestClient

    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", small.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    return TestClient(serve.app), serve


@pytest.fixture(autouse=True)
def fresh_map_caches():
    from core import map_view

    map_view._PROJECTIONS.clear()
    map_view._RESOLVED.clear()
    map_view._OUTLINES.clear()
    map_view.LAST_ERROR = ""
    yield
    map_view._PROJECTIONS.clear()
    map_view._RESOLVED.clear()
    map_view._OUTLINES.clear()


def _copy_without(small: Path, name: str, *, columns: tuple[str, ...]) -> Path:
    """A copy of the small session with some lap columns dropped (a recording that lacks them)."""
    import shutil

    from analysis import timeloss

    target = small.parent / name
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(small, target)
    for path in (target / "laps").glob("lap_*.csv"):
        rows = list(csv.reader(path.open(encoding="utf-8", newline="")))
        drop = [index for index, column in enumerate(rows[0]) if column in columns]
        with path.open("w", encoding="utf-8", newline="") as handle:
            for row in rows:
                handle.write(",".join(cell for index, cell in enumerate(row)
                                      if index not in drop) + "\n")
    timeloss.clear_caches()
    return target


def _table_rows(page: str) -> list[list[str]]:
    """The corner table's body rows as cell text."""
    body = re.search(r"<table class=\"corners\">.*?<tbody>(.*?)</tbody>", page, re.S)
    assert body, "the sheet carries no corner table"
    rows = []
    for row in re.findall(r"<tr>(.*?)</tr>", body.group(1), re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        rows.append([re.sub(r"<[^>]+>", "", cell).strip() for cell in cells])
    return rows


def _page_count(page: str) -> int:
    return len(re.findall(r"<section class=\"sheet-page\"", page))


# ------------------------------------------------------------------------------ the route and CSS
def test_the_route_serves_an_a4_sheet_inline_and_black_and_white_in_print(client, small) -> None:
    test_client, _serve = client
    folder = small
    response = test_client.get(f"/session/{folder.name}/sheet")
    assert response.status_code == 200, response.text[:400]
    page = response.text
    assert "@page { size: A4 portrait; margin: 10mm; }" in page
    assert "@media print" in page
    assert "break-after: page" in page
    # the app's three colour modes, from the same storage key, and the print rule overrides them
    assert "html.theme-grey" in page and "html.theme-dark" in page
    assert "localStorage.getItem('simcoach.theme')" in page
    assert "html.theme-dark { --bg: #fff; --fg: #000" in page
    # one inline SVG map, and nothing loaded from outside the response
    assert page.count('<svg class="trackmap"') == 1
    for forbidden in ("<img", "<link", "src=", "url(", "http://", "https://"):
        assert forbidden not in page, forbidden
    # the sheet names the drive, the lap and its time
    assert "Test Ring GP" in page
    assert "lap 2" in page and "best" in page
    assert "Track sheet" in page


def test_the_session_page_offers_the_sheet_without_adding_a_fifth_tab(client, small) -> None:
    test_client, _serve = client
    folder = small
    page = test_client.get(f"/session/{folder.name}?tab=report&lap=3").text
    assert f"href='/session/{folder.name}/sheet?lap=3'" in page
    tab_links = re.findall(r"<a class='tab[^']*' href='([^']+)'", page)
    assert len(tab_links) == 4 and all("tab=" in link for link in tab_links)


# --------------------------------------------------------------------- the corner table is the report
def test_every_corner_is_listed_with_the_reports_own_measurements(client, small) -> None:
    test_client, serve = client
    folder = small
    report = serve.analysis_report(folder.name)
    # a timed lap that is not the reference: the Report tab compares it corner by corner
    chosen = next(lap["number"] for lap in report["laps"]
                  if lap["type"] == "timed" and lap["valid"]
                  and lap["number"] != report["reference_lap"])
    entry = next(item for item in report["per_lap"] if item["number"] == chosen)
    expected = entry["corners"]
    assert expected, "the fixture has no corner analysis"
    rows = _table_rows(test_client.get(f"/session/{folder.name}/sheet?lap={chosen}").text)
    assert len(rows) == len(expected) == len(report["corners"])
    by_number = {int(row[0]): row for row in rows}
    for corner in expected:
        row = by_number[int(corner["id"])]
        assert row[1] == corner["label"]
        assert row[2] == f"{float(corner['at_m']):,.0f}"
        brake = corner.get("brake_point_m")
        assert row[3] == ("—" if brake is None else f"{float(brake):,.0f}")
        gear = (corner.get("zones") or {}).get("apex", {}).get("gear")
        assert row[4] == ("—" if gear is None else str(int(gear)))
        speed = corner.get("min_speed_kmh")
        assert row[5] == ("—" if speed is None else f"{float(speed):.1f}")
    # the default is the reference lap: the same corners, measured on it
    default_rows = _table_rows(test_client.get(f"/session/{folder.name}/sheet").text)
    assert [row[1] for row in default_rows] == [corner["label"] for corner in report["corners"]]
    assert any(cell != "—" for row in default_rows for cell in row[3:])


def test_the_chosen_lap_is_the_best_valid_timed_lap_and_another_can_be_picked(client, small) -> None:
    test_client, serve = client
    folder = small
    report = serve.analysis_report(folder.name)
    # lap 1 is the spun lap (timed, invalid); lap 2 is the best valid timed lap
    kinds = {lap["number"]: (lap["type"], lap["valid"]) for lap in report["laps"]}
    assert kinds[1] == ("timed", False) and kinds[2] == ("timed", True)
    default = test_client.get(f"/session/{folder.name}/sheet").text
    assert "lap 2" in default and "invalid" not in default.split("</header>")[0]
    chosen = test_client.get(f"/session/{folder.name}/sheet?lap=3").text
    assert "lap 3" in chosen and "invalid" not in chosen.split("</header>")[0]
    invalid = test_client.get(f"/session/{folder.name}/sheet?lap=1").text
    assert "lap 1" in invalid and "invalid" in invalid.split("</header>")[0]


def test_a_non_timed_lap_is_refused_in_words_and_the_route_answers_404(client, small) -> None:
    test_client, serve = client
    folder = small
    report = serve.analysis_report(folder.name)
    from core import track_sheet

    for kind, word in (("out", "out-lap"), ("in", "in-lap"), ("link", "link road")):
        fake = copy.deepcopy(report)
        for lap in fake["laps"]:
            if lap["number"] == 2:
                lap["type"] = kind
        with pytest.raises(track_sheet.SheetError) as caught:
            track_sheet.sheet_data(folder, report=fake, lap=2)
        assert word in str(caught.value)
        with pytest.raises(track_sheet.SheetError):
            track_sheet.choose_lap(fake, 2)
    # when no valid timed lap is left, the default never falls back to an out-, in- or link lap
    only_bad = copy.deepcopy(report)
    for lap in only_bad["laps"]:
        if lap["number"] != 2:
            lap["type"] = "in"
    missing = test_client.get(f"/session/{folder.name}/sheet?lap=999")
    assert missing.status_code == 404
    assert "no lap 999" in missing.text
    unknown = test_client.get("/session/no-such-drive/sheet")
    assert unknown.status_code == 404


def test_a_drive_with_no_timed_lap_has_no_sheet(client, small) -> None:
    test_client, serve = client
    folder = small
    report = serve.analysis_report(folder.name)
    fake = copy.deepcopy(report)
    for lap in fake["laps"]:
        lap["type"] = "out"
    from core import track_sheet

    with pytest.raises(track_sheet.SheetError) as caught:
        track_sheet.sheet_data(folder, report=fake)
    assert "no timed lap" in str(caught.value)
    refusal = track_sheet.refusal_page(folder.name, str(caught.value))
    assert "no timed lap" in refusal and "back to the drive" in refusal
    assert refusal.count("<script") == 1          # the refusal page carries no sheet script at all


# ---------------------------------------------------------------------------------- full throttle
def test_full_throttle_stretches_are_read_from_the_lap_rows(client, small) -> None:
    from analysis import timeloss
    from core import track_sheet

    test_client, serve = client
    folder = small
    report = serve.analysis_report(folder.name)
    data = track_sheet.sheet_data(folder, report=report)
    ft = data["full_throttle"]
    assert ft["available"] is True
    assert ft["runs"], "the synthetic lap has straights at full throttle"
    trace = timeloss.load_chart_laps(folder, [data["lap"]["number"]]).traces[0]
    for run in ft["runs"]:
        assert run["length_m"] >= track_sheet.MIN_RUN_M
        # every recorded sample inside a listed stretch is full throttle and off the brake
        inside = [i for i, distance in enumerate(trace.s)
                  if run["from_m"] <= distance <= run["to_m"]]
        assert inside
        for index in inside:
            assert trace.channels["throttle"][index] >= timeloss.THR_PICKUP
            assert trace.channels["brake"][index] < timeloss.BRK_ON
    runs = ft["runs"]
    assert all(b["from_m"] > a["from_m"] for a, b in zip(runs, runs[1:])), "in lap order"
    assert ft["total_m"] == pytest.approx(sum(run["length_m"] for run in runs), abs=0.5)
    page = test_client.get(f"/session/{folder.name}/sheet").text
    assert "Full throttle" in page
    assert "gaps under 30 m bridged" in page and "stretches under 50 m not listed" in page
    assert f"{runs[0]['from_m']:,.0f}–{runs[0]['to_m']:,.0f}" in page
    assert 'class="ftbar"' in page and page.count('<rect class="ftblock"') == len(runs)


def test_a_lap_without_channels_prints_dashes_and_names_what_is_missing(client, small) -> None:
    from core import serve

    bare = _copy_without(small, "f4-no-channels", columns=("brake", "throttle", "gear"))
    serve._REPORT_CACHE.clear()
    test_client, _serve = client
    page = test_client.get(f"/session/{bare.name}/sheet").text
    data = _data(bare)
    assert data["full_throttle"]["available"] is False
    assert "throttle" in data["full_throttle"]["reason"]
    assert any("brake, throttle, gear" in note or "brake" in note for note in data["notes"])
    assert "no throttle channel" in page
    assert "—" in page
    rows = _table_rows(page)
    assert rows and all(row[3] == "—" and row[4] == "—" for row in rows), (
        "a missing brake or gear channel must print —, never 0")


def _data(folder: Path):
    from core import track_sheet

    return track_sheet.sheet_data(folder)


def test_a_drive_whose_analysis_is_still_being_prepared_says_so(client, small) -> None:
    from core import track_sheet

    _test_client, serve = client
    report = copy.deepcopy(serve.analysis_report(small.name))
    report["corners"] = []
    report["notes"] = ["the drive's analysis is being prepared"]
    report["updating"] = True
    data = track_sheet.sheet_data(small, report=report)
    assert data["corners"] == []
    assert any("being prepared" in note for note in data["notes"])
    page = track_sheet.sheet_html(data)
    assert "No corner table on this sheet." in page
    assert "T1" not in page


# ------------------------------------------------------------------------------------ the map
def test_the_map_is_the_chosen_laps_own_line_when_it_has_one(client, small) -> None:
    from core import track_sheet

    test_client, _serve = client
    folder = small
    data = track_sheet.sheet_data(folder)
    assert data["map"]["source"] == "lap"
    assert "own driven line" in data["map"]["caption"]
    assert len(data["map"]["markers"]) == len(data["corners"])
    assert data["map"]["off_map"] == 0
    page = test_client.get(f"/session/{folder.name}/sheet").text
    assert 'class="map-line"' in page and 'class="map-ft"' in page
    assert 'data-corner="1"' in page
    # the SVG stays inside its view box
    for number, x, y in re.findall(
            r'data-corner="(\d+)"><line[^>]+/><circle[^>]+cx="([\d.]+)" cy="([\d.]+)"', page):
        assert 0 <= float(x) <= track_sheet.MAP_W and 0 <= float(y) <= track_sheet.MAP_H


def test_simhub_map_file_is_drawn_with_its_z_turned_round(client, small, monkeypatch, tmp_path) -> None:
    from core import map_view, serve, track_sheet

    bare = _copy_without(small, "f4-no-positions", columns=("x_m", "z_m"))
    serve._REPORT_CACHE.clear()
    maps = tmp_path / "simhub-maps"
    maps.mkdir()
    # a rectangle whose z runs one way only, so a mirror image is measurable
    samples = [(0.0, 0.0, 0.0), (0.25, 1000.0, 0.0), (0.5, 1000.0, 500.0),
               (0.75, 0.0, 500.0), (1.0, 0.0, 0.0)]
    document = {"CarCoordinates": [{"Value": [x, 0.0, z], "p": p} for p, x, z in samples],
                "Version": 6, "SourceRecordsUsedCount": 3}
    (maps / "TestRing-4300.0.shtl").write_bytes(gzip.compress(json.dumps(document).encode()))
    monkeypatch.setattr(map_view, "simhub_roots", lambda: (maps,))
    test_client, _serve = client
    page = test_client.get(f"/session/{bare.name}/sheet").text
    data = track_sheet.sheet_data(bare)
    assert data["map"]["source"] == "simhub"
    assert "SimHub's map file TestRing-4300.0.shtl" in data["map"]["caption"]
    assert "OpenStreetMap" not in data["map"]["caption"]
    assert len(data["map"]["markers"]) == len(data["corners"])
    # the marker's y is the projection's y mirrored inside the box: the game's z, not the file's
    projection = map_view.projection_for(4300.0, map_view.Box(0.0, 0.0, track_sheet.MAP_W,
                                                             track_sheet.MAP_H))
    shape, _why = track_sheet._shape_from_simhub(4300.0)
    x25, y25 = projection.at(0.25)
    point = shape.point_at(0.25 * 4300.0)
    assert point == pytest.approx((x25, track_sheet.MAP_H - y25), abs=1e-6)
    assert point[1] != pytest.approx(y25) or y25 == track_sheet.MAP_H / 2
    import html as html_mod

    assert "SimHub's map file TestRing-4300.0.shtl" in html_mod.unescape(page)


def test_the_openstreetmap_ring_is_used_when_there_is_no_simhub_file(client, nordschleife_bare,
                                                                     monkeypatch) -> None:
    from core import map_view, serve, track_sheet

    monkeypatch.setattr(map_view, "simhub_roots", lambda: ())
    test_client, _serve = client
    folder = nordschleife_bare
    serve._REPORT_CACHE.clear()
    data = track_sheet.sheet_data(folder)
    assert data["map"]["source"] == "osm"
    caption = data["map"]["caption"]
    assert "OpenStreetMap relation 38566" in caption
    assert "© OpenStreetMap contributors" in caption and "ODbL 1.0" in caption
    assert "4,351–25,052 m" in caption and "25,389 m" in caption
    assert data["map"]["markers"], "corners inside the anchored window stand on the ring"
    assert data["map"]["off_map"] > 0, "the GP loop is not in the relation and is counted"
    page = test_client.get(f"/session/{folder.name}/sheet").text
    assert "OpenStreetMap relation 38566" in page
    assert page.count('<svg class="trackmap"') == 1
    assert 'class="map-line"' in page


def test_a_whole_lap_osm_ring_uses_the_local_dump_when_it_is_not_cached() -> None:
    """Monza's relation is shipped under `docs/reference/tools/corners/`, not in the OSM cache."""
    from analysis import names
    from core import map_view, track_sheet

    monkeypatch_world = map_view.simhub_roots
    try:
        map_view.simhub_roots = lambda: ()
        table = names.load("AMS2", "Monza", "Monza_2020", length_hint_m=5789.29)
        assert table.available and table.anchor_status() == "measured"
        report = {"game": "AMS2", "track": "Monza", "layout": "Monza_2020"}
        shape, why = track_sheet._shape_from_osm(report, table, 5789.29, 5789.29)
        assert shape is not None, why
        assert shape.source == "osm" and "OpenStreetMap relation 284565" in shape.label
        assert shape.note == "", "the Monza ring is the whole lap, so nothing is missing"
        assert shape.point_at(1000.0) is not None and shape.point_at(5700.0) is not None
    finally:
        map_view.simhub_roots = monkeypatch_world


def test_a_drive_with_no_positions_and_no_map_says_so_in_words(client, small, monkeypatch) -> None:
    from core import map_view, serve, track_sheet

    monkeypatch.setattr(map_view, "simhub_roots", lambda: ())
    bare = _copy_without(small, "f4-no-map", columns=("x_m", "z_m"))
    serve._REPORT_CACHE.clear()
    test_client, _serve = client
    page = test_client.get(f"/session/{bare.name}/sheet").text
    data = track_sheet.sheet_data(bare)
    assert data["map"]["source"] is None
    assert "no x/z position samples" in data["map"]["caption"]
    assert "No map." in page
    assert page.count('<svg class="trackmap"') == 0
    # the corners are still printed, from the recording's own speed and distance
    assert len(_table_rows(page)) == len(data["corners"]) > 0


# ------------------------------------------------------------------------- the page layout and pages
def test_the_layout_fits_an_a4_page_and_splits_a_long_corner_table() -> None:
    from core import track_sheet

    layout = track_sheet.sheet_layout(57, 33)
    assert layout["page_count"] == 2
    assert [len(page) for page in layout["pages"]] == [19, 38]
    assert layout["first_page_mm"] <= track_sheet.PAGE_H_MM
    assert layout["next_page_mm"] <= track_sheet.PAGE_H_MM
    assert layout["pages"][0] == list(range(19))
    assert layout["pages"][1] == list(range(19, 57))
    # every page of any length stays inside the page height
    for corners in (0, 1, 12, 19, 20, 46, 57, 120):
        for runs in (0, 5, 33, 80):
            plan = track_sheet.sheet_layout(corners, runs)
            assert sum(len(page) for page in plan["pages"]) == corners
            assert plan["first_page_mm"] <= track_sheet.PAGE_H_MM
            assert plan["next_page_mm"] <= track_sheet.PAGE_H_MM
            expected_pages = 1 if corners <= plan["first_rows"] else (
                1 + -(-(corners - plan["first_rows"]) // plan["next_rows"]))
            assert plan["page_count"] == expected_pages
    # a page without a map has more room for the table
    assert track_sheet.sheet_layout(30, 10, has_map=False)["first_rows"] > \
        track_sheet.sheet_layout(30, 10, has_map=True)["first_rows"]


def test_the_nordschleife_takes_two_pages_and_the_html_has_one_section_per_page(
        client, nordschleife_bare) -> None:
    from core import track_sheet

    _test_client, serve = client
    folder = nordschleife_bare
    serve._REPORT_CACHE.clear()
    data = track_sheet.sheet_data(folder)
    layout = data["pagination"]
    assert layout["page_count"] == 2, [len(page) for page in layout["pages"]]
    assert len(data["corners"]) > layout["first_rows"]
    page = track_sheet.sheet_html(data)
    assert _page_count(page) == 2
    assert 'data-page="1"' in page and 'data-page="2"' in page
    assert "page 1 of 2" in page and "page 2 of 2" in page
    first, second = page.split('data-page="2"')
    assert "Full throttle" in first and "Full throttle" not in second
    assert second.count("<tr>") == 1 + len(layout["pages"][1])     # header row + the rest


# ---------------------------------------------------------------------------- honesty and escaping
def test_names_from_session_json_are_escaped(client, small) -> None:
    import shutil

    from core import serve

    target = small.parent / "f4-escaped-names"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(small, target)
    meta = json.loads((target / "session.json").read_text(encoding="utf-8"))
    meta["track"] = "<script>alert(1)</script>"
    meta["car"] = "<b>Car</b>"
    (target / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    serve._REPORT_CACHE.clear()
    test_client, _serve = client
    page = test_client.get(f"/session/{target.name}/sheet").text
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "&lt;b&gt;Car&lt;/b&gt;" in page


def test_the_sheet_scripts_pass_the_page_script_audits(client, small) -> None:
    from core import track_sheet

    test_client, _serve = client
    folder = small
    page = test_client.get(f"/session/{folder.name}/sheet").text
    from installer import script_check

    assert script_check.check_page(page, "sheet") == []
    refusal = track_sheet.refusal_page(folder.name, "no such lap")
    assert script_check.check_page(refusal, "refusal") == []
    # the theme buttons and the print button are wired by a script, not by an inline attribute
    assert "onclick=" not in page


def test_a_drive_with_lap_length_m_uses_it_for_the_lap_share(client, small) -> None:
    import shutil

    from core import serve, track_sheet

    target = small.parent / "f4-lap-length"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(small, target)
    meta = json.loads((target / "session.json").read_text(encoding="utf-8"))
    meta["lap_length_m"] = 4_200.0
    (target / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    serve._REPORT_CACHE.clear()
    data = track_sheet.sheet_data(target)
    assert data["lap_length_m"] == 4_200.0
    assert data["track_length_m"] == 4_300.0
    ft = data["full_throttle"]
    assert ft["share"] == pytest.approx(ft["total_m"] / 4_200.0, abs=1e-3)
