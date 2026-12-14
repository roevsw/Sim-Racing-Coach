# AMS2 `$pcars2$` shared memory — reference (verified)

> **Status: accepted reference for /ingest.** Independently verified before acceptance:
>
> - both headers re-fetched; sha256 `f7a41cfa…6914db` (AMS2, v14, 26,262 B) and
>   `cabb41ca…d43a94` (PC2, v9) match the document's own hashes;
> - `ingest/tools/regen_offsets.py` re-run on both headers: 158 fields / `sizeof` 20,700, and
>   138 / 20,576; its output is byte-identical to the appendix table below (158/158 rows);
> - the v9→v14 comparison re-derived independently: 0 of 138 shared fields moved or changed size,
>   20 additions all at offset ≥ 20,576;
> - `ParticipantInfo` re-probed with a separate compile: size 100, `mWorldPosition` +68,
>   `mCurrentLapDistance` +80, `mParticipantInfo` at 28.
>
> **Corrections applied to the copy below:** the header file's size is 26,262 bytes (was stated as
> 22,241), and the canonical frame has 41 channels / 42 columns, not 25.
>
> **Still unverified, as the document says:** that a live AMS2 writes this layout, the world axes,
> the steering and acceleration signs, the yaw component, whether the three-zone tyre temperatures
> are populated, and the real update rate. Those are C0–C7 checks, not assumptions.

# `$pcars2$` shared memory: struct layout, version, and canonical-column map

Everything below is either (a) computed from a file that was
fetched and is named by URL and hash, or (b) explicitly marked **unverified**.

**Headline result:** AMS2's `$pcars2$` section is the Reiza `SharedMemory.h` **version 14** struct,
**20,700 bytes**, 158 top-level fields. Every offset was computed with `gcc`'s `offsetof` from the
header text rather than from anyone's table. Versions 9 (Project CARS 2, 20,576 bytes) and 14 (AMS2)
were compared field by field: **v14 appends 20 fields to v9 and moves nothing** — all 138 v9 fields
(including the 64-element participant array) keep identical offsets and sizes. That is what makes a
Project CARS 2 reader that only touches low-offset fields safe against the AMS2 struct, and it is also
why "the pcars2 struct" is a single layout with a moving tail.

Two consequences that are easy to miss and cost a rewrite if missed:

* **There is no top-level world position and no top-level lap distance.** `x/y/z` and `lap_dist` exist
  only inside `mParticipantInfo[64]`, at stride 100 bytes, and must be indexed by
  `mViewedParticipantIndex`. A reader that looks for "the car position field" finds none.
* **The section is not a 60 Hz stream.** The header states it is updated once per *graphics frame*.
  Sample rate and frame rate are different clocks; `mSequenceNumber` is the only way to tell a new
  frame from a re-read one.

---

## 1. Method (so the numbers can be checked, not trusted)

1. Fetched the AMS2 header text:
   `https://raw.githubusercontent.com/viper4gh/CREST2-AMS2/master/SharedMemory.h`
   SHA-256 `f7a41cfa0cdad9fc9dfcc19f013ba59ed8f35a5930773e6dd26b604c986914db`,
   26,262 bytes, repo commit `534ed288f2a7d50f4c796af34c4ba4af4cfa11da` (2024-01-26).
2. Fetched the Project CARS 2 v9 header text (two mirrors, byte-identical):
   `https://raw.githubusercontent.com/viper4gh/CREST2/master/SharedMemory.h` and
   `https://raw.githubusercontent.com/marcelomanzo/pypcars2api/master/etc/SharedMemory.h`
   (SHA-256 `cabb41caed39a25a5aa220a1b7521fd16653c38037a098d8a49e61db31d43a94`).
3. Wrote a small script that reads the `typedef struct { ... } SharedMemory;` body, extracts the field
   list, and emits a C program containing the header plus one `offsetof`/`sizeof` line per field;
   compiled with `gcc -O0` on x86-64 Linux and ran it. The appendix table is that program's output,
   reformatted — no offset in this document was typed by hand.
4. Cross-checked the field list against a **second, independent transcription** of the same struct:
   `AMS2SharedMemoryNet/Structs/AMS2Page.cs`
   (`https://raw.githubusercontent.com/Domaslau/AMS2SharedMemoryNet/HEAD/AMS2SharedMemoryNet/Structs/AMS2Page.cs`).
   All 157 non-participant-array fields appear in both, in the **same order**, with no extra or
   missing field. This does not prove the offsets (both could mis-transcribe the same source), but it
   does show the mirror is not a one-off corruption.
5. Arithmetic checks that would have failed on any packing mistake:
   `offsetof(mParticipantInfo) = 28`, `sizeof(ParticipantInfo) = 100`, `28 + 64*100 = 6428` =
   `offsetof(mUnfilteredThrottle)` ✓. `sizeof(SharedMemory) = 20700 = 4 × 5175` ✓ (no tail padding).
   v9 `20576` + 124 `= 20700` ✓. Of those 124 bytes, the 20 appended fields contribute 116 bytes of
   data and 8 bytes of interior padding (3 after `mErsAutoModeEnabled` at 20672, 2 after
   `mClutchSlipping` at 20685, 3 after `mSessionIsPrivate` at 20692) — the appendix shows each gap.

AMS2, Windows and SimHub were **not** run for this study. Nothing here was observed on a live section.

---

## 2. The map object

| claim | source (fetched) | quote | conf. |
|---|---|---|---|
| The section is named `$pcars2$` | `https://gitlab.com/winzarten/SecondMonitor/-/raw/master/Connectors/PCars2Connector/PCars2Connector.cs` | `private static readonly string SharedMemoryName = "$pcars2$";` | high |
| …same name used by a second, independent AMS2 reader | `https://raw.githubusercontent.com/Domaslau/AMS2SharedMemoryNet/HEAD/README.md` | `MemoryParser memp = new("$pcars2$");` | high |
| It is opened as an **existing** mapping and read whole | `https://raw.githubusercontent.com/Winzarten/SecondMonitor/master/Foundation/PluginManager/GameConnector/SharedMemory/MappedBuffer.cs` | `_memoryMappedFile = MemoryMappedFile.OpenExisting(_bufferName);` … `ReadBytes(_bufferSizeBytes)` where `_bufferSizeBytes = Marshal.SizeOf(typeof(MappedBufferT));` | high |
| Opening must not create the section | `https://raw.githubusercontent.com/Domaslau/AMS2SharedMemoryNet/HEAD/AMS2SharedMemoryNet/MemoryParser.cs` | `mmf = MemoryMappedFile.OpenExisting(file);` (no `CreateOrOpen` anywhere in the file) | high |

Design note: `MappedBuffer` never compares the size it reads against the size the game actually
published — it reads `Marshal.SizeOf<T>()` bytes and hopes. If our struct is wrong, we get garbage
with no error. Hence the version/size gates in §6.

