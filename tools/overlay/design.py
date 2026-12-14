"""The design of the two Sim Coach overlays: what each one says, and how big.

Two dashboards come out of this one file — a tower for the corner of the screen and a strip for the
bottom — because a driver has one screen or four and neither shape may assume the other. Every
reading is its own element, so a driver can move or remove any one of them in SimHub's own editor.

The rules this design is built on, in the order they matter:

* **Nothing is drawn behind the words.** No plate, no box, no fill: every text run sits on the track.
  Readability is bought with the wording itself — each run is drawn once on each of its eight
  neighbours in near-black and then once in its own colour, which is the outline the driver allowed.
  The measurement over two photographed frames is in `tools/overlay/contrast.md`.
* **Text is slightly transparent**: 88 % of full opacity, written as the alpha `E0` in each colour
  (`#E0F2F3F5`). The three warnings — the gear to select, the brake countdown and the pit limiter —
  are fully opaque, because a warning that fades into a bright sky is not a warning.
* **Every type size is three quarters of what v0.4.0 shipped**, exactly: `_V040_SIZE` below is the
  size in the shipped files and `SIZE` is that times `SCALE`. The layout around the smaller type is
  re-spaced by hand; the two canvases keep their size, so the overlay stays where the driver put it.
* **A value that is unknown is not shown.** Numbers are `isnull([X], null)`, so an unknown draws
  nothing; a yes/no test is `!isnull([X])`; a word is `isnull([X], 'unknown') != 'unknown'`.
  `isnull([X], null)` returns the value, not true or false, and an overlay that treats it as a test
  is wrong in a way that only shows on the road.
"""
from __future__ import annotations

try:                                          # `python -m tools.overlay.make`
    from . import dash
except ImportError:                            # `python tools/overlay/make.py`
    import dash

#: Every size in the shipped v0.4.0 overlays, by element name. See `SIZE`.
_V040_SIZE = {
    #: `speed label` (`KM/H`) and `gear label` (`GEAR`) were here and are gone: the driver asked for
    #: the two words to come off both layouts and the numbers to stay. Their size was 10.5 px, which is
    #: the size at which the measured contrast of a pale label falls to 3.2 : 1 over a bright frame.
    "speed": 64.0,
    "gear": 64.0, "gear cue": 22.0,
    "corner arrow": 17.0, "corner name": 17.0,
    "corner distance": 19.0, "corner speed": 19.0, "corner note": 13.0,
    "delta label": 10.5, "delta": 30.0,
    "brake label": 10.5, "brake distance": 15.0,
    "state": 12.0,
}
#: The strip's own sizes where they differ from the tower's. The `speed` and `gear` entries are the
#: sizes the shipped file carried: the strip draws neither now, and the entries stay as the record.
_STRIP_SIZE = {
    "speed": 56.0, "gear": 56.0, "gear cue": 18.0,
    "corner arrow": 20.0, "corner name": 20.0,
    "corner distance": 24.0, "corner speed": 24.0,
    "delta": 38.0, "brake distance": 34.0, "state": 13.0,
}
#: Three quarters, to the last decimal place the file carries.
SCALE = 0.75
SIZE = {name: round(size * SCALE, 3) for name, size in _V040_SIZE.items()}
STRIP_SIZE = dict(SIZE, **{name: round(size * SCALE, 3) for name, size in _STRIP_SIZE.items()})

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
                                      # fill has a scale to be read against over anything — measured
                                      # over white, black and the two photographed frames in
                                      # `tests/test_overlay_trace.py`

P = "[SimCoachOverlay.{}]"            # a value the plugin publishes for Sim Coach
G = "[DataCorePlugin.GameData.NewData.{}]"   # a value SimHub has from the game itself

#: The strip's speed trace: the box it is drawn in, and the mark inside it. `core/overlay_feed.py`
#: publishes one pixel per column per line for **exactly** this box (`TRACE_COLUMNS` and the `TRACE_*`
#: sizes there), and `tests/test_overlay_trace.py` keeps the two sets of numbers equal — a dashboard
#: that moved a column would put the feed's pixels in the wrong place and nothing on the rig would say
#: so. Eighteen columns of 12 px fill 216 px; a mark is 11 px wide, so the columns read as a line.
TRACE = {"left": 20, "top": 8, "width": 216, "height": 62, "columns": 18, "pitch": 12,
         "mark": 11, "core": 3, "rim": 5}
