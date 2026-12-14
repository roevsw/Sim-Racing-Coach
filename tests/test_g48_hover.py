"""G48, the hover — the two sentences RIG-STEPS step 8 promised and the page never printed.

The rig's v0.3.25 check (2026-12-05, step 8) says it in one line:

    **The hover does not print the new angle or distance sentence**, though the page data carries
    `join_angle_deg` and `shift_gap_m`.

What the driver asked for, in the words of `RIG-STEPS.md` step 8, is that the hover gives *the angle*
and *how far the drawn line sits from the line whose time the sector uses*. The payload already held
both numbers (`core.ideal_overlay`: `shift_gap_m` is `_shift_gap`, `join_angle_deg` is
`ideal_joins.crossing_angles`); `core.serve_tabs`' `idealName()` read neither. This file pins them,
and pins the second half of G48 that the same rig check opened: **Sebring T9's join at 2 764.7 m turns
15.5° and reads as a visible corner point in the middle of the bend**. It was accepted because the
angle — measured across 10 m — was compared with the road's own turn over **30 m**, which at T9 is the
same 15.5°: the whole corner, concentrated at one point, excused by the bend it is in. The angle and
the road's turn are now read over the same run, and a join that still bends more than the road says so
in the hover, in the server's own words.

What is measured here, and on what:

* the two sentences, in the page the app really serves, executed in `quickjs` — the corner fixture of
  `test_g48_join_shape.py` (the shape of the rig's Sebring T9 without the rig's file);
* `shift_gap_m` and `join_angle_deg` on the **16:03 Nordschleife drive**, re-derived here from the two
  laps' own traces over the same stretched metres, so the payload's number is checked, not restated;
* the T9 shape itself, built as geometry (an arc that turns 15.5° over 30 m, and a second lap that is
  the same arc rotated about 2 764.7 m, so the chords read the rig's 15.5°) — there is no Sebring drive
  in the repository, and the report says so;
* the rig's preferred outcome: a join that kinks is moved to a crossing where the two laps run in the
  same direction, when one exists within the search.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from real_drives import drive, same_track

from analysis import theory
from core import ideal_joins
from core import ideal_overlay as overlay
from test_g44_ideal_line import _clear, _client, _entry, _page, _payload
from test_g48_join_shape import _drawn, corner_seam  # noqa: F401  (the fixture)
from test_l14_page_scripts import _context

NORD_1603 = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
#: `real_drives.drive` answers the path a drive *would* have when this machine has none of the copies,
#: so "is it here" is a question about the folder and never about `None` — the two tests below skipped
#: on `is None` and therefore failed in every checkout without the 16:03 drive (G48, v0.3.28: a test
#: that raises is worse than a skip, and a skip has to name the drive and its shape).
NORD_1603_HERE = Path(NORD_1603).is_dir()


def _whole_m(value: float) -> int:
    """`Math.abs(Math.round(x))` — **the page's** rounding, which is not Python's `round`.

    JavaScript's `Math.round` sends a half towards +∞ (`Math.round(92.5)` is 93, `Math.round(-92.5)`
    is -92); Python's `round` sends a half to the **even** neighbour (`round(92.5)` is 92). The two
    agree everywhere else, which is why this went unnoticed until the rig's 2026-12-06 run:

        `test_g48_hover.py:367` (real drive 2026-12-05 09:17): it expects "over those 92 m", but the
        page says "93 m" (switch at 693 m, 93 m after the 600 m edge). The test and the page round
        differently.                                    — v0.3.28 rig check, step 7

    The page is right: the switch is 92.5 m from its edge and the number the driver reads is the
    whole metre it rounds to (93). So every test that mirrors a number the page prints asks this
    function, and `test_the_page_rounds_a_half_metre_the_way_the_page_does` pins the difference.
    """
    return abs(math.floor(float(value) + 0.5))


@pytest.fixture(autouse=True)
def fresh(tmp_path_factory):
    """The measured grids live in a folder of their own, so a test never answers from another's."""
    theory.set_store_directory(tmp_path_factory.mktemp("grids"))
    _clear()
    yield
    theory.forget()
    theory.set_store_directory(None)
    _clear()


