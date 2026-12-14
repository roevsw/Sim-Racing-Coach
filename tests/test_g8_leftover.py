"""G8 leftover — one sentence per lap on the Report, and no file path on any page.

FIX-LIST-3 section B, G8 (rig check 2026-11-30 §1), on the old SimHub folder
`.scratch/old/sessions/2026-11-29_1604_ams2_…` (14 recorded laps, five lap files):

    The 1604 laps 11/13/14 now give the 400 km/h sentence on both pages (good). The Report still
    adds "— unreadable — could not be read — EmptyLap: D:\\sim-coach\\sessions\\…" after it,
    including a full file path. One sentence per lap is enough, and no file paths on the page.

The Report pasted the reader's exception into **three** places, all of them on the one page:

* the lap table's "what happened" column, after the lap's own sentence (`laps 11/13/14`);
* the same column of a lap with no file at all, as a second, differently worded copy of the fact
  the authority's sentence already carried (`laps 1–9` read it twice);
* the page-level note above the table ("3 lap file(s) could not be read … EmptyLap: <path>: …").

What this file pins, on the real folder:

1. the physical sentence the rig asked to keep is still there, in full:
   "0.022 s cannot be a lap of 25,389.5 m … at least 228.5 s";
2. the fact that the file could not be read is still said — once, in the driver's words ("the file
   holds no usable rows, so nothing is compared for it"), never as an exception class and never with
   a path;
3. no page shows a drive letter, a path, a lap-file name or `EmptyLap` — the "/" that are left on
   the Report are units (`km/h`, `deg/s`) and the separator of "warm-up / out-lap", which
   `tests/page_paths.py` tells apart from a path (G19);
4. the evidence is not lost: `report["unreadable"][…]["error"]` still carries the exception and the
   path, for diagnosis; only the page is cleaned;
5. a folder whose files all read (the 11:34 drive) says none of this, and no lap type, time, ★,
   reference or delta moves anywhere.

Nothing here changes a lap time, a best lap, a reference or a delta: this is the wording of one
column and one note.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parent

from real_drives import SESSIONS, drive, needs, where  # noqa: E402  (the one place a drive is looked up)
from page_paths import assert_no_paths, visible_text  # noqa: E402  (what a path on a page is)

OLD = drive("2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3")
CLEAN = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")

needs_old = needs(OLD, "the old SimHub 16:04 folder")
needs_clean = needs(CLEAN, "the 11:34 drive")

#: the fragments the rig measured the Report printing, and this file removes
BAD_FRAGMENTS = ("unreadable — could not be read", "could not be read — EmptyLap", "EmptyLap")

#: the one fact said again, in the driver's words, when there is a file and it holds no usable rows
FILE_SENTENCE = "the file holds no usable rows, so nothing is compared for it"


def _cells(row_html: str) -> list[str]:
    out = []
    for cell in re.findall(r"<td[^>]*>(.*?)</td>", row_html, re.S):
        text = re.sub(r"<[^>]+>", "", cell)
        out.append(re.sub(r"\s+", " ", text).replace("★", "").strip())
    return out


def _report_rows(report: dict) -> dict[int, list[str]]:
    from core.serve import _report_body

    rows: dict[int, list[str]] = {}
    for match in re.finditer(r"<tr[^>]*>(.*?)</tr>", _report_body(report, None), re.S):
        cells = _cells(match.group(1))
        if cells and re.match(r"^\d+$", cells[0]):
            rows[int(cells[0])] = cells
    return rows


def _served(path: str):
    """`GET path` from the app with the old folder's session directory mounted, as the driver sees it."""
    from fastapi.testclient import TestClient

    from core import serve

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(serve, "SESSIONS_DIR", OLD.parent)
        patch.setattr(serve, "_service", None)
        serve._REPORT_CACHE.clear()
        return TestClient(serve.app).get(path)


@pytest.fixture(scope="module")
def old_report() -> dict:
    from analysis.report import build_report

    if not (OLD / "session.json").is_file():        # pragma: no cover - the skipif decides
        pytest.skip(reason_missing)
    return build_report(OLD)


