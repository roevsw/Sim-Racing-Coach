"""The rig set: which tests the driver's PC runs on every release, and the budget that keeps it short.

**Why this file exists.** The driver, v0.3.32: *"we can restart all tests again over and over ... what
will happen when we reach version 5? i will have to sit whole day doing nothing waiting for the
tests?"* The suite has grown 1,290 tests / 0:53 (v0.3.14) -> 2,245 / 2:58 (v0.3.31) on their PC, and the
release's own additions are another 60 tests: at that rate the whole suite is an evening on their machine
and nobody runs it. So there are two lists:

* the **standing set** (`tests/rig-set.txt`) - the tests the driver runs after every install, with a
  **ten-minute budget on their PC** that `tests/test_suite_budget.py` fails the suite over;
* the **covering tests** (`--changed`) - the tests that touch the files a release changed, which is what
  actually needs running between releases, because they are the only ones the change can break.

**The set is chosen from measurements, not by hand** (the specification: *"Choose the set from measured
durations, not by hand"*). `tests/rig-set-durations.json` is every test's own duration, measured on the
machine named in the file; `select` walks it and builds the set: the names in `MUST` first, then one
test per file per pass of the walk, cheapest first, until the budget is full. A test that is measured
at more than `CAP_S` is never in the standing set - a single test that costs a quarter of the budget is
a measurement, and measurements belong in the full suite (`--changed` still names it when its files
move).

**The budget is arithmetic on measured numbers, and it is `tests/test_suite_budget.py`'s job**, so it
costs nothing to check: the suite adds up the recorded durations of the set and fails when they pass
`BUDGET_S`. That is the whole mechanism the specification asked for - *"when the set grows past it, the suite
says so and we move tests out"* - and it cannot quietly stop working, because a new test in a
must-have file changes the set, which the test notices.

**Across machines.** The durations are one machine's. A profile carries `machine` and a `scale`, and a
run on a different machine multiplies by it: the development machine's tests cost about a quarter of
the rig's (the rig's v0.3.30 suite was 2:49 for 2,178 tests, 4.7 s a test; the 4-core development
machine's is about 41 min for 2,232,
1.1 s a test, measured 2026-12-08 in four chunks). `--measure` on the rig replaces the guess with the
rig's own numbers for the set (`tests/rig-set-measured.json`), and the budget check then uses them.

**Three selections, and the same three questions of each** (v0.3.34). The standing set
(`tests/rig-set.txt`, `--select`), the covering list (`--changed`, shipped as
`tests/changed-<version>.txt` because the rig has no `.git`) and the smoke set (`tests/smoke.txt`,
`--smoke`: the eleven files that share something with another worker, one minute). A selection is only
worth its arithmetic if `pytest -n auto` runs the same tests it names - so `--verify-parallel` collects
a selection serially and under workers and compares the node ids, and with `--run` runs both arms with
`--junitxml` and compares each test's answer. `tests/RIG-SET.md` §9 has the measured numbers.

**The covering list ships every covering file** (v0.3.35). It used to stop when a ten-minute
budget was spent: on this release's own diff 118 test files covered the change and **86 were shipped**,
so 32 covering files never ran on the rig. A budget is a statement about *time*, and the answer to
"twenty minutes of tests" is `-n JOBS --dist loadfile`, not a shorter list - so `changed_plan` keeps
every covering file, `--budget-min` only decides where the list is reported as long, and the one
command that runs it is `--changed [REVS] --from-file PATH --run --jobs N`, which is `-n N --dist loadfile
-m 'not load'` over the list and then the load-marked tests serially.

**What it does not do.** It does not run anything unless asked (`--measure`, `--verify-parallel
--run`, `--changed --run`), it does not install anything, and it does not decide what the app does -
the set is a test selection and nothing else.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TESTS = REPO / "tests"
PROFILE = TESTS / "rig-set-durations.json"        # every test's duration, the input to `select`
MEASURED = TESTS / "rig-set-measured.json"        # the rig's own timing of the set, when the driver runs it
RIG_SET = TESTS / "rig-set.txt"                   # the standing set: one nodeid a line
MARKERS = TESTS / "markers.txt"                   # the marker policy, applied by tests/conftest.py

#: The mark: the standing set has to finish inside ten minutes **on their PC**. The specification's number, and
#: the driver's patience, and the reason the set exists at all.
BUDGET_S = 600.0

#: What the budget spends before the first test runs: pytest's own start, the collection, and the
#: session fixture. Measured 4 s here; thirty is what a 7,200 rpm HDD with Defender on every import
#: costs on the rig, and the set is chosen against the rig's number, not this machine's.
STARTUP_S = 30.0

#: A test with no recorded duration costs under 5 ms of `call` time (pytest hides those at
#: `--durations=0`) - so it is charged this much instead of zero, because no test is free: the
#: fixture, the setup and the interpreter's own bookkeeping are real and the rig's disk is slow.
FLOOR_S = 0.05

#: A single test measured at more than this is never in the standing set (see the module docstring).
CAP_S = 20.0

#: How many tests the standing set may hold, whatever the budget still has in it. The budget's own
#: model charges every test `FLOOR_S` even when its recorded body is under a millisecond, because on
#: the rig a test costs most in what happens *around* it - collection, the fixture, Defender on the
#: first import - and that floor is the development machine's, not the rig's. A count keeps the
#: error bounded: 400 tests at the floor is 80 s on the rig, so a floor that is out by a factor of
#: two still leaves the set inside the ten minutes, while a set chosen only by "cheapest until the
#: budget is full" would spend the whole budget on tests nobody measured.
MAX_TESTS = 400

#: What to multiply another machine's durations by when the profile is not that machine's. The rig's
#: per-test 4.7 s against the development machine's 1.1 s, from the two suite times in
#: `tests/RIG-SET.md` section 1.
SCALE_FALLBACK = 4.0

#: The platform names as `sys.platform` spells them, so a profile says whose numbers it holds.
PLATFORM = sys.platform

#: The tests the standing set may not go without: each is one of v0.3.32's five items' acceptance
#: tests, or the guard that makes a test run safe on the driver's own PC. A `fnmatch` pattern, whole
#: file or `file::test`. The list is deliberately short - it is the *must*, not the *everything*: the
#: rest of the budget is filled from measurement (`select`), so this list can only cost the set a
#: item's own acceptance test, never a whole heavy file.
MUST = (
    # This release: the budget itself, and the three guards every run needs.
    "tests/test_suite_budget.py",
    "tests/test_isolation.py",                 # v0.3.31's guard: a run writes nothing of the driver's
    "tests/test_contract_v1.py",               # the contract the four pages and the API promise
    "tests/test_encoding.py",                  # every write is utf-8 (the house rule, tested)
    # stored answers are keyed by a rule version, and a forgotten bump must fail the suite.
    "tests/test_facts_version.py",
    "tests/test_k1_facts.py",
    "tests/test_g54_warm_claim.py",
    # the store reads the same answers, and the format measurements.
    "tests/test_page_store.py",
    "tests/test_store_formats.py",
    # the second screen, and the recorder's counters (the block the rig reads).
    "tests/test_live_page.py",
    "tests/test_second_screen.py",
    # the speed budget's targets, as tests.
    "tests/test_speed_budget.py",
)

#: The marks that keep a test out of the standing set. Two, and deliberately not three:
#:
#: * `slow` - a test measured at eight seconds here is half a minute on the rig, and five of those is
#:   the whole budget;
#: * `load` - it measures the machine, so it may not share the machine with the set.
#:
#: **`windows-only` is *in* the set** (v0.3.32). It is the opposite temptation and it is how v0.3.30's
#: three Windows failures sat in the tree for a release: the rig is the only machine that can run these
#: tests, so a standing set that leaves them out is a standing set that never runs them - and the whole
#: reason this release has five Windows failures to fix is that the previous one did not. They are
#: skipped on Linux (so they cost nothing here) and on the rig they are the seven tests that would
#: otherwise never be run at all; at a measured cost of a few seconds each they are the best value in
#: the budget. The 8-minute yield A/B is `load` and `slow`, so it stays out either way.
EXCLUDED_MARKS = ("slow", "load")


# --------------------------------------------------------------------------------------------------
# the profile: every test's duration, and the two arithmetic answers the budget needs
# --------------------------------------------------------------------------------------------------

def load_profile(path: Path = PROFILE) -> dict:
    """The recorded durations: `{machine, scale, seconds: {file: {test: s}}}`.

    `seconds` is nested by file so that a release's diff reads as "this file's tests cost this much",
    which is the number that decides whether a file belongs in the set.
    """
    return json.loads(path.read_text(encoding="utf-8"))


def scale_of(profile: dict, platform: str | None = None) -> float:
    """What to multiply the profile's seconds by on this machine (1.0 when it measured here)."""
    if platform is None:
        platform = PLATFORM
    if profile.get("machine_platform") == platform:
        return 1.0
    return float(profile.get("scale") or SCALE_FALLBACK)


