# Deterministic corner numbering on the 20.8 km Nordschleife

Object: an algorithm and a stored table that give
the **same corner count and the same corner numbers** across sessions, cars and drivers' lines,
keyed by game + track + layout — with failure modes demonstrated numerically, not asserted.

Everything below is either (a) a claim with the URL fetched and a quotation, or (b) a
computation that was run, reproducible from the files listed in §7. §8 lists what could not be verified.

---

## 1. The headline design decision

**Corner numbers must be a stored lookup table, not a per-lap inference.**

Every geometric corner detector that was run is a function of *the line that was driven*: two laps of the
same track by two drivers disagree about where corners start by up to 66 m, and the number of
detected corners changes by 2 (§4, E2). A numbering scheme that re-detects corners each lap
therefore cannot be stable, by construction. The scheme that is stable is:

1. Build the table **once**, offline, from an external geometry (OSM), keyed by
   `game + track + layout_hash`.
2. Store, for each corner, the **arc-length interval** it occupies, in the track's own
   lap-distance coordinate.
3. At runtime, `corner_id` for a frame is a pure **interval lookup** in `lap_dist_m`
   — zero dependence on the driver's line, the car, the weather or the frame rate.
4. Per-lap curvature analysis is used only as an **integrity check** (is this really the same
   layout, in the same direction, with a sane origin?), never to assign numbers.

The rest of this document justifies each of those four lines with numbers.

---

## 2. Sources fetched

| # | Source | URL actually fetched | Quotation used |
|---|---|---|---|
| S1 | Nürburgring (operator) — Nordschleife page | `https://nuerburgring.de/info/nuerburgring/race-tracks/nordschleife` | "20,832 Kilometer, 73 Kurven, 300 Meter Höhenunterschied – das sind Werte die das Herz jedes Rennfahrers und Motorsport-Fans höher schlagen lassen." |
| S2 | German Wikipedia, Nordschleife (HTML via REST API) | `https://de.wikipedia.org/api/rest_v1/page/html/Nordschleife` | "Heute ist die Nordschleifenrunde 20,832 km lang, hat offiziell 73 Kurven (**je nach Zählweise sind es mitunter noch mehr**)" |
| S3 | OSM API, relation 38566 full | `https://api.openstreetmap.org/api/0.6/relation/38566/full.json` | relation tags: `route=road`, `name=Nürburgring Nordschleife`, `operator=Nürburgring 1927 GmbH & Co. KG`, `wikidata=Q896797`, `wikipedia=de:Nordschleife` |
| S4 | Nominatim, POI search | `https://nominatim.openstreetmap.org/search?q=Caracciola-Karussell&format=jsonv2` | node `305793147`, `50.371919, 6.98599`, display_name "Caracciola-Karussell, Herschbroich, Adenau…" |

S2 also carries a 30-row table of section names with kilometre marks measured from an official
origin (`0,000 T13` … `20,235 Hohenrain`). It was transcribed to `work/wiki_sections.csv` and used
as an **independent** cross-check on the OSM geometry (§5).

---

## 3. Reference geometry

