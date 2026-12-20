# Better track edges from the driver's own laps — study

**Question:** *"Better track edges from the driver's own laps. Study first
and show the error."* Can the white lines of the track be drawn from the positions the driver's own
laps already carry — and if not, how far off is today's outline and what do the laps actually
measure?

**Bottom line: not worth building as track edges.** The driver's laps give a **driven corridor**
around their own line, not the track's edges. On the Nordschleife the corridor of 11 qualifying laps
is a median **2.18 m** wide; adding laps widens it slowly and a least-squares fit puts its limit at
**3.2 m** — about 37 % of the mapped road width (median 8.0 m). It covers **0.70 %** of the 2 m
stations with any wheel-off evidence from the counted laps (1.22 % if the three invalid whole laps
are added). Where the game's terrain channel does show a wheel off the road, the OpenStreetMap
relation's own `width` tags agree with the game to within the car's half track width (0.8 m assumed)
for 69.5 % of events — the mapped outline is the better edge source. The laps' one real use is to
show where today's map is off: the driven line sits a median 1.09 m from the mapped centre and 1.19 %
of its points lie outside the mapped width, by up to 5.28 m, mostly at the two ends of the anchored
Nordschleife window and at Kallenhard 3 and Wehrseifen 2.

Measured on Linux with Python 3.12 (numpy 2.5.3) on 2026-12-20, on the two native Nordschleife
drives in this workspace; the numbers are reproduced by
`docs/reference/tools/track_edges_study.py` and the pictures by
`docs/reference/tools/track_edges_pictures.py`.

---

## 1. What was measured, and on which laps

| Drive (native window) | Laps in `session.json` | Qualifying laps (`laps.pb.qualifying`) | Rows per lap | Median row spacing |
| --- | --- | --- | --- | --- |
| `2026-12-12_0335_ams2_nurburgring-2020_…-2` | 8 | 4 (2, 5, 6, 7) | 16 865 – 17 596 | 1.38 – 1.45 m |
| `2026-11-29_1603_ams2_nurburgring-2020_…-2` | 17 | 7 (3, 4, 9, 10, 11, 15, 16) | 18 909 – 21 082 | 1.13 – 1.25 m |

* **Counted set: 11 qualifying laps** of one car (Formula HiTech Gen1 Model3) on
  `Nurburgring_2020 / Nordschleife_2025_24hr`, 25 389.48 m — the same rule the pages use
  (`laps.pb.qualifying`: timed, valid, usable, whole, possible).
* **Wider set: 14 whole timed laps** — the 11 above plus laps 7, 12 and 13 of the 16:03 drive
  (`valid` false, whole). They are used only for the terrain-evidence count, and never as line
  evidence.
* The SimHub copy of the 12 Dec drive (`…model3` without `-2`) records no `x_m`/`z_m` at all
  (0 of 23 081 rows), as the manual says; the other SimHub drives in `sessions/` (14:37, 16:04,
  19:01 and the Imola copy) also carry no positions. They contribute nothing to an edge
  measurement.
* **The 163-folder pool adds no lines.** It is 82 copies of the 12 Dec native folder and 81 copies
  of its SimHub twin: every one of the 8 native and 8 SimHub `lap_*.colz` files is byte-identical to
  the source (`cmp`, 2026-12-20). The pool's 163 folders hold **652 qualifying lap entries**, but
  only **2 distinct lap-file bundles** (4 native lines and 4 position-less SimHub laps). A pool-aware
  edge estimate would have to deduplicate by recording, not by folder. Walking all 163 folders
  (`core.session.one_walk()` + `summary` of every folder) took **8.43 s** on an empty verdict cache,
  **1.5–2.0 s** with the verdict cache present, and **0.04–0.05 s** warm.
* **Reference line** for the corridor: the quickest qualifying lap, 12 Dec lap 2 (448.24 s in the
  facts, 25 389.48 m), sampled on a 2 m grid (12 695 stations, 0 – 25 388 m), the same grid
  `analysis.track_limits.band` builds. 40 of its 12 695 cells (0.3 %) are stale by more than 3 m
  or empty because of row gaps; those are skipped (`§4`).
