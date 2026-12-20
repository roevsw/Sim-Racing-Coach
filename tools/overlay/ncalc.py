"""The expression dialect the Dash Studio overlays are written in — parsed, evaluated, rendered.

**Why this file exists.** Every text, every `Visible` and every rail width in `simhub/overlay/*.djson`
is a SimHub formula, and until now nothing in this tree could say what one *means*: the files were
edited and judged by eye, in a mock-up. v0.4.0 shipped with two formulas that looked right and were
not, and the rig found both by driving:

* a yes/no test written `isnull([X], null)`. With a fallback, `isnull` is a *coalesce* — it returns
  the value, not a yes or no — so what reached `Visible` was the number itself. It happens to work for
  a positive distance and reads as "show" for a zero; it is not a yes/no at all. The fix, on the rig,
  is `!isnull([X])`.
* an arrow that compared the corner's direction with `'L'`, while `analysis/names.py` says the word is
  `"left"` or `"right"` (`_direction`: `if text in {"l", "left"} return "left"`). The arrow only ever
  pointed one way.

Neither is visible in a screenshot when the value is not there yet. This module is what makes them
findable without driving: `tests/test_overlay_expressions.py` evaluates every formula in the shipped
files against a known state of the world and an unknown one, and
`docs/reference/overlay-expressions.md` is the catalogue — every form, what it means, and what it does
when the value is not there.

**What it is.** A tokeniser, a recursive-descent parser and an evaluator for the part of SimHub's NCalc
dialect our overlays use, with nothing outside the standard library: the shipped tree gains no
dependency. It is imported by the test and by the command line at the bottom of this file
(`python tools/overlay/ncalc.py --check simhub/overlay/*.djson`), which prints what each formula shows
in each of the sample states — the same three the test uses.

**What it is not.** It is not SimHub's NCalc. It does not model the stateful functions real dashboards
use (`changed`, `inertia`, `isincreasing`, `repeatindex`, all four in the driver's own HUD), the
JavaScript form two of that HUD's expressions are written in (`var … ; return …`), or `$prop(…)`.
A formula that needs one of those raises `NotModelled` naming it, so a file that grows one fails here
loudly instead of passing quietly.

`blink` is the one exception, because it is how a dashboard flashes anything and the driver asked for
a flash: it is modelled as *its condition*, with the alternation left to SimHub. The test therefore
proves the condition — the data the flash is drawn from — and never the timing; the rig is what shows
the timing. A flash over data that cannot support one is still a flash over nothing.

**The `+` rule SimHub has, and the defect it hid.** SimHub evaluates formulas with its own fork of
NCalc (`SHWotever/ncalc`, the one its wiki links to). Its `+` is
`if (left is string) String.Concat(left, right); else Numbers.Add(left, right);`, and
`Numbers.Add` parses a string operand with `Decimal.Parse`. So `'a' + 1` is `"a1"`, `1 + '2'` is
`3`, and `round(x, 0) + ' m'` throws .NET's `FormatException: Input string was not in a correct
format.` on the unit word — the exception SimHub logged for the brake and corner texts
(`BrakeInM`, `CornerToEntryM`, `CornerEntryKmh`) and why each text stopped for 30 s. The forms now
format the number to words before joining the unit (`format(round(x, 0), '0') + ' m'`), so the left
side of `+` is a string; `evaluate` raises `NumberFormatError` for the other shape.

**Where it could differ from SimHub, and why the forms do not care.** `if` is evaluated lazily here
*and* every function returns nothing for nothing, so a form gives the same answer whether SimHub
evaluates arguments eagerly or not. Arithmetic on an unknown value gives nothing here; .NET would
throw. Both are only reachable if a form forgets its guard, and a form that has to rely on either is
not in the catalogue. `round` is .NET's `Math.Round`, which breaks a tie towards the even digit, and
Python's `round` does the same; `format(x, '0')` is .NET's custom-number formatting, which breaks a tie
away from zero, and that is implemented here as such. A tie at exactly .5 is the only place the two
disagree, and no shipped form uses `round` on a .5 (braking distances are metres at 0.1 m resolution).
The last digit of a raw `double` turned into text is .NET Framework's own business; no shipped Text
binding returns a raw double, and `tests/test_overlay_expressions.py` says so.
"""

from __future__ import annotations

import json
import re
import sys
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence

__all__ = [
    "ExpressionError",
    "NotModelled",
    "NumberFormatError",
    "UnknownProperty",
    "parse",
    "evaluate",
    "shows",
    "text",
    "dotnet_format",
    "properties",
    "functions",
]


# --------------------------------------------------------------------------------------- errors
class ExpressionError(ValueError):
    """The formula is not in the dialect this file can read. The message says where."""


class NotModelled(ExpressionError):
    """A real SimHub feature this file deliberately does not model — named, not guessed at."""


class NumberFormatError(ExpressionError):
    """SimHub's NCalc threw .NET's `FormatException: Input string was not in a correct format.`

    SimHub's `+` is `String.Concat` only when its left side is a string; otherwise it is
    `Numbers.Add`, whose `Decimal.Parse` reads a string operand as a number. A unit word such as
    `" m"` is not one, so `round(x, 0) + ' m'` throws on the rig; this is the same failure here.
    """


class UnknownProperty(ExpressionError):
    """A name the sample state does not carry.

    On the rig a property nobody published reads as null, which is exactly how a misspelt name becomes
    an element that never appears and never complains. Here it is an error, so the test can catch it.
    """


#: Functions SimHub has (every one of them used in the driver's own SimHub 9.13 overlay) and this file
#: does not implement. Each entry is the sentence a failure prints: what it would do, and why it is not
#: here. They are refused rather than stubbed, because a stub would make a file that uses one pass.
NOT_MODELLED: dict[str, str] = {
    "changed": "a value with memory: it says whether this value differs from the one a while ago",
    "inertia": "smooths a value over time, and so needs the dashboard's tick, which a test does not have",
    "isincreasing": "a value with memory: it says whether this number has risen in the last while",
    "repeatindex": "the index of this element among its repeats",
    "in": "membership in a list — one use in the driver's own HUD, meaning not checked here; write it "
          "out with `or`",
    "right": "characters from a string",
    "toshorttime": "a duration as words",
    "secondstotimespan": "seconds to a duration",
    "timespantoseconds": "a duration to seconds",
    "pow": "a power",
    "exp": "e to the power",
    "log": "a logarithm",
    "prop": "reads another property by name from inside a formula",
    "contains": "a substring test",
    "startswith": "a prefix test",
}

#: Functions this file does implement, with the reason each one is here.
MODELLED = {
    "isnull": "one argument asks 'is it unknown'; two arguments take the second when the first is unknown",
    "if": "chooses between two values, and only the chosen one is evaluated",
    "round": ".NET Math.Round: digits after the point, half to even",
    "abs": "size without sign",
    "min": "the smaller of its arguments",
    "max": "the larger of its arguments",
    "format": ".NET custom number formatting, the subset the overlays use",
    "blink": "a flash: its condition, with SimHub alternating it on the period it is given",
}


# ------------------------------------------------------------------------------------- tokens
_TOKEN = re.compile(
    r"""
      (?P<space>\s+)
    | (?P<property>\[[^\]]*\])
    | (?P<number>\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)
    | (?P<string>'[^']*'|"[^"]*")
    | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
    | (?P<op><=|>=|<>|!=|==|&&|\|\||[=<>!+\-*/%(),])
    """,
    re.VERBOSE,
)

_KEYWORDS = {"and", "or", "not", "true", "false", "null"}


def _tokens(expression: str) -> Iterator[tuple[str, str]]:
    position = 0
    while position < len(expression):
        match = _TOKEN.match(expression, position)
        if match is None:
            raise ExpressionError(
                f"cannot read {expression[position]!r} at {position} in {expression!r}"
            )
        position = match.end()
        kind = match.lastgroup or ""
        if kind == "space":
            continue
        yield kind, match.group()


# -------------------------------------------------------------------------------------- parsing
#: A parsed formula is nested tuples: ("num", v) ("str", s) ("prop", name) ("call", f, args)
#: ("bin", op, left, right) ("un", op, operand). Small enough to print in a failure message.
Node = tuple


