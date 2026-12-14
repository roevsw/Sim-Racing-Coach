"""G7 — a metre back at speed is noise, the pit box is a restart, and a lap's time is its own time.

`analysis.timeloss.monotone_rows` used to cut at the **last** backwards step bigger than `JITTER_M`
= 1.0 m, because that is what the 11:34 out-lap needs: its log opens at d = 871.9 m for 85 rows while
the engine idles, then the pit box reports 297.6 m — a 574 m jump while the car is standing still —
and only the rows after it are this lap. On Imola lap 4 that same rule met a 1.3 m step back at
4 777.9 m while the car was doing 70-114 km/h and threw away 97 % of a complete, valid 121.016 s lap
(rig 2026-11-30 §2.1; v0.3.5 showed it as `in, 8.285 s, "not a full lap"`).

So the cut is decided on evidence (`timeloss.is_restart`): the size of the step, and the car's state
across it. And a lap's time is the time the lap was recorded at, never the time of the rows that
survived a cut — with the coverage carried next to it.

Two kinds of fixture here:

* **the two real drives** (`sessions/` on the rig, `.scratch/rig` here — `tests/real_drives.py`),
  skipped when a machine has neither — the cut must
  land in exactly the same place it landed before, and every number the page shows must stay put;
* **the Imola shape**, built from the rows the rig report describes, because the repository has no
  Imola recording. Its length, lap time, row count, corner minima and the step are the rig's numbers;
  the speed trace between the corners is not, and `imola_rows` says so.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest
from real_drives import drive, needs

from analysis import timeloss
from analysis.report import build_report

REPO = Path(__file__).resolve().parents[1]
CLEAN = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
CRASH = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
needs_real = needs(CLEAN, "the 2026-11-29 11:34 recording")


# ------------------------------------------------------------------------------------------------
# The Imola shape, from the rig's report — there is no Imola recording in the repository
# ------------------------------------------------------------------------------------------------
IMOLA_TRACK = "ImolaAMS2"
IMOLA_LAYOUT = "Imola_GP_2005"
IMOLA_LENGTH_M = 4912.52          # the game's length, and the OSM ring was 4912.6 m
IMOLA_LAP_S = 121.016             # native lap 4, valid (SimHub 121.013)
IMOLA_ROWS = 5118                 # native lap 4 had 5 118 rows; the step is row 4 785
IMOLA_STEP_AT_M = 4777.9          # ... 4 777.9 -> 4 776.6 m at t = 112.73 s, 70-114 km/h
IMOLA_STEP_BACK_M = 1.3
IMOLA_STEP_TO_M = round(IMOLA_STEP_AT_M - IMOLA_STEP_BACK_M, 2)
#: The corners the rig report names on lap 3, as (apex m, minimum km/h) — Variante Bassa (the last
#: chicane, 66 km/h at 4 825 m) is the one the step happens just before.
IMOLA_CORNERS = ((714.0, 97.0), (1375.0, 88.0), (1748.0, 71.0), (2865.0, 78.0),
                 (3389.0, 65.0), (4131.0, 77.0), (4825.0, 66.0))
IMOLA_STRAIGHT_KMH = 215.0


def imola_rows(*, rows: int = IMOLA_ROWS, lap_s: float = IMOLA_LAP_S,
               step_at_m: float | None = IMOLA_STEP_AT_M,
               stop_at_m: float | None = None) -> list[dict]:
    """One Imola-shaped lap: fixed sample rate, a speed minimum at each corner, and (optionally) the
    1.3 m step back the rig measured.

    Rows are one per `dt = lap_s / (rows - 1)`, so the lap time is that many intervals — a recording
    is sampled in time, not in distance. The speed profile is scaled until the car covers the
    track's length in that time, which is what makes `speed_kmh` and `lap_dist_m` agree.

    What is the rig's here: the length (4 912.52 m), the lap time (121.016 s) and the number of rows
    (5 118), the seven corner minima of lap 3 and the step's size and place (1.3 m back at 4 777.9 m,
    at 70-114 km/h). What is not: the exact speed trace, so this car reaches 4 777.9 m at t ~ 114 s
    where the rig's reached it at 112.73 s, and the fragment the old rule left behind here is 5.9 s
    where the rig's page showed 8.285 s. The 97 % loss is the same either way.
    """
    dt = lap_s / (rows - 1)

    def straight_speed(distance: float) -> float:
        speed = IMOLA_STRAIGHT_KMH
        for apex, minimum in IMOLA_CORNERS:
            # a triangular dip: 200 m of braking/acceleration around each apex
            reach = 200.0
            if abs(distance - apex) < reach:
                speed = min(speed, minimum + (IMOLA_STRAIGHT_KMH - minimum)
                            * abs(distance - apex) / reach)
        return speed

    scale = 1.0
    profile: list[tuple[float, float]] = []
    for _ in range(60):
        distance, profile, step = 0.0, [], 0.0
        for _index in range(rows):
            speed = straight_speed(distance) * scale
            profile.append((distance, speed))
            step = speed / 3.6 * dt
            distance += step
        if abs(distance - IMOLA_LENGTH_M) < 0.25:
            break
        scale *= IMOLA_LENGTH_M / distance
    else:                                     # pragma: no cover - the iteration above converges
        raise AssertionError(f"the profile did not converge: {distance:.1f} m")

    if stop_at_m is not None:
        profile = [pair for pair in profile if pair[0] <= stop_at_m]

    out: list[dict] = []
    previous_speed: float | None = None
    for index, (distance, speed) in enumerate(profile):
        accelerating = previous_speed is None or speed >= previous_speed
        out.append({
            "t_s": round(index * dt, 6),
            "lap_dist_m": round(distance, 2),
            "speed_kmh": round(speed, 2),
            "throttle": 1.0 if accelerating else 0.0,
            "brake": 0.0 if accelerating else 0.55,
            "gear": max(1, min(6, int(speed // 35))),
            "rpm": round(4000 + speed * 25.0, 1),
            "lap_valid": 1,
        })
        previous_speed = speed

    if step_at_m is not None:
        # the rig's own two rows: 4 777.9 m and then 4 776.6 m, 1.3 m back, while the car is doing
        # 70-114 km/h through the braking zone for Variante Bassa
        index = min(range(len(out)), key=lambda i: abs(out[i]["lap_dist_m"] - step_at_m))
        if index >= 1 and abs(out[index - 1]["lap_dist_m"] - step_at_m) < 2.0:
            out[index - 1]["lap_dist_m"] = round(step_at_m, 2)
            out[index]["lap_dist_m"] = IMOLA_STEP_TO_M
    return out


def _write_lap(path: Path, rows: list[dict]) -> None:
    columns = ("t_s", "lap_dist_m", "speed_kmh", "throttle", "brake", "gear", "rpm", "lap_valid")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([row.get(name) for name in columns])


def imola_session(tmp_path: Path, *, laps: dict[int, tuple[list[dict], dict]] | None = None) -> Path:
    """A session folder shaped like the rig's Imola drive: `session.json` plus one file per lap."""
    folder = tmp_path / "sessions" / "2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3"
    (folder / "laps").mkdir(parents=True, exist_ok=True)
    if laps is None:
        laps = {1: (imola_rows(), {"number": 1, "type": "timed", "time_s": IMOLA_LAP_S,
                                  "valid": True, "sector_times_s": []})}
    entries = []
    for number, (rows, entry) in sorted(laps.items()):
        _write_lap(folder / "laps" / f"lap_{number:03d}.csv", rows)
        entries.append({**entry, "number": number})
    meta = {
        "game": "AMS2", "source": "native_ams2", "track": IMOLA_TRACK, "layout": IMOLA_LAYOUT,
        "car": "Formula HiTech Gen1 Model3", "car_class": "F-Hitech_Gen1",
        "date_utc": "2026-11-30T00:14:00Z", "sample_hz": round((IMOLA_ROWS - 1) / IMOLA_LAP_S, 2),
        "track_length_m": IMOLA_LENGTH_M, "format_version": 1, "warnings": [], "laps": entries,
    }
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder


# ------------------------------------------------------------------------------------------------
# 1. the decision itself, on the evidence the two cases carry
# ------------------------------------------------------------------------------------------------
def test_a_metre_back_at_speed_is_noise_and_the_pit_box_is_a_restart() -> None:
    """The two cases G7 is about, as `is_restart` sees them.

    The pit box (11:34 lap 1): 574.48 m back across 8.932 s at 0.0 -> 0.5 km/h.
    Imola lap 4: 1.3 m back across one sample at 70-114 km/h.
    """
    assert timeloss.is_restart(1.3, 95.0, 96.0) is False        # Imola lap 4: re-report
    assert timeloss.is_restart(574.48, 0.0, 0.5) is True        # 11:34 lap 1: the pit box
    assert timeloss.is_restart(10219.70, 0.3, 0.3) is True      # 16:03 lap 7: Kallenhard restart
    assert timeloss.is_restart(550.27, 0.1, 0.0) is True        # 16:03 lap 12
    assert timeloss.is_restart(16126.37, 0.2, 24.0) is True     # the same lap, second restart
    # the size alone settles a step over `RESTART_M`, whatever the car was doing
    assert timeloss.is_restart(25.0, 250.0, 250.0) is True
    # ... and under `SLIP_M` whatever it was doing, including a stationary pit box
    assert timeloss.is_restart(2.9, 0.0, 0.0) is False
    # in between, the car's state decides: a stationary car cannot have changed place,
    # a moving one is allowed a couple of samples of stale position
    assert timeloss.is_restart(10.0, 0.0, 0.0) is True
    assert timeloss.is_restart(10.0, 0.0, 96.0) is True
    assert timeloss.is_restart(10.0, 95.0, 96.0) is False
    # without a speed channel the size alone must decide, and it does not prove a change of place
    assert timeloss.is_restart(10.0, None, None) is False
    assert timeloss.is_restart(100.0, None, None) is True


