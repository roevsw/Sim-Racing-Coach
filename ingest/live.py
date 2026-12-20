"""Live values while a session is being recorded (the driver's L1).

The lap clock measures **time on track**: a gap with no frame in it counts (the recorder lost those
frames, but the car was moving), and only spans in which the game was *paused* are subtracted. The
rig's local fix subtracted every gap instead, which read 4.5 s short on the reproduced timeline.
"""

from __future__ import annotations

from typing import Any

from laps.classify import DEFAULT as CLASSIFY
from laps.split import OUT_LAP_START_M

#: The speed a lap that begins away from the line must begin at to be a link and not a reset.
LINK_MIN_KMH = CLASSIFY.link_min_kmh

#: G21 item 10 (the live car dot): how far apart the points of the little map are, and how many of
#: them are kept. 20 m is finer than the 190 px map can show, and 400 points keep the whole session's
#: outline once the step doubles (a 25 km Nordschleife lap is 1,250 points at 20 m: the map thins
#: itself to 40 m on the second lap and 80 m on the fourth). The list is rebuilt on the page every
#: 2 s poll, so the size is a page cost as well — one point is about 20 bytes of JSON.
PATH_STEP_M = 20.0
PATH_MAX = 400


def with_recorded_laps(crossings: list[dict[str, Any]], laps: Any) -> list[dict[str, Any]]:
    """The finished laps with the recorder's word on them, once it has been given.

    At the line a lap has only this app's own stopwatch, up to 0.4 s beside the game's time on the rig.
    About a second later the recorder has written the lap down, with the time every page prints and
    whether it was valid; from then on those count here too.
    """
    written = {lap.number: lap for lap in laps}
    out = []
    for entry in crossings:
        lap = written.get(entry.get("n"))
        if lap is not None:
            entry = {**entry, "valid": bool(lap.valid)}
            if lap.time_s:
                entry["lap_time_s"] = round(float(lap.time_s), 3)
        out.append(entry)
    return out