def _hover(page: str, index: int) -> str:
    """Move the pointer onto payload point `index` of the ideal line and read the readout under it."""
    _drawn(page)                              # the map is drawn, so VIEW is set for the hover
    context = _context(page)
    point = json.loads(str(context.eval(
        "(function () { const lap = LINES.laps[LINES.laps.length - 1];"
        f" const i = {int(index)};"
        " const rect = document.getElementById('lineview').getBoundingClientRect();"
        " const scale = Math.min(944 / VIEW.w, 496 / VIEW.h);"
        " const ox = 10 + (960 - VIEW.w * scale) / 2, oy = 10 + (500 - VIEW.h * scale) / 2;"
        " return JSON.stringify({clientX: rect.left + (ox + (lap.x_m[i] - VIEW.x) * scale) / 980 *"
        " rect.width, clientY: rect.top + (oy + (lap.z_m[i] - VIEW.z) * scale) / 520 * rect.height});"
        " })()")))
    context.eval("__fire(document.getElementById('lineview'), 'mousemove', %s);"
                 % json.dumps({"clientX": point["clientX"], "clientY": point["clientY"],
                               "target": None}))
    return str(context.eval("document.getElementById('lineinfo').textContent"))


# ------------------------------------------------------------------------------------- the hover
def test_the_hover_says_how_far_the_drawn_line_sits_from_the_timed_lap(corner_seam,
                                                                      monkeypatch) -> None:
    """The rig's first missing sentence: `shift_gap_m`, in metres, naming both laps (G48).

    The rig asked for "how far the drawn line sits from the line whose time the sector uses" — on
    Sebring the drawn line sits 11.9 m from the timed lap at 5 597 m, 6.8 m at 2 077 m and 5.0 m at
    3 212 m. The fixture's widest moved switch is the number checked here, and the sentence must name
    the lap the stretch is drawn from and the lap whose time it keeps, because that is the pair the
    driver is asking about.
    """
    base, screen, _other = corner_seam
    client = _client(monkeypatch, base)
    page = _page(client, screen.name, "tab=lines&withideal=1")
    entry = _entry(_payload(page))
    assert entry is not None and entry["joins"]
    moved = [join for join in entry["joins"] if abs(join["switch_shift_m"] or 0.0) >= 1.0]
    assert moved, "the fixture's joins all sit on their edge: nothing to say the distance about"
    widest = max(moved, key=lambda join: abs(join["switch_shift_m"]))
    assert widest["shift_gap_m"] is not None, (
        "the switch moved and `shift_gap_m` is null: the payload cannot answer the question "
        + repr(widest))
    readout = _hover(page, widest["index"])
    assert f"over those {_whole_m(widest['switch_shift_m'])} m the drawn line is" in readout, readout
    assert f"runs up to {widest['shift_gap_m']:.1f} m from" in readout, readout
    # ... both laps named, in whichever way the payload's two lap numbers allow
    if widest["from_lap"] == widest["to_lap"]:
        assert f"the other drive's lap {widest['from_lap']}" in readout, readout
        assert "the timed lap's own line" in readout, readout
    else:
        drawn_lap = widest["from_lap"] if widest["switch_shift_m"] > 0 else widest["to_lap"]
        timed_lap = widest["to_lap"] if widest["switch_shift_m"] > 0 else widest["from_lap"]
        assert f"the drawn line is lap {drawn_lap}'s" in readout, readout
        assert f"from lap {timed_lap}'s own line" in readout, readout
    # the words that were already there are still there, in the order the driver read them
    assert readout.index("the line changes lap at") < readout.index("the drawn line is"), readout


def test_the_hover_says_the_angle_the_join_turns_and_the_road_s_own_turn(corner_seam,
                                                                        monkeypatch) -> None:
    """The rig's second missing sentence: `join_angle_deg` against `source_turn_deg` (G48).

    The specification's words are "turns 6.2° there, where the road turns 3.4°", and over what the road is
    measured: the payload's own `road_turn_span_m` (10 m — the run the angle is read across), printed
    from the payload so the page cannot hold a window of its own.
    """
    base, screen, _other = corner_seam
    client = _client(monkeypatch, base)
    page = _page(client, screen.name, "tab=lines&withideal=1")
    entry = _entry(_payload(page))
    crossing = [join for join in entry["joins"]
                if join["join_angle_deg"] is not None and join["rule_met"]]
    assert crossing, "the fixture has no crossing to name the angle of"
    join = crossing[0]
    assert join["road_turn_span_m"] == ideal_joins.CROSSING_SPAN_M
    readout = _hover(page, join["index"])
    assert (f"it turns {join['join_angle_deg']:.1f}° there, where the road turns "
            f"{join['source_turn_deg']:.1f}° over the same "
            f"{_whole_m(join['road_turn_span_m'])} m") in readout, readout


