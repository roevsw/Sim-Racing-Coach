"""The target lap time: the setting, the gap, and the block both screens carry.

A target is the driver's own lap time for one car + track + layout, kept in `target-times.json` in
the app's state root beside `overlay-settings.json` — never in a drive's `session.json`. The gap to
it is a projection from the comparison lap each screen already shows (the overlay's reference lap,
the second screen's ideal lap): the delta at this metre plus the comparison lap's own time over the
target. These tests pin the setting, the wording, the three moments (before a lap, during a lap, on
the finished lap), the switch-off, both payloads and the live page's drawing of them.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from core import live_page, overlay_feed as feed_module, second_screen, target_time

REPO = Path(__file__).resolve().parent.parent
NATIVE = "2026-12-12_0335_ams2_nurburgring-2020_formula-hitech-gen1-model3-2"
CAR = "Formula HiTech Gen1 Model3"
TRACK = "Nurburgring_2020"
LAYOUT = "Nordschleife_2025_24hr"
WHERE = {"car": CAR, "track": TRACK, "layout": LAYOUT}


def _drive(name: str) -> Path:
    try:
        from real_drives import drive

        folder = Path(drive(name))
        if folder.is_dir():
            return folder
    except Exception:                        # a build without the tests copy
        pass
    beside = REPO.parent / "drives" / name
    if beside.is_dir():
        return beside
    pytest.skip(f"the {name} recording is in neither sessions/, .scratch/ nor ../drives/ here")


def _targets(time_s: float | None = 448.0, *, enabled: bool = True,
             where: dict | None = None) -> dict:
    entry = dict(where or WHERE, time_s=time_s) if time_s is not None else None
    return {"enabled": enabled, "targets": [entry] if entry is not None else []}


def _state(folder: Path, *, lap: int = 5, dist: float | None = 10502.0,
           clock: float | None = 194.593, recording: bool = True, **extra) -> dict:
    """One reading of the recorder's state, shaped as `core.serve.service_state()` gives it."""
    return {"recording": recording, "connected": recording, "paused": False, "in_pit": False,
            "session_id": folder.name, "message": "", "error": None,
            "game": "AMS2", "track": TRACK, "layout": LAYOUT, "car": CAR,
            "live": {"lap": lap, "lap_dist_m": dist, "lap_time_s": clock, "speed_kmh": 154.5},
            **extra}


def _feed(folder: Path, state: dict, targets: dict | None = None) -> feed_module.Feed:
    settings = targets if targets is not None else _targets()
    return feed_module.Feed(lambda: state, sessions_dir=lambda: folder.parent,
                            settings=lambda: {"reference": feed_module.DRIVE_BEST,
                                              "allow_invalid": False},
                            targets=lambda: (settings, ""))


def _clock_at(folder: Path, lap: int, distance_m: float) -> float:
    curve = feed_module.Curve.from_store(feed_module._lap_path(folder, lap), lap)
    assert curve is not None, f"lap {lap} of {folder.name} could not be read"
    clock = curve.time_at(distance_m)
    assert clock is not None
    return clock


# --------------------------------------------------------------------------------------- the setting
def test_the_settings_file_round_trips_clears_switches_off_and_says_when_it_cannot_be_read(
        tmp_path: Path) -> None:
    """One small file of its own in the state root; nothing else is written."""
    path = tmp_path / target_time.SETTINGS_FILE
    assert target_time.read_settings(path) == {"enabled": True, "targets": []}
    assert target_time.read_with_problem(path) == ({"enabled": True, "targets": []}, "")

    saved = target_time.write_settings(_targets(448.277), path)
    assert saved == {"enabled": True, "targets": [dict(WHERE, time_s=448.277)]}
    assert target_time.read_settings(path) == saved
    assert json.loads(path.read_text(encoding="utf-8")) == saved

    # a second car, track and layout is another entry; the first is untouched
    other = {"car": "Another Car", "track": TRACK, "layout": LAYOUT}
    both = target_time.write_settings(target_time.set_target(saved, other, "1:32.500"), path)
    assert [item["car"] for item in both["targets"]] == ["Another Car", CAR]
    assert target_time.find(both, WHERE)["time_s"] == 448.277
    assert target_time.find(both, other)["time_s"] == 92.5

    # clearing one leaves the other
    cleared = target_time.write_settings(target_time.clear_target(both, other), path)
    assert [item["car"] for item in cleared["targets"]] == [CAR]

    # switched off: the number is kept, and the block says so instead of showing it
    off = target_time.write_settings({"enabled": False, "targets": cleared["targets"]}, path)
    assert off["enabled"] is False
    assert target_time.target_for(off, WHERE) is None
    block = target_time.block(off, WHERE, gap_s=-0.3)
    assert block["enabled"] is False and block["time_s"] is None and block["gap_s"] is None
    assert block["note"] == "the target lap time is switched off"

    # a file that is not JSON and a file that is not a table are both reported
    path.write_text("{not json", encoding="utf-8")
    settings, problem = target_time.read_with_problem(path)
    assert settings == {"enabled": True, "targets": []}
    assert "could not be read" in problem
    path.write_text("[1, 2, 3]", encoding="utf-8")
    settings, problem = target_time.read_with_problem(path)
    assert settings == {"enabled": True, "targets": []}
    assert "does not hold a table" in problem
    # one unusable entry is dropped and counted, the good one still works
    path.write_text(json.dumps({"enabled": True, "targets": [
        dict(WHERE, time_s=448.277),
        {"car": "", "track": TRACK, "layout": LAYOUT, "time_s": 100.0},
        dict(WHERE, car="Another Car", time_s="soon"),
    ]}), encoding="utf-8")
    settings, problem = target_time.read_with_problem(path)
    assert len(settings["targets"]) == 1 and settings["targets"][0]["car"] == CAR
    assert problem == "2 target lap time entries could not be read"


