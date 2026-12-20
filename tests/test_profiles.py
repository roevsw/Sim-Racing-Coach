"""Driver profiles on one PC: several drivers, histories apart, one click to switch.

What is pinned here:

* **off is today's behaviour**: with no profiles file (or profiles switched off) History lists
  every drive and names a foreign one, Career counts the owner's, the clean-up plans every drive,
  recordings carry no name and the profile bar is not drawn;
* **the list lives in the state root** (`profiles.json`): add, remove, switch and on/off round
  trip; a duplicate, a bad name or an unknown profile is refused with a sentence; a file that
  cannot be read in full is never written over, and its problem is said on the page;
* **one profile at a time on the pages**: History's list, PB card and gaps, Career's totals and
  its snapshot, the run page, the best lap, ideal lap, progress table and report of a drive all
  show that profile's drives and never compare two profiles; switching back shows the owner's (or
  the other profile's) numbers again;
* **recording carries the active profile from creation**: a new drive folder gets `driver.json`
  with the active name before its first row (both windows of one drive too); the owner and the off
  switch write none; an existing drive is never rewritten;
* **per-profile clean-up**: `thinning.plan`/`run` with a driver key touches only that profile's
  drives and keeps the name file beside them;
* **one walk per page**, scripts clean, no file paths in visible text, plain forms with labels and
  screen-reader names, and `profiles.json` travels in a backup.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from analysis import series, theory
from core import career, driver, profiles, serve, state as state_mod, thinning
from core import session as sessions
from core.contract import CANONICAL_COLUMNS
from core.session import SessionMeta
from ingest.recorder import Recorder
from ingest.synthetic import Frame, SyntheticTrack, simulate, write_session
from installer import script_check
from laps import pb

HERE = Path(__file__).resolve().parent
import sys

sys.path.insert(0, str(HERE))
from page_paths import assert_no_paths, visible_text  # noqa: E402

RING = SyntheticTrack("Own Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)

#: Three speed profiles for the fixture track, measured by `simulate`: 107.1 s, 97.7 s and 92.0 s a
#: lap. A quicker profile is genuinely quicker in its lap time and in its sectors.
SLOW = {"v_max_kmh": 200.0, "lat_g": 1.15, "accel_g": 0.4, "brake_g": 0.9}
MID = {"v_max_kmh": 240.0, "lat_g": 1.3, "accel_g": 0.5, "brake_g": 1.0}
QUICK = {}


@pytest.fixture()
def profile_state(tmp_path, monkeypatch):
    """This test's own state root: profiles.json and every cache under `<tmp>/state`."""
    root = tmp_path / "state"
    root.mkdir()
    monkeypatch.setattr(state_mod, "state_root", lambda: root)
    yield root
    _fresh()


def _fresh() -> None:
    """Every cache that holds a comparison of drives, as a delete, import or switch drops them."""
    pb.forget()
    theory.forget(memory_only=True)
    series.clear_cache()
    try:
        from core import serve_tabs

        serve_tabs._SERIES_CACHE.clear()
    except Exception:
        pass
    try:
        serve._REPORT_CACHE.clear()
    except Exception:
        pass


def _best(folder: Path) -> float:
    value = sessions.summary(folder)["best_lap_s"]
    assert isinstance(value, (int, float)), "the fixture drive has no best lap"
    return float(value)


def _drive(base: Path, *, date_utc: str, source: str = "synthetic", profile: dict | None = None,
           laps: int = 2) -> Path:
    """A real recorded synthetic drive (`Recorder`), with the date its folder name carries."""
    params = profile if profile is not None else QUICK
    rows = simulate(RING, laps=laps, hz=20.0, **params)
    meta = SessionMeta(track=RING.name, layout=RING.layout, car="F-HIT G1", car_class="F-HIT",
                       date_utc=date_utc, game="AMS2", source=source, sample_hz=20.0,
                       track_length_m=RING.length_m)
    channels = {"game": "AMS2", "source": source, "sample_hz": 20.0,
                "distance_source": "synthetic",
                "channels": {name: True for name in CANONICAL_COLUMNS[1:]}}
    recorder = Recorder(Path(base), meta, channels)
    for row in rows:
        recorder.add(Frame(t_s=row["t_s"],
                           values={key: value for key, value in row.items()
                                   if key not in ("t_s", "lap")},
                           lap=row["lap"]))
    folder = recorder.close().root
    _fresh()
    return folder


