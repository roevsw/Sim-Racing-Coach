"""The progress table drawn as a chart: best lap over time, conditions kept apart.

The Session tab's Progress panel is a table (`analysis.series.progress_series`,
`core.serve_tabs._progress`). The progress chart adds a chart beside it
(`core.progress_chart`) that draws the table's own rows, and these tests pin what it must do:

* **same rows, same numbers** — one dot per table row, at the table's own best lap to the
  millisecond; the table's markup is untouched and still carries no inline style;
* **conditions kept apart** — every dot sits in its best lap's condition key
  (`laps.pb.condition_key`: `label/temp_band`), a line joins only dots of the same key, a condition
  with one drive is a single dot, and the legend names each key with its count;
* **three colour modes** — every colour in the chart is one of the page's theme variables, and
  each is defined for white, grey and dark;
* **switchable off** — a checkbox hides only the drawing (never the table) and remembers its
  answer in the browser's `localStorage` under `simcoach.progress_chart` (run in quickjs);
* **honest edges** — a row without a readable date stays in the table and is named under the
  chart; a folder whose drives have no readable date, or whose progress series is unavailable, gets
  no chart panel at all.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from real_drives import drive, needs

from analysis import series
from core import progress_chart, serve_tabs
from core.contract import Frame, SessionMeta
from core.session import read_json, summary
from ingest.recorder import Recorder
from laps import facts

TRACK_M, HZ = 4_000.0, 20.0

#: The real Nordschleife drive, which is not in the repository: these two tests run only where it is
#: in `sessions/` (on the rig the driver's own folders are searched the same way).
REAL_NATIVE = drive("2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
REAL_SIMHUB = drive("2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3")


@pytest.fixture(autouse=True)
def _own_store(tmp_path):
    facts.set_directory(tmp_path / "store")
    serve_tabs._SERIES_CACHE.clear()
    yield
    facts.set_directory(None)
    serve_tabs._SERIES_CACHE.clear()


def _drive(base: Path, speeds, *, day: int = 1, rain: float = 0.0, track_temp: float = 18.0,
           source: str = "native_ams2", date_utc: str | None = None,
           layout: str = "GP") -> Path:
    """An out-lap, then one timed lap per speed (m/s), recorded through the real recorder.

    `rain` and `track_temp` go into every row, so `laps.conditions.summarise` labels the drive as
    the test asks: no rain and 18 °C is `dry/mild`, 0.35 rain is `wet`, 35 °C is `hot`.
    """
    stamp = date_utc or f"2026-01-{day:02d}T10:00:00Z"
    meta = SessionMeta(track="Ring", layout=layout, car="C", car_class="K",
                       date_utc=stamp, game="AMS2", source=source,
                       sample_hz=HZ, track_length_m=TRACK_M)
    recorder = Recorder(base, meta, {"channels": {}}, stream=False, frame_writes=False)
    recorder.worker_enabled = False
    clock = 0.0
    for lap, speed in enumerate([40.0, *speeds]):
        at = 3_500.0 if lap == 0 else 1.0
        while at < TRACK_M:
            recorder.add(Frame(t_s=clock, lap=lap + 1, values={
                "lap_dist_m": at, "speed_kmh": speed * 3.6, "lap_valid": 1,
                "throttle": 1.0, "brake": 0.0, "gear": 5, "x_m": at, "z_m": 0.0,
                "rain_density": rain, "snow_density": 0.0,
                "track_temp_c": track_temp, "air_temp_c": track_temp - 5.0}),
                evidence={"seq": 0, "seq_delta": 1, "paused_frames": 0,
                          "game_state": 2, "game_last_lap_s": None})
            clock += 1.0 / HZ
            at += speed / HZ
    return Path(recorder.close().root)


@pytest.fixture()
def pool(tmp_path) -> dict[str, Path]:
    """Five drives of one car, track and layout: two dry/cool, one dry/cool of another day — and
    one wet/cold and one dry/hot, so two weathers and two temperature bands are on the chart."""
    return {
        "dry_a": _drive(tmp_path, [50.0, 52.0], day=1, track_temp=15.0),
        "dry_b": _drive(tmp_path, [51.0, 49.0], day=2, track_temp=15.0),
        "wet": _drive(tmp_path, [55.0, 56.0], day=3, rain=0.35, track_temp=8.0),
        "wet_b": _drive(tmp_path, [54.0, 53.0], day=4, rain=0.35, track_temp=8.0),
        "hot": _drive(tmp_path, [60.0], day=5, track_temp=35.0),
    }


@pytest.fixture()
def client(tmp_path):
    """`(TestClient, serve, session folder)` over the pool, the way `test_g21_session_motion` does."""
    from fastapi.testclient import TestClient

    from core import serve

    _drive(tmp_path, [50.0], day=1, track_temp=15.0)
    folder = _drive(tmp_path, [49.0], day=2, track_temp=15.0)
    previous_sessions, previous_service = serve.SESSIONS_DIR, serve._service
    serve.SESSIONS_DIR, serve._service = tmp_path, None
    serve._REPORT_CACHE.clear()
    try:
        yield TestClient(serve.app), serve, folder.name
    finally:
        serve.SESSIONS_DIR, serve._service = previous_sessions, previous_service
        serve._REPORT_CACHE.clear()


@pytest.fixture()
def page(client) -> str:
    test_client, _serve, session = client
    response = test_client.get(f"/session/{session}?tab=session")
    assert response.status_code == 200
    return response.text


def _chart(page: str) -> str:
    """The Progress chart section as the page serves it."""
    start = page.index("<section id='progresschart'>")
    end = page.index("</section>", start) + len("</section>")
    return page[start:end]


def _dots(chart: str) -> list[tuple[str, float, str]]:
    """The chart's data dots as `(session, best lap in seconds, condition key)`, in page order."""
    return [(session, float(time_s), condition) for session, time_s, condition in re.findall(
        r"<circle [^>]*data-session='([^']*)' data-time='([^']*)' data-condition='([^']*)'",
        chart)]