def test_a_refused_write_changes_nothing(tmp_path: Path) -> None:
    path = tmp_path / target_time.SETTINGS_FILE
    saved = target_time.write_settings(_targets(448.277), path)
    for bad in ({"targets": [{"car": CAR, "track": TRACK, "layout": LAYOUT, "time_s": 0}]},
                {"targets": [{"car": CAR, "track": "", "layout": LAYOUT, "time_s": 448.0}]},
                {"targets": "7:28"}, None, {"targets": [{"car": CAR, "track": TRACK,
                                                         "layout": LAYOUT, "time_s": float("nan")}]}):
        with pytest.raises(ValueError):
            target_time.write_settings(bad, path)
        assert target_time.read_settings(path) == saved, "a refused write changes nothing"


def test_a_time_is_read_as_minutes_seconds_or_seconds_and_refused_in_plain_words() -> None:
    assert target_time.parse_time("7:28.277") == 448.277
    assert target_time.parse_time("7:28") == 448.0
    assert target_time.parse_time("7:28,277") == 448.277        # a German keyboard's comma
    assert target_time.parse_time("448.277") == 448.277
    assert target_time.parse_time("1:02:03.456") == 3723.456
    assert target_time.parse_time(" 7:28.277 ") == 448.277
    assert target_time.format_time(448.277) == "7:28.277"
    assert target_time.format_time(59.9996) == "1:00.000"
    assert target_time.format_time(None) == "—"
    for bad in ("", "   ", "abc", "7:75.000", "-5", "0", "7:28:00:00", "nan", "inf"):
        with pytest.raises(ValueError) as raised:
            target_time.parse_time(bad)
        assert str(raised.value), bad
    with pytest.raises(ValueError, match="minutes:seconds"):
        target_time.parse_time("abc")
    with pytest.raises(ValueError, match="more than zero"):
        target_time.parse_time("0:00.000")


def test_the_gap_is_said_in_plain_words_ahead_behind_or_on_the_target() -> None:
    assert target_time.ahead_behind(-0.412) == "0.412 s ahead of target"
    assert target_time.ahead_behind(0.5) == "0.500 s behind target"
    assert target_time.ahead_behind(0.02) == "on the target"
    assert target_time.ahead_behind(None) == ""
    assert target_time.lap_against_target(-0.512) == "the last lap was 0.512 s under the target"
    assert target_time.lap_against_target(0.4) == "the last lap was 0.400 s over the target"
    assert target_time.lap_against_target(0.01) == "the last lap matched the target"


