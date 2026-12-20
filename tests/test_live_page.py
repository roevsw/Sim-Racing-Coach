"""v0.3.30 item 7 — the small-screen live page: one column, big type, no hover, per-element choice.

The driver's list (2026-12-07): *"current lap, last, best, delta to the ideal, the sector being driven,
a big recording light"*, and their standing rule for displays: **"offer many elements and let them hide
what they do not want"**. So this file checks both halves of that — that each of the six is drawn, and
that each of the ten offered elements can be hidden on its own and is remembered.

What makes a page *for a tablet* is not its size but what it does not have, and those are the checks
that fail when someone adds a nice-to-have later: no `:hover` rule (a touch screen reports a tap as a
hover, and a value that only appears under the pointer cannot be read while driving), no
`confirm`/`alert`/`prompt` (the driver's browser pane refuses them silently — FIX-LIST L10), one
request per poll and never the heavy tabs.

The behaviour is executed in `quickjs` where it is installed (`tests/test_g21_waiting.py` keeps the
same gate for the app's own pages), with a stub DOM and the page's own `paint()` fed a state: the sign
convention of the delta is the one thing a page and its server can disagree about while both look
right.
"""

from __future__ import annotations

import json
import re

import pytest

from core import live_page
from installer import script_check

#: The six the driver named on 2026-12-07, on from the first load.
DRIVERS_LIST = ("light", "lap", "delta", "sector", "last", "best")


def _node_stub() -> str:
    """A DOM small enough to read and big enough for this page: elements by id, the ten checkboxes,
    `localStorage`, `location.search` and a `fetch` that never reaches the network."""
    boxes = ", ".join(f'"{key}"' for key in live_page.element_keys())
    return f"""
var nodes = {{}};
function node(id) {{
  if (!nodes[id]) nodes[id] = {{id: id, textContent: '', className: '', hidden: false,
                              checked: false, attributes: {{}}, listeners: {{}},
                              getAttribute: function (name) {{ return this.attributes[name]; }},
                              addEventListener: function (name, fn) {{ this.listeners[name] = fn; }}}};
  return nodes[id];
}}
var boxes = [{boxes}].map(function (key) {{
  var box = node('box-' + key);
  box.element = key;
  return box;
}});
var document = {{
  getElementById: function (id) {{ return node(id); }},
  querySelector: function (selector) {{
    var match = selector.match(/data-el="([a-z]+)"/);
    return match ? node('box-' + match[1]) : null;
  }},
  querySelectorAll: function (selector) {{ return boxes; }},
  addEventListener: function (name, fn) {{ node('doc').listeners[name] = fn; }}
}};
var localStorage = {{store: {{}}, getItem: function (key) {{ return this.store[key] || null; }},
                     setItem: function (key, value) {{ this.store[key] = String(value); }}}};
var location = {{search: '?t=abc'}};
var requested = [];
var timer = null;
function fetch(url) {{ requested.push(url); return {{then: function (fn) {{ return this; }}}}; }}
function setTimeout(fn, ms) {{ timer = [fn, ms]; return 1; }}
function URLSearchParams(text) {{
  this.values = {{}};
  var cleaned = String(text || '').replace('?', '');
  for (const pair of cleaned.split('&')) {{
    const cut = pair.split('=');
    if (cut[0]) this.values[cut[0]] = decodeURIComponent(cut[1] || '');
  }}
}}
URLSearchParams.prototype.get = function (name) {{
  return Object.prototype.hasOwnProperty.call(this.values, name) ? this.values[name] : null;
}};
"""


def _quickjs():
    return pytest.importorskip("quickjs")


def text(context, node_id: str):
    """A node's `textContent` after the page drew it (quickjs's `Context.get` reads globals only)."""
    return context.eval(f"node({json.dumps(node_id)}).textContent")


def prop(context, node_id: str, name: str):
    return context.eval(f"node({json.dumps(node_id)}).{name}")


