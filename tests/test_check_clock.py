"""C9: the clock, over the **whole** lap — the measurement the rig step asked for wrongly.

Rig 2026-12-05, the release after v0.3.25: the driver reported a 2–3 s freeze at every lap line, and the
rig step written for it looked at "the biggest clock step in a lap's **first 10 s**". The stall had
moved to 11–12 s into the lap, so the measurement found nothing while the freeze was in every lap — and
the rig found it only by measuring the whole lap itself. So the check now does what the rig had to do:
every step in `t_s` over half a second, anywhere in the lap, with the two facts that tell a fault from a
pause — how far the car moved, and how fast it was going before.

The three shapes that matter, all measured on real rows:

* **a frozen game** — 3 s of clock, 3 m of road, 270 km/h before. The rig's v0.3.24/v0.3.25 freeze.
* **a pause** — the same shape, but the first row after the gap carries `paused_frames`, because the
  service wrote no row while the game was paused and the source's frame counter says so.
* **a slow car standing still** — a pit stop, a spin: a gap with no movement is not a stall when the car
  was already crawling, and the sentence must not call it one.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ingest.check import clock_steps_detail, main


def _row(t: float, distance: float, speed: float, *, lap: int = 1, paused: int | None = None,
         state: int | None = None) -> dict:
    row = {"t_s": t, "lap_dist_m": distance, "speed_kmh": speed, "lap": lap}
    if paused is not None:
        row["paused_frames"] = paused
    if state is not None:
        row["game_state"] = state
    return row


def _straight(t0: float, distance0: float, speed_kmh: float, seconds: float, hz: float,
              *, lap: int = 1) -> list[dict]:
    """A car at a constant speed, sampled at `hz`, on a stretch of `seconds`."""
    step = 1.0 / hz
    return [_row(t0 + index * step, distance0 + speed_kmh / 3.6 * index * step, speed_kmh, lap=lap)
            for index in range(int(seconds * hz) + 1)]


# ------------------------------------------------------------------------------------------------
# the frozen game: the rig's own numbers
# ------------------------------------------------------------------------------------------------

def test_a_frozen_game_is_named_and_counted() -> None:
    """3 s of clock for 3 m of road at 270 km/h: the rig's freeze, in a lap's middle."""
    rows = _straight(0.0, 0.0, 270.0, 10.0, 37.0)
    rows.append(_row(13.0, rows[-1]["lap_dist_m"] + 3.0, 260.0))      # the stall
    rows.extend(_straight(13.0, rows[-1]["lap_dist_m"], 260.0, 5.0, 37.0))
    steps, stalls = clock_steps_detail(rows)
    assert stalls == 1, steps
    said = [line for line in steps if "stopped" in line]
    assert len(said) == 1, steps
    assert "2.9" in said[0] or "3.0" in said[0], said[0]      # the step, to a tenth
    assert "270 km/h" in said[0], said[0]
    assert "3.0 m" in said[0] or "3.1 m" in said[0], said[0]


def test_a_pause_is_not_a_stall() -> None:
    """The same gap, with the game's own paused-frame count on the row after it."""
    rows = _straight(0.0, 0.0, 250.0, 8.0, 37.0)
    rows.append(_row(11.0, rows[-1]["lap_dist_m"], 250.0, paused=37 * 3))
    steps, stalls = clock_steps_detail(rows)
    assert stalls == 0, steps
    assert any("paused" in line for line in steps), steps


def test_a_car_standing_still_was_not_stalled() -> None:
    """A pit stop or a spin: a gap at 5 km/h with no movement is a gap, not a fault."""
    rows = [_row(0.0, 100.0, 5.0), _row(4.0, 100.2, 3.0)]
    steps, stalls = clock_steps_detail(rows)
    assert stalls == 0, steps
    assert "0.2 m moved" in steps[0], steps


def test_a_step_across_the_line_does_not_read_as_a_huge_reverse() -> None:
    """The distance wraps at the line; a gap that spans it moved a little, not -20 km."""
    rows = [_row(0.0, 25_389.0, 120.0, lap=2), _row(1.0, 12.0, 120.0, lap=2)]
    steps, stalls = clock_steps_detail(rows)
    assert stalls == 0, steps
    assert "not" not in steps[0].lower() or "moved" in steps[0], steps
    assert "-" not in steps[0].split(":")[1], steps


