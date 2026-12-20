"""The small-screen live page: one column, big type, no hover, polling `/api/live/state`.

Why a page of its own (v0.3.30, the driver's item 7, `docs/reference/second-screen-and-ddu.md`): the
tabs are desktop layouts — a map, wide tables, hover-only text — and measured here the Lines tab with
the ideal is **549 kB and 0.11 s of CPU** in the server while `/api/live/state` is **2 264 B** and
below the 10 ms resolution. A phone or a tablet must not re-render the heavy tab to read six numbers,
and a screen beside the wheel has no mouse at all. So this page draws the live numbers and nothing
else, from the same 2 s poll the app's own run page already makes (`core/serve.py:812`).

**The driver's standing rule for displays is "offer many elements, and let them hide what they do not
want"** (2026-12-07). So every element is a `<section data-el="…">` of its own, the page carries a
list of them, and the choice is kept in the browser's `localStorage` under `simcoach.live.hidden` —
one key for every screen the driver opens, so hiding "speed" on the tablet hides it on the DDU too.
An address may carry `?hide=speed,where` to pin a set for that one window (the kiosk window does not
then follow the laptop's choice); a pinned set is never written back to storage.

What it must never do: `confirm`/`alert`/`prompt` (the driver's browser pane refuses them silently,
FIX-LIST L10), a `:hover` rule (there is no pointer on a tablet), or a second request per poll. Every
value is set through `textContent`, never as markup, so a track name can never become HTML.

**"Keep the screen on" (v0.3.31, rebuilt in v0.3.32).** The rig's tablet and phone slept after a few
minutes mid-drive: *"the app is being seen as a normal webpage"*. v0.3.31 answered that with the
**NoSleep** trick — a tiny muted looping video — and printed *"kept on — held by a muted looping video —
plain http is enough"* when `video.play()` resolved. **That sentence was wrong, and the rig proved it on
2026-12-08**: the driver's Android phone and their iPad went dark while the page read "kept on" and the driver did
not touch them. A `play()` that resolves is a fact about a video element; it is not a fact about the
screen, and no page can turn the first into the second. The driver's verdict on the sentence itself:
*"why do we need to know that? … it is useless and serves no purpose, it is just taking useful space."*

So the page now has **one rule: it shows what it can prove.** The only hold a page can *confirm* is
`navigator.wakeLock` — the documented Screen Wake Lock API, which hands back a sentinel object that is
released when the browser takes the lock away. The `screen` row says **one short line and always one**
(v0.3.35): which mechanism is holding the screen while one is, and otherwise which of the two things is
missing — the API is absent (it needs a **secure context**, and `http://192.168.1.155:8787` is not
one), the request was refused, or the sentinel was released. It names no device setting of the
driver's (v0.3.34: `HTTPS_LINE` on a page that is not a secure context, `REFUSED_LINE` on an https
page whose browser said no). The row used to vanish while a hold was proven; the rig's step 5 asks the
driver to read "wake lock" off the tablet, and a hidden row cannot be read.

**A lost lock is asked for again** (v0.3.35, the rig's fault 2): on the sentinel's own `release`, on
`visibilitychange` back to visible, and on the poll's tick. The iPad got a lock at 09:40:54Z, lost it
about 20 s later, and the page never asked again.

**A clip is never a hold on iPadOS or iPhoneOS** (the rig's fault 3): the page reported `clip` for five
minutes while the iPad slept. `play()` resolving is a fact about an element; on Apple's platforms it is
not a fact about the display, so `holdState()` refuses it there however the element behaves.

The video stays, and it is never believed: it can only help, it can never be reported. The re-arm moved
from `pointerdown` to `visibilitychange`, which is the documented one — a browser releases a screen wake
lock when the page is hidden or the screen sleeps, and a screen that has slept sends no pointer.

`.../docs/reference/second-screen-and-ddu.md` carries the routes to a secure context (an https listener
with a certificate the device trusts once; Android's own "treat this origin as secure" flag) with what
each costs the driver, and the rig steps that are the only proof (10 minutes untouched, Chrome on
Android and Safari on iPad).

**v0.3.34: a tap is not a hold, and the page says which one it has.** The rig's report on v0.3.33 was
precise — *"the page hides the warning after one tap whether or not playback started"* — because
`keepDraw` wrote nothing whenever `tapped` was true. So the page now decides from the mechanism and not
from the gesture: **a sentinel held** (`wake lock`), **the clip playing unmuted** (`clip`: a `play()`
resolved *and* the element is not muted, not paused, not ended), or **nothing**, which is shown as one
line saying what is missing (`HTTPS_LINE` on a plain-http page, `REFUSED_LINE` when the context is right
and the browser said no). The same answer rides the poll the page already makes (`?hold=`), the
listener records it per device, and `/api/second-screen` reports it under `hold` — so the rig can read
what a tablet is really holding without asking the driver to look at a screen and describe it.
"""

from __future__ import annotations

import base64
import html
import json
from typing import Sequence

from core import phone_app

#: Every element the page can draw, in the order it is drawn: (key, what it is, what it says when
#: there is nothing yet). The keys are the driver's list of 2026-12-07 plus three the driver asked for
#: elsewhere (the ideal's own number, speed, and where the driver is) — offered, and off until the driver turns them on.
ELEMENTS: tuple[tuple[str, str, str], ...] = (
    ("light", "recording light", "not recording"),
    ("lap", "current lap", "—"),
    ("delta", "delta to the ideal", "—"),
    ("target", "target lap", "—"),
    ("targetgap", "gap to target", "—"),
    ("sector", "the sector being driven", "—"),
    ("last", "last lap", "—"),
    ("best", "best lap of this drive", "—"),
    ("ideal", "the ideal lap", "—"),
    ("speed", "speed", "—"),
    ("where", "car and track", "—"),
    ("state", "connected, paused, error", "waiting for the game"),
    ("screen", "the screen", "—"),
)

