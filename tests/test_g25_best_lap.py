"""G25 — the ★ sits on a valid timed lap, never on an out-lap of the pits.

FIX-LIST-6 G25 (rig check 2026-12-01, "Small"): while the Nordschleife was still being recorded,
the SimHub Report showed lap 1 — an invalid out-lap from the pits, 482.016 s — with the ★
best-lap mark, **because it was the only lap**. The ★ answers "this is the lap to chase", and an
out-lap is not that lap.

Two questions, one rule, and they are not the same question:

* `report["reference_lap"]` — what every other lap is *measured against*. On a session whose only
  lap is the out-lap it is that out-lap, and that is right: the charts, the corner losses and the
  gap column need something to compare with, and an empty page teaches nothing.
* `report["best_lap"]` — the lap allowed to wear the ★ (`analysis.report.best_lap_number`). Only a
  lap the reader calls `timed` **and** valid is one. Until such a lap exists the mark is empty; the
  moment one arrives it lands on it, because `reference_lap` already prefers a valid timed lap.

The session is built by this file (`_recording`) rather than borrowed from a drive, so the rule is
measured on every machine that runs the suite: lap 1 begins 40 % of the way round, which is what
`laps/classify.py` calls the out-lap of the pits (`is_first and start_dist > out_lap_start_m`), and
`session.json` still claims it `timed, valid` — the shape of the rig's SimHub folder, where the
recording's own claim and the reader's answer disagree (C3).

Then the four places the mark reaches the driver: the Report table, the tick boxes, the
Graphs/Lines legend (`DATA.best` / `LINES.best`, which the page's script draws from) and the
Session tab's lap strip.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from analysis.report import best_lap_number, build_report
from core.contract import CANONICAL_COLUMNS, Frame, SessionMeta
from core.serve import _report_body
from ingest.recorder import Recorder
from ingest.synthetic import SyntheticTrack, simulate


def _recording(base: Path, *, laps: int = 1, cut: float = 0.40) -> Path:
    """A session whose lap 1 starts `cut` of the way round — the out-lap, then its flying laps.

    The same writer `write_session` uses, with the opening rows of lap 1 removed: that is the
    `short_out` fixture's own rule (`ingest.synthetic.FIXTURES`, `start_mid_lap`) applied to a
    smaller ring, so it costs half a second instead of writing all eight fixtures.
    """
    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 11, corners=12, corner_radius_m=20.0)
    rows = simulate(track, laps=laps, hz=30.0)
    rows = [row for row in rows
            if not (row["lap"] == 1 and row["lap_dist_m"] < cut * track.length_m)]
    meta = SessionMeta(track=track.name, layout=track.layout, car="F-HIT G1", car_class="F-HIT",
                       date_utc="2026-01-01T00:00:00Z", game="AMS2", source="synthetic",
                       sample_hz=30.0, track_length_m=track.length_m)
    channels = {"game": "AMS2", "source": "synthetic", "sample_hz": 30.0,
                "distance_source": "synthetic",
                "channels": {name: True for name in CANONICAL_COLUMNS[1:]},
                "steering_sign_applied": 1}
    recorder = Recorder(base / "sessions", meta, channels)
    for row in rows:
        recorder.add(Frame(t_s=row["t_s"],
                           values={key: value for key, value in row.items() if key not in ("t_s", "lap")},
                           lap=row["lap"]))
    return recorder.close().root


@pytest.fixture(scope="module")
def out_lap_only(tmp_path_factory) -> Path:
    """The rig's case: one lap, and it is the way out of the pits."""
    return _recording(tmp_path_factory.mktemp("g25a"))


@pytest.fixture(scope="module")
def out_lap_then_a_lap(tmp_path_factory) -> Path:
    """The case one lap later: the same out-lap, then a flying lap."""
    return _recording(tmp_path_factory.mktemp("g25b"), laps=2)


def _client_for(folder: Path, monkeypatch):
    from fastapi.testclient import TestClient

    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", folder.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    return TestClient(serve.app)


def _page(client, folder: Path, tab: str) -> str:
    response = client.get(f"/session/{folder.name}?tab={tab}")
    assert response.status_code == 200, f"{tab} -> {response.status_code}"
    return response.text


def _payload(page: str, name: str) -> dict:
    match = re.search(r"const " + name + r" = (\{.*?\});", page, re.S)
    assert match, f"the page carries no {name} payload"
    return json.loads(match.group(1))


def _report_rows(report: dict) -> dict[int, str]:
    """The Report's table rows by lap number — the markup, so the ★ is where it is read."""
    body = _report_body(report, None)
    rows = {}
    for row in re.findall(r"<tr[^>]*>.*?</tr>", body, re.S):
        numbers = re.findall(r"<td>(?:<a href='\?lap=(\d+)'>)?(\d+)", row)
        if numbers:
            rows[int(numbers[0][0] or numbers[0][1])] = row
    return rows


def _chip(page: str, number: int) -> str:
    """One lap's tick box, as the page ships it (`<label class='lapbox…'>…</label>`)."""
    for chip in re.findall(r"<label class='lapbox[^']*'>.*?</label>", page, re.S):
        if re.search(r"name='laps' value='%d'" % number, chip):
            return chip
    return ""


def _bare_star(page: str) -> str:
    """The Report as it reads: G21 item 4 put the ★ in the glint's element, and nothing else.

    The star is the same character in the same place, wrapped in the span the shared stylesheet
    animates once (`<span class="glint">★</span>`); the two assertions below are about *which lap*
    wears it, so the markup is normalised back to the bare ★ before they read the page.
    """
    return page.replace('<span class="glint">★</span>', "★")


