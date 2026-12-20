"""The strip overlay: 640 x 64, three pedal bars and five SimHub `ChartItem` lines.

The driver asked for a strip that shows the inputs and the speed as continuous lines, not a block of
plates, and `tools/overlay/strip.py` writes it: `simhub/overlay/Sim Coach overlay-2.djson` is that
file, eight items and nothing else. This deck pins what the shipped file says and what it may not say:

* **the file is the generator's**: byte for byte, with its metadata, so a shipped dashboard nobody
  can reproduce fails here first;
* **the three bars are SimHub's own gauges** (`LinearGaugeItem`, vertical, 0 to 100) reading SimHub's
  own pedals — clutch, brake and throttle, in the order they sit on the rig;
* **the five lines are SimHub's own charts** (`ChartItem`, 150 points at 60 ms): the reference lap's
  speed at the car's own metre (`ReferenceSpeedKmh`, violet, hidden while there is no reference lap),
  the car's speed (white), then clutch, brake and throttle in the bars' colours;
* **nothing is a number in a box**: no text item at all, no speed reading and no gear reading;
* **the whole file fits its 640 x 64 canvas** and every name it reads is one the plugin or SimHub
  publishes;
* **the 18-column speed trace is gone**: the feed, the plugin and the dashboards carry no `trace`
  block and no `TraceLive`/`TraceRef` name.

Nothing here claims anything about how SimHub draws a `ChartItem` or a `LinearGaugeItem`: that is the
rig's step. What is checked is the file, the names and the renderer's picture of it.

Run: `python -m pytest tests/test_overlay_trace.py`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from core import overlay_feed as feed_module
from tools.overlay import expr, formulas, ncalc, render, samples, strip

REPO = Path(__file__).resolve().parent.parent
OVERLAYS = REPO / "simhub" / "overlay"
STRIP_FILE = OVERLAYS / (strip.NAME + ".djson")
PLUGIN = REPO / "simhub" / "SimCoachOverlay.cs"
VALUES = REPO / "simhub" / "CoachValues.cs"

GAME = "DataCorePlugin.GameData.NewData."
PEDALS = (("clutch", "Clutch", strip.CLUTCH), ("brake", "Brake", strip.BRAKE),
          ("throttle", "Throttle", strip.THROTTLE))
LINES = (
    ("reference speed line", "[SimCoachOverlay.ReferenceSpeedKmh]", strip.REFERENCE, 0.0,
     strip.SPEED_MAX_KMH),
    ("speed line", f"[{GAME}SpeedKmh]", strip.SPEED, 0.0, strip.SPEED_MAX_KMH),
    ("clutch line", f"[{GAME}Clutch]", strip.CLUTCH, -1.0, 101.0),
    ("brake line", f"[{GAME}Brake]", strip.BRAKE, -1.0, 101.0),
    ("throttle line", f"[{GAME}Throttle]", strip.THROTTLE, -1.0, 101.0),
)


def _dashboard() -> dict:
    return json.loads(STRIP_FILE.read_text(encoding="utf-8-sig"))


def _items() -> list[dict]:
    return _dashboard()["Screens"][0]["Items"]


def _named(name: str) -> dict:
    matches = [item for item in _items() if item["Name"] == name]
    assert len(matches) == 1, f"{name} is not one item"
    return matches[0]


def expression(item: dict, binding: str) -> str:
    return item["Bindings"][binding]["Formula"]["Expression"]


def _state(plugin: str = "known", **overrides) -> dict:
    """A state of the world for the formulas: every sample name there, some values replaced."""
    values = samples.scenario(plugin, "running")
    for name, value in overrides.items():
        key = name if "." in name else f"{formulas.PLUGIN}.{name}"
        assert key in values, name
        values[key] = value
    return values


# ------------------------------------------------------------------ the file the generator writes
def test_the_shipped_strip_is_the_file_the_generator_writes(tmp_path: Path) -> None:
    """Byte for byte: the strip in the tree is what `tools/overlay/strip.py` writes, metadata and all."""
    written = strip.write(tmp_path)
    assert written.name == "Sim Coach overlay-2.djson"
    assert STRIP_FILE.read_bytes() == written.read_bytes(), (
        f"{STRIP_FILE.name} is not what tools/overlay/strip.py writes")
    assert Path(str(STRIP_FILE) + ".metadata").read_bytes() == \
        Path(str(written) + ".metadata").read_bytes()


def test_the_strip_is_640_by_64_with_exactly_eight_items() -> None:
    """The two numbers and the eight items are the design: three bars and five lines, nothing else."""
    dashboard = _dashboard()
    assert (dashboard["BaseWidth"], dashboard["BaseHeight"]) == (640, 64)
    assert isinstance(dashboard["BaseWidth"], int) and isinstance(dashboard["BaseHeight"], int)
    items = _items()
    assert [item["Name"] for item in items] == [
        "clutch bar", "brake bar", "throttle bar",
        "reference speed line", "speed line", "clutch line", "brake line", "throttle line"]
    assert len(items) == 8
    assert dashboard["Screens"][0]["BackgroundColor"].upper() in ("#00FFFFFF", "#00000000")
    metadata = json.loads(Path(str(STRIP_FILE) + ".metadata").read_text(encoding="utf-8-sig"))
    assert metadata["Title"] == strip.TITLE == "Sim Coach overlay (strip)"
    assert metadata["Category"] == "Sim Coach"
    assert (metadata["Width"], metadata["Height"]) == (640.0, 64.0)
    assert metadata["IsOverlay"] is True


LINEAR_KEYS = {
    "$type", "IsLinearGauge", "GaugeOrientation", "GaugeAlignment", "AutoSize", "GaugeColor",
    "AlternateGaugeColor", "UseAlternateStyle", "Minimum", "Maximum", "Value", "Steps", "PAW",
    "BackgroundColor", "Height", "Left", "Top", "Visible", "Width", "IsEffectiveDelayConstrainer",
    "IsFreezed", "Name", "RenderingSkip", "MinimumRefreshIntervalMS", "Bindings",
}
CHART_KEYS = {
    "$type", "ChartSuspended", "ChartEnabled", "CurrentValue", "Minimum", "UseMinimum", "UseMaximum",
    "LineColor", "LineTickness", "Maximum", "PointsCount", "BackgroundColor", "Height", "Left", "Top",
    "Visible", "Width", "IsEffectiveDelayConstrainer", "IsFreezed", "Name", "RenderingSkip",
    "MinimumRefreshIntervalMS", "Bindings",
}


def test_every_key_written_is_one_the_installed_dashboards_carry() -> None:
    """A key SimHub does not know is a file it refuses; every key here is SimHUD Projection's own.

    The bars are `LinearGaugeItem` and the lines `ChartItem`, the two items the driver's own SimHub
    9.13 HUD uses for its gauges and its five traces; the key sets are the ones that HUD writes.
    """
    for item in _items():
        if item.get("IsLinearGauge"):
            assert item["$type"].startswith(
                "SimHub.Plugins.OutputPlugins.GraphicalDash.Models.LinearGaugeItem")
            assert set(item) <= LINEAR_KEYS, sorted(set(item) - LINEAR_KEYS)
        else:
            assert item["$type"].startswith(
                "SimHub.Plugins.OutputPlugins.GraphicalDash.Models.ChartItem")
            assert set(item) <= CHART_KEYS, sorted(set(item) - CHART_KEYS)
        for binding in item["Bindings"].values():
            assert binding["Mode"] == 2
            assert set(binding) == {"Formula", "Mode", "TargetPropertyName"}, sorted(binding)
            assert binding["TargetPropertyName"] in ("Value", "CurrentValue", "Visible")


# --------------------------------------------------------------------------- the three pedal bars
def test_the_pedal_bars_are_simhubs_own_gauges_on_simhubs_own_pedals() -> None:
    """Clutch, brake and throttle: one vertical 0–100 bar each, in the pedals' own colours."""
    lefts = {"clutch bar": 4.0, "brake bar": 16.0, "throttle bar": 28.0}
    for name, channel, colour in PEDALS:
        bar = _named(f"{name} bar")
        assert bar["$type"].startswith(
            "SimHub.Plugins.OutputPlugins.GraphicalDash.Models.LinearGaugeItem")
        assert bar["IsLinearGauge"] is True
        assert bar["GaugeOrientation"] == 1 and bar["GaugeAlignment"] == 0
        assert bar["AutoSize"] is False
        assert (bar["Minimum"], bar["Maximum"]) == (0.0, 100.0)
        assert bar["GaugeColor"].upper() == colour.upper()
        assert bar["AlternateGaugeColor"].upper() == colour.upper()
        assert bar["UseAlternateStyle"] is False
        assert bar["BackgroundColor"].upper() == strip.BAR_TRACK.upper()
        assert bar["Left"] == pytest.approx(lefts[f"{name} bar"])
        assert bar["Top"] == pytest.approx(float(strip.PAD))
        assert bar["Width"] == pytest.approx(float(strip.BAR_W))
        assert bar["Height"] == pytest.approx(float(strip.HEIGHT - 2 * strip.PAD))
        formula = expression(bar, "Value")
        assert f"[{GAME}{channel}]" in formula, formula
        assert "SimCoachOverlay." not in formula, "a pedal bar reads SimHub's own pedal, not Sim Coach's"
        assert ncalc.evaluate(formula, _state(**{f"{GAME}{channel}": 84.0})) == 84.0
        assert ncalc.evaluate(formula, _state(**{f"{GAME}{channel}": None})) == 0.0, (
            "a pedal the game does not send draws a bar at rest, not an error")


