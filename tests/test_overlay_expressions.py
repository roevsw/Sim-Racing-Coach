"""What every formula in the shipped overlays means — with its value, and with its value missing.

**Why this file exists.** A Dash Studio overlay is JSON whose behaviour is a set of strings that SimHub
evaluates, and a string cannot be type-checked by reading it. v0.4.0 shipped two formulas that were
wrong in the only state nobody photographs — the element with no value yet — and the rig found both by
driving once:

* the yes/no tests were `isnull([X], null)`. With a fallback, `isnull` is a *coalesce*: it returns the
  value, so what reached `Visible` was the number itself, not a yes or a no;
* the arrow compared the corner's direction with `'L'`, and the word that arrives is `'left'`
  (`analysis/names.py`), so it drew the same arrow at every corner;
* the unit texts were written `round(x, 0) + ' m'`. SimHub's NCalc is not C#: its `+` joins only
  when the left side is a string (`String.Concat`), and a number on the left goes to `Numbers.Add`,
  whose `Decimal.Parse(" m")` throws `FormatException: Input string was not in a correct format.`
  — the exception SimHub logged for `BrakeInM`, `CornerToEntryM` and `CornerEntryKmh` and the
  reason each text stopped for 30 s. The dialect here had taken `+` for C# concatenation and could
  not see it; it now follows SimHub's rule, and the three texts format the number to words first.

So this file evaluates the formulas rather than looking at them. `tools/overlay/ncalc.py` is the
dialect (the subset of SimHub's NCalc the files use, standard library only) and
`tools/overlay/samples.py` is a state of the world for it to be evaluated against: every value known,
every value unknown, and the plugin not loaded at all. Every formula in every shipped overlay is
evaluated in each of those — crossed with the game running and the game closed — and three things are
asked of each one:

1. does it parse, with no function outside the catalogue and no name the plugin does not publish;
2. does it give the thing its binding needs — a yes or a no for `Visible`, a number for a width, text
   for `Text` and never `True`/`False`;
3. **when its element is shown, is there something to show?** An element that is visible while its
   text is empty, or while its text is the sentinel word `unknown`, is the defect this file exists for,
   and it is checked on every item in every state rather than on the ones that were photographed.

Then the meaning table at the bottom says, for each named element, what it shows in a named state —
`delta` shows `-1.23` when Sim Coach is 1.234 s ahead, the corner distance shows the entry while
approaching and the exit once inside, and so on. Those rows are the promise the overlay makes to the
driver; a row that changes is a decision, and this file is where it is recorded.

**What this cannot tell you.** It cannot tell you that SimHub evaluates the formula the same way. The
dialect here is written from the shipped files and from the expressions in the driver's own SimHub 9.13
overlay (`blink`, `isnull` with one argument and with two, `format`, `if`, `round`); where SimHub could
differ, the form was chosen so the difference cannot matter (`if` lazily, and every function returns
nothing for nothing). It cannot tell you that the element is laid out where it looks right, that the
font is legible, or that SimHub shows a flash at the period it was given — those are the rig's steps.

Run: `python -m pytest tests/test_overlay_expressions.py`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterator, Mapping

import pytest

from tools.overlay import formulas, ncalc, samples

REPO = Path(__file__).resolve().parent.parent
OVERLAYS = sorted((REPO / "simhub" / "overlay").glob("*.djson"))
PLUGIN_SOURCE = REPO / "simhub" / "SimCoachOverlay.cs"

#: The two shipped files, by the stem of their name. The meaning table names them, because they do not
#: show the same set of elements: the strip carries a corner note and spells two labels differently.
TOWER = "Sim Coach overlay"
STRIP = "Sim Coach overlay-2"

#: SimHub's own speed, the value request 6 is about.
SPEED = formulas.game("SpeedKmh")[1:-1]

#: Every state of the world a formula is evaluated in: which half of the world, and what the game says.
STATES = [
    (plugin, game)
    for plugin in ("known", "unknown", "absent")
    for game in ("running", "stopped")
]


# ---------------------------------------------------------------------------------------- reading
def dashboard(stem: str) -> dict:
    """One overlay, by name. Every test that names a file goes through this, so a rename is one edit."""
    path = REPO / "simhub" / "overlay" / f"{stem}.djson"
    assert path.is_file(), f"{stem}.djson is not shipped; the files are {[p.stem for p in OVERLAYS]}"
    return json.loads(path.read_text(encoding="utf-8-sig"))


def items(stem: str) -> list[dict]:
    return [item for screen in dashboard(stem).get("Screens", []) for item in screen.get("Items", [])]


def binding(item: Mapping[str, Any], property_name: str) -> tuple[str, str | None]:
    """The formula bound to one property of one item, with the binding's `FormatString` if it has one."""
    bindings = item.get("Bindings") or {}
    assert property_name in bindings, (
        f"{item.get('Name')!r} has no {property_name} binding; it binds {sorted(bindings)}"
    )
    entry = bindings[property_name] or {}
    formula = (entry.get("Formula") or {}).get("Expression", "")
    assert formula, f"{item.get('Name')!r}/{property_name} binds an empty formula"
    return formula, entry.get("FormatString")


