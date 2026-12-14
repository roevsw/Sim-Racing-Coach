"""G48 — where two stretches of the ideal lap meet, the join follows the track.

The ideal lap is a splice: sector 14 from one lap, sector 15 from another. The two sectors are
contiguous, so the pen has to move from the outgoing stretch's last drawn point to the incoming
stretch's first — at the rig's Sebring T9 about twelve metres along the track and 23 m across it, in a
corner. v0.3.20 drew that move as a straight dashed chord, and the driver rejected it (2026-12-03):
*"this is a corner and all the other laps it is a smooth one … it does not follow track shape nor the
other laps' corner transition and smoothness."* A straight chord across a corner is tarmac nobody
drove.

What a join must be instead — the driver's decision of 2026-12-03, *"a straight is drawn straight"*:

* **it changes lap where the two laps' lines meet**, not at the 200 m boundary — and *meet* is a
  question about the two recordings' **positions**, not their left/right offsets. The rig settled that
  on 2026-12-06: on Sebring the drawn ideal jumped 43.6 m in one step at T9 (2 815.1 -> 2 815.6 m) and
  every join still said `rule_met: true`, because on a hairpin's two parallel legs the lateral offsets
  agree at every station while the cars are 24 m apart. So `switch()` looks for the station where
  `meeting()` puts the two laps' own positions within `MEET_MAX_M` (3 m), naming **both** stations of
  the pair — the outgoing lap's and the incoming lap's, which differ by the two axes' disagreement
  where a hairpin makes them differ — and bisects a crossing to 5 cm. Where nothing meets in the
  reach, the join is **refused and named** (`rule_met: false`, `meeting_note`) rather than drawn as a
  step, and the residual is spread over the shortest run that passes the driver's direction rule
  (2026-12-04: *"spreading the residual is still a sideways drift; it is allowed only if the line's
  direction through the join changes no more than the source laps' own direction does over the same
  few metres"*). The time is still the sectors': only the drawn switch point moves — and the payload's
  `distance_m` steps by the axis disagreement there, which is the truth about two recordings — and the
  hover says where it moved to and how far the drawn line is from the source lap's own line.
* **where nothing measured the window** — no band at all, so the two lines cannot be compared —
  `geometry()` is the fallback: the line leaves the outgoing stretch along the direction that lap was
  actually travelling when it got there and arrives along the incoming lap's, a cubic Hermite that
  bulges forwards along the track rather than cutting across the corner.
* **it stays inside the track limits.** At every sampled metre of the join the point is measured
  against one reference frame and pulled back inside the corridor the driver's own evidence proves:
  `analysis.track_limits.band` of the folder each side was recorded in (the on-road points of every
  lap of that drive), widened by the two laps' own positions at that distance — both are tarmac the
  driver drove. The evidence of *both* sides is used, because a band measured from one drive alone
  knows nothing of the other drive's line: on the development Monza drive the band is 2.6 m wide and at
  Nordschleife 16:03 1.7 m, while two joining sectors can be up to 20 m apart. The union is still
  measured, never guessed: it is the corridor the two recordings together prove is drivable.
* **a cell with no evidence is not open.** A `(None, None)` band cell (or a band this drive does not
  have) widens nothing; only the two laps' own points count there. A band cell of zero width is one
  driven line, not a corridor, and is not treated as a wall either: it says where a car went, not how
  wide the track is.

The join is not a driven line, and it is no longer marked as one either: the driver's decision of
2026-12-03 (the release after v0.3.22) is that *"the ideal line has to be a continuous line. this is
like the line breaks which makes zero sense"*, so this module's polyline is drawn **inside the ideal's
own solid path** — `core.serve_tabs` appends its samples where `join.index` says — with no dashed
stretch, no ring and no dot. What a join still owes is the shape and the evidence: it follows the
track's shape and stays inside the corridor the bands measure, and the page's hover still names the
two stretches it meets. The points the two stretches end and start on are never moved by `geometry()`
— they are the measured laps' own — so the ticks, the provenance and the Report's time are untouched.

This module decides no placement and renders nothing: `core.ideal_overlay` hands it the two measured
points, the two traces they come from and the two bands, and gets back the polyline to draw.
"""

from __future__ import annotations

import bisect
import math
from typing import Any, Iterable, Sequence

import numpy as np

from analysis.track_limits import Band

#: How far either side of a join its corridor is read, in metres. A join is a lane change: it is local,
#: and a point a long way along the track is not evidence about this one. Wide enough that a sector's
#: last drawn point (up to one decimated step back) still finds its own station on the reference line.
WINDOW_M = 25.0

#: Samples along the join: at most this far apart, within these bounds.
SAMPLE_M = 0.3
MIN_POINTS = 16
MAX_POINTS = 32

#: Two measured points closer than this are the same place: no join is drawn between them.
STRAIGHT_M = 0.05

#: The track's own direction turning less than this across the join is a straight: there the join is
#: the straight segment between the two measured points, which is the one place a straight join is
#: allowed (the driver's rule), and the one place it is also the honest shortest line.
STRAIGHT_TURN_DEG = 3.0

#: A corridor cell narrower than this is one driven line, not a width: it is not used as a wall.
MIN_CORRIDOR_M = 0.02

#: The correction is faded out over this fraction of the join at each end, so the join stays attached
#: to the two measured points it bridges even when one of them is at the edge of the evidence.
FADE = 0.25

#: How many of the clamp's passes fade the correction. The passes after them are the safety net: a
#: sample the fade still leaves outside the corridor is put on it, because nothing this module invents
#: may lie outside the evidence. Without it the near end of a join stayed a few millimetres outside —
#: the band is a 2 m grid smoothed over 16 m, so it is itself narrower than the recordings by about
#: that much (the 16:03 drive's own position at 5 600 m is 7 mm outside its own band there).
FADE_PASSES = 3


# ---------------------------------------------------------------------------------------- directions
def unit(dx: float, dz: float) -> tuple[float, float] | None:
    """`(dx, dz)` scaled to length one, or `None` when it has no direction at all."""
    length = math.hypot(float(dx), float(dz))
    if not length or not math.isfinite(length):
        return None
    return (float(dx) / length, float(dz) / length)


def direction(trace: Any, distance: float, *, step_m: float = 4.0, forward: bool = True
              ) -> tuple[float, float] | None:
    """The direction `trace` was travelling at `distance`, from its own two points either side.

    `forward=True` is the direction **into** the stretch that starts at `distance` (the incoming lap's
    first metres); `forward=False` is the direction the outgoing lap was travelling when it reached
    `distance`. A few metres of the lap's own row-by-row line, never a fitted curve: the tangent the
    driver's own recording has there. `None` when the lap carries no position at either side.
    """
    x = trace.at("x_m", float(distance))
    z = trace.at("z_m", float(distance))
    if x is None or z is None:
        return None
    for step in (step_m, step_m / 2.0, step_m * 3.0):
        other = float(distance) + (step if forward else -step)
        ox = trace.at("x_m", other)
        oz = trace.at("z_m", other)
        if ox is None or oz is None:
            continue
        found = unit((ox - x) if forward else (x - ox), (oz - z) if forward else (z - oz))
        if found is not None:
            return found
    return None


# ------------------------------------------------------------------------------------ where to switch
#: How far either side of a sector's boundary the switch is searched for, in order: the near window
#: first, then each widening, up to two 200 m sectors. The drawn line may move off the boundary — the
#: hover says where, and that the time is still the sector's — and widening is what keeps the switch
#: **at a crossing** on a long straight, where the two laps run parallel for a kilometre and only meet
#: at the corner at its end. A draw that leaves the switch in the middle of the parallel stretch has
#: to move sideways to get from one line to the other, which is the lane change the driver rejected
#: (2026-12-04: a spread is allowed only if it bends no more than the road does over the same run).
SWITCH_WINDOW_M = 50.0
SWITCH_WIDEN_M = 100.0
SWITCH_STAGES_M = (200.0, 400.0, 800.0, 1_600.0)

#: The start/finish line is where **every** lap's line meets by construction — they all cross the
#: same line — so a search that reaches it finds a "crossing" that is not a join between two
#: stretches, and switching there draws a whole lap from one recording (Monza's 400 m boundary found
#: the line at 3.8 m). The search keeps this far clear of both ends of the circuit unless the
#: boundary itself is inside that band.
START_GUARD_M = 50.0

#: The switch is searched at this resolution along the road, then bisected to `SWITCH_FINE_M`.
SWITCH_STEP_M = 2.0
SWITCH_FINE_M = 0.05

#: Two laps' lines closer than this where the line changes are the same line: the switch is a
#: crossing, and the pen moves by the decimetre the payload is drawn at.
SWITCH_TOL_M = 0.2

#: The fallback's spread: never shorter than this (a shorter one is a step, not a line), never longer
#: than one 200 m sector — two spreads on neighbouring boundaries then just meet and never overlap —
#: and searched from the short end.
BLEND_MIN_M = 20.0
BLEND_MAX_M = 200.0
BLEND_STEP_M = 10.0

#: How much the drawn line turns where it changes lap, and how much the road itself turns there (G48,
#: rig 2026-12-04). The angle is read from each lap's own direction over this many metres either side of
#: the switch, so the two chords it is taken from span `CROSSING_SPAN_M` of road.
ANGLE_STEP_M = 5.0

#: The run the road's own turn is read over when a crossing is judged: **the same run the crossing's
#: own angle is measured over**, `2 * ANGLE_STEP_M`. That is the whole of G48's 2026-12-05 finding, and
#: the rig put the question itself — "the road's own turn over the window the code measures must be at
#: least 15.5° — is the window or the measure right?" Neither of the two numbers was wrong; they were
#: read over different runs, so a 10 m kink was being excused by a 30 m bend. Sebring T9 turns 15.5° at
#: 2 764.7 m in a bend that turns 15.5° over 30 m — the whole corner, concentrated in one point, which
#: is exactly the "visible corner point in the middle of the bend" the rig saw. Over the 10 m the
#: angle is measured across, that bend turns about 5.2°, so the join bends 10° more than the road does
#: and is not the same kind of line. A constant is not needed to prefer the smaller number to the
#: larger; it is needed because the window must be stated once, where the angle is stated.
CROSSING_SPAN_M = 2.0 * ANGLE_STEP_M

