"""The standing set's ten minutes, as a test - and the four things that would let it grow back.

**The driver, v0.3.32:** *"we can restart all tests again over and over ... what will happen when we
reach version 5? i will have to sit whole day doing nothing waiting for the tests?"* The suite is
2,245 tests and 2:58 on their PC, it has gained about 60 tests and seven minutes a release since v0.3.14,
and the answer of v0.3.32 is two lists: `tests/rig-set.txt` (what the driver runs on every release, **under
ten minutes**, selected from measurements by `tools/rig_set.py`) and `--changed` (what a release's
diff needs). This file is the *budget*, and it is the reason the set cannot quietly grow back to three
hours: the arithmetic is checked by the suite on every run, for the price of reading two JSON files.

**What it asserts, and what each failure means for the release.**

* **the total** - the recorded durations of the set, on this machine's scale, plus the start-up, are
  inside `BUDGET_S`; when they are not, the message names the tests to move out, and
  `python tools/rig_set.py --drop <nodeid>...` is the fix;
* **every test in the set has been timed** - an untimed test is a test nobody has decided about, and
  the fix is `--measure`;
* **the set is what a fresh selection produces** - a hand edit, or a profile that moved under it, must
  not be able to pass: `--select` is the one command that writes the set;
* **every item's acceptance test is measured, and in the set** - a release that adds
  `tests/test_facts_version.py` and never times it has left the standing set not covering that
  item, which is the failure the driver would pay for; `--measure --missing` is the fix;
* **the budget has teeth** - `select` refuses a profile that cannot fit, in a sentence that names the
  tests, so "the budget is itself a test" is a fact about the code and not a hope about the file;
* **the markers are registered and apply** - `slow`, `load`, `windows-only` and `rig` via
  `pytestconfig.getini("markers")`, and the bracket bug that made a marked test silently unmarked is
  pinned by its own case;
* **`--durations=30` is in force** - the specification's (f) is "every release", and a release whose `pytest.ini`
  lost that line is a release with no numbers for the next selection.

**What it cannot assert.** Whether the ten minutes hold on the rig: these are one machine's seconds,
scaled by the profile's own factor (4.0 - the rig's 4.7 s per test against the development machine's 1.1 s), and
`python tools/rig_set.py --measure` on their PC replaces the estimate with the number the driver measured. The
rig's run is the only thing that can say yes to the ten minutes; what is checked here is that the set
is inside them on the arithmetic we have, and that nothing can grow it without being noticed.
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import rig_set  # noqa: E402  (the tool is the subject: the budget has to be the same arithmetic)


@pytest.fixture(scope="module")
def profile() -> dict:
    """The recorded durations - every test's own seconds, from `tools/rig_set.py --measure --all`."""
    path = REPO / "tests" / "rig-set-durations.json"
    assert path.is_file(), (
        "tests/rig-set-durations.json is missing: the standing set has no arithmetic without it. "
        "Run `python tools/rig_set.py --measure --all` where the suite runs (an hour here; it is the "
        "release's own profile) or restore the file from the release.")
    return rig_set.load_profile(path)


