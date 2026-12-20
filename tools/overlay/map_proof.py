"""Draw the map's LEDs, at 100 % and 200 %, over the rig's own bright and dark frames, and measure.

    python tools/overlay/map_proof.py --out mockups/map-led
    python tools/overlay/map_proof.py --out mockups/map-led --laps <a drive's laps folder>

This is a proof and a mock-up, not something the app runs. It reads **the shipped dashboard file**, not
this tree's idea of it: the outline's geometry comes from SimHub's own map file through
`core.map_view`, and every colour it draws comes from a binding inside `Sim Coach map.djson` — the
LED's three-stop ramp and the red shift LED's `Visible` expression are read out of the file, evaluated
in the state of the world named beside each frame, and drawn. So a picture cannot say anything the file
does not: if a stop or an expression changes, the picture changes with it or the run fails.

The frames are the states the driver asked for: white below the first shift light, blue at it, the climb
between the two lights, yellow at the second, the red flash at the shift point and its other half, and
the pit lane's yellow/blue alternation. Each is drawn over `backdrops/bright.png` and
`backdrops/dark.png` — the rig's own pixels, the same two frames the corner overlays' contrast is
measured on — at 100 % (the overlay's own pixels) and 200 % (what a driver whose overlay is scaled up
sees).

What is measured, and printed: how many items and bindings the file carries, how long one frame takes to
draw at each scale, what the lit dot's own pixels are at 400 %, and the contrast of the car's dot, the
ghost's dot and their rims against every colour the ramp can take.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import map_view                      # noqa: E402  (after the path, on purpose)
from tools.overlay import formulas, led, ncalc  # noqa: E402

#: The shipped map dashboard: the one map that follows the track. Its 216 LED slots are placed by
#: Sim Coach (`MapDot1X` … `MapDot216Y`); the proof draws the first slot's items over the outline of
#: the map file it is given, so the picture and the numbers come from the same file.
SHIPPED = ROOT / "simhub" / "overlay" / "Sim Coach map.djson"
BACKDROPS = Path(__file__).resolve().parent / "backdrops"

#: The colours the ramp is asked to produce for the contrast table: its three stops and the middle of
#: the blue-to-yellow climb, which is what the dots are for most of a gear.
RAMP_POSITIONS = ((0.0, "white"), (formulas.LED_BLUE, "azure"),
                  ((formulas.LED_BLUE + formulas.LED_YELLOW) / 2, "green"),
                  (formulas.LED_YELLOW, "yellow"))


#: One state of the world the frames are drawn in: the game's own rev limit (12 600 rpm on the sample
#: car) and one rev number each, against the steps the shipped file carries — white below 80 %, blue
#: from 80 %, yellow from 88 %, the red LED steady from 95 % and flashing at the limit. `red` is the
#: red LED's half of the flash: `None` asks the file's own `Visible` expression, `False` is the half
#: SimHub draws between two of them. The first map slot is in use (`MapDot1X`), so its LED is drawn.
@dataclass(frozen=True)
class Frame:
    name: str
    means: str
    values: dict
    red: bool | None = None
    stage: float | None = None


def frames() -> tuple[Frame, ...]:
    base = {"DataCorePlugin.GameData.NewData.MaxRpm": 12600.0,
            "DataCorePlugin.GameData.NewData.CarSettings_RedLineRPM": 8600.0,
            "DataCorePlugin.GameData.NewData.CarSettings_RPMRedLineReached": 0.0,
            "DataCorePlugin.GameData.NewData.IsInPitLane": False,
            "SimCoachOverlay.MapDot1X": 10.0, "SimCoachOverlay.MapDot1Y": 10.0}

    def revs(rpm: float, **extra) -> dict:
        return dict(base, **{"DataCorePlugin.GameData.NewData.Rpms": rpm}, **extra)

    return (
        Frame("idle", "white, below 80 % of the rev limit", revs(3000.0)),
        Frame("blue", "blue from 80 % of the rev limit", revs(10080.0)),
        Frame("yellow", "yellow from 88 % of the rev limit", revs(11088.0)),
        Frame("red-steady", "the red LED from 95 % of the rev limit, steady", revs(11970.0)),
        Frame("red-flash-on", "the red LED at the limit, on the lit half of the flash", revs(12600.0)),
        Frame("red-flash-off", "the same instant on the flash's other half", revs(12600.0), red=False),
        Frame("pit-yellow", "in the pit lane, the yellow half of the alternation",
              revs(3000.0, **{"DataCorePlugin.GameData.NewData.IsInPitLane": True})),
        Frame("pit-blue", "in the pit lane, the blue half of the alternation",
              revs(3000.0, **{"DataCorePlugin.GameData.NewData.IsInPitLane": True}), red=False,
              stage=formulas.LED_BLUE),
        Frame("no-limit", "no rev limit known: white, and never red",
              revs(9000.0, **{"DataCorePlugin.GameData.NewData.MaxRpm": 0.0,
                              "DataCorePlugin.GameData.NewData.CarSettings_RedLineRPM": 0.0})),
    )


# ---------------------------------------------------------------------------------------- the file
def shipped() -> dict:
    """The dashboard as it ships, so the pictures are drawn from the file and not from this module."""
    return json.loads(SHIPPED.read_text(encoding="utf-8-sig"))


def led_items(document: dict) -> tuple[dict, dict, dict]:
    """The first slot's three items: the LED body, the red shift LED over it, and the gloss."""
    items = document["Screens"][0]["Items"]
    body = next(item for item in items if item["Name"] == "Track001")
    shift = next(item for item in items if item["Name"] == "Track001" + led.SHIFT)
    gloss = next(item for item in items if item["Name"] == "Track001" + led.GLOSS)
    return body, shift, gloss


