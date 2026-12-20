"""What 0.4.5 corrects in 0.4.4: the phone report's build, whose drive it is, and the backup.

* the phone report is built from **one look** at the sessions folder, in a process of its own for the
  app's listener, and its kept answer moves when the pool the ideal lap is summed over moves;
* a build that failed is tried again after `RETRY_S`;
* naming a drive names **every recording** of it, and the career page counts the owner's drives only;
* a car left standing in the pit menu is not recorded by the SimHub window;
* a backup carries the track data, leaves an unfinished drive out **and says so**, and is refused only
  while a drive is being recorded.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

import pytest

from core import backup, career, driver, phone_report, phone_report_worker, second_screen
from core import session as sessions
from laps import pb

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_backup import _drive as _backup_drive, stores  # noqa: E402,F401 - the fixture
from test_driver_name import _client, _drive, _fresh  # noqa: E402


# ------------------------------------------------------------------------------- the phone report
def _pool(tmp_path: Path) -> tuple[Path, Path]:
    base = tmp_path / "sessions"
    base.mkdir()
    return base, _drive(base, date_utc="2026-12-01T10:00:00Z", slow=True)


def test_a_quicker_drive_moves_the_kept_report_and_its_ideal_lap(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(phone_report, "POOL_TTL_S", 0.0)
    base, mine = _pool(tmp_path)
    cache = phone_report.PhoneReportCache(sessions_dir=base, directory=tmp_path / "cache")
    before = cache.build_now(mine)["ideal"]["time_s"]
    assert cache.lookup(mine)["ideal"]["time_s"] == before

    quicker = _drive(base, date_utc="2026-12-02T10:00:00Z")
    _fresh()
    assert cache.lookup(mine) is None, "the page went on showing the ideal lap of a smaller pool"
    after = cache.build_now(mine)["ideal"]["time_s"]
    assert after < before - 1.0

    driver.write(quicker, "Alice")
    _fresh()
    assert cache.lookup(mine) is None, "a driver's name did not move the kept ideal lap"
    assert cache.build_now(mine)["ideal"]["time_s"] == pytest.approx(before, abs=0.001)


def test_a_drive_being_recorded_does_not_move_the_kept_report(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(phone_report, "POOL_TTL_S", 0.0)
    base, mine = _pool(tmp_path)
    cache = phone_report.PhoneReportCache(sessions_dir=base, directory=tmp_path / "cache")
    key = cache.key(mine)
    running = tmp_path / "2026-12-03_1000_ams2_f3-ring_f-hit-g1"
    shutil.copytree(mine, running)
    (running / "session.inprogress").write_text("{}", encoding="utf-8")
    running = running.rename(base / running.name)
    for lap in range(3):
        os.utime(running / "session.json", (1_700_000_000 + lap,) * 2)      # the recorder's rewrite
        assert cache.key(mine) == key
    (running / "session.inprogress").unlink()
    assert cache.key(mine) != key


def test_the_build_takes_one_look_at_the_pool(tmp_path, monkeypatch) -> None:
    seen: list[bool] = []
    monkeypatch.setattr(phone_report, "_build",
                        lambda folder, **_kw: seen.append(sessions.current_walk() is not None) or {})
    phone_report.build(tmp_path / "any")
    assert seen == [True]


def test_the_app_s_own_listener_builds_the_report_in_another_process(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(second_screen, "_current", None)
    monkeypatch.setattr(second_screen.SecondScreen, "start", lambda self: None)
    screen = second_screen.start_in_process(port=0, state=dict, sessions_dir=tmp_path)
    assert screen._report_cache._build is phone_report.build_elsewhere


def test_the_other_process_gives_the_same_report(tmp_path) -> None:
    base, mine = _pool(tmp_path)
    here = phone_report.build(mine, sessions_dir=base)
    there = phone_report.build_elsewhere(mine, sessions_dir=base)
    moving = ("built_at", "build_s")
    assert {key: value for key, value in there.items() if key not in moving} == \
        json.loads(json.dumps({key: value for key, value in here.items() if key not in moving}))
    with pytest.raises(RuntimeError):
        phone_report.build_elsewhere(base / "no-such-drive", sessions_dir=base)


def test_the_worker_writes_the_report_of_the_lap_it_is_asked_for(tmp_path) -> None:
    base, mine = _pool(tmp_path)
    out = tmp_path / "report.json"
    assert phone_report_worker.main([f"--pool={base}", f"--session={mine.name}", "--lap=2",
                                     f"--out={out}"]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["session_id"] == mine.name and payload["corners"]["lap"] == 2


def test_a_build_that_failed_is_tried_again(tmp_path, monkeypatch) -> None:
    base, mine = _pool(tmp_path)
    asked: list[int] = []

    def busy_once(folder, **_kw):
        asked.append(1)
        if len(asked) == 1:
            raise PermissionError("another program had the file open")
        return {"v": phone_report.REPORT_VERSION, "session_id": mine.name}

    cache = phone_report.PhoneReportCache(sessions_dir=base, directory=tmp_path / "cache", build=busy_once)
    try:
        cache.status(mine)
        deadline = time.monotonic() + 10
        while cache.failure(mine) is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert cache.status(mine)[1] == "failed" and len(asked) == 1     # said, not retried at once
        monkeypatch.setattr(phone_report, "RETRY_S", 0.0)
        assert cache.status(mine)[1] == "building"
        assert cache.wait(mine)["session_id"] == mine.name
    finally:
        cache.stop()


def test_old_kept_reports_are_dropped(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(phone_report, "KEPT_FILES", 3)
    cache = phone_report.PhoneReportCache(sessions_dir=tmp_path, directory=tmp_path / "cache")
    (tmp_path / "cache").mkdir()
    for index in range(6):
        cache._write_disk(f"k{index}", {"n": index})
        os.utime(tmp_path / "cache" / f"k{index}.json", (1_700_000_000 + index,) * 2)
    cache._drop_old_files()
    assert sorted(path.stem for path in (tmp_path / "cache").glob("*.json")) == ["k3", "k4", "k5"]


def test_every_lap_row_is_the_grid_itself(tmp_path) -> None:
    """A timed lap's row is a link. With the grid on the list item the link was its only child, so
    the number, the time and the gap ran into each other at 375 px."""
    base, mine = _pool(tmp_path)
    page = phone_report.render(phone_report.build(mine, sessions_dir=base), token="t")
    rows = re.findall(r'<li class="lap[^"]*">(<\w+[^>]*>)', page)
    assert rows and all('class="laprow"' in row for row in rows)
    assert re.search(r"\.laprow \{ display: grid;", page)
    assert not re.search(r"li\.lap \{[^}]*grid", page)


# ----------------------------------------------------------------------------------- whose drive
def test_naming_one_recording_names_the_whole_drive(tmp_path, monkeypatch) -> None:
    client, base = _client(monkeypatch, tmp_path)
    copy = _drive(base, date_utc="2026-01-01T10:00:00Z", source="simhub", laps=3)
    native = _drive(base, date_utc="2026-01-01T10:00:02Z", source="native", laps=3)
    other = _drive(base, date_utc="2026-01-05T10:00:00Z", source="native", slow=True, laps=3)
    _fresh()
    assert set(pb.windows_of(copy)) == set(pb.windows_of(native)) == {copy, native}

    for named in (copy, native):
        answer = client.post(f"/api/sessions/{named.name}/driver", json={"driver": "Alice"})
        assert answer.status_code == 200, answer.text
        assert set(answer.json()["recordings"]) == {copy.name, native.name}
        assert driver.key(copy) == driver.key(native) == "Alice" and driver.key(other) == ""
        assert [best.session_id for best in pb.personal_bests([copy, native, other])] == [other.name]
        cleared = client.post(f"/api/sessions/{named.name}/driver", json={"driver": ""})
        assert cleared.status_code == 200 and driver.key(copy) == driver.key(native) == ""


def test_a_half_named_drive_is_made_whole(tmp_path, monkeypatch) -> None:
    client, base = _client(monkeypatch, tmp_path)
    copy = _drive(base, date_utc="2026-01-01T10:00:00Z", source="simhub", laps=3)
    native = _drive(base, date_utc="2026-01-01T10:00:02Z", source="native", laps=3)
    driver.write(copy, "Alice")
    _fresh()
    client.post(f"/api/sessions/{copy.name}/driver", json={"driver": "Alice"})
    assert driver.key(native) == "Alice"


def test_a_name_that_cannot_be_written_everywhere_is_written_nowhere(tmp_path, monkeypatch) -> None:
    client, base = _client(monkeypatch, tmp_path)
    copy = _drive(base, date_utc="2026-01-01T10:00:00Z", source="simhub", laps=3)
    native = _drive(base, date_utc="2026-01-01T10:00:02Z", source="native", laps=3)
    _fresh()
    real = driver.write

    def refuse_the_second(folder, name):
        if Path(folder) == native and name:
            raise PermissionError("the disk said no")
        return real(folder, name)

    monkeypatch.setattr(driver, "write", refuse_the_second)
    answer = client.post(f"/api/sessions/{copy.name}/driver", json={"driver": "Alice"})
    assert answer.status_code == 500 and "nothing was changed" in answer.json()["detail"]
    assert driver.key(copy) == driver.key(native) == ""


def test_the_career_counts_the_owner_s_drives_only(tmp_path) -> None:
    base = tmp_path / "sessions"
    base.mkdir()
    _drive(base, date_utc="2026-12-01T10:00:00Z", slow=True)
    _fresh()
    alone = career.career_summary(base)["totals"]
    friend = _drive(base, date_utc="2026-12-02T10:00:00Z")
    _fresh()
    both = career.career_summary(base)["totals"]
    assert both["drives"] == 2 and both["km"] > alone["km"] > 0
    driver.write(friend, "Alice")
    _fresh()
    summary = career.career_summary(base)
    assert summary["totals"] == alone
    assert summary["other_drivers"] == [friend.name] and summary["skipped"] == []
    career.refresh(base)                       # the page reads the kept snapshot, not the lap files
    assert "Left out: 1 drive with another driver" in career.career_body(base)


# ------------------------------------------------------------------------------------ the backup
def test_the_track_data_travels_and_never_replaces_this_install_s_own(stores, tmp_path) -> None:  # noqa: F811
    (stores / "sessions").mkdir()
    _backup_drive(stores / "sessions", laps=1)
    tracks = tmp_path / "data"
    (tracks / "osm").mkdir(parents=True)
    (tracks / "mine-names.json").write_text('{"mine": 1}', encoding="utf-8")
    (tracks / "shipped-names.json").write_text('{"old": 1}', encoding="utf-8")
    (tracks / "osm" / "relation-1.json").write_text("{}", encoding="utf-8")
    (tracks / "tool.py").write_text("print()", encoding="utf-8")
    made = backup.backup_everything(stores / "sessions", stores, out_dir=stores / "backups",
                                    tracks_dir=tracks)
    new, theirs = tmp_path / "new", tmp_path / "newdata"
    theirs.mkdir()
    (theirs / "shipped-names.json").write_text('{"new": 1}', encoding="utf-8")
    result = backup.restore_backup(made["path"], new / "sessions", new, tracks_dir=theirs)
    assert json.loads((theirs / "mine-names.json").read_text(encoding="utf-8")) == {"mine": 1}
    assert (theirs / "osm" / "relation-1.json").is_file()
    assert json.loads((theirs / "shipped-names.json").read_text(encoding="utf-8")) == {"new": 1}
    assert result["kept"] == ["track-data/shipped-names.json"]
    assert not list(theirs.rglob("*.py")), "only data travels, never a program"


def test_an_unfinished_drive_is_left_out_and_named(stores) -> None:  # noqa: F811
    base = stores / "sessions"
    base.mkdir()
    whole = _backup_drive(base, laps=1)
    cut = _backup_drive(base, laps=1, date="2026-09-02T10:00:00Z")
    (cut / "session.inprogress").write_text('{"pid": -1}', encoding="utf-8")
    made = backup.backup_everything(base, stores, out_dir=stores / "backups")
    assert made["drives"] == 1
    assert f"NOT in it: {cut.name}" in made["sentence"]
    assert f"sessions/{cut.name}" in {row["path"] for row in made["excluded"]}
    assert whole.name not in made["sentence"]


def test_no_backup_while_a_drive_is_being_recorded(stores, monkeypatch) -> None:  # noqa: F811
    from ingest import lifecycle

    base = stores / "sessions"
    base.mkdir()
    folder = _backup_drive(base, laps=1)
    (folder / "session.inprogress").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(lifecycle, "is_recording", lambda path: Path(path) == folder)
    with pytest.raises(backup.BackupRefused) as refused:
        backup.backup_everything(base, stores, out_dir=stores / "backups")
    assert "being recorded now" in str(refused.value)
    assert not (stores / "backups").exists()


# ------------------------------------------------------------------------- the pit menu (SimHub)
def test_the_bridge_reads_the_games_own_state_beside_simhubs_two_flags() -> None:
    """SimHub has no name for AMS2's "in the menu, clock running", so its two flags stay false there."""
    code = (Path(__file__).resolve().parent.parent / "simhub" / "SimCoachBridge.cs").read_text(
        encoding="utf-8")
    assert "GetRawDataObject()" in code and '"mGameState"' in code
    assert "private const int GamePlaying = 2;" in code
    assert "state.Value != GamePlaying && !paused) inMenu = true;" in code
    assert '\\"game_state\\":' in code, "the hello must say whether the state could be read"
    # the state is part of what decides a resend, so leaving the pits is sent at once
    assert code.index("inMenu = true;") < code.index("string signature = body.ToString()")


