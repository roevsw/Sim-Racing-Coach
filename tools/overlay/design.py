"""The design of the Sim Coach corner overlay: what it says, and how big.

This file writes the corner card (`Sim Coach overlay.djson`): speed, gear, the corner, the gap, the
brake and the pit line, for the corner of the screen. The other two dashboards have their own
generators: the strip (`Sim Coach overlay-2.djson`, 640 x 64, three pedal bars and five SimHub
`ChartItem` lines) is `tools/overlay/strip.py`, and the map that follows the track
(`Sim Coach map.djson`) is `tools/overlay/make_map_overlay.py --follow`. Every reading is its own
element, so a driver can move or remove any one of them in SimHub's own editor.

The rules this design is built on, in the order they matter:

* **Nothing is drawn behind the words.** No plate, no box, no fill: every text run sits on the track.
  Readability is bought with the wording itself — each run is drawn once on each of its eight
  neighbours in near-black and then once in its own colour, which is the outline the driver allowed.
  The measurement over two photographed frames is in `tools/overlay/contrast.md`.
* **Text is slightly transparent**: 88 % of full opacity, written as the alpha `E0` in each colour
  (`#E0F2F3F5`). The three warnings — the gear to select, the brake countdown and the pit limiter —
  are fully opaque, because a warning that fades into a bright sky is not a warning. The pit
  limiter's word flashes while the limiter is on.
* **Every type size is three quarters of what v0.4.0 shipped**, exactly: `_V040_SIZE` below is the
  size in the shipped files and `SIZE` is that times `SCALE`. The layout around the smaller type is
  re-spaced by hand; the canvas keeps its size, so the overlay stays where the driver put it.
* **A value that is unknown is not shown.** Numbers are `isnull([X], null)`, so an unknown draws
  nothing; a yes/no test is `!isnull([X])`; a word is `isnull([X], 'unknown') != 'unknown'`.
  `isnull([X], null)` returns the value, not true or false, and an overlay that treats it as a test
  is wrong in a way that only shows on the road.
* **A unit is joined to words, never added to a number.** SimHub's NCalc joins with `+` only when
  the left side is a string (`String.Concat`); a number on the left goes to `Numbers.Add`, whose
  `Decimal.Parse` throws `FormatException: Input string was not in a correct format.` on a unit word
  such as `' m'`, and SimHub then suspends that text for 30 s. The full forms are in
  `tools/overlay/formulas.py`: the number is formatted to words first, `format(round(x, 0), '0')`,
  and only then is the unit appended.
"""
from __future__ import annotations

try:                                          # `python -m tools.overlay.make`
    from . import dash, formulas
except ImportError:                            # `python tools/overlay/make.py`
    import dash
    import formulas

#: Every size in the shipped v0.4.0 overlays, by element name. See `SIZE`.
_V040_SIZE = {
    #: `speed label` (`KM/H`) and `gear label` (`GEAR`) were here and are gone: the driver asked for
    #: the two words to come off the corner card and the numbers to stay. Their size was 10.5 px, which is
    #: the size at which the measured contrast of a pale label falls to 3.2 : 1 over a bright frame.
    "speed": 64.0,
    "gear": 64.0, "gear cue": 22.0,
    "corner arrow": 17.0, "corner name": 17.0,
    "corner distance": 19.0, "corner speed": 19.0, "corner note": 13.0,
    "delta label": 10.5, "delta": 30.0,
    "brake label": 10.5, "brake distance": 15.0,
    "state": 12.0,
}
#: Three quarters, to the last decimal place the file carries.
SCALE = 0.75
SIZE = {name: round(size * SCALE, 3) for name, size in _V040_SIZE.items()}

#: 88 % opaque: white enough to read, faint enough to see the road under it.
ALPHA = "E0"
WHITE = "#" + ALPHA + "F2F3F5"        # readings
LABEL = "#" + ALPHA + "D3D8DF"        # the word above a reading
#: The same pale label at full opacity, for the labels that are only 7.875 px tall.
#:
#: At that size almost every pixel of a stroke is a partial one, so the colour's own alpha costs far
#: more there than on a 20 px reading: over the bright frame `VS BEST` measures 3.86 : 1 against its rim
#: with the rig's own Segoe UI at 88 % of the pale grey — under the 4.5 : 1 the eye needs — and here, at
#: full opacity of the reading's white, 11.65 : 1 with the faces used for the proof and 7.03 : 1 with the
#: worst of the substitute faces tried. Same words, same size, same rim, same box: a small stroke cannot
#: afford to be faint as well. `contrast.md` has the numbers.
LABEL_SMALL = "#FF" + "F2F3F5"
AMBER = "#FFFFB454"                   # a warning: the gear to select, the brake, the limiter
RED = "#FFFF8A80"                     # a warning that something is wrong: the pale red the
                                      # plates used, because a deeper red at 88 % does not reach
                                      # 4.5:1 on the black outline (see contrast.md)