#: The 30 m the rig quoted its own measure over ("the laps turn 3.4–6.4° over 30 m"). It is no longer
#: what a join is judged by (`CROSSING_SPAN_M` is), but the payload still reports it: the rig compares
#: its own number with ours, and the two must be the same run for the comparison to mean anything.
ROAD_SPAN_M = 30.0

#: What is left of the direction bound for the reader of the page. The jitter of a heading taken from a
#: 25 Hz recording at 200 km/h is this much, so a dead straight — where the road's own turn over the
#: run is 0.0° — is not refused for nothing.
DIRECTION_FLOOR_DEG = 0.25

#: The angle a join may turn through that the page cannot draw as a corner (G48, 2026-12-05). Above the
#: road's own turn over `CROSSING_SPAN_M`, a kink of this size moves the drawn line by
#: `20 m * tan(2°) = 0.7 m` across a 20 m drawn step — less than the band's own 2 m cell and less than
#: the offsets the page already draws through the decimation — so it is not worth moving the switch
#: (and a long stretch of the wrong lap) to remove. Refusing is for kinks that *are* visible: Sebring
#: T9's 15.5° against a road that turns 5.2° is over this by 8°.
KINK_ALLOWANCE_DEG = 2.0

#: What a join is allowed over the road's own turn: whichever of the recorder's jitter and the
#: invisible kink is larger. Named once, so `switch()`, its payload and the page's hover cannot drift.
CROSSING_ALLOWANCE_DEG = max(DIRECTION_FLOOR_DEG, KINK_ALLOWANCE_DEG)

#: When every crossing in the reach bends more than the road, how much worse than the least-bad one a
#: crossing may be and still be preferred for being nearer the boundary, in degrees. A switch is where
#: the drawn line changes lap, and moving it draws another lap's line: half a degree is not worth three
#: hundred metres (the T9 shape has a meeting 1 371 m away that is 0.1° better than the one at 2 765 m).
FALLBACK_EXCESS_TOL_DEG = 1.0

#: The largest angle a smoothstep spread of `residual` over `length` puts between the drawn line and
#: the road: the weight's steepest slope is 1.5/length of the interval.
_SMOOTHSTEP_PEAK = 1.5


def crossing_angles(before: Any, after: Any, station: float, *,
                    span_m: float = CROSSING_SPAN_M) -> tuple[float | None, float | None]:
    """`(the angle the drawn line turns through, the road's own turn)` at a switch, both in degrees.

    A crossing takes the step out of a join but not the **corner**: two laps' lines meet at an angle, so
    the pen changes direction by that angle at one point. The driver's rule — through a join the line
    bends no more than the road does — applies to a crossing too (rig 2026-12-04: 6.2° at 2 971 m on the
    Nordschleife where the laps turn only 3.4–6.4° over 30 m; 5.4° at Sebring's 3 950 m where they turn
    0.1–3.4°, a kink on a straight).

    The angle is the difference between the two laps' own directions at `station` (over `ANGLE_STEP_M`
    each side, forward for the incoming lap and backward for the outgoing one); the road's turn is the
    larger of the two laps' own direction changes over `span_m` around it — by default the very run the
    angle was taken across (`CROSSING_SPAN_M`), because a kink measured over 10 m may only be excused by
    what the road does over the same 10 m (G48, rig 2026-12-05: a 30 m window excused Sebring T9).
    `None` where either lap carries no position there.
    """
    one = direction(before, float(station), step_m=ANGLE_STEP_M, forward=False)
    two = direction(after, float(station), step_m=ANGLE_STEP_M, forward=True)
    if one is None or two is None:
        return None, None
    angle = abs(math.degrees(math.atan2(one[0] * two[1] - one[1] * two[0],
                                        one[0] * two[0] + one[1] * two[1])))
    road = road_turn(before, after, float(station), span_m)
    return angle, road


def road_turn(before: Any, after: Any, station: float, span_m: float) -> float:
    """How far the road itself turns across `station`, over `span_m` of each lap, degrees."""
    return max(_turn_deg(before, float(station), float(span_m)),
               _turn_deg(after, float(station), float(span_m)))


def crossing_note(angle: float | None, road: float | None, reach_m: float, *,
                  found_any: bool) -> str:
    """Why a crossing does not meet the driver's rule, in the words the page's hover uses (G48).

    The rig asked for a refusal to be **named** (2026-12-05: "either find a better crossing (same
    direction) or refuse it (`rule_met: false`, named)"), so the sentence carries the three numbers the
    decision was made from: the angle the join turns through, the road's own turn over the same run, and
    how far the search for a better crossing went. No number here is invented — all three are in the
    payload beside it.
    """
    if angle is None or road is None:
        return ("the two laps have no position here to measure the angle of the join against the road")
    over = angle - road
    head = (f"the join turns {angle:.1f}° there where the road turns {road:.1f}° over the same "
            f"{CROSSING_SPAN_M:.0f} m, {over:.1f}° more")
    if found_any:
        return head + f", and no crossing within {reach_m:.0f} m runs in the same direction"
    return head + f", and the two laps never cross within {reach_m:.0f} m"


def blend_note(residual_m: float, drift: float, turn: float, run_m: float) -> str:
    """Why a spread does not meet the driver's rule, in the page's words (G48, 2026-12-05)."""
    return (f"the drawn line is {abs(residual_m):.1f} m from both laps there, {drift:.1f}° off the "
            f"road over the {run_m:.0f} m it spreads it, where the road turns {turn:.1f}°")


def kink_note(angle: float | None, road: float | None) -> str | None:
    """What let a crossing that **passes** turn more than the road: the floor, named (G48, v0.3.27).

    The rig's 2026-12-05 check found three Sebring joins that turn more than the road and pass — 2 077 m
    5.0° against 4.1°, 5 597 m 2.0° against 1.0°, 5 636 m 2.5° against 0.96° — and asked whether the
    rule has a floor. It has one: `KINK_ALLOWANCE_DEG`, because a kink of 2° moves the drawn line
    `20 m * tan(2°) = 0.7 m` across a 20 m drawn step, less than the band's own 2 m cell. A floor is a
    decision, so the page prints it in the hover exactly when it is what let a join pass — the excess
    over the road's own turn is past the recorder's jitter (`DIRECTION_FLOOR_DEG`, not a decision) and
    inside the allowance. A crossing that turns no more than the road needs no sentence, and one past
    the allowance is refused and named by `crossing_note` instead.
    """
    if angle is None or road is None:
        return None
    over = float(angle) - float(road)
    if over <= DIRECTION_FLOOR_DEG or over > KINK_ALLOWANCE_DEG:
        return None
    return (f"that is {over:.1f}° more than the road, inside the {KINK_ALLOWANCE_DEG:.1f}° a join may "
            f"turn past the road's own bend")


def _heading(trace: Any, distance: float, *, step_m: float = 4.0) -> float | None:
    """The direction `trace` is travelling at `distance`, radians, or `None` without two positions."""
    x = trace.at("x_m", float(distance))
    z = trace.at("z_m", float(distance))
    other = trace.at("x_m", float(distance) + step_m)
    other_z = trace.at("z_m", float(distance) + step_m)
    back = trace.at("x_m", float(distance) - step_m)
    back_z = trace.at("z_m", float(distance) - step_m)
    if None in (x, z):
        return None
    ahead = None if None in (other, other_z) else math.atan2(other_z - z, other - x)
    behind = None if None in (back, back_z) else math.atan2(z - back_z, x - back)
    if ahead is None and behind is None:
        return None
    if ahead is None:
        return behind
    if behind is None:
        return ahead
    # the two are the same heading wrapped; average them on the circle
    return math.atan2(math.sin(ahead) + math.sin(behind), math.cos(ahead) + math.cos(behind))


def _turn_deg(trace: Any, distance: float, length: float) -> float:
    """How far `trace`'s own direction turns across `distance ± length/2`, degrees (0 when unknown)."""
    before = _heading(trace, float(distance) - float(length) / 2.0)
    after = _heading(trace, float(distance) + float(length) / 2.0)
    if before is None or after is None:
        return 0.0
    return abs(math.degrees((after - before + math.pi) % (2 * math.pi) - math.pi))


def drift_deg(residual_m: float, length_m: float) -> float:
    """The largest angle a smoothstep spread of `residual_m` over `length_m` makes with the road."""
    if length_m <= 0.0:
        return 90.0
    return math.degrees(math.atan(_SMOOTHSTEP_PEAK * abs(float(residual_m)) / float(length_m)))


# LOCAL FIX L86 (the driver, 2026-12-12: "use quintic and only if it fails ... switch to cubic for that
# section of join"). A spread is drawn with the quintic `6t^5 - 15t^4 + 10t^3` where it passes the rule
# (its bend, too, starts and ends at zero — the way steering is wound on and off), and with the cubic
# smoothstep above only where the quintic does not pass over the same run. The quintic's steepest slope
# is 15/8 of the interval against the cubic's 3/2, so it needs a 25 % longer run for the same angle.
_SMOOTHERSTEP_PEAK = 1.875


def drift_deg_quintic(residual_m: float, length_m: float) -> float:
    """The largest angle a quintic (smootherstep) spread of `residual_m` over `length_m` makes."""
    if length_m <= 0.0:
        return 90.0
    return math.degrees(math.atan(_SMOOTHERSTEP_PEAK * abs(float(residual_m)) / float(length_m)))


#: How far along a lap's own axis its distance for a place is searched: two lines of a 25 km lap are
#: up to about nine metres apart in their own lengths by the far end (`analysis.track_limits`), and
#: the corner fixture's sideways-shifted ring is 0.5 % longer, i.e. fifteen metres at 3 km.
AXIS_WINDOW_M = 25.0


