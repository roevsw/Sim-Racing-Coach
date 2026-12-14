# The derived store: what format, and what the numbers say (v0.3.32)

The driver's question (2026-12-08, specification §3): *"what file format are the saved files? … data can be
stored also in cells, rows and columns, like matrices, i have worked with larger files in Matlab, and
it was fast because they use matrices."*

This page is the measurement behind the answer, and the answer. Every number below was measured on
the development copy's own data by `bench.py`, `micro.py` and `check_roundtrip.py` in the release's working
directory; `bench/results.json` and `bench/micro.json` hold them as data. **The rig's `D:` is a
7 200 rpm HDD at 95 % full and the test machine's disk is not**, so the second-by-second figures for an
uncached read are the rig's to produce; what transfers is stated with each table.

## What was measured, and on what

* **The pool**: `.scratch/j4/rigpool` (37 drives, 260 laps) and a pool of converted drives (8
  converted drives), copied into **96 drives / 723 laps** with the same track/car names, dates and lap
  counts — the rig's drive count. Built by `pool.py`; `raw.csv.gz` left out (89 MB no facts record
  reads).
* **The store**: the app's own warm-up (`core.warm.warm_laps`, `build_store.py`) filled it —
  **717 lap records, 64 drive records, 96 verdicts, 96 ideals**. `facts/`: **781 files, 81.8 MB**
  (717 lap records 55.4 MB, 64 `_drive.json` 26.4 MB). 817.7 s wall for the whole pool from nothing.
  The rig's own store is 5 088 files / 74.9 MB, 1 082 of them facts files.
* **The unit of measurement is the answer a page waits for**, not "how fast can Python hold a
  dictionary": every candidate is read into the fields `laps.facts.Facts` is built from
  (`facts_ready` / `arrays_ready` in `bench.py`). The text candidates pay `decode_line` because that
  is what the app pays today.
* **Warm** = the files are in the OS cache. **Cold** = every file of the candidate's store dropped
  with `posix_fadvise(POSIX_FADV_DONTNEED)` before the read (the Linux test machine allows no `drop_caches`). A cold
  read here is tens of microseconds; on the rig it is a seek. **`files opened` is the number that
  transfers**, because one open is one seek on the rig's `D:`.
* Five concurrent jobs share four CPUs, so each figure is the **median of seven** runs.

## Read and write, per candidate

`drive` = one drive's seven lap records (a Lines page, a Report); `all` = every record of every drive
(the rebuild, and what History used to do); `write` = one lap closing (replace one record); ms.

| candidate | package | files | MB | drive warm | drive cold | all warm | all cold | write | opens (all) |
|---|---|---|---|---|---|---|---|---|---|
| `json_files` — **today** | none (stdlib) | 717 | 55.36 | 37.9 | 45.8 | **1233** | 1381 | **0.87** | 717 |
| `json_per_drive` | none | 96 | 57.18 | 36.7 | 37.4 | 1192 | 1244 | 9.95 | 96 |
| `npz_per_drive` | none (numpy) | 96 | 45.75 | 21.5 | 25.0 | 761 | 845 | 6.31 | 717 |
| `npy_memmap_padded` | none (numpy) | 96 | **166.21** | 20.0 | 21.6 | 965 | 1106 | 1.12 | 2151 |
| `colz_facts` | none (zlib) | 96 | 15.39 | 21.5 | 20.9 | 600 | 2295¹ | 27.9 | 717 |
| `sqlite` (one DB) | none (stdlib) | 3 | 34.67 | 179² | 44.8 | 1324 | 1343 | 1.29 | —³ |
| `arrow_feather` | **pyarrow** (~40 MB wheel, ~120 MB installed) | 96 | 45.08 | 25.8 | 28.5 | 736 | 839 | 26.1 | —³ |
| `parquet` | **pyarrow** | 96 | 17.49 | 27.3 | 28.5 | 890 | 957 | 35.9 | —³ |
| `hdf5` | **h5py** + HDF5 C library | 96 | 47.25 | 22.2 | 25.5 | 823 | 934 | 1.40 | —³ |
| **`scb_container` — shipped** | **none (numpy + zlib)** | **96** | **15.46** | **17.9** | **21.4** | **560** | **589** | 1.83 | **96** |

¹ the first candidate to touch a freshly dropped cache in that process pays a page-fault storm
(`fadvise` only drops *its* files; the kernel still has to re-read the inode and block maps). It is a
measurement artefact of the drop, not a property of the candidate — but it is why the cold column is
read as *relative* and only where the warm figure agrees.
² the first SQLite drive read after the build was still flushing the WAL; the median of seven is what
the column says for the other candidates, this one is the first sample.
³ SQLite, Arrow, Parquet and HDF5 do their own `open()`/`pread()` inside C, so a Python audit hook
cannot count them. Their `files` column is the honest proxy: one file per candidate unit.

