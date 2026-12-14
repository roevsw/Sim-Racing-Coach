"""G21 — the motion switch, the driver's control, and the ghost replay on Lines.

The driver's request (FIX-LIST G21, 2026-12-01) is one switch with three settings — **full**,
**calm** (only the animations that teach: the ghost replay, the gain map, the linked cursor, the live
car dot) and **off** (nothing moves, except the ghost replay when Play is pressed) — remembered by
the page, obeying `prefers-reduced-motion`, and costing the recorder nothing. The control is the
driver's own design: a slim column floating at the left edge, vertically centred, fixed, faint until
it is used, never covering numbers, graph lines or the map.

What a test can honestly pin here:

* the attribute is written in the **head**, by the same inline script that sets the colour mode, so
  the page is never painted in a setting the driver did not choose;
* the control is one icon opening to the three choices, `position: fixed`, re-centred by CSS alone,
  and the page keeps room for it (a gutter at the left, icon only on a narrow window);
* the global exists and answers the three questions the other animations ask — and with
  `prefers-reduced-motion` it says no to everything outside the calm set **even in full**;
* the ghost replay draws one dot per ticked lap on the laps' own clocks (G23), starts only when
  Play is pressed, has
  1x/2x/4x and a progress bar, ends with a sentence, and asks for **no frame at all** while the page
  is hidden;
* on a drive with positions it works; on SimHub (no x/z) the page says why there is nothing to replay;
* the Report and Session pages are otherwise byte for byte what v0.3.10 shipped.

The executed half (the `quickjs` tests) is a development check, exactly like `tests/test_g18_logo.py`:
without the engine those skip and the rest still runs. Nothing here judges the look — the driver does.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from real_drives import drive, require

from ingest.synthetic import SyntheticTrack, write_session
from installer import script_check as scripts

REPO = Path(__file__).resolve().parents[1]
TABS = ("report", "graphs", "lines", "session")
IMOLA_NATIVE = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")


@pytest.fixture(scope="module")
def folder(tmp_path_factory) -> Path:
    base = tmp_path_factory.mktemp("g21")
    return write_session(base, SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=10),
                         laps=3, hz=30.0)


@pytest.fixture(scope="module")
def pages(folder) -> dict[str, str]:
    """Every page the app serves, as the browser receives it."""
    from fastapi.testclient import TestClient

    from core import serve

    previous_sessions, previous_service = serve.SESSIONS_DIR, serve._service
    serve.SESSIONS_DIR, serve._service = folder.parent, None
    serve._REPORT_CACHE.clear()
    try:
        client = TestClient(serve.app)
        rendered = {"main": client.get("/").text, "history": client.get("/history").text}
        for tab in TABS:
            rendered[tab] = client.get(f"/session/{folder.name}?tab={tab}").text
    finally:
        serve.SESSIONS_DIR, serve._service = previous_sessions, previous_service
        serve._REPORT_CACHE.clear()
    return rendered


@pytest.fixture()
def client(folder):
    """`(TestClient, the serve module, the session's folder name)` over the synthetic session."""
    from fastapi.testclient import TestClient

    from core import serve

    previous_sessions, previous_service = serve.SESSIONS_DIR, serve._service
    serve.SESSIONS_DIR, serve._service = folder.parent, None
    serve._REPORT_CACHE.clear()
    try:
        yield TestClient(serve.app), serve, folder.name
    finally:
        serve.SESSIONS_DIR, serve._service = previous_sessions, previous_service
        serve._REPORT_CACHE.clear()


def _drive_page(folder, tab: str = "lines", laps: str | None = None) -> str:
    """One page of a real drive, through the app; `laps` is the URL's own tick list."""
    from fastapi.testclient import TestClient

    from core import serve

    previous_sessions, previous_service = serve.SESSIONS_DIR, serve._service
    serve.SESSIONS_DIR, serve._service = folder.parent, None
    serve._REPORT_CACHE.clear()
    try:
        url = f"/session/{folder.name}?tab={tab}" + (f"&laps={laps}" if laps else "")
        return TestClient(serve.app).get(url).text
    finally:
        serve.SESSIONS_DIR, serve._service = previous_sessions, previous_service
        serve._REPORT_CACHE.clear()


def _payload(page: str, name: str) -> dict:
    """The JSON a tab embeds for its script: `const REPLAY = {...};` and friends."""
    found = re.search(r"const " + name + r" = (\{.*?\});</script>", page, re.S)
    assert found, f"the page carries no `const {name}`"
    return json.loads(found.group(1))


# ------------------------------------------------------------------ the attribute, before every paint
def test_the_motion_attribute_is_in_the_head_of_every_page(pages) -> None:
    """`<html data-motion>` is written by the head script that already sets the colour mode.

    Before the first paint, from `localStorage['simcoach.motion']`, defaulting to `full`: the same
    rule the theme has always followed, and for the same reason — the driver must never see the page
    in a setting they did not choose.
    """
    for name, page in pages.items():
        assert page.startswith('<!doctype html>\n<html lang="en" data-motion="full">'), name
        head = page[page.index("<script>"):page.index("<style>")]
        assert "localStorage.getItem('simcoach.theme')" in head, name
        assert "localStorage.getItem('simcoach.motion')" in head, name
        assert "document.documentElement.setAttribute('data-motion', mode)" in head, name
        assert head.index("simcoach.theme") < head.index("simcoach.motion"), \
            f"{name}: the motion script is not in the same head block as the colour mode"
        # the attribute is on the element before the stylesheet: nothing depends on the body script
        assert page.index("data-motion") < page.index("<style>"), name


def test_the_three_settings_are_the_whole_vocabulary() -> None:
    """`full`, `calm`, `off` — and a stored value that is none of them is `full`, never broken."""
    from core import serve

    assert serve.MOTION_MODES == ("full", "calm", "off")
    assert serve.MOTION_KEY == "simcoach.motion"
    assert serve._MOTION_ATTR == ' data-motion="full"'
    head = serve._MOTION_HEAD
    for mode in serve.MOTION_MODES:
        assert f"'{mode}'" in head, mode
    assert "mode = 'full'" in head, "the head script has no default"


# -------------------------------------------------------------------------- the driver's control
def test_the_control_is_one_icon_that_opens_to_the_three_choices(pages) -> None:
    """Slim: one icon for the current setting, and the three choices behind it — nothing else."""
    for name, page in pages.items():
        assert page.count('id="motionpanel"') == 1, name
        assert page.count('id="motionicon"') == 1, name
        start = page.index('id="motionpanel"')
        panel = page[start:page.index('id="motionchoices"') + 1200]
        assert panel.count('data-motion="') == 3, f"{name}: {panel[:400]}"
        for mode in ("full", "calm", "off"):
            assert f'data-motion="{mode}"' in panel, (name, mode)
        assert 'role="group"' in panel and 'aria-label="motion"' in panel
        assert 'aria-pressed=' in panel, "the choices do not say which one is on"
        # the icon itself carries no data-motion: it is the opener, not a fourth choice
        icon = panel[panel.index('id="motionicon"'):panel.index('id="motionchoices"')]
        assert "data-motion=" not in icon, icon


