"""The values only Sim Coach knows, worked out once and handed to an overlay as one snapshot.

An overlay is another window on the same drive, and most of what it draws — speed, gear, the brake
pedal, the lap clock — the game itself already publishes, so Sim Coach sending them again would be a
second copy of a number that is one request away. What an overlay *cannot* learn anywhere else is
what was recorded: which lap is quickest, how far ahead or behind it the car is at this very metre of
the road, the name of the corner coming up, what the quickest lap did at that corner, and what the
last lap lost there. That is what this module works out, and it is the whole of what it publishes.

**Nothing heavy here runs while a frame is being recorded.** The numbers are worked out by one
background thread into a snapshot — a plain dict of numbers, strings and `None` — and the endpoint
(`/api/overlay/state` in `core.serve`) copies that dict and lets the server turn it into JSON. The
three parts of the answer are built per request: the `car` block — gear, the neutral finding and the
gear warning, because a warning that waits for the next half-second build arrives after the corner —
the `map` block, two dots whose pixels a quarter of a second old would be 10 m of road behind the car,
and the `trace` block, the strip's speed trace, which is the same distance problem for 36 marks (see
`Feed.answer`). All three cost one read of the recorder's state per request — measured at 3.1 µs
median, 5.0 µs at p95 on a recorder that is not writing a frame — plus, for the trace, 36 lookups on
rows already in memory and one append to a rolling history of the lap. The read takes the lock the
frame thread holds while it consumes a batch, so a request may wait for a frame but the recording pays
only the read. That is the whole of what polling can add. Everything else stays on the thread's own
clock: how often an overlay polls cannot make a lap be re-read. The heaviest work — reading a finished
lap's rows and naming the corners — happens once per lap, when the drive's lap files change, never per
request.

Where the numbers come from, and what happens when they are not known
--------------------------------------------------------------------
* **the quickest lap of the drive being recorded**: `core.session.summary`'s own best lap, so this is
  the number the app's pages print, and a lap the recording cannot have whole (a restart, a lap cut
  short) is excluded by the same rule that excludes it from History.
* **the delta at this distance**: that lap's clock at the car's own `lap_dist_m`, taken from the lap's
  recorded rows. Same distance on both sides — the definition the Graphs tab's time-gap line uses
  (`analysis.timeloss.delta_curve`).
* **the corner**: the shipped corner-name table for this game, track and layout (`analysis.names`),
  which is a property of the track and not of one lap. A stretch the table cannot name, a track with
  no table, or a distance far from any corner answers no corner with the reason said in `note` —
  never a guessed name.
* **what the quickest lap did there**: its speed at the corner's entry, at its slowest point and at
  its exit, with the gear and the brake point when the recording carries those channels. A recording
  from the game's own shared memory carries no pedal or gear channel at all, so those two answer
  `None` and the note says which channel is missing.
* **what the last lap did there**: its clock at the corner's entry and at its exit, each against the
  reference's clock at the same distance. Two numbers, because the interesting one is usually the
  first: time is lost on the way in far more often than in the corner itself.
* **the strip's speed trace**: this lap's speed and the reference's at the same place on the road, in
  a window that moves with the car — `TRACE_BEHIND_M` metres behind it and `TRACE_AHEAD_M` ahead. The
  reference's speed comes from the reference lap's own rows (`Curve.value_at`); this lap's comes from a
  rolling history of the live state the feed reads anyway (`SpeedHistory`), because the recorder's rows
  for the lap being driven are a file that grows to megabytes and a request must not read it. A place
  this lap has not reached yet is absent, never a line drawn forward.
* **the pits**: whether the car is on the pit lane, in its box, and whether the pit limiter is on —
  the game's own state (`mPitMode`, `mPitModes[]`, `mCarFlags` bit 3 in AMS2's shared memory, see
  `ingest/ams2/shm.py` and `docs/reference/ams2-shm.md` §9 S1), never inferred from a distance. A
  source that does not report the pits answers `null` and a sentence, and the overlay says that.

An unknown is `None` and a sentence, never a zero and never the last value that was true. A snapshot
older than `STALE_AFTER_S` is marked `stale` by the endpoint as it hands it over: that means the
thread that works the numbers out has stopped, and an overlay should say its numbers are behind
rather than draw them as current.

Units, and how often each value can change
------------------------------------------
| value | unit | changes | unknown when |
| --- | --- | --- | --- |
| `source.*` (recording, connected, paused, in pit) | flag | every refresh (2 a second) | never: a flag is `false` |
| `lap.n`, `lap.time_s`, `lap.dist_m` | count, s, m | every refresh | no lap in progress |
| `reference.lap`, `reference.time_s` | count, s | when a lap is completed | no complete timed lap |
| `reference.delta_s` | s, ahead is negative | every refresh | no lap, no reference, no rows |
| `pit.*` (lane, box, limiter, mode) | flag, count | every refresh | the source does not report the pits |
| `corner.*` (name, distances) | m | when the corner changes | no named corner within 500 m |
| `corner.reference.*` (speeds, gear, brake) | km/h, gear, m | when a lap is completed | channel absent, no reference |
| `corner.last.*` | s, lost is positive | when a lap is completed | no last lap to compare |
| `car.*` (gear, neutral, brake zone, the gear hint) | gear, flag, km/h, s | **every request** | no live gear, or no distance on the lap |
| `map.live.*` (x, y, fraction) | the map element's pixels, lap fraction | **every request** | no track length, no map file, no lap in progress |
| `map.ghost.*` (x, y, fraction, lap) | the map element's pixels, lap fraction, count | **every request** | no reference lap or no reference rows |
| `trace.live_1`…`live_18`, `trace.ref_1`…`ref_18` | the strip element's pixels | **every request** | no lap distance, no reference lap, or no speed in the window |
| `trace.scale_kmh`, `trace.from_m`, `trace.to_m`, `trace.lap` | km/h, m, m, count | **every request** | the window's own fastest, rounded up; nothing when there is no window |
| `next.*` | m | when the corner changes | past the last named corner |
| `session.laps`, `session.timed` | count | when a lap is completed | `0` — nothing recorded yet |
| `health.refreshes`, `health.last_ms` | count, ms | every refresh | — |

The snapshot carries `schema: "simcoach.overlay/1"`, so a client can refuse a shape it does not know
instead of drawing the wrong number in the right place.
"""

from __future__ import annotations

import bisect
import json
import math
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Mapping, NamedTuple, Sequence

from core import map_view

SCHEMA = "simcoach.overlay/1"

#: How often the snapshot is worked out, in seconds. Two a second is about the rate at which a
#: corner's distance-to-entry changes by a screen's width at racing speed, and it is the *only* rate
#: at which the recorder's own state is read: an overlay asking twenty times a second gets the same
#: number twenty times.
REFRESH_S = 0.5

#: How long a plan build that failed waits before it is tried again for the same drive and lap files.
RETRY_FAILED_BUILD_S = 30.0

#: A snapshot older than this is handed over marked `stale`. Four refreshes missed is not a slow
#: machine; it is a thread that stopped.
STALE_AFTER_S = 2.0

#: How far ahead a corner is named. 500 m is about five seconds at 270 km/h: long enough to brake and
#: turn in, short enough that the corner on screen is the corner being driven. A corner the car is
#: inside is always named, whatever the distance.
APPROACH_M = 500.0

#: A lap may only be the reference when its rows reach this much of the track. A lap cut short by a
#: restart has a plausible clock and rows that stop at 8 km of a 25 km lap; it can never be what the
#: delta is measured against.
COVERAGE_MIN = 0.97

#: The columns a curve needs. The pedal and gear channels are asked for as well and simply answer
#: `None` on a recording that does not carry them.
#: ...the last two say where the game was paused.
PAUSE_COLUMNS: tuple[str, ...] = ("paused_frames", "game_state")
CURVE_COLUMNS: tuple[str, ...] = ("lap_dist_m", "t_s", "speed_kmh", "gear", "brake") + PAUSE_COLUMNS

#: What `reference.kind` says: which completed lap the delta is measured against. The driver picks on
#: the app's page, and each kind is a different answer to "what am I chasing".
#:
#: * `drive_best` — the quickest valid lap of the drive being recorded. The default: it is the lap
#:   earned today, in today's weather, with today's fuel, and it is the one the app's own pages call
#:   the best.
#: * `previous_valid` — the last valid lap finished before the one being driven. It is the lap the
#:   driver just did, so the gap is about this lap, not about the best of the afternoon.
#: * `all_time_pb` — the stored best for this car, track and layout (`laps.pb`), which is usually from
#:   an earlier drive and in the same conditions (`personal_best`'s own rule).
DRIVE_BEST = "drive_best"
PREVIOUS_VALID = "previous_valid"
ALL_TIME_PB = "all_time_pb"
REFERENCE_KINDS: tuple[str, ...] = (DRIVE_BEST, PREVIOUS_VALID, ALL_TIME_PB)

#: The sentence an overlay prints for each kind.
REFERENCE_LABELS: dict[str, str] = {
    DRIVE_BEST: "your best lap of this drive",
    PREVIOUS_VALID: "your previous valid lap",
    ALL_TIME_PB: "your best lap ever on this car and track",
}
#: Kept for the footer of this module and for anything that asks for the default's words.
REFERENCE_LABEL = REFERENCE_LABELS[DRIVE_BEST]

#: What the page offers, in the driver's words: `(value, the sentence beside the choice)`.
REFERENCE_CHOICES: tuple[tuple[str, str], ...] = (
    (DRIVE_BEST, "this drive's best valid lap"),
    (PREVIOUS_VALID, "my previous valid lap"),
    (ALL_TIME_PB, "my best lap ever on this car and track"),
)

DEFAULT_REFERENCE = DRIVE_BEST
#: **Off by default, deliberately.** A lap the game invalidated was cut, crashed or left the track, and
#: its ghost drives the wrong line: the delta then says "you are behind" at a corner where the
#: reference went over the grass. A driver who wants the quickest complete lap anyway can say so, and
#: then the payload marks the reference invalid so the overlay can print it.
ALLOW_INVALID_DEFAULT = False
DEFAULT_SETTINGS: dict[str, object] = {"reference": DEFAULT_REFERENCE,
                                       "allow_invalid": ALLOW_INVALID_DEFAULT}

#: The driver's choice is one small file in the app's own state root, written by the page's form and
#: read by the feed's thread. Not a cache: deleting `.cache` must not change what the overlay shows.
SETTINGS_FILE = "overlay-settings.json"

#: The channels whose absence is worth a sentence, and the word a driver reads for each.
CHANNEL_WORDS = {"speed_kmh": "speed", "gear": "gear", "brake": "brake"}


# --------------------------------------------------------------------------------- the driver's choice
def _as_flag(value: Any) -> bool:
    """A checkbox, a query string or a JSON value as a flag. Absent is `False`."""
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def clean_settings(payload: object) -> dict[str, object]:
    """The settings a stored file may state, with anything this build does not offer left out.

    Two values and no more: which lap the delta is measured against, and whether a lap the game called
    invalid may be it. A file that names a kind this build does not know answers the default rather
    than a made-up kind an overlay would draw as nothing.
    """
    if not isinstance(payload, Mapping):
        return dict(DEFAULT_SETTINGS)
    kind = str(payload.get("reference") or DEFAULT_REFERENCE)
    if kind not in REFERENCE_KINDS:
        kind = DEFAULT_REFERENCE
    return {"reference": kind, "allow_invalid": _as_flag(payload.get("allow_invalid", False))}


