"""The real-world picture under the driven line: satellite, aerial, or the driver's own.

The Lines tab draws every lap from the recording's own `x/z` positions. This module adds a picture
underneath them: a world satellite picture, a sharper aerial picture where a free source is listed
for the track, or a picture the driver loads from the PC. Nothing here runs while a page is drawn
and nothing here runs on its own: a download starts only when the driver presses a button, and the
only other way a picture arrives is a file the driver loads from the PC. Each picture is downloaded
once, kept under the state root (`.cache/satellite/<track>/<kind>/`) and used offline afterwards;
switching between the pictures, taking one off the map, loading the driver's own in between,
leaving the page and restarting never asks a network again. Taking a downloaded picture off the map
moves it to `kept/<track>/<kind>/`, so putting it back asks nothing either.

Sources (read from the services' own pages on 2026-12-20)
---------------------------------------------------------
* **Satellite, whole world** — EOX Sentinel-2 cloudless 2025, `https://tiles.maps.eox.at/wms`,
  WMS 1.1.1, layer `s2cloudless-2025`, EPSG:4326, image/jpeg, CC BY-NC-SA 4.0 by its own
  Capabilities: for the driver's own use, not for commercial use. 10 m of ground a dot, as every free
  satellite picture of the whole world; the credit is drawn on the picture.
* **Aerial, Nürburgring** — Rheinland-Pfalz DOP20, `https://geo4.service24.rlp.de/wms/rp_dop20.fcgi`,
  WMS 1.3.0, layer `rp_dop20`, EPSG:25832, MaxWidth/MaxHeight 10000, 20 cm a pixel. Its
  Capabilities say `geldleistungsfrei, Datenlizenz Deutschland – Namensnennung – Version 2.0`
  (`dl-de/by-2-0`), with the required attribution
  "©GeoBasis-DE / LVermGeoRP (Jahr des Datenbezugs), dl-de/by-2-0, http://www.lvermgeo.rlp.de
  [Daten bearbeitet]". One whole-lap overview is 2048 px on its long side; the sharp close-up is a
  strip of 768 px (153.6 m) squares at 0.2 m a pixel that cover the driven line with 40 m either
  side — 270 pieces for the 24 h Nordschleife (overview 2000 x 2048, 1,134,610 bytes). Pieces are
  served from the cache by `/session/<id>/map-picture/tile/aerial/<n>`, drawn only when in view,
  and the whole-lap overview is drawn while the view is wide. The page says the MB before the
  button is pressed: estimated 29,771,550 bytes (28.4 MB) in 271 files; measured 30,890,277 bytes
  in 59.25 s over one kept-alive HTTPS connection (tiles 72,749–139,884 bytes each, median 111,806).
* **Aerial, USA (Laguna Seca, Sebring)** — USGS NAIP Plus,
  `https://imagery.nationalmap.gov/arcgis/rest/services/USGSNAIPPlus/ImageServer/exportImage`,
  at most 4000 x 4000 pixels an export. Its own metadata (2026-12-20) reads `allowCopy: true` and
  `copyrightText: "USGS, USDA, The National Map: Orthoimagery. March 12, 2025."`; the usgs.gov
  copyrights-and-credits page answered HTTP 405 to an automated request that day, so that policy
  page itself was not read here. A 64 x 64 px export took 28.5 s and answered image/jpeg.
* **Aerial, Imola** — Emilia-Romagna's orthophoto of 2022, `https://servizigis.regione.emilia-romagna.it/wms/rer2022_rgb`,
  layer `RER2022_RGB`, EPSG:25832, 20 cm a pixel, CC BY 4.0 (the region's own catalogue page).
* **Not listed** — Monza: Lombardy's aerial pictures belong to the agency that flew them and the region may use
  them for its own offices only; the national service (2012) forbids keeping a copy on a PC.
* **The driver's own picture** — PNG or JPEG up to 25 MB on `/session/<id>/map-picture`, placed
  by marking at least three places on it and on the line; the same closed-form similarity is used.

The fit, and what is exact
--------------------------
The picture's own place in the world is exact: the service stamps the image with a bounding box
(EPSG:25832 metres for RLP, longitude/latitude for EOX and USGS) and the pixels are a linear grid
inside it. Where the driven line sits on that picture is a **fit**: the recorded `x/z` plane and
the real world differ by a rotation, a scale and a translation (the corner-name table's anchor), or,
for a layout with no stored anchor, the optional `core/satellite_fit.fit_line` when that module is
present. On the Nürburgring 24 h layout the stored fit is a median 1.64 m from the driven line to
the mapped track on the 4,351–25,052 m part the OpenStreetMap relation covers (p95 4.36 m, max
9.86 m); this module re-fits that rigid map from the lap being viewed and records its own residual
in the cache record (measured 1.62 m). A bad fit is refused in a sentence. A track nobody has
fitted gets the own-picture three-marks path.

The picture on the page
-----------------------
Pictures are served as bytes to the browser: `/session/<id>/map-picture/image/<kind>` for the
satellite picture and the aerial overview, `/session/<id>/map-picture/tile/aerial/<n>` for a sharp
piece, and the old `/session/<id>/map-picture/image?v=<mark>` answered from whichever kind carries
that mark. The page composes the record's 2 x 3 affine matrix with its own camera, so the picture
zooms and pans with the line. The choice — satellite (first, the default), aerial (only where one
exists), the driver's own picture, or none — is a plain form the server remembers per track under
the state root (`<track>/choice.json`), so it survives a reload, a restart and a browser without
scripts. The dim slider stays in the browser's own storage. A satellite dot is about 10 m: when
the driver zooms in past what that can carry, the map says so in a sentence and fades the picture.
The source's attribution is drawn on the picture itself, over the image.

Measured (Python 3.12, 2026-12-20)
----------------------------------
* The 12 Dec Nordschleife 24 h layout (lap spans 6,115 x 6,275 m, 120 m margin): RLP overview
  3999 x 4096 px at 4096 was 4,824,418 bytes in 14.7 s (1.65 m/px); at 2048 the overview is about
  0.8 MB (3.2 m/px). On one kept-alive HTTPS connection a 768 px piece took about 0.2 s after a
  1.8 s handshake; the piece plan around the real line is 270 pieces, about 27 MB
  (measured above).
* The fit over the 12 Dec native drive's lap 2: inlier median 1.62 m against the stored table's
  1.64 m; the 2-D fit takes 0.025 s (numpy, closed form) and reading the lap 0.02 s with the
  answers already stored.
* The relation's lat/lon to EPSG:25832 is solved by the standard UTM series; the affine map from
  the relation's local east/north frame to EPSG:25832 leaves 0.017 m at worst over the 1,068 ring
  nodes.
"""

from __future__ import annotations

import contextlib
import hashlib
import html
import http.client
import io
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
from dataclasses import dataclass, replace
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

#: The picture kinds a track can hold side by side: a world satellite picture, an aerial picture
#: where a free source is listed, and the driver's own picture.
KINDS = ("satellite", "aerial", "driver")

#: What the Lines page lets the driver choose. `own` is the driver's own picture (`driver/`).
CHOICES = ("satellite", "aerial", "own", "none")
DEFAULT_CHOICE = "satellite"
CHOICE_SCHEMA = "simcoach.map-picture-choice/1"

#: The longest side of a downloaded aerial overview picture, in pixels. The sharp aerial pieces
#: carry the close-up; 2048 px is 3.2 m a pixel on the 24 h Nordschleife and about 0.8 MB.
MAX_PICTURE_PX = 2048
OVERVIEW_MAX_PX = 2048

#: The world satellite source is about 10 m a pixel. A source dot drawn wider than
#: `SATELLITE_SOFT_DOT_PX` page pixels is a smear, and the map says so in a sentence and fades.
SATELLITE_NOMINAL_M_PER_PX = 10.0
SATELLITE_MAX_PX = 2048
SATELLITE_SOFT_DOT_PX = 3.0
SATELLITE_HONESTY = ("Satellite picture: about 10 m a dot — this close it is soft.")

#: Sharp aerial pieces from a 0.2 m source (Rheinland-Pfalz DOP20): squares of 768 pixels
#: (153.6 m) covering the driven line with a 40 m strip either side. On the 24 h Nordschleife the
#: plan is 270 pieces, about 27 MB; the page says the MB before the button is pressed.
TILE_PIXEL_SIZE = 768
TILE_METRES_PER_PX = 0.2
TILE_SIZE_M = TILE_PIXEL_SIZE * TILE_METRES_PER_PX
TILE_BUFFER_M = 40.0
MAX_TILE_BYTES = 8 * 1024 * 1024

#: A rough share of bytes a pixel for a JPEG from a map service, measured on 2026-12-20:
#: 0.18 B/px (RLP DOP20), 0.13 B/px (EOX cloudless at 10 m), 0.36 B/px (a small USGS export).
JPEG_BYTES_PER_PX = 0.18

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

#: A sharp piece that did not arrive is asked for once more, after this many seconds.
RETRY_AFTER_S = 1.0

#: A named user agent, as the corner-name tool sends: identified and only when the driver asks.
USER_AGENT = "sim-coach map picture (Python urllib; one download when the driver asks)"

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
#: A geographic source (EPSG:4326) is boxed in longitude/latitude and its box corners are mapped
#: through the same UTM series; over 6 km the affine fit leaves 2.2 m at worst on the 24 h
#: Nordschleife (0.22 of a 10 m satellite pixel), so this looser bound is used for that box only.
GEO_PROJECTION_MAX_ERROR_M = 6.0

#: WGS84, for the UTM series (EPSG:25832 is ETRS89 / UTM zone 32N; ETRS89 and WGS84 differ by about
#: a metre, which is below the fit's own 1.64 m and does not move a pixel of a 1.65 m picture).
WGS84_A = 6378137.0
WGS84_F = 1.0 / 298.257223563
WGS84_E2 = WGS84_F * (2.0 - WGS84_F)
WGS84_EP2 = WGS84_E2 / (1.0 - WGS84_E2)
UTM_K0 = 0.9996
#: EPSG:25832 is zone 32. A picture asked for in longitude and latitude is worked out in the zone the
#: track itself lies in: the series is only good near its own meridian.
UTM_ZONE = 32


class PictureError(ValueError):
    """A picture that cannot be made, fitted or read, with the sentence the driver reads."""


@dataclass(frozen=True)
class Source:
    """One public picture service, with the licence and the attribution it requires."""

    name: str                 # the provider's short name for the page
    service: str              # the service's own title
    url: str                  # the GetMap or exportImage endpoint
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
    picture: str = "aerial"   # "satellite" or "aerial"
    api: str = "wms"          # "wms" or "arcgis_export"
    nominal_m_per_px: float = 0.2
    asked_m_per_px: float = 0.0           # how fine to ask, when finer than a dot smooths the picture
    tiles: bool = False       # sharp pieces can be downloaded from this service
    estimate_bytes_per_px: float = JPEG_BYTES_PER_PX
    overview_bytes_per_px: float = 0.0    # a whole-lap overview is busier than a piece
    timeout_s: float = REQUEST_TIMEOUT_S

    def label(self) -> str:
        return f"{self.name}, licence {self.licence}"

    def credit(self, year: int) -> str:
        return self.attribution.format(year=int(year))


#: The world satellite source, read from its own GetCapabilities on 2026-12-20: WMS 1.1.1, one layer a
#: year. `s2cloudless-2025` is "EOxCloudless ... by EOX IT Services GmbH (Contains modified Copernicus
#: Sentinel data 2025) released under Creative Commons Attribution-NonCommercial-ShareAlike 4.0". The
#: driver fetches it for themselves and nothing of it leaves this PC; only the layers of 2016 and 2017 may
#: be used commercially. A dot is 10 m whatever the year; asked for at 4 m the service smooths between them.
EOX_S2CLOUDLESS = Source(
    name="EOX Sentinel-2 cloudless 2025",
    service="EOX::Maps WMS (s2cloudless-2025, EPSG:4326)",
    url="https://tiles.maps.eox.at/wms",
    layer="s2cloudless-2025",
    crs="EPSG:4326",
    fmt="image/jpeg",
    licence="CC BY-NC-SA 4.0 (not for commercial use)",
    licence_url="https://creativecommons.org/licenses/by-nc-sa/4.0/",
    provider="EOX IT Services GmbH (contains modified Copernicus Sentinel data 2025)",
    attribution=("Sentinel-2 cloudless 2025 © EOX IT Services GmbH "
                 "(contains modified Copernicus Sentinel data 2025), CC BY-NC-SA 4.0"),
    max_px=SATELLITE_MAX_PX,
    read_utc="2026-12-20",
    note=("whole world, about 10 m of ground a dot; CC BY-NC-SA 4.0, so not for commercial use; the "
          "credit is drawn on the picture"),
    picture="satellite",
    api="wms",
    nominal_m_per_px=SATELLITE_NOMINAL_M_PER_PX,
    asked_m_per_px=4.0,
    tiles=False,
    estimate_bytes_per_px=0.12,
)

#: The sharp aerial source for the Nürburgring, read from its own GetCapabilities on 2026-12-20:
#: WMS 1.3.0, layer rp_dop20, EPSG:25832, MaxWidth/MaxHeight 10000, Fees "geldleistungsfrei,
#: Datenlizenz Deutschland – Namensnennung – Version 2.0" (dl-de/by-2-0).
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
    max_px=4096,
    read_utc="2026-12-20",
    note=("orthophotos at 20 cm per pixel, free of charge, licence dl-de/by-2-0; the source must "
          "be named, and a changed copy is marked [Daten bearbeitet]"),
    picture="aerial",
    api="wms",
    nominal_m_per_px=0.2,
    tiles=True,
    estimate_bytes_per_px=0.18,
    overview_bytes_per_px=0.27,  # measured 0.277 B/px on the 2000 x 2048 h Nordschleife overview
)

#: The sharp aerial source for Imola. The region's own catalogue page of the layer ("Ortofoto RER 2022
#: RGB", geoportale.regione.emilia-romagna.it, read 2026-12-20) states "Tipo di licenza: CC BY 4.0
#: (Creative Commons - Attribuzione)"; 20 cm a dot, EPSG:25832. The flight of 2023-24 covers only a part of
#: the circuit and that of 2025-26 none of it.
RER_2022 = Source(
    name="Emilia-Romagna orthophoto 2022",
    service="WMS Ortofoto RER 2022 RGB",
    url="https://servizigis.regione.emilia-romagna.it/wms/rer2022_rgb",
    layer="RER2022_RGB",
    crs="EPSG:25832",
    fmt="image/jpeg",
    licence="CC BY 4.0",
    licence_url="https://creativecommons.org/licenses/by/4.0/",
    provider="Regione Emilia-Romagna",
    attribution="Ortofoto RER 2022 © Regione Emilia-Romagna, CC BY 4.0",
    max_px=2048,
    read_utc="2026-12-20",
    note="orthophotos of 2022 at 20 cm a dot, free of charge, licence CC BY 4.0; the source is named",
    picture="aerial",
    api="wms",
    nominal_m_per_px=0.2,
    tiles=True,
    estimate_bytes_per_px=0.22,
    overview_bytes_per_px=0.30,
)

