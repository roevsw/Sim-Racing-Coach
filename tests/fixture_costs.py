"""The measurement behind `tests/RIG-SET.md` §9: what a worker rebuilds, and how it is counted.

**Why this file exists (v0.3.35).** pytest-xdist gives every worker its own process, so a
`scope="module"` or `scope="session"` fixture is built again in each worker that runs one of the
module's tests. Before `-n auto` goes into a command that cost should be a number in the tree, and it
was not: `tests/rig-set-durations.json` says what a *test* costs and nothing about what its fixture
cost. So §9 of `tests/RIG-SET.md` carries the measurement — 41 files, 77 non-function fixtures, 186.2 s
of setup — and this module is the method that made it, kept so it can be made again:

    # 1. the probe. `-p fixture_costs` imports this module as a pytest plugin; the hookwrapper times
    #    every fixture setup whose scope outlives a test and appends one JSON line per setup. `tests`
    #    has to be on `PYTHONPATH` because `-p` names a module and pytest has not inserted the test
    #    folder yet when it imports the plugin (`set PYTHONPATH=tests` on Windows).
    PYTHONPATH=tests FIXTURE_COST_DIR=$TMPDIR/fixture-costs \
        python -m pytest <the files §9 names> -q -p fixture_costs

    # 2. the table. Turns those lines into the Markdown §9 is written from — per-class totals, the
    #    longest fixtures, and the files they belong to — ready to paste over the old section.
    python tests/fixture_costs.py --report $TMPDIR/fixture-costs

    # 3. the audit. Every fixture a measurement has to cover, from the source and not from a list.
    python tests/fixture_costs.py --audit

**It starts no process.** Step 1 is the pytest a person already runs, with one more `-p`: a helper that
spawned its own pytest would need a verdict in `tests/test_no_window.py`'s spawn table, and that table
may only grow a line a person wrote with a reason beside it.

**What it found, in one paragraph.** One session-scoped fixture in the whole tree (`conftest.py`'s
`state_root`, 0.24 s) and 77 module-scoped ones costing 186.2 s serially: 15 real-drive fixtures at
97.3 s, 25 synthetic-drive fixtures at 70.8 s, 7 page renders at 8.3 s, and 30 cheap ones at 9.8 s. Under
`-n 4 --dist load` those 77 became 97 builds and 377.3 s, of which **75.9 s was a second or third build
of the same fixture**; under `-n 2 --dist load` it is 17.6 s of 169.6 s. The duplication is a property
of the *scheduler*, not of the fixtures, which is why no cache was built: `--dist loadfile` removes it
to 0.0 s by construction, and the two things a cache could hold are answered in §9 (the real drives'
answers are already in `laps.facts`, keyed on the lap file's size and save time; a synthetic drive
copies in 4.1 ms against 4.7 s to build, which is a serial saving worth ~15 s of wall, not a parallel
fix).
"""

from __future__ import annotations

import argparse
import ast
import collections
import json
import os
import sys
import time
from pathlib import Path
from typing import NamedTuple

import pytest

REPO = Path(__file__).resolve().parent.parent
TESTS = REPO / "tests"

#: The scopes that outlive a test: a fixture of one of these is built once per **process**, which under
#: `-n auto` means once per worker that runs part of the module. `function` is not listed: a test runs
#: once, so its own fixtures are built once whatever the distribution.
SCOPES = ("module", "session", "package")

#: What a fixture's body calls, to say what its setup **is**. Read off the source, one level deep: a
#: fixture that calls its module's own `_write` helper is a synthetic drive because `_write` is.
#:
#: `shared_report` and `shared_verdicts` are in `real drive` because they **are** `build_report` and
#: `classify_folder` one call further out (v0.3.35): a fixture that asks the session's pool still
#: builds a real drive's answer — on the first ask. Without them, moving six modules onto the pool
#: would have made §9's audit say those fixtures cost nothing, which is the opposite of the point.
CALLS: dict[str, tuple[str, ...]] = {
    "real drive": ("build_report", "classify_folder", "build_all", "load_session", "read_raw",
                   "of_folder", "personal_best", "require_stream", "apply_folder_facts",
                   "shared_report", "shared_verdicts"),
    "synthetic drive": ("write_session", "_write(", "make_drive", "_band_ring", "Synthetic"),
    "page render": ("TestClient", "render_pages", "serve.history", "analysis_report"),
}