* **The OpenStreetMap relation 38566** (`analysis/data/osm/relation-38566.json`, Nürburgring
  Nordschleife, ODbL): 53 ways, 20 785.7 m ring, all 53 ways carry a `width` tag:
  7.0 – 12.0 m; length-weighted median **8.0 m**, mean **8.66 m**, 70.4 % of the ring under 9 m.
  The relation covers the Nordschleife only; the anchored window is **4 345 – 25 050 m** of the
  25 389.48 m layout (20 705 m, **81.5 %**). The GP loop (4 684 m, 18.5 %) has no coordinates in it,
  and 120 m of ring arc at the junction are not driven.
* **SimHub's map file was not read for this study.** Its numbers are the ones `core/map_view.py` recorded
  when it was measured on the rig: 12 696 samples, 1.98 m average spacing, path length 25 100.2 m
  against the game's 25 389.48 m (**289.3 m shorter, 1.14 %**), averaged over 106 recorded laps,
  and no width. **Not re-measured here.**

Commands (from the repository root, with the drives in `sessions/`):

```
python3 docs/reference/tools/track_edges_study.py --sessions sessions --out out \
    [--pool <a sessions-shaped folder of copies, optional>]
python3 docs/reference/tools/track_edges_pictures.py --sessions sessions --out out \
    --pictures pictures
```

The scripts write `results.json` (every number quoted here), `corridor.csv` (per 2 m station) and one
`offsets_*.csv` per qualifying lap (per 5 m) into `--out`; the pictures are
`nordschleife-whole.png`, `nordschleife-zooms.png` and `evidence.png`.

## 2. What the recorded rows and the existing analysis give about the edges

**The rows.** 75 columns per lap. `x_m`, `y_m`, `z_m` are present in every row of every native lap
(0 empty cells), `lap_dist_m` spans the whole layout, and `terrain_fl/fr/rl/rr` are present in all
11 qualifying laps. Over the 11 laps (209 299 rows, 837 196 wheel samples):

| terrain code | samples | share |
| --- | ---: | ---: |
| 0 road | 824 637 | 98.50 % |
| 3 bumpy road | 7 879 | 0.94 % |
| 40 rumble strip (+ 10: 607, 41: 5) | 2 866 | 0.41 % |
| 7 grass | 631 | 0.075 % |
| 26 grasscrete | 221 | 0.026 % |
| 46 run-off road | 197 | 0.024 % |
| 11 drain | 153 | 0.018 % |

The off-surface codes of `analysis.offtrack` (7, 8, 26, 46, 47, 49) are 1 049 wheel samples,
**0.125 %**; 552 rows (0.26 %) have at least one wheel off the road. `analysis.offtrack`'s own
excursion detector (`find_excursions`) reports **22 excursions** on the 11 qualifying laps (no pit
lane) — 214 rows with exactly one wheel off, 248 with both wheels of one side off, and 78 on/off
transitions. They touch **84 distinct 2 m stations** with a single-wheel-off row and **89** with any
off row: **0.70 %** of the 12 695 stations. With the three invalid whole laps the wider set gives
**37 excursions** (5 pit-lane, separated by the detector), 456 single-wheel-off rows and 155 stations
(**1.22 %**). The busiest 100 m stretches are Wehrseifen 2 (175 rows in the counted laps),
the 4 000–4 100 m run-off, Hohenrain 1 (56), 1 900–2 000 m (43), Karussell (35), 600–800 m (59),
Mini-Karussell (21).

**`laps.facts`.** The stored facts hold the 2 m drawing line (`LINE_STEP_M = 2.0`, positions in
centimetres) and the 200 m mark lattice — position, not width. There is no edge or surface
information in a facts record beyond the excursion spans, which are attached to the lap.

**`analysis.track_limits.band()`** is the one existing piece that turns the laps into a width: the
corridor the driver's laps have driven, around the quickest qualifying lap, from rows whose four
wheels are on the road (kerbs count as road), filed at the nearest 2 m station and smoothed over
16 m. Measured here:

| drive | laps used | stations covered | median width | p90 | p95 | max | cold | warm |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2026-12-12 | 4 | 12 695 | 1.31 m | 2.60 m | 3.17 m | 6.23 m | 0.22 s | 0.8 ms |
| 2026-11-29 16:03 | 7 | 12 631 | 1.87 m | 3.52 m | 4.53 m | 33.55 m | 0.40 s | 0.9 ms |

The 12 Dec maxima are real line differences: 6.23 m at the Karussell (16 342 m), where lap 2 takes
the inside of the banked loop and laps 5/6/7 the outside, and 5.64 m at the GP-loop hairpin
(750 m). **The 16:03 band's outliers are not**: 33.55 m at 3 488 m, 23.16 m at 12 746 m
(Exmühle), 17.57 m at 11 008 m (Spiegelkurve) and 11.10 m at 18 482 m (Eschbach 2) sit at the end
of the reference lap 10's row holes (67.6 m at 3 491 m, 48.8 m at 12 689 m, 42.4 m at 11 012 m,
and lap 16's 64.4 m at 14 570 m). `_measure` files a point at the station nearest in x/z within
50 m of its own distance and has no along-track gate; with the reference's row hole the nearest
station is the last cell before the hole, and a point 35 m further on is reported 33 m to the side.
A method built on this must gate by along-track distance and skip stale reference cells. Our
prototype does: 189 filed points were refused at stale stations, 0 by the 10 m gate (largest
accepted drift 8.0 m).

**`analysis.gazetteer` anchor.** The shipped anchor (measured on the 2026-11-29 11:34 drive, lap 3,
not in this workspace) stores residual median 1.64 m, p95 4.36 m, max 9.86 m. Re-measured here with
`anchor_from_lap` on each of the 11 qualifying laps: median **1.28 – 1.59 m**, p95 **3.01 – 3.81 m**,
max **7.58 – 9.79 m**; rigid rotation −0.82° to −0.84°, rigid scale 0.9997 – 1.0000, 81.6 % of the
5 m samples inside the 10 m inlier window (the Nordschleife window; the rest of the lap is the GP
loop).

**`analysis.corners`** numbers corners from the driven line's curvature; **`analysis.drivable`**
uses the stored excursion spans and join bounds. Neither states a track edge. The only width in the
tree is `analysis.track_limits.band` above, and it is used to clamp the ideal line — not drawn.

## 3. Where today's outline disagrees with the driven laps, in metres

Today's outline in the app is one of: the chosen lap's own driven line (`core/track_sheet.py`,
labelled "this lap's own driven line (x/z)"), SimHub's map file for the track length
(`core/map_view.py`), or the OpenStreetMap relation anchored by the corner-name table; the Lines
tab draws the driven lines and **no edges** (`docs/reference/session-page.md`).

**Driven line against the OSM ring** (45 559 in-window samples of the 11 qualifying laps, 5 m grid;
signed offset positive = left of the driving direction):

* |offset from the mapped centre|: median **1.09 m**, mean 1.32 m, p95 **3.25 m**, max 9.78 m.
* signed offset: median −0.37 m, mean −0.39 m, p5 −3.00 m, p95 +2.22 m — the driven line sits about
  0.4 m to one side of the mapped centre on average.
* **540 samples (1.19 %) lie outside the mapped width** (`|offset| > width/2`): excess median
  0.67 m, p95 2.96 m, max **5.28 m**. By 100 m stretch, the worst are:

| stretch | corner | worst excess | notes |
| --- | --- | ---: | --- |
| 4 300 – 4 400 m | near Sabine-Schmitz-Kurve | 5.28 m | the first metres of the anchored window (4 345 m) |
| 11 700 – 11 800 m | Wehrseifen 2 | 3.84 m | 19 samples outside |
| 25 000 – 25 100 m | Nordschleife-Start (T13) | 3.75 m | the last metres of the anchored window (25 050 m) |
| 10 700 – 10 900 m | Kallenhard 3 | 3.67 / 3.52 m | 57 + 55 samples outside — the most persistent disagreement |
| 24 800 – 24 900 m | Hohenrain 1 | 3.40 m | 48 samples outside |
| 18 700 – 18 800 m | Brünnchen 2 | 2.71 m | |
| 5 200 – 5 400 m | Hatzenbach 1 | 2.19 m | |
| 4 800 – 5 000 m | Hatzenbogen | 2.01 m | |
| 11 600 – 11 800 m | Wehrseifen 2 | 2.04 m | |

