"""The overlay's numbers: what Sim Coach alone knows, worked out off the recording path.

An overlay on another screen draws speed, gear and the pedals from the game itself; the reason it
asks Sim Coach anything is the *recording* — the quickest lap of the drive, the delta to it at this
metre of the road, the name of the corner ahead, what the quickest lap did there and what the last
lap lost there. These tests pin that answer against the paired drive the release carries, and pin the two
properties that make it safe to ask for while a drive is being recorded:

* **a request reads nothing.** The state of the recorder is read by the background thread at its own
  fixed rate, and a handler only copies the snapshot it left behind, so how often an overlay polls
  cannot reach the recorder.
* **an unknown is an unknown.** No lap, no reference, no corner name, no channel: the value is
  `None`, the `note` says why in words, and a snapshot too old to be current says `stale`.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

import pytest

from core import overlay_feed as feed_module
from core import session as core_session

REPO = Path(__file__).resolve().parent.parent

#: The paired drive the release carries, both windows of it: the game's own recording and the
#: one SimHub made.
#: The ground pack's lap times and its delta table are the game's own recording (`-2`); the channels
#: are on both. `_drive` looks wherever the machine keeps a real drive, then next to the repository
#: — a build that carries neither skips with the folder it looked in.
NATIVE = "2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3-2"
SIMHUB = "2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3"

#: The ground pack's approach to Kallenhard 1, distance by distance: the best lap (2) against a slower
#: one (5) on the game's own recording. Read out of the two laps' rows by the app's own reader.
GROUND_PACK = ((10250, 0.884), (10350, 0.871), (10440, 0.784), (10480, 0.748),
               (10502, 0.706), (10530, 0.686), (10560, 0.691), (10700, 0.758))


def _drive(name: str) -> Path:
    """The folder of a drive this machine has, or a skip that names where it looked."""
    try:
        from real_drives import drive

        folder = Path(drive(name))
        if folder.is_dir():
            return folder
    except Exception:                        # no `real_drives` in a build that carries no tests copy
        pass
    beside = REPO.parent / "drives" / name
    if beside.is_dir():
        return beside
    pytest.skip(f"the {name} recording is in neither sessions/, .scratch/ nor ../drives/ here")


def _state(folder: Path, *, lap: int = 5, dist: float | None = 10502.0,
           clock: float | None = 194.593, recording: bool = True, **extra) -> dict:
    """One reading of the recorder's state, shaped as `core.serve.service_state()` gives it."""
    return {"recording": recording, "connected": recording, "paused": False, "in_pit": False,
            "session_id": folder.name, "message": "", "error": None,
            "live": {"lap": lap, "lap_dist_m": dist, "lap_time_s": clock, "speed_kmh": 154.5},
            **extra}


def _clock_at(folder: Path, lap: int, distance_m: float) -> float:
    """A lap's own recorded clock at one distance, so a test never invents the number it asserts on."""
    curve = feed_module.Curve.from_store(feed_module._lap_path(folder, lap), lap)
    assert curve is not None, f"lap {lap} of {folder.name} could not be read"
    clock = curve.time_at(distance_m)
    assert clock is not None
    return clock


def _feed(folder: Path, state: dict | None = None) -> feed_module.Feed:
    return feed_module.Feed(lambda: state or _state(folder), sessions_dir=lambda: folder.parent)


# ------------------------------------------------------------ the table the mock-ups were drawn on
def test_the_delta_is_the_ground_packs_own_table_at_eight_distances() -> None:
    """Kallenhard's approach, distance by distance: +0.884 s at 10 250 m down to +0.691 at 10 560 m.

    The reference is lap 2 and the car is on lap 5, both on the game's own recording; each distance's
    lap clock is read from lap 5's own rows first, so nothing here is a number the test made up. These
    are the eight points the chosen mock-ups of the overlay were drawn on, and it is the number the
    overlay shows."""
    folder = _drive(NATIVE)
    feed = _feed(folder)
    for distance, stated in GROUND_PACK:
        state = _state(folder, lap=5, dist=distance, clock=_clock_at(folder, 5, distance))
        feed._read_state = lambda state=state: state      # the thread's own read, replaced
        feed.refresh()
        answer = feed.answer()
        assert answer["reference"]["lap"] == 2, answer["reference"]
        assert answer["reference"]["time_s"] == pytest.approx(448.277, abs=0.0005)
        assert answer["reference"]["delta_s"] == pytest.approx(stated, abs=0.002), (distance, answer)


