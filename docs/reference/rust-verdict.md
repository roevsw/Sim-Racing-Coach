# Rust, measured: where a compiled part would pay, and what it costs to ship

A4(c) of the specification after v0.3.32 asks for **Rust measured, with a prototype where it pays**, not an
opinion about compiled code. This is that measurement, taken on a Linux test machine (4 cores, Python 3.12.14,
numpy 2.5.3, gcc 16.2.0, rustc 1.93.1) against the app's own functions, with the same bytes in every
column of every table.

**The specification assumed there is no Rust toolchain here. There is one** — `rustc 1.93.1` and
`cargo 1.93.1` are on `PATH` (`/usr/lib/rust-1.93/bin`). That does not weaken the verdict, it
strengthens it: the language was not the obstacle, and the prototype below is real Rust, built and
run, not extrapolated. What is missing is a **Windows** run, and Windows is never claimed without
one.

Reproduce: `python tools/rust_verdict/run.py --build --lap <lap.csv> --stream <raw.csv.gz>`.

## 1. What the profile actually names

`cProfile` on a **cold History with no sweep** over the 37-drive pool
(`.scratch/j4/rigpool/sessions`, 260 laps, 5.13 M rows): **53.09 s** wall, 214.26 s under the
profiler, 1 568 209 736 function calls. The counts are exact; the profiler inflates the times, so
every "seconds" in this document is **calls × a per-call cost measured without a profiler**, and
those two are shown side by side.

| function | calls | file | profiled tottime |
|---|---|---|---|
| `classify._raw` | 178 849 529 | `laps/classify.py:402` | 25.4 s |
| `classify._num` | 178 852 703 | `laps/classify.py:418` | 27.3 s |
| `classify._Columns.column` | 6 867 | `laps/classify.py:458` | 16.6 s |
| `csvio.parse_value` | 100 152 992 | `core/csvio.py:57` | 16.0 s |
| `read._lean_stream_rows` | 37 | `laps/read.py:524` | 14.6 s |
| `isinstance` | 297 578 863 | builtin | 13.3 s |
| `dict.get` | 202 098 283 | builtin | 11.2 s |
| `classify._restart_at` | 10 262 284 | `laps/classify.py:585` | 10.8 s |
| `read._lean_rows` | 64 | `laps/read.py:752` | 10.3 s |
| `classify._biggest_decel` | 224 | `laps/classify.py:967` | 7.5 s |

The shape of it: the page calls `laps.read.classify_folder(lean=True)` once per drive
(`core/session.py:1016`), and every one of those calls reads a drive's rows **and then walks them in
Python, cell by cell**, several times over:

* `_Columns.column` builds 24 channel lists per lap with `_num(_raw(row, key))` — 178.8 M composed
  calls for 260 laps;
* `_restart_at` / `is_restart_boundary` / `wheels_off` / `_biggest_decel` walk the same lists again;
* `_lean_stream_rows` parses each drive's `raw.csv.gz` into row dicts — 100.2 M `parse_value` calls.

Nothing in that list is a slow *operation*. Each is a per-row Python loop over data that has already
been read once and, in `laps/columns.py`, already exists as `int32` arrays.

## 2. The three loops, in Python, in C and in Rust

One lap of the 16:03 drive (`lap_003.csv`, 19 996 rows × 75 columns = 1 499 700 cells), one stream
(`raw.csv.gz`, 144 194 rows), and a 6 044-point line — the rig's size. `min` of 5 runs,
`time.perf_counter`, single process. Every native column was compared with the Python answer on
every cell **before** it was timed: C and Rust agree on **1 379 724** non-empty cells of the lap,
**1 009 358** cells of the stream and all **6 044** points, bit for bit.

| the loop | Python | C (`gcc -O3`) | Rust (`rustc -O`, std only) | Rust vs Python |
|---|---|---|---|---|
| a column's cells → numbers (`parse_value` per cell) | 90.6 ns/cell | 30.0 ns/cell | **12.9 ns/cell** | 7.0× |
| the same, written the cheapest Python way (`float(text)`) | 44.0 ns/cell | — | — | 3.4× |
| the app's composed loop, `_num(_raw(row, key))` | 90.8 ns/cell | — | — | 7.0× |
| a stream → 7 columns (`split(",")` + dict + `parse_value`) | 0.69–1.00 s per drive | 71 ms | **55 ms** | 12.5× |
| `facts.decode_line`, 6 044 points | 210 ns/point | 18.3 ns/point | **19.2 ns/point** | 10.9× |

Three things in that table matter more than the ratios:

1. **CPython's `float()` is already C.** 44 ns of the 91 ns a cell costs in `_Columns.column` is
   `PyOS_string_to_double` — compiled code. Rust beats *the whole composed loop* 7×, but beats the
   number parse only 3.4×. A compiled parser has a ceiling, and it is that.
