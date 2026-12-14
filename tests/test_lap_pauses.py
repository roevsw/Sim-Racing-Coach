"""A pause is time the car did not move (§4 A2), and the one thing that puts a lap time in the
folder out of step with the game's own timer (§6, §15 C1).

Measured on the 2026-11-29 Nordschleife recording (60 807 rows, 47 gaps over 0.5 s): 43 of those gaps
are dropouts — the covered distance equals the reported speed times the elapsed time — and one, of
16.525 s inside lap 2, is a pause: the car stood at 66.9 km/h and moved 2.5 m.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from core.contract import Frame, SessionMeta
from core.session import read_json
from ingest.recorder import Recorder
from ingest.synthetic import SyntheticTrack as _Track
from ingest.synthetic import simulate as _simulate
from laps.split import paused_seconds, split_laps


def _row(t: float, dist: float | None, speed: float | None, lap: int = 1) -> dict:
    return {"t_s": t, "lap": lap, "lap_dist_m": dist, "speed_kmh": speed, "lap_valid": 1}


def _meta(length: float) -> SessionMeta:
    return SessionMeta(track="Pause Ring", layout="GP", car="C", car_class="K",
                       date_utc="2026-01-01T00:00:00Z", game="AMS2", source="synthetic",
                       sample_hz=60.0, track_length_m=length)


def _record(folder: Path, rows: list[dict], meta: SessionMeta):
    recorder = Recorder(folder, meta, {"channels": {}})
    for row in rows:
        recorder.add(Frame(t_s=row["t_s"], lap=row.get("lap"),
                           values={k: v for k, v in row.items() if k not in ("t_s", "lap")}))
    return recorder.close()


def _paused_rows(track: _Track, *, laps: int = 2, at: int = 2000, seconds: float = 5.0) -> list[dict]:
    """The synthetic session with one pause: the clock runs from row `at`, the car does not."""
    out: list[dict] = []
    for index, row in enumerate(_simulate(track, laps=laps)):
        row = dict(row)
        if index >= at:
            row["t_s"] = row["t_s"] + seconds
        out.append(row)
    return out


def test_a_pause_the_recorder_flagged_is_subtracted_even_at_zero_speed() -> None:
    """F2: a pause taken standing still (the grid, the pit box) has no ratio to see.

    `paused_frames` is §16 N2 evidence: between two rows, every frame read and dropped as paused.
    A positive count *is* the game saying the gap was paused, so the ratio is not consulted.
    """
    rows = [{**_row(0.0, 10.0, 0.0), "paused_frames": None},
            {**_row(5.0, 10.0, 0.0), "paused_frames": 120},
            {**_row(5.02, 10.4, 3.0), "paused_frames": 0}]
    assert paused_seconds(rows) == pytest.approx(5.0, abs=0.01)


def test_a_row_without_evidence_still_uses_the_ratio() -> None:
    """An older recording has no `paused_frames` column; unknown is not a pause."""
    rows = [_row(0.0, 100.0, 100.0), _row(0.02, 100.6, 100.0),
            _row(16.54, 102.1, 100.0), _row(16.56, 102.6, 100.0)]
    assert all(row.get("paused_frames") is None for row in rows)
    assert paused_seconds(rows) == pytest.approx(16.52, abs=0.01)


def test_the_check_report_does_not_subtract_the_pause_twice(tmp_path: Path, capsys) -> None:
    """C1's pause line: the wall clock is the sum, not the driven time minus the pause again.

    Measured on the 2026-11-29 lap 2 it printed `494.573 = 477.787 + 16.786`; the truth is
    `511.360 = 494.573 + 16.786`. The rescued number is the one that has to look like a sum.
    """
    import re

    from ingest.check import main as check_main

    track = _Track("Pause Ring", "GP", 4_300.0, 4, corners=10, corner_radius_m=14.0)
    rows = _paused_rows(track, laps=2, at=2000, seconds=5.0)
    folder = _record(tmp_path / "sessions", rows, _meta(track.length_m))
    assert check_main([str(folder.root)]) == 0
    line = next(line for line in capsys.readouterr().out.splitlines() if "wall" in line)
    match = re.search(r"([0-9.]+) s of wall clock = ([0-9.]+) s driven \+ ([0-9.]+) s paused", line)
    assert match, line
    wall, driven, paused = (float(value) for value in match.groups())
    assert paused == pytest.approx(5.0, abs=0.3)
    assert wall == pytest.approx(driven + paused, abs=0.002), line
    assert wall > driven


def test_the_module_defines_paused_seconds_once() -> None:
    """F1: a second definition silently shadowed the first and killed its `game_state` branch."""
    from core.session import project_root

    source = (project_root() / "laps" / "split.py").read_text(encoding="utf-8")
    assert source.count("def paused_seconds(") == 1, "two definitions: the first is dead code"


def test_a_row_that_carries_the_games_own_paused_state_is_a_pause() -> None:
    """A recording made before v0.1.19 still holds paused rows, marked `game_state` 3."""
    rows = [{**_row(0.0, 10.0, 0.0), "game_state": 2},
            {**_row(9.0, 10.0, 0.0), "game_state": 3}]
    assert paused_seconds(rows) == pytest.approx(9.0, abs=0.01)


# ------------------------------------------------------------------ telling a pause from a dropout
def test_a_pause_is_the_time_the_car_did_not_move() -> None:
    rows = [_row(0.0, 100.0, 100.0), _row(0.02, 100.6, 100.0),
            _row(16.54, 102.1, 100.0), _row(16.56, 102.6, 100.0)]
    # 100 km/h for 16.52 s is 459 m; the car covered 1.5 m, so the clock ran while the game was paused
    assert paused_seconds(rows) == pytest.approx(16.52, abs=0.01)


def test_a_reader_dropout_covers_the_distance_its_speed_implies() -> None:
    """43 of the 47 gaps over 0.5 s in the rig's recording are this: real driving time."""
    rows = [_row(0.0, 22_422.0, 272.2), _row(1.26, 22_517.3, 275.0)]   # 95.3 m in 1.26 s = 272 km/h
    assert paused_seconds(rows) == 0.0


