"""The forms the overlay's formulas are written in — one function per form, and one tested example each.

**Why this file exists.** A dash file is JSON full of strings that SimHub evaluates, and a string has no
type, no signature and no error message: `isnull([X], null)` bound to `Visible` looks exactly like
`!isnull([X])` and behaves differently in the one state nobody photographs. The fix on the rig was made
by reading the files; this file is what makes the next fix arithmetic. Every expression the overlay
needs is built by a named function here, so that the meaning of the form has one home, the generator
writes it and the test can check it — and so that a form cannot quietly mutate into another one during
an edit.

**What is here, and what each one is for.** `FORMS` is the catalogue: for each form, the expression a
generator writes, which property it binds to (`Text`, `Visible`, a width), what the driver sees, what
the driver sees when the value is *not there*, and a sample value for each. `docs/reference/overlay-
expressions.md` is the same catalogue in prose, for the person writing the next one.
`tests/test_overlay_expressions.py` evaluates every row both ways, so a row that is wrong fails there
rather than over the track.

**The four rules the rig paid for, as code:**

1. A number or a flag shows a value or nothing — `value_or_nothing`, `whole_number`,
   `number_with_unit` — never a default the driver has to recognise as fake.
2. A yes/no test is `!isnull([X])` for a number or a flag, and `isnull([X], 'unknown') != 'unknown'`
   for a word. Never `isnull([X], null)`, which is a coalesce and returns the value; never
   `![X]`, which is true when the value is missing.
3. Words are compared with the words the coach actually sends: `'left'`, not `'L'`
   (`analysis/names.py`: `direction: str  # "left" or "right"`).
4. A unit is joined to words, never added to a number. SimHub's NCalc joins with `+` only when the
   left side is a string (`String.Concat`); otherwise `+` is `Numbers.Add`, which parses a string
   operand with `Decimal.Parse` and throws `FormatException: Input string was not in a correct
   format.` on a unit word such as `' m'`. Every unit is therefore written
   `format(round(x, 0), '0') + ' m'` — never `round(x, 0) + ' m'` — so the left side of `+` is
   already words.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

__all__ = [
    "PLUGIN",
    "GAME",
    "UNKNOWN_WORD",
    "Form",
    "FORMS",
    "ref",
    "game",
    "fixed_word",
    "name_of",
    "value_or_nothing",
    "whole_number",
    "number_with_unit",
    "rounded_number",
    "is_known",
    "word_is_known",
    "flag_is_on",
    "prefix_and_value",
    "arrow_towards",
    "distance_to_corner",
    "delta_rail_width",
    "brake_rail_width",
    "pedal_bar_width",
    "value_or_zero",
    "flash_while",
    "blink_value",
    "LED_WHITE",
    "LED_BLUE",
    "LED_YELLOW",
    "LED_SHIFT1",
    "LED_SHIFT2",
    "LED_REDLINE",
    "LED_REACHED",
    "LED_RPM",
    "LED_PERCENT",
    "LED_PIT",
    "LED_MAXRPM",
    "LED_STEPS",
    "led_limit",
    "led_shift_now",
    "led_over_limit",
    "led_slot_shift_now",
    "led_stage",
    "blink_switch",
]

#: The plugin's type name, as SimHub prefixes it. `simhub/SimCoachOverlay.cs` attaches each value with
#: `AttachDelegate(name: …)`, and the dashboard reads it back as `[SimCoachOverlay.<name>]`.
PLUGIN = "SimCoachOverlay"

#: SimHub's own normalised game data, the tier the overlays take speed, gear and revs from.
GAME = "DataCorePlugin.GameData.NewData"

#: The one word the plugin sends instead of a null when a word is not known — `OverlayText.Unknown`.
UNKNOWN_WORD = "unknown"


def ref(name: str) -> str:
    """The property reference for a value Sim Coach publishes: `[SimCoachOverlay.<name>]`."""
    return f"[{PLUGIN}.{name}]"


def game(name: str) -> str:
    """The property reference for one of SimHub's own game values: `[DataCorePlugin.GameData.NewData.<name>]`."""
    return f"[{GAME}.{name}]"


def name_of(reference: str) -> str:
    """The name inside the brackets — the key a sample state holds, and what a failure names."""
    return reference[1:-1]