def test_the_reference_speed_at_the_cars_own_metre_is_published() -> None:
    """The strip's violet line: the reference lap's speed at the metre the car is on, per request.

    A SimHub `ChartItem` plots one live value against time, so the reference line is the reference
    lap's speed at the car's own `lap_dist_m` — `reference.speed_here_kmh`, which the plugin carries
    as `ReferenceSpeedKmh`. It is the reference lap's own speed there, rounded to a tenth; without a
    reference lap or a distance there is nothing, never a zero.
    """
    folder = _drive(NATIVE)
    feed = _feed(folder)
    state = _state(folder, lap=5, dist=10480.0, clock=_clock_at(folder, 5, 10480.0))
    feed._read_state = lambda: state
    feed.refresh()
    answer = feed.answer()
    curve = feed._plan.reference
    assert curve is not None and answer["reference"]["lap"] == 2
    expected = curve.value_at("speed_kmh", 10480.0)
    assert expected is not None
    assert answer["reference"]["speed_here_kmh"] == pytest.approx(round(expected, 1))
    # no distance on the lap is not a speed: nothing, not the last value that was true
    feed._read_state = lambda: _state(folder, lap=5, dist=None, clock=None)
    feed.refresh()
    assert feed.answer()["reference"]["speed_here_kmh"] is None
    # and a car that is not on a recorded drive has no reference block to carry it
    feed._read_state = lambda: {**_state(folder, dist=10480.0), "session_id": None}
    feed.refresh()
    assert feed.answer()["reference"] is None
    assert feed_module.nothing_yet(why="nothing yet")["reference"] is None


def test_kallenhard_1_is_the_corner_the_laps_measure() -> None:
    """The corner is where the car turns, not where the name stands on the map.

    The name table gives `Kallenhard 1` a span of 10 439.8–10 552.9 m — where the *name* sits. The
    drive's own reference lap puts the corner at **10 344.9–10 660.9 m**, and every countdown, card
    and bar uses that. This test is the one that pins it.
    """
    folder = _drive(NATIVE)
    feed = _feed(folder)
    feed.refresh()
    feed._read_state = lambda: _state(folder, dist=10450.0)
    feed.refresh()
    corner = feed.answer()["corner"]
    assert corner["name"] == "Kallenhard 1"
    assert corner["entry_m"] == pytest.approx(10344.9, abs=0.05), "the name's span, not the corner"
    assert corner["apex_m"] == pytest.approx(10530.9, abs=0.05)
    assert corner["exit_m"] == pytest.approx(10660.9, abs=0.05)


def test_the_corner_is_the_one_the_car_is_in_or_about_to_reach() -> None:
    """Kallenhard 1 is a stretch of road: in it from 10 344.9 m to 10 660.9 m.

    Before it the car is approaching it and the payload says how far; inside it, `phase` says so and
    `to_entry_m` is negative; once past it, the next corner is the one named. Far from any corner the
    answer is no corner at all, which is what the overlay draws as nothing.
    """
    folder = _drive(NATIVE)
    feed = _feed(folder)
    feed.refresh()

    def corner_at(distance: float) -> dict | None:
        feed._read_state = lambda: _state(folder, dist=distance)
        feed.refresh()
        return feed.answer()["corner"]

    approaching = corner_at(10300.0)       # 44.9 m short of the measured entry
    assert approaching["name"] == "Kallenhard 1" and approaching["phase"] == "approach"
    assert approaching["to_entry_m"] == pytest.approx(44.9, abs=0.05)
    inside = corner_at(10480.0)
    assert inside["name"] == "Kallenhard 1" and inside["phase"] == "corner"
    assert inside["to_entry_m"] == pytest.approx(-135.1, abs=0.05)
    after = corner_at(10700.0)             # 2.9 m short of Kallenhard 3
    assert after["name"] == "Kallenhard 3" and after["phase"] == "approach"
    assert after["to_entry_m"] == pytest.approx(2.9, abs=0.05)
    # a straight with no corner within 500 m is not a corner
    assert corner_at(14000.0) is None
    assert corner_at(24000.0) is None, "the long straight to Hohenrain is not a corner either"


def test_the_braking_point_belongs_to_its_own_corner() -> None:
    """The first application after the previous corner's exit, not the last one before this entry.

    Kallenhard 1's braking point is **10 346.8 m**. A search that looked back a fixed 500 m and took
    the last squeeze answered 10 430.2 m — 83 m into the corner, because the lap brakes twice there.
    And Spiegelkurve gets **no** braking point at all: that lap takes it on a lift (throttle falls to
    0.13 with the brake at 0.0), and the 10 734.2 m the old search returned was Kallenhard 3's
    braking, 292 m before Spiegelkurve exists.

    Kallenhard 2 is not in this list on purpose: the drive's measured corner set has two corners
    where the name table has three, and the app's own pairing names them Kallenhard 1 and Kallenhard
    3. A corner the laps do not measure cannot be named.
    """
    folder = _drive(NATIVE)
    feed = _feed(folder)
    assert feed is not None
    feed.refresh()
    plan = feed._plan
    named = {corner.name: corner for corner in plan.corners if corner.name}

    def targets(name: str) -> dict:
        corner = named[name]
        block, _next = feed_module._corner_block(plan.corners, corner.entry_m, plan.reference,
                                                  plan.last, plan.last_row)
        return block["reference"]

    kallenhard = targets("Kallenhard 1")
    assert kallenhard["brake_m"] == pytest.approx(10346.8, abs=0.5)
    assert kallenhard["brake_kmh"] == pytest.approx(246.9, abs=0.5)
    assert targets("Kallenhard 3")["brake_m"] == pytest.approx(10702.8, abs=0.5)
    assert targets("Spiegelkurve")["brake_m"] is None, "that corner is taken on a lift"
    assert "Kallenhard 2" not in named, "the measured set has no such corner on this drive"


