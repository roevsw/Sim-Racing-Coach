"""Where the car can be: the band the driver's own laps prove is drivable, around a reference line (G48).

The ideal line has to stay **inside the track** — the driver's rule for it (2026-12-03) — and the app
may not take the track's shape from anywhere but the game: OpenStreetMap is the real circuit as mapped
today, and AMS2's Sebring is the 2023 track while its Nordschleife is the 2020 one; the game's packed
track files are a private format. What the app does have is the driver's own recordings: every native
lap file carries `x_m`/`z_m` and the surface under each wheel (`terrain_fl…rr`, CONTRACT Appendix C),
and `analysis.offtrack` already knows which of those codes mean "off the road".

So the band is measured, not assumed: take the points of the laps where **all four wheels were on the
road**, express each as a signed lateral offset from the reference line (`analysis.charts`' own
`_lateral`, the sign the coaching uses: positive = outside), and keep the smallest and largest offset
seen at each distance. The result is the corridor the driver has actually driven within — their own
evidence of where the car fits, kerbs included where a wheel touched one and the rest of the car
stayed on the road.

**Every point is filed where it actually is (G48, driver's decision 2026-12-03).** A lap's own
`d` is the distance *it* travelled along *its* line, and two lines round a 25 km circuit are not the
same length: at 8 400 m the same corner is up to nine metres further along one lap's axis than along
the reference lap's. Until v0.3.23 each lap's offset was filed in the reference grid's cell of **that
lap's own** distance, so a point measured at a corner could land in the cell of the straight before
it — up to 2.37 m wrong, which the page then tried to answer with a clamp. A point is now filed at
the station it is **nearest to** in x/z (`Band.station`, the rule `core.ideal_joins` draws its joins
with), so the band is the corridor of the places it was measured from. The clamp in
`core.ideal_overlay` stays as a guard for the decimetre a rounding can move a point; with the framing
right it has nothing else to do.

**A station only speaks for a point it can reach (G48, v0.3.27).** Filing a point where it is needs the
search to *find* the station it is at, and on a hairpin the distance axes drift far further than the
10 m a measurement is framed within: the two laps' lines through a 180 degree turn differ in length by
`pi * dR` — 44 m on the rig's Sebring, one lap 14 m wider than the other — while the two legs of the
turn are a few metres apart in space. There a station 25-40 m up the road was answering for a point:
its *perpendicular* offset is small, because being ahead of a station is not being off its line, and
`core.ideal_overlay` then pulled the point onto that station's cross-section. The rig's 2026-12-05
check measured the result: `band_shift_m` **43.76 m**, `band_wide` 29, and the drawn line leaving both
recorded laps in a zig-zag at T9's apex. So a cell may answer for a point only when the point is within
the cell's own corridor reach of its base (`Band.reach`, `Band.speaks_for`); the filing and the
question "does the band hold this point" search `BAND_SEARCH_M` for the point's own cross-section; and
a cell that cannot reach a point says nothing about it, because there the recording is the truth.

Two things it deliberately does **not** do:

* it does not widen the band to a guess. A distance nothing measured has no band (`None`), and a
  caller must then draw no claim there rather than assume the track is straight and open;
* it does not use a lap that left the road as evidence of where the road ends. One wheel on the grass
  is a lap that went off, not a track edge — `analysis.offtrack`'s codes decide, and a row whose
  terrain is missing is not counted at all (an empty cell is not a zero, §13 D1).

Measured on the recorded drives on the development machine: Monza (28 native laps) gives a band
±12 m wide at the chicanes and ±9 m on the straights; the Nordschleife 16:03 drive gives ±17 m at Hatzenbach. The band is
a property of **one car on one track in one set of laps**, so it is cached on the folders' identity
like every other measured answer (`core.session._folder_key`).
"""

from __future__ import annotations

import bisect
import dataclasses
import math
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

import numpy as np

from analysis import charts, timeloss
from analysis.offtrack import OFF_SURFACE
from core import memory

__all__ = ["BAND_M", "SMOOTH_M", "MAX_LAPS", "Band", "band", "forget"]

#: The band is measured every this many metres of the reference line.
BAND_M = 2.0

#: ... and smoothed over this many metres: a single wheel-sample on a kerb is not the edge of the
#: track, and one lap's wide line is not the width of the circuit.
SMOOTH_M = 16.0

#: The station a point is measured at is searched within this far of the cell its own distance
#: names: enough for the 9.1 m by which two laps' distance axes differ at 8 400 m, and short enough
#: that a corner which passes within a few metres of itself is never measured across (G48).
STATION_WINDOW_M = 10.0

#: A cell further than this past the last row before it has no evidence: the recording lost that
#: moment, and the position it had before the hole is not the position it had in it.
ROW_GAP_M = 6.0

#: How far along the reference axis **the point's own cross-section** is looked for, when a lap's point
#: is filed and when the band is asked whether it holds a point (G48, v0.3.27). `STATION_WINDOW_M`
#: frames a measurement near a distance; this frames the different question "is this point on the
#: corridor of the station it is actually at", and the axes can drift much further than 10 m: two laps'
#: lines through a hairpin differ in length by `pi * dR` — Sebring's T9 is 44 m between the rig's laps,
#: one of them 14 m wider than the other — so a point of the wide lap at the apex sits 44 m from the
#: station its own distance names. Looking that far is only safe because `Band.speaks_for` decides what
#: may answer: a station 44 m up the road is inside the window but out of its reach, and is refused.
BAND_SEARCH_M = 50.0