#: The US aerial source for Laguna Seca and Sebring, read from its own service metadata on
#: 2026-12-20: USGSNAIPPlus ImageServer, maxImageWidth/maxImageHeight 4000, allowCopy true,
#: copyrightText "USGS, USDA, The National Map: Orthoimagery. March 12, 2025." The usgs.gov
#: copyrights-and-credits page answered HTTP 405 to an automated request that day, so the
#: public-domain licence wording is the USGS data policy and the metadata's allowCopy, not a
#: licence page fetched here; a small export (64 x 64 px) took 28.5 s and answered image/jpeg.
USGS_NAIP = Source(
    name="USGS NAIP Plus (The National Map)",
    service="USGSNAIPPlus ImageServer (exportImage)",
    url="https://imagery.nationalmap.gov/arcgis/rest/services/USGSNAIPPlus/ImageServer",
    layer="",
    crs="EPSG:4326",
    fmt="image/jpeg",
    licence="USGS public domain",
    licence_url="https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits",
    provider="U.S. Geological Survey, USDA, The National Map: Orthoimagery",
    attribution="USGS, USDA, The National Map: Orthoimagery (public domain)",
    max_px=4000,
    read_utc="2026-12-20",
    note=("NAIP and high resolution orthoimagery, 0.3 m to 1 m a pixel, at most 4000 x 4000 "
          "pixels an export; service metadata allowCopy true; the usgs.gov policy page refused an "
          "automated request (HTTP 405) on 2026-12-20"),
    picture="aerial",
    api="arcgis_export",
    nominal_m_per_px=0.3,
    tiles=False,
    estimate_bytes_per_px=0.30,
    timeout_s=240.0,          # a 64 x 64 px export took 28.5 s; a full 4000 px one is not measured
)


def _norm(value: object) -> str:
    """Lowercase, umlauts transliterated, every run of other characters one space."""
    text = str(value or "").lower()
    for source, target in (("ä", "a"), ("ö", "o"), ("ü", "u"), ("ß", "ss")):
        text = text.replace(source, target)
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def source_for(game: object, track: object, layout: object = None, *,
               kind: str = "aerial") -> Source | None:
    """The listed free picture source for this game, track and kind, or None when there is none.

    The satellite source covers the whole world wherever the driven line can be fitted to the real
    map. The aerial source is listed only where a free service with a licence that was read covers
    the track: the Nürburgring (Rheinland-Pfalz DOP20), Imola (Emilia-Romagna 2022), Laguna Seca and
    Sebring (USGS NAIP Plus). Nothing is listed for Monza: Lombardy holds its aerial pictures for
    its own offices only, and the national service forbids keeping a copy.
    """
    if _norm(game) != "ams2":
        return None
    if kind == "satellite":
        return EOX_S2CLOUDLESS
    if kind != "aerial":
        return None
    name = _norm(track)
    if "nurburgring" in name:
        return RLP_DOP20
    if "imola" in name:
        return RER_2022
    if "laguna seca" in name or "sebring" in name:
        return USGS_NAIP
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
    """`<state root>/.cache/satellite`: the one place every track's pictures live."""
    return state.cache_directory(STORE_NAME)


def track_directory(key: str) -> Path:
    """`<store>/<key>`: one folder per track, holding one folder per picture kind and the choice."""
    return store_directory() / key


def kind_directory(key: str, kind: str) -> Path:
    """`<store>/<key>/<kind>`: one picture kind's record, image or pieces, and nothing else."""
    if kind not in KINDS:
        raise PictureError(f"unknown picture kind {kind!r}; nothing was saved")
    return track_directory(key) / kind


def picture_directory(key: str, kind: str = "driver") -> Path:
    """The folder that holds one kind of picture for this track.

    The default is the driver's own picture, as v0.4.9 kept it; every new caller names its kind.
    """
    return kind_directory(key, kind)


def _meta_path(key: str, kind: str = "driver") -> Path:
    return kind_directory(key, kind) / "meta.json"


def choice_path(key: str) -> Path:
    """`<store>/<key>/choice.json`: the Lines page's remembered choice for this track."""
    return track_directory(key) / "choice.json"


def _infer_kind(doc: Mapping[str, Any] | None) -> str:
    """Which kind a v0.4.7-v0.4.9 record is: it has `kind` (`wms` or `driver`) but no `picture`."""
    if not isinstance(doc, Mapping):
        return "aerial"
    picture = doc.get("picture")
    if picture in KINDS:
        return str(picture)
    return "driver" if doc.get("kind") == "driver" else "aerial"


def _clear_legacy(key: str, kind: str) -> None:
    """Remove a v0.4.7-v0.4.9 record at the track root once that kind lives in its own folder."""
    root = track_directory(key)
    legacy, problem = _read_record(root / "meta.json")
    if legacy is None or problem is not None or _infer_kind(legacy) != kind:
        return
    for name in ("meta.json", str((legacy.get("image") or {}).get("file") or "")):
        if not name or "/" in name or "\\" in name or name.startswith("."):
            continue
        try:
            (root / name).unlink(missing_ok=True)
        except OSError:
            pass
    try:
        root.rmdir()
    except OSError:
        pass


