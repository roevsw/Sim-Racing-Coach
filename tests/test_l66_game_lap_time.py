"""LOCAL FIX L66 (rig 2026-12-11): the game's own lap time is saved beside each lap's recorded time.

The recorder's `time_s` is the clock of a lap's last row minus its first. AMS2 also publishes its own
time for the lap that last finished (`mLastLapTime`), and the native window now reads it. These tests
pin the three things that must hold: the game's time lands on the lap it belongs to whether the game
publishes it just after or just before the row the lap is cut at; `time_s` is not touched by it; and a
source that publishes none writes no key at all, so every folder recorded before this is as it was.
"""

from __future__ import annotations

import json
from pathlib import Path

from core.contract import CANONICAL_COLUMNS, Frame, SessionMeta
from ingest.ams2 import shm
from ingest.recorder import GAME_LAP_WINDOW_S, Recorder
from ingest.synthetic import G, SyntheticTrack, simulate

TRACK = SyntheticTrack("Ringside", "GP", 1_400.0, 1, corners=8, corner_radius_m=25.0)


def _record(base: Path, game_times: dict[int, tuple[float, int]] | None) -> dict:
    """Three laps through the app's own recorder; `game_times[lap] = (seconds, rows after the cut)`.

    A negative row count publishes the time *before* the cut, as a game may. `None` is a source that
    has no such field (its evidence carries no `game_last_lap_s` key).
    """
    rows = simulate(TRACK, laps=3, hz=20.0)
    meta = SessionMeta(track=TRACK.name, layout=TRACK.layout, car="F-HIT G1", car_class="F-HIT",
                       date_utc="2026-02-02T09:00:00Z", game="AMS2", source="native", sample_hz=20.0,
                       track_length_m=TRACK.length_m)
    channels = {"game": "AMS2", "source": "native", "sample_hz": 20.0, "distance_source": "synthetic",
                "channels": {name: True for name in CANONICAL_COLUMNS[1:]},
                "wheel_rps_unit": "rev_per_s_synthetic", "gravity_m_s2": G,
                "steering_sign_applied": 1, "note": "synthetic fixture"}
    first_row_of = {}
    for index, row in enumerate(rows):
        first_row_of.setdefault(int(row["lap"]), index)
    publish_at: dict[int, float] = {}
    for lap, (seconds, offset) in (game_times or {}).items():
        publish_at[first_row_of[lap + 1] + offset] = seconds          # the cut is the next lap's first row
    recorder = Recorder(Path(base), meta, channels)
    current = None
    for index, row in enumerate(rows):
        if index in publish_at:
            current = publish_at[index]
        evidence = None
        if game_times is not None:
            evidence = {"seq": 2 * index, "seq_delta": 1, "paused_frames": 0, "game_state": 2,
                        "game_last_lap_s": current}
        recorder.add(Frame(t_s=row["t_s"], values={key: value for key, value in row.items()
                                                   if key not in ("t_s", "lap")}, lap=row["lap"]),
                     evidence=evidence)
    root = recorder.close().root
    return json.loads((root / "session.json").read_text(encoding="utf-8"))


def test_the_game_s_time_lands_on_the_lap_it_belongs_to(tmp_path):
    session = _record(tmp_path, {1: (41.512, 2), 2: (32.268, -1)})
    laps = {lap["number"]: lap for lap in session["laps"]}
    assert laps[1]["game_lap_time_s"] == 41.512, "published two rows after the cut"
    assert laps[2]["game_lap_time_s"] == 32.268, "published one row before the cut"
    assert "game_lap_time_s" not in laps[3], "the last lap never finished in the game: no key"


def test_the_recorded_time_is_not_touched_and_a_source_without_one_writes_no_key(tmp_path):
    with_game = _record(tmp_path / "a", {1: (41.512, 2), 2: (32.268, 1)})
    without = _record(tmp_path / "b", None)
    assert [lap["time_s"] for lap in with_game["laps"]] == [lap["time_s"] for lap in without["laps"]]
    assert all("game_lap_time_s" not in lap for lap in without["laps"])
    stripped = [{key: value for key, value in lap.items() if key != "game_lap_time_s"}
                for lap in with_game["laps"]]
    plain = [dict(lap) for lap in without["laps"]]
    for lap in stripped + plain:
        lap.pop("ended_utc", None)                    # the wall clock of two runs
    assert stripped == plain, "the game's time is one extra key and nothing else"


def test_a_time_published_far_from_any_cut_belongs_to_no_lap(tmp_path):
    rows_late = int((GAME_LAP_WINDOW_S + 2.0) * 20.0)
    session = _record(tmp_path, {1: (41.512, rows_late)})
    assert all("game_lap_time_s" not in lap for lap in session["laps"]), session["laps"]


def test_the_reader_takes_the_game_s_field_and_nothing_for_no_lap():
    assert shm.FIELDS["mLastLapTime"] == (6720, "<f", 4)
    assert shm._last_lap_time(-1.0) is None and shm._last_lap_time(0.0) is None
    assert shm._last_lap_time(float("nan")) is None
    assert shm._last_lap_time(466.656005859375) == 466.656005859375
