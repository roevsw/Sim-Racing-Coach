"""What the gear channel's zeros are: a shift is a **step**, not a drop to neutral (G38).

AMS2 reports gear 0 for a moment at almost every shift, with the clutch in — measured on the driver's
19:55 Nordschleife drive, lap 4 has 118 such blips in 124 shifts and lap 6 has 122 in 130, from 54 ms
to 884 ms with a median of about 170 ms.  Graphs draws one point every few dozen metres, so a 0.17 s
blip is a 40–50 m drop to zero or nothing at all depending on where the decimation lands, and which
shifts "drop" changes with the zoom.  The driver asked whether a real neutral was there.

The copies of the drive on the development machine show the same thing at a lower share — of the 11:34
drive's lap 3, 91 of its 183 gear changes read gear 0, and of the 16:03 drive's lap 7, 115 of its 237 —
and the decimated channel the page draws still showed 88 drops on that lap 3 and 72 on that lap 7.

The rule, and it is one rule for the chart and for the findings:

* a gear-0 run **at most `SHIFT_CUT_S` long** is the shift cut itself, whatever the clutch did — it is
  too short to be a driver coasting in neutral;
* a longer run is still the cut when the clutch was **pressed at some point during it** (a row reading
  `CLUTCH_IN`) and it lasts at most `SHIFT_HELD_S`.  The pedal criterion is "pressed at some point"
  and not "down for the whole run" because the gearbox cut is not tied to the pedal in these cars:
  the 16:03 drive's 2→3 upshift at 437 m presses the clutch for 0.5 s, releases it for 0.6 s with the
  box still reading 0, then presses again and selects 3rd — calling that a neutral is the same false
  positive in another dress.  A run with **no** press at all, or one longer than `SHIFT_HELD_S`, is
  the driver having selected neutral;
* everything else is a **real neutral**: the driver selected neutral and stayed there.  A real neutral
  the car **stood still** through (`ROLLING_M`) is a standstill — in the pit box or after a crash —
  and is not marked as a neutral on the lap, because it is not a place the car drove through.

Where the numbers come from, measured over the seven real drives on the development machine (4 428 gear-0 runs
bounded by a gear change on either side, on the six drives that carry a gear channel; the probe
scripts and their output are in the G38 work directory beside this module's tests):

* durations with the clutch in on every row: p50 131–420 ms, p90 236–517 ms across the six drives.
  `SHIFT_CUT_S = 0.30 s` covers the median of every drive with room to spare and is just under the
  400 ms the driver's own specification calls a real neutral;
* the longest clutch-held cut that still ends in a clean step either side is 1 033 ms (the 11:34
  drive, a 5→4 at 809 m); the rig's own largest blip is 884 ms.  `SHIFT_HELD_S = 1.0 s` clears the
  one and sits under the 1.3–1.4 s runs that are coasts in neutral: the 11:34 drive's 3→4 at
  16 116 m lasts 1 377 ms, holds the clutch in for its first second, and releases it for the last
  half-second with the gearbox still at 0 before 4th engages 66 m later;
* that makes 1.0–1.4 s a judgement call, and the rule errs towards *telling* the driver: a run that
  long is drawn as the neutral it reads and named with its duration, on the tab's own gear chart, so
  the answer to "was there a real neutral" is on the page instead of swallowed as a shift.  What the
  rule never does is leave an unexplained zero: every zero the chart draws is either a standstill or
  a neutral with its own sentence;
* the crash drive's Kallenhard neutral — the G2 finding "in neutral through the braking zone" — is a
  run of 24 s from 10 437 m, so it stays a neutral by a factor of twenty, and the sentence says what
  it always said.

Nothing here invents a gear: a run that is part of the shift is filled with the **last gear engaged**
before it (`analysis.series._upshifts` reads the channel the same way), so the drawn step is
old → new and never passes through zero.  A real neutral keeps its zeros.

Three callers, one rule:

* `core.serve_tabs.graphs_body` runs `clean_series` over the Graphs payload it has just measured — the
  drawn gear channel becomes the step, and every real neutral becomes a mark with its sentence;
* `analysis.crash._modal_gear` reads the mode of `clean`, so a braking zone peppered with shift cuts
  is not called "in neutral";
* `analysis.timeloss._apex_gear` reads `gear_at` for the Report's "in neutral at the apex".
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

__all__ = [
    "NEUTRAL_GEAR",
    "SHIFT_CUT_S",
    "SHIFT_HELD_S",
    "CLUTCH_IN",
    "ROLLING_M",
    "TOLERANCE_M",
    "SHIFT",
    "NEUTRAL",
    "STANDSTILL",
    "GearZero",
    "runs",
    "runs_of",
    "run_at",
    "gear_at",
    "clean",
    "cleaned_runs",
    "neutral_label",
    "neutrals_of",
    "clean_series",
]

#: Gear the game writes when no gear is engaged.
NEUTRAL_GEAR = 0
#: A gear-0 run this long is the shift cut, whatever the clutch pedal was doing (seconds).
SHIFT_CUT_S = 0.30
#: …and up to this long it is still the cut when the clutch was pressed during it (seconds).
SHIFT_HELD_S = 1.00
#: A clutch reading at or above this is "the clutch is in" — the pedal on the floor (0–1, CONTRACT §2).
CLUTCH_IN = 0.85
#: A gear-0 run the car covered less than this through is a standstill, not a neutral (metres).
ROLLING_M = 5.0
#: How far outside a run's own rows a plotted sample may sit and still belong to it (metres): the
#: page's distances are rounded to a decimetre, a run's are the recorded rows'.
TOLERANCE_M = 1.0

SHIFT = "shift"
NEUTRAL = "neutral"
STANDSTILL = "standstill"


@dataclass(slots=True)
class GearZero:
    """One maximal run of the gear channel at or below neutral, and what it turned out to be.

    `start`/`end` are row indices into the arrays the run was measured on, `from_m`/`to_m` the
    distances of those two rows (a lap cut at a restart can put `to_m` *before* `from_m`), `before`
    the last gear engaged before the run and `after` the first one after it.
    """

    start: int
    end: int
    from_m: float
    to_m: float
    duration_s: float
    moved_m: float
    before: int | None
    after: int | None
    clutch_in: bool | None
    kind: str

    @property
    def at_m(self) -> float:
        """Where the run is on the lap: the distance it started at, never the one it ended at."""
        return self.from_m

    @property
    def filled(self) -> int | None:
        """The gear the channel should read through this run when it is part of a shift."""
        return self.before if self.before is not None else self.after


def _int(value: Any) -> int | None:
    """A gear reading as an int, or `None` for an empty / NaN / non-numeric cell."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:                      # NaN
        return None
    return int(round(number))