#: What the driver asked for on 2026-12-07, on from the first load: the light, the lap, the delta to
#: the ideal, the sector, the last lap, the best lap. Everything else is one checkbox away — except
#: `screen`, added in v0.3.31 and rebuilt in v0.3.32: the driver's tablet and phone slept after a few
#: minutes mid-drive, so "keep the screen on" ships **on**. The `screen` element is offered like every
#: other one, and it draws **one short line always** (v0.3.35): `screen held — wake lock` or
#: `screen held — video clip` while something holds it, and otherwise which of the two things is
#: missing. v0.3.32–v0.3.34 drew nothing while a hold was proven, which took no room but could not be
#: read — and the rig's step 5 asks the driver to read "wake lock" off the tablet. (v0.3.31 printed a
#: different sentence either way, and that sentence was wrong; the driver called it *"just taking
#: useful space"*.)
#: `target` and `targetgap` (the target lap time and the gap to it) ship on as well: the target is
#: set on the app's own page and this page is where the driver looks for it. Without a target they
#: say so in one sentence, and the checkbox under **What to show** hides them like any other box.
DEFAULT_SHOWN = ("light", "lap", "delta", "target", "targetgap", "sector", "last", "best", "screen")

#: The key the choice is remembered under. One key for the whole app: one display, one answer.
STORAGE_KEY = "simcoach.live.hidden"

#: The key "Keep the screen on" is remembered under — a choice of its own, because hiding the *line*
#: that says whether the screen is held must never turn the hold off.
KEEP_KEY = "simcoach.live.keep"

#: The clip the NoSleep hold plays: 16x16, ten black frames at 1 frame/s, H.264 baseline, no audio.
#: Base64 in the module rather than a file in `ui/` so there is one artefact to ship and no path to
#: get wrong on the rig; the bytes are checked against `ffmpeg` in development and by their MP4 boxes
#: in `tests/test_live_page.py` (`ftyp` first, `moov` before `mdat` — the faststart layout a tablet's
#: `preload="auto"` wants).
WAKE_VIDEO_TYPE = "video/mp4"
WAKE_VIDEO_MP4_B64 = (
    "AAAAIGZ0eXBpc29tAAACAGlzb21pc28yYXZjMW1wNDEAAAXYbW9vdgAAAGxtdmhkAAAAAAAAAAAAAAAAAAAfQAAAPoAAAQAA"
    "AQAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAwAAAmp0cmFrAAAAXHRraGQAAAADAAAAAAAAAAAAAAABAAAAAAAAPoAAAAAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAA"
    "AAAAAAABAAAAAAAAAAAAAAAAAABAAAAAABAAAAAQAAAAAAAkZWR0cwAAABxlbHN0AAAAAAAAAAEAAD6AAAAAAAABAAAAAAHi"
    "bWRpYQAAACBtZGhkAAAAAAAAAAAAAAAAAABAAAAAgABVxAAAAAAALWhkbHIAAAAAAAAAAHZpZGUAAAAAAAAAAAAAAABWaWRl"
    "b0hhbmRsZXIAAAABjW1pbmYAAAAUdm1oZAAAAAEAAAAAAAAAAAAAACRkaW5mAAAAHGRyZWYAAAAAAAAAAQAAAAx1cmwgAAAA"
    "AQAAAU1zdGJsAAAAuXN0c2QAAAAAAAAAAQAAAKlhdmMxAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAAAABAAEABIAAAASAAAAAAA"
    "AAABFExhdmM2My4xLjEwMiBsaWJ4MjY0AAAAAAAAAAAAAAAAGP//AAAAL2F2Y0MBQsAK/+EAFmdCwArZHsBEAAADAAQAAAMA"
    "EDxImSABAAZoy4BNLIAAAAAQcGFzcAAAAAEAAAABAAAAFGJ0cnQAAAAAAAAKdAAAAAAAAAAYc3R0cwAAAAAAAAABAAAABAAA"
    "IAAAAAAUc3RzcwAAAAAAAAABAAAAAQAAABxzdHNjAAAAAAAAAAEAAAABAAAAAQAAAAEAAAAkc3RzegAAAAAAAAAAAAAABAAA"
    "AoAAAAAKAAAACgAAAAkAAAAgc3RjbwAAAAAAAAAEAAAGGwAACKsAAAjFAAAI3wAAApl0cmFrAAAAXHRraGQAAAADAAAAAAAA"
    "AAAAAAACAAAAAAAAPAAAAAAAAAAAAAAAAAEBAAAAAAEAAAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAA"
    "AAAAAAAkZWR0cwAAABxlbHN0AAAAAAAAAAEAADwAAAAEAAABAAAAAAIRbWRpYQAAACBtZGhkAAAAAAAAAAAAAAAAAAAfQAAA"
    "QABVxAAAAAAALWhkbHIAAAAAAAAAAHNvdW4AAAAAAAAAAAAAAABTb3VuZEhhbmRsZXIAAAABvG1pbmYAAAAQc21oZAAAAAAA"
    "AAAAAAAAJGRpbmYAAAAcZHJlZgAAAAAAAAABAAAADHVybCAAAAABAAABgHN0YmwAAAB+c3RzZAAAAAAAAAABAAAAbm1wNGEA"
    "AAAAAAAAAQAAAAAAAAAAAAEAEAAAAAAfQAAAAAAANmVzZHMAAAAAA4CAgCUAAgAEgICAF0AVAAAAAAAfQAAAATQFgICABRWI"
    "VuUABoCAgAECAAAAFGJ0cnQAAAAAAAAfQAAAATQAAAAYc3R0cwAAAAAAAAABAAAAEAAABAAAAAA0c3RzYwAAAAAAAAADAAAA"
    "AQAAAAEAAAABAAAAAgAAAAQAAAABAAAABQAAAAMAAAABAAAAVHN0c3oAAAAAAAAAAAAAABAAAAATAAAABAAAAAQAAAAEAAAA"
    "BAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAABAAAAAQAAAAEAAAAJHN0Y28AAAAAAAAABQAABggAAAibAAAI"
    "tQAACM8AAAjoAAAAGnNncGQBAAAAcm9sbAAAAAIAAAAB//8AAAAcc2JncAAAAAByb2xsAAAAAQAAABAAAAABAAAAYXVkdGEA"
    "AABZbWV0YQAAAAAAAAAhaGRscgAAAAAAAAAAbWRpcmFwcGwAAAAAAAAAAAAAAAAsaWxzdAAAACSpdG9vAAAAHGRhdGEAAAAB"
    "AAAAAExhdmY2My4xLjEwMgAAAAhmcmVlAAAC9G1kYXTcAExhdmM2My4xLjEwMgACMEAOAAACbQYF//9p3EXpvebZSLeWLNgg"
    "2SPu73gyNjQgLSBjb3JlIDE2NCByMzA5NSBiYWVlNDAwIC0gSC4yNjQvTVBFRy00IEFWQyBjb2RlYyAtIENvcHlsZWZ0IDIw"
    "MDMtMjAyMiAtIGh0dHA6Ly93d3cudmlkZW9sYW4ub3JnL3gyNjQuaHRtbCAtIG9wdGlvbnM6IGNhYmFjPTAgcmVmPTMgZGVi"
    "bG9jaz0xOjA6MCBhbmFseXNlPTB4MToweDExMSBtZT1oZXggc3VibWU9NyBwc3k9MSBwc3lfcmQ9MS4wMDowLjAwIG1peGVk"
    "X3JlZj0xIG1lX3JhbmdlPTE2IGNocm9tYV9tZT0xIHRyZWxsaXM9MSA4eDhkY3Q9MCBjcW09MCBkZWFkem9uZT0yMSwxMSBm"
    "YXN0X3Bza2lwPTEgY2hyb21hX3FwX29mZnNldD0tMiB0aHJlYWRzPTEgbG9va2FoZWFkX3RocmVhZHM9MSBzbGljZWRfdGhy"
    "ZWFkcz0wIG5yPTAgZGVjaW1hdGU9MSBpbnRlcmxhY2VkPTAgYmx1cmF5X2NvbXBhdD0wIGNvbnN0cmFpbmVkX2ludHJhPTAg"
    "YmZyYW1lcz0wIHdlaWdodHA9MCBrZXlpbnQ9NCBrZXlpbnRfbWluPTEgc2NlbmVjdXQ9NDAgaW50cmFfcmVmcmVzaD0wIHJj"
    "X2xvb2thaGVhZD00IHJjPWNyZiBtYnRyZWU9MSBjcmY9NDUuMCBxY29tcD0wLjYwIHFwbWluPTAgcXBtYXg9NjkgcXBzdGVw"
    "PTQgaXBfcmF0aW89MS40MCBhcT0xOjEuMDAAgAAAAAtliIQFPJigACJLgAEYIAcBGCAHARggBwEYIAcAAAAGQZo4CnqAARgg"
    "BwEYIAcBGCAHARggBwAAAAZBmlQCnqABGCAHARggBwEYIAcBGCAHAAAABUGaYBL1ARggBwEYIAcBGCAH"
)