@pytest.fixture(scope="module")
def old_page(old_report) -> str:
    """The whole Report page for the old folder, rendered by the app as the driver sees it."""
    if not (OLD / "session.json").is_file():        # pragma: no cover - the skipif decides
        pytest.skip(reason_missing)
    page = _served(f"/session/{OLD.name}")
    assert page.status_code == 200
    return page.text


# ------------------------------------------------------- 1. no path and no exception on that page
@needs_old
def test_the_old_folders_report_page_shows_no_path_and_no_exception(old_page) -> None:
    """The rig's quote: "no file paths on the page" — no drive letter, no path, no `EmptyLap`."""
    text = visible_text(old_page)
    assert_no_paths(text, "the 1604 Report")
    for fragment in BAD_FRAGMENTS:
        assert fragment not in text, fragment


@needs_old
def test_the_physical_sentence_the_rig_asked_to_keep_is_still_there(old_page) -> None:
    """`in`, invalid, and the sentence that proves it — unchanged by the wording fix."""
    text = visible_text(old_page)
    assert "0.022 s cannot be a lap of 25,389.5 m" in text
    assert "a whole lap takes at least 228.5 s" in text
    assert "0.041 s cannot be a lap of" in text
    assert "22.687 s cannot be a lap of" in text


# ------------------------------------------------ 2. one sentence per lap, and the fact is kept
@needs_old
def test_the_three_two_row_laps_pin_the_driver_sentence_by_name(old_report) -> None:
    """Laps 11, 13, 14: the lap's own sentence **and** the file's fact, in the driver's words."""
    rows = _report_rows(old_report)
    for number, time_s in ((11, "0.022"), (13, "0.041"), (14, "22.687")):
        cells = rows[number]
        assert cells[1] == "in", cells
        assert cells[2] == time_s, cells
        assert cells[5].startswith("invalid"), cells
        happened = cells[6]
        assert f"{time_s} s cannot be a lap of 25,389.5 m" in happened, happened
        assert FILE_SENTENCE in happened, happened
        for fragment in BAD_FRAGMENTS:
            assert fragment not in happened, (number, fragment)


def _laps_without_a_file(folder: Path) -> list[int]:
    """The recorded laps of the drive whose `laps/` folder holds no file for them (G19)."""
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8-sig"))
    numbers = sorted(int(lap["number"]) for lap in meta.get("laps") or [])
    return [number for number in numbers
            if not (folder / "laps" / f"lap_{number:03d}.csv").is_file()]


def _span(numbers: list[int]) -> str:
    """`laps 10–14` for a set of lap numbers, `laps 1, 3 and 7` for one with holes in it."""
    if not numbers:
        return "no lap"
    if len(numbers) == 1:
        return f"lap {numbers[0]}"
    return f"laps {numbers[0]}–{numbers[-1]}" if numbers == list(range(numbers[0], numbers[-1] + 1)) \
        else "laps " + ", ".join(str(number) for number in numbers[:-1]) + f" and {numbers[-1]}"


def _file_numbers(folder: Path) -> list[int]:
    """The laps this copy's `laps/` holds a file for."""
    laps_dir = Path(folder) / "laps"
    paths = sorted(laps_dir.glob("lap_*.csv")) if laps_dir.is_dir() else []
    return sorted(int(digits) for digits in
                  ("".join(char for char in path.stem if char.isdigit()) for path in paths) if digits)


def _recorded_numbers(folder: Path) -> list[int]:
    """The laps this copy's `session.json` records."""
    meta = json.loads((Path(folder) / "session.json").read_text(encoding="utf-8-sig"))
    return sorted(int(lap["number"]) for lap in meta.get("laps") or [] if lap.get("number") is not None)


