"""The real drives' answers are built once a session — and nothing goes back to building its own.

`tests/RIG-SET.md` §9's measurement is the reason this file exists. Of 186.2 s of module setup, the
15 real-drive fixtures cost **97.3 s**, and six modules were asking the same two 2026-11-29 drives
for the same answer: `build_report` for the 16:03 crash drive in `test_what_happened.py`,
`test_lap_typing.py` and `test_g8.py`, for the 11:34 clean drive in `test_page.py` and
`test_g33_pbcompare.py`, and `laps.read.classify_folder` for each drive in `test_lap_typing.py` and
`test_g8.py`. A module-scoped fixture cannot know about another module's, so each build was paid
again for bytes the guard in `tests/conftest.py` forbids anyone from changing.

The fix is `tests/shared_drives.py`'s `Pool` behind `conftest.py`'s session-scoped `shared_report` and
`shared_verdicts`, and the two tests here are its two halves:

* **the rule** — two asks for one folder are one build, and the same answer;
* **the tree** — no two module-scoped fixtures in `tests/` build a report (or a verdict set) for the
  same real drive. That is the test that fails before the change and after any regression that puts
  a `build_report(CRASH)` back into a module fixture.
"""

from __future__ import annotations

import ast
import collections
from pathlib import Path

import fixture_costs
import shared_drives
REPO = Path(__file__).resolve().parents[1]
TESTS = Path(__file__).resolve().parent

#: The two builders a module fixture may not do for itself when another module asks for the same
#: drive: `conftest.py`'s `shared_report` and `shared_verdicts` are these two, pooled.
BUILDERS = ("build_report", "classify_folder")


# ------------------------------------------------------------------------------------------------
# the rule: one build per folder per process
# ------------------------------------------------------------------------------------------------

def test_a_pool_builds_each_folder_once_and_answers_the_same_object() -> None:
    asked: list[Path] = []

    def build(folder: Path) -> dict:
        asked.append(folder)
        return {"folder": folder, "built": len(asked)}

    pool = shared_drives.Pool(build, "report")
    first = pool("a-drive")
    second = pool("a-drive")
    assert pool.builds == 1, f"the same folder was built {pool.builds} times"
    assert first is second, "the second asker got a copy, not the answer the first one had"
    assert len(pool) == 1
    assert "a-drive" in pool


def test_a_pool_answers_a_different_folder_with_a_different_build() -> None:
    pool = shared_drives.Pool(lambda folder: {"folder": str(folder)}, "verdicts")
    one = pool("a-drive")
    other = pool("another-drive")
    assert pool.builds == 2, pool.builds
    assert one is not other


def test_a_pool_keys_on_the_path_and_not_on_how_it_was_written() -> None:
    """`RIG` in `test_page.py` and `DRIVE_1134` in `test_g33_pbcompare.py` are the same drive.

    Both are `drive("2026-11-29_1134_…")`, so both resolve to one path — and a pool keyed on the
    string a module happened to pass would build it twice, which is the fault this file is about.
    """
    pool = shared_drives.Pool(lambda folder: {"folder": folder}, "report")
    one = pool(Path("a-drive"))
    other = pool(Path(".") / "a-drive")
    assert pool.builds == 1, pool.builds
    assert one is other


# ------------------------------------------------------------------------------------------------
# the tree: no drive's answer is built in two module fixtures
# ------------------------------------------------------------------------------------------------

def _constants(path: Path) -> dict[str, str]:
    """`CRASH = drive("2026-11-29_1603_…")` → `{"CRASH": "2026-11-29_1603_…"}`.

    Read from the AST and not by searching the text, for `fixture_costs.py`'s reason: this tree is
    full of docstrings that quote code. A constant assigned from anything but a `drive("…")` call is
    not a drive and is not resolved — `test_page.py`'s `drive` fixture, for one, is a name pytest
    fills in.
    """
    found: dict[str, str] = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if not (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)):
            continue
        call = node.value
        if ast.unparse(call.func).split(".")[-1] != "drive" or not call.args:
            continue
        name = call.args[0]
        if not isinstance(name, ast.Constant) or not isinstance(name.value, str):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name):
                found[target.id] = name.value
    return found


def _function(path: Path, name: str) -> ast.FunctionDef | None:
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    return None


def _builds(path: Path, fixture: ast.FunctionDef, constants: dict[str, str]) -> list[tuple[str, str, int]]:
    """Every `build_report(<a drive constant>)` / `classify_folder(<a drive constant>)` in one fixture."""
    out: list[tuple[str, str, int]] = []
    for call in ast.walk(fixture):
        if not isinstance(call, ast.Call) or not call.args:
            continue
        name = ast.unparse(call.func).split(".")[-1]
        first = call.args[0]
        if name in BUILDERS and isinstance(first, ast.Name) and first.id in constants:
            out.append((name, constants[first.id], call.lineno))
    return out


def test_no_two_module_fixtures_build_the_same_drives_answer() -> None:
    """The property §9's 97.3 s is made of: one drive, one build, however many modules ask.

    The list of module-scoped fixtures is `tests/fixture_costs.py`'s — the audit §9 was measured
    with — so a fixture this file forgot is still covered the day it is written. The drive a builder
    is handed is resolved through the module's own `drive("…")` constants, so `CRASH` in one file
    and `DRIVE_1134` in another are compared as the drives they name.
    """
    built: dict[tuple[str, str], list[str]] = collections.defaultdict(list)
    for entry in fixture_costs.discover(TESTS):
        if entry.scope != "module":
            continue
        path = REPO / entry.file
        fixture = _function(path, entry.name)
        if fixture is None:                          # pragma: no cover - discover read the same file
            continue
        for name, drive_name, line in _builds(path, fixture, _constants(path)):
            built[(name, drive_name)].append(f"{entry.nodeid}:{line}")

    repeated = {key: where for key, where in built.items() if len(where) > 1}
    assert repeated == {}, "\n".join(
        f"{name} is built for {drive_name} by {len(where)} module fixtures: {', '.join(where)} — "
        f"ask `shared_report`/`shared_verdicts` (tests/shared_drives.py) instead of building it, or "
        f"§9 of tests/RIG-SET.md pays for the same answer once per module"
        for (name, drive_name), where in repeated.items())


def test_the_two_session_fixtures_are_the_pool_of_the_two_builders(shared_report, shared_verdicts) -> None:
    """`conftest.py`'s two session fixtures are wired to the real builders — without building here.

    Nothing is asked of either pool, so this test costs no drive read; it fails if the fixture is
    renamed, dropped, given another scope or pointed at another function.
    """
    from analysis.report import build_report
    from laps.read import classify_folder

    assert isinstance(shared_report, shared_drives.Pool)
    assert isinstance(shared_verdicts, shared_drives.Pool)
    assert shared_report.build is build_report
    assert shared_verdicts.build is classify_folder
