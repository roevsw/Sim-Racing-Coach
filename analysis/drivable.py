"""G48's rule: a sector is a best only when the lap it came from can be driven as part of the ideal.

The ideal lap is the best 200 m of every part of the track added up, so it is an estimate of a lap —
and the driver's decision of 2026-12-03 is that the estimate must be a lap the driver could drive. The rig's
counter-example is Sebring's T9 (`..._1245_...-3`): the ideal took sector 14 (2 600–2 800 m) from
**lap 3**, 4.253 s against the PB lap 8's 4.440 s — and that 4.253 s is the missing braking. Lap 3
reached T9 at 136 km/h where the PB arrives at 105, did not brake, left the road at 2 792 m (dirt,
then grass), is 24–49 m off lap 8's line, slows to 5 km/h and reverses. Its sector 15 costs 33.601 s,
so nothing was wrong with the *sum*: the "best" in sector 14 was a moment that cannot be driven, and
the ideal then joined it to lap 4's sector 15 (6.190 s, started at 64 km/h on the line) — about
30 km/h and 23 m apart at the join. The driver: *"this is a corner and all the other laps it is a
smooth one … it does not follow track shape nor the other laps' corner transition and smoothness."*

So this module answers one question, for one lap's sector, and answers it for whoever asks:

**(a) Did the lap leave the road?** `Evidence.left_road(lap, from_m, to_m)` looks at the surface
under each wheel with `analysis.offtrack`'s own detector and codes (`OFF_SURFACE`: grass, gravel,
grasscrete, run-off, illegal strip and paint — a kerb is driving), and refuses the sector when a
wheel was off inside it **or in the run-in to the next one**, the first `RUN_IN_M` metres past its
end. A sector whose lap goes off at its end is the run-in to a mistake, not a best: the time was
bought by not braking for the corner that follows. Excursions the detector itself separates out as
the pit lane are not counted, and a lap whose file carries no terrain channel is **no evidence**, so
nothing is refused on that ground (a SimHub window records no surfaces at all).

**(b) Can the sector be joined to the one beside it?** `join(exit_state, entry_state)` compares where
and how fast the outgoing sector's lap was at the boundary with where and how fast the incoming
sector's lap was at the same distance. Two bounds, and both are measured on the recorded drives on the
development machine rather than guessed. Where the car was: two laps of one drive that both had every
wheel on tarmac are up to **18.3 m** apart at the same distance (Monza 2 200 m, the first chicane's
exit, laps 5 and 20; 4.6 m on the 16:03 Nordschleife, 6.1 m on the 11:34, 6.7 m at Imola), while the rig's
refused join is 23 m apart with the car off the road — so `JOIN_POS_M` = 20 m, above every line the
driver really drove and below the one the driver did not. How fast: the chosen best sectors of the drives here
are at most **34.4 km/h** apart in speed at their shared boundary (median 4.9 — at one point on the
track two laps can be braking at different moments, so this bound is loose on purpose), and
`JOIN_SPEED_KMH` = 40 km/h sits above that; at 30 km/h the rule refuses an honest Monza join and the
sum rises 0.04 s for nothing, and at 25 km/h it refuses three. A sector whose ends have no x/z at all
(a SimHub copy, a fixture without positions) is again no evidence and refuses nothing: the bounds are
only ever applied to two points somebody recorded.

On the rig's own Sebring case it is rule (a), not the join, that does the work: lap 3's wheels leave
the road at 2 792 m, 8 m before sector 14 ends, so the sector is refused whichever way it is joined —
and the join bound is the second net, for the same shape when the surface channel does not show it
(a tarmac run-off reads as road) or when the two ends are far apart with nothing off the road at all.

**(c) Then the next-best drivable sector fills the slot.** Which one that is, is `analysis.theory`'s
answer and not a second rule here: it builds the **quickest chain** of sectors whose every boundary
this module accepts (a shortest path over sector × candidate), so a refused sector is filled by the
next lap that can be driven there and the sum **rises** by exactly the difference — never silently
quicker. `theoretical_best` reports the sectors it had to replace (`refused`, with the rule's words)
and any sector where nothing at all could be driven (`forced`, where the quickest cell is kept so the
lap stays complete and the page says the sector could not be driven cleanly), and its sentence says
so.

Nothing here widens a bound to make an answer come out, and `None` is never "open": no surfaces means
no refusal, no positions means no join verdict, and the caller is told which of the two it got.

**Cost, since K1.** Nothing here parses a lap on a page view. The spans of rule (a) and the states
rule (b) compares come from `laps.facts` — the nine columns, the surface detector and the join basis
worked out once when the lap was saved — so `evidence(folder)` is a read of a few small records: on
the 13-lap 16:03 Nordschleife drive it took 3.1 s cold as rows and takes **0.05 s** as facts (the
first, one-off build of the facts is the 0.3 s a lap that used to be paid here). `Evidence.marks` is
that record: the state the recording states at every distance a sector bound can name, measured by
`Evidence.state` itself. A distance *between* the marks — a page cursor, a graph — reads that one
lap's nine columns the first time it is asked (`Evidence.paths`), so an arbitrary distance is
answered exactly as it always was and the sector-bound path, which is the ideal lap's, reads no lap
file at all. `tests/test_k1_facts.py` pins both halves: 1 651 sectors of rule (a), 21 294 joins and
every sector bound compare equal to the row measurement, bit for bit where the rule asks.

The evidence is kept on the folder's identity (`CACHE_BYTES` bounds it by megabyte, not by count),
and a folder read from records has no join basis to hold: its 26 marks a lap are a few kB. The
surface detector is still `analysis.offtrack.find_excursions` itself, run by `laps.facts` on a
`Lap` built from those nine columns — the same `Lap` for every channel it reads — so there is one
detector and not two.

... and "nothing after that" is a promise the cache has to keep, which is what J4 (v0.3.22) found it
was not doing. The ideal lap of one drive reads the evidence of **every drive it may add up** — 7 on
the rig's Nordschleife — while the cache held six *folders*, so every ask evicted a folder it had
just measured and the next ask read all of them again. Measured here on a 12-drive Nordschleife pool,
the ideal's second and third asks cost **12.59 s and 12.40 s** at v0.3.21 and **0.04 s and 0.04 s**
now, for the same ideal to the millisecond (440.051); the Report's second page went 15.10 s → 2.81 s
and the Lines tab 16.17 s → 3.61 s. The bound is `CACHE_BYTES` (the memory the answer costs) and
`hold()` keeps one ask's working set while that ask is open, so a corpus that outgrows the cache
loses time and never the answer.
"""