def test_the_block_says_why_there_is_no_target_or_no_gap() -> None:
    empty = target_time.block({"enabled": True, "targets": []}, WHERE)
    assert empty["time_s"] is None and empty["gap_s"] is None
    assert empty["note"] == "no target lap time is set for this car and track"
    assert empty["time_text"] == ""

    other = target_time.block(_targets(448.0, where={"car": "Other", "track": TRACK,
                                                     "layout": LAYOUT}), WHERE)
    assert other["time_s"] is None and other["note"] == empty["note"]

    unreadable = target_time.block({"enabled": True, "targets": []}, WHERE,
                                   problem=target_time.UNREADABLE)
    assert unreadable["note"] == target_time.UNREADABLE

    during = target_time.block(_targets(448.0), WHERE, gap_s=-0.4124,
                               last_time_s=447.0, source="reference lap")
    assert during["time_s"] == 448.0 and during["time_text"] == "7:28.000"
    assert during["gap_s"] == -0.412
    assert during["gap_note"] == "0.412 s ahead of target · projected from the reference lap"
    assert during["source"] == "reference lap"
    assert during["last_gap_s"] == -1.0
    assert during["last_gap_note"] == "the last lap was 1.000 s under the target"

    before = target_time.block(_targets(448.0), WHERE, gap_why="no lap in progress",
                               last_time_s=449.0, source="ideal lap")
    assert before["time_s"] == 448.0 and before["gap_s"] is None
    assert before["gap_note"] == "no lap in progress"
    assert before["last_gap_s"] == 1.0
    assert before["last_gap_note"] == "the last lap was 1.000 s over the target"


def test_the_target_block_is_plain_json_and_small() -> None:
    """The block the overlay and the second screen add: numbers, words, booleans and None only.

    The overlay's answered-blocks budget leaves a new block to answer for itself; with a target, a
    projected gap and a finished lap it is 280 bytes, and the longest sentence it can carry
    (`gap_note` with its projection, or the unreadable-file note) keeps it under 512.
    """
    during = target_time.block(_targets(448.277), WHERE, gap_s=-12.345, last_time_s=449.25,
                               source="reference lap")
    text = json.dumps(during)
    assert len(text.encode("utf-8")) < 320, len(text)
    worst = target_time.block({"enabled": True, "targets": []}, WHERE,
                              problem=target_time.UNREADABLE)
    assert len(json.dumps(worst).encode("utf-8")) < 512
    parsed = json.loads(text)
    for key, value in parsed.items():
        assert isinstance(key, str)
        assert value is None or isinstance(value, (str, int, float, bool)), (key, type(value))


# ---------------------------------------------------------------------------------- the overlay feed
def test_the_overlay_gap_is_the_delta_plus_the_reference_laps_own_time_over_the_target() -> None:
    folder = _drive(NATIVE)
    target = 448.277
    state = _state(folder, lap=5, dist=10480.0)
    state["live"]["lap_time_s"] = _clock_at(folder, 5, 10480.0)
    feed = _feed(folder, state, _targets(target))
    feed.refresh()
    answer = feed.answer()
    curve = feed._plan.reference
    assert curve is not None and curve.time_s is not None
    delta = answer["reference"]["delta_s"]
    expected = round(delta + curve.time_s - target, 3)
    block = answer["target"]
    assert block["enabled"] is True
    assert block["time_s"] == pytest.approx(target, abs=0.0005)
    assert block["time_text"] == "7:28.277"
    assert block["gap_s"] == pytest.approx(expected, abs=0.002)
    assert block["source"] == "reference lap"
    if expected < -0.05:
        assert "s ahead of target · projected from the reference lap" in block["gap_note"]
    elif expected > 0.05:
        assert "s behind target · projected from the reference lap" in block["gap_note"]
    else:
        assert block["gap_note"] == "on the target · projected from the reference lap"
    # the finished lap's own gap is a fact: the last valid lap's time minus the target
    last_time = answer["last"]["time_s"]
    assert block["last_gap_s"] == pytest.approx(round(last_time - target, 3), abs=0.002)
    assert "the last lap was" in block["last_gap_note"]


