"""A16: end the session from the page, and export it as one zip.

The driver could not zip a session while the app was running, so this is the whole path: a control
that closes the folder exactly as `Recorder.close()` does, and an export that writes the archive
`ingest.intake` reads. Everything here runs in-process — the Windows half (a file Explorer or Defender
holds open) is stated in the report as unverified.
"""

from __future__ import annotations

import gzip
import threading
import time
import zipfile
from collections import deque
from pathlib import Path

import pytest

from core.contract import Frame, SessionMeta, SourceStatus
from core.session import read_json
from ingest.check import main as check_main
from ingest.recorder import Recorder
from ingest.synthetic import SyntheticTrack, write_session

TRACK_LENGTH_M = 4_300.0


# ------------------------------------------------------------------ a source the test drives
class _Feeder:
    """One frame per `read()`, pushed by the test, so no assertion depends on wall-clock pacing.

    When the queue is empty `read()` returns `[]` and `connected` stays True: a game that has stopped
    sending frames but has not gone away (the car in the pits, the menus). That is exactly the state
    in which the service must *not* close the session on its own, so the test keeps control.
    """

    source_id = "feeder"

    def __init__(self) -> None:
        self._cv = threading.Condition()
        self._frames: deque[Frame] = deque()
        self._status = SourceStatus(connected=True, game="AMS2", track="Test Ring", layout="GP",
                                    car="F-HIT G1", car_class="F-HIT",
                                    track_length_m=TRACK_LENGTH_M, sample_hz_measured=60.0)

    def push(self, frames: list[Frame]) -> None:
        with self._cv:
            self._frames.extend(frames)
            self._cv.notify_all()

    def read(self) -> list[Frame]:
        with self._cv:
            if not self._frames:
                self._cv.wait(0.05)
            return [self._frames.popleft()] if self._frames else []

    def open(self, cfg) -> None: pass
    def close(self) -> None: pass
    def status(self) -> SourceStatus: return self._status
    def channels(self) -> dict[str, bool]: return {"speed_kmh": True, "lap_dist_m": True}
    def provenance(self) -> dict: return {"distance_source": "game"}


def _lap_frames(laps: int, *, t0: float = 0.0, lap0: int = 1, step_m: float = 30.0,
                step_s: float = 0.02) -> list[Frame]:
    """`laps` clean laps of a 4.3 km ring: the distance wraps, the counter steps with it."""
    frames: list[Frame] = []
    t, lap, dist = t0, lap0, 1.0
    for _ in range(laps):
        while dist < TRACK_LENGTH_M:
            frames.append(Frame(t_s=t, lap=lap,
                                values={"lap_dist_m": dist, "speed_kmh": 120.0, "lap_valid": 1,
                                        "throttle": 1.0, "gear": 4}))
            dist += step_m
            t += step_s
        dist -= TRACK_LENGTH_M
        lap += 1
    return frames


