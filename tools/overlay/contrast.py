"""Measure what every text run in the corner overlay is worth over a bright frame and a dark one.

    python -m tools.overlay.contrast            # print, and rewrite tools/overlay/contrast.md

The two backdrops are photographed pixels from the rig, not a colour:

* `backdrops/bright.png` — the brightest frame the rig sent: screenshot 07, the overlay while driving
  with Sim Coach's feed not seeing the recorder. The crop is x 20..325, y 240..360 of that picture
  (305x120, mean relative luminance 0.47 — a bright hazy sky over the track).
* `backdrops/dark.png` — the darkest: screenshot 05, the overlay in edit mode over a dusk frame. The
  crop is x 100..405, y 650..880 (305x230, mean relative luminance 0.018).

The corner card is 305x369, larger than either crop; the strip draws no text and is not measured
here. A backdrop is repeated to fill the card: every pixel behind a run is still a photographed
pixel, at a known place in the frame.

A run is a group of nine items — the eight outline copies and the run itself — so the measurement
follows the drawing: backdrop, then the shadow, then the outline, then the words. What a number means:

* **text : outline** — the mean colour of the glyphs against the mean colour of the one-pixel band
  immediately around them, which is the outline. This is the edge a driver's eye finds the letter by,
  and the number the test holds to WCAG's 4.5:1 (3:1 for large text).
* **outline : backdrop** — the rim against the photographed pixels two pixels outside it: whether the
  rim can be seen at all. Indicative only: at 8 px type that band falls on the neighbouring letters'
  own rims, so it reads low there even when the rim is perfectly visible. Without any rim a black
  outline on a black track would be a rim nobody can see, which is why the dark backdrop is measured.
* **text : backdrop** — the glyphs against the backdrop as if there were no outline and no shadow: what
  the driver's request for no background costs, and the number the outline has to recover.

The shadow is a model: a centred Gaussian blur of the glyphs, `ShadowBlur/2` pixels of radius, in the
item's `ShadowColor`, under the top copy only. SimHub draws it with WPF, which has a direction and a
depth as well, and nothing here can see those. The rig's screenshot is what confirms the real thing.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

try:                                          # `python -m tools.overlay.*`
    from . import render
except ImportError:                            # run as a script
    import render

HERE = Path(__file__).resolve().parent
BACKDROPS = HERE / "backdrops"
REPORT = HERE / "contrast.md"
OVERLAYS = Path("simhub") / "overlay"

#: WCAG 2.1 calls text large at 18.66 px bold or 24 px, and asks 3:1 of it, 4.5:1 of the rest.
LARGE_PX_BOLD, LARGE_PX = 18.66, 24.0
NORMAL_RATIO, LARGE_RATIO = 4.5, 3.0


def relative_luminance(rgb: np.ndarray) -> np.ndarray:
    """sRGB relative luminance, per WCAG 2.1."""
    channels = np.asarray(rgb, dtype=float) / 255.0
    linear = np.where(channels <= 0.03928, channels / 12.92,
                      ((channels + 0.055) / 1.055) ** 2.4)
    return 0.2126 * linear[..., 0] + 0.7152 * linear[..., 1] + 0.0722 * linear[..., 2]


def contrast(one: float, other: float) -> float:
    high, low = max(one, other), min(one, other)
    return (high + 0.05) / (low + 0.05)


def needed(item: dict) -> float:
    size = float(item.get("FontSize", 12))
    weight = str(item.get("FontWeight") or "Normal")
    bold = weight not in ("Normal", "None")
    large = (bold and size >= LARGE_PX_BOLD) or (not bold and size >= LARGE_PX)
    return LARGE_RATIO if large else NORMAL_RATIO


def runs(items: list[dict]) -> list[tuple[dict, list[dict]]]:
    """Group the items into runs: the top copy, and the outline copies beneath it."""
    groups: dict[str, list[dict]] = defaultdict(list)
    order: list[str] = []
    for item in items:
        if not item.get("IsTextItem"):
            continue
        base = item["Name"].split(" outline ")[0]
        if base not in groups:
            order.append(base)
        groups[base].append(item)
    return [(next(item for item in groups[base] if item["Name"] == base),
             [item for item in groups[base] if item["Name"] != base]) for base in order]


def dilate(mask: np.ndarray, radius: int) -> np.ndarray:
    picture = Image.fromarray((np.clip(mask, 0, 1) * 255).astype(np.uint8))
    return np.asarray(picture.filter(ImageFilter.MaxFilter(1 + 2 * radius)), dtype=float) / 255


def measure(dashboard: dict, state: dict, backdrop: Image.Image, layout: str,
            backdrop_name: str) -> list[dict]:
    size = (int(dashboard["BaseWidth"]), int(dashboard["BaseHeight"]))
    patch = np.asarray(render.tiled(backdrop, size).convert("RGB"), dtype=float)
    rows = []
    for top, outline in runs(dashboard["Screens"][0]["Items"]):
        if not render.visible(top, state):
            continue
        glyphs, shadow = render.masks(top, state, size)
        coverage = np.asarray(glyphs, dtype=float) / 255.0
        if coverage.max() < 0.5:
            continue
        edge = np.zeros_like(coverage)
        for copy in outline:
            edge = np.maximum(edge, np.asarray(render.masks(copy, state, size)[0],
                                               dtype=float) / 255.0)
        rim = dilate(coverage, 1) > 0.3
        red, green, blue, alpha = render.text_colour(top, state)
        behind = patch * (1 - (np.asarray(shadow, dtype=float) / 255.0)[..., None]) \
            + np.array(render.colour(top.get("ShadowColor", "#FF000000"))[:3], dtype=float) \
            * (np.asarray(shadow, dtype=float) / 255.0)[..., None]
        drawn = behind.copy()
        if outline:
            rim_colour = np.array(render.colour(outline[0]["TextColor"])[:3], dtype=float)
            rim_alpha = (edge * render.colour(outline[0]["TextColor"])[3] / 255)[..., None]
            drawn = drawn * (1 - rim_alpha) + rim_colour * rim_alpha
        ink = (coverage * alpha / 255)[..., None]
        drawn = drawn * (1 - ink) + np.array([red, green, blue], dtype=float) * ink
        inside = coverage >= 0.85
        band = rim & (coverage < 0.1)
        outside = (dilate(coverage, 2) > 0.3) & ~rim & (coverage < 0.1)
        if not inside.any() or not band.any():
            continue
        light_inside = relative_luminance(drawn[inside]).mean()
        light_band = relative_luminance(drawn[band]).mean()
        light_behind = relative_luminance(patch[coverage > 0.8]).mean()
        light_outside = relative_luminance(patch[outside]).mean() if outside.any() else light_behind
        rows.append({"layout": layout, "backdrop": backdrop_name, "item": top["Name"],
                     "size": float(top.get("FontSize", 12)),
                     "weight": top.get("FontWeight", "-"),
                     "text_outline": contrast(light_inside, light_band),
                     "outline_backdrop": contrast(light_band, light_outside),
                     "text_backdrop": contrast(light_inside, light_behind),
                     "needs": needed(top)})
    return rows


def run(overlays: Path = OVERLAYS) -> list[dict]:
    rows = []
    for path in sorted(overlays.glob("*.djson")):
        dashboard = json.loads(path.read_text(encoding="utf-8-sig"))
        for state in render.STATES.values():
            for backdrop_path in sorted(BACKDROPS.glob("*.png")):
                rows += measure(dashboard, dict(render.DRIVING, **state),
                                Image.open(backdrop_path).convert("RGBA"), path.stem,
                                backdrop_path.stem)
    return rows


def failures(rows: list[dict]) -> list[dict]:
    return [row for row in rows if row["text_outline"] < row["needs"]]


def write_report(rows: list[dict], path: Path = REPORT) -> Path:
    worst = min(rows, key=lambda row: row["text_outline"])
    darkest = min(rows, key=lambda row: row["outline_backdrop"])
    lines = ["# What the overlay's text is worth over the track", "",
             "Written by `python -m tools.overlay.contrast`; the two backdrops and the method are",
             "described at the top of `tools/overlay/contrast.py`. Every number below was measured,",
             "not chosen.", "",
             "The faces the runs were drawn with, resolved by `tools/overlay/render.py`:", ""]
    lines += [f"* {sentence}" for sentence in render.describe_fonts()]
    lines += ["",
             f"* runs measured: **{len(rows)}** (the corner card, {len(render.STATES)} frames of a drive,",
             "  two backdrops)",
             f"* lowest text : outline: **{worst['text_outline']:.2f}:1** "
             f"(`{worst['item']}` in {worst['layout']}, over {worst['backdrop']})",
             f"* lowest outline : backdrop: **{darkest['outline_backdrop']:.2f}:1** "
             f"(`{darkest['item']}`, over {darkest['backdrop']})",
             f"* runs under the ratio WCAG asks of them: **{len(failures(rows))}**",
             f"* the words against the dark track with no outline at all: "
             f"**{min(row['text_backdrop'] for row in rows if row['backdrop'] == 'dark'):.2f}:1** "
             f"at the lowest, so on a dark track the rim is not needed and is not what is seen",
             f"* the words against the bright frame with no outline at all: "
             f"**{min(row['text_backdrop'] for row in rows if row['backdrop'] == 'bright'):.2f}:1** "
             f"at the lowest — which is what the outline above recovers",
             ""]
    for layout in sorted({row["layout"] for row in rows}):
        for backdrop in sorted({row["backdrop"] for row in rows}):
            block = [row for row in rows if row["layout"] == layout and row["backdrop"] == backdrop]
            if not block:
                continue
            lines += [f"## {layout}, over the {backdrop} backdrop", "",
                      "| run | size | weight | text : outline | outline : backdrop | "
                      "text : backdrop | needs |",
                      "|---|---|---|---|---|---|---|"]
            for row in block:
                flag = "" if row["text_outline"] >= row["needs"] else " **under**"
                lines.append(f"| `{row['item']}` | {row['size']:g} | {row['weight']} | "
                             f"{row['text_outline']:.2f}:1 | {row['outline_backdrop']:.2f}:1 | "
                             f"{row['text_backdrop']:.2f}:1 | {row['needs']:g}:1{flag} |")
            lines.append("")
    path.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8", newline="\n")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--overlays", default=str(OVERLAYS), help="where the dashboard files are")
    args = parser.parse_args(argv)
    rows = run(Path(args.overlays))
    for sentence in render.describe_fonts():
        print(sentence)
    path = write_report(rows)
    for row in failures(rows):
        print(f"under {row['needs']:g}:1  {row['layout']} {row['backdrop']} "
              f"{row['item']} {row['text_outline']:.2f}:1", file=sys.stderr)
    print(f"{len(rows)} run(s) measured, {len(failures(rows))} under the ratio they need; {path}")
    return 0 if not failures(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