| Claim | Source / evidence | Confidence | Driver must confirm |
|---|---|---|---|
| The Nordschleife is 20,832 m long | S1 quotation above | high | that AMS2's own `lap_dist_m` spans ≈20832 m (a real lap's max `lap_dist_m`) |
| "73 corners" is a **convention**, not a measurement | S2: "je nach Zählweise sind es mitunter noch mehr" ("depending on how you count, sometimes more") | high | nothing |
| OSM relation 38566 is a single closed ring of 53 member ways, 1068 vertices | S3, chained by shared endpoints; `work/assemble.py`, 0 gaps, 0 flips needed, `closed=True` | high (own computation, reproducible) | nothing |
| Its 2-D centreline length is **20,785.7 m** (0.22 % short of 20,832) | `work/assemble.py` output; the shortfall is expected: OSM carries no elevation and the Nordschleife climbs ~300 m (S1) | high for the number; **medium** for the explanation (elevation is not in the OSM data, so the 3-D length is not measurable here) | the game's own lap length |
| 44 of the member ways carry the circuit's **official section names** in driving order (Hatzenbach → … → Galgenkopf → Döttinger Höhe) | S3 way tags, `work/build.py` output | high | nothing |
| The official lap-distance origin (S2's `0,000 T13`) sits at OSM arc length **2041 m** ± ~340 m | §5 circular fit; the OSM `T13` way starts at 2093 m — 52 m away | medium | **yes**: `lap_dist_m` at the Karussell apex on a real lap pins the origin exactly |

**Why the section names matter more than the corner count.** S2 says the count is a matter of
convention, so *matching 73* is not a correctness criterion — §4 shows that the detector can be
tuned to produce any number from 27 to 74. What is not conventional is the **named sections**:
Hatzenbach, Flugplatz, Karussell, Brünnchen … are the vocabulary drivers and engineers actually use.
The table therefore numbers corners *and* carries the section name of each, so the numbering is
human-checkable.

---

## 4. Failure modes, each demonstrated by running the algorithm

All numbers below are from `work/experiments.py` and `work/experiments2.py`
(outputs in `work/experiments.json`, `work/experiments2.json`). Reference segmentation:
κ on ≥ 1/150 m⁻¹, off ≤ 1/300 m⁻¹, min length 15 m, merge gap 25 m, heading smoothed over 20 m
→ **50 corners** (21 left, 29 right).

### E1 — Reversed track direction

Running the identical detector on the reversed polyline yields 50 corners again, but
**29 left / 21 right** instead of 21/29, and the corner near reference apex 1944 m (a right-hander)
becomes a differently-shaped pair. **A reversed lap silently produces mirrored, re-ordered
numbers.** Therefore direction is not an assumption; it is tested (§6, D1) and stored in the table
(`"direction": "forward"`).

### E2 — Different driver line (the core motivation)

The reference path was perturbed three ways; the perturbed path was re-segmented and its corners
matched to the reference by nearest apex within 150 m:

| Perturbation | Corners found | Δ length | Matched | max │Δs│ | p95 │Δs│ | sign flips |
|---|---|---|---|---|---|---|
| Chord-cut (30 m moving average) | 48 | −50.2 m | 48/50 | 66.0 m | 49.6 m | 2 |
| Lateral offset, +4 m right | 50 | −24.8 m | 50/50 | 28.0 m | 24.5 m | 0 |
| Lateral offset, −4 m left | 49 | +25.1 m | 49/50 | 29.0 m | 24.6 m | 0 |

A 30 m chord-cutting line — ordinary driving variance — loses 2 corners outright and moves
boundaries by up to 66 m. **This is the quantitative case for the stored-table design.**

### E3 — Layout identification (hash)

Hash = SHA-256 over the point set of the centreline quantised to 1 m, order-insensitive.

| Variant | Result |
|---|---|
| identical | SAME `edc6357d573ee8b1…` |
| start point rotated by 37 % of the ring | SAME |
| polyline reversed | SAME |
| scaled ×1.0001 | DIFFERENT |
| translated 50 m | DIFFERENT |
| one vertex deleted | DIFFERENT |

So the hash identifies the **layout** (start-point and direction invariant) and a *different
layout* — e.g. the 24 h circuit (Nordschleife + GP-Strecke, >25 km per S1) — cannot be mistaken for
this one. Direction is a separate stored field, precisely because the hash deliberately ignores it.

### E4 — Parameter sensitivity of the corner count

| Apex radius threshold | 100 m | 150 m | 200 m | 250 m | 300 m | 350 m | 400 m |
|---|---|---|---|---|---|---|---|
| Corners found | 27 | 49 | 57 | 60 | 67 | 70 | 74 |

The count is a monotone function of one arbitrary parameter; **73 is reachable** between a 350 m and
a 400 m threshold, which is why "we found 73, so we are correct" would be worthless evidence.
The table pins the parameter set (`params` in the JSON) so the count is *reproducible*, and the
per-corner **section names** make it *checkable* against S2/S3.

Landmark cross-check (detector vs OSM named sections):

| Section (OSM) | Interval (m) | Corner found | Handedness |
|---|---|---|---|
| Karussell | 14149–14301 | apex 14227, R 35 m | **L** |
| Mini-Karussell | 18941–19322 | apex 19128, R 54 m | L |
| Schwalbenschwanz | 18450–18941 | 18719 R 119 m, 18887 L 82 m | R then L |
| Bergwerk | 11030–11434 | apex 11126, R 61 m | R |
| Aremberg | 5882–6265 | apex 6054, R 61 m | R |
| Brünnchen | 16315–16802 | 16400 R 67 m, 16619 R 65 m | R, R |

---

## 5. Independent cross-check of the geometry against a second source

S2's 30 kilometre marks vs the OSM arc length, aligned by a **circular** offset (the relation does
not start at the official origin, so a plain linear fit is invalid — one was tried first and it
returned slope 0.48 and 5.4 km RMS, i.e. nonsense):