---

## 3. Version and size

| claim | source | quote | conf. |
|---|---|---|---|
| The AMS2 header is version **14** | CREST2-AMS2 `SharedMemory.h`, line 33 | `  SHARED_MEMORY_VERSION = 14` | high (for the file) |
| AMS2 reports **14** at runtime in `mVersion` | Domaslau `README.md` | code prints `page.mVersion`; "## Output" section shows `14` | medium |
| `sizeof(SharedMemory) = 20,700` for that header | the gcc run on that exact file | appendix, last row: `mLaunchStage` at 20696, end 20700 | high |
| The Project CARS 2 header is version **9**, size 20,576 | CREST2 `SharedMemory.h` line 33 + the gcc run | `  SHARED_MEMORY_VERSION = 9`; the gcc table's total 20576 | high |
| AMS2's additions are marked as AMS2 additions in the header itself | CREST2-AMS2 `SharedMemory.h`, §"AMS2 Additions" | `  // AMS2 Additions (v10...)` | high |
| v14 relocates **nothing** from v9 | a field-by-field diff of the two gcc tables | 138 shared fields (the appendix's 158 minus the 20 appended; `mParticipantInfo` sits at 28 with size 6400 in both), **0** offset or size mismatches; 20 fields only in v14, all at offset ≥ 20576 | high |
| v14 also adds two `CarFlags` bits (enum, not layout) | diff of the two header texts | `+  CAR_TCS               = (1<<6),` / `+  CAR_SCS               = (1<<7),` | high |
| Third-party AMS2 projects independently report "version 14 / 20,700 bytes" | see §9 | quoted there | medium (not primary) |

The version reported by the *file* and the version reported by the *game* are two different claims.
The first is established outright; the second is only supported by report. The app must therefore
assert it at runtime (offset 0, `uint32`, expect 14) rather than assume it.

---

## 4. Canonical column map

Rules applied: a column is mapped only where the header **documents** the unit; where the header is
silent on axis, sign or orientation, the column is marked unverified even though a field exists.
Offsets are absolute in the 20,700-byte section; `i = mViewedParticipantIndex` (int, offset 20,
`UNSET = -1`), `k = 0..3` wheel index.

Wheel order is fixed by the header, `SharedMemory.h` line 57:
`  TYRE_FRONT_LEFT = 0,` / `TYRE_FRONT_RIGHT,` / `TYRE_REAR_LEFT,` / `TYRE_REAR_RIGHT,`.

| canonical column | struct source (absolute offset) | unit as documented | conversion | conf. |
|---|---|---|---|---|
| `t_s` | **not provided** — no sample-time field exists in the struct | — | stamp from the recorder's own monotonic clock at the instant of the read | high (see §5.1) |
| `lap_dist_m` | `mParticipantInfo[i].mCurrentLapDistance`, offset `108 + 100*i` | line 274: `[ UNITS = Metres ]` | ×1 | high |
| `x_m`, `y_m`, `z_m` | `mParticipantInfo[i].mWorldPosition[0..2]`, offset `96 + 100*i` | line 273: `[ UNITS = World Space  X  Y  Z ]` | ×1 | field: high; **axis identity: unverified** (§5.2) |
| `speed_kmh` | `mSpeed`, offset 6848 (or `mSpeeds[i]`, 10800) | line 404: `[ UNITS = Metres per-second ]`, `[ RANGE = 0.0f->... ]` | × 3.6 | high |
| `throttle` | `mThrottle`, 6864 | line 408: `[ RANGE = 0.0f->1.0f ]` | ×1 | high |
| `brake` | `mBrake`, 6860 | `[ RANGE = 0.0f->1.0f ]` | ×1 | high |
| `clutch` | `mClutch`, 6868 | `[ RANGE = 0.0f->1.0f ]` | ×1 | high |
| `steering` | `mUnfilteredSteering`, 6436 (the `mSteering` at 6872 is the filtered twin) | line 410: `[ RANGE = -1.0f->1.0f ]` | ×1 | range: high; **sign: unverified** (§5.2) |
| `gear` | `mGear`, 6876 (`int`) | line 411: `[ RANGE = -1 (Reverse)  0 (Neutral)  1 (Gear 1)  2 (Gear 2)  etc... ]` | ×1 — encoding is already canonical | high |
| `rpm` | `mRpm`, 6852 | `[ UNITS = Revolutions per minute ]` | ×1 | high |
| `max_rpm` | `mMaxRPM`, 6856 | `[ UNITS = Revolutions per minute ]` | ×1 | high |
| `lat_g`, `long_g` | **not provided in g.** Nearest: `mLocalAcceleration[0..2]`, 6956 | line 425: `[ UNITS = Metres per-second ]` | ÷ 9.80665 then assign axes | unit: high; **axis assignment and sign: unverified** (§5.2) |
| `yaw_rate_dps` | **not provided in deg/s.** Nearest: `mAngularVelocity[0..2]`, 6944 | line 424: `[ UNITS = Radians per-second ]` | × 180/π then pick the yaw component | unit: high; **which component is yaw: unverified** (§5.2) |
| `wheel_rps_fl/fr/rl/rr` | `mTyreRPS[k]`, `7040 + 4*k` | line 433: `[ UNITS = Revolutions per second ]` | ×1 — **already rev/s, no π conversion** | high |
| `tyre_temp_{fl,fr,rl,rr}_c` | `mTyreTemp[k]`, `7072 + 4*k` | line 435: `[ UNITS = Celsius ]   [ UNSET = 0.0f ]` | ×1 | high |
| `tyre_temp_*_in_c` / `_mid_c` / `_out_c` | `mTyreTempLeft[k]` 20584, `mTyreTempCenter[k]` 20600, `mTyreTempRight[k]` 20616 (AMS2 v10+ only) | `[ UNITS = Celsius ]   [ UNSET = 0.0f ]` (all three) | ×1 | temps: high; **left/centre/right → inboard/mid/outboard: unverified, side-dependent** (§5.3) |
| `tyre_wear_fl/fr/rl/rr` | `mTyreWear[k]`, `7136 + 4*k` | line 439: `[ RANGE = 0.0f->1.0f ]` | ×1 | range: high; **direction (0 = new?) undocumented: unverified** (§5.3) |
| `fuel_l` | `mFuelLevel` 6840 **×** `mFuelCapacity` 6844 | lines 402–403: mFuelLevel `[ RANGE = 0.0f->1.0f ]`; mFuelCapacity `[ UNITS = Liters ]` | litres = `mFuelLevel * mFuelCapacity` | high (but see the contradictory comment, §5.4) |
| `lap_valid` | `!mLapInvalidated`, 6712 (1 byte) | line 364: `[ UNITS = boolean ]   [ RANGE = false->true ]` | **invert** — the struct carries *invalid*, the column wants *valid* | high |

### 4.1 Everything else the struct gives you, that the column list does not ask for but the app needs

| use | field | offset |
|---|---|---|
| version gate | `mVersion` | 0 |
| torn-read guard | `mSequenceNumber` | 7320 |
| frame de-duplication | `mSequenceNumber` (unchanged ⇒ same frame) | 7320 |
| pause / restart / replay detection | `mGameState` 8, `mSessionState` 12, `mRaceState` 16 | — |
| pit detection | `mPitMode` 6808, `mPitSchedule` 6812, `mEnforcedPitStopLap` 19248 | — |
| the pits on an overlay | `mPitMode` 6808 and `mPitModes[i]` 9776 (one `ePitMode` each), `mCarFlags` 6816 (bit 3, `CAR_SPEED_LIMITER`) | — |
| lap counting | `mParticipantInfo[i].mCurrentLap` `92+100i`, `.mLapsCompleted` `88+100i`, `.mRacePosition` `84+100i` | — |
| track identity for keying a corner map | `mTrackLocation` 6576, `mTrackVariation` 6640, `mTrackLength` 6704 | — |
| car identity | `mCarName` 6444, `mCarClassName` 6508 | — |
| player row | `mViewedParticipantIndex` 20, `mNumParticipants` 24 | — |
| per-lap timing cross-check | `mLastLapTime` 6720, `mBestLapTime` 6716, `mCurrentTime` 6724 | — |
| session shape | `mSessionDuration` 20576 (minutes), `mSessionAdditionalLaps` 20580 | — |

`mTrackLength` is the natural key alongside `mTrackLocation`/`mTrackVariation` for the deterministic
corner-numbering requirement (`corner-numbering.md`): two different layouts of "Nürburgring" must not collide,
and the header documents both the shortened name and the variation string.

### 4.2 The pits, in the header's own words

`mCarFlags` (6816) is a bit field; the header's `enum CarFlags` lists it completely (S1):

| bit | value | name | what it is |
|---|---|---|---|
| 0 | 1 | `CAR_HEADLIGHT` | headlights on |
| 1 | 2 | `CAR_ENGINE_ACTIVE` | engine running |
| 2 | 4 | `CAR_ENGINE_WARNING` | engine warning |
| **3** | **8** | **`CAR_SPEED_LIMITER`** | **the limiter — the pit limiter a driver switches on** |
| 4 | 16 | `CAR_ABS` | ABS active |
| 5 | 32 | `CAR_HANDBRAKE` | handbrake |
| 6 | 64 | `CAR_TCS` | traction control active |
| 7 | 128 | `CAR_SCS` | stability control active |

There is **no field called "pit limiter"** in the header. The limiter is bit 3, and it is the flag the
game raises when the limiter is on — the one SimHub publishes as `PitLimiterOn`.

`mPitMode` (6808) and `mPitModes[]` (9776, one per participant) carry `enum ePitMode` (Type#7):
`0` none, `1` driving into the pits, `2` in pit, `3` driving out of pits, `4` in garage, `5` driving out
of garage. Modes **1–3 are the pit lane**; **4–5 are the pit box**. `mPitSchedule` (6812) is
`enum ePitSchedule` (Type#8) and says what a stop is scheduled to do, not where the car is.

Measured, not assumed: in `fixtures/shm_dump_ams2_paused_in_pit.bin` (the rig's own capture,
AMS2 1.6.9.8, 196 frames, paused in the pit box), every frame reads `mPitMode = 4`,
`mPitModes[0] = 4` and `mCarFlags = 0x0a` — bit 1 (engine active) and **bit 3 (the limiter)**. So on
this machine's own data the two pit fields agree and bit 3 is lit with the car stationary in the box.
What the capture cannot show is whether bit 3 follows the driver's limiter button while driving: the
rig check is to toggle the limiter in the lane and watch the byte.

---

## 5. Where the struct does not answer the question

Each of these is an explicit gap, not a guess.

### 5.1 `t_s` has no source
There is no timestamp field anywhere in the 158 fields (appendix is exhaustive). The nearest things
are lap-relative: `mCurrentTime` 6724 (`[ UNITS = seconds ]`, current lap), and the twelve
`mCurrentSectorNTimes` / `mFastestSectorNTimes` arrays. Using `mCurrentTime` as `t_s` would reset every
lap and would advance through pauses differently from wall time. `t_s` must be recorder-generated.
Confidence high; it is a statement about the complete field list.

### 5.2 Axis, sign and rotation conventions are absent from the header
The header defines `VEC_X = 0, VEC_Y, VEC_Z` (line 68) and nothing more. It says
`mOrientation[VEC_MAX]  // [ UNITS = Euler Angles ]` without saying the order, the reference frame,
or which axis is vertical. So from the header alone:

* which of `mWorldPosition[0..2]` is up is **unverified**;
* the sign of `mSteering` (positive = left or right) is **unverified**;
* which component of `mLocalAcceleration` is longitudinal and which is lateral, and their signs, is
  **unverified** (the array is m/s², and `÷9.80665` gives g; which index is which cannot be said);
* which component of `mAngularVelocity` is yaw is **unverified** (rad/s, so `×57.29578` gives °/s).

Hint, not evidence: SecondMonitor negates X of the world position and Z of the local acceleration —
`driverInfo.WorldPosition = new Point3D(Distance.FromMeters(-pcVehicleInfo.mWorldPosition[0]), …)` and
`simData.PlayerInfo.CarInfo.Acceleration.ZinMs = -data.mLocalAcceleration[2];` (gitlab
`PCars2DataConvertor.cs`, lines 417 and 230). That tells you a working implementation found a sign
flip necessary *for its own coordinate convention*; it does not tell you the game's axes. Treat the
whole of §5.2 as a checklist item for the first real recording (§8, items 7–11).

### 5.3 The three-zone tyre temperatures and wear direction
`mTyreTempLeft` / `mTyreTempCenter` / `mTyreTempRight` are documented only as three Celsius arrays.
"Left" is a side of the *wheel*, and the inboard side is the left side on the right-hand wheels and
the right side on the left-hand wheels — so `_in`/`_out` cannot be assigned from the header.
Similarly `mTyreWear` is documented only as `[ RANGE = 0.0f->1.0f ]`; whether 0 is "new" is not stated.

Weak signal worth knowing: the **current** SecondMonitor AMS2-capable converter no longer reads these
three arrays at all — it maps `mTyreTemp[k]` only, e.g.
`Temperature.FromCelsius(data.mTyreTemp[(int)WheelIndex.TyreFrontLeft])` (gitlab
`PCars2DataConvertor.cs`, line 289). An older mirror of the same file did use `mTyreTempLeft` etc.
for left/centre/right tyre temps. So a project in production on AMS2 stopped using the three-zone
fields. The reading taken here is "do not assume they carry distinct non-zero values" — but it is an inference
from someone else's code, not a measurement.

### 5.4 The header's own unit comments are not uniformly trustworthy
Two internal contradictions, both in the fetched AMS2 header:

* `float mFuelCapacity;  // [ UNITS = Liters ]   [ RANGE = 0.0f->1.0f ]   [ UNSET = 0.0f ]` — a
  capacity in litres cannot have range 0..1; that range was copied from `mFuelLevel` on the line above.
* `float mEventTimeRemaining;  // [ UNITS = milli-seconds ]` while every neighbouring time field is in
  seconds.

Neither breaks the fuel mapping (the multiply is confirmed by SecondMonitor:
`simData.PlayerInfo.CarInfo.FuelRemaining = Volume.FromLiters(data.mFuelLevel * data.mFuelCapacity);`,
gitlab `PCars2DataConvertor.cs` line 302), but they are the reason the unit column above carries a
confidence note rather than being taken as gospel, and the reason §8 asks for the in-game cross-check.

### 5.5 "A missing value is empty, never zero" fights the struct's own UNSET convention
The header uses `0.0f` as the UNSET sentinel for exactly the channels we care about —
`mTyreTemp[...]  [ UNSET = 0.0f ]`, `mTyreTempLeft/Center/Right  [ UNSET = 0.0f ]` — and `false` for
`mLapInvalidated`. So a genuine 0 °C tyre reading and "this channel is not being written" are the same
bytes. The file format therefore needs a per-row (or per-session) channel-availability flag; the
recorder cannot recover it later. Concrete wording in §6.8.

---

## 6. Reader contract implied by the layout

These are the failure modes the numbers above actually create. Wording is proposed as contract text.

**6.1 Version gate.** `mVersion` is at offset 0, `uint32`. Refuse to decode if it is not 14; do not
fall back to a best guess. *"A row is written only while `mVersion == 14`. Any other value ends the
current recording with a diagnostic naming the value found; the reader never decodes an unknown
struct."*

**6.2 Size gate.** Require the mapped view to be at least 20,700 bytes before reading the last field
(`mLaunchStage` at 20696). *"Open the section read-only; if the published size is under 20,700 bytes,
treat the game as unsupported and record nothing."*

**6.3 Coherent read (torn frame).** The header, line 465: `volatile unsigned int mSequenceNumber;
// 0 at the start, incremented at start and end of writing, so odd when Shared Memory is being filled,
even when the memory is not being touched`. Read `s1`, read the body, read `s2`; retry unless
`s1 == s2` and `s1` is even. SecondMonitor does **not** do this (`GetMappedDataUnSynchronized`); the
Domaslau reader does (`while (page.mSequenceNumber % 2 != 0);`). At 60 Hz against a game writing
per frame, an unsynchronised reader will occasionally emit a half-updated row.

**6.4 Frame de-duplication.** The header, line 14: `//  -The shared memory variables will be updated
once per graphics frame.` So the true sample rate is the render rate, not 60 Hz. *"A sample whose
`mSequenceNumber` is unchanged from the previous sample is a repeat of the previous frame. It is not
a new row: either drop it, or emit it with an explicit `repeat=1` marker. Row count must never be
used as a proxy for elapsed time."* Conversely, if AMS2 renders at 100 fps a 60 Hz sampler loses 40%
of the frames — sample above the expected frame rate and de-duplicate, do not sample at 60 Hz.

**6.5 One-byte `bool`.** `mLapInvalidated` is at 6712 and `mBestLapTime` starts at 6716: the three
bytes 6713–6715 are padding. A C# `bool` field (4 bytes by default in `PtrToStructure`) turns that
1-byte field into 4 and shifts **every** following field. A second reader hits the same trap with
`mIsActive` at 0 followed by `mName` at 1, and with `mAntiLockActive` 6888 / `mBoostActive` 6900 /
`mErsAutoModeEnabled` 20672 / `mClutchOverheated` 20684 / `mClutchSlipping` 20685 /
`mSessionIsPrivate` 20692. SecondMonitor's C# mirror is explicit about it:
`[MarshalAs(UnmanagedType.I1)] public bool mIsActive;`. *"Every C `bool` is read as one byte
(`byte`/`UnmanagedType.I1`), never as a 4-byte BOOL."*

**6.6 Packing.** No member of the struct has alignment greater than 4 (only `uint`, `int`, `float`,
`char`, `bool`), so `Pack = 4`, `Pack = 8` and the compiler default produce the same layout, and
`sizeof = 20700` is 4 × 5175 with no trailing padding. *"No `#pragma pack` is needed; if a reader
disagrees with 20,700 it has a transcription bug, not a packing problem."*

**6.7 Player row.** `mViewedParticipantIndex` is `int` with `UNSET = -1`, `mNumParticipants` is `int`
with `UNSET = -1`. Guard: read position only when
`0 <= mViewedParticipantIndex < min(mNumParticipants, 64)`. *(Secondary confirmation that this index
is the player: `driverInfo.IsPlayer = vehicleIndex == pcarsData.mViewedParticipantIndex;`, gitlab
`PCars2DataConvertor.cs` line 333.)*

**6.8 UNSET vs zero, per §5.5.** *"A channel whose documented UNSET sentinel is present (0.0 for tyre
temperatures and the three-zone temperatures, `false` for `mLapInvalidated`) is written as empty, not
as `0`. Because the struct cannot distinguish a real zero from the sentinel, the recorder records, per
session, the set of channels it ever saw differ from the sentinel; a channel that never differed is
marked unavailable for the whole session."*

**6.9 Fixed-width strings.** `mCarName`, `mTrackLocation`, `mTrackVariation`, `mCarClassName` and
`mTranslatedTrackLocation/Variation` are `char[64]`; `mTyreCompound` is `char[4][40]`. Decode bounded
and stop at the first NUL; do not assume NUL-termination when all 64 bytes are used.

**6.10 Speed is a magnitude.** `mSpeed` is documented `[ RANGE = 0.0f->... ]`, i.e. non-negative, so it
cannot tell forward from reverse. Direction of travel has to come from `mWorldVelocity`/`mLocalVelocity`
(6920/6932, m/s) or the sign of `mGear`. Not a canonical column, but it is why `speed_kmh` alone must
not be used to infer that the car is going backwards.

---

## 7. What could **not** be verified

1. **That AMS2 running today writes this layout.** No AMS2, no Windows and no capture were available. Supported by
   three independent reports (§9) and by the header being a plausible vendor file (its typos are
   vendor-grade: `mLaunchStage;  // [ enum (Type#17) LaunchStage` is cut off mid-comment, and
   `mTractionControlSetting  // [ UNSET = -1 ] Current ABS garage setting.` copies the ABS comment).
   Nothing that was run proves it.
2. **That the CREST2-AMS2 file is byte-identical to the header Reiza ships.** Reiza's own copy was
   never obtained. Reported location inside the game install:
   `Steam\steamapps\common\Automobilista 2\Support\SharedMemory\AMS2_SharedMemoryExampleApp` (Domaslau
   README: *"Automobilista 2 example project can be found in Steam\steamapps\common\Automobilista 2\
   Support\SharedMemory\AMS2_SharedMemoryExampleApp folder."*). Diffable by the driver; not from here.
3. **The actual published size of the mapping at runtime.** 20,700 is the size the struct implies. What
   `NtCreateSection`/`CreateFileMapping` was called with cannot be seen from here.
4. **All of §5.2** — up axis, steering sign, longitudinal/lateral axis assignment, yaw component.
5. **All of §5.3** — in/out vs left/right, wear direction, and whether AMS2 populates the three-zone
   arrays at all.
6. **The real update rate**, and whether `mSequenceNumber` is bumped exactly twice per write in AMS2
   (that is the header's claim about the general protocol, not an AMS2 measurement).
7. **How to enable the section in-game.** Only third-party text says something like Options → System →
   Shared Memory → Project CARS 2. No fetchable Reiza primary source was found, so no menu path is
   stated.
8. **`mBuildVersionNumber`** (offset 4) — documented only as `[ RANGE = 0->... ]   [ UNSET = 0 ]`, with
   no statement of what it identifies. Do not use it to identify the game build without a measurement.
9. **Whether the "unfiltered" input fields** (`mUnfilteredThrottle/Brake/Steering/Clutch`, 6428–6440)
   differ from the filtered ones in AMS2, and which the game's own HUD uses.

---

## 8. What the driver must confirm from a real recording

Ordered so that the cheaper checks come first; each one either confirms a mapping above or replaces an
"unverified".

1. In the AMS2 install folder, open `Support\SharedMemory\` and diff the header against the appendix.
   Confirm `SHARED_MEMORY_VERSION` reads 14 and that the field list in this document's appendix is
   complete and in order.
2. Start a session, run the reader for 10 s, print `uint32` at offset 0. Must be `14`. Also print the
   mapped view length; must be ≥ 20,700.
3. Sample at 200 Hz for 60 s. Record the distinct `mSequenceNumber` values per second (the true frame
   rate) and confirm the value is always even when read, and steps by 2 per write.
4. Fuel: read the in-game litre readout, then check `mFuelLevel * mFuelCapacity` agrees within ~0.5 l.
   This closes §5.4.
5. Tyres: cold car should read ambient (20–30 °C) in `mTyreTemp` — not 0 (that would mean the channel
   is UNSET) and not ~300 (that would mean Kelvin). Then check `mTyreTempLeft/Center/Right` against an
   in-game tyre app: are they populated, are they distinct, and is `Left` hotter on the loaded side?
   This closes §5.3.
6. Wear: run a stint and confirm `mTyreWear` starts near 0 and rises; confirm the direction before
   writing any wear-based analysis.
7. Park on the flat grid, record 10 s: the world-position component that is constant while the other
   two wander is the vertical one. Record which index.
8. Drive straight at ~100 km/h and brake hard in a straight line: the acceleration component that goes
   strongly negative under braking is longitudinal, and its sign under *acceleration* fixes the
   convention. Magnitude under hard braking should be close to 1 g after `÷9.80665`; if it reads ~9.8,
   the field is already g (it is documented m/s², so this is the check that the doc is right).
9. Sweep left and right at constant speed: the component that changes sign with steering is lateral;
   record the sign.
10. Constant-radius turn: the angular-velocity component that tracks the turn is yaw. Confirm
    |yaw_rate| ≈ speed / radius, and record the sign against the steering sign.
11. Steering: turn left, record the sign of `mSteering`. These are the two unverified signs most likely
    to be silently wrong in plots.
12. Gear: confirm reverse reads -1 and neutral 0 (the canonical encoding claims exactly this).
13. Pause the game mid-lap: confirm `mGameState` changes and that rows stop advancing rather than
    writing frozen values as if they were data.

---

## 9. Sources actually fetched

| # | URL | what it establishes | key quotation |
|---|---|---|---|
| S1 | `https://raw.githubusercontent.com/viper4gh/CREST2-AMS2/master/SharedMemory.h` — sha256 `f7a41cfa…6914db`, 22,241 B, repo commit `534ed288…` (2024-01-26) | the AMS2 struct: field order, all units, version 14 | `  SHARED_MEMORY_VERSION = 14` · `  // AMS2 Additions (v10...)` · `\tvolatile unsigned int mSequenceNumber;          // 0 at the start, incremented at start and end of writing, so odd when Shared Memory is being filled, even when the memory is not being touched` |
| S2 | `https://raw.githubusercontent.com/viper4gh/CREST2/master/SharedMemory.h` — sha256 `cabb41ca…d43a94` | the Project CARS 2 v9 struct, for the v9↔v14 comparison | `  SHARED_MEMORY_VERSION = 9` |
| S3 | `https://raw.githubusercontent.com/marcelomanzo/pypcars2api/master/etc/SharedMemory.h` | second mirror of S2, byte-identical — S2 is not a one-off | (identical text to S2) |
| S4 | `https://gitlab.com/winzarten/SecondMonitor/-/raw/master/Connectors/PCars2Connector/PCars2Connector.cs` (MIT) | section name, open-by-name, session/restart logic | `private static readonly string SharedMemoryName = "$pcars2$";` · `// This a state that sometimes occurs when saving pit preset during race // This state is ignored, otherwise it would trigger a session reset` |
| S5 | `https://gitlab.com/winzarten/SecondMonitor/-/raw/master/Connectors/PCars2Connector/SharedMemory/PCars2SharedMemory.cs` (MIT) | independent C# transcription of the struct; the 1-byte-bool trap made explicit | `[MarshalAs(UnmanagedType.I1)]` / `public bool mIsActive;` · `public byte[] mName;` |
| S6 | `https://gitlab.com/winzarten/SecondMonitor/-/raw/master/Connectors/PCars2Connector/DataConvertor/PCars2DataConvertor.cs` (MIT) | worked conversions: fuel litres, tyre temp °C, world position, viewed-participant = player | `simData.PlayerInfo.CarInfo.FuelSystemInfo.FuelRemaining = Volume.FromLiters(data.mFuelLevel * data.mFuelCapacity);` · `Temperature.FromCelsius(data.mTyreTemp[(int)WheelIndex.TyreFrontLeft])` · `driverInfo.WorldPosition = new Point3D(Distance.FromMeters(-pcVehicleInfo.mWorldPosition[0]), …)` · `driverInfo.IsPlayer = vehicleIndex == pcarsData.mViewedParticipantIndex;` |
| S7 | `https://raw.githubusercontent.com/Winzarten/SecondMonitor/master/Foundation/PluginManager/GameConnector/SharedMemory/MappedBuffer.cs` (MIT; GitHub mirror of S4's repo) | how the mapping is opened and that its size is never validated | `_memoryMappedFile = MemoryMappedFile.OpenExisting(_bufferName);` · `_bufferSizeBytes = Marshal.SizeOf(typeof(MappedBufferT));` |
| S8 | `https://raw.githubusercontent.com/Domaslau/AMS2SharedMemoryNet/HEAD/README.md` | runtime report of `mVersion` = 14; the in-game header location | `Console.WriteLine(page.mVersion);` then `## Output` → `14` · `Automobilista 2 example project can be found in Steam\steamapps\common\Automobilista 2\Support\SharedMemory\AMS2_SharedMemoryExampleApp folder.` |
| S9 | `https://raw.githubusercontent.com/Domaslau/AMS2SharedMemoryNet/HEAD/AMS2SharedMemoryNet/Structs/AMS2Page.cs` | second independent transcription used for the field-list cross-check | `public struct AMS2Page` … 157 fields, order identical to S1 |
| S10 | `https://raw.githubusercontent.com/Domaslau/AMS2SharedMemoryNet/HEAD/AMS2SharedMemoryNet/MemoryParser.cs` | the sequence-number retry loop, and `OpenExisting` (never create) | `while (page.mSequenceNumber % 2 != 0); //Documentation says that sequence number should be even otherwise page is still being written to` |
| S11 | `https://gitlab.com/winzarten/SecondMonitor/-/raw/master/LICENSE` | that the SecondMonitor code quoted above is MIT, so its layout claims can be reused verbatim | `MIT License` / `Copyright (c) 2023 Matus Celko` |

Not fetched, and therefore not relied on anywhere above: any Reiza-hosted copy of the header, the
in-game `Support\SharedMemory` folder, the Project CARS 2 API web pages (projectcarsgame.com), any UDP
documentation, SimHub.

Three independent third-party projects report the same two numbers, which is why §3's "AMS2 is v14 /
20,700 B" is rated *medium* rather than *low*. They are corroboration, not evidence, and their offsets
were not used:

* `https://github.com/Domaslau/AMS2SharedMemoryNet` — README output `14` (S8, fetched).
* `https://github.com/mishan/assetto-mcp/pull/92` — "*AMS2's page in the Project CARS 2 layout
  (SharedMemory.h version 14) … it and this layout agree on the size, 20,700 bytes, and on every offset
  checked*".
* `https://github.com/nettocaue/ACC-Telemetry-Overlay-App/pull/4` — "*lê a memória compartilhada
  $pcars2$ (formato Project CARS 2, versão 14). Os offsets foram calculados com um compilador C a partir
  do SharedMemory.h da Reiza (o mesmo arquivo que vem no jogo em Support/SharedMemory)*".

Nothing was re-derived from those three; they are quoted only as independent witnesses to the
version number and size.

---

## 10. Appendix — complete layout of the AMS2 `$pcars2$` struct (v14)

Produced by `gcc` `offsetof`/`sizeof` on the S1 header as fetched; reformatted mechanically. Offsets
are absolute from the start of the section. `sizeof(ParticipantInfo) = 100`, `offsetof(mParticipantInfo)
= 28`, so field *n* of participant *i* is at `offset + 100*i` (e.g. `mCurrentLapDistance` of the player
is `108 + 100*mViewedParticipantIndex`).

`ParticipantInfo` internals: `mIsActive` +0, `mName` +1 (`char[64]`), `mWorldPosition` +68
(`float[3]`), `mCurrentLapDistance` +80, `mRacePosition` +84, `mLapsCompleted` +88, `mCurrentLap` +92,
`mCurrentSector` +96.

To regenerate this table from the header yourself: `python3 regen_offsets.py` (in this directory) with
no argument downloads the S1 URL and prints exactly these rows; pass a local header path instead to run
it on the copy that ships with the game. It was re-run after this document was written and reproduced
all 158 rows byte for byte; run against the v9 header it reports `138 fields`, `sizeof = 20576`, which
is the v9↔v14 comparison above.



| # | field | C type | dims | byte offset | bytes | end (excl.) |
|---:|---|---|---|---:|---:|---:|
| 1 | `mVersion` | unsigned int | - | 0 | 4 | 4 |
| 2 | `mBuildVersionNumber` | unsigned int | - | 4 | 4 | 8 |
| 3 | `mGameState` | unsigned int | - | 8 | 4 | 12 |
| 4 | `mSessionState` | unsigned int | - | 12 | 4 | 16 |
| 5 | `mRaceState` | unsigned int | - | 16 | 4 | 20 |
| 6 | `mViewedParticipantIndex` | int | - | 20 | 4 | 24 |
| 7 | `mNumParticipants` | int | - | 24 | 4 | 28 |
| 8 | `mParticipantInfo` | ParticipantInfo | [STORED_PARTICIPANTS_MAX] | 28 | 6400 | 6428 |
| 9 | `mUnfilteredThrottle` | float | - | 6428 | 4 | 6432 |
| 10 | `mUnfilteredBrake` | float | - | 6432 | 4 | 6436 |
| 11 | `mUnfilteredSteering` | float | - | 6436 | 4 | 6440 |
| 12 | `mUnfilteredClutch` | float | - | 6440 | 4 | 6444 |
| 13 | `mCarName` | char | [STRING_LENGTH_MAX] | 6444 | 64 | 6508 |
| 14 | `mCarClassName` | char | [STRING_LENGTH_MAX] | 6508 | 64 | 6572 |
| 15 | `mLapsInEvent` | unsigned int | - | 6572 | 4 | 6576 |
| 16 | `mTrackLocation` | char | [STRING_LENGTH_MAX] | 6576 | 64 | 6640 |
| 17 | `mTrackVariation` | char | [STRING_LENGTH_MAX] | 6640 | 64 | 6704 |
| 18 | `mTrackLength` | float | - | 6704 | 4 | 6708 |
| 19 | `mNumSectors` | int | - | 6708 | 4 | 6712 |
| 20 | `mLapInvalidated` | bool | - | 6712 | 1 | 6713 |
| 21 | `mBestLapTime` | float | - | 6716 | 4 | 6720 |
| 22 | `mLastLapTime` | float | - | 6720 | 4 | 6724 |
| 23 | `mCurrentTime` | float | - | 6724 | 4 | 6728 |
| 24 | `mSplitTimeAhead` | float | - | 6728 | 4 | 6732 |
| 25 | `mSplitTimeBehind` | float | - | 6732 | 4 | 6736 |
| 26 | `mSplitTime` | float | - | 6736 | 4 | 6740 |
| 27 | `mEventTimeRemaining` | float | - | 6740 | 4 | 6744 |
| 28 | `mPersonalFastestLapTime` | float | - | 6744 | 4 | 6748 |
| 29 | `mWorldFastestLapTime` | float | - | 6748 | 4 | 6752 |
| 30 | `mCurrentSector1Time` | float | - | 6752 | 4 | 6756 |
| 31 | `mCurrentSector2Time` | float | - | 6756 | 4 | 6760 |
| 32 | `mCurrentSector3Time` | float | - | 6760 | 4 | 6764 |
| 33 | `mFastestSector1Time` | float | - | 6764 | 4 | 6768 |
| 34 | `mFastestSector2Time` | float | - | 6768 | 4 | 6772 |
| 35 | `mFastestSector3Time` | float | - | 6772 | 4 | 6776 |
| 36 | `mPersonalFastestSector1Time` | float | - | 6776 | 4 | 6780 |
| 37 | `mPersonalFastestSector2Time` | float | - | 6780 | 4 | 6784 |
| 38 | `mPersonalFastestSector3Time` | float | - | 6784 | 4 | 6788 |
| 39 | `mWorldFastestSector1Time` | float | - | 6788 | 4 | 6792 |
| 40 | `mWorldFastestSector2Time` | float | - | 6792 | 4 | 6796 |
| 41 | `mWorldFastestSector3Time` | float | - | 6796 | 4 | 6800 |
| 42 | `mHighestFlagColour` | unsigned int | - | 6800 | 4 | 6804 |
| 43 | `mHighestFlagReason` | unsigned int | - | 6804 | 4 | 6808 |
| 44 | `mPitMode` | unsigned int | - | 6808 | 4 | 6812 |
| 45 | `mPitSchedule` | unsigned int | - | 6812 | 4 | 6816 |
| 46 | `mCarFlags` | unsigned int | - | 6816 | 4 | 6820 |
| 47 | `mOilTempCelsius` | float | - | 6820 | 4 | 6824 |
| 48 | `mOilPressureKPa` | float | - | 6824 | 4 | 6828 |
| 49 | `mWaterTempCelsius` | float | - | 6828 | 4 | 6832 |
| 50 | `mWaterPressureKPa` | float | - | 6832 | 4 | 6836 |
| 51 | `mFuelPressureKPa` | float | - | 6836 | 4 | 6840 |
| 52 | `mFuelLevel` | float | - | 6840 | 4 | 6844 |
| 53 | `mFuelCapacity` | float | - | 6844 | 4 | 6848 |
| 54 | `mSpeed` | float | - | 6848 | 4 | 6852 |
| 55 | `mRpm` | float | - | 6852 | 4 | 6856 |
| 56 | `mMaxRPM` | float | - | 6856 | 4 | 6860 |
| 57 | `mBrake` | float | - | 6860 | 4 | 6864 |
| 58 | `mThrottle` | float | - | 6864 | 4 | 6868 |
| 59 | `mClutch` | float | - | 6868 | 4 | 6872 |
| 60 | `mSteering` | float | - | 6872 | 4 | 6876 |
| 61 | `mGear` | int | - | 6876 | 4 | 6880 |
| 62 | `mNumGears` | int | - | 6880 | 4 | 6884 |
| 63 | `mOdometerKM` | float | - | 6884 | 4 | 6888 |
| 64 | `mAntiLockActive` | bool | - | 6888 | 1 | 6889 |
| 65 | `mLastOpponentCollisionIndex` | int | - | 6892 | 4 | 6896 |
| 66 | `mLastOpponentCollisionMagnitude` | float | - | 6896 | 4 | 6900 |
| 67 | `mBoostActive` | bool | - | 6900 | 1 | 6901 |
| 68 | `mBoostAmount` | float | - | 6904 | 4 | 6908 |
| 69 | `mOrientation` | float | [VEC_MAX] | 6908 | 12 | 6920 |
| 70 | `mLocalVelocity` | float | [VEC_MAX] | 6920 | 12 | 6932 |
| 71 | `mWorldVelocity` | float | [VEC_MAX] | 6932 | 12 | 6944 |
| 72 | `mAngularVelocity` | float | [VEC_MAX] | 6944 | 12 | 6956 |
| 73 | `mLocalAcceleration` | float | [VEC_MAX] | 6956 | 12 | 6968 |
| 74 | `mWorldAcceleration` | float | [VEC_MAX] | 6968 | 12 | 6980 |
| 75 | `mExtentsCentre` | float | [VEC_MAX] | 6980 | 12 | 6992 |
| 76 | `mTyreFlags` | unsigned int | [TYRE_MAX] | 6992 | 16 | 7008 |
| 77 | `mTerrain` | unsigned int | [TYRE_MAX] | 7008 | 16 | 7024 |
| 78 | `mTyreY` | float | [TYRE_MAX] | 7024 | 16 | 7040 |
| 79 | `mTyreRPS` | float | [TYRE_MAX] | 7040 | 16 | 7056 |
| 80 | `mTyreSlipSpeed` | float | [TYRE_MAX] | 7056 | 16 | 7072 |
| 81 | `mTyreTemp` | float | [TYRE_MAX] | 7072 | 16 | 7088 |
| 82 | `mTyreGrip` | float | [TYRE_MAX] | 7088 | 16 | 7104 |
| 83 | `mTyreHeightAboveGround` | float | [TYRE_MAX] | 7104 | 16 | 7120 |
| 84 | `mTyreLateralStiffness` | float | [TYRE_MAX] | 7120 | 16 | 7136 |
| 85 | `mTyreWear` | float | [TYRE_MAX] | 7136 | 16 | 7152 |
| 86 | `mBrakeDamage` | float | [TYRE_MAX] | 7152 | 16 | 7168 |
| 87 | `mSuspensionDamage` | float | [TYRE_MAX] | 7168 | 16 | 7184 |
| 88 | `mBrakeTempCelsius` | float | [TYRE_MAX] | 7184 | 16 | 7200 |
| 89 | `mTyreTreadTemp` | float | [TYRE_MAX] | 7200 | 16 | 7216 |
| 90 | `mTyreLayerTemp` | float | [TYRE_MAX] | 7216 | 16 | 7232 |
| 91 | `mTyreCarcassTemp` | float | [TYRE_MAX] | 7232 | 16 | 7248 |
| 92 | `mTyreRimTemp` | float | [TYRE_MAX] | 7248 | 16 | 7264 |
| 93 | `mTyreInternalAirTemp` | float | [TYRE_MAX] | 7264 | 16 | 7280 |
| 94 | `mCrashState` | unsigned int | - | 7280 | 4 | 7284 |
| 95 | `mAeroDamage` | float | - | 7284 | 4 | 7288 |
| 96 | `mEngineDamage` | float | - | 7288 | 4 | 7292 |
| 97 | `mAmbientTemperature` | float | - | 7292 | 4 | 7296 |
| 98 | `mTrackTemperature` | float | - | 7296 | 4 | 7300 |
| 99 | `mRainDensity` | float | - | 7300 | 4 | 7304 |
| 100 | `mWindSpeed` | float | - | 7304 | 4 | 7308 |
| 101 | `mWindDirectionX` | float | - | 7308 | 4 | 7312 |
| 102 | `mWindDirectionY` | float | - | 7312 | 4 | 7316 |
| 103 | `mCloudBrightness` | float | - | 7316 | 4 | 7320 |
| 104 | `mSequenceNumber` | unsigned int | - | 7320 | 4 | 7324 |
| 105 | `mWheelLocalPositionY` | float | [TYRE_MAX] | 7324 | 16 | 7340 |
| 106 | `mSuspensionTravel` | float | [TYRE_MAX] | 7340 | 16 | 7356 |
| 107 | `mSuspensionVelocity` | float | [TYRE_MAX] | 7356 | 16 | 7372 |
| 108 | `mAirPressure` | float | [TYRE_MAX] | 7372 | 16 | 7388 |
| 109 | `mEngineSpeed` | float | - | 7388 | 4 | 7392 |
| 110 | `mEngineTorque` | float | - | 7392 | 4 | 7396 |
| 111 | `mWings` | float | [2] | 7396 | 8 | 7404 |
| 112 | `mHandBrake` | float | - | 7404 | 4 | 7408 |
| 113 | `mCurrentSector1Times` | float | [STORED_PARTICIPANTS_MAX] | 7408 | 256 | 7664 |
| 114 | `mCurrentSector2Times` | float | [STORED_PARTICIPANTS_MAX] | 7664 | 256 | 7920 |
| 115 | `mCurrentSector3Times` | float | [STORED_PARTICIPANTS_MAX] | 7920 | 256 | 8176 |
| 116 | `mFastestSector1Times` | float | [STORED_PARTICIPANTS_MAX] | 8176 | 256 | 8432 |
| 117 | `mFastestSector2Times` | float | [STORED_PARTICIPANTS_MAX] | 8432 | 256 | 8688 |
| 118 | `mFastestSector3Times` | float | [STORED_PARTICIPANTS_MAX] | 8688 | 256 | 8944 |
| 119 | `mFastestLapTimes` | float | [STORED_PARTICIPANTS_MAX] | 8944 | 256 | 9200 |
| 120 | `mLastLapTimes` | float | [STORED_PARTICIPANTS_MAX] | 9200 | 256 | 9456 |
| 121 | `mLapsInvalidated` | bool | [STORED_PARTICIPANTS_MAX] | 9456 | 64 | 9520 |
| 122 | `mRaceStates` | unsigned int | [STORED_PARTICIPANTS_MAX] | 9520 | 256 | 9776 |
| 123 | `mPitModes` | unsigned int | [STORED_PARTICIPANTS_MAX] | 9776 | 256 | 10032 |
| 124 | `mOrientations` | float | [STORED_PARTICIPANTS_MAX][VEC_MAX] | 10032 | 768 | 10800 |
| 125 | `mSpeeds` | float | [STORED_PARTICIPANTS_MAX] | 10800 | 256 | 11056 |
| 126 | `mCarNames` | char | [STORED_PARTICIPANTS_MAX][STRING_LENGTH_MAX] | 11056 | 4096 | 15152 |
| 127 | `mCarClassNames` | char | [STORED_PARTICIPANTS_MAX][STRING_LENGTH_MAX] | 15152 | 4096 | 19248 |
| 128 | `mEnforcedPitStopLap` | int | - | 19248 | 4 | 19252 |
| 129 | `mTranslatedTrackLocation` | char | [STRING_LENGTH_MAX] | 19252 | 64 | 19316 |
| 130 | `mTranslatedTrackVariation` | char | [STRING_LENGTH_MAX] | 19316 | 64 | 19380 |
| 131 | `mBrakeBias` | float | - | 19380 | 4 | 19384 |
| 132 | `mTurboBoostPressure` | float | - | 19384 | 4 | 19388 |
| 133 | `mTyreCompound` | char | [TYRE_MAX][TYRE_COMPOUND_NAME_LENGTH_MAX] | 19388 | 160 | 19548 |
| 134 | `mPitSchedules` | unsigned int | [STORED_PARTICIPANTS_MAX] | 19548 | 256 | 19804 |
| 135 | `mHighestFlagColours` | unsigned int | [STORED_PARTICIPANTS_MAX] | 19804 | 256 | 20060 |
| 136 | `mHighestFlagReasons` | unsigned int | [STORED_PARTICIPANTS_MAX] | 20060 | 256 | 20316 |
| 137 | `mNationalities` | unsigned int | [STORED_PARTICIPANTS_MAX] | 20316 | 256 | 20572 |
| 138 | `mSnowDensity` | float | - | 20572 | 4 | 20576 |
| 139 | `mSessionDuration` | float | - | 20576 | 4 | 20580 |
| 140 | `mSessionAdditionalLaps` | int | - | 20580 | 4 | 20584 |
| 141 | `mTyreTempLeft` | float | [TYRE_MAX] | 20584 | 16 | 20600 |
| 142 | `mTyreTempCenter` | float | [TYRE_MAX] | 20600 | 16 | 20616 |
| 143 | `mTyreTempRight` | float | [TYRE_MAX] | 20616 | 16 | 20632 |
| 144 | `mDrsState` | unsigned int | - | 20632 | 4 | 20636 |
| 145 | `mRideHeight` | float | [TYRE_MAX] | 20636 | 16 | 20652 |
| 146 | `mJoyPad0` | unsigned int | - | 20652 | 4 | 20656 |
| 147 | `mDPad` | unsigned int | - | 20656 | 4 | 20660 |
| 148 | `mAntiLockSetting` | int | - | 20660 | 4 | 20664 |
| 149 | `mTractionControlSetting` | int | - | 20664 | 4 | 20668 |
| 150 | `mErsDeploymentMode` | int | - | 20668 | 4 | 20672 |
| 151 | `mErsAutoModeEnabled` | bool | - | 20672 | 1 | 20673 |
| 152 | `mClutchTemp` | float | - | 20676 | 4 | 20680 |
| 153 | `mClutchWear` | float | - | 20680 | 4 | 20684 |
| 154 | `mClutchOverheated` | bool | - | 20684 | 1 | 20685 |
| 155 | `mClutchSlipping` | bool | - | 20685 | 1 | 20686 |
| 156 | `mYellowFlagState` | int | - | 20688 | 4 | 20692 |
| 157 | `mSessionIsPrivate` | bool | - | 20692 | 1 | 20693 |
| 158 | `mLaunchStage` | int | - | 20696 | 4 | 20700 |