_wake_video: bytes | None = None


def wake_video() -> bytes:
    """The NoSleep clip: the MP4 bytes, decoded once. Served by the listener as `/wake.mp4`."""
    global _wake_video
    if _wake_video is None:
        _wake_video = base64.b64decode(WAKE_VIDEO_MP4_B64)
    return _wake_video

#: The poll the page runs. The app's own run page polls `/api/live/state` at the same 2 s, so a
#: tablet is a second reader of the same rate and never a faster clock.
POLL_MS = 2000


def element_keys() -> tuple[str, ...]:
    return tuple(key for key, _label, _empty in ELEMENTS)


def _css() -> str:
    """One column, big type, nothing that needs a pointer.

    The numbers are `tabular-nums` so a running clock does not shift the layout, and the sizes are in
    `clamp()` so the same page reads from a 6-inch phone (the floor) to a 1080p DDU (the ceiling).
    There is deliberately no `:hover` rule anywhere in this page: a tablet reports a tap as a hover,
    and a value that only appears under the pointer cannot be read while driving.
    """
    return """
 :root { --bg: #0e0f12; --fg: #f2f3f5; --muted: #9aa0aa; --line: #262a31;
         --good: #34d399; --bad: #ff8a80; --off: #3a3f47; }
 * { box-sizing: border-box; }
 html, body { margin: 0; padding: 0; background: var(--bg); color: var(--fg); }
 body { font: 600 clamp(1rem, 3.6vw, 1.6rem)/1.2 system-ui, sans-serif;
        display: flex; flex-direction: column; gap: .55rem; padding: .7rem;
        min-height: 100vh; }
 section.el { border: 1px solid var(--line); border-radius: .6rem; padding: .5rem .7rem;
              display: flex; align-items: center; gap: .7rem; }
 section.el[hidden] { display: none; }
 .label { color: var(--muted); font-size: .62em; font-weight: 600; text-transform: uppercase;
          letter-spacing: .06em; }
 .value { font-variant-numeric: tabular-nums; font-size: 1.55em; letter-spacing: -.01em; }
 .big { font-size: 2.1em; }
 section.el#el-delta .value.ahead, section.el#el-targetgap .value.ahead { color: var(--good); }
 section.el#el-delta .value.behind, section.el#el-targetgap .value.behind { color: var(--bad); }
 .lamp { width: 1.5em; height: 1.5em; border-radius: 50%; background: var(--off);
         border: 2px solid var(--line); display: inline-block; flex: none; }
 .lamp.on { background: var(--bad); border-color: var(--bad); }
 .note { color: var(--muted); font-size: .55em; font-weight: 400; }
 details.settings { border-top: 1px solid var(--line); margin-top: auto; padding-top: .5rem;
                    font-size: .8rem; font-weight: 400; color: var(--muted); }
 details.settings summary { cursor: pointer; font-size: 1rem; }
 .choices { display: flex; flex-wrap: wrap; gap: .3rem .9rem; padding: .4rem 0; }
 .choices label { display: flex; align-items: center; gap: .35rem; font-size: 1rem;
                  color: var(--fg); }
 .choices input { width: 1.4em; height: 1.4em; }
 .keeprow { padding: .4rem 0; color: var(--fg); font-size: 1rem; }
 .keeprow label { display: flex; align-items: center; gap: .35rem; }
 .keeprow input { width: 1.4em; height: 1.4em; }
 #el-screen .value.lost { color: var(--bad); }
 /* the NoSleep hold: a 2-pixel playing video. Not `display: none` and not `visibility: hidden` — a
    hidden video is a video iOS and Android are allowed to stop, and a stopped video holds nothing.
    Since v0.3.32 it is a *possible* hold that the page never reports: nothing here is drawn from it. */
 #wake { position: fixed; left: 0; bottom: 0; width: 2px; height: 2px; opacity: .01;
         pointer-events: none; }
 @media (min-width: 900px) { body { max-width: 40rem; margin: 0 auto; } }
"""


