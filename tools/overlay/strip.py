"""The strip overlay: live inputs and speed only, drawn as continuous lines.

    python -m tools.overlay.strip [--out <folder>]

What the driver asked for on 2026-12-14, after driving the column version: a strip, not a block of
plates — three pedal bars and five lines, nothing else. The lines are SimHub's own `ChartItem`, the
element SimHUD Projection draws its traces with: each one plots one value over its last 150 samples, so
the five overlap in one box the way SimHUD's do.

* **Pedal bars**, left to right as the pedals sit: clutch, brake, throttle. SimHub's `LinearGaugeItem`,
  vertical, 0 to 100 (SimHub's pedals are percentages, `simhub/README.md`).
* **Lines**, back to front: the reference lap's speed at the car's own metre (`ReferenceSpeedKmh`,
  violet like the map's ghost, hidden while there is no reference lap), the car's speed (white), then
  clutch, brake and throttle on top. Colours for the pedals are SimHUD's: sky blue `#00BFFF`, orange
  `#FFA500`, pale green `#98FB98`.
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

NAME = "Sim Coach overlay-2"
TITLE = "Sim Coach overlay (strip)"
WIDTH, HEIGHT = 640, 64

GAME = "DataCorePlugin.GameData.NewData"
PLUGIN = "SimCoachOverlay"

THROTTLE = "#FF98FB98"
BRAKE = "#FFFFA500"
CLUTCH = "#FF00BFFF"
SPEED = "#FFFFFFFF"
REFERENCE = "#FF9B4DFF"          # the map's ghost colour, so the reference reads as the same thing
BAR_TRACK = "#40FFFFFF"           # the empty part of a bar: faint, so a bar at rest is still a bar

BAR_W, BAR_GAP, BAR_LEFT, PAD = 8, 4, 4, 4
CHART_LEFT = BAR_LEFT + 3 * BAR_W + 2 * BAR_GAP + 10
SPEED_MAX_KMH = 320.0             # the Formula HiTech tops out near 280 km/h on the Nordschleife
POINTS, SKIP, REFRESH_MS = 150.0, 6, 60.0   # SimHUD's own: about 9 s of history

_LINEAR = "SimHub.Plugins.OutputPlugins.GraphicalDash.Models.LinearGaugeItem, SimHub.Plugins"
_CHART = "SimHub.Plugins.OutputPlugins.GraphicalDash.Models.ChartItem, SimHub.Plugins"


def _binding(expression: str, target: str) -> dict:
    return {"Formula": {"Expression": expression}, "Mode": 2, "TargetPropertyName": target}


def bar(name: str, left: float, value: str, colour: str) -> dict:
    """One vertical pedal bar, `LinearGaugeItem` as SimHUD uses it, 0 to 100."""
    return {
        "$type": _LINEAR, "IsLinearGauge": True, "GaugeOrientation": 1, "GaugeAlignment": 0,
        "AutoSize": False, "GaugeColor": colour, "AlternateGaugeColor": colour,
        "UseAlternateStyle": False, "Minimum": 0.0, "Maximum": 100.0, "Value": 0.0, "Steps": 0.0,
        "PAW": 5.0, "BackgroundColor": BAR_TRACK,
        "Height": float(HEIGHT - 2 * PAD), "Left": float(left), "Top": float(PAD), "Visible": True,
        "Width": float(BAR_W), "IsEffectiveDelayConstrainer": True, "IsFreezed": False, "Name": name,
        "RenderingSkip": 0, "MinimumRefreshIntervalMS": 20.0,
        "Bindings": {"Value": _binding(f"isnull({value}, 0)", "Value")},
    }


def line(name: str, value: str, colour: str, low: float, high: float, *,
         visible: str | None = None) -> dict:
    """One continuous trace, `ChartItem` as SimHUD uses it."""
    bindings = {"CurrentValue": _binding(f"isnull({value}, 0)", "CurrentValue")}
    if visible is not None:
        bindings["Visible"] = _binding(visible, "Visible")
    return {
        "$type": _CHART, "ChartSuspended": False, "ChartEnabled": True, "CurrentValue": 0.0,
        "Minimum": float(low), "UseMinimum": True, "UseMaximum": True, "LineColor": colour,
        "LineTickness": 2, "Maximum": float(high), "PointsCount": POINTS,
        "BackgroundColor": "#00FFFFFF", "Height": float(HEIGHT - 2 * PAD),
        "Left": float(CHART_LEFT), "Top": float(PAD), "Visible": True,
        "Width": float(WIDTH - CHART_LEFT - PAD), "IsEffectiveDelayConstrainer": True,
        "IsFreezed": False, "Name": name, "RenderingSkip": SKIP, "MinimumRefreshIntervalMS": REFRESH_MS,
        "Bindings": bindings,
    }


def items() -> list[dict]:
    left = BAR_LEFT
    out = []
    for name, value, colour in (("clutch bar", f"[{GAME}.Clutch]", CLUTCH),
                                ("brake bar", f"[{GAME}.Brake]", BRAKE),
                                ("throttle bar", f"[{GAME}.Throttle]", THROTTLE)):
        out.append(bar(name, left, value, colour))
        left += BAR_W + BAR_GAP
    reference = f"[{PLUGIN}.ReferenceSpeedKmh]"
    out.append(line("reference speed line", reference, REFERENCE, 0.0, SPEED_MAX_KMH,
                    visible=f"!isnull({reference})"))
    out.append(line("speed line", f"[{GAME}.SpeedKmh]", SPEED, 0.0, SPEED_MAX_KMH))
    out.append(line("clutch line", f"[{GAME}.Clutch]", CLUTCH, -1.0, 101.0))
    out.append(line("brake line", f"[{GAME}.Brake]", BRAKE, -1.0, 101.0))
    out.append(line("throttle line", f"[{GAME}.Throttle]", THROTTLE, -1.0, 101.0))
    return out


def metadata() -> dict:
    return {
        "Category": "Sim Coach", "Title": TITLE,
        "Description": ("Live inputs and speed: clutch, brake and throttle bars, and continuous lines "
                        "of the pedals and of this lap's speed over the reference lap's."),
        "Author": "Sim Coach", "ScreenCount": 1.0, "InGameScreensIndexs": [0], "IdleScreensIndexs": [],
        "MainPreviewIndex": 0, "IsOverlay": True, "Width": float(WIDTH), "Height": float(HEIGHT),
        "OverlaySizeWarning": False, "MetadataVersion": 2.0, "EnableOnDashboardMessaging": False,
        "PitScreensIndexs": [],
    }


def dashboard() -> dict:
    meta = metadata()
    return {
        "Variables": {"DashboardVariables": []},
        "DashboardDebugManager": {"WindowPositionSettings": {"IsFullScreen": False, "AllowTransparency": True}},
        "Version": 2,
        "Id": str(uuid.uuid5(uuid.NAMESPACE_URL, "simcoach/overlay/strip")),
        "BaseHeight": int(HEIGHT), "BaseWidth": int(WIDTH), "BackgroundColor": "#FF000000",
        "Screens": [{
            "RenderingSkip": 0, "Name": "Screen1", "InGameScreen": True, "IdleScreen": False,
            "PitScreen": False,
            "ScreenId": str(uuid.uuid5(uuid.NAMESPACE_URL, "simcoach/overlay/strip/screen")),
            "AllowOverlays": True, "IsForegroundLayer": False, "IsOverlayLayer": False,
            "OverlayTriggerExpression": {"Expression": ""}, "ScreenEnabledExpression": {"Expression": ""},
            "OverlayMaxDuration": 0, "OverlayMinDuration": 0, "IsBackgroundLayer": False,
            "BackgroundColor": "#00FFFFFF", "Items": items(),
            "IsEffectiveDelayConstrainer": True, "MinimumRefreshIntervalMS": 0.0,
        }],
        "SnapToGrid": False, "HideLabels": True, "ShowForeground": True, "ForegroundOpacity": 50.0,
        "ShowBackground": True, "BackgroundOpacity": 50.0, "ShowBoundingRectangles": False,
        "GridSize": 5, "Images": [], "Metadata": meta, "ShowOnScreenControls": False,
        "IsOverlay": True, "EnableClickThroughOverlay": True, "EnableOnDashboardMessaging": False,
    }


def write(folder: str | Path) -> Path:
    target = Path(folder)
    target.mkdir(parents=True, exist_ok=True)
    file = target / f"{NAME}.djson"
    file.write_text(json.dumps(dashboard(), indent=1), encoding="utf-8", newline="\n")
    Path(str(file) + ".metadata").write_text(json.dumps(metadata(), indent=2), encoding="utf-8",
                                             newline="\n")
    return file


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=str(ROOT / "simhub" / "overlay"))
    args = parser.parse_args(argv)
    file = write(args.out)
    print(f"{file.name}: {len(items())} item(s), {WIDTH}x{HEIGHT}, {file.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
