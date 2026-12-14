# AMS2 / Project CARS 2 UDP telemetry — fallback and cross-check for Sim Coach v0.1

Research environment: a Linux test machine, no Windows, no AMS2, no SimHub. Everything below comes from
documents fetched over HTTP on 2026-11-28 plus arithmetic on those documents. Nothing was
measured on a running game. Every claim is tagged **[C1]…[C41]**; the source list at the end
gives the URL and the quoted text for each.

Two conventions used throughout:

* **"SMS UDP header"** = `SMS_UDP_Definitions.hpp`, the Project CARS 2 UDP packet definition file
  published by Slightly Mad Studios. The original host (`projectcarsgame.com`) is gone (see [C39]);
  two independent GitHub mirrors were used and verified to be **byte-identical** (md5
  `f1ffb55c215b2cdfde3c2b16fa9d7f49`, 16 497 bytes each, `diff` clean after CRLF normalisation). [C1]
* **"SMS shm header"** = the Project CARS 2 *shared memory* header, which is where the units and
  ranges are actually written down. The UDP header says so itself: *"The data definition mostly
  follows the data set for the Shared memory, so it is strongly suggested to have a look to the
  latest shared memory header if you have problem decoding any data."* [C1] The copy used is
  annotated `[ UNITS = … ] [ RANGE = … ]` and carries `Copyright (c) MWL`. [C2]

---

## 0. Bottom line

1. UDP is **not a substitute** for the `$pcars2$` shared-memory section for this product. It can
   supply most of the canonical columns, but not at the file's contract: there is **no timestamp
   field anywhere** in the protocol [C4], lap distance arrives in a **different packet** from the
   physics data so it cannot be frame-aligned [C11], several columns arrive **8-bit quantised with an
   undocumented scale** [C19b]–[C21], the port is **single-consumer** and normally already held by
   SimHub [C34], and the game **stops sending** on ALT-TAB [C38].
2. UDP *is* the right tool for two jobs: (a) a **cross-check** recorded simultaneously with shm, to
   prove the sign/scale/axis assumptions the canonical file depends on; (b) a **degraded fallback**
   that writes a reduced column set, with gaps left empty, plus a per-lap coverage statistic.
3. The one claimed advantage of UDP over shm, from a third-party tool vendor, is *"bit more extra
   data that is missing from the Shared Memory"* [C37] — but nobody says **which** fields, so treat
   that as a lead to measure, not a fact (§7 Q9).
4. Two AMS2-specific wire differences must be handled or every such packet is dropped: AMS2 sends the
   timings packet as **1063 bytes**, not the 1059 the SMS header declares [C8], and the time-stats
   packet as **1040 bytes**, not the 1024 the SMS header declares [C10]. A parser that validates
   length against the SMS constants silently discards both.

---

## 1. Wire format

**[C3] Claim.** The protocol is UDP, default port 5606, maximum datagram 1500 bytes.
Source: SMS UDP header — `#define SMS_UDP_PORT 5606`, `#define SMS_UDP_MAX_PACKETSIZE 1500`.
Confidence: **high**. Driver must confirm: nothing (a capture shows the port).

**[C4] Claim.** Every packet starts with a 12-byte header: `uint32 mPacketNumber`,
`uint32 mCategoryPacketNumber`, `uint8 mPartialPacketIndex`, `uint8 mPartialPacketNumber`,
`uint8 mPacketType`, `uint8 mPacketVersion` — and the header exists explicitly *"to help with UDP
unreliability"*. There is **no timestamp field** in the header or in any payload struct.
Source: SMS UDP header, `struct PacketBase`, comments `//0 counter reflecting all the packets that
have been sent during the game run`, `//11 what is the version of protocol for this handler, to be
bumped with data structure change`, and the block comment *"Each packet holds a base header with
identification info to help with UDP unreliability."*
Confidence: **high** that there is no time field (the full struct list was read); **high** that
`t_s` must therefore be capture-side wall-clock. Driver must confirm: whether `mPacketNumber` is
monotonic per session and whether it skips — it is the only loss detector available.

**[C5] Claim.** Packet types are an enum `eCarPhysics = 0, eRaceDefinition = 1, eParticipants = 2,
eTimings = 3, eGameState = 4, eWeatherState = 5 ("not sent at the moment"), eVehicleNames = 6
("not sent at the moment"), eTimeStats = 7, eParticipantVehicleNames = 8`.
Source: SMS UDP header, `enum EUDPStreamerPacketHandlerType`.
Confidence: **high**. Driver must confirm: nothing, but log `mPacketType` counts per second.

**[C6] Claim.** Declared sizes/versions per category, as written in the header:

| type | struct | declared `sPacketSize` | handler version | header states frequency |
|---|---|---|---|---|
| 0 eCarPhysics | `sTelemetryData` | 556 | `UDP_STREAMER_CAR_PHYSICS_HANDLER_VERSION 2` | *"Each tick of the UDP streamer how it is set in the options"* |
| 1 eRaceDefinition | `sRaceData` | 308 | 1 | *"Logaritmic decrease"* |
| 2 eParticipants | `sParticipantsData` | 1136 | 2 | *"Logarithmic decrease"* |
| 3 eTimings | `sTimingsData` | 1059 | 1 | *"Each tick of the UDP streamer how it is set in the options"* |
| 4 eGameState | `sGameStateData` | 24 | 2 | *"Each 5s while being in Main Menu, Each 10s while being in race + on each change"* |
| 7 eTimeStats | `sTimeStatsData` | 1024 (constant) but comment says 1040 | 2 | *"When entering the race and each time any of the values change"* |
| 8 eParticipantVehicleNames | `sParticipantVehicleNamesData` / `sVehicleClassNamesData` | 1164 / 1452 | 2 | *"Logarithmic decrease"* |

Source: SMS UDP header, per-struct `// Frequency:` blocks and `static const unsigned int sPacketSize = …`.
Confidence: **high** for the quoted numbers; **low** for taking the two constants (1024, 1059) at
face value — see [C10] and [C8].
Driver must confirm: the actual arrival rate of type 0 (§5) and whether every category appears.

