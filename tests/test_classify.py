"""Lap classification — the patterns the rig measured, constructed row by row.

The 2026-11-29 16:03 drive is not available, so every pattern it produced is injected here as
the rows the FIX-LIST quotes: the 12 383.3 m → 297.6 m jump after a 6 s stop with the lap counter
unchanged, the 25 256 m `lap_valid` flip at 59 km/h with all four wheels on road, a flip with two
wheels on grass, a clean lap. Then the same classifier is run on the 2026-11-29 11:34 drive that
*is* available, and its four laps are checked against numbers measured from the raw file.

`laps/classify.py` ships in this folder; it is loaded here by path under the name
`laps.classify`, which is the name it has once copied into the repository.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from real_drives import drive, needs, needs_stream

HERE = Path(__file__).resolve().parents[1]        # the repository root (tests/ is one below it)
REPO = HERE
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import laps as _laps_package                          # noqa: E402  (the repo's package)
from laps import classify                             # noqa: E402  (integrated)

REAL_SESSION = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
NORD_LENGTH_M = 25_389.48
needs_real = needs(REAL_SESSION, "the 2026-11-29 11:34 recording")
#: The tests below read the **unlatched** stream: the `lap_valid` flip, the game's lap counter and
#: the restart between two laps are only in `raw.csv.gz`, and a lap file latches the verdict into
#: every row (§16 N5). Rig check 2026-12-05 §10: the driver's 11:34 drive was converted, so it has
#: four lap records and no stream — those tests skip there, naming the drive and the shape.
needs_stream_real = needs_stream(REAL_SESSION, "the 2026-11-29 11:34 recording")


# ---------------------------------------------------------------------------------------------
# rows, built by hand
# ---------------------------------------------------------------------------------------------
def row(t: float, d: float, v: float, **extra) -> dict:
    """One lap row: every channel this classifier looks at, on road and undamaged."""
    out = {
        "t_s": round(t, 6), "lap_dist_m": round(d, 3), "speed_kmh": v, "lap_valid": 1,
        "long_g": 0.0, "lat_g": 0.0, "yaw_rate_dps": 0.0,
        "terrain_fl": 0, "terrain_fr": 0, "terrain_rl": 0, "terrain_rr": 0,
        "aero_damage": 0.0, "engine_damage": 0.0,
        "suspension_damage_fl": 0.0, "suspension_damage_fr": 0.0,
        "suspension_damage_rl": 0.0, "suspension_damage_rr": 0.0,
        "throttle": 1.0, "brake": 0.0, "gear": 6, "lap": 1,
    }
    out.update(extra)
    return out


def run(t0: float, d0: float, v_kmh: float, seconds: float, *, dt: float = 0.05,
        **extra) -> list[dict]:
    """Constant-speed rows, distance advancing at the reported speed."""
    out: list[dict] = []
    steps = max(int(seconds / dt), 1)
    d = d0
    for index in range(steps + 1):
        out.append(row(t0 + index * dt, d, v_kmh, **{"lap_dist_m": round(d, 3), **extra}))
        d += v_kmh / 3.6 * dt
    return out


def still(t0: float, d: float, seconds: float, *, v: float = 0.0, dt: float = 0.05,
          **extra) -> list[dict]:
    return [row(t0 + i * dt, d, v, **extra) for i in range(int(seconds / dt) + 1)]


# ---------------------------------------------------------------------------------------------
# 1. the restart of the 16:03 drive (item 9)
# ---------------------------------------------------------------------------------------------
def test_the_1603_restart_is_recognised_without_any_lap_counter_change() -> None:
    """Rows 10835-10841: stopped at 12 383.3 m, 6 s gap, 297.6 m (the pit box), speed 0.

    AMS2's lap counter stayed at 1 the whole time, so the counter must not be the signal.
    """
    rows = run(0.0, 0.0, 60.0, 30.0)                      # a lap in progress
    rows += run(rows[-1]["t_s"] + 0.05, 12_000.0, 200.0, 6.0)
    rows += still(rows[-1]["t_s"] + 0.05, 12_383.3, 2.0)   # the car stopped after the crash
    stop_t = rows[-1]["t_s"]
    rows += still(stop_t + 6.0, 297.6, 4.0)                # 6 s gap, the pit box, speed 0

    event = classify.find_restart(rows)
    assert event is not None
    assert event.gap_s == pytest.approx(6.05, abs=0.06)
    assert event.dist_before_m == 12_383.3
    assert event.dist_after_m == 297.6
    assert event.speed_before_kmh == 0.0 and event.speed_after_kmh == 0.0
    assert event.counter_before == event.counter_after == 1
    assert event.counter_decreased is False

    verdict = classify.classify_lap(rows, number=1, track_length_m=NORD_LENGTH_M, is_first=True)
    # the fixture stops dead from 200 km/h and then resets, which is a crash followed by a restart:
    # the driver asked for both words (FIX-LIST item 7 + C6), and the restart alone is a lower bound
    assert verdict.reason == "crashed_restart"
    assert verdict.valid is False
    assert verdict.usable is False
    assert verdict.label == "invalid – crashed, restarted"
    assert verdict.evidence["crash_before_restart"]["signals"]["hard_decel"] is True
    assert verdict.evidence["restart"]["dist_before_m"] == 12_383.3
    assert verdict.evidence["restart"]["dist_after_m"] == 297.6
    # the cut is the first row after the gap: the pit-box row
    bounds = classify.split_at_restarts(rows)
    assert len(bounds) == 2
    assert bounds[0] == (0, event.index - 1)
    assert bounds[1] == (event.index, len(rows) - 1)


def test_a_pause_is_not_a_restart() -> None:
    """Measured in lap 2 of the 11:34 drive: 16.525 s, 66.9 km/h on both sides, 2.5 m covered.

    The distance does not jump, so even a 16 s hole in `t_s` is a pause — which `laps.split`
    subtracts from the lap time — and not a session reset.
    """
    rows = run(0.0, 1_400.0, 66.9, 1.0)
    rows += [row(rows[-1]["t_s"] + 16.525, rows[-1]["lap_dist_m"] + 2.5, 66.9)]
    assert classify.find_restart(rows) is None


def test_a_lap_crossing_is_not_a_restart() -> None:
    """A car that crosses the line is moving; the wrap is 25 389 m → 0 m at speed."""
    rows = run(0.0, 25_300.0, 220.0, 0.5)
    rows += run(rows[-1]["t_s"] + 0.05, 2.0, 220.0, 0.5)
    assert classify.find_restart(rows) is None


def test_the_lap_after_a_restart_is_the_warm_up_out_lap() -> None:
    """Item 9: the app called it `timed, invalid`; it is the out-lap of the new session."""
    rows = still(0.0, 297.6, 5.0)                     # sitting in the box
    rows += run(rows[-1]["t_s"] + 0.05, 297.6, 60.0, 20.0)
    verdict = classify.classify_lap(rows, track_length_m=NORD_LENGTH_M,
                                    previous_reason="restart")
    assert verdict.type == "out"
    assert verdict.reason == "warm_up"
    assert verdict.label == "invalid – warm-up / out-lap"
    assert verdict.usable is False


def test_a_lap_that_starts_at_the_line_after_a_restart_is_not_the_warm_up_lap() -> None:
    """The 11:34 drive: the restart is *inside* lap 1, which still ends at the line, so lap 2
    begins at 0.0 m and is a timed lap. Only a lap that begins away from the line is the
    warm-up lap — otherwise one restart would swallow the whole session."""
    rows = run(0.0, 0.0, 200.0, 20.0)
    verdict = classify.classify_lap(rows, track_length_m=NORD_LENGTH_M,
                                    previous_reason="restart")
    assert verdict.type == "timed"
    assert verdict.reason is None
    assert verdict.usable is True


# ---------------------------------------------------------------------------------------------
# 2. the pit lane (items 8, 10)
# ---------------------------------------------------------------------------------------------
def test_a_flip_at_25256_m_with_wheels_on_road_is_a_pit_entry() -> None:
    """Item 10: 16:03 drive row 90700, lap 5, 25 256 m of 25 389 m, 59 km/h, four wheels ROAD."""
    rows = run(0.0, 0.0, 200.0, 40.0)                       # the lap up to the pit lane
    tail: list[dict] = []
    t = rows[-1]["t_s"] + 0.05
    distance = 25_000.0
    for index in range(400):
        invalid = 1 if distance < 25_256.0 else 0           # the game flips on this row
        tail.append(row(t, distance, 59.0, lap_valid=invalid))
        t += 0.05
        distance += 59.0 / 3.6 * 0.05
    rows += tail
    verdict = classify.classify_lap(rows, track_length_m=NORD_LENGTH_M)
    assert verdict.reason == "pit_entry"
    assert verdict.type == "in"                 # item 8: a pit-in lap is not a timed lap
    assert verdict.valid is False               # the game did invalidate it
    assert verdict.label == "invalid – pit entry"
    flip = verdict.evidence["lap_valid_flip"]
    assert flip["speed_kmh"] == 59.0
    assert flip["wheels_off_samples"] == 0      # wheels on road: not track limits
    assert 25_200.0 < flip["lap_dist_m"] < 25_389.48


def test_a_lap_that_contains_the_stop_is_a_pit_exit_lap() -> None:
    """Item 8: lap 6 of the 16:03 drive, 9:10.660, "includes the stop" — it was called timed."""
    rows = run(0.0, 0.0, 150.0, 4.0)                        # over the line at speed
    rows += run(rows[-1]["t_s"] + 0.05, rows[-1]["lap_dist_m"] + 1.0, 50.0, 4.0)
    for speed in (40.0, 30.0, 20.0, 12.0, 6.0, 2.0, 0.0):    # the limiter, then the box
        rows += run(rows[-1]["t_s"] + 0.05, rows[-1]["lap_dist_m"] + 0.5, speed, 0.5)
    rows += still(rows[-1]["t_s"] + 0.05, rows[-1]["lap_dist_m"], 68.0)   # the 68 s refuel
    rows += run(rows[-1]["t_s"] + 0.05, 297.6, 90.0, 20.0)  # and away
    verdict = classify.classify_lap(rows, track_length_m=NORD_LENGTH_M)
    assert verdict.type == "out"
    assert verdict.reason == "pit_exit"
    assert verdict.label == "invalid – pit exit"
    assert verdict.evidence["pit"]["duration_s"] >= 68.0
    assert verdict.usable is False


def test_the_pit_stop_lap_is_not_a_crash() -> None:
    """A 68 s stop at the box and a 5 s stop against a barrier must not be the same thing."""
    rows = run(0.0, 0.0, 60.0, 4.0)
    for speed in (40.0, 25.0, 12.0, 4.0, 0.0):
        rows += run(rows[-1]["t_s"] + 0.05, rows[-1]["lap_dist_m"] + 0.4, speed, 0.5)
    rows += still(rows[-1]["t_s"] + 0.05, rows[-1]["lap_dist_m"], 68.0)
    rows += run(rows[-1]["t_s"] + 0.05, 297.6, 90.0, 10.0)
    verdict = classify.classify_lap(rows, track_length_m=NORD_LENGTH_M)
    assert verdict.reason == "pit_exit"
    assert "crash" not in verdict.evidence


# ---------------------------------------------------------------------------------------------
# 3. the three ways the game can invalidate, and the one it does not
# ---------------------------------------------------------------------------------------------
def test_a_flip_with_two_wheels_on_grass_is_track_limits() -> None:
    rows = run(0.0, 0.0, 180.0, 30.0)
    t = rows[-1]["t_s"] + 0.05
    distance = 5_000.0
    for index in range(120):
        off = index >= 60                       # the lap is invalidated the moment it goes off
        rows.append(row(t, distance, 120.0, lap_valid=0 if off else 1,
                        terrain_fr=7 if off else 0, terrain_rr=7 if off else 0))
        t += 0.05
        distance += 120.0 / 3.6 * 0.05
    verdict = classify.classify_lap(rows, track_length_m=NORD_LENGTH_M)
    assert verdict.reason == "track_limits"
    assert verdict.confidence is not None and verdict.confidence >= 0.55
    assert verdict.label == "invalid – track limits"
    assert verdict.evidence["lap_valid_flip"]["wheels_off_samples"] >= 2


def test_a_flip_with_nothing_to_explain_it_is_game_invalid() -> None:
    rows = run(0.0, 0.0, 180.0, 20.0)
    t = rows[-1]["t_s"] + 0.05
    distance = 8_000.0
    for index in range(80):
        rows.append(row(t, distance, 180.0, lap_valid=0 if index >= 40 else 1))
        t += 0.05
        distance += 180.0 / 3.6 * 0.05
    verdict = classify.classify_lap(rows, track_length_m=NORD_LENGTH_M)
    assert verdict.reason == "game_invalid"
    assert verdict.label == "invalid – the game invalidated this lap"
    assert verdict.evidence["lap_valid_flip"]["row"] > 0


def test_a_crash_is_an_inference_with_its_evidence() -> None:
    """A barrier: 200 km/h to 0 in under a second, damage, a yaw spike — mid-lap, on road."""
    rows = run(0.0, 0.0, 60.0, 10.0)
    rows += run(rows[-1]["t_s"] + 0.05, 11_900.0, 200.0, 2.0, long_g=-0.1)
    t = rows[-1]["t_s"] + 0.05
    distance = rows[-1]["lap_dist_m"] + 2.0
    rows.append(row(t, distance, 60.0, long_g=-2.4, yaw_rate_dps=95.0, lat_g=2.6,
                    aero_damage=0.0, suspension_damage_fl=0.22, lap_valid=0))
    t += 0.05
    distance += 2.0
    rows += still(t, distance, 6.0, long_g=-0.2, yaw_rate_dps=40.0, lat_g=1.9,
                  aero_damage=0.08, suspension_damage_fl=0.24, lap_valid=0)
    verdict = classify.classify_lap(rows, track_length_m=NORD_LENGTH_M)
    assert verdict.reason == "crashed"
    assert verdict.confidence is not None and verdict.confidence >= 0.5
    assert verdict.label == "invalid – crashed (inferred)"
    signals = verdict.evidence["crash"]["signals"]
    assert signals["hard_decel"] and signals["damage"] and signals["yaw_or_g"]
    assert verdict.evidence["crash"]["off_track_wheel_samples"] == 0


def test_a_clean_lap_is_usable_and_grass_the_game_ignored_is_not_a_verdict() -> None:
    """Item 10 measured: 1 338 wheel-samples on grass, 1 361 on run-off, 45 on gravel, and AMS2
    invalidated nothing. Those samples must not turn into a reason."""
    rows = run(0.0, 0.0, 200.0, 30.0)
    t = rows[-1]["t_s"] + 0.05
    distance = 10_000.0
    for index in range(60):
        on_grass = 10 <= index < 25
        rows.append(row(t, distance, 150.0, lap_valid=1,
                        terrain_fl=7 if on_grass else 0, terrain_fr=46 if on_grass else 0))
        t += 0.05
        distance += 150.0 / 3.6 * 0.05
    verdict = classify.classify_lap(rows, track_length_m=NORD_LENGTH_M)
    assert verdict.valid is True
    assert verdict.reason is None
    assert verdict.usable is True
    assert verdict.label is None
    assert verdict.evidence["off_track_wheel_samples"] == 15
    assert "terrain_is_not_a_verdict" in verdict.evidence


def test_an_out_lap_is_not_usable_even_when_the_game_calls_it_valid() -> None:
    rows = run(0.0, 871.9, 120.0, 20.0)          # begins in the pit lane, away from the line
    verdict = classify.classify_lap(rows, track_length_m=NORD_LENGTH_M, is_first=True)
    assert verdict.type == "out"
    assert verdict.reason == "warm_up"
    assert verdict.valid is True
    assert verdict.usable is False


def test_a_validity_channel_the_game_does_not_provide_counts_as_valid() -> None:
    """§4 R5: `lap_valid` 1 when the game provides no invalidation channel, and say so."""
    rows = [{k: v for k, v in item.items() if k != "lap_valid"} for item in run(0, 0, 100, 5)]
    verdict = classify.classify_lap(rows, track_length_m=NORD_LENGTH_M)
    assert verdict.valid is True
    assert verdict.evidence["lap_validity"] == "unknown"
    assert any("R5" in note for note in verdict.unsupported)


def test_a_lap_with_no_optional_channels_at_all_does_not_raise() -> None:
    """§13 D4: a lap with only distance and time still classifies; it names what it lacked."""
    rows = [{"t_s": i * 0.1, "lap_dist_m": i * 5.0, "speed_kmh": 180.0} for i in range(200)]
    verdict = classify.classify_lap(rows, track_length_m=NORD_LENGTH_M)
    assert verdict.type == "timed"
    assert verdict.reason is None
    assert "terrain (per-wheel surface)" in verdict.evidence["unavailable_evidence"]
    assert "in_pit" in verdict.evidence["unavailable_evidence"]


def test_an_empty_lap_file_does_not_raise() -> None:
    """Item 1 in miniature: 10 841 rows of empty cells must not be an exception."""
    rows = [{key: "" for key in ("t_s", "lap_dist_m", "speed_kmh", "lap_valid")} for _ in range(9)]
    verdict = classify.classify_lap(rows, track_length_m=NORD_LENGTH_M)
    assert verdict.usable is False
    assert verdict.reason is None
    one = classify.classify_lap([], track_length_m=NORD_LENGTH_M)
    assert one.usable is False and one.evidence["rows"] == 0


def test_the_reason_vocabulary_is_exactly_the_drivers() -> None:
    # `paused` is G4's addition: a lap the recording stood still inside for minutes is not a lap
    # time, and the driver asked for that to be said rather than shown as `timed, valid`.
    # `link` is the road from a layout's finish to its start, which is no lap (`tests/test_links.py`).
    assert classify.REASONS == ("crashed", "crashed_restart", "restart", "warm_up", "pit_entry", "pit_exit",
                               "track_limits", "game_invalid", "paused", "link", None)
    assert set(classify.REASON_LABELS) == set(classify.REASONS) - {None}


def test_the_session_json_fields_are_additive_and_serialisable() -> None:
    rows = run(0.0, 0.0, 200.0, 10.0)
    verdict = classify.classify_lap(rows, number=3, track_length_m=NORD_LENGTH_M)
    fields = verdict.session_json_fields()
    assert set(fields) == {"invalid_reason", "invalid_reason_detail"}
    json.dumps(fields)                                   # no NaN, no set, no dataclass
    # an existing lap entry keeps every key it had, and format_version does not move
    entry = {"number": 3, "time_s": 482.199635, "sector_times_s": [], "valid": True,
             "type": "timed", "conditions": {"label": "dry"}}
    before = dict(entry)
    entry.update(fields)
    assert all(entry[key] == before[key] for key in before)
    assert json.loads(json.dumps(entry))["invalid_reason"] is None


# ---------------------------------------------------------------------------------------------
# 4. the real 2026-11-29 11:34 drive
# ---------------------------------------------------------------------------------------------
def _real_laps() -> tuple[list[list[dict]], list[int]]:
    import csv
    import gzip

    from laps.split import split_laps

    rows: list[dict] = []
    with gzip.open(REAL_SESSION / "raw.csv.gz", "rt", encoding="utf-8",
                   newline="") as handle:
        rows = list(csv.DictReader(handle))
    bounds = split_laps(rows, 0.0)
    return [rows[b.start_idx:b.end_idx + 1] for b in bounds], [b.number for b in bounds]


@needs_real
@needs_stream_real
def test_the_real_1134_out_lap_says_restart_at_row_83() -> None:
    """Measured from `raw.csv.gz`: rows 82 → 83, gap 8.932 s, 872.078 m → 297.601 m, speed
    0.50 → 0.00, and the game's lap counter 3 → 1 (stale from an earlier session)."""
    laps, numbers = _real_laps()
    verdicts = classify.classify_session(laps, track_length_m=0.0, numbers=numbers)
    # F3 (driver's decision 2026-11-29): the splitter cuts *at* the restart, so the 2.6 s before it
    # is a lap of its own and the lap after it is the warm-up out-lap. Five segments, not four.
    assert [v.type for v in verdicts] == ["out", "out", "timed", "timed", "in"]
    assert [v.reason for v in verdicts] == ["restart", "warm_up", None, None, None]
    assert [v.usable for v in verdicts] == [False, False, True, True, False]
    first = verdicts[0]
    restart = first.evidence["restart_at_lap_end"]
    assert restart["next_lap"] == 2
    assert verdicts[1].evidence["after_restart"]["starts_at_m"] == pytest.approx(297.6, abs=0.1)
    assert restart["gap_s"] == pytest.approx(8.932, abs=0.002)
    assert restart["dist_before_m"] == pytest.approx(872.078, abs=0.002)
    assert restart["dist_after_m"] == pytest.approx(297.601, abs=0.002)
    assert restart["speed_before_kmh"] == pytest.approx(0.502, abs=0.002)
    assert restart["speed_after_kmh"] == 0.0
    assert (restart["counter_before"], restart["counter_after"]) == (3, 1)
    assert restart["counter_decreased"] is True
    assert restart["t_after_s"] == pytest.approx(11.569, abs=0.002)
    assert first.valid is False
    # the game's own verdict flips on that row too: rows 0..82 carry lap_valid 1 (the previous
    # session's lap 3), row 83 — the pit box of the new session — carries 0. AMS2 invalidated
    # the out-lap at the pit box, which is the same statement as `warm_up`, reached by a
    # different route. Only visible in raw.csv.gz: a lap file written under §16 N5 has the lap's
    # verdict latched into every row (§16 N5).
    second = verdicts[1]
    # the game's 0 starts on the reset row, which is this lap's first row, so this lap has no flip
    # *inside* it: every row is invalid, which is what the verdict says
    assert second.evidence["lap_valid_when"].startswith("0 at every row")
    assert second.valid is False