def nodeids(profile: dict) -> list[str]:
    """Every test the profile knows, in the profile's own order (collection order)."""
    return [f"{name}::{test}" for name, tests in profile["seconds"].items() for test in tests]


def prune(profile: dict, present: set[str] | None = None) -> list[str]:
    """Drop the profile's ids that no test answers any more, and name them.

    `--measure --missing` **merges**: it has no way to know that a test was renamed, so the old node id
    stays in the profile for ever — and it stays *eligible*, usually among the cheapest entries of its
    file. `select` then writes a name into `tests/rig-set.txt` that nothing collects, `tests/conftest.py`
    prints on every run that the standing set names a test that no longer exists, and tells the reader
    to run `--select`, which is the command that wrote the name in the first place.

    That is not hypothetical: v0.3.32 renamed
    `test_the_listener_adds_one_thread_and_no_process` to `..._three_threads_...`, the set carried the
    old name, and the count the release quotes (400) was one more than the tests that would run.

    `present` is what a collection answered (`collected_nodeids`); passing it in keeps this a pure
    function, so a test can hand it a world without running pytest.
    """
    present = set(collected_nodeids()) if present is None else present
    gone = [name for name in nodeids(profile) if name not in present]
    for name in gone:
        file, _, test = name.partition("::")
        tests = profile["seconds"].get(file, {})
        tests.pop(test, None)
        if file in profile["seconds"] and not tests:
            del profile["seconds"][file]
    return gone


def costs(profile: dict, platform: str | None = None) -> dict[str, float]:
    """`nodeid -> seconds on this machine`: measured, floored, and scaled across a machine change."""
    scale = scale_of(profile, platform)
    answer: dict[str, float] = {}
    for name, tests in profile["seconds"].items():
        for test, seconds in tests.items():
            answer[f"{name}::{test}"] = max(FLOOR_S, float(seconds)) * scale
    return answer


def read_rig_set(path: Path = RIG_SET) -> list[str]:
    """The standing set as it is written down: nodeids, `#` comments and blank lines ignored."""
    if not path.exists():
        return []
    kept = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            kept.append(line)
    return kept


def read_markers(path: Path = MARKERS) -> list[tuple[str, str]]:
    """The marker policy: `[(marker, fnmatch pattern)]`, in file order."""
    if not path.exists():
        return []
    answer = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        marker, _, pattern = line.partition(" ")
        answer.append((marker, pattern.strip()))
    return answer


def _pattern(pattern: str) -> "re.Pattern[str]":
    """A pattern as a regex: `*` and `?` are the wildcards, **everything else is literal**.

    Not `fnmatch`, and this is the rig's own lesson in a different coat: `fnmatch` reads `[...]` as a
    character class, and half this suite's nodeids are parametrised with a bracket -
    `test_...[2026-11-29_1603_ams2_...-2_4]`. A `slow` line naming one of those matched *nothing*
    (`[2026-...]` was read as "one of the characters in there"), which is a marker that silently does
    not apply: measured here, 54 tests over eight seconds and 41 of them marked. Everything is escaped
    and only `*`/`?` are given a meaning.
    """
    parts = []
    for char in pattern:
        parts.append(".*" if char == "*" else "." if char == "?" else re.escape(char))
    return re.compile("^" + "".join(parts) + "$")


@functools.lru_cache(maxsize=4096)
def _compiled(pattern: str) -> "re.Pattern[str]":
    """One compiled pattern per string - the collection calls `matching` once per item per line."""
    return _pattern(pattern)


def matching(pattern: str, nodeid: str) -> bool:
    """Does one pattern name this test? A pattern with no `::` is the whole file."""
    if "::" not in pattern:
        return nodeid.split("::", 1)[0] == pattern
    return bool(_compiled(pattern).match(nodeid))


def marked(nodeid: str, marks: list[tuple[str, str]]) -> list[str]:
    """Every marker the policy puts on this test."""
    return [marker for marker, pattern in marks if matching(pattern, nodeid)]


# --------------------------------------------------------------------------------------------------
# select: the set, from the measurements
# --------------------------------------------------------------------------------------------------

class SetRefused(Exception):
    """The set cannot be built inside the budget: the message names what has to leave it."""


def select(profile: dict, *, budget_s: float = BUDGET_S, must: tuple[str, ...] = MUST,
           marks: list[tuple[str, str]] | None = None, platform: str | None = None,
           count_tests: int | None = None, cost_each: float | None = None) -> list[str]:
    """The standing set: the must-haves, then one test per file at a time, cheapest first.

    **Why breadth and not "the cheapest 600 seconds".** Covering one more test in a file that is
    already covered is worth less than covering a file nothing covers: a regression shows up in the
    file whose code moved, and the set's job is to notice *something* broke, not to exhaust one file.
    So the walk goes round every file once per pass, taking that file's cheapest test still unchosen,
    and stops when the next test does not fit. Deterministic: the file order is the profile's, and
    within a file the cheapest-first order is the profile's own where the costs tie.

    **Why a must-have list still exists.** Breadth alone would happily fill the budget with the
    cheapest 600 tests and leave out the one test a release's mark is decided by (a version-key
    fixture, a page that must stay up). The list is short on purpose (see `MUST`), and a must-have file
    that is *unmeasured* is not an error here - `check` reports it - because a file still being written
    for this release does not exist on the machine that measured the profile.

    `count_tests`/`cost_each` are a test hook: they pretend the profile holds that many tests at that
    cost, so `tests/test_suite_budget.py` can prove the refusal fires without a huge profile.
    """
    marks = read_markers() if marks is None else marks
    if count_tests is None:
        #: the Windows-only tests are must-haves by name as well as by mark: they are the seven tests
        #: no other machine can run, and the cheapest-first walk alone would only *sometimes* reach
        #: them (measured: 1 of 7, the rest squeezed out by tests tied at the floor). v0.3.30's three
        #: Windows failures sat in the tree for a release because nothing ever ran them.
        must = tuple(must) + tuple(windows_only_tests())
    if count_tests is not None:                      # a synthetic profile, for the refusal's test
        each = float(cost_each if cost_each is not None else 1.0)
        everything = {f"tests/synthetic.py::test_{index:05d}": each for index in range(count_tests)}
    else:
        everything = costs(profile, platform)
    eligible = {name: cost for name, cost in everything.items()
                if not any(mark in EXCLUDED_MARKS for mark in marked(name, marks))}
    chosen: list[str] = []
    spent = STARTUP_S
    for name in everything:                          # must-haves first, measured or not
        if name not in eligible or name in chosen:
            continue
        if any(matching(pattern, name) for pattern in must):
            chosen.append(name)
            spent += eligible[name]
    if spent > budget_s:
        raise SetRefused(
            f"the must-have tests alone cost {spent:.1f} s on this machine's scale, over the "
            f"{budget_s:.0f} s budget: {', '.join(chosen)} - shrink MUST in tools/rig_set.py, or "
            f"measure the set again on the machine that has to run it")
    by_file: dict[str, list[str]] = {}
    for name in everything:
        if name in chosen or name not in eligible:
            continue
        if eligible[name] > CAP_S:
            continue                                 # a measurement, not a regression test
        by_file.setdefault(name.split("::", 1)[0], []).append(name)
    for tests in by_file.values():
        tests.sort(key=lambda name: (eligible[name], name))
    order = list(by_file)
    while len(chosen) < MAX_TESTS:
        added = False
        for name in order:
            if len(chosen) >= MAX_TESTS:
                break
            tests = by_file[name]
            if not tests:
                continue
            nxt = tests[0]
            if spent + eligible[nxt] > budget_s:
                continue
            tests.pop(0)
            chosen.append(nxt)
            spent += eligible[nxt]
            added = True
        if not added:
            break
    return chosen


def total_of(chosen: list[str], profile: dict, *, platform: str | None = None,
             measured: dict | None = None) -> float:
    """The set's own cost on this machine: the rig's measurement when there is one, else the profile."""
    costs_here = costs(profile, platform)
    if measured and measured.get("machine_platform") == (platform or PLATFORM):
        seconds = measured.get("seconds") or {}
        return sum(float(seconds.get(name, costs_here.get(name, FLOOR_S))) for name in chosen)
    return sum(costs_here.get(name, FLOOR_S) for name in chosen)


