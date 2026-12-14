# The Nordschleife band numbers, and why a pool moves them (v0.3.29)

Answers the rig's question after the v0.3.28 check
(item 1 of the notes on that rig check): **the rig's own pool gives
`band_shift_m` 0.29, `band_wide` 1 on both Nordschleife drives, while the development copy measures
0.16 / 0 — which lap, sector and point moved, and why does a different corpus move it?**

**Scope.** No band code is changed: the specification allows a change only where a measurement names a
defect, and this note names none — the rule behaves as designed on every corpus the development copy can
build. The rule is pinned instead, so a pool cannot move the number silently:
`tests/test_g48_band_counters.py`. The measurements are `docs/reference/tools/band_pool.py`,
`band_corpora.py` and `band_census.py` (§7 has the commands).

**What is measured here, and what is not.** The rig's drives are not in the development copy. Every number
below is a reading of a drive named in its row (the copies in `.scratch/`), or arithmetic on the
rig's published numbers. `.scratch/j4/rigpool` is 37 folders but only **four recordings** — the
fixture has the rig's *shape*, not its bytes — and §4 shows exactly why that makes it answer 0.16 / 0
like the development copy and not 0.29 / 1 like the rig.

---

## 0. Bottom line

- **The number is a maximum over the points the ideal line actually draws, and which points those
  are is `analysis.theory.theoretical_best`'s choice over the whole pool.** Change the pool and you
  change which lap draws each sector, hence which points the band clamp touches. On the development
  copy's own drive, `band_fixed` (how many points moved) swings **40 → 116** across six pools while
  `band_shift_m` stays 0.16, because the same worst point happens to be drawn in all six.
- **On the development copy the worst point is 10 897.9 m — the strip the payload labels sector 55
  (10 800–11 000 m) — drawn by lap 10 of `2026-11-29_1603…-2`, moved 0.16 m.** It is not a wide
  line: that band cell's corridor is `[-1.47, 0.00] m`, i.e. the reference lap is its own outer
  edge, and the payload's **decimetre rounding** put the point 0.057 m outside it; the clamp then
  pulls it `BAND_INSET_M` = 0.1 m inside, so the move is 0.057 + 0.10 ≈ **0.16 m**. That is the
  decimetre-scale correction the clamp exists for, and it is the same point on both drives.
- **The 37-folder rigpool changes nothing: 0.16 / 0 / 72, the same 72 points, the same worst point.**
  It holds 86 considered laps against 9 here, but they are copies of four recordings, so every
  200 m sector is won by the same lap as before and the drawn line is identical (§4).
- **0.29 is not in these bytes.** A census over *every point of every qualifying lap* of the two
  Nordschleife drives that have positions (16:03-2: 224 points the clamp would move, 1134: 411)
  finds a maximum of **0.16 m and not one point over 0.2**. A 0.29 m move means the rounded point
  was **0.19 m** outside its corridor before the clamp — more than three times the worst excursion
  here — so the rig's point belongs to a lap the development copy does not have: a sector winner that is
  **not among the twelve fastest laps of its own drive**, which is the one way a lap can sit
  outside its own drive's band (`MAX_LAPS` = 12, `analysis/track_limits.py`). The rig's 16:03-2
  carries 17 laps against 13 here, and its pool is 37 different drives; both make that possible.
  The development copy's drives have at most **5** qualifying laps, so nothing is ever excluded.
- **`band_wide` 1 says the same thing**: exactly one point moved more than 0.2 m. The counter is
  `sum(1 for shift in band_fixed.values() if shift > 0.2)` (`core/ideal_overlay.py:1409`), and the
  test below re-derives it point by point, so a page that reads 0.29 / 1 must be showing one point
  moved 0.29 and every other move within the decimetre guard.

---

## 1. The rule the number comes from

`core/ideal_overlay.py` draws every point of the ideal line as a recording's own position rounded to
the page's decimetre, then pulls it inside **the band of the drive that recorded that stretch**
(`analysis.track_limits.band`). `_drawn_point` is the one rule:

* the band is a **2 m grid** of signed lateral offsets, **smoothed over 16 m** (`BAND_M`, `SMOOTH_M`);
* `_into_band` asks the band where the point *is* (`Band.station`, ±50 m search, and
  `Band.speaks_for` so a station out of reach says nothing — the rig's 43.76 m of v0.3.26);
* a point already inside any station's corridor is left alone; a point outside is moved along the
  station's normal until it is `BAND_INSET_M` = **0.1 m** inside the edge;
* **`BAND_GUARD_M` = 0.5 m** is the furthest a move may be. A bigger disagreement is not rounding:
  the point is drawn where the lap put it and **not counted** — the band is evidence, the recording
  is the truth;
* `band_fixed` counts the points that differ from their own rounded row, `band_shift_m` is the
  largest of those moves rounded to a centimetre, and `band_wide` counts the moves **over 0.2 m**.

So `band_shift_m` is bounded by construction by 0.5, and any value near it can only be a decimetre
correction (rounding + inset ≈ 0.1–0.17) or a small disagreement between the line and its band. A
0.29 is the second kind, and the census in §5 sizes it.

## 2. What the two Nordschleife drives measure here

The ideal lap over the development copy's own pool (`rd.same_track`, the five Nordschleife folders, four
drives after `laps.pb.one_copy`): 9 laps considered, 1 138 payload points, **72 points moved, worst
0.16 m, none over 0.2**. Identical on both drives, because the ideal depends on the pool and not on
the drive on screen.

