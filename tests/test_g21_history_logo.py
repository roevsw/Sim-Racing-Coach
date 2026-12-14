"""G21 items 8, 12 and 14 — the History new-best badge, and the mark that reacts.

The driver's request (FIX-LIST G21, 2026-12-01): the badge on History that says a drive set a new best
**glows** when it arrives; the mark before the title **reacts** — it is the wheel while a drive is
being recorded, and it throws its dots out once when a page announces a new best; and on a light/dark
switch its dots **scatter and reassemble**.

What the contract asks of every animation of the release, and what is pinned here:

* the mark is exempt (L15): it animates in `full`, `calm` and `off`, and only
  `prefers-reduced-motion: reduce` stills it — so the two reactions ask the **OS** setting and never
  `window.simcoachMotionOn`. The badge's glow is not exempt: it asks
  `simcoachMotionOn('newbest', false)`, so `calm` does not run it and `off` does not either;
* an animation is an **entrance**, never the drawing: the badge is server-rendered markup and is on
  the page with motion off, and the last frame of the burst and of the scatter is the frame the cycle
  would have drawn anyway — dot for dot, asserted as exact equality of the numbers;
* short, once per page load, never a loop, no new timer: no `setInterval`, no `setTimeout`, so the
  mark's single `requestAnimationFrame` chain is the one it already had;
* the Report and Session pages are pinned byte for byte, and the whole of the mark's work for this
  release lives inside `serve._LOGO_MOTION` — the one block those pages' own test already takes back out
  to the legacy `calm()` line. That is pinned here too, from the other side.

The executed half runs in `quickjs` with a stub browser, like `tests/test_g18_logo.py`: on the rig
`quickjs` is not installed, so that half skips there and everything else still runs. Nothing here
judges the look — the driver does.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest

from ingest.synthetic import SyntheticTrack, write_session
from installer import script_check as scripts

TABS = ("report", "graphs", "lines", "session")
TAU = 2 * math.pi

#: The browser the mark is drawn in: `tests/test_g18_logo.py`'s stub, extended with what this release
#: asks of a page — a `querySelector` (the badges the mark reacts to), an event bus for the colour
#: switch, and the wheel's second canvas (`#logogrow`, G24) so "one wheel, not two" can be measured.
STUB = r"""
var REDUCED = false;
var FRAMES = [];            // [x, y, radius, alpha, colour] of every dot of the last frame drawn
var FRAME_COUNT = 0;        // how many frames were drawn at all
var QUEUE = [];             // the frames the page has asked for
var NOW = 0;
var BIG = [];               // the dots of the growth layer (G24): [x, y, radius, alpha]
var CTX = {
  globalAlpha: 1, fillStyle: '', path: null,
  setTransform: function () {},
  clearRect: function () { FRAME_COUNT += 1; },
  beginPath: function () { this.path = null; },
  arc: function (x, y, r) { this.path = [x, y, r]; },
  fill: function () {
    if (this.path) FRAMES.push([this.path[0], this.path[1], this.path[2], this.globalAlpha,
                                this.fillStyle]);
  }
};
var ZOOMS = [];             // every zoom the growth layer asked for: its ten-times shot is in here
var GROW = {
  globalAlpha: 1, fillStyle: '', path: null,
  setTransform: function (a) { if (a) ZOOMS.push(a); },
  clearRect: function () {},
  beginPath: function () { this.path = null; },
  arc: function (x, y, r) { this.path = [x, y, r]; },
  fill: function () {
    if (this.path) BIG.push([this.path[0], this.path[1], this.path[2], this.globalAlpha]);
  }
};
var MARK = {
  width: 44, height: 44, clientWidth: 21.6,
  getContext: function () { return CTX; },
  getBoundingClientRect: function () { return {left: 0, top: 0, right: 21.6, bottom: 21.6}; }
};
var LAYER = {
  width: 216, height: 216, style: {},
  getContext: function () { return GROW; }
};
var LABELS = {};             // selector -> is such an element on the page
var LISTENERS = {};          // event name -> the listeners the page registered
var document = {
  readyState: 'complete',
  getElementById: function (id) {
    if (id === 'logomark') return MARK;
    if (id === 'logogrow') return LAYER;
    return null;
  },
  querySelector: function (selector) { return LABELS[selector] ? {} : null; },
  addEventListener: function (name, fn) {
    if (!LISTENERS[name]) LISTENERS[name] = [];
    LISTENERS[name].push(fn);
  },
  dispatchEvent: function (event) {
    var list = LISTENERS[event.type] || [];
    for (var i = 0; i < list.length; i += 1) list[i](event);
    return true;
  }
};
var window = {
  devicePixelRatio: 2,
  matchMedia: function (query) {
    return {matches: REDUCED, media: query, addEventListener: function () {}};
  },
  getComputedStyle: function () { return {color: 'rgb(29, 29, 29)'}; },
  requestAnimationFrame: function (callback) { QUEUE.push(callback); return QUEUE.length; }
};
function pump(step, count) {
  var drawn = [];
  for (var i = 0; i < count; i += 1) {
    if (!QUEUE.length) break;
    var callback = QUEUE.shift();
    NOW += step;
    FRAMES = [];
    callback(NOW);
    if (FRAMES.length) drawn.push(FRAMES);
  }
  return JSON.stringify(drawn);
}
function theme() {
  // what the theme buttons on every page dispatch when the driver picks a colour mode
  FRAMES = [];
  document.dispatchEvent({type: 'themechange', detail: 'dark'});
  return JSON.stringify(FRAMES);
}
"""

#: The page History's badge script runs in: two badges, an ask this test sets, and the page-wide
#: `window.simcoachMotionOn` it is supposed to call.
BADGE_STUB = r"""
var ASKED = [];
var ANSWER = true;
var BADGES = [makeBadge(), makeBadge()];
function makeBadge() {
  var node = {glow: false};
  node.classList = {toggle: function (name, on) { if (name === 'glow') node.glow = !!on; }};
  return node;
}
var document = {
  readyState: 'complete',
  listeners: {},
  querySelectorAll: function (selector) {
    return selector === '[data-newbest]' ? BADGES : [];
  },
  addEventListener: function (name, fn) {
    if (!this.listeners[name]) this.listeners[name] = [];
    this.listeners[name].push(fn);
  }
};
var window = {
  simcoachMotionOn: function (name, teaches) { ASKED.push([name, teaches]); return ANSWER; }
};
"""


@pytest.fixture(scope="module")
def drives(tmp_path_factory) -> dict[str, Path]:
    """Two synthetic drives on one track, in one car: the second is the quicker of the two.

    Pace is the corner radius and nothing else, so the two are the same car on the same track and
    layout in the same conditions — comparable, in the contract's own words — and which of them is
    quicker is a fact of the fixtures, taken from the summaries rather than written down here.
    """
    base = tmp_path_factory.mktemp("g21-logo")
    slow = write_session(base, SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=10,
                                              corner_radius_m=20.0), laps=3, hz=30.0)
    quick = write_session(base, SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=10,
                                               corner_radius_m=60.0), laps=3, hz=30.0)
    return {"base": base, "slow": slow, "quick": quick}


@pytest.fixture(scope="module")
def pages(drives) -> dict[str, str]:
    """Every page the app serves over those two drives, as the browser receives it."""
    from fastapi.testclient import TestClient

    from core import serve

    previous_sessions, previous_service = serve.SESSIONS_DIR, serve._service
    serve.SESSIONS_DIR, serve._service = drives["base"], None
    serve._REPORT_CACHE.clear()
    try:
        client = TestClient(serve.app)
        rendered = {"main": client.get("/").text, "history": client.get("/history").text}
        for tab in TABS:
            rendered[tab] = client.get(f"/session/{drives['quick'].name}?tab={tab}").text
    finally:
        serve.SESSIONS_DIR, serve._service = previous_sessions, previous_service
        serve._REPORT_CACHE.clear()
    return rendered


@pytest.fixture(scope="module")
def summaries(drives) -> dict[str, dict]:
    """The two drives as the app summarises them (`History`'s own authority)."""
    from core import serve
    from core.session import summary

    previous = serve.SESSIONS_DIR
    serve.SESSIONS_DIR = drives["base"]
    try:
        return {name: summary(folder) for name, folder in drives.items() if name != "base"}
    finally:
        serve.SESSIONS_DIR = previous


def _section(page: str, session: str) -> str:
    """One session's block of the History page."""
    start = page.index(f'<section class="session" data-session="{session}">')
    return page[start:page.index("</section>", start)]


def _code(text: str) -> str:
    """A script block with its `//` comments taken out: the part a browser would actually run."""
    return "\n".join(line.split("//")[0] for line in text.splitlines())


def _entry(session_id: str, times: dict[str, float | None], *, track: str = "Test Ring",
           layout: str = "GP", car: str = "F-HIT G1") -> dict:
    """One summary, cut down to what `new_best_ids` reads."""
    return {"session_id": session_id, "track": track, "layout": layout, "car": car,
            "best_by_condition": dict(times)}


# --------------------------------------------------------- item 8: what a "new best" may compare
def test_a_new_best_is_only_ever_a_comparable_drive() -> None:
    """Car, track, layout and conditions — the contract's key — and it has to beat what came before.

    `best_by_condition` is keyed `label/temp_band` and is the one place the app states a lap as a best
    for a set of conditions, so it is the only thing this reads: a dry lap never takes a wet one's
    record, a GT3 never takes a formula car's, and the same lap time twice is not a new best.
    """
    from core import serve

    first = _entry("2026-01-01_1000_a", {"dry/cool": 100.0})
    quicker = _entry("2026-01-01_1100_a", {"dry/cool": 99.0})
    slower = _entry("2026-01-01_1200_a", {"dry/cool": 100.5})
    faster = _entry("2026-01-01_1300_a", {"dry/cool": 98.0})
    assert serve.new_best_ids([first]) == {}, "the first drive on a track has nothing to beat"
    assert serve.new_best_ids([first, quicker]) == {quicker["session_id"]: ("dry/cool",)}
    assert serve.new_best_ids([first, quicker, slower]) == {quicker["session_id"]: ("dry/cool",)}, \
        "a slower drive inherited the badge"
    assert serve.new_best_ids([first, quicker, slower, faster]) == {
        quicker["session_id"]: ("dry/cool",), faster["session_id"]: ("dry/cool",)}, \
        "the record's history is not kept: every drive that beat it wears the badge"
    assert serve.new_best_ids([first, _entry("2026-01-01_1100_a", {"dry/cool": 100.0})]) == {}, \
        "matching a lap time is not beating it"
    # the order the folders arrive in must not decide the answer: the timestamp in the name does
    shuffled = [faster, first, slower, quicker]
    assert serve.new_best_ids(shuffled) == serve.new_best_ids([first, quicker, slower, faster])


def test_nothing_is_compared_across_a_car_a_track_a_layout_or_the_weather() -> None:
    """A quicker lap is only a new best on the same car, track, layout and conditions."""
    from core import serve

    first = _entry("2026-01-01_1000_a", {"dry/cool": 100.0})
    later = "2026-01-01_1100_a"
    for other in (_entry(later, {"dry/cool": 90.0}, car="GT3 Example"),
                  _entry(later, {"dry/cool": 90.0}, track="Monza"),
                  _entry(later, {"dry/cool": 90.0}, layout="GP 2025"),
                  _entry(later, {"wet/cool": 90.0})):
        assert serve.new_best_ids([first, other]) == {}, other
    # one drive, two sets of conditions: it wears the badge for the one it beat, and only that one
    both = _entry(later, {"dry/cool": 99.0, "wet/cool": 120.0})
    damp = _entry("2026-01-01_0900_a", {"wet/cool": 119.0})
    assert serve.new_best_ids([first, both, damp]) == {later: ("dry/cool",)}


def test_a_drive_with_no_usable_best_is_never_a_new_best() -> None:
    """Nothing timed, an implausible lap, a folder whose analysis failed: no number, no badge."""
    from core import serve

    nothing = _entry("2026-01-01_1000_a", {"dry/cool": None})
    set_time = _entry("2026-01-01_1100_a", {"dry/cool": 100.0})
    assert serve.new_best_ids([nothing, set_time]) == {}, "a drive with no time set the record"
    assert serve.new_best_ids([nothing]) == {}
    assert serve.new_best_ids([]) == {}


def test_the_history_page_wears_the_badge_and_prints_the_same_numbers(pages, summaries) -> None:
    """The quicker drive wears `new best`; the slower one does not; every clock is unchanged.

    The badge is markup the server renders, so it is there with the animation off — what the switch
    governs is the class the script adds (`newbest glow`), and that class is never in the page the
    server sends.
    """
    from core import serve

    slow, quick = summaries["slow"], summaries["quick"]
    quicker = min((slow, quick), key=lambda entry: entry["best_lap_s"])
    slower = max((slow, quick), key=lambda entry: entry["best_lap_s"])
    assert quicker["best_lap_s"] < slower["best_lap_s"], "the fixtures do not show what this needs"
    assert serve.new_best_ids([slow, quick]) == {
        quicker["session_id"]: tuple(sorted(quicker["best_by_condition"]))}, \
        "the rule does not name the drive the fixtures make quicker"

    page = pages["history"]
    key = ", ".join(sorted(quicker["best_by_condition"]))
    badge = (' <span class="newbest" data-newbest="1" title="quickest yet in this car on this track '
             'and layout: ' + key + '">new best</span>')
    assert page.count('data-newbest="1"') == 1, "exactly one drive set a new best"
    assert badge in _section(page, quicker["session_id"]).split("</h2>")[0], \
        "the badge is not in the drive's heading, where 'recording now' goes"
    assert "newbest" not in _section(page, slower["session_id"]), "the slower drive wears it too"
    assert not re.search(r"\d", badge.rsplit(">", 1)[1]), \
        "the badge prints a number: it must not touch any clock"
    # ...and what the badge adds is a badge: every number History printed is still printed, once
    for entry in (slow, quick):
        block = _section(page, entry["session_id"])
        assert block.count(f"best {serve._clock(entry['best_lap_s'])}") == 1, entry["session_id"]
        for lap in entry["lap_details"]:
            assert serve._clock(lap["time_s"]) in block, (entry["session_id"], lap["number"])
    assert "newbest glow" not in page and 'class="newbest glow"' not in page, \
        "the server sent the glow: the class is the script's, and only when motion allows it"


def test_the_badge_is_the_drawing_and_the_glow_is_the_entrance() -> None:
    """One keyframes, one short run, from nothing to nothing, in the page's own colour — and reduced
    motion drops it in the stylesheet as well as in the script."""
    from core import serve

    css = serve._NEW_BEST_CSS
    assert "@keyframes newbestglow" in css
    assert "animation: newbestglow .95s ease-out 1;" in css, "the glow is not one short run"
    assert "infinite" not in css, "the glow loops"
    frames = css[css.index("@keyframes newbestglow"):]
    assert frames.count("box-shadow: 0 0 0 0 var(--good);") == 2, \
        "the first and the last frame are not the badge with no shadow at all"
    assert "#" not in frames, "the glow invents a colour instead of the one the badge is painted in"
    assert ".newbest {" in css and "background: var(--good)" in css, "the badge is not painted"
    assert "prefers-reduced-motion: reduce" in css and ".newbest.glow { animation: none; }" in css
    assert serve._new_best_glow().count("<style>") == 1
    assert serve._new_best_glow().count("<script>") == 1
    code = serve._new_best_js()
    assert "simcoachMotionOn('newbest', false)" in code, "the glow does not ask the switch"
    assert "classList.toggle('glow'" in code
    for timer in ("setInterval", "setTimeout", "requestAnimationFrame"):
        assert timer not in code, timer


def test_the_glow_asks_the_page_switch_and_calm_does_not_give_it() -> None:
    """`newbest` is not one of the four that teach, so `calm` and `off` never glow — and with the OS
    setting on, even `full` gets no more than `calm` (the asking side, executed)."""
    quickjs = pytest.importorskip("quickjs")
    from core import serve

    for mode, reduced, allowed in (("full", False, True), ("calm", False, False),
                                   ("off", False, False), ("full", True, False)):
        context = quickjs.Context()
        context.eval("var window = {matchMedia: function () { return {matches: %s}; }};"
                     % ("true" if reduced else "false"))
        context.eval("var document = {documentElement: {getAttribute: function () "
                     "{ return %s; }}};" % json.dumps(mode))
        context.eval(serve._motion_ask_js())
        answer = context.eval("window.simcoachMotionOn('newbest', false)")
        assert bool(answer) is allowed, (mode, reduced)


def test_the_badge_and_its_glow_live_only_on_history(pages) -> None:
    """Item 8 is History's alone, and it is inside History's body: `/` and the four tabs are the pages
    they were — no badge, no stylesheet, no script — and History carries each of them exactly once."""
    from core import serve

    assert pages["history"].count(serve._new_best_glow()) == 1, \
        "History does not carry its own stylesheet and script, or carries them twice"
    for name, page in pages.items():
        if name == "history":
            continue
        for absent in ('class="newbest"', '>new best<', 'newbestglow',
                       "simcoachMotionOn('newbest'", serve._NEW_BEST_CSS, serve._new_best_js()):
            assert absent not in page, (name, absent[:40])
    recorded = _entry("2026-01-01_1000_a", {"dry/cool": 100.0})
    without, _rows, _updating = serve._session_blocks([recorded], live_id=None)
    with_badge, _rows, _updating = serve._session_blocks([recorded], live_id=None,
                                              new_best={recorded["session_id"]: ("dry/cool",)})
    assert "newbest" not in without, "the block builder invents a badge nobody asked for"
    assert with_badge == without.replace(
        '<span class="muted">GP</span></h2>',
        '<span class="muted">GP</span> <span class="newbest" data-newbest="1" '
        'title="quickest yet in this car on this track and layout: dry/cool">new best</span></h2>'), \
        "the badge moved something else in the block"


def _tuned(entry: dict, times: list[tuple[int, float]], condition: str = "dry/cool") -> dict:
    """One summary with lap times this test chooses; the newest lap is the last of `times`."""
    entry = dict(entry)
    laps = [dict(lap) for lap in entry["lap_details"]]
    while len(laps) < len(times):
        laps.append(dict(laps[-1]))
    laps = laps[:len(times)]
    for lap, (number, time_s) in zip(laps, times):
        lap.update({"number": number, "type": "timed", "valid": True, "time_s": time_s})
    entry["lap_details"] = laps
    entry["best_lap_s"] = min(time_s for _number, time_s in times)
    entry["best_by_condition"] = {condition: entry["best_lap_s"]}
    return entry


def _run_page(monkeypatch, base, summaries: dict, *, run: list[str], live: str,
              store: dict | None = None) -> str:
    """`/` as the browser receives it, over the summaries and stored answers this test hands it."""
    from fastapi.testclient import TestClient

    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve, "summary", lambda folder: summaries[Path(folder).name])
    monkeypatch.setattr(serve, "stored_answer",
                        lambda folder: (store or {}).get(Path(folder).name))

    class _Service:
        def state(self) -> dict:
            return {"recording": True, "session_id": live, "run_sessions": list(run)}

        def end_session(self) -> dict:
            return {"ok": True, "ended": False, "session_id": live}

    monkeypatch.setattr(serve, "_service", _Service())
    serve._REPORT_CACHE.clear()
    try:
        return TestClient(serve.app).get("/").text
    finally:
        serve._REPORT_CACHE.clear()


