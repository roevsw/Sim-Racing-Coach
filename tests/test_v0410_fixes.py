"""What the checks on the rig put right in 0.4.10."""

from __future__ import annotations

import io
import json
import os
import re
import threading
import time
import urllib.parse
import zipfile
from pathlib import Path

import numpy as np
import pytest

from analysis import gazetteer
from core import career, driver, duel, leaderboard, profiles, satellite, serve, state

from tests.test_v049_fixes import TRACK, _png, downloaded  # noqa: F401 - the fixture


# ------------------------------------------------------------------------- a track outside Germany
@pytest.mark.parametrize("track, layout", [("Laguna_Seca", "Laguna_Seca_2020"), ("Sebring", "Sebring")])
@pytest.mark.parametrize("kind", ["satellite", "aerial"])
def test_an_american_track_is_placed_in_its_own_zone(track: str, layout: str, kind: str) -> None:
    """A lap made of the mapped ring itself, turned and moved, comes back onto the ring."""
    ring = gazetteer.assemble(satellite._relation_doc(gazetteer.resolve("AMS2", track, layout)))
    nodes = np.append(ring.s, ring.length_m)
    line = (np.array(ring.east) + 1j * np.array(ring.north)) * np.exp(0.5j) + (300 - 120j)
    line = np.append(line, line[0])
    ds = np.arange(0.0, ring.length_m, 5.0)
    xs, zs = np.interp(ds, nodes, line.real), np.interp(ds, nodes, line.imag)
    source = satellite.source_for("AMS2", track, layout, kind=kind)
    placed = satellite.fit_map("AMS2", track, layout, xs, zs, ds, lap=1, source=source)
    assert placed["fit"]["residual_m"]["median"] < 0.5
    box, image = placed["bbox"], placed["image"]
    a, b, c, d, e, f = placed["pixel_to_game"]
    # where the picture puts a point of the lap is where that point is in the world
    doc = satellite._relation_doc(gazetteer.resolve("AMS2", track, layout))
    at = {item["id"]: (item["lat"], item["lon"]) for item in doc["elements"] if item["type"] == "node"}
    for index in (0, len(ring.node_ids) // 3, 2 * len(ring.node_ids) // 3):
        lat, lon = at[ring.node_ids[index]]
        u = (lon - box["minx"]) / (box["maxx"] - box["minx"]) * image["width"]
        v = (box["maxy"] - lat) / (box["maxy"] - box["miny"]) * image["height"]
        x, z = a * u + b * v + c, d * u + e * v + f
        assert abs(complex(x, z) - line[index]) < 2.0


@pytest.mark.parametrize("start", [0.0, 1500.0])
def test_a_lap_that_starts_elsewhere_on_the_ring_is_measured_as_the_fit_measured_it(start: float) -> None:
    """The matched part runs on over the line into the next round; a second look at it read 3.8 km."""
    ring = gazetteer.assemble(satellite._relation_doc(gazetteer.resolve("AMS2", "Sebring", "Sebring")))
    nodes = np.append(ring.s, ring.length_m)
    line = np.append(ring.east, ring.east[0]) + 1j * np.append(ring.north, ring.north[0])
    ds = np.arange(3.0, ring.length_m - 4.0, 5.0)
    at = (ds + start) % ring.length_m
    xs, zs = np.interp(at, nodes, line.real), np.interp(at, nodes, line.imag)
    # a few metres of the lap were driven 60 m off the road
    xs[200:230] += 60.0
    placed = satellite.fit_map("AMS2", "Sebring", "Sebring", xs, zs, ds, lap=1,
                               source=satellite.EOX_S2CLOUDLESS)
    assert placed["fit"]["residual_m"]["median"] < 1.5 and placed["fit"]["residual_all_m"]["max"] < 80.0


def test_the_us_service_is_asked_for_the_box_and_not_a_wider_one() -> None:
    url = satellite.usgs_url(satellite.USGS_NAIP, {"minx": -121.76, "miny": 36.57, "maxx": -121.74,
                                                   "maxy": 36.59}, 400, 500)
    assert urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["adjustAspectRatio"] == ["false"]


def test_the_zone_of_a_longitude() -> None:
    assert [satellite.utm_zone(lon) for lon in (6.95, -121.75, -81.35, -180.0, 179.9)] == [32, 10, 17, 1, 60]


# --------------------------------------------------------------------------------- nothing is lost
def test_a_set_of_pieces_that_cannot_be_written_leaves_the_old_picture(downloaded, monkeypatch) -> None:  # noqa: F811
    key = satellite.track_key(*TRACK)
    before = satellite.picture_state(*TRACK)["meta"]
    real = Path.write_bytes

    def full(self, data):
        if self.name == "tile_0001.png":
            raise OSError(28, "disk full")
        return real(self, data)

    monkeypatch.setattr(Path, "write_bytes", full)
    with pytest.raises(OSError):
        satellite.write_tiles(key, [("picture.png", _png()), ("tile_0000.png", _png()),
                                    ("tile_0001.png", _png())], {"schema": satellite.SCHEMA})
    state = satellite.picture_state(*TRACK)
    assert state["present"] and state["meta"] == before
    assert [p.name for p in satellite.track_directory(key).iterdir()] == ["aerial"]


def test_a_swap_that_stopped_half_way_is_put_right(downloaded) -> None:  # noqa: F811
    folder, asked = downloaded
    home = satellite.kind_directory(satellite.track_key(*TRACK), "aerial")
    os.replace(home, home.with_name("aerial.12345678.old"))
    assert satellite.download(*TRACK, folder)["was_present"] and len(asked) == 1


def test_a_picture_that_was_shown_stays_shown_until_the_driver_chooses(downloaded) -> None:  # noqa: F811
    folder, _asked = downloaded
    assert satellite.pictures_state(*TRACK)["choice"] == "aerial"
    satellite.write_choice(*TRACK, "none")
    assert satellite.pictures_state(*TRACK)["choice"] == "none"
    satellite.choice_path(satellite.track_key(*TRACK)).unlink()
    satellite.remove_picture(*TRACK, kind="aerial")
    assert satellite.pictures_state(*TRACK)["choice"] == "aerial", "the sharpest one to get"


# ------------------------------------------------------------------------------------ duels by file
@pytest.fixture()
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "state_root", lambda *a, **k: tmp_path)
    monkeypatch.setattr(profiles, "naming_problem", "")
    return tmp_path


