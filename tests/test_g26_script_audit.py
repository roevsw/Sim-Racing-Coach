"""G26 — a page-script check that runs without quickjs: the names.

The rig's `.venv` has no `quickjs`, so all 48 script tests skip there and nothing executed the page's
JavaScript on the machine where the driver meets it. `tests/script_audit.py` reads the same rendered
blocks with no JS engine at all and reports the three defects a name can make:

* a **call to a function that is defined nowhere** — `cornerAt()`, deleted by the G21 rewrite while
  `drawMiniMap()` still called it, so every chart click threw and the pop-up map never opened (L14);
* a **`const`/`let` used before its declaration in the same scope** — `nearestPublished = distance`
  two lines above `const distance = …`, so the Lines hover readout died (L14);
* a **name that is never declared at all** — a typo such as `nearestPublishd`.

This module proves each one on the pages the app really serves, with the fault put back into a scratch
copy of the rendered page, and proves the other side too: parameters, destructuring, catch bindings,
labels, `typeof`, the browser's names and an expression-bodied arrow are *not* reported. A checker
that cries wolf is worse than no checker (FIX-LIST G26), so the clean cases are tests as well.

The quickjs tests stay exactly as they are: they execute, this reads.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from packaging.requirements import Requirement

from installer import release_check, script_check

REPO = Path(__file__).resolve().parents[1]


def block_of(page: str, number: int) -> str:
    """Script block `number` (1-based) of a rendered page — the text a Problem's line counts in."""
    blocks, _problems = audit_module()._split_scripts(page)
    return blocks[number - 1]


def line_of_problem(page: str, problem) -> str:
    """The source line a Problem points at, read from its own block (lines are block-relative)."""
    number = int(problem.where.rsplit(" ", 1)[1])
    return block_of(page, number).splitlines()[problem.line - 1]


def audit_module():
    """The checker, loaded the same way `installer/script_check.name_audit` loads it for `--scripts`."""
    module = script_check.name_audit()
    assert module is not None, \
        "tests/script_audit.py is missing: the gate would run only its structural half"
    return module


@pytest.fixture(scope="module")
def pages() -> dict[str, str]:
    """Every page the app serves, rendered on a synthetic session — the `--scripts` fixture."""
    rendered = script_check.render_pages(REPO)
    assert sorted(rendered) == ["graphs", "history", "lines", "main", "report", "session"]
    return rendered


# ------------------------------------------------------------------- today's pages: clean
def test_every_page_the_app_serves_is_clean(pages) -> None:
    """Main, History and the four tabs: no call to a missing function, no early use, no typo."""
    audit = audit_module()
    problems = audit.audit_pages(pages)
    assert not problems, "a page script names something that is not there:\n" + audit.report(problems)


def test_the_audit_really_reads_every_page(pages) -> None:
    """A clean result has to mean the blocks were read, not that nothing was looked at."""
    audit = audit_module()
    total = 0
    for name, page in pages.items():
        blocks, page_problems = audit._split_scripts(page, name)
        assert not page_problems, (name, page_problems)
        assert blocks, f"{name} carries no <script> block: the audit looked at nothing"
        tokens = [token for block in blocks for token in audit.tokenize(block)]
        assert len(tokens) > 50, (name, len(tokens))
        total += len(tokens)
    assert total > 20_000, f"only {total} tokens: the audit is not reading the real pages"
    # and the names the two L14 faults were about are in the material the audit walks
    graphs = [token for block in audit._split_scripts(pages["graphs"])[0]
              for token in audit.tokenize(block)]
    lines = [token for block in audit._split_scripts(pages["lines"])[0]
             for token in audit.tokenize(block)]
    assert any(token.value == "cornerAt" and token.kind == "name" for token in graphs)
    assert any(token.value == "distance" and token.kind == "name" for token in lines)


# ------------------------------------------------ the proof: the two real faults, put back
#: The L14 helper exactly as v0.3.11 shipped it: deleted. `drawMiniMap()` still calls it.
CORNER_AT = re.compile(r"function cornerAt\(distance\) \{.*?\n\}\n", re.S)


def test_the_corner_at_fault_is_caught(pages) -> None:
    """The Graphs click map: remove the restored helper, as v0.3.11 did — the audit must say so."""
    audit = audit_module()
    broken, count = CORNER_AT.subn("", pages["graphs"])
    assert count == 1, "the helper the L14 fix restored is not in the page any more"

    problems = audit.audit_page(broken, "graphs")
    hits = [problem for problem in problems if "cornerAt()" in problem.what]
    assert len(hits) == 1, audit.report(problems)
    problem = hits[0]
    assert problem.where == "graphs script 3", problem
    assert "cornerAt is not defined" in problem.what, problem
    # the line is the call inside drawMiniMap, which is what a reader has to look at
    line = line_of_problem(broken, problem)
    assert "cornerAt(distance)" in line and "function" not in line, line


ASSIGNMENT = ("if (lap.number === LINES.reference || nearestPublished === null) "
              "nearestPublished = distance;")
DECLARATION = "const distance = lap.distance_m[best];"


