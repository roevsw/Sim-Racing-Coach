"""G45, the rest of it: **the evening is one drive, and a copy answers with the record**.

The rig check of v0.3.20 (2026-12-03, H1 and H2) found the pairing half done. `laps.pb.drive_pair`
could pair the native 16:03 window with the SimHub window restarted at 19:01, but:

* **H1** `laps.history._fold` compared a folder only with `drive.copies[0]` — the *first* folder of a
  drive by name. On 29 Nov that was `…_1603_…`, the SimHub window that opened with **0 laps**, so
  every later SimHub window was measured against it, refused as "both SimHub recordings", and never
  compared with the native `…_1603_…-2`. One drive there is one native and two SimHub recordings.
  History kept 19:01 as its own row ("+9.756 s vs the PB then") and the 19:01 Report answered from its
  own window: lap 5 invalid although native lap 15 is valid, "(conditions unknown)" although the
  native recording states dry;
* **H2** the native folder's lap files 1–7 were all saved at 19:02:45–54 (rewritten together), so
  `core.session.lap_clock` called the whole folder "not a clock" although laps 8–17 are a real
  sequence. The clock is now **the longest sequential run** of a folder, and only the laps in that run
  may pair two folders.

Everything below is built to the rig's own table: four folders, the empty SimHub window included, the
save times of H2, and two laps of one physical lap timed 0.13–0.29 s apart — more than the 0.1 s the
no-clock rule allows, inside the 0.5 s the clock rule allows, so the pairing here can only come from
the clock. Where this machine has the rig's drives, the same rule is checked on them.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest
from real_drives import drive, needs

from analysis.report import build_report
from core import session as sessions
from ingest.synthetic import write_session
from laps import history, pb

#: The fixture's evening, built by the same helpers `test_g45_drive_pairing.py` uses (one rig, one set
#: of fixtures — a second copy of them would be a second answer to the same question).
from test_g45_drive_pairing import DRY, RING, UNKNOWN, _restate, _window

#: The native window's evening (rig 2026-11-29, H2's save times): laps 1–5 were rewritten together
#: at 19:02:45–49, laps 6–9 are a real sequence. `(lap, time_s, written at, valid)`. Lap 8 is the
#: rig's native lap 15 — **valid**, while the SimHub copy of the same physical lap (twin lap 5) is
#: what the rig read as "invalid" on the 19:01 Report.
NATIVE = ((1, 470.000, "2026-11-29T19:02:45Z", False),
          (2, 468.133, "2026-11-29T19:02:46Z", False),
          (3, 471.595, "2026-11-29T19:02:47Z", True),
          (4, 469.913, "2026-11-29T19:02:48Z", True),
          (5, 481.753, "2026-11-29T19:02:49Z", False),
          (6, 460.548, "2026-11-29T19:24:26Z", True),
          (7, 462.667, "2026-11-29T19:32:09Z", True),
          (8, 465.100, "2026-11-29T19:39:54Z", True),
          (9, 458.000, "2026-11-29T19:47:32Z", True))

#: The SimHub window restarted at 19:01: seven laps, and its lap *n* is the native lap *n + 3* — the
#: rig's numbering was +10 (SimHub lap 3 = native lap 13), the shape is what matters. Laps 3–6 end
#: 2 s after the native's laps 6–9, and their times differ by 0.13–0.29 s: too much for the 0.1 s
#: no-clock rule, well inside the 0.5 s the clock allows.
TWIN = ((1, 470.500, "2026-11-29T19:08:39Z", True),
        (2, 484.266, "2026-11-29T19:16:43Z", False),
        (3, 460.680, "2026-11-29T19:24:24Z", True),
        (4, 462.850, "2026-11-29T19:32:07Z", True),
        (5, 465.350, "2026-11-29T19:39:52Z", False),     # the rig's "lap 5 invalid, native 15 valid"
        (6, 458.290, "2026-11-29T19:47:30Z", True),
        (7, 469.000, "2026-11-29T19:55:19Z", True))

#: The SimHub window that was still the first one (16:04): three laps of the same drive, all its lap
#: files saved together (a copy time — the repository's 16:04 folder is exactly that).
FIRST_SIMHUB = ((1, 468.200, "2026-11-29T19:38:00Z", False),
                (2, 471.700, "2026-11-29T19:38:00Z", True),
                (3, 470.000, "2026-11-29T19:38:00Z", True))

#: An earlier native drive on the same track and car, so the evening has a PB "as it stood then".
EARLIER = ((1, 505.000, "2026-11-29T12:43:10Z", False),
           (2, 512.000, "2026-11-29T12:51:40Z", True),
           (3, 483.000, "2026-11-29T13:00:44Z", True))


def _empty_window(base: Path, *, source: str, date_utc: str, identity_from: Path) -> Path:
    """A window that opened and recorded **no lap** — the rig's `…_1603_…` (H1's whole cause).

    It is the same session folder the app writes: `session.json` with the real drive's game, track,
    layout and car, `source` and `date_utc` as given, and no lap entry and no lap file at all.
    """
    folder = write_session(base, RING, laps=1, hz=20.0)
    (folder / "laps" / "lap_001.csv").unlink()
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    source_meta = json.loads((identity_from / "session.json").read_text(encoding="utf-8"))
    for key in ("game", "track", "layout", "car", "car_class", "track_length_m"):
        meta[key] = source_meta[key]
    meta["laps"] = []
    meta["source"] = source
    meta["date_utc"] = date_utc
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder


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


@pytest.fixture()
def evening(tmp_path) -> dict[str, Path]:
    """The rig's evening, in the order the folders were written (so the names sort the same way).

    `…_1603_…` SimHub, 0 laps · `…_1603_…-2` native, 9 · `…_1604_…` SimHub, 3 · `…_1901_…` SimHub, 7 —
    and an earlier native drive (11:34) so History has a PB "as it stood then".
    """
    base = tmp_path / "sessions"
    base.mkdir()
    earlier = _window(base, laps=EARLIER, source="native_ams2",
                      date_utc="2026-11-29T11:34:43Z", conditions=DRY, stamp="file")
    empty = _empty_window(base, source="simhub", date_utc="2026-11-29T16:03:57Z",
                          identity_from=earlier)
    native = _window(base, laps=NATIVE, source="native_ams2",
                     date_utc="2026-11-29T16:03:59Z", conditions=DRY, stamp="file")
    first = _window(base, laps=FIRST_SIMHUB, source="simhub",
                    date_utc="2026-11-29T16:04:01Z", conditions=UNKNOWN, stamp="file",
                    no_positions=True)
    twin = _window(base, laps=TWIN, source="simhub",
                   date_utc="2026-11-29T19:01:39Z", conditions=UNKNOWN, stamp="file",
                   no_positions=True)
    _clear()
    return {"base": base, "earlier": earlier, "empty": empty,
            "native": native, "first": first, "twin": twin}


def _folded(evening: dict[str, Path]):
    folders = sessions.list_session_folders(evening["base"])
    return history._fold(pb._corpus(folders)), folders


# ------------------------------------------------------- H2: the clock is the longest sequential run
def test_the_clock_is_the_longest_sequential_run_of_a_folder(evening) -> None:
    """H2, on the rig's own save times: laps 1–5 are a copy block, laps 6–9 are the clock."""
    native = evening["native"]
    clock = sessions.summary(native)["lap_clock"]
    assert clock["usable"] is True, clock["why"]
    assert clock["run"] == [6, 7, 8, 9], clock["run"]
    by_number = {row["number"]: row for row in clock["laps"]}
    assert [number for number in sorted(by_number) if by_number[number]["clock"]] == [6, 7, 8, 9]
    # the rewritten block is named for what it is, in the words the rig used
    assert "copy time" in clock["why"] and "laps 6–9" in clock["why"], clock["why"]
    assert "lap 2 of 468.133 s was written 1 s after lap 1" in clock["why"], clock["why"]
    # a lap outside the run has no end time at all: its save time is a copy time
    rows, usable, why = pb._lap_rows(sessions.summary(native))
    assert usable is True and "laps 6–9" in why, why
    ends = {number: end for number, _time, end in rows}
    assert ends[1] is None and ends[5] is None, "a copied lap's save time was used as its end clock"
    assert ends[6] is not None and ends[9] is not None