from __future__ import annotations

import contextlib
import math
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from analysis import series
from analysis.mistakes import Lap
from analysis.offtrack import find_excursions

__all__ = [
    "RUN_IN_M",
    "JOIN_POS_M",
    "JOIN_SPEED_KMH",
    "CACHE_BYTES",
    "State",
    "Verdict",
    "Evidence",
    "evidence",
    "hold",
    "join",
    "forget",
]

#: How far past a sector's end its run-in reaches: half a micro-sector. A mistake whose cause is in
#: the sector before it announces itself within this distance — the rig's Sebring lap 3 is off the
#: road 8 m before sector 14 ends, and the 19:01 Nordschleife lap 15 is off at 3 985 m, 15 m before
#: sector 20 ends.
RUN_IN_M = 100.0

#: How far apart two points at the same distance may be and still be one car's line: the width of the
#: track the driver's own laps prove. Two laps of one drive that both had every wheel on tarmac are up
#: to **18.3 m** apart at the same distance (Monza 2 200 m, the first chicane's exit, laps 5 and 20 —
#: and the same measurement is 6.7 m on the 16:03 Nordschleife, 6.1 m on the 11:34, 6.7 m at Imola),
#: so 20 m is above every line the driver really drove and below the rig's Sebring join — 23 m, with
#: the car off the road — which the rule must refuse.
JOIN_POS_M = 20.0

#: ... and how far apart their speeds may be. Every honest join here is at most 34.4 km/h (median
#: 4.9 km/h): at the same point on the track two laps can be braking at different moments, so this
#: bound is loose on purpose and the position bound is the one that decides the rig's case.
JOIN_SPEED_KMH = 40.0

#: The columns this rule reads. `analysis.offtrack` needs `lap_dist_m`, `t_s`, `speed_kmh` and the
#: four terrain channels; the join needs the positions. Nothing else is parsed.
CHANNELS = ("lap_dist_m", "t_s", "speed_kmh", "x_m", "z_m",
            "terrain_fl", "terrain_fr", "terrain_rl", "terrain_rr")

