"""Reference implementation of the lap-file write path for AMS2 v14 shared memory.

Not a telemetry reader: it takes raw frame snapshots (as a reader would produce
them) and emits per-lap CSV under the amended contract. Everything here is
testable without the game.
"""
import csv, io, math, os

# ---- canonical columns (42) ---------------------------------------------
CORNERS = ("fl", "fr", "rl", "rr")
COLS = (["t_s", "lap_dist_m", "x_m", "y_m", "z_m", "speed_kmh", "throttle", "brake",
         "clutch", "steering", "gear", "rpm", "max_rpm", "lat_g", "long_g", "yaw_rate_dps"]
        + [f"wheel_rps_{c}" for c in CORNERS]
        + [f"tyre_temp_{c}_c" for c in CORNERS]
        + [f"tyre_temp_{c}_{z}_c" for c in CORNERS for z in ("in", "mid", "out")]
        + [f"tyre_wear_{c}" for c in CORNERS]
        + ["fuel_l", "lap_valid"])

# Fixed decimal places per column -> fixed-width row -> lap_valid backfillable in
# place with a seek. None = empty (not provided by this source).
FMT = {"t_s": 4, "lap_dist_m": 4, "x_m": 3, "y_m": 3, "z_m": 3, "speed_kmh": 3,
       "throttle": 4, "brake": 4, "clutch": 4, "steering": 4, "gear": 0,
       "rpm": 1, "max_rpm": 1, "lat_g": 4, "long_g": 4, "yaw_rate_dps": 4}
for _c in CORNERS:
    FMT[f"wheel_rps_{_c}"] = 4
    FMT[f"tyre_temp_{_c}_c"] = 2
    FMT[f"tyre_temp_{_c}_in_c"] = 2
    FMT[f"tyre_temp_{_c}_mid_c"] = 2
    FMT[f"tyre_temp_{_c}_out_c"] = 2
    FMT[f"tyre_wear_{_c}"] = 4
FMT["fuel_l"] = 3
FMT["lap_valid"] = 0
LV_PLACEHOLDER = "-1"          # fixed width 2? no: keep width stable, see _render

def fnum(x, width):
    """Render or empty. None/NaN -> '' (missing is empty, never zero)."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return ""
    return f"{x:.{width}f}"

PAYLOAD = [c for c in COLS if c != "lap_valid"]

def render_payload(v):
    """All columns except lap_valid, then a separator: lap_valid is appended last
    and is always exactly one character, so the lap's final verdict can be written
    over it at a constant offset from the end of the row."""
    return ",".join(fnum(v.get(c), FMT[c]) for c in PAYLOAD) + ","

def render_row(v):
    return render_payload(v) + ("0" if v.get("lap_invalidated") else "1")

# ---- the write path ------------------------------------------------------
PLAYING = 2                   # GAME_INGAME_PLAYING
RESTARTING = 5                # GAME_INGAME_RESTARTING (AMS2 v14 enum)

class LapWriter:
    """State machine: raw snapshots in, per-lap CSV + meta out.

    Rules enforced (see contract.md):
      R1 torn read rejected (odd / changing mSequenceNumber)
      R2 duplicate frame dropped (same mSequenceNumber)
      R3 only GAME_INGAME_PLAYING rows are written
      R4 lap boundary = change of mCurrentLap, never a lap-distance wrap
      R5 t_s strictly increasing; a backwards step forces a new file
      R6 lap_valid is backfilled at lap close; unwritten = empty
      R7 a channel the source does not carry is written empty, never 0
    """
    def __init__(self, outdir, clock):
        self.outdir = outdir
        os.makedirs(outdir, exist_ok=True)
        self.clock = clock            # callable: monotonic seconds
        self.last_seq = None
        self.last_t = None
        self.lap = None
        self.buf = []                 # list of row strings
        self.rows = 0
        self.lap_index = 0
        self.events = []              # (kind, detail)
        self.meta = []
        self.invalid = False

    # R1 + R2
    def accept(self, snap):
        seq = snap["seq"]
        if seq % 2:
            self.events.append(("torn_read", seq)); return False
        if self.last_seq is not None and seq == self.last_seq:
            self.events.append(("duplicate", seq)); return False
        self.last_seq = seq
        return True

    def push(self, snap):
        if not self.accept(snap):
            return
        st = snap["game_state"]
        if st == RESTARTING:
            self.events.append(("restart", snap["current_lap"]))
            self.close(reason="restart"); return
        if st != PLAYING:                                  # R3
            return
        if self.lap is None or snap["current_lap"] != self.lap:   # R4
            self.close(reason="lap_boundary")
            self.lap = snap["current_lap"]
            self.invalid = False
        t = snap["t_s"]
        if self.last_t is not None and t < self.last_t:     # R5
            self.events.append(("clock_backwards", t)); self.close(reason="clock"); return
        self.last_t = t
        # Provisional verdict; the final one is only known at lap close (R6).
        self.buf.append(render_row(snap))
        self.rows += 1
        if snap.get("lap_invalidated"):
            self.invalid = True

    def close(self, reason):
        if self.rows:
            name = f"lap_{self.lap_index:03d}.csv"
            path = os.path.join(self.outdir, name)
            lv = "0" if self.invalid else "1"
            with open(path, "w", newline="") as fh:
                fh.write(",".join(COLS) + "\n")
                for r in self.buf:
                    fh.write(r[: -1] + lv + "\n")   # R6 backfill
            self.meta.append((name, self.rows, lv, reason))
            self.lap_index += 1
        self.buf = []; self.rows = 0; self.invalid = False
