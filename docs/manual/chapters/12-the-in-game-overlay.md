# 12. The in-game overlay

The pages show where the time went once you have stopped. The **overlay** shows what Sim Coach knows
while you drive, drawn over the game itself: the corner ahead and its name, the gap to a reference lap,
the distance to that lap's braking point, the pit lane, your pedals and speed, and a map of the track
whose dots light up like a wheel's shift lights.

The overlay is drawn by **SimHub**, not by Sim Coach. Sim Coach works the values out; a second SimHub
plugin, **Sim Coach overlay**, asks for them and hands them to three SimHub dashboards that ship with
the app. Speed, gear, revs and pedals come from SimHub itself; everything about corners, laps and the
reference comes from Sim Coach.

## What you need

* **SimHub**, installed and started once (chapter 03).
* **Both plugins built and copied into SimHub.** `simhub\build.bat` builds the recording bridge and the
  overlay plugin together and copies both when you answer **y** (chapter 03).
* **Sim Coach running**, with the window the overlay asks: the native window on port 8765 unless you
  change the address (below).
* **For the map: Automobilista 2**, and SimHub's own map file for the track. SimHub keeps those files in
  its `PluginsData\Automobilista2\MapRecordsCloud` folder (and `MapRecords`); Sim Coach only reads them.

The recording does not need the overlay, and the overlay never changes what is recorded. Switching the
overlay plugin off in SimHub leaves the bridge and every drive exactly as they were.

## Switching the plugin on

Start SimHub, click **Add/remove features** at the bottom left, and switch on **Sim Coach overlay** in
the list, beside **Sim Coach bridge**. Its description there reads *Sim Coach's coaching values over
SimHub, with a page that says whether they are arriving.* Click **Ok**.

Once it is on, **Sim Coach** appears in SimHub's left-hand menu, with its own page (next section).
When the plugin starts it writes a line to SimHub's log beginning `Sim Coach overlay: ready: asking`,
followed by the address and how often it asks.

## The Sim Coach page in SimHub

Click **Sim Coach** in SimHub's left-hand menu. The page, headed **SIM COACH OVERLAY**, has four parts.

### Talking to Sim Coach

* **Ask Sim Coach for its values** — the plugin's own switch. Off, the overlay shows only SimHub's own
  numbers, and its sentence reads `the Sim Coach overlay is switched off`. It takes effect at once.
* **Address** — where Sim Coach answers. The default is
  `http://127.0.0.1:8765/api/overlay/state`, the native window. The address has to be on this PC
  (`127.0.0.1` or `localhost`), plain `http://`, and must name the overlay values rather than the front
  page; anything else is refused with a sentence that says why, and the previous address stays in use.
* **Ask every (ms)** — how often the plugin asks: 250 ms by default, four times a second. Anything from
  200 to 5000 ms is accepted; a number outside that is brought back into it, and the page says which
  value it used.
* **Say it is stale after (ms)** — how long without an answer before the overlay stops showing Sim
  Coach's values: 2000 ms by default, from 500 to 30000 ms.

**Save these settings** keeps them (SimHub stores them with the plugin); a changed address or number is
used after Save. **Ask Sim Coach now** asks at once. **Restore the defaults** puts all four back and
saves them.

**When you record a game other than AMS2**, only the SimHub window records it, so point the address at
that window: `http://127.0.0.1:8767/api/overlay/state`.

### Is it working?

The first line says the state in one sentence:

| The page says | What it means |
| --- | --- |
| `Sim Coach is answering, the game is running and it is recording.` | All is well. |
| `Sim Coach is answering, but it is not recording: the game is off or it has not seen it yet.` | Sim Coach is up; start the game, or drive out of the pits. |
| `Sim Coach is not running, or nothing is listening at that address. Start Sim Coach, then SimHub, then the game.` | Start Sim Coach, or check the address. |
| `Sim Coach answered, but the overlay cannot read the answer. …` | Something else is answering at that address. The reason and the whole reply are shown below it. |
| `The Sim Coach values are switched off for this overlay.` | The switch at the top is off. |

Under it: the address and timings in use, when the last answer came and how often SimHub is updating,
how many times the plugin has asked and how many answers and failures there were, the names the last
reply carried, `Sim Coach has no value yet for: …` when some values are still unknown (those elements
then show nothing), what Windows said when a request failed, and the last reply exactly as it arrived.