def test_a_join_that_bends_more_than_the_road_says_so_in_the_hover(corner_seam,
                                                                  monkeypatch) -> None:
    """A refusal is **named** on the page, not left as a number in the payload (G48, 2026-12-05).

    The rig's own words: "either find a better crossing (same direction) or refuse it (`rule_met:
    false`, named)". The sentence is the server's (`ideal_joins.crossing_note`), so the page cannot
    invent a different reason from the one the decision was made with; this puts one refused join in
    front of the shipped `idealName()` and reads what it says.
    """
    base, screen, _other = corner_seam
    client = _client(monkeypatch, base)
    page = _page(client, screen.name, "tab=lines&withideal=1")
    entry = _entry(_payload(page))
    join = dict(next(item for item in entry["joins"] if item["join_angle_deg"] is not None))
    note = ideal_joins.crossing_note(join["join_angle_deg"], join["source_turn_deg"], 800.0,
                                     found_any=True)
    join.update({"rule_met": False, "rule_note": note})
    _drawn(page)
    context = _context(page)
    readout = str(context.eval(
        "(function () { const lap = LINES.laps[LINES.laps.length - 1];"
        " const before = lap.joins;"
        f" lap.joins = [Object.assign({{}}, {json.dumps(join)})];"
        " const said = idealName(lap, lap.joins[0].index);"
        " lap.joins = before; return said; })()"))
    assert f"; {note}" in readout, readout
    assert f"{join['join_angle_deg']:.1f}°" in readout, readout
    assert "more" in readout, readout
    # a **spread** is not a crossing: its own numbers are a distance over a run, so the page must say
    # the server's sentence and not a crossing's angle (the specification: the angle "when the join is a
    # crossing")
    spread = dict(join)
    spread_note = ideal_joins.blend_note(3.4, 12.0, 2.0, 40.0)
    spread.update({"switch_kind": "blend", "rule_note": spread_note})
    said = str(context.eval(
        "(function () { const lap = LINES.laps[LINES.laps.length - 1];"
        " const before = lap.joins;"
        f" lap.joins = [Object.assign({{}}, {json.dumps(spread)})];"
        " const answer = idealName(lap, lap.joins[0].index);"
        " lap.joins = before; return answer; })()"))
    assert f"; {spread_note}" in said, said
    assert "it turns" not in said, said


def test_the_hover_names_the_kink_floor_when_it_is_what_let_a_join_pass(corner_seam,
                                                                       monkeypatch) -> None:
    """The rig's 2026-12-05 question: "is there a floor in the rule? Say so in the hover if there is."

    Three Sebring joins turn more than the road and pass — 2 077 m 5.0 deg against 4.1 deg, 5 597 m
    2.0 against 1.0, 5 636 m 2.5 against 0.96 — because the rule allows a join 2 deg past the road's
    own turn (`ideal_joins.KINK_ALLOWANCE_DEG`, the floor that buys a 0.7 m move over a 20 m step,
    under the band's own cell). The page prints it where the driver reads it, and only when it is
    what let **this** join pass: `kink_note` is the server's sentence, `None` when no floor was
    needed, so a join that is the road's own line gains no words.
    """
    base, screen, _other = corner_seam
    client = _client(monkeypatch, base)
    page = _page(client, screen.name, "tab=lines&withideal=1")
    entry = _entry(_payload(page))
    join = dict(next(item for item in entry["joins"] if item["join_angle_deg"] is not None))
    note = ideal_joins.kink_note(5.0, 4.1)
    assert note is not None and "2.0" in note
    join.update({"rule_met": True, "rule_note": None, "kink_note": note,
                 "join_angle_deg": 5.0, "source_turn_deg": 4.1})
    _drawn(page)
    context = _context(page)
    readout = str(context.eval(
        "(function () { const lap = LINES.laps[LINES.laps.length - 1];"
        " const before = lap.joins;"
        f" lap.joins = [Object.assign({{}}, {json.dumps(join)})];"
        " const said = idealName(lap, lap.joins[0].index);"
        " lap.joins = before; return said; })()"))
    assert "it turns 5.0\u00b0 there, where the road turns 4.1\u00b0" in readout, readout
    assert note in readout, readout
    # ... and a join that is the road's own line says nothing about a floor
    quiet = dict(join)
    quiet.update({"kink_note": ideal_joins.kink_note(3.4, 3.4), "join_angle_deg": 3.4,
                  "source_turn_deg": 3.4})
    said = str(context.eval(
        "(function () { const lap = LINES.laps[LINES.laps.length - 1];"
        " const before = lap.joins;"
        f" lap.joins = [Object.assign({{}}, {json.dumps(quiet)})];"
        " const answer = idealName(lap, lap.joins[0].index);"
        " lap.joins = before; return answer; })()"))
    assert "allowance" not in said and "bend" not in said, said