def _engaged(gear: Sequence[Any], index: int, step: int) -> int | None:
    """The first gear above neutral walking from `index` by `step`, or `None`."""
    while 0 <= index < len(gear):
        value = _int(gear[index])
        if value is not None and value > NEUTRAL_GEAR:
            return value
        index += step
    return None


def runs(t: Sequence[float | None], d: Sequence[float | None],
         gear: Sequence[Any], clutch: Sequence[float | None] | None = None) -> list[GearZero]:
    """Every maximal run of `gear <= NEUTRAL_GEAR`, classified by the one rule (G38).

    `t`, `d` and `clutch` must be the same length as `gear` and aligned with it — the recorded rows,
    not a decimated grid.  A row whose gear is empty is not part of any run (an empty cell is not a
    zero, §13 D1), and a lap with no clutch column (`clutch=None`) keeps only the rule's first branch:
    a run at most `SHIFT_CUT_S` long is the cut, anything longer is the neutral it reads.
    """
    out: list[GearZero] = []
    count = len(gear)
    index = 0
    while index < count:
        current = _int(gear[index])
        if current is None or current > NEUTRAL_GEAR:
            index += 1
            continue
        start = index
        index += 1
        while index < count:
            following = _int(gear[index])
            if following is None or following > NEUTRAL_GEAR:
                break
            index += 1
        out.append(_run(t, d, gear, clutch, start, index - 1))
    return out


def _run(t: Sequence[float | None], d: Sequence[float | None], gear: Sequence[Any],
         clutch: Sequence[float | None] | None, start: int, end: int) -> GearZero:
    from_m = float(d[start]) if start < len(d) and d[start] is not None else 0.0
    to_m = float(d[end]) if end < len(d) and d[end] is not None else from_m
    clock = [float(value) for value in t[start:end + 1] if value is not None]
    duration = (clock[-1] - clock[0]) if len(clock) > 1 else 0.0
    seen: bool | None = None
    if clutch is not None:
        values = [float(value) for value in clutch[start:end + 1] if value is not None]
        if values:
            seen = max(values) >= CLUTCH_IN
    if duration <= SHIFT_CUT_S or (seen and duration <= SHIFT_HELD_S):
        kind = SHIFT
    elif abs(to_m - from_m) < ROLLING_M:
        kind = STANDSTILL
    else:
        kind = NEUTRAL
    return GearZero(start=start, end=end, from_m=from_m, to_m=to_m, duration_s=duration,
                    moved_m=abs(to_m - from_m), before=_engaged(gear, start - 1, -1),
                    after=_engaged(gear, end + 1, 1), clutch_in=seen, kind=kind)


