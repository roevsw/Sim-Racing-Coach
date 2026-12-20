"""The phone pages as an installable web app: manifest, home-screen icons and the offline shell.

The second screen already serves the live page to a phone or tablet on the private network. What
this file checks is the home-screen half of that: the manifest names the app and carries the token
on its `start_url` and icons, the three PNG icons are the app's own wheel mark at the declared
sizes, the live page points at them and registers `/sw.js` only where a browser has a service
worker to register, and the worker keeps the page shell on the device without ever caching the live
numbers or opening anything to a peer outside the private network or without the token.

The worker itself is executed in `quickjs` when it is installed, with a stub `caches`/`fetch`/
`Response`: install, activate and fetch events are dispatched and the cache is read back, so the
"never the live numbers" rule is a behaviour the test runs rather than a sentence it trusts. The
pure-Python tests (the manifest, the PNG headers, the routes' token and peer rules) run everywhere.
"""

from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

import pytest

from core import live_page, phone_app, second_screen
from installer import script_check

DRIVER = "192.168.1.5"
TOKEN = "t" * second_screen.TOKEN_CHARS
NEW_ROUTES = ("/manifest.webmanifest", "/sw.js", "/icon-192.png", "/icon-512.png",
              "/apple-touch-icon.png")


def a_screen(**kwargs) -> second_screen.SecondScreen:
    """A listener that never binds: every test here calls `handle()` directly."""
    return second_screen.SecondScreen(port=0, token=TOKEN,
                                      state=kwargs.pop("state", lambda: {"recording": False}),
                                      **kwargs)


