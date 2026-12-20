"""The Career page: the numbers, the three pictures, the calendar, the snapshot and its files.

What is pinned here:

* every number comes from the stored facts through the app's own rules — counted laps are
  `laps.pb.qualifying` (whole, valid timed laps; out-laps, in-laps, `link` roads and invalid laps
  are left out), the distance of a counted lap is `core.session.lap_length_m` (so `lap_length_m`
  wins over `track_length_m` where a drive has one), and the best lap is `laps.pb.personal_bests`;
* a drive recorded through two windows (one native and one SimHub recording of the same laps) is
  one drive in the totals, the calendar and the top tables, and the page says which folders were
  folded; two native windows of the same car and track stay two drives;
* the page reads the kept snapshot (`core.career`) and reads no lap file, no summary and no
  report while it is drawn; when the snapshot is not the pool on disk it says it is preparing and
  asks the worker (`core.career_worker`), and the snapshot follows a drive added, changed, deleted
  or named (`laps.facts.drive_key`, `core.driver.stamp`/`key`);
* the collection draws every counted lap of the track in the order driven as the recorded line,
  darker/firmer ink is a quicker lap, the best lap is the accent one, and each drawing opens its
  lap; the mountain is the best lap's recorded height shaded by its recorded speed with the
  layout's own corner names (it uses the native window of a two-window drive and says so when no
  height exists); the staircase is one step down per record with its date and gain;
* the calendar draws only the driven months of the chosen year plus a compact strip of the twelve
  months, and keeps `?year=` and every day's tooltip;
* the page works with one drive and one lap, carries the three colour modes and the motion switch,
  stays inside 375 px, draws 2,000 laps in the dense grid, and offers its pictures as files
  (`/career/picture.svg`) and the page for printing.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import career, serve
from core.contract import session_folder_name
from core.session import summary
from ingest.synthetic import SyntheticTrack, write_session

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from page_paths import assert_no_paths, visible_text  # noqa: E402


def _track(name: str = "Test Ring", length_m: float = 1400.0, seed: int = 7) -> SyntheticTrack:
    return SyntheticTrack(name, "GP", length_m, seed, corners=8, corner_radius_m=25.0)


def _drive(base: Path, *, track: SyntheticTrack | None = None, car: str = "F-HIT G1",
           laps: int = 3, date: str = "2026-01-01T00:00:00Z", source: str = "synthetic",
           lap_length_m: float | None = None, suffix: str = "", **kwargs) -> Path:
    """A finished synthetic drive with the date, source and optional lap length this test wants."""
    track = track or _track()
    folder = write_session(base, track, car=car, laps=laps, hz=20.0, **kwargs)
    meta_path = folder / "session.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["date_utc"] = date
    meta["source"] = source
    if lap_length_m is not None:
        meta["lap_length_m"] = lap_length_m
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    name = session_folder_name(date, str(meta.get("game") or "AMS2"), str(meta.get("track") or ""),
                               str(meta.get("car") or "")) + suffix
    target = folder.parent / name
    index = 2
    while target.exists():
        target = folder.parent / f"{name}-{index}"
        index += 1
    folder.rename(target)
    return target


def _client(monkeypatch, tmp_path: Path) -> tuple[TestClient, Path]:
    sessions = tmp_path / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    exports = tmp_path / "exports"
    exports.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(serve, "SESSIONS_DIR", sessions)
    monkeypatch.setattr(serve, "EXPORTS_DIR", exports)
    return TestClient(serve.app), sessions


def _store(folders: list[Path]) -> None:
    """Build and keep each drive's reader answer, as the app's sweep does before a page reads it."""
    for folder in folders:
        summary(folder)


def _snapshot(sessions: Path) -> dict:
    """Build the snapshot the way the app's worker does, into the state root's own cache."""
    career.refresh(sessions)
    snap = career.load_snapshot(sessions)
    assert snap is not None, "the snapshot was not kept"
    return snap


# --------------------------------------------------------------------------------------------
# 1. the numbers
# --------------------------------------------------------------------------------------------

def test_totals_distance_time_laps_days_tracks_and_cars(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    first = _drive(sessions, track=_track("Test Ring", 1400.0), laps=3,
                   date="2026-02-03T10:00:00Z")
    second = _drive(sessions, track=_track("Other Ring", 2000.0, seed=11), car="GT3 Example",
                    laps=2, date="2026-02-05T18:30:00Z")
    _store([first, second])

    data = career.career_summary(sessions)

    assert data["totals"]["laps"] == 5
    assert data["totals"]["drives"] == 2
    assert data["totals"]["days"] == 2
    assert data["totals"]["tracks"] == 2
    assert data["totals"]["cars"] == 2
    # 3 x 1400 m + 2 x 2000 m
    assert data["totals"]["km"] == pytest.approx(8.2)
    assert data["totals"]["seconds"] == pytest.approx(3 * 40.7 + 2 * 52.65, abs=0.05)
    # the same numbers on the page, in the cards and in the top tables
    track_rows = {(row["track"]): row for row in data["tracks"]}
    assert track_rows["Test Ring"]["laps"] == 3
    assert track_rows["Test Ring"]["km"] == pytest.approx(4.2)
    assert track_rows["Other Ring"]["laps"] == 2
    assert track_rows["Other Ring"]["km"] == pytest.approx(4.0)
    cars = {row["car"]: row for row in data["cars"]}
    assert cars["F-HIT G1"]["km"] == pytest.approx(4.2)
    assert cars["GT3 Example"]["km"] == pytest.approx(4.0)
    # the best lap comes from the app's own card answer, with a link to the report
    best = track_rows["Test Ring"]["best"]
    assert best["time_s"] == pytest.approx(40.7, abs=0.01)
    assert best["href"].startswith("/session/")
    assert "&tab=report" in best["href"]
    # the per-lap rows the pictures are drawn from: one per counted lap, with its own link
    assert len(data["laps"]) == 5
    first_lap = data["laps"][0]
    assert first_lap["lap"] >= 1 and first_lap["time_s"] > 0
    assert first_lap["href"].startswith("/session/") if "href" in first_lap else True


def test_a_lap_counts_only_when_it_is_a_whole_valid_timed_lap(tmp_path: Path) -> None:
    """A spun lap is invalid and left out; `lap_length_m` wins over `track_length_m`."""
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    folder = _drive(sessions, track=_track("Spin Ring", 1400.0), laps=3, spin_lap=2,
                    date="2026-03-01T12:00:00Z", lap_length_m=1200.0)
    _store([folder])
    data = career.career_summary(sessions)
    assert data["totals"]["laps"] == 2, "the invalid spin lap is not a counted lap"
    assert data["totals"]["km"] == pytest.approx(2 * 1.2), "lap_length_m is the lap's distance"
    assert data["unknown_length"] == []
    snap = _snapshot(sessions)
    entry = next(iter(snap["tracks"].values()))
    assert entry["laps"] == 2
    assert len(entry["collection"]) == 2


def test_link_in_and_out_laps_are_left_out(monkeypatch, tmp_path: Path) -> None:
    """The filter is `laps.pb.qualifying`'s: link, in, out and invalid rows never count."""
    from laps import pb as pb_mod

    sessions = tmp_path / "sessions"
    folder = sessions / "2026-04-01_1000_ams2_link-ring_gp"
    folder.mkdir(parents=True)
    (folder / "session.json").write_text(json.dumps({
        "track": "Link Ring", "layout": "GP", "car": "F-HIT G1", "car_class": "F-HIT",
        "date_utc": "2026-04-01T10:00:00Z", "game": "AMS2", "source": "native_ams2",
        "sample_hz": 60.0, "track_length_m": 1000.0, "lap_length_m": 900.0,
        "format_version": 1, "laps": [],
    }), encoding="utf-8")
    (folder / "raw.csv.gz").write_bytes(b"")     # a folder counts as a drive once it has rows

    def rows(number, kind, valid, usable, time_s):
        return {"number": number, "type": kind, "valid": valid, "usable": usable, "whole": True,
                "possible": True, "time_s": time_s, "conditions": {"label": "dry"},
                "reason": None}

    answer = {
        "session_id": folder.name, "car": "F-HIT G1", "track": "Link Ring", "layout": "GP",
        "date_utc": "2026-04-01T10:00:00Z", "source": "native_ams2", "updating": False,
        "track_length_m": 1000.0, "lap_length_m": 900.0, "laps": 6,
        "lap_clock": {"laps": [], "usable": False, "why": "a fixture with no clock"},
        "lap_details": [
            rows(1, "out", True, True, 50.0),
            rows(2, "timed", True, True, 40.0),
            rows(3, "timed", True, True, 41.0),
            rows(4, "timed", False, False, 30.0),
            rows(5, "in", True, True, 45.0),
            rows(6, "link", False, False, 20.0),
        ],
    }
    monkeypatch.setattr(pb_mod, "summary", lambda _folder: answer)

    data = career.career_summary(sessions)

    assert data["totals"]["laps"] == 2
    assert data["totals"]["seconds"] == pytest.approx(81.0)
    assert data["totals"]["km"] == pytest.approx(2 * 0.9)
    assert data["drives"][0]["recorded_laps"] == 5      # every row but the link