class Entry(NamedTuple):
    """One fixture: where it lives, what it is called, and how long one build of it took."""

    scope: str
    file: str                       # `tests/test_g18_logo.py`, relative to the repository
    name: str
    seconds: float = 0.0

    @property
    def nodeid(self) -> str:
        return f"{self.file}::{self.name}"


# ---------------------------------------------------------------------------------------------------
# the probe: this module, imported by a measuring run as a pytest plugin (`-p fixture_costs`)
# ---------------------------------------------------------------------------------------------------

def _worker() -> str:
    """The worker this process is: `gw0`.. under `-n`, `main` for a plain run."""
    return os.environ.get("PYTEST_XDIST_WORKER", "main")


def _out() -> Path | None:
    """Where the probe writes, or None when this module was imported by an ordinary test run."""
    named = os.environ.get("FIXTURE_COST_DIR", "").strip()
    return Path(named) if named else None


def _ours(fixturedef) -> bool:
    """Is this fixture defined in `tests/`? `pytestconfig` and `tmp_path_factory` are pytest's own."""
    try:
        source = Path(fixturedef.func.__code__.co_filename).resolve()
    except AttributeError:                       # a builtin, or a fixture object without a code object
        return False
    return source.parent == TESTS.resolve()


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_fixture_setup(fixturedef, request):
    """Time one fixture setup and append it — only in a measuring run, and only for our scopes.

    A **hookwrapper**, and that is not decoration: `pytest_fixture_setup` is a `firstresult` hook, so a
    plain implementation of it *replaces* pytest's own and every fixture then answers "not available"
    (measured: 100 errors, "the fixture has already been torn down"). Function-scoped fixtures are
    skipped (they cannot be paid twice), and so are pytest's own session fixtures (`_ours`), because
    they are not this tree's to change and none of them is expensive.
    """
    out = _out()
    if out is None or fixturedef.scope not in SCOPES or not _ours(fixturedef):
        yield
        return
    started = time.perf_counter()
    yield
    out.mkdir(parents=True, exist_ok=True)
    record = {"worker": _worker(), "scope": fixturedef.scope, "name": fixturedef.argname,
              "file": Path(str(request.node.fspath)).resolve().relative_to(REPO).as_posix(),
              "nodeid": request.node.nodeid, "seconds": round(time.perf_counter() - started, 4)}
    with (out / f"{_worker()}.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")


# ---------------------------------------------------------------------------------------------------
# the audit: every fixture that outlives a test, found in the source and not in a list
# ---------------------------------------------------------------------------------------------------

def _scope(decorators: list[ast.expr]) -> str | None:
    """`pytest.fixture(scope="module")` → `"module"`; a plain `@pytest.fixture` → None (per test)."""
    for decorator in decorators:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if not ast.unparse(target).endswith("fixture"):
            continue
        if not isinstance(decorator, ast.Call):
            return None
        for keyword in decorator.keywords:
            if keyword.arg == "scope":
                try:
                    return ast.literal_eval(keyword.value)
                except ValueError:
                    return "function"        # a computed scope may be per test, so it is not claimed
        return None
    return None


def _body(file: str, name: str) -> str:
    """The source of one fixture, for saying what its setup does."""
    text = (REPO / file).read_text(encoding="utf-8")
    for node in ast.parse(text).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return ast.get_source_segment(text, node) or ""
    return ""


