"""G16a — one authority for lap type, validity and reason, on every page, for every real folder.

The defect (v0.3.7 rig check §3, `history-vs-report-v0.3.7.txt`): History and the Report printed
different types for the same lap in 12 of the rig's 15 sessions. Two readers, two rules:

* History (`core.session.summary`) asked `laps.read.classify_folder(lean=True)` and then
  `laps.classify.stated_lap`;
* the Report (`analysis.report.build_report`) built its own rows from `analysis.timeloss` traces and
  applied its own fragment rule on top (`in` for any lap whose rows cover less than a whole lap) —
  which turned a pit-lane out-lap into `in` — and drew a lap whose file holds two samples as
  `unreadable`, a statement about a *file* in the column that says what the *lap* is.

The rule this release writes down, and the answer to "which one is right" where the two disagreed:

1. **type** — the place rule wins over the fragment rule: a lap that began in the pit lane or ended
   there is `out`/`in` whatever fraction of the track its rows cover (G8a). A lap the reader calls
   `timed` whose rows cover a fraction of the track is `in` — a fragment of a flying lap is not one.
   So the Report's `in` for the 1604/Monza/SimHub first laps was wrong; History's `out` was right.
2. **valid** — the recording's claim AND the reader's; a sub-second time can never be a valid timed
   lap. History was right about the 1604 folder's 0.022 s and 0.041 s laps; the Report's
   "unreadable" said nothing about the lap at all.
3. **reason** — the recording's own `reason` key when it has one, the reader's otherwise, and never
   the *inferred* crash (`crashed`/`crashed_restart`), which only a full read can see: a lean
   History read cannot, so using it would print two sentences for one lap again. The crash's own
   place stays in `reason_label`/`reason_detail` and in the "what happened" column.

Everything below renders the real pages and compares the *cells the driver reads*, lap by lap.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from real_drives import drive

from analysis.report import build_report
from core.session import summary

HERE = Path(__file__).resolve().parent
REPO = HERE.parent

OLD = drive("2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3")
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")
IMOLA = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
CLEAN = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
CRASH = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")

#: every real recording in the development checkout — the acceptance list of the release
REAL_FOLDERS = [OLD, IMOLA_SIMHUB, IMOLA, CLEAN, CRASH, MONZA]

reason_missing = "the recording is in neither sessions/ nor .scratch/"

#: what the analysis showed at the base commit (f6b7eec), measured with the same calls — the
#: numbers this release may not move: the best lap History states, the Report's reference, and a
#: pinned gap per folder
BASE = {
    OLD.name: {"best": 452.860439, "reference": 10, "deltas": {10: 0.0, 12: 4.820}},
    IMOLA_SIMHUB.name: {"best": 118.868663, "reference": 3,
                        "deltas": {2: 13.311, 4: 2.144, 5: 35.125, 6: 3.934, 7: 7.159}},
    IMOLA.name: {"best": 118.865951, "reference": 3,
                 "deltas": {2: 10.729, 4: 2.150, 5: 35.152, 6: 3.967, 7: 7.173}},
    CLEAN.name: {"best": 482.199635, "reference": 3, "deltas": {2: 12.373, 3: 0.0}},
    CRASH.name: {"best": 452.920388, "reference": 10,
                 "deltas": {3: 18.699, 4: 17.017, 9: 0.384, 11: 4.845, 13: 44.878}},
    MONZA.name: {"best": 105.957419, "reference": 14,
                 "deltas": {3: 4.896, 5: 4.526, 8: 4.608, 9: 5.809}},
}


# ---------------------------------------------------------------------------------------- the pages
def _cells(row_html: str) -> list[str]:
    """The visible text of each `<td>` in one rendered row, tags stripped."""
    out = []
    for cell in re.findall(r"<td[^>]*>(.*?)</td>", row_html, re.S):
        text = re.sub(r"<[^>]+>", "", cell)
        out.append(re.sub(r"\s+", " ", text).replace("★", "").strip())
    return out


def _row_number(first_cell: str) -> int | None:
    match = re.match(r"^(\d+)$", first_cell.strip())
    return int(match.group(1)) if match else None


def history_rows(folder: Path, monkeypatch) -> dict[int, dict]:
    """History's lap table as the page draws it: lap, type, time, validity, why."""
    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", folder.parent)
    html, _invalid_rows, _updating = serve._session_blocks([summary(folder)], live_id=None,
                                                           allow_delete=False)
    rows: dict[int, dict] = {}
    for match in re.finditer(r"<tr[^>]*>(.*?)</tr>", html, re.S):
        cells = _cells(match.group(1))
        if len(cells) < 5:
            continue
        number = _row_number(cells[0])
        if number is None:
            continue
        rows[number] = {"type": cells[1], "time": cells[2], "validity": cells[3], "why": cells[4]}
    return rows


