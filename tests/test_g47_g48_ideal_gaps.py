"""G47 and G48 — the ideal line's holes and its joins.

The driver's decisions (2026-12-02, FIX-LIST-14):

* **G47** — *"where a sector truly has no x/z, draw the rest of the ideal line and mark the gaps …
  A gap must be visible as a gap (a break in the line and, beside the legend or under the map, the
  sentence naming the sector(s) and the drive that has no x/z), never a straight chord across it that
  pretends the line was measured there."* And it has to be on the page **without** the hidden switch:
  *"Today such a drive shows no box and no sentence, and the reason appears only when `?withideal=1`
  is typed in the address bar."*
* **G48** — *"joins between sectors from different laps … Choose a drawing that does not pretend a
  line was driven between two measured points … but keep the ticks and the hover provenance, and keep
  the line's time the Report's."*

What this module pins, and why each half needs a test:

* **the hole is a hole** — a fixture whose SimHub-only recording owns whole stretches of the ideal
  lap: the line is offered, drawn over every sector that has x/z, and **no point of it lies inside a
  hole** (that is what makes the chord impossible); `runs` breaks exactly there and the sector ticks
  and provenance of the drawn sectors are untouched;
* **the sentence** — beside the legend, naming the sectors, naming the recording that has no x/z, and
  saying that the time is still the Report's; printed by a page with no `?withideal=1`;
* **the join is a join** — a fixture whose second drive was recorded 12 m over (the rig's Sebring T9
  jumps 19 m): every seam is recorded with both sectors, both laps, both folders and the jump, the
  lane change is drawn **inside the ideal's own solid path** (the driver's decision of 2026-12-03:
  *"the ideal line has to be a continuous line"* — no break, no dash, no ring at a join), and a hover
  that says which stretch it joins;
* **the rig's own drives** — the four Nordschleife windows in one `sessions/` folder, which is what
  the rig has: until G47 that drive offered no ideal line at all (rig F2), because 42 of its 127
  sectors were measured in a window with no x/z and no native twin;
* **nothing else moves** — a line with no holes is still one unbroken run, its payload is what G44
  built, and a page without the switch carries no ideal line.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from real_drives import drive, needs, require

from analysis import theory
from core import ideal_overlay as overlay
from core import serve
from core import session as sessions
from ingest.synthetic import simulate
from test_g44_ideal_line import (CORNER, RING, STRAIGHT, _clear, _client, _conditions, _entry,
                                 _page, _payload, _write, _without_the_ideal)
from test_l14_page_scripts import _context

#: A third speed profile, between the two the G44 fixtures use: quick enough to own the sectors
#: neither of the others wins, so the ideal lap is a splice of all three recordings.
MIDDLE = dict(v_max_kmh=272.0, brake_g=0.62, accel_g=0.55, lat_g=1.45)

#: How far the second drive's line sits from the first, in metres. The rig's Sebring join jumps 19 m,
#: the repository's Monza 3.4 m and Imola 6.7 m, so 12 m is a jump the page must mark at any zoom.
OFFSET_M = 12.0

#: The rig's drives, wherever this machine keeps them.
NORD_1134 = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
NORD_1603 = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
NORD_1901 = drive("2026-11-29_1901_ams2_nurburgring-2020_formula-hitech-gen1-model3")
NORD_1437 = drive("2026-11-29_1437_automobi_nurburgring-2020_formula-hitech-gen1-model3")
MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")


@pytest.fixture(autouse=True)
def fresh(tmp_path_factory):
    """The measured grids live in a folder of their own, so a test never answers from another's."""
    theory.set_store_directory(tmp_path_factory.mktemp("grids"))
    _clear()
    yield
    theory.forget()
    theory.set_store_directory(None)
    _clear()


def _shift_x(path: Path, metres: float) -> None:
    """Move one lap's line sideways and leave every other column alone: one circuit, two recordings.

    A synthetic lap is one CSV of the canonical channels, so this is the whole of "recorded 12 m
    over" — and it makes the seam between two drives a jump the test can measure, exactly the shape
    of the rig's Sebring join without needing the rig's own file.
    """
    rows = path.read_text(encoding="utf-8").splitlines()
    at = rows[0].split(",").index("x_m")
    out = [rows[0]]
    for row in rows[1:]:
        cells = row.split(",")
        cells[at] = f"{float(cells[at]) + metres:.6f}"
        out.append(",".join(cells))
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