def _client():
    from fastapi.testclient import TestClient

    return TestClient(serve.app, base_url="http://127.0.0.1:8765")


def _manifest(**over) -> dict:
    return {"format": duel.FORMAT, "car": "A car", "track": "A track", "layout": "", "game": "AMS2",
            "from": {"name": ""}, "lap": {"number": 3, "time_s": 90.5}, **over}


def _zip(manifest: object, method: int = zipfile.ZIP_DEFLATED, extra: dict[str, bytes] | None = None) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", method) as zipped:
        zipped.writestr("duel.json", manifest if isinstance(manifest, (str, bytes)) else json.dumps(manifest))
        for name, data in (extra or {}).items():
            zipped.writestr(name, data)
    return out.getvalue()


def test_the_duel_switch_does_what_its_button_says(root) -> None:
    client = _client()
    form = {"content-type": "application/x-www-form-urlencoded"}
    for label, after in (("Switch duels off", False), ("Switch duels on", True)):
        page = client.get("/duels").text
        value = re.search(r"name='enabled' value='(\d)'><button type='submit'>" + label, page)
        assert value, f"no button {label!r}"
        client.post("/api/duels/settings", content=f"enabled={value[1]}", headers=form)
        assert duel.enabled() is after


def test_a_switch_that_cannot_be_read_is_not_on(root) -> None:
    (root / duel.SETTINGS_FILE).write_text("{cut", encoding="utf-8")
    with pytest.raises(duel.DuelError, match="damaged"):
        duel.import_duel(_zip(_manifest()))
    assert not duel.duels_directory().exists()


