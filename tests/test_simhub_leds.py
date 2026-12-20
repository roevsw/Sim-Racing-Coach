"""The track map: SimHub's own outline, the box it is fitted into, and the two dots on it.

These tests pin the three things a map element cannot get wrong:

* **the file is read as it is**, with the sample that is wrong named in words when it is wrong — a map
  that cannot be drawn says why instead of drawing an empty box;
* **the fit keeps the track's shape**: one scale for both axes, `+z` down the screen, the outline
  inside the padded box, and the same pixel for the same fraction of the lap every time;
* **the element is what it claims**: static dots with no formula for the outline, and exactly two dots
  that move, placed by four numbers Sim Coach publishes and hidden when it has none.

The real file from the rig is used when the machine has it (`SIMCOACH_SIMHUB_MAPS`, the evidence
folder, or SimHub's own folder); otherwise that one test skips and says where it looked.
"""

from __future__ import annotations

import gzip
import json
import math
import os
import re
import sys
from pathlib import Path

import pytest

from core import map_view
from tools.overlay import formulas, led, ncalc, samples

REPO = Path(__file__).resolve().parent.parent

#: The rig's own map file for the layout it drove, as the repository keeps it.
EVIDENCE = REPO / ".scratch" / "simhub-evidence"
REAL_NAME = "Nurburgring_2020-Nordschleife_2025_24hr-25389.482421875.shtl"
REAL_LENGTH_M = 25389.482421875


def _write_shtl(path: Path, samples, *, gzipped: bool = True, **extra) -> Path:
    """One map file with the samples given as `(p, x, z)`."""
    document = {
        "CarCoordinates": [{"Key": "00:00:00", "Value": [x, 0.0, z], "CurrentSector": 1, "p": p}
                           for p, x, z in samples],
        "Version": 6,
        "SourceRecordsUsedCount": 3,
        "HasRelativeCarCoordinates": False,
    }
    document.update(extra)
    data = json.dumps(document).encode("utf-8")
    path.write_bytes(gzip.compress(data) if gzipped else data)
    return path


#: A square track, a kilometre by half a kilometre, walked clockwise from its corner.
SQUARE = ((0.0, 0.0, 0.0), (0.25, 1000.0, 0.0), (0.5, 1000.0, 500.0), (0.75, 0.0, 500.0),
          (1.0, 0.0, 0.0))


@pytest.fixture()
def square(tmp_path: Path) -> map_view.Track:
    return map_view.read_shtl(_write_shtl(tmp_path / "square-3000.shtl", SQUARE))


@pytest.fixture(autouse=True)
def fresh_map_cache():
    """Start every test with no remembered map file.

    `map_view` remembers which file answered a track length, and a test that points
    `SIMCOACH_SIMHUB_MAPS` at its own folder must not inherit the file another test pointed it at.
    """
    map_view._PROJECTIONS.clear()
    map_view._RESOLVED.clear()
    map_view.LAST_ERROR = ""
    yield
    map_view._PROJECTIONS.clear()
    map_view._RESOLVED.clear()
    map_view.LAST_ERROR = ""


# ---------------------------------------------------------------------------------------- the reader
def test_the_reader_takes_the_samples_and_the_fraction_of_the_lap(square):
    assert len(square) == 5
    assert square.bounds == (0.0, 1000.0, 0.0, 500.0)
    assert square.planar_length_m() == pytest.approx(3000.0)
    # a corner is where the file says it is, to the millimetre
    assert square.at(0.25) == pytest.approx((1000.0, 0.0))
    assert square.at(0.5) == pytest.approx((1000.0, 500.0))
    # between two samples the car is on the segment between them
    assert square.at(0.125) == pytest.approx((500.0, 0.0))
    assert square.at(0.375) == pytest.approx((1000.0, 250.0))
    # past either end the answer is the end, because a fraction of a lap cannot be outside the lap
    assert square.at(-0.5) == pytest.approx((0.0, 0.0))
    assert square.at(1.5) == pytest.approx((0.0, 0.0))


def test_a_plain_json_file_is_read_too(tmp_path: Path):
    """SimHub writes a gzip today; an uncompressed copy must not be called a broken file."""
    track = map_view.read_shtl(_write_shtl(tmp_path / "plain-3000.shtl", SQUARE, gzipped=False))
    assert len(track) == 5