#: How near a stored mark a distance has to be to be answered from `laps.facts` rather than the rows.
#: The marks inside a lap's first and last 25 m are its own rows (~1.2 m apart on the Nordschleife), so
#: this covers exactly the interpolation the live rule does and no more.
MARK_NEAR_M = 2.0

#: What the evidence may hold: **bytes of join basis**, not a count of folders.
#:
#: The count was the fault (J4, v0.3.22). One ideal ask reads the evidence of *every drive it may add
#: up*, and that is a property of the question and not of the cache: the rig's Nordschleife ideal
#: spans 7 drives, so `_CACHE_ENTRIES = 6` could never hold one ask's working set, and `evidence()`
#: evicted the folder this same ask had just measured. A cap below the working set does not degrade
#: gracefully either: `theoretical_best` walks its sectors in one fixed order, so each ask re-reads
#: the same folders in the same order and the cache misses **every** time (measured here on a pool of
#: 9 drives of the same track: 23.3 s then 7.9 s then 7.8 s, 9 re-measures an ask; with 12: 12.4 s,
#: 13.99 s). That is the driver's "I can not change to lines, or report".
#:
#: So the bound is the memory the answer costs. Four `float64` arrays per lap are 0.71 MB on the 25 km
#: Nordschleife (measured on the 16:03 drive: 36 675 rows a lap, 9.26 MB for its 13 laps), and a lap's
#: excursion spans are charged `LAP_BYTES` on top. 192 MB is ~270 Nordschleife laps — the rig's own
#: Nordschleife pool (7 drives of 13 laps, ≈ 65 MB) three times over — and about a tenth of what the
#: Report page of one 28-lap drive already builds (1.4 GB, G19). What it holds at the rig's 40 folders
#: is therefore *all* of them: 40 folders of short laps are a few MB, and 40 Nordschleife drives of 13
#: laps is 260 MB, of which 192 MB stays and the rest is re-read by an ask that needs it — the answer
#: never changes, only the time.
CACHE_BYTES = 192 * 1024 * 1024

#: What one lap costs besides its arrays: the excursion spans of rule (a) and the dict entries that
#: name the lap. A few hundred bytes, rounded up so a cache of thousands of tiny fixtures is bounded
#: too (a test folder has no arrays worth counting and must still not accumulate without limit).
LAP_BYTES = 1024

_LOCK = threading.Lock()
#: Oldest first, and a hit moves its key to the end: the least recently *used* goes first, so a folder
#: every ask reads is not evicted because it was measured long ago.
_CACHE: "OrderedDict[tuple[Any, ...], Evidence | None]" = OrderedDict()
#: What each cached folder costs, so `_BYTES` can be kept exact on a hit and on a replacement.
_SIZES: dict[tuple[Any, ...], int] = {}
_BYTES = 0
#: How many asks are open (`hold`). While one is, nothing it reads is evicted: one ask may be larger
#: than the budget and must still not evict its own working set, which is the whole of the fault.
_HOLD = 0
_PINNED: "set[tuple[Any, ...]]" = set()


# ------------------------------------------------------------------------------------------------
# The answers
# ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class State:
    """Where one lap was at one distance: its point on the track and its speed there."""

    distance_m: float
    x_m: float | None = None
    z_m: float | None = None
    speed_kmh: float | None = None

    @property
    def placed(self) -> bool:
        """True when the recording says where the car was: a join cannot be judged without it."""
        return self.x_m is not None and self.z_m is not None


@dataclass(frozen=True)
class Verdict:
    """The rule's answer, with the numbers it measured — and never a silence taken for a yes.

    `known=False` is the case this module refuses to answer: no surfaces recorded (so no excursion is
    known, `ok=True`), or no position on one side of a join (so no gap is known, `ok=True`). A caller
    that wants to say why a sector was refused prints `why`; a caller that wants the numbers reads
    `gap_m`/`speed_kmh`, either of which may be None even when the other decided the answer.
    """

    ok: bool
    why: str = ""
    gap_m: float | None = None
    speed_kmh: float | None = None
    known: bool = True


