# 07. A drive's page

Every drive Sim Coach records is kept on disk, and the app gives each one a page of its own. This chapter shows you how to open that page, names the parts that are the same on all four of its tabs, and explains the controls you will find there whatever tab you are on. Chapter 08 covers the Report, chapter 09 the Graphs and chapter 10 the Lines; the Session tab is described at the end of this chapter.

## Opening a drive

A drive is opened from the History page. Each drive on History has a heading with the track's name, and that name is the link: click it and the drive's page opens. Just after recording, the front page lists the drives of this window, and the line `History — 3 session(s) on disk` at its foot takes you to the full list.

The page is built from the drive's folder on disk, so it reads the same with the game closed. Nothing on it needs the game, or SimHub, while you read.

Every drive has its own address, in this shape: `/session/2026-01-01_0000_ams2_manual-ring_f-hit-g1`. The long name at the end is the drive's id, the same text History prints after the drive's details. If you want to come back to a drive later, bookmark its page with the browser's own bookmark command; the address is the drive, not a passing state.

At the top of the page, under the controls described below, sits the drive's heading: the track and the layout, for example `Manual Ring GP`. The four tabs follow right under it. On the Report tab a line with the drive's details comes under the tabs; chapter 08 covers it.

## What every page has

Sim Coach draws one frame around every page it shows — the front page, History and the drive's page. The frame is worth knowing once, because these controls are always in the same place.

![The top of every page: title and version, the live line with End session and Hide invalid, and the three colour squares at the top right.](../images/07-page-top-chrome.png)

*The top of every page: title and version, the live line with End session and Hide invalid, and the three colour squares at the top right.*

### The title

The title line reads `Sim Coach` beside the logo, with `v0.4.10` after it in grey. The title is also a link: click it to go back to the front page.

### The live line

Under the title there is a small line with a dot and some words. A freshly opened page shows `checking…` until the first answer arrives. After that the line is rebuilt every two seconds from what the recorder reports, in this order:

* `recording`, while a drive is being written;
* `lap 4 · 1.24 km`, the lap number and how far into the lap you are;
* `131 km/h`, the car's speed;
* `lap time 0:42.1`, the running lap time in minutes and seconds;
* `recording 12 min`, how long the drive has been running;
* `last crossing timed 41.467 s`, the last lap the recorder saw finish;
* the game, the track and the car, as the source reports them, while a source is connected;
* `paused` when the game is paused, while a source is connected;
* `error:` and a short code, when there is a problem (chapter 17 lists the codes).

