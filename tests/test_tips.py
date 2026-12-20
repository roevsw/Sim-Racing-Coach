"""The main mistake in plain words: CONTRACT §7's `Finding` and §8's `Tip`, from stored findings.

What this file proves, each test failing without the code it is about:

* the phrase book covers CONTRACT §7's frozen vocabulary and every action is one imperative
  sentence of at most 90 characters, even beside a long corner label;
* `findings_from_report` turns a drive's stored findings into `Finding` records: the contract's
  kinds only (a `crash` is a lap verdict, not a finding), a measured time value only, no finding
  from a lap whose costs are not meaningful (a stall, a cut, an out-lap) and no finding from a
  `link`; the order of the stored lists does not matter;
* a tip rests only on evidence — `medium`/`high` confidence and a cost above the accounting
  resolution — and a drive with thin evidence says nothing at all;
* the same findings always give the same three tips, in CONTRACT §8's total order
  (`time_value_s` descending, then corner number, then kind, then finding id), one tip per mistake
  at a corner with the laps it rests on, and `?corner=` gives one sentence for any corner picked;
* the Report tab prints the tips with their laps and the corner picker, the switch `?tips=0`
  turns the panel off, and the API route `/api/sessions/{id}/tips` answers CONTRACT §10's `[Tip]`
  without touching the drive's stored record;
* the phone page (`/tips` on the second-screen listener) shows the same tips, the same corner
  picker, the three colour modes, and stays read-only, token-protected, private-peers-only and
  cheap: it reads the stored record, never builds one, and answers from its cache.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from analysis import tips
from core import contract as C

TOKEN = "Ab3xY9mQ" * 3
DRIVER = "192.168.1.60"


# ------------------------------------------------------------------------------------------ fixtures
CORNERS = [
    {"id": 1, "label": "T1", "entry_m": 100.0, "apex_m": 150.0, "exit_m": 200.0},
    {"id": 2, "label": "Lesmo 1", "entry_m": 400.0, "apex_m": 450.0, "exit_m": 500.0},
    {"id": 3, "label": "Curva della Roggia Molto Lunga 3", "entry_m": 700.0, "apex_m": 750.0,
     "exit_m": 800.0},
]


def flag(kind: str, distance: float, cost: float | None, *, end: float | None = None,
         confidence: str = "medium", **extra) -> dict:
    """One stored finding in the shape `analysis.report` writes into `per_lap[i]['flags']`."""
    item = {"kind": kind, "distance_m": distance,
            "end_m": distance + 20.0 if end is None else end,
            "duration_s": 0.5, "confidence": confidence, "cause": "measured",
            "evidence": {}, "cost_s": cost, "corner": None,
            "where": extra.pop("where", f"{distance:.0f} m"), "what": "did a thing",
            "sentence": f"did a thing at {distance:.0f} m"}
    if kind == "line_offset":
        item["evidence"] = {"lateral_offset_m": extra.pop("lateral", 5.0)}
    item["evidence"].update(extra)
    return item


def lap_corner(number: int, corner: dict) -> dict:
    """A corner row of one lap, as the Report's every-corner table reads it."""
    return {"id": corner["id"], "label": corner["label"], "name": None, "section": None,
            "entry_m": corner["entry_m"], "apex_m": corner["apex_m"], "exit_m": corner["exit_m"],
            "time_lost_s": 0.1, "carry_lost_s": 0.0, "brake_point_m": None, "differences": [],
            "zones": {}}


def make_report(per_lap: list[dict], *, corners: list[dict] | None = None,
                laps: list[dict] | None = None) -> dict:
    return {
        "session_id": "2026-01-01_1200_ams2_test-ring_gp",
        "game": "AMS2", "track": "Test Ring", "layout": "GP", "car": "F-HIT",
        "date_utc": "2026-01-01T12:00:00Z", "track_length_m": 1000.0,
        "reference_lap": 2, "best_lap": 2,
        "laps": laps if laps is not None else [
            {"number": 1, "type": "timed", "valid": True, "time_s": 60.0, "delta_s": 1.0},
            {"number": 2, "type": "timed", "valid": True, "time_s": 59.0, "delta_s": 0.0},
        ],
        "corners": list(CORNERS) if corners is None else corners,
        "per_lap": per_lap, "notes": [], "missing": [], "unreadable": [], "sections": [],
    }