@pytest.mark.parametrize("samples, expected", [
    (((0.0, 0.0, 0.0),), "at least two"),
    (((0.0, 0.0, 0.0), (0.5, 1.0, 1.0)), "covers only"),
    (((0.2, 0.0, 0.0), (1.0, 1.0, 1.0)), "covers only"),
    (((0.0, 0.0, 0.0), (0.7, 1.0, 1.0), (0.4, 2.0, 2.0), (1.0, 0.0, 0.0)), "back up the lap"),
])
def test_a_file_that_is_not_a_whole_outline_says_so(tmp_path: Path, samples, expected):
    path = _write_shtl(tmp_path / "broken-3000.shtl", samples)
    with pytest.raises(map_view.MapFileError) as raised:
        map_view.read_shtl(path)
    assert expected in str(raised.value)
    assert "broken-3000.shtl" in str(raised.value)


@pytest.mark.parametrize("content, expected", [
    (b"not a json document", "not JSON"),
    (b"[]", "not a JSON object"),
    (b'{"Samples": []}', "no CarCoordinates list"),
])
def test_a_file_that_is_not_a_map_says_what_it_is(tmp_path: Path, content, expected):
    path = tmp_path / "junk-3000.shtl"
    path.write_bytes(content)
    with pytest.raises(map_view.MapFileError) as raised:
        map_view.read_shtl(path)
    assert expected in str(raised.value)


def test_a_sample_without_a_position_is_named(tmp_path: Path):
    path = tmp_path / "bad-sample-3000.shtl"
    document = {"CarCoordinates": [{"Value": [0.0, 0.0, 0.0], "p": 0.0},
                                   {"Value": [1.0, 0.0], "p": 1.0}]}
    path.write_bytes(gzip.compress(json.dumps(document).encode("utf-8")))
    with pytest.raises(map_view.MapFileError) as raised:
        map_view.read_shtl(path)
    assert "sample 1" in str(raised.value)


def test_a_map_file_that_is_not_there_names_itself(tmp_path: Path):
    with pytest.raises(map_view.MapFileError) as raised:
        map_view.read_shtl(tmp_path / "absent-3000.shtl")
    assert "absent-3000.shtl" in str(raised.value)


# ------------------------------------------------------------------------------------- the fitting
def test_the_fit_keeps_the_shape_and_puts_the_track_in_the_padded_box(square):
    projection = map_view.project(square, map_view.Box(0.0, 0.0, 188.0, 188.0), pad_px=6.0)
    # one scale for both axes: the room is 176 px, the track 1000 m by 500 m, so the width decides
    assert projection.scale == pytest.approx(176.0 / 1000.0)
    # 1000 m wide fills the room; 500 m deep is half of it, so it is centred: 44 px above and below
    assert projection.pixel(0.0, 0.0) == pytest.approx((6.0, 50.0))
    assert projection.pixel(1000.0, 500.0) == pytest.approx((182.0, 138.0))
    xs = [point[0] for point in projection.polyline()]
    ys = [point[1] for point in projection.polyline()]
    assert 6.0 - 1e-9 <= min(xs) and max(xs) <= 188.0 - 6.0 + 1e-9
    assert 6.0 - 1e-9 <= min(ys) and max(ys) <= 188.0 - 6.0 + 1e-9


def test_z_runs_down_the_screen_and_x_runs_right(square):
    """The way round the outline is drawn: a taller z is lower on the screen, a larger x further right."""
    projection = map_view.project(square, map_view.Box(0.0, 0.0, 188.0, 188.0), pad_px=6.0)
    low, high = projection.pixel(0.0, 0.0), projection.pixel(0.0, 500.0)
    left, right = projection.pixel(0.0, 0.0), projection.pixel(1000.0, 0.0)
    assert high[1] > low[1]
    assert right[0] > left[0]
    assert projection.pixel(0.0, 0.0)[1] == pytest.approx(low[1])


def test_the_same_fraction_is_always_the_same_pixel(square):
    projection = map_view.project(square, map_view.Box(0.0, 0.0, 188.0, 188.0))
    assert projection.at(0.5) == projection.at(0.5)
    assert projection.at(0.5) == pytest.approx(projection.pixel(1000.0, 500.0))


def test_the_outline_is_dots_a_fixed_number_of_pixels_apart(square):
    projection = map_view.project(square, map_view.Box(0.0, 0.0, 188.0, 188.0), pad_px=6.0)
    dots = projection.outline_dots(spacing_px=4.0)
    points = projection.polyline()
    assert dots[0] == pytest.approx(points[0])
    length = sum(math.hypot(points[i + 1][0] - points[i][0], points[i + 1][1] - points[i][1])
                 for i in range(len(points) - 1))
    assert len(dots) == int(length // 4.0) + 1
    gaps = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(dots, dots[1:])]
    assert max(gaps) == pytest.approx(4.0, abs=1e-6)
    assert min(gaps) == pytest.approx(4.0, abs=1e-6)


