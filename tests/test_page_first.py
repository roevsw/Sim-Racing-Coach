"""Design §3 D — the page first, the ideal line after it (2026-12-03).

The rig measured the click the driver complains about, on the Nordschleife 16:03-2 drive:

    Lines, again            0.3–0.4 s
    Lines with the ideal    **2.9–3.0 s**   (7.6 s as delivered)

and the difference is one function: `core.ideal_overlay.build_line`, which splices the ideal lap's
line out of the traces of every lap its sectors were measured on — sixteen laps on that drive, against
a trace cache that held eight. Nothing in that work is needed to draw the page the driver clicked: the
tick boxes, the legend, the corner buttons, the map and the script that draws the ticked laps are all
decided before it.

So the page is served in **two parts**: the shell, and then the ideal. This module pins the three
things that must be true of that split:

* **the page is the page.** The two parts joined are the bytes `core.serve.session_page()` returns, and
  the entry the browser adds is the very object `build_line` built — same time, same points, same
  joins. A split that changed the picture would be a new page, not a faster one.
* **the click does not wait for the line.** With `build_line` made to take 1 s (a sleep in place of the
  sixteen trace reads), the first part still arrives in a fraction of that, and the second carries the
  line. The delay is the fixture's, so the assertion does not depend on how fast this machine is.
* **the ideal is named before it is drawn.** Its legend row and its tick box are built from the ideal
  lap's own answer (label, clock, colour, key), so the legend is complete and does not move when the
  line arrives.

The real drives are the rig's own, found the one way this project finds a drive (`tests/real_drives.py`).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from real_drives import drive, needs

from core import ideal_overlay as overlay
from core import serve
from ingest.synthetic import simulate
from test_g44_ideal_line import CORNER, RING, _clear, _client, _conditions, _page, _write


def _two_drives(tmp_path) -> tuple[Path, Path, Path]:
    """Two native drives of one car and track whose best sectors cross — the G44 fixture, smallest."""
    base = tmp_path / "sessions"
    base.mkdir()
    corner = _write(base, simulate(RING, laps=2, hz=20.0, **CORNER),
                    date_utc="2026-12-01T10:00:00Z")
    straight = _write(base, simulate(RING, laps=2, hz=20.0,
                                     v_max_kmh=300.0, brake_g=0.35, accel_g=0.55, lat_g=1.45),
                      date_utc="2026-12-01T12:00:00Z")
    _conditions(corner, label="dry", temp_band="cold")
    _conditions(straight, label="dry", temp_band="cold")
    _clear()
    return base, corner, straight


def _stream(client, url: str) -> tuple[list[str], float, float]:
    """The page as the browser receives it: its chunks, the time to the first one, and the total."""
    chunks: list[str] = []
    started = time.perf_counter()
    first = None
    with client.stream("GET", url) as response:
        assert response.status_code == 200
        for chunk in response.iter_text():
            if first is None:
                first = time.perf_counter() - started
            chunks.append(chunk)
    return chunks, (first if first is not None else 0.0), time.perf_counter() - started


def _pushed(page: str) -> dict:
    """The entry the page's second part pushes into `LINES.laps` (no entry: an empty dict)."""
    marker = "LINES.laps.push("
    index = page.find(marker)
    if index < 0:
        return {}
    value, _end = json.JSONDecoder().raw_decode(page[index + len(marker):])
    return value


# --------------------------------------------------------------------------------- the two parts
def test_the_lines_page_arrives_in_two_parts_and_the_second_asks_for_the_ideal(tmp_path, monkeypatch):
    """The shell carries the page; the second part asks for the line.

    **v0.3.30 changed what the second part is** (rig 2026-12-07, item 4). Until then the page's own
    request built the splice and the second chunk carried it — 23.2 s and 35.9 s on the rig with the
    page blank meanwhile. Now the page goes out with the laps and the row saying `building the
    ideal…`, and the second part is the **fetch**; the line is one more request
    (`GET /session/<id>/ideal`). So the two parts no longer add up to the payload with the line: they
    add up to the page, and the line is the answer the browser asks for.
    """
    base, corner, _straight = _two_drives(tmp_path)
    client = _client(monkeypatch, base)
    url = f"/session/{corner.name}?tab=lines&withideal=1"
    chunks, first, total = _stream(client, url)
    assert len(chunks) == 2, f"the page came in {len(chunks)} parts"
    shell, tail = chunks
    # the shell is the page: the payload, the legend row, the tick box, the map's own script
    assert "const LINES = " in shell and "id='lineview'" in shell
    assert "ideallegend" in shell, "the legend waits for the line"
    assert "name='withideal' value='1' checked" in shell
    assert "LINES.laps.push(" not in shell, "the shell already carries the line"
    assert '"ideal":true' not in shell
    assert "building the ideal" in shell, "the row does not say what it is waiting for"
    # the second part is the request for the line, and nothing else
    assert "fetch(url" in tail and f"/session/{corner.name}/ideal" in tail, tail[:300]
    assert "LINES.laps.push(" not in "".join(chunks), "the line still arrives with the page"
    # ... and the answer to that request is the line the page draws
    fragment = client.get(f"/session/{corner.name}/ideal?tab=lines&withideal=1").text
    assert "LINES.laps.push(" in fragment and "render()" in fragment
    entry = _pushed(fragment)
    assert entry and entry.get("ideal") is True
    assert entry.get("x_m") and entry.get("distance_m")
    # the two parts joined are the page `session_page()` answers, byte for byte
    assert "".join(chunks) == serve.session_page(corner.name, tab="lines", withideal=1)


