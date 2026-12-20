"""An empty session is deleted even when another process is reading it (rig 2026-12-17).

`2026-12-17_0559_…model3` was a SimHub folder opened on the one frame SimHub published while the track
loaded. The close judged it empty (one row, no lap) and deleted it, but on Windows a file another
process holds open cannot be deleted: the delete removed `channels.json` and `laps/` and stopped at
`session.json`. The error went only to the window's live state, and the folder stayed in History.

What these tests pin:

* the delete is tried again for a moment, so a reader that lets go in time costs nothing;
* a folder still there after that is marked (`ingest.lifecycle.DISCARD`), the live state says so, and
  the next start deletes it — and only if the disk still says it is empty;
* the session-end after-work (a second process that reads the folder) starts only for a folder that
  stays, never for one that is about to be deleted.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from core.contract import Frame, SessionMeta, SourceStatus
from ingest import lifecycle
from ingest import service as service_mod
from ingest.recorder import Recorder
from ingest.service import MIN_DRIVE_ROWS, RecorderService

windows_only = pytest.mark.skipif(sys.platform != "win32",
                                  reason="only Windows refuses to delete a file that is open")


class _Quiet:
    source_id = "simhub"

    def status(self) -> SourceStatus:
        return SourceStatus()

    def read(self) -> list[Frame]:
        return []

    def channels(self) -> dict:
        return {}

    def provenance(self) -> dict:
        return {}


def _service_with_rows(tmp_path: Path, rows: int):
    """A service holding an open recording of `rows` rows, recorded the app's own way."""
    meta = SessionMeta(track="Ring", layout="GP", car="C", car_class="K",
                       date_utc="2026-01-01T00:00:00Z", game="AMS2", source="simhub",
                       sample_hz=60.0, track_length_m=4_300.0)
    service = RecorderService(_Quiet(), tmp_path / "sessions")
    service._recorder = Recorder(tmp_path / "sessions", meta, {"channels": {}}, stream=False,
                                 frame_writes=False)
    folder = service._recorder.folder
    service._run_sessions = [folder.name]
    service._key = ()
    for index in range(rows):
        service._recorder.add(Frame(t_s=index * 0.02,
                                    values={"speed_kmh": 1.0, "lap_dist_m": 297.6 + index}))
    return service, folder


def _left_folder(root: Path) -> Path:
    """What the rig was left with: a closed folder holding only `session.json`, no lap."""
    folder = root / "2026-12-17_0559_ams2_nurburgring-2020_formula-hitech-gen1-model3"
    folder.mkdir(parents=True)
    (folder / "session.json").write_text(json.dumps({"laps": [], "recorder_stats": {"rows": 1}}),
                                         encoding="utf-8")
    return folder


def _hold_open(path: Path, seconds: float) -> subprocess.Popen:
    """Another process holding `path` open for reading, as any reader of a drive list does."""
    reader = subprocess.Popen(
        [sys.executable, "-c",
         "import sys,time; f=open(sys.argv[1],'rb'); print('open',flush=True); "
         "time.sleep(float(sys.argv[2]))", str(path), str(seconds)],
        stdout=subprocess.PIPE, text=True, encoding="utf-8")
    assert reader.stdout.readline().strip() == "open"
    return reader


@windows_only
def test_the_rigs_case_the_plain_delete_stops_at_session_json(tmp_path):
    """The cause, as found: without a retry the delete leaves exactly `session.json` behind."""
    folder = _left_folder(tmp_path)
    (folder / "laps").mkdir()
    (folder / "channels.json").write_text("{}", encoding="utf-8")
    reader = _hold_open(folder / "session.json", 2.0)
    try:
        with pytest.raises(PermissionError):
            shutil.rmtree(folder)
        assert sorted(p.name for p in folder.iterdir()) == ["session.json"]
    finally:
        reader.wait()


@windows_only
def test_a_reader_that_lets_go_in_time_costs_nothing(tmp_path):
    folder = _left_folder(tmp_path)
    reader = _hold_open(folder / "session.json", 0.6)
    try:
        assert service_mod._remove_empty_folder(folder) is None
    finally:
        reader.wait()
    assert not folder.exists(), "the folder stayed although the reader let go within the retries"


@windows_only
def test_a_reader_that_holds_on_leaves_a_mark_and_the_next_start_deletes(tmp_path, capsys):
    folder = _left_folder(tmp_path)
    reader = _hold_open(folder / "session.json", 3.0)
    try:
        said = service_mod._remove_empty_folder(folder, tries=2, wait_s=0.05)
    finally:
        reader.wait()
    assert said is not None and "the next start deletes it" in said, said
    assert (folder / lifecycle.DISCARD).is_file(), "the folder stayed with no mark for the next start"
    assert lifecycle.remove_discarded(tmp_path) == [folder.name]
    assert not folder.exists()
    assert "deleted an empty session" in capsys.readouterr().out
    assert lifecycle.remove_discarded(tmp_path) == [], "a second start found something to delete"