def _element(key: str, label: str, empty: str) -> str:
    """One element. Its value is drawn by the script through `textContent`; the markup here is what a
    page whose script never ran shows, which is why it says what is missing rather than nothing."""
    if key == "light":
        inner = ('<span class="lamp" id="lamp"></span>'
                 f'<span class="value" id="v-light">{html.escape(empty)}</span>')
    elif key in ("lap", "delta", "targetgap"):
        inner = (f'<span class="label">{html.escape(label)}</span>'
                 f'<span class="value big" id="v-{key}">{html.escape(empty)}</span>'
                 f'<span class="note" id="n-{key}"></span>')
    else:
        inner = (f'<span class="label">{html.escape(label)}</span>'
                 f'<span class="value" id="v-{key}">{html.escape(empty)}</span>'
                 f'<span class="note" id="n-{key}"></span>')
    # `screen` starts hidden (v0.3.32): the page has nothing to say about the screen until it holds a
    # wake lock, and a row that says "—" while it decides is a claim of its own. A page whose script
    # never ran therefore shows no screen row at all, which is the truth.
    hidden = " hidden" if key == "screen" else ""
    return (f'<section class="el" id="el-{key}" data-el="{key}"{hidden}>{inner}</section>')


def _choices(hidden: Sequence[str]) -> str:
    boxes = []
    for key, label, _empty in ELEMENTS:
        checked = "" if key in hidden else " checked"
        boxes.append(f'<label><input type="checkbox" data-el="{key}"{checked}>'
                     f' {html.escape(label)}</label>')
    return "\n".join(boxes)


def hidden_from(value: str | None) -> tuple[str, ...]:
    """`?hide=speed,where` — the keys this address pins, ignoring anything the page does not draw."""
    if not value:
        return ()
    wanted = {part.strip() for part in value.split(",") if part.strip()}
    return tuple(key for key in element_keys() if key in wanted)