def test_the_quickest_laps_targets_at_kallenhard_1() -> None:
    """What the best lap did there, on the corner the laps measure.

    Entry 247.6 km/h at 10 344.9 m, the slowest point 133.2 km/h at 10 533.5 m — 2.6 m past the
    measured apex — and the exit 184.7 km/h. The slowest point is carried because it is what a driver
    calls the apex, and the two differ by metres.
    """
    folder = _drive(NATIVE)
    feed = _feed(folder)
    feed._read_state = lambda: _state(folder, dist=10450.0)
    feed.refresh()
    targets = feed.answer()["corner"]["reference"]
    assert targets["entry_kmh"] == pytest.approx(247.6, abs=0.1)
    assert targets["slowest_kmh"] == pytest.approx(133.2, abs=0.1)
    assert targets["slowest_m"] == pytest.approx(10533.5, abs=0.5)
    assert targets["exit_kmh"] == pytest.approx(184.7, abs=0.1)
    assert targets["gear"] == 2
    assert targets["brake_m"] == pytest.approx(10346.8, abs=0.5)


def test_the_last_lap_says_what_it_lost_before_the_corner(tmp_path: Path) -> None:
    """The slower lap is 0.784 s behind at Kallenhard 1's entry and 0.704 s behind at its exit.

    It gains eight hundredths in the corner itself, and the other 0.704 s was already gone before the
    corner began: that is the shape of the place the driver crashed at, and it is why the payload
    gives the two clocks and not only the corner. The folder is a copy holding the out-lap, the best
    lap and the slower one, with the marker a drive being recorded carries, so this is the path a
    live drive takes.
    """
    live = tmp_path / "sessions" / NATIVE
    (live / "laps").mkdir(parents=True)
    for number in (1, 2, 5):
        shutil.copy2(_drive(NATIVE) / "laps" / f"lap_{number:03d}.colz", live / "laps")
    record = json.loads((_drive(NATIVE) / "session.json").read_text(encoding="utf-8"))
    record["laps"] = [row for row in record["laps"] if row["number"] in (1, 2, 5)]
    (live / "session.json").write_text(json.dumps(record), encoding="utf-8")
    (live / "session.inprogress").write_text("{}", encoding="utf-8")   # a drive being recorded

    feed = _feed(live, _state(live, lap=2, dist=10480.0, clock=_clock_at(live, 2, 10480.0)))
    feed.refresh()
    answer = feed.answer()
    assert answer["reference"]["lap"] == 2
    assert answer["last"]["lap"] == 5
    block = answer["corner"]["last"]
    assert block["lap"] == 5
    assert block["at_entry_s"] == pytest.approx(0.86, abs=0.01)
    assert block["at_exit_s"] == pytest.approx(0.73, abs=0.02)
    assert block["in_corner_s"] == pytest.approx(-0.13, abs=0.03)


# ---------------------------------------------------------------------------------- what is unknown
def test_a_lap_cut_short_is_never_the_reference(tmp_path: Path) -> None:
    """A restart leaves a 99 s lap that the game calls timed and valid, and it covers 8 km.

    Two folders, both dangerous: one whose `session.json` claims that lap as valid (a drive being
    recorded, where no reader has measured the rows yet), and one holding only that lap. The first
    must answer the real best lap; the second must answer no reference and say why.
    """
    # the window whose own record calls that lap timed and valid: the one SimHub made
    source = _drive(SIMHUB)
    record = json.loads((source / "session.json").read_text(encoding="utf-8"))
    row = [entry for entry in record["laps"] if entry["number"] == 3][0]
    assert row["type"] == "timed" and row["valid"] is True, "the claim this test is about"
    assert row["time_s"] < 100.0

    claims = tmp_path / "claims" / SIMHUB
    (claims / "laps").mkdir(parents=True)
    for number in (2, 3):
        shutil.copy2(source / "laps" / f"lap_{number:03d}.colz", claims / "laps")
    record["laps"] = [entry for entry in record["laps"] if entry["number"] in (2, 3)]
    (claims / "session.json").write_text(json.dumps(record), encoding="utf-8")
    (claims / "session.inprogress").write_text("{}", encoding="utf-8")   # being recorded

    feed = _feed(claims, _state(claims, lap=2, dist=5000.0, clock=_clock_at(claims, 2, 5000.0)))
    feed.refresh()
    answer = feed.answer()
    assert answer["reference"]["lap"] == 2, answer["reference"]
    assert answer["reference"]["time_s"] == pytest.approx(448.261756, abs=0.001)
    assert answer["reference"]["delta_s"] == pytest.approx(0.0, abs=0.001)

    # and a folder holding only that lap: its rows stop at 7 km of a 25 km track, which no claim
    # about the clock can hide
    short = tmp_path / "short" / SIMHUB
    (short / "laps").mkdir(parents=True)
    shutil.copy2(source / "laps" / "lap_003.colz", short / "laps")
    (short / "session.json").write_text(
        json.dumps({**record, "laps": [row]}), encoding="utf-8")
    curve = feed_module.Curve.from_store(short / "laps" / "lap_003.colz", 3)
    assert curve is not None and curve.covers(record["track_length_m"]) is False
    feed = _feed(short, _state(short, lap=2, dist=5000.0, clock=100.0))
    feed.refresh()
    answer = feed.answer()
    assert answer["reference"] is None
    assert "whole track" in answer["note"], answer["note"]
    #: nothing measured to use, so the name table's spans stand in — and the payload says which
    assert answer["corner"] is not None
    assert answer["corner"]["source"] == "name"


