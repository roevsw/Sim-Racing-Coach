"""Executable form of CONTRACT.md (v1.0).

Every module imports its types from here and nowhere else. If this file and CONTRACT.md
disagree, CONTRACT.md is right and this file is the bug.

Stdlib only, on purpose: `core` must be importable before any dependency is installed.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Callable, Iterable, Literal, Protocol, Sequence

CONTRACT_VERSION = "1.9"
FORMAT_VERSION = 1

# --------------------------------------------------------------------------------------
# Canonical columns (CONTRACT.md Appendix A). Order is normative.
# --------------------------------------------------------------------------------------

#: Base columns of lap-file format v1 — frozen, never reordered.
BASE_COLUMNS: tuple[str, ...] = (
    "t_s",
    "lap_dist_m",
    "x_m",
    "y_m",
    "z_m",
    "speed_kmh",
    "throttle",
    "brake",
    "clutch",
    "steering",
    "gear",
    "rpm",
    "max_rpm",
    "lat_g",
    "long_g",
    "yaw_rate_dps",
    "wheel_rps_fl",
    "wheel_rps_fr",
    "wheel_rps_rl",
    "wheel_rps_rr",
    "tyre_temp_fl_c",
    "tyre_temp_fr_c",
    "tyre_temp_rl_c",
    "tyre_temp_rr_c",
    "tyre_temp_fl_in_c",
    "tyre_temp_fl_mid_c",
    "tyre_temp_fl_out_c",
    "tyre_temp_fr_in_c",
    "tyre_temp_fr_mid_c",
    "tyre_temp_fr_out_c",
    "tyre_temp_rl_in_c",
    "tyre_temp_rl_mid_c",
    "tyre_temp_rl_out_c",
    "tyre_temp_rr_in_c",
    "tyre_temp_rr_mid_c",
    "tyre_temp_rr_out_c",
    "tyre_wear_fl",
    "tyre_wear_fr",
    "tyre_wear_rl",
    "tyre_wear_rr",
    "fuel_l",
    "lap_valid",
)

#: Conditions (CONTRACT Appendix C). Added at the end in 1.3; a change of these never splits a
#: session, they are recorded every frame and summarised per lap.
CONDITION_COLUMNS: tuple[str, ...] = (
    "air_temp_c",
    "track_temp_c",
    "rain_density",
    "snow_density",
    "wind_speed",
    "wind_dir_x",
    "wind_dir_y",
    "cloud_brightness",
    "terrain_fl",
    "terrain_fr",
    "terrain_rl",
    "terrain_rr",
    "tyre_compound_code_fl",
    "tyre_compound_code_fr",
    "tyre_compound_code_rl",
    "tyre_compound_code_rr",
    "brake_bias",
    "abs_setting",
    "tc_setting",
    "aero_damage",
    "engine_damage",
    "brake_damage_fl",
    "brake_damage_fr",
    "brake_damage_rl",
    "brake_damage_rr",
    "suspension_damage_fl",
    "suspension_damage_fr",
    "suspension_damage_rl",
    "suspension_damage_rr",
)

CANONICAL_COLUMNS: tuple[str, ...] = BASE_COLUMNS + CONDITION_COLUMNS

#: raw.csv.gz = these columns, with `lap` inserted directly after `t_s` (CONTRACT R1).
RAW_COLUMNS: tuple[str, ...] = ("t_s", "lap") + CANONICAL_COLUMNS[1:]

#: §16 N2 evidence — what the *reader* did with each accepted frame, appended after the canonical
#: columns (§2 "new columns go at the end"; §14 "adding an optional field: 1.x"). They describe the
#: reading, not the drive, so they are not channels: a Frame never carries them and they are not in
#: CHANNELS or in `channels.json`.
#:
#:   seq            `mSequenceNumber` of this frame (empty when the source has no counter)
#:   seq_delta      writer updates between the previous *written* row and this one; 1 = none missed
#:   paused_frames  frames read and dropped because the sim was paused, since the previous row
#:   game_state     `mGameState` of this frame
#:
#: so `seq_delta - 1 - paused_frames` is exactly the number of writer updates that row never saw:
#: 0 means the app was not missing anything, > 0 means the app lost frames the game did publish.
EVIDENCE_COLUMNS: tuple[str, ...] = ("seq", "seq_delta", "paused_frames", "game_state")

#: A lap file is the canonical columns plus the evidence columns. A file written before the evidence
#: columns existed stops at the end of CANONICAL_COLUMNS and is still valid — it is a prefix of this.
LAP_COLUMNS: tuple[str, ...] = CANONICAL_COLUMNS + EVIDENCE_COLUMNS

#: raw.csv.gz is RAW_COLUMNS plus the evidence columns.
RAW_ALL_COLUMNS: tuple[str, ...] = RAW_COLUMNS + EVIDENCE_COLUMNS

CHANNELS: tuple[str, ...] = CANONICAL_COLUMNS[1:]  # everything a frame's `values` may hold

REQUIRED_CHANNELS: frozenset[str] = frozenset(
    {"lap_dist_m", "speed_kmh", "throttle", "brake", "steering", "gear", "rpm", "lap_valid"}
)

INTEGER_CHANNELS: frozenset[str] = frozenset(
    {"gear", "lap_valid", "terrain_fl", "terrain_fr", "terrain_rl", "terrain_rr",
     "tyre_compound_code_fl", "tyre_compound_code_fr", "tyre_compound_code_rl",
     "tyre_compound_code_rr", "abs_setting", "tc_setting"}
)

POSITION_CHANNELS: frozenset[str] = frozenset({"x_m", "y_m", "z_m"})

CHANNEL_GROUPS: dict[str, tuple[str, ...]] = {
    "time": ("t_s", "lap_dist_m"),
    "position": ("x_m", "y_m", "z_m"),
    "speed": ("speed_kmh",),
    "inputs": ("throttle", "brake", "clutch", "steering"),
    "drivetrain": ("gear", "rpm", "max_rpm"),
    "inertial": ("lat_g", "long_g", "yaw_rate_dps"),
    "wheels": ("wheel_rps_fl", "wheel_rps_fr", "wheel_rps_rl", "wheel_rps_rr"),
    "tyre_temp_surface": ("tyre_temp_fl_c", "tyre_temp_fr_c", "tyre_temp_rl_c", "tyre_temp_rr_c"),
    "tyre_temp_3zone": tuple(
        f"tyre_temp_{c}_{p}_c" for c in ("fl", "fr", "rl", "rr") for p in ("in", "mid", "out")
    ),
    "tyre_wear": ("tyre_wear_fl", "tyre_wear_fr", "tyre_wear_rl", "tyre_wear_rr"),
    "fuel": ("fuel_l",),
    "validity": ("lap_valid",),
    "conditions": CONDITION_COLUMNS,
}

ChannelMap = dict[str, bool]


# --------------------------------------------------------------------------------------
# Frames and rows (CONTRACT.md §3)
# --------------------------------------------------------------------------------------


@dataclass(slots=True)
class Frame:
    """One sample in flight. `values` holds canonical channels (no `t_s`)."""

    t_s: float
    values: dict[str, float | int | None] = field(default_factory=dict)
    lap: int | None = None

    def __post_init__(self) -> None:
        unknown = set(self.values) - set(CHANNELS)
        if unknown:
            raise ValueError(f"not canonical channels: {sorted(unknown)}")

    def row(self, lap: int | None = None) -> dict[str, object]:
        """The raw.csv.gz row for this frame."""
        out: dict[str, object] = {"t_s": self.t_s, "lap": self.lap if lap is None else lap}
        for name in CHANNELS:
            out[name] = self.values.get(name)
        return out


def empty_values() -> dict[str, float | int | None]:
    """A values dict with every channel explicitly missing."""
    return {name: None for name in CHANNELS}


def check_columns(columns: Sequence[str], *, raw: bool = False) -> None:
    """Raise ValueError if `columns` is not the canonical order (CONTRACT.md Appendix A).

    Two blocks, checked separately. The canonical block must be exactly right — a rename, a swap or
    an undeclared column inside it is an error, whatever follows. The trailing block is the §16 N2
    evidence: either absent (a folder written before it existed, which §2 makes valid — new columns
    go at the end) or exactly `EVIDENCE_COLUMNS` in order.
    """
    canonical = list(RAW_COLUMNS if raw else CANONICAL_COLUMNS)
    got = list(columns)
    if got[: len(canonical)] != canonical:
        missing = [c for c in canonical if c not in got]
        extra = [c for c in got if c not in canonical]
        if missing or extra:
            raise ValueError(f"column set differs: missing={missing} extra={extra}")
        raise ValueError("columns out of order (format_version would need to change)")
    trailing = got[len(canonical):]
    allowed = list(RAW_ALL_COLUMNS if raw else LAP_COLUMNS)[len(canonical):]
    if trailing and trailing != allowed:
        raise ValueError(f"column set differs: missing={allowed[len(trailing):]} "
                         f"extra={[c for c in trailing if c not in allowed]}")


# --------------------------------------------------------------------------------------
# Source adapters (CONTRACT.md §4)
# --------------------------------------------------------------------------------------

SourceId = Literal["native_ams2", "simhub", "replay", "synthetic"]


@dataclass(slots=True)
class AdapterConfig:
    """Everything an adapter may need to open. Unknown keys are ignored."""

    source: str | None = None
    session_path: str | None = None
    replay_speed: float = 1.0  # 0 == as fast as possible
    settings: dict[str, float | str | bool] = field(default_factory=dict)


@dataclass(slots=True)
class SourceStatus:
    connected: bool = False
    game: str | None = None
    track: str | None = None
    layout: str | None = None
    car: str | None = None
    car_class: str | None = None
    session_type: str | None = None
    paused: bool = False
    in_pit: bool = False
    #: The game's own pit state, when the source reports one: whether the car is on the pit lane,
    #: whether it is in its box, and whether the pit limiter is on. `None` is "this source cannot say"
    #: — a replay file, the SimHub bridge, a synthetic feed — and never a fabricated `False`; the page
    #: and the overlay say the unknown in words. `pit_mode` is the game's own enum value, for the page
    #: and for a rig check, and is not sent to an overlay as a number.
    pit_lane: bool | None = None
    pit_box: bool | None = None
    pit_limiter: bool | None = None
    pit_mode: int | None = None
    lap: int | None = None
    track_length_m: float | None = None
    sample_hz_measured: float | None = None
    frames_total: int = 0
    writes_skipped: int = 0      # writer updates that happened between two accepted frames
    last_frame_mono: float | None = None
    error: str | None = None
    message: str | None = None


class SourceAdapter(Protocol):
    source_id: str

    def open(self, cfg: AdapterConfig) -> None: ...
    def close(self) -> None: ...
    def read(self) -> list[Frame]: ...
    def status(self) -> SourceStatus: ...
    def channels(self) -> ChannelMap: ...

    def provenance(self) -> dict:
        """What this adapter did to the data, so the session file can say so (CONTRACT §4 A3).

        Keys are free-form; the ones the recorder understands are `distance_source`,
        `wheel_rps_unit`, `gravity_m_s2`, `steering_sign_applied` and `lap_validity`. An adapter
        that returns nothing is recorded as "unknown" rather than being guessed at.
        """
        ...


# --------------------------------------------------------------------------------------
# Laps (CONTRACT.md §6)
# --------------------------------------------------------------------------------------

#: `link` is not a lap: on a layout whose finish is not its start (Nordschleife tourist) it is the road
#: from one to the other, which the recording cuts out because the game's counter moves at the finish
#: and the distance starts again at the start.
LapType = Literal["out", "timed", "in", "link"]


@dataclass(slots=True)
class LapBoundary:
    number: int
    start_idx: int
    end_idx: int  # inclusive
    time_s: float
    type: LapType
    valid: bool
    sector_times_s: list[float] = field(default_factory=list)


@dataclass(slots=True)
class LapSummary:
    number: int
    time_s: float | None
    sector_times_s: list[float]
    valid: bool
    type: LapType
    conditions: dict = field(default_factory=dict)
    #: Why a lap is invalid (C1, contract 1.9): `crashed`, `restart`, `warm_up`, `pit_entry`,
    #: `pit_exit`, `track_limits`, `game_invalid`, `link` (not a lap: see `LapType`), or None.
    #: Additive to format 1: an older reader ignores the key, and a lap without a reason is exactly as
    #: valid as it always was.
    reason: str | None = None
    #: When this lap *ended* on the wall clock, ISO-8601 UTC — the recorder writes it the moment the
    #: lap file is finished (G45). Additive to format 1 in the sense of §14: an older reader ignores
    #: the key and a lap without it is exactly as usable as it always was. It exists because `t_s`
    #: restarts at 0 in every lap file and `date_utc` plus the summed lap times drifts by hours (a
    #: pause is not counted), so the *only* way two windows' recordings of one drive can be told
    #: apart from two drives is a clock each lap ends on. Old drives have none: their lap files' save
    #: times are that clock (`core.session.lap_clock`), when those are a real sequence.
    ended_utc: str | None = None
    #: LOCAL FIX L66 (rig 2026-12-11): **the game's own time for this lap**, seconds, where the
    #: source publishes one (AMS2's `mLastLapTime`, read by the native window). `time_s` is the
    #: recorder's: the clock of the lap's last row minus its first. The two are kept side by side
    #: so the difference can be read for every lap; nothing uses this one in place of `time_s`.
    #: Additive to format 1: written only when known, and an older reader ignores the key.
    game_lap_time_s: float | None = None
    #: LOCAL FIX L67 (rig 2026-12-11, the driver's decision): where the game's own time was read
    #: for a lap and agrees with the recorder's within `ingest.recorder.GAME_LAP_AGREE_S`,
    #: **`time_s` is the game's time** and this is the recorder's own measurement it replaced.
    #: A lap without this key shows the recorder's measurement in `time_s` (every drive recorded
    #: before this, every other source, and a lap the game gave no time for).
    app_time_s: float | None = None


@dataclass(slots=True)
class SessionMeta:
    track: str
    layout: str
    car: str
    car_class: str
    date_utc: str
    game: str
    source: str
    sample_hz: float
    track_length_m: float
    format_version: int = FORMAT_VERSION
    laps: list[LapSummary] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    channels_source: str = "measured"
    recorder_stats: dict = field(default_factory=dict)
    #: How far a **timed lap** runs, metres, on a layout whose finish is not its start; 0.0 on every
    #: other one, where a lap is `track_length_m`. Measured by the recording (the distance at which a
    #: `link` begins) and written to `session.json` only when there is one, so a drive without links
    #: has the file it always had. `core.session.lap_length_m` is how it is read.
    lap_length_m: float = 0.0


@dataclass(slots=True)
class Corner:
    corner_id: str
    number: int
    name: str | None
    section: str | None
    direction: Literal["left", "right"]
    start_m: float
    apex_m: float
    end_m: float
    zones: dict[str, tuple[float, float]]
    source: Literal["auto", "driver"] = "auto"


@dataclass(slots=True)
class TrackModel:
    game: str
    track: str
    layout: str
    length_m: float
    centre_x: list[float]
    centre_z: list[float]
    half_width_left_m: list[float]
    half_width_right_m: list[float]
    corners: list[Corner]
    version_hash: str
    built_from_session_ids: list[str] = field(default_factory=list)
    step_m: float = 1.0


# --------------------------------------------------------------------------------------
# Analysis (CONTRACT.md §7)
# --------------------------------------------------------------------------------------

FINDING_KINDS: tuple[str, ...] = (
    "early_brake",
    "late_brake",
    "brake_spike",
    "lock_up",
    "wheelspin",
    "coast_lift_to_brake",
    "coast_brake_to_throttle",
    "over_slow_apex",
    "late_throttle",
    "throttle_overlap",
    "steering_correction",
    "understeer",
    "oversteer",
    "short_shift",
    "long_shift",
    "line_offset",
    # v1.9 (rig C7): a wheel leaves the road and the game does not invalidate the lap. Not a
    # `line_offset` — that one is about the driven line and is dropped when it costs nothing; an
    # off-track excursion is an event with a surface and a duration.
    "off_track",
)

ZONES: tuple[str, ...] = ("braking", "apex", "exit")


@dataclass(slots=True)
class Finding:
    finding_id: str
    kind: str
    lap_number: int
    corner_id: str | None
    zone: str | None
    distance_m: float
    time_value_s: float  # positive == time lost
    metrics: dict[str, float | str | None] = field(default_factory=dict)
    confidence: Literal["high", "medium", "low"] = "medium"
    message_key: str = ""

    def __post_init__(self) -> None:
        if self.kind not in FINDING_KINDS:
            raise ValueError(f"unknown finding kind {self.kind!r}; CONTRACT.md §7 fixes the vocabulary")
        if self.zone is not None and self.zone not in ZONES:
            raise ValueError(f"unknown zone {self.zone!r}")


@dataclass(slots=True)
class ZoneReport:
    entry_speed_kmh: float | None = None
    min_speed_kmh: float | None = None
    min_speed_at_m: float | None = None
    exit_speed_kmh: float | None = None
    peak_brake: float | None = None
    brake_point_m: float | None = None
    trail_release_m: float | None = None
    throttle_pickup_m: float | None = None
    time_lost_s: float | None = None
    metrics: dict[str, float | str | None] = field(default_factory=dict)


@dataclass(slots=True)
class CornerReport:
    corner_id: str
    zones: dict[str, ZoneReport] = field(default_factory=dict)
    time_lost_s: float = 0.0


@dataclass(slots=True)
class DeltaCurve:
    distance_m: list[float]
    delta_s: list[float]
    line_offset_m: list[float]


@dataclass(slots=True)
class MicroSector:
    index: int
    start_m: float
    end_m: float
    time_s: float | None = None
    colour: Literal["purple", "green", "yellow", "none"] = "none"


@dataclass(slots=True)
class LapAnalysis:
    lap_number: int
    reference: str
    delta: DeltaCurve
    corners: list[CornerReport] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    micro_sectors: list[MicroSector] = field(default_factory=list)
    consistency: dict[str, float] = field(default_factory=dict)
    unsupported: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------------------
# Coach (CONTRACT.md §8)
# --------------------------------------------------------------------------------------

TIP_INPUTS: tuple[str, ...] = ("brake", "throttle", "steering", "line", "gear", "coasting", "balance")


@dataclass(slots=True)
class Tip:
    rank: int
    corner_id: str | None
    corner_label: str
    zone: str | None
    input: str
    time_value_s: float
    action: str
    evidence_finding_ids: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.input not in TIP_INPUTS:
            raise ValueError(f"unknown tip input {self.input!r}")
        if len(self.action) > 90:
            raise ValueError("a tip action is one sentence, at most 90 characters")


# --------------------------------------------------------------------------------------
# Ideal line (CONTRACT.md §9)
# --------------------------------------------------------------------------------------


@dataclass(slots=True)
class IdealPoint:
    distance_m: float
    x_m: float
    z_m: float
    speed_kmh: float


@dataclass(slots=True)
class IdealLap:
    points: list[IdealPoint]
    lap_time_s: float
    gain_total_s: float
    gain_line_s: float
    gain_speed_s: float
    inside_edges: bool
    supported_by: list[int] = field(default_factory=list)
    estimated: bool = True


@dataclass(slots=True)
class ShiftAdvice:
    gear: int
    upshift_rpm: float
    confidence: Literal["high", "medium", "low"]
    laps_used: int


# --------------------------------------------------------------------------------------
# Small shared helpers
# --------------------------------------------------------------------------------------


def slug(text: str, limit: int = 40) -> str:
    """CONTRACT.md R6: session-folder slug."""
    normalised = unicodedata.normalize("NFKD", text)
    ascii_text = normalised.encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^a-z0-9-]+", "-", ascii_text.lower().replace(" ", "-"))
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-")
    return cleaned[:limit].strip("-") or "unknown"


def session_folder_name(date_utc: str, game: str, track: str, car: str) -> str:
    """`YYYY-MM-DD_HHMM_<game>_<track>_<car>` from an ISO-8601 UTC timestamp."""
    stamp = date_utc.replace("+00:00", "Z").rstrip("Z")
    parts = re.split(r"[-T: ]", stamp)
    y, mo, d, hh, mm = parts[0], parts[1], parts[2], parts[3], parts[4]
    return f"{y}-{mo}-{d}_{hh}{mm}_{slug(game, 8)}_{slug(track, 32)}_{slug(car, 32)}"


def median(values: Sequence[float]) -> float | None:
    ordered = sorted(v for v in values if v is not None)
    if not ordered:
        return None
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else 0.5 * (ordered[mid - 1] + ordered[mid])


#: Total order used by the coach (CONTRACT.md §8) — no ties, so output is deterministic.
TipSortKey: Callable[[Finding], tuple] = lambda f: (  # noqa: E731
    -f.time_value_s,
    f.corner_id or "",
    f.kind,
    f.finding_id,
)


def rank_findings(findings: Iterable[Finding]) -> list[Finding]:
    return sorted(findings, key=TipSortKey)