def nearest_distance(trace: Any, distance: float, x: float, z: float, *,
                     window_m: float = AXIS_WINDOW_M, step_m: float = 0.5) -> float:
    """The distance on `trace`'s own axis whose position is nearest `(x, z)`.

    Two laps' `d` axes are distances along two different lines, and the same number is a different
    place on each of them. Where a join is a **place** — the crossing the drawn line changes lap at —
    this is how the incoming lap's own distance for that place is found.
    """
    best = float(distance)
    best_gap = float("inf")
    steps = max(2, int(round(2 * float(window_m) / max(float(step_m), 1e-6))))
    for index in _nearest_candidates(trace, float(distance), float(x), float(z),
                                     float(window_m), float(step_m), steps):
        candidate = float(distance) - float(window_m) + index * float(step_m)
        px = trace.at("x_m", candidate)
        pz = trace.at("z_m", candidate)
        if px is None or pz is None:
            continue
        gap = (float(x) - float(px)) ** 2 + (float(z) - float(pz)) ** 2
        if gap < best_gap:
            best, best_gap = candidate, gap
    return round(best, 1)


#: LOCAL FIX L53 (rig 2026-12-10). How much further than the nearest candidate another one may be
#: and still be handed to the exact comparison: the array pass squares with a multiplication and the
#: exact one with `**`, which on this Python differ in the last bit for about 1 square in 2 000
#: (measured: 1 497 of 3 000 000). A million times that difference is still far below any distance a
#: recording can tell apart, so every candidate the exact rule could choose is among those kept.
_NEAR_TIE = 1e-12


def _nearest_candidates(trace: Any, distance: float, x: float, z: float,
                        window_m: float, step_m: float, steps: int):
    """The candidate numbers `nearest_distance` still has to compare — all of them, or the few nearest.

    LOCAL FIX L53. The search asks a lap for its position at 241 stations to keep one. Where the lap
    can answer for an array of stations (`LapTrace.at_many`) the distances are worked out in one pass
    and only the candidates within `_NEAR_TIE` of the nearest are handed back, in their own order, for
    the unchanged comparison in `nearest_distance` — which therefore decides exactly as before. Any
    case this pass is not sure about (no array answer, a point that is not a number, a nearest
    distance too small to scale) hands back every candidate.
    """
    everything = range(steps + 1)
    many = getattr(trace, "at_many", None)
    if many is None or x != x or z != z:
        return everything
    stations = (distance - window_m) + np.arange(steps + 1) * step_m
    bracket = trace.bracket_many(stations)
    px = many("x_m", stations, bracket)
    pz = many("z_m", stations, bracket)
    if px is None or pz is None:
        return everything
    dx = x - px
    dz = z - pz
    gaps = dx * dx + dz * dz
    least = np.fmin.reduce(gaps)
    if least != least:
        return ()                                   # no station has a position: nothing to compare
    if least == 0.0:
        return np.flatnonzero(gaps == 0.0).tolist()
    if not (1e-280 < least < 1e280):
        return everything
    return np.flatnonzero(gaps <= least * (1.0 + _NEAR_TIE)).tolist()


#: How far apart the two laps' own **positions** may be where the drawn line changes lap, metres —
#: the sanity bound on a **crossing** (phase 1's `near` list), never the step a draw is allowed.
#: The rig's 2026-12-06 check is the reason this number exists at all: on Sebring the ideal jumped
#: 43.6 m in one step at T9 (2 815.1 -> 2 815.6 m) and drew a triangle outside both laps, and every
#: join in the payload said `rule_met: true` because the rule was read on the two laps' **lateral
#: offsets** — left/right agreement — while their positions along the road were tens of metres apart.
#: On a hairpin's two parallel legs the lateral offsets agree at every station and the cars are 24 m
#: apart, so an offset crossing says nothing about a meeting.
#:
#: The number is **inside** the rig's own measure, with margin: *"no drawn step may exceed 5 m where
#: its distance step is a metre"* (`rig-jumps-check.py`, 2026-12-06) is the largest step the rig's
#: measurement tolerates at a join, and 3 m is a few metres below it — because a 5 m step is a lane
#: change the driver would see on a straight, which the spread (named by its drift) draws better.
#: Measured on the test fixtures: the joins that need a meeting wider than a decimetre need
#: 0.4–2.5 m (the far seam's 24 m-apart drives meet 2.42 m apart at their sector edge, the corner
#: seam's 3.5 m-apart drives 0.72 m); the faults it must refuse are 42.4 m (the hairpin fixture,
#: 824.9 -> 825.0 m) and 43.6 m (the rig's Sebring T9). It is deliberately much smaller than
#: `analysis.drivable.JOIN_POS_M` (20 m), which asks whether the *splice* is drivable, not whether the
#: pen may step: a 12 m lane change is visible even where a lap could be driven.
MEET_MAX_M = 3.0

#: How far the pen may move **across the road** where the drawn line changes lap, metres: a join is a
#: place where the two laps' lines are the same line, and a `closest` one is a place where they
#: *touch*. The rig's 2026-12-06 check is the reason this number exists: 4 of Sebring's 20 joins
#: stepped **1.1–3.0 m sideways while moving 0.09–0.26 m along** the road (596.5 m 4→3 3.0 m,
#: 3 400 m 8→4 2.3 m, 3 600 m 4→9 1.9 m, 1 800 m 9→8 1.1 m), all of them `switch_kind: closest`, and
#: the driver called them what they look like on the page: *"the ideal line still kinks where the
#: track is straight"*. They were accepted because phase 2 took the meeting **nearest the boundary**
#: whose pair was inside `MEET_MAX_M` — a 3 m allowance for *refusing a join*, used as the step a
#: *draw* may make. The fault reproduces on both development Nordschleife drives.
#:
#: The number is the rig's own test threshold ("a test on the real pools that fails on any drawn step
#: whose sideways part is over 0.3 m", 2026-12-06), so the code and the test cannot drift apart: a
#: switch is made where the two recordings come within `JOIN_STEP_MAX_M` of each other, and a drawn
#: step is a kink when its sideways part is over it. Where no such place exists in the two sectors the
#: join has no switch to make at all — it is **refused and named** (`meeting_note`), and the residual
#: is spread over a run whose own drift is judged by the driver's direction rule. That is the trade
#: this release resolved: keeping the outgoing lap's line through the whole sector and giving the
#: sector's **time** up would move the ideal lap's own number (the Report's sentence) for a drawing
#: fault, and the sectors' times are the measurement; a refusal costs the drawn line — the hover says
#: where it sits from the lap whose time the stretch uses (`shift_gap_m`) — and nothing that was
#: measured.
JOIN_STEP_MAX_M = 0.3

#: How far either side of the boundary the incoming lap's own axis is searched for the place the
#: outgoing lap's line is at. Two laps' distance axes are the lengths of two different lines, and
#: through a 180° turn whose radii differ by `dR` they differ by `pi * dR` — the rig's Sebring 44-54 m
#: (2026-12-06), the hairpin test fixture 21 m. `AXIS_WINDOW_M` (25 m) cannot reach the true
#: partner there, which is why `gap_at`'s along part read as a step and its *across* part read as 0.
MEET_WINDOW_M = 60.0

def meeting(before: Any, after: Any, place: float, *,
            window_m: float = MEET_WINDOW_M) -> tuple[float | None, float | None]:
    """`(gap_m, station_on_after)` — where, and how near, the two laps' own positions meet at `place`.

    `place` is a station on the **outgoing** lap's own axis; the answer's second value is the station
    on the **incoming** lap's own axis whose recorded position is nearest the outgoing lap's position
    at `place`, and the first value is the distance between those two positions.

    This is the measurement a join is accepted on (G48, rig 2026-12-06: *"Join where the lines meet in
    x/z within a few metres, or refuse the join"*). It is a different question from `gap_at`'s:
    `gap_at` reports the pen's move split into the part **across** the outgoing lap's direction and the
    part **along** it, and the code used to accept a join on the across part alone — which on a
    hairpin's two parallel legs is zero at every station while the cars are 24 m apart. Here the whole
    distance counts, so a join is only a meeting when the two recordings really put the car in the same
    place.

    `(None, None)` when either lap carries no position there, which is not a meeting either.
    """
    ax = before.at("x_m", float(place))
    az = before.at("z_m", float(place))
    if ax is None or az is None:
        return (None, None)
    station = nearest_distance(after, float(place), float(ax), float(az), window_m=window_m)
    bx = after.at("x_m", station)
    bz = after.at("z_m", station)
    if bx is None or bz is None:
        return (None, None)
    return (math.hypot(float(bx) - float(ax), float(bz) - float(az)), station)


def meeting_note(place: float, gap_m: float | None, after_station: float | None) -> str:
    """Why a join was refused: the two laps' lines do not meet there, and how far apart they are.

    G48, rig 2026-12-06: *"If no pair within the limit exists, refuse the join (name it,
    `rule_met: false`) rather than draw a jump — a refusal is visible, a 43.6 m jump looks like a
    corner."* The sentence carries the two numbers the decision was made from: the nearest the two
    recordings come at this station, and how far the incoming lap's own axis puts that place from the
    outgoing lap's — the axis disagreement that made the join impossible here. No number is invented;
    both are in the payload beside it.

    The limit it names is `JOIN_STEP_MAX_M` — the pen's sideways move — and not `MEET_MAX_M`: since
    v0.3.29 a join is only switched at a place where the two lines touch, so "the two laps' lines come
    no closer than 1.4 m" is a refusal, and the sentence has to say that 0.3 m is what it was measured
    against (the rig's own test threshold, 2026-12-06). A sentence quoting 3 m beside a 1.4 m gap
    would read as if the refusal were arbitrary.
    """
    if gap_m is None or after_station is None:
        return "the two laps carry no position here, so there is no meeting to change lap at"
    shift = float(after_station) - float(place)
    return (f"the two laps' lines come no closer than {float(gap_m):.1f} m here "
            f"(more than the {JOIN_STEP_MAX_M:.1f} m a join may step sideways), and this place is "
            f"{abs(shift):.1f} m {'further' if shift > 0 else 'earlier'} along the other lap's own "
            f"distance axis")