OUTLINE = "#E6000000"                 # 90 % black, drawn on the eight neighbours of every glyph
SHADOW = (4, "#FF000000")             # 4 px under the top copy only, for depth
GHOST = "#E0A9B4C4"                   # the reference lap's line: the label grey, one step darker, so
                                      # two lines that cross stay two lines
TRACK = "#BF000000"                   # the empty part of a pedal bar: three quarters black, so a
                                      # fill has a scale to be read against over anything

P = "[SimCoachOverlay.{}]"            # a value the plugin publishes for Sim Coach
G = "[DataCorePlugin.GameData.NewData.{}]"   # a value SimHub has from the game itself

# --------------------------------------------------------------------------- the three rules
def value(name: str) -> str:
    """A number: its value, or nothing at all when it is unknown."""
    return f"isnull({name}, null)"


def known(name: str) -> str:
    """A yes/no test on a number that is present."""
    return f"!isnull({name})"


def word_known(name: str) -> str:
    """A yes/no test on a word: the plugin sends an unknown word as `unknown`, never as null."""
    return f"isnull({name}, 'unknown') != 'unknown'"


def number(name: str, unit: str | None = None, places: int = 0) -> str:
    """A number, with its unit joined in the formula: SimHub's `FormatString` is not a template.

    The forms live in `formulas.py` so the generator and the catalogue cannot drift apart. A unit is
    never written `round(x, 0) + ' m'`: SimHub's NCalc parses the word on the right of a number as a
    decimal and throws `Input string was not in a correct format.`; `number_with_unit` formats the
    rounded number to words first, so the left side of `+` is a string.
    """
    if unit:
        return formulas.number_with_unit(name, unit, places)
    return formulas.rounded_number(name, places)


def run(name: str, **item) -> list[dict]:
    """One reading: the text run, with the outline that makes it readable on the track.

    Every element in the layout is built here, so there is exactly one place where a run's outline
    and shadow are decided.
    """
    item.setdefault("shadow", SHADOW)
    return dash.outlined(dash.text(name, **item), OUTLINE)


# --------------------------------------------------------------------------- the pit line
# SimHub has these three for the player's own car, on the same object as speed and gear: `IsInPit`,
# `IsInPitLane` and `PitLimiterOn`, all counts (0 or 1) in `GameReaderCommon.StatusDataBase`.
# `IsCarInPitLane` and `StandingStillInPitLane` exist only on `GameReaderCommon.Opponent` — another
# car's flags — so they cannot say anything about the player and are not used.
PIT_LANE = f"isnull({G.format('IsInPitLane')}, 0) <> 0 or isnull({G.format('IsInPit')}, 0) <> 0"
IN_BOX = f"isnull({G.format('IsInPit')}, 0) <> 0"
LIMITER = f"isnull({G.format('PitLimiterOn')}, 0) <> 0"

# --------------------------------------------------------------------------- the flash
# Two triggers, both measured on the 2026-12-12 Nordschleife drive:
#
# * at the rev limit: `MaxRpm` is a constant 12 600 on that drive and `Rpms` reaches 13 684, so the
#   ceiling is crossed 777 times at a 0.25 s merge, 119.7 s of eight laps. SimHub's own
#   `CarSettings_RPMRedLineReached` is preferred when it is there, but nothing in the repository can
#   say whether AMS2 fills it, so `Rpms > MaxRpm` is checked first and the flag second;
# * a gear that did not take: gear `N`, the clutch out and the car rolling faster than 20 km/h is
#   true in exactly three places over those eight laps — two real missed gears (9 882 m under power,
#   9 205 m under the brakes) and one bad gear sample. About one wrong flash an hour, and the one
#   wrong time is the recording's.
#
# There is no grinding field: not in SimHub's 1 647-line API, not in AMS2's 158-field shared memory.
# A gearbox the game does not model as a machine makes a sound, not a number, so nothing here flashes
# for a grind and no element says GRINDING.
REDLINE = (
    f"if(isnull({G.format('Rpms')}), 0, if(isnull({G.format('MaxRpm')}), 0, "
    f"if({G.format('Rpms')} > {G.format('MaxRpm')}, 1, "
    f"if(isnull({G.format('CarSettings_RPMRedLineReached')}), 0, "
    f"if({G.format('CarSettings_RPMRedLineReached')} > 0, 1, 0)))))")
MISSED = (
    f"if(isnull({G.format('Gear')}), 0, if({G.format('Gear')} != 'N', 0, "
    f"if(isnull({G.format('Clutch')}), 0, if({G.format('Clutch')} >= 0.2, 0, "
    f"if(isnull({G.format('SpeedKmh')}), 0, if({G.format('SpeedKmh')} > 20, 1, 0))))))")
