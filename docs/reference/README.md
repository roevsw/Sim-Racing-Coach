# Reference material — verified findings

Every document here was checked against the sources before acceptance. Where a document is contradicted by a later one, the note says so.
These are evidence, not the contract: `CONTRACT.md` states what the code must do.

| File | Answers | State |
| --- | --- | --- |
| `ams2-shm.md` | The `$pcars2$` struct: 158 fields, offsets, size, regenerable offset tool | verified: headers re-fetched by hash, table regenerated with gcc and matched row for row |
| `simhub-as-source.md` | SimHub support, rates, normalized-vs-raw, per-column provenance | verified: release notes, manual and SDK quotes matched verbatim |
| `timing.md` | What `t_s` may claim at 60 Hz: clock choice, precision, jitter budget | verified: arithmetic reproduced from `tools/numerics` logic |
| `row-gaps-and-the-simhub-rate.md` | What `max_row_gap_s` 4.323 s was, and whether the 12.6 Hz SimHub window can tell which side dropped its rate — plus the one field that would | measured on eight drives in the development copy; the rig's own drive and any Windows behaviour are unverified here |
| `ams2-lap-file-stress-test.md` | Where the lap file breaks on a 20.8 km lap, and contract wording that fixes it | verified: v6-vs-v14 enum drift and float32 ULP re-derived |
| `udp-fallback.md` | AMS2/PC2 UDP as a cross-check (not a source): wire format, field map | verified: pack(1) offsets walk continuously from the 12-byte base |
| `secondmonitor-ams2-connector.md` | Lap end, pits, restarts, validity, as implemented by a shipping AMS2 tool | verified: `tools/verify.sh` re-fetches 15 files at a pinned commit, byte-identical |
| `ams2-units-and-signs.md` | Every canonical column mapped to a `$pcars2$` field with its transform and sign | verified: arithmetic reproduced on a real frame dump; four convention rows corrected against the contract |
| `corner-numbering.md` + `nordschleife-corner-table.json` (20.8 km layout only — the driver's 24h layout at 25,389 m needs its own table in v0.3) | Deterministic corner numbering: 50 corners, 44 named sections, stored lookup table | verified: rebuilt from the study's own scripts with an identical hash; seven named sections land on the correct corner type and handedness |
| `driver-checklist-ams2.md` | The 14 tests that settle every open question on the rig | use with CONTRACT §15 |
| `win32-audit.md` | Every Win32 call in the tree judged (handle types, `argtypes`/`restype`, failure visible), and why the rig's child read back `0x20` | verified: `GetPriorityClass`'s documented return values and the END probe; the inventory pinned by `tests/test_win32_audit.py` |
| `track-edges-study.md` | Whether track edges can come from the driver's own laps: the driven corridor's width and limit, the terrain edge evidence, and where today's OpenStreetMap outline disagrees with the driven line in metres | measured on the two native Nordschleife drives (11 counted laps) and OSM relation 38566; the SimHub map file and Windows are not checked here |

## Known conflicts, resolved

- **Struct version 13 vs 14.** SecondMonitor declares 13; the AMS2 header and two other readers say
  14. Resolution: accept 13 or 14, log it, gate *field availability* on the mapped length, refuse
  anything else (CONTRACT §16 N3).
- **Wheel speed unit.** The header says rev/s (`ams2-shm.md` took it at face value); a real PC2 frame
  implies rad/s, since `v/|rps| = 0.311 m` is a plausible wheel radius and `v/(2π|rps|) = 0.0495 m`
  is not (`ams2-units-and-signs`, pending). Resolution: unverified on both transports, settled by
  one straight-line test (CONTRACT §16 N8).
- **All three sign chains — settled on the rig by a wheel test (2026-11-29).** The driver held the
  wheel full left, centre, full right with the car stationary: `mUnfilteredSteering` read **−0.98 at
  full left** and **+0.99 at full right**, so the raw field is already "left negative, right positive"
  (R3) and needs no conversion. With that anchor, C2 showed `yaw_rate_dps` is positive in a left turn
  (R4, correct), and C6 on the real drive then read −0.931 against a magnitude identity of 0.99 — a
  pure sign error in `lat_g`, which is now `+mLocalAcceleration[0]`. After the change C6 reads
  **+0.931** on the same recording. `long_g` was already right (`corr(long_g, dV/dt) = +0.716`).
- **Steering sign — settled on the rig (2026-11-29).** `ams2-units-and-signs.md` C3.1.6 concluded the
  raw field was positive in a left turn and the adapter negated it. The rig's C2 measured the negation
  as wrong: AMS2's `mUnfilteredSteering` is already positive to the right, so no conversion is applied.
  This is the case C2 exists for.
- **Steering and lateral-g signs.** The premise behind both is weak (see `ams2-units-and-signs.md`);
  the mapping applies the contract's sign and CONTRACT §15 C6 decides it on the rig, with no driver
  judgement needed.
- **`mTyreTempCenter`.** Reported as byte-identical to the bulk temperature, so the 12 in/mid/out
  columns leave `mid` empty rather than duplicating a channel.
