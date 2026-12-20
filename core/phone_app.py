"""The phone pages as an installable web app: manifest, home-screen icons and the offline shell.

The second screen (`core/second_screen.py`) already answers the live page on the private network and,
with a certificate, over https. This module adds what a phone or tablet needs to put that page on
its home screen and open it like an app:

* a **web app manifest** (`/manifest.webmanifest`) with the app's name, its colours and the icons;
* **three icons** (`/icon-192.png`, `/icon-512.png`, `/apple-touch-icon.png`) drawn from the app's
  own steering-wheel mark, so there is no image file to ship and no path to get wrong;
* a **service worker** (`/sw.js`) that keeps the page shell on the device, so the page still opens
  when the PC is off or on another network;
* the `<head>` tags that point at them and the small script that registers the worker, built by
  `head_tags` and `registration_script` and placed in the pages by their own renderers.

Every one of these routes is served by the second-screen listener under the same three rules as
every other route: private-network peers only, the token on every address, and GET/HEAD only.

**What the certificate decides.** Installability and service workers need a secure context — an
`https` address, or `127.0.0.1` on the PC itself. With `make_certificate()` and a trusted
certificate the Android browser offers *Install app* and the offline shell registers; on plain
`http` both browsers still add a home-screen shortcut from the manifest (name and icon), but the
browser exposes no `navigator.serviceWorker` there, so no worker registers and nothing on the page
claims the shell is kept. That is the honest split, and the pairing page says it in one paragraph.

**What the worker caches, and what it never does.** It keeps the page shell (`/live`), the manifest,
the three icons and the wake clip, keyed by the exact address including the token. It never touches
`/api/...`: the numbers come from the PC, and a cached number would be a stale number shown as live.
When a navigation cannot reach the PC and is not in the cache, the worker answers 503 with a plain
sentence saying the PC is not reachable — a failure that looks like a failure, not a blank page.
The cache is the browser's own storage on the device; when the token is replaced by **forget all
devices**, the next page load registers `/sw.js?t=<new token>`, and the worker's `activate` step
deletes every cached entry that carries the old token.
"""

from __future__ import annotations

import html
import json
import math
import struct
import zlib
from typing import Any
from urllib.parse import quote

#: The name the home screen shows. One name on Android, iOS and the manifest.
APP_NAME = "Sim Coach"
SHORT_NAME = "Sim Coach"
DESCRIPTION = "Live lap numbers from Sim Coach on your PC."

#: The app's three colour modes, with the same background values `core/serve.py` uses for
#: `theme-white`, `theme-grey` and `theme-dark`. `theme_color` is what the device paints its own
#: bars with; `background_color` is the splash screen behind the icon. The live page's own palette
#: is the dark one (`#0e0f12`), so that is what an address without `&theme=` gets.
THEMES: dict[str, dict[str, str]] = {
    "white": {"theme_color": "#ffffff", "background_color": "#ffffff"},
    "grey": {"theme_color": "#f2f2f4", "background_color": "#f2f2f4"},
    "dark": {"theme_color": "#0e0f12", "background_color": "#0e0f12"},
}
DEFAULT_THEME = "dark"

#: The three icons, by the route that serves them: 192 and 512 are what the manifest declares
#: (Chrome asks for both), 180 is the apple-touch-icon iPhone and iPad use.
ICON_ROUTES: dict[str, int] = {
    "/icon-192.png": 192,
    "/icon-512.png": 512,
    "/apple-touch-icon.png": 180,
}

#: The route the service worker is served on, and the cache name prefix it owns. The cache name is
#: the browser's own storage for this origin; the prefix lets `activate` clear this app's old
#: entries without touching anything else the browser keeps.
SERVICE_WORKER_ROUTE = "/sw.js"
CACHE_NAME = "simcoach-phone-v1"
CACHE_PREFIX = "simcoach-phone-"

#: The paths the worker may keep. `/api/...` is deliberately absent: the live numbers are never
#: cached, and neither is the pairing page or the certificate — those are network-only.
SHELL_PATHS: tuple[str, ...] = (
    "/live",
    "/manifest.webmanifest",
    "/icon-192.png",
    "/icon-512.png",
    "/apple-touch-icon.png",
    "/wake.mp4",
)


# -------------------------------------------------------------------------------------- the icons
# The app's own wheel mark, read from `core/serve.py`'s `_wait_html` SVG (44 x 44 viewBox): a rim,
# a hub and three spokes, the first blue and the second red. Drawn here pixel by pixel at any size
# with an analytic one-pixel edge, so the three PNGs are the same mark at 180, 192 and 512 and
# there is no binary file to ship. The mark is scaled to 86 % so it stays inside a maskable icon's
# safe circle (80 % of the width); the background is the live page's own dark colour, full bleed,
# and opaque because iOS puts transparency behind a home-screen icon.
_BG = (14, 15, 18)        # #0e0f12
_FG = (242, 243, 245)     # #f2f3f5
_BLUE = (43, 125, 233)    # #2b7de9
_RED = (229, 56, 59)      # #e5383b
_ICON_SCALE = 0.86