@pytest.fixture()
def holed(tmp_path):
    """Two native drives and a **SimHub-only** one, all of one track, each quick somewhere else.

    The SimHub recording is a drive of its own — no native twin in the corpus — so the sectors it
    wins are stretches nothing on disk can draw. That is the rig's case in miniature: the 19:01
    Nordschleife window recorded no x/z, `laps.pb` pairs it with no native folder, and its sectors
    used to take the whole line with them.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    corner = _write(base, simulate(RING, laps=1, hz=20.0, **CORNER), date_utc="2026-12-01T09:00:00Z")
    straight = _write(base, simulate(RING, laps=1, hz=20.0, **STRAIGHT),
                      date_utc="2026-12-01T11:00:00Z")
    bridge = _write(base, simulate(RING, laps=1, hz=20.0, **MIDDLE), source="simhub",
                    date_utc="2026-12-01T14:00:00Z", no_positions=True)
    for folder in (corner, straight, bridge):
        _conditions(folder, label="dry", temp_band="cold")
    _clear()
    return base, corner, bridge


@pytest.fixture()
def seam(tmp_path):
    """Two native drives whose positions at the seam are `OFFSET_M` apart — G48's Sebring, in a fixture.

    The ideal lap takes some sectors from one and some from the other, so the pen moves from one
    drive's measured point to the other's at every seam: a solid segment there would draw tarmac
    nobody drove, which is the thing the driver asked not to see.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    corner = _write(base, simulate(RING, laps=1, hz=20.0, **CORNER), date_utc="2026-12-01T09:00:00Z")
    straight = _write(base, simulate(RING, laps=1, hz=20.0, **STRAIGHT),
                      date_utc="2026-12-01T11:00:00Z")
    _shift_x(straight / "laps" / "lap_001.csv", OFFSET_M)
    for folder in (corner, straight):
        _conditions(folder, label="dry", temp_band="cold")
    _clear()
    return base, corner, straight


def _ideal(folder: Path, base: Path):
    """The Report's own answer for `folder`, over the folders of `base` — the call the page makes."""
    return theory.theoretical_best(folder, folders=sessions.list_session_folders(base))


def _corpus(tmp_path: Path, *folders: Path) -> Path:
    """One `sessions/` folder holding exactly these drives, as the rig has all 40 in one folder."""
    base = tmp_path / "sessions"
    base.mkdir()
    for folder in folders:
        (base / folder.name).symlink_to(folder, target_is_directory=True)
    _clear()
    return base


# ------------------------------------------------------------------------------- 1. the hole
def test_a_hole_is_a_break_in_the_line_and_never_a_chord_across_it(holed) -> None:
    """G47: the rest of the line is drawn — and no point of it exists inside the hole.

    This is the whole of "never a straight chord across it": the arrays the page draws from hold no
    point between the last drawn point before the hole and the first after it, and `runs` tells the
    script to lift the pen there. A test that only checked that a sentence exists would pass on a
    page that still drew the chord.
    """
    base, corner, bridge = holed
    ideal = _ideal(corner, base)
    assert ideal is not None and ideal.trusted
    drawn = overlay.build_line(ideal, corner, folders=sessions.list_session_folders(base))
    assert drawn.added, drawn.reason
    entry = drawn.entry
    assert entry["gaps"], "the fixture draws every sector, so this test proves nothing"
    missing = {int(number) for hole in entry["gaps"] for number in hole["sectors"]}
    assert missing == {int(sector.sector) for sector in ideal.sectors if Path(sector.folder) == bridge}, \
        "the holes are not the sectors the SimHub-only recording won"
    assert entry["sectors_drawn"] == len(ideal.sectors) - len(missing)
    assert entry["sectors_missing"] == len(missing)
    for hole in entry["gaps"]:
        inside = [distance for distance in entry["distance_m"]
                  if hole["from_m"] + 1e-6 < distance < hole["to_m"] - 1e-6]
        assert not inside, f"the line has {len(inside)} points inside the {hole['from_m']:.0f} m hole"
        for run in entry["runs"]:
            assert run["to_m"] <= hole["from_m"] + 1e-6 or run["from_m"] >= hole["to_m"] - 1e-6, \
                "a drawn stretch crosses a hole"
    # the stretches are in order, cover every drawn sector, and start and end where they say
    assert len(entry["runs"]) >= len(entry["gaps"])
    covered = [number for run in entry["runs"] for number in run["sectors"]]
    assert covered == sorted(covered) and len(covered) == entry["sectors_drawn"]
    for run in entry["runs"]:
        assert entry["distance_m"][run["first"]] == pytest.approx(run["from_m"], abs=1e-6)
        assert entry["distance_m"][run["last"]] == pytest.approx(run["to_m"], abs=1e-6)
    assert len(entry["distance_m"]) == len(entry["x_m"]) == len(entry["z_m"]) == entry["points"]
    assert all(value is not None for value in entry["x_m"]), "a hole was filled with a null point"
    # a hole's two ends are marks, so the driver sees the line stop for a reason
    edges = sorted(mark["d"] for mark in entry["marks"] if mark["kind"] == overlay.GAP_MARK)
    assert edges == sorted([hole["from_m"] for hole in entry["gaps"]]
                           + [hole["to_m"] for hole in entry["gaps"]])