#: How far past its **own corridor** a point may sit from a station's base before that station stops
#: speaking for it, in metres (G48, v0.3.27). A band cell answers "how far off the line is this point,
#: measured across this station", which is about *this* cross-section only if the point is at this
#: cross-section. A cell is `low`..`high` wide around its base, so a point further out than that (plus
#: this guard) is beyond the corridor's own reach: it is the other leg of a hairpin, or another lap's
#: distance axis, and on the page it became points pulled metres off the line the driver drove (the
#: rig's Sebring T9, 2026-12-05: `band_shift_m` 43.76 m, `band_wide` 29). The half metre is the
#: decimetre guard this clamp exists for (`core.ideal_overlay.BAND_INSET_M` covers the payload's own
#: rounding, and a point can be a decimetre or two outside a 2 m cell before the cell is wrong).
BAND_REACH_M = 0.5

#: How many laps one band is measured from. Every native lap of the drive is evidence, but a page must
#: not pay for a 28-lap drive twice: the best and the most recent are enough to bound the corridor,
#: and a caller may hand more.
MAX_LAPS = 12

#: The band is cached on the folders' identity, bounded by **bytes** (design §3 F) and no longer by
#: eight entries. One band is seven tuples of a 25 km track at 2 m — 12 500 points each, measured at
#: 1.6 MB (`nbytes_of`) — so eight of them was 13 MB on a drive of Nordschleife laps and would be the
#: same eight on a 24-hour race: the count was the guess, the bytes are the fact.
_CACHE = memory.ByteCache("track_limits.band")
_LOCK = threading.Lock()


def forget() -> None:
    """Drop every measured band (a delete, an import, a test)."""
    _CACHE.forget()
    with _LOCK:
        _PACKED.clear()                                   # LOCAL FIX L79