**[C7] Claim (derived, not quoted).** The `sTelemetryData` declaration order sums to **555 bytes**
under `#pragma pack(1)`, while the header declares `sPacketSize = 556`, and the header's own `//`
offset comments are internally inconsistent: it comments `sJoyPad0` at `376` and `sDPad` at `377`,
which cannot both be true; and 378 + 160 (tyre compound) + 4 + 12 + 1 lands on 555, not 556.
Derivation: the declared field types were re-added in order (by script) — `sAeroDamage`=371,
`sEngineDamage`=372, `sJoyPad0`=373..377, `sDPad`=377, `sTyreCompound`=378..538,
`sTurboBoostPressure`=538..542, `sFullPosition`=542..554, `sBrakeBias`=554..555.
Confidence: **high** for the arithmetic, **medium** that the sender really emits 556 (the constant
says so; the extra byte is not addressed by any field). Driver must confirm: `len(datagram)==556` for
type 0, and that `sFullPosition` is non-zero and smooth — it would be garbage if the trailing byte
were actually inserted earlier in the struct.

**Offsets derived the same way** (table in §2) are marked "derived". They are not invented and not
copied from a third-party guess: they follow from the declared types in declaration order under
`#pragma pack(1)`, which the header itself sets (`#pragma pack(push)` / `#pragma pack(1)`).

**[C8] Claim.** AMS2 was verified by a third party to send these structures, with one size
difference: `sTimingsData` arrives as **1063 bytes**.
Source: RangeyRover, `SMS_UDP_Definitions_AMS2_RR.hpp` — *"Modified Base definitions of UDP packet
structure for AMS2 by Rangeyrover with observations from AMS2 in replay mode."*, and
`static const unsigned int sPacketSize = 1063;  // Altered by RR, this behaviour observed in AMS2`.
Confidence: **medium-high** (single implementer, replay mode, CC0 licence, but it is the only
explicit AMS2 observation that could be fetched). Driver must confirm: length of type-3 datagrams, live.
**Design consequence:** dispatch on `(mPacketType, len)`, never on `len` alone and never on equality
with the SMS constant.

**[C9] Claim (derived).** RangeyRover's per-field read offsets for AMS2 are numerically identical to
the pCars2 layout in **absolute** terms, so the AMS2 difference is most likely 4 trailing bytes, not
a re-layout: they index participants at `31 + 32*i` and lap distance at `+14`, which equals
`33 + 32*i + 12`; race position `31+16 = 33+14`; sector `31+17 = 33+15`. Their total
`31 + 32*32 + 2 + 6 = 1063` differs from the pCars2 `33 + 32*32 + 2 = 1059` by exactly the 4 bytes
the SMS struct does not claim.
Source: same file as [C8] plus the SMS layout, and `AMS2AutoDirector.py` in the same repository
(`race_position_offset = 31 + i * 32 + 16`, `lap_distance_offset = 31 + i * 32 + 14`).
Confidence: **medium**. Driver must confirm: that participant #k's lap distance changes smoothly
across the whole packet for several k, which pins the stride to 32 and the base to 33.

**[C10] Claim.** `sTimeStatsData` is declared `sPacketSize = 1024` but its own trailing comment says
`// 1040`, and 12 + 4 + 32×32 = 1040. AMS2's client confirms 1040 on the wire.
Source: SMS UDP header (`static const unsigned int sPacketSize = 1024;` … `// 1040`) and
`AMS2AutoDirector.py`: `PACKET_SIZE_LEADERBOARD = 1040`, used as a dispatch key.
Confidence: **high** that the 1024 constant is an error in the header; **medium-high** that AMS2
emits 1040.

**[C11] Claim.** Physics and timing data arrive in **separate datagrams with independent counters**,
so a "frame" must be assembled from at least two packets that were not sampled at the same instant.
Source: SMS UDP header — `sTelemetryData` carries only the viewed participant's own channels;
`sCurrentLapDistance` lives inside `sTimingsData`, which has its own `mCategoryPacketNumber`; the base
header note says counters are per category
(`//4 counter of the packet groups belonging to the given category`).
Confidence: **high**. Consequence for the canonical file: `lap_dist_m` cannot be attributed to the
same `t_s` as `speed_kmh`; see §6 and §9.

---

## 2. `sTelemetryData` (type 0, 556 bytes) — field map to canonical columns

All offsets **derived** by arithmetic from the declaration order ([C7]); the header's own `//`
comments agree with these except at `sJoyPad0`/`sDPad`. Types are the header's.

