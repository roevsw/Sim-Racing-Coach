"""The part of SimHub's formula language the overlays use, so a test can say what a run means.

The overlays' expressions are SimHub's, which is NCalc: `[a.b.c]` is a value, `isnull(x, y)` is x or
y when x is null, `if(c, x, y)`, `round`, `abs`, `min`, `max`, `format(x, '0')`, `=`, `<>`, `<`, `>`,
`and`, `or`, `not`, `+ - * /`. This module parses and evaluates exactly that and nothing else; it is
here so that a test can ask an expression what it draws instead of asking which name it mentions.

Three places where the language is not Python, and all are load-bearing in the overlays:

* **`null` is a value.** `null = 5` is false, `null <> 5` is true and `null >= 0` is false.
* **`isnull` asks with one argument and defaults with two.** `isnull([X])` is true exactly while X is
  absent — that is the yes/no test the overlays use — and `isnull([X], 0)` is X, or 0 when X is
  absent. The rig's bug was a yes/no test written as `isnull([X], null)`: with two arguments it
  returns the *value*, not true or false, so a text run showed `0` or a word instead of hiding.
* **`+` joins only when the left side is a string.** SimHub's NCalc is not C#: `'a' + 1` is `"a1"`,
  but `round(x, 0) + ' m'` goes to `Numbers.Add`, whose `Decimal.Parse(" m")` throws
  `FormatException: Input string was not in a correct format.` — the exception SimHub logged for the
  brake and corner texts. Every unit is joined after `format(...)`, so the number is already words
  when `+` sees it.

Known limits, because this is a checking tool and not SimHub: `round` is Python's, so an exact .5
rounds to even where .NET rounds away from zero (no expression in the overlays has an exact .5);
`format` understands `'0'` and `'0.0'` and nothing else; there is no `inertia` or `changed`, and
`blink` is its own value, not a flash — the same reading `tools/overlay/ncalc.py` takes, and the reason
a renderer can draw an element whose visibility flashes without pretending to know when it will.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

TOKEN = re.compile(r"""
    (?P<space>\s+)
  | (?P<ref>\[[^\]]+\])
  | (?P<number>\d+\.\d+|\d+)
  | (?P<string>'[^']*')
  | (?P<op><>|!=|==|<=|>=|[=<>+\-*/()!,])
  | (?P<word>[A-Za-z_][A-Za-z_0-9]*)
""", re.VERBOSE)


class FormulaError(ValueError):
    """The expression is outside the subset this module reads."""


def tokenize(text: str) -> list[tuple[str, str]]:
    tokens, position = [], 0
    while position < len(text):
        match = TOKEN.match(text, position)
        if not match:
            raise FormulaError(f"cannot read {text[position:position + 20]!r} in {text!r}")
        position = match.end()
        kind = match.lastgroup
        if kind != "space":
            tokens.append((kind, match.group()))
    return tokens


class Parser:
    def __init__(self, text: str):
        self.text = text
        self.tokens = tokenize(text)
        self.at = 0

    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.at] if self.at < len(self.tokens) else None

    def take(self, expected: str | None = None) -> tuple[str, str]:
        token = self.peek()
        if token is None:
            raise FormulaError(f"{self.text!r} ends too early")
        if expected is not None and token[1].lower() != expected:
            raise FormulaError(f"{self.text!r}: expected {expected!r}, found {token[1]!r}")
        self.at += 1
        return token

    def parse(self):
        node = self.parse_or()
        if self.peek() is not None:
            raise FormulaError(f"{self.text!r}: {self.peek()[1]!r} is left over")
        return node

    def parse_or(self):
        node = self.parse_and()
        while self.peek() and self.peek()[1].lower() == "or":
            self.take()
            node = ("or", node, self.parse_and())
        return node

    def parse_and(self):
        node = self.parse_not()
        while self.peek() and self.peek()[1].lower() == "and":
            self.take()
            node = ("and", node, self.parse_not())
        return node

    def parse_not(self):
        token = self.peek()
        if token and token[1].lower() == "not":
            self.take()
            return ("not", self.parse_not())
        if token and token[1] == "!":
            self.take()
            return ("not", self.parse_not())
        return self.parse_compare()

    def parse_compare(self):
        node = self.parse_add()
        token = self.peek()
        if token and token[1] in ("=", "==", "<>", "!=", "<", ">", "<=", ">="):
            operator = {"==": "=", "!=": "<>"}.get(self.take()[1], self.tokens[self.at - 1][1])
            node = ("compare", operator, node, self.parse_add())
        return node

    def parse_add(self):
        node = self.parse_mul()
        while self.peek() and self.peek()[1] in ("+", "-"):
            operator = self.take()[1]
            node = ("arith", operator, node, self.parse_mul())
        return node

    def parse_mul(self):
        node = self.parse_unary()
        while self.peek() and self.peek()[1] in ("*", "/"):
            operator = self.take()[1]
            node = ("arith", operator, node, self.parse_unary())
        return node

    def parse_unary(self):
        if self.peek() and self.peek()[1] == "-":
            self.take()
            return ("negate", self.parse_unary())
        return self.parse_atom()

    def parse_atom(self):
        kind, text = self.take()
        if kind == "ref":
            return ("ref", text[1:-1])
        if kind == "number":
            return ("literal", float(text) if "." in text else int(text))
        if kind == "string":
            return ("literal", text[1:-1])
        if kind == "word":
            lowered = text.lower()
            if lowered in ("true", "false"):
                return ("literal", lowered == "true")
            if lowered == "null":
                return ("literal", None)
            if self.peek() and self.peek()[1] == "(":
                self.take("(")
                arguments = []
                if self.peek() and self.peek()[1] != ")":
                    arguments.append(self.parse_or())
                    while self.peek() and self.peek()[1] == ",":
                        self.take()
                        arguments.append(self.parse_or())
                self.take(")")
                return ("call", lowered, arguments)
            raise FormulaError(f"{self.text!r}: {text!r} is not a function call")
        if text == "(":
            node = self.parse_or()
            self.take(")")
            return node
        raise FormulaError(f"{self.text!r}: cannot start with {text!r}")


def parse(text: str):
    return Parser(text).parse()


def words(value) -> str:
    """A value as SimHub would join it to a string."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def truth(value) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return value != ""