def _lines(chart: str) -> dict[str, list[tuple[float, float]]]:
    """The polylines as `condition key -> [(x, y), ...]`."""
    out: dict[str, list[tuple[float, float]]] = {}
    for key, points in re.findall(
            r"<polyline [^>]*data-condition='([^']*)' points='([^']*)'", chart):
        out[key] = [(float(x), float(y)) for x, y in
                    (pair.split(",") for pair in points.split())]
    return out


def _legend(chart: str) -> dict[str, int]:
    """The legend as `condition key -> drive count`."""
    return {key: int(count) for key, count in re.findall(
        r"class='pclegend' data-condition='([^']*)'[^>]*>.*?</svg> [^<]* · (\d+)</span>", chart)}


def _table_rows(table: str) -> list[tuple[str, float, int]]:
    """The progress table's data rows: `(folder, best lap, laps driven)`."""
    rows = re.findall(r"<tr><td>[^<]*</td><td>([0-9.]+)[^<]*</td><td>[^<]*</td>"
                      r"<td>(\d+)</td><td class='muted'>([^<]*)</td></tr>", table)
    return [(name, float(time_s), int(laps)) for time_s, laps, name in rows]


# ---------------------------------------------------------------------------------- the data layer
def test_the_series_marks_carry_each_best_laps_condition_key(pool) -> None:
    """The progress series keeps its numbers and gains each row's condition key and lap number."""
    first = pool["dry_a"]
    progress = series.progress_series(first)
    assert progress.x["values"] == [folder.name for folder in
                                    (pool["dry_a"], pool["dry_b"], pool["wet"], pool["wet_b"],
                                     pool["hot"])]
    assert progress.series[0]["values"] == pytest.approx(
        [summary(folder)["best_lap_s"] for folder in
         (pool["dry_a"], pool["dry_b"], pool["wet"], pool["wet_b"], pool["hot"])], abs=1e-3)
    marks = {mark["session"]: mark for mark in progress.marks}
    expected = {pool["dry_a"].name: "dry/cool", pool["dry_b"].name: "dry/cool",
                pool["wet"].name: "wet/cold", pool["wet_b"].name: "wet/cold",
                pool["hot"].name: "dry/hot"}
    for name, key in expected.items():
        mark = marks[name]
        assert mark["condition_key"] == key, (name, mark["condition_key"])
        assert mark["conditions"]["label"] == key.split("/")[0]
        assert mark["conditions"]["temp_band"] == key.split("/")[1]
        assert mark["time_s"] == pytest.approx(
            summary(Path(first).parent / name)["best_lap_s"], abs=1e-3)
        assert isinstance(mark["lap"], int) and mark["laps"] >= 1


