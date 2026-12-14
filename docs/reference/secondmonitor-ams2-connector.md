# Sim Coach v0.1 — SecondMonitor's AMS2 connector as evidence for lap / pit / restart robustness

**Scope of this document.** It answers one question: *what does a mature open-source reader of AMS2's `$pcars2$`
shared memory actually do about lap boundaries, pit lane, out-laps, session restarts and pause/menu — and what
must our recorder therefore do, and mark, if our per-lap CSV is to be defensible?* It is a behavioural reading of
SecondMonitor's AMS2 connector (MIT). Struct offsets (`ams2-shm.md`) and units/signs (`ams2-units-and-signs.md`)
are not re-derived here; where they are needed they are quoted only to bind a behaviour to a field.

Every externally checkable claim below carries a URL that was fetched, a quotation from it, a confidence, and — where the
source is silent about *AMS2 in the real world* — what the driver must confirm from an actual recording. Section 10
lists what could not be verified. Nothing here was produced by running AMS2; no AMS2, no SimHub and no Windows
were available for this study.

---

## 0. Bottom line — the six things this study changes in our design

1. AMS2 publishes the Project CARS 2 struct under the name `$pcars2$`, and a mature open-source reader of it
   reads **shared memory only** for AMS2 (its AMS2 UDP class is dead code). Shared memory can therefore carry the whole
   canonical frame; UDP is a cross-check, not a necessity. (C1–C3, §9.5)
2. Lap boundaries must come from the sim's lap counter with a distance-drop fallback; `mCurrentLapDistance` is known to
   be **stale for a few samples after the line**, so distance alone cannot define a boundary. (C21–C24, C29–C30)
3. Pit state is a **native field** (`mPitModes[player]`, 0–5), not something to infer from speed; a stop counts only above 5 s,
   and a drive-through shows as the pit flag clearing without the car ever dropping below 10 km/h. (C31–C34)
4. AMS2 has — per a maintainer comment — a state reporting `mSessionState = 0` while playing/paused (pit-preset save),
   and a pause state during which the session clock must not advance. Both must be **logged**, not silently skipped. (C12–C16)
5. Two columns beyond the canonical list are required for the CSV to be self-explanatory: raw `mGameState` and raw
   `mPitModes[player]`, plus an explicit gap marker. (R5–R7)
6. Do better than SecondMonitor in three specific places: compare `mSequenceNumber` **before and after** the copy
   (parity alone can pass a torn frame), put a timeout on that spin, and read/validate `mVersion` — their AMS2 struct
   declares version 13 while the AMS2-side public header says 14. (§2, §9.1)

---

## 1. Provenance and method (so the reader can re-check everything)

| id | claim | source (fetched) | quotation | confidence |
|----|-------|------------------|-----------|------------|
| P1 | SecondMonitor is MIT-licensed, so its source can be quoted and reused | <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/LICENSE> | `MIT License` / `Copyright (c) 2023 Matus Celko` | high |
| P2 | The repository read is commit `9681a17d2532a08c19459046bcdb15e2c07650c7`, authored 2026-10-12, on `master` | <https://gitlab.com/winzarten/SecondMonitor/-/commit/9681a17d2532a08c19459046bcdb15e2c07650c7> (HTTP 200) | `<title>Appveyor version increased (9681a17d) · Commits · Matus Celko / SecondMonitor · GitLab</title>` and `datetime="2026-10-12T08:45:11Z"` | high |

Method: a shallow clone of the repository was made, then for every file quoted the **same path at the same
commit** was fetched over HTTPS (`/-/raw/<sha>/<path>`) and its SHA-256 compared with the clone. All fifteen fetches returned HTTP 200 and
were byte-identical; the script is in `verify.sh`, the hashes in §11. The URLs in this document are therefore URLs
actually fetched, and they are pinned to a commit, so they cannot drift under the reader.

Reading convention: `file:line` refers to that file at that commit; `gitlab.com/.../-/blob/<sha>/<path>#L<n>` opens the
same lines.

**URL legend.** Every `file:line` or bare `file.cs` citation below resolves through this table to a URL actually
fetched; `gitlab.com/.../-/blob/<sha>/<path>#L<n>` opens the same lines with the lines highlighted.