def one_lap_report(flags: list[dict], **kwargs) -> dict:
    return make_report([{"number": 1, "corners": [lap_corner(1, c) for c in CORNERS],
                         "flags": flags, "costs_meaningful": True}], **kwargs)


def write_fake_drive(pool: Path, name: str, report: dict, *, track: str = "Test Ring",
                     car: str = "F-HIT") -> Path:
    """A session folder with `session.json` and its stored report record, as the app writes them."""
    from laps import facts

    folder = pool / name
    (folder / "laps").mkdir(parents=True, exist_ok=True)
    (folder / "laps" / "lap_001.csv").write_text("t_s,lap_dist_m\n0.0,0.0\n", encoding="utf-8")
    (folder / "session.json").write_text(json.dumps({
        "track": track, "layout": "GP", "car": car, "car_class": "F-HIT",
        "date_utc": "2026-01-01T12:00:00Z", "game": "AMS2", "source": "native",
        "sample_hz": 60.0, "track_length_m": 1000.0, "format_version": 1,
        "laps": report["laps"],
    }), encoding="utf-8")
    record = dict(report, session_id=name, track=track, car=car)
    assert facts.write_drive(folder, record), "the test's stored record was not written"
    return folder


# ------------------------------------------------------------------------------------ phrase book
def test_the_phrase_book_covers_the_frozen_vocabulary() -> None:
    """Every CONTRACT §7 kind has a phrase; `line_offset` has one per direction and nothing else."""
    expected = (set(C.FINDING_KINDS) - {"line_offset"}) | {"line_offset_inside", "line_offset_outside"}
    assert set(tips.PHRASE_BOOK) == expected
    for key, phrase in tips.PHRASE_BOOK.items():
        assert phrase.input in C.TIP_INPUTS, key
        assert phrase.action.strip() and phrase.plain.strip(), key


def test_every_action_is_one_sentence_of_at_most_90_characters() -> None:
    for key, phrase in tips.PHRASE_BOOK.items():
        short = tips.action_for(key, "Lesmo 1")
        assert len(short) <= 90, (key, len(short))
        assert short.endswith("."), (key, short)
        # a corner label longer than the sentence can carry falls back to the plain advice
        long = tips.action_for(key, "Curva " + "x" * 100)
        assert len(long) <= 90, (key, len(long))
        assert long == phrase.plain
    with pytest.raises(KeyError):
        tips.action_for("not_a_kind", "T1")


# --------------------------------------------------------------------------- findings from a report
def test_findings_keeps_the_contract_vocabulary_and_measured_values() -> None:
    report = one_lap_report([
        flag("late_brake", 120.0, 0.250, confidence="high", brake_point_m=118.0),
        flag("crash", 150.0, None),
        flag("understeer", 160.0, None),          # no measured value: not emitted (§7)
        flag("made_up_kind", 170.0, 1.0),         # outside the frozen vocabulary
        flag("line_offset", 420.0, 0.300, lateral=-4.5),
    ])
    findings = tips.findings_from_report(report)
    assert [f.kind for f in findings] == ["line_offset", "late_brake"]
    by_kind = {f.kind: f for f in findings}
    assert by_kind["late_brake"].finding_id == "lap001:late_brake:120.0-140.0"
    assert by_kind["late_brake"].lap_number == 1
    assert by_kind["late_brake"].corner_id == "AMS2:Test Ring:GP:001"
    assert by_kind["late_brake"].zone == "braking"
    assert by_kind["late_brake"].time_value_s == 0.25
    assert by_kind["late_brake"].confidence == "high"
    assert by_kind["late_brake"].message_key == "late_brake"
    assert all(f.message_key in tips.PHRASE_BOOK for f in findings), "every key names a phrase"
    assert by_kind["late_brake"].metrics["brake_point_m"] == 118.0
    assert by_kind["line_offset"].message_key == "line_offset_inside"
    assert by_kind["line_offset"].corner_id == "AMS2:Test Ring:GP:002"
    assert by_kind["line_offset"].zone == "braking"


