"""The map and the ghost in the overlay feed: two pixels, or a sentence saying why not.

The ghost is the reference lap's position **at the same lap time**, so the test that matters is the one
that pins the clock: the reference is a curve of clock against distance, and the ghost stands where
that curve was when the lap being driven had reached this many seconds. Everything else here is the
rule the rest of the feed already keeps — an unknown is `None` and a sentence, never a dot at the
top-left corner and never a zero.

The block is worked out per request, not per snapshot, for the reason the `car` block is: a dot half a
second old is 20 m of road at 150 km/h. These tests pin that too, by counting the reads.
"""

from __future__ import annotations

import gzip
import json
import os
from pathlib import Path

import pytest

from core import map_view
from core import overlay_feed as feed_module

REPO = Path(__file__).resolve().parent.parent

#: A 3000 m square, the same shape the `test_simhub_map` tests use: four corners and the way back.
SQUARE = ((0.0, 0.0, 0.0), (0.25, 1000.0, 0.0), (0.5, 1000.0, 500.0), (0.75, 0.0, 500.0),
          (1.0, 0.0, 0.0))
LENGTH_M = 3000.0


def _map_folder(tmp_path: Path) -> Path:
    folder = tmp_path / "MapRecordsCloud"
    folder.mkdir(exist_ok=True)
    document = {"CarCoordinates": [{"Key": "00:00:00", "Value": [x, 0.0, z], "CurrentSector": 1,
                                    "p": p} for p, x, z in SQUARE]}
    (folder / f"square-{LENGTH_M:.1f}.shtl").write_bytes(
        gzip.compress(json.dumps(document).encode("utf-8")))
    return folder


def _projection(tmp_path: Path, monkeypatch) -> map_view.Projection:
    folder = _map_folder(tmp_path)
    monkeypatch.setenv("SIMCOACH_SIMHUB_MAPS", str(folder))
    projection = map_view.projection_for(LENGTH_M)
    assert projection is not None
    return projection


def _plan(*, length_m: float | None = LENGTH_M, reference=None, lap_number: int = 2):
    plan = feed_module.Plan()
    plan.where = {"track_length_m": length_m} if length_m is not None else {}
    plan.reference = reference
    plan.reference_row = {"number": lap_number} if reference is not None else None
    return plan


def _reference() -> feed_module.Curve:
    """A whole reference lap: 3000 m in 20 s, at 150 m a second, so a reader can check the arithmetic.

    Rows at 0, 1500 and 3000 m and at 0, 10 and 20 s: 6 s is 900 m, which is a third of the lap.
    """
    return feed_module.Curve(2, "lap_002", [0.0, 1500.0, 3000.0], [0.0, 10.0, 20.0], {})


def _live(*, dist: float | None = 60.0, clock: float | None = 6.0) -> dict:
    """The `live` block of one reading of the recorder, as `service_state()` gives it."""
    return {"lap": 3, "lap_dist_m": dist, "lap_time_s": clock, "speed_kmh": 120.0, "gear": 4}


def _state(*, dist: float | None = 60.0, clock: float | None = 6.0) -> dict:
    return {"recording": True, "connected": True, "paused": False, "in_pit": False,
            "session_id": None, "message": "", "error": None, "live": _live(dist=dist, clock=clock)}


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


# ------------------------------------------------------------------------------ the clock, inverted
def test_a_reference_lap_says_where_it_was_at_a_clock_of_its_own():
    reference = _reference()
    assert reference.distance_at(0.0) == pytest.approx(0.0)
    assert reference.distance_at(5.0) == pytest.approx(750.0)
    assert reference.distance_at(6.0) == pytest.approx(900.0)
    assert reference.distance_at(15.0) == pytest.approx(2250.0)
    # before its first row it is at its first, and past its last row it stands on the line it finished
    assert reference.distance_at(-3.0) == pytest.approx(0.0)
    assert reference.distance_at(999.0) == pytest.approx(3000.0)
    assert feed_module.Curve(2, "empty", [], [], {}).distance_at(1.0) is None


def test_the_inverse_is_the_inverse_of_the_curve_the_app_already_had():
    reference = _reference()
    for distance in (0.0, 250.0, 1500.0, 2750.0, 3000.0):
        clock = reference.time_at(distance)
        assert clock is not None
        assert reference.distance_at(clock) == pytest.approx(distance, abs=1e-9)


# --------------------------------------------------------------------------------------- the block
def test_the_ghost_stands_where_the_reference_was_at_this_lap_time(tmp_path: Path, monkeypatch):
    projection = _projection(tmp_path, monkeypatch)
    block = feed_module.map_block(_plan(reference=_reference()), _live(dist=900.0, clock=6.0),
                                  {"track_length_m": LENGTH_M})
    # the car is 900 m of 3000 m round; the reference was at 900 m at this same 6 s, so the dots agree
    assert block["live"]["fraction"] == pytest.approx(900.0 / LENGTH_M)
    assert block["ghost"]["fraction"] == pytest.approx(900.0 / LENGTH_M)
    assert (block["live"]["x"], block["live"]["y"]) == pytest.approx(projection.at(900.0 / LENGTH_M))
    assert block["ghost"]["lap"] == 2 and block["ghost_finished"] is False
    assert block["note"] == ""