def test_the_run_page_announces_the_record_the_moment_it_is_set(tmp_path, monkeypatch) -> None:
    """Item 12's burst is on the page the driver is on, and the badge is what says so.

    `/` reloads 600 ms after every lap, so the reload after the lap that took the record is exactly
    where the burst belongs. The live drive's block carries `data-newbest` when **both** hold: the
    newest lap took this drive's best (strictly — a repeat is not a beat, and a slower lap after the
    record is not one either), and the drive beats every strictly earlier comparable drive. A drive
    of a previous run is compared from the answer this install already stored for it; one nothing has
    answered yet is not compared at all, because the run page may not open an older folder (G15).
    """
    from core import serve
    from core.session import summary as real_summary

    base = tmp_path / "sessions"
    base.mkdir()
    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=10, corner_radius_m=25.0)
    first = write_session(base, track, laps=2, hz=20.0)
    live = write_session(base, track, laps=3, hz=20.0)
    real = {folder.name: real_summary(folder) for folder in (first, live)}
    assert real[first.name]["track"] == real[live.name]["track"] == track.name
    assert real[first.name]["car"] == real[live.name]["car"]

    earlier = _tuned(real[first.name], [(1, 101.5), (2, 100.0)])
    record = _tuned(real[live.name], [(1, 102.0), (2, 101.0), (3, 99.5)])
    assert serve.new_best_ids([earlier, record]) == {live.name: ("dry/cool",)}, \
        "the fixtures do not make the live drive a comparable new best"

    # 1. the newest lap took the record, and it beats the earlier drive: the badge, and its glow
    page = _run_page(monkeypatch, base, {first.name: earlier, live.name: record},
                     run=[live.name, first.name], live=live.name)
    assert page.count('data-newbest="1"') == 1, "the run page does not announce the record it has"
    assert 'data-newbest="1"' in _section(page, live.name).split("</h2>")[0], \
        "the badge is not in the recording drive's heading"
    assert "newbest" not in _section(page, first.name)
    assert page.count(serve._new_best_glow()) == 1, \
        "the page that carries the badge did not carry its look and its one script"

    # 2. a slower lap came after the record: the drive still holds it, but it was not just set
    settled = _tuned(real[live.name], [(1, 99.0), (2, 99.2), (3, 99.4)])
    assert serve.new_best_ids([earlier, settled]) == {live.name: ("dry/cool",)}
    assert 'data-newbest="1"' not in _run_page(monkeypatch, base,
                                              {first.name: earlier, live.name: settled},
                                              run=[live.name, first.name], live=live.name)

    # 3. an equal lap is not a beat, and neither is a lap that took nothing
    repeat = _tuned(real[live.name], [(1, 99.5), (2, 99.5)])
    assert 'data-newbest="1"' not in _run_page(monkeypatch, base,
                                              {first.name: earlier, live.name: repeat},
                                              run=[live.name, first.name], live=live.name)

    # 4. the earlier drive was driven in other conditions: nothing is comparable
    damp = _tuned(real[first.name], [(1, 101.5), (2, 100.0)], condition="wet/cool")
    assert 'data-newbest="1"' not in _run_page(monkeypatch, base,
                                              {first.name: damp, live.name: record},
                                              run=[live.name, first.name], live=live.name)

    # 5. a drive of a previous run is compared from the stored answer, and skipped when there is none
    stored = _run_page(monkeypatch, base, {live.name: record}, run=[live.name], live=live.name,
                       store={first.name: earlier})
    assert stored.count('data-newbest="1"') == 1, "an answered earlier drive was not compared"
    unanswered = _run_page(monkeypatch, base, {live.name: record}, run=[live.name], live=live.name)
    assert 'data-newbest="1"' not in unanswered, \
        "the run page compared an earlier drive nothing has answered: it may not open it (G15)"


