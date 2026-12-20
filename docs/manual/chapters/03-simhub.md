# 03. SimHub and the plugins

SimHub is a separate program that reads many racing games. Sim Coach can take its data from SimHub
through a small plugin, which lets you record games that Sim Coach cannot read on its own. A second
plugin carries Sim Coach's values the other way, into SimHub, for the in-game overlay. This chapter
covers what the two plugins are, how to build and install them, the order in which to start things,
and what SimHub can and cannot give the app. The overlay itself is chapter 12.

## When you need SimHub

**Not for Automobilista 2 on its own.** Sim Coach reads AMS2 directly. That is the *native* source, and
it gives the most: the line round the track, the game's own lap time, weather conditions and the
game's own lap verdict.

You need SimHub for two things:

- **A game other than AMS2.** Sim Coach's own reader speaks to AMS2 only; through SimHub it can record
  any game SimHub reads.
- **A second copy of the same AMS2 drive.** With both windows running you get the drive twice,
  once per source, and the pages pair the two copies by their laps. The native
  copy stays the record: the lap's type, its validity and the weather come from it, because the SimHub
  window cannot see them.

You also need SimHub for the **in-game overlay** (chapter 12), with AMS2 or any other game.

If you drive AMS2 only and want neither the second copy nor the overlay, you can skip this chapter;
the app records without SimHub.

## What the plugin is

Only a **source** ever touches a game, and there are two of them. Each turns a game into one stream of frames, and
everything after the recorder works only on that stream. The SimHub source is the
other end of a small program called a **plugin** that runs *inside* SimHub: SimHub loads it, and it
sends what it sees to Sim Coach.

- Its name in SimHub is **Sim Coach bridge**; its description says that it streams SimHub's game data
  to Sim Coach on 127.0.0.1:8766.


- It sends one short message (a **datagram**) to `127.0.0.1:8766` for each change SimHub reports, one
  `hello` every second, and a `bye` when SimHub unloads it.
- `127.0.0.1` means "this PC", so the plugin and Sim Coach must be on the same machine. Nothing leaves
  the computer.
- There is nothing to configure in it: it has no settings page, only an on/off switch in SimHub's
  plugin list.
- The plugin also converts SimHub's numbers into the units Sim Coach records — for example SimHub's
  0–100 % pedal positions become 0–1, and its accelerations become g — so a SimHub drive and a native
  drive of the same lap hold the same kinds of numbers.

### The second plugin: Sim Coach overlay

The same folder holds a second plugin, **Sim Coach overlay** (`SimCoachOverlay.dll`). It records
nothing: it asks Sim Coach for the values only Sim Coach knows — the corner ahead, the gap to a
reference lap, the braking point — and hands them to SimHub's dashboards, and it adds a **Sim Coach**
page to SimHub's left-hand menu. The two are separate files, so either can be switched off without
touching the other. Chapter 12 covers the overlay plugin, its page and the dashboards.

Neither plugin comes **ready to run**. The `simhub\` folder holds their source, their project files and
`build.bat`, and no DLL; you build them once, and `build.bat` writes
`simhub\bin\Release\SimCoachBridge.dll` and `simhub\bin\Release\SimCoachOverlay.dll`.

## Before you build: three things on the PC

1. **SimHub itself, installed and started once.** The build needs SimHub's own files. `build.bat` finds
   them through a Windows variable called `SIMHUB_INSTALL_PATH`, and it stops if that variable is
   empty.
2. **The .NET Framework 4.8 Developer Pack.** This is Microsoft's package of the files a program is
   built against; without it `build.bat` stops before building and names the MSBuild error it would
   otherwise hit, `MSB3644`.
3. **MSBuild**, the part of Visual Studio that compiles the plugin. `build.bat` looks first in the
   documented Visual Studio 2019 Community folder and then asks Visual Studio's own locator for any
   other install. Installing Visual Studio with the **"Desktop development with
   .NET"** workload is what `build.bat` itself suggests.

## Building the plugins

Double-click **`simhub\build.bat`** inside the Sim Coach folder. A console window titled
**Sim Coach - SimHub plugin build** opens and prints:

```
  Sim Coach SimHub plugins - build
  ================================

  SimHub:  C:\Program Files (x86)\SimHub
  MSBuild: C:\Program Files (x86)\Microsoft Visual Studio\2019\Community\MSBuild\Current\Bin\MSBuild.exe