_icons: dict[int, bytes] = {}


def _clamp01(value: float) -> float:
    return 0.0 if value < 0.0 else 1.0 if value > 1.0 else value


def _segment_distance(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    """Distance from (px, py) to the segment (ax, ay)-(bx, by); round ends come from the distance."""
    dx, dy = bx - ax, by - ay
    t = _clamp01(((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy))
    return math.hypot(ax + t * dx - px, ay + t * dy - py)


def _blend(pixel: tuple[int, int, int], colour: tuple[int, int, int], cover: float) -> tuple[int, int, int]:
    if cover <= 0.0:
        return pixel
    if cover >= 1.0:
        return colour
    return (int(round(pixel[0] + (colour[0] - pixel[0]) * cover)),
            int(round(pixel[1] + (colour[1] - pixel[1]) * cover)),
            int(round(pixel[2] + (colour[2] - pixel[2]) * cover)))


def _png(width: int, height: int, raw: bytes) -> bytes:
    """A PNG from unfiltered RGB scanlines: signature, IHDR, IDAT, IEND (stdlib only)."""
    def chunk(tag: bytes, body: bytes) -> bytes:
        return (struct.pack(">I", len(body)) + tag + body
                + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)   # 8-bit RGB, no alpha
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def _draw_icon(size: int) -> bytes:
    """The wheel mark on a full-bleed dark square, `size` x `size`, as PNG bytes."""
    unit = 44.0 / (size * _ICON_SCALE)        # mark units covered by one output pixel
    raw = bytearray()
    for row in range(size):
        raw.append(0)                          # PNG filter 0: none
        v = 22.0 + ((row + 0.5) * 44.0 / size - 22.0) / _ICON_SCALE
        for col in range(size):
            u = 22.0 + ((col + 0.5) * 44.0 / size - 22.0) / _ICON_SCALE
            colour = _BG
            # rim: circle r 17.5, stroke 3 (half 1.5)
            distance = abs(math.hypot(u - 22.0, v - 22.0) - 17.5) - 1.5
            colour = _blend(colour, _FG, _clamp01(0.5 - distance / unit))
            # the three spokes, stroke 3.4 (half 1.7), round caps
            for ax, ay, bx, by, ink in ((22.0, 5.0, 22.0, 18.6, _BLUE),
                                        (7.4, 30.5, 19.1, 23.7, _RED),
                                        (24.9, 23.7, 36.6, 30.5, _FG)):
                distance = _segment_distance(u, v, ax, ay, bx, by) - 1.7
                colour = _blend(colour, ink, _clamp01(0.5 - distance / unit))
            # hub: circle r 3.4
            distance = math.hypot(u - 22.0, v - 22.0) - 3.4
            colour = _blend(colour, _FG, _clamp01(0.5 - distance / unit))
            raw.extend(colour)
    return _png(size, size, bytes(raw))


def icon(size: int) -> bytes:
    """The PNG bytes for one icon size; drawn once per run and kept."""
    if size <= 0 or size > 1024:
        raise ValueError(f"no icon at {size} px: the three are {sorted(ICON_ROUTES.values())}")
    if size not in _icons:
        _icons[size] = _draw_icon(size)
    return _icons[size]


# ------------------------------------------------------------------------------------ the manifest
def theme_error(theme: str) -> str | None:
    """The sentence for a theme name that is not one of the three, or None when it is."""
    if theme in THEMES:
        return None
    return (f"unknown theme {theme!r}: the three colour modes are white, grey and dark\n")


def manifest(token: str, *, theme: str = DEFAULT_THEME) -> dict[str, Any]:
    """The web app manifest for this listener's token, as the JSON object a browser reads.

    `start_url` carries the token because every route of this listener does: without it the icon
    would open a page that answers 401. `id` does not carry the token, so after **forget all
    devices** a new token is the same installed app's identity with a new `start_url` rather than
    a second install beside the first. The three icons are the same drawing at 192, 512 and (as
    maskable) 512, all with the token.
    """
    palette = THEMES[theme]
    q = quote(str(token), safe="")
    return {
        "id": "/live",
        "name": APP_NAME,
        "short_name": SHORT_NAME,
        "description": DESCRIPTION,
        "start_url": f"/live?t={q}",
        "scope": "/",
        "display": "standalone",
        "background_color": palette["background_color"],
        "theme_color": palette["theme_color"],
        "icons": [
            {"src": f"/icon-192.png?t={q}", "sizes": "192x192", "type": "image/png",
             "purpose": "any"},
            {"src": f"/icon-512.png?t={q}", "sizes": "512x512", "type": "image/png",
             "purpose": "any"},
            {"src": f"/icon-512.png?t={q}", "sizes": "512x512", "type": "image/png",
             "purpose": "maskable"},
        ],
    }


def manifest_json(token: str, *, theme: str = DEFAULT_THEME) -> bytes:
    """`manifest`, encoded the way the `/manifest.webmanifest` route answers it."""
    return json.dumps(manifest(token, theme=theme), ensure_ascii=True, indent=1).encode("utf-8")


# ------------------------------------------------------------------------------------ page wiring
def _url(path: str, token: str | None, **params: str) -> str:
    """A listener address with the token (when there is one) and any extra parameters."""
    query = []
    if token is not None:
        query.append("t=" + quote(str(token), safe=""))
    query.extend(f"{name}={quote(value, safe='')}" for name, value in params.items())
    return path + ("?" + "&".join(query) if query else "")


def head_tags(token: str | None, *, theme: str = DEFAULT_THEME) -> str:
    """The `<head>` links and metas that make a page installable, for the page's renderer.

    `token` is the listener's token (None renders the links without a query, which is what tests
    that call a renderer directly get); the manifest and the icons must carry it because the
    listener requires it on every route. The theme colour follows the same three colour modes the
    app's own pages use, and `apple-mobile-web-app-status-bar-style` is only named for the dark
    mode: on white and grey the platform's default bar is the right one.
    """
    palette = THEMES[theme]
    # the manifest's own default is the dark palette, so the plain address is also what the service
    # worker precaches; only a non-default mode needs to be named in the link
    manifest_params = {} if theme == DEFAULT_THEME else {"theme": theme}
    manifest_href = _url("/manifest.webmanifest", token, **manifest_params)
    tags = [
        f'<link rel="manifest" href="{html.escape(manifest_href, quote=True)}">',
        f'<link rel="apple-touch-icon" sizes="180x180" '
        f'href="{html.escape(_url("/apple-touch-icon.png", token), quote=True)}">',
        f'<link rel="icon" type="image/png" sizes="192x192" '
        f'href="{html.escape(_url("/icon-192.png", token), quote=True)}">',
        f'<meta name="theme-color" content="{palette["theme_color"]}">',
        f'<meta name="color-scheme" content="{"dark" if theme == "dark" else "light"}">',
        '<meta name="mobile-web-app-capable" content="yes">',
        '<meta name="apple-mobile-web-app-capable" content="yes">',
        f'<meta name="apple-mobile-web-app-title" content="{html.escape(APP_NAME, quote=True)}">',
    ]
    if theme == "dark":
        tags.append('<meta name="apple-mobile-web-app-status-bar-style" content="black">')
    return "\n".join(tags)


def registration_script() -> str:
    """The lines appended to the live page's own script block that register the service worker.

    Kept in the page's one script block (its tests run the block as a unit), and guarded with
    `typeof navigator` so the script audit's stub without a `navigator` runs it unchanged. On a
    plain `http` address `navigator.serviceWorker` does not exist, so nothing is registered and
    nothing is claimed.
    """
    return (
        "\n// the home-screen shell: only where the browser has a service worker (a secure context)\n"
        "if (typeof navigator !== 'undefined' && navigator.serviceWorker\n"
        "    && typeof navigator.serviceWorker.register === 'function') {\n"
        "  navigator.serviceWorker.register('/sw.js?t=' + encodeURIComponent(token()))\n"
        "    .catch(function () {});\n"
        "}\n"
    )


# ------------------------------------------------------------------------------ the service worker
#: The offline shell, served at `/sw.js?t=<token>`. It reads the token from its own address, so
#: the script itself is constant; the browser keys the registration by the full script URL.
SERVICE_WORKER_JS = r"""'use strict';
// Sim Coach phone shell. Served by the second-screen listener at /sw.js?t=<token>: the token is
// read from this script's own address, so the worker only ever fetches and keeps addresses a
// paired device may open. /api/... is never cached — the numbers come from the PC.
var TOKEN = new URL(self.location.href).searchParams.get('t') || '';
var CACHE = '__CACHE_NAME__';
var PATHS = ['/live', '/manifest.webmanifest', '/icon-192.png', '/icon-512.png',
             '/apple-touch-icon.png', '/wake.mp4'];
var SHELL = PATHS.map(function (path) {
  return path + '?t=' + encodeURIComponent(TOKEN);
});
var OFFLINE = '<!doctype html><html lang="en"><head><meta charset="utf-8">' +
  '<meta name="viewport" content="width=device-width, initial-scale=1">' +
  '<title>Sim Coach · not reachable</title></head><body>' +
  '<h1>Sim Coach is not reachable</h1>' +
  '<p>This device cannot reach the PC right now: it is off, asleep, or on another network. ' +
  'The live numbers come from the PC and are never stored on this device.</p></body></html>';

self.addEventListener('install', function (event) {
  event.waitUntil(caches.open(CACHE).then(function (cache) {
    return cache.addAll(SHELL);
  }).then(function () {
    return self.skipWaiting();
  }));
});

self.addEventListener('activate', function (event) {
  event.waitUntil(caches.keys().then(function (names) {
    return Promise.all(names.filter(function (name) {
      return name.indexOf('__CACHE_PREFIX__') === 0 && name !== CACHE;
    }).map(function (name) { return caches.delete(name); }));
  }).then(function () {
    return caches.open(CACHE);
  }).then(function (cache) {
    // a token replaced by "forget all devices" takes the old token's cached pages with it
    return cache.keys().then(function (requests) {
      return Promise.all(requests.filter(function (request) {
        var token = '';
        try { token = new URL(request.url).searchParams.get('t') || ''; } catch (error) { token = ''; }
        return token !== TOKEN;
      }).map(function (request) { return cache.delete(request); }));
    });
  }).then(function () {
    return self.clients.claim();
  }));
});

function inShell(url) {
  return PATHS.indexOf(url.pathname) >= 0;
}

function keep(request, response) {
  if (!response || !response.ok) return response;
  var copy = response.clone();
  caches.open(CACHE).then(function (cache) { return cache.put(request, copy); }).catch(function () {});
  return response;
}

self.addEventListener('fetch', function (event) {
  var request = event.request;
  if (request.method !== 'GET') return;
  var url;
  try { url = new URL(request.url); } catch (error) { return; }
  if (url.origin !== self.location.origin) return;
  if (url.pathname.indexOf('/api/') === 0) return;   // live numbers: always from the PC
  if (!inShell(url)) return;                          // pairing, certificate, anything else: network only
  if (url.pathname === '/live') {
    // the page shell: fresh from the PC when it answers, the cached copy when it does not
    event.respondWith(fetch(request).then(function (response) {
      return keep(request, response);
    }).catch(function () {
      return caches.match(request).then(function (hit) {
        if (hit) return hit;
        return new Response(OFFLINE, {
          status: 503, statusText: 'Offline',
          headers: {'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store'}});
      });
    }));
    return;
  }
  // icons, manifest and the wake clip: cache first, network when they are not kept yet
  event.respondWith(caches.match(request).then(function (hit) {
    if (hit) return hit;
    return fetch(request).then(function (response) { return keep(request, response); });
  }));
});
"""


def service_worker() -> str:
    """The service worker script, served at `/sw.js?t=<token>`.

    The cache name the module reports and the one the script uses are the same string: the script
    carries two placeholders and they are filled here, so a rename cannot leave the facts and the
    worker naming different caches.
    """
    return (SERVICE_WORKER_JS.replace("__CACHE_NAME__", CACHE_NAME)
            .replace("__CACHE_PREFIX__", CACHE_PREFIX))


# ---------------------------------------------------------------------------------- pairing page
def install_note(*, secure: bool) -> str:
    """The paragraph the pairing page shows about putting the live page on a home screen.

    Two honest states, the same two the rest of the pairing page keeps apart: with a certificate
    the address is https, so Android offers *Install app* and the offline shell registers; on
    plain http the shortcut still works from the manifest and the icon, and the offline copy
    waits for the certificate. No step names a device setting.
    """
    if secure:
        return (
            '<p class="note"><strong>On the home screen:</strong> open the https address above on '
            'the phone or tablet. Android Chrome offers <strong>Install app</strong> (or its '
            '\u22ee menu \u2192 <strong>Add to Home screen</strong>); iPhone and iPad Safari: '
            '<strong>Share \u2192 Add to Home Screen</strong>. The icon opens the live page in its '
            'own window, and this https listener also keeps the page shell, the icons and the '
            'manifest on the device (a service worker), so the page still opens when this PC is '
            'unreachable. The lap numbers themselves always come from this PC and are never '
            'stored on the device.</p>')
    return (
        '<p class="note"><strong>On the home screen:</strong> the manifest and the icon are served '
        'on plain http too \u2014 Android Chrome: its \u22ee menu \u2192 <strong>Add to Home '
        'screen</strong>; iPhone and iPad Safari: <strong>Share \u2192 Add to Home Screen</strong>. '
        'The offline copy (a service worker) registers only on <strong>https</strong>, so make '
        'the certificate above first to have it.</p>')