def stage_of(body: dict, values: dict) -> float:
    """Where on the ramp the file's own `FillColor` expression puts the car, in a state of the world."""
    expression = body["Bindings"]["FillColor"]["Formula"]["Expression"]
    number = ncalc.evaluate(expression, values)
    if not isinstance(number, (int, float)) or isinstance(number, bool):
        raise SystemExit(f"the LED's colour expression gave {number!r}, which is not a number")
    return float(number)


def red_of(shift: dict, values: dict) -> bool:
    """Whether the file's own `Visible` expression shows the red LED in that state."""
    expression = shift["Bindings"]["Visible"]["Formula"]["Expression"]
    return ncalc.shows(expression, values, "Visible") == "shown"


def blink_of(shift: dict, values: dict) -> bool:
    """Whether the file's own `BlinkEnabled` expression flashes the red LED in that state."""
    expression = shift["Bindings"]["BlinkEnabled"]["Formula"]["Expression"]
    return bool(ncalc.evaluate(expression, values))


# -------------------------------------------------------------------------------------- the drawing
def _rgba(colour: str) -> tuple[int, int, int, int]:
    body = colour.lstrip("#")
    if len(body) == 6:
        body = "FF" + body
    return (int(body[2:4], 16), int(body[4:6], 16), int(body[6:8], 16), int(body[0:2], 16))


def backdrop(name: str, size: tuple[int, int]) -> Image.Image:
    """One of the rig's own frames, tiled to the overlay's size: every pixel is a photographed pixel."""
    picture = Image.open(BACKDROPS / f"{name}.png").convert("RGBA")
    canvas = Image.new("RGBA", size, (0, 0, 0, 0))
    for x in range(0, size[0], picture.width):
        for y in range(0, size[1], picture.height):
            canvas.paste(picture, (x, y))
    return canvas


def _dot(pen: ImageDraw.ImageDraw, cx: float, cy: float, size: float, fill) -> None:
    half = size / 2.0
    pen.ellipse([cx - half, cy - half, cx + half, cy + half], fill=fill)


