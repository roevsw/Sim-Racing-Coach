# SimHub plugins

Two plugins, one folder. The **bridge** records the drive; the **overlay** puts a Sim Coach page in
SimHub's left menu and hands Sim Coach's coaching values to an overlay. They are separate assemblies,
so either can be switched off in SimHub without touching the other.

| File | What it is |
| --- | --- |
| `SimCoachBridge.cs` | `IPlugin, IDataPlugin`; sends one frame per *changed* SimHub data update, a `hello` every second, a `bye` on unload |
| `SimCoachBridge.csproj` | .NET Framework 4.8, references `$(SIMHUB_INSTALL_PATH)\SimHub.Plugins.dll` and `GameReaderCommon.dll`, **no post-build copy** |
| `SimCoachOverlay.cs` | `IPlugin, IDataPlugin, IWPFSettingsV2`; the left-menu page, the published names, the two actions, the menu icon |
| `OverlayPoller.cs` | the one thread that asks Sim Coach, and the only place a request, a reading or a sentence is made |
| `CoachValues.cs`, `OverlayJson.cs` | the names read from Sim Coach's reply, and the JSON reading around them |
| `OverlaySnapshot.cs`, `OverlayText.cs` | what the overlay shows, and every word or figure it shows |
| `OverlaySettings.cs`, `SimCoachAddress.cs` | the settings, their limits, and the rule that the address is on this PC |
| `SettingsPage.xaml`, `SettingsPage.xaml.cs` | the page itself: settings, diagnostics, wheel buttons, property names |
| `SimCoachOverlay.csproj` | the overlay's own project, so the bridge's build is untouched |
| `build.bat` | finds MSBuild, checks the 4.8 reference assemblies, builds both, and asks before copying the DLLs into SimHub |

## The bridge plugin

One job: turn each of SimHub's data updates into one datagram for Sim Coach on `127.0.0.1:8766`, in
the CONTRACT §11 wire format. Everything game-specific is SimHub's problem; the Python side reads
canonical channel names only.


### Build and install (on the rig)

1. `simhub\build.bat` — it stops with an explanation if the .NET 4.8 Developer Pack, SimHub or MSBuild
   is missing. The rig has all three since 2026-11-29.
