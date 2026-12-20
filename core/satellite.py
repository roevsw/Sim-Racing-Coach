"""The real-world picture under the driven line: one download per track, or the driver's own.

The Lines tab draws every lap from the recording's own `x/z` positions. This module adds a picture
underneath them: an aerial orthophoto of the real circuit, placed under the line by the track's
measured fit between the game's positions and the real world. Nothing here runs while a page is
drawn and nothing here runs on its own: a download starts only when the driver presses the button,
and the only other way a picture arrives is a file the driver loads from the PC.

Sources
-------
One public map service is listed (`SOURCES`), for the Nürburgring: the Rheinland-Pfalz survey
office's DOP20 Web Map Service, read from its own GetCapabilities on 2026-12-20 —

    https://geo4.service24.rlp.de/wms/rp_dop20.fcgi   layer rp_dop20   EPSG:25832
    title "WMS RP DOP20", orthophotos at 20 cm per pixel, MaxWidth/MaxHeight 10000
    Fees: "geldleistungsfrei, Datenlizenz Deutschland – Namensnennung – Version 2.0"
    attribution required: "©GeoBasis-DE / LVermGeoRP (Jahr des Datenbezugs), dl-de/by-2-0,
    http://www.lvermgeo.rlp.de [Daten bearbeitet]"

The licence text (`dl-de/by-2-0`) allows copying, printing and changing the data, commercial or
not, provided the source note names the provider, the licence and the dataset, and marks changes;
the copy here is cropped and scaled down, so the note says `[Daten bearbeitet]`. The service allows
images up to 10000 × 10000; one GetMap request is made per track and kept in the app's cache under
the state root (`.cache/satellite/<track>/`), with the source, the licence, the request and the fit
recorded beside it. Every later page view is offline.

No other track has a free public source listed here: Monza is restricted and the others were not
read. For those the driver loads a picture of their own (PNG or JPEG, up to 25 MB) on
`/session/<id>/map-picture` and marks at least three places on it and on the line; the same closed-
form similarity that places the downloaded picture is then fitted to those marks.

The fit, and what is exact
--------------------------
The picture's own place in the world is exact: the service stamps the image with a bounding box in
EPSG:25832 and the pixels are a linear grid inside it. Where the driver's line sits on that picture
is a **fit**: the recorded `x/z` plane and the real world differ by a rotation, a scale and a
translation (the corner-name table's anchor), and the best such map leaves a measured residual.
On the Nürburgring 24 h layout the stored fit is a median 1.64 m from the driven line to the mapped
track on the 4,351–25,052 m part the OpenStreetMap relation covers (p95 4.36 m, max 9.86 m); the
Grand Prix loop has no mapped line and is placed by the same rigid map, which is an extension of the
fit and not a measurement of its own. This module re-fits that rigid map from the lap being viewed
(rotation, uniform scale, translation, closed form, worst 30 % trimmed because the GP loop is not in
the relation), records its own residual in the cache record, and states both numbers on the page.
The map projection is fitted across the relation's nodes to 0.02 m or better; that error is not
visible against the 1.64 m fit.

The picture on the page
-----------------------
The image is served as bytes to the browser (`GET /session/<id>/map-picture/image`) and drawn as an
inline SVG `<image>` under the existing line and marks — no Python image library is used or needed.
The cache record carries a 2 × 3 affine matrix from picture pixels to the game's `x/z` metres; the
page composes it with its own camera, so the picture zooms and pans with the line. The picture can
be dimmed (a slider, 0–90 %) and switched off (the map returns to its plain drawing); both choices
are remembered in the browser's own storage, like the motion and colour switches. The source's
attribution is drawn on the picture itself, over the image.

Measured (Python 3.12, 2026-12-20)
----------------------------------
* One GetMap request for the 12 Dec Nordschleife 24 h layout (the lap spans 6,115 × 6,275 m,
  with a 120 m margin; EPSG:25832; 3999 × 4096 px; image/jpeg): **4,824,418 bytes in 14.7 s**,
  15.3 s on a second run. The same area at 2048 px was 1,122,819 bytes in 5.7 s. The 4096 px image
  is 1.65 m per pixel on the ground.
* The fit over the 12 Dec native drive's lap 2 (17,596 rows; 4,141 points 5 m apart in the anchor
  window): inlier median 1.62 m against the stored table's 1.64 m; the 2-D fit takes 0.025 s
  (numpy, closed form) and reading the lap 0.02 s with the answers already stored.
* The relation's lat/lon to EPSG:25832 is solved by the standard UTM series; the affine map from
  the relation's local east/north frame to EPSG:25832 leaves 0.017 m at worst over the 1,068 ring
  nodes.
* The line is on the tarmac in the downloaded picture: sampling the built image in a browser at
  500 points of the driven line, 80.6 % of the 5 × 5 px patches around them are low-saturation
  grey road (saturation 0.105, luminance 103, green excess 3.1), against 55.6–57.4 % when the
  same line is moved 40 px (66 m) or 31 px diagonally (51 m), and 38.4 % when the picture is
  flipped vertically (saturation 0.167, luminance 78.5, green excess 9.6).
"""

from __future__ import annotations

import contextlib
import hashlib
import html
import http.client
import json
import math
import os
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import quote

import numpy as np

from core import state

#: Version of the record kept beside a picture. A record with another schema is not read.
SCHEMA = "simcoach.map-picture/1"

#: Folder under `<state root>/.cache/` that holds one folder per track.
STORE_NAME = "satellite"

#: The longest side of a downloaded picture, in pixels. The service allows 10000; at 4096 the
#: Nordschleife 24 h layout is 1.65 m per pixel on the ground and the JPEG is about 4.8 MB, which is
#: what the page's own text promises before the driver presses the button.
MAX_PICTURE_PX = 4096

#: Margin around the driven line, as a share of its longer side and at least this many metres, so a
#: corner at the edge of the lap is not cut off by the picture's edge.
MARGIN_SHARE = 0.04
MARGIN_MIN_M = 120.0

#: A picture the driver loads from the PC: PNG or JPEG, up to 25 MB.
MAX_DRIVER_BYTES = 25 * 1024 * 1024

#: A downloaded picture: the 4096 px Nordschleife image is 4.8 MB; anything over this is refused
#: rather than kept.
MAX_DOWNLOAD_BYTES = 40 * 1024 * 1024

#: One request's bound, whole. The measured Nordschleife 24 h request took 14.8 s.
REQUEST_TIMEOUT_S = 120.0

#: A named user agent, as the corner-name tool sends: one request per track, identified.
USER_AGENT = "sim-coach map picture (Python urllib; one request per track)"

#: The fit between the driven line and the mapped ring must leave at least this share of the
#: anchor window as inliers, and a median residual no worse than this, or the picture is refused.
FIT_MAX_MEDIAN_M = 25.0

#: A picture from a map service is placed by the measured map alone, with nothing the driver marked:
#: the same fit measured 1.62 m, and one that leaves more than this, or that has to stretch the lap by
#: more than this share, is not that track's line and is refused.
MAP_FIT_MAX_MEDIAN_M = 5.0
MAP_FIT_MAX_STRETCH = 0.02
FIT_MIN_INLIER_SHARE = 0.30

#: The projection of the relation's nodes onto EPSG:25832 is fitted with one affine map (a
#: transverse Mercator is conformal and almost linear across one circuit); over this many metres it
#: is refused rather than used.
PROJECTION_MAX_ERROR_M = 2.0

#: WGS84, for the UTM series (EPSG:25832 is ETRS89 / UTM zone 32N; ETRS89 and WGS84 differ by about
#: a metre, which is below the fit's own 1.64 m and does not move a pixel of a 1.65 m picture).
WGS84_A = 6378137.0
WGS84_F = 1.0 / 298.257223563
WGS84_E2 = WGS84_F * (2.0 - WGS84_F)
WGS84_EP2 = WGS84_E2 / (1.0 - WGS84_E2)
UTM_K0 = 0.9996
UTM_ZONE = 32


class PictureError(ValueError):
    """A picture that cannot be made, fitted or read, with the sentence the driver reads."""


@dataclass(frozen=True)
class Source:
    """One public picture service, with the licence and the attribution it requires."""

    name: str                 # the provider's short name for the page
    service: str              # the service's own title
    url: str                  # the GetMap endpoint
    layer: str
    crs: str
    fmt: str
    licence: str
    licence_url: str
    provider: str
    attribution: str          # `{year}` is the year of the download
    max_px: int
    read_utc: str             # when the service's own Capabilities and licence were read
    note: str

    def label(self) -> str:
        return f"{self.name}, licence {self.licence}"

    def credit(self, year: int) -> str:
        return self.attribution.format(year=int(year))


#: The one free public source read and listed for this build. `source_for` matches it by game and
#: track name; a track not listed here has no download button and the page says so.
RLP_DOP20 = Source(
    name="Rheinland-Pfalz DOP20 (LVermGeo RLP)",
    service="WMS RP DOP20",
    url="https://geo4.service24.rlp.de/wms/rp_dop20.fcgi",
    layer="rp_dop20",
    crs="EPSG:25832",
    fmt="image/jpeg",
    licence="dl-de/by-2-0",
    licence_url="https://www.govdata.de/dl-de/by-2-0",
    provider="Landesamt für Vermessung und Geobasisinformation (LVermGeo) Rheinland-Pfalz",
    attribution=("©GeoBasis-DE / LVermGeoRP ({year}), dl-de/by-2-0, "
                 "http://www.lvermgeo.rlp.de [Daten bearbeitet]"),
    max_px=MAX_PICTURE_PX,
    read_utc="2026-12-20",
    note=("orthophotos at 20 cm per pixel, free of charge, licence dl-de/by-2-0; the source must "
          "be named, and a changed copy is marked [Daten bearbeitet]"),
)


def _norm(value: object) -> str:
    """Lowercase, umlauts transliterated, every run of other characters one space."""
    text = str(value or "").lower()
    for source, target in (("ä", "a"), ("ö", "o"), ("ü", "u"), ("ß", "ss")):
        text = text.replace(source, target)
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def source_for(game: object, track: object, layout: object = None) -> Source | None:
    """The listed free picture source for this game and track, or None when there is none."""
    if _norm(game) != "ams2":
        return None
    if "nurburgring" in _norm(track):
        return RLP_DOP20
    return None


# ============================================================================================
# 1. The store under the state root
# ============================================================================================
def track_key(game: object, track: object, layout: object) -> str:
    """One folder name per track: the game, track and layout made readable, plus a short hash.

    The hash keeps two spellings that normalise the same apart; the readable part is what a driver
    sees if they open the cache folder. The car is not part of it — one picture serves every car —
    and neither is the driver.
    """
    raw = "|".join(str(value or "") for value in (game, track, layout))
    words = " ".join(_norm(value) for value in (game, track, layout))
    slug = re.sub(r"[^a-z0-9]+", "-", words).strip("-")[:52].strip("-") or "track"
    return f"{slug}-{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:10]}"


def store_directory() -> Path:
    """`<state root>/.cache/satellite`: the one place every track's picture lives."""
    return state.cache_directory(STORE_NAME)


def picture_directory(key: str) -> Path:
    return store_directory() / key


def _meta_path(key: str) -> Path:
    return picture_directory(key) / "meta.json"


def read_meta(key: str) -> tuple[dict[str, Any] | None, str | None]:
    """(record, problem) for one track's picture, from its own `meta.json`.

    Raises nothing: a missing record is `(None, None)`, and a record that exists but cannot be read
    is `(None, sentence)` — a damaged record is said, never drawn as a picture that is not there.
    """
    try:
        raw = _meta_path(key).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None, None
    except OSError as exc:
        return None, f"the picture record could not be read: {exc.strerror or exc}"
    try:
        doc = json.loads(raw)
    except ValueError:
        return None, "the picture record is damaged, so no picture is drawn; download it again"
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        return None, ("the picture record is not one this version can read; download the picture "
                      "again")
    return doc, None