def _strip_stars(page: str) -> dict[int, bool]:
    """The Session tab's lap strip only — the sector grid below it uses the same `lapno` span.

    G21 put the star in the shared `.glint` span (`… <span class='glint'>★</span>`), so the
    star is read from inside the row's `lapno` cell rather than as the two characters that followed
    the number; the number, the space and the star the driver reads are unchanged.
    """
    return {int(number): "★" in rest for number, rest in re.findall(
        r"<a class='laprow[^']*' href='[^']*' title='[^']*'><span class='lapno'>(\d+)(.*?)</span>",
        page, re.S)}


# ------------------------------------------------------------------ 1. the rule itself, as a rule
@pytest.mark.parametrize("row, expected", [
    ({"type": "timed", "valid": True}, 3),        # a flying lap the game did not invalidate
    ({"type": "timed", "valid": False}, None),    # a lap the game invalidated
    ({"type": "out", "valid": True}, None),       # the way out of the pits — the rig's lap 1
    ({"type": "in", "valid": True}, None),        # the way in
])
def test_the_star_is_given_to_a_valid_timed_lap_and_to_nothing_else(row, expected) -> None:
    report = {"reference_lap": 3, "laps": [dict(row, number=3)]}
    assert best_lap_number(report) == expected


def test_no_reference_means_no_star() -> None:
    assert best_lap_number({"reference_lap": None, "laps": [{"number": 1, "type": "timed",
                                                             "valid": True}]}) is None
    # a reference the report has no row for (a bare report) cannot be shown to be a lap time
    assert best_lap_number({"reference_lap": 2, "laps": []}) is None


# ------------------------------------------------- 2. the rig's session: an out-lap and no other
def test_the_out_lap_is_the_reference_but_carries_no_star(out_lap_only: Path) -> None:
    report = build_report(out_lap_only)
    lap = report["laps"][0]
    assert lap["number"] == 1 and lap["type"] == "out", lap
    # the page still has something to compare against — the out-lap is all this session has, and
    # an empty Report tab would be a worse answer than a ★-less one
    assert report["reference_lap"] == 1
    assert report["best_lap"] is None, "an out-lap of the pits is not the lap to chase"
    assert "★" not in _report_rows(report)[1], _report_rows(report)[1]


def test_the_session_page_marks_nothing_on_the_out_lap(out_lap_only: Path, monkeypatch) -> None:
    """Report, Graphs, Lines, Session: no ★ next to lap 1 in any of them."""
    client = _client_for(out_lap_only, monkeypatch)
    report_page = _bare_star(_page(client, out_lap_only, "report"))
    assert not re.search(r"<a href='\?lap=1'>1</a> ★", report_page), "the Report's row carries a ★"
    assert "1 ★" not in report_page

    for tab, payload in (("graphs", "DATA"), ("lines", "LINES")):
        page = _page(client, out_lap_only, tab)
        assert _payload(page, payload)["best"] is None, f"{tab}: the legend has a lap to mark"
        # the legend is drawn by the server (`lap_legend`), the star in it by the payload above
        assert "lap 1 ★" not in page, f"{tab}: the legend stars the out-lap"
        assert "★" not in _chip(page, 1), f"{tab}: the tick box stars the out-lap"

    assert _strip_stars(_page(client, out_lap_only, "session")) == {1: False}


# ------------------------------------------- 3. the moment a valid timed lap arrives, the ★ lands
def test_the_star_lands_on_the_first_valid_timed_lap(out_lap_then_a_lap: Path) -> None:
    report = build_report(out_lap_then_a_lap)
    assert [(lap["number"], lap["type"]) for lap in report["laps"]] == [(1, "out"), (2, "timed")]
    assert report["reference_lap"] == 2 and report["best_lap"] == 2
    rows = _report_rows(report)
    assert "★" in rows[2] and "★" not in rows[1]


def test_every_tab_lands_the_star_on_the_timed_lap(out_lap_then_a_lap: Path, monkeypatch) -> None:
    client = _client_for(out_lap_then_a_lap, monkeypatch)
    report_page = _bare_star(_page(client, out_lap_then_a_lap, "report"))
    assert re.search(r"<a href='\?lap=2'>2</a> ★", report_page), "the Report's row lost its ★"
    assert not re.search(r"<a href='\?lap=1'>1</a> ★", report_page)

    for tab, payload in (("graphs", "DATA"), ("lines", "LINES")):
        page = _page(client, out_lap_then_a_lap, tab)
        assert _payload(page, payload)["best"] == 2, f"{tab}: the legend marks the wrong lap"
        assert "★" in _chip(page, 2), f"{tab}: the timed lap lost its ★"
        assert "★" not in _chip(page, 1), f"{tab}: the out-lap kept a ★"

    assert _strip_stars(_page(client, out_lap_then_a_lap, "session")) == {2: True, 1: False}


def test_the_session_strip_still_links_the_reference(out_lap_only: Path, monkeypatch) -> None:
    """Taking the ★ off the out-lap must not take the comparison away with it: the strip's rows
    still open `?laps=<reference>,<lap>`, so the driver can compare the out-lap with itself."""
    client = _client_for(out_lap_only, monkeypatch)
    page = _page(client, out_lap_only, "session")
    assert "?laps=1,1" in page or "?laps=1," in page, "the strip lost its comparison link"