def _png_size(data: bytes) -> tuple[int, int, int, int]:
    """(width, height, bit depth, colour type) from a PNG's IHDR, with the chunks' CRCs checked."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "PNG signature"
    offset = 8
    size = None
    while offset < len(data):
        length, tag = struct.unpack(">I4s", data[offset:offset + 8])
        body = data[offset + 8:offset + 8 + length]
        crc = struct.unpack(">I", data[offset + 8 + length:offset + 12 + length])[0]
        assert crc == zlib.crc32(tag + body) & 0xFFFFFFFF, f"CRC of {tag!r}"
        if tag == b"IHDR":
            size = struct.unpack(">IIBB", body[:10])
        offset += 12 + length
    assert offset == len(data) and size is not None
    return size


def _pixel(data: bytes, x: int, y: int) -> tuple[int, int, int]:
    """One RGB pixel of a colour-type-2 PNG whose rows are unfiltered (filter byte 0)."""
    width, height, depth, colour = _png_size(data)
    assert depth == 8 and colour == 2, "8-bit RGB, no alpha"
    offset = 8
    idat = b""
    while offset < len(data):
        length, tag = struct.unpack(">I4s", data[offset:offset + 8])
        if tag == b"IDAT":
            idat += data[offset + 8:offset + 8 + length]
        offset += 12 + length
    raw = zlib.decompress(idat)
    assert len(raw) == height * (1 + width * 3)
    start = y * (1 + width * 3) + 1 + x * 3
    return tuple(raw[start:start + 3])


# ------------------------------------------------------------------------------------ the manifest
def test_the_manifest_names_the_app_and_carries_the_token_on_its_start_url():
    screen = a_screen()
    answer = screen.handle("GET", f"/manifest.webmanifest?t={TOKEN}", DRIVER)
    assert answer.status == 200
    assert answer.content_type.startswith("application/manifest+json")
    manifest = json.loads(answer.body)
    assert manifest["name"] == "Sim Coach" and manifest["short_name"] == "Sim Coach"
    assert manifest["display"] == "standalone"
    assert manifest["id"] == "/live"
    assert manifest["scope"] == "/"
    assert manifest["start_url"] == f"/live?t={TOKEN}"
    assert manifest["background_color"].startswith("#") and manifest["theme_color"].startswith("#")
    icons = manifest["icons"]
    sizes = {icon["sizes"] for icon in icons}
    assert {"192x192", "512x512"} <= sizes, "Chrome asks for both icons to install"
    assert any(icon["purpose"] == "maskable" for icon in icons)
    for icon in icons:
        assert icon["type"] == "image/png"
        assert icon["src"].startswith("/icon-") and icon["src"].endswith(f"?t={TOKEN}")
        assert icon["src"].split("?")[0] in second_screen.ROUTES
    # the manifest is a route of its own: the link in the page and the manifest agree
    assert f"/live?t={TOKEN}" in manifest["start_url"]


def test_a_new_token_is_the_same_app_with_a_new_start_url():
    """`id` stays `/live`: after **forget all devices** the new token updates the one installed app
    instead of leaving the old icon beside a second one."""
    first = phone_app.manifest("a" * 24)
    second = phone_app.manifest("b" * 24)
    assert first["id"] == second["id"] == "/live"
    assert first["start_url"] != second["start_url"]
    assert first["start_url"] == "/live?t=" + "a" * 24


def test_the_manifest_colours_are_the_apps_three_colour_modes():
    screen = a_screen()
    dark = json.loads(screen.handle("GET", f"/manifest.webmanifest?t={TOKEN}", DRIVER).body)
    assert dark["theme_color"] == "#0e0f12" and dark["background_color"] == "#0e0f12"
    white = json.loads(screen.handle("GET", f"/manifest.webmanifest?t={TOKEN}&theme=white",
                                     DRIVER).body)
    grey = json.loads(screen.handle("GET", f"/manifest.webmanifest?t={TOKEN}&theme=grey",
                                    DRIVER).body)
    assert white["theme_color"] == "#ffffff" and white["background_color"] == "#ffffff"
    assert grey["theme_color"] == "#f2f2f4" and grey["background_color"] == "#f2f2f4"
    # a name that is not one of the three is refused with a sentence, never silently defaulted
    wrong = screen.handle("GET", f"/manifest.webmanifest?t={TOKEN}&theme=purple", DRIVER)
    assert wrong.status == 400
    assert "white, grey and dark" in wrong.body.decode("utf-8")
    on_live = screen.handle("GET", f"/live?t={TOKEN}&theme=purple", DRIVER)
    assert on_live.status == 400
    assert "unknown theme" in on_live.body.decode("utf-8")


# --------------------------------------------------------------------------------------- the icons
@pytest.mark.parametrize("path", sorted(phone_app.ICON_ROUTES))
def test_each_icon_is_a_png_of_its_declared_size(path):
    size = phone_app.ICON_ROUTES[path]
    screen = a_screen()
    answer = screen.handle("GET", f"{path}?t={TOKEN}", DRIVER)
    assert answer.status == 200
    assert answer.content_type == "image/png"
    width, height, depth, colour = _png_size(answer.body)
    assert (width, height) == (size, size)
    assert depth == 8 and colour == 2, "opaque RGB: iOS puts transparency behind a home-screen icon"
    assert dict(answer.headers())["Cache-Control"] == "private, max-age=86400"
    # a second request is the same bytes (drawn once per run, then kept)
    assert screen.handle("GET", f"{path}?t={TOKEN}", DRIVER).body == answer.body
    assert phone_app.icon(size) == answer.body


def test_the_icons_are_the_apps_own_wheel_mark_and_not_a_blank_square():
    """The app's mark: dark background, white rim and hub, blue and red spokes (`core/serve.py`)."""
    png = phone_app.icon(192)
    assert _pixel(png, 2, 2) == phone_app._BG, "full-bleed dark background to the edge"
    assert _pixel(png, 96, 96) == phone_app._FG, "the hub at the centre"
    # the blue spoke goes up from the hub; the red one down-left (44-unit mark, 86 % scale)
    top = round(((10.0 - 22.0) * phone_app._ICON_SCALE + 22.0) / 44.0 * 192)
    assert _pixel(png, 96, top) == phone_app._BLUE
    red_x = round(((13.0 - 22.0) * phone_app._ICON_SCALE + 22.0) / 44.0 * 192)
    red_y = round(((27.6 - 22.0) * phone_app._ICON_SCALE + 22.0) / 44.0 * 192)
    assert _pixel(png, red_x, red_y) == phone_app._RED
    # the ring is white somewhere on the left edge of the rim
    rim_x = round(((22.0 - 17.5 * phone_app._ICON_SCALE - 22.0) + 22.0) / 44.0 * 192)
    assert _pixel(png, rim_x, 96) == phone_app._FG
    for size in (180, 512):
        assert phone_app.icon(size)[:8] == b"\x89PNG\r\n\x1a\n"