def test_the_cut_is_the_last_restart_not_the_last_step_back() -> None:
    """A dip and a restart in one lap: the cut is the restart, and the dip costs one sample."""
    rows = [{"t_s": index * 0.02, "lap_dist_m": 10.0 + index * 5.0, "speed_kmh": 90.0}
            for index in range(100)]
    rows[40]["lap_dist_m"] -= 1.3                      # a stale position at 90 km/h (Imola)
    rows[70]["lap_dist_m"] = 12.0                      # a restart into the pit box (11:34)
    kept = timeloss.monotone_kept([row["lap_dist_m"] for row in rows],
                                  [row["speed_kmh"] for row in rows])
    assert kept[0] == 70, kept[:3]                     # the prefix is a different place
    assert 40 not in kept                              # the dip is one dropped sample
    assert len(kept) == 30                             # rows 70..99, the pit box onwards


# ------------------------------------------------------------------------------------------------
# 2. the Imola shape: a complete 121.016 s lap is a lap
# ------------------------------------------------------------------------------------------------
def test_the_imola_step_back_no_longer_deletes_the_lap(tmp_path: Path) -> None:
    """G7, the bug: 4 777.9 -> 4 776.6 m at 70-114 km/h used to leave 133 m of a 4 911 m lap."""
    rows = imola_rows()
    dipped = min(range(len(rows)), key=lambda i: abs(rows[i]["lap_dist_m"] - IMOLA_STEP_TO_M))
    assert rows[dipped]["lap_dist_m"] < rows[dipped - 1]["lap_dist_m"]
    speed = rows[dipped]["speed_kmh"]
    assert 70.0 <= speed <= 114.0, speed                 # the rig's own speed band at that row

    kept = timeloss.monotone_rows(rows)
    assert len(kept) == len(rows) - 1, "only the stale sample may go"
    trace = timeloss.LapTrace.from_rows(rows, number=4, track_length_m=IMOLA_LENGTH_M)
    assert trace.span_m > 4_900, f"the lap covers {trace.span_m:.1f} m of 4 912"
    assert trace.dropped_rows <= 2
    assert trace.coverage is not None and trace.coverage > 0.99
    assert trace.lap_time_s == pytest.approx(IMOLA_LAP_S, abs=0.01)
    # ... and the clock is still a function of distance with no invented driving across the dip
    assert all(b > a for a, b in zip(trace.s, trace.s[1:]))
    assert all(b >= a for a, b in zip(trace.t, trace.t[1:]))


