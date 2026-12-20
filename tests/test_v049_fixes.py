"""What 0.4.9 puts right: holes in a lap's positions, a picture asked for once, and two page faults."""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone

import pytest

from analysis import charts
from core import progress_chart, satellite, serve, serve_tabs


# ------------------------------------------------------------------------- a hole is not the map's origin
def _line(count: int = 11, hole: tuple[int, ...] = ()):
    """A straight line 1 km from the map's origin, running along x, with no position at `hole`."""
    grid = [10.0 * index for index in range(count)]
    xs = [None if index in hole else 1000.0 + grid[index] for index in range(count)]
    zs = [None if index in hole else 1000.0 for index in range(count)]
    return grid, xs, zs


def test_the_direction_beside_a_hole_is_the_road_s() -> None:
    _grid, xs, zs = _line(hole=(5, 6))
    assert charts._headings(xs, zs) == pytest.approx([0.0] * 11)
    assert charts._headings([None] * 4, [None] * 4) == [0.0] * 4
    assert charts._headings([0.0, 0.0, 0.0], [0.0, 5.0, 10.0]) == pytest.approx([math.pi / 2] * 3)


def test_an_offset_is_measured_or_there_is_none() -> None:
    grid, xs, zs = _line(hole=(5,))
    heading = charts._headings(xs, zs)

    def offset(distance: float, side: float = 2.0):
        return charts._lateral(xs, zs, grid, heading, distance, 1000.0 + distance, 1000.0 + side)

    assert offset(25.0) == pytest.approx(2.0) and offset(40.0) == pytest.approx(2.0)
    assert offset(45.0) is None and offset(50.0) is None and offset(55.0) is None
    assert offset(60.0) == pytest.approx(2.0), "the point after the hole has a position of its own"
    assert offset(105.0) == pytest.approx(2.0), "a few metres past the last point is still its road"
    assert offset(400.0) is None, "the last point is not the road 300 m further on"


# --------------------------------------------------------------------------- the picture is asked for once
TRACK = ("AMS2", "Nurburgring_2020", "Nordschleife_2025_24hr")


def _png(width: int = 80, height: int = 80) -> bytes:
    return (b"\x89PNG\r\n\x1a\n" + (13).to_bytes(4, "big") + b"IHDR" + width.to_bytes(4, "big")
            + height.to_bytes(4, "big") + b"\x08\x02\x00\x00\x00" + b"\x00" * 4
            + (0).to_bytes(4, "big") + b"IEND\xaeB`\x82")


@pytest.fixture()
def downloaded(tmp_path, monkeypatch):
    from core import state

    monkeypatch.setattr(state, "state_root", lambda *a, **k: tmp_path)
    asked: list[str] = []
    monkeypatch.setattr(satellite, "_lap_line", lambda *a, **k: (2, [0.0], [0.0], [0.0]))
    monkeypatch.setattr(satellite, "fit_map", lambda *a, **k: {
        "image": {"width": 80, "height": 80}, "fit": {"sentence": "fits", "residual_m": {}},
        "bbox": {"minx": 0, "miny": 0, "maxx": 1, "maxy": 1}, "pixel_to_game": [1, 0, 0, 0, 1, 0]})
    monkeypatch.setattr(satellite, "_request_bytes", lambda url, **k: asked.append(url) or _png())
    satellite.download(*TRACK, tmp_path, now=datetime(2026, 12, 20, tzinfo=timezone.utc))
    assert len(asked) == 1
    return tmp_path, asked


def test_a_picture_taken_off_the_map_comes_back_without_a_download(downloaded) -> None:
    folder, asked = downloaded
    assert satellite.remove_picture(*TRACK) is True
    state = satellite.picture_state(*TRACK)
    assert state["present"] is False and state["kept"] is True
    assert "Put the aerial picture back" in satellite.panel_html("a-drive", state)
    back = satellite.download(*TRACK, folder)
    assert back["was_kept"] is True and len(asked) == 1, "the service was asked a second time"
    again = satellite.picture_state(*TRACK)
    assert again["present"] and not again["kept"] and "was_kept" not in again["meta"]