# -------------------------------------------------------------------- the numbers on a real drive
def _apart(before, after, low: float, high: float, step_m: float = 0.7) -> tuple[float, int]:
    """How far apart the two laps' own positions get over `[low, high]`, on a step of the test's own.

    A different step from `ideal_overlay._shift_gap`'s (which is `(high-low)/200`, at least a metre),
    so the payload's number is checked rather than restated.
    """
    worst, seen, station = 0.0, 0, float(low)
    while station <= float(high) + 1e-9:
        one = (before.at("x_m", station), before.at("z_m", station))
        two = (after.at("x_m", station), after.at("z_m", station))
        if None not in (*one, *two):
            seen += 1
            worst = max(worst, math.hypot(float(one[0]) - float(two[0]),
                                          float(one[1]) - float(two[1])))
        station += step_m
    return worst, seen


@pytest.mark.skipif(not NORD_1603_HERE,
                    reason="the 16:03 Nordschleife drive is not in this checkout: it is a native "
                           "Nordschleife drive with x/z, and no copy is on this machine")
def test_the_real_drive_carries_the_gap_and_the_angle_the_hover_quotes() -> None:
    """The payload's two numbers, re-derived from the drive's own laps (G48).

    On the 16:03 Nordschleife ideal lap: every join whose switch moved carries `shift_gap_m`, and it
    is the widest distance between the two laps' own positions over the metres the drawn line spends
    on the other lap — here re-measured on a 0.7 m step and agreed with to 0.3 m. Every crossing
    carries `join_angle_deg` and the road's own turn over `road_turn_span_m`, and the rule the code
    applies is the rule the payload reports.
    """
    folders = same_track(NORD_1603)
    ideal = theory.theoretical_best(NORD_1603, folders=folders)
    assert ideal is not None
    entry = overlay.build_line(ideal, NORD_1603, folders=folders).entry
    assert entry is not None and entry["joins"]
    joins = entry["joins"]
    checked = 0
    for join in joins:
        assert "shift_gap_m" in join and "join_angle_deg" in join, join
        moved = abs(join["switch_shift_m"] or 0.0)
        if moved >= 1.0 and join["shift_gap_m"] is None:
            # LOCAL FIX L84 (rig 2026-12-12): the payload rounds the move to a decimetre and
            # `_shift_gap` judges the unrounded one against 1.0 m, so a switch that moved 0.95-0.999 m
            # reads 1.0 here and is, by the code's own rule, a switch that did not move. Seen with the
            # driver's drives of 2026-12-11 in the pool: 21 000 -> 20 999.0 m, no gap, where the gap
            # function measures 0.0 m at exactly 20 999.0 and nothing at 20 999.04. Only that edge
            # may carry no gap; a rounded move of 1.1 m or more is at least 1.05 m and must have one.
            assert moved < 1.05, (
                f"the switch at {join['switch_m']} moved {join['switch_shift_m']} m and the gap is "
                "null: `_shift_gap` found no position to measure")
        elif moved >= 1.0:
            before, _ = overlay._load_trace(Path(join["from_folder"]), join["from_lap"])
            after, _ = overlay._load_trace(Path(join["to_folder"]), join["to_lap"])
            assert before is not None and after is not None
            low, high = sorted((join["d"], join["switch_m"]))
            gap, seen = _apart(before, after, low, high)
            # a switch that moved 1.5 m leaves two or three stations to measure on, and that is still
            # the stretch the hover names: the number is checked on however many there are
            assert seen >= 2, join
            assert abs(gap - join["shift_gap_m"]) <= 0.3, (
                f"at {join['switch_m']} m the payload says {join['shift_gap_m']} m and the two laps "
                f"are {gap:.2f} m apart over [{low:.0f}, {high:.0f}]")
            checked += 1
        if join["switch_kind"] in ("cross", "closest"):
            assert join["join_angle_deg"] is not None, join
            assert join["road_turn_span_m"] == ideal_joins.CROSSING_SPAN_M, join
            before, _ = overlay._load_trace(Path(join["from_folder"]), join["from_lap"])
            after, _ = overlay._load_trace(Path(join["to_folder"]), join["to_lap"])
            road = ideal_joins.road_turn(before, after, float(join["switch_m"]),
                                         join["road_turn_span_m"])
            # the payload rounds the station to a decimetre and the number to 0.001°, and a heading
            # taken over 10 m moves about 0.02° in half a decimetre on this drive: a tenth is the
            # rounding, not a different rule
            assert abs(road - join["source_turn_deg"]) <= 0.1, (road, join)
            if join["rule_met"]:
                assert join["join_angle_deg"] <= (join["source_turn_deg"]
                                                  + ideal_joins.CROSSING_ALLOWANCE_DEG + 0.01), join
    assert checked >= 20, f"only {checked} switches moved on this drive: nothing was measured"