@pytest.fixture(scope="module")
def measured() -> dict | None:
    """The rig's own timing of the set, when the driver has run `--measure` there."""
    path = REPO / "tests" / "rig-set-measured.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def test_the_standing_set_fits_in_its_ten_minutes(profile: dict, measured: dict | None) -> None:
    """The rig set's own time, and the sentence to read when it does not fit.

    The numbers: the set's recorded durations (or the rig's measurement of the set, when the file is
    theirs), plus `STARTUP_S` - pytest's start, the collection and the session fixture, which are 4 s
    here and are budgeted at 30 because the rig's disk is not this one's. Over the budget, the ten
    most expensive tests are printed with their seconds: moving *those* out is the whole fix, and
    `--drop` does it in one command.
    """
    answer = rig_set.check(profile, measured=measured)
    assert not answer["missing"], (
        f"tests/rig-set.txt names {len(answer['missing'])} test(s) with no recorded duration: "
        f"{answer['missing'][:6]} - an untimed test is a test nobody decided about. Run "
        f"`python tools/rig_set.py --select` after `--measure`.")
    assert not answer["stale"], (
        f"the standing set is not what the measurements select: {len(answer['stale'])} difference(s), "
        f"{answer['stale'][:6]}. The set is generated - run `python tools/rig_set.py --select` "
        f"(it drops the cheapest tests to stay inside the budget, and refuses if the must-haves alone "
        f"are over).")
    worst = sorted(((profile["seconds"].get(name.split("::")[0], {}).get(name.split("::", 1)[1], 0.0),
                     name) for name in answer["chosen"]), reverse=True)[:10]
    assert not answer["over"], (
        f"the standing set costs {answer['spent']:.1f} s of tests + {rig_set.STARTUP_S:.0f} s "
        f"start-up, over the {rig_set.BUDGET_S:.0f} s budget by {answer['over']:.1f} s. The ten "
        f"most expensive tests to move out: "
        + "; ".join(f"{value:.1f} s {name}" for value, name in worst)
        + " - `python tools/rig_set.py --drop <nodeid>...` writes the set without them.")
    print(f"\n[budget] {len(answer['chosen'])} tests, {answer['spent']:.1f} s of test time + "
          f"{rig_set.STARTUP_S:.0f} s start-up, of {rig_set.BUDGET_S:.0f} s"
          + (" (the rig's own measurement)" if measured and
             measured.get("machine_platform") == rig_set.PLATFORM else " (scaled from the profile)"))


def test_every_item_s_acceptance_test_is_in_the_standing_set(profile: dict) -> None:
    """`MUST`: an item whose mark is not in the set is an item nobody would notice breaking.

    The specification's five items each end in a mark the rig checks, and each item has the test that is
    that mark's in-suite half - the version-key fixture, the budget, the store, the hold, the
    speed targets. This asserts every `MUST` pattern in `tools/rig_set.py` matched a measured test that
    the set actually contains: a new file that nobody has timed fails here, by name, with the one
    command that fixes it (`--measure --missing`, which runs only that file and merges its numbers).
    """
    known = rig_set.costs(profile, platform=profile.get("machine_platform"))
    chosen = rig_set.read_rig_set()
    untimed = [pattern for pattern in rig_set.MUST
               if (REPO / pattern.split("::", 1)[0]).is_file()
               and not any(rig_set.matching(pattern, name) for name in known)]
    #: and a *file* whose tests are only partly timed is the same hole one test wide: the cheap three
    #: of seven look measured, so the four nobody decided about would never be in the set.
    thin = [file for file in (REPO / "tests").glob("test_*.py")
            if any(rig_set.matching(pattern, f"tests/{file.name}::x") for pattern in rig_set.MUST)
            and not any(rig_set.matching(f"tests/{file.name}", name) for name in known)]
    assert not thin, (
        f"a must-have file has no timed test at all: {thin[:4]} - run "
        f"`python tools/rig_set.py --measure --missing`, then `--select`.")
    absent = [pattern for pattern in rig_set.MUST
              if (REPO / pattern.split("::", 1)[0]).is_file()
              and not any(rig_set.matching(pattern, name) for name in chosen)]
    assert not untimed, (
        f"these must-have test files are not in the profile, so the standing set cannot cover the "
        f"item they belong to: {untimed}. Run `python tools/rig_set.py --measure --missing`, "
        f"then `--select`.")
    assert not absent, (
        f"these must-have patterns are measured but not in tests/rig-set.txt: {absent}. Run "
        f"`python tools/rig_set.py --select` - and if it answers that the must-haves alone are over "
        f"the budget, that is the release's real problem: move tests out of MUST first.")


