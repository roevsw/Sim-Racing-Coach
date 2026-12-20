"""The session page's four tabs: Report (elsewhere) / Graphs / Lines / Session.

The layout is the driver's decision (agreed 2026-11-29): four tabs, one
continuous distance axis with zoom and section jump buttons, the Lines tab opening on the corner
that lost the most, and the Graphs tab starting with the best lap and the most recent valid one.

Everything is drawn as inline SVG from JSON the server embeds, so the page needs no library, no
network and no build step — the same rule as the rest of the app (§3: it must work from a recording
with no game running).

The charts are drawn in the browser because the zoom buttons re-scale both axes: the y range of a
zoomed window is not the y range of the lap, and shipping every re-scaled path from the server would
mean a round trip per zoom. The server ships the numbers (`analysis.charts`) and this module ships
the document; `_script` and `_lines_script` are the only drawing code.
"""

from __future__ import annotations

import html
import json
from urllib.parse import quote
from typing import Any, NamedTuple

from core import memory
from core.session import is_invalid_lap, row_class

#: The comparison charts, in the order the driver asked for them (FIX-LIST G2 A): the chart's key,
#: its title, the unit shown on the axis, and how to read it out of one lap of the series.
DISTANCE_CHARTS = (
    ("delta_s", "time gap to the reference", "s", "delta"),
    ("speed_kmh", "speed", "km/h", "line"),
    ("pedals", "brake / throttle", "", "dual"),
    ("gear", "gear", "", "step"),
    ("rpm", "rpm", "", "line"),
    ("steering", "steering", "", "line"),
)

COLOURS = ("#1d4ed8", "#b91c1c", "#047857", "#a16207", "#7c3aed", "#0e7490", "#be185d", "#4d7c0f")


def _esc(value: object) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _lap_state(entry: dict) -> str | None:
    """The one sentence a page prints beside a lap's number (G28), or `None`.

    One function for the tick boxes, the colour legend, the Session tab's strip and its table, from
    `laps.authority.lap_state` — the same answer History's and the Report's validity column print. A
    valid lap's `reason` key is never printed as its state: `crashed` alone on a lap the game accepted
    is the defect the driver reported on 2026-12-01 (their ★ best lap read `8 ★ crashed` on Graphs and
    `valid` in the Report). The import is lazy because `core` imports nothing project-internal at
    import time (§12), and a build without `/laps` simply prints no sentence.
    """
    try:
        from laps.authority import lap_state
    except ImportError:                    # a build without /laps: no sentence, never a wrong one
        return None
    return lap_state(entry)


def _pb_name(entry: dict) -> str:
    """`PB 7:21.171` — the all-time best named by its own clock, never by a lap number (G35c).

    The clock is `laps.pb.PersonalBest.label()`'s own (`_clock`), because the legend prints the whole
    label and a sentence that names the PB with a different format would be a second way to write one
    lap. Without a time the name is just "PB" — still never a number.
    """
    try:
        from laps.pb import _clock
    except ImportError:                        # a build without /laps: a name, never a crash
        _clock = None
    time_s = entry.get("time_s")
    if _clock is not None and isinstance(time_s, (int, float)):
        return "PB " + _clock(float(time_s))
    return "PB"


def lap_name(entry: dict) -> str:
    """What a sentence calls one drawn lap: `lap 4`, or `PB 7:21.171` for the all-time best.

    G35c (rig, 2026-12-03): the PB keeps the true lap number of **its own** drive (`core.pb_overlay`
    carries it, and `key` says it is not this drive's lap). Naming it by that number produced the
    driver's report: "one dot on ★ lap 2 and one on lap 4", "lap 4 -13.98 s" — and lap 4 of that
    15:47 drive is a lap the driver deleted, so the page described a lap that is not in the drive.
    The `pb: true` flag is the entry saying what it is; a plain lap is still `lap 3`.
    """
    if (entry or {}).get("friend"):
        return str(entry.get("name") or "a friend's lap")
    if (entry or {}).get("pb"):
        return _pb_name(entry)
    return f"lap {(entry or {}).get('number')}"


def _name_pb_entries(payload: dict | None) -> dict | None:
    """Write `entry["name"]` on every flagged lap of a payload, so the drawing does not re-derive it.

    The Graphs and Lines scripts print a lap's name in the hover box and the readout, in JavaScript,
    where `laps.pb`'s clock formatter is not available. One Python answer (`lap_name`) is shipped
    instead of a second implementation in the page, so "PB 7:21.171" is spelled once.
    """
    for entry in (payload or {}).get("laps") or []:
        if isinstance(entry, dict) and entry.get("pb"):
            entry["name"] = lap_name(entry)
    return payload


def _pb_own_drive(pb: Any, folder: Any, laps: list[dict]) -> bool:
    """Is the PB a lap this drive already lists? Then it is never offered a second time (G35c).

    The rule the driver confirmed on 2026-12-03: on the drive that holds the PB the lap list offered
    `lap 4 ★` **and** `PB 7:21.171, 1 Dec 19:55` — one lap, two of the six places, and the lap already
    wears the ★ and the Report already marks it `PB`.

    "The drive" is `laps.pb`'s own notion of one drive, not a string comparison of paths: the native
    window and the SimHub window of one recording are one drive (`_same_drive`), so a PB that is the
    other copy's lap of this very lap is not offered twice either. A lap number the drive on screen
    does not list is not this drive's lap — the PB's number belongs to *its* drive — so the box stays
    (that is the 15:47 case: the ★ lap 2 and the PB's lap 4).
    """
    if pb is None or folder is None:
        return False
    numbers = {entry.get("number") for entry in laps or []
               if isinstance(entry, dict) and entry.get("number") is not None}
    try:
        if int(pb.lap) not in numbers:
            return False
    except (TypeError, ValueError):
        return False
    try:
        from pathlib import Path

        from core.pb_overlay import _same_folder as _same_path
        from laps import pb as pb_mod

        folder, other = Path(folder), Path(pb.folder)
        if _same_path(folder, other):
            return True
        native = pb.native_folder
        if native is not None and _same_path(folder, Path(native)):
            return True
        from core.session import summary
        here, there = summary(folder), summary(other)
        return bool(here) and bool(there) and pb_mod._same_drive(here, there)
    except Exception:                      # a folder that cannot be read offers the box, never a 500
        return False


def _own_pb_lap(pb: Any, folder: Any, laps: list[dict]) -> int | None:
    """The number of *this* drive's lap that is the all-time best, or `None` (G39).

    The driver's decision on the v0.3.17 check (2026-12-02): on the drive that holds the PB the lap
    list read only `4 ★`, because v0.3.17 stopped offering the PB a second box (`_pb_own_drive`) —
    one lap, one box, and nothing said it was the all-time best. The lap now reads `4 ★ PB` and the
    replay calls it `★ PB lap 4`; that is the same answer `_pb_own_drive` already gives (the PB *is* a
    lap of this drive: the same folder, or the other window of the same recording), said where the
    driver can see it — so the box and the label can never disagree.

    The number is `laps.pb`'s own. A PB's number belongs to *its* drive, and the other copy of that
    drive numbers the same lap the same way (the rig's Sebring `…1245…-3` lap 8 is the SimHub
    `…1245…-2` lap 8), so the label on the copy names the lap the copy really lists.
    """
    if not _pb_own_drive(pb, folder, laps):
        return None
    try:
        return int(pb.lap)
    except (TypeError, ValueError):        # a PB without a lap number is not labelled
        return None


def tabs_bar(active: str, session_id: str, lap: int | None,
             laps: list[int] | None = None, hide_invalid: bool = False,
             extra: dict[str, str] | None = None) -> str:
    """The four tabs, each keeping the current lap selection and the report lap.

    G5g: the links used to carry `?lap=` only, so every tab fell back to the default pair and the
    driver re-ticked the same laps four times. `laps=` now travels with the tab.
    """
    query = []
    if lap is not None:
        query.append(f"lap={int(lap)}")
    if laps:
        query.append("laps=" + ",".join(str(int(number)) for number in laps))
    if hide_invalid:
        query.append("hide=1")
    for name, value in (extra or {}).items():
        if value:
            query.append(f"{name}={value}")
    tail = ("?" + "&".join(query)) if query else ""
    items = []
    for key, label in (("report", "Report"), ("graphs", "Graphs"), ("lines", "Lines"),
                       ("session", "Session")):
        css = "tab on" if key == active else "tab"
        sep = "&" if tail else "?"
        #: v0.3.32: resting the mouse on a tab prepares it before the click (§3 E, McMaster's
        #: hover prefetch). `data-prefetch` is the whole contract with `prefetch_script`, and the
        #: active tab is not a target: it is already on the screen.
        rest = "" if key == active else " data-prefetch=\"tab\""
        items.append(f"<a class='{css}' href='/session/{_esc(session_id)}{tail}{sep}tab={key}'{rest}>"
                     f"{label}</a>")
    # the printable A4 track sheet of the lap in view (`core/track_sheet.py`), one click from
    # the page the driver is reading. Its own class, so the four tab links stay the four tabs.
    lap_query = f"?lap={int(lap)}" if lap is not None else ""
    items.append(f"<a class='sheetlink' "
                 f"href='/session/{_esc(session_id)}/sheet{lap_query}' "
                 f"title='printable A4 track sheet of this lap'>Track sheet</a>")
    return "<nav class='tabs'>" + "".join(items) + "</nav>"


def lap_checkboxes(laps: list[dict], chosen: list[int], session_id: str, tab: str,
                   lap: int | None, hide_invalid: bool = False,
                   best: int | None = None, pb: Any = None, with_pb: bool = False,
                   folder: Any = None, ideal: Any = None, with_ideal: bool = False) -> str:
    """One checkbox per timed lap; the ones the driver picked are ticked.

    Ticking anything re-renders the tab with `?laps=`. The handler lives **here**, with the form, so
    every tab that has the form works — it used to live in the Graphs script only, and on the Lines
    tab the boxes did nothing (G5b). More than six laps is refused by `_chosen_laps`, so the form
    says so and the seventh click is undone with a sentence instead of being silently dropped.

    `best` is the lap allowed to wear the ★ (`analysis.report.best_lap_number`, G25): before it was
    passed in, the mark was `entry["reference"]` **or** the only ticked lap, so a session whose only
    lap was an out-lap of the pits showed `1 ★`.

    The all-time best is one box of its own (G33), offered only while it is **another** lap: on the
    drive that holds it the lap is already in this list (G35c, `_pb_own_drive`), and offering both
    was two of the six places spent on one lap. There the lap itself wears the name instead — `4 ★ PB`
    (G39, the driver's decision 2026-12-02), so one box still says which lap is the all-time best.

    G44 (driver, 2026-12-02): the ideal lap is one more box, `ideal 1:42.013`, and it counts towards
    the six exactly as the PB's does (`_lapform_script`). It is offered only where the line can be
    drawn (`core.ideal_overlay.offer`), and it is never ticked when the page opens: the driver asked
    for it "unticked when the page opens", so `with_ideal` — and nothing else — ticks it.
    """
    boxes = []
    # G39: the lap of this drive that *is* the all-time best, if any (`_pb_own_drive`'s own answer)
    own_pb = _own_pb_lap(pb, folder, laps)
    for entry in laps:
        if entry.get("type") != "timed":
            continue
        if hide_invalid and not entry.get("valid"):
            continue                      # G13: the tick boxes follow the same filter
        number = entry.get("number")
        checked = " checked" if number in chosen else ""
        star = " ★" if best is not None and number == best else ""
        # G39: on the drive that holds the PB its lap says so, after the ★ the rest of the page puts
        # on it — "4 ★ PB", one box, the same number the replay names ("one dot on ★ PB lap 4")
        pb_mark = " PB" if own_pb is not None and number == own_pb else ""
        # G28: the chip says what every other page says, in one sentence taken from one place
        # (`laps.authority.lap_state`): the validity sentence when the lap is not valid, and — for a
        # lap the game *accepted* that the analysis believes hit something — `hit something, lap
        # still valid`. Printing the lap's `reason` here is what made a valid ★ lap read `crashed`.
        said = _lap_state(entry)
        suffix = f" <span class='muted'>{_esc(said)}</span>" if said else ""
        bad = "" if entry.get("valid", True) else " bad"
        boxes.append(
            f"<label class='lapbox{bad}'><input type='checkbox' name='laps' value='{number}'{checked} "
            f"data-session='{_esc(session_id)}' data-tab='{_esc(tab)}' data-lap='{lap if lap is not None else ''}'>"
            f" {number}{star}{pb_mark}{suffix}</label>"
        )
    if pb is not None and not _pb_own_drive(pb, folder, laps):
        # G33 (g)/(h), the driver's placement (2026-12-02): the all-time best is one more tick box,
        # drawn like a lap ("PB, 1 Dec"), and it counts towards the six like one.
        # G35c (rig, 2026-12-03): on the drive that holds the PB this box was the same lap twice —
        # `lap 4 ★` above it and `PB 7:21.171, 1 Dec 19:55` here. The lap already wears the ★ and the
        # Report already marks it `PB`, so the box is not offered there (`_pb_own_drive`).
        checked = " checked" if with_pb else ""
        boxes.append(
            f"<label class='lapbox pbbox'><input type='checkbox' name='withpb' value='1'{checked} "
            f"data-session='{_esc(session_id)}' data-tab='{_esc(tab)}' "
            f"data-lap='{lap if lap is not None else ''}' data-pb='1'> "
            f"{_esc(pb.label())}</label>")
    if ideal is not None:
        # G44: the ideal lap as one more line the driver can tick, drawn from the sectors the Report's
        # sentence adds up. Unticked unless `?withideal=1` asked for it, and one of the six places.
        from core.ideal_overlay import ideal_label

        checked = " checked" if with_ideal else ""
        boxes.append(
            f"<label class='lapbox idealbox'><input type='checkbox' name='withideal' value='1'{checked} "
            f"data-session='{_esc(session_id)}' data-tab='{_esc(tab)}' "
            f"data-lap='{lap if lap is not None else ''}' data-ideal='1'> "
            f"{_esc(ideal_label(ideal))}</label>")
    return ("<form id='lapform' class='lapbox-list'>" + "".join(boxes)
            + "<span class='muted lapmax'>up to 6 laps</span>"
            "<span id='lapnote' class='muted'></span></form>"
            "<script>" + _lapform_script() + "</script>")


def _lapform_script() -> str:
    """The lap ticks, for every tab: reload with `?laps=`, refuse a seventh, say why.

    G44: the ideal lap's box (`data-ideal`) counts towards the six exactly as the all-time best's
    does, and a reload keeps it ticked when it was — `&withideal=1` travels with `&laps=` so ticking
    a lap never silently drops the ideal line the driver asked to see.
    """
    return r"""
(function () {
  const form = document.getElementById('lapform');
  if (!form) return;
  const note = document.getElementById('lapnote');
  const MAX = 6;
  form.addEventListener('change', (event) => {
    const boxes = [...form.querySelectorAll('input')];
    const pbBox = boxes.find((box) => box.dataset.pb);
    const idealBox = boxes.find((box) => box.dataset.ideal);
    // G33/G44: the all-time best and the ideal lap count towards the six, as the driver decided
    const picked = boxes.filter((box) => box.checked && !box.dataset.pb && !box.dataset.ideal);
    const flagged = (pbBox && pbBox.checked ? 1 : 0) + (idealBox && idealBox.checked ? 1 : 0);
    if (picked.length + flagged > MAX) {
      if (event.target) event.target.checked = false;
      if (note) note.textContent = ' — ' + MAX + ' laps is the maximum: untick one first';
      return;
    }
    const first = boxes[0];
    if (!first) return;
    const withpb = pbBox && pbBox.checked ? '&withpb=1' : '';
    const withideal = idealBox && idealBox.checked ? '&withideal=1' : '';
    location.href = '/session/' + first.dataset.session + '?laps=' +
                    picked.map((box) => box.value).join(',') + '&tab=' + first.dataset.tab +
                    withpb + withideal;
  });
})();
"""


def _interaction_js() -> str:
    """The one zoom/pan engine both dynamic tabs share (G5f): wheel, box, pan, middle button,
    pinch, double-click — the drivers's full list, on top of the charts as they are."""
    return r"""
// G14: the corner buttons fold away behind one button, and the choice is remembered
(function () {
  const button = document.getElementById('cornerfold');
  const box = document.getElementById('cornerbtns');
  if (!button || !box) return;
  const key = 'simcoach.fold.' + (button.dataset.name || 'corners');
  const count = button.dataset.count || '0';
  function apply(open) {
    box.hidden = !open;
    button.textContent = 'Corners (' + count + ') ' + (open ? '\u25be' : '\u25b8');
    try { localStorage.setItem(key, open ? '1' : '0'); } catch (error) {}
  }
  let stored = '0';
  try { stored = localStorage.getItem(key) || '0'; } catch (error) {}
  apply(stored === '1');
  button.addEventListener('click', () => apply(box.hidden));
})();
// ---- G5f: one zoom/pan engine for the distance charts and the 2-D map -------------------------
// Wheel zooms around the pointer, shift-drag draws a zoom box, drag pans (map) or draws a box
// (graphs), the middle button pans only while the pointer is over the plot — so the browser's own
// autoscroll keeps working everywhere else on the page — two fingers pinch, double-click resets.
function ZoomPan(host, handlers) {
  const state = {box: null, pan: null, down: null, pinch: null, pointers: new Map()};
  function local(event) {
    const rect = host.getBoundingClientRect();
    return {x: event.clientX - rect.left, y: event.clientY - rect.top,
            w: Math.max(rect.width, 1), h: Math.max(rect.height, 1)};
  }
  function clearBox() {
    if (state.box && state.box.node && state.box.node.parentNode) state.box.node.remove();
    state.box = null;
  }
  host.addEventListener('wheel', (event) => {
    event.preventDefault();
    const at = local(event);
    handlers.zoomAt(event.deltaY > 0 ? 1.18 : 1 / 1.18, at.x / at.w, at.y / at.h);
  }, {passive: false});
  host.addEventListener('mousedown', (event) => {
    const at = local(event);
    if (event.button === 1) {
      event.preventDefault();                       // no autoscroll while the pointer is on the plot
      state.pan = {clientX: event.clientX, clientY: event.clientY};
      host.classList.add('grabbing');
      return;
    }
    if (event.button !== 0) return;
    if (handlers.wantsBox && handlers.wantsBox(event)) {
      const node = document.createElement('div');
      node.className = 'zoombox';
      node.style.left = at.x + 'px'; node.style.top = at.y + 'px';
      node.style.width = '0px'; node.style.height = '0px';
      host.appendChild(node);
      state.box = {x0: at.x, y0: at.y, node: node};
      event.preventDefault();
      return;
    }
    if (handlers.dragPans) {
      state.pan = {clientX: event.clientX, clientY: event.clientY};
      host.classList.add('grabbing');
      return;
    }
    state.down = {x: at.x, y: at.y, clientX: event.clientX, clientY: event.clientY, moved: false};
  });
  window.addEventListener('mousemove', (event) => {
    if (state.pan) {
      handlers.panBy(event.clientX - state.pan.clientX, event.clientY - state.pan.clientY);
      state.pan = {clientX: event.clientX, clientY: event.clientY};
      return;
    }
    if (state.box) {
      const at = local(event);
      const left = Math.min(at.x, state.box.x0), top = Math.min(at.y, state.box.y0);
      state.box.node.style.left = left + 'px'; state.box.node.style.top = top + 'px';
      state.box.node.style.width = Math.abs(at.x - state.box.x0) + 'px';
      state.box.node.style.height = Math.abs(at.y - state.box.y0) + 'px';
      return;
    }
    if (state.down) {
      const at = local(event);
      if (Math.abs(at.x - state.down.x) > 3 || Math.abs(at.y - state.down.y) > 3) state.down.moved = true;
    }
  });
  window.addEventListener('mouseup', (event) => {
    if (state.pan) {
      state.pan = null;
      host.classList.remove('grabbing');
      return;
    }
    if (state.box) {
      const at = local(event);
      const x0 = Math.min(at.x, state.box.x0), x1 = Math.max(at.x, state.box.x0);
      const y0 = Math.min(at.y, state.box.y0), y1 = Math.max(at.y, state.box.y0);
      const w = host.getBoundingClientRect().width || 1, h = host.getBoundingClientRect().height || 1;
      clearBox();
      if (x1 - x0 > 8 && (y1 - y0 > 8 || handlers.oneDimensional)) {
        handlers.boxZoom(x0 / w, y0 / h, x1 / w, y1 / h);
      }
      return;
    }
    if (state.down) {
      const down = state.down;
      state.down = null;
      if (!down.moved && handlers.click) handlers.click(down.x, down.y);
    }
  });
  host.addEventListener('auxclick', (event) => {
    if (event.button === 1) event.preventDefault();   // a middle click never opens a link here
  });
  host.addEventListener('dblclick', (event) => {
    event.preventDefault();
    handlers.reset();
  });
  // touch: one finger pans, two fingers pinch and pan together
  host.addEventListener('touchstart', (event) => {
    for (const touch of event.changedTouches) state.pointers.set(touch.identifier, touch);
    if (state.pointers.size === 2) {
      const [a, b] = [...state.pointers.values()];
      state.pinch = {distance: Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY),
                     cx: (a.clientX + b.clientX) / 2, cy: (a.clientY + b.clientY) / 2};
    }
  }, {passive: true});
  host.addEventListener('touchmove', (event) => {
    if (state.pointers.size === 1 && !state.pinch) {
      const touch = event.changedTouches[0];
      const before = state.pointers.get(touch.identifier);
      state.pointers.set(touch.identifier, touch);
      if (before) handlers.panBy(touch.clientX - before.clientX, touch.clientY - before.clientY);
      event.preventDefault();
      return;
    }
    for (const touch of event.changedTouches) state.pointers.set(touch.identifier, touch);
    if (state.pointers.size === 2 && state.pinch) {
      const [a, b] = [...state.pointers.values()];
      const distance = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
      const cx = (a.clientX + b.clientX) / 2, cy = (a.clientY + b.clientY) / 2;
      const rect = host.getBoundingClientRect();
      if (distance > 0 && state.pinch.distance > 0) {
        handlers.zoomAt(state.pinch.distance / distance, (cx - rect.left) / Math.max(rect.width, 1),
                        (cy - rect.top) / Math.max(rect.height, 1));
      }
      handlers.panBy(cx - state.pinch.cx, cy - state.pinch.cy);
      state.pinch = {distance: distance, cx: cx, cy: cy};
      event.preventDefault();
    }
  }, {passive: false});
  host.addEventListener('touchend', (event) => {
    for (const touch of event.changedTouches) state.pointers.delete(touch.identifier);
    if (state.pointers.size < 2) state.pinch = null;
    // double-tap = back to the whole lap, the touch counterpart of double-click
    const touch = event.changedTouches[0];
    if (touch && state.pointers.size === 0) {
      const now = Date.now();
      if (state.tap && now - state.tap.when < 320 &&
          Math.abs(touch.clientX - state.tap.x) < 30 && Math.abs(touch.clientY - state.tap.y) < 30) {
        handlers.reset();
        state.tap = null;
      } else {
        state.tap = {when: now, x: touch.clientX, y: touch.clientY};
      }
    }
  }, {passive: true});
  return {clearBox: clearBox};
}
"""


def _cursor_js() -> str:
    """G21 item 3: one distance, shared by every surface of the page that can name one.

    The driver asked for a cursor that is **linked**: hovering a graph shows the same place on the
    track map and hovering the map moves the graph cursor, with a click pinning it and Escape (or a
    click elsewhere) letting it go. The two tabs are separate pages, so the piece that has to be
    shared is the *distance*: this holds it, draws every surface from it, and remembers the pinned
    distance per session (`simcoach.cursor.<session>`) so the map opens where the graph was left.

    It is a plain object on `window`, so the Graphs tab (`_GRAPH_JS`) and the Lines tab
    (`_lines_script`, and the gain map beside it) can both subscribe without knowing about each
    other. `off` in the motion switch stops the cursor *following* the pointer — that is the moving
    part; a click still shows the map where it was clicked, exactly as v0.3.10 did.
    """
    return r"""
window.simcoachCursor = window.simcoachCursor || (function () {
  const listeners = [];
  let distance = null, pinned = false;
  function key() {
    const match = location.pathname.match(/^\/session\/([^\/?#]+)/);
    return match ? 'simcoach.cursor.' + match[1] : null;
  }
  function allowed() {
    try { return window.simcoachMotionOn ? !!window.simcoachMotionOn('cursor', true) : true; }
    catch (error) { return false; }
  }
  function stored() {
    const name = key();
    if (!name) return null;
    try {
      const value = parseFloat(localStorage.getItem(name));
      return isFinite(value) ? value : null;
    } catch (error) { return null; }
  }
  function remember(value) {
    const name = key();
    if (!name || value === null || !isFinite(value)) return;
    try { localStorage.setItem(name, String(Math.round(value))); } catch (error) {}
  }
  function tell(from) {
    for (const fn of listeners) {
      try { fn(distance, from, pinned); } catch (error) {}
    }
  }
  return {
    state: function () { return {distance: distance, pinned: pinned}; },
    // the pinned distance of this session, if the driver left one: the map opens on it
    restore: function () { distance = stored(); return distance; },
    // a pointer moved: this is the part `off` takes away
    set: function (value, from) {
      if (value === null || !isFinite(value) || !allowed()) return;
      if (distance !== null && Math.abs(distance - value) < 0.05) return;
      distance = value; tell(from);
    },
    // a click: pinned, kept, and remembered even under `off` (a click is not the page moving)
    pin: function (value, from) {
      if (value !== null && isFinite(value)) distance = value;
      pinned = true;
      remember(distance);
      tell(from);
    },
    release: function () {
      if (!pinned) return;
      pinned = false;
      tell('release');
    },
    onChange: function (fn) {
      listeners.push(fn);
      return function () {
        const index = listeners.indexOf(fn);
        if (index >= 0) listeners.splice(index, 1);
      };
    }
  };
})();
"""


# ------------------------------------------------------------------------------------ the plotter
def _script(payload: dict[str, Any]) -> str:
    """The Graphs tab's script: six charts on one distance axis, one cursor, zoom by window.

    G21 item 7: the charts are drawn whole — that is the still page, and the page under `calm`,
    `off` or reduced motion — and the first drawing of the page is then *replayed* as an entrance, the
    traces laid down from left to right in about a second (`traceIntro` in `_GRAPH_JS`). The replay is
    the zoom's own attributes put back on its last frame, so what the driver reads when it ends is the
    drawing this tab has always made, and no later drawing (a zoom, a hidden lap) is animated.
    """
    data = _in_script(payload, allow_nan=False)
    return (_interaction_js() + _cursor_js() + _GRAPH_JS
            .replace("__DATA__", data)
            .replace("__COLOURS__", json.dumps(list(COLOURS))))