def test_a_folded_drive_reports_the_conditions_of_the_recording_it_names(tmp_path) -> None:
    """Two windows of one drive stay one row (identity unchanged) and state the native conditions."""
    native = _drive(tmp_path, [50.0, 49.0], source="native_ams2",
                    date_utc="2026-01-01T10:00:00Z", track_temp=15.0)
    simhub = _drive(tmp_path, [50.2, 49.3], source="simhub",
                    date_utc="2026-01-01T10:00:40Z")
    progress = series.progress_series(native)
    assert progress.meta["sessions"] == 1 and progress.meta["recordings"] == 2
    (mark,) = progress.marks
    assert mark["merged"] is True and mark["session"] == native.name
    assert sorted(mark["recordings"]) == sorted([native.name, simhub.name])
    # the SimHub window states no weather; the native recording it folded into does
    assert mark["condition_key"] == "dry/cool", mark["conditions"]
    # one dot on the chart, in the native conditions — never two lines for one drive
    chart = progress_chart.panel(progress.to_dict())
    assert [(name, key) for name, _time, key in _dots(chart)] == [(native.name, "dry/cool")]
    assert _legend(chart) == {"dry/cool": 1}


# ---------------------------------------------------------------------------------- the chart's rows
def test_the_chart_draws_one_dot_per_row_with_the_tables_numbers(pool) -> None:
    """Every table row is one dot, at the table's own best lap to the millisecond."""
    first = pool["dry_a"]
    table = serve_tabs._progress(str(first))
    chart = serve_tabs._progress_chart(str(first))
    rows = _table_rows(table)
    assert len(rows) == 5
    dots = _dots(chart)
    assert len(dots) == len(rows)
    for (name, time_s, laps), (dot_session, dot_time, _condition) in zip(rows, dots):
        assert dot_session == name
        assert dot_time == pytest.approx(time_s, abs=1e-3)
    # the dots are in the table's order, and every value is the series' own best lap
    data = series.build(first, "progress")
    assert [name for name, _time, _key in dots] == list(data["x"]["values"])
    assert [time for _name, time, _key in dots] == pytest.approx(
        [round(value, 3) for value in data["series"][0]["values"]], abs=1e-3)


def test_the_table_is_untouched_and_the_chart_is_added_beside_it(client, page) -> None:
    """The progress table's markup is the one `_progress` builds; the chart is a sibling panel."""
    _client, _serve, session = client
    table = serve_tabs._progress(str(Path(_serve.SESSIONS_DIR) / session))
    assert "<table id='progress'>" in table
    assert table in page, "the served table is not the table `_progress` builds"
    assert page.index(table) + len(table) <= page.index("<section id='progresschart'>"), \
        "the chart is not after the table"
    chart = _chart(page)
    assert "<table" not in chart, "the chart panel re-drew a table"
    assert "progresschartdraw" in chart
    # the table still carries no inline style of the chart's (G21 pinned the same for the table)
    assert "style=" not in table