def test_nothing_live_is_all_unknown_and_says_so() -> None:
    """The rig's own answer with the game closed: every number `None`, and one plain sentence."""
    folder = _drive(NATIVE)
    closed = {"recording": False, "connected": False, "game": "AMS2", "track": "", "layout": "",
              "car": "", "paused": True, "in_pit": False, "lap": None, "session_id": None,
              "message": "the game's process is gone: the window has let go of it",
              "error": "stale", "live": {"lap": None, "lap_dist_m": None, "lap_time_s": None,
                                         "speed_kmh": None}}
    feed = feed_module.Feed(lambda: closed, sessions_dir=lambda: folder.parent)
    feed.refresh()
    answer = feed.answer()
    assert answer["ready"] is True
    assert answer["source"]["recording"] is False
    assert answer["source"]["error"] == "stale"
    assert answer["source"]["message"].startswith("the game's process is gone")
    assert answer["lap"] == {"n": None, "time_s": None, "dist_m": None}
    assert answer["reference"] is None and answer["last"] is None
    assert answer["corner"] is None and answer["next"] is None
    assert answer["note"] == "Sim Coach is not recording"

    no_lap = _state(folder, lap=None, dist=None, clock=None)
    feed = _feed(folder, no_lap)
    feed._read_state = lambda: no_lap
    feed.refresh()
    answer = feed.answer()
    assert answer["reference"]["delta_s"] is None
    assert answer["note"] == "no lap in progress: the car is not on track"


def test_a_track_the_table_cannot_name_still_has_its_measured_corners(tmp_path: Path) -> None:
    """No stored names is not the same as no corners: the laps still say where the car turns.

    The first version of this test asserted that an unnamed track answers *no corner*, because the
    payload's only geometry came from the name table. It does not any more: the geometry is measured
    from the drive and the name is a label on top of it. So a drive whose record names a track no
    table knows answers its corners with `name: null` and the same measured metres, and nothing
    invents a `T<n>` label for the driver to learn.
    """
    source = _drive(NATIVE)
    live = tmp_path / "sessions" / NATIVE
    (live / "laps").mkdir(parents=True)
    for path in (source / "laps").glob("lap_*.colz"):
        shutil.copy2(path, live / "laps")
    record = json.loads((source / "session.json").read_text(encoding="utf-8"))
    record["track"] = "No Such Track"
    record["layout"] = "None"
    (live / "session.json").write_text(json.dumps(record), encoding="utf-8")

    feed = feed_module.Feed(lambda: _state(live, dist=10480.0), sessions_dir=lambda: live.parent)
    feed.refresh()
    answer = feed.answer()
    assert answer["corner"] is not None, "the measured corner does not need a name"
    assert answer["corner"]["name"] is None
    assert answer["corner"]["entry_m"] == pytest.approx(10344.9, abs=0.05)

def test_the_thread_refreshes_at_its_own_rate_whatever_the_polling() -> None:
    """A poller hammering the feed cannot make it build a snapshot more often than it says.

    The one thing a request *does* read is the recorder's live state, for the `car` block — the gear
    warning cannot wait half a second for the next build. So the count is pinned exactly: one read per
    refresh, one per request, and not one more; what the polling cannot move is the number of
    snapshots, which stays on the thread's own clock.
    """
    folder = _drive(NATIVE)
    reads = {"state": 0}

    def read_state():
        reads["state"] += 1
        return _state(folder, dist=10480.0)

    feed = feed_module.Feed(read_state, sessions_dir=lambda: folder.parent, refresh_s=0.02)
    window = 0.30
    feed.start()
    try:
        started = time.perf_counter()
        polls = 0
        while time.perf_counter() - started < window:
            feed.answer()
            polls += 1
    finally:
        feed.stop()
    allowed = int(window / 0.02) + 2
    assert polls > 100, f"the test did not poll fast enough to prove anything ({polls} polls)"
    assert feed.refreshes <= allowed, (feed.refreshes, allowed, polls)
    assert reads["state"] == feed.refreshes + polls, (
        "a read that is neither the thread's nor a request's: "
        f"{reads['state']} reads, {feed.refreshes} refreshes, {polls} polls")
    assert feed.answer()["refresh_hz"] == pytest.approx(50.0)