def test_the_run_page_of_a_recording_drive_carries_the_badge_the_mark_looks_for(drives) -> None:
    """The other half of the wheel: the mark asks the page for `.rec`, and this is the badge it finds.

    `_session_blocks` draws "recording now" on the live drive of this run and nowhere else, so the
    cue and the badge cannot drift apart: a page that says a drive is recording has the badge, and a
    page that does not (History, a session tab, `/` with nothing recording) never has.
    """
    from fastapi.testclient import TestClient

    from core import serve

    class _Service:
        """The recorder of a run whose only drive is this one, and it is recording."""

        def __init__(self, run: list[str], live: str) -> None:
            self._run, self._live = run, live

        def state(self) -> dict:
            return {"recording": True, "session_id": self._live, "run_sessions": self._run}

        def end_session(self) -> dict:
            return {"ok": True, "ended": False, "session_id": self._live}

    live = drives["quick"].name
    previous_sessions, previous_service = serve.SESSIONS_DIR, serve._service
    serve.SESSIONS_DIR, serve._service = drives["base"], _Service([live], live)
    serve._REPORT_CACHE.clear()
    try:
        client = TestClient(serve.app)
        main = client.get("/").text
        history = client.get("/history").text
    finally:
        serve.SESSIONS_DIR, serve._service = previous_sessions, previous_service
        serve._REPORT_CACHE.clear()

    assert main.count('<span class="rec">recording now</span>') == 1, \
        "the recording page does not say so: the mark has nothing to react to"
    assert "labelled('.rec')" in serve._LOGO_MOTION, "the mark does not look for that badge"
    assert 'class="rec"' not in history, "a page that is not recording says a drive is"