def test_a_quicker_reference_is_ahead_of_the_car_on_the_map(tmp_path: Path, monkeypatch):
    """The reference lap covers 3000 m in 20 s; at 6 s it is at 900 m while the car is only at 600 m."""
    _projection(tmp_path, monkeypatch)
    block = feed_module.map_block(_plan(reference=_reference()), _live(dist=600.0, clock=6.0),
                                  {"track_length_m": LENGTH_M})
    assert block["ghost"]["fraction"] > block["live"]["fraction"]
    assert block["ghost"]["fraction"] - block["live"]["fraction"] == pytest.approx(300.0 / LENGTH_M)


def test_a_reference_that_has_finished_stands_on_the_line(tmp_path: Path, monkeypatch):
    _projection(tmp_path, monkeypatch)
    block = feed_module.map_block(_plan(reference=_reference()), _live(dist=2900.0, clock=32.0),
                                  {"track_length_m": LENGTH_M})
    assert block["ghost"]["fraction"] == pytest.approx(1.0)
    assert block["ghost_finished"] is True


@pytest.mark.parametrize("plan_kwargs, live, where, expected", [
    ({"length_m": None}, _live(), {}, "no track length yet"),
    ({"reference": None}, _live(), {"track_length_m": LENGTH_M}, "no completed lap to be the ghost"),
    ({}, _live(dist=None), {"track_length_m": LENGTH_M}, "no lap in progress"),
    ({"reference": _reference()}, _live(clock=None), {"track_length_m": LENGTH_M},
     "no lap clock yet"),
])
def test_an_unknown_map_is_none_and_a_sentence(tmp_path: Path, monkeypatch, plan_kwargs, live, where,
                                               expected):
    _projection(tmp_path, monkeypatch)
    block = feed_module.map_block(_plan(**plan_kwargs), live, where)
    assert expected in block["note"]
    assert block["ghost"] is None
    if plan_kwargs.get("length_m", LENGTH_M) is not None and where:
        # the car's own dot does not depend on the ghost: it is known as soon as the lap is
        assert block["live"] is not None or "no lap in progress" in block["note"]


def test_a_track_length_with_no_map_file_says_so(tmp_path: Path, monkeypatch):
    empty = tmp_path / "no-maps-here"
    empty.mkdir()
    monkeypatch.setenv("SIMCOACH_SIMHUB_MAPS", str(empty))
    block = feed_module.map_block(_plan(reference=_reference()), _live(), {"track_length_m": 4321.0})
    assert block["live"] is None and block["ghost"] is None
    assert block["source"] == ""
    assert "no track map file" in block["note"]


def test_a_broken_map_file_puts_its_own_sentence_in_the_block(tmp_path: Path, monkeypatch):
    folder = tmp_path / "MapRecordsCloud"
    folder.mkdir()
    (folder / "junk-3000.shtl").write_bytes(b"not a json document")
    monkeypatch.setenv("SIMCOACH_SIMHUB_MAPS", str(folder))
    block = feed_module.map_block(_plan(reference=_reference()), _live(), {"track_length_m": 3000.0})
    assert "not JSON" in block["note"]


def test_a_car_past_the_line_is_kept_on_the_end_of_the_outline(tmp_path: Path, monkeypatch):
    projection = _projection(tmp_path, monkeypatch)
    block = feed_module.map_block(_plan(reference=_reference()), _live(dist=3500.0),
                                  {"track_length_m": LENGTH_M})
    assert block["live"]["fraction"] == pytest.approx(1.0)
    assert (block["live"]["x"], block["live"]["y"]) == pytest.approx(projection.at(1.0))


# ----------------------------------------------------------------------------------- through a feed
def _feed(state: dict) -> feed_module.Feed:
    feed = feed_module.Feed(lambda: state, sessions_dir=lambda: Path("."))
    feed._plan = _plan(reference=_reference())
    feed._snapshot = {"where": {"track_length_m": LENGTH_M},
                      "lap": {"n": 3, "time_s": 6.0, "dist_m": 60.0}, "corner": None, "next": None}
    return feed


def test_the_answer_carries_the_map_and_reads_the_recorder_once(tmp_path: Path, monkeypatch):
    _projection(tmp_path, monkeypatch)
    reads = []
    feed = feed_module.Feed(lambda: (reads.append(1), _state())[1], sessions_dir=lambda: Path("."))
    feed._plan = _plan(reference=_reference())
    feed._snapshot = {"where": {"track_length_m": LENGTH_M},
                      "lap": {"n": 3, "time_s": 6.0, "dist_m": 60.0}, "corner": None, "next": None}
    answer = feed.answer()
    assert len(reads) == 1, "a request reads the recorder once, and the map is worked out from that"
    assert answer["map"]["live"] is not None and answer["map"]["ghost"] is not None


