"""LOCAL FIX L68 (rig 2026-12-11): a one-row session leaves no folder — in the format the app records.

The rule existed (C4, then v0.3.35: *"A one-row session should not become a drive"*) and its test
passed, but the test used the recorder's default mode. The app itself records the **record** format
(`stream=False, frame_writes=False`, `RecorderService._open`), where the close writes the last,
partial lap as a record file — and "any lap record on disk" made the rule keep the folder. On the rig
that left one SimHub folder per drive holding the single frame SimHub publishes while the track
loads (`2026-12-10_2237_…model3`, `2026-12-11_0027_…model3`).
"""

from __future__ import annotations

from pathlib import Path

from core.contract import Frame, SessionMeta, SourceStatus
from ingest.recorder import Recorder
from ingest.service import MIN_DRIVE_ROWS, RecorderService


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


def _close_after(tmp_path: Path, rows: int):
    meta = SessionMeta(track="Ring", layout="GP", car="C", car_class="K",
                       date_utc="2026-01-01T00:00:00Z", game="AMS2", source="simhub",
                       sample_hz=60.0, track_length_m=4_300.0)
    service = RecorderService(_Quiet(), tmp_path / "sessions")
    # the app's own way of recording (`RecorderService._open`)
    service._recorder = Recorder(tmp_path / "sessions", meta, {"channels": {}}, stream=False,
                                 frame_writes=False)
    folder = service._recorder.folder
    service._run_sessions = [folder.name]
    service._key = ()
    for index in range(rows):
        service._recorder.add(Frame(t_s=index * 0.02,
                                    values={"speed_kmh": 1.0, "lap_dist_m": 297.6 + index}))
    return folder, service._close_current_locked(), service


def test_one_row_in_the_record_format_leaves_no_folder(tmp_path):
    folder, result, service = _close_after(tmp_path, 1)
    assert result["removed_empty"] is True, result
    assert not folder.root.exists(), "the one-frame session stayed on disk as a drive"
    assert service._run_sessions == []


def test_a_few_rows_short_of_a_drive_leave_no_folder_either(tmp_path):
    folder, result, _ = _close_after(tmp_path, MIN_DRIVE_ROWS - 1)
    assert result["removed_empty"] is True, result
    assert not folder.root.exists()


def test_a_stint_s_worth_of_rows_keeps_its_folder(tmp_path):
    folder, result, _ = _close_after(tmp_path, MIN_DRIVE_ROWS + 1)
    assert result.get("removed_empty") is not True, result
    assert folder.root.is_dir() and any((folder.root / "laps").iterdir())