def test_a_folder_that_is_a_copy_whole_is_still_refused(evening) -> None:
    """The one thing H2 must not lose: a folder copied whole says nothing (the trap of G45)."""
    first = evening["first"]
    clock = sessions.summary(first)["lap_clock"]
    assert clock["usable"] is False and clock["run"] == [], clock["why"]
    assert "copy time" in clock["why"], clock["why"]
    assert all(row["clock"] is False for row in clock["laps"])


# ------------------------------------------------- H2's consequence: the clock decides the pairing
def test_the_pairing_is_decided_by_the_run_and_not_by_the_0_1_s_rule(evening) -> None:
    """Without the run the two windows are 0.13–0.29 s apart and must stay apart; with it, one drive."""
    folders = sessions.list_session_folders(evening["base"])
    native, twin = evening["native"], evening["twin"]
    answer = pb.drive_pair(native, twin, folders=folders)
    assert answer.paired, answer.reason
    assert answer.clock is True and answer.how == "the same laps", answer.reason
    assert answer.laps == ((6, 3), (7, 4), (8, 5), (9, 6)), answer.laps
    assert "ended within" in answer.reason and "one drive" in answer.reason, answer.reason
    # the counterfactual: the lap times alone would *not* have paired them
    native_rows, _usable, _why = pb._lap_rows(sessions.summary(native))
    twin_rows, _usable, _why = pb._lap_rows(sessions.summary(twin))
    assert len(pb._tight_run(native_rows, twin_rows)) < pb.DRIVE_LAPS, \
        "the fixture does not need the clock: the lap times alone already pair the windows"


