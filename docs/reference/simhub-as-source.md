# SimHub as a source — reference (verified)

> **Status: accepted reference for the v0.2 SimHub adapter.** The load-bearing claims were
> re-checked before acceptance:
>
> - release bodies re-fetched from the GitHub API, quotations and publication dates match exactly:
>   7.4.22 (2022-02-24) AMS2 V10 shared telemetry format + inner/middle/outer tyre temps;
>   9.4.5 (2024-09-07) `(mSessionIsPrivate, mLaunchStage)`; 9.7.14 (2025-04-09) "AMS2 data reading
>   misalignment on the last fields (ie : mLaunchStage)"; 9.13.6 (2026-11-20) 400/333/100/360 Hz;
>   9.7.0 (2025-01-16) "New sims - Assetto Corsa EVO"; 9.2.0 (2024-02-20) Le Mans Ultimate;
>   9.13.4 (2026-11-11) "steering input" among the new standardized properties;
> - `manual.simhubdash.com/external-sim-integration`: the "minimum of 60Hz data for a correct
>   fidelity … Extra packets may be ignored if needed" sentence, and the beta-contract caveat;
> - the SDK demo's "raw data are intentionnally "hidden" … (A plugin SHOULD NOT USE IT)" and
>   "on the critical path" comments, verbatim;
> - the supported-games page still lists AMS2, Assetto Corsa EVO, Le Mans Ultimate and Project Cars 2
>   with the "Features support varies depending of the provided game telemetry" caveat.
>
> **What this changes in our plan (v0.2, not a contract change yet):** the twelve `tyre_temp_*_in/mid/out`
> columns must come from `GameRawData`, because normalized `TyreTemperature*` is one value per corner,
> follows the user's °C/°F setting and can be a core temperature; `tyre_wear_*` is percent, so ÷100;
> UDP forwarding is not a route for AMS2 — the plugin SDK is the only real path, and it should tag
> each column's provenance (`shm` / `simhub-normalized` / `simhub-raw`) in `channels.json`.
>
> **Still unverified and deliberately left to the driver:** the installed in-app property list, the
> `DataUpdate` tick rate, `CarCoordinates` units/frame, fuel and max-rpm property names, wheel speed
> in the normalized tier, and how a pause blanks properties.

# SimHub as a second telemetry source — verified support, rates, and per-column provenance

Scope: SimHub's current game support, what data
rate it runs at, and which canonical CSV columns can be taken from SimHub's *normalized* data
versus only from a game's *raw* data. Out of scope here (other documents): the `$pcars2$` struct
layout (`ams2-shm.md`), its field semantics (`ams2-units-and-signs.md`), UDP packet layouts
(`udp-fallback.md`), lap-file robustness (`ams2-lap-file-stress-test.md`), SecondMonitor's state
machine (`secondmonitor-ams2-connector.md`), corner numbering (`corner-numbering.md`), the Windows
clock (`timing.md`).

Snapshot: **2026-11-28**. SimHub release read: **9.13.8**, published 2026-11-24
(<https://github.com/SHWotever/SimHub/releases/tag/9.13.8>). SimHub wiki cloned at commit
`e44fc482` (2026-06-24). Nothing below is from memory: each claim has the page actually fetched
and a quotation. Where no source was found, the row says **unverified** instead of guessing.

Confidence key: **high** = fetched vendor-published statement (vendor site, vendor wiki, vendor
release notes, vendor manual); **medium** = fetched third-party artefact (public plugin source,
user code on the vendor forum) or a vendor statement scoped to another product/version;
**low** = an inference from the above, labelled as such; **unverified** = no source found.

---

## 1. Short answer

1. SimHub supports all three games the project names — Automobilista 2, Assetto Corsa EVO, Le Mans
   Ultimate — but with materially different data completeness, and it says so itself.
2. For AMS2, SimHub does **not** use UDP for the main telemetry: it reads the game's shared
   memory, and the vendor's release notes show that this layout has **changed more than once**,
   including a "data reading misalignment on the last fields" bug. Any consumer that hard-codes a
   struct must version-gate it.
3. SimHub's data surface is two-tier: a normalized tier (`DataCorePlugin.GameData.*`, in plugins
   `GameData.NewData`) and a per-game raw tier (`DataCorePlugin.GameRawData.*`, "the sim's own
   structure"). For AMS2 the raw tier exposes the shared-memory member names
   (`GameRawData.mTyreCompound01.value`).
4. World position and yaw rate exist in the normalized tier (`CarCoordinates`, `OrientationYaw`,
   `OrientationYawVelocity` in deg/s), but SimHub publishes no documentation of their units,
   frame or origin — that is the single largest unverified item for our `x_m, y_m, z_m`.
5. Tyre *surface* temperature (inner/mid/outer) is **not** a normalized property; the normalized
   `TyreTemperature*` is a single per-corner value that follows the user's unit setting and, at
   least on AC, is the **core** temperature. Our 12 in/mid/out columns therefore need raw data.
6. Tyre wear is normalized but **in percent** (`100 - $prop('TyreWearFrontLeft')` in user code), so
   our 0..1 contract needs ÷100.
7. SimHub is a push source with no exposed timestamp: the recorder must stamp `t_s` itself on
   every `DataUpdate`.

---

## 2. Support matrix

Vendor's own list (fetched whole page): <https://www.simhubdash.com/supported-games/>

> "Automobilista 2 … Assetto Corsa EVO (PC only) … Le Mans Ultimate … Project Cars 2 (PC +
> Consoles) … 100+ supported games"

