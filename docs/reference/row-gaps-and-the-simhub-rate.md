# Row gaps and the SimHub rate — two diagnostics (v0.3.28; §4b added in v0.3.30)

Answers the two questions the rig's v0.3.27 check left open
(the v0.3.27 rig check of 2026-12-06, §5 and "G56"): **the SimHub window recorded at
12.6 Hz against a declared 60 Hz**, and **`max_row_gap_s` 4.323 s, which is not a gap while moving**.

**Scope.** What our own recording can say about a source's rate and about a hole in the rows; what it
cannot; and the smallest change that would let it say the rest. No code was changed for this note: the
specification allows a change only where a measurement names the cause, and §3 names the field without adding
it. The harness is `tests/test_g56_diagnostics.py` (its tests and the numbers below run on it).

**Method, and what is not measured here.** The rig's 2026-12-06 drive is **not in the development copy** —
`.scratch/` carries drives up to 2026-11-29 and `.scratch/incoming/` holds synthetic ones — so no
number below is a reading of *that* drive. Every number is either (a) a reading of a drive named in
its row, (b) arithmetic on the rig's own published numbers, or (c) read out of the code and labelled
as such. No Windows machine and no SimHub were available: `hello.hz`, the plugin's signature filter and
the receiver's counters were read, not run.

---

## 0. Bottom line

- **The 12.6 Hz is the rate at which the values changed, not the rate at which SimHub called the
  plugin.** The plugin returns *before sending* when nothing changed (`SimCoachBridge.cs`,
  `if (signature == _lastSignature) return;`), so "SimHub published at 12.6 Hz" and "SimHub ran at
  60 Hz and 4 of every 5 ticks repeated" produce the same rows. The **declared 60 Hz is a literal**
  in the same file (`json.Append(",\"hz\":60")`), so "60 declared against 12.6 measured" is a promise
  against a count, not two measurements that disagree (§1).
- **The rows can still say which side was slow**, and already could before this release: the *shape* of
  the interval distribution separates a slow loop from a fast tick with stale values. The decisive
  number is the tenth-percentile interval (§2). On the four SimHub windows here p10 is **12.9–13.2 ms**
  while the median is 18–22 ms: the loop is fast, and it is the *values* that lag.
- **What the rows cannot show is a datagram lost between the plugin and this receiver.** That needs one
  field — the plugin's `DataUpdate` call index, sent with every frame — which is named in §3 and not
  added.
- **The 4.323 s was not time on track.** `max_row_gap_s` times the gaps between *written* rows on the
  producer's arrival clock, and a frame the game marks paused never reaches it, so a pause and a missed
  ask are the same number. The row after the hole carries the difference: `paused_frames` and
  `seq_delta`. The 16:03 drive in the development copy gives the fingerprint exactly (§4).
- **The recorder can explain *whether* the source published rows inside a moving hole** (`seq_delta`),
  and cannot explain **which thread failed to ask** (§5). `producer_blocked_s` 0 does not rule the
  writer out: the queue is 20 blocks deep (~20 s at 40 Hz), so a 1.0–1.5 s writer stall fits inside it
  without the producer ever waiting.
- **A hole that fits none of the four shapes is named, and the sentence now says what it means**
  (§4b, v0.3.30): `paused_frames` 0 with a `seq_delta` between `1 + paused` and `dt × hz` is
  `unexplained` — *part app and part game*, both stopped for the same fraction of a second. The rig's
  0.357 s is that shape, and so is one hole in the development copy's own Imola native window (0.449 s, 9
  updates at 20 Hz against the drive's 50 Hz, the car stationary). The column that would place it is a
  per-row ask time, which the recorder does not write; §4b names it.

---

## 1. The SimHub rate: six hops, and what each one can see

One datagram per value change, and every hop has its own rate. The rate the window records is the
product of all six:

| # | hop | its rate | do we record it? |
| --- | --- | --- | --- |
| 1 | AMS2 writes its shared memory | the game's own — 60 Hz by its writes' lattice on the 11:34 drive (§2) | no — only the native adapter reads the game directly |
| 2 | SimHub's AMS2 reader picks the change up | SimHub's read loop | no |
| 3 | SimHub calls `DataUpdate` | **the quantity the question is about** | **no** |
| 4 | the plugin builds a signature and drops an unchanged frame | the value-change rate | no |
| 5 | UDP loopback → our socket | the delivered rate | counted in memory, **never written to disk** |
| 6 | the receiver's own repeat filter → rows | what `sample_hz_measured` reports | yes: the rows, and their `t_s` |

What each recorded number actually is, read out of the code:

- `hello.hz` = **60, hard-coded** (`simhub/SimCoachBridge.cs`, `SendHello`). It is not measured and it
  never changes. The page's "declared 60 Hz" and `session.json.sample_hz` at open both come from it
  (`ingest/simhub.py::_accept_hello`, "the declared rate fills the field only until frames can be
  timed").
- `sample_hz_measured` = `_publish_frame`: the mean of the **last 240 accepted intervals below 0.5 s**,
  `len/sum`. So it is the rate of *rows*, i.e. of value changes, over the last four seconds of driving.
- `recorder_stats.max_row_gap_s`, `row_gaps_over_100ms`, `row_gap_total_s` = `Recorder.add`'s
  `time.perf_counter()` arrival clock (§4). On a SimHub drive these measure the *bridge's* intervals as
  our thread happened to receive them, not the drive's holes.
- `recorder_stats.updates_missed` = **structurally 0 on every SimHub drive**: it is
  `seq_delta - 1 - paused_frames`, and `SimHubAdapter.drain_evidence` writes `seq: None` on purpose
  ("the bridge has no writer counter, so a `writes missed` count would be a fiction"). The one counter
  that would answer "did we lose rows" is blind on that source, by design and in the open.
- `SimHubAdapter.counters()` counts `repeat`, `duplicate`, `empty`, `bad-datagram`, `no-identity`,
  `oversize`, `unknown-channel`, … and `counters()`'s own docstring says "Not part of §4; used by tests
  and `--listen`". Nothing writes them to `session.json` or `channels.json`.

**So the honest answer to "can the bridge or the window tell which side dropped the rate" is:
not from any number we store — but the rows' timing can, for one half of the question, and one field
would close the other half.**

---

## 2. The three hypotheses, and the two statistics that separate them

| hypothesis | what ran slow | what it predicts for the rows |
| --- | --- | --- |
| **H1** | SimHub's `DataUpdate` loop | intervals centred on 1/12.6 = **79 ms** with the loop's own jitter; **no interval much shorter than that** |
| **H2** | the values (SimHub's read of the game, or the game) | a fast tick with one change in four: intervals are whole ticks, so **the fastest intervals are one tick** and the tail is **memoryless** |
| **H3** | the wire (datagrams sent, not received) | as H1/H2 on the wire side, but the *sent* count and the *received* count differ — invisible to both of us today |

Two statistics, both computable from the rows we already write, and both printed by the harness:

1. **p10, the tenth-percentile interval.** A loop that runs at 12.6 Hz cannot emit a 13 ms interval.
   A 55–60 Hz tick whose values change one time in four does, regularly: measured on the four SimHub
   windows in the development copy, **p10 = 12.9, 13.0, 13.1, 13.2 ms** against medians of 18.0–21.8 ms.
   So if the rig's 12.6 Hz drive shows p10 ≈ 13–18 ms, the loop was still fast and the **values** were
   stale (H2); if p10 ≳ 50 ms, the loop itself had slowed to 12.6 Hz (H1).
2. **the share of intervals over 100 ms** — which is the same quantity as the rig's
   `row_gaps_over_100ms` = 2,538 of 8,650 rows = **29.3 %** — against `exp(-hz × 0.1)`, what a
   *memoryless* change process at that rate gives: **28.4 % at 12.6 Hz**, and this number is
   independent of the tick rate (for a tick τ, `(1-12.6τ)^(100/τ) → e^-1.26`). A periodic 12.6 Hz loop
   with ordinary jitter gives almost none. The rig's 29.3 % is the memoryless number, so **the tail
   says the same thing p10 does: a fast tick with stale values**, not a slow loop.

Calibration, measured on every drive the development copy carries (`python tests/test_g56_diagnostics.py`):

| drive | source | rows | median | p10 | > 100 ms | `exp(-hz/10)` |
| --- | --- | --- | --- | --- | --- | --- |
| 2026-11-29 11:34 | native | 60,807 | 18.97 ms (52.7 Hz) | 16.0 ms | 0.3 % | 0.5 % |
| 2026-11-29 16:03 (crash) | native | 288,900 | 20.50 ms (48.8 Hz) | 16.5 ms | 0.1 % | 0.8 % |
| 2026-11-29 21:40 Monza | native | 112,487 | 25.6 ms (39.1 Hz) | 17.1 ms | 0.1 % | 2.0 % |
| 2026-11-30 00:14 Imola | native | 42,477 | 20.0 ms (50.0 Hz) | 16.1 ms | 0.1 % | 0.7 % |
| 2026-11-29 14:37 | simhub (v0.1.28 plugin) | 55,455 | 18.0 ms (55.6 Hz) | 13.0 ms | 0.0 % | 0.4 % |
| 2026-11-29 16:04 (no stream) | simhub | 39,083 | 21.0 ms (47.6 Hz) | 13.1 ms | 0.0 % | 0.9 % |
| 2026-11-29 19:01 | simhub | 122,752 | 21.8 ms (45.9 Hz) | 13.2 ms | 0.2 % | 1.0 % |
| 2026-11-30 00:14 Imola | simhub | 51,110 | 18.2 ms (54.9 Hz) | 12.9 ms | 0.1 % | 0.4 % |

What this table settles and what it does not:

- **Settled:** the bridge's loop is *not* locked to AMS2's 60 Hz. The native drives sit on the game's
  own tick (on the 11:34 drive **49.8 %** of intervals are within ±1 ms of a multiple of 16.667 ms,
  against 12 % for chance); the SimHub windows are at 17.5–25.6 %, i.e. chance, with p10 *below* one
  tick. Any test that assumes a 60 Hz lattice on the bridge side is dead — that is a measurement, not
  an assumption, and it is why the interval lattice is not offered as the diagnostic here.
- **Not settled:** whether a datagram the plugin sent ever failed to arrive (**H3**). Nothing counts
  what was sent; the receiver's own skip counters are thrown away.

**Verdict on the rig's 12.6 Hz, from the rig's own numbers:** with 29.3 % of intervals over 100 ms
against 28.4 % for a memoryless process, and a p10 the harness will now print, the drive reads as
*SimHub kept ticking and the values changed 12.6 times a second* — the drop is at SimHub's read of
AMS2 (or in AMS2 itself), not in SimHub's `DataUpdate` loop and not (so far as the rows can see) in the
plugin. To confirm on the rig: run the harness on that folder and read p10 — ≈ 13–18 ms confirms it,
≳ 50 ms refutes it.

---

## 3. The smallest observable that separates the two: one integer

**Name:** `n` — the plugin's `DataUpdate` **call index**, a monotonically increasing integer, one per
call, incremented **before** the signature filter, written as a **top-level member of every frame**:

```json
{"v":1,"t":123456.789,"n":4711,"s":{"speed_kmh":213.1}}
```

The answer, in order:

1. **`n` is the only thing that measures SimHub's own loop.** `Σ(n_i − n_{i−1})` over a drive is the
   number of `DataUpdate` calls = the rate SimHub actually ran at. Today that number exists nowhere on
   either side of the wire: the plugin suppresses the repeats before sending, and the receiver only
   ever sees what survived.
2. **It also measures the wire.** With the receiver's arrival count `R` (free — it already counts
   skips, it does not count arrivals), the difference `(n_last − n_first + 1) − R` is exactly the
   number of datagrams that never reached us. That is **H3**, which no column we record can see today.
3. **It fits an existing field.** The native adapter already carries this as `seq` (§16 N2) and
   `updates_missed = seq_delta - 1 - paused_frames` is built on it; the bridge sets `seq: None` because
   it has no counter. With `n`, the bridge gets the same arithmetic — **with one correction**: the
   plugin's own suppressed frames are not "missed", they carry no information, so the folded evidence
   needs to subtract them (either a `repeat_frames` count beside `paused_frames`, or `n` sent as
   "calls since the previous frame", which needs no extra column at all: `seq_delta = n_delta` and the
   misses are `n_delta − 1 − paused_frames − repeated` with `repeated` counted by the receiver).
4. **It is cheap.** The wire frame measured 1,450 bytes at 64 of 70 channels (§11's figure, from the
   `ingest/simhub.py` header); `"n":4711` is 9 bytes, **0.6 % of a frame**.
5. **It is not added.** `tests/test_g56_diagnostics.py::test_the_wire_carries_no_simhub_counter_today`
   asserts that `encode_frame` has no such member and that the C# has no call index, so the day the
   field lands, the test and this note both fail and get rewritten together.

**A cheaper half-measure, named and rejected:** persist `SimHubAdapter.counters()` (arrivals and
repeats) in `channels.json` at close. It costs no plugin change and it does answer "did *our receiver*
drop them", but on the current plugin it cannot answer the question at all — the repeats are dropped
inside the plugin, so the receiver's `repeat` count is 0 by construction and "12.6 datagrams/s arrived"
is exactly what H1, H2 and H3 all produce. It is half of the pair in item 2 and worth having with `n`,
not instead of it.

**A second field, only if the game's own rate must be known:** AMS2's `mSequenceNumber`, which the
native adapter already reads and which SimHub exposes only in its per-game raw tier
(`GameRawData.mSequenceNumber`, the tier `simhub-as-source.md` §4 warns about). It would separate
"SimHub read the game at 12.6 Hz" from "the game published at 12.6 Hz". Not needed for the question as
asked; named so nobody re-derives it.

---

## 4. What the 4.323 s was

`max_row_gap_s` is computed in `ingest/recorder.py::Recorder.add` from `time.perf_counter()` — the
**producer's arrival clock** — and it only sees rows that were *written*. A frame the game marks paused
is dropped one level up (`ingest/service.py::_consume`: "no row is written while paused"), so it never
reaches `add`. A pause is therefore a hole in `max_row_gap_s` exactly as a missed ask is, and neither
the number nor `row_gaps_over_100ms` (49 of them, 16.5 s in all on the rig's drive) can say which.

The row *after* a hole carries the difference, in the §16 N2 evidence columns:

| what the hole was | `paused_frames` | `seq_delta` | measured example (development copy) |
| --- | --- | --- | --- |
| **a pause / a menu / a replay** (the game was not playing, our loop was reading) | ≈ `dt × hz` | ≈ `paused + 1` | 16:03 drive, **3,889.514 s**: 183,630 paused frames, 183,631 writer updates, **47.2 Hz over the hole against the drive's 48.8 Hz**; nine more of 2.8–934 s with the same fingerprint (10 pauses, 5,377.7 s in all) |
| **a hole the app made** (the source published, no row carried it) | ≈ 0 | ≈ `dt × hz` | 16:03 drive, **1.527 s**: 0 paused frames, 72 updates (47.2 Hz), 71 of them became no row, the car moved 117 m. The Imola native drive: 1.049 s, 48 updates, 47 lost |
| **the game or the bridge went quiet** | 0 | 1, or empty (no counter) | 16:03 drive: 12 holes, 2.96 s in all; every SimHub hole (that source has no counter) |
| **a lap crossing or a restart** (not a hole at all) | — | — | 11:34 drive, 8.932 s, lap 3 → 1, the distance jumps back 574 m — and the *same* hole on the drive's **converted** copy, where both rows carry lap 3 (the restart fell inside one lap record), so the rule is the distance going back ≥ 50 m and not the lap column |

**On the rig's drive:** the largest hole *while moving* is 1.02 s, so during the 4.323 s the car covered
under ~20 m — a stationary car with the game playing writes a row per frame, so the hole is one of the
three first rows of that table. `4.323 s × 42 Hz ≈ 182` is what a pause reads; `paused_frames` 0 with
`seq_delta ≈ 182` is our own not-asking; `seq_delta` ≤ 1 is the game going quiet. On the same drive
`updates_missed` is 282 (~6.7 s at 42 Hz), so **some** of the 16.5 s of holes were ours — the drive
already proves that some published rows became no row.

**Not verified here:** which of the three the 4.323 s was. That is one number on one row of a drive
the development copy does not have; the harness prints it in one line:

```
$ python tests/test_g56_diagnostics.py <that folder>
   the largest gap: 4.323 s — a pause: 182 frames were read and dropped because the game was not playing ...
```

---

## 4b. `unexplained` — the hole the four shapes leave over (v0.3.30)

§4's table has four rows, and the harness answers each of them with the two evidence columns. Item 6
of the driver's message is the answer that is **none** of them: the native drive of 2026-12-06 22:59
(39.4 Hz periodic, `max_row_gap_s` 0.141) reports one hole of **0.357 s** as `unexplained`. It is not
a fifth cause. It is the answer for a hole whose row carries `paused_frames` and `seq_delta` and whose
numbers fit none of the four shapes:

* `paused_frames` is too small to fill the hole — so nothing was dropped as "the game was not playing";
* `seq_delta` is **not** `≈ dt × hz` — so this is not the app losing rows the game made (`not-asked`);
* `seq_delta` is **not** `≤ 1 + paused_frames` — so the source did not publish nothing (`silent`);
* the distance does not go backwards — so it is not a lap line or a restart (`crossing`).

What is left is a hole that is **part the app and part the game**, and the folder cannot say which
came first. With `dt × hz` = 14 for the rig's hole, the app wrote one row where its own loop would
have written fourteen, *and* the game's own update counter advanced only about five times where its
rate says fourteen. Both sides stopped for the same third of a second. The sentence the harness now
prints for a hole of that shape says exactly that, with the numbers:

```
0.449 s, paused_frames 0, seq_delta 9 (20.0 Hz over the hole against the drive's 50.0 Hz),
game_state 2 (playing), the car did not move: **one row where the loop would have written about 22,
and 9 updates where the source's own rate says 22** — 8 of the updates it did publish became no row.
Both sides stopped for the same fraction of a second, which is the shape of a machine-wide stall (a
page being built, a disk flush, a scan) and not of a fault in one of them: a recorder-only stall
would leave `seq_delta` at about 22, which is the `not-asked` shape, and a game-only stall would
leave a row for every update it published. What would place it is a per-row ask clock and the
writer's own wait; `recorder_stats.max_lap_write_ms`/`max_meta_write_ms` and `poll.asks_per_s` are
per-drive maxima, not stamps on this hole, so they cannot place it
```

That paragraph is a **real folder**, not a fixture: the 2026-11-30 00:14 Imola **native** window,
42,477 rows at 50.0 Hz, in its converted shape (a pool of converted drives, `laps/lap_NNN`). It is the
same shape as the rig's 0.357 s, at a slightly different rate, and it is the only hole of its kind in
the eight drives and the 37-folder rig-shaped pool the development copy carries (measured 2026-12-07: 8
converted drives → `not-asked` 37 (11.93 s), `silent` 1 (0.222 s), `unexplained` 1 (0.449 s); the
11:34 drive's copies read `crossing` 1 (8.932 s), `moving` 204 (70.64 s), `pause?` 2 (16.786 s), and
the 16:03 drive's `pause` 10 (5,377.749 s), `not-asked` 374 (141.807 s), `silent` 12 (2.96 s)).

**What would explain a hole of that shape, and the column that separates each:**

| candidate | what it predicts inside the hole | the column that separates it | does the folder have it? |
| --- | --- | --- | --- |
| **a slow writer** (a lap write, the `session.json` replace ladder, a full disk) | the frame thread waits in `_Pending.put` once the queue is full, or never waits at all: a row's `t_s` is the *source's* clock and the writer is downstream of it | `recorder_stats.max_lap_write_ms` / `max_meta_write_ms` (the rig's worst is **232.1 ms**), plus `producer_blocked_s` > 0 | **only as per-drive maxima** — and a writer that does not block the producer cannot open a hole in these rows at all: the queue is `MAX_PENDING_BLOCKS` 20 blocks, ~30 s at 40 Hz |
| **a descheduled loop** (the frame thread not scheduled for 0.36 s: a page build, a GIL hold, a scan) | the game keeps bumping `mSequenceNumber`, so the *next* read's `seq_delta` fills the hole — the `not-asked` shape, **unless** the game also stalled | `poll.asks_per_s` against the source's rate (in `session.json.warnings`' `poll:` line), and a per-row ask time, which does not exist | `poll.asks_per_s` is the worst 2-second window of the drive, not a stamp on the hole |
| **a source that published nothing / slowly** (a game-side hitch, a load, a physics stall) | `seq_delta` 1 (nothing) — which is `silent` — or a `seq_delta` below `dt × hz` with the app keeping up, which is this shape | `seq_delta` itself, which is **there**; what is missing is the app's own ask count over the same span | yes, but only as a delta: `seq_delta` says how many updates the source made, never *when* |

So the honest reading of a 0.357 s `unexplained` is: **the two numbers disagree in the same direction
and by about the same amount**, which is what a machine-wide stall of a third of a second looks like,
and not what a fault on one side looks like. The one column that would place it is a per-row **ask
time** — the `time.perf_counter()` the loop stamped on the frame it handed to `Recorder.add`, written
as one more column on the row (8 bytes a row, 0.6 MB on a 71,747-row drive). That would split the hole
into "the loop did not ask for 0.36 s" and "the game did not publish for the part the loop was asking",
and it is **not** in the code: named here, for the next release, in the same way §3 named `n` and did not
add it.



## 4c. `updates_missed` 209: which of the three it was, and the number to watch (v0.3.31)

The rig's quiet drive of 2026-12-07 (native, 67,183 rows, 37.7 Hz, `max_row_gap_s` 19.5 s for the
pause, `row_gaps_over_100ms` 4) reported **`updates_missed` 209**, against 6 on the v0.3.29 drive and
11 on the one before it, with **no hole over 100 ms while the car was moving**. Three quite different
things produce that number, and until this release the folder kept only the total.

**Nothing in the counting changed between v0.3.29 and v0.3.30**, which is checkable in one command:
`git diff 42d8c7d..2b7e625 -- ingest/` touches `ingest/service.py` only, and only for the
ended-session latch; `ingest/ams2/native.py` is unchanged since v0.1.25 and `_take_evidence` /
`_note_dropped` with it. So 209 is a property of that drive, not of the build — and the short layout
is not a mechanism: it changes how many **lap seams** a drive has, and 209 spread over two seams
would be a hundred misses at each crossing, which `row_gaps_over_100ms` 4 and a 1.02 s worst moving
hole do not allow.

**The four shapes, and the exact arithmetic of each.** One row carries each miss (the row that was
written when the counter had moved on), and the row itself says which shape:

| shape | what the row carries | what it means | measured example |
| --- | --- | --- | --- |
| **`after_pause`** | `paused_frames` > 0 **and** `seq_delta` > `1 + paused_frames` | the game's counter advanced **faster than this loop asked while the game was paused**: the envelope folded N paused frames and M writes, and M − N − 1 went unread | **0** on every drive here, including 5,377.7 s of pause on the 16:03 drive — the fold does its job when the loop keeps asking |
| **`seam`** | the row opens a lap (its `lap` value is new; on a **rebuild**: it is the first row of a lap file after the first, which is the row the crossing wrote) | the miss is the crossing's, not the drive's | 0 on every drive here — no crossing in the development copy misses a write |
| **`hole`** | no pause, and the row followed a hole > 100 ms | the loop was not asking for at least a tenth of a second: a page, a disk, a scan | **5,784 of the 16:03 drive's 6,019**, and 43 of the 19:04 record drive's 43 |
| **`frame`** | no pause, no hole: the row arrived **on time** and the counter had still advanced by two | the loop was late by about one write (26.5 ms at 37.7 Hz) *without* missing a whole tenth of a second | **235 of 6,019** on the 16:03 drive; the bucket the rig's 209 must be in |

`recorder_stats` now carries this as `updates_missed_split`, with `updates_missed_largest` (the worst
single row) and `updates_missed_per_1000_rows` (the rate a longer drive does not inflate). The
harness prints the same four numbers for any folder, whoever wrote it:
`python tests/test_g56_diagnostics.py <folder>`.

**Calibration on the development copy, by the new numbers:**

Every drive the development copy carries, by `python tests/test_g56_diagnostics.py` (2026-12-07):

| drive | rows | `updates_missed` | per 1,000 | after_pause / seam / hole / frame | largest |
| --- | --- | --- | --- | --- | --- |
| 2026-11-29 16:03 (native, the crash drive) | 288,900 | 6,019 | 20.83 | 0 / 0 / 5,784 / 235 | 71 |
| 2026-11-29 21:40 Monza (native) | 112,487 | 1,655 | 14.71 | 0 / 0 / 1,606 / 49 | 83 |
| 2026-11-30 00:14 Imola (native) | 42,477 | 558 | 13.14 | 0 / 0 / 484 / 74 | 47 |
| 2026-12-06 19:04 (record, synthetic feed) | 4,891 | 43 | 8.79 | 0 / 0 / 43 / 0 | 15 |
| 2026-12-06 19:06 (record, synthetic feed) | 4,945 | 1 | 0.20 | 0 / 0 / 1 / 0 | 1 |
| 2026-11-29 11:34 (native, before the evidence columns) | 60,807 | — | — | **no counter on these rows**: a zero here would be a claim the rows cannot support | — |
| four SimHub windows | 39,083–122,750 | — | — | the bridge has no writer counter, by design (§1) | — |

Two things that table settles. `after_pause` is **0 on every drive here**, including the 16:03
drive's 5,377.7 s of pause: the fold (`paused_frames`) accounts for a paused game exactly as long as
this loop keeps asking. And a real rig drive's missed updates are mostly **`hole`** — the app not
asking for a tenth of a second or more — with a `frame` residue of 0.4–0.8 per 1,000 rows.

**Reading the rig's 209 from those numbers.** Two of the three causes are already excluded by the
drive's own figures, not by opinion:

* the **pause** contributed nothing if `updates_missed_split.after_pause` is 0 — the 16:03 drive's
  5,377 s of pause gives 0 here, so a paused game whose counter keeps advancing is only visible when
  the loop stops asking *during* the pause;
* the **lap line** is `updates_missed_split.seam`, and with two seams in a 29-minute drive it can
  only be a handful;
* the drive's 4 holes over 100 ms bound the **`hole`** bucket: the harness reported the largest
  moving hole as 0.173 s, which at 37.7 Hz is about six writes, so at most ~10 of the 209;
* so ~200 sit in **`frame`**: about one skipped write every 8.7 s of a 29-minute drive, 26 ms of
  lateness each, 5.5 s in all — **0.3 % of the drive**, with no hole long enough to see. That is
  3.1 per 1,000 rows against the 0.4–0.8 per 1,000 the drives here carry, so it is a busier loop
  rather than a different fault; `updates_missed_largest` says which, and it is the first number to
  read.

That is not a page build (a Lines page is seconds of stall, which puts hundreds of misses in one row:
`largest` would be in the hundreds) and it is not the game. It is the frame loop losing the CPU for
one write about twice a minute — the same shape v0.3.29's docstring already measured at `updates_missed`
63 when `session.json` was written on the frame thread, and the reason those writes are the writer
thread's now.

**The one number to watch next drive: `updates_missed_split.frame` and `updates_missed_largest`.**
If the next drive reads `largest` ≤ 2 with a `frame` bucket of a few hundred, nothing is wrong and the
fix, if the driver wants one, belongs to the window's own code (the same process serves the pages). If `largest` is in the
tens, `hole` grows with it and the pages are the suspect, because a page build is the only thing in
this process that stops the loop for hundreds of milliseconds. If `after_pause` is non-zero the pause
is the cause and the fold is what to look at. A drive with `seam` non-zero has something at the line
that v0.3.30's band-counter work should have removed.

**What a rebuild can and cannot say about it.** The evidence columns are on every row, so a repaired
folder's `updates_missed` is exact *for the rows on disk* — a miss carried by a row that was never
written is inside the block that was lost. It keeps the `seam` rule (a lap file's first row is the row
its crossing wrote) and reads `hole`/`after_pause` on the **source's** clock rather than the producer's
arrival clock, which is a difference of one or two frames on a boundary hole. `rebuilt_split` and
`rebuilt_gaps` say so inside the block. The live numbers are the ones to compare drives by.

## 5. The two moving holes, and what the recorder can and cannot say

1.02 s at 236 m in lap 3 (20 m at 63–79 km/h) and 0.74 s at 3,920 m in lap 1 (43 m at 200–226 km/h).

- **It can say** whether the source published rows inside each hole: `seq_delta` on the row after it,
  exactly as in §4. That is the whole of "which of the two was the game and which was us", and it
  needs no new field. A drive with `updates_missed` 282 has holes of the second kind by construction.
- **It cannot say which thread failed to ask.** `producer_blocked_s` 0 means the writer's queue never
  filled; the queue is `MAX_PENDING_BLOCKS` 20 blocks, each one second of driving or 64 rows, so
  about 20 s at 40 Hz — and a lap write measured **1,500.8 ms** on the Imola native drive
  (`max_lap_write_ms`). A 1.0–1.5 s writer-side stall therefore fits inside the queue and leaves
  `producer_blocked_s` at 0 while the frame thread waits for the GIL. So the recorder's own counters
  cannot separate "the frame thread was descheduled" from "the writer held the interpreter" — only
  *that* no row was written.
- **The other witness — and the only one we have — is `session.json.warnings`' `poll:` line** (an asks-
  per-second figure against the source's rate, latched only when it fell under `POLL_ASK_MARGIN` 1.5).
  It is a drive-level average of the worst 2-second window, not a per-hole fact. The harness prints
  the holes; the warnings print the loop.


## 6. What is not verified here, and the one small change this measured

- **Nothing about the rig's 2026-12-06 drive was measured here** (it is not in the development copy): §2's
  verdict reads that drive's *published* numbers, §4's attribution is a rule and its arithmetic, and
  §5's split is what the harness will print when it runs there. **Unverified here; the rig must run
  the harness on that folder** and read two numbers on each hole.
- **No Windows run of anything in this note.** The plugin, the socket and SimHub were read.
- **A lap record cannot carry a hole across a lap *seam*.** `laps.columns.RecordWriter._base` shifts
  each lap's `t_s` to start at 0, so on a converted or record-only drive a hole that straddles the
  boundary between two lap files is invisible in the rows (the harness says so, and counts the seams).
  A hole that falls *inside* one lap survives the conversion: measured on the 11:34 drive's converted
  copy, its 16.525 s hole and its 8.932 s restart come back with the same numbers.
  The 16:03 drive is the size of what is lost: its stream yields 144,194 rows against 288,900 in its
  lap files, and its *largest* hole (3,889 s) is only in the lap files, inside a lap. **The change
  this measurement names** — a folder-clock offset in the record header (additive, one number per lap)
  — would keep `max_row_gap_s` attributable across seams after the stream is gone. Not implemented:
  `laps/columns.py` is outside the files this study may change, and the specification asks for no app change without
  naming the measurement first. This is the measurement.
- **A stationary car on the bridge writes no rows, by design.** Measured on the Imola SimHub drive:
  four holes of 0.99–1.38 s while the car sat in the pit box with `paused_frames` 0, because a frozen
  game changes no value and the plugin sends nothing but its 1 s hello — and nothing at all once
  `GameRunning` goes false, which is why a pause *menu* can silence the bridge completely. So
  `row_gaps_over_100ms` on a SimHub
  drive counts standing still as well as losing rows, and a large count is not by itself a fault.

## 7. The SimHub window after AMS2 closes — the one fact a socket cannot see (v0.3.31)

The rig, 2026-12-07: *"The SimHub window keeps recording after AMS2 is closed"* — SimHub reported the
game as paused or in a menu, the **native** window ended by itself, and the driver ended the SimHub
one by hand. The two windows are not being inconsistent; they are reading different facts.

| | native window | SimHub window |
| --- | --- | --- |
| what it reads | AMS2's shared memory (`ingest/ams2/native.py`) | one UDP socket (CONTRACT §11) |
| what "connected" means | the game's section is open, i.e. **the game is running** | **the bridge is alive** — SimHub, not the game |
| when the game exits | `OpenFileMappingW` starts failing; `connected` false; `_reap_idle` closes after five idle polls | nothing. The socket is silent or, worse, still busy |
| what a pause looks like | `game_state` ≠ 2, a frame every write, dropped one by one | `paused`/`in_menu` true, and a **pause menu stops the plugin's datagrams entirely**; since 0.4.5 `in_menu` is also true in the pit menu (`mGameState` 4), where SimHub's own two flags are both false |

The bridge's `DataUpdate` returns before sending anything when `data.GameRunning` is false
(`simhub/SimCoachBridge.cs`, first line of the method — the hello included), so a dead game *should*
look like silence. It is not a usable signal on its own, for the reason the receiver's own comment
gives: `GameRunning` is false in a pause menu too, which is exactly why `PAUSE_DROPOUT_S` waits two
minutes instead of 1.5. And on the rig the window did not end at all, so the bridge was still
sending: SimHub itself had not concluded that the game was gone.

**The predicate chosen: the game's own process.** `ingest/simhub.py::game_process_present` asks the
operating system's process table for the executable the hello's game id implies
(`GAME_PROCESS_TOKENS`: `AMS2` → `ams2`/`automobilista`, which matches `AMS2AVX.exe` — the file
`…\Steam\steamapps\common\Automobilista 2\AMS2AVX.exe` named in the game's own crash reports and in
`Spacefreak18/simshmbridge`'s profile table — and the `AMS2.exe` spelling in circulation), and
`ingest/service.py` ends the session through v0.3.30's own latch after `GAME_GONE_S` = 10 s of
absence, sampled at most every `GAME_PROBE_S` = 2 s. Why that and not the alternatives:

* **the strongest available fact.** A pause is a *state of a process that is still there*; a game that
  has exited leaves no process. Nothing about the values, the signature or the flags separates those
  two — a frozen car republishes the same numbers from a live game and from a dead one.
* **the safest direction when it cannot answer.** A game whose executable this build does not know, a
  refused process table, a platform with no game: `None`, which is "cannot say", and a window that
  cannot say is never ended. A wrong `False` would close a live stint; a missing `False` leaves a
  folder that ends when the driver ends it, or 120 s after the socket goes quiet.
* **no guessing at code.** The rule is `game_in(names, game)`, a pure function measured on this
  machine with the rig's own executable names (`tests/test_g20_recording_stream.py`). The **walk** is
  `core.warm`'s, borrowed rather than re-written: if another release renames it, this answers "cannot
  say" and the rule does not fire.

**The stronger predicate the specification names, and why it cannot be built on this source.** *"A run of
frames with no game state change *and* the game process absent"* — the first half is not measurable
here, twice over. A SimHub **frame is only sent when something changed** (`if (signature ==
_lastSignature) return;` in the C#, and the receiver's own repeat filter drops the rest), so "no state
change" is true of every frame that exists and false of nothing. And the field that would carry a
state is empty on this source on purpose: `SimHubAdapter.drain_evidence` writes `game_state: None` for
every row (`ingest/simhub.py`, "a `writes missed` count would be a fiction"), so a converted SimHub
drive's `game_state` column is NULL from the first row to the last. The `paused`/`in_menu` flags do
reach `status().paused`, and that is what `_consume` gates on — but they say "frozen", and a frozen
game is exactly the ambiguity this rule exists to resolve. What is left is the process, which is the
fact the native window always had and this one never did.

**What it costs.** Up to `GAME_GONE_S + GAME_PROBE_S` = 12 s between the game's exit and the close
(rows after that are not the drive anyway); one process-table read every two seconds while a session
is open (`CreateToolhelp32Snapshot` on Windows — the same copy `core.warm` takes for its own walk,
~0.5 ms), and nothing at all on a machine where the question has no answer; and — the real one —
**the window then holds**: the latch is v0.3.30's, so nothing opens a folder until the car moves
`REOPEN_MOVE_M` = 20 m or the session identity changes. A game restarted onto the same track, layout
and car starts recording when the car rolls, not when the game boots. The page says why
(`state()["ended"]["why"]`: *"AMS2 is no longer running (lap 3, 1234 m): nothing is recorded until the
car moves 20 m from there or the session changes"*), so a held window is never silent about itself.

**What the rig must show** (none of this can be measured here: there is no Windows machine and no
SimHub):

1. With a drive running and the game open, `state()["ended"]` is `null` and the session keeps
   recording — i.e. `AMS2AVX.exe` really is matched by the `ams2` token on the rig's own process
   table. If the window ends under a driving car, the token is wrong or the walk is being refused,
   and `ended.why` plus the 12 s delay will say which.
2. Close AMS2 (leave SimHub running), leave the window alone, and read the page: the folder must close
   **within about 12 s**, `ended.why` must read *"AMS2 is no longer running"*, the folder must have a
   `session.json` with `recorder_stats` and no `session.inprogress`, and **no second folder** may
   appear while the game stays closed (the frozen bridge cannot open one).
3. Bring the game back on the same car and track and drive 20 m: a new folder must open then, and not
   before.
4. A pause (AMS2's own pause menu, the game still running) must **not** end the window, however long it
   lasts: that is the fact the process test was chosen for, and the one the old `PAUSE_DROPOUT_S`
   patience got by waiting two minutes.

## 8. Reproducing

```
python tests/test_g56_diagnostics.py                     # every drive the copy has, with
                                                          # the missed-update split (§4c)
python tests/test_g56_diagnostics.py <session folder>     # one drive: the largest gap and what it was
python -m pytest tests/test_g56_diagnostics.py -v         # 19 tests, ~5 s
```

The harness reads `raw.csv.gz` when it is complete (seven columns, through
`laps.read._lean_stream_rows`) and falls back to the lap files when it is not, and it never writes into
the drive it reads (`laps.columns.load(..., build=False)`). It has been run in both shapes: the text
pool the development copy carries (`.scratch/rig`, `rig_monza`, `rig_imola`, `old`, `new_*`) and the converted
pool the rig's drives are in (eight drives through `ingest.convert`) —
`18 passed, 1 skipped` there against `19 passed` here, the skip being the one test that needs the
unlatched stream and naming the drive and its shape (`real_drives.needs_stream`). It prints, per folder: where the rows came
from and what could not be measured; the largest hole and its one-sentence attribution; the next five
holes; the holes by kind; the largest hole with the car moving; and the rate with p10 and the
memoryless comparison of §2.