def _client(monkeypatch, tmp_path: Path, sessions_dir: Path | None = None):
    sessions_dir = sessions_dir or (tmp_path / "sessions")
    sessions_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(serve, "SESSIONS_DIR", sessions_dir)
    monkeypatch.setattr(serve, "IMPORT_STAGING", tmp_path / "staging")
    monkeypatch.setattr(serve, "_service", None)
    return TestClient(serve.app), sessions_dir


def _three(sessions_dir: Path) -> tuple[Path, Path, Path]:
    """An owner's drive, Alice's (quicker) and Bob's (middle), written through Recorder."""
    owner = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z", profile=SLOW)
    alice = _drive(sessions_dir, date_utc="2026-12-02T10:00:00Z", profile=QUICK)
    driver.write(alice, "Alice")
    bob = _drive(sessions_dir, date_utc="2026-12-03T10:00:00Z", profile=MID)
    driver.write(bob, "Bob")
    _fresh()
    return owner, alice, bob


def _on_with_alice_and_bob() -> None:
    profiles.set_enabled(True)
    profiles.add("Alice")
    profiles.add("Bob")


# ------------------------------------------------------------------------------------- the defaults
def test_without_a_profile_file_every_page_is_as_before(profile_state, tmp_path, monkeypatch) -> None:
    client, sessions_dir = _client(monkeypatch, tmp_path)
    owner, alice, bob = _three(sessions_dir)
    settings, problem = profiles.read_with_problem()
    assert problem == "" and settings["enabled"] is False and settings["profiles"] == []
    assert profiles.active_filter() is None and profiles.active_key() == ""
    assert profiles.bar("/history") == ""
    # History is today's: every drive listed, a named one marked with its driver, the owner's card
    history = client.get("/history").text
    assert owner.name in history and alice.name in history and bob.name in history
    assert "driver: Alice" in history and "driver: Bob" in history
    assert 'class="profilebar"' not in history and "Showing the drives of" not in history
    # the page still reaches the profile page by its footer link
    assert 'href="/profiles"' in history and "Driver profiles" in history
    # Career is today's: the owner's drives only, the two named drives named as left out
    summary = career.career_summary(sessions_dir)
    assert summary["totals"]["drives"] == 1
    assert summary["other_drivers"] == [alice.name, bob.name]
    # a new recording carries no name and an existing drive is not touched
    before = {path.relative_to(owner).as_posix(): path.read_bytes()
              for path in sorted(owner.rglob("*")) if path.is_file()}
    fresh = _drive(sessions_dir, date_utc="2026-12-04T10:00:00Z")
    assert not (fresh / driver.DRIVER_JSON).exists()
    after = {path.relative_to(owner).as_posix(): path.read_bytes()
             for path in sorted(owner.rglob("*")) if path.is_file()}
    assert after == before
    # the clean-up default still plans every drive on disk
    plan = thinning.plan(sessions_dir, now=datetime(2026, 12, 20), total_bytes=0)
    assert plan["rule"].startswith("drives take")
    # no profile list was invented on disk by rendering
    assert not (profile_state / profiles.PROFILES_JSON).exists()


