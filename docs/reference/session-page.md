# The session page — four tabs, one distance axis

The page is what the driver reads after a drive. The layout is **the driver's decision** (the plan's §10
rule 7, agreed 2026-11-29) and is not changed without asking: four tabs, **Report / Graphs / Lines /
Session**. This note records what each tab promises and where its numbers come from, so a change can
be checked against it.

Everything is drawn as inline SVG from JSON embedded in the page: no library, no network, no build
step. A saved session reads the same with the game closed (CONTRACT §3).

| tab | what it shows | numbers from |
| --- | --- | --- |
| Report | the lap table, then where the time went on one lap, corner by corner | `analysis.report.build_report` |
| Graphs | six distance charts, the corner waterfall, one corner across laps | `analysis.charts.distance_series` + the report |
| Lines | the 2D lines of the ticked laps, opening on the worst corner; under it the same track coloured by time gained/lost (graph 6) | `analysis.charts.lines` + `analysis.charts.gain_map` |
| Session | lap times, sector grid, progress, grip circle, shift rpm, tyre temperatures | `analysis.report` + `analysis.series` + `analysis.charts` |

## Report

Unchanged in layout. The corner tables' **at** column prints the place the corner's *name* stands
(`at_m` — the table's apex, so Kallenhard 1 reads 10,502 m there and in the crash sentence); an
unnamed `T<n>` has no table place and keeps the entry where its measured window opens. The measured
window itself (`entry_m`/`exit_m`) still drives the zoom and the corner drawing, which need the
window the time was measured over, not the named point.

**The time column is the recorded lap time** (G16b, 2026-11-30; rig check v0.3.7 §3). One function
answers it for every page — `laps.classify.shown_lap_time`, which History reaches through
`classify.stated_lap` and the Report through `analysis.report._shown_time`. The number is
`session.json`'s `time_s`; `time_source` says `"session.json"`, and `"rows"` only for a lap file with
no entry in `session.json`. Where the lap's own rows say something else — the recording stood still
for 2,054 s inside Monza native lap 7, or lost 337 s of 16:03 lap 12 at a restart — the difference is
a **note under the number** (`time_note`, muted), printed once: the lap's "what happened" cell no
longer repeats it. Below one second of difference (`classify.TIME_NOTE_MIN_S`) the two clocks are the
same clock and nothing is said.

The **comparison** never uses that number. The best lap, the reference, the "vs best" column, the
delta curves and the corner losses are all measured on the rows' clock
(`analysis.timeloss`, `LapTrace.driven_s`, the measured pauses taken out), because it is the only
clock that can be aligned with distance. So 11:34 lap 2 reads `511.360 s` in the time column — the
recorded lap, what History prints — and `+12.373` against the best, which is the same number the
Graphs tab's delta total and the corner table's prose print; the note says the gap is measured
without the 16.8 s the car stood still for.

The same sentence is in the tooltip of a lap in the **Graphs legend** and in the **Session lap strip**
(`core/serve_tabs.lap_legend`, `_lap_strip`), because those print a time and a gap side by side: the
chip is too small for the sentence, but the driver must not be left subtracting two numbers that do
not subtract. History prints the same *number* and no note: a note needs the rows, and History reads
`session.json` only, on purpose (G15 — it must not open every lap file of every session).

## Graphs

One continuous distance axis for the whole lap — long tracks are **not** split at 5 km (the driver
said so explicitly). The axis is the reference lap's own `lap_dist_m`, so a corner sits at the same
x on every chart and on the Lines tab.

Six charts: **delta** (lap minus reference, with zero on the axis), **speed**, **brake/throttle**
(brake solid, throttle dashed, a tick at every brake onset), **gear** (a step line, so a missed
downshift is the gap it is), **rpm**, **steering** (symmetric about zero, so countersteer is visible).

Zoom is a window, `state.from..state.to`, re-drawn in the browser: the y range of a zoomed window is
not the y range of the lap, so re-shipping paths per zoom would be both slower and wrong. The buttons
are the track's **named sections** (`analysis.names`, so Hatzenbach and Flugplatz, not S03), plus
"whole lap"; a stretch the corner table cannot name is still a button, labelled by its distance.

One cursor across all six charts, read out as distance plus every ticked lap's delta and speed at
that distance — the readout is computed from the series at the cursor, never from a fixed table.

**Reading them** (G2b, 2026-11-30). Every chart has gridlines with the value on the left (km/h, %,
gear, rpm, ±s), so a height is a number instead of a guess. A **legend** above the charts names the
colour of each drawn lap with its time and gap. Under the charts the distance scale runs in km and
the **corner names sit at their own distance** — named corners only, because 73 `T<n>` labels on one
axis are noise; a name that would collide with the previous one at the current zoom is dropped, so
zooming in reveals more. The brake is drawn as a **filled band** rather than a line: that is what
makes 25 km of braking zones readable at whole-lap scale.

Default laps: the **reference** (the best lap) and the **most recent valid timed lap**, in that
order. `?laps=1,3` overrides; `?lap=N` keeps the report's lap in view. **At most six** — the form
says so and a seventh tick is undone with a sentence rather than silently dropped, and the tick
handler lives with the form so it works on every tab that compares laps (G5b: it used to exist only
in the Graphs script, so the Lines boxes did nothing).

## Waterfall (graph 7)

Bars in **lap order**, one per corner, each `time_lost_s + carry_lost_s` — the corner and the run
after it. Their sum is the lap's delta; the caption prints the losses, the gains and the residue
against the lap, so a bar chart that does not add up is visible rather than plausible. Clicking a bar
zooms the charts to that corner (`entry_m - 40` to `exit_m + 80`).

Ranked-by-loss bars were rejected: the tail of a lap is where a driver gains, and a ranked chart
hides that the gains and losses are summed over the same lap.

## Lines (graph 15)

x/z from the native recorder (SimHub sends none for AMS2 — FIX-LIST B7). The view opens on the worst
corner of the newest ticked lap plus 150 m either side; **"whole lap" really is the whole lap** —
the camera is always computed from the points it is about to draw, which it was not in v0.3.4: the
tab drew every point with the focus corner's view box, so the button appeared to do nothing (G5a).
If the corner has no geometry the whole lap is shown instead, with a sentence rather than an empty
box.

Each line carries its own **braking point (red square), turn-in (thin diagonal), apex (dot) and exit
(the power comes back on, cross)**, plus a hover title with the corner's name and distance. The
reference lap has no measured differences of its own, so its marks are built from another lap's
corner list and its own `reference_*` values — otherwise the best lap, which is usually on screen,
would be the one line with nothing marked.

**Track edges are not drawn**: nothing in the app knows where the white lines are. The track-edge
estimate (the spread of all driven lines) is not implemented yet; what is drawn is the driven
lines themselves, and the hover gives each lap's offset in metres from the best lap's line.

`offset_m` is the signed lateral distance from the reference's line at the same `lap_dist_m`,
measured on the reference's heading, positive = outside — the same sign as
`analysis.mistakes.detect_line`, so the picture and the coaching agree. Hovering the map prints each
lap's offset at the nearest point, in metres.

## Time gained and lost (graph 6)

Under the line view, the **same track coloured by the time the lap gained or lost** against the
reference: green where a stretch pulled time back, red where it gave time away, grey within a
hundredth of a second. The colour of a point is the change of the gap (`lap − reference`, the Graphs
tab's own delta line) across the **100 m around it** — `delta(d − 50) − delta(d + 50)`, positive =
gained (`analysis.charts._gain_series`). What is coloured is deliberately the *local* change and not
the cumulative gap: the cumulative gap is red over the whole of a slower lap and says nothing about
where the time went. Five bands (`analysis.charts.gain_band`, palette
`core/serve_tabs.GAIN_COLOURS`), saturating where the legend says — the 90th percentile of |gain| over
the drawn laps, never below 0.05 s and never above 0.50 s, so one paused or cut lap cannot flatten
every other colour. The legend prints both numbers in seconds and the sentence under the map carries
the lap's gap at the line; the hover answers "gained 0.04 s over these 100 m, 0.21 s behind so far".

The map shares the line view's camera (`window.gainSync`): the zoom bar, the corner buttons, the
wheel, the drag, the box and the double-click move both, so the corner the driver zoomed to is the
same corner in both views, and one tab's worth of controls is not duplicated. The corner names are the
Report's own table (`report['corners']`), placed at their apex on the line; a name that would collide
with the one before it is dropped until the driver zooms in (L11's rule). A recording with no x/z
(SimHub, B7) draws the straight strip the pop-up map already uses — distance across, coloured by the
same gain — under the sentence that says why there is no line.

## Session

- **Lap times over the session** (graph 9): every lap, grey when it is not pace, with the reason on
  the row. `analysis.series.lap_times` is the same data with a `coverage` column (a 25.3 s "timed"
  lap is 3 % of the circuit) and is not yet drawn — the tab draws from the report.
- **Sector grid** (graph 10): `analysis.series.sector_grid`, 200 m micro-sectors (CONTRACT §7),
  purple / green / yellow. On the 11:34 drive the reference lap's 127 sector times sum to 482.1993 s
  against its measured 482.1996 s.
- **Progress** (graph 11): `analysis.series.progress` — best lap per drive for this car, track
  and layout, from the sibling folders: the best lap `core.session.summary` states, as on History.
  Each mark also carries the best lap's own conditions (`conditions`, `condition_key` from
  `laps.pb.condition_key`), its `lap` number and its `laps` count.
- **Progress chart** (graph 11 drawn): `core.progress_chart` turns the same series into one inline
  SVG beside the table — one dot per row at the table's best lap, one polyline per condition key
  (a key with one drive is one dot), a legend with each key's drive count, and the quickest lap
  ringed and labelled `★`. Every colour is a page theme variable, so white, grey and dark need no
  redraw. The checkbox `progresschartswitch` hides `#progresschartdraw` and stores its answer in
  `localStorage['simcoach.progress_chart']`. The table above is unchanged; rows without a readable
  date stay in it and are named under the chart, and a series with no dated row draws no panel.
- **Grip circle** (graph 12), **shift rpm** (graph 13), **tyre temperatures** (graph 14):
  `analysis.charts`. Tyre columns are read from the lap CSV because the traces do not carry them;
  `tyre_temp_*_mid_c` is empty in every recorded row and is named missing, never drawn as 0 °C.

## Cost

The measurements are memoised per session folder (`session.json` mtime): the 13-lap drive costs 4.3 s
to load its traces, 9 s for the tyre table and 4.2 s for the sector grid, and a finished session never
changes, so the first render of the Session tab pays it once and later tabs render from memory.
`build_report` itself is 20 s on that drive and was already cached before this release.

## Interaction (G5d/G5e/G5f/G5g/G6, driver decisions 2026-11-30)

The charts keep the look the driver approved; everything here is added on top.

| input | Graphs | Lines |
| --- | --- | --- |
| wheel | zoom around the pointer, all six charts together | zoom around the pointer |
| drag | — (the charts are one axis) | **pan** |
| shift-drag | a box; the x range inside it is the new window | a box; the x/z inside it is the new view |
| middle-button drag | pan, **only while the pointer is over the plot** | same |
| double-click / double-tap | whole lap | whole lap |
| pinch / two fingers | zoom + pan | zoom + pan |
| slider, +, −, reset | the same window changes | the same view changes |

The middle button takes `preventDefault` on `mousedown` and `auxclick` **only inside the plot**, so the
browser's own autoscroll keeps working everywhere else on the page, and a middle click never opens a
link there. The pointer shows a grab hand while panning.

**Hover** — one tooltip next to the cursor with every visible lap's Δs, km/h, brake, throttle, gear and
rpm at that distance; the line under the charts keeps the short readout. The **legend** is a control:
clicking a lap's entry hides its lines everywhere (and strikes the entry through); clicking again
brings it back. **A corner's dot row** carries a `zoom` button to that corner; the waterfall bars and
the section buttons already did.

**Click on a chart (G5d)** opens a small map beside the pointer: the whole circuit from the reference
lap's x/z, a red dot where that point is, and the corner name and distance above it. It closes when
the pointer leaves the plot. A session without x/z (SimHub) shows a straight distance strip with the
corner names and the same dot.

**The lap selection is remembered** (G5g): every tab link carries `laps=`, and the selection is kept
in the browser per session id, so a reload or a later visit restores it. A session nobody has ticked
anything on keeps the default (best + most recent valid). A new lap finishing does not reset it.

**Lap lists are newest first** (G6): the Report and Session tables and the lap strip. The best lap
keeps its ★. (The pinned order test was updated deliberately — the old order was the driver's
complaint.)

## Delete on History (G9)

Next to Export: **Delete session**, and under it an expandable **delete single laps**. Both ask first,
naming the folder or the laps and the space that will be freed. What the code refuses, and says so:

* a session being recorded now (`session.inprogress` or a live pid in `session.lock`);
* a lap delete on a **damaged** `raw.csv.gz` — rewriting it from the readable part would throw the
  unreadable tail away;
* deleting every lap (that is what Delete session is for).

A lap delete removes the lap file, the lap's entry in `session.json`, and **that lap's rows in
`raw.csv.gz`**, rewritten through the F5/F6 temp + `os.replace` path. `session.json` keeps the numbers
in `deleted_laps`, so a later rebuild cannot bring them back. Every cache is dropped afterwards, so the
report, the graphs and the session tab rebuild from what is now on disk.

## Colour modes, Hide invalid, the hover box, folded corners (G11–G14, driver decisions 2026-11-30)

**G11 — three colour modes.** Three small squares at the top right of every page: outlined = **white**
(the default, and exactly the page as it was), grey = light grey, black = **dark**. One click switches,
the choice is remembered in the browser and applied by a script in `<head>` before the first paint, so
there is no white flash. Every colour the app draws comes from a theme variable — page, tables, tabs,
buttons, tooltip, pop-up map, track map, sector grid, bar chart, the Delete box — and the two scripts
that draw in JavaScript read the same variables and redraw when the mode changes. **The lap colours
are not theme variables**: they keep their values in all three modes, because the driver asked to be
consulted before those change.

**G12 — the hover box stays off the curve.** The floating box with every lap's values is placed on the
side of the cursor away from the delta line (high on its chart → the box goes below, low → above),
flips to the other side of the cursor near the right edge, and is **88 % opaque with no blur** where it
still has to overlap. All the information stays.

**G13 — Hide invalid.** A button next to **End session**, on every page. It reads "Hide invalid" while
everything is shown and "Show all (N hidden)" after a click, with a line saying how many laps are
hidden. **N is the session's own number**, from one authority — `core.serve.hidden_lap_numbers(report)`:
a lap is hidden when it is not valid, or when its file could not be read (the rows the Report prints as
`unreadable`). Out- and in-laps of a clean drive are valid and stay. The server renders N into the
button (`data-hidden`) and into the "… hidden" line, and the script prints what it is given instead of
counting rows: a `bad` row is not an invalid lap (the Session tab's strip greys a valid out-lap too) and
on a filtered page the rows are already gone, which is why the button once read "0 hidden" on Graphs
and Lines said 3 for the Imola session whose report said 4. On a session page the **server** filters —
the lap table, the tick boxes, the Session tab's lap strip, sector grid and one-corner dots — so the
charts and the tables agree; the analysis is untouched (best lap, reference, deltas and repeats are
computed from every lap, and a crash lap stays one click away). The choice is remembered in the browser
**per session** (`simcoach.hide_invalid.<session_id>`, rendered as `data-key`, like the lap selection)
and carried across the tabs; `/` and `/history` show several sessions at once, so they keep one key for
the list (`simcoach.hide_invalid`) and hide the invalid rows of the tables they draw.

**G14 — the corner buttons fold away.** On Graphs and Lines, "whole lap" stays where it was and one
more button — **"Corners (51) ▸"** — shows or hides every individual corner button (the "unnamed …"
stretches included). Collapsed by default, the state remembered, and the buttons themselves unchanged.

## Not done

- **Graph 6** (track map coloured by time gained/lost) has its data (`analysis.series.line_gain`) but
  no drawing; the Lines tab draws position, not gain.
- **Clicking a corner in the Report tab** does not jump to the Graphs tab zoomed on it. The waterfall
  bars, the section buttons and the corner-dot rows do zoom, and the Session tab's lap rows open
  Graphs — the Report tab's corner rows are still plain text.
- **Track edges** on the Lines tab: nothing in the app knows where the white lines are, and the
  track-edge estimate is not implemented. The lines drawn are the driven lines.
- The turn-in / apex / exit **marks** are drawn on the Lines tab (v0.3.6); what is still missing is
  the *faster line per stretch* colouring of graph 15 — the marks are per lap, the gain colouring is
  not drawn.
