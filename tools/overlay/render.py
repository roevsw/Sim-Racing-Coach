"""Draw a dashboard file the way SimHub would, for the preview picture and for checking.

    python -m tools.overlay.render                      # simhub/overlay/<name>.djson.png
    python -m tools.overlay.render --backdrop bright    # the same, over a photographed backdrop
    python -m tools.overlay.render --out <dir> --suffix -bright --backdrop bright

What this gets right: the item's box, its alignment, its type size, its alpha, its shadow, the width a
bar's formula gives it, the row a bound mark is drawn at, and whether a run is shown at all — those last
two by evaluating the `Width`, `Top` and `Visible` formulas with `expr.py` rather than guessing from the
property names.

What it does not get right, and must not be read as if it did: **the fonts are not the rig's.**
Consolas and Segoe UI are Windows fonts; the closest fonts on this machine are used instead (DejaVu
Sans Mono and DejaVu Sans), which are wider, so a picture drawn here needs slightly more room than the
real one. SimHub's shadow is a WPF effect with a direction and a depth; here it is a centred blurred
copy of the glyphs. The rig's screenshot is the only thing that shows the real thing.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

try:                                          # `python -m tools.overlay.*`
    from . import expr
except ImportError:                            # run as a script
    import expr

OVERLAYS = Path("simhub") / "overlay"
BACKDROPS = Path(__file__).resolve().parent / "backdrops"
FONTS = {
    ("Consolas", True): "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    ("Consolas", False): "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    ("Segoe UI", True): "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ("Segoe UI", False): "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
}

#: The trace's sample window: the speed each column stands for, this lap's and the reference lap's, in
#: km/h. A plausible Kallenhard — braking from 250 to 133 and driving out again — and not a measured
#: one; the reference is quicker through the middle, which is what the two lines are for. The last
#: three columns are ahead of the car, where this lap has no speed yet.
TRACE_LIVE_KMH = (250, 248, 246, 241, 214, 168, 141, 133, 136, 150, 166, 179, 191, 206, 221, None,
                  None, None)
TRACE_REFERENCE_KMH = (252, 250, 247, 239, 205, 156, 137, 131, 134, 148, 165, 178, 190, 204, 218,
                       231, 240, 246)


def _trace_sample() -> dict:
    """The sample window as the pixels the dashboard binds, worked out the way the feed works them out.

    The scale is the window's own fastest rounded up to the feed's step, and a pixel is
    `(1 - speed / scale) * (height - rim)`: the same arithmetic as
    `core/overlay_feed.trace_block`, done here on made-up speeds so the preview shows a trace.
    """
    height, rim, step = 62, 5, 25.0
    scale = math.ceil(max(TRACE_REFERENCE_KMH) / step) * step
    span = float(height - rim)
    sample = {}
    for word, speeds in (("Live", TRACE_LIVE_KMH), ("Ref", TRACE_REFERENCE_KMH)):
        for index, speed in enumerate(speeds, start=1):
            sample[f"SimCoachOverlay.Trace{word}{index}"] = (
                None if speed is None else int(round((1.0 - speed / scale) * span)))
    return sample


#: A frame with every reading present: the corner and the numbers the rig's own screenshots show, and
#: the gear not at the limit. It is a sample of what the car sends, not a measurement of it.
DRIVING = {
    "DataCorePlugin.GameData.NewData.SpeedKmh": 252.4,
    "DataCorePlugin.GameData.NewData.Gear": "5",
    "DataCorePlugin.GameData.NewData.IsInPitLane": 0,
    "DataCorePlugin.GameData.NewData.IsInPit": 0,
    "DataCorePlugin.GameData.NewData.PitLimiterOn": 0,
    "DataCorePlugin.GameData.NewData.CarSettings_RPMRedLineReached": 0,
    "SimCoachOverlay.GearHint": 2,
    "SimCoachOverlay.CornerName": "KALLENHARD 1",
    "SimCoachOverlay.CornerDirection": "left",
    "SimCoachOverlay.CornerToEntryM": 95.0,
    "SimCoachOverlay.CornerToExitM": 113.0,
    "SimCoachOverlay.CornerEntryKmh": 146.0,
    "SimCoachOverlay.CornerNote": "",
    "SimCoachOverlay.DeltaBest": 0.87,
    "SimCoachOverlay.BrakeInM": 97.0,
    "SimCoachOverlay.IsLive": True,
    "SimCoachOverlay.Recording": True,
    "SimCoachOverlay.Sentence": "",
    "SimCoachOverlay.State": "recording",
    #: the map's two dots, in the map element's own pixels: the car at a point on the outline and the
    #: ghost a little ahead of it, so the preview shows what the driver sees mid-lap
    "SimCoachOverlay.MapLiveX": 42.8,
    "SimCoachOverlay.MapLiveY": 34.0,
    "SimCoachOverlay.MapGhostX": 42.3,
    "SimCoachOverlay.MapGhostY": 33.4,
    "SimCoachOverlay.MapGhostLap": 1,
    "SimCoachOverlay.MapGhostFinished": False,
    #: the three pedals as SimHub sends them — percentages, 0 to 100 — at the moment the corner is 95 m
    #: away: off the throttle, hard on the brake, the clutch out
    "DataCorePlugin.GameData.NewData.Throttle": 12.0,
    "DataCorePlugin.GameData.NewData.Brake": 84.0,
    "DataCorePlugin.GameData.NewData.Clutch": 0.0,
    #: the trace: a window of 310 m around the car, this lap in `TraceLive*` and the reference in
    #: `TraceRef*`, in the pixels `core/overlay_feed.trace_block` publishes for it. The shape is
    #: Kallenhard's — 250 km/h down to 133 and out again — and the reference is a little quicker
    #: through the middle, which is the picture the driver reads. Columns ahead of the car have no
    #: value for this lap, which is what the feed sends and what the dashboard hides.
    **_trace_sample(),
}
#: In the pit lane with the limiter off: the corner readings and the hint have nothing to say there.
PIT_LANE = {"DataCorePlugin.GameData.NewData.IsInPitLane": 1,
            "SimCoachOverlay.CornerName": None, "SimCoachOverlay.CornerDirection": None,
            "SimCoachOverlay.CornerToEntryM": None, "SimCoachOverlay.CornerEntryKmh": None,
            "SimCoachOverlay.DeltaBest": None, "SimCoachOverlay.BrakeInM": None,
            "SimCoachOverlay.GearHint": None}
#: Gear at the rev limit: the drive's own numbers, 12 600 rpm and over it.
REDLINE = {"DataCorePlugin.GameData.NewData.Rpms": 12800.0,
           "DataCorePlugin.GameData.NewData.MaxRpm": 12600.0,
           "DataCorePlugin.GameData.NewData.CarSettings_RPMRedLineReached": 1}
#: A gear that did not take: neutral, the clutch out, the car rolling.
MISSED = {"DataCorePlugin.GameData.NewData.Gear": "N",
          "DataCorePlugin.GameData.NewData.Clutch": 0.0,
          "DataCorePlugin.GameData.NewData.SpeedKmh": 120.0}
#: In the pit lane with the limiter on.
LIMITER = dict(PIT_LANE, **{"DataCorePlugin.GameData.NewData.PitLimiterOn": 1})
#: Sim Coach closed: the one line of words the overlay shows when it has news.
CLOSED = {"SimCoachOverlay.IsLive": False, "SimCoachOverlay.Sentence": "SIM COACH CLOSED"}

#: The frames everything is measured and drawn in. Each one is a state the car really has: on the
#: road, in the lane with the limiter off, in the lane with it on, at the rev limit, in neutral with
#: a gear that did not take, and with Sim Coach closed. A run that only exists in one is measured
#: there.
STATES = {"driving": DRIVING, "pit": dict(DRIVING, **PIT_LANE),
          "limiter": dict(DRIVING, **LIMITER), "redline": dict(DRIVING, **REDLINE),
          "missed": dict(DRIVING, **MISSED), "closed": dict(DRIVING, **CLOSED)}


def font(item: dict, size: float) -> ImageFont.FreeTypeFont:
    family = item.get("Font") if item.get("Font") in ("Consolas", "Segoe UI") else "Segoe UI"
    weight = str(item.get("FontWeight") or "Normal")
    bold = weight not in ("Normal", "None")
    return ImageFont.truetype(FONTS[(family, bold)], max(6, int(round(size))))


def colour(text: str) -> tuple[int, int, int, int]:
    text = text.lstrip("#")
    if len(text) == 8:
        return (int(text[2:4], 16), int(text[4:6], 16), int(text[6:8], 16), int(text[0:2], 16))
    if len(text) == 6:
        return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16), 255)
    raise ValueError(f"not a colour: {text!r}")


def visible(item: dict, state: dict) -> bool:
    binding = (item.get("Bindings") or {}).get("Visible")
    if binding is None:
        return bool(item.get("Visible", True))
    return expr.truth(expr.value(binding["Formula"]["Expression"], state))


def shown(item: dict, state: dict) -> str:
    binding = (item.get("Bindings") or {}).get("Text")
    if binding is None:
        return ""
    return expr.words(expr.value(binding["Formula"]["Expression"], state))


def text_colour(item: dict, state: dict) -> tuple[int, int, int, int]:
    binding = (item.get("Bindings") or {}).get("TextColor")
    if binding is None or binding.get("Mode") != 4:
        return colour(item.get("TextColor", "#FFFFFFFF"))
    start, end = colour(binding["StartColor"]), colour(binding["EndColor"])
    position = expr.number(expr.value(binding["Formula"]["Expression"], state))
    start_value = float(binding.get("StartColorValue", 0.0))
    end_value = float(binding.get("EndColorValue", 1.0))
    span = end_value - start_value
    mix = 0.0 if span == 0 else min(1.0, max(0.0, (position - start_value) / span))
    return tuple(int(round(a + (b - a) * mix)) for a, b in zip(start, end))


def wrap(pen: ImageDraw.ImageDraw, text: str, typeface, width: float) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = (line + " " + word).strip()
        if pen.textlength(trial, font=typeface) <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def masks(item: dict, state: dict, size: tuple[int, int]) -> tuple[Image.Image, Image.Image]:
    """The run's glyphs, and its shadow, as two alpha masks the size of the whole overlay."""
    mask = Image.new("L", size, 0)
    text = shown(item, state)
    if not text:
        return mask, Image.new("L", size, 0)
    typeface = font(item, float(item.get("FontSize", 12)))
    pen = ImageDraw.Draw(mask)
    box_width = float(item.get("Width", 0))
    box_height = float(item.get("Height", 0))
    lines = wrap(pen, text, typeface, box_width) if item.get("TextWrapping") else [text]
    step = float(item.get("FontSize", 12)) * 1.25
    align = int(item.get("HorizontalAlignment", 0))
    anchor = {0: "lm", 1: "mm", 2: "rm"}[align]
    x = {0: float(item["Left"]), 1: float(item["Left"]) + box_width / 2,
         2: float(item["Left"]) + box_width}[align]
    first = float(item["Top"]) + box_height / 2 - step * (len(lines) - 1) / 2
    for index, line in enumerate(lines):
        pen.text((x, first + index * step), line, font=typeface, fill=255, anchor=anchor)
    if item.get("ShadowBlur") is None:
        return mask, Image.new("L", size, 0)
    blur = max(1.0, float(item["ShadowBlur"]) / 2)
    level = colour(item.get("ShadowColor", "#FF000000"))[3] / 255
    return mask, mask.filter(ImageFilter.GaussianBlur(blur)).point(
        lambda value: int(round(value * level)))