def test_the_control_floats_at_the_left_edge_vertically_centred_and_fixed(pages) -> None:
    """`position: fixed` (it does not scroll), `top: 50%` with a transform (it re-centres itself when
    the window is resized, with no resize listener anywhere), at the left edge and faint until used."""
    from core import serve

    page = pages["main"]
    at = page.index(".motionpanel {")
    rule = page[at:at + 400]
    assert "position: fixed" in rule, rule
    assert "left: .35rem" in rule and "top: 50%" in rule, rule
    assert "transform: translateY(-50%)" in rule, rule
    assert "opacity: .35" in rule, "the control is not faint until it is used"
    assert ".motionpanel:hover, .motionpanel:focus-within, .motionpanel.open { opacity: 1; }" in page
    assert "resize" not in serve._motion_js(), "the control needs a resize listener after all"
    assert "addEventListener('resize'" not in page


def test_the_page_keeps_room_for_the_control(pages) -> None:
    """It may never cover numbers, graph lines or the map: the body keeps a gutter at the left where
    the page's own margin is too narrow, and on a narrow window the column is the icon alone."""
    page = pages["main"]
    assert "@media (max-width: 70rem) { body { padding-left: 3.6rem; padding-right: .6rem; } }" in page
    assert "@media (max-width: 46rem)" in page
    assert "body { padding-left: 2.4rem; padding-right: .4rem; }" in page
    assert ".motionpanel .motionword { display: none; }" in page, \
        "the column does not drop its words on a narrow window"
    # the page's own layout is still the page's: one centred 62rem column
    assert "margin: 2.5rem auto; max-width: 62rem" in page
    # the choices are hidden until the control is used, so the closed control is one icon wide
    assert ".motionchoices { display: none;" in page
    assert ".motionpanel.open .motionchoices { display: flex; }" in page
    rule = page[page.index(".motionpanel {"):page.index(".motionpanel {") + 400]
    assert "position: relative" not in rule, "a control that scrolls with the page"


def test_the_icon_says_which_setting_the_page_is_in(pages) -> None:
    """The icon and the marked choice come from `html[data-motion=…]` in the stylesheet, so they are
    right on the first paint — there is no flash of the wrong setting."""
    page = pages["main"]
    for mode, glyph in (("full", ">>"), ("calm", ">"), ("off", "||")):
        assert f'html[data-motion="{mode}"] #motionicon .motionglyph::after {{ content: "{glyph}"; }}' \
            in page, mode
        assert f'html[data-motion="{mode}"] #motionicon .motionword::after {{ content: "{mode}"; }}' \
            in page, mode
    assert 'html[data-motion="calm"] .motionchoices [data-motion="calm"]' in page


def test_the_choice_is_remembered_and_applied_to_every_page(pages) -> None:
    """One key, one global, every page: the head script reads it, the control writes it."""
    from core import serve

    code = serve._motion_js()
    assert "localStorage.setItem(KEY" in code, "the choice is not remembered"
    assert "simcoach.motion" in code
    assert "window.simcoachMotion = api;" in code
    for name, page in pages.items():
        assert "window.simcoachMotion" in page, name
        assert "motionchange" in page, name


# ------------------------------------------------------------ executed: the global, in quickjs
#: A browser cut down to what the switch touches: storage, `matchMedia`, an element with attributes
#: and a class list, and a document that records the event it dispatches.
MOTION_STUB = r"""
var STORE = {};
var EVENTS = [];
var REDUCED = false;
var HANDLERS = {};
function El(tag) {
  this.tagName = tag; this.attrs = {}; this._on = {}; this.style = {}; this._text = '';
  this._classes = {}; this.children = [];
  var self = this;
  this.classList = {
    add: function (name) { self._classes[name] = true; },
    remove: function (name) { delete self._classes[name]; },
    contains: function (name) { return !!self._classes[name]; },
    toggle: function (name, force) {
      var on = force === undefined ? !self._classes[name] : !!force;
      if (on) { self._classes[name] = true; } else { delete self._classes[name]; }
      return on;
    }
  };
  this.setAttribute = function (key, value) { this.attrs[key] = String(value); };
  this.getAttribute = function (key) { return key in this.attrs ? this.attrs[key] : null; };
  this.addEventListener = function (type, fn) { (this._on[type] = this._on[type] || []).push(fn); };
  this.appendChild = function (node) { this.children.push(node); };
  this.textContent = '';
}
function fire(node, type, extra) {
  var event = {type: type, currentTarget: node, key: ''};
  for (var key in (extra || {})) { event[key] = extra[key]; }
  var list = node._on[type] || [];
  for (var i = 0; i < list.length; i += 1) { list[i](event); }
  return event;
}
var ICON = new El('button');
var CHOICES = [new El('button'), new El('button'), new El('button')];
CHOICES[0].setAttribute('data-motion', 'full');
CHOICES[1].setAttribute('data-motion', 'calm');
CHOICES[2].setAttribute('data-motion', 'off');
var PANEL = new El('div');
PANEL.querySelectorAll = function (selector) { return selector === '[data-motion]' ? CHOICES : []; };
var ROOT = new El('html');
var document = {
  readyState: 'complete',
  documentElement: ROOT,
  getElementById: function (id) {
    if (id === 'motionpanel') return PANEL;
    if (id === 'motionicon') return ICON;
    return null;
  },
  addEventListener: function (type, fn) { (HANDLERS[type] = HANDLERS[type] || []).push(fn); },
  dispatchEvent: function (event) { EVENTS.push(event); return true; },
  querySelectorAll: function () { return []; },
  body: new El('body')
};
function CustomEvent(type, options) { this.type = type; this.detail = (options || {}).detail; }
var localStorage = {
  getItem: function (key) { return key in STORE ? STORE[key] : null; },
  setItem: function (key, value) { STORE[key] = String(value); }
};
var window = {
  matchMedia: function (query) {
    return {matches: REDUCED, media: query, addEventListener: function () {}};
  }
};
window.localStorage = localStorage;
"""


def _motion(reduced: bool = False):
    """Load the shipped switch into the stub browser."""
    quickjs = pytest.importorskip("quickjs")
    from core import serve

    context = quickjs.Context()
    context.eval(MOTION_STUB)
    context.eval("REDUCED = %s;" % ("true" if reduced else "false"))
    context.eval(serve._motion_js())
    return context


def test_without_a_stored_choice_the_page_is_full() -> None:
    """The default is `full`: no storage, and a stored value that is not one of the three."""
    context = _motion()
    assert context.eval("window.simcoachMotion.mode()") == "full"
    assert context.eval("document.documentElement.getAttribute('data-motion')") == "full"
    assert context.eval("window.simcoachMotion.enabled('glint')") is True
    assert context.eval("window.simcoachMotion.enabled('replay')") is True
    context.eval("STORE['simcoach.motion'] = 'sometimes';")
    assert context.eval("window.simcoachMotion.mode()") == "full"


