"""The printable track sheet: one A4 page for one chosen lap of a drive.

What the sheet is
-----------------
One page the driver can print and take to the rig: the map, every corner's name, brake point, gear
and lowest speed, and the full-throttle stretches of one chosen lap. On a long circuit the corner
table continues on a second page (the layout is computed in millimetres from the page height, so
the page count is a number a test can pin); every page is an A4 portrait sheet under `@page`.

Where every number comes from
-----------------------------
Nothing here measures a lap its own way:

* the laps, their types and validity, and the corner windows are the drive's own report
  (`analysis.report.page_report`, the same record the Report tab prints), so `link` roads, out- and
  in-laps are excluded by the existing authority and never re-classified here;
* each corner's brake point, gear at the apex and lowest speed are `analysis.timeloss.compare`'s
  measurements of the chosen lap inside those windows — the same `_measure` the Report's corner
  table reads (a channel the recording lacks is `None` and prints as `—`, never as a zero);
* the full-throttle stretches are read from the chosen lap's own rows: throttle at or above
  `analysis.timeloss.THR_PICKUP`, no brake above `BRK_ON`, gaps under 30 m bridged (a gear change
  or a small lift) and stretches under 50 m left out and counted on the page;
* the map is inline SVG drawn from the first of these that exists, and the caption always names
  which one was drawn: the chosen lap's own x/z line, SimHub's map file for the track length
  (`core.map_view`), or the OpenStreetMap relation anchored to the lap by the corner-name table
  (`analysis.gazetteer` + `analysis.names`, with its attribution). When the map file's z is used
  it is turned round into the game's frame exactly as the run page does (`core.serve.page_map_block`).
  A drive with none of the three gets a sentence saying so, not an empty box.

Printing and colour
-------------------
The page carries its own stylesheet: A4 `@page` with 10 mm margins, a fixed 190 x 277 mm content
box per page, black on white in print whatever colour mode the browser remembers, and the app's
three screen modes (white, grey, dark) through the same `simcoach.theme` storage key. The print
stylesheet hides the screen-only controls (Print, the drive link, the three theme squares).
"""

from __future__ import annotations

import html
import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import quote

# ------------------------------------------------------------------------------------- the page
#: A4 portrait with 10 mm margins: the content box one `.sheet-page` fills, in millimetres.
PAGE_W_MM = 190.0
PAGE_H_MM = 277.0
#: The budget of each block on page 1, in millimetres. The paginator adds them up, so a page that
#: the browser prints cannot overflow by construction; `tests/test_track_sheet.py` checks the sum.
HEADER_MM = 22.0
MAP_MM = 100.0
CAPTION_MM = 9.0
NO_MAP_MM = 14.0
FT_HEAD_MM = 4.5
FT_BAR_MM = 7.0
FT_LINE_MM = 3.4
FT_RULE_MM = 3.4
TABLE_HEAD_MM = 6.0
ROW_MM = 5.6
CONTINUED_HEAD_MM = 9.0
#: Stretches printed per line of the full-throttle list (7.5 pt, 190 mm wide).
FT_PER_LINE = 8

#: The map's SVG user units: 2 units to the millimetre, so `MAP_W` x `MAP_H` is 190 x 100 mm.
MAP_W = 380.0
MAP_H = 200.0
MAP_PAD = 9.0
#: How far apart the drawn outline's points are kept, in SVG units (0.6 mm on paper): a 25 km lap
#: keeps a few hundred points instead of every 2 m sample.
MAP_THIN_UNITS = 1.2

#: Full-throttle reading: the same two limits `analysis.timeloss` uses for a brake application and
#: a sustained pick-up. A gap shorter than `BRIDGE_M` between two stretches is bridged (a gear
#: change or a small lift); a stretch shorter than `MIN_RUN_M` is counted and not listed.
BRIDGE_M = 30.0
MIN_RUN_M = 50.0
#: A chosen lap's own x/z line is drawn only when it covers the whole lap; below this share the
#: map falls through to the next source and says which one it drew instead.
WHOLE_LAP_SHARE = 0.95

#: Candidate offsets (SVG units) for a corner label from its dot, nearest first: right, left, up,
#: down, the diagonals, then further out. Deterministic, so the same drive prints the same map.
_LABEL_OFFSETS: tuple[tuple[float, float], ...] = (
    (5.5, 0.0), (-5.5, 0.0), (0.0, -5.5), (0.0, 5.5),
    (4.5, -4.5), (-4.5, -4.5), (4.5, 4.5), (-4.5, 4.5),
    (10.0, 0.0), (-10.0, 0.0), (0.0, -10.0), (0.0, 10.0),
    (8.5, -7.5), (-8.5, -7.5), (8.5, 7.5), (-8.5, 7.5),
    (14.5, 0.0), (-14.5, 0.0), (0.0, -14.5), (0.0, 14.5),
    (13.0, -10.0), (-13.0, -10.0), (13.0, 10.0), (-13.0, 10.0),
    (19.0, 0.0), (-19.0, 0.0), (0.0, -19.0), (0.0, 19.0),
)


class SheetError(ValueError):
    """A track sheet that cannot be made, in the sentence the driver reads."""


# ---------------------------------------------------------------------------------- small helpers
def _clock(seconds: Any) -> str:
    """`7:28.262`, or `—` when there is no time."""
    if seconds is None:
        return "—"
    try:
        value = float(seconds)
    except (TypeError, ValueError):
        return "—"
    minutes, rest = divmod(value, 60.0)
    return f"{int(minutes)}:{rest:06.3f}"


def _pretty_date(text: Any) -> str:
    """`12 Dec 03:35` from an ISO timestamp — portable (no `%-d`)."""
    raw = str(text or "")
    try:
        moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return raw or "date unknown"
    return f"{moment.day} {moment:%b %H:%M}"


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _metres(value: Any) -> str:
    """A distance as whole metres with a thousands comma, or `—`."""
    number = _number(value)
    return "—" if number is None else f"{number:,.0f}"


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