def test_a_renamed_test_is_dropped_before_the_set_can_name_it(profile: dict) -> None:
    """A test renamed between releases must not stay in the profile — or in the standing set.

    `--measure --missing` only merges, so a renamed test's old node id keeps its measured seconds and
    stays one of the cheapest entries of its file; `select` then writes a name nothing collects into
    `tests/rig-set.txt`, and `tests/conftest.py` prints, on every run, that the set names a test that
    no longer exists — with `--select` as the remedy, which is the command that wrote it. v0.3.32:
    a change renamed `test_the_listener_adds_one_thread_and_no_process` to `..._three_threads_...`.

    The world here is the profile in memory, so the assertion is about the arithmetic and not about
    which names this app folder happens to carry.
    """
    phantom = "tests/test_synth_phantom.py::test_renamed_away"
    #: a copy: the fixture is module-scoped, and a phantom left in it would change every test after
    volume = copy.deepcopy(profile)
    assert volume["seconds"], "the profile is empty"
    #: **the phantom's file goes first**, and v0.3.33 is why: `select` walks the profile's files in
    #: order, one test per file per pass, and stops at `MAX_TESTS` (400). The profile's own files fill
    #: that count, so a phantom appended to the end of the dict is never reached and this test fails
    #: for a reason that has nothing to do with `prune` — measured after the release's two new must-have
    #: files (the version fixture and the speed budget) added 21 tests to `MUST`. The assertion is
    #: about the arithmetic, so the phantom is put where the walk cannot miss it.
    volume["seconds"] = {"tests/test_synth_phantom.py": {"test_renamed_away": 0.001},
                         **volume["seconds"]}
    #: the cheapest test of a file is the first one the walk takes: without the prune, this is the name
    assert phantom in rig_set.select(volume), "the fixture did not put the phantom where it must be"
    dropped = rig_set.prune(volume, present={name for name in rig_set.nodeids(volume)
                                             if name != phantom})
    assert dropped == [phantom], dropped
    assert phantom not in rig_set.nodeids(volume)
    assert phantom not in rig_set.select(volume), "a pruned id was selected anyway"


def test_the_budget_refuses_a_set_that_cannot_fit(profile: dict) -> None:
    """The budget has teeth: ten thousand must-have tests cannot be selected silently.

    Without this, `select` would be a function that always answers a set, and a release that doubled an
    item's acceptance file would still get a green file - the set would simply be squeezed and
    nobody would read the arithmetic. The refusal is an exception that names the number, and `check`
    carries it (`answer["refusal"]`) so the command line says the same sentence. The synthetic profile
    is the shape a real one has when `MUST` grows: a list of tests that cannot fit.
    """
    with pytest.raises(rig_set.SetRefused) as refused:
        rig_set.select(profile, must=("tests/synthetic.py",), count_tests=10_000)
    said = str(refused.value)
    assert "over the" in said and "budget" in said, said
    assert "synthetic" in said, f"the refusal does not name what has to leave: {said}"
    answer = rig_set.check(profile)
    assert "over the" in answer["refusal"], answer["refusal"]


def test_a_parametrised_id_with_a_bracket_is_matched_exactly(profile: dict) -> None:
    """The marker bug this release found: `fnmatch` reads `[...]` as a character class.

    Half this suite's nodeids are parametrised with a bracket -
    `...[2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2_4]` - and `fnmatch` read
    the bracket as "one of these characters", so a `slow` line naming such a test matched *nothing*:
    measured here, 54 tests over eight seconds and 41 of them marked. The pattern is a literal with
    `*`/`?` as the only wildcards, and this pins it.
    """
    nodeid = ("tests/test_example.py::test_a_lap[2026-11-29_1603_ams2_nurburgring-2020_"
              "formula-hitech-gen1-model3-2_4]")
    assert rig_set.matching(nodeid, nodeid), "an exact nodeid does not match itself"
    assert not rig_set.matching("tests/test_example.py::test_a_lap[2026-11-29_1603_ams2_nurburgring-"
                                "2020_formula-hitech-gen1-model3-2_5]", nodeid), (
        "two parametrisations were told apart by fnmatch's character class, not by their text")
    assert rig_set.matching("tests/test_example.py::test_a_*", nodeid), "a `*` pattern stopped matching"
    assert not rig_set.matching("tests/test_example.py::test_b_*", nodeid), "the file part is not checked"
    # and the policy really does name the bracketed tests it measured: every measured test at or over
    # the threshold carries `slow`, which is also what `-m slow` collects.
    over = [name for name, value in rig_set.costs(profile,
                                                  platform=profile.get("machine_platform")).items()
            if value >= rig_set.SLOW_S]
    policy = rig_set.read_markers()
    unmarked = [name for name in over if "slow" not in rig_set.marked(name, policy)]
    assert not unmarked, (
        f"{len(unmarked)} test(s) measured at or over {rig_set.SLOW_S:.0f} s carry no `slow` marker: "
        f"{unmarked[:5]} - a marker that silently does not apply is worse than no marker. Run "
        f"`python tools/rig_set.py --marks`.")