# --------------------------------------------------------------------------------- the forms
def fixed_word(text: str) -> str:
    """A label that is only a word: `'KM/H'`, `'GEAR'`, `'BRAKE IN'`.

    A label has no value and no state, so it has no guard either: it is a constant, it is always there,
    and it is the one kind of text that is allowed to be drawn whether or not anything is known. It
    carries no apostrophes of its own — a word with an apostrophe would end the string early, and the
    dialect has no escape for one.
    """
    if "'" in text:
        raise ValueError(f"{text!r} carries an apostrophe, which this dialect cannot put in a string")
    return f"'{text}'"


def value_or_nothing(reference: str) -> str:
    """The value itself, or nothing: for a `Text` binding that shows a number or a word as it comes.

    `isnull(x, null)` is a coalesce: the second value is what to use when the first is unknown, and
    here that is nothing, so the binding shows the value when there is one and the empty string when
    there is not. The driver reads "no number" as "Sim Coach does not have it yet", and nothing has to
    be invented to say so.

    For a *word*, "nothing" is not what comes back — the plugin sends the sentinel `"unknown"`
    (`OverlayText.Word`), so this form shows the word "unknown" and must always be paired with
    `word_is_known` on the element's `Visible`. For a number or a flag the value really is a null and
    the binding really is empty.
    """
    return f"isnull({reference}, null)"


def whole_number(reference: str) -> str:
    """The value as a whole number with no decimal point: what the speed shows.

    v0.4.0 bound the speed straight to `isnull([SpeedKmh], null)` and the driver saw the last decimal
    flicker as the game was paused: the number is a double and every pause changed its tail. `format`
    with `'0'` rounds it to a whole number and prints no point, so the digits change only when the
    speed does. The guard first, because `format` of nothing is not a number.
    """
    return f"if(isnull({reference}), null, format({reference}, '0'))"


def number_with_unit(reference: str, unit: str, places: int = 0) -> str:
    """A rounded number and its unit as one string: `"46 m"`, `"89 km/h"`.

    The guard comes first so that `round` is never asked about nothing, and so that an element whose
    value is not there shows the empty string rather than `0 m`. `places` is 0 everywhere in the
    shipped files: a distance to a braking point and a corner's speed are both read at a glance.

    The number is turned into words by `format` *before* the unit is joined. SimHub's NCalc is not
    C# here: its `+` is `String.Concat` only when the left side is a string, and otherwise it is
    `Numbers.Add`, whose `Decimal.Parse` throws `FormatException: Input string was not in a correct
    format.` on a unit word. `round(x, 0) + ' m'` is that exception, and SimHub suspends the text
    for 30 s each time it is logged; `format(round(x, 0), '0') + ' m'` shows the same words with a
    string on the left.
    """
    pattern = "0" if places == 0 else "0." + "0" * places
    return (f"if(isnull({reference}), null, "
            f"format(round({reference}, {places}), '{pattern}') + ' {unit}')")


def rounded_number(reference: str, places: int = 0) -> str:
    """A rounded number with no unit of its own, for a label beside it that carries the unit.

    The strip does this with the braking distance: the element says `46` and the label beside it says
    `BRAKE IN`, so the number stays a number and the unit is written once. The guard is the same as
    everywhere else — nothing, rather than `0`, when there is no value.
    """
    return f"if(isnull({reference}), null, round({reference}, {places}))"


def is_known(reference: str) -> str:
    """A yes/no: is there a value? The test for a number or a flag, and the only one.

    One argument to `isnull` *asks*; two arguments *replace*. Writing the two-argument form here was
    v0.4.0's defect — the overlay's `Visible` received the distance itself, which is not a yes or a no.
    """
    return f"!isnull({reference})"


def word_is_known(reference: str) -> str:
    """A yes/no for a word: is it something other than the sentinel the plugin sends for nothing?

    A word is never null — `OverlayText.Word` turns an absent one into `"unknown"` — so `!isnull`
    would be true for every word and the element would always be shown. Compare the sentinel instead,
    and `!=` rather than `=`: the words the coach sends today are `"left"`, `"right"`, a corner's name,
    `"approach"`/`"corner"`, and none of them is `"unknown"`.
    """
    return f"(isnull({reference}, '{UNKNOWN_WORD}') != '{UNKNOWN_WORD}')"