# -------------------------------------------------------------------------------- the five lines
def test_the_five_lines_are_simhubs_own_charts_with_the_laps_speeds_and_the_pedals() -> None:
    """Five `ChartItem`s over one box: reference speed, speed, clutch, brake, throttle."""
    for name, reference, colour, low, high in LINES:
        line = _named(name)
        assert line["$type"].startswith("SimHub.Plugins.OutputPlugins.GraphicalDash.Models.ChartItem")
        assert line["ChartEnabled"] is True and line["ChartSuspended"] is False
        assert line["PointsCount"] == strip.POINTS == 150.0
        assert line["MinimumRefreshIntervalMS"] == strip.REFRESH_MS == 60.0
        assert line["RenderingSkip"] == strip.SKIP == 6
        assert line["LineTickness"] == 2
        assert line["LineColor"].upper() == colour.upper()
        assert line["UseMinimum"] is True and line["UseMaximum"] is True
        assert (line["Minimum"], line["Maximum"]) == (float(low), float(high))
        assert line["Left"] == pytest.approx(float(strip.CHART_LEFT))
        assert line["Top"] == pytest.approx(float(strip.PAD))
        assert line["Width"] == pytest.approx(float(strip.WIDTH - strip.CHART_LEFT - strip.PAD))
        assert line["Height"] == pytest.approx(float(strip.HEIGHT - 2 * strip.PAD))
        formula = expression(line, "CurrentValue")
        assert reference in formula, formula
        assert ncalc.evaluate(formula, _state(**{reference[1:-1]: 123.5})) == 123.5
        # a value the game or Sim Coach has not sent is zero, and the item's own range decides where
        assert ncalc.evaluate(formula, _state(**{reference[1:-1]: None})) == 0.0