def test_the_click_does_not_wait_for_the_ideal_line(tmp_path, monkeypatch):
    """`build_line` made slow: the page still arrives first, and the line arrives after it."""
    base, corner, _straight = _two_drives(tmp_path)
    client = _client(monkeypatch, base)
    # one plain page first, so what is timed is the wait for the *line* and not the first page's own
    # cold work (the report and the sector grid are the same in both versions)
    assert client.get(f"/session/{corner.name}?tab=lines").status_code == 200

    real = overlay.with_ideal_line

    def slow(*args, **kwargs):
        time.sleep(1.0)
        return real(*args, **kwargs)

    monkeypatch.setattr(overlay, "with_ideal_line", slow)
    url = f"/session/{corner.name}?tab=lines&withideal=1"
    chunks, first, total = _stream(client, url)
    assert len(chunks) == 2
    # the splice costs 1 s on purpose. Since v0.3.30 the page does not run it at all — the whole
    # page (both chunks) must come back without the second, and the **address** must pay it
    assert total < 0.5, f"the page took {total:.2f} s — it waited for the line"
    assert "LINES.laps.push(" not in "".join(chunks)
    started = time.perf_counter()
    fragment = client.get(f"/session/{corner.name}/ideal?tab=lines&withideal=1").text
    waited = time.perf_counter() - started
    assert waited > 0.9, f"the ideal's own address took {waited:.2f} s, not the 1 s it was given"
    assert "LINES.laps.push(" in fragment


def test_the_line_the_browser_gets_is_the_line_the_server_built(tmp_path, monkeypatch):
    """One answer: the pushed entry is `build_line`'s own, point for point."""
    base, corner, _straight = _two_drives(tmp_path)
    client = _client(monkeypatch, base)
    page = _page(client, corner.name, "tab=lines&withideal=1")
    pushed = _pushed(page)
    assert pushed
    ideal = overlay.ideal_lap(corner)
    assert ideal is not None
    drawn = overlay.build_line(ideal, corner, folders=overlay.report_folders())
    assert drawn.entry is not None
    entry = drawn.entry
    assert pushed["time_s"] == entry["time_s"]
    assert pushed["key"] == entry["key"]
    assert pushed["distance_m"] == entry["distance_m"]
    assert pushed["x_m"] == entry["x_m"] and pushed["z_m"] == entry["z_m"]
    assert len(pushed["sectors"]) == len(entry["sectors"])
    assert len(pushed["joins"]) == len(entry["joins"])


def test_the_legend_names_the_ideal_before_the_line_arrives(tmp_path, monkeypatch):
    """The row is the ideal's own label, clock, colour and key — no lap is read to make it."""
    base, corner, _straight = _two_drives(tmp_path)
    client = _client(monkeypatch, base)
    url = f"/session/{corner.name}?tab=lines&withideal=1"
    shell, tail = _stream(client, url)[0]
    ideal = overlay.ideal_lap(corner)
    assert ideal is not None
    label = overlay.ideal_label(ideal)
    assert f"<span class='legenditem ideallegend'" in shell
    assert label in shell
    assert tail.count("ideallegend") == 0, "the line brought a second legend row with it"


def test_the_sentences_the_line_makes_arrive_with_it(tmp_path, monkeypatch):
    """A drive whose ideal has joins says so in the second part, never in the page's own words."""
    base, corner, _straight = _two_drives(tmp_path)
    client = _client(monkeypatch, base)
    url = f"/session/{corner.name}?tab=lines&withideal=1"
    shell, tail = _stream(client, url)[0]
    if "idealjoin" in tail:
        assert "idealjoin" not in shell
        assert "sectors come from different laps" in tail


def test_a_drive_with_no_line_to_draw_has_no_second_part(tmp_path, monkeypatch):
    """A SimHub-only drive: the sentence is in the page and there is nothing to draw afterwards."""
    base = tmp_path / "sessions"
    base.mkdir()
    simhub = _write(base, simulate(RING, laps=2, hz=20.0, **CORNER), source="simhub",
                    date_utc="2026-12-01T09:00:00Z", no_positions=True)
    _conditions(simhub, label="dry", temp_band="cold")
    _clear()
    client = _client(monkeypatch, base)
    chunks, _first, _total = _stream(client, f"/session/{simhub.name}?tab=lines&withideal=1")
    assert len(chunks) == 2
    assert "LINES.laps.push(" not in chunks[1], "a line was drawn on a drive with no x/z"
    assert "No x/z positions in this session" in chunks[0]


# ------------------------------------------------------------------------------- on a real drive
NORDS = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")


@needs(NORDS, "the 2026-11-29 16:03-2 Nordschleife drive")
def test_the_real_nordschleife_page_is_one_page_and_one_line(tmp_path):
    """The rig's own drive, where the line is worth 2.6 s: the page, then the line, then the page."""
    from fastapi.testclient import TestClient

    previous = serve.SESSIONS_DIR
    serve.SESSIONS_DIR = NORDS.parent
    serve._REPORT_CACHE.clear()
    try:
        client = TestClient(serve.app)
        url = f"/session/{NORDS.name}?tab=lines&withideal=1"
        chunks, first, total = _stream(client, url)
        assert len(chunks) == 2
        assert "const LINES = " in chunks[0] and "LINES.laps.push(" not in chunks[0]
        # v0.3.30: the line is the answer to the second part's fetch, not the second part
        assert "fetch(url" in chunks[1]
        entry = _pushed(client.get(f"/session/{NORDS.name}/ideal?tab=lines&withideal=1").text)
        assert entry.get("ideal") is True and len(entry["distance_m"]) > 100
        assert first <= total
        # the same bytes the single-string call gives (the page is not a second page)
        assert "".join(chunks) == serve.session_page(NORDS.name, tab="lines", withideal=1)
    finally:
        serve.SESSIONS_DIR = previous
        serve._REPORT_CACHE.clear()