# ------------------------------------------------- items 12 and 14: where the mark's work may live
def test_the_mark_reacts_inside_the_one_block_the_pinned_pages_strip() -> None:
    """The Report and Session pages are pinned byte for byte, and the mark is on every page.

    The only seam those pages' own test knows is `_LOGO_MOTION` (it swaps the block back to the legacy
    `calm()` line and demands the rest of the page be identical), so the whole of this release's logo
    work is inside it — and with it taken back out, not one word of the reactions is left.
    """
    from core import serve

    code = serve._logo_js()
    assert code.count(serve._LOGO_MOTION) == 1
    motion = serve._LOGO_MOTION
    for piece in ("labelled('.rec')", "labelled('[data-newbest]')",
                  "addEventListener('themechange'",
                  "const SCATTER_MS = 900;", "const BURST_MS = 950;", "cloud = function (ms)",
                  "sceneWheel = function (ms)", "SCENES[2] = sceneWheel;",
                  "function bearing(i)", "function away("):
        assert motion.count(piece) == 1, piece
    without = code.replace(serve._LOGO_MOTION, serve._LOGO_LEGACY_CALM)
    assert without != code
    for gone in ("labelled(", "SCATTER_MS", "BURST_MS", "'[data-newbest]'", "scatterFrom"):
        assert gone not in without, f"{gone} is outside the block the pinned pages strip"