def test_a_car_parked_in_the_pit_menu_is_not_recorded(tmp_path) -> None:
    """The rig, 2026-12-19: 13 hours in the pit menu became one lap of 2,264,288 rows.

    The parked car's speed kept trembling by hundredths of a km/h, so no frame was a repeat; only the
    menu flag can keep them out. The time in the menu must not be in the lap time either.
    """
    from ingest.service import RecorderService
    from ingest.simhub import SimHubAdapter, encode_frame
    from laps import columns as lap_columns
    from laps.split import paused_seconds
    from test_simhub_audit import _hello, _send, _wait

    adapter = SimHubAdapter(0)
    service = RecorderService(adapter, tmp_path / "sessions")
    service.start()
    try:
        assert _wait(lambda: adapter.port() > 0)
        _send(adapter, _hello())
        for step in range(20):
            _send(adapter, encode_frame(1000.0 + step * 16.0,
                                        {"speed_kmh": 100.0 + step, "lap_dist_m": 10.0 + step},
                                        paused=False, in_menu=False))
        assert _wait(lambda: service.state()["frames_written"] == 20), service.state()
        for step in range(300):
            _send(adapter, encode_frame(1320.0 + step * 16.0,
                                        {"speed_kmh": 0.01 + 0.01 * (step % 35), "lap_dist_m": 297.6,
                                         "rpm": 0.0, "fuel_l": 49.0},
                                        paused=False, in_menu=True))
        assert _wait(lambda: service.state()["paused"]), service.state()
        time.sleep(0.3)
        assert service.state()["frames_written"] == 20, "a parked car was recorded"
        assert service.state()["recording"] is True, "the drive must stay open in the pit menu"
        for step in range(20):
            _send(adapter, encode_frame(6120.0 + step * 16.0,
                                        {"speed_kmh": 50.0 + step, "lap_dist_m": 298.0 + step},
                                        paused=False, in_menu=False))
        assert _wait(lambda: service.state()["frames_written"] >= 40), service.state()
    finally:
        service.stop()
    folder = next((tmp_path / "sessions").iterdir())
    rows = [row for path in lap_columns.lap_files(folder)
            for row in lap_columns.load(path).dict_rows()]
    assert paused_seconds(rows) == pytest.approx(4.816, abs=0.1)