2. **A naive C twin is not faster by virtue of being C.** `strtod` is 30 ns/cell — 1.5× better than
   Python's `float()`. Rust's `f64::from_str` (Eisel–Lemire) is 12.9 ns. The gain is the *algorithm*
   (a fast decimal parser), which a better C would also have. "Rust" here is shorthand for "a fast
   parser in a compiled extension", nothing more.
3. **The row dict is most of the cost, and it is an interface, not a language.** Measured per lap on
   the 16:03 drive: `laps.columns.load` (inflate all 75 columns to arrays) **2.1 ms**;
   `core.csvio.read_csv` (the same load + `dict_rows`) **83 ms**. Turning ready arrays into 19 996
   dicts of 75 Python objects costs ~80 ms a lap — and the walking of those dicts is the 178.8 M
   calls above.

### The same answers out of the arrays that are already there

8 laps of the 16:03 drive, load average 11 (`work/columns_vs_rows.py`):

| per lap | ms |
|---|---|
| `store.dict_rows()` + `classify._Columns(rows)` — what the page does today | **289.6** |
| the same 19 channels summarised as arrays (first, last, max abs, count) | **0.30** |
| `laps.columns.load(lap)` — all 75 columns inflated, cached / uncached | 2.1 / 28.8 |

**978×.** The second row is not every rule `classify` applies, but it is the same *kind* of
per-channel summary over the same 19 channels, and it is done with numpy on data that
`laps/columns.py` already holds. The row→dict→walk is three orders of magnitude more expensive than
the answers it produces.

## 3. The arithmetic: calls × cost, against the 53 s

| site | calls (profile) | measured per call | product |
|---|---|---|---|
| `_Columns.column` (`_num` + `_raw`) | 178.85 M | 90.8 ns | **16.2 s** |
| `parse_value` inside `_lean_stream_rows` | 100.15 M | 68.9 ns | **6.9 s** |
| the stream's `line.split(",")` + dict build | 3.59 M rows | ~490 ms a drive measured | **18 s** |
| the other per-row scans (`_restart_at`, `wheels_off`, `_biggest_decel`) | 20.6 M | 60–110 ns | **2 s** |
| zlib inflate of the 37 streams | 37 | 174 ms | 6.4 s (already C) |

Sum of the Python-side loops: **≈43 s of the 53 s**. The rest is JSON, dict allocation, page render
and I/O. Measured directly, the same parts sum to 46–76 s depending on how busy the machine was;
the call counts do not move, the per-call cost does, which is why the numbers above are pairs.

**So a perfect compiled twin of every Python loop in a cold History saves at most ~40 s of 53 s** —
and note what it does *not* touch: the 6.4 s of zlib, the 2.4 GB of lap text, the 80 ms a lap of
dict building (a compiled helper that hands back dicts would have to make them itself, in Python
API calls — the worst of both worlds).

## 4. What A2 and A3 remove before Rust gets a turn

Both A2 (build the answer when the lap is saved) and A3 (keep the line as an array) delete
the work above rather than speed it up. Measured here:

* **The store read after A2.** `laps.facts.read` on a lap whose answer exists: **1.25 ms** a lap on
  a quiet machine, 2.07 ms at load average 12. Measured through the page's own ask over the whole
  pool — `facts.of_folder(folder, build=False)`, 260 laps, fresh process — that is **1 075 ms,
  29.1 ms a folder** (load 11.3; 22 ms again from the in-memory cache), against 53 s today. Building
  the answers once cost 213 s at load 12.7 and produced 37 files, 6.2 MB. Three quarters of that read is `factstore`'s own decode (`0.94–1.55 ms` a lap), so a Rust
  decoder could take a full-store read from 0.33 s to maybe 0.1 s. On the rig's 950 laps: 1.2 s to
  ~0.4 s, on a page the driver sees as 0.6 s warm.
* **The line after A3.** The container already keeps the points; the old JSON keeps a delta-coded
  string and pays `decode_line` at read time. On the 16:03 drive's 17 laps the string costs
  **2.4 ms a lap** and the rest of the read **1.25 ms** — 191 % of the read, which is the specification's
  "1 025 ms of 1 233 ms" (950 laps × 6 044 points × 210 ns = 1.2 s). A3 removes all of it in
  Python. There is nothing left for Rust there.
* **The build after A2** — the warm-up. One lap's `facts.write` is **425 ms** (763 ms at load 12),
  of which the profiled compute is ~140 ms (the rest is reading the lap's columns into row dicts,
  the same interface tax). 76 drives × 950 laps on the rig = **2 039 s of CPU** measured after
  v0.3.32's install. A compiled kernel could take the 140 ms compute to ~50 ms — about **15 % of the
  build, ~66 s of that 2 039 s** — while the 300 ms of column reading is removed by passing the
  recorder's own rows to it, which is a code change and not a compiler.

## 5. The one place the work cannot be avoided: the recorder