class LiveTracker:
    def __init__(self) -> None:
        self.session_start: float | None = None
        self.last_frame: float | None = None
        self.lap_start: float | None = None
        self.paused_total = 0.0
        self.pause_started: float | None = None
        self.paused_at_lap_start = 0.0
        self.lap_index = 0
        self.lap_first_dist: float | None = None
        self.lap_first_kmh: float | None = None
        #: frames of this lap that lie before its first one: a link has none of them
        self.lap_behind = 0
        self.lap_dist_m: float | None = None
        self.speed_kmh: float | None = None
        self.air_temp_c: float | None = None
        self.track_temp_c: float | None = None
        self.rain_density: float | None = None
        self.compound_code: int | None = None
        self.crossings: list[dict[str, Any]] = []
        # G21 item 10: the car's place on the track, and the outline it has drawn so far. Empty on a
        # source that carries no x/z (SimHub through AMS2, B7) — the page then shows no map at all.
        # A session begins with a new `LiveTracker` (service `_open`/`_close_current_locked`), so one
        # drive's outline never appears on the next one's map.
        self.x_m: float | None = None
        self.z_m: float | None = None
        self.path_x: list[float] = []
        self.path_z: list[float] = []
        self.path_step_m = PATH_STEP_M
        #: the gear the driver is in, with shift cuts filled, and whether the box is in a real
        #: neutral — the rule `analysis.gears` uses for the chart and for the crash finding, applied
        #: to the live stream. One object per session, like everything else here.
        from analysis.gears import LiveNeutral

        self.gear = LiveNeutral()
        #: the brake pedal, 0 to 1, as the last frame had it. The gear hint is gated on it: a neutral
        #: while braking into a corner is the fault, a neutral on a straight is not.
        self.brake: float | None = None
        #: v0.4.10, additive like `brake`: the steering input (positive to the right, as the source
        #: publishes it) and the lateral acceleration in g, as the last frame had them. The spoken
        #: cue gate (`core.spoken_cues`) reads both to stay silent in heavy braking or turning; the
        #: recorder's own rule is unchanged and neither value is written into a drive's record.
        self.steering: float | None = None
        self.lat_g: float | None = None

    # -- pauses -----------------------------------------------------------------------
    def paused_so_far(self, now: float) -> float:
        span = 0.0 if self.pause_started is None else now - self.pause_started
        return self.paused_total + span

    def paused_frame(self, now: float) -> None:
        if self.pause_started is None:
            self.pause_started = now

    def poll(self, now: float, paused: bool) -> None:
        """Every loop iteration, frames or none, so a pause that ends without frames ends."""
        if paused:
            if self.pause_started is None and self.session_start is not None:
                self.pause_started = now
        elif self.pause_started is not None:
            self.paused_total += now - self.pause_started
            self.pause_started = None

    # -- frames -----------------------------------------------------------------------
    def frame(self, now: float, values: dict[str, Any]) -> None:
        if self.pause_started is not None:
            self.paused_total += now - self.pause_started
            self.pause_started = None
        if self.session_start is None:
            self.session_start = now
            self.lap_start = now
            self.lap_index = 1
        self.last_frame = now
        self._take(now, values)

    def crossing(self, now: float, values: dict[str, Any], *, short: bool = False) -> dict[str, Any]:
        """The lap that just closed. `short` is the recorder's answer for it
        (`ingest.recorder.Recorder.last_lap_short`): it stopped before the line, so it is an in-lap and
        never the run page's or the second screen's last or best timed lap (rig 2026-12-18)."""
        if self.lap_start is None or self.lap_index == 0:
            return {}
        lap_time = (now - self.lap_start) - (self.paused_so_far(now) - self.paused_at_lap_start)
        kind = "timed"
        # the frame that crossed the line is the next lap's, and it has been counted here already
        if self._left_the_line_behind() and self.lap_behind <= 1:
            kind = "link"
        elif (self.lap_index == 1 and self.lap_first_dist is not None
              and self.lap_first_dist > OUT_LAP_START_M):
            kind = "out"
        elif short:
            kind = "in"
        entry = {
            "n": self.lap_index,
            "type": kind,
            "lap_time_s": round(max(0.0, lap_time), 3),
            "lap_dist_m": None if self.lap_dist_m is None else round(self.lap_dist_m, 1),
        }
        self.crossings.append(entry)
        self.lap_index += 1
        self.lap_start = now
        self.paused_at_lap_start = self.paused_so_far(now)
        self.lap_first_dist = None
        self.lap_first_kmh = None
        self.lap_behind = 0
        self.lap_dist_m = None
        self._take(now, values)
        return entry

    def on_link(self) -> bool:
        """Is the car between a layout's finish and its start now? Then its clock is not a lap's.

        The game's counter moved away from the line with the car driving, and the car has not come past
        the start since. After a reset the car stands (`laps.classify.Thresholds.link_min_kmh` has the
        measurement). The finished stretch is judged again by `laps.classify`, which also has the track's
        length and the game's verdict.
        """
        return self._left_the_line_behind() and self.lap_behind == 0

    def _left_the_line_behind(self) -> bool:
        return (self.lap_index > 1 and self.lap_first_dist is not None
                and self.lap_first_dist > OUT_LAP_START_M
                and self.lap_first_kmh is not None and self.lap_first_kmh >= LINK_MIN_KMH)

    def _take(self, now: float, values: dict[str, Any]) -> None:
        dist = values.get("lap_dist_m")
        if dist is not None:
            self.lap_dist_m = float(dist)
            if self.lap_first_dist is None:
                self.lap_first_dist = self.lap_dist_m
                first = values.get("speed_kmh")
                self.lap_first_kmh = None if first is None else float(first)
            elif self.lap_dist_m < self.lap_first_dist - OUT_LAP_START_M:
                self.lap_behind += 1
        speed = values.get("speed_kmh")
        if speed is not None:
            self.speed_kmh = float(speed)
        for name in ("air_temp_c", "track_temp_c", "rain_density"):
            value = values.get(name)
            if value is not None:
                setattr(self, name, float(value))
        code = values.get("tyre_compound_code_fl")
        if code is not None:
            self.compound_code = int(code)
        self.gear.take(now, self.lap_dist_m, values.get("gear"), values.get("clutch"))
        pedal = values.get("brake")
        if pedal is not None:
            try:
                self.brake = float(pedal)
            except (TypeError, ValueError):
                pass
        steering = values.get("steering")
        if steering is not None:
            try:
                self.steering = float(steering)
            except (TypeError, ValueError):
                pass
        lat_g = values.get("lat_g")
        if lat_g is not None:
            try:
                self.lat_g = float(lat_g)
            except (TypeError, ValueError):
                pass
        x, z = values.get("x_m"), values.get("z_m")
        if x is not None and z is not None:
            self.x_m, self.z_m = float(x), float(z)
            self._note_position()

    def _note_position(self) -> None:
        """Add the car's place to the outline when it has moved a step, thinning when it is full.

        Called from the frame thread, so it must stay trivial: one subtract, one compare, and an
        append every 20 m of driving (about 13 appends a second at 260 km/h).
        """
        x, z = self.x_m, self.z_m
        if x is None or z is None:
            return
        if self.path_x:
            dx, dz = x - self.path_x[-1], z - self.path_z[-1]
            if dx * dx + dz * dz < self.path_step_m * self.path_step_m:
                return
            if len(self.path_x) >= PATH_MAX:
                # a session is longer than one lap: keep every other point and double the step, so
                # the whole drive stays on the page at a coarser resolution instead of stopping at
                # the first 400 points
                self.path_x = self.path_x[::2]
                self.path_z = self.path_z[::2]
                self.path_step_m *= 2.0
                if len(self.path_x) >= PATH_MAX:
                    return
        self.path_x.append(x)
        self.path_z.append(z)

    # -- output -----------------------------------------------------------------------
    def snapshot(self, now: float | None = None) -> dict[str, Any]:
        if self.session_start is None or self.last_frame is None or self.lap_start is None:
            return {"lap": None, "lap_dist_m": None, "speed_kmh": None, "lap_time_s": None, "link": False,
                    "recording_s": None, "crossings": [], "air_temp_c": None,
                    "track_temp_c": None, "rain_density": None, "compound_code": None,
                    "has_positions": False, "x_m": None, "z_m": None,
                    "path_x": [], "path_z": [], "raw_gear": None, "gear": None,
                    "neutral": False, "neutral_s": 0.0, "neutral_at_m": None, "brake": None,
                    "steering": None, "lat_g": None}
        at = self.last_frame
        paused = self.paused_so_far(at)
        lap_time = (at - self.lap_start) - (paused - self.paused_at_lap_start)
        wall = at if now is None else max(at, now)
        return {
            "lap": self.lap_index,
            "lap_dist_m": None if self.lap_dist_m is None else round(self.lap_dist_m, 1),
            "speed_kmh": None if self.speed_kmh is None else round(self.speed_kmh, 1),
            "lap_time_s": round(max(0.0, lap_time), 3),
            "link": self.on_link(),
            "recording_s": round(max(0.0, wall - self.session_start), 3),
            "crossings": [dict(entry) for entry in self.crossings],
            "air_temp_c": self.air_temp_c,
            "track_temp_c": self.track_temp_c,
            "rain_density": self.rain_density,
            "compound_code": self.compound_code,
            # G21 item 10: additive (CONTRACT §10: a client ignores a key it does not know). The
            # page's existing 2 s poll asks for this; nothing here makes the poll more frequent.
            "has_positions": bool(self.path_x) or self.x_m is not None,
            "x_m": None if self.x_m is None else round(self.x_m, 1),
            "z_m": None if self.z_m is None else round(self.z_m, 1),
            "path_x": [round(value, 1) for value in self.path_x],
            "path_z": [round(value, 1) for value in self.path_z],
            #: additive, like `x_m` above: the gear the driver is in with shift cuts filled, and
            #: whether the box is in a real neutral. An overlay's gear hint must use `gear`, or it
            #: flashes on every downshift (AMS2 reads 0 for a moment at each one).
            **self.gear.snapshot(),
            "brake": None if self.brake is None else round(self.brake, 3),
            #: v0.4.10, additive: the steering input and the lateral acceleration in g, for the
            #: spoken cue gate. A source that does not report one leaves it None, never 0.
            "steering": None if self.steering is None else round(self.steering, 3),
            "lat_g": None if self.lat_g is None else round(self.lat_g, 3),
        }