#: The answer that refuses nothing and measured nothing.
_UNKNOWN = Verdict(ok=True, known=False)


@dataclass(frozen=True)
class Evidence:
    """What one folder's lap files say about where each lap went and what it drove over.

    `excursions` is per lap the stretches `analysis.offtrack` reports as off the racing surface (the
    pit lane left out — the detector separates it), and `axis` is per lap the distance/x/z/speed
    columns the join needs. Both are `None`-free: a distance a lap did not reach has no state.

    `marks` is the same state as the recording itself states it at the distances the sector grid asks
    — every 200 m the lap reached, its own first and last row, the folder's length and the rows inside
    its first and last 25 m — as `(distance_m, x_m, z_m, speed_kmh)`, measured by `state()`'s own
    interpolation and stored per lap by `laps.facts`. A page's ideal reads those (a few hundred numbers
    a lap) instead of this module's four arrays (0.7 MB a lap), and gets the same point on the track;
    `paths` names each lap's file, which is read **only** if a state off that lattice is asked, so the
    sector-bound path never parses a lap and a page cursor over an arbitrary distance is answered
    exactly as before.
    """

    folder: Path
    #: lap number -> `(start_m, end_m)` of every excursion, ascending
    excursions: dict[int, tuple[tuple[float, float], ...]]
    #: lap number -> the four `float64` arrays (distance, x, z, speed) with the empty cells dropped
    axis: dict[int, tuple[Any, ...]]
    #: lap number -> `(distance, x, z, speed)` at every distance a sector bound can name
    marks: dict[int, tuple[tuple[float, float | None, float | None, float | None], ...]] = \
        field(default_factory=dict)
    #: lap number -> its lap file, read once if a state between the marks is asked
    paths: dict[int, Path] = field(default_factory=dict)

    # -- rule (a) ---------------------------------------------------------------------------------
    def left_road(self, lap: int, from_m: float, to_m: float,
                  *, run_in_m: float | None = None) -> Verdict:
        """Did this lap leave the road inside `from_m`–`to_m`, or in the run-in past its end?"""
        spans = self.excursions.get(int(lap))
        if spans is None:
            return _UNKNOWN                    # a lap this folder cannot read: no surface evidence
        reach = float(to_m) + (RUN_IN_M if run_in_m is None else float(run_in_m))
        for start, end in spans:
            if start < reach and end > float(from_m):
                if start < float(to_m):
                    return Verdict(ok=False, why=f"it left the road at {start:.0f} m")
                return Verdict(ok=False,
                               why=(f"it left the road at {start:.0f} m, "
                                    f"{start - float(to_m):.0f} m into the next sector"))
        return Verdict(ok=True)

    # -- rule (b)'s two ends ----------------------------------------------------------------------
    def state(self, lap: int, distance: float) -> State | None:
        """Where and how fast this lap was at `distance`, or None when it did not get there.

        Linear between the lap's own rows; a distance before the lap's first row or past its last one
        is that row (the grid clamps the same way), so a lap that stops two metres short of the line
        still has a state at the line.

        A distance the sector grid asks — a 200 m multiple, the folder's length, the lap's own bounds —
        is answered from `marks`, where `laps.facts` stored exactly what this method would have
        answered (or, between two marks a row apart, by interpolating them: the same two rows). Any
        other distance is answered from `axis`, which is read from the lap file the first time it is
        needed — so the ideal lap, which only ever asks at bounds, never parses a lap file.
        """
        import numpy as np

        at = float(distance)
        marks = self.marks.get(int(lap))
        if marks:
            stored = _from_marks(marks, at)
            if stored is not None:
                return stored
        axis = self.axis.get(int(lap))
        if axis is None and int(lap) in self.paths:
            axis = self._read_axis(int(lap))
        if not axis:
            return None
        distances, xs, zs, speeds = axis
        if distances.size == 0:
            return None
        index = int(np.searchsorted(distances, at))
        if index <= 0:
            before = after = 0
            weight = 0.0
        elif index >= distances.size:
            before = after = int(distances.size) - 1
            weight = 0.0
        else:
            before, after = index - 1, index
            span = float(distances[after] - distances[before])
            weight = 0.0 if span <= 0 else (at - float(distances[before])) / span

        def blend(values: "np.ndarray") -> float | None:
            if values.size == 0:
                return None
            return float(values[before] * (1.0 - weight) + values[after] * weight)

        return State(distance_m=at, x_m=blend(xs), z_m=blend(zs), speed_kmh=blend(speeds))

    def _read_axis(self, lap: int) -> tuple[Any, ...] | None:
        """One lap's join basis, read from its file the first time a state between the marks is asked.

        Kept in `axis` (the field is a plain dict, so a frozen `Evidence` can fill it), and the same
        four `float64` arrays `_axis_of` makes for the row-by-row measurement — so a page that asks
        about an arbitrary distance gets the number it always got.
        """
        try:
            columns = series._lap_columns(self.paths[int(lap)], CHANNELS)
        except Exception:                  # one unreadable lap is no evidence, not an error (§13 D1)
            columns = {}
        axis = _axis_of(columns) if columns.get("lap_dist_m") else ()
        self.axis[int(lap)] = axis
        return axis