def test_the_dots_follow_the_request_and_not_the_half_second_snapshot(tmp_path: Path, monkeypatch):
    _projection(tmp_path, monkeypatch)
    feed = _feed(_state(dist=60.0, clock=6.0))
    first = feed.answer()["map"]["live"]
    feed._read_state = lambda: _state(dist=660.0, clock=9.0)
    second = feed.answer()["map"]["live"]
    assert first != second
    assert second["fraction"] == pytest.approx(660.0 / LENGTH_M)


def test_before_any_feed_has_run_the_map_is_absent_not_invented():
    answer = feed_module.nothing_yet(why="nothing yet")
    assert answer["map"] is None


def test_the_snapshot_itself_does_not_carry_stale_dots(tmp_path: Path, monkeypatch):
    """`build_snapshot` is the twice-a-second plan; the dots are added by `answer` for that request."""
    _projection(tmp_path, monkeypatch)
    snapshot = feed_module.build_snapshot(_state(), _plan(reference=_reference()))
    assert "map" not in snapshot


# ------------------------------------------------------- the ghost of a lap that was really driven
def _recorded_laps() -> Path:
    """A folder of recorded laps: the repository's copy of the paired drive, or `SIMCOACH_LAPS`."""
    candidates = []
    given = os.environ.get("SIMCOACH_LAPS", "")
    if given.strip():
        candidates.append(Path(given.strip()))
    try:
        from real_drives import drive

        candidates.append(Path(drive("2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3-2"))
                          / "laps")
    except Exception:                        # no tests copy of `real_drives` here
        pass
    candidates.append(REPO / ".scratch" / "overlay" / "drives"
                      / "2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3-2" / "laps")
    for candidate in candidates:
        if candidate.is_dir() and any(candidate.glob("lap_*.colz")):
            return candidate
    pytest.skip("no recorded laps here: set SIMCOACH_LAPS to a drive's laps folder")


def test_the_ghost_of_a_real_lap_is_ahead_where_the_real_lap_was_quicker(tmp_path: Path, monkeypatch):
    """Laps 1 and 2 of the 2026-12-12 drive, at the same lap time, on the rig's own map.

    Lap 2 of that drive is 448.243 s and lap 1 is 454.208 s. At the same clock the quicker lap is
    further round, so the ghost must be ahead of the car — and it must be ahead by exactly the distance
    the reference's own rows put it at that clock, read back through `time_at`. Five points round the
    lap, all on the real outline.
    """
    folder = _recorded_laps()
    length = 25389.482421875
    projection = map_view.projection_for(length)
    if projection is None:
        pytest.skip("the rig's map file is not in this checkout: set SIMCOACH_SIMHUB_MAPS")
    car = feed_module.Curve.from_store(feed_module._lap_path(folder, 1), 1)
    reference = feed_module.Curve.from_store(feed_module._lap_path(folder, 2), 2)
    assert car is not None and reference is not None
    assert car.time_s == pytest.approx(454.208, abs=0.001)
    assert reference.time_s == pytest.approx(448.243, abs=0.001)
    plan = _plan(reference=reference)
    seen = set()
    ahead = 0
    for share in (0.1, 0.3, 0.5, 0.7, 0.9):
        distance = share * length
        clock = car.time_at(distance)
        assert clock is not None
        block = feed_module.map_block(plan, {"lap_dist_m": distance, "lap_time_s": clock},
                                      {"track_length_m": length})
        assert block["ghost"] is not None and block["live"] is not None, block
        ghost_distance = block["ghost"]["fraction"] * length
        assert reference.time_at(ghost_distance) == pytest.approx(clock, abs=0.05)
        if ghost_distance > distance:
            ahead += 1
        assert 0.0 <= block["ghost"]["x"] <= 200.0 and 0.0 <= block["ghost"]["y"] <= 200.0
        seen.add((block["ghost"]["x"], block["ghost"]["y"]))
    assert ahead == 5, "the quicker lap is behind the car at some point of the drive"
    assert len(seen) >= 4, "the ghost did not move round the map"


def test_a_feed_with_no_drive_yet_answers_the_map_with_a_sentence(tmp_path: Path, monkeypatch):
    """Before the first drive there is no track length, so there is no map — and not an exception."""
    _projection(tmp_path, monkeypatch)
    feed = feed_module.Feed(lambda: _state(dist=None, clock=None), sessions_dir=lambda: Path("."))
    answer = feed.answer()
    assert answer["map"]["live"] is None and answer["map"]["ghost"] is None
    assert "no track length" in answer["map"]["note"]