def test_the_overlay_gap_is_there_during_a_lap_and_absent_with_a_reason_before_one() -> None:
    folder = _drive(NATIVE)
    target = 448.277
    # during a lap
    during = _feed(folder, _state(folder, lap=5, dist=10480.0,
                                  clock=_clock_at(folder, 5, 10480.0)), _targets(target))
    during.refresh()
    assert during.answer()["target"]["gap_s"] is not None

    # before a lap starts: the car is not on track
    before = _feed(folder, _state(folder, dist=None, clock=None), _targets(target))
    before.refresh()
    block = before.answer()["target"]
    assert block["time_s"] == pytest.approx(target, abs=0.0005)
    assert block["gap_s"] is None
    assert "no lap in progress" in block["gap_note"]

    # not recording at all
    idle = _feed(folder, _state(folder, recording=False), _targets(target))
    idle.refresh()
    block = idle.answer()["target"]
    assert block["gap_s"] is None
    assert "not recording" in block["gap_note"]

    # between the finish and the start of the next lap
    link = _feed(folder, _state(folder, lap=5, dist=100.0, clock=1.0,
                                live={"lap": 5, "lap_dist_m": 100.0, "lap_time_s": 1.0,
                                      "link": True}), _targets(target))
    link.refresh()
    block = link.answer()["target"]
    assert block["gap_s"] is None
    assert "from the finish to the start" in block["gap_note"]

    # switched off: the target is not carried at all, and the sentence says so
    off = _feed(folder, _state(folder), _targets(target, enabled=False))
    off.refresh()
    block = off.answer()["target"]
    assert block["enabled"] is False and block["time_s"] is None and block["gap_s"] is None
    assert block["note"] == "the target lap time is switched off"

    # a target for another car is not this car's target
    other = _feed(folder, _state(folder), _targets(target, where={"car": "Another Car",
                                                                  "track": TRACK, "layout": LAYOUT}))
    other.refresh()
    block = other.answer()["target"]
    assert block["time_s"] is None and block["gap_s"] is None
    assert block["note"] == "no target lap time is set for this car and track"


def test_the_overlay_feed_follows_the_target_file_without_rebuilding_the_plan() -> None:
    """A new target is a new block on the next refresh; the drive's plan is not rebuilt for it."""
    folder = _drive(NATIVE)
    state = _state(folder, lap=5, dist=10480.0, clock=_clock_at(folder, 5, 10480.0))
    held = {"settings": _targets(448.277), "problem": ""}
    feed = feed_module.Feed(lambda: state, sessions_dir=lambda: folder.parent,
                            settings=lambda: {"reference": feed_module.DRIVE_BEST,
                                              "allow_invalid": False},
                            targets=lambda: (held["settings"], held["problem"]))
    feed.refresh()
    plan = feed._plan
    first = feed.answer()["target"]
    assert first["time_s"] == pytest.approx(448.277, abs=0.0005)

    held["settings"] = _targets(450.0)
    feed.refresh()
    assert feed._plan is plan, "a target change must not rebuild the drive's plan"
    second = feed.answer()["target"]
    assert second["time_s"] == pytest.approx(450.0, abs=0.0005)
    assert second["gap_s"] != first["gap_s"]

    held["settings"] = {"enabled": True, "targets": []}
    held["problem"] = target_time.UNREADABLE
    feed.refresh()
    assert feed.answer()["target"]["note"] == target_time.UNREADABLE

    # the answer before any feed has run carries the block too, and says why nothing is known
    nothing = feed_module.nothing_yet(why="nothing yet")["target"]
    assert nothing["time_s"] is None and nothing["gap_s"] is None
    assert nothing["note"] == "nothing yet"


# ------------------------------------------------------------------------------------ the second screen
def _ideal(time_s: float = 448.277) -> second_screen.IdealLine:
    """A whole, trusted ideal lap of three 8 000 m sectors, times adding up to `time_s`."""
    third = round(time_s / 3.0, 3)
    return second_screen.IdealLine(time_s=time_s, edges_m=(0.0, 8000.0, 16000.0, 24000.0),
                                   times_s=(0.0, third, 2 * third, round(time_s, 3)),
                                   complete=True, trusted=True, sectors=3, note="")


def _raw(*, lap: int | None = 3, dist: float | None = 12000.0, clock: float | None = 220.0,
         recording: bool = True, link: bool = False) -> dict:
    crossings = [{"n": 2, "type": "timed", "lap_time_s": 447.5},
                 {"n": 3, "type": "timed", "lap_time_s": 449.25}]
    return {"recording": recording, "connected": recording, "paused": False, "in_pit": False,
            "game_running": True, "session_id": "2026-12-12_0335", "message": "", "error": "",
            "game": "AMS2", "track": TRACK, "layout": LAYOUT, "car": CAR, "car_class": "F-Hitech",
            "live": {"lap": lap, "lap_dist_m": dist, "lap_time_s": clock, "speed_kmh": 200.0,
                     "link": link, "crossings": crossings}}


