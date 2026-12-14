# Stress test of the canonical AMS2 lap-file format

**Subject.** The per-lap CSV of Sim Coach v0.1 (42 canonical columns, ~60 Hz) as applied to an
Automobilista 2 Nordschleife lap of 20.832 km. **Question.** Where does that format break, and what
exact wording fixes it?

**What this document is not.** It is not a shared-memory ABI reference, a units table, a UDP
fallback, a SimHub survey, a SecondMonitor study, a corner-numbering algorithm, or a Windows
timing analysis. Those are the other studies' objects. This document takes the field
*semantics* it needs as cited premises and tests the file format against them.

Every externally checkable statement below is followed by the URL actually fetched, a verbatim
quotation, a confidence, and — where the source does not settle it — what must be measured on a
real recording. Statements that could not be verified are collected in §6 rather than asserted inline.

Reproduce the numbers: `python3 src/budgets.py` and `python3 src/test_replay.py` inside this
directory (paths given relative to this folder).

---

## 1. Ground facts the stress test rests on

### C1 — AMS2 publishes the section `$pcars2$`, and only in "Project CARS 2" shared-memory mode

**Claim.** The canonical source is a named shared-memory section `$pcars2$`; AMS2 offers several
shared-memory dialects and the pCARS2 one must be selected in Options before anything is written.

**Source.** <https://docs.departedreality.com/dr-sim-manager/general/sources/automobilista-2/> —
"**Shared Memory Name**: `$pcars2$`" and "You must select "Project CARS 2" as the shared memory
mode — not "Project CARS" or any other option. AMS2 uses the pCARS2 shared memory format."

**Confidence.** High for the section name and the setting's existence.

**Driver must confirm.** That the section exists at all when the setting is *wrong*, or whether a
stale/empty mapping is created. Design assumption (not a source claim): open the mapping
read-only and never create it, because a reader that creates it can hand the game a mapping of the
wrong size. Confirmed practice in a third-party reader: "ams2.Pages opens the game's `$pcars2$`
mapping with OpenFileMappingW, so it never creates one" (<https://github.com/mishan/assetto-mcp/pull/92>).

### C2 — The authoritative struct definition ships inside the game, and it is version 14, not 6

**Claim.** The publicly mirrored headers are the *pCARS 2* header
(`SHARED_MEMORY_VERSION = 6`) — including a repository *named* for AMS2, whose `SharedMemory_v6.h`
is byte-identical to the pCARS 2 one. AMS2 ships its own, newer header next to an example app, and
that is what the recorder must be built against. Applying the v6 header to AMS2 is a real,
identified bug class — see F3.

**Source (locates the file).** <https://github.com/Domaslau/AMS2SharedMemoryNet> — "Automobilista 2
example project can be found in `Steam\steamapps\common\Automobilista 2\Support\SharedMemory\AMS2_SharedMemoryExampleApp` folder."
The same path appears independently in
<https://github.com/hopperj/ams-league-tracker-monitor> — `python tools/check_sdk.py "C:\SteamLibrary\steamapps\common\Automobilista 2\Support\SharedMemory\AMS2_SharedMemoryExampleApp\SharedMemory.h"`.

**Source (version 14).** <https://github.com/mishan/assetto-mcp/pull/92> — "It refuses any layout
version but 14." and "its page, in the Project CARS 2 layout (SharedMemory.h version 14)". Also
<https://github.com/Skale-Club/xpeed/pull/28> — "ams2: Automobilista 2 (`$pcars2$`, header version
14, sequence-number protocol)".

**For contrast, the v6 header.** <https://raw.githubusercontent.com/viper4gh/CREST2/master/SharedMemory_v6.h>
— "// Header version number to test against / enum { SHARED_MEMORY_VERSION = 6 };".

**Confidence.** Medium-high that AMS2's shipped header is version 14 (three independent
third-party sources agree, one of them quoting the in-game path; none is Reiza). High that the
ubiquitous public header is v6 and differs from AMS2's.

**Driver must confirm (highest-priority item in this document).** Open
`...\Automobilista 2\Support\SharedMemory\AMS2_SharedMemoryExampleApp\SharedMemory.h`, read
`SHARED_MEMORY_VERSION`, and diff its field list against §2 and §7. Everything downstream of this
document assumes that file, and this document has never seen it.

### C3 — The struct is 20,700 bytes; the per-participant sub-struct is 100 bytes

**Claim.** `sizeof(SharedMemory) == 20700` and `sizeof(ParticipantInfo) == 100`.

**Method.** Self-computed, not quoted: the documented field order was transcribed and
offsets computed under C rules (`bool`/`char` 1 byte, `int`/`unsigned`/`float` 4 bytes, 4-byte natural
alignment). Result: ParticipantInfo 100, SharedMemory 20700 (already a multiple of 4, no tail
padding). Script: `src/layout.py`.

**Independent corroboration.** <https://github.com/mishan/assetto-mcp/pull/92> — "Compiled, the
game's header and this layout agree on the size, 20,700 bytes, and on every offset checked."

**Confidence.** High that 20700 is right (two derivations agree). Medium on individual offsets,
which are derived rather than read from a compiler.

**Driver must confirm.** One line of C against the shipped header — `printf("%zu %zu\n", sizeof(SharedMemory), sizeof(ParticipantInfo));` — expecting `20700 100`. Exact offsets belong to
`ams2-shm.md` and nothing in this document depends on one.

### C4 — The only integrity mechanism is a sequence number, and it is a seqlock

**Claim.** AMS2's v14 struct carries `mSequenceNumber`, incremented **on entry and again on exit**
from a write. An odd value means a write is in progress; an even value means the buffer is stable
and unchanged since the last even observation. The pCARS 2 v6 header has **no** such field.

**Source.** <https://raw.githubusercontent.com/Domaslau/AMS2SharedMemoryNet/master/AMS2SharedMemoryNet/Structs/AMS2Page.cs>
— "// Sequence Number to help slightly with data integrity reads / public uint mSequenceNumber;
// 0 at the start, incremented at start and end of writing, so odd when Shared Memory is being
// filled, even when the memory is not being touched". Absence in v6: `grep -i sequence` over
<https://raw.githubusercontent.com/viper4gh/CREST2/master/SharedMemory_v6.h> returns nothing.

**Confidence.** High on the transcription and on the v6 absence. Medium that AMS2 *implements* the
protocol as described — the comment states the intent, not observed behaviour.

**Driver must confirm.** A 5-second capture of raw `mSequenceNumber` at 1 kHz while the car is
moving must show only odd/even alternation with 2-unit steps (0,2,4,…), never a step of 1 or 3.
If it steps by 1, the protocol is different and F2's fix is wrong.

### C5 — The update rate is not 60 Hz, and two authoritative-sounding sources disagree

**Claim.** The pCARS 2 header says the block is refreshed **once per rendered graphics frame**,
i.e. the rate follows frame rate and is a user display setting. AMS2's motion-plugin documentation
says **up to 200 Hz**. These cannot both be a fixed design rate, so the recorder must measure.

**Source A.** <https://raw.githubusercontent.com/viper4gh/CREST2/master/SharedMemory_v6.h> — "// NOTES: … -The shared memory variables will be updated once per graphics frame."

