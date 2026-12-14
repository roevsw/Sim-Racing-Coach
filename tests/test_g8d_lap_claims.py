"""G8d + the History/Report type + the negative gap — what a lap's recorded numbers may claim.

Three defects from the 2026-11-30 rig check (§4, FIX-LIST G8d and the note under G9), all about a
number on the page that the recording cannot support:

* **G8d — a folder written by any version must never show a sub-second lap as a valid timed lap or as
  the best lap.** The OLD SimHub folder `.scratch/old/sessions/2026-11-29_1604_…nurburgring…` writes
  lap files `lap_011.csv` and `lap_013.csv` with **two rows each** (a wrap at the line, then the
  session stopped) and `session.json` calls them `valid: true, type: "timed"` at **0.022318 s** and
  **0.040654 s**. The page showed lap 11 as the ★ best lap, gave every other lap `+452.838 s` against
  it, and the analysis then read "lap 7 vs lap None … No corner analysis".
* **History and Report disagree.** History printed the native Imola lap 1 as `timed` (read straight
  out of `session.json`); the Report typed the same lap `out`, because it began in the pit box at
  28 m (G8a). Two answers for one lap is a bug whichever one is right.
* **The negative gap.** Monza SimHub lap 23 printed `timed 77.278, −28.679` against a 105.957 s
  best — an invalid partial lap claiming to be 28.7 s *faster* than the best lap of its own session.

The rules, and where they live (`laps/classify.py`, one implementation for every page):

* **the physical floor** — a lap's *average* speed cannot exceed its top speed, so a whole lap of a
  track of length L cannot take less than `L / PLAUSIBLE_MAX_KMH`. 400 km/h is a ceiling on any car
  in Automobilista 2 (the fastest, the Formula Ultimate, does about 360), so the floor is a *lower*
  bound with margin and can only misjudge a car averaging over 400 km/h. Measured top speeds on the
  recordings in the repository: 297.5..297.9 km/h on the three Nordschleife drives, 246.2 km/h on both
  Imola drives. The Nordschleife floor is 228.505 s; lap 11's 0.022 s is not a lap of any track.
* **one authority for type and validity** — `laps.read.classify_folder` answers it from the rows (a
  `lean=True` read of the channels those two need, so History can ask for every session), and
  `classify.stated_lap` adds the two claims the recorded numbers cannot support (an impossible time,
  rows that cover a fraction of the lap). `core.session.summary()` serves that answer in
  `lap_details`; `analysis.report`'s lap table already asks the same reader
  (`_read_folder_facts`), which is what makes the two pages agree.
* **no gap without a comparable lap** — `classify.delta_to_best` withholds the number when the lap is
  not a whole timed lap of the same session: an impossible time, rows covering a fraction, a lap the
  report already flags (`not_a_lap`), or a lap more than `SESSION_BEST_SLACK` faster than the best
  (no whole lap of one session can be). A whole lap the game invalidated keeps its gap — the report
  compares those corner by corner, and +43 s on a crash lap is information, not a lie.

The two real folders are skipped when they are not on the machine; the Monza-shaped folder is
**synthetic** and says so (the repository has no Monza recording).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from real_drives import drive, needs

from analysis.report import build_report
from core.session import summary
from laps import classify
from laps.read import classify_folder

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
OLD = drive("2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3")
IMOLA = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
CLEAN = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
CRASH = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
SIMHUB_IMOLA = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")

needs_old = needs(OLD, "the old SimHub 16:04 folder")
needs_imola = needs(IMOLA, "the native Imola recording")
needs_rig = needs(CLEAN, "the 2026-11-29 11:34 recording")

NORD_LENGTH_M = 25_389.482421875
IMOLA_LENGTH_M = 4_912.52
MONZA_LENGTH_M = 5_793.0
MONZA_BEST_S = 105.957
MONZA_LAP_23_S = 77.278


def _meta(folder: Path) -> dict:
    return json.loads((folder / "session.json").read_text(encoding="utf-8-sig"))


def _best_by_the_old_rule(meta: dict) -> float | None:
    """What `summary()["best_lap_s"]` answered before this release — the number that must not move.

    A timed, valid lap with no reason, less the old "under half the longest is a fragment" rule.
    """
    timed = [lap for lap in meta.get("laps", [])
             if lap.get("type") == "timed" and lap.get("valid") and lap.get("reason") is None
             and isinstance(lap.get("time_s"), (int, float))]
    times = [lap["time_s"] for lap in timed]
    if len(times) > 1 and max(times) > 0:
        times = [time for time in times if time >= 0.5 * max(times)] or times
    return min(times) if times else None


# ------------------------------------------------------------------------------------------------
# the rules themselves — no fixture needed
# ------------------------------------------------------------------------------------------------


def test_the_floor_is_a_lap_length_over_a_plausible_top_speed() -> None:
    """`L / 400 km/h` — and an unknown length is unknown, never a zero (§13 D1)."""
    assert classify.PLAUSIBLE_MAX_KMH == 400.0
    assert classify.plausible_lap_floor_s(NORD_LENGTH_M) == pytest.approx(228.5053, abs=1e-3)
    assert classify.plausible_lap_floor_s(IMOLA_LENGTH_M) == pytest.approx(44.2127, abs=1e-3)
    assert classify.plausible_lap_floor_s(0.0) is None
    assert classify.plausible_lap_floor_s(0.0) is not None or classify.plausible_lap_floor_s(0) is None
    assert classify.plausible_lap_floor_s(None) is None
    # the real Nordschleife lap times sit far above the floor, so the rule cannot touch them
    for lap_s in (452.860439, 482.199635, 504.794978, 689.017713):
        assert classify.impossible_lap_time(lap_s, NORD_LENGTH_M) is None


def test_a_sub_second_recorded_time_cannot_be_a_whole_lap() -> None:
    """The measurement the page prints, with the numbers it is made of — not just a verdict."""
    evidence = classify.impossible_lap_time(0.022318, NORD_LENGTH_M)
    assert evidence is not None
    assert evidence["min_s"] == pytest.approx(228.505, abs=1e-3)
    assert evidence["time_s"] == pytest.approx(0.022)
    assert evidence["implied_kmh"] > 1_000_000          # what 25 km in 0.022 s would need
    assert evidence["max_kmh"] == 400.0
    assert "cannot be a lap of 25,389.5 m" in evidence["why"]
    assert "at least 228.5 s" in evidence["why"]
    # nothing is claimed without a length, a time, or below the floor
    assert classify.impossible_lap_time(0.022318, 0.0) is None
    assert classify.impossible_lap_time(None, NORD_LENGTH_M) is None
    assert classify.impossible_lap_time(0.0, NORD_LENGTH_M) is None
    assert classify.impossible_lap_time(228.6, NORD_LENGTH_M) is None


def test_a_sub_second_lap_is_never_a_valid_timed_lap_or_the_best() -> None:
    """The old SimHub folder's two rows, as `session.json` states them, through the rule."""
    fragment = {"number": 11, "time_s": 0.022318, "type": "timed", "valid": True}
    stated = classify.stated_lap(fragment, track_length_m=NORD_LENGTH_M)
    assert (stated.type, stated.valid, stated.usable, stated.comparable) == ("in", False, False, False)
    assert stated.time_s == pytest.approx(0.022318)     # the recorded number is kept, not hidden
    assert stated.why_not and "cannot be a lap of 25,389.5 m" in stated.why_not
    good = {"number": 10, "time_s": 452.860439, "type": "timed", "valid": True}
    assert classify.stated_lap(good, track_length_m=NORD_LENGTH_M).usable is True
    best = classify.best_stated_lap([good, fragment], track_length_m=NORD_LENGTH_M)
    assert best is not None and best.number == 10 and best.time_s == pytest.approx(452.860439)
    # ... and the same lap in a folder that carries no length cannot be ruled out by this rule
    unknown = classify.stated_lap(fragment, track_length_m=0.0)
    assert unknown.usable is True        # no length is not evidence (§13 D1); the rows rule still is