# ----------------------------------------------------------------------------------- the page head
def test_the_live_page_links_the_manifest_and_icons_with_its_token():
    page = a_screen().handle("GET", f"/live?t={TOKEN}", DRIVER).body.decode("utf-8")
    assert f'<link rel="manifest" href="/manifest.webmanifest?t={TOKEN}">' in page
    assert f'<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png?t={TOKEN}">' in page
    assert f'<link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png?t={TOKEN}">' in page
    assert '<meta name="theme-color" content="#0e0f12">' in page
    assert '<meta name="color-scheme" content="dark">' in page
    assert '<meta name="mobile-web-app-capable" content="yes">' in page
    assert '<meta name="apple-mobile-web-app-capable" content="yes">' in page
    assert '<meta name="apple-mobile-web-app-title" content="Sim Coach">' in page
    # every address the head names answers on this listener with this token
    screen = a_screen()
    for href in ("/manifest.webmanifest?t=" + TOKEN,
                 "/apple-touch-icon.png?t=" + TOKEN, "/icon-192.png?t=" + TOKEN):
        assert screen.handle("GET", href, DRIVER).status == 200, href


def test_the_theme_color_and_manifest_link_follow_the_three_colour_modes():
    screen = a_screen()
    white = screen.handle("GET", f"/live?t={TOKEN}&theme=white", DRIVER).body.decode("utf-8")
    assert '<meta name="theme-color" content="#ffffff">' in white
    assert '<meta name="color-scheme" content="light">' in white
    assert f'/manifest.webmanifest?t={TOKEN}&amp;theme=white' in white
    assert "apple-mobile-web-app-status-bar-style" not in white
    grey = screen.handle("GET", f"/live?t={TOKEN}&theme=grey", DRIVER).body.decode("utf-8")
    assert '<meta name="theme-color" content="#f2f2f4">' in grey
    assert f'/manifest.webmanifest?t={TOKEN}&amp;theme=grey' in grey


def test_the_live_page_keeps_one_script_block_and_registers_the_worker_from_the_token_in_its_address():
    """The page's script gate: one block, and on a browser with `navigator.serviceWorker` it
    registers `/sw.js` with the token the page was opened with; on one without it (plain http, the
    stub without a `navigator`) the block still runs and nothing is claimed."""
    page = live_page.render(token=TOKEN)
    blocks, problems = script_check.split_scripts(page, "live")
    assert problems == [] and len(blocks) == 1
    assert script_check.check_page(page, "live") == []

    quickjs = pytest.importorskip("quickjs")
    from test_live_page import _boxes, _node_stub

    context = quickjs.Context()
    context.eval(_node_stub())
    context.eval(f"location.search = '?t={TOKEN}';")
    context.eval("var registered = [];"
                 "var navigator = {userAgent: '', maxTouchPoints: 0,"
                 " serviceWorker: {register: function (url) { registered.push(url);"
                 "   return {catch: function () {}}; }}};")
    _boxes(page, context)
    context.eval(blocks[0])
    assert context.eval("registered.join(',')") == f"/sw.js?t={TOKEN}"

    # no service worker in this browser: the block still evaluates (the registration is guarded)
    plain = quickjs.Context()
    plain.eval(_node_stub())
    _boxes(page, plain)
    plain.eval(blocks[0])
    assert plain.eval("typeof navigator === 'undefined'") is True