**Source B.** <https://docs.departedreality.com/dr-sim-manager/general/sources/automobilista-2/> —
"**Update Rate**: Up to 200 Hz" and "AMS2's shared memory provides comprehensive, high-frequency
data at 200 Hz."

**Source C (pCARS 1, same engine family, same wording).**
<https://forum.projectcarsgame.com/archive/index.php/t-22252.html> — "It's updated every render
frame, so this really depends on your user settings; ie; Resolution: 'Hz'."

**Confidence.** High that the rate is not a guaranteed 60 Hz. Low on the actual value for AMS2.

**Consequence.** A "60 Hz sampler" is either subsampling (if the block refreshes faster) or
duplicating (if slower). See F1. Sample count per lap therefore varies with GPU load and display
refresh, not just lap time.

**Driver must confirm.** Record `mSequenceNumber` and a host timestamp per poll for 30 s at a
fixed poll rate. The mean step of `mSequenceNumber` per second is the true write rate; its variance
is how much the rate moves.

### C6 — The Nordschleife lap is 20.832 km

**Claim.** The full Nordschleife lap used as the sizing case is 20.832 km.

**Source.** <https://www.nuerburgring.de/info/nuerburgring/race-tracks> — "der traditionsreichen
Nordschleife mit einer Länge von 20,832 Kilometern und der modernen 5,148 Kilometer langen
Grand-Prix-Strecke."

**Confidence.** High for the real circuit. **Not** evidence about AMS2's `mTrackLength`.

**Driver must confirm.** `mTrackLength` from a real AMS2 Nordschleife session. The format must
carry the game's value, not this constant: see F11.

### C7 — There is no top-level lap-distance field

**Claim.** `mCurrentLapDistance` exists only inside the per-participant array. The struct has no
top-level lap distance. The player's value is at `mParticipantInfo[mViewedParticipantIndex]`.