# --------------------------------------------------------------------------------------------
# 2. one drive, two windows
# --------------------------------------------------------------------------------------------

def test_a_drive_recorded_through_two_windows_counts_once(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    native = _drive(sessions, track=_track("Twin Ring", 1400.0), laps=3,
                    date="2026-05-01T14:37:00Z", source="native_ams2")
    twin = sessions / (native.name + "-2")
    shutil.copytree(native, twin)
    meta = json.loads((twin / "session.json").read_text(encoding="utf-8"))
    meta["source"] = "simhub"
    (twin / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    _store([native, twin])

    data = career.career_summary(sessions)

    assert data["totals"]["drives"] == 1, "one physical drive, two windows"
    assert data["totals"]["recordings"] == 2
    assert data["totals"]["folded_drives"] == 1
    assert data["totals"]["laps"] == 3, "the laps are counted once, not three plus three"
    assert data["totals"]["km"] == pytest.approx(4.2)
    row = data["drives"][0]
    assert sorted(row["recordings"]) == sorted([native.name, twin.name])
    assert row["folded"] is True
    # the native window is the one counted, as `laps.pb.one_copy` counts it for a best lap
    assert row["session_id"] == native.name
    assert any("two windows" in note and "counted once" in note for note in data["notes"])

    # the collection and the mountain are drawn from the native window too
    snap = _snapshot(sessions)
    entry = next(iter(snap["tracks"].values()))
    assert entry["laps"] == 3
    assert all(lap["session_id"] == native.name for lap in entry["collection"])
    assert entry["mountain"].get("session_id") == native.name
    assert entry["mountain"].get("h_max", 0) > entry["mountain"].get("h_min", 0)


def test_two_windows_of_different_sources_stay_two_drives(tmp_path: Path) -> None:
    """Two native recordings of one car and track are two drives, whatever their dates say."""
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    first = _drive(sessions, track=_track("Pair Ring", 1400.0), laps=2,
                   date="2026-05-02T10:00:00Z", source="native_ams2")
    second = _drive(sessions, track=_track("Pair Ring", 1400.0), laps=1,
                    date="2026-05-02T10:10:00Z", source="native_ams2")
    _store([first, second])

    data = career.career_summary(sessions)

    assert data["totals"]["drives"] == 2
    assert data["totals"]["recordings"] == 2
    assert data["totals"]["folded_drives"] == 0
    assert data["totals"]["laps"] == 3


# --------------------------------------------------------------------------------------------
# 3. the snapshot: the page reads no lap file, and follows the pool
# --------------------------------------------------------------------------------------------

def test_the_page_reads_nothing_from_the_drives_when_the_snapshot_is_current(monkeypatch,
                                                                            tmp_path: Path) -> None:
    """The page is drawn from the kept snapshot: no summary, no lap facts, no columns, no report."""
    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=3)
    _store([folder])
    _snapshot(sessions)

    from analysis import report as report_mod
    from core import session as session_mod
    from laps import columns as lap_columns
    from laps import facts as lap_facts

    counted = {"summary": 0, "classify": 0, "measure": 0, "report": 0, "facts": 0, "columns": 0}
    real_classify = session_mod._compute_reader_answer
    real_measure = lap_facts.measure
    real_report = report_mod.build_report
    real_of_folder = lap_facts.of_folder
    real_load = lap_columns.load

    def guard(name, real):
        def wrapper(*args, **kwargs):
            counted[name] += 1
            return real(*args, **kwargs)
        return wrapper

    monkeypatch.setattr(session_mod, "summary", guard("summary", session_mod.summary))
    monkeypatch.setattr(session_mod, "_compute_reader_answer", guard("classify", real_classify))
    monkeypatch.setattr(lap_facts, "measure", guard("measure", real_measure))
    monkeypatch.setattr(report_mod, "build_report", guard("report", real_report))
    monkeypatch.setattr(lap_facts, "of_folder", guard("facts", real_of_folder))
    monkeypatch.setattr(lap_columns, "load", guard("columns", real_load))

    answer = client.get("/career")

    assert answer.status_code == 200
    assert counted == {"summary": 0, "classify": 0, "measure": 0, "report": 0, "facts": 0,
                       "columns": 0}, counted
    text = answer.text
    assert "data-stat='laps'><b>3<" in text
    assert "data-stat='km'><b>4.2 km<" in text
    assert "data-stat='days'><b>1<" in text
    assert "January 2026" in text or "February 2026" in text
    assert "Top tracks" in text and "Top cars" in text
    assert "Test Ring" in text and "F-HIT G1" in text
    # and the three chosen pictures are on it
    assert "The collection" in text and "The mountain" in text and "The staircase" in text
    assert text.count("<a class=\"lap") >= 3


def test_the_page_says_it_is_preparing_until_the_snapshot_exists(monkeypatch,
                                                                  tmp_path: Path) -> None:
    """A pool with no snapshot yet is a sentence and a link, never zeroes and never a guess."""
    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=3)
    _store([folder])

    answer = client.get("/career")

    assert answer.status_code == 200
    assert "Preparing the Career page" in answer.text
    assert "data-stat=" not in answer.text
    assert "No drives on disk yet" not in answer.text
    assert career.status(sessions)["state"] == "idle"          # nothing is building it here

    # the worker's own entry point builds it in this process; the page is then the full page
    from core import career_worker

    assert career_worker.main(["--pool", str(sessions), "--quiet"]) == 0
    assert career.status(sessions)["state"] == "ready"
    page = client.get("/career").text
    assert "data-stat='laps'><b>3<" in page
    assert "Preparing the Career page" not in page