def test_findings_are_ordered_by_the_contract_and_ignore_the_input_order() -> None:
    flags = [flag("late_brake", 120.0, 0.100), flag("lock_up", 430.0, 0.300),
             flag("wheelspin", 720.0, 0.200)]
    report = one_lap_report(flags)
    expected = [f.finding_id for f in tips.findings_from_report(report)]
    assert expected == [f.finding_id for f in C.rank_findings(tips.findings_from_report(report))]
    assert expected[0].startswith("lap001:lock_up")
    for seed in range(8):
        shuffled = list(flags)
        random.Random(seed).shuffle(shuffled)
        assert [f.finding_id for f in tips.findings_from_report(one_lap_report(shuffled))] == expected


def test_a_lap_whose_costs_are_not_meaningful_and_a_link_give_no_finding() -> None:
    laps = [
        {"number": 1, "type": "timed", "valid": True, "time_s": 60.0, "delta_s": 1.0},
        {"number": 2, "type": "link", "valid": False, "time_s": 20.0, "delta_s": None},
    ]
    report = make_report([
        {"number": 1, "flags": [flag("late_brake", 120.0, 0.4)], "costs_meaningful": False},
        {"number": 2, "flags": [flag("late_brake", 120.0, 0.4)], "costs_meaningful": True},
    ], laps=laps)
    assert tips.findings_from_report(report) == []


# ---------------------------------------------------------------------------- evidence and silence
@pytest.mark.parametrize("confidence, cost, expected", [
    ("high", 0.500, True),
    ("medium", 0.021, True),
    ("medium", 0.020, False),     # at the resolution: cannot be told from the arithmetic
    ("medium", 0.005, False),
    ("low", 0.500, False),        # measured but not convicted
    ("high", -0.500, False),      # gained time: a line worth copying, not a mistake
])
def test_a_tip_rests_only_on_evidence(confidence: str, cost: float, expected: bool) -> None:
    report = one_lap_report([flag("late_brake", 120.0, cost, confidence=confidence)])
    assert bool(tips.tips_for_report(report)) is expected


def test_a_drive_with_thin_evidence_says_nothing_at_all() -> None:
    report = one_lap_report([
        flag("late_brake", 120.0, 0.010, confidence="medium"),
        flag("understeer", 420.0, 0.300, confidence="low"),
        flag("wheelspin", 720.0, None, confidence="high"),
    ])
    assert tips.findings_from_report(report) != []          # the findings exist...
    assert tips.tips_for_report(report) == []               # ...and no tip is made of them
    assert tips.tips_payload(report) == []
    assert tips.tip_for_corner(report, 1) is None


# --------------------------------------------------------------------- ranking and determinism (§8)
def test_ranking_is_the_contract_total_order() -> None:
    """Equal times: corner number ascending, then kind ascending, then finding id ascending."""
    report = one_lap_report([
        flag("late_brake", 420.0, 0.100),     # corner 2, late_brake
        flag("lock_up", 120.0, 0.100),        # corner 1, lock_up
        flag("late_brake", 120.0, 0.100),     # corner 1, late_brake (before lock_up)
        flag("wheelspin", 720.0, 0.300),      # corner 3, the largest
    ])
    tips_list = tips.tips_for_report(report)
    assert [t.corner_label for t in tips_list] == ["Curva della Roggia Molto Lunga 3", "T1", "T1"]
    assert [t.rank for t in tips_list] == [1, 2, 3]
    # T1 has two equal 0.100 s findings of different kinds: kind ascending puts `late_brake` before
    # `lock_up`, and corner number ascending puts both T1 tips before Lesmo 1 (corner 2, also 0.100)
    assert "late_brake" in tips_list[1].evidence_finding_ids[0]
    assert "lock_up" in tips_list[2].evidence_finding_ids[0]
    four = tips.tips_for_report(report, limit=4)
    assert four[3].corner_label == "Lesmo 1"
    assert four[3].action == "Brake earlier at Lesmo 1 and release the pedal smoothly."