| off | field | type | canonical column | transform | scale source |
|---|---|---|---|---|---|
| 0 | `sBase` | 12 B | — | drop | [C4] |
| 12 | `sViewedParticipantIndex` | i8 | **guard** | must equal the player's slot, else the frame belongs to another car | [C16] |
| 13 | `sUnfilteredThrottle` | u8 | (spare) | raw input before assists | [C1] |
| 14 | `sUnfilteredBrake` | u8 | (spare) | " | " |
| 15 | `sUnfilteredSteering` | i8 | (spare) | " | " |
| 16 | `sUnfilteredClutch` | u8 | (spare) | " | " |
| 17 | `sCarFlags` | u8 | — | bit field, undocumented in this header | — |
| 18 | `sOilTempCelsius` | i16 | — | out of scope | — |
| 20 | `sOilPressureKPa` | u16 | — | out of scope | — |
| 22 | `sWaterTempCelsius` | i16 | — | out of scope | — |
| 24 | `sWaterPressureKpa` | u16 | — | out of scope | — |
| 26 | `sFuelPressureKpa` | u16 | — | out of scope | — |
| 28 | `sFuelCapacity` | u8 | (see `fuel_l`) | 8-bit capacity, unit unspecified | — |
| 29 | `sBrake` | u8 | **brake** | `v/255` → 0..1 (see [C21]) | [C2] range 0..1 |
| 30 | `sThrottle` | u8 | **throttle** | `v/255` | [C2] |
| 31 | `sClutch` | u8 | **clutch** | `v/255` | [C2] |
| 32 | `sFuelLevel` | f32 | **fuel_l** | identity, but unit ambiguous — [C24] | [C2] |
| 36 | `sSpeed` | f32 | **speed_kmh** | `×3.6` (source unit m/s) | [C2] `mSpeed … Metres per-second` |
| 40 | `sRpm` | u16 | **rpm** | identity | — |
| 42 | `sMaxRpm` | u16 | **max_rpm** | identity | — |
| 44 | `sSteering` | i8 | **steering** | `v/127`? `v/100`? unresolved — [C20] | — |
| 45 | `sGearNumGears` | u8 | **gear** | packed; low nibble = gear per the pCars1 client [C25]; reverse code unknown | — |
| 46 | `sBoostAmount` | u8 | — | out of scope | — |
| 47 | `sCrashState` | u8 | — | out of scope | — |
| 48 | `sOdometerKM` | f32 | (cross-check) | integrate `speed_kmh` against it | — |
| 52 | `sOrientation[3]` | f32×3 | — | Euler angles; *"We currently don't know relative to what"* [C15] | — |
| 64 | `sLocalVelocity[3]` | f32×3 | (cross-check) | m/s in car frame; verifies `speed_kmh` | [C2] |
| 76 | `sWorldVelocity[3]` | f32×3 | (cross-check) | m/s world frame | [C2] |
| 88 | `sAngularVelocity[3]` | f32×3 | **yaw_rate_dps** | pick the vertical axis, `×180/π`; sign unresolved — [C23] | [C2] rad/s, [C15] vertical axis |
| 100 | `sLocalAcceleration[3]` | f32×3 | **lat_g / long_g** | `÷9.80665`; axis assignment and sign unresolved — [C22] | [C2] (unit string truncated: *"Metres per-second"*) |
| 112 | `sWorldAcceleration[3]` | f32×3 | (cross-check) | " | " |
| 124 | `sExtentsCentre[3]` | f32×3 | — | out of scope | — |
| 136 | `sTyreFlags[4]` | u8×4 | — | bit field | — |
| 140 | `sTerrain[4]` | u8×4 | — | enum, not in this header | — |
| 144 | `sTyreY[4]` | f32×4 | — | local space Y | — |
| 160 | `sTyreRPS[4]` | f32×4 | **wheel_rps_fl/fr/rl/rr** | identity if the shm unit holds: *"Revolutions per second"* — [C26] | [C2] |
| 176 | `sTyreTemp[4]` | u8×4 | **tyre_temp_*_c** | scale undocumented — [C19] | — |
| 180 | `sTyreHeightAboveGround[4]` | f32×4 | — | out of scope | — |
| 196 | `sTyreWear[4]` | u8×4 | **tyre_wear_*** | `v/255`? unresolved — [C19] | [C2] shm 0..1 |
| 200 | `sBrakeDamage[4]` | u8×4 | — | out of scope | — |
| 204 | `sSuspensionDamage[4]` | u8×4 | — | out of scope | — |
| 208 | `sBrakeTempCelsius[4]` | i16×4 | — | out of scope | — |
| 216 | `sTyreTreadTemp[4]` | u16×4 | — | shm equivalent is **Kelvin** [C2]: keep out of any `_c` column | [C2] |
| 224 | `sTyreLayerTemp[4]` | u16×4 | — | " | " |
| 232 | `sTyreCarcassTemp[4]` | u16×4 | — | " | " |
| 240 | `sTyreRimTemp[4]` | u16×4 | — | " | " |
| 248 | `sTyreInternalAirTemp[4]` | u16×4 | — | " | " |
| 256 | `sTyreTempLeft[4]` | u16×4 | **tyre_temp_*_out_c** (or `_in`) | scale undocumented — [C19] | — |
| 264 | `sTyreTempCenter[4]` | u16×4 | **tyre_temp_*_mid_c** | " | — |
| 272 | `sTyreTempRight[4]` | u16×4 | **tyre_temp_*_in_c** (or `_out`) | " | — |
| 280 | `sWheelLocalPositionY[4]` | f32×4 | — | out of scope | — |
| 296 | `sRideHeight[4]` | f32×4 | — | out of scope | — |
| 312 | `sSuspensionTravel[4]` | f32×4 | — | out of scope | — |
| 328 | `sSuspensionVelocity[4]` | f32×4 | — | out of scope | — |
| 344 | `sSuspensionRideHeight[4]` | u16×4 | — | out of scope | — |
| 352 | `sAirPressure[4]` | u16×4 | — | out of scope | — |
| 360 | `sEngineSpeed` | f32 | — | out of scope | — |
| 364 | `sEngineTorque` | f32 | — | out of scope | — |
| 368 | `sWings[2]` | u8×2 | — | out of scope | — |
| 370 | `sHandBrake` | u8 | — | out of scope | — |
| 371 | `sAeroDamage` | u8 | — | out of scope | — |
| 372 | `sEngineDamage` | u8 | — | out of scope | — |
| 373 | `sJoyPad0` | u32 | — | header comment says 376; wrong — [C7] | — |
| 377 | `sDPad` | u8 | — | " | — |
| 378 | `sTyreCompound[4][40]` | char×160 | — | compound names, NUL padded | — |
| 538 | `sTurboBoostPressure` | f32 | — | out of scope | — |
| 542 | `sFullPosition[3]` | f32×3 | **x_m, y_m, z_m** | identity; *"position of the viewed participant with full precision"* — [C17] | [C1] |
| 554 | `sBrakeBias` | u8 | — | quantised brake bias | — |

Wheel index order in every `[4]` array (FL/FR/RL/RR assumed) is **not stated in any fetched
source**: see §7 Q7.

**[C12] Claim.** Fields the canonical file needs that type 0 does **not** carry at all: `t_s` (no
time field anywhere, [C4]), `lap_dist_m` (only in type 3, [C11]), `lap_valid` (only as an undecoded
flag in type 3, [C18]). Confidence: **high** (full struct read).

---

## 3. Type 3 `sTimingsData` — the only source of lap distance and lap validity