# ------------------------------------------------------------------------- conditions kept apart
def test_each_condition_key_gets_its_own_line_and_only_its_own_dots(pool) -> None:
    """A line joins dots of one condition key only; a one-drive condition is one dot, no line."""
    first = pool["dry_a"]
    chart = serve_tabs._progress_chart(str(first))
    dots = _dots(chart)
    lines = _lines(chart)
    assert sorted(key for _name, _time, key in dots) == sorted(
        ["dry/cool", "dry/cool", "wet/cold", "wet/cold", "dry/hot"])
    # dry/cool: two drives, one line through those two dots and nothing else
    dry_points = [(x, y) for x, y in _coords(chart, "dry/cool")]
    assert len(dry_points) == 2 and lines["dry/cool"] == dry_points
    # wet/cold: two drives, its own line, never joined to the dry ones
    wet_points = [(x, y) for x, y in _coords(chart, "wet/cold")]
    assert len(wet_points) == 2 and lines["wet/cold"] == wet_points
    assert wet_points != dry_points
    # dry/hot: one drive -> a dot, and no line at all
    assert len(_coords(chart, "dry/hot")) == 1
    assert "dry/hot" not in lines
    # the legend names every condition key with the number of drives behind it
    assert _legend(chart) == {"dry/cool": 2, "wet/cold": 2, "dry/hot": 1}
    # the lines share no point: two condition keys never meet on one polyline
    assert not (set(dry_points) & set(wet_points))


def _coords(chart: str, key: str) -> list[tuple[float, float]]:
    """The (cx, cy) of the dots of one condition key, in page order."""
    out = []
    for cx, cy, condition in re.findall(
            r"<circle cx='([0-9.]+)' cy='([0-9.]+)' r='[0-9.]+' [^>]*"
            r"data-condition='([^']*)'", chart):
        if condition == key:
            out.append((float(cx), float(cy)))
    return out


def test_dry_and_wet_are_two_lines_even_when_the_wet_lap_is_faster(tmp_path) -> None:
    """A quicker wet lap is not progress on the dry trend: the two keys stay apart."""
    dry = _drive(tmp_path, [50.0, 49.0], day=1, track_temp=15.0)
    _wet_a = _drive(tmp_path, [45.0, 44.0], day=2, rain=0.35, track_temp=8.0)
    wet_b = _drive(tmp_path, [44.5, 44.2], day=3, rain=0.35, track_temp=8.0)
    chart = progress_chart.panel(series.progress_series(dry).to_dict())
    assert _legend(chart) == {"dry/cool": 1, "wet/cold": 2}
    assert list(_lines(chart)) == ["wet/cold"]           # only the wet key has two drives
    assert len(_lines(chart)["wet/cold"]) == 2
    assert [key for _name, _time, key in _dots(chart)] == ["dry/cool", "wet/cold", "wet/cold"]
    # the chart does not order or average across conditions: each dot is its own drive's best lap
    dry_times = [time for _name, time, key in _dots(chart) if key == "dry/cool"]
    wet_times = [time for _name, time, key in _dots(chart) if key == "wet/cold"]
    assert dry_times == pytest.approx([summary(dry)["best_lap_s"]], abs=1e-3)
    assert wet_times == pytest.approx(
        [summary(_wet_a)["best_lap_s"], summary(wet_b)["best_lap_s"]], abs=1e-3)


def test_a_drive_whose_conditions_are_unknown_is_its_own_muted_series(tmp_path) -> None:
    """A SimHub-only drive states no weather: `unknown` is its own key, never folded into dry."""
    dry = _drive(tmp_path, [50.0, 49.0], day=1, track_temp=15.0)
    # no rain/temperature channels at all: `laps.conditions.summarise` says `unknown`
    meta = SessionMeta(track="Ring", layout="GP", car="C", car_class="K",
                       date_utc="2026-01-02T10:00:00Z", game="AMS2", source="simhub",
                       sample_hz=HZ, track_length_m=TRACK_M)
    recorder = Recorder(tmp_path, meta, {"channels": {}}, stream=False, frame_writes=False)
    recorder.worker_enabled = False
    clock = 0.0
    for lap, speed in enumerate([40.0, 52.0]):
        at = 3_500.0 if lap == 0 else 1.0
        while at < TRACK_M:
            recorder.add(Frame(t_s=clock, lap=lap + 1, values={
                "lap_dist_m": at, "speed_kmh": speed * 3.6, "lap_valid": 1,
                "throttle": 1.0, "brake": 0.0, "gear": 5}),
                evidence={"seq": 0, "seq_delta": 1, "paused_frames": 0,
                          "game_state": 2, "game_last_lap_s": None})
            clock += 1.0 / HZ
            at += speed / HZ
    unknown = Path(recorder.close().root)
    progress = series.progress_series(dry)
    marks = {mark["session"]: mark for mark in progress.marks}
    assert marks[unknown.name]["condition_key"] == "unknown"
    chart = progress_chart.panel(progress.to_dict())
    assert _legend(chart) == {"dry/cool": 1, "unknown": 1}
    assert "dry/cool" not in _lines(chart) and "unknown" not in _lines(chart)
    # the swatch is muted and dashed: the absence of a measurement reads as one
    swatch = re.search(r"class='pclegend' data-condition='unknown'.*?stroke:([^;']+);"
                       r"stroke-width:2.2([^'\"]*)'", chart)
    assert swatch and swatch.group(1) == "var(--muted)" and "stroke-dasharray" in swatch.group(2)


