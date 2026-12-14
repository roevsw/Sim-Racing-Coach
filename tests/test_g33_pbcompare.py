"""G33 (d) and (e) — the all-time best beside the drive's best, and "where the time went" vs the PB.

Two numbers are built here and nothing is printed with them: where the column and the list go is the
driver's placement decision. What the tests pin, in their terms:

* **the gap is the gap to the PB, on the Report's own clock.** `pb_gap_s` is the lap's "vs best"
  number measured against the PB lap instead of the drive's reference — the same rule
  (`laps.classify.delta_to_best`) and the same clock (the rows' `driven_s`, pauses removed), so on
  the PB's own drive the two columns are the same number to the millisecond.
* **an out-lap, an in-lap, a part lap and a lap with no rows get no number** — the page prints `—`,
  never `0.000` — while a whole invalid lap keeps its gap, exactly as the Report's "vs best" does.
* **a lap that beats the PB is marked** (`beats_pb`, a negative gap), and the PB's own lap is `is_pb`
  at `0.000`.
* **a PB in another conditions set is labelled**, per lap, with the contract's own key.
* **the corner rows are the Report's rows measured against the PB**: same corners, same places, same
  ranking; the PB lap compared with itself has every corner at exactly `0.000`, and on the PB's own
  drive a lap carries the numbers its own Report already printed, to the millisecond.
* **the second ask is free**: the corner table, the PB's own scan and the answer are cached on the
  folders' identity (G15), so a page that asks once per render pays the lap parses once.

The synthetic drives are real recordings of one track whose pace the test chooses (the project's
writer fixes the car at 290 km/h, so the fixture turns that one knob); the real drives are the rig's
11:34 Nürburgring drive and the 16:03/16:04 pair, where the PB is a later drive's lap.
"""

from __future__ import annotations

import copy
import json
import time
from pathlib import Path

import pytest

from analysis import pbcompare, timeloss
from analysis.report import build_report
from core import session as sessions
from ingest import synthetic
from ingest.synthetic import SyntheticTrack, write_session
from laps import pb
from laps.pb import PersonalBest
from real_drives import drive, needs, needs_text_laps

RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)
#: what `laps.conditions.summarise` makes of the writer's dry rows (12 °C air, 18 °C track, no rain)
DRY = {"label": "dry", "temp_band": "cool"}
#: …and of `conditions={"rain_density": 0.35}` on the same track temperature
WET = {"label": "wet", "temp_band": "cool"}

DRIVE_1134 = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
DRIVE_1603 = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
DRIVE_1604 = drive("2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3")
NURBURGRING = (DRIVE_1134, DRIVE_1603, DRIVE_1604)


def _best(folder: Path) -> float:
    """The quickest qualifying lap of a folder — `inf` when the folder (or a whole lap) is absent."""
    if not folder.is_dir():
        return float("inf")
    rows = pb.qualifying(sessions.summary(folder))
    return min((float(row["time_s"]) for row in rows), default=float("inf"))


# ------------------------------------------------------------------------------------- the fixtures
def _write(base: Path, *, pace: dict | None = None, **kwargs) -> Path:
    """`ingest.synthetic.write_session`, with the car's pace as a knob when a test needs one.

    The project's writer fixes the car at 290 km/h, 1.45 g and the rest, so two drives it writes are
    identical to the millisecond — and a PB taken from "another drive" has to be a different lap. The
    knob goes into `simulate`, which is the function the writer itself calls, so the fixture is still
    a real recording: rows, laps and `session.json` all written by the app's own code.
    """
    if not pace:
        return write_session(base, **kwargs)
    original = synthetic.simulate
    synthetic.simulate = lambda track, **given: original(track, **{**given, **pace})
    try:
        return write_session(base, **kwargs)
    finally:
        synthetic.simulate = original


def _restamp(folder: Path, date_utc: str) -> Path:
    """Give a synthetic folder its own date, so two drives are two drives and not one drive twice.

    The recorder names a folder from the wall clock it is written at, and this test writes three in
    one second; `laps.pb` counts two folders whose `date_utc` is within 180 s as the native and
    SimHub windows of **one** drive, which is not what these fixtures are.
    """
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    meta["date_utc"] = date_utc
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder


class Drives:
    """Three synthetic drives of one track: steady, slower, and quicker-but-wet."""

    def __init__(self, base: Path, fast: Path, slow: Path, wet: Path) -> None:
        self.base = base
        self.fast = fast
        self.slow = slow
        self.wet = wet

    @property
    def folders(self) -> list[Path]:
        return sessions.list_session_folders(self.base)

    def report(self, folder: Path) -> dict:
        return build_report(folder)