### Buttons on your wheel

Two SimHub actions you can put on a wheel button or a button box, like any other SimHub action:

* **Sim Coach: ask now** — asks Sim Coach at once.
* **Sim Coach: open the app** — opens Sim Coach's own page in the browser, on the same port as the
  address above.

### Property names for your overlay

A fold-out list of every value the plugin publishes, for building or changing a dashboard of your own.
They are all named `SimCoachOverlay.<name>`, for example `[SimCoachOverlay.DeltaBest]`. A number is
empty when it is unknown, and a text value says `unknown` in words — never a zero and never an old
value. The full list, with what each one means, is in `simhub\README.md`.

## Installing the three dashboards

The overlays are three SimHub dashboards in the app's `simhub\overlay\` folder. SimHub's Dash Studio
has no import for them, so a script copies them into the folder SimHub reads at its start:

1. **Close SimHub.**
2. Run **`simhub\install-overlays.bat`** as administrator (right-click it, **Run as administrator**):
   SimHub's dashboard folder is under Program Files.
3. It prints SimHub's folder, the dashboard folder and the list of dashboards it will copy, then asks
   `Copy them now? [y/N]`. Type **y** and press Enter.
4. It ends with `Copied 3 dashboard(s).` Start SimHub.

Each dashboard goes into its own folder under SimHub's `DashTemplates`, with its picture for SimHub's
list. In Dash Studio they are listed under the category **Sim Coach** by these titles:

| Title in Dash Studio | Size | What it is |
| --- | --- | --- |
| **Sim Coach overlay** | 305 × 369 | the corner card: speed, gear, the corner, the gap, the target, the brake, the pit lane |
| **Sim Coach overlay (strip)** | 640 × 64 | pedals and speed as continuous lines |
| **Sim Coach map** | 200 × 200 | the track you are on, with the shift-light dots, your car and the ghost |

Running the script again replaces the three with the copies in the app's folder; any other dashboard
is left alone. If it stops with `Copy failed - usually administrator rights on Program Files.`, run it
as administrator, or copy each `.djson` file with its `.metadata` and `.png` files into a folder of the
same name under `DashTemplates` by hand. If it says `SIMHUB_INSTALL_PATH is not set` or that there is no
`DashTemplates` folder, start SimHub once (and open Dash Studio once), close it, and run the script again.

## Putting them on screen

The three are ordinary SimHub overlays: you switch each one on, place it and size it in SimHub's
**Dash Studio**, the same way as any other overlay there. Sim Coach does not choose where they sit.

**Every reading is its own item** in the dashboard — the speed, the pit line, the brake countdown and
so on — so one you do not want can be removed in Dash Studio's editor on its own, without touching
the others.

An element whose value is not known is not drawn at all. So in the pits, before the first lap is
finished, or with Sim Coach closed, parts of the overlay are simply empty — that is the overlay saying
it does not know, not a fault.

## The corner card: Sim Coach overlay

![The corner card's picture from SimHub's dashboard list, drawn with sample values on a white background. In the game it has no background: only the words and the marks, each with a thin dark outline.](../images/12-overlay-corner.png)

*The corner card's picture from SimHub's dashboard list, drawn with sample values on a white background.
In the game it has no background: only the words and the marks, each with a thin dark outline.*

From the top:

* **Speed and gear**, from SimHub, in whole km/h. The gear **flashes red** at the rev limit (the revs
  above the game's own maximum, or SimHub's red line reached), and when the gear reads neutral with the
  clutch out at more than 20 km/h — a gear that did not go in.
* **The gear to select**, amber, under the gear: `=>3`. It shows only when all four hold: the gearbox is
  in a real neutral, you are in the braking zone of the corner ahead, you are doing at least 50 km/h,
  and the brake is pressed. It stays lit until a gear is engaged. A neutral during an ordinary
  downshift does not light it.
* **The corner ahead**: an arrow for its direction (◄ left, ► right) and its name. The names are the
  ones the Report uses. On a track the app has no stored names for, there is no arrow, because the
  direction comes from the stored names.
* **The distance to the corner's entry** in metres — and, once you are inside it, the distance to its
  exit — with the reference lap's speed at the entry on the right.
