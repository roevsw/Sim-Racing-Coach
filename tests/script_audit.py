"""G26 — the page-script *name* audit: a call to a function that is nowhere, a name used before its
`const`, a name that is not declared at all. Pure Python: no `quickjs`, no browser.

Why this exists (rig, 2026-12-01, FIX-LIST G26). v0.3.11 rewrote the G21 page scripts and broke two
of them, and neither fault was seen until the driver met it:

* `drawMiniMap()` still called `cornerAt()`, which the rewrite had deleted. Every click on a chart
  threw `cornerAt is not defined`, and the pop-up map never opened (L14).
* On the Lines map the hover handler assigned `nearestPublished = distance` two lines before
  `const distance = …`. Every hover threw `Cannot access 'distance' before initialization`, and the
  readout under the map died (L14).

`installer/script_check.py` reads the same blocks and catches syntax a browser would refuse, but it
never asks what a *name* means, so both faults passed it. The 48 tests that do run the blocks live
in `quickjs`, and `quickjs` is not installed on the rig: on that machine nothing executed a page
script at all. This module is the name layer of the gate, and like `script_check` it runs anywhere
pytest runs.

What it reports, per page
-------------------------
**(a) A call to a function that is defined nowhere**: `name(` where `name` is not declared by any
`function`, `const`/`let`/`var`, `class`, parameter list, destructuring, catch binding or
`window.name =` on the page, and is not a browser name (`Math`, `document`, `parseFloat`, …). This
is `cornerAt(`, with the line of the call.

**(b) A `const`/`let`/`class` name used before its declaration in the same scope**: this is the
`distance` fault. The check is deliberately narrow, because a wide one would be wrong: a use inside
a *nested* function is not flagged (the function may run later), and a use only counts when the
declaring scope is reachable from the use's scope without passing through another function.

**(c) A name that is never declared at all**: a typo such as `nearestPublishd`. `typeof x` is not
reported (it is legal on an undeclared name, and the code uses it on purpose).

What it knows, so that it does not cry wolf
-------------------------------------------
The browser's own names (`BROWSER`), the page's element `id`s (a browser exposes `id="x"` as
`window.x`), `window.name = …` assignments in any block on the page, function parameters, arrow
parameters, destructuring patterns (object and array, with defaults and rest), `for (const [k, v] of
…)`, catch bindings, object-literal keys and method shorthand, labels, `break`/`continue` labels,
`get`/`set`, property access after `.`/`?.`, and template-literal `${…}` (which is code).

What it cannot see — say so in the report, do not pretend otherwise
-------------------------------------------------------------------
It is not a JavaScript parser and not an interpreter. It cannot see a name that only exists at run
time (`obj[name]`, `eval`, `new Function`), whether a line ever runs, a value's type, a `let`
declared in one block and used in an earlier `<script>` block (the page-wide declaration set makes
that a *pass* here), a TDZ use hidden inside an expression-bodied arrow (skipped on purpose), or
anything in an HTML attribute such as `onclick=`. A browser name missing from `BROWSER` would be a
false positive; the list is generous for that reason. The quickjs tests stay: they execute, this
reads.

Used by `tests/test_g26_script_audit.py` and by `installer/script_check.check_tree_scripts` (so
`python -m installer.release_check --scripts` runs it too, with no JS engine).
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path


# ------------------------------------------------------------------ the names a browser gives a page
#: Words that are never a name to resolve: keywords, literals, and the contextual `get`/`set`.
KEYWORDS = frozenset("""
    var let const function class if else for while do switch case default break continue return
    new delete typeof instanceof in of try catch finally throw void yield await async import export
    extends super this null true false undefined NaN Infinity arguments debugger with get set