@pytest.fixture(scope="module")
def drives(tmp_path_factory) -> Drives:
    pbcompare.forget()
    timeloss.clear_caches()
    base = tmp_path_factory.mktemp("pbcompare")
    fast = _restamp(_write(base, track=RING, laps=2, hz=20.0), "2026-01-01T10:00:00Z")
    slow = _restamp(_write(base, track=RING, laps=2, hz=20.0, pace={"v_max_kmh": 240.0}),
                    "2026-01-02T10:00:00Z")
    wet = _restamp(_write(base, track=RING, laps=2, hz=20.0, pace={"lat_g": 1.8, "v_max_kmh": 330.0},
                          conditions={"rain_density": 0.35}),
                   "2026-01-03T10:00:00Z")
    yield Drives(base, fast, slow, wet)
    pbcompare.forget()
    timeloss.clear_caches()


@pytest.fixture()
def fresh() -> None:
    """An empty cache before a test that measures what the first ask costs."""
    pbcompare.forget()


def _row(number: int, **given) -> dict:
    """One Report lap row, as `analysis.report.build_report` writes it."""
    row = {"number": number, "type": "timed", "valid": True, "readable": True,
           "time_s": 92.0, "driven_s": 92.0, "coverage": 1.0, "not_a_lap": None,
           "stalled_s": None, "pause_s": None, "conditions": dict(DRY), "delta_s": None,
           "reference": False, "reason": None}
    row.update(given)
    return row


def _report(rows: list[dict], *, missing: list[dict] | None = None,
            reference: int | None = None, **given) -> dict:
    """The parts of a Report (`build_report`) these functions read, and nothing else."""
    report = {"session_id": "2026-01-01_0000_ams2_test-ring_f-hit-g1", "game": "AMS2",
              "track": "Test Ring", "layout": "GP", "track_length_m": 4_300.0,
              "laps": rows, "missing": list(missing or []), "corners": [], "sections": [],
              "reference_lap": reference, "per_lap": []}
    report.update(given)
    return report


def _pb(time_s: float = 90.0, *, folder: Path | str = "/nowhere", lap: int = 1,
        conditions: dict | None = None, session_id: str = "another-drive",
        native_folder: Path | str | None = None) -> PersonalBest:
    """A PB as `laps.pb` answers with one — the foundation's own dataclass."""
    return PersonalBest(session_id=session_id, folder=Path(folder), lap=lap, time_s=time_s,
                        date_utc="2026-01-01T09:00:00Z", conditions=dict(conditions or DRY),
                        source="native_ams2",
                        native_folder=None if native_folder is None else Path(native_folder))


def _driven(report: dict, number: int) -> float:
    """One lap's rows clock, as the Report prints it."""
    return next(row["driven_s"] for row in report["laps"] if row["number"] == number)


# ------------------------------------------------------------------------------ (d) the gap, synthetic
def test_the_gap_is_the_laps_gap_to_the_pb_on_the_reports_clock(drives: Drives) -> None:
    """The slow drive's laps carry the other drive's lap time, measured on the rows' clock."""
    best = pb.personal_best(drives.slow, folders=drives.folders)
    assert best is not None and best.folder == drives.fast, "the PB is not the other drive's lap"
    report = drives.report(drives.slow)
    gaps = pbcompare.pb_gaps(report, best)
    assert sorted(gaps) == [1, 2], "a lap of the report was left without an answer"
    for number in (1, 2):
        assert gaps[number]["pb_gap_s"] == round(_driven(report, number) - round(best.time_s, 3), 3)
        assert gaps[number]["pb_gap_s"] == 0.95
        assert gaps[number]["beats_pb"] is False and gaps[number]["is_pb"] is False
        assert gaps[number]["why"] is None
        assert gaps[number]["clock"] == "rows" and gaps[number]["clock_note"] is None
        assert gaps[number]["same_conditions"] is True


def test_a_lap_that_beats_the_pb_is_marked(drives: Drives) -> None:
    """The fast drive against the slow drive's own PB: a negative gap, and the mark set."""
    stale = pb.personal_bests([drives.slow])[0]
    report = drives.report(drives.fast)
    gaps = pbcompare.pb_gaps(report, stale)
    assert gaps[1]["pb_gap_s"] == -0.95 < 0.0, "a lap faster than the PB is not a negative gap"
    assert gaps[1]["beats_pb"] is True, "a lap that beat the PB was not marked"
    assert gaps[1]["is_pb"] is False, "another drive's PB was taken for this lap"


def test_the_pb_lap_itself_reads_zero_and_is_marked(drives: Drives) -> None:
    """On the PB's own drive the PB lap is `0.000`, `is_pb`, and beats nothing."""
    own = pb.personal_bests([drives.fast])[0]
    gaps = pbcompare.pb_gaps(drives.report(drives.fast), own)
    assert gaps[own.lap]["pb_gap_s"] == 0.0 and gaps[own.lap]["is_pb"] is True
    assert gaps[own.lap]["beats_pb"] is False, "the PB lap was marked as beating itself"
    assert [entry["is_pb"] for number, entry in sorted(gaps.items())] == [
        number == own.lap for number in sorted(gaps)]


