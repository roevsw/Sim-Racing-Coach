"""J1/G45 — History's fold may not depend on which folder sorts first.

The rig check of v0.3.21 (2026-12-03) found the same evening two ways. Monza that night was three
folders on one car, track and layout:

* `…_2121_…` — SimHub, **0 laps** (a window that opened and recorded nothing),
* `…_2121_…-2` — SimHub, 7 laps, its best 1:52.249,
* `…_2122_…` — native, 8 laps, its lap 7 1:50.613.

`drive_pair(…2121…-2, …2122…)` pairs them — the windows started 19 s apart — and it pairs the native
with the empty window too (2 s apart). `_fold` stopped at the **first** drive that accepted a folder,
and the empty one sorts first: History kept `…2121…-2` as a drive of its own and printed "best
1:52.249 · **+1.636 s vs the PB then**" on it — a gap against native lap 7 (110.613), a lap that
window never recorded. 112.249 − 110.613 = 1.636 is the rig's own number.

`laps.history._fold` now tests each folder against every drive and **merges** the drives it pairs
with, so the answer does not depend on name order. Everything below is the rig's data in miniature
(the fixtures `test_g45_drive_pairing.py` builds, the same helper `test_g45_native_answers.py` uses)
plus, where this machine has them, the rig's own Monza folders.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from real_drives import all_drives, here

from core import session as sessions
from laps import history, pb

from test_g45_drive_pairing import DRY, UNKNOWN, _window
from test_g45_native_answers import _empty_window

#: The native window's laps `(lap, time_s, ended_utc, valid)` — lap 7 is the rig's 1:50.613.
NATIVE = ((1, 118.400, "2026-11-29T21:23:58Z", True),
          (2, 114.900, "2026-11-29T21:25:53Z", True),
          (3, 115.700, "2026-11-29T21:27:49Z", True),
          (4, 113.500, "2026-11-29T21:29:42Z", True),
          (5, 116.200, "2026-11-29T21:31:38Z", True),
          (6, 112.800, "2026-11-29T21:33:31Z", True),
          (7, 110.613, "2026-11-29T21:35:22Z", True),
          (8, 112.400, "2026-11-29T21:37:14Z", True))

#: The SimHub window that was restarted into `…-2`: seven laps, its best the rig's 1:52.249.
SIMHUB = ((1, 117.900, "2026-11-29T21:23:56Z", True),
          (2, 114.600, "2026-11-29T21:25:51Z", True),
          (3, 115.400, "2026-11-29T21:27:47Z", True),
          (4, 113.200, "2026-11-29T21:29:40Z", True),
          (5, 112.249, "2026-11-29T21:31:33Z", True),
          (6, 112.700, "2026-11-29T21:33:30Z", True),
          (7, 112.300, "2026-11-29T21:35:20Z", True))

#: The rig's names, which is what makes the case: the empty window sorts before the SimHub one, and
#: the native window — the only folder that can join them — sorts last.
EMPTY = "2026-11-29_2121_ams2_monza_formula-hitech-gen1-model3-low-d"
SIMHUB_NAME = EMPTY + "-2"
NATIVE_NAME = "2026-11-29_2122_ams2_monza_formula-hitech-gen1-model3-low-d"


def _clear() -> None:
    """Every cache that could hold an answer for the folders a test just built."""
    from analysis import timeloss
    from laps.read import clear_cache

    clear_cache()
    timeloss.clear_caches()
    pb.forget()


@pytest.fixture(autouse=True)
def fresh():
    yield
    _clear()


def _monza(base: Path) -> dict[str, Path]:
    """The rig's three Monza folders under `base`, renamed to the rig's own names."""
    base.mkdir(parents=True, exist_ok=True)
    native = _window(base, laps=NATIVE, source="native_ams2",
                     date_utc="2026-11-29T21:22:00Z", conditions=DRY)
    simhub = _window(base, laps=SIMHUB, source="simhub",
                     date_utc="2026-11-29T21:21:41Z", conditions=UNKNOWN, no_positions=True)
    empty = _empty_window(base, source="simhub", date_utc="2026-11-29T21:21:39Z",
                          identity_from=native)
    out: dict[str, Path] = {"base": base}
    for key, folder, name in (("empty", empty, EMPTY), ("simhub", simhub, SIMHUB_NAME),
                              ("native", native, NATIVE_NAME)):
        target = base / name
        folder.rename(target)
        out[key] = target
    _clear()
    return out


@pytest.fixture()
def monza(tmp_path) -> dict[str, Path]:
    return _monza(tmp_path / "sessions")


def _one_drive(corpus, folder: Path) -> history._Drive:
    drives = history._fold(corpus)
    return next(drive for drive in drives
                if folder in [copy for copy, _answer in drive.copies])


# ------------------------------------------------------------------ the rig's Monza evening, folded
def test_the_rigs_monza_folders_are_one_drive(monza) -> None:
    """J1: the empty SimHub window, the seven-lap one and the native recording are **one** drive."""
    folders = sessions.list_session_folders(monza["base"])
    # `list_session_folders` hands a page the folders newest name first; the fold sorts them itself
    assert sorted(folder.name for folder in folders) == [EMPTY, SIMHUB_NAME, NATIVE_NAME], \
        [folder.name for folder in folders]
    drives = history._fold(pb._corpus(folders))
    assert len(drives) == 1, [[copy.name for copy, _a in drive.copies] for drive in drives]
    copies = [copy for copy, _answer in drives[0].copies]
    assert copies == [monza["empty"], monza["simhub"], monza["native"]], \
        "the drive's copies are not its folders in name order"
    assert history._native_copy(drives[0]) == monza["native"]
    # and the drive's own best: the record's lap, not the SimHub window's 1:52.249
    drives = history._drives(pb._corpus(folders))
    assert len(drives) == 1
    (condition, best), = drives[0].bests.items()
    assert condition == "dry/cold", drives[0].bests
    assert best.time_s == pytest.approx(110.613)
    assert best.folder == monza["native"]


def test_the_rigs_monza_gap_is_not_measured_against_its_own_window(monza) -> None:
    """The symptom: "best 1:52.249 · +1.636 s vs the PB then" on the SimHub copy of one drive.

    At 32a5337 this is two rows — the native's drive first, then `…_2121_…-2` as a drive of its own
    with `pb_then_s` 110.613 and `gap_s` +1.636. One drive has one row, and it names every window.
    """
    folders = sessions.list_session_folders(monza["base"])
    rows = history.pb_history(folders)
    assert len(rows) == 1, [(row["session_id"][-6:], row["best_s"], row["gap_s"]) for row in rows]
    row, = rows
    assert row["session_id"] == NATIVE_NAME, row["session_id"]
    assert row["best_s"] == pytest.approx(110.613)
    assert row["session_id"] != SIMHUB_NAME and SIMHUB_NAME in row["sessions"], \
        "the SimHub window is not named as a copy of the drive whose row this is"
    assert row["pb_then_s"] is None and row["gap_s"] is None and row["pb_then"] is None, \
        "the drive was measured against a lap of itself"
    # nothing of the drive's own window is offered as a PB to anything: the empty window has no row
    assert [row["session_id"] for row in rows] == [NATIVE_NAME]


def test_the_native_pairs_with_both_drives_the_old_fold_kept_apart(monza) -> None:
    """The defect in one line: two drives, one folder that pairs with a copy in each, no merge."""
    folders = sessions.list_session_folders(monza["base"])
    corpus = pb._corpus(folders)
    empty = history._Drive(pb.identity(corpus.answer(monza["empty"])), monza["empty"].name,
                           [(monza["empty"], corpus.answer(monza["empty"]))])
    simhub = history._Drive(pb.identity(corpus.answer(monza["simhub"])), monza["simhub"].name,
                            [(monza["simhub"], corpus.answer(monza["simhub"]))])
    native = corpus.answer(monza["native"])
    assert history._joins(empty, native) is True, "the fixture lost the pairing that splits the drive"
    assert history._joins(simhub, native) is True, "the fixture lost the pairing that splits the drive"
    assert pb._same_drive(corpus.answer(monza["empty"]), corpus.answer(monza["simhub"])) is False, \
        "the two SimHub windows pair with each other: the fixture is not the rig's shape"


# --------------------------------------------------------------- the grouping may not depend on order
def test_the_fold_is_the_same_whatever_order_the_folders_arrive_in(monza) -> None:
    """`pb_history` sorts the corpus itself: a page's list order is not part of the answer."""
    folders = sessions.list_session_folders(monza["base"])
    first = history.pb_history(folders)
    assert len(first) == 1, [row["session_id"][-6:] for row in first]
    for order in (list(reversed(folders)), [folders[2], folders[0], folders[1]],
                  [folders[1], folders[2], folders[0]]):
        _clear()
        assert history.pb_history(order) == first, \
            f"the answer changed with the order {[folder.name[-6:] for folder in order]}"