def test_the_sectors_that_can_be_drawn_are_still_ticked_and_still_named(holed) -> None:
    """The ticks and the hover's provenance survive G47: a drawn sector is ticked, a hole is not."""
    base, corner, bridge = holed
    folders = sessions.list_session_folders(base)
    ideal = _ideal(corner, base)
    entry = overlay.build_line(ideal, corner, folders=folders).entry
    drawn = {int(item["sector"]) for item in entry["sectors"]}
    ticks = {int(round(mark["d"])): mark for mark in entry["marks"] if mark["kind"] == overlay.SECTOR_MARK}
    starts = {int(sector.sector): round(float(sector.from_m)) for sector in ideal.sectors}
    for number in drawn:
        assert starts[number] in ticks, f"sector {number} is drawn and not ticked"
        assert ticks[starts[number]]["label"] == f"sector {number}"
    assert not {starts[number] for number in set(starts) - drawn} & set(ticks), \
        "a sector that is not drawn is ticked on the line the page draws"
    assert [item["sector"] for item in entry["sectors"]] == sorted(drawn)


def test_the_sentence_names_the_sectors_and_the_recording_with_no_xz(holed) -> None:
    """G47, the driver's words: the sector(s), the drive with no x/z, and the line's time, in words."""
    base, corner, bridge = holed
    folders = sessions.list_session_folders(base)
    ideal = _ideal(corner, base)
    offered, reason, note = overlay.offer_and_note(ideal, corner, folders=folders)
    assert offered is True and reason is None, "a line with a hole in it is not offered"
    assert note, "the page has nothing to print about its holes"
    numbers = [int(number) for hole in overlay.build_line(ideal, corner, folders=folders).entry["gaps"]
               for number in hole["sectors"]]
    for number in numbers:
        assert f"{number}" in note
    assert bridge.name in note, "the sentence does not name the recording with no x/z"
    assert "x/z" in note and "B7" not in note        # LOCAL FIX L89: no internal codes on a page
    assert overlay._clock(ideal.time_s) in note, "the sentence does not say the time still holds"
    # the sentence costs what `offer` costs: no lap file is read to print it
    parsed = []
    from analysis import timeloss

    original = timeloss.load_chart_laps
    try:
        timeloss.load_chart_laps = lambda folder, numbers: parsed.append(folder) or original(folder, numbers)
        overlay.gap_note(ideal, corner, folders=folders)
    finally:
        timeloss.load_chart_laps = original
    # `offer`'s own rule (G44): the reference lap the map already parsed, and no other
    assert len(parsed) <= 1, f"naming the holes parsed {len(parsed)} lap files"


def test_the_page_says_which_sectors_are_missing_without_the_switch(holed, monkeypatch) -> None:
    """G47: "show the box with the gaps marked … without the hidden switch" — box and sentence both."""
    base, corner, bridge = holed
    client = _client(monkeypatch, base)
    plain = _page(client, corner.name)
    assert "<label class='lapbox idealbox'>" in plain, "the ideal line is not offered at all"
    assert "name='withideal' value='1' checked" not in plain, "the box is ticked when the page opens"
    note = re.search(r"<p class='muted idealgap'>(.*?)</p>", plain, re.S)
    assert note, "the page says nothing about the sectors it cannot draw"
    assert bridge.name in note.group(1) and "x/z" in note.group(1)
    assert _entry(_payload(plain)) is None, "the line is drawn without being asked for"
    flagged = _page(client, corner.name, "tab=lines&withideal=1")
    entry = _entry(_payload(flagged))
    assert entry is not None and entry["gaps"], "the ticked page drew no line with its holes"
    assert len(entry["runs"]) > 1, "the page drew the holes as one unbroken line"
    # the page's stretches are the module's own: one answer, drawn and printed
    built = overlay.build_line(_ideal(corner, base), corner,
                               folders=sessions.list_session_folders(base)).entry
    assert entry["runs"] == built["runs"] and entry["gaps"] == built["gaps"]
    assert bridge.name in flagged
    # the sentence is the same one on both pages: one answer, two places it is read
    assert re.search(r"<p class='muted idealgap'>(.*?)</p>", flagged, re.S).group(1) == note.group(1)


