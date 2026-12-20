"""The real-world picture under the driven line (`core/satellite.py` and its routes).

What is pinned here, and why each one would catch a real fault:

* **the download is the driver's, and only the driver's**: rendering the Lines page or the picture
  page never reaches the network — the test replaces `urllib.request.urlopen` with one that fails
  the test if it is called — and the one GetMap address is built from the service's own layer,
  EPSG:25832 and the fitted bounding box. A failed request (no network, an HTTP error, a WMS
  `ServiceException`, a picture of the wrong size, a text page) is a sentence and saves nothing;
* **the cache is keyed on the track, under the state root**: one folder per game + track + layout
  under `<state root>/.cache/satellite/`, with the image bytes, the source, the licence, the
  attribution and the fit written beside them; the image route serves those very bytes, and a
  missing or damaged record is said, never drawn as a made-up map;
* **the licence**: the Nürburgring source is the Rheinland-Pfalz DOP20 service, `dl-de/by-2-0`,
  and the attribution the survey office's own Capabilities demand (`©GeoBasis-DE / LVermGeoRP
  (year), dl-de/by-2-0, http://www.lvermgeo.rlp.de [Daten bearbeitet]`) is recorded and drawn on
  the picture; a track with no listed source gets the driver's-own-picture sentence, not a button;
* **the fit**: the game's `x/z` plane is fitted to EPSG:25832 through the track's stored anchor
  (rotation, uniform scale, translation; the GP loop trimmed because the relation does not cover
  it) and the residual and the stored anchor residual are both stated; the matrix from picture
  pixels to game metres is a similarity and lands the driven line inside the picture;
* **the driver's own picture**: PNG or JPEG only, up to 25 MB; at least three marked places, not on
  one straight line, not a symmetric set that a mirror also explains; a mirrored picture is fitted
  mirrored; the fitted picture then appears in the Lines payload like a downloaded one; removing it
  puts the plain map back;
* **the controls**: the picture can be dimmed and switched off, the choice is remembered in the
  browser's storage, and the map keeps its plain drawing when it is off. The Lines page's own
  script is executed with `quickjs` against the same DOM stub the Lines-hover test uses, so a
  syntax error or a missing name fails here and not on the driver's screen;
* **what the pages say**: every sentence a failure prints, and the no-paths rule (`visible_text`)
  on the Lines page without a picture.

No network is used: the WMS answer is a PNG built in the test with the requested pixel size.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import struct
import urllib.error
import urllib.parse
import zlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ingest.synthetic import SyntheticTrack, write_session
from real_drives import drive, needs

from page_paths import assert_no_paths, visible_text

REAL = drive("2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
needs_real = needs(REAL, "the 12 Dec Nürburgring native recording")
NEEDS_REAL = pytest.mark.skipif(not (REAL / "session.json").is_file(),
                                reason="the 12 Dec Nürburgring native recording is not on this "
                                       "machine")


# ----------------------------------------------------------------------------------- fixtures
def _png(width: int, height: int) -> bytes:
    """A PNG header with the given size — enough for the dimension parser and the image route."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(b"")) \
        + chunk(b"IEND", b"")


def _jpeg(width: int, height: int) -> bytes:
    """A JPEG header that carries its size in a SOF0 segment."""
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof0 = b"\xff\xc0" + struct.pack(">HBHHB", 17, 8, height, width, 3) + b"\x01\x11\x00" * 3
    return b"\xff\xd8" + app0 + sof0 + b"\xff\xd9"


class _Answer:
    def __init__(self, body: bytes, status: int = 200):
        self.body = body
        self.status = status
        self.headers: dict[str, str] = {}

    def read(self, size: int = -1) -> bytes:
        return self.body if size is None or size < 0 else self.body[:size]

    def close(self) -> None:
        pass

    def __enter__(self) -> "_Answer":
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


def _wms_opener(calls: list[str] | None = None, *, fail: BaseException | None = None,
                body: bytes | None = None):
    """A stand-in for `urlopen`: records the address and answers a PNG of the asked size."""
    def opener(request, timeout=None):
        url = request.full_url if hasattr(request, "full_url") else str(request)
        if calls is not None:
            calls.append(url)
        if fail is not None:
            raise fail
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        width = int(query["WIDTH"][0])
        height = int(query["HEIGHT"][0])
        return _Answer(body if body is not None else _png(width, height))
    return opener