def test_the_mark_asks_the_os_setting_and_never_the_page_switch() -> None:
    """L15: the mark animates in every motion mode; `prefers-reduced-motion` is the only thing that
    stills it, and it stills the two reactions with it."""
    from core import serve

    motion = _code(serve._LOGO_MOTION)
    assert "simcoachMotionOn" not in motion and "enabled(" not in motion
    assert "function reacting()" in motion and "return !calm();" in motion
    assert "if (!reacting() ||" in motion, "a reaction can run under reduced motion"
    # ...and when there is nothing to react to, the cycle's own array is handed back untouched
    assert "if (!reacting() || (scatterFrom < 0 && burstFrom < 0)) return dots;" in motion
    assert "const cycleWas = cloud;" in motion and "const wheelWas = sceneWheel;" in motion


def test_the_reactions_add_no_timer_and_no_second_animation_loop() -> None:
    """The mark's one `requestAnimationFrame` chain is the one it already had: nothing here times
    itself, and nothing here is cancelled (G18: the cycle is endless)."""
    from core import serve

    code = serve._logo_js()
    for timer in ("setInterval", "setTimeout", "cancelAnimationFrame"):
        assert timer not in code, timer
    assert code.count("window.requestAnimationFrame") == 2, \
        "a third frame request: `begin` and `tick` are the whole loop"


