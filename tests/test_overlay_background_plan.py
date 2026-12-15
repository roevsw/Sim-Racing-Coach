"""The overlay's next plan is built beside the refresh, not inside it (rig 2026-12-14).

With the all-time best chosen a plan took 3–4 s to build, and a refresh that waited for it left the
overlay without values for 8–11 s at every lap change on the driver's drive. With background builds
(the app's own feed), what is pinned here:

* a refresh never waits for a build: it answers with the plan it has;
* a lap change keeps the drive's current plan on screen until the new one is ready, then swaps it in;
* a new drive never shows the previous drive's plan, and a build finished for a drive the recorder has
  left is not shown;
* a build that fails leaves the plan on screen, says why in the health block, and is not tried again
  at every refresh;
* only one build runs at a time.

The build itself is replaced by a stand-in that waits for the test, so every step is in the test's hands.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from core import overlay_feed as feed_module

SETTINGS = {"reference": feed_module.DRIVE_BEST, "allow_invalid": False}


def _drive(sessions: Path, name: str, laps: int = 1) -> Path:
    folder = sessions / name
    (folder / "laps").mkdir(parents=True)
    (folder / "session.json").write_text(json.dumps({"laps": []}), encoding="utf-8")
    for number in range(1, laps + 1):
        (folder / "laps" / f"lap_{number:03d}.colz").write_bytes(b"x" * number)
    return folder


def _add_lap(folder: Path) -> None:
    number = len(list((folder / "laps").glob("lap_*"))) + 1
    (folder / "laps" / f"lap_{number:03d}.colz").write_bytes(b"y" * (number + 10))


class StandIn:
    """Replaces `_build_plan`: records each call, waits for `release`, and can be told to fail."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.gate = threading.Event()
        self.fail = False

    def __call__(self, folder, *, table_for=None, settings=None, folders=None):
        self.calls.append(folder.name)
        assert self.gate.wait(10), "the test never released the build"
        if self.fail:
            raise RuntimeError("the drive could not be read")
        plan = feed_module.Plan()
        plan.session_id = folder.name
        plan.settings = feed_module.clean_settings(settings)
        plan.note = f"plan of {folder.name} with {len(list((folder / 'laps').glob('lap_*')))} lap file(s)"
        return plan


@pytest.fixture
def stand_in(monkeypatch) -> StandIn:
    build = StandIn()
    monkeypatch.setattr(feed_module, "_build_plan", build)
    return build


def _feed(sessions: Path, state: dict) -> feed_module.Feed:
    return feed_module.Feed(lambda: state, sessions_dir=lambda: sessions, settings=lambda: SETTINGS,
                            background_builds=True)


def _settle(feed: feed_module.Feed) -> None:
    builder = feed._builder
    if builder is not None:
        builder.join(10)
        assert not builder.is_alive()


def test_a_refresh_never_waits_for_a_build(tmp_path, stand_in) -> None:
    sessions = tmp_path / "sessions"
    drive = _drive(sessions, "drive-a")
    feed = _feed(sessions, {"recording": True, "session_id": drive.name, "live": {}})

    started = time.perf_counter()
    feed.refresh()
    spent = time.perf_counter() - started

    assert spent < 1.0, f"the refresh waited {spent:.2f} s for the build"
    assert stand_in.calls == [drive.name]
    assert feed.answer()["health"]["building"] is True
    stand_in.gate.set()
    _settle(feed)
    feed.refresh()
    assert feed._plan.note == "plan of drive-a with 1 lap file(s)"
    assert feed.answer()["health"]["building"] is False


def test_a_lap_change_keeps_the_plan_on_screen_until_the_new_one_is_ready(tmp_path, stand_in) -> None:
    sessions = tmp_path / "sessions"
    drive = _drive(sessions, "drive-a", laps=2)
    feed = _feed(sessions, {"recording": True, "session_id": drive.name, "live": {}})
    stand_in.gate.set()
    feed.refresh()
    _settle(feed)
    feed.refresh()
    first = feed._plan
    assert first.note == "plan of drive-a with 2 lap file(s)"

    stand_in.gate.clear()
    _add_lap(drive)                           # a lap is finished: the plan has to be built again
    feed.refresh()
    feed.refresh()

    assert feed._plan is first, "the plan on screen stays while the next one is built"
    assert feed.answer()["stale"] is False, "the overlay keeps its values meanwhile"
    stand_in.gate.set()
    _settle(feed)
    feed.refresh()
    assert feed._plan.note == "plan of drive-a with 3 lap file(s)"
    assert stand_in.calls == ["drive-a", "drive-a"], "one build per change, not one per refresh"


