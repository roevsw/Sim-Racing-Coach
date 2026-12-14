# Fixtures

Synthetic sessions with known ground truth — no game required. Generate them with:

```
python -m ingest.synthetic fixtures
```

Eight folders, deterministic content:

| Folder | Track | Laps | What it exercises |
| --- | --- | --- | --- |
| `2026-01-01_0000_ams2_nurburgring-2020_formula-hitech-gen1-model3` | `Nordschleife_2025_24hr`, 25,389 m — the driver's own layout, with the game's own names | 2 | the 24-hour layout, ~31,300 rows per lap |
| `2026-01-01_0006_ams2_test-ring_formula-hitech-gen1-model3` | Test Ring | 2 | a wet session: rain 0.35, 8 °C track, wet compound |
| `2026-01-01_0000_ams2_nuerburgring-nordschleife_f-hit-g1` | Nordschleife, 20,832 m | 2 | the Nordschleife-only layout, ~30,000 rows per lap |
| `2026-01-01_0001_ams2_nuerburgring-nordschleife_f-hit-g1` | Nordschleife | 1 | the same track, deliberately slower |
| `2026-01-01_0002_ams2_test-ring_f-hit-g1` | Test Ring, 4,300 m | 3 | a short circuit |
| `2026-01-01_0003_ams2_test-ring_gt3-example` | Test Ring | 2 | lap 2 invalidated by a spin |
| `2026-01-01_0004_ams2_test-ring_gt3-example` | Test Ring | 2 | lap 2 is an in-lap: the recording stops on the pit entry |
| `2026-01-01_0005_ams2_test-ring_f-hit-g1` | Test Ring | 2 | lap 1 is an out-lap: the recording starts mid-track |

The folder name is the contract's own pattern, `<date>_<game>_<track>_<car>`, built from the session
metadata — not the short name in the table. Use the names above; `check.bat <folder>`
takes the folder.

Notes:

- **Not idempotent.** Running the command twice writes five *more* folders (`…-2`, `…-3`, …) because
  the recorder never overwrites a session. Delete `fixtures/2026*` first if you want a clean set.
- The content is deterministic: regenerating into a clean directory reproduces the same files byte
  for byte.
- The whole set is about 148 MB (eight sessions, two of them 25 km), which is why it is generated
  rather than shipped in the archive.
- All three lap types appear across the set: `out` in `…0005`, `in` in `…0004`, `timed` everywhere.
- `pytest` builds its own sessions in a temporary folder and does not need this directory.

## A real capture

`shm_dump_ams2_paused_in_pit.bin` is 196 snapshots of the driver's live game (AMS2 1.6.9.8, parked in
the pit on the 24h layout in the F-HIT G1). It is not a session folder — it is raw shared memory, and
`tests/test_v01.py::test_the_dump_from_the_rig_decodes` uses it to prove the decoder against real data:
version 14, the game's own track and car names, a 25,389 m lap, and a writer frame counter that steps
by exactly two per update.