# ------------------------------------------------------------------- finding the report, and the box
def test_the_phone_report_is_a_link_on_every_page_and_has_its_own_code(tmp_path, monkeypatch) -> None:
    from test_second_screen import a_drive

    monkeypatch.setattr(second_screen, "local_addresses", lambda **_: ["192.168.1.100"])
    screen = second_screen.SecondScreen(port=0, token_file=tmp_path / "token", state=lambda: a_drive())
    monkeypatch.setattr(second_screen, "_current", screen)
    footer = second_screen.chrome()
    outside = re.sub(r"(?s)<details.*?</details>", "", footer)
    assert ">Drive report on your phone</a>" in outside, "the link is hidden in the closed line again"
    assert "#report" in outside
    page = screen.pairing_html(peer="127.0.0.1")
    part = page.split('id="report"', 1)[1]
    assert second_screen.qr_svg(screen.urls("192.168.1.100")["report"]) in part
    assert second_screen.qr_svg(screen.urls("192.168.1.100")["live"]) not in part


def test_no_report_code_without_an_address_a_phone_can_use(tmp_path, monkeypatch) -> None:
    from test_second_screen import a_drive

    monkeypatch.setattr(second_screen, "local_addresses", lambda **_: [])
    screen = second_screen.SecondScreen(port=0, token_file=tmp_path / "token", state=lambda: a_drive())
    page = screen.pairing_html(peer="127.0.0.1")
    assert 'id="report"' in page and 'class="qr"' not in page


