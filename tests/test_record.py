"""G55: the lap is one binary record, appended as it runs, and the lap line costs nothing.

The driver's decisions this file pins (rig check 2026-12-03 and its 2026-12-04 reply):

* **the binary column file is the recording** — one file per lap, no text written at the line and no
  duplicate `raw.csv.gz`; the CSV is produced on Export (`ingest.export`);
* **the block interval says what a kill loses** — a block a second, so at most one second of the lap
  (measured: 33 rows at 32 Hz), and `rows_unsaved_high_water` states it for every drive;
* **the facts are a separate low-priority process** — the recorder starts it and never waits for it;
* **a frame may never cost a file write** — the steady 20 % of a core the rig measured was
  `session.json` being rewritten once per frame from the game's jittering track length;
* **old drives are converted with checks** — `python -m ingest.convert`: backup, prove value by value,
  and only then remove anything; a drive that cannot be proved is left exactly as it was.

Every test here runs on files under `tmp_path` except the one that proves the values against a real
lap of the driver's drive, which skips when this machine does not carry it.
"""

from __future__ import annotations

import csv
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from core import csvio
from core.contract import LAP_COLUMNS, Frame, SessionMeta
from core.session import read_json
from ingest import convert as convert_mod
from ingest import synthetic
from ingest.recorder import MAX_PENDING_BLOCKS, Recorder
from laps import columns as lap_columns
from tests import real_drives

#: The driver's own 16:03 Nordschleife drive; the values are proved against its 20 823-row lap 10.
REAL_DRIVE = real_drives.drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
#: Lap 10 by the name the whole rest of the project uses for it; `lap_file_of` answers the record
#: (`laps/lap_010.colz`) when the driver converted the drive, which the rig's own copy now is.
REAL_LAP = REAL_DRIVE / "laps" / "lap_010.csv"

SYNTHETIC = synthetic.SyntheticTrack("Test Ring", "GP", 4_300.0, 11, corners=12, corner_radius_m=20.0)


def _meta(**overrides) -> SessionMeta:
    payload = dict(track="Test Ring", layout="GP", car="F-HIT", car_class="F-HIT",
                   date_utc="2026-01-01T00:00:00Z", game="AMS2", source="synthetic",
                   sample_hz=32.0, track_length_m=4_300.0)
    payload.update(overrides)
    return SessionMeta(**payload)


def _frames(rows):
    for row in rows:
        yield Frame(t_s=row["t_s"],
                    values={k: v for k, v in row.items() if k not in ("t_s", "lap")},
                    lap=row["lap"])


def _record(tmp_path: Path, laps: int = 2, *, stream: bool = False, worker: bool = False) -> Path:
    """A whole synthetic session recorded through the real `Recorder`."""
    folder = synthetic.write_session(tmp_path, SYNTHETIC, laps=laps, hz=32.0, stream=stream,
                                     worker=worker)
    return folder


# ------------------------------------------------------------------------------------------------
# 1. the values: the record is the CSV, column by column and byte for byte
# ------------------------------------------------------------------------------------------------

@real_drives.needs(REAL_DRIVE, "the 16:03 Nordschleife drive")
def test_the_record_holds_every_value_of_the_real_lap(tmp_path: Path) -> None:
    """All 75 columns, every row: the record answers what the lap file holds, bit for bit.

    The lap is read **through the app** (`lap_file_of` + `rows_for`), so this runs on the drive in
    either shape: a text lap (`laps/lap_010.csv`) or the record the driver's conversion made of it
    (`laps/lap_010.colz`) — rig check 2026-12-06 §10 made the rig's own 16:03 drive the second shape,
    and naming `lap_010.csv` by hand failed `FileNotFoundError` there.

    The byte-for-byte claim is kept on both shapes, by the file each shape has: the drive's own text
    where it still keeps one, and otherwise its own record rendered back to text — which is the text
    `ingest.convert` proved byte for byte before it removed the lap file, so the fresh record is being
    compared with the same bytes the conversion did.
    """
    folder = real_drives.require(REAL_DRIVE, "the 16:03 Nordschleife drive")
    source = lap_columns.lap_file_of(REAL_LAP)
    columns, rows = lap_columns.rows_for(source)
    base = float(rows[0].get("t_s") or 0.0)
    wanted = []
    for row in rows:
        copy = dict(row)
        if copy.get("t_s") is not None:
            copy["t_s"] = float(copy["t_s"]) - base
        wanted.append(copy)

    record = tmp_path / "laps" / "lap_010.colz"
    record.parent.mkdir(parents=True, exist_ok=True)
    writer = lap_columns.RecordWriter(record, columns)
    for row in wanted:
        writer.add(row)
    info = writer.close()
    assert info["rows"] == len(wanted)
    assert record.read_bytes()[:4] == b"SCC2"

    store = lap_columns.load(record)
    assert store.rows == len(wanted)
    for name in columns:
        assert store.values(name) == [row.get(name) for row in wanted], name

    # ...and rendered back into the text the recorder would have written, the same bytes
    reference = tmp_path / "reference.csv"
    csvio.write_csv(reference, columns, wanted)
    rendered = lap_columns.csv_text(record, columns).encode("utf-8")
    assert rendered == reference.read_bytes()
    if source.suffix.lower() == ".csv":
        assert rendered == source.read_bytes()           # the drive's own lap file, byte for byte
    else:
        # a converted drive has no lap file: the file it has is the record, and the record's rendering
        # is the text to compare against — `ingest.convert` proves that rendering before it removes
        # anything (`_prove`: "the record rendered back to CSV, byte for byte"). Measured on this
        # drive's lap 10: 20 823 rows, and the rendering is the 12 118 307 bytes of its lap file.
        assert not list((folder / "laps").glob("lap_010.csv")), "this drive keeps lap 10 as a record"
        assert rendered == lap_columns.csv_text(source, columns).encode("utf-8")

    # and the compaction (one compressed block per column) moves no value at all
    before = record.stat().st_size
    lap_columns.compact(record)
    assert record.stat().st_size < before
    again = lap_columns.load(record)
    for name in columns:
        assert again.values(name) == [row.get(name) for row in wanted], name