@dataclass(frozen=True)
class Band:
    """The drivable band around one reference line: `low`/`high` lateral offsets per distance.

    `grid` is the reference line's own distance axis (metres), `x_m`/`z_m` its points and `heading`
    its direction at each one, so a caller can put a point at `base + offset` and get the place on
    the track that offset means. `low`/`high` are `None` where no lap measured the width.
    """

    folder: Path
    reference: int
    grid: tuple[float, ...]
    x_m: tuple[float | None, ...]
    z_m: tuple[float | None, ...]
    heading: tuple[float, ...]
    low: tuple[float | None, ...]
    high: tuple[float | None, ...]
    laps: tuple[int, ...]

    def index(self, distance: float) -> int:
        """The cell `distance` falls in — the nearest one, never off either end."""
        if not self.grid:
            return -1
        index = bisect.bisect_left(self.grid, float(distance))
        index = min(max(index, 1), len(self.grid) - 1) if len(self.grid) > 1 else 0
        return index

    def at(self, distance: float) -> tuple[float | None, float | None]:
        """`(low, high)` at `distance`, or `(None, None)` where nothing measured the width."""
        index = self.index(distance)
        if index < 0:
            return (None, None)
        return (self.low[index], self.high[index])

    def station(self, distance: float, x: float, z: float, *,
                window_m: float = STATION_WINDOW_M) -> float | None:
        """The station on this reference line that `(x, z)` is **nearest to**, near `distance`.

        The one rule for asking a band about a point: a lap's own `d` is the distance it travelled
        along its own line, and two lines round a 25 km circuit differ by metres at the far end
        (`_measure`'s own note). A point is therefore measured where it is, not where its own axis
        says — `(x, z)` against the 2 m cells of the reference line within `distance ± window_m`,
        the nearest cell winning, and a tie (a stretch where the reference lap kept one position
        through a hole in its rows) going to the cell nearest `distance`.

        The window is ±10 m on purpose. A circuit passes within a few metres of itself (the
        Nordschleife at 18 750 m: the two sides of one corner, 17 m apart along the axis), and the
        nearest cell of a wide window there is on the other side of the corner — a station 17 m away
        whose normal points the other way. Ten metres is more than the largest drift measured
        between two laps' axes at 8 400 m (9.1 m) and less than the closest a corner comes to
        itself along the axis. `None` when no cell of the window has a position.
        """
        if not self.grid:
            return None
        return _station_near(self.x_m, self.z_m, self.grid, self.index(float(distance)),
                             x, z, float(distance), float(window_m),
                             arrays=(_arrays_of(self.x_m, self.z_m)
                                     if float(window_m) >= _ARRAY_PASS_M else None))

    def offset_near_many(self, distances: "np.ndarray", xs: "np.ndarray", zs: "np.ndarray", *,
                         window_m: float = 25.0) -> list[float | None]:
        """`offset_near` for many points at once — the same answers, in the same order.

        LOCAL FIX L57 (rig 2026-12-10). `xs`/`zs` hold NaN where the point has no position, and such
        a point answers `None` (the caller's own rule). The station each point is nearest to is found
        for all of them in one pass (`_station_near_many`); the offset itself is `offset`, unchanged,
        one point at a time.
        """
        count = len(distances)
        out: list[float | None] = [None] * count
        if not self.grid or not count:
            return out
        rows = np.flatnonzero((xs == xs) & (zs == zs))
        if not rows.size:
            return out
        stations = np.asarray(distances, dtype=float)[rows]
        px, pz = xs[rows], zs[rows]
        grid = _tuple_array(self.grid)
        if len(self.grid) > 1:
            starts = np.clip(np.searchsorted(grid, stations, side="left"), 1, len(self.grid) - 1)
        else:
            starts = np.zeros(rows.size, dtype=np.int64)
        found = _station_near_many(self.x_m, self.z_m, self.grid, starts, px, pz, stations,
                                   float(window_m), _arrays_of(self.x_m, self.z_m), grid)
        for row, station, x, z in zip(rows.tolist(), found, px.tolist(), pz.tolist()):
            if station is not None:
                out[row] = self.offset(station, x, z)
        return out

    def near(self, distance: float, *, window_m: float = STATION_WINDOW_M) -> bool:
        """Does the reference line have a position anywhere within `window_m` of `distance`?

        A band is measured from a drive's laps, and a reference lap can lose rows (the 16:03-2 crash
        drive's do): there are stretches where the band knows no position at all. A point that falls
        there cannot be placed against this band — it is not "nowhere near the line", the line is not
        there — and a caller must say so rather than fail.
        """
        if not self.grid:
            return False
        index = self.index(float(distance))
        step = float(self.grid[1] - self.grid[0]) if len(self.grid) > 1 else float(window_m) or 1.0
        cells = max(1, int(round(float(window_m) / (step or 1.0))))
        lo = max(0, index - cells)
        hi = min(len(self.grid), index + cells + 1)
        return any(self.x_m[i] is not None and self.z_m[i] is not None for i in range(lo, hi))

    def reach(self, distance: float) -> float | None:
        """How far from the base at `distance` this cell can still speak for a point, metres.

        The cell's corridor reaches `low`..`high` either side of the reference line, so a point further
        out than that (plus `BAND_REACH_M`) is not measured across this cross-section: it belongs to
        another piece of road. The floor is the smoothing's own half-window — a cell's width already
        includes the evidence of `SMOOTH_M / 2` of road either side of it, so it speaks for a point that
        far along the road from itself, where its own width (a decimetre on a driven line) would say
        nothing. `None` where nothing measured the width.
        """
        low, high = self.at(distance)
        if low is None or high is None:
            return None
        return max(max(abs(float(low)), abs(float(high))) + BAND_REACH_M, SMOOTH_M / 2.0)

    def speaks_for(self, distance: float, x: float, z: float) -> bool:
        """Is the station at `distance` the piece of road `(x, z)` is on — may it answer for it?

        One question, asked by both halves of G48's band rule (v0.3.27): a station **holds** a point only
        if it speaks for it, and a point is only pulled back to a station that speaks for it. So the
        accept and the clamp cannot disagree about which piece of road the point is on — the
        disagreement the rig saw at Sebring's T9, where a point was accepted by one leg's corridor while
        its neighbour was pulled 1.77 m by the other leg's (`band_shift_m` 43.76 m on that drive). `False`
        where this band knows no position at `distance`, or where the cell measured no width.
        """
        found = self.reach(distance)
        if found is None:
            return False
        x0, z0 = self.base(distance)
        if x0 is None or z0 is None:
            return False
        return math.hypot(float(x) - x0, float(z) - z0) <= found

    def holds(self, distance: float, x: float, z: float, *,
              window_m: float = BAND_SEARCH_M, margin_m: float = 0.0) -> bool:
        """Does **any** station near `distance` that can reach the point hold it inside the band?

        The band is the corridor the driver's own laps prove is drivable. Asking only the geometrically
        nearest station answers for the wrong piece of road wherever a circuit runs beside itself: at
        Sebring's hairpin the two sides are metres apart, the nearest cell's normal points the other
        way, and the rig measured a point that is on the road being pulled back **2.01 m** (v0.3.24
        check, step 2). A point the corridor holds anywhere is on tarmac — there is nothing to correct.

        "Anywhere" is bounded by what a station's corridor can reach (`speaks_for`): without that bound
        a station 25-40 m up the road also answered for a point, because the *perpendicular* offset of a
        point that is merely ahead of you along the track is small — and the rig's Sebring line was then
        clamped to that other cross-section (`band_shift_m` 43.76 m, 29 points by more than a decimetre,
        the visible zig-zag at T9's apex). A station whose corridor cannot reach the point is not
        evidence about it.

        The search runs `BAND_SEARCH_M`, not `STATION_WINDOW_M`, because the station a point is on is not
        the station its own distance names wherever two laps' axes drift: through a hairpin they drift by
        `pi * dR`, and the point has to be allowed to find its own cross-section before the band may say
        it is outside every corridor. The near window is searched first and the wide one only if nothing
        near holds the point — the drift is 9.1 m at 8 400 m on the Nordschleife, so the wide search is
        the hairpin's own cost and not every point's.
        """
        if not self.grid:
            return False
        index = self.index(float(distance))
        step = float(self.grid[1] - self.grid[0]) if len(self.grid) > 1 else float(window_m) or 1.0
        near = max(1, int(round(STATION_WINDOW_M / (step or 1.0))))
        far = max(near, int(round(float(window_m) / (step or 1.0))))
        x, z = float(x), float(z)
        floor = SMOOTH_M / 2.0
        for cells in ((near, far) if far > near else (near,)):
            lo = max(0, index - cells)
            hi = min(len(self.grid), index + cells + 1)
            for i in range(lo, hi):
                low, high = self.low[i], self.high[i]
                if low is None or high is None:
                    continue
                x0, z0 = self.x_m[i], self.z_m[i]
                if x0 is None or z0 is None:
                    continue
                # `speaks_for`, inlined for the one place it is asked fifty times per point: a cell can
                # only answer for a point its own corridor reaches
                reach = max(max(abs(low), abs(high)) + BAND_REACH_M, floor)
                dx, dz = x - x0, z - z0
                if dx * dx + dz * dz > reach * reach:
                    continue
                angle = self.heading[i]
                offset = -dx * math.sin(angle) + dz * math.cos(angle)
                if (low - float(margin_m)) <= offset <= (high + float(margin_m)):
                    return True
        return False

    def offset_near(self, distance: float, x: float, z: float, *,
                    window_m: float = 25.0) -> float | None:
        """The signed lateral offset of `(x, z)` at the station it is nearest to — `offset`, framed.

        `offset()` answers "how far from the line is this point, measured across the station
        `distance` names"; this answers the question a caller actually has about a recorded point,
        "how far from the line is this point, measured across the station it is at" (`station`).
        """
        found = self.station(distance, x, z, window_m=window_m)
        if found is None:
            return None
        return self.offset(found, x, z)

    def base(self, distance: float) -> tuple[float | None, float | None]:
        """The reference line's own point at `distance` (linear between cells)."""
        if not self.grid:
            return (None, None)
        index = self.index(distance)
        if len(self.grid) == 1:
            return (self.x_m[0], self.z_m[0])
        lo, hi = max(0, index - 1), index
        span = self.grid[hi] - self.grid[lo] or 1.0
        w = (float(distance) - self.grid[lo]) / span
        x0, x1 = self.x_m[lo], self.x_m[hi]
        z0, z1 = self.z_m[lo], self.z_m[hi]
        if x0 is None or x1 is None or z0 is None or z1 is None:
            return (None, None)
        return (x0 * (1 - w) + x1 * w, z0 * (1 - w) + z1 * w)

    def angle(self, distance: float) -> float:
        """The reference line's heading at `distance`, radians, as `_lateral` uses it."""
        index = self.index(distance)
        return self.heading[index] if index >= 0 and self.heading else 0.0

    def offset(self, distance: float, x: float, z: float) -> float | None:
        """The signed lateral offset of a point at `distance` — `_lateral`'s own arithmetic."""
        x0, z0 = self.base(distance)
        if x0 is None or z0 is None:
            return None
        angle = self.angle(distance)
        dx, dz = float(x) - x0, float(z) - z0
        return -dx * math.sin(angle) + dz * math.cos(angle)

    def point(self, distance: float, offset: float) -> tuple[float, float] | None:
        """The place `offset` metres to the side of the reference line at `distance`."""
        x0, z0 = self.base(distance)
        if x0 is None or z0 is None:
            return None
        angle = self.angle(distance)
        # the normal of the reference's direction, on `_lateral`'s sign convention
        return (x0 - float(offset) * math.sin(angle), z0 + float(offset) * math.cos(angle))

    def inside(self, distance: float, x: float, z: float, *, margin_m: float = 0.0) -> bool | None:
        """Is this point inside the band? `None` when no lap measured the width there."""
        low, high = self.at(distance)
        if low is None or high is None:
            return None
        offset = self.offset(distance, x, z)
        if offset is None:
            return None
        return bool((low - margin_m) <= offset <= (high + margin_m))

    def clamp(self, distance: float, offset: float) -> float | None:
        """`offset` pulled inside the band at `distance`, or `None` where the width is unknown."""
        low, high = self.at(distance)
        if low is None or high is None:
            return None
        return min(max(float(offset), low), high)