def _boxes(page: str, context) -> None:
    """What the server rendered, on the stub: a checkbox is checked unless the page says otherwise."""
    for key in live_page.element_keys():
        found = re.search(rf'<input type="checkbox" data-el="{key}"( checked)?>', page)
        assert found is not None, key
        context.eval(f"node('box-{key}').checked = "
                     f"{'true' if found.group(1) else 'false'};")


def _run(page: str):
    """Evaluate the page's script against the stub and return the context, so a test can call
    `paint()` and read the nodes back."""
    quickjs = _quickjs()
    context = quickjs.Context()
    blocks, problems = script_check.split_scripts(page, "live")
    assert problems == []
    assert len(blocks) == 1
    context.eval(_node_stub())
    _boxes(page, context)
    context.eval(blocks[0])
    return context


# ---------------------------------------------------------------------------------------- the page
def test_every_element_the_driver_named_is_on_the_page_and_switched_on():
    page = live_page.render()
    for key in live_page.element_keys():
        assert f'data-el="{key}"' in page
        assert f'id="el-{key}"' in page
    for key in DRIVERS_LIST:
        assert key in live_page.DEFAULT_SHOWN
        assert f'<input type="checkbox" data-el="{key}" checked>' in page, key


def test_the_elements_the_driver_did_not_name_are_offered_and_off():
    offered = set(live_page.element_keys()) - set(DRIVERS_LIST)
    # v0.3.31 adds `screen` — whether anything is holding the screen awake. It is not one of the six the
    # driver named, but it ships **on**, because the rig's tablet and phone slept mid-drive: a display
    # that quietly stopped holding the screen would otherwise look exactly like one that is holding it.
    # v0.4.7 adds `target` (the driver's target lap time) and `targetgap` (the gap to it): the target
    # is set on the app's own page and this is the screen the driver looks at for it, so both ship
    # on. With no target they say so in one sentence, and the checkbox hides them like any other box.
    assert {"ideal", "speed", "where", "state", "screen", "target", "targetgap"} == offered
    assert {"screen", "target", "targetgap"} <= set(live_page.DEFAULT_SHOWN)
    page = live_page.render()
    for key in ("screen", "target", "targetgap"):
        assert f'<input type="checkbox" data-el="{key}" checked>' in page, key
    for key in offered - {"screen", "target", "targetgap"}:
        assert f'<input type="checkbox" data-el="{key}">' in page, key


def test_the_page_has_no_hover_rule_and_no_native_dialog():
    page = live_page.render()
    assert ":hover" not in page
    for word in ("alert(", "confirm(", "prompt("):
        assert word not in page


def test_the_scripts_of_the_page_pass_the_shipped_script_gate():
    """The gate the rig runs without a browser (`installer/script_check.py`): a string that runs past
    its line, an unbalanced brace, a swallowed comment — the three faults that reached the driver."""
    page = live_page.render()
    assert script_check.check_page(page, "live") == []


def test_the_scripts_parse_in_a_javascript_engine_when_one_is_installed():
    pytest.importorskip("quickjs")           # the gate above is the one every machine runs
    page = live_page.render()
    blocks, _problems = script_check.split_scripts(page, "live")
    import quickjs

    context = quickjs.Context()
    context.eval(_node_stub())
    for block in blocks:
        context.eval(block)


def test_the_page_is_one_column_big_type_and_polls_only_the_live_state():
    page = live_page.render()
    assert "flex-direction: column" in page
    assert "clamp(" in page                      # the type scales, it is not a fixed 15px
    assert page.count("/api/live/state") == 1
    assert "setInterval" not in page             # one timer chain, no second clock
    assert "setTimeout(poll, POLL_MS)" in page
    assert "cache: 'no-store'" in page
    body = page.split("<body>", 1)[1]
    # 11 918 B with "Keep the screen on" (v0.3.31), 12.7 kB in v0.3.32, **15.2 kB in v0.3.33**, 15 907 B
    # in v0.3.34. The 2.4 kB of v0.3.33 is the screen-hold fix (the rig's B6b): the first-touch unlock,
    # the unmute that makes a platform count the clip, the re-play on `pause`/`ended`/`stalled`, and the
    # watchdog that rides the poll's own tick. The clip itself is **not** in the page — it is the
    # listener's `/wake.mp4`, one request — so this is script, not media. A phone downloads it once on a
    # LAN, and the honest answer to the driver's complaint ("the screen goes dark as always") is worth
    # 2 kB of script. **17 196 B in v0.3.35**: the two lines that say what holds the screen, the
    # `appleTouch` rule (a clip is not a hold on an iPad) and the re-request on release and on the tick —
    # measured, and the cap moved with it rather than the comments being cut to fit a number.
    # 19 104 B with `target` and `targetgap` (v0.4.7): two boxes, the script that draws them and the
    # comment that says what they mean — measured, and the cap moved with the page as before.
    assert len(body) < 20000, "a phone must not download a desktop page"


