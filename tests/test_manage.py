"""G9 — deleting a session or single laps, and the checks that keep the folder readable.

The driver asked for Delete next to Export because old sessions take disk space and make History
long, and for single laps because one bad lap is not worth comparing against for ever. Both are
irreversible, so what these tests pin is the *refusals* as much as the removal: a recording is never
deleted, a damaged stream is never rewritten from its readable part, and a lap delete leaves the lap
files, `session.json` and `raw.csv.gz` agreeing.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
from pathlib import Path

import pytest

from core import manage
from ingest.synthetic import SyntheticTrack, write_session


@pytest.fixture
def folder(tmp_path) -> Path:
    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=10, corner_radius_m=25.0)
    return write_session(tmp_path, track, laps=4, spin_lap=2, hz=30.0)


def _raw_laps(folder: Path) -> list[int]:
    with gzip.open(folder / "raw.csv.gz", "rt", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return sorted({int(float(row["lap"])) for row in rows if row.get("lap")})


def _session(folder: Path) -> dict:
    return json.loads((folder / "session.json").read_text(encoding="utf-8"))


def test_deleting_one_lap_removes_its_file_entry_and_raw_rows(folder) -> None:
    before = _raw_laps(folder)
    assert 2 in before
    result = manage.delete_laps(folder, [2])
    assert result["deleted_laps"] == [2]
    assert 2 not in _raw_laps(folder), "the lap is still in raw.csv.gz"
    assert not (folder / "laps" / "lap_002.csv").exists()
    assert 2 not in [lap["number"] for lap in _session(folder)["laps"]]
    assert _session(folder)["deleted_laps"] == [2]
    # the other laps are untouched
    assert sorted(lap["number"] for lap in _session(folder)["laps"]) == [1, 3, 4]
    assert _raw_laps(folder) == [1, 3, 4]


def test_the_report_is_rebuilt_without_the_deleted_lap(folder) -> None:
    from analysis.report import build_report

    assert len(build_report(folder)["laps"]) == 4
    manage.delete_laps(folder, [4])
    report = build_report(folder)
    assert [lap["number"] for lap in report["laps"]] == [1, 2, 3]


def test_deleting_every_lap_is_refused(folder) -> None:
    with pytest.raises(manage.Refused) as exc:
        manage.delete_laps(folder, [1, 2, 3, 4])
    assert "Delete session" in str(exc.value)
    assert (folder / "laps" / "lap_001.csv").exists(), "a refusal must not have removed anything"


def test_a_recording_is_never_deleted(folder) -> None:
    (folder / "session.inprogress").write_text("{}", encoding="utf-8")
    with pytest.raises(manage.Refused) as exc:
        manage.delete_session(folder)
    assert "recorded" in str(exc.value)
    assert folder.is_dir()
    with pytest.raises(manage.Refused):
        manage.delete_laps(folder, [1])


def test_a_damaged_raw_stream_is_not_rewritten(folder) -> None:
    """Rewriting a damaged stream from its readable part would throw the unreadable tail away."""
    stream = (folder / "raw.csv.gz").read_bytes()
    (folder / "raw.csv.gz").write_bytes(stream[: len(stream) // 2])       # cut the member
    with pytest.raises(manage.Refused) as exc:
        manage.delete_laps(folder, [1])
    assert "damaged" in str(exc.value)
    assert (folder / "laps" / "lap_001.csv").exists()


def test_deleting_the_session_frees_the_folder_and_reports_bytes(folder) -> None:
    size = manage.folder_bytes(folder)
    assert size > 1000
    result = manage.delete_session(folder)
    assert result["bytes"] == size
    assert result["laps"] == 4
    assert not folder.exists()


def test_the_history_page_offers_delete_with_the_size(tmp_path, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from core import serve

    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=10, corner_radius_m=25.0)
    base = tmp_path / "sessions"
    base.mkdir()
    session = write_session(base, track, laps=3, hz=30.0)
    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    page = TestClient(serve.app).get("/history").text
    assert "Delete session" in page
    assert f"data-session='{session.name}'" in page
    assert "delete single laps" in page
    assert "frees " in page


def test_the_endpoints_delete_and_refuse(tmp_path, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from core import serve

    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 5, corners=10, corner_radius_m=25.0)
    base = tmp_path / "sessions"
    base.mkdir()
    session = write_session(base, track, laps=3, hz=30.0)
    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    client = TestClient(serve.app)
    answer = client.post(f"/api/sessions/{session.name}/laps/delete", json={"laps": [2]})
    assert answer.status_code == 200, answer.text
    assert answer.json()["deleted_laps"] == [2]
    assert 2 not in [lap["number"] for lap in _session(session)["laps"]]
    (session / "session.inprogress").write_text("{}", encoding="utf-8")
    refused = client.post(f"/api/sessions/{session.name}/delete")
    assert refused.status_code == 409
    assert "recorded" in refused.json()["detail"]