# ------------------------------------------------------------------------------------------------
# 2. what the app records: one record per lap, no text, no stream
# ------------------------------------------------------------------------------------------------

def test_the_apps_recording_is_one_record_per_lap_and_nothing_else(tmp_path: Path) -> None:
    folder = _record(tmp_path)
    laps = lap_columns.lap_files(folder)
    assert [path.suffix for path in laps] == [".colz"] * len(laps) and len(laps) == 2
    assert not (folder / "raw.csv.gz").exists(), "the duplicate stream is not written any more"
    assert not list((folder / "laps").glob("*.csv")), "no text is written at the line"
    for path in laps:
        assert path.read_bytes()[:4] == b"SCC2"

    meta = read_json(folder / "session.json")
    assert len(meta["laps"]) == 2
    stats = meta["recorder_stats"]
    assert stats["block_s"] == 1.0
    assert stats["blocks"] >= len(laps)
    # the queue's own bound is the worst a kill can lose while the disk keeps up; a *paced* recording
    # measures 33 rows (one block at 32 Hz — see the report), and this file feeds the recorder as fast
    # as Python can, so the queue is what bounds it here
    assert stats["rows_unsaved_high_water"] <= MAX_PENDING_BLOCKS * lap_columns.BLOCK_ROWS, stats
    assert stats["rows_unsaved_high_water"] <= stats["rows"]
    assert stats["block_rows"] == lap_columns.BLOCK_ROWS

    # every lap's `t_s` starts at 0 and the whole app reads the folder: the session summary, the
    # verdicts of the Session tab, and a trace for the Lines page
    from analysis import timeloss
    from core import session as sessions
    from laps.read import classify_folder

    for path in laps:
        _columns, rows = csvio.read_csv(path)
        assert rows[0]["t_s"] == 0.0, path.name
    assert sessions.summary(folder)["laps"] == 2
    verdicts = classify_folder(folder, lean=True).by_number()
    assert sorted(verdicts) == [1, 2]
    assert all(verdict.readable for verdict in verdicts.values())
    trace = timeloss.LapTrace.from_csv(laps[0], number=1, track_length_m=4_300.0)
    assert trace.s1 > 4_000.0


def test_the_lap_line_is_a_few_milliseconds_not_seven_seconds(tmp_path: Path) -> None:
    """The rig measured 7.5 s of work at the line (text + store + facts); the record's line is small."""
    folder = _record(tmp_path, laps=2)
    stats = read_json(folder / "session.json")["recorder_stats"]
    assert stats["lap_write_ms"], stats
    # the whole lap's after-work (0.3 s of facts, 0.13 s of compaction) is another process's, and this
    # is only the close + the classifier; 500 ms is a generous ceiling for a 4.3 km lap on the
    # development machine
    assert max(stats["lap_write_ms"]) < 500.0, stats["lap_write_ms"]


# ------------------------------------------------------------------------------------------------
# 3. the kill window: a block a second, and a killed record still reads
# ------------------------------------------------------------------------------------------------