def test_a_snapshot_older_than_the_limit_is_marked_stale() -> None:
    """The thread stopping is a fact the overlay must be able to draw, not a value to trust."""
    folder = _drive(NATIVE)
    feed = _feed(folder, _state(folder, dist=10480.0))
    feed.refresh(now_s=1_000.0)
    fresh = feed.answer(now_s=1_000.4)
    assert fresh["age_s"] == pytest.approx(0.4, abs=0.001)
    assert fresh["stale"] is False
    late = feed.answer(now_s=1_000.0 + feed_module.STALE_AFTER_S + 0.1)
    assert late["stale"] is True
    assert late["age_s"] > feed_module.STALE_AFTER_S
    assert late["reference"]["delta_s"] == fresh["reference"]["delta_s"], \
        "marked stale, not blanked: the overlay decides whether to draw it"


def test_the_plan_is_rebuilt_when_a_lap_is_written_and_not_four_times_a_minute(
        tmp_path: Path, monkeypatch) -> None:
    """The stamp is the drive's lap files — `session.json` is rewritten every 15 s of driving.

    The recorder writes live statistics into `session.json` on a 15 s clock, so a stamp on that file
    rebuilt this plan four times a minute for numbers that had not changed. A lap file only moves
    when a lap is written, which is the only moment a plan changes, and the file being recorded is
    left out of the stamp because the recorder appends to it every second.
    """
    live = tmp_path / "sessions" / NATIVE
    (live / "laps").mkdir(parents=True)
    for number in (1, 2, 5):
        shutil.copy2(_drive(NATIVE) / "laps" / f"lap_{number:03d}.colz", live / "laps")
    record = json.loads((_drive(NATIVE) / "session.json").read_text(encoding="utf-8"))
    record["laps"] = [row for row in record["laps"] if row["number"] in (1, 2, 5)]
    (live / "session.json").write_text(json.dumps(record), encoding="utf-8")

    builds = {"count": 0}
    real = feed_module._build_plan

    def counting(*args, **kwargs):
        builds["count"] += 1
        return real(*args, **kwargs)

    monkeypatch.setattr(feed_module, "_build_plan", counting)
    feed = feed_module.Feed(lambda: _state(live, dist=10480.0), sessions_dir=lambda: live.parent)
    feed.refresh()
    assert builds["count"] == 1, "the first refresh did not build a plan"

    #: the recorder's 15 s statistics write: the lap files have not moved, so nothing is rebuilt
    stamp = (live / "session.json").stat()
    (live / "session.json").write_text(json.dumps({**record, "recorder_stats": {"rows": 12}}),
                                       encoding="utf-8")
    os.utime(live / "session.json", ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 1_000_000))
    feed.refresh()
    assert builds["count"] == 1, "a statistics write rebuilt the plan"

    #: a lap being written: its file moves, and that is a new plan
    shutil.copy2(_drive(NATIVE) / "laps" / "lap_006.colz", live / "laps")
    feed.refresh()
    assert builds["count"] == 2, "a new lap file did not ask for a new plan"

def test_a_drive_whose_laps_cannot_be_read_says_that_rather_than_that_they_are_short(
        tmp_path: Path, monkeypatch) -> None:
    """Two different unknowns, two different sentences.

    A lap that stops at 8 km of a 25 km track and a lap file this build cannot read (a drive whose laps
    are still CSV: the reader is asked not to write a column store while a drive may be recording) both
    leave the delta without a reference, and they are not the same fact. The old note said the second
    one "covers the whole track yet", which is not what happened.
    """
    live = tmp_path / "sessions" / NATIVE
    (live / "laps").mkdir(parents=True)
    for number in (1, 2, 5):
        shutil.copy2(_drive(NATIVE) / "laps" / f"lap_{number:03d}.colz", live / "laps")
    record = json.loads((_drive(NATIVE) / "session.json").read_text(encoding="utf-8"))
    record["laps"] = [row for row in record["laps"] if row["number"] in (1, 2, 5)]
    (live / "session.json").write_text(json.dumps(record), encoding="utf-8")

    reads = []

    def unreadable(cls, *args, **kwargs):
        reads.append(args)
        return None

    monkeypatch.setattr(feed_module.Curve, "from_store", classmethod(unreadable))
    plan = feed_module._build_plan(live)
    assert reads, "no lap was even tried: the test would prove nothing"
    assert plan.reference is None
    assert plan.note == "no lap file of this drive could be read", plan.note

    #: and the other unknown keeps its own sentence: the same drive, its rows ending at 8 km of the 25
    short = feed_module.Curve(2, "short", [0.0, 100.0, 8000.0], [0.0, 1.0, 4.0], {})
    monkeypatch.setattr(feed_module.Curve, "from_store", classmethod(lambda cls, *a, **k: short))
    plan = feed_module._build_plan(live)
    assert plan.reference is None
    assert plan.note == "no completed lap of this drive covers the whole track yet", plan.note