def test_the_driver_box_is_wide_enough_for_its_hint() -> None:
    from core import serve

    page = serve._page(serve._import_control(), "var x = 1;")
    assert "#importdriver { width: 17em; max-width: 100%;" in page


# -------------------------------------------------------------------- whose drive it is, in hard cases
def _online(tmp_path, monkeypatch):
    """The owner and a friend in one online session: the friend's native drive, started 10 s later."""
    client, base = _client(monkeypatch, tmp_path)
    mine = _drive(base, date_utc="2026-01-01T10:00:00Z", source="simhub", laps=3, slow=True)
    theirs = _drive(base, date_utc="2026-01-01T10:00:10Z", source="native", laps=3)
    _fresh()
    return client, base, mine, theirs


@pytest.mark.parametrize("imported_as", ["Alise", ""])
def test_a_friends_name_never_lands_on_the_owners_drive(tmp_path, monkeypatch, imported_as) -> None:
    client, _base, mine, theirs = _online(tmp_path, monkeypatch)
    if imported_as:
        driver.write(theirs, imported_as)
        _fresh()
    assert pb.windows_of(theirs) == [theirs]
    answer = client.post(f"/api/sessions/{theirs.name}/driver", json={"driver": "Alice"})
    assert answer.json()["recordings"] == [theirs.name]
    assert driver.key(theirs) == "Alice" and driver.key(mine) == ""