```

(the two paths are the ones on your PC.) Then it builds the two plugins one after the other: for each,
`Building SimCoachBridge.csproj` (then `SimCoachOverlay.csproj`), MSBuild's own output, and a line
`Built: <the app folder>\simhub\bin\Release\SimCoachBridge.dll` (then `…SimCoachOverlay.dll`). At the end:

```
  Built both:
    <the app folder>\simhub\bin\Release\SimCoachBridge.dll    records the drive
    <the app folder>\simhub\bin\Release\SimCoachOverlay.dll   the Sim Coach page and the overlay values
```

The script then prints the four installation steps and asks one question:

```
Copy both now? SimHub must be closed. [y/N]
```

Type **y** and press Enter to let it copy both DLLs into SimHub for you. It answers
`Copied both. Start SimHub and switch the two plugins on.`; if the plugins were there already, it first
says `Replacing the two DLLs that are already there.`

Any other answer — including just Enter — copies nothing. The build itself is finished either way, and
the window waits for a key press before it closes.

`build.bat` does not start Sim Coach and does not start SimHub. It runs MSBuild and then, only if you
answer **y**, copies two files. That is on purpose: a plugin must not install itself behind your back,
so the copy is a question and never a side effect.

Before it builds, `build.bat` may print one of two notes: `Note: no WPF reference assemblies in …; the
overlay page will not build.` or `Note: no System.Web.Extensions.dll in …; the overlay cannot read Sim
Coach's answer.` Each names a file the overlay plugin is built against that is missing from the
.NET Framework 4.8 reference folder, and says which part of the overlay plugin cannot be built without it.

## Every message `build.bat` can stop with

Each block waits for a key press, so the window stays until you have read it.

### The .NET Framework 4.8 pack is missing

```
  The .NET Framework 4.8 target pack is missing.
  MSBuild would stop with: MSB3644, reference assemblies for v4.8 not found.

  Install it with one of:
    winget install Microsoft.DotNet.Framework.DeveloperPack_4
    https://dotnet.microsoft.com/download/dotnet-framework/net48
  Then run build.bat again.
```

Install it from either line and run `build.bat` again.

### `SIMHUB_INSTALL_PATH` is not set

```
  SIMHUB_INSTALL_PATH is not set. Start SimHub once, or set it:
    setx SIMHUB_INSTALL_PATH "C:\Program Files (x86)\SimHub"
```

Start SimHub once and close it, then run `build.bat` again. If that does not help,
run the `setx` line yourself in a console window — it sets the variable to the path shown, which is
SimHub's normal install folder — then run `build.bat` again.

### SimHub's own files are not where the variable says

```
  SimHub.Plugins.dll was not found in "C:\Program Files (x86)\SimHub".
  Is that the folder with SimHubWPF.exe in it?
```

The plugin is compiled against SimHub's own files. Point `SIMHUB_INSTALL_PATH` at
the folder that holds `SimHubWPF.exe` — the folder you chose when you installed SimHub.

### MSBuild was not found

```
  MSBuild was not found. Install Visual Studio with "Desktop development with .NET",
  or run this from a Developer Command Prompt where "msbuild" is on the path.
```

Install Visual Studio with that workload, or run `build.bat` from a Developer
Command Prompt.

### The build failed

The block begins `  Build failed. The MSBuild output above is the reason;` and mentions `MSB3644`.


The reason is in the MSBuild lines above this block: an error number and the file
it comes from. If it says `MSB3644`, the .NET 4.8 pack from the first block is what is missing. The
build stops at the first plugin that fails, so a failure in `SimCoachOverlay.csproj` leaves the bridge
built and the overlay not.

### The copy failed

```
  Copy failed - usually administrator rights on Program Files.
  Copy "<the bridge DLL>" and "<the overlay DLL>"
  into "<the SimHub folder>" by hand, as administrator.
```

SimHub's folder is usually under Program Files, and copying into it needs administrator rights; the
block's own words are "as administrator". Follow the next section.

## Putting the DLLs in SimHub by hand

If the copy did not happen, do it yourself. These four steps are the whole job:

1. Close SimHub completely.
2. Copy `simhub\bin\Release\SimCoachBridge.dll` and `simhub\bin\Release\SimCoachOverlay.dll` into the
   SimHub folder — the path `build.bat` printed after `SimHub:`.
3. Start SimHub and switch on **Sim Coach bridge** and **Sim Coach overlay** (next section).
4. Start Sim Coach **first**, then SimHub, then the game.

To copy the files, use File Explorer: copy the two DLLs from the `simhub\bin\Release` folder into the
SimHub folder. Copying into a folder under Program Files needs administrator rights.

## Turning them on in SimHub