# ------------------------------------------- H1: the evening is one drive, folded through any copy
def test_the_rigs_evening_folds_into_one_drive(evening) -> None:
    """H1: the 16:04 and 19:01 SimHub windows join the native copy, not the empty SimHub folder."""
    drives, _folders = _folded(evening)
    evening_drives = [drive for drive in drives
                      if evening["native"] in [folder for folder, _answer in drive.copies]]
    assert len(evening_drives) == 1, [drive.order for drive in evening_drives]
    copies = [folder for folder, _answer in evening_drives[0].copies]
    assert copies == [evening["empty"], evening["native"], evening["first"], evening["twin"]], \
        [folder.name for folder in copies]
    # the drive's record is the native copy — the same rule `one_copy` states
    assert history._native_copy(evening_drives[0]) == evening["native"]
    # and the earlier drive is a drive of its own
    assert len(drives) == 2, [drive.order for drive in drives]


def test_history_prints_the_drives_gap_once_and_not_on_a_copy(evening) -> None:
    """H1's symptom on the data History prints: 19:01 must not carry the drive's gap by itself."""
    folders = sessions.list_session_folders(evening["base"])
    rows = history.pb_history(folders)
    assert len(rows) == 2, [row["session_id"] for row in rows]
    evening_row = next(row for row in rows
                       if row["session_id"] == evening["native"].name)
    assert evening_row["gap_s"] is not None, "the fixture has no PB then: no gap to print"
    assert evening["twin"].name in evening_row["sessions"], \
        "the 19:01 window is not named as a copy of the drive whose row this is"
    assert evening_row["native_folder"] == str(evening["native"])
    assert evening_row["best_s"] == pytest.approx(458.000), \
        "the drive's best is not the record's quickest whole lap"
    assert not any(row["session_id"] == evening["twin"].name for row in rows), \
        "the 19:01 window is still a drive of its own"


def test_the_fold_never_puts_two_native_recordings_in_one_drive(tmp_path) -> None:
    """The guard H1 must keep: two native windows on one clock are still two drives (21:21/21:22)."""
    base = tmp_path / "sessions"
    base.mkdir()
    first = _window(base, laps=NATIVE, source="native_ams2",
                    date_utc="2026-11-29T16:03:59Z", conditions=DRY, stamp="file")
    second = _window(base, laps=NATIVE, source="native_ams2",
                     date_utc="2026-11-29T16:04:30Z", conditions=DRY, stamp="file")
    _clear()
    drives, _folders = _folded({"base": base})
    assert len(drives) == 2, [[folder.name for folder, _a in drive.copies] for drive in drives]
    assert {folder for drive in drives for folder, _a in drive.copies} == {first, second}


