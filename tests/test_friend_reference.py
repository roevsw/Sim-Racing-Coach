"""A friend's lap as the reference in Graphs, Lines and the overlay.

A drive imported with another driver's name (`driver.json`, `core.driver`) stays out of the owner's
best lap, ideal lap, progress table and clean-up. This feature is the driver's explicit choice of
one whole valid timed lap of such a drive as the reference the graphs, the lines and the overlay
measure against:

* **the choice** is kept per car, track and layout in `friend-reference.json` in the app's state
  root (never in a drive's `session.json`), can be cleared, and a missing or unreadable lap is a
  sentence on the page rather than a silent swap to another lap;
* **Graphs** measures the time gap and the comparison traces against the friend's lap, draws the
  friend's lap as one more line named by its driver and lap, and measures the corner breakdown
  against it;
* **Lines** draws the friend's line on the map and measures every ticked lap's offset, the coloured
  gain map and the replay against it;
* **the overlay** carries `reference.kind == "friend_lap"` and the friend's lap as its reference;
* **the owner's numbers do not move**: the same `laps.pb`, `analysis.theory`, `analysis.series` and
  `core.thinning` answers before and after the choice, and no byte of the owner's drive changes.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from analysis import charts, series, theory, timeloss
from core import driver, friend_reference, overlay_feed, serve, thinning
from core import session as sessions
from core.contract import CANONICAL_COLUMNS
from core.session import SessionMeta
from ingest.recorder import Recorder
from ingest.synthetic import Frame, SyntheticTrack, simulate
from laps import pb

from real_drives import drive

RING = SyntheticTrack("Own Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)
OTHER = SyntheticTrack("Other Ring", "GP", 3_800.0, 3, corners=6, corner_radius_m=20.0)

#: Three speed profiles: the quick one is several seconds a lap faster than the slow one.
SLOW = {"v_max_kmh": 200.0, "lat_g": 1.15, "accel_g": 0.4, "brake_g": 0.9}
MID = {"v_max_kmh": 240.0, "lat_g": 1.3, "accel_g": 0.5, "brake_g": 1.0}
QUICK = {}

NATIVE = "2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3-2"


def _drive(base: Path, *, date_utc: str, profile: dict | None = QUICK, laps: int = 2,
           track: SyntheticTrack = RING, spin_lap: int | None = None) -> Path:
    """A real recorded synthetic drive (`Recorder`), with the date its folder name carries."""
    params = profile if profile is not None else QUICK
    rows = simulate(track, laps=laps, hz=20.0, spin_lap=spin_lap, **params)
    meta = SessionMeta(track=track.name, layout=track.layout, car="F-HIT G1", car_class="F-HIT",
                       date_utc=date_utc, game="AMS2", source="synthetic", sample_hz=20.0,
                       track_length_m=track.length_m)
    channels = {"game": "AMS2", "source": "synthetic", "sample_hz": 20.0,
                "distance_source": "synthetic",
                "channels": {name: True for name in CANONICAL_COLUMNS[1:]}}
    recorder = Recorder(Path(base), meta, channels)
    for row in rows:
        recorder.add(Frame(t_s=row["t_s"],
                           values={key: value for key, value in row.items()
                                   if key not in ("t_s", "lap")},
                           lap=row["lap"]))
    return recorder.close().root


def _fresh() -> None:
    pb.forget()
    theory.forget(memory_only=True)
    series.clear_cache()
    timeloss.clear_caches()
    serve._REPORT_CACHE.clear()
    try:
        from core import serve_tabs

        serve_tabs._SERIES_CACHE.clear()
    except Exception:
        pass


@pytest.fixture()
def ready(tmp_path, monkeypatch):
    """A sessions folder with the owner's slow drive and Alice's quicker drive, and a state root."""
    base = tmp_path / "sessions"
    base.mkdir()
    owner = _drive(base, date_utc="2026-12-01T10:00:00Z", profile=SLOW, laps=2)
    alice = _drive(base, date_utc="2026-12-01T11:00:00Z", profile=QUICK, laps=2)
    driver.write(alice, "Alice")
    settings = tmp_path / "friend-reference.json"
    monkeypatch.setattr(friend_reference, "settings_path", lambda: settings)
    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve, "_service", None)
    _fresh()
    yield base, owner, alice, settings
    _fresh()


@pytest.fixture()
def client(ready):
    return TestClient(serve.app)


def _payload(page: str, name: str) -> dict:
    import re

    match = re.search(r"const " + name + r" = (\{.*?\});", page, re.S)
    assert match, f"the page carries no {name} payload"
    return json.loads(match.group(1))


def _best_lap(folder: Path) -> dict:
    """The first whole valid timed lap of a friend's drive, through `laps.pb.qualifying`."""
    answer = sessions.summary(folder)
    rows = pb.qualifying(answer)
    assert rows, f"{folder.name} has no qualifying lap"
    return rows[0]