def test_a_picture_of_one_s_own_does_not_cost_the_downloaded_one(downloaded) -> None:
    folder, asked = downloaded
    satellite.store_upload(*TRACK, _png(100, 100))
    assert satellite.picture_state(*TRACK)["meta"]["kind"] == "driver"
    assert satellite.remove_picture(*TRACK) is True, "the driver's own picture goes"
    satellite.download(*TRACK, folder)
    assert len(asked) == 1 and satellite.picture_state(*TRACK)["meta"]["kind"] == "wms"


def test_a_kept_picture_that_is_damaged_is_downloaded_again(downloaded) -> None:
    folder, asked = downloaded
    satellite.remove_picture(*TRACK)
    kept = satellite.kept_directory(satellite.track_key(*TRACK))
    (kept / "picture.png").write_bytes(b"cut")
    assert satellite.picture_state(*TRACK)["kept"] is False
    satellite.download(*TRACK, folder)
    assert len(asked) == 2


def test_the_browser_may_keep_the_picture_it_names(downloaded, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    meta = satellite.picture_state(*TRACK)["meta"]
    mark = satellite.fingerprint(meta)
    assert len(mark) == 16 and satellite.payload("a-drive", satellite.picture_state(*TRACK))["url"].endswith(
        f"/map-picture/image?v={mark}")
    monkeypatch.setattr(serve, "_session_folder", lambda session_id: downloaded[0])
    monkeypatch.setattr(serve, "_session_track", lambda folder: TRACK)
    client = TestClient(serve.app, base_url="http://127.0.0.1:8765")
    named = client.get(f"/session/a-drive/map-picture/image?v={mark}")
    assert named.status_code == 200 and "immutable" in named.headers["cache-control"]
    for address in ("/session/a-drive/map-picture/image", "/session/a-drive/map-picture/image?v=old"):
        assert client.get(address).headers["cache-control"] == "no-store"


# ------------------------------------------------------------------------------------------ the two pages
def test_the_notes_under_the_progress_chart_are_folded() -> None:
    names = ["2026-12-01_1000_a", "2026-12-02_1000_a"]
    data = {"available": True, "x": {"values": names},
            "series": [{"label": "best lap", "values": [100.0, 99.0]}],
            "marks": [{"session": name, "date_utc": f"2026-12-0{n}T10:00:00Z", "best_s": 100.0}
                      for n, name in enumerate(names, 1)],
            "notes": ["one and two are one drive recorded by two sources", "another note"]}
    page = progress_chart.panel(data)
    folded = re.search(r"<details class='progressnotes'>(.*?)</details>", page, re.S)
    assert folded and "how the drives were counted (2)" in folded.group(1)
    assert "recorded by two sources" in folded.group(1)
    assert "recorded by two sources" not in page.replace(folded.group(0), "")


def test_the_track_sheet_link_fits_a_phone() -> None:
    bar = serve_tabs.tabs_bar("lines", "a-drive", None, [])
    assert "class='sheetlink'" in bar and "margin-left:auto" not in bar, "the place is the style sheet's"
    page = serve._page("<p>x</p>", "")
    phone = page[page.index("@media (max-width: 600px) { nav.tabs"):][:400]
    assert "flex-wrap: wrap" in phone and "flex: 1 0 100%" in phone


def test_a_plain_link_can_be_read_on_the_dark_page() -> None:
    page = serve._page("<p>x</p>", "")
    assert ":where(html.theme-dark) a { color: var(--sel); }" in page
    assert ":where(html.theme-dark) a:visited { color: #b7a4f5; }" in page


def test_the_picture_is_dimmed_onto_a_dark_ground_in_every_colour_mode() -> None:
    script = serve_tabs._lines_script()
    drawn = script[script.index("function drawPicture"):script.index("function drawAttribution")]
    assert drawn.index("ground.setAttribute('fill', '#101114')") < drawn.index("appendChild(image)")
    casing = script[script.index("createElementNS('http://www.w3.org/2000/svg', 'path');\n      casing"):][:400]
    assert "'stroke', '#ffffff'" in casing and "css('--bg'" not in casing