def test_a_new_drive_never_shows_the_previous_drives_plan(tmp_path, stand_in) -> None:
    sessions = tmp_path / "sessions"
    old = _drive(sessions, "drive-old")
    new = _drive(sessions, "drive-new")
    state = {"recording": True, "session_id": old.name, "live": {}}
    feed = _feed(sessions, state)
    stand_in.gate.set()
    feed.refresh()
    _settle(feed)
    feed.refresh()
    assert feed._plan.note.startswith("plan of drive-old")

    stand_in.gate.clear()
    state["session_id"] = new.name
    feed.refresh()

    assert feed._plan.folder is None and feed._plan.note == "", "nothing of the old drive is shown"
    stand_in.gate.set()
    _settle(feed)
    feed.refresh()
    assert feed._plan.note.startswith("plan of drive-new")


def test_a_new_drive_does_not_wait_for_the_old_drives_build_to_lose_its_plan(tmp_path, stand_in) -> None:
    """The old drive's build is still running when the recorder moves on: its plan goes at once."""
    sessions = tmp_path / "sessions"
    old = _drive(sessions, "drive-old", laps=2)
    new = _drive(sessions, "drive-new")
    state = {"recording": True, "session_id": old.name, "live": {}}
    feed = _feed(sessions, state)
    stand_in.gate.set()
    feed.refresh()
    _settle(feed)
    feed.refresh()
    assert feed._plan.note.startswith("plan of drive-old")

    stand_in.gate.clear()
    _add_lap(old)
    feed.refresh()                            # the old drive's next plan starts building, and waits
    state["session_id"] = new.name
    feed.refresh()

    assert feed.answer()["health"]["building"] is True, "the old drive's build is still running"
    assert feed._plan.folder is None and feed._plan.note == "", "and its plan is not on screen"
    stand_in.gate.set()
    _settle(feed)
    feed.refresh()                            # the finished build was the old drive's: not shown
    assert feed._plan.note == ""
    _settle(feed)
    feed.refresh()
    assert feed._plan.note.startswith("plan of drive-new")
    assert stand_in.calls == ["drive-old", "drive-old", "drive-new"]


def test_a_plan_dropped_for_a_moment_is_built_again(tmp_path, stand_in) -> None:
    """The drive's folder cannot be read for one refresh (its `session.json` is being replaced), the
    plan is dropped, and the same drive is back with the same lap files: its plan has to come back,
    not wait for the next lap."""
    sessions = tmp_path / "sessions"
    drive = _drive(sessions, "drive-a", laps=2)
    state = {"recording": True, "session_id": drive.name, "live": {}}
    feed = _feed(sessions, state)
    stand_in.gate.set()
    feed.refresh()
    _settle(feed)
    feed.refresh()
    assert feed._plan.note == "plan of drive-a with 2 lap file(s)"

    state["session_id"] = None
    feed.refresh()
    assert feed._plan.note == "", "no drive, no plan"
    state["session_id"] = drive.name
    feed.refresh()
    _settle(feed)
    feed.refresh()

    assert feed._plan.note == "plan of drive-a with 2 lap file(s)"
    assert stand_in.calls == ["drive-a", "drive-a"]


def test_a_build_for_a_drive_the_recorder_left_is_not_shown(tmp_path, stand_in) -> None:
    sessions = tmp_path / "sessions"
    first = _drive(sessions, "drive-first")
    state = {"recording": True, "session_id": first.name, "live": {}}
    feed = _feed(sessions, state)
    feed.refresh()                            # the build for drive-first starts and waits

    state["session_id"] = None                # the recorder closes the drive meanwhile
    feed.refresh()
    stand_in.gate.set()
    _settle(feed)
    feed.refresh()

    assert feed._plan.folder is None, "the finished build belongs to a drive that is no longer live"


