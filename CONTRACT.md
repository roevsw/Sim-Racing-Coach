# Sim Coach — CONTRACT

Version **1.9** · lap-file **format_version 1**

This file is normative: every module is written against it. A change
is a version bump in §14 plus an entry in `CHANGELOG.md`. `core/contract.py` is the executable form
of this document. If the two disagree, this document is right and `core/contract.py` is the bug.

---

## Contents

1. Scope and the one rule
2. Lap-file format v1 (frozen)
3. Frames, rows, channels
4. Source adapter interface
5. Recorder, replayer, synthetic source
6. Laps and the track model
7. Analysis results
8. Coach tips
9. Ideal line and shift points
10. Local HTTP and WebSocket API
11. SimHub bridge wire format (reserved for v0.2)
12. Modules, folders, imports
13. Missing data and failure rules
14. Versioning
15. First-recording checks the driver confirms
16. AMS2 native source — binding rules (1.1)
A. Canonical columns
B. Resolutions of ambiguities in the specification
C. Conditions (1.3)
B. Resolutions of ambiguities in the specification

---

## 1. Scope and the one rule

**Below the source adapter, nothing knows what game it is reading.** An adapter turns whatever a game
exposes into the frame of §3. Laps, analysis, coach, ideal line, UI and overlay work only on frames
and lap files. Adding a game is adding an adapter — never a branch inside the analysis.

Two consequences that shape all the code:

- **Everything works from a recorded session with no game running.** Replay is not a test fixture
  bolted on the side: it implements the same interface as live, 1x / 4x / max speed, and it is how
  every feature is developed and accepted. A feature that needs a live game cannot be accepted.
- **An unknown is a check, not a guess.** Where an axis, a sign or a unit is not established by a
  source, the adapter keeps a setting and §15 prints what the driver must confirm from a recording.

## 2. Lap-file format v1 (frozen)

Copied unchanged from the project specification, section 12. Nothing in this section may change without
`format_version` 2.

**Folders.** One folder per session: `sessions/<YYYY-MM-DD_HHMM>_<game>_<track>_<car>/` containing:

- `session.json` — metadata (below)
- `raw.csv.gz` — every frame, same columns as below plus `lap`
- `laps/lap_001.csv`, `laps/lap_002.csv`, … — one file per lap, out-laps and invalid laps included
  but flagged

**`session.json` fields:** `track`, `layout`, `car`, `car_class`, `date_utc`, `game` ("AMS2", "ACE",
"LMU", …), `source` ("simhub" or "native"), `sample_hz`, `track_length_m`, `format_version` (1), and a
`laps` list with `number`, `time_s`, `sector_times_s`, `valid`, `type` (out, timed, in, link).
`lap_length_m` is optional: how far a **timed lap** runs on a layout whose finish is not its start (§6).
A drive without it has laps as long as `track_length_m`.

**`driver.json`** (optional, beside `session.json`): `{"v": 1, "driver": "Name"}` says whose drive it is
(`core.driver`). Without it the drive is the owner's. Laps are compared within one driver, as within one car,
track and layout. It is not part of `format_version`, and no stored record is keyed on it.

**Lap CSV columns** (header row, comma separator, decimal point, UTF-8, ~60 rows per second):

| Column | Unit | Notes |
| --- | --- | --- |
| `t_s` | s | Time since the lap started |
| `lap_dist_m` | m | Distance from the start line, 0 to track length |
| `x_m`, `y_m`, `z_m` | m | World position from the game; track map uses x and z, y is height (confirm on first recording) |
| `speed_kmh` | km/h | |
| `throttle`, `brake`, `clutch` | 0–1 | Driver inputs after the game's pedal mapping |
| `steering` | −1 to 1 | Sign for left/right confirmed on first recording |
| `gear` | integer | −1 reverse, 0 neutral |
| `rpm`, `max_rpm` | rpm | |
| `lat_g`, `long_g` | g | Local acceleration ÷ 9.81 |
| `yaw_rate_dps` | deg/s | From angular velocity |
| `wheel_rps_fl` … `wheel_rps_rr` | rad/s (measured; the AMS2 field is documented as rev/s) | Four columns; with speed, detects lock-up and wheelspin. `speed / wheel_rps` is the tyre radius in metres — 0.316 m median on the 2026-11-29 AMS2 recording, which is what settles the unit (rev/s would imply 5 cm). Use ratios between wheels for slip detection, never an assumed radius. |
| `tyre_temp_fl_c` … `tyre_temp_rr_c` | °C | Four columns, surface temperature |
| `tyre_temp_fl_in_c`, `_mid_c`, `_out_c` … | °C | Twelve columns, inner/middle/outer per tyre; empty if the game does not provide them |
| `tyre_wear_fl` … `tyre_wear_rr` | 0–1 | Four columns; empty if not provided |
| `fuel_l` | L | Fuel level × tank capacity |
| `lap_valid` | 0/1 | 0 once the game invalidates the lap |

