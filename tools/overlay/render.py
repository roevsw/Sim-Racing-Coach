"""Draw a dashboard file the way SimHub would, for the preview picture and for checking.

    python -m tools.overlay.render                      # simhub/overlay/<name>.djson.png
    python -m tools.overlay.render --backdrop bright    # the same, over a photographed backdrop
    python -m tools.overlay.render --out <dir> --suffix -bright --backdrop bright

What this gets right: the item's box, its alignment, its type size, its alpha, its shadow, the width a
bar's formula gives it, the row a bound mark is drawn at, and whether a run is shown at all — those last
two by evaluating the `Width`, `Top` and `Visible` formulas with `expr.py` rather than guessing from the
property names.

What it does not get right, and must not be read as if it did: **the fonts are the machine's.** The
renderer looks for SimHub's own faces — Consolas and Segoe UI — first in `SIMCOACH_FONTS`, then in
Windows' own font folder (`%WINDIR%\\Fonts`, `%SystemRoot%\\Fonts`, `C:\\Windows\\Fonts`,
`%LOCALAPPDATA%\\Microsoft\\Windows\\Fonts`), and only where none of those has them falls back to
DejaVu Sans Mono and DejaVu Sans, which are wider, so a picture drawn here then needs slightly more
room than the real one. Which face each one came from is printed by `python -m tools.overlay.render`
and written at the top of `contrast.md`; it is never guessed. SimHub's shadow is a WPF effect with a
direction and a depth; here it is a centred blurred copy of the glyphs. The rig's screenshot is the
only thing that shows the real thing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, PngImagePlugin

try:                                          # `python -m tools.overlay.*`
    from . import expr
except ImportError:                            # run as a script
    import expr

OVERLAYS = Path("simhub") / "overlay"
BACKDROPS = Path(__file__).resolve().parent / "backdrops"

#: The two faces SimHub draws with, and the file name Windows keeps each one under.
WINDOWS_FACES = {
    ("Consolas", True): ("consolab.ttf", "Consolas Bold"),
    ("Consolas", False): ("consola.ttf", "Consolas"),
    ("Segoe UI", True): ("segoeuib.ttf", "Segoe UI Bold"),
    ("Segoe UI", False): ("segoeui.ttf", "Segoe UI"),
}
#: The faces the tree falls back to on a machine without SimHub's own. They are wider than Consolas
#: and Segoe UI, so a picture drawn with them needs slightly more room than the real one.
DEJAVU_FACES = {
    ("Consolas", True): ("DejaVuSansMono-Bold.ttf", "DejaVu Sans Mono Bold"),
    ("Consolas", False): ("DejaVuSansMono.ttf", "DejaVu Sans Mono"),
    ("Segoe UI", True): ("DejaVuSans-Bold.ttf", "DejaVu Sans Bold"),
    ("Segoe UI", False): ("DejaVuSans.ttf", "DejaVu Sans"),
}


@dataclass(frozen=True)
class ResolvedFont:
    """One face the renderer will draw with: which file, from where, and whether it is SimHub's own."""

    family: str
    bold: bool
    file: Path
    name: str
    source: str
    real: bool

    def sentence(self) -> str:
        kind = "SimHub's own face" if self.real else "substitute, not SimHub's face"
        return f"{self.family} {'Bold' if self.bold else 'Regular'}: {self.file.name} ({self.name}) from {self.source} — {kind}"


def _given_folders() -> list[tuple[Path, str]]:
    """`SIMCOACH_FONTS`: one folder or a list separated the way this platform separates paths."""
    given = os.environ.get("SIMCOACH_FONTS", "")
    folders = []
    for part in given.split(os.pathsep) if given else ():
        if part.strip():
            folders.append((Path(part.strip()), "SIMCOACH_FONTS"))
    return folders


def windows_folders() -> list[tuple[Path, str]]:
    """Windows' own font folder, by every name this platform gives it."""
    folders = []
    for variable in ("WINDIR", "SystemRoot"):
        root = os.environ.get(variable)
        if root:
            folders.append((Path(root) / "Fonts", f"%{variable}%\\Fonts"))
    folders.append((Path(r"C:\Windows\Fonts"), "C:\\Windows\\Fonts"))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        folders.append((Path(local) / "Microsoft" / "Windows" / "Fonts",
                        "%LOCALAPPDATA%\\Microsoft\\Windows\\Fonts"))
    seen, unique = set(), []
    for folder, source in folders:
        key = os.path.normcase(str(folder))
        if key not in seen:
            seen.add(key)
            unique.append((folder, source))
    return unique