def test_the_fixture_really_carries_the_v035_bug() -> None:
    """The Imola fixture must fail the *old* rule, or it is not a test of G7.

    v0.3.5 cut at the last step back larger than 1.0 m. On this lap that is the 1.3 m step, and what
    it leaves is 2.7 % of the track — the rig's "97 % of a lap deleted".
    """
    rows = imola_rows()
    index = max(i for i in range(1, len(rows))
                if rows[i - 1]["lap_dist_m"] - rows[i]["lap_dist_m"] > 1.0)
    assert rows[index]["lap_dist_m"] == pytest.approx(IMOLA_STEP_TO_M, abs=0.01)
    old_span = rows[-1]["lap_dist_m"] - rows[index]["lap_dist_m"]
    assert old_span < 0.03 * IMOLA_LENGTH_M, old_span
    # ... and the new rule keeps the lap: the first row is still the first row
    assert timeloss.monotone_rows(rows)[0] is rows[0]


def test_the_imola_lap_is_shown_as_a_timed_lap_with_its_own_time(tmp_path: Path) -> None:
    """v0.3.5 showed `in, 8.285 s, "not a full lap"`. It is a complete, valid timed lap."""
    folder = imola_session(tmp_path)
    report = build_report(folder)
    lap = next(item for item in report["laps"] if item["number"] == 1)
    assert lap["type"] == "timed" and lap["valid"] is True
    assert lap["time_s"] == pytest.approx(IMOLA_LAP_S, abs=0.01)
    assert lap["coverage"] is not None and lap["coverage"] > 0.99
    assert lap["not_a_lap"] is None
    assert lap["time_source"] == "session.json"
    assert lap["session_time_s"] == pytest.approx(IMOLA_LAP_S, abs=0.001)
    assert report["reference_lap"] == 1
    # the analysis covers the whole lap, Variante Bassa included: the comparison domain is the lap,
    # not the 133 m a cut would have left
    reference = timeloss.LapTrace.from_csv(folder / "laps" / "lap_001.csv", number=1,
                                           track_length_m=IMOLA_LENGTH_M)
    curve = timeloss.delta_curve(reference, reference)
    assert curve.distance_m[0] == pytest.approx(0.0, abs=1.0)
    assert curve.distance_m[-1] > 4_900, curve.distance_m[-1]
    windows = timeloss.find_corners(reference)
    assert windows, "the speed profile has seven minima and none was found"
    assert max(window.apex_m for window in windows) > 4_700, \
        "the last corner (Variante Bassa, 4 825 m) must be inside the measured lap"


def test_a_second_imola_lap_is_compared_over_the_whole_lap(tmp_path: Path) -> None:
    """Two laps of the Imola shape: the delta curve must run from the line to the last metre."""
    folder = imola_session(tmp_path, laps={
        1: (imola_rows(), {"number": 1, "type": "timed", "time_s": IMOLA_LAP_S,
                           "valid": True, "sector_times_s": []}),
        2: (imola_rows(lap_s=IMOLA_LAP_S + 2.4, step_at_m=None),
            {"number": 2, "type": "timed", "time_s": IMOLA_LAP_S + 2.4,
             "valid": True, "sector_times_s": []}),
    })
    meta, traces = timeloss.load_session(folder)
    by_number = {trace.number: trace for trace in traces}
    comparison = timeloss.compare(by_number[1], by_number[2])
    assert comparison.reference is by_number[1]
    assert comparison.delta.distance_m[0] == pytest.approx(0.0, abs=1.0)
    assert comparison.delta.distance_m[-1] > 4_900
    # the slower lap is slower by its own recorded time, over the whole lap
    assert comparison.recorded_delta_s == pytest.approx(2.4, abs=0.2)
    assert "recorded_delta:undefined" not in " ".join(comparison.unsupported)


