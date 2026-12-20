"""A driver's name on every drive: the sidecar, the pools, the import route and the clean-up.

What is pinned here:

* **the fault first**: a friend's faster drive imported into the sessions folder became the owner's
  all-time best, the owner's ideal lap and a row of the owner's progress table — before this change
  nothing marked whose drive it was;
* **a drive with no name belongs to the owner**: every drive recorded on this PC, and every drive
  recorded before the name existed, stays in the owner's pool with no file added;
* **another driver's drive stays out** of the owner's all-time bests (`laps.pb`), the ideal lap
  (`analysis.theory`), the progress table (`analysis.series`) and the automatic clean-up decisions
  (`core.thinning`): its faster lap is never the owner's PB, its sectors never draw the owner's ideal
  line, it is never a row of the owner's progress, and a native window of another driver is never
  taken as the native twin whose validity decides which laps of the owner's SimHub copy are invalid;
* **the name lives beside the drive**: `driver.json` in the session folder (`core.driver`), never a
  field in `session.json`, and naming a drive rebuilds no drive — `laps.facts.drive_key` and
  `core.session._folder_key` do not move, and a stored drive record stays this build's answer;
* **the import route records the name given** (`POST /api/sessions/import?driver=…`,
  `ingest.importer.import_session(..., driver=…)`, `--driver`), an export carries the name with the
  drive, and the History card and session header say whose drive it is;
* **old imported drives are drives to the clean-up like any other**: their own invalid laps go by
  the same rule and their name file stays; another driver's drive never decides the owner's laps;
* **a failure does not look like a success**: a `driver.json` that cannot be read is not the owner's.
"""

from __future__ import annotations

import json
import zipfile
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from analysis import series, theory
from core import driver, serve, thinning
from core import session as sessions
from core.contract import CANONICAL_COLUMNS
from core.session import SessionMeta
from ingest.export import export_session
from ingest.importer import Refused, import_session
from ingest.recorder import Recorder
from ingest.synthetic import Frame, SyntheticTrack, simulate, write_session
from installer import script_check
from laps import facts as lap_facts
from laps import history, pb