# ------------------------------------------------------------------------------ the service worker
def test_the_service_worker_is_served_as_javascript_behind_the_token():
    answer = a_screen().handle("GET", f"/sw.js?t={TOKEN}", DRIVER)
    assert answer.status == 200
    assert answer.content_type.startswith("text/javascript")
    body = answer.body.decode("utf-8")
    for path in phone_app.SHELL_PATHS:
        assert f"'{path}'" in body, path
    assert "'/api/'" in body and "indexOf('/api/') === 0" in body
    assert phone_app.CACHE_NAME in body and phone_app.CACHE_PREFIX in body
    assert "Sim Coach is not reachable" in body


def test_the_install_files_name_no_external_address():
    """Nothing the phone fetches for the home screen leaves this PC: relative paths only."""
    screen = a_screen()
    manifest = screen.handle("GET", f"/manifest.webmanifest?t={TOKEN}", DRIVER).body.decode("utf-8")
    worker = screen.handle("GET", f"/sw.js?t={TOKEN}", DRIVER).body.decode("utf-8")
    page = screen.handle("GET", f"/live?t={TOKEN}", DRIVER).body.decode("utf-8")
    head = page.split("</head>", 1)[0]
    for text, name in ((manifest, "manifest"), (worker, "service worker"),
                       (head, "live page head")):
        for scheme in ("http://", "https://"):
            assert scheme not in text, (name, scheme)
    for text, name in ((manifest, "manifest"), (head, "live page head")):
        assert "//" not in text, name
    for icon in phone_app.manifest(TOKEN)["icons"]:
        assert icon["src"].startswith("/icon-")
    assert phone_app.manifest(TOKEN)["start_url"].startswith("/live?t=")


def test_every_install_route_is_a_read_behind_the_token_and_a_private_peer():
    screen = a_screen()
    for path in NEW_ROUTES:
        assert path in second_screen.ROUTES, path
        assert screen.handle("GET", path, DRIVER).status == 401, path
        assert screen.handle("GET", f"{path}?t=wrong", DRIVER).status == 401, path
        assert screen.handle("GET", f"{path}?t={TOKEN}", "8.8.8.8").status == 403, path
        posted = screen.handle("POST", f"{path}?t={TOKEN}", DRIVER)
        assert posted.status == 405 and "read-only" in posted.body.decode("utf-8"), path
        head = screen.handle("HEAD", f"{path}?t={TOKEN}", DRIVER)
        assert head.status == 200 and head.body, path
        headers = dict(head.headers())
        assert headers["Content-Length"] == str(len(head.body)), path


def test_a_404_names_the_install_routes():
    body = a_screen().handle("GET", f"/nope?t={TOKEN}", DRIVER).body.decode("utf-8")
    assert "manifest" in body and "/sw.js" in body and "icons" in body