def _state(folder: Path, *, dist: float = 2000.0, clock: float = 20.0) -> dict:
    return {"recording": True, "connected": True, "paused": False, "in_pit": False,
            "session_id": folder.name, "message": "", "error": None,
            "live": {"lap": 2, "lap_dist_m": dist, "lap_time_s": clock, "speed_kmh": 150.0}}


def _copy_drive(source: Path, base: Path, name: str, numbers: list[int], date_utc: str) -> Path:
    """A drive folder holding only some laps of `source`, with `session.json` saying the same."""
    target = base / name
    (target / "laps").mkdir(parents=True)
    for number in numbers:
        shutil.copy2(source / "laps" / f"lap_{number:03d}.colz", target / "laps")
    meta = json.loads((source / "session.json").read_text(encoding="utf-8"))
    meta["laps"] = [row for row in meta["laps"] if int(row["number"]) in set(numbers)]
    meta["date_utc"] = date_utc
    (target / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return target


def _real_drives() -> tuple[Path, Path]:
    """The 12 December native and SimHub recordings, or a skip saying they are not here."""
    native = Path(drive(NATIVE))
    simhub = native.parent / NATIVE[:-2]
    if not (native / "session.json").is_file() or not (simhub / "session.json").is_file():
        pytest.skip("the 12 December native and SimHub recordings are not both on this PC here")
    return native, simhub


def _real_sessions(tmp_path: Path, monkeypatch, owner_source: Path,
                   friend_source: Path) -> tuple[Path, Path, Path]:
    """`tmp` sessions with the owner's laps 5 and 7 and Alice's lap 2 from the two recordings."""
    base = tmp_path / "sessions"
    base.mkdir()
    owner = _copy_drive(owner_source, base,
                        "2026-12-12_0900_ams2_nurburgring-2020_formula-hitech-gen1-model3",
                        [5, 7], "2026-12-12T09:00:00Z")
    friend = _copy_drive(friend_source, base,
                         "2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3",
                         [2], "2026-12-12T03:35:00Z")
    driver.write(friend, "Alice")
    settings = tmp_path / "friend-reference.json"
    monkeypatch.setattr(friend_reference, "settings_path", lambda: settings)
    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve, "_service", None)
    _fresh()
    identity = friend_reference.identity_of(sessions.summary(owner))
    friend_reference.write_choice(*identity, friend.name, 2, "Alice")
    return base, owner, friend