def settings_path() -> Path:
    """Where the driver's choice lives: `<the app's own state root>/overlay-settings.json`."""
    from core import state

    return Path(state.state_root()) / SETTINGS_FILE


#: The last file read, and what it said — so two reads a second are two `stat` calls, not two parses.
_SETTINGS_CACHE: tuple[tuple, dict[str, object]] | None = None
_SETTINGS_LOCK = threading.Lock()


def read_settings(path: str | Path | None = None) -> dict[str, object]:
    """The driver's choice, or the defaults when there is no file, it cannot be read, or it is old.

    Never raises: the feed's thread calls this twice a second and a settings file is not a reason to
    stop drawing an overlay. A missing or unreadable file is the default choice, which is the same
    answer the page shows.
    """
    global _SETTINGS_CACHE
    target = Path(path) if path is not None else settings_path()
    try:
        stat = target.stat()
        stamp = (str(target), int(stat.st_size), int(stat.st_mtime_ns))
    except OSError:
        return dict(DEFAULT_SETTINGS)
    with _SETTINGS_LOCK:
        cached = _SETTINGS_CACHE
    if cached is not None and cached[0] == stamp:
        return dict(cached[1])
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):               # a half-written or hand-mangled file is the default
        return dict(DEFAULT_SETTINGS)
    clean = clean_settings(payload)
    with _SETTINGS_LOCK:
        _SETTINGS_CACHE = (stamp, clean)
    return dict(clean)


def write_settings(payload: object, path: str | Path | None = None) -> dict[str, object]:
    """Save the driver's choice and answer what was saved. Raises `ValueError` on a value it cannot use.

    The file is written beside itself and renamed onto the name, so a read that lands while it is
    being written sees the old choices or the new ones and never half of each.
    """
    if not isinstance(payload, Mapping):
        raise ValueError("the overlay settings must be a table of values")
    kind = str(payload.get("reference", DEFAULT_REFERENCE) or DEFAULT_REFERENCE)
    if kind not in REFERENCE_KINDS:
        raise ValueError("there is no reference lap called " + repr(kind) + "; the choices are "
                         + ", ".join(REFERENCE_KINDS))
    clean = {"reference": kind, "allow_invalid": _as_flag(payload.get("allow_invalid", False))}
    target = Path(path) if path is not None else settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".new")
    temporary.write_text(json.dumps(clean, indent=1) + "\n", encoding="utf-8")
    os.replace(temporary, target)
    return clean


# --------------------------------------------------------------------------------------- one lap
def _paused_before(store: Any, keep: Sequence[int]) -> list[float]:
    """Seconds the game had been paused in this lap up to each kept row.

    The app's own rule for a pause and where it was (`analysis.timeloss.pause_intervals_from_columns`),
    asked of **every** recorded row, as the lap's time is (`laps.split.paused_seconds`): the row that says
    the game was paused can be one the curve leaves out, because the car had not moved.
    """
    from analysis.timeloss import pause_intervals_from_columns

    columns = {name: store.values(name) for name in ("t_s", "lap_dist_m", "speed_kmh") + PAUSE_COLUMNS
               if store.has(name)}
    pauses = pause_intervals_from_columns(columns, row_count=store.rows)
    total, out, waiting = 0.0, [], iter(pauses)
    pause = next(waiting, None)
    for row in keep:
        while pause is not None and pause.row <= row:
            total += pause.seconds
            pause = next(waiting, None)
        out.append(total)
    return out


class Curve:
    """One completed lap as *clock at a distance*, with the channels read at the same places.

    The clock is the lap's own recorded `t_s` **with its pauses taken out** (`_paused_before`), which is
    how the lap's time is measured and what the live lap clock shows. `t_s` itself runs on while the game
    is paused: 25 of the 271 comparable laps on the rig hold more than a second of it (up to 23 s, and
    once 44 minutes), and against such a lap every gap after the pause was wrong by that much.

    Rows are used in the order the car drove them, and a row that does not move the distance forward
    is left out (a re-reported sample, or the car going backwards and coming back), so the curve is
    one passage along the lap and the clock at a distance is the *first* time the car was there.
    Every value is a recorded one: a distance between two rows is interpolated, and nothing is
    extrapolated past the rows the lap actually has.
    """

    __slots__ = ("number", "source", "distances", "times", "channels")

    def __init__(self, number: int, source: str, distances: Sequence[float],
                 times: Sequence[float], channels: Mapping[str, Sequence[float | None]]) -> None:
        self.number = int(number)
        self.source = source
        self.distances = tuple(float(value) for value in distances)
        self.times = tuple(float(value) for value in times)
        self.channels = {name: tuple(values) for name, values in channels.items()}

    # -- shape ---------------------------------------------------------------------------------
    def __len__(self) -> int:
        return len(self.distances)

    @property
    def first_m(self) -> float | None:
        return self.distances[0] if self.distances else None

    @property
    def last_m(self) -> float | None:
        return self.distances[-1] if self.distances else None

    @property
    def time_s(self) -> float | None:
        """The lap's clock at its last row — what the lap cost, as this recording measured it."""
        return self.times[-1] if self.times else None

    def covers(self, length_m: float | None) -> bool:
        """Do these rows reach `length_m`? A lap with no track length to reach cannot say yes."""
        if not self.distances or not length_m:
            return False
        return self.distances[-1] >= float(length_m) * COVERAGE_MIN

    # -- reading it ----------------------------------------------------------------------------
    def _index(self, distance_m: float) -> int:
        return min(max(bisect.bisect_right(self.distances, float(distance_m)) - 1, 0),
                   len(self.distances) - 1)

    def time_at(self, distance_m: float) -> float | None:
        """The lap's clock at `distance_m`, or None when the rows do not reach it."""
        if not self.distances:
            return None
        distance = float(distance_m)
        if distance < self.distances[0] - 1.0 or distance > self.distances[-1] + 1.0:
            return None
        return _interp(self.distances, self.times, distance)

    def distance_at(self, time_s: float) -> float | None:
        """The metres this lap had reached at `time_s` of its own clock, or None when it has no rows.

        The other way round from `time_at`, and it is the way a ghost needs it: the ghost is where the
        reference lap *was* at this moment of the lap being driven, so the clock is the input. Past the
        lap's own last row the answer is that row — a reference lap that has finished stays on the line
        it finished at — and before its first row it is the first, because a lap that starts a metre in
        has no earlier position to show.
        """
        if not self.times:
            return None
        when = float(time_s)
        if when <= self.times[0]:
            return self.distances[0]
        if when >= self.times[-1]:
            return self.distances[-1]
        return _interp(self.times, self.distances, when)

    def value_at(self, name: str, distance_m: float) -> float | None:
        """A channel at `distance_m`, interpolated; None when the recording does not carry it."""
        values = self.channels.get(name)
        if not values or not self.distances:
            return None
        distance = float(distance_m)
        if distance < self.distances[0] - 1.0 or distance > self.distances[-1] + 1.0:
            return None
        return _interp(self.distances, values, distance)

    def nearest_at(self, name: str, distance_m: float) -> float | None:
        """A channel's value on the row nearest `distance_m` — for a channel with no in-between.

        A gear is 2 or 3 and nothing in the middle, so an interpolated gear is a number the car was
        never in.
        """
        values = self.channels.get(name)
        if not values or not self.distances:
            return None
        index = self._index(distance_m)
        if index + 1 < len(self.distances):
            here, there = self.distances[index], self.distances[index + 1]
            if abs(there - float(distance_m)) < abs(float(distance_m) - here):
                index += 1
        value = values[min(index, len(values) - 1)]
        return None if value is None else float(value)

    def slowest_between(self, from_m: float, to_m: float) -> tuple[float, float] | None:
        """`(distance, speed)` of the slowest row between two distances, or None.

        The slowest point of a corner is not the table's apex: on Kallenhard 1 the quickest lap is
        at 146.0 km/h at the table's apex and 133.4 km/h 28 m later. What a driver wants to know is
        the second one, so it is measured from the rows rather than read from the table.
        """
        speeds = self.channels.get("speed_kmh")
        if not speeds or not self.distances:
            return None
        lo, hi = float(from_m), float(to_m)
        if hi < lo:
            lo, hi = hi, lo
        start, stop = self._index(lo), self._index(hi)
        best: tuple[float, float] | None = None
        for index in range(start, stop + 1):
            speed = speeds[min(index, len(speeds) - 1)]
            if speed is None or not math.isfinite(speed):
                continue
            if best is None or speed < best[1]:
                best = (self.distances[index], float(speed))
        return best

    def first_brake(self, from_m: float, to_m: float, *, threshold: float = 0.05
                    ) -> tuple[float, float] | None:
        """`(distance, speed)` where the brake was **first** pressed between two distances.

        This is the braking point of the corner ahead: the start of the run that leads into it. The
        window's lower end is the previous corner's exit, so a light touch on the straight before it
        cannot be claimed by the corner after it, and an earlier braking run inside the window cannot
        win by being later — which is what a "last squeeze" search does, and it answered a point 83 m
        into the corner on Kallenhard 1.
        """
        brakes = self.channels.get("brake")
        if not brakes or not self.distances:
            return None
        lo, hi = float(from_m), float(to_m)
        if hi < lo:
            lo, hi = hi, lo
        start, stop = self._index(lo), self._index(hi)
        speeds = self.channels.get("speed_kmh") or ()
        for index in range(start, stop + 1):
            pressed = brakes[min(index, len(brakes) - 1)]
            if pressed is None or not math.isfinite(pressed) or pressed < threshold:
                continue
            speed = speeds[index] if index < len(speeds) else None
            return (self.distances[index], math.nan if speed is None else float(speed))
        return None

    def brake_point(self, from_m: float, to_m: float,
                    *, threshold: float = 0.05) -> tuple[float, float] | None:
        """`(distance, speed)` where the brake was last pressed on the way to `to_m`, or None.

        The last squeeze before the corner is the braking point a driver means; an earlier, lighter
        touch belongs to the corner before. None when the recording carries no brake channel, and
        None when the pedal was never pressed in the window — which is a fact about the lap too.
        """
        brakes = self.channels.get("brake")
        if not brakes or not self.distances:
            return None
        lo, hi = float(from_m), float(to_m)
        if hi < lo:
            lo, hi = hi, lo
        start, stop = self._index(lo), self._index(hi)
        speeds = self.channels.get("speed_kmh") or ()
        found: tuple[float, float] | None = None
        for index in range(start, stop + 1):
            pressed = brakes[min(index, len(brakes) - 1)]
            if pressed is None or not math.isfinite(pressed) or pressed < threshold:
                continue
            speed = speeds[index] if index < len(speeds) else None
            found = (self.distances[index], math.nan if speed is None else float(speed))
        return found

    # -- construction --------------------------------------------------------------------------
    @classmethod
    def from_store(cls, path: str | Path, number: int, *, source: str = "") -> "Curve | None":
        """One lap's curve from its recorded columns, or None when they cannot be read.

        `build=False` on purpose: a read that would rebuild a column store writes a file, and this
        module never writes anything while a drive is being recorded.
        """
        from laps import columns

        try:
            store = columns.load(Path(path), names=CURVE_COLUMNS, build=False)
        except Exception:                        # a lap that cannot be read is an answer, not a fault
            return None
        if store.rows == 0:
            return None
        distances = store.float_array("lap_dist_m")
        times = store.float_array("t_s")
        from analysis.timeloss import monotone_kept

        keep: list[int] = []
        previous = -math.inf
        #: without the rows that say where the car is not: a SimHub lap can begin with the previous lap's
        #: last distance, and one such row would leave every later one out
        for index in monotone_kept(store.values("lap_dist_m"), store.values("speed_kmh")):
            distance = float(distances[index])
            clock = float(times[index])
            if not math.isfinite(distance) or not math.isfinite(clock) or distance <= previous:
                continue
            previous = distance
            keep.append(index)
        if len(keep) < 2:
            return None
        paused = _paused_before(store, keep)
        channels: dict[str, Sequence[float | None]] = {}
        for name in CURVE_COLUMNS:
            if name in PAUSE_COLUMNS or name in ("lap_dist_m", "t_s") or not store.has(name):
                continue
            try:
                values = store.float_array(name)
            except Exception:                    # a column this build cannot read is not carried
                continue
            channels[name] = [None if not math.isfinite(float(values[index]))
                              else float(values[index]) for index in keep]
        return cls(number, source or str(path),
                   [float(distances[index]) for index in keep],
                   [float(times[index]) - gone for index, gone in zip(keep, paused)], channels)