@pytest.fixture(autouse=True)
def clean_picture_store():
    """Every test starts and ends with no picture for the tracks these tests use."""
    from core import satellite

    keys = [satellite.track_key("AMS2", "Nurburgring_2020", "Nordschleife_2025_24hr"),
            satellite.track_key("AMS2", "Test Ring", "GP"),
            satellite.track_key("AMS2", "Nurburgring_2020", "Sprint")]
    for key in keys:
        shutil.rmtree(satellite.picture_directory(key), ignore_errors=True)
    yield
    for key in keys:
        shutil.rmtree(satellite.picture_directory(key), ignore_errors=True)


@pytest.fixture(scope="module")
def small(tmp_path_factory) -> Path:
    """A short synthetic ring with x/z, pedals and gears."""
    base = tmp_path_factory.mktemp("mappic-small")
    return write_session(base, SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=12,
                                              corner_radius_m=20.0),
                         laps=3, spin_lap=1, hz=30.0)


@pytest.fixture(scope="module")
def nurburgring_small(small) -> Path:
    """A short synthetic drive that carries the Nürburgring's names (so the download is offered)."""
    return write_session(small.parent, SyntheticTrack("Nurburgring_2020", "Nordschleife_2025_24hr",
                                                      4_300.0, 7, corners=6, corner_radius_m=20.0),
                         laps=2, hz=30.0)


@pytest.fixture()
def client(small, monkeypatch):
    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", small.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    return TestClient(serve.app)


@pytest.fixture()
def real_client(monkeypatch):
    """A test client whose sessions folder is the one the real Nürburgring drive sits in."""
    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", REAL.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    return TestClient(serve.app)


@pytest.fixture()
def no_network(monkeypatch):
    """Fail the test if anything tries to open a URL while a page is drawn."""
    def refuse(request, timeout=None):
        url = request.full_url if hasattr(request, "full_url") else str(request)
        raise AssertionError(f"a page render reached the network: {url}")
    monkeypatch.setattr("urllib.request.urlopen", refuse)


def _lines_payload(page: str) -> dict:
    match = re.search(r"const LINES = (\{.*?\});", page, re.S)
    assert match, "the Lines page carries no LINES payload"
    return json.loads(match.group(1))


# --------------------------------------------------------------------------- 1. the geometry
def test_utm_projection_matches_the_zone_geometry():
    """EPSG:25832 at the central meridian and steps around the Nürburgring, in metres."""
    from core import satellite

    east, north = satellite.utm_forward(0.0, 9.0)
    assert abs(float(east) - 500000.0) < 0.001 and abs(float(north)) < 0.001
    lat0, lon0 = 50.3356, 6.9475
    east, north = satellite.utm_forward(lat0, lon0)
    # one thousandth of a degree of latitude is 111.32 m; of longitude at 50.34 deg, 71.0 m
    east_n, north_n = satellite.utm_forward(lat0 + 0.001, lon0)
    east_e, _ = satellite.utm_forward(lat0, lon0 + 0.001)
    assert abs((float(north_n) - float(north)) - 111.32) < 0.2
    assert abs((float(east_e) - float(east)) - 71.0) < 0.2
    # the zone's false northing puts the equator at 0 and the 50th parallel near 5.57 million
    assert 5_575_000 < float(north) < 5_585_000
    assert 350_000 < float(east) < 358_000


def test_image_info_reads_the_size_from_png_and_jpeg_and_refuses_other_bytes():
    from core import satellite

    assert satellite.image_info(_png(640, 480)) == ("image/png", 640, 480)
    assert satellite.image_info(_jpeg(1920, 1080)) == ("image/jpeg", 1920, 1080)
    for bad in (b"<ServiceException>no</ServiceException>", b"GIF89a", b"", b"\xff\xd8\xff"):
        with pytest.raises(satellite.PictureError):
            satellite.image_info(bad)


def test_source_is_listed_with_its_licence_and_the_required_attribution():
    from core import satellite

    source = satellite.source_for("AMS2", "Nurburgring_2020", "Nordschleife_2025_24hr")
    assert source is satellite.RLP_DOP20
    assert source.layer == "rp_dop20"
    assert source.crs == "EPSG:25832"
    assert source.licence == "dl-de/by-2-0"
    credit = source.credit(2026)
    assert credit == ("©GeoBasis-DE / LVermGeoRP (2026), dl-de/by-2-0, "
                      "http://www.lvermgeo.rlp.de [Daten bearbeitet]")
    assert "geo4.service24.rlp.de" in source.url and "rp_dop20.fcgi" in source.url
    # Monza is restricted: no button, the driver's own picture instead
    assert satellite.source_for("AMS2", "Monza", "Monza_2020") is None
    assert satellite.source_for("ACC", "Nurburgring_2020", "Nordschleife_2025_24hr") is None