def _the_drawn_and_the_timed(join: dict) -> tuple[int, int]:
    """Which lap the stretch is drawn from and which lap's time it keeps (`core.serve_tabs`).

    `idealName()` reads the pair off the sign of `switch_shift_m`: a switch moved *after* the edge
    leaves the drawn stretch with the outgoing lap's line and the incoming sector's time; moved
    *before* it is the other way round. Re-derived here so the test names the two laps the page
    itself would name, instead of the order the payload happens to store them in.
    """
    if float(join["switch_shift_m"] or 0.0) > 0:
        return int(join["from_lap"]), int(join["to_lap"])
    return int(join["to_lap"]), int(join["from_lap"])


@pytest.mark.skipif(not NORD_1603_HERE,
                    reason="the 16:03 Nordschleife drive is not in this checkout: it is a native "
                           "Nordschleife drive with x/z, and no copy is on this machine")
def test_the_real_drive_s_page_says_the_angle_and_the_distance(monkeypatch) -> None:
    """The strongest form of the claim: the driver's own payload, the shipped `idealName()` (G48).

    Two sentences on the 16:03 Nordschleife drive's own Lines page, read out of the page the app
    really serves, through the page's own function:

        … the line changes lap at 24138 m, 1338 m after that edge, so the time from 22800 m is still
        sector 115's; over those 1338 m the drawn line is lap 11's and runs up to 4.5 m from lap 9's own
        line; it turns 2.9° there, where the road turns 1.2° over the same 10 m

    Both numbers are the payload's: `shift_gap_m` 4.5 m over a switch 1 338 m off its edge, and
    `join_angle_deg` 2.85° against `source_turn_deg` 1.155° over `road_turn_span_m` 10 m.

    **Which of the two sentences the page says depends on the drive's pool** (v0.3.28). This
    assertion used to be one line — `"runs up to … m from lap "` — and the rig's v0.3.27 run failed
    it: on the driver's `sessions/` the widest switch joined **two stretches carrying the same lap
    number, from two different drives**, and the page says `"from the timed lap's own line"` there
    because "lap 1 … lap 1" names nothing (v0.3.27's change, `core.serve_tabs.idealName`). The test
    was stale, not the page: `ideal_overlay` only emits a join where `(folder, lap)` differ
    (`core/ideal_overlay.py:1142`), so two stretches with the same lap *number* are always two
    drives, and the words are what the driver should read. Both cases are pinned here, and the four
    combinations (same number or not, switch after the edge or before) are pinned by construction in
    `test_the_hover_names_the_other_drive_when_both_stretches_carry_the_same_lap_number` below.
    """
    from fastapi.testclient import TestClient

    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", Path(NORD_1603).parent)
    monkeypatch.setattr(serve, "_service", None)
    _clear()
    client = TestClient(serve.app)
    page = _page(client, Path(NORD_1603).name, "tab=lines&withideal=1")
    entry = _entry(_payload(page))
    assert entry is not None and entry["joins"], "the real page carries the ideal and its joins"
    _drawn(page)
    context = _context(page)
    for join in (max(entry["joins"], key=lambda item: item["shift_gap_m"] or 0.0),
                 max(entry["joins"], key=lambda item: item["join_angle_deg"] or 0.0)):
        said = str(context.eval(
            "(function () { const lap = LINES.laps[LINES.laps.length - 1];"
            f" return idealName(lap, {int(join['index'])}); }})()".replace("}}", "}")))
        if abs(join["switch_shift_m"] or 0.0) >= 1.0 and join["shift_gap_m"] is not None:
            drawn_lap, timed_lap = _the_drawn_and_the_timed(join)
            assert f"over those {_whole_m(join['switch_shift_m'])} m the drawn line is " in said, said
            assert f"runs up to {join['shift_gap_m']:.1f} m from " in said, said
            if drawn_lap == timed_lap:
                # the rig's failure: the same lap number twice, so the page names the drive it is not
                assert (f"the drawn line is the other drive's lap {drawn_lap} and runs up to "
                        f"{join['shift_gap_m']:.1f} m from the timed lap's own line") in said, said
                assert join["from_folder"] != join["to_folder"], (
                    "two stretches of one folder carrying one lap number is not a join "
                    f"(`ideal_overlay` emits one only where folder or lap differ): {join}")
            else:
                assert (f"the drawn line is lap {drawn_lap}'s and runs up to "
                        f"{join['shift_gap_m']:.1f} m from lap {timed_lap}'s own line") in said, said
        if join["join_angle_deg"] is not None:
            assert (f"it turns {join['join_angle_deg']:.1f}° there, where the road turns "
                    f"{join['source_turn_deg']:.1f}° over the same 10 m") in said, said