# ------------------------------------------------------------------------------- the settings file
def test_the_choice_is_per_car_track_layout_in_the_state_root_and_never_in_a_drive(ready) -> None:
    base, owner, alice, settings = ready
    assert settings.parent == base.parent and settings.name == "friend-reference.json"
    assert friend_reference.read_settings() == friend_reference.Settings({})

    saved = friend_reference.write_choice("F-HIT G1", "Own Ring", "GP", alice.name, 2, "Alice")
    assert saved == friend_reference.Choice(folder=alice.name, lap=2, driver="Alice")
    assert settings.is_file() and settings.parent.name != alice.name
    assert not (alice / "session.json").read_text(encoding="utf-8").count("friend")
    choice, problem = friend_reference.choice_for("F-HIT G1", "Own Ring", "GP")
    assert choice == saved and problem is None
    assert friend_reference.choice_for("F-HIT G1", "Own Ring", "Other")[0] is None
    assert friend_reference.choice_for("Another Car", "Own Ring", "GP")[0] is None

    friend_reference.write_choice("F-HIT G1", "Other Ring", "GP", "other-drive", 4, "Bob")
    assert friend_reference.choice_for("F-HIT G1", "Own Ring", "GP")[0] == saved
    assert friend_reference.clear_choice("F-HIT G1", "Own Ring", "GP") is True
    assert friend_reference.choice_for("F-HIT G1", "Own Ring", "GP")[0] is None
    assert friend_reference.choice_for("F-HIT G1", "Other Ring", "GP")[0].folder == "other-drive"
    assert friend_reference.clear_choice("F-HIT G1", "Own Ring", "GP") is False

    for bad in ({"folder": "../escape", "lap": 1}, {"folder": "ok", "lap": 0},
                {"folder": "", "lap": 1}):
        with pytest.raises(ValueError):
            friend_reference.write_choice("F-HIT G1", "Own Ring", "GP", **bad)
    with pytest.raises(ValueError):
        friend_reference.write_choice("", "Own Ring", "GP", "ok", 1)

    settings.write_text("{not json", encoding="utf-8")
    broken = friend_reference.read_settings()
    assert broken.choices == {} and "not JSON" in (broken.problem or "")
    settings.write_text(json.dumps({"v": 99, "choices": []}), encoding="utf-8")
    wrong = friend_reference.read_settings()
    assert wrong.choices == {} and "version 99" in (wrong.problem or "")


# ------------------------------------------------------------------------------ the pool's laps
def test_candidates_are_only_other_drivers_whole_valid_timed_laps(tmp_path) -> None:
    base = tmp_path / "sessions"
    base.mkdir()
    owner = _drive(base, date_utc="2026-12-01T10:00:00Z", profile=SLOW, laps=2)
    alice = _drive(base, date_utc="2026-12-01T11:00:00Z", profile=QUICK, laps=3, spin_lap=3)
    driver.write(alice, "Alice")
    bob = _drive(base, date_utc="2026-12-01T12:00:00Z", profile=MID, laps=2)
    driver.write(bob, "Bob")
    other = _drive(base, date_utc="2026-12-01T13:00:00Z", profile=QUICK, laps=2, track=OTHER)
    driver.write(other, "Bob")
    broken = _drive(base, date_utc="2026-12-01T14:00:00Z", profile=QUICK, laps=2)
    (broken / driver.DRIVER_JSON).write_text("{oops", encoding="utf-8")
    _fresh()

    owner_summary = sessions.summary(owner)
    identity = friend_reference.identity_of(owner_summary)
    folders = sessions.list_session_folders(base)
    found = friend_reference.candidates(folders, identity)
    assert found, "no friend's lap was offered"
    assert {item["driver"] for item in found} == {"Alice", "Bob"}
    assert all(item["folder"] != owner.name for item in found), "the owner's drive was offered"
    assert all(item["folder"] != broken.name for item in found), "an unreadable name was offered"
    assert all(item["folder"] != other.name for item in found), "another track's drive was offered"
    # Alice's spun lap 3 is invalid: only her whole valid timed lap(s) are offered
    alice_rows = pb.qualifying(sessions.summary(alice))
    assert sorted(row["number"] for row in alice_rows) == [1, 2]
    assert sorted(item["lap"] for item in found if item["driver"] == "Alice") == [1, 2]
    for item in found:
        assert item["value"] == f"{item['folder']}|{item['lap']}"
        assert item["driver"] in item["label"] and f"lap {item['lap']}" in item["label"]


