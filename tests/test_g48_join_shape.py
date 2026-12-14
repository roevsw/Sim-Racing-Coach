"""G48, the drawing — the join between two stretches of the ideal lap, and one continuous line.

The driver's decision (2026-12-03, rig check H5, Sebring T9): *"this is a corner and all the other
laps it is a smooth one … it does not follow track shape nor the other laps' corner transition and
smoothness."* And: joins must be drivable, follow the track's shape (in a corner interpolated along
it, a straight join only on a straight), and whatever is drawn must stay **within the track limits**.
`analysis.track_limits.band` is that boundary: the corridor the driver's own on-road points measure.

v0.3.20 drew the join as a straight dashed chord between the two measured points, and the solid ideal
path still ran through that chord. v0.3.22 then lifted the pen at every join, drew the join dashed and
rang its two ends — and the driver answered (2026-12-03, the release after): *"the join for ideal line
still do not connect. the ideal line has to be a continuous line. this is like the line breaks which
makes zero sense."* This module pins what the page draws now:

* **the join leaves along the track** — on a corner the chord is a cut of more than 45° across it,
  while the drawn join sets off within 30° of the direction the outgoing lap was travelling; on a
  straight the two agree and the join is the straight line the old drawing had (that is the one place
  a straight join is allowed);
* **it stays inside the band** — a synthetic join deliberately 16 m wide, with only a measured band
  as evidence, is pulled back inside it sample by sample (`Band.inside`), while the two measured ends
  are the laps' own points and are never moved;
* **one continuous line** — the page's ideal path is **one** polyline and the join's own lane-change
  samples are `L` commands inside it: no `breaks` in the payload, no dashed element on the line, no
  ring, no dot and no paragraph about marks. Only a hole in the recording starts a new piece, because
  there is no tarmac there to draw;
* **the band is what the drawing is held to** — every point the payload carries is inside the band of
  the drive that recorded that stretch, to the page's own decimetre where the band is wider than one,
  and the entry records how many points had to be pulled back and how far (`band_fixed`,
  `band_shift_m`). The clamp is not decoration: the band is a 2 m grid smoothed over 16 m, measured
  cell by cell on each lap's own distance axis, so a measured point of a lap that is itself the
  evidence can fall outside the cell the page measures it against — 132 of the repository's 16:03
  Nordschleife line's 1149 points, up to 0.16 m, and the rig's `2026-12-01_0503_…-2` at 8400 m is the
  same fault wider than the 0.2 m the old test allowed;
* **a jump over 20 m draws the same picture** — the drivable rule refuses to *splice* two sectors that
  far apart, so the fixture relaxes that one rule and pins the drawing: one line, in band;
* **the real drives** — the Monza and Nordschleife ideal lines stay inside the bands of the drives
  that recorded their stretches, and every join's own samples are inside the band measured around the
  drive on screen;
* **nothing joins, nothing moves** — an ideal lap taken from one lap has no join, no `breaks` key at
  all, and the page's ideal path is one unbroken piece, exactly as G44 drew it.
"""

from __future__ import annotations

import ast
import json
import math
from pathlib import Path

import pytest
from real_drives import drive, needs, require, same_track

from analysis import charts, theory, track_limits
from core import ideal_joins
from core import ideal_overlay as overlay
from core import session as sessions
from ingest.synthetic import simulate
from test_g44_ideal_line import (CORNER, RING, STRAIGHT, _clear, _client, _conditions, _entry,
                                 _page, _payload, _write)
from test_l14_page_scripts import _context

#: The rig's drives, wherever this machine keeps them.
MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")
NORD_1603 = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")

#: The corner fixture's lateral spread: the screen drive's three laps run 4.5 m either side of its
#: fastest, so its band is a real corridor (7.5 m wide), and the second drive runs 3.5 m outside it —
#: inside the band, so the join is drawn between two lines the same driver actually drove.
SPREAD_M = 4.5
OTHER_M = 3.5


def _shift_lap(path: Path, metres: float) -> None:
    """Move one lap's line sideways and leave every other column alone (`_shift_x`, per lap)."""
    rows = path.read_text(encoding="utf-8").splitlines()
    at = rows[0].split(",").index("x_m")
    out = [rows[0]]
    for row in rows[1:]:
        cells = row.split(",")
        cells[at] = f"{float(cells[at]) + metres:.6f}"
        out.append(",".join(cells))
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


@pytest.fixture(autouse=True)
def fresh(tmp_path_factory):
    """The measured grids live in a folder of their own, so a test never answers from another's."""
    theory.set_store_directory(tmp_path_factory.mktemp("grids"))
    _clear()
    yield
    theory.forget()
    theory.set_store_directory(None)
    _clear()


@pytest.fixture()
def corner_seam(tmp_path):
    """Two native drives of one track whose lines are metres apart, so the ideal lap has joins.

    The drive on screen is the corner-quick one, recorded three times over a 4.5 m spread: its band
    is a corridor, not a line. The other drive is straight-quick and runs 3.5 m outside that lap's
    line, so the sectors it wins join the screen drive's sectors across a real lateral step — the
    shape of the rig's Sebring T9 without needing the rig's own file. `simulate` gives every lap the
    same clock, so the lateral shifts change the geometry and not the ideal lap's sectors.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    screen = _write(base, simulate(RING, laps=3, hz=20.0, **CORNER),
                    date_utc="2026-12-01T09:00:00Z")
    other = _write(base, simulate(RING, laps=3, hz=20.0, **STRAIGHT),
                   date_utc="2026-12-01T11:00:00Z")
    for number, metres in ((1, 0.0), (2, SPREAD_M), (3, -SPREAD_M)):
        _shift_lap(screen / "laps" / f"lap_{number:03d}.csv", metres)
    for number in (1, 2, 3):
        _shift_lap(other / "laps" / f"lap_{number:03d}.csv", OTHER_M)
    for folder in (screen, other):
        _conditions(folder, label="dry", temp_band="cold")
    _clear()
    return base, screen, other


@pytest.fixture()
def close_seam(tmp_path):
    """Two native drives whose lines are **one metre** apart, so every join is a narrow one.

    The rig's complaint (2026-12-04) was rings and a dash on joins where the two points were a metre
    apart. The driver's decision of 2026-12-03 removes the marks at every width, so this fixture is
    the narrow half of that rule: one metre, and still the same one-line picture.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    screen = _write(base, simulate(RING, laps=3, hz=20.0, **CORNER),
                    date_utc="2026-12-01T09:00:00Z")
    other = _write(base, simulate(RING, laps=3, hz=20.0, **STRAIGHT),
                   date_utc="2026-12-01T11:00:00Z")
    for number, metres in ((1, 0.0), (2, SPREAD_M), (3, -SPREAD_M)):
        _shift_lap(screen / "laps" / f"lap_{number:03d}.csv", metres)
    for number in (1, 2, 3):
        _shift_lap(other / "laps" / f"lap_{number:03d}.csv", 1.0)
    for folder in (screen, other):
        _conditions(folder, label="dry", temp_band="cold")
    _clear()
    return base, screen, other


@pytest.fixture()
def one_lap_ideal(tmp_path):
    """Two drives of wildly different pace: every sector's best is the quick drive's, so no joins."""
    base = tmp_path / "sessions"
    base.mkdir()
    quick = _write(base, simulate(RING, laps=1, hz=20.0, **STRAIGHT),
                   date_utc="2026-12-01T09:00:00Z")
    slow = _write(base, simulate(RING, laps=1, hz=20.0, v_max_kmh=280.0, brake_g=0.30, accel_g=0.30,
                                 lat_g=1.40),
                  date_utc="2026-12-01T12:00:00Z")
    for folder in (quick, slow):
        _conditions(folder, label="dry", temp_band="cold")
    _clear()
    return base, quick, slow


def _ideal(folder: Path, base: Path):
    return theory.theoretical_best(folder, folders=sessions.list_session_folders(base))


def _band(folder: Path):
    limits = track_limits.band(folder)
    assert limits is not None, f"{folder.name} gives no band: the fixture measured nothing"
    return limits


