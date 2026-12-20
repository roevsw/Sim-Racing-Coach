# 10. Lines

The Lines tab draws the path each ticked lap took round the track — its **line** — from the positions recorded during the drive. It opens on the corner where the newest ticked lap lost the most time, marks where each lap braked, turned in, hit the apex and got back on the power, and tells you in metres how far each line sits from your best lap's line. Under the map the same circuit is coloured by where the lap gained and lost time, and a replay drives one dot per lap round it at real speed.

## Opening the Lines tab

Open a drive from the History page, then click "Lines" in the row of four tabs: "Report Graphs Lines Session".

The tab opens with the same laps ticked as the other tabs — the drive's reference lap and the most recent valid timed lap — and with one extra tick box available: the ideal lap, offered only where its line can be drawn, and left unticked when the page opens.

A friend's lap can be the reference here too: the same control under the tick boxes as on Graphs (chapter 07). When it is, the friend's line is drawn on the map in its own colour and named `Alice's lap 12`, every ticked lap's offset in metres is measured from that line, the coloured time-gained map below is measured against it — its heading reads `Time gained and lost — lap 3 against Alice's lap 12` — and the replay drives a dot for the friend's lap as well. The friend's line carries no braking, turn-in, apex or exit marks: those are corners of the drive on screen, not of the friend's drive.

Above the map the page states what it is showing: "the line of each ticked lap, each its own colour; opening on T1 (108 m, +0.12 s lost there). Small marks on each line: a red square where that lap braked, a thin diagonal where it turned in, a dot at its apex, a cross where it got back on the power. Hover the map to read where each line sits, in metres from the best lap's line.". The corner named in that sentence is the worst corner of the newest ticked lap, with the time it lost there.

![The Lines tab as it opens: two laps ticked, the map on the worst corner.](../images/10-lines-on-load.png)

*The Lines tab as it opens: two laps ticked, the map on the worst corner.*

## The tick boxes and the legend

The tick boxes work as they do on the Graphs tab. Each is one **timed lap**; a box carries the lap's number, a ★ on the lap to chase, and a grey sentence where the lap has something to say about itself. "up to 6 laps" stands after the boxes, and a seventh tick is undone with " — 6 laps is the maximum: untick one first".

Two more boxes may appear:

* the all-time best, when it is a lap of another drive: "PB 7:21.171, 1 Dec 19:55";
* the ideal lap: "ideal 1:42.013".

Both count towards the six. The all-time best is drawn as one more lap in the colour the next place in the list gives it; the ideal line has a colour of its own.

The legend under the boxes names the colour of every line that is drawn, with the lap's time and its gap to the reference: "lap 3 41.467 s", "lap 2 ★ 41.467 s". The all-time best keeps its own name — "PB 7:21.171, 1 Dec 19:55" — rather than a lap number of this drive. To hide a line, untick its box.

## What the map opens on

The map does not open on the whole lap unless it has to. It zooms to the worst corner of the newest ticked lap, with 150 m either side, so the first thing you see is the corner the lap lost most in. In the map's top-left corner the corner is named with its loss while you are zoomed in: "T1 — 0.12 s lost here".

"whole lap", in the corner bar, shows the whole thing: the view frames every ticked lap's line from end to end. The ideal line, when it is ticked, runs on the same track and does not change that frame.

The map draws the driven lines and nothing else. It draws no track edges, and it draws no line for a lap that is not ticked.

## One colour per lap

Each line takes its colour from the order of the ticked laps: the first is a deep blue (#1d4ed8), the second red (#b91c1c), then green, amber, violet, teal, pink and olive. The same colours are used in the legend, in the replay's dots and on the map itself, so a colour means one lap everywhere it appears.

The ideal line has a colour of its own, an orange (#ea580c), because it is not a lap of any drive.

## The four marks

The line of every lap of this drive carries four small marks per corner, drawn on that lap's own line — the ideal line has marks of its own, described below, and the all-time best's line carries none:

* a **red square** where the lap braked;
* a **thin diagonal** at the turn-in, where the corner begins;
* a **dot** at the lap's apex;
* a **thicker diagonal** at the exit, where the corner ends and the car is back on the power.

The braking point and the apex are that lap's own. The turn-in and the exit are the corner's own start and end, found on the reference lap, so those two marks sit at the same distance on every line.

A mark is drawn only where that lap's own analysis has the place; the reference lap, which has no measured differences of its own, takes its marks from another lap's corner list and its own measured values, so the best lap is not the one line with nothing on it.

Rest the pointer on a mark and the browser names it with its corner and distance: "T1 brake at 108 m", "T1 turn-in at 108 m", "T1 apex at 130 m", "T1 exit at 160 m".

## The picture under the line

Above the map there is a **Picture** choice: **Aerial** (where a free aerial source is listed for the track),
**Satellite**, **Your picture**, and **None**. The choice is remembered per track on this PC, so it survives a reload and a
restart; the line, its colour and the four marks stay on top of the picture, with a casing so they read over the photograph.
**None** shows the plain map. A **dim** slider fades the picture in ten steps (remembered in the browser).

**Aerial** is taken from a plane and sharp enough to see the kerbs: the Nürburgring (Rheinland-Pfalz DOP20, dl-de/by-2-0) and
Imola (Emilia-Romagna 2022, CC BY 4.0) at 0.2 m a dot, as a whole-lap picture with sharp pieces drawn over it where the view
looks, and Laguna Seca and Sebring (USGS NAIP Plus, public domain). Monza has none: the owners of the aerial pictures there do
not allow a copy on a PC. **Satellite** is EOX Sentinel-2 cloudless 2025 (CC BY-NC-SA 4.0, so not for commercial use). A dot is
about 10 m, as in every free satellite picture of the whole world: good for the whole lap, soft in a corner, and the map says so
when you zoom in further. The source stands on the picture itself; how the picture was placed is on **Pictures for this
track**. Where a newer picture exists than the one you have, a button offers it.

Each download button and the picture page say the source, its licence and the MB **before** you
press the button (a few kB to 0.1 MB for the satellite picture; about 30 MB in some 270 pieces for the sharp
Nürburgring aerial, half a minute on a quick line). A picture is downloaded once, when you press the button,
and kept under `.cache\satellite` in the app folder; every later view works offline. Switching
between pictures, taking one off the map (it stays kept on this PC), loading a picture of your own
in between, leaving the page or restarting asks no map service again.

The picture's own place in the world comes from the map service; where the game's line sits on it is
a fit of your lap to the real map, and the page says how close it is. A track with a stored fit uses
it (on the Nordschleife the line lies within about 1.6 m at half the places that OpenStreetMap
covers); a layout without one is fitted from your own lap to the OpenStreetMap line of the track
when you download, with the distance printed (1.0 to 2.0 m on all nine layouts this was tried on), and a lap that does not fit the map is refused in a sentence and nothing is saved.
A track nobody has fitted and nobody has mapped keeps the driver's-own-picture path.

Where there is no free picture the app can place, the panel says so and offers **Load your own
picture…**: a page where you load a PNG or JPEG from the PC, mark three places on it and the same
three places on the drawn line, and press **Fit and save**. The disagreement between your marks is
printed in metres (three marks fit exactly; more give a residual), the picture and its fit are kept
in the same cache folder, and **Remove the picture**, pressed twice, deletes only that track's own
picture and its marks. A photo that a phone stored on its side is turned as you see it. A picture of
your own carries no attribution — it is your file.

## The hover: where each line sits

Move the pointer over the map and a box appears beside it, naming every lap whose line runs within 60 m of the pointer, one after another, separated by dots. For each lap it gives the lap's name, the distance on the lap, and how far that lap's line sits from the best lap's line at that place, in metres:

* "★ lap 2 at 108 m: 1.2 m outside" — this lap is that far to the outside of the reference's line;
* "lap 3 at 108 m: 0.8 m inside" — this one is inside it.

The reference's own line is the yardstick, so its own offset reads about 0.0 m. The box is beside the pointer, 88 % opaque with no blur, and it goes away when the pointer leaves the map.

A red ring with a dot inside is drawn on the reference's line at the same distance, so the hover and the little ring agree. Resting the pointer on the time-gained map below moves the same ring. Click the map and the ring is pinned at the nearest point of the reference's line, if that point is within 60 m of the click; the place is remembered for this drive, and the ring is drawn there again the next time the tab opens. Press Escape, or click anywhere outside the two maps, to release it.

With the motion switch at "off" the ring does not follow the pointer; a click still puts it where you clicked.

## Zoom and pan

The zoom bar above the map reads "zoom" with a minus button, a slider, a plus button and "reset", and beside them the sentence that lists the gestures: "wheel zooms, drag pans, shift-drag draws a box, middle-drag pans, double-click shows the whole lap".

| To do this | Do this |
|---|---|
| zoom in or out around the pointer | turn the mouse wheel |
| pan | drag with the left button |
| zoom to a box you draw | hold Shift and drag a box |
| pan without drawing a box | drag with the middle mouse button |
| go back to the whole lap | click "reset", or double-click the map |
| zoom in or out in steps | click + or − (about 1.6× each) |
| move through the whole zoom range | drag the slider |
| jump to a corner | click its button in the corner bar |
| zoom and pan on a tablet | pinch with two fingers; double-tap for the whole lap |

The corner bar carries "whole lap" and, beside it, "Corners (N) ▸" with the buttons for the individual corners folded behind it. The buttons are the ten corners where the newest ticked lap lost most, worst first, and each zooms to that corner from 40 m before its entry to 80 m after its exit.

Two limits are worth knowing. The slider stops at one five-hundredth of the whole map; a box you draw, the + and − buttons and the wheel carry on past that, so the slider may jump when you touch it after zooming a long way in. And the line itself is stored as about 1 500 points per lap, which is one point every 17 m on a 25 km lap: zoom in far enough and you are looking at straight pieces between measured positions, not at a smoother measurement than the app made.

## The replay

The replay bar sits above the map: "replay", a "Play" button, "1×", "2×", "4×", a progress bar, a clock and a sentence. Before you start it reads, for two laps, "not started — press Play: one dot on ★ PB lap 2 and one on lap 3, at real speed", and with more laps, "not started — press Play: one dot on each of the 3 ticked laps (★ lap 2, lap 3, lap 4), at real speed".

Press "Play" and a dot for each ticked lap drives round the map on that lap's own clock; the button becomes "Pause", the bar fills, and the clock counts up in seconds — "0.0 / 41.5 s" at the start. The dot of the lap marked ★ is drawn a little larger than the others, and because each dot keeps its own lap's clock, the gap that opens between two dots is the time one lap lost to the other.

The three speed buttons set how fast the replay runs: "1×" is real speed, "2×" twice real speed and "4×" four times real speed. The one in use is highlighted.

At the end the sentence gives the gaps at the line: "finished — lap 3 +1.234 s, ★ lap 2; the laps' own clocks, pauses taken out", or "finished — every dot reached the line together; the laps' own clocks, pauses taken out" when the dots finish level. A lap that is not a full lap is named rather than given a number that would mislead: "lap 6 is an in-lap, no gap". An out-lap, an in-lap or a cut lap keeps its dot, its colour and its place, and is named in the closing sentence instead.

A ticked lap that cannot be driven is left out of the replay and the page says so: it "has no positions", or "has no lap clock", or "has a lap clock and a drawn line that disagree on length". Play needs two laps that can be driven; with fewer, the button is disabled and the sentence says what to do. With only one lap ticked it reads "tick a second lap to replay it against this one: the replay drives one dot per ticked lap, and two are needed"; with more ticked but fewer than two that can be driven, it names the laps left out and ends "— two laps with a lap clock and positions are needed to replay them".

The replay is the one thing on the page that still moves when the motion switch is at "off": the switch takes the automatic animations away, not a button you pressed. If you set the switch to "off" while a replay is running, it pauses and says "motion is off, so the dots stand still until Play is pressed".

## The ideal lap

The ideal lap is the app's best-of-every-sector lap: the fastest 200 m sector of every lap that may be compared, added up (chapter 08 explains how it is found and when its time may be quoted). On the Lines tab it can be drawn as one more line. Its box reads "ideal 1:42.013" and it is unticked when the page opens, so the map looks the same until you ask for it.

The ideal lap is not a lap anyone drove, so its line is put together from the positions recorded on the laps that measured those sectors: each 200 m stretch of the line comes from the drive and lap that set that sector's time, and the app draws them as one line in the ideal's own orange. Small ticks across the line mark where a sector begins, and resting the pointer on one names it: "sector 14 starts at 2800 m".

Where a stretch of the ideal has no positions at all — the sector was set in a drive recorded through SimHub, which carries no positions — the line stops there and the page says which sectors, and from which drives, and that the time is still the whole lap's. For an ideal lap whose every sector came from drives without positions the sentence is:

> The ideal lap cannot be drawn: not one of its 7 sectors has x/z to draw it — they were measured in 2026-01-01_0000_ams2_manual-ring_f-hit-g1, which recorded no x/z and have no native recording of that drive on disk.

With only some sectors missing, the line is drawn over the rest, and the sentence names the missing sectors, the drives they were measured in and how many sectors are drawn.

**Where the line changes from one lap's stretch to another** is a **join**. The line is one continuous line across every join: no gap, no dashes, no dot. What the page does there is answer the question of where the piece came from: rest the pointer on the place where the line changes lap and the hover names both stretches, for example "ideal, sector 14 (2800-3000 m), lap 5 of 2026-12-01_1603_… — joined here to sector 13 (lap 4), the two laps 12.3 m apart at the 2800 m edge". The drive is named by its folder name.

Where the two laps' lines do not meet exactly on the 200 m boundary, the hover also says where the drawn line really changes lap and how far that is from the boundary, and how far the drawn line sits from the line whose time that stretch carries.

The app prefers a quintic curve to spread the remaining sideways gap, because it starts and ends with no bend, the way steering is wound on and off. Where a quintic would turn more than the road does over that run, plus a small allowance, it draws a cubic over the same run and the hover says so, with both numbers: "drawn as a cubic: a quintic over these 40 m would turn 3.21° where 2.00° is allowed; the cubic turns 1.85°".

While the line is being built, the ideal's row in the legend keeps its place and says "building the ideal…" in the slot where its time will appear; the row does not move when the line arrives.

A drive recorded through SimHub has no positions, so the ideal's line cannot be drawn on it at all. When the native window recorded the same drive and that copy is on disk, the page names it and tells you to open that drive's Lines tab; when there is none, it says the ideal cannot be drawn here and why.

## Time gained and lost

Under the map, the same circuit is drawn a second time, coloured by the time the lap gained or lost against the reference. The heading names the two laps: "Time gained and lost — lap 3 against lap 2". Under it: "the track above, coloured by the time this lap gained (green) or lost (red) against the reference; the wheel, the drag, the box and the corner buttons move both maps together.".

A stretch is green where the lap pulled time back and red where it gave time away; grey is level. The legend gives the numbers: "over each 100 m:" then "gained 0.05 s or more", "gained", "level, within 0.02 s", "lost", "lost 0.05 s or more". The 0.05 s is not fixed for every drive: the colour scale saturates at the ninetieth percentile of the gains and losses over the laps drawn, never below 0.05 s and never above 0.50 s, so one paused or spun lap cannot use up the whole scale. The number printed in the legend is the number used.

What is coloured is the *local* change, not the gap so far: a point is coloured by the lap's gap to the reference at 50 m before it minus the gap 50 m after it. That is why a lap that is slower nearly everywhere still shows green where it was quick: the cumulative gap would be red over the whole lap and would say nothing about where the time went.

Under the heading is one sentence about the lap being coloured, at the line: "lap 3: level with lap 2 at the line", "lap 3: 1.234 s behind lap 2 at the line", "lap 3: 0.456 s ahead of lap 2 at the line", or, when the lap being coloured is the reference itself, "lap 3 is the reference: there is nothing to compare it with". A lap with no time at the end of it says "no time at the end of the lap to compare".

The buttons "lap 2" and "lap 3" under the heading choose which lap is coloured; the one in use is highlighted. Rest the pointer on the coloured map and a line of text under it answers with the place, the gain or loss over the 100 m around the pointer, and the gap so far: "lap 3 at 412 m · gained 0.04 s over these 100 m · 0.21 s behind lap 2 so far". Where the two laps are level it says "level over these 100 m", and where a lap has no time to compare it says "no time to compare here".

If the all-time best is ticked and this drive keeps no second lap of its own to compare with, the coloured map is measured against the all-time best instead, and the heading and the sentence call it "the PB".

## A drive with no positions

A drive recorded through SimHub carries no positions, so there is nothing to draw a line from. The tab says so plainly: "No x/z positions in this session, so there is no line to draw. AMS2 records them through the native source, not through SimHub.". It then says the same about the replay: "There is nothing to replay either: the ghost replay drives one dot per ticked lap round the track, and a track needs x/z.".

The time-gained map is still there, drawn as a straight strip from the start line to the end of the lap, with the corner names along it and the same hover, under the sentence "this recording has no x/z positions, so the lap is drawn as a straight strip from the start line to the end.". The strip answers the same question as the map — where the time went — without pretending to know the shape of the track.

If the all-time best's drive was also recorded by the native window and that copy is on disk, the page names that drive and tells you to open its Lines tab to compare against it.

## When the page is slow

A Lines page with the ideal lap ticked does more work than the other tabs, so it arrives in two parts: the map, the marks, the replay and the time-gained map first, and the ideal's line when it is ready. While the page is on its way a small wheel with "reading your laps…" may appear at the bottom of the window, and the ideal's legend row says "building the ideal…" until its line arrives. Nothing you do on the page is waiting for it: the laps are drawn and the replay can run while the ideal is still being built.
