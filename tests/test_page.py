"""D2 — the `/session/<id>` page against the rig's own failures, on the patched tree.

Every test names the rig item it pins. The fixture sessions are synthetic because the rig's 16:03
six-lap drive is not in the repository; the *patterns* are the ones the FIX-LIST quotes (a lap file
with 10,841 rows and no usable distance/time, an invalid lap far slower than the best, an invalid
lap the driver clicks on) and the real 1134 Nordschleife lap 2 is used where a real drive is needed.

`conftest.py` puts a staged copy of the working tree with `patch/` on `sys.path`, so these tests are
about the patched code, never about the unpatched repo.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest
from real_drives import drive, require

from analysis.report import build_report
from core.serve import _report_body

REPO = Path(__file__).resolve().parents[1]      # the repository root (tests/ is one below it)
RIG = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")


# ---------------------------------------------------------------------------------------- fixtures
def _corrupt_first_lap(folder: Path, rows: int = 10_841) -> Path:
    """Make `laps/lap_001.csv` the file the rig quotes: many rows, none with a distance.

    That is the lap that ends with a session restart; `LapTrace.from_rows` refuses it with
    `EmptyLap: ...: fewer than 3 rows with both distance and time`, and before the fix one such raise
    took the whole report with it.
    """
    path = folder / "laps" / "lap_001.csv"
    header = path.read_text(encoding="utf-8").splitlines()[0]
    columns = header.count(",") + 1
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(header + "\n")
        for index in range(rows):
            cells = [""] * columns
            cells[0] = f"{index * 0.0235:.6f}"        # a clock, and no lap_dist_m anywhere
            handle.write(",".join(cells) + "\n")
    return path


@pytest.fixture(scope="module")
def restart_session(tmp_path_factory) -> Path:
    """Rig item 1's shape: four laps, the first unreadable, one of the rest invalid and slow."""
    from ingest.synthetic import SyntheticTrack, write_session

    base = tmp_path_factory.mktemp("sessions")
    folder = write_session(base, SyntheticTrack("Restart Ring", "GP", 4_300.0, 5, corners=10),
                           laps=4, spin_lap=2)
    _corrupt_first_lap(folder)
    return folder


@pytest.fixture(scope="module")
def restart_report(restart_session):
    return build_report(restart_session)


@pytest.fixture(scope="module")
def rig_report(shared_report):
    """The 11:34 drive's report, from the session's pool — `test_g33_pbcompare.py` asks too."""
    require(RIG, "the 2026-11-29 11:34 recording")
    return shared_report(RIG)


# ------------------------------------------------------------------- item 1: one bad lap, not the page
def test_an_unreadable_lap_does_not_hide_the_others(restart_report) -> None:
    """`laps` keeps its documented membership (readable laps only) — and names the bad one beside it."""
    assert [lap["number"] for lap in restart_report["laps"]] == [2, 3, 4]
    assert [item["number"] for item in restart_report["unreadable"]] == [1]
    broken = restart_report["unreadable"][0]
    assert broken["file"] == "lap_001.csv" and "EmptyLap" in broken["error"]
    assert restart_report["reference_lap"] in (2, 3, 4)
    assert restart_report["corners"], "the corner table is empty: the bad lap still hid the rest"
    compared = [entry for entry in restart_report["per_lap"]
                if entry["number"] != restart_report["reference_lap"]]
    assert any(entry.get("corners") for entry in compared)


def test_the_unreadable_lap_is_named_with_its_size(restart_report) -> None:
    """The page-level note names the lap and the file's size, not the reader's exception.

    G8 leftover: `lap_001.csv (EmptyLap: C:\\…\\lap_001.csv: fewer than 3 usable rows …)` was a path
    and an exception class on the driver's page. The count is the diagnosis and stays; the exception
    stays in `unreadable[].error` for diagnosis.
    """
    note = " ".join(restart_report["notes"])
    assert "lap 1 (" in note and "10,841 rows in the file, none usable" in note
    assert "EmptyLap" not in note and "lap_001.csv" not in note, note
    assert "10,841" in note, note
    assert "EmptyLap" in restart_report["unreadable"][0]["error"], "the evidence must still be there"
    assert restart_report["unreadable"][0]["rows"] == 10_841
    assert restart_report["unreadable"][0]["number"] == 1


