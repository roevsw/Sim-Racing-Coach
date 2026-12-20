"""The Career page: distance, time, laps, days, calendar, top tracks and cars.

What is pinned here:

* every number comes from the stored facts through the app's own rules — counted laps are
  `laps.pb.qualifying` (whole, valid timed laps; out-laps, in-laps, `link` roads and invalid laps
  are left out), the distance of a counted lap is `core.session.lap_length_m` (so `lap_length_m`
  wins over `track_length_m` where a drive has one), and the best lap is `laps.pb.personal_bests`;
* a drive recorded through two windows (one native and one SimHub recording of the same laps) is
  one drive in the totals, the calendar and the top tables, and the page says which folders were
  folded; two native windows of the same car and track stay two drives;
* the page reads stored answers only (`stored_only`) — it classifies no folder, measures no lap and
  builds no report — and says how many drives have no stored answer yet;
* the calendar highlights the days driven, the year switches with `?year=`, and the page carries the
  app's three colour modes through CSS variables and no filesystem path in its text.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import career, serve
from core.contract import session_folder_name
from core.session import summary
from ingest.synthetic import SyntheticTrack, write_session

HERE = Path(__file__).resolve().parent
import sys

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
# 3. stored facts only, and the page
# --------------------------------------------------------------------------------------------


def test_the_page_reads_stored_answers_and_measures_nothing(monkeypatch, tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=3)
    _store([folder])

    from core import session as session_mod
    from analysis import report as report_mod
    from laps import facts as lap_facts

    counted = {"classify": 0, "measure": 0, "report": 0}
    real_classify = session_mod._compute_reader_answer
    real_measure = lap_facts.measure
    real_report = report_mod.build_report

    def classify(*args, **kwargs):
        counted["classify"] += 1
        return real_classify(*args, **kwargs)

    def measure(*args, **kwargs):
        counted["measure"] += 1
        return real_measure(*args, **kwargs)

    def report(*args, **kwargs):
        counted["report"] += 1
        return real_report(*args, **kwargs)

    monkeypatch.setattr(session_mod, "_compute_reader_answer", classify)
    monkeypatch.setattr(lap_facts, "measure", measure)
    monkeypatch.setattr(report_mod, "build_report", report)

    answer = client.get("/career")

    assert answer.status_code == 200
    assert counted == {"classify": 0, "measure": 0, "report": 0}, counted
    text = answer.text
    assert "data-stat='laps'><b>3<" in text
    assert "data-stat='km'><b>4.2 km<" in text
    assert "data-stat='days'><b>1<" in text
    assert "February 2026" in text or "January 2026" in text
    assert "Top tracks" in text and "Top cars" in text
    assert "Test Ring" in text and "F-HIT G1" in text


def test_the_page_says_when_a_drive_has_no_stored_answer_yet(monkeypatch, tmp_path: Path) -> None:
    """With the background pass live, a drive it has not reached yet is named, never guessed at."""
    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=2, date="2026-06-01T09:00:00Z")
    from core import verdicts, warm

    verdicts.forget_one(folder)
    claim = warm.take_claim(sessions)
    assert claim is not None
    try:
        answer = client.get("/career")
    finally:
        claim.release()

    assert answer.status_code == 200
    assert "no current stored answer" in answer.text
    assert "data-stat='laps'><b>0<" in answer.text


def test_calendar_marks_days_driven_and_switches_year(monkeypatch, tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    one = _drive(sessions, track=_track("Day Ring", 1400.0), laps=2, date="2025-07-04T12:00:00Z")
    two = _drive(sessions, track=_track("Day Ring", 1400.0), laps=1, date="2026-07-04T12:00:00Z")
    _store([one, two])

    page = client.get("/career").text

    assert "July 2026" in page and "July 2025" not in page
    assert "4 July 2026: 1 drive, 1 lap" in page
    assert "/career?year=2025" in page and "/career?year=2026" in page

    older = client.get("/career?year=2025").text
    assert "July 2025" in older
    assert "4 July 2025: 1 drive, 2 laps" in older
    assert career.career_summary(sessions, year=2025)["calendar"]["year"] == 2025
    assert set(career.career_summary(sessions)["calendar"]["days"]) == {"2026-07-04"}


def test_run_and_history_pages_link_to_career_and_backup(monkeypatch, tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    _drive(sessions, laps=1)
    for page in ("/", "/history"):
        text = client.get(page).text
        assert 'href="/career"' in text, page
        assert 'href="/backup"' in text, page


def test_the_career_page_uses_the_three_colour_modes_and_has_no_paths(monkeypatch,
                                                                     tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=2, date="2026-08-09T10:00:00Z")
    _store([folder])

    page = client.get("/career").text

    for mode in ('data-theme="white"', 'data-theme="grey"', 'data-theme="dark"',
                 "html.theme-grey", "html.theme-dark"):
        assert mode in page, mode
    assert "var(--panel)" in page and "var(--sel-bg)" in page
    assert_no_paths(visible_text(page), "the Career page")


def test_an_empty_pool_says_so_rather_than_showing_zeroes(monkeypatch, tmp_path: Path) -> None:
    client, _sessions = _client(monkeypatch, tmp_path)
    text = client.get("/career").text
    assert "No drives on disk yet" in text
    assert "data-stat=" not in text