def test_a_killed_recording_keeps_every_complete_block_and_no_trailer(tmp_path: Path) -> None:
    rows = list(_frames(synthetic.simulate(SYNTHETIC, laps=1, hz=32.0)))[:400]
    record = tmp_path / "laps" / "lap_001.colz"
    record.parent.mkdir(parents=True, exist_ok=True)
    writer = lap_columns.RecordWriter(record, LAP_COLUMNS)
    for frame in rows[:120]:                     # ~3.75 s of driving: three blocks and a bit
        writer.add({"t_s": frame.t_s, **frame.values})
    killed = tmp_path / "laps" / "killed.colz"
    shutil.copyfile(record, killed)             # the file as the OS had it when the process died
    for frame in rows[120:]:
        writer.add({"t_s": frame.t_s, **frame.values})
    written = writer.close()
    assert written["rows"] == len(rows)

    state = lap_columns.record_state(killed)
    assert state["record"] and not state["complete"], state
    assert 64 <= state["rows"] <= 130, state          # within one block of what was flushed
    assert state["rows"] < len(rows)
    store = lap_columns.load_record(killed)           # a torn block is dropped, the rest reads
    assert store.rows == state["rows"]
    assert record.stat().st_size > killed.stat().st_size


def test_the_block_interval_is_one_second_of_driving(tmp_path: Path) -> None:
    assert lap_columns.BLOCK_S == 1.0
    assert lap_columns.BLOCK_ROWS >= 32
    rows = list(_frames(synthetic.simulate(SYNTHETIC, laps=1, hz=32.0)))[:200]
    record = tmp_path / "laps" / "lap_001.colz"
    record.parent.mkdir(parents=True, exist_ok=True)
    writer = lap_columns.RecordWriter(record, LAP_COLUMNS)
    blocks_at = []
    for index, frame in enumerate(rows):
        if writer.add({"t_s": frame.t_s, **frame.values}):
            blocks_at.append(index)
    writer.close()
    assert len(blocks_at) >= 5
    steps = [b - a for a, b in zip([-1] + blocks_at, blocks_at)]
    assert max(steps) <= lap_columns.BLOCK_ROWS + 1, steps


# ------------------------------------------------------------------------------------------------
# 4. the facts worker: another process, and the recorder never waits for it
# ------------------------------------------------------------------------------------------------

def test_the_recorder_never_waits_for_the_facts_worker(tmp_path: Path, monkeypatch) -> None:
    started: list[list[str]] = []

    class _Stub:
        def poll(self):
            return None                     # still running for ever: the recorder must not care

        def wait(self, *args, **kwargs):     # pragma: no cover - the failure this test is for
            raise AssertionError("the recorder waited for the facts worker")

        def communicate(self, *args, **kwargs):   # pragma: no cover
            raise AssertionError("the recorder talked to the facts worker")

    def fake_popen(argv, **kwargs):
        started.append(list(argv))
        assert kwargs.get("stdout") is subprocess.DEVNULL, "a worker with a pipe can block a close"
        return _Stub()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False)
    for frame in _frames(synthetic.simulate(SYNTHETIC, laps=2, hz=32.0)):
        recorder.add(frame)
    folder = recorder.close()
    assert started, "no worker was started at all"
    assert started[0][1:4] == ["-m", "ingest.facts_worker", str(folder.root)], started[0]
    assert started[0][4:] == [] or started[0][4] == str(folder.root)


def test_the_worker_writes_the_facts_and_compacts_the_record(tmp_path: Path) -> None:
    from ingest import facts_worker
    from laps import facts

    folder = _record(tmp_path, laps=1, worker=False)
    record = lap_columns.lap_files(folder)[0]
    assert not lap_columns.record_state(record)["compressed"], "the recorder writes raw blocks"
    assert facts.read(record) is None
    result = facts_worker.work(folder)
    assert result["laps"], result
    assert lap_columns.record_state(record)["compressed"]
    assert lap_columns.record_state(record)["blocks"] == 1
    stored = facts.read(record)
    assert stored is not None and stored.marks and stored.line


# ------------------------------------------------------------------------------------------------
# 5. the steady 20 % of a core: a frame may not cost a session.json write
# ------------------------------------------------------------------------------------------------

def test_a_frame_cannot_cost_a_session_json_write(tmp_path: Path) -> None:
    """The rig's 20 % of a core was 0.688 `session.json` rewrites per frame (fsync + replace)."""
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False)
    writes = []
    real = recorder.folder.write_meta
    recorder.folder.write_meta = lambda: (writes.append(1), real())[1]
    frames = list(_frames(synthetic.simulate(SYNTHETIC, laps=1, hz=32.0)))[:600]
    for index, frame in enumerate(frames):
        # the game's own track length, jittering in the last digit, and a measured rate that moves
        recorder.update_from_source(track_length_m=4_300.000000001 + (0.0 if index % 3 else 1e-9),
                                    sample_hz=32.0 + 0.3 * ((index % 5) - 2) / 2.0)
        recorder.add(frame)
    recorder.close()
    assert len(writes) <= 3, f"{len(writes)} session.json writes for {len(frames)} frames"
    assert recorder.meta.recorder_stats["rows"] == len(frames)