#: The grid the meeting search runs on, metres: coarse over the reach — a meeting is a place where the
#: two lines coincide, and 10 m of road is finer than any corner — then fine around the best coarse
#: station. Sized for the page's own budget: `LapTrace.at` is 0.3 us here, the partner search is 240
#: samples, so a 320-station coarse pass is about 50 ms, the same order as the `delta` scan it sits
#: beside; the first window (±50 m, 11 stations) is about 1.5 ms, and that is where a join whose lines
#: meet beside their own boundary pays.
MEET_SCAN_M = 10.0
MEET_FINE_M = 0.5


def nearest_meeting(before: Any, after: Any, boundary: float, low: float, high: float, *,
                    window_m: float = MEET_WINDOW_M,
                    limit_m: float = JOIN_STEP_MAX_M) -> tuple[float, float, float] | None:
    """The place in `[low, high]` nearest `boundary` where the two laps' own positions **touch**.

    `(place, gap_m, after_station)`, or `None` when the two recordings never put the car within
    `limit_m` of itself anywhere in the reach. This is the join rule the rig set on 2026-12-06
    (*"find the pair of points, one on each, whose positions are closest, and require them to be within
    a few metres"*), read as a search rather than a filter: the line changes lap at a place where the
    two lines *are*, and where no such place exists the join is refused.

    **`limit_m` is the pen's sideways move, not a tolerance** (`JOIN_STEP_MAX_M`, 0.3 m): the rig's
    2026-12-06 check found 4 Sebring joins stepping 1.1–3.0 m sideways because the *nearest* meeting
    inside `MEET_MAX_M` (3 m) was taken as a switch — a 3 m allowance for refusing a join, used as the
    step a drawing may make. Two laps' lines touch where the whole distance between their recorded
    positions is inside it, so the place found here is a place to change lap at, and (the fine pass)
    the nearest such place to the boundary wins: moving the switch further than it must takes the
    drawn line off the lap whose time the stretch uses for no reason the eye can see.

    A station is only a candidate when the incoming lap's own station for that place is not **more
    than `MEET_MAX_M` behind** the outgoing one: `distance_m` is one increasing axis from 0 to the
    track's length, so a stretch that starts at a smaller number cannot be drawn without folding the
    line back on itself (`_points`: one point per distance, the join point emitted once). A backward
    distance inside that allowance is usable — the drawn step it costs is that same small distance,
    *along* the road and not across it — and past it the meeting is refused and named, which on a
    hairpin is what a 21 m (`the hairpin test fixture`) or 44-54 m (`the rig's Sebring`) axis
    disagreement always is.

    The coarse pass finds the region, the fine pass names the place: a transversal crossing of two
    lines touches for only a few metres, so a 10 m grid alone would miss it by up to 5 m and refuse a
    join that is really there.
    """
    def candidate(place: float) -> tuple[tuple[float, float, float] | None, tuple[float, float, float] | None]:
        """`(the meeting if it may be a join, the station whether or not it may be)`."""
        gap, pair_at = meeting(before, after, place, window_m=window_m)
        if gap is None or pair_at is None:
            return (None, None)
        found = (float(place), float(gap), float(pair_at))
        if gap > float(limit_m) or float(pair_at) < float(place) - MEET_MAX_M:
            return (None, found)
        return (found, found)

    stations: list[float] = []
    place = float(low)
    while place <= float(high) + 1e-9:
        stations.append(round(place, 3))
        place += MEET_SCAN_M
    if not stations or stations[-1] < float(high) - 1e-9:
        stations.append(round(float(high), 3))
    if float(low) <= boundary <= float(high) and boundary not in stations:
        stations.append(round(float(boundary), 3))
    coarse: list[tuple[float, float, float]] = []
    closest: tuple[float, float, float] | None = None
    for station in stations:
        found, anywhere = candidate(station)
        if found is not None:
            coarse.append(found)
        # keep the best miss too: its neighbourhood is where a narrow meeting would be
        if anywhere is not None and (closest is None or anywhere[1] < closest[1]):
            closest = anywhere
    for centre in ([found[0] for found in
                    sorted(coarse, key=lambda item: abs(item[0] - boundary))[:3]]
                   + ([closest[0]] if closest is not None else [])):
        step = -MEET_SCAN_M
        while step <= MEET_SCAN_M + 1e-9:
            found, _anywhere = candidate(round(float(centre) + step, 3))
            if found is not None:
                coarse.append(found)
            step += MEET_FINE_M
    if not coarse:
        return None
    return min(coarse, key=lambda item: (abs(item[0] - boundary), item[1]))


def _axis_offset(before: Any, after: Any, boundary: float) -> float:
    """How much further along **its own** axis `after` is where `before` is at `boundary`.

    The two laps' distance axes are the lengths of two different lines, so comparing their offsets at
    the same number compares two places a few metres apart along the road — which on a circuit that
    turns reads as if the lines crossed where they did not. The offset is measured once at the
    boundary and used for the whole search.
    """
    x = before.at("x_m", float(boundary))
    z = before.at("z_m", float(boundary))
    if x is None or z is None:
        return 0.0
    # `MEET_WINDOW_M`, not `AXIS_WINDOW_M`: through a hairpin the two axes differ by more than 25 m
    # (the rig's Sebring 44-54 m), and an offset measured at the edge of a search that cannot reach
    # the partner is not the axis disagreement — it is the search's own bound, which then made
    # `delta()` cross zero at a place where the two lines are tens of metres apart (G48, 2026-12-06).
    return nearest_distance(after, float(boundary), float(x), float(z),
                            window_m=MEET_WINDOW_M) - float(boundary)


def _offset_at(primary: Band, trace: Any, station: float) -> float | None:
    """One lap's own position at `station`, as a signed offset from `primary`'s reference line."""
    x = trace.at("x_m", float(station))
    z = trace.at("z_m", float(station))
    if x is None or z is None:
        return None
    return primary.offset_near(float(station), float(x), float(z))


#: From how many stations up a stage of the join search is measured in one pass (below that the
#: pass's own set-up costs more than asking one by one).
_MANY_FROM = 8


def _offsets_at_many(primary: Band, trace: Any, stations: "np.ndarray") -> list[float | None]:
    """`_offset_at` for many stations at once: the same numbers, in the same order.

    LOCAL FIX L57 (rig 2026-12-10). The join search asked `_offset_at` 537 120 times in one rebuild
    of 40 drives, each a pair of interpolations and a walk along the band. Here the lap's positions
    at all the stations come from `LapTrace.at_many` (the arithmetic of `at`, cell for cell), the
    band finds every point's station together (`Band.offset_near_many`), and the offset is
    `Band.offset`, unchanged. A lap that cannot answer for an array, or that stores a NaN as a
    position, is asked one station at a time exactly as before.
    """
    many = getattr(trace, "at_many", None)
    plain = getattr(trace, "plain", None)
    if (many is None or plain is None or not plain("x_m") or not plain("z_m")
            or not hasattr(primary, "offset_near_many")):
        return [_offset_at(primary, trace, station) for station in stations.tolist()]
    bracket = trace.bracket_many(stations)
    xs = many("x_m", stations, bracket)
    zs = many("z_m", stations, bracket)
    if xs is None or zs is None:
        return [None] * len(stations)
    return primary.offset_near_many(stations, xs, zs)


def _frame_at(bands: Sequence[Band | None], boundary: float, reach: float) -> Band | None:
    """The band the two lines are compared in: the first that covers the whole search window."""
    for band in bands:
        if band is None or not band.grid:
            continue
        if float(band.grid[0]) <= boundary - reach and boundary + reach <= float(band.grid[-1]):
            return band
    return None