def test_calm_lets_only_the_four_that_teach_through() -> None:
    """Full = everything; calm = replay, gainmap, cursor, cardot and nothing else; off = nothing."""
    context = _motion()
    context.eval("window.simcoachMotion.set('calm');")
    assert context.eval("window.simcoachMotion.mode()") == "calm"
    assert context.eval("document.documentElement.getAttribute('data-motion')") == "calm"
    for teaching in ("replay", "gainmap", "cursor", "cardot"):
        assert context.eval("window.simcoachMotion.enabled('%s')" % teaching) is True, teaching
    for decorative in ("glint", "bars", "headline", "traces", "badge", "chart", "sectors",
                       "scatter", "anything"):
        assert context.eval("window.simcoachMotion.enabled('%s')" % decorative) is False, decorative
    context.eval("window.simcoachMotion.set('off');")
    assert context.eval("window.simcoachMotion.mode()") == "off"
    assert context.eval("window.simcoachMotion.enabled('replay')") is False
    assert context.eval("window.simcoachMotion.enabled('glint')") is False
    assert context.eval("STORE['simcoach.motion']") == "off", "the choice is not remembered"
    context.eval("window.simcoachMotion.set('full');")
    assert context.eval("window.simcoachMotion.enabled('glint')") is True


def test_reduced_motion_forbids_everything_but_the_four_even_in_full() -> None:
    """`prefers-reduced-motion: reduce` is folded into `enabled()`, not into the setting."""
    context = _motion(reduced=True)
    assert context.eval("window.simcoachMotion.mode()") == "full", \
        "the driver's own choice is still what the control shows"
    assert context.eval("window.simcoachMotion.reduced()") is True
    assert context.eval("window.simcoachMotion.effective()") == "calm"
    for teaching in ("replay", "gainmap", "cursor", "cardot"):
        assert context.eval("window.simcoachMotion.enabled('%s')" % teaching) is True, teaching
    for decorative in ("glint", "bars", "traces", "badge", "sectors"):
        assert context.eval("window.simcoachMotion.enabled('%s')" % decorative) is False, decorative
    context.eval("window.simcoachMotion.set('off');")
    assert context.eval("window.simcoachMotion.enabled('replay')") is False, \
        "off still means nothing at all, reduced motion or not"


def test_a_change_is_announced_to_everyone_who_asked() -> None:
    """`onChange(fn)` calls `fn(mode)`, the page gets a `motionchange` event, and the control paints."""
    context = _motion()
    context.eval("var SEEN = [];"
                 "window.simcoachMotion.onChange(function (mode) { SEEN.push(mode); });")
    context.eval("window.simcoachMotion.set('calm');")
    context.eval("window.simcoachMotion.set('off');")
    assert json.loads(str(context.eval("JSON.stringify(SEEN)"))) == ["calm", "off"]
    assert context.eval("EVENTS.length") == 2, "motionchange was not dispatched on the document"
    assert context.eval("EVENTS[0].type") == "motionchange"
    assert context.eval("EVENTS[1].detail") == "off"
    # the control follows: the icon's label names the setting and the right choice is marked
    assert context.eval("ICON.getAttribute('aria-label')") == "motion: off"
    assert context.eval("CHOICES[2].getAttribute('aria-pressed')") == "true"
    assert context.eval("CHOICES[2].classList.contains('on')") is True
    assert context.eval("CHOICES[1].classList.contains('on')") is False


def test_a_click_on_a_choice_sets_it_and_closes_the_column() -> None:
    """The driver's one interaction: click the icon, click a setting — it is remembered at once."""
    context = _motion()
    context.eval("fire(ICON, 'click');")
    assert context.eval("PANEL.classList.contains('open')") is True
    assert context.eval("ICON.getAttribute('aria-expanded')") == "true"
    context.eval("fire(CHOICES[1], 'click');")
    assert context.eval("window.simcoachMotion.mode()") == "calm"
    assert context.eval("STORE['simcoach.motion']") == "calm"
    assert context.eval("PANEL.classList.contains('open')") is False, "the column stayed open"
    assert context.eval("ICON.getAttribute('aria-expanded')") == "false"
    # Escape shuts it too
    context.eval("fire(ICON, 'click');")
    context.eval("var list = HANDLERS['keydown'] || [];"
                 " for (var i = 0; i < list.length; i += 1) { list[i]({key: 'Escape'}); }")
    assert context.eval("PANEL.classList.contains('open')") is False


def test_the_switch_starts_no_timer_of_its_own() -> None:
    """It is one read of the browser's storage and one attribute: nothing counts, nothing repeats."""
    from core import serve

    code = serve._motion_js()
    for timer in ("setInterval", "setTimeout", "requestAnimationFrame"):
        assert timer not in code, timer


def test_the_logo_animates_in_every_motion_mode_but_not_under_reduced_motion() -> None:
    """L15 (rig, 2026-12-01, driver's decision): the mark is always animated.

    The driver wanted the logo to keep moving whatever the switch says — it is the app's signature,
    not an animation that teaches — so `switchedOn()` is always true and only the *other* animations
    follow full / calm / off. The OS setting is untouched: `prefers-reduced-motion: reduce` still
    gives the mark one still frame and asks for no frame at all, in every mode.
    """
    quickjs = pytest.importorskip("quickjs")
    from core import serve
    from test_g18_logo import STUB as LOGO_STUB          # the browser the mark is drawn in

    code = serve._logo_js()
    assert "function switchedOn()" in code and "return true;" in code
    for mode in ("full", "calm", "off"):
        context = quickjs.Context()
        context.eval(LOGO_STUB)
        # a switch that denies everything (the `off` answer) is still not the mark's business
        context.eval("window.simcoachMotion = {enabled: function (name) { return %s; }};"
                     % ("true" if mode == "full" else "false"))
        context.eval(code)
        assert context.eval("FRAME_COUNT") == 1, f"{mode}: the mark is not drawn at all"
        assert context.eval("QUEUE.length") == 1, f"{mode}: the mark stopped asking for frames"
    # ...but the OS setting is still respected
    context = quickjs.Context()
    context.eval(LOGO_STUB)
    context.eval("REDUCED = true;")
    context.eval(code)
    assert context.eval("FRAME_COUNT") == 1, "reduced motion: the mark is not drawn at all"
    assert context.eval("QUEUE.length") == 0, "reduced motion must not ask for a frame"


# ---------------------------------------------------------------------- the ghost replay, on Lines
def test_the_replay_bar_carries_play_a_speed_progress_and_a_sentence(pages) -> None:
    """Item 1 of G21: two dots, Play/Pause, 1x/2x/4x, a progress track, and a clear end state."""
    page = pages["lines"]
    bar = page[page.index("id='replaybar'"):page.index("id='replaybar'") + 1600]
    assert "<span class='muted'>replay</span>" in bar
    for ident in ("id='replayplay'", "id='replayfill'", "id='replayclock'", "id='replaystate'"):
        assert ident in bar, ident
    for speed in ("1", "2", "4"):
        assert f"data-speed='{speed}'" in bar, speed
    payload = _payload(page, "REPLAY")
    assert payload["ready"] is True, payload.get("reason")
    assert payload["play_label"] == "Play" and payload["pause_label"] == "Pause"
    assert payload["paused_text"] and payload["playing_text"] and payload["off_text"]
    assert payload["start_text"].startswith("not started"), payload["start_text"]
    assert payload["end_text"].startswith("finished"), payload["end_text"]
    assert payload["total_s"] > 0