@pytest.mark.skipif(not NORD_1603_HERE,
                    reason="the 16:03 Nordschleife drive is not in this checkout: it is a native "
                           "Nordschleife drive with x/z, and no copy is on this machine")
def test_the_hover_names_the_other_drive_when_both_stretches_carry_the_same_lap_number(
        monkeypatch) -> None:
    """Both sentences `idealName()` can say, in all four combinations, from the real payload (G48).

    The rig's v0.3.27 run failed `test_g48_hover.py:333` because the drive's pool there made the
    widest switch a join of **two stretches with the same lap number from two drives** — the shape
    the page words as

        over those N m the drawn line is the other drive's lap 1 and runs up to 6.2 m from the timed
        lap's own line

    (6.2 m is the rig's `shift_gap_m`; the "1" is the shape, not the rig's number) — while the test
    insisted on `"from lap "`. Which of the two sentences a *checkout's* drive produces depends on
    the laps in its pool — the repository's 16:03 Nordschleife ideal draws from laps 4/9/10/11 of one
    folder and 2/3 of another, so it never says that sentence here (0 of its 29 joins carry the same
    number twice), while the synthetic `corner_seam` fixture says it for both of its joins (lap 1 of
    one drive against lap 1 of the other, `shift_gap_m` 3.5 m) — so a test that only measures one
    drive pins whichever case that pool happens to hold. This one takes a real join off the real page
    and rewrites its two lap numbers, once to be equal (two drives, the rig's case) and once to
    differ (the repository's case), and reads both through the page's own `idealName()` with the switch
    on each side of its edge, because the sign decides which lap is the drawn one. The page invents
    none of it: every word below is a payload field.
    """
    from fastapi.testclient import TestClient

    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", Path(NORD_1603).parent)
    monkeypatch.setattr(serve, "_service", None)
    _clear()
    client = TestClient(serve.app)
    page = _page(client, Path(NORD_1603).name, "tab=lines&withideal=1")
    entry = _entry(_payload(page))
    assert entry is not None and entry["joins"]
    # the same-number case needs a join that **moved** off its edge: that is the branch that says
    # how far the drawn line sits from the line whose time the sector keeps
    moved = [join for join in entry["joins"]
             if abs(join["switch_shift_m"] or 0.0) >= 1.0 and join["shift_gap_m"] is not None]
    assert moved, "no switched join carries a distance: nothing to rewrite"
    base_join = max(moved, key=lambda item: abs(item["switch_shift_m"]))
    _drawn(page)
    context = _context(page)
    for number, same in ((int(base_join["from_lap"]), True), (int(base_join["from_lap"]) + 700, False)):
        for sign in (1.0, -1.0):
            join = dict(base_join)
            join.update({"from_lap": number, "to_lap": number if same else int(base_join["to_lap"]),
                         "switch_shift_m": abs(float(base_join["switch_shift_m"])) * sign})
            # `from_folder` and `to_folder` stay the real drive's — `ideal_overlay` emits a join only
            # where folder or lap differ, which is what lets the page call the same number "the other
            # drive's". The payload keeps its own `shift_gap_m`, so the distance is a real measurement.
            said = str(context.eval(
                "(function () { const lap = LINES.laps[LINES.laps.length - 1];"
                " const before = lap.joins;"
                f" lap.joins = [Object.assign({{}}, {json.dumps(join)})];"
                " const answer = idealName(lap, lap.joins[0].index);"
                " lap.joins = before; return answer; })()"))
            drawn_lap, timed_lap = _the_drawn_and_the_timed(join)
            gap = f"{float(join['shift_gap_m']):.1f}"
            if same:
                assert (f"the drawn line is the other drive's lap {drawn_lap} and runs up to {gap} m "
                        "from the timed lap's own line") in said, said
                # …and it does not quietly name a lap the driver cannot tell apart from the other one
                assert "from lap " not in said.split("runs up to")[1], said
            else:
                assert (f"the drawn line is lap {drawn_lap}'s and runs up to {gap} m from lap "
                        f"{timed_lap}'s own line") in said, said
                assert "the other drive's" not in said, said
            # the branch is only reached when the switch really moved: the words before it are there
            assert f"the line changes lap at {_whole_m(join['switch_m'])} m" in said, said