With the DLLs in SimHub's folder, start SimHub and click **Add/remove features** at the bottom left of
its window. A list headed **ENABLED FEATURES** opens. Find **Sim Coach bridge** in it — the search box
at the top finds it — switch it on, do the same for **Sim Coach overlay** if you want the overlay, and
click **Ok**. The bridge has no page of its own in SimHub's left-hand menu, so this list is the one place
it appears; the **Sim Coach** entry in the left-hand menu belongs to the overlay plugin (chapter 12).

![SimHub: Add/remove features, with Sim Coach bridge switched on.](../images/03-simhub-plugins.png)

*SimHub: Add/remove features, with Sim Coach bridge switched on.*

When the plugin loads, it writes one line to SimHub's log: `Sim Coach bridge: sending to
127.0.0.1:8766`. If it cannot open its socket it writes `Sim Coach bridge could not open its socket: `
and the reason.

## The order to start things

Start them in this order, every time:

1. **Sim Coach**, and wait for the line `[Sim Coach] open http://127.0.0.1:8765/  (Ctrl+C to stop)` in
   its console window.
2. **SimHub**, with the plugin enabled.
3. **The game.**

The reason: the SimHub window starts listening on port 8766 as it starts, and a message sent before
that is lost. The plugin also sends nothing at all
until a game is running, so there is no point starting SimHub before Sim Coach to "warm it up".

The wrong order does not break anything permanently: the plugin repeats its `hello` every second
and Sim Coach retries the port every second. But messages sent
into an empty port are counted as failures by the plugin, and it says so in SimHub's log every five
seconds: `Sim Coach bridge: send failed (` and the count. The
order above is what the app's own instructions ask for.

## Starting the SimHub window

The SimHub source runs in its own **window** — a second running copy of Sim Coach, with its own page.
The command is:

```
simcoach.bat --source simhub --port 8767 --no-browser
```

In full:

- `--source simhub` tells this window to record from the bridge, never from AMS2.
- `--port 8767` gives it a page of its own at `http://127.0.0.1:8767/`, so the native window keeps 8765.
  If 8767 is taken, the window takes the next free port and prints
  the address it uses.
- `--no-browser` stops the SimHub window from opening a second browser tab.
- Its own second screen — the read-only page for a tablet — sits at `8789` while the window is on
  8767: the offset follows the window's port.
  Chapter 11 covers the second screen.

You can also run `start.bat --source simhub --port 8767`: `start.bat` passes anything you give it
straight to the app.

### What `auto` chooses, and why it matters

A plain `start.bat` uses `--source auto`, which is the default. In `auto`
the app listens on 8766 for two seconds at start: if a bridge `hello` arrives, it records from SimHub;
if not, it records from AMS2. If port 8766 is already in use — for instance by a SimHub window you
started first — `auto` also chooses SimHub, and that window's page then shows `error: bind-failed`.

So **with the plugin running, a plain `start.bat` may choose SimHub.** The console says which source it
chose:

```
[Sim Coach] source: SimHub bridge on 127.0.0.1:8766
```

or

```
[Sim Coach] source: AMS2 shared memory
```

Read that line. If you wanted the native source and got the bridge, start again with
`--source native`. When you run both windows, start the native window with `--source native` so it
never depends on this choice.

`--simhub-port` changes the port the SimHub source listens on. The plugin always sends to 8766, so leave the option alone unless you
have changed the plugin itself.

## How to tell it is working

Three checks, in the order they become true:

1. **The console** of the SimHub window says `source: SimHub bridge on 127.0.0.1:8766`.
2. **The page** at `http://127.0.0.1:8767/` shows a live line whose dot turns green, followed by the
   game, the track and the car separated by `·`. That information can only
   come from a bridge that is talking to Sim Coach.