* **VS BEST and the gap** (**VS FRIEND** when the reference is a friend's lap) to the reference lap at this metre: `-0.34` ahead, `+0.34` behind. The line
  under it grows with the gap.
* **VS TARGET and the gap** to your target lap time, projected from the reference lap at this metre:
  `VS TARGET 7:28.277` on the left and `-0.34` ahead or `+0.34` behind on the right. Both are hidden
  while no target is set for this car, track and layout, or while the target is switched off.
* **BRAKE and the metres to the reference lap's braking point** for the corner ahead, in amber. In the
  last 150 m the amber bar under it fills as you close in.
* **The pit line**: `PIT LANE` or `PIT BOX`, with `LIMITER ON` in amber, **flashing** while the limiter
  is on, or `LIMITER OFF` in red (holding still) when you are in the pit lane without the limiter.
  These come from SimHub.
* **One line of plain words** when there is news: `NOT RECORDING`, or the plugin's own sentence when it
  has no values — `Sim Coach is not running`, `Sim Coach has not answered for 4.2 s`,
  `the Sim Coach overlay is switched off`.

The type is drawn without a plate behind it; readings are slightly see-through and the warnings (the
gear to select, the brake countdown, the limiter) are not.

## The strip: Sim Coach overlay (strip)

![The strip, drawn with sample values on a white background: the pedal bars on the left, then the lines.](../images/12-overlay-strip.png)

*The strip, drawn with sample values on a white background: the
pedal bars on the left, then the lines.*

* **Three pedal bars** on the left, in the order the pedals sit: clutch (sky blue), brake (orange) and
  throttle (pale green), each from 0 to 100 %.
* **Five lines**, each holding its last 150 points, drawn on top of each other: the **reference lap's
  speed** at the metre you are on (violet, hidden while there is no reference lap), **your speed**
  (white, 0 to 320 km/h), and the **clutch, brake and throttle** in the bars' colours.

Where the white line runs under the violet one, you are slower than the reference at that point of the
track.

## The map: Sim Coach map

The map draws the track you are on from SimHub's own map file for the layout, as a ring of up to 216
dots. Sim Coach picks the file by the track's length and sends the outline as you drive, so the one
dashboard follows you from track to track; you do not choose a map.

* **Your car** is the white dot with a black rim.
* **The ghost** is the violet dot: where the reference lap was at the same lap time. Ahead of you means
  the reference was faster to here. When the reference lap's clock has run out, the ghost waits on the
  line.
* **The dots light up like a wheel's shift lights**, from the revs against the game's own rev limit (or,
  if the game does not report one, the car's red line in SimHub):

| Revs, share of the limit | The dots |
| --- | --- |
| under 80 % | white |
| 80 % to 88 % | blue |
| 88 % to 95 % | yellow |
| 95 % to the limit | red |
| at the limit or above | red, flashing |

  An upshift drops the revs, and the dots are white again. **In the pit lane** they alternate between
  blue and yellow instead. A car whose limit is not known keeps them white.

**When there is no map.** The map files are SimHub's, for AMS2. On a track SimHub has no map file for,
or in another game, the map shows no dots and no car. On an AMS2 track with no map file, the small map
on Sim Coach's own page says `this drive's outline` instead of `SimHub's track` (below).

## Which lap is the reference

The gap, the braking points, the violet line and the ghost are all measured against one **reference
lap**. You choose it on Sim Coach's own page, the page at `http://127.0.0.1:8765/`: at the bottom, open
**Overlay: which lap the gap is measured against**.

* **compare with**:
  * `this drive's best valid lap` — the default;
  * `my previous valid lap` — the lap you just finished, so the gap is about this lap against the last;
  * `my best lap ever on this car and track` — your all-time best, usually from an earlier drive;
  * `a friend's lap, chosen on a drive's Graphs or Lines tab` — a whole valid timed lap of another
    driver's drive, chosen per car, track and layout on that drive's Graphs or Lines tab (chapter
    07). The gap, the braking points, the violet line and the ghost are then measured against the
    friend's lap; until one is chosen for this car and track, the overlay says so in a sentence
    rather than showing a gap.
* **let the reference be the quickest complete lap even when the game called it invalid** — off by
  default. A lap the game invalidated was cut, crashed or left the track, so its braking points and its
  ghost may follow a line you should not; turn this on only when you want it anyway.

Press **Save**. The overlay follows the choice on its next refresh. The choice is kept in
`overlay-settings.json` in the app's folder and holds for both windows; the friend's lap itself is
kept beside it in `friend-reference.json` and is never written into a drive.

Until a lap that can be the reference exists — on the first lap of a drive, for example — the gap, the
braking points, the violet line and the ghost stay empty. The page in SimHub then lists them under
`Sim Coach has no value yet for:`.

## The target lap time on the overlay

The **target lap time** is the lap time you are chasing, set on Sim Coach's own page at the bottom
under **Target lap time** (chapter 11): one time per car, track and layout, kept in
`target-times.json` in the app's folder. It can be switched off there without losing the number.

The overlay's gap to the target is projected from the **reference lap** — the same lap the
**VS BEST** gap is measured against: your lap clock now, plus the reference lap's time from this
metre to the line, minus the target. It is therefore the lap you will finish at if the rest of the
lap matches the reference, not a live measurement of your own pace. Before a lap starts, on the
first lap of a drive (it can be an out-lap, whose clock does not count from the line), between the finish and
the start, or with no reference lap, the gap is empty and Sim Coach says why in its
`target.note`.

With the target line the corner card is 305 × 369 pixels; it was 305 × 335 before version 0.4.8. If
another overlay stands right under it, move that one down by 34 pixels in SimHub's overlay layout.

The same target and reference lap also feed the spoken cues on Sim Coach's own page (chapter 11):
the voice reads the lap time, its gap to the reference lap and whether the lap was under or over
the target.

The plugin publishes the target and the gap for an overlay of your own:

| Name | Type | Shows |
| --- | --- | --- |
| `TargetTimeS`, `TargetTimeText` | number (s), text | your target for this car, track and layout, as `7:28.277`; empty when none is set or it is switched off |
| `TargetGap`, `TargetGapText` | number (s), text | the projected gap to the target, ahead negative, as `-0.34` ahead or `+0.34` behind |
| `TargetLastGap`, `TargetLastGapText` | number (s), text | the last completed valid lap against the target, under negative |

## The map on Sim Coach's own page

While a drive is being recorded through the native source, Sim Coach's own page shows a small map in
its bottom right corner with your car as a dot. Its title reads `live · lap 3 · 1234 m · SimHub's track`
when it is drawing SimHub's map file for the layout, or `… · this drive's outline` when there is no
such file and it draws the line your car has driven so far. It needs no plugin: Sim Coach reads the
map file itself, and only reads it.

The panel is not shown for a SimHub-source drive (there are no positions to draw), on a narrow screen,
or when the motion switch is set to **off** (chapter 07).

## How the overlay is kept apart from the recording

* **It opens no port.** The plugin is a client of one address on this PC, checked before every request;
  an address elsewhere is refused.
* **It does no work on SimHub's data update.** That update, which the bridge shares, does nothing for
  the overlay but count; the asking happens on a thread of its own, set below normal priority. Sim Coach
  works the values out twice a second on a background thread of its own, whether or not anything asks.
  How much processor time the overlay costs while you drive has not been measured yet.
* **It never shows an old number as if it were new.** After the stale limit every Sim Coach value goes
  empty and the overlay's line of words says how long it has been.
* **It does not write to the game or to SimHub's map files.** It reads SimHub's values and asks Sim
  Coach for its own; SimHub draws the dashboards.

## With Sim Coach closed

The overlay keeps working with what SimHub knows: the speed, the gear and its flash, the pit line, the
pedal bars and the pedal and speed lines. Everything that comes from Sim Coach disappears — the gear to
select, the corner, the gap, the brake countdown, the violet line, and the whole map, because its dots
are placed from the outline Sim Coach sends — and the corner card's line of words says so, for example
`Sim Coach is not running`. Start Sim Coach and the values return at the plugin's next ask, without
restarting SimHub.

## Removing the overlay

To stop using it, switch **Sim Coach overlay** off in **Add/remove features**, or switch the dashboards
off in Dash Studio. To remove it, close SimHub, delete `SimCoachOverlay.dll` from the SimHub folder and
the three `Sim Coach …` folders from SimHub's `DashTemplates` folder, and start SimHub again. The bridge
and the recording are not affected.
