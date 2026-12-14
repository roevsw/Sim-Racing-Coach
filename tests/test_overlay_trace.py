"""The strip's speed trace: the feed's block, the dashboard's columns, and what each of them costs.

The driver asked for this lap's speed drawn live over the reference lap's, in a window that moves with
the car. SimHub's Dash Studio draws lines with `ChartItem`, and that item plots **one** value against
time — the driver's own dashboard uses five of them, `PointsCount` 150 deep at 60 ms, for its throttle,
brake, clutch, steering and handbrake traces. It cannot hold two series against *distance*: the reference
lap has no live value, and two lines on different x axes drawn over each other would mean nothing. So the
trace is eighteen thin marks per line, and Sim Coach publishes the row of each one, per request, for a
box of a fixed size (`core/overlay_feed.trace_block`).

That arrangement has four places to be wrong, and this deck is all four:

* **the feed** — the rolling history of this lap's own speed, the window that moves with the car, the
  scale, and the three cases that are absent rather than drawn;
* **the dashboard** — eighteen columns in the box the feed puts its pixels in, each bound to the name
  the plugin publishes. The two sets of numbers are kept equal *here*, because a column in the wrong
  place looks like a trace and is not one, and nothing on the rig would say so;
* **the plugin** — it publishes as many columns as the feed sends;
* **the cost and the contrast** — measured, on the feed's side in microseconds and bytes and on
  SimHub's side in the number of marks it has to move, and the marks over the rig's own frames.

Nothing here claims anything about a Windows machine: SimHub's actual drawing of eighteen rectangles
whose `Top` changes is a rig step, named in the report.

Run: `python -m pytest tests/test_overlay_trace.py`.
"""

from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from core import overlay_feed as feed_module
from tools.overlay import contrast, design, render

REPO = Path(__file__).resolve().parent.parent
OVERLAYS = REPO / "simhub" / "overlay"
STRIP_FILE = OVERLAYS / (design.STRIP["FILE"] + ".djson")
PLUGIN = REPO / "simhub" / "SimCoachOverlay.cs"
VALUES = REPO / "simhub" / "CoachValues.cs"
BACKDROPS = REPO / "tools" / "overlay" / "backdrops"


# ------------------------------------------------------------------------------------ the sample lap
def _reference(rows: int = 2001, length_m: float = 10000.0) -> feed_module.Curve:
    """A lap 10 km long whose speed runs 100 → 200 → 100 km/h, so a column's place is arithmetic.

    The speed is linear in distance, which is what a test needs: the value at a column's middle can be
    written down without asking the curve, so the pixel the block publishes can be checked by hand.
    """
    distances = [length_m * index / (rows - 1) for index in range(rows)]
    speeds = [100.0 + 100.0 * index / (rows - 1) for index in range(rows)]
    times = [index * 0.03 for index in range(rows)]
    return feed_module.Curve(7, "lap_007", distances, times, {"speed_kmh": speeds})


def _linear_speed(distance_m: float) -> float:
    """`_reference`'s own speed at a distance: 100 km/h at 0 m, 200 at 10 000 m."""
    return 100.0 + 100.0 * float(distance_m) / 10000.0


def _history(start_m: float, end_m: float, step_m: float = 10.0, speed=None) -> feed_module.SpeedHistory:
    """This lap's speed, sampled the way the feed samples it: one sample per request."""
    history = feed_module.SpeedHistory()
    count = int(round((end_m - start_m) / step_m))
    for index in range(count + 1):
        place = start_m + index * step_m
        history.take({"lap": 3, "lap_dist_m": place,
                      "speed_kmh": _linear_speed(place) if speed is None else speed})
    return history


def _plan(reference=None, length_m: float = 10000.0) -> feed_module.Plan:
    plan = feed_module.Plan()
    plan.where = {"track_length_m": length_m}
    plan.reference = reference
    plan.reference_row = {"number": reference.number} if reference is not None else None
    return plan


def _pixel(speed_kmh: float, scale_kmh: float) -> int:
    """The mapping both sides have to agree on: 0 at the top of the scale, the box's floor at zero."""
    span = float(design.TRACE["height"] - design.TRACE["rim"])
    return int(round((1.0 - float(speed_kmh) / float(scale_kmh)) * span))


def _columns(block: dict, prefix: str) -> list[float | None]:
    return [block[f"{prefix}_{index}"] for index in range(1, feed_module.TRACE_COLUMNS + 1)]