def test_an_accelerating_car_is_not_a_pause() -> None:
    rows = [_row(0.0, 0.0, 25.0), _row(0.53, 2.8, 60.0)]   # covered more than its slower end implies
    assert paused_seconds(rows) == 0.0


def test_a_straddled_crossing_is_not_a_pause() -> None:
    rows = [_row(0.0, 25_370.0, 90.0), _row(1.0, 5.0, 90.0)]   # 24.5 m across the line in 1 s
    assert paused_seconds(rows, track_length_m=25_389.5) == 0.0


def test_a_missing_speed_is_never_a_pause() -> None:
    rows = [_row(0.0, 100.0, None), _row(9.0, 101.0, 100.0)]
    assert paused_seconds(rows) == 0.0


def test_a_reversing_car_is_not_a_pause() -> None:
    rows = [_row(0.0, 500.0, 10.0), _row(1.0, 495.0, 10.0)]
    assert paused_seconds(rows) == 0.0


def test_a_standstill_with_no_speed_reads_as_unknown_not_as_a_pause() -> None:
    """§13 D1: a pause and a car parked with the game running cannot be told apart, so neither is one."""
    rows = [_row(0.0, 871.9, 0.0), _row(8.9, 872.1, 0.0)]
    assert paused_seconds(rows) == 0.0


# ------------------------------------------------------------------ the report the driver sends back
def test_the_check_report_names_the_lap_with_a_pause(tmp_path: Path, capsys) -> None:
    from ingest.check import main as check_main

    track = _Track("Pause Ring", "GP", 4_300.0, 3, corners=10, corner_radius_m=25.0)
    folder = _record(tmp_path / "sessions", _paused_rows(track), _meta(4_300.0))
    check_main([str(folder.root)])
    out = capsys.readouterr().out
    assert "s paused" in out, out
    assert "driven" in out


def test_a_session_without_a_pause_reports_no_pause(tmp_path: Path, capsys) -> None:
    from ingest.check import main as check_main

    track = _Track("Pause Ring", "GP", 4_300.0, 3, corners=10, corner_radius_m=25.0)
    folder = _record(tmp_path / "sessions", _paused_rows(track, seconds=0.0), _meta(4_300.0))
    check_main([str(folder.root)])
    assert "s paused" not in capsys.readouterr().out


# ------------------------------------------------------------------ the length a crossing measures
def test_a_session_killed_before_its_first_crossing_is_an_in_lap(tmp_path: Path) -> None:
    """A session that opened while the game was paused has `track_length_m` 0.0 (measured on the rig:
    0.0 after 25 minutes). Killed at 40 % of its first lap, the furthest distance seen is 0.40 L, and
    0.40 L >= 0.95 x 0.40 L used to call the fragment a completed timed lap."""
    track = _Track("Kill Ring", "GP", 4_300.0, 3, corners=10, corner_radius_m=25.0)
    rows = [row for row in _simulate(track, laps=1) if row["lap_dist_m"] < 0.4 * 4_300.0]
    folder = _record(tmp_path / "sessions", rows, _meta(0.0))
    laps = read_json(folder.root / "session.json")["laps"]
    assert laps[-1]["type"] == "in"
    assert split_laps(rows, 0.0)[-1].type == "in"
    # ...and the length the file records is still the furthest distance, so nothing else moves
    assert read_json(folder.root / "session.json")["track_length_m"] == 0.0


def test_recover_agrees_with_the_recorder_on_a_killed_out_lap(tmp_path: Path) -> None:
    from ingest.recover import recover

    track = _Track("Kill Ring", "GP", 4_300.0, 3, corners=10, corner_radius_m=25.0)
    rows = [row for row in _simulate(track, laps=1) if row["lap_dist_m"] < 0.4 * 4_300.0]
    folder = _record(tmp_path / "sessions", rows, _meta(0.0))
    recorded = read_json(folder.root / "session.json")["laps"]
    recover(folder.root)
    recovered = read_json(folder.root / "session.json")["laps"]
    assert [(l["number"], l["type"], l["time_s"]) for l in recovered] == \
           [(l["number"], l["type"], l["time_s"]) for l in recorded]
    assert recovered[-1]["type"] == "in"


def test_a_known_length_still_decides_completion() -> None:
    rows = [_row(0.0, 10.0, 90.0), _row(30.0, 2_000.0, 90.0), _row(60.0, 4_000.0, 90.0)]
    assert split_laps(rows, 4_300.0)[-1].type == "in"      # 93 % of a known lap: not completed
    rows[-1] = _row(60.0, 4_150.0, 90.0)
    assert split_laps(rows, 4_300.0)[-1].type == "timed"   # 96.5 %, the crossing was seen