def test_the_replay_carries_one_dot_for_every_ticked_lap(client) -> None:
    """G23: as many clocks as there are ticked laps, on the points the map drew, the ★ on the best.

    The driver's request: "with three laps selected the driver expects three dots" — so the payload
    is one entry per ticked lap, not the reference and one other.
    """
    test_client, _serve, session = client
    page = test_client.get(f"/session/{session}?tab=lines&laps=1,2,3").text
    lines = _payload(page, "LINES")
    replay = _payload(page, "REPLAY")
    ticked = [lap["number"] for lap in lines["laps"]]
    assert len(ticked) == 3, ticked
    assert [lap["number"] for lap in replay["laps"]] == ticked, \
        "the replay does not carry one dot per ticked lap"
    # G25 put `best` in the payload: the lap the legend stars. Without it, the reference is it.
    assert replay["star"] == lines.get("best", lines["reference"]) == lines["reference"], \
        "the ★ is not on the lap the rest of the page stars"
    drawn = {lap["number"]: lap for lap in lines["laps"]}
    for lap in replay["laps"]:
        clock = lap["t_s"]
        assert clock, "a lap without a clock cannot be replayed"
        assert len(clock) == len(drawn[lap["number"]]["x_m"]), \
            "the clock and the drawn line are different lengths"
        assert all(later > earlier for earlier, later in zip(clock, clock[1:])), \
            "the clock does not run forwards"
        assert clock[-1] - clock[0] > 1.0
    assert replay["total_s"] == max(lap["t_s"][-1] for lap in replay["laps"])
    assert replay["skipped_text"] == "", "a lap of a drive with positions was called unreplayable"


def _three_lap_page(ticked: str) -> tuple[dict, dict]:
    """The Lines tab of the driver's Imola recording with `ticked` laps ticked: (LINES, REPLAY)."""
    require(IMOLA_NATIVE, "the 2026-11-30 Imola native recording")
    page = _drive_page(IMOLA_NATIVE, "lines", ticked)
    return _payload(page, "LINES"), _payload(page, "REPLAY")


def test_the_closing_sentence_gives_each_laps_gap_to_the_star() -> None:
    """G23: "lap 9 +0.482 s, lap 12 +1.104 s, ★ lap 17" — one gap per lap, the ★ last."""
    lines, replay = _three_lap_page("3,4,8")
    assert replay["ready"] is True, replay.get("reason")
    assert [lap["number"] for lap in replay["laps"]] == [3, 4, 8]
    assert replay["star"] == lines.get("best", lines["reference"]) == lines["reference"] == 3, \
        "the ★ is not the reference lap of the drive"
    at_line = {lap["number"]: lap["t_s"][-1] for lap in replay["laps"]}
    assert replay["end_text"].startswith("finished — ")
    assert replay["end_text"].endswith("; the laps' own clocks, pauses taken out")
    for number in (4, 8):
        gap = at_line[number] - at_line[3]
        assert f"lap {number} {gap:+.3f} s" in replay["end_text"], replay["end_text"]
    # the ★ is named by its own lap's name, and the name is the page's (`PB lap 3` where the drive
    # on screen holds the all-time best — G39 — and `lap 3` where another drive does)
    names = {lap["number"]: lap["name"] for lap in replay["laps"]}
    assert replay["end_text"].split(";")[0].rstrip().endswith(f"★ {names[3]}"), \
        f"the ★ lap is not the last item of the sentence: {replay['end_text']}"
    assert "together" not in replay["end_text"]
    assert replay["skipped_text"] == "", "a lap of this drive was called unreplayable"
    page = _drive_page(IMOLA_NATIVE, "lines", "3,4,8")
    for ident in ("id='replayplay'", "id='replaystate'", "id='replayclock'"):
        assert ident in page, ident


def _drop_columns(path: Path, names: tuple[str, ...]) -> None:
    """Rewrite one lap file without some channels — a lap whose samples are missing (G23, B7)."""
    import csv

    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    keep = [index for index, name in enumerate(rows[0]) if name not in names]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        for row in rows:
            writer.writerow([row[index] for index in keep])


def test_a_lap_that_cannot_be_replayed_is_left_out_with_a_sentence(tmp_path) -> None:
    """G23: a lap with no positions is left out in words, never drawn as a dot that never moves."""
    folder = write_session(tmp_path, SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=10),
                           laps=3, hz=30.0)
    _drop_columns(folder / "laps" / "lap_002.csv", ("x_m", "z_m"))
    page = _drive_page(folder, "lines", "1,2,3")
    replay = _payload(page, "REPLAY")
    assert replay["ready"] is True, replay.get("reason")
    assert [lap["number"] for lap in replay["laps"]] == [1, 3], \
        "the lap with no positions was put in the replay"
    sentence = "lap 2 has no positions, so it is left out of the replay"
    assert replay["skipped_text"] == sentence, replay["skipped_text"]
    assert sentence in page, "the page does not say why a dot is missing"
    assert "id='replayskip'" in page
    assert "replayplay' disabled" not in page, "Play was disabled for a lap it merely skips"


def test_the_panel_drives_one_dot_per_lap_and_says_which_it_left_out() -> None:
    """G23's own example, to the letter: two gaps to a ★, in the driver's order, and one left out."""
    from core import serve_tabs

    geometry = {"reference": 9, "laps": [
        {"number": 3, "x_m": [0.0, 1.0], "z_m": [0.0, 1.0]},
        {"number": 9, "x_m": [0.0, 1.0], "z_m": [0.0, 1.0]},
        {"number": 12, "x_m": [0.0, 1.0], "z_m": [0.0, 1.0]},
        {"number": 20, "x_m": [None, None], "z_m": [None, None]}]}
    clocks = {"reference": 9, "laps": [
        {"number": 3, "t_s": [0.0, 11.104]},
        {"number": 9, "t_s": [0.0, 10.622]},
        {"number": 12, "t_s": [0.0, 11.726]}]}          # lap 20 has no entry at all
    bar, payload = serve_tabs._replay_panel(geometry, clocks)
    assert payload["ready"] is True, payload["reason"]
    assert [lap["number"] for lap in payload["laps"]] == [3, 9, 12]
    assert payload["star"] == 9, "the ★ is not on the reference lap"
    assert payload["end_text"] == ("finished — lap 3 +0.482 s, lap 12 +1.104 s, ★ lap 9; "
                                   "the laps' own clocks, pauses taken out"), payload["end_text"]
    assert payload["skipped_text"] == "lap 20 has no positions, so it is left out of the replay"
    assert "id='replayskip'" in bar and "lap 20 has no positions" in bar
    assert "replayplay' disabled" not in bar, "Play was disabled for a lap it merely skips"
    assert payload["start_text"].startswith("not started")
    assert "★ lap 9" in payload["start_text"] and "lap 3" in payload["start_text"]


def test_the_star_lap_of_the_replay_is_the_reference_wherever_it_is_ticked() -> None:
    """G23: the ★ follows the reference lap's number, not its place in the list — and if the driver
    has not ticked the reference at all, the first drawn lap is the yardstick, as v0.3.11 did."""
    from core import serve_tabs

    geometry = {"reference": 17, "laps": [
        {"number": 9, "x_m": [0.0, 1.0], "z_m": [0.0, 1.0]},
        {"number": 12, "x_m": [0.0, 1.0], "z_m": [0.0, 1.0]},
        {"number": 17, "x_m": [0.0, 1.0], "z_m": [0.0, 1.0]}]}
    clocks = {"reference": 17, "laps": [
        {"number": 9, "t_s": [0.0, 9.482]},
        {"number": 12, "t_s": [0.0, 10.104]},
        {"number": 17, "t_s": [0.0, 9.0]}]}
    _bar, payload = serve_tabs._replay_panel(geometry, clocks)
    assert payload["star"] == 17
    assert payload["end_text"] == ("finished — lap 9 +0.482 s, lap 12 +1.104 s, ★ lap 17; "
                                   "the laps' own clocks, pauses taken out"), payload["end_text"]
    unticked = {"reference": 17, "laps": geometry["laps"][:1]}
    _bar, payload = serve_tabs._replay_panel(
        unticked, {"reference": 17, "laps": [{"number": 9, "t_s": [0.0, 9.482]},
                                            {"number": 21, "t_s": [0.0, 9.9]}]})
    assert payload["ready"] is False and "tick a second lap" in payload["reason"]


