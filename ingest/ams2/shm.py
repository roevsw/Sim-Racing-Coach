"""The `$pcars2$` layout: offsets and a parser that needs no game (CONTRACT.md §16).

Offsets come from docs/reference/ams2-shm.md, which was derived from the Reiza v14 header with
`gcc offsetof` and matched row for row. Nothing here reads memory: `parse()` takes 20,700 bytes and
returns both the session identity and the canonical frame values, so the mapping is testable on any
machine.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

SIZE = 20_700
MIN_SIZE = 20_576           # a v13-shaped section: valid, but without the AMS2-only tail
TAIL_END = 20_632           # last byte the three-zone tyre arrays need
PARTICIPANT_BASE = 28
PARTICIPANT_STRIDE = 100
PARTICIPANT_MAX = 64
SUPPORTED_VERSIONS = (13, 14)
GRAVITY = 9.81            # CONTRACT §2 fixes the divisor; recorded in channels.json

# (offset, struct format, width in bytes)
FIELDS: dict[str, tuple[int, str, int]] = {
    "mVersion": (0, "<I", 4),
    "mGameState": (8, "<I", 4),
    "mSessionState": (12, "<I", 4),
    "mRaceState": (16, "<I", 4),
    "mViewedParticipantIndex": (20, "<i", 4),
    "mNumParticipants": (24, "<i", 4),
    "mUnfilteredThrottle": (6428, "<f", 4),
    "mUnfilteredBrake": (6432, "<f", 4),
    "mUnfilteredSteering": (6436, "<f", 4),
    "mUnfilteredClutch": (6440, "<f", 4),
    "mCarName": (6444, "<64s", 64),
    "mCarClassName": (6508, "<64s", 64),
    "mLapsInEvent": (6572, "<I", 4),
    "mTrackLocation": (6576, "<64s", 64),
    "mTrackVariation": (6640, "<64s", 64),
    "mTrackLength": (6704, "<f", 4),
    "mLapInvalidated": (6712, "<?", 1),
    #: LOCAL FIX L66 (rig 2026-12-11): the game's **own** time for the lap that last finished, seconds
    #: (`docs/reference/ams2-shm.md` row 22; -1 until a lap has been timed). Read so each recorded
    #: lap can carry the game's time beside the recorder's own.
    "mLastLapTime": (6720, "<f", 4),
    #: The pits (`docs/reference/ams2-shm.md` appendix rows 44-46 and 123): the player's own pit mode,
    #: the pit schedule, and the car's flags — the last one carries the speed limiter (see
    #: `CAR_SPEED_LIMITER`). `mPitModes[]` was already read at 9776 for the recorder's pit gate; these
    #: three are the rest of what the header publishes about the pits.
    "mPitMode": (6808, "<I", 4),
    "mPitSchedule": (6812, "<I", 4),
    "mCarFlags": (6816, "<I", 4),
    "mFuelLevel": (6840, "<f", 4),
    "mFuelCapacity": (6844, "<f", 4),
    "mSpeed": (6848, "<f", 4),
    "mRpm": (6852, "<f", 4),
    "mMaxRPM": (6856, "<f", 4),
    "mBrake": (6860, "<f", 4),
    "mThrottle": (6864, "<f", 4),
    "mClutch": (6868, "<f", 4),
    "mSteering": (6872, "<f", 4),
    "mGear": (6876, "<i", 4),
    "mNumGears": (6880, "<i", 4),
    "mAngularVelocity": (6944, "<3f", 12),
    "mLocalAcceleration": (6956, "<3f", 12),
    "mTyreRPS": (7040, "<4f", 16),
    "mTyreTemp": (7072, "<4f", 16),
    "mTyreWear": (7136, "<4f", 16),
    "mSequenceNumber": (7320, "<I", 4),
    "mLapsInvalidated": (9456, "<64?", 64),
    "mPitModes": (9776, "<64I", 256),
    "mAmbientTemperature": (7292, "<f", 4),
    "mTrackTemperature": (7296, "<f", 4),
    "mRainDensity": (7300, "<f", 4),
    "mWindSpeed": (7304, "<f", 4),
    "mWindDirectionX": (7308, "<f", 4),
    "mWindDirectionY": (7312, "<f", 4),
    "mCloudBrightness": (7316, "<f", 4),
    "mTerrain": (7008, "<4I", 16),
    "mBrakeDamage": (7152, "<4f", 16),
    "mSuspensionDamage": (7168, "<4f", 16),
    "mBrakeBias": (19380, "<f", 4),
    "mTyreCompound": (19388, "<" + "160s", 160),
    "mSnowDensity": (20572, "<f", 4),
    "mAeroDamage": (7284, "<f", 4),
    "mEngineDamage": (7288, "<f", 4),
    "mAntiLockSetting": (20660, "<i", 4),
    "mTractionControlSetting": (20664, "<i", 4),
    "mSessionDuration": (20576, "<f", 4),
    "mTyreTempLeft": (20584, "<4f", 16),
    "mTyreTempCenter": (20600, "<4f", 16),
    "mTyreTempRight": (20616, "<4f", 16),
}

#: ParticipantInfo members, relative to PARTICIPANT_BASE + 100*i.
PARTICIPANT_FIELDS: dict[str, tuple[int, str, int]] = {
    "mIsActive": (0, "<?", 1),
    "mName": (1, "<64s", 64),
    "mWorldPosition": (68, "<3f", 12),
    "mCurrentLapDistance": (80, "<f", 4),
    "mRacePosition": (84, "<i", 4),
    "mLapsCompleted": (88, "<i", 4),
    "mCurrentLap": (92, "<i", 4),
    "mCurrentSector": (96, "<i", 4),
}

# GameState enum (v14): 0 exited, 1 front end, 2 in-game playing, 3 paused, 4 in-menu time ticking,
# 5 restarting, 6 replay, 7 front-end replay.
GAME_PLAYING = 2

# ------------------------------------------------------------------------------- the pits
#
# `mCarFlags` is a bit field (SharedMemory.h, `enum CarFlags`). The bits, from the header itself:
#
#   CAR_HEADLIGHT 0 · CAR_ENGINE_ACTIVE 1 · CAR_ENGINE_WARNING 2 · **CAR_SPEED_LIMITER 3** ·
#   CAR_ABS 4 · CAR_HANDBRAKE 5 · CAR_TCS 6 · CAR_SCS 7
#
# The header has no field called "pit limiter": the limiter a driver switches on in the pit lane is
# `CAR_SPEED_LIMITER`, bit **3** (value 8). Read from the header and quoted in
# `docs/reference/ams2-shm.md` §9 S1; the rig's check is to toggle the limiter and watch this bit
# (`RIG-STEPS` step: pit state). Nothing else in the header is a pit-lane flag, so this module does
# not invent one.
CAR_HEADLIGHT = 1 << 0
CAR_ENGINE_ACTIVE = 1 << 1
CAR_ENGINE_WARNING = 1 << 2
CAR_SPEED_LIMITER = 1 << 3
CAR_ABS = 1 << 4
CAR_HANDBRAKE = 1 << 5
CAR_TCS = 1 << 6
CAR_SCS = 1 << 7

#: The three pit fields, read in one `unpack_from` per frame: `mPitMode` (6808), `mPitSchedule`
#: (6812) and `mCarFlags` (6816), each an unsigned int.
PIT_FIELDS_AT = 6808

#: Pit mode, `enum ePitMode` (SharedMemory.h, Type#7), used by `mPitMode` and `mPitModes[]`.
PIT_MODE_NONE = 0
PIT_MODE_DRIVING_INTO_PITS = 1
PIT_MODE_IN_PIT = 2
PIT_MODE_DRIVING_OUT_OF_PITS = 3
PIT_MODE_IN_GARAGE = 4
PIT_MODE_DRIVING_OUT_OF_GARAGE = 5
PIT_MODE_MAX = 6

#: The modes in which the car is on the pit lane: the header's own "driving into the pits", "in pit"
#: and "driving out of pits". The other two are the garage, which is not the lane.
PIT_MODES_IN_LANE: frozenset[int] = frozenset({PIT_MODE_DRIVING_INTO_PITS, PIT_MODE_IN_PIT,
                                               PIT_MODE_DRIVING_OUT_OF_PITS})
#: The modes in which the car is in its box: "in garage" and "driving out of garage".
PIT_MODES_IN_BOX: frozenset[int] = frozenset({PIT_MODE_IN_GARAGE, PIT_MODE_DRIVING_OUT_OF_GARAGE})

#: One plain word per pit mode, for a page or a log. Not sent to an overlay as a number.
PIT_MODE_WORDS: dict[int, str] = {
    PIT_MODE_NONE: "not in the pits",
    PIT_MODE_DRIVING_INTO_PITS: "driving into the pits",
    PIT_MODE_IN_PIT: "in the pit lane",
    PIT_MODE_DRIVING_OUT_OF_PITS: "driving out of the pits",
    PIT_MODE_IN_GARAGE: "in the pit box",
    PIT_MODE_DRIVING_OUT_OF_GARAGE: "driving out of the pit box",
}

#: Wheel index order is fixed by the header: FL, FR, RL, RR.
WHEELS = ("fl", "fr", "rl", "rr")

#: The three-zone columns are named from the wheel's own point of view; the game's arrays are named
#: from the car's. The inboard shoulder is the RIGHT one on the left-hand wheels (docs/reference
#: ams2-units-and-signs.md, D6 to confirm on the rig).
INBOARD_IS_RIGHT = {"fl": True, "rl": True, "fr": False, "rr": False}

#: Tyre compound names are text; the lap file is numeric, so a session carries the code table
#: (`compound_codes` in channels.json) and the column holds the code.
COMPOUND_CODES: dict[str, int] = {}


def _last_lap_time(value: Any) -> float | None:
    """`mLastLapTime` as seconds, or `None` when the game has not timed a lap (it says -1) or the
    cell is not a number a lap could be."""
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    if seconds != seconds or seconds <= 0.0 or seconds > 86_400.0:
        return None
    return seconds


@dataclass
class Snapshot:
    version: int
    sequence: int
    game_state: int
    session_state: int
    race_state: int
    participant_index: int
    num_participants: int
    car_name: str
    car_class: str
    track_location: str
    track_variation: str
    track_length_m: float
    lap_invalidated: bool
    in_pit: bool = False
    current_lap: int | None = None
    laps_completed: int | None = None
    last_lap_time_s: float | None = None          # LOCAL FIX L66: `mLastLapTime`, None until one exists
    compounds: list[str] = field(default_factory=list)
    values: dict[str, float | int | None] = field(default_factory=dict)
    extras: dict[str, float | int | None] = field(default_factory=dict)
    #: The game's own pit state. `car_pit_mode` is `mPitModes[mViewedParticipantIndex]` — the field the
    #: recorder's after-work gate has read since G56 — and `pit_mode` is the singular `mPitMode` beside
    #: it, which the header also publishes for the player. `pit_lane`/`pit_box` are read off the per-car
    #: field when the player's row can be identified and off `mPitMode` when it cannot; `pit_limiter` is
    #: `mCarFlags & CAR_SPEED_LIMITER`. `None` means the reading cannot say, never a made-up `False`.
    pit_mode: int | None = None
    car_pit_mode: int | None = None
    pit_schedule: int | None = None
    car_flags: int | None = None
    pit_lane: bool | None = None
    pit_box: bool | None = None
    pit_limiter: bool | None = None

    @property
    def pit_mode_word(self) -> str | None:
        """The pit state in one plain word, or None when the reading cannot say."""
        mode = self.car_pit_mode if self.car_pit_mode is not None else self.pit_mode
        if mode is not None and int(mode) in PIT_MODE_WORDS:
            return PIT_MODE_WORDS[int(mode)]
        if self.pit_box:
            return PIT_MODE_WORDS[PIT_MODE_IN_GARAGE]
        if self.pit_lane:
            return PIT_MODE_WORDS[PIT_MODE_IN_PIT]
        if self.pit_lane is None and self.pit_box is None:
            return None
        return PIT_MODE_WORDS[PIT_MODE_NONE]

    @property
    def pit_fields_agree(self) -> bool | None:
        """Do the header's two pit fields say the same thing? `None` when there is only one of them."""
        if self.car_pit_mode is None or self.pit_mode is None:
            return None
        return self.car_pit_mode == self.pit_mode