# ------------------------------------------------------------------------------------------------
# 3. the second half: a lap whose rows are a fragment is shown with its recorded time
# ------------------------------------------------------------------------------------------------
def test_a_lap_whose_rows_cover_part_of_the_track_shows_the_recorded_time(tmp_path: Path) -> None:
    """The rule, on a lap that really is only a fragment: 41 % of the track, session.json's time.

    This is the shape of the Imola bug (a lap file that stops short, or rows a cut took): the time
    shown must be the lap's recorded time, and the coverage must say how much of the lap the rows
    are, so the two can never be confused.
    """
    fragment = imola_rows(stop_at_m=2_000.0, step_at_m=None)
    folder = imola_session(tmp_path, laps={
        1: (fragment, {"number": 1, "type": "timed", "time_s": IMOLA_LAP_S,
                       "valid": True, "sector_times_s": []}),
        2: (imola_rows(step_at_m=None), {"number": 2, "type": "timed", "time_s": IMOLA_LAP_S,
                                         "valid": True, "sector_times_s": []}),
    })
    report = build_report(folder)
    lap = next(item for item in report["laps"] if item["number"] == 1)
    assert lap["time_s"] == pytest.approx(IMOLA_LAP_S, abs=0.001), "the fragment's clock, not the lap's"
    assert lap["time_source"] == "session.json"
    assert lap["driven_s"] < IMOLA_LAP_S - 30, "the rows only cover 41 % of the lap"
    assert lap["coverage"] == pytest.approx(2_000.0 / IMOLA_LENGTH_M, abs=0.01)
    assert lap["not_a_lap"] == "not a full lap"
    assert lap["type"] == "in", "a fragment is not a flying lap"
    assert lap["delta_s"] is None


# ------------------------------------------------------------------------------------------------
# 4. the two real drives: the cut lands where it landed, and no number moves
# ------------------------------------------------------------------------------------------------
#: `(lap, type, valid, shown time, delta, span_m, driven_s, dropped_rows)` — what the page showed on
#: v0.3.5 with the old cut, measured again with the new one. The only value that moves is the 16:03
#: in-lap (lap 1), and it moves because its rows cover 48 % of the track: 248.664 s of fragment rows
#: against the 254.711 s the lap was recorded at. That is the G7 rule, not a regression.
#:
#: 2026-11-30 (G7, Imola lap 5): 16:03 **lap 2 is now 468.133 s**, and that is the time the lap was
#: recorded at — `session.json` says `468.132867` for it. The 0.272 s it used to lose was a pause the
#: `lap_dist_m` channel manufactured: 2.29 m covered across a 0.272 s hole at 247 km/h, with 5 stale
#: samples inside the hole, so the pair of kept rows looked like a stall although the recorder had
#: written every frame. Same rule as Imola lap 5 (13.396 s), which is why it moves with it.
#:
#: 2026-11-30 (G16b, rig check §3): the **shown time** column is now the recorded lap time on every
#: lap, not only on a lap whose rows are a fragment — 11:34 lap 2 is 511.360 s (the rows' clock was
#: 494.573 s after the 16.786 s the car stood still for), 16:03 lap 8 is 511.489 s (not the 4 410.679 s
#: the rows span), lap 7 is 687.135 s and lap 12 is 822.692 s (not the 489.922 / 485.933 s the rows
#: kept). The **delta** column and `driven_s` are untouched: the comparison is still measured on the
#: rows' clock, which is the only one that can be aligned with distance.
CLEAN_LAPS = [
    (1, "out", False, 504.795, None, 25091.9, 493.226, 227),
    (2, "timed", True, 511.360, 12.373, 25389.4, 494.573, 0),
    (3, "timed", True, 482.200, 0.0, 25387.4, 482.200, 0),
    (4, "in", True, 25.329, None, 836.1, 25.329, 0),
]
#: What the 16:03 drive's page showed with the new cut, measured on **the repository's copy** of it
#: (13 recorded laps, 14 reported, reference lap 10): 254.711 / 468.133 / 471.595 / 469.913 /
#: 482.045 / 550.660 / 687.135 / 511.489 / 453.280 / 452.920 / 457.741 / 822.692 / 498.179 s; the
#: in-lap cut to 248.664 s, lap 7 to 489.922 s, lap 8 to 4 410.679 s and lap 12 to 485.933 s.
#:
#: v0.4.0 (G19) does not pin them. The rig's copy of the same drive is the same recording with four
#: more laps after these (17 recorded, and its fastest valid lap is still lap 10 at 452.920 s), and a
#: copy the driver deletes a lap from moves the reference and every gap behind it — so a table of
#: numbers fails a test the driver never broke. `_check_the_drive_is_not_moved` below makes the same
#: statement as a relation between the page and the recording, and it holds on all three copies.