def test_the_star_of_the_replay_follows_the_lap_the_legend_stars() -> None:
    """G25 and G23 together: the ★ is the lap to chase, not merely the charts' baseline.

    `report["best_lap"]` is empty while a session has no valid timed lap, and the charts fall back to
    the reference. A replay still needs something to measure its gaps against, so it keeps the
    reference then — but when the best lap is given and is driven, the ★ goes there.
    """
    from core import serve_tabs

    geometry = {"reference": 9, "laps": [
        {"number": 9, "x_m": [0.0, 1.0], "z_m": [0.0, 1.0]},
        {"number": 12, "x_m": [0.0, 1.0], "z_m": [0.0, 1.0]}]}
    clocks = {"reference": 9, "laps": [{"number": 9, "t_s": [0.0, 10.0]},
                                      {"number": 12, "t_s": [0.0, 10.4]}]}
    _bar, payload = serve_tabs._replay_panel(geometry, clocks)
    assert payload["star"] == 9, "without a best lap the reference is the yardstick"
    _bar, payload = serve_tabs._replay_panel(geometry, clocks, 12)
    assert payload["star"] == 12, "the ★ did not follow the lap the legend stars"
    assert payload["end_text"] == ("finished — lap 9 -0.400 s, ★ lap 12; "
                                   "the laps' own clocks, pauses taken out"), payload["end_text"]
    # the best lap exists but the driver has not ticked it: the reference is the fallback, no error
    _bar, payload = serve_tabs._replay_panel(geometry, clocks, 21)
    assert payload["star"] == 9
    # a drive with no clock at all, and the best lap in the tick list: still a sentence, no dot
    _bar, payload = serve_tabs._replay_panel(geometry, {}, 12)
    assert payload["ready"] is False and payload["laps"] == []
    assert "has no lap clock" in payload["reason"]


def test_a_lap_with_no_clock_is_left_out_and_two_of_three_still_drive() -> None:
    """G23: the clock is per lap now, not for the pair — one missing clock costs one dot, not the bar."""
    from core import serve_tabs

    geometry = {"reference": 3, "laps": [
        {"number": 3, "x_m": [0.0, 1.0], "z_m": [0.0, 1.0]},
        {"number": 8, "x_m": [0.0, 1.0], "z_m": [0.0, 1.0]},
        {"number": 12, "x_m": [0.0, 1.0], "z_m": [0.0, 1.0]}]}
    _bar, payload = serve_tabs._replay_panel(
        geometry, {"reference": 3, "laps": [{"number": 3, "t_s": [0.0, 10.0]},
                                            {"number": 8, "t_s": None},
                                            {"number": 12, "t_s": [0.0, 10.5]}]})
    assert payload["ready"] is True, payload["reason"]
    assert [lap["number"] for lap in payload["laps"]] == [3, 12]
    assert "lap 8 has no lap clock" in payload["skipped_text"], payload["skipped_text"]
    assert payload["end_text"].startswith("finished — lap 12 +0.500 s, ★ lap 3")
    # two laps left out: both are named, and the sentence is plural
    _bar, payload = serve_tabs._replay_panel(
        geometry, {"reference": 3, "laps": [{"number": 3, "t_s": [0.0, 10.0]},
                                            {"number": 8, "t_s": None},
                                            {"number": 12, "t_s": [0.0, 1.0, 2.0]}]})
    assert payload["ready"] is False
    assert "lap 8 has no lap clock" in payload["skipped_text"], payload["skipped_text"]
    assert "lap 12 has a lap clock and a drawn line that disagree" in payload["skipped_text"]
    assert "they are left out of the replay" in payload["skipped_text"]
    assert "disagree" in payload["reason"] and "replayplay' disabled" in _bar


# ------------------------------------------------------------------- executed: one dot per lap
@pytest.mark.parametrize("ticked", ["3,4,8", "4,8,3"])
def test_three_ticked_laps_draw_three_dots_in_their_own_colours(ticked: str) -> None:
    """G23's acceptance, executed: a real folder with positions, three laps ticked, three dots.

    Read back from the script the page really ships, run in the stub browser: one dot per ticked lap
    (`data-lap`), each in its lap's colour out of the palette the legend and the map use, the ★ on
    the reference — wherever the reference sits in the list — and the three dots in three places once
    they drive, because each one runs on its own lap's clock.
    """
    lines, replay = _three_lap_page(ticked)
    numbers = [lap["number"] for lap in replay["laps"]]
    assert numbers == [int(part) for part in ticked.split(",")], numbers
    context = _replay(lines, replay)
    assert context.eval("QUEUE.length") == 0, "the replay started itself"
    assert context.eval("__byId['replayclock'].textContent") == "0.0 / %.1f s" % replay["total_s"]
    context.eval("fire(__byId['replayplay'], 'click');")
    started = json.loads(str(context.eval("lapDots()")))
    assert len(started) == 3, started
    assert [dot[0] for dot in started] == [str(number) for number in numbers]
    colours = {lap["number"]: lines["colours"][index % len(lines["colours"])]
               for index, lap in enumerate(lines["laps"])}
    assert [dot[1] for dot in started] == [colours[number] for number in numbers], \
        "a dot is not in its own lap's colour"
    assert len({dot[1] for dot in started}) == 3, f"two dots share a colour: {started}"
    starred = [dot for dot in started if dot[2].startswith("★ ")]
    assert [dot[0] for dot in starred] == ["3"], f"the ★ is not alone on the reference: {starred}"
    # G39: the dot is titled with its own lap's name — `lap 3`, or `PB lap 3` where this drive holds
    # the all-time best (it does in the development checkout: Imola native's lap 3 is the PB)
    names = {lap["number"]: lap["name"] for lap in replay["laps"]}
    assert starred[0][2] == f"★ {names[3]}", starred[0][2]
    context.eval("pump(250, 120)")                      # 30 s into the laps
    moving = json.loads(str(context.eval("lapDots()")))
    assert len(moving) == 3
    assert len({(dot[3], dot[4]) for dot in moving}) == 3, \
        f"the dots are not on their own clocks: {moving}"
    context.eval("pump(250, 600)")                      # past the longest lap
    assert context.eval("QUEUE.length") == 0, "the replay keeps asking for frames after the end"
    assert context.eval("__byId['replaystate'].textContent") == replay["end_text"]
    assert context.eval("__byId['replayfill'].style.width") == "100.00%"
    at_the_line = json.loads(str(context.eval("lapDots()")))
    assert [dot[0] for dot in at_the_line] == [str(number) for number in numbers], \
        "the dots are not all still there at the line"