def test_shuffling_the_findings_never_changes_the_tips() -> None:
    findings = [f for f in tips.findings_from_report(one_lap_report([
        flag("late_brake", 120.0, 0.250), flag("lock_up", 430.0, 0.250),
        flag("wheelspin", 720.0, 0.250), flag("understeer", 440.0, 0.250),
        flag("off_track", 710.0, 0.100, confidence="high"),
    ]))]
    expected = tips.tips_from_findings(findings, labels=tips.corner_labels(one_lap_report([])))
    assert len(expected) == 3
    for seed in range(10):
        shuffled = list(findings)
        random.Random(seed).shuffle(shuffled)
        got = tips.tips_from_findings(shuffled, labels=tips.corner_labels(one_lap_report([])))
        assert [(t.rank, t.corner_id, t.input, t.time_value_s, t.action, t.evidence_finding_ids)
                for t in got] == [(t.rank, t.corner_id, t.input, t.time_value_s, t.action,
                                   t.evidence_finding_ids) for t in expected]


def test_one_mistake_across_laps_is_one_tip_with_all_its_laps() -> None:
    laps = [
        {"number": 5, "type": "timed", "valid": True, "time_s": 60.0, "delta_s": 1.0},
        {"number": 6, "type": "timed", "valid": True, "time_s": 60.5, "delta_s": 1.5},
    ]
    report = make_report([
        {"number": 5, "flags": [flag("late_brake", 420.0, 0.150)], "costs_meaningful": True},
        {"number": 6, "flags": [flag("late_brake", 421.0, 0.200),
                                flag("lock_up", 120.0, 0.100)], "costs_meaningful": True},
    ], laps=laps)
    tips_list = tips.tips_for_report(report)
    assert len(tips_list) == 2
    top = tips_list[0]
    assert top.corner_id == "AMS2:Test Ring:GP:002"
    assert top.time_value_s == 0.35                       # 0.150 + 0.200: what it cost over the drive
    assert top.evidence_finding_ids == ["lap006:late_brake:421.0-441.0",
                                        "lap005:late_brake:420.0-440.0"]
    payload = tips.tips_payload(report)
    assert payload[0]["laps"] == [5, 6]
    assert payload[1]["laps"] == [6]
    assert set(payload[0]) == {"rank", "corner_id", "corner_label", "zone", "input", "time_value_s",
                               "action", "evidence_finding_ids", "laps"}


def test_a_line_inside_and_a_line_outside_at_one_corner_are_two_sentences() -> None:
    report = one_lap_report([
        flag("line_offset", 420.0, 0.300, lateral=6.0),     # ran wide
        flag("line_offset", 460.0, 0.200, lateral=-4.0),    # cut in
    ])
    actions = [t.action for t in tips.tips_for_report(report)]
    assert actions == ["Tighten the line at Lesmo 1: the car ran wide.",
                       "Open the line at Lesmo 1: the car cut inside."]


def test_a_corner_label_too_long_for_the_sentence_falls_back_to_the_plain_advice() -> None:
    long_corner = {"id": 9, "label": "Curva della Roggia Molto Lunga Davvero Davvero 9",
                   "entry_m": 700.0, "apex_m": 750.0, "exit_m": 800.0}
    report = one_lap_report([flag("late_brake", 720.0, 0.400)], corners=[long_corner])
    tip = tips.tips_for_report(report)[0]
    assert len(tip.action) <= 90
    assert tip.action == tips.PHRASE_BOOK["late_brake"].plain
    assert tip.corner_label == long_corner["label"]