@needs_real
@needs_stream_real
def test_the_real_1134_in_lap_is_a_fragment_not_a_timed_lap() -> None:
    """25.329 s, 0.870 m → 836.932 m of a 25 389 m lap, the car at 7.84 km/h: `session.json`
    calls it `timed, valid`, which is exactly what item 2 compared against the best."""
    laps, numbers = _real_laps()
    verdicts = classify.classify_session(laps, track_length_m=0.0, numbers=numbers)
    in_lap = verdicts[-1]
    assert in_lap.type == "in"
    assert in_lap.valid is True                    # the game never invalidated it
    assert in_lap.reason is None                   # and nothing was wrong with it but the end
    assert in_lap.usable is False
    assert in_lap.label == "invalid – incomplete lap"
    assert verdicts[2].usable and verdicts[3].usable      # the two clean timed laps
    assert verdicts[3].label is None


@needs_real
@needs_stream_real
def test_the_real_1134_restart_is_cut_where_the_counter_decrease_used_to_suppress_it() -> None:
    """`laps.split.CrossingRule` returns False on a counter decrease, so the wrap at row 83 is
    not a boundary: lap 1 keeps 11.569 s of the previous session. Cutting there is what the
    recommended patch does."""
    import csv
    import gzip

    with gzip.open(REAL_SESSION / "raw.csv.gz", "rt", encoding="utf-8",
                   newline="") as handle:
        rows = list(csv.DictReader(handle))
    bounds = classify.split_at_restarts(rows)
    assert bounds[0] == (0, 82)
    assert bounds[1][0] == 83
    assert float(rows[83]["lap_dist_m"]) == pytest.approx(297.601, abs=0.002)
    # and the two segments classify as a restart fragment and a warm-up out-lap
    segments = [rows[a:b + 1] for a, b in bounds]
    first, second = (classify.classify_lap(segments[0], is_first=True,
                                           track_length_m=NORD_LENGTH_M, ends_in_restart=True),
                     classify.classify_lap(segments[1], previous_reason="restart",
                                           track_length_m=NORD_LENGTH_M))
    assert first.reason == "restart"
    assert second.type == "out" and second.reason == "warm_up"
    # the out-lap of the new session: from the pit box (row 83, t 11.569) to the line (row
    # 19 948, t 504.795) — 493.226 s, against the 504.795 s the app reports for lap 1
    assert float(rows[19948]["t_s"]) - float(rows[83]["t_s"]) == pytest.approx(493.226, abs=0.002)
    assert float(rows[19948]["t_s"]) == pytest.approx(504.795, abs=0.002)