# ------------------------------------------------------------------------------------ choosing a lap
def choose_lap(report: Mapping[str, Any], lap: int | None = None) -> dict[str, Any]:
    """The lap the sheet is made for: `?lap=N` when given, else the drive's best valid timed lap.

    The rows are the report's own (`report["laps"]`), whose `type` and `valid` come from
    `laps.authority` — so `link` roads, in-laps and out-laps are already told apart by the one rule
    the rest of the app uses, and are never accepted here: a track sheet is made for a timed lap.
    A timed lap the game invalidated is allowed (its corners are printed, with the sentence that it
    is not pace); the default prefers a valid one, fastest first.
    """
    rows = list(report.get("laps") or [])
    if lap is not None:
        try:
            wanted = int(lap)
        except (TypeError, ValueError) as exc:
            raise SheetError("the lap must be a number") from exc
        row = next((item for item in rows if item.get("number") == wanted), None)
        if row is None:
            missing = next((item for item in report.get("missing") or []
                            if item.get("number") == wanted), None)
            if missing is not None:
                raise SheetError(f"lap {wanted} has no lap file this app can read")
            raise SheetError(f"this drive has no lap {wanted}")
        kind = str(row.get("type") or "")
        if kind != "timed":
            what = {"out": "an out-lap", "in": "an in-lap",
                    "link": "the link road from the finish to the start"}.get(
                        kind, f"a {kind or 'unknown'} lap")
            raise SheetError(
                f"lap {wanted} is {what}, not a timed lap: a track sheet is made for a timed lap")
        if row.get("missing") or row.get("readable") is False:
            raise SheetError(f"lap {wanted} has no lap file this app can read")
        return row
    timed = [item for item in rows
             if item.get("type") == "timed" and not item.get("missing")
             and item.get("readable", True)]
    if not timed:
        raise SheetError("this drive has no timed lap to make a track sheet from")
    valid = [item for item in timed if item.get("valid")]
    pool = valid or timed

    def when(item: Mapping[str, Any]) -> float:
        value = _number(item.get("time_s"))
        return math.inf if value is None else value

    return min(pool, key=lambda item: (when(item), int(item.get("number") or 0)))


# ------------------------------------------------------------------------------------ measurement
def full_throttle(trace: Any, lap_length_m: float | None = None) -> dict[str, Any]:
    """The full-throttle stretches of one lap, from its own rows.

    A sample is full throttle when `throttle >= THR_PICKUP` and the brake is below `BRK_ON`. Two
    stretches separated by less than `BRIDGE_M` are one (a gear change or a small lift); stretches
    shorter than `MIN_RUN_M` are counted in `short_bursts` and not listed. A recording without a
    throttle channel says so in `reason` instead of inventing zeros.
    """
    from analysis import timeloss

    rule = (f"throttle ≥ {round(timeloss.THR_PICKUP * 100)} %, no brake, gaps under "
            f"{BRIDGE_M:.0f} m bridged, stretches under {MIN_RUN_M:.0f} m not listed")
    result: dict[str, Any] = {
        "available": False, "reason": None, "runs": [], "short_bursts": 0,
        "total_m": 0.0, "share": None, "rule": rule, "notes": [],
    }
    if not trace.has("throttle"):
        result["reason"] = "this lap's recording has no throttle channel"
        return result
    distances = trace.s
    throttle = trace.channels.get("throttle") or []
    brake = trace.channels.get("brake")
    if brake is None or not trace.has("brake"):
        brake = None
        result["notes"].append("this lap's recording has no brake channel: full throttle is read "
                               "from the throttle pedal alone")
    runs: list[list[float]] = []
    start: float | None = None
    last: float | None = None
    for index, distance in enumerate(distances):
        value = throttle[index] if index < len(throttle) else None
        on = value is not None and float(value) >= timeloss.THR_PICKUP
        if on and brake is not None:
            pedal = brake[index] if index < len(brake) else None
            on = pedal is not None and float(pedal) < timeloss.BRK_ON
        if on:
            if start is None:
                start = float(distance)
            last = float(distance)
        elif start is not None:
            runs.append([start, last if last is not None else start])
            start = last = None
    if start is not None:
        runs.append([start, last if last is not None else start])
    merged: list[list[float]] = []
    for run in runs:
        if merged and run[0] - merged[-1][1] <= BRIDGE_M:
            merged[-1][1] = max(merged[-1][1], run[1])
        else:
            merged.append(list(run))
    kept = [[a, b] for a, b in merged if b - a >= MIN_RUN_M]
    span = (distances[-1] - distances[0]) if len(distances) >= 2 else 0.0
    whole = float(lap_length_m) if lap_length_m and lap_length_m > 0 else span
    total = sum(b - a for a, b in kept)
    result.update({
        "available": True,
        "runs": [{"from_m": round(a, 1), "to_m": round(b, 1), "length_m": round(b - a, 1)}
                 for a, b in kept],
        "short_bursts": len(merged) - len(kept),
        "total_m": round(total, 1),
        "share": round(total / whole, 4) if whole > 0 else None,
    })
    return result


def measure_corners(report: Mapping[str, Any], chosen_trace: Any,
                    reference_trace: Any) -> tuple[list[dict[str, Any]], list[str]]:
    """Every detected corner of the drive, measured on the chosen lap.

    The corner windows are the report's own (`report["corners"]`, detected on the reference lap and
    named by `analysis.names`); the numbers inside them are `analysis.timeloss.compare`'s
    measurement of the chosen lap, so they are the Report tab's numbers. A corner whose window lies
    outside the distance this lap covers is left `measured: False` (its cells print `—`) and is
    counted in the returned notes rather than being filled from a clamped sample.
    """
    from analysis import timeloss

    corners = list(report.get("corners") or [])
    notes: list[str] = []
    if not corners:
        return [], []
    windows = []
    for corner in corners:
        start_m, apex_m, end_m = (float(corner["entry_m"]), float(corner["apex_m"]),
                                  float(corner["exit_m"]))
        pickup = apex_m + (end_m - apex_m) / 2.0
        windows.append(timeloss.CornerWindow(
            number=int(corner["id"]), start_m=start_m, apex_m=apex_m, end_m=end_m,
            zones={"braking": (start_m, apex_m), "apex": (apex_m, pickup),
                   "exit": (pickup, end_m)}))
    measured: dict[int, Any] = {}
    try:
        comparison = timeloss.compare(reference_trace, chosen_trace, corners=windows)
    except Exception as exc:                       # a lap the comparison cannot walk: no numbers
        notes.append(f"the corners could not be measured on this lap ({type(exc).__name__})")
    else:
        measured = {loss.window.number: loss for loss in comparison.corners}
    rows: list[dict[str, Any]] = []
    off_lap = 0
    for corner in corners:
        number = int(corner["id"])
        loss = measured.get(number)
        at_m = corner.get("at_m")
        if at_m is None:
            at_m = corner.get("apex_m")
        row = {
            "number": number,
            "label": str(corner.get("label") or f"T{number}"),
            "name": corner.get("name"),
            "section": corner.get("section"),
            "at_m": float(at_m) if at_m is not None else None,
            "apex_m": float(corner["apex_m"]),
            "brake_point_m": None if loss is None else loss.brake_point_m,
            "gear": None if loss is None else loss.gear_at_apex,
            "min_speed_kmh": None if loss is None else loss.min_speed_kmh,
            "measured": loss is not None,
        }
        if loss is None:
            off_lap += 1
        rows.append(row)
    if off_lap:
        notes.append(f"{off_lap} corner(s) fall outside the distance this lap covers and have no "
                     "measurement")
    return rows, notes