def _script(*, poll_ms: int, pinned: bool) -> str:
    """The page's one poll, and the element switches.

    Two rules carried from the app's own pages: `cache: 'no-store'` (a poll of a live state must never
    come from a cache) and a `try`/`catch` that keeps the last numbers on screen rather than clearing
    them — a dropped packet on Wi-Fi is not "no data".
    """
    return f"""
const POLL_MS = {int(poll_ms)};
const PINNED = {"true" if pinned else "false"};
const STORAGE_KEY = {json.dumps(STORAGE_KEY)};
const ELEMENTS = {json.dumps(list(element_keys()))};
function token() {{
  const params = new URLSearchParams(location.search);
  return params.get('t') || '';
}}
function pinned() {{
  const fromAddress = (new URLSearchParams(location.search).get('hide') || '');
  if (!fromAddress) return null;
  const wanted = fromAddress.split(',');
  return ELEMENTS.filter(k => wanted.indexOf(k) >= 0);
}}
function stored() {{
  try {{
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || '[]');
    return ELEMENTS.filter(k => saved.indexOf(k) >= 0);
  }} catch (error) {{
    return [];
  }}
}}
function fromBoxes() {{
  return ELEMENTS.filter(k => {{
    const box = document.querySelector('.choices input[data-el="' + k + '"]');
    return box ? !box.checked : false;
  }});
}}
// a pinned address's own render wins; otherwise the browser's memory decides
let hide = pinned() || (PINNED ? fromBoxes() : stored());
var pollTicks = 0;            // read by `poll()`: every other tick runs the keep-awake watchdog
// what keepDraw() worked out; the poll carries it (v0.3.34)
var holdNow = '';
function shown(key) {{
  // held = no row at all; `screenNote` is a hoisted `var` from the keep block below
  if (hide.indexOf(key) >= 0) return false;
  if (key === 'screen') return !!screenNote;
  return true;
}}
function apply() {{
  for (const key of ELEMENTS) {{
    const section = document.getElementById('el-' + key);
    if (section) section.hidden = !shown(key);
    const box = document.querySelector('.choices input[data-el="' + key + '"]');
    if (box) box.checked = hide.indexOf(key) < 0;
  }}
}}
function remember() {{
  if (PINNED) return;
  try {{ localStorage.setItem(STORAGE_KEY, JSON.stringify(hide)); }} catch (error) {{}}
}}
function clock(seconds) {{
  if (seconds == null || isNaN(seconds)) return '—';
  const value = Math.max(0, Number(seconds));
  const minutes = Math.floor(value / 60);
  const rest = value - minutes * 60;
  return minutes + ':' + rest.toFixed(3).padStart(6, '0');
}}
function signed(seconds) {{
  const value = Number(seconds);
  return (value >= 0 ? '+' : '-') + Math.abs(value).toFixed(3);
}}
function put(id, text) {{
  const node = document.getElementById(id);
  if (node) node.textContent = text;
}}
function paint(s) {{
  const live = s.live || {{}};
  const lap = s.lap || {{}};
  const lamp = document.getElementById('lamp');
  if (lamp) lamp.className = 'lamp' + (s.recording ? ' on' : '');
  put('v-light', s.recording ? 'recording' : (s.connected ? 'connected, not recording'
                                                          : 'not recording'));
  put('v-lap', lap.n == null ? '—' : ('lap ' + lap.n + ' · ' + clock(lap.time_s)));
  put('n-lap', lap.dist_m == null ? '' : (lap.dist_m / 1000).toFixed(2) + ' km');
  const delta = document.getElementById('v-delta');
  if (delta) {{
    const value = (s.delta_s == null) ? null : Number(s.delta_s);
    delta.textContent = value == null ? '—' : signed(value);
    delta.className = 'value big' + (value == null ? '' : (value < -0.05 ? ' ahead'
                                                : (value > 0.05 ? ' behind' : '')));
  }}
  put('n-delta', s.delta_note || '');
  // the target lap time: the time, the last lap's own gap under it, and the gap projected from the
  // ideal lap as the big number; an unknown gap says why under it instead of a zero
  const target = s.target || {{}};
  const targetTime = (target.time_s == null) ? null : Number(target.time_s);
  put('v-target', targetTime == null ? '—' : clock(targetTime));
  put('n-target', targetTime == null ? (target.note || '') : (target.last_gap_note || ''));
  const targetGap = document.getElementById('v-targetgap');
  if (targetGap) {{
    const value = (target.gap_s == null) ? null : Number(target.gap_s);
    targetGap.textContent = value == null ? '—' : signed(value);
    targetGap.className = 'value big' + (value == null ? '' : (value < -0.05 ? ' ahead'
                                                     : (value > 0.05 ? ' behind' : '')));
  }}
  put('n-targetgap', targetTime == null ? '' : (target.gap_note || ''));
  if (lap.sector != null) {{
    put('v-sector', 'sector ' + lap.sector + ' of ' + lap.sectors);
    put('n-sector', (lap.from_m / 1000).toFixed(2) + '–' + (lap.to_m / 1000).toFixed(2) + ' km');
  }} else {{
    put('v-sector', lap.dist_m == null ? '—' : (lap.dist_m / 1000).toFixed(2) + ' km');
    put('n-sector', '');
  }}
  put('v-last', s.last ? clock(s.last.time_s) : '—');
  put('n-last', s.last ? ('lap ' + s.last.n) : '');
  put('v-best', s.best ? clock(s.best.time_s) : '—');
  put('n-best', s.best ? ('lap ' + s.best.n) : '');
  put('v-ideal', s.ideal && s.ideal.time_s != null ? clock(s.ideal.time_s) : '—');
  put('n-ideal', s.ideal && s.ideal.note ? s.ideal.note
                                         : (s.ideal ? s.ideal.sectors + ' sectors' : ''));
  put('v-speed', live.speed_kmh == null ? '—' : Math.round(live.speed_kmh) + ' km/h');
  put('n-speed', '');
  put('v-where', [s.game, s.track, s.car].filter(Boolean).join(' · ') || '—');
  put('n-where', s.layout || '');
  const stateWord = (s.game_running === false) ? 'the game is not running'
                  : s.quiet_menu ? 'paused in a menu'
                  : (s.error ? ('error: ' + s.error)
                    : (s.connected ? (s.paused ? 'paused' : 'on track')
                      : 'waiting for the game'));
  put('v-state', stateWord);
  put('n-state', s.game_running === false ? '' : (s.message || ''));
}}
async function poll() {{
  try {{
    // what holds the screen rides this poll (v0.3.34)
    const answer = await fetch('/api/live/state?t=' + encodeURIComponent(token()) +
                               '&hold=' + encodeURIComponent(holdNow),
                               {{cache: 'no-store'}});
    if (answer.ok) paint(await answer.json());
    else put('v-state', 'not allowed: this address' + "'" + 's token is not the app' + "'" + 's any more — pair again from the footer');
  }} catch (error) {{}}
  setTimeout(poll, POLL_MS);
  // every other tick (4 s): the watchdog shares the poll's one timer
  pollTicks += 1;
  if (pollTicks % 2 === 0) keepEnsure();
}}
for (const box of document.querySelectorAll('.choices input')) {{
  box.addEventListener('change', function () {{
    hide = ELEMENTS.filter(k => {{
      const other = document.querySelector('.choices input[data-el="' + k + '"]');
      return other ? !other.checked : false;
    }});
    apply();
    remember();
  }});
}}
apply();
poll();
""" + _keep_script() + phone_app.registration_script()