def test_the_pages_of_this_round_pass_the_syntax_gate(pages) -> None:
    """Every `<script>` on every page, through `installer/script_check.py` (no quickjs needed)."""
    for name, page in pages.items():
        problems = scripts.check_page(page, name)
        assert not problems, scripts.report(problems)


# ------------------------------------------------------------------------------------- the wheel (12)
def _logo(labels: tuple[str, ...] = (), reduced: bool = False):
    """The shipped mark, run in the stub browser of a page carrying `labels`."""
    quickjs = pytest.importorskip("quickjs")
    from core.serve import _logo_js

    context = quickjs.Context()
    context.eval(STUB)
    context.eval("REDUCED = %s;" % ("true" if reduced else "false"))
    for selector in labels:
        context.eval("LABELS[%s] = true;" % json.dumps(selector))
    context.eval(_logo_js())
    return context


def _pump(context, step: int = 40, ticks: int = 1) -> list:
    """One entry per frame the loop drew, each one that frame's dots."""
    return json.loads(str(context.eval("pump(%d, %d)" % (step, ticks))))


def _rim(frame) -> int:
    """Dots on the wheel's rim: radius 8.3 in the mark's own 24 x 24 box."""
    return sum(1 for dot in frame
               if abs(((dot[0] - 12) ** 2 + (dot[1] - 12) ** 2) ** 0.5 - 8.3) < 0.01)


def _hub(frame) -> int:
    """Dots on the wheel's hub, in the middle of the box."""
    return sum(1 for dot in frame if abs(dot[0] - 12) < 0.01 and abs(dot[1] - 12) < 0.01)