def _no_rows_row_sentence(folder: Path) -> str:
    """The skip reason for a copy that keeps a lap file for every lap it records (G22c).

    FIX-LIST-5 G22c (rig check v0.3.10 §2): this file's skip fired on the rig's own 16:04 copy with
    a reason that called the rig's copy "the rig's copy" and so read as if the driver were looking at
    some other one. The reason now opens with `real_drives.where(folder)` — the place this copy was
    found in, `sessions/<name>` on the rig — and takes its numbers from the folder itself: how many
    laps it records, which of them have a file. Every other copy of the drive on this machine is
    named the same way, with its own lap files, because a reason that only says "not this one" is the
    half of the sentence that was wrong. Called on a copy that *does* lack files it says so, rather
    than claiming a completeness the folder does not show.
    """
    folder = Path(folder)
    recorded, files = _recorded_numbers(folder), _file_numbers(folder)
    missing = [number for number in recorded if number not in files]
    if missing:
        return (f"{where(folder)}: this copy has no lap file for {len(missing)} of its "
                f"{len(recorded)} recorded laps ({_span(missing)}), so it is not a copy the skip "
                f"above describes")
    sentence = (f"{where(folder)}: all {len(recorded)} recorded laps of this copy have a lap file "
                f"({_span(files)}), so no lap of it lacks one and there is no 'no rows on disk' row "
                f"here to check")
    others = [path for path in (REPO / ".scratch" / "old" / "sessions" / folder.name,
                               SESSIONS / folder.name)
              if path.is_dir() and path.resolve() != folder.resolve()]
    if others:
        sentence += (". That row is read on a copy that lacks the file of a lap it records: "
                     + "; ".join(f"{where(path)} has {_span(_file_numbers(path))} of its "
                                 f"{len(_recorded_numbers(path))}" for path in others))
    return sentence


@needs_old
def test_the_laps_with_no_file_say_it_once_not_twice(old_report) -> None:
    """Every lap the drive has no file for: the Report says it once, not twice.

    On a copy that keeps lap files for laps 10–14 this is about laps 1–9. On a copy that has a file
    for every recorded lap there is no "no rows on disk" row to check, and the test says so with that
    difference instead of failing on it — naming the copy it has (`_no_rows_row_sentence`, G22c), so
    the rig's own copy is never called "the rig's copy" by a run that is looking at it.
    """
    missing = _laps_without_a_file(OLD)
    if not missing:
        pytest.skip(_no_rows_row_sentence(OLD))
    rows = _report_rows(old_report)
    for number in missing:
        happened = rows[number][6]      # G33 added the "vs all-time best" column
        said = happened.count("no rows on disk") + happened.count("holds no usable rows")
        assert said == 1, (number, happened)
        assert happened.count("nothing is compared") == 1, (number, happened)


@needs_old
def test_no_row_of_the_table_repeats_the_same_fact(old_report) -> None:
    """The whole table, every row: the file's fact is never said twice, nor in exception words."""
    for number, cells in _report_rows(old_report).items():
        happened = cells[6]
        assert happened.count("no usable rows") <= 1, (number, happened)
        assert happened.count("no rows on disk") <= 1, (number, happened)
        assert happened.count("nothing is compared") <= 1, (number, happened)
        assert_no_paths(happened, f"lap {number}")


@needs_old
def test_the_page_note_names_the_lap_and_the_size_but_prints_no_exception(old_page,
                                                                        old_report) -> None:
    """The note above the table keeps what the rig used as a diagnosis: which lap, how many rows."""
    note = " ".join(old_report["notes"])
    assert "3 lap file(s) could not be read, the rest are analysed" in note, note
    for number, rows in ((11, "2"), (13, "2"), (14, "924")):
        assert f"lap {number} ({rows} rows in the file, none usable)" in note, note
    assert_no_paths(note, "the page note")
    assert "3 lap file(s) could not be read" in visible_text(old_page)


# ------------------------------------- 3. the evidence is kept, only the page is cleaned
@needs_old
def test_the_exception_and_the_path_are_kept_for_diagnosis(old_report) -> None:
    """`unreadable[].error` is evidence: the class name and the path stay in the data, off the page."""
    broken = {item["number"]: item for item in old_report["unreadable"]}
    assert sorted(broken) == [11, 13, 14], sorted(broken)
    for number in (11, 13, 14):
        assert "EmptyLap" in broken[number]["error"], broken[number]
        assert f"lap_{number:03d}.csv" in broken[number]["error"], broken[number]
        assert broken[number]["sentence"] == "the file holds no usable rows", broken[number]
    assert broken[14]["rows"] == 924