def test_a_finding_with_no_corner_still_gets_a_tip_at_its_own_place() -> None:
    report = one_lap_report([flag("late_brake", 950.0, 0.300, where="950 m")])
    tip = tips.tips_for_report(report)[0]
    assert tip.corner_id is None
    assert tip.corner_label == "950 m"
    assert "950 m" in tip.action


# ------------------------------------------------------------------------------- one corner picked
def test_any_corner_the_driver_picks_gives_one_sentence() -> None:
    report = make_report([
        {"number": 1, "flags": [flag("late_brake", 420.0, 0.300),
                                flag("lock_up", 120.0, 0.400)],
         "costs_meaningful": True},
    ])
    by_number = tips.tip_for_corner(report, 2)
    by_id = tips.tip_for_corner(report, "AMS2:Test Ring:GP:002")
    by_label = tips.tip_for_corner(report, "lesmo 1")
    assert by_number is not None
    assert by_number.action == by_id.action == by_label.action == (
        "Brake earlier at Lesmo 1 and release the pedal smoothly.")
    assert by_number.rank == 1
    assert tips.tips_payload(report, corner="2") == [
        {**tips.tip_to_dict(by_number), "laps": [1]}]
    assert tips.tip_for_corner(report, 99) is None
    assert tips.tips_payload(report, corner="99") == []


def test_a_picked_corner_with_thin_evidence_gives_no_sentence() -> None:
    report = one_lap_report([flag("late_brake", 120.0, 0.005)])
    assert tips.resolve_corner(report, 1) == ("AMS2:Test Ring:GP:001", "T1")
    assert tips.tip_for_corner(report, 1) is None


# ------------------------------------------------------------------------------------ the Report tab
def test_the_report_tab_prints_the_top_three_tips_with_their_laps() -> None:
    from core.serve import _report_body

    report = one_lap_report([
        flag("late_brake", 120.0, 0.250, confidence="high"),
        flag("lock_up", 430.0, 0.200),
        flag("wheelspin", 720.0, 0.150),
        flag("understeer", 140.0, 0.050),
    ])
    html = _report_body(report, None)
    assert "<h3>Tips</h3>" in html
    assert "<ol class=\"tips\">" in html
    assert "Brake earlier at T1 and release the pedal smoothly." in html
    assert "0.25 s · lap 1" in html
    assert "hide tips" in html and "tips=0" in html
    # the every-corner table's names are links to pick that corner
    assert "corner=1'" in html and "corner=2'" in html
    # the tips list is not the ranked-corner list the Report has always printed
    assert html.index("<ol class=\"tips\">") < html.index("<h3>Laps</h3><table>")


def test_the_report_tab_says_nothing_when_the_evidence_is_thin() -> None:
    from core.serve import _report_body

    report = one_lap_report([flag("late_brake", 120.0, 0.005)])
    html = _report_body(report, None)
    assert "<h3>Tips</h3>" not in html
    assert "<ol class=\"tips\">" not in html
    assert "hide tips" not in html


def test_the_report_tab_picks_one_corner_and_the_switch_turns_tips_off() -> None:
    from core.serve import _report_body

    report = one_lap_report([flag("late_brake", 420.0, 0.300), flag("lock_up", 120.0, 0.400)])
    picked = _report_body(report, None, corner="2")
    assert 'id="corner-tip"' in picked
    assert "Brake earlier at Lesmo 1 and release the pedal smoothly." in picked
    thin = _report_body(report, None, corner="3")
    assert "nothing clear at this corner in this drive" in thin
    unknown = _report_body(report, None, corner="99")
    assert "There is no corner 99 in this drive." in unknown
    off = _report_body(report, None, tips=False)
    assert "<h3>Tips</h3>" not in off and "<ol class=\"tips\">" not in off
    assert "show tips" in off and "tips=1" in off