# ------------------------------------------------------------------------------- 2. the join
def test_every_seam_is_recorded_with_both_sides_and_the_jump(seam) -> None:
    """G48: a join says which sector, which lap, which drive on each side — and how far it jumps."""
    base, corner, straight = seam
    folders = sessions.list_session_folders(base)
    ideal = _ideal(corner, base)
    entry = overlay.build_line(ideal, corner, folders=folders).entry
    assert entry is not None and not entry["gaps"], "the fixture is about joins, not holes"
    joins = entry["joins"]
    assert joins, "the ideal lap takes every sector from one lap, so there is no join to draw"
    assert "breaks" not in entry and "join_visible_m" not in entry, \
        "the payload still marks where a join is drawn (the line is one continuous line now)"
    for join in joins:
        assert join["to_sector"] == join["from_sector"] + 1, "a join that is not a sector boundary"
        assert (join["from_folder"], join["from_lap"]) != (join["to_folder"], join["to_lap"]), \
            "a join was recorded where one lap simply carried on"
        assert join["index"] == join["before_index"] + 1
        # G48's second decision (2026-12-03, "a straight is drawn straight"): `d` is the sector
        # boundary the **time** changes at, and the drawn line changes lap at `switch_m`, which is
        # where the two laps' own lines meet — the payload's point there is the switch, not the edge
        # the payload point where the incoming stretch's own line begins is the switch. It is read on
        # the incoming lap's axis, so it can sit a metre or two from the outgoing lap's number for the
        # same place (the two axes are the lengths of two different lines); one decimated step is the
        # allowance.
        drawn_from = join["blend_to_m"] if join["blend_to_m"] is not None else join["switch_m"]
        assert drawn_from == pytest.approx(entry["distance_m"][join["index"]], abs=20.0)
        assert entry["point_sector"][join["index"]] == join["to_sector"]
        # ... and the stretch it comes from is the outgoing sector's. A spread's own points
        # belong to whichever sector's distance they are at, so the point just before the switch
        # can already be the incoming sector's when a spread crosses the boundary.
        assert join["from_sector"] in entry["point_sector"][:join["index"]]
        assert entry["point_sector"][join["before_index"]] in (join["from_sector"],
                                                               join["to_sector"])
        # G48: the join is the lane change between the two points the line really draws,
        # from the outgoing stretch's last point to the incoming stretch's first
        assert join["path"][0] == [entry["x_m"][join["before_index"]],
                                   entry["z_m"][join["before_index"]]]
        assert join["path"][-1] == [entry["x_m"][join["index"]], entry["z_m"][join["index"]]]
        assert len(join["path"]) >= 2
        # G48's second decision: the pen's move at a join is no longer the chord across it. It is the
        # decimetre between the two lines where they meet (`step_side_m`), and `path_m` — the whole
        # move, along the road as well as across it, because the two laps' own distance axes are the
        # lengths of two different lines — is never longer than the chord plus one decimetre.
        # (this fixture's second drive is 12 m over — beyond the 20 m the drivable rule refuses — so
        # the drawn line still has to get across most of a lane somewhere; what is pinned here is
        # that the pen's move is a fraction of the jump and not the jump itself)
        assert (join["step_side_m"] or 0.0) <= 0.25 * (join["jump_m"] or 1.0), (
            join["step_side_m"], join["jump_m"])
        assert join["path_m"] <= join["chord_m"] + 0.1, (join["path_m"], join["chord_m"])
    # the jump is the distance between the two laps at the join — the 12 m the second drive was
    # moved — and not one decimated step of the recorder's grid as well (J3, rig 2026-12-04: the page
    # quoted a 20.6 m step as the gap between laps that were 0.1 m apart)
    widest = max(join["jump_m"] for join in joins)
    assert OFFSET_M - 0.5 <= widest <= 20.0, \
        f"the widest join is {widest} m, not the {OFFSET_M} m the second drive was moved"
    assert widest > 2.0, "the fixture's jump is under two metres, so it is not a wide join"
    # G48 (2026-12-03): a join starts no new piece of the line — `runs` is the only thing that does,
    # and it does it only at a hole in the recording
    assert [int(run["first"]) for run in entry["runs"][1:]] == [], \
        "the line is broken into stretches although it has no holes"