def test_only_the_reference_line_is_hidden_when_there_is_no_reference_lap() -> None:
    """The violet line needs a reference lap; the other four are always there."""
    reference = _named("reference speed line")
    visible = expression(reference, "Visible")
    assert "[SimCoachOverlay.ReferenceSpeedKmh]" in visible
    assert ncalc.shows(visible, _state(ReferenceSpeedKmh=241.5), "Visible") == "shown"
    assert ncalc.shows(visible, _state(ReferenceSpeedKmh=None), "Visible") == "hidden"
    assert ncalc.shows(visible, samples.scenario("absent"), "Visible") == "hidden"
    for name, _reference, _colour, _low, _high in LINES[1:]:
        line = _named(name)
        assert "Visible" not in (line.get("Bindings") or {}), f"{name} hides itself"
        assert line["Visible"] is True


def test_the_strip_draws_no_text_at_all_no_speed_number_and_no_gear_number() -> None:
    """The strip is inputs and lines only: no text item, no speed reading, no gear cue."""
    items = _items()
    assert not [item for item in items if item.get("IsTextItem")]
    names = {item["Name"] for item in items}
    for gone in ("speed", "speed label", "gear", "gear label", "gear cue", "corner name"):
        assert gone not in names, f"the strip still draws {gone}"
    for item in items:
        assert "Text" not in (item.get("Bindings") or {}), item["Name"]