def test_the_fold_is_the_same_whatever_folder_sorts_first(tmp_path) -> None:
    """The same three folders renamed so the native sorts first: still one drive, same best.

    32a5337 gets this shape right by luck (the native meets the seven-lap window before the empty
    one) and the rig's shape wrong; a fix that only worked in name order would reverse that. The
    folder names are the only difference — `session_id` follows them, so it is compared by hand.
    """
    base = tmp_path / "sessions"
    folder = _monza(base)
    good = base / "2026-11-29_2128_ams2_monza_formula-hitech-gen1-model3-low-d"
    mid = base / "2026-11-29_2129_ams2_monza_formula-hitech-gen1-model3-low-d"
    late = base / "2026-11-29_2130_ams2_monza_formula-hitech-gen1-model3-low-d"
    folder["native"].rename(good)
    folder["simhub"].rename(mid)
    folder["empty"].rename(late)
    _clear()
    folders = sorted(sessions.list_session_folders(base), key=lambda path: path.name)
    assert [item.name for item in folders] == [good.name, mid.name, late.name], \
        [item.name for item in folders]
    drives = history._fold(pb._corpus(folders))
    assert len(drives) == 1, [[copy.name for copy, _a in drive.copies] for drive in drives]
    assert [copy for copy, _answer in drives[0].copies] == [good, mid, late]
    rows = history.pb_history(folders)
    assert len(rows) == 1 and rows[0]["session_id"] == good.name, [row["session_id"] for row in rows]
    assert rows[0]["best_s"] == pytest.approx(110.613)
    assert rows[0]["gap_s"] is None, "the drive was measured against itself"