def test_track_key_is_one_safe_folder_per_track():
    from core import satellite

    key = satellite.track_key("AMS2", "Nurburgring_2020", "Nordschleife_2025_24hr")
    assert re.fullmatch(r"[a-z0-9-]+", key), key
    assert key == satellite.track_key("AMS2", "Nurburgring_2020", "Nordschleife_2025_24hr")
    assert key != satellite.track_key("AMS2", "Nurburgring_2020", "Sprint")
    assert key != satellite.track_key("AMS2", "Monza", "Nordschleife_2025_24hr")
    assert "2026" not in key and "12-12" not in key, "the key is the track, not the drive"


# ----------------------------------------------------------------- 2. no network until the click
def test_the_lines_page_offers_the_download_and_makes_no_request(client, nurburgring_small,
                                                                  no_network):
    page = client.get(f"/session/{nurburgring_small.name}", params={"tab": "lines"})
    assert page.status_code == 200
    assert "id='satdownload'" in page.text
    assert "Download the aerial picture for this track" in page.text
    assert "dl-de/by-2-0" in page.text
    assert _lines_payload(page.text)["picture"] is None
    # no picture in the cache yet: the button is the only way one arrives
    assert "id='satpictureon'" not in page.text


def test_a_track_without_a_source_says_so_and_offers_the_drivers_own_picture(client, small, no_network):
    page = client.get(f"/session/{small.name}", params={"tab": "lines"})
    assert page.status_code == 200
    assert "no free aerial picture listed for this track" in page.text
    assert "Load your own picture" in page.text
    assert "id='satdownload'" not in page.text


def test_the_picture_page_sends_nothing_and_offers_download_or_upload(client, nurburgring_small,
                                                                     no_network):
    page = client.get(f"/session/{nurburgring_small.name}/map-picture")
    assert page.status_code == 200
    assert "Picture under the line" in page.text
    assert 'id="download"' in page.text and "rp_dop20.fcgi" not in visible_text(page.text)
    assert "Load a picture of your own" in page.text
    assert 'id="file"' in page.text
    # the marking panel is not drawn until a picture of the driver's is loaded
    assert 'id="picsvg"' not in page.text


# --------------------------------------------------------------------- 3. the download itself
@NEEDS_REAL
def test_download_keeps_the_picture_under_the_state_root_with_its_licence(real_client, monkeypatch):
    from core import serve, satellite, state

    calls: list[str] = []
    monkeypatch.setattr("urllib.request.urlopen", _wms_opener(calls))
    answer = real_client.post(f"/session/{REAL.name}/map-picture/download", params={"lap": 2})
    assert answer.status_code == 200, answer.text
    payload = answer.json()
    assert payload["ok"] is True and payload["width"] == 3999 and payload["height"] == 4096
    assert len(calls) == 1
    query = urllib.parse.parse_qs(urllib.parse.urlparse(calls[0]).query)
    assert query["REQUEST"] == ["GetMap"] and query["LAYERS"] == ["rp_dop20"]
    assert query["CRS"] == ["EPSG:25832"] and query["VERSION"] == ["1.3.0"]
    assert query["WIDTH"] == ["3999"] and query["HEIGHT"] == ["4096"]
    key = satellite.track_key("AMS2", "Nurburgring_2020", "Nordschleife_2025_24hr")
    folder = satellite.picture_directory(key)
    assert str(folder).startswith(str(state.cache_directory("satellite")))
    assert (folder / "picture.png").read_bytes() == _png(3999, 4096)
    record = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    assert record["schema"] == satellite.SCHEMA
    assert record["kind"] == "wms"
    assert record["attribution"].startswith("©GeoBasis-DE / LVermGeoRP (")
    assert "dl-de/by-2-0" in record["attribution"]
    assert record["source"]["url"].endswith("/wms/rp_dop20.fcgi")
    assert record["source"]["layer"] == "rp_dop20" and record["source"]["licence"] == "dl-de/by-2-0"
    assert record["image"]["media_type"] == "image/png"
    assert record["bbox"]["crs"] == "EPSG:25832"
    assert len(record["pixel_to_game"]) == 6
    # the image route serves exactly those bytes and nothing else is fetched
    image = real_client.get(f"/session/{REAL.name}/map-picture/image")
    assert image.status_code == 200 and image.headers["content-type"] == "image/png"
    assert image.content == _png(3999, 4096)
    # the Lines page now carries the picture in its payload, the controls, and no download button
    page = real_client.get(f"/session/{REAL.name}", params={"tab": "lines"}).text
    picture = _lines_payload(page)["picture"]
    assert picture["url"].endswith("/map-picture/image")
    assert picture["width"] == 3999 and picture["height"] == 4096
    assert len(picture["matrix"]) == 6
    assert "dl-de/by-2-0" in picture["attribution"]
    assert "id='satpictureon'" in page and "id='satdim'" in page
    assert "id='satdownload'" not in page
    assert "simcoach.satellite" in page
    assert len(calls) == 1, "viewing the Lines page with the picture kept made a request"