When no source is connected the line is the source's own sentence in plain words — `the game is
not running` in a native window with AMS2 closed, or what SimHub's bridge is doing — and
`waiting for the game` when there is nothing to say. The dot beside it is green while a source is
connected and grey while none is.

Do not read the live line as part of the drive's page: it describes what Sim Coach is doing now, in this window, not the drive you have open.

### End session

Beside the live line there is the button `End session`, with the hover text `close this recording; the next one starts when the car moves on or the session changes`. It closes the drive being recorded, and it is on every page because it may be needed while you are reading one. Chapter 04 explains when to press it and why a window must not be closed while a drive is being recorded.

When you press it, the words after the button answer at once: `closing…` while the app works, then one of `ended <drive id> (12 laps)`, `nothing was recording`, or `not ended:` with the reason. After `ended …` or `nothing was recording` the page reloads itself after a second and a half; after `not ended:` it stays as it is, so you can read the reason.

### Hide invalid

The second control in that line is `Hide invalid`. Rest the mouse on it and the hover text says `show only valid laps; the analysis does not change`.

Pressing it takes the invalid laps off the page. The button then reads `Show all (4 hidden)` and a note appears beside it: ` — 4 invalid lap(s) hidden, one click away`. The number is always the number of laps this tab can hide, counted by Sim Coach itself, so the button and the note cannot disagree. On the Report, a line above the lap table repeats the count with a link back: `4 invalid lap(s) hidden — show all`.

What counts as an invalid lap for this button is exact: a lap the app has marked invalid, or one whose file could not be read. A lap whose validity the source could not judge stays on the page — the app says `validity not known` on its row rather than hiding it. A clean drive's out-laps and in-laps are valid and stay on the page, and so does a link, which is not a lap. That is deliberate: the filter is about mistakes, not about laps that are merely incomplete.

The analysis does not change when the filter is on. The best lap, the reference lap, the deltas and the corner losses are all worked out from every lap, exactly as they are with the filter off. Only the rows go away.

A tab with nothing to hide says so instead of offering a dead button: it is greyed and reads `no invalid laps here`, with the hover text `no invalid laps on this tab to hide`. The Graphs and Lines tabs count only the timed laps, because those are the only laps they list.

Sim Coach remembers your choice for each drive, so a drive you filtered stays filtered when you come back to it.

### The colour modes

In the top right corner there are three small squares with no words on them: a white one, a grey one and a dark one. Each sets the page's colours, and the square of the mode in use has a blue outline. This manual calls the three modes white, grey and dark. Rest the mouse on a square to see its hover text:

* the white square — `white — as it has always been`. This is the default;
* the grey square — `light grey`;
* the dark square — `dark`.

![The white mode.](../images/07-mode-white.png)

*The white mode.*

![The grey mode.](../images/07-mode-grey.png)

*The grey mode.*

![The dark mode.](../images/07-mode-dark.png)

*The dark mode.*

The choice is remembered by the browser for every page of Sim Coach, and it is applied before the page is drawn, so a reload does not flash white first. Only the page's own colours change. The colours that identify a lap are the same in all three modes.

### The motion switch

At the left edge, halfway down, there is a slim column that shows the current motion setting as a glyph and a word. It is faint until you touch it, and it opens to its three choices on hover, on a click or when it has the keyboard's focus. The three choices are:

* `>> full` — the hover text is `full — every animation the pages have`;
* `> calm` — the hover text is `calm — only the four that teach: the ghost replay, the gain map, the linked cursor, the live car dot`;
* `|| off` — the hover text is `off — nothing moves; the ghost replay still runs when Play is pressed`.

The setting is remembered. It changes only what moves: with `calm` or `off` the page arrives complete and still, with the same numbers in the same places. The one exception is the small logo beside the title, which keeps moving whatever the switch says. If your browser reports that the computer asks for reduced motion, `full` behaves like `calm`.

### The footer

At the foot of every page there is one grey line: `contract 1.9 · lap files v1`. It names the two versions Sim Coach stamps into its own files for this build: the contract version is `1.9` and the lap-file format is version `1`. When you report a problem, this line says which rules the drive in front of you was read by, so it is worth copying into the report.

When the second screen is running, its controls are in the footer too. Chapter 11 describes them.

### While a page is on its way

When you click a link and the page takes more than about 0.6 seconds, a small note with a wheel and the words `reading your laps…` appears while you wait. It never blocks the mouse, and a page that arrives quickly never shows it at all.

A drive whose stored answers are being rebuilt in the background says so: a line under the tabs reads `the numbers on this page are the stored ones — the background pass is updating this drive`. The numbers you see are real numbers from the drive; they are simply the ones already stored, and the next visit shows the rebuilt ones.

## The four tabs

Under the drive's heading there are four tabs, in this order: `Report`, `Graphs`, `Lines`, `Session`. The tab you are on is marked. Each tab is a page of its own, so the browser's Back button takes you to the tab you came from.

In one line each:

* **Report** — every lap with its time and the gap to your best, then where the time went on one lap, corner by corner. Chapter 08.
* **Graphs** — the ticked laps against each other along one distance axis: the time gap, speed, brake and throttle, gear, rpm and steering, plus the corner waterfall. Chapter 09.
* **Lines** — the line each ticked lap took round the track, with marks where it braked, turned in, hit the apex and got back on the power, the ideal lap's line, and the replay. Chapter 10.
* **Session** — the drive as a whole: lap times over the session, the sector grid, your progress on this track and car, the grip circle, shift points and tyre temperatures. The rest of this chapter.

At the right end of the same row is **Track sheet**: a page made for printing, with the map, every corner's brake point, gear and lowest speed, and the full-throttle stretches. It shows the lap you have open, or the drive's best lap when you have not picked one. Press **Print** on it. Most tracks fit one A4 page; the Nordschleife takes two. Corners keep their number on the map where the name does not fit. For another lap, pick it in the Report first, or add `?lap=` and its number to the address.

The tab links carry your choices with them, so moving from Graphs to Lines keeps the laps you ticked and the Hide invalid setting.

Rest the mouse on a tab for a moment and Sim Coach prepares that tab before you click. Nothing visible happens; the click is simply quicker. It waits 140 ms first, so sweeping the mouse across the tabs fetches nothing, and it prepares at most six pages.

## The lap tick boxes

On the Graphs and Lines tabs, under the tabs, there is a row of tick boxes: one for each timed lap of the drive. These are the laps those two tabs compare. The same row appears on both tabs, and it behaves the same on both; only the Lines tab adds the box of the ideal lap.

![The lap tick boxes and the legend on the Graphs tab.](../images/08-graphs-tick-boxes.png)

*The lap tick boxes and the legend on the Graphs tab.*

The default is two laps: the best lap and the most recent valid timed lap.

A tick box carries more than a number:

* `★` marks the lap to chase — the best valid timed lap. It is never an out-lap, and never a lap the game threw away, even when such a lap is the only one there is.
* ` PB` after the number says that this lap is the all-time best for this car, this track and this layout.
* A grey sentence after the number says what is special about the lap, in the same words every other page uses: the validity sentence of an invalid lap, such as `invalid – track limits`; `hit something, lap still valid` for a valid lap on which the app found an impact; or `validity not known` for a SimHub lap whose validity nothing states. A normal timed lap has no sentence.

Two more boxes can appear, and each counts as one of the six laps you may tick:

* `PB 1:42.013, 1 Dec 19:55` — the all-time best, offered as a lap you can draw beside your own. It appears only when the all-time best is another drive's lap; on the drive that holds it, the lap's own box carries the ` PB` mark instead.
* `ideal 1:42.013` — on the Lines tab only: the ideal lap, so that its line can be drawn on the map. It is never ticked when the page opens.

The row ends with the words `up to 6 laps`. Tick a seventh and the app undoes the tick and says why: `6 laps is the maximum: untick one first`. Ticking anything rebuilds the tab with the new set, and your set is remembered for that drive, so a drive you return to later opens with the laps you last chose.

## A friend's lap as the reference

Under the tick boxes on both Graphs and Lines there is one more control: **reference lap for the graphs and the lines**. It lists your own best lap of the drive (the default, and the way to switch a friend's lap off again) and every whole valid timed lap of another driver's drive for the same car, track and layout in `sessions\`. A drive somebody shared carries their name in `driver.json`, and only those named drives are offered — your own drives are the reference you already have.

Pick a lap and press **Use this lap**. The choice is kept for that car, track and layout in the app's own folder, so it holds for every drive of that car and track, and it is never written into a drive. The overlay uses the same lap once you choose `a friend's lap` under **Overlay: which lap the gap is measured against** on the front page (chapter 12). The sentence under the control names the lap in use, for example `the reference is Alice's lap 12 (7:28.277, 12 Dec 03:35); your own best lap, ideal lap, progress and clean-up do not change.`

A friend's lap is only a yardstick: your own best lap, ideal lap, progress table and clean-up keep working on your own drives alone. If the chosen drive is gone, the lap is no longer a whole valid timed lap, or its file cannot be read, the page says so in one sentence and the graphs and lines keep your own best lap as their reference rather than swapping silently to another lap.

## The Session tab

The Session tab is the drive as a whole rather than as one lap. It is a column of panels, each with a heading and one grey line saying what the panel measures. A panel the drive cannot fill is simply left out — with one exception, the grip circle, which says so in words.

![Session tab: lap times over the session, then the Laps table.](../images/07-session-strip.png)

*Session tab: lap times over the session, then the Laps table.*

![Session tab: the sector grid, then the progress table.](../images/07-session-grid-progress.png)

*Session tab: the sector grid, then the progress table.*

![Session tab: the grip circle with its read-out, the shift points and the tyre temperatures.](../images/07-session-grip-shift-tyres.png)

*Session tab: the grip circle with its read-out, the shift points and the tyre temperatures.*

The pictures show the tab from top to bottom: the lap times over the session first, then the panels described below, in the order this chapter takes them.

### Lap times over the session

The first panel is one row per lap, with the lap number, a bar, the lap time and the gap to the best lap. The caption says what the bar is: `the bar is the gap to the best lap (best lap ★ has none); grey rows are not pace — invalid, out, in or cut — and the reason is on the row`. The bar is the gap rather than the lap time on purpose, so that one very long lap — a drive left paused in the pit, say — cannot flatten every other row to a sliver.

Rest the mouse on a row and you see the lap's own sentence; click the row and the Graphs tab opens with that lap ticked beside the best lap.

### Laps

Under it, a table with the columns `lap`, `type`, `time`, `vs best`, `validity` and `why`, newest lap first. It lists every lap the drive records, including one without a time, which the strip above leaves out. For a valid lap the `why` column gives the one sentence about the lap when there is one, and says nothing for a normal timed lap. For an invalid lap it gives the reason in words, for example `track limits` or `crashed, restarted`; the `validity` column carries the whole sentence.

### Sector grid — every 200 m, every lap

The grid is one row per lap and one cell per 200 m sector of the track. The caption gives the colours: `purple fastest in the session, green faster than the best lap, yellow slower; a grey cell was not measured. Hover a cell for its time.`.

Rest the mouse on a cell and it reads out, for example, `lap 3 sector 5 (800–1000 m): 6.123 s — purple`. This is the panel that makes a consistent driver and a fast one look different: a wall of green with a few purple cells is a driver who is quick everywhere, while a wall of yellow with two purple cells is a driver who is quick twice a lap.

### Progress — best lap per session

The list is folded: click `every drive of this car, track and layout in the sessions folder, oldest first (34)` to open it and again to close it; the number is how many drives are in it. It is a table with the columns `session`, `best lap`, `vs best`, `laps` and `folder`. The quickest lap of the lot wears the `★`. The best lap is the one History shows for that drive, and a drive with no such lap is left out.

Read it top to bottom and you are reading your own progress on this track, one drive per row.

### Progress chart — best lap over time

Under the Progress table the same rows are drawn as a chart: one dot per drive, the best lap on the vertical axis (faster is higher) and the date across, oldest first. Every colour comes from the colour mode in use, so the chart reads the same in white, grey and dark.

A line joins only drives driven in the same conditions — the weather and the temperature band that the drive's best lap was driven in — so a wet lap never pulls the dry line, and a condition with one drive is a single dot. The legend under the chart names each set of conditions and counts the drives behind it; the dash of the line tells the temperature bands apart. The quickest lap of the table wears the `★`, as it does in the table. Rest the mouse on a dot for its date, lap time, lap number, conditions and folder.

The checkbox `show this chart` above the chart hides the drawing; the table above it stays. Sim Coach remembers the choice in the browser, so it holds for every drive you open on this PC. A drive whose date cannot be read stays in the table and is named under the chart rather than placed at a made-up date; a page whose drives have no readable date at all is left without the chart.

### Grip circle

The panel is titled `Grip circle — lap 2` and plots lateral acceleration across and longitudinal acceleration down, for the drive's reference lap. The caption says `lat_g across, long_g down; the car's own envelope, not a 1.0 g circle`.

