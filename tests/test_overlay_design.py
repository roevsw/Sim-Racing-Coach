"""What the two overlays say, how big they say it, and what they are worth over a bright frame.

The overlay files are generated from `tools/overlay/design.py`, so most of this test is about the
design rather than about JSON: that the files in the tree are the ones the generator writes, byte for
byte; that nothing is drawn behind the words; that every type size is three quarters of the size the
delivered v0.4.0 files carried; that every run is read with the outline that makes it readable; and
that each expression draws what it is meant to draw when its value is present and when it is not.

The expressions are judged by evaluating them (`tools/overlay/expr.py`), not by looking for a name:
an overlay that binds `BrakeInM` and then shows `0 m` when Sim Coach has no brake point looks correct
to a test that only greps for the name.

Run: `python -m pytest tests/test_overlay_design.py`.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from tools.overlay import contrast, dash, design, expr, render  # noqa: E402

OVERLAYS = REPO / "simhub" / "overlay"
SHIPPED = {spec["NAME"]: OVERLAYS / (spec.get("FILE", spec["NAME"]) + ".djson")
           for spec in design.LAYOUTS}

#: The size every run had in the delivered v0.4.0 overlays, by the file it was in. This is the table
#: the quarter-smaller change is checked against; it is written out here so a change to the design
#: cannot quietly move the reference as well.
V040 = {
    #: `speed label` (`KM/H`) and `gear label` (`GEAR`) were in the tower's row and are gone: the driver
    #: asked for the two words to come off both layouts and the numbers to stay.
    "Sim Coach overlay": {"speed": 64.0, "gear": 64.0,
                          "gear cue": 22.0, "corner arrow": 17.0, "corner name": 17.0,
                          "corner distance": 19.0, "corner speed": 19.0, "delta label": 10.5,
                          "delta": 30.0, "brake label": 10.5, "brake distance": 15.0,
                          "state": 12.0},
    #: the strip's `speed` and `gear` are not here any more: the strip draws no speed number and no
    #: gear number — the left of it is the speed trace and the three pedal bars, and
    #: `tests/test_overlay_trace.py` pins them. The tower still carries both, and its rows are above.
    "Sim Coach overlay (strip)": {"gear cue": 18.0, "corner arrow": 20.0,
                                  "corner name": 20.0, "corner distance": 24.0,
                                  "corner speed": 24.0, "corner note": 13.0, "delta label": 10.5,
                                  "delta": 38.0, "brake label": 10.5, "brake distance": 34.0,
                                  "state": 13.0},
}


def dashboard(name: str) -> dict:
    return json.loads(SHIPPED[name].read_text(encoding="utf-8-sig"))


def items(name: str) -> list[dict]:
    return dashboard(name)["Screens"][0]["Items"]


def named(name: str, item: str) -> dict:
    matches = [one for one in items(name) if one["Name"] == item]
    assert len(matches) == 1, f"{name}: {item} is not one item"
    return matches[0]


def expression(item: dict, binding: str) -> str:
    return item["Bindings"][binding]["Formula"]["Expression"]


def state(**values) -> dict:
    """A frame to evaluate against: everything unknown unless it is named here."""
    return dict(values)


# ------------------------------------------------------------------ the files the generator writes
@pytest.mark.parametrize("spec", design.LAYOUTS, ids=lambda spec: spec["NAME"])
def test_the_shipped_overlay_is_the_file_the_generator_writes(spec, tmp_path) -> None:
    """Byte for byte: a shipped overlay that differs from its own generator is a file nobody can
    reproduce, and the last release shipped exactly that."""
    written = dash.write(spec, tmp_path)
    shipped = SHIPPED[spec["NAME"]]
    assert shipped.read_bytes() == written[0].read_bytes(), (
        f"{shipped.name} is not what tools/overlay/design.py writes")
    assert Path(str(shipped) + ".metadata").read_bytes() == written[1].read_bytes()


#: Keys a TextItem may carry, and where each was seen. The v0.4.0 files carried all of these except
#: the last four, which come from the driver's own dashboard (`RSC - SimHUD Projection.djson`): the
#: shadow on every text item, the weight as a weight, wrapping on a list of words, and the blink.
TEXT_KEYS = {
    "$type", "IsTextItem", "Font", "FontWeight", "FontSize", "Text", "TextColor",
    "HorizontalAlignment", "VerticalAlignment", "BackgroundColor", "Height", "Left", "Top",
    "Visible", "Width", "IsEffectiveDelayConstrainer", "IsFreezed", "Name", "RenderingSkip",
    "MinimumRefreshIntervalMS", "Bindings", "ShadowBlur", "ShadowColor", "TextWrapping",
    "BlinkEnabled",
}
RECT_KEYS = {
    "$type", "IsRectangleItem", "BackgroundColor", "BorderStyle", "Height", "Left", "Top",
    "Visible", "Width", "IsEffectiveDelayConstrainer", "IsFreezed", "Name", "RenderingSkip",
    "MinimumRefreshIntervalMS", "Bindings", "RadiusTopLeft", "RadiusTopRight", "RadiusBottomLeft",
    "RadiusBottomRight",
}
#: `Top` and `Left` are the positions a formula decides. Both are in installed dashboards: the
#: driver's own `RSC - SimHUD Projection.djson` binds `Top` on its five trace charts and its steering
#: dial, and this tree's own map overlay binds `Left` and `Top` on its two dots (see
#: `tools/overlay/make_map_overlay.py`). The strip's speed trace is the first thing here that binds a
#: `Top`, because it is the first thing whose *place* is the reading.
BINDINGS = {"Text", "Visible", "Width", "Top", "Left", "TextColor", "BlinkEnabled"}


@pytest.mark.parametrize("name", sorted(V040), ids=sorted(V040))
def test_every_key_written_is_one_a_dashboard_already_carries(name) -> None:
    """A key SimHub does not know is a file it refuses; that happened once, with `FontStyle: Bold`."""
    for item in items(name):
        allowed = TEXT_KEYS if item.get("IsTextItem") else RECT_KEYS
        assert set(item) <= allowed, (name, item["Name"], sorted(set(item) - allowed))
        assert set(item["Bindings"]) <= BINDINGS, (name, item["Name"], set(item["Bindings"]))
        for binding in item["Bindings"].values():
            assert binding["Mode"] in (2, 4)
            if binding["Mode"] == 4:
                assert {"StartColor", "EndColor", "StartColorValue", "EndColorValue"} <= set(binding)


@pytest.mark.parametrize("name", sorted(V040), ids=sorted(V040))
def test_the_list_entry_simhub_shows_keeps_its_name(name) -> None:
    """The rig's SimHub already lists these two overlays; an update must replace them, not add two."""
    metadata = json.loads(Path(str(SHIPPED[name]) + ".metadata").read_text(encoding="utf-8-sig"))
    assert metadata["Title"] == name
    assert metadata["Category"] == "Sim Coach"
    assert metadata["IsOverlay"] is True
    assert metadata["Width"] == dashboard(name)["BaseWidth"]
    assert metadata["Height"] == dashboard(name)["BaseHeight"]