@needs_real
@needs_stream_real
def test_no_restart_is_found_inside_the_two_clean_laps_of_the_real_drive() -> None:
    laps, _ = _real_laps()
    # F3 put the restart on the boundary: laps 2 and 3 are the clean ones now, and the pause lives in
    # the second one (66.9 km/h on both sides, 2.5 m covered)
    assert classify.find_restart(laps[2]) is None
    assert classify.find_restart(laps[3]) is None
    verdict = classify.classify_lap(laps[2], track_length_m=NORD_LENGTH_M)
    assert verdict.evidence["rows"] == 20142


@needs_real
@needs_stream_real
def test_a_closed_recording_carries_its_reasons_into_session_json(tmp_path: Path) -> None:
    """The live path, not just the recover path: `Recorder.close()` classifies the raw stream (C1).

    The 11:34 drive contains the restart at rows 82->83 (872.078 m -> 297.601 m after an 8.9 s stop);
    the live recorder's own verdict calls that lap an out-lap, and closing the session must add why.
    """
    import gzip
    import csv as _csv

    from core.contract import CANONICAL_COLUMNS, Frame, SessionMeta
    from core.session import read_json
    from ingest.recorder import Recorder

    with gzip.open(REAL_SESSION / "raw.csv.gz", "rt", encoding="utf-8") as handle:
        rows = list(_csv.DictReader(handle))
    meta = SessionMeta(track="Nurburgring_2020", layout="Nordschleife_2025_24hr",
                       car="Formula HiTech Gen1 Model3", car_class="F-Hitech_Gen1",
                       date_utc="2026-11-29T11:34:43Z", game="AMS2", source="native_ams2",
                       sample_hz=43.68, track_length_m=NORD_LENGTH_M)
    recorder = Recorder(tmp_path / "sessions", meta, {"channels": {}})
    for row in rows:
        values = {}
        for name in CANONICAL_COLUMNS[1:]:
            raw = row.get(name)
            if raw in (None, ""):
                continue
            try:
                values[name] = float(raw)
            except ValueError:
                continue
        lap = row.get("lap")
        recorder.add(Frame(t_s=float(row["t_s"]), values=values,
                           lap=int(lap) if lap not in (None, "") else None))
    folder = recorder.close()
    laps = read_json(folder.root / "session.json")["laps"]
    # F3: the restart is cut, so the live recorder wrote five laps (2.64 s fragment + out-lap)
    assert len(laps) == 5, [(l["number"], l["type"], l["time_s"]) for l in laps]
    assert [lap["type"] for lap in laps] == ["out", "out", "timed", "timed", "in"]
    assert laps[0].get("reason") == "restart", laps[0]
    assert laps[1].get("reason") == "warm_up", laps[1]
    assert laps[1]["time_s"] == pytest.approx(493.225, abs=0.01)
