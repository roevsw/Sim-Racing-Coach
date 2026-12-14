"""LOCAL FIX L87 — the four findings of the security review of 2026-12-12, held.

1. Only this PC, only the app's own page: a request addressed to another host (DNS rebinding) is
   refused, and so is any request that changes something when it comes from another website.
2. A drive's own text is text: every string field of a session.json, an imported zip's included,
   arrives on every page escaped, never as markup.
3. Import refuses a zip whose index says it unpacks to more than any session, before reading it.
4. A drive name with a drive letter (`C:x`) cannot point outside the sessions folder.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from core import serve
from ingest import importer
from ingest.synthetic import SyntheticTrack, write_session

DELETE = "/api/sessions/no-such-drive/delete"


# ------------------------------------------------------------------- 1. only this PC, only its page
@pytest.mark.parametrize("host", ["127.0.0.1:8765", "localhost:8765", "[::1]:8765", "127.0.0.1"])
def test_this_pc_is_answered(host: str) -> None:
    assert serve.request_refusal("GET", host, None, None) is None
    assert serve.request_refusal("POST", host, None, None) is None


@pytest.mark.parametrize("host", ["attacker.example", "attacker.example:8765", "192.168.1.5:8765", ""])
def test_any_other_host_is_refused_even_for_reading(host: str) -> None:
    why = serve.request_refusal("GET", host, None, None)
    assert why and "only on this PC" in why


def test_an_action_from_another_website_is_refused_and_the_page_s_own_is_not() -> None:
    host = "127.0.0.1:8765"
    for origin in ("https://evil.example", "http://127.0.0.1:8767", "http://localhost:8765", "null"):
        why = serve.request_refusal("POST", host, origin, None)
        assert why and "nothing was done" in why, origin
    assert serve.request_refusal("POST", host, "http://127.0.0.1:8765", None) is None
    assert serve.request_refusal("POST", host, None, "same-origin") is None
    for site in ("cross-site", "same-site"):
        assert serve.request_refusal("POST", host, None, site), site
    # reading is not an action: a foreign page may not read the answer anyway (the browser's rule)
    assert serve.request_refusal("GET", host, "https://evil.example", "cross-site") is None


def test_the_server_answers_a_refusal_with_a_403_and_the_reason(monkeypatch) -> None:
    monkeypatch.delenv(serve.TEST_HOSTS_SETTING, raising=False)
    foreign = TestClient(serve.app, base_url="http://attacker.example")
    answer = foreign.get("/api/health")
    assert answer.status_code == 403 and "only on this PC" in answer.json()["detail"]
    local = TestClient(serve.app, base_url="http://127.0.0.1:8765")
    assert local.get("/api/health").status_code == 200
    answer = local.post(DELETE, headers={"Origin": "https://evil.example"})
    assert answer.status_code == 403
    answer = local.post(DELETE, headers={"Sec-Fetch-Site": "cross-site"})
    assert answer.status_code == 403
    # the page's own request reaches the route (and the route answers for itself: no such drive)
    assert local.post(DELETE, headers={"Origin": "http://127.0.0.1:8765"}).status_code == 404


# ------------------------------------------------------------------------- 2. a drive's text is text
def _marked_drive(tmp_path: Path) -> tuple[Path, list[str]]:
    folder = write_session(tmp_path / "sessions", SyntheticTrack("Mark Ring", "GP", 4_300.0, 5,
                                                                 corners=10), laps=3)
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    marks: list[str] = []

    def mark(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(value, str) and key not in ("date_utc", "ended_utc", "type"):
                    node[key] = value + f"<i>M{len(marks)}</i>"
                    marks.append(key)
                else:
                    mark(value)
        elif isinstance(node, list):
            for item in node:
                mark(item)

    mark(meta)
    for lap in meta.get("laps") or []:              # a reason on every lap: the column the review found
        if isinstance(lap, dict):
            lap["reason"] = f"track_limits<i>M{len(marks)}</i>"
            marks.append("reason")
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder, marks


def test_no_text_from_a_drive_reaches_a_page_as_markup(monkeypatch, tmp_path: Path) -> None:
    folder, marks = _marked_drive(tmp_path)
    assert len(marks) >= 8, marks
    monkeypatch.setattr(serve, "SESSIONS_DIR", folder.parent)
    client = TestClient(serve.app)
    pages = [f"/session/{folder.name}?tab={tab}&laps=1,2" for tab in ("report", "graphs", "lines",
                                                                       "session")]
    pages += [f"/session/{folder.name}?tab=lines&withideal=1", "/history", "/"]
    for page in pages:
        answer = client.get(page)
        assert answer.status_code == 200, page
        raw = re.findall(r"<i>M(\d+)</i>", answer.text)
        assert not raw, f"{page}: {[marks[int(i)] for i in raw]} arrived as markup"
    # ... and the text is still there, as text
    assert "&lt;i&gt;M" in client.get(f"/session/{folder.name}?tab=report").text


# ---------------------------------------------------------------------- 3. the unpacked size first
def _zip(members: dict[str, bytes]) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as zipped:
        for name, body in members.items():
            zipped.writestr(name, body)
    return data.getvalue()


def test_import_refuses_a_zip_that_unpacks_to_more_than_any_session(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(importer, "MAX_UNPACKED_BYTES", 1_000_000)
    archive = tmp_path / "bomb.zip"
    archive.write_bytes(_zip({"a-drive/session.json": b"{}", "a-drive/raw.bin": b"\0" * 2_000_000}))
    assert archive.stat().st_size < 50_000                  # small on disk, large unpacked
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    with pytest.raises(importer.Refused) as caught:
        importer.import_session(archive, sessions, staging_dir=tmp_path / "staging")
    assert "would unpack to" in str(caught.value) and "nothing was imported" in str(caught.value)
    assert list(sessions.iterdir()) == []
    assert not any((tmp_path / "staging").rglob("raw.bin"))


def test_import_refuses_a_zip_with_more_files_than_any_session(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(importer, "MAX_MEMBERS", 3)
    archive = tmp_path / "many.zip"
    archive.write_bytes(_zip({f"a-drive/f{i}.txt": b"x" for i in range(4)}))
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    with pytest.raises(importer.Refused) as caught:
        importer.import_session(archive, sessions, staging_dir=tmp_path / "staging")
    assert "more than any session" in str(caught.value)
    assert list(sessions.iterdir()) == []


def test_the_limits_leave_room_for_every_real_drive() -> None:
    """The rig's largest drive on 2026-12-12: 90 MB in 30 files — far inside both limits."""
    assert importer.MAX_UNPACKED_BYTES >= 40 * 90 * 1024 ** 2
    assert importer.MAX_MEMBERS >= 100 * 30


# ------------------------------------------------------------------ 4. a name stays in sessions/
@pytest.mark.parametrize("name", ["C:x", "C:", "x:y", "..", "a/b", "a\\b", ""])
def test_a_drive_name_cannot_point_outside_the_sessions_folder(monkeypatch, tmp_path, name) -> None:
    monkeypatch.setattr(serve, "SESSIONS_DIR", tmp_path / "sessions")
    with pytest.raises(HTTPException) as caught:
        serve._session_folder(name)
    assert caught.value.status_code == 404