# --------------------------------------------------------------------------------------------------
# check: what tests/test_suite_budget.py asserts, and the same thing for a command line
# --------------------------------------------------------------------------------------------------

def check(profile: dict, chosen: list[str] | None = None, *, budget_s: float = BUDGET_S,
          must: tuple[str, ...] = MUST, measured: dict | None = None) -> dict:
    """The answers the budget test needs, each with the numbers to print when it is wrong.

    `{"chosen", "spent", "over", "missing", "stale", "must_missing", "refusal"}`, where `over` is the
    budget overrun in seconds (0 when it fits), `missing` are selected tests the profile never
    measured, `stale` is the difference between the file and a fresh selection, `must_missing` are
    must-have patterns that match nothing measured, and `refusal` is the sentence a selection over the
    budget raises - the proof the budget has teeth.
    """
    chosen = read_rig_set() if chosen is None else chosen
    costs_here = costs(profile)
    spent = total_of(chosen, profile, measured=measured)
    missing = [name for name in chosen if name not in costs_here]
    fresh = select(profile, budget_s=budget_s, must=must)
    stale = sorted(set(fresh) ^ set(chosen))
    must_missing = [pattern for pattern in must
                    if (REPO / pattern.split("::", 1)[0]).is_file()
                    and not any(matching(pattern, name) for name in costs_here)]
    unmeasured_files = [pattern for pattern in must
                        if (REPO / pattern.split("::", 1)[0]).is_file()]
    try:
        #: the refusal is a *must-have* list that cannot fit: that is the case a release really
        #: produces (an item's acceptance file growing), and it is not the same arithmetic as a
        #: fill that stops early - a fill that stops is the budget working, a must that cannot fit is
        #: the release having to decide what leaves.
        select(profile, budget_s=budget_s, must=("tests/synthetic.py",), count_tests=10_000)
        refusal = ""
    except SetRefused as refused:
        refusal = str(refused)
    return {"chosen": chosen, "spent": spent, "over": spent - budget_s if spent > budget_s else 0.0,
            "missing": missing, "stale": stale, "must_missing": must_missing,
            "must_measured": unmeasured_files,
            "refusal": refusal, "setup": STARTUP_S, "budget": budget_s}


def write_rig_set(chosen: list[str], profile: dict, *, budget_s: float = BUDGET_S,
                  path: Path = RIG_SET) -> None:
    """Write the set with its own arithmetic at the top, so a reader sees the budget, not a list."""
    spent = total_of(chosen, profile)
    lines = [
        "# The standing set - what the rig runs on every release. Generated: do not edit by hand.",
        "#",
        f"# {len(chosen)} tests, {spent:.1f} s + {STARTUP_S:.0f} s start-up on this machine's scale,",
        f"# against a budget of {budget_s:.0f} s. `python tools/rig_set.py --select` rewrites it from",
        "# tests/rig-set-durations.json; `python tools/rig_set.py --measure` times it where it runs.",
        "# `tests/test_suite_budget.py` fails the suite when the arithmetic above stops holding.",
        "#",
        "# Chosen by: the MUST patterns in tools/rig_set.py, then one test per file per pass of the",
        "# walk, cheapest first, until the budget is full (`select`'s docstring says why breadth",
        "# beats exhausting one file).",
        "",
    ]
    lines += chosen
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------------------------------
# measure: the numbers, from a run
# --------------------------------------------------------------------------------------------------

_DURATION = re.compile(r"^([0-9.]+)s (call|setup|teardown)\s+(\S.*)$")


def parse_durations(text: str) -> dict[str, float]:
    """`nodeid -> seconds` from pytest's `--durations=0` block: call + setup + teardown, summed.

    Summed because a test's cost to the driver is what it takes, not what its body takes: a
    session-scoped fixture that copies a drive folder is real seconds and shows up in one test's
    `setup`. A line under 5 ms never appears (pytest hides those at `--durations=0`), and `FLOOR_S`
    is why that is not a hole in the arithmetic.
    """
    answer: dict[str, float] = {}
    for line in text.splitlines():
        found = _DURATION.match(line.strip())
        if not found:
            continue
        seconds, _stage, name = found.group(1), found.group(2), found.group(3)
        answer[name] = answer.get(name, 0.0) + float(seconds)
    return answer


def collected_nodeids(paths: list[str] | None = None) -> list[str]:
    """Every test this tree collects (or only `paths`' tests), by nodeid - the ones pytest hid too.

    `--durations=0` hides every line under 5 ms, which is most of a cheap file: without this, a
    must-have file's twenty tests would look like three measured ones and `select` could never put the
    other seventeen in the standing set. A collection is 0.6 s and names all of them.
    """
    code, output = run_pytest(["-q", "--collect-only", "-o", "addopts=", *(paths or [])])
    return [line.strip() for line in output.splitlines()
            if line.startswith("tests/") and "::" in line]


def run_pytest(args: list[str], *, cwd: Path = REPO, timeout: float = 6 * 3600) -> tuple[int, str]:
    """One pytest run, its output, and its exit code - this interpreter, no venv.

    `SIMCOACH_STATE_ROOT` is set to a folder of the run's own by `tests/conftest.py` before any test
    module is imported, so a measurement writes nothing of the driver's: this only has to name the
    interpreter the app's own `start.bat` would (`sys.executable`) and keep the output.
    """
    #: **A nested run is a new session, so it must not inherit the outer one's worker identity**
    #: (v0.3.34). `run_pytest` is called from `--measure` on a console *and* from a test that
    #: proves a selection under workers; in the second case the environment has `PYTEST_XDIST_WORKER`
    #: set, and a nested controller that keeps it looks like worker `gw0` of the outer session - which
    #: would give the controller and its own `gw0` the same per-worker state root (the per-worker rule) and make
    #: two nested workers share one store. The variable is this session's, not the child's.
    env = {name: value for name, value in os.environ.items() if not name.startswith("PYTEST_XDIST")}
    completed = subprocess.run([sys.executable, "-m", "pytest", *args], cwd=str(cwd), env=env,
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=timeout)
    return completed.returncode, (completed.stdout or "") + (completed.stderr or "")


def measure_missing() -> int:
    """Time only the must-have tests the profile has never measured, and merge them in.

    The deadlock this breaks: a release adds an item's acceptance file, `MUST` names it, and
    `select` cannot put a test in the standing set that has no cost - while the only command that
    gives it a cost (`--measure --all`) is the whole suite. So the file is run on its own (seconds),
    its tests' durations are merged into the profile, and `--select` puts it in the set. This is what
    `tests/test_suite_budget.py` names when it says the standing set does not cover an item yet.
    """
    profile = load_profile()
    #: every must-have file that exists, always - not only the ones with nothing measured: a test
    #: added to a must-have *file* is exactly the case the budget has to notice, and a file with three
    #: of its seven tests timed looks measured. The whole must-have list costs about a minute here
    #: (55 s measured 2026-12-08), which is the price of every test in an item's acceptance file
    #: having a number.
    missing = [pattern for pattern in MUST if (REPO / pattern.split("::", 1)[0]).is_file()]
    if not missing:
        print("[rig-set] no must-have file exists yet: nothing to do")
        return 0
    if profile.get("machine_platform") != PLATFORM:
        print(f"[rig-set] the profile was measured on {profile.get('machine')} "
              f"({profile.get('machine_platform')}), not here ({PLATFORM}): merging this machine's "
              f"seconds into it would compare two machines. Run `--measure --missing` there, or "
              f"`--measure --all` here to replace the profile.")
        return 2
    files = sorted({pattern.split("::", 1)[0] for pattern in missing})
    print(f"[rig-set] measuring the {len(files)} must-have file(s) that exist, so every test in them "
          f"has a number: {files}")
    code, output = run_pytest(["-q", "--durations=0", "-p", "no:cacheprovider", *files])
    seconds = parse_durations(output)
    for name in collected_nodeids(files):
        seconds.setdefault(name, 0.0)
    for name, value in seconds.items():
        file, _, test = name.partition("::")
        profile["seconds"].setdefault(file, {})[test] = round(value, 3)
    profile["when"] = time.strftime("%Y-%m-%d %H:%M")
    PROFILE.write_text(json.dumps(profile, indent=0, sort_keys=True) + "\n", encoding="utf-8")
    print(f"[rig-set] merged {len(seconds)} test(s) from {len(files)} file(s)")
    return 0 if code == 0 else code