def _turn(band, distance: float, window: float = 8.0) -> float:
    """How far the track's own direction turns across `distance ± window`, degrees."""
    a, b = band.angle(distance - window), band.angle(distance + window)
    return math.degrees(abs((b - a + math.pi) % (2 * math.pi) - math.pi))


def _direction(point_a, point_b) -> float:
    return math.atan2(point_b[1] - point_a[1], point_b[0] - point_a[0])


def _off_track(angle: float, track: float) -> float:
    """The angle between one direction and another, in degrees, 0–180."""
    return math.degrees(abs((angle - track + math.pi) % (2 * math.pi) - math.pi))


def _max_deviation(points) -> float:
    """How far the join's polyline strays from the straight chord between its two ends, metres."""
    start, end = points[0], points[-1]
    length = math.hypot(end[0] - start[0], end[1] - start[1]) or 1.0
    worst = 0.0
    for x, z in points[1:-1]:
        # distance from the point to the (infinite) chord line
        across = abs((end[0] - start[0]) * (start[1] - z) - (start[0] - x) * (end[1] - start[1]))
        worst = max(worst, across / length)
    return worst


# -------------------------------------------------------------------------- 1. the join's direction
def _payload_at(entry: dict, distance: float) -> tuple[float, float, float]:
    """The payload point nearest `distance`: `(its distance, x, z)`."""
    distances = entry["distance_m"]
    index = min(range(len(distances)), key=lambda i: abs(distances[i] - distance))
    return distances[index], entry["x_m"][index], entry["z_m"][index]


def _chord_turn(entry: dict, left_m: float, right_m: float) -> float:
    """The heading of the **drawn** line from `left_m` to `right_m`, degrees."""
    _, ax, az = _payload_at(entry, left_m)
    _, bx, bz = _payload_at(entry, right_m)
    return _direction((ax, az), (bx, bz))


def _source_turn(join: dict, left_m: float, right_m: float) -> float:
    """The heading of the two **recordings'** own lines over the same stretch, degrees."""
    before, _a = overlay._load_trace(Path(join["from_folder"]), join["from_lap"])
    after, _b = overlay._load_trace(Path(join["to_folder"]), join["to_lap"])
    ax, az = before.at("x_m", float(left_m)), before.at("z_m", float(left_m))
    bx, bz = after.at("x_m", float(right_m)), after.at("z_m", float(right_m))
    assert None not in (ax, az, bx, bz), "a source lap has no position over the join's own stretch"
    return _direction((ax, az), (bx, bz))


def _off(a: float, b: float) -> float:
    return abs(math.degrees((a - b + math.pi) % (2 * math.pi) - math.pi))


def test_the_join_changes_lap_where_the_two_lines_meet_and_leaves_no_step(corner_seam) -> None:
    """G48 (driver, 2026-12-03): the line does not step sideways at a 200 m boundary.

    *"this has to be a s taight line, because we are joining 200 m sections from different laps that is
    why it look like a lane change"*. So the drawn line changes lap **where the two laps' own lines
    meet** — `core.ideal_joins.switch` looks for the station where the two recordings put the car in the
    same place, and bisects a crossing to 5 cm — and where they meet, the pen moves by what is left
    between them there, not by the metres the two laps were apart at the boundary itself.

    v0.3.28 (rig 2026-12-06) added two things this test now pins the other half of: a join is a meeting
    in **x/z** (`ideal_joins.MEET_MAX_M`, the rig's own 5 m measure), not merely an agreement of the
    two laps' left/right offsets — on a hairpin's two parallel legs those agree while the cars are 24 m
    apart — and a switch may not move past the two sectors it joins, because the sector it would starve
    is where the drawn line used to change lap between two different places (the rig's 43.6 m jump at
    Sebring T9). On **this** fixture the two drives' lines are 3.5 m apart and only meet 371 m from the
    boundary, so the switch stays at the boundary and the pen moves 0.64 m there, where v0.3.27 spent
    371 m drawing a line 3.4 m from the lap whose time the sector uses. That is the trade this test now
    states: the step is inside `MEET_MAX_M` (5 m), and `shift_gap_m` carries the other half of it.
    """
    base, screen, _other = corner_seam
    band = _band(screen)
    entry = overlay.build_line(_ideal(screen, base), screen,
                               folders=sessions.list_session_folders(base)).entry
    assert entry is not None and entry["joins"]
    assert entry["joins_cross"] + entry["joins_closest"] + entry["joins_blend"] == len(entry["joins"])
    for join in entry["joins"]:
        assert join["switch_kind"] in ("cross", "closest", "blend"), join["switch_kind"]
        assert abs(join["switch_shift_m"]) <= 100.0, (
            f"the switch of join {join['from_sector']}->{join['to_sector']} is "
            f"{join['switch_shift_m']} m from its boundary, further than the half sector searched")
        if join["switch_kind"] in ("cross", "closest"):
            # where the lines meet, the pen's move **across** the road is the distance between them
            # there and no more. (The move *along* the road is not a step: two laps' distance axes are
            # the lengths of two different lines, so the same number is a few metres further along one
            # than the other. `path_m` carries both, `step_side_m` the sideways part.)
            assert (join["step_side_m"] is not None
                    and join["step_side_m"] <= ideal_joins.MEET_MAX_M), (
                f"join {join['from_sector']}->{join['to_sector']} switches at "
                f"{join['switch_m']:.0f} m and still steps {join['step_side_m']} m sideways, "
                f"while the two laps are {join['jump_m']:.2f} m apart at the boundary")
            # the meeting the switch was taken at, in x/z: the rig's own limit (5 m, `rig-jumps-check`
            # 2026-12-06), and never the 3.5 m step the two laps are apart *at the boundary number*
            assert (join["meet_pair_m"] is not None
                    and join["meet_pair_m"] <= ideal_joins.MEET_MAX_M), join["meet_pair_m"]
            assert (join["meet_m"] or 0.0) <= ideal_joins.MEET_MAX_M, join["meet_m"]
        else:
            # the fallback spreads the residual, and says how far and how steeply
            assert join["blend_from_m"] is not None and join["blend_to_m"] is not None
            assert join["blend_to_m"] - join["blend_from_m"] >= 20.0 - 1e-6
            assert join["drift_m"] == pytest.approx(join["meet_m"] or 0.0, abs=0.01)
            assert 0.0 <= join["drift_deg"] <= 45.0
            # the driver's addition of 2026-12-04: a spread is a sideways drift and is allowed only
            # if it bends no more than the road does over the same run — the extra angle the spread
            # puts between the drawn line and the source lap's direction is no more than the two
            # laps' own direction change over the run, plus the recorder's own jitter
            if join["rule_met"]:
                assert join["drift_deg"] <= join["source_turn_deg"] + 0.25 + 1e-6, (
                    f"join {join['from_sector']}->{join['to_sector']} spreads "
                    f"{join['drift_m']} m over {join['blend_to_m'] - join['blend_from_m']:.0f} m, "
                    f"which is {join['drift_deg']:.2f}° against the road's own "
                    f"{join['source_turn_deg']:.2f}° over the same run")
        # ... and over the join the drawn line goes where the two recordings go: the heading of the
        # drawn line from 40 m before the switch to 40 m after it is the heading of the two source
        # laps' own points over the same stretch, to the decimetre the switch moves it (the driver's
        # rule: "it bends no more than the road does there")
        left = join["switch_m"] - 40.0
        right = join["switch_m"] + 40.0
        drawn = _chord_turn(entry, left, right)
        source = _source_turn(join, left, right)
        assert _off(drawn, source) <= 4.0, (
            f"join {join['from_sector']}->{join['to_sector']} ({join['switch_kind']}) draws the "
            f"stretch {left:.0f}-{right:.0f} m {_off(drawn, source):.1f}° away from where the two "
            f"recordings go")