def test_no_gap_is_printed_for_a_lap_that_is_not_comparable() -> None:
    """The "vs best" column: a whole lap carries a gap, anything else carries `None`."""
    best = MONZA_BEST_S
    monza_lap_23 = {"number": 23, "type": "timed", "valid": False, "time_s": MONZA_LAP_23_S}
    # the shape the report builds: 73 % of the track covered, invalid, 28.7 s "faster" than the best
    assert classify.delta_to_best({**monza_lap_23, "coverage": 0.729}, best,
                                  track_length_m=MONZA_LENGTH_M) is None
    # the same lap without a coverage number (a folder whose rows are gone): the session-relative
    # rule catches it, because no whole lap of one session is 27 % faster than that session's best
    assert classify.delta_to_best(monza_lap_23, best, track_length_m=MONZA_LENGTH_M) is None
    # an out-lap has no gap (it includes the pit lane), and neither has a lap the report refuses
    assert classify.delta_to_best({"number": 1, "type": "out", "valid": False, "time_s": 96.5,
                                   "coverage": 0.31}, best, track_length_m=MONZA_LENGTH_M) is None
    assert classify.delta_to_best({"number": 7, "type": "timed", "valid": True, "time_s": 130.0,
                                   "coverage": 1.0, "not_a_lap": "the recording stood still"},
                                  best, track_length_m=MONZA_LENGTH_M) is None
    # an impossible time never carries a gap either, and neither does a best that is impossible
    assert classify.delta_to_best({"number": 11, "type": "timed", "valid": True, "time_s": 0.022},
                                  452.86, track_length_m=NORD_LENGTH_M) is None
    assert classify.delta_to_best({"number": 4, "type": "timed", "valid": True, "time_s": 121.016,
                                   "coverage": 1.0}, 0.022, track_length_m=IMOLA_LENGTH_M) is None
    # a WHOLE-lap gap is still printed, invalid lap or not: +10.729 s on native Imola lap 2 (a crash
    # the report compares corner by corner) must not disappear
    assert classify.delta_to_best({"number": 2, "type": "timed", "valid": False, "time_s": 129.594695,
                                   "coverage": 0.994}, 118.865951,
                                  track_length_m=IMOLA_LENGTH_M) == pytest.approx(10.729, abs=5e-4)
    # and the reference itself is 0.000, not `None`
    assert classify.delta_to_best({"number": 3, "type": "timed", "valid": True, "time_s": 118.865951,
                                   "coverage": 1.0, "reference": True}, 118.865951,
                                  track_length_m=IMOLA_LENGTH_M) == 0.0