@pytest.mark.parametrize("over", [
    {"car": "A \ud800 car"}, {"track": "A \ud800 track"}, {"layout": "\ud800"},
    {"lap": {"number": 3, "time_s": 90.5, "date_utc": "\ud800"}}])
def test_text_no_page_can_be_sent_with_is_refused(root, over) -> None:
    with pytest.raises(duel.DuelError):
        duel.import_duel(_zip(_manifest(**over)))
    assert duel.list_duels() == []


def test_a_condition_no_page_can_be_sent_with_is_left_out(root) -> None:
    lap = {"number": 3, "time_s": 90.5, "conditions": {"label": "dry", "\ud800": "x", "temp_band": "\ud800",
                                                       "far": int("9" * 400)}}
    found = duel.import_duel(_zip(_manifest(lap=lap)))
    assert found["manifest"]["lap"]["conditions"] == {"label": "dry"}
    assert _client().get("/duels").status_code == 200
    assert _client().get(f"/duels/{found['id']}").status_code == 200


@pytest.mark.parametrize("data", [
    _zip('{"a":' * 60000 + "1" + "}" * 60000), _zip(_manifest(lap={"number": 3, "time_s": int("9" * 400)})),
    _zip(_manifest(), zipfile.ZIP_BZIP2), _zip(_manifest(), zipfile.ZIP_LZMA),
    _zip(_manifest(), extra={"more.txt": b"x"}), _zip(_manifest(), extra={f"f{n}": b"" for n in range(50)})],
    ids=["nested", "huge number", "bzip2", "lzma", "another file", "many files"])
def test_a_file_sim_coach_does_not_write_is_a_sentence(root, data) -> None:
    answer = _client().post("/duels/import", content=data, headers={"content-type": "application/zip"})
    assert answer.status_code == 400 and "nothing was imported" in answer.json()["detail"]
    assert duel.list_duels() == []


def test_a_file_that_lies_about_its_size_is_not_unpacked(root) -> None:
    """The description says 300 bytes and unpacks to 40 MB: only the limit's worth is ever read."""
    import tracemalloc
    import zlib

    text = json.dumps(_manifest()).encode()
    data = bytearray(_zip(text + b" " * (40 * 1024 * 1024)))
    short, crc = len(text).to_bytes(4, "little"), zlib.crc32(text).to_bytes(4, "little")
    for mark, at in ((b"PK\x03\x04", 14), (b"PK\x01\x02", 16)):
        place = data.index(mark)
        data[place + at:place + at + 4] = crc
        data[place + at + 8:place + at + 12] = short
    tracemalloc.start()
    try:
        duel.import_duel(bytes(data))
    except duel.DuelError:
        pass
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak < 8 * 1024 * 1024, f"{peak / 1e6:.0f} MB for a file of {len(data)} bytes"


def test_a_duel_held_by_another_program_is_a_sentence(root, monkeypatch) -> None:
    found = duel.import_duel(_zip(_manifest()))
    real = Path.unlink

    def held(self, *args, **kwargs):
        if self.suffix == ".zip":
            raise PermissionError(13, "held")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", held)
    answer = _client().post(f"/duels/{found['id']}/remove", follow_redirects=False)
    assert answer.status_code == 409 and "held by another program" in answer.text
    monkeypatch.undo()
    monkeypatch.setattr(state, "state_root", lambda *a, **k: root)
    assert "message=" in _client().post(f"/duels/{found['id']}/remove", follow_redirects=False).headers["location"]
    gone = _client().post(f"/duels/{found['id']}/remove", follow_redirects=False).headers["location"]
    assert "error=" in gone and "nothing" in gone