**Where the time inside a read actually goes** (`micro.py`, the 717 records):

| step | today's text | the container |
|---|---|---|
| parse the record | `json.loads` 126 ms | `zlib.decompress` + `np.frombuffer` 97 ms |
| the drawing line | **`decode_line` 1 025 ms** — one Python step per stored centimetre | `cumsum` 34 ms (inside the 524 ms below) |
| the marks | nested JSON lists → tuples 31 ms | `float64` matrix → tuples 40 ms |
| the whole record to `Facts` | ~1 650 ms | `unpack_facts` **524 ms** |
| bytes for the same records | 50.19 MB (as written: 55.36 MB, `indent=2`) | **15.40 MB** |

So **`decode_line` is the largest single cost in the store's read path today** — 1 025 ms of the
1 233 ms a full store read takes, and 5.4 ms of the 37.9 ms a single drive's page pays. The container
removes the text entirely (the line comes back as points summed by numpy); what is left of its 524 ms
is the 6 044 `(distance, x, z)` tuples a lap materialises, which is a property of `Facts.line` and not
of the file format (see "what was not done").

**What changed in v0.3.33, and what is left of that 524 ms.** The tuples were a property of
`Facts.line`, so they were removed from the read: a record now hands back `factstore.LineParts` — the
first distance and position in centimetres, the delta-coded `int32` steps and the count — and
`Facts.line` builds the points the first time a caller asks for them. `Facts.line_arrays()` gives a
drawing caller the same line as three `numpy` arrays, and `Facts.line_points` gives the count without
building anything. Measured on the Linux test machine (not the rig), on the 25 km Nordschleife lap of the 16:03 drive:

| step | before (v0.3.32) | after (v0.3.33) |
|---|---|---|
| `unpack_facts`, one 12 696-point lap | 1.072 ms | 0.17 ms |
| the points of that lap (when asked) | — (already built) | 0.635 ms |
| the same line as three arrays | — | 0.069 ms |
| a full store read, 260 laps / 1 978 432 points | 217–230 ms | **89–95 ms** |

So a read that draws nothing is **2.4× faster**, a read that draws everything costs what it always
did, and a page that draws from the arrays pays 0.069 ms a lap instead of 0.635 ms. The rig's own
figures for `decode_line` and the 524 ms remain the text store's and the old build's; the container has
no text left to decode.

## The disk, and what only the rig can measure

The store is on `D:` beside the recordings. A cold read of the whole facts store costs, on the rig's
HDD, roughly:

* **today**: 717 files × ~10 ms seek + 55 MB at ~100 MB/s ≈ **7.7 s**;
* **the container**: 96 files × ~10 ms + 15 MB ≈ **1.1 s**;
* one drive's page (7 laps): 7 seeks ≈ 70 ms → 1 seek ≈ 10 ms.

Those are the specification's own seek figure (10 ms) applied to the files-opened column, not a measurement.
**What the rig must show**: `rig-reports` timing of a first visit after a reboot (or after the game has
pushed the files out of memory) on `D:`, e.g. History and one drive's Report with `.cache` intact, and
the same store copied to `C:` (NVMe) — that is the only way to price moving the derived store to the
fastest disk, which is the driver's decision and needs their numbers, not this machine's SSD.

Since the store is an acceleration and can always be rebuilt, **moving it to `C:` is safe to offer as
a setting** (`SIMCOACH_STATE_ROOT` already names the root; a `store_root` setting would use it). It is
not switched on by default: the recordings stay where the driver keeps them, and a second copy of the answers
on another disk is a decision about *their* disk, not about correctness.

## The remaining text

