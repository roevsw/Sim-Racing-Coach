# Tests that still skip on the rig, and why

`tests/real_drives.py` is the one place that decides where a real recording is: it looks in the
project's own `sessions/` folder first — the folder the app records into and the one the rig keeps
the driver's 17 drives in — and then in the `.scratch/` copies the development checkout carries. A test names
the drive (`drive("2026-11-29_1134_…")`), never the folder it happens to live in, and it skips only
when **neither** place has it.

Before this, 37 test modules spelled `REPO / ".scratch" / "rig" / "<name>"` out by hand, so the rig
skipped 78 tests with "the … recording is not in this checkout" against drives that were in
`D:\sim-coach\sessions\`. Those skips are gone; this is the list that is left.

## Measured

Both runs are the whole suite: on the development checkout (the drives under `.scratch/`, no
`sessions/`) and in the rig's layout (each of the eight drives that checkout carries offered as
`sessions/<name>`, `.scratch/` moved away, and `quickjs` blocked because the rig has none):

```
# the development checkout
$ TMPDIR=$PWD/.scratch_tmp python3 -m pytest -q -p no:cacheprovider --junitxml=.scratch_tmp/FA.xml
tests=905  failures=0  errors=0  skipped=0

# the rig's layout: sessions/<name> -> the drive, no .scratch/, no quickjs
# (blockqjs.py, below, makes `import quickjs` fail the way it fails there)
$ PYTHONPATH=$PWD/.scratch_tmp TMPDIR=$PWD/.scratch_tmp python3 -m pytest -q \
      -p no:cacheprovider -p blockqjs --junitxml=.scratch_tmp/FB.xml
tests=905  failures=0  errors=0  skipped=7        # all seven: "could not import 'quickjs'"
```

```python
# .scratch_tmp/blockqjs.py — the rig's Python, for this one question
import sys


class _NoQuickJS:
    @classmethod
    def find_spec(cls, name, path=None, target=None):
        if name == "quickjs" or name.startswith("quickjs."):
            raise ModuleNotFoundError("No module named 'quickjs' (blocked: the rig has none)")
        return None