# ------------------------------------------------------------------------------------------- map
@dataclass
class Shape:
    """One track outline in the sheet's SVG units, and where a lap distance sits on it."""

    source: str                     # "lap" | "simhub" | "osm"
    label: str                      # the caption's own words for the source
    note: str                       # what the source does not cover ("" when it is the whole lap)
    points: list[tuple[float, float]]
    closed: bool
    covered: tuple[float, float] | None
    _at: Callable[[float], tuple[float, float] | None]

    def point_at(self, distance_m: float | None) -> tuple[float, float] | None:
        if distance_m is None:
            return None
        return self._at(float(distance_m))


def _thin(points: Sequence[tuple[float, float]], step: float = MAP_THIN_UNITS) -> list[tuple[float, float]]:
    """Keep the first point, then every point at least `step` from the last one kept."""
    if len(points) <= 2 or step <= 0:
        return list(points)
    out = [points[0]]
    for point in points[1:-1]:
        if math.hypot(point[0] - out[-1][0], point[1] - out[-1][1]) >= step:
            out.append(point)
    if points[-1] != out[-1]:
        out.append(points[-1])
    return out


def _shape_from_lap(trace: Any, lap_length_m: float | None) -> tuple[Shape | None, str]:
    """The chosen lap's own x/z line, when the recording carries positions."""
    from core import map_view

    xs = trace.channels.get("x_m") or []
    zs = trace.channels.get("z_m") or []
    pairs = [(float(distance), float(x), float(z))
             for distance, x, z in zip(trace.s, xs, zs)
             if x is not None and z is not None]
    if len(pairs) < 2:
        return None, "this lap carries no x/z position samples"
    d0, d1 = pairs[0][0], pairs[-1][0]
    if d1 <= d0:
        return None, "this lap's x/z position samples do not advance"
    fractions = tuple((distance - d0) / (d1 - d0) for distance, _x, _z in pairs)
    track = map_view.Track(fractions=fractions,
                           x=tuple(x for _d, x, _z in pairs),
                           z=tuple(z for _d, _x, z in pairs),
                           source="lap")
    projection = map_view.project(track, map_view.Box(0.0, 0.0, MAP_W, MAP_H), pad_px=MAP_PAD)

    def at(distance: float) -> tuple[float, float] | None:
        if distance < d0 - 0.5 or distance > d1 + 0.5:
            return None
        fraction = min(1.0, max(0.0, (distance - d0) / (d1 - d0)))
        x, y = projection.at(fraction)
        return (x, y)

    span = d1 - d0
    whole = lap_length_m is not None and lap_length_m > 0 and span >= WHOLE_LAP_SHARE * lap_length_m
    note = ""
    if not whole and lap_length_m and lap_length_m > 0:
        note = f"this lap's line covers {d0:,.0f}–{d1:,.0f} m of {lap_length_m:,.0f} m"
    return Shape(source="lap", label="this lap's own driven line (x/z)", note=note,
                 points=_thin(projection.polyline()), closed=whole,
                 covered=(d0, d1), _at=at), ""


def _shape_from_simhub(track_length_m: float | None) -> tuple[Shape | None, str]:
    """SimHub's own map file for the track length, in the game's frame (its z turned round)."""
    from core import map_view

    length = _number(track_length_m)
    if not length or length <= 0:
        return None, "the drive states no track length, so SimHub's map file cannot be looked up"
    box = map_view.Box(0.0, 0.0, MAP_W, MAP_H)
    projection = map_view.projection_for(length, box)
    if projection is None:
        return None, (map_view.LAST_ERROR
                      or f"no SimHub map file for this track ({length:,.0f} m)")

    def at(distance: float) -> tuple[float, float] | None:
        fraction = min(1.0, max(0.0, distance / length))
        x, y = projection.at(fraction)
        # SimHub's map files hold the game's z with the opposite sign: the page draws the game's
        # own x/z, so the file's z is turned round (the same turn `core.serve.page_map_block` makes).
        return (x, MAP_H - y)

    source_name = Path(projection.track.source).name
    return Shape(source="simhub", label=f"SimHub's map file {source_name}", note="",
                 points=_thin([(x, MAP_H - y) for x, y in projection.polyline()]), closed=True,
                 covered=(0.0, length), _at=at), ""


def _relation_doc(resolution: Any) -> dict | None:
    """The cached OSM relation dump for a catalogue entry, from the cache or its `local_dump`."""
    from analysis import gazetteer

    base = Path(__file__).resolve().parent.parent
    candidates: list[Path] = [gazetteer.relation_dump_path(resolution.osm_id)]
    local = str(resolution.relation.get("local_dump") or "").strip()
    if local:
        # the catalogue names the dump relative to the repository; older entries drop the
        # `docs/reference/` prefix, so both spellings are looked at before giving up
        candidates.append(base / local)
        candidates.append(base / "docs" / "reference" / local)
    seen: set[Path] = set()
    for path in candidates:
        if path in seen:
            continue
        seen.add(path)
        if not path.is_file():
            continue
        try:
            return gazetteer.load_relation(path=path)
        except (OSError, ValueError):
            continue
    return None


def _anchor_window(table: Any) -> tuple[float, float] | None:
    """The lap distances an anchored table covers, or None when the ring is not the whole lap."""
    lo, hi = float(table.window[0]), float(table.window[1])
    if hi > lo:
        return (lo, hi)
    anchor = table.anchor or {}
    for key in ("window_m", "nordschleife_window_m"):
        pair = anchor.get(key)
        if isinstance(pair, (list, tuple)) and len(pair) == 2:
            try:
                a, b = float(pair[0]), float(pair[1])
            except (TypeError, ValueError):
                continue
            if b > a:
                return (a, b)
    return None


