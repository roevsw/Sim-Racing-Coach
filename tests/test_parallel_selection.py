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

**And a budget may not decide what is tested** (v0.3.35). The covering list used to be cut to a
ten-minute budget - 118 covering files to 86 on this release's own diff - and the command the rig was
told to run could not be typed at all (`--changed --from-file ... --run` answered `argument
--changed: expected one argument`). So this file also pins what replaced it: `changed_plan` names
every covering file at a *zero*-minute budget, and `--changed --from-file PATH --run` runs the list
under `-n 4 --dist loadfile -m 'not load'` and then the load tests serially - the flags are asserted
against the arguments the run is given, and one small pool is really run both ways.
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

#: `pytest-xdist` is a *test* requirement (`requirements-dev.txt`), so an app folder that has not
#: installed it still runs the suite: the three proofs that need two worker processes skip, with the
#: command that installs it, and the two that read the lists run everywhere.
HAS_XDIST = importlib.util.find_spec("xdist") is not None
needs_xdist = pytest.mark.skipif(
    not HAS_XDIST, reason="pytest-xdist is not installed (pip install -r requirements-dev.txt): "
                          "the two-worker half of this file cannot run")

#: The pool the end-to-end test really runs: two cheap files and **one load-marked test by node id**,
#: so both arms have something to do and neither costs the suite a minute. The load test is named as
#: a node id on purpose: the second arm then runs exactly it, instead of every load test in its file.
SMALL_POOL = (
    "tests/test_f6_probe.py",
    "tests/test_corner_geometry.py",
    "tests/test_g54_page_visit.py::test_a_lap_recorded_before_a_channel_does_not_rebuild_its_store_on_every_page",
)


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

    The shipped file is what the rig runs, and its header names the diff it came from. Four
    assertions, and they are the four ways such a file rots: a path in it that no longer exists (a
    test renamed after the release), a header that claims more files than the list holds (a list edited
    or cut after it was written), a list that drops a file the diff covers (**v0.3.35's rule: the
    budget may not decide what is tested**), and a file that no longer agrees with the command that
    wrote it.

    **The last one is checked only while the tree still is the diff the list was written from.** A
    release moves after its list is written - that is what a release is - and recomputing `git diff A`
    then answers about files the list could not have known about, so the comparison would fail for
    the one reason that is not a fault. The header records the number of files the diff held
    (`# From: git diff A --name-only, 52 file(s).`); when that number no longer equals what git
    answers, the test says so and skips with the command that regenerates the list, rather than
    reporting a disagreement it cannot interpret.
    """
    shipped = rig_set.latest_changed_file()
    assert shipped is not None, (
        "no tests/changed-<version>.txt is shipped: the rig has no .git, so `--changed` cannot answer "
        "there and the release's covering list is a command nobody can run. Run `python "
        "tools/rig_set.py --changed <last-release> --write` before the release.")
    kept = _entries(shipped)
    assert kept, f"{shipped.name} names no test file"
    gone = [name for name in kept if not (REPO / name).is_file()]
    assert not gone, (
        f"{shipped.name} names {len(gone)} test file(s) this tree no longer has: {gone[:6]} - the "
        f"list is generated, so re-run `python tools/rig_set.py --changed <revs> --write`")
    text = shipped.read_text(encoding="utf-8")
    #: the header's own count, so a list cut *after* the header was written cannot pass: the header
    #: says "N test file(s) - every covering file except the one named below", and N has to be the N
    #: lined up under it (v0.3.35).
    claimed = re.search(r"^# (\d+) test file\(s\) - every covering file", text, re.MULTILINE)
    if claimed:
        assert len(kept) == int(claimed.group(1)), (
            f"{shipped.name} says {claimed.group(1)} test file(s) in its header and lists {len(kept)}: "
            f"a covering file was cut after the list was written, and a file left out is a test that "
            f"cannot fail")
    found = re.search(r"^# From: git diff (\S+) --name-only, (\d+) file\(s\)", text, re.MULTILINE)
    budget = re.search(r"^# Budget: ([0-9.]+) minutes", text, re.MULTILINE)
    if not found or not (REPO / ".git").exists():
        pytest.skip("this copy cannot re-run the diff the list was written from (no .git, no header)")
    revs, recorded = found.group(1), int(found.group(2))
    #: both ends of `A..B` have to be in this repository, or `git diff` answers "unknown revision" and
    #: the comparison would be against a list built from nothing
    for rev in filter(None, revs.split("..")):
        known = subprocess.run(["git", "rev-parse", "--verify", f"{rev}^{{commit}}"], cwd=str(REPO),
                               capture_output=True, text=True, encoding="utf-8")
        if known.returncode != 0:
            pytest.skip(f"{rev} is not in this repository's history (a shallow clone or a zip install)")
    changed = rig_set.changed_diff(revs) or []
    if len(changed) != recorded:
        pytest.skip(
            f"the tree has moved on since {shipped.name} was written ({recorded} file(s) in `git "
            f"diff {revs}` then, {len(changed)} now), so this cannot say the list is what `--changed "
            f"names any more. Regenerate before the release: `python tools/rig_set.py --changed "
            f"{revs} --write --version <this release>`")
    plan = rig_set.changed_plan(changed, budget_min=float(budget.group(1)) if budget else 10.0)
    missing = sorted(set(plan["kept"]) - set(kept))
    assert not missing, (
        f"{shipped.name} drops {len(missing)} covering file(s) the diff names: {missing[:6]} - the "
        f"rig runs this list, so a file missing here is a test that never runs. Regenerate it: "
        f"`python tools/rig_set.py --changed {revs} --write --version <this release>`")
    stale = sorted(set(kept) - set(plan["covering_tests"]))
    assert not stale, (
        f"{shipped.name} names {len(stale)} file(s) the diff no longer covers: {stale[:6]} - the "
        f"list is generated, so re-run `python tools/rig_set.py --changed {revs} --write`")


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


# ------------------------------------------------- the budget, and the one command that runs it
@pytest.fixture(scope="module")
def small_plan() -> dict:
    """One covering plan for a source file and the tool, with the budget at **zero** minutes.

    Zero on purpose: it is the strongest form of the question "may a budget decide what is tested?".
    A plan built at zero that still names every covering file cannot be cut for time at any other
    setting either, and one plan serves both tests below - the parse of the test tree is the cost.
    """
    return rig_set.changed_plan(["laps/facts.py", "tools/rig_set.py"], budget_min=0.0)


def test_the_covering_plan_ships_every_covering_file_whatever_the_budget(small_plan: dict) -> None:
    """**A budget may not decide what is tested** (v0.3.35, the rig's item 6).

    The rig's report is the measurement: `--changed` on this release's diff said **126 test files cover
    the diff** and shipped **87**, because the walk stopped when a ten-minute budget was spent. The
    39 files that never ran included the ones that would have said a test failed. A budget is a
    statement about time, and the answer to a long list is `-n 4 --dist loadfile`, not a shorter list.

    So the plan's `kept` is every covering file, minus the one file that may not be in a list that
    runs pytest (`RECURSIVE_TEST`), at a budget of zero - and `over` still says the list is long, so a
    reader is told the cost without being handed a list that is missing something.
    """
    everything = set(small_plan["covering_tests"]) - {rig_set.RECURSIVE_TEST}
    assert everything, "the fixture's diff covers no test file: this assertion would be vacuous"
    missing = sorted(everything - set(small_plan["kept"]))
    assert not missing, (
        f"{len(missing)} covering file(s) are dropped at a 0-minute budget: {missing[:8]}. On this "
        f"release's own diff that cut 118 covering files to 86 and 32 of them never ran on the rig - a "
        f"file left out is a test that cannot fail. `--budget-min` may report a long list; it may "
        f"not shorten it.")
    assert set(small_plan["kept"]) <= everything, (
        f"the plan keeps {sorted(set(small_plan['kept']) - everything)[:6]}, which covers nothing - "
        f"and `RECURSIVE_TEST` is the one file a list that runs pytest may not name")
    assert small_plan["over"], (
        "a 0-minute budget has every file past it; `over` is how the list says it is long without "
        "cutting itself")
    assert small_plan["dropped"] == [], (
        f"the plan still reports {len(small_plan['dropped'])} dropped file(s): nothing may be dropped")


def test_a_change_to_the_tool_that_writes_the_lists_is_covered_by_its_own_tests(
        small_plan: dict) -> None:
    """A `tools/` module is imported by its **stem**, and the mapping has to see it (v0.3.35).

    `tests/test_suite_budget.py` opens with `sys.path.insert(0, str(REPO / "tools")); import rig_set`,
    so `tools/rig_set.py` is reached as `rig_set` - and the two dotted-name rules in `changed_plan`
    look for `tools.rig_set` and found nothing. A change to the tool that *writes these lists* was
    covered by no test file at all, which is the same fault as a dropped covering file one step
    earlier: the diff's covering list would have run neither of the files that read it.
    """
    hits = small_plan["covering"]["tools/rig_set.py"]
    assert hits.get("tests/test_suite_budget.py") == "imports it", (
        f"`tools/rig_set.py` is imported as `rig_set` by `tests/test_suite_budget.py`, and the "
        f"plan covers it with {hits or 'nothing'} - a change to the tool that writes the lists would "
        f"run no test that reads it")


def test_the_changed_option_takes_no_value_and_reads_the_shipped_list(capsys) -> None:
    """`--changed` takes an **optional** value: without one, the release's shipped list is the answer.

    The rig typed `python tools/rig_set.py --changed --from-file tests/changed-v0.3.34.txt --run` and
    argparse answered `error: argument --changed: expected one argument` - the one command RIG-STEPS
    names could not start. On an install with no `.git` the revision is not the question anyway: the
    shipped file is, so `--changed` with no value reads it.
    """
    shipped = rig_set.latest_changed_file()
    if shipped is None:
        pytest.skip("no tests/changed-<version>.txt is shipped to read")
    answer = rig_set.main(["--changed", "--from-file", str(shipped)])
    printed = capsys.readouterr().out
    assert answer == 0, (
        f"`--changed --from-file {shipped.relative_to(REPO)}` answered {answer}; the rig's spelling "
        f"of this command puts no value after `--changed` and argparse used to refuse it")
    assert "no REVS" not in printed or shipped.name in printed, (
        f"the command ran but did not read {shipped.name}: {printed[-1500:]}")
    assert shipped.name in printed, f"{shipped.name} is not named in what it printed"


def test_the_run_command_runs_the_covering_list_as_the_two_arms(monkeypatch, capsys) -> None:
    """`--changed ... --run` is **the workers' arm, then the load tests alone** - by argument.

    The two arms are the rig's own (§7 of `tests/RIG-SET.md`, and its v0.3.34 log: `-n 4 --dist
    loadfile -m "not load"`, then `-m load` serially). This asserts the arguments the run is
    *given* - `-n 4 --dist loadfile -m 'not load'` with the selection, then `-m load` with no `-n` -
    because a printed line and a run are two things and the rig needs the run.
    """
    calls: list[tuple[list[str], dict]] = []

    def fake(pytest_args, *, jobs=None, dist=None, marks=None):
        calls.append((list(pytest_args), {"jobs": jobs, "dist": dist, "marks": marks}))
        return 0, {f"{pytest_args[0]}::x": "passed"}, 0.1, "1 passed"

    monkeypatch.setattr(rig_set, "run_with_answers", fake)
    entries = ["tests/test_f6_probe.py",
               "tests/test_g54_page_visit.py::test_a_lap_recorded_before_a_channel_does_not_rebuild_its_store_on_every_page"]
    answer = rig_set.run_covering(entries, jobs="4", dist="loadfile")
    printed = capsys.readouterr().out
    assert answer == 0, f"the run answered {answer}: {printed[-2000:]}"
    assert len(calls) == 2, f"the covering list was run {len(calls)} time(s), not twice: {printed}"
    assert calls[0][1] == {"jobs": "4", "dist": "loadfile", "marks": "not load"}, (
        f"the workers' arm was given {calls[0][1]}, not -n 4 --dist loadfile -m 'not load'")
    assert calls[1][1] == {"jobs": None, "dist": None, "marks": "load"}, (
        f"the load arm was given {calls[1][1]}, not `-m load` with no -n: a load test that shares "
        f"the machine measures the machine")
    assert calls[0][0] == entries, "the workers' arm did not get the selection it was named"
    assert "-n 4 --dist loadfile -m 'not load'" in printed, printed[-2000:]
    assert "arm 2 (serial): python -m pytest -q -m load" in printed, printed[-2000:]

    #: and a red test is not a green exit: the answer's *names* are what the report quotes
    def failing(pytest_args, *, jobs=None, dist=None, marks=None):
        return 1, {"tests/test_f6_probe.py::test_a_probe": "failed"}, 0.1, "1 failed"

    monkeypatch.setattr(rig_set, "run_with_answers", failing)
    assert rig_set.run_covering(["tests/test_f6_probe.py"], jobs="2") == 1, (
        "a failing arm answered 0")
    assert "test_f6_probe.py::test_a_probe" in capsys.readouterr().out, (
        "the failing test was counted and not named")


def test_a_red_run_keeps_the_word_that_says_where_it_broke(tmp_path, capsys) -> None:
    """`--run` kept pytest's last line and nothing else (v0.3.35).

    The covering list went red twice on one test and both logs said the same thing: the test's name
    and a count. `-q` had printed the assertion — `run_pytest` captured it — and `run_with_answers`
    dropped it. A run that does not pass now prints what it said and keeps its JUnit file, so the
    next red run answers "which assertion" by itself.
    """
    red = tmp_path / "test_red_probe_for_rig_set.py"
    red.write_text("def test_red():\n    assert 1 == 2, 'the reason a person needs'\n",
                   encoding="utf-8")
    code, answers, _wall, tail = rig_set.run_with_answers([str(red)])
    printed = capsys.readouterr().out
    assert code == 1, (code, tail)
    assert answers and all(answer == "failed" for answer in answers.values()), answers
    assert "the reason a person needs" in printed, printed[-3000:]
    assert "did not pass" in printed and "JUnit results are kept" in printed, printed[-3000:]
    kept = [line.split()[-1] for line in printed.splitlines() if line.strip().endswith("run.xml")]
    assert kept and Path(kept[0]).is_file(), f"the JUnit file was not kept: {kept}"


def test_a_green_run_keeps_no_files_behind(tmp_path, capsys) -> None:
    """The other half: a passing arm still cleans up after itself, so a long evening of runs does not
    fill `TMPDIR` with `verify-*` folders."""
    green = tmp_path / "test_green_probe_for_rig_set.py"
    green.write_text("def test_green():\n    assert 1 == 1\n", encoding="utf-8")
    code, answers, _wall, _tail = rig_set.run_with_answers([str(green)])
    printed = capsys.readouterr().out
    assert code == 0, (code, answers)
    assert "did not pass" not in printed, printed[-2000:]


def test_the_rig_command_runs_a_small_pool_both_ways(tmp_path, capsys) -> None:
    """The one command, end to end, on a pool small enough to run in a suite run.

    Two cheap files and one load-marked test, written to a temporary covering list - the same file
    format the release ships - and run through `main` exactly as RIG-STEPS will spell it:
    `--changed --from-file <list> --run --jobs 1`. Before v0.3.35 this raised SystemExit from
    argparse (`--changed` wanted a value) or, with the value given, printed the list and ran nothing
    (`--run` was read only under `--verify-parallel`).

    **One worker and not four**, though the rig's command says `--jobs 4`: the flags are asserted
    above, and a suite run that is itself on four cores must not start four more processes for a
    three-entry pool - this test is about the command *running*, not about how fast it is.
    """
    selection = tmp_path / "changed-small.txt"
    selection.write_text("\n".join([*SMALL_POOL, ""]), encoding="utf-8")
    answer = rig_set.main(["--changed", "--from-file", str(selection), "--run", "--jobs", "1"])
    printed = capsys.readouterr().out
    assert answer == 0, (
        f"`--changed --from-file {selection.name} --run --jobs 1` answered {answer}:\n"
        + printed[-4000:])
    assert "arm 1: python -m pytest -q -n 1 --dist loadfile -m 'not load'" in printed, (
        "the workers' arm is not the command RIG-STEPS names:\n" + printed[-4000:])
    assert "arm 2 (serial): python -m pytest -q -m load" in printed, (
        "the load-marked test of the pool was not run alone:\n" + printed[-4000:])
    assert "the covering list ran" in printed, printed[-4000:]


def test_run_without_a_selection_says_what_it_needs(capsys) -> None:
    """`--run` alone runs nothing and says so: silently ignoring it is how the rig lost a release."""
    answer = rig_set.main(["--run"])
    printed = capsys.readouterr().out
    assert answer == 2, f"`--run` alone answered {answer}, not 2"
    assert "--changed" in printed and "--verify-parallel" in printed, (
        f"`--run` alone did not name the two selections it can run: {printed}")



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


def test_the_load_set_is_shipped_explicitly_and_matches_the_patterns() -> None:
    """`tests/load-set.txt` is the **explicit** list (v0.3.34, the driver's question).

    "Which is right, 17 or 10?" was a unit error on both sides: `tools/rig_set.py::LOAD` holds **10
    patterns**, and they select **32 tests** once parametrisation is counted (31 functions, one of them
    parametrised twice). A number that means "patterns" and a number that means "tests" cannot be
    compared, so the tests are shipped by name: the rig runs `-m load` from the same list, and this
    asserts the file and the patterns agree.
    """
    import rig_set

    shipped = [line.strip() for line in (REPO / "tests" / "load-set.txt").read_text(encoding="utf-8")
               .splitlines() if "::" in line and not line.startswith("#")]
    known = rig_set.nodeids(rig_set.load_profile())
    expected = sorted({name for name in known
                       if any(rig_set.matching(pattern, name) for pattern in rig_set.LOAD)})
    assert shipped == expected, (
        f"tests/load-set.txt names {len(shipped)} test(s) and the {len(rig_set.LOAD)} pattern(s) select "
        f"{len(expected)}: {sorted(set(shipped) ^ set(expected))[:6]}")
