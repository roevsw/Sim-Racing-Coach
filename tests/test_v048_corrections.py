"""What 0.4.8 corrects in 0.4.6 and 0.4.7: settings that survive, names that stay names, honest numbers.

* a target or a friend's choice is never written over a file that could not be read;
* a driver's name can not end a page's script;
* the Career page waits for a drive to end, says when a build has stopped, and saves a collection whose
  laps stand in their own cells;
* a picture that did not arrive whole is refused, and a photo taken on its side is measured as it is
  shown;
* the gap on the overlay is not worked out on a first lap, and an earlier drive's lap with the same
  number is not this drive's last lap.
"""

from __future__ import annotations

import io
import json
import re
import urllib.request
from pathlib import Path

import pytest

from core import backup, career, career_worker, diagnostics, friend_reference, overlay_feed, satellite
from core import serve, serve_tabs, target_time
from ingest import lock as folder_lock

WHERE = {"car": "Formula HiTech Gen1 Model3", "track": "Nurburgring_2020", "layout": "GP"}
OTHER = {"car": "Another car", "track": "Monza", "layout": "GP"}


@pytest.fixture()
def root(tmp_path, monkeypatch) -> Path:
    from core import state

    monkeypatch.setattr(state, "state_root", lambda *a, **k: tmp_path)
    return tmp_path


# ------------------------------------------------------------------------------------ the target file
def _targets(*items) -> dict:
    return {"enabled": True, "targets": [{**where, "time_s": time_s} for where, time_s in items]}


def test_a_target_file_with_a_byte_order_mark_is_read(root) -> None:
    path = root / target_time.SETTINGS_FILE
    path.write_text(json.dumps(_targets((WHERE, 448.0), (OTHER, 100.0))), encoding="utf-8-sig")
    settings, problem = target_time.read_with_problem()
    assert problem == "" and len(settings["targets"]) == 2
    target_time.write_settings(target_time.set_target(target_time.for_change(), WHERE, "7:20"))
    assert len(target_time.read_settings()["targets"]) == 2, "the other target was lost"


@pytest.mark.parametrize("action", ["save", "clear"])
def test_a_target_is_never_saved_over_a_file_that_cannot_be_read(root, action) -> None:
    from fastapi.testclient import TestClient

    path = root / target_time.SETTINGS_FILE
    path.write_text("{ damaged", encoding="utf-8")
    client = TestClient(serve.app, base_url="http://127.0.0.1:8765")
    answer = client.post("/api/target/settings", json={**WHERE, "time": "7:20.000", "action": action})
    assert answer.status_code == 400 and "nothing was changed" in answer.json()["detail"]
    assert path.read_text(encoding="utf-8") == "{ damaged"


def test_a_target_file_held_by_another_program_is_asked_for_again(root, monkeypatch) -> None:
    from core import session

    (root / target_time.SETTINGS_FILE).write_text(json.dumps(_targets((WHERE, 448.0))), encoding="utf-8")
    real = session.read_json

    def held(path):
        raise PermissionError(13, "held")

    monkeypatch.setattr(session, "read_json", held)
    assert target_time.read_with_problem()[1] == target_time.UNREADABLE
    monkeypatch.setattr(session, "read_json", real)
    settings, problem = target_time.read_with_problem()
    assert problem == "" and len(settings["targets"]) == 1, "the held answer was remembered"


def test_a_target_typed_with_a_point_for_the_colon_is_asked_again() -> None:
    with pytest.raises(ValueError, match="minutes:seconds"):
        target_time.parse_time("7.28")
    assert target_time.parse_time("7:28") == 448.0 and target_time.parse_time("61.5") == 61.5