**Rules:** no column is ever removed or renamed without a new `format_version`; a value the game or
source does not provide is left **empty, not zero**; new columns go at the end. Every module must skip
what it cannot compute instead of failing.

## 3. Frames, rows, channels

A **frame** is one sample in flight. A **row** is one frame as it lands on disk. They are the same
data; the frame is what the source produces, the row is what the CSV stores.

```python
Frame(t_s: float, values: dict[str, float | int | None], lap: int | None)
```

`values` holds canonical channels only (Appendix A, everything except `t_s`). A channel the source
does not provide is **absent or `None`** — never `0`, never `0.0`, never `false`. Zero is a
measurement; empty is a fact about the game.

Three states a channel can be in, and they are not the same thing:

| State | Meaning | On disk | In pandas |
| --- | --- | --- | --- |
| present | the source delivered a value this frame | number | float |
| missing | the source does not provide this channel at all | empty cell | NaN |
| gap | the source provides it but dropped this sample | empty cell | NaN |

**Channel map.** A session folder may contain `channels.json` (resolution R2), written by the
recorder:

```json
{"game": "AMS2", "source": "native", "sample_hz": 60.0,
 "distance_source": "game",
 "channels": {"speed_kmh": true, "x_m": true, "tyre_temp_fl_in_c": false, "...": true}}
```

Absent file ⇒ every module derives the same map by scanning the laps once and treating a column that
is empty in every row as missing. Both routes must give the same answer for the same session; a test
asserts it.

## 4. Source adapter interface

Every source — native AMS2, SimHub bridge, replay, synthetic — implements one protocol.

```python
class SourceAdapter(Protocol):
    source_id: str                      # "native_ams2" | "simhub" | "replay" | "synthetic"
    def open(self, cfg: AdapterConfig) -> None: ...
    def close(self) -> None: ...
    def read(self) -> list[Frame]: ...          # frames since the previous call; [] is normal
    def status(self) -> SourceStatus: ...
    def channels(self) -> dict[str, bool]: ...  # best knowledge; may improve after first frames
```