@pytest.mark.parametrize("spec", design.LAYOUTS, ids=lambda spec: spec["NAME"])
def test_no_item_is_drawn_behind_the_words(spec) -> None:
    """No background at all: no plate, no box. Every filled item is a mark, and a mark keeps clear.

    The rule the driver paid for is that nothing is *behind the words*: the road is the backdrop. So
    there are two things to check and one length that decides the first — a filled item more than eight
    pixels tall is a plate — and then that no filled item covers a text run's box. The strip's marks
    are its rails (two or three pixels), its three pedal tracks and bars (five) and its trace (three
    and five), and the tallest of them is eight pixels of nothing but the bar it is.
    """
    drawn = items(spec["NAME"])
    blocks = [one for one in drawn if one.get("IsRectangleItem")]
    assert blocks
    words = [one for one in drawn if one.get("IsTextItem") and " outline " not in one["Name"]]
    for block in blocks:
        assert block["Height"] <= 8, f"{block['Name']} is {block['Height']} px tall: that is a plate"
        left, top = float(block["Left"]), float(block["Top"])
        right, bottom = left + float(block["Width"]), top + float(block["Height"])
        for word in words:
            other = (float(word["Left"]), float(word["Top"]),
                     float(word["Left"]) + float(word["Width"]),
                     float(word["Top"]) + float(word["Height"]))
            across = min(right, other[2]) - max(left, other[0])
            down = min(bottom, other[3]) - max(top, other[1])
            assert not (across > 0 and down > 0), (
                f"{block['Name']} is drawn under {word['Name']}")
    for one in drawn:
        if one.get("IsTextItem"):
            colour = one["BackgroundColor"].upper()
            assert colour in ("#00FFFFFF", "#00000000"), (
                f"{one['Name']} carries a background {colour}")
    assert dashboard(spec["NAME"])["Screens"][0]["BackgroundColor"].upper() in ("#00FFFFFF",
                                                                               "#00000000")