def test_every_weather_label_and_band_has_a_style_of_its_own() -> None:
    """Each label gets a colour variable (known or not), each band its own dash, unknown dashed."""
    for label in ("dry", "damp", "wet", "snow", "mixed", "unknown", "hail"):
        colour, dash = progress_chart.condition_style(f"{label}/cold")
        assert colour.startswith("var(--") and colour.endswith(")"), (label, colour)
        assert isinstance(dash, str)
    dashes = [progress_chart.condition_style(f"dry/{band}")[1]
              for band in ("cold", "cool", "mild", "hot")]
    assert len(set(dashes)) == 4, dashes
    assert progress_chart.condition_style("unknown") == ("var(--muted)", "5 3")
    assert progress_chart.condition_style("hail")[0] == "var(--fg)"       # an unseen label is drawn
    assert progress_chart.condition_style("") == ("var(--muted)", "5 3")


def test_drawing_the_chart_writes_nothing_into_a_drive(pool) -> None:
    """Old drives are never rewritten: every file's name, size and mtime is the same after."""
    def stamp(folder: Path) -> list[tuple[str, int, int]]:
        return sorted((str(path.relative_to(folder)), path.stat().st_size, path.stat().st_mtime_ns)
                      for path in folder.rglob("*") if path.is_file())

    folders = list(pool.values())
    before = {folder: stamp(folder) for folder in folders}
    assert before[folders[0]], "the fixture has no drive files to compare"
    serve_tabs._SERIES_CACHE.clear()
    chart = serve_tabs._progress_chart(str(folders[0]))
    assert "<svg id='progresschart-svg'" in chart
    assert {folder: stamp(folder) for folder in folders} == before


# ---------------------------------------------------------------------------- the three colour modes
def test_the_chart_takes_every_colour_from_the_pages_theme_variables(pool, page) -> None:
    """Every colour is a theme variable, and white, grey and dark each define all of them."""
    chart = _chart(page)
    used = set(re.findall(r"var\((--[a-z0-9-]+)\)", chart))
    assert used, "the chart names no theme variable"
    # the whole pool's chart wears a weather colour and a band: dry and wet are both present
    pool_chart = serve_tabs._progress_chart(str(pool["dry_a"]))
    weathered = set(re.findall(r"var\((--[a-z0-9-]+)\)", pool_chart))
    assert {"--sel", "--s-purple"} <= weathered
    assert re.search(r"(?<!&)#[0-9a-fA-F]{6}\b", pool_chart) is None, "a fixed hex colour"
    every = used | weathered | {name for value in progress_chart.WEATHER_COLOURS.values()
                                for name in re.findall(r"var\((--[a-z0-9-]+)\)", value)}
    for colour in ("--sel", "--s-purple", "--s-green", "--s-yellow", "--muted", "--grid", "--axis",
                   "--fg", "--panel", "--border"):
        assert colour in every, f"the chart never uses {colour}"
    assert re.search(r"(?<!&)#[0-9a-fA-F]{6}\b", chart) is None, "a fixed hex colour in the chart"
    # every variable the chart uses is defined in all three colour modes of the page frame
    style = page[page.index("<style>"):page.index("</style>")]
    blocks = {}
    for name, pattern in (("white", r":root \{(.*?)\}"),
                          ("grey", r"html\.theme-grey \{(.*?)\}"),
                          ("dark", r"html\.theme-dark \{(.*?)\}")):
        found = re.search(pattern, style, re.S)
        assert found, f"the page frame has no {name} colour block"
        blocks[name] = dict(re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;]+);", found.group(1)))
    for name, defined in blocks.items():
        missing = sorted(variable for variable in every if variable not in defined)
        assert not missing, f"{name} mode does not define {missing}"