def run_at(t: Sequence[float | None], d: Sequence[float | None], gear: Sequence[Any],
           index: int, clutch: Sequence[float | None] | None = None) -> GearZero | None:
    """The run of `gear <= NEUTRAL_GEAR` that holds row `index`, or `None` for an engaged gear.

    For a caller that has one row and not the whole lap — `analysis.timeloss` asks what gear a lap was
    in at its apex — the run is found by walking outwards, so it costs the run and nothing else.
    """
    if index < 0 or index >= len(gear):
        return None
    value = _int(gear[index])
    if value is None or value > NEUTRAL_GEAR:
        return None
    start = index
    while start > 0:
        before = _int(gear[start - 1])
        if before is None or before > NEUTRAL_GEAR:
            break
        start -= 1
    end = index
    while end + 1 < len(gear):
        after = _int(gear[end + 1])
        if after is None or after > NEUTRAL_GEAR:
            break
        end += 1
    return _run(t, d, gear, clutch, start, end)


def gear_at(t: Sequence[float | None], d: Sequence[float | None], gear: Sequence[Any],
            at_m: float, clutch: Sequence[float | None] | None = None) -> int | None:
    """The gear the car was **in** at one distance, with the shift cut read through (G38)."""
    index = min(max(bisect.bisect_left(list(d), at_m), 0), len(d) - 1)
    if index > 0 and abs((d[index - 1] or 0.0) - at_m) <= abs((d[index] or 0.0) - at_m):
        index -= 1
    value = _int(gear[index])
    if value is None or value > NEUTRAL_GEAR:
        return value
    run = run_at(t, d, gear, index, clutch)
    if run is not None and run.kind == SHIFT and run.filled is not None:
        return run.filled
    return value


def cleaned_runs(t: Sequence[float | None], d: Sequence[float | None], gear: Sequence[Any],
                 clutch: Sequence[float | None] | None = None
                 ) -> tuple[list[int | None], list[GearZero]]:
    """`(the channel with every shift cut filled, every run the rule found)` — both callers' answers.

    The gear through a shift cut is the last gear engaged before it, so the step is old → new.
    """
    found = runs(t, d, gear, clutch)
    values: list[int | None] = [_int(value) for value in gear]
    for run in found:
        if run.kind != SHIFT or run.filled is None:
            continue
        for index in range(run.start, run.end + 1):
            values[index] = run.filled
    return values, found


def clean(t: Sequence[float | None], d: Sequence[float | None], gear: Sequence[Any],
          clutch: Sequence[float | None] | None = None) -> list[int | None]:
    """The gear channel with every shift cut filled: a clean step, never a drop to zero (G38)."""
    return cleaned_runs(t, d, gear, clutch)[0]


class LiveNeutral:
    """The neutral rule applied to a **live** stream, one frame at a time.

    `runs` and `clean` need a whole lap; a running overlay does not have one. The rule is the same and
    is applied to the run as it happens:

    * a gear-0 run that has lasted at most `SHIFT_CUT_S` is the shift cut, whatever the clutch did;
    * a longer run is still the cut when the clutch was pressed at some point in it and it has lasted
      at most `SHIFT_HELD_S`;
    * anything else is a real neutral — the driver selected neutral and stayed there.

    `gear_clean` is what the driver is actually in (a shift cut reads the gear it is leaving), and
    `neutral` is the finding an overlay may act on. **The recognition lag is the rule itself**: a run
    with the pedal out is a neutral once it passes `SHIFT_CUT_S` (0.30 s); a run with the clutch
    pressed is still the cut up to `SHIFT_HELD_S` (1.00 s). At 250 km/h that is about 21 m and 69 m.
    """

    def __init__(self, *, cut_s: float = SHIFT_CUT_S, held_s: float = SHIFT_HELD_S,
                 clutch_in: float = CLUTCH_IN) -> None:
        self.cut_s = float(cut_s)
        self.held_s = float(held_s)
        self.clutch_in = float(clutch_in)
        self.raw_gear: int | None = None
        self.gear_clean: int | None = None
        self.neutral = False
        self.neutral_s = 0.0
        self._run_start: float | None = None
        self._run_clutch = False
        self._last_gear: int | None = None
        self.at_m: float | None = None

    def take(self, now: float, distance_m: float | None, gear: object, clutch: object) -> None:
        if gear is None:
            return
        try:
            value = int(gear)
        except (TypeError, ValueError):
            return
        self.raw_gear = value
        if value != 0:
            self.gear_clean = value
            self._last_gear = value
            self.neutral = False
            self.neutral_s = 0.0
            self._run_start = None
            self._run_clutch = False
            self.at_m = None if distance_m is None else float(distance_m)
            return
        if self._run_start is None:
            self._run_start = float(now)
            self.at_m = None if distance_m is None else float(distance_m)
            self._run_clutch = False
        if clutch is not None:
            try:
                if float(clutch) >= self.clutch_in:
                    self._run_clutch = True
            except (TypeError, ValueError):
                pass
        age = max(0.0, float(now) - self._run_start)
        self.neutral_s = age
        cut = age <= self.cut_s or (self._run_clutch and age <= self.held_s)
        self.gear_clean = self._last_gear if cut else 0
        self.neutral = not cut

    def snapshot(self) -> dict[str, Any]:
        return {"raw_gear": self.raw_gear, "gear": self.gear_clean,
                "neutral": bool(self.neutral),
                "neutral_s": round(self.neutral_s, 3) if self.neutral else 0.0,
                "neutral_at_m": None if self.at_m is None else round(self.at_m, 1)}