# --------------------------------------------- H1: the Report's answers come from the native copy
def test_the_copy_answers_with_the_records_validity_and_conditions(evening) -> None:
    """The 19:01 Report: lap 5 valid (native lap 8), its weather the native's — **for the laps the
    pairing matched and no others** (G53, rig §2 A).

    The pairing here is the rig's: this window's laps 3–6 ended on the same clock times as the native
    laps 6–9, so those four laps take the record's type, validity and weather. Its laps 1 and 2 have no
    partner the recordings prove (the native's 1–5 were rewritten together, so they have no end clock,
    and its lap 4 is 0.587 s away from this window's lap 1 — over `LAP_AGREE_S`), and the extrapolated
    offset would have claimed native laps 4 and 5 for them. The rig found that claim on three windows:
    the 19:01 out-lap read native lap 11's `timed … valid`, the 16:04 window's 0.022 s lap 11 read
    `timed … valid`, and the 14:37 in-lap read `out`. A lap with no partner states its own answer —
    including its own `unknown` weather.
    """
    twin, native = evening["twin"], evening["native"]
    report = build_report(twin)
    rows = {lap["number"]: lap for lap in report["laps"]}
    assert rows[5]["valid"] is True, "the copy's own 'invalid' was printed over the record's 'valid'"
    assert rows[5]["type"] == "timed"
    assert rows[5]["validity_text"] == "valid", rows[5]["validity_text"]
    assert (rows[5]["conditions"] or {}).get("label") == "dry", rows[5]["conditions"]
    # the four matched laps state the record's weather …
    assert all((rows[number]["conditions"] or {}).get("label") == "dry" for number in range(3, 7))
    # … and the three the pairing did not match keep their own answer, weather included
    assert all((rows[number]["conditions"] or {}).get("label") == "unknown" for number in (1, 2, 7))
    assert rows[1]["type"] == "out", "the copy's own out-lap is not the native's lap 4"
    assert rows[2]["valid"] is False, "the copy's own lap 2 was not answered by the native's lap 5"
    note = " ".join(report["notes"])
    assert native.name in note, note
    assert "(laps 3–6 here are laps 6–9 there)" in note, note   # the pairing's run, +3
    assert "every other lap keeps this window's own answer" in note, note
    # the record's own answers, lap by lap, on the mapping the pairing found (this window's lap 3–6
    # are the native laps 6–9)
    native_rows = {row["number"]: row for row in sessions.summary(native)["lap_details"]}
    assert report["reference_lap"] == 6, \
        "the reference is not the quickest lap the record states as valid"   # native lap 9
    for number, lap in rows.items():
        record = native_rows.get(number + 3)
        if record is None or number < 3:
            continue
        assert lap["valid"] is bool(record["valid"]), (number, lap["valid"], record["valid"])


def test_the_copy_reads_the_records_weather_for_its_pb(evening) -> None:
    """G45's other half: "conditions unknown" about a drive whose native recording states dry."""
    folders = sessions.list_session_folders(evening["base"])
    twin = evening["twin"]
    best = pb.personal_best(twin, folders=folders)
    assert best is not None
    assert best.folder == evening["native"], "the PB of this drive is not its record's lap"
    assert best.compared_keys == ("dry/cold",), best.compared_keys
    assert best.conditions_note == "", best.conditions_note
    record = pb.record_copy(twin, folders=folders)
    assert record == (evening["native"], 3), record


def test_a_native_folder_is_its_own_record(evening) -> None:
    """Nothing changes for a native folder: no rule of the copies touches its own answers."""
    folders = sessions.list_session_folders(evening["base"])
    assert pb.record_copy(evening["native"], folders=folders) is None
    report = build_report(evening["native"])
    rows = {lap["number"]: lap for lap in report["laps"]}
    assert rows[8]["valid"] is True and rows[1]["valid"] is False
    assert rows[1]["conditions"]["label"] == "dry"
    assert "native copy" not in " ".join(report["notes"])


# ---------------------------------------- G53 (A): which laps the record may answer, one at a time
def test_the_record_answers_only_the_laps_the_pairing_matched(evening) -> None:
    """The mapping is the pairing's run, not the offset it implies (G53, rig 2026-12-03 §2 A).

    This window's laps 3–6 ended on the clock times of the native laps 6–9: those four are the same
    physical laps. Its laps 1 and 2 have no such partner (the native's 1–5 were rewritten together and
    carry no end clock, and its lap 4 is 0.587 s away from this window's lap 1 — over `LAP_AGREE_S`),
    and its lap 7 has no lap on the record at all. The offset (+3) would have claimed native laps 4 and
    5 for its laps 1 and 2, which is how the rig's 19:01 window came to read its out-lap as native lap
    11's `timed … valid`.
    """
    folders = sessions.list_session_folders(evening["base"])
    twin, native = evening["twin"], evening["native"]
    found = pb.record_laps(twin, folders=folders)
    assert found is not None and found[0] == native, found
    assert found[1] == {3: 6, 4: 7, 5: 8, 6: 9}, found[1]
    # the offset is still stated — it is where the numbering starts, not a claim about every lap
    assert pb.record_copy(twin, folders=folders) == (native, 3)