def flag_is_on(reference: str) -> str:
    """A yes/no for a flag that is *on*: show this only while it is true, and never while it is unknown.

    For a switch such as the pit limiter or a rev-limit warning, "the value exists" and "the value is
    true" are two different questions, and `!isnull([X])` answers the first. `isnull([X], false) = true`
    answers the second: a flag that is false or not there gives `false`, so the element is hidden in
    both. Comparing with `true` rather than writing `!isnull([X]) and [X]` keeps it one expression, and
    a bare `[X]` bound to `Visible` would be fine for a flag too — but then a *word* in the same slot
    would be true for the sentinel, and this form is the one that is safe either way.
    """
    return f"(isnull({reference}, false) = true)"


def prefix_and_value(prefix: str, reference: str) -> str:
    """A prefix and a value, and nothing at all when the value is not there: `"=>3"`.

    The guard has to come before the concatenation: C# makes a string of an unknown part by turning it
    into the empty string, so an unguarded `'=> ' + [X]` shows the arrow with nothing after it. The
    prefix sits on the left on purpose: SimHub's NCalc joins with `+` only when the left side is a
    string (`String.Concat`), so the number on the right is turned into words and never parsed as
    one — the opposite order throws the `FormatException` described in `number_with_unit`.
    """
    return f"if(isnull({reference}), null, '{prefix}' + {reference})"


def word_with_prefix(prefix: str, reference: str) -> str:
    """A prefix and a word the plugin may have sent as the sentinel, or nothing when it is unknown.

    The target lap time arrives as a finished word (`7:28.000`), and an unknown word is the string
    `unknown` rather than a null — so the guard compares the sentinel, as `word_is_known` does,
    before the prefix is joined. The prefix sits on the left so SimHub's `+` joins strings.
    """
    return (f"if(isnull({reference}, '{UNKNOWN_WORD}') = '{UNKNOWN_WORD}', null, "
            f"'{prefix}' + {reference})")


def word_by_word(reference: str, word: str, then: str, otherwise: str) -> str:
    """One label or another, by the word that arrived: `VS FRIEND` or `VS BEST`.

    `word` must be the whole word Sim Coach sends (`core.overlay_feed.REFERENCE_LABELS`). An unknown
    word is the sentinel and gives `otherwise`; the element's own `Visible` hides it then.
    """
    return (f"if(isnull({reference}, '{UNKNOWN_WORD}') = {fixed_word(word)}, "
            f"{fixed_word(then)}, {fixed_word(otherwise)})")


def arrow_towards(reference: str) -> str:
    """Which way the corner goes: `◄` for a left-hander, `►` otherwise, nothing when it is not known.

    The word compared is `'left'` because that is the word that arrives — `analysis/names.py` gives
    `"left"` or `"right"` and normalises a table's `l` to `left`. v0.4.0's generator compared `'L'`, so
    the arrow pointed right at every corner on every lap, and the rig found it in a screenshot. The
    first test is for the sentinel, so an unknown direction draws no arrow rather than a default one.
    """
    return (
        f"if(isnull({reference}, '{UNKNOWN_WORD}') = '{UNKNOWN_WORD}', null, "
        f"if({reference} = 'left', '◄', '►'))"
    )


def distance_to_corner(entry: str, to_exit: str) -> str:
    """The metres to the corner: to its entry while approaching, to its exit once inside.

    Two numbers and one element. `CornerToEntryM` is positive while the car is before the corner and
    negative inside it, so the sign *is* the phase — no second test is needed and the element keeps
    showing one distance from a long way out to the exit. When the car is inside the corner the entry
    distance is not what the driver wants, and the exit distance is.

    As in `number_with_unit`, the distance is formatted to words first: SimHub's `+` joins only when
    its left side is a string, and `round(...) + ' m'` throws the `FormatException` that suspended
    the corner distance for 30 s.
    """
    return (
        f"if(isnull({entry}), null, "
        f"format(if(isnull({entry}, -1) >= 0, round({entry}, 0), "
        f"round(isnull({to_exit}, 0), 0)), '0') + ' m')"
    )


def delta_rail_width(reference: str, limit: int, scale: int) -> str:
    """A bar whose length is the size of a signed gap: 4 px when the gap is nil, `limit` at full.

    The rail is the one element that shows *how much* rather than the number, so it wants a size and
    not a value: `abs` takes the sign out, and the floor of 4 px keeps a sliver visible when the gap is
    a thousandth of a second. Bound to `Width`, and only ever shown while the gap is known.
    """
    return f"max(4, min({limit}, abs(isnull({reference}, 0)) * {scale}))"