def _grid_of(lap, step_m: float) -> list[float]:
    """The lap's own distance axis, one cell every `step_m` — the row nearest each step."""
    distances = [float(value) for value in lap.d if value is not None]
    if not distances:
        return []
    end_m = distances[-1]
    grid: list[float] = []
    distance = 0.0
    index = 0
    while distance <= end_m:
        while index + 1 < len(distances) and distances[index + 1] <= distance:
            index += 1
        grid.append(distance)
        distance += step_m
    return grid


def _sample(lap, name: str, grid: Sequence[float]) -> list[Any]:
    """One channel of a lap at `grid` distances: the nearest row's value, `None` where absent.

    A cell more than `ROW_GAP_M` past the last row before it is **not** filled with that row: a
    recording that lost a moment (the 16:03 drive's crash leaves 46 m with no rows at all) has no
    position to give there, and repeating the position it had before the hole would measure every
    other lap's points against a point 40 m up the road — a band, and a clamp, out of a guess. An
    empty cell is not a zero (§13 D1) and here it is not a stale value either.
    """
    if not lap.has(name):
        return [None] * len(grid)
    distances = [float(value) for value in lap.d if value is not None]
    values = lap.get(name)
    out: list[Any] = []
    index = 0
    for distance in grid:
        while index + 1 < len(distances) and distances[index + 1] <= distance:
            index += 1
        if index < len(distances) and distance - distances[index] > ROW_GAP_M:
            out.append(None)
            continue
        value = values[index] if index < len(values) else None
        out.append(None if value is None or value != value else float(value))
    return out