FLASH = f"if({REDLINE} = 1, 1, {MISSED})"


def flash(item: dict) -> dict:
    """Give the gear number a blink and a red when either trigger is on.

    `BlinkEnabled` is a property of SimHub's `TextItem` and takes a formula — the driver's own overlay
    binds it the same way (`Fuel Laps`). The colour is a `Mode: 4` fade from the normal white to the
    warning red, so the number is red in the half of the blink where it is drawn.
    """
    item["Bindings"]["BlinkEnabled"] = dash.formula(FLASH, "BlinkEnabled")
    item["Bindings"]["TextColor"] = dash.fade(FLASH, WHITE, RED, "TextColor")
    return item


# --------------------------------------------------------------------------- the corner
def corner_to_end() -> str:
    """The distance to the corner's entry, or to its exit once inside — whichever is known.

    The form is `formulas.distance_to_corner`, which formats the distance to words before joining
    the unit: a number on the left of `+` with a unit word on the right is the `FormatException`
    SimHub logged for this text.
    """
    return formulas.distance_to_corner(P.format("CornerToEntryM"), P.format("CornerToExitM"))


def state_sentence(is_live_default: str) -> str:
    """One line of plain words, and only when there is news: the plugin's sentence, or its state."""
    live = P.format("IsLive")
    sentence = P.format("Sentence")
    return (f"if(isnull({live}, {is_live_default}) = false, "
            f"if(isnull({sentence}, '') <> '', {sentence}, 'SIM COACH CLOSED'), "
            f"if(isnull({P.format('Recording')}, true) = false, 'NOT RECORDING', null))")


def pit_elements(size: float, *, name_left: float, name_top: float, name_width: float,
                 word_left: float, word_top: float, word_width: float,
                 height: float, label_size: float) -> list[dict]:
    """`PIT LANE` (or `PIT BOX`), and the limiter's state on the right of it.

    Shown while the car is in the pit lane, in the pit box, or has the limiter on — the driver asked
    for the lane and for the limiter, and the limiter can be switched on before the line. The limiter's
    word is one run whose colour fades from amber to red: 'LIMITER ON' is a warning at the right time,
    'LIMITER OFF' inside the lane is a mistake, and the two never show at once. The word flashes while
    the limiter is on (`BlinkEnabled` from SimHub's own `PitLimiterOn`), and holds still while it is
    off.
    """
    word = dash.text("pit limiter", left=word_left, top=word_top, width=word_width, height=height,
                     size=label_size, colour=AMBER, font="Segoe UI", weight="Bold",
                     expression=f"if({LIMITER}, 'LIMITER ON', if({PIT_LANE}, 'LIMITER OFF', ''))",
                     when=f"({PIT_LANE}) or ({LIMITER})", align=2, shadow=SHADOW)
    word["Bindings"]["TextColor"] = dash.fade(f"if({LIMITER}, 0, 1)", AMBER, RED, "TextColor")
    #: SimHub's own flash switch, one for `LIMITER ON` and zero for `LIMITER OFF`: the flag is 0 out
    #: of the lane, so the mistake at speed holds still while the warning flashes. The eight outline
    #: copies inherit it, because they inherit the item's bindings.
    word["Bindings"]["BlinkEnabled"] = dash.formula(f"isnull({G.format('PitLimiterOn')}, 0)",
                                                    "BlinkEnabled")
    return run("pit name", left=name_left, top=name_top, width=name_width, height=height,
               size=size, colour=WHITE, font="Segoe UI", weight="Normal",
               expression=f"if({IN_BOX}, 'PIT BOX', if({PIT_LANE}, 'PIT LANE', ''))",
               when=PIT_LANE) + dash.outlined(word, OUTLINE) + []