def test_a_pb_in_another_conditions_set_is_labelled(drives: Drives) -> None:
    """A wet PB offered with `conditions="any"`: every lap says the conditions differ."""
    dry = pb.personal_best(drives.fast, folders=drives.folders)
    any_ = pb.personal_best(drives.fast, conditions="any", folders=drives.folders)
    assert dry is not None and dry.folder == drives.fast and dry.same_conditions is True
    assert any_ is not None and any_.folder == drives.wet and any_.same_conditions is False
    assert any_.condition_key == f"{WET['label']}/{WET['temp_band']}", \
        "the wet fixture's conditions are not the ones this test expects"
    report = drives.report(drives.fast)
    gaps = pbcompare.pb_gaps(report, any_)
    assert gaps[1]["same_conditions"] is False
    assert gaps[1]["conditions_sentence"] == (
        "different conditions: the PB was driven in wet/cool, this lap in dry/cool")
    assert pbcompare.pb_gaps(report, dry)[1]["conditions_sentence"] is None
    went = pbcompare.pb_time_went(report, any_, folder=drives.fast, lap=1)
    assert went["same_conditions"] is False
    assert went["conditions_sentence"] == gaps[1]["conditions_sentence"]


def test_no_pb_means_no_data(drives: Drives) -> None:
    """A page that has no PB gets nothing — the empty answer, never a zero."""
    report = drives.report(drives.fast)
    assert pbcompare.pb_gaps(report) == {} and pbcompare.pb_gaps(report, None) == {}
    empty = pbcompare.pb_time_went(report, None, folder=drives.fast, lap=1)
    assert empty["rows"] == [] and empty["ranked"] == [] and empty["summary"] == {}
    assert empty["pb"] is None and empty["note"] is None


def test_the_report_it_was_given_is_not_touched(drives: Drives) -> None:
    """Both functions read the Report and return new objects: the page's own data cannot move."""
    report = drives.report(drives.slow)
    before = copy.deepcopy(report)
    best = pb.personal_best(drives.slow, folders=drives.folders)
    pbcompare.pb_gaps(report, best)
    pbcompare.pb_time_went(report, best, folder=drives.slow, lap=2)
    assert report == before, "the Report dict was changed by a PB comparison"


# --------------------------------------------------------------------- (d) the gap, the rules by hand
def test_an_out_lap_an_in_lap_and_a_part_lap_get_no_gap() -> None:
    """The "vs best" rule, applied to the PB: `—`, with the driver's reason beside it."""
    report = _report([_row(1, type="out"),
                      _row(2, type="in", coverage=0.03, not_a_lap="not a full lap"),
                      _row(3, not_a_lap="the recording stood still for 3 938 s inside this lap",
                           stalled_s=3938.0),
                      _row(4, coverage=0.72),
                      _row(5)])
    gaps = pbcompare.pb_gaps(report, _pb())
    assert gaps[1]["pb_gap_s"] is None and "an out-lap" in gaps[1]["why"]
    assert gaps[2]["pb_gap_s"] is None and gaps[2]["why"] == "not a full lap"
    assert gaps[3]["pb_gap_s"] is None and "stood still" in gaps[3]["why"]
    assert gaps[4]["pb_gap_s"] is None and "72 %" in gaps[4]["why"]
    assert gaps[5]["pb_gap_s"] == 2.0 and gaps[5]["beats_pb"] is False


def test_a_whole_invalid_lap_keeps_its_gap_the_way_vs_best_does() -> None:
    """A crash lap is measured on the same row where "vs best" prints +44.878 (the 16:03 lap 13)."""
    report = _report([_row(1, valid=False, time_s=135.0, driven_s=135.0, reason="crashed",
                           validity_text="invalid – crashed")])
    entry = pbcompare.pb_gaps(report, _pb())[1]
    assert entry["pb_gap_s"] == 45.0, "a whole invalid lap lost the gap the Report gives it"
    assert entry["beats_pb"] is False and entry["why"] is None
    assert entry["valid"] is False, "the escape hatch for a page that hides an invalid lap's gap"


def test_a_lap_with_no_rows_gets_no_gap() -> None:
    """The laps `build_report` puts in `missing`: nothing was read, so nothing is compared."""
    rows = [_row(1)]
    missing = [{**_row(2), "missing": True, "readable": False, "driven_s": None,
                "not_a_lap": "no rows on disk for this lap: the recorded verdict is reported and "
                             "nothing is compared"}]
    gaps = pbcompare.pb_gaps(_report(rows, missing=missing), _pb())
    assert gaps[1]["pb_gap_s"] is not None
    assert gaps[2]["pb_gap_s"] is None
    assert gaps[2]["why"].startswith("no rows on disk for this lap")