def _on_road(lap, grid: Sequence[float]) -> list[bool]:
    """Per grid cell: were all four wheels on the road (or a kerb) there?

    A wheel whose terrain the file does not carry is not evidence of anything, so a cell with any
    missing wheel is **not** counted as on-road: the band may only be built from rows that say where
    the car was.
    """
    columns = [_sample(lap, f"terrain_{wheel}", grid) for wheel in ("fl", "fr", "rl", "rr")]
    out: list[bool] = []
    for index in range(len(grid)):
        values = [column[index] for column in columns]
        if any(value is None for value in values):
            out.append(False)
            continue
        out.append(not any(int(value) in OFF_SURFACE for value in values))
    return out


#: LOCAL FIX L53 (rig 2026-12-10): see `_station_near`. The same allowance, for the same reason, as
#: `core.ideal_joins._NEAR_TIE`.
_NEAR_TIE = 1e-12
#: The array pass costs the same whatever the window (measured on the rig, twice: 11.2 / 11.0 µs a
#: question), and the walk costs by the cell: 9.9 / 9.7 µs over a 25 m window (25 cells), 20.4 /
#: 20.5 µs over 60 m (61 cells). So the pass is used from 40 cells up and the walk below that.
_ARRAY_PASS_CELLS = 40
_ARRAY_PASS_M = 40.0
_ARRAYS: "OrderedDict[tuple[int, int], tuple[Any, Any, Any]]" = OrderedDict()
_ARRAYS_MOST = 64
_ARRAYS_LOCK = threading.Lock()


def _position_arrays(xs: Sequence[Any], zs: Sequence[Any]):
    """`(x, z)` as float arrays with NaN for an empty cell — or `None` if a cell holds a NaN number.

    A NaN that is a *number* in the list is treated by the cell-by-cell rule in its own way (it can be
    the first cell kept), so a line that has one is left to that rule entirely.
    """
    for values in (xs, zs):
        for value in values:
            if value is not None and value != value:
                return None
    return (np.array([np.nan if value is None else value for value in xs], dtype=float),
            np.array([np.nan if value is None else value for value in zs], dtype=float))


def _arrays_of(xs: Any, zs: Any):
    """`_position_arrays` of a band's own two tuples, made once and kept for the last few bands."""
    if not isinstance(xs, tuple) or not isinstance(zs, tuple):
        return None
    key = (id(xs), id(zs))
    with _ARRAYS_LOCK:
        kept = _ARRAYS.get(key)
        if kept is not None and kept[0] is xs and kept[1] is zs:
            _ARRAYS.move_to_end(key)
            return kept[2]
    made = _position_arrays(xs, zs)
    with _ARRAYS_LOCK:
        _ARRAYS[key] = (xs, zs, made)               # the tuples are held, so the ids stay theirs
        _ARRAYS.move_to_end(key)
        while len(_ARRAYS) > _ARRAYS_MOST:
            _ARRAYS.popitem(last=False)
    return made


def _tuple_array(values: Any) -> "np.ndarray":
    """A tuple of numbers as a float array, made once and kept for the last few tuples asked."""
    if not isinstance(values, tuple):
        return np.asarray(values, dtype=float)
    key = (id(values), -1)
    with _ARRAYS_LOCK:
        kept = _ARRAYS.get(key)
        if kept is not None and kept[0] is values:
            _ARRAYS.move_to_end(key)
            return kept[2]
    made = np.asarray(values, dtype=float)
    with _ARRAYS_LOCK:
        _ARRAYS[key] = (values, None, made)
        _ARRAYS.move_to_end(key)
        while len(_ARRAYS) > _ARRAYS_MOST:
            _ARRAYS.popitem(last=False)
    return made


#: How many points `_station_near_many` works on at a time: the pass makes a few arrays of
#: points x window cells, and this keeps each of them to a few megabytes on a 25 km lap.
_MANY_ROWS = 4096