""".split())

#: The browser's own globals. A name here is never reported as undeclared, and calling it is fine.
#: The list is deliberately generous: a missing browser name is a false positive, and a false
#: positive is worse than a missed case (FIX-LIST G26).
BROWSER = frozenset("""
    window document navigator location history screen localStorage sessionStorage console
    Math JSON Object Array String Number Boolean Date RegExp Error TypeError RangeError SyntaxError
    ReferenceError EvalError URIError AggregateError Promise Symbol Map Set WeakMap WeakSet Proxy
    Reflect Intl BigInt Function globalThis performance crypto structuredClone queueMicrotask
    setTimeout clearTimeout setInterval clearInterval requestAnimationFrame cancelAnimationFrame
    requestIdleCallback cancelIdleCallback fetch alert confirm prompt encodeURIComponent
    decodeURIComponent encodeURI decodeURI escape unescape parseInt parseFloat isNaN isFinite eval
    getComputedStyle matchMedia devicePixelRatio innerWidth innerHeight outerWidth outerHeight
    scrollX scrollY pageXOffset pageYOffset scrollTo scrollBy print atob btoa URL URLSearchParams
    Blob File FileReader FormData Headers Request Response AbortController AbortSignal TextEncoder
    TextDecoder CustomEvent Event EventTarget MouseEvent KeyboardEvent PointerEvent WheelEvent
    TouchEvent FocusEvent InputEvent DragEvent Image Audio Option Node NodeList HTMLCollection
    Element HTMLElement SVGElement CanvasRenderingContext2D Path2D DOMParser XMLSerializer
    MutationObserver IntersectionObserver ResizeObserver Notification Worker SharedWorker
    BroadcastChannel MessageChannel MessagePort CSS getSelection isSecureContext crossOriginIsolated
    frames parent top self name status opener closed length