def test_a_short_drive_with_no_lap_to_compare_is_still_one_drive(tmp_path, monkeypatch) -> None:
    _client(monkeypatch, tmp_path)
    base = tmp_path / "sessions"
    copy = _drive(base, date_utc="2026-01-01T10:00:00Z", source="simhub", laps=1)
    native = _drive(base, date_utc="2026-01-01T10:00:02Z", source="native", laps=1)
    _fresh()
    assert set(pb.windows_of(copy)) == {copy, native}


def test_a_name_written_by_the_other_window_counts_at_once(tmp_path, monkeypatch) -> None:
    """Two windows run; the one that did not write the name cannot have its memory cleared by it."""
    from analysis import theory

    _client_, base, mine, theirs = _online(tmp_path, monkeypatch)
    before = theory.theoretical_best(mine, folders=[mine, theirs]).time_s
    drives = career.career_summary(base)["totals"]["drives"]
    (theirs / "driver.json").write_text('{"v": 1, "driver": "Alice"}', encoding="utf-8")
    assert theory.theoretical_best(mine, folders=[mine, theirs]).time_s > before
    assert {Path(str(row.folder)).name for row in pb.personal_bests([mine, theirs])
            if getattr(row, "driver", "") == ""} == {mine.name}
    assert career.career_summary(base)["totals"]["drives"] <= drives


