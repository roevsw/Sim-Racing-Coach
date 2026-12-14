"""The automatic clean-up of old drives' invalid laps (`core.thinning`), the driver's rule of 2026-12-14.

What is pinned here:

* six months is six **calendar** months, and the age comes from the drive folder's name;
* under 5 GB only drives older than six months are cleaned; at 5 GB or more, drives older than 7 days;
* only laps History prints as invalid go, and with the same delete the page's own button uses;
* a drive whose laps are all invalid is left untouched, and so is a drive being recorded;
* the first run that removes anything keeps a copy of it first, and later runs do not;
* one window cleans up at a time;
* every run leaves one sentence, and a line in the log.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from core import manage, thinning
from core.session import summary
from ingest.synthetic import SyntheticTrack, write_session

NOW = datetime(2026, 12, 14, 12, 0)


def _drive(sessions: Path, name: str, started: str, invalid: tuple[int, ...] = (), laps: int = 4) -> Path:
    """A synthetic drive, renamed so its folder carries `started` (`YYYY-MM-DD_HHMM`)."""
    folder = write_session(sessions, SyntheticTrack(name, "GP", 4_300.0, 5, corners=10), laps=laps,
                           stream=False)
    target = folder.with_name(f"{started}_{folder.name[16:]}")
    folder.rename(target)
    meta_path = target / "session.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    for lap in meta["laps"]:
        if int(lap["number"]) in invalid:
            lap["valid"] = False
            lap["reason"] = "track_limits"
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    return target


def _laps(folder: Path) -> list[int]:
    return [int(lap["number"]) for lap in
            json.loads((folder / "session.json").read_text(encoding="utf-8"))["laps"]]


def _run(tmp_path: Path, **kwargs):
    state = tmp_path / "state"
    state.mkdir(exist_ok=True)
    return thinning.run(tmp_path / "sessions", now=NOW, state_dir=state, backups=tmp_path / "backups",
                        **kwargs)


def test_six_months_are_calendar_months() -> None:
    assert thinning.months_before(datetime(2026, 12, 14, 9, 30), 6) == datetime(2026, 6, 14, 9, 30)
    assert thinning.months_before(datetime(2026, 8, 31), 6) == datetime(2026, 2, 28)
    assert thinning.months_before(datetime(2026, 3, 15), 6) == datetime(2025, 9, 15)


def test_the_age_is_the_folders_own_date() -> None:
    assert thinning.drive_started(Path("2026-06-01_1430_ams2_x")) == datetime(2026, 6, 1, 14, 30)
    assert thinning.drive_started(Path("imported-drive")) is None


def test_under_5_gb_only_drives_older_than_six_months_lose_their_invalid_laps(tmp_path) -> None:
    sessions = tmp_path / "sessions"
    old = _drive(sessions, "Old Ring", "2026-06-01_1000", invalid=(1, 3))
    recent = _drive(sessions, "New Ring", "2026-12-01_1000", invalid=(2,))

    result = _run(tmp_path, total_bytes=1024 ** 3)

    assert _laps(old) == [2, 4], "the old drive's invalid laps went"
    assert not (old / "laps" / "lap_001.colz").exists() and not (old / "laps" / "lap_003.colz").exists()
    assert _laps(recent) == [1, 2, 3, 4], "a drive under six months old is not touched"
    assert [item["drive"] for item in result["done"]] == [old.name]
    assert "older than 6 months" in result["sentence"]


def test_at_5_gb_or_more_drives_older_than_7_days_are_cleaned(tmp_path) -> None:
    sessions = tmp_path / "sessions"
    week_old = _drive(sessions, "Week Ring", "2026-12-01_1000", invalid=(2,))
    yesterday = _drive(sessions, "Fresh Ring", "2026-12-13_1000", invalid=(2,))

    result = _run(tmp_path, total_bytes=5 * 1024 ** 3)

    assert _laps(week_old) == [1, 3, 4]
    assert _laps(yesterday) == [1, 2, 3, 4], "a drive under 7 days old is never touched"
    assert "older than 7 days" in result["sentence"]


def test_only_what_history_prints_as_invalid_goes(tmp_path) -> None:
    sessions = tmp_path / "sessions"
    old = _drive(sessions, "Old Ring", "2026-01-10_1000", invalid=(4,))
    before = {lap["number"]: lap["valid"] for lap in summary(old)["lap_details"]}

    _run(tmp_path, total_bytes=0)

    assert _laps(old) == [number for number, valid in sorted(before.items()) if valid]
    assert json.loads((old / "session.json").read_text(encoding="utf-8"))["deleted_laps"] == [4], \
        "the same record the page's own delete keeps, so a rebuild cannot bring the lap back"


def test_a_drive_with_only_invalid_laps_is_left_untouched(tmp_path) -> None:
    sessions = tmp_path / "sessions"
    hopeless = _drive(sessions, "Bad Ring", "2026-01-10_1000", invalid=(1, 2), laps=2)

    result = _run(tmp_path, total_bytes=0)

    assert _laps(hopeless) == [1, 2]
    assert result["done"] == []
    assert result["plan"]["only_invalid"] == [hopeless.name]


def test_a_drive_being_recorded_is_left_and_said(tmp_path) -> None:
    sessions = tmp_path / "sessions"
    live = _drive(sessions, "Live Ring", "2026-01-10_1000", invalid=(2,))
    (live / "session.inprogress").write_text("", encoding="utf-8")

    result = _run(tmp_path, total_bytes=0)

    assert _laps(live) == [1, 2, 3, 4]
    assert result["refused"] and live.name in result["refused"][0]
    assert "left with a reason" in result["sentence"]


def test_the_first_run_keeps_a_copy_and_later_runs_do_not(tmp_path) -> None:
    sessions = tmp_path / "sessions"
    first = _drive(sessions, "First Ring", "2026-01-10_1000", invalid=(2,))
    lap = (first / "laps" / "lap_002.colz").read_bytes()

    one = _run(tmp_path, total_bytes=0)

    backup = Path(one["backup"])
    assert backup.parent == tmp_path / "backups"
    assert (backup / first.name / "laps" / "lap_002.colz").read_bytes() == lap
    assert json.loads((backup / first.name / "session.json").read_text(encoding="utf-8"))["laps"][1]["number"] == 2
    assert str(backup) in one["sentence"]

    second = _drive(sessions, "Second Ring", "2026-01-11_1000", invalid=(3,))
    two = _run(tmp_path, total_bytes=0)

    assert _laps(second) == [1, 2, 4]
    assert two["backup"] is None, "only the first run that removes anything keeps a copy"
    assert sorted(p.name for p in (tmp_path / "backups").iterdir()) == [backup.name]


def test_a_run_with_nothing_to_do_changes_nothing_and_says_so(tmp_path) -> None:
    sessions = tmp_path / "sessions"
    recent = _drive(sessions, "New Ring", "2026-12-10_1000", invalid=(2,))
    before = manage.folder_bytes(recent)

    result = _run(tmp_path, total_bytes=0)

    assert result["done"] == [] and result["backup"] is None
    assert manage.folder_bytes(recent) == before
    assert result["sentence"].startswith("clean-up: nothing to remove")
    log = json.loads((tmp_path / "state" / thinning.LOG_FILE).read_text(encoding="utf-8"))
    assert log["runs"][-1]["drives"] == 0 and "first_run_backup" not in log


def test_one_drive_that_fails_is_said_and_the_others_are_still_cleaned(tmp_path, monkeypatch) -> None:
    sessions = tmp_path / "sessions"
    broken = _drive(sessions, "Broken Ring", "2026-01-10_1000", invalid=(1,))
    fine = _drive(sessions, "Fine Ring", "2026-01-11_1000", invalid=(2,))
    real = manage.delete_laps

    def delete(folder, numbers):
        if Path(folder).name == broken.name:
            raise PermissionError("the file is in use")
        return real(folder, numbers)

    monkeypatch.setattr(manage, "delete_laps", delete)
    result = _run(tmp_path, total_bytes=0)

    assert _laps(broken) == [1, 2, 3, 4]
    assert _laps(fine) == [1, 3, 4], "the run went on after the failure"
    assert any(broken.name in line and "the file is in use" in line for line in result["refused"])
    log = json.loads((tmp_path / "state" / thinning.LOG_FILE).read_text(encoding="utf-8"))
    assert log["runs"][-1]["drives"] == 1 and log["runs"][-1]["refused"], "the run is logged all the same"


def test_the_store_is_told_about_each_cleaned_drive(tmp_path) -> None:
    sessions = tmp_path / "sessions"
    old = _drive(sessions, "Old Ring", "2026-01-10_1000", invalid=(1,))
    told = []

    _run(tmp_path, total_bytes=0, forget=told.append)

    assert told == [old.name]


def test_one_window_cleans_up_at_a_time(tmp_path) -> None:
    sessions = tmp_path / "sessions"
    old = _drive(sessions, "Old Ring", "2026-01-10_1000", invalid=(1,))
    state = tmp_path / "state"
    state.mkdir()
    (state / thinning.LOCK_FILE).write_text(str(os.getpid()), encoding="ascii")   # a live holder

    result = thinning.run(sessions, now=NOW, state_dir=state, backups=tmp_path / "backups",
                          total_bytes=0, wait_s=0)

    assert result["done"] == [] and "other window" in result["sentence"]
    assert _laps(old) == [1, 2, 3, 4]


def test_a_lock_left_by_a_window_that_has_gone_is_taken_over(tmp_path) -> None:
    sessions = tmp_path / "sessions"
    old = _drive(sessions, "Old Ring", "2026-01-10_1000", invalid=(1,))
    state = tmp_path / "state"
    state.mkdir()
    (state / thinning.LOCK_FILE).write_text("999999", encoding="ascii")   # no such process

    _run(tmp_path, total_bytes=0)

    assert _laps(old) == [2, 3, 4]
    assert not (state / thinning.LOCK_FILE).exists(), "the lock is given back after the run"