def test_a_started_together_window_is_answered_across_a_shifted_numbering() -> None:
    """G53 + G45 K2: one physical lap is answered even when its number shifted by a fragment.

    The 16:04 window and the native window opened two seconds apart, so both number their laps from
    the same crossing — until a recording loses its place. The rig's 16:04 window wrote lap 11 with
    two rows, 0.022 s, while the native lap 11 is 457.741 s: that fragment is nobody's lap, and from
    there the two numberings differ by one. Its lap 12 is **457.680 s** against the native lap 11's
    **457.741 s**, 0.061 s apart — the same lap — and the rig printed it `(conditions unknown)`
    because the rule only ever compared the same number (K2). Lap 1 differs by 1.93 s (0.76 % of the
    lap, one recording losing a moment inside it) and is still the same lap.

    The equal numbers are tried first, and the laps they do not tie are matched **in order** by
    `_same_lap` alone — a numbering offset, never a claim about a lap the evidence does not carry.
    """
    def summary_of(times: dict[int, float]) -> dict:
        return {"lap_clock": {"usable": False, "why": "a copy time", "laps": [
            {"number": number, "time_s": time_s, "clock": False}
            for number, time_s in sorted(times.items())]}}

    copy = summary_of({1: 252.780, 2: 471.297, 11: 0.022, 12: 457.680})
    record = summary_of({1: 254.711, 2: 468.133, 11: 457.741, 12: 822.692})
    matched = pb._record_mapping(copy, record,
                                 pb._Verdict(True, "started together", how="started together"))
    assert matched == {1: 1, 2: 2, 12: 11}, matched
    # the 0.022 s wrap is nobody's lap, and the native 822.692 s lap 12 is nobody's lap either:
    # a match still has to be evidence (a lap time within `LAP_SAME_SHARE`, or two ends on one clock)
    assert 11 not in matched and 12 not in matched.values()
    # ...and a fragment can never take a flying lap's number however the offset falls
    assert pb._same_lap((0.022, None), (457.741, None)) is False


# ------------------------------------------------------------------ H1 and H2 on the rig's own drives
NURB_1603 = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
NURB_1604 = drive("2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3")
IMOLA_NATIVE = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")


@needs(NURB_1603, "the native 16:03 Nordschleife folder")
@needs(NURB_1604, "the 16:04 SimHub Nordschleife folder")
def test_the_rigs_empty_simhub_window_no_longer_splits_the_drive(tmp_path) -> None:
    """H1 on the rig's bytes: the empty SimHub folder sorts first, and the 16:04 copy must still join.

    The repository does not carry the rig's empty `…_1603_…` folder, so it is built here — same name,
    the real drive's identity, no laps — and the real 16:03 (native), 16:04 (SimHub) and 19:01
    (SimHub) folders are folded with it. The 16:04 window must still be the native window's copy; the
    rule that compared every folder with `copies[0]` alone measured it against the empty SimHub one
    and refused it as "both SimHub recordings".
    """
    folders = [NURB_1603, NURB_1604]
    empty = _empty_window(tmp_path, source="simhub",
                          date_utc="2026-11-29T16:03:57Z", identity_from=NURB_1603)
    _clear()
    corpus = pb._corpus([empty] + folders)
    drives = history._fold(corpus)
    with_native = next(drive for drive in drives
                       if NURB_1603 in [folder for folder, _answer in drive.copies])
    copies = [folder for folder, _answer in with_native.copies]
    assert empty in copies and NURB_1604 in copies, [folder.name for folder in copies]
    # the defect, in one line: measured against the empty SimHub folder the 16:04 window is refused
    assert pb._same_drive(corpus.answer(empty), corpus.answer(NURB_1604)) is False
    assert "both SimHub" in pb.drive_pair(empty, NURB_1604, folders=[empty] + folders).reason