@pytest.mark.parametrize("name", sorted(V040), ids=sorted(V040))
def test_every_type_size_is_three_quarters_of_the_delivered_one(name) -> None:
    for run, size in V040[name].items():
        assert named(name, run)["FontSize"] == pytest.approx(size * 0.75, abs=0.001), (
            f"{name}: {run} is {named(name, run)['FontSize']} px, not {size} × 0.75")


@pytest.mark.parametrize("name", sorted(V040), ids=sorted(V040))
def test_every_run_is_drawn_with_its_outline_and_its_shadow(name) -> None:
    """Eight copies on the eight neighbours in near-black, then the run itself with a small shadow."""
    drawn = items(name)
    runs = [one for one in drawn if one.get("IsTextItem") and " outline " not in one["Name"]]
    assert runs
    for run in runs:
        copies = [one for one in drawn if one["Name"].startswith(run["Name"] + " outline ")]
        assert len(copies) == len(dash.NEIGHBOURS), (run["Name"], len(copies))
        offsets = {(copy["Left"] - run["Left"], copy["Top"] - run["Top"]) for copy in copies}
        assert offsets == {(float(dx), float(dy)) for dx, dy in dash.NEIGHBOURS}, run["Name"]
        for copy in copies:
            assert copy["TextColor"].upper() == design.OUTLINE.upper(), copy["Name"]
            assert "ShadowBlur" not in copy, f"{copy['Name']} carries its own shadow"
            assert expression(copy, "Text") == expression(run, "Text"), copy["Name"]
            if "Visible" in run["Bindings"]:
                assert expression(copy, "Visible") == expression(run, "Visible"), copy["Name"]
        assert run.get("ShadowBlur") == design.SHADOW[0]
        assert run.get("ShadowColor").upper() == design.SHADOW[1].upper()


def test_the_text_is_slightly_transparent_and_the_warnings_are_not() -> None:
    """88 % on the readings; the three warnings at full opacity, which is what contrast needs."""
    transparent, opaque = [], []
    for name in V040:
        for run in items(name):
            if not run.get("IsTextItem") or " outline " in run["Name"]:
                continue
            alpha = int(run["TextColor"][1:3], 16)
            (transparent if alpha < 255 else opaque).append(run["Name"])
    assert transparent, "nothing is transparent"
    assert 0.8 <= int(design.ALPHA, 16) / 255 <= 0.95, "88 % is what the report says"
    for warning in ("gear cue", "brake distance", "pit limiter"):
        assert warning in opaque, f"{warning} fades into the track with the rest"


# ------------------------------------------------------------------ what each expression means
def test_speed_is_rounded_so_a_stopped_car_does_not_flicker() -> None:
    speed = named("Sim Coach overlay", "speed")
    text = expression(speed, "Text")
    assert expr.value(text, state(**{"DataCorePlugin.GameData.NewData.SpeedKmh": 252.4})) == "252"
    assert expr.value(text, state(**{"DataCorePlugin.GameData.NewData.SpeedKmh": 0.04})) == "0"
    assert expr.value(text, state()) is None, "an unknown speed must draw nothing"


def test_gear_shows_a_value_or_nothing() -> None:
    gear = named("Sim Coach overlay", "gear")
    text = expression(gear, "Text")
    assert expr.value(text, state(**{"DataCorePlugin.GameData.NewData.Gear": "N"})) == "N"
    assert expr.value(text, state()) is None