def test_a_merge_never_puts_two_native_recordings_in_one_drive(tmp_path) -> None:
    """`_joins`'s guard survives the merge: two natives are two drives even when one window pairs both.

    The rig's 21:21 and 21:22 Monza recordings are two native windows a minute apart, and a SimHub
    window that started between them pairs with **both** (`SAME_DRIVE_S`). Merging the drives it pairs
    with would make one drive of two native recordings, so nothing is merged: the SimHub window joins
    the first drive, which is History's order, and the second native stays a drive of its own.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    first = _window(base, laps=NATIVE, source="native_ams2",
                    date_utc="2026-11-29T21:21:00Z", conditions=DRY)
    second = _window(base, laps=SIMHUB, source="native_ams2",
                     date_utc="2026-11-29T21:22:00Z", conditions=DRY)
    window = _window(base, laps=SIMHUB, source="simhub",
                     date_utc="2026-11-29T21:21:30Z", conditions=UNKNOWN, no_positions=True)
    names = ("2026-11-29_2121_ams2_monza_formula-hitech-gen1-model3-low-d",
             "2026-11-29_2122_ams2_monza_formula-hitech-gen1-model3-low-d",
             "2026-11-29_2123_ams2_monza_formula-hitech-gen1-model3-low-d")
    for folder, name in zip((first, second, window), names):
        folder.rename(base / name)
    _clear()
    folders = sorted(sessions.list_session_folders(base), key=lambda path: path.name)
    corpus = pb._corpus(folders)
    assert pb._same_drive(corpus.answer(folders[0]), corpus.answer(folders[1])) is False
    assert pb._same_drive(corpus.answer(folders[0]), corpus.answer(folders[2])) is True
    assert pb._same_drive(corpus.answer(folders[1]), corpus.answer(folders[2])) is True, \
        "the fixture is not the case: the SimHub window does not pair with both natives"
    drives = history._fold(corpus)
    assert len(drives) == 2, [[copy.name for copy, _a in drive.copies] for drive in drives]
    assert [copy.name for copy, _answer in drives[0].copies] == [names[0], names[2]], \
        [copy.name for copy, _a in drives[0].copies]
    assert [copy.name for copy, _answer in drives[1].copies] == [names[1]]
    for drive in drives:
        natives = [copy for copy, answer in drive.copies
                   if str(answer.get("source") or "") in pb.NATIVE_SOURCES]
        assert len(natives) == 1, [copy.name for copy in natives]


# --------------------------------------------------------------- what the driver reads on History
def test_history_prints_no_gap_on_the_copy_of_one_drive(monza, monkeypatch) -> None:
    """J1's symptom on the page: "1:52.249 · +1.636 s vs the PB then" is gone from the SimHub copy.

    The gap is History's own sentence (`core.serve._session_blocks(..., gaps=...)`, keyed on the
    session id of the row that holds the drive's best lap), so the fold and the page are checked
    together: one row, on the native recording, and nothing on the two windows of the same drive.
    """
    from fastapi.testclient import TestClient

    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", monza["base"])
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    pb.forget()
    page = TestClient(serve.app).get("/history").text
    assert page.count("vs the PB then") == 0, (
        "History still measures a window of the drive against a lap of the same drive: "
        + page[page.index("vs the PB then") - 200:page.index("vs the PB then") + 40])
    blocks = page.split('<section class="session"')[1:]
    assert len(blocks) == 3, "the page does not list the three folders"
    for block in blocks:
        assert "+1.636" not in block, "the gap against the drive's own lap is on the page"
    native_block = next(block for block in blocks if monza["native"].name in block.split(">")[0])
    assert "1:50.613" in native_block, native_block.split("</p>")[0]


# ------------------------------------------------------------------- the rig's own folders, if here
MONZA_FOLDERS = [folder for folder in all_drives()
                 if "monza" in folder.name.lower() and ("_2121_" in folder.name
                                                        or "_2122_" in folder.name)]


@pytest.mark.skipif(len(MONZA_FOLDERS) < 3,
                    reason=("the rig's 29 Nov Monza folders (…_2121_…, …_2121_…-2, …_2122_…) are "
                            "in neither sessions/ nor .scratch/ on this machine"))
def test_the_rigs_own_monza_folders_fold_the_way_the_pairing_says() -> None:
    """On the rig's bytes: every pair the pairing makes is a pair the fold puts in one drive.

    The rule, without depending on which of the three sorts first: if `drive_pair` says two of these
    folders are one drive, then the fold holds them in one drive — that is exactly the answer
    `…_2121_…-2` did not get at 32a5337, and it needs no fixed expectation about the rig's data.
    """
    for folder in MONZA_FOLDERS:
        assert here(folder) and folder.is_dir(), folder
    folders = sorted(MONZA_FOLDERS, key=lambda path: path.name)
    drives = history._fold(pb._corpus(folders))
    where = {copy: index for index, drive in enumerate(drives)
             for copy, _answer in drive.copies}
    assert set(where) == set(folders), [folder.name for folder in folders]
    paired = 0
    for index, left in enumerate(folders):
        for right in folders[index + 1:]:
            answer = pb.drive_pair(left, right, folders=folders)
            if not answer.paired:
                continue
            paired += 1
            assert where[left] == where[right], (
                f"{left.name} and {right.name} are one drive ({answer.reason}) but History folded "
                f"them apart: {[[copy.name for copy, _a in drive.copies] for drive in drives]}")
    assert paired, "no two of the rig's Monza folders pair: the test is not exercising the rule"
    rows = history.pb_history(folders)
    for row in rows:
        own = set(row["drive_folders"])
        if row["pb_then"] is not None:
            assert row["pb_then"]["folder"] not in own, (
                f"{row['session_id']} was measured against {row['pb_then']['folder']}, a folder of "
                f"its own drive")
    assert len({row["session_id"] for row in rows}) == len(rows)
    # every native recording is in a drive of its own kind: one native per drive
    for drive in drives:
        natives = [copy for copy, answer in drive.copies
                   if str(answer.get("source") or "") in pb.NATIVE_SOURCES]
        assert len(natives) <= 1, [copy.name for copy in natives]