def test_a_lap_more_than_a_tenth_faster_than_the_pb_gets_no_gap() -> None:
    """`delta_to_best`'s own sanity rule: a 60 s lap against a 90 s PB is not the same track."""
    entry = pbcompare.pb_gaps(_report([_row(1, time_s=60.0, driven_s=60.0)]), _pb())[1]
    assert entry["pb_gap_s"] is None and entry["beats_pb"] is False


def test_a_pb_whose_file_is_gone_falls_back_to_the_recorded_time() -> None:
    """The gap is still answered — on the recorded lap time — and it says which clock it used."""
    best = _pb(90.0, folder="/nowhere/2026-01-01_0000_gone")
    entry = pbcompare.pb_gaps(_report([_row(1, time_s=511.36, driven_s=494.573, pause_s=16.786)]),
                              best)[1]
    assert entry["clock"] == "recorded" and entry["pb_time_s"] == 90.0
    assert entry["pb_gap_s"] == 421.36, "the recorded clock was not the one used"
    assert entry["clock_note"] and "recorded" in entry["clock_note"]


def test_the_conditions_sentence_speaks_the_contracts_key() -> None:
    """`label/temp_band` is the key; a lap whose conditions are unknown is labelled, not guessed."""
    best = _pb(conditions={"label": "dry", "temp_band": "cold"})
    assert pbcompare.conditions_sentence(best, {"label": "dry", "temp_band": "cold"}) is None
    assert pbcompare.conditions_sentence(best, {"label": "wet", "temp_band": "cold"}) == \
        "different conditions: the PB was driven in dry/cold, this lap in wet/cold"
    # driver, 2026-12-02: a lap with no weather (a SimHub window) is `unknown`, and the sentence says
    # so — "different conditions" would claim a difference nobody measured
    assert pbcompare.conditions_sentence(best, {}) == "conditions unknown"
    assert pbcompare.conditions_sentence(None, {"label": "dry"}) is None


# ----------------------------------------------------------- (e) where the time went, synthetic drives
def test_the_rows_are_the_reports_rows_measured_against_the_pb(drives: Drives) -> None:
    """Same corners, same places, same ranking — only the baseline is the PB lap."""
    best = pb.personal_best(drives.slow, folders=drives.folders)
    report = drives.report(drives.slow)
    went = pbcompare.pb_time_went(report, best, folder=drives.slow, lap=1)
    assert len(went["rows"]) == len(report["corners"]) > 0, \
        "the rows are not the drive's own corner table"
    by_place = sorted(went["rows"], key=lambda item: item["entry_m"])
    for row, corner in zip(by_place, sorted(report["corners"], key=lambda item: item["entry_m"])):
        for key in ("label", "name", "entry_m", "apex_m", "exit_m", "at_m", "name_source"):
            assert row[key] == corner[key], f"{key} moved: {row[key]!r} vs {corner[key]!r}"
    assert went["summary"]["total_s"] == pytest.approx(
        _driven(report, 1) - round(best.time_s, 3), abs=0.01)
    assert went["rows"] == sorted(went["rows"], key=lambda item: -item["lost_s"]), \
        "the rows are not ranked worst first"
    assert [row["label"] for row in went["ranked"]] == \
        [row["label"] for row in went["rows"][:3]], "the three ranked lines are not the top three"
    assert all(row["sentence"].startswith(row["label"]) for row in went["rows"])
    assert went["summary"]["corners_s"] + went["summary"]["between_s"] == pytest.approx(
        went["summary"]["total_s"], abs=0.002)
    assert went["is_pb"] is False and went["same_conditions"] is True


def test_the_pb_lap_compared_with_itself_has_every_corner_at_zero(drives: Drives) -> None:
    """The acceptance identity: the PB lap against itself is 0.000 in every corner and in total."""
    own = pb.personal_bests([drives.fast])[0]
    report = drives.report(drives.fast)
    went = pbcompare.pb_time_went(report, own, folder=drives.fast, lap=own.lap)
    assert went["is_pb"] is True
    assert went["rows"], "the PB lap has no corner rows of its own"
    assert all(row["time_lost_s"] == 0.0 and row["carry_lost_s"] == 0.0
               for row in went["rows"]), "a corner of the PB lap against itself is not zero"
    assert went["summary"] == {"total_s": 0.0, "corners_s": 0.0, "between_s": 0.0,
                               "residual_s": 0.0}
    assert len(went["rows"]) == len(report["corners"])


def test_a_quicker_pb_costs_time_in_the_corners_and_on_the_runs_out(drives: Drives) -> None:
    """A wet, higher-grip PB: the driver's corners lose time, and the summary explains the lap."""
    best = pb.personal_best(drives.fast, conditions="any", folders=drives.folders)
    assert best is not None and best.folder == drives.wet
    report = drives.report(drives.fast)
    went = pbcompare.pb_time_went(report, best, folder=drives.fast, lap=1)
    assert went["summary"]["total_s"] > 0.0
    assert any(row["time_lost_s"] > 0.0 for row in went["rows"]), \
        "a quicker PB lost nothing in any corner"
    assert went["summary"]["corners_s"] + went["summary"]["between_s"] == pytest.approx(
        went["summary"]["total_s"], abs=0.002)
    assert went["summary"]["residual_s"] == pytest.approx(0.0, abs=1e-6)
    assert len(went["rows"]) == len(report["corners"])


