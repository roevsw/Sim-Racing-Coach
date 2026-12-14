"""G33's seven placements — the pages the driver approved on 2026-12-02, one test each.

The driver approved, with their additions: (1) a "vs all-time best" column beside "vs best", a lap that beats
the PB marked; (2) the PB under the Report's title with **the date a link** that opens that lap; (3)
the three ranked corners measurable against the drive's best or the all-time best; (4) the ideal lap
under them, 200 m sectors, whole laps only, one drive once; (5) the PB as a tickable lap "PB, 1 Dec"
on Graphs and Lines; (6) History's PB card compact — **one row per track and car** — and each drive's
gap to the PB as it stood then; (7) the conditions switch, where `unknown` (a SimHub drive) never
cuts a drive off from its PB.

Everything is built from two synthetic drives so the tests run on the rig too: the earlier one slow,
the later one quick, same car/track/layout.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import serve, session as sessions
from ingest.synthetic import SyntheticTrack, write_session

RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)


def _pace(folder: Path, factor: float) -> Path:
    """Make every lap of `folder` `factor` times slower, rows and claims together.

    The synthetic writer drives every lap at one pace, so a "slower drive" has to be timed rather
    than only claimed: the lap files' `t_s` column and the raw stream are scaled (the distance column
    is untouched, so the lap is the same lap driven slower), and `session.json` states the new times.
    Scaling only the claims would leave the rows saying the old pace — the Report measures on the
    rows' clock, and the two drives would have the same gap for the wrong reason.
    """
    import csv
    import gzip

    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    raw_rows: list[dict] = []
    for path in sorted((folder / "laps").glob("lap_*.csv")):
        number = int(path.stem.split("_")[1])
        with path.open(encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        for row in rows:
            row["t_s"] = f"{float(row['t_s']) * factor:.6f}"
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        for row in rows:
            raw_rows.append({**row, "lap": str(number)})
        for lap in meta["laps"]:
            if int(lap.get("number") or 0) == number:
                lap["time_s"] = round(float(rows[-1]["t_s"]), 3)
    with gzip.open(folder / "raw.csv.gz", "wt", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(raw_rows[0]))
        writer.writeheader()
        writer.writerows(raw_rows)
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    sessions_clear()
    return folder


def sessions_clear() -> None:
    """Every cache that could hold the old pace of these folders."""
    from laps.read import clear_cache
    from laps import pb as pb_mod
    clear_cache()
    pb_mod.forget()


def _retime(folder: Path, times: list[float] | None = None, *, conditions: dict | None = None,
            date_utc: str | None = None) -> Path:
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    for index, lap in enumerate(meta["laps"]):
        if times is not None:
            lap.update({"type": "timed", "valid": True, "time_s": times[index]})
        if conditions is not None:
            lap["conditions"] = dict(conditions)
    if date_utc:
        meta["date_utc"] = date_utc
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder


@pytest.fixture()
def drives(tmp_path, monkeypatch):
    """An earlier slow drive and a later quick one; the quick one holds the PB."""
    base = tmp_path / "sessions"
    base.mkdir()
    older = _retime(write_session(base, RING, laps=2, hz=20.0),
                    conditions={"label": "dry", "temp_band": "cold"},
                    date_utc="2026-12-01T09:00:00Z")
    newer = _retime(write_session(base, RING, laps=2, hz=20.0),
                    conditions={"label": "dry", "temp_band": "cold"},
                    date_utc="2026-12-01T12:00:00Z")
    _pace(older, 1.12)                   # the earlier drive is 12 % slower, rows and all
    sessions_clear()
    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    from laps import pb as pb_mod
    pb_mod.forget()
    yield base, older, newer
    serve._REPORT_CACHE.clear()


@pytest.fixture()
def client(drives):
    from fastapi.testclient import TestClient

    return TestClient(serve.app)


def _page(client, folder, **query) -> str:
    params = "&".join(f"{name}={value}" for name, value in query.items())
    url = f"/session/{folder.name}?tab=report" + (f"&{params}" if params else "")
    response = client.get(url)
    assert response.status_code == 200, (url, response.status_code)
    return response.text


# ------------------------------------------------------------------------- (1) the column, and the mark
def test_the_report_has_a_column_for_the_all_time_best(client, drives) -> None:
    """`vs all-time best` sits beside `vs best`, and a lap that beat the PB is marked."""
    base, older, newer = drives
    page = _page(client, older)          # the slow drive, against the quick drive's PB
    header = page.split("<h3>Laps</h3><table><tr>", 1)[1].split("</tr>", 1)[0]
    assert "<th>vs best</th><th>vs all-time best</th>" in header, header
    row = page.split("<a href='?lap=2'>2</a>", 1)[1].split("</tr>", 1)[0]
    cells = [cell for cell in row.split("<td>")[1:]]
    pb_cell = cells[3]                    # time, vs best, vs all-time best, …
    assert pb_cell.startswith("+11.040"), pb_cell      # 12 % slower than the later drive's lap
    assert "PB" not in pb_cell, "a lap that did not beat the PB is marked"


def test_a_lap_that_beats_the_pb_wears_the_mark(client, drives) -> None:
    base, older, newer = drives
    page = _page(client, newer)          # this drive holds the PB
    row = page.split("<a href='?lap=1'>1</a>", 1)[1].split("</tr>", 1)[0]
    assert "pbmark" in row and "+0.000" in row, row[:200]


# --------------------------------------------------------------------- (2) the line, and the date link
def test_the_pb_line_under_the_title_links_the_date_to_that_lap(client, drives) -> None:
    base, older, newer = drives
    page = _page(client, older)
    assert "<b>★★ all-time best</b> 1:32.000" in page, "the PB line is missing or wrong"
    assert f'href="/session/{newer.name}?lap=1&amp;tab=report"' in page, \
        "the date does not open the PB lap"
    assert "1 Dec 12:00" in page, "the date is not the PB's own"


# ------------------------------------------------------------------- (3) the corner comparison switch
def test_the_ranked_corners_can_be_measured_against_the_pb(client, drives) -> None:
    base, older, newer = drives
    drive = _page(client, older, vs="drive")
    against = _page(client, older, vs="pb")
    assert "measured against: <b>★ this drive</b>" in drive
    assert "<a href='?vs=pb'>★★ all-time best</a>" in drive
    assert "measured against: <b>★★ all-time best</b>" in against
    assert "<a href='?vs=drive'>★ this drive</a>" in against
    assert drive.split("<ol class=\"top\">", 1)[1] != against.split("<ol class=\"top\">", 1)[1], \
        "the two comparators printed the same corners"


# ------------------------------------------------------------------------------- (4) the ideal lap
def test_the_ideal_lap_is_under_the_corners_and_says_it_is_estimated(client, drives) -> None:
    base, older, newer = drives
    page = _page(client, older)
    assert "<p class='ideal muted'>your ideal lap is " in page
    assert "estimated" in page and "not a lap you drove" in page


# ------------------------------------------------------------- (5) the PB as a tickable lap on Graphs
def test_the_pb_is_a_tick_box_on_graphs_and_lines_and_drawn_when_ticked(client, drives) -> None:
    base, older, newer = drives
    graphs = client.get(f"/session/{older.name}?tab=graphs").text
    assert "<label class='lapbox pbbox'>" in graphs
    assert "PB 1:32.000" in graphs, "the tick box does not name the PB"
    assert "legenditem pblegend" not in graphs, "the PB is drawn without being ticked"
    ticked = client.get(f"/session/{older.name}?tab=graphs&withpb=1").text
    assert "legenditem pblegend" in ticked, "the ticked PB is not in the legend"
    lines = client.get(f"/session/{older.name}?tab=lines&withpb=1").text
    assert "legenditem pblegend" in lines


# ----------------------------------------------------------------------------------- (6) History
def test_history_has_one_compact_card_per_track_and_car_with_each_drives_gap(client, drives) -> None:
    base, older, newer = drives
    page = client.get("/history").text
    assert "<h3>All-time bests</h3>" in page
    body = page.split("<div class='pbcards'>", 1)[1].split("</table>", 1)[0]
    assert body.count("<tr><td>") == 1, "the card is not one row per track and car"
    assert f'href="/session/{newer.name}?lap=1&amp;tab=report"' in body, "the card does not open the lap"
    # the later drive's best carries its gap to the PB as it stood then; the earlier one has none
    assert "best 1:32.000" in page
    assert "-11.040 s vs the PB then" in page, "the later drive's gap to the PB is missing"
    assert page.count("vs the PB then") == 1, "a gap was printed for a drive with nothing before it"


# ------------------------------------------------------------------------- (7) the conditions switch
def test_the_conditions_switch_and_the_unknown_wildcard(client, drives) -> None:
    base, older, newer = drives
    page = _page(client, older)
    assert "<a href='?pbc=any'" in page and "compare all conditions" in page
    other = _page(client, older, pbc="any")
    assert "<a href='?pbc=same'" in other and "same conditions only" in other
    # a SimHub drive (conditions unknown) is not cut off from the PB, and the page says why
    _retime(newer, conditions={"label": "unknown"})
    from laps import pb as pb_mod
    pb_mod.forget()
    page = _page(client, older)
    assert "conditions unknown" in page, "a PB with no weather was not labelled"