| short name used in the tables | full path | URL fetched (pinned to the commit) |
|---|---|---|
| `Ams2Connector.cs` | `Connectors/AMS2Connector/Ams2Connector.cs` | <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Connectors/AMS2Connector/Ams2Connector.cs> |
| `Ams2DataConvertor.cs` | `Connectors/AMS2Connector/DataConvertor/Ams2DataConvertor.cs` | <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Connectors/AMS2Connector/DataConvertor/Ams2DataConvertor.cs> |
| `Ams2SharedMemory.cs` | `Connectors/AMS2Connector/SharedMemory/Ams2SharedMemory.cs` | <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Connectors/AMS2Connector/SharedMemory/Ams2SharedMemory.cs> |
| `AMS2SimSetting.cs` | `Connectors/AMS2Connector/AMS2SimSetting.cs` | <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Connectors/AMS2Connector/AMS2SimSetting.cs> |
| `PCars2Connector.cs` | `Connectors/PCars2Connector/PCars2Connector.cs` | <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Connectors/PCars2Connector/PCars2Connector.cs> |
| `DriverTiming.cs` | `Timing/Timing.Common/SessionTiming/Drivers/DriverTiming.cs` | <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Timing/Timing.Common/SessionTiming/Drivers/DriverTiming.cs> |
| `LapInfo.cs` | `Timing/Timing.Common/SessionTiming/Drivers/Lap/LapInfo.cs` | <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Timing/Timing.Common/SessionTiming/Drivers/Lap/LapInfo.cs> |
| `PitStopInfo.cs` | `Timing/Timing.Common/SessionTiming/Drivers/Lap/PitStop/PitStopInfo.cs` | <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Timing/Timing.Common/SessionTiming/Drivers/Lap/PitStop/PitStopInfo.cs> |
| `Ams2TimeTrialFirstLapCondition.cs` | `Timing/Timing.Common/SessionTiming/Drivers/Lap/FinishCondition/Ams2TimeTrialFirstLapCondition.cs` | <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Timing/Timing.Common/SessionTiming/Drivers/Lap/FinishCondition/Ams2TimeTrialFirstLapCondition.cs> |
| `LapInvalidationReasonKind.cs` | `Timing/Timing.Common/SessionTiming/Drivers/Lap/LapInvalidationReasonKind.cs` | <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Timing/Timing.Common/SessionTiming/Drivers/Lap/LapInvalidationReasonKind.cs> |
| `TimingCommonModule.cs` | `Timing/Timing.Common/TimingCommonModule.cs` | <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Timing/Timing.Common/TimingCommonModule.cs> |
| `AbstractGameConnector.cs` | `Foundation/Connectors/AbstractGameConnector.cs` | <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Foundation/Connectors/AbstractGameConnector.cs> |
| `MappedBuffer.cs` | `Foundation/Connectors/SharedMemory/MappedBuffer.cs` | <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Foundation/Connectors/SharedMemory/MappedBuffer.cs> |
| `SimulatorSourceInfo.cs` | `Foundation/DataModel/Snapshot/SimulatorSourceInfo.cs` | <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Foundation/DataModel/Snapshot/SimulatorSourceInfo.cs> |
| `LICENSE` | `LICENSE` | <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/LICENSE> |
| `SharedMemory.h` (CREST2-AMS2) | — (third-party AMS2 project) | <https://raw.githubusercontent.com/viper4gh/CREST2-AMS2/master/SharedMemory.h> |
| commit page | — | <https://gitlab.com/winzarten/SecondMonitor/-/commit/9681a17d2532a08c19459046bcdb15e2c07650c7> |

---

## 2. How the frame is read (this conditions every lap/pit decision)

| id | claim | source | quotation | confidence |
|----|-------|--------|-----------|------------|
| C1 | The AMS2 mapping is opened by the literal name `$pcars2$` — AMS2 publishes the Project CARS 2 section name, not an AMS2-specific one | `Connectors/AMS2Connector/Ams2Connector.cs:22` — <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Connectors/AMS2Connector/Ams2Connector.cs> | `private static readonly string SharedMemoryName = "$pcars2$";` | high |
| C2 | The connector only attaches when a process named `AMS2` or `AMS2AVX` exists | same file `:21` | `private static readonly string[] Ams2Executables = { "AMS2", "AMS2AVX" };` | high |
| C3 | It opens an **existing** mapping (never creates one) and reads a read-only view sized by its own struct | `Foundation/Connectors/SharedMemory/MappedBuffer.cs:31,43` — <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Foundation/Connectors/SharedMemory/MappedBuffer.cs> | `_memoryMappedFile = MemoryMappedFile.OpenExisting(_bufferName);` … `_memoryMappedFile.CreateViewStream(0, _bufferSizeBytes, MemoryMappedFileAccess.Read)` with `_bufferSizeBytes = Marshal.SizeOf(typeof(TMappedBufferT));` | high |
| C4 | On **AMS2** the whole struct is re-read in a spin loop until the sequence number is even; a torn frame is retried by re-copying | `Ams2Connector.cs:143-150` | `do { ams2data = _sharedMemory.GetMappedDataUnSynchronized(); } while (ams2data.mSequenceNumber % 2 != 0);` | high |
| C5 | The game's own header documents that protocol: odd = being written, even = not being touched | <https://raw.githubusercontent.com/viper4gh/CREST2-AMS2/master/SharedMemory.h> (AMS2 fork of the SMS header) | `volatile unsigned int mSequenceNumber; // 0 at the start, incremented at start and end of writing, so odd when Shared Memory is being filled, even when the memory is not being touched` | high |
| C6 | The AMS2-side struct in SecondMonitor carries the identical comment, i.e. the reader was written against that header | `Connectors/AMS2Connector/SharedMemory/Ams2SharedMemory.cs:799` — <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Connectors/AMS2Connector/SharedMemory/Ams2SharedMemory.cs> | `public readonly uint mSequenceNumber; // 0 at the start, incremented at start and end of writing, so odd when Shared Memory is being filled, even when the memory is not being touched` | high |
| C7 | The **pCars2** connector does *no* sequence check at all — AMS2 needed more than Pcars2 here | `Connectors/PCars2Connector/PCars2Connector.cs:152-157` — <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Connectors/PCars2Connector/PCars2Connector.cs> | `private PCars2SharedMemory ReadAllBuffers() { … return _sharedMemory.GetMappedDataUnSynchronized(); }` | high |
| C8 | The poll period is 16 ms (≈62.5 Hz), set once in the base class and not overridden for AMS2 | `Foundation/Connectors/AbstractGameConnector.cs:23` — <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Foundation/Connectors/AbstractGameConnector.cs> | `this.TickTime = 16;` | high |
| C9 | The shared memory is documented to be updated **once per graphics frame**, not at a fixed 60 Hz | CREST2-AMS2 header (C5) | `-The shared memory variables will be updated once per graphics frame.` | high (for the document) |

**Consequence for us (design inference, medium confidence).** C4 checks parity *after* copying the struct. Because the
counter is incremented *twice* per write (C5), a write that begins and ends inside our copy leaves an even number
behind, so a mixed frame can pass the check. The cheap fix is the one the header's wording invites: read
`mSequenceNumber` **before** and **after** the copy and accept only `even && before == after`. Also note the loop in C4
has no timeout: if the game exits mid-write the connector spins forever — our recorder needs an abort/timeout path.
Finally, `mSequenceNumber` doubles as a frame counter: `seq/2` is the number of complete writes since session start,
which is the only honest way to report *how fast AMS2 is actually publishing* (see R10).