A row must be turned into text and written, at 43–64 Hz, and no redesign removes it. Measured:
`core.csvio.format_value` is **182–190 ns a cell**, so a 75-column row costs **14–30 µs** joined and
ready to write: **0.06–0.20 % of one core at 64 Hz** (the spread is machine load: 14.2 µs at load 12
on the `bench_writer` fixture, 30.5 µs at load 11 through `run.py`). A Rust formatter at the 3× a
compiled twin typically reaches saves **0.04–0.13 % of a core**. The rig's idle cost is already 0.2–0.5 % of a core.
Rewriting the recorder in Rust cannot be justified by CPU; it could only be justified by
*robustness* (no Python on the recording path), which is a different argument and is not measured
here — there is no game on the test machine to record from.

## 6. What building and shipping it on Windows costs

The release is a zip of `git ls-files` (`.scratch/build_zip.py`) plus `installer/release_check.py`,
and `start.bat` builds a `.venv` from `requirements.txt`. A compiled part changes all three.

| | |
|---|---|
| toolchain on the build machine | Rust 1.93.1 is here, on **Linux**. A Windows `.dll` needs the `x86_64-pc-windows-msvc` target **and** MSVC Build Tools (several GB) or the mingw target, on a Windows build host. Neither exists in this project. |
| artifact | Rust `cdylib`, `opt-level=3 + panic=abort + lto=fat + strip=symbols`: **312 048 B** (11.8 MB without those flags). C twin: **15 976 B** (**18 536 B** with `-march=native`). Build time measured: **15.5 s** (Rust, fat LTO), **0.28 s** (C). |
| how it reaches the driver | `git ls-files` — so the `.dll` is a **tracked binary in the repository**, regenerated by hand for every change, unreviewable in a diff, and per-architecture (x64 vs arm64 Windows). There is no CI in this project that could build it. |
| the Python side | `ctypes` (what the prototype does) needs the file next to the app and a fallback when the load fails — the project's own rule is that a store is an acceleration, never the only way, and the same has to hold here: ~20 lines and a test that runs both paths. `PyO3`/`maturin` adds a crate tree, a build step and a wheel per Python version (or `abi3`), for no gain over `ctypes` on these kernels. |
| the runtime it links | the Rust `.dll` links the MSVC runtime; Python's own install ships `vcruntime140.dll`, which usually satisfies it, and `-C target-feature=+crt-static` removes the question. Unverified without a Windows run. |
| the claim | **None of this is verified here.** Windows is never claimed without a Windows run, and there is none. What can be stated is the size, the build time on Linux, and the fallback design. |

## 7. The verdict

**The seconds are avoidable work, not slow code.** In order of cost per cell:

| how a cell is obtained | ns a value | where |
|---|---|---|
| read as a stored `int32` column and inflated (`laps/columns.py`) | **1.4** | already in the tree |
| the same 19-channel summary from the stored arrays | **0.8** | `laps/columns.py` + numpy |
| Rust parsing the CSV text | 12.9 | prototype here |
| C `strtod` | 30.0 | prototype here |
| CPython `float()` | 44.0 | already C |
| the app's per-cell loop over row dicts | 90.8 | the profile |

The design is already ~10× faster than the fastest compiled *parser* it could be given and 70×
faster than the app's own loop, and that design — the binary column store — is in the tree. What is missing is not a compiler: it is that
**the page still walks the rows**. `classify_folder` reads arrays, turns them into dicts (80 ms a
lap), and walks them four times. A2 stores the answer instead of recomputing it; A3 stops
materialising a line nobody draws. Between them they remove ~50 s of a 53 s page; Rust, on the
current design, would remove at most ~40 s of it and leave the design in place. After A2 and A3 the
page's store cost is **0.5–1.1 s** on this pool (measured in §4, against 53 s), and the largest
remaining Rust target is a 0.9–1.5 ms-per-lap store decoder.

Where Rust is still worth keeping on the list:

* **nothing today**, by the numbers above;
* the recorder's *robustness*, if the driver ever wants the recording path to have no Python in it —
  a CPU argument cannot be made for it (0.099 % of a core measured);
* a single hot spot **if** the profile still names one after A2 and A3 — the tool in this directory
  is how that would be measured, and it takes ten seconds to run.

A full rewrite would make the waste run faster. It is not the next step, and the numbers say it is
not the step after that either.

## 8. What this does not prove

* Nothing about Windows, PyO3, or the driver's PC — no run there.
* Nothing about the app as a whole: the kernels are timed in isolation, and the arithmetic from call
  counts to seconds is in §3 so that it can be checked (and corrected) independently.
* The per-call costs move with machine load (six heavy jobs on 4 cores). The same kernel measured
  **12.9 ns/cell at load 3.4 and 14.2 at load 10.0** — the compiled side barely moves. CPython's
  `float()` measured **44.0 and 138.9 ns/cell** in the same two runs, a 3× swing, because it
  allocates a Python float per cell. So the ratios in §2 are *conservative*: on a loaded machine the
  Python side looks worse than it is, and the honest comparison is the quiet one.
* It does not measure garbage collection, peak memory or the page's own render, which are A4(b)'s.