def test_the_close_says_so_when_the_delete_is_refused(tmp_path, monkeypatch):
    """The live state names the folder and what happens next; nothing pretends it was deleted."""
    service, folder = _service_with_rows(tmp_path, 1)
    real = shutil.rmtree

    def refused(path, *args, **kwargs):
        raise PermissionError(32, "in use by another process", str(Path(path) / "session.json"))

    monkeypatch.setattr(service_mod, "EMPTY_DELETE_TRIES", 2)
    monkeypatch.setattr(service_mod, "EMPTY_DELETE_WAIT_S", 0.0)
    monkeypatch.setattr(shutil, "rmtree", refused)
    result = service._close_current_locked()
    monkeypatch.setattr(shutil, "rmtree", real)
    assert result.get("removed_empty") is not True and result.get("empty_left") is True, result
    assert folder.root.is_dir() and (folder.root / lifecycle.DISCARD).is_file()
    assert service._error and folder.name in service._error, service._error
    assert "the next start deletes it" in service._error


def test_a_refusal_that_passes_ends_with_the_folder_gone(tmp_path, monkeypatch):
    service, folder = _service_with_rows(tmp_path, 1)
    real = shutil.rmtree
    calls = {"n": 0}

    def once_refused(path, *args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise PermissionError(32, "in use by another process", str(path))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(service_mod, "EMPTY_DELETE_WAIT_S", 0.0)
    monkeypatch.setattr(shutil, "rmtree", once_refused)
    result = service._close_current_locked()
    assert result["removed_empty"] is True, result
    assert not folder.root.exists() and service._error is None
    assert calls["n"] == 2


@pytest.mark.parametrize("rows, starts", [(1, 0), (MIN_DRIVE_ROWS - 1, 0), (MIN_DRIVE_ROWS + 1, 1)])
def test_the_after_work_starts_only_for_a_folder_that_stays(tmp_path, monkeypatch, rows, starts):
    """A worker started on a folder that is being deleted reads the files the delete needs gone."""
    started = []
    monkeypatch.setattr(Recorder, "start_after_work", lambda self: started.append(self.folder.name))
    service, folder = _service_with_rows(tmp_path, rows)
    service._close_current_locked()
    assert len(started) == starts, (rows, started)
    assert folder.root.exists() is bool(starts)


def test_a_recorder_closed_on_its_own_still_starts_its_after_work(tmp_path, monkeypatch):
    """Every other caller of `Recorder.close()` (recover, convert, the tests) is unchanged."""
    started = []
    monkeypatch.setattr(Recorder, "start_after_work", lambda self: started.append(True))
    _service, folder = _service_with_rows(tmp_path, 3)
    _service._recorder.close()
    assert started == [True]


@pytest.mark.parametrize("what", ["a lap", "a drive's rows", "still recording", "unreadable"])
def test_the_start_keeps_a_marked_folder_that_is_not_empty(tmp_path, capsys, what):
    """The mark is the close's judgement; the start checks it again on the disk before deleting."""
    folder = _left_folder(tmp_path)
    (folder / lifecycle.DISCARD).write_text("x", encoding="utf-8")
    if what == "a lap":
        (folder / "session.json").write_text(json.dumps({"laps": [{"number": 1}]}),
                                             encoding="utf-8")
    elif what == "a drive's rows":
        from laps import columns as lap_columns
        (folder / "laps").mkdir()
        writer = lap_columns.RecordWriter(
            lap_columns.lap_record_path(folder / "laps" / "lap_001.csv"), ["t_s", "lap_dist_m"])
        for index in range(MIN_DRIVE_ROWS):
            writer.add({"t_s": index * 0.02, "lap_dist_m": float(index)})
        writer.close()
    elif what == "still recording":
        lifecycle.write_marker(folder)
    else:
        (folder / "session.json").write_text("{ not json", encoding="utf-8")
    assert lifecycle.remove_discarded(tmp_path) == []
    assert folder.is_dir(), f"a marked folder holding {what} was deleted"
    assert "kept" in capsys.readouterr().out


def test_a_folder_with_no_mark_is_never_touched(tmp_path):
    folder = _left_folder(tmp_path)
    assert lifecycle.remove_discarded(tmp_path) == []
    assert folder.is_dir()


def test_the_window_deletes_marked_folders_before_it_repairs(tmp_path):
    """Both calls run at every start, the delete first, so the repair never walks a marked folder."""
    text = (Path(__file__).resolve().parent.parent / "core" / "serve.py").read_text(encoding="utf-8")
    first = text.index("remove_discarded(SESSIONS_DIR)")
    assert first < text.index("repair_at_start(SESSIONS_DIR)")