#: The one line the page shows when it still needs something **from the driver** to hold the screen.
#:
#: v0.3.33, the rig's B6b. v0.3.32 printed *"screen may sleep — set the device timeout (Auto-Lock / Screen
#: timeout)"*, and the driver's answer was: *"this is a bad design … timeout is stupid non working waste
#: of time."* The driver is right about where the fault is: the app's job is to hold the screen, not theirs.
#:
#: Why the old hold did not count, read out of NoSleep.js's own source (v0.12.0, 2026-12-08) rather than
#: its README: its fallback clip **carries an audio track** (its embedded mp4 has `mp4a`/`soun`, its webm
#: has `A_VORBIS`), it is **not muted**, and its README requires the enable call **inside a user gesture**.
#: Ours was a 1 619-byte clip with **no audio track at all** (`ffprobe`: one h264 stream, 16×16, 1 fps),
#: played **muted**, with **no gesture** — three reasons for a platform not to count it as playback, and
#: the rig's phone and iPad behaved exactly as that predicts (*"the page is not registered as a video"*).
#:
#: So: the clip has a silent AAC track now, the video plays **unmuted after the first touch anywhere on
#: the page** (the track is silence — nothing reaches the driver), and this line asks for that one touch
#: and nothing else. It is shown **only while the page still needs it**, and never asks for a device
#: setting. A hold needs no touch, so there it is not shown either.
TAP_LINE = "tap the page once to keep the screen on"

#: The two lines the page shows when a touch has happened and **nothing is holding the screen** (v0.3.34).
#:
#: v0.3.33's fault, in one sentence: `keepDraw` hid the line when `tapped` was true, so a device whose
#: browser refused the clip looked exactly like one that was holding the screen — the rig's iPad and
#: phone went dark behind a page that said nothing, which is the same complaint as v0.3.31's "kept on"
#: with the sign flipped. A tap is a gesture; a hold is media playing, or a wake-lock sentinel.
#:
#: So when nothing holds, the page says which of the two things is missing — not a device setting, and
#: never a claim that something is holding:
#:
#: * `HTTPS_LINE` on a page that is not a secure context (plain `http`): the wake lock cannot exist there
#:   at all, and the pairing page is where the certificate is (or where the one command to make it is);
#: * `REFUSED_LINE` on an `https` page: the context is right and the browser said no, which is worth
#:   knowing rather than guessing at.
HTTPS_LINE = "not held — open the https address (the pairing page has the certificate)"
REFUSED_LINE = "not held — this browser refused the wake lock"

#: What the page says while something **is** holding the screen (v0.3.35, the rig's fault 5).
#:
#: v0.3.32 hid the whole `screen` row while a hold was proven, and the rig's step 5 asks the driver to
#: read "wake lock" off the tablet — a hidden row cannot be read, so the step was unanswerable. One
#: short line naming the hold the page can prove, and nothing else: `clip` is named only where a playing
#: clip is evidence at all (not on iPadOS — see `appleTouch`).
HELD_LOCK_LINE = "screen held — wake lock"
HELD_CLIP_LINE = "screen held — video clip"