# ---------------------------------------------------------------------------------- the files found
def test_the_length_in_the_name_is_the_number_after_the_last_dash(tmp_path: Path):
    assert map_view.name_length_m("Nurburgring_2020-Nordschleife_2025_24hr-25389.482421875.shtl") \
        == pytest.approx(REAL_LENGTH_M)
    assert map_view.name_length_m("no-length.shtl") is None
    assert map_view.name_length_m("track--0.shtl") is None


def test_the_map_is_found_by_the_track_length_and_not_by_its_name(tmp_path: Path):
    """SimHub spells this layout `Nurburgring_2020-Nordschleife_2025_24hr`; `session.json` spells it
    `nurburgring-2020` / `nordschleife`. The length is the one number both state."""
    cloud = tmp_path / "MapRecordsCloud"
    cloud.mkdir()
    _write_shtl(cloud / "Other_Track-2024_24hr-5123.75.shtl", SQUARE)
    _write_shtl(cloud / "Nurburgring_2020-Nordschleife_2025_24hr-25389.482421875.shtl", SQUARE)
    found = map_view.find_for_length(REAL_LENGTH_M, roots=(cloud,))
    assert found is not None and found.name.startswith("Nurburgring_2020")
    # a length the folder has no file for is no file, not the nearest one
    assert map_view.find_for_length(9000.0, roots=(cloud,)) is None
    assert map_view.find_for_length(None, roots=(cloud,)) is None
    assert map_view.find_for_length(REAL_LENGTH_M, roots=(tmp_path / "absent",)) is None


def test_the_newest_of_two_files_for_one_length_wins(tmp_path: Path):
    first = _write_shtl(tmp_path / "A-3000.shtl", SQUARE)
    second = _write_shtl(tmp_path / "B-3000.shtl", SQUARE)
    os.utime(first, (1000.0, 1000.0))
    os.utime(second, (2000.0, 2000.0))
    assert map_view.find_for_length(3000.0, roots=(tmp_path,)).name == "B-3000.shtl"
    os.utime(second, (500.0, 500.0))
    assert map_view.find_for_length(3000.0, roots=(tmp_path,)).name == "A-3000.shtl"


def test_a_projection_is_built_once_per_file_and_rebuilt_when_it_changes(tmp_path: Path, monkeypatch):
    _write_shtl(tmp_path / "square-3000.shtl", SQUARE)
    monkeypatch.setenv("SIMCOACH_SIMHUB_MAPS", str(tmp_path))
    first = map_view.projection_for(3000.0)
    assert first is not None
    assert map_view.projection_for(3000.0) is first        # the same object: nothing was re-read
    os.utime(tmp_path / "square-3000.shtl", (4000.0, 4000.0))
    again = map_view.projection_for(3000.0)
    assert again is not None and again is not first


def test_a_broken_map_file_leaves_a_sentence_and_no_projection(tmp_path: Path, monkeypatch):
    (tmp_path / "junk-3000.shtl").write_bytes(b"not a json document")
    monkeypatch.setenv("SIMCOACH_SIMHUB_MAPS", str(tmp_path))
    assert map_view.projection_for(3000.0) is None
    assert "not JSON" in map_view.LAST_ERROR
    # and a length with no file at all has nothing to say, because nothing was wrong
    assert map_view.projection_for(9999.0) is None
    assert map_view.LAST_ERROR == ""


# ------------------------------------------------------------------------------------ the element
def _projection(square) -> map_view.Projection:
    return map_view.project(square, map_view.Box(0.0, 0.0, 188.0, 188.0), pad_px=6.0)


def _bodies(items) -> list[dict]:
    return [item for item in items if re.fullmatch(r"Track\d{3}", item["Name"])]


def _one(items, suffix: str) -> dict:
    return next(item for item in items if item["Name"] == "Track001" + suffix)


def _formula(item: dict, property_name: str) -> str:
    return item["Bindings"][property_name]["Formula"]["Expression"]


def _state(**overrides) -> dict:
    """The sample world with some values replaced, named as the formulas name them."""
    values = samples.scenario("known", "running")
    values.update({key if "." in key else "DataCorePlugin.GameData.NewData." + key: value
                   for key, value in overrides.items()})
    return values


