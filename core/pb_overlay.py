"""The all-time best lap as **one more lap** the Graphs and Lines tabs can draw (G33 (g) and (h)).

The driver compares laps inside one drive; the lap to beat is often in an earlier drive, and
`laps.pb` answers which lap that is. This module takes that answer and the payloads a tab has
already built for the current drive, and returns the same payloads **with the PB added as one more
lap** — flagged `"pb": true`, labelled by the caller (`"PB, 1 Dec"`) — so that when the driver has
decided where the PB is shown, the page needs only to pass the PB in:

    pb = laps.pb.personal_best(folder)
    payloads = core.pb_overlay.with_pb(report, pb, folder, series=series, geometry=geometry,
                                       replay=replay, label="PB, 1 Dec")

What the PB lap carries, and where it comes from:

* **its own measurements, read by the same code as the current laps.** `analysis.charts.lines()` and
  `analysis.charts.replay_times()` are called on the PB's folder at the PB's lap number — both work
  on any folder and lap (checked first: `analysis.charts._load` takes a folder and a list of lap
  numbers, so a lap of another drive is measured exactly like a lap of this one). The distance-axis
  entry is built from `analysis.timeloss.load_chart_laps()` with the very helpers
  `analysis.charts.distance_series()` uses (`_grid`, `_channel_at`), so the PB's samples are its own
  rows decimated and rounded by the same rule; a test pins that equality against
  `distance_series()`'s own output for the same folder and lap.
* **its `delta_s` against the current drive's reference**, by `analysis.charts._delta()` — the one
  function the current laps' `delta_s` comes from — so the time-gap line of the PB is on the same
  clock as theirs. (The current reference's clock is not in the payload, only its zeros, so the
  current drive's folder is an argument: `with_pb()` takes it once.)
* **its `offset_m` against the current drive's reference line**, by the same `_lateral()` rule
  `charts.lines()` uses, so the Lines tab's hover reads the same frame for the PB as for the laps it
  is drawn against. A test pins that the offsets of a lap of the *current* drive come out equal to
  `charts.lines()`'s own.
* **a SimHub copy with no x/z**: the Lines tab draws from `native_folder` — the drive's native
  window — and the payload names the folder it read (`"line_folder"`), because a SimHub recording
  carries no positions (B7) and the ghost replay must walk a line that exists. The replay's clock is
  read from that same folder, so the dot is on the drawn line at the second the car was there.
* **conditions**: when the PB was quickest in other conditions (`same_conditions` false) the entry
  and the payload's `"pb"` block say so; the page is then able to label it, and nothing here pretends
  the two laps are comparable weather.
* **one drive, drawn once**: a PB that is a lap of the drive on screen and is already in the payload
  is not added a second time (the payload is returned as it was — two entries would draw the line
  twice and give the replay two dots on one lap).

What this module deliberately does **not** do: it renders nothing and it changes no page. No page
imports it, so every page is byte for byte what it was (`tests/test_g33_pb_lap.py` pins that the
caller that passes no PB gets the identical object back, and that `core/serve.py` never mentions this
module). Adding the PB to a tab is the driver's placement decision; the payload already carries
everything the four places that key a lap by its `number` need in order to branch on the flag
(listed just below, and in the test module's docstring):

* `serve_tabs.lap_legend()` must print the caller's `label` and the entry's own `time_s` for a
  flagged lap, not `report["laps"]`'s row for that number;
* `serve_tabs._line_marks()` must not take the PB's corner marks from this drive's report (they are
  another drive's corners) — the entry is flagged, so the page can leave them empty or read the
  PB's own report;
* `serve_tabs._replay_panel()` keys its dots and its ★ by number, and its `seen_numbers` keeps the
  first entry of a number: a flagged lap must keep its own colour, must never be mistaken for this
  drive's `reference`/`best`, and on a bridge drive it is the flagged entry that must be driven;
* the Lines tab's hover readout compares `lap.number` with `LINES.reference`/`LINES.best`; the same
  branch applies.

The one number that can collide is the lap's own: a PB taken from another drive may be that drive's
lap 3 while this drive also has a lap 3 on screen. The entry keeps its true `"number"` (the page is
told "PB, 1 Dec", not "lap 3") and carries `"key"` — `pb:<session>:<lap>` — a value that is unique
per payload for exactly this.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from analysis import charts, timeloss
from laps.pb import PersonalBest

#: The key every payload gets when a PB was added, and the flag on the lap entry itself.
PB_KEY = "pb"


def _same_folder(left: str | Path | None, right: str | Path | None) -> bool:
    """Two paths naming the same folder. Never raises: an unreadable path is simply not the same."""
    if left is None or right is None:
        return False
    try:
        return Path(left).resolve() == Path(right).resolve()
    except OSError:
        return False


def _key(pb: PersonalBest) -> str:
    """A value unique within one payload: `pb:<session id>:<lap>`."""
    return f"pb:{pb.session_id}:{pb.lap}"


def _label(pb: PersonalBest, label: str | None) -> str:
    """What the page prints for this lap — the caller's words, else `laps.pb`'s own label."""
    return str(label) if label else pb.label()


def _has_xy(entry: dict | None) -> bool:
    """Does this lap carry a position at all? A bridge recording carries none (B7)."""
    return any(value is not None for value in (entry or {}).get("x_m") or [])


def _already_drawn(payload: dict | None, pb: PersonalBest | None, folder: str | Path | None, *,
                   usable: str | None = None) -> bool:
    """Is this very lap already in the payload **and already drawn there**?

    A PB driven in the drive on screen is normally a lap of it, and if that lap is in the payload it
    is already drawn: adding it again would draw the line twice and give the replay two dots on one
    lap. `folder` is the current drive's folder; without it, nothing is assumed.

    `usable` narrows what "drawn" means, and it matters on a drive recorded through the bridge. Such
    a lap is in the payload — the driver ticked it — with no positions at all (B7), while the native
    window of the same drive has the line. Then the PB is not *drawn* yet: `usable="positions"` lets
    the native copy stand in for the lap, which is the whole point of `native_folder`. The page then has the same lap twice — once
    as the bridge recorded it and once as the PB draws it — and the flag says which is which; the
    placement step has to prefer the flagged entry for the map and the replay (see the module
    docstring: `_replay_panel`'s `seen_numbers` keeps the first today).
    """
    if pb is None or not _same_folder(folder, pb.folder):
        return False
    for entry in (payload or {}).get("laps") or []:
        if not isinstance(entry, dict) or entry.get("number") != pb.lap:
            continue
        if usable == "positions" and not _has_xy(entry):
            continue
        return True
    return False


def _meta(pb: PersonalBest, label: str, *, folder: str | Path | None, added: bool,
          line_folder: str | Path | None = None, reason: str | None = None,
          **extra: Any) -> dict[str, Any]:
    """The payload's own account of the PB: `PersonalBest.as_dict()` plus where it was read.

    `added` is false when nothing was drawn and `reason` says why in words the page can print —
    a lap that has gone from disk, a recording with no x/z, a native copy without that lap number.
    """
    meta = dict(pb.as_dict())
    meta.update({"label": label, "key": _key(pb),
                 "folder": None if folder is None else str(folder),
                 "line_folder": None if line_folder is None else str(line_folder),
                 "added": bool(added), "reason": reason})
    meta.update(extra)
    return meta


def _traces(folder: str | Path, numbers: list[int]) -> tuple[dict[int, Any], Any]:
    """`{number: trace}` and the folder's reference lap, parsed once, from `timeloss`'s cache."""
    loaded = timeloss.load_chart_laps(folder, numbers)
    return {trace.number: trace for trace in loaded.traces}, loaded.reference


# --------------------------------------------------------------------------------------- the graphs
def _series_entry(pb: PersonalBest, label: str, folder: str | Path,
                  reference_number: int | None) -> dict[str, Any] | None:
    """One `distance_series()` lap for the PB: its own samples, its delta against `reference_number`.

    The channels are the ones `distance_series()` publishes, decimated on the lap's own grid by
    `charts._grid` and read by `charts._channel_at` — the same two calls `distance_series()` makes,
    so this entry is that function's own entry with one field rebuilt.
    """
    traces, _reference = _traces(pb.folder, [pb.lap])
    trace = traces.get(int(pb.lap))
    if trace is None:                         # the lap is gone from disk since the PB was answered
        return None
    reference = None
    if reference_number is not None:
        here, _ = _traces(folder, [int(reference_number)])
        reference = here.get(int(reference_number))
    grid = charts._grid(trace)
    return {
        "number": pb.lap,
        "distance_m": [round(d, 1) for d in grid],
        "delta_s": charts._delta(trace, reference, grid),
        "channels": {name: charts._channel_at(trace, name, grid) for name in charts.CHANNELS},
        PB_KEY: True,
        "key": _key(pb),
        "label": label,
        "session_id": pb.session_id,
        "folder": str(pb.folder),
        "time_s": pb.time_s,
        "date_utc": pb.date_utc,
        "same_conditions": pb.same_conditions,
    }


def with_pb_series(series: dict, pb: PersonalBest | None, folder: str | Path | None = None, *,
                   label: str | None = None) -> dict:
    """The Graphs payload with the PB added as one more distance-axis lap.

    `folder` is the drive the payload was built for: the PB's `delta_s` is measured against **its**
    reference lap (`series["reference"]`), which is what the time-gap chart draws the other laps
    against. With `pb=None` the payload itself is returned, untouched — that is the promise that
    makes this safe to call from a page before the driver has decided anything.
    """
    if pb is None:
        return series
    if folder is None:
        raise ValueError("with_pb_series needs the current drive's folder: the PB's delta_s is "
                         "measured against that drive's reference lap")
    if _already_drawn(series, pb, folder):
        return series
    text = _label(pb, label)
    entry = _series_entry(pb, text, folder, series.get("reference"))
    if entry is None:
        out = dict(series)
        out[PB_KEY] = _meta(pb, text, folder=pb.folder, added=False,
                            reason=f"the PB's lap {pb.lap} is no longer in {pb.folder.name}")
        return out
    out = dict(series)
    out["laps"] = list(series.get("laps") or []) + [entry]
    out[PB_KEY] = _meta(pb, text, folder=pb.folder, added=True,
                        delta_reference=series.get("reference"))
    return out


# ----------------------------------------------------------------------------------------- the line
def _line_entry(folder: str | Path, pb: PersonalBest, label: str,
                offset_from: str | Path | None) -> dict[str, Any] | None:
    """One `lines()` lap for the PB read from `folder`, its `offset_m` against `offset_from`'s line.

    The drawn numbers are `charts.lines()`'s own for that folder and lap number — x/z, distance and
    the offset against that folder's reference. When the caller has its own reference line
    (`offset_from`), the offset is measured again from that line, because "1.2 m outside" has to mean
    the line the driver is hovering against and not the PB's own drive's best lap.
    """
    payload = charts.lines(folder, [pb.lap])
    row = next((entry for entry in payload.get("laps") or []
                if entry.get("number") == pb.lap), None)
    if row is None:                                  # that folder has no such lap number
        return None
    entry = dict(row)
    entry.update({PB_KEY: True, "key": _key(pb), "label": label, "session_id": pb.session_id,
                  "folder": str(folder), "time_s": pb.time_s, "date_utc": pb.date_utc,
                  "same_conditions": pb.same_conditions})
    if offset_from is None or _same_folder(offset_from, folder):
        # `charts.lines()` has already measured this lap against its own folder's reference line —
        # which *is* the caller's when the two folders are one — so those numbers are the answer and
        # measuring them again would be 1500 interpolations for a value that cannot differ.
        entry["offset_from"] = str(folder)
        return entry
    traces, _reference = _traces(folder, [pb.lap])
    trace = traces.get(int(pb.lap))
    entry["offset_m"] = ([None] * len(entry.get("distance_m") or []) if trace is None
                         else _offsets_against(offset_from, trace))
    entry["offset_from"] = str(offset_from)
    return entry


def _offsets_against(reference_folder: str | Path, trace) -> list[float | None]:
    """`trace`'s lateral offset from another folder's reference line, by `charts.lines()`'s rule.

    The very helpers `analysis.charts.lines()` measures its own laps with — the lap's x/z on its own
    grid (`_grid`, `_channel_at`), the reference's x/z and the heading along it, and `_lateral()` — so
    the PB's line is compared with the current drive's reference line in the frame the page already
    hovers in, and a test pins that this reproduces `charts.lines()`'s own `offset_m` to the
    hundredth of a metre. `None` where either line has no position at that distance (D1).
    """
    own = charts._grid(trace)
    xs = charts._channel_at(trace, "x_m", own)
    zs = charts._channel_at(trace, "z_m", own)
    _traces_of_reference, reference = _traces(reference_folder, [])
    if reference is None:
        return [None] * len(own)
    grid = charts._grid(reference)
    ref_x = charts._channel_at(reference, "x_m", grid)
    ref_z = charts._channel_at(reference, "z_m", grid)
    if not any(v is not None for v in ref_x) or not any(v is not None for v in ref_z):
        # B7: the drive on screen was recorded through SimHub and carries no line at all. There is
        # no reference line to be "N m outside" of, so there is no number — never the 0 the heading
        # below would fall back to (which measured the offset from the world origin).
        return [None] * len(own)
    heading = []
    for index in range(len(grid)):
        a = max(0, index - 1)
        b = min(len(grid) - 1, index + 1)
        dx = (ref_x[b] or 0.0) - (ref_x[a] or 0.0)
        dz = (ref_z[b] or 0.0) - (ref_z[a] or 0.0)
        heading.append(math.atan2(dz, dx))
    out: list[float | None] = []
    for distance, x, z in zip(own, xs, zs):
        out.append(round(charts._lateral(ref_x, ref_z, grid, heading, distance, x, z), 2)
                   if x is not None and z is not None else None)
    return out


def _line_folder(pb: PersonalBest) -> tuple[Path, bool]:
    """The folder the drawn line and the replay clock come from, and whether it is the native copy.

    A SimHub recording carries no x/z (B7), so a PB whose own copy was recorded through the bridge is
    drawn from the native window of the same drive — the folder `laps.pb` carried for exactly this.
    """
    native = pb.native_folder
    if native is not None and not _same_folder(native, pb.folder):
        return Path(native), True
    return Path(pb.folder), False


def with_pb_line(geometry: dict, pb: PersonalBest | None, folder: str | Path | None = None, *,
                 label: str | None = None, line_folder: str | Path | None = None) -> dict:
    """The Lines payload with the PB's line added as one more lap.

    The line is the PB's own x/z, read from its own folder — or from `native_folder` when the PB is
    a SimHub copy, and the payload then names the folder it read (`"pb": {"line_folder": ...}`).
    `offset_m` is measured against `folder`'s reference line, so the hover reads the PB in the same
    metres as every other line; without `folder` the offset is left unmeasured (`None`, never a zero)
    rather than borrowed from the PB's own drive. `line_folder` lets a caller that already resolved
    the folder (as `with_pb()` does) hand the same answer down, so the line and the replay's clock
    cannot come from two different folders.
    """
    if pb is None:
        return geometry
    if _already_drawn(geometry, pb, folder, usable="positions"):
        return geometry
    text = _label(pb, label)
    read = _line_folder(pb)[0] if line_folder is None else Path(line_folder)
    native = not _same_folder(read, pb.folder)
    entry = _line_entry(read, pb, text, offset_from=folder)
    reason = None
    if entry is None:
        reason = f"the {'native copy' if native else 'recording'} has no lap {pb.lap} to draw"
    elif not _has_xy(entry):
        reason = "the recording carries no x/z, so there is no line to draw"
        entry = None
    if entry is None:
        out = dict(geometry)
        out[PB_KEY] = _meta(pb, text, folder=pb.folder, added=False, line_folder=read,
                            reason=reason)
        return out
    out = dict(geometry)
    out["laps"] = list(geometry.get("laps") or []) + [entry]
    out[PB_KEY] = _meta(pb, text, folder=pb.folder, added=True, line_folder=read,
                        from_native=native, offset_from=None if folder is None else str(folder))
    return out


# --------------------------------------------------------------------------------------- the replay
def with_pb_replay(replay: dict, pb: PersonalBest | None, folder: str | Path | None = None, *,
                   label: str | None = None, line_folder: str | Path | None = None) -> dict:
    """The ghost replay's clocks with the PB's added, so the PB can be driven as one more dot.

    The clock is `charts.replay_times()` on the folder the line is drawn from — the PB's own folder,
    or its native copy for a SimHub lap (B7) — so `t_s` has one entry per point of that same `x_m`
    and the dot sits on the drawn line. A lap whose clock is missing or not increasing is left out
    with a reason, exactly as `replay_times()` leaves it out, and nothing is invented (D1).
    """
    if pb is None:
        return replay
    text = _label(pb, label)
    read = _line_folder(pb)[0] if line_folder is None else Path(line_folder)
    native = not _same_folder(read, pb.folder)
    if not native and _already_drawn(replay, pb, folder):
        # this drive's own lap, on this drive's own clock: there is nothing to add (and a second dot
        # on one lap is exactly what L16 fixed)
        return replay
    payload = charts.replay_times(read, [pb.lap])
    row = next((entry for entry in payload.get("laps") or [] if entry.get("number") == pb.lap), None)
    clocks = (row or {}).get("t_s")
    out = dict(replay)
    if not clocks:
        out[PB_KEY] = _meta(pb, text, folder=pb.folder, added=False, line_folder=read,
                            reason=f"the {'native copy' if native else 'recording'} has no lap "
                                   f"clock for lap {pb.lap}")
        return out
    entry = {"number": pb.lap, "t_s": clocks, PB_KEY: True, "key": _key(pb), "label": text,
             "session_id": pb.session_id, "folder": str(read), "time_s": pb.time_s,
             "same_conditions": pb.same_conditions}
    out["laps"] = list(replay.get("laps") or []) + [entry]
    out[PB_KEY] = _meta(pb, text, folder=pb.folder, added=True, line_folder=read,
                        from_native=native)
    return out


# ------------------------------------------------------------------------------------- all of them
def with_pb(report: dict | None = None, pb: PersonalBest | None = None,
            folder: str | Path | None = None, *, series: dict | None = None,
            geometry: dict | None = None, replay: dict | None = None,
            label: str | None = None) -> dict:
    """Every payload of one tab, with the PB added as one more lap — the one call a page makes.

    Returns `{"report", "series", "geometry", "replay"}`, each `None` when it was not passed. The
    **report's per-lap tables are not touched**: a lap of another drive has no row in this drive's
    report, and its corners are that drive's corners, so adding one would put another drive's numbers
    in this drive's table. What the report payload gains is the PB's identity (`report["pb"]`, the
    same block the other payloads carry), which is where a "vs all-time best" column reads it from.

    The PB is added to the payloads a tab will draw, and to no other: `series` gets the distance-axis
    lap, `geometry` the line, `replay` the clock. `folder` is the current drive's folder, passed once.
    With `pb=None` every payload comes back as the identical object it went in as.
    """
    read_line = None
    if pb is not None:
        read_line, _native = _line_folder(pb)
    line = None if geometry is None else with_pb_line(geometry, pb, folder, label=label,
                                                      line_folder=read_line)
    clocks = None if replay is None else with_pb_replay(replay, pb, folder, label=label,
                                                       line_folder=read_line)
    axis = None if series is None else with_pb_series(series, pb, folder, label=label)
    out: dict[str, Any] = {"report": report, "series": axis, "geometry": line, "replay": clocks}
    if report is not None and pb is not None:
        text = _label(pb, label)
        added = bool((axis or {}).get(PB_KEY, {}).get("added")
                     or (line or {}).get(PB_KEY, {}).get("added")
                     or (clocks or {}).get(PB_KEY, {}).get("added"))
        known = (axis or line or clocks or {}).get(PB_KEY) or {}
        block = dict(_meta(pb, text, folder=pb.folder, added=added,
                           line_folder=read_line, reason=known.get("reason")))
        out["report"] = {**report, PB_KEY: block}
    return out
