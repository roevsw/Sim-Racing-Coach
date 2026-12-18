"""A lap that stopped before the line is an in-lap where it is written, too (rig 2026-12-18).

The drive of 2026-12-18 02:47: on the Nordschleife 24h layout (25,389 m) the car was returned to the
pit box at 12,501 m while it still rolled at 20 km/h. The distance jumped back to 297.6 m, the jump
closed the lap, and the restart test asks for a car standing on both sides, so `session.json` said
lap 2 was `timed` and valid at 238 s, and the live lap list called it timed too, which made it the
second screen's best lap. The reader always showed it as an in-lap ("the rows cover 49 % of the
lap"). Now the recording says what the reader says.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import second_screen
from core.contract import Frame, SessionMeta
from core.session import read_json, summary
from ingest.live import LiveTracker
from ingest.recorder import Recorder
from laps import facts
from laps.classify import ends_short_of_line
from tests.test_links import FINISH_M, TRACK_M, _frames, _meta

HZ = 20.0
PIT_BOX_M = 297.6


@pytest.fixture(autouse=True)
def _own_store(tmp_path):
    facts.set_directory(tmp_path / "store")
    yield
    facts.set_directory(None)


def _drive(stop_at: float, *, crawl_kmh: float = 20.0):
    """An out-lap from the box, a whole lap, a lap that ends at `stop_at` with the car put back in the
    box while it still rolls at `crawl_kmh`, and a lap out of the box to the line and a little past."""
    clock = 0.0

    def stretch(start, end, kmh, counter, valid=1):
        nonlocal clock
        at = start
        while at < end:
            yield Frame(t_s=clock, lap=counter, values={
                "lap_dist_m": at, "speed_kmh": kmh, "lap_valid": valid, "throttle": 1.0,
                "brake": 0.0, "gear": 5, "x_m": at, "z_m": 0.0})
            clock += 1.0 / HZ
            at += kmh / 3.6 / HZ

    yield from stretch(PIT_BOX_M, TRACK_M, 150.0, 1)               # out of the box
    yield from stretch(0.5, TRACK_M, 180.0, 2)                      # a whole lap
    yield from stretch(0.5, stop_at - 20.0, 180.0, 3)               # ...and half of the next
    yield from stretch(stop_at - 20.0, stop_at, crawl_kmh, 3)       # slowing, still rolling
    clock += 10.0                                                   # the menu: the car goes back
    for _ in range(int(3 * HZ)):                                    # standing in the box
        yield Frame(t_s=clock, lap=3, values={"lap_dist_m": PIT_BOX_M, "speed_kmh": 0.0,
                                              "lap_valid": 0, "throttle": 0.0, "brake": 0.0,
                                              "gear": 0, "x_m": PIT_BOX_M, "z_m": 0.0})
        clock += 1.0 / HZ
    yield from stretch(PIT_BOX_M + 0.5, TRACK_M, 150.0, 3)          # out of the box again
    yield from stretch(0.5, 400.0, 180.0, 4)                        # over the line


def _meta_24h() -> SessionMeta:
    return _meta(layout="24h")


def _record(base: Path, frames, meta: SessionMeta | None = None) -> tuple[Path, LiveTracker]:
    """Record the frames as the service does, with the live lap list beside the recorder."""
    recorder = Recorder(base, meta or _meta_24h(), {"channels": {}}, stream=False,
                        frame_writes=False)
    recorder.worker_enabled = False
    tracker = LiveTracker()
    for frame in frames:
        crossed = recorder.add(frame)
        tracker.frame(frame.t_s, dict(frame.values))
        if crossed:
            tracker.crossing(frame.t_s, dict(frame.values), short=recorder.last_lap_short)
    return Path(recorder.close().root), tracker


def test_the_rigs_lap_is_written_as_an_in_lap(tmp_path):
    folder, _tracker = _record(tmp_path, _drive(0.49 * TRACK_M))
    laps = {lap["number"]: lap for lap in read_json(folder / "session.json")["laps"]}
    assert laps[2]["type"] == "timed" and laps[2]["valid"] is True, laps[2]
    assert laps[3]["type"] == "in", laps[3]
    assert laps[3]["valid"] is True, "the game's own verdict is kept: only the type was wrong"


def test_the_page_says_the_same_and_the_whole_lap_stays_the_best(tmp_path):
    folder, _tracker = _record(tmp_path, _drive(0.49 * TRACK_M))
    answer = summary(folder)
    rows = {row["number"]: row for row in answer["lap_details"]}
    assert rows[3]["type"] == "in" and not rows[3]["usable"], rows[3]
    assert answer["best_lap"]["number"] == 2


def test_the_live_lap_list_and_the_second_screen_never_call_it_timed(tmp_path):
    _folder, tracker = _record(tmp_path, _drive(0.49 * TRACK_M))
    types = {entry["n"]: entry["type"] for entry in tracker.crossings}
    assert types[2] == "timed" and types[3] == "in", tracker.crossings
    state = {"recording": True, "connected": True, "live": tracker.snapshot()}
    payload = second_screen.live_payload(state, ideal=None, ideal_note="", build_s=None)
    assert payload["best"]["n"] == 2, payload
    timed = [entry["n"] for entry in tracker.crossings if entry["type"] == "timed"]
    assert 3 not in timed, tracker.crossings


@pytest.mark.parametrize("fraction", [0.2, 0.45, 0.83, 0.94])
def test_every_place_short_of_the_line_is_short(tmp_path, fraction):
    """The rig's part laps ended between 0.012 and 0.874 of the lap (38 of them, 2026-11-29 to
    2026-12-18), and a lap that got as far as 94 % is short too. Here the box is at 297.6 m of a
    4,000 m track, and the splitter cuts only where the distance more than halves
    (`laps.split.WRAP_FRACTION`), so the lowest place tried is 800 m; the rig's 0.012 lap went from
    299 m to 3 m."""
    folder, _tracker = _record(tmp_path, _drive(fraction * TRACK_M))
    laps = {lap["number"]: lap for lap in read_json(folder / "session.json")["laps"]}
    assert laps[3]["type"] == "in", (fraction, laps[3])


def test_a_lap_that_reached_the_line_stays_timed(tmp_path):
    folder, tracker = _record(tmp_path, _drive(0.49 * TRACK_M))
    laps = {lap["number"]: lap for lap in read_json(folder / "session.json")["laps"]}
    assert [laps[n]["type"] for n in sorted(laps)][:2] == ["out", "timed"]
    assert [entry["type"] for entry in tracker.crossings][:2] == ["out", "timed"]


def test_short_only_for_a_jump_back_from_before_the_line():
    def short(before, after, length=TRACK_M):
        return ends_short_of_line({"lap_dist_m": before}, {"lap_dist_m": after}, length)

    assert short(0.49 * TRACK_M, PIT_BOX_M)
    assert short(0.94 * TRACK_M, 3.0)
    assert not short(0.95 * TRACK_M, 3.0), "95 % of the lap is a whole lap (`complete_fraction`)"
    assert not short(TRACK_M - 2.0, 1.0), "the line"
    assert not short(FINISH_M, FINISH_M + 3.0), "a finish that is not the start: the car drives on"
    assert short(0.5 * FINISH_M, PIT_BOX_M, FINISH_M), "measured against the layout's own lap"
    assert not short(None, PIT_BOX_M) and not short(1000.0, None), "nothing to compare"
    assert not short(float("nan"), PIT_BOX_M) and not short("", PIT_BOX_M)
    assert not short(1000.0, PIT_BOX_M, 0.0) and not short(1000.0, PIT_BOX_M, None), \
        "no length: no claim"


def test_the_recorder_asks_with_the_layouts_lap_then_the_tracks(tmp_path):
    recorder = Recorder(tmp_path, _meta_24h(), {"channels": {}}, stream=False, frame_writes=False)
    recorder.worker_enabled = False
    try:
        short = recorder._ends_short_of_line
        assert short({"lap_dist_m": 0.9 * TRACK_M}, {"lap_dist_m": PIT_BOX_M})
        recorder.meta.lap_length_m = 0.9 * TRACK_M
        assert not short({"lap_dist_m": 0.9 * TRACK_M}, {"lap_dist_m": PIT_BOX_M})
        recorder.meta.lap_length_m = 0.0
        recorder.meta.track_length_m = 0.0
        recorder._rule.observed_length_m = 0.0
        assert not short({"lap_dist_m": 1000.0}, {"lap_dist_m": PIT_BOX_M}), "no length: no claim"
    finally:
        recorder.close()


def test_a_killed_drive_keeps_the_in_lap_when_it_is_repaired(tmp_path):
    """The start-up repair rebuilds the lap list from the lap files: the same answer as at the line."""
    from ingest.recover import recover_records

    folder, _tracker = _record(tmp_path, _drive(0.49 * TRACK_M))
    expected = [lap["type"] for lap in read_json(folder / "session.json")["laps"]]
    path = folder / "session.json"
    payload = read_json(path)
    payload["laps"][2]["type"] = "timed"            # as a build without the rule wrote it
    path.write_text(json.dumps(payload), encoding="utf-8")
    recover_records(folder)
    after = read_json(path)["laps"]
    assert after[2]["type"] == "in", after[2]
    assert [lap["type"] for lap in after][:3] == expected[:3]


def test_a_killed_drive_with_a_deleted_lap_compares_nothing_across_the_gap(tmp_path):
    from core import manage
    from ingest.recover import recover_records

    folder, _tracker = _record(tmp_path, _drive(0.49 * TRACK_M))
    manage.delete_laps(folder, [4])                 # the lap after the short one is gone
    path = folder / "session.json"
    payload = read_json(path)
    payload["laps"][2]["type"] = "timed"
    path.write_text(json.dumps(payload), encoding="utf-8")
    recover_records(folder)
    laps = {lap["number"]: lap for lap in read_json(path)["laps"]}
    assert laps[3]["type"] == "timed", "no next lap to say where the car went: nothing is claimed"


def test_a_drive_rebuilt_from_its_raw_stream_says_the_same(tmp_path):
    """`write_laps_from_rows`: the repair of a drive recorded before G55, and the replay check."""
    from ingest.recorder import write_laps_from_rows

    rows = [{"t_s": frame.t_s, "lap": frame.lap, **frame.values}
            for frame in _drive(0.49 * TRACK_M)]
    columns = ["t_s", "lap"] + [name for name in rows[0] if name not in ("t_s", "lap")]
    summaries = write_laps_from_rows(tmp_path, columns, rows, TRACK_M)
    types = {summary.number: summary.type for summary in summaries}
    assert types[2] == "timed" and types[3] == "in", types


def test_a_tourist_drive_keeps_its_laps_and_links(tmp_path):
    """The layout whose finish is not its start: the finish closes a lap without a jump back."""
    folder, tracker = _record(tmp_path, _frames(), meta=_meta())
    payload = read_json(folder / "session.json")
    assert [lap["type"] for lap in payload["laps"]] == ["out", "timed", "link", "timed", "link"]
    assert [entry["type"] for entry in tracker.crossings] == ["out", "timed", "link", "timed"]


def test_a_tourist_lap_put_back_in_the_box_half_way_is_an_in_lap(tmp_path):
    def frames():
        made = list(_frames(laps=((50.0, 1), (52.0, 1))))
        # the second timed lap stops half way to the finish and the car goes back to the box
        half = 0.5 * FINISH_M
        cut = [index for index in range(1, len(made))
               if made[index - 1].values["lap_dist_m"] < half <= made[index].values["lap_dist_m"]
               < FINISH_M][1]
        clock = made[cut - 1].t_s
        for frame in made[:cut]:
            yield frame
        for step in range(int(3 * HZ)):
            yield Frame(t_s=clock + 10.0 + step / HZ, lap=3, values={
                "lap_dist_m": PIT_BOX_M, "speed_kmh": 0.0, "lap_valid": 0, "throttle": 0.0,
                "brake": 0.0, "gear": 0, "x_m": PIT_BOX_M, "z_m": 0.0})

    folder, _tracker = _record(tmp_path, frames(), meta=_meta())
    laps = read_json(folder / "session.json")["laps"]
    assert [lap["type"] for lap in laps][:3] == ["out", "timed", "link"]
    assert laps[3]["type"] == "in", laps[3]