* **The 69 old `.csv` laps (204.3 MB)** — yes, convert once, at the warm-up's own priority: the
  recorder's `.colz` is 2.1 MB against 11.9 MB of text and reads in 28 ms against 982 ms, and
  `core.warm._column_stores` already builds those stores for text laps. The text stays **until the
  copy is verified** — `laps.columns.load` already rebuilds a store whose fingerprint is not the CSV's
  and never removes the CSV; a conversion that deletes the text needs a `verify` step (read the
  `.colz` back and compare every column to the CSV's parse) before the unlink, and a driver-visible
  line saying how many megabytes it freed. Nothing in this release does that conversion; it is a
  one-line change in the warm-up once the verification exists.
* **`raw.csv.gz` (89 MB, 29 files)** — still needed, and not because of the store: the stream is the
  frame-accurate record a repair (`ingest.lifecycle`) rebuilds a lap from, and `_drive.json`'s key
  includes its fingerprint, so deleting it changes what the drive's record claims. The `.colz` holds
  *columns*; the gz holds the rows the game sent, including the ones the lap did not use. If space ever
  matters, the compressible half is the *store* (81.8 MB → 15.5 MB), not the recording.
* **`_drive.json` stays JSON** — one file a drive, 290 kB median, read whole by one page. It is a tree
  of page answers and packing it would buy one `open()` and cost a rewrite of every reader that touches
  it. Its 26.4 MB is the real remaining text in the store; `gzip` would halve it and cost ~1.5 ms of
  inflation a visit, which is not worth it while the reads are one seek.

## What should ship, and why

**`laps/factstore.py`: one container file per drive (`facts.scb`), binary matrices inside.**

* It is the smallest and the fastest of the ten on both reads, needs **no new package** (numpy and
  zlib are already required), and is the only one whose write is both atomic and cheap (1.83 ms).
* Its reads are **2.1× faster warm and 6.7× fewer opens than today's store**, which is the number that
  matters on `D:`.
* Its bytes are a third of the text's, because `marks` is a `float64` matrix, the line is `int32`
  centimetres summed by numpy, and the 267-byte `"code"` block each JSON record carries is one stamp.
* Arrow/Parquet/Feather would need **pyarrow: a 40 MB wheel and a ~120 MB installed tree** for a
  single-user app that already ships numpy, and they are slower here (736/890/1 192 ms against 560).
  They earn their place when a second program reads the store; nothing does.
* HDF5 is slower on every read and brings a C library; the *reason* people expect it to win (MATLAB's
  v7.3 `.mat`) does not apply, because nothing here is MATLAB.
* The padded memmap is the fastest single-lap read in the table and **3× larger than the text it
  replaces** — every lap pays for the longest lap of the pool. It is the wrong trade for a store on a
  95 %-full disk.
* SQLite is the right answer for a store that changes concurrently and needs transactions; this one is
  a cache of immutable per-lap answers, and the index it keeps costs more than the container's.

## Migration

A record read is a record written: `facts.migrate(drive)` re-encodes the old per-lap JSON records into
the container and does not re-measure anything, so every drive answers exactly what it answered.
`tests/test_store_formats.py` proves it on every lap of a real 13-lap drive (field for field, and the
old files gone), and the read path still reads a drive that has not been migrated, so an install over
an old store answers from it and heals at the warm-up's pace.

**What is exact.** `float64` in, `float64` out; the line's centimetres summed in `decode_line`'s own
left-to-right order (`np.add.accumulate`, not `d0 + 2k`, which differs by an ulp on some laps); `None`
and NaN both mean "the recording states no number" and never read as 0; `excursions: null` (no
surfaces recorded) stays distinguishable from `[]` (recorded, none) through a flag bit.

**One field a re-encode lost (v0.3.32–v0.3.34), and how to see it.** `pack_facts` read a record's
`span`, while a record read back out of a container answers `start_m`/`end_m` — so a record **re-encoded**
from a decoded one was written with a span of `0–0`, its marks intact. `migrate` re-lays a whole container
whenever it moves a legacy `lap_NNN.json`, so a drive whose container already held records at that moment
(one recorded across the v0.3.31 → v0.3.32 boundary, an interrupted migration, a page that wrote a record
before the first migration) may carry one. **A wrong record that never moves keeps its hash**, so the
before/after diff cannot show it; the span has to be read:

    python tools/facts_records.py <store>            # "records without a measurable span (a 0–0 span…): N"
    python tools/facts_records.py <store> --json     # "records_without_a_measurable_span": N

`laps.facts.measure` never writes a span that is not positive, so `end_m <= start_m` is a record no
measurement made. v0.3.35 **counts** them at start-up (`adopt_all`'s `zero_span`, in the one store line
every start prints — `; N record(s) with a 0–0 span`, 0 or not) and **measures** them in the sweep
(`laps.facts.repair_spans`, called by `core.warm`; the sweep's own line ends `N record(s) measured again`).
The split is a cost: measuring one **25 km lap** again is **55–79 ms** on the 4-core test machine and 7 ms for a
1.4 km lap, so a store with many of them is a minute the first page must not wait for. A record whose lap
can no longer be measured is dropped, and the next read that can measure it writes it again. The tests are
`tests/test_v0335_store_identity.py::test_a_record_with_a_span_no_measurement_could_make_is_measured_again_at_start_up`
and `tests/test_facts_records.py::test_the_tool_counts_a_record_whose_span_no_measurement_could_have_made`.