def test_a_pinned_address_wins_and_a_plain_one_leaves_the_choice_to_the_browser():
    assert live_page.hidden_from("speed,where") == ("speed", "where")
    assert live_page.hidden_from("speed,nonsense") == ("speed",)
    assert live_page.hidden_from(None) == ()
    assert live_page.hidden_from("") == ()
    pinned = live_page.render(hide=("speed", "where"))
    assert "const PINNED = true;" in pinned
    assert '<input type="checkbox" data-el="speed">' in pinned
    plain = live_page.render()
    assert "const PINNED = false;" in plain


# ------------------------------------------------------------------------------------ the behaviour
def test_the_delta_is_drawn_ahead_green_and_behind_red():
    context = _run(live_page.render())
    context.eval("paint({delta_s: 1.234, delta_note: '', recording: true, connected: true});")
    assert text(context, "v-delta") == "+1.234"
    assert "behind" in prop(context, "v-delta", "className")
    assert text(context, "n-delta") == ""
    context.eval("paint({delta_s: -0.5, recording: true});")
    assert text(context, "v-delta") == "-0.500"
    assert "ahead" in prop(context, "v-delta", "className")
    context.eval("paint({delta_s: null, delta_note: 'the first lap of a drive can be an out lap'});")
    assert text(context, "v-delta") == "—"
    assert "out lap" in text(context, "n-delta")


def test_the_lap_the_sector_and_the_light_are_drawn_from_the_payload():
    context = _run(live_page.render())
    context.eval("""paint({recording: true, connected: true, lap: {n: 4, time_s: 92.5,
                    dist_m: 7340.0, sector: 37, sectors: 127, from_m: 7200.0, to_m: 7400.0},
                    last: {n: 3, time_s: 121.25}, best: {n: 2, time_s: 118.5},
                    ideal: {time_s: 112.0, sectors: 127, note: ''},
                    live: {speed_kmh: 214.4}, game: 'AMS2', track: 'Nordschleife'});""")
    assert text(context, "v-light") == "recording"
    assert "on" in prop(context, "lamp", "className")
    assert text(context, "v-lap") == "lap 4 · 1:32.500"
    assert text(context, "v-sector") == "sector 37 of 127"
    assert text(context, "v-last") == "2:01.250"
    assert text(context, "v-best") == "1:58.500"
    assert text(context, "v-ideal") == "1:52.000"
    assert text(context, "v-speed") == "214 km/h"
    assert text(context, "v-where") == "AMS2 · Nordschleife"


def test_a_hide_choice_is_applied_and_remembered_and_a_reload_reads_it_back():
    context = _run(live_page.render())
    # the driver untick "last lap"
    context.eval("document.querySelector('.choices input[data-el=\"last\"]').checked = false;")
    context.eval("document.querySelector('.choices input[data-el=\"last\"]')"
                 ".listeners['change']();")
    assert prop(context, "el-last", "hidden") is True
    assert prop(context, "el-best", "hidden") is False
    saved = json.loads(context.eval("localStorage.getItem('simcoach.live.hidden')"))
    assert saved == ["last"]

    # a reload: the page's own storage is read before the first paint, so the element comes back hidden
    second = _quickjs().Context()
    second.eval(_node_stub())
    second.eval(f"localStorage.store['{live_page.STORAGE_KEY}'] = {json.dumps(json.dumps(saved))};")
    reloaded = live_page.render()
    blocks, _ = script_check.split_scripts(reloaded, "live")
    _boxes(reloaded, second)
    second.eval(blocks[0])
    assert prop(second, "el-last", "hidden") is True
    assert prop(second, "box-last", "checked") is False
    assert prop(second, "el-best", "hidden") is False