# ------------------------------------------- 4. the other two places the exception used to reach
@needs_old
def test_a_lap_file_with_no_recorded_lap_shows_the_sentence_not_the_exception(old_report) -> None:
    """The `unreadable` row (a file on disk whose lap `session.json` does not list) is cleaned too."""
    from core.serve import _report_body

    report = copy.deepcopy(old_report)
    # the shape that row exists for: the reader failed on a file no recorded lap reaches
    report["missing"] = [lap for lap in report["missing"] if lap["number"] not in (11, 13, 14)]
    html = _report_body(report, None)
    row = re.search(r"<tr class=bad><td>11</td>(.*?)</tr>", html, re.S).group(1)
    text = " ".join(re.sub(r"<[^>]+>", " ", row).split())
    assert "unreadable" in text, text
    assert "could not be read — the file holds no usable rows" in text, text
    assert "(2 rows in the file)" in text, text
    assert_no_paths(text, "the unreadable row")


@needs_old
def test_a_lap_the_page_opens_on_says_no_exception_either(old_report) -> None:
    """The "lap N could not be read" paragraph above the corner table is cleaned the same way.

    G19: the lap the page opens on is the **slowest valid timed lap but the reference**, read here
    the way `_report_body` reads it — on the development copy that is lap 12, on the rig's copy
    (where laps 1–9 have files too) it is another lap. The paragraph must be there either way.
    """
    from core.serve import _report_body

    report = copy.deepcopy(old_report)
    reference = report["reference_lap"]
    timed = [lap for lap in report["laps"]
             if lap["type"] == "timed" and lap["valid"] and lap["number"] != reference]
    chosen_number = next((lap["number"] for lap in
                          sorted(timed, key=lambda item: -(item.get("delta_s") or 0.0))), None)
    assert chosen_number is not None, "no timed lap for the page to open on"
    chosen = next(lap for lap in report["laps"] if lap["number"] == chosen_number)
    chosen["readable"] = False
    # the shape the paragraph exists for: the page opens on a lap whose file the reader refused,
    # with the exception (and a path) in the data, exactly as `analysis.report` records it
    report["unreadable"] = list(report["unreadable"]) + [{
        "number": chosen["number"], "file": f"lap_{chosen['number']:03d}.csv",
        "error": f"EmptyLap: {OLD}/laps/lap_{chosen['number']:03d}.csv: fewer than 3 usable rows",
        "rows": 2, "sentence": "the file holds no usable rows"}]
    html = _report_body(report, None)
    match = re.search(r"<b>lap \d+ could not be read</b>(.*?)</p>", html, re.S)
    assert match, "the paragraph the defect was in is gone"
    text = " ".join(re.sub(r"<[^>]+>", " ", match.group(0)).split())
    assert "the file holds no usable rows" in text, text
    assert "Nothing is compared for it; the other laps above are untouched." in text, text
    assert_no_paths(text, "the chosen-lap paragraph")


def test_the_authoritys_own_row_sentence_is_not_repeated() -> None:
    """A lap whose answer already says it has no rows gets no second copy of the same fact."""
    from core.serve import _happened_cell

    generic = ("no rows on disk for this lap: the recorded verdict is reported and nothing is "
               "compared")
    lap: dict = {"number": 4, "why_not": generic, "not_a_lap": None}
    assert _happened_cell({}, lap) == generic


# ---------------------------------------------- 5. nothing else moved: other pages, other folders
@needs_old
def test_no_other_tab_of_that_session_shows_a_path(old_report) -> None:
    """Graphs, Lines, Session and History keep their pixels, and show no path either."""
    for tab in ("graphs", "lines", "session"):
        page = _served(f"/session/{OLD.name}?tab={tab}")
        assert page.status_code == 200, tab
        assert_no_paths(visible_text(page.text), f"the {tab} tab")
    history = _served("/history")
    assert history.status_code == 200
    assert_no_paths(visible_text(history.text), "History")