def report_rows(report: dict) -> dict[int, dict]:
    """The Report's lap table as the page draws it: lap, type, time, vs best, vs all-time best,
    validity, happened (G33 added the fifth column)."""
    from core import serve

    html = serve._report_body(report, None)
    rows: dict[int, dict] = {}
    for match in re.finditer(r"<tr[^>]*>(.*?)</tr>", html, re.S):
        cells = _cells(match.group(1))
        if len(cells) < 6:
            continue
        number = _row_number(cells[0])
        if number is None:
            continue
        rows[number] = {"type": cells[1], "time": cells[2], "delta": cells[3],
                        "pb": cells[4], "validity": cells[5], "why": cells[6]}
    return rows


def _served_rows(html: str) -> dict[int, dict]:
    """The same table read off a served page: the `<h3>Laps</h3>` table, lap by lap."""
    rows: dict[int, dict] = {}
    start = html.find("<h3>Laps</h3><table>")
    if start < 0:
        return rows
    for match in re.finditer(r"<tr[^>]*>(.*?)</tr>", html[start:].split("</table>", 1)[0], re.S):
        cells = _cells(match.group(1))
        if len(cells) < 6:
            continue
        number = _row_number(cells[0])
        if number is None:
            continue
        rows[number] = {"type": cells[1], "time": cells[2], "delta": cells[3],
                        "pb": cells[4], "validity": cells[5], "why": cells[6]}
    return rows


def answers(folder: Path) -> dict[int, dict]:
    """The one answer per lap, from the module that owns it — with a copy's record folded in.

    G45 (rig 2026-12-03 H1): a **copy** of a drive is answered by the record of that drive for the
    laps the pairing matched, and the app folds that in at one place (`laps.pb.record_answers`, used
    by `core.session.summary` for History and by `analysis.report` for the Report). The fold is
    applied here too, so this helper keeps asking the question it was written for — *are the pages
    the authority's answer, or is there a second one?* — instead of asking which of two windows is the
    record. `test_g16a_lean_and_full.answers` is the same helper for the same reason (G53, rig §2 A).
    """
    from dataclasses import replace

    from core.session import list_session_folders
    from laps.authority import lap_answers
    from laps.pb import record_answers

    plain = {number: answer for number, answer in lap_answers(folder).items()}
    for number, row in record_answers(folder, folders=list_session_folders(folder.parent)).items():
        if number not in plain:
            continue
        plain[number] = replace(plain[number], type=str(row.get("type") or plain[number].type),
                                valid=bool(row.get("valid")),
                                usable=bool(row.get("usable")),
                                validity_text=str(row.get("validity_text") or ""),
                                why_not=row.get("why_not"), reason=row.get("reason"))
    return {number: answer.to_dict() for number, answer in plain.items()}


def recorded_invalid(folder: Path) -> list[int]:
    """The laps the drive's own `session.json` records as invalid — the game's verdict, not ours.

    On the development Imola SimHub copy this is [1, 2, 6, 7]; on the rig's the driver deleted
    laps 1 and 2 (`deleted_laps: [1, 2]`), so the drive itself says [6, 7] (G19).
    """
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8-sig"))
    return sorted(int(lap["number"]) for lap in meta.get("laps") or [] if not lap.get("valid"))


