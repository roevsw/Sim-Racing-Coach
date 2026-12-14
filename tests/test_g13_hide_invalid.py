"""G13 — "Hide invalid" prints **the session's** number, the same on every tab, and remembers the
choice **per session**.

The rig's report (2026-11-30, FIX-LIST G13) found two defects under a filter that otherwise works:

* **the count.** On the native Imola session — whose laps 1, 2, 6 and 7 are invalid — the button read
  **"Show all (0 hidden)"** on Graphs and the "… hidden" line was empty, while Lines said 3 and the
  Report 4. The script counted the rows left on the page
  (`document.querySelectorAll('tr.bad, .laprow.bad, .lapbox.bad, .sectorrow.bad')`), and on a session
  page the **server** has already removed the rows it filtered, so the honest answer there is zero.
  Lines' 3 is the other half: a `bad` row is not an invalid lap — the Session tab's lap strip marks a
  valid out-lap `bad` too.
* **the choice was one key for every session** (`simcoach.hide_invalid`), so hiding a mistake in one
  session hid the next session's as well.

What is true now, and what these tests pin:

* `core.serve.hidden_lap_numbers(report)` is the one authority: a lap is hidden when it is **not
  valid**, or when its file could not be read (the Report prints those rows as `unreadable`). Measured
  on the development checkout: Imola native and SimHub 1, 2, 6, 7 (4), the 28-lap Monza session 17, the old 1604
  SimHub folder the three unreadable files 11, 13, 14 (3). Out- and in-laps of a clean drive are valid
  and stay — the filter is about mistakes, not about incomplete laps.
* the server renders that number into the button (`data-hidden`) and into the "… hidden" line, and the
  script uses it instead of counting rows, so **all four tabs print the same number**;
* on a session page the choice is stored under `simcoach.hide_invalid.<session_id>` (rendered as
  `data-key`), like the lap selection; `/` and `/history` keep one key for the lists they show;
* **the filter still changes nothing that is analysed** (best lap, reference, deltas, corner losses):
  the report dict is identical before and after rendering either state.

The real recordings are skipped when they are not on the machine (the rig's pytest run has no
`.scratch/`); the number on the synthetic fixture is computed from its own report, never hard-coded.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from real_drives import drive, pinned, require

from ingest.synthetic import SyntheticTrack, write_session

TABS = ("report", "graphs", "lines", "session")
BUTTON = re.compile(r"<button id=\"hideinvalid\"(?P<attrs>[^>]*)>(?P<label>[^<]*)</button>")
NOTE = re.compile(r"<span id=\"hiddennote\"[^>]*>(?P<text>[^<]*)</span>")


def _count(page: str) -> int:
    """The number the button carries — what the script prints as "(N hidden)"."""
    match = re.search(r'id="hideinvalid" data-hidden="(\d+)"', page)
    assert match, "the button carries no data-hidden: the page cannot know the count"
    return int(match.group(1))


def _button(page: str) -> tuple[dict[str, str], str]:
    match = BUTTON.search(page)
    assert match, "no Hide invalid button on the page"
    attrs = dict(re.findall(r"([\w-]+)=\"([^\"]*)\"", match.group("attrs")))
    return attrs, match.group("label")


def _note(page: str) -> str:
    match = NOTE.search(page)
    assert match, "no '… hidden' line on the page"
    return match.group("text").strip()


# ------------------------------------------------------------------------------------------------
# fixtures: a short synthetic ring, the same shape the tabs tests use
# ------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def sessions_dir(tmp_path_factory) -> Path:
    """Two sessions: a 4-lap ring with lap 1 spun (1 invalid), and a 3-lap ring with lap 2 spun."""
    base = tmp_path_factory.mktemp("g13")
    write_session(base, SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=12, corner_radius_m=20.0),
                  laps=4, spin_lap=1, hz=30.0)
    write_session(base, SyntheticTrack("Other Ring", "GP", 3_100.0, 6, corners=9, corner_radius_m=18.0),
                  laps=3, spin_lap=2, hz=30.0)
    return base


@pytest.fixture
def client(sessions_dir, monkeypatch):
    from fastapi.testclient import TestClient

    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", sessions_dir)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    return TestClient(serve.app), serve


def _get(client_tuple, url: str) -> str:
    client = client_tuple[0] if isinstance(client_tuple, tuple) else client_tuple
    response = client.get(url)
    assert response.status_code == 200, f"{url} -> {response.status_code}"
    return response.text


def _session_ids(serve) -> list[str]:
    return sorted(path.name for path in serve.SESSIONS_DIR.iterdir() if (path / "session.json").is_file())


# ------------------------------------------------------------------------------------------------
# 1. one number, every tab
# ------------------------------------------------------------------------------------------------
def _tab_count(report: dict, tab: str) -> int:
    """G37 (driver, 2026-12-02): the number of invalid laps **this tab shows**.

    Report and Session list every recorded lap, so their number is the session's own. Graphs and
    Lines draw a tick box per *timed* lap only, so an invalid out- or in-lap is not theirs to hide and
    is not counted there — with none left, the button is greyed and says "no invalid laps here".
    """
    from core import serve

    hidden = serve.hidden_lap_numbers(report)
    if tab not in ("graphs", "lines"):
        return len(hidden)
    by_type = {entry.get("number"): entry.get("type")
               for entry in list(report.get("laps") or []) + list(report.get("missing") or [])}
    return sum(1 for number in hidden if by_type.get(number, "timed") == "timed")


def test_hide_invalid_counts_the_sessions_invalid_laps_on_every_tab(client) -> None:
    """G13(1): the number is the session's, the same on Report, Graphs, Lines and Session."""
    _client_obj, serve = client
    session_id = _session_ids(serve)[0]
    report = serve.analysis_report(session_id)
    hidden = serve.hidden_lap_numbers(report)
    assert hidden, "the fixture has no invalid lap — the test would prove nothing"
    seen = {}
    for tab in TABS:
        page = _get(client, f"/session/{session_id}?tab={tab}&hide=1")
        attrs, label = _button(page)
        note = _note(page)
        seen[tab] = _count(page)
        want = _tab_count(report, tab)
        assert seen[tab] == want, (tab, seen[tab], want)
        if want == 0:
            assert label == "no invalid laps here", (tab, label)
            assert "disabled" in _button_tag(page), tab
        else:
            assert label == f"Show all ({want} hidden)", (tab, label)
            assert f"{want} invalid lap(s) hidden" in note, (tab, note)

    # the Report's own line under the table says the same number
    report_page = _get(client, f"/session/{session_id}?tab=report&hide=1")
    line = re.search(r">(\d+) invalid lap\(s\) hidden — <a href='\?hide=0'>show all</a>", report_page)
    assert line and int(line.group(1)) == len(hidden), line