_GRAPH_JS = r"""
const DATA = __DATA__;
const COLOURS = __COLOURS__;
const NS = 'http://www.w3.org/2000/svg';
const state = {from: DATA.from_m, to: DATA.to_m, hidden: new Set()};
// G21 item 7: the trace of every line the drawing laid down, in drawing order. `renderCharts`
// empties it, so it only ever holds the picture that is on screen; nothing draws from it.
const traces = [];

function css(name, fallback) {
  // G11: the charts are drawn in JS, so their grid, axis and cursor colours come from the theme
  try {
    const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return value || fallback;
  } catch (error) { return fallback; }
}
function el(tag, attrs) {
  const node = document.createElementNS(NS, tag);
  for (const [name, value] of Object.entries(attrs || {})) node.setAttribute(name, value);
  return node;
}
function nearestIndex(dists, d) {
  // the sample closest to `d`, by binary search: a 1,500-point lap is asked 6 times per cursor move
  if (!dists || !dists.length) return -1;
  if (d <= dists[0]) return 0;
  if (d >= dists[dists.length - 1]) return dists.length - 1;
  let lo = 0, hi = dists.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (dists[mid] <= d) lo = mid; else hi = mid;
  }
  return (d - dists[lo] <= dists[hi] - d) ? lo : hi;
}
function visible(d) { return d >= state.from - 1e-6 && d <= state.to + 1e-6; }
// G35c (rig, 2026-12-03): the all-time best is drawn as one more lap but it is not a lap of this
// drive — it keeps the number of its own drive (G33) and printing that number named a lap of *this*
// drive (the 15:47 drive's lap 4 is deleted). `serve_tabs.lap_name` writes the entry's `name`
// ("PB 7:21.171"); a plain lap is still `lap 4`.
function lapHtml(lap) { return String(lapName(lap)).replace(/&/g, '&amp;').replace(/</g, '&lt;')
                                     .replace(/>/g, '&gt;').replace(/"/g, '&quot;'); }
function lapName(lap) { return lap.friend ? (lap.name || "a friend's lap") :
  (lap.pb ? (lap.name || 'PB') : 'lap ' + lap.number); }
// G35c: a flagged lap of another drive carries its own `key` and keeps the number of its own
// drive; it is never this drive's reference, even when the two numbers are equal.
function isReferenceLap(lap) {
  return !lap.pb && !lap.friend && !DATA.reference_foreign && lap.number === DATA.reference;
}
// G38: a real neutral is a place on the lap, not a pixel — the mark's datum is the distance the
// recording says the car was out of gear at, so it lands on the same metre at every zoom.
function neutralMarks(lap) {
  const out = [];
  for (const neutral of (lap.neutrals || [])) {
    const d = Number(neutral.at_m);
    if (!isFinite(d)) continue;
    out.push({d: d, label: String(neutral.label || ''),
              from_m: Number(neutral.from_m), to_m: Number(neutral.to_m)});
  }
  return out;
}
const NEUTRAL_MARGIN_M = 5;      // one decimetre of rounding plus a sample's own width
function neutralAt(lap, distance) {
  for (const neutral of neutralMarks(lap)) {
    const low = Math.min(neutral.from_m, neutral.to_m) - NEUTRAL_MARGIN_M;
    const high = Math.max(neutral.from_m, neutral.to_m) + NEUTRAL_MARGIN_M;
    if (distance >= low && distance <= high) return neutral;
  }
  return null;
}
function seriesFor(lap, key, mode) {
  if (mode === 'delta') return [lap.delta_s];
  if (mode === 'dual') return [lap.channels.brake, lap.channels.throttle];
  if (mode === 'step') return [lap.channels.gear];
  return [lap.channels[key]];
}
function extentOf(lap, values) {
  let lo = Infinity, hi = -Infinity;
  for (let i = 0; i < values.length; i++) {
    const v = values[i];
    if (v === null || v === undefined || !isFinite(v)) continue;
    if (!visible(lap.distance_m[i])) continue;
    if (v < lo) lo = v;
    if (v > hi) hi = v;
  }
  if (!isFinite(lo)) return null;
  if (hi - lo < 1e-9) { lo -= 0.5; hi += 0.5; }
  return [lo, hi];
}
function xOf(distance, width, pad) {
  return pad + (distance - state.from) / Math.max(state.to - state.from, 1e-9) * (width - 2 * pad);
}
function drawChart(host, key, title, unit, mode) {
  const width = 980, pad = 8;
  const height = mode === 'delta' ? 96 : 84;
  const box = el('svg', {viewBox: `0 0 ${width} ${height}`, class: 'chart',
                         preserveAspectRatio: 'none', 'data-height': height});
  let lo = Infinity, hi = -Infinity;
  for (const lap of DATA.laps) {
    for (const values of seriesFor(lap, key, mode)) {
      const found = extentOf(lap, values);
      if (!found) continue;
      if (mode !== 'delta') { if (found[0] < lo) lo = found[0]; if (found[1] > hi) hi = found[1]; }
    }
  }
  if (mode === 'delta') {
    // the delta chart's zero is the reference: it must be on the axis, or "ahead" and "behind"
    // would look the same
    let m = 0.5;
    for (const lap of DATA.laps) {
      const ds = lap.delta_s || [];
      for (let i = 0; i < ds.length; i++) {
        const v = ds[i];
        if (v === null || v === undefined || !isFinite(v)) continue;
        if (!visible(lap.distance_m[i])) continue;
        m = Math.max(m, Math.abs(v));
      }
    }
    lo = -m; hi = m;
  }
  if (!isFinite(lo)) { lo = 0; hi = 1; }
  if (mode === 'dual' || mode === 'step') { lo = 0; hi = mode === 'dual' ? 1 : Math.max(hi, 1); }
  if (key === 'steering') { const m = Math.max(Math.abs(lo), Math.abs(hi), 0.05); lo = -m; hi = m; }
  const yOf = (v) => height - pad - (v - lo) / Math.max(hi - lo, 1e-9) * (height - 2 * pad);
  // G2b: gridlines with their value, so a height on the chart is a number a driver can read
  const step = niceStep(hi - lo, 3);
  for (let value = Math.ceil(lo / step) * step; value <= hi + 1e-9; value += step) {
    const y = yOf(value);
    if (y < pad + 2 || y > height - pad - 9) continue;
    box.appendChild(el('line', {x1: pad, x2: width - pad, y1: y, y2: y,
                                stroke: value === 0 ? css('--zero', '#d0d0d6') : css('--grid', '#f0f0f3'),
                                'stroke-width': 1}));
    const text = el('text', {x: pad + 2, y: y - 2, 'font-size': 9, fill: css('--axis', '#8a8a90')});
    text.textContent = formatAxis(value, key, mode);
    box.appendChild(text);
  }
  DATA.laps.forEach((lap, index) => {
    // G5e: a hidden lap draws nowhere — the PB entry is keyed on its own id, so a lap of another
    // drive that happens to share this drive's number is never hidden with it (G33)
    if (state.hidden.has(lap.key || lap.number)) return;
    const colour = COLOURS[index % COLOURS.length];
    const arrays = seriesFor(lap, key, mode);
    arrays.forEach((values, which) => {
      if (!values) return;
      if (mode === 'dual' && which === 1 && wideWindow()) return;   // throttle at 25 km is a block
      let path = '', pen = false, previous = null, band = '';
      for (let i = 0; i < lap.distance_m.length; i++) {
        const raw = values[i];
        if (raw === null || raw === undefined || !isFinite(raw) || !visible(lap.distance_m[i])) {
          pen = false; previous = null; continue;
        }
        const x = xOf(lap.distance_m[i], width, pad).toFixed(1);
        const y = yOf(raw).toFixed(1);
        if (mode === 'step' && pen && previous !== null && raw !== previous) {
          path += 'L' + x + ' ' + yOf(previous).toFixed(1) + ' ';
        }
        if (mode === 'dual' && which === 0) {          // the brake is a band: readable at 25 km
          if (!band) band = 'M' + x + ' ' + yOf(0).toFixed(1) + ' L' + x + ' ' + y + ' ';
          else band += 'L' + x + ' ' + y + ' ';
        }
        path += (pen ? 'L' : 'M') + x + ' ' + y + ' ';
        pen = true; previous = raw;
      }
      if (!path) return;
      if (band) {
        box.appendChild(el('path', {d: band + 'L' + (width - pad) + ' ' + yOf(0).toFixed(1) + ' Z',
                                    fill: colour, opacity: 0.22, stroke: 'none'}));
      }
      const dashed = mode === 'dual' && which === 1;         // throttle dashed, brake solid
      const trace = el('path', {d: path, fill: 'none', stroke: colour,
                                'stroke-width': dashed ? 1.1 : 1.5,
                                'stroke-dasharray': dashed ? '4 3' : '',
                                'vector-effect': 'non-scaling-stroke'});
      box.appendChild(trace);
      traces.push(trace);                                    // G21 item 7: the entrance draws these
    });
    if (mode === 'dual') {
      // G2 graph 3: where the driver put the brake down. A tick at every brake onset, so late
      // braking is a position on the chart and not a guess.
      const brake = lap.channels.brake || [];
      for (let i = 1; i < brake.length; i++) {
        const now = brake[i], before = brake[i - 1];
        if (now === null || before === null || before === undefined || now === undefined) continue;
        if (before < 0.02 && now >= 0.02 && visible(lap.distance_m[i])) {
          const x = xOf(lap.distance_m[i], width, pad);
          box.appendChild(el('line', {x1: x.toFixed(1), x2: x.toFixed(1), y1: height - 6,
                                      y2: height, stroke: colour, 'stroke-width': 1,
                                      opacity: 0.7}));
        }
      }
    }
    if (mode === 'step') {
      // G38: the gear chart's zeros are the shift cut, and the rule in `analysis/gears.py` has
      // already turned those into steps. What is left at zero is a real neutral: one dashed mark at
      // the distance it began, at every zoom, and the hover box names it.
      for (const mark of neutralMarks(lap)) {
        if (!visible(mark.d)) continue;
        const x = xOf(mark.d, width, pad).toFixed(1);
        box.appendChild(el('line', {x1: x, x2: x, y1: pad, y2: height - pad - 2, stroke: colour,
                                    'stroke-width': 1, 'stroke-dasharray': '3 2', opacity: 0.85,
                                    class: 'neutral'}));
      }
    }
  });
  const caption = document.createElement('div');
  caption.className = 'chart-title';
  caption.textContent = title + (unit ? ' (' + unit + ')' : '')
    + (mode === 'dual' && wideWindow() ? ' — brake only at this zoom; zoom in for throttle' : '');
  host.appendChild(caption);
  host.appendChild(box);
  return box;
}
function wideWindow() { return (state.to - state.from) > 5000; }
function niceStep(range, count) {
  const rough = Math.max(range / Math.max(count, 1), 1e-9);
  const power = Math.pow(10, Math.floor(Math.log10(rough)));
  for (const multiple of [1, 2, 5, 10]) if (rough <= multiple * power) return multiple * power;
  return 10 * power;
}
function formatAxis(value, key, mode) {
  if (mode === 'delta') return (value >= 0 ? '+' : '') + value.toFixed(1) + ' s';
  if (key === 'speed_kmh') return Math.round(value) + ' km/h';
  if (mode === 'dual') return Math.round(value * 100) + '%';
  if (mode === 'step' || key === 'gear') return String(Math.round(value));
  if (key === 'rpm') return (value / 1000).toFixed(1) + 'k rpm';
  if (key === 'steering') return value.toFixed(2);
  return String(Math.round(value));
}
// G2b: the distance scale under the charts, and the corner names along it, both following the zoom
function axisLeft(distance) {
  // the charts keep an 8 px pad inside a 980-unit viewBox; the labels must sit on the same scale
  const from = state.from, to = state.to;
  const fraction = (distance - from) / Math.max(to - from, 1e-9);
  return (8 + Math.max(0, Math.min(1, fraction)) * 964) / 980 * 100;
}
function drawDistanceAxis() {
  const host = document.getElementById('axisnames');
  if (!host) return;
  host.innerHTML = '';
  const from = state.from, to = state.to;
  const span = Math.max(to - from, 1);
  const step = niceStep(span, 6);
  const metres = span < 2000;
  for (let d = Math.ceil(from / step) * step; d <= to; d += step) {
    if (d < from) continue;
    const node = document.createElement('span');
    node.style.left = axisLeft(d).toFixed(2) + '%';
    node.textContent = metres ? Math.round(d) + ' m'
                              : (d / 1000).toFixed(d % 1000 === 0 ? 0 : 1) + ' km';
    host.appendChild(node);
  }
  // rig L11 (driver 2026-11-30): the names stand vertical, like the time-lost bar labels, so a long
  // name never runs into its neighbour; a name too long for the strip ends in … (CSS), and the
  // full name is in the tooltip. Two names closer than one text line apart cannot both stand:
  // the second waits for the zoom.
  host.classList.add('vertical');
  const lineWidth = 13;  // px one vertical name needs, at the strip's .68rem font
  const minGap = 100 * lineWidth / Math.max(host.clientWidth || 980, 1);
  let lastLeft = -100;
  for (const corner of (DATA.corners || [])) {
    if (corner.d < from || corner.d > to) continue;
    const left = axisLeft(corner.d);
    if (left - lastLeft < minGap) continue;
    lastLeft = left;
    const node = document.createElement('span');
    node.className = 'cn';
    node.style.left = left.toFixed(2) + '%';
    node.title = corner.label + ' at ' + Math.round(corner.d) + ' m';
    node.textContent = corner.label;
    host.appendChild(node);
  }
}
// G21 item 7: the traces draw from the left, once, in about a second. The charts are drawn whole —
// that is the still page, and the page under `calm`, `off` or reduced motion; this only *replays*
// that first drawing as an entrance, every trace laid down from its first sample to its last, so the
// picture arrives left to right. Nothing about the drawing changes: the two attributes it borrows
// are put back exactly as the drawing wrote them on the last frame, and a second drawing — a zoom, a
// hidden lap, a theme — is never animated. A browser that cannot measure the lines keeps the
// drawing it made, and one that watches the page hidden gets no frame at all.
const traceIntro = (function () {
  const MS = 950;
  let frame = null, token = 0;
  function ask() {
    try { return !window.simcoachMotionOn || !!window.simcoachMotionOn('traces', false); }
    catch (error) { return false; }
  }
  function cancel() {
    token += 1;
    if (frame !== null && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(frame);
    frame = null;
  }
  function start(paths) {
    cancel();
    if (!paths.length || typeof requestAnimationFrame !== 'function' || document.hidden) return;
    if (!ask()) return;
    const marks = [];
    for (const node of paths) {
      let length = 0;
      try { length = node.getTotalLength ? node.getTotalLength() : 0; } catch (error) { length = 0; }
      if (!(length > 0)) return;            // nothing to measure the line with: draw it as it is
      marks.push({node: node, length: length, dash: node.getAttribute('stroke-dasharray')});
    }
    for (const mark of marks) {
      mark.node.setAttribute('stroke-dasharray', mark.length.toFixed(1) + ' ' + mark.length.toFixed(1));
      mark.node.setAttribute('stroke-dashoffset', mark.length.toFixed(1));
    }
    const mine = token;
    let began = null;
    function back() {
      for (const mark of marks) {
        if (mark.dash === null || mark.dash === undefined) mark.node.removeAttribute('stroke-dasharray');
        else mark.node.setAttribute('stroke-dasharray', mark.dash);
        mark.node.removeAttribute('stroke-dashoffset');
      }
    }
    function step(now) {
      if (token !== mine) return;
      const at = typeof now === 'number' ? now : Date.now();
      if (began === null) began = at;
      const gone = Math.min(1, Math.max(0, (at - began) / MS));
      if (gone >= 1) { frame = null; back(); return; }
      const shown = 1 - (1 - gone) * (1 - gone);
      for (const mark of marks) {
        mark.node.setAttribute('stroke-dashoffset', (mark.length * (1 - shown)).toFixed(1));
      }
      frame = requestAnimationFrame(step);
    }
    frame = requestAnimationFrame(step);
  }
  return {start: start, cancel: cancel};
})();
function renderCharts() {
  const host = document.getElementById('charts');
  if (!host) return;
  traceIntro.cancel();                     // a second drawing is the page as it is, never an entrance
  traces.length = 0;
  host.innerHTML = '';
  for (const [key, title, unit, mode] of DATA.charts) {
    const div = document.createElement('div');
    div.className = 'chart-box';
    div.dataset.chart = key;
    host.appendChild(div);
    drawChart(div, key, title, unit, mode);
  }
  document.getElementById('zoominfo').textContent =
    Math.round(state.from) + '–' + Math.round(state.to) + ' m';
  drawDistanceAxis();
  drawCursor(lastFraction);
}
let lastFraction = 0.5;
function drawCursor(fraction) {
  lastFraction = fraction;
  for (const chart of document.querySelectorAll('.chart-box')) {
    const old = chart.querySelector('.cursor');
    if (old) old.remove();
    const box = chart.querySelector('svg');
    if (!box) continue;
    const width = 980, height = Number(box.getAttribute('data-height')) || 96;
    box.appendChild(el('line', {x1: width * fraction, x2: width * fraction, y1: 0, y2: height,
                                stroke: css('--cursor', '#111'), 'stroke-width': 1, class: 'cursor',
                                opacity: .55}));
  }
  const readout = document.getElementById('readout');
  if (!readout) return;
  const distance = state.from + fraction * (state.to - state.from);
  const parts = [`<b>${Math.round(distance)} m</b>`];
  for (const lap of DATA.laps) {
    const index = nearestIndex(lap.distance_m, distance);
    if (index < 0) continue;
    const speed = (lap.channels.speed_kmh || [])[index];
    const delta = (lap.delta_s || [])[index];
    const bits = [];
    // G35c: the reference's delta is zero by definition (it is measured against itself); a PB that
    // happens to carry the reference's number is another lap and its delta is real.
    const isReference = isReferenceLap(lap);
    if (delta !== null && delta !== undefined && isFinite(delta) && !isReference) {
      bits.push((delta >= 0 ? '+' : '') + delta.toFixed(2) + ' s');
    }
    if (speed !== null && speed !== undefined && isFinite(speed)) bits.push(Math.round(speed) + ' km/h');
    const star = (!lap.pb && !lap.friend && lap.number === DATA.best) ? ' ★' : '';
    parts.push(`<span style="color:${COLOURS[DATA.laps.indexOf(lap) % COLOURS.length]}">` +
               `${lapHtml(lap)}${star}</span> ${bits.join(' · ')}`);
  }
  readout.innerHTML = parts.join(' &nbsp;·&nbsp; ');
}
function totalSpan() { return Math.max(DATA.to_m - DATA.from_m, 1); }
function setWindow(from, to) {
  const total = totalSpan();
  let span = Math.max(Math.min(to - from, total), total / 500);
  from = Math.max(DATA.from_m, Math.min(from, DATA.to_m - span));
  state.from = from;
  state.to = from + span;
  renderCharts();
  const slider = document.getElementById('zoomslider');
  if (slider) {
    // log scale: 0 = whole lap, 100 = the tightest zoom
    const ratio = span / total;
    slider.value = String(Math.round((Math.log(1 / ratio) / Math.log(500)) * 100));
  }
}
function zoomAt(factor, fx) {
  const span = state.to - state.from;
  const anchor = state.from + fx * span;
  const next = span / factor;
  setWindow(anchor - fx * next, anchor - fx * next + next);
}
function boxZoom(x0, x1) {
  const span = state.to - state.from;
  setWindow(state.from + x0 * span, state.from + x1 * span);
}
function panBy(dxPixels) {
  const host = document.getElementById('bothost');
  const width = host ? (host.getBoundingClientRect().width || 1) : 1;
  const shift = -dxPixels / width * (state.to - state.from);
  setWindow(state.from + shift, state.to + shift);
}
function resetView() { setWindow(DATA.from_m, DATA.to_m); }

// G5e: the hover tooltip — every lap's values at the cursor, next to the cursor
function lapValueAt(lap, distance, key) {
  const index = nearestIndex(lap.distance_m, distance);
  if (index < 0) return null;
  const value = (lap.channels[key] || [])[index];
  return value === undefined || value === null || !isFinite(value) ? null : value;
}
function showTooltip(clientX, clientY, distance) {
  const tip = document.getElementById('tooltip');
  const host = document.getElementById('bothost');
  if (!tip || !host) return;
  const rows = DATA.laps.filter((lap) => !state.hidden.has(lap.key || lap.number)).map((lap) => {
    const bits = [];
    const speed = lapValueAt(lap, distance, 'speed_kmh');
    const brake = lapValueAt(lap, distance, 'brake');
    const throttle = lapValueAt(lap, distance, 'throttle');
    const gear = lapValueAt(lap, distance, 'gear');
    const rpm = lapValueAt(lap, distance, 'rpm');
    const index = nearestIndex(lap.distance_m, distance);
    const delta = index >= 0 ? (lap.delta_s || [])[index] : null;
    // G35c: a PB carrying the reference's number is not the reference — its delta is a measurement.
    const isReference = isReferenceLap(lap);
    if (delta !== null && delta !== undefined && isFinite(delta) && !isReference) {
      bits.push((delta >= 0 ? '+' : '') + delta.toFixed(2) + ' s');
    }
    if (speed !== null) bits.push(Math.round(speed) + ' km/h');
    if (brake !== null && brake > 0.02) bits.push('brake ' + Math.round(brake * 100) + '%');
    if (throttle !== null) bits.push('thr ' + Math.round(throttle * 100) + '%');
    if (gear !== null) bits.push('g' + Math.round(gear));
    // G38: the car was out of gear here, and for how long — the mark on the chart has a name
    const neutral = neutralAt(lap, distance);
    if (neutral && neutral.label) bits.push(neutral.label);
    if (rpm !== null) bits.push(Math.round(rpm) + ' rpm');
    const star = (!lap.pb && !lap.friend && lap.number === DATA.best) ? ' ★' : '';
    return '<div><span style="color:' + COLOURS[DATA.laps.indexOf(lap) % COLOURS.length] + '">' +
           lapHtml(lap) + star + '</span> ' + bits.join(' · ') + '</div>';
  });
  const rect = host.getBoundingClientRect();
  tip.innerHTML = '<div class="muted">' + Math.round(distance) + ' m</div>' + rows.join('');
  tip.style.display = 'block';
  // G12 (driver's decision): the box keeps out of the way of the curve being looked at, and where it
  // overlaps another it is ~85 % opaque with no blur. LOCAL FIX L80: the side used to come from the
  // reference lap's own time gap, which is zero everywhere, so the box always stood above the cursor
  // and on top of the chart. It now stands clear of the whole chart under the cursor: above that
  // chart, or below it when there is no room above.
  const height = tip.getBoundingClientRect().height || 110;
  const width = tip.getBoundingClientRect().width || 240;
  const left = clientX - rect.left + 16;
  const flipLeft = left + width > rect.width;
  tip.style.left = Math.max(0, Math.min(rect.width - width, flipLeft ? clientX - rect.left - width - 16 : left)) + 'px';
  let chart = null, nearest = Infinity;
  for (const svg of host.querySelectorAll('svg.chart')) {
    const box = svg.getBoundingClientRect();
    const off = clientY < box.top ? box.top - clientY : (clientY > box.bottom ? clientY - box.bottom : 0);
    if (off < nearest) { nearest = off; chart = box; }
  }
  const above = (chart ? chart.top : clientY) - rect.top - height - 4;
  const below = (chart ? chart.bottom : clientY) - rect.top + 4;
  tip.style.top = (above >= 0 ? above : below) + 'px';
}
function hideTooltip() {
  const tip = document.getElementById('tooltip');
  if (tip) tip.style.display = 'none';
}

// G5d, G21 item 3: the pop-up mini map — click a point on a chart and see where it is on the
// circuit. It is this tab's second surface for the linked cursor: once pinned it stays where it is,
// the chart cursor moves the dot along the line, and the pointer over the map moves the chart
// cursor. Nothing here reloads the page: one distance, two drawings of it.
const MAPBOX = {width: 190, height: 130};
function mapFrame() {
  const map = DATA.map;
  if (!map || !map.x || map.x.length <= 2) return null;
  let x0 = Infinity, x1 = -Infinity, z0 = Infinity, z1 = -Infinity;
  for (let i = 0; i < map.x.length; i++) {
    const x = map.x[i], z = map.z[i];
    if (x === null || z === null) continue;
    if (x < x0) x0 = x; if (x > x1) x1 = x;
    if (z < z0) z0 = z; if (z > z1) z1 = z;
  }
  if (!isFinite(x0)) return null;
  const pad = 10;
  const scale = Math.min((MAPBOX.width - 2 * pad) / Math.max(x1 - x0, 1),
                         (MAPBOX.height - 2 * pad) / Math.max(z1 - z0, 1));
  return {map: map, scale: scale,
          ox: (MAPBOX.width - (x1 - x0) * scale) / 2 - x0 * scale,
          oy: (MAPBOX.height - (z1 - z0) * scale) / 2 - z0 * scale};
}
function sampleNear(dists, distance) {
  let best = -1, bestGap = Infinity;
  for (let i = 0; i < dists.length; i++) {
    const gap = Math.abs(dists[i] - distance);
    if (gap < bestGap) { bestGap = gap; best = i; }
  }
  return best;
}
function mapPointAt(frame, distance) {
  const index = sampleNear(frame.map.distance || [], distance);
  if (index < 0) return null;
  const x = frame.map.x[index], z = frame.map.z[index];
  if (x === null || z === null) return null;
  return {x: frame.ox + x * frame.scale, y: frame.oy + z * frame.scale, index: index};
}
function mapDistanceAt(frame, px, py) {
  // the pointer back into the circuit's own metres, then the nearest sample of the line
  const x = (px - frame.ox) / frame.scale, z = (py - frame.oy) / frame.scale;
  const map = frame.map;
  let best = -1, bestD = Infinity;
  for (let i = 0; i < map.x.length; i++) {
    const sx = map.x[i], sz = map.z[i];
    if (sx === null || sz === null) continue;
    const gap = (sx - x) * (sx - x) + (sz - z) * (sz - z);
    if (gap < bestD) { bestD = gap; best = i; }
  }
  return best < 0 ? null : map.distance[best];
}
// LOCAL FIX L14 (rig 2026-12-01): v0.3.11 dropped this helper but drawMiniMap still calls it, so a click
// on a chart threw "cornerAt is not defined" and the pop-up map never opened. Restored from v0.3.10.
function cornerAt(distance) {
  let best = null, bestGap = Infinity;
  for (const corner of (DATA.corners || [])) {
    const gap = Math.abs(corner.d - distance);
    if (gap < bestGap) { bestGap = gap; best = corner; }
  }
  return bestGap <= 300 ? best : null;
}
function drawMiniMap(distance) {
  const pop = document.getElementById('minimap');
  if (!pop) return;
  pop.innerHTML = '';
  const title = document.createElement('div');
  title.className = 'minimap-title';
  const corner = cornerAt(distance);
  title.textContent = Math.round(distance) + ' m' + (corner ? ' \u2014 ' + corner.label : '');
  const box = el('svg', {viewBox: '0 0 ' + MAPBOX.width + ' ' + MAPBOX.height, class: 'minimap-svg'});
  const frame = mapFrame();
  if (frame) {
    let path = '', pen = false;
    for (let i = 0; i < frame.map.x.length; i++) {
      const x = frame.map.x[i], z = frame.map.z[i];
      if (x === null || z === null) { pen = false; continue; }
      path += (pen ? 'L' : 'M') + (frame.ox + x * frame.scale).toFixed(1) + ' ' +
              (frame.oy + z * frame.scale).toFixed(1) + ' ';
      pen = true;
    }
    box.appendChild(el('path', {d: path, fill: 'none', stroke: css('--map', '#c8c8cc'),
                                'stroke-width': 1.4}));
    const point = mapPointAt(frame, distance);
    if (point) {
      box.appendChild(el('circle', {cx: point.x, cy: point.y, r: 4.5, fill: '#b91c1c',
                                    class: 'mapdot'}));
    }
  } else {
    // no x/z (SimHub) — the straight strip with the marks on it, as v0.3.10 drew it
    const height = MAPBOX.height;
    box.appendChild(el('path', {d: 'M10 ' + (height / 2) + ' L' + (MAPBOX.width - 10) + ' ' + (height / 2),
                                fill: 'none', stroke: css('--map', '#c8c8cc'), 'stroke-width': 2}));
    const span = Math.max(DATA.to_m - DATA.from_m, 1);
    for (const item of (DATA.corners || [])) {
      const left = 10 + (item.d / span) * (MAPBOX.width - 20);
      if (left < 8 || left > MAPBOX.width - 8) continue;
      box.appendChild(el('line', {x1: left, x2: left, y1: height / 2 - 4, y2: height / 2 + 4,
                                  stroke: css('--grid', '#e6e6ea')}));
    }
    const left = 10 + Math.min(1, Math.max(0, (distance - DATA.from_m) / span)) * (MAPBOX.width - 20);
    box.appendChild(el('circle', {cx: left, cy: height / 2, r: 4.5, fill: '#b91c1c', class: 'mapdot'}));
  }
  pop.appendChild(title);
  pop.appendChild(box);
}
function showMiniMap(clientX, clientY, distance) {
  const pop = document.getElementById('minimap');
  const host = document.getElementById('bothost');
  if (!pop || !host) return;
  drawMiniMap(distance);
  const pinned = !!(window.simcoachCursor && simcoachCursor.state().pinned);
  pop.classList.toggle('pinned', pinned);
  if (pinned) pop.setAttribute('title', 'the cursor is pinned: Escape, or a click away, lets it go');
  else pop.removeAttribute('title');
  const rect = host.getBoundingClientRect();
  if (!pinned || pop.style.display !== 'block') {      // a pinned map keeps the place it was put
    pop.style.left = Math.min(rect.width - MAPBOX.width - 20,
                              Math.max(0, clientX - rect.left + 18)) + 'px';
    pop.style.top = Math.min(rect.height - MAPBOX.height - 30,
                             Math.max(0, clientY - rect.top + 18)) + 'px';
  }
  pop.style.display = 'block';
}
function hideMiniMap(force) {
  if (!force && window.simcoachCursor && simcoachCursor.state().pinned) return;
  const pop = document.getElementById('minimap');
  if (pop) { pop.style.display = 'none'; pop.classList.remove('pinned'); }
}
// G21 item 3: the one cursor. The charts publish the distance under the pointer, the map draws it;
// when the pointer is on the map it publishes and the charts follow. `release` puts it away.
function fractionOf(distance) {
  return Math.max(0, Math.min(1, (distance - state.from) / Math.max(state.to - state.from, 1e-9)));
}
if (window.simcoachCursor) {
  simcoachCursor.onChange((distance, from, pinned) => {
    if (from === 'release') { hideMiniMap(true); return; }
    if (distance === null || distance === undefined) return;
    if (from === 'map') {
      drawCursor(fractionOf(distance));
      return;
    }
    const pop = document.getElementById('minimap');
    if (pinned && pop && pop.style.display === 'block') drawMiniMap(distance);
  });
}

document.addEventListener('themechange', () => renderCharts());
document.addEventListener('DOMContentLoaded', () => {
  // G21 item 3: where the driver left the cursor on this session, if the driver pinned one there
  if (window.simcoachCursor) {
    const restored = simcoachCursor.restore();
    if (restored !== null && restored >= DATA.from_m && restored <= DATA.to_m) lastFraction = fractionOf(restored);
  }
  renderCharts();
  traceIntro.start(traces);                // G21 item 7: once, on the page's first drawing only
  // ...and the other way round: the pointer over the pinned map moves the chart cursor
  const popup = document.getElementById('minimap');
  if (popup) {
    popup.addEventListener('mousemove', (event) => {
      if (!window.simcoachCursor || !simcoachCursor.state().pinned) return;
      const frame = mapFrame();
      const box = popup.querySelector('svg');
      if (!frame || !box) return;
      const at = box.getBoundingClientRect();
      const sx = (event.clientX - at.left) / Math.max(at.width, 1) * MAPBOX.width;
      const sy = (event.clientY - at.top) / Math.max(at.height, 1) * MAPBOX.height;
      const distance = mapDistanceAt(frame, sx, sy);
      if (distance !== null && distance !== undefined) simcoachCursor.set(distance, 'map');
    });
  }
  if (window.simcoachCursor) {
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') simcoachCursor.release();
    });
    document.addEventListener('click', (event) => {
      if (!simcoachCursor.state().pinned) return;
      const inside = (node) => node && node.contains && node.contains(event.target);
      if (inside(document.getElementById('bothost')) || inside(document.getElementById('minimap'))) return;
      simcoachCursor.release();
    });
  }
  const host = document.getElementById('bothost');
  if (host) {
    ZoomPan(host, {
      oneDimensional: true,
      zoomAt: (factor, fx) => { hideMiniMap(); zoomAt(factor, fx); },
      boxZoom: (x0, y0, x1, y1) => { hideMiniMap(); boxZoom(x0, x1); },
      panBy: (dx) => panBy(dx),
      reset: () => { hideMiniMap(); resetView(); },
      click: (x, y) => {
        const svg = host.querySelector('svg.chart');
        if (!svg) return;
        const rect = svg.getBoundingClientRect();
        const localX = (x - (rect.left - host.getBoundingClientRect().left)) / Math.max(rect.width, 1);
        const distance = state.from + Math.min(1, Math.max(0, localX)) * (state.to - state.from);
        // G21 item 3: a click pins the cursor, and the map stays until Escape or a click away
        if (window.simcoachCursor) simcoachCursor.pin(distance, 'chart');
        showMiniMap(x, y, distance);
      }
    });
    host.addEventListener('mousemove', (event) => {
      // G21 item 3: a pinned map sits inside this host, and the pointer on it is the map's business,
      // not the charts' — otherwise the two would overwrite each other on every move
      const popup = document.getElementById('minimap');
      if (popup && popup.classList.contains('pinned') && popup.contains(event.target)) return;
      const svg = host.querySelector('svg.chart');
      if (!svg) return;
      const rect = svg.getBoundingClientRect();
      const fraction = Math.min(1, Math.max(0, (event.clientX - rect.left) / Math.max(rect.width, 1)));
      drawCursor(fraction);
      const distance = state.from + fraction * (state.to - state.from);
      showTooltip(event.clientX, event.clientY, distance);
      // G21 item 3: the same distance on the map — the dot follows the chart cursor while it is up
      if (window.simcoachCursor && simcoachCursor.state().pinned) simcoachCursor.set(distance, 'chart');
    });
    host.addEventListener('mouseleave', () => { hideTooltip(); hideMiniMap(); });
  }
  const slider = document.getElementById('zoomslider');
  if (slider) {
    slider.addEventListener('input', () => {
      const total = totalSpan();
      const span = total / Math.pow(500, Number(slider.value) / 100);
      const centre = (state.from + state.to) / 2;
      setWindow(centre - span / 2, centre + span / 2);
    });
  }
  const zoomIn = document.getElementById('zoomin');
  const zoomOut = document.getElementById('zoomout');
  const zoomReset = document.getElementById('zoomreset');
  if (zoomIn) zoomIn.addEventListener('click', () => zoomAt(1.6, 0.5));
  if (zoomOut) zoomOut.addEventListener('click', () => zoomAt(1 / 1.6, 0.5));
  if (zoomReset) zoomReset.addEventListener('click', () => { hideMiniMap(); resetView(); });
  for (const button of document.querySelectorAll('[data-zoom]')) {
    button.addEventListener('click', () => {
      const [from, to] = button.dataset.zoom.split(':').map(Number);
      setWindow(from, to);
    });
  }
  // G5e: clicking a legend entry shows or hides that lap
  for (const item of document.querySelectorAll('.legenditem[data-lap]')) {
    item.style.cursor = 'pointer';
    item.addEventListener('click', () => {
      // G33: the PB legend entry carries its own key; a lap number is read as a number
      const raw = item.dataset.lap;
      const id = /^\d+$/.test(raw) ? Number(raw) : raw;
      if (state.hidden.has(id)) state.hidden.delete(id); else state.hidden.add(id);
      item.classList.toggle('off', state.hidden.has(id));
      renderCharts();
    });
  }
});
"""


def _has_corners(report: dict, number: int | None) -> bool:
    entry = next((item for item in report.get("per_lap") or [] if item.get("number") == number), None)
    return bool((entry or {}).get("corners"))