def test_the_strip_fits_its_own_canvas_and_the_bars_keep_clear_of_the_charts() -> None:
    for item in _items():
        left, top = float(item["Left"]), float(item["Top"])
        width, height = float(item["Width"]), float(item["Height"])
        assert 0.0 <= left and left + width <= float(strip.WIDTH), item["Name"]
        assert 0.0 <= top and top + height <= float(strip.HEIGHT), item["Name"]
    bars_right = max(float(_named(f"{name} bar")["Left"]) + float(_named(f"{name} bar")["Width"])
                     for name, _channel, _colour in PEDALS)
    chart_left = min(float(_named(name)["Left"]) for name, *_rest in LINES)
    assert bars_right < chart_left, "a chart is drawn over a bar"


def test_no_two_items_in_a_shipped_file_share_a_name() -> None:
    """SimHub lists items by name, and so does every test that looks one up."""
    for path in sorted(OVERLAYS.glob("*.djson")):
        items = json.loads(path.read_text(encoding="utf-8-sig"))["Screens"][0]["Items"]
        names = [item["Name"] for item in items]
        repeated = sorted({name for name in names if names.count(name) > 1})
        assert not repeated, f"{path.name}: {repeated}"


# ------------------------------------------------------------------------------------ the names
def test_every_name_the_strip_reads_is_one_the_plugin_or_simhub_publishes() -> None:
    """The strip's only Sim Coach value is `ReferenceSpeedKmh`; everything else is SimHub's own."""
    plugin_source = PLUGIN.read_text(encoding="utf-8")
    published = set(re.findall(r'Attach\("([^"]+)"', plugin_source))
    assert "ReferenceSpeedKmh" in published
    listed = plugin_source[plugin_source.index("public const string PublishedList ="):]
    listed = listed[:listed.index(";")]
    assert "ReferenceSpeedKmh" in listed
    assert 'values.ReferenceSpeedKmh = reference.Number("speed_here_kmh");' in \
        VALUES.read_text(encoding="utf-8"), "the plugin does not read the reference speed the strip binds"
    used_plugin, used_game = set(), set()
    for item in _items():
        for entry in (item.get("Bindings") or {}).values():
            formula = entry["Formula"]["Expression"]
            for name in ncalc.properties(formula):
                if name.startswith(formulas.PLUGIN + "."):
                    used_plugin.add(name[len(formulas.PLUGIN) + 1:])
                else:
                    assert name.startswith(GAME), name
                    used_game.add(name)
    assert used_plugin == {"ReferenceSpeedKmh"}, sorted(used_plugin)
    assert used_plugin <= published, sorted(used_plugin - published)
    assert used_game, "the strip reads nothing from the game"
    assert used_game <= set(samples.GAME_RUNNING), sorted(used_game - set(samples.GAME_RUNNING))
    assert used_game == {f"{GAME}SpeedKmh", f"{GAME}Clutch", f"{GAME}Brake", f"{GAME}Throttle"}


def test_the_plugin_no_longer_publishes_the_18_column_trace() -> None:
    """The trace block is gone from the feed, the plugin and the dashboards that never drew it."""
    plugin_source = PLUGIN.read_text(encoding="utf-8")
    values_source = VALUES.read_text(encoding="utf-8")
    for gone in ("TraceLive", "TraceRef", "TraceColumns"):
        assert gone not in plugin_source, f"SimCoachOverlay.cs still carries {gone}"
        assert gone not in values_source, f"CoachValues.cs still carries {gone}"
    for gone in ("trace_block", "SpeedHistory", "TRACE_COLUMNS", "TRACE_BEHIND_M", "TRACE_AHEAD_M",
                 "TRACE_WIDTH_PX", "TRACE_SCALE_STEP_KMH", "TraceLive", "TraceRef"):
        assert not hasattr(feed_module, gone), f"core/overlay_feed.py still carries {gone}"
    assert "trace" not in feed_module.nothing_yet(why="nothing yet")
    for path in sorted(OVERLAYS.glob("*.djson")):
        whole = path.read_text(encoding="utf-8-sig")
        assert "TraceLive" not in whole and "TraceRef" not in whole, path.name