`SourceStatus`: `connected`, `game`, `track`, `layout`, `car`, `car_class`, `paused`, `in_pit`,
`session_type`, `lap` (the game's lap counter or `None`), `sample_hz_measured`, `frames_total`,
`last_frame_mono`, `error` (short string or `None`), `message` (human-readable or `None`).

Rules, all of them testable:

- **A1 — `read()` never raises for a game condition.** Game closed, still loading, paused, in a menu,
  in the pit lane, session restarted, game switched: return `[]`, set `status()`, keep running. It
  raises only for programming errors (bad config, unmapped struct).
- **A2 — frames are emitted only while the car is on track and the sim is unpaused.** `t_s` is
  wall-monotonic session time, so a gap is visible as a jump in `t_s` and is not an error. Do not
  emit filler rows to smooth over a gap.
- **A3 — units and signs are converted once, in the adapter.** Nothing downstream ever converts
  units. Everything downstream may rely on Appendix A.
- **A4 — `status()` is cheap** (no game call, no I/O) and is safe to call at 10 Hz from the server.
- **A5 — auto-detection order:** the source chosen in settings; otherwise native AMS2 if the
  `$pcars2$` mapping exists; otherwise SimHub if a bridge heartbeat arrives within 2 s; otherwise
  replay if a session path was given. Detection is reported in `status()`; it is never silent.
- **A6 — an adapter that cannot find its game opens successfully** with `connected=False` and retries
  in the background every second. `start.bat` must never fail because the game was not running yet.
- **A7 — reconnection is the same code path as first connection.** No special-casing.
- **A10 — an adapter declares what it did.** `provenance()` returns the conversions it applied
  (`distance_source`, `wheel_rps_unit`, `gravity_m_s2`, `steering_sign_applied`, `lap_validity`).
  The recorder copies that into `channels.json`; it never assumes a value for an adapter it does not
  know. An adapter that returns nothing is recorded as `"unknown"`.
- **A9 — zero setup.** The app never asks for the car, the class, the track or the layout. It reads
  them from the source (AMS2: `mCarName`, `mCarClassName`, `mTrackLocation`, `mTrackVariation`) and
  starts a new session when any of them changes. No module may contain a car-specific or
  track-specific constant.
- **A8 — frame order.** Within one `read()` call, frames are ordered by `t_s` and strictly
  increasing. Ties are resolved by dropping the later duplicate.

## 5. Recorder, replayer, synthetic source

**Recorder** owns the file format. It is the only writer of `sessions/`.

- Folder name: `YYYY-MM-DD_HHMM_<game>_<track>_<car>`, each part slugged (R6). Created on the first
  frame, not at app start, so an idle app leaves no empty folders.
- **Since G55 (v0.3.24) the recording is `laps/lap_NNN.colz`, one per lap, appended a block at a time
  while the lap runs** (`laps/columns.py`): a block is one second of driving or 64 rows, flushed once
  (no fsync per sample), so a killed recorder loses at most its last second. The file holds the same 75
  columns and the same six-decimal values a lap file always held, in the lap file's own column order,
  with `t_s` starting at 0; it ends with a trailer that says the lap finished. **There is no
  `raw.csv.gz` and no text lap file** in a folder recorded by this build: the duplicate stream was
  dropped by the driver's decision of 2026-12-03, and the CSV is produced on **Export**
  (`ingest.export`) or by `laps.columns.write_csv_from_record`. The values are proved identical to the
  text: `laps.columns.csv_text` renders a record back into the lap file byte for byte.
  A folder recorded before this build still has the two files below, and every reader handles both
  shapes (`laps.columns.lap_files` is the one rule; a reader that names `laps/lap_NNN.csv` is answered
  from the record beside it when that is what exists).
- `raw.csv.gz` — **the shape of a drive recorded before v0.3.24** — is written incrementally: gzip
  stream, flushed every 600 frames or 10 s. `t_s` is session-relative and monotonic; the `lap` column
  sits second (R1). `ingest.convert` turns such a drive into records, with a backup and a value-by-value
  proof, one drive at a time.
- `session.json` is rewritten atomically (`tmp` + rename) at every lap boundary and at close, so a
  crash costs at most one lap of metadata.
- `laps/lap_NNN.csv` are written at close, and rebuilt on demand from `raw.csv.gz` by
  `python -m ingest.recover <session_dir>` (which also repairs a truncated gzip).
- **Recovery:** `python -m ingest.recover <session_dir>` rebuilds `session.json` and `laps/` from a
  `raw.csv.gz` whose writer died. Acceptance for v0.1: kill the recorder mid-lap, run recover, and
  the folder is valid and every complete lap is present.
- Writing is idempotent: recording the same frame stream twice produces identical CSV bytes apart
  from the gzip header timestamp.

**Replayer** is a `SourceAdapter` over a session folder: `speed` 1, 4, or 0 (as fast as possible),
clock driven by `t_s` so gaps in the recording replay as gaps. It must reproduce the recording
exactly: replaying a session and recording the result gives lap CSVs identical in every value.

**Synthetic source** generates a session folder with no game, deterministically from a seed, with
known ground truth (where each corner starts, where braking begins, what the ideal lap time is).
The fixtures library needs, at minimum: one clean fast lap, one slow lap, one spin (`lap_valid=0`),
one pit stop, two tracks (one Nordschleife-length: 20.8 km, ~25 000 rows at 60 Hz), two car classes.
Synthetic laps are the fixtures until real recordings exist, and they stay as regression fixtures
afterwards because they have known answers.

## 6. Laps and the track model

**Lap splitting** is a pure function so it can be tested without a recorder:

```python
def split_laps(frames: Sequence[Frame], meta: SessionMeta) -> list[LapBoundary]

LapBoundary(number, start_idx, end_idx, time_s, type, valid, sector_times_s)
# type: "out" | "timed" | "in" | "link"
```

Rules: a boundary is a wrap of `lap_dist_m` (a decrease of more than half the track length) when the
distance is usable, and the game's lap-counter increment otherwise. **The distance decides, not the
counter** (1.4): measured on the rig, AMS2 keeps `mCurrentLap` and `mLapsCompleted` unchanged at the
first crossing after leaving the pit and restarts only `mCurrentTime`, so a counter-first rule glues
the out-lap to the first timed lap The first lap of a session is `out`
unless the car crossed the line within 5 s of the recording starting. `valid` is `0` if `lap_valid`
is 0 at any sample of the lap **after its first**: a lap's first row is the start/finish crossing
row, sampled while the game still held the previous lap's verdict, and is not evidence about this
lap (F4). Measured on the 2026-11-29 Monza re-test, SimHub source: both raw streams agree the game
made lap 2 valid **at the line** — native row 4,951 / SimHub row 6,908, t 129.5 / 129.7 s, 1.7 m
past the line, 263 km/h, `lap_valid` 0 → 1 — so that lap begins on the crossing row carrying the
previous lap's 0 and every row after it says 1. A 0 on the last row invalidates the lap; a lap with
no `lap_valid` value at all has an unknown verdict, which is neither valid nor invalid (R5, §13 D1).
A `link` is not a lap: on a layout whose finish is not its start (Nordschleife tourist: 19,090 m of
20,817 m) the counter moves at the finish and the distance wraps at the start, and the rows between them
are the road back. It is told from its own rows — not the first lap, no restart before it, its first row
at least 0.75 of the way round at 20 km/h or more, no later row before that place, `lap_valid` 0 — and it
is never compared. Where the first one begins is the drive's `lap_length_m`, and "does this lap cover the whole lap?" is asked of that.
Lap time is `t_s[end] - t_s[start]`; when the game reports a lap time,
both are stored and a difference above 0.05 s is logged as `lap_time_mismatch` in `session.json`'s
`warnings` (R2). Internal consistency (laps, `session.json`, `raw.csv.gz`) must agree within 0.01 s.

**Track model** — built once per `(game, track, layout)` from all laps in the database and stored in
SQLite, not rebuilt per session:

```python
TrackModel(game, track, layout, length_m, centre_x, centre_z, half_width_left_m,
           half_width_right_m, corners: list[Corner], version_hash, built_from_session_ids)
```

`centre_*` and the widths are sampled every 1 m of distance. Widths come from the spread of all
driven laps at that distance, clipped to a plausible range, and are labelled as estimates.

```python
Corner(corner_id, number, name, section, direction, start_m, apex_m, end_m,
       zones: dict[Literal["braking","apex","exit"], tuple[float, float]],
       source: Literal["auto","driver"])
```

`corner_id = f"{game}:{track}:{layout}:{number:03d}"`. **Numbering is stable**: corners are detected
once, when a track first enters the database, from the median line of all laps in that session, and
a later session maps onto the stored corners by distance band. A different racing line therefore
cannot renumber the track. The driver can rename a corner or merge two; that is stored with
`source="driver"` and survives rebuilds. A reversed layout is a different `layout` string.

SQLite tables: `sessions`, `laps`, `corners`, `findings`, `sample_5m` (a 5 m downsample for query
and plotting; the lap CSVs remain the source of truth and are never replaced by the database).

## 7. Analysis results

```python
LapAnalysis(lap_number, reference, delta: DeltaCurve, corners: list[CornerReport],
            findings: list[Finding], micro_sectors: list[MicroSector],
            consistency: dict, unsupported: list[str])

DeltaCurve(distance_m: array, delta_s: array, line_offset_m: array)
CornerReport(corner_id, zones: dict[str, ZoneReport], time_lost_s: float)
ZoneReport(entry_speed_kmh, min_speed_kmh, min_speed_at_m, exit_speed_kmh, peak_brake,
           brake_point_m, trail_release_m, throttle_pickup_m, time_lost_s, metrics: dict)
Finding(finding_id, kind, lap_number, corner_id, zone, distance_m, time_value_s,
        metrics: dict[str, float | str | None], confidence, message_key)
```

`time_value_s` is **positive when time is lost** against the reference and negative when gained.
Every finding carries its own time value; the per-corner values must sum to the lap delta within
0.02 s (a test asserts this, so a finding that cannot be valued on the same basis is not emitted).

`kind` is a fixed vocabulary, extended only by a contract bump:
`early_brake`, `late_brake`, `brake_spike`, `lock_up`, `wheelspin`, `coast_lift_to_brake`,
`coast_brake_to_throttle`, `over_slow_apex`, `late_throttle`, `throttle_overlap`,
`steering_correction`, `understeer`, `oversteer`, `short_shift`, `long_shift`, `line_offset`,
`off_track` (added in 1.9: a wheel off the road the game did not invalidate — see C7).

`message_key` is a key into the coach's phrase book, never a finished sentence, so the same finding
always reads the same way and can be translated later.

Micro-sectors are one per 200 m (`ceil(track_length_m / 200)` of them), each timed and coloured
purple / green / yellow in the UI.

## 8. Coach tips

```python
Tip(rank, corner_id, corner_label, zone, input, time_value_s, action, evidence_finding_ids)
```

`input` is one of `brake`, `throttle`, `steering`, `line`, `gear`, `coasting`, `balance`.
`action` is one imperative sentence, at most 90 characters.

**Determinism:** the same findings always give the same three tips. Ranking is
`time_value_s` descending, then corner number ascending, then `kind` ascending, then `finding_id`
ascending — a total order with no ties. A test asserts that shuffling the input list does not change
the output.

## 9. Ideal line and shift points

```python
IdealLap(points: list[IdealPoint], lap_time_s, gain_total_s, gain_line_s, gain_speed_s,
         inside_edges: bool, supported_by: list[int])
IdealPoint(distance_m, x_m, z_m, speed_kmh)
ShiftAdvice(gear, upshift_rpm, confidence, laps_used)
```

Always labelled **estimated** in the UI and in the API. `inside_edges` must be `true` for an ideal
lap to be published. Gain is split into line and speed and the two must add to the total within
0.02 s. An upshift RPM is never above `max_rpm` and never derived from fewer than 3 full-throttle
samples in that gear.

## 10. Local HTTP and WebSocket API

The server binds `127.0.0.1` only. Port default 8765, configurable in `config.json`.

**Status at v0.1.28:** `/api/health`, `/api/sessions`, `/api/sessions/{id}`, `/api/live/state` and `/`
exist. The rest of the table is the agreed shape for later versions and returns 404 today; a client
must not assume an endpoint exists just because it appears here.

| Method | Path | Returns |
| --- | --- | --- |
| GET | `/api/health` | `{ok, app_version, contract_version, format_version, uptime_s}` |
| GET | `/api/config` · PUT | `AppConfig` |
| GET | `/api/sessions` | `[SessionSummary]` |
| GET | `/api/sessions/{id}` | `{session: SessionMeta, laps: [LapSummary]}` |
| GET | `/api/sessions/{id}/lap/{n}?step=1` | `{columns: [...], rows: [[...]], step}` |
| GET | `/api/sessions/{id}/track` | `TrackModel` |
| GET | `/api/sessions/{id}/analysis?lap=&ref=` | `LapAnalysis` |
| GET | `/api/sessions/{id}/tips` | `[Tip]` |
| GET | `/api/sessions/{id}/ideal` | `IdealLap` |
| GET | `/api/live/state` | `LiveState` |
| WS | `/ws/live` | messages below |

`{id}` is the session folder name — stable, readable, and the same string the driver sees in Files.

Large arrays are served at `step` resolution (1 = every sample, 5 = one in five) chosen so a response
stays under 2 MB; the client never receives more than it can draw. The Nordschleife at `step=1` is
25 000 rows; that must still respond in under 300 ms from cache.

WebSocket messages are objects with `type` and `v: 1`:

```
live.state      {connected, game, track, car, lap, session_type}
live.delta      {lap, distance_m, delta_s, ref}
live.focus      {corner_id, label, distance_to_turn_m, tip}
live.microsector{index, time_s, colour}
live.lap        {lap, time_s, valid, type}
live.error      {code, message}
```

The overlay consumes only `live.*`; it never calls analysis directly.

## 11. SimHub bridge wire format (shipped in v0.2)

- Transport: **UDP to 127.0.0.1:8766**, one JSON object per datagram, at the game's rate. Dropped
  datagrams are fine; the receiver tolerates gaps. A datagram is **≤ 8 KiB**: the 1400 bytes this
  section carried until contract 1.5 is a path-MTU figure for a network, and this transport is
  loopback. Measured: 1408 bytes median for a real AMS2 frame, 1820 for one carrying all 70
  channels. The receiver accepts up to 8 KiB and counts, without dropping, anything over 1400.
- Data frame: `{"v":1, "t": <plugin's monotonic ms>, "paused": false, "in_menu": false, "lap": 3,
  "s": {"speed_kmh": 214.3, "throttle": 1.0, ...}}`
  - `s` holds canonical channel names (§3, Appendix A), numbers only, missing channels omitted and
    never zero, rounded to 6 significant digits.
  - `lap` is the game's lap counter when the plugin has one. It is what distinguishes the pit reset
    from a lap crossing when the distance wraps: measured, without it the same recording gains a
    phantom 2.6 s out-lap.
  - `paused` / `in_menu` are the two frozen states. SimHub keeps calling the plugin while the game
    is paused — measured, a 79.4 s out-lap against native's 2.0 s — so a pause is a flag, not a gap.
    The receiver copies it to `status().paused`, which is the gate the service already applies to
    the native adapter (§4 A2).
  - `in_menu` is also true whenever the game's own state (`mGameState`, AMS2 and the Project CARS
    games) is anything but 2, "playing". SimHub's two flags are both false in AMS2's state 4, "in the
    menu, clock running", which is where a car sent back to the pits stands: measured, 13 hours of it
    were recorded as one lap. `hello.flags.game_state` says whether the state could be read.