def _spin(frame) -> float:
    """Where the wheel's first rim dot stands, in radians, round the middle of the box."""
    return math.atan2(frame[0][1] - 12.0, frame[0][0] - 12.0)


def _step(before, after) -> float:
    """How far the wheel turned between two frames (the angle wraps at +-pi)."""
    return (_spin(after) - _spin(before)) % TAU


def test_a_recorded_drive_only_makes_the_wheel_turn_faster() -> None:
    """Item 12, as the driver's decisions leave it: the cycle keeps all three scenes, and the wheel
    scene turns quicker while the car is on track — an addition, never a replacement.

    G18 (the three scenes, endlessly) and G24 (the ten-times growth on every cycle) are the driver's,
    and `/` is the page the driver watches while recording, so neither may be turned off there. Measured on
    the shipped script: the racing line and the car scenes are **identical** to the page that is not
    recording, the wheel is the same wheel (rim, hub, blue and red spokes, same dot count) turning
    `RECORD_SPIN` times as fast, and the growth layer still asks for its ten-times zoom.
    """
    free = _logo()
    free_frames = _pump(free, step=40, ticks=200)          # 8 s: the line, the car, then the wheel
    recorded = _logo(labels=('.rec',))
    recorded_frames = _pump(recorded, step=40, ticks=200)

    assert recorded_frames[24] == free_frames[24], "the racing line is not reached while recording"
    assert recorded_frames[99] == free_frames[99], "the car scene is not reached while recording"
    assert len(recorded_frames) == len(free_frames)

    # ...and where the cycle is at the wheel, it is the same wheel, turning faster
    assert _rim(recorded_frames[189]) >= 15 and _hub(recorded_frames[189]) == 1, \
        "the wheel scene is not the wheel any more"
    one_frame = 1.15 * 0.040                                # the spin in 40 ms, from `sceneWheel`
    assert abs(_step(free_frames[189], free_frames[190]) - one_frame) < 1e-6
    assert abs(_step(recorded_frames[189], recorded_frames[190]) - one_frame * 2.2) < 1e-6, \
        "the wheel does not turn quicker on the recording page"


def test_a_recorded_drive_still_grows_the_wheel_every_cycle() -> None:
    """G24 is the driver's and it is not gated: the ten-times shot plays on `/` while recording too."""
    free = _logo()
    free.eval("pump(40, 400)")                             # 16 s: a whole cycle, growth included
    recorded = _logo(labels=('.rec',))
    recorded.eval("pump(40, 400)")
    assert free.eval("BIG.length") > 0 and recorded.eval("BIG.length") > 0, \
        "the growth layer drew nothing"
    free_zoom = free.eval("Math.max.apply(null, ZOOMS)")
    recorded_zoom = recorded.eval("Math.max.apply(null, ZOOMS)")
    assert recorded_zoom > 10, f"the wheel did not grow on the recording page ({recorded_zoom})"
    assert abs(recorded_zoom - free_zoom) < 1e-9, "the recording changed how far the wheel grows"


def test_the_mark_reacts_even_when_the_page_switch_says_off() -> None:
    """L15: the switch never governs the mark, so the recording page's quicker wheel is there in
    `off` too — and `prefers-reduced-motion` is still the one thing that stills it."""
    quickjs = pytest.importorskip("quickjs")
    from core import serve

    context = quickjs.Context()
    context.eval(STUB)
    context.eval("LABELS['.rec'] = true;")
    context.eval("window.simcoachMotion = {enabled: function () { return false; }};")
    context.eval("document.documentElement = {getAttribute: function () { return 'off'; }};")
    context.eval(serve._logo_js())
    frames = _pump(context, step=40, ticks=200)
    one_frame = 1.15 * 0.040
    assert abs(_step(frames[189], frames[190]) - one_frame * 2.2) < 1e-6, \
        "the mark followed the switch's 'off': the logo is exempt (L15)"


# ------------------------------------------------------------------------------------- the burst (12)
def test_a_new_best_bursts_once_and_ends_on_the_frame_the_cycle_drew() -> None:
    """Item 12: a page announcing a new best throws the dots out once, and gathers them again.

    Measured against the same page without the badge, pumped the same way: the frames differ while the
    burst runs, and from 1.3 s on they are equal **to the number** — the last frame of the entrance is
    the frame the cycle would have drawn anyway, so nothing about the mark is left displaced.
    """
    free = _pump(_logo(), step=40, ticks=40)
    burst = _pump(_logo(labels=('[data-newbest]',)), step=40, ticks=40)
    assert len(free) == len(burst) > 20
    for early in (0, 1, 2):
        moved = [((b[0] - f[0]) ** 2 + (b[1] - f[1]) ** 2) ** 0.5
                 for b, f in zip(burst[early], free[early])]
        assert max(moved) > 1.0, f"frame {early}: the dots did not leave ({max(moved):.2f} box units)"
        assert all(b[2:] == f[2:] for b, f in zip(burst[early], free[early])), \
            "the burst changed a dot's colour, size or alpha: it is a move, not a new drawing"
    assert burst[32:] == free[32:], "the burst left the mark somewhere the cycle does not put it"


