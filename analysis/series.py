"""The data behind the comparison graphs — series, not a page (CONTRACT §7, §10).

The driver asked for fifteen comparison graphs. `core/serve.py` owns the page; this module owns the
*numbers*, so the two can be agreed separately: every function here takes a session folder and
returns plain JSON — `str` / `int` / `float` / `None` inside lists and dicts, nothing that
`json.dumps` cannot write and nothing that needs numpy or pandas.

The fifteen series, in the order `build_all()` returns them:

| id | graph | read from |
| --- | --- | --- |
| `delta` | delta-time vs distance, chosen lap against the reference | the lap clock, `timeloss.delta_curve` |
| `speed` | speed vs distance, every readable lap | `speed_kmh` |
| `pedals` | brake and throttle vs distance, braking points marked | `brake`, `throttle` |
| `gear_rpm` | gear and rpm vs distance | `gear`, `rpm`, `max_rpm` |
| `steering` | steering vs distance | `steering` |
| `line_gain` | the driven line coloured by time gained/lost per step | `x_m`, `z_m` + the delta curve |
| `waterfall` | time lost per corner, starting at the reference's time and ending at the lap's | `timeloss.compare` |
| `corner` | one corner across all laps: braking point, minimum and exit speed as dots | `timeloss.compare` per lap |
| `lap_times` | lap times over the session, invalid laps with their reason | `session.json` + `laps.read` |
| `sector_grid` | sector × lap colour grid | measured sector times (one per 200 m, §7) |
| `progress` | best lap per session for one track+car | the sibling session folders |
| `g_g` | g-g diagram | `lat_g`, `long_g` |
| `shift` | shift rpm per gear against the best shift point | `gear`, `rpm`, `throttle`, `long_g` |
| `tyres` | tyre temperatures per lap | `tyre_temp_*_c` |
| `lines` | the 2-D x/z lines of chosen laps with braking point / turn-in / apex / exit marked, and the line difference in metres | `x_m`, `z_m` + `timeloss.find_corners` |

Three rules shape every function here.

**A missing channel is named, never invented (§13 D1/D2).**  Each series checks the channels it needs
with `LapTrace.has()`.  A column whose cells are all empty — which is how §16 N7's UNSET sentinel
reaches the file, and how `tyre_temp_*_mid_c` arrives on both of the driver's rig drives — is
*missing*, not zero.  A series that cannot be drawn comes back `available=False` with a `reason`
naming the channel, and the page hides the panel (§13 D3).  A lap with no position data still gets
its delta, its pedals, and its corners (§13 D4): only `line_gain` and `lines` go away.

**Every series is decimated to a documented step.**  Distance-indexed series sit on a uniform grid of
`STEP_M = 10 m`, widened by doubling — so the grid stays on multiples of the base step — until the
series holds at most `MAX_POINTS = 3000` points.  The step actually used is reported in every series
as `meta["step_m"]` and `meta["decimation"]`, and the scatter series (`g_g`) keep one point in every
*k*-th recorded sample under the same budget.  A Nordschleife lap is 25 389 m, so it lands at
2 540 points per channel at the base step: about 30 kB of JSON per series, which a browser draws
without noticing.

**The numbers are the recorded ones.**  Lap rows come from the lap CSVs, the session from
`session.json`, the invalid-lap reason from `laps.read` (the reader the page already uses), and the
corner table from `timeloss`, so a corner in the waterfall is the same corner the analysis page
shows.  Nothing here re-detects gravity, re-invents a speed or smooths a number it then reports as
measured; where a value is derived (a sector time, a shift point, a lateral offset) the key says so
and `meta` carries the method in a sentence.
"""

from __future__ import annotations

import datetime
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from analysis import timeloss
from core import driver as core_driver
from core import memory
from core.session import lap_length_m, one_walk, read_json, stored_only, summary
from laps import classify

__all__ = [
    "STEP_M",
    "MAX_POINTS",
    "SECTOR_M",
    "SERIES_IDS",
    "GG_BINS",
    "SHIFT_RPM_BIN",
    "FULL_THROTTLE",
    "Series",
    "Session",
    "load",
    "clear_cache",
    "grid",
    "build_all",
    "build",
    "delta_series",
    "speed_series",
    "pedal_series",
    "gear_rpm_series",
    "steering_series",
    "line_gain_series",
    "waterfall_series",
    "corner_series",
    "lap_time_series",
    "colour_grid_series",
    "progress_series",
    "gg_series",
    "shift_series",
    "tyre_series",
    "line_series",
    "main",
]

#: Distance step of every distance-indexed series, before the `MAX_POINTS` budget widens it.
STEP_M = 10.0
#: Most points one series may carry. 25 389 m of Nordschleife at the 10 m base step is 2 540 points,
#: so the driver's own track keeps the base step and this only widens it on a lap a fifth longer.
MAX_POINTS = 3000
#: CONTRACT §7: one micro-sector per 200 m. The colour grid is drawn on those, not on a new grid.
SECTOR_M = 200.0
#: Throttle at or above this is "full throttle" — the same reading `timeloss.THR_PICKUP` uses.
FULL_THROTTLE = 0.95
#: Width of the rpm bin a per-gear acceleration maximum is looked for in.
SHIFT_RPM_BIN = 250.0
#: Bins of the g-g envelope (max |long_g| per |lat_g| bin).
GG_BINS = 20
#: Written into every series so a client can tell the fifteen apart from a new one.
SERIES_IDS: tuple[str, ...] = (
    "delta", "speed", "pedals", "gear_rpm", "steering", "line_gain", "waterfall", "corner",
    "lap_times", "sector_grid", "progress", "g_g", "shift", "tyres", "lines",
)

#: The 42-column lap-file channels this module ever reads that a recording can lack entirely.
_TYRE_CORNERS = ("fl", "fr", "rl", "rr")


# ------------------------------------------------------------------------------------------------
# The one shape every series has
# ------------------------------------------------------------------------------------------------