def _sw_js_stub() -> str:
    """A service-worker globe small enough to run in quickjs: `self`, `URL`, `caches`, `fetch`,
    `Response`, and event objects whose promises a test can settle."""
    return r"""
var listeners = {};
var store = {};            // cache name -> {url: response}
var fetched = [];          // every network fetch, in order
var online = true;
var claimed = 0;
var skipped = 0;
var self = {
  location: {href: 'https://192.168.1.50:8787/sw.js?t=' + 'a'.repeat(24),
             origin: 'https://192.168.1.50:8787'},
  addEventListener: function (name, fn) { listeners[name] = fn; },
  skipWaiting: function () { skipped += 1; return Promise.resolve(); },
  clients: {claim: function () { claimed += 1; return Promise.resolve(); }}
};
function URLSearchParams(text) {
  this.values = {};
  var cleaned = String(text || '').replace('?', '');
  for (const pair of cleaned.split('&')) {
    const cut = pair.split('=');
    if (cut[0]) this.values[cut[0]] = decodeURIComponent(cut[1] || '');
  }
}
URLSearchParams.prototype.get = function (name) {
  return Object.prototype.hasOwnProperty.call(this.values, name) ? this.values[name] : null;
};
function URL(text) {
  var s = String(text);
  var m = /^(https?:\/\/[^\/?#]+)(\/[^?#]*)?(\?[^#]*)?/.exec(s);
  this.href = s;
  this.origin = m ? m[1] : '';
  this.pathname = (m && m[2]) || '/';
  this.searchParams = new URLSearchParams((m && m[3]) || '');
}
function Response(body, init) {
  this.body = body == null ? '' : String(body);
  this.status = (init && init.status) || 200;
  this.statusText = (init && init.statusText) || '';
  this.headers = (init && init.headers) || {};
  this.ok = this.status >= 200 && this.status < 300;
}
Response.prototype.clone = function () {
  return new Response(this.body, {status: this.status, statusText: this.statusText});
};
function absolute(url) {
  var text = String(url);
  return text.indexOf('http') === 0 ? text : self.location.origin + text;
}
function cacheKey(request) {
  if (request == null) return '';
  return absolute(typeof request === 'string' ? request : request.url);
}
function cacheApi(name) {
  if (!store[name]) store[name] = {};
  var items = store[name];
  return {
    addAll: function (urls) {
      return Promise.all(urls.map(function (url) {
        return fetch(url).then(function (response) {
          if (!response.ok) throw new Error('bad response ' + response.status + ' for ' + url);
          items[cacheKey(url)] = response.clone();
        });
      }));
    },
    put: function (request, response) {
      items[cacheKey(request)] = response;
      return Promise.resolve();
    },
    match: function (request) {
      return Promise.resolve(items[cacheKey(request)] || undefined);
    },
    keys: function () {
      return Promise.resolve(Object.keys(items).map(function (url) { return {url: url}; }));
    },
    delete: function (request) {
      delete items[cacheKey(request)];
      return Promise.resolve(true);
    }
  };
}
var caches = {
  open: function (name) { return Promise.resolve(cacheApi(name)); },
  keys: function () { return Promise.resolve(Object.keys(store)); },
  delete: function (name) { delete store[name]; return Promise.resolve(true); },
  match: function (request) {
    var url = cacheKey(request);
    var names = Object.keys(store);
    for (var i = 0; i < names.length; i++) {
      if (store[names[i]][url]) return Promise.resolve(store[names[i]][url]);
    }
    return Promise.resolve(undefined);
  }
};
function fetch(request) {
  var url = cacheKey(request);
  fetched.push(url);
  if (!online) return Promise.reject(new Error('offline'));
  return Promise.resolve(new Response('network ' + url, {status: 200}));
}
var settled = null;
var settledError = null;
function settle(promise) {
  settled = null;
  settledError = null;
  if (!promise) return;
  promise.then(function (value) { settled = value; },
               function (error) { settledError = String(error); });
}
function dispatchInstall() {
  var ev = {waits: []};
  ev.waitUntil = function (p) { ev.waits.push(p); };
  listeners.install(ev);
  return ev;
}
function dispatchActivate() {
  var ev = {waits: []};
  ev.waitUntil = function (p) { ev.waits.push(p); };
  listeners.activate(ev);
  return ev;
}
var lastEvent = null;
function dispatchFetch(url, method, mode) {
  var ev = {request: {url: absolute(url), method: method || 'GET', mode: mode || 'navigate'},
            responded: null,
            respondWith: function (p) { this.responded = p; }};
  listeners.fetch(ev);
  lastEvent = ev;
  return ev;
}
"""


def _drain(context) -> None:
    """Run quickjs's pending promise jobs (the Python package does not drain them by itself)."""
    for _ in range(1000):
        if not context.execute_pending_job():
            break