def test_a_pinned_window_does_not_write_the_choice_back():
    context = _run(live_page.render(hide=("speed",)))
    assert prop(context, "el-speed", "hidden") is True
    assert prop(context, "el-last", "hidden") is False
    context.eval("document.querySelector('.choices input[data-el=\"last\"]').checked = false;")
    context.eval("document.querySelector('.choices input[data-el=\"last\"]')"
                 ".listeners['change']();")
    assert prop(context, "el-last", "hidden") is True
    assert context.eval("localStorage.getItem('simcoach.live.hidden')") is None


def test_the_page_asks_for_the_live_state_with_the_token_from_its_own_address():
    """The poll carries the token from its own address — and, since v0.3.34, **what is holding the
    screen** (`&hold=`). Three states, and the page keeps them apart because the listener does:

    * `""` — the page is up and nothing holds the screen (the first poll below: the keep-awake block
      runs after the page's own `poll()`, so at that moment nothing has asked for a hold);
    * `wake lock` — a sentinel is held: the one hold a page can prove;
    * `clip` — the wake clip is **playing unmuted**, the state a platform counts.

    It rides the request the page already makes; no second request per poll.
    """
    context = _run(live_page.render())
    # the page's own first poll, made while the script above was still being evaluated
    assert context.eval("requested[0]") == "/api/live/state?t=abc&hold="
    _hold(context)
    _sentinel(context)
    context.eval("var navigator = {wakeLock: {request: function () { return {then: function (ok) "
                 "{ if (ok) ok(sentinel); return this; }}; }}};")
    context.eval("keepStart();")
    context.eval("poll();")
    assert context.eval("requested[requested.length - 1]") == "/api/live/state?t=abc&hold=wake%20lock"
    # the clip, unmuted and playing, is the other state the listener is told about: the lock is let go
    # and the one touch unmutes the clip, which is the state a platform counts
    context.eval("keepRelease(); keepUnlock();")
    assert context.eval("holdState()") == "clip"
    context.eval("poll();")
    assert context.eval("requested[requested.length - 1]") == "/api/live/state?t=abc&hold=clip"
    # and the request the page makes is still the only one it makes: one poll, one fetch (three here:
    # the page's own first poll, then the two this test asked for)
    assert context.eval("requested.length") == 3


def test_a_tap_that_does_not_start_playback_keeps_the_line():
    """The rig's finding, 2026-12-08, in its own words: *"the page hides the warning after one tap
    whether or not playback started"*. v0.3.33's `keepDraw` wrote nothing whenever `tapped` was true, so
    a device that refused the clip looked exactly like one that was holding the screen — the same
    complaint as v0.3.31's "kept on", with the sign flipped.

    A tap is a gesture. A hold is media playing with its audio on, or a wake-lock sentinel. So a browser
    that refuses `play()` after the touch must leave the line up, and the line must say what is missing
    (this page is `http` in the stub, so it says which address to open) — never nothing."""
    context = _run(live_page.render())
    context.eval("var wakeNode = node('wake');"
                 "wakeNode.paused = true;"
                 "wakeNode.play = function () { return {then: function (ok, no) "
                 "{ if (no) no(new Error('not allowed')); return this; }}; };"
                 "wakeNode.pause = function () { wakeNode.paused = true; };")
    context.eval("keepUnlock();")
    assert text(context, "v-screen") == live_page.HTTPS_LINE
    assert prop(context, "el-screen", "hidden") is False, "a tap alone never hides the line"
    assert context.eval("holdState()") == "", "and it claims no hold"
    # a second tap must not turn that into silence either
    context.eval("keepUnlock();")
    assert text(context, "v-screen") == live_page.HTTPS_LINE