def test_the_distance_fault_is_caught(pages) -> None:
    """The Lines hover: put the assignment above its `const`, as v0.3.11 shipped it — it must fail."""
    audit = audit_module()
    block = block_of(pages["lines"], 6)
    assert ASSIGNMENT in block and DECLARATION in block
    assert block.index(DECLARATION) < block.index(ASSIGNMENT), "the L14 fix is not in the page"

    broken_block = block.replace(f"      {DECLARATION}\n", "", 1)
    end = broken_block.index(ASSIGNMENT) + len(ASSIGNMENT)
    broken_block = broken_block[:end] + "\n      " + DECLARATION + broken_block[end:]
    before = broken_block.splitlines().index("      " + ASSIGNMENT) + 1
    after = before + 1
    assert broken_block.splitlines()[before - 1].strip() == ASSIGNMENT
    assert broken_block.splitlines()[after - 1].strip() == DECLARATION
    broken = pages["lines"].replace(block, broken_block, 1)

    problems = audit.audit_page(broken, "lines")
    hits = [problem for problem in problems if problem.what.startswith("distance ")]
    assert len(hits) == 1, audit.report(problems)
    problem = hits[0]
    assert problem.where == "lines script 6", problem
    assert problem.line == before, problem
    assert f"before its const declaration on line {after} in the same scope" in problem.what, problem
    assert "Cannot access 'distance' before initialization" in problem.what, problem


def test_a_typo_is_caught(pages) -> None:
    """`nearestPublished` written with a `d` missing: never declared anywhere, so it must fail."""
    audit = audit_module()
    broken = pages["lines"].replace(ASSIGNMENT, ASSIGNMENT.replace("nearestPublished", "nearestPublishd", 1), 1)
    problems = audit.audit_page(broken, "lines")
    hits = [problem for problem in problems if "nearestPublishd" in problem.what]
    assert len(hits) == 1, audit.report(problems)
    assert "is never declared on this page (a typo?)" in hits[0].what, hits[0]


# ------------------------------------------------------------ the rules, one small case each
@pytest.mark.parametrize("code, expected", [
    ("function draw() { return cornerAt(1); }\n", "cornerAt() is called here"),
    ("function f() {\n  const y = x;\n  const x = 1;\n}\n", "before its const declaration"),
    ("const a = 1;\nuse(typo);\nfunction use(v) { return v; }\n", "typo is never declared"),
])
def test_each_rule_can_fail(code: str, expected: str) -> None:
    """A check that cannot fail is not a check."""
    audit = audit_module()
    problems = audit.audit_script(code, "case")
    assert problems, f"the audit accepts {code!r}"
    assert any(expected in problem.what for problem in problems), audit.report(problems)


def test_a_function_in_another_block_counts() -> None:
    """The browser loads every `<script>` of a page into one global scope, and so must the audit."""
    audit = audit_module()
    page = ("<html><script>function helper(n) { return n; }</script>"
            "<script>helper(1);</script></html>")
    assert audit.audit_page(page, "page") == []
    without = "<html><script>helper(1);</script></html>"
    problems = audit.audit_page(without, "page")
    assert [problem.what.split(" ")[0] for problem in problems] == ["helper()"], problems


# ---------------------------------------------------------------- the false-positive side (G26)
CLEAN_BLOCKS = {
    "a parameter is not a use of an outer name":
        "function f(a, b) { return a + b; }\nf(1, 2);\n",
    "for-of with array destructuring":
        "const xs = [[1, 2]];\nfunction use(a, b) { return a + b; }\n"
        "for (const [name, value] of xs) { use(name, value); }\n",
    "object destructuring with a default and a rename":
        "const o = {a: 1};\nfunction use(a, b) { return a + b; }\n"
        "for (const {a, b: c = 2} of [o]) { use(a, c); }\n",
    "a catch binding":
        "function f() { return 1; }\nfunction use(a) { return a; }\n"
        "try { f(); } catch (error) { use(error); }\n",
    "the browser's own names":
        "const x = Math.max(parseFloat('1'), Number('2'));\n"
        "document.title = JSON.stringify(x);\n",
    "an object-literal key and a method shorthand":
        "function use(v) { return v; }\n"
        "const o = {a: 1, 'b': 2, m() { return 3; }, n: function () { return 4; }};\nuse(o);\n",
    "a label and a break to it":
        "outer: for (;;) { break outer; }\n",
    "typeof an undeclared name":
        "if (typeof maybeMissing === 'undefined') { }\n",
    "an expression-bodied arrow sees a later const":
        "function use(v) { return v; }\nconst f = () => later;\nconst later = 1;\nuse(f());\n",
    "a block-bodied arrow sees a later const":
        "function use(v) { return v; }\nconst g = () => { return later; };\n"
        "const later = 1;\nuse(g());\n",
    "destructuring renames":
        "const obj = {a: 1, b: 2};\nfunction use(x, y) { return x + y; }\n"
        "const {a: alias, b} = obj;\nuse(alias, b);\n",
    "a default parameter":
        "function use(v) { return v; }\nfunction f(a = 2, b = a) { return b; }\nuse(f());\n",
    "a template literal's ${…} is code":
        "function use(v) { return v; }\nconst lap = {number: 2};\nconst d = 4;\n"
        "const s = `lap ${lap.number} at ${Math.round(d)}`;\nuse(s);\n",
    "spread and a rest parameter":
        "function use(a, b) { return a + b; }\nconst xs = [1], ys = [2];\n"
        "const all = [...xs, ...ys];\nfunction f(...rest) { return rest; }\nuse(all, f());\n",
    "a function used before it is written":
        "f();\nfunction f() { return 1; }\n",
    "a getter's own name is not a call":
        "function use(v) { return v; }\nconst o = {get a() { return 1; }};\nuse(o.a);\n",
    "a regex right after an arrow":
        "function use(v) { return v; }\n"
        "const clean = ['8', 'x'].filter((part) => /^\\d+$/.test(part));\nuse(clean);\n",
    "a regex after return":
        "function use(v) { return v; }\nfunction f(text) { return /^\\d+$/.test(text); }\nuse(f('8'));\n",
}