def measure(*, whole: bool = False, extra: list[str] | None = None) -> int:
    """Time the standing set (or `--all`, the eligible suite) and record it. The command the rig runs.

    `--all` is the profile's own input: it runs the whole suite - every mark included, because the
    profile is the cost table the marker policy is derived from - and writes
    `tests/rig-set-durations.json`, which is what `select` reads. It is *ours*, on our
    machine, once a release. Without `--all` it runs `-m rig` - the set itself - and writes
    `tests/rig-set-measured.json`, which is what the budget check uses on the machine that ran it: a
    number the rig measured of the set it must run in ten minutes, not an estimate of it.

    **The set's own numbers do not go back into the profile** (v0.3.32, and this was learned by doing
    it): merging them moved the profile under `select`'s feet, so `--measure` picked a different set,
    which was then unmeasured, which moved it again - a two-minute oscillation per release. The profile
    is the *universe* (`--measure --all`) and `select` is a function of it; a measurement of the set is
    a measurement of the set.
    """
    started = time.time()
    if whole:
        #: everything, marked or not: the profile is the cost table the marker policy itself is
        #: derived from (`--marks` needs the slow tests' numbers), and `select` is where a mark
        #: excludes a test from the standing set.
        args = ["-q", "--durations=0", "-p", "no:cacheprovider", *(extra or [])]
    else:
        args = ["-q", "--durations=0", "-p", "no:cacheprovider", "-m", "rig", *(extra or [])]
    print(f"[rig-set] measuring {'the eligible suite' if whole else 'the standing set'}: "
          f"python -m pytest {' '.join(args)}")
    code, output = run_pytest(args)
    print("\n".join(output.splitlines()[-6:]))
    seconds = parse_durations(output)
    if whole:
        #: the tests pytest hid (every line under 5 ms) are still tests, and `select` has to be able
        #: to reproduce the set it wrote: a collection is 4 s here and names all of them.
        for name in collected_nodeids():
            seconds.setdefault(name, 0.0)
    wall = time.time() - started
    host = os.environ.get("COMPUTERNAME") or os.uname().nodename
    here = {"machine": host, "machine_platform": PLATFORM, "when": time.strftime("%Y-%m-%d %H:%M"),
            "python": sys.version.split()[0], "cpu_count": os.cpu_count(),
            "wall_s": round(wall, 1),
            "seconds": {name: round(value, 3) for name, value in sorted(seconds.items())}}
    if whole:
        #: the universe is what a *measurement* saw, so tests that appear and vanish between releases
        #: cannot linger in the profile: this is a fresh file, not a merge.
        profile = {"machine": host, "machine_platform": PLATFORM, "when": here["when"],
                   "python": here["python"], "cpu_count": here["cpu_count"], "scale": 1.0,
                   "seconds": {file: {} for file in sorted({name.split("::", 1)[0]
                                                            for name in seconds})}}
        for name, value in seconds.items():
            file, _, test = name.partition("::")
            profile["seconds"][file][test] = round(value, 3)
        PROFILE.write_text(json.dumps(profile, indent=0, sort_keys=True) + "\n", encoding="utf-8")
        print(f"[rig-set] wrote {_shown(PROFILE)}: {len(seconds)} tests' durations")
        chosen = select(profile)
        write_rig_set(chosen, profile)
        print(f"[rig-set] selected {len(chosen)} tests, "
              f"{total_of(chosen, profile):.1f} s of {BUDGET_S:.0f} s")
        return 0 if not seconds or code == 0 else code
    MEASURED.write_text(json.dumps(here, indent=0, sort_keys=True) + "\n", encoding="utf-8")
    profile = load_profile()
    chosen = read_rig_set()
    spent = total_of(chosen, profile, measured=here)
    print(f"[rig-set] the standing set took {wall:.1f} s of wall clock, {spent:.1f} s of measured "
          f"test time, against a budget of {BUDGET_S:.0f} s")
    if code != 0:
        print(f"[rig-set] pytest answered {code}: a red run's durations are not a budget")
        return code
    if spent + STARTUP_S > BUDGET_S:
        worst = sorted(((here["seconds"].get(name, 0.0), name) for name in chosen), reverse=True)[:10]
        print(f"[rig-set] OVER THE BUDGET: {spent:.1f} s of tests + {STARTUP_S:.0f} s start-up is "
              f"over {BUDGET_S:.0f} s. The ten most expensive tests to move out:")
        for value, name in worst:
            print(f"    {value:7.2f} s  {name}")
        return 1
    return 0


# --------------------------------------------------------------------------------------------------
# marks: the marker policy, from the measurements and the skipifs
# --------------------------------------------------------------------------------------------------

#: Tests that put the machine under load rather than merely exercise it: a CPU/disk hog, a memory
#: ceiling, or a measurement against a real clock. They are the ones whose result changes with what
#: else is running, which is why they are not in a standing set and why `-m load` runs them on their
#: own, on a quiet PC.
LOAD = (
    "tests/test_g56_freeze.py::test_the_background_mode_makes_the_worker_yield",
    "tests/test_g56_freeze.py::test_a_paced_lap_line_does_not_stall_a_second_process",
    "tests/test_report_memory.py::test_the_monza_report_peaks_lower_and_builds_faster_than_the_two_parse_pipeline",
    "tests/test_g54_page_visit.py::*",
    "tests/test_page_memory.py::test_the_page_working_set_does_not_grow_with_the_number_of_folders*",
    #: v0.3.34, a sweep of the suite: an assertion on a **tight wall-clock bound** is a measurement of the
    #: machine, not of the app, so it is `load` and not a standing-set test. These four were found by
    #: grepping the suite for `assert ... < <float>` over a `perf_counter`/`monotonic` pair; the ones
    #: left alone are CPU-time or syscall-count bounds (`poll_cpu_s`, `test_history_cost`'s counters),
    #: which do not move with what else is running. `test_the_two_halves_of_a_poll_are_measured_apart`
    #: is the one that went red under `-n auto` at load 11 (0.373 s against 0.05 s), and
    #: `test_the_drivers_own_grid_is_drawn_in_under_a_second` was running in the worker the kernel
    #: killed; both belong here with the page-speed budgets they share a shape with.
    #: v0.3.34: a **ratio of wall clocks** — `_best` of repeated timings of the same lap through the
    #: store and through the text. Ratios are the noisiest assertion there is, and under four workers on
    #: a machine doing anything else it goes red with every individual number fine (measured: red in the
    #: `-n 4` gate while two of its own numbers were better than the quoted ones).
    "tests/test_lap_columns.py::test_a_lap_read_through_the_store_is_much_faster",
    "tests/test_second_screen.py::test_the_two_halves_of_a_poll_are_measured_apart",
    "tests/test_second_screen.py::test_a_poll_never_waits_for_the_recorder_or_the_ideal",
    "tests/test_g21_session_motion.py::test_the_drivers_own_grid_is_drawn_in_under_a_second",
    "tests/test_g15_page_speed.py::*",
)

#: A test measured at or over this on the profile's machine is `slow`. The specification's threshold is not a
#: number in a document but a decision: eight seconds here is about half a minute on the rig, and five
#: of those is the whole rig set.
SLOW_S = 8.0


def windows_only_tests() -> list[str]:
    """Every test the tree itself says only Windows can answer.

    Read from the decorators rather than kept in a list because a list rots: `@pytest.mark.skipif(os.name
    != "nt", ...)` and `@WINDOWS_ONLY` are how this tree already says it, and the reason strings are
    what the rig's report quotes. A `skipif(os.name == "nt")` is the opposite (POSIX-only) and is left
    alone.
    """
    answer: list[str] = []
    pattern = re.compile(r'^(@pytest\.mark\.skipif\(os\.name != "nt"|@WINDOWS_ONLY)')
    for path in sorted(TESTS.glob("test_*.py")):
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for index, line in enumerate(lines):
            if not pattern.search(line.strip()):
                continue
            for later in lines[index + 1:index + 8]:
                found = re.match(r"^def (test_\w+)", later)
                if found:
                    answer.append(f"tests/{path.name}::{found.group(1)}")
                    break
    return answer


