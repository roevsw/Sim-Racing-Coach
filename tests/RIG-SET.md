# The standing set: ten minutes, and the numbers behind it

**The driver, v0.3.32:** *"we can restart all tests again over and over … what will happen when we
reach version 5? i will have to sit whole day doing nothing waiting for the tests?"*

The driver is describing a real curve. The suite on their PC:

| version | tests | suite | per test |
|---|---|---|---|
| v0.3.14 | 1,290 | 0:53 | 2.5 s |
| v0.3.22 | 1,634 | 1:28 | 3.2 s |
| v0.3.26 | 1,845 | 1:46 | 3.4 s |
| v0.3.28 | 2,003 | 2:04 | 3.7 s |
| v0.3.30 | 2,178 | 2:49 | 4.7 s |
| v0.3.31 | 2,245 | 2:58 | 4.7 s |

About **+60 tests and +7–10 minutes a release**, and it is not the tests a release writes that cost the
minutes — it is that every release adds real drives, real pages and real processes to a suite that has to
run all of them. The whole suite stays a run for the development machine; what the rig runs after an
install is a **named set with a budget**.

## 1. What the rig runs

```
.venv\Scripts\python.exe -m pytest -q -m rig
```

That is the standing set: **400 tests**, chosen by `tools/rig_set.py` from measured durations. Its
arithmetic is printed at the top of `tests/rig-set.txt`, and `tests/test_suite_budget.py` fails the
suite if it stops holding.

Measured on the development machine (2026-12-08, 4 cores, `python tools/rig_set.py --measure`):

| | |
|---|---|
| tests | 400 |
| wall clock, whole command | **109.7 s** |
| measured test time (call + setup + teardown) | 122.0 s |
| the model the selection used (`tests/rig-set-durations.json`) | 97.2 s |
| budget | 600 s |
| profile scale across machines | 4.0 (the rig's 4.7 s per test against the development machine's 1.1 s) |

So the projection for their PC is **389 s from the model, or about 490 s (8 minutes) if the model is as
optimistic there as it was here** — this set's real cost was 1.25× the model, because the model charges
a test the suite never timed at 5 ms and a module fixture's setup belongs to whichever test ran first.
Either number is inside the ten minutes; the second is why the budget is not treated as full. It is a
projection, not a measurement: `--measure` on the rig replaces it with their own numbers (see §2). The
4.0 is not a guess about their CPU; it is their own two suite times divided by the development machine's, and it is the reason
the set is 400 tests and not 1,000.

**What is in it.** Every item's acceptance test first (the version-key fixture and a lap's facts,
the budget, the page store, the live page and second screen, the speed targets), the guard that a
test run writes nothing of theirs (`test_isolation.py`), the contract and the encoding rule — and then
*one test per file per pass of the walk*, cheapest first, until the budget is full. Breadth on
purpose: a regression shows up in the file whose code moved, and covering a fourth test in a file that
is already covered is worth less than covering a file nothing covers.

**What is not in it, and why.** No test measured at more than 20 s here (`CAP_S`) — a single test that
costs a quarter of the budget is a *measurement*, and measurements are what `-m slow` and `-m load`
exist for. Nothing marked `slow` or `load` (§4).

**And what is in it although it never runs here:** all seven `windows-only` tests. They are skipped on
Linux, so they cost the set nothing here, and on their PC they are the seven tests **nothing else can
run** — which is exactly how v0.3.30's three Windows failures sat in the tree for a release. They are a
must-have by name (`select` adds them to `MUST`), not just by the walk: at the floor cost they would
otherwise be squeezed out by a hundred tests tied with them (measured: one of seven got in).

## 2. Measuring it on the rig — one command, and what to paste

```
.venv\Scripts\python.exe tools\rig_set.py --measure
```

It runs `pytest -q -m rig --durations=0`, writes `tests\rig-set-measured.json` (their machine, their
numbers, per test and the wall clock), and **fails if the set is over ten minutes**, printing the ten
most expensive tests to move out. Then:

```
.venv\Scripts\python.exe tools\rig_set.py --drop tests\test_x.py::test_y ...
.venv\Scripts\python.exe tools\rig_set.py --check
```

`--check` is the same arithmetic `tests/test_suite_budget.py` asserts, without pytest.

Paste in the report: the wall clock, the measured test time, and the line `[rig-set] the standing set
took …`. If it is over, the ten names it printed are what leaves.

## 3. The budget is a test

`tests/test_suite_budget.py` (7 tests, 1.4 s) asserts, on every run:

* the set's recorded seconds + 30 s of start-up are inside **600 s**, and when they are not it prints
  the ten most expensive tests and the `--drop` command;
* every test in the set **has been timed** — an untimed test is a test nobody decided about;
* the file is **what a fresh selection produces** — a hand edit cannot pass;
* **every item's acceptance test is measured and in the set**, by name, with the one command that
  fixes it (`--measure --missing`, which runs only those files and merges their numbers);
* the budget **refuses** a must-have list that cannot fit, in a sentence that names what has to leave;
* the markers are **registered** and the bracket bug that silently unmarked 13 slow tests is pinned;
* `--durations=30` is in `pytest.ini`, so every release records the next release's selection input.

The failure mode the specification asked for — *"when the set grows past it, the suite says so and we move
tests out"* — is the first item, and the `--drop` command in its message is the "move out".

## 4. The three groups

`pytest.ini` registers them; `tests/markers.txt` decides which test is in which, and
`tests/conftest.py` applies them at collection. The policy is a *data file* generated from
measurements (`python tools/rig_set.py --marks`) and not thirty decorators across twenty files,
because the deciding fact is a duration and many of those files change in one release.