def test_the_gear_flashes_at_the_rev_limit_and_on_a_gear_that_did_not_take() -> None:
    """Two triggers, both measured on the recorded drive, and nothing else.

    The rev limit: `MaxRpm` is 12 600 rpm on that drive and `Rpms` reaches 13 684, so the ceiling is
    crossed rather than approached. A gear that did not take: neutral, the clutch out, the car rolling
    — three times in eight laps, two of them real.
    """
    gear = named("Sim Coach overlay", "gear")
    blink = expression(gear, "BlinkEnabled")
    fade = gear["Bindings"]["TextColor"]
    at_limit = state(**{"DataCorePlugin.GameData.NewData.Rpms": 12800.0,
                        "DataCorePlugin.GameData.NewData.MaxRpm": 12600.0,
                        "DataCorePlugin.GameData.NewData.CarSettings_RPMRedLineReached": 1})
    missed = state(**{"DataCorePlugin.GameData.NewData.Gear": "N",
                      "DataCorePlugin.GameData.NewData.Clutch": 0.0,
                      "DataCorePlugin.GameData.NewData.SpeedKmh": 120.0})
    rolling = state(**{"DataCorePlugin.GameData.NewData.Gear": "5",
                       "DataCorePlugin.GameData.NewData.Clutch": 0.0,
                       "DataCorePlugin.GameData.NewData.SpeedKmh": 250.0})
    standing = state(**{"DataCorePlugin.GameData.NewData.Gear": "N",
                        "DataCorePlugin.GameData.NewData.Clutch": 0.0,
                        "DataCorePlugin.GameData.NewData.SpeedKmh": 0.0})
    assert expr.value(blink, state()) == 0, "a closed game must not flash"
    assert expr.value(blink, at_limit) == 1
    assert expr.value(blink, missed) == 1
    assert expr.value(blink, rolling) == 0, "a gear in, the clutch out: nothing to say"
    assert expr.value(blink, standing) == 0, "standing in neutral is not a missed gear"
    assert expr.value(blink, state(**{"DataCorePlugin.GameData.NewData.Gear": "N",
                                         "DataCorePlugin.GameData.NewData.Clutch": 0.8,
                                         "DataCorePlugin.GameData.NewData.SpeedKmh": 120.0})) == 0, (
        "neutral with the clutch in is a gear being chosen, not one that did not take")
    assert render.text_colour(gear, rolling) == render.colour(design.WHITE)
    assert render.text_colour(gear, at_limit) == render.colour(design.RED)
    assert fade["Mode"] == 4 and fade["EndColor"].upper() == design.RED.upper()


def test_no_element_flashes_for_grinding_because_nothing_can_see_it() -> None:
    """No field in SimHub's API and none in AMS2's shared memory says the gears ground."""
    for name in V040:
        whole = SHIPPED[name].read_text(encoding="utf-8-sig").lower()
        assert "grind" not in whole, f"{SHIPPED[name].name} draws a grind"


def test_a_word_that_is_unknown_is_not_drawn() -> None:
    corner = named("Sim Coach overlay", "corner name")
    assert expr.value(expression(corner, "Visible"), state()) is False
    assert expr.value(expression(corner, "Visible"),
                         state(**{"SimCoachOverlay.CornerName": "unknown"})) is False
    assert expr.value(expression(corner, "Visible"),
                         state(**{"SimCoachOverlay.CornerName": "KALLENHARD 1"})) is True
    assert expr.value(expression(corner, "Text"),
                         state(**{"SimCoachOverlay.CornerName": "unknown"})) == "unknown"
    assert expr.value(expression(corner, "Text"), state()) is None


def test_the_arrow_is_drawn_the_way_the_plugin_spells_the_direction() -> None:
    arrow = named("Sim Coach overlay", "corner arrow")
    text = expression(arrow, "Text")
    assert expr.value(text, state(**{"SimCoachOverlay.CornerDirection": "left"})) == "◄"
    assert expr.value(text, state(**{"SimCoachOverlay.CornerDirection": "right"})) == "►"
    assert expr.value(text, state()) is None


def test_a_number_with_a_unit_is_rounded_and_joined_in_the_formula() -> None:
    brake = named("Sim Coach overlay", "brake distance")
    text = expression(brake, "Text")
    assert expr.value(text, state(**{"SimCoachOverlay.BrakeInM": 97.4})) == "97 m"
    assert expr.value(text, state()) is None
    assert expr.value(expression(brake, "Visible"), state()) is False
    assert expr.value(expression(brake, "Visible"),
                         state(**{"SimCoachOverlay.BrakeInM": 97.4})) is True


def test_a_negative_brake_point_does_not_show_a_countdown() -> None:
    """Once the corner is entered the brake point is behind the car, and there is nothing to say."""
    brake = named("Sim Coach overlay", "brake distance")
    assert expr.value(expression(brake, "Visible"),
                         state(**{"SimCoachOverlay.BrakeInM": -3.0})) is False


def test_the_delta_is_shown_as_a_signed_number_or_not_at_all() -> None:
    delta = named("Sim Coach overlay", "delta")
    assert expr.value(expression(delta, "Text"),
                         state(**{"SimCoachOverlay.DeltaBest": -0.42})) == -0.42
    assert expr.value(expression(delta, "Visible"), state()) is False
    assert delta["Bindings"]["Text"]["FormatString"] == "+0.00;-0.00"