# ------------------------------------------------------------------ the rule, without a recording
def test_the_validity_sentence_is_derived_from_the_key_alone() -> None:
    """One function spells a reason the same way for every page (no crash inference, no page)."""
    from laps import classify

    assert classify.validity_text("timed", True, None) == "valid"
    assert classify.validity_text("out", False, "pit_exit") == "invalid – pit exit"
    assert classify.validity_text("timed", False, "track_limits") == "invalid – track limits"
    assert classify.validity_text("timed", False, "paused", 168.0) == (
        "invalid – paused (the recording stood still for 168 s)")
    assert classify.validity_text("in", False, None) == "invalid"
    # a key the table does not know is still spelled, not dropped
    assert classify.validity_text("timed", False, "some_new_reason") == "invalid – some new reason"


def test_a_crash_the_lean_read_cannot_see_is_not_the_shown_reason() -> None:
    """History's lean read cannot infer a crash; the sentence may not rest on that inference."""
    from laps.classify import LapClassification, stated_lap

    entry = {"number": 7, "time_s": 689.017, "type": "timed", "valid": False}
    verdict = LapClassification(number=7, type="timed", valid=False, reason="crashed_restart",
                                confidence=0.9, evidence={"crash_before_restart": {"g": 3.0}})
    answer = stated_lap(entry, verdict=verdict, track_length_m=25_389.482)
    assert answer.type == "timed"
    assert answer.valid is False
    assert answer.reason == "restart", "the shown reason may not rest on the crash inference"
    assert answer.validity_text == "invalid – restart"

    # ...but a reason the recording itself states is not second-guessed
    recorded = {**entry, "reason": "crashed_restart"}
    assert stated_lap(recorded, verdict=verdict, track_length_m=25_389.482).validity_text == (
        "invalid – crashed, restarted")


# ------------------------------------------------------------------------ every real folder, twice
@pytest.mark.parametrize("folder", REAL_FOLDERS, ids=lambda path: path.name)
def test_history_and_the_report_print_the_same_answer_lap_by_lap(folder: Path,
                                                                 monkeypatch) -> None:
    """Render both pages for the folder and compare (type, valid, shown reason) for every lap."""
    if not (folder / "session.json").is_file():
        pytest.skip(f"{folder.name}: {reason_missing}")
    report = build_report(folder)
    history = history_rows(folder, monkeypatch)
    shown = report_rows(report)
    assert history, f"{folder.name}: History printed no lap table"
    missing_from_report = sorted(set(history) - set(shown))
    assert not missing_from_report, (
        f"{folder.name}: laps {missing_from_report} are on History and not in the Report")
    problems = []
    for number in sorted(history):
        human = history[number]
        page = shown[number]
        if human["type"] != page["type"]:
            problems.append(f"lap {number}: type History {human['type']!r} / Report {page['type']!r}")
        if (human["validity"] == "valid") != (page["validity"] == "valid"):
            problems.append(f"lap {number}: validity History {human['validity']!r} / "
                            f"Report {page['validity']!r}")
        if human["validity"] != page["validity"]:
            problems.append(f"lap {number}: sentence History {human['validity']!r} / "
                            f"Report {page['validity']!r}")
        # the why column: the Report may add the trace's own note after the lap's sentence, and since
        # G16b a standstill is stated beside the time instead (one fact, one place on the row), so an
        # empty Report why is accepted when the time cell carries the standstill sentence. The number
        # there is the difference between the two clocks (G16b's own measurement), not the longest gap
        # History names; both sentences say the same thing — the recording stood still inside the lap.
        if human["why"] and page["why"] != human["why"] and not page["why"].startswith(
                human["why"] + " — "):
            standstill_beside_time = (not page["why"] and "stood still" in human["why"].lower()
                                      and "stood still" in page["time"].lower())
            if not standstill_beside_time:
                problems.append(f"lap {number}: why History {human['why']!r} / Report {page['why']!r}")
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("folder", REAL_FOLDERS, ids=lambda path: path.name)
def test_the_answer_is_what_the_authority_states(folder: Path) -> None:
    """The pages are the authority's answer: the same values, from `laps.authority.lap_answers`.

    For a **copy** of a drive that answer is the record's for the laps the pairing matched (G45 H1,
    G53), which is what `answers` folds in here: the 19:01 window's own lap 5 is the same lap the
    native 16:03 recording states as valid, so `valid` is the answer on every page.
    """
    if not (folder / "session.json").is_file():
        pytest.skip(f"{folder.name}: {reason_missing}")
    accepted = answers(folder)
    details = {row["number"]: row for row in summary(folder)["lap_details"]}
    report = build_report(folder)
    rows = {lap["number"]: lap for lap in report["laps"]}
    rows.update({lap["number"]: lap for lap in report["missing"]})
    for number, answer in accepted.items():
        assert details[number]["type"] == answer["type"]
        assert details[number]["validity_text"] == answer["validity_text"]
        assert rows[number]["type"] == answer["type"], f"lap {number}"
        assert rows[number]["validity_text"] == answer["validity_text"], f"lap {number}"
        assert bool(rows[number]["valid"]) == bool(answer["valid"]), f"lap {number}"