@NEEDS_REAL
def test_the_real_fit_agrees_with_the_stored_anchor_and_lands_the_line_in_the_picture(real_client,
                                                                                      monkeypatch):
    from analysis import timeloss
    from core import satellite

    monkeypatch.setattr("urllib.request.urlopen", _wms_opener())
    record = satellite.download("AMS2", "Nurburgring_2020", "Nordschleife_2025_24hr", REAL, lap=2,
                                track_length_m=25389.482421875)
    fit = record["fit"]
    assert fit["window_m"] == [4351.0, 25052.0]
    assert 1.0 <= fit["residual_m"]["median"] <= 2.5, fit["residual_m"]
    assert fit["stored_residual_m"]["median"] == 1.64
    assert fit["projection_residual_m"] < 0.1
    assert abs(fit["rotation_deg"]) < 3.0 and 0.98 < fit["scale"] < 1.02
    assert fit["inliers"] > 0.5 * fit["points"]
    # the picture is 4096 px on its long side at about 1.65 m per pixel on the ground
    assert max(record["image"]["width"], record["image"]["height"]) == 4096
    assert 1.0 < fit["metre_per_px"] < 2.5
    matrix = record["pixel_to_game"]
    # a similarity (a reflection is allowed: north is down in the game's frame)
    a, b, c, d, e, f = matrix
    scale_x = math.hypot(a, d)
    scale_z = math.hypot(b, e)
    assert abs(scale_x - scale_z) < 1e-4 * scale_x
    assert abs(a * b + d * e) < 1e-4
    # every point of the lap lands inside the picture, and the picture's own scale is the fit's
    chart = timeloss.load_chart_laps(REAL, [2])
    trace = next(item for item in chart.traces if item.number == 2)
    det = a * e - b * d
    inside = 0
    total = 0
    for x, z in zip(trace.channels["x_m"], trace.channels["z_m"]):
        if x is None or z is None:
            continue
        total += 1
        u = (e * (x - c) - b * (z - f)) / det
        v = (-d * (x - c) + a * (z - f)) / det
        if -1 <= u <= record["image"]["width"] + 1 and -1 <= v <= record["image"]["height"] + 1:
            inside += 1
    assert total > 1000 and inside == total
    assert abs(scale_x - fit["metre_per_px"]) < 0.01


@NEEDS_REAL
def test_download_failures_are_sentences_and_save_nothing(real_client, monkeypatch):
    from core import satellite

    key = satellite.track_key("AMS2", "Nurburgring_2020", "Nordschleife_2025_24hr")
    cases = [
        (_wms_opener(fail=urllib.error.URLError("no route to host")),
         "could not be reached"),
        (_wms_opener(body=b"<?xml version='1.0'?><ServiceExceptionReport><ServiceException>"
                          b"Layer not defined</ServiceException></ServiceExceptionReport>"),
         "Layer not defined"),
        (_wms_opener(body=_png(64, 64)), "for a request of"),
        (_wms_opener(body=b"<html>maintenance</html>"), "answered with an error instead of a picture"),
    ]
    for opener, expected in cases:
        monkeypatch.setattr("urllib.request.urlopen", opener)
        answer = real_client.post(f"/session/{REAL.name}/map-picture/download", params={"lap": 2})
        assert answer.status_code == 409, answer.text
        assert expected in answer.json()["detail"], answer.json()
        assert answer.json()["detail"].rstrip().endswith("nothing was saved")
        assert not (satellite.picture_directory(key) / "meta.json").exists()
        assert not (satellite.picture_directory(key) / "picture.png").exists()
    # an HTTP error is a sentence too
    def http_error(request, timeout=None):
        raise urllib.error.HTTPError(request.full_url, 503, "Service Unavailable", {}, None)
    monkeypatch.setattr("urllib.request.urlopen", http_error)
    answer = real_client.post(f"/session/{REAL.name}/map-picture/download", params={"lap": 2})
    assert answer.status_code == 409 and "HTTP 503" in answer.json()["detail"]


