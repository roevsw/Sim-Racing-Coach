# AMS2 `$pcars2$` — units, signs and the canonical-column mapping (verified, revised)

> **Status: accepted — this is the mapping the AMS2 adapter is written from.** It was
> rejected once on four rows that contradicted `CONTRACT.md`, revised, then accepted.
>
> Checks that were run before acceptance: `mSpeed` 32.9303 == `|mWorldVelocity|` exactly;
> `v/|mTyreRPS[0]|` = 0.3111 m against `v/2π|rps|` = 0.0495 m; `mTyreTreadTemp − 273.15` = 68.65 vs
> `mTyreTemp` 68.51; the two cars at `mCurrentLapDistance` 541.869 are 3.11 m apart in X–Z and 0.101 m
> in Y; `mLocalAcceleration[2]` = −2.179 at full throttle equals `mWorldAcceleration · v̂` = +2.178
> forward, so the body axis points backwards. The GiansRaggio quotations were confirmed verbatim in
> the fetched sources.
>
> **One premise to distrust:** C3.1.6's chain from "cargan las DERECHAS". Load on the right-hand tyres
> happens in a *left*-hand corner, which supports neither of the two readings the document gives it.
> The canonical sign is therefore only safe because CONTRACT §15 C6 tests the finished `lat_g` against
> `speed × yaw_rate`: if the chain is inverted, C6 fails on the first lap and the fix is one negation.
> Treat C3.1.6 as a prior and C6 as the gate.

# AMS2 `$pcars2$`: units, ranges and sign conventions, and the canonical-column mapping

Scope: semantics — units, ranges, signs, *not* byte offsets.
Everything below is either quoted from a source actually fetched, or derived by arithmetic shown here, or
explicitly marked **unverified**. Confidence is stated per claim.

---

## 0. Scope

This document answers, for each canonical frame column, *what the number in AMS2's shared memory means*
and *what transformation (if any) turns it into the canonical column*. Byte layout, offsets and total
struct size are covered by `ams2-shm.md` and are deliberately **not** asserted here (see §2 for the one
place where the layout decides which fields even exist).

---

## 1. Sources actually fetched

| id | source | URL fetched |
|----|--------|-------------|
| **S1** | SMS/„MWL" `SharedMemory.h` **version 6** (Project CARS 2 header, with `[ UNITS = … ] [ RANGE = … ] [ UNSET = … ]` annotations), vendored in CREST2-AMS2 | `https://raw.githubusercontent.com/viper4gh/CREST2-AMS2/master/SharedMemory_v6.h` |
| **S2** | Same header, **version 14** (superset: PCARS2 v8 additions + AMS2 v10 additions + v13/v14), `SHARED_MEMORY_VERSION = 14` | `https://raw.githubusercontent.com/viper4gh/CREST2-AMS2/master/SharedMemory.h` |
| **S3** | `example.json.txt` — a real ~10 Hz-era **PC2 v5** frame dumped by CREST2 (Azure Circuit, Renault Mégane RS 265), used for arithmetic cross-checks | `https://raw.githubusercontent.com/viper4gh/CREST2-AMS2/master/example.json.txt` |
| **S4** | SecondMonitor (MIT), AMS2 connector: `SharedMemory/Ams2SharedMemory.cs`, `DataConvertor/Ams2DataConvertor.cs`, `Ams2Connector.cs` | `https://gitlab.com/winzarten/SecondMonitor/-/raw/master/Connectors/AMS2Connector/SharedMemory/Ams2SharedMemory.cs` · `…/DataConvertor/Ams2DataConvertor.cs` · `…/Ams2Connector.cs` |
| **S5** | `GiansRaggio/ams2-dash` (fork of `lucianograndim/ams2-dash`): `ams2_shm.py`, `bridge_shm.py`, `ams2_telemetry.py`, `ams2_tyres.py`, `ams2_srt.py`, `ams2_strategy.py`, `docs/ESTADO.md`. Third-party, but it is a **working AMS2 `$pcars2$` reader/recorder** whose comments record live measurements with sample sizes. | `https://raw.githubusercontent.com/GiansRaggio/ams2-dash/master/ams2_shm.py` (etc.) |
| **S6** | CREST2-AMS2 `README.md` (how AMS2 is configured to publish the section) | `https://raw.githubusercontent.com/viper4gh/CREST2-AMS2/master/README.md` |
| **S7** | CREST2-AMS2 `Globals.h` (quotes Slightly Mad's integrity-check advice) | `https://raw.githubusercontent.com/viper4gh/CREST2-AMS2/master/Globals.h` |

Known provenance limits of each: S1/S2 are SMS's own header text, vendored by a third party — authoritative
for *intent*, not proof of what AMS2 *writes*. S3 is **PC2, not AMS2**, and version 5, so it is used only for
ratio self-consistency, never as evidence about AMS2 directly. S4 is a reader's interpretation (MIT code,
no measurements published). S5 contains real measurements but is a single third-party codebase (one author's
corpus, Spanish-language comments) — its quantitative claims are treated as *strong leads* (medium confidence),
not as primary documentation.

---

## 2. Which fields exist at all (the one layout fact this document needs)

**Claim 2.1** — AMS2 publishes the Project CARS 2 struct in a named section called `$pcars2$`.
- Source: S4, `Ams2Connector.cs`: `private static readonly string SharedMemoryName = "$pcars2$";` and S5, `ams2_shm.py`: `MAP_NAME = "$pcars2$"`; S6: *"Enable Shared Memory \"Project CARS2\" mode in the settings"*.
- Confidence: **high**.