def test_profiles_are_turned_on_from_the_page_and_the_bar_appears(profile_state, tmp_path,
                                                               monkeypatch) -> None:
    client, sessions_dir = _client(monkeypatch, tmp_path)
    _three(sessions_dir)
    book = client.get("/profiles").text
    assert "Profiles are <b>off</b>" in book and "Turn profiles on" in book
    assert 'class="profilebar"' not in client.get("/history").text
    turned_on = client.post("/profiles/settings", follow_redirects=False,
                            data={"action": "enable"})
    assert turned_on.status_code == 303 and turned_on.headers["location"].startswith(
        "/profiles?message=")
    assert "Profiles are <b>on</b>" in client.get("/profiles").text
    page = client.get("/history").text
    assert 'class="profilebar"' in page and "Owner (current)" in page
    added = client.post("/profiles/settings", follow_redirects=False,
                        data={"action": "add", "name": "Alice"})
    assert added.status_code == 303 and "Alice" in client.get(added.headers["location"]).text
    assert 'aria-label="Switch to Alice"' in client.get("/history").text
    switched = client.post("/profiles/switch", follow_redirects=False,
                           data={"name": "Alice", "next": "/profiles"})
    assert switched.status_code == 303 and switched.headers["location"] == "/profiles"
    assert profiles.active_key() == "Alice"
    assert "Alice (current)" in client.get("/profiles").text
    # off again: today's behaviour, the bar is gone, the active choice is kept for turning on
    client.post("/profiles/settings", follow_redirects=False, data={"action": "disable"})
    assert profiles.active_key() == "" and profiles.read_settings()["active"] == "Alice"
    assert 'class="profilebar"' not in client.get("/history").text


# --------------------------------------------------------------------------------- the settings file
def test_the_profile_list_round_trips_and_refuses_bad_changes(profile_state) -> None:
    assert profiles.enabled() is False
    saved = profiles.add("  Alice  ")
    assert saved["profiles"] == ["Alice"] and saved["enabled"] is False
    profiles.add("Bob")
    profiles.set_enabled(True)
    assert profiles.switch("Alice")["active"] == "Alice"
    disk = json.loads((profile_state / profiles.PROFILES_JSON).read_text(encoding="utf-8"))
    assert disk == {"v": 1, "enabled": True, "active": "Alice", "profiles": ["Alice", "Bob"]}
    assert profiles.enabled() is True and profiles.active_key() == "Alice"

    with pytest.raises(ValueError, match="already exists"):
        profiles.add("Alice")
    with pytest.raises(ValueError, match="already exists"):
        profiles.add("  Alice ")
    with pytest.raises(ValueError, match="at most 60"):
        profiles.add("x" * 61)
    with pytest.raises(ValueError, match="cannot be empty"):
        profiles.add("   ")
    with pytest.raises(ValueError, match="used for this PC"):
        profiles.add("owner")
    with pytest.raises(ValueError, match="there is no profile"):
        profiles.switch("Carol")
    assert profiles.read_settings()["active"] == "Alice", "a refused switch moved the active profile"

    removed = profiles.remove("Alice")
    assert removed["profiles"] == ["Bob"] and removed["active"] == "", \
        "removing the active profile falls back to the owner"
    assert profiles.active_key() == ""
    with pytest.raises(ValueError, match="owner is always"):
        profiles.remove("")

    profiles.set_enabled(False)
    assert profiles.enabled() is False and profiles.active_key() == ""
    assert profiles.bar("/history") == "", "off draws no bar"
    profiles.set_enabled(True)
    profiles.switch("Bob")
    assert profiles.active_key() == "Bob"


def test_a_damaged_profile_file_is_a_sentence_and_is_never_written_over(profile_state) -> None:
    path = profile_state / profiles.PROFILES_JSON
    path.write_text("{not json", encoding="utf-8")
    before = path.read_bytes()
    settings, problem = profiles.read_with_problem()
    assert problem and "could not be read" in problem
    assert settings["enabled"] is False and settings["active"] == ""
    assert profiles.active_key() == ""
    for change in (lambda: profiles.add("Alice"), lambda: profiles.switch("Alice"),
                   lambda: profiles.set_enabled(True), lambda: profiles.remove("Alice")):
        with pytest.raises(ValueError, match="nothing was changed"):
            change()
    assert path.read_bytes() == before, "a file that could not be read was written over"


