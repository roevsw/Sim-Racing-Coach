"""G44 — the ideal lap as **one more line** the Lines tab can draw, spliced from its own sectors.

The driver's words (2026-12-02, item G44): *"Show it as one more line I can tick, like the PB. Give it
its own colour and leave it unticked when the page opens. … Build it only from native recordings,
since SimHub drives have no x/z. On a SimHub-only drive, say why there is no line and name the native
drive that has one, the way G35e does for the PB. If the ideal lap mixes sectors from different laps
or drives, join them into one line and mark where each sector starts. Hovering a sector should say
which lap and drive it came from. It must match the Report's ideal-lap sentence (G43): same sectors,
same time."*

`analysis.theory.theoretical_best` answers *what* the ideal lap is: the best of each 200 m sector, and
for each sector the lap that drove it fastest. Nobody drove it, so no recording holds its x/z — the
line has to be **spliced**: sector by sector, each stretch of tarmac drawn from the lap the sector was
measured on. This module is that splice, and nothing else: it renders nothing, it decides no
placement, and it never re-derives the ideal lap.

**The answer is the Report's own object, from the Report's own call.** `ideal_lap()` makes exactly the
call `core/serve._ideal_line()` makes — `theoretical_best(folder, folders=list_session_folders(
serve.SESSIONS_DIR))`, the default `conditions="same"` — and hands the object back, so the time this
line's legend prints and the time the Report's sentence prints are one number and not two. Its grid
cache is per folder identity and on disk (`analysis.theory.STORE_VERSION`), so the second call is
cheap; and the sectors this module draws are `ideal.sectors`, in that order, without dropping one.

**Native recordings only (B7).** A SimHub window records no `x_m`/`z_m`, so a sector measured in one is
drawn from the native copy of the same drive — `laps.pb._native_of`, which is `laps.pb`'s own rule for
"the other window of this one afternoon" (`_same_drive`), never a path guess.

**A gap is drawn as a gap (G47).** When a sector's drive has no native recording on disk there is
nothing to draw that stretch from, and the driver's decision (2026-12-02) is that the rest of the line
is drawn and the hole is marked: the entry carries `runs` — one per unbroken stretch of measured
tarmac — with a hole between two runs wherever a sector could not be drawn, `gaps` saying which sectors
the hole covers and which drives recorded no x/z, and a `gap` mark at each side so the break reads as a
break at any zoom. No chord is ever drawn across a hole and **no point of the arrays lies inside one**,
which is what keeps a straight line from pretending it was measured there. The line's time is still the
Report's: the sum counts every sector, so the map is missing tarmac and not time (`gap_sentence` prints
that sentence with the sectors' numbers, the drives' names and the time). Only when *no* sector can be
drawn is there no line at all, and then the page says that instead (`no-line`).

**At a join the line changes lap where the two laps' lines meet (G48).** The ideal lap is spliced, so
between two sectors the pen has to move from one lap's line to another's — the rig's Sebring at
2800 m: sector 14 (lap 3) ends 15.5 m outside the best line and sector 15 (lap 4) starts 3.5 m
inside. Until v0.3.23 the change was made at the 200 m boundary itself, so the line stepped sideways
there: the driver measured 1.86 m sideways within half a metre of road at the Nordschleife's T4 and
answered (2026-12-03) *"this has to be a straight line, because we are joining 200 m sections from
different laps that is why it look like a lane change"*. The lane-change blend was rejected as the
drawing. So the drawn line now **changes lap where the two laps' own lines cross**
(`core.ideal_joins.switch`: the station where their lateral offsets change sign, searched ±100 m
around the boundary and bisected to 5 cm); where they never cross, it changes at their closest
approach if that is a decimetre or less, and otherwise the residual is **spread** over the shortest
run whose extra angle is no more than the two laps' own direction change over the same metres — with
the numbers reported (`joins_blend`, `blend_widest_m`, `blend_steepest_deg`, `joins_over_rule`).

The time is still the sectors': a `join` records the boundary the **time** changes at (`d`), the
station the drawn line changes lap at (`switch_m`, and how far that is from the boundary), how far
apart the two recordings are at the boundary (`jump_m`, J3's number) and at the switch (`meet_m`),
and the pen's move there (`path`, `path_m`, and `step_side_m` — the part of it that is across the
road, which is the part a driver reads as a step). The hover says all of it.

**And "meet" means the two recordings' positions (G48, v0.3.28).** The rig's 2026-12-06 check measured
the drawn ideal **jumping 43.6 m in one step** at Sebring's T9 (2 815.1 -> 2 815.6 m) while every join
in the payload said `rule_met: true`: the switch had been found where the two laps' **lateral offsets**
agreed, and on a hairpin's two parallel legs those agree at every station while the cars are 24 m
apart. So a join is now a **pair** of stations — the outgoing lap's and the incoming lap's for the one
place where their positions are within a few metres (`join.switch_m` and `join.switch_after_m`, with
`join.meet_pair_m` between them) — that pair may not reach past the two sectors it joins (a switch
that did starved the sector beside it, which is where the 43.6 m step came from and why the rig could
see the step and no join), and where nothing meets the join is refused by name. The payload's
`distance_m` steps by the two axes' disagreement at that pair, which is the truth about two
recordings; it stays one increasing axis, so it may step forward and never back.

**The line is one continuous line.** The driver's decision of 2026-12-03: *"the join for ideal line
still do not connect. the ideal line has to be a continuous line. this is like the line breaks which
makes zero sense."* So nothing about a join is drawn as its own element: no dashed stretch, no ring,
no dot, no paragraph — the entry carries no `breaks` at all, the switch's two ends are consecutive
points of the same solid path, and a spread's points are points of that path too.

**Every drawn point is inside the band it was measured from (G48).** The line's points are the laps' own
recorded positions, and "inside the track" is the driver's rule — `analysis.track_limits.band` is the
evidence. But that band is a 2 m grid, smoothed over 16 m, whose cell offsets are measured from each
lap's rows on that lap's **own** distance axis: a point of a lap that is in the band's evidence can
still sit a decimetre or two outside the cell the page measures it against (the development 16:03
Nordschleife line: 132 of 1149 points, the widest 0.16 m, where the band is 0.86 m wide; the rig found
the same fault at 8400 m on `2026-12-01_0503_…-2`). So every point is pulled back inside the band of
the drive that recorded that stretch, along the station's own normal, by exactly the amount it was
outside — and `BAND_INSET_M` inside the edge, so that the payload's decimetre rounding cannot put it
out again. Clamping moves a point by decimetres; it never redraws the line somewhere the driver did
not go. The entry counts them (`band_fixed`, `band_shift_m`), so the number is on the record.

**And it only moves a point to a station that can reach it (G48, v0.3.27).** The v0.3.26 rule accepted
a point on **any** station's corridor and then pulled the next one back to the *nearest* station's
cross-section — and on the rig's Sebring drive, where the two legs of T9 are a few metres apart and the
two laps' distance axes drift 44 m through the hairpin, those are different pieces of road. The rig
measured the result: `band_shift_m` **43.76 m**, `band_wide` 29, the drawn line leaving both recorded
laps in a visible zig-zag at the apex (2026-12-05, step 8). So the accept and the clamp ask one
question now (`analysis.track_limits.Band.speaks_for`): a station more than its own corridor's reach
from the point says nothing about it, neither "held" nor "pull it here" — and if no station that can
reach it holds it, the point is drawn where the lap put it, because `BAND_GUARD_M` is what a clamp may
move and the recording is better evidence than a 2 m grid over a hairpin.

**The number the page quotes is the gap, not the lane change (J3).** `jump_m` is the distance between
the two laps' own recorded positions at the join — read from the recordings, never from the drawn
points, so G48's band clamp cannot change the number the driver reads — the quantity `analysis.drivable.join` bounds at
`JOIN_POS_M`, so the line the page draws and the rule that keeps the ideal drivable are measured with
one number. The drawn join is *longer* than that (`path_m`, a lane change bowed along the track) and
the two are never interchanged. Until v0.3.21 they were: the outgoing stretch's last drawn point was
dropped when the incoming stretch started on the same decimetre, so the pen's move at a join was a
whole decimated sample of the recorder's grid — 20.6 m on the Nordschleife, where the laps are 0.1 m
apart — and the page printed that as "22.7 m apart" (rig 2026-12-04, and 14 of the 29 joins over 8 m).
Keeping that point (one decimetre before the boundary) makes the join the gap it is.

**One line, one axis.** For each sector in order, the points are the measured lap's own decimated
samples inside `[from_m, to_m]` (`charts._grid`, the very decimation the Lines tab draws each lap
with) plus an exact point at each end, interpolated from that lap's rows by `LapTrace.at`. The join
point is emitted once — the sector that *starts* there owns it — so `distance_m` is strictly
increasing from 0 to the track length, and `marks` says where each sector begins. Every point carries
its `offset_m` against the current drive's reference line, measured by `analysis.charts._lateral()`
on a frame built the way `core.pb_overlay._offsets_against()` builds it, so the hover reads the ideal
line in the same metres as every other line.

**Provenance, per sector.** The entry carries `sectors`: for each one, its number, its stretch, its
time, the lap, the session and the folder it was measured in, that folder's `source`, and the folder
the x/z were read from (`read_folder`, with `from_native` when that is the drive's native copy). The
page's hover prints the sector, the lap and the drive from that list — one answer, in Python, rather
than a second one in the script.

**When there is no line.** `build_line()` returns the entry or the one sentence that says why there is
none: the Report's own reason when the sum may not be quoted or is not a whole lap (G35d), the G35e
sentence when the drive on screen recorded no x/z — naming **the folder that holds the ideal's line**,
which is the folders its sectors were measured in and not necessarily this drive — and, when not one
sector of the ideal can be drawn, the drives that recorded no x/z. A drive that can draw *some* of the
line is none of these: it gets the line with its holes marked (`gap_note`, G47). `lines_body()` prints
the reason and the gap sentence where the driver reads them **without** `?withideal=1` — G47, rig
2026-12-02: "the reason appears only when `?withideal=1` is typed in the address bar" — while the line
itself is still drawn only when the box is ticked, so a page without the switch draws the same lines it
always did.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from analysis import charts, timeloss, track_limits
from analysis.theory import SectorBest, TheoreticalBest, theoretical_best
from core import ideal_joins
from core.session import list_session_folders, summary
from laps import pb as laps_pb
from laps.pb import _clock

#: The key a Lines payload gets when the ideal lap was asked for, and the flag on the entry itself.
IDEAL_KEY = "ideal"

#: The ideal line's own colour: none of the eight lap colours (`serve_tabs.COLOURS`, which the PB
#: takes by index as one more lap) and not the PB's. The driver will judge the look on the rig.
IDEAL_COLOUR = "#ea580c"

#: The mark on the line where a sector starts — "a small tick on the line" (the driver's words).
SECTOR_MARK = "sector"

#: G47: the mark at each side of a hole — a ring, so the driver sees that the line stops because the
#: recording stops, not because the lap ended.
GAP_MARK = "gap"

#: G48 (2026-12-03, the release after v0.3.22): the ideal line is **one continuous line**. A join is
#: part of it — the lane change `core.ideal_joins` measures is drawn in the same solid path — so there
#: is no ring, no dash, no dot and no threshold behind one. What is left of the marks is the hover,
#: which names the stretch under the pointer.
#:
#: How far inside its band a pulled-back point is put, in metres. It has to cover the payload's own
#: rounding: `x_m`/`z_m` are rounded to the decimetre, which moves a point's lateral offset by up to
#: 0.071 m (a diagonal of two 0.05 m roundings), so a point put **on** the band's edge could print
#: outside it. A tenth of a metre inside the edge is enough, and on a band narrower than four times
#: this the inset shrinks to a quarter of the width instead of overshooting the other edge.
BAND_INSET_M = 0.1

#: G48's fallback (`kind="blend"`): how far apart the points of a spread residual are put, metres.
#: A spread is a straight line in the lateral offset, so ten metres is already smoother than the
#: payload's own decimation (17 m on the Nordschleife) — and the run itself is 20–180 m long.
BLEND_SAMPLE_M = 10.0

#: How many times a point is rounded and re-clamped before it is drawn as it is. Each pass can only be
#: needed because rounding the clamped value moved it by a millimetre; a point inside a band narrower
#: than a decimetre cannot be guaranteed by any decimetre grid, and the page's 0.1 m rounding is the
#: allowance the band test makes for exactly that.
BAND_TRIES = 3

#: The furthest the clamp may ever move a recorded point, metres (G48, v0.3.27). The clamp is a guard
#: for the decimetre the payload's own rounding and `BAND_INSET_M` can lose, and half a metre is well
#: past that: a bigger move is not rounding, it is the band and the line disagreeing about which
#: cross-section the point is on, and there the recording is the truth (the rig's Sebring T9,
#: 2026-12-05: `band_shift_m` 43.76 m, `band_wide` 29, the drawn line pulled off both recorded laps at
#: the apex). A point the band cannot place is drawn where the lap put it — the band is evidence, and a
#: 2 m grid over a hairpin is not better evidence than the driver's own row. Measured here, the largest
#: move the band really needs is 0.23 m (`2026-11-29_1603` Nordschleife, a lap 1.35 m outside a 1.25 m
#: corridor), and the moves this refuses are the rig's 0.3-43.8 m and the Sebring-shaped test
#: fixture's 0.98-2.27 m.
BAND_GUARD_M = 0.5


# ------------------------------------------------------------------------------------------ the answer
def report_folders() -> list[Path]:
    """The folder set the Report's own ideal-lap sentence is built from.

    `core/serve._ideal_line()` asks `theoretical_best(folder, folders=list_session_folders(
    SESSIONS_DIR))`; the Lines tab has to ask the same question of the same folders or the two pages
    would be quoting two different laps. `SESSIONS_DIR` is read from the module at call time, so a
    test (or an import) that points the app at another folder points both pages there.
    """
    from core import serve

    return list_session_folders(serve.SESSIONS_DIR)


def ideal_lap(folder: str | Path | None) -> TheoreticalBest | None:
    """**The Report's own ideal lap** for `folder` — the same call, so the same sectors and time.

    A drive whose grid cannot be measured answers `None`, exactly as `_ideal_line()` prints nothing.
    Nothing is caught that the Report would not catch: a page without the line is not an error.
    """
    if folder is None:
        return None
    try:
        return theoretical_best(Path(folder), folders=report_folders())
    except Exception:                      # no ideal is a page without the line, never a 500 (§13 D1)
        return None


def ideal_label(ideal: TheoreticalBest | None) -> str:
    """`ideal 1:42.013` — the tick box's label and the legend's name, from one place."""
    time_s = getattr(ideal, "time_s", None)
    return f"ideal {_clock(time_s)}" if isinstance(time_s, (int, float)) else "ideal"


# ---------------------------------------------------------------------------------------- the folders
def _answers(folders: Sequence[str | Path] | None) -> dict[str, dict[str, Any]]:
    """`{folder: its summary}` for the folders the ideal was asked over, read once (`laps.pb`'s own).

    `laps.pb._corpus` is the cache `theoretical_best` itself reads (`identity`, `qualifying`,
    `_same_drive`, `one_copy` are its answers), so resolving a sector's native copy costs a dictionary
    lookup and not a second read of the sessions folder.
    """
    if not folders:
        return {}
    book = laps_pb._corpus(list(folders))
    return {str(folder): (book.answer(folder) or {}) for folder in book.folders}


def _folder_name(folder: str | Path | None) -> str:
    """The last component of a folder path — how G35e names a drive on the page."""
    text = str(folder or "").rstrip("/\\")
    return text.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]


def _native(folder: str | Path, answers: dict[str, dict[str, Any]]) -> Path | None:
    """The native copy of `folder`'s drive (or `folder` itself when it is native), else None.

    `laps.pb._native_of` is the one rule for "the other window of this drive": same car, track and
    layout, same afternoon (`_same_drive`), the native source kept — the rule the PB already uses to
    find the copy of a SimHub lap that has x/z (G35 (a), B7). A path is never guessed from a name.
    """
    folder = Path(folder)
    answer = answers.get(str(folder)) or {}
    if not answer:
        try:
            answer = summary(folder) or {}
        except Exception:                  # an unreadable folder is not a native copy (§13 D1)
            return None
    found = laps_pb._native_of(folder, answer, [Path(key) for key in answers], answers)
    return None if found is None else Path(found)


# ------------------------------------------------------------------------------------- the reference
def _frame(folder: str | Path | None) -> tuple[list[float], list[Any], list[Any], list[float]] | None:
    """The drive on screen's reference line as `charts.lines()` measures it: distances, x, z, heading.

    The same preamble `core.pb_overlay._offsets_against()` uses (`charts._grid`, `charts._channel_at`
    and the centred difference for the heading), so an ideal point's `offset_m` and a lap's are
    measured on one frame. `None` when this drive has no reference line at all — a SimHub recording
    carries no x/z and there is nothing to be "1.2 m outside" of.
    """
    if folder is None:
        return None
    try:
        loaded = timeloss.load_chart_laps(folder, [])
    except Exception:                      # an unreadable drive has no reference line (§13 D1)
        return None
    reference = loaded.reference
    if reference is None:
        return None
    grid = charts._grid(reference)
    xs = charts._channel_at(reference, "x_m", grid)
    zs = charts._channel_at(reference, "z_m", grid)
    if not any(value is not None for value in xs) or not any(value is not None for value in zs):
        return None
    heading: list[float] = []
    for index in range(len(grid)):
        before = max(0, index - 1)
        after = min(len(grid) - 1, index + 1)
        dx = (xs[after] or 0.0) - (xs[before] or 0.0)
        dz = (zs[after] or 0.0) - (zs[before] or 0.0)
        heading.append(math.atan2(dz, dx))
    return grid, xs, zs, heading


def _band(folder: str | Path, cache: dict[str, Any]) -> Any:
    """The drivable band of `folder`, measured once per line (`analysis.track_limits.band`).

    G48's boundary: the corridor the driver's own on-road points prove, cached on the folder's
    identity by `track_limits` itself. A drive that gives no band (a SimHub window, a folder with no
    valid timed lap, one unreadable lap) contributes no width — the join then falls back to the two
    laps' own positions, which are the other half of the evidence.
    """
    key = str(folder)
    if key not in cache:
        try:
            cache[key] = track_limits.band(Path(folder))
        except Exception:                  # a band that cannot be measured bounds nothing (§13 D1)
            cache[key] = None
    return cache[key]


def _shift_gap(before: Any, after: Any, edge_m: float, switch_m: float) -> float | None:
    """How far the drawn line sits from the line the sector's time comes from, over a moved switch.

    When a join's switch lands away from the 200 m edge, the stretch between the edge and the switch is
    drawn from one lap while the time is the other sector's. The driver's rule (2026-12-04) asks the
    hover to say how far apart those two lines are there — so it is measured here, from the two
    recordings' own positions, at most every metre, and the widest is the number quoted. `None` when the
    switch did not move (the two lines meet where the time changes) or either lap has no position.
    """
    if before is None or after is None or abs(float(switch_m) - float(edge_m)) < 1.0:
        return None
    low, high = sorted((float(edge_m), float(switch_m)))
    step = max(1.0, (high - low) / 200.0)
    worst = 0.0
    seen = False
    station = low
    while station <= high + 1e-9:
        one = (before.at("x_m", station), before.at("z_m", station))
        two = (after.at("x_m", station), after.at("z_m", station))
        if None not in (*one, *two):
            seen = True
            worst = max(worst, math.hypot(float(one[0]) - float(two[0]), float(one[1]) - float(two[1])))
        station += step
    return round(worst, 1) if seen else None


def _into_band(band: Any, distance: float, x: float, z: float) -> tuple[float, float] | None:
    """`(x, z)` pulled back inside `band` at the station it is nearest to, or `None` when inside it.

    The band is asked where the point **is**, not where its own distance axis says (`Band.station`,
    the rule `core.ideal_joins` draws its joins with, and the rule the band itself is now measured
    by, `analysis.track_limits._measure`). That is the framing fix of G48's second decision
    (2026-12-03): a lap's `d` and the reference lap's `d` are distances along two different lines, so
    at 18 777 m on the Nordschleife the same corner is up to nine metres apart on the two axes — and
    asking the band at the payload's own distance read a point 25 m off the line where it was 3.5 m.
    Measured where it is, a point of the band's own evidence is inside its cell to the decimetre.

    `analysis.track_limits`' own arithmetic, in the direction that keeps a point where it is along the
    track: `Band.offset` is a projection on the station's normal, so moving the point by `shift` along
    that normal changes its offset by exactly `shift` — `Band.point` would instead re-plot it on the
    station's cross-section and throw away where it is along the track (`core.ideal_joins` spells out
    why that matters on a 2 m band grid). A band cell with no width measured, or one this drive does
    not have, answers `None`: there is nothing to clamp to, and a caller draws the point as it is.
    """
    if band is None:
        return None
    if band.holds(float(distance), x, z):
        # the corridor holds this point at some station that can reach it: it is on tarmac the
        # driver's own laps prove, and there is nothing to pull back. Asking only the *nearest* station
        # answers for the wrong piece of road where a circuit runs beside itself — Sebring's hairpin,
        # where the rig measured a point on the road pulled back 2.01 m (G48, v0.3.24 check step 2).
        return None
    station = band.station(float(distance), x, z, window_m=track_limits.BAND_SEARCH_M)
    if station is None:
        return None
    if not band.speaks_for(float(station), x, z):
        # ... and the station this point would be pulled back to must be one that can reach it too
        # (G48, v0.3.27). On the rig's Sebring drive the nearest cell inside the ±10 m distance window
        # was 25-40 m up the road at the hairpin (its two legs run side by side and the two laps'
        # distance axes drift 44 m through a hairpin), so a *perpendicular* offset of a few metres was
        # read across the wrong cross-section and the point was dragged to it — `band_shift_m` 43.76 m
        # and the visible zig-zag at T9's apex (2026-12-05 check, step 8). A point this station cannot
        # reach is not measured across it: the recording is the truth and the point is drawn where the
        # lap put it. This is the decimetre guard the clamp is *for*; it was never a redrawing.
        return None
    low, high = band.at(station)
    if low is None or high is None:
        return None
    offset = band.offset(station, x, z)
    if offset is None:
        return None
    width = float(high) - float(low)
    if low <= offset <= high:
        return None                    # inside the band: nothing to pull back, not even by the inset
    inset = min(BAND_INSET_M, width / 4.0)
    target = min(max(offset, low + inset), high - inset)
    shift = target - offset
    if abs(shift) > BAND_GUARD_M:
        # the move is bigger than the rounding this clamp exists for: the band's cell is not this
        # point's cross-section, and the recording is the better evidence (v0.3.27, `BAND_GUARD_M`)
        return None
    angle = band.angle(station)
    return (float(x) - shift * math.sin(angle), float(z) + shift * math.cos(angle))


def _drawn_point(band: Any, distance: float, x: float, z: float) -> tuple[float, float]:
    """One payload point: rounded to the decimetre, then pulled inside `band` where it was outside.

    The page draws decimetres (`x_m`/`z_m` are rounded to 0.1 m), so the rounding comes **first** and
    the clamp works on the value the page really draws: that is what makes "every drawn point is
    inside the band of the drive that recorded that stretch" a property of the payload and not of
    numbers nobody ever sees. `BAND_INSET_M` inside the edge covers the rounding's own 0.071 m, and a
    correction smaller than half a decimetre cannot be drawn on this grid at all — the band is then
    narrower than the resolution the payload prints at, which is what the band test's own 0.1 m
    allowance is for. A cell of zero width is one driven line (`analysis.track_limits` measures it
    that way and `core.ideal_joins` refuses to treat it as a wall), so there the loop simply stops.
    """
    px, pz = round(float(x), 1), round(float(z), 1)
    for _ in range(BAND_TRIES):
        moved = _into_band(band, distance, px, pz)
        if moved is None:
            return (px, pz)
        nx, nz = round(moved[0], 1), round(moved[1], 1)
        if (nx, nz) == (px, pz):
            return (px, pz)              # this band is finer than the page's decimetre
        px, pz = nx, nz
    return (px, pz)


# ---------------------------------------------------------------------------------------- the splice
@dataclass(frozen=True)
class IdealDraw:
    """What one splice produced: the Lines entry, or the one sentence saying why there is none."""

    #: the entry to append to `lines["laps"]`, or `None`
    entry: dict[str, Any] | None = None
    #: why there is no line, in words the page prints (never a bare code)
    reason: str | None = None
    #: one provenance record per sector, in the ideal lap's own order
    sectors: tuple[dict[str, Any], ...] = ()
    #: the folders the x/z were read from, in the order they were first needed
    read: tuple[str, ...] = ()
    #: of those, the ones that are a drive's native copy standing in for a SimHub recording
    native: tuple[str, ...] = ()
    #: the sectors that could not be drawn, in the ideal lap's own order
    undrawn: tuple[int, ...] = ()
    #: G47: the holes in the line — one per unbroken stretch of sectors no recording can draw, each
    #: `{first, last, sectors, from_m, to_m, folders, names}`, in track order
    gaps: tuple[dict[str, Any], ...] = ()
    #: which answer this is: `""` the whole line draws, `"gaps"` it draws with holes, `"no-line"` not
    #: one sector draws, `"no-frame"` this drive has no x/z, `"untrusted"` the sum may not be quoted
    #: (G35d/G35b), `"no-ideal"` `theoretical_best` answered `None`
    kind: str = ""

    @property
    def added(self) -> bool:
        return self.entry is not None

    @property
    def drawable(self) -> bool:
        """G47: is there a line to offer here — a whole one, or one with its holes marked?"""
        return self.kind in ("", "gaps")


def _sector_note(sector: SectorBest) -> str:
    """`sector 3 (400–600 m)` — how the page names one sector in a sentence."""
    return f"sector {sector.sector} ({sector.from_m:.0f}–{sector.to_m:.0f} m)"


def _points(trace: Any, grid: Sequence[float], from_m: float, to_m: float
            ) -> list[tuple[float, Any, Any]]:
    """One lap's stretch of line between two distances: its own samples plus both ends.

    The distances are the lap's own decimated grid (`charts._grid`, the same decimation the Lines tab
    draws that lap with), rounded to a decimetre as `charts.lines()` rounds them; `from_m` and `to_m`
    are added by interpolation (`LapTrace.at`) so that a stretch begins and ends exactly where it is
    told to — the sector's boundary (G44/G47) or, since G48's second decision, the station where the
    drawn line changes from this lap to the next one (`core.ideal_joins.switch`).

    G48 (2026-12-03) used to hand this the whole 200 m sector; the drawn stretch is now the part of
    the sector the line really follows that lap, which is not the same thing at a join: the time is
    still the sector's, the drawn stretch is not exactly the sector, and the hover says so.
    """
    out: list[tuple[float, Any, Any]] = []

    def push(distance: float) -> None:
        # the distance is rounded **before** the position is read, so a reader that interpolates at
        # the payload's own `distance_m` gets the payload's own `x_m`/`z_m` back, to the millimetre
        value = round(float(distance), 1)
        if out and value <= out[-1][0]:
            return                          # the join point is emitted once, by the sector it opens
        out.append((value, trace.at("x_m", value), trace.at("z_m", value)))

    push(from_m)
    for distance in grid:
        if from_m < distance < to_m:
            push(distance)
    push(to_m)
    return out


def _number_runs(numbers: Sequence[int], limit: int = 4) -> str:
    """`7–9, 13, 15–17` — the sectors of one hole, as the driver reads them, cut to `limit` runs."""
    runs: list[tuple[int, int]] = []
    for number in sorted(numbers):
        if runs and number == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], number)
        else:
            runs.append((number, number))
    words = [f"{first}" if first == last else f"{first}–{last}" for first, last in runs]
    if len(words) > limit:
        shown = sum(last - first + 1 for first, last in runs[:limit])
        return ", ".join(words[:limit]) + f" and {len(numbers) - shown} more"
    if len(words) == 1:
        return words[0]
    return ", ".join(words[:-1]) + " and " + words[-1]


def _word_list(items: Sequence[str], limit: int = 3) -> str:
    """`A and B` — up to `limit` names, then `and N more`."""
    items = list(items)
    if not items:
        return ""
    if len(items) > limit:
        return f"{', '.join(items[:limit])} and {len(items) - limit} more"
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


def _add_hole(holes: list[dict[str, Any]], sector: SectorBest, name: str) -> dict[str, Any]:
    """One more sector nothing can draw for: extend the hole it continues, or open a new one.

    `holes` is built in the ideal lap's own order, so "continues" is simply "the last hole ends on the
    sector before this one" — two neighbouring sectors no recording covers are one stretch of missing
    tarmac, however many drives are named in it.
    """
    if holes and holes[-1]["last"] == int(sector.sector) - 1:
        hole = holes[-1]
        hole["last"] = int(sector.sector)
        hole["sectors"].append(int(sector.sector))
        hole["to_m"] = float(sector.to_m)
    else:
        hole = {"first": int(sector.sector), "last": int(sector.sector),
                "sectors": [int(sector.sector)],
                "from_m": float(sector.from_m), "to_m": float(sector.to_m),
                "names": [], "folders": []}
        holes.append(hole)
    if name not in hole["names"]:
        hole["names"].append(name)
    if str(sector.folder) not in hole["folders"]:
        hole["folders"].append(str(sector.folder))
    return hole


def _gap_stretches(bad: Sequence[tuple[SectorBest, str]]) -> list[dict[str, Any]]:
    """The holes in the line, from the sectors no recording can draw (G47)."""
    holes: list[dict[str, Any]] = []
    for sector, name in bad:
        _add_hole(holes, sector, name)
    return holes


def _where(gaps: Sequence[dict[str, Any]]) -> str:
    """`7–9 (1200–1800 m), 13 (2400–2600 m) and 33 more` — where the holes are, in track order."""
    named = [f"{_number_runs(hole['sectors'])} ({hole['from_m']:.0f}–{hole['to_m']:.0f} m)"
             for hole in list(gaps)[:3]]
    left = sum(len(hole["sectors"]) for hole in list(gaps)[3:])
    if left:
        return f"{', '.join(named)} and {left} more"
    return _word_list(named, limit=3)


def _who(gaps: Sequence[dict[str, Any]]) -> str:
    """`A and B` — the drives whose sectors have no x/z, however many holes each one is in."""
    names: list[str] = []
    for hole in gaps:
        for name in hole["names"]:
            if name not in names:
                names.append(name)
    return _word_list(names)


def gap_sentence(gaps: Sequence[dict[str, Any]], ideal: TheoreticalBest) -> str:
    """G47: what the line is missing, whose recording it is missing from, and that the time still holds.

    One sentence for the page: the sectors, the drives that recorded no x/z (B7), how much of the line
    is drawn, and that the Report's number is the whole lap's — the driver must not have to guess
    whether a broken line has quietly become a shorter lap.
    """
    total = len(ideal.sectors)
    missing = sum(len(hole["sectors"]) for hole in gaps)
    drawn = total - missing
    where, who = _where(gaps), _who(gaps)
    if missing == 1:
        return (f"Sector {where} of the ideal lap has no x/z to draw it: it was measured in {who}, "
                f"which recorded no x/z and has no native recording of that drive on disk. The "
                f"rest of the line is drawn and breaks there; its time is still the Report's "
                f"{_clock(ideal.time_s)}, which counts that sector.")
    if len(gaps) == 1:
        return (f"{missing} of the ideal lap's {total} sectors have no x/z to draw them — sectors "
                f"{where}. They were measured in {who}, which recorded no x/z and has no native "
                f"recording of that drive on disk. The line is drawn over the other {drawn} sectors "
                f"and breaks at that stretch; its time is still the Report's {_clock(ideal.time_s)}, "
                f"which counts every sector.")
    return (f"{missing} of the ideal lap's {total} sectors have no x/z to draw them — sectors {where}. "
            f"They were measured in {who}, which recorded no x/z and have no native recording of "
            f"that drive on disk. The line is drawn over the other {drawn} sectors and breaks at each "
            f"of those stretches; its time is still the Report's {_clock(ideal.time_s)}, which counts "
            f"every sector.")


def _no_line_sentence(gaps: Sequence[dict[str, Any]], ideal: TheoreticalBest) -> str:
    """No sector at all can be drawn: say whose recordings they are, and draw nothing."""
    total = len(ideal.sectors)
    who = _who(gaps)
    if total == 1:
        return (f"The ideal lap cannot be drawn: its one sector was measured in {who}, which recorded "
                f"no x/z and has no native recording of that drive on disk.")
    return (f"The ideal lap cannot be drawn: not one of its {total} sectors has x/z to draw it — they "
            f"were measured in {who}, which recorded no x/z and have no native recording of that "
            f"drive on disk.")


def _held_folders(ideal: TheoreticalBest, answers: dict[str, dict[str, Any]]
                  ) -> tuple[list[tuple[Path, int]], int]:
    """The folders that hold the ideal lap's line, with how many sectors each one draws.

    A folder is one that recorded x/z — the sector's own, or the native copy of its drive
    (`laps.pb._native_of`, `_native`). `answers` is the corpus the ideal was answered over, so this
    is a lookup per sector and no lap read. The second value is how many sectors no recording can
    draw at all.
    """
    order: list[Path] = []
    counts: dict[str, int] = {}
    missing = 0
    for sector in ideal.sectors:
        read = _native(sector.folder, answers)
        if read is None:
            missing += 1
            continue
        key = str(read)
        if key not in counts:
            order.append(Path(read))
            counts[key] = 0
        counts[key] += 1
    return [(folder, counts[str(folder)]) for folder in order], missing


def _simhub_sentence(ideal: TheoreticalBest, folder: Path, answers: dict[str, dict[str, Any]]) -> str:
    """G35e's words for the PB, for the ideal lap: there is no line here, and here is one that has it.

    A SimHub recording carries no x/z (B7), so the ideal line would have nothing to be measured
    against on **this** drive — no reference line, no `offset_m`, no map. G35e's answer for the PB is
    to name the folder that does have the line, and the ideal lap's line is not in this drive at all:
    it is in the folders its sectors were measured in (`_held_folders`). So the sentence names them —
    one folder, or "N sectors in A … M sectors in B" — and the sectors no recording can draw are
    counted rather than hidden. Only when **no** sector's drive recorded x/z is there no line to name,
    and then the sentence says exactly that.

    A native recording that carries no positions either is named for what it is instead of being
    called a bridge.
    """
    native = _native(folder, answers)
    head = (f"The ideal lap — {_clock(ideal.time_s)} —" if getattr(ideal, "trusted", True)
            else "The ideal lap")
    if native is not None and Path(native) != Path(folder):
        # this very drive has a native copy: the line exists for the same afternoon, which is the
        # closest thing to "the same drive recorded natively" G35e names for the PB
        return (f"{head} has a line in {_folder_name(native)}, which recorded x/z; "
                f"open that drive's Lines tab to see it.")
    held, missing = _held_folders(ideal, answers)
    if held:
        total = len(ideal.sectors)
        if len(held) == 1:
            name, count = _folder_name(held[0][0]), held[0][1]
            where = (f"has a line in {name}" if count == total
                     else f"has {count} of its {total} sectors on a line in {name}")
        else:
            where = "has its line in " + " and ".join(
                f"{_folder_name(path)} ({count} sectors)" for path, count in held)
        note = ""
        if missing:
            word = "sector was" if missing == 1 else "sectors were"
            note = (f" The other {missing} {word} measured in a drive that recorded no x/z, so "
                    f"no single line covers the whole lap.")
        return f"{head} {where}, which recorded x/z; open that drive's Lines tab to see it.{note}"
    source = str((answers.get(str(folder)) or {}).get("source") or "")
    why = ("was recorded through SimHub, which records no x/z"
           if source and source not in laps_pb.NATIVE_SOURCES else "carries no x/z at all")
    return (f"{head} cannot be drawn here: this drive {why}, and no native recording of the same "
            f"drive is on disk to draw it from.")


def has_own_line(folder: str | Path | None) -> bool:
    """Does **this** drive carry the line an ideal would be drawn against? — `_frame`, named.

    The ideal lap is a splice of sectors, and every point of it is placed against the drive on
    screen's own reference line (`_plan`: no frame, no line — B7). So this is the one question whose
    answer **cannot** depend on the pool, and it costs this drive's channels and no other folder.

    That is why it is asked before the family's summaries (v0.3.34, the rig's 2026-12-08 §6). The
    rig's 16:04 Nordschleife drive is a SimHub window: its ideal lap exists (7:20.678) and its line is
    in the native 16:03 drive, so `/session/<id>/ideal` owes an empty answer — and spent **2.36-2.51 s
    on every ask** building the corpus of 97 drives to discover it. `core.serve_tabs.ideal_plan` asks
    this first now, so the empty answer costs the ideal's own (kept) answer and this boolean.

    `has_own_line` is deliberately not "can the line be drawn": an ideal whose every sector was
    measured in a drive that recorded no x/z has no line either, and *that* is a question about the
    pool (`_plan`'s `bad` sectors). This one only answers the half that is this drive's own.
    """
    return folder is not None and _frame(folder) is not None


def _plan(ideal: TheoreticalBest | None, folder: str | Path | None,
          folders: Sequence[str | Path] | None
          ) -> tuple[IdealDraw, dict[str, dict[str, Any]], Any]:
    """Everything about "can this line be drawn here" that costs **no lap read**.

    The page offers the ideal the moment it opens, and the driver decides whether to tick it: the
    answer to "is there a line to offer" must therefore cost the summary of the folders the ideal was
    already answered over (`laps.pb`'s cached corpus) and the reference lap `charts.lines()` has
    already parsed — not the six 25 km laps a splice reads.

    Three things are decided here, in the order the driver would ask them: may the sum be quoted at
    all (G35d), does the drive on screen have a line to be measured against (B7/G35e), and which
    sectors no recording on disk can draw. A hole is **not** a refusal (G47): `kind="gaps"` is a line
    to offer, with its holes marked and named. Only when not one sector can be drawn is there no line
    at all (`kind="no-line"`), and the sentence then names the drives that recorded no x/z.
    """
    if ideal is None:
        return IdealDraw(kind="no-ideal"), {}, None
    if not getattr(ideal, "trusted", True) or not getattr(ideal, "complete", True) or not ideal.sectors:
        # G35d: the Report prints no time for this sum, so there is no number to put on the line and
        # nothing to compare it with. Its own sentence is the reason the driver already reads there.
        return IdealDraw(kind="untrusted", reason=ideal.sentence()), {}, None
    # the Lines tab walks its own family, not the pool: a sector's copy-to-native pairing is an answer
    # within one car, track and layout (`laps.pb.identity`), so a folder of another track was read and
    # could never be used — 1.6 s a folder on the rig's pool (measured in v0.3.27)
    from analysis.theory import family as _family

    answers = _answers(_family(folder, folders) if folder is not None else folders)
    frame = _frame(folder)
    if frame is None and folder is not None:
        # B7: the drive on screen recorded no x/z, so a line has no frame to be measured in. G35e's
        # answer — name the folder that has one — is the honest one here too.
        return (IdealDraw(kind="no-frame", reason=_simhub_sentence(ideal, Path(folder), answers)),
                answers, frame)
    bad = [(sector, _folder_name(sector.folder) or "a drive") for sector in ideal.sectors
           if _native(sector.folder, answers) is None]
    holes = tuple(_gap_stretches(bad))
    undrawn = tuple(int(sector.sector) for sector, _name in bad)
    if bad and len(bad) == len(ideal.sectors):
        return (IdealDraw(kind="no-line", reason=_no_line_sentence(holes, ideal), gaps=holes,
                          undrawn=undrawn), answers, frame)
    if bad:
        return IdealDraw(kind="gaps", gaps=holes, undrawn=undrawn), answers, frame
    return IdealDraw(kind=""), answers, frame


def offer(ideal: TheoreticalBest | None, folder: str | Path | None = None, *,
          folders: Sequence[str | Path] | None = None) -> tuple[bool, str | None]:
    """`(is the ideal line offered here, the sentence saying why not)`.

    `(False, None)` is a drive with no ideal lap at all: the page says nothing, exactly as the Report
    prints no ideal-lap sentence for it. `(False, reason)` is an ideal that exists and cannot be
    drawn, and the page prints `reason` where the driver asked for the line. `(True, None)` covers a
    line with holes in it (G47): the driver gets the stretches the recordings have, with the holes
    marked and named by `gap_note`.
    """
    plan, _answers_, _frame_ = _plan(ideal, folder, folders)
    if plan.drawable:
        return True, None
    if ideal is None:
        return False, None
    return False, plan.reason


def gap_note(ideal: TheoreticalBest | None, folder: str | Path | None = None, *,
             folders: Sequence[str | Path] | None = None) -> str | None:
    """G47: the sentence naming the sectors the line has no x/z for, or `None` when it has them all.

    Costs what `offer()` costs — the corpus summaries, no lap read — because the page prints it
    whether or not the driver has ticked the box. That is the complaint it answers: rig 2026-12-02,
    *"the reason appears only when `?withideal=1` is typed in the address bar"*.
    """
    if ideal is None:
        return None
    plan, _answers_, _frame_ = _plan(ideal, folder, folders)
    if plan.kind == "gaps":
        return gap_sentence(plan.gaps, ideal)
    if plan.kind == "no-line":
        return plan.reason
    return None


def offer_and_note(ideal: TheoreticalBest | None, folder: str | Path | None = None, *,
                   folders: Sequence[str | Path] | None = None
                   ) -> tuple[bool, str | None, str | None]:
    """`offer()` and `gap_note()` from **one** plan: the page asks once, and prints both.

    The reason is `None` when the note already carries it, so a drive whose whole line is missing is
    told once on a page and never twice.
    """
    plan, _answers_, _frame_ = _plan(ideal, folder, folders)
    note = (gap_sentence(plan.gaps, ideal) if plan.kind == "gaps"
            else plan.reason if plan.kind == "no-line" else None)
    offered = plan.drawable
    reason = None if offered else (plan.reason if ideal is not None and plan.reason != note else None)
    return offered, reason, note


def _shorten(distances: list[float], xs: list[Any], zs: list[Any], offsets: list[Any],
             frame: tuple[list[float], list[Any], list[Any], list[float]] | None,
             body: float, previous: tuple[Any, ...] | None,
             band: Any = None) -> tuple[bool, float]:
    """Move the last drawn point back to one decimetre before `body`, on its own lap's line.

    The outgoing stretch's last intended point is that lap's own position **on** the boundary
    (`_points` pushes `sector.to_m` through `LapTrace.at`) and the incoming stretch's first point is
    the other lap's position at the same distance; the payload holds one point per distance, so one
    of them has to move. It is the older one, and it moves by the payload's own resolution — a
    decimetre — so the pen still reaches the boundary and what it then crosses is the distance
    between the two laps, not the recorder's decimation step (G48/J3, rig 2026-12-04: the page said
    "the widest here is 22.7 m" while the laps were 1.9 m apart).

    `(False, 0.0)` when there is no room for it (a grid denser than the decimetre) or the lap has no
    position there: the caller then drops the point, which is what v0.3.21 did to every join. The
    second value is how far G48's band clamp moved the point it wrote — 0.0 when it was inside its
    own band, which is the usual answer — so that the caller can count it with every other point.
    """
    if not distances or previous is None:
        return (False, 0.0)
    trace = previous[3]
    if trace is None:
        return (False, 0.0)
    back = round(float(body) - 0.1, 1)
    if len(distances) > 1 and back <= distances[-2]:
        return (False, 0.0)
    x = trace.at("x_m", back)
    z = trace.at("z_m", back)
    if x is None or z is None:
        return (False, 0.0)
    # the point is still one of the lap's own — a decimetre earlier — so it is clamped into that
    # stretch's band like every other drawn point (`band` is the outgoing folder's own band, G48)
    px, pz = _drawn_point(band, back, float(x), float(z))
    shifted = 0.0
    if (px, pz) != (round(float(x), 1), round(float(z), 1)):
        shifted = math.hypot(px - float(x), pz - float(z))
    distances[-1] = back
    xs[-1] = px
    zs[-1] = pz
    offsets[-1] = _offset(frame, back, px, pz)
    return (True, shifted)


def _own_point(trace: Any, distance: float) -> tuple[Any, Any]:
    """One lap's own recorded position at `distance`, as the payload rounds it — no clamp applied."""
    if trace is None:
        return (None, None)
    x = trace.at("x_m", float(distance))
    z = trace.at("z_m", float(distance))
    if x is None or z is None:
        return (None, None)
    return (round(float(x), 1), round(float(z), 1))


def _jump(before: tuple[Any, Any], after: tuple[Any, Any]) -> float | None:
    """How far the pen moves between two measured points, in metres, or `None` if one has no position."""
    if None in (before[0], before[1], after[0], after[1]):
        return None
    return math.hypot(float(before[0]) - float(after[0]), float(before[1]) - float(after[1]))


def build_line(ideal: TheoreticalBest | None, folder: str | Path | None = None, *,
               folders: Sequence[str | Path] | None = None) -> IdealDraw:
    """The ideal lap as the line the page draws, or the one sentence saying why it is not drawn.

    `folder` is the drive on screen: the ideal is drawn **in its frame** (`offset_m` against its
    reference line), and a drive with no x/z gets no line at all. `folders` is the corpus the ideal
    was answered over — the same list `theoretical_best` was given, so a sector's native copy is
    looked for exactly where the ideal lap looked for its sectors.

    G47: a stretch nothing on disk can draw is a **hole**, not the end of the line. The entry carries
    `runs` (one per unbroken stretch of measured tarmac), `gaps` (which sectors, which drives, and at
    which metres), a `gap` mark at each side of a hole — and no point of `distance_m`/`x_m`/`z_m`
    inside one, so no straight chord can be drawn across tarmac nobody recorded. G48: where two drawn
    stretches meet, the line changes lap where the two laps' own lines meet (`core.ideal_joins.switch`,
    ±100 m around the boundary) and `joins` records both sides, the boundary the **time** changes at
    (`d`), the station the **line** changes lap at (`switch_m`), how far apart the two recordings are
    at the boundary (`jump_m`) and at the switch (`meet_m`), and the pen's move (`path`, `path_m`, and
    `step_side_m` — the part of it that is across the road). **Nothing about a join is a break or a
    mark:** the switch's two ends are consecutive points of the same solid path, a spread's points are
    points of it too (the page still appends any `join.path` inner samples where `join.index` says), so
    `distance_m`/`x_m`/`z_m` is one unbroken line and the entry carries no `breaks` for anything on
    the page to stop at.

    J3: `jump_m` is the distance between the two laps **at the sector boundary**, read from their own
    rows — the same quantity `analysis.drivable.join` bounds at 20 m — and never the drawn points, so
    neither the band clamp nor the switch can move a number the driver reads. The pen's move at the
    switch is a different number (`path_m`, `step_side_m`); `jump_m` is the one the hover quotes for
    the edge, and `meet_m` the one for the place the line really changes lap.

    G48's band rule: every point this answers with is inside the band of the drive that recorded that
    stretch, measured at the station the point is nearest to (`Band.station` — the framing the driver
    asked to be fixed on 2026-12-03, `analysis.track_limits`). What is left for the clamp is the
    payload's own decimetre rounding, and `band_fixed`/`band_shift_m`/`band_wide` say how many points
    it moved, how far, and how many of those by more than a decimetre.

    G48, v0.3.28 (rig 2026-12-06): where the line changes lap it starts the incoming stretch on that
    lap's **own** station of the meeting (`switch_after_m`), so the pen does not move tens of metres
    sideways; where a switch would move past the two sectors it joins it is searched again inside them
    (the sector it would starve is what the rig's 43.6 m jump was made of); and where the two laps'
    lines never meet within `ideal_joins.MEET_MAX_M` the join is refused by name and the residual is
    spread, exactly as before.
    """
    plan, answers, frame = _plan(ideal, folder, folders)
    if not plan.drawable:
        return plan
    assert ideal is not None

    traces: dict[tuple[str, int], Any] = {}
    sampled: dict[tuple[str, int], list[float]] = {}
    strips: list[tuple[SectorBest, Path, bool, Any]] = []
    # the holes are found again here rather than copied from the plan: a lap the plan could see may be
    # gone (or have lost its positions) by the time this reads it, and every such stretch is a hole
    holes: list[dict[str, Any]] = []
    for sector in ideal.sectors:
        read = _native(sector.folder, answers)
        trace = None
        if read is not None:
            key = (str(read), int(sector.lap))
            if key not in traces:
                found, _reference = _load_trace(read, int(sector.lap))
                traces[key] = found
                sampled[key] = [] if found is None else charts._grid(found)
            trace = traces[key]
        if trace is None or not (trace.has("x_m") and trace.has("z_m")):
            # G47: nothing on disk can draw this stretch — it is a hole, and the line goes on after it
            _add_hole(holes, sector, _folder_name(read or sector.folder) or "a drive")
            continue
        strips.append((sector, Path(read), Path(read) != Path(sector.folder), trace))
    if not strips:
        ordered = sorted(holes, key=lambda hole: hole["first"])
        return IdealDraw(kind="no-line", reason=_no_line_sentence(ordered, ideal),
                         gaps=tuple(ordered),
                         undrawn=tuple(int(sector.sector) for sector in ideal.sectors))

    # G48 (2026-12-03, the driver's decision: a straight is drawn straight). Where two neighbouring
    # sectors are recorded on different laps, the drawn line **changes lap where the two lines meet**
    # and not at the 200 m boundary. `core.ideal_joins.switch` answers where, and at what cost: a
    # crossing (no step at all), the closest approach (a decimetre), or a spread of the residual over
    # the shortest run whose own direction change is no more than the two laps' own (`kind="blend"`) —
    # and it says so when none of those is possible (`kind="step"`). Nothing here decides again.
    # Each run is the longest block of *consecutive drawn* sectors: a switch may move the drawn line
    # across a sector it shares the run with, and never into a hole (a stretch with no recording at
    # all — G47 says no point of the line may lie inside one).
    run_bounds: list[tuple[float, float]] = []
    position = 0
    while position < len(strips):
        last = position
        while (last + 1 < len(strips)
               and int(strips[last + 1][0].sector) == int(strips[last][0].sector) + 1):
            last += 1
        bounds = (float(strips[position][0].from_m), float(strips[last][0].to_m))
        for _step in range(position, last + 1):
            run_bounds.append(bounds)
        position = last + 1

    devices: list[dict[str, Any] | None] = []
    bands: dict[str, Any] = {}                 # G48: one measured band per folder, read once
    # `floor` is where the stretch of *this* lap's line began: the previous switch, or the first
    # sector of a run of sectors one lap drew, or the first sector after a hole. A switch before it
    # would put the two laps' stretches in each other's places — and it is the bug that made the
    # drawn line step: 60->61 found a crossing 208 m before its boundary and 8 m *before* the stretch
    # it ends even began, so the stretch came out inside out and had to be drawn from its own edges.
    floor: float | None = None
    for index, (sector, read, _from_native, trace) in enumerate(strips):
        if floor is None:
            floor = float(sector.from_m)
        following = strips[index + 1] if index + 1 < len(strips) else None
        if following is None or int(following[0].sector) != int(sector.sector) + 1:
            devices.append(None)               # the last stretch, or a hole sits between the two
            floor = None                       # a hole starts the line again, so the chain restarts
            continue
        if (str(read), int(sector.lap)) == (str(following[1]), int(following[0].lap)):
            devices.append(None)               # one lap carried on: there is no switch to make
            continue
        bound_low, bound_high = run_bounds[index]
        edge_low, edge_high = float(sector.from_m), float(following[0].to_m)
        two_bands = [_band(read, bands), _band(following[1], bands)]
        device = ideal_joins.switch(
            float(following[0].from_m), trace, following[3],
            bands=two_bands, floor_m=max(floor, bound_low), ceiling_m=bound_high)
        placed = device.get("d")
        if (device.get("kind") != "none" and placed is not None
                and not (edge_low - 1e-6 <= float(placed) <= edge_high + 1e-6)):
            # G48, rig 2026-12-06: a switch has to stay where **both** sectors it joins can still be
            # drawn — from the outgoing sector's own start to the incoming sector's own end. A switch
            # that moved past the incoming sector's end leaves that lap no line at all: the sector is
            # skipped, and the drawn line then changes lap between two stations that are not the same
            # place, which is a jump with no join record beside it (the hairpin test fixture,
            # 42.4 m at 824.9 -> 825.0 m; the rig's Sebring, 43.6 m at 2 815.1 -> 2 815.6 m — and the
            # rig could not even see a join there, exactly like this). So the search is run again
            # inside the two sectors; it still takes a crossing where the lines meet, and where it
            # cannot it refuses by name (`rule_met: false`).
            tighter = ideal_joins.switch(
                float(following[0].from_m), trace, following[3],
                bands=two_bands, floor_m=max(floor, edge_low), ceiling_m=edge_high)
            # ... and only when that is a meeting at all: `cross`/`closest` with the two recordings
            # within `JOIN_STEP_MAX_M` of each other in x/z — the pen's own move, not the 3 m a
            # refusal is allowed (v0.3.29: the gap is what the driver sees as a step, so a switch
            # inside the two sectors has to touch there too). A spread (`blend`) inside the two
            # sectors is not preferred to a crossing further out — the spread is drawn where neither
            # lap went — and neither is a meeting past the limit, which is the jump this repair
            # exists to stop.
            meets = tighter.get("meet_pair_m")
            # (LOCAL FIX L86: a touching place is now spread, not stepped — `from_closest` — and is
            # the same meeting as before for this choice)
            if ((tighter.get("kind") in ("cross", "closest") or tighter.get("from_closest"))
                    and tighter.get("d") is not None
                    and meets is not None
                    and float(meets) <= ideal_joins.JOIN_STEP_MAX_M):
                device = tighter
        if device.get("kind") != "none" and device.get("d") is not None:
            floor = float(device["d"])
        devices.append(device)

    distances: list[float] = []
    xs: list[Any] = []
    zs: list[Any] = []
    offsets: list[Any] = []
    belongs: list[int] = []
    record: list[dict[str, Any]] = []
    read_order: list[str] = []
    native_order: list[str] = []
    runs: list[dict[str, Any]] = []
    joins: list[dict[str, Any]] = []
    band_moves: list[float] = []               # G48: one entry per drawn point, in lockstep with x_m
    # G48, v0.3.30 (rig 2026-12-07): this used to be `dict[int, float]`, keyed by the point's index in
    # the growing `distances` list, and an index can outlive the point it names. `_shorten` answers
    # `(False, 0.0)` when it cannot move the outgoing stretch's last point one decimetre back — a grid
    # denser than that, or the lap has no position there — and the caller then **drops** the point, so
    # the count kept a point the line no longer draws: the rig's "the entry counts 136 moved points,
    # the drawn line has 135" (`test_g48_band_counters.py` ×3, `test_g48_join_shape.py:819`, on
    # 2026-12-01_0503-…-2 lap 4). The next point written at that index was not clamped, so nothing
    # overwrote the stale entry. A list that is appended and popped with `xs`/`zs` cannot outlive its
    # point, so the count is the payload's own by construction; 0.0 is a point the clamp left alone.
    # G48: the drawn extents, worked out once so they can be made monotone before anything is drawn.
    # A switch is where the two laps' lines meet, and on a circuit where several of them meet in the
    # same corner two neighbouring switches can land on top of each other: the stretch between them
    # then has no room at all and its lap's line is simply not drawn (it is not a hole — nothing is
    # missing from the recording — and the line does not break for it).
    extents: list[tuple[float, float]] = []
    for position, (sector, _read, _from_native, _trace) in enumerate(strips):
        earlier_device = devices[position - 1] if position > 0 else None
        later_device = devices[position]
        # G48, rig 2026-12-06: this stretch **starts on its own lap's axis**, at the station where the
        # two recordings meet (`switch_after_m`) — not at the number the outgoing lap reached. Two
        # laps' axes are the lengths of two different lines, so the same place carries two numbers
        # (44-54 m apart through the rig's Sebring hairpin), and reading the incoming lap at the
        # outgoing lap's number is what put a point 42.4 m from its neighbour on the hairpin
        # test fixture: the pen moved 42.4 m at "0.1 m of road". The distance axis therefore steps
        # by the axis disagreement where the line changes lap, which is the truth about two
        # recordings, and the payload says both numbers (`switch_m`, `switch_after_m`).
        # (LOCAL FIX L86: after a spread the incoming lap starts at its own station for the run's
        # end — `blend_shift_m` is 0 except where the two laps' axes disagree)
        start_at = float(sector.from_m) if earlier_device is None else (
            float(earlier_device["blend_to_m"]) + float(earlier_device.get("blend_shift_m") or 0.0)
            if earlier_device.get("blend_to_m") is not None
            else float(earlier_device.get("d_after")
                       if earlier_device.get("d_after") is not None else earlier_device["d"]))
        stop_at = float(sector.to_m) if later_device is None else (
            float(later_device["blend_from_m"]) if later_device.get("blend_from_m") is not None
            else float(later_device["d"]))
        if extents:
            start_at = max(start_at, extents[-1][1])
        stop_at = max(stop_at, start_at)
        extents.append((start_at, stop_at))
    drawn_starts: list[float] = []            # G48: where each stretch's own line begins to be drawn
    blend_points = 0
    blend_spans: list[list[int]] = []
    blend_offsets: list[list[float]] = []      # [payload index, metres from that sector's own line]
    blend_widest = 0.0
    blend_steepest = 0.0
    switch_widest = 0.0
    over_rule = 0
    kinds: dict[str, int] = {}
    previous: tuple[SectorBest, Path, bool, Any] | None = None
    skipped: list[int] = []                    # sectors whose own line had no room (not holes)
    run_open = False
    for position, (sector, read, from_native, trace) in enumerate(strips):
        earlier = devices[position - 1] if position > 0 else None
        later = devices[position]
        # the part of the 200 m stretch this lap's own line draws: from where the previous join
        # switched to this lap, to where the next one switches away from it
        start_m, end_m = extents[position]
        if not (end_m > start_m + 0.05):
            skipped.append(int(sector.sector))
            record.append({
                "sector": sector.sector, "from_m": sector.from_m, "to_m": sector.to_m,
                "time_s": sector.time_s, "session_id": sector.session_id, "lap": sector.lap,
                "folder": str(sector.folder), "folder_name": _folder_name(sector.folder),
                "source": sector.source, "read_folder": str(read),
                "read_folder_name": _folder_name(read), "from_native": bool(from_native),
                "same_conditions": sector.same_conditions,
            })
            continue                           # two switches met here: this line has no room
        drawn_starts.append(round(start_m, 1))
        points = _points(trace, sampled[(str(read), int(sector.lap))], start_m, end_m)
        usable = [(d, x, z) for d, x, z in points if x is not None and z is not None]
        if len(usable) < 2:
            # the lap is on disk but has no positions to draw: the same hole as no lap at all
            _add_hole(holes, sector, _folder_name(read) or "a drive")
            previous = None
            run_open = False
            continue
        # A join is recorded between two **neighbouring** sectors whose laps differ. The *run* is the
        # unbroken stretch of drawn line: it goes on while nothing is missing from the recording, so a
        # sector whose own line had no room (two switches met on it) does not break it.
        adjacent = previous is not None and int(previous[0].sector) + 1 == int(sector.sector)
        # ... and the run goes on only when the sectors between the last drawn stretch and this one
        # are ones that had no room, never ones the recording could not draw (those are holes)
        skipped_here = [number for number in skipped
                        if previous is not None and int(previous[0].sector) < number < int(sector.sector)]
        missing = (int(sector.sector) - int(previous[0].sector) - 1 - len(skipped_here)
                   if previous is not None else 1)
        continuing = previous is not None and run_open and missing == 0
        if adjacent and earlier is not None and earlier.get("blend_from_m") is not None:
            # the fallback: the residual the two lines leave is spread over a run whose own direction
            # change is no more than the two laps' own (`ideal_joins.switch`). These points lie
            # between the two laps' measured lines — the only points of this line that are neither
            # lap's own row — and each is a smoothstep between the two at that station.
            primary = earlier.get("primary")
            prev_trace = previous[3] if previous is not None else None
            if primary is not None and prev_trace is not None:
                low = float(earlier["blend_from_m"])
                high = float(earlier["blend_to_m"])
                count = max(3, int(round((high - low) / BLEND_SAMPLE_M)))
                opened = len(distances)
                # LOCAL FIX L86: the curve `ideal_joins.switch` chose (quintic unless named), and the
                # incoming lap read at its own station for the same place (`blend_shift_m`)
                quintic = earlier.get("curve") == "quintic"
                shift = float(earlier.get("blend_shift_m") or 0.0)
                for step in range(1, count):
                    t = step / count
                    where = low + (high - low) * t
                    weight = (t * t * t * (t * (6 * t - 15) + 10) if quintic
                              else t * t * (3 - 2 * t))
                    ax, az = prev_trace.at("x_m", where), prev_trace.at("z_m", where)
                    bx, bz = trace.at("x_m", where + shift), trace.at("z_m", where + shift)
                    if None in (ax, az, bx, bz):
                        continue
                    value = round(float(where), 1)
                    if distances and value <= distances[-1]:
                        continue
                    px = round(ax + (bx - ax) * weight, 1)
                    pz = round(az + (bz - az) * weight, 1)
                    distances.append(value)
                    xs.append(px)
                    zs.append(pz)
                    offsets.append(_offset(frame, value, px, pz))
                    belongs.append(int(sector.sector) if where >= float(sector.from_m)
                                   else int(previous[0].sector))
                    blend_points += 1
                    # how far this invented point sits from the own line of the sector it is
                    # reported under — the number the hover quotes, so the drawing never claims to be
                    # a lap that was driven
                    gap = math.hypot(float(bx) - float(ax), float(bz) - float(az))
                    if where >= float(sector.from_m):
                        away = (1.0 - weight) * gap
                    else:
                        away = weight * gap
                    blend_offsets.append([len(distances) - 1, round(away, 2)])
                    blend_widest = max(blend_widest, float(earlier.get("drift_m") or 0.0))
                    blend_steepest = max(blend_steepest, float(earlier.get("drift_deg") or 0.0))
                if len(distances) > opened:
                    blend_spans.append([opened, len(distances) - 1])
        if distances and (usable[0][0] if earlier is None or earlier.get("d_after") is None
                          else float(earlier.get("d") or usable[0][0])) <= distances[-1]:
            # One distance carries one point and the point at a sector's start is the sector's own
            # (the driver's rule), so the outgoing stretch gives way at the switch. G48/J3: it gives
            # way by **one decimetre** — its own measured point, one payload step before the line —
            # and not by a whole decimated sample, which made the pen's move at a join as long as the
            # recorder's decimation step (20.6 m on the Nordschleife where the two laps were 0.08 m
            # apart, and the page then quoted that step as the distance between the two laps).
            #
            # G48, rig 2026-12-06: it gives way at the **outgoing** lap's own station of the meeting
            # pair (`switch_m`), not at the incoming stretch's first number. Where the two axes
            # disagree — a hairpin, 44-54 m on the rig's Sebring — those are two different stations,
            # and shortening to the incoming one moved the outgoing lap's last point tens of metres up
            # the road, which is half of the 43.6 m the rig measured at T9.
            body = usable[0][0] if earlier is None or earlier.get("d_after") is None \
                else float(earlier.get("d") or usable[0][0])
            shortened, shifted = _shorten(
                distances, xs, zs, offsets, frame, body, previous,
                _band(previous[1], bands) if previous is not None else None)
            if shortened:
                # the point that was already drawn keeps its place and takes the clamp's new answer
                # for it (`_shorten` clamped it at the decimetre it moved it back to): 0.0 when the
                # clamp left it on its own lap's decimetre, which clears the count it had
                band_moves[-1] = shifted
                # the outgoing stretch's line now stops one decimetre before the switch, and the run
                # it belongs to says the same: one answer for where that stretch ends
                if runs:
                    runs[-1]["to_m"] = distances[-1]
                    if runs[-1]["first"] == len(distances) - 1:
                        runs[-1]["from_m"] = distances[-1]
            else:
                # No room for the decimetre (a grid denser than that) or no position there: the point
                # is dropped rather than drawn twice, and **every record kept by index goes with it**.
                # `band_moves` is the rig's off-by-one (2026-12-07); a spread's own span, count and
                # offset row are here because a spread's last point can be the one dropped, and the
                # span would then hide the next point at that index from the band test's count.
                for store in (distances, xs, zs, offsets, belongs, band_moves):
                    store.pop()
                gone = len(distances)                   # the index the dropped point had
                while blend_offsets and int(blend_offsets[-1][0]) >= gone:
                    blend_offsets.pop()
                    blend_points -= 1
                if blend_spans and int(blend_spans[-1][1]) >= gone:
                    if int(blend_spans[-1][1]) - 1 < int(blend_spans[-1][0]):
                        blend_spans.pop()               # the span has no point left at all
                    else:
                        blend_spans[-1][1] -= 1
                if runs and distances and int(runs[-1]["last"]) >= gone:
                    # ... and the run the point belonged to ends at the point before it. `runs` is
                    # index-keyed too (`tests/test_g47_g48_ideal_gaps.py` reads
                    # `distance_m[run["last"]]`), and the next stretch normally rewrites both — but
                    # a stretch that draws nothing (`first >= len(distances)`) leaves a `last` past
                    # the payload, which is the same fault as the counter's and for the same reason.
                    runs[-1]["last"] = gone - 1
                    runs[-1]["to_m"] = distances[-1]
                    if int(runs[-1]["first"]) > int(runs[-1]["last"]):
                        runs[-1]["first"] = int(runs[-1]["last"])
                        runs[-1]["from_m"] = distances[-1]
        first = len(distances)
        # G48: this stretch's own band — the evidence the driver's laps of that drive prove — read
        # once per folder and reused by every point of it and by the joins at either side
        band = _band(read, bands)
        for distance, x, z in usable:
            # one point per distance: the switch is where the next lap starts, and rounding two
            # neighbouring samples to the same decimetre must not put two points there
            if distances and distance <= distances[-1]:
                continue
            drawn_x, drawn_z = _drawn_point(band, distance, x, z)
            shift = 0.0
            if (drawn_x, drawn_z) != (round(float(x), 1), round(float(z), 1)):
                # G48's band rule: the point was outside the band of the drive that recorded it and
                # is drawn pulled back inside it. Counted, so the number is on the record — one entry
                # per point, written on the point's own append below so the two can never part.
                shift = math.hypot(drawn_x - float(x), drawn_z - float(z))
            distances.append(distance)
            xs.append(drawn_x)
            zs.append(drawn_z)
            offsets.append(_offset(frame, distance, drawn_x, drawn_z))
            belongs.append(sector.sector)
            band_moves.append(shift)
        if first >= len(distances):
            continue                        # every point was a duplicate of one already drawn
        if not continuing:
            runs.append({"first": first, "last": first, "from_m": distances[first],
                         "to_m": distances[first], "sectors": []})
        run = runs[-1]
        run_open = True
        run["last"] = len(distances) - 1
        run["to_m"] = distances[-1]
        if not run["sectors"] or run["sectors"][-1] != sector.sector:
            run["sectors"].append(int(sector.sector))
        if adjacent and previous is not None and earlier is not None:
            prev_sector, prev_read, prev_native, prev_trace = previous
            if (str(prev_read), int(prev_sector.lap)) != (str(read), int(sector.lap)):
                # G48: two measured stretches meet here. The pen moves from the point the outgoing
                # stretch draws last to the point the incoming one starts on, and the **switch**
                # `ideal_joins.switch` found says where that is: at a crossing the two laps' own
                # positions are a decimetre apart there, so the drawn line has no sideways move at
                # all, and the two laps' own directions either side of it are the road's.
                before = (xs[first - 1], zs[first - 1])
                after = (xs[first], zs[first])
                own_before = _own_point(prev_trace, float(sector.from_m))
                own_after = _own_point(trace, float(sector.from_m))
                jump = _jump(own_before, own_after)
                kind = str(earlier.get("kind") or "none")
                kinds[kind] = kinds.get(kind, 0) + 1
                if not earlier.get("rule_met", True):
                    # G48, 2026-12-05: a crossing is held to the rule too, so a crossing that does
                    # not meet it belongs in this count as much as a spread does
                    over_rule += 1
                switch_shift = float(earlier.get("d") or 0.0) - float(sector.from_m)
                switch_widest = max(switch_widest, abs(switch_shift))
                join: dict[str, Any] = {
                    "d": float(sector.from_m), "index": first,
                    "before_index": max(0, first - 1),
                    "from_sector": int(prev_sector.sector), "to_sector": int(sector.sector),
                    "from_lap": int(prev_sector.lap), "to_lap": int(sector.lap),
                    "from_folder": str(prev_read), "to_folder": str(read),
                    "from_native": bool(prev_native), "to_native": bool(from_native),
                    "jump_m": None if jump is None else round(jump, 2),
                    # G48 (2026-12-03): where the drawn line really changes lap, how far that is
                    # from the 200 m boundary the *time* changes at, how far apart the two laps are
                    # where it changes, and what the switch cost (`core.ideal_joins.switch`)
                    "switch_m": round(float(earlier.get("d") or sector.from_m), 1),
                    #: G48, rig 2026-12-06: the **pair** the join is made of — the station on the
                    #: outgoing lap's own axis (`switch_m`) and the station on the incoming one's
                    #: where the same place is (`switch_after_m`), and how far apart the two
                    #: recordings put the car there (`meet_pair_m`, the pen's real step). The two
                    #: stations differ by the two laps' axis disagreement, which is what a hairpin
                    #: makes visible and what the page's `distance_m` steps by at the join; the rig
                    #: asked for the join to be where the lines meet in x/z, and this is that place
                    #: named in both laps' own numbers.
                    "switch_after_m": None if earlier.get("d_after") is None
                    else round(float(earlier["d_after"]), 1),
                    "meet_pair_m": None if earlier.get("meet_pair_m") is None
                    else round(float(earlier["meet_pair_m"]), 2),
                    "switch_shift_m": round(switch_shift, 1),
                    # G48: when the switch moved off the 200 m edge, the stretch between the edge and
                    # the switch is drawn from the *other* lap while the time is this sector's. How far
                    # the drawn line sits from the line whose time the sector uses, over that stretch —
                    # the number the hover quotes (the rig's 2026-12-04 addition: "the hover says where
                    # the line changes lap but not how far the line sits from the lap whose time the
                    # sector uses").
                    "shift_gap_m": _shift_gap(prev_trace, trace, float(sector.from_m),
                                              float(earlier.get("d") or sector.from_m)),
                    "switch_kind": kind,
                    "meet_m": earlier.get("residual_m"),
                    "drift_m": round(float(earlier.get("drift_m") or 0.0), 2),
                    "drift_deg": round(float(earlier.get("drift_deg") or 0.0), 2),
                    # G48, 2026-12-05: the road's own turn over the **same run** the join's angle is
                    # measured across (10 m) — this is the number the rule is judged on, and the one
                    # the hover quotes. `road_turn_30m_deg` is the rig's own 30 m measure, kept so the
                    # rig's number and ours can be compared without re-deriving either
                    "source_turn_deg": round(float(earlier.get("source_turn_deg") or 0.0), 3),
                    "road_turn_30m_deg": None if earlier.get("road_turn_30m_deg") is None
                    else round(float(earlier["road_turn_30m_deg"]), 2),
                    #: the run `source_turn_deg` is read over — the page prints this number beside the
                    #: angle, so the hover's "over the same 10 m" cannot drift from the code's window
                    "road_turn_span_m": None if earlier.get("road_turn_span_m") is None
                    else round(float(earlier["road_turn_span_m"]), 1),
                    # G48: the angle the drawn line turns through where it changes lap, measured
                    # between the two laps' own directions — a crossing has no step but it has this
                    "join_angle_deg": None if earlier.get("angle_deg") is None
                    else round(float(earlier["angle_deg"]), 2),
                    # G48, v0.3.27: and when the join turns more than the road yet **passes**, the
                    # payload says what let it — `KINK_ALLOWANCE_DEG`'s 2.0°, the floor the rig asked
                    # to be named (2026-12-05: "Is there a floor in the rule? Say so in the hover if
                    # there is"). `None` when no floor was needed, so the hover prints nothing extra.
                    "kink_note": ideal_joins.kink_note(
                        None if earlier.get("angle_deg") is None else float(earlier["angle_deg"]),
                        None if earlier.get("source_turn_deg") is None
                        else float(earlier["source_turn_deg"])),
                    "rule_met": bool(earlier.get("rule_met", True)),
                    # G48, 2026-12-05: when the join bends more than the road does, the payload says
                    # **why** in the driver's own words, and the hover prints it — a refusal the page
                    # cannot explain is a defect the driver has to report instead
                    "rule_note": earlier.get("rule_note"),
                    "blend_from_m": earlier.get("blend_from_m"),
                    "blend_to_m": earlier.get("blend_to_m"),
                }
                if "curve" in earlier:
                    # LOCAL FIX L86: a spread says which curve drew it and, for a cubic, why not the
                    # quintic; `from_closest` is a join whose two lines touched (no refusal)
                    join.update({key: earlier.get(key)
                                 for key in ("curve", "curve_note", "from_closest", "blend_shift_m")})
                if before is not None and after is not None and None not in (
                        before[0], before[1], after[0], after[1]):
                    # how much of the pen's move at the switch is **across** the road — the sideways
                    # step the driver sees — and how much is along it, where it cannot read as one.
                    # Two laps' `d` axes are distances along two different lines, so the same
                    # distance is a few metres further along the road on one than on the other; that
                    # part of the move is along the track and invisible at any scale the page draws.
                    step_band = _band(read, bands) or _band(prev_read, bands)
                    side = None
                    along = None
                    if step_band is not None:
                        angle = step_band.angle(float(earlier.get("d") or sector.from_m))
                        dx = float(after[0]) - float(before[0])
                        dz = float(after[1]) - float(before[1])
                        along = dx * math.cos(angle) + dz * math.sin(angle)
                        side = abs(-dx * math.sin(angle) + dz * math.cos(angle))
                    join["step_side_m"] = None if side is None else round(side, 2)
                    join["step_along_m"] = None if along is None else round(along, 2)
                if (before is not None and after is not None
                        and None not in (before[0], before[1], after[0], after[1])):
                    if kind in ("none", "step"):
                        # nothing measured the window (or nothing better than a step was possible):
                        # the join is drawn as the lane change the two laps' own directions make,
                        # kept inside the corridor their two drives' bands measure
                        join.update(ideal_joins.geometry(
                            float(sector.from_m), before, after,
                            ideal_joins.direction(prev_trace, distances[first - 1], forward=False),
                            ideal_joins.direction(trace, float(sector.from_m), forward=True),
                            bands=[_band(prev_read, bands), _band(read, bands)],
                            traces=[prev_trace, trace]))
                        join["chord_m"] = join["jump_m"]
                    else:
                        # the switch itself: two payload points a decimetre apart, and the pen draws
                        # the segment between them because they are consecutive points of one line
                        path = [[round(float(before[0]), 2), round(float(before[1]), 2)],
                                [round(float(after[0]), 2), round(float(after[1]), 2)]]
                        join.update({"path": path,
                                     "path_m": round(math.hypot(after[0] - before[0],
                                                                after[1] - before[1]), 2),
                                     "clamped": 0, "corridor": bool(earlier.get("corridor")),
                                     "banded": bool(earlier.get("corridor")), "straight": True,
                                     "chord_m": join["jump_m"]})
                joins.append(join)
        if str(read) not in read_order:
            read_order.append(str(read))
        if from_native and str(read) not in native_order:
            native_order.append(str(read))
        record.append({
            "sector": sector.sector, "from_m": sector.from_m, "to_m": sector.to_m,
            "time_s": sector.time_s, "session_id": sector.session_id, "lap": sector.lap,
            "folder": str(sector.folder), "folder_name": _folder_name(sector.folder),
            "source": sector.source, "read_folder": str(read),
            "read_folder_name": _folder_name(read), "from_native": bool(from_native),
            "same_conditions": sector.same_conditions,
        })
        previous = (sector, read, from_native, trace)

    ordered = sorted(holes, key=lambda hole: hole["first"])
    # A sector's tick stays on the sector's own edge: that is where its **time** changes, which is
    # what the mark says ("sector N starts at X m"), and the drawn line's switch is a different
    # number the hover quotes.
    marks: list[dict[str, Any]] = [
        {"d": round(float(sector.from_m), 1), "kind": SECTOR_MARK,
         "label": f"sector {sector.sector}"}
        for sector, _read, _n, _trace in strips]
    for hole in ordered:
        words = f"no x/z {hole['from_m']:.0f}–{hole['to_m']:.0f} m"
        before = next((run for run in reversed(runs) if run["to_m"] <= hole["from_m"] + 1e-6), None)
        after = next((run for run in runs if run["from_m"] >= hole["to_m"] - 1e-6), None)
        for edge in (before, after):
            if edge is not None:
                marks.append({"d": round(float(edge["to_m"] if edge is before else edge["from_m"]), 1),
                              "kind": GAP_MARK, "label": words})

    drawn_sectors = {int(sector.sector) for sector, _r, _n, _t in strips}
    entry: dict[str, Any] = {
        IDEAL_KEY: True,
        "key": _key(ideal),
        "label": ideal_label(ideal),
        "name": ideal_label(ideal),
        "colour": IDEAL_COLOUR,
        "time_s": ideal.time_s,
        "time_text": _clock(ideal.time_s),
        "conditions": ideal.conditions,
        "same_conditions": ideal.same_conditions,
        "sector_m": ideal.sector_m,
        "sectors_total": ideal.sectors_total,
        "sectors_used": ideal.sectors_used,
        "laps_considered": ideal.laps_considered,
        "drives_considered": ideal.drives_considered,
        "distance_m": distances,
        "x_m": xs,
        "z_m": zs,
        "offset_m": offsets,
        "offset_from": None if folder is None else str(folder),
        #: per point: the sector whose stretch of tarmac that point is on — the sector it begins,
        #: at a join — so the hover says which sector without a second rule in the page's script
        "point_sector": belongs,
        "sectors": record,
        "marks": marks,
        #: G47: the unbroken stretches the line really has, the holes between them, and the marks
        "runs": runs,
        "gaps": [dict(hole) for hole in ordered],
        "sectors_drawn": len(strips),
        "sectors_missing": len(ideal.sectors) - len(strips),
        #: G48: every place two drawn stretches meet, how far apart their measured points are, and
        #: the lane change the page draws **inside** the solid path where `index` says it is
        "joins": joins,
        #: G48 (2026-12-03): the line is one continuous line, so there is no break at a join for the
        #: page to lift the pen at — `runs` above is the only thing that starts a new piece, and it
        #: starts one only at a hole in the recording
        #: G48's band rule: how many drawn points had to be pulled back inside the band of the drive
        #: that recorded them, and how far the worst of them moved — decimetres, never a redraw
        "band_fixed": sum(1 for shift in band_moves if shift > 0.0),
        "band_shift_m": round(max(band_moves, default=0.0), 2),
        #: ... and how many of those moves were more than a decimetre — the clamp's guard is the
        #: payload's own decimetre; anything wider is a point of a lap the band was not measured from
        #: (it is measured from the twelve fastest) or a stretch where the reference lap lost rows
        "band_wide": sum(1 for shift in band_moves if shift > 0.2),
        #: G48 (2026-12-03, the driver's decision that a straight is drawn straight): how the line
        #: changes lap at each join — at a crossing of the two laps' own lines (`cross`), where they
        #: come closest (`closest`), by spreading the residual over a run whose direction change is
        #: no more than the two laps' own (`blend`), or with nothing better possible (`step`) —
        #: how far the widest switch moved off its 200 m boundary, and the fallback's own numbers
        "joins_cross": kinds.get("cross", 0),
        "joins_closest": kinds.get("closest", 0),
        "joins_blend": kinds.get("blend", 0),
        "joins_unmeasured": kinds.get("none", 0),
        "joins_over_rule": over_rule,
        "switch_widest_m": round(switch_widest, 1),
        "blend_points": blend_points,
        #: the payload indices that are a spread's own points — neither recording's row — so the page,
        #: a test or the review can tell them from the laps' own without a second rule
        "blend_spans": blend_spans,
        #: `[payload index, metres from the own line of the sector it is reported under]` for each of
        #: the spread's own points — what the hover prints ("drawn 0.4 m from lap 9's own line here")
        "blend_off_m": blend_offsets,
        "blend_widest_m": round(blend_widest, 2),
        "blend_steepest_deg": round(blend_steepest, 2),
        "track_length_m": float(ideal.sectors[-1].to_m),
        "drawn_from_m": distances[0] if distances else None,
        "drawn_to_m": distances[-1] if distances else None,
        "points": len(distances),
        "line_folders": read_order,
    }
    return IdealDraw(entry=entry, sectors=tuple(record), read=tuple(read_order),
                     native=tuple(native_order), gaps=tuple(ordered),
                     undrawn=tuple(int(sector.sector) for sector in ideal.sectors
                                   if int(sector.sector) not in drawn_sectors),
                     kind="gaps" if ordered else "")


def _key(ideal: TheoreticalBest) -> str:
    """A value unique within one payload: the ideal lap is no lap, so its number is not borrowed."""
    return f"ideal:{_folder_name(ideal.folder)}:{ideal.time_s}"


def _load_trace(folder: Path, number: int) -> tuple[Any, Any]:
    """One lap's trace from `timeloss`'s cache, and that folder's reference (parsed once)."""
    loaded = timeloss.load_chart_laps(folder, [number])
    return {trace.number: trace for trace in loaded.traces}.get(int(number)), loaded.reference


def _offset(frame: tuple[list[float], list[Any], list[Any], list[float]] | None,
            distance: float, x: float, z: float) -> float | None:
    """`offset_m` of one point against the drive on screen's reference line, by `charts._lateral`."""
    if frame is None:
        return None
    grid, ref_x, ref_z, heading = frame
    return round(charts._lateral(ref_x, ref_z, grid, heading, distance, x, z), 2)


# ----------------------------------------------------------------------------------------- the payload
def _meta(ideal: TheoreticalBest, drawn: IdealDraw, *, folder: str | Path | None) -> dict[str, Any]:
    """The payload's own account of the ideal lap: what it is, where it was read, what was drawn."""
    entry = drawn.entry or {}
    return {
        "added": drawn.added,
        "reason": drawn.reason,
        "kind": drawn.kind,
        "estimated": True,
        "driven": False,
        "time_s": ideal.time_s,
        "time_text": _clock(ideal.time_s),
        "label": ideal_label(ideal),
        "sentence": ideal.sentence(),
        "conditions": ideal.conditions,
        "same_conditions": ideal.same_conditions,
        "trusted": bool(getattr(ideal, "trusted", True)),
        "complete": bool(getattr(ideal, "complete", True)),
        "sector_m": ideal.sector_m,
        "sectors_total": ideal.sectors_total,
        "sectors_used": ideal.sectors_used,
        "sectors_missing": ideal.sectors_missing,
        "laps_considered": ideal.laps_considered,
        "drives_considered": ideal.drives_considered,
        "folder": str(ideal.folder),
        "offset_from": None if folder is None else str(folder),
        "line_folders": list(drawn.read),
        "from_native": list(drawn.native),
        "undrawn": list(drawn.undrawn),
        "sectors": [dict(item) for item in drawn.sectors],
        #: G47: the holes the page draws a break at, and the sentence naming them
        "gaps": [dict(hole) for hole in drawn.gaps],
        "gap_sectors": [number for hole in drawn.gaps for number in hole["sectors"]],
        "gap_note": (gap_sentence(drawn.gaps, ideal) if drawn.gaps and drawn.added
                     else drawn.reason if drawn.kind == "no-line" else None),
        #: G48/J3: how many joins the line has, and the widest gap between the two laps at one — the
        #: number the page's hover prints, not the length of the lane change drawn across it
        "runs": len(entry.get("runs") or []),
        "joins": len(entry.get("joins") or []),
        "widest_join_m": max([join["jump_m"] for join in entry.get("joins") or []
                              if join.get("jump_m") is not None], default=0.0),
        #: G48: the joins measured against a band from the drives that recorded the two sides, and
        #: how many samples of the drawn lane change had to be pulled back inside that evidence
        "joins_banded": sum(1 for join in entry.get("joins") or [] if join.get("corridor")),
        "joins_clamped": sum(int(join.get("clamped") or 0) for join in entry.get("joins") or []),
        #: G48's band rule: drawn points pulled back inside the band of the drive that recorded them,
        #: and how far the worst of them moved (metres) — the line is one unbroken line either way
        "band_fixed": int(entry.get("band_fixed") or 0),
        "band_shift_m": float(entry.get("band_shift_m") or 0.0),
        "band_wide": int(entry.get("band_wide") or 0),
    }


def with_ideal_line(geometry: dict, ideal: TheoreticalBest | None,
                    folder: str | Path | None = None, *,
                    folders: Sequence[str | Path] | None = None) -> dict:
    """The Lines payload with the ideal lap's spliced line added as one more entry, flagged `ideal`.

    With `ideal=None` the payload itself is returned, untouched — the promise that keeps every page
    without `?withideal=1` byte for byte what it was. When the line cannot be drawn the payload gains
    only the `ideal` block, whose `reason` is the sentence the page prints; the laps already in it are
    never touched (`core.pb_overlay`'s promise, for the same reason).
    """
    if ideal is None:
        return geometry
    drawn = build_line(ideal, folder, folders=folders)
    out = dict(geometry)
    if not drawn.added or drawn.entry is None:
        out[IDEAL_KEY] = _meta(ideal, drawn, folder=folder)
        return out
    out["laps"] = list(geometry.get("laps") or []) + [drawn.entry]
    out[IDEAL_KEY] = _meta(ideal, drawn, folder=folder)
    return out