# ------------------------------------------------------------------------------------------------
# the real old SimHub folder — G8d
# ------------------------------------------------------------------------------------------------


@needs_old
def test_the_old_folder_still_claims_its_two_row_laps_and_the_rule_takes_them_away() -> None:
    """`session.json` is left alone; the *statement* is what changes, and it says why."""
    meta = _meta(OLD)
    written = {lap["number"]: lap for lap in meta["laps"]}
    assert written[11]["valid"] is True and written[11]["type"] == "timed"
    assert written[11]["time_s"] == pytest.approx(0.022318, abs=1e-6)
    assert written[13]["time_s"] == pytest.approx(0.040654, abs=1e-6)

    entry = summary(OLD)
    details = {row["number"]: row for row in entry["lap_details"]}
    for number in (11, 13):
        assert details[number]["type"] == "in"
        assert details[number]["valid"] is False
        assert details[number]["usable"] is False
        assert details[number]["comparable"] is False
        assert details[number]["possible"] is False
        assert details[number]["why_not"] and "cannot be a lap of 25,389.5 m" in details[number]["why_not"]
        # the number the file recorded and the sentence that explains it both stay on the page
        assert details[number]["time_s"] == pytest.approx(written[number]["time_s"], abs=1e-6)
    # the laps that ARE laps are untouched
    assert details[10]["type"] == "timed" and details[10]["valid"] is True
    assert details[10]["usable"] is True


