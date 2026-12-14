"""L21 and G57: a drive with no `raw.csv.gz` is a drive — and repairing one keeps what it knew.

The rig's check of 2026-12-04 (G55, G57) removed the duplicate stream. Three things followed from
that, and each one is pinned here:

* **a folder without a stream was not listed as a drive at all** (`list_session_folders` asked for
  `raw.csv.gz`), so every new recording and every converted drive was invisible to the PB, the
  ideal, History and the warm sweep. After the rig's conversion the PB pool held 16 of 59 folders
  and the all-time best fell 7:21.171 → 7:32.920 (L21, adopted here);
* **start-up repair skipped it for the same reason** (`repair_at_start`), so a killed recording
  stayed `session.inprogress` / `inspect` = `repair` until the rig ran `python -m ingest.recover`
  by hand;
* **`ingest.recover` dropped every lap's `conditions` and `ended_utc`**, left the marker, and wrote
  the cut-off lap as `timed, valid` (G57). The weather went "dry" → "(conditions unknown)" and the
  lap-end clock — the one that pairs a copy with its native drive — was gone.

The last test is the one the release actually asks for: **the record shape and the old stream shape
must answer the same question**, lap by lap, on the same frames.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import csvio
from core.session import list_session_folders, read_json, write_json_atomic
from ingest import synthetic
from ingest.lifecycle import MARKER, OK, REPAIR, inspect, marker_path, repair_at_start
from ingest.recover import recover
from laps import columns as lap_columns
from laps.read import classify_folder

TRACK = synthetic.SyntheticTrack("Test Ring", "GP", 4_300.0, 11, corners=12, corner_radius_m=20.0)


def _drive(tmp_path: Path, *, laps: int = 3, stream: bool = False) -> Path:
    return synthetic.write_session(tmp_path, TRACK, laps=laps, hz=32.0, stream=stream, worker=False)


def _killed(folder: Path) -> None:
    """Leave the marker a killed recorder leaves: a pid that no longer runs."""
    marker_path(folder).write_text(json.dumps({"pid": 999_999_999, "opened": 0.0}), encoding="utf-8")


def _set_fields(folder: Path, *, conditions: dict, ended: str) -> None:
    """Give every lap the two fields a finished recording carries (what a kill test must not lose)."""
    path = folder / "session.json"
    payload = read_json(path)
    for entry in payload["laps"]:
        entry["conditions"] = dict(conditions)
        entry["ended_utc"] = ended
    write_json_atomic(path, payload)


# ------------------------------------------------------------------------------------------------
# L21: the drive list
# ------------------------------------------------------------------------------------------------

def test_a_recorded_drive_without_a_stream_is_listed(tmp_path: Path) -> None:
    folder = _drive(tmp_path)
    assert not (folder / "raw.csv.gz").exists(), "a v0.3.24 recording must have no stream"
    assert list_session_folders(tmp_path) == [folder]


def test_an_empty_session_is_not_a_drive(tmp_path: Path) -> None:
    """`new_session_folder` makes `laps/` when the folder opens: the folder counts with a lap in it."""
    folder = tmp_path / "2026-01-01_0000_ams2_test-ring_gp_f-hit"
    (folder / "laps").mkdir(parents=True)
    write_json_atomic(folder / "session.json", {"laps": [], "track_length_m": 4_300.0})
    assert list_session_folders(tmp_path) == []


def test_a_drive_with_a_stream_is_still_listed(tmp_path: Path) -> None:
    folder = _drive(tmp_path, stream=True)
    assert (folder / "raw.csv.gz").is_file()
    assert list_session_folders(tmp_path) == [folder]


# ------------------------------------------------------------------------------------------------
# G57: repair at start, and what a repair keeps
# ------------------------------------------------------------------------------------------------

def test_start_up_repair_repairs_a_streamless_folder(tmp_path: Path) -> None:
    folder = _drive(tmp_path)
    _killed(folder)                          # what a killed recorder leaves behind
    assert inspect(folder) == REPAIR
    repaired = repair_at_start(tmp_path)
    assert repaired == [folder.name]
    assert not (folder / MARKER).exists()
    assert inspect(folder) == OK


def test_recovery_keeps_the_conditions_and_the_end_clock(tmp_path: Path) -> None:
    folder = _drive(tmp_path)
    _set_fields(folder, conditions={"label": "dry"}, ended="2026-01-01T00:20:00Z")
    _killed(folder)
    result = recover(folder)
    assert result.get("error") is None
    payload = read_json(folder / "session.json")
    assert [lap["conditions"].get("label") for lap in payload["laps"]] == ["dry"] * len(payload["laps"])
    assert {lap["ended_utc"] for lap in payload["laps"]} == {"2026-01-01T00:20:00Z"}
    assert not (folder / MARKER).exists(), "a finished repair clears the marker"
    assert inspect(folder) == OK


def test_the_cut_off_lap_is_typed_in(tmp_path: Path) -> None:
    """The lap the kill cut short did not reach the line: it is an `in`, not a `timed` lap (G57)."""
    folder = _drive(tmp_path, laps=3)
    last = lap_columns.lap_file_of(folder / "laps" / "lap_003.csv")
    assert lap_columns.record_state(last)["complete"], "a closed recording is a complete record"
    data = last.read_bytes()
    last.write_bytes(data[: int(len(data) * 0.6)])      # torn last block, exactly what a kill leaves
    assert not lap_columns.record_state(last)["complete"]
    _killed(folder)
    recover(folder)
    laps = read_json(folder / "session.json")["laps"]
    assert len(laps) == 3
    assert laps[-1]["type"] == "in", laps
    assert [lap["type"] for lap in laps[:-1]] != ["in", "in"], "the complete laps keep their own type"
    assert inspect(folder) == OK


# ------------------------------------------------------------------------------------------------
# the release's real question: the record shape answers what the stream shape answered
# ------------------------------------------------------------------------------------------------

def test_the_record_shape_answers_what_the_stream_shape_answered(tmp_path: Path) -> None:
    """The same frames, recorded both ways, must classify the same lap by lap.

    This is the test the conversion defect of v0.3.24 was missing (the proof compared the lap files
    and could not see what the readers took from the stream). It is also the promise a new
    recording makes: no stream, same answer.
    """
    streamed = _drive(tmp_path / "a", laps=3, stream=True)
    recorded = _drive(tmp_path / "b", laps=3, stream=False)
    left, right = classify_folder(streamed), classify_folder(recorded)
    assert len(left.verdicts) == len(right.verdicts) == 3
    for one, other in zip(left.verdicts, right.verdicts):
        assert (one.type, one.valid) == (other.type, other.valid), (one, other)
        assert bool(one.reason) == bool(other.reason), (one.reason, other.reason)
    times = [[lap["time_s"] for lap in read_json(folder / "session.json")["laps"]]
             for folder in (streamed, recorded)]
    for one, other in zip(*times):
        assert one == pytest.approx(other, abs=0.05), (times)
    # and the same rows per lap: the record holds the rows the text lap file held, not a thinner lap
    for number in (1, 2, 3):
        name = f"lap_{number:03d}"
        text_rows = len(csvio.read_csv(streamed / "laps" / f"{name}.csv")[1])
        record = lap_columns.lap_file_of(recorded / "laps" / f"{name}.csv")
        assert lap_columns.record_state(record)["rows"] == text_rows, name