3. **The drives** appear on the page and in `sessions\` as usual.

Before a game is running, the line is not an error: the plugin sends nothing until SimHub has a game,
and the page says in plain words what the bridge is doing (`listening on 127.0.0.1:8766 for the
SimHub bridge (nothing heard yet)`), or `waiting for the game` when there is nothing to say.

## What SimHub adds

- **Games other than AMS2.** SimHub reads many racing games. How much of each game arrives depends on
  what that game provides to SimHub.
- **A pause that is a pause.** SimHub keeps calling its data update while the game is paused, so the
  plugin marks each message as paused and the app drops those frames instead of recording them as
  driving time.
- **A second copy of an AMS2 drive.** The two windows write two folders for the same laps and the pages
  pair them. The native copy is the record for type, validity and weather.
- **Reasonable numbers.** The plugin converts SimHub's units on the way out, so both sources record the
  same kinds of values.

## What SimHub cannot give

These are limits of the bridge, not faults. Each one is visible on the pages, and each is worth knowing
before you wonder why a drive looks different from a native one.

- **No position, so no track map, for AMS2.** SimHub's position data is empty for AMS2, so a drive
  recorded through SimHub has no `x`/`z` positions. On such a drive the Lines tab has no track to draw:
  it shows the lap as a straight strip from the start line to the end, and the page says that this
  recording has no x/z positions. The ideal lap's line cannot be drawn on that drive either; the page
  then names a drive that has it, or says that the line cannot be drawn here and why.

- **No game time.** Only the native source picks up the time AMS2 itself reports for a lap. A drive
  recorded through SimHub shows the app's own measurement everywhere.
- **Lap validity only if SimHub exposes it.** The plugin can send a lap-valid flag only if the
  installed SimHub publishes one (`IsLapValid` or `LapValid`). When it does not, every lap is recorded
  as valid and the drive's `channels.json` records `"lap_validity": "unknown"` rather than a verdict. On
  one drive, AMS2 marked four laps invalid while the bridge marked all six valid — which is why the
  native copy is the record.
- **No weather.** The SimHub window cannot see the weather, so conditions on a drive recorded only
  through SimHub are unknown.
- **Corner names only for tracks the app knows.** Names come from stored tables matched by game, track
  and layout; where no table matches, corners are `T1`, `T2`, ….

## Two windows on one PC

- Each window is a separate copy of Sim Coach with its own page, its own source and its own **End
  session** button. Ending the drive in one window does not end it in the other.
- Both write into the same `sessions\` folder, one folder per drive.
- The app can notice by itself that a game has gone: for AMS2 it asks the process table and lets go
  after ten seconds of absence. For any other game it cannot ask, because AMS2 is the only game whose
  process the app knows, and without that answer the window never lets go of the drive by itself. So
  with another game,
  press **End session** when you stop, and close the game after that. Chapter 04 covers End session.
- A bridge that goes silent — SimHub closed, the plugin switched off, the game gone — is noticed on its
  own: when the game's process is gone the page's live line says `the game is not running`, and while
  the game is still there the line ends with `error: dropout`.

## When something goes wrong

The page's live line ends with `error: ` and a short code. The page shows only the code; the app's
full sentence for it appears on the second screen when its status item is switched on (chapter 11).
The codes the SimHub source can produce:

| On the page | The app's full sentence | What it means |
| --- | --- | --- |
| `error: bind-failed` | `cannot listen on 127.0.0.1:8766 (...). Another Sim Coach is probably running; the bridge keeps sending, this receiver retries every second.` | Another copy of Sim Coach already listens on 8766. Close it, or give this window a different `--simhub-port` **and** change the plugin to match. |
| `error: dropout` | `no datagram from the bridge for … s; is SimHub running and the plugin loaded? (gaps in a recording are normal; this is silence at the socket)` | SimHub is closed, the plugin is switched off, or the game has no data. Check the plugin is enabled. |
| `error: wrong-version` | `the bridge sends wire format v…; this receiver speaks v1. Is the plugin a newer build than the app?` | The plugin was built from a newer source than the app. Rebuild it from the app's own `simhub\` folder. |
| `error: oversize-datagram` | `a …-byte datagram from the bridge was dropped; this receiver accepts 8192` | A message larger than the receiver accepts. The plugin never sends more than 8192 bytes, so another program, or a changed plugin, is sending to 8766. |
| `error: no-hello` | `frames are arriving but no hello has named the game yet` | Data is reaching Sim Coach from the plugin, but the plugin has not yet said which game it is looking at. It resolves within a second of the game starting; if it stays, SimHub has no game. |
| `error: recv-failed` | `UDP receive failed on 127.0.0.1:8766: <the system's reason>` | The receiver could not read its own socket — a Windows or network fault rather than a SimHub one. Sim Coach retries; if it repeats, restart the window. |
| `error: bad-datagram` | for example `… datagram is not JSON …` | Something other than the plugin is sending to 8766, or a message was truncated. |

Two more places to look: `sessions\<the drive>\channels.json` records which channels actually arrived
and `"lap_validity"` for the drive, and SimHub's own log carries the
plugin's lines.

## Removing the plugins

Close SimHub, delete `SimCoachBridge.dll` from the SimHub folder, and start SimHub again. Nothing
else was installed for the bridge: it is one DLL, and it only sends messages — it writes no files of its own. Sim Coach keeps working; it simply has no SimHub source until you
build the plugin again.

The overlay plugin is removed the same way, by deleting `SimCoachOverlay.dll`; its dashboards are
separate folders in SimHub's `DashTemplates` (chapter 12 says which).