def _wait(predicate, *, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("timed out waiting for the service")


def _track() -> SyntheticTrack:
    # the shape `test_check_confirms_a_synthetic_session` already proves passes C1-C7
    return SyntheticTrack("Ring", "GP", TRACK_LENGTH_M, 5, corners=12, corner_radius_m=20.0)


# ------------------------------------------------------------------ end the session (acceptance)
def test_end_session_leaves_a_complete_folder_and_the_next_frame_opens_a_new_one(tmp_path: Path) -> None:
    from ingest.lifecycle import OK, inspect, marker_path
    from ingest.service import RecorderService

    # a writer thread another test in this worker left behind is not this service's: remember
    # which ones were already running and check only the ones this test's service starts
    before = {id(thread) for thread in threading.enumerate() if thread.name == "sim-coach-writer"}
    feeder = _Feeder()
    service = RecorderService(feeder, tmp_path)
    service.start()
    try:
        frames = _lap_frames(3)
        feeder.push(frames)
        _wait(lambda: service.state()["frames_written"] == len(frames))
        first = service.state()["session_id"]
        assert service.state()["recording"] is True
        folder = tmp_path / first
        assert marker_path(folder).exists(), "a recording session must carry the marker"

        result = service.end_session()

        assert result["ok"] is True, result
        assert result["ended"] is True
        assert result["session_id"] == first
        assert result["laps"] >= 2, result
        assert not marker_path(folder).exists(), "close() did not finish: the marker is still there"
        assert inspect(folder) == OK
        meta = read_json(folder / "session.json")
        assert len(meta["laps"]) >= 2
        assert meta["recorder_stats"]["rows"] == len(frames)
        from laps.columns import lap_files, load

        laps = lap_files(folder)
        assert len(laps) == len(meta["laps"]), [path.name for path in laps]
        for path in laps:
            # G55: the app records one binary record per lap, closed by close() — no text, no stream
            assert load(path).rows > 0, path.name
            assert path.read_bytes()[:4] == b"SCC2", path.name
            assert not (folder / "laps" / f"{path.stem}.csv").exists()
        assert sum(load(path).rows for path in laps) == len(frames)
        assert not any(t.name == "sim-coach-writer" and id(t) not in before and t.is_alive()
                       for t in threading.enumerate())
        assert service.state()["recording"] is False

        # the next frame on track opens a second folder, not a continuation of the first
        feeder.push(_lap_frames(2, t0=10_000.0, lap0=10))
        _wait(lambda: service.state()["recording"] is True)
        second = service.state()["session_id"]
        assert second != first
        assert (tmp_path / second / "session.json").is_file()
        assert marker_path(tmp_path / second).exists()
    finally:
        service.stop()
    assert not marker_path(tmp_path / second).exists(), "stop() must close the second session too"


def test_ending_a_session_that_is_not_recording_is_not_an_error(tmp_path: Path) -> None:
    from ingest.service import RecorderService

    result = RecorderService(_Feeder(), tmp_path).end_session()
    assert result == {"ok": True, "ended": False, "session_id": None}


def test_a_close_that_raises_still_detaches_the_recorder(tmp_path: Path, monkeypatch) -> None:
    """One bad lap write used to leave the recorder attached and answer every frame with a raise."""
    from ingest.service import RecorderService

    feeder = _Feeder()
    service = RecorderService(feeder, tmp_path)
    service.start()
    try:
        frames = _lap_frames(2)
        feeder.push(frames)
        _wait(lambda: service.state()["frames_written"] == len(frames))

        def explodes(**_kwargs) -> None:
            raise OSError("no space left on device")

        monkeypatch.setattr(service._recorder, "close", explodes)
        result = service.end_session()

        assert result["ok"] is False
        assert "no space left on device" in result["error"]
        assert service.state()["recording"] is False
        assert "no space left" in (service.state()["error"] or "")
        # and the next frame still gets a session, rather than an endless "recorder already closed"
        feeder.push(_lap_frames(1, t0=20_000.0, lap0=20))
        _wait(lambda: service.state()["recording"] is True)
    finally:
        service.stop()


# ------------------------------------------------------------------ export
def test_export_writes_a_zip_that_intake_reads_back(tmp_path: Path) -> None:
    from ingest import intake
    from ingest.export import export_session

    src = write_session(tmp_path / "sessions", _track(), laps=2)
    first = export_session(src, tmp_path / "exports")
    archive = Path(first["path"])

    assert archive == tmp_path / "exports" / f"{src.name}.zip"
    assert first["session"] == src.name and first["laps"] == 2
    with zipfile.ZipFile(archive) as zipped:
        names = zipped.namelist()
        compress = {info.filename: info.compress_type for info in zipped.infolist()}
    assert f"{src.name}/session.json" in names
    assert f"{src.name}/raw.csv.gz" in names
    assert f"{src.name}/laps/lap_001.csv" in names
    assert not any(name.endswith("session.inprogress") for name in names)
    assert all("\\" not in name for name in names), "a Windows-style name is what intake has to repair"
    assert compress[f"{src.name}/raw.csv.gz"] == zipfile.ZIP_STORED, "a gzip stream is already compressed"

    before = archive.read_bytes()
    export_session(src, tmp_path / "exports")
    assert archive.read_bytes() == before, "two exports of one folder must be the same bytes"

    root = intake.extract(archive)
    found = intake.find_sessions(root)
    assert [path.name for path in found] == [src.name]
    assert intake.frame_facts(found[0])["rows"] == intake.frame_facts(src)["rows"]
    assert check_main([str(found[0])]) == 0


def test_export_refuses_a_session_that_is_still_recording(tmp_path: Path) -> None:
    from ingest.export import SessionStillRecording, export_session

    meta = SessionMeta(track="T", layout="L", car="C", car_class="K",
                       date_utc="2026-01-01T00:00:00Z", game="AMS2", source="native_ams2",
                       sample_hz=60.0, track_length_m=TRACK_LENGTH_M)
    recorder = Recorder(tmp_path / "sessions", meta, {"channels": {}})
    for i in range(20):
        recorder.add(Frame(t_s=i * 0.02, lap=1,
                           values={"lap_dist_m": 10.0 + i * 30.0, "speed_kmh": 100.0,
                                   "lap_valid": 1}))
    try:
        with pytest.raises(SessionStillRecording):
            export_session(recorder.folder.root, tmp_path / "exports")
        assert not list((tmp_path / "exports").glob("*.zip")), "a refused export leaves no half archive"
    finally:
        recorder.close()

    result = export_session(recorder.folder.root, tmp_path / "exports")   # end the session, then it works
    assert result["files"] >= 3
    assert Path(result["path"]).is_file()


# ------------------------------------------------------------------ the endpoints
def test_the_end_and_export_endpoints(tmp_path: Path, monkeypatch) -> None:
    from fastapi import HTTPException
    from fastapi.testclient import TestClient

    import core.serve as serve

    src = write_session(tmp_path / "sessions", _track(), laps=1)
    calls: dict[str, bool] = {}

    class _Service:
        def end_session(self) -> dict:
            calls["end"] = True
            return {"ok": True, "ended": True, "session_id": src.name, "laps": 1, "rows": 42}

        def state(self) -> dict:
            return {"recording": False, "session_id": src.name}

    monkeypatch.setattr(serve, "_service", _Service())
    monkeypatch.setattr(serve, "SESSIONS_DIR", tmp_path / "sessions")
    monkeypatch.setattr(serve, "EXPORTS_DIR", tmp_path / "exports")
    client = TestClient(serve.app)

    ended = client.post("/api/session/end")
    assert ended.status_code == 200
    payload = ended.json()
    assert payload["ended"] is True and payload["session_id"] == src.name
    assert payload["state"]["recording"] is False
    assert calls == {"end": True}

    exported = client.post(f"/api/sessions/{src.name}/export")
    assert exported.status_code == 200
    body = exported.json()
    assert Path(body["path"]) == tmp_path / "exports" / f"{src.name}.zip"
    assert Path(body["path"]).is_file()

    assert client.post("/api/sessions/no-such-session/export").status_code == 404
    for bad in ("..", "../x", "a/b", "a\\b", ""):
        with pytest.raises(HTTPException):
            serve._session_folder(bad)

    monkeypatch.setattr(serve, "_service", None)
    assert client.post("/api/session/end").status_code == 409


def test_a_session_that_wrote_nothing_leaves_no_folder_behind(tmp_path: Path) -> None:
    """C4 (rig 2026-11-29): a SimHub instance opened a folder 4 s before the identity was known.

    An empty folder is noise in History and holds nothing worth keeping, so closing it removes it and
    forgets the name. The rule is narrow: no rows, no laps, no lap files.
    """
    from ingest.service import RecorderService

    class _Dead:
        source_id = "simhub"

        def status(self) -> SourceStatus:
            return SourceStatus()

        def read(self) -> list[Frame]:
            return []

        def channels(self) -> dict:
            return {}

        def provenance(self) -> dict:
            return {}

    meta = SessionMeta(track="Ring", layout="GP", car="C", car_class="K",
                       date_utc="2026-01-01T00:00:00Z", game="AMS2", source="simhub",
                       sample_hz=45.0, track_length_m=4_300.0)
    service = RecorderService(_Dead(), tmp_path / "sessions")
    service._recorder = Recorder(tmp_path / "sessions", meta, {"channels": {}})
    folder = service._recorder.folder
    service._run_sessions = [folder.name]
    service._key = ()
    assert folder.root.is_dir()

    result = service._close_current_locked()
    assert result["removed_empty"] is True
    assert not folder.root.exists(), "an empty session folder was left in History"
    assert service._run_sessions == []

    #: **one row is not a drive either** (v0.3.35, the rig's §5): `2026-12-09_1051_…` was opened when the
    #: session's identity changed a moment later, closed with 1 row and 0 laps, and History listed it.
    #: The person's rule: *"A one-row session should not become a drive."*
    service._recorder = Recorder(tmp_path / "sessions", meta, {"channels": {}})
    one_row = service._recorder.folder
    service._recorder.add(Frame(t_s=0.0, values={"speed_kmh": 1.0, "lap_dist_m": 1.0}))
    result = service._close_current_locked()
    assert result["removed_empty"] is True
    assert not one_row.root.exists(), "a one-row session was left in History as a drive"

    # ...and a session with a stint's worth of rows keeps its folder
    from ingest.service import MIN_DRIVE_ROWS

    service._recorder = Recorder(tmp_path / "sessions", meta, {"channels": {}})
    kept = service._recorder.folder
    for index in range(MIN_DRIVE_ROWS + 1):
        service._recorder.add(Frame(t_s=index * 0.02,
                                    values={"speed_kmh": 1.0, "lap_dist_m": 1.0 + index}))
    result = service._close_current_locked()
    assert result.get("removed_empty") is not True
    assert kept.root.is_dir()