# ---------------------------------------------------------------------------------- the rolling history
def test_the_history_takes_a_sample_only_when_the_car_has_moved() -> None:
    history = feed_module.SpeedHistory()
    history.take({"lap": 3, "lap_dist_m": 100.0, "speed_kmh": 120.0})
    history.take({"lap": 3, "lap_dist_m": 100.5, "speed_kmh": 121.0})     # not a metre on: same place
    assert history.state()["samples"] == 1
    assert history.speed_at(100.0) is None, "one sample is not a line"
    history.take({"lap": 3, "lap_dist_m": 110.0, "speed_kmh": 130.0})
    assert history.state()["samples"] == 2
    #: halfway between the two samples, and the first one reads 121: a reading closer than the step
    #: updates the sample it is at instead of adding a second one for the same place
    assert history.speed_at(105.0) == pytest.approx(125.5), "halfway between the two samples"


def test_a_crawling_car_updates_one_sample_instead_of_filling_the_history() -> None:
    """Standing still in a box sends the same distance for minute after minute."""
    history = feed_module.SpeedHistory()
    for index in range(200):
        history.take({"lap": 1, "lap_dist_m": 500.0, "speed_kmh": 0.4 * (index % 3)})
    assert history.state() == {"lap": 1, "samples": 1, "from_m": 500.0, "to_m": 500.0}
    assert history.speed_at(500.0) is None, "a place with one sample of it is not a speed to draw"


def test_a_new_lap_or_a_restart_throws_the_history_away() -> None:
    history = _history(100.0, 300.0)
    assert history.state()["samples"] == 21
    history.take({"lap": 4, "lap_dist_m": 2.0, "speed_kmh": 60.0})
    assert history.state() == {"lap": 4, "samples": 1, "from_m": 2.0, "to_m": 2.0}
    history.take({"lap": 4, "lap_dist_m": 400.0, "speed_kmh": 180.0})
    history.take({"lap": 4, "lap_dist_m": 30.0, "speed_kmh": 90.0})      # a restart, same lap number
    assert history.state()["samples"] == 1 and history.state()["from_m"] == 30.0


def test_a_metre_backwards_is_not_a_restart_and_does_not_blank_the_line() -> None:
    """The request thread and the feed thread read the recorder a moment apart, not in step."""
    history = _history(100.0, 300.0)
    before = history.state()["samples"]
    for back in (295.0, 280.0):                          # a moment apart, then twenty metres
        history.take({"lap": 3, "lap_dist_m": back, "speed_kmh": 100.0})
        assert history.state()["samples"] == before, f"a step back to {back} m added a sample"
        assert history.state()["to_m"] == pytest.approx(300.0), "and removed nothing"
    #: past `TRACE_BACKWARDS_M` it is a restart, and the history is not this passage of the road
    history.take({"lap": 3, "lap_dist_m": 300.0 - feed_module.TRACE_BACKWARDS_M - 1.0,
                  "speed_kmh": 100.0})
    assert history.state()["samples"] == 1


def test_the_history_keeps_a_fixed_number_of_samples_and_no_more() -> None:
    """Four hundred samples is a 250 m window at 2 m a sample, with room for a faster asker."""
    history = feed_module.SpeedHistory(keep=10)
    for index in range(50):
        history.take({"lap": 1, "lap_dist_m": 100.0 + 5.0 * index, "speed_kmh": 100.0})
    assert history.state()["samples"] == 10
    assert history.state()["to_m"] == pytest.approx(100.0 + 5.0 * 49)
    assert history.state()["from_m"] == pytest.approx(100.0 + 5.0 * 40)


def test_a_value_that_is_not_there_does_not_become_a_sample() -> None:
    history = feed_module.SpeedHistory()
    history.take({"lap": 1, "lap_dist_m": None, "speed_kmh": 100.0})
    history.take({"lap": 1, "lap_dist_m": 100.0, "speed_kmh": None})
    history.take({})
    assert history.state()["samples"] == 0


# ------------------------------------------------------------------------------------- the window
def test_the_window_is_the_metres_behind_the_car_and_the_metres_ahead() -> None:
    block = feed_module.trace_block(_plan(_reference()), {"lap": 3, "lap_dist_m": 5000.0},
                                    _history(4700.0, 5000.0))
    assert block["from_m"] == pytest.approx(5000.0 - feed_module.TRACE_BEHIND_M)
    assert block["to_m"] == pytest.approx(5000.0 + feed_module.TRACE_AHEAD_M)
    assert block["lap"] == 7, "which lap the reference line is"
    assert block["note"] == ""