2. Close SimHub, let `build.bat` copy `SimCoachBridge.dll` into `C:\Program Files (x86)\SimHub\`, then
   start SimHub, click **Add/remove features** (bottom left) and switch on **Sim Coach bridge**.
3. Start Sim Coach **before** SimHub, then the game: the receiver binds 8766 at startup, and a
   datagram sent before that is simply lost.

### Why the properties are read by reflection

Nothing on the build machine can compile against SimHub's DLLs, so a hard reference to
`data.NewData.SpeedKmh` would be a guess with no way to check it. The plugin asks for each canonical
channel by trying a short list of property names and **reports in `hello.capabilities` which ones
resolved**. The first rig run therefore says exactly what this SimHub version exposes, and a missing
channel arrives empty instead of stopping the build.

### What a frame carries (v0.1.29)

Measured on the rig on 2026-11-29 by recording the same lap through the native reader and through
this plugin, then comparing every channel (`docs/reference/simhub-as-source.md` and the rig's
report). Four things were wrong with the v0.1.28 build and are fixed here; each one also has
a receiver-side counterpart, so an **old plugin with a new app** still records correct columns:

| Field | SimHub's own value | What v0.1.29 sends |
| --- | --- | --- |
| `throttle`, `brake`, `clutch` | 0–100 % | divided by 100, and `"units":"canonical"` in `hello` says so |
| `lat_g` (`AccelerationSway`) | m/s², sign correct | divided by 9.81 |
| `long_g` (`AccelerationSurge`) | m/s², **inverted** | divided by −9.81 |
| `gear` | text: `"N"`, `"R"`, `"1"`…`"6"` | number: `0`, `−1`, `1`…`6` |
| `paused`, `in_menu` (top level) | `GameData.GamePaused`, `GameData.GameInMenu` | booleans, on every frame; `hello.flags` says whether the two properties resolved at all |

Values go on the wire as six **significant** digits (`G6`), which is what §11 asks for, and `t` has
sub-millisecond resolution so two updates inside one millisecond stay two frames.

- **A pause is not a gap.** SimHub keeps calling `DataUpdate` while the game is paused — the rig
  measured a 79.4 s out-lap through SimHub against native's 2.0 s for the same stint. The flags above
  are what lets the recorder drop the frozen frames instead of recording them as driving time.
- **A repeat is not a dropout.** A frozen car sends no frame at all (B6), so the once-a-second `hello`
  is what keeps the receiver's 1.5 s dropout timer quiet. That ordering in `DataUpdate` is
  load-bearing: the hello must be sent before the unchanged-snapshot `return`.
- **Repeats are skipped.** SimHub updates at 60 Hz while the game updates ~45 times a second; 14 % of
  the datagrams (3,911 of 27,903) repeated the previous one exactly. The plugin compares the encoded
  body and sends only when something changed (the pause flags are part of the comparison, so an
  unpause is always sent).
- **`hello` waits for a game name.** The v0.1.28 build sent one from `Init`, before SimHub had seen a
  game; an empty game name used to open a session folder called `unknown`. It is now sent on the first
  `DataUpdate` that has a name, immediately when the name changes, and every second after that.

### What it does not do

- It does not read SimHub's game-specific *raw* data. That is where world position and the inner/mid/
  outer tyre temperatures would come from if the normalised channels turn out to be absent; the
  capability list in `hello` is the evidence needed before writing that code.
- It does not provide `x_m`/`y_m`/`z_m` for AMS2: `CarCoordinates` is empty through SimHub for that
  game (measured), so a track map for AMS2 must come from the native reader.
- Lap validity is sent only if SimHub exposes `IsLapValid`/`LapValid` (C3: native marked four laps
  invalid on a drive where SimHub marked all six valid). `hello.capabilities` says whether it resolved;
  until it does, `channels.json` keeps `lap_validity: unknown` rather than pretending.
- The unit conversions are SimHub's *normalised channel* conventions, checked on AMS2. ACE and LMU
  must be compared against their native readers the same way before their channels are trusted.

## The overlay plugin

SimHub's own data has the car's speed, gear and pedals. Only Sim Coach knows the corner ahead, the
gap to the reference lap, where the braking point is and what went wrong there last lap. This plugin
asks Sim Coach for those values on a thread of its own and publishes them to SimHub under the names
below, so an overlay can show them beside the numbers SimHub already has. It also adds **Sim Coach**
to SimHub's left menu: one page where the driver sets the address and the rate, and where the page
says in plain words whether Sim Coach is answering.

### What it does not do

- It opens no port. It is a client of one address on this PC; the address is checked before every
  request, and an address that is not on this PC is refused with a sentence on the page.
- It does not run on SimHub's data update. That method holds one counter — `Interlocked.Increment`
  and nothing else, no request, no reading, no text, no lock — because the recorder shares its thread.
- It draws nothing. The elements, their size and their place belong to the driver, in SimHub's own
  dashboards; this plugin only supplies values.
- It never keeps a number that has gone stale. After the stale limit the values go empty and every
  text name says `unknown` in words.

### The page

**Sim Coach** in SimHub's left menu, one page, four parts:

1. **Talking to Sim Coach** — switch the values on or off, the address, how often to ask, and how long
   before an answer counts as stale, with Save, Ask now and Restore the defaults.
2. **Is it working?** — the state in one sentence, the age of the last answer, how many requests were
   made and how many failed, how long the last request took, the version Sim Coach says it serves, the
   names the last reply carried, the names Sim Coach has no value for yet ("Sim Coach has no value yet
   for: corner, reference" — a block it sends as null reads the same as one it leaves out), what this
   machine said when it failed, and the last reply exactly as it arrived.
3. **Buttons on your wheel** — the two actions below, mapped to a wheel button or a button box.
4. **Property names for your overlay** — the names in the table below, plus the names SimHub itself is
   holding, so a wrong prefix is visible instead of guessed at.

### The two actions

| Action | What it does |
| --- | --- |
| `SimCoachOverlay.PollNow` | asks Sim Coach at once, instead of waiting for the next turn |
| `SimCoachOverlay.OpenSimCoach` | opens Sim Coach's own page in the browser, on the same PC and port as the values |

### What it asks Sim Coach for

One `GET` to the address on the page — `http://127.0.0.1:8765/api/overlay/state` unless the driver
changes it — at most one at a time, **four times a second by default** (250 ms; the page's period box
takes anything from 200 ms to 5000 ms), waiting at most 1000 ms for an answer.
The reply is Sim Coach's own JSON table (`schema` `"simcoach.overlay/1"`): **2 031 B** on the rig's
12 December drive, as the v0.4.1 check measured it, plus **574 B** for the strip's speed trace when
that window is full (measured in `tests/test_overlay_trace.py`), so about 2.6 kB. Anything the plugin
does not recognise is ignored, and a name that is absent, null or unreadable is *unknown* — never a
default. This is Sim Coach's contract, not the plugin's; the plugin reads it out of one file
(`CoachValues.cs`), and the page names every path it expected and did not find.