The five worst moves of the drawn line:

| distance | move | payload sector | lap | read from |
| --- | --- | --- | --- | --- |
| 10 897.9 m | **0.16 m** | 55 (10 800–11 000 m) | 10 | `2026-11-29_1603…-2` |
| 1 927.7 m | 0.16 m | 9 (1 600–1 800 m) | 9 | `2026-11-29_1603…-2` |
| 6 420.3 m | 0.14 m | 33 | 10 | `2026-11-29_1603…-2` |
| 9 722.4 m | 0.14 m | 49 (9 600–9 800 m) | 3 | `2026-11-29_1134…` |
| 15 011.9 m | 0.14 m | 76 | 10 | `2026-11-29_1603…-2` |

(`point_sector` names the stretch whose own line drew the point, which at a join may run past its
own 200 m edge — that is why 1 927.7 m is reported under sector 9's stretch and not sector 10's.)

The 10 897.9 m point, worked out: the band station is 10 898.0 m, its corridor is
`low = -1.4732, high = 0.0000` (the reference lap 10 is the outermost evidence on that side), and
the band is one driven line there — the point at the edge rounds to `(-686.4, 4688.9)`, whose offset
is `+0.019`; the clamp takes it to `high - 0.1 = -0.1` and the drawn point is `(-686.3, 4688.8)`,
0.16 m from the raw row `(-686.447, 4688.856)`. Nothing here is a wrong line; it is the page's
decimetre and the 0.1 m inset.

## 3. Why the pool can move the number at all

`analysis.theory.theoretical_best(folder, folders=<pool>)` picks one lap per 200 m sector from every
lap the pool offers, and `core.ideal_overlay.build_line` draws that lap's own points. So the pool
decides **which points exist**, and `band_fixed` / `band_shift_m` are summaries of those points.
Measured on the same drive (`2026-11-29_1603…-2`, `band_corpora.py`):

| pool | folders | payload points | `band_fixed` | `band_shift_m` | `band_wide` |
| --- | --- | --- | --- | --- | --- |
| local (`same_track`) | 5 | 1 138 | 72 | 0.16 | 0 |
| 1603-2 alone | 1 | 1 690 | 48 | 0.16 | 0 |
| 1603-2 + 1134 | 2 | 1 684 | 116 | 0.16 | 0 |
| 1603-2 + 1901 | 2 | 1 395 | 43 | 0.16 | 0 |
| 1603-2 + 1437 | 2 | 1 284 | 40 | 0.16 | 0 |
| 1603-2 + 1134 + 1901 | 3 | 1 438 | 86 | 0.16 | 0 |

`band_fixed` moves by a factor of three with the corpus, on one drive. The maximum did not move here
only because the 10 897.9 m point of lap 10 is drawn in every one of these pools; a pool whose
sector 55 is won by another lap would report that lap's worst point instead.

## 4. Why `.scratch/j4/rigpool` answers 0.16 / 0 and not 0.29 / 1

`make_rig_pool.py` clones the four Nordschleife recordings 37 times with shifted dates, and extends
the 16:03-2 copy to 17 laps by copying `lap_013.csv` four times. Measured over that pool
(`band_pool.py … .scratch/j4/rigpool/sessions`): **86 laps considered, 37 drives, 1 138 points,
72 moves, `band_shift_m` 0.16, `band_wide` 0** — the same line, the same 72 points and the same worst
point as the development copy, only the folder names differ (the copies are renamed `2026-11-02_1200_…` and
so on).

Two reasons, both on the record:

* **The 37 folders are four recordings.** Every sector is won by the same lap number of the same
  recording as before, so the drawn line is identical. A fixture can reproduce the rig's *shape*
  and not its *corpus*: the rig's 37 drives are 37 afternoons of driving.
* **The four duplicated laps are not band evidence.** The band is measured from the qualifying laps
  of the folder that draws the stretch, and 16:03-2's evidence is laps `(3, 4, 9, 10, 11)` here —
  the duplicate of lap 13 is not one of them (`band_census.py` prints the evidence). So the "17
  laps" of the fixture narrow the band by nothing.

The rig's own copy of that drive carries **17 laps against 13 here**, and its pool has 37 different
drives — that is a different corpus, and §5 sizes what it can do.

## 5. What the rig's 0.29 must be (a census, not a guess)

For every qualifying lap of each Nordschleife drive that has positions, every point of its own
decimated line was put through the same `_drawn_point` rule against that drive's band
(`band_census.py`). This is the **superset** of every point any pool could draw, because a pool can
only choose one of these laps:

| drive | qualifying laps | band evidence | points the clamp moves | over 0.2 m | worst |
| --- | --- | --- | --- | --- | --- |
| `2026-11-29_1603…-2` | 5 | laps 3, 4, 9, 10, 11 (reference 10) | 224 | **0** | 0.16 m (lap 11 at 11 162.2 m, lap 10 at 3 866.0 m, lap 10 at 10 897.9 m, lap 9 at 1 927.7 m) |
| `2026-11-29_1134…` | 2 | laps 2, 3 (reference 3) | 411 | **0** | 0.16 m (lap 3 at 22 321.7 / 1 590.5 / 23 035.2 m …) |
| `2026-11-29_1901…` | 6 | — no band (no positions) | — | — | cannot draw a line at all |
| `2026-11-29_1437…` | 2 | — no band (no positions) | — | — | cannot draw a line at all |

So **no corpus of the development copy's bytes can report 0.29 / 1**: the whole envelope here is 0.16 m and
zero wide points. The rig's point is 0.19 m outside its corridor after rounding; that is a lap whose
line is wider than the band **of its own drive**, which on this code can happen in exactly one way:
the lap is not in that band's evidence, because `analysis.track_limits.band` measures the corridor
from the **twelve fastest qualifying laps** of the folder (`MAX_LAPS`), not from all of them. A
slower lap that is quick through one 200 m sector can win that sector and still sit outside the
corridor the twelve faster laps prove. The development copy has no folder with more than **5** qualifying
laps, so that case cannot arise here; the rig's drives have up to 17, and its 16:03-2 has 17 against
this copy's 13.

This is a *measurement* of the difference, not a wish: the number is a maximum over drawn points; the
drawn points are the pool's winners; the pool's winners are different on the rig; and the one route
from "different winner" to a move over a decimetre is a lap outside its own band's evidence.

**The other two routes a corpus has, measured.** `analysis.track_limits.band` expresses the corridor
in the frame of the **quickest qualifying lap of the folder** (its grid and heading are that lap's),
so a quicker lap among the rig's 17 changes the frame every offset is measured in. Here is the same
drawn line (lap 10 of 16:03-2, its own 1 138 decimated points) against bands of the same drive
expressed in each of the five evidence laps' frames (`band(folder, reference=…)`):

| band reference lap | points the clamp moves | worst | over 0.2 m |
| --- | --- | --- | --- |
| 10 (the quickest here) | 111 | 0.16 m | 0 |
| 3 | 27 | 0.14 m | 0 |
| 4 | 28 | **0.19 m** | 0 |
| 9 | 32 | 0.14 m | 0 |
| 11 | 24 | 0.16 m | 0 |

So the reference alone moves the worst point and changes the count by a factor of four. The third
route the specification names — *a different native copy for one sector* — cannot move a band point in the
development copy: a sector won by the SimHub copy 19:01 or by the `automobi` 14:37 folder is a **hole**
(neither has positions, §5), and `_native()` reads the native copy of the *same* drive, whose band is
then the one used. It can move *which* sector is drawn, and therefore which points exist — the same
mechanism as route one.

## 6. The rule the test pins (`tests/test_g48_band_counters.py`)

On whatever pool the machine has — the development copy's five folders, or the rig's 37 — the test rebuilds
the line on both Nordschleife drives and re-derives every move from the payload and the recording it
names:

* **every payload point is exactly `_drawn_point` of its own lap's row** at the payload's distance
  (one clamp rule wrote it, not two);
* **`band_fixed` is the number of those points the clamp moved, `band_shift_m` is exactly their
  maximum (to the centimetre), and `band_wide` is exactly the number over 0.2 m** — so the three
  numbers the page prints can be recomputed from the drawn line, point by point;
* **no move exceeds `BAND_GUARD_M`** (0.5 m): a bigger disagreement is refused by `_into_band` and
  drawn where the lap put it, so a future "43.76 m" cannot come back as a clamp.

On the development copy the test passes with 0.16 / 0 / 72. **On the rig it must pass with 0.29 / 1**: one
move of 0.29 m, every other move at or below 0.2, `band_fixed` equal to the number of points that
differ from their own rows, and no move over 0.5. If the rig's page ever shows a `band_shift_m` the
test cannot re-derive, the page and the line disagree and the test says so with the point.

## 7. Reproducing

From a clone (`.scratch` symlinked in; `theory.set_store_directory` points at a separate
cache, never the original's):

```bash
D=2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2
python3 docs/reference/tools/band_pool.py $D local
python3 docs/reference/tools/band_pool.py $D .scratch/j4/rigpool/sessions
python3 docs/reference/tools/band_corpora.py $D local +$D +$D,<1134> …
python3 docs/reference/tools/band_census.py
```

Expected: 0.16 / 0 / 72 for the first two; the table in §3 for the corpora; the census table in §5.
