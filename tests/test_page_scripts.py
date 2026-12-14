"""G9a / L10 — every `<script>` the pages emit is checked here, on Windows, without a JS engine.

The rig (2026-11-30, FIX-LIST L10 and rig check §4.1) shipped two defects no passing test could see:

* `_manage_js()` had **real line breaks inside JavaScript string literals**, so the browser dropped the
  whole History script with `Uncaught SyntaxError: Invalid or unexpected token` and both Delete
  buttons had no handler; and
* the buttons called native `confirm()`/`alert()`, which the driver's browser pane refuses silently,
  so even a script that parsed did nothing.

The one test that would have caught the first is `test_tabs.py::test_the_shipped_scripts_parse_as_
javascript`, and it is `pytest.importorskip("quickjs")` — on the rig that is a skip, not a check.
`installer/script_check.py` is the same gate with no dependency: pure Python, no quickjs, no browser.
This module is the gate applied to the pages the app really serves, plus the proof that it can fail.

The fixtures are one synthetic session (always there) and the real recordings in `.scratch/`
(skipped one by one when an app folder does not carry them). What is checked is the **rendered** page,
not the Python: the bug was in a string that only exists after the f-string is evaluated.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from real_drives import drive, require

from ingest.synthetic import SyntheticTrack, write_session
from installer import release_check
from installer import script_check as scripts

REPO = Path(__file__).resolve().parents[1]
TABS = ("report", "graphs", "lines", "session")

#: The rig's own recordings. Every one of them is a real session folder; an app folder without it skips.
#: (`2026-11-29_1604_…` from FIX-LIST G8d is deliberately not here: the copy in the repository has no
#: `raw.csv.gz`, so `core.session.list_session_folders` does not list it and it never reaches a page.)
REAL = {
    "nordschleife-1134": drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3"),
    "imola-native": drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3"),
}

#: `_manage_js()` exactly as v0.3.6 shipped it, taken from `sim-coach-v0.3.6.zip` (`core/serve.py`,
#: the text between `return r\"\"\"` and `\"\"\"`, which is what the browser received). It is the defect
#: this file exists for, kept verbatim: line 15 is the first string that a physical newline closes
#: instead of its quote.
BROKEN_MANAGE_JS_V036 = """
(function () {
  async function post(url, body) {
    const response = await fetch(url, {method: 'POST',
      headers: {'content-type': 'application/json'},
      body: body === undefined ? null : JSON.stringify(body)});
    let data = {};
    try { data = await response.json(); } catch (error) { data = {}; }
    if (!response.ok) throw new Error(data.detail || ('HTTP ' + response.status));
    return data;
  }
  for (const button of document.querySelectorAll('button.delete')) {
    button.addEventListener('click', async () => {
      const megabytes = (Number(button.dataset.bytes) / 1048576).toFixed(1);
      const ok = confirm('Delete ' + button.dataset.session + '?

' +
                         'This removes the whole folder: ' + button.dataset.laps +
                         ' lap(s), ' + megabytes + ' MB freed.
' +
                         'It cannot be undone.');
      if (!ok) return;
      try {
        const result = await post('/api/sessions/' + encodeURIComponent(button.dataset.session) + '/delete');
        button.closest('section').remove();
        alert(result.sentence || 'deleted');
      } catch (error) { alert('not deleted: ' + error.message); }
    });
  }
  for (const form of document.querySelectorAll('form.deletelaps')) {
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      const laps = [...form.querySelectorAll('input:checked')].map((node) => Number(node.value));
      if (!laps.length) { alert('no lap is ticked'); return; }
      const ok = confirm('Delete lap(s) ' + laps.join(', ') + ' from ' +
                         form.dataset.session + '?

' +
                         'Their lap files and their rows in raw.csv.gz go, and the analysis is ' +
                         'rebuilt without them.
It cannot be undone.');
      if (!ok) return;
      try {
        const result = await post('/api/sessions/' + encodeURIComponent(form.dataset.session) +
                                  '/laps/delete', {laps: laps});
        alert(result.sentence || 'deleted');
        location.reload();
      } catch (error) { alert('not deleted: ' + error.message); }
    });
  }
"""


# --------------------------------------------------------------------------------------- fixtures
@pytest.fixture(scope="module")
def synth_folder(tmp_path_factory) -> Path:
    """Four laps of a short ring, the first one spun: an invalid lap and a best lap are both on the
    page, which is what makes the scripts carry their `bad` marking and their delta code."""
    base = tmp_path_factory.mktemp("page-scripts")
    return write_session(base, SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=12,
                                              corner_radius_m=20.0),
                         laps=4, spin_lap=1, hz=30.0)


@pytest.fixture(scope="module", params=["synthetic", *REAL])
def session_folder(request, synth_folder) -> Path:
    """One session folder per test run: synthetic always, each real recording when it is here."""
    if request.param == "synthetic":
        return synth_folder
    return require(REAL[request.param], f"the {request.param} recording")


_RENDERED: dict[str, dict[str, str]] = {}


@pytest.fixture
def pages(session_folder, monkeypatch) -> dict[str, str]:
    """Every page the app serves, rendered for this session folder.

    Two states of the server, because the app has two and a script is only on one of them: the drive
    of *this run* (the main page carries it, History is empty) and an older session (History carries
    it, with the Delete controls and the `delete single laps` expander of L10). All four tabs are
    rendered on top of that. Rendering is cached per folder: four tabs share one report build.
    """
    key = str(session_folder)
    if key in _RENDERED:
        return _RENDERED[key]
    from fastapi.testclient import TestClient

    from core import serve

    rendered: dict[str, str] = {}

    class _Service:
        """The recorder of a run whose only session is this one."""

        def __init__(self, run: list[str]) -> None:
            self._run = run

        def state(self) -> dict:
            return {"recording": True, "session_id": session_folder.name,
                    "run_sessions": self._run}

        def end_session(self) -> dict:
            return {"ok": True, "ended": False, "session_id": session_folder.name}

    monkeypatch.setattr(serve, "SESSIONS_DIR", session_folder.parent)
    serve._REPORT_CACHE.clear()
    # L17 (rig 2026-12-01): the stored answers are process-global (`core.verdicts`), so what `/`
    # decided about the *other* drive in this folder used to depend on which tests had warmed the
    # store before this one — this module answered 500 on its own on the rig and passed in the full
    # run. "Nothing has answered an older drive yet" is a real state (a fresh install), and it makes
    # the rendered pages the same in any order.
    monkeypatch.setattr(serve, "stored_answer", lambda folder: None)

    monkeypatch.setattr(serve, "_service", _Service([session_folder.name]))
    client = TestClient(serve.app)
    rendered["main (this run)"] = client.get("/").text
    rendered["history (empty run)"] = client.get("/history").text

    monkeypatch.setattr(serve, "_service", _Service([]))
    client = TestClient(serve.app)
    rendered["main (no drive yet)"] = client.get("/").text
    rendered["history"] = client.get("/history").text
    for tab in TABS:
        rendered[tab] = client.get(f"/session/{session_folder.name}?tab={tab}").text

    _RENDERED[key] = rendered
    return rendered


# --------------------------------------------------------------- the gate: the shipped pages pass
def test_every_script_of_every_page_has_no_defect(pages) -> None:
    """Main, History and the four session tabs: every `<script>` block would run in a browser.

    Both layers of the gate run here, on a synthetic session and on each real recording the
    machine carries: the structural one (`script_check`) and the name one (`script_audit`, G26), so
    a deleted helper or a `const` used before its declaration fails on the pages a driver sees.
    """
    problems = []
    for name, page in pages.items():
        problems.extend(scripts.check_page(page, name))
    assert not problems, "a page script would not run:\n" + scripts.report(problems)
    audit = scripts.name_audit()
    assert audit is not None, "tests/script_audit.py is missing: only the structural gate ran"
    named = audit.audit_pages(pages)
    assert not named, "a page script names something that is not there:\n" + audit.report(named)


def test_the_pages_really_carry_the_scripts_the_check_looked_at(pages) -> None:
    """A page with no script would pass the test above for the wrong reason, so the count is pinned."""
    for name, page in pages.items():
        blocks, page_problems = scripts.split_scripts(page)
        assert not page_problems, scripts.report(page_problems)
        assert blocks, f"{name} carries no <script> block: the check looked at nothing"
    # History is the page L10 broke: it must hold the delete script, and the expander it works on.
    history = pages["history"]
    assert "delete single laps (" in history, "History has no lap expander (L10, driver's layout)"
    assert "Delete selected laps" in history and "Delete session" in history
    assert any("addEventListener" in block for block in scripts.split_scripts(history)[0]), \
        "no event handler is wired on History"
    # and the four tabs must not be the same page: Graphs and Lines carry their own drawing code.
    for tab in ("graphs", "lines"):
        assert any("function " in block for block in scripts.split_scripts(pages[tab])[0]), tab


def test_a_session_with_no_laps_still_gets_a_page_whose_scripts_run(tmp_path, monkeypatch) -> None:
    """A real state: the rig's two stub sessions at 02:53 had 0 laps (rig check §1).

    The page must still render, and the scripts of a page with no lap in it must still run — an empty
    payload is where a template or a `for` loop is easiest to break.
    """
    import json

    from fastapi.testclient import TestClient

    from core import serve

    folder = write_session(tmp_path / "sessions",
                           SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=12,
                                          corner_radius_m=20.0),
                           laps=2, hz=30.0)
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    meta["laps"] = []
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    for path in (folder / "laps").glob("*.csv"):
        path.unlink()

    monkeypatch.setattr(serve, "SESSIONS_DIR", folder.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    client = TestClient(serve.app)
    for url in ["/", "/history"] + [f"/session/{folder.name}?tab={tab}" for tab in TABS]:
        page = client.get(url)
        assert page.status_code == 200, url
        problems = scripts.check_page(page.text, url)
        assert not problems, f"{url}:\n" + scripts.report(problems)


# ---------------------------------------------------------- the proof: the defect is really caught
def test_the_v036_history_script_is_rejected() -> None:
    """The L10 defect, verbatim from the shipped zip: a line break inside a JS string literal."""
    problems = scripts.check_script(BROKEN_MANAGE_JS_V036, "history script 2")
    assert problems, "the checker accepts the script that failed on the rig"
    first = problems[0]
    assert first.line == 15, first
    assert "runs past its line" in first.what and "Invalid or unexpected token" in first.what
    text = scripts.report(problems)
    assert "confirm()" in text and "alert()" in text, "the native dialogs are not reported"


def test_the_shipped_history_script_is_accepted() -> None:
    """L10's fix, as it ships: `\\n` escapes and the warning drawn on the page, not in a dialog."""
    from core.serve import _manage_js

    code = _manage_js()
    assert scripts.check_script(code, "history script 2") == [], \
        scripts.report(scripts.check_script(code, "history script 2"))
    assert "button.delete" in code and "addEventListener" in code, "no handler is wired for Delete"


@pytest.mark.parametrize("code, line, expected", [
    ('const a = 1;\nconst b = \'it runs\nover\';\n', 2, "runs past its line"),
    ('const a = "x\ny";\n', 1, "runs past its line"),
    ("function f() {\n  return 1;\n", 1, "unclosed {"),
    ("const a = [1, 2);\n", 1, "unmatched )"),
    ("if (a) {\n  b();\n}}\n", 3, "unmatched }"),
    ("const a = 1;\n/* a comment that never ends\nconst b = 2;\n", 2, "never closes"),
    ("// const b = 2;\n// function f() { return 1; }\n", 1, "no code at all"),
    ("const a = 1;\nconst b = `open ${a} and never closed\nconst c = 2;\n", 2, "template literal"),
    ("document.querySelector('#x').addEventListener('click', () => {\n  alert('gone');\n});\n",
     2, "alert() is a native dialog"),
    ("if (!window.confirm('sure?')) return;\n", 1, "confirm() is a native dialog"),
    ("const name = prompt('who?');\n", 1, "prompt() is a native dialog"),
])
def test_each_rule_reports_what_it_is_for(code: str, line: int, expected: str) -> None:
    """Every rule of the checker has a case that fails — a check that cannot fail is not a check."""
    problems = scripts.check_script(code, "case")
    assert problems, f"the checker accepts {code!r}"
    assert any(problem.line == line and expected in problem.what for problem in problems), \
        scripts.report(problems)


@pytest.mark.parametrize("code", [
    "const a = '{';\nconst b = '}[';\nconst c = \"it's fine\";\n",
    "if (x) { y = a / b / c; }\n",
    "const match = location.pathname.match(/^\\/session\\/([^\\/?#]+)/);\n",
    "const ns = 'http://www.w3.org/2000/svg';\n",
    "const name = `lap ${lap.number + 1} at ${(d / 1000).toFixed(1)} km`;\n",
    "// the confirmation is drawn on the page, not with confirm()/alert(): some browsers\nconst a = 1;\n",
    "for (const lap of laps) { if (lap.hidden) continue; }   // a brace in a comment: } {\n",
    "const text = 'a string with \\' an escape';\n",
    "const a = 1; // a // inside a comment\n",
    "",
    "   \n\t\n",
])
def test_correct_javascript_is_not_reported(code: str) -> None:
    """The false-positive side: a brace in a string, a regex, a template, a comment about dialogs."""
    assert scripts.check_script(code, "case") == [], scripts.report(scripts.check_script(code, "case"))


def test_a_native_dialog_does_not_blame_a_comment() -> None:
    """The `//` hint is for a swallowed bracket, not for every failure: a comment beside an
    `alert()` is innocent and saying otherwise would send the next reader the wrong way."""
    code = ("// draws the warning on the page\n"
            "button.addEventListener('click', () => { alert('x'); });\n")
    text = scripts.report(scripts.check_script(code, "case"))
    assert "alert() is a native dialog" in text
    assert "look here first" not in text


def test_a_lost_newline_after_a_line_comment_names_that_comment() -> None:
    """The one way a `//` comment swallows code. The symptom is the unbalanced brace; the report has
    to point at the comment, because that is what a shipper has to look at."""
    code = "function guard() {\n  return true; // shut it off }\n\n"
    text = scripts.report(scripts.check_script(code, "case"))
    assert "unclosed {" in text
    assert "the last // comment of this block is here" in text


# --------------------------------------------------------- the same gate from the release check
def test_the_release_check_runs_the_scripts_without_a_js_engine() -> None:
    """`python -m installer.release_check --scripts` renders the tree's pages and checks them.

    Run as a child process, from the repo root, exactly as the zip gate does — and it says whether
    anything imported `quickjs`, which is the module that is missing on the rig.
    """
    program = (
        "import sys\n"
        "from installer import release_check\n"
        "code = release_check.main(['--scripts'])\n"
        "print('exit', code)\n"
        "print('quickjs imported:', 'quickjs' in sys.modules)\n"
    )
    completed = subprocess.run([sys.executable, "-c", program], cwd=str(REPO), text=True,
                               encoding="utf-8", capture_output=True, errors="replace")
    assert completed.returncode == 0, completed.stderr
    assert "exit 0" in completed.stdout, completed.stdout + completed.stderr
    assert "scripts: OK" in completed.stdout, completed.stdout
    assert "quickjs imported: False" in completed.stdout, \
        "the script gate must not need a JS engine: it is a skip on the rig"


def test_the_gate_reports_a_page_that_emits_no_script(monkeypatch) -> None:
    """A page that stopped emitting its script is a defect no per-block check can see."""
    monkeypatch.setattr(scripts, "render_pages", lambda _root: {"main": "<html>nothing</html>"})
    problems = scripts.check_tree_scripts(Path("."))
    assert any("no <script> block" in problem.what for problem in problems), problems


def test_the_release_check_fails_when_a_page_script_is_broken(monkeypatch) -> None:
    """The gate has to be able to say no, or it is decoration."""
    def broken(_root) -> list[scripts.Problem]:
        return [scripts.Problem("history script 2", 15, "a string literal runs past its line")]

    monkeypatch.setattr(scripts, "check_tree_scripts", broken)
    assert release_check.main(["--scripts"]) == 1