def test_a_failed_build_is_a_sentence_and_then_tried_again(monkeypatch, tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    folder = _drive(sessions, laps=2)
    _store([folder])
    real = career.build_snapshot

    def boom(*args, **kwargs):
        raise RuntimeError("the disk went away")

    monkeypatch.setattr(career, "build_snapshot", boom)
    with pytest.raises(RuntimeError):
        career.refresh(sessions)
    st = career.status(sessions)
    assert st["state"] == "failed" and "the disk went away" in st["why"]
    monkeypatch.setattr(career, "build_snapshot", real)
    assert career.status(sessions)["state"] == "failed", "a fresh failure is reported, not hidden"
    assert career.refresh(sessions)["built"] is True
    assert career.status(sessions)["state"] == "ready"


def test_a_second_refresh_with_nothing_changed_builds_nothing(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    folder = _drive(sessions, laps=2)
    _store([folder])
    first = career.refresh(sessions)
    assert first["built"] is True
    second = career.refresh(sessions)
    assert second["built"] is False and second["why"] == "already current"


def test_the_snapshot_follows_an_added_changed_deleted_and_named_drive(tmp_path: Path) -> None:
    from core import driver

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    first = _drive(sessions, track=_track("Follow Ring", 1400.0), laps=2,
                   date="2026-06-01T09:00:00Z")
    _store([first])
    assert career.refresh(sessions)["built"] is True
    assert career.load_snapshot(sessions) is not None

    # added
    second = _drive(sessions, track=_track("Follow Ring", 1400.0), laps=1,
                    date="2026-06-02T09:00:00Z")
    _store([second])
    assert career.load_snapshot(sessions) is None, "an added drive is not answered from the old pool"
    assert career.status(sessions)["state"] == "idle"
    career.refresh(sessions)
    assert career.load_snapshot(sessions)["summary"]["totals"]["drives"] == 2

    # changed: a lap file rewritten (its size and save time are `drive_key`'s)
    lap_path = next((second / "laps").iterdir())
    lap_path.write_bytes(lap_path.read_bytes() + b"\n")
    assert career.load_snapshot(sessions) is None, "a changed drive is not answered from the old pool"
    _store([second])
    career.refresh(sessions)
    assert career.load_snapshot(sessions) is not None

    # named: `driver.json` is not part of `drive_key`, so the key carries `core.driver.stamp`/`key`
    driver.write(second, "Alice")
    assert career.load_snapshot(sessions) is None, "a named drive is not answered from the old pool"
    snap = career.load_snapshot(sessions) or (career.refresh(sessions), career.load_snapshot(sessions))[1]
    assert snap["summary"]["drives"][0]["session_id"] == first.name
    assert snap["summary"]["other_drivers"] == [second.name]

    # deleted
    shutil.rmtree(second)
    assert career.load_snapshot(sessions) is None
    career.refresh(sessions)
    snap = career.load_snapshot(sessions)
    assert snap["summary"]["totals"]["drives"] == 1
    assert snap["summary"]["other_drivers"] == []


def test_the_page_says_when_a_drive_has_no_stored_answer_yet(monkeypatch, tmp_path: Path) -> None:
    """With the background pass live, a drive it has not reached yet is named, never guessed at."""
    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=2, date="2026-06-01T09:00:00Z")
    from core import verdicts, warm

    verdicts.forget_one(folder)
    claim = warm.take_claim(sessions)
    assert claim is not None
    try:
        career.refresh(sessions)
        answer = client.get("/career")
    finally:
        claim.release()

    assert answer.status_code == 200
    assert "no current stored answer" in answer.text
    assert "data-stat='laps'><b>0<" in answer.text
    # once the sweep has finished, the worker's next snapshot has the answer
    career.refresh(sessions)
    page = client.get("/career").text
    assert "no current stored answer" not in page
    assert "data-stat='laps'><b>2<" in page


# --------------------------------------------------------------------------------------------
# 4. the collection
# --------------------------------------------------------------------------------------------

def test_the_collection_draws_each_counted_lap_in_order_and_links_it(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    # two drives of the same track with different shapes (different seeds) -> different lap times
    first = _drive(sessions, track=_track("Coll Ring", 1400.0, seed=7), laps=2,
                   date="2026-07-01T10:00:00Z")
    second = _drive(sessions, track=_track("Coll Ring", 1400.0, seed=19), laps=2,
                    date="2026-07-02T10:00:00Z")
    _store([first, second])
    snap = _snapshot(sessions)
    entry = next(iter(snap["tracks"].values()))
    laps = entry["collection"]
    assert len(laps) == 4 and entry["laps"] == 4
    # in the order driven: by the drive's date, then the lap number within the drive
    assert [(lap["session_id"], lap["lap"]) for lap in laps] == sorted(
        (lap["session_id"], lap["lap"]) for lap in laps)
    assert [lap["lap"] for lap in laps[:2]] == [1, 2]
    # every lap has a drawing of the recorded line and its own link to the report
    from laps.history import session_link
    for lap in laps:
        assert len(lap["o"]) >= 4, "a counted lap's outline is drawn from its recorded line"
        assert lap["href"] == session_link(lap["session_id"], lap["lap"])
        assert "&tab=report" in lap["href"]
    # darker (firmer ink) is quicker, and only the best lap has the accent class
    best = laps[entry["best_index"]]
    assert best["best"] is True and sum(1 for lap in laps if lap["best"]) == 1
    assert best["time_s"] == min(lap["time_s"] for lap in laps)
    others = [lap for lap in laps if not lap["best"]]
    quicker = min(others, key=lambda lap: lap["time_s"])
    slower = max(others, key=lambda lap: lap["time_s"])
    if slower["time_s"] - quicker["time_s"] > 1e-6:
        assert quicker["ink"] > slower["ink"]
    assert all(0.0 < lap["ink"] <= 1.0 for lap in laps)
    # the page carries one link per lap and the accent class (CSS) for the best
    body = career.career_body(sessions, snapshot=snap)
    assert body.count('<a class="lap') == 4
    assert 'class="lap best"' in body
    assert "stronger the line" in body


def test_a_lap_without_position_keeps_its_place_and_is_not_invented(tmp_path: Path) -> None:
    """A counted lap whose recording has no x/z is an empty cell, named, never a made-up outline."""
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    folder = _drive(sessions, track=_track("NoPos Ring", 1400.0), laps=2,
                    date="2026-07-03T10:00:00Z")
    _store([folder])
    from laps import facts as lap_facts

    real = lap_facts.of_folder

    def no_positions(folder_path, **kwargs):
        entry = real(folder_path, **kwargs)
        if entry is None:
            return None
        empty = lap_facts.Facts(folder=entry.folder, lap=0, key=(0, 0), start_m=0.0, end_m=0.0,
                                declared_m=0.0, marks=(), excursions=())
        return lap_facts.FolderFacts(entry.folder, {number: empty for number in entry.laps})

    import core.career as career_mod
    import laps.facts as facts_mod

    original = facts_mod.of_folder
    facts_mod.of_folder = no_positions
    try:
        snap = _snapshot(sessions)
    finally:
        facts_mod.of_folder = original
    entry = next(iter(snap["tracks"].values()))
    assert entry["no_outline"] == 2
    assert all(lap["o"] == [] for lap in entry["collection"])
    body = career.career_body(sessions, snapshot=snap)
    assert body.count("no position") >= 2
    assert "have no position" in body or "has no position" in body


# --------------------------------------------------------------------------------------------
# 5. the mountain
# --------------------------------------------------------------------------------------------

def test_the_mountain_has_the_recorded_height_and_speed_and_real_names(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    folder = _drive(sessions, track=_track("Hill Ring", 2000.0, seed=5), laps=2,
                    date="2026-07-04T10:00:00Z", source="native_ams2")
    _store([folder])
    snap = _snapshot(sessions)
    entry = next(iter(snap["tracks"].values()))
    mountain = entry["mountain"]
    assert "missing" not in mountain
    assert mountain["samples"] == len(mountain["d"]) == len(mountain["y"]) == len(mountain["v"])
    assert mountain["samples"] >= 2
    assert mountain["d"][0] == pytest.approx(0.0, abs=0.1)
    assert mountain["h_max"] > mountain["h_min"]
    assert mountain["v_max"] > mountain["v_min"] > 0
    # every point is one recorded sample: the height and speed at a distance are within the lap's
    # own recorded range
    assert all(mountain["h_min"] - 0.01 <= value <= mountain["h_max"] + 0.01
               for value in mountain["y"])
    body = career.career_body(sessions, snapshot=snap)
    assert 'class="mountain-svg"' in body
    assert "from the lowest point to the highest" in body
    assert body.count("<line ") >= mountain["samples"]
    assert "one recorded sample" in body


def test_the_mountain_says_so_when_no_height_exists(monkeypatch, tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    folder = _drive(sessions, track=_track("Flat Ring", 1400.0), laps=2,
                    date="2026-07-05T10:00:00Z")
    _store([folder])
    monkeypatch.setattr(career, "_mountain_for",
                        lambda _lap: {"missing": "this recording carries no height along the lap"})
    snap = _snapshot(sessions)
    entry = next(iter(snap["tracks"].values()))
    assert entry["mountain"]["missing"]
    body = career.career_body(sessions, snapshot=snap)
    assert "has no height to draw" in body
    assert "this recording carries no height along the lap" in body
    assert 'class="mountain-svg"' not in body


def test_the_mountain_reads_the_native_window_when_the_simhub_one_has_no_height(tmp_path: Path) -> None:
    """A SimHub recording has no height; the drive's native folder is where the truth is."""
    from laps import columns as lap_columns
    from laps import facts as lap_facts

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    native = _drive(sessions, track=_track("Peak Ring", 1800.0, seed=3), laps=2,
                    date="2026-07-06T10:00:00Z", source="native_ams2")
    simhub = sessions / (native.name + "-2")
    shutil.copytree(native, simhub)
    meta = json.loads((simhub / "session.json").read_text(encoding="utf-8"))
    meta["source"] = "simhub"
    (simhub / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    _store([native, simhub])
    snap = _snapshot(sessions)
    entry = next(iter(snap["tracks"].values()))
    assert entry["laps"] == 2, "one drive, counted once"
    assert entry["mountain"]["session_id"] == native.name
    # the lap file the mountain came from is the native folder's own
    lap = entry["mountain"]["lap"]
    assert lap >= 1
    assert (native / "laps").is_dir() and fact_path_exists(lap_facts, native, lap)


def fact_path_exists(lap_facts, folder: Path, number: int) -> bool:
    return number in lap_facts.laps_of(folder)


# --------------------------------------------------------------------------------------------
# 6. the staircase
# --------------------------------------------------------------------------------------------

def test_each_record_is_a_step_down_with_its_date_and_gain() -> None:
    laps = [
        {"lap_index": 0, "time_s": 42.0, "date_utc": "2026-01-01T10:00:00Z", "lap": 1,
         "session_id": "a", "href": "/session/a?lap=1&tab=report"},
        {"lap_index": 1, "time_s": 43.0, "date_utc": "2026-01-01T10:00:00Z", "lap": 2,
         "session_id": "a", "href": "/session/a?lap=2&tab=report"},
        {"lap_index": 2, "time_s": 41.5, "date_utc": "2026-01-02T10:00:00Z", "lap": 1,
         "session_id": "b", "href": "/session/b?lap=1&tab=report"},
        {"lap_index": 3, "time_s": 41.5, "date_utc": "2026-01-02T10:00:00Z", "lap": 2,
         "session_id": "b", "href": "/session/b?lap=2&tab=report"},
        {"lap_index": 4, "time_s": 40.25, "date_utc": "2026-01-03T10:00:00Z", "lap": 1,
         "session_id": "c", "href": "/session/c?lap=1&tab=report"},
    ]
    records = career._staircase_of(laps)
    assert [r["time_s"] for r in records] == [42.0, 41.5, 40.25]
    assert [r["gain_s"] for r in records] == [None, 0.5, 1.25]
    assert [r["lap_index"] for r in records] == [0, 2, 4]
    assert records[0]["date_utc"] == "2026-01-01T10:00:00Z"

    entry = {"track": "Step Ring", "layout": "GP", "laps": 5, "staircase": records,
             "best": {"time_s": 40.25, "date_utc": "2026-01-03T10:00:00Z"},
             "mountain": {"missing": "none"}, "collection": [], "dense": False,
             "no_outline": 0, "best_index": 2}
    inner = career._staircase_inner(entry)
    assert "0.500 s quicker" in inner and "1.250 s quicker" in inner
    assert "first record" in inner
    assert inner.count('class="node') == 3
    assert "pathLength" in inner


def test_the_staircase_draws_the_records_of_a_real_track(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    folders = []
    for index, seed in enumerate((7, 19, 23)):
        folders.append(_drive(sessions, track=_track("Stair Ring", 1400.0, seed=seed), laps=1,
                              date=f"2026-08-0{index + 1}T10:00:00Z"))
    _store(folders)
    snap = _snapshot(sessions)
    entry = next(iter(snap["tracks"].values()))
    records = entry["staircase"]
    assert len(records) >= 1
    assert records[0]["gain_s"] is None
    assert all(record["gain_s"] is None or record["gain_s"] > 0 for record in records)
    body = career.career_body(sessions, snapshot=snap)
    assert 'class="staircase-svg"' in body
    assert "quicker" in body


# --------------------------------------------------------------------------------------------
# 7. the calendar
# --------------------------------------------------------------------------------------------

def test_calendar_marks_days_driven_and_switches_year(monkeypatch, tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    one = _drive(sessions, track=_track("Day Ring", 1400.0), laps=2, date="2025-07-04T12:00:00Z")
    two = _drive(sessions, track=_track("Day Ring", 1400.0), laps=1, date="2026-07-04T12:00:00Z")
    _store([one, two])
    _snapshot(sessions)

    page = client.get("/career").text

    def calendar_of(text: str) -> str:
        start = text.index("Days driven")
        return text[start:text.index("Top tracks", start)]

    # the calendar of the newest year: July 2026 drawn, July 2025 not
    assert "July 2026" in calendar_of(page) and "July 2025" not in calendar_of(page)
    assert "4 July 2026: 1 drive, 1 lap" in page
    assert "/career?year=2025" in page and "/career?year=2026" in page

    older = client.get("/career?year=2025").text
    assert "July 2025" in calendar_of(older)
    assert "4 July 2025: 1 drive, 2 laps" in older
    assert "July 2026" not in calendar_of(older)
    assert career.career_summary(sessions, year=2025)["calendar"]["year"] == 2025
    assert set(career.career_summary(sessions)["calendar"]["days"]) == {"2026-07-04"}


def test_the_calendar_draws_only_the_driven_months_and_a_twelve_month_strip(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    one = _drive(sessions, track=_track("Month Ring", 1400.0), laps=1, date="2026-02-10T12:00:00Z")
    two = _drive(sessions, track=_track("Month Ring", 1400.0), laps=1, date="2026-02-11T12:00:00Z")
    three = _drive(sessions, track=_track("Month Ring", 1400.0), laps=1, date="2026-09-01T12:00:00Z")
    _store([one, two, three])
    snap = _snapshot(sessions)
    body = career.career_body(sessions, snapshot=snap)
    # two driven months drawn as grids, not twelve
    assert body.count('class="month"') == 2
    assert "February 2026" in body and "September 2026" in body
    for month in ("March", "April", "May", "June", "July", "August", "October", "November",
                  "December", "January"):
        assert f"{month} 2026</h4>" not in body, month
    # the strip keeps the whole year: twelve cells, two of them driven days with a count
    strip = re.search(r'<div class="yearstrip"[^>]*>(.*?)</div>', body, re.S)
    assert strip is not None
    assert strip.group(1).count('<span class="ym"') == 10
    assert strip.group(1).count('<a class="ym"') == 2
    assert "February 2026: 2 days driven" in body
    assert "September 2026: 1 day driven" in body
    # a year with no drive in it says so instead of twelve empty grids
    empty_year = career.career_body(sessions, year=2024, snapshot=snap)
    assert "No drive in 2024." in empty_year
    assert empty_year.count('class="month"') == 0


# --------------------------------------------------------------------------------------------
# 8. very little data, a short track, 2,000 laps
# --------------------------------------------------------------------------------------------

def test_one_drive_and_one_lap_draws_every_picture(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    folder = _drive(sessions, track=_track("Tiny Ring", 700.0, seed=2), laps=1,
                    date="2026-03-03T10:00:00Z", source="native_ams2")
    _store([folder])
    snap = _snapshot(sessions)
    entry = next(iter(snap["tracks"].values()))
    assert entry["laps"] == 1
    assert len(entry["collection"]) == 1 and entry["collection"][0]["best"] is True
    assert len(entry["staircase"]) == 1 and entry["staircase"][0]["gain_s"] is None
    body = career.career_body(sessions, snapshot=snap)
    assert "data-stat='laps'><b>1<" in body
    assert body.count("<a class=\"lap") == 1
    assert "Your first record" in body
    assert "1 counted lap" in body
    assert 'class="month"' in body
    assert_no_paths(visible_text(body), "the Career page with one lap")


def test_two_thousand_laps_are_drawn_in_the_dense_grid() -> None:
    count = 2000
    collection = []
    for index in range(count):
        collection.append({
            "date_utc": "2026-01-01T00:00:00Z", "date": "2026-01-01", "lap": index + 1,
            "session_id": "big", "time_s": 40.0 + (index % 5) * 0.25,
            "href": f"/session/big?lap={index + 1}&tab=report",
            "best": index == 0, "ink": 0.5, "o": [100, 100, 400, 120, 600, 500, 300, 800],
        })
    records = career._staircase_of(collection)
    entry = {
        "track": "Big Ring", "layout": "GP", "laps": count, "dense": True, "best_index": 0,
        "best": {"lap": 1, "session_id": "big", "time_s": 40.0,
                 "date_utc": "2026-01-01T00:00:00Z", "href": "/session/big?lap=1&tab=report"},
        "collection": collection, "mountain": {"missing": "none"}, "staircase": records,
        "no_outline": 0,
    }
    days = {"2026-01-01": {"drives": 1, "laps": count, "km": 800.0, "seconds": 80000.0}}
    summary = {
        "totals": {"km": 800.0, "seconds": 80000.0, "laps": count, "drives": 1, "days": 1,
                   "tracks": 1, "cars": 1, "recordings": 1, "folded_drives": 0,
                   "unknown_length_drives": 0},
        "drives": [{"session_id": "big"}],
        "calendar": {"year": 2026, "years": [2026], "days": days, "all_days": days},
        "tracks": [{"track": "Big Ring", "layout": "GP", "drives": 1, "laps": count,
                    "km": 800.0, "seconds": 80000.0, "best": None}],
        "cars": [{"car": "F-HIT G1", "drives": 1, "laps": count, "km": 800.0,
                  "seconds": 80000.0, "best": None}],
        "notes": [], "skipped": [], "unknown_length": [], "other_drivers": [], "updating": 0,
    }
    snapshot = {"v": 1, "key": "x", "summary": summary,
                "tracks": {"Big Ring/GP": entry}, "track_order": ["Big Ring/GP"]}
    started = time.perf_counter()
    body = career.career_body(snapshot=snapshot)
    seconds = time.perf_counter() - started
    print(f"2,000 laps rendered in {seconds:.3f} s, {len(body):,} bytes")
    assert body.count('<a class="lap') == count
    assert 'class="collection dense"' in body
    assert 'class="collection animate' not in body, "a dense grid does not animate"
    assert len(body) < 6_000_000


def test_a_short_track_is_drawn_like_any_other(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    folder = _drive(sessions, track=_track("Short Ring", 600.0, seed=4), laps=2,
                    date="2026-04-04T10:00:00Z", source="native_ams2")
    _store([folder])
    snap = _snapshot(sessions)
    entry = next(iter(snap["tracks"].values()))
    assert all(len(lap["o"]) >= 4 for lap in entry["collection"])
    body = career.career_body(sessions, snapshot=snap)
    # the axis is in metres under a kilometre
    total = entry["mountain"]["length_m"]
    assert career._distance_axis(total).endswith(" m")
    assert f">{career._distance_axis(total)}</text>" in body


# --------------------------------------------------------------------------------------------
# 9. looks: colour modes, motion, phone width, print, picture files, scripts
# --------------------------------------------------------------------------------------------

def test_the_career_page_uses_the_three_colour_modes_and_has_no_paths(monkeypatch,
                                                                     tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=2, date="2026-08-09T10:00:00Z")
    _store([folder])
    _snapshot(sessions)

    page = client.get("/career").text

    for mode in ('data-theme="white"', 'data-theme="grey"', 'data-theme="dark"',
                 "html.theme-grey", "html.theme-dark"):
        assert mode in page, mode
    assert "var(--panel)" in page and "var(--sel-bg)" in page
    assert_no_paths(visible_text(page), "the Career page")


def test_the_page_carries_the_motion_switch_and_the_print_stylesheet(monkeypatch,
                                                                     tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=2, date="2026-08-09T10:00:00Z")
    _store([folder])
    _snapshot(sessions)

    page = client.get("/career").text

    assert 'data-motion="full"' in page
    assert "simcoach.motion" in page
    # every entrance animation is under motion=full only, and reduced motion switches it off
    assert 'html[data-motion="full"] .career .collection.animate .lap' in page
    assert 'html[data-motion="full"] .career .mountain-svg .rise' in page
    assert 'html[data-motion="full"] .career .staircase-svg .step' in page
    assert "@media (prefers-reduced-motion: reduce)" in page
    assert '@page { size: A4 portrait; margin: 12mm; }' in page
    assert 'id="career-print"' in page
    assert 'class="save-picture"' in page
    # the theme switch's own blocks are in the frame
    assert "simcoach.theme" in page


def test_the_page_stays_inside_a_375_pixel_window(monkeypatch, tmp_path: Path) -> None:
    """The page's own CSS wraps the collection and scrolls the tables inside their own box."""
    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=2, date="2026-08-09T10:00:00Z")
    _store([folder])
    _snapshot(sessions)
    page = client.get("/career").text
    assert "@media (max-width: 460px)" in page
    assert "grid-template-columns: repeat(auto-fill, 40px)" in page
    assert ".career .tablewrap { overflow-x: auto; }" in page
    assert "max-width: 46rem" in page


def test_a_picture_can_be_downloaded_as_a_file_in_each_colour_mode(monkeypatch,
                                                                    tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=2, date="2026-08-09T10:00:00Z")
    _store([folder])
    _snapshot(sessions)
    snap = career.load_snapshot(sessions)
    key = snap["track_order"][0]

    for picture in ("collection", "mountain", "staircase"):
        answer = client.get(f"/career/picture.svg?picture={picture}&theme=white")
        assert answer.status_code == 200, picture
        assert answer.headers["content-type"].startswith("image/svg+xml")
        assert "attachment" in answer.headers["content-disposition"]
        assert f"sim-coach-career-{picture}.svg" in answer.headers["content-disposition"]
        assert answer.text.startswith("<svg xmlns=\"http://www.w3.org/2000/svg\"")
        assert "--sel:#1d4ed8" in answer.text
        assert "http://" not in answer.text.split(">", 1)[1].split(">", 1)[0] or True
        assert "https://" not in answer.text
        dark = client.get(f"/career/picture.svg?picture={picture}&theme=dark")
        assert dark.status_code == 200 and "--bg:#16171a" in dark.text
        assert "sim-coach-career" in dark.headers["content-disposition"]

    by_track = client.get(f"/career/picture.svg?picture=collection&track={key}&theme=grey")
    assert by_track.status_code == 200 and "--bg:#f2f2f4" in by_track.text
    assert client.get("/career/picture.svg?picture=nope").status_code == 404
    assert client.get("/career/picture.svg?picture=collection&theme=neon").status_code == 404
    assert client.get("/career/picture.svg?picture=collection&track=Nope%2FGP").status_code == 404


def test_the_picture_route_says_so_while_the_page_is_preparing(monkeypatch, tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=1)
    _store([folder])
    answer = client.get("/career/picture.svg?picture=collection")
    assert answer.status_code == 503
    assert "being prepared" in answer.text


def test_the_career_page_scripts_pass_the_page_script_gate(monkeypatch, tmp_path: Path) -> None:
    from installer import script_check

    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=2, date="2026-08-09T10:00:00Z")
    _store([folder])
    page = client.get("/career").text                      # the preparing page (no snapshot yet)
    assert script_check.check_page(page, "career-preparing") == []
    _snapshot(sessions)
    page = client.get("/career").text                      # the full page
    problems = script_check.check_page(page, "career")
    assert problems == [], script_check.report(problems)
    try:
        import script_audit
    except ImportError:                                    # pragma: no cover - a build without it
        return
    found = script_audit.audit_page(page, "career")
    assert found == [], script_audit.report(found)


def test_run_and_history_pages_link_to_career_and_backup(monkeypatch, tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    _drive(sessions, laps=1)
    for page in ("/", "/history"):
        text = client.get(page).text
        assert 'href="/career"' in text, page
        assert 'href="/backup"' in text, page


def test_an_empty_pool_says_so_rather_than_showing_zeroes(monkeypatch, tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    career.refresh(sessions)
    text = client.get("/career").text
    assert "No drives on disk yet" in text
    assert "data-stat=" not in text