def dejavu_folders() -> list[tuple[Path, str]]:
    """Where a machine without SimHub's own faces keeps DejaVu, on Linux and macOS."""
    home = Path.home()
    folders = [Path("/usr/share/fonts/truetype/dejavu"), Path("/usr/share/fonts/dejavu"),
               Path("/usr/share/fonts/TTF"), Path("/usr/local/share/fonts"),
               home / ".local" / "share" / "fonts", home / ".fonts",
               Path("/Library/Fonts"), home / "Library" / "Fonts"]
    return [(folder, str(folder)) for folder in folders]


def resolve_fonts() -> dict[tuple[str, bool], ResolvedFont]:
    """Find each face the overlays ask for: SimHub's own where the machine has them, else DejaVu.

    The order is `SIMCOACH_FONTS`, then Windows' own font folder, and only then DejaVu. A face that
    cannot be found at all is an error naming every folder searched: the renderer never draws with a
    font nobody chose and never pretends a substitute is SimHub's.
    """
    resolved: dict[tuple[str, bool], ResolvedFont] = {}
    order = _given_folders() + windows_folders() + _given_folders() + dejavu_folders()
    for (family, bold), (windows_name, windows_label) in WINDOWS_FACES.items():
        dejavu_name, dejavu_label = DEJAVU_FACES[(family, bold)]
        found = None
        for folder, source in order:
            for file_name, label, real in ((windows_name, windows_label, True),
                                           (dejavu_name, dejavu_label, False)):
                candidate = folder / file_name
                if candidate.is_file():
                    found = ResolvedFont(family, bold, candidate, label, source, real)
                    break
            if found is not None:
                break
        if found is None:
            searched = ", ".join(str(folder) for folder, _source in order)
            raise FileNotFoundError(
                f"no {family} ({'bold' if bold else 'regular'}) font: looked for {windows_name} and "
                f"{dejavu_name} in {searched}; set SIMCOACH_FONTS to a folder that holds them")
        resolved[(family, bold)] = found
    return resolved


_RESOLVED: dict[tuple[str, bool], ResolvedFont] | None = None


def fonts() -> dict[tuple[str, bool], ResolvedFont]:
    """The faces this process will draw with, resolved once and remembered."""
    global _RESOLVED
    if _RESOLVED is None:
        _RESOLVED = resolve_fonts()
    return _RESOLVED


def forget_fonts() -> None:
    """Forget the resolved faces, so a changed `SIMCOACH_FONTS` is read again."""
    global _RESOLVED
    _RESOLVED = None


def describe_fonts() -> list[str]:
    """One sentence per face: the file, where it came from, and whether it is SimHub's own."""
    return [resolved.sentence() for _key, resolved in sorted(fonts().items())]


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
    #: the reference lap's speed at the car's own metre, for the strip's violet line
    "SimCoachOverlay.ReferenceSpeedKmh": 241.5,
    #: the driver's target lap time and the gap projected from the reference lap (v0.4.7)
    "SimCoachOverlay.TargetTimeS": 448.277,
    "SimCoachOverlay.TargetTimeText": "7:28.277",
    "SimCoachOverlay.TargetGap": -0.412,
    "SimCoachOverlay.TargetGapText": "-0.41",
    "SimCoachOverlay.TargetLastGap": 0.512,
    "SimCoachOverlay.TargetLastGapText": "+0.51",
    #: the three pedals as SimHub sends them — percentages, 0 to 100 — at the moment the corner is 95 m
    #: away: off the throttle, hard on the brake, the clutch out
    "DataCorePlugin.GameData.NewData.Throttle": 12.0,
    "DataCorePlugin.GameData.NewData.Brake": 84.0,
    "DataCorePlugin.GameData.NewData.Clutch": 0.0,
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
CLOSED = {"SimCoachOverlay.IsLive": False, "SimCoachOverlay.Sentence": "SIM COACH CLOSED",
          "SimCoachOverlay.TargetTimeS": None, "SimCoachOverlay.TargetTimeText": "unknown",
          "SimCoachOverlay.TargetGap": None, "SimCoachOverlay.TargetGapText": "unknown",
          "SimCoachOverlay.TargetLastGap": None, "SimCoachOverlay.TargetLastGapText": "unknown"}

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
    return ImageFont.truetype(str(fonts()[(family, bold)].file), max(6, int(round(size))))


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
        if "LinearGaugeItem" in item.get("$type", ""):
            #: the strip's pedal bars: a track the item's own `BackgroundColor`, and a fill the length
            #: its `Value` formula gives for the sample state, from the bottom up (vertical, 0 to 100)
            def bound_value(property_name: str, fallback: float) -> float:
                entry = (item.get("Bindings") or {}).get(property_name)
                if entry is None:
                    return fallback
                return float(expr.number(expr.value(entry["Formula"]["Expression"], state)))

            low, high = float(item.get("Minimum", 0.0)), float(item.get("Maximum", 100.0))
            value = max(low, min(high, bound_value("Value", float(item.get("Value", 0.0)))))
            share = 0.0 if high <= low else (value - low) / (high - low)
            left, top = float(item.get("Left", 0)), float(item.get("Top", 0))
            box_width, box_height = float(item.get("Width", 0)), float(item.get("Height", 0))
            layer = Image.new("RGBA", size, (0, 0, 0, 0))
            pen = ImageDraw.Draw(layer)
            pen.rounded_rectangle([left, top, left + box_width, top + box_height],
                                  radius=int(box_width / 2), fill=colour(item.get("BackgroundColor", "#00000000")))
            if int(item.get("GaugeOrientation", 0) or 0) == 1:
                filled = [left, top + box_height * (1.0 - share), left + box_width, top + box_height]
            else:
                filled = [left, top, left + box_width * share, top + box_height]
            if share > 0:
                pen.rounded_rectangle(filled, radius=int(box_width / 2),
                                      fill=colour(item.get("GaugeColor", "#FFFFFFFF")))
            image = Image.alpha_composite(image, layer)
            continue
        if "ChartItem" in item.get("$type", ""):
            #: the strip's lines: one value each in the file, drawn as a flat line at the height its
            #: `CurrentValue` formula gives for the sample state; the history behind it is SimHub's
            entry = (item.get("Bindings") or {}).get("CurrentValue")
            current = float(expr.number(expr.value(entry["Formula"]["Expression"], state))) if entry else \
                float(item.get("CurrentValue", 0.0))
            low, high = float(item.get("Minimum", 0.0)), float(item.get("Maximum", 1.0))
            share = 0.0 if high <= low else max(0.0, min(1.0, (current - low) / (high - low)))
            left, top = float(item.get("Left", 0)), float(item.get("Top", 0))
            box_width, box_height = float(item.get("Width", 0)), float(item.get("Height", 0))
            row = top + box_height * (1.0 - share)
            thickness = max(1, int(item.get("LineTickness", 1) or 1))
            layer = Image.new("RGBA", size, (0, 0, 0, 0))
            ImageDraw.Draw(layer).rectangle(
                [left, row - thickness / 2.0, left + box_width, row + thickness / 2.0],
                fill=colour(item.get("LineColor", "#FFFFFFFF")))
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