# --------------------------------------------------------------------------------- switchable off
def test_the_chart_has_a_switch_for_the_drawing_only(page) -> None:
    """The checkbox sits in the panel; the draw div holds the SVG and legend, never the table."""
    chart = _chart(page)
    assert "<input type='checkbox' id='progresschartswitch' checked>" in chart
    assert "show this chart" in chart
    draw = chart[chart.index("<div id='progresschartdraw'>"):chart.index("<script>")]
    assert "<svg id='progresschart-svg'" in draw
    assert "<table" not in draw
    script = re.search(r"<script>(.*?)</script>", chart, re.S).group(1)
    assert progress_chart.SWITCH_KEY == "simcoach.progress_chart"
    assert "simcoach.progress_chart" in script
    assert "localStorage.getItem(KEY)" in script and "localStorage.setItem(KEY" in script
    assert "draw.hidden = !on" in script
    assert "getElementById('progress')" not in script, "the switch touches the table"


SWITCH_STUB = r"""
var __byId = {};
var STORE = {};
function El(tag) {
  return {
    tagName: tag, hidden: false, checked: false, _on: {},
    addEventListener: function (type, fn) { (this._on[type] = this._on[type] || []).push(fn); },
    fire: function (type) {
      var list = this._on[type] || [];
      for (var i = 0; i < list.length; i += 1) list[i]({type: type});
    }
  };
}
var document = {
  getElementById: function (id) { return __byId[id] === undefined ? null : __byId[id]; }
};
var localStorage = {
  getItem: function (key) { return key in STORE ? STORE[key] : null; },
  setItem: function (key, value) { STORE[key] = String(value); }
};
"""


def _switch(page: str, stored: str | None = None):
    """Run the panel's own script on a small DOM, with `simcoach.progress_chart` as stored."""
    quickjs = pytest.importorskip("quickjs")
    chart = _chart(page)
    script = re.search(r"<script>(.*?)</script>", chart, re.S).group(1)
    context = quickjs.Context()
    context.eval(SWITCH_STUB)
    context.eval("__byId['progresschartswitch'] = El('input');"
                 " __byId['progresschartdraw'] = El('div');")
    if stored is not None:
        context.eval(f"STORE[{json.dumps(progress_chart.SWITCH_KEY)}] = {json.dumps(stored)};")
    context.eval(script)
    return context


def test_the_switch_is_on_by_default_and_remembers_off(page) -> None:
    """Default on; a stored 0 hides the drawing and unticks the box; a click stores the answer."""
    context = _switch(page)
    assert context.eval("__byId['progresschartdraw'].hidden") is False
    assert context.eval("__byId['progresschartswitch'].checked") is True

    off = _switch(page, stored="0")
    assert off.eval("__byId['progresschartdraw'].hidden") is True
    assert off.eval("__byId['progresschartswitch'].checked") is False

    # the driver ticks the box again: the drawing comes back and the choice is stored as '1'
    context.eval("__byId['progresschartswitch'].checked = true;"
                 " __byId['progresschartswitch'].fire('change');")
    assert context.eval("__byId['progresschartdraw'].hidden") is False
    assert str(context.eval(f"STORE[{json.dumps(progress_chart.SWITCH_KEY)}]")) == "1"
    # and unticks it: hidden again, stored as '0'
    context.eval("__byId['progresschartswitch'].checked = false;"
                 " __byId['progresschartswitch'].fire('change');")
    assert context.eval("__byId['progresschartdraw'].hidden") is True
    assert str(context.eval(f"STORE[{json.dumps(progress_chart.SWITCH_KEY)}]")) == "0"