def test_no_step_over_half_a_second_says_nothing_at_all() -> None:
    rows = _straight(0.0, 0.0, 200.0, 10.0, 37.0)
    steps, stalls = clock_steps_detail(rows)
    assert steps == [] and stalls == 0


# ------------------------------------------------------------------------------------------------
# the printed check: a code of its own, and the steps under it
# ------------------------------------------------------------------------------------------------

def _write_folder(tmp_path: Path, rows: list[dict]) -> Path:
    """A session folder `check` can read: `session.json`, one lap file, and the values it needs."""
    import json

    from core.csvio import format_value
    from core.contract import CANONICAL_COLUMNS

    folder = tmp_path / "2026-12-05_1200_ams2_test-track_formula-test"
    (folder / "laps").mkdir(parents=True)
    columns = list(CANONICAL_COLUMNS)
    lines = [",".join(columns)]
    for index, row in enumerate(rows):
        full = {name: row.get(name) for name in columns}
        full.update({"seq": index, "lap_valid": 1})
        lines.append(",".join(format_value(name, full.get(name)) for name in columns))
    (folder / "laps" / "lap_001.csv").write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))
    (folder / "session.json").write_text(json.dumps({
        "track": "Test Track", "layout": "GP", "car": "Test Car", "car_class": "Test",
        "date_utc": "2026-12-05T12:00:00Z", "game": "AMS2", "source": "native_ams2",
        "sample_hz": 37.0, "track_length_m": 4_000.0, "format_version": 1,
        "laps": [{"number": 1, "time_s": rows[-1]["t_s"], "type": "timed", "valid": True,
                  "sector_times_s": [], "conditions": {"label": "dry"}}],
    }, indent=1), encoding="utf-8")
    (folder / "channels.json").write_text(json.dumps({"channels": {name: True for name in columns}}),
                                         encoding="utf-8")
    return folder


def test_the_printed_check_carries_c9_and_each_step(tmp_path: Path, capsys) -> None:
    rows = _straight(0.0, 0.0, 240.0, 10.0, 37.0)
    rows.append(_row(12.5, rows[-1]["lap_dist_m"] + 4.0, 235.0))
    rows.extend(_straight(12.5, rows[-1]["lap_dist_m"], 235.0, 4.0, 37.0))
    folder = _write_folder(tmp_path, rows)
    assert main([str(folder)]) == 0
    out = capsys.readouterr().out
    assert "\nC9  SUSPECT" in out, out
    assert "1 stall(s)" in out, out
    assert "\ngaps " in out, out
    # a code of its own, and the steps under a different short code: the parsers key on `line[:2]`,
    # so a second `C9` line would be read as the same check twice (`tests/test_simhub.py`)
    codes = [line[:2] for line in out.splitlines() if line and not line.startswith(("=", "Sim "))]
    assert codes.count("C9") == 1, codes
    assert "ga" in codes, codes


def test_a_clean_lap_confirms_and_prints_no_steps(tmp_path: Path, capsys) -> None:
    folder = _write_folder(tmp_path, _straight(0.0, 0.0, 200.0, 12.0, 37.0))
    assert main([str(folder)]) == 0
    out = capsys.readouterr().out
    assert "\nC9  CONFIRM" in out, out
    assert "\ngaps " not in out, out


def test_the_arm_of_the_ab_is_printed_with_the_clock(tmp_path: Path, capsys) -> None:
    """`check.bat` must say which arm a drive was: the rig's A/B is two folders of the same track."""
    import json

    folder = _write_folder(tmp_path, _straight(0.0, 0.0, 200.0, 8.0, 37.0))
    payload = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    payload["recorder_stats"] = {"after_work": "off", "after_work_laps": 4, "after_work_runs": 0,
                                 "after_work_deferred_s": 0.0}
    (folder / "session.json").write_text(json.dumps(payload, indent=1), encoding="utf-8")
    assert main([str(folder)]) == 0
    out = capsys.readouterr().out
    assert "after-work off (4 lap(s) owed, 0 run(s))" in out, out