#: The two PNG text tags written into every picture: the digest of the `.djson` it was drawn from,
#: and the font files that drew it. A test that compares a fresh drawing with the shipped picture can
#: then tell "the dashboard changed and the picture is stale" from "this PC's faces are not the ones
#: that drew the picture" — a Windows PC's own Consolas and Segoe UI against a picture drawn here
#: with DejaVu.
PICTURE_DASHBOARD_TAG = "simcoach-dashboard"
PICTURE_FACES_TAG = "simcoach-faces"


def dashboard_digest(path: Path) -> str:
    """The digest of a dashboard file, as `render` writes it into the picture beside it."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def faces_tag() -> str:
    """The faces this process draws with, as one string for the picture's own tag."""
    return "; ".join(resolved.file.name for _key, resolved in sorted(fonts().items()))


def picture_tags(picture: str | Path) -> dict[str, str]:
    """The dashboard digest and the faces recorded inside a preview picture."""
    with Image.open(picture) as image:
        return {"dashboard": image.info.get(PICTURE_DASHBOARD_TAG, ""),
                "faces": image.info.get(PICTURE_FACES_TAG, "")}


def render(path: Path, out: Path, state: dict | None = None,
           backdrop: Path | None = None) -> Path:
    path = Path(path)
    dashboard = json.loads(path.read_text(encoding="utf-8-sig"))
    picture = draw(dashboard, state,
                   backdrop=Image.open(backdrop).convert("RGBA") if backdrop else None)
    out.parent.mkdir(parents=True, exist_ok=True)
    tags = PngImagePlugin.PngInfo()
    tags.add_text(PICTURE_DASHBOARD_TAG, dashboard_digest(path))
    tags.add_text(PICTURE_FACES_TAG, faces_tag())
    picture.save(out, pnginfo=tags)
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
    for sentence in describe_fonts():
        print(sentence)
    for path in sorted(overlay_dir.glob("*.djson")):
        # SimHub looks for `<file>.djson.png` beside the dashboard; a mock-up gets a suffix instead.
        name = path.name + ".png" if not args.suffix else path.stem + args.suffix + ".png"
        out = out_dir / name
        written = render(path, out, backdrop=backdrop)
        if not args.suffix:
            #: SimHub's own dashboards carry both names for the same picture: `<name>.djson.png` and
            #: `<name>.djson.00.png` for screen 0, the same bytes
            (out_dir / (path.name + ".00.png")).write_bytes(written.read_bytes())
        print(f"{written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
