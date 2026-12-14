"""The storage line at the bottom of History: what the drives, the store and the exports take on disk.

The driver's choice (2026-12-14): one line at the bottom of History with the numbers only — no
button, nothing deleted. What is pinned here:

* every number is counted from the files themselves, with the same function the Delete confirmation
  uses, so the line and a drive's "MB freed" can never disagree;
* the drive count is History's own listing of drive folders;
* the page asks for the numbers after it is drawn (`/api/storage`), so History builds exactly as fast
  as before, and the line sits above "back to this run";
* the answer only reads: it accepts no POST;
* a disk that cannot be read says so in words, and never shows a number it does not have.
"""

from __future__ import annotations

from pathlib import Path

from core import manage, serve
from core.state import state_root
from ingest.synthetic import SyntheticTrack, write_session


def _client(monkeypatch, tmp_path: Path):
    """A test client whose `sessions/` and `exports/` live in `tmp_path`, never in the app folder."""
    from fastapi.testclient import TestClient

    sessions = tmp_path / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    exports = tmp_path / "exports"
    exports.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(serve, "SESSIONS_DIR", sessions)
    monkeypatch.setattr(serve, "EXPORTS_DIR", exports)
    return TestClient(serve.app), sessions, exports


def _two_drives(sessions: Path) -> list[Path]:
    return [write_session(sessions, SyntheticTrack(name, "GP", 4_300.0, 5, corners=10), laps=2)
            for name in ("Storage Ring", "Second Ring")]


def test_the_numbers_are_counted_from_the_files(monkeypatch, tmp_path) -> None:
    client, sessions, exports = _client(monkeypatch, tmp_path)
    drives = _two_drives(sessions)
    (exports / "one.zip").write_bytes(b"x" * 123_456)

    answer = client.get("/api/storage")

    assert answer.status_code == 200
    body = answer.json()
    assert body["drives"]["count"] == 2
    assert body["drives"]["bytes"] == sum(manage.folder_bytes(folder) for folder in drives)
    assert body["exports"] == 123_456
    store = state_root() / ".cache"
    assert body["store"] == (manage.folder_bytes(store) if store.is_dir() else 0)
    assert body["free"] > 0
    assert answer.headers["cache-control"] == "no-store", "a stored answer would show yesterday's disk"


def test_the_sentence_says_each_number_once(monkeypatch, tmp_path) -> None:
    client, sessions, _exports = _client(monkeypatch, tmp_path)
    _two_drives(sessions)

    body = client.get("/api/storage").json()
    sentence = body["sentence"]

    assert sentence.startswith("Disk: drives ")
    assert f"drives {manage.human_bytes(body['drives']['bytes'])} (2)" in sentence
    assert f"store {manage.human_bytes(body['store'])}" in sentence
    assert f"exports {manage.human_bytes(body['exports'])}" in sentence
    assert f"{manage.human_bytes(body['free'])} free on {body['disk']}" in sentence


def test_no_drive_and_no_export_folder_is_zero_not_an_error(monkeypatch, tmp_path) -> None:
    client, _sessions, exports = _client(monkeypatch, tmp_path)
    exports.rmdir()

    body = client.get("/api/storage").json()

    assert body["drives"] == {"bytes": 0, "count": 0}
    assert body["exports"] == 0


def test_history_carries_the_line_above_the_way_back(monkeypatch, tmp_path) -> None:
    client, sessions, _exports = _client(monkeypatch, tmp_path)
    _two_drives(sessions)

    page = client.get("/history").text

    assert 'id="storageline"' in page
    assert "fetch('/api/storage'" in page
    assert page.index('id="storageline"') < page.index("back to this run"), \
        "the line is the last thing above the way back to the run"


def test_the_answer_only_reads(monkeypatch, tmp_path) -> None:
    client, _sessions, _exports = _client(monkeypatch, tmp_path)

    assert client.post("/api/storage").status_code == 405


def test_a_disk_that_cannot_be_read_says_so(monkeypatch, tmp_path) -> None:
    client, _sessions, _exports = _client(monkeypatch, tmp_path)

    def refuse(_path):
        raise OSError("the disk did not answer")

    monkeypatch.setattr(serve.shutil, "disk_usage", refuse)
    answer = client.get("/api/storage")

    assert answer.status_code == 500
    assert answer.json() == {"detail": "disk use could not be read: the disk did not answer"}
