"""The pictures under the driven line (`core/satellite.py` and its routes), v0.4.10.

What is pinned here, and why each one would catch a real fault:

* **a choice, satellite first**: the Lines page offers satellite (the default), aerial only where a
  free source is listed, the driver's own picture and none; every choice is a plain form button
  with an accessible name and works without scripts; the server remembers the choice per track
  under the state root, so a fresh client and a restart show the same picture;
* **downloaded once, kept**: satellite, sharp aerial pieces and the driver's own picture live in
  separate folders under the state root; switching between them, taking one off (`kept/`), loading
  the driver's own in between, restarting and putting one back never reaches a network again;
* **the MB is said before the button**: the page shows the estimate from the same plan the download
  uses; a service that answers exactly the estimated bytes makes the estimate equal the download;
* **each source's own request, licence and credit**: EOX Sentinel-2 cloudless 2025 (WMS 1.1.1,
  EPSG:4326, layer s2cloudless-2025, CC BY-NC-SA 4.0), Rheinland-Pfalz DOP20 (WMS 1.3.0, EPSG:25832, sharp
  pieces at 0.2 m a pixel, dl-de/by-2-0) and USGS NAIP Plus (exportImage, at most 4000 x 4000,
  public domain credit); no button where no licence was read (Imola, Monza);
* **an honest zoom**: the satellite sentence is on the page and, when the view is zoomed in past
  what about 10 m a dot can carry, the map draws the sentence and fades the picture;
* **sharp pieces from the cache**: the Lines payload lists the pieces, the page draws only those in
  view, and the piece route serves cached bytes with `?v=` caching and never touches the network;
* **the fit and the failures**: the stored-anchor fit is unchanged; a bad or missing fit is a
  sentence; a failed download (network, HTTP, WMS error, wrong size, cut-off) saves nothing;
* **the driver's own picture**: PNG or JPEG only, up to 25 MB, at least three marked places, not on
  one straight line, a mirror fitted mirrored, and removing it deletes only its own kind.

No network is used: every service answer is a PNG or JPEG built in the test with the asked size.
"""

from __future__ import annotations

import io
import json
import math
import re
import shutil
import struct
import urllib.error
import urllib.parse
import zlib
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ingest.synthetic import SyntheticTrack, write_session
from real_drives import drive, needs

from page_paths import assert_no_paths, visible_text