def test_a_track_without_a_measured_fit_refuses_the_download_in_words(client, nurburgring_small,
                                                                       monkeypatch, no_network):
    """The synthetic Nürburgring names have no anchored table: no download, a sentence, no file."""
    from core import satellite

    response = client.post(f"/session/{nurburgring_small.name}/map-picture/download")
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "no measured fit" in detail and "nothing" not in detail.split("instead")[0][-30:]
    assert "Load your own picture" in detail
    key = satellite.track_key("AMS2", "Nurburgring_2020", "Nordschleife_2025_24hr")
    assert not satellite.picture_directory(key).exists()


# --------------------------------------------------------------- 4. the driver's own picture
def _upload(client, folder: Path, data: bytes, content_type: str = "image/png"):
    return client.post(f"/session/{folder.name}/map-picture/upload", content=data,
                       headers={"Content-Type": content_type})


def test_upload_marks_fit_and_remove_lifecycle(client, small):
    from core import satellite

    width, height = 800, 600
    response = _upload(client, small, _png(width, height))
    assert response.status_code == 200, response.text
    assert response.json()["width"] == width and response.json()["height"] == height
    key = satellite.track_key("AMS2", "Test Ring", "GP")
    meta = json.loads((satellite.picture_directory(key) / "meta.json").read_text(encoding="utf-8"))
    assert meta["kind"] == "driver" and meta["pixel_to_game"] is None
    # loaded but not placed: the Lines page says so and draws nothing yet
    page = client.get(f"/session/{small.name}", params={"tab": "lines"}).text
    assert _lines_payload(page)["picture"] is None
    assert "not placed yet" in page and "Mark the places" in page
    # the marking page carries the picture and the line
    mark = client.get(f"/session/{small.name}/map-picture")
    assert mark.status_code == 200 and 'id="picsvg"' in mark.text and 'id="linesvg"' in mark.text
    assert "const MARKS = " in mark.text
    # three places from a known similarity: picture (u, v) -> game (x, z)
    angle, scale, tx, tz = math.radians(25.0), 0.5, 120.0, -80.0
    matrix_expected = [scale * math.cos(angle), -scale * math.sin(angle), tx,
                       scale * math.sin(angle), scale * math.cos(angle), tz]
    game_points = [(400.0, 900.0), (2100.0, 1700.0), (900.0, 3100.0)]
    pairs = []
    for u, v in ((120.0, 500.0), (600.0, 90.0), (330.0, 260.0)):
        x = matrix_expected[0] * u + matrix_expected[1] * v + matrix_expected[2]
        z = matrix_expected[3] * u + matrix_expected[4] * v + matrix_expected[5]
        pairs.append({"u": u, "v": v, "x": x, "z": z})
    del game_points
    answer = client.post(f"/session/{small.name}/map-picture/fit", json={"pairs": pairs})
    assert answer.status_code == 200, answer.text
    assert "Placed by the 3 places" in answer.json()["sentence"]
    meta = json.loads((satellite.picture_directory(key) / "meta.json").read_text(encoding="utf-8"))
    got = meta["pixel_to_game"]
    for left, right in zip(got, matrix_expected):
        assert abs(left - right) < 1e-6, (got, matrix_expected)
    assert meta["fit"]["reflected"] is False and meta["fit"]["marks"] == 3
    assert meta["fit"]["residual_m"]["median"] < 0.01
    # the Lines page now draws it, and the image route serves the driver's bytes
    page = client.get(f"/session/{small.name}", params={"tab": "lines"}).text
    picture = _lines_payload(page)["picture"]
    assert picture["url"].endswith("/map-picture/image") and picture["kind"] == "driver"
    assert picture["width"] == width and picture["height"] == height
    assert picture["matrix"] == pytest.approx(matrix_expected)
    assert "id='satpictureon'" in page and "Show the picture under the line" in page
    image = client.get(f"/session/{small.name}/map-picture/image")
    assert image.status_code == 200 and image.content == _png(width, height)
    # remove: the picture and its record go, the map is plain again
    removed = client.post(f"/session/{small.name}/map-picture/remove")
    assert removed.status_code == 200 and removed.json()["ok"] is True
    assert not satellite.picture_directory(key).exists()
    gone = client.get(f"/session/{small.name}/map-picture/image")
    assert gone.status_code == 404 and "no picture" in gone.text
    page = client.get(f"/session/{small.name}", params={"tab": "lines"}).text
    assert _lines_payload(page)["picture"] is None
    assert "No picture under the line yet." in page
    assert client.post(f"/session/{small.name}/map-picture/remove").status_code == 404


