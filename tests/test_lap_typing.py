"""G3 + G4 + C2 — lap typing and the words the coach uses.

Three findings from the v0.3.4 rig check (§4), all on the driver's 28-lap Monza drive:

* **G4** — a lap containing a long pause still read `timed, valid`: lap 22 is 291.955 s with 171 s
  of standstill, lap 7 is 2 183 s with 2 056 s. A lap time measured across a menu is not a lap time.
* **C2** — the pit laps carried `invalid – pit entry` / `invalid – pit exit` and were still typed
  `timed`, so they counted as flying laps everywhere that reads `type`.
* **G3** — a mistake that happened on many laps was never summarised, and "what happened" said
  `high off track at 2151 m` where the track now has names (`ran wide at Roggia`).

The Monza session is not in the repository (it is on the rig), so its cases here are the *patterns*
the rig measured — a 171 s standstill, an off-track at 2 151 m, a 9-of-20 repeat at Lesmo 1 — run
against the shipped Monza corner table, whose anchor the rig measured (FIX-LIST L8). The two real
Nordschleife drives in `.scratch/rig` are the end-to-end evidence, and the tests that use them are
skipped when the recordings are absent.

Rules these tests exist for: nothing is hidden, everything is labelled; a missing value is empty,
never zero; and a name that means one place on the track is used everywhere.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from real_drives import drive, needs, require, require_stream

from analysis import mistakes
from analysis.report import apply_folder_facts, build_report
from laps import classify
from laps import read as laps_read

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
CLEAN = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
CRASH = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
NORD_LENGTH_M = 25_389.482421875

needs_clean = needs(CLEAN, "the 2026-11-29 11:34 recording")
needs_crash = needs(CRASH, "the 2026-11-29 16:03 recording")


# ------------------------------------------------------------------------------------------------
# fixtures
# ------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def crash_report(shared_report) -> dict:
    """The 16:03 drive's report, from the session's pool: one build however many modules ask.

    `test_what_happened.py` and `test_g8.py` ask for the same drive, and before v0.3.35 each of the
    three modules paid `build_report` again (`tests/RIG-SET.md` §9: three builds of one drive's
    report). `shared_report` is keyed on the folder, so the second and third askers get this object.
    """
    require(CRASH, "the 2026-11-29 16:03 recording")
    return shared_report(CRASH)


@pytest.fixture(scope="module")
def crash_verdicts(shared_verdicts) -> laps_read.FolderVerdicts:
    require(CRASH, "the 2026-11-29 16:03 recording")
    return shared_verdicts(CRASH)          # the report fixture reads the same folder: one build


@pytest.fixture(scope="module")
def clean_verdicts(shared_verdicts) -> laps_read.FolderVerdicts:
    require(CLEAN, "the 2026-11-29 11:34 recording")
    return shared_verdicts(CLEAN)


def _table(game: str, track: str, layout: str):
    from analysis import names
    table = names.load(game, track, layout)
    return table if table.available else None


@pytest.fixture(scope="module")
def nordschleife():
    table = _table("AMS2", "Nurburgring_2020", "Nordschleife_2025_24hr")
    if table is None:
        pytest.skip("the Nordschleife corner table is not in this build")
    return table


@pytest.fixture(scope="module")
def monza():
    table = _table("AMS2", "Monza", "Monza_2020")
    if table is None:
        pytest.skip("the Monza table has no measured anchor in this build (FIX-LIST L8)")
    return table


# ------------------------------------------------------------------------------------------------
# the laps these tests are made of
# ------------------------------------------------------------------------------------------------
def driving_lap(*, gap_s: float = 0.0, at_m: float = 1_000.0, length: float = 4_300.0,
                speed_kmh: float = 90.0) -> list[dict]:
    """One lap's rows: a car driving the whole lap, with a `gap_s` standstill at `at_m`.

    The standstill is what a pause looks like in the file — the clock runs and the car does not
    move, while the speed channel keeps its last value (`laps.split.paused_seconds`).
    """
    step, speed = 0.05, speed_kmh / 3.6
    rows: list[dict] = []
    t, d, paused = 0.0, 0.0, False
    while d < length:
        rows.append({"t_s": round(t, 6), "lap_dist_m": round(d, 3), "speed_kmh": speed_kmh,
                     "lap_valid": 1, "in_pit": 0,
                     "terrain_fl": 0, "terrain_fr": 0, "terrain_rl": 0, "terrain_rr": 0})
        t += step
        if gap_s and not paused and d >= at_m:
            t += gap_s                     # the clock runs, the car does not move
            paused = True
            continue
        d += speed * step
    return rows


def stopped_lap(*, stop_s: float = 200.0, at_m: float = 100.0, length: float = 4_300.0,
                top_kmh: float = 90.0, ramp_s: float = 4.0) -> list[dict]:
    """One lap that is driven except for a real standstill of `stop_s` seconds at `at_m`.

    The car brakes to a stop over `ramp_s` and pulls away again the same way, because that is what
    a pit stop looks like: a step from 90 km/h to 0 would be a 2 000 km/h/s deceleration, which
    `laps.classify.infer_crash` reads — correctly — as an impact rather than a stop. `lap_valid` is
    0 throughout: the game invalidates a lap that enters the pit lane (measured, 16:03 drive lap 5).
    """
    step = 0.05

    rows: list[dict] = []
    t, d = 0.0, 0.0
    while d < at_m:                                   # drive up to the stop at top speed
        rows.append({"t_s": round(t, 6), "lap_dist_m": round(d, 3), "speed_kmh": top_kmh,
                     "lap_valid": 0, "in_pit": 0})
        t += step
        d += (top_kmh / 3.6) * step
    ramp = int(round(ramp_s / step))
    for k in range(1, ramp + 1):                      # brake to a stop
        speed = top_kmh * (1.0 - k / ramp)
        rows.append({"t_s": round(t, 6), "lap_dist_m": round(d, 3), "speed_kmh": speed,
                     "lap_valid": 0, "in_pit": 0})
        t += step
        d += (speed / 3.6) * step
    for _ in range(int(stop_s / step)):               # stand still in the box
        rows.append({"t_s": round(t, 6), "lap_dist_m": round(d, 3), "speed_kmh": 0.0,
                     "lap_valid": 0, "in_pit": 0})
        t += step
    for k in range(1, ramp + 1):                      # pull away again
        speed = top_kmh * (k / ramp)
        rows.append({"t_s": round(t, 6), "lap_dist_m": round(d, 3), "speed_kmh": speed,
                     "lap_valid": 0, "in_pit": 0})
        t += step
        d += (speed / 3.6) * step
    while d < length:
        rows.append({"t_s": round(t, 6), "lap_dist_m": round(d, 3), "speed_kmh": top_kmh,
                     "lap_valid": 0, "in_pit": 0})
        t += step
        d += (top_kmh / 3.6) * step
    return rows


def verdict_for(rows: list[dict], *, length: float = 4_300.0, **kwargs):
    return classify.classify_lap(rows, number=2, track_length_m=length, **kwargs)


# ------------------------------------------------------------------------------------------------
# G4 — a lap the recording stood still inside is not a lap time
# ------------------------------------------------------------------------------------------------
def test_a_lap_the_recording_stood_still_inside_is_not_timed_valid() -> None:
    """Monza lap 22's pattern: 171 s of standstill inside a lap the game called valid."""
    verdict = verdict_for(driving_lap(gap_s=171.0, at_m=2_000.0))
    assert verdict.type == "timed"             # the two crossings happened; the lap is real
    assert verdict.valid is False              # the time between them is not a lap time
    assert verdict.reason == "paused"
    assert verdict.usable is False             # never a reference, never in the pace
    assert verdict.label == "invalid – paused (the recording stood still for 171 s)"