The two ends of the anchored window (4 345 m and 25 050 m) and Kallenhard 3 / Wehrseifen 2 are
where the mapped outline is measurably wrong: the driven line there is outside the mapped width by
3.5 – 5.3 m, more than the fit residual alone explains.

**Corridor against the mapped width** (11-lap corridor over the 10 348 fresh stations inside the
window):

* 93.5 % of the corridor lies inside the mapped band; **673 stations (6.5 %) poke outside**, excess
  p95 1.87 m, max **3.60 m** (Hohenrain 1), then Kallenhard 3 (3.58 m), Hohenrain 2 (3.40 m),
  Hatzenbach 1 (2.23 m), Hocheichen 1 (2.19 m), 7 250 m (2.06 m), Wehrseifen 2 (2.04 m).
* Corridor width / mapped width: median **0.247** (p10 0.152, p90 0.378); **no station** has a
  corridor wider than the mapped road (0 of 10 348).
* Corridor centre vs mapped centre: median **1.21 m**, p95 3.36 m, max 6.37 m.
* Unused margin from the corridor edge to the mapped edge: median 2.45 m on one side and 3.92 m on
  the other (p95 5.1 / 6.5 m).
* The only place the corridor approaches the mapped width is outside the ring window: the GP-loop
  hairpin (642 – 744 m), where the 11 laps span up to **10.18 m** (the two drives disagree by 7.7 m
  there — inside vs outside line). The widest in-window width is 7.78 m at Wehrseifen 2.

**The app's own line as outline.** A single driven line is not an edge: 11 laps spread a median
2.18 m around the reference, up to 10.18 m at the GP hairpin and 7.78 m in the window. Drawing it
as "the track" is the same class of error as today's map, only larger at corners.

**SimHub's map file.** Not read for this study and not re-measured. By its own recorded measurement
(`core/map_view.py`): 12 696 samples, 25 100.2 m path against 25 389.48 m (289.3 m short, 1.14 %),
averaged over 106 laps — a driven line like any other, with no width. It covers the whole layout,
including the GP loop the OSM relation lacks, which is its one advantage.

**A helper detail worth recording.** `analysis.charts._lateral` reads a missing reference cell as
`0.0` (`ref_x[lo] or 0.0`). At one stale cell of the 12 Dec reference (4 702 m, a 6.8 m row gap) the
ring offset spiked to −10.45 m against ~+3 m on the neighbours — a 13.5 m error at one station.
Filtering the 40 stale cells removes it. Any future map or edge comparison must skip them.

## 4. The method tried, and its measured error

**Method (prototype in `track_edges_study.py`).**

1. Reference line = the quickest qualifying lap on the 2 m grid.
2. For every qualifying lap, every 2 m cell whose four wheels are on the road (kerbs count as road,
   as in `track_limits._on_road`) is filed at the nearest reference station, with a 10 m
   along-track gate and stale reference cells skipped (the gate `track_limits.STATION_WINDOW_M`
   uses; the measured axis drift is ≤ 8.0 m).
3. `low`/`high` at each station = smallest/largest signed offset over the laps, smoothed ±8 m
   (min for low, max for high) — `track_limits.band`'s own rule, pooled over drives.
4. Terrain edge events: rows where exactly one wheel is off the surface (the car straddles the
   edge) are filed the same way and compared with the mapped width.

**Measured corridor width** (all 12 695 stations covered):

| set | laps | median | p90 | p95 | max |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2026-12-12 alone | 4 | 1.30 m | 2.60 m | 3.17 m | 6.23 m (Karussell) |
| 2026-11-29 16:03 alone | 7 | 1.90 m | 3.37 m | 4.20 m | 10.15 m (GP hairpin) |
| pooled | 11 | **2.18 m** | 3.82 m | 4.43 m | 10.18 m (GP hairpin) |