# --------------------------------------------------------- (e) where the time went, the refusals
def test_the_corner_function_refuses_what_the_report_refuses() -> None:
    """A pit lap, a part lap, a lap with no rows, no reference at all, and a folder not on disk."""
    best = _pb()
    report = _report([_row(1, type="out"), _row(2, not_a_lap="not a full lap")], reference=1)
    first = pbcompare.pb_time_went(report, best, folder="/s", lap=1)
    second = pbcompare.pb_time_went(report, best, folder="/s", lap=2)
    assert "out- or in-lap" in first["note"] and first["rows"] == [] and first["ranked"] == []
    assert second["note"] == "not a full lap" and second["rows"] == []
    assert "no rows were read for this lap" in \
        pbcompare.pb_time_went(report, best, folder="/s", lap=9)["note"]
    assert "no reference lap" in pbcompare.pb_time_went(
        _report([_row(1)], reference=None), best, folder="/s")["note"]
    assert "not on disk" in pbcompare.pb_time_went(_report([_row(1)], reference=1), best,
                                                  lap=1)["note"]


def test_a_pb_whose_own_file_is_gone_says_so_instead_of_numbering_a_corner(drives: Drives) -> None:
    """No PB lap file, no corner comparison — and the answer says which lap file it wanted."""
    report = drives.report(drives.fast)
    gone = _pb(_driven(report, report["reference_lap"]), folder=drives.fast / "gone", lap=1)
    went = pbcompare.pb_time_went(report, gone, folder=drives.fast, lap=1)
    assert went["rows"] == [] and "PB lap's own file" in went["note"]


# ------------------------------------------------------------------------------------ the caching
def test_the_second_ask_measures_nothing_again(drives: Drives, fresh, monkeypatch) -> None:
    """G15: the corner table, the PB's scan and the answer are kept, so a render pays the parses once."""
    best = pb.personal_best(drives.slow, folders=drives.folders)
    report = drives.report(drives.slow)
    calls = {"compare": 0, "find_corners": 0}
    real_compare, real_find = timeloss.compare, timeloss.find_corners

    def counting_compare(*args, **kwargs):
        calls["compare"] += 1
        return real_compare(*args, **kwargs)

    def counting_find(*args, **kwargs):
        calls["find_corners"] += 1
        return real_find(*args, **kwargs)

    monkeypatch.setattr(timeloss, "compare", counting_compare)
    monkeypatch.setattr(timeloss, "find_corners", counting_find)
    first = pbcompare.pb_time_went(report, best, folder=drives.slow, lap=1)
    once = dict(calls)
    assert once == {"compare": 1, "find_corners": 1}
    second = pbcompare.pb_time_went(report, best, folder=drives.slow, lap=1)
    assert calls == once, "the second ask measured the corners again"
    assert second == first, "the cached answer is not the answer"
    pbcompare.forget()
    pbcompare.pb_time_went(report, best, folder=drives.slow, lap=1)
    assert calls["compare"] == 2, "forget() did not drop the cached answer"


# ------------------------------------------------------------------------------- the real drives
needs_1134 = needs(DRIVE_1134, "the 2026-11-29 11:34 Nürburgring drive")
needs_1603 = needs(DRIVE_1603, "the 2026-11-29 16:03 Nürburgring drive")
needs_1604 = needs(DRIVE_1604, "the 2026-11-29 16:04 SimHub copy of that drive")


@pytest.fixture(scope="module")
def real(shared_report):
    """The 11:34 drive's report, its cross-drive PB, and the PB this drive holds by itself.

    The report comes from the session's pool: `test_page.py::rig_report` asks for the same drive, and
    before v0.3.35 both modules paid `build_report` for it (`tests/RIG-SET.md` §9). The two `forget`s
    stay here and not in the pool: they are about this module's analysis caches, and a report is not
    one of them (a report is read from the drive and the app's stores, which this fixture does not
    change).
    """
    if not DRIVE_1134.is_dir():
        pytest.skip("the 2026-11-29 11:34 Nürburgring drive is in neither sessions/ nor .scratch/")
    pbcompare.forget()
    timeloss.clear_caches()
    report = shared_report(DRIVE_1134)
    folders = [folder for folder in NURBURGRING if folder.is_dir()]
    cross = pb.personal_best(DRIVE_1134, folders=folders)
    own = pb.personal_bests([DRIVE_1134])[0]
    yield report, cross, own
    pbcompare.forget()
    timeloss.clear_caches()