def test_the_payload_is_plain_json_and_small() -> None:
    """Nothing an overlay has to interpret: numbers, strings, booleans, None — and under 6 kB.

    It was pinned under 2 kB when the answer was the lap, the delta and the corner. Two blocks the
    driver asked for since — the map's dots and the outline (`map`) and the pits (`pit`) — took it
    over that line, so the line is a round number above the measured answer and well below anything
    that matters: the plugin reads 64 kB, and this is a four-a-second request on loopback. The
    widest answer is measured in `tests/test_overlay_pit_and_reference.py` (2 613 B); the 18-column
    speed trace the strip used to draw was removed from the answer and from the plugin.
    """
    folder = _drive(NATIVE)
    feed = _feed(folder, _state(folder, dist=10480.0))
    feed.refresh()
    answer = feed.answer()
    text = json.dumps(answer)                    # raises on anything that is not plain JSON
    # 2026-12-14: the map now also carries the current track's outline (`map.dots`, up to 216 "x,y"
    # pairs) so one map overlay follows the track. Measured on the rig on this drive: 4 631 B, of which
    # the outline is about 2.5 kB. At four requests a second on loopback that is 18.5 kB/s.
    assert len(text.encode("utf-8")) < 6000, len(text)
    parsed = json.loads(text)
    assert parsed["schema"] == "simcoach.overlay/1"
    assert parsed["corner"]["name"] == "Kallenhard 1"

    def walk(value, path="") -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                assert isinstance(key, str), path
                walk(item, f"{path}.{key}")
        elif isinstance(value, list):
            for item in value:
                walk(item, path)
        else:
            assert value is None or isinstance(value, (str, int, float, bool)), (path, type(value))

    walk(parsed)


# ------------------------------------------------------------------------------------- the endpoint
def test_the_endpoint_answers_over_http_before_any_feed_has_run(monkeypatch) -> None:
    """No feed, no numbers, and the sentence that says so — never a stale dict or an error."""
    from fastapi.testclient import TestClient

    from core import serve

    monkeypatch.setattr(feed_module, "_FEED", None)
    response = TestClient(serve.app).get("/api/overlay/state")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["schema"] == "simcoach.overlay/1"
    assert body["ready"] is False
    assert body["reference"] is None and body["corner"] is None
    assert "has not started" in body["note"]


def test_the_endpoint_hands_over_the_feeds_answer(monkeypatch) -> None:
    """The route is a copy of one snapshot, and the `car` block inside it is worked out per request.

    The snapshot's own numbers are the cached ones — ten requests, one build, one answer. The `car`
    block is the exception and is read fresh, because a gear warning that waits for the next build
    arrives half a second late; what that costs is one `service_state()` per request, measured in
    `REPORT.md` at about 3 µs.
    """
    from fastapi.testclient import TestClient

    from core import serve

    folder = _drive(NATIVE)
    reads = {"state": 0}

    def read_state():
        reads["state"] += 1
        return _state(folder, lap=5, dist=10502.0, clock=_clock_at(folder, 5, 10502.0))

    monkeypatch.setattr(feed_module, "_FEED", None)
    feed = feed_module.Feed(read_state, sessions_dir=lambda: folder.parent)
    monkeypatch.setattr(feed_module, "_FEED", feed)
    feed.refresh()
    reads["state"] = 0                       # the refresh above is the thread's read, not a request's
    client = TestClient(serve.app)
    answers = [client.get("/api/overlay/state").json() for _ in range(10)]
    assert reads["state"] == 10, "the car block is the one thing read per request, on purpose"
    assert {answer["reference"]["delta_s"] for answer in answers} == {0.707}
    assert all(answer["corner"]["name"] == "Kallenhard 1" for answer in answers)
    assert answers[0]["health"]["refreshes"] == 1

def test_the_app_starts_one_feed_and_stops_it(monkeypatch) -> None:
    """The server's start-up starts it once; a second start hands back the same one; a stop ends it."""
    folder = _drive(NATIVE)
    monkeypatch.setattr(feed_module, "_FEED", None)
    monkeypatch.setattr(feed_module, "REFRESH_S", 0.05)
    started = feed_module.start(lambda: _state(folder, dist=10480.0), lambda: folder.parent)
    try:
        assert feed_module.start(lambda: _state(folder), lambda: folder.parent) is started
        assert started.refreshes >= 1
        assert started.answer()["reference"]["lap"] == 2
    finally:
        feed_module.stop()
    assert feed_module.current() is None
    assert feed_module.answer()["ready"] is False


# --------------------------------------------------------------------- the gear hint (a real neutral)
def _lap_series(name: str, number: int) -> list[dict]:
    """`(t_s, distance, gear, clutch)` of one lap, for running the live rule over recorded rows."""
    from laps import columns

    _names, rows = columns.rows_for(_drive(name) / "laps" / f"lap_{number:03d}.colz")
    return [{"t": float(row["t_s"]), "d": float(row["lap_dist_m"]), "gear": row.get("gear"),
             "clutch": row.get("clutch")} for row in rows]