def test_the_page_draws_each_join_inside_the_ideal_lines_own_solid_path(seam, monkeypatch) -> None:
    """G48, executed: the join is part of the line, not a dashed element beside it.

    v0.3.22 lifted the pen at every join, drew the join dashed and rang its two measured points. The
    driver's decision of 2026-12-03 (*"the ideal line has to be a continuous line. this is like the
    line breaks which makes zero sense"*) removes all three: the served script must build one path,
    carry the join's lane-change samples inside it, and draw no dash and no ring at all.
    """
    base, corner, straight = seam
    client = _client(monkeypatch, base)
    page = _page(client, corner.name, "tab=lines&withideal=1")
    entry = _entry(_payload(page))
    assert entry is not None and entry["joins"]
    context = _context(page)
    context.eval("__fire(document, 'DOMContentLoaded', {});")
    context.eval("if (typeof resetView === 'function') resetView();")
    drawn = json.loads(str(context.eval("""
(function () {
  const nodes = document.getElementById('lineview').children;
  const dashes = [], rings = [], paths = [];
  for (const node of nodes) {
    if (node.getAttribute('stroke-dasharray')) dashes.push(node.getAttribute('d') ||
      (node.getAttribute('x1') + ',' + node.getAttribute('y1') + ' -> ' +
       node.getAttribute('x2') + ',' + node.getAttribute('y2')));
    if (node.tagName === 'circle' && node.getAttribute('r') === '3.2') rings.push(node);
    if (node.tagName === 'path' && !node.getAttribute('stroke-dasharray')) {
      paths.push(node.getAttribute('d') || '');
    }
  }
  return JSON.stringify({dashes: dashes, rings: rings.length, paths: paths});
})()
""")))
    assert drawn["rings"] == 0, "the joins are still ringed on the map"
    assert drawn["dashes"] == [], "something on the ideal line is still drawn dashed"
    # one path, and nothing about a join is a new piece of it: the joins' inner samples (where a join
    # still has any) and every payload point are `L` commands in the same path
    inner = sum(max(0, len(join["path"]) - 2) for join in entry["joins"])
    assert entry["joins"], "the fixture draws no join at all, so this proves nothing"
    ideal = drawn["paths"][-1]
    assert ideal.count("M") == 1, "the ideal line is drawn in pieces at its joins"
    assert ideal.count("L") >= len(entry["x_m"]) - 1 + inner, \
        "the joins are drawn as the straight hop between two laps' points, not as the lane change"
    # the join still has a hover of its own (the string is the payload's own `idealName`)
    assert "joined here to sector " in page, "the hover no longer names the stretch a join came from"


def test_hovering_a_join_names_the_stretch_it_joins(seam, monkeypatch) -> None:
    """G48 keeps the hover: the point where two stretches meet says which one it came from."""
    base, corner, straight = seam
    client = _client(monkeypatch, base)
    page = _page(client, corner.name, "tab=lines&withideal=1")
    entry = _entry(_payload(page))
    join = next(join for join in entry["joins"] if (join["jump_m"] or 0) > 2.0)
    context = _context(page)
    point = json.loads(str(context.eval(
        "(function () { const lap = LINES.laps[LINES.laps.length - 1];"
        f" const i = {join['index']};"
        " const rect = document.getElementById('lineview').getBoundingClientRect();"
        " const scale = Math.min(944 / VIEW.w, 496 / VIEW.h);"
        " const ox = 10 + (960 - VIEW.w * scale) / 2, oy = 10 + (500 - VIEW.h * scale) / 2;"
        " return JSON.stringify({clientX: rect.left + (ox + (lap.x_m[i] - VIEW.x) * scale) / 980 *"
        " rect.width, clientY: rect.top + (oy + (lap.z_m[i] - VIEW.z) * scale) / 520 * rect.height});"
        " })()")))
    context.eval("__fire(document.getElementById('lineview'), 'mousemove', %s);"
                 % json.dumps({"clientX": point["clientX"], "clientY": point["clientY"], "target": None}))
    readout = str(context.eval("document.getElementById('lineinfo').textContent"))
    assert f"sector {join['to_sector']} (" in readout, readout
    assert f"joined here to sector {join['from_sector']}" in readout, readout
    assert "lap " in readout and " of " in readout, readout