def _shape_from_osm(report: Mapping[str, Any], table: Any, lap_length_m: float | None,
                    track_length_m: float | None) -> tuple[Shape | None, str]:
    """The OpenStreetMap relation, placed on the lap by the corner-name table's measured anchor."""
    from analysis import gazetteer
    from core import map_view

    if table is None or not getattr(table, "available", False):
        return None, "no corner-name table is anchored for this track"
    if table.anchor_status() != "measured":
        return None, (f"the corner-name table for this track has no measured anchor "
                      f"({table.layout})")
    try:
        resolution = gazetteer.resolve(report.get("game"), report.get("track"),
                                       report.get("layout"))
    except Exception:
        resolution = None
    if resolution is None:
        return None, "no OpenStreetMap relation is catalogued for this track"
    doc = _relation_doc(resolution)
    if doc is None:
        return None, (f"the OpenStreetMap relation {resolution.osm_id} is not cached on this PC")
    try:
        ring = gazetteer.assemble(doc)
    except Exception as exc:
        return None, (f"the OpenStreetMap relation {resolution.osm_id} could not be assembled "
                      f"({type(exc).__name__})")
    if not ring.closed or len(ring.east) < 3 or ring.length_m <= 0:
        return None, f"the OpenStreetMap relation {resolution.osm_id} is not a closed ring"
    ring_length = float(table.ring_length_m) or float(ring.length_m)
    scale = float(table.scale_m) or 1.0
    shift = float(table.shift_m)
    lap = _number(lap_length_m) or _number(track_length_m) or 0.0
    whole = lap <= 0 or abs(ring_length - lap) <= max(200.0, 0.05 * lap)
    window = None if whole else _anchor_window(table)
    if not whole and window is None:
        return None, ("the OpenStreetMap ring is shorter than the lap and its anchor does not say "
                      "which part of the lap it covers")
    fractions = tuple(min(1.0, max(0.0, float(s) / ring_length)) for s in ring.s)
    track = map_view.Track(fractions=fractions,
                           x=tuple(float(value) for value in ring.east),
                           z=tuple(float(value) for value in ring.north),
                           source=f"osm:{resolution.osm_id}")
    projection = map_view.project(track, map_view.Box(0.0, 0.0, MAP_W, MAP_H), pad_px=MAP_PAD)

    def at(distance: float) -> tuple[float, float] | None:
        if window is not None and not (window[0] <= distance <= window[1]):
            return None
        arc = ((distance - shift) / scale) % ring_length
        x, y = projection.at(arc / ring_length)
        return (x, y)

    licence = str((resolution.relation or {}).get("licence") or "")
    attribution = "© OpenStreetMap contributors" + (", ODbL 1.0" if "ODbL" in licence or not licence
                                                     else "")
    label = f"OpenStreetMap relation {resolution.osm_id} ({resolution.osm_name}; {attribution})"
    note = ""
    if window is not None:
        note = (f"the relation covers {window[0]:,.0f}–{window[1]:,.0f} m of the "
                f"{lap:,.0f} m lap; the rest is not in it")
    return Shape(source="osm", label=label, note=note,
                 points=_thin(projection.polyline()), closed=True,
                 covered=(window if window is not None else (0.0, lap)), _at=at), ""


def _map_shape(report: Mapping[str, Any], chosen_trace: Any, lap_length_m: float | None,
               track_length_m: float | None) -> tuple[Shape | None, str]:
    """Pick the map source, in order, and say why when there is none."""
    lap_shape, lap_problem = _shape_from_lap(chosen_trace, lap_length_m)
    whole_lap = (lap_shape is not None
                 and (lap_length_m is None or lap_length_m <= 0
                      or (lap_shape.covered is not None
                          and (lap_shape.covered[1] - lap_shape.covered[0])
                          >= WHOLE_LAP_SHARE * lap_length_m)))
    if whole_lap:
        return lap_shape, ""
    sim_shape, sim_problem = _shape_from_simhub(track_length_m)
    if sim_shape is not None:
        return sim_shape, ""
    from analysis import names as names_mod

    try:
        table = names_mod.load(report.get("game"), report.get("track"), report.get("layout"),
                               length_hint_m=track_length_m)
    except Exception:
        table = None
    osm_shape, osm_problem = _shape_from_osm(report, table, lap_length_m, track_length_m)
    if osm_shape is not None:
        return osm_shape, ""
    if lap_shape is not None:
        return lap_shape, ""
    reasons = [part for part in (lap_problem, sim_problem, osm_problem) if part]
    return None, "; ".join(reasons) or "no map data is available for this drive"


def _place_label(text: str, x: float, y: float, boxes: list[tuple[float, float, float, float]],
                 width: float = MAP_W, height: float = MAP_H
                 ) -> tuple[float, float, float, float, float, float, float, float]:
    """Place one label near `(x, y)` without covering an earlier one; return the box and the anchor.

    Returns `(x0, y0, x1, y1, centre_x, centre_y, edge_x, edge_y)`: the label's box, its centre and
    the point on the box's edge facing the dot, where the leader line ends.
    """
    lw = 2.9 * len(text) + 1.2
    lh = 5.4
    chosen: tuple[float, float, float, float] | None = None
    for ox, oy in _LABEL_OFFSETS:
        x0 = x + ox - lw / 2.0
        y0 = y + oy - lh / 2.0
        x1, y1 = x0 + lw, y0 + lh
        if x0 < 1.0 or y0 < 1.0 or x1 > width - 1.0 or y1 > height - 1.0:
            continue
        if any(not (x1 + 0.8 < b[0] or x0 - 0.8 > b[2] or y1 + 0.8 < b[1] or y0 - 0.8 > b[3])
               for b in boxes):
            continue
        chosen = (x0, y0, x1, y1)
        break
    if chosen is None:
        ox, oy = _LABEL_OFFSETS[0]
        x0 = min(max(x + ox - lw / 2.0, 1.0), max(1.0, width - 1.0 - lw))
        y0 = min(max(y + oy - lh / 2.0, 1.0), max(1.0, height - 1.0 - lh))
        chosen = (x0, y0, x0 + lw, y0 + lh)
    x0, y0, x1, y1 = chosen
    boxes.append(chosen)
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    dx, dy = cx - x, cy - y
    t = 0.0
    if dx:
        t = max(t, 1.0 - (lw / 2.0) / abs(dx))
    if dy:
        t = max(t, 1.0 - (lh / 2.0) / abs(dy))
    t = min(1.0, max(0.0, t))
    return x0, y0, x1, y1, cx, cy, x + dx * t, y + dy * t


def _sample_paths(shape: Shape, start: float, end: float) -> list[list[tuple[float, float]]]:
    """Points along the shape between two lap distances, split where it has no position."""
    span = end - start
    if span <= 0:
        return []
    step = max(8.0, span / 40.0)
    count = max(2, int(math.ceil(span / step)) + 1)
    paths: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []
    for index in range(count):
        distance = start + span * index / (count - 1)
        point = shape.point_at(distance)
        if point is None:
            if len(current) > 1:
                paths.append(current)
            current = []
        else:
            current.append(point)
    if len(current) > 1:
        paths.append(current)
    return paths


def _path_d(paths: Sequence[Sequence[tuple[float, float]]], *, close: bool = False) -> str:
    parts: list[str] = []
    for path in paths:
        if len(path) < 2:
            continue
        head, *rest = path
        text = f"M{head[0]:.1f} {head[1]:.1f}"
        text += "".join(f"L{x:.1f} {y:.1f}" for x, y in rest)
        parts.append(text + ("Z" if close else ""))
    return "".join(parts)