def test_every_outline_dot_is_a_body_a_red_led_and_a_gloss(square):
    """Three items per dot, in the order the eye reads them: the LED, the red over it, the gloss."""
    projection = _projection(square)
    items = led.map_items(projection)
    dots = projection.outline_dots()
    assert len(_bodies(items)) == len(dots)
    assert len(items) == 3 * len(dots) + 2
    for index in range(len(dots)):
        names = [item["Name"] for item in items[index * 3:index * 3 + 3]]
        assert names == [f"Track{index:03d}", f"Track{index:03d}" + led.SHIFT,
                         f"Track{index:03d}" + led.GLOSS]
    assert [item["Name"] for item in items[-2:]] == ["Ghost", "Live"]


def test_the_led_is_no_bigger_than_the_dot_it_replaces_and_has_no_border(square):
    """The driver's two measurements of v0.4.1: 3.2 px, and a border that made the dot grey."""
    items = led.map_items(_projection(square))
    body, shift, gloss = _one(items, led.BODY), _one(items, led.SHIFT), _one(items, led.GLOSS)
    for item in (body, shift):
        assert item["Width"] == pytest.approx(3.2) and item["Height"] == pytest.approx(3.2)
        assert item["EllipseThickness"] == 0.0
        assert item["EllipseColor"] == led.NO_BORDER
    assert gloss["Width"] == pytest.approx(led.GLOSS_PX)
    assert gloss["Width"] < body["Width"]
    assert gloss["EllipseThickness"] == 0.0
    # and the check the generator runs before it writes holds on every item it makes
    led.check_items(items)


def test_the_body_fades_from_white_through_azure_to_yellow(square):
    """One mode-4 colour binding carries the three ascending colours, as the driver's own HUD does."""
    body = _one(led.map_items(_projection(square)), led.BODY)
    binding = body["Bindings"]["FillColor"]
    assert binding["Mode"] == 4
    assert set(binding) == {"Formula", "StartColor", "EnableMiddleColor", "MiddleColor",
                            "MiddleColorValue", "EndColor", "StartColorValue", "EndColorValue",
                            "Mode", "TargetPropertyName"}
    assert binding["TargetPropertyName"] == "FillColor"
    assert binding["EnableMiddleColor"] is True
    assert (binding["StartColor"], binding["MiddleColor"], binding["EndColor"]) == \
        (led.WHITE, led.BLUE, led.YELLOW)
    assert (binding["StartColorValue"], binding["MiddleColorValue"], binding["EndColorValue"]) == \
        (formulas.LED_WHITE, formulas.LED_BLUE, formulas.LED_YELLOW)
    assert led.gradient(binding, formulas.LED_WHITE) == led.WHITE
    assert led.gradient(binding, formulas.LED_BLUE) == led.BLUE
    assert led.gradient(binding, formulas.LED_YELLOW) == led.YELLOW
    # the climb is straight lines between the stops, so the colour between azure and yellow is the
    # mix of those two and not a grey: the green channel overtakes both of the others
    between = led.gradient(binding, (formulas.LED_BLUE + formulas.LED_YELLOW) / 2)
    red, green, blue = (int(between[index:index + 2], 16) for index in (3, 5, 7))
    assert red < green and blue < green
    # and outside the stops it is the stop, not a darker or a brighter colour
    assert led.gradient(binding, -1.0) == led.WHITE
    assert led.gradient(binding, 9.0) == led.YELLOW


def test_the_led_steps_with_the_rev_limit() -> None:
    """White below 80 % of the rev limit, blue from 80 %, yellow from 88 %: solid steps, not a blend.

    The limit is the game's own `MaxRpm` (12 600 on the sample car); a car the game reports none for
    uses the car's SimHub red line, and a car with neither keeps the dots white. The numbers are read
    out of the shipped map's own `FillColor` expression, evaluated where the revs put the car.
    """
    body = _one(_shipped()["Screens"][0]["Items"], led.BODY)
    expression = _formula(body, "FillColor")

    def stage(rpm: float, **extra) -> float:
        return ncalc.evaluate(expression, _state(Rpms=rpm, **extra))

    assert stage(3000.0) == pytest.approx(formulas.LED_WHITE)
    assert stage(10079.0) == pytest.approx(formulas.LED_WHITE)
    assert stage(10080.0) == pytest.approx(formulas.LED_BLUE)       # 80 % of the limit
    assert stage(11087.0) == pytest.approx(formulas.LED_BLUE)
    assert stage(11088.0) == pytest.approx(formulas.LED_YELLOW)     # 88 % of the limit
    assert stage(11970.0) == pytest.approx(formulas.LED_YELLOW)     # 95 %: the red LED comes on top
    assert stage(12600.0) == pytest.approx(formulas.LED_YELLOW)
    # a car the game reports no MaxRpm for falls back to the car's SimHub red line (8 600)
    assert stage(6880.0, MaxRpm=0.0) == pytest.approx(formulas.LED_BLUE)
    assert stage(7568.0, MaxRpm=0.0) == pytest.approx(formulas.LED_YELLOW)
    assert stage(6880.0, MaxRpm=500.0) == pytest.approx(formulas.LED_BLUE), (
        "a MaxRpm below 1 000 is not reported, not a 500 rpm engine")
    # a car with no limit known at all draws white LEDs, not a colour invented from nothing
    assert ncalc.evaluate(expression, samples.scenario("absent", "stopped")) == formulas.LED_WHITE
    assert stage(9000.0, MaxRpm=0.0, CarSettings_RedLineRPM=0.0) == formulas.LED_WHITE