**Braking and apex zones do not rescue it.** The wide spots are corners — the GP hairpin
(10.18 m), Wehrseifen 2 (7.78 m), the Karussell (6.23 m) — but they are the exception: 299 of the
12 695 stations (2.4 %) are wider than 5 m, 146 of them inside the ring window, and only 43 (all
the GP hairpin, 642 – 744 m) exceed 8 m. At the Karussell the 11 m mapped concrete loop holds two
lines 5 – 6 m apart and the corridor reaches 6.23 m (57 % of the mapped width); every other corner
is narrower. Restricting an edge estimate to braking or apex zones would leave the straights —
the majority of the stations, median 2.18 m — with nothing, and would still not reach the edge in
the corners.

**How the width grows with laps** (mean over 30 random orders, median station width):

| laps | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| width (m) | 0.14 | 0.80 | 1.20 | 1.45 | 1.62 | 1.76 | 1.85 | 1.95 | 2.03 | 2.10 | 2.18 |

A least-squares fit of `w(N) = a·N/(N+b)` gives **a = 3.20 m**, b = 5.10 laps, rms 0.039 m. The
asymptote is the point: even with many more laps of the same kind the driver's own lines converge to
a **3.2 m** corridor — 37 % of the mapped median width (8.0 m, mean 8.66 m). The curve matches the
measured points to 4 cm, so the estimate is not an artefact of one point.

**Error of a single drive's corridor against the pooled one.** Using the 4-lap 12 Dec corridor
instead of 11 laps narrows it by a median **0.69 m** (87.7 % of stations wider with 11 laps); per
side the change is median 0.11 m (low) / 0.26 m (high), p95 1.79 / 1.58 m, max 7.74 / 7.14 m at
the GP hairpin. The two drives' corridors differ by median 0.43 m per side (p95 1.8 / 1.6 m, max
7.7 / 7.1 m at 650 – 800 m; next at Wehrseifen 2, 6.5 m). **Leave one lap out** of the 11: the
corridor changes by 0 at the median station, p95 ≤ 0.53 m, max 3.8 – 5.0 m. So one lap adds little
almost everywhere, and a few corners move by metres with each new line.

**Terrain edge evidence.** At the 84 stations where a counted lap put exactly one wheel off the
road, the car centre sits a median 0.94 m from the reference line (p95 7.0 m) — the clean
corridor's outer extreme already reaches the single-wheel-off centre (gap median 0.0 m, p95 0.99 m,
max 1.95 m). In the ring window (95 single-wheel-off rows of the counted laps), the car centre is a
median **4.65 m** from the mapped centre (min 3.07, max 7.59 m); the outer wheel, at the centre
plus the assumed 0.8 m half track, is a median **0.85 m** beyond the mapped half-width; and the
mapped edge lies within ±0.8 m of the car centre for **69.5 %** of events (60.5 % over the 185
events with the invalid laps added). That is the useful half: **where the game shows a wheel off,
the OSM width tags are right to about a metre** — and it is only 0.70 % of the stations (1.22 % with
the invalid laps). The half-track 0.8 m is an assumption: no channel records a car's track width.

**The error, stated plainly.** Taken as an edge, the 11-lap corridor is biased inward by the unused
margin — median 2.45 m on one side, 3.92 m on the other, p95 5.1 / 6.5 m — and its centre is a
median 1.21 m from the mapped centre. Its width is a property of the driver's repeatability, not of
the road: the same car at Monza gives a 2.60 m median corridor over 10 qualifying laps (p90 4.44 m,
max 17.75 m, 2 895 stations, 0.66 s cold) and at Imola 1.56 m over 4 laps (p90 3.79 m, max 9.23 m,
2 456 stations, 0.27 s cold). Three tracks, the same conclusion: 1.5 – 2.6 m of line spread, far
from a 7 – 12 m road.

## 5. Cost, if it were built

| item | measured |
| --- | --- |
| existing `track_limits.band` per drive | 0.22 s (4 laps) / 0.40 s (7 laps) cold; 0.8 – 0.9 ms warm |
| pooled 11-lap corridor (2 drives) | 0.66 – 0.69 s first call, 0.66 – 0.67 s second (two runs); 189 points refused at stale stations |
| anchor fit (`gazetteer.anchor_from_lap`), only when a track is first anchored | 2.1 – 2.2 s per lap |
| corridor cache per track | 101.6 kB as float32 (`2 × 12 695 × 4 B`), 50.8 kB as int16 cm, 203 kB as float64 |
| facts cache already present | 16 kB (16:03 drive, 17 laps) + 7.5 kB (12 Dec native, 8 laps) |
| 163-folder pool walk (`one_walk` + `summary`) | 8.43 s empty cache, 1.5 – 2.0 s cached, 0.04 – 0.05 s warm |