def switch(boundary: float, before: Any, after: Any, *,
           bands: Iterable[Band | None] = (), floor_m: float | None = None,
           ceiling_m: float | None = None) -> dict[str, Any]:
    """Where the drawn ideal line changes from `before`'s lap to `after`'s — and what it costs.

    The driver's decision (2026-12-03, the release after v0.3.23) is that a straight is drawn straight:
    the ideal lap is a splice of 200 m sectors and the two laps' lines do not meet at the boundary, so
    the pen used to step sideways there. It now **changes lap where the two lines meet**:

    * the two laps' lateral offsets (in the frame of the first band that covers the search, i.e. one
      of the drives the two sectors were recorded in) are compared every metre from
      `boundary - SWITCH_WINDOW_M` to `boundary + SWITCH_WINDOW_M`, and the search widens to
      `SWITCH_WIDEN_M` when they do not cross in the first window. The crossing nearest the boundary
      wins, found by bisection to `SWITCH_FINE_M` — on a straight where the lines cross, that is a
      change of lap with no step at all, and the direction of the drawn line is one lap's own
      direction and then the other's, both of them along the road;
    * a crossing is only **accepted** where the two recordings put the car in the same place: the
      pair's gap is `meeting()`'s, `<= MEET_MAX_M` (3 m, inside the rig's own 5 m measure), and the
      incoming lap's station for that place is not more than that much *behind* the outgoing one (the
      payload's `distance_m` is one increasing axis, so the drawn line may not fold back). G48, rig
      2026-12-06: a join that moved the pen 43.6 m while every number said `rule_met: true` is what
      this test exists for.
    * where no crossing passes, the switch is the nearest place where the two laps' lines **touch**
      (`nearest_meeting()`: coarse 10 m then fine 0.5 m, the near window first and then widening) and
      the answer is `kind="closest"` with the same pair — **touch**, not "come close": the whole
      distance between the two recordings' positions there may be no more than `JOIN_STEP_MAX_M`
      (0.3 m), because that distance is exactly what the pen moves across the road (G48, rig
      2026-12-06: 4 Sebring joins stepped 1.1–3.0 m sideways while moving 0.09–0.26 m along, and the
      driver saw each one as a kink on a straight; the development drives reproduce 4 per Nordschleife drive).
      The switch may be a long way from the boundary to find one — as far as the two sectors reach —
      and the payload says how far (`switch_shift_m`) and how far the drawn line then sits from the
      lap whose time the stretch uses (`shift_gap_m`). Where nothing in the two sectors touches, the
      join is **refused by name** (`rule_met: false`, `meeting_note`) and the residual is spread over
      the shortest run that passes the driver's rule: through the join the drawn line bends no more
      than the road does there — the extra angle the spread puts between the drawn line and the source
      lap's own direction is no more than the two source laps' own direction *changes* over the same
      metres (`DIRECTION_FLOOR_DEG` is the recorder's own jitter, so a dead straight is not refused
      automatically). The shortest such run is used; when even a whole sector is not enough, the
      longest run that fits is used and `rule_met` says the numbers did not meet the rule — a step, or
      a line that stops, is what the driver rejected, so the spread is still drawn where the lines
      never touch (a spread, not a step: the rig's T9 refusal of v0.3.28 is that shape and it measured
      0 jumps).

    The answer is `{kind, d, d_after, meet_pair_m, residual_m, window_m, corridor, drift_m,
    drift_deg, blend_from_m, blend_to_m, source_turn_deg, road_turn_30m_deg, angle_deg, rule_met,
    rule_note, primary}`: `kind` is `"cross"` (the lines cross), `"closest"` (the nearest meeting to
    the boundary), `"blend"` (the residual is spread) or `"none"` (no band measured the window, so the
    lines cannot be compared at all); `d` is the station on the **outgoing** lap's axis where the drawn
    line changes, and `d_after` the station on the **incoming** lap's axis of the same place (the two
    differ by the two axes' disagreement; `None` for a spread or a `"none"`), with `meet_pair_m` the
    distance between the two recordings' positions there. `primary` is the band the comparison was
    made in, for the caller to place the blend's points with; it is not part of the payload.

    This decides **where** the line changes. It draws nothing: the caller emits the two laps' own
    points either side of `d` (and, for a blend, the points between `blend_from_m` and `blend_to_m`).
    """
    boundary = float(boundary)
    known = [band for band in bands if band is not None]
    primary = _frame_at(known, boundary, SWITCH_WIDEN_M)
    if primary is None:
        return {"kind": "none", "d": boundary, "d_after": None, "meet_pair_m": None,
                "residual_m": None, "window_m": 0.0,
                "corridor": bool(known), "drift_m": 0.0, "drift_deg": 0.0,
                "blend_from_m": None, "blend_to_m": None, "source_turn_deg": 0.0,
                "road_turn_span_m": None, "road_turn_30m_deg": None, "angle_deg": None,
                "rule_met": True, "rule_note": None,
                "primary": None}
    reach = max((SWITCH_WINDOW_M, SWITCH_WIDEN_M) + SWITCH_STAGES_M)
    first, last = float(primary.grid[0]), float(primary.grid[-1])
    guard_low = first + START_GUARD_M if boundary > first + START_GUARD_M + 1.0 else first
    guard_high = last - START_GUARD_M if boundary < last - START_GUARD_M - 1.0 else last
    low = max(guard_low, boundary - reach)
    high = min(guard_high, boundary + reach)
    if floor_m is not None:
        # the switch before this one comes first along the road: a switch that overtook it would put
        # the two laps' lines in the wrong order, so the search starts after it
        low = max(low, float(floor_m) + 0.5)
    if ceiling_m is not None:
        # ... and it stays inside the unbroken block of sectors the line is drawn over: no point of
        # the line may lie in a stretch no recording covers (G47)
        high = min(high, float(ceiling_m) - 0.5)
    if high - low < 2 * SWITCH_STEP_M:
        return {"kind": "none", "d": boundary, "d_after": None, "meet_pair_m": None,
                "residual_m": None, "window_m": 0.0,
                "corridor": True, "drift_m": 0.0, "drift_deg": 0.0,
                "blend_from_m": None, "blend_to_m": None, "source_turn_deg": 0.0,
                "road_turn_span_m": None, "road_turn_30m_deg": None, "angle_deg": None,
                "rule_met": True, "rule_note": None,
                "primary": primary}

    axis = _axis_offset(before, after, boundary)

    def delta(station: float) -> float | None:
        a = _offset_at(primary, before, station)
        b = _offset_at(primary, after, float(station) + axis)
        if a is None or b is None:
            return None
        return b - a

    def delta_many(stations: Sequence[float]) -> list[float | None]:
        """`delta` at every one of `stations` — LOCAL FIX L57, see `_offsets_at_many`."""
        places = np.array(stations, dtype=float)
        first = _offsets_at_many(primary, before, places)
        second = _offsets_at_many(primary, after, places + axis)
        return [None if a is None or b is None else b - a for a, b in zip(first, second)]

    # 1. where the two lines cross — the near window first, then each widening, so a join that meets
    #    its partner beside its own boundary never pays for the long search
    values: dict[float, float | None] = {}
    crossings: list[float] = []
    #: every crossing that bends more than the road, for when none in the reach passes: `(excess,
    #: place, angle, road, window)`
    candidates: list[tuple[float, float, float | None, float | None, float]] = []
    window = SWITCH_WINDOW_M
    scanned_low, scanned_high = low, low
    for window in (SWITCH_WINDOW_M, SWITCH_WIDEN_M) + SWITCH_STAGES_M:
        stage_low = max(low, boundary - window)
        stage_high = min(high, boundary + window)
        if stage_low > scanned_high:                 # the window has run past the floor: fill it
            stage_low = scanned_high
        # LOCAL FIX L57 (rig 2026-12-10): the stations this stage is about to walk are worked out
        # first — by the same additions the walk below makes, so they are the same numbers — and the
        # ones not measured yet are measured together. The walk then finds every one in `values`.
        unmeasured: list[float] = []
        probe = stage_low
        while probe <= stage_high + 1e-9:
            if probe not in values:
                unmeasured.append(probe)
            probe += SWITCH_STEP_M
        if len(unmeasured) >= _MANY_FROM:
            values.update(zip(unmeasured, delta_many(unmeasured)))
        station = stage_low
        previous_point: tuple[float, float] | None = None
        while station <= stage_high + 1e-9:
            if station in values:
                value = values[station]
            else:
                value = delta(station)
                values[station] = value
            if value is None:
                previous_point = None
            else:
                if previous_point is not None:
                    left, was = previous_point
                    if (was < 0.0 <= value) or (was >= 0.0 > value):
                        crossings.append(_bisect_crossing(delta, left, station, was, value))
                previous_point = (station, value)
            station += SWITCH_STEP_M
        scanned_high = max(scanned_high, stage_high)
        scanned_low = min(scanned_low, stage_low)
        # a crossing is only a crossing if the two lines really are together there: the bisection
        # cannot land where a recording (or the band's own grid) has no position, and a "crossing"
        # that still leaves the lines a metre apart is a gap in the evidence, not a place to change lap
        near = []
        for place in crossings:
            place = round(tighten(before, after, place), 2)
            value = delta(place)
            if value is None or abs(value) > SWITCH_TOL_M:
                continue
            across, _along = gap_at(before, after, place)
            if across > SWITCH_TOL_M:
                continue                 # the offsets agree but the cars are metres apart: not a meeting
            # G48, rig 2026-12-06: the two laps must meet **in x/z**, not only left-to-right. On a
            # hairpin's two parallel legs the lateral offsets agree at every station while the cars are
            # 24 m apart, so `across` alone called a 42.4 m step a crossing (Sebring's 43.6 m at T9).
            # The meeting is the outgoing lap's position at `place` and the incoming lap's nearest
            # position to it; the pair's gap is what the pen would really do, and `pair_at` is the
            # incoming lap's own station for that place — the number its stretch must start at.
            gap, pair_at = meeting(before, after, place)
            if gap is None or pair_at is None or gap > MEET_MAX_M:
                continue                 # the recordings never put both cars in the same place here
            if float(pair_at) < float(place) - MEET_MAX_M:
                # ... and the drawn line's distance may not go **backwards** at a join: the page's
                # `distance_m` is one increasing axis (start 0, end the track's length), so an
                # incoming stretch that starts behind the outgoing one cannot be drawn without
                # folding the line back on itself. A meeting named earlier than this station on the
                # other lap's axis is still usable while that backward distance is inside the same
                # few metres the step limit allows — the payload then starts the incoming stretch at
                # the outgoing station (`build_line` clamps `start_at` up to it) and the pen moves
                # what is left, which is that same small distance. Past `MEET_MAX_M` the meeting is
                # refused and named instead (`meeting_note`).
                continue
            if abs(place - boundary) <= window and place >= low - 1e-9:
                near.append((place, float(gap), float(pair_at)))
        if near:
            # G48: a crossing has no step, but it does have an **angle** — the two laps meet at one.
            # The driver's rule (bend no more than the road does) is applied here as it is to a blend:
            # a crossing that passes is taken at once; one that does not is kept as the least-bad so
            # far and the search **widens**, because the rig's own words are "choose a switch where the
            # lines meet and run in the same direction, or another crossing" — another meeting further
            # along may have the right direction, and a switch a hundred metres off the edge is what
            # the driver already accepted (median 60 m, worst 878 m on the rig).
            #
            # G48, 2026-12-05: the angle is judged against the road's own turn over the **same run**
            # the angle is measured across (`CROSSING_SPAN_M`, 10 m), not over 30 m. A 10 m kink
            # excused by a 30 m bend is how Sebring T9's 15.5° was accepted in the middle of a bend
            # that turns the same 15.5° over 30 m: the whole corner, drawn at one point. `road30` is
            # still measured and reported, because the rig compares its own 30 m number with ours.
            scored = []
            for spot, gap, pair_at in near:
                angle, road = crossing_angles(before, after, spot)
                scored.append((spot, angle, road, gap, pair_at))
            passing = [item for item in scored
                       if item[1] is not None and item[2] is not None
                       and item[1] <= item[2] + CROSSING_ALLOWANCE_DEG]
            if passing:
                place, angle, road, gap, pair_at = min(passing,
                                                       key=lambda item: abs(item[0] - boundary))
                residual = delta(place)
                return {"kind": "cross", "d": round(place, 2), "d_after": round(pair_at, 2),
                        "residual_m": None if residual is None else round(abs(residual), 2),
                        "meet_pair_m": round(gap, 2),
                        "window_m": window, "corridor": True, "drift_m": 0.0, "drift_deg": 0.0,
                        "blend_from_m": None, "blend_to_m": None,
                        "source_turn_deg": None if road is None else round(road, 3),
                        "road_turn_span_m": CROSSING_SPAN_M,
                        "road_turn_30m_deg": round(road_turn(before, after, place,
                                                             ROAD_SPAN_M), 3),
                        "angle_deg": None if angle is None else round(angle, 3),
                        "rule_met": True, "rule_note": None, "primary": primary}
            for place, angle, road, gap, pair_at in scored:
                excess = (float("inf") if angle is None or road is None
                          else max(0.0, angle - road - CROSSING_ALLOWANCE_DEG))
                candidates.append((excess, place, angle, road, window, gap, pair_at))
        if stage_low <= low + 1e-9 and stage_high >= high - 1e-9:
            break                                    # the whole reach has been scanned

    if candidates:
        # G48, 2026-12-05: none of them passes, so the line changes lap somewhere that bends more than
        # the road does. Which one? The **nearest** to the boundary among those that are least-bad to
        # within a degree: a switch that moves a long way draws a long stretch of the wrong lap, and it
        # has to buy something the eye would see to be worth it (on the T9 shape, least-excess alone
        # picked a meeting 1 371 m from the edge for 0.1° fewer than the one 35 m from it).
        least = min(item[0] for item in candidates)
        near_enough = [item for item in candidates if item[0] <= least + FALLBACK_EXCESS_TOL_DEG]
        _excess, place, angle, road, window, gap, pair_at = min(
            near_enough, key=lambda item: abs(item[1] - boundary))
        residual = delta(place)
        return {"kind": "cross", "d": round(place, 2), "d_after": round(pair_at, 2),
                "residual_m": None if residual is None else round(abs(residual), 2),
                "meet_pair_m": round(gap, 2),
                "window_m": window, "corridor": True, "drift_m": 0.0, "drift_deg": 0.0,
                "blend_from_m": None, "blend_to_m": None,
                "source_turn_deg": None if road is None else round(road, 3),
                "road_turn_span_m": CROSSING_SPAN_M,
                "road_turn_30m_deg": round(road_turn(before, after, place, ROAD_SPAN_M), 3),
                "angle_deg": None if angle is None else round(angle, 3),
                "rule_met": False,
                # G48, 2026-12-05: the rig asked for a refusal to be **named** — "either find a better
                # crossing (same direction) or refuse it (rule_met: false, named)". Every crossing in
                # the reach bends more than the road does over the run the angle is measured across,
                # and this is the least-bad of them: the sentence goes to the page's hover.
                "rule_note": crossing_note(angle, road, window, found_any=True),
                "primary": primary}

    # 2. no crossing within the window: the line changes lap where the two laps' own **positions**
    #    meet. G48, rig 2026-12-06: *"find the pair of points (one on each, near the sector edge) whose
    #    positions are closest, and require them to be within a few metres; the drawn line then changes
    #    there"* — and the rig's Sebring fault is exactly what the old rule did instead: it took the
    #    station where the two laps' **lateral offsets** agreed, which on a hairpin's two parallel legs
    #    is every station while the cars are 24 m apart, and the pen moved 43.6 m (42.4 m on the
    #    hairpin test fixture). The search is staged like the crossing search — near the boundary
    #    first, then widening — so a join that meets beside its own edge never pays for the long search.
    #
    #    v0.3.29: and "closest" is a place where the lines **touch**, `JOIN_STEP_MAX_M` (0.3 m) — not
    #    the nearest place inside `MEET_MAX_M` (3 m). The 3 m was a refusal's allowance, and using it
    #    as the step a drawing may make is the kink the driver circled: 4 joins of both Nordschleife
    #    drives here stepped 0.5–1.5 m sideways while moving 0.04–0.14 m along, all `closest`, all
    #    drawn as an instantaneous lane change at or beside the 200 m edge. `nearest_meeting` now
    #    answers only with a touching place, wherever in the two sectors it is — for the 4 here, 55 to
    #    200 m along the road — and answers `None` when there is none, which is the refusal below.
    met: tuple[float, float, float] | None = None
    window = SWITCH_WINDOW_M
    for window in (SWITCH_WINDOW_M, SWITCH_WIDEN_M) + SWITCH_STAGES_M:
        stage_low = max(low, boundary - window)
        stage_high = min(high, boundary + window)
        met = nearest_meeting(before, after, boundary, stage_low, stage_high)
        if met is not None:
            break
        if stage_low <= low + 1e-9 and stage_high >= high - 1e-9:
            break                                    # the whole reach has been searched
    if met is not None:
        place, gap, pair_at = met
        residual = delta(place) or 0.0
        # G48, 2026-12-05: a "closest" is a crossing whose two lines do not quite meet, so it is
        # judged the way a crossing is — the angle over the same 10 m the angle is measured across
        angle, road = crossing_angles(before, after, place)
        stepped = {"kind": "closest", "d": round(place, 2), "d_after": round(pair_at, 2),
                "residual_m": round(abs(residual), 2), "meet_pair_m": round(gap, 2),
                "window_m": window, "corridor": True, "drift_m": round(abs(residual), 2),
                "drift_deg": round(drift_deg(residual, BLEND_MIN_M), 2),
                "blend_from_m": None, "blend_to_m": None,
                "angle_deg": None if angle is None else round(angle, 3),
                "source_turn_deg": 0.0 if road is None else round(road, 3),
                "road_turn_span_m": CROSSING_SPAN_M,
                "road_turn_30m_deg": round(road_turn(before, after, place, ROAD_SPAN_M), 3),
                "rule_met": bool(angle is not None
                                 and angle <= road + CROSSING_ALLOWANCE_DEG),
                "rule_note": None if angle is None or angle <= road + CROSSING_ALLOWANCE_DEG
                else crossing_note(angle, road, window, found_any=False),
                "primary": primary}

    # LOCAL FIX L86 (the driver, 2026-12-12: no step at a join — a smooth transition). Where the two
    # lines touch but do not cross, the pen used to move the whole gap (up to `JOIN_STEP_MAX_M`) in one
    # step at `d`: 133 such steps on the rig's 38 drawn lines, typically 0.29 m, and 34 of them read as
    # a kink. The gap is now spread over the shortest run that passes the same direction rule a refused
    # join's spread passes (section 3 below), quintic first. Only the **sideways** gap is spread: the
    # incoming lap is read at its own station for each place (`blend_shift_m` = `d_after - d`), so a
    # hairpin whose two axes disagree by tens of metres keeps the jump-free change of axis it had, and
    # the payload's distance steps by that disagreement at the end of the run as it did at `d`.
    # Where no run of `BLEND_MIN_M` fits in the window, the step above is drawn, as before.
    from_closest = False
    if met is not None:
        place, gap, pair_at = met
        miss_gap, miss_pair = gap, pair_at
        residual = float(gap)
        shift = float(pair_at) - float(place)
        refusal = None
        from_closest = True

    # 2b. nothing in the two sectors touches: the join is refused by name (the spread says how far
    #     apart the two lines are; the hover says they do not meet). G48, rig 2026-12-06: *"If no pair
    #     within the limit exists, refuse the join (name it, rule_met: false) rather than draw a jump."*
    #     G48, v0.3.29: and the spread is centred on the **boundary**, where the time changes, not on
    #     the place where the two laps' lateral *offsets* agree. On a straight those are two different
    #     places: offsets agree where one distance axis has drifted past the other — measured here at
    #     2 152 m for the Sebring-shaped fixture's 600 m join, 1 552 m away — and spreading the residual
    #     there takes a kilometre and a half of the ideal's line off the lap that won it, which is what
    #     the page then draws as a long stretch of the other drive's line. The boundary is where the
    #     two sectors meet and where `jump_m` is measured; the run never leaves the two sectors
    #     (`BLEND_MAX_M` is one sector), so two neighbouring refusals cannot overlap.
    if not from_closest:
        shift = 0.0
        place = boundary
        residual = delta(place)
        if residual is None:
            return {"kind": "none", "d": boundary, "d_after": None, "meet_pair_m": None,
                    "residual_m": None, "window_m": 0.0,
                    "corridor": True, "drift_m": 0.0, "drift_deg": 0.0,
                    "blend_from_m": None, "blend_to_m": None, "source_turn_deg": 0.0,
                    "road_turn_span_m": None, "road_turn_30m_deg": None, "angle_deg": None,
                    "rule_met": True, "rule_note": None,
                    "primary": primary}
        miss_gap, miss_pair = meeting(before, after, place)
        # ... and where the recordings do not meet there, the spread below draws the move and this
        # sentence says why: G48, rig 2026-12-06, *"a refusal is visible, a 43.6 m jump looks like a
        # corner"*. The two numbers are the pair's own (`miss_gap`) and the outgoing station's,
        # measured above, so nothing here is invented.
        refusal = meeting_note(place, miss_gap, miss_pair)
        # The spread moves the pen from one lap's position at a station to the other's, so how far it
        # has to move is the **whole** distance between those two positions, not the part across the
        # road: where the two laps' axes disagree (a hairpin), the same number is a different place
        # along the road, and the old lateral-only residual said "1 m" where the pen moves 21 m (the
        # hairpin test fixture) or 44-54 m (the rig's Sebring). `along` is that disagreement,
        # measured from the pair; `residual` is the lateral part `delta()` reads.
        if miss_pair is not None:
            residual = math.hypot(abs(residual), float(miss_pair) - float(place))

    # 3. the fallback: spread the residual over the shortest run that bends no more than the road
    longest: dict[str, Any] | None = None
    length = BLEND_MIN_M
    while length <= BLEND_MAX_M:
        half = length / 2.0
        # the run is centred on the closest approach where it fits, and slid to stay inside the
        # window where it does not (a closest approach near the edge of the search)
        low_edge = max(low, place - half)
        high_edge = min(high, place + half)
        run = high_edge - low_edge
        if run < BLEND_MIN_M - 1e-6:
            length += BLEND_STEP_M               # the window, not the rule, is what stops this one
            continue
        middle = (low_edge + high_edge) / 2.0
        drift = drift_deg(residual, run)
        turn = max(_turn_deg(before, middle, run), _turn_deg(after, middle + shift, run))
        # LOCAL FIX L86: the quintic where it passes over this run, else the cubic over the same run
        # (named), else a longer run — the shortest run keeps the line nearest the laps' own lines
        allowed = turn + DIRECTION_FLOOR_DEG
        quintic = drift_deg_quintic(residual, run)
        curve, curve_note = "cubic", None
        if quintic <= allowed:
            curve, drift = "quintic", quintic
        elif drift <= allowed:
            curve_note = (f"drawn as a cubic: a quintic over these {run:.0f} m would turn "
                          f"{quintic:.2f}° where {allowed:.2f}° is allowed; the cubic turns {drift:.2f}°")
        answer = {"kind": "blend", "d": round(place, 2), "d_after": None,
                  "residual_m": round(abs(residual), 2),
                  "meet_pair_m": None if miss_gap is None else round(float(miss_gap), 2),
                  "window_m": reach, "corridor": True, "drift_m": round(abs(residual), 2),
                  "drift_deg": round(drift, 2),
                  "blend_from_m": round(low_edge, 2), "blend_to_m": round(high_edge, 2),
                  "angle_deg": _angle_or_none(before, after, middle),
                  "source_turn_deg": round(turn, 3),
                  "road_turn_span_m": round(run, 1),
                  "road_turn_30m_deg": round(road_turn(before, after, middle, ROAD_SPAN_M), 3),
                  "rule_met": bool(drift <= turn + DIRECTION_FLOOR_DEG),
                  # G48, 2026-12-05: a spread that does not meet the rule is **named** too, so the
                  # hover can say why the line drifts wider than the road turns. G48, 2026-12-06: and
                  # when the spread is what is drawn because the two lines **never meet**, the note
                  # says that instead — the refusal is the thing the driver has to know.
                  "rule_note": (refusal if drift <= turn + DIRECTION_FLOOR_DEG
                                else blend_note(abs(residual), drift, turn, run)),
                  "primary": primary,
                  # LOCAL FIX L86: which curve, why not the quintic, whether the two lines touched,
                  # and where the incoming lap is read (its own station = outgoing station + shift)
                  "curve": curve, "curve_note": curve_note, "from_closest": from_closest,
                  "blend_shift_m": round(shift, 2)}
        longest = answer
        if answer["rule_met"]:
            return answer
        length += BLEND_STEP_M
    if longest is None and from_closest:
        return stepped                         # LOCAL FIX L86: no room to spread it — the step, as before
    if longest is None:                        # the window is shorter than the shortest spread
        angle, road = crossing_angles(before, after, place)
        return {"kind": "blend", "d": round(place, 2), "d_after": None,
                "residual_m": round(abs(residual), 2),
                "meet_pair_m": None if miss_gap is None else round(float(miss_gap), 2),
                "window_m": reach, "corridor": True, "drift_m": round(abs(residual), 2),
                "drift_deg": round(drift_deg(residual, BLEND_MIN_M), 2),
                "blend_from_m": None, "blend_to_m": None,
                "angle_deg": None if angle is None else round(angle, 3),
                "source_turn_deg": 0.0 if road is None else round(road, 3),
                "road_turn_span_m": CROSSING_SPAN_M,
                "road_turn_30m_deg": round(road_turn(before, after, place, ROAD_SPAN_M), 3),
                "rule_met": False,
                "rule_note": refusal,
                "primary": primary}
    return longest