def test_the_page_survives_the_unreadable_lap(restart_session, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    import core.serve as serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", restart_session.parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    page = TestClient(serve.app).get(f"/session/{restart_session.name}")
    assert page.status_code == 200
    assert "Laps" in page.text and "vs best" in page.text
    assert "could not be read" in page.text
    assert "the file holds no usable rows" in page.text
    assert "Where the time went" in page.text, "the analysis vanished with the bad lap"
    # all four laps have a row, in order; the bad one says so in its row instead of leaving a gap
    assert "<tr class=bad><td>1</td>" in page.text, "the unreadable lap has no row"
    assert "<tr class=bad><td><a href='?lap=2'>2</a></td>" in page.text, "the invalid lap is not marked"
    for number in (2, 3, 4):
        assert f"<a href='?lap={number}'>{number}</a>" in page.text, number
    row = re.search(r"<tr class=bad><td>1</td>(.*?)</tr>", page.text, re.S).group(1)
    # G8 leftover: the row states the fact in the driver's words — no exception class, no path; the
    # row count of the bad file is in the page's note above the table, where it is a diagnosis
    assert "could not be read" not in row and "the file holds no usable rows" in row
    assert "EmptyLap" not in row and ".csv" not in row


def test_a_failed_analysis_still_renders_a_lap_table(restart_session, monkeypatch) -> None:
    """Item 1's last line of defence: even if `build_report` raises, the driver sees the laps."""
    from fastapi.testclient import TestClient

    import core.serve as serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", restart_session.parent)
    monkeypatch.setattr(serve, "_service", None)

    def boom(_folder):
        raise RuntimeError("the analysis is broken")

    monkeypatch.setattr(serve, "build_report", boom, raising=False)
    monkeypatch.setattr("analysis.report.build_report", boom)
    serve._REPORT_CACHE.clear()
    # v0.3.24: a page answers from the drive's stored record when it has one, so a *broken* analysis
    # can only be met on a cold store — the record is the fix for the page time, not a fault. Drop it
    # for this folder, and the fallback this test is about is what the page does.
    from laps import facts as lap_facts
    lap_facts.forget_drive(restart_session)
    lap_facts.forget()
    page = TestClient(serve.app).get(f"/session/{restart_session.name}")
    assert page.status_code == 200
    assert "the analysis failed" in page.text
    assert "vs best" in page.text


# --------------------------------------------------------------- item 2: which lap is inspected
def test_the_default_lap_is_the_slowest_valid_timed_lap(restart_report) -> None:
    html = _report_body(restart_report, None)
    chosen = int(re.search(r"Where the time went — lap (\d+)", html).group(1))
    by_number = {lap["number"]: lap for lap in restart_report["laps"]}
    assert by_number[chosen]["valid"], "the page opened on an invalid lap"
    assert chosen != restart_report["reference_lap"]
    slowest_valid = max((lap["time_s"], lap["number"]) for lap in restart_report["laps"]
                        if lap["type"] == "timed" and lap["valid"]
                        and lap["number"] != restart_report["reference_lap"])[1]
    assert chosen == slowest_valid


def test_clicking_an_invalid_lap_says_why_it_is_invalid(restart_session, tmp_path, monkeypatch) -> None:
    """Item 7 on the page: `invalid – crashed`, and not presented as pace."""
    folder = tmp_path / restart_session.name
    shutil.copytree(restart_session, folder)
    meta_path = folder / "session.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    for lap in meta["laps"]:
        if lap["number"] == 2:
            lap["reason"] = "crashed"
    meta_path.write_text(json.dumps(meta), encoding="utf-8")

    report = build_report(folder)
    lap_two = next(lap for lap in report["laps"] if lap["number"] == 2)
    assert lap_two["reason"] == "crashed"
    html = _report_body(report, 2)
    assert "invalid – crashed" in html, "the lap table does not say why the lap is invalid"
    assert "lap 2: invalid – crashed" in html, "the chosen lap's line does not say why it is invalid"
    assert "do not chase these numbers" in html


def test_lap_numbers_are_links_to_choose_another_lap(restart_report) -> None:
    html = _report_body(restart_report, None)
    links = re.findall(r"href='\?lap=(\d+)'", html)
    # G6 (driver, 2026-11-30): the list is newest first, so the order is 4, 3, 2 — every readable
    # lap is still a link, which is what this test is for.
    assert links == ["4", "3", "2"], links


# --------------------------------------------------- item 3: the brake column shows the braking point
def test_the_brake_column_shows_metres_not_scientific_notation(rig_report) -> None:
    """The 1134 lap 2 against lap 3: today's page prints `1.39e+03 m`; a driver reads `1392 m`."""
    html = _report_body(rig_report, 2)
    rows = re.findall(r"<tr><td>(.*?)</tr>", html[html.index("corner</th>"):], re.S)
    cells = [re.findall(r"<td>(.*?)</td>", row) for row in rows]
    brake = [cell[3] for cell in cells]                      # 1st <td> is eaten by the row regex
    assert len(brake) == 73
    assert not [value for value in brake if "e+" in value], brake
    measured = [value for value in brake if value != "—"]
    assert len(measured) == 28, f"{len(measured)} braking points measured on lap 2"
    assert all(value.endswith(" m") for value in measured)
    assert "1824 m" in brake, "T5 brakes 76 m earlier on this lap and its point is 1824 m"
    assert "—" in brake and "no brake application of this lap" in html, "a dash is not explained"


def test_every_brake_cell_is_that_corners_measured_braking_point(rig_report) -> None:
    """One measurement, two places: the brake cell and the `brakes N m earlier` sentence."""
    entry = next(item for item in rig_report["per_lap"] if item["number"] == 2)
    corners = sorted(entry["corners"],
                     key=lambda c: -((c.get("time_lost_s") or 0.0) + (c.get("carry_lost_s") or 0.0)))
    html = _report_body(rig_report, 2)
    rows = re.findall(r"<tr><td>(.*?)</tr>", html[html.index("corner</th>"):], re.S)
    cells = [re.findall(r"<td>(.*?)</td>", row) for row in rows]
    assert len(cells) == len(corners) == 73
    checked = 0
    for corner, cell in zip(corners, cells):
        point = corner.get("brake_point_m")
        expected = "—" if point is None else f"{point:.0f} m"
        assert cell[3] == expected, (corner["label"], cell[3], expected)
        said = [text for text in (corner.get("differences") or []) if text.startswith("brakes ")]
        if said:
            checked += 1
            # `brakes N m earlier` needs *both* laps' points, so it can only appear where the column
            # has this lap's point: the sentence and the column are one measurement
            assert cell[3] != "—", (corner["label"], said)
            assert re.fullmatch(r"brakes \d+ m (earlier|later)", said[0]), said
    assert checked == 16, f"{checked} braking-point sentences on lap 2 (16 measured)"
    t5 = next(corner for corner in corners if corner["label"] == "T5")
    assert (f"{t5['brake_point_m']:.0f} m") == "1824 m"
    assert "brakes 76 m earlier" in t5["differences"]


# ------------------------------------------------------------------- item 5: hierarchy on screen
def test_the_three_worst_corners_come_first_and_the_table_is_folded(rig_report) -> None:
    html = _report_body(rig_report, 2)
    top = html.index('<ol class="top">')
    details = html.index("<details><summary>every corner on this lap (73), worst first</summary>")
    assert top < details, "the full table comes before the three corners"
    assert html.count("<li>", top, details) == 3
    assert "<details open" not in html, "the 73-row table is unfolded"
    assert "What happened on this lap" in html and html.index("What happened on this lap") < details


# ------------------------------------------------- item 2's acceptance: the 1134 numbers must not move
def test_the_1134_lap_2_numbers_are_unchanged(rig_report) -> None:
    assert rig_report["reference_lap"] == 3
    by_number = {lap["number"]: lap for lap in rig_report["laps"]}
    # G16b (rig check 2026-11-30 §3): the time column is the **recorded** lap time — 504.795 s and
    # 511.360 s are what `session.json` says for laps 1 and 2, and what History prints. The number
    # that used to sit here (493.226 / 494.573) was the rows' clock with the 11.6 s and 16.8 s the
    # car stood still taken out; it is still in `driven_s`, and it is still what the delta and the
    # corner table are measured on, which is why neither of them moves below.
    assert [by_number[n]["time_s"] for n in (1, 2, 3, 4)] == [504.795, 511.360, 482.2, 25.329]
    assert by_number[2]["driven_s"] == 494.573
    assert by_number[2]["time_note"] == ("the recording paused for 16.8 s inside this lap; the gap "
                                         "to the best is measured without that pause")
    assert by_number[2]["delta_s"] == 12.373
    assert by_number[4]["type"] == "in", "the 836 m in-lap is still not a lap"
    summary = next(item["summary"] for item in rig_report["per_lap"] if item["number"] == 2)
    assert summary == {"total_s": 12.357, "corners_s": 3.215, "between_s": 9.142, "residual_s": 0.0}
    html = _report_body(rig_report, None)
    assert "Where the time went — lap 2 vs lap 3" in html
    assert "Lap 2 is <b>+12.357 s</b> against lap 3: +3.215 s inside the corners and +9.142 s" in html
    rows = re.findall(r"<tr><td>(.*?)</tr>", html[html.index("corner</th>"):], re.S)
    row = next((text for text in rows if text.startswith("T4 ")), None)
    assert row is not None, "the T4 row is not on the page"
    cells = re.findall(r"<td>(.*?)</td>", row)
    assert cells == ["1256 m", "+1.784", "+4.455", "1392 m", "71.6 km/h", "69.5 km/h",
                     "in neutral at the apex; apex 28 km/h slower; exit 95 km/h slower; "
                     "never got back on the throttle"], cells