# --------------------------------------------------------------------------- the tower
def tower() -> list[dict]:
    s = SIZE
    items = []
    # speed and gear, one column each
    items += run("speed", left=12, top=22, width=150, height=56, size=s["speed"], colour=WHITE,
                 expression=f"if(isnull({G.format('SpeedKmh')}), null, "
                            f"format({G.format('SpeedKmh')}, '0'))")
    items += dash.outlined(flash(dash.text("gear", left=186, top=22, width=90, height=56,
                                           size=s["gear"], colour=WHITE,
                                           expression=value(G.format("Gear")), shadow=SHADOW)),
                           OUTLINE)
    items += run("gear cue", left=186, top=84, width=107, height=18, size=s["gear cue"],
                 colour=AMBER, expression=f"if(isnull({P.format('GearHint')}), null, "
                                          f"'=>' + {P.format('GearHint')})",
                 when=known(P.format("GearHint")))
    # the corner
    items += run("corner arrow", left=12, top=112, width=18, height=18, size=s["corner arrow"],
                 colour=WHITE, font="Segoe UI", weight="Normal",
                 expression=f"if(isnull({P.format('CornerDirection')}, 'unknown') = 'unknown', "
                            f"null, if({P.format('CornerDirection')} = 'left', '◄', '►'))",
                 when=word_known(P.format("CornerDirection")))
    items += run("corner name", left=34, top=112, width=259, height=18, size=s["corner name"],
                 colour=WHITE, font="Segoe UI", weight="Bold",
                 expression=value(P.format("CornerName")),
                 when=word_known(P.format("CornerName")))
    items += run("corner distance", left=12, top=138, width=140, height=20,
                 size=s["corner distance"], colour=WHITE, expression=corner_to_end(),
                 when=known(P.format("CornerToEntryM")))
    items += run("corner speed", left=152, top=138, width=141, height=20,
                 size=s["corner speed"], colour=LABEL,
                 expression=number(P.format("CornerEntryKmh"), "km/h"),
                 when=known(P.format("CornerEntryKmh")), align=2)
    # the delta to the reference lap, with the mark under it
    items += run("delta label", left=12, top=176, width=110, height=12, size=s["delta label"],
                 colour=LABEL_SMALL, font="Segoe UI", weight="Normal",
                 expression=formulas.word_by_word(P.format("ReferenceLabel"), "the lap of a friend",
                                                  "VS FRIEND", "VS BEST"),
                 when=known(P.format("DeltaBest")))
    items += run("delta", left=155, top=168, width=138, height=40, size=s["delta"],
                 colour=WHITE, expression=value(P.format("DeltaBest")), fmt="+0.00;-0.00",
                 when=known(P.format("DeltaBest")), align=2)
    items += [dash.bar("delta bar", left=12, top=216, width=281, height=2, colour=LABEL,
                       when=known(P.format("DeltaBest")),
                       width_expression=f"max(2, min(281, abs(isnull({P.format('DeltaBest')}, 0)) "
                                        f"* 300))")]
    # the driver's target lap time and the gap projected from the reference lap: a second, smaller
    # line under the delta rail — the target spelled out at the left, the gap a signed number at the
    # right. Hidden while no target is set or the target is switched off (the plugin sends null).
    items += run("target label", left=12, top=226, width=160, height=12, size=s["delta label"],
                 colour=LABEL_SMALL, font="Segoe UI", weight="Normal",
                 expression=formulas.word_with_prefix("VS TARGET ", P.format("TargetTimeText")),
                 when=word_known(P.format("TargetTimeText")))
    items += run("target gap", left=155, top=220, width=138, height=24, size=s["corner distance"],
                 colour=WHITE, expression=value(P.format("TargetGap")), fmt="+0.00;-0.00",
                 when=known(P.format("TargetGap")), align=2)
    # the brake countdown
    items += run("brake label", left=12, top=266, width=80, height=12, size=s["brake label"],
                 colour=LABEL_SMALL, font="Segoe UI", weight="Normal", expression="'BRAKE'",
                 when=f"isnull({P.format('BrakeInM')}, -1) >= 0")
    items += run("brake distance", left=183, top=260, width=110, height=24,
                 size=s["brake distance"], colour=AMBER,
                 expression=number(P.format("BrakeInM"), "m"),
                 when=f"isnull({P.format('BrakeInM')}, -1) >= 0", align=2)
    items += [dash.bar("brake bar", left=12, top=292, width=281, height=3, colour=AMBER,
                       when=f"isnull({P.format('BrakeInM')}, -1) >= 0 "
                            f"and isnull({P.format('BrakeInM')}, 999) <= 150",
                       width_expression=f"max(3, min(281, (150 - isnull({P.format('BrakeInM')}, 150)) "
                                        f"* 281 / 150))")]
    # the pit lane
    items += pit_elements(s["corner name"], name_left=12, name_top=312, name_width=110,
                          word_left=124, word_top=312, word_width=169, height=18,
                          label_size=s["corner name"])
    # one line of plain words, when there is news
    items += run("state", left=12, top=334, width=281, height=30, size=s["state"], colour=WHITE,
                 font="Segoe UI", weight="Normal", expression=value(state_sentence("true")),
                 when=f"!isnull({state_sentence('true')})", wrap=True)
    return items


TOWER = {"NAME": "Sim Coach overlay", "WIDTH": 305, "HEIGHT": 369,
         "DESCRIPTION": "Speed, gear, the corner, the delta, the target and the brake, in the corner "
                        "of the screen",
         "elements": tower}
LAYOUTS = [TOWER]