# ----------------------------------------------------------------------------- the pinned defects
@pytest.mark.skipif(not (IMOLA_SIMHUB / "session.json").is_file(), reason=reason_missing)
def test_the_invalid_imola_simhub_laps_read_the_same_on_both_pages(monkeypatch) -> None:
    """The SimHub drive's invalid laps — the ones the game threw away — read the same on both pages.

    On the development copy they are laps 1, 2, 6 and 7. On the rig's the driver deleted laps 1
    and 2 (`deleted_laps: [1, 2]`), so the drive itself says 6 and 7 — deleting laps is a feature,
    and the expected answer is the drive's own `session.json` (G19).

    Lap 1, where this copy has it, is the one the two pages used to disagree about: History `out`
    (it left the pit lane, `pit_exit`), the Report `in` (the fragment rule beat the place rule).
    `out` is right.
    """
    report = build_report(IMOLA_SIMHUB)
    history = history_rows(IMOLA_SIMHUB, monkeypatch)
    shown = report_rows(report)
    invalid = sorted(number for number, row in history.items() if row["validity"] != "valid")
    assert invalid == recorded_invalid(IMOLA_SIMHUB), "History and the recording disagree"
    assert invalid, "the drive has no invalid lap — the two pages cannot disagree about one"
    if 1 in invalid:
        assert history[1]["type"] == "out" and shown[1]["type"] == "out"
        assert history[1]["validity"] == shown[1]["validity"] == "invalid – pit exit"
        assert "pit lane" in history[1]["why"] and "pit lane" in shown[1]["why"]
    for number in invalid:
        if number == 1:
            continue
        assert history[number]["type"] == "timed" == shown[number]["type"], number
        assert history[number]["validity"] == shown[number]["validity"] == (
            "invalid – crashed (inferred)"), number
    # the whole-lap gaps the analysis prints are untouched by the typing (base commit numbers);
    # a lap the driver deleted has no row to print a gap on
    for number, delta in ((4, "+2.144"), (5, "+35.125")):
        if number in shown:
            assert shown[number]["delta"] == delta, number