def tiled(backdrop: Image.Image, size: tuple[int, int]) -> Image.Image:
    """The backdrop repeated to fill the overlay: every pixel is a photographed pixel."""
    canvas = Image.new("RGBA", size, (0, 0, 0, 0))
    for x in range(0, size[0], backdrop.width):
        for y in range(0, size[1], backdrop.height):
            canvas.paste(backdrop, (x, y))
    return canvas


def draw(dashboard: dict, state: dict | None = None,
         backdrop: Image.Image | None = None) -> Image.Image:
    state = dict(DRIVING, **(state or {}))
    size = (int(dashboard["BaseWidth"]), int(dashboard["BaseHeight"]))
    image = tiled(backdrop, size) if backdrop is not None else Image.new("RGBA", size, (0, 0, 0, 0))
    for item in dashboard["Screens"][0]["Items"]:
        if not visible(item, state):
            continue
        if item.get("IsRectangleItem"):
            fill = colour(item.get("BackgroundColor", "#00000000"))

            def bound(property_name: str, fallback: float) -> float:
                """A rectangle's own property, or the number its formula gives for this state."""
                entry = (item.get("Bindings") or {}).get(property_name)
                if entry is None:
                    return fallback
                return float(expr.number(expr.value(entry["Formula"]["Expression"], state)))

            box_width = max(1.0, min(bound("Width", float(item.get("Width", 0))),
                                     float(item.get("Width", 0))))
            box_top = bound("Top", float(item.get("Top", 0)))
            layer = Image.new("RGBA", size, (0, 0, 0, 0))
            ImageDraw.Draw(layer).rounded_rectangle(
                [float(item["Left"]), box_top, float(item["Left"]) + box_width,
                 box_top + float(item.get("Height", 0))],
                radius=int(item.get("RadiusTopLeft", 0) or 0), fill=fill)
            image = Image.alpha_composite(image, layer)
            continue
        if "EllipseItem" in item.get("$type", ""):
            #: the map's two dots: an ellipse whose Left/Top are bound to the pixels Sim Coach sends,
            #: and whose fill is the item's own colour — the only ellipse in the shipped files
            def bound(property_name: str, fallback: float) -> float:
                entry = (item.get("Bindings") or {}).get(property_name)
                if entry is None:
                    return fallback
                return float(expr.number(expr.value(entry["Formula"]["Expression"], state)))

            left, top = bound("Left", float(item.get("Left", 0))), bound("Top", float(item.get("Top", 0)))
            box_width, box_height = float(item.get("Width", 0)), float(item.get("Height", 0))
            layer = Image.new("RGBA", size, (0, 0, 0, 0))
            ImageDraw.Draw(layer).ellipse(
                [left, top, left + box_width, top + box_height],
                fill=colour(item.get("FillColor", "#00000000")),
                outline=colour(item.get("EllipseColor", "#00000000")),
                width=max(1, int(item.get("EllipseThickness", 0) or 1)))
            image = Image.alpha_composite(image, layer)
            continue
        red, green, blue, _ = colour(item.get("ShadowColor", "#FF000000"))
        glyphs, shadow = masks(item, state, size)
        layer = Image.new("RGBA", size, (red, green, blue, 0))
        layer.putalpha(shadow)
        image = Image.alpha_composite(image, layer)
        red, green, blue, alpha = text_colour(item, state)
        layer = Image.new("RGBA", size, (red, green, blue, 0))
        layer.putalpha(glyphs.point(lambda value: int(round(value * alpha / 255))))
        image = Image.alpha_composite(image, layer)
    return image