| Path in the reply | Unit | Means |
| --- | --- | --- |
| `ready` | — | Sim Coach has values for this lap |
| `schema` | — | which shape of values this is |
| `age_s` | s | how old Sim Coach's own values are |
| `stale` | — | Sim Coach says its own values are behind |
| `note` | — | Sim Coach's own sentence when it has nothing |
| `source` `recording` | — | Sim Coach is recording the game |
| `where` `track_length_m` | m | the track length Sim Coach recorded against |
| `lap` `n`, `lap` `dist_m` | —, m | the lap Sim Coach is on, and where the car is on it |
| `reference` `delta_s` | s | this lap against the reference lap: ahead is negative |
| `reference` `label`, `reference` `lap`, `reference` `time_s` | —, —, s | what the reference is, and its time |
| `reference` `speed_here_kmh` | km/h | the reference lap's speed at the car's own metre: the strip's reference line |
| `corner` `name`, `corner` `direction` | — | the corner being approached or driven |
| `corner` `phase` | — | `approach` or `corner` |
| `corner` `to_entry_m`, `corner` `to_exit_m` | m | distance to its entry and to its exit; negative inside |
| `corner` `reference` `entry_kmh`, `corner` `reference` `slowest_kmh` | km/h | the reference lap's speed at the entry and its slowest |
| `corner` `reference` `gear` | — | the reference lap's gear for it |
| `corner` `reference` `brake_m` | m | where the reference lap brakes, as a track position |
| `car` `gear` | gear | the gear Sim Coach believes the car is in, shift cuts filled |
| `car` `raw_gear` | gear | the channel as the game sent it, `0` at every shift |
| `car` `neutral` | yes/no | a real neutral by `analysis.gears`' rule |
| `car` `neutral_s` | s | how long the gear has read 0 |
| `car` `brake_zone` | yes/no | inside the braking zone for the corner ahead |
| `car` `gear_hint` | gear or null | the gear to select, and only when **all four** hold: a real neutral, inside the braking zone, at least 50 km/h, and the brake pedal at 0.05 or more — then latched until the gear is engaged |
| `car` `speed_kmh` | km/h | the car's speed, so the reader can see the floor the hint uses |
| `car` `brake` | 0–1 | the pedal on the frame, so the reader can see why a hint is off |
| `corner` `note` | — | Sim Coach's sentence about it, usually last lap's mistake |
| `next` `name`, `next` `to_entry_m` | —, m | the corner after it |
| `session` `laps`, `session` `timed` | — | laps in the session, and how many counted |
| `map` `source`, `map` `length_m` | —, m | the map file the two dots are on, and the length it answered |
| `map` `live` `x`, `map` `live` `y` | the map element's pixels | where the car is on the outline |
| `map` `live` `fraction` | 0–1 | how far round the lap the car is |
| `map` `ghost` `x`, `map` `ghost` `y` | the map element's pixels | where the reference lap was at this same lap time |
| `map` `ghost` `fraction`, `map` `ghost` `lap` | 0–1, — | the ghost's fraction of the lap, and which lap it is |
| `map` `ghost_finished` | yes/no | the reference lap is past its own clock: the ghost stands on the line |
| `map` `dots` | text | the current track's outline as `x,y x,y …` in the map overlay's pixels, up to 216 pairs: the one map overlay places its dots from it |
| `map` `note` | — | why there is no dot, when there is none |
| `trace` `live_1`…`live_18`, `trace` `ref_1`…`ref_18` | the strip element's pixels | the row of each of the strip's trace columns, left to right: this lap's speed and the reference lap's at the same place on the road; empty in a column that has no value there |
| `trace` `scale_kmh` | km/h | the speed at the top of the trace's box: the window's own fastest, rounded up to 25 km/h |
| `trace` `from_m`, `trace` `to_m` | m | the window of road the trace covers: 250 m behind the car and 60 m ahead of it |
| `trace` `lap` | — | which lap the reference line is |
| `trace` `note` | — | why a line is missing, when it is |