def test_the_count_is_not_the_rows_left_on_the_filtered_page(client) -> None:
    """The defect itself: on a server-filtered page there is nothing left to count.

    `document.querySelectorAll('tr.bad, …').length` is 0 on Graphs and the "… hidden" line was empty
    (rig, G13(1)); the number the page now carries is the session's count, and it is the same with the
    filter off — so the two states cannot disagree.
    """
    _client_obj, serve = client
    session_id = _session_ids(serve)[0]
    report = serve.analysis_report(session_id)
    hidden = serve.hidden_lap_numbers(report)

    filtered = _get(client, f"/session/{session_id}?tab=report&hide=1")
    unfiltered = _get(client, f"/session/{session_id}?tab=report&hide=0")
    bad_rows = len(re.findall(r"<tr class=bad>", filtered))
    assert bad_rows == 0, "the server did not filter the invalid rows — this test is not about them"
    assert len(re.findall(r"<tr class=bad>", unfiltered)) == len(hidden), "the rows to hide are not there"
    assert _count(filtered) == _count(unfiltered) == len(hidden)
    assert "Show all (0 hidden)" not in filtered, "the page still counts what is left"


def test_a_bad_row_is_not_an_invalid_lap(client) -> None:
    """The other half of the rig's numbers: a `bad` row is not an invalid lap.

    The Session tab's lap strip greys every lap it cannot compare with the best — an out-lap, an in-lap
    and a mistake lap alike — and the Graphs/Lines tick boxes only exist for **timed** laps, so an
    invalid out-lap has no box to count. The synthetic fixture here has one invalid timed lap, so the
    two notions coincide; the real Imola session separates them (3 boxes, 5 grey rows, 4 invalid laps)
    and `test_the_imola_sessions_hide_laps_1_2_6_and_7` pins that.
    """
    _client_obj, serve = client
    session_id = _session_ids(serve)[0]
    report = serve.analysis_report(session_id)
    hidden = serve.hidden_lap_numbers(report)
    page = _get(client, f"/session/{session_id}?tab=session&hide=0")
    greys = page.count("<tr class=bad>") + page.count("class='laprow bad'")
    assert greys >= len(hidden), (greys, hidden)
    assert _count(_get(client, f"/session/{session_id}?tab=session&hide=1")) == len(hidden)