def test_the_replay_payload_is_built_from_the_drive_and_not_invented() -> None:
    """`analysis.charts.replay_times` puts the time on the very points `lines()` drew."""
    from analysis import charts

    require(IMOLA_NATIVE, "the 2026-11-30 Imola native recording")
    geometry = charts.lines(IMOLA_NATIVE, [3, 8])
    clocks = charts.replay_times(IMOLA_NATIVE, [3, 8])
    assert clocks["reference"] is not None
    by_number = {entry["number"]: entry for entry in geometry["laps"]}
    for entry in clocks["laps"]:
        own = by_number[entry["number"]]
        assert entry["t_s"] is not None
        assert len(entry["t_s"]) == len(own["x_m"]) == len(own["distance_m"])
        assert entry["t_s"][-1] > 60.0, "a lap of the Imola drive is not a minute long"
        assert entry["t_s"][0] >= 0.0
        assert entry["t_s"][-1] - entry["t_s"][0] > 60.0


def test_the_replay_drives_at_real_speed_on_a_drive_with_positions() -> None:
    """Two dots at a real Imola's own pace, and the end state names the gap at the line."""
    require(IMOLA_NATIVE, "the 2026-11-30 Imola native recording")
    replay = _payload(_drive_page(IMOLA_NATIVE), "REPLAY")
    assert replay["ready"] is True, replay.get("reason")
    first, other = replay["laps"]
    gap = other["t_s"][-1] - first["t_s"][-1]
    assert replay["end_text"].startswith("finished")
    if abs(gap) < 0.001:
        assert "together" in replay["end_text"]
    else:
        behind = other if gap > 0 else first
        assert f"lap {behind['number']}" in replay["end_text"]
        assert f"{abs(gap):.3f} s" in replay["end_text"], replay["end_text"]
    assert "pauses taken out" in replay["end_text"], \
        "the replay's own clock must not read as the recorded lap time"


def test_a_drive_without_positions_says_why_there_is_nothing_to_replay() -> None:
    """SimHub records no x/z for AMS2 (B7): a sentence, and no bar to press."""
    require(IMOLA_SIMHUB, "the 2026-11-30 Imola SimHub recording")
    page = _drive_page(IMOLA_SIMHUB)
    assert "No x/z positions" in page
    assert "nothing to replay" in page, "the page does not say why there is no replay"
    assert "id='replaybar'" not in page, "a replay bar with nothing to replay"
    assert "id='replayplay'" not in page


def test_the_replay_panel_says_why_it_cannot_run() -> None:
    """Three states, three sentences: one lap, no clock, or the line and the clock disagreeing.

    G23 made the clock a per-lap thing (one dot per ticked lap) but the bar still has to say why it
    cannot run at all when fewer than two laps can be driven — and it is still disabled then.
    """
    from core import serve_tabs

    two = {"reference": 3, "laps": [{"number": 3, "x_m": [0.0, 1.0], "z_m": [0.0, 1.0]},
                                    {"number": 8, "x_m": [0.0, 1.0], "z_m": [0.0, 1.0]}]}
    bar, payload = serve_tabs._replay_panel(
        {"reference": 3, "laps": [{"number": 3, "x_m": [0.0, 1.0], "z_m": [0.0, 1.0]}]}, None)
    assert payload["ready"] is False
    assert "tick a second lap" in payload["reason"], payload["reason"]
    assert "replayplay' disabled" in bar
    bar, payload = serve_tabs._replay_panel(
        two, {"reference": 3, "laps": [{"number": 3, "t_s": None}, {"number": 8, "t_s": None}]})
    assert payload["ready"] is False
    assert "no lap clock" in payload["reason"], payload["reason"]
    assert "replayplay' disabled" in bar
    bar, payload = serve_tabs._replay_panel(
        two, {"reference": 3, "laps": [{"number": 3, "t_s": [0.0, 1.0]},
                                       {"number": 8, "t_s": [0.0, 1.0, 2.0, 3.0]}]})
    assert payload["ready"] is False
    assert "disagree" in payload["reason"], payload["reason"]
    # and with two clocks of the right length it is ready, with Play live
    bar, payload = serve_tabs._replay_panel(
        two, {"reference": 3, "laps": [{"number": 3, "t_s": [0.0, 4.0]},
                                       {"number": 8, "t_s": [0.0, 4.5]}]})
    assert payload["ready"] is True
    assert "replayplay' disabled" not in bar
    assert "lap 8 +0.500 s, ★ lap 3" in payload["end_text"], payload["end_text"]


# ------------------------------------------------------------------- executed: the replay itself
#: A DOM small enough for the Lines tab's scripts, plus the frame queue the replay runs on. The
#: elements record what they were asked to draw; nothing is rendered.
REPLAY_STUB = r"""
var __byId = {};
function __el(tag) {
  return {
    tagName: tag, attrs: {}, children: [], _text: '', _html: '', style: {}, hidden: false,
    dataset: {}, _on: {},
    classList: {add: function () {}, remove: function () {}, contains: function () { return false; },
                toggle: function (name, force) { return force === undefined ? true : !!force; }},
    setAttribute: function (k, v) { this.attrs[k] = String(v); },
    getAttribute: function (k) { return k in this.attrs ? this.attrs[k] : null; },
    appendChild: function (node) { this.children.push(node); node.parentNode = this; return node; },
    remove: function () {},
    addEventListener: function (type, fn) {
      this._on = this._on || {};
      this._on[type] = (this._on[type] || []).concat([fn]);
    },
    getBoundingClientRect: function () { return {left: 0, top: 0, width: 980, height: 520}; },
    querySelectorAll: function () { return []; },
    querySelector: function () { return null; },   // G21 item 3: the cursor dot looks for itself
    set innerHTML(v) { this.children = []; this._html = v; },
    get innerHTML() { return this._html; },
    set textContent(v) { this._text = String(v); },
    get textContent() { return this._text; }
  };
}
var NOW = 0;
var QUEUE = [];              // the frames the page has asked for
var HANDLERS = {};           // document listeners
var EVENTS = [];             // what was dispatched on the document
var STORE = {};              // localStorage
var SPEEDS = [];
var BAR = __el('div');
BAR.querySelectorAll = function (sel) { return sel === '[data-speed]' ? SPEEDS : []; };
__byId['replaybar'] = BAR;
var __speed = 1;
while (__speed <= 4) {
  var __node = __el('button');
  __node.attrs['data-speed'] = String(__speed);
  SPEEDS.push(__node);
  __speed = __speed * 2;
}
var document = {
  readyState: 'complete',
  hidden: false,
  documentElement: __el('html'),
  getElementById: function (id) { if (!__byId[id]) { __byId[id] = __el('div'); } return __byId[id]; },
  createElement: function (tag) { return __el(tag); },
  createElementNS: function (ns, tag) { var node = __el(tag); node.ns = ns; return node; },
  querySelectorAll: function () { return []; },
  addEventListener: function (type, fn) { (HANDLERS[type] = HANDLERS[type] || []).push(fn); },
  dispatchEvent: function (event) { EVENTS.push(event); return true; },
  body: __el('body')
};
var window = globalThis;
window.document = document;
window.addEventListener = function () {};
window.requestAnimationFrame = function (callback) { QUEUE.push(callback); return QUEUE.length; };
var localStorage = {
  getItem: function (key) { return key in STORE ? STORE[key] : null; },
  setItem: function (key, value) { STORE[key] = String(value); }
};
window.localStorage = localStorage;
window.matchMedia = function (query) {
  return {matches: false, media: query, addEventListener: function () {}};
};
function CustomEvent(type, options) { this.type = type; this.detail = (options || {}).detail; }
function getComputedStyle() { return {getPropertyValue: function () { return ''; }}; }
function fire(node, type, extra) {
  var event = {type: type, currentTarget: node, key: ''};
  for (var key in (extra || {})) { event[key] = extra[key]; }
  var list = (node._on || {})[type] || [];
  for (var i = 0; i < list.length; i += 1) { list[i](event); }
}
function dots() {
  var circles = __byId['lineview'].children.filter(function (node) { return node.tagName === 'circle'; });
  return circles.slice(-2).map(function (node) {
    return [node.attrs.cx, node.attrs.cy, node.attrs.opacity];
  });
}
function lapDots() {
  // G23: every dot the ghost replay put in the map, one entry per lap, read back by its own number.
  // The stub keeps the node it is handed on every frame, so the last copy of a lap is the live one.
  var seen = {}, order = [], nodes = __byId['lineview'].children;
  for (var i = 0; i < nodes.length; i += 1) {
    var node = nodes[i];
    if (node.tagName !== 'circle' || node.attrs['data-lap'] === undefined) continue;
    var lap = node.attrs['data-lap'];
    if (!(lap in seen)) order.push(lap);
    seen[lap] = [lap, node.attrs.fill, (node.children[0] && node.children[0]._text) || '',
                 node.attrs.cx, node.attrs.cy, node.attrs.opacity];
  }
  var out = [];
  for (var j = 0; j < order.length; j += 1) out.push(seen[order[j]]);
  return JSON.stringify(out);
}
function pump(step, count) {
  var last = null;
  for (var i = 0; i < count; i += 1) {
    if (!QUEUE.length) break;
    var callback = QUEUE.shift();
    NOW += step;
    callback(NOW);
    last = dots();
  }
  return JSON.stringify(last);
}
"""