@needs_1134
@needs_1603
def test_the_real_pb_is_another_drives_lap_and_the_gap_is_the_laps(real) -> None:
    """11:34's laps against the 16:03 lap that beat them: +29.304, and nothing of theirs beats it."""
    report, cross, own = real
    assert cross is not None and cross.lap == 10
    # the 16:04 folder is the SimHub copy of the same afternoon: `laps.pb` counts one drive once and
    # keeps the **native** copy (G35 (a), rig 2026-12-03), so the PB is the 16:03 lap 10 — the same
    # physical lap the SimHub window timed 0.06 s quicker, which is not a second candidate
    assert cross.folder == DRIVE_1603, cross.folder
    assert cross.time_s == pytest.approx(_best(DRIVE_1603), abs=1e-6)
    gaps = pbcompare.pb_gaps(report, cross)
    assert sorted(gaps) == [1, 2, 3, 4]
    pb_clock = _driven(report, 3) - gaps[3]["pb_gap_s"]
    assert gaps[3]["pb_gap_s"] == round(_driven(report, 3) - pb_clock, 3)
    assert gaps[3]["pb_gap_s"] == pytest.approx(29.304, abs=0.05)
    assert gaps[2]["pb_gap_s"] == pytest.approx(41.677, abs=0.05)
    assert gaps[1]["pb_gap_s"] is None and "an out-lap" in gaps[1]["why"]
    assert gaps[4]["pb_gap_s"] is None and gaps[4]["why"] == "not a full lap"
    assert not any(entry["beats_pb"] for entry in gaps.values()), \
        "a lap of the 11:34 drive beat the all-time best"
    assert not any(entry["is_pb"] for entry in gaps.values())


@needs_1134
def test_the_real_gap_is_the_vs_best_column_when_the_pb_is_this_drive(real) -> None:
    """On the PB's own drive the two columns are the same number, to the millisecond (11:34)."""
    report, cross, own = real
    gaps = pbcompare.pb_gaps(report, own)
    deltas = {row["number"]: row["delta_s"] for row in report["laps"]}
    assert gaps[own.lap]["pb_gap_s"] == 0.0 == deltas[own.lap] and gaps[own.lap]["is_pb"] is True
    assert gaps[2]["pb_gap_s"] == deltas[2] == 12.373, \
        "the PB column and the vs-best column do not subtract"
    assert gaps[1]["pb_gap_s"] is None and gaps[4]["pb_gap_s"] is None


@needs_1134
def test_the_real_rows_are_the_reports_own_numbers(real) -> None:
    """11:34 lap 2 against its own PB is the Report's own corner table, to the millisecond."""
    report, cross, own = real
    went = pbcompare.pb_time_went(report, own, folder=DRIVE_1134, lap=2)
    printed = next(entry for entry in report["per_lap"] if entry["number"] == 2)
    assert went["summary"] == printed["summary"], "the two summaries disagree"
    measured = {corner["id"]: corner for corner in printed["corners"]}
    assert len(went["rows"]) == len(measured) == len(report["corners"]) == 73
    for row in went["rows"]:
        assert row["id"] in measured
        for key in ("time_lost_s", "carry_lost_s", "entry_m", "at_m", "differences"):
            assert row[key] == measured[row["id"]][key], \
                f"corner {row['label']} {key} is not the Report's number"
    self_compare = pbcompare.pb_time_went(report, own, folder=DRIVE_1134, lap=own.lap)
    assert all(row["time_lost_s"] == 0.0 and row["carry_lost_s"] == 0.0
               for row in self_compare["rows"]), "the PB lap against itself is not all 0.000"
    assert self_compare["is_pb"] is True


@needs_1134
@needs_1603
def test_the_real_cross_drive_rows_name_the_worst_corners_against_the_pb(real) -> None:
    """The 11:34 lap 2 against the 16:03 PB: 73 rows, ranked, one driver's sentence each."""
    report, cross, own = real
    went = pbcompare.pb_time_went(report, cross, folder=DRIVE_1134, lap=2)
    assert len(went["rows"]) == 73 and len(went["ranked"]) == 3
    assert went["summary"]["total_s"] == pytest.approx(41.677, abs=0.01)
    assert [row["lost_s"] for row in went["ranked"]] == sorted(
        (row["lost_s"] for row in went["rows"]), reverse=True)[:3]
    assert all(row["label"] in row["sentence"] for row in went["ranked"])
    assert went["is_pb"] is False
    # the PB may be the SimHub copy of that afternoon (unknown weather): the answer then says
    # "conditions unknown" rather than claiming a difference, and `same_conditions` is False
    if cross.same_conditions:
        assert went["conditions_sentence"] is None
    else:
        assert went["conditions_sentence"] == "conditions unknown", went["conditions_sentence"]