One value the plugin works out itself: **metres to the braking point** is `corner` `reference`
`brake_m` minus `lap` `dist_m`, negative once past it. It is a subtraction of two numbers Sim Coach
sends, not a second opinion, and it is unknown unless both are known.

### The names an overlay binds to

A number is empty when the value is unknown, and a text name says so in words. SimHub lists these
under the plugin's own heading.

An element binds to `[SimCoachOverlay.DeltaBest]` — a plugin's own values are named after its class,
which is the form the driver's existing overlay already uses for its author's values. SimHub's own
game data keeps its own form beside it: `[DataCorePlugin.GameData.NewData.SpeedKmh]`,
`[DataCorePlugin.GameData.NewData.Gear]`, and `[DataCorePlugin.GameRunning]` for the flag, so a gear
hint compares `[DataCorePlugin.GameData.NewData.Gear]` with `[SimCoachOverlay.CornerGear]`, and a
speed element can use SimHub's own speed next to `[SimCoachOverlay.CornerEntryKmh]`.

| Name | Type | Shows |
| --- | --- | --- |
| `State` | text | `live`, `behind`, `stale`, `closed`, `unreadable` or `off` — one word for a colour rule |
| `IsLive` | yes/no | the values may be shown: live, or behind and said to be |
| `IsBehind` | yes/no | Sim Coach says its own values are behind |
| `Sentence` | text | the one sentence to show when there is nothing: "Sim Coach is not running", "the Sim Coach overlay is switched off", "Sim Coach has not answered for 4.2 s", "Sim Coach's values are 3.4 s old" |
| `AgeSeconds`, `AgeText` | number, text | seconds since the last answer, as `0.4 s ago` or `never` |
| `CoachAgeS`, `CoachAgeText` | number, text | how old Sim Coach says its values are, as `0.4 s old` |
| `Schema` | text | which shape of values arrived |
| `KeysMissing` | text | the paths Sim Coach has no value for yet — absent, or sent as null — comma separated, empty when none |
| `Note` | text | Sim Coach's own sentence when it has nothing |
| `Recording` | yes/no | Sim Coach is recording |
| `TrackLengthM` | number (m) | the track length Sim Coach recorded against |
| `Lap` | number | the lap Sim Coach is on |
| `DeltaBest`, `DeltaBestText` | number (s), text | this lap against the reference lap, as `-0.34` ahead or `+0.34` behind |
| `MapDot1X` … `MapDot216Y` | number (px) | the outline of the track the game is on, one LED slot each, in the map overlay's pixels; empty for a slot the track does not use. Sim Coach sends it, so the one map overlay follows the track by itself |
| `MapLiveX`, `MapLiveY` | number (px) | the car's dot on the map overlay, in that overlay's pixels; empty when there is no dot |
| `MapGhostX`, `MapGhostY` | number (px) | the ghost's dot: the reference lap at this same lap time |
| `MapGhostLap` | number | which lap the ghost is |
| `MapGhostFinished` | yes/no | the ghost has finished its lap and stands on the line |
| `ReferenceLabel`, `ReferenceLap` | text, number | what the reference is, and which lap |
| `ReferenceTimeText` | text | the reference's time, as `7:28.277` |
| `ReferenceSpeedKmh` | number (km/h) | the reference lap's speed at the car's own metre, for the strip's reference line; empty without a reference lap |
| `HasCorner` | yes/no | a corner is known, so the card can be hidden when it is not |
| `CornerName`, `CornerDirection`, `CornerPhase` | text | `Kallenhard 1`, `left`, `approach` |
| `CornerToEntryM`, `CornerToExitM` | number (m) | metres to the corner's entry and exit; negative inside |
| `CornerEntryKmh`, `CornerSlowestKmh` | number (km/h) | the reference lap's entry speed and its slowest speed in there |
| `CornerGear` | number | the reference lap's gear for it: `0` is neutral, as in SimHub's own gear value |
| `BrakeInM` | number (m) | metres to the reference's braking point, negative past it |
| `CornerNote` | text | Sim Coach's sentence about it, usually last lap's mistake |
| `NextCornerName`, `NextCornerInM` | text, number (m) | the corner after it, and the distance to it |
| `SessionLaps`, `SessionTimed` | number | laps in the session, and how many counted |
| `GearClean` | number | the gear Sim Coach believes the car is in, **with shift cuts filled**: a shift reads the gear it is leaving, never 0 |
| `RawGear` | number | the gear channel exactly as the game sent it, `0` at every shift — for diagnostics, not for a hint |
| `Neutral` | yes/no | the box is in a **real** neutral by the rule the gear chart and the crash findings use, not the 10–20 m of 0 at each downshift |
| `NeutralS` | number (s) | how long the gear has read 0, so a hint can say how long it has been missed |
| `BrakeZone` | yes/no | the car is between 150 m before the reference's braking point and the corner's apex |
| `GearHint` | number or empty | **the gear to select, and only when all four hold**: `Neutral`, `BrakeZone`, at least 50 km/h, and the brake pedal at 0.05 or more. Once it has shown in a gear-0 run it stays lit until the gear is engaged. An overlay binds its warning to this and nothing else, or it flashes on every downshift |