def _check_drive(folder: Path, expected: list[tuple], reference: int) -> None:
    report = build_report(folder)
    by_number = {lap["number"]: lap for lap in report["laps"]}
    assert sorted(by_number) == [row[0] for row in expected]
    for number, lap_type, valid, time_s, delta, span, driven, dropped in expected:
        lap = by_number[number]
        assert (lap["type"], lap["valid"]) == (lap_type, valid), number
        assert lap["time_s"] == pytest.approx(time_s, abs=0.002), number
        assert lap["driven_s"] == pytest.approx(driven, abs=0.002), number
        assert lap["distance_m"] == pytest.approx(span, abs=0.2), number
        if delta is None:
            assert lap["delta_s"] is None, number
        else:
            assert lap["delta_s"] == pytest.approx(delta, abs=0.002), number
        assert lap["coverage"] is not None, number
    # the reference lap is the one the page chose before G7
    assert report["reference_lap"] == reference


@needs_real
def test_the_1134_drive_is_untouched_by_the_new_cut() -> None:
    _check_drive(CLEAN, CLEAN_LAPS, 3)


@needs_real
def test_the_1603_drive_is_untouched_by_the_new_cut() -> None:
    """The crash/restart/pit drive: the cut moved none of the drive's own numbers (G19)."""
    _check_the_drive_is_not_moved(CRASH)


# ------------------------------------------------------------------------------------------------
# G19: the same claim as a relation, so it holds on the driver's copy of the drive as well
# ------------------------------------------------------------------------------------------------
def _recorded(folder: Path) -> dict[int, dict]:
    """The drive's own lap list: `session.json`'s laps, by the number the recording gave them."""
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    return {int(lap["number"]): lap for lap in (meta.get("laps") or [])}


def _fastest_valid(recorded: dict[int, dict]) -> int:
    """The number of the drive's fastest valid flying lap — the lap the page compares against."""
    timed = [(float(lap["time_s"]), number) for number, lap in recorded.items()
             if lap.get("valid") and lap.get("type") == "timed" and lap.get("time_s")]
    assert timed, f"the drive records no valid timed lap: {sorted(recorded)}"
    return min(timed)[1]


def _check_the_drive_is_not_moved(folder: Path) -> None:
    """Every number the page shows for this drive is the drive's own number (G7 + G16b + G19).

    A relation between `analysis.report.build_report` and the recording, so it is true on the
    repository's 13-lap copy, on the rig's 17-lap copy of the same drive, and on a copy the driver
    deleted a lap from:

    * one row per recorded lap, and the game's verdict on a lap is the verdict it wrote down;
    * the **shown time** is the time the lap was recorded at (G16b), never the clock of its rows;
    * the rows' clock is that lap, plus or minus the pause the car stood still for, minus whatever
      a cut took out — and the distance is the lap's own coverage of the drive's own track length;
    * a **gap** exists for a flying lap that drove the track, and it is that lap's row clock minus
      the reference's (G16b: the comparison is measured on the rows' clock);
    * the reference is the drive's fastest valid lap — so deleting that lap moves the reference and
      every gap behind it, which is what the driver expects and not a test failure.
    """
    report = build_report(folder)
    recorded = _recorded(folder)
    laps = {lap["number"]: lap for lap in report["laps"]}
    assert sorted(laps) == sorted(recorded), "the report shows one row per recorded lap"
    track = float(report["track_length_m"])
    reference = report["reference_lap"]
    assert reference == _fastest_valid(recorded), "the reference is the drive's fastest valid lap"
    assert laps[reference]["delta_s"] == pytest.approx(0.0, abs=0.002)
    for number, lap in sorted(laps.items()):
        recorded_time = float(recorded[number]["time_s"])
        assert lap["type"] in ("out", "in", "timed"), number
        assert lap["valid"] == bool(recorded[number].get("valid")), number
        assert lap["time_s"] == pytest.approx(recorded_time, abs=0.002), number
        assert lap["session_time_s"] == pytest.approx(recorded_time, abs=0.002), number
        # G16b: the rows' clock is the recorded lap plus or minus the pause the car stood still
        # for (inside the kept rows on lap 2, outside them on lap 8), minus whatever a cut took
        # out. A lap whose rows do cover the track is within a second of that, so a cut that ate
        # the lap would show here.
        pause = lap.get("pause_s") or 0.0
        assert lap["coverage"] is not None and 0 < lap["coverage"] <= 1.001, number
        assert 0 < lap["driven_s"] <= recorded_time + pause + 0.002, number
        if lap["coverage"] >= 0.999:
            assert lap["driven_s"] >= recorded_time - pause - 1.0, number
        assert lap["coverage"] == pytest.approx(lap["distance_m"] / track, abs=0.001), number
        if lap["delta_s"] is not None:
            assert lap["delta_s"] == pytest.approx(lap["driven_s"]
                                                  - laps[reference]["driven_s"], abs=0.002), number
    # a gap exists for a flying lap that drove the track — the game's verdict does not remove it
    # (lap 13 keeps its 44.878 s: the page shows an invalid lap's gap, with its reason beside it),
    # and a fragment, a pit lap or an in-lap has none
    compared = {number for number, lap in laps.items() if lap["delta_s"] is not None}
    assert compared, "no lap of the drive is compared"
    assert compared == {number for number, lap in laps.items()
                        if lap["type"] == "timed" and (lap["coverage"] or 0.0) >= 0.99}, compared