and, at the foot of the same page, the caveat that matters for a data-contract discussion:

> "Features support varies depending of the provided game telemetry, not all games can provide all
> the features (Data, effects, motion)."

| Game | Supported | Since (evidence) | What SimHub itself says about that game's data | Confidence |
|---|---|---|---|---|
| Automobilista 2 | yes | no AMS2 note in the archive's oldest release (7.4.0, 2021-06-12), so support predates it (inference); earliest AMS2-specific note found is 7.4.22 (2022-02-24) | reads AMS2 **shared memory**, layout versioned and updated by Reiza; "V10 Shared Telemetry format, which now support full tyre temp data (inner/middle/outer) and DRS State" | high |
| Assetto Corsa EVO | yes | 9.7.0, 2025-01-16: "**New sims** – Assetto Corsa EVO *" with footnote "* Due to the early access stage only a few data are available…" | car detection is a workaround "since it's still missing from 'official' telemetry" (9.10.14); whole telemetry replaced in AC EVO 0.6, "old replay files or older AC EVO releases won't work" (9.11.11); "AC EVO gear count now comes from the game" (9.13.6) | high |
| Le Mans Ultimate | yes | 9.2.0, 2024-02-20: "Along the awaited **Le Mans Ultimate** support…" | 100 Hz native telemetry (9.13.6); game-specific opponent data exposed as "new NCALC/JS functions" (9.11.12); configuration fixes 9.2.1, 9.13.3 | high |
| Project CARS 2 | yes (PC + consoles) | — | SimHub has a dedicated "PCARS2 UDP reader" (7.4.23: "Fix for PCARS2 UDP reader crashing on some cars"), but "Project CARS UDP channel can't be shared, SimHub mainly uses UDP for leaderboard and some advanced game info" (wiki) | high |

Release-note URLs for the table: <https://github.com/SHWotever/SimHub/releases/tag/7.4.22>,
<https://github.com/SHWotever/SimHub/releases/tag/9.4.5>,
<https://github.com/SHWotever/SimHub/releases/tag/9.7.14>,
<https://github.com/SHWotever/SimHub/releases/tag/9.7.0>,
<https://github.com/SHWotever/SimHub/releases/tag/9.10.14>,
<https://github.com/SHWotever/SimHub/releases/tag/9.11.11>,
<https://github.com/SHWotever/SimHub/releases/tag/9.13.6>,
<https://github.com/SHWotever/SimHub/releases/tag/9.2.0>,
<https://github.com/SHWotever/SimHub/releases/tag/9.2.1>,
<https://github.com/SHWotever/SimHub/releases/tag/9.11.12>,
<https://github.com/SHWotever/SimHub/releases/tag/9.13.3>,
<https://github.com/SHWotever/SimHub/releases/tag/7.4.23>,
<https://github.com/SHWotever/SimHub/wiki/SimHub-Basics----Games-config-and-troubleshooting>.

### 2.1 AMS2 is read through shared memory, and that layout moves

Three fetched release notes, in date order:

- 7.4.22 (2022-02-24): "Updated to AMS2 V10 Shared Telemetry format, which now support full tyre
  temp data (inner/middle/outer) and DRS State"
- 9.4.5 (2024-09-07): "Feat : AMS2 telemetry shared memory layout update (mSessionIsPrivate,
  mLaunchStage)"
- 9.7.14 (2025-04-09): "Fix : AMS2 data reading misalignment on the last fields (ie : mLaunchStage)"

Also 8.0.2 (2022-06-28) "AMS2 Telemetry definitions update", 7.4.23 (2022-03-16) "Updated AMS2 to
the latest telemetry definitions."