def _angle_or_none(before: Any, after: Any, station: float) -> float | None:
    """The crossing angle at `station`, for the payloads that are not a crossing (G48)."""
    angle, _road = crossing_angles(before, after, station)
    return None if angle is None else round(angle, 3)


def tighten(before: Any, after: Any, place: float, *, rounds: int = 4) -> float:
    """Move a crossing's station so that the two laps' own positions there are as close as they get.

    The crossing is found by comparing the two laps' lateral offsets at the same distance, and two
    laps' distance axes are the lengths of two different lines: `_axis_offset` aligns them **once**, at
    the boundary, and over three hundred metres of a corner that alignment is stale enough to leave
    the two positions metres apart — which would be drawn as a step (Monza's 2→3 and the
    Nordschleife's 60→61 before this). Four releases of "move the station by the part of the gap that
    runs along the outgoing lap's own direction" put the two recordings on top of each other.
    """
    for _round in range(int(rounds)):
        ax = before.at("x_m", float(place))
        az = before.at("z_m", float(place))
        if ax is None or az is None:
            break
        near = nearest_distance(after, float(place), float(ax), float(az),
                               window_m=MEET_WINDOW_M)
        bx = after.at("x_m", near)
        bz = after.at("z_m", near)
        if bx is None or bz is None:
            break
        heading = _heading(before, float(place))
        if heading is None:
            break
        along = (float(bx) - float(ax)) * math.cos(heading) + (float(bz) - float(az)) * math.sin(heading)
        if abs(along) < 0.05:
            break
        place = float(place) + along
    return float(place)