def test_the_pit_line_says_the_lane_the_box_and_the_limiter() -> None:
    """The driver asked for the pit: the lane is named, and the limiter's state beside it."""
    lane = named("Sim Coach overlay", "pit name")
    text = expression(lane, "Text")
    in_lane = {"DataCorePlugin.GameData.NewData.IsInPitLane": 1}
    in_box = {"DataCorePlugin.GameData.NewData.IsInPit": 1}
    assert expr.value(text, state(**in_lane)) == "PIT LANE"
    assert expr.value(text, state(**in_box)) == "PIT BOX"
    assert expr.value(text, state()) == ""
    assert expr.value(expression(lane, "Visible"), state()) is False
    assert expr.value(expression(lane, "Visible"), state(**in_lane)) is True

    limiter = named("Sim Coach overlay", "pit limiter")
    word = expression(limiter, "Text")
    on = dict(in_lane, **{"DataCorePlugin.GameData.NewData.PitLimiterOn": 1})
    assert expr.value(word, state(**on)) == "LIMITER ON"
    assert expr.value(word, state(**in_lane)) == "LIMITER OFF"
    assert expr.value(expression(limiter, "Visible"), state()) is False
    assert expr.value(expression(limiter, "Visible"), state(**on)) is True, (
        "the limiter can be on before the line, and the driver asked to see it")
    assert render.text_colour(limiter, state(**on)) == render.colour(design.AMBER)
    assert render.text_colour(limiter, state(**in_lane)) == render.colour(design.RED)


def test_the_line_of_words_appears_only_when_there_is_news() -> None:
    notice = named("Sim Coach overlay", "state")
    text = expression(notice, "Text")
    visible = expression(notice, "Visible")
    assert expr.value(text, state(**{"SimCoachOverlay.IsLive": True,
                                        "SimCoachOverlay.Recording": True})) is None
    assert expr.value(text, state(**{"SimCoachOverlay.IsLive": False,
                                        "SimCoachOverlay.Sentence": ""})) == "SIM COACH CLOSED"
    assert expr.value(text, state(**{"SimCoachOverlay.IsLive": True,
                                        "SimCoachOverlay.Recording": False})) == "NOT RECORDING"
    assert expr.value(text, state(**{"SimCoachOverlay.IsLive": False,
                                        "SimCoachOverlay.Sentence": "no lap covers the track"})) \
        == "no lap covers the track"
    assert expr.value(visible, state(**{"SimCoachOverlay.IsLive": True,
                                           "SimCoachOverlay.Recording": True})) is False


def test_every_shipped_expression_is_one_the_checker_can_read() -> None:
    """Nothing in either file uses a function or a form this tree cannot evaluate."""
    for name in V040:
        for run in items(name):
            for binding in (run.get("Bindings") or {}).values():
                expr.parse(binding["Formula"]["Expression"])


# ------------------------------------------------------------------ what the text is worth
def test_every_run_reaches_the_contrast_it_needs_over_a_bright_frame_and_a_dark_one() -> None:
    """The measurement, run again on the shipped files: 188 runs over five frames of a drive.

    The ratio is the run's words against the one-pixel band around them (the outline) — see
    `tools/overlay/contrast.py` for why that band is the number and why the backdrop is photographed
    pixels rather than a colour. The floor is the table's own size less a margin: the strip's speed and
    gear numbers and their two labels are gone (its left side is the speed trace and the pedals now), so
    188 runs is the shipped design, and a number near zero would be a measurement that found nothing.
    """
    rows = contrast.run(OVERLAYS)
    assert len(rows) >= 180, f"only {len(rows)} runs measured"
    short = [(row["layout"], row["item"], row["backdrop"], round(row["text_outline"], 2))
             for row in rows if row["text_outline"] < row["needs"]]
    assert not short, short


@pytest.mark.parametrize("name", sorted(V040), ids=sorted(V040))
def test_the_preview_picture_is_shipped_and_is_the_dashboard(name) -> None:
    picture = Path(str(SHIPPED[name]) + ".png")
    assert picture.exists(), f"{picture.name} is missing: SimHub's list shows an empty space"
    from PIL import Image

    with Image.open(picture) as image:
        assert image.mode == "RGBA"
        assert image.size == (int(dashboard(name)["BaseWidth"]),
                              int(dashboard(name)["BaseHeight"]))
        alpha = image.getchannel("A")
        assert sum(1 for value in alpha.getdata() if value > 8) > 2000, "the picture is empty"


def test_nothing_the_driver_reads_mentions_how_the_work_was_done() -> None:
    banned = re.compile(r"\b(round|TODO|FIXME|hack)\b", re.IGNORECASE)
    for name in V040:
        text = SHIPPED[name].read_text(encoding="utf-8-sig")
        literals = re.findall(r"'([^']*)'", text)
        found = [word for word in banned.findall(" ".join(literals))]
        assert not found, (SHIPPED[name].name, found)
        for item in items(name):
            assert not banned.search(item["Name"]), (SHIPPED[name].name, item["Name"])