@needs_real
def test_the_real_cuts_are_still_the_real_restarts() -> None:
    """The pit-box jumps are cut, and nothing else is: the three laps whose rows are dropped."""
    meta, traces = timeloss.load_session(CLEAN)
    by_number = {trace.number: trace for trace in traces}
    assert by_number[1].s0 == pytest.approx(297.60, abs=0.01)   # the pit box, after the 574 m jump
    assert by_number[1].span_m > 25_000

    meta, traces = timeloss.load_session(CRASH)
    by_number = {trace.number: trace for trace in traces}
    assert by_number[7].dropped_rows > 9_000                    # the 10 219 m restart
    assert by_number[12].dropped_rows > 15_000                  # 550 m and 16 126 m
    for number in (3, 4, 9, 10, 11):
        assert by_number[number].dropped_rows <= 1, number       # clean laps keep every row


@needs_real
def test_a_paused_lap_shows_the_recorded_time_and_the_pause_beside_it() -> None:
    """11:34 lap 2 stands still for 16.786 s. G16b: the time column is the recorded 511.360 s — the
    number History prints and the number the recording wrote down — and the pause is a note beside
    it. Until v0.3.7 the page printed the rows' clock, 494.573 s, which is the smaller number and not
    the lap. The rows' clock is kept (`driven_s`) because that is what the gap is measured on."""
    meta, traces = timeloss.load_session(CLEAN)
    lap2 = {trace.number: trace for trace in traces}[2]
    assert lap2.recorded_s == pytest.approx(511.360, abs=0.01)
    assert lap2.driven_s == pytest.approx(494.573, abs=0.01)
    assert lap2.pause_s == pytest.approx(16.786, abs=0.01)
    report = build_report(CLEAN)
    shown = next(lap for lap in report["laps"] if lap["number"] == 2)
    assert shown["time_s"] == pytest.approx(511.360, abs=0.002)
    assert shown["session_time_s"] == pytest.approx(511.360, abs=0.002)
    assert shown["driven_s"] == pytest.approx(494.573, abs=0.002)
    assert shown["pause_s"] == pytest.approx(16.786, abs=0.01)
    assert "paused for 16.8 s inside this lap" in (shown["time_note"] or "")
    assert shown["coverage"] > 0.99
    # the comparison does not move: it is measured on the rows' clock, with the pause out of it
    assert shown["delta_s"] == pytest.approx(12.373, abs=0.002)


@needs_real
def test_the_facts_scan_and_the_parsed_lap_agree_on_the_cut() -> None:
    """`scan_facts` cuts with the same evidence as `from_rows` (it reads `speed_kmh` for it)."""
    for folder in (CLEAN, CRASH):
        meta, traces = timeloss.load_session(folder)
        facts, furthest = timeloss.session_facts(folder)
        by_number = {trace.number: trace for trace in traces}
        assert set(facts) == set(by_number)
        for number, trace in by_number.items():
            fact = facts[number]
            assert fact.span_m == pytest.approx(trace.span_m, abs=1e-6), number
            assert fact.driven_s == pytest.approx(trace.driven_s, abs=1e-6), number
            assert fact.recorded_s == pytest.approx(trace.recorded_s, abs=1e-6), number
            assert fact.lap_time_s == pytest.approx(trace.lap_time_s, abs=1e-6), number