@needs_old
def test_the_old_folder_best_lap_is_a_real_lap() -> None:
    """Lap 10 (452.860 s), not the 0.022 s two-row "lap" the page used to mark ★."""
    entry = summary(OLD)
    assert entry["best_lap_s"] == pytest.approx(452.860439, abs=1e-6)
    assert entry["best_lap"] is not None and entry["best_lap"]["number"] == 10
    assert entry["best_lap"]["type"] == "timed" and entry["best_lap"]["valid"] is True
    # the reader is the source, not the file's own claim
    assert entry["lap_source"] == "reader" and entry["best_source"] == "reader"
    # and the number the old rule produced (the fragment filter) is unchanged
    assert entry["best_lap_s"] == pytest.approx(_best_by_the_old_rule(_meta(OLD)), abs=1e-9)


@needs_old
def test_the_report_hook_picks_a_real_lap_from_the_same_file() -> None:
    """`reference_lap` in `analysis/report.py` is one line (`best_stated_entry`), and it is right.

    `analysis/report.py` was changed elsewhere this release, so the rule is delivered as the function this
    test pins and the hook is named in the release's report. It reads the same `session.json` the
    broken page read, and returns lap 10 instead of the 0.022 s lap 11.
    """
    meta = _meta(OLD)
    best = classify.best_stated_entry(meta["laps"], track_length_m=meta["track_length_m"])
    assert best is not None
    assert best["number"] == 10 and best["time_s"] == pytest.approx(452.860439, abs=1e-6)
    # the length is the precondition, and it must be passed: `session.json` carries it
    # (25 389.482 m here), and with no length the rule declines to rule (§13 D1) instead of guessing
    assert meta["track_length_m"] == pytest.approx(NORD_LENGTH_M, abs=1e-3)
    assert classify.best_stated_entry(meta["laps"], track_length_m=0.0)["number"] == 11


@needs_old
def test_the_old_folder_is_classified_from_the_rows_it_has() -> None:
    """No `raw.csv.gz` in this folder: five lap files, nine laps with none, and no renaming."""
    verdicts = classify_folder(OLD, lean=False)
    assert verdicts.track_length_m == pytest.approx(NORD_LENGTH_M, abs=1e-3)
    types = verdicts.types()
    recorded = set(types)
    assert recorded == set(range(1, 15))        # every recorded lap is reported, once
    assert types[10] == "timed" and types[12] == "timed"
    assert types[11] == "in" and types[13] == "in"
    # lap 11's own rows are two: there is no lap to classify, and that is not a guess
    assert verdicts.spans.get(11, 0.0) < NORD_LENGTH_M


# ------------------------------------------------------------------------------------------------
# the real Imola folder — History and the Report must print the same type
# ------------------------------------------------------------------------------------------------


@needs_imola
def test_history_and_the_report_give_a_lap_the_same_type() -> None:
    """The defect in one line: `session.json` says `timed`, the Report says `out`, History must too."""
    written = {lap["number"]: lap for lap in _meta(IMOLA)["laps"]}
    assert written[1]["type"] == "timed"        # what the recorder wrote, and what History used to show
    history = {row["number"]: row for row in summary(IMOLA)["lap_details"]}
    report = {lap["number"]: lap for lap in build_report(IMOLA)["laps"]}
    assert history[1]["type"] == "out" and history[1]["valid"] is False
    for number, row in report.items():
        if number not in history:
            continue
        assert (history[number]["type"], bool(history[number]["valid"])) == (
            row["type"], bool(row["valid"])), f"lap {number}: History {history[number]} vs Report {row}"
    # the G8a evidence stays: the lap began in the pit box at 28 m, and it is still the first lap
    assert history[1]["coverage"] == pytest.approx(0.312, abs=0.01)


@needs_imola
def test_the_native_imola_best_lap_did_not_move() -> None:
    """Lap 3 at 118.866 s — the number the rig already verified, from the reader this time."""
    entry = summary(IMOLA)
    assert entry["best_lap_s"] == pytest.approx(118.865951, abs=1e-6)
    assert entry["best_lap"] is not None and entry["best_lap"]["number"] == 3
    assert entry["best_lap_s"] == pytest.approx(_best_by_the_old_rule(_meta(IMOLA)), abs=1e-9)
    # lap 5 is the G7 lap: it is a whole timed lap, and this module must not stand in its way
    details = {row["number"]: row for row in entry["lap_details"]}
    assert details[5]["type"] == "timed" and details[5]["valid"] is True
    assert details[5]["usable"] is True and details[5]["coverage"] == 1.0