@needs_1134
@needs_1604
def test_a_simhub_pb_without_xz_is_measured_and_says_which_channels_are_missing(real) -> None:
    """The 16:04 SimHub copy is a PB the Lines tab cannot draw: the corners still measure.

    G53 (B), rig 2026-12-06: this PB's **weather is the record's**, and that is right. The 16:04
    window is the SimHub copy of the 16:03 drive, and `laps.pb.record_answers` puts the conditions of
    the native lap of the same number on its rows (G45, decision (4)). The native window states
    `dry/cold` on every lap it holds — air 7.5–9.9 °C, track 5.15 °C, rain 0 mm — so the PB was
    driven in `dry/cold`, which is the 11:34 drive's own weather (`own`), so `same_conditions` is
    **True** and there is nothing to say in the cell or in the header beside the PB. The rig answers
    True for exactly this reason, and the test said False while the copy was answered from its own
    window alone.

    Where no native window is beside the copy nothing states its weather: the development checkout keeps the
    16:04 folder alone in `.scratch/old/sessions`, there the rows stay `unknown`, `same_conditions`
    is False and the cell says "conditions unknown". The branch is `laps.pb.record_copy`'s — the
    question the merge itself asks — so the test pins the rule in both places instead of one
    machine's answer; what may never happen either way is "different conditions" about a copy
    nobody measured a second weather on.
    """
    report, cross, own = real
    simhub = pb.personal_best(DRIVE_1134, conditions="any", folders=[DRIVE_1604])
    assert simhub is not None and simhub.folder == DRIVE_1604 and simhub.source == "simhub"
    # the drive the PB is offered to states one weather, and it is the one the copy may claim: `own`
    # is the 11:34 drive's own best lap, and its rows are dry/cold
    assert pb.condition_key(own.conditions) == "dry/cold", pb.condition_key(own.conditions)
    stated = pb.condition_key(simhub.conditions)
    record = pb.record_copy(DRIVE_1604, folders=sessions.list_session_folders(DRIVE_1604.parent))
    if record is None:
        assert stated == "unknown", f"the copy claims a weather nothing here states: {stated}"
        assert simhub.same_conditions is False
    else:
        # the native window of this drive is on disk beside the copy, and `record_answers` puts its
        # weather on the copy's rows: the PB is in the weather the drive was driven in
        assert stated == "dry/cold", f"the copy did not take the record's weather: {stated}"
        assert simhub.same_conditions is True
        assert simhub.conditions_note == "", simhub.conditions_note
    went = pbcompare.pb_time_went(report, simhub, folder=DRIVE_1134, lap=3)
    assert went["rows"] and went["summary"]["total_s"] == pytest.approx(29.33, abs=0.02)
    sentence = None if simhub.same_conditions else "conditions unknown"
    assert went["conditions_sentence"] == sentence, \
        "a SimHub PB was labelled as a different weather"
    assert "x_m" in (went["note"] or "") and "z_m" in (went["note"] or ""), \
        "the missing x/z of the SimHub copy was not said"


@needs_1134
@needs_1603
def test_a_pb_whose_copy_has_no_lap_file_uses_the_native_one(real, tmp_path: Path) -> None:
    """`laps.pb` carries `native_folder` for exactly this: the copy that has the rows is read."""
    report, cross, own = real
    native = _pb(cross.time_s, folder=tmp_path / "no-copy", lap=10,
                 conditions=dict(cross.conditions), session_id="a-copy-with-no-files",
                 native_folder=DRIVE_1603)
    went = pbcompare.pb_time_went(report, native, folder=DRIVE_1134, lap=3)
    assert went["rows"], "the native copy's lap was not read"
    assert went["summary"]["total_s"] == pytest.approx(29.3, abs=0.1)
    assert pbcompare.pb_gaps(report, native)[3]["clock"] == "rows"