def test_every_column_is_read_at_the_middle_of_its_own_slice_of_road() -> None:
    """Eighteen columns of `(behind + ahead) / 18` m, each read at the middle of its slice.

    The reference's speed is linear in distance, so the row of each column can be worked out from the
    slice's middle without asking the feed anything: this is the arithmetic both sides have to share.
    """
    distance = 5000.0
    block = feed_module.trace_block(_plan(_reference()), {"lap": 3, "lap_dist_m": distance},
                                    _history(4700.0, distance))
    slice_m = (feed_module.TRACE_BEHIND_M + feed_module.TRACE_AHEAD_M) / feed_module.TRACE_COLUMNS
    from_m = distance - feed_module.TRACE_BEHIND_M
    scale = block["scale_kmh"]
    for index in range(feed_module.TRACE_COLUMNS):
        middle = from_m + (index + 0.5) * slice_m
        expected = _pixel(_linear_speed(middle), scale)
        assert block[f"ref_{index + 1}"] == expected, f"column {index + 1} at {middle:.1f} m"
        if middle <= distance:
            assert block[f"live_{index + 1}"] == expected, f"column {index + 1} of this lap"
        else:
            assert block[f"live_{index + 1}"] is None, f"column {index + 1} is ahead of the car"


def test_this_lap_has_no_speed_in_the_columns_ahead_of_the_car() -> None:
    block = feed_module.trace_block(_plan(_reference()), {"lap": 3, "lap_dist_m": 5000.0},
                                    _history(4700.0, 5000.0))
    live = _columns(block, "live")
    reference = _columns(block, "ref")
    behind = feed_module.TRACE_BEHIND_M / (feed_module.TRACE_BEHIND_M + feed_module.TRACE_AHEAD_M)
    drawn = int(math.floor(behind * feed_module.TRACE_COLUMNS))
    assert all(value is not None for value in live[:drawn]), live
    assert all(value is None for value in live[drawn + 1:]), live
    assert all(value is not None for value in reference), "the reference lap is whole: every column"


def test_a_history_that_has_not_filled_yet_draws_what_it_has() -> None:
    """The line grows from the car backwards while the overlay has been asking for a few seconds."""
    distance, seen_from = 5000.0, 4900.0
    block = feed_module.trace_block(_plan(_reference()), {"lap": 3, "lap_dist_m": distance},
                                    _history(seen_from, distance))
    live = _columns(block, "live")
    slice_m = (feed_module.TRACE_BEHIND_M + feed_module.TRACE_AHEAD_M) / feed_module.TRACE_COLUMNS
    from_m = distance - feed_module.TRACE_BEHIND_M
    for index, value in enumerate(live):
        middle = from_m + (index + 0.5) * slice_m
        drawn = seen_from <= middle <= distance
        assert (value is not None) == drawn, f"column {index + 1} at {middle:.1f} m: {value}"
    assert all(value is not None for value in _columns(block, "ref"))


def test_the_scale_is_the_windows_own_fastest_rounded_up_to_a_step() -> None:
    """A fixed 300 km/h would flatten a slow corner; an unrounded maximum would move the line itself."""
    distance = 5000.0
    block = feed_module.trace_block(_plan(_reference()), {"lap": 3, "lap_dist_m": distance},
                                    _history(4700.0, distance))
    fastest = max(_linear_speed(distance - feed_module.TRACE_BEHIND_M),
                  _linear_speed(distance + feed_module.TRACE_AHEAD_M))
    step = feed_module.TRACE_SCALE_STEP_KMH
    assert block["scale_kmh"] == pytest.approx(math.ceil(fastest / step) * step)
    assert block["scale_kmh"] >= fastest
    assert block["scale_kmh"] < fastest + step


def test_a_slower_lap_and_a_quicker_one_are_two_lines() -> None:
    """The reference is the lap the driver chose; the live line is this lap, at the same places."""
    distance = 5000.0
    plan = _plan(_reference())
    quicker = _history(4700.0, distance, speed=140.0)
    slower = _history(4700.0, distance, speed=90.0)
    one = feed_module.trace_block(plan, {"lap": 3, "lap_dist_m": distance}, quicker)
    two = feed_module.trace_block(plan, {"lap": 3, "lap_dist_m": distance}, slower)
    assert one["scale_kmh"] == two["scale_kmh"], "the scale is the window's, not one line's"
    pairs = [(fast, slow) for fast, slow in zip(_columns(one, "live"), _columns(two, "live"))
             if fast is not None and slow is not None]
    assert len(pairs) >= 10
    assert all(fast < slow for fast, slow in pairs), (
        "a quicker lap is higher up the box: a smaller row")
    assert _columns(one, "ref") == _columns(two, "ref"), "the reference did not move"