def render(path: Path, out: Path, state: dict | None = None,
           backdrop: Path | None = None) -> Path:
    dashboard = json.loads(path.read_text(encoding="utf-8-sig"))
    picture = draw(dashboard, state,
                   backdrop=Image.open(backdrop).convert("RGBA") if backdrop else None)
    out.parent.mkdir(parents=True, exist_ok=True)
    picture.save(out)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--overlays", default=str(OVERLAYS))
    parser.add_argument("--out", default=str(OVERLAYS), help="where the pictures go")
    parser.add_argument("--backdrop", default=None,
                        help="the name of a picture in backdrops/ to draw over")
    parser.add_argument("--suffix", default="", help="appended to the picture's name")
    args = parser.parse_args(argv)
    overlay_dir, out_dir = Path(args.overlays), Path(args.out)
    backdrop = BACKDROPS / (args.backdrop + ".png") if args.backdrop else None
    if backdrop and not backdrop.exists():
        parser.error(f"no backdrop {backdrop}")
    for path in sorted(overlay_dir.glob("*.djson")):
        # SimHub looks for `<file>.djson.png` beside the dashboard; a mock-up gets a suffix instead.
        name = path.name + ".png" if not args.suffix else path.stem + args.suffix + ".png"
        out = out_dir / name
        print(f"{render(path, out, backdrop=backdrop)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