@needs_1134
@needs_1603
def test_the_cost_of_reading_the_second_drive_is_paid_once(real, fresh, monkeypatch) -> None:
    """Measure it: the first cross-drive ask parses the laps, the second one is the cached answer.

    A stopwatch cannot say this on the rig. Its own Windows run measured **63 ms** for the cached
    answer against this test's 50 ms ceiling — on a 95 %-full HDD, with the game holding 11 GB — and
    all 63 ms are `analysis.pbcompare`'s cheap parts: a cached ask here lists the two folders four
    times (`_folder_stamp`, `_pb_key`) and **parses nothing**. A stopwatch measures the box, so the
    work is counted instead, the way `tests/test_g15_page_speed.py` counts folder classifications:

    * the first ask reads the lap (`LapTrace.from_csv`) and scans a lap's facts (`scan_facts`) —
      asserted, so a cache left warm by an earlier test cannot make this look true for free;
    * the second ask may not do **either** again — that is the guarantee the page depends on, and
      it is the same on a slow disk as on a fast one;
    * and the clock is asked only for the shape any reader can see everywhere: the second ask costs
      under half the first (the rig's 63 ms against 520 ms; here 1.2 ms against 790 ms). What this
      test now guarantees is **no second parse**, with a coarse time backstop — not a 50 ms budget.
    """
    report, cross, own = real
    timeloss.clear_caches()                     # `fresh` drops the answers; this drops the parses
    parses = {"lap": 0, "facts": 0}
    from_csv = timeloss.LapTrace.from_csv       # a classmethod, so already bound to the class
    scan_facts = timeloss.scan_facts

    def counted_lap(*args, **kwargs):
        parses["lap"] += 1
        return from_csv(*args, **kwargs)

    def counted_facts(*args, **kwargs):
        parses["facts"] += 1
        return scan_facts(*args, **kwargs)

    monkeypatch.setattr(timeloss.LapTrace, "from_csv", counted_lap)
    monkeypatch.setattr(timeloss, "scan_facts", counted_facts)

    start = time.perf_counter()
    first = pbcompare.pb_time_went(report, cross, folder=DRIVE_1134, lap=2)
    first_s = time.perf_counter() - start
    read_once = dict(parses)
    assert read_once["lap"] >= 1 and read_once["facts"] >= 1, \
        f"the first ask read nothing, so the second cannot be measured: {read_once}"

    start = time.perf_counter()
    second = pbcompare.pb_time_went(report, cross, folder=DRIVE_1134, lap=2)
    second_s = time.perf_counter() - start
    print(f"\nthe PB corner comparison on the 11:34 drive: {first_s * 1000:.0f} ms first, "
          f"{second_s * 1000:.2f} ms cached, {len(first['rows'])} corners, "
          f"reads {read_once} then {dict(parses)}")
    assert second == first
    assert dict(parses) == read_once, \
        f"the cached answer read the laps again: {read_once} then {dict(parses)}"
    assert second_s < max(0.25, first_s / 2), \
        (f"the cached answer cost {second_s * 1000:.0f} ms against the first ask's "
         f"{first_s * 1000:.0f} ms")


# --------------------------------------------------------------------------------- the release's rule
def test_the_report_prints_the_two_numbers_now_the_driver_placed_them() -> None:
    """The driver placed the column and the PB comparison (2026-12-02): the Report uses them.

    This test used to assert the opposite, that no page imported `pbcompare` — the data was built
    before the placement was approved. The driver approved it (a "vs all-time best" column beside "vs best",
    and the three ranked corners measurable against the PB), so this pins that the Report asks for
    them and that the column is in the table it draws.
    """
    root = Path(__file__).resolve().parents[1]
    assert "pbcompare" in (root / "core/serve.py").read_text(encoding="utf-8", errors="replace"), \
        "the Report does not ask for the PB comparison"
    assert "vs all-time best" in (root / "core/serve.py").read_text(encoding="utf-8",
                                                                   errors="replace")


# ------------------------------------------------------------------- one answer, both places (K6)
@needs(DRIVE_1603, "the native 16:03 Nordschleife folder")
@needs(DRIVE_1604, "the 16:04 SimHub Nordschleife folder")
@needs_text_laps(DRIVE_1603, "the test builds the copy from the native folder's text lap files; a "
                            "converted drive has records instead")
def test_the_copy_answers_the_same_about_its_record_in_both_places(tmp_path: Path) -> None:
    """Rig 2026-12-03 (§8, the fifth failure): `record_copy` said "no record" and the PB did not.

    `pb.record_copy(16:04)` answered `None` on the rig — "this copy has no record" — while the PB
    taken from that same folder carried the native window's `dry/cold`, because `record_answers` went
    on merging that record lap by lap. Two parts of the app disagreeing about whether a drive has a
    native record. The cause was K6's: the 16:04 window's numbering slips by one (its lap 11 is a
    0.022 s wrap), so the mapping held two offsets (0 and 1) and `record_copy` refused a numbering
    that does not hold "over the run" — instead of stating the offset where it starts, which is what
    the per-lap mapping is for.

    The rig's shape is built here (its 16:03 window has 17 laps, the development checkout's copy 13;
    `_rig_evening` adds the rig's four), so the case is the one the rig read.
    """
    from test_g45_k2_k3_k4 import _rig_evening

    native, copy, _restarted = _rig_evening(tmp_path)
    folders = sessions.list_session_folders(copy.parent)
    record = pb.record_copy(copy, folders=folders)
    best = pb.personal_best(copy, conditions="any", folders=folders)
    assert best is not None, "the fixture has no PB at all"
    stated = pb.condition_key(best.conditions)
    if record is None:
        assert stated == "unknown", f"the copy claims a weather nothing here states: {stated}"
    else:
        assert record[0] == native, record
        assert record[1] == 0, record           # the numbering starts at 0; it slips at lap 12
        assert stated == "dry/cold", f"the copy did not take the record's weather: {stated}"