# ----------------------------------------------------------------------------------- honest edges
def test_a_drive_without_a_readable_date_is_named_and_left_out_of_the_chart(tmp_path) -> None:
    """No date, no guessed time: the row stays in the table and the caption names it."""
    dated = _drive(tmp_path, [50.0, 49.0], day=1, track_temp=15.0)
    undated = _drive(tmp_path, [55.0], day=2, track_temp=15.0)
    path = undated / "session.json"
    payload = read_json(path)
    payload.pop("date_utc", None)
    path.write_text(json.dumps(payload), encoding="utf-8")
    serve_tabs._SERIES_CACHE.clear()
    table = serve_tabs._progress(str(dated))
    assert len(_table_rows(table)) == 2, "the table dropped the undated drive"
    chart = serve_tabs._progress_chart(str(dated))
    assert [name for name, _time, _key in _dots(chart)] == [dated.name]
    assert f"1 drive(s) have no readable date and are in the table only: {undated.name}." in chart


def test_no_dated_drive_means_no_chart_panel(tmp_path) -> None:
    """With nothing to place on a time axis the panel is left out (§13 D3); the table stays."""
    first = _drive(tmp_path, [50.0], day=1, track_temp=15.0)
    second = _drive(tmp_path, [55.0], day=2, track_temp=15.0)
    for folder in (first, second):
        path = folder / "session.json"
        payload = read_json(path)
        payload["date_utc"] = "not a date"
        path.write_text(json.dumps(payload), encoding="utf-8")
    serve_tabs._SERIES_CACHE.clear()
    assert len(_table_rows(serve_tabs._progress(str(first)))) == 2
    assert serve_tabs._progress_chart(str(first)) == ""


def test_a_folder_with_no_progress_series_gets_no_chart(tmp_path) -> None:
    """A series that cannot be drawn is dropped, never drawn empty (§13 D3)."""
    assert progress_chart.panel(None) == ""
    assert progress_chart.panel({"available": False}) == ""
    empty = tmp_path / "2026-01-01_1000_ams2_ring_c"
    empty.mkdir()
    (empty / "session.json").write_text(json.dumps({
        "track": "Ring", "layout": "GP", "car": "C", "car_class": "K",
        "date_utc": "2026-01-01T10:00:00Z", "game": "AMS2", "source": "native_ams2",
        "sample_hz": HZ, "track_length_m": TRACK_M, "laps": [],
    }), encoding="utf-8")
    assert serve_tabs._progress_chart(str(empty)) == ""


def test_the_session_page_serves_the_chart_with_the_switches_script_clean(page) -> None:
    """The chart reaches the Session tab, after the table, and its script passes the syntax gate."""
    from installer import script_check

    chart = _chart(page)
    assert "<svg id='progresschart-svg'" in chart
    assert page.index("<table id='progress'>") < page.index("<section id='progresschart'>")
    problems = script_check.check_page(page, "session")
    assert not problems, script_check.report(problems)


@needs(REAL_NATIVE, "the 2026-12-12 03:35 Nordschleife native drive")
def test_the_chart_on_a_real_drive_matches_the_table(tmp_path) -> None:
    """The real 8-lap Nordschleife drive: one row (folded with its SimHub window), one dot."""
    from analysis import series as series_mod

    progress = series_mod.progress_series(REAL_NATIVE)
    chart = progress_chart.panel(progress.to_dict())
    dots = _dots(chart)
    assert len(dots) == progress.meta["sessions"] == 1
    name, time_s, key = dots[0]
    assert name == REAL_NATIVE.name
    assert time_s == pytest.approx(summary(REAL_NATIVE)["best_lap_s"], abs=1e-3)
    assert key == "dry/cold"
    assert _legend(chart) == {"dry/cold": 1}