# ------------------------------------------------------------------------------- the sentences
def test_a_missing_or_unreadable_friend_lap_is_a_sentence(ready) -> None:
    base, owner, alice, settings = ready
    identity = friend_reference.identity_of(sessions.summary(owner))
    row = _best_lap(alice)
    choice = friend_reference.Choice(folder=alice.name, lap=int(row["number"]), driver="Alice")

    friend, why = friend_reference.resolve(choice, sessions_dir=base, identity=identity)
    assert friend is not None and why == ""
    assert friend.time_s == pytest.approx(float(row["time_s"]), abs=0.001)
    trace, why = friend_reference.read_trace(friend)
    assert trace is not None and why == "" and len(trace.s) >= 2

    # no choice at all says so, and a different car or track is a sentence too
    none, why = friend_reference.resolve(None, sessions_dir=base, identity=identity)
    assert none is None and "no friend's lap is chosen" in why
    wrong, why = friend_reference.resolve(choice, sessions_dir=base,
                                         identity=("Other", "Ring", "GP"))
    assert wrong is None and "not Other Ring GP" in why

    # the name file is gone: the drive is the owner's now, so the choice is refused
    held = (alice / driver.DRIVER_JSON).read_text(encoding="utf-8")
    (alice / driver.DRIVER_JSON).unlink()
    missing, why = friend_reference.resolve(choice, sessions_dir=base, identity=identity)
    assert missing is None and "your own drive" in why
    (alice / driver.DRIVER_JSON).write_text(held, encoding="utf-8")
    driver._MEMO.clear()

    # the lap is no longer a whole valid timed lap
    record = json.loads((alice / "session.json").read_text(encoding="utf-8"))
    for item in record["laps"]:
        if int(item["number"]) == int(row["number"]):
            item.update({"valid": False, "reason": "track_limits"})
    (alice / "session.json").write_text(json.dumps(record), encoding="utf-8")
    _fresh()
    invalid, why = friend_reference.resolve(choice, sessions_dir=base, identity=identity)
    assert invalid is None and "no longer a whole valid timed lap" in why
    record = json.loads((alice / "session.json").read_text(encoding="utf-8"))
    for item in record["laps"]:
        if int(item["number"]) == int(row["number"]):
            item.update({"valid": True, "reason": None})
    (alice / "session.json").write_text(json.dumps(record), encoding="utf-8")
    _fresh()

    # the lap file is gone
    lap_file = next(path for path in (alice / "laps").iterdir()
                    if "".join(ch for ch in path.stem if ch.isdigit()).lstrip("0") == str(row["number"]))
    held_bytes = lap_file.read_bytes()
    lap_file.unlink()
    _fresh()
    no_file, why = friend_reference.resolve(choice, sessions_dir=base, identity=identity)
    assert no_file is None and "has no lap file on disk" in why
    lap_file.write_bytes(held_bytes)
    _fresh()

    # the lap file cannot be read
    lap_file.write_bytes(b"not a lap file at all\n")
    _fresh()
    broken_row = _best_lap(alice) if pb.qualifying(sessions.summary(alice)) else None
    if broken_row is not None:
        broken = friend_reference.FriendLap(
            folder=alice, lap=int(row["number"]), driver="Alice",
            session_id=alice.name, time_s=float(row["time_s"]),
            date_utc="2026-12-01T11:00:00Z", conditions={}, source="synthetic", row=dict(row))
        trace, why = friend_reference.read_trace(broken)
        assert trace is None and why, "an unreadable lap file was accepted as a trace"
    lap_file.write_bytes(held_bytes)

    # the drive is gone
    shutil.rmtree(alice)
    _fresh()
    gone, why = friend_reference.resolve(choice, sessions_dir=base, identity=identity)
    assert gone is None and "no longer in the sessions folder" in why