def test_a_refused_wake_lock_on_a_secure_page_says_so_instead_of_nothing():
    """The other true line: an `https` page *is* a secure context, so a refusal there is the browser's
    own decision — and the page says that, rather than a sentence about the certificate it already has."""
    context = _run(live_page.render())
    context.eval("SECURE = true;")                       # what `isSecureContext` says on an https page
    context.eval("var wakeNode = node('wake');"
                 "wakeNode.paused = true;"
                 "wakeNode.play = function () { return {then: function (ok, no) "
                 "{ if (no) no(new Error('not allowed')); return this; }}; };")
    context.eval("var navigator = {wakeLock: {request: function () { "
                 "return {then: function (ok, no) { if (no) no(new Error('refused')); return this; }}; "
                 "}}};")
    context.eval("keepStart(); keepUnlock();")
    assert text(context, "v-screen") == live_page.REFUSED_LINE
    assert prop(context, "el-screen", "hidden") is False


# ------------------------------------------------------------- "Keep the screen on" (v0.3.31 item 2b)
def test_the_live_page_offers_keep_the_screen_on_and_ships_it_on():
    """The rig's tablet and phone slept after a few minutes mid-drive: *"the app is being seen as a
    normal webpage"*. The hold is an **option on by default**, in "What to show" with the elements, so
    it is found and switched where the driver already switches everything else."""
    page = live_page.render()
    assert '<input type="checkbox" id="keepawake" checked>' in page
    assert "Keep the screen on" in page
    assert live_page.KEEP_KEY == "simcoach.live.keep"
    # the clip is a real <video>, and never one the platform is allowed to treat as hidden: a
    # `display: none` or `visibility: hidden` video holds no screen (the NoSleep technique)
    video = re.search(r"<video[^>]*>", page)
    assert video is not None
    for attribute in ("muted", "loop", "playsinline", "preload="):
        assert attribute in video.group(0), attribute
    body = page.split("<body>", 1)[1]
    assert "display: none" not in body and "visibility: hidden" not in body
    assert 'aria-hidden="true"' in video.group(0), "a decorative element is not read out"


def test_the_wake_clip_is_a_small_real_mp4_with_its_index_first():
    """`/wake.mp4` is the one thing the NoSleep hold needs and the page cannot invent: 1 619 bytes of
    H.264 baseline, ten 16x16 frames at 1 frame/s, no audio. Its boxes are checked here — `ftyp` first
    (a file a browser recognises) and `moov` before `mdat` (the faststart layout that lets a tablet start
    playing before it has the whole clip) — and, where `ffmpeg` is installed, it is decoded."""
    import shutil
    import subprocess

    data = live_page.wake_video()
    assert data == live_page.base64.b64decode(live_page.WAKE_VIDEO_MP4_B64)
    assert live_page.WAKE_VIDEO_TYPE == "video/mp4"
    assert 200 < len(data) < 4096, len(data)
    assert data[4:8] == b"ftyp"
    assert 0 < data.find(b"moov") < data.find(b"mdat")
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:                      # the rig has no ffmpeg; the boxes above are the gate
        pytest.skip("ffmpeg is not installed: the MP4 is checked by its boxes only")
    done = subprocess.run([ffmpeg, "-v", "error", "-i", "pipe:0", "-f", "null", "-"],
                          input=data, capture_output=True, timeout=60)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")


def _device(page: str, script: str, agent: str, points: int):
    """The page's script in a stub whose `navigator` names a device — what `appleTouch()` reads."""
    context = _quickjs().Context()
    context.eval(_node_stub())
    context.eval(f"var navigator = {{userAgent: {json.dumps(agent)}, "
                 f"maxTouchPoints: {int(points)}}};")
    _boxes(page, context)
    context.eval(script)
    return context


def _hold(context, **play) -> None:
    """Give the stub's video a `play()` (and a `pause()`), the way a browser that says yes behaves."""
    context.eval("var wakeNode = node('wake');"
                 "wakeNode.paused = false;"
                 "wakeNode.play = function () { wakeNode.paused = false; return {then: function (ok) "
                 "{ if (ok) ok(); return this; }}; };"
                 "wakeNode.pause = function () { wakeNode.paused = true; };")