def test_the_reference_line_is_the_lap_the_driver_chose() -> None:
    """The plan's reference is built from `/api/overlay/settings`; the trace has no second opinion."""
    distance = 5000.0
    block = feed_module.trace_block(_plan(_reference()), {"lap": 3, "lap_dist_m": distance},
                                    _history(4700.0, distance))
    assert block["lap"] == 7
    other = feed_module.Curve(9, "lap_009", [0.0, 10000.0], [0.0, 400.0],
                              {"speed_kmh": [50.0, 50.0]})
    changed = feed_module.trace_block(_plan(other), {"lap": 3, "lap_dist_m": distance},
                                     _history(4700.0, distance))
    assert changed["lap"] == 9
    assert _columns(changed, "ref") != _columns(block, "ref")
    #: the live line's **speeds** did not change, and its pixels may have: the box's scale is the
    #: window's fastest, and a slower reference moves it. Reading the speeds back out of the pixels is
    #: the check that the two lines are the two series and not one of them drawn twice.
    span = float(design.TRACE["height"] - design.TRACE["rim"])
    #: one pixel is `scale / span` km/h, so reading a speed back out of a pixel is that coarse
    tolerance = max(changed["scale_kmh"], block["scale_kmh"]) / span
    for one, two in zip(_columns(changed, "live"), _columns(block, "live")):
        if one is None or two is None:
            continue
        assert (1.0 - one / span) * changed["scale_kmh"] == pytest.approx(
            (1.0 - two / span) * block["scale_kmh"], abs=tolerance), "this lap's speed did not change"


def test_every_pixel_is_inside_the_box() -> None:
    block = feed_module.trace_block(_plan(_reference()), {"lap": 3, "lap_dist_m": 5000.0},
                                    _history(4700.0, 5000.0, speed=265.0))
    floor = design.TRACE["height"] - design.TRACE["rim"]
    for prefix in ("live", "ref"):
        for value in _columns(block, prefix):
            if value is not None:
                assert 0 <= value <= floor, (prefix, value)


# ------------------------------------------------------------------------------ what is not drawn
@pytest.mark.parametrize("live, reference, history, expected", [
    ({"lap": 3, "lap_dist_m": None}, True, True, "no lap in progress"),
    ({"lap": 3, "lap_dist_m": 5000.0}, False, False, "no reference lap"),
])
def test_a_trace_with_nothing_to_draw_is_a_sentence(live, reference, history, expected) -> None:
    plan = _plan(_reference()) if reference else _plan(None)
    block = feed_module.trace_block(plan, live, _history(4700.0, 5000.0) if history else None)
    assert expected in block["note"], block["note"]
    assert all(value is None for value in _columns(block, "ref"))
    if expected == "no reference lap":
        assert all(value is None for value in _columns(block, "live")), (
            "no history means no live line either")


def test_a_window_past_the_end_of_the_reference_lap_says_so() -> None:
    """The reference lap is 10 km long; a window past its last row has no reference line."""
    block = feed_module.trace_block(_plan(_reference()), {"lap": 3, "lap_dist_m": 10400.0},
                                    _history(10160.0, 10400.0))
    assert "no rows in this window" in block["note"], block["note"]
    assert all(value is None for value in _columns(block, "ref"))
    assert any(value is not None for value in _columns(block, "live")), (
        "this lap is still being drawn: it is only the reference that has run out")


def test_a_trace_before_the_first_metre_of_a_lap_has_no_live_line_yet() -> None:
    block = feed_module.trace_block(_plan(_reference()), {"lap": 1, "lap_dist_m": 20.0},
                                    _history(0.0, 20.0))
    live = _columns(block, "live")
    assert live[0] is None, "the window starts 250 m before the line, on road this lap has not driven"
    #: the reference lap's own rows start at the line too: it has nothing to say about the road before
    #: it either, and the columns past 0 m are the ones it does answer
    reference = _columns(block, "ref")
    assert reference[0] is None
    assert reference[-1] is not None


# ------------------------------------------------------------------------------------ through a feed
def _state(distance: float | None) -> dict:
    return {"recording": True, "connected": True, "paused": False, "in_pit": False,
            "session_id": None, "message": "", "error": None,
            "live": {"lap": 3, "lap_dist_m": distance, "lap_time_s": 120.0, "speed_kmh": 180.0}}