class UnsupportedVersion(ValueError):
    """The section reports a struct version this reader does not know (CONTRACT §16 N3)."""


def _text(raw: bytes) -> str:
    """Decode a fixed-width char[] field.

    The header declares `char[64]` and no encoding. UTF-8 first, then cp1252 (which keeps
    "Nürburgring" intact if the game writes Latin-1), and replacement only as a last resort so a
    mangled name can never collapse two tracks onto one slug.
    """
    data = raw.split(b"\x00", 1)[0]
    for encoding in ("utf-8", "cp1252"):
        try:
            return data.decode(encoding).strip()
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace").strip()


def _unset_zero(value: float) -> float | None:
    """The header uses 0.0 as UNSET for tyre temperatures; a real 0 °C tyre does not exist."""
    return None if value == 0.0 else value


def parse(buffer: bytes | bytearray | memoryview, *, rps_divisor: float = 1.0) -> Snapshot:
    """Decode one 20,700-byte snapshot into canonical values.

    `rps_divisor` converts the wheel-speed channel to rev/s: 1.0 while the unit is unverified
    (CONTRACT §16 N8), 2π once the rig test shows the game writes rad/s.
    """
    if len(buffer) < MIN_SIZE:
        raise ValueError(f"snapshot is {len(buffer)} bytes, the smallest supported struct is {MIN_SIZE}")
    view = memoryview(buffer)[: min(len(buffer), SIZE)]
    tail = len(buffer) >= TAIL_END

    def get(name: str) -> object:
        offset, code, _ = FIELDS[name]
        return struct.unpack_from(code, view, offset)[0]

    def get_many(name: str) -> tuple:
        offset, code, _ = FIELDS[name]
        return struct.unpack_from(code, view, offset)

    index = int(get("mViewedParticipantIndex"))
    count = int(get("mNumParticipants"))
    usable = 0 <= index < min(count, PARTICIPANT_MAX)

    def part(name: str) -> object:
        """A participant field, or None when the player row cannot be identified (N6)."""
        if not usable:
            return None
        offset, code, _ = PARTICIPANT_FIELDS[name]
        return struct.unpack_from(code, view, PARTICIPANT_BASE + PARTICIPANT_STRIDE * index + offset)[0]

    base = PARTICIPANT_BASE + PARTICIPANT_STRIDE * index

    version = int(get("mVersion"))
    if version not in SUPPORTED_VERSIONS:
        raise UnsupportedVersion(f"$pcars2$ reports struct version {version}; this reader knows {SUPPORTED_VERSIONS}")
    if usable:
        position = struct.unpack_from("<3f", view, base + PARTICIPANT_FIELDS["mWorldPosition"][0])
    else:
        position = (None, None, None)  # type: ignore[assignment]
    angular = struct.unpack_from("<3f", view, 6944)
    local_acc = struct.unpack_from("<3f", view, 6956)
    rps = struct.unpack_from("<4f", view, 7040)
    temps = struct.unpack_from("<4f", view, 7072)
    wear = struct.unpack_from("<4f", view, 7136)
    if tail:
        left = struct.unpack_from("<4f", view, 20584)
        center = struct.unpack_from("<4f", view, 20600)
        right = struct.unpack_from("<4f", view, 20616)
    else:
        left = center = right = (0.0, 0.0, 0.0, 0.0)

    capacity = float(get("mFuelCapacity"))
    level = float(get("mFuelLevel"))
    gear = int(get("mGear"))
    invalidated = bool(get("mLapInvalidated"))
    lap_flags = get_many("mLapsInvalidated")
    pit_modes = get_many("mPitModes")

    values: dict[str, float | int | None] = {
        "lap_dist_m": None if not usable else float(part("mCurrentLapDistance")),
        "x_m": None if not usable else float(position[0]),
        "y_m": None if not usable else float(position[1]),
        "z_m": None if not usable else float(position[2]),
        "speed_kmh": float(get("mSpeed")) * 3.6,
        "throttle": float(get("mUnfilteredThrottle")),
        "brake": float(get("mUnfilteredBrake")),
        "clutch": float(get("mUnfilteredClutch")),
        # R3 wants positive = right, and the rig's C2 proved the raw field already is
        # ("steering while turning left = +0.121" after a negation that should not have been there)
        "steering": float(get("mUnfilteredSteering")),
        "gear": None if gear == -2 else gear,
        "rpm": float(get("mRpm")),
        "max_rpm": float(get("mMaxRPM")),
        # R4: positive when accelerating to the driver's left. The wheel test on the rig fixed the
        # chain: full LEFT is mUnfilteredSteering -0.98 (so R3 needs no negation), yaw_rate is positive
        # in a left turn, and C6 on the real drive read -0.93 with the magnitude identity at 0.99 —
        # which makes the lateral axis the one that was inverted.
        "lat_g": local_acc[0] / GRAVITY,
        "long_g": -local_acc[2] / GRAVITY,  # body axis points backwards
        "yaw_rate_dps": angular[1] * 57.29577951308232,
        "fuel_l": (level * capacity) if capacity > 0 else None,
    }
    for i, wheel in enumerate(WHEELS):
        values[f"wheel_rps_{wheel}"] = -rps[i] / rps_divisor
        values[f"tyre_temp_{wheel}_c"] = _unset_zero(temps[i])
        values[f"tyre_wear_{wheel}"] = wear[i]
        inboard = right[i] if INBOARD_IS_RIGHT[wheel] else left[i]
        outboard = left[i] if INBOARD_IS_RIGHT[wheel] else right[i]
        values[f"tyre_temp_{wheel}_in_c"] = _unset_zero(inboard)
        values[f"tyre_temp_{wheel}_out_c"] = _unset_zero(outboard)
        values[f"tyre_temp_{wheel}_mid_c"] = None  # the centre array duplicates the bulk value

    # ---- conditions (CONTRACT Appendix C): recorded every frame, never a reason to split
    terrain = get_many("mTerrain")
    brake_damage = get_many("mBrakeDamage")
    suspension_damage = get_many("mSuspensionDamage")
    compound_blob = struct.unpack_from("<160s", view, 19388)[0]
    compounds = [
        _text(compound_blob[i * 40:(i + 1) * 40]) for i in range(4)
    ]
    for i, wheel in enumerate(WHEELS):
        values[f"terrain_{wheel}"] = int(terrain[i])
        values[f"brake_damage_{wheel}"] = float(brake_damage[i])
        values[f"suspension_damage_{wheel}"] = float(suspension_damage[i])
        values[f"tyre_compound_code_{wheel}"] = COMPOUND_CODES.get(compounds[i])

    def _unset(value: float, sentinel: float) -> float | None:
        return None if value == sentinel else float(value)

    values.update({
        "air_temp_c": _unset(float(get("mAmbientTemperature")), 25.0),
        "track_temp_c": _unset(float(get("mTrackTemperature")), 30.0),
        "rain_density": float(get("mRainDensity")),
        "snow_density": float(get("mSnowDensity")) if len(view) >= 20576 else None,
        "wind_speed": _unset(float(get("mWindSpeed")), 2.0),
        "wind_dir_x": float(get("mWindDirectionX")),
        "wind_dir_y": float(get("mWindDirectionY")),
        "cloud_brightness": float(get("mCloudBrightness")),
        "brake_bias": _unset(float(get("mBrakeBias")), -1.0),
        "abs_setting": (None if len(view) < 20_664 or int(get("mAntiLockSetting")) < 0
                        else int(get("mAntiLockSetting"))),
        "tc_setting": (None if len(view) < 20_668 or int(get("mTractionControlSetting")) < 0
                       else int(get("mTractionControlSetting"))),
        "aero_damage": float(get("mAeroDamage")),
        "engine_damage": float(get("mEngineDamage")),
    })
    snapshot_compounds = compounds

    invalid_by_table = bool(lap_flags[index]) if usable else False
    values["lap_valid"] = 0 if (invalidated or invalid_by_table) else 1

    # ---- the pits. Nothing here is a recorded channel: the pit state is live, and the lap file keeps
    # its columns as they are (a pit cue has to be on screen now, not in a lap read after the drive).
    #
    # The three fields are adjacent in the header (`mPitMode` 6808, `mPitSchedule` 6812, `mCarFlags`
    # 6816), so they are read in **one** `unpack_from` rather than three: this runs once per frame on
    # the recording path, and the cost of a parse is a cost of the drive. `FIELDS` still names them,
    # for `build_blob` and for anything that asks where a field lives.
    car_pit_mode = int(pit_modes[index]) if usable else None
    pit_mode_field, pit_schedule, car_flags = struct.unpack_from("<3I", view, PIT_FIELDS_AT)
    pit_mode_field, pit_schedule, car_flags = (int(pit_mode_field), int(pit_schedule),
                                               int(car_flags))
    #: the field the state is read off: the per-car entry where the player's row is identifiable (the
    #: one `in_pit` has always used), the singular `mPitMode` otherwise
    stated = car_pit_mode if car_pit_mode is not None else pit_mode_field
    pit_lane = stated in PIT_MODES_IN_LANE
    pit_box = stated in PIT_MODES_IN_BOX
    pit_limiter = bool(car_flags & CAR_SPEED_LIMITER)

    return Snapshot(
        version=version,
        sequence=int(get("mSequenceNumber")),
        game_state=int(get("mGameState")),
        session_state=int(get("mSessionState")),
        race_state=int(get("mRaceState")),
        participant_index=index if usable else -1,
        num_participants=count,
        car_name=_text(get("mCarName")),
        car_class=_text(get("mCarClassName")),
        track_location=_text(get("mTrackLocation")),
        track_variation=_text(get("mTrackVariation")),
        track_length_m=float(get("mTrackLength")),
        lap_invalidated=invalidated,
        in_pit=bool(pit_modes[index]) if usable else False,
        current_lap=int(part("mCurrentLap")) if usable else None,
        laps_completed=int(part("mLapsCompleted")) if usable else None,
        last_lap_time_s=_last_lap_time(get("mLastLapTime")),
        values=values,
        extras={"session_duration_raw": float(get("mSessionDuration")) if tail else None},
        compounds=snapshot_compounds,
        pit_mode=pit_mode_field,
        car_pit_mode=car_pit_mode,
        pit_schedule=pit_schedule,
        car_flags=car_flags,
        pit_lane=pit_lane,
        pit_box=pit_box,
        pit_limiter=pit_limiter,
    )