- circular offset: `official_m = osm_s + 18744.5 (mod 20785.7)`
- i.e. official 0 m ↔ OSM s = **2041 m**, while the OSM `T13` section starts at **2093 m** — 52 m apart
- residual RMS **340 m**, max 1128 m (Hohe Acht), 22 of 30 within 291 m
- residual slope **+3.95e-3 m/m** → 82 m over a lap, i.e. the two sources agree on the *scale* to
  about 0.4 %

**Interpretation (medium confidence):** the OSM geometry and the Wikipedia kilometre table are
consistent in order, length and origin. They disagree by up to ~340 m RMS because each source
places a "section start" where its editors chose to. Neither can calibrate corner boundaries to
better than a few hundred metres — which is exactly why the origin and scale must be **measured once
from a real lap** and stored, rather than derived from either source.

---

## 6. Runtime contract (the actual deliverable)

### 6.1 Calibration, once per `game + track + layout`

From one clean lap record, compute:

```
scale      = 20832 / max(lap_dist_m)        # official m per game unit; or fit to the table length
shift      = argmax_θ corr( κ_lap(d) , κ_table((d·scale + θ) mod L) )
```

Then store `(scale, shift)` in the table. Measured evidence:

- **D2** — a lap whose origin was genuinely displaced by 1234 m was recovered as **1252 m**
  (error **+18 m**, correlation **0.978**). The recovery is not exact, but the error is 1.5 % of the
  lap and 1/4 of the closest corner spacing, so it cannot renumber anything; it is a calibration aid,
  and the driver confirms the final value.
- **D3** — if the scale is taken from the *official* length instead of measured, the residual
  0.22 % accumulates to **46.3 m** of drift by the end of a lap, and 9.2 % of rows land in a
  different corner interval. 46 m is comparable to half the minimum apex spacing (75 m), so
  **the scale must be measured, not assumed**.

### 6.2 Per-frame assignment (cheap, deterministic)

```
u = (lap_dist_m * scale + shift) mod L
corner_num = k   iff  s0_k <= u < s1_k
corner_num = 0   otherwise (straight)
corner_id  = "NS" + zero-padded official arc length of the apex + "L"/"R"
```

Note that one corner straddles the origin in the shipped table (corner 1: `s0 = 20819.7`,
`s1 = 89.1`), so the interval test must be done on the circle, not on a line — a naive
`s0 <= u < s1` drops exactly the corner that contains the start/finish line.

`corner_id` is a **position-named** identifier (`NS12055L` = left-hander at 12,055 m), so it stays
meaningful even if the numbering convention is later changed — renumbering is then a display-layer
change, not a data migration.

### 6.3 Per-lap integrity check (the only place curvature is used at runtime)

| Test | Pass condition | Detects |
|---|---|---|
| layout hash | equals table hash | different layout (24 h circuit), wrong track |
| **direction**: `corr(κ_lap, κ_table)` forward vs reversed | forward must win by ≥ 0.5 | reversed track / mirrored data |
| origin residual | recovered shift within ±100 m of stored | wrong `lap_dist_m` origin, session restart mid-lap |
| corner count sanity | `len(detected)` within ±5 of table | truncated lap, pit-stop lap, missing frames |

**D1 evidence:** on a simulated lap (different line, rotated 37°, scaled 0.999, other world origin),
forward correlation **+0.978 at shift 18 m** vs reversed **+0.300** → margin **+0.678**, verdict
FORWARD. Control on a genuinely reversed lap: forward +0.296, reversed **+1.000**, verdict REVERSED
correctly. The test separates the two cases with a wide margin in both directions.

### 6.4 Which failure modes remain, and what absorbs them

| Failure | Mechanism it breaks | Absorbed by |
|---|---|---|
| Different line | per-lap detection (±66 m, ±2 corners, E2) | not used at runtime — table lookup |
| Reversed track | numbering order and handedness (E1) | direction test (D1) + stored `direction` |
| Different layout | everything | layout hash (E3) |
| Wrong origin / restart | every number shifted | calibration + origin residual check |
| Hairpin that looks like two corners | count | intervals are stored, so it is fixed **once** in the table; the Karussell is one corner (R 35 m), the Schwalbenschwanz is two (R 119 then R 82) — decided offline, reviewed, frozen |
| Apex spacing near the limit | ambiguous nearest-apex matching | assignment is by **interval**, not nearest apex; min apex spacing is **75 m**, so intervals never overlap |

---

## 7. Canonical-column interaction

Canonical frame columns are fixed by the problem statement. This document **does not re-source
them** (that is the job of `ams2-shm.md` and `ams2-units-and-signs.md`); it states honestly what it consumes and adds.