@needs_rig
@pytest.mark.parametrize("folder", [CLEAN, CRASH, SIMHUB_IMOLA])
def test_the_history_best_lap_did_not_move_on_any_real_recording(folder: Path) -> None:
    """The one number History already showed: the same value, now chosen through the reader."""
    if not (folder / "session.json").is_file():
        pytest.skip(f"{folder.name} is not in this checkout")
    entry = summary(folder)
    assert entry["best_lap_s"] == pytest.approx(_best_by_the_old_rule(_meta(folder)), abs=1e-6)


@needs_rig
@pytest.mark.parametrize("folder", [CLEAN, CRASH, OLD, IMOLA])
def test_the_lean_read_agrees_with_the_full_one(folder: Path) -> None:
    """History's cheap read answers what the Report's full read answers — type and validity.

    This is the whole licence for `classify_folder(lean=True)`: it exists because History cannot
    afford the full read for every session, so it must not be a *different* answer. It is checked on
    every real folder here, damaged 16:03 stream included.
    """
    if not (folder / "session.json").is_file():
        pytest.skip(f"{folder.name} is not in this checkout")
    full = classify_folder(folder, lean=False, use_cache=False)
    lean = classify_folder(folder, lean=True, use_cache=False)
    full_types, lean_types = full.types(), lean.types()
    full_valid, lean_valid = full.validity(), lean.validity()
    assert lean_types == full_types
    assert lean_valid == full_valid


# ------------------------------------------------------------------------------------------------
# the Monza shape — a synthetic folder, because the repository has no Monza recording
# ------------------------------------------------------------------------------------------------

MONZA_AVERAGE_KMH = MONZA_LENGTH_M / MONZA_BEST_S * 3.6      # 196.9 km/h: the best lap's pace


def _monza_rows(total_s: float, end_m: float, *, invalid_last: bool = False,
                step_s: float = 0.05) -> list[dict]:
    """A synthetic lap at one constant speed: `speed_kmh` and `lap_dist_m` agree by construction."""
    speed_ms = MONZA_AVERAGE_KMH / 3.6
    count = int(round(total_s / step_s)) + 1
    rows = []
    for index in range(count):
        rows.append({
            "t_s": round(index * step_s, 6),
            "lap_dist_m": round(min(end_m, index * step_s * speed_ms), 3),
            "speed_kmh": round(MONZA_AVERAGE_KMH, 3),
            "throttle": 1.0, "brake": 0.0, "gear": 5, "rpm": 9000.0,
            "lap_valid": 0 if invalid_last and index == count - 1 else 1,
        })
    return rows


def _monza_folder(root: Path) -> Path:
    """The shape the rig measured on `…_2140_…monza…-low-d-2`: a best lap and lap 23.

    Lap 23 is what the page printed as `timed 77.278, −28.679` against a 105.957 s best: 77.278 s is
    73 % of the best lap's time and its rows stop at 4 224 m of 5 793 m — the same pace, a lap that
    never finished. **This folder is synthetic**: no Monza recording is in the repository.
    """
    from core.csvio import write_csv

    folder = root / "2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d-2"
    (folder / "laps").mkdir(parents=True)
    (folder / "session.json").write_text(json.dumps({
        "game": "AMS2", "track": "Monza", "layout": "Monza_GP",
        "car": "Formula HiTech Gen1 Model3", "car_class": "F-Hitech_Gen1",
        "date_utc": "2026-11-29T21:40:00Z", "source": "simhub", "sample_hz": 20.0,
        "track_length_m": MONZA_LENGTH_M, "format_version": 1,
        "laps": [
            {"number": 12, "time_s": MONZA_BEST_S, "sector_times_s": [], "valid": True,
             "type": "timed", "conditions": {"label": "dry"}},
            {"number": 23, "time_s": MONZA_LAP_23_S, "sector_times_s": [], "valid": False,
             "type": "timed", "reason": "crashed", "conditions": {"label": "dry"}},
        ],
    }), encoding="utf-8")
    whole = _monza_rows(MONZA_BEST_S, MONZA_LENGTH_M)
    write_csv(folder / "laps" / "lap_012.csv", list(whole[0]), whole)
    partial = _monza_rows(MONZA_LAP_23_S, 4_224.0, invalid_last=True)
    write_csv(folder / "laps" / "lap_023.csv", list(partial[0]), partial)
    return folder