def flash_while(reference: str, period_ms: int = 250) -> str:
    """A flash on SimHub's own `blink`, drawn from a flag that is on: the rev limiter, a missed shift.

    `blink` alternates its third value on `period_ms`, and its first argument is a bare name for the
    flash — the driver's own HUD writes it twice, as `blink(Redline, 250, isnull([…RedLineReached],0))`
    and `blink(waving,500,…)`. This file models `blink` as its condition and leaves the alternation to
    SimHub, so the tested part is the data: a flag that is false or unknown must not flash. The timing
    is the rig's to watch.

    Bind it to `Visible` (or a colour) and never to `Text`: a flash that is off gives `false`, which a
    Text binding would spell `False` in the middle of the overlay.
    """
    tag = name_of(reference).split(".")[-1]
    return f"blink({tag}, {period_ms}, isnull({reference}, false))"


def value_or_zero(reference: str) -> str:
    """A value, or zero when it is not there: what a gauge or a chart binds to.

    The strip's pedal bars (`LinearGaugeItem`'s `Value`) and its five `ChartItem` lines
    (`CurrentValue`) take a number and nothing else, and zero is what a bar shows at rest:
    `isnull([X], 0)` is the coalesce that gives the pedal or zero. This is the one place the
    two-argument `isnull` is the *right* form — and it is still the wrong shape for `Visible`, where
    "off" and "unknown" are different states (`is_known`, `flag_is_on`).
    """
    return f"isnull({reference}, 0)"


def blink_value(reference: str) -> str:
    """SimHub's own blink switch: a value that is 0 while the element should not flash.

    Bound to `BlinkEnabled`, SimHub flashes the element while the binding is not zero — the shape the
    driver's own HUD uses three times, on `Flag_Checkered`, `iRacing_Flags_Furled` and
    `CarSettings_FuelAlertActive`. It is `value_or_zero` bound to a switch: a flag that is missing
    reads as zero, which is exactly "off" for a switch.
    """
    return value_or_zero(reference)


def brake_rail_width(reference: str, limit: int, span: int) -> str:
    """A bar that fills as the braking point comes closer: full at `span` metres out, 4 px at the point.

    The braking distance counts *down*, so the rail is `span` minus the distance: empty when the point
    is at the car, full when it is `span` metres ahead, and never narrower than the 4 px floor.
    """
    return (
        f"max(4, min({limit}, ({span} - isnull({reference}, {span})) * {limit} / {span}))"
    )


def pixel_offset(reference: str, half_dot: float = 4.5) -> str:
    """A map dot's corner from its centre: the pixel Sim Coach sent, moved half a dot up and left.

    SimHub places an item by its top-left corner and the feed sends the dot's centre, so the corner is
    half a dot away on each axis. With no pixel the value is 0 and the dot's own `Visible` binding hides
    it, which is the same rule every other form follows: an unknown draws nothing.
    """
    return f"if(isnull({reference}), 0, {reference} - {half_dot:g})"


def pedal_bar_width(reference: str, limit: int, whole: float = 100.0) -> str:
    """A pedal bar as wide as the pedal: full at `whole`, a 2-px sliver with the pedal at rest.

    SimHub's normalised pedals are percentages. That is this tree's own measurement, not a guess:
    `simhub/README.md` records the rig's 2026-11-29 comparison of the same lap through the bridge and
    through the game's own shared memory, where the bridge divides SimHub's 0–100 by 100 to record the
    0–1 the native reader carries.

    The floor is the form's own decision and it is a reading: an empty bar and a bar that is not drawn
    look the same, and only one of them is true. The ceiling stops a source that sends past 100 % from
    running a bar out of its box.
    """
    return f"max(2, min({limit}, isnull({reference}, 0) * {limit / whole:g}))"


# ------------------------------------------------------------------------------- the map's LEDs
#: The map's outline dots are LEDs, like a race car wheel's shift lights. Their colour is one of three
#: exact stops on one ramp, never a blend: 0 is white (the rest state), `LED_BLUE` blue and `LED_YELLOW`
#: yellow, stepped by the share of the rev limit in `LED_STEPS`; a separate red LED is steady from 95 %
#: and flashes at the limit (`led_shift_now`, `led_over_limit`). The pit lane alternates between the
#: blue and the yellow stop. One binding on the dot's `FillColor` carries all of it.
LED_WHITE = 0.0
LED_BLUE = 0.4
LED_YELLOW = 1.4