**Claim 2.2** — The header version that carries the AMS2-only tyre-zone fields is v10+; the file currently
maintained as the AMS2 header is v14, and v14 is what a working AMS2 reader validates against.
- Source: S2 `enum { SHARED_MEMORY_VERSION = 14 };` plus the block commented `// AMS2 Additions (v10...)` containing `mTyreTempLeft`, `mTyreTempCenter`, `mTyreTempRight`, `mRideHeight`, `mSessionDuration`. S5 `ams2_shm.py`: `SHARED_MEMORY_VERSION = 14` and *"Layout verificado contra el header oficial (SHARED_MEMORY_VERSION 14)"*; S5 `bridge_shm.py` rejects any frame with `if d.mVersion != ams2_shm.SHARED_MEMORY_VERSION`.
- Confidence: **medium-high**.
- **Conflict, unresolved, and the project's resolution:** S4 declares `public const int SHARED_MEMORY_VERSION
  = 13;`, and the struct as fetched ends at `mLaunchStage` with neither `mClutchSlipping` (present but
  commented out) nor `mSessionIsPrivate` (a v14 addition) — so it is not the v14 layout either. The two most
  complete readers disagree about the live version number (13 vs 14). The resolution, which the
  adapter must implement: **accept `mVersion ∈ {13, 14}`; always log it and write it into the session file;
  gate field availability on the length actually mapped, so v14-tail fields absent under 13 mark those
  channels unavailable (CONTRACT §3 `channels.json`) instead of refusing the session; refuse to decode any
  other version.** Under that rule the AMS2-only tyre-zone block (`mTyreTempLeft/Center/Right`, v10+) must be
  marked unavailable rather than read short.
- Driver must confirm: print `mVersion` and `mBuildVersionNumber` on the first live frames of a session and record them in the lap-file header.

**Claim 2.3** — Field values are per *graphics frame*, not per fixed 60 Hz tick.
- Source: S2 header NOTES: *"The shared memory variables will be updated once per graphics frame."*
- Confidence: **high**.
- Consequence: at a requested 60 Hz sampling rate you will see the same frame two or three times when the
  game renders below 60 fps; `mSequenceNumber` (Claim 3.14) is the only reliable de-duplicator. Lap rows
  should be stamped with the reader's own clock and de-duplicated on `(mSequenceNumber)`.

---

## 3. Claims: units, ranges, sign conventions

Format: **claim** / source + quotation / confidence / what the driver must confirm.

### 3.1 Scalars: speed, rpm, pedals, steering, gear

**C3.1.1 — `mSpeed` is metres per second.**
Source S2: `float mSpeed;  // [ UNITS = Metres per-second ]   [ RANGE = 0.0f->... ]`. S5 `ams2_telemetry.py`
uses `round(d.mSpeed * 3.6, 2)` for `speed_kmh`; S4 uses `Velocity.FromMs(...)`. Confidence: **high**.
→ `speed_kmh = mSpeed × 3.6`.
Driver must confirm: nothing for the scale; but see C3.1.2 for *what* speed it is.

**C3.1.2 — `mSpeed` is the 3-D magnitude of the world velocity (it includes vertical motion).**
Arithmetic on S3: `mSpeed = 32.9303` and `‖mWorldVelocity‖ = 32.9303` exactly, while the horizontal
part `√(vx²+vz²) = 32.7366` — i.e. `mSpeed` matches the **full** vector, not the ground-plane part.
Confidence: **medium-high** (single frame, PC2 v5; internally exact).
Driver must confirm: log `‖mWorldVelocity‖ − mSpeed` on 3 laps; expect |diff| < 0.01 m/s everywhere. If it
holds, `speed_kmh` can be trusted as ground speed up to the vertical-velocity contribution (≈ 3 % on a
10 % gradient).

**C3.1.3 — `mRpm`, `mMaxRPM` are revolutions per minute.**
Source S2: `float mRpm; // [ UNITS = Revolutions per minute ]`, `float mMaxRPM; // [ UNITS = Revolutions per
minute ]`. S3 confirms magnitudes (5871.44 / 6500). Confidence: **high**.
Driver must confirm: nothing; sanity = `mMaxRPM` constant within a session and equal to the car's limiter.

**C3.1.4 — pedals are fractions 0…1; `mSteering` is −1…+1.**
Source S2: `float mBrake; // [ RANGE = 0.0f->1.0f ]`, `mThrottle`, `mClutch` same;
`float mSteering; // [ RANGE = -1.0f->1.0f ]`. Confidence: **high** for the range and for "no scaling to
0…255 or 0…100" (same file, all three pedals).
Driver must confirm: full-travel check — press each pedal to the stop; value must reach ≈1.00 and not 0.98
(the canonical columns want 0…1, so no rescaling is needed, but a documented dead-zone offset would matter).

**C3.1.5 — Two parallel pedal/steering sets exist: `mUnfiltered*` (raw input) and `m*` (what the sim applies).**
Source S2 lists both, e.g. `float mUnfilteredThrottle; // [ RANGE = 0.0f->1.0f ]` next to `float mThrottle;`.
S4 takes driver input from `mUnfilteredSteering` (`simData.InputInfo.SteeringInput = data.mUnfilteredSteering;`);
S5 records **both** (`"throttle" = mUnfilteredThrottle`, `"steer" = mUnfilteredSteering`, `"steer_f" = mSteering`).
Confidence: **high** that both exist; the *difference* between them is not documented in any fetched source.
Driver must confirm: on a lap with ABS/TC active, plot `mThrottle − mUnfilteredThrottle`; S4's TC heuristic
(`Math.Abs(data.mUnfilteredThrottle - data.mThrottle) > 0.01`) assumes the filtered value is the
assist-modified one.
**Recommended canonical decision:** `throttle`/`brake`/`clutch`/`steering` = the `mUnfiltered*` fields
(driver input — this is what lap comparison is about), and additionally store the filtered values in
extra columns; if only one may be stored, store `mUnfiltered*` and say so in the file header.

**C3.1.6 — Steering sign: positive is *left*. Confidence LOW-MEDIUM — must be confirmed.**
The header gives the range only and says nothing about direction (C3.1.4). S5 gives two *measured*
premises that can be chained: (a) `ams2_srt.py`: *"accel_x es lateral: \"accel_x>0 => cargan las DERECHAS\", fijado
por temperatura en 69 sesiones"* — i.e. lateral acceleration `mLocalAcceleration[0] > 0` is a **right-hand**
corner; (b) `docs/ESTADO.md`: *"gforce[1] corr −0,873 con el volante"* where `gforce[1]` is the same lateral
channel. So steering and right-hand cornering carry opposite signs ⇒ **steering > 0 is a left turn**.
Confidence: **low-medium** (two-step inference from a third party's correlations; the sign of (a) is itself
inferred from tyre temperatures).
Driver must confirm with **test D5** (§6) / CONTRACT C2.
**Consequence for the adapter:** canonical `steering = −raw` under CONTRACT R3 (positive = right), until C2
shows the raw field already reads positive in a right-hander.