**[C13] Claim.** `sParticipantInfo` per participant, declared in this order (SMS): `sWorldPosition[3]`
i16, `sOrientation[3]` i16, `sCurrentLapDistance` u16, `sRacePosition` u8, `sSector` u8,
`sHighestFlag` u8, `sPitModeSchedule` u8, `sCarIndex` u16, `sRaceState` u8, `sCurrentLap` u8,
`sCurrentTime` f32, `sCurrentSectorTime` f32, `sMPParticipantIndex` u16 = 32 bytes.
Source: SMS UDP header, `struct sParticipantInfo`, with comments
`// 6 -- Quantized heading (-PI .. +PI) , Quantized pitch (-PI / 2 .. +PI / 2),  Quantized bank (-PI .. +PI).`,
`// 15 -- sector + extra precision bits for x/z position`,
`// 14 -- holds the race position, + top bit shows if the participant is active or not`,
`// 20 -- race state flags + invalidated lap indication --`.
Confidence: **high** for the pCars2 layout. The header's in-struct offset comments for this struct
are self-consistent (`0 / 6 / 12 / 14 / 15 / 16 / 17 / 18 / 20 / 21 / 22 / 26 / 30 / 32`), and the
declaration order agrees with them; the declaration order is listed because it, not the comments, is
what determines the wire layout under `pack(1)`.

**[C14] Claim (derived).** Absolute offsets in the pCars2 type-3 packet: participants begin at 33;
`+0` world position (i16×3), `+6` orientation (i16×3), `+12` lap distance (u16), `+14` race position,
`+15` sector, `+16` flag, `+17` pit mode/schedule, `+18` car index, `+20` race state, `+21` current
lap, `+22` current time, `+26` current sector time, `+30` MP participant index; total
12 + 1 + 4 + 16 + 1024 + 2 = 1059. Derivation: arithmetic on [C13] under `pack(1)`, consistent with
the AMS2 client's reads ([C9]). Confidence: **high** for the layout, **medium** for using it on AMS2
unchanged.

**[C15]** Y is the up axis and X/Z the ground plane in AMS2 telemetry, and yaw rate is the angular
velocity about the vertical axis. Source: AMS2 wiki — *"Position Y: This shows the altitude relative
to the altitude of the track"*, *"Velocity x and z: This shows the velocity in x and z at any
time."*, *"Gyro yaw rate: this shows the car's angular velocity around its vertical axis."*
Confidence: **medium** (community wiki describing a MoTeC export of this same data, not a Reiza
statement). Driver must confirm: §7 Q3.

**[C16] Claim.** Type 0 is *"Telemetry data for the viewed participant"* and carries
`sViewedParticipantIndex`, so a camera switch (or replay) silently retargets the whole physics stream
to another car. Source: SMS UDP header, block comment above `sTelemetryData` and the field
`sViewedParticipantIndex`; the AMS2 reverse-engineering file in [C8] records its observations *"in
replay mode"*. Confidence: **high**. Consequence: every type-0 packet whose
`sViewedParticipantIndex` differs from the locked player index must be dropped, and a camera change
must end the current lap segment. Driver must confirm: that the field changes when cycling cameras
(§7 Q5).

**[C17] Claim.** World position at full precision exists for the viewed car only, in
`sFullPosition[3]` (f32, off 542), added with handler version 2; other cars only have
`sWorldPosition[3]` as i16 plus *"extra precision bits for x/z position"* packed into `sSector`.
Source: SMS UDP header — `// 542 12 -- position of the viewed participant with full precision`, the
`sSector` comment, `#define UDP_STREAMER_CAR_PHYSICS_HANDLER_VERSION 2`.
Confidence: **high** for the field, **low** for the i16 quantisation unit ([C30]).

**[C18] Claim.** Lap validity is only reachable through the per-participant `sRaceState` byte,
commented *"race state flags + invalidated lap indication"*; the bit position/mask is **not**
documented in any source that could be fetched. Source: SMS UDP header.
Confidence: **high** that it is a flag field, **unverified** for the mask. Driver must confirm: record
one deliberately invalidated lap (corner cut) and diff `sRaceState` against a clean lap (§7 Q4).

---

## 4. Which protocol version, and how to tell

**[C19a] Claim.** AMS2's Options ▸ System exposes at least three relevant settings — **Shared Memory**
("Use Shared Memory"), **UDP Frequency**, **UDP Protocol Version** — and different vendors ship
different recommended combinations, which is why the fallback must be configurable and
self-diagnosing:

* SRT (commercial app): *"set `UDP Protocol Version` to `Project Cars 1`; set `UDP Frequency` to `5`"* [C31]
* AMS2 wiki (community): *"it is recommended to set the 'UDP Shared Memory' and 'UDP Protocol
  Version' to Project Cars 2. The 'UDP frequency' is recommended to be '5'."* [C32]
* Sim Racing Studio: *"Set **Use Shared Memory** to **Project CARS 2** … UDP Frequency should remain
  Off and UDP Protocol Version should remain Project CARS 1"* [C33]
* RangeyRover's AMS2 UDP client: *"Make sure AMS2 is set up for UDP sharing in Project Cars 2 with a
  UDP frequency of 3."* [C28]

Confidence: **high** that the settings exist with those names; **medium** that `Project CARS 2`
selects the SMS `SMS_UDP_Definitions.hpp` wire format (that is exactly what [C8] parses, and what
[C31] visibly does *not* use).
Driver must confirm: which option value makes the observed datagram sizes match §2 (556 / 308 / 1040 /
1063). A quick discriminator: the pCars1-era telemetry packet, as defined by an open-source pCars1
client, is **1351 bytes** (own arithmetic on that client's field list: 3 header + 217 main + 4×57
tyres + 56×16 participants + 7 epilogue) [C35]. If the capture shows ~1351-byte packets, the game is
in the pCars1 format and none of §2 applies.

**Decision for Sim Coach:** require `UDP Protocol Version = Project CARS 2`, the format whose field
list is documented in [C1] and mapped in §2.

---

## 5. Rate, precision and failure modes

**[C36] Claim.** `UDP Frequency` setting → packet rate: OFF 0/s; 1 → 60/s (16 ms); 2 → 50/s; 3 →
40/s; 4 → 30/s; 5 → 20/s; 6 → 15/s; 7 → 10/s; 8 → 5/s; 9 → 1/s.
Source: SRT AMS2 page, table under *"Here the supported values for the `UDP Frequency` option and the
relative transmission rates"*.
Confidence: **medium-high** (single vendor, but a shipping product whose whole function is receiving
this stream). **The table says "packets/sec" without saying whether that is the total or per
category** — which matters enormously, so the driver must count type-0 datagrams per second at
settings 1 and 5 (§7 Q1). If type 0 really is 60/s, an 8-minute Nordschleife lap is
**28 800 rows** at 60 Hz, matching the product spec's *"~25 000 rows"*; at 20/s it is 9 600 rows,
which silently changes every downstream algorithm (resampling, filtering, corner detection). This
single measurement decides whether UDP can be the fallback at all.