""".split())


# ----------------------------------------------------------------------------------- what it finds
@dataclass(frozen=True)
class Problem:
    """One name a browser would refuse. `where` is like `graphs script 3`, `line` is in that block."""

    where: str
    line: int
    what: str

    def __str__(self) -> str:
        return f"{self.where}: line {self.line}: {self.what}"


@dataclass(frozen=True)
class Token:
    kind: str        # name | num | str | regex | punct
    value: str
    line: int
    at: int


# ---------------------------------------------------------------------------------------- the lexer
_NUMBER = re.compile(r"(?:0[xX][0-9a-fA-F]+|0[bB][01]+|0[oO][0-7]+"
                     r"|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)n?")
_NAME = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")

#: Characters after which a `/` starts a regular expression rather than a division (as script_check).
#: A `/` after one of these tokens starts a regular expression, not a division. `=>` is here
#: because `x.filter((p) => /^\d+$/.test(p))` is ordinary code: without it the lexer read the
#: pattern as division and reported the `$` as a name that is never declared (found by a page
#: script of v0.3.14; the two L14 faults still fail the audit).
_REGEX_AFTER_PUNCT = frozenset("(,=:[!&|?{};+-*%~^<>") | {"=>"}
_REGEX_AFTER_WORD = frozenset("return typeof instanceof in of new delete void case do else yield "
                              "await".split())


def tokenize(code: str) -> list[Token]:
    """Every token of one script block, with comments, strings and template text left out.

    Strings and regular expressions become one token each (a name inside them is not code).
    A `${ … }` inside a template literal is code: its `{` and `}` are tokens like any other, so the
    bracket and scope walks see it.
    """
    return _Scanner(code).run()


class _Scanner:
    def __init__(self, code: str) -> None:
        self.text = code.replace("\r\n", "\n").replace("\r", "\n")
        self.n = len(self.text)
        self.newlines = [index for index, char in enumerate(self.text) if char == "\n"]
        self.out: list[Token] = []

    def line_of(self, position: int) -> int:
        return bisect_right(self.newlines, position - 1) + 1

    def run(self) -> list[Token]:
        self.scan(0, in_interp=False)
        return self.out

    def scan(self, index: int, in_interp: bool) -> int:
        """Scan code from `index`; inside `${ … }`, stop at the `}` that closes it."""
        text, n, out = self.text, self.n, self.out
        depth = 0
        while index < n:
            char = text[index]
            if char in " \t\n\f\v\u00a0":
                index += 1
                continue
            if text.startswith("//", index):
                stop = text.find("\n", index)
                index = n if stop < 0 else stop
                continue
            if text.startswith("/*", index):
                stop = text.find("*/", index + 2)
                index = n if stop < 0 else stop + 2
                continue
            if char in "'\"":
                start = index
                index += 1
                while index < n:
                    here = text[index]
                    if here == "\\":
                        index += 2                     # an escape, or a legal line continuation
                        continue
                    if here == char:
                        index += 1
                        break
                    if here == "\n":
                        break                          # the L10 defect: script_check reports it
                    index += 1
                out.append(Token("str", char, self.line_of(start), start))
                continue
            if char == "`":
                index = self.template(index)
                continue
            if char == "/" and self._regex_allowed():
                stop = _regex_end(text, index)
                if stop is not None:
                    out.append(Token("regex", "/", self.line_of(index), index))
                    index = stop
                    continue
            if char.isdigit() or (char == "." and index + 1 < n and text[index + 1].isdigit()):
                match = _NUMBER.match(text, index)
                out.append(Token("num", match.group(), self.line_of(index), index))
                index = match.end()
                continue
            match = _NAME.match(text, index)
            if match:
                out.append(Token("name", match.group(), self.line_of(index), index))
                index = match.end()
                continue
            if text.startswith("=>", index):
                out.append(Token("punct", "=>", self.line_of(index), index))
                index += 2
                continue
            if text.startswith("...", index):
                out.append(Token("punct", "...", self.line_of(index), index))
                index += 3
                continue
            if text.startswith("?.", index):
                out.append(Token("punct", "?.", self.line_of(index), index))
                index += 2
                continue
            if char == "{":
                depth += 1
            elif char == "}":
                if in_interp and depth == 0:
                    return index                   # the caller emits this `}` and carries on
                depth -= 1
            out.append(Token("punct", char, self.line_of(index), index))
            index += 1
        return index

    def template(self, index: int) -> int:
        """Scan a template literal from its backtick; every `${ … }` is tokenised as code."""
        text, n, out = self.text, self.n, self.out
        index += 1
        while index < n:
            char = text[index]
            if char == "\\":
                index += 2
                continue
            if char == "`":
                return index + 1
            if text.startswith("${", index):
                out.append(Token("punct", "{", self.line_of(index), index))
                end = self.scan(index + 2, in_interp=True)
                if end < n and text[end] == "}":
                    out.append(Token("punct", "}", self.line_of(end), end))
                    index = end + 1
                else:
                    index = end
                    break
                continue
            index += 1
        return index

    def _regex_allowed(self) -> bool:
        if not self.out:
            return True
        last = self.out[-1]
        if last.kind == "punct":
            return last.value in _REGEX_AFTER_PUNCT
        if last.kind == "name":
            return last.value in _REGEX_AFTER_WORD
        return False


def _regex_end(text: str, index: int) -> int | None:
    """Offset just past a regex at `index`, or None when there is no closing `/` on this line."""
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


# ------------------------------------------------------------------------------ declarations/uses
_OPEN = {"(": ")", "[": "]", "{": "}"}
_CLOSE = {")": "(", "]": "[", "}": "{"}


def _matching(tokens: list[Token], opened_at: int) -> int | None:
    """Index of the token that closes the bracket at `opened_at`, or None."""
    want = _OPEN[tokens[opened_at].value]
    depth = 0
    for index in range(opened_at, len(tokens)):
        token = tokens[index]
        if token.kind != "punct":
            continue
        if token.value == tokens[opened_at].value:
            depth += 1
        elif token.value == want:
            depth -= 1
            if depth == 0:
                return index
    return None


def _matching_back(tokens: list[Token], closed_at: int) -> int | None:
    want = _CLOSE[tokens[closed_at].value]
    depth = 0
    for index in range(closed_at, -1, -1):
        token = tokens[index]
        if token.kind != "punct":
            continue
        if token.value == tokens[closed_at].value:
            depth += 1
        elif token.value == want:
            depth -= 1
            if depth == 0:
                return index
    return None


def _expression_end(tokens: list[Token], index: int, stop: int | None = None) -> int:
    """First index at or after `index` where the current expression ends (` , ; ) ] }` or `of/in`)."""
    limit = len(tokens) if stop is None else stop
    depth = 0
    while index < limit:
        token = tokens[index]
        if token.kind == "punct":
            if token.value in _OPEN:
                depth += 1
            elif token.value in _CLOSE:
                if depth == 0:
                    return index
                depth -= 1
            elif depth == 0 and token.value in (",", ";"):
                return index
        elif token.kind == "name" and depth == 0 and token.value in ("of", "in"):
            return index
        index += 1
    return limit


def _pattern_names(tokens: list[Token], index: int, stop: int | None = None,
                   skip: set[int] | None = None) -> tuple[list[tuple[str, int]], int]:
    """Parse one binding pattern at `index`: `x`, `{a, b: c = 1, ...d}`, `[a, , b]`.

    Returns the bound names with the token index of each, and the index just past the pattern.
    A key in an object pattern (`a` in `{a: b}`) is not a binding; `b` is. Every name token that is
    part of the pattern is added to `skip` when it is given, so a parameter or a destructured name is
    never mistaken for a use of an outer name.
    """
    limit = len(tokens) if stop is None else stop
    if index >= limit:
        return [], index
    token = tokens[index]
    if token.value == "[":
        names: list[tuple[str, int]] = []
        cursor = index + 1
        while cursor < limit and tokens[cursor].value != "]":
            if tokens[cursor].value in (",", "..."):
                cursor += 1
                continue
            part, cursor = _pattern_names(tokens, cursor, limit, skip)
            names.extend(part)
            if cursor < limit and tokens[cursor].value == "=":
                cursor = _expression_end(tokens, cursor + 1, limit)
            if cursor < limit and tokens[cursor].value == ",":
                cursor += 1
            elif cursor < limit and tokens[cursor].value != "]":
                cursor += 1
        return names, min(cursor + 1, limit)
    if token.value == "{":
        names = []
        cursor = index + 1
        while cursor < limit and tokens[cursor].value != "}":
            if tokens[cursor].value in (",", "..."):
                cursor += 1
                continue
            if tokens[cursor].value == "[":
                closing = _matching(tokens, cursor)
                cursor = limit if closing is None else closing + 1
                if cursor < limit and tokens[cursor].value == ":":
                    part, cursor = _pattern_names(tokens, cursor + 1, limit, skip)
                    names.extend(part)
                continue
            key = tokens[cursor]
            if key.kind in ("name", "str", "num"):
                if skip is not None:
                    skip.add(cursor)
                cursor += 1
                if cursor < limit and tokens[cursor].value == ":":
                    part, cursor = _pattern_names(tokens, cursor + 1, limit, skip)
                    names.extend(part)
                elif key.kind == "name":
                    names.append((key.value, cursor - 1))      # shorthand `{a}` binds `a`
                if cursor < limit and tokens[cursor].value == "=":
                    cursor = _expression_end(tokens, cursor + 1, limit)
            else:
                cursor += 1
            if cursor < limit and tokens[cursor].value == ",":
                cursor += 1
        return names, min(cursor + 1, limit)
    if token.kind == "name":
        if skip is not None:
            skip.add(index)
        return [(token.value, index)], index + 1
    return [], index + 1


def _declarators(tokens: list[Token], index: int,
                 skip: set[int] | None = None) -> tuple[list[tuple[str, int]], int]:
    """The bound names of `a = 1, {b} = o, [c] = xs` after a `var`/`let`/`const`."""
    names: list[tuple[str, int]] = []
    while index < len(tokens):
        part, index = _pattern_names(tokens, index, skip=skip)
        names.extend(part)
        if index < len(tokens) and tokens[index].value == "=":
            index = _expression_end(tokens, index + 1)
        if index < len(tokens) and tokens[index].value == ",":
            index += 1
            continue
        break
    return names, index


def _params(tokens: list[Token], opened_at: int,
            skip: set[int] | None = None) -> list[tuple[str, int]]:
    """The bound names of a parameter list starting at its `(`."""
    closing = _matching(tokens, opened_at)
    if closing is None:
        closing = len(tokens)
    names: list[tuple[str, int]] = []
    cursor = opened_at + 1
    while cursor < closing:
        if tokens[cursor].value == ",":
            cursor += 1
            continue
        part, cursor = _pattern_names(tokens, cursor, closing, skip)
        names.extend(part)
        if cursor < closing and tokens[cursor].value == "=":
            cursor = _expression_end(tokens, cursor + 1, closing)
        if cursor < closing and tokens[cursor].value == ",":
            cursor += 1
    return names


@dataclass
class _Scope:
    parent: "_Scope | None"
    kind: str                                   # global | function | block
    decls: dict[str, tuple[str, int]] = field(default_factory=dict)


@dataclass
class _Scan:
    declared: set[str] = field(default_factory=set)
    uses: list[tuple[str, int, _Scope]] = field(default_factory=list)
    calls: list[tuple[str, int]] = field(default_factory=list)
    expr_arrows: set[int] = field(default_factory=set)


def _binding_indices(tokens: list[Token]) -> set[int]:
    """Every name token that is a binding rather than a use: a parameter, a declarator, a class or
    function name, a destructured key. Found before the walk, because an arrow's parameters come
    *before* its `=>`."""
    skip: set[int] = set()
    i, n = 0, len(tokens)
    while i < n:
        token = tokens[i]
        if token.kind == "name":
            if token.value in ("var", "let", "const"):
                _declarators(tokens, i + 1, skip)
            elif token.value == "function":
                cursor = i + 1
                if cursor < n and tokens[cursor].value == "*":
                    cursor += 1
                if cursor < n and tokens[cursor].kind == "name":
                    skip.add(cursor)
                    cursor += 1
                if cursor < n and tokens[cursor].value == "(":
                    _params(tokens, cursor, skip)
            elif token.value == "class" and i + 1 < n and tokens[i + 1].kind == "name":
                skip.add(i + 1)
            elif token.value == "catch" and i + 1 < n and tokens[i + 1].value == "(":
                _params(tokens, i + 1, skip)
        elif token.kind == "punct" and token.value == "=>":
            if i > 0 and tokens[i - 1].value == ")":
                opening = _matching_back(tokens, i - 1)
                if opening is not None:
                    _params(tokens, opening, skip)
            elif i > 0 and tokens[i - 1].kind == "name":
                skip.add(i - 1)
        i += 1
    return skip


def _scan(tokens: list[Token]) -> _Scan:
    """One walk over a block: its declarations (with their scopes), its uses and its calls."""
    result = _Scan()
    root = _Scope(None, "global")
    stack = [root]
    bodies: dict[int, tuple[str, list[tuple[str, int]]]] = {}
    bindings = _binding_indices(tokens)
    i, n = 0, len(tokens)
    while i < n:
        token = tokens[i]
        value = token.value
        if token.kind == "punct":
            if value == "=>":
                params: list[tuple[str, int]] = []
                if i > 0 and tokens[i - 1].value == ")":
                    opening = _matching_back(tokens, i - 1)
                    if opening is not None:
                        params = _params(tokens, opening)
                elif i > 0 and tokens[i - 1].kind == "name":
                    params = [(tokens[i - 1].value, i - 1)]
                body = i + 1
                if body < n and tokens[body].value == "{":
                    bodies[body] = ("function", params)
                else:
                    end = _expression_end(tokens, body)
                    for at in range(body, end):
                        result.expr_arrows.add(at)
                for name, _at in params:
                    result.declared.add(name)
                i += 1
                continue
            if value == "{":
                info = bodies.get(i)
                if info is None:
                    stack.append(_Scope(stack[-1], "block"))
                else:
                    kind, params = info
                    scope = _Scope(stack[-1], kind)
                    for name, at in params:
                        scope.decls.setdefault(name, ("param", at))
                        result.declared.add(name)
                    stack.append(scope)
            elif value == "}" and len(stack) > 1:
                stack.pop()
            i += 1
            continue
        if token.kind != "name":
            i += 1
            continue
        if value in ("var", "let", "const"):
            names, _ = _declarators(tokens, i + 1)
            for name, at in names:
                stack[-1].decls.setdefault(name, (value, at))
                result.declared.add(name)
            i += 1
            continue
        if value == "function":
            cursor = i + 1
            if cursor < n and tokens[cursor].value == "*":
                cursor += 1
            name_token = tokens[cursor] if cursor < n and tokens[cursor].kind == "name" else None
            if name_token is not None:
                cursor += 1
            if cursor < n and tokens[cursor].value == "(":
                closing = _matching(tokens, cursor)
                if closing is not None:
                    params = _params(tokens, cursor)
                    body = closing + 1
                    if body < n and tokens[body].value == "{":
                        bodies[body] = ("function", params)
                    for name, _at in params:
                        result.declared.add(name)
                    if name_token is not None:
                        stack[-1].decls.setdefault(name_token.value, ("function", i))
                        result.declared.add(name_token.value)
            i += 1
            continue
        if value == "class":
            if i + 1 < n and tokens[i + 1].kind == "name":
                stack[-1].decls.setdefault(tokens[i + 1].value, ("class", i))
                result.declared.add(tokens[i + 1].value)
            i += 1
            continue
        if value == "catch":
            if i + 1 < n and tokens[i + 1].value == "(":
                closing = _matching(tokens, i + 1)
                if closing is not None:
                    params = _params(tokens, i + 1)
                    body = closing + 1
                    if body < n and tokens[body].value == "{":
                        bodies[body] = ("block", params)
                    for name, _at in params:
                        result.declared.add(name)
            i += 1
            continue
        if value in KEYWORDS or i in bindings:
            i += 1
            continue
        previous = tokens[i - 1] if i else None
        following = tokens[i + 1] if i + 1 < n else None
        if previous is not None and previous.kind == "punct" and previous.value in (".", "?."):
            i += 1
            continue                                    # a property, not a name of its own
        if previous is not None and previous.kind == "name" and previous.value in ("break", "continue"):
            i += 1
            continue                                    # a label, already declared by its loop
        if following is not None and following.value == ":" and (
                previous is None or previous.value in ("{", ",", ";", "}")):
            i += 1
            continue                                    # an object-literal key or a label
        if following is not None and following.value == "(" and previous is not None and (
                previous.value in ("{", ",") or previous.value in ("get", "set")):
            closing = _matching(tokens, i + 1)
            if closing is not None and closing + 1 < n and tokens[closing + 1].value == "{":
                i += 1
                continue                                # method shorthand `{ m() { … } }` / `{ get m() {…} }`
        result.uses.append((value, i, stack[-1]))
        if following is not None and following.value == "(":
            result.calls.append((value, i))
        i += 1
    return result


def _page_globals(tokens: list[Token]) -> set[str]:
    """`window.name = …` creates a global any later block may call by its bare name."""
    found: set[str] = set()
    for index in range(len(tokens) - 3):
        if tokens[index].value not in ("window", "globalThis", "self"):
            continue
        if tokens[index + 1].value not in (".", "?."):
            continue
        if tokens[index + 2].kind == "name" and tokens[index + 3].value == "=":
            found.add(tokens[index + 2].value)
    return found


# ----------------------------------------------------------------------------------- the audit
def _declaration(scope: _Scope, name: str) -> tuple[_Scope | None, tuple[str, int] | None]:
    while scope is not None:
        if name in scope.decls:
            return scope, scope.decls[name]
        scope = scope.parent
    return None, None


def audit_tokens(groups: list[tuple[str, list[Token]]], ids: set[str] | frozenset[str] = frozenset()) -> list[Problem]:
    """Audit blocks that share one page: `[(where, tokens), …]` in page order."""
    scans = [(where, tokens, _scan(tokens)) for where, tokens in groups]
    declared = set(ids)
    for _where, tokens, scan in scans:
        declared |= scan.declared
        declared |= _page_globals(tokens)

    problems: list[Problem] = []
    seen: set[tuple[str, str, int]] = set()

    def report_once(where: str, line: int, what: str) -> None:
        key = (where, what.split(" ", 1)[0], line)
        if key not in seen:                     # the same name twice on one line is one defect
            seen.add(key)
            problems.append(Problem(where, line, what))

    for where, tokens, scan in scans:
        called: dict[int, str] = {}
        for name, index in scan.calls:
            if name in declared or name in BROWSER:
                continue
            called[index] = name
            report_once(
                where, tokens[index].line,
                f"{name}() is called here, but no function or variable of that name is defined on "
                f"this page: the browser throws '{name} is not defined' and the rest of the block "
                f"never runs")
        for name, index, scope in scan.uses:
            if name in declared or name in BROWSER:
                continue
            if index in called:
                continue
            previous = tokens[index - 1] if index else None
            if previous is not None and previous.kind == "name" and previous.value == "typeof":
                continue                                    # `typeof missing` is legal, and used
            report_once(
                where, tokens[index].line,
                f"{name} is never declared on this page (a typo?): the browser throws "
                f"'{name} is not defined' when this line runs")
        for name, index, scope in scan.uses:
            if index in scan.expr_arrows:
                continue                # an expression-bodied arrow may run after the declaration
            decl_scope, info = _declaration(scope, name)
            if info is None:
                continue
            kind, declared_at = info
            if kind not in ("let", "const", "class") or declared_at <= index:
                continue
            child: _Scope | None = scope
            nested_function = False
            while child is not None and child is not decl_scope:
                if child.kind == "function":
                    nested_function = True
                    break
                child = child.parent
            if nested_function:
                continue                # the function may be called after the declaration
            report_once(
                where, tokens[index].line,
                f"{name} is used here, before its {kind} declaration on line "
                f"{tokens[declared_at].line} in the same scope: the browser throws "
                f"\"Cannot access '{name}' before initialization\" and the rest of the block "
                f"never runs")
    return problems


def audit_script(code: str, where: str = "script") -> list[Problem]:
    """Audit one block on its own (a test, a scratch copy)."""
    return audit_tokens([(where, tokenize(code))])


def audit_page(page: str, name: str = "page") -> list[Problem]:
    """Audit every `<script>` of one rendered page together, as the browser would load them."""
    blocks, _problems = _split_scripts(page, name)
    return audit_tokens([(f"{name} script {number}", tokenize(code))
                         for number, code in enumerate(blocks, start=1)],
                        ids=_page_ids(page))


def audit_pages(pages: dict[str, str]) -> list[Problem]:
    """Audit every page the app serves: main, history and the four session tabs."""
    problems: list[Problem] = []
    for name, page in pages.items():
        problems.extend(audit_page(page, name))
    return problems


def report(problems: list[Problem]) -> str:
    """The failure text a test or the release gate prints."""
    return "\n".join(f"  - {problem}" for problem in problems)


_ID = re.compile(r"""\bid\s*=\s*(?:"([^"]*)"|'([^']*)')""")


def _page_ids(page: str) -> set[str]:
    """`id="x"` gives the page a global `x` in a browser; a script may use it by its bare name."""
    found: set[str] = set()
    for double, single in _ID.findall(page):
        value = double or single
        if value:
            found.add(value)
    return found


def _split_scripts(page: str, name: str = "page") -> tuple[list[str], list[Problem]]:
    """Every `<script>…</script>` body of a rendered page, in page order.

    The same rule `installer.script_check.split_scripts` uses (and the module both gates share):
    a block that is opened and never closed is a page problem, not a script problem.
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


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1