def test_a_request_carries_the_trace_and_the_snapshot_does_not() -> None:
    """`build_snapshot` is the twice-a-second plan; the trace is drawn for the request that asks."""
    feed = feed_module.Feed(lambda: _state(5000.0), sessions_dir=lambda: Path("."))
    feed._plan = _plan(_reference())
    feed._snapshot = {"where": {"track_length_m": 10000.0},
                      "lap": {"n": 3, "time_s": 120.0, "dist_m": 5000.0},
                      "corner": None, "next": None}
    feed.history = _history(4700.0, 5000.0)
    answer = feed.answer()
    assert answer["trace"]["live_1"] is not None and answer["trace"]["lap"] == 7
    snapshot = feed_module.build_snapshot(_state(5000.0), feed._plan)
    assert "trace" not in snapshot, "the trace is per request, like the map and the car"


def test_the_feed_keeps_one_history_across_requests() -> None:
    """The line is drawn from what earlier requests have already seen, not from this one alone."""
    feed = feed_module.Feed(lambda: _state(4000.0), sessions_dir=lambda: Path("."))
    feed._plan = _plan(_reference())
    feed._snapshot = {"where": {"track_length_m": 10000.0},
                      "lap": {"n": 3, "time_s": 0.0, "dist_m": 4000.0},
                      "corner": None, "next": None}
    first = feed.answer()["trace"]
    assert all(value is None for value in _columns(first, "live")), (
        "the first request of a lap has no place behind it it has seen")
    for step in range(1, 40):
        feed._read_state = lambda step=step: _state(4000.0 + 10.0 * step)
        feed.answer()
    later = feed.answer()["trace"]
    assert len([value for value in _columns(later, "live") if value is not None]) >= 12, later
    assert feed.history.state()["samples"] >= 40


def test_before_any_feed_has_run_the_trace_is_absent_not_invented() -> None:
    assert feed_module.nothing_yet(why="nothing yet")["trace"] is None


# ------------------------------------------------------------------------------ the three files agree
def test_the_plugin_publishes_as_many_columns_as_sim_coach_sends() -> None:
    """Three files by three hands: the feed's `TRACE_COLUMNS`, the plugin's count, the dashboard's box."""
    source = VALUES.read_text(encoding="utf-8")
    found = re.search(r"public const int TraceColumns = (\d+);", source)
    assert found, "the plugin does not say how many columns it reads"
    assert int(found.group(1)) == feed_module.TRACE_COLUMNS
    assert 'Numbers("live_", TraceColumns)' in source
    assert 'Numbers("ref_", TraceColumns)' in source
    from tools.overlay import samples

    assert samples.TRACE_COLUMNS == feed_module.TRACE_COLUMNS
    assert design.TRACE["columns"] == feed_module.TRACE_COLUMNS


def test_the_dashboards_box_is_the_box_the_feed_publishes_for() -> None:
    assert design.TRACE["width"] == feed_module.TRACE_WIDTH_PX
    assert design.TRACE["height"] == feed_module.TRACE_HEIGHT_PX
    assert design.TRACE["core"] == feed_module.TRACE_CORE_PX
    assert design.TRACE["rim"] == feed_module.TRACE_RIM_PX
    right = design.TRACE["left"] + (design.TRACE["columns"] - 1) * design.TRACE["pitch"] \
        + design.TRACE["mark"]
    assert right <= design.TRACE["left"] + design.TRACE["width"], "a column falls outside the box"
    assert design.TRACE["core"] < design.TRACE["rim"], "the colour has no rim around it"


def _strip() -> list[dict]:
    return json.loads(STRIP_FILE.read_text(encoding="utf-8-sig"))["Screens"][0]["Items"]


def test_every_column_is_one_mark_of_its_own_in_the_box() -> None:
    items = {item["Name"]: item for item in _strip()}
    for index in range(1, feed_module.TRACE_COLUMNS + 1):
        left = design.TRACE["left"] + (index - 1) * design.TRACE["pitch"]
        for name in (f"trace live rim {index}", f"trace live {index}",
                     f"trace reference rim {index}", f"trace reference {index}"):
            item = items[name]
            assert item["Left"] == pytest.approx(float(left)), name
            assert item["Width"] == pytest.approx(float(design.TRACE["mark"])), name
            assert "Top" in item["Bindings"], f"{name} has a fixed row: the trace would not move"
    rim, core = items["trace live rim 1"], items["trace live 1"]
    assert rim["Height"] == pytest.approx(float(design.TRACE["rim"]))
    assert core["Height"] == pytest.approx(float(design.TRACE["core"]))
    assert rim["Top"] == pytest.approx(float(design.TRACE["top"]))
    #: the rim is the colour's frame: the bright part sits one pixel inside it
    rim_row = rim["Bindings"]["Top"]["Formula"]["Expression"]
    core_row = core["Bindings"]["Top"]["Formula"]["Expression"]
    assert core_row == rim_row + " + 1", core_row