def test_the_monza_shape_carries_no_gap_for_a_lap_that_never_finished(tmp_path: Path) -> None:
    folder = _monza_folder(tmp_path)
    entry = summary(folder)
    details = {row["number"]: row for row in entry["lap_details"]}
    assert entry["best_lap_s"] == pytest.approx(MONZA_BEST_S, abs=1e-6)
    assert entry["best_lap"] is not None and entry["best_lap"]["number"] == 12
    assert details[23]["type"] == "in"                       # 73 % of the lap is not a lap
    assert details[23]["valid"] is False
    assert details[23]["comparable"] is False
    assert details[23]["coverage"] == pytest.approx(0.729, abs=0.01)
    # the number the report puts in "vs best" for that lap is nothing at all
    assert classify.delta_to_best(details[23], entry["best_lap_s"],
                                  track_length_m=MONZA_LENGTH_M) is None
    # ... and the report's own table agrees: lap 23 is an in-lap, the best is lap 12
    report = build_report(folder)
    rows = {lap["number"]: lap for lap in report["laps"]}
    assert report["reference_lap"] == 12
    assert rows[23]["type"] == "in" and rows[23]["delta_s"] is None
    assert rows[12]["reference"] is True and rows[12]["delta_s"] == 0.0
    # the comparison graphs refuse it as well, with the same sentence
    from analysis import series

    series.clear_cache()
    refused = series.delta_series(folder, lap=23)
    assert refused.available is False and refused.reason and "73 %" in refused.reason
    assert series.delta_series(folder, lap=12).available is True


@needs_imola
def test_a_build_without_the_reader_still_lists_its_sessions() -> None:
    """The last net: `summary()` without `/laps` must not raise, and must say the answer is weaker."""
    from core.session import _summary_from_claims

    entry = _summary_from_claims(IMOLA)
    assert entry["best_lap_s"] == pytest.approx(118.865951, abs=1e-6)
    assert entry["lap_source"] == "session.json" and entry["best_source"] == "session.json"
    assert entry["best_lap"] is None
    details = {row["number"]: row for row in entry["lap_details"]}
    assert len(details) == 9
    assert details[1]["type"] == "timed"          # the file's claim, named as such
    assert details[1]["usable"] is False and details[1]["readable"] is False


def test_a_folder_with_no_rows_still_reports_the_number_its_file_claims(tmp_path: Path) -> None:
    """A missing lap file is an unknown, not an invalidity: History keeps the recorded best."""
    folder = tmp_path / "only-a-session-json"
    folder.mkdir()
    (folder / "session.json").write_text(json.dumps({
        "game": "AMS2", "track": "Monza", "layout": "Monza_GP", "track_length_m": MONZA_LENGTH_M,
        "format_version": 1,
        "laps": [
            {"number": 12, "time_s": MONZA_BEST_S, "type": "timed", "valid": True},
            {"number": 23, "time_s": MONZA_LAP_23_S, "type": "timed", "valid": False,
             "reason": "crashed"},
        ],
    }), encoding="utf-8")
    entry = summary(folder)
    details = {row["number"]: row for row in entry["lap_details"]}
    assert entry["lap_source"] == "session.json"
    assert entry["best_source"] == "session.json"
    assert entry["best_lap_s"] == pytest.approx(MONZA_BEST_S, abs=1e-6)
    assert details[23]["usable"] is False and details[23]["readable"] is False
    assert details[12]["usable"] is False        # nothing was read, so nothing is compared
    # a valid claim with no rows keeps the recording's number: the reader cannot overrule it, and
    # `best_source` says the number came from the file rather than from a lap the analysis opened
    assert details[12]["type"] == "timed" and details[12]["valid"] is True