**C3.1.7 — `mGear`: −1 reverse, 0 neutral, 1… forward — and a third value −2 can appear.**
Source S2: `int mGear; // [ RANGE = -1 (Reverse)  0 (Neutral)  1 (Gear 1)  2 (Gear 2)  etc... ] [ UNSET = 0
(Neutral) ]`. Source S4 (`Ams2DataConvertor.cs`) handles `case -2:` explicitly (maps it to an empty string),
which is evidence AMS2 actually emits −2 for "no gear information". Confidence: **high** for −1/0/1…;
**medium** for −2 being reachable.
→ Canonical `gear` = `mGear` for ≥ −1; **emit empty for −2** (the canonical rule "missing is empty, never
zero" applies; do not silently write 0, which means neutral).

### 3.2 Motion: axes, velocities, angular velocity, acceleration, orientation

**C3.2.1 — In the **world** frame the vertical axis is **Y**; the ground plane is X–Z.**
Source S5 `ams2_srt.py`: *"SRT guarda world_position como [x, z, y] — el VERTICAL es el componente 2, no el 1
como en la shared memory de AMS2. Se detectó midiendo rangos en una vuelta de Spielberg: [0]=791 m, [1]=1250 m,
[2]=64 m, y 64 m es justo el desnivel del circuito. La prueba dura es el largo integrado del trazado: con los
componentes (0,2) da 1952 m y con (0,1) da 4310, contra 4305 de lap_distance."*
Independent check run on S3 (PC2 v5, 18 cars): the two cars at **identical** `mCurrentLapDistance = 541.869`
sit at `[146.32, 34.9527, 96.9293]` and `[149.03, 35.05, 95.39]` — i.e. 3.1 m apart in the X–Z plane and
**0.10 m** apart in Y. Two cars side by side on a road differ horizontally, not vertically. Over the
275 m → 616 m stretch of that lap, Y rises 7.82 → 41.46 (33.6 m over 341 m ≈ 10 % grade, plausible for the
Monaco climb) while X varies 121 m and Z 316 m — if X were up that would be a 36 % climb.
Confidence: **high** (two independent lines, one of them explicit and quantitative for AMS2).
Driver must confirm: **test D1** (§6) — integrate `√(dx²+dz²)` along a Nordschleife lap using
`mParticipantInfo[player].mWorldPosition`; the result must match `mTrackLength` within a few percent. Using
(x,y) instead gives a wildly wrong length (S5's numbers: 1952 vs 4310 m).

**C3.2.2 — `mParticipantInfo[i].mWorldPosition` is in **metres**, world space.**
Source S2: `float mWorldPosition[VEC_MAX]; // [ UNITS = World Space  X  Y  Z ]`; the magnitudes in S3
(hundreds of metres) and S5's integrated-length test agree. Confidence: **high**.
Note: there is **no** car-level `mWorldPosition`; the viewed car's position lives only inside
`mParticipantInfo[mViewedParticipantIndex]` (S2, whole file — the struct has no other world-position field).
Driver must confirm: that in *this* AMS2 build the entry at `mViewedParticipantIndex` is your car (see D2 —
S5 reports that in multiplayer the viewed index follows the **camera**, so match by driver name instead).

**C3.2.3 — `mLocalVelocity` = [lateral, vertical, longitudinal] m/s, with **longitudinal negative when moving forward**.**
Source S2: `float mLocalVelocity[VEC_MAX]; // [ UNITS = Metres per-second ]` (no axis meaning).
S5 `ams2_telemetry.py`: `("local_vx", … mLocalVelocity[0] …)  # lateral m/s -> slip angle del auto` and
`("local_vz", … mLocalVelocity[2] …)  # longitudinal m/s`; S5 `docs/ESTADO.md`: *"local_vz tiene el signo
opuesto: el nuestro es negativo hacia adelante (−63,6..−17,8 m/s avanzando)"*.
Check on S3: `mLocalVelocity = [-0.0046, -0.2905, -32.9289]` with `mSpeed = 32.9303` — the longitudinal
component is index 2 and it is negative while the car moves forward. Confidence: **high** (two sources,
one arithmetic).
Consequence: do not derive speed or longitudinal g from `mLocalVelocity[2]` without the minus sign.

**C3.2.4 — `mAngularVelocity` is rad/s; index **1** (the vertical axis) is the yaw rate.**
Source S2: `float mAngularVelocity[VEC_MAX]; // [ UNITS = Radians per-second ]`. Axis assignment is **not** in
the header; it follows from C3.2.1/C3.2.3. S5 `ams2_telemetry.py` labels the three components explicitly:
`("ang_vel_x", …) # pitch rate`, `("ang_vel_y", …) # yaw rate (rotacion eje vertical)`, `("ang_vel_z", …) # roll
rate`, and `docs/ESTADO.md` records `angular_vel[2] corr −0,963 con el volante` (that is the *export* channel
whose order is permuted, see the same note). Confidence: **medium-high**.
→ `yaw_rate_dps = mAngularVelocity[1] × 180/π` (1 rad/s = 57.2958 °/s).
**Sign is unverified.** Driver must confirm with **test D4** (steady constant-radius circle; yaw rate must be
constant and change sign with the direction of the circle; then fix the canonical sign convention in the
file header). Target per CONTRACT R4: positive = counter-clockwise seen from above = a left-hand corner; if D4
shows the opposite, the adapter negates and records that in the session file.

**C3.2.5 — `mLocalAcceleration` is m/s²; index 0 = lateral, 1 = vertical, 2 = longitudinal.**
Source S2: `float mLocalAcceleration[VEC_MAX]; // [ UNITS = Metres per-second ]` (sic — the unit text is
truncated in SMS's own header; the value is acceleration, m/s², as the magnitude in S3 shows: a car at
118 km/h at full throttle reports 2.18).
S5 `ams2_srt.py`: *"Los vectores de CUERPO van [longitudinal, lateral, vertical] y los nuestros [lateral,
vertical, longitudinal] (accel_x es lateral: \"accel_x>0 => cargan las DERECHAS\", fijado por temperatura en
69 sesiones)"*; measured correlations in `docs/ESTADO.md`: *"gforce[0] corr −0,669 con (acelerador−freno),
gforce[1] corr −0,873 con el volante, [2] con sd 0.03 = vertical"*.
Check on S3: `mLocalAcceleration = [0.0248, 0.1947, -2.1787]` at full throttle in 3rd gear — index 2 is
the only one with the magnitude of a real longitudinal acceleration, and it is negative for acceleration
(consistent with C3.2.3). Confidence: **medium-high** for the axis order and units; **medium** for signs.
→ `long_g = −mLocalAcceleration[2] / G` (positive = accelerating), `lat_g = −mLocalAcceleration[0] / G`
(raw positive = to the driver's right; CONTRACT R4 wants positive when the centripetal acceleration points
to the driver's left, i.e. positive in a left-hander). For `G`: CONTRACT §2 specifies `÷ 9.81`; S5 uses
9.80665. The difference is 0.03 %, far below any other error here — use **9.81** to match the contract and
record the constant in the session file.
Driver must confirm: **test D3** (brake hard in a straight line: `long_g` must go clearly negative; then
steady *left*-hand corner under the contract's convention: `lat_g` must be positive). CONTRACT C6 is the
cheap version of the same test and needs no driver judgement: `lat_g·9.81 ≈ speed·yaw_rate` (speed in m/s,
yaw rate in rad/s) must correlate **positively**.

**C3.2.6 — `mOrientation` is three Euler angles; component order and units are NOT established.**
Source S2: `float mOrientation[VEC_MAX]; // [ UNITS = Euler Angles ]` — no order, no unit. S5
`ams2_telemetry.py` labels `[0]` "yaw", `[1]` "pitch", `[2]` "roll", which contradicts the more common
pitch/yaw/roll assumption seen elsewhere **and neither could be verified**. A test on S3 is
inconclusive: `[0.1173, 0.3282, 0.00031]` is consistent both with radians (yaw 6.7°, pitch 18.8° — an
impossible pitch) and with degrees (yaw 0.12°, pitch 0.33° — very plausible). Confidence: **low**.
Consequence: **do not** put `mOrientation` into any canonical column. Use it only as a cross-check for
`yaw_rate_dps` (differentiate the yaw component and compare with `mAngularVelocity[1]`), and only after
test D4 establishes which component that is.

### 3.3 Position and lap distance

**C3.3.1 — `mCurrentLapDistance` is metres from the start/finish line, per participant.**
Source S2: `float mCurrentLapDistance; // [ UNITS = Metres ]   [ RANGE = 0.0f->... ]    [ UNSET = 0.0f ]`;
S4: `driverInfo.LapDistance = pcVehicleInfo.mCurrentLapDistance;` and `TotalDistance = (mLapsCompleted *
mTrackLength) + LapDistance`; S5 records it as `"lap_dist" … # m`. Confidence: **high**.
Note the trap: `UNSET = 0.0f` — 0 is both "at the line" and "not set", so the canonical "empty, never zero"
rule cannot be applied by value alone; use the frame-validity gate of §3.5/§4 instead.

**C3.3.2 — `mTrackLength` is metres and is the layout length.**
Source S2: `float mTrackLength; // [ UNITS = Metres ]`; S4 uses it as `TrackInfo.LayoutLength`; S3 carries
`3325.76` for Azure Circuit (Monaco's real length is ≈3.34 km). Confidence: **high**.
Driver must confirm: on the Nordschleife, `mTrackLength ≈ 20 800 m` and the max observed lap distance in a
lap file must not exceed it by more than a few metres.

**C3.3.3 — `mCurrentLapDistance` resets to 0 at the lap crossing rather than wrapping.**
Source: S5 `tools/test_telemetry.py` models the crossing as `cruce = Snap(laps_completed=1, dist=0.0)` with
*"AMS2 resetea los sectores al cruzar"*, and the recorder detects crossings by `mLapsCompleted` increments.
Confidence: **medium** (a mock, not a measurement, but it is the mock of an author who has run this against
the game).
→ Lap-boundary detection should key on `mLapsCompleted` (monotone) **and** the distance jump, never on
distance alone (a pit stop also moves the distance backwards). Driver must confirm: log the last 5 and first
5 distance samples around a crossing; report whether the crossing sample is `≈0`, `≈mTrackLength`, or jumps.

### 3.4 Tyres

**C3.4.1 — `mTyreTemp[4]` is surface/bulk temperature in **Celsius**; 0.0 means *unset*, not 0 °C.**
Source S2: `float mTyreTemp[TYRE_MAX]; // [ UNITS = Celsius ]   [ UNSET = 0.0f ]`. Arithmetic check on S3:
`mTyreTemp[0] = 68.5149 °C` vs `mTyreTreadTemp[0] − 273.15 = 68.651 °C` — the two agree to 0.14 °C, which
confirms *both* statements at once (mTyreTemp in °C, mTyreTreadTemp in K). Confidence: **high**.
→ `tyre_temp_*_c = mTyreTemp[i]`, but **emit empty when the value is exactly 0.0** (unset) or when the
session's surface channel is dead (C3.4.6).

**C3.4.2 — `mTyreTreadTemp`, `mTyreLayerTemp`, `mTyreCarcassTemp`, `mTyreRimTemp`, `mTyreInternalAirTemp`
are in **Kelvin**; `mBrakeTempCelsius` in Celsius.**
Source S2: `// [ UNITS = Kelvin ]` on each of those five, `float mBrakeTempCelsius[…]; // [ UNITS = Celsius ]`.
Arithmetic on S3 confirms (see C3.4.1 and brake 295.9 °C). Confidence: **high**.
**This is the single most common unit bug available in this struct**: mixing them is a 273 °C error. Never
subtract a Kelvin channel from a Celsius one.

**C3.4.3 — Which tyre-temperature channel is which, in AMS2, per measurement.**
Source S5 `ams2_tyres.py` docstring, all measured on live sessions:
- *"mTyreTreadTemp difiere 0.08-0.25 C -> ES el bulk en Kelvin: redundante, NO se lee"* — i.e. tread ≈ bulk.
- *"mTyreLayerTemp difiere del bulk 2.8-5.2 C -> canal PROPIO real (la piel) -> t_surf"* — the rubber skin.
- *"mTyreCarcassTemp difiere 6.1-9.1 C -> canal PROPIO real"* — the carcass, and per the same file the
  **only** thermal channel that was alive in 100 % of 58 recorded sessions.
Confidence: **medium** (single source, but a detailed measurement description).
→ Recommendation: `tyre_temp_*_c` (canonical "surface") = `mTyreTemp` (bulk, as named by the header), and
store `mTyreCarcassTemp − 273.15` and `mTyreLayerTemp − 273.15` as extra columns; the carcass is the one to
analyse long-run tyre behaviour on.

**C3.4.4 — `mTyreTempLeft/Center/Right` exist only from v10 and are **Celsius**.**
Source S2 (`// AMS2 Additions (v10...)`): `float mTyreTempLeft[TYRE_MAX]; // [ UNITS = Celsius ]   [ UNSET = 0.0f ]`
and the same for `…Center`, `…Right`. Confidence: **high** for existence, unit and the v10 introduction.

**C3.4.5 — `Left`/`Right` are **left/right of the car**, not inner/outer of the wheel — so inner/outer must be
flipped per side; and `Center` is a duplicate of the bulk temperature, not a third measurement.**
Source S5 `ams2_tyres.py`: *"mTyreTempCenter es BYTE-IDENTICO a mTyreTemp (bulk) en las 4 esquinas, confirmado
en DOS sondas (delta 0.00)"*; *"mTyreTempLeft/Right SI se pueblan, pero estan en marco ABSOLUTO del auto
(izquierda/derecha de la PISTA), no relativo a la rueda … el borde interior salio mas caliente en las 4
esquinas de forma ESPEJADA (FL caliente a la derecha, FR caliente a la izquierda, idem atras)"*, with the code
`INNER_IS_RIGHT = (True, False, True, False)` (FL, FR, RL, RR) and *"Referencia del caveat: SimHub #632
(inner/outer cruzados / center = surface temp)"*.
Confidence: **medium** (one source, but a falsifiable, physically-motivated measurement, corroborated by the
independent SimHub report it cites — which was **not** fetched).
→ Canonical mapping:
`tyre_temp_<corner>_in_c = mTyreTempRight[i]` for i ∈ {FL, RL}; `= mTyreTempLeft[i]` for i ∈ {FR, RR};
`tyre_temp_<corner>_out_c` = the other one;
`tyre_temp_<corner>_mid_c` = **empty** (leave it empty and say why), because `mTyreTempCenter` is the bulk
value again. The naive mapping (Left→in, Right→out for every wheel) silently swaps the two shoulders on the
right-hand wheels — and it is the mapping that S5's *own* trace recorder writes into its CSV
(`("tyre_t_in", … mTyreTempLeft[i])`, `("tyre_t_out", … mTyreTempRight[i])`), i.e. this trap catches real
projects.
Driver must confirm with **test D6** (deliberately cool one shoulder? simpler: check that on the Nordschleife
the *inner* shoulder is the hotter one on both sides of the car in the same corner — the mirrored signature;
and compare `mTyreTempCenter` against `mTyreTemp` for byte equality).

**C3.4.6 — The whole surface-temperature model can be "dead" for a session (frozen near ambient) while the
carcass channel stays alive.**
Source S5 `ams2_tyres.py`: *"bulk/layer/left/right (el modelo de superficie) MUERTOS en ~10% de las sesiones:
se quedan pegados cerca del ambiente (rango <2.5 C por vuelta) … No es por auto: el MISMO auto en la misma
pista sale vivo en una sesion y muerto en la siguiente (bug del juego)"*; `bridge_shm.py` comments that
`mTyreTemp` is *"muerto en la mayoria de las sesiones de lluvia"*.
Confidence: **medium** (single source; but it is a measured, repeated observation and it matches the
"0.0 = unset" annotation in S2).
→ Design consequence: the lap file must not pretend a stuck channel is data. Emit a per-lap (or per-session)
`surf_alive` flag computed as "intra-lap range of `mTyreTemp` > 2.5 °C"; when false, write empty for
`tyre_temp_*_c`, `…_in`, `…_out`, `…_mid`.
Driver must confirm with **test D7**.

**C3.4.7 — `mTyreRPS` is documented as revolutions per second, but a real PC2 frame behaves like rad/s; the
sign is negative when the car rolls forward.**
Source S2: `float mTyreRPS[TYRE_MAX]; // [ UNITS = Revolutions per second ]`. Contradiction, from S3:
`mTyreRPS[0] = −105.846` at `mSpeed = 32.9303 m/s`; `v/|rps| = 0.3111 m`, which is a plausible **wheel
radius** and therefore the value behaves as **rad/s**; if it were rev/s the implied radius would be
`v/(2π|rps|) = 0.0495 m`, i.e. a 10 cm wheel. S4 negates the value and leaves a commented-out `2π`:
`simData…FrontLeft.Rps = data.mTyreRPS[…] * -1; // -6.283185300;` — consistent with a project that hit exactly
this ambiguity. Sign: negative while moving forward (S3 above; S5 `docs/ESTADO.md` states the sign *does*
match between AMS2 and its own convention, `local_vz` aside).
Confidence: **rad/s for PC2 v5: medium-high (arithmetic)**; **for AMS2: resolved on the rig, rad/s**; **sign: medium-high**.

**Resolved 2026-11-29 (the driver's 1134 Nordschleife drive, v0.1.19 build).** Over 19,615 samples of the best lap, `speed_kmh / 3.6 / wheel_rps_fl` has a **median of 0.316 m** — a plausible F1 tyre radius. Under the rev/s reading it would be 0.050 m, i.e. a 10 cm wheel. The unit is **rad/s**, and the recorded sign is positive while moving forward. CONTRACT Appendix A was corrected to rad/s (contract 1.7) and analysis must use wheel-to-wheel ratios, not an assumed radius.
→ Canonical `wheel_rps_*` must not be filled blind. Either (a) write the raw value into an extra column and
leave `wheel_rps_*` empty until the unit is known, or (b) determine the unit once at first run with **test
D8** and record the decision in the file header.
Driver must confirm with test D8.

**C3.4.8 — `mTyreWear` is 0…1 per the header, but its *direction* is not guaranteed (it may decrease with use)
and its *scale* may top out at 0.5.**
Source S2: `float mTyreWear[TYRE_MAX]; // [ RANGE = 0.0f->1.0f ]`. Source S5 `ams2_strategy.py`:
*"La direccion de mTyreWear se autodetecta por el signo del delta"* and its code keeps `_wear_invert` and
seeds it from the first two lap deltas. Source S4 multiplies by two: `Math.Min(1, data.mTyreWear[…] * 2)`
(i.e. SecondMonitor treats 0.5 as fully worn).
Confidence: **header range: high**; **direction may invert: medium**; **0.5 = worn out: low** (S4 gives no
justification that could be found).
→ Canonical `tyre_wear_*` = the raw `mTyreWear[i]` **plus** a session-level `wear_sign` field; do not clamp,
do not rescale by 2 unless test D9 shows a session reaching ≈0.5 at "worn".
Driver must confirm with **test D9**.

**C3.4.9 — `mAirPressure` is documented as PSI but measures bar × 100.**
Source S2: `float mAirPressure[TYRE_MAX]; // [ UNITS = PSI ]…`. Contradicted by S5 `ams2_tyres.py`:
*"mAirPressure viene en Bar x100 -> /100 = bar. (165.2 crudo = 1.65 bar = 24.0 psi)"*; and by S4, which maps
it straight to `Pressure.FromKiloPascals(data.mAirPressure[…])` (a third interpretation). Confidence: **low**
for any of the three; **the three readings disagree**. Not a canonical column — listed here because it is the
clearest evidence that the SMS header annotations are *documentation of intent* and must be verified per
channel before being trusted (which is also the main caveat on C3.4.7 and C3.1.6).

### 3.5 Fuel, timing, validity, sequence number

**C3.5.1 — `mFuelLevel` is a **fraction** of capacity; `mFuelCapacity` is **litres**; litres = product.**
Source S2: `float mFuelLevel; // [ RANGE = 0.0f->1.0f ]` and `float mFuelCapacity; // [ UNITS = Liters ]` —
note the header's own `[ RANGE = 0.0f->1.0f ]` on `mFuelCapacity` is a copy/paste error, contradicted by S3
(`mFuelCapacity = 60`, `mFuelLevel = 0.391907`, a 60 L Mégane tank ⇒ 23.5 L). S4:
`Volume.FromLiters(data.mFuelLevel * data.mFuelCapacity)`; S5 `ams2_shm.py` probe prints
`fuel={d.mFuelLevel * d.mFuelCapacity:5.1f} L` and `bridge_shm.py` gates frames on
`0.0 <= d.mFuelLevel <= 1.05`. Confidence: **high**.
→ `fuel_l = mFuelLevel × mFuelCapacity`; empty when `mFuelCapacity <= 0`.

**C3.5.2 — `mSessionDuration` is minutes and `mEventTimeRemaining` is milliseconds (header), but a working
reader treats the pair inconsistently.**
Source S2: `float mSessionDuration; // [ UNITS = minutes ]`, `float mEventTimeRemaining; // [ UNITS =
milli-seconds ]`. S4 wraps both in `TimeSpan.FromSeconds(...)`, which cannot be right for both. Confidence:
**header: high**; **actual behaviour: unverified**. Neither is a canonical column; listed so nobody builds a
session clock out of them. The robust choice (what S4 actually does for the session clock) is the
**recorder's own stopwatch**: `SessionTime => _stopwatch?.Elapsed`.

**C3.5.3 — `mLapInvalidated` is a **latched, late** flag, not an event at the moment of the infraction.**
Source S2: `bool mLapInvalidated; // [ UNITS = boolean ] [ RANGE = false->true ] [ UNSET = false ]`. S5
`tools/test_telemetry.py`: *"mLapInvalidated NO es un pulso: AMS2 lo levanta al pisar el limite y lo deja alto
hasta meta"*, and `ams2_telemetry.py` reasons from the corpus that *"el flag NO esta alto durante S1/S2. AMS2
lo levanta TARDE, ya cerca de meta, cuando confirma la infraccion"* (in 134 dirty laps, per-frame attribution
blamed S3 every time). Per-participant `mLapsInvalidated[64]` also exists in S2 (0/1), used by S4
(`CurrentLapValid = mLapsInvalidated[i] == 0`).
Confidence: **medium-high** (the header gives the type; the timing is S5's corpus finding).
→ `lap_valid` must be an **OR over all rows of the lap** (CONTRACT §6: "valid is 0 if `lap_valid` is 0 at
any sample"), evaluated after the lap closes — never from the first frames, and never from a single sample
taken at the crossing, because at the crossing the flag may only just be about to rise. It must additionally
be forced to 0 for in-laps, out-laps and pit-stop laps. Storing `mLapInvalidated` on every row is fine (it is
then a lagging indicator), but the *lap-level* verdict is the OR.
Driver must confirm with **test D10** (deliberately run wide early in a lap, then complete it; check whether
the flag is already high at that moment or only near the end).

**C3.5.4 — `mSequenceNumber` is a write-in-progress flag, and the correct read protocol is to retry until it
is even (and unchanged across the copy).**
Source S2: `volatile unsigned int mSequenceNumber; // 0 at the start, incremented at start and end of writing,
so odd when Shared Memory is being filled, even when the memory is not being touched`. S4:
`do { ams2data = _sharedMemory.GetMappedDataUnSynchronized(); } while (ams2data.mSequenceNumber % 2 != 0);`
S5 implements the stricter double-read (seq before, copy, seq after, equal ⇒ accept). Confidence: **high**.
S7 records that this is Slightly Mad's own recommendation: *"For implementing integrity checks like Slightly
Mad recommends it in their SMS_MemMapSample.txt example, you have to copy Shared Memory data to a local copy
first to reduce the possibility of reading data while pcars writes the data at the same moment"*.
→ Use `mSequenceNumber` for three jobs: torn-read rejection, de-duplication (C2.3), and **liveness**: S5
notes that the section *"NO desaparece cuando el juego se cierra … snapshot() sigue devolviendo el ULTIMO
frame, congelado y sin error"*, so a stale-but-readable section must be detected by "`mSequenceNumber` has not
changed for N ms" plus a process check; and it also notes the section can be *corrupt* in place
(*"mVersion=0, nombre de carro vacio, arrays stale"*), which is why frames also need a plausibility gate.
Driver must confirm: nothing to confirm — but the recorder must log a "stale" event when the sequence number
freezes, and close the lap rather than appending duplicated rows.

**C3.5.5 — `mViewedParticipantIndex` may follow the *camera*, not your car.**
Source S5 `ams2_shm.py`: *"En MULTIPLAYER mViewedParticipantIndex sigue a la CAMARA (transmisión / otros
pilotos), NO a tu auto -> corrompe vueltas/distancia/estrategia"*, with the workaround "match by `mName`".
Source S4 does the reverse cross-check (index + car name + speed match). Confidence: **medium** (single
source, but a concrete, well-motivated bug report).
→ The recorder must resolve "the player's participant index" once per session (name match, confirmed by an index/name/
speed triple in the first frames) and **detect when it changes**; otherwise `lap_dist_m`, `x/y/z`, `lap_valid`
and the per-participant timing arrays silently describe another car.

---

## 4. Complete canonical-column mapping (every column, no gaps)

The `transform` column below is written against **CONTRACT.md** (repo root): Appendix A's column list and
units, R3 (`steering` positive = right), R4 (physical signs: `yaw_rate_dps` positive counter-clockwise seen
from above; `lat_g` positive when the centripetal acceleration points to the driver's left; `long_g` positive
under acceleration) and §2's `÷ 9.81` for the g columns. Two of the rows are therefore **negations of the raw
field**: the evidence (C3.1.6) says the raw steering is positive in a left turn and the raw lateral
acceleration is positive to the driver's right, and the contract fixes the opposite. If CONTRACT's own checks
C2/C6 (first-recording checks) contradict the negation, the *negation* is what changes — the evidence in §3
does not.

Legend for "empty when": the header's `[ UNSET = … ]` value, a failed frame gate (C3.5.4), or a dead channel
(C3.4.6). `p` = `mParticipantInfo[playerIndex]`.

| # | canonical column | source field(s) — AMS2 `$pcars2$` | transform | confidence | notes / driver confirmation |
|---|---|---|---|---|---|
| 1 | `t_s` | none (no session clock in the struct) | recorder monotonic stopwatch (`Stopwatch`-style, not wall clock) as the session clock; CONTRACT R1: session-relative in `raw.csv.gz`, re-zeroed at each lap start in `laps/lap_NNN.csv`. `mCurrentTime` is the *lap* clock and may ride along in an extra column | high (struct has no session clock: S2 whole file; S4 uses its own `Stopwatch`; S5 uses `mCurrentTime` only as lap time) | A2 requires `t_s` monotonic, with pauses visible as jumps |
| 2 | `lap_dist_m` | `p.mCurrentLapDistance` | as-is (m) | high (C3.3.1) | 0 is both "at line" and "unset" → gate on frame validity; confirm reset behaviour (C3.3.3) |
| 3 | `x_m` | `p.mWorldPosition[0]` | as-is (m) | high (C3.2.2) | horizontal; CONTRACT §2: "track map uses x and z, y is height" |
| 4 | `y_m` | `p.mWorldPosition[1]` | as-is (m) = **height** | high (C3.2.1) | AMS2's index 1 is the one that points up, which is exactly what CONTRACT §2 calls `y_m` — no swap |
| 5 | `z_m` | `p.mWorldPosition[2]` | as-is (m) | high (C3.2.1) | horizontal, the second planar axis; D1 / CONTRACT C3 confirms the spread |
| 6 | `speed_kmh` | `mSpeed` | × 3.6 | high (C3.1.1) | is the 3-D magnitude (C3.1.2) |
| 7 | `throttle` | `mUnfilteredThrottle` (recommended) or `mThrottle` | as-is (0…1) | high (C3.1.4/5) | document which one |
| 8 | `brake` | `mUnfilteredBrake` / `mBrake` | as-is (0…1) | high | as above |
| 9 | `clutch` | `mUnfilteredClutch` / `mClutch` | as-is (0…1) | high | as above |
| 10 | `steering` | `mUnfilteredSteering` / `mSteering` | **negate**: `steering = −raw`. Raw is positive in a *left* turn (C3.1.6, low-medium); CONTRACT R3 fixes positive = **right** | high for range; sign low-medium (C3.1.6) | CONTRACT C2 / test D5 settle it; if C2 shows raw already positive-right, drop the negation |
| 11 | `gear` | `mGear` | as-is; **empty for −2** | high (C3.1.7) | — |
| 12 | `rpm` | `mRpm` | as-is | high (C3.1.3) | — |
| 13 | `max_rpm` | `mMaxRPM` | as-is | high | — |
| 14 | `lat_g` | `mLocalAcceleration[0]` | **negate and divide**: `lat_g = −mLocalAcceleration[0] / 9.81`. Raw > 0 is acceleration to the driver's **right** (C3.1.6); CONTRACT R4 wants positive when the centripetal acceleration points to the driver's **left** | medium-high for the axis (C3.2.5); sign follows C3.1.6 | D3 / CONTRACT C6; R4 identity `lat_g·9.81 ≈ speed·yaw_rate` then needs no extra sign fix (positive·positive in a left-hander) |
| 15 | `long_g` | `mLocalAcceleration[2]` | `long_g = −mLocalAcceleration[2] / 9.81` (index 2 is negative-forward, so the minus makes it positive under acceleration, as CONTRACT R4 requires) | medium-high (C3.2.3/5) | D3 / CONTRACT C6 (`long_g` vs dV/dt) |
| 16 | `yaw_rate_dps` | `mAngularVelocity[1]` | `= mAngularVelocity[1] × 180/π` (× 57.2958), sign as-is **to be verified**. Target per CONTRACT R4: positive = counter-clockwise seen from above = a **left-hand** corner | medium-high for the axis, sign unverified | D4: if a left-hander reads negative, the adapter negates — write the outcome into the session file, do not leave it implicit |
| 17 | `wheel_rps_fl` … `rr` (4) | `mTyreRPS[0..3]` | **two unknowns, one test**: sign → `−raw` (raw is negative rolling forward); unit → `−raw/(2π)` if D8 says rad/s, `−raw` if rev/s. CONTRACT §2 fixes the column unit as **rev/s** | medium (C3.4.7) | D8 decides both; until it has run, store the raw value in an extra column and leave these four empty |
| 21 | `tyre_temp_fl/fr/rl/rr_c` (4) | `mTyreTemp[i]` | as-is (°C); **empty on 0.0 / dead channel** | high for unit; medium for liveness (C3.4.1/6) | D7 |
| 25 | `tyre_temp_{fl,fr,rl,rr}_{in,mid,out}_c` (12) | `mTyreTempLeft/Center/Right[i]` (v10+) | °C as-is, **inner/outer flipped per side**: in = `Right` for FL/RL, `Left` for FR/RR; **`mid` empty** (`Center` ≡ bulk) | medium (C3.4.5) | D6; do not use the naive Left→in mapping |
| 37 | `tyre_wear_fl` … `rr` (4) | `mTyreWear[i]` | raw 0…1 + session `wear_sign`; no ×2, no clamp | header high, direction medium, scale low (C3.4.8) | D9 |
| 41 | `fuel_l` | `mFuelLevel × mFuelCapacity` | product (L) | high (C3.5.1) | empty when `mFuelCapacity <= 0` |
| 42 | `lap_valid` | `mLapInvalidated` (also `mLapsInvalidated[playerIndex]`) | canonical = 0 if the flag is true on **any** row of the lap (CONTRACT §6), because it latches late (C3.5.3); forced 0 for in/out/pit laps regardless | medium-high (C3.5.3) | D10; CONTRACT R5 applies only if the channel turns out to be dead all session |

**Columns with no AMS2 source: none.** All 42 canonical columns have a named field above, with an explicit confidence and an explicit open question where the source is silent. The columns that
should *not* ship without a driver recording are `steering` (sign), `wheel_rps_*` (sign and unit) and
`tyre_temp_*_{in,out}_c` (side convention); `lat_g`, `long_g` and `yaw_rate_dps` have unresolved signs too,
but those are pinned by CONTRACT R4 and caught automatically by C6 rather than needing a human judgement.

---

## 5. Arithmetic cross-checks that were run (so they can be re-run)

On S3 (PC2 v5, one frame, 18 cars) and with `python3`:

1. `mSpeed = 32.9303` vs `‖mWorldVelocity‖ = 32.9303` (exact) vs `√(vx²+vz²) = 32.7366` → C3.1.2.
2. `mTyreTemp[0] = 68.5149` vs `mTyreTreadTemp[0] − 273.15 = 68.6510` → C3.4.1/C3.4.2 (Δ = 0.14 °C).
3. `v/|mTyreRPS[0]| = 0.3111 m` vs `v/(2π|mTyreRPS[0]|) = 0.0495 m` → C3.4.7 (rad/s, not rev/s).
4. `mFuelLevel × mFuelCapacity = 0.391907 × 60 = 23.514 L` → C3.5.1.
5. Two participants at identical `mCurrentLapDistance = 541.869`: `ΔY = 0.10 m`, `Δ(X,Z) = 3.11 m` → C3.2.1.
6. Elevation vs lap distance along that lap: `Y` 7.82 → 41.46 m over 275 → 616 m of lap distance (≈10 %
   grade); X changes 121 m and Z 316 m over the same stretch → C3.2.1.

Predictions to check against the real AMS2 recording (all computable from the lap file itself):

- Expected `mTyreRPS` magnitude **if** the channel is rad/s: at 250 km/h with r = 0.33 m → ≈ 210; **if** rev/s
  → ≈ 33. The two readings differ by 2π, so a single straight confirms it (test D8).
- `yaw_rate_dps` for a 90° corner taken at 60 km/h on a 50 m radius ≈ `v/r = 0.33 rad/s = 19 °/s`; the same
  corner at 120 km/h on 100 m ≈ 19 °/s again. Magnitudes in the 5–40 °/s band are sane; hundreds mean the
  channel is not what we think.
- Row-count sanity for the stated target: 20.8 km at 60 Hz over a 6:30 lap ≈ 23 400 rows (the specification's 25 000
  rows ≈ 0.83 m/row ≈ 180 km/h average) — so a Nordschleife lap file of ~25 000 rows is consistent with
  60 Hz; an 8-minute lap would be ~29 000.

---

## 6. Diagnostics the driver must run (each settles a claim above)

Each test should be one clean there-and-back session in AMS2 with the recorder logging **raw fields** plus the
canonical columns side by side, so the test's outcome is recorded, not remembered.

- **D1 (axes).** One flying lap. Integrate `√(Δx²+Δz²)` over `mWorldPosition` and compare in three ways:
  (x,z), (x,y), (y,z). The pair that matches `mTrackLength` (±3 %) is the ground plane. Expected (x,z) —
  C3.2.1. Also confirm `max(lap_dist) ≤ mTrackLength + 5 m`.
- **D2 (player anchoring).** In a session with at least 3 cars (or replay/spectate), note your car's position
  and check that `mParticipantInfo[mViewedParticipantIndex]` is yours (name + lap distance). Then let the
  camera follow another car; the recorder must not lose the lap (C3.5.5).
- **D3 (g-forces).** Straight-line full braking from 200 km/h to 60, then a steady **left**-hand corner.
  `long_g` must be clearly negative under braking (≈ −1 g) and `lat_g` **positive** in the left-hander under
  CONTRACT R4 (C3.2.5). Then the contract's own C6 form: correlate `lat_g·9.81` with `speed·yaw_rate`
  (m/s × rad/s) — the correlation must be positive, and the slope near 1. If either comes out inverted, the
  negation in the mapping row is what changes; if the *magnitudes* disagree, the body-axis order in C3.2.5 is
  wrong for this build and must be corrected before anything else is trusted.
- **D4 (yaw rate).** Constant-radius circle at constant speed, both directions. `mAngularVelocity[1]` must be
  constant, ≈ `v/r`, and change sign with the direction. Target sign: positive in the **left**-hand circle
  (counter-clockwise from above, CONTRACT R4); if it is the other way, the adapter negates and records that in
  the session file. Cross-check by differentiating `mOrientation` (which component is the yaw is part of the
  test) — C3.2.6, C3.2.4.
- **D5 (steering sign).** Same two circles. Record the steady `mSteering`/`mUnfilteredSteering` in each. This
  is the *only* way to settle C3.1.6.
- **D6 (tyre zones).** On a track with a long loaded corner, check that the *inner* shoulder reading is the
  hotter of Left/Right on **both** wheels of the same side-pair, i.e. mirrored between FL and FR. If the
  hotter one is the same channel name (`Left` for both), the absolute-frame interpretation in C3.4.5 is wrong
  for this build. Also print `mTyreTempCenter − mTyreTemp` for all four wheels; expect exactly 0.
- **D7 (dead surface channel).** At the start of each session, compare the intra-lap range of `mTyreTemp` and
  of `mTyreCarcassTemp` (in °C). Range < 2.5 °C on the former with the latter swinging 5–30 °C ⇒ surface model
  dead; `tyre_temp_*` must then be empty for that session (C3.4.6).
- **D8 (wheel speed unit).** One straight at constant speed. Compute `mSpeed/|mTyreRPS[i]|` for all four
  wheels: ≈ r (0.28–0.36 m) ⇒ rad/s; ≈ 2πr (1.8–2.3 m) ⇒ rev/s. Then fix `wheel_rps_*` and its sign
  (C3.4.7).
- **D9 (tyre wear direction and scale).** A 10-lap stint on one set. Tabulate `mTyreWear` per lap. If it
  *decreases*, the session needs `wear_sign = −1`; if the maximum after 10 laps is ≈0.5, the ×2 scaling in
  S4 is plausible (C3.4.8).
- **D10 (lap validity timing).** Run wide early in a lap, then finish it cleanly. Log `mLapInvalidated` on
  every row and check when it goes true (C3.5.3); confirm the lap-level verdict is the OR over all rows (CONTRACT §6) and
  that an in-lap/out-lap is marked invalid regardless of the flag.

---

## 7. What could NOT be verified (explicit)

1. **AMS2 was not run and `$pcars2$` was not read.** Nothing here was confirmed against a live AMS2 session.
   Every "measured" statement is quoted from S5 (third party) or computed here from S3 (PC2 v5).
2. **The live struct version AMS2 publishes** — 13 (S4) vs 14 (S2/S5). Resolved procedurally in §2 by the
   rule (accept {13,14}, log it, gate channels on the mapped length), **not** by evidence: which
   one AMS2 actually reports tonight is still unconfirmed.
3. **Steering sign** (C3.1.6): no source states it; the "positive = left" here is a two-step inference. Test D5.
4. **`mTyreRPS` unit** (C3.4.7): header says rev/s, a real PC2 frame says rad/s; **no AMS2 evidence either
   way**. Test D8.
5. **`mTyreTempLeft/Right` orientation and the `Center` duplication** (C3.4.5): one source only, corroborated
   only by an unfetched SimHub issue reference. Test D6.
6. **`mTyreWear` scale** (0.5 vs 1.0 at end of life) and direction (C3.4.8): weak and contested.
7. **`mOrientation` component order and units** (C3.2.6): unverified; two plausible readings fit the only
   sample available.
8. **Yaw-rate sign** and the exact handedness of the world frame (right- vs left-handed): *which
   axis is up* was verified (C3.2.1) but not the handedness — S4 negates X when it builds its own `Point3D`
   (`Distance.FromMeters(-pcVehicleInfo.mWorldPosition[0])`), which is evidence of a handedness mismatch but
   not a determination. This matters for any track map drawn from world positions: it may come out mirrored,
   and mirroring must be **detected** (e.g. by comparing the drawn track's turn directions against the
   direction of `steering` in the same corners), not assumed.
9. **`mAirPressure` units** (C3.4.9): three different readings across three readers. Not a canonical column.
10. **Whether the filtered `m*` pedal/steering values differ from `mUnfiltered*` under assists** (C3.1.5).
11. **The exact semantics of `mCurrentLapDistance` at the crossing** (0 vs length vs a jump) — S5's evidence is
    a mock (C3.3.3).
12. **Anything about SimHub or UDP.** Out of scope for this document (`simhub-as-source.md` and
    `udp-fallback.md` cover it). In particular it was not verified whether SimHub's AMS2 plugin exposes the same values with the same conventions.

---

## 8. Consequences for the recorder (short, load-bearing)

1. **Sample by `mSequenceNumber`, not by timer.** Accept a frame only when the sequence number is even before
   and after the copy and differs from the last accepted one; that handles tearing, duplicates and the
   "updated once per graphics frame" behaviour in one mechanism (C3.5.4, C2.3).
2. **Gate every frame for plausibility** (version recognised, car name non-empty, `0 ≤ mFuelLevel ≤ 1.05`,
   `0 ≤ mCurrentLapDistance ≤ mTrackLength + 5`) and keep the last good frame — S5 documents corrupt-in-place
   sections and stale frozen sections as observed failure modes (C3.5.4).
3. **Write the conversion contract into the file header, not just the code**: axes (y-up, m), units of
   `wheel_rps`, sign of `steering`, `lat_g`, `yaw_rate_dps`, gravity constant used (9.81), which pedal set,
   and the `surf_alive`/`wear_sign` flags for the session. These are exactly the things that differ between
   this game and the next source (SimHub), so they cannot live in a hard-coded branch.
4. **Never write 0.0 for an unset field.** The struct is full of `[ UNSET = 0.0f ]` annotations (tyre temps,
   lap distance, best lap) and one channel (`mTyreTempCenter`) that is a duplicate rather than a measurement;
   the canonical rule "missing is empty, never zero" is not optional here — a 0 °C tyre would otherwise look
   like a plausible datapoint and quietly poison every analysis downstream.
