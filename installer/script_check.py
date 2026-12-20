"""The page-script gate: every `<script>` a page emits is checked here, without a JS engine.

Why this exists (rig, 2026-11-30, FIX-LIST L10 / G9a): v0.3.6 shipped a History script with **real
line breaks inside JavaScript string literals** (`'…?\n\n-…'` written as two physical newlines). The
browser answered `Uncaught SyntaxError: Invalid or unexpected token` and dropped the whole block, so
both Delete buttons had no handler. The only test that could have caught it was
`tests/test_tabs.py::test_the_shipped_scripts_parse_as_javascript`, and that one is
`pytest.importorskip("quickjs")`: quickjs is a development extra, so on the rig it never ran.

This module is that gate with no dependency at all — pure Python, no `quickjs`, no browser — so it
runs inside the same `pytest` the rig already runs, and out of `python -m installer.release_check
--scripts` before a zip is shipped.

What it checks, per `<script>` block
------------------------------------
1. **A quoted string literal that runs past its line.** `'…` or `"…` closed by a newline instead of
   its quote: the L10 defect, exactly. A template literal may span lines, a quoted one may not, and a
   backslash before the newline is a legal LineContinuation.
2. **Unbalanced braces, brackets and parentheses**, each reported with the line it opened on.
3. **A comment that swallows the rest of the code.** `/* …` with no `*/` is reported on its own line
   (and a template literal with no closing backtick, for the same reason). A `//` comment is reported
   when it swallows *everything*: a block whose text is not empty but which holds no code at all is a
   `/` typo or a lost newline at the top of the block. A partial swallow is a lost newline inside a
   `//` comment, and that always shows up as rule 2; the report then also names the block's last `//`
   comment, because that is the only way a line comment can eat code.
4. **A native dialog**: `confirm(`, `alert(`, `prompt(` in code. Some browsers (embedded browser
   panes among them) refuse them silently — a button behind `confirm()` does nothing at all — so the app
   must never use them (FIX-LIST L10, G9). The *word* is allowed in a comment or a string: the
   comment in `_manage_js` that explains this rule is why the check reads code, not text.

Not a JavaScript parser, and it does not pretend to be one: `tests/test_tabs.py` still runs the blocks
through quickjs where that is installed. This is the subset that has to hold on every machine, and it
is written so that a report means a real defect: strings, comments, template literals and regular
expressions are told apart before anything is counted, because a brace inside a string (`'{'`) would
otherwise make a correct page look broken.

What this file does *not* see is a name. `tests/script_audit.py` (G26) is the second layer of the same
gate: it reads the same rendered blocks and reports a call to a function that is defined nowhere
(`cornerAt()`, L14), a `const`/`let` used before its declaration (`distance`, L14), and a name that is
never declared at all (a typo). `check_tree_scripts` runs both, so `--scripts` catches the two faults
that reached the driver without needing quickjs.

Used by `tests/test_page_scripts.py` (the gate) and `python -m installer.release_check --scripts`.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

#: Native dialogs the app must not use: the driver's browser pane refuses them without a word.
DIALOGS = ("alert", "confirm", "prompt")

#: Characters after which a `/` starts a regular expression rather than a division.
_REGEX_AFTER_PUNCT = set("(,=:[!&|?{};+-*%~^<>")

#: Words after which a `/` starts a regular expression (`return /x/.test(y)`).
_REGEX_AFTER_WORD = ("return", "typeof", "instanceof", "in", "of", "new", "delete", "void",
                     "case", "do", "else", "yield", "await")


@dataclass(frozen=True)
class Problem:
    """One reason a page script would not run in a browser. `where` is like `history script 2`."""

    where: str
    line: int
    what: str

    def __str__(self) -> str:  # the line a failing run prints
        return f"{self.where}: line {self.line}: {self.what}"


def split_scripts(page: str, name: str = "page") -> tuple[list[str], list[Problem]]:
    """Every `<script>…</script>` body of a rendered page, in page order.

    A block that is opened and never closed is a defect of the page itself, not of a script, and is
    returned as a problem at page level.
    """
    scripts: list[str] = []
    problems: list[Problem] = []
    index = 0
    lowered = page.lower()
    while True:
        opened_at = lowered.find("<script", index)
        if opened_at < 0:
            break
        end_of_tag = page.find(">", opened_at)
        if end_of_tag < 0:
            problems.append(Problem(name, _line_of(page, opened_at), "a <script> tag is never closed"))
            break
        closing = lowered.find("</script>", end_of_tag)
        if closing < 0:
            problems.append(Problem(name, _line_of(page, opened_at),
                                    "a <script> block is never closed (no </script>)"))
            break
        scripts.append(page[end_of_tag + 1:closing])
        index = closing + len("</script>")
    return scripts, problems


def check_page(page: str, name: str = "page") -> list[Problem]:
    """Check every script of one rendered page. An empty list means every block would run."""
    scripts, problems = split_scripts(page, name)
    for number, code in enumerate(scripts, start=1):
        problems.extend(check_script(code, f"{name} script {number}"))
    return problems


def check_script(code: str, name: str = "script") -> list[Problem]:
    """Check one `<script>` body. An empty list means the block has no defect this check can see."""
    text = code.replace("\r\n", "\n").replace("\r", "\n")   # a CRLF page must not read as a broken string
    newlines = [index for index, char in enumerate(text) if char == "\n"]

    def line_of(offset: int) -> int:
        return bisect_right(newlines, offset - 1) + 1

    masked = list(text)                 # comments and literals are blanked out of this copy
    problems: list[Problem] = []
    structural = False                  # a bracket, a quote or a comment that never ends

    def blank(start: int, stop: int) -> None:
        for at in range(start, min(stop, len(masked))):
            if masked[at] != "\n":
                masked[at] = " "

    line_comments: list[tuple[int, str]] = []
    opened: list[tuple[str, int]] = []          # (bracket, line) of the frame being scanned
    # frames: ("code", line, -1) | ("template", line, -1) | ("interp", line, index into `opened`)
    frames: list[tuple[str, int, int]] = [("code", 1, -1)]
    index, length = 0, len(text)

    while index < length:
        char = text[index]
        if char == "\n":
            index += 1
            continue
        kind = frames[-1][0]

        # — inside the text of a `template literal` ————————————————————————————————————————————
        if kind == "template":
            if char == "\\":
                blank(index, index + 2)
                index += 2
            elif char == "`":
                frames.pop()
                index += 1
            elif text.startswith("${", index):
                blank(index, index + 2)
                opened.append(("{", line_of(index)))
                frames.append(("interp", line_of(index), len(opened) - 1))
                index += 2
            else:
                blank(index, index + 1)
                index += 1
            continue

        # — code: top level, or inside a `${ … }` ————————————————————————————————————————————————
        if text.startswith("//", index):
            stop = text.find("\n", index)
            stop = length if stop < 0 else stop
            line_comments.append((line_of(index), text[index + 2:stop].strip()))
            blank(index, stop)
            index = stop
        elif text.startswith("/*", index):
            stop = text.find("*/", index + 2)
            if stop < 0:
                structural = True
                problems.append(Problem(
                    name, line_of(index),
                    "a /* comment never closes: the rest of the script is commented out"))
                blank(index, length)
                index = length
            else:
                blank(index, stop + 2)
                index = stop + 2
        elif char in "'\"":
            start = index
            index += 1
            closed = False
            while index < length:
                here = text[index]
                if here == "\\":
                    index += 2                       # an escape, or a legal LineContinuation
                    continue
                if here == char:
                    index += 1
                    closed = True
                    break
                if here == "\n":
                    break                            # the L10 defect: a string closed by a newline
                index += 1
            blank(start, index)
            if not closed:
                structural = True
                snippet = text[start:start + 40].replace("\n", "\\n")
                problems.append(Problem(
                    name, line_of(start),
                    f"a string literal opened with {char} runs past its line ({snippet!a}): in a "
                    f"browser this is 'Invalid or unexpected token' and the whole script is dropped"))
        elif char == "`":
            blank(index, index + 1)
            frames.append(("template", line_of(index), -1))
            index += 1
        elif char == "/" and _starts_regex(masked, index):
            stop = _regex_end(text, index)
            if stop is None:                         # no closing `/` on this line: it is a division
                index += 1
            else:
                blank(index, stop)
                index = stop
        elif char in "([{":
            opened.append((char, line_of(index)))
            index += 1
        elif char in ")]}":
            expected = {")": "(", "]": "[", "}": "{"}[char]
            if kind == "interp" and len(opened) - 1 == frames[-1][2]:
                opened.pop()                         # the `}` that ends `${ … }`
                frames.pop()
                index += 1
            elif opened and opened[-1][0] == expected:
                opened.pop()
                index += 1
            elif opened:
                structural = True
                problems.append(Problem(
                    name, line_of(index),
                    f"unmatched {char}: what is open here is {opened[-1][0]} from line {opened[-1][1]}"))
                index += 1
            else:
                structural = True
                problems.append(Problem(name, line_of(index), f"unmatched {char}: nothing is open here"))
                index += 1
        else:
            index += 1

    if opened or any(frame[0] == "template" for frame in frames):
        structural = True
    for bracket, opened_at in opened:
        problems.append(Problem(name, opened_at, f"unclosed {bracket}: nothing closes it"))
    for kind, opened_at, _ in frames:
        if kind == "template":
            problems.append(Problem(name, opened_at,
                                    "a `template literal` never closes: the rest of the script is in it"))

    masked_text = "".join(masked)
    for dialog in DIALOGS:
        found = _first_call(masked_text, dialog)
        if found is not None:
            problems.append(Problem(
                name, line_of(found),
                f"{dialog}() is a native dialog and the driver's browser pane refuses it silently, so "
                f"the button would do nothing (FIX-LIST L10/G9): draw the question on the page"))
    if text.strip() and not masked_text.strip():
        problems.append(Problem(
            name, 1,
            "the block holds no code at all: every line of it is inside a comment (a `/` typo, or the "
            "newline that should have ended a // comment is missing)"))
    elif structural and line_comments:
        last_line, body = line_comments[-1]
        problems.append(Problem(
            name, last_line,
            f"the last // comment of this block is here ({body[:40]!a}): a lost newline after a line "
            f"comment is the one way it can swallow code, so look here first"))
    return problems


def _starts_regex(masked: list[str], index: int) -> bool:
    """Is the `/` at `index` a regular expression? The classic guess: what came before it decides.

    `masked` is the text with comments and literals already blanked, so the character before this `/`
    is code and a `/` straight after a keyword or an operator starts a regex.

    A wrong guess is made safe both ways: a `/` taken for a regex is only *blanked* (never reported),
    and a regex with no closing `/` on its line is treated as a division — so the worst case is a
    missed report, never a false one.
    """
    previous = index - 1
    while previous >= 0 and masked[previous] in " \t\n":
        previous -= 1
    if previous < 0:
        return True
    last = masked[previous]
    if last.isalnum() or last in ")]_$" or last in "'\"`":
        return False
    if last in _REGEX_AFTER_PUNCT:
        return True
    word = ""
    cursor = previous
    while cursor >= 0 and (masked[cursor].isalnum() or masked[cursor] in "_$"):
        word = masked[cursor] + word
        cursor -= 1
    return word in _REGEX_AFTER_WORD


def _regex_end(text: str, index: int) -> int | None:
    """Offset just past the closing `/` (and its flags) of the regex at `index`, or None on this line."""
    cursor, in_class = index + 1, False
    while cursor < len(text):
        char = text[cursor]
        if char == "\\":
            cursor += 2
            continue
        if char == "\n":
            return None
        if in_class:
            if char == "]":
                in_class = False
        elif char == "[":
            in_class = True
        elif char == "/":
            cursor += 1
            while cursor < len(text) and text[cursor] in "dgimsuvy":
                cursor += 1
            return cursor
        cursor += 1
    return None


def _first_call(code: str, name: str) -> int | None:
    """Offset of the first `name(` that is a call in `code`, or None."""
    start = 0
    while True:
        at = code.find(name, start)
        if at < 0:
            return None
        start = at + 1
        before = code[at - 1] if at else " "
        if before.isalnum() or before in "_$":
            continue                              # part of a longer name
        if code[at + len(name):].lstrip(" \t").startswith("("):
            return at


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


# --------------------------------------------------------------------------- the release gate's hook
def render_pages(root) -> dict[str, str]:
    """Render every page the app serves, from `root`, on a synthetic session.

    The app is imported here, not at module import: this module is also the pure checker a test can
    use without FastAPI, and `--scripts` is the only caller that needs the app itself.
    """
    import os
    import shutil
    import sys
    import tempfile

    root = Path(root).resolve()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    here = os.getcwd()
    os.chdir(root)                    # the app's own imports and data files are relative to the root
    try:
        from fastapi.testclient import TestClient

        from core import serve
        from ingest.synthetic import SyntheticTrack, write_session
    finally:
        os.chdir(here)

    # `mkdtemp` + `rmtree(ignore_errors=True)`, not `TemporaryDirectory`: on Windows a handle the
    # analysis left open would make the smart version raise at exit, and a release gate that fails
    # while tidying up is a gate nobody trusts.
    base = Path(tempfile.mkdtemp(prefix="scriptcheck-"))
    try:
        sessions = base / "sessions"
        sessions.mkdir()
        session = write_session(sessions,
                                SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=12,
                                               corner_radius_m=20.0),
                                laps=4, spin_lap=1, hz=30.0)

        class _Service:
            """The live drive of this run, so the main page carries a session block as well."""

            def state(self) -> dict:
                return {"recording": True, "session_id": session.name,
                        "run_sessions": [session.name]}

            def end_session(self) -> dict:
                return {"ok": True, "ended": False, "session_id": session.name}

        previous_sessions, previous_service = serve.SESSIONS_DIR, serve._service
        try:
            serve.SESSIONS_DIR, serve._service = sessions, _Service()
            serve._REPORT_CACHE.clear()
            client = TestClient(serve.app, base_url="http://127.0.0.1:8765")
            urls = {"main": "/", "history": "/history"}
            for tab in ("report", "graphs", "lines", "session"):
                urls[tab] = f"/session/{session.name}?tab={tab}"
            rendered: dict[str, str] = {}
            for name, url in urls.items():
                response = client.get(url)
                if response.status_code != 200:
                    raise RuntimeError(f"{url} answered {response.status_code}")
                rendered[name] = response.text
            return rendered
        finally:                    # this process may go on to use the app (a test importing it)
            serve.SESSIONS_DIR, serve._service = previous_sessions, previous_service
            serve._REPORT_CACHE.clear()
    finally:
        shutil.rmtree(base, ignore_errors=True)


def name_audit():
    """`tests/script_audit.py`, loaded by path — the name layer of the gate (G26), or None.

    Loaded rather than imported because this module is also the checker a test uses without the app,
    and because a shipped zip carries no `tests/` folder: `--scripts` on the tree gets both layers,
    a zip gets the structural one.
    """
    import importlib.util

    path = Path(__file__).resolve().parent.parent / "tests" / "script_audit.py"
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("simcoach_script_audit", path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    # a dataclass in the loaded file asks `sys.modules` for its module while it is created, so the
    # module has to be registered before it is executed (the import machinery normally does this)
    import sys

    previous = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        if previous is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = previous
        raise
    return module


def check_tree_scripts(root) -> list[Problem]:
    """Render the tree's pages and check every script on them: the `--scripts` gate.

    A page with no `<script>` at all is a problem of its own: every page of the app carries at least
    the live line and the End-session handler, so an empty page means the script stopped being
    emitted, which no per-block check can notice. The same rendered pages go through the name audit
    (`tests/script_audit.py`), which is the layer that sees a deleted helper or a name used before
    its `const` — the two L14 faults that reached the driver.
    """
    problems: list[Problem] = []
    pages = render_pages(root)
    for name, page in pages.items():
        blocks, page_problems = split_scripts(page, name)
        problems.extend(page_problems)
        if not blocks:
            problems.append(Problem(name, 1, "the page carries no <script> block at all"))
        else:
            problems.extend(check_page(page, name))
    audit = name_audit()
    if audit is not None:
        try:
            found = audit.audit_pages(pages)
        except Exception as error:              # a checker that crashes is not a pass
            problems.append(Problem("scripts", 1, f"the name audit could not run: "
                                                  f"{type(error).__name__}: {error}"))
        else:
            problems.extend(Problem(problem.where, problem.line, problem.what) for problem in found)
    return problems


def report(problems: list[Problem]) -> str:
    """The failure text a test or `--scripts` prints."""
    return "\n".join(f"  - {problem}" for problem in problems)