class _Parser:
    def __init__(self, expression: str, tokens: Sequence[tuple[str, str]]) -> None:
        self.expression = expression
        self.tokens = tokens
        self.index = 0

    # -- helpers
    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.index] if self.index < len(self.tokens) else None

    def take(self) -> tuple[str, str]:
        token = self.peek()
        if token is None:
            raise ExpressionError(f"the formula ends early: {self.expression!r}")
        self.index += 1
        return token

    def accept(self, *texts: str) -> str | None:
        token = self.peek()
        if token is not None and token[1] in texts:
            self.index += 1
            return token[1]
        return None

    def expect(self, text: str) -> None:
        got = self.accept(text)
        if got is None:
            token = self.peek()
            where = "the end" if token is None else repr(token[1])
            raise ExpressionError(f"expected {text!r} but found {where} in {self.expression!r}")

    # -- grammar, loosest first
    def formula(self) -> Node:
        return self.either()

    def either(self) -> Node:
        node = self.both()
        while self.accept("or", "||"):
            node = ("bin", "or", node, self.both())
        return node

    def both(self) -> Node:
        node = self.negation()
        while self.accept("and", "&&"):
            node = ("bin", "and", node, self.negation())
        return node

    def negation(self) -> Node:
        if self.accept("!", "not"):
            return ("un", "not", self.negation())
        return self.comparison()

    def comparison(self) -> Node:
        node = self.sum()
        operator = self.accept("=", "==", "!=", "<>", "<", "<=", ">", ">=")
        if operator is not None:
            # NCalc lets these chain; nothing in our files does, and a chain would silently mean
            # something different from what it reads like. Refused rather than guessed.
            if self.peek() is not None and self.peek()[1] in {"=", "==", "!=", "<>", "<", "<=", ">", ">="}:
                raise NotModelled(f"a chain of comparisons in {self.expression!r}")
            return ("bin", operator, node, self.sum())
        return node

    def sum(self) -> Node:
        node = self.product()
        while True:
            operator = self.accept("+", "-")
            if operator is None:
                return node
            node = ("bin", operator, node, self.product())

    def product(self) -> Node:
        node = self.unary()
        while True:
            operator = self.accept("*", "/", "%")
            if operator is None:
                return node
            node = ("bin", operator, node, self.unary())

    def unary(self) -> Node:
        operator = self.accept("-", "+")
        if operator is not None:
            return ("un", operator, self.unary())
        return self.atom()

    def atom(self) -> Node:
        token = self.take()
        kind, text_of = token
        if kind == "number":
            return ("num", float(text_of) if any(c in text_of for c in ".eE") else int(text_of))
        if kind == "string":
            return ("str", text_of[1:-1])
        if kind == "property":
            name = text_of[1:-1]
            if not name.strip():
                raise ExpressionError(f"an empty property name in {self.expression!r}")
            return ("prop", name)
        if kind == "name":
            lowered = text_of.lower()
            if lowered == "true":
                return ("bool", True)
            if lowered == "false":
                return ("bool", False)
            if lowered == "null":
                return ("null", None)
            if self.accept("(") is not None:
                return ("call", text_of, self.arguments())
            raise ExpressionError(
                f"the bare word {text_of!r} is not a value in {self.expression!r} — a property is "
                f"written in square brackets"
            )
        if text_of == "(":
            node = self.formula()
            self.expect(")")
            return node
        raise ExpressionError(f"{text_of!r} is not the start of a value in {self.expression!r}")

    def arguments(self) -> list[Node]:
        arguments: list[Node] = []
        if self.accept(")") is not None:
            return arguments
        arguments.append(self.argument())
        while self.accept(",") is not None:
            arguments.append(self.argument())
        self.expect(")")
        return arguments

    def argument(self) -> Node:
        """One value in a call — or a bare word, which only `blink` may read as its flash's name."""
        token = self.peek()
        if token is not None and token[0] == "name" and token[1].lower() not in _KEYWORDS:
            after = self.tokens[self.index + 1] if self.index + 1 < len(self.tokens) else None
            if after is not None and after[1] in {",", ")"}:
                self.index += 1
                return ("word", token[1])
        return self.formula()


def parse(expression: str) -> Node:
    """One formula as a tree. Raises `ExpressionError` when it is not in this dialect."""
    if not isinstance(expression, str):
        raise ExpressionError(f"a formula is text, not {type(expression).__name__}")
    parser = _Parser(expression, list(_tokens(expression)))
    if not parser.tokens:
        raise ExpressionError("an empty formula")
    node = parser.formula()
    if parser.peek() is not None:
        raise ExpressionError(
            f"the formula does not end where it should: {parser.peek()[1]!r} is left over in "
            f"{expression!r}"
        )
    return node