def write_markers(profile: dict, *, path: Path = MARKERS) -> int:
    """Write `tests/markers.txt`: the three groups, with the reason each line exists.

    The policy is a *data file* and not thirty decorators across twenty files because the rule that
    matters is one measurement - a test's own duration - and many of those files change in one
    release. `tests/conftest.py` applies it at collection, so `-m slow`, `-m load` and
    `-m windows-only` each run their group on its own.
    """
    #: the profile's *own* machine, not the one this command runs on: a threshold that means "eight
    #: seconds" must not become thirty-two because the profile came from a 4-core machine and the rig is
    #: the machine reading it (that mistake marked 369 tests slow the first time this ran).
    slow = sorted((value, name) for name, value
                  in costs(profile, platform=profile.get("machine_platform")).items()
                  if value >= SLOW_S)
    lines = ["# Which tests carry which marker - applied by tests/conftest.py, registered in pytest.ini.",
             "#",
             "# Generated by `python tools/rig_set.py --marks` from two facts, never by hand:",
             "#   slow          a test measured at or over SLOW_S on the machine in the profile",
             "#   load          a test that puts the machine under load (tools/rig_set.py's LOAD)",
             '#   windows-only  a test the tree marks `skipif(os.name != "nt")` - Windows answers it',
             "#",
             '# A test may carry two marks (the yield A/B is both slow and load). `-m "not slow and not',
             '# load and not windows-only"` is the standing set\'s own pool; `-m load` is the run to do',
             "# on a quiet PC, alone.",
             ""]
    lines += [f"windows-only  {name}" for name in windows_only_tests()]
    lines.append("")
    lines += [f"load  {pattern}" for pattern in LOAD]
    lines.append("")
    lines += [f"slow  {name}" for _value, name in slow]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    #: **The same set, expanded by name** (v0.3.34, the driver's "17 or 10?"). `LOAD` holds *patterns*
    #: and they select more tests than there are patterns — 10 patterns, 32 tests here — so a number
    #: quoted as "the load tests" has to say which unit it is. This file is the tests themselves, and
    #: `tests/test_parallel_selection.py` asserts it equals what the patterns select.
    known = nodeids(profile)
    load_tests = sorted({name for name in known
                         if any(matching(pattern, name) for pattern in LOAD)})
    write_list(load_tests, path.with_name("load-set.txt"), [
        "# The load-marked tests, explicitly - what `-m load` collects (generated: do not edit by hand).",
        "#",
        f"# {len(load_tests)} test(s) from {len(LOAD)} pattern(s) in `tools/rig_set.py::LOAD`.",
        "# They measure the machine, not the app: a wall-clock bound or a ratio of wall clocks. The",
        '# parallel command leaves them out (`-m "not load"`) and they run **serially afterwards**, so a',
        "# like-for-like comparison is parallel + these, against the serial whole.",
        "# Regenerate: `python tools/rig_set.py --marks`.",
    ])
    return len(slow)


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


# --------------------------------------------------------------------------------------------------
# changed: the tests a release's files can break
# --------------------------------------------------------------------------------------------------

def _module_of(path: str) -> str:
    """`core/serve.py` -> `core.serve`: the name a test would import."""
    posix = path.replace(os.sep, "/")
    return posix[:-3].replace("/", ".") if posix.endswith(".py") else posix


def imports_of(path: Path) -> set[str]:
    """Every dotted module this test file imports - read from the AST, not from its prose.

    **Why not a text search** (v0.3.32, measured): a substring search for `core/serve.py`'s tokens said
    that **89** test files cover it, because `serve` is also an English word in a docstring and a
    fixture name. A mapping that answers "all of them" is not a selection. The import statements are
    the part of a test that says, in the language's own words, which module it is about:
    `from core import serve`, `import core.serve`, `from core.serve import X`. A file that only
    *mentions* the module's name is not covered by it.
    """
    import ast

    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:                                   # a test file this tree would not import
        return set()
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found |= {f"{node.module}.{alias.name}" for alias in node.names if alias.name != "*"}
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            #: a subprocess command line names the module as a string: `python -m core.serve`,
            #: `core/ serve.py`. Kept only when it *is* a module path, so prose stays out.
            text = node.value.strip()
            if re.fullmatch(r"[a-zA-Z_][\w.]*", text) or re.fullmatch(r"[\w/]+\.py", text):
                found.add(_module_of(text) if text.endswith(".py") else text)
    return found


def _stem_words(path: str) -> set[str]:
    """The words of a file's own name, for the second tier: `laps/facts.py` -> {`facts`}."""
    stem = Path(path).stem
    return {word for word in stem.split("_") if len(word) >= 4 and word not in
            ("test", "core", "page", "pages", "live")}


def changed_diff(revs: str) -> list[str] | None:
    """The files `git diff --name-only REVS` names, or `None` when git cannot answer.

    `None` and not `[]`: an install that arrives as a zip has no `.git`, and "no file changed" and
    "the history is not here" are different answers - the first is a selection of nothing, the second
    is what `tests/changed-<version>.txt` exists for. The caller prints which one it got.
    """
    listed = subprocess.run(["git", "diff", "--name-only", revs], cwd=str(REPO), capture_output=True,
                            text=True, encoding="utf-8")
    if listed.returncode != 0:
        print(f"[rig-set] git diff {revs} answered {listed.returncode}: {listed.stderr.strip()}")
        return None
    return [line.strip() for line in listed.stdout.splitlines() if line.strip()]


def changed_plan(changed: list[str], *, budget_min: float = 10.0) -> dict:
    """The covering files for a diff, cheapest first - **every** one of them - as data, not as print.

    Split out of `changed_tests` (v0.3.34) because three callers need the *same* answer: the
    command line prints it, `--write` ships it as `tests/changed-<version>.txt`, and
    `--verify-parallel --selection changed` runs the shipped file both serially and under workers. A
    second implementation of "which tests cover this diff" is how the printed list and the shipped
    list would come to disagree - which is the one thing this release is asked to prove they do not.

    **A budget may not decide what is tested** (v0.3.35). Until this release the walk below stopped
    when `budget_min` was spent and printed the rest as *dropped*: on this release's diff that cut
    **118 covering files to 86**, so 32 test files that cover the change never ran on the rig. The
    trade was wrong in the direction that hides faults - a file left out is a test that cannot fail -
    and the fix for a long list is `-n 4 --dist loadfile`, not a shorter list. So `kept` is every
    covering file, nothing is dropped, and `over` names the files past the `budget_min` point (a
    reader should see how long the list is; the list is not cut to make it short). `budget_min` stays
    a parameter because the shipped file's header records it and `--budget-min` is still the knob.
    """
    profile = load_profile()
    costs_here = costs(profile)
    per_file: dict[str, float] = {}
    for node, value in costs_here.items():
        per_file[node.split("::", 1)[0]] = per_file.get(node.split("::", 1)[0], 0.0) + value
    test_files = sorted(TESTS.glob("test_*.py"))
    imports = {path: imports_of(path) for path in test_files}
    covering: dict[str, dict[str, str]] = {}
    for name in changed:
        if not name.endswith(".py"):
            continue                                  # a doc, a fixture, a .bat: no test names it
        module = _module_of(name)
        words = _stem_words(name)
        by_module = [f"tests/{path.name}" for path in test_files
                     if module in imports[path]
                     or any(imported.endswith("." + module.rsplit(".", 1)[-1])
                            and imported.rsplit(".", 1)[0] == module.rsplit(".", 1)[0]
                            for imported in imports[path])]
        if name.replace(os.sep, "/").startswith("tools/"):
            #: **A tool is imported by its own name** (v0.3.35). `tests/test_suite_budget.py`
            #: opens with `sys.path.insert(0, str(REPO / "tools")); import rig_set`, so the module
            #: `tools/rig_set.py` is reached as `rig_set` - and the two dotted-name rules above look
            #: for `tools.rig_set` and see nothing. A change to the tool that *writes these lists*
            #: was therefore covered by no test file at all, which is the same fault as a dropped
            #: covering test one step further back. Only for a file in `tools/`, where the name the
            #: test uses is the stem, and only as a whole import (`import rig_set`), not a suffix.
            stem = Path(name).stem
            by_module += [f"tests/{path.name}" for path in test_files
                          if stem in imports[path] and f"tests/{path.name}" not in by_module]
        by_name = [f"tests/{path.name}" for path in test_files
                   if path.name in by_module or words & _stem_words(path.name)]
        covering[name] = {hit: "imports it" for hit in by_module}
        covering[name].update({hit: "named after it" for hit in by_name})
    chosen: dict[str, set[str]] = {}
    for name, hits in covering.items():
        for hit, why in hits.items():
            chosen.setdefault(hit, set()).add(why)
    #: **A selection may not contain the file that runs it** (v0.3.34). `tests/test_parallel_selection.py`
    #: starts pytest on the shipped list; if the list named it, that run would collect the test, which
    #: starts pytest on the same list again — recursion with no end. Dropped here, in the plan, so the
    #: printed command, the budget arithmetic and the shipped file all say the same thing.
    order = sorted((hit for hit in chosen if hit != RECURSIVE_TEST),
                   key=lambda hit: (per_file.get(hit, 0.0), hit))
    #: **every covering file, in cost order** - the order is what a reader copies into a command, and
    #: a file is never removed to make the list fit a clock (see this function's docstring).
    kept = list(order)
    spent = sum(per_file.get(hit, 0.0) for hit in kept)
    #: which files are past the `budget_min` point, named and not removed: the list is long, and a
    #: reader is told *why* rather than handed a shorter list with no record of what left it.
    over: list[tuple[float, str]] = []
    running = 0.0
    for hit in kept:
        running += per_file.get(hit, 0.0)
        if running > budget_min * 60.0:
            over.append((per_file.get(hit, 0.0), hit))
    return {"changed": changed, "covering": covering, "per_file": per_file, "kept": kept,
            "spent": spent, "dropped": [], "over": sorted(over, reverse=True),
            "covering_tests": sorted(chosen), "budget_min": budget_min,
            "total": sum(per_file.get(hit, 0.0) for hit in chosen)}