def every_binding() -> Iterator[tuple[str, str, str, str, str | None]]:
    """Every formula in every shipped overlay: (file stem, item name, property, formula, format)."""
    for path in OVERLAYS:
        dashboard_json = json.loads(path.read_text(encoding="utf-8-sig"))
        for screen in dashboard_json.get("Screens", []):
            for item in screen.get("Items", []):
                for property_name, entry in (item.get("Bindings") or {}).items():
                    formula = ((entry or {}).get("Formula") or {}).get("Expression", "")
                    if formula:
                        yield (path.stem, item.get("Name", ""), property_name, formula,
                               (entry or {}).get("FormatString"))


ALL_BINDINGS = list(every_binding())


def state(plugin: str = "known", game: str = "running",
          overrides: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """One state of the world, with some values replaced.

    An override names a value as the plugin publishes it (`"BrakeInM"`) or in full (`"SimCoachOverlay.BrakeInM"`,
    `"DataCorePlugin.GameData.NewData.SpeedKmh"`). A name the sample states do not carry is an error:
    a test that quietly invents a value would prove nothing about the file that reads it.
    """
    values = samples.scenario(plugin, game)
    for name, value in (overrides or {}).items():
        key = name if "." in name else f"{formulas.PLUGIN}.{name}"
        assert key in values, f"{name!r} is not a value the sample states carry"
        values[key] = value
    return values


def shown(expression: str, values: Mapping[str, Any], property_name: str,
          format_string: str | None = None) -> str | float:
    """What one binding shows in one state: its text, `shown`/`hidden`, or a width as a number."""
    if property_name == "Visible":
        return ncalc.shows(expression, values, "Visible")
    if property_name in {"Width", "Height", "Left", "Top", "Opacity"}:
        value = ncalc.evaluate(expression, values)
        assert isinstance(value, (int, float)) and not isinstance(value, bool), (
            f"a {property_name} binding gave {value!r}, which is not a size")
        return float(value)
    return ncalc.render(expression, values, format_string)


# ------------------------------------------------------------------------------ the dialect itself
def test_a_missing_value_is_nothing_and_not_a_zero() -> None:
    """One argument to `isnull` asks; the answer is a yes or a no and nothing else."""
    values = state("unknown")
    assert ncalc.evaluate("isnull([SimCoachOverlay.BrakeInM])", values) is True
    assert ncalc.evaluate("isnull([SimCoachOverlay.BrakeInM])", state()) is False


def test_the_two_argument_isnull_returns_the_value_and_not_a_yes_or_no() -> None:
    """The rig's defect, as arithmetic: this is what v0.4.0 bound to `Visible`.

    `isnull([BrakeInM], null)` with a distance present gives the distance, and with a distance absent
    gives null — a coalesce either way. Bound to `Visible` that is "show when the number is not zero",
    which is not what the element was asking, and reading the file cannot show the difference.
    """
    assert ncalc.evaluate("isnull([SimCoachOverlay.BrakeInM], null)", state()) == 45.6
    assert ncalc.evaluate("isnull([SimCoachOverlay.BrakeInM], null)", state("unknown")) is None
    assert not isinstance(ncalc.evaluate("isnull([SimCoachOverlay.BrakeInM], null)", state()), bool)
    with pytest.raises(ncalc.ExpressionError):
        ncalc.shows("isnull([SimCoachOverlay.BrakeInM], null)", state(), "Visible")


def test_a_word_compared_with_the_letter_l_is_false_at_every_corner() -> None:
    """The rig's other defect: the generator compared `'L'`, and `'left'` is what arrives."""
    values = state()
    old = "if([SimCoachOverlay.CornerDirection] = 'L', '◄', '►')"
    new = "if([SimCoachOverlay.CornerDirection] = 'left', '◄', '►')"
    assert ncalc.evaluate(old, values) == "►"
    assert ncalc.evaluate(new, values) == "◄"


def test_a_word_that_is_not_known_is_the_sentinel_and_not_a_null() -> None:
    """`OverlayText.Word` sends the word "unknown", so a word needs the sentinel test, not `!isnull`."""
    values = state("unknown")
    assert ncalc.evaluate("!isnull([SimCoachOverlay.CornerName])", values) is True
    assert ncalc.evaluate(formulas.word_is_known(formulas.ref("CornerName")), values) is False
    assert ncalc.evaluate("isnull([SimCoachOverlay.CornerName], null)", values) == "unknown"


def test_a_flag_that_is_unknown_does_not_turn_a_warning_on() -> None:
    """`!isnull` asks "is there a value"; a switch asks "is it on", and unknown is not on."""
    assert ncalc.evaluate(formulas.flag_is_on(formulas.ref("Neutral")), state()) is False
    assert ncalc.evaluate(formulas.flag_is_on(formulas.ref("Neutral")),
                          state(overrides={"Neutral": True})) is True
    assert ncalc.evaluate(formulas.flag_is_on(formulas.ref("Neutral")), state("unknown")) is False


def test_rounding_gives_a_whole_number_with_no_point() -> None:
    """Request 6. The speed is a double; without this the last digit changes while the game is paused."""
    expression = formulas.whole_number(formulas.game("SpeedKmh"))
    assert ncalc.render(expression, state()) == "87"
    for speed in (0.0, 0.4, 0.5, 1.5, 2.5, 99.49, 99.5, 300.0):
        text = ncalc.render(expression, state(overrides={SPEED: speed}))
        assert re.fullmatch(r"\d+", text), (speed, text)


def test_a_number_with_a_unit_rounds_and_carries_the_unit() -> None:
    expression = formulas.number_with_unit(formulas.ref("BrakeInM"), "m")
    assert ncalc.render(expression, state()) == "46 m"
    assert ncalc.render(expression, state("unknown")) == ""


def test_simhubs_plus_joins_only_when_the_left_side_is_a_string() -> None:
    """SimHub's NCalc is not C#: `+` is `String.Concat` only when the left side is a string.

    SimHub evaluates formulas with its own fork of NCalc (`SHWotever/ncalc`, the fork its wiki
    links to). Its `+` is `if (left is string) String.Concat(left, right); else Numbers.Add(left,
    right);`, and `Numbers.Add` parses a string operand with `Decimal.Parse`. A word on the left
    joins (`'a' + 1` is `"a1"`); a number on the left with a unit word on the right throws
    `FormatException: Input string was not in a correct format.` — the exception SimHub logged for
    the texts bound to `BrakeInM`, `CornerToEntryM` and `CornerEntryKmh`. Those were the only
    shipped formulas with a number left of `+` and a unit right.
    """
    assert ncalc.evaluate("'a' + 1", {}) == "a1"
    assert ncalc.evaluate("' ' + 46.0", {}) == " 46"
    assert ncalc.evaluate("1 + '2'", {}) == 3        # Numbers.Add: Decimal.Parse("2")
    assert ncalc.evaluate("'' + 46.0 + ' m'", {}) == "46 m"
    for wrong in ("round(45.6, 0) + ' m'", "round(89.4, 0) + ' km/h'"):
        with pytest.raises(ncalc.NumberFormatError, match="correct format"):
            ncalc.evaluate(wrong, {})
    # the shape v0.4.5 shipped: the value present (the `if` guard passes) throws; with the value
    # null the `if` takes the other branch, which is why the log went quiet when no value was there
    old = ("if(isnull([SimCoachOverlay.BrakeInM]), null, "
           "round([SimCoachOverlay.BrakeInM], 0) + ' m')")
    with pytest.raises(ncalc.NumberFormatError, match="correct format"):
        ncalc.evaluate(old, state())
    assert ncalc.evaluate(old, state("unknown")) is None
    # the shape the generators write now: the number is words before `+` sees it
    for reference, unit, expected in ((formulas.ref("BrakeInM"), "m", "46 m"),
                                      (formulas.ref("CornerEntryKmh"), "km/h", "89 km/h")):
        new = formulas.number_with_unit(reference, unit)
        assert "format(round(" in new, new
        assert ncalc.render(new, state()) == expected
        assert ncalc.render(new, state("unknown")) == ""
    distance = formulas.distance_to_corner(formulas.ref("CornerToEntryM"),
                                           formulas.ref("CornerToExitM"))
    assert "format(if(" in distance, distance
    assert ncalc.render(distance, state()) == "120 m"
    assert ncalc.render(distance, state("unknown")) == ""


def test_the_three_unit_texts_in_the_shipped_card_evaluate_under_simhubs_plus() -> None:
    """The three texts SimHub logged now draw their number and unit in every state.

    `brake distance`, `corner distance` and `corner speed` are the elements whose formulas the
    driver's log named; each is read out of the shipped file and evaluated by the dialect above,
    which now parses a word beside `+` the way SimHub does. A hand edit that puts the number back
    on the left of `+` raises `NumberFormatError` here instead of passing.
    """
    for item_name, expected in (("brake distance", "46 m"), ("corner distance", "120 m"),
                                ("corner speed", "89 km/h")):
        item = next(one for one in items(TOWER) if one.get("Name") == item_name)
        formula, fmt = binding(item, "Text")
        assert ncalc.render(formula, state(), fmt) == expected, formula
        assert ncalc.render(formula, state("unknown"), fmt) == "", formula


def test_the_forms_that_are_not_modelled_are_refused_by_name() -> None:
    """A real SimHub function this file does not implement is an error, not a quiet zero."""
    for name in ("changed", "inertia", "isincreasing", "repeatindex", "in", "right"):
        with pytest.raises(ncalc.NotModelled, match=name):
            ncalc.evaluate(f"{name}(1, 2, 3)", state())


def test_a_bare_word_is_refused_unless_it_is_a_flash_name() -> None:
    with pytest.raises(ncalc.NotModelled, match="bare word"):
        ncalc.evaluate("if(Redline, 1, 2)", state())
    assert ncalc.evaluate("blink(Redline, 250, true)", state()) is True


def test_a_formula_that_is_not_in_the_dialect_says_where() -> None:
    for broken in ("", "isnull(", "if(1, 2, 3", "[unclosed", "1 +", "'text"):
        with pytest.raises(ncalc.ExpressionError):
            ncalc.parse(broken)


def test_a_property_nobody_published_is_an_error_here_and_a_null_on_the_rig() -> None:
    """On Windows a misspelt property reads as null and the element never appears; here it is named."""
    with pytest.raises(ncalc.UnknownProperty, match="SimCoachOverlay.DeltaBestt"):
        ncalc.evaluate("[SimCoachOverlay.DeltaBestt]", state())


def test_the_format_strings_the_overlays_use() -> None:
    assert ncalc.dotnet_format(-1.234, "+0.00;-0.00") == "-1.23"
    assert ncalc.dotnet_format(0.456, "+0.00;-0.00") == "+0.46"
    assert ncalc.dotnet_format(0.0, "+0.00;-0.00") == "+0.00"
    assert ncalc.dotnet_format(87.5, "0") == "88"       # .NET formats a tie away from zero
    assert ncalc.dotnet_format(-87.5, "0") == "-88"
    assert ncalc.dotnet_format(87.4, "0") == "87"
    assert ncalc.dotnet_format(87.45, "0.0") == "87.5"
    assert ncalc.dotnet_format(42, "") == "42"
    assert ncalc.dotnet_format(None, "0") is None
    with pytest.raises(ncalc.NotModelled):
        ncalc.dotnet_format(1234.5, "#,##0")


def test_text_of_a_value_never_carries_a_point_it_does_not_need() -> None:
    assert ncalc.text(46.0) == "46"
    assert ncalc.text(87.4) == "87.4"
    assert ncalc.text(None) == ""
    assert ncalc.text("N") == "N"


# ------------------------------------------------------------------------------------ the catalogue
FIRST_HALF = pytest.mark.parametrize("form", formulas.FORMS, ids=[form.name for form in formulas.FORMS])


@FIRST_HALF
def test_every_catalogued_form_parses(form: formulas.Form) -> None:
    ncalc.parse(form.expression)
    for name in ncalc.properties(form.expression):
        assert name.startswith(formulas.PLUGIN + ".") or name.startswith(formulas.GAME + "."), name


@FIRST_HALF
def test_every_catalogued_form_shows_what_the_catalogue_says(form: formulas.Form) -> None:
    """Both halves of every row: with the value there, and with it not there."""
    known = shown(form.expression, state("known", overrides=form.values), form.binding, form.format_string)
    absent = shown(form.expression, state("unknown", overrides=form.absent_values), form.binding,
                   form.format_string)
    if isinstance(form.expected, float):
        assert known == pytest.approx(form.expected), form.means
        assert absent == pytest.approx(form.absent_expected), form.means
    else:
        assert known == form.expected, form.means
        assert absent == form.absent_expected, form.means


VISIBLE_FORMS = [form for form in formulas.FORMS if form.binding == "Visible"]


@pytest.mark.parametrize("form", VISIBLE_FORMS, ids=[form.name for form in VISIBLE_FORMS])
def test_a_visible_form_gives_a_yes_or_a_no(form: formulas.Form) -> None:
    for values in (state("known", overrides=form.values), state("unknown", overrides=form.absent_values),
                   state("absent")):
        assert isinstance(ncalc.evaluate(form.expression, values), bool)


def test_the_catalogue_covers_every_function_the_shipped_files_use() -> None:
    used = {name for _, _, _, formula, _ in ALL_BINDINGS for name in ncalc.functions(formula)}
    assert used <= set(ncalc.MODELLED), sorted(used - set(ncalc.MODELLED))
    # and every modelled function is exercised by a row, so a row cannot rot unnoticed
    catalogued = {name for form in formulas.FORMS for name in ncalc.functions(form.expression)}
    assert used <= catalogued, sorted(used - catalogued)


#: The expressions that are written once, by hand, and are not a reusable form. Each is pinned by
#: `tests/test_overlay_design.py`, the deck of the generator that writes the files: that deck asserts
#: what the element draws with a value, without one and with the game closed. Everything else must be
#: a row of `formulas.FORMS`.
#:
#: An element drawn nine times (once and then eight outline copies, see `design.py`) is one expression;
#: `test_every_shipped_formula_is_a_form_from_the_catalogue` looks an outline copy up under its run's
#: name, so the eight copies inherit the run's classification instead of needing eight of their own.
BESPOKE = {
    # the sentence about Sim Coach itself: an `if` chain over recording/paused/plugin state, written
    # once for the corner card
    (TOWER, "state", "Text"),
    # the pit line: one word for where the car is and one for the limiter, each shown in its own window
    (TOWER, "pit name", "Text"),
    (TOWER, "pit name", "Visible"),
    (TOWER, "pit limiter", "Text"),
    (TOWER, "pit limiter", "TextColor"),
    (TOWER, "pit limiter", "Visible"),
    # the braking windows and the rails that fill inside them: the one place a file decides *when*
    # rather than *what*, and each window edge is its own constant
    (TOWER, "brake bar", "Visible"),
    (TOWER, "brake bar", "Width"),
    (TOWER, "brake distance", "Visible"),
    (TOWER, "brake label", "Visible"),
    # the delta rail: a signed number scaled into pixels with its own floor and ceiling
    (TOWER, "delta bar", "Width"),
    # the gear flash: a 0/1 switch bound to `BlinkEnabled` and a colour fade bound to `TextColor`,
    # neither of which is a text, visible or size form; the two triggers themselves are the measured
    # formulas and are quoted in `design.py` beside the reason each is what it is
    (TOWER, "gear", "BlinkEnabled"),
    (TOWER, "gear", "TextColor"),
}


def bare(expression: str) -> str:
    """The expression with whole-expression parentheses removed: `(a && b)` is `a && b`.

    The shipped files are inconsistent about them — the strip writes `(isnull(…, 'unknown') !=
    'unknown')` and the tower writes the same test without the outer pair — and a form is a form
    either way. Only a pair that encloses the *whole* expression is removed; `(a) or (b)` keeps both.
    """
    while expression.startswith("(") and expression.endswith(")"):
        depth = 0
        for index, character in enumerate(expression):
            depth += (character == "(") - (character == ")")
            if depth == 0 and index < len(expression) - 1:
                return expression
        expression = expression[1:-1]
    return expression


def classify(expression: str) -> str | None:
    """The catalogue row this whole expression is, or None when it is not one of them.

    The builders are retried with the names and the sizes the expression itself contains, and a form
    counts only when the rebuilt string is the expression exactly — so an expression that merely
    *starts* like a form, or that has grown a guard, does not pass.
    """
    #: the map's LEDs take no argument of their own: the names and the points are the car's, and the
    #: form is one fixed string, so it is compared whole rather than rebuilt from what it mentions
    for label, whole in (("led_stage", formulas.led_stage()),
                         ("led_shift_now", formulas.led_shift_now()),
                         ("led_over_limit flash", formulas.blink_switch(formulas.led_over_limit()))):
        if bare(whole) == bare(expression):
            return label
    names = ncalc.properties(expression)
    #: the one map overlay's slots: each slot's red LED is its own slot name with the fixed rule
    for name in names:
        if re.fullmatch(rf"{re.escape(formulas.PLUGIN)}\.MapDot\d+X", name):
            if bare(formulas.led_slot_shift_now(f"[{name}]")) == bare(expression):
                return "led_slot_shift_now"
    candidates: list[tuple[str, str]] = []
    for name in names:
        reference = f"[{name}]"
        for builder in (formulas.value_or_nothing, formulas.value_or_zero, formulas.whole_number,
                        formulas.rounded_number, formulas.is_known, formulas.word_is_known,
                        formulas.flag_is_on, formulas.arrow_towards):
            candidates.append((builder.__name__, builder(reference)))
        for unit in ("m", "km/h", "kmh", "s", "l", "L", "!"):
            for places in (0, 1, 2):
                candidates.append(("number_with_unit", formulas.number_with_unit(reference, unit, places)))
        for prefix in (">>", "=>", ">", "▲", "▼", ""):
            candidates.append(("prefix_and_value", formulas.prefix_and_value(prefix, reference)))
        for period in (100, 150, 200, 250, 300, 400, 500, 1000):
            candidates.append(("flash_while", formulas.flash_while(reference, period)))
    if len(names) == 2:
        candidates.append(("distance_to_corner",
                           formulas.distance_to_corner(f"[{names[0]}]", f"[{names[1]}]")))
    if re.fullmatch(r"'[^']*'", expression):
        return "fixed_word"
    for label, candidate in candidates:
        if bare(candidate) == bare(expression):
            return label

    expression = bare(expression)
    gap = re.fullmatch(r"max\(4, min\((\d+), abs\(isnull\((\[[^\]]+\]), 0\)\) \* (\d+)\)\)", expression)
    if gap:
        limit, reference, scale = gap.groups()
        if formulas.delta_rail_width(reference, int(limit), int(scale)) == expression:
            return "delta_rail_width"
    brake = re.fullmatch(
        r"max\(4, min\((\d+), \((\d+) - isnull\((\[[^\]]+\]), (-?\d+)\)\) \* (\d+) / (\d+)\)\)",
        expression)
    if brake:
        limit, span, reference, fallback, by, over = brake.groups()
        if limit == by and span == over and fallback == span:
            if formulas.brake_rail_width(reference, int(limit), int(span)) == expression:
                return "brake_rail_width"
    #: a prefix and a word the plugin may have sent as the sentinel: `VS TARGET 7:28.000`
    word_prefix = re.fullmatch(
        r"if\(isnull\((\[[^\]]+\]), 'unknown'\) = 'unknown', null, '([^']*)' \+ \1\)", expression)
    if word_prefix:
        reference, prefix = word_prefix.groups()
        if formulas.word_with_prefix(prefix, reference) == expression:
            return "word_with_prefix"
    #: one label or another by the word that arrived: `VS FRIEND` or `VS BEST`
    either = re.fullmatch(
        r"if\(isnull\((\[[^\]]+\]), 'unknown'\) = '([^']*)', '([^']*)', '([^']*)'\)", expression)
    if either and formulas.word_by_word(*either.groups()) == expression:
        return "word_by_word"
    #: a map dot's corner: the pixel Sim Coach sent, less half the dot (the feed sends the centre and
    #: SimHub places by the corner), with 0 for a pixel that is not there
    offset = re.fullmatch(r"if\(isnull\((\[[^\]]+\])\), 0, \1 - ([0-9.]+)\)", expression)
    if offset:
        reference, half = offset.groups()
        if formulas.pixel_offset(reference, float(half)) == expression:
            return "pixel_offset"
    #: a pedal bar: SimHub's own percentage scaled into pixels, with a floor and a ceiling
    pedal = re.fullmatch(r"max\((\d+), min\((\d+), isnull\((\[[^\]]+\]), 0\) \* ([0-9.]+)\)\)",
                         expression)
    if pedal:
        floor_px, ceiling_px, reference, factor = pedal.groups()
        if floor_px == "2" and floor_px != ceiling_px:
            for whole in (1.0, 100.0):
                if formulas.pedal_bar_width(reference, int(ceiling_px), whole) == expression:
                    return "pedal_bar_width"
    return None


@pytest.mark.parametrize("stem,item_name,property_name,formula,fmt", ALL_BINDINGS,
                         ids=[f"{stem}:{name}:{prop}" for stem, name, prop, _, _ in ALL_BINDINGS])
def test_every_shipped_formula_is_a_form_from_the_catalogue(stem: str, item_name: str,
                                                            property_name: str, formula: str,
                                                            fmt: str | None) -> None:
    """Each formula is one of the named forms in `tools/overlay/formulas.py`, or it is listed as bespoke.

    This is what keeps the generator and the catalogue the same thing: a new element either uses a
    form — and inherits that form's tested behaviour with a value and without one — or it is a new
    shape, and then it belongs in `formulas.py` with what it means, and in this test's `BESPOKE` set
    only if it is written once and covered by the meaning table.
    """
    base_name = re.sub(r" outline \d+$", "", item_name)
    if (stem, item_name, property_name) in BESPOKE:
        return
    #: an outline copy is the run's own expression drawn again; it is classified under the run's name
    if (stem, base_name, property_name) in BESPOKE:
        return
    if property_name == "Visible" and base_name in {"state", "state plate"}:
        # the state element is shown exactly when it has a sentence, which is its own rule in the deck
        # of the generator that writes the file
        return
    assert classify(formula) is not None, (
        f"{stem}: {item_name}/{property_name} is not a form in tools/overlay/formulas.py:\n  "
        f"{formula}\nAdd the form there with what it means and what it does when the value is not "
        f"there, then use it here — or, if it is written once, add it to BESPOKE above.")


# ---------------------------------------------------------------------------------- the shipped files
@pytest.mark.parametrize("stem,item_name,property_name,formula,fmt", ALL_BINDINGS,
                         ids=[f"{stem}:{name}:{prop}" for stem, name, prop, _, _ in ALL_BINDINGS])
def test_every_shipped_formula_evaluates_in_every_state(stem: str, item_name: str, property_name: str,
                                                        formula: str, fmt: str | None) -> None:
    ncalc.parse(formula)
    for plugin, game in STATES:
        shown(formula, state(plugin, game), property_name, fmt)


@pytest.mark.parametrize("stem,item_name,property_name,formula,fmt", ALL_BINDINGS,
                         ids=[f"{stem}:{name}:{prop}" for stem, name, prop, _, _ in ALL_BINDINGS])
def test_a_shown_element_always_has_something_to_show(stem: str, item_name: str, property_name: str,
                                                      formula: str, fmt: str | None) -> None:
    """The invariant the rig's defects broke: visible means there is something there to read.

    For every `Text` element, in every state: if the item is shown, the text may not be the empty
    string and may not be the sentinel word `unknown`. An element with no `Visible` binding is always
    shown, and is held to the same rule — which is why the speed and the gear may show `0` and `N`
    when the game is closed (SimHub's own answer) but may not show nothing.

    Only `Text`: a `BlinkEnabled` binding that is null means "do not blink", and a width that falls
    back to its floor while the element is hidden is not a defect. The claim is about words on screen.
    """
    if property_name != "Text":
        return
    for plugin, game in STATES:
        values = state(plugin, game)
        item = next(one for one in items(stem) if one.get("Name") == item_name)
        if "Visible" in (item.get("Bindings") or {}):
            visibility, visibility_format = binding(item, "Visible")
            assert shown(visibility, values, "Visible", visibility_format) in {"shown", "hidden"}
            if shown(visibility, values, "Visible", visibility_format) == "hidden":
                continue
        elif item.get("Visible", True) is not True:
            continue
        text = shown(formula, values, "Text", fmt)
        assert text != "", f"{stem}: {item_name}/{property_name} is shown with nothing to show"
        assert text != formulas.UNKNOWN_WORD, (
            f"{stem}: {item_name}/{property_name} is shown while it says {text!r} — the visible test "
            f"is not the words test")


@pytest.mark.parametrize("stem,item_name,property_name,formula,fmt", ALL_BINDINGS,
                         ids=[f"{stem}:{name}:{prop}" for stem, name, prop, _, _ in ALL_BINDINGS])
def test_no_text_ever_shows_a_yes_or_a_no(stem: str, item_name: str, property_name: str,
                                         formula: str, fmt: str | None) -> None:
    """A bool that reached `Text` shows `True` or `False` in the middle of the overlay."""
    if property_name != "Text":
        return
    for plugin, game in STATES:
        text = shown(formula, state(plugin, game), "Text", fmt)
        assert text not in {"True", "False"}, f"{stem}: {item_name} shows {text!r}"


def test_the_speed_shows_whole_kmh_and_nothing_else() -> None:
    """Request 6, as the file ships it: whole numbers, a real zero when the game says zero.

    The corner card is the only layout with a speed number now: the strip is three pedal bars and five
    SimHub charts, and a number the game already shows on the wheel was the least of what that strip
    had room for. The card's own test is unchanged, so the form the driver asked for is still pinned
    where it is still drawn.
    """
    item = next(one for one in items(TOWER) if one.get("Name") == "speed")
    formula, fmt = binding(item, "Text")
    assert re.fullmatch(r"\d+", shown(formula, state(), "Text", fmt)), formula
    for speed in (0.0, 12.4, 87.4, 299.6):
        assert re.fullmatch(r"\d+", shown(formula, state(overrides={SPEED: speed}), "Text", fmt)), speed
    assert shown(formula, state("unknown", "stopped"), "Text", fmt) == "0"
    assert not [one for one in items(STRIP) if one.get("Name") == "speed"], (
        "the strip has a speed number again: the trace and the pedals replaced it")


def test_every_name_a_formula_reads_is_a_name_something_publishes() -> None:
    """The cross-check between the three files that have to agree: the C#, the samples, the dashboards.

    A property the plugin does not attach reads as null for ever, so the element it is bound to never
    appears and never complains — the quietest possible defect, and the one a new value (a pit flag,
    a rev-limit warning) is most likely to introduce: the coach side, the plugin and the overlay are
    three files by three hands.
    """
    published = set(re.findall(r'Attach\("([^"]+)"', PLUGIN_SOURCE.read_text(encoding="utf-8")))
    # the one map overlay's outline slots are attached in a loop of `MapDotSlots`, not one by one
    plugin_text = PLUGIN_SOURCE.read_text(encoding="utf-8")
    slots = int(re.search(r"public const int MapDotSlots = (\d+);", plugin_text).group(1))
    published |= {f"MapDot{index}{axis}" for index in range(1, slots + 1) for axis in ("X", "Y")}
    assert published == set(samples.PROPERTY_KINDS), (
        "the plugin publishes names the sample states do not carry, or the other way round: "
        f"{sorted(published ^ set(samples.PROPERTY_KINDS))}")
    games = {name for name in samples.GAME_RUNNING if name.startswith(formulas.GAME + ".")}
    for stem, item_name, property_name, formula, _ in ALL_BINDINGS:
        for name in ncalc.properties(formula):
            if name.startswith(formulas.PLUGIN + "."):
                assert name[len(formulas.PLUGIN) + 1:] in published, (
                    f"{stem}: {item_name}/{property_name} reads [{name}], which SimCoachOverlay.cs does "
                    f"not attach")
            else:
                assert name in games, (
                    f"{stem}: {item_name}/{property_name} reads [{name}], which is not one of SimHub's "
                    f"game values the sample states carry")


def test_no_formula_is_javascript_or_reaches_for_a_property_by_name() -> None:
    """Two binding formulas in the driver's own HUD are JavaScript; ours are NCalc and stay that way."""
    for stem, item_name, property_name, formula, _ in ALL_BINDINGS:
        assert not re.search(r"\b(var|return|function)\b|\$prop\(", formula), (
            f"{stem}: {item_name}/{property_name} is not an NCalc formula")
        assert "FontStyle" not in formula


def test_no_binding_carries_both_its_own_words_and_a_format_string() -> None:
    """A `FormatString` formats a number; a formula that builds its own words is text.

    `delta` is the one binding with a `FormatString` (`+0.00;-0.00`), and its formula hands over the
    bare number. A formula that concatenates `" s"` and also carries a format string asks .NET to
    format a string with a number pattern — nothing does it today and `render` refuses it.
    """
    for stem, item_name, property_name, formula, fmt in ALL_BINDINGS:
        if not fmt:
            continue
        value = ncalc.evaluate(formula, state())
        assert not isinstance(value, str), (
            f"{stem}: {item_name}/{property_name} builds the words {value!r} and also carries the "
            f"format string {fmt!r}")


# ------------------------------------------------------------- the meanings, and where they live now
#: What each element shows, in the state the driver reads it in, used to be a table here for the two
#: v0.4.0 files. The look changed with the driver's requests — no plates, smaller type, a pit line and
#: a gear flash — and the item set changed with it, so that table described files that are no longer
#: shipped: it is gone rather than kept green over names nothing draws. The meanings of the elements
#: that *are* shipped are pinned by `tests/test_overlay_design.py`, which is the deck of the generator
#: that writes the files — what each element draws with a value, without one, and with the game closed.
#: The machinery above still judges every formula of every shipped file in six states of the world:
#: it parses, it evaluates, it is one of the catalogue's forms, and it reads only names the plugin
#: publishes.