def test_bad_entries_are_dropped_and_counted_and_an_unknown_active_falls_back(profile_state) -> None:
    path = profile_state / profiles.PROFILES_JSON
    path.write_text(json.dumps({"v": 1, "enabled": True, "active": "Ghost",
                                "profiles": ["Alice", 3, "", "x" * 61, "Alice"]}),
                    encoding="utf-8")
    settings, problem = profiles.read_with_problem()
    assert settings["profiles"] == ["Alice"] and settings["active"] == ""
    assert "4 profile names could not be read" in problem
    assert "active profile 'Ghost' is not in the list" in problem
    assert profiles.active_key() == "", "an unknown active profile is the owner's view, said so"
    # and a change refuses while the file holds what this build cannot keep
    with pytest.raises(ValueError, match="nothing was changed"):
        profiles.add("Bob")

    path.write_text(json.dumps({"v": 99, "enabled": True, "profiles": ["Alice"]}),
                    encoding="utf-8")
    settings, problem = profiles.read_with_problem()
    assert settings["enabled"] is False and "version 99" in problem


# ------------------------------------------------------------------------ the pages, one profile at a time
def test_switching_shows_one_profile_at_a_time_and_back(profile_state, tmp_path, monkeypatch) -> None:
    client, sessions_dir = _client(monkeypatch, tmp_path)
    owner, alice, bob = _three(sessions_dir)
    _on_with_alice_and_bob()
    alice_best, owner_best, bob_best = _best(alice), _best(owner), _best(bob)
    assert alice_best < bob_best < owner_best, "the fixture drives are not in the expected order"

    # ---- Alice, chosen through the page's own one-click form
    answer = client.post("/profiles/switch", follow_redirects=False, data={"name": "Alice", "next": "/history"})
    assert answer.status_code == 303 and answer.headers["location"] == "/history"
    assert profiles.active_key() == "Alice"
    _fresh()
    history = client.get("/history").text
    assert alice.name in history and owner.name not in history and bob.name not in history
    assert "Showing the drives of Alice only." in history
    assert serve._clock(alice_best) in history
    assert serve._clock(bob_best) not in history and serve._clock(owner_best) not in history

    # Career's own snapshot is Alice's
    assert career.refresh(sessions_dir)["built"] is True
    snapshot = career.load_snapshot(sessions_dir)
    assert snapshot is not None and snapshot["driver"] == "Alice"
    assert snapshot["summary"]["totals"]["drives"] == 1
    assert snapshot["summary"]["totals"]["laps"] == 2
    page = client.get("/career").text
    assert "Preparing the Career page" not in page
    assert "data-stat='drives'><b>1<" in page
    assert "Every drive by Alice on this PC" in page
    assert "Left out: 2 drives from other profiles." in page
    assert client.get("/career/picture.svg?picture=collection&theme=dark").status_code == 200

    # the run page lists this run's sessions of the active profile only
    class _Service:
        def state(self):
            return {"run_sessions": [owner.name, alice.name, bob.name], "recording": False,
                    "session_id": None}

    monkeypatch.setattr(serve, "_service", _Service())
    run_page = client.get("/").text
    assert alice.name in run_page and owner.name not in run_page and bob.name not in run_page
    monkeypatch.setattr(serve, "_service", None)

    # ---- Bob: his own snapshot and page
    answer = client.post("/profiles/switch", follow_redirects=False, data={"name": "Bob", "next": "/career"})
    assert answer.status_code == 303 and answer.headers["location"] == "/career"
    _fresh()
    assert career.refresh(sessions_dir)["built"] is True
    bob_snapshot = career.load_snapshot(sessions_dir)
    assert bob_snapshot is not None and bob_snapshot["driver"] == "Bob"
    assert bob_snapshot["summary"]["totals"]["drives"] == 1
    assert serve._clock(bob_best) in client.get("/history").text
    assert alice.name not in client.get("/history").text

    # ---- the owner: the unnamed drive only
    answer = client.post("/profiles/switch", follow_redirects=False, data={"name": "", "next": "/history"})
    assert answer.status_code == 303 and answer.headers["location"] == "/history"
    assert profiles.active_key() == ""
    _fresh()
    owner_history = client.get("/history").text
    assert owner.name in owner_history and alice.name not in owner_history
    assert bob.name not in owner_history
    assert "Showing the drives of" not in owner_history
    assert career.refresh(sessions_dir)["built"] is True
    owner_snapshot = career.load_snapshot(sessions_dir)
    assert owner_snapshot is not None and owner_snapshot["driver"] == ""
    assert owner_snapshot["summary"]["totals"]["drives"] == 1

    # ---- back to Alice: her kept snapshot answers at once, no rebuild
    client.post("/profiles/switch", follow_redirects=False, data={"name": "Alice", "next": "/history"})
    _fresh()
    assert career.refresh(sessions_dir)["built"] is False, "switching back rebuilt Alice's snapshot"
    assert serve._clock(alice_best) in client.get("/history").text
    # two profiles' snapshots live side by side
    cache = state_mod.cache_directory("career")
    assert (cache / "pool.json").is_file() and (cache / career.snapshot_file("Alice")).is_file()
    assert (cache / career.snapshot_file("Bob")).is_file()
    assert career.snapshot_file("Alice") != career.snapshot_file("Bob")