def _from_marks(marks: tuple[tuple[float, float | None, float | None, float | None], ...],
                at: float) -> State | None:
    """The stored state at `at`: the mark itself where one is there, else between two near ones.

    Returns None when `at` is not on (or beside) the lattice, which sends the caller to the lap's own
    rows. "Beside" is `MARK_NEAR_M`: the marks inside a lap's first and last 25 m are its own rows, so
    interpolating them is interpolating the recording itself.
    """
    import bisect

    lows = [mark[0] for mark in marks]
    index = bisect.bisect_left(lows, at)
    if index < len(marks) and marks[index][0] == at:
        hit = marks[index]
        return State(distance_m=at, x_m=hit[1], z_m=hit[2], speed_kmh=hit[3])
    if index <= 0 or index >= len(marks):
        return None
    below, above = marks[index - 1], marks[index]
    span = above[0] - below[0]
    if span <= 0 or span > MARK_NEAR_M:
        return None
    weight = (at - below[0]) / span

    def blend(column: int) -> float | None:
        a, b = below[column], above[column]
        if a is None or b is None:
            return None
        return float(a) * (1.0 - weight) + float(b) * weight

    return State(distance_m=at, x_m=blend(1), z_m=blend(2), speed_kmh=blend(3))


def join(previous: State | None, entry: State | None) -> Verdict:
    """Can the sector that ends at `previous` be driven into the one that starts at `entry`?

    `previous` is the outgoing sector's last state and `entry` the incoming sector's first, both at
    the same distance — the shared boundary of two neighbouring micro-sectors. The rule is the two
    bounds above: further apart than `JOIN_POS_M`, or further apart in speed than `JOIN_SPEED_KMH`,
    and the two sectors are not one lap anybody drove. Anything either side does not say is not
    evidence, so a missing position or a missing speed only removes that half of the test.
    """
    if previous is None or entry is None:
        return _UNKNOWN
    gap_m: float | None = None
    if previous.placed and entry.placed:
        gap_m = math.hypot(previous.x_m - entry.x_m, previous.z_m - entry.z_m)
    speed: float | None = None
    if previous.speed_kmh is not None and entry.speed_kmh is not None:
        speed = abs(previous.speed_kmh - entry.speed_kmh)
    if gap_m is not None and gap_m > JOIN_POS_M:
        return Verdict(ok=False, gap_m=gap_m, speed_kmh=speed,
                       why=f"the join to the sector before it is {gap_m:.0f} m wide")
    if speed is not None and speed > JOIN_SPEED_KMH:
        return Verdict(ok=False, gap_m=gap_m, speed_kmh=speed,
                       why=f"the join to the sector before it changes speed by {speed:.0f} km/h")
    if gap_m is None and speed is None:
        return _UNKNOWN
    return Verdict(ok=True, gap_m=gap_m, speed_kmh=speed)


# ------------------------------------------------------------------------------------------------
# Reading the folders, once per identity
# ------------------------------------------------------------------------------------------------