def test_a_straight_join_is_drawn_straight(corner_seam) -> None:
    """The driver's rule in its own words: "on a straight it is straight".

    Where the road does not turn across the join, the drawn line must not bend either. The line's
    heading 20 m before the switch and 20 m after it differs by no more than the two source laps' own
    headings differ over those metres — measured from the recordings, not assumed — and by less than
    2° on this fixture's straights.
    """
    base, screen, _other = corner_seam
    band = _band(screen)
    entry = overlay.build_line(_ideal(screen, base), screen,
                               folders=sessions.list_session_folders(base)).entry
    straights = [join for join in entry["joins"] if _turn(band, join["switch_m"]) < 5.0]
    assert straights, "the fixture has no straight join, so this test proves nothing"
    for join in straights:
        left, right = join["switch_m"] - 40.0, join["switch_m"] + 40.0
        away = _off(_chord_turn(entry, left, right), _source_turn(join, left, right))
        assert away <= 2.0, (
            f"join {join['from_sector']}->{join['to_sector']} draws a straight "
            f"{away:.1f}° away from the two recordings ({join['switch_kind']}, "
            f"{join['drift_m']} m over "
            f"{(join['blend_to_m'] or 0) - (join['blend_from_m'] or 0):.0f} m)")


def test_the_corner_is_drawn_from_the_laps_own_points_not_across_it(corner_seam) -> None:
    """A corner join is no longer a chord across the corner: it is two laps' own corner lines.

    v0.3.20 drew the join as the straight chord between the two measured points — a cut across the
    corner the driver rejected. The chord is still in the payload as `jump_m` (the number the hover is
    built from, J3), but nothing is drawn along it: the drawn points either side of the switch are the
    laps' own rows, and the pen's move at the switch is centimetres.
    """
    base, screen, _other = corner_seam
    band = _band(screen)
    entry = overlay.build_line(_ideal(screen, base), screen,
                               folders=sessions.list_session_folders(base)).entry
    corner = max((join for join in entry["joins"] if _turn(band, join["d"]) > 20.0),
                 key=lambda join: join["jump_m"] or 0.0)
    assert (corner["jump_m"] or 0.0) > 1.0, "the fixture's widest corner join is under a metre"
    assert (corner["step_side_m"] or 0.0) < 0.5 * (corner["jump_m"] or 1.0), (
        f"join {corner['from_sector']}->{corner['to_sector']} still draws "
        f"{corner['step_side_m']} m across the road of the {corner['jump_m']:.1f} m chord that "
        f"v0.3.20 drew across the corner")
    assert corner["path"][0] == [entry["x_m"][corner["before_index"]],
                                 entry["z_m"][corner["before_index"]]]
    assert corner["path"][-1] == [entry["x_m"][corner["index"]], entry["z_m"][corner["index"]]]