def _sentinel(context, name: str = "sentinel"):
    """A stub `WakeLockSentinel`: the page only ever uses `release()` and `addEventListener('release')`."""
    context.eval(
        f"var {name} = {{released: false, listeners: {{}},"
        f" release: function () {{ this.released = true; return {{catch: function () {{}}}}; }},"
        f" addEventListener: function (kind, fn) {{ this.listeners[kind] = fn; }}}};")


def test_a_muted_clip_is_not_evidence_and_the_one_touch_makes_the_page_quiet():
    """The rig's finding, 2026-12-08, and what v0.3.33 does about it.

    `video.play()` resolved while the driver's Android phone and iPad went dark, and the page said
    "kept on". A **muted** clip that plays is still not evidence — and it is also, on both platforms, not
    playback: the clip had no audio track, and a platform counts media, not an element (`TAP_LINE`'s note
    in `core/live_page.py` has NoSleep.js's own source as the evidence). So the page starts muted (the
    only state a browser autoplays), asks for **one touch**, and goes quiet once it has it — the clip
    plays unmuted from then on, and its track is silence.
    """
    page = live_page.render()
    for phrase in ("kept on", "Kept on", "muted looping video", "plain http is enough"):
        assert phrase not in page, phrase
    context = _run(page)
    _hold(context)
    context.eval("keepStart();")
    assert prop(context, "wake", "src") == "/wake.mp4?t=abc", "the clip comes from the token in the address"
    assert context.eval("wakeNode.paused") is False
    assert context.eval("wakeNode.muted") is True, "the page may only autoplay muted"
    assert text(context, "v-screen") == live_page.TAP_LINE, (
        "a muted clip is not evidence, so the page asks for the one touch that counts")
    context.eval("keepUnlock();")
    assert context.eval("wakeNode.muted") is False, "the touch unmutes it: that is the state that holds"
    assert context.eval("wakeNode.paused") is False
    assert context.eval("clipHolds()") is True, "and the page may go quiet only because it really plays"
    #: v0.3.35: it is never silent — the one line says **what** is holding the screen, which is what the
    #: rig's step 5 asks the driver to read
    assert text(context, "v-screen") == live_page.HELD_CLIP_LINE
    assert prop(context, "el-screen", "hidden") is False
    # the switch off is the driver's choice and is still shown as nothing, not as a warning
    context.eval("keepOn = false; keepDraw();")
    assert text(context, "v-screen") == ""


def test_the_one_line_asks_for_the_touch_and_never_names_a_device_setting():
    """One short line, and it asks for an **action of the app's**, not a change to the driver's device.

    Their words on v0.3.32's answer (2026-12-08): *"this is a bad design … timeout is stupid non working
    waste of time."* The line that named Auto-Lock is gone; what is left says what the driver can do for the
    page, and after that touch it says nothing at all.
    """
    context = _run(live_page.render())
    assert prop(context, "el-screen", "hidden") is False
    line = text(context, "v-screen")
    assert line == live_page.TAP_LINE, line
    assert len(line) < 80, "one short line, not a paragraph"
    for word in ("Auto-Lock", "Screen timeout", "device timeout", "settings"):
        assert word not in line, (word, line)
    assert text(context, "n-screen") == "", "no second sentence"
    assert "lost" in prop(context, "v-screen", "className")