@needs(IMOLA_NATIVE, "the native Imola folder")
@needs(IMOLA_SIMHUB, "the Imola SimHub folder")
def test_the_real_imola_copy_reads_the_native_recording() -> None:
    """The pair the repository can show: one drive, and the SimHub copy's Report states the native's.

    Both folders' recordings are the same nine laps; the SimHub window states no weather on any of
    them while the native one states dry/cold on all nine. The copy's Report must therefore name the
    native recording, print dry, and answer its laps' validity from that recording — the same rule
    that already made the native copy the one that competes for the PB.
    """
    folders = sessions.list_session_folders(IMOLA_NATIVE.parent)
    record = pb.record_copy(IMOLA_SIMHUB, folders=folders)
    assert record == (IMOLA_NATIVE, 0), record
    report = build_report(IMOLA_SIMHUB)
    assert all((lap["conditions"] or {}).get("label") == "dry" for lap in report["laps"])
    assert IMOLA_NATIVE.name in " ".join(report["notes"])
    native_rows = {row["number"]: row for row in sessions.summary(IMOLA_NATIVE)["lap_details"]}
    for lap in report["laps"]:
        record_row = native_rows[lap["number"]]
        assert lap["valid"] is bool(record_row["valid"]), lap["number"]
        assert lap["type"] == record_row["type"], lap["number"]
    best = pb.personal_best(IMOLA_SIMHUB, folders=folders)
    assert best is not None and best.folder == IMOLA_NATIVE
    assert best.conditions_note == "", best.conditions_note


# ------------------------------------------------------------------------------ what the pages print
@pytest.fixture()
def page(evening, monkeypatch):
    """The app serving the fixture's evening: History and the Report, as the rig reads them."""
    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", evening["base"])
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    pb.forget()
    from fastapi.testclient import TestClient

    yield TestClient(serve.app)
    serve._REPORT_CACHE.clear()


def test_history_prints_the_drives_gap_once(page, evening) -> None:
    """H1 on History: the 19:01 block no longer wears the drive's "+9.756 s vs the PB then"."""
    page_text = page.get("/history").text
    assert page_text.count("vs the PB then") == 1, \
        "the gap to the PB then is printed on more than the drive that holds the best lap"
    blocks = page_text.split('<section class="session"')[1:]      # [0] is the page before any drive
    twin_block = next(block for block in blocks if evening["twin"].name in block.split("</h2>")[0])
    native_block = next(block for block in blocks if evening["native"].name in block.split("</h2>")[0])
    assert "vs the PB then" not in twin_block, twin_block.split("</p>")[0]
    assert "vs the PB then" in native_block, native_block.split("</p>")[0]
    # the copy's best lap is the quickest lap the **record** states as valid in this recording's own
    # rows (lap 6); its last lap, which the record does not hold, keeps its own weather and time
    assert "best dry/cold 7:38.290" in twin_block, twin_block.split("</p>")[0]
    assert "unknown 7:49.000" in twin_block, twin_block.split("</p>")[0]


def test_the_report_prints_one_row_per_lap_the_window_recorded(evening) -> None:
    """G53, rig §2 A: **14 laps are 14 rows**, not 17.

    The 16:04 window recorded fourteen laps while the native window kept recording to seventeen, and
    `_with_record` wrote the record's laps 15–17 into a table of fourteen: the driver scrolled past
    three laps their window never recorded. The record's answer replaces a row this window already has
    and never adds one — this window has three.
    """
    first = evening["first"]
    report = build_report(first)
    numbers = [lap["number"] for lap in report["laps"]] + [lap["number"] for lap in report["missing"]]
    assert sorted(numbers) == [1, 2, 3], numbers
    note = " ".join(report["notes"])
    assert "(laps 1–3 here are laps 1–3 there)" in note, note


def test_the_report_of_the_copy_states_the_records_answers(page, evening) -> None:
    """H1 on the Report: lap 5 valid, the native recording's weather, and one sentence saying so."""
    page_text = page.get(f"/session/{evening['twin'].name}?tab=report").text
    assert evening["native"].name in page_text, "the Report does not say where its answers came from"
    # the PB line under the title: the drive's weather is the record's, so no "(conditions unknown)"
    pbline = page_text.split("<p class='pbline'>", 1)[1].split("</p>", 1)[0]
    assert "conditions unknown" not in pbline, pbline
    assert "dry" in pbline, pbline
    row = page_text.split("<a href='?lap=5'>5</a>", 1)[1].split("</tr>", 1)[0]
    assert "<td>valid</td>" in row, row
    assert "invalid" not in row, row