#: A square lap: two cars on the same line, ten seconds against 9.6.
REPLAY_LINES = {
    "laps": [
        {"number": 3, "x_m": [0, 100, 100, 0, 0], "z_m": [0, 0, 100, 100, 0],
         "distance_m": [0, 25, 50, 75, 100], "offset_m": [0, 0, 0, 0, 0], "marks": []},
        {"number": 8, "x_m": [0, 100, 100, 0, 0], "z_m": [0, 0, 100, 100, 0],
         "distance_m": [0, 25, 50, 75, 100], "offset_m": [0, 0, 0, 0, 0], "marks": []},
    ],
    "view": [0, 0, 100, 100], "colours": ["#1d4ed8", "#b91c1c"], "focus": None, "reference": 3,
}
REPLAY_PAYLOAD = {
    "ready": True, "total_s": 10.0, "star": 3, "skipped_text": "",
    "laps": [{"number": 3, "t_s": [0, 2.5, 5, 7.5, 10]},
             {"number": 8, "t_s": [0, 2.4, 4.9, 7.4, 9.6]}],
    "play_label": "Play", "pause_label": "Pause",
    "start_text": "not started", "playing_text": "driving", "paused_text": "paused",
    "off_text": "motion is off", "end_text": "finished — lap 8 reached the line 0.400 s later",
    "reason": "",
}


def _replay(lines: dict | None = None, payload: dict | None = None):
    """Load the switch, the map, the replay and its payload into the stub browser, in page order.

    With no arguments it is the two-lap stub drive above; a caller can hand it the payload of a real
    session page instead, which is how G23's three dots are read back from a recording.
    """
    quickjs = pytest.importorskip("quickjs")
    from core import serve, serve_tabs

    context = quickjs.Context()
    context.eval(REPLAY_STUB)
    context.eval(serve._motion_js())                       # the page's own order: switch, then tabs
    context.eval("const LINES = %s;" % json.dumps(lines or REPLAY_LINES))
    context.eval("const REPLAY = %s;" % json.dumps(payload or REPLAY_PAYLOAD))
    context.eval(serve_tabs._interaction_js())               # ZoomPan
    context.eval(serve_tabs._lines_script())
    context.eval(serve_tabs._replay_script())
    return context


def test_the_replay_asks_for_no_frame_until_play_is_pressed() -> None:
    """Nothing moves by itself: on load there is no timer, no frame and the start sentence.

    `off`, `calm` and `full` all wait for the same thing — the driver's press. That is the whole
    cost of the feature to the recorder: zero until it is asked for.
    """
    from core import serve_tabs

    code = serve_tabs._replay_script()
    for timer in ("setInterval", "setTimeout"):
        assert timer not in code, f"the replay uses {timer}"
    context = _replay()
    assert context.eval("QUEUE.length") == 0, "the page asked for a frame before Play was pressed"
    assert context.eval("__byId['replaystate'].textContent") == "not started"
    assert context.eval("__byId['replayplay'].textContent") == "Play"
    assert context.eval("__byId['replayfill'].style.width") == "0.00%"


def test_play_drives_the_two_dots_at_real_speed() -> None:
    """Five seconds in, the reference is half way round its own lap and the slower lap is behind."""
    context = _replay()
    context.eval("fire(__byId['replayplay'], 'click');")
    assert context.eval("QUEUE.length") == 1, "Play did not ask for a frame"
    assert context.eval("__byId['replayplay'].textContent") == "Pause"
    assert context.eval("__byId['replaystate'].textContent") == "driving"
    started = json.loads(str(context.eval("JSON.stringify(dots())")))
    assert started[0][0] == started[1][0], "both dots start on the same line"
    frames = json.loads(str(context.eval("pump(250, 21)")))     # 20 x 0.25 s = 5 s
    half = json.loads(str(context.eval("JSON.stringify(window.linesProject(100, 100))")))
    assert abs(float(frames[0][0]) - half[0]) < 0.2, \
        f"the reference is not at 100 m: {frames[0]} vs {half}"
    assert abs(float(frames[0][1]) - half[1]) < 0.2, frames[0]
    assert frames[1][0] != frames[0][0], \
        "the slower lap's dot is in the same place: the two dots are not on their own clocks"
    assert context.eval("__byId['replayclock'].textContent") == "5.0 / 10.0 s"
    assert context.eval("__byId['replayfill'].style.width") == "50.00%"


def test_the_end_state_and_play_again_from_the_line() -> None:
    """At the end the dots stop at the line, the sentence says so, and Play starts again at 0."""
    context = _replay()
    context.eval("fire(__byId['replayplay'], 'click');")
    context.eval("pump(250, 60)")                              # 14.75 s of a 10 s replay
    assert context.eval("QUEUE.length") == 0, "the replay keeps asking for frames after the end"
    assert context.eval("__byId['replaystate'].textContent") == REPLAY_PAYLOAD["end_text"]
    assert context.eval("__byId['replayfill'].style.width") == "100.00%"
    assert context.eval("__byId['replayplay'].textContent") == "Play"
    context.eval("fire(__byId['replayplay'], 'click');")       # again
    assert context.eval("__byId['replayclock'].textContent") == "0.0 / 10.0 s", \
        "Play at the end did not start from the start line"