# ------------------------------------------------------------------- Graphs, Lines and the overlay
def test_the_friend_reference_measures_graphs_lines_and_the_overlay_and_leaves_the_owner_alone(
        client, ready) -> None:
    base, owner, alice, settings = ready
    row = _best_lap(alice)
    alice_lap = int(row["number"])
    alice_time = float(row["time_s"])
    identity = friend_reference.identity_of(sessions.summary(owner))
    folders = sessions.list_session_folders(base)

    def owner_numbers() -> dict:
        _fresh()
        reality = theory.family(owner, folders)
        return {
            "best": pb.personal_best(owner, folders=folders).time_s,
            "cards": [(card.session_id, card.time_s) for card in pb.personal_bests(folders)],
            "ideal": theory.theoretical_best(owner, folders=reality).time_s,
            "progress": [mark["session"]
                         for mark in series.progress_series(owner, sessions_dir=base).marks],
            "thin": [(Path(item["folder"]).name, item["laps"])
                     for item in thinning.plan(base, now=datetime(2026, 12, 20),
                                               total_bytes=0)["todo"]],
            "bytes": (owner / "session.json").read_bytes(),
        }

    before = owner_numbers()
    assert alice_time < before["best"], "the fixture's friend lap is not quicker than the owner's"

    # the page's own form saves the choice; it posts back to the same tab
    answer = client.post("/api/friend-reference",
                         data={"session": owner.name, "choice": f"{alice.name}|{alice_lap}",
                               "next": f"/session/{owner.name}?tab=lines"},
                         follow_redirects=False)
    assert answer.status_code == 303, answer.text
    assert answer.headers["location"] == f"/session/{owner.name}?tab=lines"
    choice, problem = friend_reference.choice_for(*identity)
    assert problem is None and choice is not None
    assert (choice.folder, choice.lap, choice.driver) == (alice.name, alice_lap, "Alice")
    assert not (owner / "session.json").read_bytes().decode("utf-8").count("Alice")
    assert (owner / "session.json").read_bytes() == before["bytes"], \
        "choosing a reference wrote into the owner's drive"

    after = owner_numbers()
    assert after == before, "the friend's reference moved the owner's numbers"

    # ---- Graphs: the traces are measured against the friend's lap, which is drawn and named
    graph_page = client.get(f"/session/{owner.name}?tab=graphs").text
    assert "action='/api/friend-reference'" in graph_page and "Alice" in graph_page
    assert "Use this lap" in graph_page and "do not change" in graph_page
    data = _payload(graph_page, "DATA")
    assert data["reference_foreign"] is True
    assert data["reference_name"] == f"Alice's lap {alice_lap}"
    friend_entries = [entry for entry in data["laps"] if entry.get("friend")]
    assert len(friend_entries) == 1, data["laps"]
    entry = friend_entries[0]
    assert entry["key"] == f"friend:{alice.name}:{alice_lap}"
    assert entry["name"] == f"Alice's lap {alice_lap}"
    assert entry["time_s"] == pytest.approx(alice_time, abs=0.001)
    assert entry["delta_s"] and all(value == 0.0 for value in entry["delta_s"] if value is not None)
    own_entries = [item for item in data["laps"] if not item.get("friend")]
    assert own_entries and any(any(value not in (None, 0.0) for value in item["delta_s"])
                               for item in own_entries), "no gap was measured against the friend"
    # the gap really is the friend's clock subtracted from the owner's, at the same distance
    friend_trace, _why = friend_reference.read_trace(friend_reference.FriendLap(
        folder=alice, lap=alice_lap, driver="Alice", session_id=alice.name, time_s=alice_time,
        date_utc="2026-12-01T11:00:00Z", conditions={}, source="synthetic", row=dict(row)))
    own_traces, _ref, _furthest = charts._load(owner, [own_entries[0]["number"]])
    own = next(trace for trace in own_traces if trace.number == own_entries[0]["number"])
    grid = charts._grid(own)
    expected = charts._delta(own, friend_trace, grid)
    assert own_entries[0]["delta_s"] == expected
    assert "measured against your friend&#x27;s lap (" in graph_page, \
        "the corner breakdown was not measured against the friend's lap"

    # ---- Lines: the friend's line is drawn, offsets and the gain map are measured against it
    line_page = client.get(f"/session/{owner.name}?tab=lines").text
    lines = _payload(line_page, "LINES")
    assert lines["reference_foreign"] is True
    assert lines["reference_key"] == f"friend:{alice.name}:{alice_lap}"
    assert lines["reference_name"] == f"Alice's lap {alice_lap}"
    line_friend = [item for item in lines["laps"] if item.get("friend")]
    assert len(line_friend) == 1 and line_friend[0]["key"] == f"friend:{alice.name}:{alice_lap}"
    assert any(value is not None for value in line_friend[0]["x_m"])
    assert line_friend[0]["offset_m"] and all(
        value in (None, 0.0) for value in line_friend[0]["offset_m"])
    own_line = next(item for item in lines["laps"] if not item.get("friend"))
    expected_lines = charts.lines(owner, [own_line["number"]], reference_trace=friend_trace)
    assert own_line["offset_m"] == expected_lines["laps"][0]["offset_m"]
    assert f"Alice's lap {alice_lap}" in line_page
    gain = _payload(line_page, "GAIN")
    assert gain.get("reference_name") == f"Alice's lap {alice_lap}"
    assert f"Time gained and lost — lap {own_line['number']} against Alice's lap {alice_lap}" \
        in line_page
    replay = _payload(line_page, "REPLAY")
    friend_dot = [item for item in replay["laps"] if item.get("friend")]
    assert len(friend_dot) == 1 and friend_dot[0]["name"] == f"Alice's lap {alice_lap}"
    assert replay["ready"] is True

    # ---- the overlay: the friend's lap is the reference, and its corners come from its drive
    state = _state(owner)
    feed = overlay_feed.Feed(lambda: state, sessions_dir=lambda: base,
                             settings=lambda: {"reference": overlay_feed.FRIEND_LAP,
                                               "allow_invalid": False})
    feed.refresh()
    snapshot = feed.answer()
    assert snapshot["reference"]["kind"] == overlay_feed.FRIEND_LAP
    assert snapshot["reference"]["label"] == overlay_feed.REFERENCE_LABELS[overlay_feed.FRIEND_LAP]
    assert snapshot["reference"]["lap"] == alice_lap
    assert snapshot["reference"]["time_s"] == pytest.approx(alice_time, abs=0.001)
    assert snapshot["reference"]["valid"] is True
    assert snapshot["reference"]["delta_s"] is not None
    assert feed._plan.reference_folder == alice, "the corners were not read from the friend's drive"
    assert snapshot["note"] == ""

    # clearing the choice puts every one of the three back on the owner's own reference
    cleared = client.post("/api/friend-reference",
                          data={"session": owner.name, "choice": "",
                                "next": f"/session/{owner.name}?tab=graphs"},
                          follow_redirects=False)
    assert cleared.status_code == 303
    assert friend_reference.choice_for(*identity)[0] is None
    plain = _payload(client.get(f"/session/{owner.name}?tab=graphs").text, "DATA")
    assert plain.get("reference_foreign") in (None, False)
    assert all(not item.get("friend") for item in plain["laps"])
    feed2 = overlay_feed.Feed(lambda: state, sessions_dir=lambda: base,
                              settings=lambda: {"reference": overlay_feed.FRIEND_LAP,
                                                "allow_invalid": False})
    feed2.refresh()
    refused = feed2.answer()
    assert refused["reference"] is None
    assert "no friend's lap is chosen" in refused["note"]


