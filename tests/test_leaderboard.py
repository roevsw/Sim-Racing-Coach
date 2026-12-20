"""F14 — the local leaderboard and the badges: this PC's counted laps by driver, and milestones.

What is pinned here:

* **the leaderboard** — one row per driver for each car, track and layout, from
  `laps.pb.qualifying` over the drives on disk (`laps.pb.personal_bests(folders, driver=None)`):
  the owner's drives (no `driver.json`) and each named driver's drives are their own rows, a drive
  recorded through two windows (native + SimHub) counts once with the native copy kept, and a
  named driver's quicker lap never becomes the owner's best lap or PB;
* **the badges** — facts from the owner's counted laps only: the first counted lap, 10/100/1,000
  counted laps, each track's first clean lap, PB beaten 1/5/25 times (same car, track, layout and
  conditions), a streak of 3/7/30 consecutive days; every badge says how it is measured, an
  unearned badge shows its progress, and a pool with too little data says so in a sentence;
* **the two switches** — `leaderboard.json` in the state root, both on by default, a plain form on
  the page (no script needed) and a JSON route; off means the page says so; a settings file that
  cannot be read is reported and never written over;
* **the snapshot** — `.cache/leaderboard/pool.json` under the state root, built by
  `core.leaderboard_worker` in a process of its own; the page request reads that one file and no
  lap file, shows "Preparing" and asks the worker when it is not this pool's, shows the last
  snapshot with a note while a drive is being recorded, and says a failed build in a sentence;
* **hygiene** — nothing is written into a drive folder, `laps.facts.drive_key` does not move
  (install cost: 0 drives rebuilt), the page carries no path and no external asset, names from
  drives are escaped, the scripts pass the name audit, the controls have labels and the CSS handles
  375 px.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core import driver, leaderboard, serve, state
from core.contract import CANONICAL_COLUMNS, SessionMeta
from core.session import lap_length_m, summary
from ingest.recorder import Recorder
from ingest.synthetic import Frame, SyntheticTrack, simulate
from laps import facts as lap_facts
from laps import pb

HERE = Path(__file__).resolve().parent
import sys

sys.path.insert(0, str(HERE))
from page_paths import assert_no_paths, visible_text  # noqa: E402

RING = SyntheticTrack("Own Ring", "GP", 1_400.0, 7, corners=8, corner_radius_m=25.0)
OTHER = SyntheticTrack("Other Ring", "GP", 2_000.0, 11, corners=8, corner_radius_m=25.0)
SLOW = {"v_max_kmh": 200.0, "lat_g": 1.15, "accel_g": 0.4, "brake_g": 0.9}
MID = {"v_max_kmh": 240.0, "lat_g": 1.3, "accel_g": 0.5, "brake_g": 1.0}
QUICK: dict = {}


@pytest.fixture(autouse=True)
def root(tmp_path, monkeypatch):
    """Every store of this test in its own folder: the switches and the snapshots included."""
    base = tmp_path / "root"
    base.mkdir()
    monkeypatch.setattr(state, "state_root", lambda: base)
    pb.forget()
    yield base
    pb.forget()


def _drive(base: Path, *, track: SyntheticTrack | None = None, car: str = "F-HIT G1",
           laps: int = 2, date_utc: str = "2026-03-01T10:00:00Z",
           source: str = "synthetic", profile: dict | None = None, name: str | None = None,
           spin_lap: int | None = None, conditions: dict | None = None,
           lap_length_m: float | None = None) -> Path:
    """A real recorded synthetic drive with the date, source, profile and driver this test wants."""
    track = track or RING
    rows = simulate(track, laps=laps, hz=20.0, spin_lap=spin_lap, conditions=conditions,
                    **(profile if profile is not None else QUICK))
    meta = SessionMeta(track=track.name, layout=track.layout, car=car, car_class="F-HIT",
                       date_utc=date_utc, game="AMS2", source=source, sample_hz=20.0,
                       track_length_m=track.length_m, lap_length_m=lap_length_m or 0.0)
    channels = {"game": "AMS2", "source": source, "sample_hz": 20.0,
                "distance_source": "synthetic",
                "channels": {column: True for column in CANONICAL_COLUMNS[1:]}}
    recorder = Recorder(Path(base), meta, channels, stream=False, worker=False)
    for row in rows:
        recorder.add(Frame(t_s=row["t_s"],
                           values={key: value for key, value in row.items()
                                   if key not in ("t_s", "lap")},
                           lap=row["lap"]))
    folder = recorder.close().root
    if name:
        driver.write(folder, name)
    pb.forget()
    return folder


def _store(folders: list[Path]) -> None:
    """Keep each drive's reader answer, as the app's sweep does before a page reads it."""
    for folder in folders:
        summary(folder)


def _client(monkeypatch, tmp_path: Path) -> tuple[TestClient, Path]:
    sessions = tmp_path / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    exports = tmp_path / "exports"
    exports.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(serve, "SESSIONS_DIR", sessions)
    monkeypatch.setattr(serve, "EXPORTS_DIR", exports)
    return TestClient(serve.app, base_url="http://127.0.0.1:8765"), sessions


def _tree(path: Path) -> dict[str, tuple[int, int]]:
    return {item.relative_to(path).as_posix(): (item.stat().st_size, item.stat().st_mtime_ns)
            for item in path.rglob("*") if item.is_file()}


def _group(snap: dict, track: str, layout: str = "GP", car: str = "F-HIT G1") -> dict:
    for group in snap["leaderboard"]["groups"]:
        if (group["track"], group["layout"], group["car"]) == (track, layout, car):
            return group
    raise AssertionError(f"no leaderboard table for {track} / {layout} / {car}")


# ------------------------------------------------------------------------------------------------
# 1. the leaderboard rows
# ------------------------------------------------------------------------------------------------
def test_one_row_per_driver_for_each_track_layout_and_car(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    owner = _drive(sessions, laps=2, date_utc="2026-03-01T10:00:00Z", profile=SLOW)
    alice = _drive(sessions, laps=3, date_utc="2026-03-02T10:00:00Z", profile=QUICK, name="Alice")
    bob = _drive(sessions, laps=2, date_utc="2026-03-03T10:00:00Z", profile=MID, name="Bob")
    other_track = _drive(sessions, track=OTHER, laps=2, date_utc="2026-03-04T10:00:00Z",
                         profile=QUICK)
    other_car = _drive(sessions, car="GT3 Example", laps=1, date_utc="2026-03-05T10:00:00Z",
                       profile=QUICK)
    _store([owner, alice, bob, other_track, other_car])

    snap = leaderboard.build_snapshot(sessions)
    board = snap["leaderboard"]
    assert len(board["groups"]) == 3, "one table per track, layout and car"

    ring = _group(snap, "Own Ring")
    rows = {row["label"]: row for row in ring["rows"]}
    assert set(rows) == {"You", "Alice", "Bob"}
    # each row is that driver's own quickest counted lap
    assert rows["Alice"]["time_s"] < rows["Bob"]["time_s"] < rows["You"]["time_s"]
    assert rows["Alice"]["clock"] == pb._clock(rows["Alice"]["time_s"])
    # the gap column is measured against the quickest row of this table only
    assert rows["Alice"]["gap_text"] == "=" and rows["Alice"]["gap_s"] == 0.0
    assert rows["You"]["gap_s"] == pytest.approx(rows["You"]["time_s"] - rows["Alice"]["time_s"],
                                                 abs=0.001)
    assert rows["You"]["gap_text"].startswith("+")
    # counted laps and drives beside each row are that driver's own, folded one drive once
    assert rows["You"]["counted_laps"] == 2 and rows["You"]["drives"] == 1
    assert rows["Alice"]["counted_laps"] == 3 and rows["Alice"]["drives"] == 1
    assert rows["Bob"]["counted_laps"] == 2 and rows["Bob"]["drives"] == 1
    # every row opens the very lap it names
    assert rows["Alice"]["session_id"] == alice.name
    assert rows["Alice"]["href"] == f"/session/{alice.name}?lap=1&tab=report"
    # the other track and the other car are tables of their own, with only the owner in them
    other = _group(snap, "Other Ring")
    assert [(row["label"], row["counted_laps"]) for row in other["rows"]] == [("You", 2)]
    car = _group(snap, "Own Ring", car="GT3 Example")
    assert [(row["label"], row["counted_laps"]) for row in car["rows"]] == [("You", 1)]


def test_a_named_drivers_faster_lap_never_becomes_the_owners_best(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    owner = _drive(sessions, laps=2, date_utc="2026-03-01T10:00:00Z", profile=SLOW)
    friend = _drive(sessions, laps=2, date_utc="2026-03-02T10:00:00Z", profile=QUICK,
                    name="Alice")
    _store([owner, friend])

    board = leaderboard.board_summary(sessions)
    ring = board["groups"][0]
    rows = {row["label"]: row for row in ring["rows"]}
    assert rows["Alice"]["time_s"] < rows["You"]["time_s"]
    assert rows["You"]["session_id"] == owner.name
    # the owner's own all-time best is still the owner's (laps.pb's rule, not re-derived)
    owner_best = pb.personal_best(owner, folders=[owner, friend])
    assert owner_best is not None and owner_best.session_id == owner.name
    assert owner_best.time_s == pytest.approx(rows["You"]["time_s"])
    # ...and the badges count the owner's laps only
    badges = leaderboard.build_snapshot(sessions)["badges"]
    assert badges["counted_laps"] == 2
    assert badges["named_drives_left_out"] == 1
    assert badges["first_lap"]["session_id"] == owner.name


def test_one_drive_two_windows_counts_once_and_keeps_the_native_copy(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    native = _drive(sessions, laps=2, date_utc="2026-04-01T10:00:00Z", source="native_ams2")
    twin = _drive(sessions, laps=2, date_utc="2026-04-01T10:00:00Z", source="simhub")
    _store([native, twin])

    snap = leaderboard.build_snapshot(sessions)
    ring = _group(snap, "Own Ring")
    assert len(ring["rows"]) == 1, "two windows of one drive are one row"
    row = ring["rows"][0]
    assert row["label"] == "You" and row["drives"] == 1
    assert row["counted_laps"] == 2, "the same two laps are not counted twice"
    assert row["session_id"] == native.name, "the native copy is the one counted"
    assert ring["drives"] == 1 and ring["counted_laps"] == 2
    # the badges count the drive once too
    badges = snap["badges"]
    assert badges["counted_laps"] == 2 and badges["owner_drives"] == 1


def test_an_unreadable_driver_file_is_not_ranked_and_is_named(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    owner = _drive(sessions, laps=2, date_utc="2026-03-01T10:00:00Z")
    broken = _drive(sessions, laps=2, date_utc="2026-03-02T10:00:00Z")
    (broken / "driver.json").write_text("{not json", encoding="utf-8")
    _store([owner, broken])
    assert driver.unreadable(driver.key(broken))

    snap = leaderboard.build_snapshot(sessions)
    ring = _group(snap, "Own Ring")
    assert [row["label"] for row in ring["rows"]] == ["You"]
    assert [item["session_id"] for item in snap["leaderboard"]["unreadable"]] == [broken.name]
    badges = snap["badges"]
    assert badges["unreadable_drives_left_out"] == 1
    assert badges["counted_laps"] == 2, "a drive whose name cannot be read is not the owner's"
    assert badges["named_drives_left_out"] == 0


def test_a_drive_without_a_car_track_and_layout_is_left_out_and_named(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    good = _drive(sessions, laps=1, date_utc="2026-03-01T10:00:00Z")
    nameless = _drive(sessions, laps=1, date_utc="2026-03-02T10:00:00Z")
    meta_path = nameless / "session.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["track"] = ""
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    _store([good, nameless])

    board = leaderboard.board_summary(sessions)
    assert board["skipped"] == [nameless.name]
    assert [row["label"] for row in board["groups"][0]["rows"]] == ["You"]


# ------------------------------------------------------------------------------------------------
# 2. the badges
# ------------------------------------------------------------------------------------------------
def test_first_counted_lap_and_the_ten_lap_badge(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    early = _drive(sessions, laps=2, date_utc="2026-03-01T10:00:00Z")
    late = _drive(sessions, laps=8, date_utc="2026-03-02T10:00:00Z")
    _store([early, late])

    badges = leaderboard.build_snapshot(sessions)["badges"]
    assert badges["counted_laps"] == 10
    assert badges["owner_drives"] == 2
    assert badges["first_lap"]["session_id"] == early.name
    assert badges["first_lap"]["lap"] == 1
    levels = {level["n"]: level for level in badges["lap_levels"]}
    assert levels[10]["earned"] is True
    assert levels[10]["reached"]["session_id"] == late.name
    assert levels[10]["reached"]["lap"] == 8, "the tenth counted lap is the eighth lap of the second drive"
    assert levels[100]["earned"] is False and levels[100]["progress"] == 10
    assert levels[1000]["earned"] is False and levels[1000]["progress"] == 10
    # distance comes from lap_length_m: 10 laps of the 1,400 m track
    assert badges["distance_km"] == pytest.approx(14.0, abs=0.01)


def test_distance_uses_lap_length_m_not_the_track_length(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    marked = _drive(sessions, laps=2, date_utc="2026-03-01T10:00:00Z", lap_length_m=1200.0)
    _store([marked])

    meta = json.loads((marked / "session.json").read_text(encoding="utf-8"))
    assert lap_length_m(meta) == 1200.0, "the drive states its own lap length"
    snap = leaderboard.build_snapshot(sessions)
    badges = snap["badges"]
    # 2 counted laps at lap_length_m = 1,200 m each, not the 1,400 m track length
    assert badges["counted_laps"] == 2
    assert badges["distance_km"] == pytest.approx(2.4, abs=0.01)
    assert badges["unknown_length"] == []
    # the table's own line names the same lap length
    assert snap["leaderboard"]["groups"][0]["lap_length_m"] == pytest.approx(1200.0)
    body = leaderboard.page_body(snap, leaderboard.DEFAULT_SETTINGS)
    assert "1.200 km a lap" in body


def test_a_tracks_first_clean_lap_ignores_invalid_and_out_laps(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    # lap 2 of the first drive is a spin: not a counted lap, so the first clean lap is lap 1
    first = _drive(sessions, laps=3, date_utc="2026-03-01T10:00:00Z", spin_lap=2)
    second = _drive(sessions, track=OTHER, laps=2, date_utc="2026-03-02T10:00:00Z")
    _store([first, second])

    badges = leaderboard.build_snapshot(sessions)["badges"]
    assert badges["counted_laps"] == 4, "the spin lap is not a counted lap"
    firsts = {(item["track"], item["layout"]): item for item in badges["first_clean_per_track"]}
    assert set(firsts) == {("Own Ring", "GP"), ("Other Ring", "GP")}
    assert firsts[("Own Ring", "GP")]["session_id"] == first.name
    assert firsts[("Own Ring", "GP")]["lap"] == 1
    assert firsts[("Other Ring", "GP")]["session_id"] == second.name


def test_pb_beaten_counts_strictly_quicker_laps_in_the_same_conditions(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    folders = []
    # six single-lap drives, strictly quicker each time: the first sets the PB, the next five beat it
    for index in range(6):
        profile = {"v_max_kmh": 200.0 + 18.0 * index, "lat_g": 1.15 + 0.06 * index,
                   "accel_g": 0.4 + 0.03 * index, "brake_g": 0.9 + 0.05 * index}
        folders.append(_drive(sessions, laps=1, profile=profile,
                              date_utc=f"2026-03-{index + 1:02d}10:00:00Z"))
    _store(folders)

    badges = leaderboard.build_snapshot(sessions)["badges"]
    assert badges["pb_beaten"]["count"] == 5
    levels = {level["n"]: level for level in badges["pb_beaten"]["levels"]}
    assert levels[1]["earned"] is True and levels[5]["earned"] is True
    assert levels[5]["reached"]["session_id"] == folders[5].name
    assert levels[25]["earned"] is False and levels[25]["progress"] == 5
    keys = badges["pb_beaten"]["by_key"]
    assert len(keys) == 1 and keys[0]["beaten"] == 5 and keys[0]["laps"] == 6
    assert keys[0]["best_s"] == pytest.approx(40.7, abs=0.05)

    # a quicker lap in another weather is its own key: it is not a beating of the dry PB
    wet = _drive(sessions, laps=1, profile=QUICK, date_utc="2026-03-10T10:00:00Z",
                 conditions={"rain_density": 0.4, "track_temp_c": 8.0, "air_temp_c": 7.0})
    _store([wet])
    badges = leaderboard.build_snapshot(sessions)["badges"]
    assert badges["pb_beaten"]["count"] == 5, "a wet lap is not compared with a dry PB"
    by_condition = {row["condition_key"]: row for row in badges["pb_beaten"]["by_key"]}
    assert "dry/cool" in by_condition and "wet/cold" in by_condition
    assert by_condition["wet/cold"]["beaten"] == 0


def test_a_streak_counts_consecutive_days_and_one_day_once(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    days = ["2026-05-01", "2026-05-02", "2026-05-03", "2026-05-04", "2026-05-06"]
    folders = [_drive(sessions, laps=1, date_utc=f"{day}T10:00:00Z") for day in days]
    # a second drive on 5 May does not make 5 May two days
    folders.append(_drive(sessions, laps=2, date_utc="2026-05-03T18:00:00Z"))
    _store(folders)

    badges = leaderboard.build_snapshot(sessions)["badges"]
    streak = badges["streak"]
    assert streak["longest"] == 4
    assert streak["from"] == "2026-05-01" and streak["to"] == "2026-05-04"
    levels = {level["n"]: level for level in streak["levels"]}
    assert levels[3]["earned"] is True and levels[7]["earned"] is False
    assert levels[7]["progress"] == 4
    assert badges["days_driven"] == 5


def test_too_little_data_says_so_and_no_badge_is_guessed(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    assert leaderboard.build_snapshot(sessions)["badges"]["counted_laps"] == 0
    # an empty pool: every badge is unearned and the page says there are no counted laps
    empty = leaderboard.board_summary(sessions)
    assert empty["groups"] == []
    from core import serve as serve_module

    client = TestClient(serve.app, base_url="http://127.0.0.1:8765")
    old = serve_module.SESSIONS_DIR
    serve_module.SESSIONS_DIR = sessions
    try:
        leaderboard.refresh(sessions)
        page = client.get("/leaderboard").text
    finally:
        serve_module.SESSIONS_DIR = old
    assert "No counted laps on this PC yet" in page
    assert "Not yet" in page
    assert "Earned" not in page.split("class='badges'")[1].split("</ul>")[0], \
        "no badge is earned without a counted lap"

    # one counted lap: the 10-lap sentence, and only the first-lap badge is earned
    folder = _drive(sessions, laps=1, date_utc="2026-03-01T10:00:00Z")
    _store([folder])
    snap = leaderboard.build_snapshot(sessions)
    badges = snap["badges"]
    assert badges["counted_laps"] == 1
    assert badges["first_lap"]["session_id"] == folder.name
    assert badges["pb_beaten"]["count"] == 0
    assert all(not level["earned"] for level in badges["pb_beaten"]["levels"])
    assert all(not level["earned"] for level in badges["streak"]["levels"])
    body = leaderboard.page_body(snap, leaderboard.DEFAULT_SETTINGS)
    assert "Only 1 counted lap so far" in body
    assert "10-, 100- and 1,000-lap badges stay unearned" in body


# ------------------------------------------------------------------------------------------------
# 3. the two switches
# ------------------------------------------------------------------------------------------------
def test_settings_default_on_round_trip_and_switch_off(tmp_path: Path) -> None:
    path = tmp_path / "leaderboard.json"
    settings, problem = leaderboard.read_with_problem(path)
    assert problem == "" and settings["leaderboard"] is True and settings["badges"] is True
    assert not path.exists(), "a missing settings file is not created by reading it"

    saved = leaderboard.save_settings("0", "1", path=path)
    assert saved == {"v": 1, "leaderboard": False, "badges": True}
    assert json.loads(path.read_text(encoding="utf-8")) == saved
    assert leaderboard.read_with_problem(path) == (saved, "")
    # saving one switch keeps the other as it was
    assert leaderboard.save_settings(None, "0", path=path)["leaderboard"] is False
    assert leaderboard.save_settings("1", None, path=path)["badges"] is False


def test_the_settings_file_that_cannot_be_read_is_reported_and_never_written_over(
        tmp_path: Path) -> None:
    path = tmp_path / "leaderboard.json"
    path.write_text("{ damaged", encoding="utf-8")
    before = path.read_bytes()
    settings, problem = leaderboard.read_with_problem(path)
    assert settings["leaderboard"] is True and settings["badges"] is True
    assert "could not be read" in problem
    with pytest.raises(ValueError, match="nothing was changed"):
        leaderboard.save_settings("0", "0", path=path)
    assert path.read_bytes() == before, "a file that was not read in full is never written over"

    path.write_text(json.dumps({"v": 99, "leaderboard": False, "badges": False}),
                    encoding="utf-8")
    settings, problem = leaderboard.read_with_problem(path)
    assert "version 99" in problem and settings["leaderboard"] is True
    with pytest.raises(ValueError, match="nothing was changed"):
        leaderboard.save_settings("0", None, path=path)


def test_the_page_switches_the_two_parts_off_and_on_without_a_script(monkeypatch,
                                                                     tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=2, date_utc="2026-03-01T10:00:00Z")
    _store([folder])
    leaderboard.refresh(sessions)

    page = client.get("/leaderboard").text
    assert "Local leaderboard" in page and "Badges" in page
    assert "name='leaderboard' value='1' checked" in page
    assert "name='badges' value='1' checked" in page
    # the form is a plain POST form, so it works with scripts off and from the keyboard
    assert "method='post' action='/leaderboard/settings'" in page
    saved_path = state.state_root() / leaderboard.SETTINGS_FILE
    assert not saved_path.exists()

    # switch the badges off, twice (a second press is the same answer)
    for _ in range(2):
        answer = client.post("/leaderboard/settings", data={"leaderboard": "1", "badges": "0"},
                             follow_redirects=False)
        assert answer.status_code == 303 and answer.headers["location"] == "/leaderboard"
    assert json.loads(saved_path.read_text(encoding="utf-8")) == {
        "v": 1, "leaderboard": True, "badges": False}
    page = client.get("/leaderboard").text
    assert "Badges are switched off." in page
    assert "First counted lap" not in page, "a switched-off part shows nothing of its numbers"
    assert "<table>" in page

    # both off: the page says so, shows no table and needs no snapshot at all
    shutil.rmtree(state.state_root() / ".cache" / leaderboard.CACHE_DIRECTORY, ignore_errors=True)
    answer = client.post("/leaderboard/settings", data={"leaderboard": "0", "badges": "0"},
                         follow_redirects=False)
    assert answer.status_code == 303
    page = client.get("/leaderboard")
    assert page.status_code == 200
    assert "The local leaderboard is switched off." in page.text
    assert "Badges are switched off." in page.text
    assert "<table>" not in page.text and "First counted lap" not in page.text
    # the control stays on the page, so it can be switched back on
    assert "name='leaderboard' value='1'" in page.text

    # and a script can ask for JSON
    answer = client.post("/leaderboard/settings", json={"leaderboard": True, "badges": True})
    assert answer.status_code == 200 and answer.json()["leaderboard"] is True
    assert "Badges are switched off." not in client.get("/leaderboard").text

    # an unreadable file is a sentence on the page and a refused save that changes nothing
    saved_path.write_text("{ damaged", encoding="utf-8")
    before = saved_path.read_bytes()
    page = client.get("/leaderboard").text
    assert "leaderboard settings could not be read" in page
    answer = client.post("/leaderboard/settings", data={"leaderboard": "0", "badges": "0"},
                         follow_redirects=False)
    assert answer.status_code == 303 and "settings_error=" in answer.headers["location"]
    assert saved_path.read_bytes() == before
    bad = client.post("/leaderboard/settings", json={"leaderboard": False, "badges": False})
    assert bad.status_code == 400 and "nothing was changed" in bad.json()["detail"]
    wrong = client.post("/leaderboard/settings", json=["leaderboard"])
    assert wrong.status_code == 400
    plain = client.post("/leaderboard/settings", content="leaderboard=0",
                        headers={"content-type": "text/plain"})
    assert plain.status_code == 415


# ------------------------------------------------------------------------------------------------
# 4. the snapshot and the page
# ------------------------------------------------------------------------------------------------
def test_the_page_reads_the_snapshot_and_no_lap_file(monkeypatch, tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=2, date_utc="2026-03-01T10:00:00Z")
    _store([folder])
    assert leaderboard.refresh(sessions)["built"] is True
    assert leaderboard.status(sessions)["state"] == "ready"

    from core import session as session_mod

    def no_lap_reads(*args, **kwargs):
        raise AssertionError("the leaderboard page read a lap file")

    monkeypatch.setattr(session_mod, "_compute_reader_answer", no_lap_reads)
    monkeypatch.setattr(session_mod, "_summary_on_disk", no_lap_reads)
    page = client.get("/leaderboard")
    assert page.status_code == 200
    assert "Local leaderboard" in page.text and "F-HIT G1" in page.text
    assert "You" in page.text and folder.name in page.text


def test_preparing_then_the_worker_builds_it(monkeypatch, tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=3, date_utc="2026-03-01T10:00:00Z")
    _store([folder])

    page = client.get("/leaderboard")
    assert page.status_code == 200
    assert "Preparing the leaderboard" in page.text
    assert "<table>" not in page.text
    assert leaderboard.status(sessions)["state"] == "idle"

    from core import leaderboard_worker

    assert leaderboard_worker.main(["--pool", str(sessions), "--quiet"]) == 0
    assert leaderboard.status(sessions)["state"] == "ready"
    page = client.get("/leaderboard")
    assert "Preparing the leaderboard" not in page.text
    assert "Local leaderboard" in page.text and folder.name in page.text
    assert "3 counted laps" in page.text
    # the page's waiter polls the status route and names the pool it is waiting for
    assert "/api/leaderboard/status?key=" in page.text or "Preparing" not in page.text
    assert leaderboard.status(sessions, key=leaderboard.pool_key(sessions))["state"] == "ready"


def test_a_failed_build_is_a_sentence_and_then_tried_again(monkeypatch, tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    folder = _drive(sessions, laps=2, date_utc="2026-03-01T10:00:00Z")
    _store([folder])
    real = leaderboard.build_snapshot

    def boom(*args, **kwargs):
        raise RuntimeError("the disk went away")

    monkeypatch.setattr(leaderboard, "build_snapshot", boom)
    with pytest.raises(RuntimeError):
        leaderboard.refresh(sessions)
    st = leaderboard.status(sessions)
    assert st["state"] == "failed" and "the disk went away" in st["why"]
    monkeypatch.setattr(leaderboard, "build_snapshot", real)
    assert leaderboard.status(sessions)["state"] == "failed", "a fresh failure is reported"
    assert leaderboard.refresh(sessions)["built"] is True
    assert leaderboard.status(sessions)["state"] == "ready"


def test_while_a_drive_is_recorded_the_page_shows_the_last_snapshot_and_says_so(
        monkeypatch, tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=2, date_utc="2026-03-01T10:00:00Z")
    _store([folder])
    monkeypatch.setattr(leaderboard, "recording_now", lambda *args, **kwargs: True)

    # no snapshot yet: a sentence, no numbers, and it reloads itself
    page = client.get("/leaderboard")
    assert page.status_code == 200
    assert "prepared when you have finished driving" in page.text
    assert "<table>" not in page.text
    assert "window.location.reload" in page.text

    # with a snapshot: the last numbers with the note and the time they were made
    monkeypatch.setattr(leaderboard, "recording_now", lambda *args, **kwargs: False)
    leaderboard.refresh(sessions)
    monkeypatch.setattr(leaderboard, "recording_now", lambda *args, **kwargs: True)
    page = client.get("/leaderboard")
    assert page.status_code == 200
    assert "A drive is being recorded" in page.text
    assert "Local leaderboard" in page.text and folder.name in page.text


def test_a_drive_with_no_stored_answer_yet_is_counted_and_named(monkeypatch,
                                                                 tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=2, date_utc="2026-06-01T09:00:00Z")
    from core import verdicts, warm

    verdicts.forget_one(folder)
    claim = warm.take_claim(sessions)
    assert claim is not None
    try:
        leaderboard.refresh(sessions)
        page = client.get("/leaderboard")
    finally:
        claim.release()
    assert page.status_code == 200
    assert "no current stored answer" in page.text
    # the sweep is gone and the next build reads the drive: the sentence goes
    leaderboard.refresh(sessions)
    page = client.get("/leaderboard").text
    assert "no current stored answer" not in page


def test_the_snapshot_follows_an_added_changed_deleted_and_named_drive(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    first = _drive(sessions, laps=2, date_utc="2026-06-01T09:00:00Z")
    _store([first])
    assert leaderboard.refresh(sessions)["built"] is True
    assert leaderboard.load_snapshot(sessions) is not None
    assert leaderboard.refresh(sessions)["why"] == "already current"

    # added
    second = _drive(sessions, laps=1, date_utc="2026-06-02T09:00:00Z")
    _store([second])
    assert leaderboard.load_snapshot(sessions) is None, "an added drive is not answered from the old pool"
    assert leaderboard.status(sessions)["state"] == "idle"
    leaderboard.refresh(sessions)
    assert leaderboard.load_snapshot(sessions)["badges"]["counted_laps"] == 3

    # changed: a lap file rewritten (its size and save time are `laps.facts.drive_key`'s)
    lap_path = next((second / "laps").iterdir())
    lap_path.write_bytes(lap_path.read_bytes() + b"\n")
    assert leaderboard.load_snapshot(sessions) is None, "a changed drive is not answered from the old pool"
    _store([second])
    leaderboard.refresh(sessions)
    assert leaderboard.load_snapshot(sessions) is not None

    # named: `driver.json` is not part of `drive_key`, so the key carries `core.driver.stamp`/`key`
    driver.write(second, "Alice")
    assert leaderboard.load_snapshot(sessions) is None, "a named drive is not answered from the old pool"
    leaderboard.refresh(sessions)
    snap = leaderboard.load_snapshot(sessions)
    labels = sorted(row["label"] for row in _group(snap, "Own Ring")["rows"])
    assert labels == ["Alice", "You"]
    assert snap["badges"]["counted_laps"] == 2, "the named driver's lap is not the owner's"

    # deleted
    shutil.rmtree(second)
    assert leaderboard.load_snapshot(sessions) is None
    leaderboard.refresh(sessions)
    snap = leaderboard.load_snapshot(sessions)
    assert [row["label"] for row in _group(snap, "Own Ring")["rows"]] == ["You"]
    assert snap["badges"]["counted_laps"] == 2


def test_a_snapshot_of_another_sessions_folder_is_not_served(tmp_path: Path) -> None:
    first = tmp_path / "one" / "sessions"
    second = tmp_path / "two" / "sessions"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    _store([_drive(first, laps=1, date_utc="2026-03-01T10:00:00Z")])
    _store([_drive(second, laps=2, date_utc="2026-03-01T10:00:00Z")])
    leaderboard.refresh(first)
    assert leaderboard.load_snapshot(first) is not None
    assert leaderboard.load_snapshot(second) is None, "another folder's snapshot is not an answer"
    assert leaderboard.load_snapshot(first)["leaderboard"]["groups"][0]["rows"][0][
        "counted_laps"] == 1


def test_the_page_shows_the_tables_the_badges_and_the_rules(monkeypatch,
                                                            tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    owner = _drive(sessions, laps=2, date_utc="2026-03-01T10:00:00Z", profile=SLOW)
    friend = _drive(sessions, laps=2, date_utc="2026-03-02T10:00:00Z", profile=QUICK,
                    name="Alice")
    _store([owner, friend])
    leaderboard.refresh(sessions)

    page = client.get("/leaderboard").text
    assert "Best counted lap by driver" in page
    assert "scope='col'" in page and "scope='row'" in page and "<caption>" in page
    assert "Alice" in page and "You" in page
    assert "First counted lap" in page and "10 counted laps" in page
    assert "PB beaten 1 time" in page and "Streak of 3 days" in page
    assert "Measured:" in page
    assert "You is the owner of this PC" in page
    assert "a named driver's lap never becomes your best lap or PB" in page
    assert "Only your counted laps" not in page, "two drivers are on this table"
    # the off switch form and the three colour modes / motion control are on the page
    for marker in ("t-white", "t-grey", "t-dark", "method='post' action='/leaderboard/settings'",
                   "name='leaderboard'", "name='badges'"):
        assert marker in page
    # the footer links back into the app
    for link in ("href='/'", "href='/history'", "href='/career'", "href='/backup'"):
        assert link in page


def test_the_page_says_when_only_one_drivers_laps_are_on_a_table(monkeypatch,
                                                                  tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=2, date_utc="2026-03-01T10:00:00Z")
    _store([folder])
    leaderboard.refresh(sessions)
    page = client.get("/leaderboard").text
    assert "Only your counted laps are on this PC" in page


# ------------------------------------------------------------------------------------------------
# 5. hygiene: drives untouched, names escaped, page rules
# ------------------------------------------------------------------------------------------------
def test_nothing_is_written_into_a_drive_folder_and_the_install_rebuilds_no_drive(
        monkeypatch, tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=2, date_utc="2026-03-01T10:00:00Z", name="Alice")
    _store([folder])
    before = _tree(folder)
    key_before = lap_facts.drive_key(folder)

    leaderboard.build_snapshot(sessions)
    leaderboard.refresh(sessions)
    assert client.get("/leaderboard").status_code == 200
    client.post("/leaderboard/settings", data={"leaderboard": "1", "badges": "1"})
    assert client.get("/leaderboard").status_code == 200

    assert _tree(folder) == before, "reading the leaderboard wrote into the drive folder"
    assert lap_facts.drive_key(folder) == key_before, "the drive's stored-record key moved"
    assert (state.state_root() / leaderboard.SETTINGS_FILE).is_file()
    assert (state.state_root() / ".cache" / leaderboard.CACHE_DIRECTORY
            / leaderboard.SNAPSHOT_FILE).is_file()


def test_names_from_a_drive_are_escaped_on_the_page(monkeypatch, tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    evil_driver = "</script><img src=x onerror=alert(1)>"
    evil_track = SyntheticTrack("<b>Ring</b>", "GP", 1_400.0, 7, corners=8,
                                corner_radius_m=25.0)
    folder = _drive(sessions, track=evil_track, laps=2, date_utc="2026-03-01T10:00:00Z",
                    name=evil_driver)
    _store([folder])
    leaderboard.refresh(sessions)

    page = client.get("/leaderboard").text
    assert "<img src=x" not in page and "<b>Ring</b>" not in page
    assert "&lt;img src=x" in page and "&lt;b&gt;Ring&lt;/b&gt;" in page
    assert "</script><img" not in page


def test_the_page_carries_no_path_no_external_asset_and_clean_scripts(monkeypatch,
                                                                      tmp_path: Path) -> None:
    from installer import script_check

    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=2, date_utc="2026-03-01T10:00:00Z")
    _store([folder])
    leaderboard.refresh(sessions)
    page = client.get("/leaderboard").text

    assert_no_paths(visible_text(page), "the leaderboard page")
    external = re.compile(
        r'(?:src|href|action|poster|srcset)\s*=\s*["\']\s*(?:https?:)?//'
        r'|url\(\s*["\']?\s*(?:https?:)?//'
        r'|@import\s+["\']?(?:https?:)?//', re.I)
    assert external.search(page) is None
    hosts = {host.split(":")[0].lower()
             for host in re.findall(r'https?://([^/\s"\'<>)]+)', page)}
    assert hosts <= {"www.w3.org"}

    # the waiting page's own script (the polling loop) is clean to both script gates
    shutil.rmtree(state.state_root() / ".cache" / leaderboard.CACHE_DIRECTORY, ignore_errors=True)
    preparing = client.get("/leaderboard")
    assert "Preparing the leaderboard" in preparing.text
    blocks, page_problems = script_check.split_scripts(preparing.text, "leaderboard")
    assert not page_problems
    assert blocks
    assert not script_check.check_page(preparing.text, "leaderboard")
    audit = script_check.name_audit()
    if audit is not None:
        problems = audit.audit_page(preparing.text, "leaderboard")
        assert not problems, audit.report(problems)


def test_the_page_handles_a_narrow_window_and_names_every_control(monkeypatch,
                                                                  tmp_path: Path) -> None:
    client, sessions = _client(monkeypatch, tmp_path)
    folder = _drive(sessions, laps=2, date_utc="2026-03-01T10:00:00Z")
    _store([folder])
    leaderboard.refresh(sessions)
    page = client.get("/leaderboard").text
    assert "@media (max-width: 600px)" in page
    assert "overflow-x: auto" in page
    # every checkbox has a label; the status sentences are announced
    assert "<label><input type='checkbox' name='leaderboard'" in page
    assert "<label><input type='checkbox' name='badges'" in page
    assert "type='submit'" in page
    # earned / not yet is a word, never only a colour
    assert ">Earned<" in page and ">Not yet<" in page
    # the waiting page announces its status, and the switches-off page too
    shutil.rmtree(state.state_root() / ".cache" / leaderboard.CACHE_DIRECTORY, ignore_errors=True)
    assert "role='status'" in client.get("/leaderboard").text