| Canonical column | Role for corner numbering |
|---|---|
| `lap_dist_m` | **required** — the sole input to the runtime interval lookup. Metres along the lap, monotone; must reset at the lap boundary. |
| `x_m`, `y_m`, `z_m` | **used only at calibration**, to compute `κ_lap` from the driven path. Orientation/units not assumed: the calibration fits a 2-D similarity, so any consistent ground plane works. Which two axes are the ground plane is **not verified here** (`ams2-units-and-signs.md`'s problem); the code fits the plane by taking the two axes of largest variance, which is a workaround, not a sourced fact. |
| `speed_kmh` | not used. (A speed-based corner definition was considered and rejected: it is car-dependent.) |
| `t_s`, pedals, `clutch`, `steering`, `gear`, `rpm`, `max_rpm`, `lat_g`, `long_g`, `yaw_rate_dps`, `wheel_rps_*`, `tyre_temp_*` (surface and 12 in/mid/out), `tyre_wear_*`, `fuel_l`, `lap_valid` | **not provided by this document** — not needed for corner numbering, and not sourced here. |

New, derived (not canonical, clearly additive):

| New column | Type | Definition |
|---|---|---|
| `corner_num` | int ≥ 0 | 1..N from the table interval lookup; 0 = on a straight or outside all intervals |
| `corner_id` | string | `"NS" + apex distance in official metres (5 digits) + "L"/"R"`, e.g. `NS12055L` |
| `corner_name` | string, nullable | OSM section name (`"Karussell"`, `"Brünnchen"`, …) or empty — **empty, never a guess** |

A lap with `lap_valid = 0` must still get `corner_num` (it is a geometric property), but analysis
must filter on `lap_valid`.

---

## 8. What could NOT be verified

1. **AMS2's own `lap_dist_m` semantics for this track** — whether it counts from T13, from the
   Antoniusbuche end, resets exactly at the line, or wraps. Nothing here can verify it; it is the
   single most important thing to check from one real recording.
2. **AMS2's world coordinates** — whether `x/y/z` for the Nordschleife are metric, which axis is up,
   and the handedness. The table is therefore **not** calibrated against game coordinates; the design uses
   `lap_dist_m` for assignment and a similarity fit for calibration, so it survives any consistent
   world frame.
3. **The Karussell is a left-hand hairpin** — the geometry says LEFT (κ > 0, R 35 m) and that is
   consistent with the OSM section order, but **no** source asserting its handedness was
   fetched. The left/right convention is therefore validated only internally (mean κ = −2π/L for
   a clockwise loop, which the code does check) and by the section geometry, not by an external description.
   **Unverified.**
4. **The 44 OSM section names are the circuit's official names** — S3 tags them, and they match S2's
   list, but OSM is a secondary source; no Reiza/Nürburgring document listing them was fetched.
   Medium confidence.
5. **Whether AMS2 ships a Nordschleife layout whose start/finish differs from the real one** (e.g. a
   lap starting at the GP-circuit join). Unverified; the origin shift parameter exists precisely for
   this.
6. **Whether OSM's 20,785.7 m is within 0.2 % of the real centreline.** The 0.22 % gap to 20,832 m
   is consistent with missing elevation, but the 3-D length could not be measured from OSM data
   (no elevation in the relation) and no DEM was fitted.
7. **No real telemetry was processed.** Every lap used here is *synthetic* (the OSM centreline,
   perturbed and re-placed). The failure-mode numbers are therefore quantitative but the residual
   error on a real AMS2 lap is unknown — expect it to be at least the OSM-vs-game centreline
   difference, which this analysis cannot bound.

---

## 9. Files

| File | What it is |
|---|---|
| `work/build.py` | builds the table: assemble OSM ring → sections → corners → `nordschleife_corners.json` |
| `work/corners.py` | resampling, heading, signed curvature, hysteresis segmentation |
| `work/assemble.py` | OSM relation → ordered closed polyline, length report |
| `work/align.py` | circular-offset cross-check vs the Wikipedia km table |
| `work/experiments.py`, `work/experiments2.py` | E1–E5, D1–D4 |
| `work/sweep.py` | parameter sweep of the corner count |
| `work/nordschleife_corners.json` | **the table**: 50 corners + 44 named sections, hash, calibration |
| `work/experiments.json`, `work/experiments2.json`, `work/alignment.json` | raw results quoted above |
| `work/rel38566.json`, `work/wiki_sections.csv`, `work/nordschleife_enu.csv` | inputs (OSM API response, transcribed km marks, projected centreline) |

Reproduce with `cd work && python3 assemble.py && python3 build.py && python3 align.py &&
python3 experiments.py && python3 experiments2.py`.