**[C38] Claim.** AMS2 stops sending telemetry when the game loses focus.
Source: Sim Racing Studio troubleshooting — *"If you are ALT-Tabing out of AMS2 to Windows to check
other programs or to view the desktop, AMS2 will stop sending telemetry"*.
Confidence: **medium** (vendor troubleshooting note; says nothing about pause/menu in general).
Consequence: gaps must be recorded as gaps (empty cells), never interpolated, and the recorder must
timestamp *arrival* to know a gap happened.

**[C34] Claim.** The UDP port is single-consumer in practice: *"Using UDP, only one program can access
the port, so check if SimHub is using UDP too."*
Source: RangeyRover README [C28]. Confidence: **medium** (matches Windows socket semantics without
`SO_REUSEADDR`/`SO_REUSEPORT`). Partly contradicting evidence: *"AutoMobilista 2 only supports
outputting its UDP telemetry as a global network broadcast on UDP port 5606. This means it will work
with multiple devices by default"* (RS Dash [C29]) — a broadcast *can* fan out, and a pCars1 client
joins multicast group `224.0.0.1` [C35]; both allow several listeners, a unicast send does not.
Driver must confirm: whether two listeners on 5606 both receive (§7 Q6). Do **not** assume the
fallback can coexist with SimHub.

**[C40] Claim.** Out-lap data does not exist in the UDP stream: *"the game will send useful telemetry
data only while you are driving in a timed lap"*, *"Data for out-laps are discarded and are not
recorded"*. Source: SRT AMS2 page [C31]. Confidence: **medium** (vendor wording; it may describe the
vendor's own filtering, though it attributes it to "the game"). Consequence: the fallback is
*timed-lap-only*; out-lap and pit-stop behaviour cannot be validated on UDP.

**[C41] Claim.** UDP is lossy and unordered by construction; the only integrity is the per-category
counters in [C4] plus `mPartialPacketIndex`/`mPartialPacketNumber` for categories split across
several datagrams (the header says vehicle-name data *"is always sent with at least 2 packets"*).
Confidence: **high** (protocol statement). Driver must confirm: observed drop rate at 60/s (§7 Q1).

---

## 6. Canonical column mapping — verdict per column

Legend: **OK** = source-documented, ship it; **CHECK** = field identified, one scalar unknown that
must be calibrated from one recording; **NO** = not usable through UDP for this purpose.

| canonical column | UDP source | status | why |
|---|---|---|---|
| `t_s` | none — capture-side receive time | **NO** (as protocol data) | no timestamp field [C4]; use a monotonic clock at `recvfrom`, and record `mPacketNumber` for loss |
| `lap_dist_m` | type 3, `sCurrentLapDistance` u16 | **CHECK** | different packet than physics [C11]; unit/quantum unknown [C30]; AMS2 layout confidence medium [C9] |
| `x_m, y_m, z_m` | type 0 `sFullPosition[3]` f32 | **CHECK** | full precision, viewed car only [C17]; axis roles medium [C15] |
| `speed_kmh` | `sSpeed` f32 | **OK** | m/s per shm unit annotation, ×3.6 [C2] |
| `throttle`, `brake`, `clutch` | u8 each | **OK** | `/255`; shm defines the 0..1 range [C2], u8 implies the quantum |
| `steering` | `sSteering` i8 | **CHECK** | divisor (100 vs 127) unresolved [C20] |
| `gear` | `sGearNumGears` u8 | **CHECK** | packed nibbles [C25]; reverse code unknown |
| `rpm`, `max_rpm` | u16 each | **OK** | direct |
| `lat_g`, `long_g` | `sLocalAcceleration[3]` f32 | **CHECK** | source unit string truncated; axis and sign unresolved [C22] |
| `yaw_rate_dps` | `sAngularVelocity[3]` f32 | **CHECK** | rad/s in shm [C2], vertical axis per [C15], sign unresolved [C23] |
| `wheel_rps_*` | `sTyreRPS[4]` f32 | **CHECK** | shm says rev/s [C2] and that is the only evidence → verify against speed [C26] |
| `tyre_temp_*_c` | `sTyreTemp[4]` u8 | **NO** until calibrated | 8-bit, scale undocumented [C19b] |
| `tyre_temp_*_in/mid/out_c` | `sTyreTempLeft/Center/Right[4]` u16 | **NO** until calibrated | scale undocumented; shm v6 has no such fields to inherit a unit from [C19b] |
| `tyre_wear_*` | `sTyreWear[4]` u8 | **CHECK** | shm 0..1 [C2] ⇒ `/255`; unverified for the UDP byte |
| `fuel_l` | `sFuelLevel` f32 (+ `sFuelCapacity` u8) | **CHECK** | source contradicts itself: level has `RANGE = 0.0f->1.0f`, capacity is `UNITS = Liters` [C24] |
| `lap_valid` | type 3 `sRaceState` bit | **CHECK** | flag byte identified, mask unknown [C18] |

No canonical column is strictly absent from the protocol, but `t_s` and `lap_valid` have no *typed*
representation and `lap_dist_m` is not co-timed with the physics stream. That is why UDP cannot be the
primary source for this file.

### Individual unknowns, with the exact calibration each needs

**[C20] `sSteering` divisor.** The SMS UDP header gives `signed char sSteering;` with no comment; the
shm field of the same name is `float mSteering; // [ RANGE = -1.0f->1.0f ]` [C2]. An i8 spanning
−1..+1 is either `v/100` (pCars1-era convention) or `v/127` (full-range convention) — the header does
not say. Confidence: **unverified**. Calibration: full left lock, full right lock, centre; read
`sSteering` and compare with shm `mSteering` on the same frame. ±100 ⇒ divide by 100; ±127 ⇒ divide
by 127; anything else ⇒ record the divisor as `max_abs`.