#: The keep-awake script, kept out of the f-string above so a brace in it never has to be doubled.
#:
#: **The rule (v0.3.32): the page shows what it can prove, and nothing else.** The only hold a web page
#: can *confirm* is `navigator.wakeLock`: its `request()` resolves with a sentinel object, and the
#: sentinel is released when the browser takes the lock back — so "a sentinel is held right now" is a
#: fact about the screen, and everything else is a fact about something else. A muted looping video that
#: `play()`-ed is the clearest example of a fact about something else: the rig's driver watched their
#: Android phone and their iPad go dark on 2026-12-08 while v0.3.31 printed "kept on — held by a muted
#: looping video" (`core/live_page.py`'s header has their words about the sentence).
#:
#: So:
#:
#: * a held wake-lock sentinel → **one line**, `HELD_LOCK_LINE`, naming it (v0.3.35: v0.3.32 hid the
#:   row, and the rig's step 5 asks the driver to read "wake lock" off the tablet);
#: * anything else — the API absent (it needs a secure context, and the LAN address is `http://`), the
#:   request refused, or the sentinel released — → **one short line** saying which of the two things is
#:   missing: `TAP_LINE` before the first touch, `HTTPS_LINE` on a page that is not a secure context,
#:   `REFUSED_LINE` on an https page whose browser said no. No device setting, no "plain http is
#:   enough", no claim.
#:
#: **The video stays and is not evidence.** It costs 1 619 B once, it cannot hurt, and on a device
#: where a playing video really does hold the display it helps; but `play()` resolving is a fact about
#: an element. Since v0.3.35 it is not even reported as a hold on iPadOS or iPhoneOS (`appleTouch`),
#: where the rig watched it say `clip` while the iPad slept. `holder` records it for the re-arm.
#:
#: **The re-arm is `visibilitychange`, not `pointerdown`.** The documented behaviour of Screen Wake Lock
#: is that the browser **releases** the lock when the document is hidden (a backgrounded tab, the screen
#: off, the app switched away), and the page must ask again when it is visible again. v0.3.31 asked
#: again on the next touch alone, and a screen that has gone dark sends no touch — which is exactly the
#: case the driver hit. `pointerdown`/`touchstart` stay as well, for a browser that refuses the first
#: `request()` until a gesture stands behind it. v0.3.35 adds the two moments the rig found missing:
#: the sentinel's own `release`, and the poll's tick (`keepEnsure`).
#:
#: **What cannot be tested here is the device.** No Android phone and no iPad are part of the test setup, so
#: the only proof of a hold is the rig's: 10 minutes untouched, the device's own timeout at 30 s–2 min,
#: Chrome on Android and Safari on iPad, and what each showed (`docs/reference/second-screen-and-ddu.md`).
_KEEP_JS = ("""
const KEEP_KEY = 'simcoach.live.keep';
const WAKE_SRC = '/wake.mp4';
const TAP_LINE = __TAP_LINE__;
const HTTPS_LINE = __HTTPS_LINE__;
const REFUSED_LINE = __REFUSED_LINE__;
const HELD_LOCK_LINE = __HELD_LOCK_LINE__;
const HELD_CLIP_LINE = __HELD_CLIP_LINE__;
// `wakeLock` needs one (undefined in the tests' stub DOM)
var SECURE = (typeof isSecureContext === 'undefined') ? false : !!isSecureContext;
var screenNote = '';          // '' = nothing to say; otherwise the one line. `apply()` reads this.
let keepOn = true;
let tapped = false;           // the first gesture: unmuted playback is what a platform counts (B6b)
let holder = '';              // 'wake lock' | 'video' | '' — the mechanism the page believes it has
let wakeSentinel = null;

function appleTouch() {
  // a playing clip is not a hold on iPadOS (the rig's iPad reported "clip" while it slept); iPadOS 13+
  // says "Macintosh", so a Mac (no touch points) is told from an iPad (five) by maxTouchPoints
  const nav = (typeof navigator === 'undefined') ? {} : navigator;
  const agent = String(nav.userAgent || '');
  if (/iPad|iPhone|iPod/.test(agent)) return true;
  return /Macintosh/.test(agent) && Number(nav.maxTouchPoints || 0) > 1;
}
var APPLE = appleTouch();

function visible() {
  // the browser refuses a request from a hidden document, and that says nothing about the screen
  return (typeof document === 'undefined') ? true
       : (!document.visibilityState || document.visibilityState === 'visible');
}

function wakeVideo() { return document.getElementById('wake'); }
function keepStored() {
  try {
    const saved = localStorage.getItem(KEEP_KEY);
    return saved == null ? true : saved === '1';
  } catch (error) { return true; }
}
function keepRemember() {
  try { localStorage.setItem(KEEP_KEY, keepOn ? '1' : '0'); } catch (error) {}
}
function clipPlaying() {
  // the element's own answer — unmuted and running — with no memory of its own
  const video = wakeVideo();
  if (!video) return false;
  try { if (video.muted) return false; } catch (error) { return false; }
  return !video.paused && !video.ended;
}
function clipHolds() {
  // `holder === 'video'` is the evidence: a `play()` **resolved**. `paused` alone is not proof — the
  // spec clears it synchronously and the promise may still reject (a tap that played nothing, v0.3.33).
  return holder === 'video' && clipPlaying();
}
function holdState() {
  // wake lock, clip, or nothing (v0.3.34); a clip is never a hold on iPadOS/iPhoneOS (v0.3.35 — the
  // rig's iPad reported one for five minutes while it slept)
  if (keepOn && holder === 'wake lock' && wakeSentinel != null) return 'wake lock';
  if (keepOn && !APPLE && clipHolds()) return 'clip';
  return '';
}
function keepDraw() {
  // one line, always: what holds the screen, or the one thing that is missing (the rig's step 5 reads
  // "wake lock" off the tablet, and a hidden row cannot be read)
  const state = holdState();
  holdNow = state;
  if (!keepOn) screenNote = '';
  else if (state === 'wake lock') screenNote = HELD_LOCK_LINE;
  else if (state === 'clip') screenNote = HELD_CLIP_LINE;
  else if (!tapped) screenNote = TAP_LINE;
  else screenNote = SECURE ? REFUSED_LINE : HTTPS_LINE;
  put('v-screen', screenNote);
  put('n-screen', '');
  const node = document.getElementById('v-screen');
  if (node) node.className = 'value' + ((screenNote && !state) ? ' lost' : '');
  apply();
}
function keepRelease() {
  const video = wakeVideo();
  if (video && typeof video.pause === 'function') { try { video.pause(); } catch (error) {} }
  const sentinel = wakeSentinel;
  wakeSentinel = null;
  holder = '';
  if (sentinel && typeof sentinel.release === 'function') {
    try {
      const answer = sentinel.release();
      if (answer && typeof answer.catch === 'function') answer.catch(function () {});
    } catch (error) {}
  }
}
function keepWatch(sentinel) {
  // the browser takes the lock back: the page asks again at once (the rig's iPad lost it 20 s in)
  if (!sentinel || typeof sentinel.addEventListener !== 'function') return;
  sentinel.addEventListener('release', function () {
    if (wakeSentinel !== sentinel) return;
    wakeSentinel = null;
    // the browser took the lock back; the clip may still be holding the screen, and it is the element
    // that says so
    if (holder === 'wake lock') holder = clipPlaying() ? 'video' : '';
    if (keepOn && visible()) keepStart();
    else keepDraw();
  });
}
function keepVideo() {
  const video = wakeVideo();
  if (!video || typeof video.play !== 'function') return false;
  if (!video.src) video.src = WAKE_SRC + '?t=' + encodeURIComponent(token());
  // muted until the first gesture (a browser only autoplays muted media), **unmuted after it** — the
  // clip's audio track is silence, and unmuted is the state a platform counts as playback (NoSleep's
  // own clip carries an audio track and is not muted; see TAP_LINE's note).
  try { video.muted = !tapped; } catch (error) {}
  const held = function () { if (!holder) holder = 'video'; keepDraw(); };   // playback started
  const lost = function () { if (holder === 'video') holder = ''; keepDraw(); };
  try {
    const answer = video.play();
    if (answer && typeof answer.then === 'function') { answer.then(held, lost); } else { held(); }
    return true;
  } catch (error) { lost(); return false; }
}
function keepUnlock() {
  // the one gesture: unmuting is what makes the clip count
  if (tapped) return;
  tapped = true;
  const video = wakeVideo();
  if (video) { try { video.muted = false; } catch (error) {} }
  if (keepOn) keepVideo();
  keepDraw();
}
function keepLock() {
  // the documented hold, and the only one this page can confirm
  if (typeof navigator === 'undefined' || !navigator.wakeLock || !navigator.wakeLock.request) {
    return false;
  }
  const got = function (sentinel) {
    wakeSentinel = sentinel || null;
    keepWatch(wakeSentinel);
    holder = 'wake lock';
    keepDraw();
  };
  try {
    const asked = navigator.wakeLock.request('screen');
    if (asked && typeof asked.then === 'function') {
      asked.then(got, function () { keepDraw(); });
    } else {
      got(null);
    }
    return true;
  } catch (error) {
    return false;
  }
}
function keepStart() {
  if (!keepOn) { keepRelease(); keepDraw(); return; }
  keepVideo();
  if (!keepLock()) { keepDraw(); }
  keepDraw();        // still needs the first touch: say so while the request is in flight
}
function keepWake() {
  if (typeof document.addEventListener !== 'function') return;
  document.addEventListener('visibilitychange', function () {
    if (!keepOn || wakeSentinel) return;
    if (document.visibilityState && document.visibilityState !== 'visible') return;
    keepStart();
  });
  // The gesture that unlocks unmuted playback, and the re-arm for a browser that gates the first
  // `request()` on one. `keydown`/`click` are here because this page is opened on a PC as well.
  ['pointerdown', 'touchstart', 'keydown', 'click'].forEach(function (name) {
    document.addEventListener(name, function () {
      keepUnlock();
      if (keepOn && !wakeSentinel) keepStart();
    }, { passive: true });
  });
  const video = wakeVideo();
  if (video && typeof video.addEventListener === 'function') {
    // a paused clip holds nothing; `playing` is playback really starting
    ['playing', 'pause', 'ended', 'stalled'].forEach(function (name) {
      video.addEventListener(name, function () {
        if (name === 'playing' && !video.muted && holder !== 'wake lock') holder = 'video';
        if (name !== 'playing' && holder === 'video') holder = '';
        if (keepOn && name !== 'playing') keepVideo();
        keepDraw();
      });
    });
  }
}
function keepEnsure() {
  // the watchdog on the poll's tick: a lost lock is asked for again, a paused clip re-played
  if (!keepOn) return;
  if (!wakeSentinel && visible()) keepLock();
  const clip = wakeVideo();
  if (!clip) return;
  if (!APPLE && (clip.paused || clip.ended)) keepVideo();
  keepDraw();
}
keepOn = keepStored();
const switchBox = document.getElementById('keepawake');
if (switchBox) {
  switchBox.checked = keepOn;
  switchBox.addEventListener('change', function () {
    keepOn = switchBox.checked;
    keepRemember();
    keepStart();
  });
}
keepWake();
keepStart();
""").replace("__TAP_LINE__", json.dumps(TAP_LINE)).replace(
    "__HTTPS_LINE__", json.dumps(HTTPS_LINE)).replace(
    "__REFUSED_LINE__", json.dumps(REFUSED_LINE)).replace(
    "__HELD_LOCK_LINE__", json.dumps(HELD_LOCK_LINE)).replace(
    "__HELD_CLIP_LINE__", json.dumps(HELD_CLIP_LINE))