def map_figure(shape: Shape | None, problem: str, corners: Sequence[Mapping[str, Any]],
               ft: Mapping[str, Any]) -> dict[str, Any]:
    """The map's SVG and its caption, with a dot and a placed number for every corner on it."""
    result: dict[str, Any] = {"source": None, "label": "", "note": problem, "svg": "",
                              "markers": [], "off_map": 0, "caption": ""}
    if shape is None:
        result["caption"] = problem or "no map data is available for this drive"
        return result
    result["source"] = shape.source
    result["label"] = shape.label
    result["note"] = shape.note

    boxes: list[tuple[float, float, float, float]] = []
    parts: list[str] = []
    base = _path_d([shape.points], close=shape.closed)
    if base:
        parts.append(f'<path class="map-line" d="{base}"/>')
    ft_paths: list[list[tuple[float, float]]] = []
    for run in ft.get("runs") or []:
        ft_paths.extend(_sample_paths(shape, float(run["from_m"]), float(run["to_m"])))
    ft_d = _path_d(ft_paths)
    if ft_d:
        parts.append(f'<path class="map-ft" d="{ft_d}"/>')

    # the start/finish tick, when the shape covers distance 0 (the OSM ring of a layout that adds a
    # grand-prix loop does not: 0 m is on the part the relation lacks)
    sf = shape.point_at(0.0)
    if sf is not None:
        ahead = shape.point_at(4.0) or shape.point_at(-4.0)
        if ahead is not None:
            dx, dy = ahead[0] - sf[0], ahead[1] - sf[1]
            norm = math.hypot(dx, dy)
            if norm > 0:
                nx, ny = -dy / norm, dx / norm
                parts.append(
                    f'<line class="map-sf" x1="{sf[0] - nx * 4.6:.1f}" y1="{sf[1] - ny * 4.6:.1f}" '
                    f'x2="{sf[0] + nx * 4.6:.1f}" y2="{sf[1] + ny * 4.6:.1f}"/>')
        x0, y0, x1, y1, cx, cy, ex, ey = _place_label("S/F", sf[0], sf[1], boxes)
        parts.append(
            f'<g class="map-label"><line class="leader" x1="{sf[0]:.1f}" y1="{sf[1]:.1f}" '
            f'x2="{ex:.1f}" y2="{ey:.1f}"/>'
            f'<rect class="cbox" x="{x0:.1f}" y="{y0:.1f}" width="{x1 - x0:.1f}" '
            f'height="{y1 - y0:.1f}" rx="1"/>'
            f'<text class="cnum" x="{cx:.1f}" y="{cy + 1.9:.1f}">S/F</text></g>')

    markers: list[dict[str, Any]] = []
    groups: list[str] = []
    for corner in corners:
        point = shape.point_at(corner.get("at_m"))
        if point is None:
            result["off_map"] += 1
            continue
        number = int(corner["number"])
        markers.append({"number": number, "x": round(point[0], 2), "y": round(point[1], 2)})
        x0, y0, x1, y1, cx, cy, ex, ey = _place_label(str(number), point[0], point[1], boxes)
        groups.append(
            f'<g class="map-label" data-corner="{number}">'
            f'<line class="leader" x1="{point[0]:.1f}" y1="{point[1]:.1f}" '
            f'x2="{ex:.1f}" y2="{ey:.1f}"/>'
            f'<circle class="cdot" cx="{point[0]:.1f}" cy="{point[1]:.1f}" r="1.5"/>'
            f'<rect class="cbox" x="{x0:.1f}" y="{y0:.1f}" width="{x1 - x0:.1f}" '
            f'height="{y1 - y0:.1f}" rx="1"/>'
            f'<text class="cnum" x="{cx:.1f}" y="{cy + 1.9:.1f}">{number}</text></g>')
    parts.extend(groups)
    result["markers"] = markers
    aria = f"track map: {shape.label}"
    result["svg"] = (f'<svg class="trackmap" viewBox="0 0 {MAP_W:.0f} {MAP_H:.0f}" role="img" '
                     f'aria-label="{_esc(aria)}">' + "".join(parts) + "</svg>")
    caption = f"map: {shape.label}"
    if shape.note:
        caption += f" — {shape.note}"
    if result["off_map"]:
        caption += (f" · {result['off_map']} corner(s) are not on this map")
    result["caption"] = caption
    return result


def _ft_bar_svg(ft: Mapping[str, Any], corners: Sequence[Mapping[str, Any]],
                length_m: float) -> str:
    """A distance bar 0..lap length: black blocks for the full-throttle stretches, ticks at corners."""
    if not length_m or length_m <= 0:
        return ""
    left, right, y = 2.0, MAP_W - 2.0, 8.0
    width = right - left

    def x_of(distance: float) -> float:
        return left + width * min(1.0, max(0.0, distance / length_m))

    parts = [f'<line class="ftaxis" x1="{left:.1f}" y1="{y:.1f}" x2="{right:.1f}" y2="{y:.1f}"/>']
    for run in ft.get("runs") or []:
        x0, x1 = x_of(float(run["from_m"])), x_of(float(run["to_m"]))
        parts.append(f'<rect class="ftblock" x="{x0:.2f}" y="{y - 4.5:.1f}" '
                     f'width="{max(0.8, x1 - x0):.2f}" height="9.0"/>')
    for corner in corners:
        at = _number(corner.get("at_m"))
        if at is None or not (0 <= at <= length_m):
            continue
        x = x_of(at)
        parts.append(f'<line class="fttick" x1="{x:.2f}" y1="{y + 5.0:.1f}" '
                     f'x2="{x:.2f}" y2="{y + 8.5:.1f}"/>')
    parts.append(f'<text class="ftend" x="{left:.1f}" y="20.5">0</text>')
    parts.append(f'<text class="ftend" x="{right:.1f}" y="20.5" text-anchor="end">'
                 f'{length_m:,.0f} m</text>')
    return (f'<svg class="ftbar" viewBox="0 0 {MAP_W:.0f} 22" role="img" '
            f'aria-label="full-throttle stretches along the lap">' + "".join(parts) + "</svg>")