# ------------------------------------------------------------------------------------ evaluating
def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _truthy(value: Any) -> bool:
    """What `Visible` and `if` make of a value.

    A bool is itself; nothing is false; a number is true when it is not zero; a word is true when it is
    not empty. SimHub's own rule for a Text binding is the .NET one, and no shipped form leans on it:
    every `Visible` in both files is a formula that returns a bool.
    """
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value != ""
    if _is_number(value):
        return value != 0
    return bool(value)


def _equal(left: Any, right: Any) -> bool:
    if left is None or right is None:
        return left is None and right is None
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool) and left == right
    if isinstance(left, str) or isinstance(right, str):
        return isinstance(left, str) and isinstance(right, str) and left == right
    return float(left) == float(right)


def _order(operator: str, left: Any, right: Any, expression: str) -> bool:
    if left is None or right is None:
        # An unknown value is not less than, nor more than, anything — not even another unknown.
        # Every form that compares coalesces first, so this branch is a guard against a form that
        # forgot, not a rule worth relying on.
        return False
    if isinstance(left, str) and isinstance(right, str):
        pair: tuple[Any, Any] = (left, right)
    elif _is_number(left) and _is_number(right):
        pair = (float(left), float(right))
    else:
        raise NotModelled(
            f"comparing {type(left).__name__} with {type(right).__name__} by {operator} in {expression!r}"
        )
    a, b = pair
    return {
        "<": a < b,
        "<=": a <= b,
        ">": a > b,
        ">=": a >= b,
    }[operator]


def evaluate(expression: str | Node, values: Mapping[str, Any]) -> Any:
    """What the formula gives, given one value for every name it reads.

    `values` is keyed by the text inside the square brackets, exactly as the file writes it:
    `"[SimCoachOverlay.DeltaBest]"` is looked up as `"SimCoachOverlay.DeltaBest"`. A name that is not
    there is an error (`UnknownProperty`), not a null — see that class.
    """
    node = parse(expression) if isinstance(expression, str) else expression
    return _eval(node, values, expression if isinstance(expression, str) else "")


def _eval(node: Node, values: Mapping[str, Any], expression: str) -> Any:
    kind = node[0]
    if kind == "num" or kind == "str" or kind == "bool":
        return node[1]
    if kind == "word":
        # Only `blink`'s first argument may be a bare word (the driver's own overlay writes
        # `blink(Redline, 250, …)`), and only that function may read one.
        raise NotModelled(
            f"the bare word {node[1]!r} is not a value in {expression!r} — only blink() takes one, as "
            f"the name of the flash"
        )
    if kind == "null":
        return None
    if kind == "prop":
        name = node[1]
        try:
            return values[name]
        except KeyError:
            raise UnknownProperty(
                f"[{name}] has no value in this sample state; on the rig it would read as null"
            ) from None
    if kind == "un":
        operator, operand = node[1], _eval(node[2], values, expression)
        if operator == "not":
            return not _truthy(operand)
        if operand is None:
            return None
        if not _is_number(operand):
            raise NotModelled(f"a sign on the {type(operand).__name__} {operand!r} in {expression!r}")
        return -operand if operator == "-" else operand
    if kind == "bin":
        return _binary(node[1], node[2], node[3], values, expression)
    if kind == "call":
        return _call(node[1], node[2], values, expression)
    raise ExpressionError(f"a tree node this file does not know: {kind!r}")


def _binary(operator: str, left_node: Node, right_node: Node, values: Mapping[str, Any],
            expression: str) -> Any:
    # `and` and `or` stop at the answer, as C# does. Both readings give the same answer for every form
    # in the catalogue, because every function here returns nothing for nothing rather than throwing.
    if operator in {"and", "&&"}:
        if not _truthy(_eval(left_node, values, expression)):
            return False
        return _truthy(_eval(right_node, values, expression))
    if operator in {"or", "||"}:
        if _truthy(_eval(left_node, values, expression)):
            return True
        return _truthy(_eval(right_node, values, expression))

    left = _eval(left_node, values, expression)
    right = _eval(right_node, values, expression)

    if operator in {"=", "=="}:
        return _equal(left, right)
    if operator in {"!=", "<>"}:
        return not _equal(left, right)
    if operator in {"<", "<=", ">", ">="}:
        return _order(operator, left, right, expression)

    if operator == "+":
        # SimHub's NCalc is not C#: `if (left is string) String.Concat(left, right); else
        # Numbers.Add(left, right)`. A word on the left joins; a word on the right of a number is
        # parsed as a decimal — and a unit is not one.
        if isinstance(left, str):
            return left + text(right)
        if left is None or right is None:
            return None
        if isinstance(right, str):
            return _numbers_add(left, right, expression)
        if not (_is_number(left) and _is_number(right)):
            raise NotModelled(f"{left!r} + {right!r} in {expression!r}")
        return left + right

    if left is None or right is None:
        return None
    if not (_is_number(left) and _is_number(right)):
        raise NotModelled(f"{left!r} {operator} {right!r} in {expression!r}")
    if operator == "-":
        return left - right
    if operator == "*":
        return left * right
    if operator == "/":
        if right == 0:
            raise ExpressionError(f"division by zero in {expression!r}")
        return left / right
    if operator == "%":
        if right == 0:
            raise ExpressionError(f"a remainder by zero in {expression!r}")
        return left % right
    raise ExpressionError(f"an operator this file does not know: {operator!r}")