def _station_near_many(xs: Sequence[Any], zs: Sequence[Any], grid: Sequence[float],
                       starts: "np.ndarray", px: "np.ndarray", pz: "np.ndarray",
                       distances: "np.ndarray", window_m: float, arrays: Any,
                       grid_array: "np.ndarray | None" = None) -> list[float | None]:
    """`_station_near` for many points at once: the same answer for each, in the same order.

    LOCAL FIX L57 (rig 2026-12-10). One rebuild of 40 drives asked `_station_near` 818 713 times, a
    point at a time (8.5 s). Here the distance from every point to every cell of its own window is
    worked out together. A point with exactly one cell within `_NEAR_TIE` of its nearest has that
    cell's station as its answer — it is the only cell the walk could choose. Every other point (two
    cells level, a point exactly on a cell twice over, a distance too small or large to scale, a
    line whose positions cannot be put in arrays) is handed to `_station_near` itself. `px`/`pz`
    must be numbers: a caller leaves out the points that have no position.
    """
    total = len(px)
    count = len(grid)
    if not count or not total:
        return [None] * total
    starts = np.clip(np.asarray(starts, dtype=np.int64), 0, count - 1)
    if arrays is None or len(arrays[0]) != count:
        return [_station_near(xs, zs, grid, int(start), x, z, distance, window_m)
                for start, x, z, distance in zip(starts.tolist(), px.tolist(), pz.tolist(),
                                                 np.asarray(distances, dtype=float).tolist())]
    if grid_array is None:
        grid_array = _tuple_array(grid)
    step = float(grid[1] - grid[0]) if count > 1 else float(window_m) or 1.0
    cells = max(1, int(round(float(window_m) / (step or 1.0))))
    window = np.arange(-cells, cells + 1, dtype=np.int64)
    out: list[float | None] = []
    for first in range(0, total, _MANY_ROWS):
        part = slice(first, first + _MANY_ROWS)
        begin = starts[part]
        x, z = px[part], pz[part]
        index = begin[:, None] + window[None, :]
        outside = (index < 0) | (index >= count)
        np.clip(index, 0, count - 1, out=index)
        dx = x[:, None] - arrays[0][index]
        dz = z[:, None] - arrays[1][index]
        gaps = dx * dx + dz * dz
        gaps[outside] = np.nan
        least = np.fmin.reduce(gaps, axis=1)                     # NaN: no cell there has a position
        nothing = least != least
        zero = least == 0.0
        with np.errstate(over="ignore", invalid="ignore"):
            limit = np.where(zero, 0.0, least * (1.0 + _NEAR_TIE))
            near = gaps <= limit[:, None]
        scalable = zero | ((least > 1e-280) & (least < 1e280))
        single = scalable & (near.sum(axis=1) == 1) & (x == x) & (z == z)
        best = near.argmax(axis=1) + begin - cells
        stations = grid_array[np.clip(best, 0, count - 1)].tolist()
        answers: list[float | None] = [station if one else None
                                       for station, one in zip(stations, single.tolist())]
        again = np.flatnonzero(~single & ~(nothing & (x == x) & (z == z)))
        if again.size:
            ds = np.asarray(distances, dtype=float)[part]
            for row in again.tolist():
                answers[row] = _station_near(xs, zs, grid, int(begin[row]), float(x[row]),
                                             float(z[row]), float(ds[row]), window_m)
        out.extend(answers)
    return out


def _station_near(xs: Sequence[Any], zs: Sequence[Any], grid: Sequence[float], start: int,
                  x: float, z: float, distance: float | None = None,
                  window_m: float = STATION_WINDOW_M, *, arrays: Any = None) -> float | None:
    """The station nearest `(x, z)` within `window_m` of the cell `start`, as `Band.station`.

    One rule for the band and for the page: the cells `start ± window_m` are searched for the one
    nearest the point in x/z, and a tie goes to the cell whose station is nearest `distance` (a
    stretch where the reference lap kept one position across a hole in its rows). The **window** is
    what keeps a point on the piece of road its own distance names where the circuit runs beside
    itself — the nearest cell of the whole grid would be on the other side of that corner. It is
    `STATION_WINDOW_M` for a measurement framed near a distance and `BAND_SEARCH_M` when the point's
    own cross-section has to be found across the drift of a hairpin (v0.3.27; `Band.reach` is what
    stops the wider look from answering across the corner).
    """
    count = len(grid)
    if not count:
        return None
    start = min(max(int(start), 0), count - 1)
    step = float(grid[1] - grid[0]) if count > 1 else float(window_m) or 1.0
    cells = max(1, int(round(float(window_m) / (step or 1.0))))
    lo = max(0, start - cells)
    hi = min(count, start + cells + 1)
    best: int = -1
    best_key: tuple[float, float] | None = None
    #: LOCAL FIX L53 (rig 2026-12-10): this was asked 818 713 times in one rebuild of 40 drives, each
    #: time walking every cell of the window. With the line's positions as arrays (`arrays`) and a
    #: wide window, the distances to all cells are worked out in one pass and only the cells within
    #: `_NEAR_TIE` of the nearest go through the comparison below — the comparison itself is unchanged
    #: and still decides, so the answer is the one the full walk gives. A narrow window, and anything
    #: the pass is not sure about, walks them all as before.
    cells_to_compare: Any = range(lo, hi)
    if (arrays is not None and hi - lo >= _ARRAY_PASS_CELLS and x == x and z == z
            and len(arrays[0]) == count):
        dx = float(x) - arrays[0][lo:hi]
        dz = float(z) - arrays[1][lo:hi]
        gaps = dx * dx + dz * dz
        least = np.fmin.reduce(gaps)
        if least != least:
            return None                              # no cell of the window has a position
        if least == 0.0:
            cells_to_compare = (np.flatnonzero(gaps == 0.0) + lo).tolist()
        elif 1e-280 < least < 1e280:
            cells_to_compare = (np.flatnonzero(gaps <= least * (1.0 + _NEAR_TIE)) + lo).tolist()
    for index in cells_to_compare:
        x0, z0 = xs[index], zs[index]
        if x0 is None or z0 is None:
            continue
        gap = (float(x) - float(x0)) ** 2 + (float(z) - float(z0)) ** 2
        along = abs(float(grid[index]) - float(distance)) if distance is not None else 0.0
        if best_key is None or gap < best_key[0] or (gap == best_key[0] and along < best_key[1]):
            best, best_key = index, (gap, along)
    if best < 0:
        return None
    return float(grid[best])