def test_a_mirrored_picture_is_fitted_mirrored(client, small):
    from core import satellite

    assert _upload(client, small, _png(640, 480)).status_code == 200
    # picture mirrored top-to-bottom: x = qr*u + qi*v + tr, z = qi*u - qr*v + ti
    qr, qi, tr, ti = 0.4, 0.15, 50.0, 900.0
    pairs = []
    for u, v in ((400.0, 80.0), (90.0, 260.0), (300.0, 420.0), (520.0, 300.0)):
        pairs.append({"u": u, "v": v, "x": qr * u + qi * v + tr, "z": qi * u - qr * v + ti})
    answer = client.post(f"/session/{small.name}/map-picture/fit", json={"pairs": pairs})
    assert answer.status_code == 200, answer.text
    key = satellite.track_key("AMS2", "Test Ring", "GP")
    meta = json.loads((satellite.picture_directory(key) / "meta.json").read_text(encoding="utf-8"))
    assert meta["fit"]["reflected"] is True
    got = meta["pixel_to_game"]
    assert got == pytest.approx([qr, qi, tr, qi, -qr, ti], abs=1e-6)


def test_the_fit_refuses_too_few_places_a_line_a_symmetry_and_bad_marks(client, small):
    from core import satellite

    assert _upload(client, small, _png(800, 600)).status_code == 200
    url = f"/session/{small.name}/map-picture/fit"
    two = [{"u": 100.0, "v": 100.0, "x": 300.0, "z": 400.0},
           {"u": 500.0, "v": 400.0, "x": 900.0, "z": 1100.0}]
    answer = client.post(url, json={"pairs": two})
    assert answer.status_code == 409 and "at least 3" in answer.json()["detail"]
    # three places on one straight line in both pictures
    line = [{"u": 100.0 + 100.0 * k, "v": 100.0 + 50.0 * k,
             "x": 200.0 + 80.0 * k, "z": 300.0 + 40.0 * k} for k in range(3)]
    answer = client.post(url, json={"pairs": line})
    assert answer.status_code == 409 and "straight line" in answer.json()["detail"]
    # four places on a thin, noisy band: a turn and a mirror explain them equally well
    symmetric = [
        {"u": 105.1, "v": 293.5, "x": 300.2, "z": 998.6},
        {"u": 294.7, "v": 307.2, "x": 1001.6, "z": 990.3},
        {"u": 499.5, "v": 304.2, "x": 1703.2, "z": 1006.9},
        {"u": 697.9, "v": 299.5, "x": 2394.9, "z": 999.1},
    ]
    answer = client.post(url, json={"pairs": symmetric})
    assert answer.status_code == 409 and "symmetric" in answer.json()["detail"]
    # four marks that disagree wildly: no single shape fits them
    wild = [{"u": 100.0, "v": 100.0, "x": 0.0, "z": 0.0},
            {"u": 300.0, "v": 120.0, "x": 5000.0, "z": 0.0},
            {"u": 120.0, "v": 400.0, "x": 0.0, "z": 9000.0},
            {"u": 520.0, "v": 460.0, "x": 3000.0, "z": 4000.0}]
    answer = client.post(url, json={"pairs": wild})
    assert answer.status_code == 409 and "disagree" in answer.json()["detail"]
    # a mark outside the picture
    outside = two + [{"u": 900.0, "v": 100.0, "x": 100.0, "z": 100.0}]
    answer = client.post(url, json={"pairs": outside})
    assert answer.status_code == 409 and "outside the picture" in answer.json()["detail"]
    # nothing was saved by any refusal
    key = satellite.track_key("AMS2", "Test Ring", "GP")
    meta = json.loads((satellite.picture_directory(key) / "meta.json").read_text(encoding="utf-8"))
    assert meta["pixel_to_game"] is None and not meta.get("marks")


