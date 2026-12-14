"""Write the map overlay: one dashboard per map file SimHub has, into `simhub/overlay/`.

    python -m tools.overlay.make_map_overlay                      # every track SimHub has a map for
    python -m tools.overlay.make_map_overlay --maps <a folder>     # every .shtl in that folder
    python -m tools.overlay.make_map_overlay --map <a .shtl>       # just this one

Each file it writes is one whole track: the outline, drawn as static dots, and the two dots that
move — the car and the ghost. The outline comes from SimHub's own map file for that track, read by
`core.map_view` (the same module the feed uses to answer where the two moving dots are), so a
dashboard and the numbers the feed publishes are one fit and cannot drift apart.

**One dashboard per track, because the outline is baked.** SimHub draws nothing of ours at run time:
a set of static dots is the outline, and an outline is one track's shape. The feed projects the car
and the ghost with whatever `.shtl` answers the *current* track's length, so a dashboard built from
another track's file would put the dots over the wrong shape — which is what v0.4.1 shipped. So each
`.shtl` gets its own dashboard, named after the layout the file is named after, and its two moving
dots are identical in every one of them: which dashboard is open is the only thing that decides the
shape, never the numbers. There is no way to change a baked outline at run time that does not cost
every one of the outline's dots a formula of its own, and 174 of those evaluated several times a
second is the cost this route avoids; a screen chosen by an expression would be the other way, and
SimHub's screen expressions are not something this tree has ever seen work, so it is not claimed here.

**What the driver does.** Run the command once (it reads SimHub's own map folders by itself), run
`simhub\\install-overlays.bat` as administrator, start SimHub, and pick the map entry for the track —
`Sim Coach map - <the layout's name>` in Dash Studio. The installer copies every `.djson` in this
folder, so the entries appear together under `Sim Coach`.

**A track SimHub has no map file for** has no dashboard here, and Sim Coach publishes no dot for it:
with no file there is no projection, so `MapLiveX` and `MapLiveY` are empty and the map overlay hides
both dots wherever it is. A map dashboard left open from the last track would show that track's
outline and no dots at all — the missing dots are the honest part — and Sim Coach's own page says why
in words, from the same answer the overlay reads.

Nothing is guessed about the schema: every key here is a key of the overlays SimHub accepted of ours,
and the item kinds are the two kinds those files already use (`RectangleItem` for the outline's dots,
`EllipseItem` for the two that move, the way the installed dashboards draw a flag).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import map_view                      # noqa: E402  (after the path, on purpose)
from tools.overlay import led                  # noqa: E402  the LED items, in the tree's own package

#: The name every map dashboard starts with, and the category SimHub lists them under.
NAME = "Sim Coach map"
CATEGORY = "Sim Coach"

#: What Windows will not have in a folder name. SimHub keeps one folder per dashboard, named after
#: the file, so a layout whose name carries one of these cannot reach it unchanged.
_FORBIDDEN = '<>:"/\\|?*'


def track_label(source: str | Path) -> str:
    """The layout's own name as SimHub spells it in the file name: everything before the length.

    `Nurburgring_2020-Nordschleife_2025_24hr-25389.482421875.shtl` is
    `Nurburgring_2020-Nordschleife_2025_24hr`. The name is not translated or shortened: it is what
    the driver sees in SimHub's own map folder, and two programs spelling a track differently is
    exactly the confusion `map_view.find_for_length` avoids by matching on the length instead.

    What a folder name cannot hold is taken out, and trailing dots and spaces are dropped — Windows
    treats `...24hr.` and `...24hr` as one folder, and SimHub looks for the second.
    """
    name = Path(source).name
    stem = name[:-len(".shtl")] if name.lower().endswith(".shtl") else name
    # the length is read from the whole file name: `name_length_m` takes a path, and a stem with a dot
    # in it would lose everything after that dot to `Path.stem` on the way
    if map_view.name_length_m(name) is not None:
        stem = stem.rsplit("-", 1)[0]
    label = "".join("-" if (character in _FORBIDDEN or ord(character) < 32) else character
                    for character in stem)
    return label.strip(" .-") or "track"


def dashboard_name(source: str | Path) -> str:
    """What SimHub lists one map dashboard under, and what its folder is called."""
    return f"{NAME} - {track_label(source)}"


def dashboard(track: map_view.Track, items: list[dict]) -> dict:
    """One screen, no background, the map's box and nothing else.

    The `Id` and the screen's `ScreenId` are derived from the dashboard's own name, so every track's
    file is a different dashboard to SimHub and the same track's file is the same one on every build.
    """
    width, height = map_view.MAP_SIZE
    name = dashboard_name(track.source)
    return {
        "Variables": {"DashboardVariables": []},
        "DashboardDebugManager": {"WindowPositionSettings": {"IsFullScreen": False,
                                                            "AllowTransparency": True}},
        "Version": 2,
        "Id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"simcoach/overlay/map/{name}")),
        #: whole numbers, not `200.0`: SimHub reads these two as integers and refused the file with
        #: `Input string '200.0' is not a valid integer` (the rig's v0.4.1 check)
        "BaseHeight": int(round(height)),
        "BaseWidth": int(round(width)),
        "BackgroundColor": "#FF000000",
        "Screens": [{
            "RenderingSkip": 0,
            "Name": "Screen1",
            "InGameScreen": True,
            "IdleScreen": False,
            "PitScreen": False,
            "ScreenId": str(uuid.uuid5(uuid.NAMESPACE_URL, f"simcoach/overlay/map/{name}/screen")),
            "AllowOverlays": True,
            "IsForegroundLayer": False,
            "IsOverlayLayer": False,
            "OverlayTriggerExpression": {"Expression": ""},
            "ScreenEnabledExpression": {"Expression": ""},
            "OverlayMaxDuration": 0,
            "OverlayMinDuration": 0,
            "IsBackgroundLayer": False,
            "BackgroundColor": "#00FFFFFF",
            "Items": items,
            "IsEffectiveDelayConstrainer": True,
            "MinimumRefreshIntervalMS": 0.0,
        }],
        "SnapToGrid": False,
        "HideLabels": True,
        "ShowForeground": True,
        "ForegroundOpacity": 50.0,
        "ShowBackground": True,
        "BackgroundOpacity": 50.0,
        "ShowBoundingRectangles": False,
        "GridSize": 5,
        "Images": [],
        "Metadata": metadata(track),
        "ShowOnScreenControls": False,
        "IsOverlay": True,
        "EnableClickThroughOverlay": True,
        "EnableOnDashboardMessaging": False,
    }


def metadata(track: map_view.Track) -> dict:
    """What SimHub's dashboard list reads: the track's own name, and the length it is for."""
    width, height = map_view.MAP_SIZE
    name = dashboard_name(track.source)
    stated = map_view.name_length_m(track.source)
    measured = (f"{stated:,.1f} m".replace(",", " ") if stated is not None
                else f"{track.planar_length_m():,.0f} m".replace(",", " "))
    return {
        "Category": CATEGORY,
        "Title": name,
        "Description": (f"The track SimHub calls {track_label(track.source)} ({measured}), from "
                        f"SimHub's own map file, with the car on it and a ghost where the reference "
                        f"lap was at the same lap time."),
        "Author": "Sim Coach",
        "ScreenCount": 1.0,
        "InGameScreensIndexs": [0],
        "IdleScreensIndexs": [],
        "MainPreviewIndex": 0,
        "IsOverlay": True,
        "Width": float(width),
        "Height": float(height),
        "OverlaySizeWarning": False,
        "MetadataVersion": 2.0,
        "EnableOnDashboardMessaging": False,
        "PitScreensIndexs": [],
    }


def write(track: map_view.Track, folder: str | Path) -> tuple[Path, Path]:
    """Write this track's `.djson` and its `.metadata`; answer both paths.

    `newline="\\n"` because the file is compared with the one in the tree byte for byte, and on
    Windows a text write would turn every line ending into `\\r\\n` and make it a different file.
    """
    target = Path(folder)
    target.mkdir(parents=True, exist_ok=True)
    projection = map_view.project(track, map_view.MAP_BOX)
    file = target / f"{dashboard_name(track.source)}.djson"
    file.write_text(json.dumps(dashboard(track, led.map_items(projection)), indent=1),
                    encoding="utf-8", newline="\n")
    beside = Path(str(file) + ".metadata")
    beside.write_text(json.dumps(metadata(track), indent=2), encoding="utf-8", newline="\n")
    return file, beside


FOLLOW_NAME = NAME


def write_follow(folder: str | Path) -> tuple[Path, Path]:
    """The one map overlay that follows the track the game is on: `Sim Coach map.djson`.

    Its dots are placed by Sim Coach from SimHub's map file for the current track, so the driver
    never picks a map: the same overlay shows Monza at Monza and the Nordschleife at the Nordschleife.
    """
    width, height = map_view.MAP_SIZE
    target = Path(folder)
    target.mkdir(parents=True, exist_ok=True)
    meta = {
        "Category": CATEGORY,
        "Title": FOLLOW_NAME,
        "Description": ("The track you are on, from SimHub's own map file, chosen by Sim Coach as you "
                        "drive: its dots light like a wheel's shift lights, with the car on it and a "
                        "ghost where the reference lap was at the same lap time."),
        "Author": "Sim Coach", "ScreenCount": 1.0, "InGameScreensIndexs": [0], "IdleScreensIndexs": [],
        "MainPreviewIndex": 0, "IsOverlay": True, "Width": float(width), "Height": float(height),
        "OverlaySizeWarning": False, "MetadataVersion": 2.0, "EnableOnDashboardMessaging": False,
        "PitScreensIndexs": [],
    }
    body = {
        "Variables": {"DashboardVariables": []},
        "DashboardDebugManager": {"WindowPositionSettings": {"IsFullScreen": False, "AllowTransparency": True}},
        "Version": 2,
        "Id": str(uuid.uuid5(uuid.NAMESPACE_URL, "simcoach/overlay/map/follow")),
        "BaseHeight": int(round(height)),
        "BaseWidth": int(round(width)),
        "BackgroundColor": "#FF000000",
        "Screens": [{
            "RenderingSkip": 0, "Name": "Screen1", "InGameScreen": True, "IdleScreen": False,
            "PitScreen": False,
            "ScreenId": str(uuid.uuid5(uuid.NAMESPACE_URL, "simcoach/overlay/map/follow/screen")),
            "AllowOverlays": True, "IsForegroundLayer": False, "IsOverlayLayer": False,
            "OverlayTriggerExpression": {"Expression": ""}, "ScreenEnabledExpression": {"Expression": ""},
            "OverlayMaxDuration": 0, "OverlayMinDuration": 0, "IsBackgroundLayer": False,
            "BackgroundColor": "#00FFFFFF", "Items": led.follow_items(),
            "IsEffectiveDelayConstrainer": True, "MinimumRefreshIntervalMS": 0.0,
        }],
        "SnapToGrid": False, "HideLabels": True, "ShowForeground": True, "ForegroundOpacity": 50.0,
        "ShowBackground": True, "BackgroundOpacity": 50.0, "ShowBoundingRectangles": False,
        "GridSize": 5, "Images": [], "Metadata": meta, "ShowOnScreenControls": False,
        "IsOverlay": True, "EnableClickThroughOverlay": True, "EnableOnDashboardMessaging": False,
    }
    file = target / f"{FOLLOW_NAME}.djson"
    file.write_text(json.dumps(body, indent=1), encoding="utf-8", newline="\n")
    beside = Path(str(file) + ".metadata")
    beside.write_text(json.dumps(meta, indent=2), encoding="utf-8", newline="\n")
    return file, beside


def map_files(folders: list[str | Path]) -> list[Path]:
    """Every `.shtl` in these folders, once each, in a stable order.

    Two folders can hold the same track (SimHub's cloud copy and the one this PC recorded); asking
    for it once keeps the printed list honest.
    """
    found: list[Path] = []
    seen: set[str] = set()
    for folder in folders:
        try:
            entries = sorted(Path(folder).glob("*.shtl"))
        except OSError:
            continue
        for entry in entries:
            key = os.path.normcase(str(entry.resolve()))
            if key in seen:
                continue
            seen.add(key)
            found.append(entry)
    return found


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--map", action="append", default=[],
                        help="one .shtl to draw (give it once per track)")
    parser.add_argument("--maps", action="append", default=[],
                        help="a folder of .shtl files (default: SimHub's own map folders)")
    parser.add_argument("--follow", action="store_true",
                        help="write the one map overlay that follows the track the game is on")
    parser.add_argument("--out", default=str(ROOT / "simhub" / "overlay"),
                        help="where the dashboards go")
    args = parser.parse_args(argv)
    if args.follow:
        file, _beside = write_follow(args.out)
        print(f"{file.name}: {len(led.follow_items())} item(s), one map that follows the track; "
              f"{file.stat().st_size} bytes")
        return 0

    files = [Path(name) for name in args.map]
    if files:
        files = list(dict.fromkeys(files))
    else:
        folders = args.maps or [str(root) for root in map_view.simhub_roots()]
        files = map_files(folders)
        if not files:
            print("no map file to draw: nothing in "
                  f"{', '.join(folders) or 'any folder'}. Give --maps <the folder SimHub keeps "
                  "its maps in>, or --map <one .shtl>.")
            return 1

    folder = Path(args.out)
    written = 0
    for path in files:
        try:
            track = map_view.read_shtl(path)
        except map_view.MapFileError as exc:
            print(f"skipped {Path(path).name}: {exc}")
            continue
        projection = map_view.project(track, map_view.MAP_BOX)
        built = led.map_items(projection)
        target, _beside = write(track, folder)
        measured = map_view.describe(projection)
        print(f"{target.name}: {len(built)} item(s), "
              f"{map_view.MAP_SIZE[0]:.0f}x{map_view.MAP_SIZE[1]:.0f}, "
              f"{target.stat().st_size} bytes, outline {measured['outline_px']} px in "
              f"{measured['dots']} dots")
        written += 1
    if not written:
        print("nothing was written: every map file named could not be read")
        return 1
    print(f"{written} map dashboard(s) in {folder}; run install-overlays.bat as administrator, "
          f"then pick the entry for the track you drive.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