def test_the_pit_lane_alternates_between_the_ramps_own_blue_and_yellow(square):
    """The pit pattern is two stops of the same ramp, so it needs no second colour anywhere."""
    body = _one(led.map_items(_projection(square)), led.BODY)
    expression = _formula(body, "FillColor")
    assert f"{formulas.LED_BLUE:g} + if(blink('SimCoachMapPit'" in expression
    assert formulas.LED_BLUE + 1.0 == formulas.LED_YELLOW
    in_pit = _state(IsInPitLane=True)
    assert ncalc.evaluate(expression, in_pit) == pytest.approx(formulas.LED_YELLOW)
    # the other half of the alternation is the same expression with the flash off
    assert ncalc.evaluate("0.4 + if(false, 1, 0)", in_pit) == pytest.approx(formulas.LED_BLUE)


def test_the_red_led_is_shown_from_95_percent_and_flashes_at_the_limit() -> None:
    """The red LED comes on steady from 95 % of the rev limit and flashes at the limit and above.

    Its `Visible` is the slot's own rule (`!isnull(MapDot1X)` and the rev rule), so an unused slot
    stays empty; its `BlinkEnabled` is a binding on SimHub's own flash switch, not a stored `true`:
    below the limit the switch is zero, so the red LED is steady.
    """
    shift = _one(_shipped()["Screens"][0]["Items"], led.SHIFT)
    visible, blink = _formula(shift, "Visible"), _formula(shift, "BlinkEnabled")
    assert set(shift["Bindings"]) == {"Left", "Top", "Visible", "BlinkEnabled"}
    assert "BlinkEnabled" not in shift, "the flash is a binding on the item, not a stored flag"

    def shown(**values) -> bool:
        return ncalc.shows(visible, _state(**values), "Visible") == "shown"

    assert not shown(Rpms=11969.0), "below 95 % there is no red LED"
    assert shown(Rpms=11970.0), "steady red from 95 %"
    assert shown(Rpms=12600.0)
    assert shown(Rpms=12600.0, MaxRpm=0.0), "the fallback red line carries the same steps"
    assert not shown(Rpms=12600.0, IsInPitLane=True), "the pit lane alternation replaces the red LED"
    assert not shown(Rpms=12600.0, **{"SimCoachOverlay.MapDot1X": None}), "an unused slot is not drawn"
    assert not shown(Rpms=None, MaxRpm=None, CarSettings_RedLineRPM=None, IsInPitLane=None)

    assert ncalc.evaluate(blink, _state(Rpms=11970.0)) == 0, "95 %: steady, not flashing"
    assert ncalc.evaluate(blink, _state(Rpms=12599.0)) == 0
    assert ncalc.evaluate(blink, _state(Rpms=12600.0)) == 1, "at the limit the red LED flashes"
    assert ncalc.evaluate(blink, _state(Rpms=13000.0)) == 1
    assert ncalc.evaluate(blink, _state(Rpms=12600.0, IsInPitLane=True)) == 0
    assert ncalc.evaluate(blink, samples.scenario("absent", "stopped")) == 0