**Source.** <https://raw.githubusercontent.com/Domaslau/AMS2SharedMemoryNet/master/AMS2SharedMemoryNet/Structs/AMS2Page.cs>
— the only lap distance in the file is in `PInfo.cs`
(<https://raw.githubusercontent.com/Domaslau/AMS2SharedMemoryNet/master/AMS2SharedMemoryNet/Structs/PInfo.cs>):
"public float mCurrentLapDistance;  // [ UNITS = Metres ]   [ RANGE = 0.0f->... ]    [ UNSET = 0.0f ]".
The v6 header is identical in this respect.

**Confidence.** High.

**Consequence.** A reader that indexes 0 instead of `mViewedParticipantIndex` silently records
another car's lap distance whenever the player is not participant 0 — which in AMS2 means any
session with AI or in multiplayer.

**Driver must confirm.** That `mViewedParticipantIndex` equals the player's own index and that
`mParticipantInfo[mViewedParticipantIndex].mName` matches the player name.

### C8 — Documented UNSET values collide with legal values

**Claim.** Several fields document `UNSET = 0.0f`, and 0.0 is also a legal reading. A field that
is documented `UNSET = 0.0f` therefore cannot be distinguished from a real zero by inspection.

**Source.** v6 header, e.g. `float mCurrentLapDistance; // [ UNSET = 0.0f ]`,
`float mTyreTemp[TYRE_MAX]; // [ UNITS = Celsius ] [ UNSET = 0.0f ]`,
`float mCurrentTime; // [ UNSET = 0.0f ]`, `float mTrackLength; // [ UNSET = 0.0f ]`;
and by contrast `float mBestLapTime; // [ UNSET = -1.0f ]`. Same text in the AMS2 transcription.

**Confidence.** High (it is the text of the header).

**Consequence.** "A missing value is empty, never zero" is satisfiable for fields that are *absent
from the source*, and **not** satisfiable for fields whose documented sentinel is 0.0. The
contract must say which rule applies where — F9.

### C9 — Tyre temperature appears in one unit Celsius and four units Kelvin in the same struct

**Claim.** `mTyreTemp` is Celsius, while `mTyreTreadTemp`, `mTyreLayerTemp`, `mTyreCarcassTemp`,
`mTyreRimTemp`, `mTyreInternalAirTemp` are Kelvin.

**Source.** v6 header —
"float mTyreTemp[TYRE_MAX];  // [ UNITS = Celsius ]   [ UNSET = 0.0f ]" and
"float mTyreTreadTemp[TYRE_MAX];  // [ UNITS = Kelvin ]", likewise `mTyreLayerTemp`,
`mTyreCarcassTemp`, `mTyreRimTemp`, `mTyreInternalAirTemp` — "// [ UNITS = Kelvin ]".

**Confidence.** High that the header says this.

**Driver must confirm.** Whether `mTyreTemp ≈ mTyreTreadTemp − 273.15` in a real capture. If yes,
they are the same sensor in two units and only one should feed `tyre_temp_*_c`. If no, they are
different sensors and the choice of which one is "surface" is a real decision, not a formality —
see F10 and §8.

### C10 — AMS2 adds per-zone tyre temperatures, and their axis is the car's left/right, not inner/outer

**Claim.** AMS2 v14 adds three 4-element Celsius arrays `mTyreTempLeft`, `mTyreTempCenter`,
`mTyreTempRight`. They are indexed by tyre corner and give the **left / centre / right** zone of
each tyre in the car's frame. The canonical format asks for **inner / mid / outer** per corner.
Those are different axes.

**Source.** AMS2 transcription —
"public float[] mTyreTempLeft;// [TYRE_MAX];    // [ UNITS = Celsius ]   [ UNSET = 0.0f ]",
"public float[] mTyreTempCenter;// [TYRE_MAX];  // [ UNITS = Celsius ]   [ UNSET = 0.0f ]",
"public float[] mTyreTempRight;// [TYRE_MAX];   // [ UNITS = Celsius ]   [ UNSET = 0.0f ]"
under the heading "// AMS2 Additions (v10...)". The v6 header has no such fields.

**Confidence.** High that the fields exist and are labelled Left/Centre/Right. Medium-high on the
inference that for the left-hand tyres, car-left is the *outer* shoulder, so inner/outer swaps
between the left and right sides of the car.

**Driver must confirm.** A long right-hand corner loads the left-hand tyres' outer shoulder. If
`mTyreTempLeft[FL]` rises more than `mTyreTempRight[FL]` there, then "Left = outer on the left
side" and `tyre_temp_fl_in_c = mTyreTempRight[FL]`. If it is the other way, the mapping inverts.
This is a two-minute test and it decides 8 of the 42 columns.

### C11 — Enum *values* drift between the v6 header and AMS2 v14

**Claim.** AMS2 inserts `GAME_INGAME_INMENU_TIME_TICKING` at value 4 in `GameState`, shifting every
later member by one. A reader built on the v6 constants therefore misreads AMS2's states, and a
reader built on AMS2's constants misreads pCARS 2's. `PitMode` drifts too.

**Source A (v6).** <https://raw.githubusercontent.com/viper4gh/CREST2/master/SharedMemory_v6.h> —
`GAME_EXITED = 0, GAME_FRONT_END, GAME_INGAME_PLAYING, GAME_INGAME_PAUSED, GAME_INGAME_RESTARTING,
GAME_INGAME_REPLAY, GAME_FRONT_END_REPLAY, GAME_MAX` → RESTARTING **= 4**, REPLAY **= 5**.

**Source B (AMS2 v14).** <https://raw.githubusercontent.com/Domaslau/AMS2SharedMemoryNet/master/AMS2SharedMemoryNet/Enums/GameState.cs>
— `GAME_EXITED = 0, GAME_FRONT_END, GAME_INGAME_PLAYING, GAME_INGAME_PAUSED,
GAME_INGAME_INMENU_TIME_TICKING, GAME_INGAME_RESTARTING, GAME_INGAME_REPLAY, GAME_FRONT_END_REPLAY,
GAME_MAX` → RESTARTING **= 5**, REPLAY **= 6**, FRONT_END_REPLAY **= 7**.

**PitMode.** v6: `PIT_MODE_NONE = 0, PIT_MODE_DRIVING_INTO_PITS, PIT_MODE_IN_PIT,
PIT_MODE_DRIVING_OUT_OF_PITS, PIT_MODE_IN_GARAGE, PIT_MODE_MAX` (MAX = 5). AMS2 v14
(<https://raw.githubusercontent.com/Domaslau/AMS2SharedMemoryNet/master/AMS2SharedMemoryNet/Enums/PitMode.cs>)
inserts `PIT_MODE_DRIVING_OUT_OF_GARAGE` before MAX (MAX = 6).

**Confidence.** High — both lists were read directly and are quoted above.

**Consequence — this is the single most damaging format bug available.** Using v6 constants on
AMS2: `GAME_INGAME_RESTARTING (4)` collides with AMS2's **in-menu, time ticking** state, so every
pause-menu visit is misread as a session restart and splits the lap; `GAME_INGAME_REPLAY (5)`
collides with AMS2's RESTARTING. Conversely, `>= GAME_INGAME_PAUSED` style range tests change
meaning. See F3.

**Driver must confirm.** Log raw `mGameState`, then perform: pause, resume, open the in-session
menu, restart session, enter replay. The observed integers, in that order, identify the mapping
empirically and cost five minutes.

### C12 — The vendor's own API documentation is gone

**Claim.** The pCARS 2 API page that every reader cites as the primary source no longer exists.

**Source.** `https://www.projectcarsgame.com/two/project-cars-2-api/` returns `301 Moved
Permanently` to `https://totobetaparlay.com` (fetched; a betting site now owns the domain).

**Confidence.** High (observed directly).

**Consequence.** No vendor document is available to settle any question in this document. Every
field meaning here rests on header comments — i.e. on the game's own source, which is better — and
on third-party transcriptions of it. This is why §7 is long and §8 exists.

---

## 2. The column inventory this format has to carry

42 columns, counted from the specification (`src/replay.py` asserts `len(COLS) == 42`). The right-hand
column is what feeds each one on AMS2 v14. "derived" means a documented arithmetic conversion on
the recorder side; the conversions themselves belong to `ams2-units-and-signs.md`, and they are used here
only to establish whether a column can be non-empty.

| # | canonical column | AMS2 v14 field | how |
|---|---|---|---|
| 1 | `t_s` | `mCurrentTime` | derived (see F4) |
| 2 | `lap_dist_m` | `mParticipantInfo[mViewedParticipantIndex].mCurrentLapDistance` | direct — **not** top-level (C7) |
| 3–5 | `x_m`,`y_m`,`z_m` | `mParticipantInfo[mViewedParticipantIndex].mWorldPosition[0..2]` | direct — **not** top-level (C7) |
| 6 | `speed_kmh` | `mSpeed` (m/s) | derived ×3.6 |
| 7–9 | `throttle`,`brake`,`clutch` | `mThrottle`,`mBrake`,`mClutch` | direct, 0..1 |
| 10 | `steering` | `mSteering` | direct, −1..1 |
| 11 | `gear` | `mGear` | direct, int, −1 R / 0 N |
| 12–13 | `rpm`,`max_rpm` | `mRpm`,`mMaxRPM` | direct |
| 14–15 | `lat_g`,`long_g` | `mLocalAcceleration[0..2]` (m/s²) | derived ÷9.80665 |
| 16 | `yaw_rate_dps` | `mAngularVelocity[?]` (rad/s) | derived ×180/π; axis assignment is C-unknown |
| 17–20 | `wheel_rps_fl/fr/rl/rr` | `mTyreRPS[4]` (rev/s) | direct — units already match the column |
| 21–24 | `tyre_temp_fl/fr/rl/rr_c` | `mTyreTemp[4]` (Celsius) | direct; "surface" is not in the header — F10 |
| 25–36 | `tyre_temp_{fl,fr,rl,rr}_{in,mid,out}_c` | `mTyreTempLeft/Center/Right[4]` | direct, **AMS2 v14 only**, axis remap — C10, F10 |
| 37–40 | `tyre_wear_fl/fr/rl/rr` | `mTyreWear[4]` (0..1) | direct — units already match the column |
| 41 | `fuel_l` | `mFuelLevel` × `mFuelCapacity` | derived — and the header contradicts itself, F9 |
| 42 | `lap_valid` | `mLapInvalidated` / `mLapsInvalidated[mViewedParticipantIndex]` | direct, but see F12 |

**Completeness result.** On AMS2 v14 every one of the 42 columns has a source field: nothing is
"not provided". On the pCARS 2 v6 format the twelve zone columns do not exist and must be written
empty. That asymmetry — a column that is populated on one source path and absent on another — is
why "missing" has to be a first-class value in the format rather than an afterthought (F9).

**Per-source completeness, stated explicitly.** "Not provided" means the column is written empty
for that source, per F9.

| source path | columns not provided |
|---|---|
| AMS2 v14 shared memory (`$pcars2$`, the target) | **none** — all 42 have a source field |
| pCARS 2 v6 shared memory, or any reader that surfaces only the v6 struct | 25–36 (`tyre_temp_*_{in,mid,out}_c`), absent from v6 (C10) |
| a source that reports only per-tyre temperature | 25–36, same twelve |
| SimHub common data | **not assessed here** — that is `simhub-as-source.md`'s question, and no claim is made about it |

**The trap in rows 2–5.** `mWorldPosition` and `mCurrentLapDistance` exist *only* inside
`ParticipantInfo` — verified: `grep WorldPosition` over the AMS2 transcription returns only
`PInfo.cs`, and over the v6 header only the `ParticipantInfo` member. A reader that copies
participant 0 records another car's position and distance whenever the player is not index 0.

---

## 3. Failure modes, quantified, with the wording that fixes each

### F1 — Frame identity: duplicates or silent subsampling

**Symptom.** Either the same physics frame appears as two or more consecutive rows, or most
physics frames never appear at all. Downstream, derivative channels acquire artificial zeros
(duplicate pair) or aliased spikes (subsampling).

**Mechanism.** The block is refreshed on the *game's* schedule, the recorder polls on *its* own
schedule. Nothing in the pCARS 2 v6 struct identifies a frame; AMS2 v14 has `mSequenceNumber`,
which is the fix, and using it is ruling F1 below (C4, C5). At a 60 Hz poll:

| block write rate | result at 60 Hz poll |
|---|---|
| 30 Hz | 50 % of rows are duplicates |
| 45 Hz | 25 % of rows are duplicates |
| 60 Hz | nominally 1:1, in practice drifting in and out of phase |
| 144 Hz | 58 % of physics frames are never observed (1 of every 2.4) |
| 200 Hz | 70 % of physics frames are never observed (1 of every 3.33) |

**Why it matters at Nordschleife scale.** An 8-minute lap yields 28,800 rows at 60 Hz. If the game
renders at 30 Hz while we poll at 60 Hz, half of those rows are duplicates of their predecessor —
14,400 rows carrying 7,200 distinct frames. The file's row count then says nothing about sample
rate, and every "per-sample" statistic (mean throttle, brake histograms, steering-rate) is wrong by
up to 2×. Conversely at 144 Hz render only ~12,000 distinct frames reach an 8-minute file and the
rest of the physics is simply absent.

**Contract wording (normative).**

> A snapshot is admitted only if `mSequenceNumber` is even and unchanged across the copy
> (read → copy → re-read). A snapshot whose `mSequenceNumber` equals the last admitted one is
> discarded. `mSequenceNumber` is the *only* valid frame-identity token; comparing whole structs,
> comparing `mCurrentTime`, and comparing accelerations are all forbidden.

> The recorder must record, per lap, the number of polls, the number of admitted rows and the
> number of discards by reason. A lap whose admitted/polled ratio is below 0.5 must be flagged
> `sampling_shortfall`.

**Residual risk.** If the driver's test in C4 shows `mSequenceNumber` stepping by 1, this rule is
wrong and must be replaced by whole-struct comparison. That is why C4's experiment comes first.

### F2 — Torn reads

**Symptom.** A row whose fields belong to two different physics updates — the classic is
`lap_dist_m` from lap *N* next to `speed_kmh` from lap *N+1*. Offline it looks like an impossible
discontinuity and is usually blamed on the game.

**Mechanism.** A 20,700-byte structure is written in place while the reader copies it. There is no
lock. The seqlock (C4) is the defence, and it is available **only on the AMS2 v14 path**.

**Quantified.** The probability is a property of the writer's duty cycle and is not measurable from
here (§8). What is quantifiable is the consequence: **one** torn row per lap is enough to produce a
false "lap distance decreased by more than 100 m" event, and any splitter that treats a distance
decrease as a lap boundary turns one torn read into two bogus laps (F5).

**Contract wording.**

> On a sequence change during the copy, retry. After three consecutive failures discard the sample
> and increment `torn_read_count`. A lap with `torn_read_count > 0` is flagged `torn_reads`.

> A decrease in `lap_dist_m` of more than 50 m between consecutive rows **within the same
> `mCurrentLap`** is recorded as a `sequence_break`, never as a lap boundary. (The decrease at a
> genuine boundary is ~`mTrackLength` and is expected there.)

### F3 — Enum drift: AMS2's "in menu" reads as a session restart

**Symptom.** Laps split at random moments when the driver opens the in-session menu; or the replay
screen is treated as a restart; or pit-exit logic never fires.

**Mechanism.** C11. AMS2 v14 inserts `GAME_INGAME_INMENU_TIME_TICKING = 4`; the value the pCARS 2
v6 header assigns to `GAME_INGAME_RESTARTING`. Any recorder or plugin built on the v6
constants misclassifies AMS2 states:

| raw `mGameState` | v6 header says | AMS2 v14 actually means |
|---|---|---|
| 3 | `GAME_INGAME_PAUSED` | `GAME_INGAME_PAUSED` (same) |
| **4** | `GAME_INGAME_RESTARTING` | **`GAME_INGAME_INMENU_TIME_TICKING`** |
| **5** | `GAME_INGAME_REPLAY` | **`GAME_INGAME_RESTARTING`** |
| **6** | `GAME_FRONT_END_REPLAY` | **`GAME_INGAME_REPLAY`** |

Same class of bug for `mPitMode` (v14 inserts `PIT_MODE_DRIVING_OUT_OF_GARAGE = 5`, so
`PIT_MODE_MAX` is 6, not 5; any `mode < PIT_MODE_MAX` range check silently accepts a new value).

**Contract wording.**

> All enum values used by the recorder must be defined against the header version actually
> detected in memory (`mVersion`), and the mapping used must be written into the session sidecar.
> A recorder that cannot state which header version it parsed must refuse to run.

> Boolean range tests of the form `state >= X` are forbidden on game-state and pit-mode enums;
> only equality against named members is permitted.

### F4 — `t_s` has no definition

**Symptom.** Lap times computed from the first and last `t_s` disagree with the game's own lap
time by the length of a pause; or two rows share a timestamp and the analysis divides by zero; or
an enduro file's timestamps jump backwards mid-race.

**Mechanism.** The specification asks for "t_s" without saying which clock. The candidates are the game's
`mCurrentTime` (session seconds, documented, authoritative for lap timing) and a host monotonic
clock (strictly increasing, includes pauses). The field is float32.

**Precision — the part that is *not* a problem.** `mCurrentTime` is float32 seconds; its
quantisation is 30.5 µs at 420 s, 244 µs at 1 h, 3.9 ms at 10 h. It exceeds 1 ms only after
2 h 16 m of session time, and would equal a full 60 Hz interval only after ~36 h. **So float32
`t_s` is not a precision limit at Nordschleife scale** and should not be "fixed" with a double; the
problems are semantic (duplicates, pauses, restarts), not numerical. Same for `lap_dist_m`:
quantisation at 20832 m is 1.95 mm against 1.16 m of travel per 60 Hz sample at 250 km/h — a ratio
of 1:592.

**Contract wording.**

> `t_s` is `mCurrentTime` written unmodified: the game's session clock in seconds, as float32.
> It is **non-decreasing** within a file, not necessarily strictly increasing. A row is never
> dropped merely because its `t_s` equals the previous row's.

> A decrease in `t_s` ends the file (F8). A file therefore never contains two sessions.

> Consumers must treat Δt = 0 as "no advance" and skip any derivative across it; the recorder must
> not synthesise timestamps.

> The sidecar records `median_dt_s`, `max_dt_s`, and `gap_s` = the sum of Δt over 1.5 × median.
> A consumer computing lap time chooses between `t_s` span and `t_s` span − `gap_s`; both are
> derivable, neither is invented.

### F5 — Lap boundary: a distance wrap is not a lap

**Symptom.** One lap becomes two, with the second lap containing the car's reverse-out of a gravel
trap; or a lap boundary is missed entirely and two laps merge.

**Mechanism.** `mCurrentLapDistance` resets at the line, so `lap_dist[i] < lap_dist[i-1]` looks like
a boundary — and also happens when the car spins, reverses over the line, is reset to the pits, or
after a torn read (F2). Conversely a lap can begin with a first sample already past 0.

**Quantified.** At 250 km/h one sample covers 1.16 m; the 20.8 km lap is ~18,000 samples. Each
false split corrupts two laps and doubles the file count for a session.

**Contract wording.**

> A lap boundary is a change in `mParticipantInfo[mViewedParticipantIndex].mCurrentLap`,
> reconciled against `mLapsCompleted`; the recorder records both values in every row's sidecar
> accounting and closes the file when `mCurrentLap` changes by exactly one.

> A change of `mCurrentLap` by more than one, a non-increase of `mLapsCompleted`, or a distance
> decrease while `mCurrentLap` is unchanged, is a `sequence_break` and is flagged on the lap, never
> treated as a boundary.

### F6 — Out-laps and standing starts

**Symptom.** The first "lap" of a session has a `t_s` span running from the start of the session
clock rather than from the start line — minutes rather than ~8 — and comparing it to real laps
poisons any best-lap statistic.

**Mechanism.** Before the first line crossing the car is on the grid or in the pit lane, and
`mCurrentLap` is already counting.

**Contract wording.**

> `lap_valid` is the *game's* verdict only (F12) and is never used to mean "usable". Recorder-side
> judgements live in the sidecar `flags` array. A lap is flagged `out_lap` when its first row's
> `lap_dist_m` is above `min(0.005 × mTrackLength, 50 m)` — using 50 m alone when `mTrackLength` is
> still 0, which is its documented UNSET value (C8).

> `lap_valid` and `flags` are separate columns/fields precisely so that "the game said it counted"
> and "we consider it comparable" can be audited against each other later.

### F7 — Pit stops inside a lap

**Symptom.** A lap that includes a pit stop is compared with flying laps and appears 30–60 s slow;
or a pit stop is invisible in the file because no column records it.

**Mechanism.** The canonical format has no pit column at all. The only signal in the frame is
`mPitMode` ∈ {NONE, DRIVING_INTO_PITS, IN_PIT, DRIVING_OUT_OF_PITS, IN_GARAGE,
DRIVING_OUT_OF_GARAGE} — with the value-drift caveat of F3.

**Contract wording.**

> The recorder writes every `mPitMode` transition into the sidecar as `(t_s, from, to)`. Any lap
> containing `IN_PIT` or `IN_GARAGE` is flagged `pit_in_lap`. The recorder does not decide whether
> the game counts such a lap; it records the game's `lap_valid` (F12) alongside, so the two can be
> compared.

**Driver must confirm.** Whether AMS2 continues `mCurrentLapDistance` through a pit stop or resets
it at the pit box. Experiment E4 below.

### F8 — Session restart and clock discontinuity

**Symptom.** A single file contains two sessions: `t_s` jumps backwards, `mCurrentLap` resets,
`lap_dist_m` restarts, and every lap statistic across the seam is nonsense.

**Mechanism.** `GAME_INGAME_RESTARTING` — value **5** on AMS2, **4** on the v6 header (F3), so a
v6-based recorder will miss the restart *and* fire on the in-menu state.

**Contract wording.**

> A file is closed when any of: `mGameState == GAME_INGAME_RESTARTING`; `t_s` decreases;
> `mCurrentLap` decreases; `mLapsCompleted` decreases. The next file gets a new session id.

> Lap numbering is per session and monotonic; it is never reused, and it never continues across a
> session id.

### F9 — "Missing is empty, never zero" is not universally satisfiable

**Symptom.** Either a real 0 is reported as absent, or an absent value is reported as 0 — and in
the second case a tyre at "0 °C" and a fuel load of "0 L" look like plausible measurements.

**Mechanism.** C8: `mCurrentLapDistance`, `mTyreTemp`, `mCurrentTime`, `mTrackLength` all document
`UNSET = 0.0f`, and 0.0 is a legal value for at least two of them (a car sitting on the start line
has `lap_dist_m = 0`; a session that has just begun has `mCurrentTime = 0`). The header also contradicts itself on fuel: `mFuelLevel` documented
`[ RANGE = 0.0f->1.0f ]`, and `mFuelCapacity` documented `[ UNITS = Liters ]   [ RANGE = 0.0f->1.0f ]`
— litres with a 0..1 range is impossible, so one of the two annotations is a copy-paste error and
the recorder cannot know which without measuring.

**Contract wording.**

> A column is written empty **iff** (a) the source does not produce it (columns 25–36 on the
> pCARS 2 v6 path, and on any other source path that turns out to lack them), or (b) it exceeds its
> documented range, or (c) it is NaN/Inf. Otherwise the value is written as read, including 0.

> "Empty means the source did not produce a value" — it does **not** mean "the value looked like
> the documented sentinel". Where a documented sentinel collides with a legal value, the contract
> forbids invention and requires the recorder to list the collision in the sidecar
> (`unset_collision: ["mTyreTemp", "mCurrentLapDistance"]`).

> `fuel_l` is written only when `0 ≤ mFuelLevel ≤ 1.0001` **and** `mFuelCapacity > 0`; otherwise
> empty with flag `fuel_unavailable`. Raw `mFuelLevel` and `mFuelCapacity` are recorded in the
> sidecar for every session so the identity `fuel_l = mFuelLevel × mFuelCapacity` can be re-derived
> or corrected offline.

> `lap_dist_m` identical to the previous row for more than 0.5 s while `|speed_kmh| > 18` is a
> `lap_dist_stale` fault on the lap.

### F10 — Tyre temperature: two unit systems, and an axis that is not the one the column names

**Symptom.** Tyre temperatures off by 273 (a Kelvin value copied into a Celsius column reads
90 → 363), or inner/outer swapped on one side of the car, halving the apparent setup signal.

**Mechanism.** C9 (Celsius and Kelvin in the same struct) and C10 (`Left/Center/Right` is the car's
axis; the column asks for inner/mid/outer per corner, and for the two left-hand tyres "car left"
is the *outer* shoulder, so the mapping must swap between left and right).

**Quantified.** 8 of the 42 columns (columns 25–32; all 12 zone columns if the swap is wrong on
both sides) depend on this one inference.

**Contract wording.**

> `tyre_temp_*_c` is always Celsius. Any source field documented in Kelvin is converted by the
> recorder, and the conversion is recorded in the sidecar (`kelvin_source: true`).

> Plausibility gate: a tyre temperature outside [−40, 200] °C is a fault, not a value. This single
> check catches every failure to convert from Kelvin (a 363 K reading lands outside the range) and
> every conversion applied twice (90 °C → −183 °C).

> The inner/mid/outer assignment for columns 25–36 must be a named, versioned table in the config,
> not inline code, because C10 shows which of the two mappings is right is still unconfirmed.

**Driver must confirm.** Experiment E6 (constant-radius corner: outer shoulder must run hotter).
Until then the mapping in §2 is *provisional* and is marked medium confidence.

### F11 — The file has no identity: no lap number, no track, no car, no header

**Symptom.** A directory of CSVs cannot be attributed to a track, a car, a struct version or a lap;
two sessions' `lap_003.csv` overwrite each other; a file written by an older column set is read as
if current.

**Mechanism.** The format defines 42 columns and nothing else — not even whether a header row
exists.

**Contract wording.**

> Layout: `<session_id>/lap_<NNN>.csv`, `<session_id>/session.json`, `<session_id>/closed`.
> `lap_<NNN>.csv` line 1 is the header: exactly the 42 column names in the fixed order of §2,
> comma-separated, ASCII, no quoting. Lines 2.. are data rows with exactly 42 fields.

> `session.json` is written at session start and finalised at close. Required keys: `schema`
> (integer, starting at 1), `game`, `game_build`, `shm_header_version`, `struct_bytes`,
> `sequence_protocol`, `track_location`, `track_variation`, `track_length_m`, `car_name`,
> `car_class`, `session_type`, `columns` (the 42 names), `decimal_places` (per column),
> `enum_map`, `clock_source`, `poll_hz_measured`, `unset_collision`, `flags_legend`.

> A CSV whose directory has no `session.json` is not a lap file and must be refused by the reader.

> `track_length_m` is the game's `mTrackLength`, never a constant. A lap whose last `lap_dist_m`
> differs from `mTrackLength` by more than 1 % is flagged `length_mismatch`.

### F12 — `lap_valid` is a per-row column whose value is only known at the end of the lap

This is the most structural flaw in the format as briefed.

**Symptom.** A lap invalidated at 90 % distance has ~90 % of its rows saying "valid". A consumer
that tests "all rows valid" labels the lap clean; one that tests "any row invalid" labels every lap
invalid. Both are wrong, and the file cannot tell them apart.

**Mechanism.** `mLapInvalidated` is a live flag. The game's verdict for a lap exists only at the
lap boundary. Writing it per row therefore writes a *provisional* value into a column that reads as
final.

**Quantified.** 26,000 of 28,800 rows in an 8-minute lap carry the wrong verdict in that scenario.

**Contract wording.**

> `lap_valid` is the **last** column and is always exactly one character: `0` or `1`, or empty when
> the lap was never closed. When a lap closes, the final verdict is written into every row of the
> file before the file is published.

> In-place backfill is a one-byte overwrite at a constant offset from the end of each line. Fixed
> *decimal places* are required (F14) but fixed *width* is not, because the column is last.

> Verdict source: `mLapsInvalidated[mViewedParticipantIndex]`. `mLapInvalidated` is recorded
> alongside in the sidecar; if the two disagree at lap close, `lap_valid` is left empty and the lap
> is flagged `verdict_conflict`.

> A reader must treat `lap_valid` empty as "unknown", never as 0 and never as 1, and a lap file with
> no `closed` marker has empty `lap_valid` throughout.

**Verified implementable.** `src/replay.py` implements the backfill, and
`src/test_replay.py` T5 and T8 check that all rows of a lap invalidated late end up at `0` and that
the last field is one byte — the two properties the backfill depends on.

### F13 — Row and byte budgets: 25,000 rows is a lap-time assumption

**Symptom.** A fixed-capacity row buffer sized at 25,000 truncates the longest laps; or a session's
disk use surprises everyone; or a crash loses a whole lap.

**Quantified** (`src/budgets.py`, measured by writing real files in `src/test_replay.py` T9/T10):

| lap time | rows @ 60 Hz | rows @ 100 Hz | rows @ 200 Hz |
|---|---|---|---|
| 6:57 (417 s) | 25,020 | 41,700 | 83,400 |
| 7:00 | 25,200 | 42,000 | 84,000 |
| 8:00 | 28,800 | 48,000 | 96,000 |
| 8:30 | 30,600 | 51,000 | 102,000 |

The specification's "about 25,000 rows" corresponds to 417 s at 60 Hz. Any slower lap exceeds it, and the
whole table moves by 3.3× if the block really refreshes at the vendor's stated 200 Hz (C5).

Bytes per fully populated 8:00 lap, 42 columns, measured by round-tripping through the writer:

| serialisation | bytes/row | one lap (28,800 rows) |
|---|---|---|
| fixed 2–4 decimals (F14 policy) | 287 | **8.27 MB** |
| raw float32 `repr`, 17 digits | 645 | 18.6 MB (2.53×) |
| binary float32, for comparison | 168 | 4.84 MB |

At the vendor's stated 200 Hz the same lap is 96,000 rows and **27.58 MB**, measured — and a
one-hour session is 720,000 rows, **207 MB**. That is the point at which "write CSV and sort it out
later" stops being a design, and the point at which F13's streaming and F11's session directory
stop being optional.

**Contract wording.**

> No fixed-capacity row storage. Rows stream to the lap file with a flush at least every second and
> an explicit flush-and-close at lap boundary.

> The lap file is unpublished until it is closed: write `lap_NNN.csv.tmp`, finalise `lap_valid`
> (F12), flush, close, rename to `lap_NNN.csv`, then create `<session_id>/closed` for the session.
> An interrupted lap leaves a `.tmp` and no `closed` marker, which is a legitimate, detectable
> state — not a corrupt file that must be guessed about.

> With ~8 MB per lap there is no performance reason to stream: buffer the lap in memory, which is
> also what makes the F12 backfill free.

### F14 — Numeric formatting: reproducibility, and the float32-repr trap

**Symptom.** Files twice as large as they need to be; two runs on the same data differ byte-wise;
a comma decimal separator shreds the CSV; `-0.000` appears next to `0.000`; `nan` and `inf` get
written and every downstream parser either fails or propagates them.

**Mechanism.** Serialising a float32 through a language's default float formatter emits the
shortest string that release-trips the *double*, which for a float32 is 17 significant digits of
quantisation noise: `0.30000001192092896` instead of `0.3`.

**Quantified.** 645 B/row vs 287 B/row — 2.53×, measured (§F13).

**Contract wording.**

> Fixed decimal places per column, listed in `session.json.decimal_places` and identical for every
> row. Decimal point `.`; no thousands separators; no exponent unless |x| < 1e-4 or |x| ≥ 1e7.
> Formatting is locale-independent (the invariant culture, not the machine's).

> `-0` is normalised to `0`. NaN and ±Inf are never written: the cell is left empty and the row is
> flagged. Integers (`gear`, `lap_valid`) are written without a decimal point.

> Byte-for-byte determinism is required: the same frame stream must produce the same file on two
> runs. This is what makes the write path regression-testable without the game, which is the only
> testing available here.

**A note on where float32 precision *does* cost you.** It does not affect `t_s` or `lap_dist_m`
(F4). It affects `x_m`/`y_m`/`z_m` through the *derived* speed diagnostic: differencing consecutive
positions amplifies quantisation by 1/Δt. At 60 Hz the noise floor is 3.6·60·ULP km/h:

| coordinate magnitude | ULP | speed-from-position noise |
|---|---|---|
| 500 m | 0.031 mm | 0.007 km/h |
| 5 km | 0.49 mm | 0.11 km/h |
| 20.8 km | 1.95 mm | 0.42 km/h |
| 100 km | 7.8 mm | 1.69 km/h |
| 1000 km | 62.5 mm | 13.5 km/h |

> Contract wording: the recorder computes `speed_kmh` from `mSpeed` only, never by differencing
> positions. The position-derived speed is computed once per lap as a *cross-check*; a median
> absolute difference above 2 km/h indicates either a coordinate-frame or a units error and flags
> the lap `speed_crosscheck_failed`.

---

## 4. The fourteen rulings, in one place

An implementer should be able to check off the contract from this list; the normative text for
each is in §3.

| # | ruling | cost if ignored |
|---|---|---|
| F1 | admit a frame only by even-and-unchanged `mSequenceNumber`; dedupe on it | 25–50 % duplicate rows, or 58–70 % of frames lost |
| F2 | retry on sequence change during copy; distance decrease ≥ 50 m is a `sequence_break` | 1 torn row → 2 bogus laps |
| F3 | enums defined per detected header version; no `>=` range tests | pause menu splits every lap |
| F4 | `t_s` = `mCurrentTime` unmodified, non-decreasing; Δt=0 allowed and not smoothed | lap time inflated by menu time; divide-by-zero |
| F5 | lap boundary = change of `mCurrentLap`, never a distance wrap | reversing out of a gravel trap becomes an extra lap |
| F6 | `lap_valid` = game verdict only; `out_lap` goes in sidecar flags | a 3-minute out-lap becomes the reference lap |
| F7 | record every `mPitMode` transition; flag `pit_in_lap` | pit laps compared with flying laps |
| F8 | restart / backwards clock / laps completed decreasing → new session id | two sessions in one file |
| F9 | empty means "not produced"; documented sentinels are *not* re-interpreted; `fuel_l` guarded | fabricated 0 °C tyres and 0 L fuel |
| F10 | Celsius always, Kelvin converted and recorded; [−40, 200] gate; versioned zone table | 363 °C tyres; inner/outer swapped on one side |
| F11 | `session.json` sidecar made mandatory; `track_length_m` from the game | unattributable CSVs; length drift |
| F12 | `lap_valid` last, one byte, backfilled at close; empty = unknown | 26,000 of 28,800 rows carry a false verdict |
| F13 | no fixed row capacity; stream/buffer a whole lap; `.tmp` → rename → `closed` | truncated long laps; undetectable partial files |
| F14 | fixed decimals, locale-independent, no NaN/Inf, byte-deterministic | 2.5× file size; non-reproducible output |

---

## 5. What the driver must confirm, as runnable experiments

Written so that each one produces a yes/no that changes a ruling. Ordered by how much of the
design each one unblocks. None needs anything but AMS2, the recorder's raw dump, and a stopwatch.

**E1 — Header identity (blocks everything).**
Open `...\Automobilista 2\Support\SharedMemory\AMS2_SharedMemoryExampleApp\SharedMemory.h`. Record
`SHARED_MEMORY_VERSION`, compile `sizeof(SharedMemory)` and `sizeof(ParticipantInfo)`, and diff the
field list against §2. *Expected:* 14 and `20700 100`. *If not:* every offset in the project is
wrong, and this document's C4/C10/C11 premises need rechecking before any code is written.

**E2 — Sequence protocol (blocks F1/F2).**
Log `mSequenceNumber` plus a host timestamp per poll at ≥ 1 kHz for 10 s while driving.
*Decide:* steps of exactly 2 (seqlock as documented) → adopt F1's rule verbatim; steps of 1 (a
plain counter) → replace the parity test with a change test; no change at all while driving → the
field is not maintained on this build, and F2's defence disappears, which must be recorded as a
known limitation.

**E3 — Game-state mapping (blocks F3).**
Log raw `mGameState` while performing, in order: pause, unpause, open the in-session menu, close it,
restart the session, enter the replay screen. *Expected on AMS2 v14:* 3, 2, 4, 2, 5, 6.
*If the observed sequence is 3, 2, 4, 2, 6, 5 or similar:* the transcription in C11 is wrong for
this build and the enum map in the sidecar must be corrected — which is exactly why the contract
requires that map to be recorded per session rather than hardcoded.

**E4 — Lap distance through the pits (blocks F5/F7).**
Drive a lap, enter the pits mid-lap, stop, rejoin, complete the lap. Plot `lap_dist_m` against
`t_s` and mark `mPitMode` transitions. *Decide:* does distance keep increasing through the pit lane
(→ F7's flagging rule is sufficient), reset at the pit box (→ a `sequence_break` rule is needed),
or freeze (→ the `lap_dist_stale` detector fires)? Also record whether the game counts that lap.

**E5 — Does `t_s` advance while paused or in the menu? (blocks F4).**
Note `mCurrentTime` and a wall clock, pause for 30 s, unpause, note both again; then repeat with the
in-session menu open. *Decide:* if `mCurrentTime` advanced by ~30 s while paused, then `t_s` is wall
time for the lap and the sidecar `gap_s` accounting is mandatory for honest lap times; if it froze,
`gap_s` should be ~0 and a nonzero `gap_s` indicates dropped samples instead.

**E6 — Tyre-temperature axis and units (blocks 12 of 42 columns).**
On a long constant-radius corner (Nordschleife has several), log `mTyreTemp`,
`mTyreTreadTemp`, `mTyreTempLeft/Center/Right` for all four wheels. *Decide:* (a) does
`mTyreTemp ≈ mTyreTreadTemp − 273.15`? (b) on a sustained right-hander, does `mTyreTempLeft[FL]`
or `mTyreTempRight[FL]` climb first? The answer to (b) fixes the inner/outer assignment; getting it
wrong mirrors 8 columns.

**E7 — World-coordinate magnitude and axis (blocks F14's cross-check).**
Record min/max of `mWorldPosition[0..2]` over a full lap. *Decide:* which axis is constant-ish (the
up axis), and the magnitude — from the table in F14, a coordinate spread beyond ~100 km makes the
position-derived speed useless as a cross-check and the check must be disabled rather than trusted.

**E8 — `mTrackLength` (blocks F11).**
Read it on the Nordschleife layout used. *Expected:* near 20,832 m per C6, but the layout matters —
the 24 h layout is a different track and would legitimately report a different length. Record
`mTrackLocation` and `mTrackVariation` alongside, since they are the only layout identity in the
struct.

**E9 — Fuel (blocks F9).**
At three known fuel loads, record `mFuelLevel` and `mFuelCapacity`. *Decide:* is `mFuelLevel` in
0..1 (→ multiply) or already in litres (→ the header's RANGE annotation is the error)? Is
`mFuelCapacity` in litres (→ the header's RANGE annotation is the error)? Until answered, `fuel_l`
must be written only under F9's guard, and the raw pair recorded.

**E10 — When does `mLapInvalidated` flip? (blocks F12).**
Deliberately cut a corner at 25 %, 50 % and 90 % of a lap, and separately spin without leaving the
track. Record the row index at which the flag changes. *Decide:* if it flips immediately at 25 %,
F12's backfill is required (the per-row live value would be wrong for 75 % of the lap). If it only
ever changes at the boundary, the column could be written directly — but the backfill is still the
safer implementation, so this experiment mainly tells you how bad the naive version would be.

**E11 — Is 60 Hz enough? (bounds the whole sampling design).**
Record one lap at 200 Hz and downsample to 60 Hz. Compare peak `yaw_rate_dps`, peak brake pressure
proxy, and steering-rate extrema. *Decide:* if the 60 Hz peaks are within a few percent, 60 Hz is a
defensible canonical rate; if they lose 20 % or more, the canonical format needs either a higher
rate or a documented decimation filter, and that is a change to the specification rather than to the file.

---

## 6. What could not be verified

Stated plainly, because a guessed version of any of these would be worse than the gap.

1. **The contents of AMS2's shipped header.** `SharedMemory.h` from the game was never seen. Every
   layout, field name and enum value attributed to AMS2 v14 comes from a third-party C#
   transcription (`Domaslau/AMS2SharedMemoryNet`) that carries the header's comments verbatim, plus
   two independent statements that the version is 14 and the size 20,700 bytes. The transcription
   is consistent with the independent size arithmetic — which is evidence of care, not of
   correctness. **E1 settles it.**
2. **The actual refresh rate of `$pcars2$`.** Two fetched sources disagree (once per graphics frame
   vs "up to 200 Hz", C5) and neither could be measured. Everything in F1/F13 is parameterised on it
   rather than assuming it.
3. **Whether `mSequenceNumber` behaves as its comment says.** The seqlock protocol is documented in
   a comment; no odd value, retry or step size has been observed. **E2.**
4. **The enum-to-behaviour mapping on AMS2.** C11's table is arithmetic on two fetched enum
   listings, and is certain *as arithmetic*; which raw value AMS2 actually writes when the in-session
   menu opens is not verified. **E3.**
5. **Which physical sensor `mTyreTemp` is**, and therefore which field the canonical "surface °C"
   column should come from. The header names `mTyreTemp` in Celsius and `mTyreTreadTemp` in Kelvin
   without saying which is the surface. C9/F10 mark this open. **E6.**
6. **The inner/outer mapping.** The reading that car-left is the outer shoulder on left-hand tyres is
   inference from the word "Left", not a documented fact. Marked medium confidence in C10, and the
   mapping in §2 is explicitly provisional. **E6.**
7. **`mCurrentLapDistance` behaviour outside 0..trackLength** — whether it is negative before the
   start line, zero, or already positive; and what it does in the pit lane. The header documents
   `RANGE = 0.0f->...`, which asserts non-negative but does not describe the pit lane. **E4.**
8. **Whether `mCurrentTime` advances while paused or in a menu.** The existence of a distinct
   `GAME_INGAME_INMENU_TIME_TICKING` state is suggestive (why name a menu state after time ticking
   unless time keeps ticking?) but is not a statement about `mCurrentTime`. **E5.**
9. **Whether AMS2 populates `mFuelCapacity` in litres.** The header annotates it `[ UNITS = Liters ]`
   and simultaneously `[ RANGE = 0.0f->1.0f ]`, which cannot both be true. **E9.**
10. **AMS2's behaviour on invalidated laps** — whether `mLapInvalidated` is live mid-lap or
    boundary-only, and whether `mLapInvalidated` and `mLapsInvalidated[i]` agree. **E10.**
11. **Any lap time for the Nordschleife in AMS2.** None is asserted, deliberately; every row
    count in §3 is tabulated against lap time rather than against a claimed lap time. The specification's
    25,000 rows implies 417 s at 60 Hz, and that is the only use made of it.
12. **The vendor's own documentation.** Gone: `projectcarsgame.com/two/project-cars-2-api/` now
    301s to an unrelated betting site (C12). No official statement on any field in this document
    could be obtained, so "the header says" is the strongest available form of evidence.
13. **Real-world behaviour of the reference implementation.** `src/replay.py` has only ever been fed
    synthetic frames. Its tests prove the contract is implementable and internally consistent; they
    do not prove it matches AMS2.

---

## 7. Sources actually fetched

| id | URL | used for |
|---|---|---|
| S1 | `https://raw.githubusercontent.com/viper4gh/CREST2/master/SharedMemory_v6.h` | v6 struct, units, UNSET values, update-rate note, v6 enums |
| S2 | `https://raw.githubusercontent.com/viper4gh/CREST2-AMS2/master/SharedMemory_v6.h` | byte-identical to S1 (md5 `66dc6c22…`), so the "AMS2" mirror is *not* AMS2-specific |
| S3 | `https://raw.githubusercontent.com/Domaslau/AMS2SharedMemoryNet/master/AMS2SharedMemoryNet/Structs/AMS2Page.cs` | AMS2 v14 field list, `mSequenceNumber`, zone temps |
| S4 | `https://raw.githubusercontent.com/Domaslau/AMS2SharedMemoryNet/master/AMS2SharedMemoryNet/Structs/PInfo.cs` | `mCurrentLapDistance`, `mWorldPosition` inside the participant struct |
| S5 | `https://raw.githubusercontent.com/Domaslau/AMS2SharedMemoryNet/master/AMS2SharedMemoryNet/Enums/GameState.cs` | AMS2 enum values |
| S6 | `https://raw.githubusercontent.com/Domaslau/AMS2SharedMemoryNet/master/AMS2SharedMemoryNet/Enums/PitMode.cs` | AMS2 pit-mode values |
| S7 | `https://github.com/Domaslau/AMS2SharedMemoryNet` | in-game header location |
| S8 | `https://docs.departedreality.com/dr-sim-manager/general/sources/automobilista-2/` | `$pcars2$`, the PCARS2 mode setting, "Up to 200 Hz" |
| S9 | `https://www.nuerburgring.de/info/nuerburgring/race-tracks` | 20.832 km |
| S10 | `https://forum.projectcarsgame.com/archive/index.php/t-22252.html` | "updated every render frame … Resolution: 'Hz'" |
| S11 | `https://github.com/mishan/assetto-mcp/pull/92` | 20,700 bytes; "refuses any layout version but 14" |
| S12 | `https://github.com/Skale-Club/xpeed/pull/28` | "header version 14, sequence-number protocol" |
| S13 | `https://github.com/hopperj/ams-league-tracker-monitor` | in-game header path |
| S14 | `https://www.projectcarsgame.com/two/project-cars-2-api/` | fetched; 301 to an unrelated site (C12) |

Confidence in S3–S6 as a *transcription* of the game's header: medium-high. They are the only
public statement of AMS2's v14 layout that could be found, they reproduce the header's comment style
exactly, and the size they imply matches an independent compile (S11). They are not Reiza.

## 8. Reproducing the analysis

```
src/SharedMemory_v6_pcars2.h              # S1, as fetched (md5 66dc6c227e3242fac91df78266fd7b39)
src/SharedMemory_v6_crest2_ams2_mirror.h  # S2, byte-identical to the above
src/AMS2Page.cs       # S3
src/PInfo.cs          # S4
src/Enums_GameState.cs, src/Enums_PitMode.cs   # S5, S6
src/layout.py         # struct offsets and sizeof, computed from the field list
src/budgets.py        # column count, row counts, ULP table, CSV byte measurements
src/replay.py         # reference write path implementing F1-F14
src/test_replay.py    # nine tests, all passing (T1-T9)
```

`python3 src/layout.py`, `python3 src/budgets.py`, `python3 src/test_replay.py`. No network needed;
no game needed. The tests exercise torn reads, duplicates, paused states, distance wraps, late
invalidation, absent channels, restarts, the one-byte backfill property, and a full 28,800-row lap.