def test_a_held_wake_lock_says_what_holds_it():
    """The rig's fault 5 (v0.3.35): the page hid the whole `screen` row while a hold was proven, so
    RIG-STEPS step 5 — *read "wake lock" off the tablet* — could not be answered on a held screen.

    One short line naming the hold, and nothing more: no mechanism, no device setting. A lock the
    browser takes back is **asked for again** (the rig's fault 2), and a refusal now says so instead of
    leaving the last line up."""
    context = _run(live_page.render())
    assert prop(context, "el-screen", "hidden") is False       # no wake lock yet: the one line
    _hold(context)
    _sentinel(context)
    context.eval("var navigator = {wakeLock: {request: function () { return {then: function (ok) "
                 "{ if (ok) ok(sentinel); return this; }}; }}};")
    context.eval("keepStart();")
    assert context.eval("sentinel.released") is False
    assert text(context, "v-screen") == live_page.HELD_LOCK_LINE
    assert "wake lock" in text(context, "v-screen"), "the words the rig's step 5 asks the driver to read"
    assert prop(context, "el-screen", "hidden") is False

    # the browser takes the lock back (the screen slept, the page was hidden): the page asks again — and
    # when the browser refuses, the row says why it is not held rather than leaving the last line up
    context.eval("navigator.wakeLock.request = function () { return {then: function (ok, no) "
                 "{ if (no) no(new Error('not allowed')); return this; }}; };")
    context.eval("sentinel.listeners['release']();")
    assert text(context, "v-screen") in (live_page.TAP_LINE, live_page.REFUSED_LINE)
    assert context.eval("wakeSentinel") is None


def test_letting_go_of_the_lock_keeps_a_clip_that_is_still_playing_as_the_hold():
    """A browser takes the lock back when the page is hidden, and the clip can still be playing and
    unmuted. The page must then report **the clip**, not "not held" — the element is what says so, and
    reporting nothing while the screen is really held is the same kind of lie as claiming a hold it
    cannot prove. (The other direction, a clip that stopped, is `test_a_muted_clip_is_not_evidence…`.)

    v0.3.35: the release also **asks again** (the rig's fault 2), so this test makes the re-request fail
    — a browser that took the lock away and will not give it back — which is the case the clip has to
    cover. On an iPad the clip is not evidence at all: `test_an_ipad_is_told_by_its_touch_points…`."""
    context = _run(live_page.render())
    _hold(context)
    _sentinel(context)
    context.eval("var navigator = {wakeLock: {request: function () { return {then: function (ok) "
                 "{ if (ok) ok(sentinel); return this; }}; }}};")
    context.eval("keepStart(); keepUnlock();")      # both holds at once: the lock wins the report
    assert context.eval("holdState()") == "wake lock"
    context.eval("navigator.wakeLock.request = function () { return {then: function (ok, no) "
                 "{ if (no) no(new Error('not allowed')); return this; }}; };")
    context.eval("sentinel.listeners['release']();")   # the browser takes it back, the clip plays on
    assert context.eval("holdState()") == "clip"
    assert text(context, "v-screen") == live_page.HELD_CLIP_LINE


def test_an_ipad_is_told_by_its_touch_points_and_never_reports_the_clip():
    """The rig's fault 3 (v0.3.35): the iPad page reported **"clip", `holds_screen: true`** from 09:41:15Z
    to 09:46:19Z while the iPad slept. A `play()` that resolved is a fact about an element, and on
    iPadOS it is not a fact about the display.

    iPadOS 13 and later ask for desktop sites and say "Macintosh" in their user agent, so the agent
    alone cannot tell an iPad from a Mac: an iPad has five touch points and a Mac has none."""
    page = live_page.render()
    blocks, problems = script_check.split_scripts(page, "live")
    assert problems == []
    for agent, points, apple in (
            ("Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X)", 5, True),
            ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)", 5, True),
            ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)", 5, True),   # an iPad asking for desktop
            ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)", 0, False),  # a real Mac
            ("Mozilla/5.0 (X11; Linux x86_64) Chrome/120", 0, False)):
        context = _device(page, blocks[0], agent, points)
        assert context.eval("APPLE") is apple, agent
    # and on the iPad the clip is not reported, while the same stub on a phone is
    for agent, points, expected in (("Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X)", 5, ""),
                                    ("Mozilla/5.0 (Linux; Android 14; Pixel)", 5, "clip")):
        context = _device(page, blocks[0], agent, points)
        _hold(context)
        context.eval("keepStart(); keepUnlock();")
        assert context.eval("clipHolds()") is True, "the clip really is playing in the stub"
        assert context.eval("holdState()") == expected, agent
        assert text(context, "v-screen") != live_page.HELD_CLIP_LINE or expected == "clip"


