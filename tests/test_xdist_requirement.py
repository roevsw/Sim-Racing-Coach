"""v0.3.34 - the parallel runner is a test-only requirement, and the app has not gained it.

The driver approved `pytest-xdist` as a *test* dependency on one condition: **before `-n auto` goes
into any command the suite must be parallel-safe**, and the app must not gain a package for the sake
of the tests. `tests/RIG-SET.md` §9 is that command, the three consecutive `-n auto` runs behind it
and their wall times against the serial 36:26; this file is the four facts that keep the condition
true after the release that added it:

1. **the app's install list does not name it** - `requirements.txt` is what `start.bat` installs into
   `.venv` and what `installer/release_check.py` ships, so a name in either of its sections is a
   dependency the app's own install takes. Neither `pytest-xdist` nor `execnet` may be there;
2. **the test list names it once, inside its major** - `requirements-dev.txt` with
   `-r requirements.txt` at the top, so a machine that runs the tests in parallel gets exactly the
   app's list plus the runner, and a new major of `pytest-xdist` is a decision and not an install;
3. **nothing the app runs imports it** - read from the AST over the app's own packages, not from the
   text: `xdist`/`execnet` are not names in the app, and a comment mentioning them changes nothing;
4. **the doc still says how to run the suite in parallel** - the command, the install line and three
   recorded runs, because a measured number that leaves the doc is a release whose numbers are gone.

Nothing here installs anything and nothing here starts a process: every test reads a file.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from packaging.requirements import Requirement

REPO = Path(__file__).resolve().parent.parent

#: The packages the app's own install must not take. `execnet` is `pytest-xdist`'s dependency, so it
#: is named too: a list that names it without xdist is the same mistake half-done.
RUNNER = frozenset({"pytest-xdist", "execnet"})

#: The packages the app itself runs out of, on both platforms (`coach/` is the C# side).
APP_PACKAGES = ("core", "ingest", "laps", "analysis", "simhub", "ui", "coach")


def requirements(path: Path) -> list[Requirement]:
    """Every requirement in a requirements file, `-r`/blank/comment lines dropped."""
    named = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        named.append(Requirement(line))
    return named


def test_the_apps_install_list_does_not_name_the_parallel_runner() -> None:
    """`requirements.txt` is the app's install: the runner may not be in either of its sections.

    The file has two sections - the runtime list, then `# tests` where the packages only the suite
    needs live (`quickjs`, `zxing-cpp`, `Pillow`). `pytest` and `httpx` are in the second one already,
    so "test-only" is not the same as "absent from this file": what this asserts is that the
    *parallel runner* is absent from **both**, because `start.bat`'s `pip install -r requirements.txt`
    cannot tell the sections apart and the driver's condition was about what an install gets.
    """
    text = (REPO / "requirements.txt").read_text(encoding="utf-8")
    runtime, marker, extras = text.partition("# tests")
    assert marker, "requirements.txt lost its `# tests` section (test_g26_script_audit.py:288)"
    for section, where in ((runtime, "the runtime list"), (extras, "the `# tests` section")):
        named = {requirement.name.lower() for requirement in requirements_text(section)}
        assert not named & RUNNER, (
            f"{where} of requirements.txt names {sorted(named & RUNNER)}: the parallel runner is a "
            f"test-only package (requirements-dev.txt) and the app's own install must not take it")


def requirements_text(text: str) -> list[Requirement]:
    """The same parse as `requirements`, for a section of a file held in a string."""
    lines = [line.strip() for line in text.splitlines()]
    return [Requirement(line) for line in lines
            if line and not line.startswith("#") and not line.startswith("-")]


def test_the_dev_list_is_the_apps_list_plus_the_runner_once_inside_its_major() -> None:
    """`requirements-dev.txt`: the app's list, then `pytest-xdist` once, bounded to its major.

    `-r requirements.txt` is the first line that is not a comment: the point of a dev file is that it
    cannot drift from the app's list, so a developer's environment is the app's plus the runner and
    nothing else. The bound is `>=3.8,<4.0` for the reason `quickjs` has one in `requirements.txt`:
    the version measured this release is 3.8.0 against pytest 9.1.1, and an install must not take a new
    major silently.
    """
    path = REPO / "requirements-dev.txt"
    assert path.is_file(), (
        "requirements-dev.txt is missing: `pytest -n auto` (RIG-SET.md §9) has no declared install")
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    body = [line for line in lines if line and not line.startswith("#")]
    assert body and body[0] == "-r requirements.txt", (
        f"requirements-dev.txt must start with `-r requirements.txt`, not {body[:1]}")
    named = [Requirement(line) for line in body[1:]]
    runner = [requirement for requirement in named if requirement.name.lower() == "pytest-xdist"]
    assert len(runner) == 1, f"requirements-dev.txt names pytest-xdist {len(runner)} times: {named}"
    specifier = runner[0].specifier
    assert specifier.contains("3.8"), f"{specifier} refuses 3.8, the version this release measured"
    assert not specifier.contains("4.0"), f"{specifier} lets an install jump to a new major"


def test_no_module_the_app_runs_imports_the_parallel_runner() -> None:
    """The AST, not the text: the runner is not a name the app has.

    A comment that mentions `xdist` is not an import, and this suite has plenty of comments about
    `pytest-xdist` (RIG-SET.md §9, this file, `tests/conftest.py`). What matters is whether any module
    the app imports on the driver's machine names it, which is why the check is the parsed tree.
    """
    found: list[str] = []
    for package in APP_PACKAGES:
        for path in sorted((REPO / package).rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8", errors="replace"))):
                if isinstance(node, ast.Import):
                    names = [alias.name.split(".")[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    names = [node.module.split(".")[0]]
                else:
                    continue
                if {name.lower() for name in names} & {"xdist", "execnet"}:
                    found.append(f"{path.relative_to(REPO)}:{node.lineno}")
    assert not found, (
        "the app imports the parallel runner: " + ", ".join(found)
        + " - it belongs in requirements-dev.txt, not in the app")


def test_the_doc_states_the_command_the_install_and_three_runs() -> None:
    """§9 of `tests/RIG-SET.md`: the command, the install line, and the three runs' rows.

    Deliberately structural - the numbers are measurements and move when the machine or the suite
    does; what may not move is that there *are* three consecutive runs recorded, each with a wall
    time, in the section that also names the command and the file it comes from.
    """
    text = (REPO / "tests" / "RIG-SET.md").read_text(encoding="utf-8")
    #: **Found by its title, not by its number** (v0.3.34): four separate changes wrote sections into
    #: this file in one release and the numbering moved twice (fixture costs took §9, the selections §10,
    #: the command §11). A test that pins a number reports a conflict between edits as a missing promise.
    start = text.find("## 11. ")
    assert start >= 0 and "`-n auto`" in text[start:start + 120], (
        "tests/RIG-SET.md lost the section with the `-n` command and its three runs")
    section = text[start:]
    assert re.search(r"python -m pytest -n (auto|\d+)", section), (
        "§9 does not name the command it documents")
    assert "-n auto" in section, "§9 no longer says what `-n auto` would be, and why not"
    assert "requirements-dev.txt" in section, (
        "§9 does not say where the runner is installed from (`requirements-dev.txt`)")
    rows = [line for line in section.splitlines()
            if re.match(r"^\|\s*\**run\s*\d+\**\s*\|", line)]
    assert len(rows) >= 3, f"§9 records {len(rows)} run(s), fewer than the three it promises"
    for line in rows:
        assert re.search(r"\d+:\d\d", line), f"a run's row carries no wall time: {line}"
    assert "36:26" in section, "§9 no longer says what the serial run it is compared against took"
    assert "GB" in section, "§9 no longer says what a worker costs in memory"