**[C21] Pedal divisor.** u8 with shm range 0..1 [C2]; `/255` is the only consistent mapping, but the
game may emit a smaller maximum under a deadzone. Confidence: **medium**. Calibration: press each
pedal fully and check the maximum byte — if it is 250, still divide by 255; rescaling to 1.0 would
hide a real 98 % input.

**[C22] `sLocalAcceleration` unit and axes.** shm: `float mLocalAcceleration[VEC_MAX]; // [ UNITS =
Metres per-second ]` — the string is truncated (compare `mSuspensionTravel; // [ UNITS = meters ]`),
so "per second squared" is an inference. Whether the array is (forward, lateral, up) or (lateral, up,
forward) is **not stated in any fetched source**. Confidence: **unverified**. Calibration: a straight-line
full-brake stop plus a constant-radius full-lock corner, recorded with shm and UDP; the brake test
identifies the longitudinal axis, the corner identifies lateral, and the signs follow from the sign
convention of `mSteering` in the same recording — verify, don't assume.

**[C23] `sAngularVelocity` yaw sign.** Unit rad/s [C2], axis "vertical" [C15]; whether a left-hand
turn is positive (right-hand rule about +Y) is unverified. Calibration: one constant-radius left
corner; sign × 180/π must match `d(heading)/dt` computed from `sFullPosition`, which also validates
[C15]'s axis claim.

**[C24] `fuel_l`.** The shm header annotates `float mFuelLevel; // [ RANGE = 0.0f->1.0f ]` and
`float mFuelCapacity; // [ UNITS = Liters ] [ RANGE = 0.0f->1.0f ]` — the two comments contradict each
other (a 0..1 capacity in litres is not a unit). The UDP fields are `float sFuelLevel` and
`unsigned char sFuelCapacity`. Confidence: **unverified**. Calibration: a known tank (e.g. 60 L,
filled to the brim). If `sFuelLevel` reads ≈60 it is litres and the `RANGE 0..1` comment is an error;
if it reads ≈1.0 it is a fraction, so `fuel_l = sFuelLevel × sFuelCapacity` **only if** capacity is in
whole litres (8-bit ⇒ ±0.5 L). Until settled, write the raw value with a unit tag and leave `fuel_l`
empty.

**[C25] `gear`.** `unsigned char sGearNumGears` — one byte for two numbers. The pCars1-era client
decodes exactly this for the identically named field:
`self._data["gear"] = self._data["gearNumGears"] & 0x0F` and
`self._data["numGears"] = (self._data["gearNumGears"] & 0xF0) >> 4` [C35]. The SMS *pCars2* header says
nothing. Confidence: **medium** that the pCars2 byte is packed the same way; **unverified** for the
reverse code — the canonical file wants −1 for reverse and the nibble presumably holds 15 or some low
value. Calibration: stationary in neutral, then 1st, 2nd, 3rd, then reverse; record all five bytes.

**[C26] `wheel_rps`.** shm: `float mTyreRPS[TYRE_MAX]; // [ UNITS = Revolutions per second ]` [C2], so
the UDP f32 would already be rev/s, i.e. the canonical unit. Conflict to note: RPS is commonly
*radians* per second in other sims and several community readers treat it as rad/s; the only document
available says rev/s. Confidence: **medium**. Calibration: at 100 km/h (27.78 m/s) with tyre radius r,
expected `wheel_rps = 27.78/(2πr)`; for r = 0.33 m that is 13.4 rev/s ≈ 84 rad/s. A recorded ~84
means rad/s and a mandatory divide by 2π.

**[C19b] Tyre temperatures (three quantities, two fields).** `unsigned char sTyreTemp[4]` (a single
surface figure) and `unsigned short sTyreTempLeft/Center/Right[4]` (the in/mid/out triple). The shm
equivalent `float mTyreTemp[TYRE_MAX]; // [ UNITS = Celsius ]` is a float in Celsius [C2]; the shm v6
header has **no** left/centre/right fields at all, so nothing documents those u16s. **No**
source stating offset or gain for either was found. Confidence: **unverified**. Calibration: car stationary in
known ambient (e.g. 20 °C) read the raw bytes; then one lap comparing the byte range against the
in-game telemetry HUD (which shows °C). Two points fix the affine map. Until then write nothing into
the temperature columns — per the product spec a missing value is an empty cell, never a zero.

**[C30] `lap_dist_m` quantum and range.** `sCurrentLapDistance` is u16. For the 20.8 km Nordschleife
that is a hard constraint: 65 535 / 20 800 m ⇒ the finest possible quantum is **0.317 m**, and a 1 m
unit leaves 3× headroom. If the field were decimetres it would wrap at 6 553.5 m — a third of the way
round. So the Nordschleife is itself the experiment: record one lap and read the value near the finish
line. ≈20 800 ⇒ metres (1 m steps, `lap_dist_m` is a staircase; distance-based features must tolerate
±0.5 m). ≈6 553 with a wrap ⇒ unusable for this purpose. Confidence: **unverified**. Check this
before offering the fallback on any track beyond ~6.5 km.

---

## 7. What the driver must confirm from a real recording (one session answers all nine)

One 10-minute session, `UDP Frequency` at maximum, with a shm reader running at the same time and a
raw datagram dump (`arrival_ts`, `type`, `len`, `mPacketNumber`, first 560 bytes):

* **Q1 — rate and loss.** Datagrams/s per `mPacketType`; fraction of `mPacketNumber` values missing
  in type 0. *Pass:* type 0 ≥ 58/s at setting 1, loss < 0.5 %. *Fail:* if type 0 is ~20/s at setting
  1, the rate is shared across categories [C36] and UDP cannot produce the canonical ~60 Hz file.
* **Q2 — sizes.** Confirm 556 (type 0), 308 (type 1), 1040 (type 7), 1063 (type 3) [C8][C10]. Any
  other number invalidates §2/§3 and the mapping must be re-derived before use.
* **Q3 — axis roles.** With ~300 m of elevation round the Nordschleife, exactly one of
  `sFullPosition[0..2]` must span hundreds of metres while the other two span kilometres [C15].
  *Pass:* index 1 is vertical, so `y_m = sFullPosition[1]`, x/z as the other two.
* **Q4 — `lap_valid`.** One clean lap, one invalidated by cutting; diff the local participant's
  `sRaceState` byte [C18] and record the mask.