def test_the_markers_are_registered_and_the_durations_are_recorded_every_round(
        pytestconfig) -> None:
    """`pytest.ini`'s half: the four groups exist, and `--durations=30` is in force on every run.

    Both are one line in a file, which is exactly why they are asserted: the specification's (c) is satisfied
    only if `-m slow`/`-m load`/`-m windows-only`/`-m rig` run their group without a warning, and
    its (f) only if the next release has this release's thirty slowest without anyone remembering to pass
    a flag. A `pytest.ini` that loses either line fails here instead of in the rig's log.
    """
    registered = " ".join(pytestconfig.getini("markers") or ())
    for marker in ("slow:", "load:", "windows-only:", "rig:"):
        assert marker in registered, (
            f"pytest.ini does not register `{marker.rstrip(':')}`: `-m {marker.rstrip(':')}` would run "
            f"with a warning and the group is not a group. Registered: {registered!r}")
    addopts = (REPO / "pytest.ini").read_text(encoding="utf-8")
    assert "--durations=30" in addopts, (
        f"pytest.ini does not carry `--durations=30`: the specification's (f) is every release, and `addopts` "
        f"is where that lives. A command line may override it for one run - `tools/rig_set.py "
        f"--measure` asks for every duration it can get, `--durations=0` - which is why this reads the "
        f"file and not the option (the option was {pytestconfig.getoption('durations')} here)")
    policy = {marker for marker, _pattern in rig_set.read_markers()}
    assert {"slow", "load", "windows-only"} <= policy, policy


def test_this_file_is_in_the_standing_set(request) -> None:
    """The set is applied by `tests/conftest.py`, and this test is *in* it - so the hook is proved.

    `pytest -m rig` is the rig's command. If the hook that reads `tests/rig-set.txt` stopped applying
    the marker, `-m rig` would collect nothing and the rig would report a green ten-minute run that ran
    no tests at all. This test is its own witness: it is a must-have, so the set contains it, so it
    carries `rig` here - and a run of `-m rig` collects it.
    """
    marks = {marker.name for marker in request.node.iter_markers()}
    assert "rig" in marks, (
        f"this test is a must-have and does not carry the `rig` marker (it carries {sorted(marks)}): "
        f"tests/conftest.py's collection hook did not apply tests/rig-set.txt - `pytest -m rig` would "
        f"then run nothing")


def test_the_changed_command_names_the_tests_a_diff_can_break() -> None:
    """The specification's (b) on a real diff: a changed source file is named by the tests that read it.

    The command is what the rig runs between releases - *"run what the change touched"* - and it is
    `git diff <last-release>..HEAD --name-only` piped into a mapping from a source file to the tests
    whose text names it. Run here against this repository's own last commit, on the file list it
    touched, so the mapping is measured and not described: `core/` must reach `tests/`, and the
    standing set must be named at the end of the answer because the answer is always both.
    """
    if not (REPO / ".git").exists():
        pytest.skip("this copy of the tree has no .git (the rig's install has none): "
                    "`--changed` is a development command and reads the history we have")
    diff = subprocess.run(["git", "rev-parse", "--verify", "HEAD~1"], cwd=str(REPO),
                          capture_output=True, text=True, encoding="utf-8")
    if diff.returncode != 0:
        pytest.skip("this repository has one commit, so there is no previous release to diff against")
    answer = rig_set.changed_tests("HEAD~1..HEAD")
    assert answer == 0, f"`--changed HEAD~1..HEAD` answered {answer}"
    # and the one property that matters: a core module is covered by at least one test file
    touched = subprocess.run(["git", "diff", "--name-only", "HEAD~1..HEAD"], cwd=str(REPO),
                             capture_output=True, text=True, encoding="utf-8").stdout.split()
    sources = [name for name in touched if name.startswith(("core/", "laps/", "analysis/", "ingest/"))
               and name.endswith(".py")]
    if not sources:
        pytest.skip("this release touched no source file: the mapping has nothing to name")
    for name in sources:
        module = rig_set._module_of(name)
        named = [path for path in sorted((REPO / "tests").glob("test_*.py"))
                 if module in rig_set.imports_of(path)]
        assert named, (
            f"{name} ({module}) is imported by no test file: a change there would run nothing but the "
            f"standing set, and `--changed` would say so. If that is right, this test's subject has "
            f"moved and the mapping needs a rule for it")