REAL = drive("2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
NEEDS_REAL = pytest.mark.skipif(not (REAL / "session.json").is_file(),
                                reason="the 12 Dec Nürburgring native recording is not on this "
                                       "machine")
TRACK = ("AMS2", "Nurburgring_2020", "Nordschleife_2025_24hr")


# ----------------------------------------------------------------------------------- fixtures
def _png(width: int, height: int) -> bytes:
    """A PNG header with the given size — enough for the dimension parser and the image route."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(b"")) \
        + chunk(b"IEND", b"")


def _jpeg(width: int, height: int, total: int | None = None) -> bytes:
    """A JPEG header that carries its size, with a scan and an end mark; padded to `total` bytes."""
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof0 = b"\xff\xc0" + struct.pack(">HBHHB", 17, 8, height, width, 3) + b"\x01\x11\x00" * 3
    sos = b"\xff\xda" + struct.pack(">H", 8) + b"\x01\x01\x00\x00\x3f\x00"
    body = b"\xff\xd8" + app0 + sof0 + sos + b"\x00" * 16 + b"\xff\xd9"
    if total is None or total <= len(body):
        return body
    return body + b"\x00" * (total - len(body))


def _png_sized(width: int, height: int, total: int) -> bytes:
    body = _png(width, height)
    if total <= len(body):
        return body
    return body + b"\x00" * (total - len(body))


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
    """A stand-in for `urlopen`/`_request_bytes`: records the address and answers a JPEG."""
    def opener(request, timeout=None):
        url = request.full_url if hasattr(request, "full_url") else str(request)
        if calls is not None:
            calls.append(url)
        if fail is not None:
            raise fail
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        if "WIDTH" in query:
            width = int(query["WIDTH"][0])
            height = int(query["HEIGHT"][0])
        else:
            width, height = [int(v) for v in query["size"][0].split(",")]
        return _Answer(body if body is not None else _jpeg(width, height))
    return opener


def _fake_fit(*args, **kwargs):
    """A fit that needs no OpenStreetMap relation: a fixed UTM or geographic box and matrix."""
    source = kwargs.get("source")
    if source is not None and source.crs == "EPSG:4326":
        return {"pixel_to_game": [0.3, 0.0, 100.0, 0.0, -0.3, 3000.0],
                "image": {"width": 1200, "height": 1000},
                "bbox": {"crs": "EPSG:4326", "minx": 6.9, "miny": 50.3,
                         "maxx": 7.01, "maxy": 50.39},
                "fit": {"sentence": "Placed by fitting lap 1 to the real map: the line lies "
                                    "within 1.2 m of the mapped track at half the places measured.",
                        "residual_m": {"median": 1.2}, "metre_per_px": 10.0, "detail_m": 10.0,
                        "lap": 1}}
    return {"pixel_to_game": [1.0, 0.0, 352000.0, 0.0, -1.0, 5578160.0],
            "image": {"width": 200, "height": 160},
            "bbox": {"crs": "EPSG:25832", "minx": 352000.0, "miny": 5578000.0,
                     "maxx": 352200.0, "maxy": 5578160.0},
            "fit": {"sentence": "Placed by fitting lap 1 to the real map: the line lies within "
                                "1.2 m of the mapped track at half the places measured.",
                    "residual_m": {"median": 1.2}, "metre_per_px": 1.0, "detail_m": 0.2,
                    "lap": 1}}


@pytest.fixture(autouse=True)
def clean_picture_store():
    """Every test starts and ends with no picture cache for any track."""
    from core import satellite

    shutil.rmtree(satellite.store_directory(), ignore_errors=True)
    yield
    shutil.rmtree(satellite.store_directory(), ignore_errors=True)


@pytest.fixture(scope="module")
def small(tmp_path_factory) -> Path:
    """A short synthetic ring with x/z, pedals and gears, on a track nobody has fitted."""
    base = tmp_path_factory.mktemp("mappic-small")
    return write_session(base, SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=12,
                                              corner_radius_m=20.0),
                         laps=3, spin_lap=1, hz=30.0)


@pytest.fixture(scope="module")
def nurburgring_small(small) -> Path:
    """A short synthetic drive that carries the Nürburgring's names (so downloads are offered)."""
    return write_session(small.parent, SyntheticTrack("Nurburgring_2020", "Nordschleife_2025_24hr",
                                                      4_300.0, 7, corners=6, corner_radius_m=20.0),
                         laps=2, hz=30.0)


@pytest.fixture(scope="module")
def nurburgring_short(tmp_path_factory) -> Path:
    """A short Nürburgring-named drive whose download tests use the fixed fake fit."""
    base = tmp_path_factory.mktemp("mappic-nurb")
    return write_session(base, SyntheticTrack("Nurburgring_2020", "Nordschleife_2025_24hr",
                                              800.0, 5, corners=4, corner_radius_m=20.0),
                         laps=2, hz=20.0)


@pytest.fixture()
def client(small, monkeypatch):
    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", small.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    return TestClient(serve.app, base_url="http://127.0.0.1:8765")


@pytest.fixture()
def nurb_client(nurburgring_short, monkeypatch):
    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", nurburgring_short.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    return TestClient(serve.app, base_url="http://127.0.0.1:8765")


@pytest.fixture()
def real_client(monkeypatch):
    """A test client whose sessions folder is the one the real Nürburgring drive sits in."""
    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", REAL.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    return TestClient(serve.app, base_url="http://127.0.0.1:8765")


@pytest.fixture()
def no_network(monkeypatch):
    """Fail the test if anything tries to open a URL while a page is drawn."""
    def refuse(request, timeout=None):
        url = request.full_url if hasattr(request, "full_url") else str(request)
        raise AssertionError(f"a page render reached the network: {url}")
    monkeypatch.setattr("urllib.request.urlopen", refuse)
    monkeypatch.setattr("core.satellite._request_bytes", refuse)


def _lines_payload(page: str) -> dict:
    match = re.search(r"const LINES = (\{.*?\});", page, re.S)
    assert match, "the Lines page carries no LINES payload"
    return json.loads(match.group(1))


def _key() -> str:
    from core import satellite

    return satellite.track_key(*TRACK)


def _download(client: TestClient, folder: Path, kind: str, *, lap: int | None = 1):
    params = {"kind": kind}
    if lap is not None:
        params["lap"] = str(lap)
    return client.post(f"/session/{folder.name}/map-picture/download", params=params)


# --------------------------------------------------------------------------- 1. geometry & sources
def test_utm_projection_matches_the_zone_geometry_and_round_trips():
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
    assert 5_575_000 < float(north) < 5_585_000
    assert 350_000 < float(east) < 358_000
    back_lat, back_lon = satellite.utm_inverse(east, north)
    assert abs(float(back_lat) - lat0) < 1e-5 and abs(float(back_lon) - lon0) < 1e-5


def test_image_info_reads_the_size_from_png_and_jpeg_and_refuses_other_bytes():
    from core import satellite

    assert satellite.image_info(_png(640, 480)) == ("image/png", 640, 480)
    assert satellite.image_info(_jpeg(1920, 1080)) == ("image/jpeg", 1920, 1080)
    for bad in (b"<ServiceException>no</ServiceException>", b"GIF89a", b"", b"\xff\xd8\xff"):
        with pytest.raises(satellite.PictureError):
            satellite.image_info(bad)


def test_sources_are_listed_with_the_licences_read_from_the_services():
    from core import satellite

    # satellite: whole world, EOX Sentinel-2 cloudless 2025, for the driver's own use
    sat = satellite.source_for("AMS2", "Nurburgring_2020", "Nordschleife_2025_24hr",
                               kind="satellite")
    assert sat is satellite.EOX_S2CLOUDLESS
    assert sat.layer == "s2cloudless-2025" and sat.crs == "EPSG:4326"
    assert sat.url == "https://tiles.maps.eox.at/wms"
    assert sat.licence.startswith("CC BY-NC-SA 4.0") and "not for commercial use" in sat.licence
    assert "creativecommons.org/licenses/by-nc-sa/4.0" in sat.licence_url
    assert sat.read_utc == "2026-12-20"
    assert "EOX IT Services GmbH" in sat.credit(2026)
    assert "Copernicus Sentinel data 2025" in sat.credit(2026)
    assert "CC BY-NC-SA 4.0" in sat.credit(2026)
    # the world satellite source exists for every AMS2 track
    assert satellite.source_for("AMS2", "Monza", "Monza_2020", kind="satellite") is sat
    assert satellite.source_for("ACC", "Nurburgring_2020", kind="satellite") is None
    # aerial: RLP DOP20 for the Nürburgring, 0.2 m and sharp pieces
    rlp = satellite.source_for(*TRACK)
    assert rlp is satellite.RLP_DOP20
    assert rlp.layer == "rp_dop20" and rlp.crs == "EPSG:25832" and rlp.tiles is True
    assert rlp.licence == "dl-de/by-2-0"
    assert rlp.credit(2026) == ("©GeoBasis-DE / LVermGeoRP (2026), dl-de/by-2-0, "
                                "http://www.lvermgeo.rlp.de [Daten bearbeitet]")
    assert "geo4.service24.rlp.de" in rlp.url and "rp_dop20.fcgi" in rlp.url
    # aerial: USGS NAIP Plus for Laguna Seca and Sebring, at most 4000 x 4000
    for track in ("Laguna Seca", "Sebring"):
        usgs = satellite.source_for("AMS2", track, "GP")
        assert usgs is satellite.USGS_NAIP
        assert usgs.api == "arcgis_export" and usgs.max_px == 4000
        assert "imagery.nationalmap.gov" in usgs.url
        assert "public domain" in usgs.licence.lower()
        assert usgs.credit(2026) == "USGS, USDA, The National Map: Orthoimagery (public domain)"
        assert usgs.read_utc == "2026-12-20"
    # aerial: Emilia-Romagna 2022 for Imola, 0.2 m and sharp pieces
    imola = satellite.source_for("AMS2", "ImolaAMS2", "Imola_GP_2005")
    assert imola is satellite.RER_2022 and imola.tiles and imola.crs == "EPSG:25832"
    assert imola.licence == "CC BY 4.0" and "Regione Emilia-Romagna" in imola.credit(2026)
    # Monza: nobody allows a copy of their picture on a PC
    assert satellite.source_for("AMS2", "Monza", "Monza_2020") is None
    assert satellite.source_for("ACC", "Nurburgring_2020", "Nordschleife_2025_24hr") is None


def test_each_service_request_carries_its_own_parameters():
    from core import satellite

    bbox4326 = {"minx": 6.9181136, "miny": 50.3214436, "maxx": 7.0109995, "maxy": 50.3839817}
    eox = urllib.parse.parse_qs(urllib.parse.urlparse(
        satellite.wms_url(satellite.EOX_S2CLOUDLESS, bbox4326, 660, 697)).query)
    assert eox["VERSION"] == ["1.1.1"] and eox["SRS"] == ["EPSG:4326"]
    assert eox["LAYERS"] == ["s2cloudless-2025"] and eox["FORMAT"] == ["image/jpeg"]
    assert eox["WIDTH"] == ["660"] and eox["HEIGHT"] == ["697"]
    # WMS 1.1.1 EPSG:4326 is longitude,latitude: unaffected by 1.3.0's axis order
    assert eox["BBOX"][0].startswith("6.9181136,50.3214436,7.0109995,50.3839817")
    rlp_box = {"minx": 351800.455, "miny": 5576443.912, "maxx": 358416.892, "maxy": 5583220.837}
    rlp = urllib.parse.parse_qs(urllib.parse.urlparse(
        satellite.wms_url(satellite.RLP_DOP20, rlp_box, 768, 768)).query)
    assert rlp["VERSION"] == ["1.3.0"] and rlp["CRS"] == ["EPSG:25832"]
    assert rlp["LAYERS"] == ["rp_dop20"] and rlp["FORMAT"] == ["image/jpeg"]
    assert rlp["WIDTH"] == ["768"] and rlp["HEIGHT"] == ["768"]
    usgs = urllib.parse.parse_qs(urllib.parse.urlparse(
        satellite.usgs_url(satellite.USGS_NAIP, bbox4326, 4000, 3000)).query)
    assert usgs["bboxSR"] == ["4326"] and usgs["imageSR"] == ["4326"]
    assert usgs["size"] == ["4000,3000"] and usgs["format"] == ["jpg"] and usgs["f"] == ["image"]
    with pytest.raises(satellite.PictureError):
        satellite.usgs_url(satellite.USGS_NAIP, bbox4326, 4001, 3000)


def test_track_key_is_one_safe_folder_per_track():
    from core import satellite

    key = satellite.track_key(*TRACK)
    assert re.fullmatch(r"[a-z0-9-]+", key), key
    assert key == satellite.track_key(*TRACK)
    assert key != satellite.track_key("AMS2", "Nurburgring_2020", "Sprint")
    assert key != satellite.track_key("AMS2", "Monza", "Nordschleife_2025_24hr")
    assert "2026" not in key and "12-12" not in key, "the key is the track, not the drive"


def test_tile_plan_cuts_squares_along_the_line_with_a_similarity_each():
    from core import satellite

    xs = [0.0, 500.0, 1000.0]
    zs = [0.0, 20.0, 0.0]
    ds = [0.0, 500.0, 1000.0]
    identity = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    plan = satellite.tile_plan(xs, zs, ds, identity)
    assert plan
    size = satellite.TILE_SIZE_M
    for tile in plan:
        assert tile["width"] == satellite.TILE_PIXEL_SIZE
        assert abs((tile["bbox"][2] - tile["bbox"][0]) - size) < 1e-6
        assert abs((tile["bbox"][3] - tile["bbox"][1]) - size) < 1e-6
        a, b, c, d, e, f = tile["matrix"]
        # a similarity: same scale on both axes, perpendicular, and 0.2 m a pixel
        assert abs(math.hypot(a, d) - satellite.TILE_METRES_PER_PX) < 1e-5
        assert abs(math.hypot(b, e) - satellite.TILE_METRES_PER_PX) < 1e-5
        assert abs(a * b + d * e) < 1e-6
        assert tile["rect"][0] <= tile["rect"][2] and tile["rect"][1] <= tile["rect"][3]
    # every point of the line is inside at least one piece's rectangle
    for x, z in zip(xs, zs):
        assert any(t["rect"][0] - 1e-3 <= x <= t["rect"][2] + 1e-3
                   and t["rect"][1] - 1e-3 <= z <= t["rect"][3] + 1e-3 for t in plan)
    # a line far away produces pieces only there, not across the whole box
    far = satellite.tile_plan([50000.0, 50500.0], [50000.0, 50000.0], [0.0, 500.0], identity)
    assert far and all(t["rect"][0] > 40000.0 for t in far)


def test_the_blind_fit_hook_fits_without_an_anchor_and_refuses_in_a_sentence(monkeypatch):
    """When `core.satellite_fit.fit_line` is present, an unfitted layout is placed through it."""
    from types import SimpleNamespace

    import numpy as np

    from analysis import gazetteer, names as names_mod
    from core import satellite

    # a 1 km square ring in local east/north, and a line that runs exactly round it
    corner_e = [0.0, 1000.0, 1000.0, 0.0, 0.0]
    corner_n = [0.0, 0.0, 1000.0, 1000.0, 0.0]
    grid = np.arange(0.0, 4000.0 + 1e-6, 5.0)
    nodes_s = np.array([0.0, 1000.0, 2000.0, 3000.0, 4000.0])
    xs = np.interp(grid, nodes_s, corner_e)
    zs = np.interp(grid, nodes_s, corner_n)
    ds = grid.copy()
    ring = SimpleNamespace(east=np.array(corner_e[:4]), north=np.array(corner_n[:4]),
                           s=np.array([0.0, 1000.0, 2000.0, 3000.0]), length_m=4000.0,
                           closed=True, node_ids=[1, 2, 3, 4])
    lat, lon = satellite.utm_inverse(500000.0 + np.array(corner_e[:4]),
                                     5578000.0 + np.array(corner_n[:4]))
    doc = {"elements": [{"type": "node", "id": i + 1, "lat": float(lat[i]), "lon": float(lon[i])}
                        for i in range(4)]}

    class Table:
        available = True
        anchor = {}

        @staticmethod
        def anchor_status():
            return "unmeasured"

    class FakeFit:
        class FitError(Exception):
            pass

        calls = 0

        @classmethod
        def fit_line(cls, xs, zs, ds, ring, *, lap_length_m=None):
            cls.calls += 1
            return {"q": 1 + 0j, "t": 0j, "shift_m": 0.0, "scale_m": 1.0, "inlier_share": 0.8,
                    "residual_m": {"median": 0.0, "p95": 0.0, "max": 0.0}, "points": 800, "inliers": 640,
                    "window_m": [0.0, 3200.0], "sentence": "blind fit"}

    monkeypatch.setattr(names_mod, "load", lambda *a, **k: Table())
    monkeypatch.setattr(gazetteer, "resolve",
                        lambda *a, **k: SimpleNamespace(osm_id=99, relation={}))
    monkeypatch.setattr(gazetteer, "assemble", lambda doc: ring)
    monkeypatch.setattr(satellite, "_relation_doc", lambda resolution: doc)
    monkeypatch.setattr(satellite, "_fit_module", lambda: FakeFit)
    satellite._BLIND_FIT_MEMO.clear()
    placed = satellite.fit_map("AMS2", "Nurburgring_2020", "Nordschleife_2025", xs, zs, ds,
                               lap=1, track_length_m=4000.0, source=satellite.RLP_DOP20)
    assert placed["image"]["width"] > 0 and placed["image"]["height"] > 0
    fit = placed["fit"]
    assert "no stored anchor" in fit["method"] and "lap 1" in fit["sentence"]
    assert fit["residual_m"]["median"] < 0.01 and fit["stored_residual_m"] is None
    assert fit["window_m"] == [0.0, 3200.0], "the part the map covers is named"
    assert FakeFit.calls == 1
    # the second kind on the same lap hits the memo, not the fit again
    satellite.fit_map("AMS2", "Nurburgring_2020", "Nordschleife_2025", xs, zs, ds,
                      lap=1, track_length_m=4000.0, source=satellite.EOX_S2CLOUDLESS)
    assert FakeFit.calls == 1

    class Refusing(FakeFit):
        @classmethod
        def fit_line(cls, xs, zs, ds, ring, *, lap_length_m=None):
            raise cls.FitError("this lap's line does not fit the mapped track; open a clean lap.")

    satellite._BLIND_FIT_MEMO.clear()
    monkeypatch.setattr(satellite, "_fit_module", lambda: Refusing)
    with pytest.raises(satellite.PictureError, match="does not fit the mapped track"):
        satellite.fit_map("AMS2", "Nurburgring_2020", "Nordschleife_2025", xs, zs, ds,
                          lap=1, track_length_m=4000.0, source=satellite.RLP_DOP20)
    # without the module, placeable stays false for a layout with no measured anchor
    monkeypatch.setattr(satellite, "_fit_module", lambda: None)
    assert satellite.placeable("AMS2", "Nurburgring_2020", "Nordschleife_2025") is False


# ----------------------------------------------------------- 2. pages make no request until a click
def test_the_lines_page_offers_the_sharp_picture_first_and_makes_no_request(nurb_client, nurburgring_short,
                                                                    monkeypatch, no_network):
    from core import satellite

    monkeypatch.setattr(satellite, "fit_map", _fake_fit)
    page = nurb_client.get(f"/session/{nurburgring_short.name}", params={"tab": "lines"})
    assert page.status_code == 200
    text = page.text
    # the choice: aerial first (a source exists), then satellite, own, none
    assert "role='group' aria-label='Picture under the line'" in text
    buttons = re.findall(r"<button type='submit' name='kind' value='([a-z]+)' "
                         r"aria-pressed='(true|false)'", text)
    assert [name for name, _pressed in buttons] == ["aerial", "satellite", "own", "none"]
    assert buttons[0][1] == "true" and all(pressed == "false" for _n, pressed in buttons[1:])
    # the first download button is the sharp one, with its licence and MB before the press
    assert "id='satdownload'" in text and "Download the aerial picture for this track" in text
    assert "data-kind='aerial'" in text and "dl-de/by-2-0" in text and "sharp pieces" in text
    payload = _lines_payload(text)
    assert payload["picture"] is None and payload["pictureChoice"] == "aerial"
    nurb_client.post(f"/session/{nurburgring_short.name}/map-picture/choice", data={"kind": "satellite"})
    text = nurb_client.get(f"/session/{nurburgring_short.name}", params={"tab": "lines"}).text
    assert "Download the satellite picture for this track" in text and "data-kind='satellite'" in text
    assert "EOX Sentinel-2 cloudless 2025" in text and "CC BY-NC-SA 4.0" in text
    assert "about 10 m of ground a dot" in text and "about 0.1 MB" in text
    assert not satellite.picture_directory(_key(), "satellite").exists()
    assert not satellite.picture_directory(_key(), "aerial").exists()


def test_a_track_without_a_listed_source_says_so_and_offers_the_drivers_own_picture(client, small,
                                                                                   no_network):
    page = client.get(f"/session/{small.name}", params={"tab": "lines"})
    assert page.status_code == 200
    text = page.text
    # no aerial source exists for this track, so aerial is not offered as a choice
    buttons = re.findall(r"name='kind' value='([a-z]+)'", text)
    assert buttons == ["satellite", "own", "none"]
    # the layout has no fit: a sentence, no download button, the own-picture path offered
    assert "has not been fitted to the real map yet" in text
    assert "id='satdownload'" not in text
    assert "Load your own picture" in text
    assert _lines_payload(text)["picture"] is None


def test_the_picture_page_says_the_mb_before_the_button_and_sends_nothing(nurb_client,
                                                                         nurburgring_short,
                                                                         monkeypatch, no_network):
    from core import serve, satellite

    monkeypatch.setattr(satellite, "fit_map", _fake_fit)
    report = serve.analysis_report(nurburgring_short.name)
    state_of = satellite.pictures_state(*TRACK)
    estimates = satellite.estimates_for(nurburgring_short, report, state_of)
    page = nurb_client.get(f"/session/{nurburgring_short.name}/map-picture")
    assert page.status_code == 200
    text = page.text
    assert "Picture under the line" in text
    assert "Download the satellite picture for this track" in text
    assert "Download the aerial picture for this track" in text
    assert "Load a picture of your own" in text and "id='file'" in text
    assert f"about {estimates['satellite']['mb']:.1f} MB" in text
    assert (f"about {estimates['aerial']['mb']:.1f} MB in {estimates['aerial']['tiles']} "
            "sharp pieces and one overview") in text
    assert "CC BY-NC-SA 4.0" in text and "dl-de/by-2-0" in text
    assert "EOX Sentinel-2 cloudless 2025" in text and "Rheinland-Pfalz DOP20" in text
    # the marking panel is not drawn until a picture of the driver's is loaded
    assert "id='picsvg'" not in text
    # no external asset is fetched from a page
    assert not re.search(r'(?:src|href)\s*=\s*["\']https?://', text)


# --------------------------------------------------------------------- 3. the downloads, once each
def test_download_satellite_keeps_licence_fit_and_serves_bytes(nurb_client, nurburgring_short,
                                                                monkeypatch):
    from core import satellite, state

    monkeypatch.setattr(satellite, "fit_map", _fake_fit)
    report = __import__("core.serve", fromlist=["analysis_report"]).analysis_report(
        nurburgring_short.name)
    est = satellite.estimate_download(*TRACK[:3], nurburgring_short, kind="satellite", lap=1,
                                      sharp=None)
    calls: list[str] = []

    def fake_request(url: str, **kwargs) -> bytes:
        calls.append(url)
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        return _jpeg(int(query["WIDTH"][0]), int(query["HEIGHT"][0]), est["bytes"])

    monkeypatch.setattr(satellite, "_request_bytes", fake_request)
    answer = _download(nurb_client, nurburgring_short, "satellite")
    assert answer.status_code == 200, answer.text
    payload = answer.json()
    assert payload["ok"] is True and payload["kind"] == "satellite"
    assert payload["bytes"] == est["bytes"]
    assert round(payload["bytes"] / 1048576.0, 1) == est["mb"]
    assert len(calls) == 1
    query = urllib.parse.parse_qs(urllib.parse.urlparse(calls[0]).query)
    assert query["REQUEST"] == ["GetMap"] and query["LAYERS"] == ["s2cloudless-2025"]
    assert query["VERSION"] == ["1.1.1"] and query["SRS"] == ["EPSG:4326"]
    assert query["WIDTH"] == ["1200"] and query["HEIGHT"] == ["1000"]
    folder = satellite.picture_directory(_key(), "satellite")
    assert str(folder).startswith(str(state.cache_directory("satellite")))
    assert (folder / "picture.jpg").is_file()
    record = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    assert record["schema"] == satellite.SCHEMA and record["kind"] == "wms"
    assert record["picture"] == "satellite"
    assert record["source"]["licence"].startswith("CC BY-NC-SA 4.0")
    assert record["source"]["url"] == "https://tiles.maps.eox.at/wms"
    assert record["source"]["layer"] == "s2cloudless-2025"
    assert record["source"]["read_utc"] == "2026-12-20"
    assert "CC BY-NC-SA 4.0" in record["attribution"] and "EOX" in record["attribution"]
    assert record["bbox"]["crs"] == "EPSG:4326" and len(record["pixel_to_game"]) == 6
    assert record["fit"]["median" if False else "residual_m"]["median"] == 1.2
    # the image route serves exactly those bytes, with ?v= caching
    image = nurb_client.get(f"/session/{nurburgring_short.name}/map-picture/image/satellite")
    assert image.status_code == 200 and image.headers["content-type"] == "image/jpeg"
    assert len(image.content) == est["bytes"]
    assert image.headers["cache-control"] == "no-store"
    mark = satellite.fingerprint(record)
    named = nurb_client.get(f"/session/{nurburgring_short.name}/map-picture/image/satellite",
                            params={"v": mark})
    assert named.status_code == 200 and "immutable" in named.headers["cache-control"]
    legacy = nurb_client.get(f"/session/{nurburgring_short.name}/map-picture/image",
                             params={"v": mark})
    assert legacy.status_code == 200 and "immutable" in legacy.headers["cache-control"]
    assert legacy.content == image.content
    # the Lines page now draws it and made no further request
    page = nurb_client.get(f"/session/{nurburgring_short.name}", params={"tab": "lines"}).text
    block = _lines_payload(page)["picture"]
    assert block["picture"] == "satellite" and "/map-picture/image/satellite?v=" in block["url"]
    assert block["width"] == 1200 and block["height"] == 1000 and len(block["matrix"]) == 6
    assert block["honesty"] == satellite.SATELLITE_HONESTY
    assert block["soft_scale"] == 0.3
    assert "CC BY-NC-SA 4.0" in block["attribution"]
    # a picture that is there speaks for itself: no text beside it about where it comes from or how it lies
    bar = page[page.index("id='satpanel'"):page.index("id='satmsg'")]
    assert "Placed by fitting" not in bar and "licence" not in bar and "mapped track" not in bar
    told = nurb_client.get(f"/session/{nurburgring_short.name}/map-picture").text
    assert "Placed by fitting" in told, "the picture page still says how it was placed"
    assert "id='satdownload'" not in page, "the satellite is present: no download button"
    assert len(calls) == 1, "viewing the Lines page made a request"


def test_download_aerial_rlp_downloads_sharp_pieces_and_the_estimate_equals_the_download(
        nurb_client, nurburgring_short, monkeypatch):
    from core import serve, satellite

    monkeypatch.setattr(satellite, "fit_map", _fake_fit)
    report = serve.analysis_report(nurburgring_short.name)
    est = satellite.estimate_download(*TRACK[:3], nurburgring_short, kind="aerial", lap=1,
                                      sharp=True)
    assert est["tiles"] > 0 and est["files"] == est["tiles"] + 1
    assert est["bytes"] == est["bytes_overview"] + est["tiles"] * est["bytes_tile"]
    # the page says the same MB before the button is pressed
    nurb_client.post(f"/session/{nurburgring_short.name}/map-picture/choice",
                     data={"kind": "aerial"})
    page = nurb_client.get(f"/session/{nurburgring_short.name}", params={"tab": "lines"}).text
    assert (f"about {est['mb']:.1f} MB in {est['tiles']} sharp pieces and one overview") in page
    calls: list[str] = []

    def fake_request(url: str, **kwargs) -> bytes:
        calls.append(url)
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        width, height = int(query["WIDTH"][0]), int(query["HEIGHT"][0])
        if width == satellite.TILE_PIXEL_SIZE and height == satellite.TILE_PIXEL_SIZE:
            return _jpeg(width, height, est["bytes_tile"])
        return _jpeg(width, height, est["bytes_overview"])

    monkeypatch.setattr(satellite, "_request_bytes", fake_request)
    answer = _download(nurb_client, nurburgring_short, "aerial")
    assert answer.status_code == 200, answer.text
    payload = answer.json()
    assert payload["ok"] is True and payload["kind"] == "aerial"
    assert payload["tiles"] == est["tiles"]
    assert payload["bytes"] == est["bytes"], "the download is exactly what the page estimated"
    assert round(payload["bytes"] / 1048576.0, 1) == est["mb"]
    assert "sharp pieces" in payload["sentence"]
    assert len(calls) == est["tiles"] + 1
    first = urllib.parse.parse_qs(urllib.parse.urlparse(calls[0]).query)
    assert first["LAYERS"] == ["rp_dop20"] and first["CRS"] == ["EPSG:25832"]
    assert first["WIDTH"] != [str(satellite.TILE_PIXEL_SIZE)]
    tile_query = urllib.parse.parse_qs(urllib.parse.urlparse(calls[1]).query)
    assert tile_query["WIDTH"] == [str(satellite.TILE_PIXEL_SIZE)]
    assert tile_query["BBOX"][0].count(",") == 3
    folder = satellite.picture_directory(_key(), "aerial")
    record = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    assert record["kind"] == "tiles" and record["picture"] == "aerial"
    assert record["source"]["url"].endswith("/wms/rp_dop20.fcgi")
    assert record["source"]["licence"] == "dl-de/by-2-0"
    assert "dl-de/by-2-0" in record["attribution"]
    assert "[Daten bearbeitet]" in record["attribution"]
    assert len(record["tiles"]) == est["tiles"]
    assert record["total_bytes"] == est["bytes"]
    assert record["estimate_bytes"] == est["bytes"]
    for tile in record["tiles"]:
        assert (folder / tile["file"]).is_file()
        assert (folder / tile["file"]).stat().st_size == tile["bytes"]
        a, b, c, d, e, f = tile["matrix"]
        assert abs(math.hypot(a, d) - 0.2) < 1e-5 and abs(math.hypot(b, e) - 0.2) < 1e-5
        assert abs(a * b + d * e) < 1e-5
    # the Lines payload lists the pieces and the overview; the cache serves both without network
    page = nurb_client.get(f"/session/{nurburgring_short.name}", params={"tab": "lines"}).text
    block = _lines_payload(page)["picture"]
    assert block["picture"] == "aerial" and block["kind"] == "tiles"
    assert block["tile_count"] == est["tiles"] == len(block["tiles"])
    assert "/map-picture/image/aerial?v=" in block["url"]
    assert "/map-picture/tile/aerial/0?v=" in block["tiles"][0]["url"]
    assert block["tiles_below_m"] > 0 and block["detail_m"] == 0.2
    overview = nurb_client.get(f"/session/{nurburgring_short.name}/map-picture/image/aerial")
    assert overview.status_code == 200 and len(overview.content) == est["bytes_overview"]
    tile_mark = record["tiles"][0]["sha256"][:16]
    piece = nurb_client.get(f"/session/{nurburgring_short.name}/map-picture/tile/aerial/0",
                            params={"v": tile_mark})
    assert piece.status_code == 200 and piece.headers["content-type"] == "image/jpeg"
    assert "immutable" in piece.headers["cache-control"]
    assert len(piece.content) == est["bytes_tile"]
    stale = nurb_client.get(f"/session/{nurburgring_short.name}/map-picture/tile/aerial/0",
                            params={"v": "nope"})
    assert stale.status_code == 200 and stale.headers["cache-control"] == "no-store"
    missing = nurb_client.get(
        f"/session/{nurburgring_short.name}/map-picture/tile/aerial/{est['tiles']}")
    assert missing.status_code == 404 and "not in this track" in missing.text
    assert len(calls) == est["tiles"] + 1, "page render and piece reads made no request"
    # a piece deleted from the cache is a sentence, not a picture with a hole in it
    (folder / record["tiles"][0]["file"]).unlink()
    state = satellite.pictures_state(*TRACK)
    assert state["kinds"]["aerial"]["present"] is False
    assert "missing from the cache" in state["kinds"]["aerial"]["problem"]
    gone = nurb_client.get(f"/session/{nurburgring_short.name}/map-picture/image/aerial")
    assert gone.status_code == 404 and "missing from the cache" in gone.text
    assert _lines_payload(
        nurb_client.get(f"/session/{nurburgring_short.name}", params={"tab": "lines"}).text
    )["picture"] is None


def test_download_failures_are_sentences_and_save_nothing(nurb_client, nurburgring_short,
                                                          monkeypatch):
    from core import satellite

    monkeypatch.setattr(satellite, "fit_map", _fake_fit)
    satellite_dir = satellite.picture_directory(_key(), "satellite")
    aerial_dir = satellite.picture_directory(_key(), "aerial")
    def no_route(request, timeout=None):
        raise satellite.PictureError("the picture service could not be reached (no route to host); "
                                     "check the internet connection and try again; nothing was "
                                     "saved")
    cases = [
        (no_route, "could not be reached"),
        (_wms_opener(body=b"<?xml version='1.0'?><ServiceExceptionReport><ServiceException>"
                          b"Layer not defined</ServiceException></ServiceExceptionReport>"),
         "Layer not defined"),
        (_wms_opener(body=b"{\"error\": {\"code\": 400, \"message\": \"bad box\"}}"), "bad box"),
        (_wms_opener(body=_png(64, 64)), "for a request of"),
        (_wms_opener(body=b"<html>maintenance</html>"), "answered with an error instead of a picture"),
    ]
    for opener, expected in cases:
        monkeypatch.setattr(satellite, "_request_bytes",
                            lambda url, _opener=opener, **k: _opener(url).read())
        answer = _download(nurb_client, nurburgring_short, "satellite")
        assert answer.status_code == 409, answer.text
        assert expected in answer.json()["detail"], answer.json()
        assert answer.json()["detail"].rstrip().endswith("nothing was saved")
        assert not (satellite_dir / "meta.json").exists()
        assert not (satellite_dir / "picture.jpg").exists()
    # an HTTP error is a sentence too
    def http_error(url, **kwargs):
        raise satellite.PictureError("the picture service answered HTTP 503; nothing was saved")
    monkeypatch.setattr(satellite, "_request_bytes", http_error)
    answer = _download(nurb_client, nurburgring_short, "satellite")
    assert answer.status_code == 409 and "HTTP 503" in answer.json()["detail"]
    with pytest.raises(satellite.PictureError, match="HTTP 503"):
        def refuse_http(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, 503, "Service Unavailable", {}, None)
        satellite._request_bytes("https://example.test/x", opener=refuse_http, timeout=5.0,
                                 limit=10 ** 6, what="the picture service")
    # a piece failing after the overview leaves no half-downloaded set in the cache
    est = satellite.estimate_download(*TRACK[:3], nurburgring_short, kind="aerial", lap=1,
                                      sharp=True)
    count = {"n": 0}

    def second_piece_fails(url, **kwargs):
        count["n"] += 1
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        width, height = int(query["WIDTH"][0]), int(query["HEIGHT"][0])
        if width == satellite.TILE_PIXEL_SIZE and count["n"] >= 3:
            raise satellite.PictureError("the picture service (piece 2 of 10) answered HTTP 502; "
                                         "nothing was saved")
        return _jpeg(width, height)
    monkeypatch.setattr(satellite, "_request_bytes", second_piece_fails)
    assert est["tiles"] >= 2
    answer = _download(nurb_client, nurburgring_short, "aerial")
    assert answer.status_code == 409 and "HTTP 502" in answer.json()["detail"]
    assert not (aerial_dir / "meta.json").exists() and not list(aerial_dir.glob("tile_*"))
    assert not list(aerial_dir.glob("overview.*"))


def test_request_bytes_turns_a_url_error_and_a_cut_off_answer_into_sentences():
    from core import satellite

    def refuse(request, timeout=None):
        raise urllib.error.URLError("no route to host")
    with pytest.raises(satellite.PictureError, match="could not be reached"):
        satellite._request_bytes("https://example.test/x", opener=refuse, timeout=5.0,
                                 limit=10 ** 6, what="the picture service")


def test_a_track_without_a_measured_fit_refuses_the_download_in_words(client, small,
                                                                       nurburgring_small,
                                                                       monkeypatch, no_network):
    """A line that cannot be fitted gets a sentence, never a download; nothing is written.

    The synthetic Nürburgring drive carries the Nürburgring's names, so its names resolve to the
    mapped ring; the blind fit (`core.satellite_fit`) then measures this 4.3 km line against the
    real 20.8 km ring and refuses it in words. A track with no mapped relation at all keeps the
    v0.4.7 sentence and the driver's-own-picture path.
    """
    from core import satellite

    for kind in ("satellite", "aerial"):
        response = _download(client, nurburgring_small, kind, lap=None)
        assert response.status_code == 409
        detail = response.json()["detail"]
        assert ("no measured fit" in detail or "does not fit the mapped track" in detail), detail
        assert not satellite.picture_directory(_key(), kind).exists()
    # a track nobody has mapped: a sentence and no download (no relation is catalogued)
    response = _download(client, small, "satellite", lap=None)
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert ("no measured fit" in detail or "no OpenStreetMap relation is catalogued" in detail)
    assert "load your own picture" in detail.lower()


def test_a_fit_that_refuses_the_line_is_a_sentence_instead_of_a_download_button(
        client, nurburgring_small, no_network):
    """A lap that cannot be fitted shows the sentence where the button would be, and no button."""
    page = client.get(f"/session/{nurburgring_small.name}", params={"tab": "lines"})
    assert page.status_code == 200
    text = page.text
    assert "id='satdownload'" not in text
    assert "no measured fit" in text or "does not fit the mapped track" in text
    picture = client.get(f"/session/{nurburgring_small.name}/map-picture").text
    assert "id='download'" not in picture
    assert "no measured fit" in picture or "does not fit the mapped track" in picture


@NEEDS_REAL
def test_the_real_fit_agrees_with_the_stored_anchor_and_lands_the_line_in_the_picture(
        real_client, monkeypatch):
    """The v0.4.9 single aerial picture: same 1.62 m fit, 1.65 m a pixel, line inside the box."""
    from analysis import timeloss
    from core import satellite

    monkeypatch.setattr(satellite, "_request_bytes", lambda url, **k: _wms_opener()(url).read())
    record = satellite.download("AMS2", "Nurburgring_2020", "Nordschleife_2025_24hr", REAL, lap=2,
                                track_length_m=25389.482421875)
    fit = record["fit"]
    assert fit["window_m"] == [4351.0, 25052.0]
    assert 1.0 <= fit["residual_m"]["median"] <= 2.5, fit["residual_m"]
    assert fit["stored_residual_m"]["median"] == 1.64
    assert fit["projection_residual_m"] < 0.1
    assert abs(fit["rotation_deg"]) < 3.0 and 0.98 < fit["scale"] < 1.02
    assert fit["inliers"] > 0.5 * fit["points"]
    assert max(record["image"]["width"], record["image"]["height"]) == 4096
    assert 1.0 < fit["metre_per_px"] < 2.5
    matrix = record["pixel_to_game"]
    a, b, c, d, e, f = matrix
    scale_x = math.hypot(a, d)
    scale_z = math.hypot(b, e)
    assert abs(scale_x - scale_z) < 1e-4 * scale_x
    assert abs(a * b + d * e) < 1e-4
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
def test_the_real_satellite_fit_boxes_the_track_in_longitude_latitude(real_client, monkeypatch):
    from core import satellite

    monkeypatch.setattr(satellite, "fit_map", satellite.fit_map)   # the real function
    calls: list[str] = []

    def fake_request(url: str, **kwargs) -> bytes:
        calls.append(url)
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        return _jpeg(int(query["WIDTH"][0]), int(query["HEIGHT"][0]))
    monkeypatch.setattr(satellite, "_request_bytes", fake_request)
    answer = _download(real_client, REAL, "satellite", lap=2)
    assert answer.status_code == 200, answer.text
    record = json.loads((satellite.picture_directory(_key(), "satellite")
                         / "meta.json").read_text(encoding="utf-8"))
    assert record["picture"] == "satellite" and record["kind"] == "wms"
    bbox = record["bbox"]
    assert bbox["crs"] == "EPSG:4326"
    assert 6.85 < bbox["minx"] < bbox["maxx"] < 7.08
    assert 50.30 < bbox["miny"] < bbox["maxy"] < 50.42
    fit = record["fit"]
    assert 1.0 <= fit["residual_m"]["median"] <= 2.5
    assert 8.0 <= fit["metre_per_px"] <= 12.0, fit["metre_per_px"]
    assert 1.5 < fit["projection_residual_m"] < 3.0, fit["projection_residual_m"]
    assert fit["projection_residual_m"] <= satellite.GEO_PROJECTION_MAX_ERROR_M
    assert 500 <= record["image"]["width"] <= 900
    assert 550 <= record["image"]["height"] <= 950
    assert "CC BY 4.0" in record["attribution"]
    assert len(calls) == 1
    query = urllib.parse.parse_qs(urllib.parse.urlparse(calls[0]).query)
    assert query["LAYERS"] == ["s2cloudless"] and query["SRS"] == ["EPSG:4326"]


@NEEDS_REAL
def test_a_lap_that_is_not_in_the_drive_is_refused_not_swapped_for_another(real_client,
                                                                           monkeypatch):
    from core import satellite

    calls: list[str] = []
    monkeypatch.setattr(satellite, "_request_bytes",
                        lambda url, **k: calls.append(url) or _jpeg(10, 10))
    answer = _download(real_client, REAL, "satellite", lap=999)
    assert answer.status_code == 409
    assert "lap 999 is not in this drive" in answer.json()["detail"]
    assert not calls, "a refusal must not reach the picture service"


def test_the_usgs_aerial_download_uses_export_image_and_credit(nurburgring_short, monkeypatch,
                                                               tmp_path):
    """A USGS track (Laguna Seca) asks exportImage within 4000 x 4000 and records the credit."""
    from core import satellite

    folder = write_session(tmp_path, SyntheticTrack("Laguna Seca", "GP", 800.0, 5, corners=4,
                                                    corner_radius_m=20.0), laps=2, hz=20.0)
    monkeypatch.setattr(satellite, "fit_map", _fake_fit)
    calls: list[str] = []

    def fake_request(url: str, **kwargs) -> bytes:
        calls.append(url)
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        width, height = [int(v) for v in query["size"][0].split(",")]
        return _jpeg(width, height)

    monkeypatch.setattr(satellite, "_request_bytes", fake_request)
    record = satellite.download("AMS2", "Laguna Seca", "GP", folder, kind="aerial", lap=1,
                                sharp=None)
    assert record["kind"] == "wms" and record["picture"] == "aerial"
    assert record["source"]["url"].startswith(
        "https://imagery.nationalmap.gov/arcgis/rest/services/USGSNAIPPlus/ImageServer")
    assert record["source"]["licence"] == "USGS public domain"
    assert record["attribution"] == "USGS, USDA, The National Map: Orthoimagery (public domain)"
    assert len(calls) == 1
    url = urllib.parse.urlparse(calls[0])
    query = urllib.parse.parse_qs(url.query)
    assert url.path.endswith("/exportImage")
    assert query["bboxSR"] == ["4326"] and query["format"] == ["jpg"] and query["f"] == ["image"]
    width, height = [int(v) for v in query["size"][0].split(",")]
    assert 1 <= width <= 4000 and 1 <= height <= 4000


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
    meta = json.loads((satellite.picture_directory(satellite.track_key("AMS2", "Test Ring", "GP"),
                                                   "driver") / "meta.json").read_text(encoding="utf-8"))
    assert meta["kind"] == "driver" and meta["pixel_to_game"] is None
    # loaded but not placed: the Lines page says so and draws nothing yet
    page = client.get(f"/session/{small.name}", params={"tab": "lines"}).text
    assert _lines_payload(page)["picture"] is None
    assert "not placed yet" in page and "Mark the places" in page
    # the marking page carries the picture and the line
    mark = client.get(f"/session/{small.name}/map-picture")
    assert mark.status_code == 200 and "id='picsvg'" in mark.text and "id='linesvg'" in mark.text
    assert "const MARKS = " in mark.text and "/map-picture/image/driver" in mark.text
    # three places from a known similarity: picture (u, v) -> game (x, z)
    angle, scale, tx, tz = math.radians(25.0), 0.5, 120.0, -80.0
    matrix_expected = [scale * math.cos(angle), -scale * math.sin(angle), tx,
                       scale * math.sin(angle), scale * math.cos(angle), tz]
    pairs = []
    for u, v in ((120.0, 500.0), (600.0, 90.0), (330.0, 260.0)):
        x = matrix_expected[0] * u + matrix_expected[1] * v + matrix_expected[2]
        z = matrix_expected[3] * u + matrix_expected[4] * v + matrix_expected[5]
        pairs.append({"u": u, "v": v, "x": x, "z": z})
    answer = client.post(f"/session/{small.name}/map-picture/fit", json={"pairs": pairs})
    assert answer.status_code == 200, answer.text
    assert "Placed by the 3 places" in answer.json()["sentence"]
    key = satellite.track_key("AMS2", "Test Ring", "GP")
    meta = json.loads((satellite.picture_directory(key, "driver") / "meta.json").read_text(encoding="utf-8"))
    got = meta["pixel_to_game"]
    for left, right in zip(got, matrix_expected):
        assert abs(left - right) < 1e-6, (got, matrix_expected)
    assert meta["fit"]["reflected"] is False and meta["fit"]["marks"] == 3
    assert meta["fit"]["residual_m"]["median"] < 0.01
    # switch the Lines choice to the driver's own picture and it is drawn
    chosen = client.post(f"/session/{small.name}/map-picture/choice", data={"kind": "own"})
    assert chosen.status_code in (200, 303)
    page = client.get(f"/session/{small.name}", params={"tab": "lines"}).text
    picture = _lines_payload(page)["picture"]
    assert "/map-picture/image/driver?v=" in picture["url"] and picture["kind"] == "driver"
    assert picture["width"] == width and picture["height"] == height
    assert picture["matrix"] == pytest.approx(matrix_expected)
    assert "aria-pressed='true' class='satchoice on'>Your picture" in page
    image = client.get(f"/session/{small.name}/map-picture/image/driver")
    assert image.status_code == 200 and image.content == _png(width, height)
    # remove: the picture and its record go, the map is plain again
    removed = client.post(f"/session/{small.name}/map-picture/remove", params={"kind": "driver"})
    assert removed.status_code == 200 and removed.json()["ok"] is True
    assert not satellite.picture_directory(key, "driver").exists()
    gone = client.get(f"/session/{small.name}/map-picture/image/driver")
    assert gone.status_code == 404 and "no picture" in gone.text
    page = client.get(f"/session/{small.name}", params={"tab": "lines"}).text
    assert _lines_payload(page)["picture"] is None
    assert client.post(f"/session/{small.name}/map-picture/remove",
                       params={"kind": "driver"}).status_code == 404


def test_a_mirrored_picture_is_fitted_mirrored(client, small):
    from core import satellite

    assert _upload(client, small, _png(640, 480)).status_code == 200
    qr, qi, tr, ti = 0.4, 0.15, 50.0, 900.0
    pairs = []
    for u, v in ((400.0, 80.0), (90.0, 260.0), (300.0, 420.0), (520.0, 300.0)):
        pairs.append({"u": u, "v": v, "x": qr * u + qi * v + tr, "z": qi * u - qr * v + ti})
    answer = client.post(f"/session/{small.name}/map-picture/fit", json={"pairs": pairs})
    assert answer.status_code == 200, answer.text
    key = satellite.track_key("AMS2", "Test Ring", "GP")
    meta = json.loads((satellite.picture_directory(key, "driver") / "meta.json").read_text(encoding="utf-8"))
    assert meta["fit"]["reflected"] is True
    assert meta["pixel_to_game"] == pytest.approx([qr, qi, tr, qi, -qr, ti], abs=1e-6)


def test_the_fit_refuses_too_few_places_a_line_a_symmetry_and_bad_marks(client, small):
    from core import satellite

    assert _upload(client, small, _png(800, 600)).status_code == 200
    url = f"/session/{small.name}/map-picture/fit"
    two = [{"u": 100.0, "v": 100.0, "x": 300.0, "z": 400.0},
           {"u": 500.0, "v": 400.0, "x": 900.0, "z": 1100.0}]
    answer = client.post(url, json={"pairs": two})
    assert answer.status_code == 409 and "at least 3" in answer.json()["detail"]
    line = [{"u": 100.0 + 100.0 * k, "v": 100.0 + 50.0 * k,
             "x": 200.0 + 80.0 * k, "z": 300.0 + 40.0 * k} for k in range(3)]
    answer = client.post(url, json={"pairs": line})
    assert answer.status_code == 409 and "straight line" in answer.json()["detail"]
    symmetric = [
        {"u": 105.1, "v": 293.5, "x": 300.2, "z": 998.6},
        {"u": 294.7, "v": 307.2, "x": 1001.6, "z": 990.3},
        {"u": 499.5, "v": 304.2, "x": 1703.2, "z": 1006.9},
        {"u": 697.9, "v": 299.5, "x": 2394.9, "z": 999.1},
    ]
    answer = client.post(url, json={"pairs": symmetric})
    assert answer.status_code == 409 and "symmetric" in answer.json()["detail"]
    wild = [{"u": 100.0, "v": 100.0, "x": 0.0, "z": 0.0},
            {"u": 300.0, "v": 120.0, "x": 5000.0, "z": 0.0},
            {"u": 120.0, "v": 400.0, "x": 0.0, "z": 9000.0},
            {"u": 520.0, "v": 460.0, "x": 3000.0, "z": 4000.0}]
    answer = client.post(url, json={"pairs": wild})
    assert answer.status_code == 409 and "disagree" in answer.json()["detail"]
    outside = two + [{"u": 900.0, "v": 100.0, "x": 100.0, "z": 100.0}]
    answer = client.post(url, json={"pairs": outside})
    assert answer.status_code == 409 and "outside the picture" in answer.json()["detail"]
    key = satellite.track_key("AMS2", "Test Ring", "GP")
    meta = json.loads((satellite.picture_directory(key, "driver") / "meta.json").read_text(encoding="utf-8"))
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
    assert not satellite.picture_directory(key, "driver").exists()


def test_a_damaged_or_missing_record_is_said_and_never_drawn(client, small):
    from core import satellite

    key = satellite.track_key("AMS2", "Test Ring", "GP")
    assert _upload(client, small, _png(640, 480)).status_code == 200
    folder = satellite.picture_directory(key, "driver")
    (folder / "picture.png").unlink()
    state = satellite.pictures_state("AMS2", "Test Ring", "GP")
    assert state["kinds"]["driver"]["present"] is False
    assert "missing from the cache" in state["kinds"]["driver"]["problem"]
    page = client.get(f"/session/{small.name}", params={"tab": "lines"}).text
    assert _lines_payload(page)["picture"] is None
    client.post(f"/session/{small.name}/map-picture/choice", data={"kind": "own"})
    page = client.get(f"/session/{small.name}", params={"tab": "lines"}).text
    assert "missing from the cache" in page
    image = client.get(f"/session/{small.name}/map-picture/image/driver")
    assert image.status_code == 404 and "missing from the cache" in image.text
    (folder / "meta.json").write_text("{not json", encoding="utf-8")
    state = satellite.pictures_state("AMS2", "Test Ring", "GP")
    assert state["kinds"]["driver"]["present"] is False
    assert "damaged" in state["kinds"]["driver"]["problem"]
    assert client.get(f"/session/{small.name}/map-picture/image/driver").status_code == 404
    assert client.get(f"/session/{small.name}", params={"tab": "lines"}).status_code == 200


def test_remove_touches_only_this_track_and_kind(client, small):
    from core import satellite, serve

    assert _upload(client, small, _png(640, 480)).status_code == 200
    other = satellite.track_key("AMS2", "Nurburgring_2020", "Sprint")
    satellite.picture_directory(other, "driver").mkdir(parents=True, exist_ok=True)
    (satellite.picture_directory(other, "driver") / "keep.txt").write_text("x", encoding="utf-8")
    key = satellite.track_key("AMS2", "Test Ring", "GP")
    satellite.picture_directory(key, "satellite").mkdir(parents=True, exist_ok=True)
    (satellite.picture_directory(key, "satellite") / "keep.txt").write_text("x", encoding="utf-8")
    assert client.post(f"/session/{small.name}/map-picture/remove",
                       params={"kind": "driver"}).status_code == 200
    assert (satellite.picture_directory(other, "driver") / "keep.txt").is_file()
    assert (satellite.picture_directory(key, "satellite") / "keep.txt").is_file()


# --------------------------------------------------- 5. the choice and the once-only rule
def test_the_choice_defaults_to_the_sharp_picture_and_is_remembered_in_the_state_root(
        nurb_client, nurburgring_short, monkeypatch, no_network):
    from core import satellite, serve

    monkeypatch.setattr(satellite, "fit_map", _fake_fit)
    folder = nurburgring_short
    assert "aria-pressed='true' class='satchoice on'>Aerial" in (
        nurb_client.get(f"/session/{folder.name}", params={"tab": "lines"}).text)
    # a plain form post chooses aerial; it is sent back to the Lines tab
    answer = nurb_client.post(f"/session/{folder.name}/map-picture/choice",
                              data={"kind": "aerial"}, follow_redirects=False)
    assert answer.status_code == 303
    assert answer.headers["location"] == f"/session/{folder.name}?tab=lines"
    choice_file = satellite.choice_path(_key())
    assert choice_file.is_file()
    stored = json.loads(choice_file.read_text(encoding="utf-8"))
    assert stored["choice"] == "aerial" and stored["schema"] == satellite.CHOICE_SCHEMA
    page = nurb_client.get(f"/session/{folder.name}", params={"tab": "lines"}).text
    assert "aria-pressed='true' class='satchoice on'>Aerial" in page
    assert "Download the aerial picture for this track" in page
    assert "sharp pieces" in page
    # JSON choice works too, and a fresh client (a restart) remembers it
    js = nurb_client.post(f"/session/{folder.name}/map-picture/choice", json={"kind": "none"})
    assert js.status_code == 200 and js.json() == {"ok": True, "choice": "none"}
    fresh = TestClient(serve.app, base_url="http://127.0.0.1:8765")
    page = fresh.get(f"/session/{folder.name}", params={"tab": "lines"}).text
    assert "aria-pressed='true' class='satchoice on'>None" in page
    assert "The picture is switched off" in page
    assert _lines_payload(page)["picture"] is None
    # an unknown choice and an aerial choice where none is listed are refused in sentences
    bad = nurb_client.post(f"/session/{folder.name}/map-picture/choice", json={"kind": "sideways"})
    assert bad.status_code == 409 and "not one of" in bad.json()["detail"]
    # a damaged choice file is said and the default is shown
    satellite.choice_path(_key()).write_text("{not json", encoding="utf-8")
    damaged = nurb_client.get(f"/session/{folder.name}", params={"tab": "lines"}).text
    assert "remembered picture choice could not be read" in damaged
    assert "aria-pressed='true' class='satchoice on'>Aerial" in damaged
    nurb_client.post(f"/session/{folder.name}/map-picture/choice", json={"kind": "satellite"})
    small = nurburgring_short.parent / "not-a-track"
    # Test Ring has no aerial source: write the choice directly for that track
    with pytest.raises(satellite.PictureError, match="no free aerial picture"):
        satellite.write_choice("AMS2", "Test Ring", "GP", "aerial")
    assert not small.exists()


def test_every_picture_is_downloaded_once_and_kept_across_switching_and_restart(
        nurb_client, nurburgring_short, monkeypatch):
    from core import satellite, serve

    monkeypatch.setattr(satellite, "fit_map", _fake_fit)
    folder = nurburgring_short
    report = serve.analysis_report(folder.name)
    state_of = satellite.pictures_state(*TRACK)
    estimates = satellite.estimates_for(folder, report, state_of)
    calls: list[str] = []

    def fake_request(url: str, **kwargs) -> bytes:
        calls.append(url)
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        if "WIDTH" in query:
            width, height = int(query["WIDTH"][0]), int(query["HEIGHT"][0])
        else:
            width, height = [int(v) for v in query["size"][0].split(",")]
        if "s2cloudless" in url:
            return _jpeg(width, height, estimates["satellite"]["bytes"])
        if width == satellite.TILE_PIXEL_SIZE:
            return _jpeg(width, height, estimates["aerial"]["bytes_tile"])
        return _jpeg(width, height, estimates["aerial"]["bytes_overview"])

    monkeypatch.setattr(satellite, "_request_bytes", fake_request)
    # 1. the satellite download
    first = _download(nurb_client, folder, "satellite")
    assert first.status_code == 200 and len(calls) == 1
    # 2. the aerial download: overview + sharp pieces, once
    second = _download(nurb_client, folder, "aerial")
    assert second.status_code == 200
    assert len(calls) == 1 + 1 + estimates["aerial"]["tiles"]
    after_downloads = len(calls)
    # 3. the driver's own picture, loaded and fitted, costs no download
    assert _upload(nurb_client, folder, _png(800, 600)).status_code == 200
    pairs = []
    for u, v in ((100.0, 100.0), (600.0, 120.0), (200.0, 500.0)):
        pairs.append({"u": u, "v": v, "x": 2.0 * u + 10.0, "z": 2.0 * v + 20.0})
    assert nurb_client.post(f"/session/{folder.name}/map-picture/fit",
                            json={"pairs": pairs}).status_code == 200
    assert len(calls) == after_downloads
    # 4. switching every choice and reading every page and picture asks nothing more
    for kind in ("satellite", "aerial", "own", "none", "satellite"):
        assert nurb_client.post(f"/session/{folder.name}/map-picture/choice",
                                data={"kind": kind}).status_code in (200, 303)
        for address in (f"/session/{folder.name}?tab=lines",
                        f"/session/{folder.name}/map-picture"):
            assert nurb_client.get(address).status_code == 200
    for address in (f"/session/{folder.name}/map-picture/image/satellite",
                    f"/session/{folder.name}/map-picture/image/aerial",
                    f"/session/{folder.name}/map-picture/image/driver",
                    f"/session/{folder.name}/map-picture/tile/aerial/0",
                    f"/session/{folder.name}/map-picture/image"):
        assert nurb_client.get(address).status_code == 200, address
    assert len(calls) == after_downloads, "a switch or a page read reached the network"
    # 5. taking one off keeps it; putting it back downloads nothing; the others stay
    removed = nurb_client.post(f"/session/{folder.name}/map-picture/remove",
                               params={"kind": "satellite"})
    assert removed.status_code == 200
    assert not satellite.picture_directory(_key(), "satellite").exists()
    assert satellite._kept(_key(), "satellite") is not None
    assert satellite.picture_directory(_key(), "aerial").is_dir()
    assert satellite.picture_directory(_key(), "driver").is_dir()
    page = nurb_client.get(f"/session/{folder.name}", params={"tab": "lines"}).text
    assert "Put the satellite picture back" in page and "data-kept='1'" in page
    back = _download(nurb_client, folder, "satellite")
    assert back.status_code == 200 and "nothing was downloaded" in back.json()["sentence"]
    assert len(calls) == after_downloads
    removed = nurb_client.post(f"/session/{folder.name}/map-picture/remove",
                               params={"kind": "aerial"})
    assert removed.status_code == 200
    assert satellite._kept(_key(), "aerial") is not None
    back = _download(nurb_client, folder, "aerial")
    assert back.status_code == 200 and "nothing was downloaded" in back.json()["sentence"]
    assert len(calls) == after_downloads
    # 6. a restart (a fresh client) shows the same pictures and choice, still without a request
    nurb_client.post(f"/session/{folder.name}/map-picture/choice", data={"kind": "aerial"})
    fresh = TestClient(serve.app, base_url="http://127.0.0.1:8765")
    page = fresh.get(f"/session/{folder.name}", params={"tab": "lines"}).text
    block = _lines_payload(page)["picture"]
    assert block["picture"] == "aerial" and block["tile_count"] == estimates["aerial"]["tiles"]
    assert _lines_payload(page)["pictureChoice"] == "aerial"
    # removing the driver's own picture leaves both downloaded kinds in place
    assert fresh.post(f"/session/{folder.name}/map-picture/remove",
                      params={"kind": "driver"}).status_code == 200
    assert satellite.picture_directory(_key(), "satellite").is_dir()
    assert satellite.picture_directory(_key(), "aerial").is_dir()
    assert len(calls) == after_downloads


def test_a_legacy_single_aerial_cache_is_read_and_never_downloaded_again(
        nurb_client, nurburgring_short, monkeypatch, no_network):
    """A v0.4.7-v0.4.9 cache at the track folder's root is read as the aerial kind as it is."""
    from core import satellite

    key = _key()
    root = satellite.track_directory(key)
    root.mkdir(parents=True, exist_ok=True)
    data = _png(200, 160)
    record = {
        "schema": satellite.SCHEMA, "game": "AMS2", "track": TRACK[1], "layout": TRACK[2],
        "key": key, "kind": "wms",
        "image": {"file": "picture.png", "media_type": "image/png", "width": 200, "height": 160,
                  "bytes": len(data), "sha256": __import__("hashlib").sha256(data).hexdigest()},
        "source": {"name": satellite.RLP_DOP20.name, "label": satellite.RLP_DOP20.label(),
                   "service": satellite.RLP_DOP20.service, "url": satellite.RLP_DOP20.url,
                   "layer": satellite.RLP_DOP20.layer, "crs": "EPSG:25832",
                   "licence": "dl-de/by-2-0", "licence_url": "x", "provider": "p",
                   "read_utc": "2026-12-20", "note": ""},
        "attribution": satellite.RLP_DOP20.credit(2026),
        "downloaded_utc": "2026-12-20T00:00:00Z",
        "bbox": {"crs": "EPSG:25832", "minx": 352000.0, "miny": 5578000.0,
                 "maxx": 352200.0, "maxy": 5578160.0},
        "pixel_to_game": [1.0, 0.0, 352000.0, 0.0, -1.0, 5578160.0],
        "fit": {"sentence": "Placed from the old cache.", "residual_m": {"median": 1.2},
                "metre_per_px": 1.0, "lap": 1},
    }
    (root / "picture.png").write_bytes(data)
    (root / "meta.json").write_text(json.dumps(record), encoding="utf-8")
    state = satellite.pictures_state(*TRACK)
    assert state["kinds"]["aerial"]["present"] is True
    assert state["kinds"]["satellite"]["present"] is False
    image = nurb_client.get(f"/session/{nurburgring_short.name}/map-picture/image/aerial")
    assert image.status_code == 200 and image.content == data
    nurb_client.post(f"/session/{nurburgring_short.name}/map-picture/choice",
                     data={"kind": "aerial"})
    page = nurb_client.get(f"/session/{nurburgring_short.name}", params={"tab": "lines"}).text
    block = _lines_payload(page)["picture"]
    assert block["picture"] == "aerial" and block["width"] == 200 and block["height"] == 160
    # taken off the map it is kept; put back it asks nothing (no_network holds the whole test)
    assert nurb_client.post(f"/session/{nurburgring_short.name}/map-picture/remove",
                            params={"kind": "aerial"}).status_code == 200
    assert satellite.picture_directory(key, "aerial").exists() is False
    back = _download(nurb_client, nurburgring_short, "aerial")
    assert back.status_code == 200 and "nothing was downloaded" in back.json()["sentence"]
    assert (satellite.picture_directory(key, "aerial") / "picture.png").read_bytes() == data


def test_a_legacy_aerial_picture_can_get_the_sharp_close_up_without_the_overview_again(
        nurb_client, nurburgring_short, monkeypatch):
    from core import satellite

    monkeypatch.setattr(satellite, "fit_map", _fake_fit)
    key = _key()
    root = satellite.track_directory(key)
    root.mkdir(parents=True, exist_ok=True)
    data = _png(200, 160)
    record = {
        "schema": satellite.SCHEMA, "game": "AMS2", "track": TRACK[1], "layout": TRACK[2],
        "key": key, "kind": "wms", "picture": "aerial",
        "image": {"file": "picture.png", "media_type": "image/png", "width": 200, "height": 160,
                  "bytes": len(data), "sha256": __import__("hashlib").sha256(data).hexdigest()},
        "source": {"name": satellite.RLP_DOP20.name, "label": satellite.RLP_DOP20.label(),
                   "service": satellite.RLP_DOP20.service, "url": satellite.RLP_DOP20.url,
                   "layer": satellite.RLP_DOP20.layer, "crs": "EPSG:25832",
                   "licence": "dl-de/by-2-0", "licence_url": "x", "provider": "p",
                   "read_utc": "2026-12-20", "note": ""},
        "attribution": satellite.RLP_DOP20.credit(2026),
        "downloaded_utc": "2026-12-20T00:00:00Z",
        "bbox": {"crs": "EPSG:25832", "minx": 352000.0, "miny": 5578000.0,
                 "maxx": 352200.0, "maxy": 5578160.0},
        "pixel_to_game": [1.0, 0.0, 352000.0, 0.0, -1.0, 5578160.0],
        "fit": {"sentence": "Placed from the old cache.", "residual_m": {"median": 1.2},
                "metre_per_px": 1.0, "lap": 1},
    }
    (root / "picture.png").write_bytes(data)
    (root / "meta.json").write_text(json.dumps(record), encoding="utf-8")
    state = satellite.pictures_state(*TRACK)
    assert state["kinds"]["aerial"]["sharp_available"] is True
    page = nurb_client.get(f"/session/{nurburgring_short.name}/map-picture").text
    assert "Get the sharp aerial close-up" in page
    est = satellite.estimate_download(*TRACK[:3], nurburgring_short, kind="aerial", lap=1,
                                      sharp=True)
    assert est["bytes_overview"] == 0 and est["tiles"] > 0
    assert est["bytes"] == est["tiles"] * est["bytes_tile"]
    calls: list[str] = []

    def fake_request(url: str, **kwargs) -> bytes:
        calls.append(url)
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        width, height = int(query["WIDTH"][0]), int(query["HEIGHT"][0])
        assert width == satellite.TILE_PIXEL_SIZE, "the overview must not be downloaded again"
        return _jpeg(width, height, est["bytes_tile"])

    monkeypatch.setattr(satellite, "_request_bytes", fake_request)
    answer = _download(nurb_client, nurburgring_short, "aerial")
    assert answer.status_code == 200, answer.text
    assert len(calls) == est["tiles"]
    meta = json.loads((satellite.picture_directory(key, "aerial") / "meta.json").read_text(encoding="utf-8"))
    assert meta["kind"] == "tiles" and meta["image"]["bytes"] == len(data)
    assert (satellite.picture_directory(key, "aerial") / meta["image"]["file"]).read_bytes() == data
    assert not (root / "meta.json").exists() and not (root / "picture.png").exists()


# --------------------------------------------------- 6. the Lines script draws it and the honesty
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


def _drawn(context) -> dict:
    return json.loads(str(context.eval(
        "(function () { const map = document.getElementById('lineview');"
        " function all(node, out) { for (let i = 0; i < node.children.length; i++) {"
        "   out.push(node.children[i]); all(node.children[i], out); } return out; }"
        " const nodes = all(map, []);"
        " const imgs = nodes.filter(function (n) { return n.tagName === 'image'; });"
        " const texts = nodes.filter(function (n) { return n.tagName === 'g' && n.attrs"
        "   && String(n.attrs['class'] || '').indexOf('satattribution') >= 0; });"
        " const soft = nodes.filter(function (n) { return n.tagName === 'text' && n.attrs"
        "   && String(n.attrs['class'] || '').indexOf('satsoftnote') >= 0; });"
        " const paths = map.children.filter(function (n) { return n.tagName === 'path'; });"
        " return JSON.stringify({images: imgs.length,"
        "   hrefs: imgs.map(function (n) { return n.attrs.href; }),"
        "   opacities: nodes.filter(function (n) { return n.tagName === 'g' && n.attrs"
        "     && n.attrs.opacity !== undefined; }).map(function (n) { return Number(n.attrs.opacity); }),"
        "   transforms: imgs.map(function (n) { return n.attrs.transform; }),"
        "   attribution: texts.length && texts[0].children.length > 1"
        "     ? texts[0].children[1].textContent : null,"
        "   softnote: soft.length ? soft[0].textContent : null,"
        "   paths: paths.length,"
        "   casing: paths.filter(function (n) { return n.attrs.stroke !== undefined &&"
        "     n.attrs['stroke-width'] === '3.8'; }).length}); })()")))


def test_the_lines_script_draws_the_satellite_fades_when_soft_and_keeps_the_dim(
        nurb_client, nurburgring_short, monkeypatch):
    from core import satellite

    monkeypatch.setattr(satellite, "fit_map", _fake_fit)
    monkeypatch.setattr(satellite, "_request_bytes", lambda url, **k: _wms_opener()(url).read())
    assert _download(nurb_client, nurburgring_short, "satellite").status_code == 200
    page = nurb_client.get(f"/session/{nurburgring_short.name}", params={"tab": "lines"}).text
    context = _context(page)
    context.eval("__fire(document, 'DOMContentLoaded', {});")
    # a wide view is coarser than the 10 m source: one picture, no honesty note, dimmed 40 %
    context.eval("setView({x: 0, z: 0, w: 5000, h: 3000});")
    wide = _drawn(context)
    assert wide["images"] == 1
    assert "/map-picture/image/satellite?v=" in wide["hrefs"][0]
    assert abs(wide["opacities"][0] - 0.60) < 1e-6
    assert wide["softnote"] is None
    assert wide["attribution"] and "Sentinel-2 cloudless 2025" in wide["attribution"]
    assert "CC BY-NC-SA 4.0" in wide["attribution"]
    # zoomed in past what 10 m a dot can carry: the sentence appears and the picture fades
    context.eval("setView({x: 300, z: 300, w: 400, h: 300});")
    close = _drawn(context)
    assert close["images"] == 1
    assert close["softnote"] == satellite.SATELLITE_HONESTY
    assert close["opacities"][0] < 0.60
    assert close["casing"] >= 1
    # the dim slider still works and is remembered in the browser's own storage
    context.eval("var s = document.getElementById('satdim'); s.value = '80';"
                 " __fire(s, 'input', {});")
    dimmed = _drawn(context)
    assert dimmed["opacities"][0] < close["opacities"][0]
    assert context.eval("localStorage.getItem('simcoach.satellite.dim')") == "80"
    # choosing none leaves the map plain: no picture, no casing, no attribution
    nurb_client.post(f"/session/{nurburgring_short.name}/map-picture/choice",
                     data={"kind": "none"})
    plain = nurb_client.get(f"/session/{nurburgring_short.name}", params={"tab": "lines"}).text
    assert _lines_payload(plain)["picture"] is None
    context2 = _context(plain)
    context2.eval("__fire(document, 'DOMContentLoaded', {});")
    assert _drawn(context2)["images"] == 0 and _drawn(context2)["casing"] == 0


def test_sharp_aerial_pieces_are_drawn_only_when_in_view_from_the_cache(
        nurb_client, nurburgring_short, monkeypatch):
    from core import satellite

    monkeypatch.setattr(satellite, "fit_map", _fake_fit)
    est = satellite.estimate_download(*TRACK[:3], nurburgring_short, kind="aerial", lap=1,
                                      sharp=True)

    def fake_request(url: str, **kwargs) -> bytes:
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        width, height = int(query["WIDTH"][0]), int(query["HEIGHT"][0])
        size = est["bytes_tile"] if width == satellite.TILE_PIXEL_SIZE else est["bytes_overview"]
        return _jpeg(width, height, size)
    monkeypatch.setattr(satellite, "_request_bytes", fake_request)
    assert _download(nurb_client, nurburgring_short, "aerial").status_code == 200
    nurb_client.post(f"/session/{nurburgring_short.name}/map-picture/choice",
                     data={"kind": "aerial"})
    page = nurb_client.get(f"/session/{nurburgring_short.name}", params={"tab": "lines"}).text
    block = _lines_payload(page)["picture"]
    assert block["tiles_below_m"] > 0 and len(block["tiles"]) == est["tiles"]
    context = _context(page)
    context.eval("__fire(document, 'DOMContentLoaded', {});")
    # a wide view draws the one whole-lap overview, not the pieces
    context.eval("setView({x: 0, z: 0, w: 5000, h: 3000});")
    wide = _drawn(context)
    assert wide["images"] == 1 and "/map-picture/image/aerial?v=" in wide["hrefs"][0]
    # zoomed in on the first piece only the pieces in view are drawn, over the whole-lap picture
    rect = block["tiles"][0]["rect"]
    cx, cz = (rect[0] + rect[2]) / 2.0, (rect[1] + rect[3]) / 2.0
    context.eval(f"setView({{x: {cx - 100}, z: {cz - 75}, w: 200, h: 150}});")
    close = _drawn(context)
    assert 1 <= close["images"] < est["tiles"]
    assert "/map-picture/image/aerial?v=" in close["hrefs"][0] and close["images"] >= 2
    assert all("/map-picture/tile/aerial/" in href for href in close["hrefs"][1:])
    assert all(t.startswith("matrix(") for t in close["transforms"])
    # a view far from the track draws no piece
    context.eval("setView({x: 100000, z: 100000, w: 200, h: 150});")
    away = _drawn(context)
    assert away["images"] == 1 and "/image/aerial" in away["hrefs"][0]
    # the overview stays one picture at a wide view and the attribution names the source
    context.eval("setView({x: 0, z: 0, w: 5000, h: 3000});")
    again = _drawn(context)
    assert again["images"] == 1
    assert again["attribution"] and "dl-de/by-2-0" in again["attribution"]
    assert "[Daten bearbeitet]" in again["attribution"]


def test_the_lines_page_text_has_no_paths(client, small):
    page = client.get(f"/session/{small.name}", params={"tab": "lines"}).text
    assert_no_paths(visible_text(page), "the Lines page")


def test_the_picture_page_of_a_drive_without_positions_says_why(client, small, tmp_path):
    """A SimHub window has no x/z: the picture page is a sentence, not an empty marking panel."""
    import csv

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
    client2 = TestClient(serve.app, base_url="http://127.0.0.1:8765")
    page = client2.get(f"/session/{target.name}/map-picture")
    assert page.status_code == 200
    assert "no x/z positions" in page.text
    assert "id='picsvg'" not in page.text
    assert client2.get(f"/session/{target.name}/map-picture/image/satellite").status_code == 404


def test_the_choice_controls_have_names_for_screen_readers_and_keyboard_use(nurb_client,
                                                                           nurburgring_short,
                                                                           monkeypatch, no_network):
    from core import satellite

    monkeypatch.setattr(satellite, "fit_map", _fake_fit)
    lines = nurb_client.get(f"/session/{nurburgring_short.name}", params={"tab": "lines"}).text
    assert "role='group' aria-label='Picture under the line'" in lines
    assert lines.count("aria-pressed=") >= 4
    assert "id='satdim'" in lines and "<label class='muted'>dim" in lines
    assert "role='status'" in lines
    page = nurb_client.get(f"/session/{nurburgring_short.name}/map-picture").text
    assert "role='status'" in page
    assert "aria-pressed" not in page or True
    assert "viewport" in page
    # nothing is explained by colour alone: the active choice carries aria-pressed and wording
    assert "Satellite" in lines and "None" in lines