def _measure(folder: Path, numbers: list[int], reference: int) -> Band | None:
    """Read the laps once and build the band (the one place the numbers are made)."""
    from analysis.mistakes import load_lap

    paths = dict(timeloss.lap_files(folder))
    if int(reference) not in paths:
        return None
    try:
        ref = load_lap(paths[int(reference)], int(reference))
    except Exception:                      # a lap that cannot be read has no band (D1)
        return None
    grid = _grid_of(ref, BAND_M)
    if len(grid) < 4:
        return None
    xs = _sample(ref, "x_m", grid)
    zs = _sample(ref, "z_m", grid)
    if not any(value is not None for value in xs) or not any(value is not None for value in zs):
        return None
    heading = charts._headings(xs, zs)
    lows: list[float | None] = [None] * len(grid)
    highs: list[float | None] = [None] * len(grid)
    used: list[int] = []
    reference_arrays = _position_arrays(xs, zs)      # LOCAL FIX L53: `xs`, `zs` do not change below
    reference_grid = np.asarray(grid, dtype=float)   # LOCAL FIX L57: nor does `grid`
    for number in numbers:
        path = paths.get(int(number))
        if path is None:
            continue
        try:
            lap = ref if int(number) == int(reference) else load_lap(path, int(number))
        except Exception:
            continue
        own = grid if int(number) == int(reference) else _grid_of(lap, BAND_M)
        own_x = xs if int(number) == int(reference) else _sample(lap, "x_m", own)
        own_z = zs if int(number) == int(reference) else _sample(lap, "z_m", own)
        on_road = _on_road(lap, own)
        if not any(on_road):
            continue
        used.append(int(number))
        # LOCAL FIX L57: the station of every point of this lap, found together before the loop
        # below asks for them one by one (the answers are `_station_near`'s own)
        stations_of: dict[int, float | None] = {}
        if int(number) != int(reference):
            asked = [row for row, (x, z, ok) in enumerate(zip(own_x, own_z, on_road))
                     if ok and x is not None and z is not None]
            if asked:
                at_m = np.array([float(own[row]) for row in asked], dtype=float)
                found_all = _station_near_many(
                    xs, zs, grid, np.searchsorted(reference_grid, at_m, side="left"),
                    np.array([own_x[row] for row in asked], dtype=float),
                    np.array([own_z[row] for row in asked], dtype=float),
                    at_m, BAND_SEARCH_M, reference_arrays, reference_grid)
                stations_of = dict(zip(asked, found_all))
        # G48 (2026-12-03): each of the lap's points is filed at the station it is **nearest to**,
        # not at the cell its own distance happens to fall in. The search starts at the cell this
        # sample's own distance names — the two axes are the same circuit, metres apart at the far
        # end — and takes the nearest cell within `STATION_WINDOW_M` of it, so a hole in the
        # reference lap's rows (the 16:03 drive's crash leaves a stretch with no position at all)
        # moves the measurement forward with the lap instead of pinning it to the far side.
        for row, (distance, x, z, ok) in enumerate(zip(own, own_x, own_z, on_road)):
            if not ok or x is None or z is None:
                continue
            if float(distance) > grid[-1] + ROW_GAP_M:
                break                     # the reference lap ends here: it has no station further on
            if int(number) == int(reference):
                at = float(distance)          # the reference's own distance *is* its station
            else:
                found = stations_of[row]
                if found is None:
                    continue
                at = float(found)
                if abs(at - float(distance)) > BAND_SEARCH_M:
                    continue              # past the end of a shorter reference lap: not its station
            offset = charts._lateral(xs, zs, grid, heading, at, x, z)
            if offset is None:            # the reference has no position there: nothing to file
                continue
            index = bisect.bisect_left(grid, at)
            index = min(max(index, 0), len(grid) - 1)
            if lows[index] is None or offset < lows[index]:
                lows[index] = offset
            if highs[index] is None or offset > highs[index]:
                highs[index] = offset
    half = max(0, int(round(SMOOTH_M / (2 * BAND_M))))

    def smooth_side(values: list[float | None], pick) -> tuple[float | None, ...]:
        out: list[float | None] = []
        for index in range(len(values)):
            window = [v for v in values[max(0, index - half):index + half + 1] if v is not None]
            out.append(pick(window) if window else None)
        return tuple(out)

    return Band(folder=folder, reference=int(reference), grid=tuple(grid),
                x_m=tuple(xs), z_m=tuple(zs), heading=tuple(heading),
                low=smooth_side(lows, min), high=smooth_side(highs, max),
                laps=tuple(sorted(set(used))))