sys.meta_path.insert(0, _NoQuickJS)
```

## The seven skips: `quickjs` is a development extra, not shipped

`pytest.importorskip("quickjs")` — the JS is *run* against the shipped script. On the rig, which has
no `quickjs`, these seven tests skip and nothing else does:

| test | what it would run |
| --- | --- |
| `tests/test_tabs.py::test_the_shipped_scripts_parse_as_javascript` | the page's script parses |
| `tests/test_tabs.py::test_the_axis_arithmetic_is_sane` | the axis helper's arithmetic |
| `tests/test_g13_hide_invalid.py::test_the_script_uses_the_servers_number_and_the_sessions_key` | the "Hide invalid" block, run |
| `tests/test_g18_logo.py::test_the_loop_draws_the_cloud_and_keeps_to_a_quiet_frame_rate` | one frame of the logo |
| `tests/test_g18_logo.py::test_with_reduced_motion_the_mark_is_one_still_frame_and_nothing_is_requested` | reduced motion |
| `tests/test_g18_logo.py::test_every_dot_stays_inside_the_canvas` | the dots stay on the canvas |
| `tests/test_g18_logo.py::test_the_three_scenes_are_the_shapes_they_claim` | the three scenes |

Each of them has a text-level twin that runs without `quickjs` (the same facts asserted on the
script's source), so the skip costs the run a check, not a claim.

## Two more skips, Windows-only — these are about the OS, not about a recording

| test | why |
| --- | --- |
| `tests/test_folder_lock.py::test_a_repair_works_on_a_read_only_stream_which_an_in_place_truncate_could_not` | `if os.name == "nt": pytest.skip(...)` — Windows refuses `os.replace` over a read-only target, so the POSIX proof has nothing to prove there |
| `tests/test_folder_lock.py::test_the_recording_file_is_held_exclusively_while_the_recorder_lives` | `skipif(os.name == "nt")` — the POSIX advisory `flock` is the thing being asserted; the Windows branch has its own two tests above it |

Not verified on Windows: these two are read off the source, not from a Windows run.

## One more skip, on the rig's copy of a drive (G19)

`tests/test_g8_leftover.py::test_the_laps_with_no_file_say_it_once_not_twice` — on the
development copy of the 1604 folder, laps 1–9 have no lap file (the fixture G8 was reported on);
the rig's copy has a file for each of them, so there is no "no rows on disk" row to check there.
The test names that difference in its skip sentence instead of failing on it:

```
SKIPPED tests/test_g8_leftover.py:227: 2026-11-29_1604_…: every recorded lap of this copy has a
lap file (the rig's copy has files for laps 1–9), so there is no 'no rows on disk' row to check
```

The same rule covers every number a test measured on one copy of a drive:
`real_drives.pinned(folder, laps=9, deleted=[])` is
`(False, "the drive has 7 laps, this test was written on 9")` for the rig's Imola SimHub drive, and
`unless_pinned` / `require_pinned` turn that into a skip whose reason names the difference. A test
that can take its answer from the drive it has does that instead — the invalid laps come from the
drive's own `session.json`, the hidden count from its own invalid lanes, and a gap is only compared
for a lap that is still on the drive.

## One more, on a machine that has one copy of the 16:04 drive (G25)

`tests/test_g8_leftover.py::test_the_two_copies_of_the_real_drive_are_described_differently` — the
rig's v0.3.11 check failed `test_the_real_copy_is_described_as_the_copy_it_is` (line 455) because on
the rig `OLD` **is** `sessions\2026-11-29_1604_…`, so `SESSIONS / OLD.name` is the same folder and
the test compared it with itself. That half is now a test of its own, and it skips — with the reason
that says which case this machine is:

```
# the rig: the drive is the folder already handed in, so SESSIONS / OLD.name is OLD itself
SKIPPED tests/test_g8_leftover.py: both copies are the same folder (sessions/2026-11-29_1604_…), so
the two sentences cannot differ — this machine has one copy of the drive, not two

# a checkout that keeps the drive under .scratch/ and has no sessions/ folder
SKIPPED tests/test_g8_leftover.py: there is one copy of the 16:04 drive on this machine
(.scratch/old/sessions/2026-11-29_1604_…) and no second folder to describe differently
```

The assertion itself (`the two sentences differ`) still runs wherever a drive really does exist in
two places; the first half of the old test — that the sentence names the copy it is looking at —
is unchanged and runs on both machines.

## One more, on a machine whose corpus no longer has the fault (G41)

`tests/test_g35d_ideal_lap.py::test_the_real_nordschleife_ideal_is_not_built_on_the_jump` — the
19:01 drive's lap 4 jumped (0.167 s over the first 200 m, 4 300 km/h) and the ideal lap had to leave
that cell out and name it (`suspect` `(1,)`). That is true of the four Nordschleife drives the
development checkout carries. The rig holds seven, and there another drive's legal lap is quicker over that
stretch, so there is nothing to remove and `suspect` is `()` — the rig's v0.3.17 run failed on
precisely that. Everything the sum itself can state (complete, no sector under 2 s, trusted, the gain
under the best lap, the sectors in order and on their own tarmac) is asserted first and does run
there; only the naming of the cell is skipped, with the difference in the sentence:

```
SKIPPED tests/test_g35d_ideal_lap.py: the 19:01 lap 4 jump is not the best measurement of its sector
on this machine (suspect () over 7 folders, 6 contributing); everything the sum can state was checked
above
```

The folders it reads are `real_drives.same_track` — this car, track and layout — so the rig's
Sebring, Monza and Imola drives no longer enter a Nordschleife sum (G41). The same rule, `own`, gives
the other four tests their folders; `tests/test_g41_own_folders.py` proves both on a synthetic
`sessions/` shaped like the rig's (a drive, its copy, a later drive on the same track, another
track), and reproduces that folder's two failures there — a trend with more than one row, an ideal
lap that counts a second drive — before showing the drive's own folders give the one row and the one
drive the five tests assert.

## Nothing else

No test skips because a recording is missing, on either machine, once `sessions/` or `.scratch/`
has the drive: the eight drives the development checkout carries all exist on the rig's `sessions/` as well,
and the rig has thirteen more. No test needs a file that is never shipped — `fixtures/`
(`shm_dump_ams2_paused_in_pit.bin`), `docs/reference/tools/corners/*.json` and
`analysis/data/*-names.json` are all in the tree, and `test_v01.py::test_the_dump_from_the_rig_decodes`
reads its capture from the shipped `fixtures/`.

If a future test needs a drive that is on neither machine, `needs(folder, "the … drive")` skips it
with the sentence "… is in neither sessions/ nor .scratch/ on this machine", which is what the
remaining list would then show.

## The rig's converted drives (v0.3.27): a drive's *shape* is a skip, not a failure

The rig converted 33 of its 40 drives in v0.3.25, with the command's own page-by-page proof. A converted drive
keeps its laps as **records** — `laps/lap_NNN.colz`, the binary recording — and, when its stream was
intact, it has **no `raw.csv.gz`** at all; a drive the command could not prove (here: the 16:04 SimHub
folder and the 19:01 drive, "the pages would change") is left exactly as it was, so the rig's
`sessions/` is a **mixture of both shapes**. The development checkout still carries the text shape, which is why
nothing failed here: the rig's v0.3.26 run was **72 failed / 8 errors**, nearly all of them a test
that opened `lap_NNN.csv` or `raw.csv.gz` by hand.

So a test may only use a drive **in a shape it can read**, and the shape it needs is asked for:

| what the test needs | how it asks | on a drive that cannot answer |
| --- | --- | --- |
| a lap's rows | `real_drives.lap(folder, number)`, or `laps.columns.lap_file_of` / `lap_files` / `load` | nothing — a record and a text lap answer the same rows |
| the **unlatched stream** (`lap_valid`'s flip, the game's lap counter, a restart between two laps) | `needs_stream(folder, "…")` / `require_stream(folder, "…")` | a skip naming the drive **and its shape**: "the 2026-11-29 11:34 recording (`sessions/2026-11-29_1134_…`) has 4 lap records (laps/lap_NNN.colz) and no raw.csv.gz: this test reads the drive's unlatched stream, which the conversion removed" |
| the **text path itself** (a column store built beside `lap_NNN.csv`, the size of the text) | `needs_text_laps(folder, "…")` / `require_text_laps(folder, "…")`, or `text_laps(folder)` | the same sentence with the other half of `shape()` — "13 lap records (laps/lap_NNN.colz) and a raw.csv.gz: this test is about the text path itself (a column store built from `lap_NNN.csv`), and a converted lap has no text" |

`real_drives.shape(folder)` writes that phrase from the folder itself, so a skip can never describe a
drive the machine does not have. Two things follow, and they are the rule:

* **a converted drive never makes a test fail.** Conversion is the app doing what the driver asked
  (`ingest.convert`), not a fault in the recording. A drive in a shape a test cannot use is a skip
  with the shape in the sentence.
* **a number a test measured on one folder is still pinned or derived** (`pinned`,
  `unless_pinned`, `require_pinned` above). The stream is not the only thing a pool changes: the
  ideal lap, the hover's drive name and the "rows are 3.7 s short" sentences are answers about the
  pool, and a test that pins one either derives it from the pool it is given or skips naming the
  difference.

Measured on the development checkout, on eight of the rig's drives copied into `sessions/` (four roots the
specification names, plus the 14:37 and 19:01 drives): with those eight **converted by `ingest.convert`
itself** (6 converted, 2 refused), 21 decks — the files the rig's step 10 named, plus the decks that
read the same fixtures — are **347 tests, 0 failed, 0 errors, 24 skipped**, and every skip is one of
the sentences above or a drive this machine does not carry. On the same eight drives **unconverted**
the same 21 decks are 347 tests, **0 failed, 2 skipped** (two drives the development checkout has no copy of).
Nothing about Windows is claimed: this was measured on Linux, in the rig's own shape.

### The last three, v0.3.28: what the rig's v0.3.27 run still found

The rig's v0.3.27 pytest run (2026-12-06) still had **13 tests reading a converted drive's old
files**: 7 setup errors in `test_g45_k2_k3_k4` plus one each in `test_convert_pages`,
`test_f4_crossing_row`, `test_folder_lock`, `test_g16a_lean_and_full`, `test_g20_recording_stream`
and `test_record`. Ten of them are gone at 4a731b5 already (the merge before this release: the K4/K3
fixture copies the stream only when the drive has one, and `require_text_laps` guards the two
`test_convert_pages` real-data tests); three were left, and each is now one of the three rules above:

| test | what it opened | now |
| --- | --- | --- |
| `test_f4_crossing_row.py::test_the_real_drives_keep_every_verdict` | `1134/raw.csv.gz` | `require_stream` in the body — the test measures the **stream's** segmentation, and 11:34 is converted; the 16:03 crash drive keeps its damaged stream, so its half of the parametrisation still runs |
| `test_g20_recording_stream.py::test_the_real_drive_cut_where_a_live_recorder_has_reached` | `1134/raw.csv.gz` | `require_stream` — the bytes to cut are the stream's; a record is written closed, so there is no half-written member |
| `test_record.py::test_the_record_holds_every_value_of_the_real_lap` | `1603-2/laps/lap_010.csv` | **read through the app, not skipped**: `lap_file_of` + `rows_for` answer the record or the text, and the byte-for-byte sentence is kept against the file the drive has (its lap file, or its record rendered back — the rendering `ingest.convert` proves before it removes a lap file) |

The two skips print the standard stream sentence ("… has 4 lap records (laps/lap_NNN.colz) and no
raw.csv.gz: this test reads the drive's unlatched stream, which the conversion removed …"), so
nothing new is needed in this document beyond this paragraph. Measured in a clone at `4a731b5` with
this change, on a converted pool of eight of the rig's drives (a scratch pool: 6
converted by `ingest.convert` itself, 2 refused and left as text, `sessions/` a real folder):

```
# the converted pool: the seven files, then the deck (the 17 the rig's step 10 named, plus these five)
python3 -m pytest -p no:cacheprovider -o addopts= -q --junitxml=… <the 22 files>
306 passed, 34 skipped in 248.50s        # 0 failed, 0 errors; every skip is one of the sentences above
# the same deck on the text pool (the eight drives unconverted, .scratch/ the only root)
339 passed, 1 skipped in 414.98s         # the one skip is the Imola pair the development checkout does not carry
```

### Two Windows-only claims, v0.3.29: the process walk and `warm.priority`

Neither is a skip: both are tests that **skip on Linux and are the rig's to run**, and both are the
release's two small faults (`docs/reference/win32-audit.md` row 24 is the first one's audit).

| test | skips on Linux because | what the rig's run must show |
| --- | --- | --- |
| `test_no_window.py::test_a_worker_starts_with_no_window_and_no_focus_change` | `skipif(os.name != "nt")` — there is no console window to look for on Linux | each of the app's two spawns makes **one** process, `python.exe`, with no visible top-level window in its tree and `GetForegroundWindow` unchanged. Since v0.3.29 the tree is `core/warm.process_tree` (one `CreateToolhelp32Snapshot`), and the test prints the walk's `{root, rows, pids, seconds, error}` beside it — v0.3.28's PowerShell walk took 1–2 s and answered `{}` after the worker had exited |
| `test_no_window.py::test_the_worker_runs_in_the_venv_and_can_import_numpy` | `skipif` — `__PYVENV_LAUNCHER__` is a Windows-only mechanism | the base `Python312\python.exe`, `sys.prefix` the venv, numpy importable |

The other half of the same fault needs no Windows and is **not** in this register: `warm.priority`
carrying `executable` and `why` is checked by
`test_g54_warm_claim.py::test_warm_priority_carries_every_field_the_spawn_kept` on any platform (the
rig's step 2 reads it out of `/api/live/state`).

### The second screen's QR decode tests, v0.3.30

`tests/test_second_screen.py` draws every QR symbol the pairing page can make (versions 1–10 × levels
L/M/Q/H, 40 symbols) and **decodes each one back** with `zxing-cpp` — an independent decoder, because
an encoder checked against itself proves nothing. That library is not a dependency of the app and is
not installed here or on the rig, so those 40 tests **skip with `could not import 'zxingcpp'`** and the
structural tests beside them still run (finder/timing patterns, version and level sizes, the payload
capacity, the SVG). They were verified once, in a scratch venv: **40 of 40 decoded**, and the footer's
own live URL decodes back to itself. A machine with `pip install zxing-cpp` runs them again; the rig
does not need to.