Rest the mouse on or near the dots and the nearest point is read out in words under the panel: `1.42 g lateral, -0.65 g longitudinal`. This is the one panel that says why it is missing when it cannot be drawn: a drive with no accelerations shows `Grip circle` and `this session records no accelerations`.

### Shift points — every lap of the drive

A table of the gear changes of the whole drive, with the columns `gear`, `shift rpm`, `at full throttle`, `acceleration peak (est.)` and `upshifts`. The first column reads `2 → 3` and so on. The caption gives the count — `42 upshifts on the drive, 39 at full throttle` — and then explains the last column in the app's own words: it is `the 250 rpm bin where the recorded acceleration was strongest in that gear`, and it is `an estimate, not the engine's advice`.

Take the last column as a hint, not a target: the app says plainly that in a high-downforce car the estimate is biased low.

### Tyre temperatures

A table of one number per lap and wheel: the median surface temperature, with the columns `lap`, `FL`, `FR`, `RL` and `RR`. The caption is `median surface temperature per lap`. A wheel the drive never reported shows `—`.

## Zooming and panning

The Graphs and the Lines tabs both zoom with the mouse wheel: the wheel zooms around the pointer, so the part of the lap under the pointer stays under it. A double-click goes back to the whole lap, and on a touch screen a double-tap does the same. Two fingers pinch to zoom and pan at once.

Both tabs have a zoom bar with `−`, a slider, `+` and `reset`, and a row of buttons that jump to a part of the track. On the Lines tab the zoom bar also prints the list of gestures: `wheel zooms, drag pans, shift-drag draws a box, middle-drag pans, double-click shows the whole lap`. Chapter 09 and chapter 10 describe the rest of each tab's controls.

## When the page does not show what you expect

Three states are worth recognising here, because they are about the page rather than about any one tab:

* The live line says `the game is not running` (or the source's own sentence, such as `waiting for the game` for a SimHub window whose bridge has not been heard) and the dot is grey: no source is connected. That is normal while you read a recorded drive with the game closed.
* The updating line is showing: the drive's stored answers are being rebuilt. Read what is there and come back — the numbers are not wrong, they are older.
* `reading your laps…` stays on the screen for a long time: the drive is large, or the disk is busy. Nothing is lost by waiting; pressing Escape puts the note away, and it goes by itself after 20 seconds even if the page has not arrived.

Everything else — a drive that will not open, a page that seems empty, an error you do not recognise — is in chapter 17, with the app's own words for each failure and what to do about it.
