"""LOCAL FIX L67 (rig 2026-12-11, the driver's decision): the game's own lap time is the lap time.

Where the native window read the game's time for a lap and it agrees with the recorder's own
measurement within `GAME_LAP_AGREE_S`, `time_s` — the number every page, best lap and comparison
reads — is the game's, and the recorder's measurement is kept as `app_time_s`. A lap the game gave no
time for, or one whose two times disagree by more, keeps the recorder's measurement and is named; a
drive with no game time at all is written exactly as before; and the Report says which laps show
which kind of number, and says nothing on a drive that has none of the game's.
"""

from __future__ import annotations

import json
from pathlib import Path

from core import serve
from ingest.recorder import GAME_LAP_AGREE_S
from tests.test_l66_game_lap_time import _record


def _own_times(base: Path) -> dict[int, float]:
    return {lap["number"]: lap["time_s"] for lap in _record(base, None)["laps"]}


def test_a_game_time_that_agrees_becomes_the_lap_time_and_the_measurement_is_kept(tmp_path):
    own = _own_times(tmp_path / "plain")
    game = {1: round(own[1] + 0.033, 3), 2: round(own[2] - 0.006, 3)}
    session = _record(tmp_path / "game", {1: (game[1], 2), 2: (game[2], -1)})
    laps = {lap["number"]: lap for lap in session["laps"]}
    for number in (1, 2):
        assert laps[number]["time_s"] == game[number]
        assert laps[number]["game_lap_time_s"] == game[number]
        assert laps[number]["app_time_s"] == own[number], "the recorder's measurement is not lost"
    assert laps[3]["time_s"] == own[3] and "app_time_s" not in laps[3], "no game time: as before"
    assert session["recorder_stats"]["game_lap_times"] == {"used": [1, 2], "kept_apart": [],
                                                          "unplaced": 0}


def test_a_game_time_that_disagrees_is_written_beside_the_lap_and_the_lap_is_named(tmp_path):
    own = _own_times(tmp_path / "plain")
    far = round(own[1] + GAME_LAP_AGREE_S + 0.2, 3)
    session = _record(tmp_path / "game", {1: (far, 2)})
    lap = session["laps"][0]
    assert lap["time_s"] == own[1] and "app_time_s" not in lap
    assert lap["game_lap_time_s"] == far
    assert session["recorder_stats"]["game_lap_times"]["kept_apart"] == [1]


def test_a_drive_with_no_game_time_is_written_as_before(tmp_path):
    session = _record(tmp_path, None)
    assert "game_lap_times" not in session["recorder_stats"]
    assert all("app_time_s" not in lap and "game_lap_time_s" not in lap for lap in session["laps"])


def _folder(tmp_path: Path, laps: list[dict]) -> Path:
    folder = tmp_path / "drive"
    folder.mkdir(parents=True)
    (folder / "session.json").write_text(json.dumps({"laps": laps}), encoding="utf-8")
    return folder


def test_the_report_says_which_laps_show_which_time(tmp_path):
    folder = _folder(tmp_path, [
        {"number": 1, "time_s": 462.643},
        {"number": 2, "time_s": 454.564, "game_lap_time_s": 454.564, "app_time_s": 454.531},
        {"number": 3, "time_s": 457.447, "game_lap_time_s": 458.4},
    ])
    line = serve._lap_time_source_line(folder)
    assert "lap 2: the game&rsquo;s own time" in line
    assert "lap 3: the app&rsquo;s measurement (the game said lap 3 458.400 s)" in line
    assert "lap 1: the app&rsquo;s measurement (the game gave none)" in line


def test_the_report_says_nothing_on_a_drive_without_the_game_s_time(tmp_path):
    folder = _folder(tmp_path, [{"number": 1, "time_s": 90.1}, {"number": 2, "time_s": 89.7}])
    assert serve._lap_time_source_line(folder) == ""
    assert serve._lap_time_source_line(tmp_path / "missing") == ""