def _lap_of(number: int, columns: dict[str, list[float | None]]) -> Lap:
    """One lap's `mistakes.Lap` from the nine columns this rule reads — the same objects offtrack sees.

    `analysis.offtrack` reads `lap.d`, `lap.t`, four terrain channels and `speed_kmh`, and nothing
    else; `lap_from_rows` fills the rest of `CHANNELS` with NaN for a row that does not carry it, so a
    `Lap` built here is the `Lap` `load_lap` would build for every channel the detector looks at.
    """
    import numpy as np

    def column(name: str) -> "np.ndarray":
        values = columns.get(name) or []
        return np.array([math.nan if value is None else float(value) for value in values], float)

    channels = {name: column(name) for name in CHANNELS}
    present = {name for name, values in channels.items() if np.isfinite(values).any()}
    return Lap(number=int(number), t=channels["t_s"], d=channels["lap_dist_m"],
               ch=channels, present=present)


def _axis_of(columns: dict[str, list[float | None]]) -> tuple["Any", ...]:
    """The join's basis: distances, x, z and speed, ascending in `d` and with the holes dropped.

    Four `float64` arrays rather than lists of Python floats: a 25 km lap is 20 000 rows, and the
    same lap as four lists is 2.5 MB of boxed doubles against 0.6 MB here — twelve cached folders of
    that is the difference between a page and a memory leak.
    """
    import numpy as np

    raw = columns.get("lap_dist_m") or []
    width = len(raw)

    def column(name: str) -> "np.ndarray":
        values = columns.get(name) or []
        out = np.full(width, np.nan)
        taken = min(len(values), width)
        out[:taken] = [np.nan if value is None else float(value) for value in values[:taken]]
        return out

    distances = column("lap_dist_m")
    keep = np.isfinite(distances)          # a row with no distance is not a place the car was
    distances, xs, zs, speeds = distances[keep], column("x_m")[keep], column("z_m")[keep], \
        column("speed_kmh")[keep]
    if distances.size > 1 and not bool(np.all(np.diff(distances) >= 0)):
        # a recording is written in time order and a join is asked by distance: one sort, not a search
        order = np.argsort(distances, kind="stable")
        distances, xs, zs, speeds = distances[order], xs[order], zs[order], speeds[order]
    return (distances, xs, zs, speeds)


def _measure(folder: Path) -> Evidence | None:
    """One folder's laps once: where each one left the road, and where it was at any distance.

    From the **stored facts**, not from the lap files (`laps.facts`, built when the lap closed): the
    excursions are `analysis.offtrack`'s own spans as that lap's record kept them, and the states are
    that record's lattice — measured by `Evidence.state` itself at the distances the sector grid asks.
    So this is a read of a few kB a lap instead of nine columns of an 11.9 MB file plus a run of the
    surface detector: measured on the 13-lap 25 km Nordschleife drive, 3.1 s for the folder's laps as
    rows against 0.03 s as facts (the first, one-off build of the facts is the 0.3 s a lap that used to
    be paid here on every cold page).

    A lap whose record is missing — a folder recorded by an older build, or a lap file that has no
    readable rows at all — is measured from its own file by `_measure_lap`, which is the rule the whole
    function used before: a store that cannot be written is a slow page, never a wrong one.
    """
    from laps import facts as lap_facts

    try:
        entry = lap_facts.of_folder(folder)
    except Exception:                      # a facts store that cannot be read is not an answer
        entry = None
    files = lap_facts.laps_of(folder)
    excursions: dict[int, tuple[tuple[float, float], ...]] = {}
    marks: dict[int, tuple[tuple[float, float | None, float | None, float | None], ...]] = {}
    paths: dict[int, Path] = {}
    axis: dict[int, tuple[Any, ...]] = {}
    if entry is not None:
        for number, one in entry.laps.items():
            excursions[number] = one.excursions or ()
            marks[number] = tuple((mark[0], mark[2], mark[3], mark[4]) for mark in one.marks)
            if number in files:
                paths[number] = files[number]
    for number in sorted(files):
        if number in excursions:
            continue
        measured = _measure_lap(files[number], number)
        if measured is None:
            continue
        excursions[number], axis[number] = measured
        paths[number] = files[number]
    if not excursions:
        return None
    return Evidence(folder=folder, excursions=excursions, axis=axis, marks=marks, paths=paths)