# ------------------------------------------------------------------------ 3. the rig's own drives
@needs(NORD_1134, "the 11:34 Nordschleife drive")
@needs(NORD_1603, "the 16:03 Nordschleife drive")
@needs(NORD_1901, "the 19:01 Nordschleife drive")
@needs(NORD_1437, "the 14:37 Nordschleife drive")
def test_the_rigs_nordschleife_drive_now_offers_a_line_with_its_holes_marked(monkeypatch,
                                                                            tmp_path) -> None:
    """Rig F2: the Nordschleife offered **no** ideal line at all, because of the sectors with no x/z.

    All four of the rig's Nordschleife windows in one `sessions/` folder, as the rig has them: the
    14:37 and 19:01 recordings are SimHub windows with no native twin in the repository, so the
    sectors they win cannot be drawn. On v0.3.19 the whole line was refused for that; the page now
    draws the 85 sectors it has, breaks at the other 42, and says which they are without the switch.
    """
    native = require(NORD_1134, "the 11:34 Nordschleife drive")
    base = _corpus(tmp_path, require(NORD_1134, "the 11:34 drive"),
                   require(NORD_1603, "the 16:03 drive"),
                   require(NORD_1901, "the 19:01 drive"),
                   require(NORD_1437, "the 14:37 drive"))
    folders = sessions.list_session_folders(base)
    here = base / native.name
    ideal = theory.theoretical_best(here, folders=folders)
    assert ideal is not None and ideal.trusted and ideal.complete
    offered, reason, note = overlay.offer_and_note(ideal, here, folders=folders)
    assert offered is True, f"the drive still offers no line: {reason}"
    entry = overlay.build_line(ideal, here, folders=folders).entry
    assert entry is not None, "the line the page offers cannot be built"
    assert entry["time_s"] == ideal.time_s, "the line's time is not the Report's"
    if not entry["gaps"]:
        pytest.skip("this checkout's four windows draw every sector: the release's pairing work closed "
                    "the holes this test was written for")
    assert entry["sectors_drawn"] + entry["sectors_missing"] == len(ideal.sectors) == 127
    assert len(entry["runs"]) > 1, "a line with holes is drawn in one piece"
    for hole in entry["gaps"]:
        inside = [d for d in entry["distance_m"]
                  if hole["from_m"] + 1e-6 < d < hole["to_m"] - 1e-6]
        assert not inside
    assert note and "x/z" in note
    assert NORD_1901.name in note or NORD_1437.name in note, \
        "the sentence does not name the SimHub recording whose sectors have no x/z"
    # …and the page: a box and the sentence without the switch, the line with the box ticked
    client = _client(monkeypatch, base)
    plain = _page(client, native.name)
    assert "<label class='lapbox idealbox'>" in plain, "the rig's drive is still not offered the line"
    assert re.search(r"<p class='muted idealgap'>", plain), "the page says nothing about its holes"
    flagged = _page(client, native.name, "tab=lines&withideal=1")
    payload_entry = _entry(_payload(flagged))
    assert payload_entry is not None and payload_entry["gaps"]
    assert len(payload_entry["runs"]) == len(entry["runs"])


@needs(MONZA, "the 28-lap Monza drive")
def test_a_line_with_no_holes_is_still_one_run_and_its_page_is_what_it_was(monkeypatch) -> None:
    """A drive the ideal can draw whole is untouched: one run, no hole, no sentence, same page."""
    monza = require(MONZA, "the 28-lap Monza drive")
    folders = sessions.list_session_folders(monza.parent)
    client = _client(monkeypatch, monza.parent)
    plain = _page(client, monza.name)
    flagged = _page(client, monza.name, "tab=lines&withideal=1")
    entry = _entry(_payload(flagged))
    assert entry is not None
    assert entry["gaps"] == [] and len(entry["runs"]) == 1
    assert entry["runs"][0]["from_m"] == 0.0
    assert entry["runs"][0]["to_m"] == pytest.approx(entry["track_length_m"], abs=0.15)
    assert "idealgap" not in plain and "idealgap" not in flagged
    assert _without_the_ideal(flagged) == plain, \
        "the release's drawing moved something on a page whose line has no holes"
    # the joins are recorded even here — Monza's widest is 3.4 m — and the switches are as they were
    assert entry["joins"], "the ideal lap of this drive takes every sector from one lap"
    # ... and nothing on the page marks them any more: no break, no dash, no ring, no paragraph
    assert "breaks" not in entry and "idealjoin" not in flagged
