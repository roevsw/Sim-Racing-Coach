# Driver checklist — what only a real AMS2 recording can settle

Companion to [`secondmonitor-ams2-connector.md`](secondmonitor-ams2-connector.md). Every item below is something the
sources are silent about. Claims (`C…`) and requirements (`R…`) refer to that document. Ask for **raw dumps**, not CSV:
each test wants the raw `$pcars2$` struct (or at minimum the named fields plus `mSequenceNumber`, `mGameState`,
`mSessionState`) so the checks survive a change to our column list.

One session of each test is enough; total ≈40 minutes of driving. Record the AMS2 build number with every test.

| # | Test | What to record | How to decide | Settles |
|---|------|----------------|---------------|---------|
| T1 | **Publish rate.** Sit in the pits of any track, engine running, 60 s. | `mSequenceNumber` per poll with a monotonic timestamp. | Compute `Δ(mSequenceNumber)/2` per second. If it tracks your monitor refresh (e.g. ≈144) and not 60, the shm rate is the graphics rate. Report min/max and the number of polls where the value was odd. | C4, C8, C9, R10 |
| T2 | **Torn frames.** Same 60 s, but record with the before/after protocol *and* the SecondMonitor parity-only protocol. | Both results, plus the counter of disagreements. | If the two protocols ever disagree, parity-only is unsafe and R1 is mandatory. | §2 inference, R1 |
| T3 | **Section lifetime.** Start the recorder *before* AMS2, then start AMS2; then quit AMS2 while recording. | Recorder log with timestamps. | Does `$pcars2$` exist before the game? Does `OpenExisting` fail with "not found"? Does the sequence number stall or the mapping vanish on exit? | C1, C3 |
| T4 | **Pause menu.** On track, press ESC for ~15 s, return, then drive. | Whole frames including `mGameState`. | Does `mSequenceNumber` keep advancing while paused? What is `mGameState` (expect 3)? Does the game's own `mCurrentTime` advance? | C12, C15, R5 |
| T5 | **Pit-preset save.** In a race, save a pit preset (the action SecondMonitor's comment names), then continue. | Frames around the save, all state fields. | Does `mSessionState` drop to 0 for some frames while `mGameState` stays 2 or 3? How many frames? | C12 |
| T6 | **Session restart.** Restart the session from the menu twice: once on lap 3+, once on lap 1 of a fresh session. | Frames spanning both restarts. | Does `mGameState` pass through 5? Does `mLapsCompleted` go back to 0? On the lap-1 restart, does anything else change (e.g. `mSessionState`, track, `mLapsInEvent`) that we could key on? | C10, C17, R4 |
| T7 | **Time trial first lap.** Time trial at a short track: one out-lap from the pits. | Frames from pit exit to second crossing. | Does the lap counter start at 0, does `mCurrentLapDistance` start at 0, and what does `mLapsInvalidated` do on the first crossing? | C26, C42 |
| T8 | **Start/finish staleness (Nordschleife).** 3 clean laps. | Raw frames for all 3 laps. | Print `mCurrentLapDistance` for the 20 samples before and after each crossing. How many samples still carry the previous lap's value? Is the distance ever negative? Max value vs `mTrackLength`. | C21, C22, C29, R9 |
| T9 | **Track length.** Same session. | `mTrackLength`, and the max `mCurrentLapDistance` over the laps. | Is `mTrackLength` ≈ 20 800 m and consistent with the max observed distance? Report the exact value: `lap_dist_m` normalisation depends on it. | C22, R9 |
| T10 | **Pit lane (Nordschleife).** Drive through the pits without stopping, then a second time with a 20 s stop. | `mPitModes[player]`, `mCurrentLapDistance`, speed, `mPitSchedule`. | When exactly does the mode go 0→1, 1→2, 2→3, 3→0 relative to the pit entry/exit lines? Does a drive-through ever reach mode 2? Does the distance keep growing through the pit lane and can it exceed `mTrackLength`? | C31–C34, R6 |
| T11 | **Track limits / validity.** Deliberately exceed track limits once, then complete the lap. | `mLapsInvalidated[player]` per frame. | Does it latch to true for the rest of the lap or oscillate? Does it clear at the line? Does an off-track moment in the *first* 100 m of a session behave differently? | C40, C42, R8 |
| T12 | **Session duration units.** Start a timed session of a known length (e.g. 20 min). | `mSessionDuration`, `mLapsInEvent`, `mSessionAdditionalLaps` at the green light. | ≈20 → minutes (header right, SecondMonitor wrong); ≈1200 → seconds (SecondMonitor right). Record both a lap-limited and a time-limited session. | C39, §10 |
| T13 | **Gear and wheel sign.** Standing start, first gear, then reverse; also a 60 km/h steady run. | `mGear`, `mTyreRPS[4]`, `mSpeed`. | Is `mTyreRPS` positive or negative moving forward? Does `mGear` ever report −2 (SecondMonitor maps it to empty)? | §8 |
| T14 | **Fuel.** Note the litres shown on the setup screen at session start. | `mFuelLevel`, `mFuelCapacity`. | Is `mFuelLevel × mFuelCapacity` equal to the setup-screen litres? | §8, `fuel_l` |

## Notes for whoever runs these

- T1 and T2 are the only tests that need the recorder in its final form; the rest can be run with a throwaway dumper
  that logs the whole struct plus a timestamp. Prefer that — it makes T4–T14 independent of our column decisions.
- If any test contradicts the document, the document is wrong, not the recording. Send the dump with the AMS2 build
  number and the track/layout string, and the relevant claim gets rewritten.
- T8, T9 and T10 are the Nordschleife-specific ones and they are the reason this checklist exists: every distance
  threshold we inherited (90 %, 80 %, 75 %) was tuned on short tracks.