def _numbers_add(left: Any, right: str, expression: str) -> Any:
    """`Numbers.Add(left, right)` for a word on the right: `Decimal.Parse` the word.

    SimHub's NCalc reads a word beside `+` as a decimal, so `1 + '2'` is `3`. A unit word (`' m'`,
    `' km/h'`) is not a number and `Decimal.Parse` throws
    `FormatException: Input string was not in a correct format.` — the exception SimHub logged for
    the brake and corner texts.
    """
    try:
        parsed = Decimal(right.strip())
    except InvalidOperation:
        raise NumberFormatError(
            "Input string was not in a correct format. — SimHub's NCalc parses a word beside `+` "
            f"as a decimal, and {right!r} is not a number ({expression!r})"
        ) from None
    if not parsed.is_finite():
        raise NumberFormatError(
            f"Input string was not in a correct format. — {right!r} is not a finite decimal "
            f"({expression!r})"
        )
    return left + float(parsed)


def _call(name: str, arguments: Sequence[Node], values: Mapping[str, Any], expression: str) -> Any:
    match = next((key for key in MODELLED if key.lower() == name.lower()), None)
    if match is None:
        for known, why in NOT_MODELLED.items():
            if known.lower() == name.lower():
                raise NotModelled(f"{name}() is not modelled here: {why}")
        raise NotModelled(f"{name}() is not a function this file knows ({expression!r})")

    def argument(index: int) -> Any:
        return _eval(arguments[index], values, expression)

    def arity(low: int, high: int) -> None:
        if not low <= len(arguments) <= high:
            wanted = str(low) if low == high else f"{low} or {high}"
            raise ExpressionError(
                f"{name}() takes {wanted} values, not {len(arguments)} ({expression!r})"
            )

    if match == "isnull":
        arity(1, 2)
        value = argument(0)
        if len(arguments) == 1:
            return value is None
        return argument(1) if value is None else value
    if match == "if":
        arity(3, 3)
        return argument(1) if _truthy(argument(0)) else argument(2)
    if match == "round":
        arity(1, 2)
        value = argument(0)
        if value is None:
            return None
        if not _is_number(value):
            raise NotModelled(f"round() of the {type(value).__name__} {value!r} ({expression!r})")
        digits = 0 if len(arguments) == 1 else argument(1)
        if digits is None:
            return None
        if not isinstance(digits, int) or isinstance(digits, bool):
            raise NotModelled(f"round() to {digits!r} places ({expression!r})")
        # .NET Math.Round without MidpointRounding is half-to-even, which is what Python's round does.
        return float(round(float(value), digits))
    if match == "abs":
        arity(1, 1)
        value = argument(0)
        if value is None:
            return None
        if not _is_number(value):
            raise NotModelled(f"abs() of the {type(value).__name__} {value!r} ({expression!r})")
        return abs(value)
    if match in {"min", "max"}:
        arity(2, 64)
        numbers = [argument(index) for index in range(len(arguments))]
        if any(number is None for number in numbers):
            return None
        if not all(_is_number(number) for number in numbers):
            raise NotModelled(f"{name}() of {numbers!r} ({expression!r})")
        return (min if match == "min" else max)(numbers)
    if match == "blink":
        arity(3, 3)
        tag = arguments[0]
        #: a bare word (`blink(Redline, 250, …)`, as the driver's own HUD writes it) or a quoted name
        #: (`blink('PitMatrixBlinker', 500, 1)`, as the RSC 8x8 LED Matrix writes it): both are in
        #: installed dashboards, so both are read here.
        if tag[0] not in ("word", "str"):
            raise NotModelled(f"blink() wants a name first, not {tag!r} ({expression!r})")
        period = argument(1)
        if not _is_number(period):
            raise NotModelled(f"blink() with the period {period!r} ({expression!r})")
        # SimHub alternates the condition on `period` milliseconds; that timing is SimHub's and is not
        # modelled here. What is modelled is the data the flash stands on: the condition, unknown-safe.
        return _truthy(argument(2))
    if match == "format":
        arity(1, 2)
        value = argument(0)
        pattern = "" if len(arguments) == 1 else argument(1)
        if not isinstance(pattern, str):
            raise NotModelled(f"format() with the pattern {pattern!r} ({expression!r})")
        return dotnet_format(value, pattern)
    raise ExpressionError(f"{name}() reached no implementation")