def test_switching_and_editing_profiles_rewrites_no_existing_drive(profile_state, tmp_path,
                                                                  monkeypatch) -> None:
    client, sessions_dir = _client(monkeypatch, tmp_path)
    owner, alice, bob = _three(sessions_dir)
    _on_with_alice_and_bob()
    before = {str(path.relative_to(sessions_dir)): path.read_bytes()
              for path in sorted(sessions_dir.rglob("*")) if path.is_file()}
    for data in ({"name": "Alice", "next": "/history"}, {"name": "Bob", "next": "/"},
                 {"name": "", "next": "/history"}):
        client.post("/profiles/switch", follow_redirects=False, data=data)
    client.post("/profiles/settings", follow_redirects=False, data={"action": "add", "name": "Carol"})
    client.post("/profiles/settings", follow_redirects=False, data={"action": "remove", "name": "Alice"})
    client.post("/profiles/settings", follow_redirects=False, data={"action": "disable"})
    client.post("/profiles/settings", follow_redirects=False, data={"action": "enable"})
    after = {str(path.relative_to(sessions_dir)): path.read_bytes()
             for path in sorted(sessions_dir.rglob("*")) if path.is_file()}
    assert after == before, "switching or editing profiles changed a drive folder"


def test_a_second_driver_never_enters_this_profiles_best_ideal_progress_or_report(
        profile_state, tmp_path, monkeypatch) -> None:
    client, sessions_dir = _client(monkeypatch, tmp_path)
    owner = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z", profile=QUICK)  # quickest
    alice_slow = _drive(sessions_dir, date_utc="2026-12-02T10:00:00Z", profile=SLOW)
    driver.write(alice_slow, "Alice")
    alice_fast = _drive(sessions_dir, date_utc="2026-12-03T10:00:00Z", profile=MID)
    driver.write(alice_fast, "Alice")
    bob = _drive(sessions_dir, date_utc="2026-12-04T10:00:00Z", profile=MID)
    driver.write(bob, "Bob")
    _fresh()
    _on_with_alice_and_bob()
    profiles.switch("Alice")
    _fresh()
    folders = sessions.list_session_folders(sessions_dir)
    owner_best, slow_best, fast_best, bob_best = (_best(owner), _best(alice_slow),
                                                  _best(alice_fast), _best(bob))
    assert owner_best < fast_best and slow_best > fast_best

    # the all-time best and the History card of Alice's slow drive are Alice's own
    best = pb.personal_best(alice_slow, folders=folders)
    assert best is not None and best.folder == alice_fast and best.driver == "Alice"
    assert best.time_s == fast_best
    cards = pb.personal_bests(folders, driver="Alice")
    assert [card.session_id for card in cards] == [alice_fast.name]
    assert pb.personal_bests(folders, driver="")[0].session_id == owner.name
    # the ideal lap and the progress table read Alice's drives only
    ideal = theory.theoretical_best(alice_slow, folders=folders)
    assert ideal is not None and ideal.time_s == pytest.approx(fast_best, abs=0.05)
    assert {str(sector.folder) for sector in ideal.sectors} <= {str(alice_slow), str(alice_fast)}
    progress = series.progress_series(alice_slow, sessions_dir=sessions_dir)
    assert {mark["session"] for mark in progress.marks} == {alice_slow.name, alice_fast.name}

    # the report page prints Alice's best, not the owner's quicker lap, and its progress table is
    # Alice's alone
    report = client.get(f"/session/{alice_slow.name}?tab=report").text
    pbline = report[report.index("<p class='pbline'>"):]
    pbline = pbline[:pbline.index("</p>")]
    assert serve._clock(fast_best) in pbline
    assert f"/session/{alice_fast.name}?lap=" in pbline
    assert owner.name not in pbline and bob.name not in pbline
    session_tab = client.get(f"/session/{alice_slow.name}?tab=session").text
    table = session_tab[session_tab.index("<table id='progress'>"):]
    table = table[:table.index("</table>")]
    assert alice_slow.name in table and alice_fast.name in table
    assert owner.name not in table and bob.name not in table
    # the friend's-lap choice on that page is another profile's lap, never Alice's own other drive
    report_obj = serve.analysis_report(alice_slow.name)
    friend, trace, control = serve._friend_page_parts(report_obj, alice_slow,
                                                      alice_slow.name, "/next")
    assert friend is None and trace is None
    assert alice_fast.name not in control, "the profile's own drive was offered as a friend's lap"
    assert owner.name in control or bob.name in control