@needs_clean
def test_a_folder_whose_files_all_read_says_nothing_about_unreadable_rows() -> None:
    """The 11:34 drive is untouched by this fix: no "could not be read" anywhere on its Report."""
    from analysis.report import build_report
    from core.serve import _report_body

    report = build_report(CLEAN)
    text = visible_text(_report_body(report, None))
    assert "could not be read" not in text
    assert "holds no usable rows" not in text
    assert "unreadable" not in text
    assert not report["unreadable"] and not report["missing"]
    # and the numbers the release may not move are where they were (v0.3.8 rig check §2)
    laps = {lap["number"]: lap for lap in report["laps"]}
    assert report["reference_lap"] == 3
    assert laps[2]["delta_s"] == pytest.approx(12.373, abs=5e-4)
    assert laps[3]["time_s"] == pytest.approx(482.200, abs=5e-4)


@needs_old
def test_the_lap_times_and_the_star_are_untouched(old_report) -> None:
    """No lap time, best lap, reference or delta moves: the fix is wording, not measurement."""
    laps = {lap["number"]: lap for lap in old_report["laps"]}
    missing = {lap["number"]: lap for lap in old_report["missing"]}
    assert old_report["reference_lap"] == 10
    assert laps[10]["time_s"] == pytest.approx(452.860, abs=5e-4)
    assert laps[10]["delta_s"] == pytest.approx(0.0, abs=5e-4)
    assert laps[12]["delta_s"] == pytest.approx(4.820, abs=5e-4)
    assert missing[11]["time_s"] == pytest.approx(0.022, abs=5e-4)
    assert missing[13]["time_s"] == pytest.approx(0.041, abs=5e-4)
    assert missing[14]["time_s"] == pytest.approx(22.687, abs=5e-4)


# ------------------------------------------------- 6. the skip reason names the copy it has (G22c)
def _complete_copy(root: Path) -> Path:
    """A session folder that keeps a lap file for every lap its `session.json` records."""
    folder = root / "sessions" / "2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3"
    (folder / "laps").mkdir(parents=True)
    (folder / "session.json").write_text(
        json.dumps({"laps": [{"number": number} for number in (1, 2, 3, 4, 5)]}), encoding="utf-8")
    for number in (1, 2, 3, 4, 5):
        (folder / "laps" / f"lap_{number:03d}.csv").write_text("t_s\n0.0\n", encoding="utf-8")
    return folder


def test_the_skip_reason_names_the_copy_this_machine_has(tmp_path: Path) -> None:
    """G22c: a run looking at one copy must not be told about "the other one".

    The reason names the folder's place (`.scratch/old/sessions/…`, or `sessions/…` on the rig) and
    takes its numbers from the folder: how many laps it records, which of them have a file.
    """
    folder = _complete_copy(tmp_path)
    sentence = _no_rows_row_sentence(folder)
    assert where(folder) in sentence, sentence
    assert "all 5 recorded laps of this copy have a lap file (laps 1–5)" in sentence, sentence
    assert "the rig's copy" not in sentence, sentence
    assert "the other one" not in sentence, sentence
    assert "no rows on disk" in sentence, sentence


def test_the_reason_of_a_copy_that_does_lack_files_says_so(tmp_path: Path) -> None:
    """The other branch: a reason may not claim a completeness the folder does not show."""
    folder = _complete_copy(tmp_path)
    (folder / "laps" / "lap_003.csv").unlink()

    sentence = _no_rows_row_sentence(folder)

    assert where(folder) in sentence, sentence
    assert "no lap file for 1 of its 5 recorded laps (lap 3)" in sentence, sentence
    assert "every recorded lap" not in sentence and "all 5" not in sentence, sentence
    assert "no rows on disk" not in sentence, sentence