def _interp(xs: Sequence[float], ys: Sequence[float | None], x: float) -> float | None:
    """`y` at `x`, between the two rows that bracket it; None when either end is empty.

    A channel with an empty cell is not interpolated across the hole: the app's rule everywhere is
    that an absent value is absent, never a line drawn through it.
    """
    if not xs:
        return None
    index = min(max(bisect.bisect_right(xs, x) - 1, 0), len(xs) - 1)
    if index + 1 >= len(xs):
        value = ys[index]
        return None if value is None else float(value)
    x0, x1 = xs[index], xs[index + 1]
    y0, y1 = ys[index], ys[index + 1]
    if y0 is None or y1 is None:
        return float(y0) if x == x0 and y0 is not None else None
    span = x1 - x0
    share = 0.0 if span <= 0 else (x - x0) / span
    return float(y0) + share * (float(y1) - float(y0))


# ------------------------------------------------------------------------------------ the corners
class CornerTable:
    """The named corners of one track, in the order the car reaches them.

    Built once from `analysis.names`'s shipped table for this game, track and layout. A track the
    table cannot name answers an empty table and the reason, which is what the payload says instead
    of a name.
    """

    def __init__(self, corners: Sequence[Any] = (), *, note: str = "") -> None:
        self.corners = tuple(corners)
        self.note = note

    def __len__(self) -> int:
        return len(self.corners)

    @classmethod
    def for_track(cls, game: object, track: object, layout: object) -> "CornerTable":
        from analysis import names

        try:
            table = names.load(game, track, layout)
        except Exception as exc:                  # a table that cannot be read names no corner
            return cls(note=f"no corner names could be read for this track ({type(exc).__name__})")
        if not table.available or not table.corners:
            return cls(note=table.reason or "no corner names are stored for this track")
        return cls(sorted(table.corners, key=lambda corner: corner.start_m))

    def at(self, distance_m: float) -> tuple[Any | None, str]:
        """The corner this distance belongs to, and whether the car is inside it or approaching.

        Inside a corner's span the car is in that corner. Between two corners it is approaching the
        next one, and that one is only named when it is within `APPROACH_M` — a straight ten
        kilometres long is not a corner two hundred metres away.
        """
        if not self.corners:
            return None, ""
        distance = float(distance_m)
        upcoming = None
        for corner in self.corners:
            if corner.end_m >= distance:
                upcoming = corner
                break
        if upcoming is None:
            # past the last named corner of the lap: the next one is a lap away
            return None, ""
        if upcoming.start_m <= distance <= upcoming.end_m:
            return upcoming, "corner"
        if upcoming.start_m - distance <= APPROACH_M:
            return upcoming, "approach"
        return None, ""

    def after(self, corner: Any) -> Any | None:
        """The corner the car reaches after `corner`, wrapping to the first one of the lap."""
        if not self.corners or corner is None:
            return None
        for index, candidate in enumerate(self.corners):
            if candidate is corner or (candidate.name == corner.name
                                       and candidate.start_m == corner.start_m):
                return self.corners[(index + 1) % len(self.corners)]
        return None


# ------------------------------------------------------------------------------- measured corners
class MeasuredCorner(NamedTuple):
    """One corner **as the laps measure it**, carrying the name the track's table gives it.

    The name's own span in the table (`name_from_m`, `name_apex_m`) is where the *name* stands on the
    map; the corner is where the car turns. The difference is not academic: a brake countdown built on
    the name's span pointed 95 m past the point the reference lap brakes at.
    """

    name: str | None
    section: str | None
    direction: str | None
    entry_m: float
    apex_m: float
    exit_m: float


#: Measured corners by drive, reference lap and that lap's file — a corner set changes when the
#: reference lap does, and at no other moment of a drive.
_CORNERS: dict[tuple, tuple[MeasuredCorner, ...]] = {}


def _file_stamp(path: Path | None) -> tuple[int, int]:
    if path is None:
        return (0, 0)
    try:
        stat = path.stat()
    except OSError:
        return (0, 0)
    return (int(stat.st_size), int(stat.st_mtime_ns))


def measured_corners(folder: Path, row: Mapping[str, Any], where: Mapping[str, Any],
                     length_m: float | None, table: "CornerTable") -> tuple[MeasuredCorner, ...]:
    """The drive's corners from its reference lap's own speed and brake, named by the track's table.

    The pairing is the app's own (`analysis.names.Namer.apply`), the same one the Report uses, so a
    corner here is the corner the Report prints. One lap is read, and only when the reference lap
    changes: `_CORNERS` keeps the answer for the drive.
    """
    from analysis import names, timeloss

    number = row.get("number")
    path = _lap_path(folder, int(number)) if isinstance(number, int) else None
    key = (str(folder), int(number) if isinstance(number, int) else -1, _file_stamp(path),
           where.get("track"), where.get("layout"))
    cached = _CORNERS.get(key)
    if cached is not None:
        return cached
    if path is None:
        return ()
    try:
        trace = timeloss.LapTrace.from_csv(path, number=int(number),
                                           track_length_m=float(length_m or 0.0))
        windows = timeloss.find_corners(trace)
    except Exception:                      # a lap that cannot be read names no corner
        return ()
    labels: list[str | None] = [None] * len(windows)
    try:
        namer = names.namer(where.get("game"), where.get("track"), where.get("layout"),
                            length_hint_m=where.get("track_length_m") or None)
        labels = list(namer.apply(windows)["names"])
    except Exception:                      # names are a convenience, the geometry is the point
        pass
    directions = {corner.name: getattr(corner, "direction", None) for corner in table.corners}
    sections = {corner.name: getattr(corner, "section", None) for corner in table.corners}
    found = tuple(MeasuredCorner(name=(labels[i] if i < len(labels) else None),
                                 section=sections.get(labels[i] if i < len(labels) else None),
                                 direction=directions.get(labels[i] if i < len(labels) else None),
                                 entry_m=round(float(window.start_m), 3),
                                 apex_m=round(float(window.apex_m), 3),
                                 exit_m=round(float(window.end_m), 3))
                  for i, window in enumerate(windows))
    _CORNERS[key] = found
    return found


def corner_at(corners: Sequence[MeasuredCorner], distance_m: float
              ) -> tuple[MeasuredCorner | None, int, str]:
    """`(corner, its index, "corner" or "approach")` for one distance on the road."""
    if not corners:
        return None, -1, ""
    distance = float(distance_m)
    for index, corner in enumerate(corners):
        if corner.entry_m <= distance <= corner.exit_m:
            return corner, index, "corner"
    for index, corner in enumerate(corners):
        if distance < corner.entry_m and corner.entry_m - distance <= APPROACH_M:
            return corner, index, "approach"
    return None, -1, ""


# ---------------------------------------------------------------------------------- one snapshot
class Plan:
    """Everything about the drive on disk that changes when a lap is completed.

    Held between refreshes so that the two-a-second work is a read of the recorder's state and some
    arithmetic. Rebuilt when the folder changes, or when a lap file of the drive is written.
    """

    __slots__ = ("folder", "stamp", "session_id", "where", "reference", "reference_row",
                 "reference_folder", "reference_valid", "reference_why", "settings",
                 "last", "last_row", "table", "corners", "corner_source", "laps", "timed", "note",
                 "build_ms")

    def __init__(self) -> None:
        self.folder: Path | None = None
        self.stamp: tuple[int, int] | None = None
        self.session_id: str | None = None
        self.where: dict[str, Any] = {}
        self.reference: Curve | None = None
        self.reference_row: dict[str, Any] | None = None
        #: where the reference lap was recorded — the drive being recorded, or the earlier drive whose
        #: lap is the all-time best. Its corner geometry comes from that folder.
        self.reference_folder: Path | None = None
        #: the reference lap's own validity as the recording states it, and why (`None` when unknown)
        self.reference_valid: bool | None = None
        self.reference_why: str = ""
        #: the driver's choice this plan was built for; a change rebuilds it
        self.settings: dict[str, object] = dict(DEFAULT_SETTINGS)
        self.last: Curve | None = None
        self.last_row: dict[str, Any] | None = None
        self.table = CornerTable(note="no track yet")
        self.corners: tuple[MeasuredCorner, ...] = ()
        #: `"measured"` when the corners come from the drive's reference lap, `"name"` when there is
        #: no finished lap yet and the only geometry is where the names stand on the map
        self.corner_source: str = ""
        self.laps = 0
        self.timed = 0
        self.note = ""
        self.build_ms = 0.0


def _stamp_of(folder: Path) -> tuple:
    """What a plan is still about: **the drive's finished lap files**, not `session.json`.

    `session.json` is rewritten every 15 s of driving (`ingest/recorder.py`'s `LIVE_STATS_MIN_S`), so
    a stamp on it rebuilt this plan four times a minute for numbers that had not changed. The lap
    files only move when a lap is written, which is the only moment anything in a plan changes; the
    file still being recorded is left out of the stamp for the same reason, because the recorder
    appends to it every second and its last row is not a lap yet.
    """
    try:
        entries = sorted((path.name, path.stat().st_size, path.stat().st_mtime_ns)
                         for path in (folder / "laps").glob("lap_*") if path.is_file())
    except OSError:
        return None
    #: the file being recorded is appended to every second: its stamp is not a lap's stamp
    if len(entries) > 1:
        entries = entries[:-1]
    return tuple(entries)


def _row_time(row: Mapping[str, Any]) -> float | None:
    value = row.get("time_s")
    return float(value) if isinstance(value, (int, float)) else None