# ------------------------------------------------------------------------------------------------
# 2. one remembered choice per session
# ------------------------------------------------------------------------------------------------
def test_the_choice_is_remembered_per_session(client) -> None:
    """G13(2): the key names the session, like the lap selection's `simcoach.laps.<session>`."""
    _client_obj, serve = client
    ids = _session_ids(serve)
    assert len(ids) >= 2, ids
    keys = {}
    for session_id in ids:
        page = _get(client, f"/session/{session_id}?tab=report")
        attrs, _label = _button(page)
        key = attrs.get("data-key", "")
        assert key == f"simcoach.hide_invalid.{session_id}", (session_id, key)
        keys[session_id] = key
    assert len(set(keys.values())) == len(ids), "two sessions share one remembered choice"

    # the lists (`/` and `/history`) show many sessions, so they keep one key of their own
    for url in ("/", "/history"):
        attrs, _label = _button(_get(client, url))
        assert "data-key" not in attrs, url
    script = _get(client, "/history")
    assert "button.dataset.key || 'simcoach.hide_invalid'" in script, "the script builds no key"
    assert "button.dataset.hidden" in script, "the script does not read the server's number"
    assert "querySelectorAll('tr.bad, .laprow.bad, .lapbox.bad, .sectorrow.bad')" not in script, \
        "the script still counts the rows it cannot see"


def test_a_disabled_button_keeps_the_servers_greyed_label() -> None:
    """L19 (rig 2026-12-02, G37): on a tab with nothing to hide the label is the server's, and stays.

    The server wrote `<button id="hideinvalid" disabled …>no invalid laps here</button>`, and the page
    script's `apply()` then rewrote it to "Hide invalid" — a normal-looking button that does nothing,
    which is the confusion G37 was meant to end. This runs the page's own block against a disabled
    button: the label must come out of the script exactly as the server wrote it, and a click on it
    must change nothing.
    """
    quickjs = pytest.importorskip("quickjs")
    from core import serve

    script = serve._script("", 0, main=False)
    block = script[script.index('// G13: "Hide invalid"'):script.index("poll(); setInterval")]
    assert "button.disabled" in block, "the block no longer looks at the disabled button"

    prelude = r"""
var button = {dataset: {hidden: '0', key: 'simcoach.hide_invalid.S1'}, textContent: 'no invalid laps here',
              disabled: true, addEventListener(type, fn) { this.handler = fn; }};
var note = {textContent: ''};
var document = {
  body: {classList: {_s: {}, toggle(name, on) { if (on) { this._s[name] = 1; } else { delete this._s[name]; } },
                     contains(name) { return name in this._s; }}},
  getElementById(id) { return id === 'hideinvalid' ? button : (id === 'hiddennote' ? note : null); },
  dispatchEvent() {}
};
function URLSearchParams(search) { this.search = String(search || ''); }
URLSearchParams.prototype.get = function () { return null; };
URLSearchParams.prototype.set = function () {};
URLSearchParams.prototype.toString = function () { return ''; };
var location = {pathname: '/session/S1', search: '?tab=graphs', href: '', replace(url) { this.replaced = url; }};
var __storage = {};
var localStorage = {getItem(k) { return k in __storage ? __storage[k] : null; },
                    setItem(k, v) { __storage[k] = String(v); }};
"""
    ctx = quickjs.Context()
    ctx.eval(prelude)
    ctx.eval(block)
    assert ctx.eval("button.textContent") == "no invalid laps here", \
        "the script overwrote the server's greyed label"
    ctx.eval("button.handler();")                 # a click on a disabled button cannot happen; if it
    assert ctx.eval("button.textContent") == "no invalid laps here"   # does, nothing changes
    assert ctx.eval("note.textContent") == ""

    # the same block on a tab that HAS invalid laps still prints the server's count
    live = quickjs.Context()
    live.eval(prelude.replace("disabled: true", "disabled: false").replace("'0'", "'4'"))
    live.eval(block)
    assert live.eval("button.textContent") == "Hide invalid"
    live.eval("button.handler();")
    assert live.eval("__storage['simcoach.hide_invalid.S1']") == "1"