**Driver must confirm** (mapped to claims C4, C8–C9): (a) measured publish rate — log `seq` and report `Δseq/2` per second; on a 144 Hz display this
should not be 60; (b) whether the recorder ever observes an odd `seq` for more than one consecutive poll (write in
progress) and how long that lasts; (c) whether the mapping exists before the AMS2 process does (our `OpenExisting`
must tolerate the race that C3's `OpenExisting`-only strategy implies).

---

## 3. Session identity, restarts, and the pause/menu problem

| id | claim | source | quotation | confidence |
|----|-------|--------|-----------|------------|
| C10 | A new session is declared when the raw `mSessionState` **or** the mapped session type changes; the session stopwatch restarts and a `SessionStarted` event is raised | `Ams2Connector.cs:101-106` and `:160-176` | `if (_lastRawAms2SessionType != (Ams2SessionType)rawData.mSessionState \|\| _lastSessionType != dataSet.SessionInfo.SessionType)` … `{ _stopwatch.Restart(); dataSet.SessionInfo.SessionTime = _stopwatch.Elapsed; RaiseSessionStartedEvent(dataSet); }` | high |
| C11 | AMS2 session types are mapped as: Practice/Test/TimeAttack → Practice, Qualify → Qualification, **FormationLap and Race → Race** | `Connectors/AMS2Connector/DataConvertor/Ams2DataConvertor.cs:705-712` — <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Connectors/AMS2Connector/DataConvertor/Ams2DataConvertor.cs> | `Ams2SessionType.SessionFormationLap => SessionType.Race,` / `Ams2SessionType.SessionTimeAttack => SessionType.Practice,` | high |
| C12 | There is a **known bogus state**: session state 0 while playing or paused, which occurs "when saving pit preset during race"; the connector drops those ticks entirely ("otherwise it would trigger a session reset") | `Ams2Connector.cs:91-96` | `// This a state that sometimes occurs when saving pit preset during race` / `// This state is ignored, otherwise it would trigger a session reset` / `if (rawData.mSessionState == 0 && (rawData.mGameState == 2 \|\| rawData.mGameState == 3)) { continue; }` | high for the code; medium for AMS2 still doing this |
| C13 | The same workaround exists verbatim in the pCars2 connector, so it predates AMS2 | `PCars2Connector.cs` (URL legend) | identical comment block and `continue` | high |
| C14 | The game-state numbers in C12 are `2 = GAME_INGAME_PLAYING`, `3 = GAME_INGAME_PAUSED` | `Ams2SharedMemory.cs` enum `GameState` at `:229-250` (URL legend); `SharedMemory.h` has the same order | `GAME_EXITED = 0, GAME_FRONT_END, GAME_INGAME_PLAYING, GAME_INGAME_PAUSED, GAME_INGAME_INMENU_TIME_TICKING, GAME_INGAME_RESTARTING, …` | high |
| C15 | The session clock is a **local stopwatch**, and it runs only while game state is *Playing (2)* or *InMenuTimeTicking (4)*; it is stopped when Paused (3), Restarting (5), Exited, FrontEnd, Replay | `Ams2Connector.cs:80-89` | `if (!_stopwatch.IsRunning && ((GameState)rawData.mGameState == GameState.GameInGamePlaying \|\| (GameState)rawData.mGameState == GameState.GameInGameInMenuTimeTicking)) { _stopwatch.Start(); }` / `if (_stopwatch.IsRunning && ((GameState)rawData.mGameState != GameState.GameInGamePlaying && (GameState)rawData.mGameState != GameState.GameInGameInMenuTimeTicking)) { _stopwatch.Stop(); }` | high |
| C16 | All times SecondMonitor shows are that stopwatch, not the sim's clock | `Ams2Connector.cs:98` | `CreateSimulatorDataSet(ref rawData, TimeSpan.FromMilliseconds(_stopwatch.ElapsedMilliseconds))` | high |
| C17 | A **session restart inside the same session type** is caught a second, independent way: if the sim's completed-lap counter goes *backwards*, all stored laps are thrown away and lap 1 is recreated; it logs `Completed laps disagree` | `Timing/Timing.Common/SessionTiming/Drivers/DriverTiming.cs:1026-1038` — <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Timing/Timing.Common/SessionTiming/Drivers/DriverTiming.cs> | `if (DriverInfo.CompletedLaps > modelInfo.CompletedLaps && !dataSet.SimulatorSourceInfo.HasRewindFunctionality) { … Logger.Info($"Completed laps disagree {modelInfo.DriverSessionId}"); … _lapsInfo.Clear(); CreateFirstLap(dataSet); }` | high |
| C18 | That reset is disabled for sims with rewind, via a capability flag | `Foundation/DataModel/Snapshot/SimulatorSourceInfo.cs:75-77` — <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Foundation/DataModel/Snapshot/SimulatorSourceInfo.cs> | `public bool HasRewindFunctionality { get; set; }` | high |
| C19 | AMS2 does **not** set that flag (so the restart-on-lap-counter-decrease path is live for AMS2); the AMS2 convertor sets only five source-capability values | `Ams2DataConvertor.cs:44-49` | `SimulatorSourceInfo = { HasLapTimeInformation = true, OutLapIsValid = true, InvalidateLapBySector = true, SectorTimingSupport = DataInputSupport.Full, TelemetryInfo = { ContainsSuspensionTravel = true, ContainsSuspensionVelocity = true, ContainsWheelRps = true, IsSuspensionTravelInverted = true } }` | high |
| C20 | The shared session clock is also used to reject a sim lap time that goes backwards by >5 s (rewind guard) | `Timing/Timing.Common/SessionTiming/Drivers/Lap/LapInfo.cs:279` — <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Timing/Timing.Common/SessionTiming/Drivers/Lap/LapInfo.cs> | `if (LapProgressTimeBySimInitialized && newLapProgressTimeBySim + TimeSpan.FromSeconds(5) < CurrentlyValidProgressTime && !dataSet.SimulatorSourceInfo.HasRewindFunctionality)` | high |

**What this means for the CSV.** Three states — *paused*, *restarting*, *in-menu with the clock ticking* — are
distinguishable only from `mGameState`, and SecondMonitor treats them differently on purpose (C15). Two per-frame
columns are therefore not optional for us: the raw `mGameState` and `mSessionState`, even though they are not in the
canonical list; without them a later analysis cannot tell a 40 s gap caused by the pause menu from a 40 s pit stop.
The C12 `continue` also means SecondMonitor's data stream has *holes* whenever saving a pit preset — holes it never
records. Our contract must make gaps explicit instead (R5).

**Driver must confirm** (mapped to claims C12, C15, C17): (a) whether today's AMS2 build still emits `mSessionState = 0` during a pit-preset save, and
for how many frames; (b) what `mGameState` does while the ESC menu is open and while the car sits in the garage —
whether `mSequenceNumber` still advances in each; (c) on "restart session", whether `mGameState` passes through 5
(`GAME_INGAME_RESTARTING`) and whether `mLapsCompleted` really drops back to 0; (d) whether a restart ever occurs with
the lap counter unchanged (restart on lap 1 → no decrease → C17 cannot fire).

---

## 4. Lap boundaries: what actually closes a lap

| id | claim | source | quotation | confidence |
|----|-------|--------|-----------|------------|
| C21 | The lap counter per car comes from `mParticipantInfo[i].mLapsCompleted`, and lap distance from `mCurrentLapDistance` (metres) | `Ams2DataConvertor.cs:655, 671-672` | `CompletedLaps = (int)pcVehicleInfo.mLapsCompleted,` … `driverInfo.LapDistance = pcVehicleInfo.mCurrentLapDistance;` / `driverInfo.TotalDistance = (pcVehicleInfo.mLapsCompleted * ams2data.mTrackLength) + driverInfo.LapDistance;` | high |
| C22 | Field meanings: `mLapsCompleted` is `unsigned int [RANGE = 0->...]`, `mCurrentLapDistance` is `float [UNITS = Metres]`, `mTrackLength` is `float [UNITS = Metres]` | CREST2-AMS2 header (C5) | `unsigned int mLapsCompleted; // [ RANGE = 0->... ]   [ UNSET = 0 ]` / `float mCurrentLapDistance; // [ UNITS = Metres ]   [ RANGE = 0.0f->... ]` / `float mTrackLength; // [ UNITS = Metres ]   [ RANGE = 0.0f->... ]` | high |
| C23 | Primary lap end: the sim's own lap counter, because AMS2 has lap-time information | `DriverTiming.cs:463-467` | `// Use completed laps indication to end lap, when we use the sim provided lap times. …` / `if (dataSet.SimulatorSourceInfo.HasLapTimeInformation && (currentLap.LapNumber < DriverInfo.CompletedLaps + 1)) { currentLap.LapCompletionMethod = LapCompletionMethod.ByLapNumber; return true; }` | high |
| C24 | Fallback lap end: a backwards jump of more than **90 % of the track length** between two polls | `DriverTiming.cs:476-480` | `if ((!dataSet.SimulatorSourceInfo.HasLapTimeInformation \|\| dataSet.SimulatorSourceInfo.SimNotReportingEndOfOutLapCorrectly) && (DriverInfo.LapDistance - _previousTickLapDistance < sessionInfo.TrackInfo.LayoutLength.InMeters * -0.90)) { currentLap.LapCompletionMethod = LapCompletionMethod.ByCrossingTheLine; return true; }` | high |
| C25 | Out-laps in non-race sessions get their own line-crossing rule (a pit lap ends when the line is crossed) | `DriverTiming.cs:469-475` | `// Crossed line at out lap` / `if (dataSet.SessionInfo.SessionType != SessionType.Race && currentLap.IsPitLap && (DriverInfo.LapDistance - _previousTickLapDistance < … * -0.90))` | high |
| C26 | AMS2 has one bespoke finish condition, for the first lap of a **time trial**: distance goes from 0 to >0 while the lap is invalidated as "first lap" | `Timing/Timing.Common/SessionTiming/Drivers/Lap/FinishCondition/Ams2TimeTrialFirstLapCondition.cs` — <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Timing/Timing.Common/SessionTiming/Drivers/Lap/FinishCondition/Ams2TimeTrialFirstLapCondition.cs> | `// AMS 2, crossing line at the first lap at time trial` / `if (dataSet.SessionInfo.SessionType == SessionType.Practice && dataSet.SessionInfo.SessionLengthType == SessionLengthType.Na && driverTiming.DriverInfo.LapDistance > 0 && driverTiming.PreviousLapDistance == 0 && lapInfo.Driver.CurrentLap.LapInvalidationReasonKind == LapInvalidationReasonKind.InvalidatedFirstLap)` | high |
| C27 | Only that one condition is registered, so all other completion logic is the generic path | `Timing/Timing.Common/TimingCommonModule.cs:34` — <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Timing/Timing.Common/TimingCommonModule.cs> | `Bind<ILapFinishCondition>().To<Ams2TimeTrialFirstLapCondition>();` | high |
| C28 | The incompleteness of the sequence is acknowledged: the code lets the lap number settle for 5 s after lap creation | `LapInfo.cs:215-219` | `// Let 5 seconds for the source data noise, when lap count might not be properly updated at instance creation` / `if (LapProgressTimeByTiming.TotalSeconds < 5 && LapNumber != driverInfo.CompletedLaps + 1) { LapNumber = driverInfo.CompletedLaps + 1; }` | high |
| C29 | At the line, `mCurrentLapDistance` is known to be **stale from the previous lap** for a few ticks; the app waits until it is below 90 % of the layout before it starts accumulating completed distance | `LapInfo.cs:231-235` | `// driverInfo.TraveledDistance might still hold value from previous lap at this point, so wait until it is reasonably small before starting to compute complete distance.` / `// Allow 90% of layout length, as some AC tracks have pit exit before the lap end.` / `if (double.IsNaN(CompletedDistance) && driverInfo.LapDistance < … * 0.9)` | high |
| C30 | Completed distance is then monotone max, never decreasing | `LapInfo.cs:243-246` | `if (CompletedDistance <= driverInfo.LapDistance) { CompletedDistance = driverInfo.LapDistance; }` | high |

C29 is the single most useful line in the repository for us: it is a statement by a maintainer with years of
multi-sim data that **lap distance is not trustworthy for a few samples around the start/finish line**. Our
`lap_dist_m` column inherits that defect; the lap-file contract has to make the boundary explicit rather than let the
reader infer it from a distance discontinuity.

**Driver must confirm** (mapped to claims C21–C23, C29): (a) is `mCurrentLapDistance` ever negative before the first crossing of the line (header says
range starts at 0)? (b) on Nordschleife, what is `mTrackLength` exactly, and is the max observed lap distance ≈
`mTrackLength`; (c) how many samples after the line the distance still carries the previous value (C29) — a histogram of
`lap_dist_m[n] - lap_dist_m[n-1]` over 20 laps answers it; (d) does the lap counter increment before or after the
distance resets.

---

## 5. Pit lane, pit stops, out-laps, in-laps

| id | claim | source | quotation | confidence |
|----|-------|--------|-----------|------------|
| C31 | "In pits" is taken **only** from the sim's per-car pit mode, not from speed or position | `Ams2DataConvertor.cs:653-659` | `new DriverInfo { …, InPits = ams2data.mPitModes[vehicleIndex] != 0 };` | high |
| C32 | Pit mode encoding: 0 none, 1 driving into pits, 2 in pit, 3 driving out of pits, 4 in garage, 5 driving out of garage; the per-car array is `mPitModes[]`, the player-only scalar is `mPitMode` | `Ams2SharedMemory.cs:340-357` (enum `PitMode`); `SharedMemory.h` (URL legend) has the identical enum | `PIT_MODE_NONE = 0, PIT_MODE_DRIVING_INTO_PITS, PIT_MODE_IN_PIT, PIT_MODE_DRIVING_OUT_OF_PITS, PIT_MODE_IN_GARAGE, PIT_MODE_DRIVING_OUT_OF_GARAGE,` | high |
| C33 | A pit stop is a four-phase machine: Entry → InPits when speed < 10 km/h → Exit when speed > 20 km/h for > 2 s → Completed when the pit flag clears | `Timing/Timing.Common/SessionTiming/Drivers/Lap/PitStop/PitStopInfo.cs:116-155` — <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046b15e2c07650c7/Timing/Timing.Common/SessionTiming/Drivers/Lap/PitStop/PitStopInfo.cs> | `if (Phase == PitPhase.Entry && Driver.DriverInfo.Speed.InKph < 10) { Phase = PitPhase.InPits; …}` / `if (Phase == PitPhase.InPits && Driver.DriverInfo.Speed.InKph > 20 && (set.SessionInfo.SessionTime - PitStopStart).TotalSeconds > 2)` / `if (!Driver.DriverInfo.InPits) { ExitLap = Driver.CurrentLap; WasDriveThrough = Phase == PitPhase.Entry; Phase = PitPhase.Completed; …}` | high |
| C34 | A "stop" shorter than 5 s is not counted as a pit stop; a drive-through is defined as the pit flag clearing while still in Entry (never slowed to <10 km/h) | `PitStopInfo.cs:111-114` and `:147-153` | `return EntryLap != null && ExitLap != null && PitStopDuration.TotalSeconds > 5;` / `WasDriveThrough = Phase == PitPhase.Entry;` | high |
| C35 | Every tick spent in the pit flag makes the whole lap a "pit lap" | `LapInfo.cs:201` | `IsPitLap \|= driverInfo.InPits;` | high |
| C36 | A lap is invalidated for being in the pits **only** in non-race sessions, and only when lap timing is absent or it is the first lap | `DriverTiming.cs:532-535` and `:1071-1080` | `if (InPits && ShouldPitLapBeInvalid(dataSet)) { CurrentLap.InvalidateLap(LapInvalidationReasonKind.DriverInPits); }` … `if (!CurrentLap.Valid \|\| dataSet.SessionInfo.SessionType == SessionType.Race) { return false; } return !dataSet.SimulatorSourceInfo.HasLapTimeInformation \|\| _lapsInfo.Count <= 1;` | high |
| C37 | Pit laps are excluded when computing average pace, alongside safety-car laps and invalid laps | `DriverTiming.cs:787` | `.Where(x => x.Completed && !x.IsPitLap & !x.IsSafetyCarLap && (x.Valid \|\| Session.RetrieveAlsoInvalidLaps))` | high |
| C38 | Fuel added and tyres changed during a stop are **inferred by comparing snapshots** at pit start and pit end (fuel increased; wear decreased or compound/set name changed) | `PitStopInfo.cs:175-205` | `if (…FuelRemaining > …FuelRemaining) { AfterStopFuel = …; FuelTaken = Volume.FromLiters(…); }` / `IsFrontTyresChanged = …ActualWear < …ActualWear \|\| …TyreVisualType != … \|\| …TyreCompoundWithSet != …` | high |
| C39 | The pit window (mandatory-stop races) is derived from `mEnforcedPitStopLap` and session length, and in the timed case from `mSessionDuration` | `Ams2DataConvertor.cs:184-230` | `if (ams2data.mEnforcedPitStopLap <= 0 \|\| simData.SessionInfo.SessionType != SessionType.Race) { return; }` … `TimeSpan sessionDuration = TimeSpan.FromSeconds(ams2data.mSessionDuration);` | high for the code |

C39 exposes a **unit conflict worth flagging to `ams2-units-and-signs.md`**: SecondMonitor treats `mSessionDuration` as
seconds, while the AMS2 header says minutes (`float mSessionDuration; // [ UNITS = minutes ]`). One recording of a timed
session distinguishes them (≈20 vs ≈1200 for a 20-minute race). Confidence that the conflict exists: high; confidence
about which side is right: none.

**Driver must confirm** (mapped to claims C31–C32, C39): (a) does `mPitModes[player]` go non-zero *before* the pit-lane speed limit applies (i.e. at the
pit entry line), and does it clear before or after the pit exit line; (b) do AI cars also carry non-zero `mPitModes`;
(c) at Nordschleife specifically — one of the longest pit lanes in the sim — how many seconds does the pit mode stay
non-zero, and does the pit-lane distance push `mCurrentLapDistance` past `mTrackLength`; (d) does `mPitModes` ever read
non-zero for a car being *towed*/reset.

---

## 6. Lap validity: what makes a lap "invalid", and what makes it "not a lap"

| id | claim | source | quotation | confidence |
|----|-------|--------|-----------|------------|
| C40 | The sim's own invalidity flag is `mLapsInvalidated[i]`, a per-participant boolean array | `Ams2DataConvertor.cs:564`; header | `driverInfo.CurrentLapValid = ams2data.mLapsInvalidated[i] == 0;` / `bool mLapsInvalidated[STORED_PARTICIPANTS_MAX]; // [ UNITS = boolean for all participants ]` | high |
| C41 | That flag becomes `InvalidBySim` on the lap | `DriverTiming.cs:530` (in `UpdateCurrentLap`) | `CurrentLap.InvalidBySim = !DriverInfo.CurrentLapValid;` | high |
| C42 | AMS2 is treated as a sim whose out-lap validity *cannot* be trusted to signal the end of an out-lap, and whose validity is hard to establish — hence a sector-based fallback flag | `SimulatorSourceInfo.cs:36-43` | `// Some sims, like AC do not report out lap as invalid` … `public bool OutLapIsValid { get; set; }` … `// For some sims (i.e. AMS) it is difficult tu check if lap is valid. One of the methods to look if the sectors were updated. This flag allows this behavior.` … `public bool InvalidateLapBySector { get; set; }` | high (comment text); the comment says **AMS**, not AMS2 — see §10 |
| C43 | Because AMS2 sets `OutLapIsValid = true`, the validity-change heuristics for closing out-laps are switched off for us by construction | `DriverTiming.cs:483-500` (all three branches begin `if (dataSet.SimulatorSourceInfo.HasLapTimeInformation && !dataSet.SimulatorSourceInfo.OutLapIsValid …`) | `if (dataSet.SimulatorSourceInfo.HasLapTimeInformation && !dataSet.SimulatorSourceInfo.OutLapIsValid && !currentLap.Valid && …)` | high |
| C44 | A lap is invalidated if less than 80 % of the layout was covered | `LapInfo.cs:173-176` | `if (CompletedDistance < dataSet.SessionInfo.TrackInfo.LayoutLength.InMeters * 0.8) { InvalidateLap(LapInvalidationReasonKind.CompletedDistanceLessThanLapThreshold); }` | high |
| C45 | A completed lap is **discarded** (not stored) if it is "insane": under 75 % distance or under 10 s | `LapInfo.cs:467-477` + `DriverTiming.cs:597-600` | `// Lap data is sane if we completed at least 75% of the track and the lap hes run for more than 10 seconds` / `return CompletedDistance > … * 0.75 && LapProgressTimeByTiming > TimeSpan.FromSeconds(10);` / `private bool ShouldLapBeDiscarded(ILapInfo lap, SimulatorDataSet dataSet) { return !lap.IsLapDataSane(dataSet); }` | high |
| C46 | Invalidity has a reason code, and there are ten of them | `LapInvalidationReasonKind.cs` — <https://gitlab.com/winzarten/SecondMonitor/-/raw/9681a17d2532a08c19459046bcdb15e2c07650c7/Timing/Timing.Common/SessionTiming/Drivers/Lap/LapInvalidationReasonKind.cs> | `None, NoValidLapTime, CompletedDistanceLessThanLapThreshold, NotAllSectorHaveTime, SanityMaxSpeedViolated, InvalidatedBySectorTime, InvalidatedFirstLap, DriverDnf, DriverInPits, InvalidatedBySim` | high |
| C47 | If the sim reports a lap time of zero the lap is invalidated | `LapInfo.cs:168-171` | `if (LapTime == TimeSpan.Zero) { InvalidateLap(LapInvalidationReasonKind.NoValidLapTime); }` | high |

The lesson for `lap_valid`: SecondMonitor never reduces validity to one boolean — it keeps a *reason*. Our canonical
column allows only 0/1, so the reason has to live in a separate column or in the lap-file header, otherwise the CSV
throws away the one thing that makes a rejected lap debuggable.

**Driver must confirm** (mapped to claims C40, C42–C43): (a) does `mLapsInvalidated[player]` go true on the frame you exceed track limits, and does it
clear at the line; (b) is it true on an out-lap from a standing start (C42/C43 imply SecondMonitor does not rely on it);
(c) does it latch (stay true for the rest of the lap) or oscillate back to false.

---

## 7. Distilled requirements for the recorder (proposed normative wording)

These are the contract clauses this study would defend, each traceable to the evidence above. The wording is a
proposal; the file-format study (`ams2-lap-file-stress-test.md`) owns the final text, and this section is meant as input to it.

- **R1 — coherence.** *A row is emitted only from a read whose `mSequenceNumber` was even before and after the copy and
  equal in both; otherwise the sample is dropped and counted in the session header as `torn_frames`.* (C4–C6, §2)
- **R2 — one clock.** *`t_s` is measured from a monotonic clock sampled immediately after the shared-memory copy and is
  monotonic non-decreasing within a file. `t_s` is not derived from any in-game clock.* (C15–C16, C20)
- **R3 — lap identity.** *A lap file is keyed by `(session_id, lap_number)` with `lap_number = mLapsCompleted + 1`
  taken at the lap's first accepted row, and is only written if the sim's lap counter advanced exactly once inside it.*
  (C21–C23)
- **R4 — restart.** *If `mLapsCompleted` decreases between consecutive accepted frames, or `mSessionState` changes, or
  the mapped session type changes, the open lap is closed as `lap_valid = 0`, `end_reason = session_restart`, and a new
  session record is opened.* (C10, C17–C19)
- **R5 — gaps.** *Any inter-sample gap exceeding 100 ms, and every interval in which `mGameState` was not 2 or 4, is
  recorded as a labelled discontinuity; no row is interpolated across it.* (C12, C15)
- **R6 — pit lane.** *The pit state is taken from the raw `mPitModes[player]` per row and never inferred from speed alone; a
  speed threshold may only subdivide the InPits phase (speed < 10 km/h → "stopped", speed > 20 km/h for > 2 s →
  "leaving").* (C31–C34)
- **R7 — pit/out/in laps.** *A lap in which any accepted row had `mPitModes[player] != 0` is tagged `lap_kind ∈
  {out, in, pit}` and is excluded from comparable-lap statistics while still being recorded in full.* (C25, C35–C37)
- **R8 — validity.** *`lap_valid = 1` only if `mLapsInvalidated[player]` was 0 on every accepted row of the lap, the
  completed distance reached ≥ 0.8 × `mTrackLength`, and the lap lasted > 10 s; otherwise 0 plus a reason code from a
  closed list.* (C40–C46)
- **R9 — distance.** *`lap_dist_m` is `mCurrentLapDistance` verbatim (metres). Within a lap it must increase
  monotonically except for a −0.5 m tolerance; a drop of more than 0.5 × `mTrackLength` closes the lap; a drop of more
  than 0.9 × `mTrackLength` is a line crossing and is treated as a lap boundary even when the lap counter has not yet
  moved.* (C22, C24, C29–C30)
- **R10 — rate.** *The session header records the observed publish rate as `(Δ mSequenceNumber)/2` per second, and the
  recorder's own sample rate separately. "~60 Hz" is the recorder's target, never a claim about the game.* (C4, C8–C9)
- **R11 — header fields.** *The lap-file header records at least: `mVersion`, `mBuildVersionNumber`, `mTrackLength`,
  `mSessionState`, session length type (`mLapsInEvent` / `mSessionDuration`), AMS2 build, recorder version, and the
  torn/gap counters.* (§10 explains why `mVersion` matters even though SecondMonitor ignores it.)

---

## 8. Canonical columns touched by this study

Only the columns whose *provenance or validity semantics* this study decides. The full column map is in `ams2-shm.md`
and `ams2-units-and-signs.md`; "n/a" here means "not decided by this study", not "not provided by AMS2".

| canonical column | what this study establishes | source |
|---|---|---|
| `t_s` | Not a game value: a local monotonic clock; SecondMonitor's equivalent is a stopwatch that is paused outside game states 2 and 4 | C15–C16, C20 |
| `lap_dist_m` | `mParticipantInfo[player].mCurrentLapDistance`, metres; stale for a few samples after the line; monotone within a lap | C21–C22, C29–C30 |
| `lap_valid` | `mLapsInvalidated[player] == 0` **and** ≥80 % distance **and** >10 s; a lone boolean loses the reason | C40–C46 |
| pit state (not a canonical column — must be added) | `mPitModes[player]` (0–5); needed to classify out/in/pit laps | C31–C37 |
| `fuel_l` | Derived: `mFuelLevel` (0–1) × `mFuelCapacity` (litres) — SecondMonitor multiplies | `Ams2DataConvertor.cs:511` `FuelRemaining = Volume.FromLiters(data.mFuelLevel * data.mFuelCapacity);` |
| `wheel_rps_*` | `mTyreRPS` is documented as revolutions per second; SecondMonitor negates it on the way in | header C5 (`[ UNITS = Revolutions per second ]`) and `Ams2DataConvertor.cs:454` `…FrontLeft.Rps = data.mTyreRPS[(int)WheelIndex.TyreFrontLeft] * -1;` |
| `gear` | `mGear`: −1 reverse, 0 neutral; SecondMonitor maps 0→"N", −1→"R", and **−2→empty** | `Ams2DataConvertor.cs:130-145` (`case -2: simData.PlayerInfo.CarInfo.CurrentGear = string.Empty;`) |
| `max_rpm`, `rpm` | `mRpm`, `mMaxRPM` (revolutions per minute) | header C5 |
| everything else | n/a for this study (see `ams2-shm.md` and `ams2-units-and-signs.md`) | — |

Two of these rows are warnings rather than mappings: `mTyreRPS` arrives **negative** relative to forward motion unless
you negate it (a sign question for `ams2-units-and-signs.md` to settle), and `mGear` has an undocumented third value (−2) that must
become an **empty cell, not `0`**, or a neutral reading will be indistinguishable from an unknown one — which the canonical
spec's "a missing value is empty, never zero" rule is there to prevent.

---

## 9. Where SecondMonitor is silent, and we cannot be

Honest list of gaps in the evidence, i.e. places where copying SecondMonitor would not be enough:

1. **No `mVersion` check.** The AMS2 struct declares `public const int SHARED_MEMORY_VERSION = 13;` but a
   repository-wide search for `mVersion` returns only struct declarations and marshalling attributes — nothing reads or
   validates the value the game wrote. The reader trusts its own layout. Meanwhile the AMS2-side public header
   says `SHARED_MEMORY_VERSION = 14`. A reader that never validates cannot notice a game update moving fields.
   *(For us: log `mVersion` and refuse/mark frames whose version is not the one we built for.)*
2. **No gap marking** on the pit-preset `continue` (C12) — frames simply disappear.
3. **No timeout** on the odd-sequence spin (C4) — a game that dies mid-write can hang the reader.
4. **Restart detection requires the lap counter to decrease** (C17); a restart while the counter is already 0 is
   invisible to it.
5. **The AMS2 UDP receiver is dead code**: `Ams2UdpReceiver` exists but is never instantiated in the AMS2 connector
   (only `Connectors/PCars2Connector` uses the UDP path, for `sRideHeight` and the per-zone tyre temperatures). So
   SecondMonitor's AMS2 support is shared-memory only — good news for us: shm is sufficient for the canonical frames.
6. **AMS2 is pooled with pCars2 for capability flags** (C19, C43), even though the AMS2 header has AMS2-only fields.

---

## 10. What could NOT be verified

- **Any behaviour of AMS2 itself.** No game, no Windows, no SimHub were available. Everything above about the game is read out of
  source code, headers and maintainer comments, not observed.
- **The pit-preset state (C12) still happens in current AMS2.** The only evidence is a code comment of unknown age.
- **Whether AMS2 updates the shm while paused or in the menu.** C15/C9 imply the game keeps publishing in paused state
  (otherwise the stopwatch logic would be pointless) but nothing states it.
- **`mSessionDuration` units.** SecondMonitor uses seconds; the AMS2 header says minutes. One recording settles it
  (≈20 vs ≈1200); it could not be settled here.
- **The version disagreement 13 vs 14.** Whether SecondMonitor's struct lags AMS2's current layout, and whether AMS2
  actually writes 13 or 14 into `mVersion`, cannot be settled without the running game. Neither is assumed.
- **Exact struct size as the game sees it.** The fetched AMS2 header, compiled with gcc (x86-64), gives
  `sizeof(SharedMemory) = 20700`, `sizeof(ParticipantInfo) = 100`, with `mSequenceNumber` at 7320, `mPitModes` at 9776,
  `mLapsInvalidated` at 9456, `mSessionDuration` at 20576 (see `shm_probe.c`). That is the *header's* layout under one
  compiler, not a measurement of the game, and not a statement about SecondMonitor's C# marshalling.
- **Nordschleife specifics**: `mTrackLength` for the 24 h layout, number of samples per lap, pit-lane length in metres,
  whether the pit exit is before the start/finish line — none of it observed.
- **The `InvalidateLapBySector` comment names "AMS"**, the predecessor title, not "AMS2" (C42). It is not assumed that the
  statement transfers; it is only suggestive.
- **SecondMonitor's own correctness.** That a mature app does something is evidence of a workaround, not proof it is
  right; several of its heuristics (90 %, 80 %, 75 %, 10 s, 5 s, 2 s, 10/20 km/h) are uncalibrated for a 20.8 km lap.

---

## 11. Reproduction

```
# clone (shallow, no blobs first) and pin the commit
git clone --depth 1 --filter=blob:none --no-checkout https://gitlab.com/winzarten/SecondMonitor.git sm
cd sm && git sparse-checkout init --cone && git sparse-checkout set Connectors/AMS2Connector Connectors/PCars2Connector \
  Timing Foundation/Connectors Foundation/DataModel && git checkout HEAD
git log -1 --format='%H %ad' --date=iso   # 9681a17d2532a08c19459046bcdb15e2c07650c7 2026-10-12

# every quoted file, fetched at that commit, compared with the clone (all HTTP 200, all identical)
H=9681a17d2532a08c19459046bcdb15e2c07650c7
for f in Connectors/AMS2Connector/Ams2Connector.cs ... ; do
  curl -s -o .scratch/x "https://gitlab.com/winzarten/SecondMonitor/-/raw/$H/$f"
  cmp .scratch/x "$f" && echo "identical: $f"
done

# struct layout of the AMS2 header (compiler layout of the header, NOT the game)
curl -sO https://raw.githubusercontent.com/viper4gh/CREST2-AMS2/master/SharedMemory.h
gcc -o shm_probe shm_probe.c && ./shm_probe     # sizeof(SharedMemory) = 20700
```

SHA-256 (first 16 hex) of each file as fetched, equal to the clone:

| file | sha256[:16] |
|---|---|
| `Connectors/AMS2Connector/Ams2Connector.cs` | `ef3359cb575ff49a` |
| `Connectors/AMS2Connector/DataConvertor/Ams2DataConvertor.cs` | `7879f34076931fca` |
| `Connectors/AMS2Connector/SharedMemory/Ams2SharedMemory.cs` | `1ed3b2ae37b0831c` |
| `Connectors/PCars2Connector/PCars2Connector.cs` | `9ecee472bb239bf7` |
| `Timing/Timing.Common/SessionTiming/Drivers/DriverTiming.cs` | `6d92194a1888c12b` |
| `Timing/Timing.Common/SessionTiming/Drivers/Lap/LapInfo.cs` | `073ebaf7e045d9a6` |
| `Timing/Timing.Common/SessionTiming/Drivers/Lap/PitStop/PitStopInfo.cs` | `3caa911807b859ba` |
| `Foundation/Connectors/AbstractGameConnector.cs` | `d3804bc8fd4bf7f6` |
| `Foundation/Connectors/SharedMemory/MappedBuffer.cs` | `3d4b1215494e26ab` |
| `Connectors/AMS2Connector/AMS2SimSetting.cs` | `d7c0047cc4d8d42f` |
| `Timing/.../Lap/FinishCondition/Ams2TimeTrialFirstLapCondition.cs` | `ad70ae7b1e7e2229` |
| `Timing/.../Lap/LapInvalidationReasonKind.cs` | `653965b1b714f588` |
| `Timing/Timing.Common/TimingCommonModule.cs` | `502cf5c46ce1401a` |
| `Foundation/DataModel/Snapshot/SimulatorSourceInfo.cs` | `cda61e6f8ede4cec` |
| `LICENSE` | `fc05084e6a99ae13` |
| `SharedMemory.h` (CREST2-AMS2) | `f7a41cfa0cdad9fc` (full: `f7a41cfa0cdad9fc9dfcc19f013ba59ed8f35a5930773e6dd26b604c986914db`) |

`./verify.sh` re-runs the whole thing; on 2026-11-28 it printed `200 identical` for all 15 files and the probe below.
