"""The numbers behind the comparison graphs (CONTRACT §7), as JSON for the page.

The page draws; this module measures. Every series is built from one distance-indexed pass over the
laps the driver ticked, decimated to a documented step so a 25 km lap is a few thousand points and
not sixty thousand, and a channel the recording does not carry is `None` — never a zero and never a
line drawn between two invented points.

What is deliberately *not* here: no colour, no layout, no SVG. The driver agreed the page layout
(tabs Report / Graphs / Lines / Session, one continuous distance axis with zoom, the Lines tab opening
on the corner that lost the most), and the drawing lives in `core/serve.py` next to the rest of the
page. This module is importable and testable on its own. The one exception is graph 6's colour map
(`gain_map`): its *bands* are a classification of a measured number and its strip is the geometry a
recording without x/z forces on the drawing — both are decided here so they can be tested without a
browser, while the palette and the pixels stay with the page.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from analysis import timeloss

#: Points per lap for a distance-axis series. 1,500 over 25 km is one point per 17 m — finer than the
#: 45 Hz sample spacing at racing speed, and about 6 kB of JSON per channel.
DISTANCE_POINTS = 1500
#: Points per lap for the 2D line. 1,200 over 25 km is one point per 21 m; the line's own smoothness
#: is what a driver reads, not its metre-by-metre noise.
LINE_POINTS = 1200
#: Points for a scatter (g-g, shift points) over a whole lap.
SCATTER_POINTS = 900

CHANNELS = ("speed_kmh", "brake", "throttle", "gear", "rpm", "steering", "lat_g", "long_g")

#: Graph 6 (the coloured track map): the stretch one colour stands for. A point is coloured by the
#: time the lap gained or lost against the reference over this many metres around it — 100 m is about
#: two seconds of Monza and one corner of the Nordschleife, so a driver reads "this corner", not noise.
GAIN_WINDOW_M = 100.0
#: A hundredth of a second over that stretch is the car being level with the reference. Without a
#: band of "level" a map of two nearly equal laps would be a green-and-red checkerboard.
GAIN_LEVEL_S = 0.02
#: The colour scale saturates at this quantile of |gain| over the laps drawn, so a single pause or
#: spin cannot use up the whole scale, and every session is coloured on its own spread. The number the
#: legend prints is this one, in seconds.
GAIN_SCALE_QUANTILE = 0.90
#: …but never narrower than this, so a map of the reference against itself still has a scale, and
#: never wider: half a second over 100 m is a mistake, not a difference in driving, and a lap that is
#: 400 s behind over a quarter of the track (the 1437 folder's cut lap 3) must still be a map of the
#: corners it did drive and not a single shade.
GAIN_SCALE_MIN_S = 0.05
GAIN_SCALE_MAX_S = 0.50


def _decimate(values: list, count: int) -> list:
    """Every n-th sample, always keeping the first and the last."""
    if len(values) <= count:
        return list(values)
    step = (len(values) - 1) / (count - 1)
    return [values[int(round(i * step))] for i in range(count)]


def _grid(trace) -> list[float]:
    return _decimate(list(trace.s), DISTANCE_POINTS)


def _channel_at(trace, name: str, grid: list[float]) -> list[float | None]:
    """One channel on `grid`: the value already sampled at that distance, or None."""
    wanted = set(grid)
    out: list[float | None] = []
    source = getattr(trace, "channels", {}) or {}
    values = source.get(name)
    if values is None:
        return [None] * len(grid)
    for distance, value in zip(trace.s, values):
        if distance in wanted:
            out.append(None if value is None else round(float(value), 4))
    if len(out) != len(grid):                     # the trace's own samples are the authority
        return [None] * len(grid)
    return out


def _delta(lap, reference, grid: list[float]) -> list[float | None]:
    """The lap's clock minus the reference's, at each distance on the grid (seconds)."""
    out: list[float | None] = []
    for distance in grid:
        try:
            out.append(round(lap.time_at(distance) - reference.time_at(distance), 3))
        except Exception:
            out.append(None)
    return out


def _headings(xs, zs) -> list[float]:
    """The way the line runs at each of its points, from the recorded points on either side.

    A point with no position is passed over, never read as the map's origin: the direction beside a
    hole in the recording is the one between the points that are there. 0 where there is none at all.
    """
    count = len(xs)
    known = [x is not None and z is not None for x, z in zip(xs, zs)]
    before: list[int | None] = []
    last: int | None = None
    for index in range(count):
        before.append(last)
        if known[index]:
            last = index
    after: list[int | None] = [None] * count
    following: int | None = None
    for index in range(count - 1, -1, -1):
        after[index] = following
        if known[index]:
            following = index
    out: list[float] = []
    for index in range(count):
        own = index if known[index] else None
        a = before[index] if before[index] is not None else own
        b = after[index] if after[index] is not None else own
        if a is None or b is None or a == b:
            out.append(0.0)
            continue
        out.append(math.atan2(zs[b] - zs[a], xs[b] - xs[a]))
    return out


def _lateral(ref_x, ref_z, grid, heading, distance: float, x: float, z: float) -> float | None:
    """Signed lateral offset of a point from the reference line at the same distance.

    `None` where the reference has no position to measure from: a missing one is not a zero, and the
    last point of a reference that ends early is not the road 400 m further on.
    """
    import bisect

    index = bisect.bisect_left(grid, distance)
    index = min(max(index, 1), len(grid) - 1)
    lo, hi = index - 1, index
    span = grid[hi] - grid[lo] or 1.0
    w = (distance - grid[lo]) / span
    if w > 2.0 or w < -1.0:               # beyond the reference's own ends by more than a step
        return None
    if w >= 1.0:                          # on the point itself, or just past the last one
        lo, w = hi, 0.0
    elif w <= 0.0:
        hi, w = lo, 0.0
    if ref_x[lo] is None or ref_z[lo] is None or ref_x[hi] is None or ref_z[hi] is None:
        return None
    rx = ref_x[lo] * (1 - w) + ref_x[hi] * w
    rz = ref_z[lo] * (1 - w) + ref_z[hi] * w
    angle = heading[index]
    dx, dz = x - rx, z - rz
    return -dx * math.sin(angle) + dz * math.cos(angle)


def _load(folder: str | Path, lap_numbers: list[int]) -> tuple[list, object, float]:
    """The ticked laps, the reference and the session's furthest distance — from `timeloss`.

    `timeloss.load_chart_laps` parses only the ticked laps and the reference (and caches them), so
    the 6 s this page used to spend re-reading the whole session is gone (rig G5c). This function
    exists so both payloads below read their inputs the same way.
    """
    loaded = timeloss.load_chart_laps(folder, lap_numbers)
    return loaded.traces, loaded.reference, loaded.furthest_m


def _session(folder: str | Path):
    """The whole session, from `analysis.series`' cache — one parse per folder, not one per panel.

    The two panels below (`grip_points`, `tyre_temperatures`) need a lap of *every* kind: the
    reference for the grip circle, and every lap's tyre columns for the table. They used to get their
    laps from `timeloss.load_session`, which parses every lap file again; the Session tab's sector
    grid had already made exactly that read through `analysis.series`, so the tab paid for the whole
    session twice (and a third time for the tyre columns, through `core.csvio.read_csv` — 4.2 s of
    the 13.6 s the rig measured). `series.Session` holds the same traces, parsed by the same
    `timeloss.LapTrace.from_csv`, folded the same way, and its `columns()` reads only the named
    columns of a file. Same numbers, one parse (rig G10a).

    The import is local because `analysis.series` is the newer module and `serve_tabs` imports both;
    there is no cycle (`series` imports `timeloss` only), this keeps the import graph flat.
    """
    from analysis import series

    return series.load(folder)


def distance_series(folder: str | Path, lap_numbers: list[int], *,
                    reference_trace=None) -> dict[str, Any]:
    """Every distance-axis graph for the ticked laps, plus the reference they are measured against.

    `delta` is against the reference only, so it is present for the reference too (all zeros) and a
    lap whose distance range does not cover the reference's gets `None` where it has no data.

    `reference_trace` lets a caller measure the ticked laps against a lap of **another drive** — the
    friend's lap the driver chose (`core.friend_reference`). Without it the answer is the drive's
    own reference, byte for byte what it always was.
    """
    traces, reference, furthest_m = _load(folder, lap_numbers)
    if reference_trace is not None:
        reference = reference_trace
    by_number = {trace.number: trace for trace in traces}
    if reference is None:
        return {"laps": [], "reference": None, "step_m": None, "channels": list(CHANNELS)}
    base_grid = _grid(reference)
    laps = []
    for number in lap_numbers:
        trace = by_number.get(number)
        if trace is None:
            continue
        # a lap's own grid, so a short lap is not stretched over the reference's distances
        grid = _grid(trace)
        channels = {name: _channel_at(trace, name, grid) for name in CHANNELS}
        laps.append({
            "number": number,
            "distance_m": [round(d, 1) for d in grid],
            "delta_s": _delta(trace, reference, grid),
            "channels": channels,
        })
    return {
        "reference": reference.number,
        "distance_m": [round(d, 1) for d in base_grid],
        "track_length_m": round(furthest_m, 1),
        "step_m": round((base_grid[-1] - base_grid[0]) / max(len(base_grid) - 1, 1), 2) if base_grid else None,
        "channels": list(CHANNELS),
        "laps": laps,
    }


def lines(folder: str | Path, lap_numbers: list[int], *, reference_trace=None) -> dict[str, Any]:
    """The 2D top view: x/z per lap, decimated, with the line difference against the reference.

    The difference is the lateral offset from the reference at the same distance, in metres, signed
    the way `analysis.mistakes.detect_line` signs it (positive = outside). It is measured on the
    reference's heading, so a lap is compared with the same frame the coaching uses.

    `reference_trace` lets a caller measure the ticked laps against a lap of **another drive** — the
    friend's lap the driver chose (`core.friend_reference`). Without it the answer is the drive's
    own reference, byte for byte what it always was; a reference with no x/z leaves every offset
    `None` rather than measuring from the world origin.
    """
    traces, reference, _furthest_m = _load(folder, lap_numbers)
    if reference_trace is not None:
        reference = reference_trace
    by_number = {trace.number: trace for trace in traces}
    if reference is None:
        return {"laps": [], "reference": None}
    ref_x = _channel_at(reference, "x_m", _grid(reference))
    ref_z = _channel_at(reference, "z_m", _grid(reference))
    grid = _grid(reference)
    heading = _headings(ref_x, ref_z)
    has_line = any(value is not None for value in ref_x) and any(value is not None for value in ref_z)
    out = []
    for number in lap_numbers:
        trace = by_number.get(number)
        if trace is None:
            continue
        own = _grid(trace)
        xs = _channel_at(trace, "x_m", own)
        zs = _channel_at(trace, "z_m", own)
        offsets: list[float | None] = []
        for distance, x, z in zip(own, xs, zs):
            offset = (_lateral(ref_x, ref_z, grid, heading, distance, x, z)
                      if (has_line and x is not None and z is not None) else None)
            offsets.append(None if offset is None else round(offset, 2))
        out.append({"number": number,
                    "x_m": [round(v, 1) if v is not None else None for v in xs],
                    "z_m": [round(v, 1) if v is not None else None for v in zs],
                    "distance_m": [round(d, 1) for d in own],
                    "offset_m": offsets})
    return {"reference": reference.number, "laps": out}


def replay_times(folder: str | Path, lap_numbers: list[int]) -> dict[str, Any]:
    """The clock of each lap at the points `lines()` draws — the ghost replay's time axis (G21).

    `lines()` puts lap k on **its own** distance grid (`_grid`, decimated to `DISTANCE_POINTS`), so a
    dot that walked that list at a constant rate would be a dot at a constant speed, not a car. The
    replay needs the time at each of those very points: `LapTrace.t` is the driven clock (pauses
    subtracted) sampled at the same rows as `s`, so decimating it with the same rule gives index i
    of `t_s` for index i of `x_m`, `z_m` and `distance_m` — the dot is then on the drawn line, at
    the second the car was really there.

    A lap whose clock is missing, the wrong length, or not increasing gets `None`: the page says so
    rather than inventing a speed (D1). Nothing here changes `lines()` — its payload is pinned byte
    for byte by `tests/test_g5c_charts.py`.
    """
    traces, reference, _furthest = _load(folder, lap_numbers)
    by_number = {trace.number: trace for trace in traces}
    laps = []
    for number in lap_numbers:
        trace = by_number.get(number)
        if trace is None:
            continue
        clocks = _decimate(list(getattr(trace, "t", []) or []), DISTANCE_POINTS)
        ok = (len(clocks) >= 2 and len(clocks) == len(_grid(trace))
              and all(later > earlier for earlier, later in zip(clocks, clocks[1:])))
        laps.append({"number": number,
                     "t_s": [round(float(value), 3) for value in clocks] if ok else None})
    return {"reference": reference.number if reference is not None else None, "laps": laps}


def _gain_series(trace, reference, grid: list[float], window_m: float) -> list[float | None]:
    """Seconds the lap gained (+) or lost (−) against the reference over `window_m` around a point.

    The gap to the reference is `delta(d) = lap.time_at(d) - reference.time_at(d)` — the same number
    the Graphs tab's time-gap line draws, on the same clock. Over a stretch the lap *gains* when that
    gap shrinks, so the value at `d` is `delta(d - w/2) - delta(d + w/2)`: positive where the lap
    pulled time back, negative where it gave time away. It is a local quantity on purpose: the
    cumulative gap is red over the whole lap of a slower lap, which tells a driver nothing about
    *where* the time went.

    `None` where either lap has no time at that distance (a hole in the rows) — never a zero (D1).
    """
    half = window_m / 2.0
    out: list[float | None] = []
    for distance in grid:
        before, after = distance - half, distance + half
        lap_before, lap_after = trace.time_at(before), trace.time_at(after)
        ref_before, ref_after = reference.time_at(before), reference.time_at(after)
        if None in (lap_before, lap_after, ref_before, ref_after):
            out.append(None)
            continue
        out.append(round((lap_before - ref_before) - (lap_after - ref_after), 3))
    return out


def gain_band(gain: float | None, level_s: float, scale_s: float) -> int | None:
    """Which colour a gain gets: 2 strong gain, 1 gain, 0 level, −1 loss, −2 strong loss.

    One function, so the map and the legend cannot disagree about where a colour starts. `level_s` is
    the band the driver reads as "level"; `scale_s` is where the colour saturates (and is the number
    the legend prints). The comparison is inclusive at the outer edge and exclusive at the inner one,
    so a value exactly on `level_s` is level and exactly on `scale_s` is already saturated.
    """
    if gain is None:
        return None
    if gain >= scale_s:
        return 2
    if gain > level_s:
        return 1
    if gain >= -level_s:
        return 0
    if gain > -scale_s:
        return -1
    return -2


def _reference_trace(folder: str | Path, lap: int):
    """The trace of one lap **of another drive**, to measure a gain map against (G40 (b)).

    The row's own drive is the usual reference; when it has nothing to compare with — the rig's
    15:47 drive keeps one lap — the lap to beat is the all-time best's, and that lap sits in another
    folder. It is read by the same `timeloss.load_chart_laps` that reads this drive's laps, one lap
    parsed and cached like the others, so both sides of the subtraction are on the same clock and
    the same distance axis. `None` when that lap cannot be read: a page then measures what it can.
    """
    try:
        loaded = timeloss.load_chart_laps(Path(folder), [int(lap)])
    except Exception:                       # no such folder/lap: no foreign reference, never a 500
        return None
    for trace in loaded.traces:
        if trace.number == int(lap):
            return trace
    return None                             # that lap is not readable: no comparison, never another lap


def gain_map(folder: str | Path, lap_numbers: list[int],
             against: tuple[str | Path, int] | None = None,
             reference: int | None = None) -> dict[str, Any]:
    """Graph 6: the 2D track, coloured by the time each lap gained or lost against the reference.

    The numbers here are the drawing's, and only the numbers: per drawn lap its own x/z (or, when the
    recording has no position at all, a straight strip — x is the distance, z is 0, `strip` is true),
    the distance grid, the gain over `GAIN_WINDOW_M` from `_gain_series`, the colour band from
    `gain_band`, and the cumulative gap for the hover. The colour palette and the layout live in
    `core/serve_tabs.py` with the rest of the page.

    The scale is measured over the laps drawn (`GAIN_SCALE_QUANTILE` of |gain|), so one paused or spun
    lap cannot flatten every other colour into grey. A session whose recording carries no x/z still
    gets a map — the rig's SimHub sessions have none (B7) and the pop-up map already falls back the
    same way.

    `against` is `(folder, lap)` of a lap of **another drive** to measure against instead — the
    all-time best, when this drive keeps nothing of its own to compare with (G40 (b), the rig's 15:47
    drive). The map then carries `"reference_elsewhere": True`: `"reference"` is still that lap's own
    number, but no row of this drive is it, so a lap here that happens to carry the same number is
    coloured and compared like any other lap. Without `against` the payload is exactly what it was.

    `reference` is the lap the **page** measures against, when the page already knows it (G53, rig
    §2 A): the Report's reference — a copy's is the record's answer (G45), so the 19:01 window's is
    lap 5 where `LapFacts` reads `session.json`'s own claim and picks lap 6. Two references on one
    screen is the same defect as two answers for one lap: the Lines tab opened on a lap the map said
    was not the reference. A number with no readable lap of its own falls back to the facts' choice.
    """
    wanted = list(lap_numbers)
    if reference is not None and int(reference) not in wanted:
        wanted.append(int(reference))
    traces, picked, furthest_m = _load(folder, wanted)
    if reference is not None:
        picked = next((trace for trace in traces if trace.number == int(reference)), picked)
    foreign = None
    if against is not None:
        foreign = _reference_trace(against[0], against[1])
        if foreign is not None:
            picked = foreign
    reference = picked
    by_number = {trace.number: trace for trace in traces}
    empty = {"laps": [], "reference": None, "names": [], "strip": False, "track_length_m": None,
             "window_m": GAIN_WINDOW_M, "level_s": GAIN_LEVEL_S, "scale_s": GAIN_SCALE_MIN_S}
    if reference is None:
        return empty
    rows: list[dict[str, Any]] = []
    for number in lap_numbers:
        trace = by_number.get(number)
        if trace is None:
            continue
        grid = _grid(trace)
        xs = _channel_at(trace, "x_m", grid)
        zs = _channel_at(trace, "z_m", grid)
        gained = _gain_series(trace, reference, grid, GAIN_WINDOW_M)
        gaps = _delta(trace, reference, grid)
        strip = not any(x is not None and z is not None for x, z in zip(xs, zs))
        if strip:                                   # B7: no position in the recording, so distance is the map
            xs = [round(d, 1) for d in grid]
            zs = [0.0] * len(grid)
        total = next((gap for gap in reversed(gaps) if gap is not None), None)
        rows.append({
            "number": number,
            "strip": strip,
            "distance_m": [round(d, 1) for d in grid],
            "x_m": [None if v is None else round(v, 1) for v in xs],
            "z_m": [None if v is None else round(v, 1) for v in zs],
            "gain_s": gained,
            "delta_s": gaps,
            "total_s": None if total is None else round(total, 3),
        })
    own_rows = [row for row in rows if foreign is not None or row["number"] != reference.number]
    magnitudes = sorted(abs(gain) for row in own_rows
                        for gain in row["gain_s"] if gain is not None)
    if magnitudes:
        index = min(len(magnitudes) - 1, int(GAIN_SCALE_QUANTILE * len(magnitudes)))
        scale = min(GAIN_SCALE_MAX_S, max(GAIN_SCALE_MIN_S, round(magnitudes[index], 2)))
    else:
        scale = GAIN_SCALE_MIN_S
    for row in rows:
        row["band"] = [gain_band(gain, GAIN_LEVEL_S, scale) for gain in row["gain_s"]]
    out = {"laps": rows, "reference": reference.number, "names": [],
           "strip": any(row["strip"] for row in rows),
           "track_length_m": round(furthest_m, 1), "window_m": GAIN_WINDOW_M, "level_s": GAIN_LEVEL_S,
           "scale_s": scale}
    if foreign is not None:
        out["reference_elsewhere"] = True
    return out


def grip_points(folder: str | Path, lap: int | None = None) -> dict[str, Any]:
    """Graph 12: lateral against longitudinal acceleration of one lap (the reference by default).

    One dot per (decimated) sample. `lat_g` and `long_g` are the contract's g values, so the axes are
    the car's own envelope, not an assumed 1.0 g circle.

    The lap comes from the session `analysis.series` already read (rig G10a): the trace, its
    `best_lap` reference and the decimation are the same calls as before, so the points are the same
    points — the whole-session parse is the part that is gone.
    """
    session = _session(folder)
    trace = session.traces.get(lap) if lap is not None else None
    if trace is None:
        trace = timeloss.best_lap(session.ordered())
    lat = _channel_at(trace, "lat_g", _grid(trace))
    lon = _channel_at(trace, "long_g", _grid(trace))
    points = [[round(a, 3), round(b, 3)] for a, b in zip(lat, lon) if a is not None and b is not None]
    if len(points) > SCATTER_POINTS:
        step = len(points) / SCATTER_POINTS
        points = [points[int(i * step)] for i in range(SCATTER_POINTS)]
    return {"lap": trace.number, "points": points}


def tyre_temperatures(folder: str | Path) -> dict[str, Any]:
    """Graph 14: the four surface temperatures, one median per lap (the game's own °C).

    The names of the columns live in one place; the values are read by `series.Session.columns`,
    which parses the header and then only the four named cells of each row — the same
    `core.csvio.parse_value` the rest of the project uses, so an empty cell stays `None` and is
    never a 0 °C sample (§16 N7). Reading all sixty columns of every lap file for these four
    (what `core.csvio.read_csv` did) was 2.8 s of the Session tab's 13.6 s on the rig (G10a).

    The median is the same rule as before: sort the lap's samples and take the middle one (the
    upper of the two for an even count), rounded to 0.1 °C, `None` when the lap has no sample.
    """
    session = _session(folder)
    names = tuple(f"tyre_temp_{wheel}_c" for wheel in ("fl", "fr", "rl", "rr"))
    out = []
    for trace in session.ordered():
        if trace.lap_type == "link":       # the road from a finish to a start: not a lap
            continue
        columns = session.columns(trace.number, names)
        row: dict[str, Any] = {"number": trace.number}
        for wheel in ("fl", "fr", "rl", "rr"):
            values = sorted(value for value in columns.get(f"tyre_temp_{wheel}_c", [])
                            if value is not None)
            row[wheel] = round(values[len(values) // 2], 1) if values else None
        out.append(row)
    return {"laps": out}