def test_an_ideal_drawn_from_another_drivers_lap_is_not_kept(tmp_path, monkeypatch) -> None:
    from core import serve
    from laps import facts

    _client_, _base, mine, theirs = _online(tmp_path, monkeypatch)
    number, path = next(iter(facts.laps_of(theirs).items()))
    drawn_from = [[theirs.name, number, *facts.fingerprint(path)[:2]]]
    assert serve._contributors_stand(drawn_from, "")
    driver.write(theirs, "Alice")
    assert not serve._contributors_stand(drawn_from, "")
    assert serve._contributors_stand(drawn_from, "Alice")


def test_naming_a_drive_does_not_read_it_again(tmp_path, monkeypatch) -> None:
    from core import serve
    from laps import facts

    client, base = _client(monkeypatch, tmp_path)
    copy = _drive(base, date_utc="2026-01-01T10:00:00Z", source="simhub", laps=3)
    native = _drive(base, date_utc="2026-01-01T10:00:02Z", source="native", laps=3)
    _fresh()
    for folder in (native, copy):
        assert client.get(f"/session/{folder.name}").status_code == 200
    held = {folder: facts.drive_path(folder).read_bytes() for folder in (copy, native)}
    assert facts.drive_state(copy)["twin"] == native.name
    client.post(f"/api/sessions/{copy.name}/driver", json={"driver": "Alice"})
    assert {folder: facts.drive_path(folder).read_bytes() for folder in (copy, native)} == held
    assert serve.name_a_drive(copy.name, {"driver": ""})["driver"] == ""


def test_the_sweeps_stamp_moves_with_a_name_and_not_without_one(tmp_path, monkeypatch) -> None:
    from core import warm

    _client_, _base, mine, theirs = _online(tmp_path, monkeypatch)
    before = warm._sweep_digest([mine, theirs], [1])
    driver.write(theirs, "Alice")
    assert warm._sweep_digest([mine, theirs], [1]) != before
    driver.write(theirs, "")
    assert warm._sweep_digest([mine, theirs], [1]) == before


@pytest.mark.parametrize("text", ['{"v": "abc"}', '{"v": [1]}', '{"v": 1e999}', "[" * 100_000])
def test_an_odd_name_file_is_a_sentence_and_can_be_put_right(tmp_path, monkeypatch, text) -> None:
    client, base = _client(monkeypatch, tmp_path)
    folder = _drive(base, date_utc="2026-01-01T10:00:00Z")
    (folder / "driver.json").write_text(text, encoding="utf-8")
    _fresh()
    assert driver.unreadable(driver.key(folder))
    assert client.get("/history").status_code == 200
    assert client.post(f"/api/sessions/{folder.name}/driver", json={"driver": "Alice"}).status_code == 200
    assert driver.key(folder) == "Alice"