# ------------------------------------------------------------------------------------------------
# 6. old drives: converted with checks, refusals left untouched
# ------------------------------------------------------------------------------------------------

def test_a_converted_drive_is_proved_value_by_value_and_keeps_a_backup(tmp_path: Path) -> None:
    # the old shape with its stream already gone — which is what every v0.3.24 recording looks like
    # (`ingest.convert`, `stream=False`) and the shape whose pages can be proved identical today. A
    # drive whose *intact* stream would be removed loses the answers the pages read off it (a lap type,
    # a row count, a folder missing from the pool) until the record carries them; the gate that catches
    # that, and names it, is `tests/test_convert_pages.py` (rig 2026-12-04).
    folder = _record(tmp_path / "in", laps=2, stream=True)
    (folder / "raw.csv.gz").unlink()                            # the v0.3.24 shape: text + store
    sessions = tmp_path / "in"
    before = {path.name: path.read_bytes() for path in sorted((folder / "laps").glob("*.csv"))}
    report = convert_mod.convert_drive(folder, backup_root=tmp_path / "backups")
    assert report["ok"], report
    assert report["laps"] and all(lap["ok"] for lap in report["laps"])
    assert report["pages"].get("clock_moved") is False, report["pages"]
    assert not list((folder / "laps").glob("*.csv")), "the old text was proved, so it goes"
    from laps import facts

    for path in lap_columns.lap_files(folder):
        assert path.suffix == ".colz" and path.read_bytes()[:4] == b"SCC2"
        name = f"{path.stem}.csv"
        assert lap_columns.csv_text(path).encode("utf-8") == before[name], name
        assert (tmp_path / "backups" / folder.name / "laps" / name).read_bytes() == before[name]
        # a converted drive is not a slower drive: its facts are made by the same worker
        assert facts.read(path) is not None, path.name
    assert sessions.is_dir()


def test_a_drive_whose_lap_cannot_be_proved_is_left_exactly_as_it_was(tmp_path: Path) -> None:
    folder = _record(tmp_path / "in", laps=1, stream=True)
    (folder / "raw.csv.gz").unlink()                           # a stream-less old drive, see above
    lap = next((folder / "laps").glob("*.csv"))
    # a value the six-decimal grid cannot hold: the record stores the CSV's own text, so this row
    # would come back different — and the drive must then be refused, not half-converted
    lines = lap.read_bytes().split(b"\r\n")
    cells = lines[1].split(b",")
    cells[3] = b"1.23456789"
    lines[1] = b",".join(cells)
    lap.write_bytes(b"\r\n".join(lines))
    original = {path.name: path.read_bytes() for path in (folder / "laps").glob("*.csv")}
    report = convert_mod.convert_drive(folder, backup_root=tmp_path / "backups")
    assert not report["ok"], report
    assert report.get("failures"), report
    assert "differs at byte" in report["failures"][0]["why"], report["failures"]
    for name, blob in original.items():
        assert (folder / "laps" / name).read_bytes() == blob, f"{name} was touched"


# ------------------------------------------------------------------------------------------------
# 7. the tools that read a drive still read it: check, intake, recover
# ------------------------------------------------------------------------------------------------

def test_check_reports_a_record_folder_as_sound(tmp_path: Path, capsys) -> None:
    from ingest import check as check_mod

    folder = _record(tmp_path, laps=2)
    assert check_mod.main([str(folder)]) == 0
    printed = capsys.readouterr().out
    assert "no raw.csv.gz: this drive is one record per lap" in printed
    assert "F1  CONFIRM" in printed


def test_intake_measures_a_record_folder(tmp_path: Path) -> None:
    from ingest import intake

    folder = _record(tmp_path, laps=1)
    facts = intake.frame_facts(folder)
    assert facts["rows"] > 1_000, facts
    assert facts["median_step_s"] > 0.0
    assert facts["channels_declared"] == len(LAP_COLUMNS)
    assert facts["channels_with_data"] > 50


def test_recover_rebuilds_a_record_folder_with_no_stream(tmp_path: Path) -> None:
    from ingest import recover

    folder = _record(tmp_path, laps=2)
    meta = read_json(folder / "session.json")
    numbers = [lap["number"] for lap in meta["laps"]]
    (folder / "session.json").unlink()
    write_json = json.dumps({**meta, "laps": []}, indent=2)
    (folder / "session.json").write_text(write_json, encoding="utf-8")
    result = recover.recover(folder)
    assert result["laps"] == len(numbers), result
    rebuilt = read_json(folder / "session.json")
    assert [lap["number"] for lap in rebuilt["laps"]] == numbers
    assert "recovered" in rebuilt["warnings"]
    assert result["stream"].startswith("no stream")