def test_a_failing_build_keeps_the_plan_says_why_and_is_not_retried_at_once(tmp_path, stand_in) -> None:
    sessions = tmp_path / "sessions"
    #: two lap files: the newest one is the lap still being written and is not part of the stamp
    #: (`_stamp_of`), so adding a third is the finished lap that asks for a new plan
    drive = _drive(sessions, "drive-a", laps=2)
    feed = _feed(sessions, {"recording": True, "session_id": drive.name, "live": {}})
    stand_in.gate.set()
    feed.refresh()
    _settle(feed)
    feed.refresh()
    good = feed._plan

    stand_in.fail = True
    _add_lap(drive)
    feed.refresh()
    _settle(feed)
    for _ in range(5):
        feed.refresh()

    assert feed._plan is good
    answer = feed.answer()
    assert answer["health"]["build_error"] == "RuntimeError: the drive could not be read"
    #: and on the overlay itself, where a build that failed inside the refresh always said it: values
    #: kept from before a change must not pass for values of after it
    assert answer["note"] == ("Sim Coach could not work out its overlay values after the last change: "
                              "RuntimeError: the drive could not be read; what is shown is from before it")
    assert stand_in.calls == ["drive-a", "drive-a"], "a failed build is not asked for at every refresh"


def test_a_failed_build_is_not_said_about_another_drive_or_after_the_drive(tmp_path, stand_in) -> None:
    sessions = tmp_path / "sessions"
    first = _drive(sessions, "drive-first")
    second = _drive(sessions, "drive-second")
    state = {"recording": True, "session_id": first.name, "live": {}}
    feed = _feed(sessions, state)
    stand_in.fail = True
    stand_in.gate.set()
    feed.refresh()                            # the first drive's very first build fails
    _settle(feed)
    feed.refresh()
    assert "could not work out" in feed.answer()["note"]

    stand_in.fail = False
    stand_in.gate.clear()
    state["session_id"] = second.name
    feed.refresh()                            # the second drive's build starts, and waits
    answer = feed.answer()
    assert answer["health"]["build_error"] is None, "the failure was the first drive's"
    assert "could not work out" not in answer["note"]
    stand_in.gate.set()
    _settle(feed)

    stand_in.fail = True
    _add_lap(second)
    _add_lap(second)
    feed.refresh()
    _settle(feed)
    feed.refresh()
    assert "could not work out" in feed.answer()["note"]
    state["session_id"] = None                # the drive is over: so is its failed build
    feed.refresh()
    answer = feed.answer()
    assert answer["health"]["build_error"] is None and "could not work out" not in answer["note"]


def test_only_one_build_runs_at_a_time(tmp_path, stand_in) -> None:
    sessions = tmp_path / "sessions"
    drive = _drive(sessions, "drive-a")
    feed = _feed(sessions, {"recording": True, "session_id": drive.name, "live": {}})

    feed.refresh()
    _add_lap(drive)
    feed.refresh()
    _add_lap(drive)
    feed.refresh()

    assert stand_in.calls == ["drive-a"], "a build already running is not joined by a second"
    stand_in.gate.set()
    _settle(feed)
    feed.refresh()                            # the lap files moved on: one more build for them
    _settle(feed)
    feed.refresh()
    assert stand_in.calls == ["drive-a", "drive-a"]
    assert feed._plan.note == "plan of drive-a with 3 lap file(s)"


def test_the_first_plan_is_built_at_once_when_the_feed_starts(tmp_path, stand_in) -> None:
    """`start` answers its first request with numbers: its first plan is not left to a thread."""
    sessions = tmp_path / "sessions"
    drive = _drive(sessions, "drive-a")
    feed = _feed(sessions, {"recording": True, "session_id": drive.name, "live": {}})
    stand_in.gate.set()
    try:
        feed.start()
        assert feed._plan.note == "plan of drive-a with 1 lap file(s)"
        assert feed.background_builds is True, "later plans are still built beside the refresh"
    finally:
        feed.stop()


def test_the_apps_own_feed_builds_beside_the_refresh(monkeypatch) -> None:
    started = []

    class Recorded(feed_module.Feed):
        def start(self):
            started.append(self.background_builds)
            return self

    monkeypatch.setattr(feed_module, "Feed", Recorded)
    monkeypatch.setattr(feed_module, "_FEED", None)
    feed_module.start(lambda: {}, sessions_dir=lambda: Path("."))
    monkeypatch.setattr(feed_module, "_FEED", None)
    assert started == [True]