This is the strongest external evidence available for a claim the project depends on: **AMS2's
shared-memory section grows over game versions** (two named fields were *added*), and a reader that
assumes a fixed size/order fails exactly as SimHub failed — silently, on the *last* fields.
Robustness requirement (concrete): read the section version/size, reject or truncate unknown
versions, and never map a field positionally without a version check. Confidence: **high** for the
fact that the layout changed and that SimHub broke on it; **low** for which exact offsets moved
(that is `ams2-shm.md`'s job).

Note also 8.2.2 (2023-02-17): "Some improvements on valid lap checking (AMS2, PCars2)" — lap
validity for AMS2 is *computed by SimHub*, so it is not necessarily a game-published flag there.

### 2.2 Project CARS 2 vs AMS2 in SimHub

They share an engine family and SimHub has both a shared-memory path and a "PCARS2 UDP reader"; 9.7.3
(2025-02-10) "Fix : Project cars 1 telemetry reading was broken" shows PCARS 1 is a separate reader
again. **Unverified:** whether SimHub's PCARS2 UDP reader can be pointed at AMS2, and whether AMS2's
own UDP telemetry is complete enough for our columns (that is `udp-fallback.md`'s question).

---

## 3. Data rates and the update model

1. **Vendor minimum, stated for a data feed:** "SimHub requires a minimum of 60Hz data for a correct
   fidelity. Higher rates are allowed and Extra packets may be ignored if needed."
   — <https://manual.simhubdash.com/external-sim-integration> (page also says the feature is "in
   beta. Some breaking changes in the telemetry 'contract' may still occur" and is "available
   starting from Simhub 9.11.5"). Confidence **high** for what SimHub asks of a feed, **low** as a
   statement about its own plugin tick.
2. **Native rates per game, as observed by SimHub's low-latency motion path** (9.13.6, 2026-11-20):
   > "Motion now reads telemetry as the game produces it. That's 400 Hz in ACC, 333 Hz in AC and AC
   > EVO, 100 Hz in rF2 and LMU, and 360 Hz for iRacing suspension. … Motion gets each sample as it
   > comes in, without waiting for the next SimHub update, skipping samples or reading them twice."

   Two things follow: LMU's own telemetry is 100 Hz and AC EVO's is 333 Hz (so 60 Hz sampling loses
   information there), and there **is** a separate, slower "SimHub update" path — the one plugins
   see. Confidence **high** for the quoted rates, **medium** for "the plugin path is that slower
   path" (the quote implies it).
3. **Dash/binding refresh:** "the formula will be evaluated for each data refresh incoming from the
   game up to the display refresh rate (~60 FPS)"
   — <https://github.com/SHWotever/SimHub/wiki/Dash-Studio---Bindings>. Confidence **high**.
4. **Plugin tick rate:** the vendor documents no Hz for `DataUpdate`. A long-standing community
   write-up that is otherwise detailed says a plugin's `DataUpdate` "should run in well under 1/60
   second" and refers to a "60Hz launch rate"
   — <https://blekenbleu.github.io/static/SimHub/>. Confidence **medium**; the driver must measure
   it (see §8).
5. **AMS2's own rate is not stated in any source that could be fetched.** Confidence **unverified**.

Consequence for the contract: 60 Hz is consistent with SimHub's stated minimum, but SimHub is a
*push* source: samples arrive on SimHub's schedule, and no sample carries a game timestamp in the
public data model. The recorder must timestamp on receipt and record the arrival interval, and it
must not assume uniform spacing.

---

## 4. Two data tiers — normalized vs raw

The plugin SDK's own demo file (`User.PluginSdkDemo`, mirrored verbatim in a public plugin repo at
<https://raw.githubusercontent.com/amblipijido/simhub-flag-light-plugin/main/DataPluginDemo.cs>)
documents the contract:

> "/// Called one time per game data update, contains all normalized game data,
> /// raw data are intentionnally "hidden" under a generic object type (A plugin SHOULD NOT USE IT)"
>
> "public void DataUpdate(PluginManager pluginManager, ref GameData data)"

and

> "/// This method is on the critical path, it must execute as fast as possible and avoid throwing
> any error"

So: **normalized tier** = `GameData.NewData` (`StatusDataBase`), consistent names across games;
**raw tier** = per-game object, reachable from NCalc/JS as `GameRawData.*`, and it is what the UI
exposes when the user ticks "Show game specific properties ('rawdata')"
(<https://www.simhubdash.com/community-2/simhub-support/acc-flags-not-working-properly-2/>:
"These are not external data/properties from a file … they are directly available inside simhub as
'available properties' specifically for ACC (you need to check the box 'Show game specific
properties ('rawdata')' - to see them in the list)."). Confidence **high**.

**For AMS2 the raw tier carries the shared-memory member names.** A user formula for AMS2 tyre
compounds, fetched at
<https://www.simhubdash.com/community-2/projects/dashboard-help-colour-change-based-on-tyre-compound/>:

> "if( [GameRawData.mTyreCompound01.value] = 'Soft', 'red ', if( [GameRawData.mTyreCompound01.value]
> = 'Medium', 'yellow', …"

That `.value` wrapper plus `m…` member names is the practical route to every `$pcars2$` field we
need, without writing a shm reader — at the cost of depending on SimHub's raw object shape.
Confidence **medium** (user code, not vendor documentation).

---

## 5. Per-column provenance for the canonical CSV

Legend: "not provided" / "not found" mean *no fetched public artefact shows such a property* — not
proof of absence (see §8 item 1). "raw" = reachable only/also through `GameRawData.*`.

| Canonical column | SimHub normalized (`GameData.NewData`) | Evidence and quotation | Raw fallback | Confidence | Driver must confirm |
|---|---|---|---|---|---|
| `t_s` | **not provided** | SDK: `DataUpdate(… ref GameData data)` is the only sample hook; no timestamp member appears in any fetched doc | — | high (absence in docs, not proof of absence) | that no timestamp property exists in the in-app list; then stamp locally |
| `lap_dist_m` | *`GameRawData.LapDistance`*, `TrackLength` | "Didn't find a ready-made function for it … [GameRawData.LapDistance] … [GameRawData.LapDistance]/[TrackLength]" — <https://www.simhubdash.com/community-2/simhub-support/remaining-lap-distance-in-dashboard/> | same | medium | metres? wraps at lap end? present on AMS2? |
| `x_m, y_m, z_m` | `CarCoordinates` | JS: "var coords = data.NewData.carCoordinates; var rot = data.NewData.OrientationYaw" — <https://www.simhubdash.com/community-2/dashboard-templates/forza-horizon-gps-maps-for-simhub/> | AMS2 shm position member (`ams2-shm.md`) | medium for existence, **unverified** for frame/units/origin | log both `CarCoordinates` and the raw shm position for one lap and compare; also whether SimHub rescales for track maps |
| `speed_kmh` | `SpeedKmh` (also `SpeedLocal`, `FilteredSpeedLocal` — i.e. there are filtered variants; take the unfiltered one) | wiki: "format([DataCorePlugin.GameData.NewData.SpeedKmh],'0')" — <https://github.com/SHWotever/SimHub/wiki/Custom-Arduino-Hardware-Support>; filtered variant: "`[DataCorePlugin.GameData.NewData.FilteredSpeedLocal] > 100`" — <https://github.com/SHWotever/SimHub/wiki/NCalc-scripting---Introduction>; plugin: "data.NewData.SpeedKmh (double) Total car speed in km/h" — <https://raw.githubusercontent.com/mherbold/MairaTyphoonWindSimHubPlugin/main/MairaWindPlugin.cs> | — | high | that `SpeedKmh` is unfiltered in the installed version (the twin `Filtered…` property shows filtering exists in this data model) |
| `throttle` | `Throttle` | "format([DataCorePlugin.GameData.NewData.Throttle], '0')" — <https://mellydesigns.wordpress.com/portfolio/bmw-e36-simulator/> | — | medium (user formula; no unit given) | 0..1 vs 0..100 |
| `brake` | `Brake` (assumed naming) | no fetched artefact | — | **unverified** | read off in-app property list; scale |
| `clutch` | `Clutch` (assumed naming) | no fetched artefact | — | **unverified** | as above |
| `steering` | *steering input* standardized only in **9.13.4** (2026-11-11): "Added many new standardized properties (… steering input …), also available to External Sims" | <https://github.com/SHWotever/SimHub/releases/tag/9.13.4> | AMS2 shm steering (`ams2-shm.md`) | medium | exact property name + sign; older SimHub has no standardized steering |
| `gear` | `Gear` | wiki: "isnull([DataCorePlugin.GameData.NewData.Gear],'N')"; "return the gear like this '[4]'" — <https://github.com/SHWotever/SimHub/wiki/NCalc-scripting---Introduction> | AMS2 shm gear (`ams2-shm.md`) | high for existence, **unverified** for reverse/neutral encoding | whether neutral/reverse arrive as `0/-1`, as strings `N`/`R`, or as null |
| `rpm` | `Rpms` | wiki: "[DataCorePlugin.GameData.NewData.Rpms] / 1000" — same page | — | high | nothing |
| `max_rpm` | **unverified** | not among the properties standardized in 9.13.4's list | AMS2 shm max-rpm field (`ams2-shm.md`) | **unverified** | whether a normalized max-rpm property exists; else take raw |
| `lat_g, long_g` | `AccelerationSway` (lateral), `AccelerationSurge` (longitudinal) exist | user code uses `$prop('AccelerationSurge')`/`$prop('AccelerationSway')` — <https://github.com/blekenbleu/SimHub-Profiles/blob/main/RaceRoom%20Racing%20Experience%20-%20RRShakers.siprofile> | AMS2 shm local acceleration (`ams2-shm.md`) | medium for existence, **unverified** for units and axis signs | units (g vs scaled), and which of sway/surge is +left/+braking. One community note claims `AccelerationSurge/Sway` are "±10x GameRawData.Physics.AccG01-3", but the page returned HTTP 403, so it could not be read — treat as a lead only |
| `yaw_rate_dps` | `OrientationYawVelocity` | "data.NewData.OrientationYawVelocity (double, degrees/second) … Positive = turning right, negative = turning left" — <https://raw.githubusercontent.com/mherbold/MairaTyphoonWindSimHubPlugin/main/MairaWindPlugin.cs> | AMS2 shm angular velocity (`ams2-shm.md`) | medium (third-party comment restating the SDK) | sign against the game's own value; whether SimHub derives it (the same file notes older versions derived yaw from `OrientationYaw` changes) |
| `wheel_rps_fl/fr/rl/rr` | **not found** | no fetched artefact shows a normalized wheel-speed property | `GameRawData.*` per game; AMS2 shm wheel speed (`ams2-shm.md`) | **unverified** (absence in what was fetched) | search the in-app list for wheel speed/rotation; likely raw only, and unit (rad/s vs rev/s) is `ams2-units-and-signs.md`'s problem |
| `tyre_temp_fl/fr/rl/rr_c` (surface) | `TyreTemperatureFrontLeft` … exist, **but** they follow the user's unit and on AC are the core temperature | "SimHub's `TyreTemperature*` is the core"; "`TyreTemperature*` follow `TemperatureUnit`" — <https://github.com/xorob0/OpenDash/issues/556> | AMS2 shm per-wheel temps (`ams2-shm.md`) | medium | for AMS2: is the normalized value a surface temp, a core temp, or an average; and °C vs °F conversion is on us |
| `tyre_temp_*_in/mid/out_c` (12 cols) | **not provided** | no normalized tri-zone property in any fetched artefact; SimHub only gained inner/middle/outer when AMS2's own format did (release 7.4.22) | AMS2 shm per-wheel tri-zone temps (`ams2-shm.md`) | medium for AMS2, high that it is not normalized | confirm the three raw fields per wheel and their order |
| `tyre_wear_fl/fr/rl/rr` | `TyreWearFrontLeft` … exist, **in percent** | "root.T1 = (100-$prop('TyreWearFrontLeft'))" — <https://www.simhubdash.com/community-2/dashboard-templates/tyre-wear-estimate/> | AMS2 shm wear (`ams2-shm.md`) | medium-high for existence and 0..100 scale | divide by 100 for our 0..1 contract; confirm direction (100 = new) |
| `fuel_l` | a computed fuel property exists (`DataCorePlugin.Computed.Fuel_Percent`); a normalized `Fuel` name appears only in a page that refused the request | fetched: "format([DataCorePlugin.Computed.Fuel_Percent], '0')" — <https://mellydesigns.wordpress.com/portfolio/bmw-e36-simulator/>. The name `[DataCorePlugin.GameData.NewData.Fuel]` comes only from a search excerpt of <https://www.overtake.gg/threads/download-removed-deleted.121578/page-79> (HTTP 403, not readable) | AMS2 shm fuel (`ams2-shm.md`) | **unverified** (name and unit) | exact property name, and whether it is litres, a fraction of capacity or a percentage; log alongside the raw shm value |
| `lap_valid` | **not provided** as far as could be verified; SimHub computes validity internally | 8.2.2 "Some improvements on valid lap checking (AMS2, PCars2)" | AMS2 shm has flags (`ams2-shm.md`) | **unverified** | whether any property exposes it; otherwise derive and mark ours as derived |

Notes that apply to the whole table:

- Property paths appear both as `DataCorePlugin.GameData.NewData.X` (plugin/wiki style) and
  `DataCorePlugin.GameData.X` (issue/UI style). Both shapes occur in fetched sources; the exact
  spelling in the installed version must be read from the in-app "Available properties" panel.
- Calibration of the evidence: the *vendor's own wiki* examples confirm only `SpeedKmh`,
  `SpeedLocal`/`FilteredSpeedLocal`, `Rpms`, `Gear` and `IsInPit`. Every other normalized name above
  rests on third-party artefacts (plugin source, issue thread, user formulas) — real, compilable
  evidence, but not a vendor contract, hence at best **medium**.
- The `null` case is a real state, not zero: SimHub exposes `isnull(...)` for exactly this reason
  (wiki NCalc pages), and the OpenDash issue's "Done when" is "No zero is drawn where nothing is
  published." Our contract's "missing value is empty, never zero" matches SimHub's own discipline.

---

## 6. Getting the data out of SimHub (five options, with evidence)

1. **UDP forwarding** — only for games whose telemetry *is* UDP, and one consumer per port:
   > "However UDP data can be received by only one application." … "Port forwarding possibility is
   > only available for games using basic 'send and forget' UDP packets." … "Please note a few games
   > like Project cars, or Gran Turismo can't have their port changed in the game."
   — <https://github.com/SHWotever/SimHub/wiki/Sharing-UDP-data-with-other-applications>.
   For PCARS2/AMS2 the wiki says SimHub "mainly uses UDP for leaderboard and some advanced game
   info", so forwarding does **not** give us the frame data. Confidence **high**.
2. **Plugin SDK** — the supported way to get normalized + raw data at the update rate into our own
   process: implement `IPlugin, IDataPlugin`, receive `DataUpdate(PluginManager, ref GameData)`, and
   write our own socket/file. SDK demos: "The demo projects are located in
   `C:\Program Files (x86)\SimHub\PluginSdk`", with the vendor's own warning: "The SDK is limited to
   the core of Simhub as demonstrated in the examples. Simhub is a living project, and reusing
   undocumented components is not blocked but can lead to broken plugins after a Simhub update."
   — <https://github.com/SHWotever/SimHub/wiki/Plugin-and-extensions-SDKs>. Plugins are `.dll`s
   placed in the SimHub install folder (default `C:\Program Files (x86)\SimHub`), which is also
   where the executable lives (<https://github.com/SHWotever/SimHub/wiki/Command-line-interface>).
   Confidence **high**.
3. **Custom serial device** — works but is throttled: "Define the **maximum** frequency at which the
   message must be sent … Free SimHub version is limited to 10Hz."
   — <https://github.com/SHWotever/SimHub/wiki/Custom-serial-devices>. Not viable for 60 Hz.
   Confidence **high**.
4. **Web server / maps pages** (`http://127.0.0.1:8888/…`, JS objects `data.NewData.*`) — exists
   (forum thread above) but no vendor documentation of a machine-readable endpoint was found.
   **Unverified**, do not design on it.
5. **Replay files** — the CLI can start a replay from a `.telemetry` file
   (`-startreplay AssettoCorsa "20191023_203048.telemetry"`), so SimHub can record; the format is
   undocumented publicly. **Unverified**; useful only as a debugging aid.

Also useful: SimHub has a stable per-game code — `-switchgame GameCode`, example `AssettoCorsa`, and
"Game codes can be found in `C:\Program Files (x86)\SimHub\PluginsData` Every game used get a folder
created with its own code" — and a normalized property `DataCorePlugin.CurrentGame` used in user
formulas (`if([DataCorePlugin.CurrentGame]='CodemastersDirtRally',…)`). That is the natural key for
our `game` column and for keying anything by game+track+layout. Confidence **high** for the CLI
codes, **medium** for the `CurrentGame` property (user formulas only).

---

## 7. Concrete requirements this evidence implies for the recorder

1. **Two adapters, one file format.** `$pcars2$` direct reader for AMS2 (no third party in the path,
   full in/mid/out temps), SimHub plugin adapter for other games. Every column row in §5 must carry
   a `source` tag in the file header (`shm` / `simhub-normalized` / `simhub-raw`), because the same
   column will differ in precision and derivation depending on the adapter.
2. **Version-gate everything from a game.** AMS2's shared-memory format changed at least twice
   (2022: "AMS2 V10 Shared Telemetry format"; 2024: two fields added, `mSessionIsPrivate`,
   `mLaunchStage`) and SimHub's own reader then broke "on the last fields"; for AC EVO a telemetry
   replacement made "old replay files or older AC EVO releases" useless. Record `game`, game build,
   telemetry format version, SimHub version (9.13.8 at time of writing) in the sidecar/header, and
   refuse to emit rows when the version is unknown.
3. **Normalize only after recording.** Store the source value plus its unit, then convert to the
   canonical column. Tyre wear is the concrete case (SimHub percent → our 0..1); temperatures follow
   the user's `TemperatureUnit` setting; accelerations have no documented unit.
4. **`t_s` is ours.** SimHub pushes without a timestamp; stamp on `DataUpdate`, and also record the
   inter-sample interval so a later analysis can see pauses (SimHub's own property values go blank
   in menus/replays — see §8 item 5).
5. **Missing is empty.** Use `isnull()` semantics: never coerce a null property to 0, and log a
   per-column null count in the file header so "this game never provided lat_g" is visible offline.
6. **Do not build the 12 in/mid/out columns on SimHub for any game** unless that game's raw data
   exposes them: the normalized tier has one temperature per corner, and it is a core temperature.
7. **Pin the SimHub version for the plugin adapter**, and treat an upgrade as a format change: the
   vendor warns that undocumented components can break after an update, and 9.13.4 alone added a
   batch of standardized properties (including "steering input") that older versions do not have.

---

## 8. What could not be verified (do not treat as true)

1. **The installed "Available properties" list.** It is an in-app panel; no vendor-published export
   could be found. Every "not provided" above means *not found in fetched public
   artefacts*, not *does not exist*. The driver must open the panel with "Show game specific
   properties ('rawdata')" ticked, on a loaded AMS2 session, and record the list.
2. **`CarCoordinates` semantics** (units, handedness, origin, whether it is the shm value or a
   track-map-friendly transform) and whether it is populated for AMS2 at all. No vendor statement
   found.
3. **The plugin `DataUpdate` rate.** Vendor-documented nowhere; ~60 Hz comes from a community page.
   Must be measured (log arrival deltas for 10 minutes of driving).
4. **AMS2's native telemetry rate** (as consumed by SimHub) and **whether SimHub drops AMS2 samples**
   at 60 Hz. Unverified; measure as in 3.
5. **Pause/menu/replay behaviour.** A secondary source says "SimHub only fills the property values
   while the game is running and un-paused with a car loaded, so a main-menu or replay state shows
   blanks" (<https://simracercentral.com/simhub-property-list-cheat-sheet/>); this could not be confirmed
   from vendor material. The plugin-side signal that *can* be relied on is `data.GameRunning` in the
   SDK demo. Confirm which properties go stale vs null during a pause.
6. **Units of `AccelerationSway`/`AccelerationSurge`.** The community page that claims "±10x
   GameRawData.Physics.AccG01-3" returned HTTP 403, so only a search excerpt was available, not
   a fetched quotation. Treat the ×10 claim as a lead.
7. **`Fuel` unit** (litres vs fraction vs percent) and **`max_rpm` property name** — both unresolved
   from fetched sources; both must come off the in-app list.
8. **Wheel speed/rotation in normalized data** — not found; if it truly is absent, `wheel_rps_*`
   must always come from raw data, and its unit is then `ams2-units-and-signs.md`'s question.
9. **`lap_valid` exposure** — SimHub computes validity for AMS2/PCARS2 (release note 8.2.2) but no
   property name for it was found.
10. **Licensing**: whether reading SimHub data through a plugin requires a paid licence, and whether
   redistribution of recorded data is restricted, was not verified — the driver should read the
    licence text before shipping a plugin-based adapter.
11. **Anything about AMS2's shared-memory field names/offsets** beyond the two names quoted from
     release notes (`mSessionIsPrivate`, `mLaunchStage`) — that belongs to `ams2-shm.md`, not to this document.

---

## 9. Measured on the rig — 2026-11-29, same lap through both sources

Two Sim Coach instances recorded one drive: native `$pcars2$` (`--source native`) and the SimHub
bridge with the v0.1.28 + L4/L5 plugin. Compared at every 25 m of `lap_dist_m` (1,000 points) over
the first full lap. This closes four of §8's open items and opens two smaller ones.

| Channel | Result | Consequence |
| --- | --- | --- |
| `speed_kmh` | identical, corr 1.000, median diff 0.003 | — |
| `steering` (`SteeringInput`) | identical, same sign and range (−0.69..0.65) | the `SteeringInput` guess is right; no conversion |
| `rpm`, `max_rpm`, `fuel_l` | identical | — |
| `yaw_rate_dps` | corr 0.983, spread ratio 0.99 | slightly smoothed, usable |
| `throttle`, `brake` | SimHub **0–100 %** (spread ratio 99.98 / 99.73) | ÷100 |
| `lat_g` (`AccelerationSway`) | **m/s²**, sign correct (ratio 9.81) | ÷9.81 |
| `long_g` (`AccelerationSurge`) | **m/s² and inverted** (ratio 9.77, corr **−0.977**) | ÷ −9.81 |
| `gear` | SimHub sends **text** (`"N"`, `"R"`, `"1"`…`"6"`); `Convert.ToDouble` dropped N and R | map N→0, R→−1 |
| `x_m`, `y_m`, `z_m` | `CarCoordinates` **empty for AMS2** | a track map for AMS2 must come from native |
| wheel speeds, tyre temps/wear, weather, damage, brake bias, compounds | not sent by the plugin | native stays the better AMS2 source |

Stream quality:

- **Rate:** 58.2 Hz through SimHub against 45.0 Hz native, but **3,911 of 27,903 datagrams (14 %) were
  exact repeats** — SimHub ticks at 60 Hz while the game updates ~45 times a second. Repeats carry no
  information and inflate the row count and the measured rate; both the plugin and the receiver drop
  them.
- **Pause:** SimHub keeps calling `DataUpdate` while the game is paused. The SimHub instance's out-lap
  read 79.4 s against native's 2.0 s and its timed lap 461.708 s against 460.182 s — the frozen frames
  were recorded as driven time. `GameData.GamePaused`/`GameInMenu` must ride on every frame.
- **The folder a paused game opens (v0.3.35, the rig's §5, answered).** Two things, and neither is a
  window recording a menu. *A bridge that stops sending when the game pauses* — the shape the rig's
  `v0.3.34` log shows, *"the game is paused or in a menu; no new datagram until it resumes (1.5 s)"*, and
  what `DataUpdate`'s own early return on `GameRunning` produces — cannot open a folder in the menu at
  all: no datagram arrives, so no frame does. *A bridge that keeps sending frozen frames* is believed
  live **unless it carries `paused`/`in_menu`** (v0.1.29 and later do; an older build sends neither, and
  the adapter then declares "no pause detected" rather than guessing). What the rig saw —
  `2026-12-09_1051_…` with **1 row, 0 laps** — is a **session boundary**: the identity changed a moment
  after a folder opened (the change is a new key, so the old folder is closed and a new one opened), and
  the old folder kept the one row it had. v0.3.35 removes it: a close with fewer than
  `ingest.service.MIN_DRIVE_ROWS` rows and no finished lap record is not a drive (`_is_empty`), the same
  rule C4 already applied to a folder with no rows at all. The delete is `_remove_empty_folder`: on the
  rig on 2026-12-17 another process held that folder's `session.json` open and Windows refused it, so it
  is tried `EMPTY_DELETE_TRIES` times, and a folder still there is marked `session.discard` and deleted
  at the next start (`ingest.lifecycle.remove_discarded`). The session-end after-work starts only for a
  folder that stays (`Recorder.close(after_work=False)`, then `start_after_work`).
- **Game name:** native `AMS2`, SimHub `Automobilista2`; the session folder and the identity key split
  on it. The receiver maps the measured spelling to the native id and records the raw name in
  `channels.json`.

Still unverified after that drive: `TrackPositionMeters` against native `lap_dist_m` at a known point
(the lap split worked, but no point-by-point comparison was made), and whether `CarCoordinates` is
populated for ACE or LMU. Both are cheap to check on the next SimHub drive.

## 10. Sources actually fetched

Vendor — site, wiki, manual, releases, installer:
- <https://www.simhubdash.com/supported-games/> (full game list and the "Features support varies…" caveat)
- <https://www.simhubdash.com/> (front page: "100+ Supported games See complete list")
- <https://github.com/SHWotever/SimHub/wiki> (git clone of the wiki, commit e44fc48, 2026-06-24; pages
  cited: `Plugin-and-extensions-SDKs`, `Sharing-UDP-data-with-other-applications`,
  `SimHub-Basics----Games-config-and-troubleshooting`, `Dash-Studio---Bindings`,
  `Custom-serial-devices`, `Custom-Arduino-Hardware-Support`, `Command-line-interface`,
  `NCalc-scripting---Introduction`, `NCalc-scripting`)
- <https://manual.simhubdash.com/external-sim-integration> (60 Hz minimum; unit/direction comments;
  beta contract)
- <https://api.github.com/repos/SHWotever/SimHub/releases> (239 releases, 7.4.0 → 9.13.8; bodies
  quoted in §2, §3)
- <https://www.simhubdash.com/official/SimHub.9.13.8.zip> (240,502,784 bytes, last-modified
  2026-11-24; inside it is a single entry `SimHubSetup_9.13.8.exe` — the installer was **not**
  extracted: it is an Inno-Setup-style Delphi executable and no extractor for it was available, so the
  in-app property list and the shipped SDK demos stayed unread, see §8 item 1)

Vendor forum (vendor-hosted, user-authored code):
- <https://www.simhubdash.com/community-2/simhub-support/remaining-lap-distance-in-dashboard/>
  (`GameRawData.LapDistance`, `TrackLength`)
- <https://www.simhubdash.com/community-2/projects/dashboard-help-colour-change-based-on-tyre-compound/>
  (AMS2 raw `mTyreCompound01.value`)
- <https://www.simhubdash.com/community-2/simhub-support/acc-flags-not-working-properly-2/>
  (rawdata checkbox)
- <https://www.simhubdash.com/community-2/dashboard-templates/tyre-wear-estimate/>
  (`TyreWearFrontLeft`, `IsInPit`, `CurrentLap`, 100−x usage)
- <https://www.simhubdash.com/community-2/dashboard-templates/forza-horizon-gps-maps-for-simhub/>
  (`carCoordinates`, `OrientationYaw` in JS)

Third-party artefacts:
- <https://raw.githubusercontent.com/amblipijido/simhub-flag-light-plugin/main/DataPluginDemo.cs>
  (SDK demo comments, verbatim)
- <https://raw.githubusercontent.com/mherbold/MairaTyphoonWindSimHubPlugin/main/MairaWindPlugin.cs>
  (`SpeedKmh` km/h; `OrientationYawVelocity` deg/s, +right)
- <https://github.com/xorob0/OpenDash/issues/556> (normalized `TyreTemperature*` is core on AC;
  follows `TemperatureUnit`)
- <https://github.com/blekenbleu/SimHub-Profiles/blob/main/RaceRoom%20Racing%20Experience%20-%20RRShakers.siprofile>
  (`AccelerationSurge`/`AccelerationSway` in use)
- <https://blekenbleu.github.io/static/SimHub/> (plugin `DataUpdate` on a ~60 Hz tick; .NET 4.8)
- <https://mellydesigns.wordpress.com/portfolio/bmw-e36-simulator/> (`NewData.SpeedKmh`, `.Throttle`,
  `Computed.Fuel_Percent`)
- <https://simracercentral.com/simhub-property-list-cheat-sheet/> (secondary: normalized vs raw vs
  computed tiers; pause behaviour — used only where marked)

Refused / unavailable: <https://www.overtake.gg/threads/simhub-shakeit-bass-shakers-custom-4-corner-tire-slip.198455/>
and its pages (HTTP 403). Claims that rest on them are marked as leads in §5 and §8.