def test_the_two_dots_that_move_are_readable_over_every_colour_the_leds_take(square):
    """The car is white and the ghost violet, both inside a solid black rim.

    A bright core cannot out-contrast every colour a lit LED can be — white on white is 1 : 1 — so
    what makes these two readable is the rim: it is at least 5.6 : 1 against every colour the ramp can
    take. The ghost moved off amber because the LED's yellow is the same colour as amber (1.01 : 1),
    which is the number this test pins.
    """
    items = led.map_items(_projection(square))
    ghost, live = items[-2], items[-1]
    assert ghost["FillColor"] == led.GHOST_COLOUR and live["FillColor"] == led.CAR_COLOUR
    for marker in (ghost, live):
        assert marker["EllipseColor"] == led.MARKER_RIM_COLOUR
        assert marker["EllipseThickness"] == pytest.approx(led.MARKER_RIM_PX)
        assert led.contrast(marker["FillColor"], marker["EllipseColor"]) >= 4.5
    bright = [led.gradient(_one(items, led.BODY)["Bindings"]["FillColor"], position)
              for position in (formulas.LED_WHITE, formulas.LED_BLUE, 0.9, formulas.LED_YELLOW)]
    for colour in bright:
        assert led.contrast(colour, led.MARKER_RIM_COLOUR) >= 4.5, colour
    assert led.contrast("#FFD24D", led.YELLOW) < 1.2      # why the ghost is not amber any more


def test_the_live_dot_is_drawn_last_so_it_is_not_under_the_ghost(square):
    projection = map_view.project(square, map_view.Box(0.0, 0.0, 188.0, 188.0), pad_px=6.0)
    names = [item["Name"] for item in led.map_items(projection)]
    assert names[-1] == "Live" and names[-2] == "Ghost"


def test_every_item_carries_only_keys_simhub_has_accepted(square):
    """A key SimHub does not know is a file SimHub refuses: 29 of them once.

    The ellipse's keys are the driver's own HUD's `EllipseItem`s', including the `BlinkEnabled` the
    RSC 8x8 LED Matrix binds and the `EllipseColor`/`EllipseThickness` pair the HUD sets to no border
    at all.
    """
    ellipse = {"$type", "FillColor", "EllipseColor", "EllipseThickness", "BackgroundColor", "Height",
               "Left", "Top", "Visible", "Width", "IsEffectiveDelayConstrainer", "IsFreezed", "Name",
               "RenderingSkip", "MinimumRefreshIntervalMS", "BlinkEnabled", "Bindings"}
    mode_2 = {"Formula", "Mode", "TargetPropertyName"}
    mode_4 = {"Formula", "StartColor", "EnableMiddleColor", "MiddleColor", "MiddleColorValue",
              "EndColor", "StartColorValue", "EndColorValue", "Mode", "TargetPropertyName"}
    for item in led.map_items(_projection(square)):
        assert item["$type"] == "SimHub.Plugins.OutputPlugins.GraphicalDash.Models.EllipseItem, SimHub.Plugins"
        assert set(item) <= ellipse, sorted(set(item) - ellipse)
        for binding in (item.get("Bindings") or {}).values():
            assert set(binding) <= (mode_4 if binding["Mode"] == 4 else mode_2), sorted(binding)
            assert binding["Mode"] in (2, 4)


# ----------------------------------------------------------------------------------- the real file
def _real_map() -> Path:
    """The rig's own map file: the evidence folder, `SIMCOACH_SIMHUB_MAPS`, or SimHub's own folder."""
    candidates = [EVIDENCE / REAL_NAME]
    given = os.environ.get("SIMCOACH_SIMHUB_MAPS", "")
    for root in [part for part in given.split(os.pathsep) if part.strip()]:
        candidates.append(Path(root) / REAL_NAME)
    for root in map_view.simhub_roots():
        candidates.append(Path(root) / REAL_NAME)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    pytest.skip("the rig's map file is not on this PC: set SIMCOACH_SIMHUB_MAPS to its folder")


def test_the_rigs_own_map_file_reads_and_fits_the_shipped_box():
    """The real 12 696-sample outline for the layout the rig drove, in the box the overlay ships."""
    track = map_view.read_shtl(_real_map())
    assert len(track) == 12696
    assert track.fractions[0] == 0.0 and track.fractions[-1] == 1.0
    projection = map_view.project(track, map_view.MAP_BOX)
    measured = map_view.describe(projection)
    assert measured["planar_length_m"] == pytest.approx(25100.1, abs=0.5)
    assert measured["ground_width_m"] == pytest.approx(6063.5, abs=0.5)
    assert measured["ground_depth_m"] == pytest.approx(6353.2, abs=0.5)
    assert measured["scale_px_per_m"] == pytest.approx(0.027702, abs=1e-6)
    assert measured["dots"] == 174
    # the far side of the lap is not the near side: different samples are different pixels
    assert projection.at(0.0) != pytest.approx(projection.at(0.5))
    # and both dots of a whole lap stay inside the box the overlay gives them
    for step in range(101):
        x, y = projection.at(step / 100.0)
        assert map_view.MAP_BOX.left <= x <= map_view.MAP_BOX.left + map_view.MAP_BOX.width
        assert map_view.MAP_BOX.top <= y <= map_view.MAP_BOX.top + map_view.MAP_BOX.height