# -------------------------------------------------------------------------------------- a paused lap
def test_the_first_row_after_a_pause_has_the_pause_taken_out() -> None:
    from analysis import timeloss

    count = 400
    rows = [{"t_s": index * 0.1 + (16.5 if index >= 200 else 0.0), "lap_dist_m": index * 5.0,
             "speed_kmh": 180.0, "paused_frames": 1 if index == 200 else 0} for index in range(count)]
    columns = {name: [row.get(name) for row in rows] for name in ("t_s", "lap_dist_m", "speed_kmh",
                                                                   "paused_frames")}
    trace = timeloss.LapTrace.from_columns(columns, number=1, row_count=count)
    steps = np.diff(trace.t)
    assert steps.max() < 0.2 and steps.min() >= 0.0, "the clock jumps at the pause"


# ---------------------------------------------------------------------------------- driver profiles
@pytest.fixture()
def two_people(root):
    profiles.set_enabled(True)
    profiles.add("Alice")
    profiles.add("Bob")
    return root


def test_each_profile_has_a_key_of_its_own_and_the_owner_s_is_the_old_one(root, monkeypatch) -> None:
    pool = root / "sessions"
    pool.mkdir()
    keys = {who: career.pool_key(pool, driver=who) for who in ("", "Alice", "Bob")}
    assert len(set(keys.values())) == 3
    monkeypatch.setattr(profiles, "active_key", lambda *a, **k: "Alice")
    assert career.pool_key(pool) == keys["Alice"]
    assert leaderboard.pool_key(pool) == keys[""], "the leaderboard is the same for everybody"


def test_the_clean_up_stops_when_the_profiles_cannot_be_read(two_people, monkeypatch, capsys) -> None:
    from core import thinning

    assert profiles.clean_up_filter() == ""
    (two_people / profiles.PROFILES_JSON).write_text('{"v": 1, "enab', encoding="utf-8")
    with pytest.raises(ValueError):
        profiles.clean_up_filter()
    ran: list[object] = []
    monkeypatch.setattr(thinning, "run", lambda *a, **k: ran.append(k))
    monkeypatch.setattr(serve, "_start_warming", lambda *a, **k: None, raising=False)
    source = Path(serve.__file__).read_text(encoding="utf-8")
    assert "driver=profiles_mod.clean_up_filter()" in source and "active_filter())\n            print" not in source


@pytest.mark.parametrize("name", ["alice", "ALICE", "  Alice "])
def test_two_names_a_person_reads_as_one_are_one(two_people, name) -> None:
    with pytest.raises(ValueError, match="already exists"):
        profiles.add(name)


def test_a_name_is_the_same_however_its_accent_is_written(two_people) -> None:
    profiles.add("Andr\u00e9")
    with pytest.raises(ValueError, match="already exists"):
        profiles.add("Andre\u0301")