def _read_record(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    try:
        raw = path.read_text(encoding="utf-8")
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


def read_meta(key: str, kind: str = "driver") -> tuple[dict[str, Any] | None, str | None]:
    """(record, problem) for one picture kind of this track, from its own `meta.json`.

    A cache written before v0.4.10 keeps one picture at the track folder's root; its record says
    which kind it is and is read as that kind without asking the network again. Raises nothing: a
    missing record is `(None, None)`, and a record that exists but cannot be read is `(None,
    sentence)` — a damaged record is said, never drawn as a picture that is not there.
    """
    doc, problem = _read_record(_meta_path(key, kind))
    if doc is not None or problem is not None:
        return doc, problem
    legacy, legacy_problem = _read_record(track_directory(key) / "meta.json")
    if legacy is not None and _infer_kind(legacy) == kind:
        return legacy, None
    if legacy_problem is not None:
        return None, legacy_problem
    return None, None


def _image_problem(key: str, meta: Mapping[str, Any], kind: str = "driver", *,
                   pieces: bool = True) -> str | None:
    """Why the picture files the record names cannot be used, or None.

    Opens the file rather than stating it (a page render therefore makes no `Path.stat` call), and
    checks the size against the record so a half-written or replaced file is said, not drawn. With
    `pieces` off the sharp pieces are not looked at: the address of one piece checks that one.
    """
    image = meta.get("image") if isinstance(meta, Mapping) else None
    name = str(image.get("file") or "") if isinstance(image, Mapping) else ""
    if not plain_name(name):
        return "the picture record names no usable picture file; download the picture again"
    size: int | None = None
    for folder in (kind_directory(key, kind), track_directory(key)):
        try:
            with (folder / name).open("rb") as handle:
                size = os.fstat(handle.fileno()).st_size
            break
        except FileNotFoundError:
            continue
        except OSError:
            return "the picture file is held by another program; close it and load this page again"
    if size is None:
        return "the picture file is missing from the cache; download it again or load your own"
    recorded = image.get("bytes")
    if recorded is not None and str(recorded) != str(size):
        return "the picture file in the cache does not match its record; download it again"
    if meta.get("kind") == "tiles":
        tiles = meta.get("tiles")
        if not isinstance(tiles, list) or not tiles:
            return "the picture record names no sharp pieces; download the aerial picture again"
        if pieces:
            missing = _missing_pieces(kind_directory(key, kind), tiles)
            if missing:
                return (f"{missing} sharp piece(s) are missing from the cache; download the aerial "
                        "picture again")
    return None


def plain_name(name: str) -> bool:
    """A file name and nothing more: no folder, no drive, nothing hidden."""
    return bool(name) and Path(name).name == name and not name.startswith(".") \
        and not any(sign in name for sign in "/\\:")


def _missing_pieces(folder: Path, tiles: Sequence[Any]) -> int:
    """How many of the sharp pieces are not there whole. One look through the folder, not one each."""
    try:
        sizes = {item.name: item.stat().st_size for item in os.scandir(folder)}
    except OSError:
        sizes = {}
    missing = 0
    for tile in tiles:
        tile = tile if isinstance(tile, Mapping) else {}
        name = str(tile.get("file") or "")
        if not plain_name(name) or str(sizes.get(name)) != str(tile.get("bytes")):
            missing += 1
    return missing


def _valid_meta(key: str, kind: str, *, pieces: bool = True) -> tuple[dict[str, Any] | None, str | None]:
    """(record, problem) for one kind, with the picture file checked when the record is sound."""
    meta, problem = read_meta(key, kind)
    if meta is not None and problem is None:
        try:
            problem = _image_problem(key, meta, kind, pieces=pieces)
        except (TypeError, ValueError, AttributeError):
            problem = ("the picture record is damaged, so no picture is drawn; download the picture "
                       "again")
    if problem is not None:
        meta = None
    return meta, problem


def picture_meta(game: object, track: object, layout: object, kind: str, *,
                 pieces: bool = True) -> dict[str, Any]:
    """The small answer the image and piece routes need: key, record, problem, no fit, no network.

    The route of one sharp piece asks with `pieces` off: it checks its own piece, not all of them.
    """
    key = track_key(game, track, layout)
    meta, problem = _valid_meta(key, kind, pieces=pieces) if kind in KINDS else (None, f"unknown picture kind {kind!r}")
    return {"key": key, "kind": kind, "meta": meta, "problem": problem}


def picture_path(key: str, kind: str, meta: Mapping[str, Any]) -> Path:
    """Where a record's picture file sits: its kind folder, or the track root for a legacy cache."""
    name = str((meta.get("image") or {}).get("file") or "")
    for folder in (kind_directory(key, kind), track_directory(key)):
        candidate = folder / name
        if candidate.is_file():
            return candidate
    return kind_directory(key, kind) / name


def kept_directory(key: str, kind: str = "aerial") -> Path:
    """Where a downloaded picture waits after it was taken off the map, one folder per kind."""
    return store_directory() / "kept" / key / kind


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
    held = folder_lock.wait_acquire(store, BUSY_WAIT_S)
    if not held.held:
        if held.holder is None:                      # nobody holds it: the folder itself refuses
            raise PictureError("the app's folder for pictures cannot be written; nothing was changed")
        raise PictureError("another Sim Coach window is changing a picture; nothing was changed, "
                           "try again in a moment")
    try:
        yield
    finally:
        held.release()


def _from_source(meta: Mapping[str, Any] | None, source: Source | None) -> bool:
    """Is this record's picture one of this very map service and layer?"""
    said = (meta or {}).get("source")
    return (source is not None and isinstance(said, Mapping) and said.get("url") == source.url
            and said.get("layer") == source.layer)


def _move(source: Path, target: Path) -> None:
    """Rename a folder. Windows refuses while a file in it is being read: wait for that, a moment."""
    until = time.monotonic() + 2.0
    while True:
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if time.monotonic() > until:
                raise
            time.sleep(0.05)


def _swap_in(fresh: Path, target: Path) -> None:
    """Put a finished folder in the place of another. The old one is gone only once the new one is there."""
    aside = target.with_name(f"{target.name}.{uuid.uuid4().hex[:8]}.old")
    had = target.exists()
    if had:
        _move(target, aside)
    try:
        _move(fresh, target)
    except OSError:
        if had:
            _move(aside, target)
        raise
    shutil.rmtree(aside, ignore_errors=True)


def _mend(target: Path) -> None:
    """Tidy what a crash left beside `target`: half a copy goes, a whole old one comes back."""
    for left in target.parent.glob(f"{target.name}.*.old"):
        if target.exists():
            shutil.rmtree(left, ignore_errors=True)
        else:
            _move(left, target)                  # stopped between the two renames: the old one is whole
    for left in target.parent.glob(f"{target.name}.*.tmp"):
        shutil.rmtree(left, ignore_errors=True)


def _fresh_folder(target: Path) -> Path:
    """An empty folder beside `target`, to be filled and swapped in."""
    target.parent.mkdir(parents=True, exist_ok=True)
    _mend(target)
    fresh = target.with_name(f"{target.name}.{uuid.uuid4().hex[:8]}.tmp")
    fresh.mkdir()
    return fresh


def _kept(key: str, kind: str = "aerial") -> dict[str, Any] | None:
    """The record of a downloaded picture kept for this track and kind, when the picture is whole."""
    found = _kept_in(key, kind)
    return found[0] if found else None


def _kept_in(key: str, kind: str) -> tuple[dict[str, Any], Path] | None:
    """`_kept`, with the folder the whole picture lies in: its own, or the one v0.4.9 used."""
    folders = [kept_directory(key, kind)]
    legacy = store_directory() / "kept" / key
    for folder in folders + [legacy]:
        try:
            doc = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
            continue
        if folder == legacy and _infer_kind(doc) != kind:
            continue
        if doc.get("kind") not in ("wms", "tiles"):
            continue
        if doc.get("picture") not in (None, kind) and _infer_kind(doc) != kind:
            continue
        try:
            image = doc["image"]
            name = str(image["file"])
            if Path(name).name != name or "/" in name or "\\" in name or name.startswith("."):
                continue
            path = folder / name
            if not path.is_file() or path.stat().st_size != int(image["bytes"]):
                continue
            if doc.get("kind") == "tiles":
                tiles = doc.get("tiles")
                if not isinstance(tiles, list) or not tiles:
                    continue
                whole = True
                for tile in tiles:
                    tname = str((tile or {}).get("file") or "")
                    tpath = folder / tname
                    if (not tname or Path(tname).name != tname or "/" in tname or "\\" in tname
                            or not tpath.is_file()
                            or tpath.stat().st_size != int(tile.get("bytes", -1))):
                        whole = False
                        break
                if not whole:
                    continue
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        return doc, folder
    return None


def _keep_download(key: str, kind: str = "aerial") -> bool:
    """Set a downloaded picture aside, so that it never has to be downloaded a second time.

    Answers whether a whole copy is kept. A file that is only held by another program raises: the
    caller is about to take the picture away, and must not when it cannot be kept.
    """
    home, root = kind_directory(key, kind), track_directory(key)
    record = None
    for folder in (home, root):
        try:
            (folder / "meta.json").read_bytes()
        except FileNotFoundError:
            continue
        record = folder / "meta.json"
        break
    if record is None:
        return False
    meta, problem = read_meta(key, kind)
    if meta is None or problem or meta.get("kind") not in ("wms", "tiles"):
        return False
    image = meta.get("image")
    name = str(image.get("file") or "") if isinstance(image, Mapping) else ""
    if plain_name(name):
        for folder in (home, root):
            try:
                with (folder / name).open("rb"):
                    break                        # held by another program: raised, as for the record
            except FileNotFoundError:
                continue
    if _image_problem(key, meta, kind):
        return False
    target = kept_directory(key, kind)
    mark, already = fingerprint(meta), _kept(key, kind)
    if mark and already is not None and fingerprint(already) == mark \
            and already.get("kind") == meta.get("kind"):
        return True                              # this very picture is kept already
    names = [name] + [str((tile or {}).get("file") or "") for tile in meta.get("tiles") or []]
    # copied whole first and put in its place then: a kept copy is never deleted before its successor
    # is there
    fresh = _fresh_folder(target)
    try:
        for item in dict.fromkeys(names):
            shutil.copy2(home / item if (home / item).is_file() else root / item, fresh / item)
        shutil.copy2(record, fresh / "meta.json")
        _swap_in(fresh, target)
    finally:
        if fresh.exists():
            shutil.rmtree(fresh, ignore_errors=True)
    return _kept(key, kind) is not None


def _put_back(key: str, kind: str, source: Source) -> dict[str, Any] | None:
    """The kept picture of this very source, under the line again; None when there is none."""
    found = _kept_in(key, kind)
    if found is None or not _from_source(found[0], source):
        return None
    meta, folder = found
    older = store_directory() / "kept" / key     # where v0.4.9 set the one picture it knew aside
    names = [str(meta["image"]["file"])] + [str(tile["file"]) for tile in meta.get("tiles") or []]
    target = kind_directory(key, kind)
    try:
        fresh = _fresh_folder(target)
        try:
            for item in dict.fromkeys(names + ["meta.json"]):
                shutil.copy2(folder / item, fresh / item)
            _swap_in(fresh, target)
        finally:
            if fresh.exists():
                shutil.rmtree(fresh, ignore_errors=True)
    except OSError as exc:
        raise PictureError("the picture is still on this PC, but it could not be put back "
                           f"({exc.strerror or exc}); nothing was downloaded, try again in a moment") from exc
    _clear_legacy(key, kind)
    if folder == older:                          # a second copy that stays costs some disk, nothing else
        for item in names + ["meta.json"]:
            with contextlib.suppress(OSError):
                (folder / item).unlink()
        with contextlib.suppress(OSError):
            folder.rmdir()
    else:
        shutil.rmtree(folder, ignore_errors=True)
    return meta


#: The optional blind-fit module (`core/satellite_fit.py`): it works out a fit for a layout with
#: no stored corner-name anchor when it is present in the tree. Nothing else here depends on it;
#: without it an unfitted layout keeps the own-picture three-marks path.
#: A small memo of the last blind fits so one page's satellite and aerial estimates fit once.
_BLIND_FIT_MEMO: dict[tuple[Any, ...], Any] = {}


def _fit_module() -> Any:
    try:
        from core import satellite_fit
    except Exception:
        return None
    return satellite_fit if hasattr(satellite_fit, "fit_line") else None


#: The last answer of `placeable` per (game, track, layout): the corner-name tables and the
#: OpenStreetMap relation dumps are shipped files that do not change while the app runs, and one
#: look-up lists the data folder three times — a page render must not pay that on every visit.
_PLACEABLE_MEMO: dict[tuple[str, str, str], bool] = {}


def placeable(game: object, track: object, layout: object = None) -> bool:
    """Can a downloaded picture be put under the line of this layout?

    True where the corner-name table has a measured anchor, or where the optional blind-fit module
    is present and the track has a catalogued OpenStreetMap relation dump that assembles into a
    closed ring to fit the line to (the fit itself still runs per lap at download time and refuses
    a bad one in a sentence).
    """
    from analysis import names as names_mod

    memo_key = (str(game or ""), str(track or ""), str(layout or ""))
    cached = _PLACEABLE_MEMO.get(memo_key)
    if cached is not None:
        return cached

    answer = False
    try:
        table = names_mod.load(game, track, layout)
        if bool(table.available) and table.anchor_status() == "measured":
            answer = True
    except Exception:
        pass
    if not answer and _fit_module() is not None:
        try:
            from analysis import gazetteer

            resolution = gazetteer.resolve(game, track, layout)
            if resolution is not None:
                doc = _relation_doc(resolution)
                if doc is not None:
                    ring = gazetteer.assemble(doc)
                    answer = bool(ring.closed and len(ring.east) >= 3 and ring.length_m > 0)
        except Exception:
            answer = False
    _PLACEABLE_MEMO[memo_key] = answer
    return answer


def read_choice(game: object, track: object, layout: object = None) -> str:
    """The Lines page's remembered choice for this track; "" when the driver has not chosen yet."""
    try:
        doc = json.loads(choice_path(track_key(game, track, layout)).read_text(encoding="utf-8"))
        value = str((doc or {}).get("choice") or "")
        return value if value in CHOICES else ""
    except (OSError, ValueError, TypeError, AttributeError):
        return ""


def _first_choice(kinds: Mapping[str, Mapping[str, Any]]) -> str:
    """What is shown before the driver has chosen: a picture that is there, or the sharpest to get."""
    for choice, kind in (("own", "driver"), ("aerial", "aerial"), ("satellite", "satellite")):
        if (kinds.get(kind) or {}).get("present"):
            return choice
    return "aerial" if (kinds.get("aerial") or {}).get("placeable") else DEFAULT_CHOICE


def write_choice(game: object, track: object, layout: object, kind: str) -> str:
    """Remember the Lines page's choice for this track, under the state root; return it."""
    if kind not in CHOICES:
        raise PictureError(f"the picture choice {kind!r} is not one of satellite, aerial, own, none; "
                           "nothing was changed")
    key = track_key(game, track, layout)
    if kind == "aerial":
        aerial_source = source_for(game, track, layout, kind="aerial")
        meta, _problem = _valid_meta(key, "aerial")
        if aerial_source is None and meta is None and _kept(key, "aerial") is None:
            raise PictureError("Sim Coach has no free aerial picture listed for this track, so "
                               "aerial is not offered; nothing was changed")
    directory = track_directory(key)
    directory.mkdir(parents=True, exist_ok=True)
    from core.session import _replace_with_retry

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    tmp = directory / f"choice.{uuid.uuid4().hex[:8]}.tmp"      # two windows may save at once
    tmp.write_text(json.dumps({"schema": CHOICE_SCHEMA, "choice": kind,
                               "updated_utc": stamp}, indent=1, sort_keys=True), encoding="utf-8")
    try:
        _replace_with_retry(tmp, directory / "choice.json", in_place=False)
    finally:
        tmp.unlink(missing_ok=True)
    return kind


def read_choice_problem(key: str) -> str | None:
    """A sentence when a choice file exists but cannot be read, or None when it is sound or absent."""
    path = choice_path(key)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return "the remembered picture choice could not be read; choose the picture again"
    if not isinstance(doc, dict) or doc.get("choice") not in CHOICES:
        return "the remembered picture choice is not one this version knows; choose the picture again"
    return None


def choice_options(kinds: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """The choices the Lines page offers: the sharp aerial picture first, where one exists."""
    aerial = kinds.get("aerial") or {}
    there = aerial.get("source") is not None or aerial.get("present") or aerial.get("kept")
    return (["aerial"] if there else []) + ["satellite", "own", "none"]


def pictures_state(game: object, track: object, layout: object = None) -> dict[str, Any]:
    """Everything a Lines page or the picture page needs to know, for every kind side by side.

    Reads the small records and opens the picture files; no network and no fit. The choice is the
    stored one when it is still offered, otherwise satellite (the default and first option).
    """
    key = track_key(game, track, layout)
    can_place = placeable(game, track, layout)
    kinds: dict[str, dict[str, Any]] = {}
    for kind in KINDS:
        source = source_for(game, track, layout, kind=kind)
        meta, problem = _valid_meta(key, kind)
        kept = meta is None and _from_source(_kept(key, kind), source)
        state: dict[str, Any] = {
            "kind": kind, "source": source,
            "placeable": bool(can_place) if source is not None else False,
            "unplaced": bool(source is not None and not can_place),
            "present": meta is not None, "kept": kept, "meta": meta, "problem": problem,
            #: a picture that is there, from a source this version does not list any more
            "older": bool(meta is not None and source is not None and kind != "driver"
                          and not _from_source(meta, source)),
            "sharp": bool(meta is not None and meta.get("kind") == "tiles"),
            "sharp_available": bool(kind == "aerial" and meta is not None
                                    and meta.get("kind") == "wms"
                                    and source is not None and source.tiles),
        }
        kinds[kind] = state
    options = choice_options(kinds)
    stored = read_choice(game, track, layout)
    choice = stored if stored in options else _first_choice(kinds)
    note = read_choice_problem(key) or ""
    if stored not in options and not note:
        note = ("The aerial picture is not offered for this track any more."
                if stored == "aerial" else "")
    return {"key": key, "game": game, "track": track, "layout": layout,
            "choice": choice, "stored_choice": stored, "choices": options,
            "choice_note": note, "kinds": kinds}


def picture_state(game: object, track: object, layout: object = None) -> dict[str, Any]:
    """The v0.4.9 single-picture view, kept for existing callers, over the kinds side by side.

    `source` and `unplaced` describe the aerial source (as v0.4.9 did); `present`, `kept`, `meta`
    and `problem` describe the picture a v0.4.9 page would have shown — the driver's own picture
    when one is loaded, otherwise the aerial one. New code asks `pictures_state`.
    """
    all_state = pictures_state(game, track, layout)
    states = all_state["kinds"]
    current = "aerial"
    for kind in ("driver", "aerial"):
        if states[kind]["present"] or states[kind]["problem"]:
            current = kind
            break
    else:
        if states["satellite"]["present"] or states["satellite"]["problem"]:
            current = "satellite"
    chosen = states[current]
    aerial = states["aerial"]
    source = aerial["source"] if aerial["placeable"] else None
    unplaced = bool(aerial["source"] is not None and not aerial["placeable"])
    return {"key": all_state["key"], "game": game, "track": track, "layout": layout,
            "source": source, "has_source": source is not None, "unplaced": unplaced,
            "kept": chosen["kept"], "present": chosen["present"], "meta": chosen["meta"],
            "problem": chosen["problem"]}


def write_meta(key: str, meta: Mapping[str, Any], kind: str = "driver") -> None:
    """Write the record beside its picture, whole or not at all."""
    directory = kind_directory(key, kind)
    directory.mkdir(parents=True, exist_ok=True)
    from core.session import _replace_with_retry

    tmp = directory / "meta.json.tmp"
    tmp.write_text(json.dumps(meta, indent=1, sort_keys=True), encoding="utf-8")
    _replace_with_retry(tmp, directory / "meta.json", in_place=False)


def write_picture(key: str, data: bytes, meta: dict[str, Any], *, filename: str,
                  kind: str = "driver") -> None:
    """Keep one picture file and its record; the old picture of another type is removed.

    The old picture is set aside until the new record is written: when that fails, it is put back.
    """
    from core.session import _replace_with_retry

    directory = kind_directory(key, kind)
    directory.mkdir(parents=True, exist_ok=True)
    target, aside = directory / filename, directory / (filename + ".old")
    tmp = directory / (filename + ".tmp")
    tmp.write_bytes(data)
    had = target.is_file()
    if had:
        _replace_with_retry(target, aside, in_place=False)
    try:
        _replace_with_retry(tmp, target, in_place=False)
        write_meta(key, meta, kind)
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
    _clear_legacy(key, kind)


def write_tiles(key: str, files: Sequence[tuple[str, bytes]], meta: dict[str, Any]) -> None:
    """Keep an overview picture and its sharp pieces and the one record that names them all.

    Everything is written into a folder of its own first and swapped in when it is whole: a set that
    could not be written is never shown, and the picture that was there before stays.
    """
    target = kind_directory(key, "aerial")
    fresh = _fresh_folder(target)
    try:
        for name, data in files:
            (fresh / name).write_bytes(data)
        (fresh / "meta.json").write_text(json.dumps(meta, indent=1, sort_keys=True), encoding="utf-8")
        _swap_in(fresh, target)
    finally:
        if fresh.exists():
            shutil.rmtree(fresh, ignore_errors=True)
    _clear_legacy(key, "aerial")


def remove_picture(game: object, track: object, layout: object = None,
                   kind: str | None = None, *, seen: str | None = None) -> bool:
    """Take one picture kind off the map. Only its own folder under the store is touched.

    A downloaded picture is set aside (`kept/<key>/<kind>/`), so putting it back asks the map
    service nothing. A picture of the driver's own is deleted with its marks: the file it came
    from is theirs. With no kind, the picture a v0.4.9 page showed is the one removed.

    `seen` is the fingerprint of the picture on the page that asks. When another window has put
    another picture there since, nothing is removed: the button was about the old one.
    """
    key = track_key(game, track, layout)
    if kind is not None and kind not in KINDS:
        return False
    root = track_directory(key)
    try:
        if root.parent.resolve() != store_directory().resolve() or not root.is_dir():
            return False
    except OSError:
        return False
    with _one_at_a_time():
        if kind is None:
            for candidate in ("driver", "aerial", "satellite"):
                meta, problem = read_meta(key, candidate)
                if meta is not None or problem is not None:
                    kind = candidate
                    break
            if kind is None:
                return False
        directory = kind_directory(key, kind)
        meta, problem = read_meta(key, kind)
        if seen is not None and (meta is None or fingerprint(meta) != seen):
            raise PictureError("the picture of this track was changed in another window, so nothing "
                               "was removed; load this page again to see it")
        legacy, legacy_problem = _read_record(root / "meta.json")
        # v0.4.7 to v0.4.9 kept one picture in the track's own folder
        at_root = (legacy is not None and _infer_kind(legacy) == kind) \
            or (legacy_problem is not None and not (directory / "meta.json").exists())
        if not directory.is_dir() and not at_root:
            return False
        if kind != "driver" and not _keep_download(key, kind) and meta is not None \
                and problem is None and _image_problem(key, meta, kind) is None:
            raise PictureError("the downloaded picture could not be set aside, so it was left where "
                               "it is")
        # the record goes first: from then on the picture is off the map, whatever still holds its file
        if at_root:
            (root / "meta.json").unlink(missing_ok=True)
            for name in ("picture.jpg", "picture.png"):
                with contextlib.suppress(OSError):
                    (root / name).unlink(missing_ok=True)
        (directory / "meta.json").unlink(missing_ok=True)
        shutil.rmtree(directory, ignore_errors=True)
        if kind == "driver" and read_choice(game, track, layout) == "own":
            with contextlib.suppress(OSError):
                choice_path(key).unlink(missing_ok=True)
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


def utm_zone(lon_deg: float) -> int:
    """The UTM zone a longitude lies in (1 to 60)."""
    return int(math.floor((float(lon_deg) + 180.0) / 6.0)) % 60 + 1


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


def utm_inverse(east: Any, north: Any, *, zone: int = UTM_ZONE
                ) -> tuple[np.ndarray, np.ndarray]:
    """UTM easting/northing (EPSG:25832 at zone 32) -> WGS84 latitude/longitude in degrees.

    The standard inverse series (Snyder's equations), the counterpart of `utm_forward`; the two
    round-trip to better than 1 mm across a circuit (tested in `tests/test_map_picture.py`).
    """
    e = np.asarray(east, float) - 500000.0
    n = np.asarray(north, float)
    m = n / UTM_K0
    mu = m / (WGS84_A * (1.0 - WGS84_E2 / 4.0 - 3.0 * WGS84_E2 ** 2 / 64.0
                         - 5.0 * WGS84_E2 ** 3 / 256.0))
    e1 = (1.0 - math.sqrt(1.0 - WGS84_E2)) / (1.0 + math.sqrt(1.0 - WGS84_E2))
    phi1 = (mu + (3.0 * e1 / 2.0 - 27.0 * e1 ** 3 / 32.0) * np.sin(2.0 * mu)
            + (21.0 * e1 ** 2 / 16.0 - 55.0 * e1 ** 4 / 32.0) * np.sin(4.0 * mu)
            + (151.0 * e1 ** 3 / 96.0) * np.sin(6.0 * mu)
            + (1097.0 * e1 ** 4 / 512.0) * np.sin(8.0 * mu))
    sin1, cos1, tan1 = np.sin(phi1), np.cos(phi1), np.tan(phi1)
    n1 = WGS84_A / np.sqrt(1.0 - WGS84_E2 * sin1 * sin1)
    r1 = WGS84_A * (1.0 - WGS84_E2) / (1.0 - WGS84_E2 * sin1 * sin1) ** 1.5
    t1 = tan1 * tan1
    c1 = WGS84_EP2 * cos1 * cos1
    d = e / (n1 * UTM_K0)
    lat = phi1 - (n1 * tan1 / r1) * (
        d * d / 2.0
        - (5.0 + 3.0 * t1 + 10.0 * c1 - 4.0 * c1 * c1 - 9.0 * WGS84_EP2) * d ** 4 / 24.0
        + (61.0 + 90.0 * t1 + 298.0 * c1 + 45.0 * t1 * t1 - 252.0 * WGS84_EP2 - 3.0 * c1 * c1)
        * d ** 6 / 720.0)
    lon0 = math.radians(6.0 * int(zone) - 183.0)
    lon = lon0 + (d - (1.0 + 2.0 * t1 + c1) * d ** 3 / 6.0
                  + (5.0 - 2.0 * c1 + 28.0 * t1 - 3.0 * c1 * c1 + 8.0 * WGS84_EP2
                     + 24.0 * t1 * t1) * d ** 5 / 120.0) / cos1
    return np.degrees(lat), np.degrees(lon)


def _metres_per_degree(lat_deg: float) -> tuple[float, float]:
    """(metres a degree of latitude, metres a degree of longitude) on WGS84 at this latitude."""
    lat = math.radians(float(lat_deg))
    m_lat = (111132.92 - 559.82 * math.cos(2.0 * lat) + 1.175 * math.cos(4.0 * lat)
             - 0.0023 * math.cos(6.0 * lat))
    m_lon = (111412.84 * math.cos(lat) - 93.5 * math.cos(3.0 * lat)
             + 0.118 * math.cos(5.0 * lat))
    return m_lat, max(m_lon, 1.0)


def _game_to_utm_from_fit(placed: Mapping[str, Any]) -> tuple[np.ndarray, float]:
    """The 3 x 3 matrix from the game's x/z to EPSG:25832 in a fitted picture's box."""
    bbox = placed.get("bbox") or {}
    image = placed.get("image") or {}
    matrix = placed.get("pixel_to_game") or []
    if str(bbox.get("crs") or "") != "EPSG:25832":
        raise PictureError("sharp aerial pieces need a projected picture box (EPSG:25832); "
                           "nothing was saved")
    try:
        width = int(image["width"])
        height = int(image["height"])
        numbers = [float(value) for value in matrix]
    except (KeyError, TypeError, ValueError) as exc:
        raise PictureError("the fitted picture has no usable box for sharp aerial pieces; "
                           "nothing was saved") from exc
    if width <= 0 or height <= 0 or len(numbers) != 6:
        raise PictureError("the fitted picture has no usable box for sharp aerial pieces; "
                           "nothing was saved")
    metre_per_px = max((float(bbox["maxx"]) - float(bbox["minx"])) / width,
                       (float(bbox["maxy"]) - float(bbox["miny"])) / height)
    pixel_to_utm = np.array([[metre_per_px, 0.0, float(bbox["minx"])],
                             [0.0, -metre_per_px, float(bbox["maxy"])],
                             [0.0, 0.0, 1.0]])
    a, b, c, d, e, f = numbers
    pixel_to_game = np.array([[a, b, c], [d, e, f], [0.0, 0.0, 1.0]])
    try:
        return pixel_to_utm @ np.linalg.inv(pixel_to_game), metre_per_px
    except np.linalg.LinAlgError as exc:
        raise PictureError("the fitted picture cannot be inverted, so sharp aerial pieces cannot "
                           "be placed; nothing was saved") from exc


def _refused_fit(median: float, stretch: float) -> PictureError:
    return PictureError(
        f"this lap's line does not fit the mapped track (it lies {median:.1f} m beside it in "
        f"the middle of the lap and would have to be stretched by {100 * stretch:.1f} %), "
        "so a picture could not be placed under it; open a whole, clean lap of this track; "
        "nothing was saved")


def _fit_at_anchor(table: Any, ring: Any, xs: np.ndarray, zs: np.ndarray,
                   ds: np.ndarray) -> dict[str, Any]:
    """The rigid map at the corner-name table's own arc correspondence, or `PictureError`."""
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
    s_ring = np.mod((grid - float(table.shift_m)) / float(table.scale_m), length)
    nodes_s = np.append(ring.s, ring.length_m)
    ring_e = np.interp(s_ring, nodes_s, np.append(ring.east, ring.east[0]))
    ring_n = np.interp(s_ring, nodes_s, np.append(ring.north, ring.north[0]))
    fitted = fit_similarity(np.interp(grid, ds, xs) + 1j * np.interp(grid, ds, zs),
                            ring_e + 1j * ring_n)
    q, t, residual, mask = fitted["q"], fitted["t"], fitted["residual"], fitted["mask"]
    median = float(np.median(residual[mask]))
    stretch = abs(float(abs(q)) - 1.0)
    if (float(mask.mean()) < FIT_MIN_INLIER_SHARE or median > MAP_FIT_MAX_MEDIAN_M
            or stretch > MAP_FIT_MAX_STRETCH):
        raise _refused_fit(median, stretch)
    return {"q": q, "t": t, "window": window if in_window else None,
            "residual_m": _stats(residual[mask]), "residual_all_m": _stats(residual),
            "points": int(mask.size), "inliers": int(mask.sum()),
            "method": ("rigid 2-D map (rotation, uniform scale, translation) from the recorded x/z line "
                       "to the OpenStreetMap ring at the stored anchor's arc correspondence; worst 30 % "
                       "of the points trimmed")}


def _fit_by_shape(fitter: Any, ring: Any, xs: np.ndarray, zs: np.ndarray, ds: np.ndarray,
                  track_length_m: float | None, lap_key: tuple[Any, ...]) -> dict[str, Any]:
    """The rigid map found from the lap's own shape (`core.satellite_fit`), or `PictureError`.

    The fit's own numbers are the ones that are passed on: it measures each point of the lap to the
    nearest point of the mapped track.
    """
    memo_key = (id(fitter), *lap_key, round(float(track_length_m or 0.0), 3), int(xs.size),
                round(float(ds[-1]), 3), round(float(np.sum(xs)), 2), round(float(np.sum(zs)), 2),
                len(ring.east))
    blind = _BLIND_FIT_MEMO.get(memo_key)
    if blind is None:
        try:
            blind = fitter.fit_line(xs, zs, ds, ring, lap_length_m=track_length_m or ring.length_m)
        except Exception as exc:
            sentence = str(exc).strip() or "the line does not fit the mapped track"
            raise PictureError(sentence.rstrip(".!") + "; nothing was saved") from exc
        if len(_BLIND_FIT_MEMO) >= 16:
            _BLIND_FIT_MEMO.clear()
        _BLIND_FIT_MEMO[memo_key] = blind
    try:
        q, t = complex(blind["q"]), complex(blind["t"])
        residual = dict(blind["residual_m"])
        median = float(residual["median"])
        share = float(blind["inlier_share"])
        start, end = (float(value) for value in blind["window_m"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PictureError("the line could not be fitted to the real map; nothing was saved") from exc
    stretch = abs(abs(q) - 1.0)
    if share < FIT_MIN_INLIER_SHARE or median > MAP_FIT_MAX_MEDIAN_M or stretch > MAP_FIT_MAX_STRETCH:
        raise _refused_fit(median, stretch)
    # the window counts from the lap's first position, and can run on over the line into the next
    # round: only a part that lies inside the lap, and leaves some of it out, is worth naming
    start, end = start + float(ds[0]), end + float(ds[0])
    part = share < 0.9 and end <= float(ds[-1]) + 1.0
    return {"q": q, "t": t, "window": (start, end) if part else None,
            "residual_m": residual, "residual_all_m": dict(blind.get("residual_all_m") or residual),
            "points": int(blind.get("points") or 0), "inliers": int(blind.get("inliers") or 0),
            "method": ("rigid 2-D map (rotation, uniform scale, translation) and arc correspondence "
                       "found from the driven line and the OpenStreetMap ring alone, no stored anchor; "
                       "worst 30 % of the points trimmed")}


def fit_map(game: object, track: object, layout: object,
            xs: np.ndarray, zs: np.ndarray, ds: np.ndarray, *,
            track_length_m: float | None = None, lap: int | None = None,
            source: Source | None = None) -> dict[str, Any]:
    """Fit the game's `x/z` plane to the real map and work out the picture's box and pixels.

    The correspondences come from the track's stored anchor (`analysis.names`): a lap distance `d`
    is the ring's arc `((d - shift) / scale) mod L`, and a fitted rotation, uniform scale and
    translation take the recorded line onto the mapped ring (the same rigid map the anchor's
    residual was measured with). A layout with no stored anchor goes through the optional
    `core.satellite_fit.fit_line` when that module is present, and is refused in words when not.
    The ring's own nodes give the affine map from its local east/north frame to EPSG:25832; a
    geographic source (EPSG:4326) is boxed in longitude/latitude and mapped through the same UTM
    series. What comes out is an affine matrix from picture pixels to game `x/z`, the bounding box
    to request, and the residual this fit leaves — or `PictureError` with a sentence.
    """
    from analysis import gazetteer, names as names_mod

    if source is None:
        source = source_for(game, track, layout, kind="aerial")
    if source is None:
        raise PictureError("Sim Coach has no free aerial picture listed for this track; load your "
                           "own picture and mark three places on it instead.")
    table = names_mod.load(game, track, layout, length_hint_m=track_length_m)
    anchor_ok = bool(getattr(table, "available", False)) and table.anchor_status() == "measured"
    fitter = None if anchor_ok else _fit_module()
    if not anchor_ok and fitter is None:
        raise PictureError("this track has no measured fit between the driven line and the real map "
                           "yet, so a downloaded picture cannot be placed under the line. "
                           "Load your own picture and mark three places on it instead.")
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

    found: dict[str, Any] | None = None
    if anchor_ok:
        try:
            found = _fit_at_anchor(table, ring, xs, zs, ds)
        except PictureError:
            fitter = _fit_module()               # the anchor is another lap's: measure this one by itself
            if fitter is None:
                raise
    if found is None:
        found = _fit_by_shape(fitter, ring, xs, zs, ds, track_length_m,
                              (str(game), str(track), str(layout), int(lap) if lap is not None else 0))
        anchor_ok = False
    q, t, method, window = found["q"], found["t"], found["method"], found["window"]
    median, in_window = float(found["residual_m"]["median"]), window is not None

    # the relation's nodes: latitude/longitude -> local east/north (gazetteer's own frame) and UTM
    nodes = {int(e["id"]): (float(e["lat"]), float(e["lon"]))
             for e in (doc.get("elements") or []) if e.get("type") == "node"}
    try:
        lat = np.array([nodes[int(node)][0] for node in ring.node_ids], float)
        lon = np.array([nodes[int(node)][1] for node in ring.node_ids], float)
    except (KeyError, TypeError, ValueError) as exc:
        raise PictureError("the OpenStreetMap relation's nodes are incomplete, so the picture "
                           "cannot be placed; nothing was saved") from exc
    zone = UTM_ZONE if str(source.crs) == "EPSG:25832" else utm_zone(float(np.mean(lon)))
    east_u, north_u = utm_forward(lat, lon, zone=zone)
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
    crs = str(source.crs or "EPSG:25832")
    geo_projection_residual = 0.0
    if crs == "EPSG:4326":
        lat_l, lon_l = utm_inverse(lap_x, lap_y, zone=zone)
        lat_l = np.asarray(lat_l, float)
        lon_l = np.asarray(lon_l, float)
        lat_c = float(np.mean(lat_l))
        m_lat, m_lon = _metres_per_degree(lat_c)
        min_lon = float(lon_l.min() - margin / m_lon)
        max_lon = float(lon_l.max() + margin / m_lon)
        min_lat = float(lat_l.min() - margin / m_lat)
        max_lat = float(lat_l.max() + margin / m_lat)
        span_lon_m = (max_lon - min_lon) * m_lon
        span_lat_m = (max_lat - min_lat) * m_lat
        nominal = float(source.asked_m_per_px or source.nominal_m_per_px or 0.0)
        cap = max(64, int(source.max_px))
        desired = (int(math.ceil(max(span_lon_m, span_lat_m) / max(nominal, 0.01)))
                   if nominal > 0 else cap)
        side = max(64, min(cap, desired))
        if span_lon_m >= span_lat_m:
            width = side
            height = max(64, int(round(side * span_lat_m / max(span_lon_m, 1e-9))))
        else:
            height = side
            width = max(64, int(round(side * span_lon_m / max(span_lat_m, 1e-9))))
        metre_per_px = max(span_lon_m / width, span_lat_m / height)
        centre_lon = (min_lon + max_lon) / 2.0
        centre_lat = (min_lat + max_lat) / 2.0
        half_lon = metre_per_px * width / 2.0 / m_lon
        half_lat = metre_per_px * height / 2.0 / m_lat
        min_lon, max_lon = centre_lon - half_lon, centre_lon + half_lon
        min_lat, max_lat = centre_lat - half_lat, centre_lat + half_lat
        us: list[float] = []
        vs: list[float] = []
        ue: list[float] = []
        un: list[float] = []
        for fv in np.linspace(0.0, 1.0, 5):
            for fu in np.linspace(0.0, 1.0, 5):
                la = max_lat - fv * (max_lat - min_lat)
                lo = min_lon + fu * (max_lon - min_lon)
                e_u, n_u = utm_forward(la, lo, zone=zone)
                us.append(fu * width)
                vs.append(fv * height)
                ue.append(float(e_u))
                un.append(float(n_u))
        design2 = np.column_stack([us, vs, np.ones(len(us))])
        cx2, *_ = np.linalg.lstsq(design2, ue, rcond=None)
        cy2, *_ = np.linalg.lstsq(design2, un, rcond=None)
        geo_projection_residual = float(np.max(np.hypot(np.array(ue) - design2 @ cx2,
                                                        np.array(un) - design2 @ cy2)))
        if geo_projection_residual > GEO_PROJECTION_MAX_ERROR_M:
            raise PictureError(
                f"the map projection leaves {geo_projection_residual:.1f} m across this track, too "
                "much to place a picture to the metre; nothing was saved")
        pixel_to_utm = np.array([[cx2[0], cx2[1], cx2[2]],
                                 [cy2[0], cy2[1], cy2[2]],
                                 [0.0, 0.0, 1.0]])
        bbox = {"crs": crs, "minx": round(min_lon, 7), "miny": round(min_lat, 7),
                "maxx": round(max_lon, 7), "maxy": round(max_lat, 7)}
    elif crs == "EPSG:25832":
        min_x, max_x = float(lap_x.min() - margin), float(lap_x.max() + margin)
        min_y, max_y = float(lap_y.min() - margin), float(lap_y.max() + margin)
        max_px = max(256, int(source.max_px))
        if span_x >= span_y:
            width = max_px
            height = max(64, int(round(max_px * (max_y - min_y) / (max_x - min_x))))
        else:
            height = max_px
            width = max(64, int(round(max_px * (max_x - min_x) / (max_y - min_y))))
        # one scale for both axes, so the service draws the bbox without stretching it (a WMS maps
        # the bbox onto WIDTH x HEIGHT exactly; a bbox whose aspect is off by a pixel would shear it)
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
        bbox = {"crs": crs, "minx": round(min_x, 3), "miny": round(min_y, 3),
                "maxx": round(max_x, 3), "maxy": round(max_y, 3)}
    else:
        raise PictureError(f"the picture source's coordinate system {crs} is not one this build can "
                           "place; nothing was saved")
    try:
        pixel_to_game = np.linalg.inv(game_to_utm) @ pixel_to_utm
    except np.linalg.LinAlgError as exc:
        raise PictureError("the fitted map cannot be inverted, so the picture cannot be placed; "
                           "nothing was saved") from exc
    matrix = [float(pixel_to_game[0, 0]), float(pixel_to_game[0, 1]), float(pixel_to_game[0, 2]),
              float(pixel_to_game[1, 0]), float(pixel_to_game[1, 1]), float(pixel_to_game[1, 2])]
    stored = table.anchor.get("residual_m") if anchor_ok and isinstance(table.anchor, Mapping) else {}
    sentence = (f"Placed by fitting lap {int(lap)} to the real map: "
                if lap is not None else "Placed by fitting the driven line to the real map: ")
    sentence += f"the line lies within {median:.1f} m of the mapped track at half the places measured"
    if in_window:
        sentence += (f" ({window[0]:,.0f}–{window[1]:,.0f} m of the lap, the part the map covers; the "
                     "rest is placed by the same fit)")
    sentence += "."
    fit = {
        "method": method,
        "source": "game x/z to " + crs,
        "scale": round(float(abs(q)), 6),
        "rotation_deg": round(math.degrees(math.atan2(q.imag, q.real)), 3),
        "points": found["points"],
        "inliers": found["inliers"],
        "residual_m": found["residual_m"],
        "residual_all_m": found["residual_all_m"],
        "window_m": [window[0], window[1]] if in_window else None,
        "stored_residual_m": dict(stored) if stored else None,
        "projection_residual_m": round(max(projection_residual, geo_projection_residual), 3),
        "metre_per_px": round(metre_per_px, 4),
        "detail_m": round(float(source.nominal_m_per_px), 3),
        "lap": lap,
        "sentence": sentence,
    }
    return {"pixel_to_game": matrix,
            "image": {"width": int(width), "height": int(height)},
            "bbox": bbox,
            "fit": fit}


def _apply_affine(matrix: np.ndarray, x: np.ndarray, z: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return (matrix[0, 0] * x + matrix[0, 1] * z + matrix[0, 2],
            matrix[1, 0] * x + matrix[1, 1] * z + matrix[1, 2])


def tile_plan(xs: np.ndarray, zs: np.ndarray, ds: np.ndarray, game_to_utm: np.ndarray, *,
              tile_px: int | None = None, metres_per_px: float | None = None,
              buffer_m: float | None = None) -> list[dict[str, Any]]:
    """The sharp aerial squares the driven line passes through, each with its own pixel-to-game map.

    The grid is aligned on UTM metres: a square is `tile_px` x `metres_per_px` on a side and is
    kept when it comes within `buffer_m` of the driven line. The line is sampled every 2 m so a
    tight corner is not missed between two samples. Each answer carries the UTM box, the 2 x 3
    matrix from the square's pixels to game x/z and the square's rectangle in game metres (for the
    page to draw only the squares that are in view).
    """
    tile_px = int(TILE_PIXEL_SIZE if tile_px is None else tile_px)
    metres_per_px = float(TILE_METRES_PER_PX if metres_per_px is None else metres_per_px)
    buffer_m = float(TILE_BUFFER_M if buffer_m is None else buffer_m)
    if tile_px < 16 or metres_per_px <= 0.0 or buffer_m < 0.0:
        raise PictureError("the sharp aerial piece size is not usable; nothing was saved")
    size = tile_px * metres_per_px
    xs = np.asarray(xs, float)
    zs = np.asarray(zs, float)
    ds = np.asarray(ds, float)
    if xs.size < 2 or zs.size != xs.size or ds.size != xs.size:
        raise PictureError("the driven line has too few points to cut sharp aerial pieces; "
                           "nothing was saved")
    east, north = _apply_affine(np.asarray(game_to_utm, float), xs, zs)
    start, end = float(ds[0]), float(ds[-1])
    if end <= start:
        raise PictureError("the driven line has no distance along it to cut sharp aerial pieces; "
                           "nothing was saved")
    grid = np.arange(start, end + 1e-6, 2.0)
    if grid.size < 2:
        grid = np.array([start, end])
    sx = np.interp(grid, ds, east)
    sy = np.interp(grid, ds, north)
    cells: set[tuple[int, int]] = set()
    for x, y in zip(sx, sy):
        ix0 = math.floor((x - buffer_m) / size)
        ix1 = math.floor((x + buffer_m) / size)
        iy0 = math.floor((y - buffer_m) / size)
        iy1 = math.floor((y + buffer_m) / size)
        for ix in range(ix0, ix1 + 1):
            cx = (ix + 0.5) * size
            dx = max(abs(x - cx) - size / 2.0, 0.0)
            if dx > buffer_m:
                continue
            for iy in range(iy0, iy1 + 1):
                cy = (iy + 0.5) * size
                dy = max(abs(y - cy) - size / 2.0, 0.0)
                if dx * dx + dy * dy <= buffer_m * buffer_m + 1e-9:
                    cells.add((ix, iy))
    try:
        inverse = np.linalg.inv(np.asarray(game_to_utm, float))
    except np.linalg.LinAlgError as exc:
        raise PictureError("the fitted map cannot be inverted, so sharp aerial pieces cannot be "
                           "placed; nothing was saved") from exc
    out: list[dict[str, Any]] = []
    for ix, iy in sorted(cells, key=lambda pair: (pair[1], pair[0])):
        minx = ix * size
        maxx = (ix + 1) * size
        miny = iy * size
        maxy = (iy + 1) * size
        pixel_to_utm = np.array([[metres_per_px, 0.0, minx],
                                 [0.0, -metres_per_px, maxy],
                                 [0.0, 0.0, 1.0]])
        pixel_to_game = inverse @ pixel_to_utm
        matrix = [round(float(pixel_to_game[0, 0]), 7), round(float(pixel_to_game[0, 1]), 7),
                  round(float(pixel_to_game[0, 2]), 4), round(float(pixel_to_game[1, 0]), 7),
                  round(float(pixel_to_game[1, 1]), 7), round(float(pixel_to_game[1, 2]), 4)]
        corners_x = []
        corners_z = []
        for u, v in ((0.0, 0.0), (tile_px, 0.0), (tile_px, tile_px), (0.0, tile_px)):
            gx = pixel_to_game[0, 0] * u + pixel_to_game[0, 1] * v + pixel_to_game[0, 2]
            gz = pixel_to_game[1, 0] * u + pixel_to_game[1, 1] * v + pixel_to_game[1, 2]
            corners_x.append(float(gx))
            corners_z.append(float(gz))
        out.append({
            "ix": int(ix), "iy": int(iy),
            "bbox": [round(minx, 3), round(miny, 3), round(maxx, 3), round(maxy, 3)],
            "width": tile_px, "height": tile_px,
            "matrix": matrix,
            "rect": [round(min(corners_x), 3), round(min(corners_z), 3),
                     round(max(corners_x), 3), round(max(corners_z), 3)],
        })
    return out



# ============================================================================================
# 3. The download: one WMS GetMap request, only when the driver asks
# ============================================================================================
def wms_url(source: Source, bbox: Mapping[str, float], width: int, height: int) -> str:
    """The one GetMap address for this track's box.

    A projected source (EPSG:25832) is WMS 1.3.0 with easting/northing; the world satellite
    source is EPSG:4326, requested as WMS 1.1.1 with the box in longitude,latitude order (the
    service's own Capabilities are 1.1.1 and its s2cloudless layer is EPSG:4326).
    """
    if source.crs == "EPSG:4326":
        params = {
            "SERVICE": "WMS",
            "VERSION": "1.1.1",
            "REQUEST": "GetMap",
            "LAYERS": source.layer,
            "STYLES": "",
            "SRS": "EPSG:4326",
            "BBOX": (f"{float(bbox['minx']):.7f},{float(bbox['miny']):.7f},"
                     f"{float(bbox['maxx']):.7f},{float(bbox['maxy']):.7f}"),
            "WIDTH": str(int(width)),
            "HEIGHT": str(int(height)),
            "FORMAT": source.fmt,
        }
        return source.url + "?" + urllib.parse.urlencode(params)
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


def usgs_url(source: Source, bbox: Mapping[str, float], width: int, height: int) -> str:
    """The one ArcGIS `exportImage` address for a USGS NAIP box, 4000 x 4000 pixels at most."""
    if int(width) > 4000 or int(height) > 4000 or int(width) <= 0 or int(height) <= 0:
        raise PictureError("the USGS picture service takes at most 4000 x 4000 pixels a picture; "
                           "nothing was saved")
    params = {
        "bbox": (f"{float(bbox['minx']):.7f},{float(bbox['miny']):.7f},"
                 f"{float(bbox['maxx']):.7f},{float(bbox['maxy']):.7f}"),
        "bboxSR": "4326",
        "imageSR": "4326",
        "size": f"{int(width)},{int(height)}",
        # without this the service widens the box until a dot is as many degrees wide as it is high,
        # and the picture shows more ground than was asked for
        "adjustAspectRatio": "false",
        "format": "jpg",
        "f": "image",
    }
    return source.url.rstrip("/") + "/exportImage?" + urllib.parse.urlencode(params)


def picture_url(source: Source, bbox: Mapping[str, float], width: int, height: int) -> str:
    """The download address for one picture or piece from this source."""
    if source.api == "arcgis_export":
        return usgs_url(source, bbox, width, height)
    return wms_url(source, bbox, width, height)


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


#: Hosts Windows has been asked about in this run: once each.
_WINDOWS_ASKED: set[str] = set()


def _windows_knows(host: str) -> bool:
    """Let Windows check a host's certificate, so that it fetches a public root it has not needed yet.

    Windows keeps the list of trusted authorities and fetches each one's root certificate when a program
    of its own first meets it; Python only sees those that are there already, and refuses the rest as
    "self-signed". Nothing is trusted here: the answer is Windows' own, and the connection is checked in
    full again afterwards.
    """
    if os.name != "nt" or host in _WINDOWS_ASKED:
        return False
    _WINDOWS_ASKED.add(host)
    try:
        import ctypes
        import ssl
        from ctypes import wintypes

        der = ssl.PEM_cert_to_DER_cert(ssl.get_server_certificate((host, 443), timeout=20.0))
        crypt = ctypes.WinDLL("crypt32", use_last_error=True)

        class _Usage(ctypes.Structure):
            _fields_ = [("count", wintypes.DWORD), ("names", ctypes.c_void_p)]

        class _Match(ctypes.Structure):
            _fields_ = [("kind", wintypes.DWORD), ("usage", _Usage)]

        class _Para(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("wanted", _Match)]

        class _Trust(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("error", wintypes.DWORD), ("info", wintypes.DWORD)]

        crypt.CertCreateCertificateContext.restype = ctypes.c_void_p
        crypt.CertCreateCertificateContext.argtypes = [wintypes.DWORD, ctypes.c_char_p, wintypes.DWORD]
        crypt.CertGetCertificateChain.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(_Para),
            wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        crypt.CertFreeCertificateChain.argtypes = [ctypes.c_void_p]
        crypt.CertFreeCertificateContext.argtypes = [ctypes.c_void_p]
        context = crypt.CertCreateCertificateContext(1, der, len(der))
        if not context:
            return False
        try:
            para, chain = _Para(), ctypes.c_void_p()
            para.size = ctypes.sizeof(_Para)
            if not crypt.CertGetCertificateChain(None, context, None, None, ctypes.byref(para), 0, None,
                                                 ctypes.byref(chain)):
                return False
            trusted = ctypes.cast(chain, ctypes.POINTER(_Trust)).contents.error == 0
            crypt.CertFreeCertificateChain(chain)
            return trusted
        finally:
            crypt.CertFreeCertificateContext(context)
    except Exception:                              # then the refusal stands as it was
        return False


def _refused_certificate(exc: BaseException) -> bool:
    import ssl

    reason = getattr(exc, "reason", exc)
    return isinstance(reason, ssl.SSLCertVerificationError)


def _request_bytes(url: str, *, opener: Callable[..., Any] | None, timeout: float, limit: int,
                   what: str) -> bytes:
    """`_one_request`, once more after Windows has fetched a certificate authority it did not have."""
    try:
        return _one_request(url, opener=opener, timeout=timeout, limit=limit, what=what)
    except PictureError as exc:
        cause = exc.__cause__
        if cause is None or not _refused_certificate(cause) \
                or not _windows_knows(urllib.parse.urlsplit(url).hostname or ""):
            raise
    return _one_request(url, opener=opener, timeout=timeout, limit=limit, what=what)


def _one_request(url: str, *, opener: Callable[..., Any] | None, timeout: float, limit: int,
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
    stripped = text.lstrip()
    if stripped.startswith("{"):
        try:
            doc = json.loads(stripped)
        except ValueError:
            doc = None
        if isinstance(doc, dict):
            for key in ("error", "message", "details"):
                value = doc.get(key)
                if not value:
                    continue
                if isinstance(value, list):
                    value = " ".join(str(item) for item in value)
                detail = " ".join(str(value).split())
                if detail:
                    return detail[:300]
    if stripped.startswith("<"):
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


class _HTTPAnswer:
    """One answer on a reused HTTPS connection: the bits `_request_bytes` asks of it."""

    def __init__(self, response: http.client.HTTPResponse):
        self._response = response

    @property
    def headers(self):  # noqa: ANN201 - http.client.HTTPMessage
        return self._response.headers

    def read(self, size: int = -1) -> bytes:
        return self._response.read(size)

    def close(self) -> None:
        """Leave the connection open for the next piece; `_KeepAlive.close` ends it."""


class _KeepAlive:
    """One HTTPS connection to the picture host, reused for the pieces of one download.

    Measured on 2026-12-20: a fresh RLP request takes 1.5-1.8 s for its TLS handshake and 0.19 s
    on the same connection afterwards; a strip of 270 pieces would spend most of its time shaking
    hands without this. A dropped connection is reopened once, and a service that points to another
    host is refused as `_SameHost` refuses it.
    """

    def __init__(self, host: str, timeout: float):
        self.host = host
        self.timeout = timeout
        self._connection: http.client.HTTPSConnection | None = None

    def _connect(self, timeout: float) -> http.client.HTTPSConnection:
        if self._connection is None:
            self._connection = http.client.HTTPSConnection(self.host, timeout=timeout)
        return self._connection

    def close(self) -> None:
        if self._connection is not None:
            try:
                self._connection.close()
            except Exception:
                pass
            self._connection = None

    def open(self, request: Any, timeout: float | None = None) -> _HTTPAnswer:
        url = request.full_url if hasattr(request, "full_url") else str(request)
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or parts.hostname != self.host:
            raise urllib.error.URLError("it pointed to another address, which was not followed")
        target = parts.path + (("?" + parts.query) if parts.query else "")
        headers = {}
        if hasattr(request, "header_items"):
            headers = {key: value for key, value in request.header_items()}
        last: Exception | None = None
        for attempt in (0, 1):
            conn = self._connect(timeout or self.timeout)
            try:
                conn.request("GET", target, headers=headers)
                response = conn.getresponse()
            except (http.client.HTTPException, OSError) as exc:
                last = exc
                self.close()
                if attempt == 0:
                    continue
                break
            if response.status >= 400:
                body = response.read()
                self.close()
                raise urllib.error.HTTPError(url, response.status, response.reason,
                                             response.headers, io.BytesIO(body))
            return _HTTPAnswer(response)
        raise urllib.error.URLError(last or "the connection broke off")


def _fetch_picture(url: str, *, opener: Any, timeout: float, limit: int,
                   what: str) -> tuple[bytes, str, int, int]:
    """One picture answer: bytes, media type and size; every failure is a sentence."""
    body = _request_bytes(url, opener=opener, timeout=timeout, limit=limit, what=what)
    head = body.lstrip()[:1]
    if head in (b"<", b"{"):
        detail = _service_exception(body.decode("utf-8", "replace"))
        raise PictureError("the picture service answered with an error instead of a picture"
                           + (f": {detail}" if detail else "")
                           + "; nothing was saved")
    media, width, height = image_info(body)
    if not _whole_picture(body):
        raise PictureError("the picture was cut off on the way; nothing was saved, try again")
    return body, media, width, height


def _picture_bytes(key: str, kind: str, meta: Mapping[str, Any]) -> bytes:
    """The bytes of a stored single picture (used when a legacy aerial overview is kept)."""
    name = str((meta.get("image") or {}).get("file") or "")
    for folder in (kind_directory(key, kind), track_directory(key)):
        try:
            return (folder / name).read_bytes()
        except OSError:
            continue
    raise PictureError("the picture file is missing from the cache; download it again or load your own")


def _source_info(source: Source) -> dict[str, Any]:
    return {
        "name": source.name, "label": source.label(), "service": source.service,
        "url": source.url, "layer": source.layer, "crs": source.crs,
        "licence": source.licence, "licence_url": source.licence_url,
        "provider": source.provider, "read_utc": source.read_utc, "note": source.note,
    }


def _plan_download(game: object, track: object, layout: object, folder: str | Path, *,
                   kind: str = "satellite", lap: int | None = None,
                   track_length_m: float | None = None, source: Source | None = None,
                   sharp: bool | None = None) -> dict[str, Any]:
    """Work out the fit, the pieces and the MB estimate of one download without fetching anything."""
    given = kind is not None
    kind = kind or "aerial"
    if kind not in ("satellite", "aerial"):
        raise PictureError("own pictures are loaded on the picture page, not downloaded")
    source = source or source_for(game, track, layout, kind=kind)
    if source is None:
        raise PictureError(f"Sim Coach has no free {kind} picture listed for this track; load your "
                           "own picture and mark three places on it instead")
    use_tiles = bool(source.tiles and kind == "aerial"
                     and (sharp if sharp is not None else given))
    key = track_key(game, track, layout)
    existing: dict[str, Any] | None = None
    if use_tiles:
        meta, _problem = _valid_meta(key, kind)
        if meta is not None and meta.get("kind") == "wms":
            existing = meta
    if existing is not None:
        fit_info = existing.get("fit") or {}
        lap_asked = lap if lap is not None else fit_info.get("lap")
        number, xs, zs, ds = _lap_line(Path(folder), lap_asked)
        placed = {"pixel_to_game": existing.get("pixel_to_game"),
                  "image": existing.get("image"), "bbox": existing.get("bbox"),
                  "fit": fit_info}
        game_to_utm, _mpp = _game_to_utm_from_fit(placed)
        overview_bytes = _picture_bytes(key, kind, existing)
        overview_name = str((existing.get("image") or {}).get("file") or "overview.jpg")
        overview_media = str((existing.get("image") or {}).get("media_type") or "image/jpeg")
        overview_est = len(overview_bytes)
        overview_needed = False
    else:
        number, xs, zs, ds = _lap_line(Path(folder), lap)
        if use_tiles:
            overview_source = replace(source, max_px=min(int(source.max_px), OVERVIEW_MAX_PX))
            placed = fit_map(game, track, layout, xs, zs, ds, track_length_m=track_length_m,
                             lap=number, source=overview_source)
            game_to_utm, _mpp = _game_to_utm_from_fit(placed)
        else:
            placed = fit_map(game, track, layout, xs, zs, ds, track_length_m=track_length_m,
                             lap=number, source=source)
        image = placed["image"]
        overview_name = "overview.jpg"
        overview_media = ""
        overview_bytes = b""
        overview_bpp = float(source.overview_bytes_per_px or source.estimate_bytes_per_px)
        overview_est = max(1024, int(math.ceil(int(image["width"]) * int(image["height"])
                                               * overview_bpp)))
        overview_needed = True
    plan: dict[str, Any] = {
        "kind": kind, "source": source, "use_tiles": use_tiles, "key": key, "lap": number,
        "xs": xs, "zs": zs, "ds": ds, "placed": placed, "existing": existing,
        "overview_bytes": overview_bytes, "overview_name": overview_name,
        "overview_media": overview_media, "overview_est": overview_est,
        "overview_needed": overview_needed, "tiles": [], "tile_est": 0,
    }
    download_bytes = overview_est if overview_needed else 0
    if use_tiles:
        tiles = tile_plan(xs, zs, ds, game_to_utm)
        if not tiles:
            raise PictureError("the driven line has no extent on the ground, so no sharp aerial "
                               "pieces can be cut to it; nothing was saved")
        tile_est = max(1024, int(math.ceil(TILE_PIXEL_SIZE * TILE_PIXEL_SIZE
                                           * source.estimate_bytes_per_px)))
        plan["tiles"] = tiles
        plan["tile_est"] = tile_est
        download_bytes += tile_est * len(tiles)
    plan["estimate"] = {
        "kind": kind, "source": source.name, "licence": source.licence,
        "detail_m": float(source.nominal_m_per_px),
        "bytes": int(download_bytes),
        "mb": round(download_bytes / 1048576.0, 1),
        "bytes_overview": int(overview_est if overview_needed else 0),
        "bytes_tile": int(plan["tile_est"]),
        "files": int((1 if overview_needed else 0) + len(plan["tiles"])),
        "tiles": len(plan["tiles"]),
        "overview_metres_per_px": round(float((placed.get("fit") or {}).get("metre_per_px") or 0.0), 3),
    }
    return plan


def estimate_download(game: object, track: object, layout: object, folder: str | Path, *,
                      kind: str = "satellite", lap: int | None = None,
                      track_length_m: float | None = None, source: Source | None = None,
                      sharp: bool | None = None) -> dict[str, Any]:
    """The MB and piece count of a download, worked out from the same plan the download uses."""
    plan = _plan_download(game, track, layout, folder, kind=kind, lap=lap,
                          track_length_m=track_length_m, source=source, sharp=sharp)
    return dict(plan["estimate"])


def estimates_for(folder: str | Path, report: Mapping[str, Any],
                  state_of: Mapping[str, Any], *,
                  kinds_wanted: Sequence[str] = ("satellite", "aerial")) -> dict[str, Any]:
    """The MB estimates a Lines or picture page shows before its download buttons are pressed.

    `kinds_wanted` is what the page shows a button for: each estimate fits the lap to the map.
    """
    out: dict[str, Any] = {}
    kinds = state_of.get("kinds") or {}
    for kind in kinds_wanted:
        st = kinds.get(kind)
        if kind not in ("satellite", "aerial") or not isinstance(st, Mapping):
            continue
        if st.get("present") and not st.get("sharp_available") and not st.get("older"):
            continue
        if st.get("kept"):
            continue
        source = st.get("source")
        if source is None or not st.get("placeable"):
            continue
        sharp: bool | None = None
        if kind == "aerial" and getattr(source, "tiles", False):
            sharp = True
        try:
            out[kind] = estimate_download(report.get("game"), report.get("track"),
                                          report.get("layout"), folder, kind=kind,
                                          lap=report.get("reference_lap"),
                                          track_length_m=report.get("track_length_m") or None,
                                          sharp=sharp)
        except PictureError as exc:
            out[kind] = {"error": str(exc)}
        except Exception as exc:                                  # never a 500 for a size
            out[kind] = {"error": f"the size of the download could not be worked out "
                                  f"({type(exc).__name__})"}
    return out


def download(game: object, track: object, layout: object, folder: str | Path, *,
             kind: str | None = None, lap: int | None = None,
             track_length_m: float | None = None,
             opener: Callable[..., Any] | None = None, now: datetime | None = None,
             timeout: float = REQUEST_TIMEOUT_S,
             source: Source | None = None, sharp: bool | None = None) -> dict[str, Any]:
    """Download this track's picture once and keep it under the state root; return its record.

    `kind` names the picture: `satellite` (the world Sentinel-2 source) or `aerial` (the listed
    aerial source; sharp pieces for a tile-capable source). With no kind the v0.4.9 single aerial
    picture is made, as old callers expect. A picture already present or kept is returned without
    a request. The only function in the app that reaches a picture service, called by one route
    when the driver presses a download button. Raises `PictureError` with a sentence; nothing is
    written when anything fails.
    """
    given = kind is not None
    kind = kind or "aerial"
    if kind not in ("satellite", "aerial"):
        raise PictureError("own pictures are loaded on the picture page, not downloaded")
    source = source or source_for(game, track, layout, kind=kind)
    if source is None:
        raise PictureError(f"Sim Coach has no free {kind} picture listed for this track; load your "
                           "own picture and mark three places on it instead")
    timeout = max(float(timeout), float(getattr(source, "timeout_s", timeout)))
    use_tiles = bool(source.tiles and kind == "aerial"
                     and (sharp if sharp is not None else given))
    key = track_key(game, track, layout)

    def there_already() -> dict[str, Any] | None:
        meta, _problem = _valid_meta(key, kind)
        if meta is None or not _from_source(meta, source) or (use_tiles and meta.get("kind") == "wms"):
            return None
        return {**meta, "was_present": True}

    with _one_at_a_time():
        _mend(kind_directory(key, kind))
        _mend(kept_directory(key, kind))
        there = there_already()
        if there is not None:
            return there
        if _valid_meta(key, kind)[0] is None:
            back = _put_back(key, kind, source)
            if back is not None:
                return {**back, "was_kept": True}
    plan = _plan_download(game, track, layout, folder, kind=kind, lap=lap,
                          track_length_m=track_length_m, source=source,
                          sharp=(True if use_tiles else False))
    stamp = now or datetime.now(timezone.utc)
    placed = plan["placed"]
    source_info = _source_info(source)
    common = {
        "schema": SCHEMA, "game": game, "track": track, "layout": layout, "key": key,
        "picture": kind, "source": source_info, "attribution": source.credit(stamp.year),
        "downloaded_utc": stamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "bbox": placed["bbox"], "pixel_to_game": placed["pixel_to_game"],
        "fit": placed["fit"], "estimate_bytes": int(plan["estimate"]["bytes"]),
        "detail_m": float(source.nominal_m_per_px),
    }
    if not plan["use_tiles"]:
        wanted = (int(placed["image"]["width"]), int(placed["image"]["height"]))
        url = picture_url(source, placed["bbox"], wanted[0], wanted[1])
        body, media, width, height = _fetch_picture(url, opener=opener, timeout=timeout,
                                                    limit=MAX_DOWNLOAD_BYTES,
                                                    what="the picture service")
        if (width, height) != wanted:
            raise PictureError(
                f"the picture service answered a {width} by {height} picture for a request of "
                f"{wanted[0]} by {wanted[1]} pixels; a stretched picture would put the line in the "
                "wrong place, so nothing was saved")
        extension = "png" if media == "image/png" else "jpg"
        filename = f"picture.{extension}"
        record = {
            **common, "kind": "wms",
            "image": {"file": filename, "media_type": media, "width": width, "height": height,
                      "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()},
            "total_bytes": len(body),
        }
        with _one_at_a_time():
            there = there_already()              # the other window may have been quicker
            if there is not None:
                return there
            write_picture(key, body, record, filename=filename, kind=kind)
        return record

    files: list[tuple[str, bytes]] = []
    tiles_entries: list[dict[str, Any]] = []
    existing = plan["existing"]
    session = (_KeepAlive(urllib.parse.urlsplit(source.url).hostname or "", timeout)
               if opener is None else None)
    try:
        call_opener = session.open if session is not None else opener
        if existing is not None:
            overview_meta = dict((existing.get("image") or {}))
            overview_meta["file"] = plan["overview_name"]
            overview_meta["media_type"] = plan["overview_media"] or overview_meta.get("media_type") or "image/jpeg"
            overview_meta["bytes"] = int(overview_meta.get("bytes") or len(plan["overview_bytes"]))
            overview_meta.setdefault("sha256", hashlib.sha256(plan["overview_bytes"]).hexdigest())
            overview_meta["width"] = int(overview_meta.get("width") or 0)
            overview_meta["height"] = int(overview_meta.get("height") or 0)
            files.append((plan["overview_name"], plan["overview_bytes"]))
        else:
            wanted = (int(placed["image"]["width"]), int(placed["image"]["height"]))
            url = picture_url(source, placed["bbox"], wanted[0], wanted[1])
            body, media, width, height = _fetch_picture(url, opener=call_opener, timeout=timeout,
                                                        limit=MAX_DOWNLOAD_BYTES,
                                                        what="the picture service")
            if (width, height) != wanted:
                raise PictureError(
                    f"the picture service answered a {width} by {height} picture for a request of "
                    f"{wanted[0]} by {wanted[1]} pixels; a stretched picture would put the line in "
                    "the wrong place, so nothing was saved")
            extension = "png" if media == "image/png" else "jpg"
            overview_name = f"overview.{extension}"
            overview_meta = {"file": overview_name, "media_type": media, "width": width,
                             "height": height, "bytes": len(body),
                             "sha256": hashlib.sha256(body).hexdigest()}
            files.append((overview_name, body))
        tiles = plan["tiles"]
        for index, tile in enumerate(tiles):
            tile_bbox = {"crs": source.crs, "minx": float(tile["bbox"][0]),
                         "miny": float(tile["bbox"][1]), "maxx": float(tile["bbox"][2]),
                         "maxy": float(tile["bbox"][3])}
            tile_url = picture_url(source, tile_bbox, int(tile["width"]), int(tile["height"]))
            for again in (True, False):
                try:
                    piece, piece_media, piece_w, piece_h = _fetch_picture(
                        tile_url, opener=call_opener, timeout=timeout, limit=MAX_TILE_BYTES,
                        what=f"the picture service (piece {index + 1} of {len(tiles)})")
                    break
                except PictureError:
                    # one hiccup in hundreds of pieces would cost all the ones that did arrive
                    if not again:
                        raise
                    if session is not None:
                        session.close()
                    time.sleep(RETRY_AFTER_S)
            if (piece_w, piece_h) != (int(tile["width"]), int(tile["height"])):
                raise PictureError(
                    f"the picture service answered a {piece_w} by {piece_h} piece for a request of "
                    f"{tile['width']} by {tile['height']} pixels; a stretched picture would put the "
                    "line in the wrong place, so nothing was saved")
            piece_ext = "png" if piece_media == "image/png" else "jpg"
            piece_name = f"tile_{index:04d}.{piece_ext}"
            files.append((piece_name, piece))
            tiles_entries.append({
                "file": piece_name, "media_type": piece_media, "width": piece_w,
                "height": piece_h, "bytes": len(piece),
                "sha256": hashlib.sha256(piece).hexdigest(),
                "matrix": tile["matrix"], "rect": tile["rect"], "bbox": tile_bbox,
            })
    finally:
        if session is not None:
            session.close()
    total_bytes = sum(len(data) for _name, data in files)
    record = {
        **common, "kind": "tiles", "image": overview_meta, "tiles": tiles_entries,
        "total_bytes": total_bytes,
        "tile_grid": {"tile_px": TILE_PIXEL_SIZE, "metres_per_px": TILE_METRES_PER_PX,
                      "size_m": round(TILE_SIZE_M, 3), "buffer_m": TILE_BUFFER_M},
    }
    with _one_at_a_time():
        there = there_already()                  # the other window may have been quicker
        if there is not None:
            return there
        write_tiles(key, files, record)
    return record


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
        "picture": "driver",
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
        write_picture(key, data, meta, filename=filename, kind="driver")
    try:
        write_choice(game, track, layout, "own")
    except (PictureError, OSError):
        pass                      # the picture is saved; the Lines choice is a convenience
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
    meta, problem = read_meta(key, "driver")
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
    write_meta(key, meta, "driver")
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


def _mb_words(est: Mapping[str, Any] | None) -> str:
    """The sentence a download button stands beside before it is pressed."""
    if not est:
        return ""
    if est.get("error"):
        return str(est["error"])
    size = _size_words(float(est.get("bytes") or float(est.get("mb") or 0.0) * 1048576.0))
    tiles = int(est.get("tiles") or 0)
    if tiles:
        if int(est.get("bytes_overview") or 0) > 0:
            return f"about {size} in {tiles} sharp pieces and one overview"
        return f"about {size} in {tiles} sharp pieces"
    return f"about {size}"


def _size_words(size: float) -> str:
    """`28.4 MB`, or `6 kB` where a tenth of a megabyte would say nothing."""
    return f"{size / 1048576.0:.1f} MB" if size >= 104857.6 else f"{max(1, round(size / 1024.0))} kB"


def _detail_words(kind: str, source: Source | None, est: Mapping[str, Any] | None) -> str:
    if kind == "satellite":
        return "about 10 m of ground a dot: good for the whole lap, soft in a corner"
    if source is not None and source.tiles:
        return "sharp pieces at 0.2 m a dot along the driven line, with a whole-lap overview"
    detail = 0.0
    if est and not est.get("error"):
        detail = float(est.get("overview_metres_per_px") or 0.0)
    if detail <= 0.0 and source is not None:
        detail = float(source.nominal_m_per_px)
    return f"about {detail:g} m of ground a dot" if detail > 0.0 else "sized to the track"


def _as_pictures_state(state_of: Mapping[str, Any]) -> dict[str, Any]:
    """A v0.4.9 single-picture state made into the multi-kind one, for old callers and tests."""
    if isinstance(state_of.get("kinds"), Mapping):
        return dict(state_of)
    unplaced = bool(state_of.get("unplaced"))
    meta = state_of.get("meta")
    aerial = {
        "kind": "aerial", "source": state_of.get("source"),
        "placeable": bool(state_of.get("source") is not None and not unplaced),
        "unplaced": unplaced, "present": bool(state_of.get("present")),
        "kept": bool(state_of.get("kept")), "meta": meta,
        "problem": state_of.get("problem"),
        "sharp": bool(isinstance(meta, Mapping) and meta.get("kind") == "tiles"),
        "sharp_available": False,
    }
    satellite = {
        "kind": "satellite",
        "source": source_for(state_of.get("game"), state_of.get("track"),
                             state_of.get("layout"), kind="satellite"),
        "placeable": False, "unplaced": unplaced, "present": False, "kept": False,
        "meta": None, "problem": None, "sharp": False, "sharp_available": False,
    }
    driver = {
        "kind": "driver", "source": None, "placeable": False, "unplaced": False,
        "present": False, "kept": False, "meta": None, "problem": None,
        "sharp": False, "sharp_available": False,
    }
    choice = "aerial" if (aerial["present"] or aerial["kept"] or aerial["meta"]
                          or aerial["problem"]) else "satellite"
    return {"key": state_of.get("key"), "game": state_of.get("game"),
            "track": state_of.get("track"), "layout": state_of.get("layout"),
            "choice": choice, "stored_choice": choice,
            "choices": ["satellite", "aerial", "own", "none"], "choice_note": "",
            "kinds": {"satellite": satellite, "aerial": aerial, "driver": driver}}


def panel_html(session_id: str, state_of: Mapping[str, Any], *, lap: int | None = None,
               estimates: Mapping[str, Any] | None = None) -> str:
    """The Lines tab's picture controls: choose the picture, download it once, dim it, switch it off.

    Every choice is a plain button in a form, so it works with the keyboard, a screen reader and
    without scripts; the server remembers it per track under the state root. Each download button
    says the source, its licence and the MB of the download before it is pressed. No request
    leaves the PC until a download button is pressed.
    """
    state = _as_pictures_state(state_of)
    estimates = estimates or {}
    session = quote(str(session_id), safe="")
    base = f"/session/{session}/map-picture"
    choice = str(state.get("choice") or DEFAULT_CHOICE)
    choices = list(state.get("choices") or ["satellite", "own", "none"])
    labels = {"satellite": "Satellite", "aerial": "Aerial", "own": "Your picture", "none": "None"}
    parts = ["<div class='satbar' id='satpanel'>"]
    parts.append(f"<form class='satchoices' method='post' action='{base}/choice' "
                 "role='group' aria-label='Picture under the line'>"
                 "<span class='muted'>Picture</span>")
    for value in choices:
        pressed = "true" if value == choice else "false"
        active = " on" if value == choice else ""
        parts.append(f"<button type='submit' name='kind' value='{value}' "
                     f"aria-pressed='{pressed}' class='satchoice{active}'>"
                     f"{_esc(labels.get(value, value))}</button>")
    parts.append("</form>")
    parts.append("<label class='muted'>dim <input type='range' id='satdim' min='0' max='90' "
                 "step='10' value='40'></label><span class='muted' id='satdimword'>40 %</span>")
    if choice == "none":
        parts.append("<span class='muted'>The picture is switched off; the map shows the plain "
                     "line.</span>")
    elif choice in ("satellite", "aerial"):
        kind = choice
        st = state["kinds"][kind]
        meta = st.get("meta") if st.get("present") else None
        source = st.get("source")
        est = estimates.get(kind)
        problem = str(st.get("problem") or "")
        if meta is not None:
            # a picture that is there speaks for itself: where it comes from stands on it, and how it
            # was placed on the page "Pictures for this track"
            matrix = meta.get("pixel_to_game")
            if not (isinstance(matrix, list) and len(matrix) == 6):
                parts.append("<span class='muted satnote'>The picture is loaded for this track but "
                             "not placed yet.</span>")
            sharper = kind == "aerial" and st.get("sharp_available")
            if (sharper or st.get("older")) and est and est.get("error"):
                parts.append("<span class='muted satproblem'>" + _esc(str(est["error"])) + "</span>")
            elif (sharper or st.get("older")) and source is not None:
                url = f"{base}/download?kind={kind}" + (f"&lap={int(lap)}" if lap else "")
                name = ("Get the sharp aerial close-up" if sharper else
                        f"Get the newer picture ({source.name})")
                parts.append(f"<button id='satsharp' class='satdownload' data-kind='{kind}' "
                             f"data-url='{_esc(url)}'>{_esc(name)}</button>"
                             f"<span class='muted'>{_esc(_mb_words(est))}, once</span>")
        elif st.get("kept"):
            url = f"{base}/download?kind={kind}" + (f"&lap={int(lap)}" if lap else "")
            parts.append(
                f"<button id='satdownload' class='satdownload' data-kind='{kind}' data-kept='1' "
                f"data-url='{_esc(url)}'>Put the {kind} picture back</button>"
                "<span class='muted satnote'>It is still on this PC: nothing is downloaded.</span>")
        elif st.get("unplaced"):
            if kind == "satellite":
                parts.append("<span class='muted satnote'>A free satellite picture exists for every "
                             "track, but this layout has not been fitted to the real map yet, so it "
                             "cannot be put under the line. Load your own picture and mark three "
                             "places on it instead.</span>")
            else:
                parts.append("<span class='muted satnote'>" + _esc(_no_source_words(st)) +
                             ". Load your own picture and mark three places on it instead.</span>")
        elif source is not None and est and est.get("error"):
            parts.append("<span class='muted satproblem'>" + _esc(str(est["error"])) + "</span>")
        elif source is not None:
            url = f"{base}/download?kind={kind}" + (f"&lap={int(lap)}" if lap else "")
            words = _mb_words(est)
            detail = _detail_words(kind, source, est)
            licence = f"{source.name}, licence {source.licence}. {words}, once; {detail}."
            parts.append(
                f"<button id='satdownload' class='satdownload' data-kind='{kind}' "
                f"data-url='{_esc(url)}'>Download the {kind} picture for this track</button>"
                f"<span class='muted satnote'>{_esc(licence)}</span>")
        elif problem:
            parts.append("<span class='muted satnote'>No picture under the line yet — the picture "
                         "could not be used.</span>")
        else:
            name = "satellite" if kind == "satellite" else "aerial"
            parts.append("<span class='muted satnote'>Sim Coach has no free " + name + " picture "
                         "listed for this track; load one of your own and mark three places on it "
                         "instead.</span>")
        if problem:
            parts.append(f"<span class='muted satproblem'>{_esc(problem)}</span>")
    else:                                                        # the driver's own picture
        st = state["kinds"]["driver"]
        meta = st.get("meta") if st.get("present") else None
        if meta is not None:
            matrix = meta.get("pixel_to_game")
            if not (isinstance(matrix, list) and len(matrix) == 6):
                parts.append("<span class='muted satnote'>Your picture is loaded for this track but "
                             f"not placed yet — mark three places on it. <a href='{base}'>Mark the "
                             "places&hellip;</a></span>")
            else:
                pass                             # placed and shown: nothing to say
        elif st.get("problem"):
            parts.append("<span class='muted satnote'>Your picture could not be used. "
                         f"<a href='{base}'>Load it again&hellip;</a></span>")
            parts.append(f"<span class='muted satproblem'>{_esc(str(st['problem']))}</span>")
        else:
            parts.append("<span class='muted satnote'>No picture of your own yet — load one and "
                         f"mark three places on it. <a href='{base}'>Load your own "
                         "picture&hellip;</a></span>")
    parts.append(f"<a href='{base}'>Pictures for this track&hellip;</a>")
    if state.get("choice_note"):
        parts.append(f"<span class='muted satnote'>{_esc(str(state['choice_note']))}</span>")
    parts.append("<span id='satmsg' class='msg muted' role='status'></span>")
    parts.append("</div>")
    return "".join(parts)


def payload(session_id: str, state_of: Mapping[str, Any], kind: str | None = None
            ) -> dict[str, Any] | None:
    """The picture block of the Lines page's payload, or None when there is nothing to draw.

    Without `kinds` in `state_of` this is the v0.4.9 single-picture view, keeping its address
    `/map-picture/image?v=<mark>`; a click on it is answered from whichever kind carries that mark.
    For a tiled aerial picture the block carries the overview and the list of sharp pieces, each
    with its own matrix and game-metre rectangle, so the page draws only the pieces in view.
    """
    if not isinstance(state_of.get("kinds"), Mapping):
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
                "width": width, "height": height, "matrix": numbers,
                "attribution": str(meta.get("attribution") or ""),
                "kind": str(meta.get("kind") or ""), "detail_m": 0.0, "dim": 40}
    state = _as_pictures_state(state_of)
    if kind is None:
        choice = str(state.get("choice") or DEFAULT_CHOICE)
        if choice == "none":
            return None
        kind = "driver" if choice == "own" else choice
    st = (state.get("kinds") or {}).get(kind)
    if not st or not st.get("present"):
        return None
    meta = st.get("meta") or {}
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
    detail = float((meta.get("fit") or {}).get("detail_m") or meta.get("detail_m") or 0.0)
    if kind == "satellite":
        detail = SATELLITE_NOMINAL_M_PER_PX
    block: dict[str, Any] = {
        "url": f"/session/{session}/map-picture/image/{kind}" + (f"?v={mark}" if mark else ""),
        "width": width, "height": height, "matrix": numbers,
        "attribution": str(meta.get("attribution") or ""),
        "kind": str(meta.get("kind") or ""), "picture": kind,
        "detail_m": detail, "dim": 40,
    }
    if kind == "satellite":
        block["honesty"] = SATELLITE_HONESTY
        block["soft_scale"] = round(SATELLITE_SOFT_DOT_PX / max(SATELLITE_NOMINAL_M_PER_PX, 1e-9), 4)
    if meta.get("kind") == "tiles":
        tiles_payload: list[dict[str, Any]] = []
        for index, tile in enumerate(meta.get("tiles") or []):
            tmark = str(tile.get("sha256") or "")[:16]
            try:
                tmatrix = [float(value) for value in tile["matrix"]]
                trect = [float(value) for value in tile["rect"]]
                twidth = int(tile["width"])
                theight = int(tile["height"])
            except (KeyError, TypeError, ValueError):
                continue
            tiles_payload.append({
                "url": f"/session/{session}/map-picture/tile/aerial/{index}"
                       + (f"?v={tmark}" if tmark else ""),
                "width": twidth, "height": theight,
                "matrix": tmatrix, "rect": trect,
            })
        overview_m = float((meta.get("fit") or {}).get("metre_per_px") or 3.2)
        block["tiles"] = tiles_payload
        block["tile_count"] = len(tiles_payload)
        block["detail_m"] = float(meta.get("detail_m") or TILE_METRES_PER_PX)
        block["overview_metres_per_px"] = round(overview_m, 3)
        block["tiles_below_m"] = round(980.0 * overview_m * 0.6, 1)
    return block


def payloads(session_id: str, state_of: Mapping[str, Any]) -> dict[str, Any]:
    """The Lines page's payload for every picture kind the track offers, by choice name."""
    state = _as_pictures_state(state_of)
    out: dict[str, Any] = {}
    for choice, kind in (("satellite", "satellite"), ("aerial", "aerial"), ("own", "driver")):
        out[choice] = payload(session_id, state, kind)
    return out


def active_payload(session_id: str, state_of: Mapping[str, Any]) -> dict[str, Any] | None:
    """The block the map draws for the remembered choice, or None when the choice is none."""
    return payload(session_id, state_of, None)


def controls_js() -> str:
    """The Lines tab's picture controls: remember the dim level, redraw, and the one download click.

    A separate block after the map's own script, so the map script does not grow a second reason to
    fail: `render` is the map's own function and the picture's state is `window.simcoachSatellite`,
    which `_lines_script` reads when it draws. The choice itself is a plain form the server
    remembers per track, so it survives a reload, a restart and a browser without scripts.
    """
    return r"""
(function () {
  var DIM_KEY = 'simcoach.satellite.dim';
  var sat = window.simcoachSatellite = window.simcoachSatellite || {dim: 40};
  try {
    var raw = localStorage.getItem(DIM_KEY);
    if (raw !== null && raw !== '') {
      var stored = Number(raw);
      if (isFinite(stored)) sat.dim = Math.max(0, Math.min(90, Math.round(stored / 10) * 10));
    }
  } catch (error) {}
  var slider = document.getElementById('satdim');
  var word = document.getElementById('satdimword');
  function paint() {
    if (slider) slider.value = String(sat.dim);
    if (word) word.textContent = sat.dim + ' %';
  }
  function redraw() { if (typeof render === 'function') render(); }
  if (slider) {
    slider.addEventListener('input', function () {
      var value = Number(slider.value);
      sat.dim = isFinite(value) ? Math.max(0, Math.min(90, Math.round(value / 10) * 10)) : 40;
      if (word) word.textContent = sat.dim + ' %';
      try { localStorage.setItem(DIM_KEY, String(sat.dim)); } catch (error) {}
      redraw();
    });
  }
  var buttons = Array.prototype.slice.call(document.querySelectorAll('.satdownload'));
  buttons.forEach(function (button) {
    if (typeof fetch !== 'function') return;
    button.addEventListener('click', function () {
      var msg = document.getElementById('satmsg');
      button.disabled = true;
      if (msg) msg.textContent = button.getAttribute('data-kept') ? 'putting it back\u2026'
        : 'downloading the picture\u2026 (one download, kept on this PC)';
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
  });
  paint();
  if (sat.dim !== 40) redraw();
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
.satchoices { display: flex; flex-wrap: wrap; align-items: center; gap: .3rem; margin: 0; }
.satchoices button[aria-pressed=true] { font-weight: 700; outline: 2px solid var(--sel);
         outline-offset: 1px; }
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
    """The picture page: what exists for this track, the MB before a download, own picture marks."""
    folder = Path(folder)
    session_id = session_id or folder.name
    session = quote(str(session_id), safe="")
    base = f"/session/{session}/map-picture"
    game, track, layout = report.get("game"), report.get("track"), report.get("layout")
    state = pictures_state(game, track, layout)
    estimates = estimates_for(folder, report, state)
    title = f"{track or 'this track'} {layout or ''}".strip()
    payload_line = _line_payload(folder, report)
    if payload_line is None:
        return refusal_page(session_id,
                            "This drive has no x/z positions to draw a line on, so a picture "
                            "cannot be placed under it. AMS2 records positions through the native "
                            "source, not through SimHub.")
    points, view, lap_number = payload_line

    def download_url(kind: str) -> str:
        return f"{base}/download?kind={kind}" + (f"&lap={int(lap_number)}" if lap_number else "")

    def remove_button(kind: str, label: str, kept: bool) -> str:
        mark = fingerprint(state["kinds"][kind].get("meta"))
        attrs = f" data-kind='{kind}' data-seen='{_esc(mark)}'" + (" data-kept='1'" if kept else "")
        return (f"<button class='removepicture'{attrs}>{label}</button>"
                "<span class='removemsg msg muted' role='status'></span>")

    def kind_section(kind: str, heading: str, intro: str) -> str:
        st = state["kinds"][kind]
        meta = st["meta"] if st["present"] else None
        source = st["source"]
        est = estimates.get(kind)
        problem = str(st.get("problem") or "")
        out = [f"<h2>{_esc(heading)}</h2>", f"<p class='note'>{intro}</p>"]
        if meta is not None:
            image = meta.get("image") or {}
            label = str((meta.get("source") or {}).get("label") or kind)
            attribution = str(meta.get("attribution") or "")
            fit_sentence = str((meta.get("fit") or {}).get("sentence") or "")
            total = int(meta.get("total_bytes") or image.get("bytes") or 0)
            if meta.get("kind") == "tiles":
                count = len(meta.get("tiles") or [])
                out.append(f"<p><strong>{_esc(label)}</strong> — {count} sharp pieces at 0.2 m a "
                           f"dot and a {int(image.get('width') or 0)} × "
                           f"{int(image.get('height') or 0)} overview "
                           f"({_size_words(total)} on this PC)."
                           + (f" {_esc(attribution)}" if attribution else "") + "</p>")
            else:
                out.append(f"<p><strong>{_esc(label)}</strong> — {int(image.get('width') or 0)} × "
                           f"{int(image.get('height') or 0)} pixels ({_size_words(total)} on this PC)."
                           + (f" {_esc(attribution)}" if attribution else "") + "</p>")
            if fit_sentence:
                out.append(f"<p class='muted note'>{_esc(fit_sentence)}</p>")
            out.append("<p class='acts'>" + remove_button(
                kind, "Take it off the map" if kind != "driver" else "Remove the picture",
                kept=(kind != "driver")) + "</p>")
            if st.get("older") and est and not est.get("error"):
                out.append(f"<p class='acts'><button class='satdownload' data-url='{_esc(download_url(kind))}'>"
                           f"Get the newer picture ({_esc(source.name)})</button>"
                           "<span class='msg muted' role='status'></span></p>"
                           f"<p class='note'>{_esc(_mb_words(est))}, licence {_esc(source.licence)}.</p>")
            if kind == "aerial" and st.get("sharp_available") and est and est.get("error"):
                out.append(f"<p class='msg bad'>{_esc(str(est['error']))}</p>")
            elif kind == "aerial" and st.get("sharp_available"):
                words = _mb_words(est)
                who = source.name if source is not None else "the listed source"
                out.append(
                    f"<p class='acts'><button id='satsharp' class='satdownload' "
                    f"data-url='{_esc(download_url('aerial'))}'>Get the sharp aerial close-up"
                    f"</button><span class='msg muted' role='status'></span></p>"
                    f"<p class='note'>It keeps the overview on this PC and downloads only the sharp "
                    f"pieces: {_esc(words)} in {int((est or {}).get('tiles') or 0)} pieces at 0.2 m "
                    f"a dot, from the {_esc(who)}. One download, kept and used offline "
                    "afterwards.</p>")
        elif st.get("kept"):
            name = "satellite" if kind == "satellite" else "aerial"
            out.append(
                f"<p class='acts'><button id='download' class='satdownload' data-kept='1' "
                f"data-url='{_esc(download_url(kind))}'>Put the {name} picture back</button>"
                "<span class='msg muted' role='status'></span></p>"
                "<p class='note'>It is still on this PC: nothing will be downloaded.</p>")
        elif st.get("unplaced"):
            if kind == "satellite":
                out.append("<p class='note'>A free satellite picture exists for every track, but "
                           "this layout has not been fitted to the real map yet, so it cannot be "
                           "put under the line. Load your own picture below and mark three places "
                           "on it.</p>")
            else:
                out.append("<p class='note'>" + _esc(_no_source_words(st)) + ". Load your own "
                           "picture below and mark three places on it.</p>")
        elif source is not None and est and est.get("error"):
            out.append(f"<p class='msg bad'>{_esc(str(est['error']))}</p>")
        elif source is not None:
            words = _mb_words(est)
            detail = _detail_words(kind, source, est)
            out.append(
                f"<p class='acts'><button id='download' class='satdownload' "
                f"data-url='{_esc(download_url(kind))}'>Download the {kind} picture for this "
                "track</button><span class='msg muted' role='status'></span></p>"
                f"<p class='note'>One download from the {_esc(source.name)} (licence "
                f"{_esc(source.licence)}), kept on this PC and used offline afterwards; the source "
                f"is named on the picture. {_esc(words)}; {_esc(detail)}.</p>")
        else:
            out.append("<p class='note'>Sim Coach has no free " + kind + " picture listed for this "
                       "track; load a picture of your own below.</p>")
        if problem:
            # what is there cannot be shown: let the driver clear it away
            out.append(f"<p class='msg bad'>{_esc(problem)}</p><p class='acts'>"
                       + remove_button(kind, "Remove what is left of it", False) + "</p>")
        return "".join(out)

    # -- the driver's own picture and its marks
    driver = state["kinds"]["driver"]
    driver_meta = driver["meta"] if driver["present"] else None
    own_bits = ["<h2>Load a picture of your own</h2>",
                "<p class='note'>A photo, a screenshot or a printed map — PNG or JPEG, up to 25 MB. "
                "It stays on this PC and is kept beside the downloaded pictures.</p>",
                "<p class='acts'><input type='file' id='file' accept='image/png,image/jpeg'>"
                "<button id='upload'>Use this picture</button>"
                "<span id='uploadmsg' class='msg' role='status'></span></p>"]
    if driver_meta is not None:
        image = driver_meta.get("image") or {}
        own_bits.append(
            f"<p><strong>Your picture</strong> — {int(image.get('width') or 0)} × "
            f"{int(image.get('height') or 0)} pixels."
            + (" It is fitted under the line." if isinstance(driver_meta.get("pixel_to_game"), list)
               else " It is not placed yet: mark three places on it below.")
            + "</p>")
        own_bits.append("<p class='acts'>" + remove_button("driver", "Remove the picture", False)
                        + "</p>")
    elif driver.get("problem"):
        own_bits.append(f"<p class='msg bad'>{_esc(str(driver['problem']))}</p><p class='acts'>"
                        + remove_button("driver", "Remove what is left of it", False) + "</p>")

    marks_section = ""
    marks_payload: dict[str, Any] = {"session": session, "lap": lap_number, "view": view,
                                     "points": points, "hasPicture": False, "fitted": False}
    if driver_meta is not None:
        image = driver_meta.get("image") or {}
        width = int(image.get("width") or 0)
        height = int(image.get("height") or 0)
        matrix = driver_meta.get("pixel_to_game")
        fitted = isinstance(matrix, list) and len(matrix) == 6
        polyline = " ".join(
            f"{view['ox'] + (x - view['x']) * view['scale']:.1f},"
            f"{view['oy'] + (z - view['z']) * view['scale']:.1f}" for x, z, _d in points)
        marks_payload.update({"hasPicture": True, "fitted": bool(fitted),
                              "width": width, "height": height,
                              "image": f"{base}/image/driver",
                              "matrix": matrix if fitted else None,
                              "marks": driver_meta.get("marks") or []})
        marks_section = (
            "<section id='markssec'>"
            "<h2>Mark the places on it</h2>"
            "<p class='note'>Find the same place on both pictures: click it on your picture, "
            "then click it on the line. Start with the start/finish line and two corners — three "
            "places are needed, and more places make the fit better. A place off the existing "
            "line is ignored.</p>"
            "<div class='pairs'>"
            "<figure><figcaption>Your picture — click a place</figcaption>"
            f"<svg id='picsvg' class='pic' viewBox='0 0 {width} {height}' "
            f"style='aspect-ratio:{width}/{height}' role='img' "
            "aria-label='your picture, click a place on it'>"
            f"<image x='0' y='0' width='{width}' height='{height}' "
            f"preserveAspectRatio='none' href='{_esc(f'{base}/image/driver')}'/></svg></figure>"
            "<figure><figcaption>The line of lap "
            f"{int(lap_number)} — click the same place</figcaption>"
            "<svg id='linesvg' class='line' viewBox='0 0 560 420' "
            "style='aspect-ratio:560/420' role='img' "
            "aria-label='the driven line, click the same place on it'>"
            f"<polyline points='{polyline}' fill='none' stroke='var(--line)' "
            "stroke-width='1.6'/></svg></figure>"
            "</div>"
            "<p class='step' id='markstep'>Click a place on your picture.</p>"
            "<table class='pairs-table' id='pairtable'><thead><tr><th>#</th>"
            "<th>picture (px)</th><th>lap distance</th><th>line (m)</th><th></th></tr></thead>"
            "<tbody></tbody></table>"
            "<p class='acts'><button id='fit' disabled>Fit and save</button>"
            "<button id='clear'>Clear the marks</button>"
            "<span id='fitmsg' class='msg' role='status'></span></p>"
            "</section>")

    body = (
        f"{_tools(session_id)}<main>"
        f"<h1>Picture under the line — {_esc(title)}</h1>"
        "<p class='muted note'>The Lines tab draws your laps on the track and can show a picture "
        "underneath: the world satellite picture, an aerial picture where one is listed, or one "
        "of your own. Every picture is kept on this PC and used offline afterwards; nothing is "
        "sent anywhere.</p>"
        "<section id='pictures'>"
        "<h2>What exists for this track</h2>"
        "<span id='downloadmsg' class='msg' role='status'></span>"
        + kind_section(
            "aerial", "Aerial picture",
            "Taken from a plane, sharp enough to see the kerbs, where a free source is listed for this track: "
            "the Nürburgring, Imola, Laguna Seca and Sebring. The source and its licence are named on the "
            "picture.")
        + kind_section(
            "satellite", "Satellite picture",
            f"The whole world from {_esc(EOX_S2CLOUDLESS.name)}, about 10 m of ground a dot, licence "
            f"{_esc(EOX_S2CLOUDLESS.licence)}. Good for the whole lap, soft in a corner. The source is named on "
            "the picture.")
        + "</section>"
        + "<section id='own'>" + "".join(own_bits) + "</section>"
        + marks_section
        + f"<p class='muted note'><a href='/session/{session}?tab=lines'>"
        "&larr; back to the Lines map</a></p>"
        "</main>")

    data = json.dumps(marks_payload, separators=(",", ":")).replace("<", "\\u003c")
    script = ("const MARKS = " + data + ";\n" + _MARKS_JS + "\n" + _THEME_SCRIPT)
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
  function showNode(node, text, bad) {
    if (!node) return;
    node.textContent = text || '';
    node.className = bad ? 'msg bad' : 'msg muted';
  }
  var downloads = Array.prototype.slice.call(document.querySelectorAll('.satdownload'));
  downloads.forEach(function (button) {
    button.addEventListener('click', function () {
      var msg = button.parentNode ? button.parentNode.querySelector('[role="status"]') : null;
      if (!msg) msg = document.getElementById('downloadmsg');
      button.disabled = true;
      showNode(msg, button.getAttribute('data-kept') ? 'putting it back\u2026'
        : 'downloading the picture\u2026 (one download, kept on this PC)', false);
      postJson(button.getAttribute('data-url')).then(function (payload) {
        showNode(msg, (payload && payload.sentence) || 'downloaded', false);
        window.location.reload();
      }).catch(function (error) {
        button.disabled = false;
        showNode(msg, String(error && error.message ? error.message : error), true);
      });
    });
  });
  var removes = Array.prototype.slice.call(document.querySelectorAll('.removepicture'));
  removes.forEach(function (button) {
    button.addEventListener('click', function () {
      var kind = button.getAttribute('data-kind') || 'driver';
      var kept = button.getAttribute('data-kept') === '1';
      var msg = button.parentNode ? button.parentNode.querySelector('.removemsg') : null;
      if (!kept && !button.getAttribute('data-sure')) {
        button.setAttribute('data-sure', '1');
        button.textContent = 'Yes, remove it';
        showNode(msg, (kind === 'driver' ? 'The picture and the places marked on it are' : 'It is')
             + ' deleted from this PC. Press again to remove.', false);
        return;
      }
      button.disabled = true;
      showNode(msg, kept ? 'taking it off the map\u2026 (it stays on this PC)' : 'removing\u2026', false);
      postJson(base + '/remove?kind=' + encodeURIComponent(kind) + '&seen='
               + encodeURIComponent(button.getAttribute('data-seen') || '')).then(function () {
        window.location.reload();
      }).catch(function (error) {
        button.disabled = false;
        showNode(msg, String(error && error.message ? error.message : error), true);
      });
    });
  });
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