- `{"v":1,"hello":{game, track, layout, car, car_class, hz, units,
  capabilities:{channel:bool}, track_length_m, compound_codes}}`, on connect, immediately on a
  change of game, and every second.
  - `units` says who applied the unit table: `"canonical"` when the plugin already converted
    SimHub's numbers to §3's units; absent or any other value means the receiver must. The measured
    raw conventions: throttle/brake 0–100 %, `lat_g` in m/s², `long_g` in m/s² **and inverted**.
    Both sides can convert; this key is what keeps exactly one of them doing it.
  - `capabilities` reports which channels reflection actually resolved — the only way this side
    learns what a given SimHub build exposes.
  - `track_length_m` and `compound_codes` are additive: the native reader gets both from the game.
  - A `hello` without a game name is not an identity: the receiver holds frames rather than opening
    a session called `unknown`.
- `{"v":1,"bye":{}}` on plugin unload.
- The receiving adapter (`source_id="simhub"`) applies Appendix A and produces identical frames to
  the native adapter for the same game. The v0.2 acceptance test is exactly that comparison: one
  lap recorded through both sources at once.

§11 is the only section a later contract may revise; §4–§9 may not. Additive fields do not bump `v`;
a receiver ignores a key it does not know.

## 12. Modules, folders, imports