def number(value) -> float:
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value)
    raise FormulaError(f"{value!r} is not a number")


def _format(value, spec: str) -> str:
    if value is None:
        return ""
    spec = spec.strip()
    if spec == "0":
        return f"{number(value):.0f}"
    if spec == "0.0":
        return f"{number(value):.1f}"
    raise FormulaError(f"format {spec!r} is outside this module's subset")


def evaluate(node, state: dict | None = None):
    state = state or {}
    kind = node[0]
    if kind == "literal":
        return node[1]
    if kind == "ref":
        return state.get(node[1])
    if kind == "negate":
        return -number(evaluate(node[1], state))
    if kind == "not":
        return not truth(evaluate(node[1], state))
    if kind == "and":
        # NCalc's `and` and `or` do not evaluate the right side when the left decides it, and the
        # overlays rely on that: `!isnull([X]) and isnull([X], 0) >= -1` asks about X on both sides.
        return truth(evaluate(node[1], state)) and truth(evaluate(node[2], state))
    if kind == "or":
        return truth(evaluate(node[1], state)) or truth(evaluate(node[2], state))
    if kind == "arith":
        operator, left, right = node[1], evaluate(node[2], state), evaluate(node[3], state)
        if operator == "+":
            if isinstance(left, str):
                # SimHub's NCalc: `if (left is string) String.Concat(left, right)`.
                return left + words(right)
            if isinstance(right, str):
                # Otherwise `Numbers.Add`, whose `Decimal.Parse` reads a word beside `+` as a
                # number and throws "Input string was not in a correct format." on a unit.
                try:
                    right = float(Decimal(right.strip()))
                except InvalidOperation:
                    raise FormulaError(
                        "SimHub's NCalc reads a word on the right of `+` as a number and "
                        f"{right!r} is not one: Input string was not in a correct format."
                    ) from None
            return number(left) + number(right)
        if operator == "-":
            return number(left) - number(right)
        if operator == "*":
            return number(left) * number(right)
        return number(left) / number(right)
    if kind == "compare":
        operator, left, right = node[1], evaluate(node[2], state), evaluate(node[3], state)
        if operator == "=":
            return left is not None and right is not None and _same(left, right)
        if operator == "<>":
            return not (left is not None and right is not None and _same(left, right))
        if left is None or right is None:
            return False
        return {"<": lambda: number(left) < number(right),
                ">": lambda: number(left) > number(right),
                "<=": lambda: number(left) <= number(right),
                ">=": lambda: number(left) >= number(right)}[operator]()
    if kind == "call":
        name = node[1]
        # `if` and `isnull` choose one of their arguments, so the other is never evaluated: an
        # expression such as `if(isnull([X]), null, round([X], 0))` is how a reading that is unknown
        # draws nothing instead of failing to be rounded.
        if name == "if":
            return (evaluate(node[2][1], state) if truth(evaluate(node[2][0], state))
                    else evaluate(node[2][2], state))
        if name == "isnull":
            first = evaluate(node[2][0], state)
            if len(node[2]) == 1:
                # One argument asks whether it is there: the rig's yes/no test. `!isnull([X])` is true
                # exactly while X is present, and `if(isnull([X]), …)` is the same question the other
                # way round. With two arguments it is a default: `isnull([X], 0)` is X, or 0.
                return first is None
            return first if first is not None else evaluate(node[2][1], state)
        arguments = [evaluate(argument, state) for argument in node[2]]
        if name == "round":
            return round(number(arguments[0]), int(arguments[1]) if len(arguments) > 1 else 0)
        if name == "abs":
            return abs(number(arguments[0]))
        if name == "min":
            return min(number(argument) for argument in arguments)
        if name == "max":
            return max(number(argument) for argument in arguments)
        if name == "format":
            return _format(arguments[0], str(arguments[1]))
        if name == "blink":
            #: the flash's timing is SimHub's; what a picture can use is the value it alternates, which
            #: is the third argument — and that is what `ncalc.py` means by "blink" too
            return truth(arguments[2]) if len(arguments) == 3 else None
        raise FormulaError(f"{name}() is outside this module's subset")
    raise FormulaError(f"unreadable node {kind!r}")


def _same(left, right) -> bool:
    if isinstance(left, str) or isinstance(right, str):
        return words(left) == words(right)
    return number(left) == number(right)


def value(expression: str, state: dict | None = None):
    """What one expression evaluates to, in the state given."""
    return evaluate(parse(expression), state)