def test_a_name_file_that_was_open_for_a_moment_is_read_again(tmp_path, monkeypatch) -> None:
    folder = tmp_path / "drive"
    folder.mkdir()
    driver.write(folder, "Alice")
    real = Path.read_text

    def busy(self, *args, **kwargs):
        if self.name == "driver.json":
            raise PermissionError(13, "being used by another process")
        return real(self, *args, **kwargs)

    with monkeypatch.context() as held:
        held.setattr(Path, "read_text", busy)
        assert driver.unreadable(driver.key(folder))
    assert driver.key(folder) == "Alice"


# ----------------------------------------------------------------------- tips, the phone and the backup
def test_the_tips_are_the_newest_finished_drives(tmp_path) -> None:
    from analysis import tips

    base = tmp_path / "sessions"
    base.mkdir()
    done = _drive(base, date_utc="2026-01-01T10:00:00Z")
    now = _drive(base, date_utc="2026-01-02T10:00:00Z")
    (now / "session.inprogress").write_text("{}", encoding="utf-8")
    assert tips.newest_drive(base) == done
    assert len(tips.recent_drives(base)) == 1


@pytest.mark.parametrize("lap", ["%C2%B2", "9" * 5000, "x"])
def test_an_odd_lap_number_in_the_phones_address_is_no_error(tmp_path, lap) -> None:
    from test_second_screen import a_drive

    screen = second_screen.SecondScreen(port=0, token_file=tmp_path / "token", state=lambda: a_drive(),
                                        sessions_dir=tmp_path)
    assert screen.handle("GET", f"/report?t={screen.token}&lap={lap}", "127.0.0.1").status in (200, 404)


def _one_backup(stores) -> Path:
    base = stores / "sessions"
    base.mkdir()
    for day in (1, 2):
        _backup_drive(base, laps=2, date=f"2026-09-0{day}T10:00:00Z")
    made = backup.backup_everything(base, stores, out_dir=stores / "backups")
    return Path(made["path"])


def test_a_restore_that_stops_half_way_leaves_nothing_behind(stores, tmp_path, monkeypatch) -> None:  # noqa: F811
    archive = _one_backup(stores)
    target = tmp_path / "new-pc"
    real, moved = os.replace, []

    def full(source, goal):
        if ".restore-" in str(source):
            moved.append(goal)
            if len(moved) >= 5:
                raise OSError(28, "No space left on device")
        return real(source, goal)

    with monkeypatch.context() as held:
        held.setattr(backup.os, "replace", full)
        held.setattr(backup.shutil, "move", full)
        with pytest.raises(backup.BackupError) as stopped:
            backup.restore_backup(archive, target / "sessions", target)
    assert "taken away again" in str(stopped.value)
    assert not [path for path in target.rglob("*") if path.is_file()]
    assert backup.restore_backup(archive, target / "sessions", target)["restored"]["drives"] == 2