# ------------------------------------------------------------------------------------ the scatter (14)
def test_the_colour_switch_scatters_the_dots_and_gathers_them_again() -> None:
    """Item 14: on a light/dark switch the dots scatter and reassemble — and end where they belong.

    The theme buttons dispatch `themechange` on the page. The frame that switch draws is the frame the
    mark had drawn a moment earlier, thrown out and in the new colour; and from 1.4 s on every frame is
    exactly the frame the page would have drawn had nobody touched the switch.
    """
    quiet = _logo()
    quiet.eval("pump(40, 3)")                        # three frames: the mark's clock is at 120 ms
    at_120 = json.loads(str(quiet.eval("JSON.stringify(FRAMES)")))
    free = _pump(quiet, step=40, ticks=40)

    scattered = _logo()
    scattered.eval("pump(40, 3)")
    switched = json.loads(str(scattered.eval("theme()")))
    assert len(switched) == 26, "the switch drew no frame of the scatter"
    moved = [((s[0] - f[0]) ** 2 + (s[1] - f[1]) ** 2) ** 0.5 for s, f in zip(switched, at_120)]
    assert max(moved) > 1.0, "the dots did not scatter"
    assert all(s[2:] == f[2:] for s, f in zip(switched, at_120)), \
        "the scatter changed a dot's colour, size or alpha"
    after = _pump(scattered, step=40, ticks=40)
    assert len(after) == len(free)
    assert after[34:] == free[34:], "the dots did not come home: the mark is left scattered"


def test_reduced_motion_keeps_the_mark_the_frame_it_always_was() -> None:
    """The OS setting is the one thing that stills the mark, and it stills both reactions with it.

    A page carrying both badges, under `prefers-reduced-motion`, draws one frame, asks for no other,
    and that frame is the free mark's still frame — the same numbers, dot for dot.
    """
    free = _logo(reduced=True)
    pinned = _logo(labels=('.rec', '[data-newbest]'), reduced=True)
    for context in (free, pinned):
        assert context.eval("FRAME_COUNT") == 1 and context.eval("QUEUE.length") == 0, \
            "reduced motion drew more than one frame, or asked for another"
    assert json.loads(str(free.eval("JSON.stringify(FRAMES)"))) == \
        json.loads(str(pinned.eval("JSON.stringify(FRAMES)"))), \
        "reduced motion changed the mark's still frame"
    assert _pump(pinned, step=40, ticks=10) == [], "reduced motion kept animating"


# ------------------------------------------------------------------------ the badge's own script (8)
def _badges(answer: bool = True, loading: bool = False, badges: bool = True):
    quickjs = pytest.importorskip("quickjs")
    from core import serve

    context = quickjs.Context()
    context.eval(BADGE_STUB)
    context.eval("ANSWER = %s;" % ("true" if answer else "false"))
    if not badges:
        context.eval("BADGES.length = 0;")
    context.eval("document.readyState = %s;" % json.dumps("loading" if loading else "complete"))
    context.eval(serve._new_best_js())
    return context


def test_the_badge_glows_only_when_the_switch_allows_it() -> None:
    """One class, added once, and only when `simcoachMotionOn('newbest', false)` says yes.

    `teaches` is false, so the switch's own answer already covers calm and off; both sides of it are
    exercised here, and a page with no badge at all does no work and asks nothing.
    """
    allowed = _badges(answer=True)
    assert [allowed.eval("BADGES[0].glow"), allowed.eval("BADGES[1].glow")] == [True, True]
    assert json.loads(str(allowed.eval("JSON.stringify(ASKED)"))) == [["newbest", False]], \
        "the glow asks the switch for the wrong name, or forgets to declare that it teaches nothing"
    quiet = _badges(answer=False)
    assert [quiet.eval("BADGES[0].glow"), quiet.eval("BADGES[1].glow")] == [False, False]
    assert json.loads(str(quiet.eval("JSON.stringify(ASKED)"))) == [["newbest", False]]
    none = _badges(answer=True, badges=False)
    assert none.eval("ASKED.length") == 0, "a page with no badge asked the switch anyway"


def test_the_badge_waits_for_the_asking_side_and_then_asks_once() -> None:
    """`window.simcoachMotionOn` arrives in a block *below* History's own, so the question waits for
    `DOMContentLoaded` on a page that is still parsing — and is asked exactly once."""
    loading = _badges(answer=True, loading=True)
    assert loading.eval("ASKED.length") == 0, "the switch was asked before it existed"
    assert loading.eval("document.listeners['DOMContentLoaded'].length") == 1
    loading.eval("(function () { var list = document.listeners['DOMContentLoaded'];"
                 "  for (var i = 0; i < list.length; i += 1) list[i]({type: 'DOMContentLoaded'});"
                 "})()")
    assert loading.eval("ASKED.length") == 1
    assert loading.eval("BADGES[0].glow") is True