def _usable_row(row: Mapping[str, Any]) -> bool:
    """May this lap be the one the delta is measured against, on the face of its own row?

    `usable` is the app's own verdict and is asked first. A folder still being recorded has no
    verdict yet — every row then says `usable: False` because nothing has read the lap — so the
    row's own claim stands in: a timed lap the game called valid, with no reason against it. A lap
    cut short by a restart is excluded later by `Curve.covers`, which is the part no claim can fake.
    """
    if not isinstance(row, Mapping) or _row_time(row) is None:
        return False
    if row.get("usable") is True:
        return True
    return row.get("type") == "timed" and bool(row.get("valid")) and row.get("reason") is None


def _lap_path(folder: Path, number: int) -> Path | None:
    """The file a lap numbered `number` is, from the folder's own listing."""
    from laps import columns

    for path in columns.lap_files(folder):
        digits = "".join(char for char in path.stem if char.isdigit())
        if digits and int(digits) == int(number):
            return path
    return None


def _reference_candidates(rows: Sequence[Mapping[str, Any]], kind: str, *,
                          allow_invalid: bool = False, stated: Any = None
                          ) -> list[Mapping[str, Any]]:
    """The rows that may be the reference, in the order to try them.

    `drive_best` is quickest first, with the lap the app itself states as the best tried before any
    other of the same time (a drive's `best_lap_s` and its rows can differ in the last millisecond, so
    the times are compared to a millisecond and the app's own answer breaks the tie); `previous_valid`
    is the last valid lap by number — the lap just finished. `allow_invalid` adds the laps **the game
    called invalid** to `drive_best`'s pool, and to that pool only: `previous_valid`'s name is the
    promise, and a lap that was cut or crashed is not the ghost to learn a line from. A lap the app
    marks `whole: False` or `possible: False` is not "complete" and is never a candidate, whatever the
    setting says; `Curve.covers` is the second, harder test.
    """
    if kind == PREVIOUS_VALID:
        chosen = [row for row in rows if _usable_row(row)]
        chosen.sort(key=lambda row: int(row.get("number") or 0), reverse=True)
        return chosen
    chosen = [row for row in rows if _usable_row(row)]
    if allow_invalid:
        for row in rows:
            if any(row is picked for picked in chosen) or _row_time(row) is None:
                continue
            if row.get("type") != "timed" or row.get("whole") is False or row.get("possible") is False:
                continue
            if row.get("valid") is False or row.get("usable") is False:
                chosen.append(row)
    chosen.sort(key=lambda row: (round(float(row["time_s"]), 3),
                                 0 if row["time_s"] == stated else 1,
                                 int(row.get("number") or 0)))
    return chosen


def _personal_best_curve(folder: Path, folders: Sequence[Path] | None
                         ) -> tuple[Curve | None, dict[str, Any] | None, Path | None, str]:
    """The all-time best lap for this car, track and layout, as a curve — `laps.pb`'s own answer.

    `laps.pb.personal_best` is the app's rule (usable, timed, valid, whole and possible; same car,
    track and layout; the native copy of a drive kept), so the overlay's ghost is the lap History
    prints, not a second opinion. Read **only** when the driver asked for this kind: it walks the
    store, and the default choice must not.
    """
    from laps import pb as pb_module

    try:
        best = pb_module.personal_best(folder, folders=list(folders) if folders else None)
    except Exception as exc:                  # a store that cannot be read is a sentence, not a crash
        return None, None, None, f"the stored best lap could not be read ({type(exc).__name__})"
    if best is None:
        return None, None, None, "no stored lap of this car and track to compare with"
    number = int(best.lap)
    path = _lap_path(Path(best.folder), number)
    curve = None if path is None else Curve.from_store(path, number)
    if curve is None:
        return None, None, None, "the stored best lap's file could not be read"
    row: dict[str, Any] = {"number": number, "time_s": float(best.time_s), "type": "timed",
                           "valid": True, "usable": True, "reason": None,
                           "session_id": best.session_id, "date_utc": best.date_utc,
                           "conditions": dict(best.conditions or {})}
    return curve, row, Path(best.folder), ""


def _build_plan(folder: Path, *,
                table_for: Callable[[Mapping[str, Any]], CornerTable] | None = None,
                settings: Mapping[str, Any] | None = None,
                folders: Sequence[Path] | None = None) -> Plan:
    """Read one drive's folder into a `Plan`: its reference lap, its last lap, its corners.

    Called when the folder, the drive's lap files **or the driver's choice** change, and never twice
    for the same bytes. `settings` is the choice the plan is built for (`clean_settings`'s two values);
    `folders` is the pool the all-time best is looked for in, and is only read for that kind.
    """
    from core import session as core_session

    started = time.perf_counter()
    plan = Plan()
    plan.settings = clean_settings(settings)
    plan.folder = folder
    plan.stamp = _stamp_of(folder)
    plan.session_id = folder.name
    # `stored_only` so this never pays for a read the start-up pass will do: what is stored is
    # used, and a folder still being recorded is answered from its own `session.json`.
    with core_session.stored_only("the overlay"):
        answer = core_session.summary(folder)
    plan.where = {key: answer.get(key) for key in
                  ("game", "track", "layout", "car", "car_class", "track_length_m")}
    rows = [row for row in (answer.get("lap_details") or []) if isinstance(row, Mapping)]
    plan.laps = int(answer.get("laps") or len(rows))
    plan.timed = sum(1 for row in rows if row.get("type") == "timed")
    length = core_session.lap_length_m(answer)      # what a reference lap has to reach
    make_table = table_for or (lambda where: CornerTable.for_track(
        where.get("game"), where.get("track"), where.get("layout")))
    plan.table = make_table(plan.where)

    def curve_for(row: Mapping[str, Any]) -> Curve | None:
        number = row.get("number")
        if not isinstance(number, int):
            return None
        path = _lap_path(folder, number)
        return None if path is None else Curve.from_store(path, number)

    # the reference: the lap the driver chose to chase, and only when its rows reach the end of the
    # track (a lap cut short can be quick and is never what a delta is measured against)
    kind = str(plan.settings.get("reference") or DRIVE_BEST)
    allow_invalid = bool(plan.settings.get("allow_invalid"))
    if kind == ALL_TIME_PB:
        curve, row, from_folder, why = _personal_best_curve(folder, folders)
        if curve is not None and row is not None:
            plan.reference, plan.reference_row = curve, row
            plan.reference_folder = from_folder or folder
        elif not plan.note:
            plan.note = why
    else:
        candidates = _reference_candidates(rows, kind, allow_invalid=allow_invalid,
                                           stated=answer.get("best_lap_s"))
        unreadable = 0
        for row in candidates:
            curve = curve_for(row)
            if curve is None:
                unreadable += 1
                continue
            if curve.covers(length):
                plan.reference, plan.reference_row = curve, dict(row)
                plan.reference_folder = folder
                break
        if plan.reference is None:
            #: different truths, and the driver needs the right one: nothing timed yet, no lap file
            #: this build can read (a drive whose laps are still CSV, which `build=False` will not
            #: convert), a lap that stops before the end of the track, or — for the previous-lap
            #: choice — no valid lap yet
            if plan.laps == 0:
                plan.note = "no timed lap of this drive yet"
            elif kind == PREVIOUS_VALID:
                plan.note = "no valid lap of this drive has been completed yet"
            elif candidates and unreadable == len(candidates):
                plan.note = "no lap file of this drive could be read"
            else:
                plan.note = "no completed lap of this drive covers the whole track yet"
    if plan.reference_row is not None:
        valid = plan.reference_row.get("valid")
        plan.reference_valid = None if valid is None else bool(valid)
        plan.reference_why = str(plan.reference_row.get("reason") or "")

    #: **the corners come from the reference lap, not from the name table** — the table says where a
    #: name stands, the lap says where the corner is. Measured once per reference lap (`_CORNERS`),
    #: and from the folder the reference lap was recorded in: an all-time best is usually an earlier
    #: drive, and its geometry is that drive's, not this one's.
    if plan.reference is not None and plan.reference_row is not None:
        plan.corners = measured_corners(plan.reference_folder or folder, plan.reference_row,
                                        plan.where, length, plan.table)
        plan.corner_source = "measured" if plan.corners else ""
    if not plan.corners and plan.table.corners:
        #: **no finished lap yet** — the out-lap of a drive being recorded. There is nothing measured
        #: to use, so the name table's own spans stand in and the payload says so; the first finished
        #: lap replaces them with the measured corner.
        plan.corners = tuple(MeasuredCorner(name=corner.name,
                                            section=getattr(corner, "section", None),
                                            direction=getattr(corner, "direction", None),
                                            entry_m=float(corner.start_m),
                                            apex_m=float(corner.apex_m),
                                            exit_m=float(corner.end_m))
                             for corner in plan.table.corners)
        plan.corner_source = "name"

    # the last lap: the most recent one that could be compared, which during a drive is the one just
    # finished, and is what "what did I lose there" is about
    for row in reversed(rows):
        if not _usable_row(row):
            continue
        if plan.reference_row is not None and row.get("number") == plan.reference_row.get("number"):
            plan.last, plan.last_row = plan.reference, dict(row)
            break
        curve = curve_for(row)
        if curve is None or not curve.covers(length):
            continue
        plan.last, plan.last_row = curve, dict(row)
        break
    plan.build_ms = round((time.perf_counter() - started) * 1000.0, 2)
    return plan


# -------------------------------------------------------------------------------------- the feed
def _round(value: Any, digits: int) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return round(number, digits)