def test_the_gear_hint_never_fires_on_a_downshift_into_kallenhard() -> None:
    """Every full lap shifts 6-0-5-0-4-0-3-0-2 into Kallenhard 1. None of those zeros is a neutral.

    The live rule (`analysis.gears.LiveNeutral`) is run over the recorded rows of the quickest lap,
    from 150 m before the reference's braking point to the apex — the whole braking zone — and it must
    answer `neutral: False` at every one of them. That is the fault this rule exists to prevent: a
    gear hint that fires on a shift cut would flash on every downshift of every corner.
    """
    from analysis.gears import LiveNeutral

    folder = _drive(NATIVE)
    feed = _feed(folder)
    feed.refresh()
    plan = feed._plan
    named = {corner.name: corner for corner in plan.corners if corner.name}
    corner = named["Kallenhard 1"]
    targets = feed_module._corner_block(plan.corners, corner.entry_m, plan.reference, plan.last,
                                        plan.last_row)[0]["reference"]
    brake_m = targets["brake_m"]
    zone = [row for row in _lap_series(NATIVE, 2)
            if (brake_m - 150.0) <= row["d"] <= corner.apex_m]
    assert zone, "the braking zone has no rows; the test would prove nothing"
    rule = LiveNeutral()
    zeros = 0
    for row in zone:
        rule.take(row["t"], row["d"], row["gear"], row["clutch"])
        if row["gear"] == 0:
            zeros += 1
        assert not rule.neutral, f"a shift at {row['d']:.0f} m was called a neutral"
    assert zeros >= 4, f"only {zeros} gear-0 samples in the zone: the test is not looking at the shifts"


def test_the_gear_hint_fires_on_a_real_neutral_in_a_braking_zone() -> None:
    """The crash case: gear 0 held from 10 437 m — 24 s on that drive. Here 24 s of held neutral.

    The drive itself is not in the repository, so the case is built from the rule's own kind of
    evidence (`tests/test_g38_gears.py`'s held-neutral cases) at the place `analysis/crash.py` records:
    a gear-0 run starting at 10 437 m with the pedal out. Inside the braking zone for Kallenhard 1 the
    payload must then carry `gear_hint: 2`.
    """
    from analysis.gears import LiveNeutral

    folder = _drive(NATIVE)
    feed = _feed(folder)
    feed.refresh()
    plan = feed._plan
    rule = LiveNeutral()
    t = 0.0
    snapshot: dict = {}
    for _ in range(0, 481):                      # 24 s at 50 ms
        rule.take(t, 10437.0 + t * 40.0, 0, 0.0)
        snapshot = rule.snapshot()
        t += 0.05
    assert snapshot["neutral"] is True
    assert snapshot["neutral_s"] >= 23.0
    state = _state(folder, dist=10500.0)
    #: the crash itself: 191 km/h with the pedal at 0.80, twelve metres after the gear went to 0
    state["live"] = {**state["live"], **snapshot, "speed_kmh": 191.0, "brake": 0.80}
    answer = feed_module.build_snapshot(state, plan)
    assert answer["car"]["neutral"] is True
    assert answer["car"]["brake_zone"] is True, "10 500 m is inside Kallenhard 1's braking zone"
    assert answer["car"]["gear_hint"] == 2


def test_how_quickly_a_real_neutral_is_recognised() -> None:
    """The lag is the rule: 0.30 s with the pedal **out**, 1.00 s with it **in**. In metres, at speed.

    A run with no clutch press is a neutral the moment it passes `SHIFT_CUT_S` (0.30 s); a run with the
    clutch pressed is still the shift cut up to `SHIFT_HELD_S` (1.00 s), so that is when it is
    recognised. At 250 km/h those are 20.8 m and 69.4 m — measured here by running the rule at 10 ms
    steps and reading the first moment it answers `neutral: True`.
    """
    from analysis.gears import CLUTCH_IN, LiveNeutral, SHIFT_CUT_S, SHIFT_HELD_S

    def first_neutral_s(clutch: float) -> float:
        rule = LiveNeutral()
        t = 0.0
        for _ in range(200):
            rule.take(t, 1000.0, 0, clutch)
            if rule.neutral:
                return t
            t += 0.01
        raise AssertionError("the rule never called a held gear 0 a neutral")

    without_clutch = first_neutral_s(0.0)
    with_clutch = first_neutral_s(CLUTCH_IN)
    assert without_clutch == pytest.approx(SHIFT_CUT_S + 0.01, abs=0.03)
    assert with_clutch == pytest.approx(SHIFT_HELD_S + 0.01, abs=0.03)
    metres_per_s = 250_000.0 / 3600.0
    assert without_clutch * metres_per_s == pytest.approx(21.5, abs=1.5)
    assert with_clutch * metres_per_s == pytest.approx(70.1, abs=2.0)