RING = SyntheticTrack("Own Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)

#: Three speed profiles for the fixture track, measured by `simulate`: 107.1 s, 97.7 s and 92.0 s a
#: lap. A drive at a quicker profile is genuinely quicker in its lap time and in its sectors.
SLOW = {"v_max_kmh": 200.0, "lat_g": 1.15, "accel_g": 0.4, "brake_g": 0.9}
MID = {"v_max_kmh": 240.0, "lat_g": 1.3, "accel_g": 0.5, "brake_g": 1.0}
QUICK = {}


def _best(folder: Path) -> float:
    """The drive's own best usable lap, as History states it."""
    value = sessions.summary(folder)["best_lap_s"]
    assert isinstance(value, (int, float)), "the fixture drive has no best lap"
    return float(value)


def _drive(base: Path, *, date_utc: str, source: str = "synthetic", slow: bool = False,
           profile: dict | None = None, laps: int = 2) -> Path:
    """A real recorded synthetic drive (`Recorder`), with the date its folder name carries."""
    params = profile if profile is not None else (SLOW if slow else QUICK)
    rows = simulate(RING, laps=laps, hz=20.0, **params)
    meta = SessionMeta(track=RING.name, layout=RING.layout, car="F-HIT G1", car_class="F-HIT",
                       date_utc=date_utc, game="AMS2", source=source, sample_hz=20.0,
                       track_length_m=RING.length_m)
    channels = {"game": "AMS2", "source": source, "sample_hz": 20.0, "distance_source": "synthetic",
                "channels": {name: True for name in CANONICAL_COLUMNS[1:]}}
    recorder = Recorder(Path(base), meta, channels)
    for row in rows:
        recorder.add(Frame(t_s=row["t_s"],
                           values={key: value for key, value in row.items()
                                   if key not in ("t_s", "lap")},
                           lap=row["lap"]))
    return recorder.close().root


def _fresh() -> None:
    """Every cache that holds a comparison of drives, as a delete or an import drops them."""
    pb.forget()
    theory.forget(memory_only=True)
    series.clear_cache()
    try:
        from core import serve_tabs

        serve_tabs._SERIES_CACHE.clear()
    except Exception:                      # a build without the tabs has nothing to drop
        pass


def _client(monkeypatch, tmp_path: Path, sessions_dir: Path | None = None):
    sessions_dir = sessions_dir or (tmp_path / "sessions")
    sessions_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(serve, "SESSIONS_DIR", sessions_dir)
    monkeypatch.setattr(serve, "IMPORT_STAGING", tmp_path / "staging")
    return TestClient(serve.app), sessions_dir


def _folder(base: Path, date_utc: str, **kwargs) -> Path:
    folder = _drive(base, date_utc=date_utc, **kwargs)
    _fresh()
    return folder


# ------------------------------------------------------------------------------------ the fault
def test_the_owners_numbers_do_not_move_when_a_faster_drive_by_somebody_else_is_imported(
        tmp_path, monkeypatch) -> None:
    """Import a faster drive by another driver: none of the owner's numbers move.

    The reproduction measured before this change (same two drives, no name on either): the owner's
    all-time best became the imported drive's quicker lap, the History card named the imported folder,
    its lap appeared as a row of the owner's progress table, and the owner's ideal lap was drawn from
    the imported drive's sectors. With the name recorded at import the owner's numbers stay the
    owner's.
    """
    client, sessions_dir = _client(monkeypatch, tmp_path)
    owner = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z", slow=True)
    # the zip a friend sends: a quicker drive of the same car, track and layout, made elsewhere
    friend_dir = tmp_path / "friend" / "sessions"
    friend_dir.mkdir(parents=True)
    friend = _drive(friend_dir, date_utc="2026-12-02T10:00:00Z")
    zipped = export_session(friend, tmp_path / "out")["path"]
    _fresh()

    owner_best = _best(owner)
    friend_best = _best(friend)
    assert friend_best < owner_best, "the fixture's foreign drive is not quicker"
    folders = sessions.list_session_folders(sessions_dir)
    before = {
        "best": pb.personal_best(owner, folders=folders).time_s,
        "cards": [(card.session_id, card.time_s) for card in pb.personal_bests(folders)],
        "gaps": [(row["session_id"], row["gap_s"]) for row in history.pb_history(folders)
                 if row["session_id"] == owner.name],
        "ideal": theory.theoretical_best(owner, folders=folders).time_s,
        "progress": [mark["session"] for mark in
                     series.progress_series(owner, sessions_dir=sessions_dir).marks],
        "new_best": serve.new_best_ids([sessions.summary(folder) for folder in folders]),
        "thin": [(Path(item["folder"]).name, item["laps"]) for item in
                 thinning.plan(sessions_dir, now=datetime(2026, 12, 20), total_bytes=0)["todo"]],
    }
    owner_lap = json.loads((owner / "session.json").read_text(encoding="utf-8"))
    owner_bytes = (owner / "session.json").read_bytes()

    answer = client.post("/api/sessions/import?filename=friend.zip&driver=Alice",
                         content=Path(zipped).read_bytes(),
                         headers={"content-type": "application/zip"})
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["driver"] == "Alice" and "Alice" in body["sentence"]
    imported = sessions_dir / body["session"]
    assert (imported / driver.DRIVER_JSON).is_file(), "the name does not live beside the drive"
    assert "driver" not in json.loads((imported / "session.json").read_text(encoding="utf-8")), \
        "the name was written into session.json"
    assert sessions.summary(imported)["driver"] == "Alice"
    _fresh()

    folders = sessions.list_session_folders(sessions_dir)
    assert len(folders) == 2
    after = {
        "best": pb.personal_best(owner, folders=folders).time_s,
        "cards": [(card.session_id, card.time_s) for card in pb.personal_bests(folders)],
        "gaps": [(row["session_id"], row["gap_s"]) for row in history.pb_history(folders)
                 if row["session_id"] == owner.name],
        "ideal": theory.theoretical_best(owner, folders=folders).time_s,
        "progress": [mark["session"] for mark in
                     series.progress_series(owner, sessions_dir=sessions_dir).marks],
        "new_best": serve.new_best_ids([sessions.summary(folder) for folder in folders]),
        "thin": [(Path(item["folder"]).name, item["laps"]) for item in
                 thinning.plan(sessions_dir, now=datetime(2026, 12, 20), total_bytes=0)["todo"]],
    }
    assert after == before, "the imported drive moved the owner's numbers"
    assert before["best"] == owner_best and before["cards"] == [(owner.name, owner_best)]
    assert before["progress"] == [owner.name]
    assert before["ideal"] == pytest.approx(owner_best, abs=0.02), \
        "the owner's ideal lap was not its own"
    assert (owner / "session.json").read_bytes() == owner_bytes
    assert json.loads((owner / "session.json").read_text(encoding="utf-8")) == owner_lap
    # and the friend's own drive still answers with its own numbers
    assert pb.personal_best(imported, folders=folders).time_s == friend_best
    assert [card.session_id for card in pb.personal_bests(folders, driver="Alice")] == [imported.name]
    friend_progress = series.progress_series(imported, sessions_dir=sessions_dir)
    assert [mark["session"] for mark in friend_progress.marks] == [imported.name]


def test_a_drive_with_no_name_belongs_to_the_owner(tmp_path) -> None:
    base = tmp_path / "sessions"
    base.mkdir()
    older = _folder(base, "2026-12-01T10:00:00Z", slow=True)
    quicker = _folder(base, "2026-12-01T12:00:00Z")
    assert not (quicker / driver.DRIVER_JSON).exists()
    assert driver.key(older) == driver.OWNER == "" and driver.key(quicker) == ""
    folders = sessions.list_session_folders(base)
    best = pb.personal_best(older, folders=folders)
    assert best is not None and best.time_s == _best(quicker) and best.folder == quicker, \
        "an unnamed drive is the owner's own, exactly as every drive recorded before the name existed"


def test_another_drivers_lap_never_becomes_the_owners_best_history_or_progress(tmp_path) -> None:
    base = tmp_path / "sessions"
    base.mkdir()
    owner = _folder(base, "2026-12-01T10:00:00Z", slow=True)
    alice = _folder(base, "2026-12-01T11:00:00Z", profile=MID)
    driver.write(alice, "Alice")
    owner_later = _folder(base, "2026-12-01T12:00:00Z")           # quicker than both, the owner's
    _fresh()
    folders = sessions.list_session_folders(base)
    owner_best, alice_best, later_best = _best(owner), _best(alice), _best(owner_later)
    assert later_best < alice_best < owner_best

    # the owner's own best is its own lap, not Alice's quicker one
    best = pb.personal_best(owner, folders=folders)
    assert best is not None and best.time_s == later_best and best.driver == ""
    assert best.folder == owner_later
    card = history.pb_card(owner, folders=folders)
    assert card["time_s"] == later_best and card["session_id"] == owner_later.name
    # the History card is the owner's: one row per car/track/layout, none of them Alice's
    cards = pb.personal_bests(folders)
    assert [entry.time_s for entry in cards] == [later_best]
    assert all(entry.driver == "" for entry in cards)
    assert [entry.time_s for entry in pb.personal_bests(folders, driver="Alice")] == [alice_best]
    assert sorted((entry.driver, entry.time_s) for entry in pb.personal_bests(folders, driver=None)) \
        == [("", later_best), ("Alice", alice_best)]
    # "the PB as it stood then": Alice's 97.7 is not the PB the owner's later drive is measured against
    rows = {row["session_id"]: row for row in history.pb_history(folders)}
    assert rows[owner_later.name]["pb_then_s"] == owner_best
    assert rows[owner_later.name]["driver"] == ""
    assert rows[alice.name]["pb_then_s"] is None and rows[alice.name]["gap_s"] is None
    # "new best": the owner's later drive is a new best among the owner's drives, not behind Alice
    entries = [sessions.summary(folder) for folder in folders]
    found = serve.new_best_ids(entries)
    assert set(found) == {owner_later.name}
    # the progress table is one driver's
    own_progress = series.progress_series(owner, sessions_dir=base)
    assert {mark["session"] for mark in own_progress.marks} == {owner.name, owner_later.name}
    assert all(mark["driver"] == "" for mark in own_progress.marks)
    alice_progress = series.progress_series(alice, sessions_dir=base)
    assert [mark["session"] for mark in alice_progress.marks] == [alice.name]


def test_a_friends_drive_answers_from_its_own_drivers_drives_only(tmp_path) -> None:
    """Symmetrically, the owner's quicker lap is not a friend's best on the friend's own drive."""
    base = tmp_path / "sessions"
    base.mkdir()
    owner_quick = _folder(base, "2026-12-01T10:00:00Z")             # the owner's, quicker
    alice = _folder(base, "2026-12-01T11:00:00Z", slow=True)       # Alice's, slower
    driver.write(alice, "Alice")
    _fresh()
    folders = sessions.list_session_folders(base)
    owner_best, alice_best = _best(owner_quick), _best(alice)
    assert alice_best > owner_best
    best = pb.personal_best(alice, folders=folders)
    assert best is not None and best.time_s == alice_best and best.folder == alice
    assert best.driver == "Alice"
    assert pb.personal_best(owner_quick, folders=folders).time_s == owner_best


def test_the_ideal_lap_adds_up_only_the_owners_drives(tmp_path) -> None:
    base = tmp_path / "sessions"
    base.mkdir()
    owner = _folder(base, "2026-12-01T10:00:00Z", slow=True)
    alice = _folder(base, "2026-12-01T12:00:00Z")                 # quicker sectors
    driver.write(alice, "Alice")
    _fresh()
    folders = sessions.list_session_folders(base)
    owner_best, alice_best = _best(owner), _best(alice)
    assert alice_best < owner_best
    assert [path.name for path in theory.family(owner, folders)] == [owner.name]
    ideal = theory.theoretical_best(owner, folders=folders)
    assert ideal is not None and ideal.time_s == pytest.approx(owner_best, abs=0.02), \
        "a friend's sectors drew the owner's ideal lap"
    assert {str(sector.folder) for sector in ideal.sectors} == {str(owner)}
    alice_ideal = theory.theoretical_best(alice, folders=folders)
    assert alice_ideal is not None and alice_ideal.time_s == pytest.approx(alice_best, abs=0.02)
    assert {str(sector.folder) for sector in alice_ideal.sectors} == {str(alice)}


# ---------------------------------------------------------------------- pairing and the clean-up
def test_two_drivers_windows_never_pair_and_never_decide_each_others_laps(tmp_path) -> None:
    """A native window of another driver is not the twin whose validity decides this drive's laps."""
    base = tmp_path / "sessions"
    base.mkdir()
    owner_copy = _drive(base, date_utc="2026-01-01T10:00:00Z", source="simhub", laps=3)
    foreign_native = _drive(base, date_utc="2026-01-01T10:00:02Z", source="native", laps=3)
    driver.write(foreign_native, "Alice")
    meta = json.loads((foreign_native / "session.json").read_text(encoding="utf-8"))
    for lap in meta["laps"]:
        if lap["number"] == 2:
            lap["valid"] = False
            lap["reason"] = "track_limits"
    (foreign_native / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    _fresh()

    pair = pb.drive_pair(owner_copy, foreign_native)
    assert pair.paired is False and "two drivers" in pair.reason
    own_rows = {row["number"]: row for row in sessions.summary(owner_copy)["lap_details"]}
    assert all(row["valid"] for row in own_rows.values()), \
        "another driver's recording made the owner's laps invalid"
    assert not own_rows[2]["valid"] is False
    foreign_rows = {row["number"]: row for row in sessions.summary(foreign_native)["lap_details"]}
    assert foreign_rows[2]["valid"] is False, "the foreign drive lost its own verdict"

    # the same two recordings by one driver still pair and still fold, as before
    driver.write(foreign_native, "")
    _fresh()
    assert pb.drive_pair(owner_copy, foreign_native).paired is True


def test_another_drivers_drive_does_not_move_the_clean_up_plan(tmp_path) -> None:
    base = tmp_path / "sessions"
    base.mkdir()
    owner_copy = _drive(base, date_utc="2025-01-01T10:00:00Z", source="simhub", laps=3)
    foreign_native = _drive(base, date_utc="2025-01-01T10:00:02Z", source="native", laps=3)
    driver.write(foreign_native, "Alice")
    meta = json.loads((foreign_native / "session.json").read_text(encoding="utf-8"))
    for lap in meta["laps"]:
        if lap["number"] == 2:
            lap["valid"] = False
            lap["reason"] = "track_limits"
    (foreign_native / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    _fresh()
    plan = thinning.plan(base, now=datetime(2026, 12, 20), total_bytes=0)
    assert [(Path(item["folder"]).name, item["laps"]) for item in plan["todo"]] \
        == [(foreign_native.name, [2])], \
        "the owner's SimHub drive had a lap scheduled for removal because of a friend's drive"


def test_an_old_imported_drive_is_cleaned_up_like_any_other(tmp_path) -> None:
    base = tmp_path / "sessions"
    base.mkdir()
    old_alice = _drive(base, date_utc="2025-01-01T10:00:00Z", laps=4)
    driver.write(old_alice, "Alice")
    meta = json.loads((old_alice / "session.json").read_text(encoding="utf-8"))
    for lap in meta["laps"]:
        if lap["number"] in (1, 3):
            lap["valid"] = False
            lap["reason"] = "track_limits"
    (old_alice / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    _fresh()
    state = tmp_path / "state"
    state.mkdir()
    result = thinning.run(base, now=datetime(2026, 12, 20), total_bytes=0, state_dir=state,
                          backups=tmp_path / "backups")
    assert [item["drive"] for item in result["done"]] == [old_alice.name]
    kept = [int(lap["number"]) for lap in
            json.loads((old_alice / "session.json").read_text(encoding="utf-8"))["laps"]]
    assert kept == [2, 4]
    assert driver.key(old_alice) == "Alice", "the clean-up lost the drive's driver"
    assert sessions.summary(old_alice)["driver"] == "Alice"


# --------------------------------------------------------------------- beside the drive, no rebuild
def test_naming_a_drive_rebuilds_no_drive(tmp_path) -> None:
    """The name is beside the drive: no stored key moves, so the install rebuilds no drive."""
    base = tmp_path / "sessions"
    base.mkdir()
    folder = _drive(base, date_utc="2026-12-01T10:00:00Z")
    session_bytes = (folder / "session.json").read_bytes()
    key_before = lap_facts.drive_key(folder)
    folder_key_before = sessions._folder_key(folder)
    assert lap_facts.write_drive(folder, {"sentence": "stored answer"})
    assert lap_facts.drive_state(folder)["fresh"] is True
    record_before = lap_facts.drive_path(folder).read_bytes()

    written = driver.write(folder, "Alice")

    assert written == "Alice"
    assert (folder / driver.DRIVER_JSON).is_file()
    assert (folder / "session.json").read_bytes() == session_bytes, "session.json was changed"
    assert lap_facts.drive_key(folder) == key_before, "naming a drive moved its stored-record key"
    assert sessions._folder_key(folder) == folder_key_before
    state = lap_facts.drive_state(folder)
    assert state["fresh"] is True, "naming a drive made its stored record stale"
    assert lap_facts.drive_path(folder).read_bytes() == record_before
    assert sessions.summary(folder)["driver"] == "Alice"
    assert lap_facts.drive_state(folder)["fresh"] is True


def test_a_drive_record_stays_fresh_when_a_drive_is_renamed_or_cleared(tmp_path) -> None:
    base = tmp_path / "sessions"
    base.mkdir()
    folder = _drive(base, date_utc="2026-12-01T10:00:00Z")
    assert lap_facts.write_drive(folder, {"sentence": "stored answer"})
    driver.write(folder, "Alice")
    assert lap_facts.drive_state(folder)["fresh"] is True
    driver.write(folder, "")
    assert not (folder / driver.DRIVER_JSON).exists()
    assert lap_facts.drive_state(folder)["fresh"] is True


def test_a_broken_name_file_is_never_the_owners_drive(tmp_path) -> None:
    base = tmp_path / "sessions"
    base.mkdir()
    owner = _folder(base, "2026-12-01T10:00:00Z", slow=True)
    broken = _folder(base, "2026-12-01T12:00:00Z")           # quicker
    (broken / driver.DRIVER_JSON).write_text("{not json", encoding="utf-8")
    _fresh()
    key = driver.key(broken)
    assert driver.unreadable(key) and key != driver.OWNER
    assert "cannot be read" in driver.phrase(key)
    folders = sessions.list_session_folders(base)
    best = pb.personal_best(owner, folders=folders)
    assert best is not None and best.folder == owner and best.time_s == _best(owner), \
        "a name file that cannot be read let the drive into the owner's pool"
    assert pb.personal_best(broken, folders=folders).folder == broken   # answers for itself only
    assert [card.session_id for card in pb.personal_bests(folders)] == [owner.name]


def test_a_name_file_of_another_version_or_no_name_is_not_the_owner(tmp_path) -> None:
    base = tmp_path / "sessions"
    base.mkdir()
    folder = _drive(base, date_utc="2026-12-01T10:00:00Z")
    for payload in ({"v": 99, "driver": "Alice"}, {"v": 1, "driver": "   "}, ["Alice"]):
        (folder / driver.DRIVER_JSON).write_text("[]" if isinstance(payload, list)
                                                 else json.dumps(payload), encoding="utf-8")
        name, why = driver.read(folder)
        assert name == "" and why, payload
        assert driver.unreadable(driver.key(folder))


# -------------------------------------------------------------------------------- the import route
def test_the_import_route_records_the_name_given(tmp_path, monkeypatch) -> None:
    client, sessions_dir = _client(monkeypatch, tmp_path)
    source = tmp_path / "src" / "sessions"
    source.mkdir(parents=True)
    folder = _drive(source, date_utc="2026-12-02T10:00:00Z")
    zipped = export_session(folder, tmp_path / "out")["path"]
    _fresh()

    answer = client.post("/api/sessions/import?filename=shared.zip&driver=Alice",
                         content=Path(zipped).read_bytes(),
                         headers={"content-type": "application/zip"})
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["driver"] == "Alice"
    imported = sessions_dir / body["session"]
    assert json.loads((imported / driver.DRIVER_JSON).read_text(encoding="utf-8")) \
        == {"v": 1, "driver": "Alice"}
    assert "driver" not in json.loads((imported / "session.json").read_text(encoding="utf-8"))
    assert sessions.summary(imported)["driver"] == "Alice"
    # a name already taken is still refused, and the refusal names the file
    again = client.post("/api/sessions/import?filename=shared.zip&driver=Bob",
                        content=Path(zipped).read_bytes(),
                        headers={"content-type": "application/zip"})
    assert again.status_code == 409 and "already in the sessions folder" in again.json()["detail"]


def test_the_import_route_with_no_name_leaves_the_drive_the_owners(tmp_path, monkeypatch) -> None:
    client, sessions_dir = _client(monkeypatch, tmp_path)
    source = tmp_path / "src" / "sessions"
    source.mkdir(parents=True)
    folder = _drive(source, date_utc="2026-12-02T10:00:00Z")
    zipped = export_session(folder, tmp_path / "out")["path"]
    _fresh()
    answer = client.post("/api/sessions/import?filename=own.zip",
                         content=Path(zipped).read_bytes(),
                         headers={"content-type": "application/zip"})
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["driver"] == ""
    imported = sessions_dir / body["session"]
    assert not (imported / driver.DRIVER_JSON).exists()
    assert sessions.summary(imported)["driver"] == ""


def test_the_import_route_refuses_a_name_too_long_and_writes_nothing(tmp_path, monkeypatch) -> None:
    client, sessions_dir = _client(monkeypatch, tmp_path)
    source = tmp_path / "src" / "sessions"
    source.mkdir(parents=True)
    folder = _drive(source, date_utc="2026-12-02T10:00:00Z")
    zipped = export_session(folder, tmp_path / "out")["path"]
    _fresh()
    answer = client.post("/api/sessions/import?filename=shared.zip&driver=" + "x" * 61,
                         content=Path(zipped).read_bytes(),
                         headers={"content-type": "application/zip"})
    assert answer.status_code == 400 and "at most 60" in answer.json()["detail"]
    assert sessions.list_session_folders(sessions_dir) == []


def test_an_exported_drive_carries_its_name_and_imports_back_with_it(tmp_path) -> None:
    source = tmp_path / "a" / "sessions"
    source.mkdir(parents=True)
    folder = _drive(source, date_utc="2026-12-02T10:00:00Z")
    driver.write(folder, "Alice")
    zipped = Path(export_session(folder, tmp_path / "out")["path"])
    with zipfile.ZipFile(zipped) as archive:
        names = archive.namelist()
    assert f"{folder.name}/{driver.DRIVER_JSON}" in names
    target = tmp_path / "b" / "sessions"
    target.mkdir(parents=True)
    result = import_session(zipped, target)
    assert result["driver"] == "Alice"
    assert sessions.summary(target / result["session"])["driver"] == "Alice"
    # a name given at import overrides the one the archive carried; empty keeps it
    target2 = tmp_path / "c" / "sessions"
    target2.mkdir(parents=True)
    result2 = import_session(zipped, target2, driver="Carol")
    assert result2["driver"] == "Carol"
    assert sessions.summary(target2 / result2["session"])["driver"] == "Carol"


def test_importing_a_zip_with_a_broken_name_file_is_refused_not_imported_as_the_owner(
        tmp_path) -> None:
    source = tmp_path / "a" / "sessions"
    source.mkdir(parents=True)
    folder = _drive(source, date_utc="2026-12-02T10:00:00Z")
    (folder / driver.DRIVER_JSON).write_text("{broken", encoding="utf-8")
    zipped = Path(export_session(folder, tmp_path / "out")["path"])
    target = tmp_path / "b" / "sessions"
    target.mkdir(parents=True)
    with pytest.raises(Refused) as caught:
        import_session(zipped, target)
    assert "cannot be read" in str(caught.value)
    assert sessions.list_session_folders(target) == []


def test_the_import_command_line_records_the_name(tmp_path, capsys) -> None:
    from ingest import importer

    source = tmp_path / "a" / "sessions"
    source.mkdir(parents=True)
    folder = _drive(source, date_utc="2026-12-02T10:00:00Z")
    zipped = export_session(folder, tmp_path / "out")["path"]
    target = tmp_path / "b" / "sessions"
    target.mkdir(parents=True)
    assert importer.main([str(zipped), "--sessions", str(target), "--driver", "Alice"]) == 0
    assert "Alice" in capsys.readouterr().out
    imported = sessions.list_session_folders(target)[0]
    assert sessions.summary(imported)["driver"] == "Alice"


# ------------------------------------------------------------------------------------------- pages
def test_the_import_control_asks_whose_drive_and_sends_it(tmp_path, monkeypatch) -> None:
    client, _sessions = _client(monkeypatch, tmp_path)
    for url in ("/", "/history"):
        page = client.get(url).text
        assert 'id="importdriver"' in page, f"{url} has no driver field on the import control"
        assert 'maxlength="60"' in page
        scripts, problems = script_check.split_scripts(page, url)
        assert scripts and problems == [], [str(problem) for problem in problems]
        joined = "\n".join(scripts)
        assert "importdriver" in joined and "&driver=" in joined, f"{url} never sends the driver name"


def test_history_and_the_session_header_say_whose_drive_it_is(tmp_path, monkeypatch) -> None:
    client, sessions_dir = _client(monkeypatch, tmp_path)
    owner = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z")
    alice = _drive(sessions_dir, date_utc="2026-12-02T10:00:00Z")
    driver.write(alice, "<b>Alice</b>")
    _fresh()
    history_page = client.get("/history").text
    assert "driver: &lt;b&gt;Alice&lt;/b&gt;" in history_page, "the History card does not name the driver"
    assert "<b>Alice</b>" not in history_page, "the driver name was printed as markup"
    assert "driver: &lt;b&gt;Alice&lt;/b&gt;" in client.get(f"/session/{alice.name}").text
    owner_page = client.get(f"/session/{owner.name}").text
    assert "driver:" not in owner_page, "the owner's own drive was marked with a driver"
    # the History rename control carries the name, and only History draws it
    assert "class='setdriver'" in history_page and f"data-session='{alice.name}'" in history_page
    assert "setdriver" not in client.get("/").text


def test_the_name_route_names_and_clears_a_drive(tmp_path, monkeypatch) -> None:
    client, sessions_dir = _client(monkeypatch, tmp_path)
    folder = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z")
    _fresh()
    answer = client.post(f"/api/sessions/{folder.name}/driver", json={"driver": "  Alice  "})
    assert answer.status_code == 200, answer.text
    assert answer.json()["driver"] == "Alice"
    assert sessions.summary(folder)["driver"] == "Alice"
    cleared = client.post(f"/api/sessions/{folder.name}/driver", json={"driver": ""})
    assert cleared.status_code == 200 and cleared.json()["driver"] == ""
    assert not (folder / driver.DRIVER_JSON).exists()
    assert sessions.summary(folder)["driver"] == ""
    too_long = client.post(f"/api/sessions/{folder.name}/driver", json={"driver": "y" * 61})
    assert too_long.status_code == 400 and "at most 60" in too_long.json()["detail"]
    assert client.post("/api/sessions/no-such-drive/driver", json={"driver": "Alice"}).status_code == 404
    assert client.post(f"/api/sessions/{folder.name}/driver", json={"driver": "Alice"}).status_code == 200
    assert sessions.summary(folder)["driver"] == "Alice"


def test_the_sidecar_never_touches_session_json_or_the_drive_files(tmp_path) -> None:
    base = tmp_path / "sessions"
    base.mkdir()
    folder = write_session(base, RING, laps=2, hz=20.0)
    before = {path.relative_to(folder).as_posix(): path.read_bytes()
              for path in sorted(folder.rglob("*")) if path.is_file()}
    driver.write(folder, "Alice")
    after = {path.relative_to(folder).as_posix(): path.read_bytes()
             for path in sorted(folder.rglob("*")) if path.is_file()}
    assert set(after) - set(before) == {driver.DRIVER_JSON}
    assert all(after[name] == blob for name, blob in before.items())