# ---------------------------------------------------------- the Sebring T9 shape, as geometry
#: There is no Sebring drive in the repository. This is the shape the rig described at 2 764.7 m: a bend
#: that turns 15.5° over 30 m (radius 110.9 m), and a second lap that leaves it at that station.
#: 15.5° of turn every 30 m — the bend the rig's T9 join sits in, and the number it read the road's
#: own turn as.
T9_TURN_DEG = 15.5
T9_RADIUS_M = 30.0 / math.radians(T9_TURN_DEG)
#: The true tangent difference at the crossing. A chord comparison over ±5 m on a 110.9 m radius adds
#: about 2.5° to it, so 12.9° of rotation is the ~15.5° the rig measured and the page prints.
T9_ROTATION_DEG = 12.9
T9_STATION_M = 2764.7
T9_BOUNDARY_M = 2800.0


class _Line:
    """A path given by `station -> (x, z)`, the two calls `core.ideal_joins` makes of a trace."""

    def __init__(self, fn, low: float = 0.0, high: float = 6000.0) -> None:
        self.fn, self.low, self.high = fn, low, high

    def at(self, name: str, distance: float):
        distance = float(distance)
        if distance < self.low or distance > self.high:
            return None
        x, z = self.fn(distance)
        return x if name == "x_m" else z


class _Frame:
    """A `Band`'s two sides, on a straight reference along +x: a point's offset is its own z."""

    def __init__(self) -> None:
        self.grid = [0.0, 6000.0]

    def offset_near(self, station: float, x: float, z: float) -> float:
        return float(z)


def _t9_arc(station: float) -> tuple[float, float]:
    """A bend of `T9_RADIUS_M` through the origin, heading +x: 15.5° of turn every 30 m."""
    theta = station / T9_RADIUS_M
    return (T9_RADIUS_M * math.sin(theta), T9_RADIUS_M * (1.0 - math.cos(theta)))


def _rotated_about_the_crossing(station: float) -> tuple[float, float]:
    """`_t9_arc` turned by 15.5° about the station 2 764.7 m: the same bend, meeting it there."""
    px, pz = _t9_arc(T9_STATION_M)
    x, z = _t9_arc(station)
    dx, dz = x - px, z - pz
    c = math.cos(math.radians(T9_ROTATION_DEG))
    s = math.sin(math.radians(T9_ROTATION_DEG))
    return (px + dx * c - dz * s, pz + dx * s + dz * c)


def test_a_kink_measured_over_ten_metres_is_not_excused_by_a_bend_measured_over_thirty() -> None:
    """The rig's question — "is the window or the measure right?" — answered: the measure (G48).

    A join's angle is the difference between two 5 m chords, so it is a number about 10 m of road.
    Judging it against the road's own turn over 30 m lets a kink three times sharper than the road
    through untouched: on the rig's Sebring T9 a 15.5° kink sat in a bend that turns the same 15.5°
    over 30 m — the whole corner at one point, which is exactly the corner the driver saw. Read over
    the same 10 m, that bend turns 5.2°, the kink is 10° over, and the rule refuses it — and the
    payload then says why (`rule_note`), because a refusal the driver cannot read is one the driver reports.

    On this shape: the old rule (`angle <= road over 30 m + the jitter floor`) accepts, the new one
    (`angle <= road over 10 m + CROSSING_ALLOWANCE_DEG`) refuses, and the answer names both numbers.
    """
    before = _Line(_t9_arc)
    after = _Line(_rotated_about_the_crossing)
    angle, road10 = ideal_joins.crossing_angles(before, after, T9_STATION_M)
    road30 = ideal_joins.road_turn(before, after, T9_STATION_M, ideal_joins.ROAD_SPAN_M)
    assert angle is not None and road10 is not None
    # the two laps really meet there, at the ~15.5° the rig saw, inside a bend that turns as much
    assert 14.8 <= angle <= 16.2, f"the shape's crossing angle is {angle:.2f}°"
    assert abs(road30 - T9_TURN_DEG) <= 0.2, f"the shape's bend turns {road30:.2f}° over 30 m"
    assert angle <= road30 + ideal_joins.DIRECTION_FLOOR_DEG, (
        "the old rule does not accept this shape, so it pins nothing: "
        f"angle {angle:.2f} vs road30 {road30:.2f}")
    assert angle > road10 + ideal_joins.CROSSING_ALLOWANCE_DEG, (
        f"the new rule accepts it: angle {angle:.2f} vs road over the same 10 m {road10:.2f}")
    answer = ideal_joins.switch(T9_BOUNDARY_M, before, after, bands=[_Frame()],
                               floor_m=T9_BOUNDARY_M - 200.0, ceiling_m=T9_BOUNDARY_M + 200.0)
    assert answer["rule_met"] is False, answer
    assert answer["rule_note"], answer
    assert f"{answer['angle_deg']:.1f}°" in answer["rule_note"], answer
    assert f"{answer['source_turn_deg']:.1f}°" in answer["rule_note"], answer
    assert "over the same 10 m" in answer["rule_note"], answer
    assert "no crossing within" in answer["rule_note"], answer
    # ... and the refusal keeps the **nearest** crossing: a switch that moves a long way draws another
    # lap's line for it, and has to buy something the eye would see (on this shape the least-excess
    # rule alone picked a meeting 1 371 m away for 0.1° fewer than the one 35 m from the edge)
    assert abs(answer["d"] - T9_STATION_M) <= 2.0, answer