# ----------------------------------------------------------------------------- 2. inside the band
def test_a_join_that_would_leave_the_band_is_pulled_back_inside_it(corner_seam) -> None:
    """G48: the join stays within the track limits — with only the measured band as the evidence.

    Sixteen metres of lateral jump against a 7.5 m corridor: nothing about that is drivable, and the
    straight chord (and the raw lane change) is outside the band. The geometry is pulled back inside
    it sample by sample, and the two measured ends are left exactly where the laps recorded them.
    """
    _base, screen, _other = corner_seam
    band = _band(screen)
    distance = next(d for d in band.grid[200:] if _turn(band, d, window=8.0) > 20.0)
    low, high = band.at(distance)
    assert low is not None and high is not None and high - low < 12.0
    before = band.point(distance, low - 4.0)
    after = band.point(distance, high + 4.0)
    track = band.angle(distance)
    tangent = (math.cos(track), math.sin(track))
    wide = ideal_joins.geometry(distance, before, after, tangent, tangent,
                                bands=[band], traces=[])
    assert wide["clamped"] > 0, "a 16 m jump was not pulled back into a 7.5 m band"
    inside = ideal_joins.inside(band, distance, wide["path"][1:-1])
    # the correction is faded to nothing at the two measured ends, which are outside the band by
    # construction; the middle of the join is the part that has to be inside the track
    middle = inside[len(inside) // 4: max(1, 3 * len(inside) // 4)]
    assert middle and all(value is not False for value in middle), \
        "a sample of the pull-back is still outside the band the driver's laps measure"
    assert wide["path"][0] == [round(before[0], 2), round(before[1], 2)]
    assert wide["path"][-1] == [round(after[0], 2), round(after[1], 2)]


def test_the_two_laps_own_positions_widen_the_corridor_they_join(corner_seam) -> None:
    """The band alone is one drive's evidence; the two laps that meet are the other half.

    With the laps' own positions in the corridor, a join between two driven lines is not dragged
    onto a third line that happens to be the reference: the corridor is the union of what both
    recordings prove, so the lane change between them stays where the two drives put it.
    """
    _base, screen, _other = corner_seam
    band = _band(screen)
    distance = next(d for d in band.grid[200:] if _turn(band, d, window=8.0) > 20.0)
    low, high = band.at(distance)
    assert low is not None and high is not None and high - low < 12.0
    before = band.point(distance, low - 4.0)
    after = band.point(distance, high + 4.0)
    track = band.angle(distance)
    tangent = (math.cos(track), math.sin(track))

    class Line:
        """The two laps' own positions: straight along the track at the two offsets."""

        def __init__(self, offset: float):
            self.offset = offset

        def at(self, channel: str, where: float):
            point = band.point(where, self.offset)
            if point is None:
                return None
            return point[0] if channel == "x_m" else point[1]

    joined = ideal_joins.geometry(distance, before, after, tangent, tangent,
                                  bands=[band], traces=[Line(low - 4.0), Line(high + 4.0)])
    assert joined["clamped"] == 0, \
        "the join was pulled off the two lines it joins although both are measured evidence"
    chord = math.hypot(after[0] - before[0], after[1] - before[1])
    assert joined["path_m"] > chord, "the lane change is shorter than the straight hop it replaces"
    assert joined["path_m"] < 1.5 * chord, "the join wanders far beyond the jump it bridges"


# ------------------------------------------------------------------- 3. what the page draws now
def _drawn(page: str) -> dict:
    """What the served script put in the map: every path's `d`, which are dashed, and the rings.

    `r === 3.2` is the ring size a mark on the line is drawn at (`drawMarks`, and until v0.3.22 the
    join's own ring), so counting those counts marks and not the replay's ghost dots or the cursor.
    """
    context = _context(page)
    context.eval("__fire(document, 'DOMContentLoaded', {});")
    context.eval("if (typeof resetView === 'function') resetView();")
    return json.loads(str(context.eval("""
(function () {
  const solid = [], dashed = [];
  let rings = 0;
  for (const node of document.getElementById('lineview').children) {
    if (node.tagName === 'path') {
      const d = node.getAttribute('d') || '';
      if (node.getAttribute('stroke-dasharray')) dashed.push(d); else solid.push(d);
    }
    if (node.tagName === 'circle' && node.getAttribute('r') === '3.2') rings += 1;
  }
  return JSON.stringify({solid: solid, dashed: dashed, rings: rings});
})()
""")))


def _one_continuous_line(page: str, entry: dict) -> str:
    """The ideal's own path: one `M`, no dashed element, no ring, and every join inside it.

    The heart of the driver's decision (2026-12-03): *"the ideal line has to be a continuous line."*
    The line may start a new piece only where the recording has a hole (`entry["runs"]`), and this
    fixture has none, so a second `M` is a break at a join; the join's lane change is `L` commands
    inside the same path, so the pen never lifts for it.
    """
    drawn = _drawn(page)
    assert drawn["solid"], "the page drew no line at all"
    ideal = drawn["solid"][-1]
    assert drawn["dashed"] == [], "the page still draws a dashed element on the line"
    assert drawn["rings"] == 0, f"{drawn['rings']} rings are still drawn where the joins are"
    assert ideal.count("M") == 1, (
        f"the ideal line is drawn in {ideal.count('M')} pieces: it still breaks at its joins")
    # every payload point is an `L`, and so is every inner sample of a join that still has any (the
    # switch has none: its two ends are consecutive payload points; the spread's points are payload
    # points of their own)
    inner = sum(max(0, len(join["path"]) - 2) for join in entry["joins"])
    assert ideal.count("L") >= len(entry["x_m"]) - 1 + inner, (
        f"the path carries {ideal.count('L')} `L` commands for {len(entry['x_m'])} points and "
        f"{inner} join samples: a join is still drawn as the straight hop between two laps' points")
    return ideal


def test_the_ideal_line_is_one_continuous_path_through_every_join(corner_seam, monkeypatch) -> None:
    """G48 (driver, 2026-12-03): the line does **not** stop at a join — it is one continuous line.

    *"the join for ideal line still do not connect. the ideal line has to be a continuous line. this
    is like the line breaks which makes zero sense."* v0.3.22 lifted the pen on both sides of every
    join (`breaks`), drew the join as its own dashed polyline and rang the two measured points past a
    threshold. All three are gone: the payload carries no `breaks` and no ring threshold, the page
    builds **one** `<path>` for the ideal line, and the join's lane-change samples are `L` commands in
    that same path — so the join still follows the corner (section 1 pins the shape) without the line
    breaking for it.
    """
    base, screen, _other = corner_seam
    client = _client(monkeypatch, base)
    page = _page(client, screen.name, "tab=lines&withideal=1")
    entry = _entry(_payload(page))
    assert entry is not None and entry["joins"]
    assert "breaks" not in entry, "the payload still tells the page where to lift the pen at a join"
    assert "join_visible_m" not in entry, "the payload still carries a threshold to ring a join at"
    assert entry["joins"], "the fixture draws no join at all"
    _one_continuous_line(page, entry)


def test_the_page_has_no_paragraph_about_marks_at_a_join(corner_seam, monkeypatch) -> None:
    """A sentence about dashes and rings is a sentence that is not true of the page any more.

    v0.3.22 printed `<p class='muted idealjoin'>` beside the legend: what the dashed stretch meant,
    the ring past `join_visible_m`, how wide the widest join was. The driver's decision of 2026-12-03
    removed the marks *and* the paragraph — "no paragraph about marks" — so the page says nothing
    about them, and the hover (the next test) is the one place a join still reads as a join.
    """
    base, screen, _other = corner_seam
    client = _client(monkeypatch, base)
    page = _page(client, screen.name, "tab=lines&withideal=1")
    entry = _entry(_payload(page))
    assert entry is not None and entry["joins"]
    assert "idealjoin" not in page, "the page still prints a paragraph about the joins"
    for phrase in ("the line stops on each side", "a small ring marks the point",
                   "not the length of the dashed stretch", "drawn dashed"):
        assert phrase not in page, f"the page still says {phrase!r}, and nothing draws it any more"
    # ... and the line is still offered as it was: its own box, its own label, its own time
    assert "<label class='lapbox idealbox'>" in page, "the ideal lap's box left with the paragraph"
    assert entry["label"] in page


def test_the_hover_at_a_join_names_the_stretch_the_switch_and_the_gap(corner_seam,
                                                                      monkeypatch) -> None:
    """What is left of the marking: the hover names the lap, the sector, the switch and the gap.

    Three things the driver asked for in one sentence each, and all from the payload, so the words
    and the geometry agree:

    * the stretch the pen came from and how far apart the two laps are **at the sector edge**
      (`jump_m`, J3's number — the one that belongs to the time, not to the drawn stretch);
    * where the line really changes lap when that is not the edge — the addition of 2026-12-04:
      *"where the switch moves off the 200 m boundary, the hover says so: the time is the sector's,
      the drawn stretch is not exactly the sector"*;
    * how far the drawn line sits from the source lap's own line, on a stretch of a fallback join
      (`blend_off_m`), which is the one part of the line that is neither recording's own row.
    """
    base, screen, _other = corner_seam
    client = _client(monkeypatch, base)
    page = _page(client, screen.name, "tab=lines&withideal=1")
    entry = _entry(_payload(page))
    assert entry is not None and entry["joins"]
    widest = max(entry["joins"], key=lambda join: abs(join["switch_shift_m"] or 0.0))
    _drawn(page)                              # the map is drawn, so VIEW is set for the hover
    point = json.loads(str(_context(page).eval(
        "(function () { const lap = LINES.laps[LINES.laps.length - 1];"
        f" const i = {widest['index']};"
        " const rect = document.getElementById('lineview').getBoundingClientRect();"
        " const scale = Math.min(944 / VIEW.w, 496 / VIEW.h);"
        " const ox = 10 + (960 - VIEW.w * scale) / 2, oy = 10 + (500 - VIEW.h * scale) / 2;"
        " return JSON.stringify({clientX: rect.left + (ox + (lap.x_m[i] - VIEW.x) * scale) / 980 *"
        " rect.width, clientY: rect.top + (oy + (lap.z_m[i] - VIEW.z) * scale) / 520 * rect.height});"
        " })()")))
    context = _context(page)
    context.eval("__fire(document.getElementById('lineview'), 'mousemove', %s);"
                 % json.dumps({"clientX": point["clientX"], "clientY": point["clientY"],
                               "target": None}))
    readout = str(context.eval("document.getElementById('lineinfo').textContent"))
    assert f"sector {widest['to_sector']} (" in readout, readout
    assert f"joined here to sector {widest['from_sector']}" in readout, readout
    assert " of " in readout, ("the hover does not say which drive the stretch was recorded in: "
                               + readout)
    if abs(widest["switch_shift_m"] or 0.0) >= 1.0:
        assert f"the line changes lap at {round(widest['switch_m'])} m" in readout, readout
        assert f"the time {'from' if widest['switch_shift_m'] > 0 else 'to'} " \
               f"{round(widest['d'])} m is still sector " in readout, readout
    # ... and on a spread's own point the hover says how far the drawing is from the lap's own line
    if entry["blend_off_m"]:
        index, away = entry["blend_off_m"][0]
        point = json.loads(str(_context(page).eval(
            "(function () { const lap = LINES.laps[LINES.laps.length - 1];"
            f" const i = {index};"
            " const rect = document.getElementById('lineview').getBoundingClientRect();"
            " const scale = Math.min(944 / VIEW.w, 496 / VIEW.h);"
            " const ox = 10 + (960 - VIEW.w * scale) / 2, oy = 10 + (500 - VIEW.h * scale) / 2;"
            " return JSON.stringify({clientX: rect.left + (ox + (lap.x_m[i] - VIEW.x) * scale) / 980"
            " * rect.width, clientY: rect.top + (oy + (lap.z_m[i] - VIEW.z) * scale) / 520 *"
            " rect.height});"
            " })()")))
        context.eval("__fire(document.getElementById('lineview'), 'mousemove', %s);"
                     % json.dumps({"clientX": point["clientX"], "clientY": point["clientY"],
                                   "target": None}))
        readout = str(context.eval("document.getElementById('lineinfo').textContent"))
        assert f"drawn {away:.1f} m from lap " in readout, readout
        assert "own line here" in readout, readout


@pytest.mark.parametrize("seam", ["close_seam", "corner_seam"])
def test_no_join_is_ringed_or_dashed_however_wide_it_is(seam, request, monkeypatch) -> None:
    """Zero rings and no dashed stretch, at a joint one metre apart and at a ten-metre one.

    v0.3.22 rang the two measured points of a join past `JOIN_VISIBLE_M` (2 m) and drew every join
    dashed. The rig's 2026-12-04 complaint was rings on joins a metre apart, when the number quoted
    was the dash's length; the driver's decision of 2026-12-03 removes the ring and the dash at every
    width, so both fixtures — one metre apart (`close_seam`) and wide (`corner_seam`) — must draw the
    same picture: one line, nothing marked on it.
    """
    base, screen, _other = request.getfixturevalue(seam)
    entry = overlay.build_line(_ideal(screen, base), screen,
                               folders=sessions.list_session_folders(base)).entry
    assert entry is not None and entry["joins"], "the fixture draws no join at all"
    widest = max(join["jump_m"] or 0.0 for join in entry["joins"])
    if seam == "close_seam":
        assert widest < 2.0, f"the close fixture's widest join is {widest:.1f} m"
    else:
        assert widest > 2.0, f"the wide fixture's widest join is {widest:.1f} m"
    client = _client(monkeypatch, base)
    page = _page(client, screen.name, "tab=lines&withideal=1")
    assert _entry(_payload(page)) is not None
    _one_continuous_line(page, entry)


def test_a_line_whose_lap_is_one_lap_has_no_join_and_is_drawn_as_before(one_lap_ideal,
                                                                      monkeypatch) -> None:
    """An ideal taken from a single lap has nothing to join: no join, no key, one piece."""
    base, quick, _slow = one_lap_ideal
    entry = overlay.build_line(_ideal(quick, base), quick,
                               folders=sessions.list_session_folders(base)).entry
    assert entry is not None, "the one-lap fixture draws nothing"
    assert entry["joins"] == [] and "breaks" not in entry
    client = _client(monkeypatch, base)
    page = _page(client, quick.name, "tab=lines&withideal=1")
    _one_continuous_line(page, entry)


@pytest.fixture()
def far_seam(tmp_path, monkeypatch):
    """Two native drives whose lines are **24 m** apart, so a join is wider than 20 m.

    The drivable rule refuses to splice two sectors that far apart (`analysis.drivable.join`,
    `JOIN_POS_M` = 20 m), so this fixture relaxes **that rule only** — the drawing must not depend on
    how wide a jump is: a payload built before the rule, a drive whose recordings moved, or the rig's
    own 19 m Sebring join can hand the page one. Nothing else is relaxed: the lanes, the bands, the
    conditions and the ideal are the `corner_seam` fixture's.
    """
    from analysis import drivable

    monkeypatch.setattr(drivable, "join", lambda previous, entry: drivable.Verdict(
        ok=True, why="the fixture's own 24 m jump (the real rule refuses it at 20 m)"))
    base = tmp_path / "sessions"
    base.mkdir()
    screen = _write(base, simulate(RING, laps=3, hz=20.0, **CORNER),
                    date_utc="2026-12-01T09:00:00Z")
    other = _write(base, simulate(RING, laps=3, hz=20.0, **STRAIGHT),
                   date_utc="2026-12-01T11:00:00Z")
    for number, metres in ((1, 0.0), (2, SPREAD_M), (3, -SPREAD_M)):
        _shift_lap(screen / "laps" / f"lap_{number:03d}.csv", metres)
    for number in (1, 2, 3):
        _shift_lap(other / "laps" / f"lap_{number:03d}.csv", 24.0)
    for folder in (screen, other):
        _conditions(folder, label="dry", temp_band="cold")
    _clear()
    return base, screen, other


def test_a_jump_over_twenty_metres_is_still_one_line_inside_the_band(far_seam,
                                                                    monkeypatch) -> None:
    """The acceptance's own case: a deliberate > 20 m jump still draws one continuous line, in band.

    Two things are promised of it. The page must draw **one** path with no ring and no dash, exactly
    as at a one-metre join. And the lane change must stay on the evidence: every sample of it inside
    the corridor the two drives' bands and the two laps' own positions measure — the corridor
    `core.ideal_joins` is allowed to use, and nothing wider — while every payload point is still
    inside the band of the drive that recorded that stretch.
    """
    base, screen, _other = far_seam
    folders = sessions.list_session_folders(base)
    entry = overlay.build_line(_ideal(screen, base), screen, folders=folders).entry
    assert entry is not None, "the fixture draws no line"
    widest = max((join["jump_m"] or 0.0) for join in entry["joins"])
    assert widest > 20.0, f"the fixture's widest join is {widest:.1f} m, not over 20 m"
    client = _client(monkeypatch, base)
    page = _page(client, screen.name, "tab=lines&withideal=1")
    assert _entry(_payload(page)) is not None
    _one_continuous_line(page, entry)
    # ... and the lane change is inside the corridor the two recordings measure, sample by sample
    screen_band = _band(screen)
    for join in entry["joins"]:
        if (join["jump_m"] or 0.0) <= 20.0:
            continue
        before, _ = overlay._load_trace(Path(join["from_folder"]), join["from_lap"])
        after, _ = overlay._load_trace(Path(join["to_folder"]), join["to_lap"])
        for point in join["path"][1:-1]:
            station = ideal_joins._nearest_station(screen_band, join["d"], point[0], point[1])
            assert station is not None, "a sample of the join is nowhere near the reference line"
            cell = ideal_joins.corridor(screen_band,
                                        [track_limits.band(Path(join["from_folder"])),
                                         track_limits.band(Path(join["to_folder"]))],
                                        [before, after], station)
            assert cell is not None
            offset = screen_band.offset(station, point[0], point[1])
            assert offset is not None
            assert cell[0] - 0.1 <= offset <= cell[1] + 0.1, (
                f"a sample of the {join['jump_m']:.0f} m join is {offset:.1f} m off the screen "
                f"drive's line, outside the {cell[0]:.1f}..{cell[1]:.1f} m corridor the two laps' "
                f"own positions and bands measure")
    # the drawn line's own points: each inside the band of the drive that recorded it. The **joins**
    # are left out of the screen-band check here on purpose: a lane change between two laps 24 m apart
    # is wider than either drive's band, and what bounds it is the corridor checked above.
    _points_inside_their_own_bands(entry)


# ------------------------------------------------------------------------------ 4. the real drives
def _row_of(entry: dict, sector: int) -> dict:
    return next(item for item in entry["sectors"] if item["sector"] == sector)


def _measured_at(entry: dict, sector: int, distance: float) -> tuple[float, float] | None:
    """The lap's own position at the payload's own distance — what the page drew before the clamp."""
    row = _row_of(entry, sector)
    trace, _reference = overlay._load_trace(Path(row["read_folder"]), int(row["lap"]))
    if trace is None:
        return None
    x, z = trace.at("x_m", float(distance)), trace.at("z_m", float(distance))
    return None if x is None or z is None else (float(x), float(z))


def _line_inside_its_own_bands(folder: Path, folders: list[Path] | None = None) -> None:
    """Every drawn point is inside the band of the drive that recorded that stretch.

    The ideal lap is spliced from several recordings, so the boundary is each stretch's own band —
    the on-road points of the drive that measured it — measured at the point's own distance, which is
    how the page measures one. G48 (2026-12-03) makes that a property of the payload rather than a
    hope: the drawn point is the lap's own row pulled back inside its band (`overlay._drawn_point`),
    and this checks three things about it:

    * the payload's point is **exactly** what the clamp answers for the lap's own row, so no point is
      left outside a band the clamp could have pulled it into;
    * the number of points the clamp moved is the number the entry records (`band_fixed`);
    * every point is inside its band to the page's own decimetre, except in a band cell narrower than
      a decimetre — a 2 m grid with one driven line on it — where no decimetre value can be inside
      and the 0.2 m allowance this test has always made is the answer.

    Why the clamp is not decoration, with the repository's numbers: the band is measured per cell from
    each lap's rows **on that lap's own distance axis**, smoothed over 16 m, so a measured point of a
    lap that is itself the evidence lands a decimetre or two outside the cell the page measures it
    against — 56 of Monza's 1492 points (up to 0.05 m) and 132 of the 16:03 Nordschleife line's 1149
    (up to 0.16 m, on a cell 0.86 m wide). The rig's failure is the same fault at a wider angle: a
    point at 8400 m on `2026-12-01_0503_…-2`, outside that drive's own band by more than the 0.2 m
    the test allows.
    """
    ideal = theory.theoretical_best(folder, folders=folders or same_track(folder))
    assert ideal is not None and ideal.trusted
    entry = overlay.build_line(ideal, folder, folders=folders or same_track(folder)).entry
    assert entry is not None
    _points_inside_their_own_bands(entry)
    # the joins' own (invented) samples: inside the band around the drive on screen. A join wider
    # than the two bands put together is drawn inside the *corridor* instead (the two bands and the
    # two measured lines, `core.ideal_joins`), which the >20 m test measures for itself.
    screen = track_limits.band(folder)
    assert screen is not None, "the drive on screen gives no band"
    for join in entry["joins"]:
        inside = ideal_joins.inside(screen, join["d"], join["path"])
        assert all(value is not False for value in inside[1:-1]), (
            f"join {join['from_sector']}->{join['to_sector']} of {folder.name} "
            f"leaves the band the drive on screen measures")


def _points_inside_their_own_bands(entry: dict) -> None:
    """Every point of the payload is inside the band of the drive that recorded that stretch.

    A point is measured where it **is**: `Band.station`, the station its own position is nearest to,
    which is also how `analysis.track_limits` files each lap's evidence and how `overlay._drawn_point`
    pulls a point back. Asking the band at the payload's own distance instead reads a point of another
    lap's distance axis against the wrong cell — 2.37 m wrong on the rig at 8 400 m — and that is the
    framing fault the driver asked to be fixed rather than answered with a clamp.

    The spread of a fallback join (`kind="blend"`) is the one stretch whose points are neither
    recording's own row: they lie between the two laps' lines by construction, so they are held to
    the corridor of both drives instead (`core.ideal_joins.corridor`), and counted as such.
    """
    bands: dict[str, object] = {}
    moved = 0
    unplaced = 0
    spread = {index for first, last in entry["blend_spans"] for index in range(first, last + 1)}
    blend_points = 0
    for index, (distance, x, z, sector) in enumerate(zip(entry["distance_m"], entry["x_m"],
                                                         entry["z_m"], entry["point_sector"])):
        row = _row_of(entry, sector)
        read = Path(row["read_folder"])
        if str(read) not in bands:
            bands[str(read)] = track_limits.band(read)
        band = bands[str(read)]
        assert band is not None, f"{read.name} gives no band"
        if index in spread:
            blend_points += 1
            continue
        station = band.station(float(distance), x, z, window_m=track_limits.BAND_SEARCH_M)
        if station is None:
            # A band is measured from a drive's laps, and a reference lap can lose rows (the 16:03-2
            # crash drive's do): there are stretches where this band knows **no position at all**. A
            # point that falls there is the lap's own measured row and there is nothing to place it
            # against — that is a hole in the evidence, not a fault of the line. The rig's 840 m
            # failure (16:03-2's ideal) is this: `Band.near` says the band has no position near it.
            assert not band.near(float(distance)), (
                f"{read.name}'s band has a position near {distance:.0f} m but cannot place the point")
            continue
        low, high = band.at(station)
        width = None if low is None or high is None else float(high) - float(low)
        allowance = 0.1 if (width is not None and width >= 0.3) else 0.2
        if not band.holds(float(distance), x, z, margin_m=allowance):
            # G48, v0.3.27: the band holds a point only at a station that can **reach** it
            # (`Band.speaks_for`). Where no station near the point can, the band is not evidence about
            # it — the point is the recording's own row, and the clamp must not have moved it. The rig
            # measured what happens when the two disagree: the Sebring line was pulled 43.76 m, 29
            # points by more than a decimetre, and the driver saw it leave both laps at T9's apex
            # (2026-12-05, step 8). Leaving the recording alone is the answer, so this counts them
            # (`unplaced` below) instead of failing on them — 8 of the repository's 1 742-point 11:34
            # line and 4 of 16:03-2's 1 713, of which the two at 16 000 m are an interpolation across
            # a 26.96 m hole in that lap's own rows.
            measured = _measured_at(entry, sector, distance)
            assert measured is not None, f"the lap under {distance:.0f} m has no position there"
            assert (x, z) == (round(measured[0], 1), round(measured[1], 1)), (
                f"the point at {distance:.1f} m was moved although no station of {read.name}'s band "
                f"can reach it")
            unplaced += 1
            continue
        measured = _measured_at(entry, sector, distance)
        assert measured is not None, f"the lap under {distance:.0f} m has no position there"
        assert (x, z) == overlay._drawn_point(band, float(distance), *measured), (
            f"the point at {distance:.1f} m is not the lap's own position as the band clamp draws "
            f"it: {x},{z} against {measured} clamped")
        if (round(measured[0], 1), round(measured[1], 1)) != (x, z):
            moved += 1
    assert bands, "the line was drawn from no recording at all"
    assert blend_points == entry["blend_points"], (
        f"{blend_points} payload points lie in a spread and the entry counts "
        f"{entry['blend_points']}")
    assert moved == entry["band_fixed"], (
        f"{moved} points of the payload differ from their own lap's row, the entry counts "
        f"{entry['band_fixed']}: the clamp is not one rule")
    # ... and the points no station can reach are the recording's own and stay a handful: a band that
    # could not place 1 % of a line would be a band measured against the wrong axis, not a clamp rule
    assert unplaced <= max(8, len(entry["x_m"]) // 100), (
        f"{unplaced} of {len(entry['x_m'])} drawn points are in no station's reach of the band")
    # ... and the clamp is a decimetre correction, never a redraw of the line. With the band measured
    # where each point really is (`analysis.track_limits._measure`), what is left for the clamp is the
    # payload's own decimetre rounding and the 0.1 m inset that keeps a rounded point inside the edge:
    # 0.16 m on the repository's 16:03 Nordschleife line, on a band cell 0.86 m wide. Anything wider
    # than a metre would mean the band and the line disagree about which station they are at.
    assert entry["band_shift_m"] <= 3.0, (
        f"the clamp moved a point {entry['band_shift_m']} m: the band and the line disagree about "
        f"where the lap is, which is `analysis.track_limits`'s frame and not the clamp's")
    # ... and it is a decimetre correction everywhere it is not covered by one of the two exceptions:
    # the points of a lap that is not in the band's evidence (the band is measured from the twelve
    # fastest laps, so a slower lap may be wider than it) and the stretch of a drive whose reference
    # lap lost rows (the 16:03-2 crash). At most a hundredth of the line, and the report quotes both.
    assert entry["band_wide"] <= max(4, len(entry["x_m"]) // 200), (
        f"the clamp moved {entry['band_wide']} of {len(entry['x_m'])} points by more than a "
        f"decimetre: the band and the line disagree about which station they are at")


@needs(MONZA, "the 28-lap Monza drive")
def test_the_real_monza_line_stays_inside_the_bands_it_was_measured_from() -> None:
    _line_inside_its_own_bands(require(MONZA, "the 28-lap Monza drive"))


@needs(MONZA, "the 28-lap Monza drive")
def test_the_real_monza_page_draws_one_line_with_nothing_marked_on_it(monkeypatch) -> None:
    """The acceptance, on a drive the driver drove: one `M`, no dash, no ring, on the served page.

    The synthetic fixtures can only show the rule; this is the picture the driver would see on the
    28-lap Monza drive — 20 joins, no hole in the line — so the ideal's path carries exactly one `M`,
    every join's lane change is `L` commands inside it, and the map has nothing dashed and no ring.
    """
    monza = require(MONZA, "the 28-lap Monza drive")
    folders = same_track(monza)
    ideal = theory.theoretical_best(monza, folders=folders)
    assert ideal is not None and ideal.trusted
    entry = overlay.build_line(ideal, monza, folders=folders).entry
    assert entry is not None and entry["joins"], "this drive's ideal line has no join to cross"
    assert len(entry["runs"]) == 1, "this drive's ideal line has a hole, so it has no single piece"
    client = _client(monkeypatch, monza.parent)
    page = _page(client, monza.name, "tab=lines&withideal=1")
    drawn = _drawn(page)
    assert drawn["dashed"] == [], "something on this drive's page is still drawn dashed"
    assert drawn["rings"] == 0, f"{drawn['rings']} rings are drawn on this drive's page"
    ideal_path = drawn["solid"][-1]
    assert ideal_path.count("M") == 1, (
        f"the ideal line of {monza.name} is drawn in {ideal_path.count('M')} pieces for "
        f"{len(entry['joins'])} joins")
    inner = sum(max(0, len(join["path"]) - 2) for join in entry["joins"])
    assert ideal_path.count("L") >= len(entry["x_m"]) - 1 + inner, (
        "the joins of this drive are drawn as straight hops, not as the lane changes measured for "
        "them")


@needs(NORD_1603, "the 16:03 Nordschleife drive")
def test_the_real_nordschleife_line_stays_inside_the_bands_it_was_measured_from() -> None:
    """The 25 km ideal lap is spliced across recordings: each stretch in its own band, joins too."""
    _line_inside_its_own_bands(require(NORD_1603, "the 16:03 Nordschleife drive"))


# --------------------------------------------------- 5. the number the page prints at a join (J3)
def _gap_at(join: dict) -> float | None:
    """How far apart the two laps were at the join's own distance, from the laps themselves.

    This is the quantity `analysis.drivable.join` bounds at `JOIN_POS_M`, asked of the same two
    recordings the join is drawn between: where the outgoing lap was at the boundary and where the
    incoming lap was at it.
    """
    from_trace, _a = overlay._load_trace(Path(join["from_folder"]), join["from_lap"])
    to_trace, _b = overlay._load_trace(Path(join["to_folder"]), join["to_lap"])
    distance = float(join["d"])
    out = [from_trace.at("x_m", distance), from_trace.at("z_m", distance),
           to_trace.at("x_m", distance), to_trace.at("z_m", distance)]
    if None in out:
        return None
    return math.hypot(float(out[0]) - float(out[2]), float(out[1]) - float(out[3]))


def test_the_label_at_a_join_is_the_gap_between_the_two_laps_not_the_drawn_stretch(
        corner_seam, monkeypatch) -> None:
    """J3: `jump_m` is the distance between the two laps at the join, never the join's own length.

    Rig 2026-12-04: the page said "the widest here is 22.7 m" where the two laps were under 1.9 m
    apart, and 37 of the Nordschleife's joins were quoted over 8 m. The number was the **drawn**
    join's length: the outgoing stretch's last point was dropped when the next sector began on the
    same decimetre, so the pen's move covered a whole decimated sample of the recorder's grid —
    one point every 17 m on the rig's 25 km lap — while the laps themselves meet.

    The recorder's grid is made coarse here on purpose (`charts.DISTANCE_POINTS`: 40 points over this
    4.3 km ring instead of 1,500), which is exactly the rig's condition; the fixture's two drives are
    3.5 m apart. Before J3 that quoted 46.7 m; the two laps are 3.5 m apart, and that is the number
    the hover is built from.
    """
    base, screen, _other = corner_seam
    folders = sessions.list_session_folders(base)
    for points in (1500, 40):
        monkeypatch.setattr(charts, "DISTANCE_POINTS", points)
        _clear()
        entry = overlay.build_line(_ideal(screen, base), screen, folders=folders).entry
        assert entry is not None and entry["joins"]
        step = entry["distance_m"][1] - entry["distance_m"][0]
        for join in entry["joins"]:
            assert join["jump_m"] == join["chord_m"], \
                "the number the page quotes is not the distance between the two laps' points"
            gap = _gap_at(join)
            assert gap is not None
            assert join["jump_m"] == pytest.approx(gap, abs=0.2), (
                f"join {join['from_sector']}->{join['to_sector']} is quoted "
                f"{join['jump_m']} m apart, the two laps are {gap:.2f} m apart")
        assert max(join["jump_m"] for join in entry["joins"]) <= 4.0
        if points == 40:
            # the fixture only means something while the recorder's grid is coarser than the gap
            assert step >= 20.0, f"the recorder's grid is {step:.1f} m, not the rig's coarse one"
    # ...and the two numbers are never used for each other: `jump_m` is how far apart the two laps
    # are at the boundary, and the pen's own move at the switch (`path_m`, `step_side_m`) is what the
    # line does — which, since the switch happens where the two lines meet, is the smaller of the two
    widest_gap = max(join["jump_m"] for join in entry["joins"])
    assert widest_gap > 2.0, "the fixture's widest gap is under two metres"
    assert max(join["step_side_m"] or 0.0 for join in entry["joins"]) < 0.5 * widest_gap, \
        "the pen still moves across the road by as much as the two laps are apart"


def test_a_join_one_and_a_half_metres_wide_is_labelled_one_and_a_half(corner_seam) -> None:
    """J3's unit case, with no drive in it: a 1.5 m gap and a longer lane change.

    `core.ideal_joins.geometry` is handed the two laps' own points at a join 1.5 m apart and the
    directions they were travelling in. The line it answers with leaves along those directions and
    arrives along them, so it bows along the track and is longer than 1.5 m — and the number the page
    quotes for a join is the distance between the two measured points (`chord_m`, stored as
    `jump_m`), which is 1.5 m. Nothing in `geometry()` decides what is drawn where: the two measured
    ends come in and go out unmoved, and there is no ring, no threshold and no dash to decide.
    """
    _base, screen, _other = corner_seam
    band = _band(screen)
    distance = next(d for d in band.grid[200:] if _turn(band, d, window=8.0) > 20.0)
    left = band.point(distance, -0.75)
    right = band.point(distance, 0.75)
    assert left is not None and right is not None
    track = band.angle(distance)
    tangent = (math.cos(track), math.sin(track))
    join = ideal_joins.geometry(distance, left, right, tangent, tangent,
                               bands=[band], traces=[])
    assert join["chord_m"] == pytest.approx(1.5, abs=0.05), join["chord_m"]
    assert join["path_m"] > join["chord_m"], \
        "the drawn join is the straight chord, so this test tells the two numbers apart for nothing"
    assert join["path"][0] == [round(left[0], 2), round(left[1], 2)]
    assert join["path"][-1] == [round(right[0], 2), round(right[1], 2)]
    assert set(join) == {"path", "chord_m", "path_m", "clamped", "corridor", "banded", "straight"}, \
        "geometry() grew an answer about what to draw (a ring, a dash) that the page no longer has"


#: What the widest join of each real drive's ideal lap was when this test was written, in metres —
#: **a pool measurement, not a rule.**
#:
#: The rig's 2026-12-07 run, `test_g48_join_shape.py:991`: *"the widest join of
#: 2026-11-29_1603…-2 is quoted 4.37 m; assert 4.37 <= 3.5"*, and nothing in this tree had changed.
#: The rig's pool had gained a **7:15.037 PB drive** that evening. The ideal lap is the best
#: micro-sector of **every** lap on that car and track (`theory.theoretical_best` over
#: `real_drives.same_track`), so one more drive changes which two laps meet at a switch — and the
#: distance between two different laps' lines through the same corner is the answer this test quotes.
#: 4.37 m is the pool's number, and the two laps really are 4.37 m apart there: the per-join assertion
#: below measures exactly that and passes.
#:
#: So a widest join is used the way `real_drives.pinned` uses a lap count (the driver's rule, rig
#: 2026-12-07 item 4d): a drive whose widest join is **wider** than the number below is a **skip that
#: names both numbers**, and a drive that is narrower passes. What this test exists for — a join
#: quoted as the *drawn stretch* instead of the gap between the laps (v0.3.21 said 22.7 m where the
#: laps were 1.9 m apart) — is `jump_m == chord_m` and `jump_m ≈ the measured gap`, and neither of
#: those can be moved by a pool: they are the same two numbers by construction or the page is wrong.
#: A line that *steps sideways* at a join is `tests/test_g48_joins_step.py`'s kink rule (0.3 m, hard,
#: on every family this machine has), and a join the line cannot drive is `tests/test_g48_drivable.py`'s
#: `drivable.join`. Neither is a measurement of how far apart two laps run.
WIDEST_JOIN_WRITTEN_ON_M = {"the 16:03 Nordschleife drive": 3.5, "the 28-lap Monza drive": 4.0}


def _joins_quote_the_gap(folder: Path, written_on_m: float) -> None:
    """Every join of `folder`'s ideal line quotes the two laps' own distance at that join.

    The ideal lap is built over the pool `real_drives.same_track` gives — every lap on that car, track
    and layout — so the answer is a fact about **this machine's pool** wherever it is a number, and a
    fact about the *code* wherever it is a relation. The relations are asserted (they are what a
    regression breaks); the widest join, which is a pool number, is compared with what the test was
    written on and **skips with both numbers** when the pool has moved (see
    `WIDEST_JOIN_WRITTEN_ON_M` for the rig's 4.37 m).
    """
    folders = same_track(folder)
    ideal = theory.theoretical_best(folder, folders=folders)
    assert ideal is not None and ideal.trusted
    entry = overlay.build_line(ideal, folder, folders=folders).entry
    assert entry is not None and entry["joins"], "this drive's ideal line has no joins"
    for join in entry["joins"]:
        gap = _gap_at(join)
        assert gap is not None, "a join of one lap against a recording with no x/z"
        assert join["jump_m"] == join["chord_m"], (
            f"join {join['from_sector']}->{join['to_sector']} quotes jump_m {join['jump_m']} and "
            f"chord_m {join['chord_m']}: two names for one measured distance, or the page has two "
            f"numbers")
        assert join["jump_m"] == pytest.approx(gap, abs=0.2), (
            f"join {join['from_sector']} (lap {join['from_lap']}) -> {join['to_sector']} "
            f"(lap {join['to_lap']}) at {join['d']:.0f} m is quoted {join['jump_m']} m apart, "
            f"the two laps are {gap:.2f} m apart")
    widest = max(join["jump_m"] for join in entry["joins"])
    if widest > written_on_m:
        pytest.skip(
            f"the widest join of {folder.name} is quoted {widest:.2f} m, and the two laps really are "
            f"that far apart at it (every join above was measured against the laps' own points): this "
            f"test was written on {written_on_m:.2f} m, and the pool is what moved — {len(folders)} "
            f"folders on this car and track on this machine, and a pool is not a rule (rig "
            f"2026-12-07: 4.37 m after the rig gained a 7:15.037 PB drive, every join correct)")


@needs(NORD_1603, "the 16:03 Nordschleife drive")
def test_the_real_nordschleife_joins_are_quoted_as_the_gap_between_the_laps() -> None:
    """The rig's 22.7 m: the laps met 1.9 m apart, because the number was the dash.

    Measured on the 16:03 drive's own ideal lap here: every join is the two laps' own distance at that
    join, and not one of them is the drawn stretch (v0.3.21 quoted 14 of them over 8 m and the widest
    at 20.2 m). The *width* of the widest join is the pool's number and is compared with what this
    test was written on — see `WIDEST_JOIN_WRITTEN_ON_M`, which is the rig's 4.37 m.
    """
    _joins_quote_the_gap(require(NORD_1603, "the 16:03 Nordschleife drive"),
                         WIDEST_JOIN_WRITTEN_ON_M["the 16:03 Nordschleife drive"])


@needs(MONZA, "the 28-lap Monza drive")
def test_the_real_monza_joins_are_quoted_as_the_gap_between_the_laps() -> None:
    """3.4 m at the first chicane's exit, and no join quoted wider than the laps really are."""
    _joins_quote_the_gap(require(MONZA, "the 28-lap Monza drive"),
                         WIDEST_JOIN_WRITTEN_ON_M["the 28-lap Monza drive"])


# ------------------------------------------------------------------------------------------------
# G48, the second half: the angle at a crossing (rig 2026-12-04)
# ------------------------------------------------------------------------------------------------

def test_the_pool_numbers_this_file_measures_are_read_from_one_register() -> None:
    """The register is the only place a pool's own number is written down (rig 2026-12-07, item 4d).

    Two things this keeps true, both of them the rig's own failure: every entry is a positive number of
    metres **and** every call site reads its reference from the register instead of writing a literal
    beside a drive. v0.3.30's `assert widest <= 3.5` was one line and looked like a rule; the next
    drive the rig recorded turned it into a red suite with nothing wrong in the code. Read statically,
    so a future call site cannot quietly reintroduce the literal.
    """
    assert WIDEST_JOIN_WRITTEN_ON_M, "the register is empty"
    for what, metres in WIDEST_JOIN_WRITTEN_ON_M.items():
        assert isinstance(metres, float) and metres > 0.0, (what, metres)
        assert metres < 8.0, (
            f"{what}: {metres} m is not a reference this test was written on — a join that wide on a "
            f"real drive is a finding to look at, not a number to pin")
    source = Path(__file__).read_text(encoding="utf-8")
    calls = [node for node in ast.walk(ast.parse(source))
             if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
             and node.func.id == "_joins_quote_the_gap"]
    assert calls, "the helper is not called: this check would be vacuous"
    for call in calls:
        assert len(call.args) == 2, (
            f"line {call.lineno}: `_joins_quote_the_gap` takes the drive and its reference")
        second = ast.unparse(call.args[1])
        assert second.startswith("WIDEST_JOIN_WRITTEN_ON_M["), (
            f"line {call.lineno}: the widest join is compared with {second!r}, a literal beside a "
            f"real drive — take it from WIDEST_JOIN_WRITTEN_ON_M (a pool is not a rule)")


def test_every_join_states_the_angle_the_drawn_line_turns_through() -> None:
    """A crossing has no step, but it has an **angle** — and the rule applies to it (G48).

    The rig measured the v0.3.24 line turning 6.2° at 2 971 m on the Nordschleife where the laps turn
    3.4–6.4° over 30 m, and 5.4° at Sebring's 3 950 m where they turn 0.1–3.4° — a kink on a straight —
    while `rule_met` was only ever computed for a blend. So every join now carries the angle it turns
    through (`join_angle_deg`) and a crossing is held to the same rule as a spread.
    """
    folder = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
    if not Path(folder).is_dir():
        # `real_drives.drive` answers the path a drive *would* have when this machine has none of the
        # copies, so the skip has to ask the folder, not `None` (this test errored in every checkout
        # without the 16:03 drive — the specification's "a fixture that raises is worse than a skip")
        pytest.skip(f"the 16:03 Nordschleife drive is not in this checkout ({folder} is absent)")
    folders = same_track(folder)
    ideal = theory.theoretical_best(folder, folders=folders)
    entry = overlay.build_line(ideal, folder, folders=folders).entry
    joins = entry["joins"]
    assert joins, "this drive has joins to measure"
    for join in joins:
        assert "join_angle_deg" in join, join
    crossings = [join for join in joins if join.get("switch_kind") == "cross"]
    assert crossings, "the ideal line switches at a crossing on this drive"
    for join in crossings:
        assert join["join_angle_deg"] is not None, join
        assert isinstance(join["rule_met"], bool), join
        # a crossing that keeps the rule never bends more than the road does there — the two numbers
        # are read over the same run (`CROSSING_SPAN_M`, 10 m) and the allowance is the rule's own
        # (`CROSSING_ALLOWANCE_DEG`: the recorder's jitter, or a kink the page cannot draw as a
        # corner). G48, rig 2026-12-05: judging a 10 m kink against a 30 m bend is how Sebring T9's
        # visible corner was accepted in the first place.
        if join["rule_met"]:
            assert (join["join_angle_deg"]
                    <= join["source_turn_deg"] + ideal_joins.CROSSING_ALLOWANCE_DEG + 0.01), join
        assert join["rule_note"] is None or join["rule_met"] is False, join
        if join["rule_met"] is False:
            # a refusal is named, in the server's own words (the rig's "refuse it, named")
            assert join["rule_note"], join


def test_the_crossing_angle_is_the_difference_between_the_two_laps_directions() -> None:
    """`core.ideal_joins.crossing_angles`: 90° of crossing reads as 90°, and 0° as 0°.

    Two synthetic lines through the same point — one running +x, one running +x with a lateral offset
    that shrinks to nothing at the station — and the angle between them is what the function says.
    """
    class Line:
        def __init__(self, points):
            self.s = [p[0] for p in points]
            self.xy = points

        def at(self, name, distance):
            x = _linear(self.s, [p[1] for p in self.xy], float(distance))
            z = _linear(self.s, [p[2] for p in self.xy], float(distance))
            return {"x_m": x, "z_m": z}[name]

    def _linear(xs, ys, x):
        for (x0, y0), (x1, y1) in zip(zip(xs, ys), zip(xs[1:], ys[1:])):
            if x0 <= x <= x1:
                w = 0.0 if x1 == x0 else (x - x0) / (x1 - x0)
                return y0 * (1 - w) + y1 * w
        return ys[-1]

    straight = Line([(0, 0.0, 0.0), (100, 100.0, 0.0)])
    parallel = Line([(0, 0.0, 2.0), (100, 100.0, 2.0)])
    angle, road = ideal_joins.crossing_angles(straight, parallel, 50.0)
    assert angle == pytest.approx(0.0, abs=0.1) and road == pytest.approx(0.0, abs=0.1)

    across = Line([(0, 0.0, -50.0), (100, 0.0, 50.0)])     # 90° to the first at 50 m
    angle, road = ideal_joins.crossing_angles(straight, across, 50.0)
    assert angle == pytest.approx(90.0, abs=1.0), angle
    assert road == pytest.approx(0.0, abs=0.1), road