#: The map's LEDs read the car's own shift-light values, by SimHub's names. `Rpms` is the current
#: engine speed and `IsInPitLane` the pit flag; both are already bound by the corner overlays.
LED_SHIFT1 = game("CarSettings_RPMShiftLight1")
LED_SHIFT2 = game("CarSettings_RPMShiftLight2")
LED_REDLINE = game("CarSettings_RedLineRPM")
LED_REACHED = game("CarSettings_RPMRedLineReached")
LED_RPM = game("Rpms")
LED_PERCENT = game("CarSettings_CurrentDisplayedRPMPercent")
LED_PIT = game("IsInPitLane")
#: The game's own rev limit as SimHub publishes it (`mMaxRPM` in AMS2: 12 600 on every row of the rig's
#: Formula HiTech drives). Below 1 000 it is treated as not reported, and the car's SimHub red line is used.
LED_MAXRPM = game("MaxRpm")
#: Where the colours change, as a share of that limit: blue from 80 %, yellow from 88 %, steady red from
#: 95 %, and red flashing at the limit and above. Chosen with the driver on 2026-12-14 against the rig's
#: best Nordschleife lap (lap 2 of 2026-12-12 03:35): white 30 %, blue 21 %, yellow 25 %, steady red
#: 20 % and flashing 3.5 % of the lap, so every colour holds long enough to be seen.
LED_STEPS = (0.80, 0.88, 0.95)


def led_limit() -> str:
    """The rev limit the LEDs are measured against: the game's own, or the car's SimHub red line."""
    return f"if(isnull({LED_MAXRPM}, 0) > 1000, {LED_MAXRPM}, isnull({LED_REDLINE}, 0))"


def _led_known() -> str:
    """Is a usable limit known at all? Without one the LEDs stay white, never red at a standstill."""
    return f"({led_limit()}) > 1000"


def _led_share() -> str:
    return f"isnull({LED_RPM}, 0) / max(1, {led_limit()})"


def led_shift_now() -> str:
    """The red LED is shown: the revs are at 95 % of the limit or above, and not in the pit lane.

    Like a race car wheel's last lights: red comes on steady before the limit, and only flashes at the
    limit itself (`led_over_limit`). A car with no known limit answers no.
    """
    return (f"not isnull({LED_PIT}, 0) and {_led_known()} "
            f"and {_led_share()} >= {LED_STEPS[2]:g}")


def led_over_limit() -> str:
    """The red LED flashes: the revs are at the limit or above, and not in the pit lane."""
    return (f"not isnull({LED_PIT}, 0) and {_led_known()} "
            f"and isnull({LED_RPM}, 0) >= {led_limit()}")


def led_slot_shift_now(x_reference: str) -> str:
    """One map slot's red LED is shown: the slot is in use on this track and `led_shift_now` holds."""
    return f"!isnull({x_reference}) and ({led_shift_now()})"


def led_stage() -> str:
    """Where on the LED ramp a dot is: solid steps, never a blend, so each colour is clearly seen.

    White below 80 % of the limit, blue from 80 %, yellow from 88 % (the steady red LED covers the dot
    from 95 %). The pit lane alternates between the blue and the yellow stop on SimHub's own `blink`.
    An upshift drops the revs below the first step, so the answer is white again with no state of its
    own. A car with no known limit stays white.
    """
    return (
        f"if(isnull({LED_PIT}, 0), "
        f"{LED_BLUE:g} + if(blink('SimCoachMapPit', 400, 1), 1, 0), "
        f"if(not ({_led_known()}), {LED_WHITE:g}, "
        f"if({_led_share()} >= {LED_STEPS[1]:g}, {LED_YELLOW:g}, "
        f"if({_led_share()} >= {LED_STEPS[0]:g}, {LED_BLUE:g}, {LED_WHITE:g}))))"
    )