def build_blob(
    *,
    version: int = 14,
    sequence: int = 2,
    game_state: int = GAME_PLAYING,
    car: str = "Test Car",
    car_class: str = "Test Class",
    track: str = "Test Track",
    layout: str = "Test Layout",
    track_length_m: float = 20_832.0,
    lap_dist_m: float = 1000.0,
    speed_ms: float = 50.0,
    gear: int = 4,
    rpm: float = 6000.0,
    steering: float = 0.25,
    throttle: float = 1.0,
    brake: float = 0.0,
    fuel_level: float = 0.5,
    fuel_capacity: float = 60.0,
    tyre_temp: tuple[float, float, float, float] = (80.0, 81.0, 75.0, 76.0),
    tyre_rps: tuple[float, float, float, float] = (-60.0, -60.0, -59.0, -59.0),
    local_acc: tuple[float, float, float] = (3.0, 0.1, -2.0),
    angular: tuple[float, float, float] = (0.0, 0.3, 0.0),
    world_pos: tuple[float, float, float] = (100.0, 350.0, -200.0),
    invalidated: bool = False,
    pit_mode: int = 0,
    car_flags: int = 0,
    pit_schedule: int = 0,
) -> bytearray:
    """A syntactically valid v14 snapshot, for tests and for `--self-test`."""
    blob = bytearray(SIZE)

    def put(name: str, value: object, table: dict = FIELDS, base: int = 0) -> None:
        offset, code, _ = table[name]
        struct.pack_into(code, blob, base + offset, value)

    put("mVersion", version)
    put("mGameState", game_state)
    put("mSessionState", 5)
    put("mRaceState", 2)
    put("mViewedParticipantIndex", 0)
    put("mNumParticipants", 1)
    put("mSequenceNumber", sequence)
    put("mCarName", car.encode()[:63])
    put("mCarClassName", car_class.encode()[:63])
    put("mTrackLocation", track.encode()[:63])
    put("mTrackVariation", layout.encode()[:63])
    put("mTrackLength", track_length_m)
    put("mFuelLevel", fuel_level)
    put("mFuelCapacity", fuel_capacity)
    put("mSpeed", speed_ms)
    put("mRpm", rpm)
    put("mMaxRPM", 8000.0)
    put("mThrottle", throttle)
    put("mBrake", brake)
    put("mClutch", 0.0)
    put("mSteering", steering)
    put("mUnfilteredThrottle", throttle)
    put("mUnfilteredBrake", brake)
    put("mUnfilteredClutch", 0.0)
    put("mUnfilteredSteering", steering)
    put("mGear", gear)
    put("mNumGears", 6)
    put("mLapInvalidated", invalidated)
    #: the pits: the player's own field, this row's entry in the per-car array, and the car flags. One
    #: value for both pit fields on purpose — the fixture is a player whose row can be identified, so a
    #: test that sets a pit mode means both of the header's answers.
    put("mPitMode", pit_mode)
    put("mPitSchedule", pit_schedule)
    put("mCarFlags", car_flags)
    struct.pack_into("<64I", blob, 9776, *([pit_mode] + [0] * 63))
    struct.pack_into("<3f", blob, 6944, *angular)
    struct.pack_into("<3f", blob, 6956, *local_acc)
    struct.pack_into("<4f", blob, 7040, *tyre_rps)
    struct.pack_into("<4f", blob, 7072, *tyre_temp)
    struct.pack_into("<4f", blob, 7136, 0.1, 0.1, 0.1, 0.1)
    struct.pack_into("<4f", blob, 20584, 70.0, 71.0, 65.0, 66.0)
    struct.pack_into("<4f", blob, 20600, *tyre_temp)
    struct.pack_into("<4f", blob, 20616, 72.0, 73.0, 67.0, 68.0)
    put("mIsActive", True, PARTICIPANT_FIELDS, PARTICIPANT_BASE)
    put("mName", b"Player", PARTICIPANT_FIELDS, PARTICIPANT_BASE)
    struct.pack_into("<3f", blob, PARTICIPANT_BASE + 68, *world_pos)
    put("mCurrentLapDistance", lap_dist_m, PARTICIPANT_FIELDS, PARTICIPANT_BASE)
    put("mCurrentLap", 1, PARTICIPANT_FIELDS, PARTICIPANT_BASE)
    return blob