* **Q5 — camera lock.** Cycle cameras mid-lap; confirm `sViewedParticipantIndex` changes [C16] and
  that the recorder drops those frames. Check replay too.
* **Q6 — coexistence with SimHub.** Start SimHub first, then the fallback, and the reverse; see
  whether both receive [C34][C29]. This decides whether the fallback can ever be a *simultaneous*
  cross-check.
* **Q7 — wheel order.** Heat one tyre (lock a single wheel, or run one wheel over a kerb) and see
  which of the four `[4]` slots moves. No fetched source states FL/FR/RL/RR ordering.
* **Q8 — out-lap behaviour.** Watch for type-0 packets during the out-lap [C40]. *If none:* the
  fallback is timed-lap-only and the UI must say so.
* **Q9 — what UDP has that shm does not.** The Telemetry Tool's claim that UDP *"provides bit more
  extra data that is missing from the Shared Memory"* [C37] is the only hint that the fallback adds
  anything. Diff one simultaneous shm frame against one UDP frame, field by field, before planning on
  it.

## 8. What could NOT be verified

* **No live capture.** Every size, offset and rate above is documented or derived, never measured.
  In particular the 1063-byte AMS2 timings packet [C8] and the 1040-byte time-stats packet [C10] rest
  on one implementer, and [C8] says its observations were made *"in replay mode"*.
* **No Reiza or Slightly Mad statement fetched.** `projectcarsgame.com` no longer serves API docs (it
  301s to an unrelated gambling site [C39]). The SMS headers quoted are GitHub mirrors whose
  authenticity rests on the file text itself — `Copyright (c) MWL`, the SMS `[UNITS]/[RANGE]/[UNSET]`
  boilerplate — and, for the UDP header, on two independent mirrors being byte-identical. The original
  download could not be obtained to compare.
* **The numeric scale of every 8-bit channel** (steering, tyre temperature, tyre wear, brake bias) —
  §6 [C19b]–[C21]. These are exactly the values a naive implementation guesses.
* **Whether a frame-aligned join of type 0 and type 3 is possible.** No shared timestamp or sequence
  exists across categories [C11], and no source describing how any tool does it was found. Assume it is
  not possible at frame rate; store lap distance only where a type-3 packet actually arrived.
* **`mPacketNumber` semantics across session changes** — the header says only "during the game run".
* **Pause / menu / pit-lane behaviour** beyond the ALT-TAB note [C38]. Session restarts (the concern of
  `secondmonitor-ams2-connector.md`) are not documented in any UDP source found.
* **Wheel index order** (FL/FR/RL/RR) for the `[4]` arrays.
* **AMS2-specific field additions.** Whether AMS2 populates `sFullPosition`, the type-3 `sRaceState`
  invalidated-lap bit, and the *"extra precision bits for x/z position"*, as pCars2 does. AMS2's shm
  clearly extends pCars2 (a community offset map lists fields absent from the v6 header, e.g.
  `mTyreTempLeft`, `mRrsState`… — that CSV was read but not relied on), so assuming the UDP struct
  is unextended is an assumption worth one confirmation.

## 9. Design recommendation for Sim Coach v0.1

1. **Primary source stays the `$pcars2$` shared memory section.** It is updated *"once per graphics
   frame"* with float precision and co-timed fields — what a 25 000-row lap file needs. (That claim
   and its consequences belong to `ams2-shm.md`; here it only justifies the ordering.)
2. **Build the UDP receiver anyway, as a verification instrument**, with a capture mode that logs
   raw `(arrival_ts, type, len, bytes)` for 30 s. That one feature answers Q1–Q9 in a session and is
   the cheapest way to close every unknown above.
3. **Gates before the fallback appears in the UI:** Q1 (rate), Q2 (sizes), Q3 (axis), [C19b] (tyre
   temperature map), [C30] (lap-distance quantum), Q6 (port sharing). Until a gate passes, that
   column is written empty in fallback mode — empty is honest, zero is a lie.
4. **Contract wording the file format should carry** (derived from the above):
   * *`t_s` is the host's monotonic clock at datagram receipt, not the game's simulation time, and is
     not comparable between sources.* [C4]
   * *A row exists only where a type-0 datagram was received; gaps are rows that do not exist, and
     the gap length is recorded in the lap header.* [C41]
   * *`lap_dist_m` is attached only to rows within one timings-packet interval of a type-3 datagram,
     otherwise empty.* [C11]
   * *Fallback laps are flagged `source=udp`, `timed_lap_only=1`; out-laps and pit-in/out laps cannot
     be recorded.* [C40]
   * *Any channel whose scale is unverified is not written by the fallback writer.* §6
5. **Keep SimHub out of the UDP path for v0.1.** It holds the port [C34] and it is also the planned
   source for other games; two features competing for one socket is a support ticket, not a design.

---

## Sources (all fetched 2026-11-28)

**[C1]** SMS UDP packet definitions, mirror 1:
`https://raw.githubusercontent.com/saildeep/pcars2-udp/master/SMS_UDP_Definitions.hpp`
(mirror 2: `https://raw.githubusercontent.com/RangeyRover/Automobilista-2-Auto-Director/main/SMS_UDP_Definitions.hpp`)
— *"Base definitions of udp packet structure. The data definition mostly follows the data set for the
Shared memory, so it is strongly suggested to have a look to the latest shared memory header if you
have problem decoding any data."*; *"#define SMS_UDP_PORT 5606"*; *"#define SMS_UDP_MAX_PACKETSIZE
1500"*; *"Each packet holds a base header with identification info to help with UDP unreliability."*;
*"// Telemetry data for the viewed participant."*; *"static const unsigned int sPacketSize = 556;"*;
*"// 542 12 -- position of the viewed participant with full precision"*;
*"#define UDP_STREAMER_CAR_PHYSICS_HANDLER_VERSION 2"*. Both mirrors md5 `f1ffb55c…`, 16 497 bytes.