# ------------------------------------------------------------------------------------- rendering
def text(value: Any) -> str:
    """What a `Text` binding shows for this value, before any `FormatString`.

    Unknown shows nothing at all. That is the whole mechanism behind "a number shows a value or
    nothing": `isnull([X], null)` hands `Text` either the number or a null, and a null is the empty
    string. A bool here would show `True` or `False` in the middle of the overlay, which is why the
    test refuses one.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        # .NET Framework 4.8 prints a double in fifteen significant digits and this prints the
        # shortest round trip; the two can differ in the last digit. No shipped Text binding returns
        # a raw double (the test asserts that), so nothing displayed depends on this line.
        return repr(value)
    return str(value)


def _format_sections(pattern: str) -> list[str]:
    sections = pattern.split(";")
    if len(sections) > 2:
        raise NotModelled(f"a format string with {len(sections)} sections: {pattern!r}")
    return sections


def dotnet_format(value: Any, pattern: str) -> Any:
    """`format(x, pattern)` for the patterns the overlays use: `''`, `0`, `0.0`, `0.00`, `+0.00;-0.00`.

    .NET's custom number formats, the part of them that is written in our files and no more: a run of
    `0`s with an optional sign, an optional decimal point and up to three decimal places, and one
    optional `;` separating the shape for a value that is not negative from the shape for one that is.
    Rounding is what .NET does — away from zero on a tie, unlike `Math.Round`. A pattern outside that
    set is refused by name (`NotModelled`) rather than formatted wrongly.

    An unknown value stays unknown: `format(null, '0')` gives nothing here. Our files only ever call
    `format` behind a guard, so what SimHub does with a null there is not something they rely on.
    """
    if value is None:
        return None
    if pattern == "":
        return text(value)
    if isinstance(value, bool) or isinstance(value, str):
        raise NotModelled(f"format() of the {type(value).__name__} {value!r} with {pattern!r}")
    if not _is_number(value):
        raise NotModelled(f"format() of {value!r} with {pattern!r}")

    sections = _format_sections(pattern)
    negative = value < 0
    section = sections[1] if (negative and len(sections) == 2) else sections[0]

    prefix = ""
    rest = section
    while rest and rest[0] in "+- ":
        prefix += rest[0]
        rest = rest[1:]
    if prefix.strip() and len(sections) == 1:
        # With one section, where .NET puts the minus of a negative value beside a literal sign is not
        # something this file is willing to guess; the overlays write two sections (`+0.00;-0.00`).
        raise NotModelled(f"a sign in a one-section format string: {pattern!r}")
    if not rest or set(rest) - set("0.#"):
        raise NotModelled(f"a format string this file does not read: {pattern!r}")
    if "," in rest:
        raise NotModelled(f"a thousands separator in {pattern!r}")
    places = len(rest.split(".", 1)[1]) if "." in rest else 0
    if places > 3:
        raise NotModelled(f"{places} decimal places in {pattern!r}")

    magnitude = -value if negative else value
    quantum = Decimal(1).scaleb(-places)
    try:
        scaled = Decimal(str(magnitude)).quantize(quantum, rounding=ROUND_HALF_UP)
    except InvalidOperation as error:  # pragma: no cover - a value too large for the pattern
        raise NotModelled(f"{value!r} will not fit {pattern!r}: {error}") from None
    digits = f"{scaled:.{places}f}"
    # With two sections the minus is the second section's own literal; with one section .NET puts the
    # minus in front of the digits, and a value that rounds to zero has no sign at all (-0.4 is "0").
    if len(sections) == 1:
        sign = "-" if (negative and scaled != 0) else ""
        return sign + prefix + digits
    return prefix + digits


def shows(expression: str | Node, values: Mapping[str, Any], binding: str = "Text") -> str:
    """What one binding shows, in one state: the text, or `shown` / `hidden` for `Visible`.

    A `Text` binding may carry a `FormatString` beside its formula (`delta` does: `+0.00;-0.00`), and
    then the number is formatted by that instead of by `text()`. This function takes the expression
    only, so the test applies the format string itself where the file has one; `binding` selects
    between a value's text and a visibility's words.
    """
    value = evaluate(expression, values)
    if binding == "Visible":
        if not isinstance(value, bool):
            raise ExpressionError(
                f"a Visible binding gave {value!r}, which is not a yes or a no — the overlay would "
                f"read it as {_truthy(value)}"
            )
        return "shown" if value else "hidden"
    return text(value)


def render(expression: str | Node, values: Mapping[str, Any], format_string: str | None = None) -> str:
    """One `Text` binding as the driver sees it: the value, the binding's `FormatString`, or nothing."""
    value = evaluate(expression, values)
    if value is None:
        return ""
    if format_string:
        if isinstance(value, str):
            # A binding that builds its words in the formula and also carries a FormatString is asking
            # .NET to format a string with a number pattern. Nothing in the shipped files does it, and
            # a file that starts to is a defect rather than a difference of dialect.
            raise ExpressionError(
                f"the formula already gives the words {value!r} and the binding also carries the "
                f"format string {format_string!r}"
            )
        return dotnet_format(value, format_string)
    return text(value)