An overlay fires its gear hint on `GearHint` alone. `CornerGear` is the reference lap's gear for the
corner and is safe to *display*; it is not the warning.

The strip's speed trace is one number per column per line, and eighteen of anything is a list rather
than eighteen table rows: the names are `TraceLive1`, `TraceLive2`, `TraceLive3`, `TraceLive4`,
`TraceLive5`, `TraceLive6`, `TraceLive7`, `TraceLive8`, `TraceLive9`, `TraceLive10`, `TraceLive11`,
`TraceLive12`, `TraceLive13`, `TraceLive14`, `TraceLive15`, `TraceLive16`, `TraceLive17`,
`TraceLive18` for the lap being driven, and `TraceRef1`, `TraceRef2`, `TraceRef3`, `TraceRef4`,
`TraceRef5`, `TraceRef6`, `TraceRef7`, `TraceRef8`, `TraceRef9`, `TraceRef10`, `TraceRef11`,
`TraceRef12`, `TraceRef13`, `TraceRef14`, `TraceRef15`, `TraceRef16`, `TraceRef17`, `TraceRef18` for
the reference lap. Each is a pixel row in the strip's own coordinates, and empty where that column has
nothing to draw.

## The two overlays

`simhub/overlay/` carries one dashboard per track SimHub has a map file for, two more, and
everything SimHub needs beside them:

| File | What it is |
| --- | --- |
| `Sim Coach overlay.djson` | the layout for the corner of a screen: 305 × 335 |
| `Sim Coach overlay-2.djson` | one strip along the bottom of the screen: 1010 × 136 |
| `Sim Coach map - <layout>.djson` | one track's outline, the car on it and the ghost: 200 × 200 |
| `<name>.djson.metadata` | the title, description, category, size and preview index SimHub lists it under |
| `<name>.djson.png` | the picture in SimHub's dashboard list, drawn at the dashboard's own size |
| `<name>.djson.00.png` | the same picture for screen 0: the name SimHub's own dashboards carry |

### The strip's speed trace and its pedal bars

The left of the strip is this lap's speed drawn over the reference lap's in a window that moves with
the car — 250 m of road it has already covered and 60 m it has not, so a corner appears in the
reference's line before the car is in it — and the three bars under it are SimHub's own throttle,
brake and clutch.

**Why the line is eighteen columns and not a chart.** Dash Studio does have an item that draws a line:
`ChartItem`, which the driver's own HUD uses five times for its throttle, brake, clutch, steering and
handbrake traces. It plots **one** value against time — `CurrentValue` bound to a live number,
`PointsCount` 150 deep, one `LineColor` — so it can hold this lap's speed against a clock and it cannot
hold the reference lap's at all, because the reference is not a live value. Two lines on different x
axes drawn over each other would mean nothing, so both have to be the same series: speed against
**distance**. That series is what Sim Coach publishes — eighteen numbers per line per request — and
the overlay draws each column as a thin rectangle whose `Top` is that number
(`isnull([SimCoachOverlay.TraceLive7], -20)`: the row Sim Coach sent, or a row above the strip when
there is none) and whose `Visible` is "is there a number". The line moves when the numbers do, which is
when the poller asks: four times a second at the default period, five at the shortest one the page
allows.

What it costs: **36 numbers of the reply** (574 B for a full window, 698 B for an empty one, measured in
`tests/test_overlay_trace.py`); **29.5 µs of Sim Coach's time per request** on a reference lap of
12 696 rows, the size of the rig's 12 December drive (measured, same deck); and **72 rectangles for
SimHub to move**, each with two formulas. The driver's own dashboard moves 750 points of its five
charts every 60 ms, so this is a tenth of what that already costs, at a sixteenth of the rate. The
marks carry no shadow, no blur and no border, which are the effects that cost WPF.

### Installing one: copy the files into the folder SimHub reads

Dash Studio in the rig's SimHub 9.13.11 has **no import** for a `.djson` file — the rig went through
its dashboard list and found none. What works is the folder SimHub reads when it starts, one folder
per dashboard:

    C:\Program Files (x86)\SimHub\DashTemplates\<name>\<name>.djson
                                                  <name>.djson.metadata
                                                  <name>.djson.png
                                                  <name>.djson.00.png

`<name>` is the file's own name without `.djson`: `Sim Coach overlay`, `Sim Coach overlay-2` and
`Sim Coach map` here. `simhub\install-overlays.bat` copies every dashboard in that folder, prints
the list before it asks, and ends with how many it copied; run it as administrator, because
`DashTemplates` is under `Program Files (x86)`. SimHub reads that folder when it starts, so start it
again afterwards. Dash Studio then lists each one by its `.metadata` title — **Sim Coach overlay**,
**Sim Coach overlay (strip)** and **Sim Coach map**, three dashboards — and not by the file name. A
dashboard installed by an older version keeps its folder; copying the same names again replaces it.

A dashboard without its picture is listed with an empty space, which is what the rig saw. SimHub does
not draw those pictures, so they are files here.

### One map dashboard per track, and which one to run

The map's outline is a baked set of dots — SimHub draws nothing of ours at run time — and an outline
is one track's shape. So there is one file per track, named after the layout as SimHub spells it in
the map file's own name: `Sim Coach map - Nurburgring_2020-Nordschleife_2025_24hr.djson`. The car's
dot and the ghost are the same two elements in every one of them; only the shape differs.

    python -m tools.overlay.make_map_overlay              # every track SimHub has a map file for
    python -m tools.overlay.make_map_overlay --maps "<folder with .shtl files>"