def test_a_new_choice_rebuilds_the_overlay_plan_without_a_new_lap(ready) -> None:
    """The overlay reads the choice file's stamp: a new choice is a new plan, the same choice is not."""
    base, owner, alice, settings = ready
    identity = friend_reference.identity_of(sessions.summary(owner))
    rows = pb.qualifying(sessions.summary(alice))
    numbers = sorted(int(row["number"]) for row in rows)
    assert len(numbers) >= 2, "the fixture's friend drive needs two whole valid timed laps"
    friend_reference.write_choice(*identity, alice.name, numbers[0], "Alice")
    state = _state(owner)
    feed = overlay_feed.Feed(lambda: state, sessions_dir=lambda: base,
                             settings=lambda: {"reference": overlay_feed.FRIEND_LAP,
                                               "allow_invalid": False})
    feed.refresh()
    assert feed.answer()["reference"]["lap"] == numbers[0]
    plan = feed._plan
    feed.refresh()
    assert feed._plan is plan, "the same choice and the same lap files rebuilt the plan"
    friend_reference.write_choice(*identity, alice.name, numbers[1], "Alice")
    feed.refresh()
    assert feed._plan is not plan, "a new friend's lap did not rebuild the overlay plan"
    assert feed.answer()["reference"]["lap"] == numbers[1]


def test_a_stored_choice_that_no_longer_answers_is_a_sentence_on_the_page(client, ready) -> None:
    base, owner, alice, settings = ready
    row = _best_lap(alice)
    identity = friend_reference.identity_of(sessions.summary(owner))
    friend_reference.write_choice(*identity, alice.name, int(row["number"]), "Alice")
    record = json.loads((alice / "session.json").read_text(encoding="utf-8"))
    for item in record["laps"]:
        if int(item["number"]) == int(row["number"]):
            item.update({"valid": False, "reason": "track_limits"})
    (alice / "session.json").write_text(json.dumps(record), encoding="utf-8")
    _fresh()
    page = client.get(f"/session/{owner.name}?tab=lines").text
    assert "could not be used" in page and "no longer a whole valid timed lap" in page
    lines = _payload(page, "LINES")
    assert lines.get("reference_foreign") in (None, False)
    assert all(not item.get("friend") for item in lines["laps"]), \
        "a broken choice was drawn as the reference"
    # and the choice still shows in the picker so the driver can clear it
    assert "not available" in page and "my own best lap of this drive (off)" in page


