"""The Progress table's best laps, and the overlay's gap against a lap with a pause in it.

Both were found on 2026-12-15 while the Nordschleife tourist layout was being corrected. The table named
196.168 s as the best Nordschleife lap and put the 25.4 km and the 20.8 km layouts in one column; the gap
read -15.3 s at the finish against a reference lap that held a 15 s pause and was 0.2 s slower.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from analysis import series
from core import overlay_feed, serve_tabs
from core.contract import Frame, SessionMeta
from core.session import read_json, summary
from ingest.recorder import Recorder
from laps import facts
from laps.columns import load_record

TRACK_M, HZ = 4_000.0, 20.0


@pytest.fixture(autouse=True)
def _own_store(tmp_path):
    facts.set_directory(tmp_path / "store")
    serve_tabs._SERIES_CACHE.clear()
    yield
    facts.set_directory(None)
    serve_tabs._SERIES_CACHE.clear()


def _drive(base: Path, speeds, *, layout="GP", day=1, pause=None, stops_at=TRACK_M) -> Path:
    """An out-lap, then one timed lap per speed (m/s). `pause` is `(lap, metres, seconds)`."""
    meta = SessionMeta(track="Ring", layout=layout, car="C", car_class="K",
                       date_utc=f"2026-01-{day:02d}T10:00:00Z", game="AMS2", source="native_ams2",
                       sample_hz=HZ, track_length_m=TRACK_M)
    recorder = Recorder(base, meta, {"channels": {}}, stream=False, frame_writes=False)
    recorder.worker_enabled = False
    clock, paused = 0.0, 0
    for lap, speed in enumerate([40.0, *speeds]):
        at = 3_500.0 if lap == 0 else 1.0
        while at < (stops_at if lap == len(speeds) else TRACK_M):
            if pause and paused == 0 and lap == pause[0] and at >= pause[1]:
                clock, paused = clock + pause[2], 40
            recorder.add(Frame(t_s=clock, lap=lap + 1, values={
                "lap_dist_m": at, "speed_kmh": speed * 3.6, "lap_valid": 1, "throttle": 1.0, "brake": 0.0,
                "gear": 5, "x_m": at, "z_m": 0.0}),
                evidence={"seq": 0, "seq_delta": 1, "paused_frames": paused if paused == 40 else 0,
                          "game_state": 2, "game_last_lap_s": None})
            if paused == 40:
                paused = 41
            clock += 1.0 / HZ
            at += speed / HZ
    return Path(recorder.close().root)


# ------------------------------------------------------------------------------------ the Progress table
def test_the_table_holds_one_layout(tmp_path):
    long_way = _drive(tmp_path, [50.0, 52.0], layout="GP", day=1)
    short = _drive(tmp_path, [80.0, 82.0], layout="Short", day=2)
    for folder in (long_way, short):
        table = series.progress_series(folder)
        assert table.x["values"] == [folder.name]
        assert table.meta["layout"] == read_json(folder / "session.json")["layout"]


def test_a_piece_of_a_lap_is_never_the_best(tmp_path):
    """`session.json` may call it `timed, valid`; History does not show it as a lap, so neither does this."""
    whole = _drive(tmp_path, [50.0, 52.0], day=1)
    piece = _drive(tmp_path, [60.0], day=2, stops_at=2_000.0)
    path = piece / "session.json"
    payload = read_json(path)
    payload["laps"][-1].update(type="timed", valid=True)
    payload["laps"][-1].pop("reason", None)
    path.write_text(json.dumps(payload), encoding="utf-8")
    table = series.progress_series(whole)
    assert table.x["values"] == [whole.name]
    assert table.series[0]["values"] == pytest.approx([summary(whole)["best_lap_s"]], abs=1e-3)
    assert piece.name in " ".join(table.notes)


def test_every_best_is_the_one_history_shows(tmp_path):
    folders = [_drive(tmp_path, speeds, day=day) for day, speeds in
               ((1, [50.0, 49.0]), (2, [51.0, 53.0]), (3, [48.0, 52.0]))]
    table = series.progress_series(folders[0])
    assert table.series[0]["values"] == pytest.approx([summary(f)["best_lap_s"] for f in folders], abs=1e-3)


def test_a_link_is_not_counted_as_a_lap_driven(tmp_path):
    folder = _drive(tmp_path, [50.0, 52.0])
    path = folder / "session.json"
    payload = read_json(path)
    payload["laps"][0].update(type="link", valid=False, reason="link")
    path.write_text(json.dumps(payload), encoding="utf-8")
    answer = summary(folder)
    links = sum(1 for row in answer["lap_details"] if row["type"] == "link")
    table = series.progress_series(folder)
    assert table.series[1]["values"] == [len(answer["lap_details"]) - links]


def test_a_new_drive_is_in_the_table_at_the_next_visit(tmp_path):
    first = _drive(tmp_path, [50.0, 52.0], day=1)
    assert len(serve_tabs._series_cached(str(first), "progress")["x"]["values"]) == 1
    _drive(tmp_path, [50.0, 53.0], day=2)
    assert len(serve_tabs._series_cached(str(first), "progress")["x"]["values"]) == 2


def test_a_table_with_a_drive_still_being_worked_out_is_not_kept(tmp_path, monkeypatch):
    folder = _drive(tmp_path, [50.0, 52.0])
    real = series.summary
    monkeypatch.setattr(series, "summary", lambda path: {**real(path), "updating": True})
    assert serve_tabs._series_cached(str(folder), "progress")["meta"]["updating"] == 1
    monkeypatch.setattr(series, "summary", real)
    assert serve_tabs._series_cached(str(folder), "progress")["meta"]["updating"] == 0


# ------------------------------------------------------------------------------- the paused reference lap
def _curve(folder: Path, number: int) -> overlay_feed.Curve:
    return overlay_feed.Curve.from_store(folder / "laps" / f"lap_{number:03d}.colz", number)


def test_the_reference_clock_has_no_pause_in_it(tmp_path):
    folder = _drive(tmp_path, [50.0, 52.0], pause=(1, 2_000.0, 15.0))
    clock = load_record(folder / "laps" / "lap_002.colz").float_array("t_s")
    assert float(clock[-1] - clock[0]) == pytest.approx(95.0, abs=0.2), "the rows' clock ran on"
    curve = _curve(folder, 2)
    assert curve.time_s == pytest.approx(80.0, abs=0.2)
    assert curve.time_at(1_900.0) == pytest.approx(38.0, abs=0.2), "before the pause nothing moved"
    assert curve.time_at(2_100.0) == pytest.approx(42.0, abs=0.2)
    assert curve.time_at(3_900.0) == pytest.approx(78.0, abs=0.2)


def test_the_gap_against_a_paused_lap_is_the_driven_one(tmp_path):
    paused, plain = (_drive(tmp_path / name, [50.0], pause=pause) for name, pause in
                     (("a", (1, 2_000.0, 15.0)), ("b", None)))
    live = {"lap": 3, "lap_dist_m": 3_900.0, "lap_time_s": 79.0, "link": False}
    gaps = []
    for folder in (paused, plain):
        plan = overlay_feed._build_plan(folder, settings={"reference": "drive_best"})
        gaps.append(overlay_feed.build_snapshot({"recording": True, "connected": True, "live": live},
                                                plan)["reference"]["delta_s"])
    assert gaps[0] == pytest.approx(gaps[1], abs=0.1) and gaps[0] == pytest.approx(1.0, abs=0.2)


def test_a_lap_without_a_pause_keeps_its_recorded_clock(tmp_path):
    folder = _drive(tmp_path, [50.0, 52.0])
    store = load_record(folder / "laps" / "lap_003.colz")
    curve = _curve(folder, 3)
    assert list(curve.times) == pytest.approx([float(value) for value in store.float_array("t_s")], abs=0)


def test_a_pause_while_the_car_stands_is_taken_out_too(tmp_path, monkeypatch):
    """The row that says `paused` is one the curve leaves out: the car had not moved since the last."""
    class Store:
        rows = 6
        columns = {"t_s": [0.0, 1.0, 2.0, 102.0, 103.0, 104.0],
                   "lap_dist_m": [0.0, 100.0, 115.0, 115.0, 115.1, 150.0],
                   "speed_kmh": [360.0, 200.0, 0.0, 0.0, 1.0, 100.0],
                   "paused_frames": [0, 0, 0, 40, 0, 0]}

        def has(self, name):
            return name in self.columns

        def values(self, name):
            return self.columns[name]

    assert overlay_feed._paused_before(Store(), [0, 1, 2, 4, 5]) == [0.0, 0.0, 0.0, 100.0, 100.0]


def test_a_leftover_row_after_the_line_does_not_empty_the_curve(tmp_path):
    """Two SimHub laps of the rig begin 0.1 m, 25 389.5 m, 3.8 m: the curve was 2 points and 0.02 s."""
    recorder = Recorder(tmp_path, SessionMeta(
        track="Ring", layout="GP", car="C", car_class="K", date_utc="2026-01-01T10:00:00Z", game="AMS2",
        source="simhub", sample_hz=HZ, track_length_m=TRACK_M), {"channels": {}}, stream=False,
        frame_writes=False)
    recorder.worker_enabled = False
    places = [3_500.0 + step * 2.5 for step in range(200)]               # the out-lap, to 3 997.5 m
    places += [TRACK_M - 0.5 if step == 1 else 0.1 + step * 2.5 for step in range(1_590)]
    for index, at in enumerate(places):
        recorder.add(Frame(t_s=index / HZ, lap=1, values={"lap_dist_m": at, "speed_kmh": 180.0,
                                                          "lap_valid": 1}))
    folder = Path(recorder.close().root)
    first = load_record(folder / "laps" / "lap_002.colz").float_array("lap_dist_m")[:3]
    assert list(first) == pytest.approx([0.1, TRACK_M - 0.5, 5.1]), "the lap this is about"
    curve = _curve(folder, 2)
    assert len(curve) > 1_500
    assert curve.time_at(2_000.0) == pytest.approx(40.0, abs=0.1)