def _measure_lap(path: Path, number: int) -> tuple[tuple[tuple[float, float], ...], tuple[Any, ...]] | None:
    """One lap's excursion spans and join basis from its own file — the fallback, once per lap.

    This is the narrow parse `series.Session.columns` did for every lap: exactly `CHANNELS`, through
    the project's own `_lap_columns`. It is used only where `laps.facts` has no record for the lap, so
    a build that cannot write its store still answers exactly as it did.
    """
    try:
        columns = series._lap_columns(path, CHANNELS)
    except Exception:                      # one unreadable lap never costs the answer (§13 D1)
        return None
    if not columns.get("lap_dist_m"):
        return None                       # a lap with no distance axis says nothing about either
    try:
        report = find_excursions(_lap_of(number, columns))
    except Exception:                      # a lap the detector cannot read is no evidence, not an error
        report = None
    spans = (() if report is None
             else tuple((float(item.start_m), float(item.end_m)) for item in report.excursions))
    return spans, _axis_of(columns)


def _key(folder: Path) -> tuple[Any, ...]:
    from core.session import _folder_key

    return (str(folder), _folder_key(folder))


def _bytes_of(evidence: Evidence | None) -> int:
    """What one folder's evidence costs to keep: its arrays, its stored marks, plus `LAP_BYTES` a lap."""
    if evidence is None:
        return 0                          # a folder that could not be read still caches (as `None`)
    total = 0
    for number, axis in evidence.axis.items():
        total += sum(int(getattr(array, "nbytes", 0)) for array in axis) + LAP_BYTES
        total += 40 * len(evidence.marks.get(number) or ())
    for number, marks in evidence.marks.items():
        if number not in evidence.axis:
            total += 40 * len(marks) + LAP_BYTES
    return total


def _trim() -> None:
    """Drop the least recently used evidence until the cache is inside `CACHE_BYTES`.

    A folder an open ask is reading is never dropped: an ask that is larger than the whole budget
    still gets its own working set, and pays for it at the end rather than in the middle (the fault
    J4 is about). Called with `_LOCK` held.
    """
    global _BYTES
    if _BYTES <= CACHE_BYTES:
        return
    kept: "OrderedDict[tuple[Any, ...], Evidence | None]" = OrderedDict()
    for key, item in _CACHE.items():
        if _BYTES > CACHE_BYTES and key not in _PINNED:
            _BYTES -= _SIZES.pop(key, 0)
            continue
        kept[key] = item
    _CACHE.clear()
    _CACHE.update(kept)


@contextlib.contextmanager
def hold() -> Iterator[None]:
    """Hold every folder this ask reads until it is finished (`theoretical_best`'s one ask).

    Inside the block, no folder that is read is evicted — not even to respect `CACHE_BYTES` — so a
    question whose working set is larger than the cache still measures each drive once instead of
    evicting the drive it just read. When the last block closes, the budget applies again and the
    folders this ask did not keep are re-read by a later ask; nothing about the answer depends on
    which of the two it got.
    """
    global _HOLD
    with _LOCK:
        _HOLD += 1
    try:
        yield
    finally:
        with _LOCK:
            _HOLD = max(0, _HOLD - 1)
            if _HOLD == 0:
                _PINNED.clear()
                _trim()


def evidence(folder: str | Path) -> Evidence | None:
    """One folder's evidence, measured once and kept on the folder's identity.

    `None` when the folder has no readable lap at all — the caller then refuses nothing, because a
    folder that says nothing about surfaces or positions is not evidence that a sector was driven.

    Kept until the cache is over `CACHE_BYTES` (never out from under an open `hold()`), so a second
    question about the same drives costs a dictionary lookup and not a read of 25 km of rows.
    """
    global _BYTES
    path = Path(folder)
    key = _key(path)
    with _LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            if _HOLD:
                _PINNED.add(key)
            return _CACHE[key]
    result = _measure(path)
    with _LOCK:
        # two threads may have measured the same folder at once: the second one replaces the first
        # rather than being counted twice
        _BYTES -= _SIZES.pop(key, 0)
        _CACHE[key] = result
        _CACHE.move_to_end(key)
        _SIZES[key] = _bytes_of(result)
        _BYTES += _SIZES[key]
        if _HOLD:
            _PINNED.add(key)
        _trim()
    return result


def forget() -> None:
    """Drop every folder's evidence (a delete, an import, or a test)."""
    global _BYTES
    with _LOCK:
        _CACHE.clear()
        _SIZES.clear()
        _BYTES = 0
        _PINNED.clear()
