"""Write a SimHub Dash Studio dashboard, from items built with the helpers below.

Every key written here appears in a dashboard already installed on the rig: the driver's own
`RSC - SimHUD Projection.djson`, or one of SimHub's own templates. Two things in this file are worth
knowing before changing it:

* **Bold is `FontWeight`, never `FontStyle`.** SimHub refused both overlays once with
  `Error converting value "Bold" to type 'System.Windows.FontStyle'`; `FontStyle` is italic or normal
  and the weight of a font is a separate property.
* **The ids are derived, not drawn.** A dashboard carries an `Id` and its screen a `ScreenId`; drawing
  them at random would make every build of the same design a different file, and nothing could check
  that the files shipped are the ones this code writes. They are `uuid5` of the dashboard's name, so
  the same design always writes the same bytes.
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path

TEXT = "SimHub.Plugins.OutputPlugins.GraphicalDash.Models.TextItem, SimHub.Plugins"
RECT = "SimHub.Plugins.OutputPlugins.GraphicalDash.Models.RectangleItem, SimHub.Plugins"
NAMESPACE = uuid.UUID("6f0f9b34-8d2e-4f5c-9f6f-0c8a6f3d51c1")

#: A text run sits on nothing. SimHub's own items carry `#00FFFFFF` here.
CLEAR = "#00FFFFFF"

#: The eight neighbours of a pixel: the outline is one copy of the run on each of them. A rectangle
#: of four — up, down, left, right — leaves the corners of every letter open, and a bright frame shows
#: through the gap; the rig's frames are what the contrast figures in `contrast.md` are measured on.
NEIGHBOURS = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def outlined(item: dict, colour: str, offsets: list[tuple[int, int]] | None = None) -> list[dict]:
    """The run, drawn once on each of its eight neighbours first in `colour`, then itself.

    SimHub's text item has no stroke, only a shadow, and a blurred shadow of a thin letter is not a
    dark edge: the measured contrast of white words over a bright sky with the shadow alone is
    1.0–2.3:1, and with one solid copy of the run on each neighbour it is 4.8–13:1 over the same
    pixels (`tools/overlay/contrast.md`). So the outline is drawn, not shadowed. The shadow stays on
    the top copy for depth.
    """
    copies = []
    for index, (dx, dy) in enumerate(offsets or NEIGHBOURS):
        edge = json.loads(json.dumps(item))
        edge["Name"] = f"{item['Name']} outline {index + 1}"
        edge["TextColor"] = colour
        edge.pop("ShadowBlur", None)
        edge.pop("ShadowColor", None)
        edge["Left"] = float(item["Left"]) + dx
        edge["Top"] = float(item["Top"]) + dy
        edge["Bindings"].pop("TextColor", None)
        copies.append(edge)
    return copies + [item]


def formula(expression: str, target: str) -> dict:
    """A formula assigned to one property: SimHub's binding `Mode: 2`."""
    return {"Formula": {"Expression": expression}, "Mode": 2, "TargetPropertyName": target}


def fade(expression: str, start: str, end: str, target: str) -> dict:
    """A colour taken from a formula's value: `Mode: 4`, start colour at 0 and end colour at 1."""
    return {"Formula": {"Expression": expression}, "StartColor": start, "EnableMiddleColor": False,
            "MiddleColor": "#FF000000", "MiddleColorValue": 1.0, "EndColor": end,
            "StartColorValue": 0.0, "EndColorValue": 1.0, "Mode": 4, "TargetPropertyName": target}


def text(name: str, *, left: float, top: float, width: float, height: float, size: float,
         colour: str, expression: str, fmt: str | None = None, when: str | None = None,
         font: str = "Consolas", weight: str = "Bold", align: int = 0,
         shadow: tuple[int, str] | None = None, wrap: bool = False) -> dict:
    """One text run.

    `align` is SimHub's `HorizontalAlignment`: 0 left, 1 centre, 2 right; every run is centred
    vertically in its box. `when` is the expression that shows it; a run with a reading that is
    unknown returns nothing instead, so the box is there and the words are not.
    """
    item = {
        "$type": TEXT,
        "IsTextItem": True,
        "Font": font,
        "FontSize": float(size),
        "Text": "",
        "TextColor": colour,
        "HorizontalAlignment": align,
        "VerticalAlignment": 1,
        "BackgroundColor": CLEAR,
        "Height": float(height),
        "Left": float(left),
        "Top": float(top),
        "Visible": True,
        "Width": float(width),
        "IsEffectiveDelayConstrainer": False,
        "IsFreezed": False,
        "Name": name,
        "RenderingSkip": 0,
        "MinimumRefreshIntervalMS": 0.0,
        "Bindings": {"Text": dict(formula(expression, "Text"),
                                  **({"FormatString": fmt} if fmt else {}))},
    }
    if weight != "Normal":
        item["FontWeight"] = weight
    if wrap:
        # `2` is what the driver's own dashboard uses on a text run that holds a list of words and
        # wraps inside its box; `0` there is a run that must stay on one line.
        item["TextWrapping"] = 2
    if shadow is not None:
        item["ShadowBlur"], item["ShadowColor"] = int(shadow[0]), shadow[1]
    if when is not None:
        item["Bindings"]["Visible"] = formula(when, "Visible")
    return item