def test_the_overlay_settings_offer_a_friends_lap_and_refuse_a_kind_it_does_not_know(
        client, ready, tmp_path, monkeypatch) -> None:
    base, owner, alice, settings = ready
    monkeypatch.setattr(overlay_feed, "settings_path", lambda: tmp_path / "overlay-settings.json")
    monkeypatch.setattr(overlay_feed, "_SETTINGS_CACHE", None)
    listing = client.get("/api/overlay/settings").json()
    assert overlay_feed.FRIEND_LAP in [choice["value"] for choice in listing["choices"]]
    assert "a friend&#x27;s lap" in client.get("/").text
    saved = client.post("/api/overlay/settings",
                        json={"reference": overlay_feed.FRIEND_LAP, "allow_invalid": False})
    assert saved.status_code == 200
    assert saved.json()["reference"] == overlay_feed.FRIEND_LAP
    assert overlay_feed.read_settings()["reference"] == overlay_feed.FRIEND_LAP
    refused = client.post("/api/overlay/settings", json={"reference": "someone_else"})
    assert refused.status_code == 400 and "no reference lap called" in refused.json()["detail"]


def test_the_route_refuses_a_lap_that_is_not_a_friends_whole_valid_lap(client, ready) -> None:
    base, owner, alice, settings = ready
    identity = friend_reference.identity_of(sessions.summary(owner))
    # the owner's own drive is not a friend's lap
    owner_row = _best_lap(owner)
    refused = client.post("/api/friend-reference",
                          json={"session": owner.name,
                                "choice": f"{owner.name}|{owner_row['number']}"})
    assert refused.status_code == 400
    assert "not a friend's" in refused.json()["detail"]
    # a lap number the friend's drive does not hold as a whole valid timed lap
    bad = client.post("/api/friend-reference",
                      json={"session": owner.name, "choice": f"{alice.name}|99"})
    assert bad.status_code == 400 and "no longer a whole valid timed lap" in bad.json()["detail"]
    assert friend_reference.choice_for(*identity)[0] is None, "a refused choice was stored"
    # a malformed choice is a sentence from the form too
    form = client.post("/api/friend-reference",
                       data={"session": owner.name, "choice": "no-separator",
                             "next": f"/session/{owner.name}?tab=graphs"})
    assert form.status_code == 400 and "name a drive and a lap" in form.json()["detail"]


def test_a_bridge_recorded_owner_keeps_the_gain_strip_measured_against_the_friends_lap(
        tmp_path, monkeypatch) -> None:
    """The SimHub window has no x/z: the coloured map is the straight strip, still against the friend."""
    native, simhub = _real_drives()
    base, owner, friend = _real_sessions(tmp_path, monkeypatch, simhub, native)

    client = TestClient(serve.app)
    line_page = client.get(f"/session/{owner.name}?tab=lines&laps=7").text
    assert "No x/z positions in this session" in line_page
    gain = _payload(line_page, "GAIN")
    assert gain.get("strip") is True
    assert gain.get("reference_name") == "Alice's lap 2"
    assert "Time gained and lost — lap 7 against Alice's lap 2" in line_page

    graph_page = client.get(f"/session/{owner.name}?tab=graphs").text
    data = _payload(graph_page, "DATA")
    assert data["reference_foreign"] is True and data["reference_name"] == "Alice's lap 2"
    assert any(item.get("friend") for item in data["laps"])

    state = _state(owner, dist=10480.0, clock=190.0)
    feed = overlay_feed.Feed(lambda: state, sessions_dir=lambda: base,
                             settings=lambda: {"reference": overlay_feed.FRIEND_LAP,
                                               "allow_invalid": False})
    feed.refresh()
    snapshot = feed.answer()
    assert snapshot["reference"]["lap"] == 2
    assert snapshot["reference"]["time_s"] == pytest.approx(448.277, abs=0.001)
    assert snapshot["reference"]["delta_s"] is not None
    _fresh()