#: The three pedal bars under it: SimHub's own throttle, brake and clutch. `scale` is what SimHub's own
#: normalised pedal counts up to — a percentage, as `simhub/README.md` measured on the rig, where the
#: bridge divides by 100 to record a pedal the recording carries as 0 to 1.
PEDALS = {"left": 20, "top": 78, "width": 150, "height": 5, "gap": 5, "scale": 100.0}
#: The pixel a mark is put at when its column has no value: above the strip. The item's own `Visible`
#: binding hides it as well, because a position is not a visibility rule.
ABSENT_PX = -20


def pedal_width(channel: str) -> str:
    """A pedal bar's width, from SimHub's own pedal: full at `PEDALS["scale"]`, 2 px at rest.

    The floor keeps a bar visible when the pedal is at zero, which is a reading a driver reads: an
    empty bar and a bar that is not there at all look the same, and only one of them is true. The
    value is clamped by the ceiling as well, so a source that sends past 100 % cannot run the bar out
    of its box.
    """
    width = PEDALS["width"]
    factor = width / PEDALS["scale"]
    return f"max(2, min({width:g}, isnull({G.format(channel)}, 0) * {factor:g}))"


def pedal_elements() -> list[dict]:
    """Throttle, brake and clutch: one bar each, a track and a fill, the way the rails are drawn.

    The colours are the overlay's own meanings, not new ones: the brake is amber here for the reason
    the brake countdown is amber, the clutch is the label grey because it is the pedal a driver does
    not read, and the throttle is the white of a reading. The track is three quarters black so a bar has
    a scale to be read against whatever is behind it — the palest fill measures 5.9:1 against its track
    over a white patch of road, which is the worst case there is, and 9.7:1 over the rig's own bright
    frame. It is five pixels tall: a mark, not a plate.
    """
    items = []
    for index, (channel, colour) in enumerate((("Throttle", WHITE), ("Brake", AMBER),
                                               ("Clutch", LABEL))):
        top = PEDALS["top"] + index * (PEDALS["height"] + PEDALS["gap"])
        shown = known(G.format(channel))
        items.append(dash.bar(f"pedal {channel.lower()} track", left=PEDALS["left"], top=top,
                              width=PEDALS["width"], height=PEDALS["height"], colour=TRACK,
                              when=shown))
        items.append(dash.bar(f"pedal {channel.lower()} bar", left=PEDALS["left"], top=top,
                              width=PEDALS["width"], height=PEDALS["height"], colour=colour,
                              when=shown, width_expression=pedal_width(channel)))
    return items


def trace_elements() -> list[dict]:
    """The speed trace: this lap in white over the reference lap in grey, column by column.

    Every column is two rectangles — a near-black rim and the coloured mark inside it — for the reason
    every word carries eight: a line of colour over a photographed bright sky is 1.1:1 and a line of
    black over a dusk frame is the same. At three pixels a line cannot have eight copies of itself, so
    it has one, one pixel larger on each side.

    Each `Top` is the pixel Sim Coach published for that column (`TraceLive1`… and `TraceRef1`…), and
    each column's `Visible` is "is there a number" — the form a number uses. A column with no number
    is also put at `ABSENT_PX`, above the strip, because a position that is null is not a position and
    the two together cannot leave a stray mark on screen.
    """
    items = []
    for index in range(TRACE["columns"]):
        left = TRACE["left"] + index * TRACE["pitch"]
        for word, colour, published in (("live", WHITE, "TraceLive"),
                                        ("reference", GHOST, "TraceRef")):
            value = P.format(f"{published}{index + 1}")
            items.append(dash.bar(f"trace {word} rim {index + 1}", left=left, top=TRACE["top"],
                                  width=TRACE["mark"], height=TRACE["rim"], colour=OUTLINE,
                                  when=known(value),
                                  top_expression=f"isnull({value}, {ABSENT_PX})"))
            items.append(dash.bar(f"trace {word} {index + 1}", left=left, top=TRACE["top"],
                                  width=TRACE["mark"], height=TRACE["core"], colour=colour,
                                  when=known(value),
                                  top_expression=f"isnull({value}, {ABSENT_PX}) + 1"))
    return items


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
    """A number with its unit joined in the formula: SimHub's `FormatString` is not a template."""
    joined = f"round({name}, {places})" + (f" + ' {unit}'" if unit else "")
    return f"if(isnull({name}), null, {joined})"