def gap_at(before: Any, after: Any, place: float) -> tuple[float, float]:
    """`(across, along)` the pen moves there, metres: the two laps' positions at `place`.

    `across` is the part of the move perpendicular to the outgoing lap's own direction at `place` —
    the sideways step a driver reads — and `along` the part along it, which is what the two laps'
    distance axes differ by where they are read at the same number.
    """
    ax = before.at("x_m", float(place))
    az = before.at("z_m", float(place))
    heading = _heading(before, float(place))
    if ax is None or az is None or heading is None:
        return (float("inf"), float("inf"))
    near = nearest_distance(after, float(place), float(ax), float(az))
    bx = after.at("x_m", near)
    bz = after.at("z_m", near)
    if bx is None or bz is None:
        return (float("inf"), float("inf"))
    dx, dz = float(bx) - float(ax), float(bz) - float(az)
    return (abs(-dx * math.sin(heading) + dz * math.cos(heading)),
            dx * math.cos(heading) + dz * math.sin(heading))


def _bisect_crossing(delta, left: float, right: float, was: float, now: float) -> float:
    """The station between `left` and `right` where `delta` changes sign, to `SWITCH_FINE_M`."""
    for _step in range(40):
        if right - left <= SWITCH_FINE_M:
            break
        middle = (left + right) / 2.0
        value = delta(middle)
        if value is None:
            break
        if (was < 0.0 <= value) or (was >= 0.0 > value):
            right = middle
        else:
            left, was = middle, value
    return (left + right) / 2.0


# ----------------------------------------------------------------------------------------- the curve
def _hermite(p0: tuple[float, float], t0: tuple[float, float],
             p1: tuple[float, float], t1: tuple[float, float],
             length: float, count: int) -> list[tuple[float, float]]:
    """A cubic Hermite from `p0` to `p1`, leaving along `t0` and arriving along `t1`.

    With both tangents along the track this is a lane change: the lateral offset moves monotonically
    from one end to the other while the path bulges along the track, so the join follows the corner
    instead of cutting across it. The tangent is given a length of its own (`m`) rather than using the
    chord, so even a two-metre jump leaves *along* the track instead of setting off sideways: a short
    join is a gentle S over a few metres of tarmac, a long one a wider one.
    """
    m = tangent_length(float(length))
    out: list[tuple[float, float]] = []
    for index in range(count + 1):
        t = index / count
        h00 = 2 * t ** 3 - 3 * t ** 2 + 1
        h10 = t ** 3 - 2 * t ** 2 + t
        h01 = -2 * t ** 3 + 3 * t ** 2
        h11 = t ** 3 - t ** 2
        out.append((h00 * p0[0] + h10 * m * t0[0] + h01 * p1[0] + h11 * m * t1[0],
                    h00 * p0[1] + h10 * m * t0[1] + h01 * p1[1] + h11 * m * t1[1]))
    return out


def tangent_length(chord_m: float) -> float:
    """How far along the track a join's tangent reaches, metres — a lane change, not a sideways hop.

    A little longer than the jump itself (and never shorter than 0.6 m), so the join sets off along
    the track and moves across over a few tenths of a metre, rather than leaving at 30° from a
    two-metre jump. The bulge it adds along the track is about a tenth of this — 6 cm on a tiny join,
    a couple of metres on a wide one — and the corridor clamp is what keeps it on the tarmac.
    """
    return max(1.2 * float(chord_m), 0.6)


def _covers(band: Band, distance: float) -> bool:
    """Does this band's reference line reach `distance`? Outside it the band says nothing."""
    return bool(band.grid) and float(band.grid[0]) <= float(distance) <= float(band.grid[-1])


def _cell(band: Band, distance: float) -> tuple[float, float] | None:
    """`(low, high)` at `distance`, or `None` where this band has no evidence."""
    if not _covers(band, distance):
        return None
    low, high = band.at(distance)
    if low is None or high is None:
        return None
    return (float(low), float(high))


