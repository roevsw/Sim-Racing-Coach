"""G10a — the Session tab must not read the whole session once per panel.

FIX-LIST G10(a) / rig check v0.3.5 §3: **the Session tab is now the slow one** — 13.6 s on the
28-lap Monza session, 4.9 s on Imola, on the first visit after a start, while Graphs (G5c) had just
been brought to 0.99 s. Same disease: `core.serve_tabs` builds five panels, and three of them went to
the disk for the whole session:

* `analysis.series.load` parsed every lap once (the sector grid needs all of them — that one stays);
* `charts.grip_points` called `timeloss.load_session` → **every lap parsed a second time**;
* `charts.tyre_temperatures` called `timeloss.load_session` → *and* `core.csvio.read_csv` on every lap
  file for four columns, which is 2.8 s of a 168 MB drive on its own.

Measured on the development checkout on the 13-lap 16:03 drive, one cold pass over the tab:

| step | before | after |
| --- | --- | --- |
| `series.load` (all 13 laps, the sector grid) | 1.7 s | 1.7 s |
| grip circle | 1.72 s | 0.00 s |
| shift table (its own `max_rpm` column) | 0.89 s | 0.89 s |
| tyre table | 5.52 s | 0.98 s |
| **the panels** | **9.82 s** | **3.54 s** |

The two panels now read through `analysis.series`' cache — the same traces, parsed by the same
`timeloss.LapTrace.from_csv`, and a partial column read for the tyres instead of all sixty columns.

Two things this file pins, in the order the fix list asks for them:

* **not a byte of the rendered panel changes** — the v0.3.5 bodies of both functions are kept below
  as the oracle (`_v035_*`), fed from `timeloss.load_session` and `core.csvio.read_csv`, and the HTML
  `serve_tabs` renders from each is compared character for character, on a synthetic session and on
  both real drives;
* **the session is parsed once per visit** — one `LapTrace.from_csv` per lap file for all four
  panels together, no `timeloss.load_session` call at all, and no full-CSV read for the tyre table.

One behaviour does change, deliberately, and only where a lap file cannot be read: `load_session`
raised and the panel was dropped, so one unreadable lap hid the grip circle and the tyre table of
every other lap (the disease rig D1 closed for the report). The panels are now built from the laps
that can be read, and say so in a note. `test_one_unreadable_lap_no_longer_hides_the_panels` pins it;
both real drives here and on the rig are fully readable, so no page the driver has seen moves.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from real_drives import drive, lap, lap_numbers, needs

from analysis import charts, series, timeloss
from core import serve_tabs

REPO = Path(__file__).resolve().parents[1]
#: 13 laps, 168 MB: crash, restart, pit stop, a stalled lap and a damaged raw stream.
DRIVE_1603 = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
#: 4 laps, 42 MB: out-lap, the 16.79 s pause in lap 2, best lap 3.
DRIVE_1134 = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")

needs_1603 = needs(DRIVE_1603, "the 2026-11-29 16:03 drive")
needs_1134 = needs(DRIVE_1134, "the 2026-11-29 11:34 drive")


# --------------------------------------------------------------------------------------------------
# The fixtures
# --------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def session_folder(tmp_path_factory) -> Path:
    """Four laps of a short ring, the first one spun — so the reference is not the last lap."""
    from ingest.synthetic import SyntheticTrack, write_session

    base = tmp_path_factory.mktemp("g10a")
    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=12, corner_radius_m=20.0)
    return write_session(base, track, laps=4, spin_lap=1, hz=30.0)


def clear_everything() -> None:
    """Every memo between a rendered panel and the disk, so a test measures a first visit."""
    from analysis import report

    timeloss.clear_caches()
    series.clear_cache()
    serve_tabs._SERIES_CACHE.clear()
    serve_tabs._MEASURE_CACHE.clear()
    for name in dir(report):
        value = getattr(report, name)
        if name.endswith("_CACHE") and isinstance(value, dict):
            value.clear()


# --------------------------------------------------------------------------------------------------
# The oracle: the two panels exactly as v0.3.5 built them
# --------------------------------------------------------------------------------------------------
# Kept here on purpose. `test_g5c_charts` does the same for the Graphs payloads: the shipped body
# stays in the test, so "the numbers did not move" is a comparison and not a promise. The helpers both
# versions share (`_grid`, `_channel_at`, the decimation, the median rule) are called from here too,
# so the comparison isolates the one thing that changed: where the traces and the columns come from.


def _v035_grip_points(folder, lap: int | None = None) -> dict:
    from analysis import timeloss as tl

    _meta, traces = tl.load_session(folder)
    by_number = {trace.number: trace for trace in traces}
    trace = by_number.get(lap) if lap is not None else None
    if trace is None:
        trace = tl.best_lap(list(traces))
    lat = charts._channel_at(trace, "lat_g", charts._grid(trace))
    lon = charts._channel_at(trace, "long_g", charts._grid(trace))
    points = [[round(a, 3), round(b, 3)] for a, b in zip(lat, lon) if a is not None and b is not None]
    if len(points) > charts.SCATTER_POINTS:
        step = len(points) / charts.SCATTER_POINTS
        points = [points[int(i * step)] for i in range(charts.SCATTER_POINTS)]
    return {"lap": trace.number, "points": points}


def _v035_lap_rows(folder, number: int) -> list[dict]:
    """The lap's rows for the frozen v0.3.5 panels — through the app's reader, not by file name.

    The oracle compares *panel code*, not file formats: v0.3.5 read `laps/lap_NNN.csv` with `read_csv`,
    and a drive the rig converted keeps `lap_NNN.colz` instead (rig check 2026-12-05 §10), so naming
    the text here made the oracle's tyre table empty and the comparison fail on the drive's shape.
    """
    return lap(folder, number)[1]


def _v035_tyre_temperatures(folder) -> dict:
    from analysis import timeloss as tl

    _meta, traces = tl.load_session(folder)
    out = []
    for trace in traces:
        rows = _v035_lap_rows(folder, trace.number)
        row: dict = {"number": trace.number}
        for wheel in ("fl", "fr", "rl", "rr"):
            values = []
            for entry in rows:
                try:
                    values.append(float(entry[f"tyre_temp_{wheel}_c"]))
                except (KeyError, TypeError, ValueError):
                    continue
            values.sort()
            row[wheel] = round(values[len(values) // 2], 1) if values else None
        out.append(row)
    return {"laps": out}


def _panels(folder: Path) -> dict[str, str]:
    """The two panels as `serve_tabs` renders them, from cold caches, in the tab's own order.

    `_sector_grid` runs first because that is the order `session_body` builds the tab in, and it is
    what puts the session's traces into `analysis.series`' cache.
    """
    clear_everything()
    return {
        "sector_grid": serve_tabs._sector_grid(str(folder)),
        "grip_circle": serve_tabs._grip_circle(str(folder)),
        "tyre_table": serve_tabs._tyre_table(str(folder)),
    }


def _panels_with_v035(folder: Path, monkeypatch) -> dict[str, str]:
    """The same three panels, with the two functions replaced by their v0.3.5 bodies."""
    monkeypatch.setattr(charts, "grip_points", _v035_grip_points)
    monkeypatch.setattr(charts, "tyre_temperatures", _v035_tyre_temperatures)
    return _panels(folder)


# --------------------------------------------------------------------------------------------------
# 1. Not a byte of the panel changes
# --------------------------------------------------------------------------------------------------
def test_the_grip_circle_and_the_tyre_table_render_the_same_bytes(session_folder, monkeypatch) -> None:
    """The whole panel HTML — heading, caption, the shipped JSON, the script — is unchanged."""
    after = _panels(session_folder)
    monkeypatch.undo()
    before = _panels_with_v035(session_folder, monkeypatch)

    assert after["grip_circle"] == before["grip_circle"]
    assert after["tyre_table"] == before["tyre_table"]
    assert "const GRIP" in after["grip_circle"], "the grip circle drew nothing at all"
    assert "<td>" in after["tyre_table"], "the tyre table drew no row"


def test_the_grip_circle_payload_is_the_same_dict(session_folder, monkeypatch) -> None:
    """And at the level below the HTML: the points themselves, dot for dot."""
    clear_everything()
    now = charts.grip_points(session_folder)
    clear_everything()
    then = _v035_grip_points(session_folder)
    assert json.dumps(now, sort_keys=True) == json.dumps(then, sort_keys=True)

    # an explicit lap, and one the session does not have: both must answer as before
    for lap in (3, 99):
        clear_everything()
        now = charts.grip_points(session_folder, lap)
        clear_everything()
        then = _v035_grip_points(session_folder, lap)
        assert json.dumps(now, sort_keys=True) == json.dumps(then, sort_keys=True), lap
    assert charts.grip_points(session_folder, 99)["lap"] in (1, 2, 3, 4)


@needs_1134
def test_the_same_bytes_on_the_1134_drive(monkeypatch) -> None:
    """The 4-lap clean drive: same HTML from both implementations."""
    after = _panels(DRIVE_1134)
    monkeypatch.undo()
    before = _panels_with_v035(DRIVE_1134, monkeypatch)
    assert after["grip_circle"] == before["grip_circle"]
    assert after["tyre_table"] == before["tyre_table"]


@needs_1603
def test_the_same_bytes_on_the_1603_drive(monkeypatch) -> None:
    """The 13-lap drive with the damaged stream: same HTML from both implementations."""
    after = _panels(DRIVE_1603)
    monkeypatch.undo()
    before = _panels_with_v035(DRIVE_1603, monkeypatch)
    assert after["grip_circle"] == before["grip_circle"]
    assert after["tyre_table"] == before["tyre_table"]


# --------------------------------------------------------------------------------------------------
# 2. One parse per session per visit
# --------------------------------------------------------------------------------------------------
def _count_parses(monkeypatch, folder: Path) -> list[str]:
    """Run the tab's panels cold and return one entry per lap file they read.

    Both readers are counted — `LapTrace.from_store` (a record, or a store beside a text lap) and
    `LapTrace.from_csv` (the text) — because the claim is "one read of each lap per visit", not
    "which reader read it": on the rig's converted drives the panels read a record and the text
    reader is never called (rig check 2026-12-05 §10, where this counted zero reads of 13 laps).
    The name recorded is the lap's stem (`lap_003`), which is the same lap in either shape.
    """
    calls: list[str] = []
    original = timeloss.LapTrace.from_csv.__func__
    original_store = timeloss.LapTrace.from_store.__func__
    inside = {"csv": 0}                        # `from_csv` asks `from_store` first: one entry, not two

    def counting(cls, path, **kwargs):
        inside["csv"] += 1
        try:
            calls.append(Path(path).stem)
            return original(cls, path, **kwargs)
        finally:
            inside["csv"] -= 1

    def counting_store(cls, path, **kwargs):
        direct = inside["csv"] == 0
        trace = original_store(cls, path, **kwargs)
        if trace is not None and direct:       # read straight from the record by a panel that asks it
            calls.append(Path(path).stem)
        return trace

    monkeypatch.setattr(timeloss.LapTrace, "from_csv", classmethod(counting))
    monkeypatch.setattr(timeloss.LapTrace, "from_store", classmethod(counting_store))
    clear_everything()
    serve_tabs._sector_grid(str(folder))
    serve_tabs._progress(str(folder))
    serve_tabs._grip_circle(str(folder))
    serve_tabs._shift_table(str(folder))
    serve_tabs._tyre_table(str(folder))
    return calls


def test_all_five_panels_parse_each_lap_once(session_folder, monkeypatch) -> None:
    """Four laps, four parses.

    v0.3.5 needed twelve here (four for the sector grid, four for the grip circle, four for the tyre
    table), and a thirteenth read of every file through `core.csvio.read_csv` on top.
    """
    calls = _count_parses(monkeypatch, session_folder)
    numbers = lap_numbers(session_folder)
    assert numbers, "the fixture has no lap"
    assert sorted(calls) == [f"lap_{number:03d}" for number in numbers], \
        f"expected one parse per lap, got {len(calls)} calls: {calls}"


@needs_1603
def test_all_five_panels_parse_each_lap_once_on_the_1603_drive(monkeypatch) -> None:
    """The real cost: one parse per lap of the drive, not two, and not one per lap per panel.

    v0.4.0 (G19): the count is the drive's own. The development checkout's copy of the 16:03 drive has 13 lap
    files and the rig's has 17 — the driver kept driving after the crash — so "13 parses for the
    whole tab" is a statement about a copy, while "one parse per lap file, no lap read twice" is a
    statement about the reader and is the one this test makes. It holds at 13 laps and at 17.
    """
    lap_files = [f"lap_{number:03d}" for number in lap_numbers(DRIVE_1603)]
    calls = _count_parses(monkeypatch, DRIVE_1603)
    assert lap_files, f"{DRIVE_1603} has no lap file"
    assert sorted(calls) == lap_files, \
        f"expected one parse per lap, got {len(calls)} calls: {calls}"
    assert len(set(calls)) == len(lap_files), calls


def test_the_panels_never_call_load_session(session_folder, monkeypatch) -> None:
    """`timeloss.load_session` parses every lap and caches nothing: the panels must not reach for it.

    A future panel that needs "the whole session" gets it from `analysis.series.load`, which caches
    on the folder's own identity — so a second panel, a second visit, or the Graphs tab that follows
    pays nothing for it.
    """

    def refuse(folder):
        raise AssertionError("a Session-tab panel went to timeloss.load_session again (G10a)")

    clear_everything()
    monkeypatch.setattr(timeloss, "load_session", refuse)
    serve_tabs._grip_circle(str(session_folder))
    serve_tabs._tyre_table(str(session_folder))
    assert charts.grip_points(session_folder)["points"]
    assert charts.tyre_temperatures(session_folder)["laps"]


def test_the_tyre_table_reads_only_the_four_columns_it_needs(session_folder, monkeypatch) -> None:
    """All sixty columns of every row for four numbers was the 2.8 s half of the defect."""
    from core import csvio

    def refuse(path):
        raise AssertionError("the tyre table read the whole CSV again (G10a): read the four columns")

    clear_everything()
    monkeypatch.setattr(csvio, "read_csv", refuse)
    data = charts.tyre_temperatures(session_folder)
    assert data["laps"], "no lap in the tyre table"
    assert any(row.get("fl") is not None for row in data["laps"]), \
        "the four columns were not read at all"


def test_the_tyre_table_reports_none_for_a_lap_that_records_no_temperature(tmp_path) -> None:
    """§16 N7: a channel the game does not provide is empty, never 0 °C — through the new reader too."""
    from ingest.synthetic import SyntheticTrack, write_session

    track = SyntheticTrack("Test Ring", "GP", 2_000.0, 3, corners=6, corner_radius_m=20.0)
    folder = write_session(tmp_path, track, laps=2, hz=30.0)
    clear_everything()
    assert charts.tyre_temperatures(folder)["laps"][0]["fl"] is not None

    # blank the column in one lap, leaving the header: what a game without tyre data writes
    from core.csvio import read_csv, write_csv

    path = sorted((folder / "laps").glob("lap_*.csv"))[0]
    columns, rows = read_csv(path)
    for row in rows:
        row["tyre_temp_fl_c"] = None
    write_csv(path, columns, rows)
    clear_everything()

    first = charts.tyre_temperatures(folder)["laps"][0]
    assert first["fl"] is None, "an empty cell became a temperature"
    assert first["fr"] is not None, "the other three wheels were lost with it"


# --------------------------------------------------------------------------------------------------
# 3. The one behaviour that does change: an unreadable lap no longer hides the others
# --------------------------------------------------------------------------------------------------
def test_one_unreadable_lap_no_longer_hides_the_panels(tmp_path) -> None:
    """Rig D1's rule, applied to the two panels that still broke it.

    `load_session` parsed every lap into one list, so one unreadable lap raised inside
    `charts.grip_points` and `charts.tyre_temperatures`; `serve_tabs._measure_cached` catches the
    exception and drops the panel, and the driver lost the grip circle and every lap's tyre
    temperature because of one file. `analysis.series.load` keeps the readable laps and names the
    bad one in `notes`, which is what the report already does.
    """
    from ingest.synthetic import SyntheticTrack, write_session

    track = SyntheticTrack("Test Ring", "GP", 2_000.0, 3, corners=6, corner_radius_m=20.0)
    folder = write_session(tmp_path, track, laps=3, hz=30.0)
    victim = sorted((folder / "laps").glob("lap_*.csv"))[1]
    victim.write_text("this,is,not,the,contract\n" + "1,2,3,4,5\n", encoding="utf-8")
    clear_everything()

    session = series.load(folder)
    assert session.notes and "lap_002.csv" in session.notes[0], session.notes
    assert sorted(session.traces) == [1, 3]

    tyre = charts.tyre_temperatures(folder)
    assert [row["number"] for row in tyre["laps"]] == [1, 3]
    grip = charts.grip_points(folder)
    assert grip["points"], "the grip circle was dropped because one lap file was unreadable"
    assert "const GRIP" in serve_tabs._grip_circle(str(folder))
    assert "lap 2" not in serve_tabs._tyre_table(str(folder))