# ---------------------------------------------------------------- the overlay that ships in the tree
def _generator():
    """`tools/overlay/make_map_overlay.py`, by path, since `tools` is not a package the app imports."""
    import importlib.util

    path = REPO / "tools" / "overlay" / "make_map_overlay.py"
    spec = importlib.util.spec_from_file_location("make_map_overlay", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _shipped() -> dict:
    """The shipped map dashboard: the one map that follows the track the game is on."""
    path = REPO / "simhub" / "overlay" / "Sim Coach map.djson"
    assert path.is_file(), "Sim Coach map.djson is not shipped"
    return json.loads(path.read_text(encoding="utf-8"))


def test_the_shipped_map_overlay_is_what_the_generator_writes(tmp_path: Path) -> None:
    """`Sim Coach map.djson` is the follow generator's own file, byte for byte, metadata and all.

    One dashboard for every track: 216 LED slots of three items each (the body, the red shift LED
    and the gloss), then the ghost and the car on top — 650 items, and every slot's place and colour
    a formula Sim Coach feeds. `tests/test_simhub_map.py` pins the outline and the generator's other
    routes; this is the shipped file itself.
    """
    generator = _generator()
    written, beside = generator.write_follow(tmp_path)
    shipped = REPO / "simhub" / "overlay" / "Sim Coach map.djson"
    assert written.name == "Sim Coach map.djson"
    assert shipped.read_bytes() == written.read_bytes(), (
        "Sim Coach map.djson is not what tools/overlay/make_map_overlay.py --follow writes")
    assert Path(str(shipped) + ".metadata").read_bytes() == beside.read_bytes()
    document = _shipped()
    #: SimHub reads these two as integers and refuses the whole file otherwise
    assert isinstance(document["BaseWidth"], int) and not isinstance(document["BaseWidth"], bool)
    assert isinstance(document["BaseHeight"], int) and not isinstance(document["BaseHeight"], bool)
    assert (document["BaseWidth"], document["BaseHeight"]) == (200, 200)
    assert document["Screens"][0]["BackgroundColor"] == "#00FFFFFF"
    items = document["Screens"][0]["Items"]
    assert [item["Name"] for item in items][-2:] == ["Ghost", "Live"]
    assert len(_bodies(items)) == led.FOLLOW_SLOTS == 216
    assert len(items) == 3 * 216 + 2
    for item in items:
        assert item["Visible"] in (True, False)
    # every slot is hidden until Sim Coach sends its pixel: an empty slot draws nothing
    for item in items[:-2]:
        assert item["Visible"] is False, item["Name"]
        assert "Visible" in item["Bindings"], item["Name"]
    # nothing about the element is bigger than it was: every item fits its 3.2 px or is a marker
    led.check_items(items)
    assert document["Metadata"] == json.loads(
        Path(str(shipped) + ".metadata").read_text(encoding="utf-8"))


def test_the_shipped_overlay_binds_the_two_dots_to_the_names_the_plugin_publishes() -> None:
    """The six names, spelled as `simhub/SimCoachOverlay.cs` attaches them, and the slot loop."""
    plugin = (REPO / "simhub" / "SimCoachOverlay.cs").read_text(encoding="utf-8")
    for name in ("MapLiveX", "MapLiveY", "MapGhostX", "MapGhostY"):
        assert f'Attach("{name}"' in plugin
    assert "public const int MapDotSlots = 216;" in plugin
    assert 'Attach(name + "X"' in plugin and 'Attach(name + "Y"' in plugin
    items = _shipped()["Screens"][0]["Items"]
    moving = [item for item in items if item["Name"] in ("Live", "Ghost")]
    assert len(moving) == 2
    for item in moving:
        for binding in item["Bindings"].values():
            expression = binding["Formula"]["Expression"]
            for name in ("MapLiveX", "MapLiveY", "MapGhostX", "MapGhostY"):
                if name in expression:
                    assert f"[SimCoachOverlay.{name}]" in expression
    # each slot reads its own MapDot<n>X and MapDot<n>Y and no other slot's
    slots = [item for item in items if item["Name"].startswith("Track")]
    assert len(slots) == 3 * 216
    for item in slots:
        number = int(item["Name"][5:8])
        used = {name for binding in item["Bindings"].values()
                for name in re.findall(r"\[SimCoachOverlay\.([A-Za-z0-9_]+)\]",
                                       binding["Formula"]["Expression"])}
        assert used, item["Name"]
        assert used <= {f"MapDot{number}X", f"MapDot{number}Y"}, (item["Name"], sorted(used))


def test_the_shipped_leds_read_only_names_simhub_publishes() -> None:
    """The rev-limit values and the pit flag, spelled as SimHub publishes them."""
    expressions = " ".join(_formula(item, property_name)
                           for item in _shipped()["Screens"][0]["Items"]
                           for property_name in (item.get("Bindings") or {}))
    used = set(re.findall(r"\[DataCorePlugin\.GameData\.NewData\.([A-Za-z0-9_]+)\]", expressions))
    assert used == {"Rpms", "MaxRpm", "CarSettings_RedLineRPM", "IsInPitLane"}, sorted(used)
    game_names = {key.rsplit(".", 1)[1] for key in samples.GAME_RUNNING
                  if key.startswith("DataCorePlugin.GameData.NewData.")}
    assert used <= game_names, sorted(used - game_names)


# ------------------------------------------------------------------------------------- the mock-up
def test_the_mock_up_draws_the_shipped_file_and_measures_it(tmp_path: Path):
    """`tools/overlay/map_proof.py` runs, writes the pictures, and its numbers are the file's.

    The mock-up is not a second opinion about the map: it evaluates the expressions that are in the
    shipped `.djson` and draws the ramp those bindings describe, so this test asks it for the states
    the driver named — the colour steps, the steady red, the two halves of the flash and the pit
    lane's alternation — and checks the pictures it wrote are the size the overlay is.
    """
    import importlib.util

    pytest.importorskip("PIL.Image")
    from PIL import Image

    path = REPO / "tools" / "overlay" / "map_proof.py"
    spec = importlib.util.spec_from_file_location("map_proof", path)
    module = importlib.util.module_from_spec(spec)
    #: a module loaded by path is not in `sys.modules`, and a dataclass inside it needs to be
    sys.modules["map_proof"] = module
    spec.loader.exec_module(module)
    square_map = _write_shtl(tmp_path / "square-3000.shtl", SQUARE)
    out = tmp_path / "pictures"
    assert module.main(["--out", str(out), "--map", str(square_map)]) == 0
    measured = json.loads((out / "measurements.json").read_text(encoding="utf-8"))
    shipped_items = _shipped()["Screens"][0]["Items"]
    assert measured["file"] == "Sim Coach map.djson"
    assert measured["items"] == len(shipped_items) == 650
    assert measured["leds"] == measured["slots"] == len(_bodies(shipped_items)) == 216
    assert measured["led_size_px"] == pytest.approx(3.2)
    frames = measured["frames"]
    assert frames["idle"]["stage"] == formulas.LED_WHITE and frames["idle"]["red"] is False
    assert frames["blue"]["stage"] == pytest.approx(formulas.LED_BLUE)
    assert frames["yellow"]["stage"] == pytest.approx(formulas.LED_YELLOW)
    assert frames["red-steady"]["stage"] == pytest.approx(formulas.LED_YELLOW)
    assert frames["red-steady"]["red"] is True and frames["red-steady"]["blink"] is False
    assert frames["red-flash-on"]["red"] is True and frames["red-flash-on"]["blink"] is True
    assert frames["red-flash-off"]["red"] is False and frames["red-flash-off"]["blink"] is True
    assert frames["pit-yellow"]["colour"] == led.YELLOW and frames["pit-blue"]["colour"] == led.BLUE
    assert frames["no-limit"]["stage"] == formulas.LED_WHITE and frames["no-limit"]["red"] is False
    for name in ("led-bright-100.png", "led-bright-200.png", "led-dark-100.png", "led-dark-200.png",
                 "led-detail-400.png", "led-markers.png"):
        assert (out / name).is_file(), name
    with Image.open(out / "led-bright-100.png") as picture:
        assert picture.size == (200 * len(frames), 200)
    with Image.open(out / "led-bright-200.png") as picture:
        assert picture.size == (400 * len(frames), 400)
    # the gloss is only visible on a lit colour: white on white is white
    pixels = measured["dot_pixels_at_400_percent"]
    assert pixels["idle"]["body"] == pixels["idle"]["gloss"] == led.WHITE
    assert pixels["blue"]["gloss"] != pixels["blue"]["body"]