def test_the_pause_is_measured_and_the_games_verdict_is_kept() -> None:
    """Nothing is invented and nothing is thrown away: the measurement and the flag both stay."""
    rows = driving_lap(gap_s=171.0, at_m=2_000.0)
    verdict = verdict_for(rows)
    stood = verdict.evidence["stood_still"]
    assert stood["s"] == pytest.approx(171.05, abs=0.1)
    assert stood["lap_dist_m"] == pytest.approx(2_000.0, abs=1.0)
    assert stood["threshold_s"] == classify.DEFAULT.stood_still_s
    assert stood["game_valid"] is True, "the game said valid; our statement must not hide that"
    assert verdict.evidence["longest_gap_s"] == pytest.approx(171.05, abs=0.1)


def test_a_short_pause_does_not_retype_the_lap() -> None:
    """The 11:34 drive's lap 2: a 16.5 s pause is measured and subtracted, not a new lap type."""
    verdict = verdict_for(driving_lap(gap_s=16.5, at_m=1_489.0))
    assert (verdict.type, verdict.valid, verdict.reason) == ("timed", True, None)
    assert verdict.usable is True
    assert verdict.evidence["longest_gap_s"] == pytest.approx(16.55, abs=0.1)


def test_a_long_standstill_in_the_pit_lane_keeps_the_pit_reason() -> None:
    """A specific verdict is not overruled by the stall, but the stall is still recorded.

    The 16:03 drive's lap 8 is exactly this: the car sat in the pit box for 3 940 s and the lap is
    the pit exit. The page says both — `invalid – pit exit` in the validity column and "the
    recording stood still for 3 938 s inside this lap" in the why column.
    """
    rows = stopped_lap(stop_s=200.0, at_m=100.0)
    for row in rows[len(rows) // 2:]:            # the game was paused half way through the stop
        row["t_s"] = round(row["t_s"] + 180.0, 6)
    verdict = verdict_for(rows, is_final=True)
    assert verdict.reason in ("pit_exit", "pit_entry"), verdict.evidence
    assert verdict.type == "out"
    assert verdict.valid is False
    assert verdict.evidence["longest_gap_s"] == pytest.approx(180.05, abs=0.2)
    assert verdict.label == "invalid – pit exit", "the pit lane says what kind of lap it is"


@needs_clean
def test_the_clean_drive_keeps_its_16_s_pause_lap_valid(clean_verdicts) -> None:
    """The real 11:34 drive: lap 2 pauses for 16.5 s and stays a valid timed lap."""
    # "reported lap 3 is recorded lap 2" is the stream's segmentation (F3 cut the restart into a
    # lap of its own); a converted drive has no stream, so there are four laps and no lap 3 to ask
    # about — rig check 2026-12-05 §10, a skip naming the drive and the shape, never a failure
    require_stream(CLEAN, "the 2026-11-29 11:34 recording")
    verdict = clean_verdicts.by_number()[3]          # reported lap 3 is recorded lap 2
    assert clean_verdicts.recorded_number(3) == 2
    assert (verdict.type, verdict.valid, verdict.reason) == ("timed", True, None)
    assert verdict.evidence["longest_gap_s"] < classify.DEFAULT.stood_still_s


@needs_crash
def test_the_crash_drives_pit_box_lap_records_its_3940_s_stall(crash_verdicts) -> None:
    """Measured, not guessed: recorded lap 8 jumped 3 940 s in the pit box."""
    recorded = {crash_verdicts.recorded_number(v.number): v for v in crash_verdicts.verdicts}
    verdict = recorded[8]
    assert verdict.evidence["longest_gap_s"] > 3_000.0
    assert verdict.type == "out"                 # it is the lap that left the pit box
    assert verdict.valid is False


# ------------------------------------------------------------------------------------------------
# C2 — a pit lap is `in` / `out`, never a flying lap
# ------------------------------------------------------------------------------------------------
@needs_crash
def test_a_pit_lap_is_typed_in_and_out_in_the_report(crash_report) -> None:
    """The folder's session.json says `timed` for records 5, 6 and 8; the report must not."""
    by_number = {lap["number"]: lap for lap in crash_report["laps"]}
    assert by_number[5]["type"] == "in" and by_number[5]["reason"] == "pit_entry"
    assert by_number[6]["type"] == "out" and by_number[6]["reason"] == "pit_exit"
    assert by_number[8]["type"] == "out" and by_number[8]["reason"] == "pit_exit"
    for number in (5, 6, 8):
        assert by_number[number]["valid"] is False
        assert by_number[number]["delta_s"] is None, "a pit lap has no gap to the best lap"
        assert by_number[number]["reference"] is False, "a pit lap is never the reference"
    # the validity column the Report tab prints (core/serve._validity_cell, same call test_laps_read
    # uses): the reason still names the pit lane, and it is the label of the lap, not "valid"
    from core.serve import _validity_cell
    assert _validity_cell(by_number[5]) == "invalid – pit entry"
    assert _validity_cell(by_number[8]) == "invalid – pit exit"


@needs_crash
def test_the_reference_of_a_drive_with_pit_laps_is_a_timed_valid_lap(crash_report) -> None:
    reference = crash_report["reference_lap"]
    lap = next(item for item in crash_report["laps"] if item["number"] == reference)
    assert (lap["type"], lap["valid"]) == ("timed", True)
    # the rig's best lap of that drive, 452.896 s of rows; `session.json` recorded it at 452.920 s,
    # and G16b makes the recorded time the one the time column prints (the 0.024 s between them is
    # the game's lap clock against the recorder's, and it is below the note threshold)
    assert lap["time_s"] == pytest.approx(452.920, abs=0.002)
    assert lap["driven_s"] == pytest.approx(452.896, abs=0.002)
    assert lap["time_note"] is None


def test_the_reader_only_ever_takes_pace_away() -> None:
    """`apply_folder_facts` is one-way: it can make a lap an in/out lap and invalid, never the reverse."""

    class Trace:
        def __init__(self, number: int, lap_type: str, valid: bool) -> None:
            self.number, self.lap_type, self.valid = number, lap_type, valid

    traces = [Trace(1, "timed", True), Trace(2, "timed", True), Trace(3, "timed", False),
              Trace(4, "out", True)]
    facts = build_facts({1: "out", 2: "timed", 3: "timed", 4: "timed"},
                        {1: False, 2: True, 3: True, 4: True})
    apply_folder_facts(traces, facts)
    assert [(trace.lap_type, trace.valid) for trace in traces] == [
        ("out", False),        # retyped and invalidated
        ("timed", True),       # untouched: the reader said nothing
        ("timed", False),      # never turned back into valid
        ("out", True),         # already an out lap, and the reader cannot make it timed
    ]


def build_facts(types: dict, validity: dict):
    from analysis.report import FolderFacts
    return FolderFacts(types=dict(types), validity=dict(validity))


# ------------------------------------------------------------------------------------------------
# G3 — the corner a finding is at, in the driver's words
# ------------------------------------------------------------------------------------------------
def test_an_off_track_finding_is_named_where_the_track_has_a_name(monza) -> None:
    """The rig's own sentence: `high off track at 2151 m` is `ran wide at Roggia` (apex 2144.1 m)."""
    flag = mistakes.Flag(kind="off_track", start_m=2_151.0, end_m=2_161.0, duration_s=0.4,
                         confidence="high", cause="Four wheels on run-off from 2151 to 2161 m",
                         evidence={})
    mistakes.name_flags([flag], monza)
    assert flag.corner == "Roggia" and flag.where == "Roggia"
    assert flag.what == "ran wide" and flag.sentence == "ran wide at Roggia"
    assert flag.cause.startswith("Four wheels on run-off"), "the measured sentence is not rewritten"
    assert flag.to_dict()["sentence"] == "ran wide at Roggia"


def test_a_finding_where_the_track_has_no_name_keeps_its_metres(nordschleife) -> None:
    """The GP-loop prologue is not in the Nordschleife table: no name is invented (§13 D1)."""
    flag = mistakes.Flag(kind="line_offset", start_m=710.0, end_m=722.0, duration_s=0.2,
                         confidence="medium", cause="4.0 m outside the clean lap's line",
                         evidence={"lateral_offset_m": 4.0})
    mistakes.name_flags([flag], nordschleife)
    assert flag.corner is None and flag.where == "710 m"
    assert flag.sentence == "ran wide at 710 m"
    assert mistakes.place_of(710.0, None) == (None, "710 m")


def test_a_line_inside_the_clean_one_is_a_cut_not_a_wide_line(nordschleife) -> None:
    inside = mistakes.Flag(kind="line_offset", start_m=18_760.0, end_m=18_780.0, duration_s=0.3,
                           confidence="medium", cause="3.9 m outside", evidence={"lateral_offset_m": -3.9})
    mistakes.name_flags([inside], nordschleife)
    assert inside.what == "cut in" and inside.corner == "Brünnchen 2"


def test_the_repeated_mistake_reads_as_the_drivers_sentence(monza) -> None:
    """The rig's request, exactly: "you ran wide at Lesmo 1 on 9 of 20 laps"."""
    def wide(lap: int) -> dict:
        return {"kind": "off_track", "distance_m": 2_481.9, "start_m": 2_481.9, "cost_s": 0.3,
                "confidence": "high", "evidence": {}}

    flags = {lap: [wide(lap)] for lap in (3, 4, 5, 6, 9, 17, 18, 19, 22)}
    flags.update({lap: [] for lap in range(1, 21) if lap not in flags})
    repeats = mistakes.repeated_mistakes(flags, of=20, table=monza)
    assert len(repeats) == 1
    item = repeats[0]
    assert item["sentence"] == "you ran wide at Lesmo 1 on 9 of 20 laps"
    assert item["corner"] == "Lesmo 1" and item["count"] == 9 and item["of"] == 20
    assert item["laps"] == [3, 4, 5, 6, 9, 17, 18, 19, 22]
    assert item["kind"] == "off_track" and item["message_key"] == "repeated_mistake"


def test_a_repeat_is_counted_per_lap_not_per_finding(nordschleife) -> None:
    """Three findings of the same kind in one corner on one lap is one lap, not a pattern."""
    one_lap = [{"kind": "understeer", "start_m": 18_760.0, "confidence": "medium", "cost_s": 0.1},
               {"kind": "understeer", "start_m": 18_770.0, "confidence": "medium", "cost_s": 0.2},
               {"kind": "understeer", "start_m": 18_780.0, "confidence": "medium", "cost_s": 0.1}]
    assert mistakes.repeated_mistakes({7: one_lap}, of=1, table=nordschleife) == []
    three_laps = {lap: one_lap for lap in (7, 8, 9)}
    repeats = mistakes.repeated_mistakes(three_laps, of=3, table=nordschleife)
    assert [item["sentence"] for item in repeats] == [
        "you understeered at Brünnchen 2 on 3 of 3 laps"]


def test_a_finding_the_detector_did_not_convict_is_not_a_repeat(nordschleife) -> None:
    """`low` is the detectors' word for "measured, not a mistake" — it is not coaching."""
    flag = {"kind": "wheelspin", "start_m": 18_760.0, "confidence": "low", "cost_s": 0.0}
    assert mistakes.repeated_mistakes({n: [dict(flag)] for n in (1, 2, 3)},
                                      of=3, table=nordschleife) == []


@needs_crash
def test_the_crash_drive_summarises_its_repeats_by_corner_name(crash_report) -> None:
    """The real drive: the repeats are named corners of the Nordschleife table.

    v0.4.0 (G19): the denominator is the report's own count of flying laps — the timed laps it did
    not stand still inside — so it is 8 on the repository's 13-lap copy of the drive and 10 on the
    rig's 17-lap copy (their laps 15 and 16 are two flying laps more; lap 14 is the 940 s stop in the
    box and lap 17 the in-lap). The names, the laps they happened on and the sentence are the same
    statement on both copies, and the widest repeat is still a mistake the driver made on most of their laps.
    """
    repeated = crash_report["repeated"]
    assert repeated, "no repeat was found on a drive of the same corners"
    named = [item for item in repeated if item["corner"]]
    assert named, "not one repeat carries a corner name although the track is named"
    laps = {int(lap["number"]) for lap in crash_report["laps"]}
    flying = {int(lap["number"]) for lap in crash_report["laps"]
              if lap["type"] == "timed"
              and not str(lap.get("not_a_lap") or "").startswith("the recording stood still")}
    assert flying, "the drive has no flying lap"
    for item in repeated:
        assert item["count"] >= 3
        assert item["sentence"] == (f"you {item['what']} at {item['where']} "
                                    f"on {item['count']} of {item['of']} laps")
        assert set(item["laps"]) <= laps
        assert item["corner"] is None or item["corner"] == item["where"]
    # the denominator is the laps the driver drove: the report's own flying laps, not the laps recorded
    assert {item["of"] for item in repeated} == {len(flying)}
    widest = max(repeated, key=lambda item: item["count"])
    assert 2 * widest["count"] >= widest["of"], repeated      # on most of their laps, not on two


@needs_crash
def test_what_happened_uses_the_corner_name_on_the_real_drive(crash_report) -> None:
    """The page's "what happened" cell reads a corner, and keeps the metres where there is none."""
    entries = {entry["number"]: entry for entry in crash_report["per_lap"]}
    sentences = [flag for entry in entries.values() for flag in (entry.get("what_happened") or [])]
    assert sentences, "no finding reached what_happened"
    named = [flag for flag in sentences if flag.get("corner")]
    assert named, "no finding was named although this track has names"
    for flag in sentences:
        assert flag["sentence"] == f"{flag['what']} at {flag['where']}"
        assert (flag["corner"] is None) == flag["where"].endswith(" m")
    # a named corner on a real lap: lap 10 ran wide at Mini-Karussell (21 300 m on this layout)
    lap10 = entries[10]["what_happened"][0]
    assert (lap10["what"], lap10["where"]) == ("ran wide", "Mini-Karussell")
    # and the metres survive where the table has no name: the GP-loop prologue, 0..4 351 m
    unnamed = [flag for flag in sentences if flag["where"] == "616 m"]
    assert unnamed and unnamed[0]["sentence"] == "ran wide at 616 m"


# ------------------------------------------------------------------------------------------------
# The live path: a recorded lap carries the verdict into session.json (§16 N5, E3)
# ------------------------------------------------------------------------------------------------
def test_a_recorded_lap_the_game_paused_inside_is_written_as_paused(tmp_path: Path) -> None:
    """The recorder adopts the classifier's verdict, so the page never re-derives it for a new drive.

    `ingest.recorder._write_lap_inner` writes `verdict.type`/`verdict.valid`/`verdict.reason` into
    `session.json`. Without that, G4 would only exist in the report — the folder would say
    `timed, valid` and every reader that trusts the file (the Session tab's lap graph, `/api/sessions`)
    would disagree with the page.
    """
    import json

    from core.contract import Frame, SessionMeta
    from ingest.recorder import Recorder

    meta = SessionMeta(track="Pause Ring", layout="GP", car="C", car_class="K",
                       date_utc="2026-12-02T00:00:00Z", game="AMS2", source="synthetic",
                       sample_hz=20.0, track_length_m=4_300.0)
    recorder = Recorder(tmp_path / "sessions", meta, {"channels": {}})
    for index, row in enumerate(driving_lap(gap_s=171.0, at_m=2_000.0)):
        recorder.add(Frame(t_s=row["t_s"], lap=2,
                           values={k: v for k, v in row.items()
                                   if k not in ("t_s", "lap", "in_pit")}))
    folder = recorder.close()
    laps = json.loads((folder.root / "session.json").read_text(encoding="utf-8"))["laps"]
    lap = laps[-1]
    assert (lap["type"], lap["valid"], lap.get("reason")) == ("timed", False, "paused")
    # N5: the verdict is latched into every row of the lap file, and the lap file is what a later
    # read of the folder has instead of the live rows
    from core.csvio import read_csv

    header, rows = read_csv(folder.root / "laps" / f"lap_{lap['number']:03d}.csv")
    assert "lap_valid" in header
    assert all(str(row.get("lap_valid")) == "0" for row in rows)


@needs_crash
def test_the_report_says_the_repeats_it_found(crash_report) -> None:
    """The Report tab prints `notes`, so the coaching sentence is visible before any new section."""
    import json

    json.dumps(crash_report)                  # the report is served as JSON, sets and all
    note = next((note for note in crash_report["notes"] if note.startswith("repeated: ")), None)
    assert note is not None, crash_report["notes"]
    for item in crash_report["repeated"][:3]:
        assert item["sentence"] in note


def _two_lap_drive(*, gap_s: float = 0.0) -> list[dict]:
    """Two laps of the same ring as the recorder would see them: a distance wrap and a new counter."""
    rows: list[dict] = []
    for row in driving_lap(at_m=2_000.0):                 # lap 1: clean
        rows.append({"t_s": row["t_s"], "lap": 1,
                     "values": {k: v for k, v in row.items() if k not in ("t_s", "in_pit")}})
    offset = rows[-1]["t_s"] + 0.05
    for row in driving_lap(gap_s=gap_s, at_m=2_000.0):    # lap 2: the pause is inside this one
        rows.append({"t_s": offset + row["t_s"], "lap": 2,
                     "values": {k: v for k, v in row.items() if k not in ("t_s", "in_pit")}})
    return rows


def test_an_old_folder_gets_the_pause_reason_and_the_seconds_on_read(tmp_path: Path) -> None:
    """A folder written before G4 says `timed, valid`; the report must read it as paused.

    This is the Monza case: the 28-lap drive was recorded by a build that did not know the rule, so
    its `session.json` says `"valid": true` and carries no reason. Nothing may rewrite the folder —
    the verdict is computed on read, and the validity column prints how long the car stood still.
    """
    import json

    from core.contract import Frame, SessionMeta
    from ingest.recorder import Recorder
    from laps.read import clear_cache

    meta = SessionMeta(track="Pause Ring", layout="GP", car="C", car_class="K",
                       date_utc="2026-12-03T00:00:00Z", game="AMS2", source="synthetic",
                       sample_hz=20.0, track_length_m=4_300.0)
    recorder = Recorder(tmp_path / "sessions", meta, {"channels": {}})
    for row in _two_lap_drive(gap_s=171.0):
        recorder.add(Frame(t_s=row["t_s"], lap=row["lap"], values=row["values"]))
    folder = recorder.close()
    path = folder.root / "session.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert len(payload["laps"]) == 2, payload["laps"]
    for lap in payload["laps"]:                  # what a pre-G4 recording looks like
        lap["valid"] = True
        lap.pop("reason", None)
    path.write_text(json.dumps(payload), encoding="utf-8")
    clear_cache()

    report = build_report(folder.root)
    by_number = {lap["number"]: lap for lap in report["laps"]}
    assert (by_number[1]["type"], by_number[1]["valid"], by_number[1]["reference"]) == \
        ("timed", True, True), "the clean lap is the reference and stays valid"
    paused = by_number[2]
    assert (paused["type"], paused["valid"], paused["reason"]) == ("timed", False, "paused")
    assert paused["reason_label"] == "invalid – paused (the recording stood still for 171 s)"
    assert paused["stalled_s"] == pytest.approx(171.0, abs=0.2)
    assert paused["reference"] is False, "a paused lap is not the reference"
    from core.serve import _validity_cell
    assert _validity_cell(paused) == "invalid – paused (the recording stood still for 171 s)"