def test_a_spread_that_drifts_wider_than_the_road_is_named_too() -> None:
    """A spread that cannot pass the rule says why, in the payload the hover prints (G48).

    Two laps five metres apart that never meet, on a straight: there is no crossing to take, so the
    residual is spread over the longest run allowed (200 m) and still drifts 2.1° off a road that turns
    0.0° there. The answer keeps the spread — a step or a line that stops is what the driver rejected —
    and names it: `rule_met: false` and `rule_note` in the server's own words.
    """
    before = _Line(lambda station: (station, 0.0))
    after = _Line(lambda station: (station, 5.0))
    answer = ideal_joins.switch(T9_BOUNDARY_M, before, after, bands=[_Frame()])
    assert answer["kind"] == "blend", answer
    assert answer["rule_met"] is False, answer
    assert answer["rule_note"], answer
    assert "m from both laps there" in answer["rule_note"], answer
    assert answer["blend_from_m"] is not None and answer["blend_to_m"] is not None, answer
    assert answer["blend_to_m"] - answer["blend_from_m"] <= ideal_joins.BLEND_MAX_M + 1e-6, answer


def _kinked_lap(station: float) -> tuple[float, float]:
    """`_t9_arc` plus a lateral offset that leaves it at 2 764.7 m and comes back at 3 060 m.

    The rig's preferred outcome is a switch moved to where the two laps "meet and run in the same
    direction". Up to 2 700 m this lap is 4 m outside the other; it dives to the inside over the 30 m
    after the crossing (a kink of ~15° measured the way the page measures one) and comes back to the
    other lap's line gently, meeting it at 3 060 m at ~2.6° — the same direction, 260 m further along.
    """
    x, z = _t9_arc(station)
    if station <= 2700.0:
        offset = 4.0
    elif station <= T9_STATION_M:
        offset = 4.0 * (T9_STATION_M - station) / (T9_STATION_M - 2700.0)
    elif station <= T9_STATION_M + 30.0:
        offset = -10.0 * (station - T9_STATION_M) / 30.0
    elif station <= 3060.0:
        offset = -10.0 * (3060.0 - station) / (3060.0 - T9_STATION_M - 30.0)
    else:
        offset = 0.0
    return (x, z + offset)


def test_a_crossing_that_runs_in_the_same_direction_is_preferred_to_a_kink() -> None:
    """The rig's first preference: "find a better crossing (same direction)" (G48).

    The kinked crossing at 2 764.7 m is the one the old rule accepted; 260 m further along the two
    laps meet again with the road's own direction, and the search — which widens while no crossing
    passes — has to take it. That is a switch moved off its 200 m edge (the rig already accepts a
    median 60 m and a worst 878 m) to remove a corner the driver can see.

    What the drawn line costs is named by the payload beside it: `switch_m`, `switch_shift_m`, and the
    angle the switch turns through.
    """
    before = _Line(_t9_arc)
    after = _Line(_kinked_lap)
    angle, road10 = ideal_joins.crossing_angles(before, after, T9_STATION_M)
    road30 = ideal_joins.road_turn(before, after, T9_STATION_M, ideal_joins.ROAD_SPAN_M)
    assert angle is not None and road10 is not None
    assert angle > road10 + ideal_joins.CROSSING_ALLOWANCE_DEG, (angle, road10)
    assert angle <= road30 + ideal_joins.DIRECTION_FLOOR_DEG, (
        "the old rule refuses this kink as well, so it does not show the change: "
        f"angle {angle:.2f} vs road30 {road30:.2f}")
    answer = ideal_joins.switch(T9_BOUNDARY_M, before, after, bands=[_Frame()])
    assert answer["kind"] == "cross", answer
    assert answer["rule_met"] is True, answer
    assert answer["d"] > T9_STATION_M + 100.0, (
        f"the switch stayed at {answer['d']} m: the kink was taken")
    assert answer["angle_deg"] <= answer["source_turn_deg"] + ideal_joins.CROSSING_ALLOWANCE_DEG
    assert answer["window_m"] > ideal_joins.SWITCH_WIDEN_M, answer