def test_the_script_uses_the_servers_number_and_the_sessions_key() -> None:
    """The page's own script, evaluated: the server's count, the session's key, no row counting.

    `quickjs` is a development extra (the rig skips this), so the same facts are asserted as text in
    `test_the_choice_is_remembered_per_session`; here they are *run*, because the count and the key are
    what the driver sees.
    """
    quickjs = pytest.importorskip("quickjs")
    from core import serve

    script = serve._script("", 0, main=False)
    block = script[script.index('// G13: "Hide invalid"'):script.index("poll(); setInterval")]
    assert "querySelectorAll" not in block, "the block still counts rows"

    prelude = r"""
var button = {dataset: {hidden: '4', key: 'simcoach.hide_invalid.S1'}, textContent: '',
              addEventListener(type, fn) { this.handler = fn; }};
var note = {textContent: ''};
var document = {
  body: {classList: {_s: {}, toggle(name, on) { if (on) { this._s[name] = 1; } else { delete this._s[name]; } },
                     contains(name) { return name in this._s; }}},
  getElementById(id) { return id === 'hideinvalid' ? button : (id === 'hiddennote' ? note : null); },
  dispatchEvent() {}
};
function URLSearchParams(search) {
  this.map = [];
  const text = String(search || '').replace(/^\?/, '');
  for (const part of text.split('&')) {
    if (!part) continue;
    const eq = part.indexOf('=');
    const key = decodeURIComponent(eq < 0 ? part : part.slice(0, eq));
    const value = decodeURIComponent(eq < 0 ? '' : part.slice(eq + 1));
    this.set(key, value);
  }
}
URLSearchParams.prototype.get = function (key) {
  for (const pair of this.map) { if (pair[0] === key) { return pair[1]; } }
  return null;
};
URLSearchParams.prototype.set = function (key, value) {
  for (const pair of this.map) { if (pair[0] === key) { pair[1] = String(value); return; } }
  this.map.push([key, String(value)]);
};
URLSearchParams.prototype.toString = function () {
  return this.map.map((pair) => encodeURIComponent(pair[0]) + '=' + encodeURIComponent(pair[1])).join('&');
};
var location = {pathname: '/session/S1', search: '?tab=report&hide=1', href: '',
                replace(url) { this.replaced = url; }};
var __storage = {};
var localStorage = {getItem(k) { return k in __storage ? __storage[k] : null; },
                    setItem(k, v) { __storage[k] = String(v); }};
"""
    ctx = quickjs.Context()
    ctx.eval(prelude)
    ctx.eval(block)

    # loaded with hide=1: the server's 4, not the 0 rows left on the page
    assert ctx.eval("button.textContent") == "Show all (4 hidden)"
    assert ctx.eval("note.textContent").strip() == "— 4 invalid lap(s) hidden, one click away"
    assert ctx.eval("document.body.classList.contains('hide-invalid')") is True

    # the same page with the filter off, then a click: THIS session's key is written and the page asks
    # the server again with hide=1 — never another session's key, never a repaint that skips the server
    off = quickjs.Context()
    off.eval(prelude.replace("search: '?tab=report&hide=1'", "search: '?tab=report'"))
    off.eval("""localStorage.setItem('simcoach.hide_invalid.S2', '0');""")
    off.eval(block)
    assert off.eval("button.textContent") == "Hide invalid"
    assert off.eval("note.textContent") == ""
    off.eval("button.handler();")
    assert off.eval("__storage['simcoach.hide_invalid.S1']") == "1"
    assert off.eval("__storage['simcoach.hide_invalid.S2']") == "0", "another session's key was touched"
    assert off.eval("location.href") == "/session/S1?tab=report&hide=1", off.eval("location.href")

    # a second session with its own count prints its own number
    other = quickjs.Context()
    other.eval(prelude.replace("simcoach.hide_invalid.S1", "simcoach.hide_invalid.S2")
                      .replace("'4'", "'17'"))
    other.eval(block)
    assert other.eval("button.textContent") == "Show all (17 hidden)"