# ------------------------------------------------------------------------------------ inspection
def _walk(node: Node) -> Iterator[Node]:
    yield node
    kind = node[0]
    if kind == "call":
        for argument in node[2]:
            yield from _walk(argument)
    elif kind == "bin":
        yield from _walk(node[2])
        yield from _walk(node[3])
    elif kind == "un":
        yield from _walk(node[2])


def properties(expression: str | Node) -> tuple[str, ...]:
    """Every `[name]` the formula reads, in the order it reads them, once each."""
    node = parse(expression) if isinstance(expression, str) else expression
    seen: list[str] = []
    for item in _walk(node):
        if item[0] == "prop" and item[1] not in seen:
            seen.append(item[1])
    return tuple(seen)


def functions(expression: str | Node) -> tuple[str, ...]:
    """Every function the formula calls, once each."""
    node = parse(expression) if isinstance(expression, str) else expression
    seen: list[str] = []
    for item in _walk(node):
        if item[0] == "call" and item[1].lower() not in seen:
            seen.append(item[1].lower())
    return tuple(seen)


# ----------------------------------------------------------------------------------------- the CLI
def _sample_value(text_of: str) -> Any:
    """A value from a command line: JSON where it parses, the word itself where it does not."""
    try:
        return json.loads(text_of)
    except ValueError:
        return text_of


def _samples():
    """`tools/overlay/samples.py`, whether this file is imported as a module or run as a script."""
    try:
        from . import samples
    except ImportError:  # run as a file, not as part of the package
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from tools.overlay import samples
    return samples


def _console() -> None:
    """Let the command print `◄` on a console that is not UTF-8.

    `--check` prints what every formula shows, and the corner arrow is `◄` or `►`. Windows' console
    is cp1252 unless the driver changed it, and a stream in cp1252 raises `UnicodeEncodeError` on the
    arrow: the command died with a traceback instead of checking the file. A stream that can be
    reconfigured is pointed at UTF-8; one that cannot be (a caller's own capture) is left alone, and
    `?` stands in for a character it cannot draw, because a replaced glyph is a check that ran.
    """
    for options in ({"encoding": "utf-8", "errors": "replace"}, {"errors": "replace"}):
        try:
            sys.stdout.reconfigure(**options)
            return
        except (AttributeError, ValueError, OSError):
            continue