def test_upload_refuses_other_bytes_and_an_oversize_file(client, small, monkeypatch):
    from core import satellite

    answer = _upload(client, small, b"<html>not a picture</html>", "text/html")
    assert answer.status_code == 409 and "not a PNG or JPEG" in answer.json()["detail"]
    monkeypatch.setattr(satellite, "MAX_DRIVER_BYTES", 64)
    big = _png(800, 600) + b"\0" * 200
    answer = _upload(client, small, big)
    assert answer.status_code == 413 and "larger than" in answer.json()["detail"]
    key = satellite.track_key("AMS2", "Test Ring", "GP")
    assert not satellite.picture_directory(key).exists()


def test_a_damaged_or_missing_record_is_said_and_never_drawn(client, small):
    from core import satellite

    key = satellite.track_key("AMS2", "Test Ring", "GP")
    assert _upload(client, small, _png(640, 480)).status_code == 200
    folder = satellite.picture_directory(key)
    # the picture file goes missing: the record is there but nothing is drawn
    (folder / "picture.png").unlink()
    state_of = satellite.picture_state("AMS2", "Test Ring", "GP")
    assert state_of["present"] is False and "missing from the cache" in state_of["problem"]
    page = client.get(f"/session/{small.name}", params={"tab": "lines"}).text
    assert _lines_payload(page)["picture"] is None
    assert "missing from the cache" in page
    image = client.get(f"/session/{small.name}/map-picture/image")
    assert image.status_code == 404 and "missing from the cache" in image.text
    # a damaged record is a sentence too, not a 500
    (folder / "meta.json").write_text("{not json", encoding="utf-8")
    state_of = satellite.picture_state("AMS2", "Test Ring", "GP")
    assert state_of["present"] is False and "damaged" in state_of["problem"]
    assert client.get(f"/session/{small.name}/map-picture/image").status_code == 404
    assert client.get(f"/session/{small.name}", params={"tab": "lines"}).status_code == 200


def test_remove_touches_only_this_track(small, monkeypatch):
    from core import serve, satellite

    monkeypatch.setattr(serve, "SESSIONS_DIR", small.parent)
    serve._service = None
    client = TestClient(serve.app)
    assert _upload(client, small, _png(640, 480)).status_code == 200
    other = satellite.track_key("AMS2", "Nurburgring_2020", "Sprint")
    satellite.picture_directory(other).mkdir(parents=True, exist_ok=True)
    (satellite.picture_directory(other) / "keep.txt").write_text("x", encoding="utf-8")
    assert client.post(f"/session/{small.name}/map-picture/remove").status_code == 200
    assert (satellite.picture_directory(other) / "keep.txt").is_file()
    shutil.rmtree(satellite.picture_directory(other), ignore_errors=True)


# --------------------------------------------------- 5. the Lines page draws it and the switch works
def _context(page: str):
    quickjs = pytest.importorskip("quickjs")
    import test_l14_page_scripts as l14

    context = quickjs.Context()
    context.eval(l14.DOM)
    blocks = re.findall(r"<script>(.*?)</script>", page, re.S)
    assert blocks
    for block in blocks:
        context.eval(block)
    return context