def test_changes_from_both_windows_are_all_kept(two_people) -> None:
    said: list[object] = []

    def add(number: int) -> None:
        try:
            profiles.add(f"Person {number}")
        except Exception as exc:
            said.append(exc)

    threads = [threading.Thread(target=add, args=(number,)) for number in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    kept = [name for name in profiles.read_settings()["profiles"] if str(name).startswith("Person")]
    assert len(kept) + len(said) == 12 and not [e for e in said if "other Sim Coach window" not in str(e)]


def test_one_drive_keeps_one_name_when_the_profile_is_switched_between_the_windows(two_people) -> None:
    from ingest.lifecycle import MARKER

    pool = two_people / "sessions"
    first, second, later = (pool / name for name in ("2026-12-20_0710_ams2_monza_a-car",
                                                     "2026-12-20_0711_ams2_monza_a-car",
                                                     "2026-12-20_0830_ams2_monza_a-car"))
    for folder in (first, second, later):
        folder.mkdir(parents=True)
    profiles.switch("Alice")
    profiles.name_new_drive(first)
    (first / MARKER).write_text("", encoding="utf-8")
    profiles.switch("Bob")
    profiles.name_new_drive(second)
    profiles.name_new_drive(later)
    assert [driver.key(folder) for folder in (first, second, later)] == ["Alice", "Alice", "Bob"]


def test_a_drive_that_got_no_name_is_said_on_every_page(two_people, monkeypatch) -> None:
    folder = two_people / "sessions" / "2026-12-20_0710_ams2_monza_a-car"
    folder.mkdir(parents=True)
    profiles.switch("Alice")
    monkeypatch.setattr(driver, "write_new", lambda *a: (_ for _ in ()).throw(PermissionError(13, "held")))
    _name, problem = profiles.name_new_drive(folder)
    assert problem and "counts as the owner" in profiles.bar("/")


def test_names_that_are_in_no_profile_are_listed(two_people) -> None:
    page = profiles.page_body(profiles.read_settings(), "", {"": 3, "Alice": 1, "Carl": 2})
    assert "Carl: 2 drives" in page and "Add Carl as a profile" in page and "Add Alice" not in page


def test_the_profile_bar_never_comes_back_to_a_form_s_address(two_people) -> None:
    answer = _client().post("/duels/import", content=b"--x--", headers={
        "content-type": "multipart/form-data; boundary=x"})
    assert 'name="next" value="/"' in answer.text and 'value="/duels/import"' not in answer.text


def test_a_day_is_the_pc_s_own(monkeypatch) -> None:
    """23:30 in Greenwich on the 19th is past midnight an hour further east."""
    import datetime as dt

    east = dt.timezone(dt.timedelta(hours=1))
    real = dt.datetime

    class Here(real):
        def astimezone(self, tz=None):
            return super().astimezone(tz or east)

    monkeypatch.setattr(career.dt, "datetime", Here)
    assert leaderboard._day("2026-12-19T23:30:00Z") == "2026-12-20"
    assert career._date_of("2026-12-19T23:30:00Z") == dt.date(2026, 12, 20)
    assert career._day_month("2026-12-19T23:30:00Z") == "20 Dec"


def test_two_windows_opening_a_drive_in_the_same_second_get_a_folder_each(tmp_path, monkeypatch) -> None:
    """Both look, neither sees the other's folder yet: the second one must move on, not stop recording."""
    from ingest import recorder

    source = Path(recorder.__file__).read_text(encoding="utf-8")
    made = source[source.index("Path(base).mkdir(parents=True, exist_ok=True)"):][:800]
    assert "while root.exists():" not in source
    # the pool's own folder is made once, outside the loop: a pool that cannot be made is an error and
    # not "that name is taken", for ever
    assert "root.mkdir()\n" in made and "except FileExistsError" in made


def test_a_lock_that_is_just_being_let_go_is_waited_for(tmp_path) -> None:
    """Three threads in a tight loop: Windows says "denied" while a carrier is being deleted."""
    from ingest import lock

    wrong: list[str] = []

    def again_and_again() -> None:
        for _ in range(150):
            held = lock.wait_acquire(tmp_path, 8.0)
            if not held.held:
                wrong.append(held.note)
            else:
                held.release()

    threads = [threading.Thread(target=again_and_again) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert wrong == []


def test_the_whole_kept_picture_is_put_back_and_not_the_broken_one(downloaded) -> None:  # noqa: F811
    folder, asked = downloaded
    key = satellite.track_key(*TRACK)
    satellite.remove_picture(*TRACK)
    kept = satellite.kept_directory(key)
    for item in list(kept.iterdir()):
        (kept.parent / item.name).write_bytes(item.read_bytes())      # where v0.4.9 kept it
    (kept / "picture.png").unlink()
    assert satellite.download(*TRACK, folder)["was_kept"] and len(asked) == 1
    assert satellite.picture_state(*TRACK)["present"]


def test_a_drive_before_in_the_same_window_is_not_the_other_window_s(two_people) -> None:
    from ingest.lifecycle import MARKER

    pool = two_people / "sessions"
    first, second = pool / "2026-12-20_0710_ams2_monza_a-car", pool / "2026-12-20_0712_ams2_monza_a-car"
    for folder in (first, second):
        folder.mkdir(parents=True)
    profiles.switch("Alice")
    profiles.name_new_drive(first, source="native_ams2")
    (first / "session.json").write_text('{"source": "native_ams2"}', encoding="utf-8")
    (first / MARKER).write_text("", encoding="utf-8")
    profiles.switch("Bob")
    profiles.name_new_drive(second, source="native_ams2")
    assert driver.key(second) == "Bob"


def test_one_failed_look_does_not_leave_the_voice_marked_as_broken() -> None:
    from core import spoken_cues

    bad = [True]

    def read_state():
        if bad.pop() if bad else False:
            raise OSError("held")
        return {"recording": False, "connected": True}

    engine = spoken_cues.CueEngine(read_state, lambda: {}, speaker=spoken_cues.RecordingSpeaker(),
                                   settings_reader=lambda: ({"enabled": True}, ""))
    engine.tick(1.0)
    assert engine.status()["last_error"]
    engine.tick(1.25)
    assert engine.status()["last_error"] == ""


def test_a_small_download_does_not_say_nothing_at_all() -> None:
    assert satellite._mb_words({"bytes": 1800, "mb": 0.0}) == "about 2 kB"
    assert satellite._mb_words({"bytes": 29_771_550, "mb": 28.4, "tiles": 270, "bytes_overview": 1}) \
        == "about 28.4 MB in 270 sharp pieces and one overview"


def test_the_driver_s_own_files_never_reach_the_repository() -> None:
    from core import backup

    ignored = (Path(serve.__file__).resolve().parent.parent / ".gitignore").read_text(encoding="utf-8").split()
    for name in backup.SETTINGS_FILES:
        assert name in ignored, f"{name} would be committed with everything else"
    assert "/duels/" in ignored


def test_the_lines_of_a_simhub_recording_are_those_of_the_other_window(tmp_path, monkeypatch) -> None:
    """SimHub sends no positions; the same drive, recorded beside it, has them."""
    from laps import pb

    for name, source in (("copy", "simhub"), ("native", "native_ams2")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "session.json").write_text(json.dumps({"source": source}), encoding="utf-8")
    monkeypatch.setattr(serve, "SESSIONS_DIR", tmp_path)
    monkeypatch.setattr(pb, "record_copy", lambda folder, **k: (tmp_path / "native", 10))
    answer = _client().get("/session/copy?tab=lines&laps=2,5", follow_redirects=False)
    assert answer.status_code == 303
    where = urllib.parse.urlsplit(answer.headers["location"])
    assert where.path == "/session/native"
    assert urllib.parse.parse_qs(where.query) == {"tab": ["lines"], "simhub": ["copy"], "laps": ["12,15"]}
    said = serve._native_copy_link("native", "lines", "copy")
    assert "SimHub sends no positions" in said and 'href="/session/copy"' in said
    assert "window that reads the game" in serve._native_copy_link("copy", "report")
    assert serve._native_copy_link("native", "report") == ""
    monkeypatch.setattr(pb, "record_copy", lambda folder, **k: None)
    assert serve._native_copy("copy") is None, "no other recording: the page says why there are no lines"


def test_an_open_page_notices_that_the_app_was_started_again() -> None:
    script = serve._script("", 0, main=False)
    assert f"const BOOT = '{serve._started:.3f}'" in script
    assert "if (!unsaved) { location.reload(); return; }" in script
    assert serve.live_state()["boot"] == f"{serve._started:.3f}"


# ------------------------------------------------------------------------------- the owner has a name
def test_a_drive_with_the_owner_s_own_name_is_the_owner_s(root) -> None:
    pool = root / "sessions"
    mine, friend, plain = (pool / name for name in ("a", "b", "c"))
    for folder in (mine, friend, plain):
        folder.mkdir(parents=True)
    driver.write(mine, "Robin")
    driver.write(friend, "Alice")
    before = {folder.name: driver.stamp(folder) for folder in (mine, friend, plain)}
    assert [driver.key(folder) for folder in (mine, friend, plain)] == ["Robin", "Alice", ""]
    driver.set_owner_name("robin")
    assert [driver.key(folder) for folder in (mine, friend, plain)] == ["", "Alice", ""]
    # what was kept about a drive without a name, or with another one, stands; only this one moved
    after = {folder.name: driver.stamp(folder) for folder in (mine, friend, plain)}
    assert after["a"] != before["a"] and after["b"] == before["b"] and after["c"] is None
    assert driver.words(mine) == "driver: Robin (you)" and driver.words(friend) == "driver: Alice"
    assert driver.words(plain) == "" and driver.written_name(mine) == "Robin"
    with pytest.raises(ValueError, match="your own name"):
        profiles.add("ROBIN")
    driver.set_owner_name("")
    assert driver.key(mine) == "Robin" and driver.stamp(mine) == before["a"]


def test_a_damaged_own_name_is_said_and_claims_no_drive(root) -> None:
    folder = root / "sessions" / "a"
    folder.mkdir(parents=True)
    driver.write(folder, "Robin")
    driver.owner_path().write_text("{cut", encoding="utf-8")
    assert driver.key(folder) == "Robin"
    assert "damaged" in profiles.page_body(profiles.read_settings(), "", {})


def test_the_own_name_is_set_on_the_profiles_page(root) -> None:
    client = _client()
    assert 'value="owner">Save my name' in client.get("/profiles").text
    client.post("/profiles/settings", content="action=owner&name=Robin",
                headers={"content-type": "application/x-www-form-urlencoded"})
    assert driver.owner_name_with_problem() == ("Robin", "")
    assert 'value="Robin"' in client.get("/profiles").text


# ------------------------------------------------------------------------------- a better picture
def test_an_older_satellite_picture_stays_until_the_newer_one_is_asked_for(root, monkeypatch) -> None:
    from dataclasses import replace

    monkeypatch.setattr(satellite, "_lap_line", lambda *a, **k: (2, [0.0], [0.0], [0.0]))
    monkeypatch.setattr(satellite, "fit_map", lambda *a, **k: {
        "image": {"width": 80, "height": 80}, "fit": {"sentence": "fits", "residual_m": {}},
        "bbox": {"minx": 0, "miny": 0, "maxx": 1, "maxy": 1}, "pixel_to_game": [1, 0, 0, 0, 1, 0]})
    asked: list[str] = []
    monkeypatch.setattr(satellite, "_request_bytes", lambda url, **k: asked.append(url) or _png())
    new = satellite.EOX_S2CLOUDLESS
    satellite.download(*TRACK, root, kind="satellite", source=replace(new, layer="s2cloudless"))
    state_of = satellite.pictures_state(*TRACK)["kinds"]["satellite"]
    assert state_of["present"] and state_of["older"] is True
    satellite.download(*TRACK, root, kind="satellite")
    state_of = satellite.pictures_state(*TRACK)["kinds"]["satellite"]
    assert len(asked) == 2 and "s2cloudless-2025" in asked[1] and state_of["older"] is False
    satellite.download(*TRACK, root, kind="satellite")
    assert len(asked) == 2, "the same picture was asked for twice"


def test_a_certificate_windows_had_not_fetched_yet_is_tried_once_more(monkeypatch) -> None:
    import ssl

    calls: list[str] = []

    def request(url, **_kwargs):
        calls.append(url)
        if len(calls) == 1:
            raise satellite.PictureError("refused") from ssl.SSLCertVerificationError(1, "self-signed")
        return b"picture"

    monkeypatch.setattr(satellite, "_one_request", request)
    monkeypatch.setattr(satellite, "_windows_knows", lambda host: host == "a.example")
    ask = {"opener": None, "timeout": 1.0, "limit": 10, "what": "the service"}
    assert satellite._request_bytes("https://a.example/x", **ask) == b"picture" and len(calls) == 2
    # Windows does not vouch for it: the refusal stands, and nothing is fetched past it
    calls.clear()
    with pytest.raises(satellite.PictureError, match="refused"):
        satellite._request_bytes("https://b.example/x", **ask)
    assert len(calls) == 1


def test_the_overlay_looks_again_when_the_lap_is_written_down(tmp_path) -> None:
    """The lap's file moves before `session.json` names the lap. A plan made in between misses it, and
    nothing asked again until another file moved: 11 s on the rig."""
    from core import overlay_feed

    folder = tmp_path / "a-drive"
    (folder / "laps").mkdir(parents=True)
    (folder / "session.json").write_text("{}", encoding="utf-8")
    state_of = {"recording": True, "session_id": "a-drive", "laps_written": 1, "live": {}}
    built: list[object] = []
    feed = overlay_feed.Feed(lambda: state_of, lambda: tmp_path, settings=lambda: {}, targets=lambda: ({}, ""))
    feed._build_plan_now = lambda folder_, stamp, wanted: built.append(stamp) or _plan(folder_, stamp, wanted)

    def _plan(folder_, stamp, wanted):
        plan = overlay_feed.Plan()
        plan.folder, plan.stamp, plan.settings = folder_, stamp, wanted
        return plan

    feed.refresh()
    feed.refresh()
    assert len(built) == 1
    state_of["laps_written"] = 2
    feed.refresh()
    assert len(built) == 2, "the lap is in session.json now and the overlay did not look"


def test_the_list_of_drives_on_the_session_tab_is_folded(monkeypatch) -> None:
    """One row a drive: on a track driven every day it filled the screen. Folded, whole, and counted."""
    from core import serve_tabs

    names = [f"drive-{n}" for n in range(1, 4)]
    data = {"available": True, "x": {"values": names}, "marks": [],
            "series": [{"label": "best lap", "values": [101.0, 99.5, 100.0]},
                       {"label": "laps driven", "values": [3, 4, 5]}]}
    monkeypatch.setattr(serve_tabs, "_series_cached", lambda folder, series_id: data)
    page = serve_tabs._progress("drive-1")
    fold, table = page.index("<details"), page.index("<table id='progress'>")
    assert page.index("<h3>") < fold < page.index("oldest first (3)</summary>") < table
    assert table < page.index("</table></details>") and "<details class='progresslist'>" in page, "it starts folded"
    assert [page.count(name) for name in names] == [2, 2, 2] and "99.500 ★" in page


def test_the_map_names_the_corner_it_shows() -> None:
    """The Lines map went on naming the corner it opened on, with that corner's loss, over every other one."""
    from core import serve_tabs

    script = serve_tabs._lines_script()
    click = script[script.index("querySelectorAll('[data-line]')"):]
    assert click.index("FOCUS = {label: button.textContent") < click.index("setView(boundsOf(pointsInWindow(from, to)))")
    drawn = script[script.index("if (focusShown()) {"):]
    assert "FOCUS.label" in drawn[:900] and "LINES.focus.label" not in script


def test_the_second_screen_shows_the_time_every_page_shows() -> None:
    """On the rig it went on showing the app's own stopwatch, 445.626, for a lap of 445.253."""
    from types import SimpleNamespace

    from core import second_screen
    from ingest.live import with_recorded_laps

    crossings = [{"n": 2, "type": "timed", "lap_time_s": 449.811}, {"n": 3, "type": "timed", "lap_time_s": 440.2},
                 {"n": 4, "type": "timed", "lap_time_s": 445.626}]
    laps = [SimpleNamespace(number=2, time_s=449.454173, valid=True),
            SimpleNamespace(number=3, time_s=440.1, valid=False)]
    seen = with_recorded_laps(crossings, laps)
    assert [entry["lap_time_s"] for entry in seen] == [449.454, 440.1, 445.626], "lap 4 is not written down yet"
    assert crossings[0] == {"n": 2, "type": "timed", "lap_time_s": 449.811}, "the live clock's own list is not touched"
    laps.append(SimpleNamespace(number=4, time_s=445.253111, valid=True))
    answer = second_screen.live_payload({"recording": True, "live": {"crossings": with_recorded_laps(crossings, laps)}},
                                        ideal=None, ideal_note="", build_s=None)
    assert answer["last"] == {"n": 4, "time_s": 445.253} and answer["best"] == {"n": 4, "time_s": 445.253}