def _keep_script() -> str:
    return _KEEP_JS


def render(*, poll_ms: int = POLL_MS, hide: Sequence[str] | None = None,
           token: str | None = None, theme: str = phone_app.DEFAULT_THEME) -> str:
    """The page. `hide` is the set this address pinned with `?hide=`; None means "the browser's own
    choice" and the page starts from the driver's list (`DEFAULT_SHOWN`). `token` is the
    listener's token, which the home-screen links in the head carry because the listener requires
    it on every route (`core/phone_app.py`); `theme` is which of the app's three colour modes the
    manifest and `theme-color` follow."""
    keys = element_keys()
    if hide is None:
        hidden = tuple(key for key in keys if key not in DEFAULT_SHOWN)
        pinned = False
    else:
        hidden = tuple(key for key in keys if key in set(hide))
        pinned = True
    body = "\n".join(_element(key, label, empty) for key, label, empty in ELEMENTS)
    # The NoSleep clip: muted, looping, inline, and **not** `display: none` (a hidden video is one the
    # platform may stop, and a stopped video holds nothing). Its `src` is set by the script, from the
    # token in the address, so it is one source of truth and the page is served unchanged either way.
    video = ('<video id="wake" muted loop playsinline preload="auto" aria-hidden="true" '
             'tabindex="-1"></video>')
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sim Coach · live</title>
{phone_app.head_tags(token, theme=theme)}
<style>{_css()}</style>
</head><body>
<div id="elements">
{body}
</div>
{video}
<details class="settings"><summary>What to show</summary>
<div class="choices">
{_choices(hidden)}
</div>
<div class="keeprow"><label><input type="checkbox" id="keepawake" checked> Keep the screen on</label></div>
</details>
<script>{_script(poll_ms=poll_ms, pinned=pinned)}</script>
</body></html>"""