The one deliberate exception: the session page renders the analysis, so `core/serve.py` and
`core/serve_tabs.py` import `analysis.report`, `analysis.charts`, `analysis.names` and
`analysis.series`
— lazily, inside the route, so the server still starts and every other page still works when the
analysis is not in the build. Nothing in `analysis`, `laps` or `ingest` may import `core.serve`, and
`core` imports nothing else project-internal.

| Folder | Package | May import |
| --- | --- | --- |
| `/core` | `core` | `core`; **plus `analysis.report`, `analysis.charts`, `analysis.names` and `analysis.series` from the session page only**, for the four tabs (see §7) |
| `/ingest` | `ingest` | `core` |
| `/simhub` | — (C# + build script) | — |
| `/laps` | `laps` | `core`, `ingest` (reader only) |
| `/analysis` | `analysis` | `core`, `laps` |
| `/coach` | `coach` | `core`, `laps`, `analysis` |
| `/ideal` | `ideal` | `core`, `laps`, `analysis` |
| `/ui` | `ui` (static build) + server glue in `core` | `core` |
| `/tests` | `tests` | everything |
| `/fixtures` | — (built by `ingest`, read by everything) | — |

Imports only ever point one way down that list (`analysis` importing `ui` is a bug), and `core`
imports nothing from the project. One rule that saves merges: **one piece of work touches one folder per
release**, and `CONTRACT.md`, `core/contract.py`, `requirements.txt` and `start.bat` are edited only
by the project owner.

## 13. Missing data and failure rules

- **D1 — never zero-fill.** A missing channel is empty. Interpolating across a gap of up to 3
  samples is allowed inside a computation and must be noted in `metrics`, never written to disk.
- **D2 — every module reports what it skipped** in an `unsupported: list[str]` field. Silence about
  a skipped feature is a bug.
- **D3 — the UI hides a panel it cannot fill** rather than showing zeros or an error box.
- **D4 — a lap with no position data still produces** delta, braking, apex and exit zones from speed,
  inputs and distance. A lap with no tyre data still produces everything except tyre analysis.
- **D5 — one bad frame must not lose a lap.** A row that fails validation is written with the bad
  channel empty and counted in `session.json`'s `warnings`.
- **D6 — every module is callable on a fixture with no game, no network and no GUI.**

## 14. Versioning

- `contract_version` (this document) and `format_version` (lap files) are separate numbers.
- Adding an optional field or a new `message_key` value: **1.x**, no code changes required elsewhere.
- Adding a required field, renaming anything, changing a unit or a sign: **2.0**, and every module is
  revisited in one release.
- A lap file records `format_version`; a reader that meets an unknown higher version refuses politely
  and says so, rather than guessing.

## 15. First-recording checks the driver confirms

`python -m ingest.check <session_dir>` prints these from a real recording. Nothing else in the
project is allowed to guess at these facts. Each line ends in `CONFIRM:` or `SUSPECT:`.

| Check | Prints | Driver confirms |
| --- | --- | --- |
| C0 | `ingest.dump_shm` writes 5 s of raw `$pcars2$` bytes to a file | send the `.bin` back; it becomes the adapter's test fixture |
| C1 | game, source, track, layout, `track_length_m`, `sample_hz`, lap count, lap times, best lap | the lap times match the game's own screen |
| C2 | sign of `steering` during a left turn and during a right turn | left turn reads negative, right turn positive (R3) |
| C3 | spread of x/y/z over a full lap | the two axes with the large spread are horizontal, the small one is height |
| C4 | speed while the dash reads a known value | units are km/h, not m/s or mph |
| C5 | `lap_dist_m` start, end and any non-monotonic step | distance runs 0 → track length once per lap |
| C6 | correlation of `lat_g` with `speed × yaw_rate`, and of `long_g` with `dV/dt` | both correlations positive (R4). A negative one means an inverted sign |
| C7 | `fuel_l` at the start and end of a stint, and the gear at three known points | fuel falls, gear matches the dash |
| C8 | the condition labels, temperature range, peak rain and compound code seen in the session | the weather matches what was on track |

C6 is the strongest of these: it needs no driver judgement, it is a sign-consistency test between
three channels, and it catches the most expensive class of bug (a flipped axis) on the first
recording.

---

## 16. AMS2 native source — binding rules (1.1)

Evidence lives in `docs/reference/`. These are in the contract because breaking one produces a file
that looks plausible and is wrong, which is the expensive failure.

- **N1 — frame identity.** A snapshot is admitted only if `mSequenceNumber` (offset 7320) is even and
  unchanged across the read: read the counter, copy the body, read the counter again. A snapshot
  whose counter equals the last admitted one is the same frame and must not become a second row.
  The counter is the only frame-identity token; comparing whole structs, `mCurrentTime` or
  accelerations is forbidden.
- **N2 — one row per writer frame.** The section updates once per graphics frame, not at 60 Hz.
  The recorder polls faster than the render rate and de-duplicates; the row count is never a proxy
  for elapsed time. Sampling shortfall is measured by **skipped writer updates**: `mSequenceNumber`
  advancing by more than 2 between accepted frames means frames were never read. (The old
  admitted/polled ratio was unsatisfiable — polling at 4 ms against a 37 Hz writer gives 0.15 with
  zero loss.)
- **N3 — version and length gate.** Accept `mVersion` 13 or 14 and log it in the session file.
  Fields past the mapped length are unavailable, not fatal. Any other version ends the recording
  with a diagnostic naming the value. Never decode an unknown struct.
- **N4 — `t_s` is ours.** One monotonic session clock (`Stopwatch.GetTimestamp() /
  Stopwatch.Frequency`), non-decreasing for the whole session, never rebased at a lap, pause or
  restart, written with at least 6 fraction digits from an integer tick count. Lap times come from
  the game; `t_s` serves ordering and interpolation.
- **N5 — `lap_valid` is a lap verdict, not a live sample.** The game's flag latches late and means
  nothing mid-lap, so the verdict is taken at the crossing and written into every row of that lap
  at close.
- **N6 — the player is a participant.** Position and lap distance exist only in
  `mParticipantInfo[mViewedParticipantIndex]`, and that index can follow the camera. Resolve the
  player once per session by name, confirm with an index/name/speed triple, and detect when it moves.
- **N7 — unset is not zero.** Tyre temperatures use 0.0 as their UNSET sentinel. A channel that never
  differs from its sentinel across a session is unavailable, and its columns stay empty.
- **N8 — a header comment is not a unit.** `mTyreRPS` is documented rev/s and behaves as rad/s;
  `mTyreTemp` is Celsius while `mTyreTreadTemp`, `mTyreLayerTemp`, `mTyreCarcassTemp`,
  `mTyreRimTemp` and `mTyreInternalAirTemp` are Kelvin. A unit enters the mapping only with a §15
  check attached to it.

---

## Appendix A — Canonical columns

Exactly these 42, in this order, and no others in a lap file.

```
t_s
lap_dist_m
x_m  y_m  z_m
speed_kmh
throttle  brake  clutch
steering
gear
rpm  max_rpm
lat_g  long_g
yaw_rate_dps
wheel_rps_fl  wheel_rps_fr  wheel_rps_rl  wheel_rps_rr
tyre_temp_fl_c  tyre_temp_fr_c  tyre_temp_rl_c  tyre_temp_rr_c
tyre_temp_fl_in_c  tyre_temp_fl_mid_c  tyre_temp_fl_out_c
tyre_temp_fr_in_c  tyre_temp_fr_mid_c  tyre_temp_fr_out_c
tyre_temp_rl_in_c  tyre_temp_rl_mid_c  tyre_temp_rl_out_c
tyre_temp_rr_in_c  tyre_temp_rr_mid_c  tyre_temp_rr_out_c
tyre_wear_fl  tyre_wear_fr  tyre_wear_rl  tyre_wear_rr
fuel_l
lap_valid
```

`raw.csv.gz` holds the same columns with `lap` inserted directly after `t_s` (43 columns).

**Required in every source:** `t_s`, `lap_dist_m`, `speed_kmh`, `throttle`, `brake`, `steering`,
`gear`, `rpm`, `lap_valid`. A source that cannot produce these is not a source.

**All three of x/y/z, or none.** Half a position is worse than no position.

**Dtypes on read:** `gear` and `lap_valid` are integers with empty allowed; everything else is
float64 with empty = NaN. `t_s` is float64, never rounded below 1 ms.

## Appendix B — Resolutions of ambiguities in the specification

These are decisions inside the specification's rules, recorded so nobody re-litigates them.

- **R1 — `t_s` in `raw.csv.gz` is session-relative**, monotonic across the whole recording; in a lap
  CSV it is lap-relative starting at 0. The `lap` column sits second. A lap row is recoverable from
  raw as `t_s_lap = t_s_raw − t_s_raw[first row of the lap]`.
- **R2 — the session folder may contain three extra files**: `channels.json` (§3), and
  `session.json` may gain a `warnings` list and a `channels_source` string. Additive only; a reader
  that ignores them loses nothing. The specification fixes the CSV columns, not the folder's file list.
- **R3 — `steering` is positive when the car turns right**, negative left, in −1..1 after the
  adapter's calibration. Confirmed by C2.
- **R4 — signs are physical, not raw.** `yaw_rate_dps` is positive counter-clockwise seen from above
  (a left-hand corner). `lat_g` is positive when the centripetal acceleration points to the driver's
  left, so a left-hand corner reads positive and `lat_g·9.81 ≈ speed·yaw_rate` within 0.15 g.
  `long_g` is positive under acceleration. C6 tests all three at once.
- **R5 — `lap_valid` counts as 1 when the game provides no invalidation channel**, and the session is
  marked `"lap_validity": "unknown"` in `channels.json`.
- **R6 — slugs** replace spaces with `-`, drop accents, keep `[a-z0-9-]`, collapse repeats, trim to
  40 characters. `Nürburgring Nordschleife` → `nurburgring-nordschleife`.
- **R7 — `sample_hz` is the mean rate** (frames / elapsed), not 1 / median Δt_s: on Windows the clock
  can be quantised to the 15.6 ms timer tick, which makes the median step 1 or 2 ticks and the derived
  rate wrong by up to a factor of two (measured: 32.3 Hz reported for a 37.6 Hz recording).

## Appendix C — Conditions (added in 1.3)

A change of conditions never ends a session. These columns follow the 42 base
columns, at the end, and are written every frame; any of them may be empty when the game does not
provide it. All are optional: a lap file with none of them is still valid v1.

| Column | Unit | Notes |
| --- | --- | --- |
| `air_temp_c`, `track_temp_c` | °C | from the game; empty on its UNSET sentinel |
| `rain_density`, `snow_density` | 0–1 | how much the game says is falling |
| `wind_speed`, `wind_dir_x`, `wind_dir_y` | game units | direction is a normalised vector |
| `cloud_brightness` | game units | |
| `terrain_fl/fr/rl/rr` | integer | surface material enum per wheel (wetness) |
| `tyre_compound_code_fl/fr/rl/rr` | integer | the code table lives in `channels.json` as `compound_codes`; the lap file stays numeric |
| `brake_bias` | 0–1 | |
| `abs_setting`, `tc_setting` | integer | empty when the game reports its UNSET (−1) |
| `aero_damage`, `engine_damage` | 0–1 | |
| `brake_damage_*`, `suspension_damage_*` | 0–1 | per wheel |

**Labels.** Every lap carries a `conditions` object in `session.json`: `label`
(dry / damp / wet / snow / mixed), `temp_band` (cold < 10 °C, cool < 20, mild < 30, hot ≥ 30 on
track temperature), the medians of air and track temperature, peak rain and snow, and the compound
code. A lap whose label changes inside itself is `mixed`, not smoothed to one value.

**Comparisons.** A best lap, reference, theoretical best, ideal line, report card and history are keyed
by car + track + layout + condition. `/api/sessions` returns `best_by_condition` for exactly this.
Comparing across conditions is allowed only when the comparison is labelled as such.