**[C2]** SMS shared memory header (v6) with unit annotations, mirror:
`https://raw.githubusercontent.com/viper4gh/CREST2/master/SharedMemory_v6.h` —
*"float mSpeed; // [ UNITS = Metres per-second ]"*;
*"float mSteering; // [ RANGE = -1.0f->1.0f ]"*; *"float mBrake; // [ RANGE = 0.0f->1.0f ]"*;
*"int mGear; // [ RANGE = -1 (Reverse) 0 (Neutral) 1 (Gear 1) 2 (Gear 2) etc... ]"*;
*"float mTyreRPS[TYRE_MAX]; // [ UNITS = Revolutions per second ]"*;
*"float mTyreTemp[TYRE_MAX]; // [ UNITS = Celsius ]"*;
*"float mTyreTreadTemp[TYRE_MAX]; // [ UNITS = Kelvin ]"*;
*"float mTyreWear[TYRE_MAX]; // [ RANGE = 0.0f->1.0f ]"*;
*"float mAngularVelocity[VEC_MAX]; // [ UNITS = Radians per-second ]"*;
*"float mLocalAcceleration[VEC_MAX]; // [ UNITS = Metres per-second ]"*;
*"float mFuelLevel; // [ RANGE = 0.0f->1.0f ]"* and *"float mFuelCapacity; // [ UNITS = Liters ]"*;
*"float mCurrentLapDistance; // [ UNITS = Metres ]"*; *"float mWorldPosition[VEC_MAX]; // [ UNITS =
World Space  X  Y  Z ]"*; *"The shared memory variables will be updated once per graphics frame."*;
*"Copyright (c) MWL. All rights reserved."*

**[C15]** AMS2 wiki, *Telemetry analysis*: `https://automobilista2.wiki.gg/wiki/Telemetry_analysis`
— *"Position Y: This shows the altitude relative to the altitude of the track"*; *"Velocity x and z:
This shows the velocity in x and z at any time."*; *"Gyro yaw rate: this shows the car's angular
velocity around its vertical axis."*; *"Orientation: This shows the orientation of the car in X and Z.
We currently don't know relative to what so it will hopefully be discovered soon."*

**[C19a]/[C31]/[C36]/[C40]** SRT — Sim Racing Telemetry, AMS2 page:
`https://simracingtelemetry.com/games/AMS2/` — *"set `UDP Protocol Version` to `Project Cars 1`; set
`UDP Frequency` to `5`"*; the frequency table *"1 | 60/sec | 16ms"* … *"9 | 1/sec | 1000ms"*;
*"The game will start transmitting useful telemetry data only when you start driving a timed lap"*;
*"The game sends useful telemetry data only while you are driving in a timed lap … Data for out-laps
are discarded and are not recorded."*

**[C32]** AMS2 wiki, *Get started with AMS2 guide*:
`https://automobilista2.wiki.gg/wiki/Get_started_with_AMS2_guide` — *"To use telemetry programs with
the game, open the “System” page. Here it is recommended to set the “UDP Shared Memory” and “UDP
Protocol Version” to Project Cars 2. The “UDP frequency” is recommended to be “5”."*

**[C28]/[C34]/[C8]/[C9]/[C10]** RangeyRover, *Automobilista-2-Auto-Director* (CC0):
`https://github.com/RangeyRover/Automobilista-2-Auto-Director` — README: *"UDP Issues: Make sure AMS2
is set up for UDP sharing in Project Cars 2 with a UDP frequency of 3. Using UDP, only one program can
access the port, so check if SimHub is using UDP too."*; `SMS_UDP_Definitions_AMS2_RR.hpp`:
*"Modified Base definitions of UDP packet structure for AMS2 by Rangeyrover with observations from
AMS2 in replay mode."*, *"static const unsigned int sPacketSize = 1063; // Altered by RR, this
behaviour observed in AMS2"*, *"// Unknown Padding - Altered by RR, this behaviour observed in AMS2"*;
`AMS2AutoDirector.py`: `PACKET_SIZE_LEADERBOARD = 1040`, `PACKET_SIZE_EXTENDED = 1063`,
`PACKET_SIZE_TRACK_INFO = 308`, `lap_distance_offset = 31 + i * 32 + 14`, `sock.bind(("", UDP_PORT))`
with default port 5606, and `mmap.mmap(-1, ctypes.sizeof(SharedMemory), "$pcars2$", …)`.

**[C29]** RS Dash, AMS2 setup page: `https://www.rsdash.com/rs-dash-ams2` — *"IMPORTANT:
AutoMobilista 2 only supports outputting its UDP telemetry as a global network broadcast on UDP port
5606. This means it will work with multiple devices by default, however please be aware that some
Android devices and some wireless routers will have trouble processing the telemetry when it is sent
this way."* (Retrieved by fetching the raw HTML; the page is a JS app, so the text sits in the markup.)

**[C33]/[C38]** Sim Racing Studio, *Automobilista 2 (AMS2) Troubleshooting*:
`https://simracingstudio.freshdesk.com/support/solutions/articles/35000205805-automobilista-2-ams2-troubleshooting`
— *"Set **Use Shared Memory** to **Project CARS 2**"*; *"UDP Frequency should remain Off and UDP
Protocol Version should remain Project CARS 1"*; *"If you are ALT-Tabing out of AMS2 to Windows to
check other programs or to view the desktop, AMS2 will stop sending telemetry"*.

**[C35]** jamesremuscat, *pcars* — Python client for the Project CARS (1) UDP stream:
`https://github.com/jamesremuscat/pcars`, `src/pcars/packet.py` — `_MCAST_ANY = "224.0.0.1"` and
`sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)`;
`self._data["gear"] = self._data["gearNumGears"] & 0x0F`;
`self._data["numGears"] = (self._data["gearNumGears"] & 0xF0) >> 4`. Packet size 1351 is own
arithmetic over that file's field list, not a quoted constant.

**[C37]** Telemetry Tool, *AMS2 and PC2 install tutorial*:
`https://telemetrytool.com/install/tutorial_ams2.php` — *"Enable the Shared Memory (in Project CARS 2
mode) via the System settings in AMS2 or PC2. You can also enable the UDP Telemetry, which provides
bit more extra data that is missing from the Shared Memory (i.e. the data via relay)."*

**[C39]** `https://www.projectcarsgame.com/api/` — fetched; server responds
`301 Moved Permanently` to an unrelated gambling domain (`Location: https://totobetaparlay.com`),
i.e. the original SMS documentation host no longer exists.