# ---------------------------------------------------------------------------- recording carries a name
def test_a_new_recording_gets_the_active_profile_beside_it_at_creation(profile_state, tmp_path) -> None:
    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    owner_before = _drive(sessions_dir, date_utc="2026-12-01T10:00:00Z")
    _on_with_alice_and_bob()
    profiles.switch("Alice")

    alice = _drive(sessions_dir, date_utc="2026-12-02T10:00:00Z")
    assert json.loads((alice / driver.DRIVER_JSON).read_text(encoding="utf-8")) \
        == {"v": 1, "driver": "Alice"}
    meta = json.loads((alice / "session.json").read_text(encoding="utf-8"))
    assert "driver" not in meta, "the name was written into session.json"
    assert sessions.summary(alice)["driver"] == "Alice"
    assert not (owner_before / driver.DRIVER_JSON).exists(), "an existing drive was named"
    assert sessions.summary(owner_before)["driver"] == ""

    # both windows of one drive carry the same name and still pair as one drive
    native = _drive(sessions_dir, date_utc="2026-12-03T10:00:00Z", source="native", laps=3)
    simhub = _drive(sessions_dir, date_utc="2026-12-03T10:00:02Z", source="simhub", laps=3)
    assert driver.key(native) == driver.key(simhub) == "Alice"
    _fresh()
    assert pb.drive_pair(simhub, native).paired is True

    # another profile's next drive is theirs; Alice's drive keeps its name
    profiles.switch("Bob")
    bob = _drive(sessions_dir, date_utc="2026-12-04T10:00:00Z")
    assert driver.key(bob) == "Bob" and driver.key(alice) == "Alice"

    # the owner's next drive carries no file
    profiles.switch("")
    owner_next = _drive(sessions_dir, date_utc="2026-12-05T10:00:00Z")
    assert not (owner_next / driver.DRIVER_JSON).exists()

    # profiles off: a named active profile writes nothing (today's behaviour)
    profiles.switch("Alice")
    profiles.set_enabled(False)
    off_drive = _drive(sessions_dir, date_utc="2026-12-06T10:00:00Z")
    assert not (off_drive / driver.DRIVER_JSON).exists()

    # and the helper itself refuses an existing drive, naming why
    profiles.set_enabled(True)
    profiles.switch("Alice")
    session_bytes = (owner_before / "session.json").read_bytes()
    written, problem = profiles.name_new_drive(owner_before)
    assert written == "" and "already holds a drive" in problem
    assert not (owner_before / driver.DRIVER_JSON).exists()
    assert (owner_before / "session.json").read_bytes() == session_bytes
    with pytest.raises(FileExistsError):
        driver.write_new(owner_before, "Alice")