def _sw_context(token: str = "a" * 24):
    """A quickjs context with the stub above and the shipped worker loaded for `token`."""
    quickjs = pytest.importorskip("quickjs")
    context = quickjs.Context()
    context.eval(_sw_js_stub())
    context.eval(f"self.location.href = 'https://192.168.1.50:8787/sw.js?t={token}';")
    context.eval(phone_app.service_worker())
    return context


def _cache_snapshot(context) -> dict[str, list[str]]:
    return json.loads(context.eval(
        "JSON.stringify(Object.keys(store).reduce(function (acc, name) {"
        " acc[name] = Object.keys(store[name]).sort(); return acc; }, {}))"))


def _settled_response(context) -> dict | None:
    """The response `settle()` saw: status and body, or None when the worker did not answer."""
    text = context.eval("settled ? JSON.stringify({status: settled.status,"
                        " body: settled.body, ok: settled.ok}) : 'null'")
    return json.loads(text)


def test_the_worker_precaches_the_shell_under_the_token_and_nothing_else():
    context = _sw_context()
    context.eval("settle(dispatchInstall().waits[0])")
    _drain(context)
    assert context.eval("settledError") is None
    assert context.eval("skipped") == 1
    caches = _cache_snapshot(context)
    assert list(caches) == ["simcoach-phone-v1"]
    base = "https://192.168.1.50:8787"
    expected = [f"{base}{path}?t={'a' * 24}" for path in phone_app.SHELL_PATHS]
    assert caches["simcoach-phone-v1"] == sorted(expected)
    assert not any("/api/" in url for url in caches["simcoach-phone-v1"])


def test_an_install_that_cannot_fetch_its_shell_fails_instead_of_claiming_offline():
    context = _sw_context()
    context.eval("online = false;")
    context.eval("settle(dispatchInstall().waits[0])")
    _drain(context)
    assert context.eval("settledError") is not None, "a failed precache must fail the install"
    assert context.eval("skipped") == 0, "and it must not take over as the active worker"
    assert _cache_snapshot(context) == {"simcoach-phone-v1": []}


def test_the_worker_never_caches_or_answers_the_live_numbers_or_other_pages():
    context = _sw_context()
    for url in (f"/api/live/state?t={'a' * 24}&hold=", f"/api/second-screen?t={'a' * 24}",
                f"/pair?t={'a' * 24}", f"/setup.crt?t={'a' * 24}", "/other"):
        context.eval(f"dispatchFetch({json.dumps(url)}, 'GET', 'no-cors')")
        assert context.eval("lastEvent.responded === null") is True, url
    # a POST is not the worker's to answer either
    context.eval(f"dispatchFetch('/live?t={'a' * 24}', 'POST', 'navigate')")
    assert context.eval("lastEvent.responded === null") is True


def test_the_worker_serves_the_page_shell_from_the_cache_when_the_pc_is_unreachable():
    token = "a" * 24
    context = _sw_context(token)
    context.eval("settle(dispatchInstall().waits[0])")
    _drain(context)
    context.eval("fetched.length = 0; online = true;")
    # online: the PC's answer wins and refreshes the cached copy
    context.eval(f"settle(dispatchFetch('/live?t={token}', 'GET', 'navigate').responded)")
    _drain(context)
    online = _settled_response(context)
    assert online["status"] == 200 and "network https://" in online["body"] and "/live?t=" in online["body"]
    context.eval("fetched.length = 0; online = false;")
    context.eval(f"settle(dispatchFetch('/live?t={token}', 'GET', 'navigate').responded)")
    _drain(context)
    offline = _settled_response(context)
    assert offline["status"] == 200 and "/live?t=" in offline["body"], \
        "the cached page shell opens with the PC off"
    assert context.eval("fetched.length") == 1, "the network was tried once, failed, and the cache answered"
    # an address that was never cached is a 503 that says so, not a blank page
    context.eval(f"settle(dispatchFetch('/live?t={'b' * 24}', 'GET', 'navigate').responded)")
    _drain(context)
    missing = _settled_response(context)
    assert missing["status"] == 503
    assert "Sim Coach is not reachable" in missing["body"]