def _r(value: Any, digits: int = 3) -> float | None:
    """A JSON number, or `None` — never NaN and never the token `inf` (§3)."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or math.isinf(number):
        return None
    return round(number, digits)


@dataclass(slots=True)
class Series:
    """One graph's data, and the sentence to print when it cannot be drawn.

    `x` is the shared abscissa (`{"label", "unit", "values"}`), `series` a list of named point lists
    of the same length, `marks` annotated single points (a braking point, a corner apex), `meta` the
    scalars the graph needs (lap numbers, step, totals) and `notes` the things the driver should be
    told in words.  `available=False` plus `reason` is the whole of a graph that cannot be drawn.
    """

    id: str
    title: str
    kind: str
    available: bool = True
    x: dict[str, Any] | None = None
    series: list[dict[str, Any]] = field(default_factory=list)
    marks: list[dict[str, Any]] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    reason: str | None = None

    def add(self, label: str, unit: str | None, values: Sequence[Any], **extra: Any) -> None:
        self.series.append({"label": label, "unit": unit, "values": list(values), **extra})

    @property
    def points(self) -> int:
        counts = [len(item["values"]) for item in self.series]
        if self.x is not None:
            counts.append(len(self.x["values"]))
        return max(counts, default=0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "kind": self.kind,
            "available": self.available,
            "reason": self.reason,
            "x": self.x,
            "series": self.series,
            "marks": self.marks,
            "meta": self.meta,
            "notes": self.notes,
            "points": self.points,
        }


def _unavailable(series_id: str, title: str, kind: str, reason: str, **meta: Any) -> Series:
    return Series(id=series_id, title=title, kind=kind, available=False, reason=reason,
                  meta=dict(meta), notes=[reason])


def _axis(label: str, unit: str | None, values: Sequence[Any]) -> dict[str, Any]:
    return {"label": label, "unit": unit, "values": list(values)}


# ------------------------------------------------------------------------------------------------
# Session loading
# ------------------------------------------------------------------------------------------------


@dataclass(slots=True)
class Session:
    """One session folder as the series need it: `session.json`, and every lap file it can read.

    A lap file that cannot be read is left out and named in `notes` — the page's rule (rig D1) is
    that one bad lap never costs the others.  Nothing here writes.
    """

    folder: Path
    meta: dict[str, Any]
    traces: dict[int, timeloss.LapTrace]
    notes: list[str] = field(default_factory=list)
    #: where each readable lap came from, so a channel `timeloss.LapTrace` does not carry (a tyre
    #: temperature, the rev ceiling) can still be read from the file it is in
    paths: dict[int, Path] = field(default_factory=dict)

    def columns(self, number: int, names: Sequence[str]) -> dict[str, list[float | None]]:
        """Raw columns of one lap file, for channels outside `timeloss.CHANNELS`.

        `timeloss.LapTrace` carries the eleven channels a corner analysis needs, and tyre
        temperatures are not among them. Rather than re-read 42 columns per lap, this picks exactly
        the named columns out of the file, once, and caches them on the file's identity.
        """
        path = self.paths.get(int(number))
        if path is None:
            return {name: [] for name in names}
        return _lap_columns(path, names)

    # -- identity ---------------------------------------------------------------------------------
    @property
    def game(self) -> str | None:
        return self.meta.get("game")

    @property
    def track(self) -> str | None:
        return self.meta.get("track")

    @property
    def layout(self) -> str | None:
        return self.meta.get("layout")

    @property
    def car(self) -> str | None:
        return self.meta.get("car")

    @property
    def recorded_laps(self) -> list[dict]:
        return list(self.meta.get("laps") or [])

    def recorded(self, number: int) -> dict:
        for entry in self.recorded_laps:
            if int(entry.get("number") or 0) == number:
                return entry
        return {}

    @property
    def length_m(self) -> float:
        """The lap length this session measured: `session.json`'s, else the longest lap driven.

        Both real rig drives carry `track_length_m: 0.0` — the AMS2 reader leaves it unset — so the
        observed length is the only one a recording has (§6: "the only length a recording carries is
        the one its own crossings measured").
        """
        declared = _r(lap_length_m(self.meta), 3)
        if declared:
            return float(declared)
        return _r(max((trace.span_m for trace in self.traces.values()), default=0.0), 3) or 0.0

    # -- laps -------------------------------------------------------------------------------------
    def ordered(self) -> list[timeloss.LapTrace]:
        return [self.traces[number] for number in sorted(self.traces)]

    def complete(self) -> list[timeloss.LapTrace]:
        """Laps that cover (nearly) the whole lap — the ones a comparison may use."""
        return timeloss.complete_laps(self.ordered())

    def reference(self) -> timeloss.LapTrace | None:
        try:
            return timeloss.best_lap(self.ordered())
        except (timeloss.EmptyLap, IndexError):
            return None

    def pick(self, lap: int | None, reference: int | None) -> tuple[timeloss.LapTrace, timeloss.LapTrace]:
        """(reference, default lap). The lap defaults to the fastest *timed, complete* lap that is
        not the reference, so a default comparison is neither zero nor a lap that stopped early.

        Measured reason for the "complete, timed" filter: the 11:34 drive's lap 4 is 836 m of
        25 389 m — `session.json` calls it `timed` and `valid` — and it is the fastest "lap" in the
        folder at 25.3 s, so a plain fastest-of-the-rest default compared 836 m of driving with a
        whole lap and every default graph came out meaningless. An explicit `lap` is always honoured,
        including the reference itself.
        """
        ref = self.traces.get(reference) if reference is not None else self.reference()
        if ref is None:
            raise KeyError(f"lap {reference} is not readable in {self.folder.name}")
        if lap is None:
            complete = [trace for trace in self.complete() if trace.number != ref.number]
            timed = [trace for trace in complete if trace.lap_type != "out"] or complete
            candidates = timed or [trace for trace in self.ordered() if trace.number != ref.number]
            other = min(candidates, key=lambda trace: trace.driven_s) if candidates else ref
        else:
            if lap not in self.traces:
                raise KeyError(f"lap {lap} is not readable in {self.folder.name}")
            other = self.traces[lap]
        return ref, other

    # -- what a lap may claim ----------------------------------------------------------------
    def stated(self, trace: timeloss.LapTrace) -> classify.StatedLap:
        """This lap as the folder may state it: type, validity, coverage, and whether it compares.

        The same function History and the Report's lap table read (`laps.classify.stated_lap`), so a
        graph cannot draw a comparison the lap table refuses to print. A lap file with no entry left
        in `session.json` (a deleted lap) falls back to what the trace itself carries.
        """
        entry: dict[str, Any] = dict(self.recorded(trace.number))
        entry.setdefault("number", trace.number)
        entry.setdefault("type", trace.lap_type or "timed")
        entry.setdefault("valid", bool(trace.valid))
        if not isinstance(entry.get("time_s"), (int, float)):
            entry["time_s"] = trace.lap_time_s
        return classify.stated_lap(entry, track_length_m=self.length_m, span_m=trace.span_m)

    def not_comparable(self, trace: timeloss.LapTrace) -> str | None:
        """Why this lap may not be compared with the reference, or `None` when it may.

        Measured (rig 2026-11-30 §4, G9): Monza SimHub lap 23 is an invalid partial lap and the page
        gave it `−28.679 s` against the best — a graph of that comparison would draw the same lie in
        the delta curve, the drivable-line colouring and the waterfall. A missing value is empty,
        never zero (§13 D1), so the series says why instead.
        """
        stated = self.stated(trace)
        if not stated.comparable:
            return stated.why_not or f"lap {trace.number} is not a whole timed lap"
        reference = self.reference()
        if reference is not None and reference.number != trace.number:
            best = reference.lap_time_s
            lap = trace.lap_time_s
            if best and best > 0 and lap < classify.SESSION_BEST_SLACK * best:
                return (f"the recorded time {lap:.3f} s against the best lap's {best:.3f} s: a whole "
                        f"lap of one session cannot be that much faster, so this one is a fragment "
                        f"however the folder types it")
        return None


#: One `Session` is every lap of a drive: **200 MB** on the 17-lap Nordschleife drive (measured,
#: 2026-12-04), so four of them — the old count — is 800 MB of a 256 MB budget. The bound is the
#: process budget now (`core.memory`), and it is the same rule as every other cache here.
_CACHE = memory.ByteCache("series.session", model=16)


def _cache_key(folder: Path) -> tuple[Any, ...]:
    """The folder's identity: a finished folder never changes, a session being written does."""
    out: list[Any] = [str(folder)]
    for name in ("session.json", "laps"):
        try:
            stat = (folder / name).stat()
            out += [stat.st_mtime_ns, stat.st_size]
        except OSError:
            out.append(None)
    return tuple(out)


def load(folder: str | Path) -> Session:
    """Read one session folder once. Cached on the folder's own identity, like `laps.read`."""
    folder = Path(folder)
    key = _cache_key(folder)
    if key in _CACHE:
        return _CACHE[key]
    meta: dict[str, Any] = {}
    meta_path = folder / "session.json"
    if meta_path.exists():
        try:
            meta = read_json(meta_path) or {}
        except (OSError, ValueError) as exc:
            meta = {"_error": f"{type(exc).__name__}: {exc}"}
    traces: dict[int, timeloss.LapTrace] = {}
    paths: dict[int, Path] = {}
    notes: list[str] = []
    length = _r(lap_length_m(meta), 3) or 0.0
    lap_dir = folder / "laps"
    from laps import columns as _columns

    for path in _columns.lap_files(folder) if lap_dir.is_dir() else []:
        digits = "".join(char for char in path.stem if char.isdigit())
        number = int(digits) if digits else 0
        try:
            trace = timeloss.LapTrace.from_csv(path, number=number, track_length_m=length)
        except (timeloss.EmptyLap, OSError, ValueError) as exc:
            notes.append(f"{path.name} could not be read ({type(exc).__name__}: {exc})")
            continue
        summary = next((entry for entry in (meta.get("laps") or [])
                        if int(entry.get("number") or 0) == number), {})
        traces[number] = trace.with_summary(summary)
        paths[number] = path
    session = Session(folder=folder, meta=meta, traces=traces, notes=notes, paths=paths)
    _CACHE[key] = session
    return session


def clear_cache() -> None:
    _CACHE.clear()


# ------------------------------------------------------------------------------------------------
# Sampling helpers
# ------------------------------------------------------------------------------------------------


def grid(start_m: float, end_m: float, step_m: float = STEP_M,
         max_points: int = MAX_POINTS) -> tuple[list[float], float, str]:
    """A uniform distance grid that ends exactly on `end_m`, widened until it fits `max_points`.

    Returns `(values, step_used, decimation_note)`.  The step doubles until the budget is met, so
    the last point is the lap's own end distance rather than the nearest multiple of the base step —
    a delta curve that stops 7 m short of the line would not close on the lap time.
    """
    if not end_m > start_m:
        raise ValueError(f"empty domain: {start_m}..{end_m}")
    step = float(step_m) if step_m and step_m > 0 else STEP_M
    span = end_m - start_m
    while span / step + 2 > max_points:
        step *= 2.0
    count = int(math.floor(span / step + 1e-9))
    values = [start_m + index * step for index in range(count + 1)]
    if end_m - values[-1] > 1e-9:
        values.append(end_m)
    note = f"every {step:g} m of lap_dist_m ({len(values):,} points)"
    return values, step, note


def _sample(trace: timeloss.LapTrace, channel: str, values: Sequence[float],
            digits: int = 3) -> list[float | None]:
    """One channel on a distance grid — `None` outside the rows this lap actually covers.

    `LapTrace.at` clamps outside the lap (it returns the first or last cell), which is right for a
    corner window and wrong for a graph: a lap that started in the pit box would otherwise be drawn
    holding one speed across the pit lane. The clamp is therefore cut off here.
    """
    if not trace.has(channel):
        return [None] * len(values)
    low, high = trace.s0, trace.s1
    out: list[float | None] = []
    for x in values:
        out.append(_r(trace.at(channel, x), digits) if low - 1e-9 <= x <= high + 1e-9 else None)
    return out


def _domain(traces: Sequence[timeloss.LapTrace]) -> tuple[float, float]:
    starts = [trace.s0 for trace in traces if trace.s]
    ends = [trace.s1 for trace in traces if trace.s]
    if not starts or not ends:
        raise timeloss.EmptyLap("no lap covers any distance")
    return min(starts), max(ends)


def _missing(trace: timeloss.LapTrace, *channels: str) -> list[str]:
    return [name for name in channels if not trace.has(name)]


#: The named columns of one lap, by lap: 15 columns of 20 545 rows is 2.4 MB a lap, and the old
#: count of 8 was a different amount of memory on every track. Bounded in bytes with every other
#: cache here (`core.memory`).
_COLUMN_CACHE = memory.ByteCache("series.columns")


def _lap_columns(path: Path, names: Sequence[str]) -> dict[str, list[float | None]]:
    """Exactly the named columns of one lap CSV, as floats with `None` for an empty cell.

    `timeloss.LapTrace` keeps the channels a corner analysis needs; tyre temperatures, `max_rpm` and
    the rest of Appendix A are not among them, and re-parsing all 42 columns to reach one would cost
    a second per session. This parses the header once, then only the wanted cells of each row — the
    same `core.csvio.parse_value` the rest of the project uses, so an empty cell stays `None`.
    """
    import csv

    from core.csvio import parse_value
    from laps import columns as lap_columns

    path = Path(path)
    try:
        stat = path.stat()
    except OSError:
        return {name: [] for name in names}
    key = (str(path), stat.st_mtime_ns, stat.st_size, tuple(names))
    if key in _COLUMN_CACHE:
        return _COLUMN_CACHE[key]
    if lap_columns.is_lap_file(path):
        # a lap of a drive this build recorded is a **record**, not text (G55): the store answers the
        # same cells from nine inflated columns instead of a twelve-megabyte parse
        try:
            store = lap_columns.load(path, names)
        except (lap_columns.StoreError, OSError, EOFError):
            store = None
        if store is not None:
            found = {name: store.values(name) for name in names}
            if len(_COLUMN_CACHE) > 8:
                _COLUMN_CACHE.clear()
            _COLUMN_CACHE[key] = found
            return found
    wanted = {name: None for name in names}
    out: dict[str, list[float | None]] = {name: [] for name in names}
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            header = next(reader, [])
            for name in names:
                wanted[name] = header.index(name) if name in header else None
            for record in reader:
                if not record:
                    continue
                for name in names:
                    index = wanted[name]
                    out[name].append(parse_value(name, record[index])
                                     if index is not None and index < len(record) else None)
    except OSError:
        return {name: [] for name in names}
    _COLUMN_CACHE[key] = out
    return out


def _need(series_id: str, title: str, kind: str, trace: timeloss.LapTrace,
          channels: Sequence[str], **meta: Any) -> Series:
    """The unavailable series when a channel is missing, else None."""
    gone = _missing(trace, *channels)
    if not gone:
        return None
    reason = (f"lap {trace.number} has no {' / '.join(gone)} channel: the recording does not "
              f"provide it, so this graph is not drawn rather than filled with zeros")
    return _unavailable(series_id, title, kind, reason, lap=trace.number, missing=gone, **meta)


def _max_rpm(session: Session, trace: timeloss.LapTrace) -> list[float]:
    """The rev ceiling the recording itself carries. `max_rpm` is not a `timeloss` channel, so it is
    read from the lap file; an empty column is a game that does not provide it (§16 N7)."""
    values = session.columns(trace.number, ("max_rpm",)).get("max_rpm", [])
    return [value for value in values if value is not None]


def _upshifts(trace: timeloss.LapTrace) -> list[tuple[int, int, int]]:
    """(index before the shift, index after, gear left) for every upshift, measured.

    **AMS2 reports gear 0 during the shift cut.** On the 11:34 drive the gear channel reads
    `3,3,3,0,0,0,2` — never `3,2` — so a detector that looks for `gear[i] == gear[i-1] + 1` on
    consecutive rows finds *two* upshifts in a whole Nordschleife lap instead of the driver's ~30.
    Measured on lap 3: 30 runs of `3 -> 0`, 26 of `0 -> 4`, 16 of `2 -> 0`, 29 of `0 -> 3`, and
    exactly one `3 -> 2`. The gear a row belongs to is therefore the last non-zero gear seen, and an
    upshift is that gear followed — after any run of 0 — by exactly the next one. A downshift
    (a lower non-zero gear) is not an upshift and is skipped.
    """
    gear = trace.channels.get("gear") or []
    out: list[tuple[int, int, int]] = []
    previous: int | None = None
    previous_index = -1
    for index, value in enumerate(gear):
        if value is None:
            continue
        current = int(round(value))
        if current <= 0:                        # neutral: the shift cut, or a standstill in the box
            continue
        if previous is not None and current == previous + 1:
            out.append((previous_index, index, previous))
        previous, previous_index = current, index
    return out


def _brake_applications(trace: timeloss.LapTrace) -> list[float]:
    """Distances where the brake goes on, from the recorded rows: one per distinct application."""
    if not trace.has("brake"):
        return []
    values = trace.channels["brake"]
    on = timeloss.BRK_ON
    out: list[float] = []
    for index in range(1, len(values)):
        value, previous = values[index], values[index - 1]
        if value is None or previous is None:
            continue
        if value >= on > previous:
            out.append(_r(trace.s[index], 1) or 0.0)
    return out


def _namer(meta: Mapping[str, Any]):
    """The corner table for this track, or None when `analysis.names` cannot name it."""
    try:
        from analysis.names import namer
        return namer(meta.get("game"), meta.get("track"), meta.get("layout"))
    except Exception:                                    # a build without the table, or an odd name
        return None


def _corner_label(namer: Any, window: Any) -> tuple[str, str | None, int, dict | None]:
    """One corner window's label: the name, its section, its number, and *where the name is*.

    The name is resolved from the table by the window's apex, and the fourth value is
    `analysis.names.Namer.place` for the same apex — the table's own apex and span.  Keeping the two
    together is the point: the rig's waterfall printed the window *entry* (10,204 m) beside the name
    `Kallenhard 1`, whose apex the table puts at 10,501.9 m (G2b(6)).
    """
    number = int(getattr(window, "number", 0) or 0)
    if namer is not None:
        try:
            apex = float(window.apex_m)
            name, section, _ = namer.resolve(apex)
            return (name or f"T{number}"), section, number, namer.place(apex)
        except Exception:
            pass
    return f"T{number}", None, number, None


def _place_marks(place: dict | None, measured_apex: float | None) -> dict[str, Any]:
    """The distance a corner name stands for, beside the apex this lap measured (G2b(6)).

    `at_m` is the number to print next to a name: the corner table's apex when the table has the
    corner, the driven apex when the table only names the surrounding section (a named stretch has
    a span but no apex of its own).  `name_from_m`/`name_to_m` are the table's span.
    """
    named = None if place is None else place.get("apex_m")
    return {
        "at_m": _r(measured_apex if named is None else named, 1),
        "name_apex_m": _r(named, 1),
        "name_source": None if place is None else place.get("source"),
        "name_from_m": None if place is None else _r(place["from_m"], 1),
        "name_to_m": None if place is None else _r(place["to_m"], 1),
    }


# ------------------------------------------------------------------------------------------------
# 1 — delta-time vs distance
# ------------------------------------------------------------------------------------------------


def delta_series(folder: str | Path, lap: int | None = None, reference: int | None = None,
                 *, step_m: float = STEP_M) -> Series:
    """Delta-time of one lap against the reference, on a distance grid.

    Sign as CONTRACT §7: **positive means the lap is slower** than the reference at that distance.
    The curve comes from `timeloss.delta_curve`, which removes the measured pauses first, so a
    standstill in the pit lane does not read as time lost on the circuit.
    """
    session = load(folder)
    ref, other = session.pick(lap, reference)
    not_comparable = session.not_comparable(other)
    if not_comparable:
        return _unavailable("delta", "Delta vs distance", "line", not_comparable,
                            lap=other.number, reference=ref.number)
    start, end = max(ref.s0, other.s0), min(ref.s1, other.s1)
    try:
        values, step, note = grid(start, end, step_m)
        curve = timeloss.delta_curve(ref, other, step_m=step)
    except (timeloss.EmptyLap, ValueError) as exc:
        return _unavailable("delta", "Delta vs distance", "line", str(exc),
                            lap=other.number, reference=ref.number)
    series = Series(
        id="delta", title="Delta vs distance", kind="line",
        x=_axis("distance", "m", [_r(x, 1) for x in curve.distance_m]),
        meta={
            "lap": other.number,
            "reference": ref.number,
            "step_m": step,
            "decimation": note,
            "total_delta_s": _r(curve.total_s, 4),
            "lap_time_s": _r(other.driven_s, 4),
            "reference_time_s": _r(ref.driven_s, 4),
            "rows": other.rows,
            "method": "t_lap(s) - t_ref(s), pauses removed, distance-aligned on lap_dist_m",
        },
    )
    series.add(f"lap {other.number}", "s", [_r(value, 4) for value in curve.delta_s])
    if curve.line_offset_m:
        series.add(f"line offset vs lap {ref.number}", "m",
                   [_r(value, 3) for value in curve.line_offset_m])
        series.notes.append("the second series is the lateral line offset (+ = to the reference's "
                            "left), same-distance comparison")
    else:
        series.notes.append("no x_m/z_m on both laps, so the line offset is not drawn")
    return series


# ------------------------------------------------------------------------------------------------
# 2 — speed vs distance, all laps
# ------------------------------------------------------------------------------------------------


def speed_series(folder: str | Path, laps: Sequence[int] | None = None, *,
                 step_m: float = STEP_M) -> Series:
    """Every readable lap's speed on one distance axis.

    A lap that covers less than the whole lap (`lap 4` of the 11:34 drive is 836 m of 25 389) is
    drawn over its own rows only: the graph stops where the recording stops, and no value is carried
    sideways across the gap.
    """
    session = load(folder)
    chosen = _choose(session, laps)
    if not chosen:
        return _unavailable("speed", "Speed vs distance", "multi_line",
                            "no readable lap file in this session")
    start, end = _domain(chosen)
    values, step, note = grid(start, end, step_m)
    series = Series(
        id="speed", title="Speed vs distance", kind="multi_line",
        x=_axis("distance", "m", [_r(x, 1) for x in values]),
        meta={"step_m": step, "decimation": note, "laps": [trace.number for trace in chosen],
              "track_length_m": _r(session.length_m, 1)},
    )
    for trace in chosen:
        if not trace.has("speed_kmh"):
            series.notes.append(f"lap {trace.number} has no speed_kmh channel")
            continue
        speeds = _sample(trace, "speed_kmh", values, 2)
        series.add(f"lap {trace.number}", "km/h", speeds,
                   valid=trace.valid, lap_type=trace.lap_type)
    if not series.series:
        series.available = False
        series.reason = "no lap has a speed_kmh channel"
        series.notes = [series.reason]
    return series


def _choose(session: Session, laps: Sequence[int] | None) -> list[timeloss.LapTrace]:
    if laps is None:
        return session.ordered()
    out = []
    for number in laps:
        trace = session.traces.get(int(number))
        if trace is None:
            continue
        out.append(trace)
    return out


# ------------------------------------------------------------------------------------------------
# 3 — brake and throttle vs distance, braking points marked
# ------------------------------------------------------------------------------------------------


def pedal_series(folder: str | Path, lap: int | None = None, reference: int | None = None, *,
                 step_m: float = STEP_M) -> Series:
    """Brake and throttle of the chosen lap — and of the reference, when they differ.

    `marks` are the lap's measured brake applications: the distance at which `brake` first crosses
    `timeloss.BRK_ON` on a rising edge, computed from the rows, not from the grid, so a braking point
    is not rounded to the nearest 10 m.
    """
    session = load(folder)
    ref, other = session.pick(lap, reference)
    gone = _missing(other, "brake", "throttle")
    if gone:
        return _need("pedals", "Brake and throttle vs distance", "line", other, gone)  # type: ignore[return-value]
    start, end = max(ref.s0, other.s0), min(ref.s1, other.s1)
    if not end > start:
        start, end = _domain([other])
    values, step, note = grid(start, end, step_m)
    series = Series(
        id="pedals", title="Brake and throttle vs distance", kind="line",
        x=_axis("distance", "m", [_r(x, 1) for x in values]),
        meta={"lap": other.number, "reference": ref.number, "step_m": step, "decimation": note,
              "brake_on": timeloss.BRK_ON,
              "method": "recorded pedal channels, 0..1 after the game's own pedal mapping"},
    )
    series.add(f"lap {other.number} throttle", "0-1", _sample(other, "throttle", values, 3))
    series.add(f"lap {other.number} brake", "0-1", _sample(other, "brake", values, 3))
    if ref.number != other.number and not _missing(ref, "brake", "throttle"):
        series.add(f"lap {ref.number} throttle (ref)", "0-1", _sample(ref, "throttle", values, 3),
                   reference=True)
        series.add(f"lap {ref.number} brake (ref)", "0-1", _sample(ref, "brake", values, 3),
                   reference=True)
    for trace in ([ref, other] if ref.number != other.number else [other]):
        for distance in _brake_applications(trace):
            if start <= distance <= end:
                series.marks.append({"type": "brake_point", "lap": trace.number,
                                     "distance_m": distance,
                                     "label": f"lap {trace.number} brakes"})
    series.meta["brake_points"] = len(series.marks)
    return series


# ------------------------------------------------------------------------------------------------
# 4 — gear and rpm vs distance
# ------------------------------------------------------------------------------------------------


def gear_rpm_series(folder: str | Path, lap: int | None = None, reference: int | None = None, *,
                    step_m: float = STEP_M) -> Series:
    """Gear and rpm against distance, plus the rev ceiling the recording itself carries."""
    session = load(folder)
    _, other = session.pick(lap, reference)
    gone = _missing(other, "gear", "rpm")
    if gone:
        return _need("gear_rpm", "Gear and rpm vs distance", "line", other, gone)  # type: ignore[return-value]
    values, step, note = grid(other.s0, other.s1, step_m)
    gears = _sample(other, "gear", values, 0)
    series = Series(
        id="gear_rpm", title="Gear and rpm vs distance", kind="line",
        x=_axis("distance", "m", [_r(x, 1) for x in values]),
        meta={"lap": other.number, "step_m": step, "decimation": note},
    )
    series.add("gear", None, [None if value is None else int(round(value)) for value in gears])
    series.add("rpm", "rpm", _sample(other, "rpm", values, 0))
    ceilings = _max_rpm(session, other)
    if ceilings:
        series.meta["max_rpm"] = _r(max(ceilings), 0)
        if max(ceilings) - min(ceilings) > 1.0:
            series.notes.append("max_rpm is not constant over the lap; the maximum is reported")
    else:
        series.notes.append("the recording has no max_rpm channel, so no ceiling is drawn")
    observed = [value for value in other.channels["gear"] if value is not None]
    if observed:
        series.meta["gears_used"] = sorted({int(round(value)) for value in observed})
    return series


# ------------------------------------------------------------------------------------------------
# 5 — steering vs distance
# ------------------------------------------------------------------------------------------------


def steering_series(folder: str | Path, lap: int | None = None, reference: int | None = None, *,
                    step_m: float = STEP_M) -> Series:
    """Steering against distance. The column is −1..1 after the adapter applied the sign (§2, R3)."""
    session = load(folder)
    _, other = session.pick(lap, reference)
    gone = _missing(other, "steering")
    if gone:
        return _need("steering", "Steering vs distance", "line", other, gone)  # type: ignore[return-value]
    values, step, note = grid(other.s0, other.s1, step_m)
    samples = _sample(other, "steering", values, 4)
    series = Series(
        id="steering", title="Steering vs distance", kind="line",
        x=_axis("distance", "m", [_r(x, 1) for x in values]),
        meta={"lap": other.number, "step_m": step, "decimation": note},
    )
    series.add(f"lap {other.number}", None, samples)
    present = [value for value in samples if value is not None]
    if present:
        series.meta["min"] = min(present)
        series.meta["max"] = max(present)
    return series


# ------------------------------------------------------------------------------------------------
# 6 — the driven line coloured by time gained/lost
# ------------------------------------------------------------------------------------------------


def line_gain_series(folder: str | Path, lap: int | None = None, reference: int | None = None, *,
                     step_m: float = STEP_M) -> Series:
    """The driven line in x/z, with the time gained or lost on each step of the grid.

    `delta_s` is the running delta (against the reference, positive = slower); `gain_s` is the change
    of that delta over one grid step — the quantity to colour a line segment by, because it says
    *where* the time went rather than how much had gone by.  Both come from the same delta curve as
    graph 1, so the two graphs cannot disagree.
    """
    session = load(folder)
    ref, other = session.pick(lap, reference)
    not_comparable = session.not_comparable(other)
    if not_comparable:
        return _unavailable("line_gain", "Driven line coloured by time gained/lost", "line",
                            not_comparable, lap=other.number, reference=ref.number)
    gone = _missing(other, "x_m", "z_m")
    if gone:
        return _need("line_gain", "Driven line coloured by time gained/lost", "line", other, gone)  # type: ignore[return-value]
    start, end = max(ref.s0, other.s0), min(ref.s1, other.s1)
    try:
        values, step, note = grid(start, end, step_m)
        curve = timeloss.delta_curve(ref, other, step_m=step)
    except (timeloss.EmptyLap, ValueError) as exc:
        return _unavailable("line_gain", "Driven line coloured by time gained/lost", "line", str(exc),
                            lap=other.number, reference=ref.number)
    xs = _sample(other, "x_m", values, 2)
    zs = _sample(other, "z_m", values, 2)
    delta = [_r(value, 4) for value in curve.delta_s]
    gain: list[float | None] = [0.0]
    for index in range(1, len(delta)):
        previous, current = delta[index - 1], delta[index]
        gain.append(None if previous is None or current is None else _r(current - previous, 4))
    series = Series(
        id="line_gain", title="Driven line coloured by time gained/lost", kind="line",
        x=_axis("distance", "m", [_r(x, 1) for x in values]),
        meta={"lap": other.number, "reference": ref.number, "step_m": step, "decimation": note,
              "x_channel": "x_m", "z_channel": "z_m",
              "colour": "gain_s per step, positive = time lost, negative = time gained",
              "quintiles_s": _quintiles([value for value in gain if value is not None])},
    )
    series.add("x", "m", xs)
    series.add("z", "m", zs)
    series.add("delta_s", "s", delta)
    series.add("gain_s", "s", gain)
    return series


def _quintiles(values: Sequence[float]) -> list[float]:
    """Cut points of a colour scale: five equal-count bands, as numbers the client can use."""
    if not values:
        return []
    ordered = sorted(values)
    return [_r(ordered[min(len(ordered) - 1, int(len(ordered) * fraction))], 4)
            for fraction in (0.2, 0.4, 0.6, 0.8)]


# ------------------------------------------------------------------------------------------------
# 7 — time lost per corner, as a waterfall from the reference's time to the lap's
# ------------------------------------------------------------------------------------------------


def waterfall_series(folder: str | Path, lap: int | None = None, reference: int | None = None,
                     *, step_m: float = STEP_M) -> Series:
    """The lap's time, built out of the reference's time corner by corner.

    Every bar starts where the previous one ended, so the first bar starts at the reference's time
    over the compared distance and the last one ends at the lap's own time.  The bars are the
    partition `timeloss` uses — the stretch before the first corner, each corner *with the run after
    it* (`CornerLoss.tiled_time_lost_s`, because the exit decides the speed carried onto the
    straight), then the stretch after the last corner — so the bars add up to the lap delta by
    construction.  All three parts are measured on the same curve, so `residual_s` is float noise;
    when a bar cannot be valued the remainder is emitted as one `unattributed` bar rather than
    silently dropped, and the graph still ends on the lap's time.
    """
    session = load(folder)
    ref, other = session.pick(lap, reference)
    not_comparable = session.not_comparable(other)
    if not_comparable:
        return _unavailable("waterfall", "Time lost per corner (waterfall)", "waterfall",
                            not_comparable, lap=other.number, reference=ref.number)
    try:
        comparison = timeloss.compare(ref, other, step_m=step_m)
    except (timeloss.EmptyLap, ValueError) as exc:
        return _unavailable("waterfall", "Time lost per corner (waterfall)", "waterfall", str(exc),
                            lap=other.number, reference=ref.number)
    curve = comparison.delta
    reference_time = curve.ref_time_s[-1] - curve.ref_time_s[0]
    lap_time = curve.lap_time_s[-1] - curve.lap_time_s[0]
    namer = _namer(session.meta)
    bars: list[dict[str, Any]] = []
    running = reference_time

    def bar(label: str, value: float, kind: str, **extra: Any) -> None:
        nonlocal running
        start = running
        running = running + value
        bars.append({"label": label, "type": kind, "start_s": _r(start, 4), "delta_s": _r(value, 4),
                     "end_s": _r(running, 4), **extra})

    if abs(comparison.head_s) > 1e-9:
        bar(f"before T1 ({curve.distance_m[0]:.0f}–{comparison.head_m[1]:.0f} m)",
            comparison.head_s, "head", from_m=_r(comparison.head_m[0], 1),
            to_m=_r(comparison.head_m[1], 1))
    for corner in comparison.corners:
        name, section, number, place = _corner_label(namer, corner.window)
        bar(name, corner.tiled_time_lost_s, "corner",
            corner=number, section=section, apex_m=_r(corner.apex_m, 1),
            **_place_marks(place, corner.apex_m),
            corner_loss_s=_r(corner.time_lost_s, 4), carry_s=_r(corner.carry_lost_s, 4),
            from_m=_r(corner.window.start_m, 1), to_m=_r(corner.window.end_m, 1))
    if abs(comparison.tail_s) > 1e-9:
        bar(f"after the last corner ({comparison.tail_m[0]:.0f}–{curve.distance_m[-1]:.0f} m)",
            comparison.tail_s, "tail")
    residual = lap_time - running
    if abs(residual) > 0.02:
        bar("not attributed", residual, "unattributed")
        note = (f"{residual:+.3f} s of the lap delta is not attributed to a corner: the recording "
                f"does not cover the same distance on both laps at the ends")
    else:
        note = f"the bars close on the lap time (residual {residual * 1000:+.1f} ms)"
    series = Series(
        id="waterfall", title="Time lost per corner (waterfall)", kind="waterfall",
        meta={"lap": other.number, "reference": ref.number,
              "reference_time_s": _r(reference_time, 4), "lap_time_s": _r(lap_time, 4),
              "total_delta_s": _r(lap_time - reference_time, 4),
              "residual_s": _r(residual, 4), "corners": len(comparison.corners),
              "method": "delta(s) telescoped over the corner partition; the run after each corner "
                        "belongs to that corner"},
        notes=[note] + ([] if namer is not None else
                        ["no corner table for this track, so the corners are T<n>"]),
    )
    series.add("lap time after each bar", "s", [entry["end_s"] for entry in bars])
    series.marks = bars
    return series


# ------------------------------------------------------------------------------------------------
# 8 — one corner across all laps
# ------------------------------------------------------------------------------------------------


def corner_series(folder: str | Path, corner: int | None = None, *, reference: int | None = None,
                  step_m: float = STEP_M) -> Series:
    """One corner of the reference lap, measured on every lap: braking point, minimum, exit.

    The corner is identified by its number in the reference lap's own corner table, so the same
    corner is compared across laps even when a lap's own detector would number the track again
    (§6: numbering is stable).  `corner=None` picks the corner with the largest mean time loss —
    the one worth looking at.
    """
    session = load(folder)
    ref = session.traces.get(reference) if reference is not None else session.reference()
    if ref is None:
        return _unavailable("corner", "One corner across all laps", "scatter",
                            "no lap of this session can be read")
    try:
        windows = timeloss.find_corners(ref)
    except (timeloss.EmptyLap, ValueError) as exc:
        return _unavailable("corner", "One corner across all laps", "scatter", str(exc),
                            reference=ref.number)
    if not windows:
        return _unavailable("corner", "One corner across all laps", "scatter",
                            f"lap {ref.number} has no speed minimum to call a corner",
                            reference=ref.number)
    measured: list[tuple[timeloss.CornerLoss, timeloss.LapTrace]] = []
    notes: list[str] = []
    for trace in session.ordered():
        if trace.number == ref.number:
            corner_losses = _self_losses(ref, windows, step_m)
        else:
            try:
                comparison = timeloss.compare(ref, trace, corners=windows, step_m=step_m)
            except (timeloss.EmptyLap, ValueError) as exc:
                notes.append(f"lap {trace.number} could not be compared ({exc})")
                continue
            corner_losses = comparison.corners
        by_number = {entry.number: entry for entry in corner_losses}
        if corner is None:
            measured.extend((entry, trace) for entry in corner_losses)
        elif corner in by_number:
            measured.append((by_number[corner], trace))
        else:
            notes.append(f"lap {trace.number} does not cover corner T{corner}")
    if not measured:
        return _unavailable("corner", "One corner across all laps", "scatter",
                            f"corner T{corner} is not inside the distance every lap covers",
                            reference=ref.number)
    if corner is None:
        complete = {trace.number for trace in session.complete()
                    if trace.lap_type != "out" and trace.valid}
        totals: dict[int, list[float]] = {}
        for entry, trace in measured:
            if complete and trace.number not in complete:
                continue
            totals.setdefault(entry.number, []).append(entry.tiled_time_lost_s)
        if not totals:
            for entry, _trace in measured:
                totals.setdefault(entry.number, []).append(entry.tiled_time_lost_s)
        chosen = max(totals, key=lambda number: sum(totals[number]) / len(totals[number]))
    else:
        chosen = corner
    rows = [(entry, trace) for entry, trace in measured if entry.number == chosen]
    window = rows[0][0].window
    namer = _namer(session.meta)
    name, section, number, place = _corner_label(namer, window)
    series = Series(
        id="corner", title=f"Corner {name} across all laps", kind="scatter",
        x=_axis("lap", None, [trace.number for _, trace in rows]),
        meta={"corner": number, "name": name, "section": section, "reference": ref.number,
              "apex_m": _r(window.apex_m, 1), "from_m": _r(window.start_m, 1),
              "to_m": _r(window.end_m, 1), "step_m": step_m,
              **_place_marks(place, window.apex_m),
              "method": "each lap measured inside the reference lap's corner window"},
        notes=notes,
    )
    series.add("braking point", "m", [_r(entry.brake_point_m, 1) for entry, _ in rows])
    series.add("minimum speed", "km/h", [_r(entry.min_speed_kmh, 2) for entry, _ in rows])
    series.add("exit speed", "km/h", [_r(entry.exit_speed_kmh, 2) for entry, _ in rows])
    series.marks = [
        {"type": "corner", "distance_m": _r(entry.min_speed_at_m, 1), "lap": trace.number,
         "time_lost_s": _r(entry.tiled_time_lost_s, 4)}
        for entry, trace in rows
    ]
    losses = [entry.tiled_time_lost_s for entry, _ in rows]
    if losses:
        series.meta["mean_time_lost_s"] = _r(sum(losses) / len(losses), 4)
    return series


def _self_losses(trace: timeloss.LapTrace, windows: Sequence[Any],
                 step_m: float) -> list[timeloss.CornerLoss]:
    """The reference's own corner rows, measured against itself (a zero-loss baseline)."""
    comparison = timeloss.compare(trace, trace, corners=windows, step_m=step_m)
    return comparison.corners


# ------------------------------------------------------------------------------------------------
# 9 — lap times over the session, invalid laps with their reason
# ------------------------------------------------------------------------------------------------


def lap_time_series(folder: str | Path) -> Series:
    """Every lap of the session: its recorded time, its measured time, and why it is invalid.

    The reason comes from `laps.read`, the reader the session page uses, so the graph and the page
    never disagree about why a lap was thrown away.  When the reader is not in the build the graph
    still draws, carrying `session.json`'s own `valid`/`type` and saying so in `notes` (§13 D2).
    """
    folder = Path(folder)
    session = load(folder)
    reasons, labels, pit_start = _read_reasons(folder)
    recorded = session.recorded_laps
    if not recorded and not session.traces:
        return _unavailable("lap_times", "Lap times over the session", "bars",
                            "this folder has neither session.json laps nor lap files")
    numbers = sorted({int(entry.get("number") or 0) for entry in recorded}
                     | set(session.traces))
    series = Series(
        id="lap_times", title="Lap times over the session", kind="bars",
        x=_axis("lap", None, numbers),
        meta={"reference": (session.reference().number if session.reference() else None),
              "laps": len(numbers),
              "method": "time_s from session.json, measured_s from the rows (t_s[end]-t_s[start])"},
    )
    times, measured, valid, kinds, why, texts = [], [], [], [], [], []
    coverage: list[float | None] = []
    spans: list[float | None] = []
    for number in numbers:
        entry = session.recorded(number)
        trace = session.traces.get(number)
        time_s = _r(entry.get("time_s"), 4)
        if time_s is None and trace is not None:
            time_s = _r(trace.recorded_s, 4)
        times.append(time_s)
        measured.append(_r(trace.driven_s, 4) if trace is not None else None)
        is_valid = bool(entry.get("valid")) if "valid" in entry else bool(trace.valid if
                                                                          trace else False)
        valid.append(is_valid)
        # G8a: a lap the reader proves began in the pit lane is an out-lap whatever
        # `session.json` says — the Imola native lap 1 was written `timed` by the rule this
        # fix replaces, and the Report tab already says `out`. Only those laps: every other
        # type the file carries is left exactly as it is.
        reader_type = "out" if number in pit_start else entry.get("type")
        kinds.append(str(reader_type or (trace.lap_type if trace else "") or "unknown"))
        reason = entry.get("reason") or reasons.get(number)
        why.append(reason)
        texts.append(labels.get(number) or ("valid" if is_valid else "invalid"))
        coverage.append(None if not session.length_m or trace is None
                        else _r(trace.span_m / session.length_m, 3))
        spans.append(_r(trace.span_m, 1) if trace is not None else None)
    series.add("lap time", "s", times)
    series.add("coverage", "of the lap", coverage)
    series.add("driven time", "s", measured)
    series.marks = [{"type": "lap", "lap": number, "time_s": time, "valid": is_valid,
                     "lap_type": kind, "reason": reason, "text": text,
                     "span_m": span, "coverage": cover}
                    for number, time, is_valid, kind, reason, text, span, cover
                    in zip(numbers, times, valid, kinds, why, texts, spans, coverage)]
    invalid = [entry for entry in series.marks if not entry["valid"]]
    series.meta["invalid"] = len(invalid)
    partial = [entry["lap"] for entry in series.marks
               if entry["coverage"] is not None and entry["coverage"] < 0.5]
    if partial:
        series.meta["partial"] = partial
        series.notes.append(f"lap(s) {partial} cover less than half the track — the recording "
                            f"stopped early, and their time is not a lap time (the graph shows the "
                            f"coverage so the two cannot be confused)")
    if invalid and all(entry["reason"] is None for entry in invalid):
        series.notes.append("no lap in this folder carries a reason: the recording predates the "
                            "classifier and the stream does not show the flip")
    if session.notes:
        series.notes.extend(session.notes)
    return series


def _read_reasons(folder: Path) -> tuple[dict[int, str], dict[int, str], set[int]]:
    """`(reasons, labels, pit_start)` from `laps.read` — the third is G8a's lap set."""
    try:
        from laps.read import classify_folder
        verdicts = classify_folder(folder)
        pit_start = {number for number, verdict in
                     ((verdicts.recorded_number(v.number), v) for v in verdicts.verdicts)
                     if "pit_start" in (verdict.evidence or {})}
        return verdicts.reasons(), verdicts.labels(), pit_start
    except Exception:                              # an old build, or a folder mid-write
        return {}, {}, set()


# ------------------------------------------------------------------------------------------------
# 10 — sector / lap colour grid
# ------------------------------------------------------------------------------------------------


def colour_grid_series(folder: str | Path, *, reference: int | None = None,
                       sector_m: float = SECTOR_M) -> Series:
    """Sector × lap grid, coloured purple / green / yellow as CONTRACT §7 defines the micro-sectors.

    Sectors are the contract's own: `ceil(length / 200 m)` of them, each timed from the recording
    (`t_s` at the sector's end minus `t_s` at its start), because neither rig session carries the
    game's `sector_times_s` — `session.json` has the key and an empty list.  A sector is
    **purple** when it is the fastest any lap of the session drove it, **green** when it beats the
    reference and **yellow** when it does not.  A sector a lap does not cover is `null`, not zero.
    """
    session = load(folder)
    ref = session.traces.get(reference) if reference is not None else session.reference()
    if ref is None:
        return _unavailable("sector_grid", "Sector × lap colour grid", "grid",
                            "no lap of this session can be read")
    length = session.length_m
    if length <= 0:
        return _unavailable("sector_grid", "Sector × lap colour grid", "grid",
                            "the session has no known lap length")
    count = max(1, int(math.ceil(length / sector_m)))
    bounds = [min(length, index * sector_m) for index in range(count + 1)]
    laps = [trace for trace in session.ordered() if trace.span_m >= 0.95 * length]
    if not laps:
        return _unavailable("sector_grid", "Sector × lap colour grid", "grid",
                            "no lap covers the whole track, so no sector can be timed")
    times: dict[int, list[float | None]] = {}
    for trace in laps:
        row: list[float | None] = []
        for index in range(count):
            lo, hi = bounds[index], bounds[index + 1]
            # a lap ends a metre or two before the declared length (the 11:34 lap 3 stops at
            # 25 387.4 m of 25 389.4 m), and cutting that sector away used to leave the sector
            # times short of the lap time by the whole last sector. Clamp, and flag the cell.
            if hi < trace.s0 or lo > trace.s1:
                row.append(None)
                continue
            lo, hi = max(lo, trace.s0), min(hi, trace.s1)
            row.append(_r(trace.time_at(hi) - trace.time_at(lo), 4))
        times[trace.number] = row
    reference_row = times.get(ref.number) or [None] * count
    cells: list[dict[str, Any]] = []
    best: list[float | None] = []
    for index in range(count):
        present = [times[number][index] for number in times if times[number][index] is not None]
        best.append(min(present) if present else None)
    for number, row in times.items():
        for index, value in enumerate(row):
            if value is None:
                colour = None
            elif best[index] is not None and abs(value - best[index]) < 1e-9:
                colour = "purple"
            elif reference_row[index] is None:
                colour = "green" if (number == ref.number) else None
            elif value < reference_row[index]:
                colour = "green"
            else:
                colour = "yellow"
            cells.append({"lap": number, "sector": index + 1, "from_m": _r(bounds[index], 1),
                          "to_m": _r(bounds[index + 1], 1), "time_s": value, "colour": colour})
    series = Series(
        id="sector_grid", title="Sector × lap colour grid", kind="grid",
        meta={"reference": ref.number, "sector_m": sector_m, "sectors": count,
              "track_length_m": _r(length, 1), "laps": sorted(times),
              "colours": {"purple": "fastest in the session", "green": "faster than the reference",
                          "yellow": "slower than the reference"},
              "method": "sector times measured from t_s at the sector bounds"},
        notes=["the game reported no sector times for this session, so these are the contract's "
               "200 m micro-sectors measured from the recording"] if not _declared_sectors(session)
              else [],
    )
    series.add("sector times", "s", [cell["time_s"] for cell in cells])
    series.marks = cells
    reference_times = [value for value in reference_row if value is not None]
    series.meta["reference_sector_sum_s"] = _r(sum(reference_times), 4)
    return series


def _declared_sectors(session: Session) -> bool:
    for entry in session.recorded_laps:
        if entry.get("sector_times_s"):
            return True
    return False


# ------------------------------------------------------------------------------------------------
# 11 — progress across sessions for one track and car
# ------------------------------------------------------------------------------------------------


def progress_series(folder: str | Path, *, sessions_dir: str | Path | None = None,
                    track: str | None = None, car: str | None = None,
                    layout: str | None = None) -> Series:
    """Best lap per **drive** for one car, track and layout, oldest first — the driver's progress.

    Sessions are found next to the given folder (`sessions/` itself when `sessions_dir` is given) and
    matched on the three things laps are compared within (`laps.pb.identity`): a track's layouts are
    different lengths, and their laps do not belong in one column.

    Each drive's best lap is the one History shows (`core.session.summary`). `session.json`'s own list
    is not that answer: on the rig's 155 drives the two named another best for 13, and a 196.168 s piece
    of a 25 km lap was "the best lap" of the whole table. The answer is the stored one; a drive nothing
    is stored for yet is answered as History answers it, and `meta["updating"]` counts those.  A drive
    with no such lap contributes no point and is named in `notes`.

    One drive, one row: the driver recorded the same drive twice — natively and through SimHub, a
    minute apart — and the table counted it as two drives (rig G2b(7): "14:37 SimHub and 14:38
    native").  A pair like that is folded by `_one_row_per_drive`, which says in `notes` which two
    folders became one row; the recording's own `source` is on every mark either way.

    Each row also states the conditions of its best lap (`laps.pb.condition_key`: weather and
    temperature band, Appendix C) and that lap's number and count, so the chart beside the table
    (`core.progress_chart`) draws each set of conditions apart without measuring anything again.
    The table's own numbers — the best lap History states and the laps driven — are unchanged.

    **One driver's table**: only drives of `folder`'s own driver are rows — a friend's drive of
    the same car and track is not a point on the owner's progress, and the owner's drives are not
    points on the friend's. The driver key is `core.driver.key`, the one `laps.pb` keeps the
    all-time best within.

    """
    folder = Path(folder)
    # LOCAL FIX L36 (rig 2026-12-10): only this drive's track and car are needed here, and both
    # are in its `session.json`. `load(folder)` read every lap's trace to hand over two strings —
    # 2.7 s of the first Session tab of the 17-lap 16:03-2 drive, after every restart.
    own: dict[str, Any] = {}
    if not track or not car or not layout:
        own_path = folder / "session.json"
        if own_path.exists():
            try:
                own = read_json(own_path) or {}
            except (OSError, ValueError):
                own = {}
    track = track or own.get("track")
    car = car or own.get("car")
    layout = layout or own.get("layout")
    wanted_driver = core_driver.key(folder)
    base = Path(sessions_dir) if sessions_dir is not None else folder.parent
    points: list[dict[str, Any]] = []
    skipped: list[str] = []
    drives: list[tuple[Path, Mapping[str, Any]]] = []
    for path in sorted(base.iterdir()) if base.is_dir() else []:
        if not path.is_dir() or path.name.startswith("."):
            continue
        meta_path = path / "session.json"
        if not meta_path.exists():
            continue
        try:
            meta = read_json(meta_path) or {}
        except (OSError, ValueError):
            continue
        if ((meta.get("track"), meta.get("car"), meta.get("layout")) == (track, car, layout)
                and core_driver.key(path) == wanted_driver):
            drives.append((path, meta))
    with stored_only("the progress table"), one_walk():
        answers = [summary(path) for path, _meta in drives]
    updating = sum(1 for answer in answers if answer.get("updating"))
    from laps.pb import condition_key as conditions_key
    for (path, meta), answer in zip(drives, answers):
        best_s = _r(answer.get("best_lap_s"), 4)
        if best_s is None:
            skipped.append(path.name)
            continue
        rows_of = [row for row in answer.get("lap_details") or [] if row.get("type") != "link"]
        best = next((row for row in rows_of if _r(row.get("time_s"), 4) == best_s), {})
        # The best lap's own conditions, by the contract's comparison key (`laps.pb.condition_key`:
        # `label/temp_band`, Appendix C). Additive: the table's numbers and identity rules are
        # unchanged; the chart beside it (`core.progress_chart`) draws each condition apart.
        weather = best.get("conditions")
        weather = dict(weather) if isinstance(weather, Mapping) else {}
        points.append({
            "session": path.name,
            "date_utc": meta.get("date_utc"),
            "started": _started_at(meta),
            "source": meta.get("source"),
            "driver": wanted_driver,
            "best_s": best_s,
            "lap": int(best.get("number") or 0),
            "laps": len(rows_of),
            "conditions": weather,
            "condition_key": conditions_key(weather),
        })
    if not points:
        return _unavailable("progress", "Progress across sessions", "line",
                            f"no session for {track} / {layout} / {car} has a valid timed lap",
                            track=track, car=car, layout=layout, updating=updating)
    rows, fold_notes = _one_row_per_drive(points)
    series = Series(
        id="progress", title="Progress across sessions", kind="line",
        x=_axis("session", None, [row["session"] for row in rows]),
        meta={"track": track, "car": car, "layout": layout, "updating": updating,
              "sessions": len(rows), "recordings": len(points), "driver": wanted_driver,
              "sources": sorted({str(point.get("source") or "unknown") for point in points}),
              "one_row_per_drive": True, "sessions_dir": str(base)},
        notes=fold_notes + ([f"{len(skipped)} session(s) of this car, track and layout have no valid "
                             "timed lap: " + ", ".join(skipped)] if skipped else []),
    )
    series.add("best lap", "s", [row["best_s"] for row in rows])
    series.add("laps driven", None, [row["laps"] for row in rows])
    series.marks = [{"type": "session", "session": row["session"],
                     "date_utc": row["date_utc"], "time_s": row["best_s"],
                     "source": row.get("source"), "driver": row.get("driver"),
                     "sources": row["sources"],
                     "recordings": [member["session"] for member in row["recordings"]],
                     "merged": row["merged"], "lap": row["lap"], "laps": row["laps"],
                     "conditions": dict(row["conditions"]),
                     "condition_key": row["condition_key"]} for row in rows]
    return series


#: Two recordings of **one drive** by two sources start about a minute apart on the rig (14:37
#: SimHub, 14:38 native).  A pair closer than this, of the same track and car and from *different*
#: sources, is one drive and is one row of the progress table (G2b(7)).
SAME_DRIVE_S = 900.0
#: The source whose best lap a folded row reports: it carries x/z and the game's own verdict, so it
#: is the one that can say whether a lap was valid (rig C3: SimHub called all six laps valid).
_NATIVE_SOURCES = ("native_ams2", "native")


def _started_at(meta: Mapping[str, Any]) -> float | None:
    """`date_utc` as a POSIX timestamp, or None.

    Never guessed from a file's mtime: a folder copied or repaired on Windows carries the copy's
    time, and folding two drives into one row on that evidence would hide one of them.
    """
    text = str(meta.get("date_utc") or "").strip()
    if not text:
        return None
    try:
        return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _source_of(point: Mapping[str, Any]) -> str:
    return str(point.get("source") or "").strip().lower()


def _same_drive(row: dict[str, Any], point: dict[str, Any]) -> bool:
    """Is `point` the same drive as the last recording folded into `row`?

    Deliberately narrow, because a wrong fold hides a drive: both recordings must name their source,
    the sources must differ, no source may be folded in twice, and the two must have started within
    `SAME_DRIVE_S`.  Two sessions of the same source are **never** folded — a restarted app on the
    same afternoon is a second drive until something better than a timestamp says otherwise.
    """
    previous = row["recordings"][-1]
    if row.get("driver") != point.get("driver"):
        return False
    left, right = _source_of(previous), _source_of(point)
    if not left or not right or left == right:
        return False
    if any(_source_of(member) == right for member in row["recordings"]):
        return False
    first, second = previous.get("started"), point.get("started")
    if first is None or second is None:
        return False
    return abs(second - first) <= SAME_DRIVE_S


def _primary(members: list[dict[str, Any]]) -> dict[str, Any]:
    """The recording a folded row reports: native first (validity), then the most laps, then earliest."""
    def rank(point: dict[str, Any]) -> tuple[int, int, float]:
        native = 0 if _source_of(point) in _NATIVE_SOURCES else 1
        return (native, -int(point.get("laps") or 0),
                point["started"] if point.get("started") is not None else float("inf"))
    return min(members, key=rank)


def _one_row_per_drive(points: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Fold the two recordings of one drive into one row, and name both folders in `notes`.

    The row keeps its `recordings` (every folder behind it), the `sources` it was recorded from, and
    `others` — the best lap each recording that is *not* reported would have contributed, and how
    many laps it recorded.  Nothing is averaged and nothing disappears: a caller that wants both
    numbers has them.  Every number the row itself reports is the **primary's** — the recording it
    names — because two sources are two recorders, not one measurement taken twice.
    """
    ordered = sorted(points, key=lambda point: (point["date_utc"] or "", point["session"]))
    rows: list[dict[str, Any]] = []
    for point in ordered:
        if rows and _same_drive(rows[-1], point):
            rows[-1]["recordings"].append(point)
            continue
        rows.append({**point, "recordings": [point]})
    out: list[dict[str, Any]] = []
    notes: list[str] = []
    for row in rows:
        members = row["recordings"]
        primary = _primary(members)
        others = [{"session": other["session"], "source": other.get("source"),
                   "best_s": other["best_s"], "laps": other["laps"]}
                  for other in members if other is not primary]
        sources = sorted({_source_of(member) or "unknown" for member in members})
        out.append({**primary, "recordings": members, "others": others,
                    # The lap count is the **primary's**, like the time: one row names one folder, and
                    # a count from the other window under this folder's name is a number the driver
                    # cannot check by opening the folder it says. `max` over the windows was not that
                    # number. Measured (2026-12-06): the development machine's 16:03 native copy has
                    # **13** laps and the 16:04 SimHub copy of the same drive **14**, so a shared
                    # `sessions/` gave the row **14** under the native folder's name, and
                    # `test_series.progress` (which asks the row for the laps the drive it names
                    # recorded: `len(session.json["laps"])` = 13) failed on a pool the rig has. 14 is
                    # not "more true" either: a restart cuts one recorded lap in two (F3) and a
                    # window can be restarted into a second folder (G45's 19:01 case), so the two
                    # counts are two recorders' counts. The rig's own pool is unchanged by this
                    # (its native copy has 17 laps, and 17 was the max as well as its own count).
                    "laps": int(primary.get("laps") or 0),
                    "sources": sources, "merged": len(members) > 1})
        if others:
            described = " and ".join(
                f"{member['session']} ({_source_of(member) or 'unknown source'})"
                for member in members)
            folded = "".join(
                f"; {other['session']} {other['best_s']:.3f} s"
                for other in others if other.get("best_s") is not None)
            notes.append(f"{described} are one drive recorded by two sources: one row here, "
                         f"{primary['session']} ({_source_of(primary) or 'unknown source'}) "
                         f"at {primary['best_s']:.3f} s{folded}")
    return out, notes


# ------------------------------------------------------------------------------------------------
# 12 — the g-g diagram
# ------------------------------------------------------------------------------------------------


def gg_series(folder: str | Path, lap: int | None = None, reference: int | None = None, *,
              max_points: int = MAX_POINTS, bins: int = GG_BINS) -> Series:
    """Lateral against longitudinal acceleration, one dot per recorded sample, decimated.

    `lat_g` and `long_g` are already in g (§2, applied once in the adapter).  The envelope is the
    largest `long_g` seen in each of `bins` equal `lat_g` bins — a measured outline, not a fitted
    friction circle, and the note says so.
    """
    session = load(folder)
    _, other = session.pick(lap, reference)
    gone = _missing(other, "lat_g", "long_g")
    if gone:
        return _need("g_g", "g-g diagram", "scatter", other, gone)  # type: ignore[return-value]
    lat = other.channels["lat_g"]
    lon = other.channels["long_g"]
    pairs = [(index, lat[index], lon[index]) for index in range(min(len(lat), len(lon)))
             if lat[index] is not None and lon[index] is not None]
    if not pairs:
        return _unavailable("g_g", "g-g diagram", "scatter",
                            f"lap {other.number} has no row with both lat_g and long_g",
                            lap=other.number)
    stride = max(1, int(math.ceil(len(pairs) / max_points)))
    kept = pairs[::stride]
    xs = [_r(pair[1], 3) for pair in kept]
    ys = [_r(pair[2], 3) for pair in kept]
    edges = [min(x for x in xs) + index * (max(xs) - min(xs)) / bins for index in range(bins + 1)]
    envelope: list[list[float | None]] = [[_r(edge, 3), None] for edge in edges[:-1]]
    for bin_index in range(bins):
        lo, hi = edges[bin_index], edges[bin_index + 1]
        inside = [abs(point[2]) for point in kept
                  if lo <= point[1] <= hi and point[2] is not None]
        if inside:
            envelope[bin_index][1] = _r(max(inside), 3)
    series = Series(
        id="g_g", title="g-g diagram", kind="scatter",
        x=_axis("lateral g", "g", xs),
        meta={"lap": other.number, "samples": len(pairs), "kept": len(kept), "stride": stride,
              "decimation": f"one point in {stride} of {len(pairs):,} recorded samples "
                            f"({len(kept):,} points)",
              "envelope": envelope,
              "method": "recorded lat_g/long_g; the envelope is the largest |long_g| per lat_g bin"},
    )
    series.add("longitudinal g", "g", ys)
    return series


# ------------------------------------------------------------------------------------------------
# 13 — shift rpm per gear against the best shift point
# ------------------------------------------------------------------------------------------------


def shift_series(folder: str | Path, *, laps: Sequence[int] | None = None) -> Series:
    """The rpm the driver shifted at, per gear, next to the rpm that pulls hardest in that gear.

    `shift_rpm` is measured: for every upshift in the recording, the highest rpm in the three samples
    before the gear changes, and only when the car was at full throttle for at least three samples
    in the lower gear (CONTRACT §9: never from fewer than three full-throttle samples).  `best_rpm`
    is the centre of the 250 rpm bin in which that gear's **median full-throttle `long_g`** is
    highest — an acceleration-based estimate from the recording, not a torque curve, and `samples`
    says how many rows it rests on.  A gear with fewer than three such samples reports `best_rpm:
    null` rather than a guess, and no value ever exceeds the recorded `max_rpm`.
    """
    session = load(folder)
    chosen = _choose(session, laps) or session.ordered()
    gone = [name for trace in chosen for name in _missing(trace, "gear", "rpm", "throttle", "long_g")]
    if gone and len(gone) == 4 * len(chosen):
        return _unavailable("shift", "Shift rpm per gear", "scatter",
                            "the recording has no gear / rpm / throttle / long_g to measure a shift",
                            missing=sorted(set(gone)))
    shifts: list[dict[str, Any]] = []
    bins: dict[int, dict[float, list[float]]] = {}
    ceilings: list[float] = []
    for trace in chosen:
        ceilings.extend(_max_rpm(session, trace))
        if not (trace.has("gear") and trace.has("rpm") and trace.has("throttle")):
            continue
        gear, rpm, throttle = trace.channels["gear"], trace.channels["rpm"], trace.channels["throttle"]
        count = min(len(gear), len(rpm), len(throttle))
        if trace.has("long_g"):
            lon = trace.channels["long_g"]
            for index in range(min(count, len(lon))):
                if gear[index] is None or rpm[index] is None or lon[index] is None:
                    continue
                if gear[index] <= 0 or throttle[index] is None or throttle[index] < FULL_THROTTLE:
                    continue
                slot = bins.setdefault(int(round(gear[index])), {})
                slot.setdefault(math.floor(rpm[index] / SHIFT_RPM_BIN) * SHIFT_RPM_BIN, []).append(
                    lon[index])
        for before, _after, left in _upshifts(trace):
            window = [(index, rpm[index], throttle[index])
                      for index in range(max(0, before - 6), before + 1)
                      if rpm[index] is not None]
            if not window:
                continue
            peak_index, peak_rpm, peak_throttle = max(window, key=lambda item: item[1])
            # The shift cut on this recording takes the gear channel to 0 *and* decays the throttle
            # to 0 over ~20 rows before the new gear appears (measured, lap 3 row 903: throttle 1.000
            # at 12 129 rpm, 0.895 / 0.734 / 0.485 / 0.251 over the next four rows while the speed
            # falls 175.0 -> 174.0 km/h). The pedal that matters is the one at the rpm the driver
            # shifted from — the peak of the window — not the one next to the shift row.
            swings = [value for _index, _rpm, value in window if value is not None]
            shifts.append({"lap": trace.number, "gear": left, "rpm": _r(peak_rpm, 0),
                           "throttle": _r(peak_throttle, 3),
                           "full_throttle": bool(swings) and (peak_throttle or 0.0) >= FULL_THROTTLE,
                           "distance_m": _r(trace.s[peak_index], 1)
                           if peak_index < len(trace.s) else None})
    per_gear: dict[int, dict[str, Any]] = {}
    for entry in shifts:
        slot = per_gear.setdefault(int(entry["gear"]),
                                   {"gear": int(entry["gear"]), "shift_rpms": [], "count": 0})
        slot["shift_rpms"].append(entry["rpm"])
        slot["count"] += 1
    for gear, slot in per_gear.items():
        values = [value for value in slot["shift_rpms"] if value is not None]
        full = [entry["rpm"] for entry in shifts
                if entry["gear"] == gear and entry["full_throttle"] and entry["rpm"] is not None]
        slot["shift_rpm"] = _r(sorted(values)[len(values) // 2], 0) if values else None
        slot["shift_rpm_min"] = _r(min(values), 0) if values else None
        slot["shift_rpm_max"] = _r(max(values), 0) if values else None
        slot["full_throttle_shifts"] = len(full)
        slot["shift_rpm_full_throttle"] = (_r(sorted(full)[len(full) // 2], 0) if full else None)
        best_rpm, best_g, samples = None, None, 0
        for centre, series_values in sorted(bins.get(gear, {}).items()):
            if len(series_values) < 3:
                continue
            ordered = sorted(series_values)
            median = ordered[len(ordered) // 2]
            samples += len(series_values)
            if best_g is None or median > best_g:
                best_g, best_rpm = median, centre + SHIFT_RPM_BIN / 2.0
        if ceilings:
            ceiling = max(ceilings)
            if best_rpm is not None:
                best_rpm = min(best_rpm, ceiling)
        slot["best_rpm"] = _r(best_rpm, 0)
        slot["best_g"] = _r(best_g, 3)
        slot["samples"] = samples
        slot["enough_for_best"] = samples >= 3
    if not per_gear:
        return _unavailable("shift", "Shift rpm per gear", "scatter",
                            "the recording holds no full-throttle upshift to measure",
                            laps=[trace.number for trace in chosen])
    gears = sorted(per_gear)
    series = Series(
        id="shift", title="Shift rpm per gear", kind="scatter",
        x=_axis("gear", None, gears),
        meta={"laps": [trace.number for trace in chosen],
              "max_rpm": _r(max(ceilings), 0) if ceilings else None,
              "rpm_bin": SHIFT_RPM_BIN,
              "method": "shift_rpm measured at the driver's own full-throttle upshifts; best_rpm is "
                        "the 250 rpm bin with the highest median full-throttle long_g"},
    )
    series.add("driver's shift rpm (all upshifts)", "rpm",
               [per_gear[gear]["shift_rpm"] for gear in gears])
    series.add("driver's shift rpm (full throttle)", "rpm",
               [per_gear[gear]["shift_rpm_full_throttle"] for gear in gears])
    series.add("best shift point", "rpm", [per_gear[gear]["best_rpm"] for gear in gears])
    series.add("upshifts measured", None, [per_gear[gear]["count"] for gear in gears])
    series.marks = [dict(per_gear[gear], gear=gear) for gear in gears]
    series.meta["upshifts"] = len(shifts)
    series.meta["full_throttle_upshifts"] = sum(1 for entry in shifts if entry["full_throttle"])
    thin = [gear for gear in gears if per_gear[gear]["best_rpm"] is None]
    if thin:
        series.notes.append(f"no best shift point for gear(s) {thin}: fewer than three "
                            f"full-throttle samples in a single 250 rpm bin")
    if not ceilings:
        series.notes.append("the recording carries no max_rpm, so no ceiling is asserted")
    return series


# ------------------------------------------------------------------------------------------------
# 14 — tyre temperatures per lap
# ------------------------------------------------------------------------------------------------


def tyre_series(folder: str | Path, *, laps: Sequence[int] | None = None) -> Series:
    """Tyre temperatures per lap, one series per corner, with the zone channels when they exist.

    The four `tyre_temp_*_c` columns are the surface temperature.  The twelve inner/middle/outer
    columns are optional (§2) and on both rig drives `tyre_temp_*_mid_c` **is empty in every row** —
    §16 N7's "unset is not zero", so the graph says the channel is missing instead of drawing 0 °C.
    A lap's value is the median over the lap: robust to the one hot sample after a lock-up, and the
    minimum and maximum travel in `meta` so nothing is hidden.
    """
    session = load(folder)
    chosen = _choose(session, laps) or session.ordered()
    wanted = [f"tyre_temp_{corner}_c" for corner in _TYRE_CORNERS] + \
             [f"tyre_temp_{corner}_{zone}_c" for corner in _TYRE_CORNERS
              for zone in ("in", "mid", "out")]
    columns = {trace.number: session.columns(trace.number, wanted) for trace in chosen}
    present = [name for name in wanted[:4]
               for values in [columns[chosen[0].number].get(name, [])]
               if any(value is not None for value in values)]
    if not present:
        return _unavailable("tyres", "Tyre temperatures per lap", "multi_line",
                            "no lap has any tyre_temp_*_c channel: this game or source does not "
                            "provide tyre temperatures",
                            laps=[trace.number for trace in chosen])
    series = Series(
        id="tyres", title="Tyre temperatures per lap", kind="multi_line",
        x=_axis("lap", None, [trace.number for trace in chosen]),
        meta={"unit": "deg C", "tyre_corners": list(_TYRE_CORNERS),
              "method": "median over each lap per tyre; min/max in the details"},
    )
    detail: list[dict[str, Any]] = []
    for corner in _TYRE_CORNERS:
        values: list[float | None] = []
        column = f"tyre_temp_{corner}_c"
        for trace in chosen:
            samples = [value for value in columns[trace.number].get(column, [])
                       if value is not None]
            if not samples:
                values.append(None)
                continue
            ordered = sorted(samples)
            values.append(_r(ordered[len(ordered) // 2], 1))
            detail.append({"lap": trace.number, "tyre": corner, "min_c": _r(min(samples), 1),
                           "max_c": _r(max(samples), 1),
                           "last_c": _r(samples[-1], 1), "samples": len(samples)})
        if any(value is not None for value in values):
            series.add(f"tyre {corner.upper()}", "deg C", values)
    missing_zones = [name for name in wanted[4:]
                     if not any(any(value is not None
                                    for value in columns[trace.number].get(name, []))
                                for trace in chosen)]
    if missing_zones:
        series.notes.append("inner/middle/outer channels: " + ", ".join(missing_zones)
                            + " are empty in every row — the game does not provide them here "
                              "(§16 N7), so no zone split is drawn")
        series.meta["missing"] = missing_zones
    if not series.series:
        series.available = False
        series.reason = "every tyre temperature column is empty in every row of this session"
        series.notes = [series.reason]
    series.marks = detail
    return series


# ------------------------------------------------------------------------------------------------
# 15 — the 2-D lines, marked, and the difference in metres
# ------------------------------------------------------------------------------------------------


def line_series(folder: str | Path, laps: Sequence[int] | None = None, *,
                reference: int | None = None, step_m: float = STEP_M) -> Series:
    """The x/z line of chosen laps, with braking point / turn-in / apex / exit marked per corner.

    The marks are found on **each lap's own** measured speed, brake and throttle
    (`timeloss.find_corners`), so a wider line shows its own, later turn-in rather than an inherited
    one.  The line difference is reported in metres three ways: `offset_m` is the same-distance
    lateral offset of the compared lap against the reference on the grid (+ to the reference's
    left, the definition `timeloss` uses), and `meta` carries its mean, median and maximum absolute
    value — a number the driver can compare with the 2 m width of a car.
    """
    session = load(folder)
    ref, other = session.pick(None if laps is None else laps[-1], reference)
    chosen = [session.traces[number] for number in laps if number in session.traces] \
        if laps is not None else ([ref, other] if ref.number != other.number else [ref])
    if not chosen:
        return _unavailable("lines", "2-D lines with brake/turn-in/apex/exit", "line",
                            "none of the requested laps is readable")
    gone = [name for trace in chosen for name in _missing(trace, "x_m", "z_m")]
    if gone:
        return _unavailable("lines", "2-D lines with brake/turn-in/apex/exit", "line",
                            f"the recording has no {sorted(set(gone))[0]} channel, so no position "
                            f"line can be drawn", laps=[trace.number for trace in chosen])
    series = Series(
        id="lines", title="2-D lines with brake / turn-in / apex / exit", kind="line",
        meta={"laps": [trace.number for trace in chosen], "reference": ref.number,
              "mark_types": ["brake_point", "turn_in", "apex", "exit"],
              "method": "x_m/z_m at every recorded row, decimated to the step; marks from the "
                        "lap's own corner detection"},
    )
    for trace in chosen:
        values, step, note = grid(trace.s0, trace.s1, step_m)
        series.add(f"lap {trace.number} x", "m", _sample(trace, "x_m", values, 2),
                   axis="x", lap=trace.number)
        series.add(f"lap {trace.number} z", "m", _sample(trace, "z_m", values, 2),
                   axis="z", lap=trace.number)
        series.meta.setdefault("decimation", note)
        series.meta.setdefault("step_m", step)
        try:
            windows = timeloss.find_corners(trace)
        except (timeloss.EmptyLap, ValueError):
            windows = []
        for window in windows:
            for mark_type, distance in (("brake_point", window.brake_point_m),
                                        ("turn_in", window.start_m),
                                        ("apex", window.apex_m),
                                        ("exit", window.end_m)):
                if distance is None:
                    continue
                x_m, z_m = trace.at("x_m", distance), trace.at("z_m", distance)
                if x_m is None or z_m is None:
                    continue
                series.marks.append({"type": mark_type, "lap": trace.number,
                                     "corner": int(window.number),
                                     "distance_m": _r(distance, 1),
                                     "x_m": _r(x_m, 2), "z_m": _r(z_m, 2)})
    if ref.number != other.number:
        try:
            curve = timeloss.delta_curve(ref, other, step_m=series.meta.get("step_m", STEP_M))
        except (timeloss.EmptyLap, ValueError):
            curve = None
        if curve is not None and curve.line_offset_m:
            offsets = [abs(value) for value in curve.line_offset_m if value is not None]
            series.add(f"line offset lap {other.number} vs {ref.number}", "m",
                       [_r(value, 3) for value in curve.line_offset_m], axis="offset")
            ordered = sorted(offsets)
            series.meta["line_offset_m"] = {
                "lap": other.number, "reference": ref.number,
                "mean_abs_m": _r(sum(offsets) / len(offsets), 3) if offsets else None,
                "median_abs_m": _r(ordered[len(ordered) // 2], 3) if ordered else None,
                "max_abs_m": _r(max(offsets), 3) if offsets else None,
                "samples": len(offsets),
            }
        else:
            series.notes.append("the two laps do not overlap in x/z, so no line difference is drawn")
    series.meta["marks"] = len(series.marks)
    return series


# ------------------------------------------------------------------------------------------------
# The whole set
# ------------------------------------------------------------------------------------------------


_BUILDERS = {
    "delta": delta_series,
    "speed": speed_series,
    "pedals": pedal_series,
    "gear_rpm": gear_rpm_series,
    "steering": steering_series,
    "line_gain": line_gain_series,
    "waterfall": waterfall_series,
    "corner": corner_series,
    "lap_times": lap_time_series,
    "sector_grid": colour_grid_series,
    "progress": progress_series,
    "g_g": gg_series,
    "shift": shift_series,
    "tyres": tyre_series,
    "lines": line_series,
}


def build(folder: str | Path, series_id: str, **kwargs: Any) -> dict[str, Any]:
    """One series by id, as JSON-ready dict. `KeyError` for an id this module does not have."""
    if series_id not in _BUILDERS:
        raise KeyError(f"unknown series {series_id!r}; known: {', '.join(SERIES_IDS)}")
    return _BUILDERS[series_id](folder, **kwargs).to_dict()


def build_all(folder: str | Path, lap: int | None = None, reference: int | None = None, *,
              progress_dir: str | Path | None = None) -> list[dict[str, Any]]:
    """All fifteen series for one session, in the documented order.

    One unreadable graph never costs the others: a builder that raises is turned into an
    `available=False` series carrying the exception, which is what the page shows instead of a
    blank panel (§13 D2/D3).
    """
    folder = Path(folder)
    common = {"lap": lap, "reference": reference}
    out: list[dict[str, Any]] = []
    for series_id in SERIES_IDS:
        try:
            builder = _BUILDERS[series_id]
            payload = builder(folder, **_filter_kwargs(builder, common)).to_dict()
        except Exception as exc:                    # one graph must not take the page down
            payload = Series(id=series_id, title=series_id, kind="line", available=False,
                             reason=f"{type(exc).__name__}: {exc}").to_dict()
        if series_id == "progress" and progress_dir is not None:
            try:
                payload = progress_series(folder, sessions_dir=progress_dir).to_dict()
            except Exception as exc:
                payload = Series(id="progress", title="Progress across sessions", kind="line",
                                 available=False, reason=f"{type(exc).__name__}: {exc}").to_dict()
        out.append(payload)
    return out


def _filter_kwargs(builder: Any, kwargs: Mapping[str, Any]) -> dict[str, Any]:
    """Only the keywords this builder takes — `corner_series` has no `lap`, and so on."""
    import inspect
    try:
        parameters = inspect.signature(builder).parameters
    except (TypeError, ValueError):
        return {}
    return {key: value for key, value in kwargs.items() if key in parameters}


# ------------------------------------------------------------------------------------------------
# CLI: `python3 -m analysis.series <session_dir> [id ...]`
# ------------------------------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    import argparse
    import json

    parser = argparse.ArgumentParser(prog="python3 -m analysis.series",
                                     description="the comparison graphs of one session, as JSON")
    parser.add_argument("session")
    parser.add_argument("ids", nargs="*", default=[])
    parser.add_argument("--lap", type=int, default=None)
    parser.add_argument("--reference", type=int, default=None)
    parser.add_argument("--summary", action="store_true",
                        help="print one line per series instead of the whole JSON")
    args = parser.parse_args(argv)
    folder = Path(args.session)
    ids = args.ids or list(SERIES_IDS)
    payload = []
    for series_id in ids:
        try:
            payload.append(build(folder, series_id, lap=args.lap, reference=args.reference))
        except TypeError:
            payload.append(build(folder, series_id))
    if args.summary:
        for entry in payload:
            state = "ok  " if entry["available"] else "none"
            print(f"{state} {entry['id']:12s} {entry['points']:6d} points  "
                  f"{entry['title']}" + ("" if entry["available"] else f" — {entry['reason']}"))
        return 0
    print(json.dumps(payload, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":                       # pragma: no cover
    raise SystemExit(main())