def discover(test_folder: Path = TESTS) -> list[Entry]:
    """Every module/session/package-scoped fixture in `tests/`, in file and source order.

    Read from the AST, not by searching the text, for `tools/rig_set.py`'s reason: a pattern quoted in
    a docstring is not a fixture, and this tree is full of docstrings that quote code. A helper module
    counts too — `tests/conftest.py` holds the only session fixture — because pytest does not care
    which file a fixture is written in.
    """
    found: list[Entry] = []
    for path in sorted(test_folder.glob("*.py")):
        if path.name.startswith(("_", ".")):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:                      # a file the interpreter cannot read is not ours to judge
            continue
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                scope = _scope(node.decorator_list)
                if scope in SCOPES:
                    found.append(Entry(scope, str(path.relative_to(REPO)), node.name))
    return found


def kind(entry: Entry) -> str:
    """What this fixture's setup is: `real drive`, `synthetic drive`, `page render`, or the cheap rest."""
    body = _body(entry.file, entry.name)
    for name, calls in CALLS.items():
        if any(call in body for call in calls):
            return name
    return "other"


# ---------------------------------------------------------------------------------------------------
# the table: the Markdown §9 is written from
# ---------------------------------------------------------------------------------------------------

def records(directory: Path) -> dict[tuple[str, str], float]:
    """`{(file, fixture): seconds}` from the JSON lines a measuring run wrote — the longest build wins.

    A fixture built twice in the run (two workers) keeps the **longest** number: the table's question is
    what one build costs, and a shorter build of the same fixture is the same work on a warmer machine.
    """
    answers: dict[tuple[str, str], float] = {}
    for path in sorted(Path(directory).glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            key = (str(record["file"]), str(record["name"]))
            answers[key] = max(answers.get(key, 0.0), float(record["seconds"]))
    return answers


def settled(answers: dict[tuple[str, str], float]) -> list[Entry]:
    """The audit's fixtures with the measured seconds attached — the table's rows."""
    return [entry._replace(seconds=answers.get((entry.file, entry.name), 0.0))
            for entry in discover()]


def markdown(rows: list[Entry], top: int = 12) -> str:
    """The §9 tables as Markdown: per class, then the longest fixtures, which is where a cache starts."""
    classes: dict[str, list[Entry]] = collections.defaultdict(list)
    for entry in rows:
        classes[kind(entry)].append(entry)
    lines = ["| class | fixtures | setup, serial | the longest of them |", "|---|---|---|---|"]
    for name, group in sorted(classes.items(), key=lambda item: -sum(e.seconds for e in item[1])):
        big = max(group, key=lambda e: e.seconds)
        lines.append(f"| {name} | {len(group)} | **{sum(e.seconds for e in group):.1f} s** | "
                     f"`{big.nodeid}` {big.seconds:.2f} s |")
    lines.append(f"| **all** | **{len(rows)}** | **{sum(e.seconds for e in rows):.1f} s** | |")
    lines += ["", "| s | fixture | class |", "|---|---|---|"]
    for entry in sorted(rows, key=lambda e: -e.seconds)[:top]:
        lines.append(f"| {entry.seconds:.2f} | `{entry.nodeid}` | {kind(entry)} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """`--audit` (what a measurement must cover) and `--report DIR` (the Markdown, ready to paste)."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--audit", action="store_true", help="print every fixture a measurement must cover")
    parser.add_argument("--report", metavar="DIR", default=None,
                        help="turn a measuring run's FIXTURE_COST_DIR into the Markdown table")
    parser.add_argument("--top", type=int, default=12, help="how many of the longest fixtures to list")
    arguments = parser.parse_args(argv)

    if arguments.report:
        answers = records(Path(arguments.report))
        rows = settled(answers)
        print(markdown(rows, arguments.top))
        missing = [entry.nodeid for entry in rows if (entry.file, entry.name) not in answers]
        if missing:
            print(f"# {len(missing)} fixture(s) were not built by that run: {missing[:8]}",
                  file=sys.stderr)
            return 1
        return 0

    rows = discover()
    for entry in rows:
        print(f"{entry.scope:8s} {entry.nodeid}")
    print(f"# {len(rows)} non-function fixtures, "
          f"{sum(1 for entry in rows if entry.scope == 'session')} of them session-scoped",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