@pytest.mark.parametrize("name, code", sorted(CLEAN_BLOCKS.items()))
def test_this_is_not_a_fault(name: str, code: str) -> None:
    """Every shape a real page uses for a name: a report here would be a false positive."""
    audit = audit_module()
    problems = audit.audit_script(code, name)
    assert not problems, f"{name}: " + audit.report(problems)


def test_a_window_global_from_another_block_is_not_a_typo() -> None:
    """The page makes globals with `window.name = …`; every later block may use the bare name."""
    audit = audit_module()
    page = ("<html><script>window.simcoachCursor = window.simcoachCursor || "
            "{set: function () {}};</script>"
            "<script>simcoachCursor.set(1);</script></html>")
    assert audit.audit_page(page, "page") == []


def test_an_element_id_is_a_global_in_a_browser() -> None:
    """`id="logomark"` makes `window.logomark`; the page itself does not rely on it, but a browser
    does, and a false positive here would be wrong."""
    audit = audit_module()
    page = ('<html><body><canvas id="logomark"></canvas>'
            '<script>function use(v) { return v; } use(logomark);</script></body></html>')
    assert audit.audit_page(page, "page") == []


# --------------------------------------------------------------------- the gate runs without quickjs
def test_the_release_check_runs_the_audit_and_is_clean() -> None:
    """`python -m installer.release_check --scripts` renders the pages and runs both layers."""
    assert release_check.check_scripts(REPO) == []


def test_the_release_check_fails_when_the_audit_finds_a_fault(monkeypatch, capsys) -> None:
    """The gate has to be able to say no because of a name, or wiring it in means nothing."""
    audit = audit_module()
    stub = SimpleNamespace(audit_pages=lambda _pages: [
        audit.Problem("graphs script 3", 646, "cornerAt() is called here, but it is defined nowhere")])
    monkeypatch.setattr(script_check, "name_audit", lambda: stub)
    assert release_check.main(["--scripts"]) == 1
    output = capsys.readouterr().out
    assert "scripts: FAILED" in output and "cornerAt()" in output, output


# -------------------------------------------------- the install list: a fresh install gets quickjs
def test_the_install_list_gives_a_fresh_install_quickjs_inside_major_1() -> None:
    """G26's remainder: the rig had `quickjs` installed by hand, so an install made by `start.bat` had none.

    `start.bat` runs `pip install -r requirements.txt` into `.venv`. With no `quickjs` in that list,
    the tests that *execute* the page (`pytest.importorskip("quickjs")`, the L14 click-map and hover
    faults among them) skip on the machine where the driver meets the page. It goes in the `# tests`
    section because the app never imports it, and the major bound is on purpose: the package wraps a
    C library and the tests write against its API, so an install must not take a new major silently.

    This test needs no engine — it reads a file — so it runs on exactly the machine the install list
    is for. The pure-Python gate is not replaced by the install: `installer/script_check.py` and
    `tests/script_audit.py` are still what runs when there is no `quickjs` at all.
    """
    text = (REPO / "requirements.txt").read_text(encoding="utf-8")
    runtime, marker, tests = text.partition("# tests")
    assert marker, "requirements.txt lost its `# tests` section"
    assert "quickjs" not in runtime, "quickjs is a test extra; nothing the app runs imports it"
    #: `packaging` is pytest's own dependency (checked: pytest 8 and 9 both require it), so a machine
    #: able to run this suite can parse a requirement line — the install-list test installs nothing.
    named = [Requirement(line.strip()) for line in tests.splitlines()
             if line.strip() and not line.strip().startswith("#")]
    quick = [requirement for requirement in named if requirement.name == "quickjs"]
    assert len(quick) == 1, f"the test extras name quickjs {len(quick)} times: {named}"
    specifier = quick[0].specifier
    assert specifier.contains("1.19.4"), (
        f"{specifier} refuses 1.19.4, the version the development checkout's script tests ran against")
    assert not specifier.contains("2.0"), f"{specifier} lets an install jump to a new major"
    for module in ("installer/script_check.py", "tests/script_audit.py"):
        assert (REPO / module).is_file(), f"{module} is the gate for a machine with no engine"