def _corner_block(corners: Sequence[MeasuredCorner], distance_m: float, reference: Curve | None,
                  last: Curve | None, last_row: Mapping[str, Any] | None, *, source: str = "measured"
                  ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """The corner the car is at and the one after it, with what the recorded laps did there.

    The spans are the **measured** ones (`MeasuredCorner`), so a countdown is a countdown to the place
    the lap turned. The braking point is the first application after the previous corner's exit and
    before this corner's apex: a corner's brake point belongs to that corner, and a search that only
    looks back a fixed distance picks up the corner before, or a second stab inside the corner.
    """
    corner, index, phase = corner_at(corners, distance_m)
    if corner is None:
        return None, None
    block: dict[str, Any] = {
        "name": corner.name,
        "section": corner.section,
        "direction": corner.direction,
        "entry_m": _round(corner.entry_m, 1),
        "apex_m": _round(corner.apex_m, 1),
        "exit_m": _round(corner.exit_m, 1),
        "phase": phase,
        "source": source,
        "to_entry_m": _round(corner.entry_m - distance_m, 1),
        "to_exit_m": _round(corner.exit_m - distance_m, 1),
        "reference": None,
        "last": None,
        "note": "",
    }
    missing: list[str] = []
    if reference is not None:
        slowest = reference.slowest_between(corner.entry_m, corner.exit_m)
        targets: dict[str, Any] = {
            "entry_kmh": _round(reference.value_at("speed_kmh", corner.entry_m), 1),
            "slowest_kmh": _round(slowest[1], 1) if slowest else None,
            "slowest_m": _round(slowest[0], 1) if slowest else None,
            "exit_kmh": _round(reference.value_at("speed_kmh", corner.exit_m), 1),
            "gear": None,
            "brake_m": None,
            "brake_kmh": None,
        }
        if targets["slowest_m"] is not None:
            gear = reference.nearest_at("gear", targets["slowest_m"])
            targets["gear"] = None if gear is None else int(round(gear))
        #: the braking run that leads into **this** corner: from the previous corner's exit (or the
        #: start of the lap) to this corner's apex. First application, not last.
        previous_exit = 0.0 if index <= 0 else corners[index - 1].exit_m
        braking = reference.first_brake(max(0.0, previous_exit), corner.apex_m)
        if braking is not None:
            targets["brake_m"] = _round(braking[0], 1)
            targets["brake_kmh"] = _round(braking[1], 1)
        missing = [CHANNEL_WORDS[name] for name in ("speed_kmh", "gear", "brake")
                   if name not in reference.channels]
        block["reference"] = targets
    else:
        block["note"] = "no completed lap of this drive to compare with yet"
    if last is not None and last_row is not None:
        at_entry = last.time_at(corner.entry_m)
        at_exit = last.time_at(corner.exit_m)
        entries: dict[str, Any] = {"lap": last_row.get("number"),
                                   "at_entry_s": None, "at_exit_s": None, "in_corner_s": None}
        if reference is not None and at_entry is not None and at_exit is not None:
            reference_entry = reference.time_at(corner.entry_m)
            reference_exit = reference.time_at(corner.exit_m)
            if reference_entry is not None and reference_exit is not None:
                entries["at_entry_s"] = _round(at_entry - reference_entry, 3)
                entries["at_exit_s"] = _round(at_exit - reference_exit, 3)
                entries["in_corner_s"] = _round(entries["at_exit_s"] - entries["at_entry_s"], 3)
        block["last"] = entries
    if missing and block["reference"] is not None:
        block["note"] = "this recording carries no " + " or ".join(missing) + " channel"
    next_block = None
    if len(corners) > 1:
        following = corners[(index + 1) % len(corners)]
        next_block = {"name": following.name,
                      "entry_m": _round(following.entry_m, 1),
                      "to_entry_m": _round(following.entry_m - distance_m, 1)}
    return block, next_block


#: How far before the reference's braking point an overlay may start asking for the gear. The zone
#: ends at the corner's apex: past it the gear is a consequence, not an instruction.
BRAKE_ZONE_BEFORE_M = 150.0
#: A hint is for a corner taken at speed and under braking. The rig replayed **every frame** of both
#: recorded drives through the live rule and this payload: of the runs the rule calls a real neutral,
#: the gates keep the warning off on 12 December entirely (319 frames in a neutral, none in a braking
#: zone under the pedal) and on 29 November show it in **six** runs — (lap 1 from 12 151 m shown at
#: 12 209, 197 km/h, brake 0.06), (lap 7 from 10 437 shown at 10 449, 191 km/h, brake 0.80: the crash),
#: (lap 8 from 249 shown at 271, 75 km/h, brake 0.07), (lap 11 from 17 283 shown at 17 367, 146 km/h,
#: brake 0.09), (lap 12 from 16 241 shown at 16 288, 158 km/h, brake 0.51) and (lap 16 from 11 560 shown
#: at 11 636, 185 km/h, brake 0.05). Every one is a run the rule calls a real neutral, so showing them
#: is defensible; without the speed floor the car standing still in the pit box would show it too (the
#: pit straight is inside a corner's braking zone), and without the pedal a neutral on a straight would.
#:
#: **The gates are read on every request, not once per run.** The `car` block is built in
#: `Feed.answer` from the live state, so a run that begins with the pedal out shows the hint the moment
#: the pedal reaches 0.05 later in that same run — which is why runs 1, 7 and 12 above show, go off and
#: come back. **That on/off/on is not wanted, and the latch is what removes it:** once the hint has
#: shown in a gear-0 run it stays lit until the gear is engaged, because a driver sitting in neutral has
#: not fixed anything by lifting off the pedal for a moment. The latch lives in `Feed.answer`; a bare
#: `build_snapshot` is stateless and always starts unlatched.
#:
#: The gear asked for is the **corner's** own — the reference lap's gear at that corner's slowest
#: point — so the six runs above ask 2, 3, 1, 3, 2 and 2 because they are six different corners of the
#: 29 November drive (Breidscheid, Kallenhard 1, an unnamed corner before Hohe Acht, Hohe Acht 4,
#: Karussell, Wehrseifen 2), not because the number changes inside a corner. Read off that drive's own
#: plan, all six agree with the rig's replay.
HINT_MIN_KMH = 50.0
HINT_MIN_BRAKE = 0.05


def _car_block(live: Mapping[str, Any], corner_block: Mapping[str, Any] | None,
               distance: float | None, *, latched: bool = False) -> dict[str, Any]:
    """The gear the driver is in, the neutral finding, and whether a hint belongs on screen.

    `gear` is `analysis.gears`' rule applied to the live stream (`LiveNeutral`): a shift cut reads the
    gear the driver is leaving, never 0. `neutral` is true only for a run the rule calls a real
    neutral — **not** for the 10–20 m of 0 at each downshift — and `brake_zone` says the car is
    between 150 m before the reference's braking point and the corner's apex.

    `gear_hint` is the only field an overlay should act on: the gear to select, and only when the box
    is in a real neutral inside a braking zone. Everything else is there so the page can say what it
    sees.
    """
    gear = live.get("gear")
    neutral = bool(live.get("neutral"))
    speed = live.get("speed_kmh")
    pedal = live.get("brake")
    zone = False
    targets = None if corner_block is None else corner_block.get("reference")
    if targets and distance is not None:
        brake_m = targets.get("brake_m")
        apex_m = (corner_block or {}).get("apex_m")
        if brake_m is not None and apex_m is not None:
            zone = (float(brake_m) - BRAKE_ZONE_BEFORE_M) <= float(distance) <= float(apex_m)
    wanted = None
    if targets is not None:
        wanted = targets.get("gear")
    moving = speed is not None and float(speed) >= HINT_MIN_KMH
    braking = pedal is not None and float(pedal) >= HINT_MIN_BRAKE
    #: **`latched` keeps the warning lit for the rest of the run.** A driver who is in neutral, brakes,
    #: then comes off the pedal for a moment has not fixed the gear: hiding the warning the moment the
    #: pedal lifts would blink the one thing the overlay is for. The latch is cleared when the box is
    #: back in gear, which is the only thing that ends the fault. It is set by `Feed.answer`, where the
    #: run's own state lives; a bare `build_snapshot` call is stateless and starts unlatched.
    gates = neutral and zone and moving and braking
    hint = wanted if (wanted is not None and neutral and zone and moving and (braking or latched)) else None
    return {
        "gear": None if gear is None else int(gear),
        "raw_gear": live.get("raw_gear"),
        "neutral": neutral,
        "neutral_s": _round(live.get("neutral_s"), 2) if neutral else 0.0,
        "brake_zone": bool(zone),
        "speed_kmh": _round(speed, 1),
        "brake": None if pedal is None else _round(pedal, 2),
        "gear_hint": hint,
        "gates_met": bool(gates),
    }


# ------------------------------------------------------------------------------------------ the map
def map_block(plan: Plan, live: Mapping[str, Any], where: Mapping[str, Any]) -> dict[str, Any]:
    """Where the car and the ghost stand on the map, in the map element's own pixels.

    The map is SimHub's own file for the track (`core.map_view`), and it is the only outline that exists
    before the first lap: the drive in progress has not drawn one yet. Two dots come out of it — the car
    at its own fraction of the lap, and the ghost where the reference lap was at the same lap time, so
    the two dots together are the delta drawn instead of printed.

    Worked out per request and not per snapshot, for the reason the `car` block is: the snapshot is
    rebuilt twice a second and a dot a quarter of a second behind is 10 m of road at 150 km/h. It costs
    two bisects on 12 696 sorted fractions (3.1 µs measured for both), against the one read of the
    recorder's state a request already pays for.

    An unknown is `None` and a sentence: no track length, no map file, no lap in progress, no reference
    lap, no reference rows. Past the reference lap's own clock the ghost stands on the line it finished
    at and `ghost_finished` says so, because a ghost with nothing left to show is not a missing value.
    """
    length = (where or {}).get("track_length_m")
    block: dict[str, Any] = {"source": "", "length_m": None, "live": None, "ghost": None,
                             "ghost_finished": False, "note": ""}
    if not length:
        block["note"] = "no track length yet, so no map"
        return block
    block["length_m"] = _round(float(length), 1)
    projection = map_view.projection_for(float(length))
    if projection is None:
        block["note"] = (map_view.LAST_ERROR
                         or "no track map file for this track length in SimHub's map folders")
        return block
    block["source"] = Path(projection.track.source).name
    #: the outline itself, so **one** map overlay follows whatever track the game is on: the dots are
    #: placed from this, from the same file and projection the car and the ghost are placed with, and
    #: a slot the track does not need is left empty and hidden
    block["dots"] = map_dots_text(projection)
    distance = live.get("lap_dist_m")
    clock = live.get("lap_time_s")
    if distance is None:
        block["note"] = "no lap in progress: the car is not on track"
        return block
    live_fraction = _fraction(distance, length)
    x, y = projection.at(live_fraction)
    block["live"] = {"x": _round(x, 1), "y": _round(y, 1), "fraction": _round(live_fraction, 5)}
    reference = plan.reference
    if reference is None:
        block["note"] = "no completed lap to be the ghost yet"
        return block
    if clock is None:
        block["note"] = "no lap clock yet, so the ghost has no moment to stand at"
        return block
    if live.get("link"):
        block["note"] = "from the finish to the start: the ghost waits for the next lap"
        return block
    at = reference.distance_at(float(clock))
    if at is None:
        block["note"] = "the ghost lap has no rows"
        return block
    ghost_fraction = _fraction(at, length)
    ghost_x, ghost_y = projection.at(ghost_fraction)
    block["ghost"] = {"x": _round(ghost_x, 1), "y": _round(ghost_y, 1),
                      "fraction": _round(ghost_fraction, 5),
                      "lap": (plan.reference_row or {}).get("number")}
    block["ghost_finished"] = bool(reference.times and float(clock) > reference.times[-1])
    return block


#: How many outline dots the map overlay has room for. The 19 AMS2 tracks SimHub keeps maps of need
#: 111 (Road Atlanta) to 213 (Sebring) at `map_view.DOT_SPACING_PX`; a longer outline is thinned evenly.
MAP_DOT_SLOTS = 216

#: One text per projection: the dots do not move while the track does not change.
_MAP_DOTS: dict[int, str] = {}


def map_dots_text(projection: Any) -> str:
    """The outline's dot centres in the map element's pixels, as `"x,y x,y …"` (one decimal).

    Text, because the plugin's reader takes numbers and words but no lists; it splits this into
    `MapDot1X` … `MapDot216Y`. Worked out once per projection and kept.
    """
    key = id(projection)
    known = _MAP_DOTS.get(key)
    if known is not None:
        return known
    outline = getattr(projection, "outline_dots", None)
    #: a projection that carries no outline (a stand-in, or a future kind of map) has no dots to
    #: place: the text is empty and every slot stays hidden, which is what the overlay then shows
    dots = list(outline()) if callable(outline) else []
    if len(dots) > MAP_DOT_SLOTS:
        step = len(dots) / MAP_DOT_SLOTS
        dots = [dots[int(index * step)] for index in range(MAP_DOT_SLOTS)]
    text = " ".join(f"{x:.1f},{y:.1f}" for x, y in dots)
    if len(_MAP_DOTS) > 32:
        _MAP_DOTS.clear()
    _MAP_DOTS[key] = text
    return text


def _fraction(distance_m: Any, length_m: Any) -> float:
    """`distance / length`, kept inside one lap: a map has no pixels before the line or after it."""
    length = float(length_m)
    if length <= 0:
        return 0.0
    share = float(distance_m) / length
    return 0.0 if share < 0 else (1.0 if share > 1 else share)


# ---------------------------------------------------------------------------------------- the trace
#: **The strip's speed trace, and why it is drawn as columns.** SimHub's Dash Studio does have one item
#: that draws a line — `ChartItem` — and the driver's own dashboard uses five of them for its throttle,
#: brake, clutch, steering and handbrake traces. It plots **one** value against time: `CurrentValue`
#: bound to a live number, `PointsCount` 150 deep, one `LineColor`, and its x axis is the count of
#: updates it has seen. The strip's trace is two series against *distance* — this lap and the reference
#: lap at the same place on the road — so a `ChartItem` can hold one of them and cannot hold the other
#: at all, and two lines on different x axes would mean nothing drawn over each other. So the line is
#: built from `TRACE_COLUMNS` thin marks, each a rectangle whose `Top` the overlay binds to a pixel Sim
#: Coach publishes for that column. Sim Coach does the reading, once per request, because no formula in
#: a dashboard can look a speed up in a lap of 12 696 rows.
TRACE_COLUMNS = 18
#: The window: this many metres behind the car, and this many ahead of it. Behind is where this lap's
#: speed is known; ahead is where only the reference's is, which is the point of drawing it — the
#: corner comes into view in the reference's line before the car is in it.
TRACE_BEHIND_M = 250.0
TRACE_AHEAD_M = 60.0
#: The box the marks are placed in, in the strip's own pixels. `tools/overlay/design.py` draws items of
#: exactly this size, and `tests/test_overlay_trace.py` keeps the two equal.
TRACE_WIDTH_PX = 216
TRACE_HEIGHT_PX = 62
#: One mark: `TRACE_CORE_PX` of colour inside `TRACE_RIM_PX` of near-black — the outline the text uses,
#: at the size a 3-px line can carry. The feed publishes the rim's top row.
TRACE_CORE_PX = 3
TRACE_RIM_PX = 5
#: The speed at the top of the box: the window's own fastest, rounded up to a step, so the line does not
#: jump with every request and a slow corner is not flattened against a fixed 300 km/h.
TRACE_SCALE_STEP_KMH = 25.0
TRACE_MIN_SCALE_KMH = 75.0
TRACE_MAX_SCALE_KMH = 350.0
#: The car must have moved this far for a new sample to be worth keeping. At 250 km/h and four asks a
#: second the car covers 17 m between two of them, so this only decides what a crawling car costs.
TRACE_SAMPLE_STEP_M = 2.0
#: How far **backwards** the distance has to jump before the history is thrown away: a restart, or the
#: car reversing over the line, moves hundreds of metres. A metre or two is not a new passage of the
#: road — it is the request thread and the feed thread reading the recorder a moment apart, and
#: throwing the line away for that would blank it once every few minutes.
TRACE_BACKWARDS_M = 50.0
#: How many samples are kept: one per `TRACE_SAMPLE_STEP_M` of a window `TRACE_BEHIND_M` long, with
#: room for a source that asks much faster than an overlay does.
TRACE_SAMPLES = 400


class SpeedHistory:
    """This lap's speed at the places behind the car, as the feed itself saw them.

    The trace needs the speed **at a place on the road**, not the speed now, and nothing in the live
    state has a history in it. The recorder's own rows are the other source and the wrong one: the lap
    being recorded is a file that reaches megabytes, and reading it per request would put a file read on
    the overlay's path. So the feed keeps the last few hundred metres itself, out of state it has
    already read for the `car` block: one sample per request and one per refresh, appended only when
    the car has moved `TRACE_SAMPLE_STEP_M`. At the default four asks a second that is a sample every
    ~17 m at racing speed — finer than one column of the trace, which is 17 m wide at its 18 columns.

    A new lap, or a distance that goes backwards by more than a few metres (a restart, or the car
    reversing over a line), throws the history away: the places behind the car are then another
    passage of the road, and a line drawn through them would be a line the car never drove.
    """

    __slots__ = ("lap", "distances", "speeds", "_keep", "_lock")

    def __init__(self, keep: int = TRACE_SAMPLES) -> None:
        self._keep = max(2, int(keep))
        self._lock = threading.Lock()
        #: the lap these samples belong to, as the recorder's live state numbers it
        self.lap: int | None = None
        self.distances: list[float] = []
        self.speeds: list[float] = []

    def take(self, live: Mapping[str, Any]) -> None:
        """One reading of the live state, kept when it says something new."""
        distance = live.get("lap_dist_m")
        speed = live.get("speed_kmh")
        if distance is None or speed is None:
            return
        try:
            place, value = float(distance), float(speed)
        except (TypeError, ValueError):
            return
        if not math.isfinite(place) or not math.isfinite(value):
            return
        number = live.get("lap")
        number = None if number is None else int(number)
        with self._lock:
            if number != self.lap or (self.distances and place < self.distances[-1] - TRACE_BACKWARDS_M):
                self.lap = number
                self.distances.clear()
                self.speeds.clear()
            if self.distances:
                if place < self.distances[-1]:
                    #: out of order by less than a restart: two threads reading the clock a moment
                    #: apart. The samples are sorted, so this one has no place to go
                    return
                if place - self.distances[-1] < TRACE_SAMPLE_STEP_M:
                    #: the place has not moved enough to be a new sample, but the reading of it is
                    #: newer: a car crawling through a corner updates one sample instead of hundreds
                    self.speeds[-1] = value
                    return
            self.distances.append(place)
            self.speeds.append(value)
            extra = len(self.distances) - self._keep
            if extra > 0:
                del self.distances[:extra]
                del self.speeds[:extra]

    def speed_at(self, distance_m: float) -> float | None:
        """The speed this lap had at `distance_m`, or None when it has not been there yet."""
        place = float(distance_m)
        with self._lock:
            if len(self.distances) < 2:
                return None
            if place < self.distances[0] - 1.0 or place > self.distances[-1] + 1.0:
                return None
            return _interp(self.distances, self.speeds, place)

    def clear(self) -> None:
        with self._lock:
            self.lap = None
            self.distances.clear()
            self.speeds.clear()

    def state(self) -> dict[str, Any]:
        """What the history holds, for the page and for a test: never the samples themselves."""
        with self._lock:
            return {"lap": self.lap, "samples": len(self.distances),
                    "from_m": self.distances[0] if self.distances else None,
                    "to_m": self.distances[-1] if self.distances else None}


def _trace_pixel(speed_kmh: float, scale_kmh: float) -> int:
    """Where one speed sits in the box: 0 for the top of the scale, the rim's height less for a standstill.

    The number published is the **top row of the mark's rim**, because a dashboard can bind a pixel and
    cannot subtract one: the design draws the rim at the number and the 3-px mark one pixel below it.
    """
    span = float(TRACE_HEIGHT_PX - TRACE_RIM_PX)
    share = 1.0 - float(speed_kmh) / float(scale_kmh)
    return int(max(0.0, min(span, round(share * span))))


def trace_block(plan: Plan, live: Mapping[str, Any], history: "SpeedHistory | None") -> dict[str, Any]:
    """The strip's speed trace: this lap over the reference lap's, in a window that moves with the car.

    One number per column per line — `live_1`…`live_18` for the lap being driven and `ref_1`…`ref_18`
    for the reference the driver chose on the page — each the pixel row of that column's mark inside a
    box `TRACE_WIDTH_PX` by `TRACE_HEIGHT_PX` pixels of the strip. A column is `(behind + ahead) /
    columns` metres of road wide and is read at its middle.

    **Three things are absent and say so rather than drawing a line to nowhere:**
    the columns ahead of the car for this lap (it has not driven them), a window that reaches past
    either end of the reference lap's rows, and everything when there is no lap in progress. The scale
    is the window's own fastest rounded up to `TRACE_SCALE_STEP_KMH`, and it is published so a reader
    can check the mapping — it is not drawn.

    Worked out per request and not per snapshot, like the `car` and `map` blocks: a trace a half second
    old is 20 m of road behind where the car is, which is most of a corner. It costs 36 binary searches
    and interpolations on rows already in memory — measured in `tests/test_overlay_trace.py`.
    """
    block: dict[str, Any] = {"lap": None, "scale_kmh": None, "from_m": None, "to_m": None, "note": ""}
    for index in range(1, TRACE_COLUMNS + 1):
        block[f"live_{index}"] = None
        block[f"ref_{index}"] = None
    distance = live.get("lap_dist_m")
    if distance is None:
        block["note"] = "no lap in progress: the car is not on track"
        return block
    distance = float(distance)
    behind, ahead = float(TRACE_BEHIND_M), float(TRACE_AHEAD_M)
    from_m = distance - behind
    block["from_m"], block["to_m"] = _round(from_m, 1), _round(distance + ahead, 1)
    width = (behind + ahead) / float(TRACE_COLUMNS)
    reference = plan.reference
    if reference is not None:
        block["lap"] = (plan.reference_row or {}).get("number")
    live_kmh: list[float | None] = []
    ref_kmh: list[float | None] = []
    for index in range(TRACE_COLUMNS):
        at = from_m + (index + 0.5) * width
        #: a column ahead of the car has no speed of this lap's: the car has not been there
        live_kmh.append(None if at > distance or history is None else history.speed_at(at))
        ref_kmh.append(None if reference is None else reference.value_at("speed_kmh", at))
    known = [value for value in live_kmh + ref_kmh if value is not None]
    if not known:
        block["note"] = ("no reference lap to draw over this one yet" if reference is None
                         else "no speed in this window yet: the lap has not reached it")
        return block
    scale = min(TRACE_MAX_SCALE_KMH, max(TRACE_MIN_SCALE_KMH,
                                         math.ceil(max(known) / TRACE_SCALE_STEP_KMH)
                                         * TRACE_SCALE_STEP_KMH))
    block["scale_kmh"] = scale
    for index, speed in enumerate(live_kmh, start=1):
        if speed is not None:
            block[f"live_{index}"] = _trace_pixel(speed, scale)
    for index, speed in enumerate(ref_kmh, start=1):
        if speed is not None:
            block[f"ref_{index}"] = _trace_pixel(speed, scale)
    if reference is None:
        block["note"] = "no reference lap to draw over this one yet"
    elif not any(value is not None for value in ref_kmh):
        block["note"] = "the reference lap has no rows in this window"
    return block


def _pit_block(state: Mapping[str, Any], *, recording: bool) -> dict[str, Any]:
    """The pit lane, the pit box and the pit limiter, and the sentence when one is not known.

    `state["pit"]` is `ingest.service.pit_state`'s four values, and those are the game's own:
    `ingest/ams2/shm.py` reads `mPitMode` (6808), `mPitModes[]` (9776) and `mCarFlags` (6816), whose
    **bit 3** is the speed limiter (`SharedMemory.h`, `enum CarFlags`; quoted in
    `docs/reference/ams2-shm.md` §9 S1). Nothing here infers a pit from a distance or a speed.

    A source that does not report the pits has `None` in all three flags: the label is empty and the
    `note` says which value is missing. An overlay that prints nothing for an empty label is right;
    one that prints "off" is not. `label` is what to print beside the car when it is in the lane or the
    box, `limiter_label` is the pit limiter, and both are empty when they do not belong on screen.
    """
    raw = state.get("pit")
    pit = raw if isinstance(raw, Mapping) else {}
    lane = _flag(pit.get("lane"))
    box = _flag(pit.get("box"))
    limiter = _flag(pit.get("limiter"))
    mode = pit.get("mode")
    if isinstance(mode, bool) or not isinstance(mode, int):
        mode = None
    if not recording:
        note = "Sim Coach is not recording"
    elif lane is None and limiter is None:
        note = "the game has not said whether the car is in the pit lane or the pit limiter is on"
    elif lane is None:
        note = "the game has not said whether the car is in the pit lane"
    elif limiter is None:
        note = "the game has not said whether the pit limiter is on"
    else:
        note = ""
    return {"lane": lane, "box": box, "limiter": limiter, "mode": mode,
            "label": "pit box" if box else ("pit lane" if lane else ""),
            "limiter_label": "pit limiter" if limiter else "",
            "note": note}


def _flag(value: Any) -> bool | None:
    """A pit flag as the game states it: `True`, `False`, or `None` for "cannot say"."""
    return None if value is None else bool(value)


def _reference_note(plan: Plan, note: str, delta: float | None) -> str:
    """Why the delta is missing — or, when there is one, that the reference lap was not a clean one."""
    if delta is None:
        return note
    if plan.reference_valid is False:
        why = f" ({plan.reference_why})" if plan.reference_why else ""
        return ("the reference lap is one the game called invalid" + why
                + "; the gap is against a lap that was not a clean one")
    return ""


def build_snapshot(state: Mapping[str, Any], plan: Plan, *,
                   now_s: float | None = None) -> dict[str, Any]:
    """The endpoint's answer, from the recorder's state and the plan — pure, and cheap.

    Called two times a second by the thread, and by a test with any state it likes.
    """
    live = state.get("live") or {}
    recording = bool(state.get("recording"))
    distance = live.get("lap_dist_m")
    lap_clock = live.get("lap_time_s")
    reference = plan.reference
    delta: float | None = None
    note = plan.note
    if not recording:
        note = note or "Sim Coach is not recording"
    elif distance is None or lap_clock is None:
        note = note or "no lap in progress: the car is not on track"
    elif live.get("link"):
        note = "from the finish to the start: the next lap has not begun"
    elif reference is None:
        note = note or "no completed lap of this drive to compare with yet"
    else:
        at = reference.time_at(float(distance))
        if at is None:
            note = "the comparison lap has no rows at this distance"
        else:
            delta = float(lap_clock) - at
    corner_block: dict[str, Any] | None = None
    next_block: dict[str, Any] | None = None
    if distance is not None:
        if plan.corners:
            corner_block, next_block = _corner_block(plan.corners, float(distance), reference,
                                                     plan.last, plan.last_row,
                                                     source=plan.corner_source or "measured")
            if corner_block is None:
                note = note or (
                    f"no corner within {APPROACH_M:.0f} m of the car")
            elif not corner_block.get("note") and plan.table.note:
                corner_block["note"] = plan.table.note
        elif plan.reference is None:
            note = note or plan.note
        else:
            note = note or plan.table.note or "no corner of this lap has been measured yet"
    last_time = _row_time(plan.last_row) if plan.last_row else None
    reference_time = _row_time(plan.reference_row) if plan.reference_row else None
    return {
        "schema": SCHEMA,
        "ready": True,
        "now_s": _round(now_s if now_s is not None else time.time(), 3),
        "source": {
            "recording": recording,
            "connected": bool(state.get("connected")),
            "paused": bool(state.get("paused")),
            "in_pit": bool(state.get("in_pit")),
            "session_id": state.get("session_id"),
            "message": state.get("message") or "",
            "error": state.get("error") or None,
        },
        "where": dict(plan.where),
        "lap": {"n": live.get("lap"),
                "time_s": _round(lap_clock, 3),
                "dist_m": _round(distance, 1)},
        "reference": None if reference_time is None else {
            "kind": str(plan.settings.get("reference") or DRIVE_BEST),
            "label": REFERENCE_LABELS.get(str(plan.settings.get("reference") or DRIVE_BEST),
                                          REFERENCE_LABEL),
            "lap": (plan.reference_row or {}).get("number"),
            "time_s": _round(reference_time, 3),
            "delta_s": _round(delta, 3),
            "valid": plan.reference_valid,
            "invalid_why": plan.reference_why if plan.reference_valid is False else "",
            "note": _reference_note(plan, note, delta),
        },
        "last": None if last_time is None else {
            "lap": (plan.last_row or {}).get("number"),
            "time_s": _round(last_time, 3),
            "delta_s": None if reference_time is None else _round(last_time - reference_time, 3),
        },
        "pit": _pit_block(state, recording=recording),
        "corner": corner_block,
        "next": next_block,
        "car": _car_block(live, corner_block, distance),
        "session": {"laps": plan.laps, "timed": plan.timed},
        "note": note or "",
    }


def nothing_yet(*, now_s: float | None = None, why: str = "") -> dict[str, Any]:
    """The answer before the first snapshot exists: everything unknown, and why."""
    return {
        "schema": SCHEMA,
        "ready": False,
        "now_s": _round(now_s if now_s is not None else time.time(), 3),
        "source": {"recording": False, "connected": False, "paused": False, "in_pit": False,
                   "session_id": None, "message": "", "error": None},
        "where": {key: None for key in ("game", "track", "layout", "car", "car_class",
                                        "track_length_m")},
        "lap": {"n": None, "time_s": None, "dist_m": None},
        "reference": None,
        "last": None,
        "pit": {"lane": None, "box": None, "limiter": None, "mode": None, "label": "",
                "limiter_label": "",
                "note": "Sim Coach has not read the game's pit state yet"},
        "corner": None,
        "next": None,
        "map": None,
        "trace": None,
        "car": {"gear": None, "raw_gear": None, "neutral": False, "neutral_s": 0.0,
                "brake_zone": False, "gear_hint": None},
        "session": {"laps": 0, "timed": 0},
        "note": why or "Sim Coach has not worked out its overlay values yet",
    }


class Feed:
    """The snapshot, the thread that keeps it current, and the honest answer between refreshes.

    `read_state` is `core.serve.service_state` in the app and anything a test likes here: it is the
    only thing that touches the recorder. The thread calls it once per `REFRESH_S` to keep the
    snapshot current, and `answer` calls it once per request for the `car` block, which is the one
    number that cannot wait for the next build.
    """

    def __init__(self, read_state: Callable[[], Mapping[str, Any]],
                 sessions_dir: Callable[[], Path] | None = None,
                 table_for: Callable[[Mapping[str, Any]], CornerTable] | None = None,
                 refresh_s: float = REFRESH_S,
                 settings: Callable[[], Mapping[str, Any]] | None = None,
                 background_builds: bool = False) -> None:
        self._read_state = read_state
        #: **Build the next plan beside the refresh, not inside it** (rig 2026-12-14). With the all-time
        #: best chosen a plan takes 3–4 s to build, and a refresh that waited for it left the overlay
        #: without values for 8–11 s at every lap change (measured on the driver's drive). With this
        #: on, the refresh keeps showing the plan it has and swaps in the new one when it is ready. The
        #: app's feed turns it on (`start`); a test that wants the plan at once leaves it off.
        self.background_builds = bool(background_builds)
        self._builder: threading.Thread | None = None
        #: the build that failed last, held back until `RETRY_FAILED_BUILD_S` has passed
        self._failed: tuple | None = None
        #: the folder the recorder is writing now: a build finished for another drive is not shown.
        #: The lock makes "is this still the drive?" and "show its plan" one step, against the refresh
        #: dropping the plan in between.
        self._wanted_folder: Path | None = None
        self._plan_lock = threading.Lock()
        #: the drive whose build failed: its reason is not said about another drive
        self._error_folder: Path | None = None
        self.build_error: str | None = None
        self._sessions_dir = sessions_dir
        self._table_for = table_for
        #: the driver's choice (`read_settings` in the app, anything a test likes): read once per
        #: refresh, and a change rebuilds the plan — once, not per request
        self._settings = settings or read_settings
        self.refresh_s = float(refresh_s)
        self._plan = Plan()
        self._snapshot: dict[str, Any] = nothing_yet()
        self._built = 0.0                    # `time.time()` when the snapshot was worked out
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.refreshes = 0
        self.last_ms: float | None = None
        self.last_build_ms: float | None = None
        #: whether the gear warning has shown during the current gear-0 run (see `answer`)
        self._hint_latched = False
        #: this lap's last few hundred metres of speed, for the strip's trace: fed from the same live
        #: state a request already reads, so it costs an append and not a file read (`SpeedHistory`)
        self.history = SpeedHistory()
        self.last_error: str | None = None

    # -- the folder ----------------------------------------------------------------------------
    def sessions_folder(self) -> Path | None:
        """The store of drives, as the app gave it, or None when nobody said where it is.

        There is deliberately no fallback to the server module: importing `core.serve` here loaded a
        second copy of the server when a window ran as `__main__`, and the feed would then read
        another copy's constant. No folder means no drive, and the answer says so.
        """
        if self._sessions_dir is None:
            return None
        return Path(self._sessions_dir())

    def folder_for(self, state: Mapping[str, Any]) -> Path | None:
        """The live drive's folder as a path, refusing anything that is not one folder name."""
        name = state.get("session_id")
        if not name:
            return None
        candidate = Path(str(name))
        if candidate.is_absolute() or len(candidate.parts) != 1 or str(name) in (".", ".."):
            return None
        root = self.sessions_folder()
        if root is None:
            return None
        folder = root / candidate
        return folder if (folder / "session.json").is_file() else None

    def pool_folders(self) -> list[Path]:
        """Every drive under this feed's sessions root — the pool an all-time best is looked for in.

        Only asked for the `all_time_pb` choice: `laps.pb` caches each drive's answer, but listing the
        store is still a `stat` per folder, and the default choice must not pay for it.
        """
        from core import session as core_session

        root = self.sessions_folder()
        if root is None or not root.is_dir():
            return []
        try:
            return list(core_session.list_session_folders(root))
        except OSError:                          # a store that cannot be listed is an empty pool
            return []

    # -- one refresh ---------------------------------------------------------------------------
    def refresh(self, now_s: float | None = None) -> dict[str, Any]:
        """Read the recorder once, rebuild the plan if a lap was completed, and swap the snapshot."""
        started = time.perf_counter()
        try:
            state = self._read_state() or {}
            #: one sample of the trace's history per refresh, so the line is drawn from a lap the feed
            #: has been watching even when no overlay asks between two of its own reads
            self.history.take(state.get("live") or {})
            wanted = clean_settings(self._settings() or {})
            folder = self.folder_for(state)
            stamp = _stamp_of(folder) if folder is not None else None
            with self._plan_lock:
                self._wanted_folder = folder
                if folder is None and self._plan.session_id is not None:
                    self._plan = Plan()
                if folder is None:
                    #: a failed build of a drive that is over is over
                    self.build_error = self._error_folder = None
                current = self._plan                 # one plan for the whole question below
            stale = folder is not None and (folder != current.folder or stamp != current.stamp
                                            or wanted != current.settings)
            if stale and self.background_builds:
                self._build_beside(folder, stamp, wanted)
            elif stale:
                self._plan = self._build_plan_now(folder, stamp, wanted)
            shown = self._plan                       # the builder may replace it at any moment
            snapshot = build_snapshot(state, shown, now_s=now_s)
            failed = self.build_error
            if failed and folder is not None and self._error_folder == folder:
                #: a build that failed beside the refresh keeps the plan on screen, and the overlay
                #: must say so: a build that failed *inside* the refresh always put its reason in the
                #: note (the `except` below), and values kept from before a change must not pass for
                #: values of after it
                snapshot["note"] = (f"Sim Coach could not work out its overlay values after the last "
                                    f"change: {failed}; what is shown is from before it")
            self._snapshot = snapshot
            self._built = float(now_s if now_s is not None else time.time())
            self.last_error = None
            self.last_build_ms = shown.build_ms
        except Exception as exc:                 # a feed that cannot work is a state, never a crash
            self.last_error = f"{type(exc).__name__}: {exc}"
            previous = dict(self._snapshot)
            previous["note"] = f"Sim Coach could not work out its overlay values: {self.last_error}"
            self._snapshot = previous
        self.refreshes += 1
        self.last_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return self._snapshot

    def _build_plan_now(self, folder: Path, stamp: Any, wanted: Mapping[str, Any]) -> Plan:
        """One plan, inside **one look at the disk** (rig 2026-12-14).

        The all-time best is the one choice that reads other drives, and every drive's answer used to
        list the whole pool again and stat every folder (`summary` → `record_answers` →
        `_native_signature` / `_record_candidates` → `summary` …), the chain History was cured of in
        v0.3.31. On the rig's 144 drives one build took 500 s and 525 s (py-spy: the overlay thread in
        `_folders_on_disk` and `_folder_key_on_disk`), and the overlay showed nothing meanwhile.
        `one_walk` is the same cure: one listing and one identity per folder for this build — measured
        3.24 s, and 0.07 s when the drives' answers are already in memory.
        """
        from core import session as core_session

        with core_session.one_walk():
            folders = (self.pool_folders() if wanted["reference"] == ALL_TIME_PB else None)
            plan = _build_plan(folder, table_for=self._table_for, settings=wanted, folders=folders)
        plan.folder, plan.stamp = folder, stamp
        return plan

    def _build_beside(self, folder: Path, stamp: Any, wanted: Mapping[str, Any]) -> None:
        """Start the next plan in a thread of its own, one at a time, and keep the current one meanwhile.

        A plan of **another drive** is not kept: what it says (its laps, its reference, its corners)
        is about that drive, so a new drive shows no plan until its own is ready. A lap change or a
        changed choice keeps the drive's own plan on screen until the new one replaces it.
        """
        key = (folder, stamp, tuple(sorted(wanted.items())))
        with self._plan_lock:
            #: first, and whatever else is going on: a build still running for the drive the recorder
            #: has left must not keep that drive's plan on screen for the new one
            if self._plan.folder is not None and folder != self._plan.folder:
                self._plan = Plan()
            if self._error_folder is not None and self._error_folder != folder:
                self.build_error = self._error_folder = None   # the failure was another drive's
        if self._builder is not None and self._builder.is_alive():
            return                                   # one build at a time; the next refresh asks again
        if key == self._failed:
            return                                   # this very build failed a moment ago

        def work() -> None:
            try:
                plan = self._build_plan_now(folder, stamp, wanted)
                with self._plan_lock:
                    if self._wanted_folder == folder:  # the recorder may have moved on meanwhile
                        self._plan = plan
                self.build_error = self._error_folder = None
                self._failed = None
            except Exception as exc:                  # the plan on screen stays; the reason is said
                self.build_error = f"{type(exc).__name__}: {exc}"
                self._error_folder = folder
                #: asked again after `RETRY_FAILED_BUILD_S`, not at every refresh: a build that keeps
                #: failing must not run back to back beside the recorder. Only a **failed** build is
                #: held back: one that succeeded is asked for again whenever its plan is not the one on
                #: screen (the drive's folder was unreadable for a moment and the plan was dropped).
                self._failed = key
                retry = threading.Timer(RETRY_FAILED_BUILD_S, self._forget_failed, args=(key,))
                retry.daemon = True
                retry.start()

        self._builder = threading.Thread(target=work, name="simcoach-overlay-plan", daemon=True)
        self._builder.start()

    def _forget_failed(self, key: tuple) -> None:
        if self._failed == key:
            self._failed = None

    # -- the answer ----------------------------------------------------------------------------
    def answer(self, now_s: float | None = None) -> dict[str, Any]:
        """The snapshot as a request gets it: one copy, the age taken now, and the health block.

        **The `car`, `map` and `trace` blocks are worked out here, from the live state, not taken
        from the snapshot.** The snapshot is built twice a second, and a gear warning that waits for
        the next build is a warning that arrives half a second late — 26 m at 190 km/h, which is the
        difference between a hint before the corner and one after it; a dot on a map a quarter of a
        second old is 10 m of road behind the car, and a speed trace half a second old starts that far
        behind it. The rest of the payload stays cached, because the rest of it only changes when a lap
        does: the car block is four numbers read from a dict, the map block is two bisects on the
        reference lap's rows, and the trace is 36 lookups on rows already in memory.
        """
        snapshot = dict(self._snapshot)
        state = self._read_state() or {}
        live = dict(state.get("live") or {})
        #: the **live** distance, not the snapshot's: a zone test against a half-second-old distance is
        #: 26 m wrong at 190 km/h, which is most of the window the warning has to work in
        distance = live.get("lap_dist_m")
        if distance is None:
            distance = (snapshot.get("lap") or {}).get("dist_m")
        car = _car_block(live, snapshot.get("corner"), distance, latched=self._hint_latched)
        #: `latched`: once the warning has shown in a run, it stays lit while the box is still in
        #: neutral, even if the pedal lifts for a moment. Cleared when the gear is engaged again,
        #: which is the only thing that ends the fault.
        if not car["neutral"]:
            self._hint_latched = False
        elif car.get("gates_met"):
            self._hint_latched = True
        snapshot["car"] = car
        #: the plan's own `where`, not the snapshot's: a refresh that swapped the plan between the two
        #: reads would otherwise pair this lap's reference with the previous one's track length
        plan = self._plan                           # one plan for this whole answer: it can be replaced
        snapshot["map"] = map_block(plan, live, getattr(plan, "where", None) or {})
        #: the trace is read from the same state and the history this request is already paying for:
        #: a sample of where the car is now, then 36 lookups on rows already in memory
        self.history.take(live)
        snapshot["trace"] = trace_block(plan, live, self.history)
        #: the reference lap's speed **at the car's own metre**, worked out per request like the `car`
        #: block, so a SimHub chart sampling it beside the car's own speed draws the two lines aligned
        #: by place, the way the Graphs tab does. One lookup on rows already in memory; `None` when
        #: there is no reference lap or no distance yet.
        if isinstance(snapshot.get("reference"), dict):
            reference_now = dict(snapshot["reference"])
            curve = getattr(plan, "reference", None)
            speed_here = None
            if curve is not None and distance is not None:
                try:
                    speed_here = curve.value_at("speed_kmh", float(distance))
                except (TypeError, ValueError):
                    speed_here = None
            reference_now["speed_here_kmh"] = _round(speed_here, 1)
            snapshot["reference"] = reference_now
        #: **the pits, from the same read** — a limiter is a switch the driver just pressed, and it is
        #: free here: the state has already been read for the `car` block, so this is three dict lookups
        snapshot["pit"] = _pit_block(state, recording=bool(state.get("recording")))
        moment = float(now_s if now_s is not None else time.time())
        age = max(0.0, moment - self._built) if self._built else None
        snapshot["now_s"] = round(moment, 3)
        snapshot["age_s"] = None if age is None else round(age, 3)
        snapshot["stale"] = bool(age is not None and age > STALE_AFTER_S)
        snapshot["refresh_hz"] = round(1.0 / self.refresh_s, 3) if self.refresh_s > 0 else None
        snapshot["health"] = {"refreshes": self.refreshes,
                              "last_ms": self.last_ms,
                              "last_build_ms": self.last_build_ms,
                              "error": self.last_error,
                              "building": bool(self._builder is not None and self._builder.is_alive()),
                              "build_error": self.build_error}
        return snapshot

    # -- the thread ----------------------------------------------------------------------------
    def _loop(self) -> None:
        while not self._stop.is_set():
            started = time.perf_counter()
            self.refresh()
            spent = time.perf_counter() - started
            self._stop.wait(max(0.0, self.refresh_s - spent))

    def start(self) -> "Feed":
        """One refresh now, then one every `refresh_s` in a daemon thread."""
        if self._thread is not None and self._thread.is_alive():
            return self
        self._stop.clear()
        #: so the first request is answered with numbers: the first plan is built here, at once, even
        #: when later ones are built beside the refresh (a window started while nothing records has
        #: no plan to build, so this costs a start nothing)
        background, self.background_builds = self.background_builds, False
        try:
            self.refresh()
        finally:
            self.background_builds = background
        self._thread = threading.Thread(target=self._loop, name="simcoach-overlay", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)


# ---------------------------------------------------------------------------------- the app's one
_FEED: Feed | None = None
_LOCK = threading.Lock()


def current() -> Feed | None:
    return _FEED


def start(read_state: Callable[[], Mapping[str, Any]],
          sessions_dir: Callable[[], Path] | None = None,
          settings: Callable[[], Mapping[str, Any]] | None = None) -> Feed:
    """Start the one feed the server hands to overlays. Called once, from the app's own start-up.

    `read_state` is required and has no default on purpose: the fallback was `core.serve.service_state`,
    and importing the server from a feed that a window started as `__main__` loaded a second copy of it.
    """
    global _FEED
    with _LOCK:
        if _FEED is not None:
            return _FEED
        _FEED = Feed(read_state, sessions_dir, settings=settings, background_builds=True).start()
        return _FEED


def stop() -> None:
    global _FEED
    with _LOCK:
        feed, _FEED = _FEED, None
    if feed is not None:
        feed.stop()


def answer(now_s: float | None = None) -> dict[str, Any]:
    """What the endpoint returns. Without a running feed it says so instead of guessing."""
    feed = _FEED
    if feed is None:
        return nothing_yet(now_s=now_s,
                           why="Sim Coach has not started working out its overlay values")
    return feed.answer(now_s=now_s)