def test_a_friend_lap_recorded_without_positions_draws_no_line_and_says_so(
        tmp_path, monkeypatch) -> None:
    """A SimHub friend's lap has no x/z: the Graphs traces still use it, the Lines tab says so."""
    native, simhub = _real_drives()
    base, owner, friend = _real_sessions(tmp_path, monkeypatch, native, simhub)

    client = TestClient(serve.app)
    line_page = client.get(f"/session/{owner.name}?tab=lines&laps=7").text
    assert "recorded without positions" in line_page
    lines = _payload(line_page, "LINES")
    assert lines["reference_foreign"] is True and lines["reference_name"] == "Alice's lap 2"
    assert all(not item.get("friend") for item in lines["laps"]), "a line was drawn without x/z"
    own = next(item for item in lines["laps"] if item["number"] == 7)
    assert own["offset_m"] and all(value is None for value in own["offset_m"]), \
        "an offset was measured against a friend's lap that has no line"
    assert "Time gained and lost — lap 7 against Alice's lap 2" in line_page

    graph_page = client.get(f"/session/{owner.name}?tab=graphs").text
    data = _payload(graph_page, "DATA")
    assert data["reference_foreign"] is True and data["reference_name"] == "Alice's lap 2"
    assert any(item.get("friend") for item in data["laps"])
    _fresh()


# ------------------------------------------------------------------------------------ real drives
def test_the_real_nordschleife_drive_uses_a_friends_native_lap_as_its_reference(
        tmp_path, monkeypatch) -> None:
    """The rig's 12 December native recording: lap 2 of a friend's copy as the reference."""
    native, _simhub = _real_drives()
    base, owner, friend = _real_sessions(tmp_path, monkeypatch, native, native)
    record = json.loads((native / "session.json").read_text(encoding="utf-8"))
    by_number = {int(row["number"]): row for row in record["laps"]}
    friend_time = float(by_number[2]["time_s"])
    owner_time = float(by_number[7]["time_s"])
    assert friend_time < owner_time

    client = TestClient(serve.app)
    page = client.get(f"/session/{owner.name}?tab=graphs").text
    data = _payload(page, "DATA")
    assert data["reference_foreign"] is True
    assert data["reference_name"] == "Alice's lap 2"
    gap = next(item for item in data["laps"] if item["number"] == 7)["delta_s"]
    own_traces, _own_ref, _furthest = charts._load(owner, [7])
    friend_traces, _fref, _ffurthest = charts._load(friend, [2])
    own_trace = next(trace for trace in own_traces if trace.number == 7)
    friend_trace = next(trace for trace in friend_traces if trace.number == 2)
    assert gap[-1] == pytest.approx(own_trace.t[-1] - friend_trace.t[-1], abs=0.05)
    assert gap[-1] == pytest.approx(owner_time - friend_time, abs=0.75)

    line_page = client.get(f"/session/{owner.name}?tab=lines&laps=7").text
    lines = _payload(line_page, "LINES")
    assert lines["reference_name"] == "Alice's lap 2"
    assert any(item.get("friend") for item in lines["laps"])
    own = next(item for item in lines["laps"] if item["number"] == 7)
    assert own["offset_m"] and any(value not in (None, 0.0) for value in own["offset_m"])
    gain = _payload(line_page, "GAIN")
    assert gain.get("reference_name") == "Alice's lap 2"
    assert "Time gained and lost — lap 7 against Alice's lap 2" in line_page

    state = _state(owner, dist=10480.0, clock=190.0)
    feed = overlay_feed.Feed(lambda: state, sessions_dir=lambda: base,
                             settings=lambda: {"reference": overlay_feed.FRIEND_LAP,
                                               "allow_invalid": False})
    feed.refresh()
    snapshot = feed.answer()
    assert snapshot["reference"]["lap"] == 2
    assert snapshot["reference"]["time_s"] == pytest.approx(friend_time, abs=0.001)
    assert snapshot["reference"]["delta_s"] is not None
    _fresh()