def _marker(pen: ImageDraw.ImageDraw, cx: float, cy: float, size: float, colour: str) -> None:
    """One of the two that move: a bright core inside a solid black rim, the shape `led.py` writes."""
    half = size / 2.0
    pen.ellipse([cx - half, cy - half, cx + half, cy + half], fill=_rgba(led.MARKER_RIM_COLOUR))
    inner = max(0.5, half - led.MARKER_RIM_PX * (size / led.CAR_PX))
    pen.ellipse([cx - inner, cy - inner, cx + inner, cy + inner], fill=_rgba(colour))


def draw_frame(projection: map_view.Projection, *, scale: float, body: dict, shift: dict, gloss: dict,
               stage: float, red: bool, live: float | None, ghost: float | None,
               halo: bool = False) -> Image.Image:
    """One frame of the map element at `scale` times the overlay's own pixels, on nothing.

    The order is the file's order: the LED body, the red LED over it, the gloss over both, and the two
    markers after every dot — the same layering `led.map_items` writes.
    """
    size = (int(round(map_view.MAP_SIZE[0] * scale)), int(round(map_view.MAP_SIZE[1] * scale)))
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    colour = led.gradient(body["Bindings"]["FillColor"], stage)
    if halo:
        #: not in the file: the same dot with a soft edge, for the comparison the report asks for. The
        #: colour is spread over twice the dot's own size and blurred, the way a glow would be.
        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        pen = ImageDraw.Draw(layer)
        radius = map_view.DOT_SPACING_PX * scale * 0.5
        for x, y in projection.outline_dots():
            cx, cy = x * scale, y * scale
            pen.ellipse([cx - radius, cy - radius, cx + radius, cy + radius],
                        fill=_rgba(colour)[:3] + (110,))
        image = Image.alpha_composite(image, layer.filter(ImageFilter.GaussianBlur(radius * 0.6)))
    #: one layer per kind of item, as a dashboard's layer tree would have it, and one composite each —
    #: not a composite per dot, which is what the first draft of this file did and what it measured.
    half = 1.6
    for layer_of, colour_of in ((body, colour), (shift, shift["FillColor"]), (gloss, gloss["FillColor"])):
        if layer_of is shift and not red:
            continue
        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        pen = ImageDraw.Draw(layer)
        width = float(layer_of["Width"]) * scale
        for x, y in projection.outline_dots():
            cx, cy = x * scale, y * scale
            if layer_of is gloss:
                cx -= (half - led.GLOSS_LEFT_PX - float(gloss["Width"]) / 2.0) * scale
                cy -= (half - led.GLOSS_TOP_PX - float(gloss["Height"]) / 2.0) * scale
            _dot(pen, cx, cy, width, _rgba(colour_of))
        image.alpha_composite(layer)
    for fraction, marker_px, colour in ((ghost, led.GHOST_PX, led.GHOST_COLOUR),
                                        (live, led.CAR_PX, led.CAR_COLOUR)):
        if fraction is None:
            continue
        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        x, y = projection.at(fraction)
        _marker(ImageDraw.Draw(layer), x * scale, y * scale, marker_px * scale, colour)
        image.alpha_composite(layer)
    return image


def strip(pictures: list[Image.Image]) -> Image.Image:
    width = sum(picture.width for picture in pictures)
    height = max(picture.height for picture in pictures)
    sheet = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    x = 0
    for picture in pictures:
        sheet.paste(picture, (x, 0))
        x += picture.width
    return sheet


# -------------------------------------------------------------------------------------- the laps
def _laps(folder: Path):
    """The car's lap and the reference out of a recorded drive: the first whole lap, and the quickest."""
    from core import overlay_feed as feed

    notes: list[str] = []
    curves = []
    for path in sorted(folder.glob("lap_*")):
        number = int("".join(character for character in path.stem if character.isdigit()) or 0)
        curve = feed.Curve.from_store(path, number)
        if curve is None:
            notes.append(f"{path.name}: no rows")
            continue
        if curve.last_m is None or curve.last_m < 25389.0 * 0.97:
            notes.append(f"{path.name}: covers only {curve.last_m or 0:.0f} m")
            continue
        curves.append(curve)
    if not curves:
        return None, None, notes or ["no whole lap in this folder"]
    car = curves[0]
    reference = min(curves, key=lambda curve: curve.time_s or float("inf"))
    notes.append(f"car: lap {car.number} {car.time_s:.3f} s; reference: lap {reference.number} "
                 f"{reference.time_s:.3f} s of {len(curves)} whole laps")
    return car, reference, notes