@pytest.mark.skipif(not (OLD / "session.json").is_file(), reason=reason_missing)
def test_the_1604_two_row_laps_read_invalid_with_the_physical_sentence(
        monkeypatch) -> None:
    """G8's remainder: laps 11, 13 and 14 of the old SimHub folder, pinned by name.

    The Report used to say `unreadable – could not be read — EmptyLap` (a statement about a file),
    History said `in, invalid`. Both now state the recording's lap — `in`, invalid — and the
    sentence that proves it: 0.022 s cannot be a lap of 25,389.5 m.
    """
    report = build_report(OLD)
    history = history_rows(OLD, monkeypatch)
    shown = report_rows(report)
    assert len(history) == 14 and len(shown) == 14, "every recorded lap is a row on both pages"
    for number, time_s in ((11, "0.022"), (13, "0.041"), (14, "22.687")):
        for page, rows in (("History", history), ("Report", shown)):
            row = rows[number]
            assert row["type"] == "in", f"{page} lap {number}: {row}"
            assert row["validity"].startswith("invalid"), f"{page} lap {number}: {row}"
            assert "cannot be a lap of 25,389.5 m" in row["why"], f"{page} lap {number}: {row}"
            assert f"{time_s} s cannot" in row["why"], f"{page} lap {number}: {row}"
        # the Report also keeps the file's own fact, beside the lap's sentence — in the driver's
        # words, with no path and no exception name (G8 leftover)
        assert "the file holds no usable rows" in shown[number]["why"]
        assert "EmptyLap" not in shown[number]["why"] and ".csv" not in shown[number]["why"]
    # the lap that IS a lap keeps its ★ and its gap. Its validity is the **game's** where the drive's
    # native recording is on disk beside it (the rig's `sessions/` holds every folder) and
    # `validity not known` where it is not (the development checkout's `.scratch/old/` holds the 16:04 window
    # alone): a SimHub window cannot state whether the game accepted a lap, so "valid" there was the
    # window's default and not evidence (G45). Either way the cell never carries the ★.
    assert shown[10]["validity"] in ("valid", "validity not known"), shown[10]["validity"]
    assert "★" not in shown[10]["validity"]
    assert shown[10]["delta"] == "+0.000" and shown[12]["delta"] == "+4.820"


# --------------------------------------------------------------------- all four tabs, one answer
@pytest.mark.skipif(not (IMOLA_SIMHUB / "session.json").is_file(), reason=reason_missing)
def test_every_tab_of_the_session_page_states_the_same_type_and_validity(monkeypatch) -> None:
    """Report, Graphs, Lines, Session: one answer per lap, whichever tab is open.

    The laps are the drive's own (`recorded_invalid`): the development copy has 1, 2, 6, 7, the
    rig's 6, 7 after the driver deleted laps 1 and 2 — so every expectation below is read out of
    the report this drive builds, never out of the copy the numbers were first measured on (G19).
    """
    from fastapi.testclient import TestClient

    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", IMOLA_SIMHUB.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    report = build_report(IMOLA_SIMHUB)
    wanted = {number: (lap["type"], lap["validity_text"])
              for number, lap in {**{l["number"]: l for l in report["laps"]},
                                  **{l["number"]: l for l in report["missing"]}}.items()}
    invalid = sorted(number for number, (_type, sentence) in wanted.items()
                     if sentence != "valid")
    assert invalid == recorded_invalid(IMOLA_SIMHUB), (invalid, recorded_invalid(IMOLA_SIMHUB))
    client = TestClient(serve.app)
    for tab in ("report", "graphs", "lines", "session"):
        page = client.get(f"/session/{IMOLA_SIMHUB.name}?tab={tab}")
        assert page.status_code == 200, tab
        text = page.text
        if tab == "report":
            # the table prints the type and the sentence in their own cells, lap by lap
            rows = _served_rows(text)
            for number, (lap_type, sentence) in wanted.items():
                assert rows[number]["type"] == lap_type, (number, rows[number])
                assert rows[number]["validity"] == sentence, (number, rows[number])
            assert "<td>out</td>" in text or 1 not in wanted, "the out-lap lost its type"
        elif tab in ("graphs", "lines"):
            # these tabs list the timed laps to draw: the sentence beside each is the same one the
            # Report's table prints for it (an out-lap is not a lap they can draw). This SimHub
            # drive carries no x/z, so Lines says so instead of drawing — checked just below.
            if tab == "graphs":
                for number in invalid:
                    if wanted[number][0] == "timed":
                        assert wanted[number][1] in text, (tab, number)
            else:
                assert "No x/z positions" in text, tab
        else:
            # the Session tab's lap strip lists every lap, out-laps included
            for number, (_lap_type, sentence) in wanted.items():
                assert sentence in text, (tab, number)
    # and the data behind every tab is one object, the authority's answer
    stated = answers(IMOLA_SIMHUB)
    for number, (lap_type, sentence) in wanted.items():
        assert (stated[number]["type"], stated[number]["validity_text"]) == (lap_type, sentence)