def test_every_column_binds_a_name_the_plugin_publishes() -> None:
    published = set(re.findall(r'Attach\("([^"]+)"', PLUGIN.read_text(encoding="utf-8")))
    used = set()
    for item in _strip():
        for entry in (item.get("Bindings") or {}).values():
            formula = ((entry or {}).get("Formula") or {}).get("Expression", "")
            used.update(re.findall(r"\[SimCoachOverlay\.([A-Za-z0-9_]+)\]", formula))
    wanted = {f"TraceLive{index}" for index in range(1, feed_module.TRACE_COLUMNS + 1)}
    wanted |= {f"TraceRef{index}" for index in range(1, feed_module.TRACE_COLUMNS + 1)}
    assert wanted <= used, sorted(wanted - used)
    assert used <= published, sorted(used - published)


def test_the_pedal_bars_read_simhubs_own_pedals_and_nothing_else() -> None:
    items = {item["Name"]: item for item in _strip()}
    for name in ("throttle", "brake", "clutch"):
        assert f"pedal {name} bar" in items and f"pedal {name} track" in items
        bar = items[f"pedal {name} bar"]
        formula = bar["Bindings"]["Width"]["Formula"]["Expression"]
        assert f"DataCorePlugin.GameData.NewData.{name.capitalize()}" in formula, formula
        assert f"DataCorePlugin.GameData.NewData.{name.capitalize()}" in \
            bar["Bindings"]["Visible"]["Formula"]["Expression"]
    assert items["pedal throttle bar"]["Width"] == pytest.approx(design.PEDALS["width"])
    assert "brake bar" in items and "pedal brake bar" in items, "the countdown's rail is not a pedal"


def test_the_strip_keeps_no_speed_number_and_no_gear_number() -> None:
    """Request C3, as the file ships: the two numbers are the bars and the trace now."""
    names = {item["Name"] for item in _strip()}
    for gone in ("speed", "speed label", "gear", "gear label"):
        assert gone not in names, f"the strip still draws {gone}"
    assert "gear cue" in names, "the gear hint is the warning, and it stays"


def test_no_mark_is_drawn_over_a_word() -> None:
    """Nothing is drawn behind the words: every filled item is a thin mark that keeps its distance."""
    items = _strip()
    words = [item for item in items if item.get("IsTextItem") and " outline " not in item["Name"]]
    marks = [item for item in items if item.get("IsRectangleItem")]
    assert marks
    for mark in marks:
        assert mark["Height"] <= 8, f"{mark['Name']} is {mark['Height']} px tall: that is a plate"
        left, top = float(mark["Left"]), float(mark["Top"])
        right, bottom = left + float(mark["Width"]), top + float(mark["Height"])
        for word in words:
            other = (float(word["Left"]), float(word["Top"]),
                     float(word["Left"]) + float(word["Width"]),
                     float(word["Top"]) + float(word["Height"]))
            overlap = min(right, other[2]) - max(left, other[0])
            down = min(bottom, other[3]) - max(top, other[1])
            assert not (overlap > 0 and down > 0), f"{mark['Name']} is drawn under {word['Name']}"


def test_no_two_items_in_a_shipped_file_share_a_name() -> None:
    """SimHub lists items by name, and so does every test that looks one up.

    Two items with one name is invisible until somebody edits one of them and finds the wrong item
    moves — this deck found it first: the strip's pedal bars were `brake bar`, which is the countdown's
    rail, and a `{item["Name"]: item}` lookup silently kept the last one.
    """
    for path in sorted(OVERLAYS.glob("*.djson")):
        items = json.loads(path.read_text(encoding="utf-8-sig"))["Screens"][0]["Items"]
        names = [item["Name"] for item in items]
        repeated = sorted({name for name in names if names.count(name) > 1})
        assert not repeated, f"{path.name}: {repeated}"


