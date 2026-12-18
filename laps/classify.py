"""Why a lap is invalid — a verdict per lap, from the rows of that lap only.

The driver asked for a reason, not a boolean (FIX-LIST item 7):

    invalid – crashed · invalid – warm-up / out-lap · invalid – pit entry ·
    invalid – pit exit · invalid – track limits · restart

AMS2 does not say *why* it invalidated a lap. It says *that* it did, on an exact row
(`lap_valid` flips), and it records the channels that let us say where and what the car was
doing there. So this module separates two kinds of statement:

* **measured** — the lap starts in the pit lane, contains a stop of 40 s, ends 133 m before the
  line at 59 km/h with all four wheels on road, shows `lap_valid = 0` from row 0, …
* **inferred** — `crashed`, and `track_limits` when the flip and the off-track wheels merely
  coincide. Both carry `confidence` and the evidence that produced it.

Nothing here invents a channel. A channel a lap does not carry is skipped and named in
`evidence["unavailable_evidence"]` (§13 D1, D2). No car- or track-specific constant appears:
every threshold is a fraction of the lap, a speed, or a duration (`Thresholds`).

Facts this file is built from, all measured on the 2026-11-29 drives (§16, FIX-LIST):

* A session restart shows as **stationary → gap → stationary at a much smaller distance**
  (`raw.csv.gz` rows 10835→10841 of the 16:03 drive: t 254.6 s, d 12 383.3 m, v 0; 6 s gap;
  t 260.8 s, d **297.6 m**, v 0). AMS2's lap counter stayed at 1, so the counter is *not* the
  signal — and on the 11:34 drive it went **3 → 1** (raw row 82→83, 8.932 s gap, d 872.078 →
  297.601 m, v 0.50 → 0.00, wheels on road), the same event seen from the other side.
* A pit entry flips `lap_valid` near the end of the lap while the wheels are on road: 16:03
  drive, row 90700, lap 5, **25 256 m at 59 km/h, all four wheels on road** (of a 25 389 m
  lap = 0.52 % before the line); the pit box of that layout is 297.6 m *after* the line.
* Per-wheel terrain is recorded (`terrain_fl…rr`), type #11, 0..50: 0 ROAD, 7 GRASS,
  8 GRAVEL, 10 RUMBLE_STRIPS, 11 DRAINS, 26 GRASSCRETE, 40/41 RUMBLES, 46 RUNOFF_ROAD,
  47 ILLEGAL_STRIP, 49 PAINT_CONCRETE_ILLEGAL. **AMS2 does not invalidate for terrain**: on
  the 16:03 drive the car spent 1 338 wheel-samples on grass, 1 361 on run-off and 45 on
  gravel and no lap was invalidated for any of them. Terrain therefore explains a flip only
  when it coincides with it, and never creates an invalidity by itself.

Integration (§2 R2: additive only, `format_version` stays 1): every lap entry in
`session.json` gains two keys and keeps every existing one —

    "invalid_reason": "pit_entry",
    "invalid_reason_detail": {"confidence": 0.8, "evidence": {...}}

`LapClassification.session_json_fields()` returns exactly that pair. `core/session.py`
`meta_to_dict` writes it, `meta_from_dict` reads it back (an older folder simply has no key, so
the reader falls back to `valid`/`type`), and `summary()` chooses its best lap among `usable`
laps instead of among `type == "timed" and valid` — which is FIX-LIST item 2, the invalid
687 s lap compared against the best.

Stdlib only, no I/O: callable on a fixture with no game, no network and no GUI (§13 D6).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

__all__ = [
    "GENERIC_KIND_WHY",
    "IMPACT_TEXT",
    "IN_LAP_WHY",
    "NOT_VALID_WHY",
    "OUT_LAP_WHY",
    "PIT_WORDS",
    "PLAUSIBLE_MAX_KMH",
    "REASONS",
    "SESSION_BEST_SLACK",
    "REASON_LABELS",
    "ShownTime",
    "StatedLap",
    "TIME_NOTE_MIN_S",
    "Thresholds",
    "LINK_TEXT",
    "LapClassification",
    "RestartEvent",
    "RowValidity",
    "Stop",
    "best_stated_entry",
    "best_stated_lap",
    "classify_lap",
    "classify_session",
    "delta_to_best",
    "detail_of",
    "ends_short_of_line",
    "find_restart",
    "find_restarts",
    "find_stops",
    "impossible_lap_time",
    "infer_crash",
    "invalid_label",
    "is_restart_boundary",
    "is_restart_reason",
    "lap_kind",
    "lap_validity",
    "pit_lane_start",
    "plausible_lap_floor_s",
    "session_json_fields",
    "shown_lap_time",
    "split_at_restarts",
    "state_sentence",
    "stated_lap",
    "validity_text",
]

#: The driver's vocabulary, exactly (FIX-LIST item 7); `None` is "nothing wrong with the lap".
REASONS: tuple[str | None, ...] = (
    "crashed",
    "crashed_restart",
    "restart",
    "warm_up",
    "pit_entry",
    "pit_exit",
    "track_limits",
    "game_invalid",
    "paused",
    "link",
    None,
)

#: What a page prints for a **link**: the road from the finish back to the start on a layout whose
#: finish is not its start. It is not a lap, so it is not an invalid one either.
LINK_TEXT = "not a lap – from the finish to the start"
#: ...and what a sentence calls one ("lap 3 is the stretch from the finish to the start").
LINK_KIND = "stretch from the finish to the start"

#: What the session page prints. `restart` deliberately does not say "invalid": the lap is not
#: a lap at all, the session started again inside it.
REASON_LABELS: dict[str, str] = {
    "crashed": "invalid – crashed (inferred)",
    #: a crash the driver answered with a restart: both happened inside one lap, and the driver
    #: asked for both words (FIX-LIST item 7 + C6). Measured on the 16:03 drive, lap 1 (crash at
    #: 12,379 m, −14.2 g, then the session reset to the pit box) and lap 7 (Kallenhard, 10,498 m).
    "crashed_restart": "invalid – crashed, restarted",
    "restart": "restart",
    "warm_up": "invalid – warm-up / out-lap",
    "pit_entry": "invalid – pit entry",
    "pit_exit": "invalid – pit exit",
    "track_limits": "invalid – track limits",
    "game_invalid": "invalid – the game invalidated this lap",
    #: G4: the recording stood still for minutes inside the lap. The lap's number is real — the two
    #: crossings happened — but the time between them is mostly a menu or a stall, so it is not a lap
    #: time the driver can chase and it is never compared. Measured on the rig's 28-lap Monza drive:
    #: lap 22 reads 291.955 s with 171 s of standstill, lap 7 2 183 s with 2 056 s.
    "paused": "invalid – paused (the recording stood still)",
    "link": LINK_TEXT,
}

#: The reasons that say "the session started again inside this lap". Both end a lap and both make
#: the *next* lap the warm-up out-lap, so every test that asks "did a restart happen here?" asks this.
RESTART_REASONS: tuple[str, ...] = ("restart", "crashed_restart")

#: The reasons that are a verdict about **the recording the rows came from** — where that window
#: started, whether the session reset inside the lap or on its boundary, whether its clock stood still
#: — and not about the lap the car drove. A second window that recorded the whole lap must not inherit
#: one: the rig's 14:37 SimHub lap 1 is a 79.402 s out-lap from the pit exit, the native 14:38 window
#: started inside that lap and its reader calls its own 1.970 s of rows `restart` — a statement about
#: the native recording, which is not true of the lap the SimHub window recorded (G45 K4/K3).
RECORDING_REASONS: tuple[str, ...] = ("restart", "crashed_restart", "warm_up", "paused")

#: What the validity column prints when nothing states whether the game accepted the lap (G45). A
#: SimHub window passes on SimHub's `StatusDataBase.IsLapValid`, which each game's reader fills from its
#: own `GD_IsLapValid` and which `GameManagerBase` leaves at `true` when the game says nothing — so a
#: SimHub lap's `valid: true` is a default and not evidence, and the honest sentence is this one. The
#: lap's `valid` stays what the recording claims, so a drive recorded only through SimHub still gets a
#: best lap and an ideal lap (`laps.pb.qualifying` never reads this flag).
VALIDITY_NOT_KNOWN = "validity not known"

#: The prefix `core.contract.SourceId` gives a **SimHub window**. Its `lap_valid` cells are SimHub's
#: `StatusDataBase.IsLapValid`, which each game's reader fills from its own `GD_IsLapValid` and which
#: SimHub's base class leaves at `true` for a game that does not report one — so `true` there is a
#: default and not evidence. Measured on the rig's own 2026-11-29 evening: the SimHub flag disagreed
#: with the game's verdict on three of the four laps the two windows could pair (SimHub laps 3, 4, 5
#: invalid where native 13, 14, 15 are valid). So a SimHub flag may **take a lap's validity away** —
#: a `0` is a rejection that window saw — and it may not grant one; `laps.pb.record_answers` is where
#: the native copy of the same drive states it, lap by lap, where the two recordings show one lap.
SIMHUB_SOURCE = "simhub"


def validity_stated(source: str | None) -> bool:
    """Does a folder of this source state whether the **game** accepted each lap?

    `True` for a recording that is not a SimHub window at all — a native adapter reads the game's own
    flag, and a synthetic fixture or a replay states the only claim there is, with nothing better on
    the machine to check it against. `False` for a SimHub window: see `SIMHUB_SOURCE`.
    """
    return not str(source or "").strip().lower().startswith(SIMHUB_SOURCE)

#: G28: what a page prints beside a lap the game **accepted** and `analysis.crash` believes hit
#: something. It is an explanation, never an invalidity — "crashed" alone on a valid lap is the defect
#: the driver reported on 2026-12-01 (their Sebring ★ lap read `crashed` on Graphs and `valid` on the
#: Report) — and it is one sentence, used by every page (`state_sentence` below).
IMPACT_TEXT = "hit something, lap still valid"

#: The same explanation on a lap whose validity is **not known** (G45): the impact is still worth
#: showing — the driver's rule is that a crash is never hidden — but "lap still valid" is a claim
#: nothing on file makes, so the sentence says only what the analysis saw.
IMPACT_UNKNOWN_TEXT = "hit something"

#: The two sentences `stated_lap` writes when a lap is not usable for no reason other than being an
#: in- or an out-lap. They name the kind and nothing else, so a page that says the kind first does not
#: repeat them (G28: `in-lap; hit something, lap still valid`, not `in-lap; an in-lap or a lap the
#: recording stopped inside`).
OUT_LAP_WHY = "an out-lap: it includes the pit lane"
IN_LAP_WHY = "an in-lap or a lap the recording stopped inside"
GENERIC_KIND_WHY: tuple[str, ...] = (OUT_LAP_WHY, IN_LAP_WHY)

#: The sentence `stated_lap` writes when a lap is not valid for no reason on file (an invalid lap with
#: no `reason` key): the *verdict* and nothing a recording measured. A page whose answer is the verdict
#: of another window (G53, `laps.pb.record_answers`) drops this one when that window says the lap was
#: accepted, and it has to be able to name it: the 19:01 Report printed `valid` in the validity column
#: and `the lap is not valid` under "what happened" — one lap, two answers.
NOT_VALID_WHY = "the lap is not valid"

#: The driver's own words for the pit lane (G27's vocabulary), keyed by the classifier's reason. They
#: qualify the kind — `out-lap (pit exit)` — and are never printed alone beside a valid lap.
PIT_WORDS: dict[str, str] = {"pit_entry": "pit entry", "pit_exit": "pit exit"}


def lap_kind(lap_type: str | None, reason: str | None = None) -> str | None:
    """Which kind of lap this is, in the driver's words: `in-lap`, `out-lap (pit exit)` (G28).

    The kind is the authority's `type` (`out` | `timed` | `in`), and the pit word is the classifier's
    reason when it names the pit lane. A flying lap has no kind: `None`, so nothing is said about it
    beyond the impact it may carry. Read by `StatedLap.state_text` and by `laps.authority.lap_state`,
    so a page cannot name a lap's kind two ways.
    """
    if lap_type == "link":
        return LINK_KIND
    kind = {"in": "in-lap", "out": "out-lap"}.get(str(lap_type or ""))
    pit = PIT_WORDS.get(str(reason or ""))
    if kind and pit:
        return f"{kind} ({pit})"
    return kind or pit or None


def detail_of(why_not: str | None) -> str | None:
    """A lap's own detail — `why_not` minus the sentence that only names its kind (G28).

    `stated_lap` joins the reasons a lap is not a normal flying lap with `"; "`, and for an in- or an
    out-lap with nothing else wrong the whole sentence is `an out-lap: it includes the pit lane`. A
    page that already says `out-lap` must not say it twice, so the generic phrases are dropped and
    every real measurement (the physical floor, a fragment's coverage, a standstill) is kept.
    """
    pieces = [piece.strip() for piece in str(why_not or "").split("; ") if piece.strip()]
    detail = [piece for piece in pieces if piece not in GENERIC_KIND_WHY]
    return "; ".join(detail) or None


def is_restart_reason(reason: str | None) -> bool:
    """Is this reason a session restart (with or without a crash in front of it)?"""
    return reason in RESTART_REASONS


#: §6's type vocabulary. `valid`/`type` keep their §6 meaning; `usable` is the new question.
#: `link` is the road between the finish and the start on a layout where they are two places.
LAP_TYPES: tuple[str, ...] = ("out", "timed", "in", "link")

#: eTerrainType (SharedMemory.h, type #11). Kerbs are track; everything else listed is not.
KERB_TERRAINS = frozenset({10, 11, 40, 41})             # rumble strips, drains, rumbles
OFF_TRACK_TERRAINS = frozenset({7, 8, 26, 46, 47, 49})  # grass, gravel, grasscrete,
#                                                         run-off, illegal strip, illegal paint
WHEEL_COLUMNS = ("terrain_fl", "terrain_fr", "terrain_rl", "terrain_rr")
_OFF_TRACK_FLOATS = tuple(float(code) for code in sorted(OFF_TRACK_TERRAINS))   # LOCAL FIX L55
DAMAGE_COLUMNS = (
    "aero_damage",
    "engine_damage",
    "suspension_damage_fl",
    "suspension_damage_fr",
    "suspension_damage_rl",
    "suspension_damage_rr",
)
INERTIAL_COLUMNS = ("long_g", "lat_g", "yaw_rate_dps")


# ----------------------------------------------------------------------------------------------
# Thresholds — every one is a duration, a speed, or a fraction of the lap. No track constants.
# ----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Thresholds:
    """All tuning in one place (§4 A9: no car- or track-specific number anywhere else)."""

    #: a restart: the car did not move at either end of the gap (km/h)
    stationary_kmh: float = 2.0        # a restart can leave the car creeping: 0.502 km/h on the 11:34 drive
    #: ...the gap lasted at least this long (s). The two measured restarts: 6 s and 8.932 s. A
    #: pause is excluded by the stationary test, not by the gap: the 16.525 s pause in lap 2 of
    #: the 11:34 drive reads 66.9 km/h on both sides and covers 2.5 m.
    restart_min_gap_s: float = 2.0
    #: ...and the distance went backwards by more than this fraction of the lap seen so far. The
    #: restart lands at the pit box (297.6 m of 25 389 m = 1.2 %), so the jump is ~99 %.
    restart_jump_fraction: float = 0.5

    #: a stop long enough to be a pit stop rather than a slow corner (s)
    stop_min_s: float = 10.0
    #: a stop shorter than this does not confirm "the car came to rest" in a crash inference (s)
    stop_confirm_s: float = 1.5

    #: how close to either end of the lap the pit lane is (fraction of the lap). 5 % of the
    #: Nordschleife is 1 269 m; the measured pit box is 297.6 m after the line, the measured pit
    #: entry 133 m before it, the 11:34 pit lane 837 m..872 m after it (3.3 %..3.4 %).
    pit_window_fraction: float = 0.05
    #: the pit speed limiter: a car in the pit lane near the line is below this (km/h)
    pit_speed_kmh: float = 80.0

    #: a link (`_link_of`) begins at least this far round the track. Nordschleife tourist ends its
    #: timed lap at 19,090 m of 20,817 m, 0.917 of it.
    link_min_fraction: float = 0.75
    #: ...with the car driving (km/h). Measured over the 762 laps of 155 drives: 76 later laps begin
    #: more than 50 m from the line; 68 follow a reset and begin at 0 to 3 km/h, the 8 links at 258 to
    #: 271 km/h.
    link_min_kmh: float = 20.0

    #: window either side of an event in which corroboration is looked for (s)
    event_window_s: float = 3.0
    #: two or more wheels off the road at the flip is what "track limits" means
    track_limits_wheels: int = 2

    #: crash inference thresholds
    crash_decel_kmh: float = 60.0        # speed lost within crash_decel_window_s
    crash_decel_window_s: float = 1.0
    crash_brake_g: float = 1.5           # long_g under braking
    crash_lat_g: float = 2.0             # an impact or a spin, not a corner
    crash_yaw_dps: float = 60.0
    crash_damage_jump: float = 0.03      # any damage channel step (0..1 channels)
    crash_confidence: float = 0.5        # below this it is not called a crash

    #: §6: a final lap shorter than this fraction of the track did not complete
    complete_fraction: float = 0.95
    #: §6: an out lap starts further than this from the line (m) — `laps.split`'s constant
    out_lap_start_m: float = 50.0

    #: G4: a jump in the recorded `t_s` this long is not driving — the game sat in a menu, or the
    #: recording stalled. Same 120 s as `analysis.report.STALL_S`, which is what the page prints
    #: ("the recording stood still for 3 938 s inside this lap"), so the classifier's reason and the
    #: page's sentence can never disagree about which laps they are. The rig's own numbers: Monza
    #: lap 22 has 171 s of standstill in a 291.955 s lap; Monza lap 7 2 056 s in 2 183 s. A pause
    #: shorter than this (the 16.5 s of the 11:34 drive's lap 2) is measured and subtracted from the
    #: driven clock by `laps.split.paused_seconds`, and does not change the lap's type.
    stood_still_s: float = 120.0


DEFAULT = Thresholds()


# ----------------------------------------------------------------------------------------------
# Result type
# ----------------------------------------------------------------------------------------------


@dataclass
class LapClassification:
    """One lap's verdict. `valid` is the game's (§6); `usable` is what the analysis may compare."""

    number: int
    type: str
    valid: bool
    reason: str | None = None
    confidence: float | None = None
    evidence: dict[str, Any] = field(default_factory=dict)
    unsupported: list[str] = field(default_factory=list)
    #: False for a lap file the recorder left without rows carrying both distance and time —
    #: the rig's `EmptyLap` (item 1). Such a lap is reported, never raised, and never compared.
    readable: bool = True

    @property
    def usable(self) -> bool:
        """May this lap be a reference, a best lap, or the lap the page opens on?"""
        return (self.readable and self.valid and self.type == "timed"
                and self.reason is None)

    @property
    def label(self) -> str | None:
        return invalid_label(self)

    def session_json_fields(self) -> dict[str, Any]:
        """The two additive keys (§2 R2, §14: an added optional field is 1.x)."""
        detail: dict[str, Any] = {"evidence": _jsonable(self.evidence)}
        if self.confidence is not None:
            detail["confidence"] = self.confidence
        if self.unsupported:
            detail["unsupported"] = list(self.unsupported)
        return {"invalid_reason": self.reason, "invalid_reason_detail": detail}

    def to_dict(self) -> dict[str, Any]:
        return {
            "number": self.number,
            "type": self.type,
            "valid": self.valid,
            "usable": self.usable,
            "reason": self.reason,
            "label": self.label,
            "readable": self.readable,
            "confidence": self.confidence,
            "evidence": _jsonable(self.evidence),
            "unsupported": list(self.unsupported),
        }


def invalid_label(classification: LapClassification) -> str | None:
    """The driver-facing string for a lap, or `None` when the lap is a valid timed lap."""
    if classification.reason is not None:
        if classification.reason == "paused":
            # G4: say how long it stood still — the number is what makes the lap time believable
            stood = (classification.evidence or {}).get("stood_still") or {}
            seconds = stood.get("s") if isinstance(stood, dict) else None
            if isinstance(seconds, (int, float)):
                return f"invalid – paused (the recording stood still for {float(seconds):.0f} s)"
        return REASON_LABELS[classification.reason]
    if classification.usable:
        return None
    if classification.type == "out":
        return REASON_LABELS["warm_up"]
    if classification.type == "in":
        return "invalid – incomplete lap"
    return None


# ----------------------------------------------------------------------------------------------
# Row access — a row is anything with .get or __getitem__; a value is a number, a string or empty
# ----------------------------------------------------------------------------------------------


def _raw(row: Any, key: str) -> Any:
    getter = getattr(row, "get", None)
    if getter is not None:
        try:
            return getter(key)
        except TypeError:                    # a pandas Series wants the default argued
            try:
                return getter(key, None)
            except Exception:                # pragma: no cover - defensive
                return None
    try:
        return row[key]
    except Exception:
        return None


def _num(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip()
        if text == "":
            return None
        try:
            number = float(text)
        except ValueError:
            return None
    return None if number != number else number        # NaN is empty (§3, §13 D1)


def _column_list(values: Any, length: int) -> list[Any]:
    """One already-parsed column, as `column()` would answer it — `None` stays the empty answer.

    A list is taken as the reader gave it (the two readers beside this module parse a cell into a
    `float` or a `None` and nothing else, so there is no NaN to look for and no second pass to pay
    for). Anything else is a numpy column: one C-level copy, and only a column that actually holds an
    empty cell is walked again to turn its NaN into `None` — the §13 D1 rule, which is not a rule a
    page may see broken.
    """
    if values is None:
        return [None] * length
    if isinstance(values, list):
        out = values
    else:
        import numpy as np

        array = values
        out = array.tolist()
        if getattr(array, "dtype", None) is not None and array.dtype.kind == "f" \
                and bool(np.isnan(array).any()):
            out = [None if value != value else value for value in out]
    if len(out) == length:
        return out
    if len(out) > length:
        return out[:length]
    return list(out) + [None] * (length - len(out))


#: `_Columns`' own name for each channel of a lap — the one table a reader that already holds the
#: channels as columns (a lap's store, a parsed stream) uses to hand them over without one `_num`
#: call and one `_raw` per cell. Every entry is a name `core.contract` puts in a lap file.
_COLUMN_ATTRS: tuple[tuple[str, str], ...] = (
    ("t_s", "t"), ("lap_dist_m", "dist"), ("speed_kmh", "speed"), ("lap_valid", "lap_valid"),
    ("long_g", "long_g"), ("lat_g", "lat_g"), ("yaw_rate_dps", "yaw"),
    ("brake", "brake"), ("throttle", "throttle"), ("gear", "gear"), ("in_pit", "in_pit"),
    # the game's lap counter, asked by a restart's corroboration only
    ("lap", "counter"),
)


class _Columns:
    """The channels one lap carries, as lists aligned with `rows`.

    Two ways in, one shape out. `_Columns(rows)` reads a column out of every row (`column()`), one
    `_num` call per cell — the only read this class had until v0.3.33, and the measured cost of a cold
    History: **178.8 million** `_num` calls and as many `_raw` calls on the rig's 37 drives, 16.5 s of
    the 52.9 s the page spent (`2026-12-03_speed-analysis.md` §1, this release's A2). `from_columns`
    takes the same channels as the columns they already are — a lap file's store keeps every channel
    as the number the text reader parses out of the same cell (`laps.columns`), and a parsed stream
    can keep its channels as it parses — so no cell is converted twice.

    `rows` stays beside the columns wherever the caller has them: the restart signature asks for the
    game's lap counter, and `find_restarts`' own scan is over columns now, but `is_restart_boundary`
    is a row-level function the recorder calls at the line.
    """

    __slots__ = ("rows", "length", "t", "dist", "speed", "lap_valid", "long_g", "lat_g", "yaw",
                 "brake", "throttle", "gear", "terrain", "damage", "in_pit", "counter", "complete",
                 "_off_rows")

    def __init__(self, rows: Sequence[Any]) -> None:
        self.rows = rows
        self.complete = False              # LOCAL FIX L46: see `from_columns`
        self.length = len(rows)
        self.t = self.column("t_s")
        self.dist = self.column("lap_dist_m")
        self.speed = self.column("speed_kmh")
        self.lap_valid = self.column("lap_valid")
        self.long_g = self.column("long_g")
        self.lat_g = self.column("lat_g")
        self.yaw = self.column("yaw_rate_dps")
        self.brake = self.column("brake")
        self.throttle = self.column("throttle")
        self.gear = self.column("gear")
        self.terrain = {name: self.column(name) for name in WHEEL_COLUMNS}
        self.damage = {name: self.column(name) for name in DAMAGE_COLUMNS}
        self.in_pit = self.column("in_pit")
        self.counter = self.column("lap")

    @classmethod
    def from_columns(cls, columns: Mapping[str, Sequence[Any]], *,
                     rows: Sequence[Any] | None = None, complete: bool = False) -> "_Columns":
        """The same channels, from columns a reader has already parsed — no cell converted twice.

        Each `column` is a sequence of numbers and `None` with **no NaN** (§13 D1: an empty cell is
        `None`, never a value a page prints), which is what `laps.columns.Store.values` and the two
        readers beside this one hand over. A channel the reader did not carry is `None` at every row,
        exactly as `column()` answers for a key the rows do not have — which is what keeps a lean
        read's `unavailable_evidence` the list it always was.
        """
        self = cls.__new__(cls)
        length = 0
        for values in columns.values():
            length = len(values)
            break
        self.rows = () if rows is None else rows
        #: LOCAL FIX L46 (rig 2026-12-10): `complete` says these channels are **every** channel this
        #: class has, read from a lap record's arrays (`laps.read._record_channels`) — so a part of
        #: the lap can be handed on as channels (`part`) where a list of rows used to be cut. A lean
        #: read's channels are not complete, and it behaves exactly as it did.
        self.complete = bool(complete)
        #: the lap's own row count — **not** `len(self.rows)`: a lap read from its store has the
        #: channels and no row dicts at all, and `__len__` answering 0 there made `classify_lap`
        #: report every such lap as "fewer than 2 rows" (found by comparing the lean read against the
        #: full one on the 37-drive pool: 64 laps of 10 drives came back `in`, unreadable).
        self.length = length
        for name, attr in _COLUMN_ATTRS:
            setattr(self, attr, _column_list(columns.get(name), length))
        self.terrain = {name: _column_list(columns.get(name), length) for name in WHEEL_COLUMNS}
        self.damage = {name: _column_list(columns.get(name), length) for name in DAMAGE_COLUMNS}
        return self

    def column(self, key: str) -> list[float | None]:
        return [_num(_raw(row, key)) for row in self.rows]

    def part(self, start: int, stop: int | None = None) -> "_Columns":
        """Rows `start..stop` of this lap as channels — what `_Columns(rows[start:stop])` would be.

        LOCAL FIX L46: only for a table whose channels are `complete`. Every channel is cut at the
        same two rows, so the part holds exactly the cells the row slice held.
        """
        part = _Columns.__new__(_Columns)
        cut = slice(start, stop)
        part.rows = self.rows[cut] if self.rows else ()
        part.complete = self.complete
        for _name, attr in _COLUMN_ATTRS:
            setattr(part, attr, getattr(self, attr)[cut])
        part.terrain = {name: values[cut] for name, values in self.terrain.items()}
        part.damage = {name: values[cut] for name, values in self.damage.items()}
        part.length = len(part.t)
        return part

    def rows_or_part(self, start: int, stop: int | None = None) -> Any:
        """What a caller that cut `rows[start:stop]` is given: the rows when this lap has them, the
        same cells as channels when it has every channel and no rows, an empty list otherwise (a
        lean read, as before)."""
        if self.rows:
            return list(self.rows[start:stop])
        if self.complete:
            return self.part(start, stop)
        return []

    def __len__(self) -> int:
        return self.length

    def count(self, column: Iterable[float | None]) -> int:
        if type(column) in (list, tuple):           # LOCAL FIX L55: the same count, without a loop
            return len(column) - column.count(None)
        return sum(1 for value in column if value is not None)

    # -- small helpers -------------------------------------------------------------------------
    @staticmethod
    def first(column: Sequence[float | None]) -> float | None:
        for value in column:
            if value is not None:
                return value
        return None

    @staticmethod
    def last(column: Sequence[float | None]) -> float | None:
        for value in reversed(column):
            if value is not None:
                return value
        return None

    @staticmethod
    def max_seen(column: Sequence[float | None]) -> float:
        best = 0.0
        for value in column:
            if value is not None and abs(value) > abs(best):
                best = value
        return best

    def index_near(self, t: float) -> int:
        """The row closest to time `t` (rows are ordered by `t_s`, §4 A8)."""
        lo, hi = 0, len(self) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            value = self.t[mid]
            if value is None or value < t:
                lo = mid + 1
            else:
                hi = mid
        return lo

    def wheels_off(self, index: int) -> int:
        """How many wheels are on a non-track surface at row `index`."""
        if index < 0 or index >= len(self):
            return 0
        known = self._wheels_off_rows()
        if known is not None:
            return known[index]
        count = 0
        for name in WHEEL_COLUMNS:
            value = self.terrain[name][index]
            if value is None:
                continue
            if int(round(value)) in OFF_TRACK_TERRAINS:
                count += 1
        return count

    def _wheels_off_rows(self) -> list[int] | None:
        """`wheels_off` for every row of the lap, worked out once — or `None` to ask row by row.

        LOCAL FIX L55 (rig 2026-12-10): the lap's four terrain columns are read in one pass and the
        answer kept, instead of one call per row per question (6.3 million calls in a 40-drive
        rebuild). The rule is `wheels_off`'s own: an empty cell counts for nothing, any other is
        rounded (`np.rint` rounds a half to the even number, as `round` does) and looked up in
        `OFF_TRACK_TERRAINS`. A column that is not a plain list of numbers and empties of the lap's
        own length — or holds a number that is not finite — is left to the row-by-row rule.
        """
        known = getattr(self, "_off_rows", None)
        if known is not None:
            return known or None                    # `False`: this lap is asked row by row
        import numpy as np

        length = len(self)
        total = None
        for name in WHEEL_COLUMNS:
            column = self.terrain[name]
            if type(column) is not list or len(column) != length:
                total = None
                break
            kinds = set(map(type, column))
            if not kinds <= {float, int, type(None)}:
                total = None
                break
            empty = column.count(None) if type(None) in kinds else 0
            cells = (np.array([np.nan if value is None else value for value in column], dtype=float)
                     if empty else np.array(column, dtype=float))
            if int(np.isfinite(cells).sum()) != length - empty:
                total = None                        # a NaN or an infinity that is a number
                break
            off = np.isin(np.rint(cells), _OFF_TRACK_FLOATS).astype(np.int64)
            total = off if total is None else total + off
        if total is None or not length:
            self._off_rows = False
            return None
        self._off_rows = total.tolist()
        return self._off_rows

    def off_track_rows(self) -> int:
        known = self._wheels_off_rows()
        if known is not None:
            return len(known) - known.count(0)
        return sum(1 for i in range(len(self)) if self.wheels_off(i) > 0)

    def window(self, index: int, seconds: float) -> range:
        center = self.t[index]
        if center is None:
            return range(max(0, index - 1), min(len(self), index + 2))
        lo = self.index_near(center - seconds)
        hi = min(len(self), self.index_near(center + seconds) + 1)
        return range(lo, max(hi, lo + 1))

    def unavailable_evidence(self) -> list[str]:
        """Which evidence this lap could not offer — named, never silently assumed (§13 D2)."""
        missing: list[str] = []
        if self.count(self.lap_valid) == 0:
            missing.append("lap_valid")
        if self.count(self.in_pit) == 0:
            missing.append("in_pit")
        if all(self.count(col) == 0 for col in self.terrain.values()):
            missing.append("terrain (per-wheel surface)")
        inertial = {"long_g": self.long_g, "lat_g": self.lat_g, "yaw_rate_dps": self.yaw}
        if all(self.count(inertial[name]) == 0 for name in INERTIAL_COLUMNS):
            missing.append("inertia (long_g, lat_g, yaw_rate_dps)")
        if all(self.count(col) == 0 for col in self.damage.values()):
            missing.append("damage (aero, engine, suspension)")
        if self.count(self.speed) == 0:
            missing.append("speed_kmh")
        return missing


# ----------------------------------------------------------------------------------------------
# The restart — stationary, gap, stationary somewhere else
# ----------------------------------------------------------------------------------------------


@dataclass
class RestartEvent:
    index: int                     # first row after the jump
    gap_s: float
    dist_before_m: float | None
    dist_after_m: float | None
    speed_before_kmh: float | None
    speed_after_kmh: float | None
    counter_before: int | None
    counter_after: int | None
    counter_decreased: bool
    t_before_s: float | None
    t_after_s: float | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "row": self.index,
            "gap_s": _round(self.gap_s),
            "dist_before_m": self.dist_before_m,
            "dist_after_m": self.dist_after_m,
            "speed_before_kmh": self.speed_before_kmh,
            "speed_after_kmh": self.speed_after_kmh,
            "counter_before": self.counter_before,
            "counter_after": self.counter_after,
            "counter_decreased": self.counter_decreased,
            "t_before_s": self.t_before_s,
            "t_after_s": self.t_after_s,
        }


def _counter(value: Any) -> int | None:
    number = _num(value)
    return None if number is None else int(round(number))


def _restart_of(d0: Any, d1: Any, v0: Any, v1: Any, t0: Any, t1: Any,
                counter_before: int | None, counter_after: int | None, *,
                seen: float, thresholds: Thresholds) -> RestartEvent | None:
    """The restart signature from six numbers — the one definition all three callers share.

    Extracted so that a reader holding **columns** (`_restart_in`) and a caller holding **rows**
    (`_restart_at`, and through it `is_restart_boundary`) ask the same rule. The numbers arrive
    already converted: `_num` answers `None` for an empty cell, and `_restart_of` takes `None`s.
    """
    if d0 is None or d1 is None or v0 is None or v1 is None or t0 is None or t1 is None:
        return None
    gap = t1 - t0
    if gap < thresholds.restart_min_gap_s:
        return None
    if v0 > thresholds.stationary_kmh or v1 > thresholds.stationary_kmh:
        return None
    if d1 >= d0:
        return None
    if d0 - d1 < thresholds.restart_jump_fraction * max(seen, d0):
        return None
    return RestartEvent(
        index=0,
        gap_s=gap,
        dist_before_m=_round(d0),
        dist_after_m=_round(d1),
        speed_before_kmh=_round(v0),
        speed_after_kmh=_round(v1),
        counter_before=counter_before,
        counter_after=counter_after,
        counter_decreased=(counter_before is not None and counter_after is not None
                           and counter_after < counter_before),
        t_before_s=_round(t0),
        t_after_s=_round(t1),
    )


def _restart_at(prev: Any, cur: Any, *, seen: float,
                thresholds: Thresholds) -> RestartEvent | None:
    """The restart signature between two **rows**, or `None`.

    `seen` is the largest distance before `prev` — the scale the backwards jump is measured on.
    """
    return _restart_of(_num(_raw(prev, "lap_dist_m")), _num(_raw(cur, "lap_dist_m")),
                       _num(_raw(prev, "speed_kmh")), _num(_raw(cur, "speed_kmh")),
                       _num(_raw(prev, "t_s")), _num(_raw(cur, "t_s")),
                       _counter(_raw(prev, "lap")), _counter(_raw(cur, "lap")),
                       seen=seen, thresholds=thresholds)


def _restart_in(columns: "_Columns", index: int, *, seen: float,
                thresholds: Thresholds) -> RestartEvent | None:
    """`_restart_at` on the columns at `index - 1` and `index` — no row dict is asked for anything.

    The same six channels and the same counter, out of the lists the reader built: this is the form
    the folder reader uses, and it is what makes the scan over a whole stream one pass instead of
    six `_raw`/`_num` pairs per row (10.3 million of them on the rig's 37 drives).
    """
    return _restart_of(columns.dist[index - 1], columns.dist[index],
                       columns.speed[index - 1], columns.speed[index],
                       columns.t[index - 1], columns.t[index],
                       _counter(columns.counter[index - 1]), _counter(columns.counter[index]),
                       seen=seen, thresholds=thresholds)


def _restart_candidates(columns: "_Columns", thresholds: Thresholds, *, running: bool
                        ) -> list[tuple[int, float]]:
    """`(index, seen)` for every row pair a restart **could** be at — a gap in time, then a slow row.

    The signature needs a gap in `t_s` of at least `restart_min_gap_s` first (`_restart_of`'s own
    order of tests), and the rows of a recording are one sample apart, so on the rig's 37 drives the
    gap test alone removes **all but a few hundred** of the 8.4 million row pairs. Testing it over
    the whole column in one C pass (`numpy.diff` over the time column) is the difference between a
    scan that costs 19 s of the cold History and one that costs a fraction of a second, and it cannot
    change an answer: a pair without the gap is a pair `_restart_of` returns `None` for.

    `running` is which `seen` the caller's rule uses, and the two in this module genuinely differ:

    * `find_restarts` measures the backwards jump against the **largest distance so far**
      (`max(0, d[0..index-1])`);
    * `is_restart_boundary`, and `laps.read._rows_span` through it, measure it against the
      **previous row's own distance** — the row-level function has no history to offer, and that is
      its documented answer. Both are computed here from the same column, so neither is a second
      reading of the rule.
    """
    length = len(columns)
    if length < 2:
        return []
    import numpy as np

    times = np.array([np.nan if value is None else value for value in columns.t], dtype=np.float64)
    gaps = np.diff(times)
    with np.errstate(invalid="ignore"):
        indexes = np.nonzero(gaps >= float(thresholds.restart_min_gap_s))[0]
    if indexes.size == 0:
        return []
    distances = np.array([np.nan if value is None else value for value in columns.dist],
                         dtype=np.float64)
    if running:
        # `seen` is `max(0, every distance before this row)` — the loop `find_restarts` used to run
        seen = np.fmax.accumulate(np.concatenate(([0.0], np.nan_to_num(distances,
                                                                       nan=0.0,
                                                                       posinf=0.0,
                                                                       neginf=0.0))))
    else:
        seen = np.nan_to_num(distances, nan=0.0, posinf=0.0, neginf=0.0)
    return [(int(index) + 1, float(seen[int(index)])) for index in indexes]



def is_restart_boundary(previous_row: Any, row: Any,
                        thresholds: Thresholds = DEFAULT) -> bool:
    """Does the session restart **between** these two rows?

    The case a per-lap `find_restart` cannot see: the restart row is the first row of the *next*
    lap, because AMS2's distance wrap and the reset look identical to `laps.split.CrossingRule`
    (a big backwards jump). The recorder has both rows at the crossing and asks this; the folder
    reader asks it across a lap-file boundary. Measured on the 16:03 drive, raw row 10,840 →
    10,841: t 254.711 → 260.777 (6.066 s), d 12 383.274 → 297.601 m, 0.0 → 0.2 km/h.
    """
    d0 = _num(_raw(previous_row, "lap_dist_m"))
    seen = d0 if d0 is not None else 0.0
    return _restart_at(previous_row, row, seen=seen, thresholds=thresholds) is not None


def ends_short_of_line(previous_row: Any, row: Any, length_m: Any,
                       thresholds: Thresholds = DEFAULT) -> bool:
    """Did the lap that ends at `previous_row` stop **before the line** (rig 2026-12-18)?

    `row` is the first row of the next lap, and `length_m` how far a whole lap runs (the layout's
    `lap_length_m` where the finish is not the start, else the track's length). The lap stopped short
    when the distance went **backwards** between the two rows from a place before `complete_fraction`
    of the lap: the car was put back in the pit box (or on the grid) part-way round. The drive of
    2026-12-18 02:47: 12,501 m of 25,389 m → 297.6 m with the car still rolling at 20 km/h, so the
    restart test above (a car standing on both sides) did not see it, and the half lap was written
    `timed`. The reader has always called such a lap an in-lap from its coverage (`stated_lap`); this
    is the same answer for whoever writes the lap list. A finish that is not the start (Nordschleife
    tourist, 19,090 m of 20,817 m) is not a jump back — the car drives on into the link — and with no
    length known nothing is claimed.
    """
    before = _num(_raw(previous_row, "lap_dist_m"))
    after = _num(_raw(row, "lap_dist_m"))
    length = _num(length_m)
    if before is None or after is None or after >= before:
        return False
    if length is None or length <= 0:
        return False
    return before < thresholds.complete_fraction * length


def find_restarts(rows: Sequence[Any], thresholds: Thresholds = DEFAULT) -> list[RestartEvent]:
    """Every session restart inside `rows`, in order — `find_restart`'s plural form.

    A whole raw stream can hold more than one (the 16:03 drive holds two: row 10,841 and row
    123,434), and the folder reader needs all of them: the first one lands *on* a lap boundary and
    the second one inside a lap, so neither a per-lap search nor a single global search finds both.

    The scan asks the six-channel signature only where a gap in `t_s` allows one
    (`_restart_candidates`): the rows, their order and the `seen` they are judged against are the
    ones the row-by-row walk produced, and on a recording sampled at 50 Hz that walk was 8.4 million
    `_restart_at` calls to find a handful of rows.
    """
    columns = rows if isinstance(rows, _Columns) else _Columns(rows)
    events: list[RestartEvent] = []
    for index, seen in _restart_candidates(columns, thresholds, running=True):
        event = _restart_in(columns, index, seen=seen, thresholds=thresholds)
        if event is not None:
            event.index = index
            events.append(event)
    return events


def restart_boundaries(rows: Sequence[Any], thresholds: Thresholds = DEFAULT) -> list[int]:
    """Where `is_restart_boundary` is true over `rows`, row index by row index — the same rows, faster.

    `laps.read._rows_span` asks this of a lap's own rows: the span is cut wherever the session
    restarted, and the row-level function it used to call converts six cells per row pair to answer
    `no` 99.99 % of the time (2.4 million pairs on the rig's 37 drives). The rule is
    `is_restart_boundary`'s — its `seen` is the previous row's own distance, not a running maximum —
    and `_restart_of` is the one place it is written down.
    """
    columns = rows if isinstance(rows, _Columns) else _Columns(rows)
    return [index for index, seen in _restart_candidates(columns, thresholds, running=False)
            if _restart_in(columns, index, seen=seen, thresholds=thresholds) is not None]


def find_restart(rows: Sequence[Any], thresholds: Thresholds = DEFAULT) -> RestartEvent | None:
    """The first session restart inside `rows`, or `None`.

    The signature, all four parts together, is what separates a restart from a pause, a lap
    crossing, a pit stop and a crash:

    * a gap in `t_s` of at least `restart_min_gap_s` (the recorder stops emitting while paused
      or loading, §4 A2, so time without rows is normal and is not itself an error);
    * the car stationary at *both* ends of the gap (a pause keeps the last speed: 66.9 km/h
      across 16.525 s on the 11:34 drive, covering 2.5 m);
    * `lap_dist_m` jumping **backwards** by more than half the lap seen so far (the car appears
      at the pit box, 297.6 m, from wherever the session died: 12 383.3 m on the 16:03 drive,
      872.078 m on the 11:34 one);
    * therefore it is not a lap crossing: a car that crosses the line moves forward, through it.

    The game's lap counter is corroboration only, never the trigger: it stayed at 1 across the
    16:03 restart, and on the 11:34 drive it fell 3 → 1 because it was stale from an earlier
    session. `RestartEvent.counter_decreased` records which of the two this was.
    """
    events = find_restarts(rows, thresholds)
    return events[0] if events else None


# ----------------------------------------------------------------------------------------------
# Stops, and where the pit lane is
# ----------------------------------------------------------------------------------------------


@dataclass
class Stop:
    start_idx: int
    end_idx: int
    duration_s: float
    dist_m: float | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "start_row": self.start_idx,
            "end_row": self.end_idx,
            "duration_s": _round(self.duration_s),
            "dist_m": self.dist_m,
        }


def find_stops(rows: Sequence[Any], thresholds: Thresholds = DEFAULT,
               min_seconds: float | None = None) -> list[Stop]:
    """Intervals where the car stood still (speed ≤ `stationary_kmh`).

    A pit stop is one of these and so is a car stopped against a barrier; which one it was is
    `infer_crash`'s question, not this function's.
    """
    columns = rows if isinstance(rows, _Columns) else _Columns(rows)
    limit = thresholds.stop_min_s if min_seconds is None else min_seconds
    stops: list[Stop] = []
    start: int | None = None
    for index in range(len(columns)):
        speed = columns.speed[index]
        still = speed is not None and speed <= thresholds.stationary_kmh
        if still and start is None:
            start = index
        elif not still and start is not None:
            _close_stop(columns, stops, start, index - 1, limit)
            start = None
    if start is not None:
        _close_stop(columns, stops, start, len(columns) - 1, limit)
    return stops


def _close_stop(columns: _Columns, stops: list[Stop], start: int, end: int, limit: float) -> None:
    t0, t1 = columns.t[start], columns.t[end]
    if t0 is None or t1 is None:
        return
    duration = t1 - t0
    if duration < limit:
        return
    stops.append(Stop(start_idx=start, end_idx=end, duration_s=duration,
                      dist_m=_round(columns.dist[start])))


def _lap_edge(distance: float | None, length: float, thresholds: Thresholds) -> str | None:
    """`"start"`, `"end"` or `None`: is this distance inside the pit-lane window at an edge?

    The pit lane straddles the start/finish line (measured: entry 133 m before it, box 297.6 m
    after it on the 16:03 drive; 837 m..872 m after it on the 11:34 one), so "near the line" is
    the only pit-lane test that does not need a track model.
    """
    if distance is None or length <= 0:
        return None
    window = thresholds.pit_window_fraction * length
    if 0.0 <= distance <= window:
        return "start"
    if distance >= length - window:
        return "end"
    return None


def pit_lane_start(columns: _Columns, *, length: float = 0.0,
                   thresholds: Thresholds = DEFAULT) -> dict[str, Any] | None:
    """Did this lap **begin in the pit lane**? The measured signature, or `None` (G8a, G16a).

    Rig report 2026-11-30 §2.2: the Imola native lap 1 begins in the pit box at 28 m and SimHub
    types it `out, pit_exit`, while this classifier called it `timed`. The reason is the gap the
    two older pit-lane tests leave open:

    * a `lap_valid` flip near the line at pit-lane speed (the pit *exit* seen on the 16:03 drive,
      lap 5's mirror image), and
    * a standstill of `stop_min_s` or more inside the pit-lane window (the box, 52.7 s on the
      16:03 drive, 3 940 s on its lap 8),

    both of which need something to *happen inside the lap*. A recording that opens with the car
    **already rolling out of the box** has neither: `stop_min_s` is not reached, so no stop, no
    `lap_valid` flip, and the only type rule for a first lap is "further than `out_lap_start_m`
    from the line means it began away from it" — and the box at 28 m is *nearer* the line than
    that, so the lap fell through to `timed`.

    The evidence that settles it is the speed where the lap's own rows begin, and it is evidence
    the two cases cannot share: a car that begins a lap **at the crossing** is at racing speed (the
    four measured first rows of the Nordschleife drives are 0.9 m to 3.2 m past the line at
    219..253 km/h), while a car that begins a lap in the **pit box** is at 0..pit-lane speed (11:34
    drive 871.9 m at 0.03 km/h; 16:03 drive 297.6 m at 0.03 km/h; lap 6 of the same drive −1.03 m
    at 52 km/h; Imola native lap 1 at 28 m; 1901 drive lap 2 at 297.6 m at 0.74 km/h).

    **Where "in the pit lane" is measured matters** (G16a, rig check 2026-11-30 §1). It used to be
    `out_lap_start_m` — 50 m either side of the line — and the box is *not* there: it is 297.6 m
    after the line on the Nordschleife (both Nordschleife drives begin a lap at exactly 297.6 m),
    so a lap that began in the box after the first lap could never be recognised, and the 1901
    drive's lap 2 — 0.74 km/h at 297.6 m — was typed `timed` by the Report while History, reading
    the standstill inside the window as a pit stop, called it `out`. The window the rest of the
    pit-lane code uses is `_lap_edge`'s (`pit_window_fraction`, 5 % of the lap: 1 269 m of the
    Nordschleife), and that is where a lap that begins at pit-lane speed began in the pit lane.
    A lap whose length is unknown (`length <= 0`) keeps the old 50 m rule: no track model, no
    guess (§13 D1).

    `below_pit_speed_until_m` is the corroboration the rig's own numbers show — the car covers
    28 m → 1 562 m at pit-lane speed on that Imola lap — and `stood_still_s` is how long the car
    was at rest before it got going (0.74 km/h for 5.7 s on the 1901 lap 2). Both are recorded, not
    required: a box the recording opened at already has no "first row above the limiter" to show.
    """
    start = columns.first(columns.dist)
    speed = columns.first(columns.speed)
    if start is None or speed is None:
        return None
    inside = (abs(start) <= thresholds.out_lap_start_m
              or (length > 0 and _lap_edge(start, length, thresholds) == "start"))
    if not inside:
        return None                      # at a crossing, or away from the pit lane: not the box
    if speed > thresholds.pit_speed_kmh:
        return None                      # a flying car at the line, not a pit lane
    until: float | None = None
    for index in range(len(columns)):
        value = columns.speed[index]
        if value is not None and value > thresholds.pit_speed_kmh:
            until = columns.dist[index]
            break
    still: float | None = None
    for index in range(len(columns)):
        value = columns.speed[index]
        if value is not None and value > thresholds.stationary_kmh:
            first = columns.t[0]
            if first is not None and columns.t[index] is not None:
                still = max(0.0, columns.t[index] - first)
            break
    return {
        "starts_at_m": _round(start),
        "speed_kmh": _round(speed),
        "below_pit_speed_until_m": _round(until),
        "stood_still_s": _round(still),
        "pit_speed_kmh": thresholds.pit_speed_kmh,
        "pit_window_m": (_round(thresholds.pit_window_fraction * length) if length > 0
                         else thresholds.out_lap_start_m),
        "why": ("the lap's first rows are in the pit lane at no more than pit-lane speed: the car "
                "came out of the pit lane, or the recording opened in the box (a crossing at "
                "racing speed is the other case, and its speed says so)"),
    }


# ----------------------------------------------------------------------------------------------
# Crash inference
# ----------------------------------------------------------------------------------------------


def infer_crash(rows: Sequence[Any], *, center: int | None = None,
                thresholds: Thresholds = DEFAULT,
                ended_in_restart: bool = False) -> dict[str, Any]:
    """Does the car look like it hit something? An **inference**, with its evidence attached.

    Four independent signals, none of which alone is a crash:

    ``stopped``      the car came to rest for at least `stop_confirm_s` inside the window;
    ``hard_decel``   it lost `crash_decel_kmh` within `crash_decel_window_s`, or pulled
                     `crash_brake_g` under braking (``long_g``);
    ``damage``       a damage channel stepped by `crash_damage_jump` inside the window (aero,
                     engine, suspension per wheel — recorded since 1.3, often absent);
    ``yaw_or_g``     |yaw rate| ≥ `crash_yaw_dps` or |lat_g| ≥ `crash_lat_g`: a spin or an
                     impact, which a corner does not produce.

    Wheels off the road in the window is evidence *against*: `classify_lap` then prefers
    `track_limits`, and the confidence is halved.

    ``confidence`` = 0.6 × (hit weight ÷ weight of the signals this lap can supply)
                   + 0.4 × (hit weight ÷ weight of all four)

    so a channel the game does not provide neither confirms nor denies, and four out of four
    caps at 0.95. Never raises; returns ``crashed: False`` when there is nothing to see.

    ``ended_in_restart`` is for the rows *before* a session reset, and it withdraws the two
    presumptions that do not survive one:

    * ``stopped`` is satisfied — the session was reset, so the car demonstrably came to rest —
      even when the reset row itself is outside these rows, which is always the case for a
      restart that lands on a lap boundary (16:03 drive, lap 1: the last row is the stop, the
      reset is lap 2's first row);
    * wheels off the road are no longer evidence *against*: `track_limits` explains a lap the
      game threw away, and no excursion explains a reset. Without this, the off-track halving
      defeated the verdict on exactly the lap the driver asked about — 16:03 lap 7 (Kallenhard
      1: −13.5 g, grass ×4, aero 0.73, `suspension_fr` 1.00) scored 0.35 and was not called a
      crash, because the car was on the grass it had just hit.
    """
    columns = rows if isinstance(rows, _Columns) else _Columns(rows)
    empty = {"crashed": False, "confidence": 0.0, "evidence": {}, "available": []}
    if len(columns) < 2:
        return empty
    if center is None:
        found = _biggest_decel(columns)
        center = 0 if found is None else found
    window = columns.window(center, thresholds.event_window_s)
    weights = {"stopped": 0.30, "hard_decel": 0.25, "damage": 0.25, "yaw_or_g": 0.20}
    hits: dict[str, bool] = {}
    available: list[str] = []
    evidence: dict[str, Any] = {"row": center, "window_s": thresholds.event_window_s}

    # stopped
    if columns.count(columns.speed):
        available.append("stopped")
        longest = 0.0
        for stop in find_stops(columns, thresholds, min_seconds=0.0):
            if stop.start_idx < window.stop and stop.end_idx >= window.start:
                longest = max(longest, stop.duration_s)
        hits["stopped"] = longest >= thresholds.stop_confirm_s or ended_in_restart
        evidence["stopped_s"] = _round(longest)

    # hard deceleration — speed loss per second, and the longitudinal g
    pairs = [(columns.t[i], columns.speed[i]) for i in window
             if columns.t[i] is not None and columns.speed[i] is not None]
    if len(pairs) >= 2:
        available.append("hard_decel")
        worst = 0.0
        for a in range(len(pairs)):
            for b in range(a + 1, len(pairs)):
                dt = pairs[b][0] - pairs[a][0]           # type: ignore[operator]
                if 0.0 < dt <= thresholds.crash_decel_window_s:
                    drop = pairs[a][1] - pairs[b][1]     # type: ignore[operator]
                    if dt < thresholds.crash_decel_window_s:
                        drop = drop * thresholds.crash_decel_window_s / dt
                    worst = max(worst, drop)
        min_long = min((columns.long_g[i] for i in window
                        if columns.long_g[i] is not None), default=None)
        hits["hard_decel"] = (worst >= thresholds.crash_decel_kmh
                              or (min_long is not None
                                  and min_long <= -thresholds.crash_brake_g))
        evidence["speed_drop_kmh_per_s"] = _round(worst)
        if min_long is not None:
            evidence["min_long_g"] = _round(min_long)

    # damage step
    if any(columns.count(columns.damage[name]) for name in DAMAGE_COLUMNS):
        available.append("damage")
        best = 0.0
        for name in DAMAGE_COLUMNS:
            column = columns.damage[name]
            if not columns.count(column):
                continue
            before = [column[i] for i in range(0, max(window.start, 1)) if column[i] is not None]
            base = min(before) if before else min(v for v in column if v is not None)
            peak = max((column[i] for i in window if column[i] is not None), default=base)
            best = max(best, (peak if peak is not None else 0.0) - (base if base else 0.0))
        hits["damage"] = best >= thresholds.crash_damage_jump
        evidence["damage_step"] = _round(best)

    # yaw rate / lateral g
    peak_yaw = max((abs(columns.yaw[i]) for i in window if columns.yaw[i] is not None),
                   default=None)
    peak_lat = max((abs(columns.lat_g[i]) for i in window if columns.lat_g[i] is not None),
                   default=None)
    if peak_yaw is not None or peak_lat is not None:
        available.append("yaw_or_g")
        hits["yaw_or_g"] = ((peak_yaw is not None and peak_yaw >= thresholds.crash_yaw_dps)
                            or (peak_lat is not None and peak_lat >= thresholds.crash_lat_g))
        if peak_yaw is not None:
            evidence["peak_yaw_dps"] = _round(peak_yaw)
        if peak_lat is not None:
            evidence["peak_lat_g"] = _round(peak_lat)

    off = sum(columns.wheels_off(i) for i in window)
    evidence["off_track_wheel_samples"] = off
    hit_weight = sum(weights[name] for name, hit in hits.items() if hit)
    available_weight = sum(weights[name] for name in available)
    if available_weight <= 0:
        return {"crashed": False, "confidence": 0.0, "evidence": evidence, "available": []}
    confidence = 0.6 * hit_weight / available_weight + 0.4 * hit_weight
    if off > 0 and not ended_in_restart:
        confidence *= 0.5
    confidence = round(min(0.95, confidence), 2)
    evidence["signals"] = {name: bool(hit) for name, hit in hits.items()}
    return {"crashed": confidence >= thresholds.crash_confidence,
            "confidence": confidence, "evidence": evidence, "available": available}


#: How many rows back `_biggest_decel` looks: one second of a 50 Hz recording, with room to spare.
_DECEL_ROWS = 40


def _biggest_decel(columns: _Columns) -> int | None:
    """The row where the car lost the most speed within one second — a crash candidate.

    The rule is unchanged, and it is written out here once: for every row `i` in order, look back at
    `i-1, i-2, …` while the time step is at most one second (`dt > 1.0` stops the look-back, `dt <=
    0.02` skips the pair), take `drop = v(j) - v(i)`, and keep the **first** pair whose drop is
    strictly the largest. Ties therefore go to the earlier row `i`, and within one `i` to the nearer
    `j` — which is what the row-by-row double loop answered.

    It is one `numpy` pass because that loop was the cold History's most expensive single rule after
    the per-cell reads were removed: **800 000 inner steps per lap** (`_DECEL_ROWS` x 20 000 rows),
    and 224 laps' worth of them measured 7.8 s of one core on the rig's 37 drives. Excluded pairs are
    `-inf`, `argmax` over the (row, back) matrix in C order returns the loop's winner, and a lap with
    nothing but non-positive drops answers `None` (the loop's `best_drop = 0.0` floor).
    """
    import numpy as np

    length = len(columns)
    if length < 2:
        return None
    times = np.array([np.nan if value is None else value for value in columns.t], dtype=np.float64)
    speeds = np.array([np.nan if value is None else value for value in columns.speed],
                      dtype=np.float64)
    window = np.full((length, _DECEL_ROWS), -np.inf, dtype=np.float64)
    for back in range(1, _DECEL_ROWS + 1):
        if back >= length:
            break
        step = times[back:] - times[:-back]
        drop = speeds[:-back] - speeds[back:]
        keep = (step > 0.02) & (step <= 1.0) & np.isfinite(drop)
        window[back:, back - 1] = np.where(keep, drop, -np.inf)
    flat = int(np.argmax(window))
    if not np.isfinite(window.flat[flat]) or window.flat[flat] <= 0.0:
        return None
    return flat // _DECEL_ROWS


# ----------------------------------------------------------------------------------------------
# The game's verdict, and which row of a lap it is allowed to come from (F4)
# ----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RowValidity:
    """What `lap_valid` says about one lap, under the crossing-row rule.

    `valid` is `None` when no row of the lap carries the channel at all: the verdict is unknown,
    which is neither "valid" nor "invalid" (§13 D1, R5).
    """

    valid: bool | None
    rows: int
    #: the first row's own value — the *previous* lap's verdict, kept so the evidence can name it
    crossing_row: int | None
    #: ...and it was a 0 on a lap every later row calls valid
    crossing_ignored: bool
    first_zero_row: int | None
    zeros: int

    def to_evidence(self) -> dict[str, Any]:
        out: dict[str, Any] = {"rows": self.rows}
        if self.crossing_ignored:
            out["crossing_row"] = self.crossing_row
        if self.first_zero_row is not None:
            out["first_zero_row"] = self.first_zero_row
            out["zero_rows"] = self.zeros
        return out


def lap_validity(values: Sequence[Any]) -> RowValidity:
    """One lap's validity from its `lap_valid` cells — **never from the crossing row** (F4).

    A lap's first row is the start/finish **crossing row**: the row at which the distance wrapped,
    sampled while the game still held the previous lap's verdict. The rig's Monza re-test
    (2026-11-29, SimHub source) is the measured case: both raw streams agree the game made lap 2
    valid **at the line** — native row 4,951 / SimHub row 6,908, t 129.5 / 129.7 s, 1.7 m past the
    line, 263 km/h, `lap_valid` 0 → 1 — and kept it valid into lap 5 (the flip back is at 591.8 s,
    987.5 m, 40 km/h). So the SimHub lap 2 begins on the crossing row *carrying the previous
    lap's 0*, every row after it says 1, and a rule of "0 at any sample" (§6 as it was written)
    called a lap the game had validated `invalid – game_invalid`.

    The rule this function applies, and the reason the classifier is right to apply it:

    * the crossing row belongs to the **previous** lap, so it is not evidence about this one;
    * a 0 on any row **after** it invalidates the lap — including the last row, which is where the
      16:03 drive's pit entry (row 90700, 25 256 m of 25 389 m, 59 km/h) and every "invalidated
      before the line" lap show theirs;
    * a lap whose rows carry **no** known value is unknown, not valid.

    A grid of both streams' own lap verdicts is unaffected: AMS2's native stream writes a whole
    lap's verdict into every row of it (16:03 drive: laps 1, 2, 6, 8, 9 are 0 on every row, and
    they stay invalid here), which is why this rule only changes a lap whose *only* 0 is the
    crossing row. `laps/split.py`, `analysis/timeloss.py` and `analysis/mistakes.py` ask this one
    function, so the stream, the recorder, the reader and the analysis cannot disagree.
    """
    parsed: list[int | None] = []
    # LOCAL FIX L49 (rig 2026-12-10): when every cell is a float, an int or empty — what a lap
    # record's column holds — the same rule is applied in one pass: empty stays empty, NaN is empty
    # (§3), anything else is `int(round(float(value)))`. A bool, a string or anything else takes the
    # cell-by-cell path below, unchanged. (14 s of a 40-drive rebuild was this loop.)
    if not isinstance(values, (list, tuple)):
        values = list(values)                  # a caller may hand over an iterator: read it once
    kinds = set(map(type, values))
    if kinds <= {float, int, type(None)} and values:
        # LOCAL FIX L55 (rig 2026-12-10): the same rule on an array. One rebuild of 40 drives asked
        # this 1 356 times, three passes over a lap's rows each (9.3 s). `np.rint` rounds a half to
        # the even number, as `round` does. A cell that is not a finite number is left to the
        # cell-by-cell passes below, which is where it has always been judged.
        import numpy as np

        if type(None) in kinds:
            cells = np.array([np.nan if value is None else value for value in values], dtype=float)
        else:
            cells = np.array(values, dtype=float)
        known_cells = cells == cells                                   # not NaN
        if not np.isinf(cells).any():
            rows = len(values)
            if not known_cells.any():
                return RowValidity(valid=None, rows=rows, crossing_row=None,
                                   crossing_ignored=False, first_zero_row=None, zeros=0)
            rounded = np.rint(cells)
            crossing: int | None = None
            interior_cells = known_cells
            if rows > 1:
                crossing = int(rounded[0]) if known_cells[0] else None
                after_cells = known_cells.copy()
                after_cells[0] = False
                if after_cells.any():
                    interior_cells = after_cells
            zero_rows = np.flatnonzero(interior_cells & (rounded == 0.0))
            is_valid = zero_rows.size == 0
            return RowValidity(valid=is_valid, rows=rows, crossing_row=crossing,
                               crossing_ignored=bool(is_valid and crossing == 0),
                               first_zero_row=int(zero_rows[0]) if zero_rows.size else None,
                               zeros=int(zero_rows.size))
    if kinds <= {float, int, type(None)}:
        for value in values:
            if value is None:
                parsed.append(None)
            else:
                number = float(value)
                parsed.append(None if number != number else int(round(number)))
        values = ()
    for value in values:
        if value is None:
            parsed.append(None)
            continue
        if isinstance(value, bool):
            parsed.append(int(value))
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            parsed.append(None)
            continue
        parsed.append(None if number != number else int(round(number)))   # NaN is empty (§3)
    known = [(index, value) for index, value in enumerate(parsed) if value is not None]
    if not known:
        return RowValidity(valid=None, rows=len(parsed), crossing_row=None, crossing_ignored=False,
                           first_zero_row=None, zeros=0)
    crossing_row: int | None = None
    interior = known
    if len(parsed) > 1:
        crossing_row = parsed[0]
        after = [(index, value) for index, value in known if index >= 1]
        # a lap whose rows 1.. carry nothing falls back to the crossing row: it is then all the
        # evidence there is, and calling the lap unknown on that account would hide a known 0
        interior = after or known
    zeros = [index for index, value in interior if value == 0]
    valid = not zeros
    return RowValidity(valid=valid, rows=len(parsed), crossing_row=crossing_row,
                       crossing_ignored=bool(valid and crossing_row == 0),
                       first_zero_row=zeros[0] if zeros else None, zeros=len(zeros))


# ----------------------------------------------------------------------------------------------
# The verdict
# ----------------------------------------------------------------------------------------------


def _link_of(columns: Any, length: float, thresholds: Thresholds) -> dict[str, Any] | None:
    """Are these rows the road from a layout's **finish** to its **start**? The evidence, or `None`.

    On a layout whose timed lap ends before the track does (Nordschleife tourist: 19,090 m of
    20,817 m) the game's lap counter moves at the finish and the distance wraps at the start, so the
    recording is cut at both and the 1.7 km between them has a lap file of its own. All of these must
    hold, and they are read from the rows, never from a track's name:

    * the rows begin most of the way round (`link_min_fraction`) — every other lap begins at the line,
      or at the pit box after a reset;
    * **no** row lies before that first one: a lap whose first row is the last of the lap before (a
      counter that moves a row ahead of the distance) begins there too, and then drives the whole lap;
    * the car is driving on the first row (`link_min_kmh`): a car the game has put somewhere stands;
    * the game does not accept it as a lap (`lap_valid` is 0). Rows that do not say are not judged.
    """
    start = columns.first(columns.dist)
    speed = columns.first(columns.speed)
    if length <= 0 or start is None or speed is None:
        return None
    if not thresholds.link_min_fraction * length <= start < length:
        return None
    if any(at is not None and at < start - thresholds.out_lap_start_m for at in columns.dist):
        return None
    if speed < thresholds.link_min_kmh or lap_validity(columns.lap_valid).valid is not False:
        return None
    return {"finish_m": _round(start), "ends_at_m": _round(columns.last(columns.dist)),
            "speed_kmh": _round(speed),
            "why": "the rows begin at the layout's finish with the car driving, and the game does not "
                   "count them as a lap"}


#: The crash inference's "nothing to say" — also what a lean read gets instead of an inference.
_no_crash: dict[str, Any] = {"crashed": False, "confidence": 0.0, "evidence": {}}


def classify_lap(
    rows: Sequence[Any],
    *,
    number: int = 0,
    track_length_m: float = 0.0,
    lap_length_m: float = 0.0,
    is_first: bool = False,
    is_final: bool = False,
    after_restart: bool = False,
    previous_reason: str | None = None,
    ends_in_restart: bool = False,
    crash_inference: bool = True,
    thresholds: Thresholds = DEFAULT,
) -> LapClassification:
    """`(type, valid, reason)` for one lap, from that lap's rows (CONTRACT §6 + FIX-LIST 7–10).

    `track_length_m = 0.0` is allowed and means unknown (§6: a session that opened while the
    game was paused stored 0.0 and the recording still worked); the lap's own furthest distance
    is then the length and the pit-lane windows simply have nothing to test.

    `lap_length_m` is how far a timed lap runs where the finish is not the start
    (`core.session.lap_length_m`), and 0.0 everywhere else: the last lap of a recording is complete
    when it got that far.

    `previous_reason` is the reason of the lap before: a lap that begins right after a `restart`
    is the warm-up out-lap, and nothing inside that lap's own rows can say so.

    `ends_in_restart` says the lap stops where the session restarted (the restart row is the
    first row of the *next* lap, so it is not inside this one). `split_at_restarts` produces
    exactly those segments; when the splitter leaves the restart inside a lap, `find_restart`
    sees it here instead and the flag is not needed.

    `crash_inference=False` is for a read that carries only the channels a lap's **type and
    validity** need (`laps.read.classify_folder(lean=True)`): with speed alone, a car standing still
    for 3 940 s in the pit box scores as "crashed" and the pit exit becomes a flying lap (measured on
    the 16:03 drive, lap 8). The verdict is then the one those channels support, and `unsupported`
    names what was not looked at — no reason is claimed from it.
    """
    columns = rows if isinstance(rows, _Columns) else _Columns(rows)
    unavailable = columns.unavailable_evidence()
    unsupported: list[str] = []
    if not crash_inference:
        unsupported.append("crash inference (this read carries no inertia, terrain or damage "
                           "channels, and a crash cannot be inferred from speed alone)")

    if len(columns) < 2:
        return LapClassification(
            number=number, type="in", valid=False, reason=None, confidence=1.0,
            evidence={"rows": len(columns),
                      "note": "fewer than 2 rows: there is no lap to classify (§13 D5)"},
            unsupported=["fewer than 2 rows"], readable=False)

    readable_rows = sum(1 for index in range(len(columns))
                        if columns.t[index] is not None and columns.dist[index] is not None)
    if readable_rows < 3:
        # the rig's `EmptyLap`: 10 841 rows and fewer than 3 with both distance and time
        return LapClassification(
            number=number, type="in", valid=False, reason=None, confidence=1.0,
            evidence={"rows": len(columns), "rows_with_t_and_distance": readable_rows,
                      "note": "fewer than 3 rows with both distance and time: nothing to "
                              "classify, and nothing to compare (item 1)"},
            unsupported=["the lap has no rows carrying both distance and time"], readable=False)

    # only the game's own length may answer "did this lap complete?". The lap's furthest
    # distance is not a substitute: a recording killed at 40 % of its first lap would then call
    # a 40 % fragment a completed lap (§6, `laps.split._length_for_type`).
    length = float(track_length_m) if track_length_m and track_length_m > 0 else 0.0
    start_dist = columns.first(columns.dist)
    end_dist = columns.last(columns.dist)

    evidence: dict[str, Any] = {
        "rows": len(columns),
        "t_s": [_round(columns.first(columns.t)), _round(columns.last(columns.t))],
        "lap_dist_m": [_round(start_dist), _round(end_dist)],
        "track_length_m": _round(length),
    }
    if unavailable:
        evidence["unavailable_evidence"] = unavailable

    # ---- measured facts -------------------------------------------------------------------
    restart = find_restart(columns, thresholds)
    if restart is None:
        stops = find_stops(columns, thresholds)
        flips = _invalidating_flips(columns)
    else:
        # a stop that straddles a session reset is not a pit stop, and a `lap_valid` change at
        # the reset is not the game invalidating anything: the session ended. The reason is the
        # restart, and the only thing worth looking at is what happened *before* it.
        stops, flips = [], []
    if restart is None and not (is_first or after_restart or ends_in_restart):
        link = _link_of(columns, length, thresholds)
        if link is not None:
            evidence["link"] = link
            return LapClassification(number=number, type="link", valid=False, reason="link",
                                     confidence=1.0, evidence=evidence, unsupported=unsupported)
    validity = lap_validity(columns.lap_valid)
    validity_known = validity.valid is not None
    game_invalid = validity.valid is False
    in_pit_rows = sum(1 for value in columns.in_pit if value == 1)
    if in_pit_rows:
        evidence["in_pit_rows"] = in_pit_rows

    all_flips = _validity_flips(columns)
    if validity_known and game_invalid:
        if all_flips:
            index = all_flips[0][0]
            evidence["lap_valid_flip"] = {
                "row": index, "value": all_flips[0][1],
                "t_s": _round(columns.t[index]),
                "lap_dist_m": _round(columns.dist[index]),
                "speed_kmh": _round(columns.speed[index]),
                "wheels_off_samples": sum(
                    columns.wheels_off(i)
                    for i in columns.window(index, thresholds.event_window_s)),
            }
        else:
            evidence["lap_valid_when"] = "0 at every row: no flip inside the lap"
    elif validity.crossing_ignored:
        # F4: the only 0 in this lap was its first row — the start/finish crossing row, which
        # still carried the previous lap's verdict. Both facts stay in the evidence, so the
        # reader can see the verdict was taken from the rows after the crossing row.
        evidence["lap_valid_crossing_row"] = {
            "row": 0,
            "value": validity.crossing_row,
            "why": ("the first row of a lap is the crossing row and carries the previous lap's "
                    "verdict (measured: the game flips lap_valid 0 -> 1 at the line, 1.7 m past "
                    "it); the lap's validity is read from the rows after it and from its last row"),
        }


    # ---- the pit lane ---------------------------------------------------------------------
    pit: dict[str, Any] | None = None
    if flips:
        index = flips[0][0]
        edge = _lap_edge(columns.dist[index], length, thresholds)
        speed = columns.speed[index]
        if edge is not None and speed is not None and speed <= thresholds.pit_speed_kmh:
            pit = {"direction": "exit" if edge == "start" else "entry",
                   "row": index, "dist_m": _round(columns.dist[index]),
                   "speed_kmh": _round(speed), "wheels_off": columns.wheels_off(index),
                   "evidence": "lap_valid flipped near the line at pit-lane speed"}

    stop = None
    stop_is_a_crash = False
    for candidate in stops:
        edge = _lap_edge(candidate.dist_m, length, thresholds)
        if edge is None:
            continue
        at_stop = (infer_crash(columns, center=candidate.start_idx, thresholds=thresholds)
                   if crash_inference else _no_crash)
        stop = candidate
        if at_stop["crashed"] and at_stop["confidence"] >= 0.6:
            # stopped hard, off the racing line: a barrier, not a pit box
            stop_is_a_crash = True
            evidence["stop"] = candidate.to_dict()
            evidence["stop_reason"] = "the car stopped hard inside the pit-lane window"
            evidence["crash"] = at_stop["evidence"]
            break
        evidence["stop"] = candidate.to_dict()
        pit = pit or {"direction": "exit" if edge == "start" else "entry",
                      "row": candidate.start_idx, "dist_m": candidate.dist_m,
                      "duration_s": _round(candidate.duration_s),
                      "evidence": "the car stood still inside the pit-lane window"}
        break

    crash: Mapping[str, Any] = _no_crash
    center = flips[0][0] if flips else (stop.start_idx if stop is not None else
                                        _biggest_decel(columns))
    if crash_inference and center is not None:
        crash = infer_crash(columns, center=center, thresholds=thresholds)

    # G8a: a lap that *begins* in the pit lane. The two tests above need an event inside the lap
    # (a flip, or a stop of `stop_min_s`); a recording that opened with the car already rolling out
    # of the box has neither, which is how the Imola native lap 1 (28 m, 86.033 s) came out
    # `timed`. The signature is the rows' own evidence; the context below decides whether "at the
    # line at pit-lane speed" means a pit exit or just a slow crossing, because a car crossing the
    # line at 60 km/h in traffic is at the same place at the same speed. The pit box is only the
    # reading when the recording *opened* there (the first lap of the session) or when the lap
    # before it entered the pit lane — never in the middle of a green-lap sequence.
    pit_start: dict[str, Any] | None = None
    signature = pit_lane_start(columns, length=length, thresholds=thresholds) if pit is None else None
    if signature is not None:
        # Two tiers, and the difference is *where* the lap's rows begin. At the crossing itself
        # (`out_lap_start_m`, 50 m) the old context decides — the first lap of the recording, or the
        # lap after one that entered the pit — because a zero-speed row at the line is also how the
        # SimHub source writes a crossing (the 1437 drive's lap 2 and the Imola SimHub lap 2 both
        # begin at 0.0 m at 0.0 km/h, and both are flying laps). **Down the pit lane** the box is
        # not at the line at all: it is 297.6 m after it on the Nordschleife, and a car that sat
        # there for a moment began in the pit box whatever the lap before it did (the 1901 drive's
        # lap 2: 0.74 km/h at 297.6 m for 5.7 s, then a lap to the line at 244.7 km/h).
        at_the_line = abs(float(signature["starts_at_m"] or 0.0)) <= thresholds.out_lap_start_m
        if is_first and at_the_line:
            pit_start = {**signature, "because": "the first lap of the recording began there"}
        elif previous_reason == "pit_entry" and at_the_line:
            pit_start = {**signature, "because": "the lap before it entered the pit lane"}
        elif (not at_the_line and (signature.get("stood_still_s") or 0.0) >= thresholds.stop_confirm_s
              and not is_first and not after_restart):
            # G16a: the box, measured from the lap's own rows. `stop_confirm_s` is the existing
            # "the car came to rest" constant — no new threshold for the pit lane. A first lap or a
            # lap after a restart is already an out-lap by its own rule, so `pit_start` is kept for
            # the laps where it is *what makes* the lap an out-lap (the 1901 drive's lap 2).
            pit_start = {**signature, "because": "the car stood still in the pit box before it got "
                                                 "going"}
    if pit_start is not None:
        evidence["pit_start"] = pit_start

    # ---- type (§6 vocabulary: out | timed | in) -------------------------------------------
    # the lap after a restart is the warm-up lap only when it did not begin at a crossing: a lap
    # that begins at ~0 m began at the line, so the car had already completed the out-lap.
    after_restart = ((after_restart or is_restart_reason(previous_reason))
                     and (start_dist is None or start_dist > thresholds.out_lap_start_m))
    lap_type = "timed"
    if after_restart:
        lap_type = "out"
    elif pit is not None and pit["direction"] == "exit":
        lap_type = "out"          # the lap contains the box: it is the way out of the pits
    elif pit is not None and pit["direction"] == "entry":
        lap_type = "in"
    elif is_final and (length <= 0 or (end_dist is not None
                                       and end_dist < thresholds.complete_fraction
                                       * (lap_length_m if lap_length_m > 0 else length))):
        lap_type = "in"           # §6: the recording stopped before the line
    elif pit_start is not None:
        # G8a: the lap began in the pit lane — at the line at pit-lane speed, and no stop or flip
        # inside it to say so (the rig's Imola lap 1: native `timed, crashed`, and it is the
        # out-lap). Placed after `is_final` so a recording cut short in the box is still an `in`.
        lap_type = "out"
    elif after_restart:
        # F3 (driver's decision): the lap after a restart is the warm-up out-lap, whatever distance
        # it starts from — the car comes back to the pit box at ~298 m, which is not "away from the
        # line" by the distance test the line above uses.
        lap_type = "out"
    elif is_first and (start_dist is None or start_dist > thresholds.out_lap_start_m):
        lap_type = "out"          # §6: the recording began away from the line

    # ---- validity (§6: 0 at any sample) ----------------------------------------------------
    valid = True
    if validity_known:
        valid = not game_invalid
    else:
        unsupported.append("lap_valid is empty in every row: the game's verdict is unknown (R5)")
        evidence["lap_validity"] = "unknown"

    # G4: the longest jump in the recorded clock — measured here, used at the end of the reason
    # chain, so no other verdict is overruled by it (a crash, a restart, a pit lane and the game's
    # own invalidation all say more about a lap than a stall does). The measurement itself always
    # reaches the evidence: the 16:03 drive's lap 8 is a pit exit *and* 3 940 s of standstill, and a
    # reader that only sees the pit lane would not know why the lap took 4 410 s.
    stood = _longest_gap(columns)
    if stood is not None:
        evidence["longest_gap_s"] = _round(stood[0])
    stood_still = (stood[0] if stood is not None and stood[0] >= thresholds.stood_still_s else None)

    # ---- the reason ------------------------------------------------------------------------
    reason: str | None = None
    confidence: float | None = None

    if restart is not None or ends_in_restart:
        # A restart is not a clean 0: the driver crashed, the car stopped, and the session was
        # reset to the pit box. Both facts are in the lap, so both are in the reason: the driver
        # asked for `invalid – crashed, restarted` (FIX-LIST item 7 + C6) and a lap that says only
        # "restart" hides the crash that caused it (16:03 drive, laps 1 and 7).
        valid = False        # a lap the session reset inside did not complete, whatever the flag
        confidence = 1.0
        # what happened *before* the reset: not the reset gap itself, which is stationary by
        # definition and would confirm any "the car stopped" test on its own
        before = (columns.rows_or_part(0, restart.index) if restart is not None
                  else columns.rows_or_part(0, None))            # LOCAL FIX L46
        crash_before = (infer_crash(before, thresholds=thresholds, ended_in_restart=True)
                        if crash_inference and len(before) >= 2 else _no_crash)
        if crash_before["crashed"]:
            reason = "crashed_restart"
            confidence = round(min(0.95, 0.5 + 0.5 * float(crash_before["confidence"])), 2)
            evidence["crash_before_restart"] = dict(crash_before["evidence"])
            evidence["crash_before_restart"]["confidence"] = crash_before["confidence"]
        else:
            reason = "restart"
        if restart is not None:
            evidence["restart"] = restart.to_dict()
            evidence["restart_at_s"] = restart.t_after_s
            if lap_type == "out":
                evidence["after_restart"] = ("the part after row %d is this session's warm-up "
                                             "out-lap" % restart.index)
        else:
            evidence["ends_in_restart"] = (
                "the session restarted on the first row of the next lap: this lap never reached "
                "the line")
    elif after_restart:
        reason = "warm_up"
        confidence = 0.95
        evidence["after_restart"] = {"starts_at_m": _round(start_dist),
                                     "why": "the previous lap ended in a session restart"}
    elif stop is not None and stop_is_a_crash:
        reason = "crashed"
        confidence = crash.get("confidence")
        evidence["crash"] = crash.get("evidence", {})
    elif pit is not None:
        reason = "pit_entry" if pit["direction"] == "entry" else "pit_exit"
        confidence = 0.8 if (flips or stop is not None) else 0.6
        evidence["pit"] = pit
    elif lap_type == "out":
        if pit_start is not None and crash.get("crashed"):
            # G8a: the lap began in the pit lane *and* the car hit something on it. Both are true,
            # and the crash is the reason the driver asked about (FIX-LIST G8b), so it keeps the
            # reason it carried while this lap was mis-typed `timed`; the pit lane stays in the
            # evidence (`pit_start`) and the type is now `out`.
            reason = "crashed"
            confidence = crash.get("confidence")
            evidence["crash"] = crash.get("evidence", {})
        else:
            reason = "warm_up"
            confidence = 0.8 if pit_start is not None else 0.9
            evidence["out_lap"] = {
                **({"after_restart": True} if after_restart else {}),
                "starts_at_m": _round(start_dist),
                "why": ("the lap begins in the pit lane at the line" if pit_start is not None
                        else ("the recording begins away from the line" if is_first
                              else "the lap begins in the pit lane")),
            }
    elif not valid and flips:
        index, value = flips[0]
        off = sum(columns.wheels_off(i)
                  for i in columns.window(index, thresholds.event_window_s))
        evidence["lap_valid_flip"] = {
            "row": index, "value": value, "t_s": _round(columns.t[index]),
            "lap_dist_m": _round(columns.dist[index]),
            "speed_kmh": _round(columns.speed[index]),
            "wheels_off_samples": off,
        }
        if off >= thresholds.track_limits_wheels:
            reason = "track_limits"
            confidence = round(min(0.9, 0.55 + 0.1 * off), 2)
            evidence["track_limits"] = ("two or more wheels left the road where the lap was "
                                        "invalidated")
        elif crash.get("crashed"):
            reason = "crashed"
            confidence = crash.get("confidence")
            evidence["crash"] = crash.get("evidence", {})
        else:
            reason = "game_invalid"
            confidence = 0.5
            evidence["game_invalid"] = ("the game invalidated this lap on this row and no "
                                        "recorded channel explains it")
    elif not valid:
        evidence["lap_valid_when"] = "0 at every row: no flip inside the lap"
        if crash.get("crashed"):
            reason = "crashed"
            confidence = crash.get("confidence")
            evidence["crash"] = crash.get("evidence", {})
        elif lap_type in ("timed", "in"):
            reason = "game_invalid"
            confidence = 0.5
            evidence["game_invalid"] = ("the game invalidated this lap and no recorded channel "
                                        "says why")
        else:
            reason = "warm_up"
            confidence = 0.85

    if reason is None and stood_still is not None:
        # G4: this lap's two crossings are real, its time is not a lap time. The recording stood
        # still for minutes inside it (a menu, a stall, the pit box) and `time_s` is the wall clock
        # between the crossings, so the number is not the driver's pace and must not read
        # "timed, valid". Measured on the rig's 28-lap Monza drive: lap 22, 291.955 s with 171 s of
        # standstill — excluded from pace already, and until now still printed `timed, valid`.
        # The game's own verdict stays in the evidence: this is our statement, not the game's.
        reason = "paused"
        confidence = 1.0
        valid = False
        index = stood[1]                                    # type: ignore[index]
        evidence["stood_still"] = {
            "s": _round(stood_still),
            "row": index,
            "t_s": _round(columns.t[index]),
            "lap_dist_m": _round(columns.dist[index]),
            "threshold_s": thresholds.stood_still_s,
            "game_valid": validity.valid,
            "why": ("the recorded clock jumped inside this lap: the car was not driving for that "
                    "long, so the time between the two crossings is not a lap time"),
        }

    off_track = columns.off_track_rows()
    if off_track:
        evidence["off_track_wheel_samples"] = off_track
        if reason in (None, "game_invalid", "warm_up"):
            evidence["terrain_is_not_a_verdict"] = (
                "wheels left the road and the game did not invalidate: terrain is recorded, not "
                "judged (FIX-LIST 10)")
    if lap_type == "in" and reason is None:
        evidence["incomplete"] = ("the recording ends %s m into the lap: there is no lap time to "
                                  "compare" % _round(end_dist))

    return LapClassification(
        number=number, type=lap_type, valid=valid, reason=reason, confidence=confidence,
        evidence=evidence, unsupported=unsupported)


def _longest_gap(columns: _Columns) -> tuple[float, int] | None:
    """The longest jump in the recorded clock, and the row it lands on (G4).

    `t_s` is one monotonic session clock (§16 N4) that never rebases at a pause, so a stretch the
    game spent paused — or a recording that stalled — is a jump in it and nothing else. Measured on
    the rig: Monza lap 22 jumps 171 s with the car at a standstill; the 16:03 drive's lap 8 jumps
    3 938 s in the pit box (the folder's own page words: "the recording stood still for 3 938 s
    inside this lap"). Rows without a time are skipped, never counted as a gap (§13 D1).
    """
    best: tuple[float, int] | None = None
    previous: tuple[int, float] | None = None
    for index, value in enumerate(columns.t):
        if value is None:
            continue
        if previous is not None:
            gap = value - previous[1]
            if best is None or gap > best[0]:
                best = (gap, index)
        previous = (index, value)
    return best


def _validity_flips(columns: _Columns) -> list[tuple[int, int]]:
    """Rows where `lap_valid` changes value, with the new value."""
    flips: list[tuple[int, int]] = []
    previous: int | None = None
    # LOCAL FIX L58 (rig 2026-12-10): the same rows from one array pass, where every cell is a
    # finite number or empty (`np.rint` rounds a half to the even number, as `round` does). Any other
    # column is walked below, as before.
    cells_in = columns.lap_valid
    if type(cells_in) is list and cells_in:
        kinds = set(map(type, cells_in))
        if kinds <= {float, int, type(None)}:
            import numpy as np

            empty = cells_in.count(None) if type(None) in kinds else 0
            cells = (np.array([np.nan if value is None else value for value in cells_in], dtype=float)
                     if empty else np.array(cells_in, dtype=float))
            if int(np.isfinite(cells).sum()) == len(cells_in) - empty:
                known = np.flatnonzero(cells == cells)
                rounded = np.rint(cells[known])
                changed = (np.flatnonzero(rounded[1:] != rounded[:-1]) + 1).tolist()
                return [(int(known[at]), int(rounded[at])) for at in changed]
    for index, value in enumerate(columns.lap_valid):
        if value is None:
            continue
        current = int(round(value))
        if previous is not None and current != previous:
            flips.append((index, current))
        previous = current
    return flips


def _invalidating_flips(columns: _Columns) -> list[tuple[int, int]]:
    """Rows where `lap_valid` becomes **0** — the game invalidating the lap (F4).

    Only a flip *to* 0 is an invalidation. A flip to 1 is the game validating the lap, and after
    F4 that includes the one place it always happens: one row past the start/finish line, where a
    lap that began on the crossing row with the previous lap's 0 becomes valid. Read as an event,
    that flip put a **valid** lap in the pit-lane branch — `_lap_edge` finds it at the start of
    the lap, and at pit-lane speed the verdict was `invalid – pit exit` (reproduced: a lap that
    begins 1.7 m past the line at 60 km/h). It is the game's own 0 -> 1 at the line, not a pit
    box: the box is found from a stop, not from a flip.
    """
    return [(index, value) for index, value in _validity_flips(columns) if value == 0]


# ----------------------------------------------------------------------------------------------
# What a lap's recorded numbers are allowed to claim (G8d, the History/Report type, the gap)
# ----------------------------------------------------------------------------------------------
#
# Three questions the page used to answer three different ways, and the one answer this section owns:
#
# * **is this recorded time a lap time at all?** — the old SimHub folder `2026-11-29_1604_…` has two
#   lap files with two rows each (a wrap at the line, then the session ended) and `session.json` calls
#   them `valid: true, type: "timed", time_s: 0.022318` and `0.040654`. The page showed lap 11 as the
#   ★ best lap and every other lap `+452.838 s` against it, and the analysis then read "lap 7 vs lap
#   None … No corner analysis". A folder written by *any* version must never present such a lap as a
#   valid timed lap or as the best lap.
# * **which type and validity does the analysis say?** — History read `type` straight out of
#   `session.json` (native Imola lap 1: `timed`) while the Report typed the same lap `out` (it began
#   in the pit lane at 28 m, G8a). Two answers for one lap is a bug whichever one is right.
# * **may this lap carry a gap to the best?** — Monza SimHub lap 23 printed `timed 77.278, −28.679`
#   against a 105.957 s best: an invalid partial lap claiming to be 28.7 s *faster* than the best lap
#   of its own session. A lap that is not comparable gets no number in that column.
#
# The rule for the first question is physical, not a fixture constant: a lap's **average** speed is at
# most its top speed, so a whole lap of a track of length L cannot take less than L / v_max.
# `PLAUSIBLE_MAX_KMH` is that v_max — a ceiling on any car in this game, not on this driver, this car
# or this track. The floor is therefore a *lower* bound with margin: a real lap is always longer, and
# the rule can only misjudge a car averaging more than 400 km/h, which nothing in Automobilista 2 does
# (the top speeds measured on the four recordings here are 297.5..297.9 km/h on the three Nordschleife
# drives and 246.2 km/h on both Imola drives). A folder that carries no track length leaves the floor
# unknown, and an unknown length is never turned into a claim (§13 D1).

#: A lap of one session cannot be this much faster than that session's own best lap and still be a
#: whole lap. The physical claim is exact and needs no margin: if a lap were a whole, comparable lap
#: and faster than the best, it *would be* the best — so a lap well under it is a fragment the folder
#: mislabelled. The 10 % slack is not a physical claim, it is room for a caller whose "best" is not
#: the fastest whole lap of the session (an invalid flyer the reference rule keeps out, or a best kept
#: per weather condition). The measured band is empty either way: the fragments in the real
#: recordings sit at 0.05 (11:34 lap 4, 25.329 s of 482.200 s) and 0.17 (native Imola lap 9,
#: 20.266 s of 118.866 s) of the best, and every whole lap measured is at or above it. Monza SimHub
#: lap 23 — 77.278 s against a 105.957 s best, i.e. 0.73 — is the case this names.
SESSION_BEST_SLACK: float = 0.9

#: The fastest speed a lap in this app's data can have been driven at, km/h. A lap's *average* speed
#: cannot exceed its top speed, and this is a ceiling on the top speed of any car in Automobilista 2:
#: the Formula Ultimate reaches about 360 km/h, and 400 km/h leaves a margin no setup, tow or slipstream
#: can cover inside one lap.
PLAUSIBLE_MAX_KMH: float = 400.0


def plausible_lap_floor_s(track_length_m: float | None,
                          *, max_kmh: float = PLAUSIBLE_MAX_KMH) -> float | None:
    """The shortest time a whole lap of a track this long can take (s), or `None` when unknown.

    `length / (max_kmh / 3.6)`. `None` — never `0.0` — when the folder carries no length (§13 D1): a
    missing track length is not evidence that any lap is impossible.
    """
    length = _num(track_length_m)
    if length is None or length <= 0 or not max_kmh or max_kmh <= 0:
        return None
    return length * 3.6 / float(max_kmh)


def impossible_lap_time(time_s: Any, track_length_m: float | None,
                        *, max_kmh: float = PLAUSIBLE_MAX_KMH) -> dict[str, Any] | None:
    """Evidence that a recorded lap time cannot be a whole lap of this track — else `None`.

    Two conditions, both needed: the folder carries a length (`plausible_lap_floor_s` is not `None`)
    and the recorded time is shorter than the floor. What comes back is the measurement, so the page
    can print *why* instead of a verdict the driver has to trust:

        {"time_s": 0.022, "min_s": 228.505, "track_length_m": 25389.482, "implied_kmh": 4095444.7,
         "max_kmh": 400.0, "why": "0.022 s cannot be a lap of 25,389.5 m: even at 400 km/h — …"}

    A time that is absent, a length that is absent, and a time at or above the floor all return
    `None`: this function only ever *takes a claim away*, never grants one.
    """
    time_value = _num(time_s)
    floor = plausible_lap_floor_s(track_length_m, max_kmh=max_kmh)
    if time_value is None or time_value <= 0 or floor is None:
        return None
    if time_value >= floor:
        return None
    length = float(_num(track_length_m) or 0.0)
    return {
        "time_s": _round(time_value),
        "min_s": _round(floor),
        "track_length_m": _round(length),
        "implied_kmh": _round(length * 3.6 / time_value),
        "max_kmh": float(max_kmh),
        "why": (f"{_round(time_value)} s cannot be a lap of {length:,.1f} m: even at "
                f"{float(max_kmh):g} km/h — the fastest any car in this game goes — a whole lap "
                f"takes at least {floor:,.1f} s"),
    }


#: How far the recorded lap time and the rows' own clock may drift apart before the page says so.
#: They are two clocks — the game's lap timer and the recorder's `t_s` — and on an ordinary lap they
#: disagree by a few hundredths (16:03 lap 10: 452.896 s in the rows, 452.920 s in `session.json`).
#: A note under every lap time saying that would be noise, so a difference below this is not spoken.
TIME_NOTE_MIN_S: float = 1.0


@dataclass(frozen=True)
class ShownTime:
    """The one number a page prints for a lap's time, and the sentence that belongs beside it.

    The driver's rule (G7 point 2; rig check 2026-11-30 §3): **the time column always shows the
    recorded lap time** — `session.json`'s `time_s`, the number the recording wrote down, which is
    also what History prints and what the game showed on the driver's screen. A stall or a pause
    inside the lap is a *note* beside that number, never added to it.

    The rows are a second clock. `analysis.timeloss` times a lap by its samples with the measured
    pauses taken out, and every comparison — best lap, reference, deltas, corner losses, the Graphs'
    curves — is measured on **that** clock, because it is the only one that can be aligned with
    distance. On a lap the recording stood still inside, the two clocks differ by minutes, which is
    exactly what `note` says, once, in the recording's own terms.
    """

    #: the number the page prints
    time_s: float | None
    #: where it came from: `"session.json"` (the recording's own lap time — the normal case) or
    #: `"rows"` (no recorded time for this lap: a lap file with no entry in `session.json`, or a
    #: folder written by hand, so the rows' own clock is all there is)
    source: str | None = None
    #: the rows' clock the analysis measured on, when the caller has it
    rows_s: float | None = None
    #: how much of the rows' clock is not driving — the pauses measured inside the lap, or the
    #: standstill the recorded lap time leaves out (a lap the recording stalled inside) — and `None`
    #: when the two clocks agree to within `TIME_NOTE_MIN_S`
    pause_s: float | None = None
    #: the sentence that goes beside the number, or `None` when the two clocks agree
    note: str | None = None


def shown_lap_time(recorded_s: Any = None, *, driven_s: Any = None, paused_s: Any = None,
                   stalled_s: Any = None, note: str | None = None) -> ShownTime:
    """The lap time a page prints, and what to say beside it — one implementation, every page.

    `recorded_s` is the lap's recorded time (`session.json`'s `time_s`), `driven_s` the clock of the
    lap's own rows with the measured pauses taken out (`LapTrace.driven_s`), `paused_s` the standing
    still the rows contain (`LapTrace.pause_s`), `stalled_s` the longest single gap in the recorded
    clock, and `note` a sentence the caller already has for an explained lap (the report's
    `not_a_lap`: a standstill or a jump).

    The measured cases this is written from, all on the real development recordings:

    * **a stall inside the lap** — Monza native 2140 lap 7: the rows' clock is 2 183.439 s for a lap
      `session.json` records at 129.367 s, because the recording stood still for 2 056 s of it. The
      page printed 2 183.439 s in the time column, so the driver read a 36-minute lap.
    * **a pause inside the lap** — 11:34 lap 2: `session.json` 511.360 s, the rows' clock 494.573 s
      after the 16.786 s the car stood still for, and the time column printed the smaller number.
    * **rows the recording lost** — 16:03 lap 12 (a restart cut 14 783 rows): 822.692 s recorded,
      485.933 s of rows. `session.json` is still the lap time; the cut is the note.
    * **the ordinary lap** — 16:03 lap 10: 452.920 s recorded, 452.896 s of rows. Nothing to say.

    An unknown answers `None` and never a zero (§13 D1): a lap with neither a recorded time nor rows
    has no time to print, and no note is invented for a clock that is not there.
    """
    recorded = _num(recorded_s)
    driven = _num(driven_s)
    paused = _num(paused_s)
    stalled = _num(stalled_s)
    if recorded is not None:
        time_s, source = recorded, "session.json"
    elif driven is not None:
        time_s, source = driven, "rows"
    else:
        return ShownTime(time_s=None, source=None)
    if recorded is None or driven is None:
        return ShownTime(time_s=time_s, source=source, rows_s=driven)
    gap = recorded - driven
    if abs(gap) <= TIME_NOTE_MIN_S:
        return ShownTime(time_s=time_s, source=source, rows_s=driven)
    if gap > 0:
        # the rows' clock is shorter than the lap: the pauses taken out of it, or rows the recording
        # never wrote (a restart). Both are said with the number that reconciles the two clocks.
        if paused is not None and abs(paused - gap) <= 0.5:
            sentence = f"the recording paused for {gap:.1f} s inside this lap"
        elif note:
            sentence = note
        else:
            sentence = f"the rows are {gap:.1f} s short of the lap time"
        return ShownTime(time_s=time_s, source=source, rows_s=driven,
                         pause_s=round(gap, 3), note=sentence)
    # the rows' clock is longer than the lap: the recording stood still inside it and the game's own
    # lap timer did not (Monza native 2140 lap 7 — 2 054 s of standing still). The sentence names the
    # difference between the two clocks, because that is the number the row now shows twice: Monza
    # lap 22's `invalid – paused (… 168 s)` in the validity column and this note's 168 s are the same
    # 168 s, where the longest single gap in the clock (171 s) is a different measurement of it.
    sentence = ((f"the rows run {-gap:.0f} s longer than the lap time: the recording stood still "
                 f"inside this lap") if stalled
                else f"the rows run {-gap:.1f} s longer than the lap time")
    return ShownTime(time_s=time_s, source=source, rows_s=driven, pause_s=round(-gap, 3),
                     note=sentence)


@dataclass(frozen=True)
class StatedLap:
    """One lap as the page is allowed to state it: type, validity, and whether it may be compared.

    The same answer everywhere — History (`core.session.summary`), the Report's lap table, the
    "vs best" column and the comparison graphs — so two pages cannot disagree about a lap.
    """

    number: int
    type: str
    valid: bool
    #: may this lap be the best lap, the reference, or the lap the page opens on?
    usable: bool
    #: the recorded lap time, unchanged: a lap whose time cannot be a whole lap keeps its number, and
    #: the page says why it is not compared instead of hiding it
    time_s: float | None
    #: were there rows to read at all? False is "the folder has no rows for this lap", which is an
    #: unknown and never an invalidity (§13 D1): the lap is not compared, its validity stays the
    #: recording's own claim
    readable: bool = True
    #: could the recorded time be a whole lap of this track? `False` only when a length is known and
    #: the time is below `plausible_lap_floor_s` (`impossible_lap_time` carries the evidence)
    possible: bool = True
    #: do the lap's own rows cover the lap? `True` when no span or no length is known — an unknown is
    #: never turned into a "no" (§13 D1)
    whole: bool = True
    #: how much of the track the lap's own rows cover, when a span and a length are both known
    coverage: float | None = None
    #: the driver-facing sentence for a lap that is not usable, or `None`
    why_not: str | None = None
    #: **the reason key** this answer stands on (G16a): the recording's own `reason` when it has
    #: one, else the folder reader's. One key per lap, whichever page asks — `session.json` is read
    #: by every page and a key is not a measurement, so History (a lean read) and the Report (a full
    #: one) cannot spell it differently.
    reason: str | None = None
    #: **what the validity column prints, on every page** (G16a): `valid`, or `invalid – <reason>`
    #: when the lap is not valid. The sentence is derived here from the key alone (`REASON_LABELS`),
    #: never from the crash inference, so History and the Report print the same words for one lap.
    validity_text: str = "valid"
    #: G28: the analysis (`analysis.crash`) believes this lap hit something. It is an **explanation**
    #: and not a validity statement — the game accepted the lap — so it never moves `valid` or
    #: `validity_text`. `analysis.report.apply_crash_labels` sets it on a lap the game validated.
    impact: bool = False
    #: G45: **does anything state whether the game accepted this lap?** `False` for a lap of a SimHub
    #: window that the native record of the same drive does not answer: that window's `lap_valid` is
    #: SimHub's flag, and `true` there is the default rather than the game's verdict
    #: (`classify.SIMHUB_SOURCE`). `valid` is **not** changed by it — a drive recorded only through
    #: SimHub must still get a best lap and an ideal lap — only the sentence the pages print:
    #: `validity not known` instead of `valid`. `laps.pb.record_answers` sets it back to True for the
    #: laps the record answers, because then the game's flag *is* known.
    validity_known: bool = True

    @property
    def state_text(self) -> str | None:
        """**The one sentence a page prints beside the lap's number** (G28), or `None`.

        Chips, legends, the Session tab's strip and its table all print this and nothing else they
        have spelled themselves: the validity sentence for a lap that is not valid; for a lap the game
        accepted, its kind (`in-lap`, `out-lap (pit exit)`), the detail its own rows carry, and the
        impact when the analysis found one — `in-lap; hit something, lap still valid`; and nothing at
        all for a normal flying lap. The rule lives in `state_sentence`, so a lap dict built by hand
        is read the same way.
        """
        return state_sentence(self.validity_text, self.valid, self.impact,
                              lap_kind(self.type, self.reason), detail_of(self.why_not),
                              known=self.validity_known)

    @property
    def comparable(self) -> bool:
        """May this lap be measured against the reference at all? A weaker question than `usable`.

        `usable` asks "may this lap be the best lap, the reference, or the lap the page opens on" — a
        valid, whole, timed lap. *Comparing* is what `analysis/report.py` already does for an invalid
        whole lap (a crash is training material, never hidden), so validity is not part of this
        question. Everything that would make the comparison a lie is: there must be rows, it must be
        a timed lap, its rows must cover a whole lap, and its recorded time must be one a whole lap
        could have been driven in. Monza SimHub lap 23 — an invalid partial lap at 77.278 s against a
        105.957 s best — fails the whole-lap test, which is why it may not carry a gap.
        """
        return (self.readable and self.type == "timed" and self.time_s is not None
                and self.possible and self.whole)

    def to_dict(self) -> dict[str, Any]:
        return {
            "number": self.number,
            "type": self.type,
            "valid": self.valid,
            "usable": self.usable,
            "comparable": self.comparable,
            "time_s": self.time_s,
            "readable": self.readable,
            "possible": self.possible,
            "whole": self.whole,
            "coverage": self.coverage,
            "why_not": self.why_not,
            "reason": self.reason,
            "validity_text": self.validity_text,
            # G28: additive — the one sentence a page prints beside the lap, and whether the
            # explanation it may carry is an impact the analysis found on a lap the game accepted
            "impact": self.impact,
            "state_text": self.state_text,
            # G45: additive — does anything state whether the game accepted the lap? The pages print
            # `validity not known` where it is False; the PB and the ideal lap do not read it.
            "validity_known": self.validity_known,
        }


def stated_lap(entry: Any, *, verdict: LapClassification | None = None,
               track_length_m: float = 0.0, span_m: float | None = None,
               validity_known: bool = True,
               thresholds: Thresholds = DEFAULT) -> StatedLap:
    """`(type, valid, usable)` for one lap of a folder — **never more than the evidence says**.

    `entry` is a lap entry as `session.json` carries it (`number`, `time_s`, `type`, `valid`).
    `verdict` is the folder reader's classification of the same lap when there is one
    (`laps.read.classify_folder`), and it is one-way: it may take a claim away and never grant one,
    exactly like `FolderVerdicts.validity()`.

    `span_m` is the distance the lap's own rows cover, and two statements are made from it and from
    the recorded time — nothing else:

    * a lap whose rows cover less than `complete_fraction` of the track is not a flying lap but `in`
      (§6: the 11:34 drive's lap 4 is 836 m of 25 389 m and `session.json` calls it `timed, valid`),
      unless the reader typed it `out` from the pit lane — that says where the lap *began*, not how
      far it got (G8a);
    * a recorded time below `plausible_lap_floor_s` cannot be a whole lap of this track
      (`impossible_lap_time`), so a lap that claims to be `timed` is not timed, not valid and never
      usable, and a lap already typed `in`/`out` keeps the game's validity — a fragment's validity is
      not in question, it is simply not a lap (native Imola lap 9, the 11:34 drive's lap 4).

    This is what keeps the old SimHub folder's 0.022 s lap out of the ★, out of History's best lap
    and out of the "vs best" column, without hiding the lap itself: its number, its recorded time and
    the reason it is not compared all stay on the page.

    **The one answer (G16a).** Alongside the statement this returns the two things every page prints
    for the lap, so History (a lean read) and the Report (a full one) cannot word one lap two ways:

    * `reason` — the recording's own `reason` key when it has one, else the reader's. The recording's
      key wins because it is the same file both pages read, and because the full read may *infer* a
      crash the lean one cannot (the key stays what the game or the classifier stated);
    * `validity_text` — the validity column's sentence, derived from that key alone.

    `validity_known=False` (G45) is for a lap nothing states the game's verdict about — a SimHub lap
    the native record of its drive does not answer. The lap's `valid`, `usable` and `time_s` are
    **not** touched (a drive recorded only through SimHub still gets a best lap and an ideal lap);
    only the sentence becomes `validity not known`, and the state sentence a page prints beside the
    lap's number carries it too. A lap that window's own flag calls invalid keeps its invalid
    sentence: a rejection is something SimHub saw, a grant is not.
    """
    from_verdict = verdict is not None
    number = int(_num(_raw(entry, "number")) or (verdict.number if from_verdict else 0))
    lap_type = str(verdict.type if from_verdict else (_raw(entry, "type") or "timed"))
    valid = bool(_raw(entry, "valid"))
    readable = verdict.readable if from_verdict else True
    # G16a: the recording's key first (`session.json` is the same file for both readers), the
    # reader's only when the recording has none. The full read's inferred crash does not become the
    # key, so a lean History read and a full Report read name the same reason.
    reason = _raw(entry, "reason") or None
    if reason is None and from_verdict:
        reason = verdict.reason
        # A lean read (History, L12) cannot infer a crash: it lacks the inertia, terrain and damage
        # channels. So a key that *rests on that inference* may not be the shown answer — History
        # would print `restart` where the Report printed `invalid – crashed, restarted` for one lap,
        # which is exactly the two-answers defect this release removes. The crash keeps its own
        # sentence in the findings column; the verdict says what both reads can prove.
        if reason == "crashed_restart":
            reason = "restart"
        elif reason == "crashed":
            reason = "game_invalid" if (verdict.evidence or {}).get("game_invalid") else None
    if from_verdict:
        valid = valid and verdict.valid
    time_s = _num(_raw(entry, "time_s"))
    if lap_type == "link":
        # The road between the finish and the start: nothing a lap is asked (whole? possible? accepted
        # by the game?) has an answer here, so none is printed. An older recording's own reason for it
        # (`game_invalid`, or a crash) was the answer to a question about a lap.
        return StatedLap(number=number, type=lap_type, valid=False, usable=False,
                         time_s=shown_lap_time(time_s).time_s, readable=readable, whole=False,
                         reason="link", validity_text=LINK_TEXT)
    # G16b: the one authority for the number every page prints (`shown_lap_time`). This path has no
    # rows, so it is the recorded time — which is what the function answers whenever one exists.
    time_s = shown_lap_time(time_s).time_s
    length = float(_num(track_length_m) or 0.0)
    coverage: float | None = None
    span = _num(span_m)
    if span is not None and length > 0:
        coverage = max(0.0, min(1.0, float(span) / length))
    whole = coverage is None or coverage >= thresholds.complete_fraction
    why: list[str] = []
    if not whole and lap_type == "timed":
        lap_type = "in"
        why.append(f"the rows cover {coverage * 100:.0f} % of the lap, not a whole lap")
    impossible = impossible_lap_time(time_s, length)
    if impossible is not None:
        if lap_type == "timed":
            lap_type = "in"
            valid = False
        why.append(str(impossible["why"]))
    if reason in ("paused", "restart", "crashed_restart"):
        valid = False
    # G4's standstill, from the reader's own evidence — the same 120 s the page's sentence uses.
    # A paused lap carries its seconds in `validity_text` already, so it is not said twice (G10b).
    stalled = None
    if from_verdict and reason != "paused":
        gap = (verdict.evidence or {}).get("longest_gap_s")
        if isinstance(gap, (int, float)) and float(gap) >= thresholds.stood_still_s:
            stalled = f"the recording stood still for {float(gap):.0f} s inside this lap"
    if stalled is not None:
        why.append(stalled)
    usable = (readable and lap_type == "timed" and valid and time_s is not None
              and impossible is None and whole)
    if not usable and not why:
        if not readable:
            why.append("no rows on disk for this lap: the recorded verdict is reported and nothing "
                       "is compared")
        elif time_s is None:
            why.append("no lap time was recorded for it")
        elif reason == "paused":
            why.append("the recording stood still inside this lap")
        elif lap_type == "out":
            why.append(OUT_LAP_WHY)
        elif lap_type == "in":
            why.append(IN_LAP_WHY)
        elif not valid and reason is None:
            # a lap with a reason says it in the validity column already; there is nothing to add
            why.append(NOT_VALID_WHY)
    pause_s = None
    if reason == "paused" and from_verdict:
        stood = (verdict.evidence or {}).get("stood_still") or {}
        seconds = stood.get("s") if isinstance(stood, dict) else None
        pause_s = float(seconds) if isinstance(seconds, (int, float)) else None
    return StatedLap(number=number, type=lap_type, valid=valid, usable=usable, time_s=time_s,
                     readable=readable, possible=impossible is None, whole=whole,
                     coverage=None if coverage is None else _round(coverage),
                     why_not="; ".join(why) if why else None,
                     reason=reason,
                     validity_text=validity_text(lap_type, valid, reason, pause_s,
                                                 known=validity_known),
                     validity_known=validity_known)


def validity_text(lap_type: str, valid: bool, reason: str | None,
                   pause_s: float | None = None, *, known: bool = True) -> str:
    """The validity column's sentence, from the answer alone — the same words on every page (G16a).

    `valid` is what the recording and the reader agreed on; a lap that is not valid says why in the
    recording's own words, and a lap with no reason on file says only that it is invalid rather than
    inventing one. `pause_s` is the classifier's own measurement of a standstill, which is the one
    number G4 asks the sentence to carry; it comes from the reader's evidence, not from the crash
    inference the lean and the full reads differ on. `lap_type` is accepted so a call site never has
    to know the rule, and so a future type-specific sentence has one place to live; today type does
    not change the sentence — an out-lap the game accepted is `valid`, and its pit lane is the *why*
    column's business.
    """
    del lap_type
    if valid:
        # G45: `validity not known` for a lap nothing states the game's verdict about — a SimHub lap
        # the native record of its drive does not answer. A lap the window's own flag calls invalid has
        # a reason to print whatever the provenance of that flag: a `0` is a rejection somebody saw.
        return "valid" if known else VALIDITY_NOT_KNOWN
    if reason:
        if reason == "paused" and pause_s is not None:
            return f"invalid – paused (the recording stood still for {pause_s:.0f} s)"
        if reason == "link":
            return LINK_TEXT
        label = REASON_LABELS.get(reason) or ("invalid – " + str(reason).replace("_", " "))
        # `restart` is spelled without the word on purpose (the session started again inside the
        # lap), but the validity column states validity: an invalid lap reads "invalid"
        return label if label.startswith("invalid") else "invalid – " + label
    return "invalid"


def state_sentence(validity_text_sentence: str, valid: bool, impact: bool = False,
                   kind: str | None = None, detail: str | None = None,
                   known: bool = True) -> str | None:
    """The one sentence a page prints beside a lap's number — from the answer alone (G28).

    A lap that is **not valid** says so, in its validity sentence (`invalid – pit entry`): the
    validity answer is the first thing a reader needs and nothing may take its place. An impact the
    analysis found on such a lap is explained by that sentence already — the crash is *why* the game
    threw it away.

    A lap the game **accepted** is answered by composition, never by replacement (the review's ruling
    on the first form of this fix: the driver's vocabulary may not disappear from a page):

    * its **kind** comes first, in the driver's own words — `in-lap`, `out-lap (pit exit)`;
    * the lap's own **detail** follows it when it says something the kind does not — the physical
      floor of a fragment's recorded time, the fraction of the lap its rows cover, a standstill
      (`detail_of` drops the two generic kind phrases, so the kind is not said twice);
    * the **impact**, when `analysis.crash` believes the car hit something, comes last:
      `in-lap; hit something, lap still valid`.

    A normal flying lap with nothing to say ends up with `None` and the page prints no sentence at
    all — and a `detail` alone, with no kind to attach it to, is not printed here: a flying lap whose
    rows are short says so in the page's own why column, not in the chip beside its number.

    `valid` is passed rather than read out of the sentence so a caller cannot get the two out of step;
    `stated_lap`, the Report's per-lap rows and a lap dict built by hand all come through here, so no
    two of them can spell one lap two ways.
    """
    if not valid:
        return validity_text_sentence
    pieces: list[str] = []
    if kind:
        pieces.append(kind)
        if detail:
            pieces.append(detail)
    if not known:
        # G45: a SimHub lap nothing states the game's verdict about says so beside its number too —
        # `out-lap (pit exit); validity not known` — rather than staying silent about it
        pieces.append(validity_text_sentence or VALIDITY_NOT_KNOWN)
    if impact:
        # the impact is an explanation on a lap nothing threw away; "lap still valid" is only true of a
        # lap whose validity is known (`known`), so a not-known lap says just what was seen
        pieces.append(IMPACT_TEXT if known else IMPACT_UNKNOWN_TEXT)
    return "; ".join(pieces) if pieces else None


def best_stated_lap(entries: Iterable[Any], *,
                    verdicts: Mapping[int, LapClassification] | None = None,
                    track_length_m: float = 0.0, spans: Mapping[int, float] | None = None,
                    thresholds: Thresholds = DEFAULT) -> StatedLap | None:
    """The fastest lap a folder's own laps may claim as best — or `None`.

    The single implementation of §6's best lap for everything that reads `session.json` without the
    rows in hand (`analysis.report.reference_lap`, `core.session.summary`): a lap is a candidate only
    when `stated_lap` calls it usable, so a sub-second "lap" can never be the ★ whatever version wrote
    the folder, and a lap whose time cannot be a whole lap of the track is named as such instead of
    becoming the number every other lap is measured against.
    """
    verdicts = verdicts or {}
    spans = spans or {}
    best: StatedLap | None = None
    for entry in entries:
        number = int(_num(_raw(entry, "number")) or 0)
        stated = stated_lap(entry, verdict=verdicts.get(number), track_length_m=track_length_m,
                            span_m=spans.get(number), thresholds=thresholds)
        if not stated.usable or stated.time_s is None:
            continue
        if best is None or stated.time_s < (best.time_s or 0.0):
            best = stated
    return best


def best_stated_entry(entries: Iterable[Any], *,
                      verdicts: Mapping[int, LapClassification] | None = None,
                      track_length_m: float = 0.0, spans: Mapping[int, float] | None = None,
                      thresholds: Thresholds = DEFAULT) -> Mapping[str, Any] | None:
    """`best_stated_lap` as the `session.json` entry itself — the one-line hook for the Report.

    `analysis.report.reference_lap` returns the entry (its callers read `entry["time_s"]` and ask
    `lap is best`), so this is what it should call:

        def reference_lap(laps, track_length_m=0.0):
            return classify.best_stated_entry(laps, track_length_m=track_length_m)

    A sub-second "lap" cannot come back from it, whatever version wrote the folder.
    """
    stated = best_stated_lap(entries, verdicts=verdicts, track_length_m=track_length_m,
                             spans=spans, thresholds=thresholds)
    if stated is None:
        return None
    for entry in entries:
        if int(_num(_raw(entry, "number")) or 0) == stated.number:
            return entry
    return None


def delta_to_best(lap: Any, best_time_s: Any, *, track_length_m: float = 0.0,
                  thresholds: Thresholds = DEFAULT) -> float | None:
    """The number in the "vs best" column, or `None` when this lap is not comparable to the best.

    A gap claims that two laps drove the same track and one was quicker, so it needs a whole lap on
    both sides. It is therefore withheld — the page prints `—`, never `0.000`, and never a negative
    number for a lap that did not finish (§13 D1: a missing value is empty, never zero) — when

    * the lap is not `timed` (an out- or in-lap includes the pit lane, which no flying lap has);
    * the report already refuses to compare it (`not_a_lap`: a stall inside it, a recording that
      jumped, a partial lap), or its rows cover less than the lap (`coverage`);
    * its recorded time — or the best's — cannot be a whole lap of this track
      (`impossible_lap_time`: the old SimHub folder's 0.022 s lap 11);
    * it is more than `SESSION_BEST_SLACK` faster than the best, which no whole lap of the same
      session can be (Monza SimHub lap 23);
    * it is in no state to be compared at all (`usable` explicitly `False`, which is History's and
      the Report's own answer).

    What this deliberately does **not** exclude is a whole, invalid lap: `analysis/report.py` compares
    those corner by corner (the driver's rule: a crash is training material), and a real +43 s on a
    crashed lap is information, not a lie. The defect this closes is the lap that is not a whole lap
    at all — measured, rig 2026-11-30 §4/G9: after a delete, Monza SimHub lap 23 printed
    `timed 77.278, −28.679` against a 105.957 s best, 27 % faster than the best lap of its own session.

    `lap` is a lap table row (as `analysis.report` builds them) or a `StatedLap`.
    """
    entry: Any = lap.to_dict() if isinstance(lap, StatedLap) else lap
    time_s = _num(_raw(entry, "time_s"))
    best = _num(best_time_s)
    if time_s is None or best is None:
        return None
    if (_raw(entry, "type") or "") != "timed":
        return None
    if _raw(entry, "not_a_lap") or _raw(entry, "stalled_s"):
        return None
    coverage = _num(_raw(entry, "coverage"))
    if coverage is not None and coverage < thresholds.complete_fraction:
        return None
    for flag in ("usable", "comparable", "whole", "possible"):
        if isinstance(entry, dict) and entry.get(flag) is False:
            return None
    if impossible_lap_time(time_s, track_length_m) is not None:
        return None
    if impossible_lap_time(best, track_length_m) is not None:
        return None
    if best > 0 and time_s < SESSION_BEST_SLACK * best and not _raw(entry, "reference"):
        return None
    return round(time_s - best, 3)


# ----------------------------------------------------------------------------------------------
# A whole session
# ----------------------------------------------------------------------------------------------


def classify_session(
    laps: Sequence[Sequence[Any]],
    *,
    track_length_m: float = 0.0,
    numbers: Sequence[int] | None = None,
    thresholds: Thresholds = DEFAULT,
) -> list[LapClassification]:
    """Classify every lap of a session in order; each verdict feeds the next.

    "The lap after a restart is the warm-up out-lap" is a property of the sequence, not of any
    one lap, and this is where it lives.
    """
    out: list[LapClassification] = []
    previous_reason: str | None = None
    for index, rows in enumerate(laps):
        number = numbers[index] if numbers and index < len(numbers) else index + 1
        # F3: since the splitter cuts *at* a restart, the restart row is the first row of this lap —
        # a place no per-lap search can see. The lap before it ended with the session resetting, so
        # it is a `restart` (or the crash that caused it), and this one is the warm-up out-lap.
        boundary_restart = False
        event = None
        if index > 0 and laps[index - 1] and rows:
            previous_row = laps[index - 1][-1]
            seen = _num(_raw(previous_row, "lap_dist_m")) or 0.0
            event = _restart_at(previous_row, rows[0], seen=seen, thresholds=thresholds)
            boundary_restart = event is not None
        if boundary_restart:
            previous = out[-1]
            previous.reason = "crashed_restart" if previous.reason in ("crashed", "restart") \
                else "restart"
            previous.evidence["restart_at_lap_end"] = {"next_lap": number, **(event.to_dict() if event else {})}
            # the lap never reached the line: the session reset under it. The same statement the
            # in-lap restart made before F3 cut it onto the boundary.
            previous.valid = False
            previous_reason = previous.reason      # the next lap reads this, not the pre-patch reason
        result = classify_lap(
            rows,
            number=number,
            track_length_m=track_length_m,
            is_first=(index == 0),
            is_final=(index == len(laps) - 1),
            after_restart=boundary_restart,
            previous_reason=previous_reason,
            thresholds=thresholds,
        )
        out.append(result)
        previous_reason = result.reason
    return out


def split_at_restarts(rows: Sequence[Any],
                      thresholds: Thresholds = DEFAULT) -> list[tuple[int, int]]:
    """`(start_idx, end_idx)` segments of `rows`, cut at every session restart.

    **Applied since v0.3.3** (rig fix F3, the driver's decision): `laps/split.py::CrossingRule` cuts
at the same restart this function finds, so the live recorder, `recover`, the reader and this
helper agree on where a restart ends a lap. Kept here because it is also the only place that
returns the segments for a whole stream.

    `laps.split.CrossingRule` suppresses a distance wrap when the game's lap counter *decreases*
    (`elif lap_i < self._prev_lap: return False`) because a counter reset is not a boundary. A
    session restart is exactly that, so on the 11:34 drive the wrap at raw row 83 (8.932 s gap,
    872.078 m → 297.601 m, counter 3 → 1) is suppressed and the restart fragment stays glued to
    the warm-up out-lap: the 504.795 s the app reports for lap 1 include 11.569 s belonging to a
    previous session. On the 16:03 drive the counter never moved, the app did cut there
    (correctly) — which is why the two drives fail in different ways.

    Cutting at the restart changes no lap that does not contain one (the four boundaries of the
    11:34 drive stay where §6 puts them) but it does shorten lap 1 of that drive from 504.795 s
    to 493.226 s. That is a number the driver has already seen, so this is offered and tested
    and left out of the default path.
    """
    columns = rows if isinstance(rows, _Columns) else _Columns(rows)
    cuts: list[int] = []
    start = 0
    for _ in range(1000):                       # a bound, not a limit anyone will reach
        event = find_restart(columns.rows_or_part(start, None), thresholds)     # LOCAL FIX L46
        if event is None:
            break
        cut = start + event.index
        if cut <= start or cut >= len(columns):
            break
        cuts.append(cut)
        start = cut
    bounds: list[tuple[int, int]] = []
    previous = 0
    for cut in cuts:
        bounds.append((previous, cut - 1))
        previous = cut
    bounds.append((previous, len(columns) - 1))
    return [(a, b) for a, b in bounds if b >= a]


# ----------------------------------------------------------------------------------------------
# plumbing
# ----------------------------------------------------------------------------------------------


def _round(value: float | None) -> float | None:
    return None if value is None else round(float(value), 3)


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return _round(value)
    return str(value)


def session_json_fields(classifications: Iterable[LapClassification]) -> list[dict[str, Any]]:
    """The per-lap additive keys, in lap order — what `core/session.py:meta_to_dict` inserts."""
    return [c.session_json_fields() for c in classifications]