# ------------------------------------------------------------------------------- the API route
def test_the_tips_route_answers_contract_tips_and_leaves_the_record_alone(tmp_path, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from core import serve
    from laps import facts

    pool = tmp_path / "sessions"
    report = one_lap_report([flag("late_brake", 420.0, 0.300, confidence="high"),
                             flag("lock_up", 120.0, 0.400)])
    folder = write_fake_drive(pool, "2026-01-01_1200_ams2_test-ring_f-hit", report)
    record_file = facts.drive_path(folder)
    before = record_file.read_bytes()
    previous = serve.SESSIONS_DIR
    serve.SESSIONS_DIR = pool
    serve._service = None
    serve._REPORT_CACHE.clear()
    try:
        client = TestClient(serve.app)
        answer = client.get(f"/api/sessions/{folder.name}/tips")
        assert answer.status_code == 200
        payload = answer.json()
        assert [tip["rank"] for tip in payload] == [1, 2]
        assert payload[0]["corner_label"] == "T1"
        assert payload[0]["action"] == "Ease the brake at T1 so the wheels keep turning."
        assert payload[0]["laps"] == [1]
        assert payload[1]["corner_label"] == "Lesmo 1"
        assert payload[1]["action"] == "Brake earlier at Lesmo 1 and release the pedal smoothly."
        one = client.get(f"/api/sessions/{folder.name}/tips", params={"corner": "1"})
        assert one.status_code == 200 and one.json()[0]["corner_label"] == "T1"
        none = client.get(f"/api/sessions/{folder.name}/tips", params={"corner": "99"})
        assert none.status_code == 200 and none.json() == []
    finally:
        serve.SESSIONS_DIR = previous
        serve._REPORT_CACHE.clear()
    assert record_file.read_bytes() == before, "the tips route rewrote the drive's stored record"
    assert facts.read_drive(folder) is not None, "the tips route made the stored record stale"


# ---------------------------------------------------------------------------------- the phone page
def a_screen(sessions_dir: Path):
    from core import second_screen

    return second_screen.SecondScreen(port=0, token=TOKEN, sessions_dir=sessions_dir,
                                      state=lambda: {"recording": False})


def test_the_phone_page_shows_the_same_tips_with_their_laps(tmp_path) -> None:
    pool = tmp_path / "sessions"
    report = one_lap_report([flag("late_brake", 420.0, 0.300, confidence="high"),
                             flag("lock_up", 120.0, 0.400)])
    folder = write_fake_drive(pool, "2026-01-01_1200_ams2_test-ring_f-hit", report)
    screen = a_screen(pool)
    answer = screen.handle("GET", f"/tips?t={TOKEN}&session={folder.name}", DRIVER)
    assert answer.status == 200
    page = answer.body.decode("utf-8")
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in page
    assert "Brake earlier at Lesmo 1 and release the pedal smoothly." in page
    assert "Ease the brake at T1 so the wheels keep turning." in page
    assert "0.30 s · lap 1" in page and "0.40 s · lap 1" in page
    assert "theme-grey" in page and "theme-dark" in page and "simcoach.theme" in page
    assert page.count("data-theme=") == 3, "the phone page offers the three colour modes"
    assert '<select id="corner" name="corner">' in page and "2 · Lesmo 1" in page
    assert "method=\"post\"" not in page, "the phone page offers no write"
    from installer import script_check

    assert script_check.check_page(page, "tips") == [], "the phone page's script does not parse"
    # the newest drive is the default when no session is named, and `?s=` is the same as `?session=`
    default = screen.handle("GET", f"/tips?t={TOKEN}", DRIVER).body.decode("utf-8")
    assert "Brake earlier at Lesmo 1" in default
    short = screen.handle("GET", f"/tips?t={TOKEN}&s={folder.name}", DRIVER).body.decode("utf-8")
    assert "Brake earlier at Lesmo 1" in short
    # the full drive report is linked exactly when this listener serves one (`/report`)
    from core import second_screen

    assert ("/report?" in page) == ("/report" in second_screen.ROUTES)
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(second_screen.ROUTES, "/report", "report")
        linked = screen.handle("GET", f"/tips?t={TOKEN}&session={folder.name}",
                               DRIVER).body.decode("utf-8")
    assert f"/report?t={TOKEN}&amp;s={folder.name}" in linked


def test_the_phone_page_answers_a_picked_corner_or_says_there_is_nothing_clear(tmp_path) -> None:
    pool = tmp_path / "sessions"
    report = one_lap_report([flag("late_brake", 420.0, 0.300, confidence="high")])
    folder = write_fake_drive(pool, "2026-01-01_1200_ams2_test-ring_f-hit", report)
    screen = a_screen(pool)
    picked = screen.handle("GET", f"/tips?t={TOKEN}&session={folder.name}&corner=2",
                           DRIVER).body.decode("utf-8")
    assert 'id="corner-tip"' in picked
    assert "Brake earlier at Lesmo 1 and release the pedal smoothly." in picked
    thin = screen.handle("GET", f"/tips?t={TOKEN}&session={folder.name}&corner=1",
                         DRIVER).body.decode("utf-8")
    assert "Nothing clear at this corner in this drive." in thin
    unknown = screen.handle("GET", f"/tips?t={TOKEN}&session={folder.name}&corner=77",
                            DRIVER).body.decode("utf-8")
    assert "There is no corner 77 in this drive." in unknown


def test_the_phone_page_never_builds_a_report_and_caches_what_it_read(tmp_path, monkeypatch) -> None:
    from laps import facts

    pool = tmp_path / "sessions"
    report = one_lap_report([flag("late_brake", 420.0, 0.300, confidence="high")])
    folder = write_fake_drive(pool, "2026-01-01_1200_ams2_test-ring_f-hit", report)
    screen = a_screen(pool)
    first = screen.handle("GET", f"/api/tips?t={TOKEN}&session={folder.name}", DRIVER)
    assert first.status == 200 and json.loads(first.body)["tips"][0]["laps"] == [1]
    calls = []
    real = facts.read_drive

    def counting(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(facts, "read_drive", counting)
    again = screen.handle("GET", f"/api/tips?t={TOKEN}&session={folder.name}", DRIVER)
    assert again.status == 200 and not calls, "the second request re-read the stored record"

    # a drive whose record does not exist yet is answered honestly and never built here
    bare = pool / "2026-01-02_1200_ams2_test-ring_f-hit"
    bare.mkdir()
    (bare / "session.json").write_text(json.dumps({"track": "Test Ring", "car": "F-HIT"}),
                                       encoding="utf-8")
    ready = screen.handle("GET", f"/tips?t={TOKEN}&session={bare.name}", DRIVER)
    assert ready.status == 200 and "not ready yet" in ready.body.decode("utf-8")
    assert not facts.drive_path(bare).exists(), "the phone route built a report"


def test_the_phone_page_escapes_everything_it_prints(tmp_path) -> None:
    pool = tmp_path / "sessions"
    report = one_lap_report([flag("late_brake", 420.0, 0.300, confidence="high")],
                            corners=[{"id": 1, "label": "<script>alert(1)</script>",
                                      "entry_m": 400.0, "apex_m": 450.0, "exit_m": 500.0}])
    folder = write_fake_drive(pool, "2026-01-01_1200_ams2_test-ring_f-hit", report,
                              track="<img src=x onerror=alert(1)>")
    page = a_screen(pool).handle("GET", f"/tips?t={TOKEN}&session={folder.name}",
                                 DRIVER).body.decode("utf-8")
    assert "<script>alert(1)</script>" not in page
    assert "<img src=x" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page


def test_the_phone_tips_route_keeps_the_token_peer_and_read_only_rules(tmp_path) -> None:
    from core import second_screen, serve

    assert second_screen.ROUTES.get("/tips") == "tips"
    assert second_screen.ROUTES.get("/api/tips") == "tips_json"
    screen = a_screen(tmp_path / "sessions")
    assert screen.handle("GET", "/tips", DRIVER).status == 401
    assert screen.handle("GET", "/tips?t=wrong", DRIVER).status == 401
    assert screen.handle("GET", f"/tips?t={TOKEN}", "8.8.8.8").status == 403
    posted = screen.handle("POST", f"/tips?t={TOKEN}", DRIVER)
    assert posted.status == 405 and "read-only" in posted.body.decode("utf-8")
    assert screen.handle("GET", f"/tips?t={TOKEN}", DRIVER).status == 200  # no drive: still a page
    assert screen.handle("GET", f"/api/tips?t={TOKEN}", DRIVER).status == 200
    for route in serve.app.routes:
        if "POST" in (getattr(route, "methods", set()) or set()):
            assert getattr(route, "path", "") not in second_screen.ROUTES


def test_the_tips_module_never_pulls_in_the_server() -> None:
    """CONTRACT §12: `analysis` never imports `core.serve`."""
    import subprocess
    import sys

    code = ("import sys, analysis.tips; print('core.serve' in sys.modules)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         encoding="utf-8", check=True)
    assert out.stdout.strip() == "False"


# ------------------------------------------------------------------------ what was skipped (§13 D2)
def test_what_the_tips_could_not_use_is_named() -> None:
    bare = {"session_id": "x", "laps": [], "per_lap": [], "corners": []}
    assert tips.unsupported_from_report(bare) == ["tips: the drive's report holds no per-lap findings"]
    failed = one_lap_report([flag("late_brake", 120.0, 0.300)])
    failed["per_lap"][0]["flags_error"] = "ValueError: bad rows"
    failed["corners"] = []
    said = tips.unsupported_from_report(failed)
    assert any("lap(s) 1" in line for line in said), said
    assert any("no corners were detected" in line for line in said), said
    assert tips.unsupported_from_report(one_lap_report([flag("late_brake", 120.0, 0.300)])) == []


def test_zones_follow_the_corner_apex_and_duplicate_ids_are_stable() -> None:
    report = one_lap_report([
        flag("late_brake", 110.0, 0.100, end=130.0),       # before the apex at 150 -> braking
        flag("understeer", 140.0, 0.200, end=160.0),       # straddles the apex -> apex
        flag("wheelspin", 170.0, 0.300, end=190.0),        # after the apex -> exit
        flag("late_brake", 110.0, 0.100, end=130.0),       # the same finding stored twice
    ])
    findings = tips.findings_from_report(report)
    by_id = {f.finding_id: f for f in findings}
    assert by_id["lap001:late_brake:110.0-130.0"].zone == "braking"
    assert by_id["lap001:understeer:140.0-160.0"].zone == "apex"
    assert by_id["lap001:wheelspin:170.0-190.0"].zone == "exit"
    assert "lap001:late_brake:110.0-130.0#2" in by_id, "a repeated finding keeps its own id"
    assert by_id["lap001:late_brake:110.0-130.0#2"].zone == "braking"


def test_a_hand_built_contract_finding_makes_a_contract_tip() -> None:
    """The builder works on `core.contract.Finding` objects, not only on a report dict."""
    finding = C.Finding("f-1", "late_brake", 4, "AMS2:Test Ring:GP:002", "braking", 420.0, 0.250,
                        {"where": "Lesmo 1"}, "high", "late_brake")
    made = tips.tips_from_findings([finding], labels={"AMS2:Test Ring:GP:002": "Lesmo 1"})
    assert len(made) == 1
    tip = made[0]
    assert isinstance(tip, C.Tip)
    assert tip.rank == 1 and tip.corner_id == "AMS2:Test Ring:GP:002"
    assert tip.corner_label == "Lesmo 1" and tip.zone == "braking" and tip.input == "brake"
    assert tip.time_value_s == 0.25
    assert tip.action == "Brake earlier at Lesmo 1 and release the pedal smoothly."
    assert tip.evidence_finding_ids == ["f-1"]
    assert set(tips.tip_to_dict(tip)) == {"rank", "corner_id", "corner_label", "zone", "input",
                                          "time_value_s", "action", "evidence_finding_ids"}