def test_a_lost_lock_is_asked_for_again_on_the_polls_tick():
    """The rig's fault 2, exactly: *"The iPad got a wake lock at 09:40:54Z after a tap and **lost it
    about 20 s later**; the page never asked again."* Release and `visibilitychange` are covered above;
    this is the third moment the person named — the poll's own tick."""
    context = _run(live_page.render())
    _sentinel(context)
    context.eval("var asked = 0;")
    context.eval("var navigator = {wakeLock: {request: function () { asked = asked + 1; "
                 "return {then: function (ok, no) { if (no) no(new Error('no')); return this; }}; }}};")
    context.eval("document.visibilityState = 'visible';")
    context.eval("keepEnsure();")
    assert context.eval("asked") == 1, "a poll with no lock asks for it"
    context.eval("keepEnsure();")
    assert context.eval("asked") == 2, "and asks again on the next one, while nothing holds it"
    context.eval("wakeSentinel = sentinel;")
    context.eval("keepEnsure();")
    assert context.eval("asked") == 2, "a held lock is not asked for again"
    context.eval("wakeSentinel = null; document.visibilityState = 'hidden';")
    context.eval("keepEnsure();")
    assert context.eval("asked") == 2, "a hidden page does not ask (the browser would refuse)"


def test_a_hidden_page_asks_for_the_lock_again_when_it_is_visible():
    """The documented behaviour of Screen Wake Lock is that the browser releases it when the document
    is hidden, and the page must ask again on the way back. v0.3.31 re-armed on `pointerdown` only — and
    a screen that has gone dark sends no pointer, which is the case the driver hit."""
    context = _run(live_page.render())
    _sentinel(context)
    context.eval("var asked = 0;")
    context.eval("var navigator = {wakeLock: {request: function () { asked = asked + 1; "
                 "return {then: function (ok) { if (ok) ok(sentinel); return this; }}; }}};")
    context.eval("document.visibilityState = 'visible';")
    context.eval("node('doc').listeners['visibilitychange']();")
    assert context.eval("asked") == 1, "a visible page with no lock asks again"
    context.eval("document.visibilityState = 'hidden';")
    context.eval("node('doc').listeners['visibilitychange']();")
    assert context.eval("asked") == 1, "a hidden page does not ask (the browser would refuse)"


def test_turning_the_switch_off_releases_the_clip_and_is_remembered():
    context = _run(live_page.render())
    _hold(context)
    context.eval("keepStart();")
    assert context.eval("wakeNode.paused") is False
    context.eval("var box = node('keepawake'); box.checked = false; box.listeners['change']();")
    assert prop(context, "el-screen", "hidden") is True, "the driver turned it off: there is nothing to say"
    assert context.eval("wakeNode.paused") is True, "an off switch that leaves the clip playing holds nothing"
    assert context.eval("localStorage.getItem('simcoach.live.keep')") == "0"

    # a reload: the page comes back with the switch off and says nothing before anything is played
    second = _quickjs().Context()
    second.eval(_node_stub())
    second.eval("localStorage.store['simcoach.live.keep'] = '0';")
    reloaded = live_page.render()
    blocks, _ = script_check.split_scripts(reloaded, "live")
    _boxes(reloaded, second)
    second.eval(blocks[0])
    assert prop(second, "keepawake", "checked") is False
    assert prop(second, "el-screen", "hidden") is True


def test_the_screen_element_is_hideable_like_every_other_element():
    """Hiding the line must not stop the hold: the element is a display of what is happening, the
    switch is the control. `apply()` touches `hidden` and nothing else."""
    context = _run(live_page.render())
    context.eval("document.querySelector('.choices input[data-el=\"screen\"]').checked = false;")
    context.eval("document.querySelector('.choices input[data-el=\"screen\"]').listeners['change']();")
    assert prop(context, "el-screen", "hidden") is True
    assert "screen" in json.loads(context.eval("localStorage.getItem('simcoach.live.hidden')"))
    assert prop(context, "keepawake", "checked") is True