An 11-lap corridor costs ~0.7 s of CPU and reads 11 lap records — too much for the window that
records and not free on a page either: if it were built it belongs in the warm-up worker
(`core.warm_worker` / `core.no_window`) and on disk under the state root, like the ideal lap and
the phone report. Scales linearly: ~60 ms per lap, so 163 distinct native drives would be ~10 s
over ~800 laps (the pool here is copies and dedupes to 2 drives).

## 6. Verdict

**Not worth building as "track edges".** The reasons are the measurements above:

1. **The laps cannot see the edge.** Their envelope is 2.18 m wide at 11 laps and fits a 3.2 m
   asymptote; the mapped road is 8.0 m median. 99.30 % of the stations have no off-road row at
   all in the 11 counted laps (98.78 % even with the three invalid laps).
2. **Where the game does show the edge, it agrees with the OSM width tags** (69.5 % within the
   car's half track), so the laps do not improve on the existing outline where they have evidence.
3. **Today's real problem is not the lack of an edge estimator but the outline's gaps and shifts:**
   the OSM relation has no GP loop (18.5 % of the layout) and is 3.5 – 5.3 m off at Kallenhard 3,
   Wehrseifen 2 and the two window ends. None of that is fixed by drawing a driven corridor; the
   GP loop needs geometry the laps do not carry (SimHub's map file on the rig, or the driver-loaded
   aerial picture).

**What is worth doing instead** (ideas only, not built):

* Fix the two helpers the study exposed **before** any edge work: gate station filing by
  along-track distance (`track_limits._measure` has no such gate — 33.55 m at the 16:03 drive's row
  hole) and skip stale reference cells (40 of 12 695 on the 12 Dec reference); do not let
  `charts._lateral` read a missing cell as 0.
* If the driver wants to *see* the driven corridor, `track_limits.band` already computes it for the
  ideal line: a translucent band on Lines drawn from the cached band costs one cache read, and the
  study's 2.18 m median / 10.18 m GP-hairpin numbers can be its caption. It must be labelled "driven
  corridor", never "track edges".
* Use the terrain edge events (0.7 – 1.2 % of stations) as a **check** on a downloaded or
  driver-loaded picture: where a wheel went off, the edge should sit at the car centre ± the
  car's half track. That is a calibration aid for the picture fit, not a source of edges.
* For the GP loop, take the outline from SimHub's map file (already 25 100 m over the whole layout
  on the rig) or the driver's picture; do not derive it from the laps.

## 7. Limits, and what only the rig can check

* Measured on one car and one layout: two native drives (4 + 7 qualifying laps) plus 3 invalid
  whole laps for the wider terrain count. Monza and Imola were checked only for the corridor width
  contrast. Other cars or drivers who use more of the road may widen the corridor; the 3.2 m
  asymptote is this driver's line consistency on the Nordschleife, not a track constant.
* The 0.8 m half track width is an assumption (no column records it); every "outer wheel" number is
  ± that assumption, and the ±0.8 m agreement share is therefore approximate to about a car's own
  width.
* The SimHub map file was not read for this study; its numbers are quoted from `core/map_view.py`'s
  recorded measurement and are **not re-measured**. Comparing driven lines to that file directly is
  a rig step (the file is under `C:\Program Files (x86)\SimHub\PluginsData\Automobilista2\MapRecordsCloud\`).
* The OSM `width` tags are OpenStreetMap's, not a survey; where they are wrong, the terrain check
  only samples 0.7 – 1.2 % of the track.
* The 163-folder pool is copies; no claim is made about a pool of distinct drives beyond the linear
  per-lap cost.
* Windows, SimHub and the app's pages are not involved in this study; nothing here changes app
  code, `session.json` or any version constant.