# ---------------------------------------------------------------------------------------- what it costs
def test_the_trace_block_costs_microseconds_and_a_measured_number_of_bytes() -> None:
    """A lap of 12 696 rows — the rig's 12 December drive — read for every request.

    What is measured: the block itself, on a reference lap the size of the rig's and a history of
    1 200 samples, over 500 calls. The budget is ten times the median measured on this machine when
    the form was written (29.5 µs), so it catches a change of order and not a busy machine.
    """
    rows = 12696
    distances = [index * 2.0 for index in range(rows)]
    times = [index * 0.0356 for index in range(rows)]
    speeds = [120.0 + 130.0 * abs(math.sin(2 * math.pi * index / 300)) for index in range(rows)]
    reference = feed_module.Curve(7, "lap_007", distances, times, {"speed_kmh": speeds})
    plan = _plan(reference, length_m=distances[-1])
    history = _history(8000.0, 8000.0 + 1199 * 10.0)
    live = {"lap": 3, "lap_dist_m": 8000.0 + 1199 * 10.0, "speed_kmh": 180.0}

    block = feed_module.trace_block(plan, live, history)
    size = len(json.dumps(block).encode("utf-8"))
    assert size < 800, f"the trace block is {size} B; it was 574 B when this was written"

    #: Seven batches of a hundred, and the median taken: this machine runs several checkouts at once,
    #: and a mean over one batch is a measurement of the scheduler. Measured at 29.5 µs on an idle
    #: machine and 307 µs with five other checkouts building; the ceiling is a second, which catches a
    #: change of order and not a busy afternoon.
    batches = []
    for _ in range(7):
        started = time.perf_counter()
        for _ in range(100):
            feed_module.trace_block(plan, live, history)
        batches.append((time.perf_counter() - started) / 100.0)
    per_call = sorted(batches)[len(batches) // 2]
    assert per_call < 1e-3, f"the trace block costs {per_call * 1e6:.1f} µs a request"
    print(f"\ntrace block: {per_call * 1e6:.1f} µs (median of 7 x 100) and {size} B per request, "
          f"{len(block) - 1} keys")


def test_a_request_looks_things_up_and_reads_no_file() -> None:
    """What the block *does*, counted — the number a slow machine cannot change.

    Thirty-six lookups and nothing else: eighteen on the history this lap's own samples are in, and
    eighteen on the reference lap's rows, both already in memory. No lap file is opened and no row is
    read, which is the rule the whole module keeps: polling an overlay cannot make a drive re-read a
    lap.
    """
    reference = _reference()
    history = _history(4700.0, 5000.0)
    counted = {"value_at": 0, "speed_at": 0, "from_store": 0}
    #: the `classmethod` **descriptor**, not `Curve.from_store`, which reads as a method already bound
    #: to the class: restoring that wraps a bound method and every later call gets one argument too many
    from_store_at_the_start = feed_module.Curve.__dict__["from_store"]
    original = (feed_module.Curve.value_at, feed_module.SpeedHistory.speed_at)

    def value_at(self, name, distance_m):
        counted["value_at"] += 1
        return original[0](self, name, distance_m)

    def speed_at(self, distance_m):
        counted["speed_at"] += 1
        return original[1](self, distance_m)

    def from_store(*args, **kwargs):
        #: never expected to be called: the assertion below is that it is not. If it ever is, the trace
        #: asked a lap file for a row, which is the one thing this block may not do.
        counted["from_store"] += 1
        return None

    feed_module.Curve.value_at = value_at
    feed_module.SpeedHistory.speed_at = speed_at
    feed_module.Curve.from_store = staticmethod(from_store)
    try:
        feed_module.trace_block(_plan(reference), {"lap": 3, "lap_dist_m": 5000.0}, history)
    finally:
        feed_module.Curve.value_at = original[0]
        feed_module.SpeedHistory.speed_at = original[1]
        setattr(feed_module.Curve, "from_store", from_store_at_the_start)
    assert counted["value_at"] == feed_module.TRACE_COLUMNS, "one lookup per reference column"
    assert counted["speed_at"] == 15, (
        "and one per column at or behind the car: the columns ahead of it are not asked for at all")
    assert counted["from_store"] == 0, "a request opened a lap file"


def test_the_marks_simhub_has_to_move_are_counted() -> None:
    """Eighteen columns, two lines, a rim and a colour: what a refresh costs SimHub, counted.

    A number and not a guess: every one of these items carries a `Top` binding, so SimHub evaluates
    that formula and moves that rectangle once per refresh. The count is what the rig step measures
    against — the driver's own dashboard moves five 150-point charts at 60 ms, which is 750 points,
    and this is 72 rectangles.
    """
    items = _strip()
    moving = [item for item in items if "Top" in (item.get("Bindings") or {})]
    assert len(moving) == 2 * 2 * feed_module.TRACE_COLUMNS, len(moving)
    assert sum(1 for item in items if item.get("IsRectangleItem")) == 2 * 2 * feed_module.TRACE_COLUMNS + 8
    formulas = sum(len(item.get("Bindings") or {}) for item in moving)
    assert formulas == 2 * 2 * 2 * feed_module.TRACE_COLUMNS, formulas


def test_the_preview_sample_is_the_feed_s_own_arithmetic() -> None:
    """The picture's made-up window is mapped the way the feed maps a real one.

    `render.DRIVING` has to carry thirty-six pixels or the strip's preview draws no trace at all, and
    a sample state built with a different scale or a different box would draw a line in the right shape
    in the wrong place — which is exactly what a preview must not do.
    """
    assert len(render.TRACE_LIVE_KMH) == feed_module.TRACE_COLUMNS
    assert len(render.TRACE_REFERENCE_KMH) == feed_module.TRACE_COLUMNS
    step = feed_module.TRACE_SCALE_STEP_KMH
    scale = math.ceil(max(render.TRACE_REFERENCE_KMH) / step) * step
    for word, speeds in (("Live", render.TRACE_LIVE_KMH), ("Ref", render.TRACE_REFERENCE_KMH)):
        for index, speed in enumerate(speeds, start=1):
            name = f"SimCoachOverlay.Trace{word}{index}"
            expected = None if speed is None else _pixel(speed, scale)
            assert render.DRIVING[name] == expected, name


# ---------------------------------------------------------------------------------------- the contrast
def _over(colour_text: str, under: np.ndarray) -> np.ndarray:
    """One colour with its alpha drawn over a picture: the arithmetic every reader of this file needs."""
    red, green, blue, alpha = render.colour(colour_text)
    share = alpha / 255.0
    return under * (1 - share) + np.array([red, green, blue], dtype=float) * share


def _ratio(one: np.ndarray, other: np.ndarray) -> np.ndarray:
    high, low = np.maximum(one, other), np.minimum(one, other)
    return (high + 0.05) / (low + 0.05)


def _frame(name: str) -> np.ndarray:
    size = (int(design.STRIP["WIDTH"]), int(design.STRIP["HEIGHT"]))
    backdrop = Image.open(BACKDROPS / f"{name}.png").convert("RGBA")
    return np.asarray(render.tiled(backdrop, size).convert("RGB"), dtype=float)


@pytest.mark.parametrize("name", ["bright", "dark"])
def test_the_trace_marks_are_readable_over_a_bright_frame_and_a_dark_one(name) -> None:
    """The mark's own two colours, measured over photographed pixels — the way the text is measured.

    On the bright frame the rim is what a driver sees, so the rim against the backdrop is the number;
    on the dark frame the colour inside it is, so the colour against the rim is. Both are held to
    WCAG 2.1's 3:1 for a graphical object, which is the ratio a line has to reach — the 4.5:1 the
    words are held to is for text.
    """
    frame = _frame(name)
    under = frame[design.TRACE["top"]:design.TRACE["top"] + design.TRACE["height"],
                  design.TRACE["left"]:design.TRACE["left"] + design.TRACE["width"]]
    rim = _over(design.OUTLINE, under)
    for colour in (design.WHITE, design.GHOST):
        core = _over(colour, rim)
        inside = _ratio(contrast.relative_luminance(core), contrast.relative_luminance(rim))
        edge = _ratio(contrast.relative_luminance(rim), contrast.relative_luminance(under))
        assert inside.min() >= 3.0, (
            f"{name}: the colour inside its rim is {inside.min():.2f}:1 at its worst pixel")
        if name == "bright":
            assert edge.min() >= 3.0, (
                f"bright: the rim against the backdrop is {edge.min():.2f}:1 at its worst pixel")


@pytest.mark.parametrize("name", ["bright", "dark", "white", "black"])
def test_a_pedal_bar_is_readable_against_its_own_track(name) -> None:
    """The fill against the track: the fill's end is the reading, so that is the edge to measure.

    White and black are the two frames that are not photographs — the worst cases a colour can be put
    on — so a fill that passes against all four cannot be lost on a road of any brightness.
    """
    if name in ("white", "black"):
        under = np.full((design.PEDALS["height"], design.PEDALS["width"], 3),
                        255.0 if name == "white" else 0.0)
    else:
        frame = _frame(name)
        under = frame[design.PEDALS["top"]:design.PEDALS["top"] + design.PEDALS["height"],
                      design.PEDALS["left"]:design.PEDALS["left"] + design.PEDALS["width"]]
    track = _over(design.TRACK, under)
    for colour in (design.WHITE, design.AMBER, design.LABEL):
        fill = _over(colour, track)
        edge = _ratio(contrast.relative_luminance(fill), contrast.relative_luminance(track))
        assert edge.min() >= 3.0, (
            f"{name}: a fill is {edge.min():.2f}:1 against its track at its worst pixel")
