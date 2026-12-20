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


def test_a_page_that_is_out_of_date_removes_nothing(downloaded) -> None:
    """One window still shows the aerial picture; the other has loaded the driver's own since."""
    folder, asked = downloaded
    seen = satellite.fingerprint(satellite.picture_state(*TRACK)["meta"])
    satellite.store_upload(*TRACK, _png(100, 100))
    with pytest.raises(satellite.PictureError, match="another window"):
        satellite.remove_picture(*TRACK, seen=seen)
    assert satellite.download(*TRACK, folder)["was_present"], "both stay side by side"
    state = satellite.picture_state(*TRACK)
    assert state["present"] and state["meta"]["kind"] == "driver" and len(asked) == 1


def test_two_windows_taking_it_off_at_once_lose_nothing(downloaded) -> None:
    import threading

    folder, asked = downloaded
    for _round in range(12):
        said: list[object] = []

        def take_off() -> None:
            try:
                said.append(satellite.remove_picture(*TRACK))
            except Exception as exc:
                said.append(exc)

        both = [threading.Thread(target=take_off) for _ in range(2)]
        for thread in both:
            thread.start()
        for thread in both:
            thread.join()
        assert True in said, said
        assert satellite.picture_state(*TRACK)["kept"] is True, said
        satellite.download(*TRACK, folder)
    assert len(asked) == 1


def test_a_record_held_by_another_program_is_not_thrown_away(downloaded, monkeypatch) -> None:
    from pathlib import Path

    real = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self: (_ for _ in ()).throw(PermissionError(13, "held"))
                        if self.name == "meta.json" else real(self))
    with pytest.raises(OSError):
        satellite.remove_picture(*TRACK)
    monkeypatch.undo()
    from core import state

    monkeypatch.setattr(state, "state_root", lambda *a, **k: downloaded[0])
    assert satellite.picture_state(*TRACK)["present"] is True


def test_a_kept_picture_of_another_source_is_not_called_kept(downloaded, monkeypatch) -> None:
    from dataclasses import replace

    satellite.remove_picture(*TRACK)
    monkeypatch.setattr(satellite, "source_for",
                        lambda *a, **k: replace(satellite.RLP_DOP20, layer="another"))
    assert satellite.picture_state(*TRACK)["kept"] is False


def test_pressing_put_back_in_both_windows_asks_for_nothing(downloaded) -> None:
    folder, asked = downloaded
    satellite.remove_picture(*TRACK)
    first, second = satellite.download(*TRACK, folder), satellite.download(*TRACK, folder)
    assert first["was_kept"] and second["was_present"] and len(asked) == 1


def test_what_is_left_of_a_broken_picture_can_be_cleared_away(downloaded) -> None:
    folder, asked = downloaded
    satellite.store_upload(*TRACK, _png(100, 100))
    key = satellite.track_key(*TRACK)
    (satellite.picture_directory(key) / "picture.png").unlink()
    state = satellite.picture_state(*TRACK)
    assert state["present"] is False and "missing" in state["problem"]
    page = satellite.Path(satellite.__file__).read_text(encoding="utf-8")
    assert "Remove what is left" in page
    assert satellite.remove_picture(*TRACK) is True
    satellite.download(*TRACK, folder)
    assert satellite.picture_state(*TRACK)["meta"]["kind"] == "wms" and len(asked) == 1


def test_a_picture_held_by_another_program_stays_where_it_is(downloaded, monkeypatch) -> None:
    from pathlib import Path

    real = Path.open

    def held(self, *args, **kwargs):
        if self.name == "picture.png" and "kept" not in self.parts:
            raise PermissionError(13, "held")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", held)
    with pytest.raises(OSError):
        satellite.remove_picture(*TRACK)
    assert "held by another program" in satellite.picture_state(*TRACK)["problem"]
    monkeypatch.setattr(Path, "open", real)
    assert satellite.picture_state(*TRACK)["present"] is True


def test_a_damaged_size_is_a_sentence_and_goes(downloaded) -> None:
    key = satellite.track_key(*TRACK)
    meta, _problem = satellite.read_meta(key, "aerial")
    meta["image"]["bytes"] = "many"
    satellite.write_meta(key, meta, "aerial")
    assert satellite.picture_state(*TRACK)["problem"]
    assert satellite.remove_picture(*TRACK) is True


def test_a_folder_that_cannot_be_locked_does_not_blame_another_window(downloaded, monkeypatch) -> None:
    from ingest import lock as folder_lock

    refused = folder_lock.Lock(folder=downloaded[0], path=downloaded[0] / "x", held=False,
                               note="cannot create session.lock")
    monkeypatch.setattr(folder_lock, "try_acquire", lambda *a, **k: refused)
    with pytest.raises(satellite.PictureError, match="cannot be written"):
        satellite.remove_picture(*TRACK)


def test_a_lock_that_could_not_be_written_is_not_held(tmp_path, monkeypatch) -> None:
    import os

    from ingest import lock as folder_lock

    real = os.ftruncate
    monkeypatch.setattr(os, "ftruncate", lambda *a: (_ for _ in ()).throw(OSError(28, "disk full")))
    with pytest.raises(OSError):
        folder_lock.try_acquire(tmp_path)
    monkeypatch.setattr(os, "ftruncate", real)
    again = folder_lock.try_acquire(tmp_path)
    assert again.held, "the failed claim still held the folder"
    again.release()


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
    assert ":where(html.theme-dark a) { color: var(--sel); }" in page
    assert ":where(html.theme-dark a:visited) { color: #b7a4f5; }" in page


def test_the_picture_is_dimmed_onto_a_dark_ground_in_every_colour_mode() -> None:
    script = serve_tabs._lines_script()
    drawn = script[script.index("function drawPicture"):script.index("function drawAttribution")]
    assert drawn.index("ground.setAttribute('fill', '#101114')") < drawn.index("pictures.appendChild(image)")
    # the picture's own shape and place: around it the map keeps the colour of the page
    assert "ground.setAttribute('width', String(picture.width))" in drawn
    assert "ground.setAttribute('transform', placed(picture.matrix))" in drawn and "'980'" not in drawn
    casing = script[script.index("createElementNS('http://www.w3.org/2000/svg', 'path');\n      casing"):][:400]
    assert "'stroke', '#ffffff'" in casing and "css('--bg'" not in casing


def test_a_drawing_lies_on_the_page_s_own_grey() -> None:
    page = serve._page("<p>x</p>", "")
    grey = page[page.index("html.theme-grey {"):][:400]
    assert "--bg: #f2f2f4;" in grey and "--plot: #f2f2f4;" in grey
    assert re.search(r"svg\.trackmap, svg\.grip \{[^}]*background: var\(--plot\)", page)
    assert page.count("--plot: ") == 3, "each of the three colour modes says what a drawing lies on"