def test_every_kind_of_damage_is_said(stores) -> None:  # noqa: F811
    archive = _one_backup(stores)
    whole = archive.read_bytes()
    for place in range(200, len(whole) - 200, max(1, len(whole) // 60)):
        archive.write_bytes(whole[:place] + bytes([whole[place] ^ 0xFF]) + whole[place + 1:])
        try:
            assert isinstance(backup.verify_backup(archive)["ok"], bool)
        except backup.BackupError:
            pass


def test_a_drive_that_begins_during_a_backup_stops_it(stores, monkeypatch) -> None:  # noqa: F811
    from ingest import lifecycle

    base = stores / "sessions"
    base.mkdir()
    _backup_drive(base, laps=2)
    new = base / "2026-09-03_1000_new"
    clock = iter(range(0, 100_000, 2))
    monkeypatch.setattr(backup.time, "monotonic", lambda: float(next(clock)))
    monkeypatch.setattr(lifecycle, "is_recording", lambda path: Path(path) == new)
    walk = backup._collect

    def collected(*args, **kwargs):
        answer = walk(*args, **kwargs)
        new.mkdir()
        (new / "session.inprogress").write_text("{}", encoding="utf-8")
        return answer

    monkeypatch.setattr(backup, "_collect", collected)
    with pytest.raises(backup.BackupRefused, match="being recorded now"):
        backup.backup_everything(base, stores, out_dir=stores / "backups")
    assert not list((stores / "backups").glob("*"))


def test_the_sentence_after_save_name_is_there_after_the_reload() -> None:
    from core import serve

    script = serve._manage_js()
    kept = script.index("sessionStorage.setItem('simcoach.named'")
    assert "location.reload()" in script[kept:kept + 300], "the sentence is kept before the reload"
    assert "sessionStorage.getItem('simcoach.named')" in script


def test_one_lap_alike_does_not_make_two_drivers_one_drive() -> None:
    def laps(*times: float) -> dict:
        return {"lap_details": [{"type": "timed", "valid": True, "usable": True, "time_s": time_s,
                                 "number": n} for n, time_s in enumerate(times, 1)]}

    mine, theirs = laps(100.0, 101.0, 102.0, 103.0, 104.0), laps(97.0, 98.0, 102.3, 99.0, 95.0)
    assert not pb._laps_say_one_drive(mine, theirs, same_name=True)
    assert pb._laps_say_one_drive(mine, laps(100.02, 101.05, 102.0, 103.0), same_name=True)


def test_naming_one_native_drive_makes_no_other_drive_owe_anything(tmp_path, monkeypatch) -> None:
    from laps import facts

    client, base = _client(monkeypatch, tmp_path)
    native = _drive(base, date_utc="2026-01-01T10:00:00Z", source="native", laps=3)
    other = _drive(base, date_utc="2026-01-05T10:00:00Z", source="simhub", laps=3, slow=True)
    _fresh()
    assert client.get(f"/session/{other.name}").status_code == 200
    assert facts.drive_state(other)["fresh"] and facts.drive_state(other)["twin"] is None
    client.post(f"/api/sessions/{native.name}/driver", json={"driver": "Alice"})
    assert facts.drive_state(other)["fresh"], "an unrelated drive would be read again"


def test_settings_saved_during_a_restore_are_kept(stores, tmp_path, monkeypatch) -> None:  # noqa: F811
    (stores / "overlay-settings.json").write_text('{"old": 1}', encoding="utf-8")
    archive = _one_backup(stores)
    target = tmp_path / "new-pc"
    unpack = backup._extract_into

    def saved_meanwhile(*args):
        answer = unpack(*args)
        (target / "overlay-settings.json").write_text('{"mine": 1}', encoding="utf-8")
        return answer

    monkeypatch.setattr(backup, "_extract_into", saved_meanwhile)
    done = backup.restore_backup(archive, target / "sessions", target)
    assert json.loads((target / "overlay-settings.json").read_text(encoding="utf-8")) == {"mine": 1}
    assert "overlay-settings.json" in done["kept"]


def test_an_unreadable_name_is_put_back_when_the_other_folder_refuses(tmp_path, monkeypatch) -> None:
    client, base = _client(monkeypatch, tmp_path)
    copy = _drive(base, date_utc="2026-01-01T10:00:00Z", source="simhub", laps=3)
    native = _drive(base, date_utc="2026-01-01T10:00:02Z", source="native", laps=3)
    (copy / "driver.json").write_text("not json", encoding="utf-8")
    _fresh()
    write = driver.write

    def refuses(folder, name):
        if Path(folder) == native:
            raise PermissionError(13, "in use")
        return write(folder, name)

    monkeypatch.setattr(driver, "write", refuses)
    answer = client.post(f"/api/sessions/{copy.name}/driver", json={"driver": "Alice"})
    assert answer.status_code == 500 and "nothing was changed" in answer.json()["detail"]
    assert (copy / "driver.json").read_text(encoding="utf-8") == "not json"