# --------------------------------------------------------------------------------------- the run
def _hex(rgba) -> str:
    return "#{:02X}{:02X}{:02X}{:02X}".format(rgba[3], rgba[0], rgba[1], rgba[2])


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True)
    parser.add_argument("--map", default="", help="the .shtl to read (default: found by length)")
    parser.add_argument("--length", type=float, default=25389.482421875)
    parser.add_argument("--laps", default="", help="a drive's laps folder, for a real ghost")
    args = parser.parse_args(argv)

    document = shipped()
    body, shift, gloss = led_items(document)
    items = document["Screens"][0]["Items"]
    measured: dict = {
        "file": SHIPPED.name,
        "bytes": SHIPPED.stat().st_size,
        "items": len(items),
        "bindings": sum(len(item.get("Bindings") or {}) for item in items),
        "leds": len([item for item in items if item["Name"].startswith("Track")
                     and not item["Name"].endswith((led.SHIFT, led.GLOSS))]),
        "slots": led.FOLLOW_SLOTS,
        "led_size_px": float(body["Width"]),
        "gloss_size_px": float(gloss["Width"]),
        "refresh_ms": float(body["MinimumRefreshIntervalMS"]),
        "expression_characters": {
            "colour": len(body["Bindings"]["FillColor"]["Formula"]["Expression"]),
            "shift": len(shift["Bindings"]["Visible"]["Formula"]["Expression"]),
        },
    }

    track = map_view.read_shtl(args.map) if args.map else None
    if track is None:
        found = map_view.find_for_length(args.length)
        if found is None:
            print(f"no map file for {args.length} m: set SIMCOACH_SIMHUB_MAPS or pass --map")
            return 2
        track = map_view.read_shtl(found)
    projection = map_view.project(track, map_view.MAP_BOX)
    measured["map"] = map_view.describe(projection)

    live, ghost = 0.18, 0.12
    notes: list[str] = []
    if args.laps:
        car, reference, lap_notes = _laps(Path(args.laps))
        notes.extend(lap_notes)
        if car is not None and reference is not None:
            clock = car.time_at(live * args.length)
            at = None if clock is None else reference.distance_at(clock)
            if at is not None:
                ghost = at / args.length
            notes.append("no clock at that distance" if clock is None else
                         f"car at {live:.2f} of the lap, clock {clock:.2f} s, ghost at {ghost:.3f}")
    else:
        notes.append("no laps given: the two dots are placed at 0.18 and 0.12 of the lap, so the "
                     "picture shows geometry only")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    states = frames()
    drawn: dict[str, dict] = {}
    for frame in states:
        values = dict(frame.values)
        stage = frame.stage if frame.stage is not None else stage_of(body, values)
        red = red_of(shift, values) if frame.red is None else frame.red
        drawn[frame.name] = {"means": frame.means, "stage": round(stage, 4),
                             "colour": led.gradient(body["Bindings"]["FillColor"], stage),
                             "red": red, "blink": blink_of(shift, values)}
    measured["frames"] = drawn

    # 100 % and 200 %, over the rig's bright frame and its dark one: one row of every state.
    for name in ("bright", "dark"):
        for scale in (1.0, 2.0):
            pictures = [draw_frame(projection, scale=scale, body=body, shift=shift, gloss=gloss,
                                   stage=drawn[frame.name]["stage"], red=drawn[frame.name]["red"],
                                   live=live, ghost=ghost) for frame in states]
            row = strip(pictures)
            over = backdrop(name, row.size)
            over.alpha_composite(row)
            over.save(out / f"led-{name}-{int(scale * 100)}.png")

    # 400 %: the four key states, and each of them again with a soft halo for the comparison.
    detail = 4.0
    tiles = []
    for frame in ("idle", "blue", "yellow", "red-flash-on"):
        for halo in (False, True):
            tile = draw_frame(projection, scale=detail, body=body, shift=shift, gloss=gloss,
                              stage=drawn[frame]["stage"], red=drawn[frame]["red"],
                              live=None, ghost=None, halo=halo)
            tiles.append(tile.crop((int(60 * detail), int(60 * detail),
                                    int(160 * detail), int(120 * detail))))
    row = strip(tiles)
    over = backdrop("dark", row.size)
    over.alpha_composite(row)
    over.save(out / "led-detail-400.png")

    # The two dots that move, over every colour the ramp can take, at 400 %.
    tiles = []
    for position, _ in RAMP_POSITIONS:
        tile = Image.new("RGBA", (200, 120), _rgba(led.gradient(body["Bindings"]["FillColor"], position)))
        for index, colour in enumerate((led.GHOST_COLOUR, led.CAR_COLOUR)):
            _marker(ImageDraw.Draw(tile), 50.0 + index * 100.0, 60.0, led.CAR_PX * 4.0, colour)
        tiles.append(tile)
    strip(tiles).save(out / "led-markers.png")

    # What the drawing itself costs: one frame, median of seven, at each scale.
    timings: dict[str, dict] = {}
    for scale in (1.0, 2.0, 4.0):
        times = []
        for _ in range(7):
            start = time.perf_counter()
            draw_frame(projection, scale=scale, body=body, shift=shift, gloss=gloss,
                       stage=drawn["red-flash-on"]["stage"], red=True, live=live, ghost=ghost)
            times.append((time.perf_counter() - start) * 1000.0)
        median = statistics.median(times)
        timings[f"{int(scale * 100)}%"] = {"median_ms": round(median, 2), "items": len(items),
                                          "per_item_us": round(median * 1000.0 / len(items), 1)}
    measured["draw_cost"] = timings

    # What one dot's own pixels are at 400 %: the body's edge, and the pixel the gloss sits on.
    pixels: dict[str, dict] = {}
    first = projection.outline_dots()[0]
    for frame in states:
        picture = draw_frame(projection, scale=detail, body=body, shift=shift, gloss=gloss,
                             stage=drawn[frame.name]["stage"], red=drawn[frame.name]["red"],
                             live=None, ghost=None)
        cx, cy = first[0] * detail, first[1] * detail
        #: the dot's own pixels, in the map's units times the scale: one inside the body and away from
        #: the gloss, and one on the gloss itself — the body's centre less the same offset `led.py`
        #: places the gloss at, which is where the light would catch a glass bead.
        pixels[frame.name] = {
            "body": _hex(picture.getpixel((int(round(cx + 0.9 * detail)), int(round(cy + 0.9 * detail))))),
            "gloss": _hex(picture.getpixel((int(round(cx - 0.6 * detail)), int(round(cy - 0.7 * detail))))),
        }
    measured["dot_pixels_at_400_percent"] = pixels

    # The one thing about the dots that can be measured rather than judged.
    measured["contrast"] = {}
    for marker_name, colour in (("car", led.CAR_COLOUR), ("ghost", led.GHOST_COLOUR)):
        measured["contrast"][marker_name] = {
            "core": {label: round(led.contrast(led.gradient(body["Bindings"]["FillColor"], position),
                                               colour), 2)
                     for position, label in RAMP_POSITIONS},
            "rim": {label: round(led.contrast(led.gradient(body["Bindings"]["FillColor"], position),
                                              led.MARKER_RIM_COLOUR), 2)
                    for position, label in RAMP_POSITIONS},
        }
    measured["contrast"]["car"]["core_vs_ghost"] = round(led.contrast(led.CAR_COLOUR,
                                                                     led.GHOST_COLOUR), 2)

    (out / "measurements.json").write_text(json.dumps(measured, indent=1), encoding="utf-8",
                       newline="\n")
    print(json.dumps(measured, indent=1))
    for note in notes:
        print(note)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