# -------------------------------------------------------------------------------------- failures
def test_an_unreadable_name_file_is_in_no_profiles_history_and_the_page_says_so(
        profile_state, tmp_path, monkeypatch) -> None:
    client, sessions_dir = _client(monkeypatch, tmp_path)
    owner, alice, bob = _three(sessions_dir)
    broken = _drive(sessions_dir, date_utc="2026-12-05T10:00:00Z", profile=QUICK)
    (broken / driver.DRIVER_JSON).write_text("{broken", encoding="utf-8")
    _fresh()
    _on_with_alice_and_bob()
    profiles.switch("Alice")
    _fresh()
    page = client.get("/history").text
    assert broken.name not in page, "a drive with an unreadable name entered Alice's History"
    assert alice.name in page
    profiles.switch("")
    _fresh()
    owner_page = client.get("/history").text
    assert broken.name not in owner_page and owner.name in owner_page
    assert driver.unreadable(driver.key(broken))
    book = client.get("/profiles").text
    assert "1 drive have a name file that cannot be read" in book or \
        "1 drive has a name file that cannot be read" in book

    # a damaged profile file is said on every page and on the profiles page, never hidden
    (profile_state / profiles.PROFILES_JSON).write_text("{damaged", encoding="utf-8")
    for url in ("/history", "/profiles", "/"):
        answer = client.get(url)
        assert answer.status_code == 200
        assert "driver profiles file could not be read" in answer.text, url
    refused = client.post("/profiles/settings", follow_redirects=False, data={"action": "add", "name": "Carol"})
    assert refused.status_code == 303 and "error=" in refused.headers["location"]
    assert "nothing was changed" in client.get(refused.headers["location"]).text