def load_tests_in(files: list[str]) -> list[str]:
    """The `load`-marked tests inside a selection - the ones a worker may not share a machine.

    They measure the machine (a page's visit cost, a report's peak memory, a starved arm's own CPU),
    so their numbers are the machine's load and not the app's. Under `-n auto` on four cores they run
    beside three other workers and answer about *those*; `-m load` on a quiet PC is the run that
    answers the question, and `tests/RIG-SET.md` §7 already said so before this release.

    A selection entry is a **file or a node id** (v0.3.35): `read_list` accepts both, and a small
    pool named by node id - which is how `tests/test_parallel_selection.py` runs one cheap load test
    rather than a whole file - has to find the load test it names. `matching` already means "the whole
    file" for an entry with no `::` and "this test" for one with it, so one rule covers both.
    """
    profile = load_profile()
    policy = read_markers()
    return [name for name in nodeids(profile)
            if any(matching(entry, name) for entry in files) and "load" in marked(name, policy)]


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


#: The one test file that runs pytest on a shipped list, so no list may name it.
RECURSIVE_TEST = "tests/test_parallel_selection.py"


def write_changed(plan: dict, *, version: str, revs: str, path: Path | None = None) -> Path:
    """Ship a release's covering list, so the rig can run it from a zip with no history in it.

    This is the file `--from-file` and `--changed --from-file PATH --run` read. Its header carries the
    diff and the arithmetic so a reader can tell a list chosen from *this* release's diff from one that
    was carried over, and it names the one command that runs it both ways, so the file is the whole
    answer - not a list with the commands written somewhere else.

    The commands are named and not spelled out, because a `pytest -q <118 paths>` line inside a
    comment is 9 kB of the file and cannot be edited when one file leaves the covering set; the list
    below it *is* the argument, one path a line, and `read_list` reads it.
    """
    path = changed_file_for(version) if path is None else path
    #: **A shipped list may not contain the test that runs it** (v0.3.34). `test_parallel_selection.py`
    #: starts pytest on this very file, so shipping it here would make the rig's first run collect that
    #: test, which starts pytest on the same list, which collects it again — recursion with no end. The
    #: guard is by name and stated in the header, because a silent omission is one a later release would
    #: "fix" by adding the file back.
    kept = list(plan["kept"])
    recursive = RECURSIVE_TEST
    write_list(kept, path, [
        "# What this release changed, as the tests that cover it - shipped, because the rig has no .git.",
        "# Generated: `python tools/rig_set.py --changed REVS --write`. Do not edit by hand.",
        "#",
        f"# {len(kept)} test file(s) - every covering file except the one named below - {plan['spent']:.0f} s of",
        "# measured test time on the machine in tests/rig-set-durations.json. Nothing is left out",
        "# for time (v0.3.35): a covering file that does not run is a test that cannot fail.",
        f"# From: git diff {revs} --name-only, {len(plan['changed'])} file(s).",
        f"# Budget: {plan.get('budget_min', 10.0):g} minutes (`--budget-min`) - a warning point, not a",
        f"# cut: {len(plan.get('over') or [])} file(s) are past it and all of them are listed below.",
        "#",
        f"# {recursive} is left out on purpose: it starts pytest on this list, so shipping it here would",
        "# collect it, start pytest on the list, collect it again - recursion with no end.",
        "#",
        "# Run it - both arms, one command, no .git needed. **N is a call-time choice**:",
        "# `--jobs auto` is the default (one worker a core); 1, 2, 4, 6 or 8 name the same",
        "# tests and compare the same answers, only the wall clock moves. 4, 6 and 8 on the",
        "# rig (8 cores, 16 threads, 32 GB) are the three worth timing.",
        f"#   python tools/rig_set.py --changed --from-file {_shown(path)} --run --jobs N",
        "# That is `-n N --dist loadfile -m 'not load'` over this list (a file stays in one process,",
        "# which is what the per-file seconds above assume), then the load-marked tests serially:",
        "# they measure the machine, so they must not share it.",
        "# By hand the same two arms are:",
        "#   python -m pytest -q -n N --dist loadfile -m 'not load' <the test files below>",
        "#   python -m pytest -q -m load <only the files that carry a load test>",
    ])
    return path


def latest_changed_file() -> Path | None:
    """The newest `tests/changed-*.txt`, or `None` when no release has shipped one."""
    found = sorted(TESTS.glob("changed-*.txt"), key=lambda path: (path.stat().st_mtime_ns, path.name))
    return found[-1] if found else None


def _per_file_costs() -> dict[str, float]:
    """`file -> seconds` from the profile, for a selection that has only file names in it."""
    per_file: dict[str, float] = {}
    for node, value in costs(load_profile()).items():
        file = node.split("::", 1)[0]
        per_file[file] = per_file.get(file, 0.0) + value
    return per_file


def covering_plan(revs: str | None = None, *, budget_min: float = 10.0,
                  from_file: Path | None = None) -> dict | None:
    """The covering list a diff names - or a shipped one, read back - as the plan the prints use.

    Split out of `changed_tests` (v0.3.35) so that the command that *prints* the list and the
    command that *runs* it (`--changed --run`) build the same answer: two paths that compute "which
    tests cover this diff" are two answers that come to disagree, and this release's complaint is
    exactly a list that names fewer tests than the diff needs.

    `from_file` is the rig's path - its install has no `.git`, so the release ships
    `tests/changed-<version>.txt` and `--from-file` reads it - and `revs` is `git diff REVS`, the
    development path. `None` means "git could not answer and nothing was shipped to read instead".
    """
    if from_file is not None:
        #: a path on the command line is relative to where the command was typed; the documented
        #: spelling is `tests/changed-v0.3.35.txt` from the repo root, and this accepts the other one
        from_file = from_file if from_file.is_absolute() else (REPO / from_file)
        kept = read_list(from_file)
        print(f"[rig-set] the covering list as shipped in {_shown(from_file)}: "
              f"{len(kept)} entry(s)")
        #: the arithmetic of a shipped list is the *profile's* seconds for the files it names, so the
        #: two ways of asking (`--changed`, which chose them, and `--from-file`, which reads them) print
        #: the same number - a shipped list whose arithmetic nobody can re-add is a list nobody can check.
        per_file = _per_file_costs()
        spent = sum(per_file.get(name, 0.0) for name in kept)
        plan = {"changed": [], "covering": {name: {} for name in kept}, "per_file": per_file,
                "kept": kept, "dropped": [], "over": [], "covering_tests": kept,
                "budget_min": budget_min, "spent": spent, "total": spent}
        print(f"[rig-set] shipped: {len(kept)} entry(s), {spent:.0f} s of measured test "
              f"time on this machine's scale - every one of them runs")
        return plan
    changed = changed_diff(revs or "")
    if changed is None:
        shipped = latest_changed_file()
        print(f"[rig-set] this install cannot answer `git diff {revs}` - run the release's shipped "
              f"list instead: `--from-file {_shown(shipped) if shipped else 'tests/changed-vX.Y.Z.txt'}`"
              f", or `python tools/rig_set.py --changed REVS` in a clone that has the history")
        return None
    plan = changed_plan(changed, budget_min=budget_min)
    for name, hits in plan["covering"].items():
        listed_hits = sorted(hits.items())
        shown = ", ".join(f"{Path(hit).name} ({why})" for hit, why in listed_hits[:8])
        more = f", ... and {len(listed_hits) - 8} more" if len(listed_hits) > 8 else ""
        print(f"  {name} -> {shown or 'no test imports it or is named after it'}{more}")
    print(f"\ncovering: {len(plan['covering_tests'])} test file(s) cover the diff, {plan['total']:.0f} s "
          f"of measured test time here; {len(plan['kept'])} of them are shipped ({plan['spent']:.0f} s)")
    return plan