def test_the_two_row_test_skips_with_the_reason_of_the_copy_it_has(tmp_path: Path,
                                                                  monkeypatch) -> None:
    """The skip itself, on a copy that has a lap file for every recorded lap (G22c).

    This is the run the rig made: `test_the_laps_with_no_file_say_it_once_not_twice` over a copy with
    no missing lap file. The skip must be the one `_no_rows_row_sentence` writes for **that** folder,
    and it must name the folder's place rather than calling it the rig's copy.
    """
    import test_g8_leftover as module            # this file, as pytest imported it

    folder = _complete_copy(tmp_path)
    monkeypatch.setattr(module, "OLD", folder)
    with pytest.raises(pytest.skip.Exception) as caught:
        module.test_the_laps_with_no_file_say_it_once_not_twice(old_report=None)
    reason = str(caught.value)
    assert where(folder) in reason, reason
    assert "all 5 recorded laps of this copy have a lap file" in reason, reason
    assert "the rig's copy" not in reason, reason


@needs_old
def test_the_real_copy_is_described_as_the_copy_it_is() -> None:
    """On the machine this runs on: the reason names the real folder and what it really holds."""
    sentence = _no_rows_row_sentence(OLD)
    assert where(OLD) in sentence, sentence
    if OLD.parent != SESSIONS:                       # the repository's copy, not the rig's own
        assert "the rig's copy" not in sentence, sentence
        assert ".scratch/old/sessions/" in sentence, sentence
    missing = [number for number in _recorded_numbers(OLD) if number not in _file_numbers(OLD)]
    if missing:                                      # the repository's copy keeps laps 10–14 only
        assert f"no lap file for {len(missing)} of its" in sentence, sentence
    else:                                            # the rig's own copy: every lap has a file
        assert "have a lap file" in sentence, sentence


@needs_old
def test_the_two_copies_of_the_real_drive_are_described_differently() -> None:
    """Two copies of one drive must not get the same sentence — but some machines have **one**.

    G25 (rig check 2026-12-01 §2): on the rig the drive *is* `sessions\\2026-11-29_1604_…`, so
    `SESSIONS / OLD.name` is the folder already handed in and the test compared the folder with
    itself, got the same sentence twice and failed. There is nothing to see when there is one copy,
    and a check that compares a folder with itself proves nothing about either copy — so it skips,
    with a reason that names the folder the machine actually has.
    """
    other = SESSIONS / OLD.name
    if not other.is_dir():
        pytest.skip(f"there is one copy of the 16:04 drive on this machine ({where(OLD)}) and no "
                    f"second folder to describe differently")
    if other.resolve() == Path(OLD).resolve():
        pytest.skip(f"both copies are the same folder ({where(OLD)}), so the two sentences cannot "
                    f"differ — this machine has one copy of the drive, not two")
    assert _no_rows_row_sentence(other) != _no_rows_row_sentence(OLD)


@needs_old
def test_that_comparison_skips_when_both_copies_are_one_folder(monkeypatch) -> None:
    """The rig's own case, built here: `sessions/<name>` **is** the drive, so there is one copy."""
    import test_g8_leftover as module            # this file, as pytest imported it

    # the rig: OLD was found under `sessions/`, so `SESSIONS / OLD.name` is OLD itself
    monkeypatch.setattr(module, "SESSIONS", Path(OLD).parent)
    with pytest.raises(pytest.skip.Exception) as caught:
        module.test_the_two_copies_of_the_real_drive_are_described_differently()
    reason = str(caught.value)
    assert "the same folder" in reason, reason
    assert where(OLD) in reason, reason


@needs_old
def test_that_comparison_skips_when_there_is_no_second_copy_at_all(monkeypatch,
                                                                   tmp_path: Path) -> None:
    """A machine with the drive somewhere unusual and an empty `sessions/`: also one copy."""
    import test_g8_leftover as module

    monkeypatch.setattr(module, "SESSIONS", tmp_path)
    with pytest.raises(pytest.skip.Exception) as caught:
        module.test_the_two_copies_of_the_real_drive_are_described_differently()
    reason = str(caught.value)
    assert "one copy of the 16:04 drive" in reason, reason