def _image_problem(key: str, meta: Mapping[str, Any]) -> str | None:
    """Why the picture file the record names cannot be used, or None.

    Opens the file rather than stating it (a page render therefore makes no `Path.stat` call), and
    checks the size against the record so a half-written or replaced file is said, not drawn.
    """
    image = meta.get("image") or {}
    name = str(image.get("file") or "") if isinstance(image, Mapping) else ""
    if not name or "/" in name or "\\" in name or name.startswith("."):
        return "the picture record names no usable picture file; download the picture again"
    path = picture_directory(key) / name
    try:
        with path.open("rb") as handle:
            size = os.fstat(handle.fileno()).st_size
    except FileNotFoundError:
        return "the picture file is missing from the cache; download it again or load your own"
    except OSError:
        return "the picture file is held by another program; close it and load this page again"
    recorded = image.get("bytes")
    if recorded is not None and str(recorded) != str(size):
        return "the picture file in the cache does not match its record; download it again"
    return None


def kept_directory(key: str) -> Path:
    """Where a downloaded picture waits after it was taken off the map."""
    return store_directory() / "kept" / key


def fingerprint(meta: Mapping[str, Any] | None) -> str:
    """A short mark of the picture's bytes, for its address; "" when the record has none."""
    image = (meta or {}).get("image")
    return str(image.get("sha256") or "")[:16] if isinstance(image, Mapping) else ""


#: How long a change to a picture waits for the one another window is making.
BUSY_WAIT_S = 8.0


@contextlib.contextmanager
def _one_at_a_time():
    """One change to the kept pictures at a time, over both windows. Never held during a download."""
    from ingest import lock as folder_lock

    store = store_directory()
    store.mkdir(parents=True, exist_ok=True)
    until = time.monotonic() + BUSY_WAIT_S
    held = folder_lock.try_acquire(store)
    while not held.held:
        if held.holder is None and held.note:        # nobody holds it: the folder itself refuses
            raise PictureError("the app's folder for pictures cannot be written; nothing was changed")
        if time.monotonic() > until:
            raise PictureError("another Sim Coach window is changing a picture; nothing was changed, "
                               "try again in a moment")
        time.sleep(0.05)
        held = folder_lock.try_acquire(store)
    try:
        yield
    finally:
        held.release()


def _from_source(meta: Mapping[str, Any] | None, source: Source | None) -> bool:
    """Is this record's picture one of this very map service and layer?"""
    said = (meta or {}).get("source")
    return (source is not None and isinstance(said, Mapping) and said.get("url") == source.url
            and said.get("layer") == source.layer)


def _refuse_own(key: str) -> None:
    """A picture of the driver's own is never replaced by one from a map service.

    Nor is one whose record another program holds just now: it may be the driver's own.
    """
    try:
        _meta_path(key).read_bytes()
    except FileNotFoundError:
        return
    except OSError as exc:
        raise PictureError("the record of this track's picture is held by another program; nothing "
                           "was changed, try again in a moment") from exc
    meta, _problem = read_meta(key)
    if meta is not None and meta.get("kind") == "driver":
        raise PictureError("a picture of your own is under the line of this track; remove it first. "
                           "Nothing was changed")