def _shifted(band: Band, primary: Band, distance: float) -> tuple[float, float] | None:
    """`band`'s cell expressed as offsets in `primary`'s frame.

    Both bands are built around a driven lap of the same track in the same direction, so their
    headings agree to within the lateral difference between two lines; the reference point of one is
    placed in the other's frame with `Band.offset`, the very arithmetic the band itself uses.
    """
    cell = _cell(band, distance)
    if cell is None:
        return None
    if band is primary:
        return cell
    base = band.base(distance)
    if base[0] is None or base[1] is None:
        return None
    shift = primary.offset(distance, float(base[0]), float(base[1]))
    if shift is None:
        return None
    return (shift + cell[0], shift + cell[1])


def corridor(primary: Band, bands: Sequence[Band | None], traces: Sequence[Any],
             distance: float) -> tuple[float, float] | None:
    """The drivable corridor at `distance`, in `primary`'s frame — every piece of evidence, unioned.

    The evidence is the bands of the folders the two joining sectors were recorded in (their on-road
    laps) **and** the two laps' own positions at that distance: both are tarmac the driver drove, and
    the join is a lane change between them. `None` when nothing measured this distance at all.
    """
    low: float | None = None
    high: float | None = None
    for band in bands:
        if band is None:
            continue
        cell = _shifted(band, primary, distance)
        if cell is None:
            continue
        low = cell[0] if low is None else min(low, cell[0])
        high = cell[1] if high is None else max(high, cell[1])
    for trace in traces:
        x = trace.at("x_m", float(distance))
        z = trace.at("z_m", float(distance))
        if x is None or z is None:
            continue
        offset = primary.offset(distance, float(x), float(z))
        if offset is None:
            continue
        low = offset if low is None else min(low, offset)
        high = offset if high is None else max(high, offset)
    if low is None or high is None:
        return None
    return (low, high)


def turn(band: Band, distance: float, window: float = 8.0) -> float:
    """How far the band's reference line turns across `distance ± window`, radians (0–π)."""
    before = band.angle(distance - window)
    after = band.angle(distance + window)
    return abs((after - before + math.pi) % (2 * math.pi) - math.pi)


def _nearest_station(primary: Band, distance: float, x: float, z: float) -> float | None:
    """The station on `primary`'s reference line this point is nearest to, near the join.

    A join sample is a few metres to the side of the reference and at most a couple of metres along
    from the boundary; measuring its offset at the boundary's own station would read part of the
    along-track bulge as if it were lateral. The band's own 2 m grid is searched either way.
    """
    grid = primary.grid
    start = bisect.bisect_left(grid, float(distance) - WINDOW_M)
    stop = bisect.bisect_right(grid, float(distance) + WINDOW_M)
    best: float | None = None
    best_d = float("inf")
    for index in range(max(0, start), min(len(grid), stop)):
        station = float(grid[index])
        base = primary.base(station)
        if base[0] is None or base[1] is None:
            continue
        along = (float(x) - base[0]) ** 2 + (float(z) - base[1]) ** 2
        if along < best_d:
            best, best_d = station, along
    return best


# ------------------------------------------------------------------------------------------- the join
def geometry(distance: float,
             before: tuple[float, float], after: tuple[float, float],
             direction_before: tuple[float, float] | None = None,
             direction_after: tuple[float, float] | None = None, *,
             bands: Iterable[Band | None] = (), traces: Iterable[Any] = ()) -> dict[str, Any]:
    """The polyline a join is drawn as, and what it cost to keep it on the track.

    `before`/`after` are the two measured points — the outgoing stretch's last and the incoming
    stretch's first — and `distance` is the sector boundary between them, used to read the corridor
    and to decide whether the track turns there. `direction_before`/`direction_after` are the two
    laps' own directions of travel at their own ends (`direction()`); a missing direction falls back
    to the track's, then to the chord, so the join is always drawable. `bands` are the bands of the
    folders the two sectors were read from (either may be `None`), `traces` the two laps themselves.

    The answer is `{path, chord_m, path_m, clamped, corridor, banded, straight}`:

    * `path` — `[[x, z], …]` from `before` to `after` inclusive, world metres;
    * `chord_m` — how far apart the two measured points are (what v0.3.20 drew as one straight line);
    * `path_m` — the length of the drawn join;
    * `clamped` — how many of its samples had to be pulled back into the evidence;
    * `corridor` — `True` when at least one band measured this join, `False` when only the two laps
      themselves did (`None` would mean nothing did, and then no sample is moved);
    * `straight` — `True` on a straight, where the join is the two measured points and nothing else.
    """
    p0 = (float(before[0]), float(before[1]))
    p1 = (float(after[0]), float(after[1]))
    chord = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    known = [band for band in bands if band is not None]
    primary = known[0] if known else None
    fallback = unit(p1[0] - p0[0], p1[1] - p0[1])
    track = None
    if primary is not None:
        angle = primary.angle(distance)
        track = unit(math.cos(angle), math.sin(angle))
    t0 = direction_before or track or fallback
    t1 = direction_after or track or fallback
    if t0 is None or t1 is None or chord < STRAIGHT_M:
        # the two laps meet on the same spot (or nothing says which way they were going): there is
        # no join to draw, and inventing a wiggle would be drawing tarmac nobody drove
        return {"path": [[round(p0[0], 2), round(p0[1], 2)], [round(p1[0], 2), round(p1[1], 2)]],
                "chord_m": round(chord, 2), "path_m": round(chord, 2), "clamped": 0,
                "corridor": bool(known), "banded": bool(known), "straight": False}
    straight = bool(primary is not None
                    and turn(primary, distance) < math.radians(STRAIGHT_TURN_DEG))
    if straight:
        # the track does not turn here: a straight join is what the driver's rule allows, and the
        # two measured points are joined by the shortest honest line
        return {"path": [[round(p0[0], 2), round(p0[1], 2)], [round(p1[0], 2), round(p1[1], 2)]],
                "chord_m": round(chord, 2), "path_m": round(chord, 2), "clamped": 0,
                "corridor": True, "banded": True, "straight": True}
    count = max(MIN_POINTS, min(MAX_POINTS, int(math.ceil(chord / SAMPLE_M)) + 2))
    points = _hermite(p0, t0, p1, t1, chord, count)

    clamped = 0
    if primary is not None:
        rest = list(traces)
        for index in range(1, len(points) - 1):
            x, z = points[index]
            weight = min(1.0, min(index / count, 1.0 - index / count) / FADE)
            moved = False
            started: float | None = None
            # a point pulled to one station's edge may be nearest to another station where the band
            # is a little narrower; two passes settle it without ever moving the measured ends. The
            # last passes are the ones that only finish a sample the fade left outside the corridor.
            for _pass in range(6):
                station = _nearest_station(primary, distance, x, z)
                if station is None:
                    break
                cell = corridor(primary, known, rest, station)
                if cell is None or cell[1] - cell[0] < MIN_CORRIDOR_M:
                    break
                offset = primary.offset(station, x, z)
                if offset is None:
                    break
                if _pass >= FADE_PASSES and cell[0] <= offset <= cell[1]:
                    break
                # (2 cm, not a hair: the drawn point is rounded to the centimetre, and a point put
                # exactly on the edge could round to the wrong side of it)
                edge = min(0.02, (cell[1] - cell[0]) / 4.0)
                wanted = min(max(offset, cell[0] + edge), cell[1] - edge)
                if started is None:
                    started = offset
                # The fade belongs to the sample's place in the join (`index/count`), not to how many
                # passes it took to settle, so it is applied to the whole correction from the raw
                # offset once. And a sample the fade would leave **outside** the corridor is put on
                # it instead: nothing this module invents may lie outside the evidence, and the two
                # measured ends — which are the laps' own points and are never moved — are what the
                # fade is for, not a licence to draw off the track.
                target = started + (weight if _pass < FADE_PASSES else 1.0) * (wanted - started)
                # ... and never within the inset of either edge: the payload rounds the drawn point
                # to the centimetre, so a sample half a millimetre inside the corridor can print
                # 9 mm outside the band the page measures it against (the 16:03 drive, 5 600 m).
                target = min(max(target, cell[0] + edge), cell[1] - edge)
                shift = target - offset
                if abs(shift) <= 1e-9:
                    break
                # The correction is a **lane change**, so the sample moves sideways by `shift` —
                # `Band.offset` is a projection on the station's normal, so a shift of `s` along
                # that normal changes the offset by exactly `s`. `Band.point` would instead re-plot
                # the sample on the station's cross-section, which throws away where it is along
                # the track: a band's 2 m grid station and a lap's own 5600 m are up to a metre
                # apart, so on a join a decimetre wide that moved the sample further than the join
                # is long and could land it on the wrong side of the band the page then measures it
                # against (rig 2026-12-04, join 6->7 of the 16:03 drive).
                angle = primary.angle(station)
                x, z = (x - shift * math.sin(angle), z + shift * math.cos(angle))
                moved = True
            points[index] = (x, z)
            if moved:
                clamped += 1

    length = sum(math.hypot(later[0] - earlier[0], later[1] - earlier[1])
                 for earlier, later in zip(points, points[1:]))
    return {
        "path": [[round(x, 2), round(z, 2)] for x, z in points],
        "chord_m": round(chord, 2),
        "path_m": round(length, 2),
        "clamped": clamped,
        "corridor": bool(known),
        "banded": bool(known),
        "straight": False,
    }


def inside(band: Band, distance: float, points: Sequence[Sequence[float]]) -> list[bool | None]:
    """Per point of a join, is it inside `band` measured at its own nearest station?

    The test-side reading of what `geometry()` promises: a join point is measured where it actually
    is along the track, not at the boundary's station, so this uses the same nearest-station rule.
    The two measured ends are the laps' own points and are not moved; they may sit outside a band
    measured from other laps, and the answer says so instead of hiding it.
    """
    out: list[bool | None] = []
    for point in points:
        x, z = float(point[0]), float(point[1])
        station = _nearest_station(band, distance, x, z)
        if station is None:
            out.append(None)
            continue
        out.append(band.inside(station, x, z))
    return out
