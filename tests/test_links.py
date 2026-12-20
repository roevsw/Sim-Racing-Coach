"""A layout whose finish is not its start, and a track or car changed during a run.

Nordschleife tourist: the timed lap ends at 19,090 m of a 20,817 m track, the game's lap counter moves
there, and the distance starts again at 0 m, 1.7 km further on. The recording is cut at both. The
drive of 2026-12-15 10:57 showed what that did: every stretch back to the start was an "invalid" lap of
21 to 25 s, and every real lap was "an in-lap ... the rows cover 92 % of the lap", so the drive had no
best lap, no ideal lap and no reference for the overlay.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from core import overlay_feed, second_screen
from core import session as core_session
from core.contract import Frame, SessionMeta, SourceStatus
from core.session import is_invalid_lap, lap_length_m, read_json, row_class, summary
from ingest import links, service as service_module
from ingest.live import LiveTracker
from ingest.recorder import Recorder
from ingest.service import RecorderService
from laps import facts
from laps.classify import LINK_TEXT, classify_lap, lap_kind, stated_lap
from laps.read import classify_folder

TRACK_M, FINISH_M = 4_000.0, 3_600.0
HZ = 20.0


@pytest.fixture(autouse=True)
def _own_store(tmp_path):
    facts.set_directory(tmp_path / "store")
    yield
    facts.set_directory(None)


def _frames(laps=((50.0, 1), (52.0, 1)), *, link_ms: float = 60.0, out_from: float = 3_700.0):
    """`(frame, lap crossed?)` of an out-lap, then per `(speed m/s, valid)` a timed lap and its link."""
    clock, counter = 0.0, 1
    stretches = [(out_from, TRACK_M, 40.0, 0)]
    for speed, valid in laps:
        stretches += [(0.0, FINISH_M, speed, valid), (FINISH_M, TRACK_M, link_ms, 0)]
    for index, (start, end, speed, valid) in enumerate(stretches):
        if index and start == FINISH_M:
            counter += 1                      # the game counts at the finish, never at the start
        at = start + 1.0
        while at < end:
            yield Frame(t_s=clock, lap=counter, values={
                "lap_dist_m": at, "speed_kmh": speed * 3.6, "lap_valid": valid, "throttle": 1.0,
                "brake": 0.0, "gear": 5, "x_m": at, "z_m": 0.0})
            clock += 1.0 / HZ
            at += speed / HZ


def _meta(**fields) -> SessionMeta:
    said = dict(track="Ring", layout="Tourist", car="C", car_class="K", date_utc="2026-01-01T00:00:00Z",
                game="AMS2", source="native_ams2", sample_hz=HZ, track_length_m=TRACK_M)
    return SessionMeta(**{**said, **fields})


def _record(base: Path, frames=None, **fields) -> Path:
    recorder = Recorder(base, _meta(**fields), {"channels": {}}, stream=False, frame_writes=False)
    recorder.worker_enabled = False
    for frame in frames if frames is not None else _frames():
        recorder.add(frame)
    return Path(recorder.close().root)


def _as_recorded_before(folder: Path) -> None:
    """The same drive as a build without the rule wrote it."""
    path = folder / "session.json"
    payload = read_json(path)
    del payload["lap_length_m"]
    for lap in payload["laps"]:
        if lap["type"] == "link":
            lap.update(type="timed", reason="game_invalid")
    path.write_text(json.dumps(payload), encoding="utf-8")


# ------------------------------------------------------------------------------------- the recording
def test_the_recorder_names_the_links_and_says_how_far_a_lap_runs(tmp_path):
    payload = read_json(_record(tmp_path) / "session.json")
    assert [lap["type"] for lap in payload["laps"]] == ["out", "timed", "link", "timed", "link"]
    assert [lap["valid"] for lap in payload["laps"]] == [False, True, False, True, False]
    assert payload["track_length_m"] == TRACK_M, "the track is as long as it was"
    assert payload["lap_length_m"] == pytest.approx(FINISH_M, abs=3.0)


def test_a_drive_without_links_has_the_file_it_always_had(tmp_path):
    def plain():
        for index in range(1600):
            at = (3_700.0 + index * 2.5) % TRACK_M
            yield Frame(t_s=index / HZ, lap=1 + (index >= 120),
                        values={"lap_dist_m": at, "speed_kmh": 180.0, "lap_valid": 1})

    payload = read_json(_record(tmp_path, plain()) / "session.json")
    assert "lap_length_m" not in payload
    assert "link" not in [lap["type"] for lap in payload["laps"]]
    assert lap_length_m(payload) == TRACK_M


# ------------------------------------------------------------------------------------------ the rule
def _lap(start: float, end: float, *, kmh: float, valid, length: float = TRACK_M, **context):
    rows = [{"t_s": i * 0.05, "lap_dist_m": start + i * (end - start) / 99.0, "speed_kmh": kmh,
             "lap_valid": valid} for i in range(100)]
    return classify_lap(rows, number=3, track_length_m=length, **context)


def test_a_link_begins_late_round_the_track_with_the_car_driving():
    verdict = _lap(FINISH_M, TRACK_M - 1, kmh=250.0, valid=0)
    assert (verdict.type, verdict.valid, verdict.reason) == ("link", False, "link")
    assert verdict.evidence["link"]["finish_m"] == FINISH_M


@pytest.mark.parametrize("what, fields", [
    ("the car stands: the game put it there", dict(kmh=2.0, valid=0)),
    ("the game accepted it", dict(kmh=250.0, valid=1)),
    ("nothing says whether the game accepted it", dict(kmh=250.0, valid=None)),
    ("the recording began there", dict(kmh=250.0, valid=0, is_first=True)),
    ("the session restarted before it", dict(kmh=250.0, valid=0, after_restart=True)),
    ("the track's length is not known", dict(kmh=250.0, valid=0, length=0.0)),
])
def test_anything_less_is_not_a_link(what, fields):
    assert _lap(FINISH_M, TRACK_M - 1, **fields).type != "link", what


def test_a_stretch_that_begins_half_way_round_is_not_a_link():
    assert _lap(0.5 * TRACK_M, TRACK_M - 1, kmh=250.0, valid=0).type != "link"


def test_a_link_is_not_an_invalid_lap():
    stated = stated_lap({"number": 3, "time_s": 21.4, "type": "link", "valid": False,
                         "reason": "game_invalid"}, track_length_m=20_817.4, span_m=1_728.0)
    assert (stated.type, stated.reason, stated.validity_text) == ("link", "link", LINK_TEXT)
    assert stated.why_not is None, "no sentence about what a whole lap needs"
    row = stated.to_dict()
    assert not is_invalid_lap(row) and row_class(row) == " class=link"
    assert is_invalid_lap({"type": "in", "valid": False}) and row_class({"valid": True}) == ""
    assert lap_kind("link") == "stretch from the finish to the start"


# ----------------------------------------------------------------------------------- the whole laps
def test_the_real_laps_are_whole_and_one_is_the_best(tmp_path):
    folder = _record(tmp_path)
    answer = summary(folder)
    rows = {row["number"]: row for row in answer["lap_details"]}
    assert rows[2]["type"] == "timed" and rows[2]["usable"] and rows[2]["whole"], rows[2]
    assert rows[4]["type"] == "timed" and rows[4]["usable"]
    assert answer["best_lap"]["number"] == 4
    assert answer["track_length_m"] == TRACK_M


def test_the_lap_length_outlives_its_links(tmp_path):
    from core import manage

    folder = _record(tmp_path)
    manage.delete_laps(folder, [3, 5])
    rows = {row["number"]: row for row in summary(folder)["lap_details"]}
    assert rows[2]["usable"] and rows[4]["usable"], rows


def test_the_report_compares_the_real_laps(tmp_path):
    from analysis.report import build_report

    report = build_report(_record(tmp_path))
    laps = {lap["number"]: lap for lap in report["laps"]}
    assert report["reference_lap"] == 4
    assert laps[2]["delta_s"] > 0 and laps[2]["coverage"] == pytest.approx(1.0, abs=0.01)
    assert laps[3]["type"] == "link" and laps[3]["delta_s"] is None
    assert "crashed" not in " ".join(report["notes"])


# ------------------------------------------------------------------------- drives recorded before
def test_an_older_drive_is_found_and_corrected_with_its_file_kept(tmp_path, capsys):
    sessions, backup = tmp_path / "sessions", tmp_path / "backup"
    folder = _record(sessions)
    expected = read_json(folder / "session.json")
    _as_recorded_before(folder)
    old = (folder / "session.json").read_bytes()

    assert links.main(["--sessions", str(sessions)]) == 0
    assert "nothing was written" in capsys.readouterr().out
    assert (folder / "session.json").read_bytes() == old

    links.main(["--sessions", str(sessions), "--apply", str(backup)])
    after = read_json(folder / "session.json")
    assert (backup / f"{folder.name}.session.json").read_bytes() == old
    assert after["laps"] == expected["laps"]
    assert after["lap_length_m"] == pytest.approx(expected["lap_length_m"], abs=0.01)
    assert links.find(sessions) == [], "a corrected drive is not found again"


def test_an_older_drive_answers_right_before_it_is_corrected_too(tmp_path):
    folder = _record(tmp_path)
    _as_recorded_before(folder)
    rows = {row["number"]: row for row in summary(folder)["lap_details"]}
    assert rows[3]["type"] == "link" and rows[2]["usable"], rows


def test_a_killed_drive_keeps_its_links_when_it_is_repaired(tmp_path):
    from ingest.recover import recover_records

    folder = _record(tmp_path)
    expected = read_json(folder / "session.json")
    _as_recorded_before(folder)
    recover_records(folder)
    after = read_json(folder / "session.json")
    assert [lap["type"] for lap in after["laps"]][:4] == [lap["type"] for lap in expected["laps"]][:4]
    assert after["lap_length_m"] == pytest.approx(expected["lap_length_m"], abs=0.01)


# --------------------------------------------------------------------------------- while it is driven
def _tracked(frames):
    tracker, previous = LiveTracker(), None
    for frame in frames:
        values = dict(frame.values)
        tracker.frame(frame.t_s, values)
        if previous is not None and (frame.lap != previous[0] or values["lap_dist_m"] < previous[1]):
            tracker.crossing(frame.t_s, values)
        previous = (frame.lap, values["lap_dist_m"])
        yield tracker, values


def test_the_live_page_knows_the_link_as_it_is_driven():
    said = [(values["lap_dist_m"], tracker.snapshot()["link"], tracker.lap_index)
            for tracker, values in _tracked(_frames())]
    assert not any(link for _at, link, index in said if index == 1), "the out-lap is no link"
    assert all(link == (at > FINISH_M) for at, link, index in said if index > 1)
    for tracker, _values in _tracked(_frames()):
        pass
    assert [entry["type"] for entry in tracker.crossings] == ["out", "timed", "link", "timed"]


def test_a_car_put_back_in_its_box_is_not_on_a_link():
    tracker = LiveTracker()
    for at, (dist, kmh) in enumerate([(0.0, 200.0), (900.0, 200.0)]):
        tracker.frame(float(at), {"lap_dist_m": dist, "speed_kmh": kmh})
    tracker.crossing(2.0, {"lap_dist_m": 297.6, "speed_kmh": 0.0})
    assert tracker.snapshot()["link"] is False


def test_no_gap_is_shown_on_the_link(tmp_path):
    folder = _record(tmp_path)
    plan = overlay_feed._build_plan(folder, settings={"reference": "drive_best"})
    assert plan.reference is not None and plan.reference_row["number"] == 4, plan.note
    state = {"recording": True, "connected": True,
             "live": {"lap": 5, "lap_dist_m": FINISH_M + 0.5, "lap_time_s": 0.1, "link": True}}
    snapshot = overlay_feed.build_snapshot(state, plan)
    assert snapshot["reference"]["delta_s"] is None
    assert "the next lap has not begun" in snapshot["reference"]["note"]
    driving = overlay_feed.build_snapshot(
        {**state, "live": {**state["live"], "lap": 6, "lap_dist_m": 500.0, "lap_time_s": 10.0,
                           "link": False}}, plan)
    assert driving["reference"]["delta_s"] is not None
    payload = second_screen.live_payload(state, ideal=None, ideal_note="", build_s=None)
    assert payload["delta_s"] is None and "the next lap has not begun" in payload["delta_note"]


# ------------------------------------------------------------------- another track, another car
class _Game:
    source_id = "native_ams2"

    def __init__(self) -> None:
        self.now = SourceStatus(connected=True, game="AMS2", track="Ring", layout="GP", car="C",
                                car_class="K", track_length_m=TRACK_M, sample_hz_measured=HZ)
        self.at = 0.0

    def status(self) -> SourceStatus:
        return self.now

    def channels(self) -> dict:
        return {}

    def provenance(self) -> dict:
        return {}

    def drive(self, service: RecorderService, rows: int = 120) -> None:
        for _ in range(rows):
            self.at += 2.0
            service._consume(Frame(t_s=self.at / 40.0, lap=1,
                                   values={"lap_dist_m": self.at, "speed_kmh": 144.0, "lap_valid": 1}))


@pytest.fixture
def run(tmp_path):
    game = _Game()
    service = RecorderService(game, tmp_path / "sessions")
    yield game, service
    service._close_current_locked()
    service._wait_for_closers()


def _folders(service) -> list[dict]:
    service._wait_for_closers()
    return [read_json(path / "session.json") for path in sorted(Path(service.base_dir).iterdir())]


def test_another_track_is_another_session_and_the_page_says_so(run):
    game, service = run
    game.drive(service)
    assert service.state()["changed"] == "", "the first session of a run changed nothing"
    game.now.layout = "Tourist"
    game.drive(service)
    assert service.state()["changed"] == "track changed: a new session started"
    assert sorted(entry["layout"] for entry in _folders(service)) == ["GP", "Tourist"]


def test_another_car_is_another_session_of_its_own_car(run):
    game, service = run
    game.drive(service)
    game.now.car = "D"
    game.drive(service)
    assert service.state()["changed"] == "car changed: a new session started"
    assert sorted(entry["car"] for entry in _folders(service)) == ["C", "D"]


def test_a_paused_game_on_another_track_closes_the_old_session(run):
    game, service = run
    game.drive(service)
    game.now.paused = True
    game.now.layout = "Tourist"
    service._close_for_another_track(100.0)
    service._close_for_another_track(100.0 + service_module.TRACK_CHANGE_S - 0.1)
    assert service.state()["recording"], "not before the game has kept to it"
    service._close_for_another_track(100.0 + service_module.TRACK_CHANGE_S)
    assert not service.state()["recording"]
    assert service.state()["message"] == service_module.TRACK_CLOSED_SENTENCE
    assert [entry["layout"] for entry in _folders(service)] == ["GP"], "no empty session is opened"
    game.now.paused = False
    game.drive(service)
    assert service.state()["recording"]
    assert service.state()["changed"] == "track changed: a new session started"
    assert service.state()["message"] != service_module.TRACK_CLOSED_SENTENCE


def test_a_menu_that_has_gone_quiet_still_closes_the_old_session_and_is_named(run):
    """After two silent seconds the source lets go of the section: no pause is stated any more."""
    game, service = run
    game.drive(service)
    game.now.paused = False
    game.now.connected = False
    game.paused_when_released = lambda: True
    state = service.state()
    assert state["recording"] and state["quiet_menu"] and not state["paused"]
    game.now.layout = "Tourist"
    service._close_for_another_track(100.0)
    service._close_for_another_track(100.0 + service_module.TRACK_CHANGE_S)
    assert not service.state()["recording"] and not service.state()["quiet_menu"]


@pytest.mark.parametrize("change", [dict(car="D"), dict(layout=None), dict(track="")])
def test_a_paused_game_keeps_the_session_for_anything_less(run, change):
    game, service = run
    game.drive(service)
    game.now.paused = True
    for name, value in change.items():
        setattr(game.now, name, value)
    for at in (0.0, 5.0, 50.0):
        service._close_for_another_track(at)
    assert service.state()["recording"]


def test_a_name_that_flickers_closes_nothing(run):
    game, service = run
    game.drive(service)
    game.now.paused = True
    for at in range(20):
        game.now.layout = "Tourist" if at % 2 else "GP"
        service._close_for_another_track(float(at * 2))
    assert service.state()["recording"]


def test_the_notice_does_not_stay(run, monkeypatch):
    game, service = run
    game.drive(service)
    game.now.layout = "Tourist"
    game.drive(service)
    clock = time.perf_counter() + service_module.CHANGED_NOTICE_S + 1.0
    monkeypatch.setattr(service_module.time, "perf_counter", lambda: clock)
    assert service.state()["changed"] == ""


# ---------------------------------------------------------------- a lap that only begins like a link
def test_a_lap_whose_first_row_is_the_last_of_the_lap_before_is_a_lap():
    """A source's counter can move one row before the distance does: the lap then begins at the far end
    of the track, at full speed, and the game may have thrown it away. It is still a whole lap."""
    places = [TRACK_M - 2.0] + [index * 4.0 for index in range(1, 999)]
    rows = [{"t_s": index * 0.05, "lap_dist_m": at, "speed_kmh": 280.0, "lap_valid": 0}
            for index, at in enumerate(places)]
    verdict = classify_lap(rows, number=3, track_length_m=TRACK_M)
    assert (verdict.type, verdict.reason) == ("timed", "game_invalid")


def test_the_live_page_does_not_call_such_a_lap_a_link_either():
    tracker = LiveTracker()
    for at, dist in enumerate([3_000.0, TRACK_M - 3.0]):
        tracker.frame(float(at), {"lap_dist_m": dist, "speed_kmh": 280.0})
    tracker.frame(2.0, {"lap_dist_m": TRACK_M - 2.0, "speed_kmh": 280.0})
    tracker.crossing(2.0, {"lap_dist_m": TRACK_M - 2.0, "speed_kmh": 280.0})
    for at, dist in ((3.0, 4.0), (4.0, 80.0), (5.0, 2_000.0), (6.0, TRACK_M - 1.0)):
        tracker.frame(at, {"lap_dist_m": dist, "speed_kmh": 280.0})
        assert tracker.snapshot()["link"] is False, dist
    assert tracker.crossing(7.0, {"lap_dist_m": 3.0, "speed_kmh": 280.0})["type"] == "timed"


def test_the_graphs_end_where_the_timed_lap_ends(tmp_path):
    from analysis import charts

    folder = _record(tmp_path)
    assert charts._load(folder, [2, 4])[2] == pytest.approx(FINISH_M, abs=5.0)


# ------------------------------------------------------------------------------ how such a drive can end
def _types(folder: Path) -> list[str]:
    return [row["type"] for row in summary(folder)["lap_details"]]


def test_a_drive_that_stops_on_the_link_keeps_its_laps(tmp_path):
    frames = [frame for frame in _frames()]
    folder = _record(tmp_path, frames[:-40])
    assert _types(folder) == ["out", "timed", "link", "timed", "link"]
    assert summary(folder)["best_lap"]["number"] == 4


def test_a_drive_that_stops_at_the_finish_keeps_its_last_lap(tmp_path):
    frames = list(_frames())
    last_link = max(index for index, frame in enumerate(frames)
                    if frame.values["lap_dist_m"] < FINISH_M) + 1
    folder = _record(tmp_path, frames[:last_link])
    assert _types(folder) == ["out", "timed", "link", "timed"]
    assert summary(folder)["best_lap"]["number"] == 4


def test_a_reset_on_the_link_is_still_a_reset(tmp_path):
    """The car is put back in its box in the middle of the road back: that stretch did not end at the line."""
    frames = list(_frames(((50.0, 1),)))[:-60]
    clock = frames[-1].t_s + 8.0
    for index in range(400):
        moving = index >= 40
        at = 297.6 + (max(0, index - 40) * 2.5)
        frames.append(Frame(t_s=clock + index / HZ, lap=1, values={
            "lap_dist_m": at, "speed_kmh": 180.0 if moving else 0.0, "lap_valid": 0}))
    folder = _record(tmp_path, frames)
    rows = summary(folder)["lap_details"]
    assert rows[1]["type"] == "timed" and rows[1]["usable"], rows[1]
    assert "link" not in [row["type"] for row in rows[3:]]
    assert not any(row["usable"] for row in rows[2:])


def test_an_exported_drive_comes_back_the_same(tmp_path):
    from ingest import export, importer

    folder = _record(tmp_path / "sessions")
    before = read_json(folder / "session.json")
    archive = export.export_session(folder, tmp_path / "exports")
    archive = Path(archive["path"] if isinstance(archive, dict) else archive)
    other = tmp_path / "other"
    other.mkdir()
    importer.import_session(archive, other)
    (back,) = [path for path in other.iterdir() if path.is_dir()]
    after = read_json(back / "session.json")
    assert after["lap_length_m"] == before["lap_length_m"]
    assert [lap["type"] for lap in after["laps"]] == [lap["type"] for lap in before["laps"]]


def test_the_running_loop_closes_the_old_track_by_itself(tmp_path, monkeypatch):
    """The whole service, on its own thread, with a game that writes nothing while it loads."""
    monkeypatch.setattr(service_module, "TRACK_CHANGE_S", 0.3)
    game, waiting = _Game(), []
    game.open = lambda cfg: None
    game.close = lambda: None
    game.read = lambda: [waiting.pop(0)] if waiting else []
    service = RecorderService(game, tmp_path / "sessions")

    def until(what, seconds: float = 10.0) -> bool:
        stop = time.perf_counter() + seconds
        while time.perf_counter() < stop:
            if what():
                return True
            time.sleep(0.02)
        return False

    def rows(first: float, count: int = 120) -> None:
        waiting.extend(Frame(t_s=first + index / HZ, lap=1, values={
            "lap_dist_m": 10.0 + index * 2.0, "speed_kmh": 144.0, "lap_valid": 1})
            for index in range(count))

    service.start()
    try:
        rows(0.0)
        assert until(lambda: not waiting and service.state()["recording"])
        game.now.paused, game.now.connected = True, False
        time.sleep(0.5)
        assert service.state()["recording"], "a pause alone ends nothing"
        game.now.track = "Other Ring"
        assert until(lambda: not service.state()["recording"])
        assert service.state()["message"] == service_module.TRACK_CLOSED_SENTENCE
        game.now.paused, game.now.connected = False, True
        rows(100.0)
        # to the last row: a drive of fewer than five rows is taken away again (`_is_empty`)
        assert until(lambda: not waiting and service.state()["recording"])
        assert service.state()["changed"] == "track changed: a new session started"
    finally:
        service.stop()
    assert sorted(entry["track"] for entry in _folders(service)) == ["Other Ring", "Ring"]
    assert service.state()["error"] is None