def print_covering_commands(plan: dict, *, jobs: str = "auto", dist: str | None = None) -> None:
    """The commands a covering list is run with: the workers' arm, then the load tests alone.

    `run:`/`work:`/`alone:` are the three lines a person copies, and `both:` is the one command that
    runs the first two in that order and says what each test answered - the file `--write` ships names
    it too, because a list with its command written elsewhere is a list nobody can run.

    `-n {jobs} --dist {dist}` and not one run over everything: the load-marked tests measure the
    machine (a page visit's cost, a report's peak memory), so under workers they answer about the
    other workers. `loadfile` and not xdist's default `load`, because the per-file seconds the list
    prints are a *file's* seconds and a file has to stay in one process for them to describe the run.
    """
    dist = DIST if dist is None else dist
    if not plan["kept"]:
        print("[rig-set] the covering list is empty: nothing to run")
        return
    files = " ".join(plan["kept"])
    alone = load_tests_in(plan["kept"])
    print("run:  python -m pytest -q " + files)
    print(f"work: python -m pytest -q -n {jobs} --dist {dist} -m 'not load' {files}")
    if alone:
        carriers = " ".join(sorted({name.split("::", 1)[0] for name in alone}))
        print(f"alone: python -m pytest -q -m load {carriers}   "
              f"({len(alone)} load-marked test(s): they measure the machine, so they run alone)")
    else:
        print("alone: nothing to leave out - no test in this selection is marked `load`")
    print("both: python tools/rig_set.py --changed --from-file <this list> --run "
          f"--jobs {jobs}   (runs `work:` and then `alone:` above, and names every test that did not pass)")


def report_answers(answers: dict[str, str]) -> list[str]:
    """Name the tests whose answer was not `passed`, `skipped` or `xfailed`; return them.

    A run's terminal line counts, and a count is not a name: the rig's evening is spent looking for
    the one test behind "12 failed". `--junitxml` already wrote the names, so they are printed here -
    `answers` is what `junit_answers` read.
    """
    bad = sorted(name for name, answer in answers.items()
                 if answer not in ("passed", "skipped", "xfailed"))
    for name in bad[:20]:
        print(f"[rig-set]   {answers[name]}: {name}")
    if len(bad) > 20:
        print(f"[rig-set]   ... and {len(bad) - 20} more that did not pass")
    return bad


def run_covering(entries: list[str], *, jobs: str = "auto", dist: str | None = None) -> int:
    """Run a covering selection the two ways the rig must, and report each arm by name.

    **Why two runs and not one.** The `load`-marked tests measure the machine, not the app, so they
    are the one group a worker may not share: the first arm is `-n {jobs} --dist {dist} -m 'not load'`
    over the whole selection, and the second is `-m load` over the tests the first arm left out,
    serially on a quiet machine. That is the same split `--verify-parallel` makes, and it is what
    `tests/RIG-SET.md` §7 documents.

    **Why the selection and not a slice of it.** Every entry handed here is run by one arm or the
    other - there is no third bucket - so the list the caller printed is the list that ran. An entry
    that is a node id (a small pool, which is how the test of this function keeps it cheap) and an
    entry that is a file are both fine: `-m 'not load'` and `-m load` decide between them.

    Returns 0 only when both arms answered cleanly: no test `failed`/`error`ed, and no arm exited
    with anything but 0 or pytest's 5 ("no tests collected", which is what `-m 'not load'` answers
    for a selection that is entirely load-marked).
    """
    dist = DIST if dist is None else dist
    alone = load_tests_in(entries)
    #: the second arm names the files that carry a load test (`-m load <4 files>`, the rig's own
    #: form), unless the selection is written as node ids - then it names exactly those tests, so a
    #: pool of three cheap ids does not drag in a whole file's load tests.
    files_only = all("::" not in entry for entry in entries)
    load_targets = (sorted({name.split("::", 1)[0] for name in alone}) if (alone and files_only)
                    else list(alone))
    print(f"[rig-set] arm 1: python -m pytest -q -n {jobs} --dist {dist} -m 'not load' "
          f"<the {len(entries)} selection entr{'y' if len(entries) == 1 else 'ies'}>")
    code_par, answers_par, wall_par, tail_par = run_with_answers(entries, jobs=jobs, dist=dist,
                                                                 marks="not load")
    print(f"[rig-set] -n {jobs} --dist {dist} -m 'not load': {tail_par}   ({wall_par:.1f} s wall)")
    bad = report_answers(answers_par)
    code_load, answers_load, wall_load, tail_load = 0, {}, 0.0, ""
    if load_targets:
        print(f"[rig-set] arm 2 (serial): python -m pytest -q -m load {' '.join(load_targets)}")
        code_load, answers_load, wall_load, tail_load = run_with_answers(load_targets, marks="load")
        print(f"[rig-set] -m load (serial): {tail_load}   ({wall_load:.1f} s wall)")
        bad += report_answers(answers_load)
    else:
        print("[rig-set] arm 2: nothing to run - no test in this selection is marked `load`")
    ran = len(answers_par) + len(answers_load)
    clean = not bad and code_par in (0, 5) and code_load in (0, 5)
    print(f"[rig-set] the covering list ran {ran} test(s): {len(answers_par)} under -n {jobs}, "
          f"{len(answers_load)} alone")
    print("[rig-set] every arm exited cleanly and every test passed, skipped or xfailed" if clean
          else f"[rig-set] THE COVERING LIST DID NOT PASS - arms exited {code_par} and {code_load}, "
               f"and {len(bad)} test(s) are named above")
    return 0 if clean else 1


def changed_tests(revs: str | None = None, *, budget_min: float = 10.0, write: bool = False,
                  version: str | None = None, from_file: Path | None = None,
                  jobs: str = "auto", dist: str | None = None) -> int:
    """Print the test files covering a diff (or a shipped list) and the commands that run them.

    The specification's (b): *"a command that takes the release's changed files (`git diff
    <last-release>..HEAD --name-only`) and names the tests covering them, so the rig runs those plus
    the rig set."* Two tiers, because a module is reached two ways in this tree:

    * **the module** - the test files whose imports name it (`imports_of`), which is the precise half;
    * **the name** - test files that share a word with the changed file's name (`laps/facts.py` ->
      `test_k1_facts.py`), because half this suite is named after what it is about and not after what
      it imports.

    **Every covering file is named** (v0.3.35): `--budget-min` no longer cuts the list, it says
    where the list is *long* and is printed with the number of files past that point. The rig's
    complaint is the rule: a budget must not decide what is tested, because a file left out is a test
    that cannot fail - and `-n JOBS --dist loadfile` is the answer to a long list.

    **The selection is a list of files, and the list is what both arms name** (v0.3.34): the
    `work:` line is the file list under `-n {jobs} --dist loadfile` with `-m 'not load'`, and the
    `alone:` line is those load-marked tests on their own, because a `-n auto` run that includes them
    reports the workers' load as the app's cost. `--run` runs those two arms in that order
    (`run_covering`); the `both:` line is that one command.

    **`--write` ships it** as `tests/changed-<version>.txt` and `--from-file` reads a shipped one, for
    the rig, whose install has no `.git` for `git diff` to answer from.

    The standing set is named at the end: the answer is always both.
    """
    plan = covering_plan(revs, budget_min=budget_min, from_file=from_file)
    if plan is None:
        return 2
    if write:
        shipped = write_changed(plan, version=version or changed_version(), revs=revs or "")
        print(f"[rig-set] wrote {_shown(shipped)}: {len(plan['kept'])} test file(s)")
    print_covering_commands(plan, jobs=jobs, dist=dist)
    if plan["over"]:
        print(f"long: {plan['spent']:.0f} s of tests on this machine's scale, past the "
              f"{plan['budget_min']:.0f}-minute point by "
              f"{plan['spent'] - plan['budget_min'] * 60.0:.0f} s - every one of them is shipped, "
              f"because a file left out is a test that cannot fail; `-n {jobs} --dist loadfile` is "
              f"what makes the run short")
    print("and:  python -m pytest -q -m rig          (the standing set, ten minutes on the rig)")
    return 0