def test_the_worker_serves_icons_and_the_wake_clip_cache_first():
    token = "a" * 24
    context = _sw_context(token)
    context.eval("settle(dispatchInstall().waits[0])")
    _drain(context)
    context.eval("fetched.length = 0;")
    for path in ("/icon-192.png", "/icon-512.png", "/apple-touch-icon.png", "/wake.mp4",
                 "/manifest.webmanifest"):
        context.eval(f"settle(dispatchFetch('{path}?t={token}', 'GET', 'no-cors').responded)")
        _drain(context)
        answer = _settled_response(context)
        assert answer["status"] == 200 and path in answer["body"], path
    assert context.eval("fetched.length") == 0
    # the same request as the page makes for the wake clip, with the token in the address
    assert any(url.endswith(f"/wake.mp4?t={token}")
               for url in _cache_snapshot(context)["simcoach-phone-v1"])


def test_activating_a_new_token_removes_the_old_token_s_cache_entries_and_old_caches():
    old = "a" * 24
    new = "b" * 24
    context = _sw_context(new)
    base = "https://192.168.1.50:8787"
    context.eval(f"store['simcoach-phone-v0'] = {{}};"
                 f"store['simcoach-phone-v0']['{base}/live?t={old}'] = new Response('old');")
    context.eval(f"store['simcoach-phone-v1'] = {{}};"
                 f"store['simcoach-phone-v1']['{base}/live?t={old}'] = new Response('old token');"
                 f"store['simcoach-phone-v1']['{base}/icon-192.png?t={old}'] = new Response('old token');")
    context.eval(f"store['something-else'] = {{}};"
                 f"store['something-else']['{base}/keep'] = new Response('other');")
    context.eval("settle(dispatchActivate().waits[0])")
    _drain(context)
    assert context.eval("settledError") is None
    assert context.eval("claimed") == 1
    caches = _cache_snapshot(context)
    assert "simcoach-phone-v0" not in caches, "an older cache of this app goes"
    assert "something-else" in caches, "and nothing else the browser keeps is touched"
    assert caches["simcoach-phone-v1"] == [], "the old token's cached pages go with it"


# ---------------------------------------------------------------------------------- pairing page
def _certificate(directory: Path) -> tuple[Path, Path] | None:
    answer = second_screen.make_certificate(["127.0.0.1"], days=1, directory=directory)
    if not answer["ok"]:
        return None
    return Path(answer["certificate"]), Path(answer["key"])


def test_the_pairing_page_offers_the_home_screen_install_and_says_what_https_adds(tmp_path):
    plain = a_screen()
    for peer in ("127.0.0.1", DRIVER):
        page = plain.handle("GET", f"/pair?t={TOKEN}", peer).body.decode("utf-8")
        assert "Add to Home screen" in page and "Add to Home Screen" in page
        assert "service worker" in page and "https" in page
        assert "Install app" not in page, "Install app needs the https address"
        assert "Auto-Lock" not in page and "Screen timeout" not in page
        assert f'<link rel="manifest" href="/manifest.webmanifest?t={TOKEN}">' in page

    pair = _certificate(tmp_path)
    if pair is None:
        pytest.skip("openssl is not installed here: the https pairing page cannot be measured")
    secure = second_screen.SecondScreen(port=0, token=TOKEN, state=lambda: {"recording": False},
                                        certificate=pair)
    page = secure.handle("GET", f"/pair?t={TOKEN}", DRIVER).body.decode("utf-8")
    assert "Install app" in page and "Add to Home Screen" in page
    assert "service worker" in page and "never stored on the device" in page
    assert "Auto-Lock" not in page and "Screen timeout" not in page