@pytest.mark.skipif(not (IMOLA / "session.json").is_file(), reason=reason_missing)
def test_the_lines_and_graphs_legends_name_the_lap_as_the_table_does(monkeypatch) -> None:
    """A drawn invalid lap says why in the legend — the same words as its row (G16a)."""
    from fastapi.testclient import TestClient

    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", IMOLA.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    client = TestClient(serve.app)
    for tab in ("lines", "graphs"):
        text = client.get(f"/session/{IMOLA.name}?tab={tab}&laps=3,2").text
        assert "invalid – the game invalidated this lap" in text, tab
    # the strip on the Session tab names it too
    strip = client.get(f"/session/{IMOLA.name}?tab=session").text
    assert "invalid – the game invalidated this lap" in strip


# ------------------------------------------------------------------- the analysis may not have moved
@pytest.mark.parametrize("folder", REAL_FOLDERS, ids=lambda path: path.name)
def test_the_best_lap_the_reference_and_the_gaps_did_not_move(folder: Path) -> None:
    """Best lap, reference and pinned gaps: the base commit's numbers, unchanged.

    The rule of G19: the driver may delete a lap, and then that lap's gap is gone with it — the
    drive's own news, never a failure. Every pinned lap that is still on the drive must still be
    where the base commit put it, and the reference may only move because the reference lap itself
    was deleted.
    """
    if not (folder / "session.json").is_file():
        pytest.skip(f"{folder.name}: {reason_missing}")
    base = BASE[folder.name]
    entry = summary(folder)
    report = build_report(folder)
    present = {lap["number"] for lap in report["laps"]}
    if not any(lap.get("time_s") is not None and abs(lap["time_s"] - base["best"]) <= 1e-3
               for lap in report["laps"]):
        pytest.skip(f"{folder.name}: the best lap of the pinned copy ({base['best']:.3f} s) is "
                    f"not on this one")
    assert entry["best_lap_s"] == pytest.approx(base["best"], abs=1e-6)
    if report["reference_lap"] != base["reference"] and base["reference"] not in present:
        pytest.skip(f"{folder.name}: the reference lap {base['reference']} was deleted from "
                    f"this copy; its gaps went with it")
    assert report["reference_lap"] == base["reference"], (
        f"{folder.name}: the reference moved from {base['reference']} to "
        f"{report['reference_lap']} and its lap is still on the drive")
    gaps = {lap["number"]: lap["delta_s"] for lap in report["laps"]
            if lap.get("delta_s") is not None}
    for number, expected in base["deltas"].items():
        if number not in present:
            continue                      # the driver deleted that lap: nothing to compare
        assert number in gaps, f"{folder.name}: lap {number} lost its gap"
        assert gaps[number] == pytest.approx(expected, abs=5e-4), (
            f"{folder.name} lap {number}: gap {gaps[number]} was {expected}")


@pytest.mark.skipif(not (OLD / "session.json").is_file(), reason=reason_missing)
def test_the_old_folder_still_has_a_real_best_lap() -> None:
    """G8d's numbers, still: ★ lap 10 at 452.860 s, not the 0.022 s two-row lap."""
    entry = summary(OLD)
    assert entry["best_lap_s"] == pytest.approx(452.860439, abs=1e-6)
    assert entry["best_lap"]["number"] == 10
    report = build_report(OLD)
    assert report["reference_lap"] == 10
    best = next(lap for lap in report["laps"] if lap["number"] == 10)
    assert best["reference"] is True and best["valid"] is True
    # the two-row laps are named as laps, with their recorded number and time kept
    two_row = next(lap for lap in report["missing"] if lap["number"] == 11)
    assert two_row["time_s"] == pytest.approx(0.022318, abs=1e-3)   # the row rounds to ms
    assert two_row["type"] == "in" and two_row["valid"] is False