def _in_script(value: Any, *, allow_nan: bool = True) -> str:
    """A value as JSON that can stand inside a `<script>`: a name in it can never end the script.

    A driver name is free text, and an imported drive brings its own; `</script>` in one would close
    the page's script and the rest would be read as the page.
    """
    return (json.dumps(value, separators=(",", ":"), allow_nan=allow_nan)
            .replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def friend_reference_control(*, candidates: list[dict], current: Any, note: str,
                             session_id: str, next_url: str) -> str:
    """The control that chooses a friend's lap as the reference for this car and track.

    A plain form, no script: it posts the chosen drive and lap to `POST /api/friend-reference`,
    which saves the choice in the app's state root and sends the browser back to the tab it came
    from. The empty choice is the drive's own reference lap — the way to switch the friend's lap
    off. The sentence under the form says what is in use, or why the stored choice could not be
    used, and what does not change (the owner's own best, ideal lap, progress and clean-up).
    """
    stored = ""
    if current is not None:
        stored = f"{getattr(current, 'folder', '')}|{int(getattr(current, 'lap', 0) or 0)}"
    options = ["<option value=''>my own best lap of this drive (off)</option>"]
    found = False
    for item in candidates or []:
        value = str(item.get("value") or "")
        selected = " selected" if value and value == stored else ""
        if selected:
            found = True
        options.append(f"<option value='{_esc(value)}'{selected}>{_esc(item.get('label') or value)}"
                       "</option>")
    if current is not None and not found:
        folder = getattr(current, "folder", "") or "the chosen drive"
        options.append(
            f"<option value='{_esc(stored)}' selected>{_esc(str(folder))} · lap "
            f"{int(getattr(current, 'lap', 0) or 0)} (not available)</option>")
    said = f"<p class='muted friendnote'>{_esc(note)}</p>" if note else ""
    return (
        "<form method='post' action='/api/friend-reference' class='friendref'>"
        f"<input type='hidden' name='session' value='{_esc(session_id)}'>"
        f"<input type='hidden' name='next' value='{_esc(next_url)}'>"
        "<label>reference lap for the graphs and the lines: "
        f"<select name='choice'>{''.join(options)}</select></label> "
        "<button type='submit'>Use this lap</button>"
        "<span class='muted'> A friend's lap is only the reference: your own best lap, ideal lap, "
        "progress and clean-up do not change. The overlay uses it once you choose <b>a friend's "
        "lap</b> under <a href='/'>Overlay: which lap the gap is measured against</a>.</span>"
        "</form>" + said
    )


def graphs_body(report: dict, series: dict, chosen: list[int], session_id: str,
                lap: int | None, sections: list[dict], outline: dict | None = None,
                hide_invalid: bool = False, *, pb: Any = None, with_pb: bool = False,
                folder: Path | None = None, friend: Any = None,
                friend_control: str = "", friend_note: str = "") -> str:
    """The Graphs tab: the distance charts, the corner waterfall, one corner across laps."""
    laps = report.get("laps") or []
    to_m = float(series.get("track_length_m") or 0.0) or 1.0
    zoom_buttons = []
    whole_lap = f"<button data-zoom='0:{to_m:.0f}'>whole lap</button>"
    for section in sections:
        start, end = section.get("start_m"), section.get("end_m")
        label = section.get("label") or section.get("section")
        if start is None or end is None or not label:
            continue
        zoom_buttons.append(
            f"<button data-zoom='{max(0.0, start - 60):.0f}:{min(to_m, end + 60):.0f}'>"
            f"{_esc(label)}</button>")
    # G35c (rig, 2026-12-03): a PB that *is* a lap of this drive is not a second drawable lap — the
    # lap is already in the payload (the ★ one), so `?withpb=1` on that drive must not draw it twice.
    # `_pb_own_drive` is the one rule the tick box and this branch share.
    show_pb = bool(with_pb) and pb is not None and folder is not None \
        and not _pb_own_drive(pb, folder, laps)
    if show_pb:
        # G33 (g): the all-time best as one more drawable lap, measured by `core.pb_overlay` with the
        # same helpers as the current laps. Its entries carry `pb: true`, so nothing here has to
        # guess which lap a number belongs to.
        try:
            from core.pb_overlay import with_pb_series
            series = with_pb_series(series, pb, folder, label=pb.label())
        except Exception:                  # a PB that cannot be measured is not drawn, never a 500
            series = series
    if folder is not None:
        # G38: a shift is a step, not a drop to neutral. The rule lives in `analysis.gears` and it
        # is applied **here**, between the measurement and the page: `charts.distance_series()` is
        # pinned byte for byte against the v0.3.4 payload by `tests/test_g5c_charts.py`, and the
        # cleaning is a copy, so that payload is unchanged. A lap entry that names its own folder is
        # the all-time best drawn here (`core.pb_overlay`), and it is read from that folder.
        try:
            from analysis import gears
            series = gears.clean_series(series, folder)
        except Exception:                  # a lap file that cannot be read: the chart as it was
            series = series
    _name_pb_entries(series)
    payload = {
        "charts": [list(chart) for chart in DISTANCE_CHARTS],
        "from_m": 0.0,
        "to_m": to_m,
        "reference": series.get("reference"),
        "reference_foreign": bool(series.get("reference_foreign")),
        "reference_name": series.get("reference_name"),
        #: G25: the lap the ★ goes on — the reference only while it is a valid timed lap
        "best": report.get("best_lap"),
        "laps": series.get("laps") or [],
        "corners": _axis_corners(report, chosen),
        "map": _outline_payload(outline),
    }
    water_lap = lap if lap is not None else None
    if water_lap is None or not _has_corners(report, water_lap):
        water_lap = next((number for number in reversed(chosen) if _has_corners(report, number)),
                         water_lap if water_lap is not None else (chosen[-1] if chosen else None))
    # G35c (rig, 2026-12-03): the ticked lap can be the drive's own reference, which has no losses of
    # its own — the page printed "No corner breakdown for lap 2 — the reference lap has no losses of
    # its own" with the all-time best ticked right above it. With the PB on the page the breakdown is
    # measured against it, exactly as the Report's `vs all-time best` switch measures the corners;
    # without a PB every word of the sentence is unchanged.
    if friend is not None and folder is not None and water_lap is not None:
        from core import friend_reference

        water = friend_reference.time_went(report, friend, folder, water_lap)
    else:
        water = _waterfall_against_pb(report, pb, folder, water_lap) if show_pb else None
    if not (series.get("laps") or []):
        return ("<div class='tabbody'>"
                "<p class='muted'>No completed lap to draw yet — this session has no lap that both "
                "carries a distance and can be read. The Report tab lists every lap it has.</p>"
                "</div>")
    return (
        "<div class='tabbody'>"
        + lap_checkboxes(laps, chosen, session_id, "graphs", lap, hide_invalid,
                         best=report.get("best_lap"), pb=pb, with_pb=show_pb, folder=folder)
        + friend_control + friend_note
        + lap_legend(series.get("laps") or [], report)
        + "<div id='bothost'><div class='zoombar'><span class='muted'>zoom</span> "
        + "<button id='zoomout' title='zoom out'>&minus;</button>"
        + "<input id='zoomslider' type='range' min='0' max='100' value='0' title='zoom'>"
        + "<button id='zoomin' title='zoom in'>+</button>"
        + "<button id='zoomreset' title='whole lap'>reset</button>"
        + " <span id='zoominfo' class='muted'></span></div>"
        + "<div class='zoombar'>" + _fold(whole_lap, zoom_buttons, "zoom") + "</div>"
        + "<div id='charts'></div><div id='axisnames'></div>"
        + "<div id='readout' class='muted'></div>"
        + "<div id='tooltip'></div><div id='minimap'></div></div>"
        + _waterfall(report, water_lap, water=water)
        + _corner_dots(report, chosen)
        + "</div>"
        + f"<script>{_script(payload)}</script>"
        # G21 item 5 (the bars): the waterfall's own entrance, at the foot of the tab body
        + _waterfall_motion()
    )


def _outline_payload(outline: dict | None, points: int = 400) -> dict:
    """The pop-up map's circuit: x/z of one lap, decimated, with the distance of each point (G5d).

    The page draws it at 190x130 px, so 400 points is more than it can show; a SimHub session has no
    x/z at all, and then the pop-up falls back to a straight distance strip.
    """
    laps = (outline or {}).get("laps") or []
    if not laps:
        return {"x": [], "z": [], "distance": []}
    count = len(laps[0].get("x_m") or [])
    if not count:
        return {"x": [], "z": [], "distance": []}
    step = max(1, count // points)
    xs, zs, ds = [], [], []
    for index in range(0, count, step):
        xs.append(laps[0]["x_m"][index])
        zs.append(laps[0]["z_m"][index])
        ds.append(laps[0]["distance_m"][index])
    return {"x": xs, "z": zs, "distance": ds}


def _axis_corners(report: dict, chosen: list[int]) -> list[dict]:
    """G2b: the names to write along the distance axis, at the reference's own corner positions.

    Names first: on a 25 km lap 73 detected corners cannot all be labelled, and a row of `T37` tells
    a driver nothing. When the track has no name table the labels are all there is, so they are used.
    The script drops any label that would collide with the previous one at the current zoom.
    """
    order = list(chosen) + [entry.get("number") for entry in report.get("per_lap") or []]
    corners: list[dict] = []
    for number in order:
        entry = next((item for item in report.get("per_lap") or []
                      if item.get("number") == number), None) or {}
        if entry.get("corners"):
            corners = entry["corners"]
            break
    named = [{"d": round(float(corner.get("at_m") or corner["apex_m"]
                                if corner.get("apex_m") is not None else corner["entry_m"]), 1),
              "label": corner.get("name") or corner.get("label")}
             for corner in corners if corner.get("name") and
             (corner.get("at_m") is not None or corner.get("apex_m") is not None
              or corner.get("entry_m") is not None)]
    if named:
        return sorted(named, key=lambda item: item["d"])
    return sorted(({"d": round(float(corner["entry_m"]), 1), "label": corner.get("label")}
                   for corner in corners if corner.get("entry_m") is not None),
                  key=lambda item: item["d"])


def _waterfall_against_pb(report: dict, pb: Any, folder: Any, lap: int | None) -> dict | None:
    """The corner losses of `lap` measured against the all-time best, or `None` when that is not it.

    G35c (rig, 2026-12-03): with the PB ticked, the breakdown of a lap that has no losses of its own
    (the drive's reference — measured against itself) said so and stopped. The comparison the driver
    asked for is the one the Report already makes with its `vs all-time best` switch, so this calls
    the same measurement (`analysis.pbcompare.pb_time_went`) and hands the waterfall its rows. It is
    only called for the PB case, and only when the drive's own comparison has nothing: a lap with
    real losses keeps exactly the numbers it had.

    G40c (rig, 2026-12-02): on a drive with no usable lap the ticked lap is all the driver has, and
    the measurement above had nothing to measure *from* — no reference lap, so no corner table, so
    the page printed "the reference lap has no losses of its own" about a lap that was not the
    reference and gave the driver nothing. So the windows may now come from the ticked lap itself
    (`table_from="lap"`), a lap the Report does not compare is measured with its own sentence beside
    the number (`uncharted=True`), and when the measurement still comes back empty this returns the
    reason rather than `None`, so the page never states the wrong one.
    """
    if pb is None or folder is None or lap is None:
        return None
    if _has_corners(report, lap):
        return None
    try:
        from analysis.pbcompare import pb_time_went
        went = pb_time_went(report, pb, folder=folder, lap=int(lap), limit=0,
                            table_from="lap", uncharted=True)
    except Exception:                     # a second comparison never costs the page (§13 D1)
        name = lap_name({"pb": True, "time_s": getattr(pb, "time_s", None)})
        return {"rows": [], "total_s": None, "name": name, "conditions": None, "caveat": None,
                "note": "the all-time best could not be measured against this lap",
                "reference_lap": report.get("reference_lap"), "table_from": None}
    rows = (went or {}).get("rows") or []
    total = ((went or {}).get("summary") or {}).get("total_s")
    name = lap_name({"pb": True, "time_s": getattr(pb, "time_s", None)})
    return {"rows": rows, "total_s": total, "name": name,
            "conditions": (went or {}).get("conditions_sentence"),
            "caveat": (went or {}).get("caveat"), "note": (went or {}).get("note"),
            "reference_lap": report.get("reference_lap"),
            "table_from": (went or {}).get("table_from"),
            # G42: the lap's total against the all-time best was withheld by `pbcompare` (the record's
            # own window does not show the gain), so the waterfall withholds it with the reason rather
            # than print the copy's own clock as a gain on the record
            "withheld": bool((went or {}).get("withheld")),
            "total_note": (went or {}).get("total_note")}


def _waterfall(report: dict, lap: int | None, water: dict | None = None) -> str:
    """Graph 7: the corner losses of one lap, in lap order, drawn so the bars add up.

    The driver asked for the residual-0.0 breakdown drawn: `time_lost_s` is the corner and
    `carry_lost_s` the run after it, and their sum over every corner is the lap's delta. The bars
    are in distance order rather than ranked, so the shape of the lap is readable; each bar zooms
    the charts above it to that corner.

    `water` is the same breakdown measured against the all-time best instead of the drive's own
    reference (`_waterfall_against_pb`, G35c): the rows are a corner table with this drive's own
    windows and another baseline, so the bars are built by the same code and only the yardstick
    named in the sentence changes.
    """
    if water:
        corners = [dict(corner) for corner in water["rows"] if corner.get("entry_m") is not None]
        against = water
    else:
        entry = next((item for item in report.get("per_lap") or [] if item.get("number") == lap),
                     None) or {}
        corners = [corner for corner in entry.get("corners") or []
                   if corner.get("entry_m") is not None]
        against = None
    if not corners:
        if against is not None:
            # G40c: with the all-time best ticked, an empty breakdown is never described as "the
            # reference lap has no losses of its own" — the lap may not be the reference at all, and
            # the measurement that came back empty says why (no lap file, an out-/in-lap, a stall).
            why = str(against.get("note") or "there is no corner both laps cover").rstrip(".")
            return (f"<p class='muted'>No corner breakdown for lap {lap} — {_esc(why)}.</p>"
                    if lap is not None else "<p class='muted'>No lap to break down yet.</p>")
        return (f"<p class='muted'>No corner breakdown for lap {lap} — the reference lap has no "
                "losses of its own; tick another lap above.</p>" if lap is not None else
                "<p class='muted'>No lap to break down yet.</p>")
    corners.sort(key=lambda corner: corner.get("entry_m"))
    values = [(corner, (corner.get("time_lost_s") or 0.0) + (corner.get("carry_lost_s") or 0.0))
              for corner in corners]
    lost = sum(value for _corner, value in values if value > 0)
    gained = sum(value for _corner, value in values if value < 0)
    total = lost + gained
    # G42: a copy of the record's drive may show a gain here that the record's own window does not —
    # `pbcompare` withholds that lap's total, and this page withholds it with the same sentence
    # instead of printing the copy's own clock as a gain on the all-time best.
    withheld = str((against or {}).get("total_note") or "") if against else ""
    # G35c: measured against the all-time best the lap's own gap is `pbcompare`'s number (the rows'
    # clock, pauses removed); measured against the drive's reference it is the Report's `delta_s`.
    delta = (against["total_s"] if against and against.get("total_s") is not None else
             next((item.get("delta_s") for item in report.get("laps") or []
                   if item.get("number") == lap), None))
    if withheld:
        # there is no total to print: neither the corner sum (it is the same number on the copy's own
        # clock) nor the drive's `delta_s`, which is a different yardstick
        total = delta = None
    peak = max((abs(value) for _corner, value in values), default=1.0) or 1.0
    bars = []
    for corner, value in values:
        height = max(2, int(abs(value) / peak * 96))
        colour = "var(--s-bad)" if value > 0 else "var(--s-good)"
        start = max(0.0, float(corner["entry_m"]) - 40.0)
        end = float(corner.get("exit_m") or corner["entry_m"]) + 80.0
        bars.append(
            f"<button class='bar' data-zoom='{start:.0f}:{end:.0f}' "
            f"title='{_esc(corner.get('name') or corner.get('label'))} at "
            f"{float(corner['at_m'] if corner.get('name_source') else corner['entry_m']):.0f} m: "
            f"{value:+.3f} s (corner "
            f"{corner.get('time_lost_s') or 0.0:+.3f} + run out "
            f"{corner.get('carry_lost_s') or 0.0:+.3f}); click to zoom'>"
            f"<span class='bar-value'>{value:+.2f}</span>"
            f"<div class='bar-body' style='height:{height}px;background:{colour}'></div>"
            f"<span class='bar-label'>{_esc(corner.get('name') or corner.get('label'))}</span></button>")
    residual = (f" (the lap itself is {delta:+.3f} s, so {delta - total:+.3f} s is unaccounted)"
                if delta is not None else "")
    count_lost = sum(1 for _c, value in values if value > 0)
    count_gained = sum(1 for _c, value in values if value < 0)
    if withheld:
        # the corners themselves are differences inside one lap and stay; the total is the claim about
        # the all-time best, and it is withheld with its reason (G42, the review's ruling 2026-12-02)
        together = (f"<b>{lost:+.3f} s</b> lost in {count_lost} corners and "
                    f"<b>{gained:+.3f} s</b> gained in {count_gained} — the lap's own total against "
                    f"the all-time best is withheld: {_esc(withheld)}")
    else:
        together = (f"<b>{lost:+.3f} s</b> lost in {count_lost} corners, "
                    f"<b>{gained:+.3f} s</b> gained in {count_gained}, "
                    f"<b>{total:+.3f} s</b> together{_esc(residual)}")
    # G35c: with the all-time best as the yardstick the sentence says so — the same lap measured
    # against the drive's own best has no losses at all, which is why this breakdown exists. G40c:
    # the lap need not be the drive's reference any more (a drive with no usable lap has none), so
    # "this very lap" is said only when it is true, and a lap the Report does not compare carries
    # the Report's own sentence beside the number.
    yardstick = ""
    if against:
        kind = str(against.get("kind_name") or "")
        if kind:
            said = f" — measured against {_esc(kind)} ({_esc(against['name'])})"
        else:
            said = f" — measured against the all-time best {_esc(against['name'])}"
            if (lap is not None and against.get("reference_lap") is not None
                    and int(against["reference_lap"]) == int(lap)):
                said += (", because this drive's own best is this very lap and so has no losses "
                         "of its own")
        if against.get("caveat"):
            said += f" (this lap's own gap is withheld: {_esc(against['caveat'])})"
        if against.get("conditions"):
            said += f" ({_esc(against['conditions'])})"
        yardstick = said
    return ("<h3>Time lost per corner — lap " + str(lap) + ", in lap order</h3>"
            "<p class='muted'>each bar is the corner plus the run after it: "
            f"{together}{yardstick}. Click a bar to zoom the "
            "charts to it.</p>"
            "<div class='bars'>" + "".join(bars) + "</div>")


def _waterfall_motion() -> str:
    """G21 item 5: the waterfall's bars grow in, biggest last.

    The driver's item 5 is "the time-lost bars grow in, biggest last". The Report has never had a
    bar — its three ranked lines are covered by `_report_body`'s own entrance — and the bars are
    these, the corner waterfall on Graphs. This is the one `<script>` that says so, at the foot of
    the tab body, after the bars it is about.
    """
    return "<script>" + _waterfall_motion_js() + "</script>"


def _waterfall_motion_js() -> str:
    """G21 item 5: each bar's turn in the queue, and nothing else.

    An entrance, never a drawing: the bars are the page's own buttons at their own heights, and this
    only gives each one a place (`class="grow"` and `--grow: n` on the element the server printed)
    while the switch's stylesheet — gated on `data-motion="full"`, the same answer
    `enabled('bars')` gives — does the growing. Nothing here sets a height, a colour or a label.

    Why it queues before it asks: the bars must start where their growth starts, and that has to be
    decided before the first paint. The switch is the page's last block (`_page` writes it after the
    body), so it is not there yet while this runs; the question is asked on the first frame, which
    runs before the first paint. Told no — `calm`, `off`, reduced motion, or a window that is not on
    screen — the two properties come off again and the page is the page it was before this block ran.
    """
    return r"""
(function () {
  // G21 item 5: the corner waterfall's bars grow up from their baseline, smallest first, so the
  // biggest loss lands last. Decorations do not teach, so the name is `bars` and no setting below
  // `full` runs it.
  var STEP_CAP = 12;          // a dozen bars is as far as the queue goes: the last lands inside a second
  var bars = [];
  function collect() {
    var list = document.querySelectorAll('.bars button.bar');
    for (var i = 0; i < list.length; i += 1) {
      var body = list[i].querySelector ? list[i].querySelector('.bar-body') : null;
      var height = body ? parseFloat(body.style.height) || 0 : 0;
      bars.push({node: list[i], size: Math.abs(height)});
    }
  }
  function queue() {
    // the bar's own height is its size (`max(2, |value| / peak * 96)`), so ranking by it is
    // ranking by the loss it draws — the smallest grows first and the biggest is the one that lands
    var order = bars.slice().sort(function (left, right) { return left.size - right.size; });
    for (var i = 0; i < order.length; i += 1) {
      order[i].node.classList.add('grow');
      order[i].node.style.setProperty('--grow', String(Math.min(i, STEP_CAP)));
    }
  }
  function still() {
    for (var i = 0; i < bars.length; i += 1) {
      bars[i].node.classList.remove('grow');
      if (bars[i].node.style.removeProperty) bars[i].node.style.removeProperty('--grow');
      else bars[i].node.style['--grow'] = '';
    }
  }
  function allowed() {
    try {
      return typeof window.simcoachMotionOn === 'function' && !!window.simcoachMotionOn('bars', false);
    } catch (error) { return false; }
  }
  function begin() {
    collect();
    if (!bars.length) return;
    if (typeof requestAnimationFrame !== 'function') return;   // no frame to ask on: the bars are whole
    queue();
    requestAnimationFrame(function () {
      if (!allowed() || document.hidden) still();             // the setting, read before the first paint
    });
  }
  begin();
})();
"""


def _corner_dots(report: dict, chosen: list[int], hide_invalid: bool = False) -> str:
    """Graph 8: one corner across the laps — braking point, apex speed, exit speed, as dots.

    The reference lap is the first column: its own corners carry no losses (there is nothing to
    compare it with), but every other lap's corner knows the reference's apex, brake point and exit
    (`reference_*`), so the driver's consistency row has the best lap as its yardstick.
    """
    per_lap = {entry.get("number"): {corner.get("id"): corner for corner in entry.get("corners") or []}
               for entry in report.get("per_lap") or []}
    reference = report.get("reference_lap")
    ids: list = []
    for number in chosen + [reference]:
        for corner_id in (per_lap.get(number) or {}):
            if corner_id not in ids:
                ids.append(corner_id)
    if not ids:
        return ""
    # the biggest losses first, so the row the driver reads is the one that cost the lap
    def spread(corner_id):
        return max(((per_lap.get(number) or {}).get(corner_id) or {}).get("time_lost_s") or 0.0
                   for number in chosen)
    ids = sorted(ids, key=lambda corner_id: -spread(corner_id))[:12]
    rows = []
    for corner_id in ids:
        any_corner = next((corner for number in ([reference] + chosen)
                           for corner in [(per_lap.get(number) or {}).get(corner_id)]
                           if corner), None)
        if not any_corner:
            continue
        label = any_corner.get("name") or any_corner.get("label") or f"corner {corner_id}"
        entry_m = any_corner.get("entry_m")
        cells = []
        if reference is not None:
            apex = any_corner.get("reference_min_speed_kmh")
            brake = any_corner.get("reference_brake_point_m")
            exit_ = any_corner.get("reference_exit_speed_kmh")
            # G25: `(best)` only when this really is the lap to chase — an out-lap of the pits can
            # be the reference of a session whose only lap it is (`best_lap_number`)
            said = "best" if reference == report.get("best_lap") else "the reference"
            cells.append(
                f"<span class='dot ref' title='lap {reference} ({said}): brake "
                f"{_num(brake)} m, apex {_num(apex)} km/h, exit {_num(exit_)} km/h'>"
                f"<b>★</b> {_num(apex, 0)}</span>")
        for number in chosen:
            if number == reference:
                continue
            corner = (per_lap.get(number) or {}).get(corner_id)
            if not corner:
                continue
            zones = corner.get("zones") or {}
            apex = (zones.get("apex") or {}).get("min_speed_kmh")
            brake = corner.get("brake_point_m") or (zones.get("brake") or {}).get("brake_point_m")
            exit_ = (zones.get("exit") or {}).get("exit_speed_kmh")
            cells.append(
                f"<span class='dot' title='lap {number}: brake {_num(brake)} m, apex {_num(apex)} "
                f"km/h, exit {_num(exit_)} km/h, {corner.get('time_lost_s') or 0.0:+.2f} s'>"
                f"<b>{number}</b> {_num(apex, 0)}</span>")
        if len(cells) < 2:
            continue
        span = (f"<button class='dotzoom' data-zoom='{max(0.0, (entry_m or 0) - 40):.0f}:"
                f"{(any_corner.get('exit_m') or (entry_m or 0)) + 80:.0f}'>")
        rows.append(f"<div class='dotrow'><span class='dotlabel'>{_esc(label)}"
                    f" <span class='muted'>{_num(entry_m, 0)} m</span></span>"
                    + "".join(cells)
                    + f"{span}zoom</button></div>")
    if not rows:
        return ""
    return ("<h3>One corner across your laps</h3><p class='muted'>apex speed per lap (km/h), the same "
            "corner each time; the first dot is the best lap, hover any dot for its braking point, "
            "exit speed and loss</p>" + "".join(rows))


def _num(value, digits: int = 0) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "—"


# ----------------------------------------------------------------------- graph 6: the coloured map
#: Graph 6 of the driver's list (G2b remainder): the colour of one band of the gain map. Two greens,
#: the neutral grey the page's own map already uses, two reds — a driver reads the sign first and the
#: depth second, and a five-band scale keeps a nearly equal lap from looking like a checkerboard.
GAIN_COLOURS = {"2": "#1a9e4b", "1": "#86c99a", "0": "#c8c8cc", "-1": "#e8a0a0", "-2": "#cc2b2b"}


def _gain_sentence(row: dict, reference: int | None, name: str | None = None) -> str:
    """One sentence for the lap the map colours, in the driver's words: how far off it is at the line.

    The same sentence the script writes when the driver switches lap, so the page says one thing
    before a click and after one. A lap that has no time at its end (an unreadable file, a cut) is
    said to have nothing to compare, never given a zero.

    `name` is what the reference is called when it is **not** a lap of this drive — "the PB" on the
    15:47 drive, whose one lap was being measured against itself (G40 (b)). It is then never the
    lap this row *is*, even when the two carry the same lap number.
    """
    number = row.get("number")
    total = row.get("total_s")
    against = name or f"lap {reference}"
    if name is None and number == reference:
        return f"lap {number} is the reference: there is nothing to compare it with"
    if total is None:
        return f"lap {number}: no time at the end of the lap to compare"
    if abs(float(total)) < 0.005:
        return f"lap {number}: level with {against} at the line"
    side = "behind" if float(total) > 0 else "ahead of"
    return f"lap {number}: {abs(float(total)):.3f} s {side} {against} at the line"


def _map_names(report: dict, corners: list[dict] | None) -> list[dict]:
    """The corner names drawn on the coloured map, each with the distance it sits at.

    `report['corners']` is the corner table the Report and the Graphs axis already use, measured on
    the reference lap, so the map's names are the same names as the rest of the page; the Lines tab's
    own corner list is the fallback when a session has no table for that lap. A name without a place
    on the lap is dropped rather than pinned to an invented distance.
    """
    out = []
    for corner in report.get("corners") or corners or []:
        distance = corner.get("apex_m")
        if distance is None:
            distance = corner.get("entry_m")
        label = corner.get("name") or corner.get("label")
        if distance is None or not label:
            continue
        out.append({"label": str(label), "d": round(float(distance), 1)})
    out.sort(key=lambda item: item["d"])
    return out[:80]


def _gain_against_pb(folder: Path, chosen: list[int], gain: dict, pb: Any) -> dict:
    """The coloured map measured against the all-time best, when this drive has nothing of its own.

    G40 (b), rig 2026-12-04: the 15:47 drive keeps one lap — lap 3, the invalid one — and the lap to
    beat lives in another drive, so `charts.gain_map` measured that lap against itself and the
    heading read "Time gained and lost — lap 3 against lap 3". A drive with a second lap of its own
    keeps its own reference (the map on 19:01 is untouched), and a PB that cannot be read leaves the
    payload exactly as it was: the page then shows what it could measure, never an error.
    """
    rows = list(gain.get("laps") or [])
    reference = gain.get("reference")
    if any(row.get("number") != reference for row in rows):
        return gain                       # a lap of this drive to compare with: nothing to change
    if not rows or not chosen:
        return gain
    try:
        from analysis import charts
        fresh = charts.gain_map(folder, chosen, against=(pb.folder, pb.lap))
    except Exception:                     # a PB whose lap cannot be read is never a 500
        return gain
    if not fresh.get("reference_elsewhere") or not fresh.get("laps"):
        return gain
    fresh["reference_name"] = "the PB"
    return fresh


def _gain_panel(report: dict, gain: dict, chosen: list[int], corners: list[dict] | None,
                strip: bool = False) -> str:
    """Graph 6, drawn: the 2D track coloured by the time each stretch gained or lost (G2b remainder).

    The driver's second track view: green where the lap gained against the reference, red where it
    lost, grey where it is level, with the range in seconds under the heading and the corner names on
    the line. It is the map the Lines tab already draws, in the same camera: the wheel, the drag, the
    box and the corner buttons move both, so a corner the driver zoomed to is the same corner in both
    views. A recording with no x/z (SimHub through AMS2, B7) gets the straight strip coloured by gain
    that the pop-up map already falls back to, with its own camera and the same wheel and drag.

    `gain` is `analysis.charts.gain_map`; an empty one draws nothing at all (a session with no laps).
    """
    laps = gain.get("laps") or []
    if not laps:
        return ""
    reference = gain.get("reference")
    # G40 (b): measured against a lap of another drive (the all-time best), so no row here is the
    # reference — `against` is what the heading and the sentence call it.
    elsewhere = bool(gain.get("reference_elsewhere"))
    against = gain.get("reference_name") if elsewhere else None
    rows = {row.get("number"): row for row in laps}
    # the lap the map opens on: the newest non-reference lap the driver ticked (the Lines tab's own
    # focus lap), or the reference itself when that is all there is
    shown = next((number for number in reversed(chosen)
                  if number in rows and (elsewhere or number != reference)), None)
    if shown is None:
        shown = reference if reference in rows and not elsewhere else laps[0].get("number")
    payload = {
        "laps": laps,
        "reference": reference,
        "lap": shown,
        "strip": bool(strip),
        "names": _map_names(report, corners),
        "colours": dict(GAIN_COLOURS),
        "view": _view_box(laps, None),
        "window_m": gain.get("window_m"),
        "level_s": gain.get("level_s"),
        "scale_s": gain.get("scale_s"),
    }
    if elsewhere:
        payload["reference_name"] = against          # "the PB"; the script prints this, never a number
    scale = float(gain.get("scale_s") or 0.0)
    level = float(gain.get("level_s") or 0.0)
    window = float(gain.get("window_m") or 0.0)

    def swatch(band: str, text: str) -> str:
        return (f"<span class='gle'><span class='gswatch' style='background:{GAIN_COLOURS[band]}'>"
                f"</span>{_esc(text)}</span>")

    style = ("<style>"
             "#gainpanel .gainlegend{display:flex;flex-wrap:wrap;gap:.3rem .9rem;align-items:center;"
             "margin:.3rem 0 .2rem;font-size:.8rem}"
             "#gainpanel .gle{white-space:nowrap}"
             "#gainpanel .gswatch{display:inline-block;width:.9rem;height:.5rem;border-radius:2px;"
             "vertical-align:middle;margin-right:.25rem}"
             "#gainpanel h3{margin:1rem 0 .2rem;font-size:1rem}"
             "#gainlaptotals,#gaininfo{font-size:.8rem;min-height:1.2rem}"
             "</style>")
    called = against or f"lap {reference}"
    head = (f"<h3 id='gainhead'>Time gained and lost — lap {shown} against {called}</h3>"
            + (f"<p class='muted'>this recording has no x/z positions, so the lap is drawn as a "
               f"straight strip from the start line to the end.</p>"
               if strip else
               "<p class='muted'>the track above, coloured by the time this lap gained (green) or "
               "lost (red) against the reference; the wheel, the drag, the box and the corner "
               "buttons move both maps together.</p>"))
    legend = ("<div class='gainlegend' id='gainlegend'>"
              + f"<span class='muted'>over each {window:.0f} m:</span>"
              + swatch("2", f"gained {scale:.2f} s or more")
              + swatch("1", "gained")
              + swatch("0", f"level, within {level:.2f} s")
              + swatch("-1", "lost")
              + swatch("-2", f"lost {scale:.2f} s or more")
              + "</div>")
    sentence = _gain_sentence(rows[shown], reference, name=against)
    totals = f"<div id='gainlaptotals' class='muted'>{_esc(sentence)}</div>"
    buttons = ""
    if len(laps) > 1:
        items = "".join(
            f"<button class='gainlap{' on' if row.get('number') == shown else ''}' "
            f"data-gainlap='{row.get('number')}'>lap {row.get('number')}</button>" for row in laps)
        buttons = f"<div class='zoombar' id='gainlaps'><span class='muted'>colour</span>{items}</div>"
    return ("<div id='gainpanel'>" + style + head + legend + totals + buttons
            + "<svg id='gainmap' viewBox='0 0 980 520' class='trackmap' "
              "preserveAspectRatio='xMidYMid meet'></svg>"
            + "<div id='gaininfo' class='muted'>&nbsp;</div>"
            + "<script>const GAIN = " + _in_script(payload) + ";</script>"
            + "<script>" + _gain_script() + "</script>"
            + "</div>")


def _gain_script() -> str:
    """The coloured map's drawing code: runs of one colour, corner names, hover, one camera.

    Colour is decided on the server (`charts.gain_band`) and the palette is shipped with the payload,
    so a band and its colour cannot drift apart; this only walks the points, joins neighbouring points
    of the same band into one path (a lap is 50–200 paths, not 1,500), and answers in metres and
    seconds. The camera is the Lines map's own camera when that map is on the page (`LINKED`): the
    page's zoom bar, corner buttons, wheel, drag and box then move both views, and `window.gainSync`
    is how the line view pushes its camera here. Without positions there is no line view, so the strip
    keeps a camera of its own with the same wheel, drag, box and double-click handling.

    G21 item 2: the map is drawn **whole** — that is the still page, and the page under `calm`,
    `off` or reduced motion. The release's second item is only an *entrance*: on the first drawing of
    the page, and only when the switch allows `gainmap` (one of the four that teach), the coloured
    runs are laid down in the order they were driven, so the map sweeps round from the start line
    once, in about a second. Nothing about the drawing itself differs — the corner names, the heading
    and the sentence are drawn as they always were, the two attributes the sweep borrows are taken
    away again, and a later render (a zoom, a lap button) is never animated.
    """
    return r"""
(function () {
  const map = document.getElementById('gainmap');
  if (!map || typeof GAIN === 'undefined' || !GAIN.laps || !GAIN.laps.length) return;
  const ns = 'http://www.w3.org/2000/svg';
  const info = document.getElementById('gaininfo');
  const totals = document.getElementById('gainlaptotals');
  const heading = document.getElementById('gainhead');
  const LINKED = (typeof zoomAt === 'function' && typeof panBy === 'function');
  const state = {lap: GAIN.lap, view: GAIN.view || [0, 0, 1, 1]};
  // the payload ships [x, z, w, h]; the line view's own camera is {x, z, w, h} — one shape here
  function cameraOf(view) {
    if (!view) return [0, 0, 1, 1];
    if (Array.isArray(view)) return view;
    return [view.x, view.z, view.w, view.h];
  }
  function rowFor(number) {
    let found = GAIN.laps[0];
    for (const row of GAIN.laps) { if (row.number === number) found = row; }
    return found;
  }
  function css(name, fallback) {
    try {
      const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
      return value || fallback;
    } catch (error) { return fallback; }
  }
  function colour(band) {
    const key = String(band === null || band === undefined ? 0 : band);
    return GAIN.colours[key] || GAIN.colours['0'];
  }
  function camera() { return cameraOf(state.view); }
  function frame(view) {
    const vw = Math.max(view[2], 0.000001), vh = Math.max(view[3], 0.000001);
    const scale = Math.min(944 / vw, 496 / vh);
    const ox = 10 + (960 - vw * scale) / 2, oy = 10 + (500 - vh * scale) / 2;
    return {
      x: view[0], z: view[1], w: vw, h: vh, scale: scale, ox: ox, oy: oy,
      px: (x) => ox + (x - view[0]) * scale,
      py: (z) => oy + (z - view[1]) * scale,
      inside: (x, z) => x >= view[0] - vw && x <= view[0] + 2 * vw &&
                        z >= view[1] - vh && z <= view[1] + 2 * vh
    };
  }
  function runsOf(row, at) {
    const runs = [];
    let run = null;
    for (let i = 0; i < row.distance_m.length - 1; i++) {
      const x0 = row.x_m[i], z0 = row.z_m[i], x1 = row.x_m[i + 1], z1 = row.z_m[i + 1];
      const band = (row.band || [])[i];
      if (x0 === null || z0 === null || x1 === null || z1 === null ||
          band === null || band === undefined || !at.inside(x0, z0) || !at.inside(x1, z1)) {
        run = null;
        continue;
      }
      if (!run || run.band !== band) { run = {band: band, points: [[x0, z0]]}; runs.push(run); }
      run.points.push([x1, z1]);
    }
    return runs;
  }
  function nearestDistance(row, distance) {
    const grid = row.distance_m;
    if (!grid.length) return -1;
    if (distance < grid[0] - 50 || distance > grid[grid.length - 1] + 50) return -1;
    let lo = 0, hi = grid.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (grid[mid] < distance) { lo = mid + 1; } else { hi = mid; }
    }
    if (lo > 0 && Math.abs(grid[lo - 1] - distance) < Math.abs(grid[lo] - distance)) return lo - 1;
    return lo;
  }
  function nearestPoint(row, x, z) {
    let best = -1, best2 = Infinity;
    for (let i = 0; i < row.x_m.length; i++) {
      const px = row.x_m[i], pz = row.z_m[i];
      if (px === null || pz === null) continue;
      const d2 = (px - x) * (px - x) + (pz - z) * (pz - z);
      if (d2 < best2) { best2 = d2; best = i; }
    }
    return best;
  }
  // G40 (b): the reference is a lap of this drive ("lap 4"), or the all-time best ("the PB"), which
  // the server names in GAIN.reference_name — the same words the page prints without a click.
  const REF_NAME = () => GAIN.reference_name || ('lap ' + GAIN.reference);
  function sentence(row) {
    if (!totals || !row) return;
    const number = row.number, total = row.total_s;
    if (!GAIN.reference_name && number === GAIN.reference) {
      totals.textContent = 'lap ' + number + ' is the reference: there is nothing to compare it with';
    } else if (total === null || total === undefined) {
      totals.textContent = 'lap ' + number + ': no time at the end of the lap to compare';
    } else if (Math.abs(total) < 0.005) {
      totals.textContent = 'lap ' + number + ': level with ' + REF_NAME() + ' at the line';
    } else {
      totals.textContent = 'lap ' + number + ': ' + Math.abs(total).toFixed(3) + ' s ' +
        (total > 0 ? 'behind' : 'ahead of') + ' ' + REF_NAME() + ' at the line';
    }
  }
  function drawNames(row, at) {
    const placed = [];
    for (const name of (GAIN.names || [])) {
      const index = nearestDistance(row, name.d);
      if (index < 0) continue;
      const x = row.x_m[index], z = row.z_m[index];
      if (x === null || z === null || !at.inside(x, z)) continue;
      const sx = at.px(x), sy = at.py(z);
      if (sx < 6 || sx > 950 || sy < 14 || sy > 508) continue;
      let clash = false;
      for (const other of placed) {
        if (Math.abs(other[0] - sx) < 44 && Math.abs(other[1] - sy) < 13) { clash = true; break; }
      }
      if (clash) continue;                     // it appears when the driver zooms in (L11's rule)
      placed.push([sx, sy]);
      const text = document.createElementNS(ns, 'text');
      text.setAttribute('x', (sx + 5).toFixed(1));
      text.setAttribute('y', (sy - 5).toFixed(1));
      text.setAttribute('font-size', '11');
      text.setAttribute('fill', css('--fg', '#111111'));
      text.textContent = name.label;
      map.appendChild(text);
    }
  }
  // G21 item 2: the map sweeps round from the start line, once, in about a second. The runs are
  // already in driven order, so laying them down in turn is the map arriving the way the lap was
  // driven. It borrows the coloured runs and nothing else — the corner names, the sentence and the
  // heading are drawn by `render()` as they always were, so a page whose frame never comes (a
  // hidden window, a browser without `requestAnimationFrame`, a line it cannot measure) is the
  // whole map, not half of one. The switch is asked on the first frame and not here: this block is
  // evaluated while the page is still being parsed, before the asking side of the switch
  // (`_motion_ask_js`) has run, and a frame is only drawn once the page has been parsed.
  const SWEEP_MS = 900;
  let swept = false, sweepFrame = null, sweepToken = 0;
  function sweepCancel() {
    sweepToken += 1;
    if (sweepFrame !== null && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(sweepFrame);
    sweepFrame = null;
  }
  function sweepOnce(paths) {
    if (swept) return false;
    swept = true;
    if (!paths.length || typeof requestAnimationFrame !== 'function' || document.hidden) return false;
    const marks = [];
    try {
      for (const node of paths) {
        const length = node.getTotalLength();
        if (!(length > 0)) return false;
        marks.push({node: node, length: length, before: 0});
      }
    } catch (error) { return false; }
    let total = 0;
    for (const mark of marks) { mark.before = total; total += mark.length; }
    const mine = sweepToken;
    let began = null, started = false;
    function finish() {
      if (mine === sweepToken) sweepToken += 1;
      sweepFrame = null;
      for (const mark of marks) {
        mark.node.removeAttribute('stroke-dasharray');
        mark.node.removeAttribute('stroke-dashoffset');
      }
    }
    function step(now) {
      if (mine !== sweepToken) return;
      if (!started) {
        started = true;
        let allowed = false;
        try { allowed = !window.simcoachMotionOn || !!window.simcoachMotionOn('gainmap', true); }
        catch (error) { allowed = false; }
        if (!allowed || document.hidden) { finish(); return; }
        for (const mark of marks) {
          mark.node.setAttribute('stroke-dasharray', mark.length.toFixed(1) + ' ' + mark.length.toFixed(1));
          mark.node.setAttribute('stroke-dashoffset', mark.length.toFixed(1));
        }
      }
      const at = typeof now === 'number' ? now : Date.now();
      if (began === null) began = at;
      const gone = Math.min(1, Math.max(0, (at - began) / SWEEP_MS));
      if (gone >= 1) { finish(); return; }
      const shown = (1 - (1 - gone) * (1 - gone)) * total;
      for (const mark of marks) {
        const here = Math.max(0, Math.min(1, (shown - mark.before) / mark.length));
        mark.node.setAttribute('stroke-dashoffset', (mark.length * (1 - here)).toFixed(1));
      }
      sweepFrame = requestAnimationFrame(step);
    }
    sweepFrame = requestAnimationFrame(step);
    return true;
  }
  function render() {
    const row = rowFor(state.lap);
    if (!row) return;
    const at = frame(camera());
    sweepCancel();                       // a redraw is the page as it is, never an entrance
    map.innerHTML = '';
    const width = row.strip ? 11 : 4.6;
    const drawn = [];
    for (const run of runsOf(row, at)) {
      if (run.points.length < 2) continue;
      const node = document.createElementNS(ns, 'path');
      let path = '';
      run.points.forEach((point, index) => {
        path += (index ? 'L' : 'M') + at.px(point[0]).toFixed(1) + ' ' + at.py(point[1]).toFixed(1) + ' ';
      });
      node.setAttribute('d', path);
      node.setAttribute('fill', 'none');
      node.setAttribute('stroke', colour(run.band));
      node.setAttribute('stroke-width', String(width));
      node.setAttribute('stroke-linecap', 'round');
      node.setAttribute('stroke-linejoin', 'round');
      node.setAttribute('opacity', '0.95');
      map.appendChild(node);
      drawn.push(node);
    }
    drawNames(row, at);
    sweepOnce(drawn);
    sentence(row);
    if (heading) {
      heading.textContent = 'Time gained and lost \u2014 lap ' + row.number + ' against ' +
                            REF_NAME();
    }
    for (const button of document.querySelectorAll('[data-gainlap]')) {
      button.classList.toggle('on', Number(button.dataset.gainlap) === row.number);
    }
  }
  function setView(view) { state.view = view; render(); }
  function zoomLocal(factor, fx, fy) {
    const view = camera();
    const cx = view[0] + fx * view[2], cy = view[1] + fy * view[3];
    const w = view[2] / factor, h = view[3] / factor;
    setView([cx - fx * w, cy - fy * h, w, h]);
  }
  function panLocal(dx, dy) {
    const view = camera();
    const rect = map.getBoundingClientRect();
    const w = Math.max(rect.width, 1), h = Math.max(rect.height, 1);
    setView([view[0] - dx / w * view[2], view[1] - dy / h * view[3], view[2], view[3]]);
  }
  function boxLocal(x0, y0, x1, y1) {
    const view = camera();
    setView([view[0] + x0 * view[2], view[1] + y0 * view[3],
             Math.max((x1 - x0) * view[2], view[2] / 500),
             Math.max((y1 - y0) * view[3], view[3] / 500)]);
  }
  function resetLocal() { setView(cameraOf(GAIN.view)); }
  // G2b: the line view's camera is this map's camera, so one zoom moves both
  window.gainSync = (view) => { state.view = cameraOf(view); render(); };
  map.addEventListener('mousemove', (event) => {
    if (!info) return;
    const row = rowFor(state.lap);
    if (!row) return;
    const at = frame(camera());
    const rect = map.getBoundingClientRect();
    const w = Math.max(rect.width, 1), h = Math.max(rect.height, 1);
    const mx = at.x + ((event.clientX - rect.left) / w * 980 - at.ox) / at.scale;
    const mz = at.z + ((event.clientY - rect.top) / h * 520 - at.oy) / at.scale;
    const index = nearestPoint(row, mx, mz);
    if (index < 0) { info.textContent = '\u00a0'; return; }
    // G21 item 3: the gain map is the same circuit, so it feeds the one cursor as well
    if (window.simcoachCursor && row.distance_m) {
      const at = row.distance_m[index];
      if (at !== null && at !== undefined) simcoachCursor.set(at, 'gain');
    }
    const gained = row.gain_s[index], gap = row.delta_s[index];
    const parts = ['lap ' + row.number + ' at ' + Math.round(row.distance_m[index]) + ' m'];
    if (gained === null || gained === undefined) {
      parts.push('no time to compare here');
    } else if (Math.abs(gained) <= GAIN.level_s) {
      parts.push('level over these ' + Math.round(GAIN.window_m) + ' m');
    } else {
      parts.push((gained > 0 ? 'gained ' : 'lost ') + Math.abs(gained).toFixed(2) + ' s over these ' +
                 Math.round(GAIN.window_m) + ' m');
    }
    if (gap !== null && gap !== undefined) {
      parts.push(Math.abs(gap).toFixed(2) + ' s ' + (gap > 0 ? 'behind' : 'ahead of') + ' ' +
                 REF_NAME() + ' so far');
    }
    info.textContent = parts.join(' \u00b7 ');
  });
  for (const button of document.querySelectorAll('[data-gainlap]')) {
    button.addEventListener('click', () => {
      state.lap = Number(button.dataset.gainlap);
      render();
    });
  }
  if (LINKED) {
    ZoomPan(map, {
      dragPans: true,
      wantsBox: (event) => event.shiftKey,
      zoomAt: (factor, fx, fy) => { zoomAt(factor, fx, fy); },
      panBy: (dx, dy) => { panBy(dx, dy); },
      boxZoom: (x0, y0, x1, y1) => { boxZoom(x0, y0, x1, y1); },
      reset: () => { resetView(); },
      click: null
    });
    window.gainSync(VIEW);
  } else {
    ZoomPan(map, {
      dragPans: true,
      wantsBox: (event) => event.shiftKey,
      zoomAt: (factor, fx, fy) => { zoomLocal(factor, fx, fy); },
      panBy: (dx, dy) => { panLocal(dx, dy); },
      boxZoom: (x0, y0, x1, y1) => { boxLocal(x0, y0, x1, y1); },
      reset: () => { resetLocal(); },
      click: null
    });
    document.addEventListener('themechange', () => { render(); });
    render();
  }
})();
"""


def _capital(sentence: str) -> str:
    """A sentence that opens a paragraph on the Lines tab, with its first letter capitalised.

    The Report's ideal-lap paragraph starts lowercase (`your ideal lap is …`, G33's own words); on the
    Lines tab every note is a paragraph of its own and starts with a capital (`The ideal lap — …`), so
    the same sentence is capitalised by the page that prints it there. One sentence, one place it is
    built (`core.ideal_reason`).
    """
    return sentence[:1].upper() + sentence[1:] if sentence else sentence


def _pb_line_note(pb: Any, folder: Any) -> str:
    """G35e's sentence — where the all-time best's line is, and the truth when it is nowhere (G49).

    A SimHub recording carries no x/z (B7), so a page with no x/z has no line for the PB either and
    says which folder does have one. v0.3.19 built that sentence from `pb.native_folder or pb.folder`,
    which names the right folder only while a native recording of the PB's drive is on disk: on a
    SimHub drive whose all-time best is **its own lap** — its drive has no native twin, so
    `native_folder` is `None` — the sentence said that same SimHub folder "recorded x/z", which it
    never did (found on the v0.3.19 release, F6, FIX-LIST G49). The three
    answers now, in the words G44's ideal line already uses for the same situation:

    * a native recording of the PB's drive is on disk → name it (G35e's words, unchanged);
    * the PB is this very folder's lap and this folder has no x/z → say so; there is nothing to open;
    * no native recording of that drive is on disk → say so, and name no folder that cannot be opened.

    One function, so the page's sentence and its test read the same three cases.
    """
    from pathlib import Path

    from core.pb_overlay import _same_folder
    from laps.pb import NATIVE_SOURCES

    label = _esc(pb.label())
    native = getattr(pb, "native_folder", None)
    own = getattr(pb, "folder", None)
    here = Path(folder) if folder is not None else None
    where = Path(native) if native is not None else None
    if where is not None and not _same_folder(where, here):
        return (f"<p class='muted'>The all-time best — {label} — has a line in "
                f"<span class='mono'>{_esc(where.name or str(where))}</span>, which recorded x/z; "
                f"open that drive's Lines tab to see it against this one's laps.</p>")
    if where is not None:
        # the PB is this very folder's lap, and this folder's rows carry no x/z either: nothing to open
        return (f"<p class='muted'>The all-time best — {label} — is this drive's own lap, and its "
                f"rows carry no x/z either, so its line cannot be drawn here.</p>")
    source = str(getattr(pb, "source", "") or "")
    because = ("recorded through SimHub, which records no x/z"
               if source and source not in NATIVE_SOURCES else "carries no x/z")
    same = _same_folder(Path(own) if own is not None else None, here)
    if same:
        body = f"is this drive's own lap, {because}"
    else:
        name = Path(own).name if own is not None else "another folder"
        body = f"is a lap of <span class='mono'>{_esc(name)}</span>, {because}"
    return (f"<p class='muted'>The all-time best — {label} — {body}; no native recording of that "
            f"drive is on disk to draw its line from.</p>")


# ------------------------------------------------------------------------------------- the line view
#: The words the ideal's legend row carries while its line is being built (v0.3.30).
#:
#: The rig, 2026-12-07, item 4: *"the driver saw the page go blank for seconds when ticking 'ideal'"*
#: and, asking for the fix, *"the page keeps showing the laps while the ideal loads, with a short
#: 'building the ideal…' note"*. The page already arrives in two parts (`lines_body_parts`), so the
#: laps are drawn and interactive while `build_line` reads its sixteen laps — but nothing on the page
#: said so: the ideal's row appeared complete, its line simply was not there yet, and a build the rig
#: measures at 23-36 s while the warm-up runs looked like a page that had failed. So the row keeps its
#: place (the driver's rule for displays: no moved element) and **the note sits exactly where the
#: row's own numbers go**; the second part's script replaces it with them when the line arrives
#: (`_ideal_push_js`), and clears it when the line could not be drawn after all, so it never sticks.
IDEAL_WAITING = "building the ideal\u2026"

#: Is the ideal's line fetched **after** the page, rather than built inside the page's own request?
#: On by default (v0.3.30, the rig's item 4: the page took 23.2 s and 35.9 s with the ideal while the
#: warm-up ran, and went blank doing it). `SIMCOACH_IDEAL_DEFERRED=0` puts it back inline, which is
#: what a measurement of the inline path needs and what the regression test pins both ways.
IDEAL_DEFERRED_SETTING = "SIMCOACH_IDEAL_DEFERRED"


def ideal_deferred() -> bool:
    """Should a page be sent before its ideal lap exists? Read at call time, so a test can flip it."""
    import os

    return os.environ.get(IDEAL_DEFERRED_SETTING, "1").strip() != "0"


def _ideal_fetch_js(session_id: str) -> str:
    """The script that asks for the ideal's own address and runs the push it answers with.

    The page has already been sent and drawn: the laps are on the map, the legend's ideal row says
    `IDEAL_WAITING`, and this asks `GET /session/<id>/ideal` — the page's second half on its own,
    `core.serve.session_ideal_fragment`, the same bytes the page used to carry inline. Its answer is
    `<script>…</script>`; a script inserted with `innerHTML` does not run, so the text is moved into a
    **new** `script` element and appended, which does. That element is the push (`_ideal_push_js`): it
    adds the entry to `LINES.laps`, writes the row's own numbers over the note, and calls `render()`.
    One route, one payload, one renderer — the browser draws exactly what the server built.

    `location.search` is forwarded, so the laps ticked when the page was asked for are the laps the
    line is spliced from: the route takes the page's own `laps=`/`lap=` and ignores the rest.
    """
    url = "/session/" + quote(str(session_id), safe="") + "/ideal"
    return ("(function () {\n"
            "  var url = " + json.dumps(url) + " + (window.location.search || '');\n"
            "  function note(text) {\n"
            "    var waiting = document.getElementById('idealwait');\n"
            "    if (waiting) waiting.textContent = text;\n"
            "  }\n"
            "  if (typeof fetch !== 'function') { return; }\n"
            "  fetch(url, {credentials: 'same-origin', headers: {'Accept': 'text/html'}})\n"
            "    .then(function (r) { return r.ok ? r.text() : ''; })\n"
            "    .then(function (text) {\n"
            "      if (!text) { note(''); return; }\n"
            "      var host = document.createElement('div');\n"
            "      host.innerHTML = text;\n"
            "      var found = host.querySelector('script');\n"
            "      if (!found) { note(''); return; }\n"
            "      var node = document.createElement('script');\n"
            "      node.textContent = found.textContent;\n"
            "      document.body.appendChild(node);\n"
            "    })\n"
            "    .catch(function () { note(''); });\n"
            "})();")


class IdealPlan(NamedTuple):
    """What the Lines tab knows about the ideal lap **before a lap is read** — one answer, two callers.

    `core.serve` asks it for the page's shell (the tick box, the legend's row, the two sentences) and
    again for the ideal's own address (`core.serve.session_ideal_fragment`, the second half on its
    own). One function, so the page and a re-fetch of the line cannot disagree about whether there is
    a line to offer, or about the words that say why there is not (G35d/G47/G50).
    """

    ideal: Any = None
    #: the folders the Report's own ideal-lap sentence is built from (`ideal_overlay.report_folders`)
    folders: list[Path] | None = None
    #: `ideal_overlay.offer`'s answer: is there a box to tick and a line to draw here
    open: bool = False
    #: why not, when the ideal exists and cannot be drawn here (printed where the driver asked)
    reason: str | None = None
    #: G50: there is no ideal lap at all for this drive, and this is the sentence saying why. It is
    #: printed whether or not `?withideal=1` is set — there is no box to tick and no number to print —
    #: and it is the Report's own sentence (`core.ideal_reason`, one function for both pages).
    missing: str = ""
    #: G47: the ideal lap exists but part of its line cannot be drawn (a sector whose drive recorded
    #: no x/z); this is the sentence naming those sectors and that drive, printed below the map.
    gap: str | None = None
    #: **The kept ideal answer this plan was read from** (the rig's item 7), when it was:
    #: `{"digest", "contributors", "lean"}`, `core.serve.stored_ideal_answer`'s record. It is what lets
    #: the ideal's own address build the chunk's key — the digest and the laps the ideal was drawn
    #: from — without `analysis.theory` answering in this process. `ideal` is a marker in that case
    #: (`core.serve.IdealAnswer`), never a `TheoreticalBest`: nothing may splice a line from it, and
    #: `core.serve.session_ideal_fragment` asks the theory again if the chunk it names is not on disk.
    answer: dict[str, Any] | None = None


def ideal_plan(folder: Path | None, *, sentences: bool = True, stored: bool = True) -> IdealPlan:
    """The ideal lap, the offer and the two sentences — `core.ideal_overlay`'s own answers, once.

    Costs what it cost before (`ideal_lap` + `offer_and_note`, both no lap read); what is new is that
    it is asked in one place. A page without the line is not an error (§13 D1), so every failure here
    is a page with no box rather than a 500 — the rule the block it replaces followed.

    **`sentences=False` is the address's half** (v0.3.34, the rig's §6). `/session/<id>/ideal`
    answers with the line or with **nothing**, and the words that say why are the *page's* (it prints
    them where the driver asked for the line) — so the address never needs them. That matters because
    the sentence is the expensive half on a drive with no x/z of its own: naming the drive that holds
    the line is `_simhub_sentence`, which reads the family's corpus, and the corpus is what the rig
    spent 2.36-2.51 s on, on every ask, to answer "". With `sentences=False` the drive's own line
    (`ideal_overlay.has_own_line`) settles it: no frame, no line, whatever the pool says.

    **And the answer itself is kept** (v0.3.35, the rig's item 7). `core.serve.stored_ideal_answer`
    reads it out of the drive's container — the digest `analysis.theory.answer_digest` names, the
    laps the ideal was drawn from, `lean` — and on a hit this whole function is a container read and
    `has_own_line`: no `ideal_lap`, no `theoretical_best`, no family corpus, and (when the kept empty
    answer says so) not even the drive's report. That is `sentences=False`'s half only: the page's own
    plan needs the **sectors** (the legend's clock, the offer, the two sentences), which the record does
    not carry, so a Lines page still asks the theory for its shell — and its ideal half, the half the
    rig measures at 0.76-0.98 s, is the half that is free.
    """
    if folder is None:
        return IdealPlan()
    try:
        from core import ideal_overlay

        #: **"this drive has no ideal" is an answer, and it is kept** (v0.3.35, the rig's item 4):
        #: `ideal_lap` over the family cost the rig **63.82 s** on its 16:04 drive and **2.34 s** warm,
        #: and it answered "nothing to add up" both times. The kept sentence is a function of the drive,
        #: its laps and its family (`core.serve.no_ideal_key`), so the driver recording another drive on
        #: the same car and track is a new question and the answer is worked out again.
        from core import serve as _serve

        kept = _serve.stored_no_ideal(folder)
        if kept is not None:
            return IdealPlan(missing=kept)
        #: **The ideal's own answer is kept beside the drive's verdicts** (the rig's item 7). Asked
        #: **before** the theory, and only where the answer is the whole question: `sentences=False`
        #: is `GET /session/<id>/ideal`, which needs to know whether there is a line to splice here
        #: (`has_own_line`, this drive's own channels) and, if there is, the bytes of the line the
        #: chunk store holds. The **page's** plan is not answered here — its offer and its sentences
        #: are `offer_and_note`'s, which need the sectors themselves — so a Lines page still asks the
        #: theory for its legend row, and its ideal half is the half that is free.
        #:
        #: `stored=False` is the same question asked of the theory (`core.serve.session_ideal_fragment`
        #: asks it when the chunk the record names is not on disk).
        if stored and not sentences:
            answer = _serve.stored_ideal_answer(folder)
            if answer is not None:
                marker = _serve.IdealAnswer(answer)
                #: this drive's own half first, and it costs this drive's channels and no other
                #: folder (`has_own_line`): a SimHub window cannot draw a line at all, so its
                #: `/ideal` is empty without the theory **and** without the drive's report
                if not ideal_overlay.has_own_line(folder):
                    return IdealPlan(ideal=marker, open=False, answer=answer)
                #: ...then "the ideal exists and cannot be drawn here" (an untrusted sum, or every
                #: sector measured in a drive with no x/z), which is an answer like "no ideal" is
                #: (`NO_LINE_SLOT`): kept, it answers the address before the report is built
                if _serve.stored_no_line(folder, answer) is not None:
                    return IdealPlan(ideal=marker, open=False, answer=answer)
                return IdealPlan(ideal=marker, open=True, answer=answer)
        # this is the shell's expensive ask (the theoretical best over the pool — 34.8 s cold on
        # `.scratch/j4/rigpool`, 0.1-0.25 s once its grid store is warm). It is the page's own work
        # and the warm-up builds the same answer for other drives, so the sweep yields while it runs
        # (`core.warm.serving_page`); inside the sweep itself the mark is a no-op.
        with _page_work("the ideal's answer", folder):
            ideal = ideal_overlay.ideal_lap(folder)
        if ideal is None:
            # G50: there is no ideal lap at all; say why in the driver's words
            from core import ideal_reason as ideal_why

            missing = ideal_why.nothing_to_sum(folder)
            _serve.keep_no_ideal(folder, missing)
            return IdealPlan(missing=missing)
        if not sentences and not ideal_overlay.has_own_line(folder):
            #: **no line can be drawn here, and this drive is the whole reason** (v0.3.34, the rig's
            #: §6). `_plan` answers `no-frame` for this shape before it looks at a single sector, so
            #: the offer is `False` whatever the pool holds — and the pool is the expensive half (every
            #: drive of the family, summarised: 2.36-2.51 s on the rig's 97-drive pool, on every ask).
            #:
            #: Asked **only when no sentence is wanted** (`sentences=False`, i.e. `GET …/ideal`): the
            #: page prints the sentence, the sentence needs the corpus, and `_plan` asks this drive the
            #: same question on its way to it — so on the page path this test would be work done twice
            #: and nothing saved (`tests/test_speed_budget.py` measured the 18 extra `stat` calls).
            return IdealPlan(ideal=ideal, folders=ideal_overlay.report_folders(), open=False)
        folders = ideal_overlay.report_folders()
        # G47: `offer` no longer refuses a drive whose line has holes in it — it offers the
        # stretches the recordings have, and the third answer is the sentence naming them
        opened, reason, gap = ideal_overlay.offer_and_note(ideal, folder, folders=folders)
        return IdealPlan(ideal=ideal, folders=folders, open=opened, reason=reason,
                         missing="", gap=gap)
    except Exception:                      # no ideal is a page without the line, never a 500 (§13 D1)
        return IdealPlan()


def _page_work(what: str, folder: "Path | None" = None) -> Any:
    """`core.warm.serving_page` — the page's own work, which the sweep yields to (v0.3.30).

    A one-line indirection so this module never has to care whether the sweep is switched off, in
    another process, or in this one: `core.warm` owns the rule, the mark and the stale belts. The
    folder travels with the mark so the sweep can see that **this** drive's line is already being
    built (`core.warm.page_building`) and not build it a second time beside the page.
    """
    from core import warm

    return warm.serving_page(what, folder=folder)


def ideal_second_half(geometry: dict, ideal: Any, folder: Path | None,
                      folders: list[Path] | None = None) -> str:
    """The ideal lap's own line — the Lines page's **second part**, and the whole of `/ideal`.

    This is the expensive half: `build_line` reads the traces of every lap the ideal's sectors were
    measured on (sixteen of them on the rig's Nordschleife), splices the line, bends each join along
    the track and measures the bands it is kept inside. None of it is needed to draw the page the
    driver clicked, so it runs after the shell has been sent, and the browser gets it as one more
    script: the entry pushed into the same `LINES.laps` the page already drew from, the note in the
    ideal's legend row replaced by the row's own numbers, and one `render()`.

    `core.serve.session_ideal_fragment` asks for exactly this function, so the ideal has one builder
    whether it arrives with the page or on its own address (v0.3.30).
    """
    said: list[str] = []
    entry: dict[str, Any] | None = None
    with _page_work(f"the ideal line of {getattr(folder, 'name', None) or 'a drive'}", folder):
        try:
            from core import ideal_overlay

            drawn = ideal_overlay.with_ideal_line(geometry, ideal, folder, folders=folders)
            block = drawn.get("ideal") or {}
            entry = next((lap for lap in drawn.get("laps") or [] if lap.get("ideal")), None)
            if not block.get("added") and block.get("reason"):
                # the splice read the laps and one of them had no x/z after all: the page says which
                # drive it was rather than showing a box that drew nothing
                said.append(f"<p class='muted'>{_esc(block['reason'])}</p>")

        except Exception:                  # an ideal that cannot be drawn is not drawn, never a 500
            entry = None
    return "".join(said) + "<script>" + _ideal_push_js(entry, _ideal_numbers(ideal)) + "</script>"


def _ideal_numbers(ideal: Any) -> str:
    """The words the ideal's legend row carries once its line is there — its clock, as the Report says it.

    One source with the row's own stub (`_ideal_legend_stub` reads `ideal.time_s` through the same
    `laps.pb._clock`), so the row the page paints first and the row the arrived line completes state
    the same time.
    """
    from laps.pb import _clock as clock

    time_s = getattr(ideal, "time_s", None)
    return clock(float(time_s)) if isinstance(time_s, (int, float)) else ""


def lines_body(report: dict, geometry: dict, chosen: list[int], session_id: str,
               lap: int | None, focus: dict | None, corners: list[dict] | None = None,
               hide_invalid: bool = False, gain: dict | None = None,
               replay: dict | None = None, *, pb: Any = None, with_pb: bool = False,
               folder: Path | None = None, with_ideal: bool = False) -> str:
    """The Lines tab's markup, whole — `lines_body_parts` joined (`session_page` streams the two)."""
    shell, tail = lines_body_parts(report, geometry, chosen, session_id, lap, focus, corners,
                                   hide_invalid, gain, replay, pb=pb, with_pb=with_pb,
                                   folder=folder, with_ideal=with_ideal)
    return shell + tail()


def lines_body_parts(report: dict, geometry: dict, chosen: list[int], session_id: str,
                     lap: int | None, focus: dict | None, corners: list[dict] | None = None,
                     hide_invalid: bool = False, gain: dict | None = None,
                     replay: dict | None = None, *, pb: Any = None, with_pb: bool = False,
                     folder: Path | None = None, with_ideal: bool = False,
                     friend: Any = None, friend_control: str = "",
                     friend_note: str = "") -> tuple[str, Any]:
    """The Lines tab: the 2D top view, opening on the corner that lost the most (G2 graph 15).

    `gain` is graph 6 (`analysis.charts.gain_map`): the same tab carries the second track view, the
    lap coloured by the time it gained or lost. It is drawn from the same camera as the line view, so
    the zoom bar and the corner buttons move both; a session with no x/z gets the straight strip and
    keeps the sentence that says why (B7) — the strip is still a map of where the time went.

    G44 (driver, 2026-12-02): the ideal lap is **one more line** here — a splice of the sectors
    `analysis.theory.theoretical_best` answers, from the same call the Report's sentence makes
    (`core.ideal_overlay.ideal_lap`), in its own colour, unticked until `?withideal=1`. It is offered
    only where it can be drawn (`core.ideal_overlay.offer`), and where it cannot the page says why —
    the drive and the sector when a recording has no x/z, the Report's own reason when the sum may not
    be quoted (G35d), and G35e's sentence naming the drive that does have a line when this one was
    recorded through SimHub.

    **Two halves, and the ideal's line is in the second** (design §3 D, 2026-12-03). The rig measured
    the page the driver actually clicks: 0.3–0.4 s for Lines without the ideal line and **2.9–3.0 s**
    with it, because `build_line` splices the line out of sixteen laps' traces and the trace cache held
    eight. So the first half is the page — the tick boxes, the legend, the corner buttons, the map and
    the script that draws the laps — and the second is the ideal: its entry pushed into the same
    `LINES.laps` payload (`LINES.laps.push(…)`), the notes it makes, and one `render()`. The page the
    browser gets is the page it always got, byte for byte; what changes is that the click no longer
    waits for the line. `lines_body()` joins the two, so every caller that is not the server — a test,
    an export — sees one string exactly as before.
    """
    laps = geometry.get("laps") or []
    gain = gain or {}
    # G44: the ideal lap, asked for once, from the Report's own call. `can_offer` costs no lap read:
    # the page has to know whether there is a box to offer before the driver ticks anything.
    # v0.3.30: the answer, the offer and the two sentences are one function now — the Lines page
    # and the ideal's own address (`core.serve.session_ideal_fragment`) ask it the same way, so a
    # re-fetch of the line can never disagree with the page it belongs to.
    plan = ideal_plan(folder)
    ideal_lap = plan.ideal
    ideal_folders = plan.folders
    ideal_open = plan.open
    ideal_reason = plan.reason
    ideal_missing = plan.missing
    ideal_gap = plan.gap
    # G35c (rig, 2026-12-03): the drive that holds the PB already draws it — the ★ lap in the list
    # below — so `?withpb=1` on it adds nothing (`_pb_own_drive` is the tick box's own rule).
    show_pb = bool(with_pb) and pb is not None and folder is not None \
        and not _pb_own_drive(pb, folder, report.get("laps") or [])
    if show_pb and friend is None:
        # G40 (b), rig 2026-12-04: the 15:47 drive keeps one lap — lap 3, the invalid one — so the
        # coloured map had nothing of this drive to compare with and measured that lap against
        # itself ("Time gained and lost — lap 3 against lap 3"). With the PB ticked, the lap the
        # driver compares with is the PB: the map is measured against it and says so by name.
        # A friend's lap chosen as the reference is the driver's explicit yardstick: it wins.
        gain = _gain_against_pb(folder, chosen, gain, pb)
    own_laps = [entry for entry in laps if not entry.get("friend")]
    if not own_laps or not any(any(v is not None for v in entry.get("x_m") or [])
                               for entry in own_laps):
        pb_note = "" if pb is None else _pb_line_note(pb, folder)
        # G44: there are no tick boxes on this page at all, so the ideal lap's own answer is printed
        # whether or not `?withideal=1` is set — the same way G35e's PB sentence is. G50 adds this
        # drive's own answer when it has no ideal lap at all: `ideal_missing` is the sentence saying
        # why, and it carries no number.
        ideal_note = (f"<p class='muted'>{_esc(_capital(ideal_reason or ideal_missing))}</p>"
                      if (ideal_reason or ideal_missing) else "")
        return ("<p class='muted'>No x/z positions in this session, so there is no line to draw. "
                "AMS2 records them through the native source, not through SimHub.</p>"
                + friend_control + friend_note
                + pb_note
                + ideal_note
                + "<p class='muted'>There is nothing to replay either: the ghost replay drives "
                  "one dot per ticked lap round the track, and a track needs x/z.</p>"
                + "<script>" + _interaction_js() + "</script>"
                + _gain_panel(report, gain, chosen, corners, strip=True), _no_tail)
    view = _view_box(laps, focus)
    for entry in laps:
        # a friend's line is another drive's lap: this drive's corner marks would name the wrong
        # places on it, exactly like the all-time best's line below
        entry["marks"] = [] if entry.get("friend") else _line_marks(report, entry.get("number"))
    if show_pb:
        # G33 (h): the all-time best's line, and its ghost dot in the replay. It is joined **after**
        # this drive's marks: the braking/turn-in/apex texts are this drive's analysis of its own
        # corners, and putting them on another drive's line would name the wrong places.
        try:
            from core.pb_overlay import with_pb_line, with_pb_replay
            geometry = with_pb_line(geometry, pb, folder, label=pb.label())
            if replay is not None:
                replay = with_pb_replay(replay, pb, folder, label=pb.label())
            laps = geometry.get("laps") or []
            for entry in laps:
                if entry.get("pb"):
                    entry["marks"] = []
        except Exception:                  # a PB that cannot be drawn is not drawn, never a 500
            geometry, laps = geometry, geometry.get("laps") or []
    show_ideal = bool(with_ideal) and ideal_open and ideal_lap is not None
    notes: list[str] = []              # what the page says without drawing the line
    if ideal_gap:
        # G47 (driver, 2026-12-02): the holes in the ideal lap's line are named **without** the
        # switch. "Today such a drive shows no box and no sentence, and the reason appears only when
        # ?withideal=1 is typed in the address bar" — so the box is offered and this sentence is on
        # the page whether or not it is ticked. It costs what `offer` costs: no lap is read here.
        notes.append(f"<p class='muted idealgap'>{_esc(ideal_gap)}</p>")

    if not show_ideal:
        if ideal_missing:
            # G50: a drive with **no ideal lap at all** says why on every Lines page, because there
            # is no box to tick and no number to print — the hidden `?withideal=1` is not the only
            # door to it.
            notes.append(f"<p class='muted'>{_esc(_capital(ideal_missing))}</p>")
        elif with_ideal and ideal_reason:
            # a drive whose ideal exists and cannot be drawn says why where the driver asked for the
            # line; without the switch the page is what it was (G44, "no change when it is not
            # ticked")
            notes.append(f"<p class='muted'>{_esc(ideal_reason)}</p>")
    ideal_note = "".join(notes)

    def tail() -> str:
        """The ideal lap's own line — drawn **after** the page is on its way (design §3 D).

        The body is `ideal_second_half` (v0.3.30): the same bytes, and the same builder the
        ideal's own address uses (`core.serve.session_ideal_fragment`), so the line the browser
        receives with the page is the line it would receive by asking for it.

        **And since v0.3.30 it asks for it** (rig 2026-12-07, item 4). Building the splice inside
        the page's own request is what made a page wait 23.2 s — 35.9 s the second time — and paint
        nothing until it was done. So the page goes out with the laps, the ideal's row says
        `IDEAL_WAITING`, and `_ideal_fetch_js` asks `GET /session/<id>/ideal` for the second half and
        runs the push it answers with. `SIMCOACH_IDEAL_DEFERRED=0` builds it inline again, which is
        what a measurement of the old path needs.
        """
        if not show_ideal or ideal_lap is None:
            return ""
        if ideal_deferred():
            return "<script>" + _ideal_fetch_js(session_id) + "</script>"
        return ideal_second_half(geometry, ideal_lap, folder, ideal_folders)
    _name_pb_entries(geometry)
    # the aerial picture under the line, when this track has one in the cache (never a download
    # here: `picture_state` reads the small record and opens the picture file, nothing else)
    from core import satellite
    picture_state = satellite.pictures_state(report.get("game"), report.get("track"),
                                              report.get("layout"))
    picture_estimates = satellite.estimates_for(folder, report, picture_state,
                                                kinds_wanted=(picture_state["choice"],))
    focus_payload = None
    if focus and focus.get("entry_m") is not None and focus.get("exit_m") is not None:
        focus_payload = {"label": focus.get("label"), "lost": focus.get("lost") or 0.0,
                         "from_m": max(0.0, float(focus["entry_m"]) - 150.0),
                         "to_m": float(focus["exit_m"]) + 150.0}
    payload = {"laps": laps, "view": view, "colours": list(COLOURS), "focus": focus_payload,
               "reference": geometry.get("reference"),
               "reference_foreign": bool(geometry.get("reference_foreign")),
               "reference_key": geometry.get("reference_key"),
               "reference_name": geometry.get("reference_name"),
               #: G25: the lap the ★ goes on — the reference only while it is a valid timed lap
               "best": report.get("best_lap"),
               #: the picture under the line for the remembered choice: its URL, pixel size,
               #: pixel-to-game matrix and the source's attribution, or None when none is placed
               "picture": satellite.active_payload(session_id, picture_state),
               "pictureChoice": picture_state["choice"]}
    replay_bar, replay_payload = _replay_panel(geometry, replay, report.get("best_lap"),
                                               answers=(report.get("laps") or [])
                                                       + (report.get("missing") or []),
                                               # G39: on the drive that holds the PB the replay
                                               # names it "★ PB lap 4", not "★ lap 4"
                                               own_pb=_own_pb_lap(pb, folder,
                                                                  report.get("laps") or []))
    buttons = []
    whole_lap = "<button data-line='0:0'>whole lap</button>"
    for corner in (corners or [])[:10]:
        start, end = corner.get("entry_m"), corner.get("exit_m")
        if start is None or end is None:
            continue
        # what the map says once this button has been pressed: the loss of this corner, as the bars have it
        lost = float(corner.get("time_lost_s") or 0.0) + float(corner.get("carry_lost_s") or 0.0)
        buttons.append(f"<button data-line='{float(start) - 40:.0f}:{float(end) + 80:.0f}' "
                       f"data-lost='{lost:.3f}'>"
                       f"{_esc(corner.get('name') or corner.get('label'))}</button>")
    header = (f"<p class='muted'>the line of each ticked lap, each its own colour"
              + (f"; opening on <b>{_esc(focus['label'])}</b> ({focus['entry_m']:.0f} m, "
                 f"{focus['lost']:+.2f} s lost there)" if focus else "")
              + ". Small marks on each line: a red square where that lap braked, a thin diagonal "
                "where it turned in, a dot at its apex, a cross where it got back on the power. "
                "Hover the map to read where each line sits, in metres from the best lap's line.</p>")
    # G44: the legend carries the ideal's own row in the page the driver gets first. The row is
    # the ideal's label, clock, colour and key — all four are known before a lap is read, so the
    # legend does not wait for the line and does not move when the line arrives.
    legend_laps = laps
    if show_ideal:
        from core import ideal_overlay as overlay_mod

        legend_laps = list(laps) + [_ideal_legend_stub(ideal_lap, overlay_mod)]
    return (
        "<div class='tabbody'>"
        + lap_checkboxes(report.get("laps") or [], chosen, session_id, "lines", lap, hide_invalid,
                         pb=pb, with_pb=show_pb, folder=folder,
                         ideal=ideal_lap if ideal_open else None, with_ideal=show_ideal,
                         best=report.get("best_lap"))
        + friend_control + friend_note
        + lap_legend(legend_laps, report)
        + ideal_note
        + header
        + "<div class='zoombar'><span class='muted'>zoom</span>"
          "<button id='zoomout' title='zoom out'>&minus;</button>"
          "<input id='zoomslider' type='range' min='0' max='100' value='0' title='zoom'>"
          "<button id='zoomin' title='zoom in'>+</button>"
          "<button id='zoomreset' title='whole lap'>reset</button>"
          " <span class='muted'>wheel zooms, drag pans, shift-drag draws a box, "
          "middle-drag pans, double-click shows the whole lap</span></div>"
        + "<div class='zoombar'><span class='muted'>corner</span> "
        + _fold(whole_lap, buttons, "corner") + "</div>"
        + replay_bar
        + satellite.panel_html(session_id, picture_state, lap=report.get("reference_lap"),
                               estimates=picture_estimates)
        + "<style>" + _LINES_HOVER_CSS + "</style>"
        + "<div class='linemapwrap'>"
          "<svg id='lineview' viewBox='0 0 980 520' class='trackmap' "
          "preserveAspectRatio='xMidYMid meet'></svg>"
          "<div id='lineinfo' class='linehover'>&nbsp;</div>"
          "</div>"
        + "<script>const LINES = " + _in_script(payload) + ";</script>"
        + "<script>" + _interaction_js() + "</script>"
        + "<script>" + _cursor_js() + "</script>"
        + "<script>" + _lines_script() + "</script>"
        + "<script>" + satellite.controls_js() + "</script>"
        + "<script>const REPLAY = " + _in_script(replay_payload) + ";</script>"
        + "<script>" + _replay_script() + "</script>"
        + _gain_panel(report, gain, chosen, corners)
        + "</div>",
        tail,
    )


def _no_tail() -> str:
    """A page whose second half is empty (the Lines tab of a drive with no x/z to draw)."""
    return ""


def _ideal_legend_stub(ideal: Any, overlay: Any) -> dict:
    """The ideal lap's legend row, without its line (design §3 D).

    `lap_legend` reads exactly four things off a flagged entry — its label, its clock, its colour and
    its key — and all four are properties of the ideal lap's *answer*, not of the polyline spliced from
    it. So the row is built here, from the ideal's own object, and the legend is complete before the
    line is drawn; `_key` is `core.ideal_overlay`'s own, so the row's `data-lap` is the key the entry
    that arrives later carries.

    **`waiting`** (v0.3.30) is the note that stands in the row's number slot until the line
    arrives: the row's place and the row's clock are already known, so the only thing the driver does
    not have yet is the line, and `IDEAL_WAITING` says which wait the driver is in. `_ideal_push_js` replaces
    it with the row's own numbers, in the same slot, so nothing moves.
    """
    from laps.pb import _clock as clock

    time_s = getattr(ideal, "time_s", None)
    return {
        "ideal": True,
        "colour": overlay.IDEAL_COLOUR,
        "label": overlay.ideal_label(ideal),
        "time_text": clock(float(time_s)) if isinstance(time_s, (int, float)) else "\u2014",
        "key": overlay._key(ideal),
        "waiting": IDEAL_WAITING,
    }


def _ideal_push_js(entry: dict | None, numbers: str = "") -> str:
    """The script that adds the ideal lap to a page already drawn: push it, then `render()`.

    The payload is the entry `core.ideal_overlay.build_line` made — the same object the page used to
    carry inline — so the line the browser draws is the line the server built: one more entry in the
    `LINES.laps` the map already read, and one redraw. `</` is escaped so a `</script>` can never
    appear inside the JSON, and the guard leaves a page whose own script did not run untouched.

    **And the note goes** (v0.3.30). The shell put `IDEAL_WAITING` in the ideal's legend row
    (`.idealwait`); the line replaces it with the row's own numbers (`numbers`, the clock the Report
    prints) in the row's own slot, so nothing moves when the line arrives. With `entry=None` — the
    splice read the laps and one of them had no x/z after all, and the sentence saying which is beside
    it — the note is cleared instead, because a page that is not building anything must not say it
    is. Both shapes open the same way, so the one regex a test uses to take the ideal's own script out
    of a page (`tests/test_g44_ideal_line.py`) still finds either.
    """
    if entry is None:
        return ("(function () {\n"
                "  if (typeof LINES === 'undefined' || !LINES || !LINES.laps) return;\n"
                "  var waiting = document.getElementById('idealwait');\n"
                "  if (waiting) waiting.textContent = '';\n"
                "})();")
    payload = _in_script(entry)
    text = _in_script(str(numbers or ""))
    return ("(function () {\n"
            "  if (typeof LINES === 'undefined' || !LINES || !LINES.laps) return;\n"
            "  LINES.laps.push(" + payload + ");\n"
            "  var waiting = document.getElementById('idealwait');\n"
            "  if (waiting) waiting.textContent = " + text + ";\n"
            "  if (typeof render === 'function') render();\n"
            "})();")


def _line_marks(report: dict, number: int | None) -> list[dict]:
    """G2b: the braking point, turn-in, apex and exit of every corner, in that lap's frame.

    The corner windows are found on the **reference** lap, so `entry_m`/`exit_m` are reference
    distances and a non-reference lap's own brake point and apex come from its zones. The reference
    lap itself has no measured differences (there is nothing to compare it with), so its marks are
    taken from another lap's corner list and its own `reference_*` values — otherwise the best lap,
    which is usually on screen, would be the one line with nothing marked on it.
    """
    per_lap = {entry.get("number"): entry for entry in report.get("per_lap") or []}
    entry = per_lap.get(number) or {}
    corners = entry.get("corners") or []
    own = bool(corners)
    if not corners:
        source = next((item for item in per_lap.values() if item.get("corners")), None)
        corners = (source or {}).get("corners") or []
    marks = []
    for corner in corners:
        label = corner.get("name") or corner.get("label") or ""
        zones = corner.get("zones") or {}
        if own:
            brake = corner.get("brake_point_m") or (zones.get("brake") or {}).get("brake_point_m")
            apex = (zones.get("apex") or {}).get("min_speed_at_m")
        else:
            brake = corner.get("reference_brake_point_m")
            apex = corner.get("reference_min_speed_at_m")
        if apex is None:
            apex = corner.get("apex_m")
        for distance, kind in ((brake, "brake"), (corner.get("entry_m"), "turn_in"),
                               (apex, "apex"), (corner.get("exit_m"), "exit")):
            if distance is None:
                continue
            marks.append({"d": round(float(distance), 1), "kind": kind, "label": label})
    return marks


def _fold(whole: str, rest: list[str], name: str) -> str:
    """G14: `whole lap` stays visible, the per-corner buttons fold behind one button.

    The driver's layout: "whole lap" as it is, then `Corners (51) ▸` which shows or hides the rest
    (including the "unnamed …" stretches). Collapsed by default, the choice remembered.
    """
    if not rest:
        return whole
    return (whole
            + f"<button id='cornerfold' data-count='{len(rest)}' data-name='{name}'>"
              f"Corners ({len(rest)}) ▸</button>"
            + "<span id='cornerbtns' hidden>" + "".join(rest) + "</span>")


def lap_legend(laps: list[dict], report: dict) -> str:
    """G2b: which colour is which lap, with its time — the checkboxes told the driver nothing.

    G21 item 4: the lap's ★ is wrapped in the switch's `.glint` class, so the one animation the
    Graphs and Lines legend gets — a glint, once, as the legend arrives — is the stylesheet's and not
    this builder's. The star is only ever on a valid timed lap (G25), and with the switch off the class
    draws nothing at all: the same star, in the same place, in the same words.
    """
    entries = {entry.get("number"): entry for entry in report.get("laps") or []}
    items = []
    for index, lap in enumerate(laps):
        number = lap.get("number")
        # G33 (g)/(h): a lap of another drive may share this drive's lap number, so the PB entry
        # carries its own measurements (`pb: true`) and is never looked up in this drive's rows.
        is_pb = bool(lap.get("pb"))
        # G44: the ideal lap is no lap of any drive — its own entry carries its own time and label
        is_ideal = bool(lap.get("ideal"))
        # a friend's lap the driver chose as the reference: another drive's lap, with its own name
        is_friend = bool(lap.get("friend"))
        flagged = is_pb or is_ideal or is_friend
        entry = lap if flagged else (entries.get(number) or {})
        colour = str(lap.get("colour") or COLOURS[index % len(COLOURS)])
        # G25: the ★ is the lap to chase, and only a valid timed lap is one — never the reference
        # just because it is the only lap the session has (`best_lap_number`)
        # G21 item 4: the star glints once as the legend arrives. The class is all this page
        # adds — `display: inline-block` and the one `@keyframes` are the switch's stylesheet
        # (`serve._MOTION_CSS`), so `calm`, `off` and reduced motion stay the switch's business and
        # nothing here has to know about them. The text around it is unchanged: `lap 3 ★`.
        star = (" <span class='glint'>★</span>"
                if not flagged and number == report.get("best_lap") else "")
        time_s = entry.get("time_s")
        # a series entry's `delta_s` is the *trace* (a list), not the lap's gap: the PB entry states
        # its own time and nothing else, and its gap is the trace the chart draws
        delta = None if flagged else entry.get("delta_s")
        if is_ideal:
            # G44: `ideal 1:42.013` — the driver's own words for this entry, and the same clock the
            # Report's sentence prints (`ideal.time_s`, the very object and not a second derivation)
            # v0.3.30: and while its line is being built the slot says so (`IDEAL_WAITING`),
            # in the row's own place — the arrival script replaces the words, never the row.
            bits = [str(entry.get("waiting") or entry.get("time_text") or "—")]
        else:
            bits = [f"{float(time_s):.3f} s" if time_s is not None else "—"]
        if delta is not None and float(delta) != 0.0:
            bits.append(f"{float(delta):+.3f} s")
        # G16a/G28: the legend states the same one sentence as the lap tables and the tick boxes —
        # for an invalid lap its validity sentence (an invalid lap is drawn, never hidden), and for a
        # valid lap the analysis believes hit something, that impact, in words that cannot be read as
        # "this lap was thrown away". A normal flying lap adds nothing.
        state = None if flagged else _lap_state(entry)
        if state:
            bits.append(state)
        # Where the lap's rows say something else, the sentence is in the tooltip: the chip is too
        # small to carry it, but the driver must not be left subtracting two numbers that do not
        # subtract (11:34 lap 2: 511.360 s, +12.373 s).
        why = entry.get("time_note")
        if flagged:
            name = _esc(str(lap.get("label") or lap.get("name") or "a friend's lap"))
        else:
            name = f"lap {number}"
        ident = (_esc(str(lap.get("key"))) if flagged and lap.get("key") else number)
        kind = " pblegend" if is_pb else (" ideallegend" if is_ideal else
                                          (" friendlegend" if is_friend else ""))
        #: v0.3.30: the span the arrival script fills — the ideal's row says what it is waiting
        #: for in the slot its numbers go in. An `id`, not a class: `document.getElementById` is what
        #: the page already uses everywhere, and the one script gate that *executes* a page
        #: (`tests/test_l14_page_scripts.py`'s DOM stub) has `getElementById` and no `querySelector`.
        #: There is exactly one ideal row on a page, so one id is what a browser needs.
        waiting = " id='idealwait' class='muted idealwait'" if lap.get("waiting") else " class='muted'"
        items.append(f"<span class='legenditem{kind}' data-lap='{ident}' "
                     f"title='click to show or hide {name}"
                     + (f" &#10;{_esc(why)}" if why else "") + "'>"
                     f"<span class='swatch' style='background:{colour}'></span>"
                     f"{name}{star} <span{waiting}>{_esc(' · '.join(bits))}</span></span>")
        # (LOCAL FIX L87: the bits are plain text — times and the lap's validity sentence, which quotes
        # the drive's own session.json — so they are escaped like the name and the tooltip)
    return "<div class='legend'>" + "".join(items) + "</div>" if items else ""


def _view_box(laps: list[dict], focus: dict | None) -> list[float]:
    """The window the map opens on: the worst corner's neighbourhood, else the whole lap."""
    points = [(x, z) for entry in laps for x, z in zip(entry.get("x_m", []), entry.get("z_m", []))
              if x is not None and z is not None]
    if not points:
        return [0, 0, 1, 1]
    if focus and focus.get("entry_m") is not None and focus.get("exit_m") is not None:
        lo, hi = focus["entry_m"], focus["exit_m"]
        near = [(x, z) for entry in laps
                for d, x, z in zip(entry.get("distance_m", []), entry.get("x_m", []),
                                   entry.get("z_m", []))
                if x is not None and z is not None and lo - 150 <= d <= hi + 150]
        if len(near) >= 8:
            points = near
    return _bounds(points)


def _bounds(points: list[tuple[float, float]]) -> list[float]:
    xs = [point[0] for point in points]
    zs = [point[1] for point in points]
    pad = max((max(xs) - min(xs)) * 0.08, (max(zs) - min(zs)) * 0.08, 10.0)
    return [min(xs) - pad, min(zs) - pad, max(max(xs) - min(xs), 1.0) + 2 * pad,
            max(max(zs) - min(zs), 1.0) + 2 * pad]


# ------------------------------------------------------------------------- G21: the ghost replay
def _and_list(items: list[str]) -> str:
    """`a`, `a and b`, `a, b and c` — how the page already lists things in a sentence."""
    if len(items) <= 1:
        return items[0] if items else ""
    return ", ".join(items[:-1]) + " and " + items[-1]


def _lap_id(entry: dict) -> Any:
    """What one drawn lap is keyed by inside a payload: its PB `key`, else its lap number.

    A PB from another drive keeps its own lap number (G33) and that number can also be a lap of this
    drive, so the number cannot be the key the replay's clocks, gaps and rows are looked up by — two
    laps would share one. `core.pb_overlay` gives the flagged entry `key = pb:<session>:<lap>` for
    exactly this; every plain lap is still keyed by its number (G35c).
    """
    key = (entry or {}).get("key")
    return key if key not in (None, "") else (entry or {}).get("number")


def _replay_skips(skipped: list[tuple[str, str]]) -> str:
    """G23: the sentence that names every ticked lap the replay cannot drive, and why.

    A lap that cannot be driven is left out of the replay and said so in words — it is never drawn
    as a dot that stands still while the others drive (a dead dot reads as a car that stopped).
    The name is the lap's own (`lap_name`): `lap 3` for a lap of this drive, `PB 7:21.171` for the
    all-time best, which is never called by a number of a drive it is not in (G35c).
    """
    if not skipped:
        return ""
    parts = [f"{name} {why}" for name, why in skipped]
    if len(parts) == 1:
        return parts[0] + ", so it is left out of the replay"
    return "; ".join(parts) + " — they are left out of the replay"


def _replay_full_lap(answer: dict | None) -> bool:
    """G27: is this lap a full lap — one the Report's own "vs best" column gives a gap to?

    The rule is `analysis.report.build_report`'s, not a comparison of clocks: a gap is measured only
    for a lap whose `type` is `timed` and which carries no `not_a_lap` note (a recording that jumped
    or stood still inside the lap is not a lap to compare). An `out` lap, an `in` lap or a pit entry
    gets none — it only reached the line sooner because it drove through the pit lane. `answer` is
    that lap's row from the Report (`report["laps"]`/`report["missing"]`); a lap this build has no
    row for is taken as a full lap, so a caller that passes no rows keeps v0.3.13's sentence.
    """
    if not isinstance(answer, dict):
        return True
    return str(answer.get("type") or "timed") == "timed" and not answer.get("not_a_lap")


def _replay_kind(answer: dict | None) -> str:
    """What the replay calls a lap it gives no gap to: "an in-lap", "an out-lap", "not a full lap"."""
    lap_type = str((answer or {}).get("type") or "")
    if lap_type == "in":
        return "an in-lap"
    if lap_type == "out":
        return "an out-lap"
    if lap_type == "link":
        from laps.classify import LINK_KIND

        return f"the {LINK_KIND}"
    return "not a full lap"


def _replay_no_gap(kinds: list[tuple[str, str]]) -> str:
    """G27: "lap 6 is an in-lap, no gap" — one clause per lap, and a plural that reads as one.

    The driver's own example, to the letter for one lap; two or more are still one clause, so the
    sentence cannot read as a list of gaps with a hole in it. `kinds` is `(name, kind)` — the lap's
    own name (`lap 6`, or `PB 7:21.171`, G35c), never a number it does not have on this drive.
    """
    items = [f"{name} is {kind}" for name, kind in kinds]
    if not items:
        return ""
    if len(items) == 1:
        return items[0] + ", no gap"
    neither = "neither" if len(items) == 2 else "none of them"
    return _and_list(items) + f", so {neither} gets a gap"


def _replay_ending(star: Any, star_name: str, others: list[Any], gaps: dict[Any, float],
                   rows: dict[Any, dict], names: dict[Any, str] | None = None) -> str:
    """G27: the closing sentence — a gap for every full lap, a name and "no gap" for every other.

    A full-lap replay's sentence is byte for byte v0.3.13's (`finished — lap 4 +2.150 s, ★ lap 3;
    the laps' own clocks, pauses taken out`), because the gaps and the ★ are built exactly where
    they were. What G27 adds is the clause about the dots that are not full laps: they keep their
    dot, their colour and their place, and the sentence says what they are instead of a number that
    would read as "37 s faster than the ★". `rows` is `{identity: the Report's row}` and `names` is
    `{identity: what the page calls it}` — `lap 4`, or `PB 7:21.171` for the all-time best (G35c).
    """
    tail = "; the laps' own clocks, pauses taken out"
    names = names or {}

    def said(ident: Any) -> str:
        return names.get(ident) or f"lap {ident}"

    full = [number for number in others if _replay_full_lap(rows.get(number))]
    named = [(number, _replay_kind(rows.get(number))) for number in others
             if not _replay_full_lap(rows.get(number))]
    if _replay_full_lap(rows.get(star)):
        together = bool(full) and all(abs(gaps[number]) < 0.001 for number in full)
        if together and not named:
            return "finished — every dot reached the line together" + tail
        if together:
            # the dots did reach the line together, but they are not all the dots: say which did
            head = "every timed lap reached the line together"
        else:
            head = ", ".join([f"{said(number)} {gaps[number]:+.3f} s" for number in full]
                             + [star_name])
    else:
        # the yardstick itself is not a full lap, so no gap to it could mean anything
        head = (f"{star_name} is {_replay_kind(rows.get(star))}, so no gap is given to the "
                "others")
    notice = _replay_no_gap([(said(number), kind) for number, kind in named])
    return "finished — " + head + (f"; {notice}" if notice else "") + tail


def _replay_panel(geometry: dict, replay: dict | None, best: int | None = None,
                  answers: list[dict] | None = None, own_pb: int | None = None) -> tuple[str, dict]:
    """G23 (driver, 2026-12-01): the replay's bar, and one clock per ticked lap.

    One dot for **each lap ticked on the Lines tab** — as many as the page allows (six), not the
    reference and one other. Every dot takes its lap's own colour (the palette `lap_legend()` and the
    map use, by the same index rule) and runs on its own clock: `analysis.charts.replay_times()` gives
    the time at every point the Lines tab draws, so a dot is where that car really was at that second,
    and the gap that opens between two dots is the gap the driver lost. The ★ sits on the lap the
    rest of the page stars — `report["best_lap"]`, the lap to chase (G25) — and the closing sentence
    gives every other lap's gap to it at the line. Where that lap cannot be driven (it is not ticked,
    or the session has no valid timed lap yet) the replay falls back to the charts' reference and
    then to the first drawn lap, as v0.3.11 did: the gaps need a yardstick, and the mark on the
    charts stays where G25 put it.

    A lap that cannot be driven is **left out with a sentence**, never drawn as a dead dot: no
    positions (B7: a SimHub lap has none), no lap clock, or a clock and a drawn line that disagree on
    length. A replay needs two driven laps; fewer than that disables Play and says why.

    G27 (driver, 2026-12-01): a gap is given only to a lap that is a **full lap**. The clocks say
    how long a dot took to reach the line, not whether that distance was a lap: their native Sebring
    in-lap read `-37.450 s` because it turned into the pits, which reads as "37 s faster than the
    ★". So `answers` carries the Report's own rows for the ticked laps (`report["laps"]` plus
    `report["missing"]` — the same `type`/`valid`/`validity_text` every page prints), and a lap the
    Report's "vs best" column gives no gap to is named in the sentence instead of numbered
    ("lap 6 is an in-lap, no gap"), keeping its dot, its colour and its place in the replay. The
    kind comes from that row, never from the clock (`_replay_full_lap` is the Report's own rule); a
    caller that passes no rows keeps exactly v0.3.13's sentence.

    Nothing here moves: the page's `_replay_script()` asks for a frame only when the driver presses
    Play — in every motion mode, because that press is the exception the driver asked for ("off:
    nothing moves, except the replay when the driver presses Play").

    G35c (rig, 2026-12-03): every dot is named by `lap_name`, so the all-time best reads `PB 7:21.171`
    and never `lap 4` — the 15:47 drive's lap 4 is a lap the driver deleted, and the sentence "one dot
    on ★ lap 2 and one on lap 4" described a lap that is not in the drive. A flagged lap is keyed by
    its own `key` (`_lap_id`) rather than its number, so its clock, its gap and its row can never be
    taken from a lap of this drive that happens to carry the same number.

    G39 (driver's decision 2026-12-02): on the drive that holds the PB the lap list now reads
    `4 ★ PB`, and the replay names the same lap the same way — "one dot on ★ PB lap 4". `own_pb` is
    that lap's number (`_own_pb_lap`, the tick box's own answer, `None` everywhere else), and the name
    is the one `names` carries, so the sentence, the Play button's title and every dot's title say it
    once. A PB drawn as a lap of *another* drive is unaffected: it is a flagged entry and keeps
    `PB 7:21.171`.

    The sentences (not started / driving / paused / finished / why not) are built here, in Python,
    so the wording is testable without a browser and the script only chooses which one to show.
    """
    laps = [entry for entry in (geometry.get("laps") or []) if entry.get("number") is not None]
    # LOCAL FIX L16 (rig 2026-12-01): `?laps=8,8` (one lap ticked twice) gave the replay two dots on
    # one lap and no other lap, so `others[0]` raised IndexError and the Lines tab answered 500.
    # Keep each lap once; with one lap left the panel says to tick a second one.
    # G35c (rig, 2026-12-03): "once" is the lap's identity (`_lap_id`), not its number — the PB keeps
    # the number of its own drive, and that number may also be a lap drawn here.
    seen_numbers: set = set()
    laps = [entry for entry in laps
            if not (_lap_id(entry) in seen_numbers or seen_numbers.add(_lap_id(entry)))]
    clocks = {_lap_id(entry): (entry or {}).get("t_s")
              for entry in (replay or {}).get("laps") or []}
    rows = {int(entry["number"]): entry for entry in answers or []
            if isinstance(entry, dict) and entry.get("number") is not None}
    driven: list[dict[str, Any]] = []
    skipped: list[tuple[str, str]] = []
    for entry in laps:
        number, ident, name = entry.get("number"), _lap_id(entry), lap_name(entry)
        # G39: this drive's own PB lap is named `PB lap 4` — the tick box's `4 ★ PB`, said in words
        if own_pb is not None and number == own_pb and not entry.get("pb") and not entry.get("friend"):
            name = "PB " + name
        xs = entry.get("x_m") or []
        clock = clocks.get(ident)
        if len(xs) < 2 or not any(value is not None for value in xs):
            skipped.append((name, "has no positions"))
        elif not clock:
            skipped.append((name, "has no lap clock"))
        elif len(clock) != len(xs):
            skipped.append((name, "has a lap clock and a drawn line that disagree on length"))
        else:
            driven.append({"number": number, "ident": ident, "name": name,
                           "pb": bool(entry.get("pb")), "friend": bool(entry.get("friend")),
                           "t_s": [round(float(value), 3) for value in clock]})
    skip_text = _replay_skips(skipped)
    numbers = [item["number"] for item in driven]
    names = {item["ident"]: item["name"] for item in driven}
    at_line = {item["ident"]: item["t_s"][-1] for item in driven}
    # G25: the ★ is the lap to chase, and only a valid timed lap is one (`report["best_lap"]`);
    # the charts keep `reference` as their baseline. A replay needs a yardstick for its gaps, so where
    # the best lap cannot be driven the reference — else the first drawn lap — carries the mark.
    # G35c: a flagged lap is another drive's lap and is never this drive's ★.
    def _driven_at(number: Any) -> dict | None:
        return next((item for item in driven
                     if item["number"] == number and not item["pb"] and not item["friend"]), None)

    own_reference = None if geometry.get("reference_foreign") else geometry.get("reference")
    star_entry = _driven_at(best) or _driven_at(own_reference) \
        or next((item for item in driven if not item["friend"]), None)
    star = None if star_entry is None else star_entry["ident"]
    star_name = (f"★ {star_entry['name']}" if star_entry is not None else "the reference")
    others = [item["ident"] for item in driven if item["ident"] != star]
    # G27: the Report's own row for a full lap — never one for the PB, which is another drive's lap
    # and whose own row is that drive's (`laps.pb` already states it is a usable, timed, whole lap)
    lap_rows = {item["ident"]: (None if (item["pb"] or item["friend"]) else rows.get(item["number"]))
                for item in driven}
    ready = len(driven) >= 2
    playing_text = "driving " + _and_list([star_name] + [names[ident] for ident in others])
    paused_text = "paused — Play carries on from here"
    off_text = "motion is off, so the dots stand still until Play is pressed"
    if ready:
        total = max(at_line.values())
        gaps = {ident: at_line[ident] - at_line[star] for ident in others}
        # G27: a number only for a full lap; every other dot is named and given no gap
        ending = _replay_ending(star, star_name, others, gaps, lap_rows, names)
        listed = ", ".join([star_name] + [names[ident] for ident in others])
        if len(numbers) == 2:
            start_text = (f"not started — press Play: one dot on {star_name} and one on "
                          f"{names[others[0]]}, at real speed")
        else:
            start_text = (f"not started — press Play: one dot on each of the {len(numbers)} ticked "
                          f"laps ({listed}), at real speed")
    else:
        # fewer than two laps can be driven: Play stays disabled and the sentence says which and why
        total = 0.0
        not_enough = ("tick a second lap to replay it against this one: the replay drives one dot "
                      "per ticked lap, and two are needed")
        start_text = (not_enough if len(laps) < 2 else
                      skip_text + " — two laps with a lap clock and positions are needed to replay "
                                  "them")
        playing_text = paused_text = off_text = start_text
        ending = start_text
    reason = "" if ready else start_text
    payload = {"ready": ready, "laps": [], "total_s": round(total, 3),
               "star": None if star_entry is None else star_entry["number"],
               "play_label": "Play", "pause_label": "Pause",
               "start_text": start_text, "playing_text": playing_text,
               "paused_text": paused_text, "off_text": off_text,
               "end_text": ending, "reason": reason, "skipped_text": skip_text}
    if ready:
        # G35c: `key` is the entry's identity and `name` what the page calls it, so a dot is drawn on
        # its own lap's line and titled `lap 4` or `PB 7:21.171` — never a number borrowed from
        # another drive.
        payload["laps"] = [{"number": item["number"],
                            "key": item["ident"] if (item["pb"] or item["friend"]) else None,
                            "pb": item["pb"], "friend": item["friend"],
                            "name": item["name"], "t_s": item["t_s"]}
                           for item in driven]
    disabled = "" if ready else " disabled"
    title = ((f"drive {len(numbers)} dots round the track at real speed: "
              + ", ".join([star_name] + [names[ident] for ident in others])) if ready else reason)
    # G23: the sentence about the laps left out sits beside the state line, so a driver who ticked
    # four laps and sees three dots reads why there — Play is not disabled for a lap it skips
    skip = (f"<span class='muted' id='replayskip'>{_esc(skip_text)}</span>"
            if ready and skip_text else "")
    bar = ("<div class='zoombar replaybar' id='replaybar'>"
           "<span class='muted'>replay</span>"
           f"<button id='replayplay'{disabled} title='{_esc(title)}'>Play</button>"
           "<span class='replayspeeds'>"
           f"<button data-speed='1' class='on'{disabled} title='real speed'>1&times;</button>"
           f"<button data-speed='2'{disabled} title='twice real speed'>2&times;</button>"
           f"<button data-speed='4'{disabled} title='four times real speed'>4&times;</button>"
           "</span>"
           "<span class='replaytrack' title='how far the replay has run' id='replaytrack'>"
           "<span class='replayfill' id='replayfill'></span></span>"
           f"<span class='muted' id='replayclock'>{_esc('0.0 / %.1f s' % total if ready else '')}</span>"
           f"<span class='muted' id='replaystate'>{_esc(start_text)}</span>"
           + skip +
           "</div>")
    return bar, payload

def _replay_script() -> str:
    """One dot per ticked lap, at real speed, only while the driver has asked them to move (G21/G23).

    `prefers-reduced-motion` cannot take the Play button away — the driver pressed it — but nothing
    else here is automatic: there is no timer and no loop, one `requestAnimationFrame` chains the
    next only while the replay is playing, and while the page is hidden the chain stops (a browser
    stops it anyway; the guard makes that a promise rather than a habit). The dots are SVG circles in
    the map the driver already zooms, so they follow the camera: `_lines_script()` calls
    `window.replayRedraw()` whenever it redraws the map, and the dots are laid back on top.

    The list of dots comes from the payload, not from here: `_replay_panel()` decides which ticked
    laps can be driven and what each gap to the ★ was, and every dot takes the colour of its own lap
    out of the same palette the legend and the map use (`LINES.colours`, by the map's own index).
    """
    return r"""
(function () {
  const bar = document.getElementById('replaybar');
  if (!bar || typeof REPLAY === 'undefined' || !REPLAY.ready) return;
  const map = document.getElementById('lineview');
  const button = document.getElementById('replayplay');
  const state = document.getElementById('replaystate');
  const clock = document.getElementById('replayclock');
  const fill = document.getElementById('replayfill');
  if (!map || !button || typeof LINES === 'undefined') return;
  const total = Number(REPLAY.total_s) || 0;
  if (!(total > 0)) return;
  // G35c: a lap is identified by its payload identity, not by its number — the all-time best keeps
  // the number of its own drive (`key` = "pb:<session>:<lap>"), and that number may also be a lap
  // drawn here. A plain lap is still keyed by its number.
  function ident(entry) {
    return entry.key !== undefined && entry.key !== null && entry.key !== '' ? entry.key : entry.number;
  }
  function indexOf(entry) {
    const key = ident(entry);
    for (let i = 0; i < LINES.laps.length; i += 1) {
      if (ident(LINES.laps[i]) === key) return i;
    }
    return -1;
  }
  const star = REPLAY.star;
  const pair = [];
  for (let i = 0; i < REPLAY.laps.length; i += 1) {
    const index = indexOf(REPLAY.laps[i]);
    if (index < 0) continue;                 // a lap the map does not draw cannot be driven on it
    pair.push({number: REPLAY.laps[i].number, t: REPLAY.laps[i].t_s, line: LINES.laps[index],
               pb: !!REPLAY.laps[i].pb, friend: !!REPLAY.laps[i].friend,
               name: REPLAY.laps[i].name || (REPLAY.laps[i].friend ? "a friend's lap" :
                 (REPLAY.laps[i].pb ? 'PB' : 'lap ' + REPLAY.laps[i].number)),
               colour: LINES.colours[index % LINES.colours.length]});
  }
  if (pair.length < 2) return;
  function pageColour(name, fallback) {
    try {
      const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
      return value || fallback;
    } catch (error) { return fallback; }
  }
  const dots = [];
  for (let i = 0; i < pair.length; i += 1) {
    const number = pair[i].number;
    const node = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
    node.setAttribute('r', number === star && !pair[i].friend ? 4.6 : 3.6);   // the ★ lap a little larger
    node.setAttribute('fill', pair[i].colour);
    node.setAttribute('stroke', pageColour('--bg', '#fff'));
    node.setAttribute('stroke-width', '1.1');
    node.setAttribute('data-lap', String(number));              // one dot, one lap, read back by name
    const title = document.createElementNS('http://www.w3.org/2000/svg', 'title');
    // G35c: the dot is titled with its own lap's name — `lap 4`, or `PB 7:21.171` — never with a
    // number borrowed from another drive; and a PB carrying the ★ lap's number is not that lap.
    title.textContent = (number === star && !pair[i].pb && !pair[i].friend ? '★ ' : '') + pair[i].name;
    node.appendChild(title);
    dots.push(node);
  }
  let at = 0;                 // seconds on the slower lap's clock
  let speed = 1;
  let playing = false;
  let last = 0;

  // where the car of `entry` was `t` seconds into its own lap, on the drawn line
  function pointOf(entry, t) {
    const times = entry.t, xs = entry.line.x_m, zs = entry.line.z_m;
    if (!times || !xs || !zs || times.length !== xs.length || times.length < 2) return null;
    if (t <= times[0]) return [xs[0], zs[0]];
    const end = times.length - 1;
    if (t >= times[end]) return [xs[end], zs[end]];
    let lo = 0, hi = end;
    while (lo + 1 < hi) {
      const mid = (lo + hi) >> 1;
      if (times[mid] <= t) { lo = mid; } else { hi = mid; }
    }
    const span = times[hi] - times[lo];
    const w = span > 0 ? (t - times[lo]) / span : 0;
    if (xs[lo] === null || xs[hi] === null || zs[lo] === null || zs[hi] === null) return null;
    return [xs[lo] + (xs[hi] - xs[lo]) * w, zs[lo] + (zs[hi] - zs[lo]) * w];
  }

  function draw() {
    for (let i = 0; i < dots.length; i += 1) {
      const point = pointOf(pair[i], at);
      const xy = point && typeof window.linesProject === 'function'
        ? window.linesProject(point[0], point[1]) : null;
      if (!xy) {
        dots[i].setAttribute('opacity', '0');
      } else {
        dots[i].setAttribute('opacity', '0.95');
        dots[i].setAttribute('cx', xy[0].toFixed(1));
        dots[i].setAttribute('cy', xy[1].toFixed(1));
      }
      map.appendChild(dots[i]);      // on top of the lines, and back on top after a redraw
    }
  }

  function show() {
    if (clock) clock.textContent = at.toFixed(1) + ' / ' + total.toFixed(1) + ' s';
    if (fill) fill.style.width = Math.max(0, Math.min(100, (at / total) * 100)).toFixed(2) + '%';
  }
  function say(text) { if (state) state.textContent = text; }
  function label(text) { if (button) button.textContent = text; }

  function frame(now) {
    if (!playing) return;
    if (document.hidden) return;             // a hidden page asks for no frame at all
    const step = last ? (now - last) / 1000 : 0;
    last = now;
    at += Math.min(0.25, Math.max(0, step)) * speed;
    if (at >= total) { at = total; finish(); }
    show();
    draw();
    if (playing) window.requestAnimationFrame(frame);
  }
  function play() {
    if (playing) return;
    if (at >= total - 0.001) at = 0;         // Play again: from the start line
    playing = true;
    last = 0;
    label(REPLAY.pause_label);
    say(REPLAY.playing_text);
    show();
    draw();
    window.requestAnimationFrame(frame);
  }
  function pause(text) {
    if (!playing) return;
    playing = false;
    label(REPLAY.play_label);
    say(text || REPLAY.paused_text);
  }
  function finish() {
    playing = false;
    label(REPLAY.play_label);
    say(REPLAY.end_text);
  }

  button.addEventListener('click', function () { if (playing) { pause(); } else { play(); } });
  const speeds = bar.querySelectorAll('[data-speed]');
  for (let i = 0; i < speeds.length; i += 1) {
    speeds[i].addEventListener('click', function (event) {
      const chosen = Number(event.currentTarget.getAttribute('data-speed')) || 1;
      speed = chosen;
      for (let j = 0; j < speeds.length; j += 1) {
        speeds[j].classList.toggle('on', Number(speeds[j].getAttribute('data-speed')) === chosen);
      }
    });
  }
  // the page is hidden and shown again: the frame chain starts again exactly where it stopped
  if (document.addEventListener) {
    document.addEventListener('visibilitychange', function () {
      if (!playing || document.hidden) return;
      last = 0;
      window.requestAnimationFrame(frame);
    });
  }
  // motion "off" stops everything — a replay already running is paused; the Play button still drives
  // it, because the driver's exception is the press, not the setting
  if (window.simcoachMotion && typeof window.simcoachMotion.onChange === 'function') {
    window.simcoachMotion.onChange(function (mode) {
      if (mode === 'off' && playing) pause(REPLAY.off_text);
    });
  }
  label(REPLAY.play_label);
  say(REPLAY.start_text);
  show();
  window.replayRedraw = draw;
  draw();
})();
"""


#: G36: the Lines hover readout, floating beside the cursor. The wrapper is what the box is placed
#: in, so the map keeps its size and nothing under it moves; `opacity` and no blur are the driver's
#: G12 rule for the Graphs box, and the same here so the two read the same way.
_LINES_HOVER_CSS = """
 .linemapwrap { position: relative; }
 .linehover { position: absolute; display: none; left: 0; top: 0; z-index: 6; max-width: 24rem;
              padding: .25rem .45rem; border: 1px solid var(--border); border-radius: 6px;
              background: var(--input); color: var(--fg); opacity: .88; pointer-events: none;
              font-size: .74rem; line-height: 1.35; }
"""


def _lines_script() -> str:
    """The map: a stateful 2-D view under the shared zoom/pan engine (G5f), plus the marks.

    The camera used to be recomputed from the drawn points on every draw (G5a's fix). Free zoom and
    pan mean the camera is now *state*: wheel and pinch scale it around the pointer, drag and the
    middle button move it, shift-drag draws a box, double-click resets to the whole lap, and the
    corner buttons set it to a distance window. The hover still answers in metres.
    """
    return r"""
const map = document.getElementById('lineview');
const info = document.getElementById('lineinfo');
let VIEW = null;
function css(name, fallback) {
  try {
    const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return value || fallback;
  } catch (error) { return fallback; }
}
function boundsOf(points) {
  let x0 = Infinity, x1 = -Infinity, z0 = Infinity, z1 = -Infinity;
  for (const [x, z] of points) {
    if (x < x0) x0 = x; if (x > x1) x1 = x;
    if (z < z0) z0 = z; if (z > z1) z1 = z;
  }
  if (!isFinite(x0)) return {x: 0, z: 0, w: 1, h: 1};
  const pad = Math.max((x1 - x0) * 0.08, (z1 - z0) * 0.08, 10);
  return {x: x0 - pad, z: z0 - pad, w: Math.max(x1 - x0, 1) + 2 * pad,
          h: Math.max(z1 - z0, 1) + 2 * pad};
}
function allPoints() {
  const points = [];
  for (const lap of LINES.laps) {
    // G44: the whole-lap camera is the camera the ticked laps always framed it with — the ideal
    // line runs on the same tarmac, so letting its points into the bounds would zoom every page out
    // or in by a metre and move a map nobody asked to move
    if (lap.ideal) continue;
    for (let i = 0; i < lap.x_m.length; i++) {
      const x = lap.x_m[i], z = lap.z_m[i];
      if (x !== null && z !== null) points.push([x, z]);
    }
  }
  return points;
}
function pointsInWindow(from_m, to_m) {
  const points = [];
  for (const lap of LINES.laps) {
    if (lap.ideal) continue;                 // G44: as `allPoints()` — the corner buttons' frame
    for (let i = 0; i < lap.x_m.length; i++) {
      const d = lap.distance_m[i], x = lap.x_m[i], z = lap.z_m[i];
      if (x === null || z === null || d === null) continue;
      if (d >= from_m && d <= to_m) points.push([x, z]);
    }
  }
  return points;
}
function wholeView() { return boundsOf(allPoints()); }
function projection() {
  // the one place the camera becomes pixels, so the linked cursor cannot be a pixel out
  if (!VIEW) VIEW = wholeView();
  const scale = Math.min(944 / Math.max(VIEW.w, 1e-9), 496 / Math.max(VIEW.h, 1e-9));
  return {scale: scale, ox: 10 + (960 - VIEW.w * scale) / 2, oy: 10 + (500 - VIEW.h * scale) / 2};
}
function render() {
  if (!VIEW) VIEW = wholeView();
  map.innerHTML = '';
  const vx = VIEW.x, vz = VIEW.z, vw = VIEW.w, vh = VIEW.h;
  const at = projection();
  const scale = at.scale, ox = at.ox, oy = at.oy;
  // the real-world picture under the line for the remembered choice; drawn first, in the same
  // camera as the line, so the two move together. A tiled aerial picture draws its whole-lap
  // overview while the view is wide and only the sharp pieces in view when zoomed in.
  const picture = LINES.picture;
  const sat = window.simcoachSatellite || {dim: 40};
  const withPicture = !!(picture && picture.url);
  if (withPicture) drawPicture(picture, ox, oy, scale, vx, vz, sat.dim, vw, vh);
  const inside = (x, z) => x >= vx - vw && x <= vx + 2 * vw && z >= vz - vh && z <= vz + 2 * vh;
  const pixel = (x, z) => (ox + (x - vx) * scale).toFixed(1) + ' ' +
                          (oy + (z - vz) * scale).toFixed(1) + ' ';
  LINES.laps.forEach((lap, index) => {
    let path = '', pen = false;
    // G47: the ideal lap is drawn in **stretches** — a hole in the recording is a hole in the line,
    // never a chord across it — so `runs` says where one stretch ends and the next begins. Every
    // other lap has no `runs` and is drawn exactly as before.
    const restarts = new Set();
    for (let k = 1; k < (lap.runs || []).length; k++) restarts.add(lap.runs[k].first);
    // G48 (driver, 2026-12-03, the release after v0.3.22): a join is **not** a break. The pen takes the
    // lane change the payload measured — `join.path`, both laps' own directions, kept inside the band
    // the driver's on-road points measure — as more `L` commands in this same path, so the ideal line
    // is one continuous line across every join, with no dashed stretch, no ring and no dot.
    const joins = new Map();
    for (const join of (lap.joins || [])) {
      if (typeof join.index === 'number') joins.set(join.index, join);
    }
    for (let i = 0; i < lap.x_m.length; i++) {
      const x = lap.x_m[i], z = lap.z_m[i];
      if (restarts.has(i)) pen = false;
      if (x === null || z === null || !inside(x, z)) { pen = false; continue; }
      const join = pen ? joins.get(i) : null;
      if (join && join.path && join.path.length > 2) {
        // the join's first and last sample are the two measured points either side of it, which the
        // pen reaches as this line's own points; only its inner samples are added here
        for (let k = 1; k < join.path.length - 1; k++) {
          path += 'L' + pixel(join.path[k][0], join.path[k][1]);
        }
      }
      path += (pen ? 'L' : 'M') + pixel(x, z);
      pen = true;
    }
    if (!path) return;
    if (withPicture) {
      // a white casing under each coloured line, in every colour mode: the picture is the same dark
      // one in all three, so what keeps the line readable on it is too
      const casing = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      casing.setAttribute('d', path);
      casing.setAttribute('fill', 'none');
      casing.setAttribute('stroke', '#ffffff');
      casing.setAttribute('stroke-width', 3.8);
      casing.setAttribute('stroke-linejoin', 'round');
      casing.setAttribute('stroke-linecap', 'round');
      casing.setAttribute('opacity', 0.85);
      map.appendChild(casing);
    }
    const node = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    node.setAttribute('d', path);
    node.setAttribute('fill', 'none');
    // G44: one entry may carry its own colour (the ideal lap does; the laps take the palette's)
    const colour = lap.colour || LINES.colours[index % LINES.colours.length];
    node.setAttribute('stroke', colour);
    node.setAttribute('stroke-width', 1.8);
    node.setAttribute('opacity', 0.85);
    map.appendChild(node);
    drawMarks(lap, index, ox, oy, scale, vx, vz, withPicture);
  });
  if (withPicture && picture.attribution) drawAttribution(picture.attribution);
  if (withPicture && picture.honesty && picture.soft_scale && scale > picture.soft_scale) {
    drawSoftNote(picture.honesty);
  }
  if (focusShown()) {
    const text = document.createElementNS('http://www.w3.org/2000/svg', 'text');
    text.setAttribute('x', 14); text.setAttribute('y', 22);
    text.setAttribute('fill', withPicture ? '#ffffff' : css('--fg', '#111'));
    text.setAttribute('font-size', '13');
    if (withPicture) text.setAttribute('style', 'paint-order:stroke;stroke:#101114;stroke-width:3');
    text.textContent = FOCUS.label + (Math.abs(FOCUS.lost) < 0.005 ? '' : ' — '
      + Math.abs(FOCUS.lost).toFixed(2) + (FOCUS.lost < 0 ? ' s gained here' : ' s lost here'));
    map.appendChild(text);
  }
  const slider = document.getElementById('zoomslider');
  if (slider && LINES_WHOLE) {
    const ratio = Math.min(1, Math.max(0.002, VIEW.w / LINES_WHOLE.w));
    slider.value = String(Math.round((Math.log(1 / ratio) / Math.log(500)) * 100));
  }
  // G2b: the gain map on this tab is drawn from this camera, so the zoom bar, the corner buttons,
  // the wheel, the drag and the box move both views; the hook is absent until its script has run
  if (typeof window.gainSync === 'function') window.gainSync(VIEW);
  // G21 / G23: the ghost replay's dots are circles in this map, one per ticked lap, so every
  // redraw of the map has to lay them back on top — a zoom, a pan or a colour change clears this
  if (typeof window.replayRedraw === 'function') window.replayRedraw();
  drawCursorDot(CURSOR_AT);                 // G21 item 3: redrawn with everything else
}
// the corner named on the map: the one the page opens on, then the one whose button was pressed
let FOCUS = LINES.focus || null;
function focusShown() {
  if (!FOCUS || !VIEWZoomed()) return false;
  if (FOCUS.from_m === undefined) return true;
  if (!FOCUS.points) {
    const quarter = (FOCUS.to_m - FOCUS.from_m) / 4;
    FOCUS.points = pointsInWindow(FOCUS.from_m + quarter, FOCUS.to_m - quarter);
  }
  // a name for a corner that has been dragged out of the picture would be a false one
  return !FOCUS.points.length || FOCUS.points.some(([x, z]) => x >= VIEW.x && x <= VIEW.x + VIEW.w
    && z >= VIEW.z && z <= VIEW.z + VIEW.h);
}
function VIEWZoomed() {
  return LINES_WHOLE ? (VIEW.w < LINES_WHOLE.w * 0.92) : true;
}
function drawPicture(picture, ox, oy, scale, vx, vz, dim, vw, vh) {
  // `picture.matrix` is [a, b, c, d, e, f]: x = a*u + b*v + c and z = d*u + e*v + f, mapping a
  // picture pixel to the game's metres. The camera turns game metres into the page's 980 x 520
  // units, so each picture is one SVG matrix from its own pixels straight onto the page.
  const ns = 'http://www.w3.org/2000/svg';
  const group = document.createElementNS(ns, 'g');
  group.setAttribute('class', 'satpicture');
  function placed(m) {
    return 'matrix(' + [scale * m[0], scale * m[3], scale * m[1], scale * m[4],
                        ox + scale * (m[2] - vx), oy + scale * (m[5] - vz)].map(function (v) {
      return v.toFixed(4);
    }).join(' ') + ')';
  }
  function picked(url, width, height) {
    const image = document.createElementNS(ns, 'image');
    image.setAttribute('x', '0'); image.setAttribute('y', '0');
    image.setAttribute('width', String(width));
    image.setAttribute('height', String(height));
    image.setAttribute('preserveAspectRatio', 'none');
    image.setAttribute('href', url);
    return image;
  }
  // dimming lets what is behind the picture through: a dark ground of its own, or a white page would
  // wash the picture out instead of dimming it. The ground is the picture's own shape and no more:
  // where the picture ends, the map keeps the colour of the page
  const ground = document.createElementNS(ns, 'rect');
  ground.setAttribute('x', '0'); ground.setAttribute('y', '0');
  ground.setAttribute('width', String(picture.width));
  ground.setAttribute('height', String(picture.height));
  ground.setAttribute('fill', '#101114');
  ground.setAttribute('transform', placed(picture.matrix));
  group.appendChild(ground);
  const level = Math.max(0, Math.min(90, Number(dim) || 0));
  let opacity = 1 - level / 100;
  // a satellite source dot is about 10 m; drawn wider than `soft_scale` the picture is a smear,
  // so it fades and the map carries the honesty sentence beside it (drawn in render)
  if (picture.soft_scale && scale > picture.soft_scale) {
    const over = Math.min(1, (scale - picture.soft_scale) / Math.max(picture.soft_scale, 1e-9));
    opacity = opacity * Math.max(0.45, 1 - 0.5 * over);
  }
  // the pictures are dimmed together, so a sharp piece hides the soft one under it
  const pictures = document.createElementNS(ns, 'g');
  pictures.setAttribute('opacity', opacity.toFixed(2));
  // one picture for the life of the page: a zoom or a tick moves it, and never reads it again
  const held = window.simcoachPicture;
  const image = held && held.url === picture.url ? held.image
                : picked(picture.url, picture.width, picture.height);
  window.simcoachPicture = {url: picture.url, image: image};
  image.setAttribute('transform', placed(picture.matrix));
  pictures.appendChild(image);
  const tiles = picture.tiles && picture.tiles.length ? picture.tiles : null;
  if (tiles && picture.tiles_below_m && vw <= picture.tiles_below_m) {
    // only the sharp pieces that intersect the view are drawn, over the whole-lap picture: it fills
    // what the strip along the road leaves open
    const cache = window.simcoachTileCache = window.simcoachTileCache || {};
    const keep = {};
    const padX = vw * 0.08, padZ = vh * 0.08;
    for (let i = 0; i < tiles.length; i += 1) {
      const tile = tiles[i];
      const r = tile.rect;
      if (r[2] < vx - padX || r[0] > vx + vw + padX ||
          r[3] < vz - padZ || r[1] > vz + vh + padZ) continue;
      const piece = cache[tile.url] = cache[tile.url] || picked(tile.url, tile.width, tile.height);
      piece.setAttribute('transform', placed(tile.matrix));
      keep[tile.url] = true;
      pictures.appendChild(piece);
    }
    for (const key in cache) {
      if (!keep[key]) delete cache[key];
    }
  }
  group.appendChild(pictures);
  map.appendChild(group);
}
function drawSoftNote(text) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', 'text');
  node.setAttribute('class', 'satsoftnote');
  node.setAttribute('x', '14');
  node.setAttribute('y', focusShown() ? '40' : '22');
  node.setAttribute('fill', '#ffffff');
  node.setAttribute('font-size', '13');
  node.setAttribute('style', 'paint-order:stroke;stroke:#101114;stroke-width:3');
  node.textContent = text;
  map.appendChild(node);
}
function drawAttribution(text) {
  // the service's source note, on the picture itself and in a box that reads in every colour mode
  const ns = 'http://www.w3.org/2000/svg';
  const group = document.createElementNS(ns, 'g');
  group.setAttribute('class', 'satattribution');
  const width = Math.min(940, Math.max(120, text.length * 5.9 + 16));
  const box = document.createElementNS(ns, 'rect');
  box.setAttribute('x', '12'); box.setAttribute('y', '490');
  box.setAttribute('width', width.toFixed(0)); box.setAttribute('height', '20');
  box.setAttribute('rx', '4'); box.setAttribute('fill', '#000000');
  box.setAttribute('fill-opacity', '0.58');
  const label = document.createElementNS(ns, 'text');
  label.setAttribute('x', '20'); label.setAttribute('y', '504');
  label.setAttribute('font-size', '11.5'); label.setAttribute('fill', '#ffffff');
  label.textContent = text;
  group.appendChild(box); group.appendChild(label);
  map.appendChild(group);
}
function drawMarks(lap, index, ox, oy, scale, vx, vz, withPicture) {
  const ns = 'http://www.w3.org/2000/svg';
  const colour = lap.colour || LINES.colours[index % LINES.colours.length];
  for (const mark of (lap.marks || [])) {
    let best = -1, bestD = Infinity;
    for (let i = 0; i < lap.distance_m.length; i++) {
      const d = lap.distance_m[i];
      if (d === null) continue;
      const gap = Math.abs(d - mark.d);
      if (gap < bestD) { bestD = gap; best = i; }
    }
    if (best < 0 || bestD > 120) continue;
    const x = ox + (lap.x_m[best] - vx) * scale, y = oy + (lap.z_m[best] - vz) * scale;
    if (x < -10 || x > 990 || y < -10 || y > 530) continue;
    let node;
    if (mark.kind === 'sector') {
      // G44: where a sector of the ideal lap starts — a small tick across the line, at the same size
      // on the whole lap and zoomed in, so the driver can read the joins at either scale
      const before = Math.max(0, best - 1), after = Math.min(lap.x_m.length - 1, best + 1);
      const dx = ox + (lap.x_m[after] - vx) * scale - (ox + (lap.x_m[before] - vx) * scale);
      const dy = oy + (lap.z_m[after] - vz) * scale - (oy + (lap.z_m[before] - vz) * scale);
      const length = Math.hypot(dx, dy) || 1;
      const nx = -dy / length * 4.2, ny = dx / length * 4.2;
      node = document.createElementNS(ns, 'line');
      node.setAttribute('x1', x - nx); node.setAttribute('x2', x + nx);
      node.setAttribute('y1', y - ny); node.setAttribute('y2', y + ny);
      node.setAttribute('stroke', colour);
      node.setAttribute('stroke-width', 2);
    } else if (mark.kind === 'gap') {
      // G47: one end of a hole — the recording stops here and the line stops with it, at the same
      // size at every zoom, so a break in the line is never mistaken for a thin piece of it
      node = document.createElementNS(ns, 'circle');
      node.setAttribute('cx', x); node.setAttribute('cy', y); node.setAttribute('r', 3.2);
      node.setAttribute('fill', 'none');
      node.setAttribute('stroke', colour);
      node.setAttribute('stroke-width', 1.4);
    } else if (mark.kind === 'apex') {
      node = document.createElementNS(ns, 'circle');
      node.setAttribute('cx', x); node.setAttribute('cy', y); node.setAttribute('r', 2.6);
      node.setAttribute('fill', colour);
    } else if (mark.kind === 'brake') {
      node = document.createElementNS(ns, 'rect');
      node.setAttribute('x', x - 2.2); node.setAttribute('y', y - 2.2);
      node.setAttribute('width', 4.4); node.setAttribute('height', 4.4);
      node.setAttribute('fill', '#b91c1c');
    } else {
      node = document.createElementNS(ns, 'line');
      node.setAttribute('x1', x - 2.6); node.setAttribute('x2', x + 2.6);
      node.setAttribute('y1', y - 2.6); node.setAttribute('y2', y + 2.6);
      node.setAttribute('stroke', colour);
      node.setAttribute('stroke-width', mark.kind === 'turn_in' ? 1.2 : 1.8);
    }
    const title = document.createElementNS(ns, 'title');
    title.textContent = mark.kind === 'sector'
      ? (mark.label || 'sector') + ' starts at ' + Math.round(mark.d) + ' m'
      : mark.kind === 'gap'
        ? (mark.label || 'no x/z') + ': the line breaks here'
        : (mark.label || '') + ' ' + mark.kind.replace('_', '-') + ' at ' + Math.round(mark.d) + ' m';
    node.appendChild(title);
    if (withPicture) {
      // a small halo behind each mark in the page's own background colour, so a red brake square
      // or a coloured apex dot is not lost on a bright roof or a dark patch of trees
      const halo = '#ffffff';
      let back = null;
      if (mark.kind === 'apex') {
        back = document.createElementNS(ns, 'circle');
        back.setAttribute('cx', x); back.setAttribute('cy', y); back.setAttribute('r', 4.4);
        back.setAttribute('fill', halo); back.setAttribute('opacity', 0.78);
      } else if (mark.kind === 'brake') {
        back = document.createElementNS(ns, 'rect');
        back.setAttribute('x', x - 3.6); back.setAttribute('y', y - 3.6);
        back.setAttribute('width', 7.2); back.setAttribute('height', 7.2);
        back.setAttribute('fill', halo); back.setAttribute('opacity', 0.78);
      } else if (mark.kind === 'turn_in' || mark.kind === 'exit') {
        back = document.createElementNS(ns, 'line');
        back.setAttribute('x1', x - 3.2); back.setAttribute('x2', x + 3.2);
        back.setAttribute('y1', y - 3.2); back.setAttribute('y2', y + 3.2);
        back.setAttribute('stroke', halo); back.setAttribute('stroke-width', 3.4);
        back.setAttribute('opacity', 0.78);
      }
      if (back) map.appendChild(back);
    }
    map.appendChild(node);
  }
}
// G21 item 3 — the linked cursor on the Lines tab. The map already answers in metres; this puts that
// answer on the line as a dot, lets a click pin it, and lets the gain map below drive the same dot,
// so the driver sees one cursor on both views of the circuit. The distance is the shared one
// (`simcoachCursor`), which is how a pin made on the Graphs tab opens here.
let LINES_WHOLE = null;
let CURSOR_AT = null;
function referenceLap() {
  if (LINES.reference_key) {
    const chosen = LINES.laps.find((lap) => lap.key === LINES.reference_key);
    if (chosen) return chosen;
    // a friend's lap recorded without positions has no line to hang the ring on
    if (LINES.reference_foreign) return null;
  }
  return LINES.laps.find((lap) => !lap.pb && !lap.friend && !lap.ideal &&
                                   lap.number === LINES.reference) || LINES.laps[0] || null;
}
function nearestIndexOn(lap, distance) {
  let best = -1, bestGap = Infinity;
  for (let i = 0; i < lap.distance_m.length; i++) {
    const d = lap.distance_m[i];
    if (d === null || d === undefined) continue;
    const gap = Math.abs(d - distance);
    if (gap < bestGap) { bestGap = gap; best = i; }
  }
  return best;
}
// G44: what the hover says about one point of the ideal line — which sector that point begins or
// belongs to, which lap measured it, and which drive that lap was driven in. One answer from the
// server (`point_sector` and `sectors`), so the page cannot name a different lap than the line drew.
function idealName(lap, index) {
  const rows = lap.sectors || [];
  const number = (lap.point_sector || [])[index];
  const distance = (lap.distance_m || [])[index];
  const row = rows.find((item) => item.sector === number) ||
              rows.find((item) => distance >= item.from_m && distance <= item.to_m) || null;
  if (!row) return 'ideal';
  const where = 'sector ' + row.sector + ' (' + Math.round(row.from_m) + '-' +
                Math.round(row.to_m) + ' m)';
  const drive = row.read_folder_name || row.folder_name || '';
  // G48: hovering the point where two stretches meet says so. The line is one continuous line through
  // the join (the driver's decision of 2026-12-03), so nothing is drawn there: the hover is the only
  // place a join still reads as a join. Three facts, all from the payload, so the words and the
  // geometry cannot disagree:
  //   * which sector the pen came from and how far apart the two laps are at the **sector edge** —
  //     `jump_m` is the distance between the two recordings at the boundary the *time* changes at
  //     (J3), and it is named as the edge now that the drawn line does not change lap there;
  //   * where the line really changes lap, when that is not the edge: the driver's addition of
  //     2026-12-04 — "where the switch moves off the 200 m boundary, the hover says so: the time is
  //     the sector's, the drawn stretch is not exactly the sector";
  //   * how far the drawn line sits from the source lap's own line, on the one stretch that is
  //     neither recording's own row (the spread of a fallback join).
  const join = (lap.joins || []).find((item) =>
    item.index === index ||
    (item.blend_from_m !== null && item.blend_from_m !== undefined &&
     distance >= item.blend_from_m && distance <= item.blend_to_m));
  let joined = '';
  if (join) {
    const edge = Math.round(join.d);
    joined = ' — joined here to sector ' + join.from_sector + ' (lap ' + join.from_lap + ')';
    if (join.jump_m !== null && join.jump_m !== undefined && join.jump_m > 0.2) {
      joined += ', the two laps ' + join.jump_m.toFixed(1) + ' m apart at the ' + edge + ' m edge';
    } else {
      joined += ', at the ' + edge + ' m edge';
    }
    const shift = join.switch_shift_m;
    const moved = shift !== null && shift !== undefined && Math.abs(shift) >= 1 &&
                  join.switch_m !== null && join.switch_m !== undefined;
    if (moved) {
      const word = shift > 0 ? 'after' : 'before';
      const held = shift > 0 ? join.to_sector : join.from_sector;
      const from = shift > 0 ? 'from' : 'to';
      joined += '; the line changes lap at ' + Math.round(join.switch_m) + ' m, ' +
                Math.abs(Math.round(shift)) + ' m ' + word + ' that edge, so the time ' + from +
                ' ' + edge + ' m is still sector ' + held + "'s";
    }
    // G48 (2026-12-05) — the two sentences RIG-STEPS step 8 promised and the page never printed. The
    // rig's answer to the v0.3.25 check was "the hover does not print the new angle or distance
    // sentence, though the page data carries `join_angle_deg` and `shift_gap_m`", so both numbers are
    // read from the payload here, beside the words that already exist: no new button, no move.
    //
    // (a) when the switch moved off the 200 m edge, the stretch between the edge and the switch is
    // drawn from one lap while the time is the other sector's. `shift_gap_m` is how far apart the two
    // laps' own lines are over it (the widest of the two recordings' own positions, `core.
    // ideal_overlay._shift_gap`), so the driver can see how far the drawn line sits from the line whose
    // time the sector uses — both laps named, because that is the question the driver asked.
    if (moved && join.shift_gap_m !== null && join.shift_gap_m !== undefined) {
      const drawnLap = shift > 0 ? join.from_lap : join.to_lap;
      const timedLap = shift > 0 ? join.to_lap : join.from_lap;
      // two stretches of one drive are usually the same lap *number*, so naming "lap 1 ... lap 1"
      // would name nothing: the one that is not the row above's is "the other drive's"
      const sameNumber = drawnLap === timedLap;
      joined += '; over those ' + Math.abs(Math.round(shift)) + ' m the drawn line is ' +
                (sameNumber ? "the other drive's lap " + drawnLap : 'lap ' + drawnLap + "'s") +
                ' and runs up to ' + Number(join.shift_gap_m).toFixed(1) + ' m from ' +
                (sameNumber ? "the timed lap's own line" : 'lap ' + timedLap + "'s own line");
    }
    // (b) the angle the drawn line turns through where it changes lap, against the road's own turn
    // over the **same run** (`road_turn_span_m`, the 10 m the angle is measured across — not the 30 m
    // that used to excuse Sebring T9's kink). A join that bends more than the road does says so in the
    // server's own words (`rule_note`), which already name both numbers; the page never invents one.
    if (join.join_angle_deg !== null && join.join_angle_deg !== undefined &&
        join.switch_kind !== 'blend') {
      const angle = Number(join.join_angle_deg).toFixed(1);
      const road = join.source_turn_deg;
      const span = join.road_turn_span_m;
      if (join.rule_met === false && join.rule_note) {
        joined += '; ' + join.rule_note;
      } else if (road !== null && road !== undefined) {
        joined += '; it turns ' + angle + '\u00b0 there, where the road turns ' +
                  Number(road).toFixed(1) + '\u00b0' +
                  (span !== null && span !== undefined
                    ? ' over the same ' + Math.round(span) + ' m' : '');
        // G48 (v0.3.27) - the rig's 2026-12-05 question, answered where the driver reads it:
        // "joins that turn more than the road yet pass the rule ... is there a floor in the rule? say
        // so in the hover if there is". There is one (`ideal_joins.KINK_ALLOWANCE_DEG`, 2.0 deg: a
        // 2 deg kink moves the drawn line 0.7 m over a 20 m step, less than the band's own cell), and
        // the server says when it is what let **this** join pass - `kink_note` is `None` otherwise, so
        // a join that is the road's own line gains no words.
        if (join.kink_note) {
          joined += ', ' + join.kink_note;
        }
      } else {
        joined += '; it turns ' + angle + '\u00b0 there';
      }
    } else if (join.rule_met === false && join.rule_note) {
      // a spread's own numbers are `drift_m` over its run, not an angle: the server names them in the
      // same words, so one branch prints them and the page still invents nothing (G48, 2026-12-05)
      joined += '; ' + join.rule_note;
    }
    // LOCAL FIX L86: a spread drawn as a cubic says why not the quintic, in the server's own words
    if (join.curve_note) {
      joined += '; ' + join.curve_note;
    }
  }
  const spreads = lap.blend_off_m || [];
  const spread = spreads.find((item) => item[0] === index);
  const drawn = spread ? ' — drawn ' + spread[1].toFixed(1) + ' m from lap ' + row.lap +
    "'s own line here" : '';
  return 'ideal, ' + where + ', lap ' + row.lap + (drive ? ' of ' + drive : '') +
         (row.from_native ? ' (its native copy)' : '') + joined + drawn;
}
function drawCursorDot(distance) {
  CURSOR_AT = distance === undefined ? null : distance;
  const old = map ? map.querySelector('.cursor-dot') : null;
  if (old && old.parentNode) old.parentNode.removeChild(old);
  if (!map || CURSOR_AT === null) return;
  const lap = referenceLap();
  if (!lap) return;
  const index = nearestIndexOn(lap, CURSOR_AT);
  if (index < 0) return;
  const x = lap.x_m[index], z = lap.z_m[index];
  if (x === null || z === null) return;
  const at = projection();
  const px = at.ox + (x - VIEW.x) * at.scale, py = at.oy + (z - VIEW.z) * at.scale;
  if (!(px > -20 && px < 1000 && py > -20 && py < 540)) return;      // off the visible map
  const ns = 'http://www.w3.org/2000/svg';
  const group = document.createElementNS(ns, 'g');
  group.setAttribute('class', 'cursor-dot');
  const ring = document.createElementNS(ns, 'circle');
  ring.setAttribute('cx', px); ring.setAttribute('cy', py); ring.setAttribute('r', 5.5);
  ring.setAttribute('fill', 'none'); ring.setAttribute('stroke', '#b91c1c');
  ring.setAttribute('stroke-width', 1.5);
  const hub = document.createElementNS(ns, 'circle');
  hub.setAttribute('cx', px); hub.setAttribute('cy', py); hub.setAttribute('r', 2.4);
  hub.setAttribute('fill', '#b91c1c');
  const note = document.createElementNS(ns, 'title');
  note.textContent = Math.round(CURSOR_AT) + ' m';
  group.appendChild(ring); group.appendChild(hub); group.appendChild(note);
  map.appendChild(group);
}
function setView(view) { VIEW = view; render(); }
function zoomAt(factor, fx, fy) {
  if (!VIEW) VIEW = wholeView();
  const cx = VIEW.x + fx * VIEW.w, cy = VIEW.z + fy * VIEW.h;
  const w = VIEW.w / factor, h = VIEW.h / factor;
  setView({x: cx - fx * w, z: cy - fy * h, w: w, h: h});
}
function panBy(dxPixels, dyPixels) {
  if (!VIEW) VIEW = wholeView();
  const rect = map.getBoundingClientRect();
  const w = Math.max(rect.width, 1), h = Math.max(rect.height, 1);
  setView({x: VIEW.x - dxPixels / w * VIEW.w, z: VIEW.z - dyPixels / h * VIEW.h,
           w: VIEW.w, h: VIEW.h});
}
function boxZoom(x0, y0, x1, y1) {
  if (!VIEW) VIEW = wholeView();
  setView({x: VIEW.x + x0 * VIEW.w, z: VIEW.z + y0 * VIEW.h,
           w: Math.max((x1 - x0) * VIEW.w, VIEW.w / 500),
           h: Math.max((y1 - y0) * VIEW.h, VIEW.h / 500)});
}
function resetView() { setView(wholeView()); }
function toData(event) {
  const rect = map.getBoundingClientRect();
  const scale = Math.min(944 / VIEW.w, 496 / VIEW.h);
  const ox = 10 + (960 - VIEW.w * scale) / 2, oy = 10 + (500 - VIEW.h * scale) / 2;
  const x = VIEW.x + ((event.clientX - rect.left) / rect.width * 980 - ox) / scale;
  const z = VIEW.z + ((event.clientY - rect.top) / rect.height * 520 - oy) / scale;
  return [x, z];
}
// G21: the other direction — a point on the track, in the map's own 980 x 520 units. The ghost
// replay draws its dots in this map, so it asks for this rather than repeating the camera arithmetic.
function project(x, z) {
  if (!VIEW) return [0, 0];
  const scale = Math.min(944 / VIEW.w, 496 / VIEW.h);
  const ox = 10 + (960 - VIEW.w * scale) / 2, oy = 10 + (500 - VIEW.h * scale) / 2;
  return [ox + (x - VIEW.x) * scale, oy + (z - VIEW.z) * scale];
}
window.linesProject = project;
if (map) {
  LINES_WHOLE = wholeView();
  if (LINES.focus && LINES.focus.from_m !== undefined) {
    setView(boundsOf(pointsInWindow(LINES.focus.from_m, LINES.focus.to_m)));
  } else {
    setView(LINES_WHOLE);
  }
  ZoomPan(map, {
    dragPans: true,
    wantsBox: (event) => event.shiftKey,
    zoomAt: zoomAt,
    panBy: panBy,
    boxZoom: boxZoom,
    reset: resetView,
    // G21 item 3: a click pins the cursor on the line (Escape, or a click away, lets it go)
    click: (x, y) => {
      const lap = referenceLap();
      if (!lap || !window.simcoachCursor) return;
      const rect = map.getBoundingClientRect();
      const [mx, mz] = toData({clientX: x + rect.left, clientY: y + rect.top});
      let best = -1, bestD = Infinity;
      for (let i = 0; i < lap.x_m.length; i++) {
        const px = lap.x_m[i], pz = lap.z_m[i];
        if (px === null || pz === null) continue;
        const gap = (px - mx) * (px - mx) + (pz - mz) * (pz - mz);
        if (gap < bestD) { bestD = gap; best = i; }
      }
      if (best >= 0 && Math.sqrt(bestD) <= 60) simcoachCursor.pin(lap.distance_m[best], 'lineview');
    }
  });
  map.addEventListener('mousemove', (event) => {
    if (!info || !VIEW) return;
    const [mx, mz] = toData(event);
    const parts = [];
    let nearestPublished = null;
    for (const lap of LINES.laps) {
      let best = -1, bestD = Infinity;
      for (let i = 0; i < lap.x_m.length; i++) {
        const x = lap.x_m[i], z = lap.z_m[i];
        if (x === null || z === null) continue;
        const d = (x - mx) * (x - mx) + (z - mz) * (z - mz);
        if (d < bestD) { bestD = d; best = i; }
      }
      if (best < 0) continue;
      const metres = Math.sqrt(bestD);
      if (metres > 60) continue;
      const offset = (lap.offset_m || [])[best];
      const distance = lap.distance_m[best];
      // LOCAL FIX L14: this line ran before `distance` existed ("Cannot access 'distance' before initialization")
      if (lap.number === LINES.reference || nearestPublished === null) nearestPublished = distance;
      const side = offset === null || offset === undefined ? '' :
        (offset >= 0 ? Math.abs(offset).toFixed(1) + ' m outside' : Math.abs(offset).toFixed(1) + ' m inside');
      // G35c: the all-time best is drawn as one more line, but it is not a lap of this drive — the
      // entry's own `name` ("PB 7:21.171") replaces the lap number it carries from its own drive.
      // G44: the ideal lap is no lap at all — the hover says which sector, which lap and which drive
      // that stretch of the line was measured on (`point_sector`, one answer from the server).
      const named = lap.ideal ? idealName(lap, best) :
        (lap.friend ? (lap.name || "a friend's lap") :
          (lap.pb ? (lap.name || 'PB') : 'lap ' + lap.number));
      parts.push((!lap.pb && !lap.friend && !lap.ideal && lap.number === LINES.best ? '★ ' : '') +
                 named + ' at ' + Math.round(distance) + ' m' + (side ? ': ' + side : ''));
    }
    // G36 (driver, 2026-12-02): the readout is a floating box next to the cursor, like the Graphs
    // tooltip — the line under the map sat below the window on the rig (y = 982 at 875 px high), so
    // hovering looked like it did nothing. Same look: ~88 % opaque, no blur, and it goes away with
    // the pointer.
    if (!parts.length) { info.style.display = 'none'; }
    else {
      const wrap = info.parentElement;
      const box = wrap ? wrap.getBoundingClientRect() : map.getBoundingClientRect();
      info.textContent = parts.join('  ·  ');
      info.style.display = 'block';
      const width = info.offsetWidth || 220, height = info.offsetHeight || 40;
      const left = event.clientX - box.left + 16;
      const top = event.clientY - box.top + 18;
      info.style.left = Math.max(4, Math.min(box.width - width - 4, left)) + 'px';
      info.style.top = Math.max(4, Math.min(box.height - height - 4, top)) + 'px';
    }
    // G21 item 3: the one cursor, fed from the map; under `off` this is a no-op
    if (nearestPublished !== null && window.simcoachCursor) simcoachCursor.set(nearestPublished, 'lineview');
  });
  map.addEventListener('mouseleave', () => { if (info) info.style.display = 'none'; });
  for (const button of document.querySelectorAll('[data-line]')) {
    button.addEventListener('click', () => {
      const [from, to] = button.dataset.line.split(':').map(Number);
      if (!(to > from)) { resetView(); return; }
      FOCUS = {label: button.textContent, lost: Number(button.dataset.lost) || 0, from_m: from, to_m: to};
      setView(boundsOf(pointsInWindow(from, to)));
    });
  }
  const slider = document.getElementById('zoomslider');
  if (slider) {
    slider.addEventListener('input', () => {
      const centreX = VIEW.x + VIEW.w / 2, centreZ = VIEW.z + VIEW.h / 2;
      const factor = LINES_WHOLE.w / VIEW.w;
      const span = Math.pow(500, Number(slider.value) / 100);
      const w = LINES_WHOLE.w / span, h = LINES_WHOLE.h / span;
      setView({x: centreX - w / 2, z: centreZ - h / 2, w: w, h: h});
    });
  }
  const zoomIn = document.getElementById('zoomin');
  const zoomOut = document.getElementById('zoomout');
  const zoomReset = document.getElementById('zoomreset');
  if (zoomIn) zoomIn.addEventListener('click', () => zoomAt(1.6, 0.5, 0.5));
  if (zoomOut) zoomOut.addEventListener('click', () => zoomAt(1 / 1.6, 0.5, 0.5));
  if (zoomReset) zoomReset.addEventListener('click', resetView);
  document.addEventListener('themechange', () => render());
  if (window.simcoachCursor) {
    const restored = simcoachCursor.restore();
    if (restored !== null) drawCursorDot(restored);
    simcoachCursor.onChange((distance, from) => {
      if (from === 'release') { drawCursorDot(null); return; }
      if (distance === null || distance === undefined) return;
      drawCursorDot(distance);
    });
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') simcoachCursor.release();
    });
    document.addEventListener('click', (event) => {
      if (!simcoachCursor.state().pinned) return;
      const inside = (node) => node && node.contains && node.contains(event.target);
      if (inside(map) || inside(document.getElementById('gainmap'))) return;
      simcoachCursor.release();
    });
  }
}
"""


# ------------------------------------------------------------------------------------ session tab
def session_body(report: dict, folder: str, selected: list[int],
                 hide_invalid: bool = False) -> str:
    """The Session tab: lap times over the session, the grip circle, shift points, tyre temperatures."""
    invalid = {entry.get("number") for entry in report.get("laps") or []
               if is_invalid_lap(entry)}
    parts = ["<div class='tabbody'>", _lap_strip(report, hide_invalid),
             "<h3>Laps</h3><table><tr><th>lap</th><th>type</th><th>time</th>"
             "<th>vs best</th><th>validity</th><th>why</th></tr>"]
    rows = []
    for entry in sorted(report.get("laps") or [], key=lambda item: -(item.get("number") or 0)):
        if hide_invalid and is_invalid_lap(entry):
            continue
        # G28: a valid lap's `reason` key is not its state — a lap the game accepted that the
        # analysis believes hit something says so in the one sentence (`hit something, lap still
        # valid`), and a lap with nothing to say says nothing. An invalid lap keeps the short key
        # here: its validity cell is the sentence on the other tabs, and the strip below carries the
        # whole of it. Never a word that reads as "thrown away" on a valid lap.
        state = _lap_state(entry)
        # LOCAL FIX L89: an invalid lap's reason in words ("track limits"), never its key
        if entry.get("valid"):
            reason = state
        else:
            reason = ((state or "").removeprefix("invalid – ")
                      or str(entry.get("reason") or "").replace("_", " "))
        reason = reason or entry.get("not_a_lap") or ""
        if entry.get("type") == "link":
            reason = ""                    # its validity cell has said what it is
        css = row_class(entry)
        rows.append(
            f"<tr{css}><td>{entry.get('number')}</td><td>{_esc(entry.get('type'))}</td>"
            f"<td>{_num(entry.get('time_s'), 3)}</td>"
            f"<td>{('%+.3f' % entry['delta_s']) if entry.get('delta_s') is not None else '—'}</td>"
            f"<td>{_esc(entry.get('validity_text') or ('valid' if entry.get('valid') else 'invalid'))}"
            f"</td><td>{_esc(reason)}</td></tr>")
    parts.append("".join(rows) + "</table>")
    parts.append(_sector_grid(folder, invalid if hide_invalid else set()))
    parts.append(_progress(folder))
    parts.append(_progress_chart(folder))
    parts.append(_grip_circle(folder))
    parts.append(_shift_table(folder))
    parts.append(_tyre_table(folder))
    parts.append("</div>")
    # G21 items 9 and 11: the two entrances, in a `<script>` inside the body they animate and
    # after the markup they read — the frame's own script blocks are the switch's, and a page the
    # driver reads must not gain a second timer: this block asks for a frame only while one of the
    # two is running, and for none at all when the switch says no.
    parts.append("<script>" + _session_motion_script() + "</script>")
    return "".join(parts)


def _lap_strip(report: dict, hide_invalid: bool = False) -> str:
    """Graph 9: every lap of the session, as its gap to the best, with the reason on the row.

    Not a bar chart of absolute lap times: on the 16:03 drive one "lap" is 4,410 s (a session left
    paused in the pit), and a shared axis scaled to that flattens every real lap to a sliver. The
    gap to the best lap is the number a driver reads anyway, so the bar is the gap and the lap time
    is printed beside it. A lap that is not pace (invalid, out, in, cut) has no gap: it keeps its
    time and its reason, in grey, with no bar to compare.
    """
    # G16a: the laps no trace reaches are rows here too, so the session's whole lap list reads one
    # way on this tab as well; they have no gap (nothing was measured) and stay grey.
    every_lap = list(report.get("laps") or []) + list(report.get("missing") or [])
    laps = sorted((entry for entry in every_lap if entry.get("time_s")
                   and not (hide_invalid and is_invalid_lap(entry))),
                  key=lambda item: -(item.get("number") or 0))          # G6: newest first
    if not laps:
        return ""
    reference = report.get("reference_lap")
    gaps = [abs(float(entry.get("delta_s") or 0.0)) for entry in laps
            if entry.get("delta_s") is not None]
    widest = max(gaps + [0.0]) or 1.0
    rows = []
    for entry in laps:
        time_s = float(entry["time_s"])
        valid = entry.get("valid") and entry.get("type") == "timed"
        css = "laprow" if valid else "laprow link" if entry.get("type") == "link" else "laprow bad"
        # G25: `reference` still draws the bars and links the comparison; only a valid timed lap
        # wears the ★ (`best_lap_number`)
        # G21 item 4: the ★ is the shared `.glint` span — `serve._MOTION_CSS` animates that one
        # class once in full, and leaves it still in calm, in off and under reduced motion. The
        # number, the space and the star are the v0.3.12 text, unchanged: the row still reads `3 ★`.
        star = (" <span class='glint'>★</span>"
                if entry.get("number") == report.get("best_lap") else "")
        delta = entry.get("delta_s")
        # G28: one sentence for the lap's state, from the one place (`_lap_state`): the validity
        # sentence for a lap that is not valid, the impact's own words for a valid lap that hit
        # something, and nothing for a normal flying lap — which then says why it has no bar, or its
        # type, exactly as v0.3.13 did.
        note = _lap_state(entry) or entry.get("why_not") or entry.get("type") or ""
        # G16b: the lap time beside the bar is the recorded time and the gap is measured on the rows'
        # clock; where they disagree the sentence explains it, appended to the tooltip (escaped on its
        # own, so the `&#10;` line break stays a line break)
        why = entry.get("time_note")
        tip = _esc(note) + (f" &#10;{_esc(why)}" if why else "")
        if delta is None:
            bar = "<span class='lapbar' style='width:0'></span>"
        else:
            width = min(100.0, abs(float(delta)) / widest * 100.0)
            colour = "var(--s-good)" if float(delta) < 0 else "var(--s-bad)"
            bar = f"<span class='lapbar' style='width:{max(width, 0.6):.1f}%;background:{colour}'></span>"
        rows.append(
            f"<a class='{css}' href='?laps={report.get('reference_lap') or ''},{entry.get('number')}"
            f"&tab=graphs' title='{tip} &#10;click to compare this lap in Graphs'>"
            f"<span class='lapno'>{entry.get('number')}{star}"
            f"</span><div class='lapbar-track'>{bar}</div>"
            f"<span class='laptime'>{_num(time_s, 3)} s</span>"
            f"<span class='lapdelta'>{('%+.3f' % delta) if delta is not None else '—'}</span>"
            f"<span class='lapwhy muted'>{_esc(note)}</span></a>")
    return ("<h3>Lap times over the session</h3><p class='muted'>the bar is the gap to the best lap "
            "(best lap ★ has none); grey rows are not pace — invalid, out, in or cut — and the "
            "reason is on the row</p>"
            "<div class='lapstrip'>" + "".join(rows) + "</div>")


def _pool_stamp(sessions: Path) -> tuple:
    """Every drive of a sessions folder by its `session.json`'s size and time — and its driver name.

    The driver sidecar (`core.driver.DRIVER_JSON`) is part of the stamp: naming or renaming a
    drive changes whose progress table it belongs to, and the table must not answer from the pool
    as it was under the old name.
    """
    from core import driver as core_driver
    from core.driver import DRIVER_JSON
    from core.session import SESSION_JSON

    out = []
    for path in sorted(sessions.iterdir()):
        try:
            stat = (path / SESSION_JSON).stat()
        except OSError:                    # not a drive
            continue
        try:
            whose = (path / DRIVER_JSON).stat()
            driver_stamp: tuple[Any, ...] | None = (path.name, whose.st_size, whose.st_mtime_ns,
                                                    core_driver.stamp(path) is not None
                                                    and len(core_driver.stamp(path) or ()) > 2)
        except OSError:
            driver_stamp = None
        out.append((path.name, stat.st_size, stat.st_mtime_ns, driver_stamp))
    return tuple(out)


def _series_cached(folder: str, series_id: str) -> dict | None:
    """`analysis.series.build`, cached on the session folder's `session.json` mtime.

    The sector grid on the 13-lap drive costs 4.2 s to measure and a finished session never changes,
    so the tab must not re-measure it on every render. `None` means the series is unavailable: the
    panel is dropped, never drawn empty.
    """
    from pathlib import Path

    from analysis import series

    try:
        meta = Path(folder) / "session.json"
        key = (str(folder), series_id, meta.stat().st_mtime if meta.is_file() else 0.0)
        if series_id == "progress":
            # this one is about every drive beside the folder, so any of them changing is a new answer
            key += (_pool_stamp(Path(folder).parent),)
    except OSError:
        return None
    if key not in _SERIES_CACHE and series_id in SERIES_KEPT:
        held = _series_read(Path(folder), series_id)          # LOCAL FIX L33
        if held is not None:
            _SERIES_CACHE[key] = held
    if key not in _SERIES_CACHE:
        # Keep a few entries: this used to clear the whole cache on every miss, so the sector grid,
        # the progress table and the shift table evicted each other and the shift table re-read
        # `max_rpm` for every lap on every render (0.86 s on the 13-lap drive — found while
        # doing G10a). The bound is the process's **bytes** now (2026-12-04): one of these is
        # every lap of a 25 km drive, which is not a small entry, and "eight" was a guess.
        try:
            _SERIES_CACHE[key] = series.build(folder, series_id)
        except Exception:
            return None
        if ((_SERIES_CACHE[key] or {}).get("meta") or {}).get("updating"):
            return _SERIES_CACHE.pop(key)  # a drive in it has no stored answer yet: ask again next time
        if series_id in SERIES_KEPT:
            _series_write(Path(folder), series_id, _SERIES_CACHE[key])      # LOCAL FIX L33
    return _SERIES_CACHE[key]


#: LOCAL FIX L33 (rig 2026-12-10): **a finished drive's own Session-tab series are kept on disk.**
#: The sector grid reads every lap's trace (2.8 s for the 17-lap 16:03-2 drive, measured), and it was
#: only ever kept in memory — so each drive's first Session tab after every restart paid it again
#: (1.8 s on the rig). Only the series that are about **this drive alone** are kept: the sector grid
#: and the shift table. `progress` is about the whole pool and is not. The record is this drive's
#: answer while its `session.json`, its stream and its `laps` directory stand as they were, and while
#: `SERIES_RULES_GENERATION` is the one it was made by — **bump it by hand when what
#: `analysis.series` computes for these two changes**. Nothing is written for a drive being recorded.
SERIES_KEPT = ("sector_grid", "shift")
SERIES_RULES_GENERATION = 1


def _series_file(folder: "Path", series_id: str) -> "Path":
    from core import state
    from laps import facts

    return state.cache_directory("series") / facts.drive_identity(folder) / f"{series_id}.json"


def _series_key(folder: "Path") -> list | None:
    from core.session import _folder_key

    if (folder / "session.inprogress").exists():
        return None
    try:
        laps = (folder / "laps").stat().st_mtime_ns
    except OSError:
        laps = None
    own = _folder_key(folder)
    if own is None:
        return None
    return json.loads(json.dumps([SERIES_RULES_GENERATION, list(own), laps], default=str))


def _series_read(folder: "Path", series_id: str) -> dict | None:
    try:
        key = _series_key(folder)
        if key is None:
            return None
        record = json.loads(_series_file(folder, series_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or record.get("key") != key:
        return None
    data = record.get("data")
    return data if isinstance(data, dict) else None


def _series_write(folder: "Path", series_id: str, data: dict) -> None:
    import os

    try:
        key = _series_key(folder)
        if key is None:
            return
        # only an answer that survives the round trip unchanged is kept: what is read back must
        # be what was built
        text = json.dumps({"v": 1, "key": key, "data": data})
        if json.loads(text)["data"] != data:
            return
        path = _series_file(folder, series_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except (OSError, TypeError, ValueError):
        pass


_SERIES_CACHE = memory.ByteCache("serve_tabs.series")


def forget(session_id: str) -> None:
    """Forget every measurement held for a session (G9: after a delete or a lap removal).

    The caches are keyed by folder path, not by the session id, and a delete changes what is on disk
    under that path — so the safe thing is to drop them all. They are cheap to rebuild.
    """
    from analysis import timeloss

    _SERIES_CACHE.clear()
    _MEASURE_CACHE.clear()
    try:
        timeloss.clear_caches()
    except Exception:          # noqa: BLE001 - a cache that cannot be cleared must not break a delete
        pass


def _sector_grid(folder: str, skip: set | None = None) -> str:
    """Graph 10: sector × lap colour grid, measured on the contract's 200 m micro-sectors.

    `analysis.series` times each sector from the lap clock and colours it against the reference —
    purple = fastest in the session, green = faster than the best lap, yellow = slower. The grid is
    where a consistent driver and a fast one look different at a glance.
    """
    data = _series_cached(folder, "sector_grid")
    if not data or not data.get("available") or not data.get("marks"):
        return ""
    meta = data.get("meta") or {}
    laps = list(meta.get("laps") or [])
    sectors = int(meta.get("sectors") or 0)
    if not laps or not sectors:
        return ""
    cells: dict[tuple, dict] = {(mark["lap"], mark["sector"]): mark for mark in data["marks"]}
    rows = []
    for number in laps:
        if skip and number in skip:
            continue
        row = []
        for sector in range(1, sectors + 1):
            mark = cells.get((number, sector)) or {}
            colour = mark.get("colour")
            css = {"purple": "var(--s-purple)", "green": "var(--s-green)",
                   "yellow": "var(--s-yellow)"}.get(colour, "var(--sector-none)")
            try:
                start = float(mark.get("from_m"))
                end = float(mark.get("to_m"))
                span = f"{start:.0f}–{end:.0f} m"
            except (TypeError, ValueError):
                span = "no data"
            time_s = mark.get("time_s")
            title = (f"lap {number} sector {sector} ({span}): "
                     + (f"{float(time_s):.3f} s" if time_s is not None else "not measured")
                     + (f" — {colour}" if colour else ""))
            row.append(f"<span class='sector' style='background:{css}' title='{_esc(title)}'></span>")
        rows.append(f"<div class='sectorrow'><span class='lapno'>{number}</span>"
                    "<div class='sectors' style='grid-template-columns:repeat("
                    f"{sectors},1fr)'>" + "".join(row) + "</div></div>")
    return ("<h3>Sector grid — every 200 m, every lap</h3>"
            "<p class='muted'>purple fastest in the session, green faster than the best lap, yellow "
            "slower; a grey cell was not measured. Hover a cell for its time.</p>"
            "<div class='sectorgrid'>" + "".join(rows) + "</div>")


def _progress(folder: str) -> str:
    """Graph 11: the best lap of every drive of this car, track and layout, oldest first."""
    data = _series_cached(folder, "progress")
    if not data or not data.get("available"):
        return ""
    x = data.get("x") or {}
    names = list(x.get("values") or [])
    series = {entry.get("label"): entry.get("values") or [] for entry in data.get("series") or []}
    best = series.get("best lap") or []
    laps_driven = series.get("laps driven") or []
    if len(names) < 1:
        return ""
    marks = {mark.get("session"): mark for mark in data.get("marks") or [] if mark.get("session")}
    rows = []
    fastest = min((value for value in best if value), default=None)
    for index, name in enumerate(names):
        mark = marks.get(name) or {}
        time_s = best[index] if index < len(best) else None
        driven = laps_driven[index] if index < len(laps_driven) else None
        delta = (f"{time_s - fastest:+.3f}" if time_s is not None and fastest is not None else "—")
        star = " ★" if time_s is not None and time_s == fastest else ""
        rows.append(f"<tr><td>{_esc(mark.get('date_utc') or name)}</td>"
                    f"<td>{_num(time_s, 3)}{star}</td><td>{delta}</td>"
                    f"<td>{driven if driven is not None else '—'}</td>"
                    f"<td class='muted'>{_esc(name)}</td></tr>")
    # one row a drive, and a track driven every day soon fills a screen: folded, as the notes under the chart
    return ("<h3>Progress — best lap per session</h3>"
            "<details class='progresslist'><summary class='muted'>every drive of this "
            f"car, track and layout in the sessions folder, oldest first ({len(rows)})</summary>"
            "<table id='progress'>"
            "<tr><th>session</th><th>best lap</th><th>vs best</th><th>laps</th>"
            "<th>folder</th></tr>" + "".join(rows) + "</table></details>")


def _progress_chart(folder: str) -> str:
    """Graph 11 drawn as a chart: the progress table's own rows, best lap over time.

    The table above is untouched; this panel reads the same `progress` series out of the cache
    (`_series_cached`) and `core.progress_chart` draws it: one dot per row, a line per set of
    conditions, in the page's colour variables. A folder whose progress series is unavailable — or
    whose drives carry no readable date — renders no chart panel (§13 D3).
    """
    data = _series_cached(folder, "progress")
    if not data or not data.get("available"):
        return ""
    from core import progress_chart

    return progress_chart.panel(data)


def _session_motion_script() -> str:
    """G21 items 9 and 11: the Session tab's two entrances — the progress table drawing in,
    and the sector grid flashing its purple, green and yellow across the laps.

    Both animations are the page's *entrance*, never its drawing: the markup above is the whole
    picture and this block only lends it inline styles for the length of one animation, then takes
    every one of them away again, so the last frame is the still page v0.3.12 rendered — the same
    cells in the same colours with the same numbers in them. Nothing here writes text, adds an
    element, sets a colour or a size, or reads the layout (no `getBoundingClientRect`: the page
    never reflows for it), and no timer is created: one frame at a time, and none after the last.

    It asks `simcoachMotionOn('progress', false)` and `simcoachMotionOn('sectors', false)`. Neither
    teaches anything — they are decoration — so `calm` keeps neither, `off` keeps nothing, and
    `prefers-reduced-motion: reduce` answers like calm even in full (the switch's own
    `_motion_ask_js` folds that in, which is why this block asks instead of reading the attribute).

    **The ask waits for one frame, and that is the whole point of the shape below.** `core.serve.
    _page` prints the asking side *after* the body, so on the page as it is served this block runs
    before `window.simcoachMotionOn` exists. Writing the first frame here and asking later would
    animate a page whose switch says `off`; so nothing is written here at all: one frame is asked
    for, and the answer is taken in that frame — before the first paint — and only then does the
    page learn the animation's first frame. A page whose switch says no therefore asks for exactly
    one frame and writes nothing. A page that arrives hidden asks for none at all, a page hidden
    half way through is finished where it stands, and a switch turned to `calm` or `off` while one
    is running does the same (`motionchange` on the document — no polling).

    The progress rows fade in from the left, oldest first, over 380 ms with a 40 ms step (capped at
    460 ms, so the tab's longest table is still under a second). The sector cells flash their own
    colour (opacity only — the cell's `background` is never touched) along the diagonal a lap's
    sectors and the laps make: 240 ms each, 16 ms per step across the grid, capped at 440 ms.
    """
    return r"""
(function () {
  const rowsOf = (table) => {
    const out = [];
    if (!table || !table.rows) return out;
    for (let i = 1; i < table.rows.length; i += 1) out.push(table.rows[i]);   // row 0, the header
    return out;
  };
  const delays = (count, gap, cap) => {
    const at = [];
    const step = Math.min(gap, cap / Math.max(count - 1, 1));
    for (let i = 0; i < count; i += 1) at.push(Math.min(i * step, cap));
    return at;
  };
  const motionOn = (name) => {
    if (typeof window.simcoachMotionOn !== 'function') return false;   // no asking side: draw nothing
    try { return !!window.simcoachMotionOn(name, false); } catch (error) { return false; }
  };

  // what the page has to offer, gathered now and drawn only once the switch has answered
  const plans = [];
  const plan = (name, nodes, at, duration, frame, still) => {
    if (nodes.length) plans.push({name: name, nodes: nodes, at: at, duration: duration,
                                  frame: frame, still: still});
  };
  const progress = rowsOf(document.getElementById('progress'));
  plan('progress', progress, delays(progress.length, 40, 460), 380,
       (node, k) => {
         node.style.opacity = (0.15 + 0.85 * k).toFixed(3);
         node.style.transform = 'translateX(' + (-6 * (1 - k)).toFixed(2) + 'px)';
       },
       (node) => { node.style.opacity = ''; node.style.transform = ''; });

  const grid = document.querySelectorAll ? document.querySelectorAll('.sectorrow') : [];
  const cells = [], diagonal = [];
  let widest = 0;
  for (let r = 0; r < grid.length; r += 1) {
    const inside = grid[r].querySelectorAll ? grid[r].querySelectorAll('.sector') : [];
    for (let c = 0; c < inside.length; c += 1) {
      cells.push(inside[c]);
      diagonal.push(r + c);
      widest = Math.max(widest, r + c);
    }
  }
  if (cells.length) {
    const step = Math.min(16, 440 / Math.max(widest, 1));
    const at = [];
    for (let i = 0; i < diagonal.length; i += 1) at.push(Math.min(diagonal[i] * step, 440));
    plan('sectors', cells, at, 240,
         (node, k) => { node.style.opacity = (0.08 + 0.92 * k).toFixed(3); },
         (node) => { node.style.opacity = ''; });
  }

  const entrances = [];
  let left = 0, began = -1, asked = 0, live = false;
  const settle = (job, i) => {
    job.still(job.nodes[i]);
    job.done[i] = true;
    left -= 1;
  };
  const tick = (now) => {
    asked = 0;
    if (!live) return;
    if (began < 0) began = now;              // the first frame's own timestamp
    const elapsed = now - began;
    for (let j = 0; j < entrances.length; j += 1) {
      const job = entrances[j];
      for (let i = 0; i < job.nodes.length; i += 1) {
        if (job.done[i]) continue;
        const k = (elapsed - job.at[i]) / job.duration;
        if (k < 0) continue;                 // not its turn yet: it waits at its first frame
        if (k >= 1) { settle(job, i); continue; }
        job.frame(job.nodes[i], k);
      }
    }
    if (left <= 0) { live = false; return; } // the last frame is the still page: no new frame
    asked = window.requestAnimationFrame(tick);
  };
  const stillEverything = () => {
    for (let j = 0; j < entrances.length; j += 1) {
      const job = entrances[j];
      for (let i = 0; i < job.nodes.length; i += 1) {
        if (job.done[i]) continue;
        job.still(job.nodes[i]);
        job.done[i] = true;
        left -= 1;
      }
    }
    live = false;
    if (asked && window.cancelAnimationFrame) window.cancelAnimationFrame(asked);
    asked = 0;
  };
  const begin = () => {
    for (let j = 0; j < entrances.length; j += 1) {
      const job = entrances[j];
      for (let i = 0; i < job.nodes.length; i += 1) {
        job.frame(job.nodes[i], 0);          // the first frame, before anything is painted
        left += 1;
      }
    }
    live = true;
    began = -1;
    asked = window.requestAnimationFrame(tick);
  };
  const decide = () => {
    asked = 0;
    for (let p = 0; p < plans.length; p += 1) {
      if (!motionOn(plans[p].name)) continue;
      const done = [];
      for (let i = 0; i < plans[p].nodes.length; i += 1) done.push(false);
      entrances.push({nodes: plans[p].nodes, at: plans[p].at, duration: plans[p].duration,
                      frame: plans[p].frame, still: plans[p].still, done: done});
    }
    if (entrances.length) begin();           // the switch said no: nothing was written, nothing more
  };

  if (plans.length && typeof window.requestAnimationFrame === 'function' && !document.hidden) {
    asked = window.requestAnimationFrame(decide);
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) stillEverything();
    });
    // the driver can turn the switch while an entrance is running: `off` — or `calm`, which keeps
    // neither of these, since neither teaches — finishes it where it stands, at once
    document.addEventListener('motionchange', () => {
      if (live && (!motionOn('progress') || !motionOn('sectors'))) stillEverything();
    });
  }
})();
"""


def _measure_cached(folder: str, kind: str, measure):
    """Memoise one of `analysis.charts`' measurements on the session folder's mtime.

    Each of them calls `timeloss.load_session`, which parses every lap file: 4.3 s on the 13-lap
    rig drive, and the tyre table adds 9 s of its own. A finished session never changes, so the
    Session tab measures each panel once per app run and re-renders from memory after that.
    """
    from pathlib import Path

    try:
        meta = Path(folder) / "session.json"
        key = (str(folder), kind, meta.stat().st_mtime if meta.is_file() else 0.0)
    except OSError:
        return None
    # LOCAL FIX L33: the grip circle and the tyre table are this drive's own measurements too
    # (`analysis.charts` reads only this folder for them), so they are kept on disk the same way.
    kept = kind in MEASURES_KEPT
    if key not in _MEASURE_CACHE and kept:
        held = _series_read(Path(folder), f"measure-{kind}")
        if held is not None:
            _MEASURE_CACHE[key] = held
    if key not in _MEASURE_CACHE:
        try:
            _MEASURE_CACHE[key] = measure(folder)
        except Exception:
            return None
        if kept and isinstance(_MEASURE_CACHE[key], dict):
            _series_write(Path(folder), f"measure-{kind}", _MEASURE_CACHE[key])
    return _MEASURE_CACHE[key]


MEASURES_KEPT = ("grip", "tyres")


#: Every panel of the Session tab, per folder — and the old dict had **no bound at all**, so the
#: working set grew with the number of folders the driver opened in one run. Charged now, like the
#: rest (`core.memory`).
_MEASURE_CACHE = memory.ByteCache("serve_tabs.measure")


def _grip_circle(folder: str) -> str:
    """Graph 12: lateral against longitudinal acceleration of the reference lap."""
    from analysis import charts

    data = _measure_cached(folder, "grip", charts.grip_points)
    if not data or not data.get("points"):
        return "<h3>Grip circle</h3><p class='muted'>this session records no accelerations</p>"
    return ("<h3>Grip circle — lap " + str(data["lap"]) + "</h3>"
            "<p class='muted'>lat_g across, long_g down; the car's own envelope, not a 1.0 g circle</p>"
            "<svg id='grip' viewBox='0 0 420 260' preserveAspectRatio='xMidYMid meet' "
            "class='grip'></svg><div id='gripinfo' class='muted'>&nbsp;</div>"
            f"<script>const GRIP = {json.dumps(data['points'], separators=(',', ':'))};</script>"
            "<script>" + _grip_script() + "</script>")


def _grip_script() -> str:
    return r"""
const grip = document.getElementById('grip');
if (grip) {
  const box = [60, 10, 340, 220];             // x, y, width, height inside the viewBox
  const extent = (values) => {
    let lo = Infinity, hi = -Infinity;
    for (const v of values) { if (v < lo) lo = v; if (v > hi) hi = v; }
    if (!isFinite(lo)) return [-1, 1];
    const pad = Math.max((hi - lo) * 0.08, 0.1);
    return [lo - pad, hi + pad];
  };
  const lats = GRIP.map((p) => p[0]), lons = GRIP.map((p) => p[1]);
  const [x0, x1] = extent(lats), [y0, y1] = extent(lons);
  const px = (v) => box[0] + (v - x0) / (x1 - x0) * box[2];
  const py = (v) => box[1] + (1 - (v - y0) / (y1 - y0)) * box[3];
  const ns = 'http://www.w3.org/2000/svg';
  for (const axis of ['x', 'y']) {
    const line = document.createElementNS(ns, 'line');
    if (axis === 'x') { line.setAttribute('x1', px(0)); line.setAttribute('x2', px(0));
      line.setAttribute('y1', box[1]); line.setAttribute('y2', box[1] + box[3]); }
    else { line.setAttribute('y1', py(0)); line.setAttribute('y2', py(0));
      line.setAttribute('x1', box[0]); line.setAttribute('x2', box[0] + box[2]); }
    line.setAttribute('style', 'stroke:var(--zero)');       // the page's own colours, in every mode
    grip.appendChild(line);
  }
  for (const [lat, lon] of GRIP) {
    const dot = document.createElementNS(ns, 'circle');
    dot.setAttribute('cx', px(lat)); dot.setAttribute('cy', py(lon)); dot.setAttribute('r', 1.3);
    dot.setAttribute('style', 'fill:var(--sel)'); dot.setAttribute('opacity', 0.45);
    grip.appendChild(dot);
  }
  // G5e: the acceleration under the cursor, so the circle answers a question
  const readout = document.getElementById('gripinfo');
  grip.addEventListener('mousemove', (event) => {
    if (!readout) return;
    const rect = grip.getBoundingClientRect();
    const mx = (event.clientX - rect.left) / Math.max(rect.width, 1) * 420;
    const my = (event.clientY - rect.top) / Math.max(rect.height, 1) * 260;
    let best = null, bestD = Infinity;
    for (const point of GRIP) {
      const x = px(point[0]), y = py(point[1]);
      const d = (x - mx) * (x - mx) + (y - my) * (y - my);
      if (d < bestD) { bestD = d; best = point; }
    }
    if (!best || bestD > 900) { readout.innerHTML = '&nbsp;'; return; }
    readout.textContent = best[0].toFixed(2) + ' g lateral, ' + best[1].toFixed(2) +
                          ' g longitudinal';
  });
  grip.addEventListener('mouseleave', () => { if (readout) readout.innerHTML = '&nbsp;'; });
}
"""


def _shift_table(folder: str) -> str:
    """Graph 13: the rpm the driver reached at each upshift, per gear, against the best shift point.

    Read from `analysis.series.shift`, not from a separate counter: AMS2 reports gear 0 through
    every upshift (measured: 30 runs of `3→0`, 26 of `0→4`, one `3→2` in a 25 km lap), so a rule keyed
    on "gear higher than the last gear" finds 46 upshifts where there are 141. `best shift point` is
    the centre of the 250 rpm bin with the highest median full-throttle `long_g` in that gear — an
    acceleration estimate, which the caption says rather than presenting it as the engine's advice.
    """
    data = _series_cached(folder, "shift")
    if not data or not data.get("available") or not data.get("series"):
        return ""
    gears = list((data.get("x") or {}).get("values") or [])
    columns = {entry.get("label"): entry.get("values") or [] for entry in data["series"]}
    counts = columns.get("upshifts measured") or []
    if not gears or not counts:
        return ""
    all_label = "driver's shift rpm (all upshifts)"
    full_label = "driver's shift rpm (full throttle)"
    best_label = "best shift point"

    def cell(label: str, index: int) -> str:
        values = columns.get(label) or []
        value = values[index] if index < len(values) else None
        return _num(value, 0) if value is not None else "—"

    rows = []
    for index, gear in enumerate(gears):
        rows.append(f"<tr><td>{gear} → {int(gear) + 1}</td>"
                    f"<td>{cell(all_label, index)}</td>"
                    f"<td>{cell(full_label, index)}</td>"
                    f"<td>{cell(best_label, index)}</td>"
                    f"<td>{int(counts[index])}</td></tr>")
    meta = data.get("meta") or {}
    method = meta.get("method") or ""
    return ("<h3>Shift points — every lap of the drive</h3>"
            "<p class='muted'>the rpm the gear had reached at each upshift"
            + (f"; {meta.get('upshifts')} upshifts on the drive, {meta.get('full_throttle_upshifts')} "
               "at full throttle" if meta.get("upshifts") else "")
            + ". The last column is the 250 rpm bin where the recorded acceleration was strongest in "
              "that gear — an estimate, not the engine's advice: in a high-downforce car it is biased "
              "low, because higher rpm means higher speed and more drag."
            + (f" Method as the measurement states it: {_esc(method)}." if method else "") + "</p>"
            "<table><tr><th>gear</th><th>shift rpm</th><th>at full throttle</th>"
            "<th>acceleration peak (est.)</th><th>upshifts</th></tr>" + "".join(rows) + "</table>")


def _tyre_table(folder: str) -> str:
    """Graph 14: one median surface temperature per lap and wheel."""
    from analysis import charts

    data = _measure_cached(folder, "tyres", charts.tyre_temperatures)
    if not data:
        return ""
    laps = [row for row in data.get("laps") or []
            if any(row.get(wheel) is not None for wheel in ("fl", "fr", "rl", "rr"))]
    if not laps:
        return ""
    rows = "".join(
        f"<tr><td>{row['number']}</td>"
        + "".join(f"<td>{('%.1f' % row[wheel]) if row.get(wheel) is not None else '—'}</td>"
                  for wheel in ("fl", "fr", "rl", "rr")) + "</tr>"
        for row in laps)
    return ("<h3>Tyre temperatures</h3><p class='muted'>median surface temperature per lap</p>"
            "<table><tr><th>lap</th><th>FL</th><th>FR</th><th>RL</th><th>RR</th></tr>"
            + rows + "</table>")


# ------------------------------------------------------------------------------------------------
# What a page says while the sweep is updating a drive, and what it prepares before the click
# ------------------------------------------------------------------------------------------------
#: v0.3.32. Two small pieces, both of them the driver's ask rather than an ornament:
#:
#: * `updating_mark` — the one line a Report prints when its numbers are the stored ones and the
#:   background pass is rebuilding them. It says what is true and stops: the rows below are what is
#:   stored, the sweep is on it. No page may say more than it knows (the driver's own words about the
#:   second screen's *"kept on"*: *"why do we need to know that? it is useless"*).
#: * `prefetch_script` — §3 E of the 2026-12-03 analysis, and McMaster's best-known trick: resting
#:   the mouse on a link prepares the page behind it. `data-prefetch` marks the targets (History's
#:   drive links, the Report's other tabs); the script waits `settle` ms so a mouse crossing a list of
#:   ninety drives fetches nothing, asks each address at most once, and stops after `most` pages so a
#:   sweep of the pointer cannot queue the whole pool. It fetches, it does not navigate: the response
#:   is dropped, and what it leaves behind is the server's own stored answers — the drive's record,
#:   the ideal chunk, the tab's render — which is the point.
_UPDATING_MARK = (' <span class="upd" title="the background pass is redoing this drive">'
                  "updating</span>")


def updating_mark() -> str:
    """The Report's one short line: the numbers are the stored ones, the sweep is rebuilding them."""
    return ('\n<p class="muted updnote">the numbers on this page are the stored ones — '
            "the background pass is updating this drive</p>")


def prefetch_script() -> str:
    """Prepare a link's page when the mouse rests on it — once, capped, and never on a metered link.

    The rules, because a prefetch that is careless is worse than none:

    * **a rest, not a pass**: `settle` (140 ms) after the pointer stops, so crossing a list of ninety
      History rows fetches nothing;
    * **once per address**, for this page load;
    * **at most `most` (6) pages**, so a slow drift down the list cannot queue thirty renders on the
      machine that is recording;
    * **not on a save-data or 2G link** (`navigator.connection`), because a local app on a phone over
      the LAN is exactly the case it describes;
    * **nothing when the pointer is a finger**: a touch is followed by the click, and the click is the
      page — `pointerenter` from a mouse or a pen only;
    * it is a `fetch` with the browser's own cache, so a page already visited is not even asked for.

    The driver's model is McMaster-Carr (`docs/reference/mcmaster.md`): *"a click must never cost them
    time"*. On one machine the click costs a render; this is how the render is paid for before the
    click.
    """
    return r"""
(function () {
  const targets = document.querySelectorAll ? document.querySelectorAll('[data-prefetch]') : [];
  if (!targets.length || !window.fetch) return;
  const connection = navigator.connection || navigator.mozConnection || null;
  if (connection && (connection.saveData || /(^|-)2g$/.test(connection.effectiveType || ''))) return;
  const done = new Set();
  const SETTLE = 140, MOST = 6;
  let timer = null, asked = 0;
  function prepare(link) {
    const href = link.getAttribute('href');
    if (!href || done.has(href) || asked >= MOST) return;
    done.add(href); asked += 1;
    try { fetch(href, {credentials: 'same-origin', cache: 'default'}).catch(function () {}); }
    catch (error) { /* a browser that refuses the ask keeps the click as it was */ }
  }
  for (let i = 0; i < targets.length; i += 1) {
    const link = targets[i];
    link.addEventListener('pointerenter', function (event) {
      if (event.pointerType && event.pointerType !== 'mouse' && event.pointerType !== 'pen') return;
      if (timer) clearTimeout(timer);
      timer = setTimeout(function () { prepare(link); }, SETTLE);
    });
    link.addEventListener('pointerleave', function () {
      if (timer) { clearTimeout(timer); timer = null; }
    });
    link.addEventListener('focus', function () { prepare(link); });
  }
})();
"""