def test_a_save_that_windows_refuses_is_a_sentence(root, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    def refused(*args, **kwargs):
        raise PermissionError(13, "held")

    monkeypatch.setattr(target_time, "write_settings", refused)
    client = TestClient(serve.app, base_url="http://127.0.0.1:8765")
    answer = client.post("/api/target/settings", json={**WHERE, "time": "7:20.000"})
    assert answer.status_code == 400 and "could not be saved" in answer.json()["detail"]


# -------------------------------------------------------------------------------- the friend's choice
def test_a_friend_s_choice_is_never_written_over_entries_it_cannot_read(root) -> None:
    path = root / friend_reference.SETTINGS_FILE
    good = {**WHERE, "folder": "a-drive", "lap": 2, "driver": "Alice"}
    path.write_text(json.dumps({"v": 1, "choices": [good, {"lap": "x"}]}), encoding="utf-8-sig")
    before = path.read_bytes()
    assert friend_reference.choice_for(*WHERE.values())[0].lap == 2
    with pytest.raises(ValueError, match="nothing was changed"):
        friend_reference.write_choice(*OTHER.values(), "b-drive", 1)
    with pytest.raises(ValueError, match="nothing was changed"):
        friend_reference.clear_choice(*WHERE.values())
    assert path.read_bytes() == before


def test_the_backup_takes_the_driver_s_own_settings() -> None:
    assert {target_time.SETTINGS_FILE, friend_reference.SETTINGS_FILE} <= set(backup.SETTINGS_FILES)


# ----------------------------------------------------------------------------------- names in scripts
def test_a_driver_name_cannot_end_the_page_s_script() -> None:
    name = "</script><img src=x onerror=alert(1)>"
    text = serve_tabs._in_script({"name": name, "list": [1, None]})
    assert "<" not in text and json.loads(text) == {"name": name, "list": [1, None]}
    source = Path(serve_tabs.__file__).read_text(encoding="utf-8")
    for line in source.splitlines():
        if "<script>const" in line:
            assert "json.dumps(" not in line or "GRIP" in line, line
    assert "${lapName(lap)}" not in source and "lapName(lap) + star" not in source


# ------------------------------------------------------------------------------------ the Career page
def _entry(count: int = 30) -> dict:
    outline = [0, 0, 1000, 0, 1000, 1000, 0, 1000, 0, 0]
    return {"track": "Ring", "layout": "GP", "laps": count, "dense": False,
            "collection": [{"lap": n, "time_s": 100.0 + n, "date_utc": "2026-12-01T10:00:00Z",
                            "best": n == 0, "ink": 0.5, "o": outline, "href": "/x"}
                           for n in range(count)]}


def test_a_saved_collection_draws_every_lap_inside_its_own_cell() -> None:
    inner, width, height = career._collection_standalone(_entry())
    assert (width, height) == (23 * 46.0, 2 * 58.0)
    boxes = re.findall(r'<svg x="1" y="1" width="44" height="44" viewBox="0 0 1000 1000"><path', inner)
    assert len(boxes) == 30 == inner.count("<path")


def test_each_record_is_drawn_below_the_one_before_it() -> None:
    entry = {"laps": 10, "staircase": [
        {"lap_index": 0, "time_s": 460.0, "gain_s": None, "date_utc": "2026-11-28T10:00:00Z"},
        {"lap_index": 3, "time_s": 450.0, "gain_s": 10.0, "date_utc": "2026-11-29T10:00:00Z"},
        {"lap_index": 6, "time_s": 435.0, "gain_s": 15.0, "date_utc": "2026-12-07T10:00:00Z"}]}
    drawn = career._staircase_inner(entry)
    heights = [float(value) for value in re.findall(r'<circle[^>]* cy="([0-9.]+)"', drawn)]
    assert len(heights) == 3 and heights == sorted(heights) and heights[0] < heights[-1]
    path = re.search(r'class="step" d="([^"]+)"', drawn).group(1)
    assert path.count("V") == 2 and path.endswith("H974.0"), "the best stands until the last lap"


def test_the_career_page_starts_nothing_while_a_drive_is_recorded(tmp_path, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    started: list[object] = []
    monkeypatch.setattr(career, "recording_now", lambda *a, **k: True)
    monkeypatch.setattr(career, "start_build", lambda *a, **k: started.append(1) or True)
    monkeypatch.setattr(career, "pool_key", lambda *a, **k: pytest.fail("the drives were looked through"))
    monkeypatch.setattr(career, "last_snapshot", lambda *a, **k: None)
    client = TestClient(serve.app, base_url="http://127.0.0.1:8765")
    page = client.get("/career")
    assert page.status_code == 200 and "when you have finished driving" in page.text
    assert started == []
    monkeypatch.setattr(career, "refresh", lambda *a, **k: pytest.fail("a build ran beside a drive"))
    assert career_worker.main(["--pool", str(tmp_path), "--quiet"]) == 0


def test_a_drive_that_begins_while_the_build_waited_stops_it(tmp_path, monkeypatch) -> None:
    sessions, cache = tmp_path / "sessions", tmp_path / "cache"
    sessions.mkdir()
    monkeypatch.setattr(career, "recording_now", lambda *a, **k: True)
    monkeypatch.setattr(career, "build_snapshot", lambda *a, **k: pytest.fail("built beside a drive"))
    answer = career.refresh(sessions, cache_dir=cache)
    assert answer["built"] is False and answer["why"] == career.RECORDING
    # ... and one that begins during the build is not followed by another build
    built: list[int] = []
    asked = iter([False, True, True])
    monkeypatch.setattr(career, "recording_now", lambda *a, **k: next(asked))
    monkeypatch.setattr(career, "pool_key", lambda *a, **k: f"key {len(built)}")
    monkeypatch.setattr(career, "build_snapshot", lambda base, key=None: built.append(1) or {
        "v": career.CACHE_VERSION, "key": key, "built_s": 0.0, "summary": {}, "tracks": {}})
    career.refresh(sessions, cache_dir=cache)
    assert built == [1]


def test_a_page_that_is_never_prepared_stops_asking() -> None:
    script = career.preparing_script("abc")
    assert "tries < 2" in script and "simcoach.career.tries" in script and "three times" in script


def test_a_cache_that_cannot_be_locked_is_said(tmp_path, monkeypatch) -> None:
    sessions, cache = tmp_path / "sessions", tmp_path / "cache"
    sessions.mkdir()
    cache.mkdir()
    refused = folder_lock.Lock(folder=cache, path=cache / "x", held=False, note="cannot be opened")
    monkeypatch.setattr(folder_lock, "try_acquire", lambda *a, **k: refused)
    answer = career.status(sessions, cache_dir=cache, key="k")
    assert answer["state"] == "failed" and "cannot be opened" in answer["why"]


def test_a_single_record_is_named_and_stands_to_the_last_lap() -> None:
    drawn = career._staircase_inner({"laps": 10, "staircase": [
        {"lap_index": 0, "time_s": 460.0, "gain_s": None, "date_utc": "2026-11-28T10:00:00Z"}]})
    assert re.search(r'class="step" d="M[^"]+H974\.0"', drawn) and "7:40.000" in drawn.split("</circle>")[1]


def test_the_last_snapshot_says_when_it_was_made_and_is_this_folder_s(tmp_path) -> None:
    sessions, cache = tmp_path / "sessions", tmp_path / "cache"
    sessions.mkdir()
    career.refresh(sessions, cache_dir=cache)
    kept = career.last_snapshot(sessions, cache_dir=cache)
    assert kept is not None and re.search(r"from \d+ [A-Z][a-z]{2} \d\d:\d\d", career.while_recording_note(kept))
    assert career.last_snapshot(tmp_path / "another", cache_dir=cache) is None


def test_a_build_that_stopped_is_told_from_one_that_runs(tmp_path) -> None:
    sessions, cache = tmp_path / "sessions", tmp_path / "cache"
    sessions.mkdir()
    cache.mkdir()
    assert career.status(sessions, cache_dir=cache, key="k")["state"] == "idle"
    with folder_lock.folder_lock(cache) as held:
        assert held.held
        assert career.status(sessions, cache_dir=cache, key="k")["state"] == "building"
    career.refresh(sessions, cache_dir=cache)
    assert career.status(sessions, cache_dir=cache)["state"] == "ready"


def test_a_snapshot_that_cannot_be_written_is_a_failure_and_says_so(tmp_path, monkeypatch) -> None:
    sessions, cache = tmp_path / "sessions", tmp_path / "cache"
    sessions.mkdir()

    def full(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(career, "_write_json_compact", full)
    with pytest.raises(OSError):
        career.refresh(sessions, cache_dir=cache)
    assert career.status(sessions, cache_dir=cache)["state"] == "failed"


def test_a_pool_that_changed_during_the_build_is_built_again(tmp_path, monkeypatch) -> None:
    sessions, cache = tmp_path / "sessions", tmp_path / "cache"
    sessions.mkdir()
    keys = iter(["one", "two", "two", "two"])
    monkeypatch.setattr(career, "pool_key", lambda *a, **k: next(keys))
    monkeypatch.setattr(career, "build_snapshot", lambda base, key=None: {
        "v": career.CACHE_VERSION, "key": key, "built_s": 0.0, "summary": {}, "tracks": {}})
    assert career.refresh(sessions, cache_dir=cache)["key"] == "two"


# ------------------------------------------------------------------------------------ the map picture
def _jpeg(width: int, height: int, *, orientation: int | None = None, end: bool = True) -> bytes:
    exif = b""
    if orientation is not None:
        tiff = (b"II*\x00" + (8).to_bytes(4, "little") + (1).to_bytes(2, "little")
                + (0x0112).to_bytes(2, "little") + (3).to_bytes(2, "little") + (1).to_bytes(4, "little")
                + orientation.to_bytes(2, "little") + b"\x00\x00" + b"\x00" * 4)
        body = b"Exif\x00\x00" + tiff
        exif = b"\xff\xe1" + (len(body) + 2).to_bytes(2, "big") + body
    frame = b"\xff\xc0" + (17).to_bytes(2, "big") + b"\x08" + height.to_bytes(2, "big") \
        + width.to_bytes(2, "big") + b"\x03" + b"\x00" * 9
    scan = b"\xff\xda" + (8).to_bytes(2, "big") + b"\x01\x01\x00\x00\x3f\x00"
    return b"\xff\xd8" + exif + frame + scan + b"\x00" * 300 + (b"\xff\xd9" if end else b"")


@pytest.mark.parametrize("orientation,size", [(None, (200, 100)), (1, (200, 100)), (3, (200, 100)),
                                              (6, (100, 200)), (8, (100, 200))])
def test_a_photo_taken_on_its_side_is_measured_as_it_is_shown(orientation, size) -> None:
    assert satellite.image_info(_jpeg(200, 100, orientation=orientation))[1:] == size


def test_a_picture_that_is_not_whole_is_refused(root) -> None:
    with pytest.raises(satellite.PictureError, match="not complete"):
        satellite.store_upload("AMS2", "Ring", "GP", _jpeg(200, 100, end=False))
    assert satellite.store_upload("AMS2", "Ring", "GP", _jpeg(200, 100))["image"]["width"] == 200
    with pytest.raises(satellite.PictureError):
        satellite.image_info(b"\xff\xd8" + b"\x00" * 2_000_000)


@pytest.mark.parametrize("behind", [b"", b"\x00" * 512, b"SEFH" + b"\x01" * 200 + b"SEFT",
                                    b"\x00\x00\x00\x18ftypmp42" + b"\x07" * 5000])
def test_a_phone_s_own_bytes_behind_a_photo_do_not_matter(behind) -> None:
    scan = b"\xff\xda" + (8).to_bytes(2, "big") + b"\x01\x01\x00\x00\x3f\x00" + b"\x12\xff\x00\x34" * 40
    photo = _jpeg(200, 100, orientation=6, end=False)[:-310] + scan
    assert satellite._whole_picture(photo + b"\xff\xd9" + behind)
    assert not satellite._whole_picture(photo), "a photo cut off in its data"


def test_a_download_cut_off_on_the_way_is_a_sentence(monkeypatch) -> None:
    class Answer(io.BytesIO):
        headers = {"Content-Length": "200000"}

    class Opener:
        def open(self, request, timeout):
            return Answer(b"x" * 3000)

    monkeypatch.setattr(urllib.request, "build_opener", lambda *a: Opener())
    with pytest.raises(satellite.PictureError, match="cut off"):
        satellite._request_bytes("https://example.test/x", opener=None, timeout=5.0, limit=10 ** 6,
                                 what="the picture service")


def test_the_service_cannot_send_the_app_to_another_address() -> None:
    import urllib.error

    request = urllib.request.Request("https://maps.example/one")
    handler = satellite._SameHost()
    with pytest.raises(urllib.error.URLError):
        handler.redirect_request(request, None, 302, "", {}, "https://other.example/two")
    with pytest.raises(urllib.error.URLError):
        handler.redirect_request(request, None, 302, "", {}, "http://maps.example/two")
    assert handler.redirect_request(request, None, 302, "", {}, "https://maps.example/two") is not None


def test_the_download_is_offered_only_where_the_picture_can_be_placed(root) -> None:
    fitted = satellite.picture_state("AMS2", "Nurburgring_2020", "Nordschleife_2025_24hr")
    assert fitted["source"] is not None and not fitted["unplaced"]
    unfitted = satellite.picture_state("AMS2", "Nurburgring_2020", "Nurburgring_2020_Sprint")
    assert unfitted["source"] is None and unfitted["unplaced"]
    words = satellite.panel_html("a-drive", unfitted)
    assert "satdownload" not in words and "has not been fitted" in words


def test_a_damaged_picture_record_is_a_sentence(root) -> None:
    satellite.store_upload("AMS2", "Ring", "GP", _jpeg(200, 100))
    key = satellite.track_key("AMS2", "Ring", "GP")
    for image in ({"file": "picture.jpg", "bytes": "x"}, ["a list"]):
        satellite.write_meta(key, {"schema": satellite.SCHEMA, "image": image})
        answer = satellite.picture_state("AMS2", "Ring", "GP")
        assert answer["present"] is False and answer["problem"]


def test_the_old_picture_comes_back_when_the_new_record_cannot_be_written(root, monkeypatch) -> None:
    first = _jpeg(200, 100)
    satellite.store_upload("AMS2", "Ring", "GP", first)
    folder = satellite.picture_directory(satellite.track_key("AMS2", "Ring", "GP"))

    def refused(*args, **kwargs):
        raise PermissionError(13, "held")

    monkeypatch.setattr(satellite, "write_meta", refused)
    with pytest.raises(OSError):
        satellite.store_upload("AMS2", "Ring", "GP", _jpeg(300, 150))
    assert (folder / "picture.jpg").read_bytes() == first


# ------------------------------------------------------------------------------------- the overlay gap
def test_the_overlay_works_out_no_gap_on_a_first_lap() -> None:
    plan = overlay_feed.Plan()
    plan.reference = overlay_feed.Curve(2, "x", [0.0, 1000.0, 2000.0], [0.0, 10.0, 20.0], {})
    plan.reference_row = {"number": 2, "time_s": 20.5}
    plan.where = dict(WHERE)
    state = {"recording": True, "live": {"lap": 1, "lap_dist_m": 1000.0, "lap_time_s": 1.0}}
    first = overlay_feed.build_snapshot(state, plan, target_settings=_targets((WHERE, 21.0)))
    assert first["reference"]["delta_s"] is None and first["target"]["gap_s"] is None
    state["live"]["lap"], state["live"]["lap_time_s"] = 2, 11.0
    second = overlay_feed.build_snapshot(state, plan, target_settings=_targets((WHERE, 21.0)))
    assert second["reference"]["delta_s"] == pytest.approx(1.0)
    # 1.0 s behind a lap whose official time is 20.5 s, against a target of 21.0 s
    assert second["target"]["gap_s"] == pytest.approx(0.5)


# ---------------------------------------------------------------------------------- the problem report
@pytest.mark.parametrize("path", [r"C:\Users\Jo Smith\Sim Coach\sessions\a-drive",
                                  r"\\server\my share\Jo Smith\x", r"D:\sim-coach\x"])
def test_a_folder_with_spaces_leaves_nothing_of_its_name(path) -> None:
    text, count = diagnostics.clean_detail(f"could not read {path} now")
    assert count >= 1 and "Smith" not in text and "\\" not in text and "sim-coach" not in text
    assert text.startswith("could not read") and text.endswith("now")


def test_a_name_with_a_space_goes_whole_and_a_long_line_is_quick() -> None:
    import time

    text, _count = diagnostics.clean_detail("folder C:\\Users\\Jo Smith is full", ["Jo Smith"])
    assert "Smith" not in text and "Jo" not in text and "\\" not in text and text.endswith("is full")
    started = time.perf_counter()
    diagnostics.clean_detail("C:/a " * 60_000)
    assert time.perf_counter() - started < 1.0


def test_the_release_check_opens_the_pages_as_the_driver_does(monkeypatch) -> None:
    """By hand there is no test host to let it in: the pages answer to this PC's own address only."""
    from installer import script_check

    monkeypatch.delenv("SIMCOACH_TEST_HOSTS", raising=False)
    pages = script_check.render_pages(Path(serve.__file__).resolve().parent.parent)
    assert {"main", "history", "lines"} <= set(pages)