def test_the_second_screen_gap_is_projected_from_the_ideal_lap_with_reasons_when_absent() -> None:
    ideal = _ideal()
    target = 448.0
    settings = _targets(target)
    during = second_screen.live_payload(_raw(), ideal=ideal, ideal_note="", build_s=0.1,
                                        target_settings=settings)
    delta = second_screen.delta_at(ideal, 12000.0, 220.0)
    assert delta is not None
    block = during["target"]
    assert block["time_s"] == pytest.approx(target, abs=0.0005)
    assert block["gap_s"] == pytest.approx(round(delta + ideal.time_s - target, 3), abs=0.002)
    assert block["source"] == "ideal lap"
    assert block["gap_note"].endswith("· projected from the ideal lap")
    assert block["last_gap_s"] == pytest.approx(449.25 - target, abs=0.002)
    assert block["last_gap_note"] == "the last lap was 1.250 s over the target"

    # before a lap starts: nothing on track
    before = second_screen.live_payload(_raw(dist=None, clock=None), ideal=ideal, ideal_note="",
                                        build_s=0.1, target_settings=settings)
    assert before["target"]["gap_s"] is None
    assert before["target"]["gap_note"] == "no lap in progress"
    # the first lap can be an out lap: the delta's own rule, and the gap follows it
    first = second_screen.live_payload(_raw(lap=1), ideal=ideal, ideal_note="", build_s=0.1,
                                       target_settings=settings)
    assert first["target"]["gap_s"] is None
    assert first["target"]["gap_note"] == "the first lap of a drive can be an out lap"
    # between the finish and the start
    link = second_screen.live_payload(_raw(link=True), ideal=ideal, ideal_note="", build_s=0.1,
                                      target_settings=settings)
    assert link["target"]["gap_s"] is None
    assert "from the finish to the start" in link["target"]["gap_note"]
    # no ideal lap yet
    none = second_screen.live_payload(_raw(), ideal=None, ideal_note="no ideal lap to compare with yet",
                                      build_s=None, target_settings=settings)
    assert none["target"]["gap_s"] is None
    assert "no ideal lap" in none["target"]["gap_note"]

    # switched off and no target at all
    off = second_screen.live_payload(_raw(), ideal=ideal, ideal_note="", build_s=0.1,
                                     target_settings=_targets(target, enabled=False))
    assert off["target"]["time_s"] is None and off["target"]["gap_s"] is None
    assert off["target"]["note"] == "the target lap time is switched off"
    absent = second_screen.live_payload(_raw(), ideal=ideal, ideal_note="", build_s=0.1,
                                        target_settings={"enabled": True, "targets": []})
    assert absent["target"]["time_s"] is None
    assert absent["target"]["note"] == "no target lap time is set for this car and track"


def test_the_second_screen_reads_the_target_file_beside_the_recorder_state(tmp_path: Path) -> None:
    from types import SimpleNamespace

    folder = tmp_path / "2026-12-12_0335"
    folder.mkdir()
    (folder / "session.json").write_text("{}", encoding="utf-8")
    ideal = SimpleNamespace(
        sectors=(SimpleNamespace(from_m=0.0, to_m=8000.0, time_s=100.0),
                 SimpleNamespace(from_m=8000.0, to_m=16000.0, time_s=148.277),
                 SimpleNamespace(from_m=16000.0, to_m=24000.0, time_s=200.0)),
        time_s=448.277, complete=True, trusted=True)
    cache = second_screen.IdealCache(build=lambda where: ideal, warm_gate=lambda where: True)
    settings = _targets(448.0)
    screen = second_screen.SecondScreen(state=lambda: _raw(), sessions_dir=tmp_path,
                                        ideal=cache, targets=lambda: (settings, ""))
    screen.read_state()
    payload = screen.state_payload()
    assert payload["target"]["time_s"] == pytest.approx(448.0, abs=0.0005)
    assert payload["target"]["gap_s"] is not None
    assert payload["target"]["source"] == "ideal lap"


# --------------------------------------------------------------------------------------- the live page
def test_the_live_page_draws_the_target_the_gap_and_their_words() -> None:
    from test_live_page import _run, prop, text

    context = _run(live_page.render())
    context.eval("""paint({recording: true, connected: true,
        lap: {n: 4, time_s: 92.5, dist_m: 7340.0},
        target: {enabled: true, time_s: 448.0, gap_s: -0.412, gap_note: '0.412 s ahead of target',
                 last_gap_s: -0.512, last_gap_note: 'the last lap was 0.512 s under the target',
                 note: ''}});""")
    assert text(context, "v-target") == "7:28.000"
    assert text(context, "n-target") == "the last lap was 0.512 s under the target"
    assert text(context, "v-targetgap") == "-0.412"
    assert "ahead" in prop(context, "v-targetgap", "className")
    assert text(context, "n-targetgap") == "0.412 s ahead of target"

    context.eval("""paint({recording: true, connected: true,
        target: {enabled: true, time_s: 448.0, gap_s: 0.5, gap_note: '0.500 s behind target',
                 last_gap_note: '', note: ''}});""")
    assert text(context, "v-targetgap") == "+0.500"
    assert "behind" in prop(context, "v-targetgap", "className")

    # no target set: the time and the gap are dashes, and one sentence says why
    context.eval("""paint({recording: true, connected: true,
        target: {enabled: true, time_s: null, gap_s: null, gap_note: '',
                 note: 'no target lap time is set for this car and track'}});""")
    assert text(context, "v-target") == "—"
    assert text(context, "n-target") == "no target lap time is set for this car and track"
    assert text(context, "v-targetgap") == "—"
    assert text(context, "n-targetgap") == ""
    assert prop(context, "v-targetgap", "className") == "value big"