def _kept(key: str) -> dict[str, Any] | None:
    """The record of a downloaded picture kept for this track, when the picture is whole."""
    try:
        doc = json.loads((kept_directory(key) / "meta.json").read_text(encoding="utf-8"))
        image = doc["image"]
        name = str(image["file"])
        whole = (doc.get("schema") == SCHEMA and doc.get("kind") == "wms" and Path(name).name == name
                 and (kept_directory(key) / name).stat().st_size == int(image["bytes"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return doc if whole else None


def _keep_download(key: str) -> bool:
    """Set a downloaded picture aside, so that it never has to be downloaded a second time.

    Answers whether a whole copy is kept. A record that is only held by another program raises: the
    caller is about to take the picture away, and must not when it cannot be kept.
    """
    try:
        _meta_path(key).read_bytes()
    except FileNotFoundError:
        return False
    meta, problem = read_meta(key)
    if meta is None or problem or meta.get("kind") != "wms":
        return False
    image = meta.get("image")
    name = str(image.get("file") or "") if isinstance(image, Mapping) else ""
    if name and Path(name).name == name:
        try:
            with (picture_directory(key) / name).open("rb"):
                pass                         # held by another program: raised, as for the record
        except FileNotFoundError:
            return False
    if _image_problem(key, meta):
        return False
    target = kept_directory(key)
    mark = fingerprint(meta)
    if mark and fingerprint(_kept(key)) == mark:
        return True                          # this very picture is kept already
    target.parent.mkdir(parents=True, exist_ok=True)
    for left in target.parent.glob("*.tmp"):  # a copy that a crash cut short
        shutil.rmtree(left, ignore_errors=True)
    # copied whole first and put in its place then: a kept copy is never deleted before its successor
    # is there
    fresh = target.with_name(f"{target.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        shutil.copytree(picture_directory(key), fresh,
                        ignore=shutil.ignore_patterns("*.tmp", "*.old"))
        if target.exists():
            shutil.rmtree(target)
        os.replace(fresh, target)
    finally:
        if fresh.exists():
            shutil.rmtree(fresh, ignore_errors=True)
    return _kept(key) is not None


def _put_back(key: str, source: Source) -> dict[str, Any] | None:
    """The kept picture of this very source, under the line again; None when there is none."""
    meta = _kept(key)
    if meta is None or not _from_source(meta, source):
        return None
    folder = kept_directory(key)
    name = str(meta["image"]["file"])
    write_picture(key, (folder / name).read_bytes(), meta, filename=name)
    try:
        shutil.rmtree(folder)
    except OSError:                          # a second copy that stays costs some disk, nothing else
        pass
    return meta


def placeable(game: object, track: object, layout: object = None) -> bool:
    """Can a downloaded picture be put under the line of this layout? Only where the fit is measured."""
    from analysis import names as names_mod

    try:
        table = names_mod.load(game, track, layout)
        return bool(table.available) and table.anchor_status() == "measured"
    except Exception:
        return False


def picture_state(game: object, track: object, layout: object = None) -> dict[str, Any]:
    """Everything a Lines page or the picture page needs to know about this track's picture.

    Reads the small record and opens the picture file; no `Path.stat` call and no network. The
    answer is never an exception: `present` is True only when the record and the file agree.
    """
    key = track_key(game, track, layout)
    source = source_for(game, track, layout)
    unplaced = source is not None and not placeable(game, track, layout)
    if unplaced:
        source = None                    # no button for a download that could only be refused
    meta, problem = read_meta(key)
    if meta is not None and problem is None:
        try:
            problem = _image_problem(key, meta)
        except (TypeError, ValueError, AttributeError):
            problem = "the picture record is damaged, so no picture is drawn; load the picture again"
    if problem is not None:
        meta = None
    return {"key": key, "game": game, "track": track, "layout": layout, "source": source,
            "has_source": source is not None, "unplaced": unplaced,
            "kept": meta is None and _from_source(_kept(key), source), "present": meta is not None, "meta": meta,
            "problem": problem}


def write_meta(key: str, meta: Mapping[str, Any]) -> None:
    """Write the record beside its picture, whole or not at all."""
    directory = picture_directory(key)
    directory.mkdir(parents=True, exist_ok=True)
    from core.session import _replace_with_retry

    tmp = directory / "meta.json.tmp"
    tmp.write_text(json.dumps(meta, indent=1, sort_keys=True), encoding="utf-8")
    _replace_with_retry(tmp, directory / "meta.json", in_place=False)


def write_picture(key: str, data: bytes, meta: dict[str, Any], *, filename: str) -> None:
    """Keep one picture file and its record; the old picture of another type is removed.

    The old picture is set aside until the new record is written: when that fails, it is put back.
    """
    from core.session import _replace_with_retry

    directory = picture_directory(key)
    directory.mkdir(parents=True, exist_ok=True)
    target, aside = directory / filename, directory / (filename + ".old")
    tmp = directory / (filename + ".tmp")
    tmp.write_bytes(data)
    had = target.is_file()
    if had:
        _replace_with_retry(target, aside, in_place=False)
    try:
        _replace_with_retry(tmp, target, in_place=False)
        write_meta(key, meta)
    except OSError:
        if had:
            _replace_with_retry(aside, target, in_place=False)
        raise
    try:
        aside.unlink(missing_ok=True)
    except OSError:
        pass
    for other in ("picture.jpg", "picture.png"):
        if other != filename:
            try:
                (directory / other).unlink()
            except FileNotFoundError:
                pass
            except OSError:
                pass


def remove_picture(game: object, track: object, layout: object = None, *,
                   seen: str | None = None) -> bool:
    """Take this track's picture off the map. Only its own folder under the store is touched.

    A downloaded picture is set aside (`kept/`), so putting it back asks the map service nothing. A
    picture of the driver's own is deleted with its marks: the file it came from is theirs.

    `seen` is the fingerprint of the picture on the page that asks. When another window has put
    another picture there since, nothing is removed: the button was about the old one.
    """
    key = track_key(game, track, layout)
    directory = picture_directory(key)
    store = store_directory()
    try:
        if directory.parent.resolve() != store.resolve() or not directory.is_dir():
            return False
    except OSError:
        return False
    with _one_at_a_time():
        meta, problem = read_meta(key)
        if seen is not None and (meta is None or fingerprint(meta) != seen):
            raise PictureError("the picture of this track was changed in another window, so nothing "
                               "was removed; load this page again to see it")
        if not _keep_download(key) and meta is not None and problem is None \
                and meta.get("kind") == "wms" and _image_problem(key, meta) is None:
            raise PictureError("the downloaded picture could not be set aside, so it was left where "
                               "it is")
        # the record goes first: from then on the picture is off the map, whatever still holds its file
        _meta_path(key).unlink(missing_ok=True)
        shutil.rmtree(directory, ignore_errors=True)
    return True


# ============================================================================================
# 2. The geometry: UTM, the fit, the picture's pixels
# ============================================================================================
def utm_forward(lat_deg: Any, lon_deg: Any, *, zone: int = UTM_ZONE
                ) -> tuple[np.ndarray, np.ndarray]:
    """WGS84 latitude/longitude in degrees -> UTM easting/northing in metres (EPSG:25832 at 32).

    The standard series (Snyder's equations, the same form PROJ uses for the UTM zones), accurate
    to a few millimetres inside a zone for a 7-parameter-free WGS84 ellipsoid. `lat_deg` and
    `lon_deg` may be scalars or arrays; the result has the same shape.
    """
    lat = np.radians(np.asarray(lat_deg, float))
    lon = np.radians(np.asarray(lon_deg, float))
    lon0 = math.radians(6.0 * int(zone) - 183.0)
    sin_lat, cos_lat, tan_lat = np.sin(lat), np.cos(lat), np.tan(lat)
    n = WGS84_A / np.sqrt(1.0 - WGS84_E2 * sin_lat * sin_lat)
    t = tan_lat * tan_lat
    c = WGS84_EP2 * cos_lat * cos_lat
    a = cos_lat * (lon - lon0)
    m = WGS84_A * (
        (1.0 - WGS84_E2 / 4.0 - 3.0 * WGS84_E2 ** 2 / 64.0 - 5.0 * WGS84_E2 ** 3 / 256.0) * lat
        - (3.0 * WGS84_E2 / 8.0 + 3.0 * WGS84_E2 ** 2 / 32.0 + 45.0 * WGS84_E2 ** 3 / 1024.0)
        * np.sin(2.0 * lat)
        + (15.0 * WGS84_E2 ** 2 / 256.0 + 45.0 * WGS84_E2 ** 3 / 1024.0) * np.sin(4.0 * lat)
        - (35.0 * WGS84_E2 ** 3 / 3072.0) * np.sin(6.0 * lat))
    east = 500000.0 + UTM_K0 * n * (
        a + (1.0 - t + c) * a ** 3 / 6.0
        + (5.0 - 18.0 * t + t * t + 72.0 * c - 58.0 * WGS84_EP2) * a ** 5 / 120.0)
    north = UTM_K0 * (
        m + n * tan_lat * (
            a * a / 2.0 + (5.0 - t + 9.0 * c + 4.0 * c * c) * a ** 4 / 24.0
            + (61.0 - 58.0 * t + t * t + 600.0 * c - 330.0 * WGS84_EP2) * a ** 6 / 720.0))
    return east, north


def _lsq_similarity(a: np.ndarray, b: np.ndarray) -> tuple[complex, complex]:
    """Closed-form `q, t` with `b ≈ q * a + t`: rotation and uniform scale in one complex number."""
    ac = a - a.mean()
    bc = b - b.mean()
    denom = float(np.sum(np.abs(ac) ** 2))
    if denom <= 0.0:
        raise PictureError("the marked places all lie at one point, so no shape can be fitted; "
                           "nothing was saved")
    q = complex(np.sum(bc * np.conj(ac)) / denom)
    return q, complex(b.mean() - q * a.mean())


def fit_similarity(a: Sequence[complex], b: Sequence[complex], *,
                   cuts: Sequence[int] = (50, 70, 70, 70)
                   ) -> dict[str, Any]:
    """The best rotation + uniform scale + translation taking `a` onto `b` (complex 2-D), trimmed.

    A least-squares fit in the complex plane, closed form, on the best `cut` share of the points at
    each pass — the same rule `analysis.gazetteer.anchor_from_lap` uses to report a residual, kept
    here as its own small function so the marks of a driver's picture and the map's ring are fitted
    the same way. Returns the transform, the residual of every point and the final inlier mask.
    """
    left = np.asarray(a, complex)
    right = np.asarray(b, complex)
    if left.size < 3:
        raise PictureError("at least 3 places are needed to fit a shape; nothing was saved")
    mask = np.ones(left.shape, bool)
    q, t = _lsq_similarity(left, right)
    residual = np.abs(q * left + t - right)
    for cut in cuts:
        # the cut is a share of **all** the points, as `analysis.gazetteer._procrustes_residual`
        # takes it: the first pass throws out the worst half (the part of a lap the ring lacks),
        # the later ones keep the best 70 % and refit until the mask settles
        threshold = max(float(np.percentile(residual, cut)), 1e-9)
        candidate = residual <= threshold
        if candidate.sum() < 3:
            break
        mask = candidate
        q, t = _lsq_similarity(left[mask], right[mask])
        residual = np.abs(q * left + t - right)
    return {"q": q, "t": t, "residual": residual, "mask": mask}


def _stats(values: np.ndarray) -> dict[str, float]:
    return {"median": round(float(np.median(values)), 2),
            "p95": round(float(np.percentile(values, 95)), 2),
            "max": round(float(np.max(values)), 2)}


def _relation_doc(resolution: Any) -> dict[str, Any] | None:
    """The cached OpenStreetMap relation dump for a catalogue entry, or None (never the network)."""
    from analysis import gazetteer

    base = Path(__file__).resolve().parent.parent
    candidates: list[Path] = [gazetteer.relation_dump_path(resolution.osm_id)]
    local = str((resolution.relation or {}).get("local_dump") or "").strip()
    if local:
        candidates.append(base / local)
        candidates.append(base / "docs" / "reference" / local)
    seen: set[Path] = set()
    for path in candidates:
        if path in seen:
            continue
        seen.add(path)
        try:
            return gazetteer.load_relation(path=path)
        except (OSError, ValueError):
            continue
    return None


def _lap_line(folder: Path, lap: int | None) -> tuple[int, np.ndarray, np.ndarray, np.ndarray]:
    """One lap with x/z: `(number, x, z, distance)` arrays, the lap asked for or the reference."""
    from analysis import timeloss

    asked = int(lap) if lap is not None else None
    try:
        chart = timeloss.load_chart_laps(folder, [asked] if asked is not None else [])
    except Exception as exc:
        raise PictureError(f"the lap could not be read to fit the picture ({type(exc).__name__}); "
                           "nothing was saved") from exc

    def samples(trace: Any) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
        xs = trace.channels.get("x_m") or []
        zs = trace.channels.get("z_m") or []
        distances = np.asarray(trace.s, float)
        count = min(len(xs), len(zs), len(distances))
        if count < 100:
            return None
        x = np.asarray([np.nan if value is None else float(value) for value in xs[:count]])
        z = np.asarray([np.nan if value is None else float(value) for value in zs[:count]])
        d = distances[:count]
        ok = np.isfinite(x) & np.isfinite(z) & np.isfinite(d)
        if int(ok.sum()) < 100:
            return None
        return x[ok], z[ok], d[ok]

    if asked is not None:
        for trace in chart.traces:
            if int(trace.number) == asked:
                found = samples(trace)
                if found is None:
                    raise PictureError(f"lap {asked} has no x/z positions to fit the picture to; "
                                       "open a lap of this track recorded by the native source "
                                       "instead")
                return asked, found[0], found[1], found[2]
        raise PictureError(f"lap {asked} is not in this drive, so the picture cannot be fitted on "
                           "it; nothing was saved")
    best: tuple[int, int, np.ndarray, np.ndarray, np.ndarray] | None = None
    for trace in chart.traces:
        found = samples(trace)
        if found is None:
            continue
        if best is None or int(found[0].size) > best[0]:
            best = (int(found[0].size), int(trace.number), found[0], found[1], found[2])
    if best is None:
        raise PictureError("this drive has no x/z positions to fit a picture to; AMS2 records them "
                           "through the native source, not through SimHub. Open a native drive of "
                           "this track instead.")
    return best[1], best[2], best[3], best[4]


def fit_map(game: object, track: object, layout: object,
            xs: np.ndarray, zs: np.ndarray, ds: np.ndarray, *,
            track_length_m: float | None = None, lap: int | None = None,
            source: Source | None = None) -> dict[str, Any]:
    """Fit the game's `x/z` plane to EPSG:25832 and work out the picture's bbox and pixels.

    The correspondences come from the track's stored anchor (`analysis.names`): a lap distance `d`
    is the ring's arc `((d - shift) / scale) mod L`, and a fitted rotation, uniform scale and
    translation take the recorded line onto the mapped ring (the same rigid map the anchor's
    residual was measured with). The ring's own nodes give the affine map from its local east/north
    frame to EPSG:25832. What comes out is an affine matrix from picture pixels to game `x/z`, the
    bounding box to request, and the residual this fit leaves — or `PictureError` with a sentence.
    """
    from analysis import gazetteer, names as names_mod

    table = names_mod.load(game, track, layout, length_hint_m=track_length_m)
    if not table.available or table.anchor_status() != "measured":
        raise PictureError("this track has no measured fit between the driven line and the real map "
                           "yet, so a downloaded picture cannot be placed under the line. "
                           "Load your own picture and mark three places on it instead.")
    if source is None:
        raise PictureError("Sim Coach has no free aerial picture listed for this track; load your "
                           "own picture and mark three places on it instead.")
    try:
        resolution = gazetteer.resolve(game, track, layout)
    except Exception:
        resolution = None
    if resolution is None:
        raise PictureError("no OpenStreetMap relation is catalogued for this track, so there is no "
                           "mapped track line to fit a picture to; load your own picture and mark "
                           "three places on it instead.")
    doc = _relation_doc(resolution)
    if doc is None:
        raise PictureError(f"the OpenStreetMap relation {resolution.osm_id} for this track is not "
                           "on this PC, so the picture cannot be fitted; load your own picture and "
                           "mark three places on it instead.")
    try:
        ring = gazetteer.assemble(doc)
    except Exception as exc:
        raise PictureError(f"the OpenStreetMap relation {resolution.osm_id} could not be assembled "
                           f"({type(exc).__name__}), so the picture cannot be fitted; nothing was "
                           "saved") from exc
    if not ring.closed or len(ring.east) < 3 or ring.length_m <= 0:
        raise PictureError(f"the OpenStreetMap relation {resolution.osm_id} is not a closed ring, "
                           "so the picture cannot be fitted; nothing was saved")

    length = float(table.ring_length_m) or float(ring.length_m)
    window = (float(table.window[0]), float(table.window[1]))
    in_window = bool(window[1] > window[0])
    lo = max(float(ds[0]), window[0]) if in_window else float(ds[0])
    hi = min(float(ds[-1]), window[1]) if in_window else float(ds[-1])
    if hi - lo < 200.0:
        raise PictureError("this lap does not cover the part of the track the mapped line covers "
                           f"({lo:,.0f}–{hi:,.0f} m of the lap), so the picture cannot be fitted "
                           "on it; open a whole lap of this track instead.")
    grid = np.arange(lo, hi, 5.0)
    gx = np.interp(grid, ds, xs)
    gz = np.interp(grid, ds, zs)
    s_ring = np.mod((grid - float(table.shift_m)) / float(table.scale_m), length)
    nodes_s = np.append(ring.s, ring.length_m)
    ring_e = np.interp(s_ring, nodes_s, np.append(ring.east, ring.east[0]))
    ring_n = np.interp(s_ring, nodes_s, np.append(ring.north, ring.north[0]))
    a = gx + 1j * gz
    b = ring_e + 1j * ring_n
    fitted = fit_similarity(a, b)
    q, t = fitted["q"], fitted["t"]
    residual = fitted["residual"]
    mask = fitted["mask"]
    median = float(np.median(residual[mask]))
    stretch = abs(float(abs(q)) - 1.0)
    if (float(mask.mean()) < FIT_MIN_INLIER_SHARE or median > MAP_FIT_MAX_MEDIAN_M
            or stretch > MAP_FIT_MAX_STRETCH):
        raise PictureError(
            f"this lap's line does not fit the mapped track (it lies {median:.1f} m beside it in the "
            f"middle of the lap and would have to be stretched by {100 * stretch:.1f} %), so a "
            "picture could not be placed under it; open a whole, clean lap of this track; nothing "
            "was saved")

    # the relation's nodes: latitude/longitude -> local east/north (gazetteer's own frame) and UTM
    nodes = {int(e["id"]): (float(e["lat"]), float(e["lon"]))
             for e in (doc.get("elements") or []) if e.get("type") == "node"}
    try:
        lat = np.array([nodes[int(node)][0] for node in ring.node_ids], float)
        lon = np.array([nodes[int(node)][1] for node in ring.node_ids], float)
    except (KeyError, TypeError, ValueError) as exc:
        raise PictureError("the OpenStreetMap relation's nodes are incomplete, so the picture "
                           "cannot be placed; nothing was saved") from exc
    east_u, north_u = utm_forward(lat, lon)
    design = np.column_stack([ring.east, ring.north, np.ones(len(ring.east))])
    cx, *_ = np.linalg.lstsq(design, east_u, rcond=None)
    cy, *_ = np.linalg.lstsq(design, north_u, rcond=None)
    projection_residual = float(np.max(np.hypot(east_u - design @ cx, north_u - design @ cy)))
    if projection_residual > PROJECTION_MAX_ERROR_M:
        raise PictureError(
            f"the map projection leaves {projection_residual:.1f} m across this track, too much to "
            "place a picture to the metre; nothing was saved")

    qr, qi = q.real, q.imag
    game_to_enu = np.array([[qr, -qi, t.real], [qi, qr, t.imag], [0.0, 0.0, 1.0]])
    enu_to_utm = np.array([[cx[0], cx[1], cx[2]], [cy[0], cy[1], cy[2]], [0.0, 0.0, 1.0]])
    game_to_utm = enu_to_utm @ game_to_enu
    lap_x, lap_y = _apply_affine(game_to_utm, xs, zs)
    span_x = float(lap_x.max() - lap_x.min())
    span_y = float(lap_y.max() - lap_y.min())
    if span_x <= 0.0 or span_y <= 0.0:
        raise PictureError("the driven line has no extent on the ground, so no picture can be "
                           "cropped to it; nothing was saved")
    margin = max(MARGIN_MIN_M, MARGIN_SHARE * max(span_x, span_y))
    min_x, max_x = float(lap_x.min() - margin), float(lap_x.max() + margin)
    min_y, max_y = float(lap_y.min() - margin), float(lap_y.max() + margin)
    max_px = max(256, int(source.max_px))
    if span_x >= span_y:
        width = max_px
        height = max(64, int(round(max_px * (max_y - min_y) / (max_x - min_x))))
    else:
        height = max_px
        width = max(64, int(round(max_px * (max_x - min_x) / (max_y - min_y))))
    # one scale for both axes, so the service draws the bbox without stretching it (a WMS maps the
    # bbox onto WIDTH x HEIGHT exactly; a bbox whose aspect is off by a pixel would shear the image)
    metre_per_px = max((max_x - min_x) / width, (max_y - min_y) / height)
    centre_x = (min_x + max_x) / 2.0
    centre_y = (min_y + max_y) / 2.0
    half_x = metre_per_px * width / 2.0
    half_y = metre_per_px * height / 2.0
    min_x, max_x = centre_x - half_x, centre_x + half_x
    min_y, max_y = centre_y - half_y, centre_y + half_y
    pixel_to_utm = np.array([
        [metre_per_px, 0.0, min_x],
        [0.0, -metre_per_px, max_y],
        [0.0, 0.0, 1.0],
    ])
    try:
        pixel_to_game = np.linalg.inv(game_to_utm) @ pixel_to_utm
    except np.linalg.LinAlgError as exc:
        raise PictureError("the fitted map cannot be inverted, so the picture cannot be placed; "
                           "nothing was saved") from exc
    matrix = [float(pixel_to_game[0, 0]), float(pixel_to_game[0, 1]), float(pixel_to_game[0, 2]),
              float(pixel_to_game[1, 0]), float(pixel_to_game[1, 1]), float(pixel_to_game[1, 2])]
    stored = table.anchor.get("residual_m") or {}
    sentence = (f"Placed by fitting lap {int(lap)} to the real map: "
                if lap is not None else "Placed by fitting the driven line to the real map: ")
    sentence += f"the line lies within {median:.1f} m of the mapped track at half the places measured"
    if in_window:
        sentence += (f" ({window[0]:,.0f}–{window[1]:,.0f} m of the lap, the part the map covers; the "
                     "rest is placed by the same fit)")
    sentence += "."
    fit = {
        "method": ("rigid 2-D map (rotation, uniform scale, translation) from the recorded x/z line "
                   "to the OpenStreetMap ring at the stored anchor's arc correspondence; worst 30 % "
                   "of the points trimmed"),
        "source": "game x/z to " + source.crs,
        "scale": round(float(abs(q)), 6),
        "rotation_deg": round(math.degrees(math.atan2(q.imag, q.real)), 3),
        "points": int(mask.size),
        "inliers": int(mask.sum()),
        "residual_m": _stats(residual[mask]),
        "residual_all_m": _stats(residual),
        "window_m": [window[0], window[1]] if in_window else None,
        "stored_residual_m": dict(stored) if stored else None,
        "projection_residual_m": round(projection_residual, 3),
        "metre_per_px": round(metre_per_px, 4),
        "lap": lap,
        "sentence": sentence,
    }
    return {"pixel_to_game": matrix,
            "image": {"width": int(width), "height": int(height)},
            "bbox": {"crs": source.crs, "minx": round(min_x, 3), "miny": round(min_y, 3),
                     "maxx": round(max_x, 3), "maxy": round(max_y, 3)},
            "fit": fit}


def _apply_affine(matrix: np.ndarray, x: np.ndarray, z: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return (matrix[0, 0] * x + matrix[0, 1] * z + matrix[0, 2],
            matrix[1, 0] * x + matrix[1, 1] * z + matrix[1, 2])


# ============================================================================================
# 3. The download: one WMS GetMap request, only when the driver asks
# ============================================================================================
def wms_url(source: Source, bbox: Mapping[str, float], width: int, height: int) -> str:
    """The one GetMap address for this track's box: WMS 1.3.0, EPSG:25832, easting/northing."""
    params = {
        "SERVICE": "WMS",
        "VERSION": "1.3.0",
        "REQUEST": "GetMap",
        "LAYERS": source.layer,
        "STYLES": "",
        "CRS": source.crs,
        "BBOX": (f"{float(bbox['minx']):.3f},{float(bbox['miny']):.3f},"
                 f"{float(bbox['maxx']):.3f},{float(bbox['maxy']):.3f}"),
        "WIDTH": str(int(width)),
        "HEIGHT": str(int(height)),
        "FORMAT": source.fmt,
    }
    return source.url + "?" + urllib.parse.urlencode(params)


class _SameHost(urllib.request.HTTPRedirectHandler):
    """A map service may move its answer on its own host, never send the app to another one."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        asked, sent = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if sent.scheme != "https" or sent.hostname != asked.hostname:
            raise urllib.error.URLError("it pointed to another address, which was not followed")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _whole_picture(data: bytes) -> bool:
    """Is the picture's own end mark in the file? A cut-off one opens, half grey.

    Looked for after the picture's data begins, not at the very end: phones add their own bytes, or a
    short film, behind the picture. Inside the data a `FF` is always followed by `00` or a restart
    mark, so the first `FF D9` there is the end; a small preview in the header has an end mark too,
    and is before it.
    """
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return b"IEND\xaeB`\x82" in data
    index, size = 2, len(data)
    while index + 4 <= size:
        if data[index] != 0xFF:
            index += 1
            continue
        marker = data[index + 1]
        if marker == 0xDA:
            return data.find(b"\xff\xd9", index) >= 0
        if marker == 0xFF or marker == 0x00 or marker == 0xD8 or 0xD0 <= marker <= 0xD7:
            index += 1 if marker == 0xFF else 2
            continue
        index += 2 + int.from_bytes(data[index + 2:index + 4], "big")
    return False


def _exif_turned(segment: bytes) -> bool:
    """Does a JPEG's EXIF block say the picture is stored on its side (orientation 5 to 8)?

    A phone stores a photo as the sensor saw it and says how to turn it; the browser turns it, so
    the size the page works with has to be the turned one.
    """
    if segment[:6] != b"Exif\x00\x00":
        return False
    tiff = segment[6:]
    order = {b"II": "little", b"MM": "big"}.get(tiff[:2])
    if order is None or len(tiff) < 14:
        return False
    at = int.from_bytes(tiff[4:8], order)
    count = int.from_bytes(tiff[at:at + 2], order)
    for index in range(min(count, 512)):
        entry = tiff[at + 2 + 12 * index:at + 14 + 12 * index]
        if len(entry) < 12:
            return False
        if int.from_bytes(entry[:2], order) == 0x0112:
            return 5 <= int.from_bytes(entry[8:10], order) <= 8
    return False


def _request_bytes(url: str, *, opener: Callable[..., Any] | None, timeout: float, limit: int,
                   what: str) -> bytes:
    """One GET, bounded in time and size; every failure a sentence. `opener(request, timeout)`."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    stated: int | None = None
    try:
        if opener is None:
            until = time.monotonic() + timeout
            with urllib.request.build_opener(_SameHost()).open(request, timeout=timeout) as answer:
                text = str(answer.headers.get("Content-Length") or "").strip()
                stated = int(text) if text.isdigit() else None
                pieces: list[bytes] = []
                held = 0
                while held <= limit:
                    piece = answer.read(256 * 1024)
                    if not piece:
                        break
                    pieces.append(piece)
                    held += len(piece)
                    if time.monotonic() > until:
                        raise TimeoutError("the answer was still arriving")
                body = b"".join(pieces)
        else:
            answer = opener(request, timeout)
            if hasattr(answer, "read"):
                body = answer.read(limit + 1)
                try:
                    answer.close()
                except Exception:
                    pass
            else:
                body = bytes(answer)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            text = exc.read(4096).decode("utf-8", "replace")
            detail = _service_exception(text) or ""
        except Exception:
            detail = ""
        raise PictureError(f"{what} answered HTTP {exc.code}"
                           + (f": {detail}" if detail else "")
                           + "; nothing was saved") from exc
    except urllib.error.URLError as exc:
        raise PictureError(f"{what} could not be reached ({exc.reason}); check the internet "
                           "connection and try again; nothing was saved") from exc
    except (TimeoutError, OSError) as exc:
        raise PictureError(f"{what} did not answer within {timeout:g} s ({exc}); nothing was "
                           "saved") from exc
    except http.client.HTTPException as exc:
        raise PictureError(f"the answer of {what} was cut off ({type(exc).__name__}); nothing was "
                           "saved, try again") from exc
    if len(body) > limit:
        raise PictureError(f"{what} answered with more than {limit // (1024 * 1024)} MB; nothing "
                           "was saved")
    if not body:
        raise PictureError(f"{what} answered with nothing; nothing was saved")
    if stated is not None and len(body) != stated:
        raise PictureError(f"the answer of {what} was cut off: {len(body):,} of {stated:,} bytes "
                           "arrived; nothing was saved, try again")
    return bytes(body)


def _service_exception(text: str) -> str | None:
    """The message of a WMS `ServiceException` in an XML or JSON error body, or None."""
    match = re.search(r"<ServiceException[^>]*>(.*?)</ServiceException>", text, re.S | re.I)
    if match:
        cleaned = re.sub(r"<[^>]+>", " ", match.group(1))
        return " ".join(cleaned.split())[:300] or None
    if text.lstrip().startswith("<"):
        cleaned = re.sub(r"<[^>]+>", " ", text)
        cleaned = " ".join(cleaned.split())
        return cleaned[:200] or None
    return None


def image_info(data: bytes) -> tuple[str, int, int]:
    """(media type, width, height) of PNG or JPEG bytes — the header only, no image library.

    Every other byte string raises `PictureError` with a sentence, so a service error page or a
    renamed file is never served to the browser as a picture.
    """
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        if len(data) < 24 or data[12:16] != b"IHDR":
            raise PictureError("the PNG file has no image header; nothing was saved")
        width = int.from_bytes(data[16:20], "big")
        height = int.from_bytes(data[20:24], "big")
        if width <= 0 or height <= 0:
            raise PictureError("the PNG file states a picture of no size; nothing was saved")
        return "image/png", width, height
    if data[:2] == b"\xff\xd8":
        index = 2
        size = len(data)
        turned = False
        strays = 0
        while index + 4 <= size:
            if data[index] != 0xFF:
                strays += 1
                if strays > 65536:
                    break                # a stray byte between two markers is read over, no more
                index += 1
                continue
            marker = data[index + 1]
            if marker == 0xFF:           # fill bytes before a marker
                index += 1
                continue
            if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                index += 2
                continue
            if index + 4 > size:
                break
            length = int.from_bytes(data[index + 2:index + 4], "big")
            if length < 2:
                break
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB,
                          0xCD, 0xCE, 0xCF):
                if index + 9 > size:
                    break
                height = int.from_bytes(data[index + 5:index + 7], "big")
                width = int.from_bytes(data[index + 7:index + 9], "big")
                if width <= 0 or height <= 0:
                    raise PictureError("the JPEG file states a picture of no size; nothing was "
                                       "saved")
                return ("image/jpeg", height, width) if turned else ("image/jpeg", width, height)
            if marker == 0xE1 and not turned:
                turned = _exif_turned(data[index + 4:index + 2 + length])
            index += 2 + length
        raise PictureError("the JPEG file has no size in its header; nothing was saved")
    raise PictureError("the file is not a PNG or JPEG picture; nothing was saved")


def download(game: object, track: object, layout: object, folder: str | Path, *,
             lap: int | None = None, track_length_m: float | None = None,
             opener: Callable[..., Any] | None = None, now: datetime | None = None,
             timeout: float = REQUEST_TIMEOUT_S,
             source: Source | None = None) -> dict[str, Any]:
    """Download this track's picture once and keep it under the state root; return its record.

    The only function in the app that reaches the picture service, and it is called by one route
    when the driver presses the download button. Raises `PictureError` with a sentence; nothing is
    written when anything fails.
    """
    source = source or source_for(game, track, layout)
    if source is None:
        raise PictureError("Sim Coach has no free aerial picture listed for this track; load your "
                           "own picture and mark three places on it instead")
    key = track_key(game, track, layout)
    with _one_at_a_time():
        _refuse_own(key)
        there, problem = read_meta(key)
        if there is not None and problem is None and there.get("kind") == "wms" \
                and _from_source(there, source) and _image_problem(key, there) is None:
            back = there                     # another window has put it back, or downloaded it, already
        else:
            back = _put_back(key, source)
    if back is not None:
        return {**back, "was_kept": True}
    number, xs, zs, ds = _lap_line(Path(folder), lap)
    placed = fit_map(game, track, layout, xs, zs, ds, track_length_m=track_length_m, lap=number,
                     source=source)
    url = wms_url(source, placed["bbox"], placed["image"]["width"], placed["image"]["height"])
    body = _request_bytes(url, opener=opener, timeout=timeout, limit=MAX_DOWNLOAD_BYTES,
                          what="the picture service")
    head = body.lstrip()[:1]
    if head in (b"<", b"{"):
        # a WMS error report (or any text page) is not a picture, and its own words are more use
        # to the driver than "not a PNG or JPEG"
        detail = _service_exception(body.decode("utf-8", "replace"))
        raise PictureError("the picture service answered with an error instead of a picture"
                           + (f": {detail}" if detail else "")
                           + "; nothing was saved")
    media, width, height = image_info(body)
    if not _whole_picture(body):
        raise PictureError("the picture was cut off on the way; nothing was saved, try again")
    wanted = (int(placed["image"]["width"]), int(placed["image"]["height"]))
    if (width, height) != wanted:
        raise PictureError(
            f"the picture service answered a {width} by {height} picture for a request of "
            f"{wanted[0]} by {wanted[1]} pixels; a stretched picture would put the line in the "
            "wrong place, so nothing was saved")
    stamp = now or datetime.now(timezone.utc)
    year = stamp.year
    extension = "png" if media == "image/png" else "jpg"
    filename = f"picture.{extension}"
    key = track_key(game, track, layout)
    meta: dict[str, Any] = {
        "schema": SCHEMA,
        "game": game,
        "track": track,
        "layout": layout,
        "key": key,
        "kind": "wms",
        "image": {"file": filename, "media_type": media, "width": width, "height": height,
                  "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()},
        "source": {
            "name": source.name,
            "label": source.label(),
            "service": source.service,
            "url": source.url,
            "request": url,
            "layer": source.layer,
            "crs": source.crs,
            "licence": source.licence,
            "licence_url": source.licence_url,
            "provider": source.provider,
            "read_utc": source.read_utc,
            "note": source.note,
        },
        "attribution": source.credit(year),
        "downloaded_utc": stamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "bbox": placed["bbox"],
        "pixel_to_game": placed["pixel_to_game"],
        "fit": placed["fit"],
    }
    with _one_at_a_time():
        _refuse_own(key)                     # one may have been loaded while this was on its way
        write_picture(key, body, meta, filename=filename)
    return meta


# ============================================================================================
# 4. The driver's own picture, and the marks that place it
# ============================================================================================
def store_upload(game: object, track: object, layout: object, data: bytes,
                 *, now: datetime | None = None) -> dict[str, Any]:
    """Keep a picture the driver loaded from the PC; it has no place on the map until fitted."""
    if not data:
        raise PictureError("the picture file was empty; nothing was saved")
    if len(data) > MAX_DRIVER_BYTES:
        raise PictureError(f"the picture is larger than {MAX_DRIVER_BYTES // (1024 * 1024)} MB; "
                           "nothing was saved")
    media, width, height = image_info(data)
    if not _whole_picture(data):
        raise PictureError("the picture file is not complete; nothing was saved")
    if width < 64 or height < 64:
        raise PictureError(f"the picture is only {width} by {height} pixels, too small to place a "
                           "line on; nothing was saved")
    stamp = now or datetime.now(timezone.utc)
    key = track_key(game, track, layout)
    extension = "png" if media == "image/png" else "jpg"
    filename = f"picture.{extension}"
    meta: dict[str, Any] = {
        "schema": SCHEMA,
        "game": game,
        "track": track,
        "layout": layout,
        "key": key,
        "kind": "driver",
        "image": {"file": filename, "media_type": media, "width": width, "height": height,
                  "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()},
        "source": {"name": "your own picture", "label": "your own picture", "licence": "",
                   "note": "a picture the driver loaded from this PC; nothing was sent anywhere"},
        "attribution": "",
        "uploaded_utc": stamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "bbox": None,
        "pixel_to_game": None,
        "marks": [],
        "fit": None,
    }
    with _one_at_a_time():
        _keep_download(key)                  # the downloaded picture it replaces stays on this PC
        write_picture(key, data, meta, filename=filename)
    return meta


def fit_marks(game: object, track: object, layout: object,
              pairs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """`_fit_marks`, with no other window changing the picture between its reading and its writing."""
    with _one_at_a_time():
        return _fit_marks(game, track, layout, pairs)


def _fit_marks(game: object, track: object, layout: object,
               pairs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Fit the picture to the game's `x/z` from the driver's marked places and save the result.

    Each pair is one place: `u, v` in picture pixels and `x, z` in the game's metres. Both a
    turned and a mirrored similarity are fitted; the better one is kept unless the two explain the
    marks equally well (a symmetric or collinear set of places), which is refused in words. At
    least three places are required: two are always joined exactly by a turn and by a mirror alike.
    """
    key = track_key(game, track, layout)
    meta, problem = read_meta(key)
    if problem is not None:
        raise PictureError(problem)
    if meta is None:
        raise PictureError("no picture of your own is loaded for this track yet; load one first")
    if meta.get("kind") != "driver":
        raise PictureError("the picture on this track was downloaded from a map service and already "
                           "has its own fit; load a picture of your own to mark places on it")
    image = meta.get("image") or {}
    width = float(image.get("width") or 0)
    height = float(image.get("height") or 0)
    clean: list[tuple[float, float, float, float, float | None]] = []
    for index, pair in enumerate(pairs or [], start=1):
        try:
            u = float(pair["u"])
            v = float(pair["v"])
            x = float(pair["x"])
            z = float(pair["z"])
        except (KeyError, TypeError, ValueError) as exc:
            raise PictureError(f"mark {index} does not carry a picture position and a line "
                               "position; nothing was saved") from exc
        if not all(math.isfinite(value) for value in (u, v, x, z)):
            raise PictureError(f"mark {index} has a number that is not finite; nothing was saved")
        if not (0.0 <= u <= width and 0.0 <= v <= height):
            raise PictureError(f"mark {index} lies outside the picture; nothing was saved")
        distance = pair.get("d")
        try:
            distance = float(distance) if distance is not None else None
        except (TypeError, ValueError):
            distance = None
        clean.append((u, v, x, z, distance))
    if len(clean) < 3:
        raise PictureError(f"{len(clean)} place(s) marked: at least 3 are needed, because two places "
                           "are joined exactly by a mirror as well as by a turn; nothing was saved")
    pixels = [complex(u, v) for u, v, _x, _z, _d in clean]
    points = [complex(x, z) for _u, _v, x, z, _d in clean]
    # a set of marks on one straight line (in the picture and on the line) cannot tell a turn from
    # a mirror; measure how far the marks spread sideways, in metres, and refuse a pencil line
    spread_px = _sideways_spread(pixels)
    spread_m = _sideways_spread(points)
    if spread_px < 4.0 or spread_m < 5.0:
        raise PictureError("the marked places lie on one straight line; add a place off the line "
                           "so the picture can be turned the right way; nothing was saved")
    fits: list[dict[str, Any]] = []
    for reflected in (False, True):
        if reflected:
            a = np.array([value.conjugate() for value in pixels], complex)
        else:
            a = np.array(pixels, complex)
        b = np.array(points, complex)
        q, t = _lsq_similarity(a, b)
        residual = np.abs(q * a + t - b)
        fits.append({"reflected": reflected, "q": q, "t": t, "residual": residual,
                     "median": float(np.median(residual))})
    fits.sort(key=lambda item: item["median"])
    best, other = fits[0], fits[1]
    if best["median"] > FIT_MAX_MEDIAN_M:
        raise PictureError(f"the marks disagree with one shape by a median of "
                           f"{best['median']:.1f} m; check each place and try again; nothing was "
                           "saved")
    if abs(best["median"] - other["median"]) <= max(0.25, 0.1 * other["median"]):
        raise PictureError("the marked places are too symmetric to tell a turn from a mirror: the "
                           "two shapes fit equally well. Add a place that breaks the symmetry; "
                           "nothing was saved")
    q, t, reflected = best["q"], best["t"], bool(best["reflected"])
    residual = best["residual"]
    qr, qi = q.real, q.imag
    if reflected:
        matrix = [qr, qi, t.real, qi, -qr, t.imag]
    else:
        matrix = [qr, -qi, t.real, qi, qr, t.imag]
    saved_marks = []
    for index, (u, v, x, z, distance) in enumerate(clean):
        saved_marks.append({"u": round(u, 2), "v": round(v, 2), "x": round(x, 2), "z": round(z, 2),
                            "d": None if distance is None else round(distance, 1),
                            "residual_m": round(float(residual[index]), 2)})
    median = float(np.median(residual))
    meta["pixel_to_game"] = [float(value) for value in matrix]
    meta["marks"] = saved_marks
    meta["fit"] = {
        "method": ("closed-form similarity (rotation, uniform scale, translation"
                   + (", mirrored" if reflected else "") + ") fitted to the driver's marked places"),
        "reflected": reflected,
        "scale_m_per_px": round(float(abs(q)), 4),
        "rotation_deg": round(math.degrees(math.atan2(q.imag, q.real)), 3),
        "residual_m": {"median": round(median, 2),
                       "max": round(float(np.max(residual)), 2)},
        "marks": len(clean),
        "sentence": (
            "Placed by the 3 places you marked (three places fix a picture exactly; a fourth "
            "place would show how well they agree)"
            + (", picture mirrored" if reflected else "")
            if len(clean) == 3 else
            f"Placed by {len(clean)} places you marked: median {median:.1f} m disagreement across "
            f"the marks" + (", picture mirrored" if reflected else "")),
    }
    write_meta(key, meta)
    return meta


def _sideways_spread(points: Sequence[complex]) -> float:
    """How far a set of 2-D points spreads across its own longest axis, in their own units."""
    array = np.asarray(points, complex)
    if array.size < 2:
        return 0.0
    centred = array - array.mean()
    axis = complex(centred[np.argmax(np.abs(centred))])
    if abs(axis) <= 0.0:
        return 0.0
    unit = axis / abs(axis)
    sideways = (centred * unit.conjugate()).imag
    return float(sideways.max() - sideways.min())


# ============================================================================================
# 5. What the pages draw
# ============================================================================================
def _esc(value: object) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _no_source_words(state_of: Mapping[str, Any]) -> str:
    if state_of.get("unplaced"):
        return ("A free aerial picture exists for this track, but this layout has not been fitted to "
                "the real map yet, so it could not be put under the line")
    return "Sim Coach has no free aerial picture listed for this track"


def panel_html(session_id: str, state_of: Mapping[str, Any], *, lap: int | None = None) -> str:
    """The Lines tab's picture controls: download when there is none, show/dim/off when there is.

    Everything here is server-rendered text and controls; the script that remembers the show/dim
    choice and starts the one download is `controls_js`, appended after the map's own script. No
    request leaves the PC until the download button is pressed.
    """
    session = quote(str(session_id), safe="")
    base = f"/session/{session}/map-picture"
    meta = state_of.get("meta") if state_of.get("present") else None
    if meta:
        matrix = meta.get("pixel_to_game")
        label = str((meta.get("source") or {}).get("label") or "picture")
        problems = str(state_of.get("problem") or "")
        if not (isinstance(matrix, list) and len(matrix) == 6):
            return ("<div class='satbar' id='satpanel'><span class='muted'>Your picture is loaded "
                    "for this track but not placed yet — mark three places on it.</span>"
                    f" <a href='{base}'>Mark the places&hellip;</a>"
                    + (f" <span class='muted'>{_esc(problems)}</span>" if problems else "")
                    + "</div>")
        fit_sentence = str((meta.get("fit") or {}).get("sentence") or "")
        return (
            "<div class='satbar' id='satpanel'>"
            "<label><input type='checkbox' id='satpictureon' checked> Show the picture under the "
            "line</label>"
            "<label class='muted'>dim <input type='range' id='satdim' min='0' max='90' step='10' "
            "value='40'></label>"
            "<span class='muted' id='satdimword'>40 %</span>"
            f"<a href='{base}'>Change or remove&hellip;</a>"
            "</div>"
            f"<p class='muted satnote'>{_esc(label)}. {_esc(fit_sentence)}</p>")
    source = state_of.get("source")
    problem = str(state_of.get("problem") or "")
    parts = ["<div class='satbar' id='satpanel'>"]
    if source is not None:
        url = f"{base}/download" + (f"?lap={int(lap)}" if lap else "")
        parts.append(
            "<span class='muted'>No picture under the line yet.</span>"
            + (f"<button id='satdownload' data-kept='1' data-url='{_esc(url)}'>Put the aerial picture "
               "back</button><span class='muted satnote'>It is still on this PC: nothing is "
               "downloaded.</span><span id='satmsg' class='msg muted' role='status'></span>"
               if state_of.get("kept") else
               f"<button id='satdownload' data-url='{_esc(url)}'>Download the aerial picture for "
               "this track</button>"
            f"<span class='muted satnote'>{_esc(source.name)}, licence "
            f"{_esc(source.licence)}; the source is named on the picture. 4.8 MB on the 24 h "
            "layout, 1.65 m of ground a dot, kept on this PC and used offline.</span>"
            "<span id='satmsg' class='msg muted' role='status'></span>"))
    elif problem:
        parts.append("<span class='muted'>No picture under the line yet — the picture could not "
                     "be used.</span>")
    else:
        parts.append("<span class='muted'>No picture under the line yet. "
                     + _no_source_words(state_of)
                     + "; load one of your own and mark three places on it.</span>")
    parts.append(f"<a href='{base}'>Load your own picture&hellip;</a>")
    if problem:
        parts.append(f"<span class='muted satproblem'>{_esc(problem)}</span>")
    parts.append("</div>")
    return "".join(parts)


def payload(session_id: str, state_of: Mapping[str, Any]) -> dict[str, Any] | None:
    """The picture block of the Lines page's payload, or None when there is nothing to draw."""
    if not state_of.get("present"):
        return None
    meta = state_of.get("meta") or {}
    matrix = meta.get("pixel_to_game")
    if not (isinstance(matrix, list) and len(matrix) == 6):
        return None
    image = meta.get("image") or {}
    try:
        width = int(image["width"])
        height = int(image["height"])
        numbers = [float(value) for value in matrix]
    except (KeyError, TypeError, ValueError):
        return None
    session = quote(str(session_id), safe="")
    mark = fingerprint(meta)
    return {"url": f"/session/{session}/map-picture/image" + (f"?v={mark}" if mark else ""),
            "width": width, "height": height,
            "matrix": numbers, "attribution": str(meta.get("attribution") or ""),
            "kind": str(meta.get("kind") or ""), "dim": 40}


def controls_js() -> str:
    """The Lines tab's picture controls: remember show/dim, redraw, and the one download click.

    A separate block after the map's own script, so the map script does not grow a second reason to
    fail: `render` is the map's own function and the picture's state is `window.simcoachSatellite`,
    which `_lines_script` reads when it draws. Storage keys are the browser's own, like the motion
    and colour switches.
    """
    return r"""
(function () {
  var ON_KEY = 'simcoach.satellite';
  var DIM_KEY = 'simcoach.satellite.dim';
  var sat = window.simcoachSatellite = window.simcoachSatellite || {on: true, dim: 40};
  try { sat.on = localStorage.getItem(ON_KEY) !== 'off'; } catch (error) {}
  try {
    var raw = localStorage.getItem(DIM_KEY);
    if (raw !== null && raw !== '') {
      var stored = Number(raw);
      if (isFinite(stored)) sat.dim = Math.max(0, Math.min(90, Math.round(stored / 10) * 10));
    }
  } catch (error) {}
  var box = document.getElementById('satpictureon');
  var slider = document.getElementById('satdim');
  var word = document.getElementById('satdimword');
  function paint() {
    if (box) box.checked = !!sat.on;
    if (slider) slider.value = String(sat.dim);
    if (word) word.textContent = sat.dim + ' %';
  }
  function redraw() { if (typeof render === 'function') render(); }
  if (box) {
    box.addEventListener('change', function () {
      sat.on = !!box.checked;
      try { localStorage.setItem(ON_KEY, sat.on ? 'on' : 'off'); } catch (error) {}
      redraw();
    });
  }
  if (slider) {
    slider.addEventListener('input', function () {
      var value = Number(slider.value);
      sat.dim = isFinite(value) ? Math.max(0, Math.min(90, Math.round(value / 10) * 10)) : 40;
      if (word) word.textContent = sat.dim + ' %';
      try { localStorage.setItem(DIM_KEY, String(sat.dim)); } catch (error) {}
      redraw();
    });
  }
  var button = document.getElementById('satdownload');
  if (button && typeof fetch === 'function') {
    button.addEventListener('click', function () {
      var msg = document.getElementById('satmsg');
      button.disabled = true;
      if (msg) msg.textContent = button.getAttribute('data-kept') ? 'putting it back\u2026'
        : 'downloading the picture\u2026 (one request, up to 2 minutes)';
      fetch(button.getAttribute('data-url'), {method: 'POST', cache: 'no-store'}).then(
        function (answer) {
          return answer.json().catch(function () { return {}; }).then(
            function (payload) {
              if (!answer.ok) throw new Error((payload && payload.detail) ||
                ('the download failed (' + answer.status + ')'));
              if (msg) msg.textContent = (payload && payload.sentence) || 'downloaded';
              window.location.reload();
            });
        }).catch(function (error) {
          button.disabled = false;
          if (msg) msg.textContent = String(error && error.message ? error.message : error);
        });
    });
  }
  paint();
  if (sat.on !== true || sat.dim !== 40) redraw();
})();
"""


# ------------------------------------------------------------------------------------------ the
# picture page: load a picture, mark the places, fit and save
_PAGE_CSS = """
:root { --bg: #fff; --fg: #1d1d1f; --muted: #6b6b70; --border: #d8d8de; --panel: #fff;
        --sel: #1d4ed8; --line: #1d4ed8; --accent: #b91c1c; }
html.theme-grey { --bg: #f2f2f4; --fg: #1d1d1f; --muted: #5c5c62; --border: #cfcfd6;
        --panel: #fbfbfc; --sel: #1d4ed8; --line: #1d4ed8; --accent: #a51d17; }
html.theme-dark { --bg: #16171a; --fg: #e8e8ec; --muted: #a0a0aa; --border: #33343a;
        --panel: #1f2024; --sel: #7aa2ff; --line: #7aa2ff; --accent: #ff8a80; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; background: var(--bg); color: var(--fg); }
body { font: 15px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; max-width: 68rem;
       margin: 1.6rem auto; padding: 0 1rem 3rem; }
a { color: var(--sel); }
h1 { font-size: 1.35rem; margin: .6rem 0 .2rem; }
h2 { font-size: 1.02rem; margin: 1.4rem 0 .3rem; }
.muted { color: var(--muted); }
.note { font-size: .82rem; }
.tools { display: flex; align-items: center; gap: .6rem; font-size: .85rem; color: var(--muted); }
.tools .grow { flex: 1; }
button { font: inherit; font-size: .85rem; padding: .28rem .7rem; border: 1px solid var(--border);
         border-radius: 6px; background: var(--panel); color: var(--fg); cursor: pointer; }
button[disabled] { opacity: .5; cursor: default; }
input[type=file] { font: inherit; font-size: .85rem; }
.msg { font-size: .84rem; }
.msg.bad { color: var(--accent); }
.themes { display: flex; gap: .35rem; }
.themes button { width: 1.1rem; height: 1.1rem; padding: 0; border-radius: 3px; border: 1px solid var(--muted); }
.themes button.on { outline: 2px solid var(--sel); outline-offset: 1px; }
.themes button.t-white { background: #fff; }
.themes button.t-grey { background: #d9d9de; }
.themes button.t-dark { background: #16171a; }
.pairs { display: grid; grid-template-columns: 1fr 1fr; gap: .9rem; align-items: start; }
.pairs figure { margin: 0; }
.pairs figcaption { font-size: .78rem; color: var(--muted); margin: 0 0 .2rem; }
.pairs svg { width: 100%; height: auto; display: block; border: 1px solid var(--border);
             border-radius: 8px; background: var(--panel); cursor: crosshair; }
.pairs svg.pic { touch-action: manipulation; }
table.pairs-table { border-collapse: collapse; margin: .7rem 0; font-size: .82rem; width: 100%; }
table.pairs-table th, table.pairs-table td { text-align: left; padding: .15rem .45rem;
         border-bottom: 1px solid var(--border); }
table.pairs-table td.num { font-variant-numeric: tabular-nums; }
.step { font-size: .88rem; margin: .5rem 0 .2rem; }
.acts { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; margin: .5rem 0; }
@media (max-width: 760px) { .pairs { grid-template-columns: 1fr; } }
"""

_THEME_HEAD = (
    "<script>try { document.documentElement.className = 'theme-' + "
    "(localStorage.getItem('simcoach.theme') || 'white'); } catch (error) {}</script>"
)

_THEME_SCRIPT = """
(function () {
  var key = 'simcoach.theme';
  var buttons = Array.prototype.slice.call(document.querySelectorAll('.themes button'));
  function mark(mode) {
    for (var i = 0; i < buttons.length; i += 1) {
      buttons[i].classList.toggle('on', buttons[i].getAttribute('data-theme') === mode);
    }
  }
  var current = 'white';
  try { current = localStorage.getItem(key) || 'white'; } catch (error) { current = 'white'; }
  document.documentElement.className = 'theme-' + current;
  mark(current);
  buttons.forEach(function (button) {
    button.addEventListener('click', function () {
      current = button.getAttribute('data-theme');
      document.documentElement.className = 'theme-' + current;
      try { localStorage.setItem(key, current); } catch (error) {}
      mark(current);
    });
  });
})();
"""


def _document(title: str, body: str, script: str = "") -> str:
    return (
        "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{_esc(title)}</title>{_THEME_HEAD}"
        f"<style>{_PAGE_CSS}</style></head><body>{body}"
        + (f"<script>{script}</script>" if script else "")
        + "</body></html>")


def _tools(session_id: str, tab: str = "lines") -> str:
    session = quote(str(session_id), safe="")
    return (
        "<div class=\"tools\">"
        f"<a href=\"/session/{session}?tab={_esc(tab)}\">&larr; back to the drive</a>"
        "<span class=\"grow\"></span>"
        "<span class=\"themes\" role=\"group\" aria-label=\"colour mode\">"
        "<button type=\"button\" class=\"t-white\" data-theme=\"white\" title=\"white\"></button>"
        "<button type=\"button\" class=\"t-grey\" data-theme=\"grey\" title=\"light grey\"></button>"
        "<button type=\"button\" class=\"t-dark\" data-theme=\"dark\" title=\"dark\"></button></span>"
        "</div>")


def refusal_page(session_id: str, sentence: str, *, title: str = "Picture under the line") -> str:
    """A sentence and the way back, for a picture page that cannot be made."""
    session = quote(str(session_id), safe="")
    body = (
        f"{_tools(session_id)}<main><h1>{_esc(title)}</h1>"
        f"<p>{_esc(sentence)}</p>"
        f"<p><a href=\"/session/{session}?tab=lines\">&larr; back to the drive</a></p></main>")
    return _document(title + " — Sim Coach", body)


def _line_payload(folder: Path, report: Mapping[str, Any]) -> tuple[list[list[float]],
                                                                     dict[str, float], int] | None:
    """The reference lap's line for the marking page: points, the view that fits them, the lap."""
    from analysis import charts

    candidates: list[int] = []
    for value in [report.get("reference_lap"), report.get("best_lap")] + \
            [row.get("number") for row in (report.get("laps") or [])]:
        if value is None:
            continue
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if number not in candidates:
            candidates.append(number)
    entry = None
    for number in candidates[:6]:
        try:
            geometry = charts.lines(folder, [number])
        except Exception:
            continue
        laps = geometry.get("laps") or []
        if laps and any(x is not None for x in (laps[0].get("x_m") or [])):
            entry = laps[0]
            break
    if not entry:
        return None
    points: list[list[float]] = []
    for x, z, d in zip(entry.get("x_m") or [], entry.get("z_m") or [],
                       entry.get("distance_m") or []):
        if x is None or z is None:
            continue
        points.append([float(x), float(z), float(d if d is not None else 0.0)])
    if len(points) < 2:
        return None
    xs = [p[0] for p in points]
    zs = [p[1] for p in points]
    x0, x1, z0, z1 = min(xs), max(xs), min(zs), max(zs)
    pad = max((x1 - x0) * 0.08, (z1 - z0) * 0.08, 10.0)
    vx, vz = x0 - pad, z0 - pad
    vw, vh = max(x1 - x0, 1.0) + 2 * pad, max(z1 - z0, 1.0) + 2 * pad
    scale = min(540.0 / vw, 400.0 / vh)
    ox = 10.0 + (560.0 - vw * scale) / 2.0
    oy = 10.0 + (420.0 - vh * scale) / 2.0
    return points, {"x": round(vx, 3), "z": round(vz, 3), "scale": scale,
                    "ox": round(ox, 3), "oy": round(oy, 3), "w": 560.0, "h": 420.0}, int(entry["number"])


def mark_page_html(folder: str | Path, report: Mapping[str, Any], *,
                   session_id: str | None = None) -> str:
    """The picture page: load a picture of your own, mark places, fit and save; or download one."""
    folder = Path(folder)
    session_id = session_id or folder.name
    session = quote(str(session_id), safe="")
    base = f"/session/{session}/map-picture"
    game, track, layout = report.get("game"), report.get("track"), report.get("layout")
    state_of = picture_state(game, track, layout)
    meta = state_of.get("meta") if state_of.get("present") else None
    source: Source | None = state_of.get("source")
    title = f"{track or 'this track'} {layout or ''}".strip()
    payload_line = _line_payload(folder, report)
    if payload_line is None:
        return refusal_page(session_id,
                            "This drive has no x/z positions to draw a line on, so a picture "
                            "cannot be placed under it. AMS2 records positions through the native "
                            "source, not through SimHub.")
    points, view, lap_number = payload_line

    # -- what is on this track now
    current: list[str] = []
    if meta is not None:
        image = meta.get("image") or {}
        label = str((meta.get("source") or {}).get("label") or "picture")
        attribution = str(meta.get("attribution") or "")
        fit_sentence = str((meta.get("fit") or {}).get("sentence") or "")
        current.append(f"<p><strong>{_esc(label)}</strong> — {int(image.get('width') or 0)} × "
                       f"{int(image.get('height') or 0)} pixels."
                       + (f" {_esc(attribution)}" if attribution else "") + "</p>")
        if fit_sentence:
            current.append(f"<p class=\"muted note\">{_esc(fit_sentence)}</p>")
        current.append(f"<p class=\"acts\"><button id=\"remove\" data-seen=\"{fingerprint(meta)}\""
                       + (" data-kept=\"1\">Take it off the map" if meta.get("kind") == "wms"
                          else ">Remove the picture") + "</button>"
                       "<span id=\"removemsg\" class=\"msg muted\" role=\"status\"></span></p>")
    else:
        if state_of.get("problem"):
            # what is there cannot be shown: let the driver clear it away
            current.append(f"<p class=\"msg bad\">{_esc(state_of['problem'])}</p>"
                           "<p class=\"acts\"><button id=\"remove\" data-seen=\"\">Remove what is left "
                           "of it</button><span id=\"removemsg\" class=\"msg muted\" role=\"status\">"
                           "</span></p>")
        current.append("<p class=\"muted\">No picture for this track yet.</p>")
        if source is not None:
            url = f"{base}/download" + f"?lap={int(lap_number)}"
            current.append(
                "<p class=\"acts\"><button id=\"download\" "
                + ("data-kept=\"1\" " if state_of.get("kept") else "") +
                f"data-url=\"{_esc(url)}\">"
                + ("Put the aerial picture back (it is still on this PC)" if state_of.get("kept")
                   else "Download the aerial picture for this track") + "</button>"
                f"<span class=\"msg muted\" id=\"downloadmsg\" role=\"status\"></span></p>"
                + ("<p class=\"muted note\">It was downloaded before and set aside: nothing is asked "
                   "from the map service.</p>" if state_of.get("kept") else
                f"<p class=\"muted note\">One download from the {_esc(source.name)} ("
                f"licence {_esc(source.licence)}), kept on this PC and used offline "
                "afterwards; the source is named on the picture. 4.8 MB on the 24 h Nordschleife "
                "layout, 1.65 m of ground a dot.</p>"))
        else:
            current.append("<p class=\"muted note\">" + _no_source_words(state_of) + ". Load a picture of your own below — a photo, a "
                           "screenshot or a printed map — and mark three places on it.</p>")

    # -- the picture's own box and the line's, for the marking panel
    marks_section = ""
    marks_payload: dict[str, Any] = {"session": session, "lap": lap_number, "view": view,
                                     "points": points, "hasPicture": False, "fitted": False}
    if meta is not None and meta.get("kind") == "driver":
        image = meta.get("image") or {}
        width = int(image.get("width") or 0)
        height = int(image.get("height") or 0)
        matrix = meta.get("pixel_to_game")
        fitted = isinstance(matrix, list) and len(matrix) == 6
        polyline = " ".join(
            f"{view['ox'] + (x - view['x']) * view['scale']:.1f},"
            f"{view['oy'] + (z - view['z']) * view['scale']:.1f}" for x, z, _d in points)
        marks_payload.update({"hasPicture": True, "fitted": bool(fitted),
                              "width": width, "height": height, "image": f"{base}/image",
                              "matrix": matrix if fitted else None,
                              "marks": meta.get("marks") or []})
        marks_section = (
            "<section id=\"markssec\">"
            "<h2>Mark the places on it</h2>"
            "<p class=\"note\">Find the same place on both pictures: click it on your picture, "
            "then click it on the line. Start with the start/finish line and two corners — three "
            "places are needed, and more places make the fit better. A place off the existing "
            "line is ignored.</p>"
            "<div class=\"pairs\">"
            "<figure><figcaption>Your picture — click a place</figcaption>"
            f"<svg id=\"picsvg\" class=\"pic\" viewBox=\"0 0 {width} {height}\" "
            f"style=\"aspect-ratio:{width}/{height}\" role=\"img\" "
            "aria-label=\"your picture, click a place on it\">"
            f"<image x=\"0\" y=\"0\" width=\"{width}\" height=\"{height}\" "
            f"preserveAspectRatio=\"none\" href=\"{_esc(f'{base}/image')}\"/></svg></figure>"
            "<figure><figcaption>The line of lap "
            f"{int(lap_number)} — click the same place</figcaption>"
            "<svg id=\"linesvg\" class=\"line\" viewBox=\"0 0 560 420\" "
            "style=\"aspect-ratio:560/420\" role=\"img\" "
            "aria-label=\"the driven line, click the same place on it\">"
            f"<polyline points=\"{polyline}\" fill=\"none\" stroke=\"var(--line)\" "
            "stroke-width=\"1.6\"/></svg></figure>"
            "</div>"
            "<p class=\"step\" id=\"markstep\">Click a place on your picture.</p>"
            "<table class=\"pairs-table\" id=\"pairtable\"><thead><tr><th>#</th>"
            "<th>picture (px)</th><th>lap distance</th><th>line (m)</th><th></th></tr></thead>"
            "<tbody></tbody></table>"
            "<p class=\"acts\"><button id=\"fit\" disabled>Fit and save</button>"
            "<button id=\"clear\">Clear the marks</button>"
            "<span id=\"fitmsg\" class=\"msg\" role=\"status\"></span></p>"
            "</section>")

    body = (
        f"{_tools(session_id)}<main>"
        f"<h1>Picture under the line — {_esc(title)}</h1>"
        "<p class=\"muted note\">The Lines tab draws your laps on the track. A picture "
        "underneath shows where the corners are. One picture per track, kept on this PC and "
        "used offline afterwards; nothing is sent anywhere.</p>"
        f"<section><h2>The picture</h2>{''.join(current)}</section>"
        "<section><h2>Load a picture of your own</h2>"
        "<p class=\"note\">A photo, a screenshot or a printed map — PNG or JPEG, up to 25 MB. "
        "It stays on this PC. Loading one replaces the picture this track has now.</p>"
        "<p class=\"acts\"><input type=\"file\" id=\"file\" accept=\"image/png,image/jpeg\">"
        "<button id=\"upload\">Use this picture</button>"
        "<span id=\"uploadmsg\" class=\"msg\" role=\"status\"></span></p></section>"
        f"{marks_section}"
        f"<p class=\"muted note\"><a href=\"/session/{session}?tab=lines\">"
        "&larr; back to the Lines map</a></p>"
        "</main>")

    data = json.dumps(marks_payload, separators=(",", ":")).replace("<", "\\u003c")
    script = (
        "const MARKS = " + data + ";\n" + _MARKS_JS + "\n" + _THEME_SCRIPT)
    return _document(f"Picture under the line — {title}", body, script)


_MARKS_JS = r"""
(function () {
  var base = '/session/' + encodeURIComponent(MARKS.session) + '/map-picture';
  function show(id, text, bad) {
    var node = document.getElementById(id);
    if (!node) return;
    node.textContent = text || '';
    node.className = bad ? 'msg bad' : 'msg muted';
  }
  async function postJson(url, body) {
    var options = {method: 'POST', cache: 'no-store'};
    if (body !== undefined) {
      options.headers = {'Content-Type': 'application/json'};
      options.body = JSON.stringify(body);
    }
    var answer = await fetch(url, options);
    var payload = {};
    try { payload = await answer.json(); } catch (error) { payload = {}; }
    if (!answer.ok) throw new Error((payload && payload.detail) || ('the request failed (' + answer.status + ')'));
    return payload;
  }
  var download = document.getElementById('download');
  if (download) {
    download.addEventListener('click', function () {
      download.disabled = true;
      show('downloadmsg', download.getAttribute('data-kept') ? 'putting it back\u2026'
           : 'downloading the picture\u2026 (one request, up to 2 minutes)', false);
      postJson(download.getAttribute('data-url')).then(function (payload) {
        show('downloadmsg', (payload && payload.sentence) || 'downloaded', false);
        window.location.reload();
      }).catch(function (error) {
        download.disabled = false;
        show('downloadmsg', String(error && error.message ? error.message : error), true);
      });
    });
  }
  var remove = document.getElementById('remove');
  if (remove) {
    remove.addEventListener('click', function () {
      if (!remove.getAttribute('data-kept') && !remove.getAttribute('data-sure')) {
        remove.setAttribute('data-sure', '1');
        remove.textContent = 'Yes, remove it';
        show('removemsg', 'The picture and the places marked on it are deleted from this PC. Press '
             + 'again to remove them.', false);
        return;
      }
      remove.disabled = true;
      postJson(base + '/remove?seen=' + encodeURIComponent(remove.getAttribute('data-seen') || ''))
        .then(function () { window.location.reload(); })
        .catch(function (error) {
          remove.disabled = false;
          show('removemsg', String(error && error.message ? error.message : error), true);
        });
    });
  }
  var upload = document.getElementById('upload');
  if (upload) {
    upload.addEventListener('click', async function () {
      var input = document.getElementById('file');
      var file = input && input.files && input.files[0];
      if (!file) { show('uploadmsg', 'choose a picture file first', true); return; }
      upload.disabled = true;
      show('uploadmsg', 'loading the picture\u2026', false);
      try {
        var answer = await fetch(base + '/upload', {
          method: 'POST', cache: 'no-store', body: file,
          headers: {'Content-Type': file.type || 'application/octet-stream'}});
        var payload = {};
        try { payload = await answer.json(); } catch (error) { payload = {}; }
        if (!answer.ok) throw new Error((payload && payload.detail) || ('the upload failed (' + answer.status + ')'));
        show('uploadmsg', (payload && payload.sentence) || 'loaded', false);
        window.location.reload();
      } catch (error) {
        upload.disabled = false;
        show('uploadmsg', String(error && error.message ? error.message : error), true);
      }
    });
  }
  var picsvg = document.getElementById('picsvg');
  var linesvg = document.getElementById('linesvg');
  var fitButton = document.getElementById('fit');
  var clearButton = document.getElementById('clear');
  var table = document.getElementById('pairtable');
  if (!picsvg || !linesvg || !table) return;
  var width = Number(MARKS.width) || 1;
  var height = Number(MARKS.height) || 1;
  var view = MARKS.view;
  var pairs = [];
  var pending = null;
  var ns = 'http://www.w3.org/2000/svg';
  function picturePoint(event) {
    var rect = picsvg.getBoundingClientRect();
    var u = (event.clientX - rect.left) / Math.max(rect.width, 1) * width;
    var v = (event.clientY - rect.top) / Math.max(rect.height, 1) * height;
    return [u, v];
  }
  function linePoint(event) {
    var rect = linesvg.getBoundingClientRect();
    var sx = (event.clientX - rect.left) / Math.max(rect.width, 1) * view.w;
    var sy = (event.clientY - rect.top) / Math.max(rect.height, 1) * view.h;
    return [view.x + (sx - view.ox) / view.scale, view.z + (sy - view.oy) / view.scale];
  }
  function nearestOnLine(x, z) {
    var best = -1, bestD = Infinity;
    for (var i = 0; i < MARKS.points.length; i += 1) {
      var p = MARKS.points[i];
      var d = (p[0] - x) * (p[0] - x) + (p[1] - z) * (p[1] - z);
      if (d < bestD) { bestD = d; best = i; }
    }
    if (best < 0) return null;
    var near = MARKS.points[best];
    var out = {x: near[0], z: near[1], d: near[2], gap: Math.sqrt(bestD)};
    // the line is drawn every ~20 m, so the nearest sample would move a placed mark up to 10 m
    // along the road: project the click onto the two segments beside it instead
    for (var k = Math.max(0, best - 1); k < Math.min(MARKS.points.length - 1, best + 1); k += 1) {
      var p0 = MARKS.points[k], p1 = MARKS.points[k + 1];
      var dx = p1[0] - p0[0], dz = p1[1] - p0[1];
      var len2 = dx * dx + dz * dz;
      if (len2 <= 0) continue;
      var t = Math.max(0, Math.min(1, ((x - p0[0]) * dx + (z - p0[1]) * dz) / len2));
      var qx = p0[0] + t * dx, qz = p0[1] + t * dz;
      var gap = Math.hypot(x - qx, z - qz);
      if (gap < out.gap) out = {x: qx, z: qz, d: p0[2] + t * (p1[2] - p0[2]), gap: gap};
    }
    return out;
  }
  function draw() {
    while (picsvg.lastChild && picsvg.lastChild.tagName !== 'image') picsvg.removeChild(picsvg.lastChild);
    while (linesvg.lastChild && linesvg.lastChild.tagName !== 'polyline') linesvg.removeChild(linesvg.lastChild);
    for (var i = 0; i < pairs.length; i += 1) {
      var pair = pairs[i];
      var p = document.createElementNS(ns, 'circle');
      p.setAttribute('cx', String(pair.u)); p.setAttribute('cy', String(pair.v));
      p.setAttribute('r', '14'); p.setAttribute('fill', 'none');
      p.setAttribute('stroke', '#f59e0b'); p.setAttribute('stroke-width', String(width / 220));
      picsvg.appendChild(p);
      var t = document.createElementNS(ns, 'text');
      t.setAttribute('x', String(pair.u + 20)); t.setAttribute('y', String(pair.v - 14));
      t.setAttribute('font-size', String(width / 34)); t.setAttribute('fill', '#f59e0b');
      t.setAttribute('font-weight', '700'); t.textContent = String(i + 1);
      picsvg.appendChild(t);
      var lx = view.ox + (pair.x - view.x) * view.scale;
      var ly = view.oy + (pair.z - view.z) * view.scale;
      var m = document.createElementNS(ns, 'circle');
      m.setAttribute('cx', String(lx)); m.setAttribute('cy', String(ly));
      m.setAttribute('r', '7'); m.setAttribute('fill', 'none');
      m.setAttribute('stroke', '#f59e0b'); m.setAttribute('stroke-width', '2');
      linesvg.appendChild(m);
      var mt = document.createElementNS(ns, 'text');
      mt.setAttribute('x', String(lx + 10)); mt.setAttribute('y', String(ly - 8));
      mt.setAttribute('font-size', '14'); mt.setAttribute('fill', '#f59e0b');
      mt.setAttribute('font-weight', '700'); mt.textContent = String(i + 1);
      linesvg.appendChild(mt);
    }
    if (pending) {
      var ring = document.createElementNS(ns, 'circle');
      ring.setAttribute('cx', String(pending.u)); ring.setAttribute('cy', String(pending.v));
      ring.setAttribute('r', String(width / 60)); ring.setAttribute('fill', 'none');
      ring.setAttribute('stroke', '#f59e0b'); ring.setAttribute('stroke-width', String(width / 260));
      picsvg.appendChild(ring);
    }
    drawTable();
    if (fitButton) fitButton.disabled = pairs.length < 3;
  }
  function drawTable() {
    var body = table.querySelector('tbody');
    if (!body) return;
    body.innerHTML = '';
    for (var i = 0; i < pairs.length; i += 1) {
      var pair = pairs[i];
      var row = document.createElement('tr');
      var cells = [String(i + 1),
        Math.round(pair.u) + ', ' + Math.round(pair.v),
        (pair.d === null || pair.d === undefined) ? '\u2014' : Math.round(pair.d) + ' m',
        Math.round(pair.x) + ', ' + Math.round(pair.z) + ' m'];
      for (var c = 0; c < cells.length; c += 1) {
        var cell = document.createElement('td');
        cell.className = 'num'; cell.textContent = cells[c];
        row.appendChild(cell);
      }
      var last = document.createElement('td');
      var drop = document.createElement('button');
      drop.textContent = 'Remove';
      (function (index) {
        drop.addEventListener('click', function () {
          pairs.splice(index, 1); pending = null;
          show('markstep', 'Click a place on your picture.', false);
          draw();
        });
      })(i);
      last.appendChild(drop);
      row.appendChild(last);
      body.appendChild(row);
    }
  }
  picsvg.addEventListener('click', function (event) {
    var point = picturePoint(event);
    if (point[0] < 0 || point[1] < 0 || point[0] > width || point[1] > height) return;
    pending = {u: point[0], v: point[1]};
    show('markstep', 'Now click the same place on the line of lap ' + MARKS.lap + '.', false);
    draw();
  });
  linesvg.addEventListener('click', function (event) {
    if (!pending) {
      show('markstep', 'Click a place on your picture first.', false);
      return;
    }
    var point = linePoint(event);
    var near = nearestOnLine(point[0], point[1]);
    if (!near || near.gap > 250) {
      show('markstep', 'That place is not on the line; click on or close to the drawn line.', true);
      return;
    }
    pairs.push({u: pending.u, v: pending.v, x: near.x, z: near.z, d: near.d});
    pending = null;
    show('markstep', 'Place ' + pairs.length + ' added. Click the next place on your picture.',
         false);
    draw();
  });
  if (clearButton) {
    clearButton.addEventListener('click', function () {
      pairs = []; pending = null;
      show('markstep', 'Click a place on your picture.', false);
      show('fitmsg', '', false);
      draw();
    });
  }
  if (fitButton) {
    fitButton.addEventListener('click', function () {
      fitButton.disabled = true;
      show('fitmsg', 'fitting the picture to the line\u2026', false);
      postJson(base + '/fit', {pairs: pairs}).then(function (payload) {
        show('fitmsg', (payload && payload.sentence) || 'saved', false);
        fitButton.disabled = false;
      }).catch(function (error) {
        fitButton.disabled = false;
        show('fitmsg', String(error && error.message ? error.message : error), true);
      });
    });
  }
  for (var i = 0; i < (MARKS.marks || []).length; i += 1) {
    var saved = MARKS.marks[i];
    pairs.push({u: saved.u, v: saved.v, x: saved.x, z: saved.z, d: saved.d});
  }
  draw();
})();
"""