def neutral_label(run: GearZero) -> str:
    """What the hover box says about a real neutral: `neutral 0.85 s at 879 m`."""
    return f"neutral {run.duration_s:.2f} s at {run.at_m:.0f} m"


def neutrals_of(found: Sequence[GearZero]) -> list[dict[str, Any]]:
    """The JSON a page needs to mark each real neutral wherever the window is."""
    return [{"at_m": round(run.at_m, 1), "from_m": round(run.from_m, 1), "to_m": round(run.to_m, 1),
             "duration_s": round(run.duration_s, 3), "label": neutral_label(run)}
            for run in found if run.kind == NEUTRAL]


# ------------------------------------------------------------------------------------------------
# The chart payload: the rule applied between the measurement and the page
# ------------------------------------------------------------------------------------------------


def runs_of(folder: str | Path, number: int) -> list[GearZero]:
    """The rule applied to one lap of one session folder, from `timeloss`'s own parse of that lap.

    `analysis.charts._load` is the reader the Graphs tab already used for that lap, and
    `timeloss.load_chart_laps` caches it on the file's identity — so asking about the clutch costs no
    second read of the CSV, and the rows are the trace's own, aligned with `gear` by construction.
    """
    from analysis import charts

    try:
        traces, _reference, _furthest = charts._load(folder, [int(number)])
    except (OSError, ValueError, KeyError):
        return []
    trace = next((item for item in traces if item.number == int(number)), None)
    if trace is None or not trace.has("gear"):
        return []
    return runs(trace.t, trace.s, trace.channels["gear"], trace.channels.get("clutch"))


def clean_series(series: dict, folder: str | Path) -> dict:
    """The Graphs payload with the gear cuts filled and each lap's real neutrals named (G38).

    A **copy** is returned, and the lap entries with it: `analysis.charts.distance_series()` is pinned
    byte for byte against the v0.3.4 payload by `tests/test_g5c_charts.py`, so the cleaning happens
    between that function and the page and never inside it.  Every sample that is not a zero stays
    exactly as it was measured — only a sample reading gear ≤ 0 that sits inside a run the rule calls
    the shift cut is replaced, by the last gear engaged.  An entry that names its own `folder` (the
    all-time best drawn on Graphs, `core.pb_overlay`) is read from that folder.
    """
    laps = []
    cache: dict[tuple[str, int], list[GearZero]] = {}
    for entry in series.get("laps") or []:
        lap = dict(entry)
        channels = dict(entry.get("channels") or {})
        where = Path(str(entry.get("folder") or folder))
        number = int(entry.get("number") or 0)
        key = (str(where), number)
        if key not in cache:
            cache[key] = runs_of(where, number)
        found = cache[key]
        values = channels.get("gear")
        if isinstance(values, list):
            channels["gear"] = _fill(values, list(entry.get("distance_m") or []), found)
        lap["channels"] = channels
        lap["neutrals"] = neutrals_of(found)
        laps.append(lap)
    out = dict(series)
    out["laps"] = laps
    return out


def _fill(values: list, distances: list, found: Sequence[GearZero]) -> list:
    """Fill the drawn samples that sit inside a shift cut, and leave every other sample alone."""
    cuts = sorted((min(run.from_m, run.to_m), max(run.from_m, run.to_m), run.filled)
                  for run in found if run.kind == SHIFT and run.filled is not None)
    if not cuts:
        return list(values)
    starts = [low for low, _high, _gear in cuts]
    out = list(values)
    for index, value in enumerate(values):
        if value is None or index >= len(distances):
            continue
        try:
            if float(value) > NEUTRAL_GEAR:
                continue
            distance = float(distances[index])
        except (TypeError, ValueError):
            continue
        at = bisect.bisect_right(starts, distance + TOLERANCE_M) - 1
        for candidate in (at, at - 1, at + 1):
            if not (0 <= candidate < len(cuts)):
                continue
            low, high, gear = cuts[candidate]
            if low - TOLERANCE_M <= distance <= high + TOLERANCE_M:
                out[index] = gear
                break
    return out