Run that once on the PC that has SimHub (it reads
`C:\Program Files (x86)\SimHub\PluginsData\Automobilista2\MapRecordsCloud` by itself), then
`install-overlays.bat` as administrator, then start SimHub and pick the map entry for the track you
are driving under **Sim Coach** in Dash Studio. On a track SimHub has no map file for there is no
entry to pick, and Sim Coach sends no dot for it either, so the map overlay shows no dot at all. The
live map on Sim Coach's own page says which outline it is drawing: `SimHub's track`, or `this drive's
outline` when there was no map file for the layout.

### The pictures are drawn from the `.djson` files

    python -m tools.overlay.render                        # draw every dashboard's two pictures

The renderer draws each dashboard at its `BaseWidth` × `BaseHeight` and writes both names — the same
program that the two corner layouts are generated and measured by (`tools/overlay/render.py`, with
`tools/overlay/expr.py` evaluating each binding), so a picture cannot say something the file does not.
The sizes and the two names are SimHub's own: its *SimHub - Live map* dashboard ships
`SimHub - Live map.djson.png` and `SimHub - Live map.djson.00.png`, both 300 × 310 — that dashboard's
size — and the same bytes. The drawing is this repository's, with PIL, and not SimHub's renderer: the
fonts are DejaVu's rather than Consolas and Segoe UI, and SimHub's shadow is approximated. What it gets
right is what a list picture is for — the dashboard's size, where every item sits, its colours and its
wording, taken from the same JSON SimHub reads. A dashboard whose `.djson` has changed and whose
picture has not is what `tests/test_overlay_plugin.py` fails on, with the command above in the message.

### Cost and limits, and what was not measured here

- **SimHub's data update**: one `Interlocked.Increment` of a counter, and nothing else. No request, no
  reading, no string, no lock, no allocation. The page turns the counter into "SimHub data updates:
  60.0 per second".
- **One request per period**, never overlapping, **waiting up to 1000 ms for each answer** — a number
  of its own (`OverlaySettings.AnswerTimeoutMs`), not the period: at the default 250 ms period the
  first build's deadline and its gap were the same figure, and the rig's log has it timing out on
  answers that Sim Coach was sending. One second is shorter than the 2000 ms after which the values
  are called stale, so a single late answer cannot blank the overlay. A late answer costs the next
  poll one 50 ms gap, not a queue. The thread is marked below normal so the game and the recorder win
  any competition for the processor. **Each poll opens its own connection**: a reused connection that
  the other end has already closed is answered by nothing at all, which is the shape of the rig's
  four timeouts on 2026-12-13.
- **The log records changes of state, not every ask.** The first build wrote a line per request —
  25 926 lines from one drive — because the line carried the time the answer took, and that number
  changes on every poll. A line is now written when the state, its sentence, the kind of failure or
  the names Sim Coach has no value for change; one more for a slow answer (at most every ten
  seconds); and one at unload with the counts.
- **A reply is read up to 64 KiB** and no further, so a runaway page cannot grow the plugin's memory.
- **The strip's trace costs SimHub 72 rectangles and 144 formulas a refresh**, all of them plain
  rectangles with no shadow, blur or border. What has not been measured is SimHub's own frame time with
  the strip on screen: this machine cannot run it. The numbered step in `RIG-STEPS.md` is where that
  number comes from.
- **The pedals are SimHub's** (`DataCorePlugin.GameData.NewData.Throttle`, `.Brake`, `.Clutch`), read as
  percentages: the bridge divides by 100 to record them, which is what the 2026-11-29 comparison of the
  bridge and the native reader measured. A bar is full at 100 and a 2-pixel sliver at rest.
- The page's own refresh is a timer that runs only while the page is open, and it never makes a
  request: it reads what the poller last left.
- **No timing of this code was measured on Windows from here** — this machine has no C# compiler and
  no SimHub, so the plugin has never been built or run. What was measured here, and how, is in
  `REPORT.md` beside the numbered rig steps. The first rig run is where these numbers become real.