def run(name: str, **item) -> list[dict]:
    """One reading: the text run, with the outline that makes it readable on the track.

    Every element in both layouts is built here, so there is exactly one place where a run's outline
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
# Two triggers, both measured on the 2026-12-12 Nordschleife drive by the colleague who looked for a
# missed-shift field, and quoted here verbatim from their `FORMULAS.md`:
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
    """The distance to the corner's entry, or to its exit once inside — whichever is known."""
    entry = P.format("CornerToEntryM")
    exit_ = P.format("CornerToExitM")
    return (f"if(isnull({entry}), null, if(isnull({entry}, -1) >= 0, "
            f"round({entry}, 0), round(isnull({exit_}, 0), 0)) + ' m')")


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
    'LIMITER OFF' inside the lane is a mistake, and the two never show at once.
    """
    word = dash.text("pit limiter", left=word_left, top=word_top, width=word_width, height=height,
                     size=label_size, colour=AMBER, font="Segoe UI", weight="Bold",
                     expression=f"if({LIMITER}, 'LIMITER ON', if({PIT_LANE}, 'LIMITER OFF', ''))",
                     when=f"({PIT_LANE}) or ({LIMITER})", align=2, shadow=SHADOW)
    word["Bindings"]["TextColor"] = dash.fade(f"if({LIMITER}, 0, 1)", AMBER, RED, "TextColor")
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
                 colour=LABEL_SMALL, font="Segoe UI", weight="Normal", expression="'VS BEST'",
                 when=known(P.format("DeltaBest")))
    items += run("delta", left=155, top=168, width=138, height=40, size=s["delta"],
                 colour=WHITE, expression=value(P.format("DeltaBest")), fmt="+0.00;-0.00",
                 when=known(P.format("DeltaBest")), align=2)
    items += [dash.bar("delta bar", left=12, top=216, width=281, height=2, colour=LABEL,
                       when=known(P.format("DeltaBest")),
                       width_expression=f"max(2, min(281, abs(isnull({P.format('DeltaBest')}, 0)) "
                                        f"* 300))")]
    # the brake countdown
    items += run("brake label", left=12, top=232, width=80, height=12, size=s["brake label"],
                 colour=LABEL_SMALL, font="Segoe UI", weight="Normal", expression="'BRAKE'",
                 when=f"isnull({P.format('BrakeInM')}, -1) >= 0")
    items += run("brake distance", left=183, top=226, width=110, height=24,
                 size=s["brake distance"], colour=AMBER,
                 expression=number(P.format("BrakeInM"), "m"),
                 when=f"isnull({P.format('BrakeInM')}, -1) >= 0", align=2)
    items += [dash.bar("brake bar", left=12, top=258, width=281, height=3, colour=AMBER,
                       when=f"isnull({P.format('BrakeInM')}, -1) >= 0 "
                            f"and isnull({P.format('BrakeInM')}, 999) <= 150",
                       width_expression=f"max(3, min(281, (150 - isnull({P.format('BrakeInM')}, 150)) "
                                        f"* 281 / 150))")]
    # the pit lane
    items += pit_elements(s["corner name"], name_left=12, name_top=278, name_width=110,
                          word_left=124, word_top=278, word_width=169, height=18,
                          label_size=s["corner name"])
    # one line of plain words, when there is news
    items += run("state", left=12, top=300, width=281, height=30, size=s["state"], colour=WHITE,
                 font="Segoe UI", weight="Normal", expression=value(state_sentence("true")),
                 when=f"!isnull({state_sentence('true')})", wrap=True)
    return items


# --------------------------------------------------------------------------- the strip
def strip() -> list[dict]:
    s = STRIP_SIZE
    items = []
    #: **no speed and no gear number.** The strip is the layout a driver watches out of the corner of
    #: an eye, and the two numbers that SimHub itself already shows were the least of it: the left of
    #: the strip is the speed trace and the three pedals now. The tower keeps both numbers, and the
    #: gear cue stays here — it is the warning, and it did not lose its meaning with the number.
    items += trace_elements()
    items += pedal_elements()
    items += run("gear cue", left=178, top=80, width=58, height=16, size=s["gear cue"],
                 colour=AMBER, expression=f"if(isnull({P.format('GearHint')}), null, "
                                          f"'=>' + {P.format('GearHint')})",
                 when=known(P.format("GearHint")), align=2)
    items += run("corner arrow", left=246, top=22, width=18, height=20, size=s["corner arrow"],
                 colour=WHITE, font="Segoe UI", weight="Normal",
                 expression=f"if(isnull({P.format('CornerDirection')}, 'unknown') = 'unknown', "
                            f"null, if({P.format('CornerDirection')} = 'left', '◄', '►'))",
                 when=word_known(P.format("CornerDirection")))
    items += run("corner name", left=266, top=22, width=196, height=20, size=s["corner name"],
                 colour=WHITE, font="Segoe UI", weight="Bold",
                 expression=value(P.format("CornerName")),
                 when=word_known(P.format("CornerName")))
    items += run("corner distance", left=246, top=46, width=100, height=24,
                 size=s["corner distance"], colour=WHITE, expression=corner_to_end(),
                 when=known(P.format("CornerToEntryM")))
    items += run("corner speed", left=352, top=46, width=110, height=24,
                 size=s["corner speed"], colour=LABEL,
                 expression=number(P.format("CornerEntryKmh"), "km/h"),
                 when=known(P.format("CornerEntryKmh")), align=2)
    items += run("corner note", left=246, top=78, width=222, height=16, size=s["corner note"],
                 colour=LABEL, font="Segoe UI", weight="Normal",
                 expression=value(P.format("CornerNote")),
                 when=word_known(P.format("CornerNote")))
    items += run("delta label", left=494, top=18, width=100, height=10, size=s["delta label"],
                 colour=LABEL_SMALL, font="Segoe UI", weight="Normal", expression="'VS BEST'",
                 when=known(P.format("DeltaBest")))
    items += run("delta", left=494, top=30, width=132, height=44, size=s["delta"], colour=WHITE,
                 expression=value(P.format("DeltaBest")), fmt="+0.00;-0.00",
                 when=known(P.format("DeltaBest")), align=2)
    items += [dash.bar("delta bar", left=494, top=88, width=132, height=2, colour=LABEL,
                       when=known(P.format("DeltaBest")),
                       width_expression=f"max(2, min(132, abs(isnull({P.format('DeltaBest')}, 0)) "
                                        f"* 140))")]
    items += run("brake label", left=652, top=18, width=100, height=10, size=s["brake label"],
                 colour=LABEL_SMALL, font="Segoe UI", weight="Normal", expression="'BRAKE IN'",
                 when=f"isnull({P.format('BrakeInM')}, -1) >= 0")
    items += run("brake distance", left=652, top=30, width=132, height=42,
                 size=s["brake distance"], colour=AMBER,
                 expression=number(P.format("BrakeInM"), "m"),
                 when=f"isnull({P.format('BrakeInM')}, -1) >= 0", align=2)
    items += [dash.bar("brake bar", left=652, top=86, width=132, height=3, colour=AMBER,
                       when=f"isnull({P.format('BrakeInM')}, -1) >= 0",
                       width_expression=f"max(3, min(132, (150 - isnull({P.format('BrakeInM')}, 150)) "
                                        f"* 132 / 150))")]
    items += pit_elements(s["corner name"], name_left=806, name_top=16, name_width=90,
                          word_left=900, word_top=16, word_width=92, height=16,
                          label_size=s["gear cue"])
    items += run("state", left=20, top=110, width=950, height=18, size=s["state"], colour=WHITE,
                 font="Segoe UI", weight="Normal", expression=value(state_sentence("true")),
                 when=f"!isnull({state_sentence('true')})")
    return items


TOWER = {"NAME": "Sim Coach overlay", "WIDTH": 305, "HEIGHT": 335,
         "DESCRIPTION": "Speed, gear, the corner, the delta and the brake, in the corner of the screen",
         "elements": tower}
STRIP = {"NAME": "Sim Coach overlay (strip)", "FILE": "Sim Coach overlay-2",
         "WIDTH": 1010, "HEIGHT": 136,
         "DESCRIPTION": "The corner, the gap and the brake in one row, with the pedals and this "
                        "lap's speed drawn over the reference lap's",
         "elements": strip}
LAYOUTS = [TOWER, STRIP]