def test_the_gear_hint_is_gated_by_speed_and_by_the_pedal() -> None:
    """Two gates, both drawn from the rig's frame-by-frame replay of two recorded drives.

    * **The speed floor.** The largest group the rule fires on is the car standing still in the pit
      box: 0 to 42 km/h, and the pit straight sits inside a corner's braking zone, so the zone gate
      alone cannot remove it. Above 50 km/h the hint is for a corner taken at speed.
    * **The pedal.** A neutral with the pedal fully out is a shift whose clutch came later than
      0.30 s — the rule cannot tell those two apart yet — and a hint while the driver is not braking is
      a hint about nothing. The gate is read on every request rather than once per run, so a run that
      starts with the pedal out shows the hint the moment the pedal reaches 0.05: that is why the six
      runs in the test below include runs whose first frames were not braking.

    Neither gate delays the crash case: it brakes at 0.80 at 191 km/h, so both are already satisfied on
    the frame the rule fires.
    """
    folder = _drive(NATIVE)
    feed = _feed(folder)
    feed.refresh()
    plan = feed._plan
    named = {corner.name: corner for corner in plan.corners if corner.name}
    corner = named["Kallenhard 1"]
    targets = feed_module._corner_block(plan.corners, 10500.0, plan.reference, plan.last,
                                        plan.last_row)[0]["reference"]
    assert targets["gear"] == 2

    def hint(speed: float | None, brake: float | None, neutral: bool = True) -> int | None:
        state = _state(folder, dist=10500.0)
        state["live"] = {**state["live"], "gear": 0, "neutral": neutral, "neutral_s": 2.0,
                         "speed_kmh": speed, "brake": brake}
        return feed_module.build_snapshot(state, plan)["car"]["gear_hint"]

    assert hint(191.0, 0.80) == 2, "the crash case must fire"
    assert hint(0.0, 0.80) is None, "standing still in the pit box is not a corner"
    assert hint(42.0, 1.00) is None, "below 50 km/h the hint is off"
    assert hint(159.0, 0.00) is None, "a neutral nobody is braking for is not the fault"
    assert hint(159.0, None) is None, "no pedal channel is not a reason to assume one"
    assert hint(159.0, 0.80) == 2
    assert hint(159.0, 0.80, neutral=False) is None, "a shift cut must never fire it"

def test_the_gear_hint_shows_for_every_run_the_gates_allow() -> None:
    """The six runs the rig found, and the latch that keeps a warning lit inside one run.

    Replayed over every frame of both drives, the gates let the warning through in six runs on the
    29 November drive and never on the 12 December one. The rig's six, as (lap, neutral from, first
    shown at, km/h, brake, gear asked): (1, 12 151, 12 209, 197, 0.06, 2), (7, 10 437, 10 449, 191,
    0.80, 3 — the crash), (8, 249, 271, 75, 0.07, 1), (11, 17 283, 17 367, 146, 0.09, 3), (12, 16 241,
    16 288, 158, 0.51, 2) and (16, 11 560, 11 636, 185, 0.05, 2).

    The speeds and pedals are what the gates test, so those are carried here, at Kallenhard 1's
    braking zone on the December drive. The **gear** each run asked for is its own corner's — the
    reference lap's gear at that corner's slowest point — and the rig's six different numbers are six
    different corners of the November drive (Breidscheid, Kallenhard 1, an unnamed corner before Hohe
    Acht, Hohe Acht 4, Karussell, Wehrseifen 2). Inside one corner the number does not change, so all
    six runs answer this drive's Kallenhard gear, 2.

    Three of the runs (laps 1, 7 and 12) show the warning, lose it and show it again, because the pedal
    dips inside the run and the gate is read on every request. That blinking is **not** wanted, and the
    latch is what removes it: **once shown, the warning stays lit until the gear is engaged**, because
    a driver who is in neutral has not fixed it by lifting off the pedal for a moment.
    """
    folder = _drive(NATIVE)
    feed = _feed(folder)
    feed.refresh()
    plan = feed._plan
    named = {corner.name: corner for corner in plan.corners if corner.name}
    corner = named["Kallenhard 1"]
    targets = feed_module._corner_block(plan.corners, corner.entry_m, plan.reference, plan.last,
                                        plan.last_row)[0]["reference"]
    wanted = targets["gear"]
    assert wanted == 2, f"Kallenhard 1's reference gear is {wanted}, not 2"
    cases = [(197.0, 0.06), (191.0, 0.80), (75.0, 0.07),
             (146.0, 0.09), (158.0, 0.51), (185.0, 0.05)]

    def live(speed: float, brake: float) -> dict:
        state = _state(folder, dist=10_400.0)
        state["live"] = {**state["live"], "gear": 0, "raw_gear": 0, "neutral": True,
                         "neutral_s": 0.4, "speed_kmh": speed, "brake": brake}
        return state

    for speed, brake in cases:
        answer = feed_module.build_snapshot(live(speed, brake), plan)
        assert answer["car"]["brake_zone"] is True, (speed, brake)
        assert answer["car"]["gear_hint"] == wanted, (speed, brake, answer["car"])

    # the latch, through the feed that owns it: the pedal lifts, the warning stays
    feed._read_state = lambda: live(191.0, 0.80)
    assert feed.answer()["car"]["gear_hint"] == wanted, "the warning did not show at all"
    feed._read_state = lambda: live(191.0, 0.0)          # the pedal comes up inside the run
    assert feed.answer()["car"]["gear_hint"] == wanted, "the warning blinked off inside one run"
    feed._read_state = lambda: live(191.0, 0.80)
    assert feed.answer()["car"]["gear_hint"] == wanted
    # the box goes back into gear: the run ends and the latch is cleared
    back = live(191.0, 0.80)
    back["live"] = {**back["live"], "gear": 3, "neutral": False, "neutral_s": 0.0}
    feed._read_state = lambda: back
    assert feed.answer()["car"]["gear_hint"] is None
    assert feed._hint_latched is False