# ------------------------------------------------------------------------------------------------
# 3. the analysis does not move (the promise G13 makes to the driver)
# ------------------------------------------------------------------------------------------------
def test_hiding_changes_nothing_that_is_analysed(client) -> None:
    """The filter is a view filter: the report is the same object before and after either page."""
    import copy

    _client_obj, serve = client
    session_id = _session_ids(serve)[0]
    before = copy.deepcopy(serve.analysis_report(session_id))
    for tab in TABS:
        _get(client, f"/session/{session_id}?tab={tab}&hide=1")
        _get(client, f"/session/{session_id}?tab={tab}&hide=0")
    after = serve.analysis_report(session_id)
    assert after == before, "rendering the filtered page changed the analysis"
    assert after["reference_lap"] == before["reference_lap"]
    deltas = {lap["number"]: lap.get("delta_s") for lap in after["laps"]}
    assert deltas == {lap["number"]: lap.get("delta_s") for lap in before["laps"]}


# ------------------------------------------------------------------------------------------------
# 4. the real recordings (skipped when neither `sessions/` nor `.scratch/` has them)
# ------------------------------------------------------------------------------------------------
REPO = Path(__file__).resolve().parents[1]
IMOLA_NATIVE = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")
MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")
OLD_1604 = drive("2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3")
RIG_1134 = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")

#: folder, session id, expected count (None: whatever its own report says)
REAL = (
    pytest.param(IMOLA_NATIVE.parent, IMOLA_NATIVE.name, 4, id="imola-native"),
    pytest.param(IMOLA_SIMHUB.parent, IMOLA_SIMHUB.name, 4, id="imola-simhub"),
    pytest.param(MONZA.parent, MONZA.name, None, id="monza-native"),
    pytest.param(OLD_1604.parent, OLD_1604.name, None, id="old-1604-simhub"),
    pytest.param(RIG_1134.parent, RIG_1134.name, None, id="nordschleife-1134"),
)

#: The copies the "4"s above were counted on, before the driver deleted laps 1 and 2 from the
#: rig's Imola SimHub drive (G19). On another copy the number comes from the drive itself: the
#: count is the drive's invalid lanes, and History and the Report must agree on which they are.
PINS = {
    IMOLA_NATIVE.name: dict(laps=9),
    IMOLA_SIMHUB.name: dict(laps=9, deleted=[]),
}


@pytest.mark.parametrize("folder, session_id, expected", REAL)
def test_a_real_folder_prints_its_own_count_on_every_tab(folder, session_id, expected,
                                                         monkeypatch) -> None:
    """The rig's numbers where they were pinned, the drive's own everywhere: Imola's invalid laps."""
    require(folder / session_id, session_id)
    from fastapi.testclient import TestClient

    from core import serve
    from core.session import summary

    monkeypatch.setattr(serve, "SESSIONS_DIR", folder)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    client = TestClient(serve.app)

    report = serve.analysis_report(session_id)
    hidden = serve.hidden_lap_numbers(report)
    # G19: the count is the drive's own answer — every lap History states as invalid, and the
    # four the rig measured on the development copy of the Imola SimHub drive. A deleted lap is
    # the driver's own news: the pin is only asserted on the copy it was counted on.
    history_invalid = tuple(lap["number"] for lap in summary(folder / session_id)["lap_details"]
                            if not lap["valid"])
    assert tuple(hidden) == history_invalid, (session_id, hidden, history_invalid)
    if expected is not None and pinned(folder / session_id, **PINS.get(session_id, {}))[0]:
        assert len(hidden) == expected or list(hidden) == expected, hidden
    assert hidden, f"{session_id}: no invalid lap — the count is not exercised"

    for tab in TABS:
        page = _get(client, f"/session/{session_id}?tab={tab}&hide=1")
        attrs, label = _button(page)
        want = _tab_count(report, tab)
        assert int(attrs["data-hidden"]) == want, (tab, attrs)
        if want:
            assert label == f"Show all ({want} hidden)", (tab, label)
            assert _note(page).startswith(f"— {want} invalid lap(s) hidden"), (tab, _note(page))
        else:
            assert label == "no invalid laps here", (tab, label)