def test_the_formula_that_feeds_a_gauge_is_the_catalogues_own_form() -> None:
    """`isnull([X], 0)` is one named form (`value_or_zero`), so its meaning has one home."""
    for item in _items():
        for binding in (item.get("Bindings") or {}).values():
            formula = binding["Formula"]["Expression"]
            names = ncalc.properties(formula)
            assert len(names) == 1, formula
            if binding["TargetPropertyName"] == "Visible":
                assert formula == formulas.is_known(f"[{names[0]}]"), formula
            else:
                assert formula == formulas.value_or_zero(f"[{names[0]}]"), formula
    assert formulas.value_or_zero("[DataCorePlugin.GameData.NewData.Throttle]") == \
        "isnull([DataCorePlugin.GameData.NewData.Throttle], 0)"


# ----------------------------------------------------------------------------------- what it costs
def test_the_strip_is_eight_items_and_nine_bindings() -> None:
    """What SimHub draws and re-evaluates for the strip, counted against the file.

    Three gauges with one `Value` binding each; five charts with one `CurrentValue` binding each and
    one more `Visible` on the reference line: eight items, nine bindings. The three gauges ask to be
    redrawn every 20 ms and the five charts hold 150 points each at 60 ms.
    """
    items = _items()
    assert len(items) == 8
    bindings = sum(len(item.get("Bindings") or {}) for item in items)
    assert bindings == 9, bindings
    bars = [item for item in items if item.get("IsLinearGauge")]
    lines = [item for item in items if not item.get("IsLinearGauge")]
    assert (len(bars), len(lines)) == (3, 5)
    assert all(item["MinimumRefreshIntervalMS"] == 20.0 for item in bars)
    assert all(item["MinimumRefreshIntervalMS"] == 60.0 for item in lines)
    assert sum(item["PointsCount"] for item in lines) == 5 * 150


# ----------------------------------------------------------------------------------- the picture
def test_the_preview_sample_draws_three_bars_and_five_lines() -> None:
    """`render.DRIVING` carries a value for every one of the strip's nine bindings, and draws them."""
    driving = render.DRIVING
    for name, channel, _colour in PEDALS:
        bar = _named(f"{name} bar")
        value = ncalc.evaluate(expression(bar, "Value"), driving)
        assert 0.0 <= value <= 100.0, (name, value)
    assert ncalc.evaluate(expression(_named("speed line"), "CurrentValue"), driving) == \
        driving[f"{GAME}SpeedKmh"]
    assert ncalc.evaluate(expression(_named("reference speed line"), "CurrentValue"), driving) == \
        driving["SimCoachOverlay.ReferenceSpeedKmh"]
    assert ncalc.shows(expression(_named("reference speed line"), "Visible"), driving,
                       "Visible") == "shown"
    for item in _items():
        for entry in (item.get("Bindings") or {}).values():
            expr.value(entry["Formula"]["Expression"], driving)
            expr.value(entry["Formula"]["Expression"], {})
    picture = render.draw(_dashboard())
    assert picture.size == (640, 64)
    drawn = {pixel[:3] for pixel in picture.convert("RGBA").getdata() if pixel[3] > 200}
    for colour in (strip.CLUTCH, strip.BRAKE, strip.THROTTLE, strip.SPEED, strip.REFERENCE):
        assert render.colour(colour)[:3] in drawn, f"{colour} is not drawn in the picture"


def test_the_shipped_strip_picture_is_its_own_drawing() -> None:
    """SimHub's list picture beside the strip is 640 x 64 and the drawing the renderer makes of it."""
    from PIL import Image

    picture = Path(str(STRIP_FILE) + ".png")
    assert picture.is_file()
    with Image.open(picture) as image:
        assert image.mode == "RGBA"
        assert image.size == (640, 64)
        assert sum(1 for value in image.getchannel("A").getdata() if value > 8) > 1000
    twin = Path(str(STRIP_FILE) + ".00.png")
    assert twin.is_file() and twin.read_bytes() == picture.read_bytes()