def bar(name: str, *, left: float, top: float, width: float, height: float, colour: str,
        when: str | None = None, width_expression: str | None = None,
        top_expression: str | None = None) -> dict:
    """A mark, not a plate: a thin line, drawn where a formula says and as wide as one says.

    Two formulas and no third: `Width` for a rail whose length is a reading (the gap, the brake
    countdown, a pedal) and `Top` for a mark whose *place* is the reading (one column of the strip's
    speed trace). A mark that moves has no static top of its own: `top` is then the row it would sit at
    if nothing moved it, which is the box the mark belongs to.
    """
    item = {
        "$type": RECT,
        "IsRectangleItem": True,
        "BackgroundColor": colour,
        "BorderStyle": {"BorderTop": 0, "BorderBottom": 0, "BorderLeft": 0, "BorderRight": 0},
        "Height": float(height),
        "Left": float(left),
        "Top": float(top),
        "Visible": True,
        "Width": float(width),
        "IsEffectiveDelayConstrainer": False,
        "IsFreezed": False,
        "Name": name,
        "RenderingSkip": 0,
        "MinimumRefreshIntervalMS": 0.0,
        "RadiusTopLeft": int(height / 2), "RadiusTopRight": int(height / 2),
        "RadiusBottomLeft": int(height / 2), "RadiusBottomRight": int(height / 2),
    }
    bindings = {}
    if when is not None:
        bindings["Visible"] = formula(when, "Visible")
    if width_expression is not None:
        bindings["Width"] = formula(width_expression, "Width")
    if top_expression is not None:
        bindings["Top"] = formula(top_expression, "Top")
    if bindings:
        item["Bindings"] = bindings
    return item


def dashboard(spec: dict) -> tuple[dict, dict]:
    """The dashboard file and the `.metadata` file SimHub lists it by."""
    name = spec["NAME"]
    screen = {
        "RenderingSkip": 0,
        "Name": "Screen1",
        "InGameScreen": True,
        "IdleScreen": False,
        "PitScreen": False,
        "ScreenId": str(uuid.uuid5(NAMESPACE, name + "/screen")),
        "AllowOverlays": True,
        "IsForegroundLayer": False,
        "IsOverlayLayer": False,
        "OverlayTriggerExpression": {"Expression": ""},
        "ScreenEnabledExpression": {"Expression": ""},
        "OverlayMaxDuration": 0,
        "OverlayMinDuration": 0,
        "IsBackgroundLayer": False,
        "BackgroundColor": CLEAR,
        "Items": spec["elements"](),
        "IsEffectiveDelayConstrainer": True,
        "MinimumRefreshIntervalMS": 0.0,
    }
    metadata = {
        "Category": spec.get("CATEGORY", "Sim Coach"),
        "Title": name,
        "Description": spec.get("DESCRIPTION", ""),
        "Author": "Sim Coach",
        "ScreenCount": 1.0,
        "InGameScreensIndexs": [0],
        "IdleScreensIndexs": [],
        "MainPreviewIndex": 0,
        "IsOverlay": True,
        "Width": float(spec["WIDTH"]),
        "Height": float(spec["HEIGHT"]),
        "OverlaySizeWarning": False,
        "MetadataVersion": 2.0,
        "EnableOnDashboardMessaging": False,
        "PitScreensIndexs": [],
    }
    body = {
        "Variables": {"DashboardVariables": []},
        "DashboardDebugManager": {"WindowPositionSettings": {"IsFullScreen": False,
                                                             "AllowTransparency": True}},
        "Version": 2,
        "Id": str(uuid.uuid5(NAMESPACE, name)),
        "BaseHeight": spec["HEIGHT"],
        "BaseWidth": spec["WIDTH"],
        # The dashboard body, exactly as every installed dashboard has it. What shows on screen is the
        # *screen's* background below, and that is fully transparent: no plate, no tint, nothing.
        "BackgroundColor": "#FF000000",
        "Screens": [screen],
        "SnapToGrid": False,
        "HideLabels": True,
        "ShowForeground": True,
        "ForegroundOpacity": 50.0,
        "ShowBackground": True,
        "BackgroundOpacity": 50.0,
        "ShowBoundingRectangles": False,
        "GridSize": 5,
        "Images": [],
        "Metadata": metadata,
        "ShowOnScreenControls": False,
        "IsOverlay": True,
        "EnableClickThroughOverlay": True,
        "EnableOnDashboardMessaging": False,
    }
    return body, metadata


def write(spec: dict, out_dir: Path) -> list[Path]:
    """Write one spec as `<name>.djson` and `<name>.djson.metadata`; return the files written."""
    body, metadata = dashboard(spec)
    out_dir.mkdir(parents=True, exist_ok=True)
    # The file's name is not the dashboard's title: SimHub lists what the metadata says, and the file
    # keeps the name it has on the rig so an updated overlay replaces the one already installed.
    djson = out_dir / (spec.get("FILE", spec["NAME"]) + ".djson")
    #: `newline="\n"`: without it Python turns every `\n` into `\r\n` on Windows, and the file the
    #: rig generates stops matching the one in the tree (`b'\n' != b'\r'`), which is the byte-for-byte
    #: test failing on a file that is right. The file SimHub reads may have either ending; what is
    #: shipped is this one, so the generator states the ending rather than taking the platform's.
    djson.write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8", newline="\n")
    side = out_dir / (djson.name + ".metadata")
    side.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8", newline="\n")
    return [djson, side]