def blink_switch(condition: str) -> str:
    """SimHub's flash switch as a number: 1 while the condition holds, 0 when it does not.

    Bound to `BlinkEnabled`, this is what makes an element flash — the way the RSC 8x8 LED Matrix
    flashes its black-flag cell (`isincreasing(10000, [Flag_Black])`) and the driver's own HUD flashes
    its fuel reading (`isnull([CarSettings_FuelAlertActive], 0)`). A number and not a yes or a no,
    because that is what every `BlinkEnabled` in the installed dashboards is: zero is off, anything
    else flashes. `blink_value` is the same idea read straight from a flag; this form is for a
    condition that is worked out from several values.
    """
    return f"if({condition}, 1, 0)"


# ------------------------------------------------------------------------------ the catalogue
@dataclass(frozen=True)
class Form:
    """One row of the catalogue: an expression, what it binds to, and what it shows both ways.

    `values` is the world with the value present — the names are the keys a sample state uses
    (`name_of(ref(...))`) — and `absent_values` is the same world with the value not there: for a
    number or a flag that is a null, for a word it is the sentinel, which is why each row says which.
    `expected` and `absent_expected` are what `ncalc.shows` gives: the text for a `Text` binding, and
    `shown`/`hidden` for `Visible`. A width row gives a number and the test compares it as one.
    """

    name: str
    expression: str
    binding: str
    means: str
    values: Mapping[str, Any]
    expected: str | float
    absent_values: Mapping[str, Any]
    absent_expected: str | float
    format_string: str | None = None