# ------------------------------------------------------------------------------------ clean-up
def test_clean_up_per_profile_touches_only_that_profiles_drives(profile_state, tmp_path) -> None:
    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    drives = {}
    for who, date_utc in (("", "2025-01-01T10:00:00Z"), ("Alice", "2025-01-02T10:00:00Z"),
                          ("Bob", "2025-01-03T10:00:00Z")):
        folder = _drive(sessions_dir, date_utc=date_utc, laps=3)
        if who:
            driver.write(folder, who)
        meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
        for lap in meta["laps"]:
            if lap["number"] == 2:
                lap["valid"] = False
                lap["reason"] = "track_limits"
        (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
        drives[who] = folder
    _fresh()

    plan = thinning.plan(sessions_dir, now=datetime(2026, 12, 20), total_bytes=0, driver="Alice")
    assert [Path(item["folder"]).name for item in plan["todo"]] == [drives["Alice"].name]
    result = thinning.run(sessions_dir, now=datetime(2026, 12, 20), total_bytes=0,
                          state_dir=profile_state, backups=tmp_path / "backups", driver="Alice")
    assert [item["drive"] for item in result["done"]] == [drives["Alice"].name]
    alice_laps = [lap["number"] for lap in
                  json.loads((drives["Alice"] / "session.json").read_text(encoding="utf-8"))["laps"]]
    owner_laps = [lap["number"] for lap in
                  json.loads((drives[""] / "session.json").read_text(encoding="utf-8"))["laps"]]
    assert 2 not in alice_laps, "Alice's invalid lap was not cleaned"
    assert 2 in owner_laps, "the owner's drive was cleaned while Alice was the profile"
    assert driver.key(drives["Alice"]) == "Alice", "the clean-up lost the drive's profile name"
    # the owner's own clean-up leaves Alice's and Bob's drives alone too
    owner_plan = thinning.plan(sessions_dir, now=datetime(2026, 12, 20), total_bytes=0, driver="")
    assert [Path(item["folder"]).name for item in owner_plan["todo"]] == [drives[""].name]
    # profiles off (no filter) is today's rule: every drive on disk
    everyone = thinning.plan(sessions_dir, now=datetime(2026, 12, 20), total_bytes=0)
    assert sorted(Path(item["folder"]).name for item in everyone["todo"]) == sorted(
        [drives[""].name, drives["Bob"].name])       # Alice's was cleaned above


# ------------------------------------------------------------------------------- one walk and pages
def test_each_page_takes_one_walk_of_the_sessions_folder(profile_state, tmp_path, monkeypatch) -> None:
    client, sessions_dir = _client(monkeypatch, tmp_path)
    _three(sessions_dir)
    _on_with_alice_and_bob()
    profiles.switch("Alice")
    _fresh()
    career.refresh(sessions_dir)
    calls: list[str] = []
    real = sessions._folders_on_disk

    def counting(base):
        calls.append(str(base))
        return real(base)

    monkeypatch.setattr(sessions, "_folders_on_disk", counting)
    for url in ("/history", "/profiles", "/career", "/"):
        calls.clear()
        answer = client.get(url)
        assert answer.status_code == 200
        assert len(calls) == 1, f"{url} walked the sessions folder {len(calls)} time(s)"


def test_the_profiles_page_and_bar_are_plain_accessible_forms_and_pass_the_script_gate(
        profile_state, tmp_path, monkeypatch) -> None:
    client, sessions_dir = _client(monkeypatch, tmp_path)
    _three(sessions_dir)
    _on_with_alice_and_bob()
    profiles.switch("Alice")
    _fresh()
    career.refresh(sessions_dir)
    pages = {url: client.get(url).text for url in
             ("/", "/history", "/profiles", "/career")}
    session = sessions.list_session_folders(sessions_dir)[0]
    pages[f"/session/{session.name}?tab=lines"] = client.get(
        f"/session/{session.name}?tab=lines").text
    for url, page in pages.items():
        assert 'aria-label="Driver profile"' in page, url
        assert "Alice (current)" in page, url
        assert 'aria-label="Switch to Owner"' in page, url
        scripts, problems = script_check.split_scripts(page, url)
        assert problems == [], [str(problem) for problem in problems]
        assert_no_paths(visible_text(page), url)
    # the bar returns to the page the driver was on, query included
    history = pages["/history"]
    assert 'name="next" value="/history"' in history
    lines_url = next(url for url in pages if url.startswith("/session/"))
    assert f'name="next" value="{lines_url.replace("&", "&amp;")}"' in pages[lines_url], \
        "the Lines page's profile form lost its return address"

    book = pages["/profiles"]
    assert 'for="profilename"' in book and 'maxlength="60"' in book
    assert 'aria-label="Switch to Bob"' in book and 'aria-label="Remove Bob from the list"' in book
    assert "Turn profiles off" in book and "current" in book
    assert ".profilebar" in book and "@media (max-width: 600px)" in book
    # the /profiles form's actions work without scripts, with a sentence on a refused change
    added = client.post("/profiles/settings", follow_redirects=False, data={"action": "add", "name": "Carol"})
    assert added.status_code == 303 and added.headers["location"].startswith("/profiles?message=")
    assert "Carol" in client.get(added.headers["location"]).text
    duplicate = client.post("/profiles/settings", follow_redirects=False, data={"action": "add", "name": "Alice"})
    assert duplicate.status_code == 303 and "error=" in duplicate.headers["location"]
    assert "already exists" in client.get(duplicate.headers["location"]).text
    bad_next = client.post("/profiles/switch", follow_redirects=False, data={"name": "Bob", "next": "https://example.com/"})
    assert bad_next.status_code == 303 and bad_next.headers["location"] == "/"
    assert profiles.active_key() == "Bob"


def test_profiles_json_travels_in_a_backup(profile_state, tmp_path) -> None:
    from core import backup

    assert profiles.PROFILES_JSON in backup.SETTINGS_FILES
    profiles.set_enabled(True)
    profiles.add("Alice")
    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    result = backup.backup_everything(sessions_dir, profile_state, out_dir=tmp_path / "out")
    import zipfile

    with zipfile.ZipFile(result["path"]) as archive:
        assert profiles.PROFILES_JSON in archive.namelist()
        saved = json.loads(archive.read(profiles.PROFILES_JSON).decode("utf-8"))
    assert saved["profiles"] == ["Alice"] and saved["enabled"] is True