# ----------------------------------------------------------------------------------- the page and route
def test_the_page_offers_the_target_the_route_saves_and_clears_it_and_never_touches_a_drive(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from core import serve

    path = tmp_path / target_time.SETTINGS_FILE
    monkeypatch.setattr(target_time, "settings_path", lambda: path)
    monkeypatch.setattr(target_time, "_SETTINGS_CACHE", None)
    drive = tmp_path / "sessions" / NATIVE
    shutil.copytree(_drive(NATIVE), drive)
    before = (drive / "session.json").read_bytes()
    client = TestClient(serve.app)

    page = client.get("/").text
    assert "Target lap time" in page
    assert 'action="/api/target/settings"' in page
    assert client.get("/api/target/settings").json() == {"enabled": True, "targets": [],
                                                         "problem": ""}

    response = client.post("/api/target/settings",
                           data={"action": "save", "car": CAR, "track": TRACK, "layout": LAYOUT,
                                 "time": "7:28.277", "enabled": ["0", "1"]},
                           follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    saved = target_time.read_settings(path)
    assert saved == {"enabled": True, "targets": [dict(WHERE, time_s=448.277)]}
    listing = client.get("/api/target/settings").json()
    assert listing["enabled"] is True and listing["targets"] == saved["targets"]
    page = client.get("/").text
    assert "7:28.277" in page and "Saved targets:" in page

    # a time this build cannot read is a sentence and the file is unchanged
    refused = client.post("/api/target/settings",
                          json={"car": CAR, "track": TRACK, "layout": LAYOUT, "time": "soon"})
    assert refused.status_code == 400
    assert "not a lap time" in refused.json()["detail"]
    missing = client.post("/api/target/settings",
                          json={"car": CAR, "track": TRACK, "layout": LAYOUT, "time": ""})
    assert missing.status_code == 400 and "target lap time is needed" in missing.json()["detail"]
    assert target_time.read_settings(path) == saved
    # the page's own form sends a bad time back to the page, open at the control, with the sentence
    back = client.post("/api/target/settings",
                       data={"action": "save", "car": CAR, "track": TRACK, "layout": LAYOUT,
                             "time": "soon", "enabled": "1"},
                       follow_redirects=False)
    assert back.status_code == 303 and back.headers["location"].startswith("/?target_error=")
    said = client.get(back.headers["location"]).text
    assert "not a lap time" in said and '<details class="targetchoice" open>' in said
    assert target_time.read_settings(path) == saved

    # the switch off keeps the number and tells both screens why nothing is shown
    off = client.post("/api/target/settings",
                      data={"action": "save", "car": CAR, "track": TRACK, "layout": LAYOUT,
                            "time": "7:28.277", "enabled": "0"},
                      follow_redirects=False)
    assert off.status_code == 303
    assert target_time.read_settings(path)["enabled"] is False
    assert "switched off" in client.get("/").text

    # JSON can switch it back on and clear it
    on = client.post("/api/target/settings",
                     json={"action": "save", "car": CAR, "track": TRACK, "layout": LAYOUT,
                           "time_s": 448.0, "enabled": True})
    assert on.status_code == 200 and on.json()["enabled"] is True
    assert on.json()["targets"][0]["time_s"] == 448.0
    cleared = client.post("/api/target/settings",
                          json={"action": "clear", "car": CAR, "track": TRACK, "layout": LAYOUT})
    assert cleared.status_code == 200 and cleared.json()["targets"] == []
    bad_action = client.post("/api/target/settings", json={"action": "dance"})
    assert bad_action.status_code == 400 and "no action called" in bad_action.json()["detail"]

    # the drive's own record was never written to
    assert (drive / "session.json").read_bytes() == before