# -------------------------------------------------------------------------------------- the layout
def sheet_layout(corner_count: int, ft_runs: int, *, has_map: bool = True) -> dict[str, Any]:
    """How many corner rows fit on each A4 page, and which corner indices land on which page.

    Every block's height is a constant in millimetres above; this adds them up against
    `PAGE_H_MM`, so the page count is a deterministic function of the corner count and the
    full-throttle list, and a page cannot overflow because the table is split to fit. Page 1 carries
    the header, the map, the full-throttle block and the table head; later pages repeat a short
    header and the table head.
    """
    count = max(0, int(corner_count))
    runs = max(0, int(ft_runs))
    ft_lines = math.ceil(runs / FT_PER_LINE) if runs else 0
    ft_mm = FT_HEAD_MM + FT_BAR_MM + ft_lines * FT_LINE_MM + FT_RULE_MM
    map_mm = MAP_MM + CAPTION_MM if has_map else NO_MAP_MM
    first_room = PAGE_H_MM - HEADER_MM - map_mm - ft_mm - TABLE_HEAD_MM
    first_rows = max(1, int(first_room // ROW_MM))
    next_room = PAGE_H_MM - CONTINUED_HEAD_MM - TABLE_HEAD_MM
    next_rows = max(1, int(next_room // ROW_MM))
    pages: list[list[int]] = []
    remaining = list(range(count))
    take = min(len(remaining), first_rows)
    pages.append(remaining[:take])
    remaining = remaining[take:]
    while remaining:
        take = min(len(remaining), next_rows)
        pages.append(remaining[:take])
        remaining = remaining[take:]
    if not pages:
        pages = [[]]
    return {
        "pages": pages,
        "page_count": len(pages),
        "ft_lines": ft_lines,
        "ft_mm": round(ft_mm, 2),
        "first_rows": first_rows,
        "next_rows": next_rows,
        "first_page_mm": round(HEADER_MM + map_mm + ft_mm + TABLE_HEAD_MM
                               + len(pages[0]) * ROW_MM, 2),
        "next_page_mm": round(CONTINUED_HEAD_MM + TABLE_HEAD_MM
                              + (len(pages[1]) if len(pages) > 1 else 0) * ROW_MM, 2),
    }


# ------------------------------------------------------------------------------------- the data
def sheet_data(folder: str | Path, report: Mapping[str, Any] | None = None,
               lap: int | None = None) -> dict[str, Any]:
    """Everything the sheet prints, measured from one drive and one chosen lap."""
    folder = Path(folder)
    if report is None:
        from analysis.report import page_report

        report = page_report(folder)
    row = choose_lap(report, lap)
    number = int(row["number"])

    from analysis import timeloss
    from core.session import lap_length_m

    meta = timeloss.read_meta(folder)
    lap_length = lap_length_m(meta) or None
    track_length = _number(meta.get("track_length_m"))
    reference_number = report.get("reference_lap")
    wanted = [number]
    if reference_number is not None and int(reference_number) != number:
        wanted.append(int(reference_number))
    chart = timeloss.load_chart_laps(folder, wanted)
    by_number = {trace.number: trace for trace in chart.traces}
    trace = by_number.get(number)
    if trace is None:
        raise SheetError(f"lap {number} has no lap file this app can read")
    reference_trace = by_number.get(int(reference_number)) if reference_number is not None else None
    if reference_trace is None:
        reference_trace = trace

    corners, corner_notes = measure_corners(report, trace, reference_trace)
    ft = full_throttle(trace, lap_length)
    shape, map_problem = _map_shape(report, trace, lap_length, track_length)
    map_data = map_figure(shape, map_problem, corners, ft)

    from analysis.report import best_lap_number

    best_number = best_lap_number(dict(report))
    best_row = next((item for item in list(report.get("laps") or [])
                     if item.get("number") == best_number), None)

    notes: list[str] = []
    missing = trace.missing()
    friendly: list[str] = []
    for channel in missing:
        if channel in ("x_m", "z_m"):
            name = "positions"
        else:
            name = channel
        if name not in friendly:
            friendly.append(name)
    # the map says it itself when positions are the reason; other channels belong here
    empty_channels = [name for name in friendly if name != "positions"]
    if empty_channels:
        notes.append("this lap's recording has no " + ", ".join(empty_channels)
                     + " channel — those cells are empty")
    if not corners:
        if report.get("updating"):
            notes.append("the drive's analysis is being prepared; this sheet has no corner table "
                         "yet — open it again in a moment")
        for note in list(report.get("notes") or [])[:2]:
            text = str(note)
            if text not in notes:
                notes.append(text)
    elif isinstance(report.get("corner_names"), dict) and not report["corner_names"].get("available"):
        reason = report["corner_names"].get("reason")
        if reason:
            notes.append(f"corner names: {reason}")
    notes.extend(corner_notes)

    layout = sheet_layout(len(corners), len(ft.get("runs") or []), has_map=bool(map_data["svg"]))
    return {
        "session_id": folder.name,
        "game": report.get("game"),
        "track": report.get("track"),
        "layout": report.get("layout"),
        "car": report.get("car"),
        "date_utc": report.get("date_utc"),
        "track_length_m": track_length,
        "lap_length_m": lap_length,
        "lap": {
            "number": number,
            "time_s": _number(row.get("time_s")),
            "valid": bool(row.get("valid")),
            "type": row.get("type"),
            "best": bool(best_number is not None and int(best_number) == number),
            "validity_text": row.get("validity_text") or row.get("reason_label") or row.get("why_not"),
            "reference": bool(reference_number is not None and int(reference_number) == number),
        },
        "best": (None if best_row is None else
                 {"number": int(best_row.get("number") or 0), "time_s": _number(best_row.get("time_s"))}),
        "reference_lap": None if reference_number is None else int(reference_number),
        "corners": corners,
        "full_throttle": ft,
        "map": map_data,
        "notes": notes,
        "pagination": layout,
    }


# ------------------------------------------------------------------------------------- the page
_CSS = """
:root { --bg: #fff; --fg: #1d1d1f; --muted: #6b6b70; --border: #d8d8de; --panel: #fff;
        --map-line: #b8b8c0; --leader: #8a8a90; --sel: #1d4ed8; }
html.theme-grey { --bg: #f2f2f4; --fg: #1d1d1f; --muted: #5c5c62; --border: #cfcfd6;
        --panel: #fbfbfc; --map-line: #a8a8b2; --leader: #70707a; --sel: #1d4ed8; }
html.theme-dark { --bg: #16171a; --fg: #e8e8ec; --muted: #a0a0aa; --border: #33343a;
        --panel: #1f2024; --map-line: #4a4b53; --leader: #9a9aa4; --sel: #7aa2ff; }
* { box-sizing: content-box; }
html, body { margin: 0; padding: 0; background: var(--bg); color: var(--fg); }
body { font: 10pt/1.32 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
.tools { display: flex; align-items: center; gap: .6rem; max-width: 208mm; margin: 10mm auto 0;
         font-size: .85rem; color: var(--muted); }
.tools .grow { flex: 1; }
.tools a { color: var(--sel); text-decoration: none; }
.tools button { font: inherit; font-size: .82rem; padding: .2rem .6rem; border: 1px solid var(--border);
                border-radius: 6px; background: var(--panel); color: var(--fg); cursor: pointer; }
.themes { display: flex; gap: .35rem; }
.themes button { width: 1.1rem; height: 1.1rem; padding: 0; border-radius: 3px; border: 1px solid var(--muted); }
.themes button.on { outline: 2px solid var(--sel); outline-offset: 1px; }
.themes button.t-white { background: #fff; }
.themes button.t-grey { background: #d9d9de; }
.themes button.t-dark { background: #16171a; }
.sheet-page { width: 190mm; height: 277mm; padding: 10mm; margin: 6mm auto; background: var(--panel);
              color: var(--fg); border: 1px solid var(--border); box-shadow: 0 2px 12px rgba(0,0,0,.12);
              position: relative; }
.sheet-page h1 { font-size: 15pt; line-height: 1.15; margin: 0; }
.sheet-page h2 { font-size: 9.5pt; margin: 0; display: inline; }
.sheet-head { border-bottom: .35mm solid var(--fg); padding-bottom: 1.2mm; margin-bottom: 1.6mm; }
.sheet-head .row1 { display: flex; align-items: baseline; gap: .6rem; }
.sheet-head .pageno { margin-left: auto; font-size: 8pt; color: var(--muted); }
.sheet-sub { margin: .35rem 0 0; font-size: 8.5pt; color: var(--muted); }
.sheet-notes { margin: .3rem 0 0; font-size: 7.2pt; color: var(--muted); line-height: 1.25; }
.sheet-cont { display: flex; align-items: baseline; gap: .6rem; font-size: 8.5pt;
              color: var(--muted); border-bottom: .25mm solid var(--border); padding-bottom: .8mm;
              margin-bottom: 1.2mm; }
.sheet-cont .pageno { margin-left: auto; }
.mapblock { margin: 0; height: 109mm; }
.trackmap { width: 100%; height: 100mm; display: block; }
.trackmap .map-line { fill: none; stroke: var(--map-line); stroke-width: 1.4;
                      stroke-linejoin: round; stroke-linecap: round; }
.trackmap .map-ft { fill: none; stroke: var(--fg); stroke-width: 2.4;
                    stroke-linejoin: round; stroke-linecap: round; }
.trackmap .map-sf { stroke: var(--fg); stroke-width: 1.1; }
.trackmap .leader { stroke: var(--leader); stroke-width: .45; }
.trackmap .cdot { fill: var(--fg); }
.trackmap .cbox { fill: var(--panel); }
.trackmap .cnum { fill: var(--fg); font-size: 5.4px; font-weight: 600; text-anchor: middle; }
.sheet-caption { margin: .6mm 0 0; font-size: 7.2pt; color: var(--muted); line-height: 1.25; }
.nomap { height: 14mm; font-size: 8pt; color: var(--muted); }
.nomap b { color: var(--fg); }
.ftblock { margin: 0; }
.fthead { display: flex; align-items: baseline; gap: .5rem; font-size: 7.4pt; color: var(--muted); }
.fthead h2 { color: var(--fg); }
.ftbar { width: 100%; height: 7mm; display: block; }
.ftbar .ftaxis { stroke: var(--muted); stroke-width: .6; }
.ftbar .ftblock { fill: var(--fg); }
.ftbar .fttick { stroke: var(--leader); stroke-width: .5; }
.ftbar .ftend { fill: var(--muted); font-size: 5.6px; }
.ftlist { margin: 0; font-size: 7.4pt; line-height: 1.28; color: var(--fg); }
.ftrule { margin: 0; font-size: 7.2pt; line-height: 1.28; color: var(--muted); }
table.corners { width: 100%; border-collapse: collapse; table-layout: fixed; margin-top: .4mm; }
table.corners th { text-align: left; font-size: 7.6pt; font-weight: 600; color: var(--muted);
                   border-bottom: .3mm solid var(--fg); padding: 0 1mm .4mm; height: 4.6mm; }
table.corners td { font-size: 8.2pt; height: 5.2mm; padding: 0 1mm; border-bottom: .15mm solid var(--border);
                   vertical-align: middle; white-space: nowrap; }
table.corners td.num { text-align: right; font-variant-numeric: tabular-nums; }
table.corners td.name { font-weight: 600; }
table.corners td.name .muted { font-weight: 400; font-size: 7.2pt; }
table.corners th.num { text-align: right; }
.continued-note { font-size: 7.4pt; color: var(--muted); margin: 1mm 0 0; }
a { color: var(--sel); }
@media print {
  @page { size: A4 portrait; margin: 10mm; }
  html, body { background: #fff !important; color: #000 !important; }
  :root, html.theme-grey, html.theme-dark { --bg: #fff; --fg: #000; --muted: #333; --border: #999;
      --panel: #fff; --map-line: #777; --leader: #555; --sel: #000; }
  .screen-only { display: none !important; }
  .sheet-page { width: 190mm; height: 277mm; padding: 0; margin: 0; border: none; box-shadow: none;
                break-after: page; page-break-after: always; }
  .sheet-page:last-of-type { break-after: auto; page-break-after: auto; }
  a { color: #000; text-decoration: none; }
}
"""

_THEME_HEAD = (
    "<script>try { document.documentElement.className = 'theme-' + "
    "(localStorage.getItem('simcoach.theme') || 'white'); } catch (error) {}</script>"
)

_THEME_SCRIPT = """
(function () {
  var key = 'simcoach.theme';
  var buttons = Array.prototype.slice.call(document.querySelectorAll('.themes button'));
  function mark(mode) {
    for (var i = 0; i < buttons.length; i += 1) {
      buttons[i].classList.toggle('on', buttons[i].getAttribute('data-theme') === mode);
    }
  }
  var current = 'white';
  try { current = localStorage.getItem(key) || 'white'; } catch (error) { current = 'white'; }
  document.documentElement.className = 'theme-' + current;
  mark(current);
  buttons.forEach(function (button) {
    button.addEventListener('click', function () {
      current = button.getAttribute('data-theme');
      document.documentElement.className = 'theme-' + current;
      try { localStorage.setItem(key, current); } catch (error) { /* storage refused */ }
      mark(current);
    });
  });
  var printButton = document.getElementById('printsheet');
  if (printButton) {
    printButton.addEventListener('click', function () { window.print(); });
  }
})();
"""


def _document(title: str, body: str, script: str = "") -> str:
    return (
        "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{_esc(title)}</title>{_THEME_HEAD}"
        f"<style>{_CSS}</style></head><body>{body}"
        + (f"<script>{script}</script>" if script else "")
        + "</body></html>"
    )


def _tools(data: Mapping[str, Any]) -> str:
    session = quote(str(data["session_id"]), safe="")
    return (
        "<div class=\"tools screen-only\">"
        f"<a href=\"/session/{session}?tab=report&amp;lap={int(data['lap']['number'])}\">&larr; back to the drive</a>"
        "<span class=\"grow\"></span>"
        "<span class=\"themes\" role=\"group\" aria-label=\"colour mode\">"
        "<button type=\"button\" class=\"t-white\" data-theme=\"white\" title=\"white\"></button>"
        "<button type=\"button\" class=\"t-grey\" data-theme=\"grey\" title=\"light grey\"></button>"
        "<button type=\"button\" class=\"t-dark\" data-theme=\"dark\" title=\"dark\"></button></span>"
        "<button type=\"button\" id=\"printsheet\">Print</button></div>"
    )


def _header(data: Mapping[str, Any], page: int, pages: int) -> str:
    lap = data["lap"]
    title = f"{data.get('track') or 'session'} {data.get('layout') or ''}".strip()
    star = " ★ best" if lap.get("best") else ""
    parts = [f"{data.get('car') or '?'}", _pretty_date(data.get("date_utc")),
             f"lap {lap['number']}{star} · {_clock(lap.get('time_s'))}"]
    if not lap.get("valid"):
        why = str(lap.get("validity_text") or "the game did not accept it")
        parts.append(f"invalid — {why}")
    best = data.get("best")
    if best and int(best.get("number") or 0) != int(lap["number"]):
        parts.append(f"best lap {best['number']} · {_clock(best.get('time_s'))}")
    length = _number(data.get("track_length_m"))
    if length:
        parts.append(f"{length:,.0f} m")
    notes = " · ".join(str(note) for note in data.get("notes") or [])
    note_html = f"<p class=\"sheet-notes\">{_esc(notes)}</p>" if notes else ""
    return (
        "<header class=\"sheet-head\">"
        f"<div class=\"row1\"><h1>Track sheet — {_esc(title)}</h1>"
        f"<span class=\"pageno\">page {page} of {pages}</span></div>"
        f"<p class=\"sheet-sub\">{_esc(' · '.join(parts))}</p>{note_html}</header>"
    )


def _continued_head(data: Mapping[str, Any], page: int, pages: int) -> str:
    title = f"{data.get('track') or 'session'} {data.get('layout') or ''}".strip()
    return (
        "<div class=\"sheet-cont\">"
        f"<span>Track sheet — {_esc(title)} · lap {int(data['lap']['number'])}</span>"
        f"<span class=\"pageno\">page {page} of {pages}</span></div>"
    )


def _map_block(data: Mapping[str, Any]) -> str:
    map_data = data["map"]
    if not map_data.get("svg"):
        sentence = str(map_data.get("caption") or "")
        sentence = sentence[:1].upper() + sentence[1:]
        return f"<div class=\"nomap\"><b>No map.</b> {_esc(sentence)}</div>"
    return (f"<figure class=\"mapblock\">{map_data['svg']}"
            f"<figcaption class=\"sheet-caption\">{_esc(map_data.get('caption') or '')}"
            f"</figcaption></figure>")


def _ft_block(data: Mapping[str, Any]) -> str:
    ft = data["full_throttle"]
    runs = ft.get("runs") or []
    if not ft.get("available"):
        head = _esc(str(ft.get("reason") or "no throttle data"))
        return (f"<section class=\"ftblock\"><div class=\"fthead\"><h2>Full throttle</h2>"
                f"<span>{head}</span></div></section>")
    short = int(ft.get("short_bursts") or 0)
    if runs:
        share = ft.get("share")
        summary = (f"{len(runs)} stretch{'es' if len(runs) != 1 else ''}, "
                   f"{float(ft.get('total_m') or 0):,.0f} m"
                   + (f" ({float(share) * 100:.0f} % of the lap)" if share is not None else ""))
        items = " · ".join(f"{float(run['from_m']):,.0f}–{float(run['to_m']):,.0f}" for run in runs)
        listing = f"<p class=\"ftlist\">{_esc(items)}</p>"
    else:
        summary = f"no stretch of {MIN_RUN_M:.0f} m or more at full throttle"
        listing = ""
    length = _number(data.get("lap_length_m")) or _number(data.get("track_length_m")) or 0.0
    bar = _ft_bar_svg(ft, data.get("corners") or [], length)
    rule = str(ft.get("rule") or "")
    if short:
        rule += (f"; {short} shorter burst{'s' if short != 1 else ''} under {MIN_RUN_M:.0f} m not "
                 f"listed")
    notes = " · ".join(str(note) for note in ft.get("notes") or [])
    if notes:
        rule += f" · {notes}"
    rule_html = f"<p class=\"ftrule\">{_esc(rule)}</p>" if rule else ""
    return (
        "<section class=\"ftblock\">"
        f"<div class=\"fthead\"><h2>Full throttle</h2><span>{_esc(summary)}</span></div>"
        f"{bar}{listing}{rule_html}</section>"
    )


def _corner_table(rows: Sequence[Mapping[str, Any]]) -> str:
    if not rows:
        return "<p class=\"continued-note\">No corner table on this sheet.</p>"
    body: list[str] = []
    for row in rows:
        brake = row.get("brake_point_m")
        gear = row.get("gear")
        speed = row.get("min_speed_kmh")
        body.append(
            "<tr>"
            f"<td class=\"num\">{int(row['number'])}</td>"
            f"<td class=\"name\">{_esc(row.get('label') or '')}</td>"
            f"<td class=\"num\">{_metres(row.get('at_m'))}</td>"
            f"<td class=\"num\">{_metres(brake)}</td>"
            f"<td class=\"num\">{'—' if gear is None else int(gear)}</td>"
            f"<td class=\"num\">{'—' if speed is None else f'{float(speed):.1f}'}</td>"
            "</tr>")
    return (
        "<table class=\"corners\">"
        "<colgroup><col style=\"width:8mm\"><col><col style=\"width:17mm\">"
        "<col style=\"width:19mm\"><col style=\"width:13mm\"><col style=\"width:20mm\"></colgroup>"
        "<thead><tr><th class=\"num\">#</th><th>Corner</th><th class=\"num\">at m</th>"
        "<th class=\"num\">brake m</th><th class=\"num\">gear</th>"
        "<th class=\"num\">min km/h</th></tr></thead>"
        "<tbody>" + "".join(body) + "</tbody></table>"
    )


def sheet_html(data: Mapping[str, Any]) -> str:
    """The whole document: one `.sheet-page` section per page of the computed layout."""
    layout = data["pagination"]
    pages: list[list[int]] = layout["pages"]
    total = len(pages)
    corners = data.get("corners") or []
    sections: list[str] = []
    for index, chunk in enumerate(pages, start=1):
        if index == 1:
            head = _header(data, 1, total)
            body = _map_block(data) + _ft_block(data)
        else:
            head = _continued_head(data, index, total)
            body = ""
        rows = [corners[position] for position in chunk if position < len(corners)]
        sections.append(f"<section class=\"sheet-page\" data-page=\"{index}\">{head}{body}"
                        f"{_corner_table(rows)}</section>")
    title = (f"Track sheet — {data.get('track') or 'session'} {data.get('layout') or ''} · "
             f"lap {int(data['lap']['number'])}")
    return _document(title, _tools(data) + "<main>" + "".join(sections) + "</main>", _THEME_SCRIPT)


def refusal_page(session_id: str, sentence: str) -> str:
    """The page a request for a sheet that cannot be made gets: the sentence, and the way back."""
    session = quote(str(session_id), safe="")
    body = (
        "<main><section class=\"sheet-page\"><header class=\"sheet-head\"><h1>No track sheet</h1>"
        "</header>"
        f"<p>{_esc(sentence)}</p>"
        f"<p><a href=\"/session/{session}?tab=report\">&larr; back to the drive</a></p>"
        "</section></main>")
    return _document("Track sheet — Sim Coach", body)


def sheet_page(folder: str | Path, report: Mapping[str, Any] | None = None,
               lap: int | None = None) -> str:
    """The sheet document for one drive and lap; raises `SheetError` when it cannot be made."""
    return sheet_html(sheet_data(folder, report=report, lap=lap))
