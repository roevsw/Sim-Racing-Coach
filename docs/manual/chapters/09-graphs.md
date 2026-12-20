# 09. Graphs

The Graphs tab puts the laps of one drive on the same distance axis and draws six charts over it. At any metre of the track you can see where one lap was faster, where another braked, which gear each lap was in — and, under the charts, which corners cost the time. Every chart on the page uses the same distance, from the start line at 0 m to the end of the lap, so a corner sits at the same place in all of them.

## Opening the Graphs tab

Open a drive from the History page, then click "Graphs" in the row of four tabs under the track's name: "Report Graphs Lines Session". The track and its layout are printed above the tabs, for example "Manual Ring GP".

The tab opens with two laps ticked. The first is the drive's **reference** lap: the quickest of its valid timed laps. Every gap on this tab is measured against it. The second is the most recent valid timed lap. Whichever laps you tick are carried with you when you change tab.

You can replace that reference with a friend's lap: under the tick boxes, choose a whole valid timed lap of another driver's drive for the same car, track and layout and press **Use this lap** (chapter 07 has the control in full). The friend's lap is then drawn as one more line in its own colour, named by its driver and lap, for example `Alice's lap 12`; the time gap of every ticked lap and the corner breakdown below are measured against it, and the sentence under the control names the lap in use. Choose `my own best lap of this drive (off)` to go back.

![The Graphs tab.](../../media/graphs.png)

*The Graphs tab.*

## The tick boxes and the legend

Every ticked lap is drawn in its own colour, and it keeps that colour in the legend and in all six charts. A useful habit is to untick the reference and compare two other laps, so the charts carry fewer lines.

Above the charts is one tick box per **timed lap**. A box carries the lap's number, a ★ when it is the lap to chase, and — when the lap was not valid, or was valid with a remark — the app's own sentence about it, in grey afterwards. Out-laps and in-laps have no tick box here: they are not compared. A drive that holds the all-time best for this car, track and layout has that lap marked "2 ★ PB" instead of offering a second box for the same lap.

When the all-time best is a lap of **another** drive, one more box is offered, with the best's time and the day it was driven: for example "PB 7:21.171, 1 Dec 19:55". Tick it and its line is drawn as one more lap in its own colour.

At most six laps can be compared. After the boxes the page says "up to 6 laps". A seventh tick is undone and the page says so: " — 6 laps is the maximum: untick one first". The all-time best's box counts towards the six.

Next to the boxes is the legend: a colour square, the lap's name and number, its time in seconds to three decimals, its gap to the reference when there is one, and its validity sentence where the lap has one — for example "lap 2 ★ 41.467 s". A lap with no time of its own shows "—". The legend is also a control: click an entry and that lap's lines are hidden from all six charts, with the entry faded and struck through; click it again to bring the lap back.

The tick boxes obey **Hide invalid**: while invalid laps are hidden they are not offered, and the button at the top of the page then counts only the laps this tab can show, which are the timed ones.

## The zoom bar

The first row under the legend reads "zoom", with a minus button, a slider, a plus button and "reset". To their right the page prints the window you are looking at, in metres, for example "0–1400 m".

The second row holds the buttons that jump to a part of the track. "whole lap" is always there. Beside it, "Corners (N) ▸" opens or closes the buttons for the individual stretches — N is how many there are — and it remembers whether you left it open. On a track whose corner names the app knows, the buttons carry the real names: Hatzenbach, Flugplatz, Aremberg. A stretch the name table cannot name is still a button, labelled by its distance, "unnamed 1200–1500 m". On a track with no name table at all the buttons are the detected stretches, "S01" and so on.

A section button zooms to that stretch plus 60 m on either side.

Over the charts themselves, these gestures work:

| To do this | Do this |
|---|---|
| zoom in or out around the pointer | turn the mouse wheel |
| zoom in or out around the middle of the window | click + or − once (about 1.6×) |
| move through the whole zoom range | drag the slider; 0 is the whole lap, 100 the tightest zoom |
| go back to the whole lap | click "reset", or double-click the charts |
| move the window sideways | drag with the middle mouse button |
| jump to a part of the track | click its button in the second row |

The tightest the slider goes is one five-hundredth of the lap, and no window is ever narrower than that. A left-click on a chart pins the cursor there and opens the little map described below; a left-drag across the charts is not a box here, so use the wheel or the slider to zoom.

Zooming changes the vertical scale as well as the visible distance: each chart fits its own values to the window, so the same height means something different over a whole lap and over one corner. The numbers written on the left of each chart tell you which.

## The distance scale and the corner names

Under the charts runs the distance scale. Below 2 km of visible track the ticks are in metres ("0 m", "100 m", …); above that they are in kilometres ("0 km", "5 km", "10 km").

Named corners stand along the same scale as vertical names at their own distance. Only corners with a name are labelled: seventy-odd "T37"-style labels across one axis would be unreadable. Where two names would overlap at the current zoom, the second is left out, so zooming in brings more of them back. A track with no name table at all is the one exception: there the labels T1, T2 … are all the axis has, and they are used. Rest the pointer on a name and the browser shows its full text, for example "T1 at 108 m".

## The six charts

The six charts come in a fixed order, each with a caption that carries its unit:

| Caption | What it draws | The numbers on the left |
|---|---|---|
| "time gap to the reference (s)" | each lap's clock minus the reference's, at every metre | +0.5 s, +0.0 s, -0.5 s … |
| "speed (km/h)" | the speed that lap carried | 60 km/h, 80 km/h … |
| "brake / throttle" | brake and throttle together | 0%, 50%, 100% |
| "gear" | the gear, drawn as steps | 2, 3, 4 … |
| "rpm" | engine speed | 4.0k rpm, 6.0k rpm … |
| "steering" | steering angle, symmetric about zero | -0.50, 0.00, 0.50 |

The gap chart keeps zero in the middle of its scale by design, so above the line is time lost and below it is time gained. The reference's own gap is zero everywhere — it is measured against itself — so it draws a flat line along the zero and its gap is not printed in the readouts.

In "brake / throttle" the brake is a filled band and the throttle is a dashed line, and a small tick along the bottom marks every place the lap put the brake down. Above 5 km of visible track the caption adds " — brake only at this zoom; zoom in for throttle": at that scale the throttle would be a solid block.

In "gear" the line moves in steps, not slopes, so a missed downshift shows as the gap it is. A place where the car was really in neutral — you selected it and stayed there — is marked with one dashed vertical line at the distance it began, at every zoom, and the hover names it: "neutral 0.85 s at 879 m".

Each chart has gridlines with their value written on the left, so a height on a chart is a number and not a guess.

A value the recording does not carry is left out, never drawn as a zero, and a line is never joined across a stretch with no data. If a lap's recording has no steering column, for example, the steering chart simply has no line for that lap.

On the "full" motion setting the six charts are drawn once from left to right as the page arrives, in about a second; nothing else about the drawing changes, and a later zoom or a hidden lap is not animated.

## The readout and the hover

A thin vertical cursor line runs through all six charts at the same distance, and the grey line of text under the charts reads that distance out for every ticked lap: first the distance, then each lap's coloured name with its ★ if it has one, then that lap's gap and speed — for example "412 m · lap 2 ★ 75 km/h · lap 3 +0.35 s · 74 km/h" (the reference, lap 2 here, has no gap of its own). The cursor starts in the middle of the lap, or where you last pinned it on this drive, so the page has something to read before you touch it.

Move the pointer over the charts and the cursor follows it. A hover box appears beside the pointer, with the distance at the top in metres and one line for each drawn lap, in that lap's colour, carrying the values at that distance:

* the gap to the reference, for example "+0.35 s";
* the speed, "74 km/h";
* the brake, but only while the pedal is pressed: "brake 62%";
* the throttle: "thr 100%";
* the gear: "g4";
* the neutral, where the car was out of gear: "neutral 0.85 s at 879 m";
* the engine speed: "6940 rpm".

The box stands clear of the chart you are on: above that chart, or below it when there is no room above, and to the left of the pointer near the right edge of the page, so that it does not sit on the curve you are reading. Where it still has to overlap something it is 88 % opaque with no blur, and it goes away when the pointer leaves the charts.

## The little map

Click a chart and the page pins the cursor where you clicked and opens a small map beside it: the circuit, with a red dot at the place that distance belongs to. Above the map it prints the distance and, when a named corner is within 300 m, that corner's name.

The map stays pinned while you work. Move the pointer over the charts and the dot moves along the circuit; move the pointer over the pinned map and the cursor in the charts follows. With motion set to "off" the dot and the cursor do not follow the pointer this way; a click still pins the map where you clicked. Press Escape, or click anywhere outside, and the pin is let go.

A drive recorded through SimHub has no positions in its recording, so the map is a straight strip from the start line to the end of the lap, with a tick for each named corner and the same red dot on it. The rest of the tab is unaffected: the six charts are drawn from the distance and from the recorded values, which such a drive does carry.

## Time lost per corner

Under the charts is the corner breakdown: "Time lost per corner — lap 3, in lap order". The lap named there is the one the page was opened for — the Report's lap, when the address carries one — and, if that lap has no corner table, the newest ticked lap that has one.

There is one bar per corner, in the order the corners come on the lap rather than ranked by size, because the shape of the lap is what you are reading. Each bar is the corner **plus the run after it**, so that the bars add up to the lap. A red bar is time lost and a green bar is time gained. Every bar grows up from the same baseline, so its height is how big the change was, not which way it went; the sign is in the number above the bar, and the corner's name stands under it.

Above the bars, one sentence gives the arithmetic in full: "each bar is the corner plus the run after it: +1.234 s lost in 5 corners, -0.456 s gained in 3, +0.778 s together (the lap itself is +0.900 s, so +0.122 s is unaccounted). Click a bar to zoom the charts to it.". The bracket is the useful part: the difference between the bars' total and the lap's own gap is the time the corner table could not put anywhere, and it is printed rather than hidden.

Click a bar and the six charts zoom to that corner, from 40 m before it to 80 m after it. Rest the pointer on a bar and the browser shows the same numbers to three decimals, with the corner's place on the lap, for example "T1 at 108 m: +0.221 s (corner +0.180 + run out +0.041); click to zoom".

With the all-time best ticked, a lap that has no losses of its own is broken down against the best instead, and the sentence says which lap is the yardstick.

Two messages can stand where the bars would be. If the lap is the reference, which has no losses of its own to measure, the page says "No corner breakdown for lap 2 — the reference lap has no losses of its own; tick another lap above.". If there is no lap to break down at all: "No lap to break down yet.".

On the "full" motion setting the bars grow up once as the page arrives, smallest first, so the biggest loss lands last; with motion set to "calm" or "off" they are simply drawn.

## One corner across your laps

The last picture is one corner taken across the ticked laps: "One corner across your laps", with the sentence "apex speed per lap (km/h), the same corner each time; the first dot is the best lap, hover any dot for its braking point, exit speed and loss".

Each row is one corner: its name and its distance on the lap, then one dot per lap carrying that lap's apex speed in km/h. The first dot is the reference, marked with a ★ and given the reference's own braking point, apex and exit speeds; the others follow the order of the tick boxes. Rest the pointer on a dot and the browser shows its numbers, for example "lap 3: brake 98 m, apex 74 km/h, exit 79 km/h, +0.12 s".

The rows are the twelve corners with the biggest loss first, and a row is left out when fewer than two laps have a dot for it. A "zoom" button at the end of each row zooms the charts to that corner.

## When a lap is not on the page

Only a timed lap whose file can be read gets a tick box. The reference lap is always drawn, even when the drive had no valid timed lap and the reference is an out-lap: a drive whose only laps are an out-lap and an in-lap therefore shows no tick boxes, but the charts still draw that reference. Only when no lap file of the drive can be read at all does the tab say: "No completed lap to draw yet — this session has no lap that both carries a distance and can be read. The Report tab lists every lap it has.". That is not a fault: the Report tab still lists every lap the drive has.

While a drive's answers are being rebuilt in the background, a grey line under the tabs reads "the numbers on this page are the stored ones — the background pass is updating this drive", and the figures you see are the stored ones. The next visit shows the new answers.

If a page takes more than a moment to arrive, a small wheel with "reading your laps…" appears at the bottom of the window; it is only a note that the page is on its way.

## Where the numbers come from

The distance axis runs from 0 to the furthest distance any lap of the drive reached, and each lap is drawn at its own recorded distances. Each lap is thinned to about 1 500 points, which is one point every 17 m on a 25 km lap. The gap at a distance is the difference between the two laps' own clocks at that distance, and that clock has the measured pauses taken out — the same clock the Report's gap column uses.

When a friend's lap is the reference, every gap and every comparison trace is measured against that lap read through the same readers, and the corner breakdown is the same measurement with the friend's lap as its yardstick; the sentence under it says `measured against your friend's lap (Alice's lap 12)`. A friend's lap that is gone or no longer a whole valid timed lap is named in one sentence, and the tab keeps the drive's own reference lap.

Corner windows come from the reference lap's analysis, and a corner's loss is the corner plus the run out of it, so the bars can be added up and checked.

The colouring of the track by time gained and lost is not on this tab; it sits under the map on the Lines tab, and chapter 10 describes it.