def band(folder: str | Path, laps: Iterable[int] | None = None, *,
         reference: int | None = None) -> Band | None:
    """The drivable band around `folder`'s reference line, from the laps whose wheels stayed on road.

    `laps` defaults to every lap of the folder the reader calls a whole, valid timed lap (the same
    rule the ideal lap uses, `laps.pb.qualifying`), capped at `MAX_LAPS`: the best first, then the most
    recent. `reference` names the lap the offsets are measured from; without it the quickest lap of
    those given is the reference, so the band is always expressed in the frame of a lap the driver
    actually drove.
    """
    folder = Path(folder)
    try:
        meta = timeloss.read_meta(folder)
    except (OSError, ValueError):
        return None
    from core.session import summary

    try:
        answer = summary(folder)
    except Exception:                      # an unreadable folder has no band, never a page error
        return None
    if str(answer.get("source") or "").lower().startswith("simhub"):
        return None                        # B7: a SimHub window records no x/z by construction
    # ... and for every other source the evidence is the file itself: `_measure` below refuses a
    # reference lap with no `x_m`/`z_m`, so a folder that promises positions and has none is no band
    # either (a synthetic fixture carries real x/z under its own source id).
    qualifying = [row for row in answer.get("lap_details") or []
                  if isinstance(row, dict) and row.get("type") == "timed" and row.get("valid")
                  and row.get("usable") and row.get("whole") is not False
                  and row.get("possible") is not False
                  and isinstance(row.get("time_s"), (int, float))]
    if laps is not None:
        wanted = {int(number) for number in laps}
        qualifying = [row for row in qualifying if int(row.get("number") or 0) in wanted]
    if not qualifying:
        return None
    qualifying.sort(key=lambda row: (float(row["time_s"]), int(row.get("number") or 0)))
    numbers = [int(row["number"]) for row in qualifying][:MAX_LAPS]
    ref_number = int(reference) if reference is not None else numbers[0]
    if ref_number not in numbers:
        numbers.insert(0, ref_number)
    key = (str(folder), tuple(numbers), ref_number,
           tuple(sorted((row.get("number"), round(float(row["time_s"]), 3)) for row in qualifying)))
    with _LOCK:
        kept = _CACHE.get(key, memory.MISSING)
        if kept is not memory.MISSING:
            return kept                       # a remembered "no band here" is an answer too
    result = _packed_take(key)                            # LOCAL FIX L79
    if result is None:
        result = _measure(folder, numbers, ref_number)
        _packed_put(key, result)
    with _LOCK:
        _CACHE.put(key, result, memory.nbytes_of(result, sample=32))
    return result


#: LOCAL FIX L79 (rig 2026-12-11): **a measured band is kept small, so it is measured once.** The
#: bands share the app's 256 MB with the laps' traces, and one drive's Lines piece reads about
#: 215 MB of those — so a band was thrown out before the next drive asked for it: after one new
#: drive the warm-up measured 125 bands of which 24 were different (47.8 s of 136 s). Held as plain
#: number arrays a band is a tenth of its size. The numbers are the same numbers: 64-bit floats go
#: in and the same 64-bit floats come out, `None` for an empty cell; a band with anything else in
#: it is not packed at all. Same key as `_CACHE`, so it answers for exactly the same question.
_PACKED: "OrderedDict[Any, tuple[Band, dict[str, np.ndarray], int]]" = OrderedDict()
_PACKED_MOST_BYTES = 32 * 1024 * 1024
_PACKED_FIELDS = ("grid", "x_m", "z_m", "heading", "low", "high")


def _packed_put(key: Any, band: Band | None) -> None:
    if not isinstance(band, Band):
        return
    arrays: dict[str, np.ndarray] = {}
    for name in _PACKED_FIELDS:
        values = getattr(band, name)
        if not isinstance(values, tuple) or not all(
                value is None or (type(value) is float and value == value) for value in values):
            return
        arrays[name] = np.array([np.nan if value is None else value for value in values],
                                dtype=np.float64)
    size = sum(int(array.nbytes) for array in arrays.values())
    if size > _PACKED_MOST_BYTES:
        return
    bare = dataclasses.replace(band, **{name: () for name in _PACKED_FIELDS})
    with _LOCK:
        _PACKED[key] = (bare, arrays, size)
        _PACKED.move_to_end(key)
        while sum(entry[2] for entry in _PACKED.values()) > _PACKED_MOST_BYTES:
            _PACKED.popitem(last=False)


def _packed_take(key: Any) -> Band | None:
    with _LOCK:
        kept = _PACKED.get(key)
        if kept is None:
            return None
        _PACKED.move_to_end(key)
        bare, arrays, _size = kept
    fields = {}
    for name, array in arrays.items():
        values = array.tolist()
        for index in np.flatnonzero(array != array).tolist():
            values[index] = None
        fields[name] = tuple(values)
    return dataclasses.replace(bare, **fields)