| marker | tests | what it means | how to run it |
|---|---|---|---|
| `slow` | 54 | measured at or over 8 s here (≈ 30 s on the rig) | `-m slow` |
| `load` | 17 (5 patterns) | puts the machine under load or measures against a real clock | `-m load` — alone, on a quiet PC |
| `windows-only` | 7 | only a Windows run can answer it (the tree's own `skipif` says so) | `-m windows-only` on the rig |
| `rig` | 400 | in the standing set | `-m rig` |

`-m "not slow and not load"` is the pool the set is chosen from (2,171 of 2,240 collected here; the
rig collects 2,245), and the standing set is chosen from it with the seven `windows-only` tests added
by name.

## 5. Run what the change touched

```
.venv\Scripts\python.exe tools\rig_set.py --changed v0.3.31..HEAD
```

Two tiers, because a module is reached two ways in this tree: the test files whose **imports** name it
(`from core import serve` — read from the AST, not from the text) and the test files **named after it**
(`laps/facts.py` → `test_k1_facts.py`). Then a **ten-minute budget** (`--budget-min`), because "run 27
minutes of tests" is not an answer: files are taken cheapest first and whatever does not fit is printed
as *dropped*, with its seconds.

The measured lesson behind the AST: a substring search for `core/serve.py`'s tokens said **89** test
files cover it, because `serve` is also an English word. The imports say **75** — `serve.py` really is
the spine of the app, so a diff that touches it *is* a big diff, and the command says so instead of
hiding it.

**For `RIG-STEPS.md`** (this is the block to paste, after the install step):

```
6a. The standing set, ten minutes.  Run
      .venv\Scripts\python.exe tools\rig_set.py --measure
    Paste the last line: "[rig-set] the standing set took …".  The passing mark is under 10 minutes;
    if it prints OVER THE BUDGET it also prints the ten most expensive tests — send those.
6b. What this release touched.  Run
      .venv\Scripts\python.exe tools\rig_set.py --changed v0.3.31..HEAD
    and paste the two lines that start "covering:" and "dropped"; then run the `run:` line it prints.
6c. The markers, when a speed question is open: `-m load` on a quiet PC (it measures the machine, so
    nothing else may run), `-m slow` for the long ones, `-m windows-only` for the Windows half.
6d. The whole suite, only when we ask for it: `python -m pytest -q` (it also prints the 30 slowest).
```

## 6. The thirty slowest, measured (the specification's (f))

From `python -m pytest -q --durations=0` over the whole suite here on 2026-12-08, four chunks, 2,232
tests, 2,594.7 s of call + setup + teardown. `--durations=30` is now in `pytest.ini`, so this table
rebuilds itself every release.

| s | test |
|---|---|
| 62.94 | `test_convert_pages.py::test_a_real_drive_with_its_stream_converts_and_keeps_what_the_reader_read` |
| 52.76 | `test_classify.py::test_a_closed_recording_carries_its_reasons_into_session_json` |
| 37.66 | `test_g17_import.py::test_a_converted_drives_export_can_be_imported_back` |
| 36.11 | `test_convert_pages.py::test_a_real_drive_without_its_stream_keeps_its_pages` |
| 23.94 | `test_lap_columns.py::test_a_long_drive_reads_each_lap_from_its_store` |
| 22.94 | `test_g47_g48_ideal_gaps.py::test_the_rigs_nordschleife_drive_now_offers_a_line_with_its_holes_marked` |
| 21.74 | `test_g16a_lean_and_full.py::test_the_two_reads_and_both_pages_state_one_answer_per_lap[…-2_2]` |
| 19.73 | `test_restart_cut.py::test_the_live_recorder_recover_and_the_reader_all_say_five_laps` |
| 18.97 | `test_classify.py::test_the_real_1134_restart_is_cut_where_the_counter_decrease_used_to_suppress_it` |
| 17.57 | `test_g16a_lean_and_full.py::test_a_pit_box_in_the_window_is_still_the_lap_out_of_the_pits_on_both_reads` |
| 15.86 | `test_any_track.py::test_an_anchor_from_a_lap_that_is_not_this_ring_is_refused` |
| 14.70 | `test_g56_freeze.py::test_a_paced_lap_line_does_not_stall_a_second_process` |
| 14.00 | `test_any_track.py::test_the_anchor_is_a_track_anchor_not_a_fit_to_one_lap` |
| 13.94 | `test_g16a_lean_and_full.py::test_the_two_reads_and_both_pages_state_one_answer_per_lap[…-2_3]` |
| 13.93 | `…[…-2_1]` |
| 13.81 | `test_page_first.py::test_the_real_nordschleife_page_is_one_page_and_one_line` |
| 13.44 | `test_g48_hover.py::test_the_real_drive_s_page_says_the_angle_and_the_distance` |
| 13.42 | `…[…-2_5]` |
| 13.38 | `…[…-2_0]` |
| 13.30 | `test_g16a_lean_and_full.py::…[…-2_6]` |
| 13.15 | `test_g16a_lean_and_full.py::…[…-2_4]` |
| 12.69 | `test_g35c_pb_name.py::test_the_real_nordschleife_replay_names_the_pb_from_the_other_drive` |
| 12.32 | `test_crash.py::test_the_page_report_says_invalid_crashed_without_writing_to_the_folder` |
| 12.20 | `test_g48_hover.py::test_the_hover_names_the_other_drive_when_both_stretches_carry_the_same_lap_number` |
| 12.07 | `test_report_memory.py::test_the_monza_report_peaks_lower_and_builds_faster_than_the_two_parse_pipeline` |
| 11.87 | `test_k1_ideal.py::test_the_ideal_does_not_grow_with_the_lap_count` |
| 11.54 | `test_g39_pb_own_lap.py::test_the_real_drive_that_holds_the_pb_labels_it_pb` |
| 11.02 | `test_g33_theory.py::test_the_real_monza_drive_adds_up_to_a_whole_lap` |
| 10.55 | `test_folder_lock.py::test_the_real_clean_drive_rebuilds_through_a_temp_file` |
| 10.14 | `test_folder_lock.py::test_a_recorder_killed_without_close_leaves_a_folder_the_next_start_repairs` |

Two facts about that table, because they decide what to do next:

* **The cost is whole real drives, not slow code.** `test_convert_pages.py` (119 s) runs two tests;
  `test_g16a_lean_and_full.py` is 434 s of the suite's 2,595 s (17 %) because seven parametrisations
  each read the same real drive and render both pages twice. Nothing there is an algorithm to speed up:
  the same laps are read again and again.
* **The suite's per-test overhead is not where the time is.** 990 of the 2,232 tests have under 5 ms of
  call time. What grew is the number of tests that touch a real drive folder — 92 test files import
  `real_drives`.

## 7. `pytest-xdist`: what was not safe, and what it cost

**v0.3.32 asked for the cost of `-n auto` and answered "not yet".** The driver has now approved
`pytest-xdist` as a **test-only** package on one condition: before `-n auto` goes into any command the
suite must be parallel-safe, and three consecutive `-n auto` runs must be clean. §11 is that record —
the command, the runs and what the machine itself was doing. This section is what the condition cost:
what was not safe, and the measurement behind each answer.

**Two of v0.3.32's three blockers were real, one was wrong, and the wrong one would have made every
run a lottery.**

* **Ports were not safe.** The old text said *"the 8787 strings are assertions about the footer, not
  binds"*. A `socket.bind` recorder over `test_second_screen.py` and `test_simhub.py` counted **40
  bind attempts: 37 on `port=0`, two on `0.0.0.0:8787`** — the app's own port — and one on
  `127.0.0.1:8766` (`test_v01.py`'s free-port probe, closed at once). The two were green because
  `SecondScreen._serve` walks `PORT_TRIES = 20` candidates: under `-n 2`, one run in three had a
  worker fail to bind 8787 and answer on **8788**, a port a replay's second screen may hold. A suite
  that is green by retry is exactly the flake workers turn red. `tests/ports.py` is the fix — every
  test that starts a listener asks the OS for a port — and `tests/test_ports.py` starts listeners in
  one process and in two at once and shows the ports are distinct and live.
* **The singleton was already per-process.** `start_in_process` keeps `_current` in the process that
  called it, so each worker has its own and the file already stops it. The `xdist_group` pin the old
  text asked for does not exist here and is not needed.
* **The guard was the real one**, and not for the reason the old text gave. A state root per *run* is
  a root per *worker*: each worker makes its own before the first test module is imported, so
  `core.state` and the six stores under it follow that worker's folder and one worker's stores are not
  visible to another. What v0.3.32 did not see is that the guard's snapshot of the app's **sources**
  is shared property: `tests/test_facts_version.py` moves the mtime of every rule file under
  `core/`, `laps/` and `analysis/` by five seconds and puts it back in a `finally`, while every
  process's guard reads those same files. A worker's snapshot that lands inside that window fails a
  run in which every test passed, and it fails at *session* level, naming no test. So the comparison
  of the sources belongs to the controller at the end of the run; a worker compares its own root and
  the install's `.cache` and `sessions` (a change of this release).
* **What a worker is not short of.** v0.3.32's third blocker was the rig's spindle: sixteen workers
  copying a drive each. What actually bites under workers is **memory**: 1.0–1.6 GB of RSS per worker
  after start-up (pandas, numpy and a real drive open), so four workers want about 6 GB, and every
  spawned child (`core.warm`, a recorder, a page visit) adds its own. §9 has the numbers, including
  the run in which the kernel killed workers for it.

## 8. The waits that stayed real, and the one that did not

79 `time.sleep(` calls in `tests/`, 44 `subprocess.Popen/run`. They are not laziness; each is a
measurement of something that happens in time. The rule used here: **a wait may be shortened when the
evidence it produces is already in hand, and it may not be replaced by a fake clock when the clock is
the subject.**

* **Shortened: the quiet arm of `test_the_background_mode_makes_the_worker_yield`.** The rig's v0.3.31
  run spent 120 s twice on quiet arms that had used 0.61 s and 0.50 s of CPU — the verdict was decided
  twenty seconds in. The arm is now *watched*: its own CPU is read once a second, and it is stopped
  once its rate over the whole wait is under `STARVED_RATE` **and** it has outlived
  `max(20 s, 2 × margin × the loud arm's median)`, so the wait it reports still makes a bound of at
  least twice what the test needs. The worker, the hogs, the fsync hog and the medians are all still
  real: on the rig the deadline is *longer* than the 120 s limit (its loud arm takes ~90 s), so those
  eight minutes do not shrink there — they are what a real measurement under 16 hogs costs, and the
  reason the test is `load` and not in the standing set. On a fast PC the same evidence arrives in
  about 20 s, and `test_a_starved_arm_is_stopped_once_its_own_cpu_says_the_machine_never_ran_it`
  proves both halves with real children (a sleeping one stopped at ~2 s, a spinning one never stopped
  early), in 7 s, on this machine.
* **Kept real, marked `load`:** the page-visit timings (`test_g54_page_visit.py`), the report memory
  ceiling, the paced-lap stall, the page working-set bound. A fake clock cannot tell you what the
  sweep does to a page.
* **Kept real, marked `slow`:** the real-drive reads (§6). The cost is the recording, not a wait; a
  fake drive would measure nothing.

## 9. What a worker rebuilds — the fixtures, measured

Every `scope="module"` or `scope="session"` fixture is built once **per process**, so under `pytest -n auto`
each worker that runs part of a module's tests builds that module's fixtures again. That is the one kind of
repeated work a worker count multiplies, and until this release it had no number: `rig-set-durations.json`
records what a *test* costs and nothing about what its fixture cost.

Measured on 2026-12-09 on the 4-core development machine, base `f2d9f61`, by running **the 41 test files that carry a
non-function fixture** (770 tests) with `tests/fixture_costs.py` imported as a pytest plugin: a
`pytest_fixture_setup` hookwrapper times every setup whose scope outlives a test, and an AST audit says
which fixtures those are. Load 4.3 at the start of the serial run (six jobs on four cores); the method,
the audit and the reporting are the module's own docstring.

**Serially: 77 fixtures, 186.2 s of setup, and exactly one of them session-scoped** — `conftest.py`'s
`state_root`, at 0.24 s, which is a `mkdir` and five assertions. So there is no expensive session fixture
to rescue and the repeated work is all module scope. *(v0.3.35: there are three now — `state_root` and the
two pools below — and the duplication this table names is what they removed.)*

| class | fixtures | setup, serial | the longest of them |
|---|---|---|---|
| real drive | 15 | **97.3 s** | `tests/test_what_happened.py::crash_report` 28.98 s |
| synthetic drive | 25 | **70.8 s** | `tests/test_speed_budget.py::pool` 7.91 s |
| other | 30 | **9.8 s** | `tests/test_corners.py::laps` 3.18 s |
| page render | 7 | **8.4 s** | `tests/test_g26_script_audit.py::pages` 4.10 s |
| **all** | **77** | **186.2 s** | |

That is about **7 % of the 2,613 s in the profile**, and the fifteen real-drive fixtures are six modules
asking the same two 2026-11-29 drives for their report and their verdicts:

| s | fixture | class |
|---|---|---|
| 28.98 | `tests/test_what_happened.py::crash_report` | real drive |
| 11.81 | `tests/test_lap_typing.py::crash_report` | real drive |
| 11.11 | `tests/test_g8.py::crash_verdicts` | real drive |
| 9.54 | `tests/test_g8.py::crash_report` | real drive |
| 9.12 | `tests/test_lap_typing.py::crash_verdicts` | real drive |
| 7.91 | `tests/test_speed_budget.py::pool` | synthetic drive |
| 4.96 | `tests/test_g48_band_counters.py::band_ring` | synthetic drive |
| 4.86 | `tests/test_page.py::restart_session` | synthetic drive |
| 4.75 | `tests/test_g33_pbcompare.py::real` | real drive |
| 4.63 | `tests/test_g21_waiting.py::session_folder` | synthetic drive |
| 4.60 | `tests/test_g15_page_speed.py::sessions_dir` | synthetic drive |
| 4.10 | `tests/test_g26_script_audit.py::pages` | page render |

**The duplicate builds are one per process now (v0.3.35).** The table above names them by file but the
fault is `scope="module"`: the 16:03 crash drive's report was built by `test_what_happened.py`,
`test_lap_typing.py` **and** `test_g8.py`, its verdicts by the last two, and the 11:34 drive's report by
`test_page.py` and `test_g33_pbcompare.py` — one build per process is what they needed, and nothing in this
tree ever mutates a report or a verdict set (`test_g33_pbcompare` even asserts *"the report it was given is
not touched"*). `tests/shared_drives.Pool` is the rule (one build per resolved folder per process,
`builds` counted) and `tests/conftest.py` carries the two session-scoped fixtures, `shared_report` and
`shared_verdicts`; the module fixtures keep their own skip conditions and ask the pool. Measured on the
4-core development machine, those six files: **52.18 s serial → 36.28 s** (user CPU 52.30 → 36.88 s), peak RSS unchanged
(1,513,240 → 1,512,380 kB), and a two-drive pool does not raise the 1.19 GB ceiling (1,267,088 → 1,266,956
kB on the pair that holds both). Under `-n 4 --dist loadfile` the gain is small and cannot be more —
§9's own numbers say the cross-worker rebuild is 0.0 s there, and what is left is one worker running two
of these modules in turn (user CPU 75.55 → 73.80 s over two runs of the six). The rig's 97.3 s should drop
by roughly the rig's own repeats of those four builds (41.6 s named in this table), and the rig's probe
(`tests/fixture_costs.py`) will show `crash_report`/`crash_verdicts`/`clean_verdicts` at 0.00 s after their
module's first asker. `tests/test_shared_drives.py` fails if a module goes back to building its own copy.

**Under workers, the same 41 files:**

| distribution | module fixture builds | setup | of which a second or third build | wall | user CPU |
|---|---|---|---|---|---|
| serial, one process | 77 | 186.2 s | — | 694.7 s | 316.0 s |
| `-n 2 --dist load` | 83 | 169.6 s | **17.6 s** (5 of 76 fixtures on two workers) | 294.8 s | 335.4 s |
| `-n 4 --dist load` | 97 | 377.3 s | **75.9 s** (16 on two, 1 on four) | 334.1 s | 392.3 s |
| `-n 4 --dist loadfile` | 77 | 360.4 s | **0.0 s** | — | — |

The per-fixture seconds move by up to 2× with the machine's state (the same `crash_report` re-measured at
load 7.6 came out 17.4 s against 29.0 s); the **duplication column** is measured inside single runs and is
the number this section is for. `--dist load` hands items to whichever worker is free, so a module's tests
are split and its fixtures rebuilt; `--dist loadfile` keeps one file on one worker and the duplication goes
to zero by construction, with no cache, no lock and no changed test.

**What is worth a cache outside the repo — and what is not.**

* **Real drives' answers: no.** The app already keeps them, keyed the way this question wants and with the
  write discipline a shared folder would need: `laps.facts` keys a record on the lap file's
  `(size, mtime_ns)` and rebuilds a record that does not match, `laps.columns.store_path` is keyed per drive
  and written to a temporary name then `os.replace`d. A second **process** against the same store pays
  20.4 s for the crash drive's report against 42.5 s cold (clean drive: 6.1 s against 10.4 s), but a shared
  writable folder across workers is exactly what `tests/conftest.py`'s guard and the per-worker state root
  exist to forbid, and it does not shrink the 1.19 GB peak RSS the report needs either way. Not built.
* **Synthetic drives: worth it arithmetically, not this release.** `write_session(3 laps, hz=30)` costs 4.71 s
  for 7.5 MB of lap files and copies in **4.1 ms** once built (1,150×). A template cache keyed on the
  `write_session` arguments would take the 25 synthetic fixtures from 70.8 s to under a second — serially
  too, because under `loadfile` that cost is paid once per run exactly as it is serially. It is not in this
  release because it is one changed call in fifteen test files that were all changing in this release, for
  about 15 s of a ~550 s wall. The number is here so the next release can take it cheaply.
* **Page renders (`pages`, `served`): no.** In-memory strings derived from the drive, and several tests
  assert *about* them; a cached render is a render that stops following the app.
* **`test_convert_pages.make_drive` (0.06–0.09 s), `real_drives.drive`/`here` (< 0.05 ms): nothing to
  cache.** `real_drives.own` is the exception at **369 ms a call** (it walks the pool and reads every
  candidate's `session.json`) and 22 call sites; that is a walk worth one memo, not a cache, and it is not
  a worker-count effect at all.

**Two things that must not be read out of this section as its conclusion.**

* **The worker count is set by memory, not by the duplication.** `build_report` on the 25 km crash drive
  peaks at **1.19 GB RSS per process**, and four workers each holding one is ~4.8 GB of a 15.9 GB box with
  no swap. A `-n 4 --dist loadfile` run lost three workers to the kernel ("node down: Not properly
  terminated") with the box at 14.8 GB, the same class of death measured six times before. `-n 2` is what the
  development machine can pay for; on a PC where the driver runs nothing else, `-n auto` is a different question.
* **`--dist loadfile` is not the command, yet.** It removes the duplication and it *stalled twice* on this
  box: both runs lost a worker to the kernel and then stopped dispatching (89 % and 86 % reached, ~20 tests
  never sent to any worker, nothing moving for thirty minutes), while both `--dist load` runs survived the
  same class of death and finished. Two for two is not a diagnosis — a claim or a `.lock` left by a killed
  worker would look exactly like it, and none was left in the surviving state roots. Until that is
  understood the default scheduler stays, at a measured cost of ~9 s of wall at `-n 2`.

## 10. A selection names the same tests under workers

§7 said it was a cost, not an install. This release the driver approved `pytest-xdist` **as a test-only
requirement** and the condition was: *before `-n auto` goes into any command the suite must be
parallel-safe.* This section is the half of that proof that concerns the **selections** — the standing
set, the covering list and the smoke set must name the same tests under workers as serially, and the
same tests must run and answer the same way. (The whole suite's own three runs are §11's business; the
smoke set is what runs in a minute when somebody has touched a fixture.)

### 10.1 One command that proves a selection both ways

```
python tools/rig_set.py --verify-parallel --selection smoke|rig|changed|all [--run] [--parallel-only]
```

It collects the selection serially and with `-n auto --collect-only`, compares the node ids
(multiset and de-duplicated), and with `--run` runs both arms with pytest's own `--junitxml`, compares
`nodeid -> answer` and says which test's answer differed. It prints the core count and the load average
before and after, because every second in this file was taken on a machine five other people were
using. `--parallel-only` runs the workers' arm alone — the serial arm of a ten-minute list is the
expensive half on a loaded machine, and `--measure` is what times that.

`--dist loadfile`, not xdist's default `load`: every number in `rig-set.txt` and
`changed-<version>.txt` is a **file's** seconds, and `load` scatters a module's tests over the workers,
so each worker rebuilds the module fixture the profile charged once and the arithmetic stops describing
the run. The covering list is also, by construction, a list of files.

### 9.2 The covering list (`--changed`, and `tests/changed-<version>.txt`)

`--changed` now ships what it chose: `python tools/rig_set.py --changed REVS --write` writes
`tests/changed-<version>.txt`, because **the rig's install is a zip and has no `.git`** — there
`--changed` can only answer "read the shipped list", which is `--from-file`.

**The budget no longer cuts (v0.3.35).** `changed_plan` used to walk the covering files
cheapest-first and **drop** everything past `--budget-min`: on the v0.3.35 diff that was **32 of 118
files, 1,322 s of tests, never run** — and a covering file that does not run is a test that cannot fail.
Every covering file is shipped now (`dropped` is always empty, `plan["over"]` names how many are past the
warning point), and `-n 4 --dist loadfile` is what makes the run short. A `tools/*.py` module is also
covered now by the name tests reach it by (`test_suite_budget.py` does `sys.path.insert` and
`import rig_set`), so a change to the tool that writes these lists names its own tests.

**One command, and the flags that were wrong (v0.3.35).** The rig's attempt
`--changed --from-file tests/changed-v0.3.34.txt --run` died in argparse (`--changed` wanted a value) and
`--run` only worked with `--verify-parallel`. `--changed` takes an optional revs now, and `--run` with it
runs the list as the two arms and names every test that did not pass:

    python tools/rig_set.py --changed --from-file tests/changed-v0.3.35.txt --run --jobs 4

`--changed` with no revs reads the release's shipped list, so the command needs no `.git`. The file's own
header carries it, and `tests/test_parallel_selection.py` runs the same command end to end on a small
pool. The two paths print the
same file list and the same arithmetic (measured: 75 files, 592 s, from `b889f2b..f2d9f61`), and the
file names the commands below. The command also prints three run lines now, because one is not enough:

```
run:   python -m pytest -q <the files>                                   # serial, the budget's arithmetic
work:  python -m pytest -q -n auto --dist loadfile -m 'not load' <the files>
alone: python -m pytest -q -m load <the files that carry a load test>     # 32 tests, by themselves
```

The `load` tests measure the machine (a page visit's cost, a report's peak memory, a starved arm's own
CPU). Under four workers they answer about the other three, which is exactly the sort of number that
looks like a regression and is not; §7 said so before this release.

Measured on the development machine (2026-12-09, 4 cores **shared with other heavy jobs**, load average 4.57 → 8.03
during the run, `tests/changed-v0.3.34.txt`, 75 files):

| | |
|---|---|
| collected | serial 1,096 — `-n auto` **1,096**, identical, every id once |
| serial, `-m 'not load'` | 1 failed, 1,033 passed, 47 skipped, 2 xfailed — **612.6 s** |
| `-n auto --dist loadfile -m 'not load'` | the same 1 failed, 1,033 passed, 47 skipped, 2 xfailed — **295.3 s** |
| the 13 `load` tests, alone | 13 passed — 18.3 s |
| ran | 1,096 of 1,096; answers that differed: **0** |

The one red is `test_history_cost.py::test_history_cost_grows_with_the_pool_not_with_its_square`,
which fails **both ways** and at the base commit in a pristine checkout — it is this machine's syscall
counts, not the workers, and it is the reason a `-m rig` run will be red here until it is either fixed
or marked `load`. A green `-n auto` run of a selection is not a claim that the selection was green
before it.

Wall: **10:13 serial, 4:55 under workers** (2.08×) plus 18 s for the load tests. On a quiet machine
both arms are faster; on this one the parallel arm ran while two other test suites were running,
which is why it is 2.08× and not the 2.33× §9.4 measured for the standing set thirty minutes later.

### 9.3 The smoke set (`tests/smoke.txt`, `--smoke`)

Eleven files that share something with another worker — the guard, the budget, the contract, the
listener, the live page, the sweep's claim, `ingest`'s lock, the per-lap store, the version key, the
recorder, `make_drive` — and each file's cheapest *measured* test plus one more (a test with no recorded
duration is a test `--durations` never saw, and nine files in ten keep their cheapest two of those).
23 tests, 1.5 s of measured time, written by `python tools/rig_set.py --smoke` and asserted fresh on
every run by `tests/test_parallel_selection.py`.

| | |
|---|---|
| collected | serial 23 — `-n auto` 23 |
| serial | 23 passed — **0.87 s** (1.2 s wall) |
| `-n auto --dist loadfile` | 23 passed — **1.94 s** (2.2 s wall) |
| answers that differed | 0 |

(An earlier run of the same set, at load 8.0, answered 22 passed and 1 skipped both ways — the same
names and the same answers, which is the property being checked.) `-n auto` is **slower** on 23 tests,
and that is the number to keep: xdist's start-up is about a second and this set is one second of work.
The smoke set is a *verification* — its value is the comparison, and it is worth running because it is
a minute, not because it is quick.

### 9.4a The worker count is a call-time choice, and the answers do not move with it

`--jobs N` (`-n N`) is how many workers a run uses; the tool's default is `auto`, and nothing in the
code, the tests or the shipped lists assumes one number. Measured on the 4-core development machine, 2026-12-09, the same
tree and a quiet machine:

| selection | `--jobs 6` | `--jobs 8` |
|---|---|---|
| smoke set, serial vs workers compared | 23/23 names, **0 differing answers** | 23/23, **0 differing answers** |
| standing set (`-m rig`, 400 ids) | **exit 0**, 34.5 s, 648 MB | **exit 0**, 41.0 s, 629 MB |
| covering list (135 files, `--parallel-only`) | 1 972 passed, 58 skipped, 2 xfailed — **8:10** (and 8:14 on the tree before a test-only change) | 1 972 passed, 58 skipped, 2 xfailed — **9:30** |

**One `-n 8` run of this same tree failed exactly one test, and it did not repeat.** The first eight-worker
run answered `1 failed, 1 971 passed, 58 skipped, 2 xfailed` (9:28) and named
`test_k1_ideal.py::test_the_ideal_does_not_grow_with_the_lap_count`; the second, ten minutes later on the
same tree, was clean (9:30). The two budgets that test measures were **not** breached by contention here,
measured rather than assumed: its cold ask is **9.1 s** alone and **20.2 s** under eight CPU hogs (its
limit 120 s), and fifty warm asks under those hogs were median **48.6 ms**, max **75.7 ms** (its limit
200 ms). So the clock is not the suspect, and its other assertions (`calls == []`, `len(stored) == laps`)
are about the stored answer. The message was lost because that run was piped through `tail` — the mistake
`--run` now prevents by printing a red arm's own words and keeping its JUnit file. Until an occurrence is
read, `6` is the count the development machine's evidence supports and the fault is open, named above.

Six is the better wall on **the 4-core development machine** and eight is not faster (8:10 against 9:30); what stops a
higher count here is memory (about 1.5 GB a worker on the heaviest files), not answers. The rig is 8 cores
/ 16 threads / 32 GB, where 4, 6 and 8 are all affordable and the fastest is the rig's own measurement to
make.

### 9.4 The standing set, both ways (the number to compare with 36:26)

The same command on `tests/rig-set.txt` (400 node ids), 2026-12-09, 4 cores, load average 6.17 before
and 7.35 after:

| | |
|---|---|
| collected | serial 400 — `-n auto` 400, identical |
| serial | 348 passed, 50 skipped, 2 xfailed — **145.8 s** |
| `-n auto --dist loadfile` | 348 passed, 50 skipped, 2 xfailed — **62.6 s** |
| ran | 400 of 400; **0** differing answers |

That is the rig's ten-minute set at **2:26 serial / 1:03 under workers** on the development machine. The first attempt
at it was not clean, and the difference is worth reading: `tests/test_store_formats.py` sets
`laps.facts.set_directory`, a **process-global**, from two fixtures of different scopes — the
function-scoped `store` put it back to `None` under the module-scoped `nords`, so the test after it
looked for the container in a directory it was not in. Serially that cost one red; with workers it cost
two, and `test_the_container_is_smaller_than_the_text_it_replaces` was the one **answer the two ways
disagreed about**. Restoring the previous directory instead of `None` (the nesting the two scopes
already imply) makes it 348/348 both ways. A test that mutates a process-global belongs in this
section, not in §6: the fault is invisible until the process runs the file in an order nobody chose.

### 9.5 What is still owed, and by whom

* **The guard's source-mtime window.** `tests/conftest.py` snapshots the app's own sources in
  *every* process, and `tests/test_facts_version.py::test_moving_a_rule_files_date_expires_nothing`
  moves every rule file's mtime and puts it back in a `finally`. Another worker's snapshot can land in
  that window and fail the run at session level with every test green. Per-worker state roots do not
  fix it (the sources belong to the install, not to a worker); the fix is elsewhere — in a worker, compare
  this worker's root and the install's `.cache`/`sessions`, and leave the sources to the controller.
* **`test_history_cost`** is red at the base commit in a pristine checkout, both ways. Either it is
  fixed or it is marked `load`; until then no `-n auto` run is clean, which matters for §10.
* **The whole suite under `-n auto`** is not claimed here: this section proves the *selections*. The
  three consecutive whole-suite runs are the other half, and they are the only thing that can say yes
  to the 36:26 comparison.
* **Windows** is not claimed. Nothing in this section ran on Windows; the spawns the nested runs make
  are plain `subprocess.run` with no flags (a child inherits the console), which is what
  `tests/test_no_window.py`'s table now records for `tests/test_parallel_selection.py`.
# What this release changed, as the tests that cover it - shipped, because the rig has no .git.
# Generated: `python tools/rig_set.py --changed REVS --write`. Do not edit by hand.
#
# 75 test file(s) inside the 10-minute budget, 592 s of
# measured test time; 107 test file(s) cover the diff at all
# (1956 s - the rest is printed as dropped by the command above).
# From: git diff b889f2b..f2d9f61 --name-only, 15 file(s).
# Budget: 10 minutes (`--budget-min`).
#
# Run it both ways and compare what ran and what it answered:
#   python tools/rig_set.py --verify-parallel --selection changed --run
# Or by hand - serially (the number the budget is arithmetic on):
#   python -m pytest -q <the test files below>
# - and under workers, `--dist loadfile` so a file stays in one process (which is what the
# per-file seconds above assume), with the load-marked tests left out and run alone after:
#   python -m pytest -q -n auto --dist loadfile -m 'not load' <the test files below>
#   python -m pytest -q -m load <only the files that carry a load test>

tests/test_recover_empty.py
tests/test_lazy_line.py
tests/test_g38_gears.py
tests/test_g56_windows.py
tests/test_live_page.py
tests/test_win32_audit.py
tests/test_g21_live_map.py
tests/test_g48_jumps.py
tests/test_g48_band_hairpin.py
tests/test_facts_version.py
tests/test_g27_replay_no_gap.py
tests/test_l18_part_lap_best.py
tests/test_g24_wheel_grows.py
tests/test_g18_logo.py
tests/test_l14_page_scripts.py
tests/test_g25_best_lap.py
tests/test_g21_waterfall_motion.py
tests/test_g21_waiting.py
tests/test_g21_report_motion.py
tests/test_g21_linked_cursor.py
tests/test_gap_evidence.py
tests/test_session_end.py
tests/test_g19_page_paths.py
tests/test_damaged_stream.py
tests/test_g21_graphs_motion.py
tests/test_g21_history_logo.py
tests/test_no_window.py
tests/test_g21_motion.py
tests/test_g2b_gain_map.py
tests/test_lap_pauses.py
tests/test_tabs.py
tests/test_g8_leftover.py
tests/test_simhub.py
tests/test_g56_stats.py
tests/test_g35_g36_page_fixes.py
tests/test_g8.py
tests/test_g33_pbcompare.py
tests/test_l16_l17_rig_fixes.py
tests/test_laps_read.py
tests/test_g48_joins_step.py
tests/test_isolation.py
tests/test_page.py
tests/test_l21_streamless.py
tests/test_g54_ideal_deferred.py
tests/test_g10a_session_tab.py
tests/test_speed_budget.py
tests/test_g56_deferral.py
tests/test_g1b_add_track.py
tests/test_what_happened.py
tests/test_record.py
tests/test_f4_crossing_row.py
tests/test_g48_band_counters.py
tests/test_g56_frame_meta.py
tests/test_g21_session_motion.py
tests/test_g33_placement.py
tests/test_frame_cost.py
tests/test_lap_typing.py
tests/test_g54_warm_claim.py
tests/test_second_screen.py
tests/test_manage.py
tests/test_history_cost.py
tests/test_g40b_lines_gain_pb.py
tests/test_g40c_pb_breakdown.py
tests/test_g16b_shown_time.py
tests/test_g43_ideal_no_corners.py
tests/test_g49_g50_sentences.py
tests/test_g54_page_visit.py
tests/test_g15_page_speed.py
tests/test_g40_pb_copy_lap.py
tests/test_g35d_ideal_lap.py
tests/test_page_store.py
tests/test_j4_ideal_cache.py
tests/test_g35_pb_copies.py
tests/test_frame_gap.py
tests/test_page_scripts.py
# The smoke set - the shortest run that says a selection survives `pytest -n auto`.
# Generated: do not edit by hand; `python tools/rig_set.py --smoke` rewrites it.
#
# 23 tests from 11 files, 1.5 s on this machine's scale,
# against 90 s. Every file here shares something with another worker (a claim,
# a lock, a port, a session folder, a store, the run's own root) - SMOKE_FILES in
# tools/rig_set.py says what each one would notice.
#
# Run it both ways, and compare what ran and what it answered:
#   python tools/rig_set.py --verify-parallel --selection smoke --run
# `tests/test_parallel_selection.py` asserts the same two properties on every suite run.

tests/test_contract_v1.py::test_check_columns_accepts_the_canonical_order
tests/test_contract_v1.py::test_check_columns_rejects_extra_and_missing
tests/test_convert_pages.py::test_a_page_whose_sentences_are_equal_and_whose_data_is_not_is_a_difference
tests/test_convert_pages.py::test_an_empty_folder_is_empty_not_a_failure
tests/test_folder_lock.py::test_a_child_of_this_file_prints_utf8_whatever_the_console_says
tests/test_folder_lock.py::test_a_dead_holders_carrier_is_taken_over
tests/test_g20_recording_stream.py::test_ending_nothing_arms_nothing
tests/test_g20_recording_stream.py::test_the_game_is_matched_by_its_own_executable_name
tests/test_g54_warm_claim.py::test_a_dead_workers_claim_is_taken_over
tests/test_g54_warm_claim.py::test_a_drive_with_no_lap_is_not_a_drive_the_sweep_owes
tests/test_isolation.py::test_a_new_drive_folder_is_reported_and_not_a_change
tests/test_isolation.py::test_a_store_for_a_lap_beside_the_app_goes_back_to_the_lap_when_no_root_is_named
tests/test_isolation.py::test_the_run_has_not_written_into_the_apps_own_files
tests/test_live_page.py::test_a_held_wake_lock_shows_nothing_at_all
tests/test_live_page.py::test_a_hidden_page_asks_for_the_lock_again_when_it_is_visible
tests/test_facts_version.py::test_history_says_how_far_the_redo_is
tests/test_facts_version.py::test_moving_a_rule_files_date_expires_nothing
tests/test_page_store.py::test_a_deleted_lap_takes_its_scan_with_it
tests/test_page_store.py::test_the_stored_scan_is_the_scan_the_file_gives
tests/test_second_screen.py::test_a_build_that_cannot_produce_a_line_says_so_and_does_not_retry_every_poll
tests/test_second_screen.py::test_a_certificate_that_will_not_load_leaves_a_listener_that_works
tests/test_suite_budget.py::test_a_parametrised_id_with_a_bracket_is_matched_exactly
tests/test_suite_budget.py::test_every_item_s_acceptance_test_is_in_the_standing_set
    # v0.3.34: the selection proofs. Both spawns are plain `run` with no flags - `git diff` to read
    # the shipped list's revs, and the two pytest arms through `tools/rig_set.py`'s own `run_pytest`
    # (the call `--measure` makes from a console) - so the child inherits this console and no window
    # is created. A file that starts pytest has to be in this table like any other spawner: it is how
    # a nested run under `-n auto` stays visible instead of becoming a window question nobody judged.
    "tests/test_parallel_selection.py": "plain `run`, no flags: `git diff` for the shipped list's "
                                        "revs, and two pytest arms through `tools/rig_set.py`",
    "tests/test_memprobe.py": "plain `run`, no flags: the same, through `tests/memprobe.py`",
    "tests/test_names.py": "plain `run`, no flags: one child per name question",
"""The covering list and the smoke set under workers: the same names, run the same way.

**The release's question, and why a selection is the thing that can go wrong.** `pytest -n auto` does
not change what a test *asserts*; it changes which process runs it and what else is running in that
process. Two of this tree's lists are selections - `tests/rig-set.txt` (the rig's ten minutes) and
`tests/changed-<version>.txt` (what a release's diff can break, written by
`python tools/rig_set.py --changed REVS --write`) - and a third is this release's: `tests/smoke.txt`,
the shortest run that says a selection survives workers. A selection that *names* one list and, under
`-n auto`, runs another is the failure mode nobody sees: the run is green, the count is plausible, and
the four tests that would have caught the regression were the ones no worker got.

So this file asserts three things about the lists, each on the real files and each cheap enough to run
on every suite run:

* **the list is what the measurements select** - `tests/smoke.txt` is `select_smoke`'s answer, so a
  hand edit (or a profile that moved under it) fails here with the one command that rewrites it;
* **the names are the same both ways** - `--collect-only` serially and with `-n 2` answer the same
  node ids, every id once, for the smoke set and for the shipped covering list;
* **the answers are the same both ways** - the smoke set is *run* twice with `--junitxml` (pytest's
  own writer, no plugin), once serially and once under two workers, and every test's answer is
  compared by node id. The load-marked tests are the one exception, and it is not a loophole: they
  measure the machine, so the two compared arms are `-m 'not load'` on both sides, they run alone once
  beside the comparison, and `test_the_parallel_command_leaves_the_load_tests_out` asserts that the
  command this release documents leaves them out.

**What this file does not assert, and why not the exit code.** In a worker, `tests/conftest.py`'s
session guard can be about *another* worker's write: it snapshots the install's sources before
collection and compares at session finish, and two tests in this suite move a rule file's mtime and
put it back (a `finally`, sub-millisecond) to prove a fingerprint - so a nested run that happens to
span that window can fail *at session level* with every test green. That fault is v0.3.34's (one
state root per worker, the guard comparing this worker's root) and not this file's: what is asserted
here is what the *tests* answered, by name, which is the property a selection can break. The full
command (`python tools/rig_set.py --verify-parallel --selection smoke --run`) does print the exit
codes, and `tests/RIG-SET.md` records the run where they were 0.

**The recursion rule.** A test that starts pytest must not be in a selection that starts pytest: the
nested run would collect this file and start another, for ever. `SMOKE_FILES` in `tools/rig_set.py`
does not name this file, and the last test here is the assertion that it stays that way.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import rig_set  # noqa: E402  (the subject: the tool's own selection, collection and comparison)

#: `pytest-xdist` is a *test* requirement (`requirements-dev.txt`), so a checkout that has not
#: installed it still runs the suite: the three proofs that need two worker processes skip, with the
#: command that installs it, and the two that read the lists run everywhere.
HAS_XDIST = importlib.util.find_spec("xdist") is not None
needs_xdist = pytest.mark.skipif(
    not HAS_XDIST, reason="pytest-xdist is not installed (pip install -r requirements-dev.txt): "
                          "the two-worker half of this file cannot run")


def _entries(path: Path) -> list[str]:
    """One of the release's selection files, without its arithmetic."""
    return rig_set.read_list(path)


# --------------------------------------------------------------------------------- the lists
def test_the_smoke_set_is_what_the_measurements_select(profile: dict) -> None:
    """`tests/smoke.txt` is generated: a hand edit, or a profile that moved, must fail here.

    The same rule `tests/test_suite_budget.py` applies to `tests/rig-set.txt`, for the same reason: a
    selection that is edited by hand is a selection whose arithmetic nobody re-ran, and the smoke set's
    whole claim is that it is the *hazard files'* cheapest real tests, chosen from the duration
    profile. The failure message is the command that rewrites it.
    """
    written = _entries(rig_set.SMOKE)
    assert written, ("tests/smoke.txt is empty or missing: run `python tools/rig_set.py --smoke` - "
                     "it writes the set from tests/rig-set-durations.json")
    fresh = rig_set.select_smoke(profile)
    assert written == fresh, (
        f"tests/smoke.txt is not what the measurements select: {len(set(written) ^ set(fresh))} "
        f"difference(s), {sorted(set(written) ^ set(fresh))[:6]}. Run `python tools/rig_set.py "
        f"--smoke` - the set is generated from tests/rig-set-durations.json, never edited by hand.")
    #: and the set is not a set of nothing: every hazard file it names contributes a test, and the
    #: guard is in it by name - a smoke set that lost the file that says "this run wrote nothing of
    #: the driver's" would be green for the reason it exists.
    files = {name.split("::", 1)[0] for name in written}
    absent = [pattern for pattern, _why in rig_set.SMOKE_FILES if pattern not in files]
    assert not absent, (f"these hazard files have no test in tests/smoke.txt: {absent} - a file "
                        f"nothing runs is a file whose sharing nobody checks")
    assert set(rig_set.SMOKE_MUST) <= set(written), (
        f"the smoke set lost a must-have: {sorted(set(rig_set.SMOKE_MUST) - set(written))}")


def test_the_covering_list_is_shipped_and_is_what_the_diff_names() -> None:
    """`tests/changed-<version>.txt` is the list `--changed` chose, shipped for a rig with no `.git`.

    The shipped file is what the rig runs, and its header names the diff it came from. Two assertions,
    and they are the two ways such a file rots: a path in it that no longer exists (a test renamed
    after the release), and a file that no longer agrees with the command that wrote it. The second is
    checked only where git can answer, because a zip install is exactly the case the file exists for.
    """
    shipped = rig_set.latest_changed_file()
    assert shipped is not None, (
        "no tests/changed-<version>.txt is shipped: the rig has no .git, so `--changed` cannot answer "
        "there and the release's covering list is a command nobody can run. Run `python "
        "tools/rig_set.py --changed <last-release>..HEAD --write` before the release.")
    kept = _entries(shipped)
    assert kept, f"{shipped.name} names no test file"
    gone = [name for name in kept if not (REPO / name).is_file()]
    assert not gone, (
        f"{shipped.name} names {len(gone)} test file(s) this tree no longer has: {gone[:6]} - the "
        f"list is generated, so re-run `python tools/rig_set.py --changed <revs> --write`")
    text = shipped.read_text(encoding="utf-8")
    found = re.search(r"^# From: git diff (\S+) --name-only", text, re.MULTILINE)
    budget = re.search(r"^# Budget: ([0-9.]+) minutes", text, re.MULTILINE)
    if not found or not (REPO / ".git").exists():
        pytest.skip("this copy cannot re-run the diff the list was written from (no .git, no header)")
    revs = found.group(1)
    #: both ends of `A..B` have to be in this checkout, or `git diff` answers "unknown revision" and
    #: the comparison would be against a list built from nothing
    for rev in filter(None, revs.split("..")):
        known = subprocess.run(["git", "rev-parse", "--verify", f"{rev}^{{commit}}"], cwd=str(REPO),
                               capture_output=True, text=True, encoding="utf-8")
        if known.returncode != 0:
            pytest.skip(f"{rev} is not in this checkout's history (a shallow clone or a zip install)")
    plan = rig_set.changed_plan(rig_set.changed_diff(revs) or [],
                                budget_min=float(budget.group(1)) if budget else 10.0)
    assert sorted(plan["kept"]) == sorted(kept), (
        f"{shipped.name} and `--changed {revs}` disagree: {len(set(plan['kept']) ^ set(kept))} "
        f"file(s) differ, {sorted(set(plan['kept']) ^ set(kept))[:6]} - the shipped list is what the "
        f"rig runs, so the two must be the same list")


def test_the_parallel_command_leaves_the_load_tests_out(capsys) -> None:
    """The `load` tests measure the machine, so the `-n auto` line must not carry them.

    `tests/RIG-SET.md` §7 said it before this release - *"the answer is `-n auto -m 'not load'`"* - and
    a covering list that hands twenty-five files to `-n auto` hands `test_g54_page_visit.py`'s page
    timings to four workers as well. This asserts the printed command says `not load`, that the line
    after it names the files that carry a load test, and that the smoke set needs no such exception
    (it is the arm this file runs twice).
    """
    shipped = rig_set.latest_changed_file()
    if shipped is None:
        pytest.skip("no tests/changed-<version>.txt to print")
    alone = rig_set.load_tests_in(_entries(shipped))
    assert alone, ("the shipped covering list carries no load-marked test: then this assertion is "
                   "vacuous and the exclusion should be deleted, not kept")
    assert not rig_set.load_tests_in(_entries(rig_set.SMOKE)), (
        "the smoke set carries a load-marked test: it is run under two workers here, and a test that "
        "measures the machine cannot be compared between a quiet run and a loaded one")
    answer = rig_set.changed_tests(from_file=shipped)
    assert answer == 0, f"`--changed --from-file` answered {answer}"
    printed = capsys.readouterr().out
    assert "-n auto --dist loadfile -m 'not load'" in printed, (
        "the parallel command does not leave the load tests out; printed:\n" + printed)
    carriers = {name.split("::", 1)[0] for name in alone}
    assert f"python -m pytest -q -m load {' '.join(sorted(carriers))}" in printed, (
        f"the `alone:` line does not name the {len(alone)} load test(s)' own file(s) {carriers}; "
        f"printed:\n" + printed)


def test_no_selection_that_runs_pytest_contains_this_file() -> None:
    """The recursion rule, by name: this file may not be in a list that this file starts pytest on."""
    me = "tests/" + Path(__file__).name
    for path in (rig_set.SMOKE, *(REPO / "tests").glob("changed-*.txt")):
        assert me not in _entries(path), (
            f"{path.name} contains {me}, and this file starts pytest on that list: a nested run would "
            f"collect this file and start another, without end")


# ------------------------------------------------------------------------------ the two workers
@needs_xdist
def test_the_smoke_set_names_the_same_tests_serially_and_with_workers() -> None:
    """`--collect-only` both ways: the same node ids, every id once - the selection's own premise.

    Two workers and not `auto`, because this is a *test* and the machine is shared: what has to be
    proved is that a worker process can be told a selection and answer with the same one, and two of
    them is the smallest number for which "another worker" means anything.
    """
    paths = _entries(rig_set.SMOKE)
    code_s, names_s, tail_s = rig_set.collected_by(paths)
    code_p, names_p, tail_p = rig_set.collected_by(paths, jobs="2")
    assert code_s == 0 and code_p == 0, (
        f"collection answered {code_s} serially and {code_p} with -n 2: {tail_s!r} / {tail_p!r}")
    assert len(names_s) == len(set(names_s)), (
        f"the serial collection names {len(names_s) - len(set(names_s))} id(s) twice: a duplicate "
        f"node id runs twice serially and once in a dictionary - and this comparison is a dictionary")
    assert names_s == names_p, (
        f"the smoke set collects {len(names_s)} tests serially and {len(names_p)} with -n 2: only "
        f"serially {sorted(set(names_s) - set(names_p))[:6]}, only with -n "
        f"{sorted(set(names_p) - set(names_s))[:6]}")
    assert len(names_s) == len(paths), (
        f"{len(paths)} node id(s) are written in tests/smoke.txt and {len(names_s)} collect: the "
        f"difference is a test that was renamed - run `python tools/rig_set.py --smoke`")


@needs_xdist
def test_the_smoke_set_runs_the_same_way_serially_and_with_workers() -> None:
    """The smoke set *run* twice, compared by node id and by answer: the property a worker can break.

    `--junitxml` is pytest's own writer, so the comparison costs no dependency: each arm writes what
    ran and what it answered, and `rig_set.junit_answers` turns both into `nodeid -> answer`. The
    answers compared are `passed`, `skipped` and `xfailed`; anything else in either arm is printed by
    name, because "both arms failed the same test" is agreement about a red test and not a pass.
    """
    paths = _entries(rig_set.SMOKE)
    code_s, answers_s, wall_s, tail_s = rig_set.run_with_answers(paths)
    code_p, answers_p, wall_p, tail_p = rig_set.run_with_answers(paths, jobs="2")
    assert answers_s, f"the serial arm wrote no JUnit results: {tail_s!r}"
    missing = sorted(set(answers_s) - set(answers_p))
    extra = sorted(set(answers_p) - set(answers_s))
    differing = [(name, answers_s[name], answers_p[name]) for name in sorted(answers_s)
                 if name in answers_p and answers_s[name] != answers_p[name]]
    assert not missing, f"these tests ran serially and not under two workers: {missing[:6]}"
    assert not extra, f"these tests ran under two workers and not serially: {extra[:6]}"
    assert not differing, (
        f"{len(differing)} test(s) answered differently under two workers: "
        f"{[(name, was, now) for name, was, now in differing[:6]]}")
    red = {name: answer for name, answer in answers_p.items()
           if answer not in ("passed", "skipped", "xfailed")}
    assert not red, (
        f"{len(red)} test(s) of the smoke set did not pass under two workers: "
        f"{sorted(red.items())[:6]} - the arms' terminal lines were {tail_s!r} / {tail_p!r}")
    #: the exit code is *not* asserted (see this file's docstring): in a worker the session-level
    #: guard can be about another worker's write, which is a fault in `tests/conftest.py` and not a
    #: property of the selection. The per-test answers above are what a selection can break.
    print(f"\n[parallel] the smoke set: {len(answers_s)} tests, serial {wall_s:.1f} s, "
          f"-n 2 {wall_p:.1f} s, same names and same answers")


@needs_xdist
def test_the_covering_list_collects_the_same_tests_serially_and_with_workers() -> None:
    """The shipped covering list, collected both ways: the rig's list must not be a shorter list.

    Collection only, on purpose: the *run* of a ten-minute covering list is the command in
    `tests/RIG-SET.md` (`--verify-parallel --selection changed --run`), not something every suite run
    should pay for. What is cheap and what cannot rot is the mapping: 75 files in, the same node ids
    out, in both modes.
    """
    shipped = rig_set.latest_changed_file()
    if shipped is None:
        pytest.skip("no tests/changed-<version>.txt to collect")
    paths = _entries(shipped)
    code_s, names_s, tail_s = rig_set.collected_by(paths)
    code_p, names_p, tail_p = rig_set.collected_by(paths, jobs="2")
    assert code_s == 0 and code_p == 0, (
        f"collecting the shipped list answered {code_s} serially and {code_p} with -n 2: "
        f"{tail_s!r} / {tail_p!r}")
    assert names_s == names_p, (
        f"{shipped.name} collects {len(names_s)} tests serially and {len(names_p)} with -n 2: only "
        f"serially {sorted(set(names_s) - set(names_p))[:6]}, only with -n "
        f"{sorted(set(names_p) - set(names_s))[:6]}")
    print(f"\n[parallel] the covering list: {len(paths)} file(s), {len(names_s)} tests, "
          f"the same {len(names_p)} under two workers")


@pytest.fixture(scope="module")
def profile() -> dict:
    """The recorded durations - the input `select_smoke` and `--changed` both read."""
    return rig_set.load_profile()
#: `laps.facts.set_directory` is a **process-global**, and both fixtures in this file set it: `store`
#: is per test, `nords` is per module. A function-scoped fixture that put the global back to `None`
#: therefore took the module-scoped one's directory away with it - the test after it asked
#: `of_folder(NORDS, build=False)` in a directory the container was not in, and got `None`.
#:
#: That is a real `-n auto` fault and it was measured here (v0.3.34): the file alone passes 12/12 in
#: every mode; in the standing set it answers `1 failed` serially and `2 failed` under
#: `-n 4 --dist loadfile` - `test_the_container_is_smaller_than_the_text_it_replaces` is the one answer
#: the two ways disagreed about. Restoring what was there instead of `None` is the nesting rule the two
#: scopes already imply, and it makes the file order-independent in both modes.


    previous = facts.directory()
    facts.set_directory(previous)
    previous = facts.directory()
    facts.set_directory(previous)
**Three selections, and the same three questions of each** (v0.3.34). The standing set
(`tests/rig-set.txt`, `--select`), the covering list (`--changed`, shipped as
`tests/changed-<version>.txt` because the rig has no `.git`) and the smoke set (`tests/smoke.txt`,
`--smoke`: the eleven files that share something with another worker, one minute). A selection is only
worth its arithmetic if `pytest -n auto` runs the same tests it names - so `--verify-parallel` collects
a selection serially and under workers and compares the node ids, and with `--run` runs both arms with
`--junitxml` and compares each test's answer. `tests/RIG-SET.md` §9 has the measured numbers.

**What it does not do.** It does not run anything unless asked (`--measure`, `--verify-parallel
--run`), it does not install anything, and it does not decide what the app does - the set is a test
selection and nothing else.
import shutil
import tempfile
    #: **A nested run is a new session, so it must not inherit the outer one's worker identity**
    #: (v0.3.34). `run_pytest` is called from `--measure` on a console *and* from a test that
    #: proves a selection under workers; in the second case the environment has `PYTEST_XDIST_WORKER`
    #: set, and a nested controller that keeps it looks like worker `gw0` of the outer session - which
    #: would give the controller and its own `gw0` the same per-worker state root (the per-worker rule) and make
    #: two nested workers share one store. The variable is this session's, not the child's.
    env = {name: value for name, value in os.environ.items() if not name.startswith("PYTEST_XDIST")}
    completed = subprocess.run([sys.executable, "-m", "pytest", *args], cwd=str(cwd), env=env,
# --------------------------------------------------------------------------------------------------
# the lists on disk: `rig-set.txt`, `smoke.txt` and `changed-<version>.txt` are one format
# --------------------------------------------------------------------------------------------------

def read_list(path: Path) -> list[str]:
    """A selection as it is written down: one node id a line, `#` comments and blanks ignored."""
    if not path.exists():
        return []
    kept = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            kept.append(line)
    return kept


def write_list(entries: list[str], path: Path, header: list[str]) -> None:
    """Write a selection with its own arithmetic at the top, so a reader sees the numbers, not a list."""
    path.write_text("\n".join([*header, "", *entries]) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------------------------------
# smoke: the shortest run that says the *selection* survives workers
# --------------------------------------------------------------------------------------------------

#: The files whose tests would notice a resource two workers share, and what each one would notice.
#: This is the smoke set's whole criterion, and it is a list of *files* rather than of node ids because
#: a file is the unit a reader can check by hand: `pytest -n auto tests/test_folder_lock.py` either
#: hangs, fails or does not, and the reason is the same for every test in it.
#:
#: Order is priority: the guard and the budget are taken first, then the two listeners, then the two
#: claim/lock files, then the stores and the recorder. `--smoke` walks them in this order and takes
#: each file's cheapest tests, so a file added at the end cannot squeeze the guard out.
SMOKE_FILES = (
    ("tests/test_isolation.py", "the guard: a run may not write into the app's own files"),
    ("tests/test_suite_budget.py", "the budget, and the collection hook that applies the markers"),
    ("tests/test_contract_v1.py", "the contract every page and the API promise"),
    ("tests/test_second_screen.py", "the listener: one per process, a port asked for per bind"),
    ("tests/test_live_page.py", "the live page the listener serves"),
    ("tests/test_g54_warm_claim.py", "the sweep's claim, and the page mark beside it"),
    ("tests/test_folder_lock.py", "ingest's `.lock`/`.inprogress` in a session folder"),
    ("tests/test_page_store.py", "the per-lap store, built on the first read"),
    ("tests/test_facts_version.py", "the rule version a stored answer is keyed by"),
    ("tests/test_g20_recording_stream.py", "the recorder writing a stream into a session folder"),
    ("tests/test_convert_pages.py", "`make_drive`: a real drive copied per test"),
)

#: How many of a file's cheapest tests the smoke set takes. Two, not one: a file's first worker gets a
#: test, and a shared resource usually shows on the *second* user of it (a claim already held, a store
#: already built) - one test per file would be a set that cannot see the fault it exists for.
SMOKE_PER_FILE = 2

#: The ceiling. Twelve files at two tests is twenty-two; the cap is what a file that grows cheap tests
#: cannot use to turn a smoke run into a suite run.
SMOKE_MAX = 40

#: What the smoke set may cost on the profile's own machine, measured. It is a *selection* check, not
#: a coverage one: half a minute here is about a minute and a half on the rig, and the run that follows
#: spends two of those (once serially, once under workers).
SMOKE_BUDGET_S = 90.0

SMOKE = TESTS / "smoke.txt"                        # the smoke set: one nodeid a line

#: Named, not chosen: the guard is the test that says a run wrote nothing of the driver's, and a smoke
#: set without it is a smoke set that cannot fail for the reason it exists.
SMOKE_MUST = ("tests/test_isolation.py::test_the_run_has_not_written_into_the_apps_own_files",)


def select_smoke(profile: dict, *, budget_s: float = SMOKE_BUDGET_S, per_file: int = SMOKE_PER_FILE,
                 max_tests: int = SMOKE_MAX, platform: str | None = None) -> list[str]:
    """The smoke set: each hazard file's cheapest few tests, inside `budget_s`, guard first.

    **Why not `select` with a smaller budget.** `select` walks one test per file per pass, which is
    right for 400 tests over 143 files and wrong here: the smoke set names *eleven* files on purpose,
    and a release-robin walk of eleven files takes the same eleven cheapest tests either way - what it
    cannot express is that `test_second_screen.py` should get two and that the file that answers
    "did this run write into the driver's files" gets one of them by name.

    **Why the cheapest *measured* test first, and then the cheapest.** `--durations` hides every test
    under 5 ms, so a test with no recorded seconds is charged `FLOOR_S` by `costs` and a file's two
    cheapest are, in nine files of ten, two tests that do nothing but call a pure function. The first
    test taken per file is therefore the cheapest one the *measurement saw*, which is a test with real
    work behind it (a store built, a claim taken, a folder locked), and the second is the cheapest
    still unchosen - so a file contributes one test that does the thing and one that does anything.
    """
    costs_here = costs(profile, platform)
    timed = {f"{file}::{test}" for file, tests in profile.get("seconds", {}).items()
             for test in tests}
    chosen: list[str] = []
    spent = 0.0
    for name in SMOKE_MUST:                                         # the guard, whatever it costs
        if name in costs_here:
            chosen.append(name)
            spent += costs_here[name]
    for pattern, _why in SMOKE_FILES:
        mine = sorted((value, name) for name, value in costs_here.items()
                      if name.split("::", 1)[0] == pattern and name not in chosen)
        doing = [(value, name) for value, name in mine if name in timed]
        order = doing[:1] + [pair for pair in mine if pair not in doing[:1]]
        taken = 0
        for value, name in order:
            if taken >= per_file or len(chosen) >= max_tests:
                break
            if name in chosen or spent + value > budget_s:
                continue
            chosen.append(name)
            spent += value
            taken += 1
    #: the file order above is the reading order; a run's own order (the profile's, i.e. pytest's
    #: collection order) is what makes two runs comparable, and `verify_parallel` compares *sets*.
    order = {name: index for index, name in enumerate(nodeids(profile))}
    return sorted(chosen, key=lambda name: (order.get(name, 1 << 30), name))


def write_smoke(chosen: list[str], profile: dict, *, budget_s: float = SMOKE_BUDGET_S,
                path: Path = SMOKE) -> None:
    """Write `tests/smoke.txt` with the arithmetic that justifies it."""
    spent = total_of(chosen, profile)
    write_list(chosen, path, [
        "# The smoke set - the shortest run that says a selection survives `pytest -n auto`.",
        "# Generated: do not edit by hand; `python tools/rig_set.py --smoke` rewrites it.",
        "#",
        f"# {len(chosen)} tests from {len(SMOKE_FILES)} files, {spent:.1f} s on this machine's scale,",
        f"# against {budget_s:.0f} s. Every file here shares something with another worker (a claim,",
        "# a lock, a port, a session folder, a store, the run's own root) - SMOKE_FILES in",
        "# tools/rig_set.py says what each one would notice.",
        "#",
        "# Run it both ways, and compare what ran and what it answered:",
        "#   python tools/rig_set.py --verify-parallel --selection smoke --run",
        "# `tests/test_parallel_selection.py` asserts the same two properties on every suite run.",
    ])


def changed_diff(revs: str) -> list[str] | None:
    """The files `git diff --name-only REVS` names, or `None` when git cannot answer.
    `None` and not `[]`: an install that arrives as a zip has no `.git`, and "no file changed" and
    "the history is not here" are different answers - the first is a selection of nothing, the second
    is what `tests/changed-<version>.txt` exists for. The caller prints which one it got.
        return None
    return [line.strip() for line in listed.stdout.splitlines() if line.strip()]


def changed_plan(changed: list[str], *, budget_min: float = 10.0) -> dict:
    """The covering files for a diff, cheapest first, inside `budget_min` - as data, not as print.

    Split out of `changed_tests` (v0.3.34) because three callers need the *same* answer: the
    command line prints it, `--write` ships it as `tests/changed-<version>.txt`, and
    `--verify-parallel --selection changed` runs the shipped file both serially and under workers. A
    second implementation of "which tests cover this diff" is how the printed list and the shipped
    list would come to disagree - which is the one thing this release is asked to prove they do not.
    """
    return {"changed": changed, "covering": covering, "per_file": per_file, "kept": kept,
            "spent": spent, "dropped": dropped, "covering_tests": sorted(chosen),
            "budget_min": budget_min, "total": sum(per_file.get(hit, 0.0) for hit in chosen)}


def load_tests_in(files: list[str]) -> list[str]:
    """The `load`-marked tests inside a selection of files - the ones a worker may not share a machine.

    They measure the machine (a page's visit cost, a report's peak memory, a starved arm's own CPU),
    so their numbers are the machine's load and not the app's. Under `-n auto` on four cores they run
    beside three other workers and answer about *those*; `-m load` on a quiet PC is the run that
    answers the question, and `tests/RIG-SET.md` §7 already said so before this release.
    """
    profile = load_profile()
    policy = read_markers()
    return [name for name in nodeids(profile)
            if name.split("::", 1)[0] in set(files) and "load" in marked(name, policy)]


def changed_version() -> str:
    """The release's version: the last commit's own subject (`v0.3.34 part four: ...`), else the changelog.

    Why the commit and not the changelog: the changelog's top section is written at the *release*, so
    during the release it still names the version before this one (0.3.33 while the commits say 0.3.34),
    and a shipped file named after the wrong release is a file nobody can tell from last release's. The
    commit subject is the only thing in the tree that knows which release it is before the release does.
    """
    named = subprocess.run(["git", "log", "-1", "--format=%s"], cwd=str(REPO), capture_output=True,
                           text=True, encoding="utf-8")
    if named.returncode == 0:
        found = re.search(r"\bv?([0-9]+\.[0-9]+\.[0-9]+)\b", named.stdout)
        if found:
            return "v" + found.group(1)
    changelog = REPO / "CHANGELOG.md"
    if changelog.is_file():
        for line in changelog.read_text(encoding="utf-8", errors="replace").splitlines():
            found = re.match(r"^##\s+v?([0-9]+(?:\.[0-9]+)+)", line.strip())
            if found:
                return "v" + found.group(1)
    return "v0"


def changed_file_for(version: str) -> Path:
    """Where a release's covering list is shipped: `tests/changed-<version>.txt`."""
    return TESTS / f"changed-{version}.txt"


def write_changed(plan: dict, *, version: str, revs: str, path: Path | None = None) -> Path:
    """Ship a release's covering list, so the rig can run it from a zip with no history in it.

    This is the file `--from-file` reads and `--verify-parallel --selection changed` runs. Its header
    carries the diff and the arithmetic so a reader can tell a list chosen from *this* release's diff
    from one that was carried over, and it names the one command that runs it both ways, so the file
    is the whole answer - not a list with the commands written somewhere else.

    The commands are named and not spelled out, because a `pytest -q <75 paths>` line inside a comment
    is 6 kB of the file and cannot be edited when one file drops out of the budget; the list below it
    *is* the argument, one path a line, and `read_list` reads it.
    """
    path = changed_file_for(version) if path is None else path
    write_list(plan["kept"], path, [
        "# What this release changed, as the tests that cover it - shipped, because the rig has no .git.",
        "# Generated: `python tools/rig_set.py --changed REVS --write`. Do not edit by hand.",
        "#",
        f"# {len(plan['kept'])} test file(s) inside the 10-minute budget, {plan['spent']:.0f} s of",
        f"# measured test time; {len(plan['covering_tests'])} test file(s) cover the diff at all",
        f"# ({plan['total']:.0f} s - the rest is printed as dropped by the command above).",
        f"# From: git diff {revs} --name-only, {len(plan['changed'])} file(s).",
        f"# Budget: {plan.get('budget_min', 10.0):g} minutes (`--budget-min`).",
        "#",
        "# Run it both ways and compare what ran and what it answered:",
        "#   python tools/rig_set.py --verify-parallel --selection changed --run",
        "# Or by hand - serially (the number the budget is arithmetic on):",
        "#   python -m pytest -q <the test files below>",
        "# - and under workers, `--dist loadfile` so a file stays in one process (which is what the",
        "# per-file seconds above assume), with the load-marked tests left out and run alone after:",
        "#   python -m pytest -q -n auto --dist loadfile -m 'not load' <the test files below>",
        "#   python -m pytest -q -m load <only the files that carry a load test>",
    ])
    return path


def latest_changed_file() -> Path | None:
    """The newest `tests/changed-*.txt`, or `None` when no release has shipped one."""
    found = sorted(TESTS.glob("changed-*.txt"), key=lambda path: (path.stat().st_mtime_ns, path.name))
    return found[-1] if found else None


def changed_tests(revs: str | None = None, *, budget_min: float = 10.0, write: bool = False,
                  version: str | None = None, from_file: Path | None = None) -> int:
    """Print the test files covering a diff, with their numbers, inside a time budget.

    The specification's (b): *"a command that takes the release's changed files (`git diff
    <last-release>..HEAD --name-only`) and names the tests covering them, so the rig runs those plus
    the rig set."* Two tiers, because a module is reached two ways in this tree:

    * **the module** - the test files whose imports name it (`imports_of`), which is the precise half;
    * **the name** - test files that share a word with the changed file's name (`laps/facts.py` ->
      `test_k1_facts.py`), because half this suite is named after what it is about and not after what
      it imports.

    And a **time budget** (`--budget-min`, ten minutes by default), because an answer that says "run
    twenty-seven minutes of tests" is not an answer the rig's evening accepts: the files are taken
    cheapest first, and whatever does not fit is printed as *dropped*, by name, with its seconds. That
    is deliberately the same trade the standing set makes - breadth under a clock, and the reader told
    what was left out.

    **The selection is a list of files, and the list is what both runs name** (v0.3.34): the
    `run:` line is the serial command the budget's arithmetic is about, the `work:` line is the same
    file list under `-n auto --dist loadfile` with `-m 'not load'` left out, and the `alone:` line is
    those load-marked tests on their own. Three lines and not one, because the load tests measure the
    machine: a `-n auto` run that includes them reports the workers' load as the app's cost.

    **`--write` ships it** as `tests/changed-<version>.txt` and `--from-file` reads a shipped one, for
    the rig, whose install has no `.git` for `git diff` to answer from. The shipped file and this
    command name the same tests, file for file: `--verify-parallel --selection changed` collects both
    ways and says so.

    The standing set is named at the end: the answer is always both.
    """
    if from_file is not None:
        #: a path on the command line is relative to where the command was typed; the documented
        #: spelling is `tests/changed-v0.3.34.txt` from the repo root, and this accepts the other one
        from_file = from_file if from_file.is_absolute() else (REPO / from_file)
        kept = read_list(from_file)
        print(f"[rig-set] the covering list as shipped in {from_file.relative_to(REPO)}: "
              f"{len(kept)} test file(s)")
        #: the arithmetic of a shipped list is the *profile's* seconds for the files it names, so the
        #: two ways of asking (`--changed`, which chose them, and `--from-file`, which reads them) print
        #: the same number - a shipped list whose budget nobody can re-add is a list nobody can check.
        per_file: dict[str, float] = {}
        for node, value in costs(load_profile()).items():
            per_file[node.split("::", 1)[0]] = per_file.get(node.split("::", 1)[0], 0.0) + value
        plan = {"changed": [], "covering": {name: {} for name in kept}, "per_file": per_file,
                "kept": kept, "dropped": [], "covering_tests": kept, "budget_min": 10.0,
                "spent": sum(per_file.get(name, 0.0) for name in kept),
                "total": sum(per_file.get(name, 0.0) for name in kept)}
        print(f"[rig-set] shipped: {len(kept)} test file(s), {plan['spent']:.0f} s of measured test "
              f"time on this machine's scale")
    else:
        changed = changed_diff(revs or "")
        if changed is None:
            shipped = latest_changed_file()
            print(f"[rig-set] this install cannot answer `git diff {revs}` - run the release's shipped "
                  f"list instead: `--from-file {shipped.relative_to(REPO) if shipped else 'tests/changed-vX.Y.Z.txt'}`"
                  f", or `python tools/rig_set.py --changed REVS` in a checkout that has the history")
            return 2
        plan = changed_plan(changed, budget_min=budget_min)
        for name, hits in plan["covering"].items():
            listed_hits = sorted(hits.items())
            shown = ", ".join(f"{Path(hit).name} ({why})" for hit, why in listed_hits[:8])
            more = f", ... and {len(listed_hits) - 8} more" if len(listed_hits) > 8 else ""
            print(f"  {name} -> {shown or 'no test imports it or is named after it'}{more}")
        print(f"\ncovering: {len(plan['covering_tests'])} test file(s), {plan['total']:.0f} s "
              f"of measured test time here; {len(plan['kept'])} inside the "
              f"{budget_min:.0f}-minute budget ({plan['spent']:.0f} s)")
    if write:
        shipped = write_changed(plan, version=version or changed_version(), revs=revs or "")
        print(f"[rig-set] wrote {shipped.relative_to(REPO)}: {len(plan['kept'])} test file(s)")
    if plan["kept"]:
        files = " ".join(plan["kept"])
        print("run:  python -m pytest -q " + files)
        alone = load_tests_in(plan["kept"])
        print(f"work: python -m pytest -q -n auto --dist loadfile -m 'not load' {files}")
        if alone:
            carriers = " ".join(sorted({name.split("::", 1)[0] for name in alone}))
            print(f"alone: python -m pytest -q -m load {carriers}   "
                  f"({len(alone)} load-marked test(s): they measure the machine, so they run alone)")
        else:
            print("alone: nothing to leave out - no test in this selection is marked `load`")
        print("same:  both commands name these "
              f"{len(plan['kept'])} file(s); `python tools/rig_set.py --verify-parallel "
              "--selection changed --run` collects and runs them both ways and compares")
    if plan["dropped"]:
        print(f"dropped to stay inside the budget ({len(plan['dropped'])}): " +
              "; ".join(f"{value:.0f} s {Path(hit).name}" for value, hit in plan["dropped"][:12]))
# --------------------------------------------------------------------------------------------------
# verify-parallel: the same names and the same answers, one run each way
# --------------------------------------------------------------------------------------------------

#: What the parallel half is run with. `loadfile` and not xdist's default `load`, because every
#: number this file prints is a *file's* seconds: `load` scatters a module's tests over the workers,
#: so each worker rebuilds the module fixture the profile charged once, and the per-file arithmetic
#: stops describing the run. `loadfile` keeps a file in one process - measured here, v0.3.34.
DIST = "loadfile"


def collected_by(pytest_args: list[str], *, jobs: str | None = None) -> tuple[int, list[str], str]:
    """`(exit code, node ids, last line)` from one `--collect-only` run - serial, or with workers."""
    args = ["-q", "--collect-only", "-o", "addopts=", "-p", "no:cacheprovider"]
    if jobs:
        args += ["-n", jobs]
    code, output = run_pytest([*args, *pytest_args])
    names = [line.strip() for line in output.splitlines()
             if line.startswith("tests/") and "::" in line]
    tail = next((line.strip() for line in reversed(output.splitlines()) if line.strip()), "")
    return code, names, tail


def junit_answers(path: Path) -> dict[str, str]:
    """`nodeid -> answer` from pytest's own JUnit XML: what ran, and what each test said.

    Not the terminal summary, because the summary counts and this needs *names*: two runs that both
    say "22 passed" can have run different 22 tests, and that is exactly the difference a worker
    distribution could introduce. `--junitxml` is pytest's own writer, not a plugin, so the proof
    costs no dependency.
    """
    import xml.etree.ElementTree as ElementTree

    answers: dict[str, str] = {}
    if not path.exists():
        return answers
    for case in ElementTree.parse(path).getroot().iter("testcase"):
        #: `classname` is the module's dotted path (`tests.test_contract_v1`, no `.py`) and `name` is
        #: the test's own id with its parameters (`test_a[1-2]`), which is how pytest spells the two
        #: halves of a node id in XML - so a node id comes back by undoing that, with the suffix.
        classname, name = case.get("classname") or "", case.get("name") or ""
        nodeid = classname.replace(".", "/") + ".py::" + name if classname else name
        if case.find("failure") is not None:
            answer = "failed"
        elif case.find("error") is not None:
            answer = "error"
        elif case.find("skipped") is not None:
            kind = (case.find("skipped").get("type") or "")
            answer = "xfailed" if "xfail" in kind else "skipped"
        else:
            answer = "passed"
        answers[nodeid] = answer
    return answers


def run_with_answers(pytest_args: list[str], *, jobs: str | None = None, dist: str = DIST,
                     marks: str | None = None) -> tuple[int, dict[str, str], float, str]:
    """One pytest run with `--junitxml` in a temporary folder: `(code, answers, wall, last line)`."""
    started = time.time()
    folder = Path(tempfile.mkdtemp(prefix="verify-", dir=tempfile.gettempdir()))
    xml = folder / "run.xml"
    args = ["-q", "-o", "addopts=", "-p", "no:cacheprovider", "--junitxml", str(xml)]
    if jobs:
        args += ["-n", jobs, "--dist", dist]
    if marks:
        args += ["-m", marks]
    code, output = run_pytest([*args, *pytest_args])
    wall = time.time() - started
    answers = junit_answers(xml)
    shutil.rmtree(folder, ignore_errors=True)
    tail = next((line.strip() for line in reversed(output.splitlines()) if line.strip()), "")
    return code, answers, wall, tail


def selection_paths(selection: str, *, changed_file: Path | None = None) -> tuple[list[str], str]:
    """`(pytest arguments, what to call them)` for one of the four selections this file knows."""
    if selection == "rig":
        return read_list(RIG_SET), f"the standing set ({len(read_list(RIG_SET))} node ids)"
    if selection == "smoke":
        chosen = read_list(SMOKE)
        return chosen, f"the smoke set ({len(chosen)} node ids from tests/smoke.txt)"
    if selection == "changed":
        path = changed_file or latest_changed_file()
        chosen = read_list(path) if path else []
        return chosen, (f"the covering list as shipped ({len(chosen)} test files from "
                        f"{path.relative_to(REPO) if path else 'no tests/changed-*.txt'})")
    return [], "the whole suite (every test this tree collects)"


def verify_parallel(selection: str = "smoke", *, run: bool = False, jobs: str = "auto",
                    dist: str = DIST, changed_file: Path | None = None,
                    parallel_only: bool = False) -> int:
    """Collect - and with `--run`, run - a selection serially and under workers, and compare.

    **The two claims this proves, and why they are two.**

    * *the same names* - `--collect-only` serially and with `-n auto` must answer the same node ids,
      every id once. This is the covering list's whole premise: `--changed` names files, the rig
      turns them into tests, and if a worker distribution renamed, duplicated or dropped one, the
      list would be a different list under `-n` than the one whose seconds the budget is made of.
    * *the same answers* - each test that ran serially passed (or skipped, or xfailed) under workers
      too, and the set of tests that ran is the same set. A green parallel run that quietly ran 300
      of 400 tests is the failure mode that looks like success.

    **The load tests are the exception, and it is not a loophole.** They measure the machine - a page
    visit's cost, a report's peak memory, a starved arm's own CPU - so `-n auto` makes them measure
    the other workers. The parallel half runs `-m 'not load'`, the load ones run alone on their own
    thread of the proof, and the comparison is between the serial run and the *union*. The count is
    printed, so a selection that is all load tests cannot pass this quietly.

    `jobs` is `auto` because that is the command this release documents; a fixed `-n 2` is what proves
    two workers *can* see each other on a one-core machine, and the tests in
    `tests/test_parallel_selection.py` use that form.
    """
    paths, what = selection_paths(selection, changed_file=changed_file)
    if selection != "all" and not paths:
        print(f"[verify] {what}: nothing to verify - generate it first "
              f"(`--smoke`, or `--changed REVS --write`)")
        return 2
    cores = os.cpu_count()
    print(f"[verify] {what}")

    code_s, names_s, tail_s = collected_by(paths)
    code_p, names_p, tail_p = collected_by(paths, jobs=jobs)
    if code_s or code_p:
        print(f"[verify] collection answered {code_s} serially and {code_p} with -n {jobs}: "
              f"{tail_s!r} / {tail_p!r}")
        return 1
    same = sorted(names_s) == sorted(names_p)
    once = len(set(names_s)) == len(names_s)
    print(f"[verify] collected: serial {len(names_s)}, -n {jobs} {len(names_p)}; "
          f"{'identical' if same else 'DIFFERENT'}, every id once: {once}")
    if not same:
        only_s = sorted(set(names_s) - set(names_p))[:10]
        only_p = sorted(set(names_p) - set(names_s))[:10]
        print(f"[verify]   only serially: {only_s}\n[verify]   only with -n: {only_p}")
    if not run:
        print("[verify] the names are the same; add --run to prove the answers are too")
        return 0 if same and once else 1

    alone_s = [name for name in names_s if "load" in marked(name, read_markers())]
    shared = "not load" if alone_s else None
    load_before = os.getloadavg()[0] if hasattr(os, "getloadavg") else float("nan")
    print(f"[verify] run: {cores} core(s), load average {load_before:.2f} before the first run")
    #: the two arms are the *same tests*: `-m 'not load'` on both sides when the selection carries a
    #: load test, because a test that measures the machine cannot be compared between a quiet serial
    #: run and four workers, and comparing it would report the machine's load as a parallel fault.
    #: The load tests are then run once, alone, and reported beside the comparison - the serial run
    #: that includes them is `-m rig`/`-m load` on a quiet PC, which is a different command.
    answers_serial: dict[str, str] = {}
    wall_serial = 0.0
    code_serial = 0
    if parallel_only:
        #: the serial arm of a ten-minute selection is the expensive half on a loaded machine, and a
        #: release that already has the serial number (`--measure`, or the profile's own arithmetic) can
        #: want only the workers' half: what ran, and what each test answered. The comparison is then
        #: against the *collection*, not against a serial run, and this says so.
        print("[verify] --parallel-only: the serial arm is NOT run, so the answers are not compared - "
              "the names still are")
    else:
        code_serial, answers_serial, wall_serial, tail_serial = run_with_answers(paths, marks=shared)
        print(f"[verify] serial{' (-m \'not load\')' if shared else ''}: {tail_serial}"
              f"   ({wall_serial:.1f} s wall)")
    code_par, answers_par, wall_par, tail_par = run_with_answers(
        paths, jobs=jobs, dist=dist, marks=shared)
    print(f"[verify] -n {jobs} --dist {dist}{' (-m \'not load\')' if shared else ''}: {tail_par}"
          f"   ({wall_par:.1f} s wall)")
    answers_alone: dict[str, str] = {}
    wall_alone = 0.0
    code_alone = 0
    if alone_s:
        code_alone, answers_alone, wall_alone, tail_alone = run_with_answers(paths, marks="load")
        print(f"[verify] the {len(alone_s)} load-marked test(s), alone: {tail_alone}"
              f"   ({wall_alone:.1f} s wall)")
    load_after = os.getloadavg()[0] if hasattr(os, "getloadavg") else float("nan")
    print(f"[verify] load average {load_after:.2f} after the last run "
          f"({cores} core(s) shared with the rest of this release's work)")

    missing = sorted(set(answers_serial) - set(answers_par)) if answers_serial else []
    extra = sorted(set(answers_par) - set(answers_serial)) if answers_serial else []
    differing = [(name, answers_serial[name], answers_par[name]) for name in sorted(answers_serial)
                 if name in answers_par and answers_serial[name] != answers_par[name]]
    print(f"[verify] ran: serial {len(answers_serial)}, workers {len(answers_par)}"
          + (f", load alone {len(answers_alone)}" if alone_s else "")
          + f"; missing {len(missing)}, extra {len(extra)}, different answers {len(differing)}")
    for name in missing[:6]:
        print(f"[verify]   missing under workers: {name} (serial said {answers_serial[name]})")
    for name in extra[:6]:
        print(f"[verify]   only under workers: {name} ({answers_par[name]})")
    for name, was, now in differing[:6]:
        print(f"[verify]   {name}: serial {was}, workers {now}")
    answered_bad = {name: answer for name, answer in answers_par.items()
                    if answer not in ("passed", "skipped", "xfailed")}
    answered_bad.update({name: answer for name, answer in answers_alone.items()
                         if answer not in ("passed", "skipped", "xfailed")})
    for name, answer in list(sorted(answered_bad.items()))[:8]:
        print(f"[verify]   {answer}: {name}")
    #: and the whole selection ran: the two compared arms plus the load arm, one line each, and the
    #: count has to be the collection's own - otherwise a green pair of runs is a pair that ran less.
    ran_all = set(answers_serial) | set(answers_alone) | set(answers_par)
    short = sorted(set(names_s) - ran_all)
    print(f"[verify] the selection ran in full: {len(ran_all)} of {len(names_s)} collected"
          + (f"; {len(short)} never ran: {short[:4]}" if short else ""))
    if wall_serial and wall_par:
        print(f"[verify] wall: serial {wall_serial:.1f} s, -n {jobs} {wall_par:.1f} s "
              f"({wall_serial / wall_par:.2f}x, {cores} cores, load {load_before:.2f})")
    clean = (not missing and not extra and not differing and not answered_bad and not short
             and code_serial == 0 and code_par == 0 and code_alone == 0 and same and once)
    if parallel_only:
        print("[verify] the workers' arm ran the selection's own tests and answered cleanly"
              if clean else "[verify] THE WORKERS' ARM DID NOT ANSWER CLEANLY - see above")
    else:
        print("[verify] the selection names the same tests and answers the same way" if clean
              else "[verify] THE TWO WAYS DISAGREE - the lines above say where")
    return 0 if clean else 1


    parser.add_argument("--smoke", action="store_true", help="rewrite tests/smoke.txt")
    parser.add_argument("--write", action="store_true",
                        help="with --changed: ship the list as tests/changed-<version>.txt")
    parser.add_argument("--version", metavar="V", help="with --changed --write: the release's version")
    parser.add_argument("--from-file", metavar="PATH",
                        help="with --changed: print a shipped covering list instead of asking git")
    parser.add_argument("--verify-parallel", action="store_true",
                        help="collect a selection serially and with -n auto, and compare the names")
    parser.add_argument("--selection", default="smoke", choices=("smoke", "rig", "changed", "all"),
                        help="with --verify-parallel: which selection to compare (smoke)")
    parser.add_argument("--run", action="store_true",
                        help="with --verify-parallel: run both ways and compare what each test said")
    parser.add_argument("--parallel-only", action="store_true",
                        help="with --verify-parallel --run: only the workers' arm (the serial one is "
                             "the expensive half; `--measure` is what times it)")
    parser.add_argument("--changed-file", metavar="PATH",
                        help="with --verify-parallel --selection changed: the list to run (newest "
                             "tests/changed-*.txt)")
    parser.add_argument("--jobs", default="auto", help="with --verify-parallel: -n JOBS (auto)")
    parser.add_argument("--dist", default=DIST,
                        help=f"with --verify-parallel: xdist's distribution ({DIST})")
    if args.verify_parallel:
        return verify_parallel(args.selection, run=args.run, jobs=args.jobs, dist=args.dist,
                               parallel_only=args.parallel_only,
                               changed_file=Path(args.changed_file) if args.changed_file else None)
        return changed_tests(args.changed, budget_min=args.budget_min, write=args.write,
                             version=args.version,
                             from_file=Path(args.from_file) if args.from_file else None)
    if args.smoke:
        chosen = select_smoke(profile)
        write_smoke(chosen, profile)
        print(f"[rig-set] wrote {SMOKE.relative_to(REPO)}: {len(chosen)} tests, "
              f"{total_of(chosen, profile):.1f} s of {SMOKE_BUDGET_S:.0f} s")
        if not chosen:
            print("[rig-set] nothing selected: is tests/rig-set-durations.json empty?")
            return 1
        return 0

## 11. `-n auto`: the command, the runs, and what the machine was doing

The driver's condition: *`pytest-xdist` is a test-only requirement, and before `-n auto` goes into a
command the suite must be parallel-safe with three consecutive clean runs.* §7 is what was not safe;
this is the command and the record of the runs.

```
python -m pip install -r requirements-dev.txt     # requirements.txt + pytest-xdist>=3.8,<4.0
python -m pytest -n 4                             # the whole suite, four workers - a COUNT, not `auto`
```

`requirements-dev.txt` is `-r requirements.txt` first and the runner after it, so **nothing the app
installs changes**: `start.bat` still installs `requirements.txt` and a fresh install of Sim Coach gains
no package. `tests/test_xdist_requirement.py` is what keeps the two lists apart — the runner is named
nowhere in `requirements.txt`, `requirements-dev.txt` names it once inside its major, and no module the
app runs imports it.

**Why a count and not `-n auto`.** `-n auto` is one worker per core `os.cpu_count()` reports — 4 on
the development machine, **16 on the rig's machine** — and a worker is not free: it imports pandas and numpy and opens
a real drive, which is **1.0-1.6 GB of resident memory after start-up**, before any child it spawns
(`core.warm`, a recorder, a page visit) adds its own. Measured here with four workers and their
children in flight: **4.8 GB** of RSS in one run and **7.4 GB** peak in another. Sixteen of those on a
16 GB box is a suite that spends its time being killed by the kernel, which is exactly what happened in
the runs recorded below (`oom_kill` 65 → 87, `MemAvailable` floor 300 MB). So the command names the
largest count that keeps the workers inside the machine, and the rule is **about 2 GB per worker plus
2 GB for the operating system and the controller**:

| machine | workers | arithmetic | |
|---|---|---|---|
| 4 GB | **1** | 1 x 1.9 + 2 = 3.9 | a second worker is over the line |
| 8 GB | **3** | 3 x 1.9 + 2 = 7.7 | four is 9.6: it fits until the desktop does anything |
| 16 GB | **7**, and never more than the cores | 7 x 1.9 + 2 = 15.3 | the development machine has 4 cores, so 4 |
| 32 GB | **7** on 16 cores | the cores run out before the memory | 16 workers would want ~30 GB |

The three runs below used **`-n 4`**, which on the 4-core development machine is the same four workers `-n auto` would
have picked and is inside the 16 GB row. On the rig, `-n auto` on 16 cores would have been sixteen
workers and roughly 30 GB; `-n 7` is the count its 16 GB actually allows.

| run | workers | wall | passed | skipped | xfailed | load1 at start | peak worker RSS | oom kills during |
|---|---|---|---|---|---|---|---|
| serial, the number this release was measured against | 1 | 36:26 | 2,244 | 54 | 2 | — | — | — |
| run 1 | 4 | 23:01 | 2,193 | 56 | 2 | 2.81 | not sampled | 0 recorded, 7 workers died |
| run 2 | 4 | 20:28 | 2,193 | 56 | 2 | 5.09 | 4.8 GB | 22 (8 workers) |
| run 3 | 4 | 10:22 | 2,201 | 56 | 2 | 7.48 | 7.4 GB | 2 (1 worker) |
| **run 4** | **4** | **8:57** | **2,203** | **56** | **2** | **2.50** | **7.4 GB** | **0** |
| **run 5** | **4** | **11:16** | **2,203** | **56** | **2** | **2.60** | **7.7 GB** | **0** |
| **run 6** | **4** | **10:13** | **2,203** | **56** | **2** | **2.47** | **7.5 GB** | **0** |

**The condition: runs 4, 5 and 6, three in a row, all clean.** `exitstatus = 0` three times,
**2,203 passed / 56 skipped / 2 xfailed** each time, `8:57`, `11:16` and `10:13` against the serial
**36:26** — 4.1x, 3.2x and 3.6x — with the peak of the four workers and their children at **7.4, 7.7 and
7.5 GB** and `MemAvailable` never under 4 GB. The kernel's `oom_kill` counter did not move at all
(89 before and after all three). Load1 at the start of each was **2.50, 2.60 and 2.47**: other heavy
jobs were finishing their own runs on the same machine, so "quiet" here means *no
other suite competing for memory* — which is the resource that killed workers in runs 1-3 — not a
machine at load 0. The three wall times differ by 2.3 minutes for that reason.

Same checkout for all six, nothing changed between any two of them, `TMPDIR` inside the checkout's own
`.scratch/tmp` (never `/tmp`), the whole suite each time (`python -m pytest -n 4`, no filter, no
deselect). The tree is f2d9f61 plus this release's test-only changes: the port fix above,
`requirements-dev.txt`, this section, the `LOAD` sweep below, the `test_history_cost.py` arm fix below,
and the guard and fixture work of this release as merged.

**What a red `-n auto` run looks like, and what it is not.** Runs 1-3 were taken on a box that was
full, and their reds are the reason the count in the command is named — they are kept here because a
release gate that only prints its good days is a gate nobody reads.

**What a red `-n auto` run looks like, and what it is not.** Every red of the three runs, by name, with
its cause — none of them is called flaky:

| run | red | cause |
|---|---|---|
| 1 | 7 tests, each printed as `worker 'gwN' crashed while running <test>` | out of memory (below) |
| 1 | `test_second_screen.py::test_the_two_halves_of_a_poll_are_measured_apart` | `poll_last_s < 0.05` measured **0.373 s** at load1 11; it passes serially and under `-n 4` at load 6, and in runs 2 and 3 |
| 1, 2 | `test_xdist_requirement.py::test_the_doc_states_the_command_the_install_and_three_runs` | this section did not exist yet: the test asks for the table you are reading, and it passes from run 3 on |
| 2 | 8 tests, each a `worker 'gwN' crashed while running <test>` | out of memory (below) |
| 3 | 1 test, `worker 'gw3' crashed while running test_g21_session_motion.py::test_the_drivers_own_grid_is_drawn_in_under_a_second` | out of memory (below) |
| 1, 2, 3 | `test_history_cost.py::test_history_cost_grows_with_the_pool_not_with_its_square` | **pre-existing**: red serially on `f2d9f61` too (below) |

**The memory, with the kernel's own counter.** A worker reaches **1.0-1.6 GB of RSS** after start-up
(pandas, numpy, a real drive open) and every child it spawns — `core.warm`, a recorder, a page visit —
adds its own: the four workers and their children held **4.8 GB** in run 2 and **7.4 GB** peak in run 3.
This box has 16 GB and no swap, and while these runs were taken five other suites were running on it.
`/proc/vmstat`'s `oom_kill` counter went **65 to 87 during run 2** (twenty-two kills, eight of them
workers) and **87 to 89 during run 3**, and `MemAvailable` bottomed at **300 MB** and then **374 MB**. The
same suite with the drives missing, and so with little memory in flight, was killed zero times. **A red
`-n auto` run on a box that is already full is a measurement of the box**; the answer is to close Sim
Coach and give the suite the machine, not to re-run until it goes green.

**The one red that is not the machine's.** `test_history_cost.py` fails **serially too, on the base
commit**: a pristine `git archive f2d9f61` worktree, one process, reports `20 folders: 602 syscalls
(30.1 per folder); 90 folders: 4772 syscalls (53.0 per folder); growth 7.93x` against a bound of 6.75x
— the same 602 and 4,772 under every worker in every run above, so nothing about it moves under
`-n auto`. Its two arms are not the same temperature: the 20-folder arm is counted on its **second**
render (warm, 30.1 per folder) and the 90-folder arm on its **first** (cold, 53.0), where its own table
records 45 for the cold case — the constant has drifted 18 % past the 14 % of slack the bound allows.
The fix belongs with the test (count both arms warm, or bound the two arms separately), not with the
runner, and it is the one red between this release and a clean three in a row.

**The load tests are still run alone, and the sweep that put them there.** A test whose number *is*
this machine — a page visit's milliseconds, a report's memory ceiling, a paced lap's stall — cannot be
in a parallel run: it measures the workers. `pytest -m load` stays a serial command on a quiet PC.

That set was five patterns and is now nine, because the sweep for the same shape found four more:
`tools/rig_set.py`'s `LOAD` gained `test_second_screen.py::test_the_two_halves_of_a_poll_are_measured_apart`
(the one that went red at `poll_last_s` 0.373 s against 0.05 s at load 11),
`test_second_screen.py::test_a_poll_never_waits_for_the_recorder_or_the_ideal`,
`test_g21_session_motion.py::test_the_drivers_own_grid_is_drawn_in_under_a_second` (the test the killed
worker was running) and the ten page-speed budgets of `test_g15_page_speed.py`. The rule used to sort
them: **an assertion on wall-clock time against a tight bound is `load`; a bound on CPU time or on a
syscall count is not**, because those do not move with what else is running — which is why
`poll_cpu_s < 0.05` and `test_history_cost.py`'s counters stayed in the suite. `tests/markers.txt` and
`tests/rig-set.txt` are regenerated from that list (`python tools/rig_set.py --marks`, `--select`), and
`tests/test_suite_budget.py` passes with the set re-selected: four tests left the pool and four cheap
ones took their place, still 400 tests and 109.6 s of 600.

**What this does not claim.** Windows. Nothing here is a Windows run, and the tree's own rule is that a
Windows claim needs one: `pytest-xdist` is pure Python, so the install has the same shape there, but the
four-worker numbers above are the development machine's and no other machine's.