def test_the_lines_script_draws_the_picture_and_the_switch_turns_it_off(client, small):
    from core import satellite

    assert _upload(client, small, _png(640, 480)).status_code == 200
    a, b, c, d, e, f = 1.5, 0.0, -100.0, 0.0, -1.5, 4000.0
    pairs = [{"u": u, "v": v, "x": a * u + b * v + c, "z": d * u + e * v + f}
             for u, v in ((80.0, 80.0), (560.0, 120.0), (200.0, 400.0), (480.0, 380.0))]
    assert client.post(f"/session/{small.name}/map-picture/fit",
                       json={"pairs": pairs}).status_code == 200
    page = client.get(f"/session/{small.name}", params={"tab": "lines"}).text
    assert _lines_payload(page)["picture"] is not None
    context = _context(page)
    context.eval("__fire(document, 'DOMContentLoaded', {});")

    def drawn() -> dict:
        return json.loads(str(context.eval(
            "(function () { const map = document.getElementById('lineview');"
            " function all(node, out) { for (let i = 0; i < node.children.length; i++) {"
            "   out.push(node.children[i]); all(node.children[i], out); } return out; }"
            " const nodes = all(map, []);"
            " const imgs = nodes.filter(function (n) { return n.tagName === 'image'; });"
            " const texts = nodes.filter(function (n) { return n.tagName === 'g' && n.attrs"
            "   && String(n.attrs['class'] || '').indexOf('satattribution') >= 0; });"
            " const paths = map.children.filter(function (n) { return n.tagName === 'path'; });"
            " const img = imgs.length ? imgs[0] : null;"
            " return JSON.stringify({images: imgs.length,"
            "   href: img ? img.attrs.href : null,"
            "   opacity: img ? Number(img.attrs.opacity) : null,"
            "   transform: img ? img.attrs.transform : null,"
            "   attribution: texts.length && texts[0].children.length > 1"
            "     ? texts[0].children[1].textContent : null,"
            "   paths: paths.length,"
            "   casing: paths.filter(function (n) { return n.attrs.stroke !== undefined &&"
            "     n.attrs['stroke-width'] === '3.8'; }).length}); })()")))

    first = drawn()
    assert first["images"] == 1
    assert first["href"].endswith("/map-picture/image")
    assert abs(first["opacity"] - 0.60) < 1e-6, "the picture opens dimmed at 40 %"
    assert first["transform"].startswith("matrix(")
    assert first["attribution"] is None, "your own picture has no source note to draw"
    assert first["paths"] >= 4 and first["casing"] >= 1
    # the dim slider: 80 % dim, remembered in the browser's own storage
    context.eval("var s = document.getElementById('satdim'); s.value = '80';"
                 " __fire(s, 'input', {});")
    second = drawn()
    assert abs(second["opacity"] - 0.20) < 1e-6
    assert context.eval("localStorage.getItem('simcoach.satellite.dim')") == "80"
    # the switch: off returns the map to its plain drawing, and the choice is remembered
    context.eval("var b = document.getElementById('satpictureon'); b.checked = false;"
                 " __fire(b, 'change', {});")
    third = drawn()
    assert third["images"] == 0 and third["casing"] == 0 and third["paths"] >= 2
    assert context.eval("localStorage.getItem('simcoach.satellite')") == "off"
    # and back on, at the remembered dim
    context.eval("var b2 = document.getElementById('satpictureon'); b2.checked = true;"
                 " __fire(b2, 'change', {});")
    fourth = drawn()
    assert fourth["images"] == 1 and abs(fourth["opacity"] - 0.20) < 1e-6
    assert context.eval("localStorage.getItem('simcoach.satellite')") == "on"


def test_the_lines_page_text_has_no_paths(client, small):
    page = client.get(f"/session/{small.name}", params={"tab": "lines"}).text
    assert_no_paths(visible_text(page), "the Lines page")


@NEEDS_REAL
def test_a_lap_that_is_not_in_the_drive_is_refused_not_swapped_for_another(real_client, monkeypatch):
    from core import satellite

    calls: list[str] = []
    monkeypatch.setattr("urllib.request.urlopen", _wms_opener(calls))
    answer = real_client.post(f"/session/{REAL.name}/map-picture/download", params={"lap": 999})
    assert answer.status_code == 409
    assert "lap 999 is not in this drive" in answer.json()["detail"]
    assert not calls, "a refusal must not reach the picture service"


def test_the_picture_page_of_a_drive_without_positions_says_why(client, small, tmp_path):
    """A SimHub window has no x/z: the picture page is a sentence, not an empty marking panel."""
    import csv
    import shutil

    from analysis import timeloss
    from core import serve

    target = small.parent / "mappic-no-positions"
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(small, target)
    for path in (target / "laps").glob("lap_*.csv"):
        rows = list(csv.reader(path.open(encoding="utf-8", newline="")))
        drop = [index for index, column in enumerate(rows[0]) if column in ("x_m", "z_m")]
        with path.open("w", encoding="utf-8", newline="") as handle:
            for row in rows:
                handle.write(",".join(cell for index, cell in enumerate(row)
                                      if index not in drop) + "\n")
    timeloss.clear_caches()
    serve._REPORT_CACHE.clear()
    client2 = TestClient(serve.app)
    page = client2.get(f"/session/{target.name}/map-picture")
    assert page.status_code == 200
    assert "no x/z positions" in page.text
    assert 'id="picsvg"' not in page.text
    assert client2.get(f"/session/{target.name}/map-picture/image").status_code == 404