def test_two_and_four_times_are_twice_and_four_times_as_quick() -> None:
    """1x/2x/4x are the driver's clock, not the car's: the same wall time is four times the progress."""
    for button, frames in ((0, 21), (1, 11), (2, 6)):
        context = _replay()
        context.eval("fire(__byId['replayplay'], 'click');")
        context.eval("fire(SPEEDS[%d], 'click');" % button)
        context.eval("pump(250, %d)" % frames)
        assert context.eval("__byId['replayclock'].textContent") == "5.0 / 10.0 s", button


def test_a_hidden_page_asks_for_nothing_and_carries_on_when_it_is_back() -> None:
    """The recorder's rule: no frame is requested while the page is hidden, and showing it again
    carries the replay on from where it stopped."""
    context = _replay()
    context.eval("fire(__byId['replayplay'], 'click');")
    context.eval("pump(250, 4)")
    at = context.eval("__byId['replayclock'].textContent")
    context.eval("document.hidden = true;")
    context.eval("pump(250, 5)")
    assert context.eval("QUEUE.length") == 0, "a hidden page is still asking for frames"
    assert context.eval("__byId['replayclock'].textContent") == at, "a hidden page moved the dots"
    context.eval("document.hidden = false;")
    context.eval("var list = HANDLERS['visibilitychange'] || [];"
                 " for (var i = 0; i < list.length; i += 1) { list[i](); }")
    assert context.eval("QUEUE.length") == 1, "the replay does not start again when the page is back"
    context.eval("pump(250, 4)")
    assert context.eval("__byId['replayclock'].textContent") != at


def test_motion_off_stops_a_replay_that_is_running_but_play_still_drives_it() -> None:
    """The driver's exception: `off` moves nothing by itself, and Play is not "by itself"."""
    context = _replay()
    context.eval("fire(__byId['replayplay'], 'click');")
    context.eval("pump(250, 2)")
    context.eval("window.simcoachMotion.set('off');")
    assert context.eval("__byId['replayplay'].textContent") == "Play", \
        "switching motion off did not stop the running replay"
    assert context.eval("__byId['replaystate'].textContent") == REPLAY_PAYLOAD["off_text"]
    at = context.eval("__byId['replayclock'].textContent")
    context.eval("pump(250, 5)")
    assert context.eval("QUEUE.length") == 0, "a stopped replay is still asking for frames"
    assert context.eval("__byId['replayclock'].textContent") == at, "a stopped replay moved"
    context.eval("fire(__byId['replayplay'], 'click');")     # the driver asks anyway
    assert context.eval("QUEUE.length") == 1, "Play does not drive the dots when motion is off"


def test_the_replay_dots_follow_the_camera_when_the_map_is_redrawn() -> None:
    """A zoom, a pan or a colour change clears the map: the dots are put back on top of it."""
    context = _replay()
    context.eval("fire(__byId['replayplay'], 'click');")
    context.eval("pump(250, 4)")
    before = json.loads(str(context.eval("JSON.stringify(dots())")))
    assert before and before[0][2] == "0.95"
    context.eval("zoomAt(2, 0.5, 0.5);")
    after = json.loads(str(context.eval("JSON.stringify(dots())")))
    assert len(after) == 2, "the dots were not drawn again after the map was redrawn"
    assert after[0][0] != before[0][0] or after[0][1] != before[0][1], \
        "the dots did not move with the camera"


def test_the_replay_dots_are_on_the_map_and_not_a_second_drawing(pages) -> None:
    """They are two circles in the map the driver already zooms — one picture, one camera."""
    page = pages["lines"]
    code = page[page.index("const REPLAY"):]
    assert "getElementById('lineview')" in code, "the replay does not draw in the map"
    assert "createElementNS" in code
    assert "window.linesProject" in code, "the replay repeats the camera arithmetic"
    assert "window.replayRedraw" in code
    assert "window.replayRedraw();" in page, "the map never calls the replay back"


# ------------------------------------------------------------------------- the release's two promises
def test_the_page_poll_is_not_made_more_frequent() -> None:
    """The recorder's cost: the page's own two-second poll is exactly as it was, and no new timer."""
    from core import serve

    script = serve._script("", 0, main=True)
    assert "setInterval(poll, 2000);" in script
    assert script.count("setInterval") == 1, "a second interval was added to every page"


def test_the_new_scripts_pass_the_syntax_gate(pages) -> None:
    """The switch and the replay go through `installer/script_check.py` like every other block."""
    for name, page in pages.items():
        problems = scripts.check_page(page, name)
        assert not problems, scripts.report(problems)


def test_the_control_is_the_only_change_to_the_report_and_session_pages(client, monkeypatch) -> None:
    """The two pages the driver reads every lap are otherwise byte for byte what v0.3.10 shipped.

    The switch, its stylesheet, its panel, its script and the attribute on `<html>` are the five
    things this release adds to the frame, and the sixth is inside the mark's own script (the logo is an
    animation too, so `calm` and `off` hold it still). Take those six out of the new page — the mark's
    block back to the one legacy line — and what is left is the page exactly as it was: nothing else
    moved, so no number, link or table can have changed with them.
    """
    test_client, serve, session = client
    attribute = '<html lang="en"' + serve._MOTION_ATTR + '>'
    head, css = serve._MOTION_HEAD, serve._MOTION_CSS
    panel, code = serve._motion_control(), serve._MOTION_SCRIPT
    # G21 adds three blocks to the same frame: the waiting note and the two scripts
    # (the asking side and the note's own). They are stripped the same way, so the invariant
    # "nothing else on these two pages moved" still holds after the merge.
    wait_note, ask_code, wait_code = serve._wait_html(), serve._ASK_SCRIPT, serve._WAIT_SCRIPT
    logo = serve._LOGO_MOTION
    assert attribute == '<html lang="en" data-motion="full">'
    assert head and css and panel and code and logo
    for tab in ("report", "session"):
        page = test_client.get(f"/session/{session}?tab={tab}").text
        for piece in (attribute, head, css, panel, code, logo):
            assert page.count(piece) == 1, (tab, piece[:40])
        for piece in (wait_note, ask_code, wait_code):
            assert page.count(piece) == 1, (tab, piece[:40])
        with monkeypatch.context() as patch:
            patch.setattr(serve, "_MOTION_ATTR", "")
            patch.setattr(serve, "_MOTION_HEAD", "")
            patch.setattr(serve, "_MOTION_CSS", "")
            patch.setattr(serve, "_motion_control", lambda: "")
            patch.setattr(serve, "_MOTION_SCRIPT", "")
            patch.setattr(serve, "_LOGO_MOTION", serve._LOGO_LEGACY_CALM)   # the mark as v0.3.10 had it
            patch.setattr(serve, "_wait_html", lambda: "")
            patch.setattr(serve, "_ASK_SCRIPT", "")
            patch.setattr(serve, "_WAIT_SCRIPT", "")
            before = test_client.get(f"/session/{session}?tab={tab}").text
        stripped = page.replace(attribute, '<html lang="en">', 1)
        for piece in (head, css, panel, code, wait_note, ask_code, wait_code):
            stripped = stripped.replace(piece, "", 1)
        stripped = stripped.replace(logo, serve._LOGO_LEGACY_CALM, 1)
        assert stripped == before, f"{tab}: something besides the motion switch moved"
        assert "data-motion" not in before
        assert before.startswith('<!doctype html>\n<html lang="en"><head>'), tab
        assert page.count("<script>") - before.count("<script>") == 3, \
            f"{tab}: the release adds three script blocks to the frame (switch, asking side, note)"