def _main(argv: Sequence[str]) -> int:
    import argparse

    _console()
    parser = argparse.ArgumentParser(
        prog="ncalc",
        description="Evaluate a SimHub formula, or say what every formula in a .djson shows.",
    )
    parser.add_argument("expression", nargs="?", help="the formula, in quotes")
    parser.add_argument("--set", action="append", default=[], metavar="NAME=VALUE",
                        help="a value for a name inside the brackets; repeatable")
    parser.add_argument("--format", default=None, metavar="PATTERN",
                        help="a Text binding's FormatString")
    parser.add_argument("--check", action="append", default=[], metavar="FILE.djson",
                        help="walk a dashboard file and print what each formula shows; repeatable")
    parser.add_argument("--sample", default="known", choices=["known", "unknown", "absent"],
                        help="which state of the world --set starts from (default: known)")
    arguments = parser.parse_args(argv)

    samples = _samples()  # only --check and --set need the sample states

    if arguments.check:
        return _check(arguments.check, arguments.sample)

    if not arguments.expression:
        parser.print_usage()
        return 2
    values = dict(samples.SCENARIOS[arguments.sample])
    for item in arguments.set:
        name, _, value = item.partition("=")
        if not _:
            parser.error(f"--set wants NAME=VALUE, not {item!r}")
        values[name.strip().strip("[]")] = _sample_value(value)
    try:
        value = evaluate(arguments.expression, values)
        shown = render(arguments.expression, values, arguments.format)
    except ExpressionError as error:
        print(f"error   {error}")
        return 1
    print(f"value   {value!r}")
    print(f"text    {shown!r}")
    return 0


def _check(paths: Iterable[str], sample: str) -> int:
    """Walk each dashboard file and print what every formula shows in every sample state.

    Exits 1 when something is wrong the same way the test would say it: a formula that does not parse,
    a `Visible` that is not a yes or a no, or an element that is shown while it has nothing to show
    (empty, or the sentinel word `unknown`). Run it on a file before shipping it.
    """
    samples = _samples()

    problems = 0
    for path in paths:
        dashboard = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        print(f"\n{path}")
        for screen in dashboard.get("Screens", []):
            for item in screen.get("Items", []):
                bindings = item.get("Bindings") or {}
                if not bindings:
                    continue
                print(f"  {item.get('Name', '?')}")
                for property_name, _ in sorted(bindings.items()):
                    formula, format_string = _binding(item, property_name)
                    if not formula:
                        continue
                    columns = []
                    for name, values in samples.SCENARIOS.items():
                        try:
                            columns.append(f"{name}={_showed(formula, values, property_name, format_string)!r}")
                        except ExpressionError as error:
                            problems += 1
                            columns.append(f"{name}=FAILED ({error})")
                    print(f"    {property_name:8} {formula}")
                    print(f"             {'  '.join(columns)}")
                problems += _nothing_shown(item, bindings, samples)
    return 1 if problems else 0


def _binding(item: dict, property_name: str) -> tuple[str, str | None]:
    """One item's formula for one property, with the binding's `FormatString` if it carries one."""
    binding = (item.get("Bindings") or {}).get(property_name) or {}
    return ((binding.get("Formula") or {}).get("Expression", ""), binding.get("FormatString"))


def _showed(formula: str, values: Mapping[str, Any], property_name: str,
            format_string: str | None) -> str:
    """What one binding shows in one state: `shown`/`hidden` for `Visible`, the text for everything else."""
    if property_name == "Visible":
        return shows(formula, values, "Visible")
    return render(formula, values, format_string)


def _nothing_shown(item: dict, bindings: Mapping[str, Any], samples) -> int:
    """The invariant, counted: an element that is shown must have something to show."""
    problems = 0
    for name, values in samples.SCENARIOS.items():
        if "Visible" in bindings:
            formula, format_string = _binding(item, "Visible")
            try:
                if _showed(formula, values, "Visible", format_string) == "hidden":
                    continue
            except ExpressionError:
                continue  # not a yes or a no: already counted where it was printed
        elif item.get("Visible", True) is not True:
            continue
        for property_name in bindings:
            if property_name != "Text":  # a switch that is off and a width's floor are not "empty"
                continue
            formula, format_string = _binding(item, property_name)
            if not formula:
                continue
            try:
                text = _showed(formula, values, property_name, format_string)
            except ExpressionError:
                continue  # already counted where it was printed
            if text in {"", "unknown"}:
                problems += 1
                print(f"    PROBLEM ({name}): {property_name} is shown as {text!r}")
    return problems


if __name__ == "__main__":  # pragma: no cover - the command line
    raise SystemExit(_main(sys.argv[1:]))
