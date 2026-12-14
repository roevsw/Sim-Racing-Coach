"""The map's outline dots, drawn as LEDs: the sizes, the colours, and the items that draw them.

The map overlay used to draw each outline dot as a 3.2 px rounded square, white `#FFFFFFFF` with a
`#C0000000` border. At 3.2 px the border is most of the dot, so the outline read as grey beads rather
than as light — the driver's complaint. An LED is drawn here instead: a release body with **no border**,
whose fill is one position on one colour ramp, a white spark at its top-left for the gloss, and — from
the car's second shift light — a red LED over it that flashes.

**Why a ramp and not four elements.** The driver asked for four states of the same dot (white, blue,
yellow, red) and for two of them to blink. SimHub's colour binding has a mode for exactly this
(`Mode: 4`, a `StartColor` → `MiddleColor` → `EndColor` interpolation driven by one number), and the
driver's own SimHub 9.13 HUD uses it 30 times. So each dot carries **one** expression that says where
on the ramp the car is (`formulas.led_stage`), and the three ascending colours are three positions on
that ramp, not three items. That is what keeps 174 dots affordable: three items per dot and two
expressions, instead of four drawn copies of the whole outline.

**What is drawn, and what each item is for.**

* `Track<nnn>` — the LED body, 3.2 × 3.2 px, no border, fill on the ramp: white below the car's first
  shift light, blue at it, yellow at its second. One binding (`FillColor`, mode 4).
* `Track<nnn> shift` — the same size, plain red, drawn over the body. It is shown only while the
  driver should have shifted (`formulas.led_shift_now`), and its `BlinkEnabled` is on, so what the
  driver sees is the yellow dot flashing red — SimHub's own flash switch, the property the installed
  dashboards set to flash an element. One binding (`Visible`); the switch is a stored `true`, because
  an item that is hidden cannot flash.
* `Track<nnn> gloss` — a 0.9 px white speck at the body's top-left: the one thing that says *glass*.
  No binding, so it costs no formula.

**Why pictures are not used, which the RSC matrix does.** The installed RSC 8x8 LED Matrix draws each of
its 64 cells from a JPEG in its `.djson.ressources` — a zip of **40 pictures, every one of them
680 x 680 px**, 77 591 to 108 681 B each, 3 728 863 B in all — referenced from its `Images` list and
drawn at the dashboard's own 680 px. A dot here is **3.2 px**, which is 0.47 % of that: a picture would
be scaled to a dot three pixels across, and 174 of them would put 174 pictures of ~90 kB in the package for
a picture no one can resolve. So the LED is drawn: an ellipse, a ramp, and one white speck.

**Why the fill is a colour fade and not a gradient brush.** A serialised `LinearGradientBrush` does appear in
the repository — on the driver's HUD's `DialGaugeItem`, as `DialStrokeColor` with its `GradientStops` — but
every `EllipseItem` in every file here carries `FillColor` as a plain `#AARRGGBB` string, and a brush
object where those files have a string would be a key invented rather than read. The fade between three
stops is SimHub's own, is used thirty times in that HUD, and takes a colour string.

**Why the glow is not a shadow.** A per-item shadow or blur is a WPF render pass per item, and the
specification's own warning is that 174 of them can cost a lot. `ShadowBlur` is verified in the driver's HUD
(92 uses) but only on text; `ShadowDepth` appears nowhere in the repository, so a glow built from it
would be a key this tree cannot show is accepted. What is drawn instead is a light dot with no border
on a full-saturation ramp — and `tools/overlay/map_proof.py` draws the same dot twice, with and
without a soft halo, at 100 %, 200 % and 400 %, so the rig can compare them over its own pixels before
anything is added to the file.

**Why the blue is azure and the ghost is violet.** SimHub fades a colour in a straight line between
the stops, so the colour halfway between a blue and a yellow is whatever mixing those two gives: from a
deep blue it is grey, and the dots would go dull as the revs climbed. From `#FF00A2FF` the halfway is a
green, so the ramp reads azure → green → yellow, which is the order a rev counter uses. That leaves the
two dots that move needing a colour the ramp never takes in any state: the car stays white (the rim
separates it from a white LED), and the ghost moved from amber `#B3FFD24D` to violet `#FF9B4DFF`,
because the LED's yellow is `#FFFFD400` and amber is 1.01 : 1 against it, which is nothing at all.

**The moving dots stay readable over all of it.** Both keep a solid black rim, and a bright core: what
makes a 9 px marker read over a white LED is the rim, and over the dark track it is the core.
`tests/test_simhub_map.py` measures the contrast of both markers, and of their rims, against the ramp's
every colour and against nothing being drawn at all.

Which way round, and the fit, are `core/map_view.py`'s business: this module only writes the items, so
the shipped `.djson`, the feed's pixels and the mock-ups all come from one geometry and one palette.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import map_view                      # noqa: E402  (after the path, on purpose)
from tools.overlay import formulas             # noqa: E402

#: The LED body's size in the overlay's own pixels: the same 3.2 px the dots were, and never more.
LED_PX = 3.2
#: The white speck that gives the dot its gloss, and where it sits inside the body: up and left of the
#: middle, the way a light source above and behind the screen lights a bead.
GLOSS_PX = 0.9
GLOSS_LEFT_PX = 0.55
GLOSS_TOP_PX = 0.45
GLOSS_COLOUR = "#B3FFFFFF"

#: The ramp's colours, and the gloss. `formulas.LED_*` are the positions on it.
WHITE = "#FFFFFFFF"
BLUE = "#FF00A2FF"
YELLOW = "#FFFFD400"
RED = "#FFFF2A2A"

#: No border at all: an `EllipseItem` with a zero stroke. `#00FFFFFF` is the value the driver's own
#: HUD writes on its borderless ellipses (`EllipseColor: "#00FFFFFF"`, `EllipseThickness: 0.0`).
NO_BORDER = "#00FFFFFF"

#: The two that move, and the rim that keeps them readable over every ramp colour and while the LEDs
#: flash. The ghost is violet because amber, which it was, is the ramp's own yellow; both rims are
#: solid black, and the rim is what does the work — `contrast` below is how that was checked.
CAR_PX = 9.0
CAR_COLOUR = "#FFFFFFFF"
GHOST_PX = 9.0
GHOST_COLOUR = "#FF9B4DFF"
MARKER_RIM_COLOUR = "#FF000000"
MARKER_RIM_PX = 1.8

#: How often SimHub is asked to re-evaluate an LED's colour: 20 times a second. The car's shift lights
#: do not move faster than that, and it is the one number that bounds what 174 dots cost.
LED_REFRESH_MS = 50.0

#: The three items of one dot, by the suffix the body's name takes.
BODY = ""
SHIFT = " shift"
GLOSS = " gloss"

_ELLIPSE = "SimHub.Plugins.OutputPlugins.GraphicalDash.Models.EllipseItem, SimHub.Plugins"


# ---------------------------------------------------------------------------------------- the ramp
def _rgba(colour: str) -> tuple[int, int, int, int]:
    body = colour.lstrip("#")
    if len(body) == 6:
        body = "FF" + body
    return (int(body[2:4], 16), int(body[4:6], 16), int(body[6:8], 16), int(body[0:2], 16))


def _mix(one: tuple[int, int, int], other: tuple[int, int, int], share: float) -> tuple[int, int, int]:
    return tuple(int(round(a + (b - a) * share)) for a, b in zip(one, other))       # type: ignore[return-value]


def gradient(binding: dict, value: float) -> str:
    """The colour a mode-4 colour binding gives at `value`, as `#AARRGGBB`.

    This is the ramp **read out of the binding itself** — its three colours, its three stop values —
    and interpolated the way SimHub's colour fade does: straight lines between the stops, clamped
    outside the ends. Everything that draws a dot (the mock-ups, the tests) goes through here, so the
    picture and the file cannot describe different ramps: if the stops in the file change, the picture
    changes with them, because it was drawn from them.

    The alpha of the three stops is carried through the same interpolation, which is what lets a ramp
    fade an element out; the LEDs' own stops are all opaque.
    """
    stops = [(float(binding["StartColorValue"]), _rgba(binding["StartColor"]))]
    if binding.get("EnableMiddleColor"):
        stops.append((float(binding["MiddleColorValue"]), _rgba(binding["MiddleColor"])))
    stops.append((float(binding["EndColorValue"]), _rgba(binding["EndColor"])))
    stops.sort(key=lambda stop: stop[0])
    if value <= stops[0][0]:
        picked = stops[0][1]
    elif value >= stops[-1][0]:
        picked = stops[-1][1]
    else:
        picked = stops[0][1]
        for (low, low_colour), (high, high_colour) in zip(stops, stops[1:]):
            if low <= value <= high:
                span = high - low
                share = 0.0 if span <= 0 else (value - low) / span
                red, green, blue, alpha = (int(round(a + (b - a) * share))
                                           for a, b in zip(low_colour, high_colour))
                return f"#{alpha:02X}{red:02X}{green:02X}{blue:02X}"
    red, green, blue, alpha = picked
    return f"#{alpha:02X}{red:02X}{green:02X}{blue:02X}"


def ramp(value: float) -> str:
    """The same ramp as it is written into the file, for a value, without reading a binding."""
    return gradient(_ramp_binding(formulas.led_stage()), value)


def _relative_luminance(colour: str) -> float:
    """WCAG 2.1 relative luminance of one `#AARRGGBB` colour, ignoring its alpha."""
    channels = []
    for channel in _rgba(colour)[:3]:
        value = channel / 255.0
        channels.append(value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast(one: str, other: str) -> float:
    """The contrast ratio between two colours, WCAG 2.1: 1 : 1 for the same colour, 21 : 1 for black
    and white.

    Used for the one thing about the LEDs that can be measured rather than judged: whether the car's
    dot and the ghost's dot still stand out from a lit LED, and from each other, in every state the
    ramp can be in. The rim is what does most of that work, which is why the rim's own ratios are in
    the same table.
    """
    first, second = _relative_luminance(one), _relative_luminance(other)
    light, dark = max(first, second), min(first, second)
    return (light + 0.05) / (dark + 0.05)


# --------------------------------------------------------------------------------------- the items
def _binding(expression: str, target: str) -> dict:
    return {"Formula": {"Expression": expression}, "Mode": 2, "TargetPropertyName": target}


def _ramp_binding(expression: str, target: str = "FillColor") -> dict:
    """A colour that fades along a three-stop ramp as `expression` moves between the stop values.

    The shape is the driver's own HUD's, key for key: its `Dial Gauge RPM` binds exactly these ten
    keys to `RadialGaugeColor` with `Mode: 4`, `EnableMiddleColor: true` and a `MiddleColorValue`
    between the two ends. The stops here are `formulas.LED_WHITE`, `LED_BLUE` and `LED_YELLOW`, so
    the same number that chooses a colour in the file chooses one in the mock-up.
    """
    return {
        "Formula": {"Expression": expression},
        "StartColor": WHITE,
        "EnableMiddleColor": True,
        "MiddleColor": BLUE,
        "MiddleColorValue": formulas.LED_BLUE,
        "EndColor": YELLOW,
        "StartColorValue": formulas.LED_WHITE,
        "EndColorValue": formulas.LED_YELLOW,
        "Mode": 4,
        "TargetPropertyName": target,
    }


def _ellipse(name: str, left: float, top: float, size: float, colour: str, *,
             bindings: dict | None = None, visible: bool = True, blink: bool = False,
             rim: str = NO_BORDER, thickness: float = 0.0,
             refresh: float = LED_REFRESH_MS) -> dict:
    """One `EllipseItem`, with the keys every ellipse in the installed dashboards carries.

    `FillColor` is written even when a binding overrides it: that is the colour the item is stored
    with, it is what the dashboard shows in SimHub's designer, and it is what the preview picture
    beside the file is drawn from — so it is white for the LED body (the rest state) and plain red for
    the shift LED, which is hidden until the car is at its shift point.
    """
    item = {
        "$type": _ELLIPSE,
        "FillColor": colour,
        "EllipseColor": rim,
        "EllipseThickness": float(thickness),
        "BackgroundColor": "#00FFFFFF",
        "Height": round(float(size), 3),
        "Left": round(float(left), 3),
        "Top": round(float(top), 3),
        "Visible": bool(visible),
        "Width": round(float(size), 3),
        "IsEffectiveDelayConstrainer": False,
        "IsFreezed": False,
        "Name": name,
        "RenderingSkip": 0,
        "MinimumRefreshIntervalMS": float(refresh),
    }
    if blink:
        item["BlinkEnabled"] = True
    if bindings:
        item["Bindings"] = bindings
    return item


def _dot(name: str, x: float, y: float) -> list[dict]:
    """The three items of one outline LED, centred on `(x, y)`."""
    half = LED_PX / 2.0
    body = _ellipse(name, x - half, y - half, LED_PX, WHITE,
                    bindings={"FillColor": _ramp_binding(formulas.led_stage())})
    shift = _ellipse(f"{name}{SHIFT}", x - half, y - half, LED_PX, RED,
                     bindings={"Visible": _binding(formulas.led_shift_now(), "Visible"),
                               "BlinkEnabled": _binding(formulas.blink_switch(formulas.led_over_limit()),
                                                        "BlinkEnabled")},
                     visible=False)
    gloss = _ellipse(f"{name}{GLOSS}", x - half + GLOSS_LEFT_PX, y - half + GLOSS_TOP_PX,
                     GLOSS_PX, GLOSS_COLOUR, refresh=0.0)
    return [body, shift, gloss]


def _marker(name: str, x_name: str, y_name: str, *, size: float, colour: str) -> dict:
    """One moving dot, placed by the two pixels Sim Coach publishes for it.

    A number Sim Coach does not have is `null`, and a null is not a position: the dot is hidden by
    `!isnull(...)` and its corner falls back to 0 so the formula has a number to return either way.
    """
    half = size / 2.0
    return _ellipse(
        name, 0.0, 0.0, size, colour, visible=False, rim=MARKER_RIM_COLOUR,
        thickness=MARKER_RIM_PX,
        bindings={
            "Left": _binding(formulas.pixel_offset(f"[{formulas.PLUGIN}.{x_name}]", half), "Left"),
            "Top": _binding(formulas.pixel_offset(f"[{formulas.PLUGIN}.{y_name}]", half), "Top"),
            "Visible": _binding(f"!isnull([{formulas.PLUGIN}.{x_name}])", "Visible"),
        })


def map_items(projection: map_view.Projection,
              spacing_px: float = map_view.DOT_SPACING_PX) -> list[dict]:
    """The whole map element: the outline's LEDs, then the ghost, then the car on top.

    The outline is static geometry — no dot is moved by a formula — and every one of them reads the
    same two expressions. The two dots that move read four numbers the feed works out (`MapLiveX`,
    `MapLiveY`, `MapGhostX`, `MapGhostY`).
    """
    items: list[dict] = []
    for index, (x, y) in enumerate(projection.outline_dots(spacing_px)):
        items.extend(_dot(f"Track{index:03d}", x, y))
    items.append(_marker("Ghost", "MapGhostX", "MapGhostY", size=GHOST_PX, colour=GHOST_COLOUR))
    items.append(_marker("Live", "MapLiveX", "MapLiveY", size=CAR_PX, colour=CAR_COLOUR))
    return items


#: How many outline dots the one map overlay has room for; `MapDot1X` … `MapDot216Y` in the plugin and
#: `MAP_DOT_SLOTS` in `core.overlay_feed`, which sends the current track's outline.
FOLLOW_SLOTS = 216


def _follow_dot(number: int) -> list[dict]:
    """One outline LED slot of the map that follows the track: placed by the two pixels Sim Coach
    sends for this slot (`MapDot<n>X`, `MapDot<n>Y`), hidden when the track does not use it."""
    x = f"[{formulas.PLUGIN}.MapDot{number}X]"
    y = f"[{formulas.PLUGIN}.MapDot{number}Y]"
    half = LED_PX / 2.0
    have = f"!isnull({x})"
    name = f"Track{number:03d}"

    def place(offset_x: float, offset_y: float) -> dict:
        return {"Left": _binding(formulas.pixel_offset(x, offset_x), "Left"),
                "Top": _binding(formulas.pixel_offset(y, offset_y), "Top")}

    body = _ellipse(name, 0.0, 0.0, LED_PX, WHITE, visible=False,
                    bindings={**place(half, half), "Visible": _binding(have, "Visible"),
                              "FillColor": _ramp_binding(formulas.led_stage())})
    shift = _ellipse(f"{name}{SHIFT}", 0.0, 0.0, LED_PX, RED, visible=False,
                     bindings={**place(half, half),
                               "Visible": _binding(formulas.led_slot_shift_now(x), "Visible"),
                               "BlinkEnabled": _binding(formulas.blink_switch(formulas.led_over_limit()),
                                                        "BlinkEnabled")})
    gloss = _ellipse(f"{name}{GLOSS}", 0.0, 0.0, GLOSS_PX, GLOSS_COLOUR, visible=False, refresh=500.0,
                     bindings={**place(half - GLOSS_LEFT_PX, half - GLOSS_TOP_PX),
                               "Visible": _binding(have, "Visible")})
    return [body, shift, gloss]


def follow_items(slots: int = FOLLOW_SLOTS) -> list[dict]:
    """The one map overlay: `slots` LED slots placed by Sim Coach for whatever track the game is on,
    then the ghost, then the car on top."""
    items: list[dict] = []
    for number in range(1, slots + 1):
        items.extend(_follow_dot(number))
    items.append(_marker("Ghost", "MapGhostX", "MapGhostY", size=GHOST_PX, colour=GHOST_COLOUR))
    items.append(_marker("Live", "MapLiveX", "MapLiveY", size=CAR_PX, colour=CAR_COLOUR))
    return items


def check_items(items: list[dict]) -> None:
    """Nothing about the element is bigger than it was: every item fits inside 3.2 px or is a marker.

    Called by the generator before it writes, so the rule holds for every track it is asked to bake,
    and by the test so a future edit that grows a dot fails here rather than on the rig.
    """
    for item in items:
        name = item.get("Name", "")
        limit = CAR_PX if name in ("Live", "Ghost") else LED_PX
        for side in ("Width", "Height"):
            if side not in item:
                raise ValueError(f"{name} has no {side}: SimHub needs both, and so does anyone reading")
            if float(item[side]) > limit + 1e-9:
                raise ValueError(f"{name}'s {side} is {float(item[side]):g} px, more than the {limit:g} px "
                                 f"it is allowed")