FORMS: tuple[Form, ...] = (
    Form(
        name="a number, or nothing",
        expression=value_or_nothing(ref("BrakeInM")),
        binding="Text",
        means="the value the plugin sent, and the empty string when it sent none",
        values={name_of(ref("BrakeInM")): 45.6},
        expected="45.6",
        absent_values={name_of(ref("BrakeInM")): None},
        absent_expected="",
    ),
    Form(
        name="a whole number and a unit",
        expression=number_with_unit(ref("BrakeInM"), "m"),
        binding="Text",
        means="the distance rounded to whole metres, and nothing when there is no distance",
        values={name_of(ref("BrakeInM")): 45.6},
        expected="46 m",
        absent_values={name_of(ref("BrakeInM")): None},
        absent_expected="",
    ),
    Form(
        name="a fixed word",
        expression=fixed_word("BRAKE IN"),
        binding="Text",
        means="a label: a constant, drawn whatever the state of the world is",
        values={},
        expected="BRAKE IN",
        absent_values={},
        absent_expected="BRAKE IN",
    ),
    Form(
        name="a whole number with the unit in its label",
        expression=rounded_number(ref("BrakeInM")),
        binding="Text",
        means="whole metres with no unit in the element, because the label beside it says BRAKE IN",
        values={name_of(ref("BrakeInM")): 45.6},
        expected="46",
        absent_values={name_of(ref("BrakeInM")): None},
        absent_expected="",
    ),
    Form(
        name="the speed, rounded, with no decimal point",
        expression=whole_number(game("SpeedKmh")),
        binding="Text",
        means="whole km/h, so a paused game's last digit cannot flicker",
        values={name_of(game("SpeedKmh")): 87.4},
        expected="87",
        absent_values={name_of(game("SpeedKmh")): None},
        absent_expected="",
    ),
    Form(
        name="a number the binding formats",
        expression=value_or_nothing(ref("DeltaBest")),
        binding="Text",
        means="the raw gap, signed and to two decimals by the binding's own FormatString",
        values={name_of(ref("DeltaBest")): -1.234},
        expected="-1.23",
        absent_values={name_of(ref("DeltaBest")): None},
        absent_expected="",
        format_string="+0.00;-0.00",
    ),
    Form(
        name="is the value there",
        expression=is_known(ref("BrakeInM")),
        binding="Visible",
        means="a number's yes/no: shown when the plugin has a value, hidden when it has none",
        values={name_of(ref("BrakeInM")): 45.6},
        expected="shown",
        absent_values={name_of(ref("BrakeInM")): None},
        absent_expected="hidden",
    ),
    Form(
        name="is the word known",
        expression=word_is_known(ref("CornerName")),
        binding="Visible",
        means="a word's yes/no: hidden while the plugin is still sending the sentinel",
        values={name_of(ref("CornerName")): "Adenauer Forst"},
        expected="shown",
        absent_values={name_of(ref("CornerName")): UNKNOWN_WORD},
        absent_expected="hidden",
    ),
    Form(
        name="is the flag on",
        expression=flag_is_on(ref("Neutral")),
        binding="Visible",
        means="a switch's yes/no: shown while it is true, hidden when it is false or unknown",
        values={name_of(ref("Neutral")): True},
        expected="shown",
        absent_values={name_of(ref("Neutral")): None},
        absent_expected="hidden",
    ),
    Form(
        name="a prefix and a value",
        expression=prefix_and_value("=>", ref("GearHint")),
        binding="Text",
        means="the arrow and the gear, and nothing at all when there is no hint",
        values={name_of(ref("GearHint")): 3},
        expected="=>3",
        absent_values={name_of(ref("GearHint")): None},
        absent_expected="",
    ),
    Form(
        name="a prefix and a word",
        expression=word_with_prefix("VS TARGET ", ref("TargetTimeText")),
        binding="Text",
        means="a label and Sim Coach's own word, and nothing at all while the word is the sentinel",
        values={name_of(ref("TargetTimeText")): "7:28.277"},
        expected="VS TARGET 7:28.277",
        absent_values={name_of(ref("TargetTimeText")): UNKNOWN_WORD},
        absent_expected="",
    ),
    Form(
        name="what the gap is measured against",
        expression=word_by_word(ref("ReferenceLabel"), "the lap of a friend", "VS FRIEND", "VS BEST"),
        binding="Text",
        means="which lap the gap is against: a friend's when the driver chose one, else their own",
        values={name_of(ref("ReferenceLabel")): "the lap of a friend"},
        expected="VS FRIEND",
        absent_values={name_of(ref("ReferenceLabel")): UNKNOWN_WORD},
        absent_expected="VS BEST",
    ),
    Form(
        name="which way the corner turns",
        expression=arrow_towards(ref("CornerDirection")),
        binding="Text",
        means="a left arrow for a left-hander — the word compared is 'left', as it arrives",
        values={name_of(ref("CornerDirection")): "left"},
        expected="◄",
        absent_values={name_of(ref("CornerDirection")): UNKNOWN_WORD},
        absent_expected="",
    ),
    Form(
        name="the word itself, sentinel and all",
        expression=value_or_nothing(ref("CornerNote")),
        binding="Text",
        means="a word as it comes — including 'unknown', so this is only ever behind a words test",
        values={name_of(ref("CornerNote")): "brake late, turn in"},
        expected="brake late, turn in",
        absent_values={name_of(ref("CornerNote")): UNKNOWN_WORD},
        absent_expected="unknown",
    ),
    Form(
        name="metres to the entry, then to the exit",
        expression=distance_to_corner(ref("CornerToEntryM"), ref("CornerToExitM")),
        binding="Text",
        means="one distance from a long way out to the exit: the entry distance while it is positive",
        values={name_of(ref("CornerToEntryM")): 120.4},
        expected="120 m",
        absent_values={name_of(ref("CornerToEntryM")): None},
        absent_expected="",
    ),
    Form(
        name="metres to the exit once inside the corner",
        expression=distance_to_corner(ref("CornerToEntryM"), ref("CornerToExitM")),
        binding="Text",
        means="the same element, inside the corner: the entry distance is negative, so the exit is shown",
        values={name_of(ref("CornerToEntryM")): -35.0, name_of(ref("CornerToExitM")): 210.4},
        expected="210 m",
        absent_values={name_of(ref("CornerToEntryM")): None},
        absent_expected="",
    ),
    Form(
        name="a rail as long as the gap",
        expression=delta_rail_width(ref("DeltaBest"), 132, 150),
        binding="Width",
        means="the size of the gap, 4 px at nil and full at the limit",
        values={name_of(ref("DeltaBest")): -1.234},
        expected=132.0,
        absent_values={name_of(ref("DeltaBest")): None},
        absent_expected=4.0,
    ),
    Form(
        name="a rail that fills as the corner comes",
        expression=brake_rail_width(ref("BrakeInM"), 256, 150),
        binding="Width",
        means="empty at the braking point, full 150 m before it",
        values={name_of(ref("BrakeInM")): 45.6},
        expected=178.176,
        absent_values={name_of(ref("BrakeInM")): None},
        absent_expected=4.0,
    ),
    Form(
        name="a pixel, moved by half the dot",
        expression=pixel_offset(ref("MapLiveX"), 4.5),
        binding="Left",
        means="the dot's left edge: the pixel Sim Coach sent less half its width, and 0 when there is no pixel",
        values={name_of(ref("MapLiveX")): 42.8},
        expected=38.3,
        absent_values={name_of(ref("MapLiveX")): None},
        absent_expected=0.0,
    ),
    Form(
        name="a flash on a flag that is on",
        expression=flash_while(game("CarSettings_RPMRedLineReached")),
        binding="Visible",
        means="the rev-limit warning flashing — SimHub alternates it; here the test proves the data",
        values={name_of(game("CarSettings_RPMRedLineReached")): True},
        expected="shown",
        absent_values={name_of(game("CarSettings_RPMRedLineReached")): None},
        absent_expected="hidden",
    ),
    Form(
        name="SimHub's own blink switch",
        expression=blink_value(game("CarSettings_RPMRedLineReached")),
        binding="BlinkEnabled",
        means="the element flashes while this is not zero; a missing flag reads as zero, so it is still",
        values={name_of(game("CarSettings_RPMRedLineReached")): 1},
        expected="1",
        absent_values={name_of(game("CarSettings_RPMRedLineReached")): None},
        absent_expected="0",
    ),
    Form(
        name="a value, or zero when it is not there",
        expression=value_or_zero(game("Throttle")),
        binding="Value",
        means="SimHub's own pedal as a number for a gauge or a chart: zero when the game sends nothing",
        values={name_of(game("Throttle")): 84.0},
        expected="84",
        absent_values={name_of(game("Throttle")): None},
        absent_expected="0",
    ),
    Form(
        name="a pedal's bar",
        expression=pedal_bar_width(game("Throttle"), 150, 100.0),
        binding="Width",
        means="the pedal as a length: a 2 px sliver at rest, full at 100 %, and never wider than the bar",
        values={name_of(game("Throttle")): 84.0},
        expected=126.0,
        absent_values={name_of(game("Throttle")): None},
        absent_expected=2.0,
    ),
    Form(
        name="is the pit limiter on",
        expression=flag_is_on(game("PitLimiterOn")),
        binding="Visible",
        means="SimHub's own switch: shown while it is on, hidden while it is off or unknown",
        values={name_of(game("PitLimiterOn")): True},
        expected="shown",
        absent_values={name_of(game("PitLimiterOn")): None},
        absent_expected="hidden",
    ),
    Form(
        name="where on the LED ramp the car is",
        expression=led_stage(),
        binding="FillColor",
        means="the map's dots: white below 80 % of the rev limit, blue from 80 %, yellow from 88 %",
        values={name_of(LED_RPM): 10500.0, name_of(LED_MAXRPM): 12600.0, name_of(LED_PIT): False},
        expected="0.4",
        absent_values={name_of(LED_RPM): None, name_of(LED_MAXRPM): None, name_of(LED_REDLINE): None,
                       name_of(LED_PIT): None},
        absent_expected="0",
    ),
    Form(
        name="the pit lane's two colours",
        expression=led_stage(),
        binding="FillColor",
        means="in the pit lane the same dots alternate between the blue and the yellow stop",
        values={name_of(LED_PIT): True},
        expected="1.4",
        absent_values={name_of(LED_PIT): True, name_of(LED_RPM): None, name_of(LED_MAXRPM): None,
                       name_of(LED_REDLINE): None},
        absent_expected="1.4",
    ),
    Form(
        name="the driver should have shifted",
        expression=led_shift_now(),
        binding="Visible",
        means="the red LED is shown, steady, from 95 % of the rev limit, and never in the pit lane",
        values={name_of(LED_RPM): 12000.0, name_of(LED_MAXRPM): 12600.0, name_of(LED_PIT): False},
        expected="shown",
        absent_values={name_of(LED_RPM): None, name_of(LED_MAXRPM): None, name_of(LED_REDLINE): None,
                       name_of(LED_PIT): None},
        absent_expected="hidden",
    ),
    Form(
        name="the flash switch for that yes",
        expression=blink_switch(led_over_limit()),
        binding="BlinkEnabled",
        means="1 at the rev limit and above, 0 below it: the red LED is steady first, then flashes",
        values={name_of(LED_RPM): 12700.0, name_of(LED_MAXRPM): 12600.0, name_of(LED_PIT): False},
        expected="1",
        absent_values={name_of(LED_RPM): None, name_of(LED_MAXRPM): None, name_of(LED_REDLINE): None,
                       name_of(LED_PIT): None},
        absent_expected="0",
    ),
)