def changed_run(revs: str | None = None, *, budget_min: float = 10.0, write: bool = False,
                version: str | None = None, from_file: Path | None = None,
                jobs: str = "auto", dist: str | None = None) -> int:
    """`--changed --run`: print the covering list, run it the two ways the rig must, report each arm.

    **The rig's command did not run at all** (v0.3.35). `RIG-STEPS.md` names
    `python tools/rig_set.py --changed --from-file tests/changed-v0.3.34.txt --run` and argparse
    answers `error: argument --changed: expected one argument` - `--changed` demanded a revision and
    `--run` was read only under `--verify-parallel`, so the one command that would have run the
    release's covering list on the rig could not be typed. Both are fixed at the option: `--changed`
    takes no value (then the release's shipped list is the selection) and `--run` runs it.

    The two arms are `run_covering`'s: workers with the load tests left out, then the load tests
    alone. The list is printed first, so the log says which files were run as well as what they said.
    """
    plan = covering_plan(revs, budget_min=budget_min, from_file=from_file)
    if plan is None:
        return 2
    if write:
        shipped = write_changed(plan, version=version or changed_version(), revs=revs or "")
        print(f"[rig-set] wrote {_shown(shipped)}: {len(plan['kept'])} test file(s)")
    print_covering_commands(plan, jobs=jobs, dist=dist)
    if not plan["kept"]:
        return 2
    return run_covering(plan["kept"], jobs=jobs, dist=dist)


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
    #: **a red run keeps its own words** (v0.3.35): `run_pytest` captures pytest's whole output, and
    #: this function used to keep the last line of it — so two covering runs that went red named the
    #: test and lost the assertion ("<the test> failed" and nothing about *where*). The traceback is
    #: in that output and in the JUnit file, so a red arm prints the one and keeps the other.
    red = code not in (0, 5) or any(answer not in ("passed", "skipped", "xfailed")
                                     for answer in answers.values())
    if red:
        print(f"[rig-set] this run did not pass; its own words follow, and its JUnit results are kept:\n"
              f"[rig-set]   {xml}\n{output[-20000:]}")
    else:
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
                        f"{_shown(path) if path else 'no tests/changed-*.txt'})")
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


# --------------------------------------------------------------------------------------------------

def _shown(path: "Path") -> "Path":
    """A path as a message prints it: inside the app folder by its place there, otherwise whole.

    LOCAL FIX L34 (rig 2026-12-10): `relative_to(REPO)` raised `ValueError` for a file outside the
    app folder — on the rig a list in the temp folder on `C:` while the app is on `D:`, which is what
    `tests/test_parallel_selection.py` hands the command.
    """
    try:
        return Path(path).relative_to(REPO)
    except ValueError:
        return Path(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The rig set: select it, time it, check its budget.")
    parser.add_argument("--select", action="store_true", help="rewrite tests/rig-set.txt")
    parser.add_argument("--check", action="store_true", help="print the arithmetic; exit 1 if over")
    parser.add_argument("--measure", action="store_true", help="time the set where it runs, record it")
    parser.add_argument("--all", action="store_true", help="with --measure: the whole suite's profile")
    parser.add_argument("--missing", action="store_true",
                        help="with --measure: only the must-have tests the profile has never timed")
    parser.add_argument("--marks", action="store_true", help="rewrite tests/markers.txt")
    parser.add_argument("--smoke", action="store_true", help="rewrite tests/smoke.txt")
    parser.add_argument("--changed", nargs="?", const="", metavar="REVS",
                        help="name the tests covering git diff REVS; with no REVS, read the release's "
                             "shipped list (tests/changed-<version>.txt)")
    parser.add_argument("--write", action="store_true",
                        help="with --changed: ship the list as tests/changed-<version>.txt")
    parser.add_argument("--version", metavar="V", help="with --changed --write: the release's version")
    parser.add_argument("--from-file", metavar="PATH",
                        help="with --changed: read a shipped covering list instead of asking git")
    parser.add_argument("--budget-min", type=float, default=10.0,
                        help="with --changed: the point at which the covering list is reported as "
                             "long (10 minutes) - it never drops a file to fit it")
    parser.add_argument("--verify-parallel", action="store_true",
                        help="collect a selection serially and with -n auto, and compare the names")
    parser.add_argument("--selection", default="smoke", choices=("smoke", "rig", "changed", "all"),
                        help="with --verify-parallel: which selection to compare (smoke)")
    parser.add_argument("--run", action="store_true",
                        help="with --verify-parallel: run both ways and compare what each test said; "
                             "with --changed: run the covering list under workers without the load "
                             "tests, then the load tests serially")
    parser.add_argument("--parallel-only", action="store_true",
                        help="with --verify-parallel --run: only the workers' arm (the serial one is "
                             "the expensive half; `--measure` is what times it)")
    parser.add_argument("--changed-file", metavar="PATH",
                        help="with --verify-parallel --selection changed: the list to run (newest "
                             "tests/changed-*.txt)")
    parser.add_argument("--jobs", default="auto",
                        help="with --verify-parallel or --changed --run: -n JOBS (auto)")
    parser.add_argument("--dist", default=DIST,
                        help=f"with --verify-parallel or --changed --run: xdist's distribution ({DIST})")
    parser.add_argument("--drop", nargs="+", metavar="NODEID", help="remove tests from the set")
    parser.add_argument("extra", nargs="*", help="extra arguments for pytest")
    args = parser.parse_args(argv)

    if args.verify_parallel:
        return verify_parallel(args.selection, run=args.run, jobs=args.jobs, dist=args.dist,
                               parallel_only=args.parallel_only,
                               changed_file=Path(args.changed_file) if args.changed_file else None)
    if args.changed is not None:
        #: `--changed` with no value is the rig's spelling (v0.3.35): its install has no `.git`,
        #: so the release's shipped list *is* the selection, and naming the file every time is one more
        #: thing to get wrong. `--from-file` still wins when it is given.
        from_file = Path(args.from_file) if args.from_file else None
        revs = args.changed or None
        if revs is None and from_file is None:
            from_file = latest_changed_file()
            if from_file is not None:
                print(f"[rig-set] --changed names no REVS: reading the release's shipped list "
                      f"{_shown(from_file)} (name a diff, `--changed A..B`, to compute one)")
        run_it = changed_run if args.run else changed_tests
        return run_it(revs, budget_min=args.budget_min, write=args.write, version=args.version,
                      from_file=from_file, jobs=args.jobs, dist=args.dist)
    if args.run:
        print("[rig-set] --run has nothing to run: it needs a selection, and there are two - "
              "`--changed [REVS] --run` runs the release's covering list (add `--from-file PATH` on an "
              "install with no .git), and `--verify-parallel --selection smoke|rig|changed --run` "
              "runs that selection both ways and compares. Nothing was run.")
        return 2
    profile = load_profile()
    if args.smoke:
        chosen = select_smoke(profile)
        write_smoke(chosen, profile)
        print(f"[rig-set] wrote {_shown(SMOKE)}: {len(chosen)} tests, "
              f"{total_of(chosen, profile):.1f} s of {SMOKE_BUDGET_S:.0f} s")
        if not chosen:
            print("[rig-set] nothing selected: is tests/rig-set-durations.json empty?")
            return 1
        return 0
    if args.marks:
        slow = write_markers(profile)
        print(f"[rig-set] wrote {_shown(MARKERS)} ({len(windows_only_tests())} "
              f"windows-only, {len(LOAD)} load, {slow} slow)")
        return 0
    if args.drop:
        chosen = [name for name in read_rig_set() if name not in set(args.drop)]
        write_rig_set(chosen, profile)
        print(f"[rig-set] {len(chosen)} tests, {total_of(chosen, profile):.1f} s of {BUDGET_S:.0f} s")
        return 0
    if args.measure:
        if args.missing:
            return measure_missing()
        return measure(whole=args.all, extra=args.extra)
    if args.select:
        #: a renamed test leaves its old id in the profile, and `select` would put a name in the set
        #: that nothing collects (`conftest.py` then asks the reader to run this command, for ever).
        gone = prune(profile)
        if gone:
            PROFILE.write_text(json.dumps(profile, indent=0, sort_keys=True) + "\n",
                               encoding="utf-8")
            print(f"[rig-set] dropped {len(gone)} id(s) the tree no longer has from "
                  f"{_shown(PROFILE)}: {gone[:4]}")
        chosen = select(profile)
        write_rig_set(chosen, profile)
        print(f"[rig-set] {len(chosen)} tests, {total_of(chosen, profile):.1f} s of {BUDGET_S:.0f} s "
              f"(+ {STARTUP_S:.0f} s start-up)")
        return 0
    measured = json.loads(MEASURED.read_text(encoding="utf-8")) if MEASURED.exists() else None
    answer = check(profile, measured=measured)
    print(f"[rig-set] {len(answer['chosen'])} tests, {answer['spent']:.1f} s + {STARTUP_S:.0f} s "
          f"start-up against {BUDGET_S:.0f} s")
    for key in ("missing", "stale", "must_missing"):
        if answer[key]:
            print(f"[rig-set] {key}: {answer[key]}")
    if answer["over"]:
        print(f"[rig-set] OVER by {answer['over']:.1f} s")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