def test_the_imola_sessions_hide_the_laps_their_recording_calls_invalid(monkeypatch) -> None:
    """G13's own example: the Imola sessions hide their own invalid laps, on every tab.

    On the development copies that is 1, 2, 6, 7 for both. On the rig's SimHub copy the driver
    deleted laps 1 and 2 (`deleted_laps: [1, 2]`, 7 laps and 7 files left), so the drive itself
    says 6, 7 — deleting laps is a feature, and the number follows the drive (G19).
    """
    require(IMOLA_NATIVE, "the 2026-11-30 Imola native recording")
    from fastapi.testclient import TestClient

    from core import serve
    from core.session import summary

    for folder, session_id in ((IMOLA_NATIVE.parent, IMOLA_NATIVE.name),
                               (IMOLA_SIMHUB.parent, IMOLA_SIMHUB.name)):
        monkeypatch.setattr(serve, "SESSIONS_DIR", folder)
        monkeypatch.setattr(serve, "_service", None)
        serve._REPORT_CACHE.clear()
        client = TestClient(serve.app)
        invalid = [lap["number"] for lap in summary(folder / session_id)["lap_details"]
                   if not lap["valid"]]
        assert list(serve.hidden_lap_numbers(serve.analysis_report(session_id))) == invalid
        report = serve.analysis_report(session_id)
        for tab in TABS:
            page = _get(client, f"/session/{session_id}?tab={tab}&hide=1")
            assert _count(page) == _tab_count(report, tab), (session_id, tab)
        shown = _get(client, f"/session/{session_id}?tab=report&hide=1")
        kept = sorted(int(n) for n in re.findall(r"<a href='\?lap=(\d+)'>", shown))
        everything = _get(client, f"/session/{session_id}?tab=report&hide=0")
        all_rows = sorted(int(n) for n in re.findall(r"<a href='\?lap=(\d+)'>", everything))
        assert [number for number in all_rows if number not in invalid] == kept
        if session_id != IMOLA_NATIVE.name:
            continue
        if not pinned(folder / session_id, laps=9)[0]:
            continue          # the driver's own copy of the native drive has moved: no pins here
        # the rig's three disagreeing numbers, from the same page with the filter off: the tick boxes
        # hold only the invalid **timed** laps (3 — lap 1 is an out-lap with no box), the Session tab's
        # strip greys the in-lap too (5 rows), and the report table has exactly 4 invalid rows.
        lines = _get(client, f"/session/{session_id}?tab=lines&hide=0")
        assert lines.count("lapbox bad") == 3, "the tick boxes no longer make the old '3'"
        session_tab = _get(client, f"/session/{session_id}?tab=session&hide=0")
        assert session_tab.count("laprow bad") == 5, "the strip no longer greys the in-lap"
        assert session_tab.count("<tr class=bad>") == 4
        assert everything.count("<tr class=bad>") == 4
        # … and the laps that survive on every tab that lists them are the same five
        valid = sorted(lap["number"] for lap in serve.analysis_report(session_id)["laps"]
                       if lap.get("valid"))
        assert kept == valid
        session_hidden = _get(client, f"/session/{session_id}?tab=session&hide=1")
        table = session_hidden.split("<h3>Laps</h3><table>", 1)[1].split("</table>", 1)[0]
        rows = sorted(int(n) for n in re.findall(r"<tr(?: class=bad)?><td>(\d+)</td>", table))
        assert rows == valid, rows
        # the tick boxes exist only for timed laps: the invalid out-lap has none, the valid in-lap
        # neither, so the boxes are not the count
        timed_valid = sorted(lap["number"] for lap in serve.analysis_report(session_id)["laps"]
                             if lap.get("valid") and lap.get("type") == "timed")
        boxes = sorted(int(n) for n in
                       re.findall(r"name='laps' value='(\d+)'",
                                  _get(client, f"/session/{session_id}?tab=graphs&hide=1")))
        assert boxes == timed_valid, (boxes, timed_valid)
        # … and the number each tab carries is that tab's own (G37), in both states
        report_now = serve.analysis_report(session_id)
        for tab in TABS:
            want = _tab_count(report_now, tab)
            for hide in (0, 1):
                assert _count(_get(client, f"/session/{session_id}?tab={tab}&hide={hide}")) == want, \
                    (tab, hide)
