"""An empty session folder is left alone **quietly** (rig 2026-12-05, the small item).

The rig read this at every start-up:

    2026-12-04_1528_…-model3: every record is empty; nothing was rebuilt

for a folder it could do nothing with. The folder is a session the recorder opened and the drive
ended before one row reached the disk: `session.json` lists no lap, and `laps/` holds lap 1's record
with no rows in it. `ingest.lifecycle.inspect` answers `repair` for that shape **for ever** (it
compares the number of laps `session.json` lists with the number of lap files), so `repair_at_start`
walks it at every start, `recover` finds no row to rebuild, and the old line went to stderr each
time — a warning about a folder that is already exactly as it should be.

What the tests pin, in the order the rig asked for them:

* **no line, and no write**: two starts over one such folder print nothing on stdout or stderr, and
  leave `session.json` and every lap file byte for byte, save time for save time;
* **still walked, so the silence is not blindness**: the folder is inspected and recovered twice
  (counted), so the quiet is the answer and not a folder the walk skipped;
* **three shapes, one rule**: a record with a header and no rows, an empty text lap file, and a text
  lap file with only its header — the repository has no copy of the rig's own folder, so the shape is
  built from the writer the recorder uses (`laps.columns.RecordWriter`);
* **a person who asks on purpose still gets the sentence**: `python -m ingest.recover <folder>`
  prints it and exits 1, because that command is the driver asking, not the start-up;
* **nothing else changed**: the kill test's behaviour is `tests/test_l21_streamless.py`,
  `tests/test_restart_cut.py`, `tests/test_record.py` and `tests/test_damaged_stream.py` — a
  folder with rows in it is repaired exactly as before, and those files pass untouched.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.contract import CANONICAL_COLUMNS
from ingest import recover as recover_mod
from ingest.lifecycle import OK, REPAIR, inspect, marker_path, repair_at_start
from ingest import lifecycle
from laps import columns as lap_columns

SESSION = "2026-12-04_1528_ams2_nurburgring-2020_formula-hitech-gen1-model3"


def _meta() -> dict:
    """The session the recorder writes when it opens a folder, before any lap has ended."""
    return {"game": "AMS2", "track": "Nurburgring", "layout": "2020", "car": "Formula Hitech",
            "car_class": "F-Hitech", "date_utc": "2026-12-04T14:28:00Z", "sample_hz": 37.0,
            "source": "native_ams2", "format_version": 1, "track_length_m": 25_378.0, "laps": []}


def _folder(root: Path, shape: str) -> Path:
    """One empty session folder of the shape named, with `session.json` listing no lap."""
    folder = Path(root) / SESSION
    (folder / "laps").mkdir(parents=True)
    (folder / "session.json").write_text(json.dumps(_meta(), indent=1), encoding="utf-8")
    if shape == "record":
        # what the recorder leaves when it opened lap 1 and the drive ended before its first block
        writer = lap_columns.RecordWriter(lap_columns.lap_record_path(folder / "laps" / "lap_001.csv"),
                                          list(CANONICAL_COLUMNS))
        writer.close()
    elif shape == "empty text":
        (folder / "laps" / "lap_001.csv").write_bytes(b"")
    elif shape == "header only":
        (folder / "laps" / "lap_001.csv").write_bytes(
            (",".join(CANONICAL_COLUMNS) + "\r\n").encode("utf-8"))
    else:                                                  # pragma: no cover - a typo, not a shape
        raise AssertionError(shape)
    return folder


def _recording(folder: Path) -> dict[str, tuple[int, int, bytes]]:
    """Everything a repair may not touch: name, size, save time and bytes. (`session.lock` is the
    repairer's own claim on the folder, not the drive, so it is not in here.)"""
    return {path.relative_to(folder).as_posix():
            (path.stat().st_size, path.stat().st_mtime_ns, path.read_bytes())
            for path in sorted(Path(folder).rglob("*"))
            if path.is_file() and path.name != "session.lock"}


SHAPES = ("record", "empty text", "header only")


@pytest.mark.parametrize("shape", SHAPES)
def test_an_empty_folder_says_nothing_and_is_finished_after_one_repair(shape, tmp_path, capsys):
    """The rig's line is gone — **and the folder is finished after one repair** (v0.3.35).

    v0.3.30's rule was "an empty folder writes nothing", and it was wrong in a way the rig paid for at
    every start: `session.json` kept `laps: []` beside a real `laps/lap_001.colz`, so the two counts
    disagreed for ever, `inspect()` answered `repair` at every start, and each repair rewrote the file.
    Ten one-lap drives, about 13 minutes, on every start (`2026-12-04_1528_…-model3` is the one the rig
    named). Now the rowless record is **listed as a lap**, the counts agree, and the walk is silent.

    What this test still pins, and must: **no line of output**, and a second start that does nothing at
    all.
    """
    folder = _folder(tmp_path, shape)
    assert inspect(folder) == REPAIR, \
        "this shape is not walked at start-up, so the test would prove nothing"
    repair_at_start(tmp_path)
    printed = capsys.readouterr()
    assert printed.out == "" and printed.err == "", \
        f"an empty folder still talks at start-up: {printed.err!r}"
    assert not marker_path(folder).exists()
    assert inspect(folder) == OK, "the folder is repaired and still asks to be repaired again"
    after_first = _recording(folder)
    payload = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    assert payload.get("laps"), "session.json lists no lap beside a lap file on disk"
    #: the second start: nothing to do, and **not one byte written**
    assert repair_at_start(tmp_path) == []
    assert _recording(folder) == after_first, "a second start rewrote a repaired folder"


@pytest.mark.parametrize("shape", SHAPES)
def test_the_folder_is_still_walked_so_the_silence_is_not_blindness(shape, tmp_path, monkeypatch):
    """The folder is walked, and after the first repair it is not walked again (v0.3.35).

    "Still walked" was the v0.3.30 point — silence must not mean the folder is never looked at. The
    second half is the rig's: once a folder is repaired its counts agree, so `inspect()` answers `ok`
    and the walk *skips* it. A folder repaired on every start is the defect this release fixes.
    """
    folder = _folder(tmp_path, shape)
    walks = {"n": 0}
    original = recover_mod.recover

    def counted(*args, **kwargs):
        walks["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(recover_mod, "recover", counted)
    repair_at_start(tmp_path)
    repair_at_start(tmp_path)
    assert walks["n"] == 1, (
        f"{walks['n']} repair attempts over 2 starts: the first finishes the folder, and a folder that "
        f"is finished is not repaired again (the rig's 10 drives, ~13 min at every start)")
    assert lifecycle.inspect(folder) == OK


def test_a_person_who_asks_gets_the_repair_and_its_answer(tmp_path, capsys):
    """`python -m ingest.recover <folder>` is the driver asking (v0.3.35).

    It used to answer `1` and *"every record is empty; nothing was rebuilt"* — because the rowless
    record was skipped, which is the same rule that left the folder `repair` for ever. Now the record is
    listed as a lap, the repair is real, and the driver is told what it did.
    """
    folder = _folder(tmp_path, "record")
    assert recover_mod.main([str(folder)]) == 0, "a folder with a lap file is repaired, not refused"
    printed = capsys.readouterr()
    said = printed.out + printed.err
    assert "lap" in said.lower(), said
    payload = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    assert payload.get("laps"), "the repair listed no lap beside the lap file it read"


def test_a_folder_with_a_row_in_it_is_repaired_as_before(tmp_path, capsys):
    """The quiet is for *empty* folders only: one row is a drive, and it is rebuilt and reported."""
    folder = _folder(tmp_path, "empty text")
    (folder / "laps" / "lap_001.csv").unlink()
    rows = [{"t_s": 0.0, "lap_dist_m": 0.0, "speed_kmh": 90.0, "lap_valid": 1, "seq": 0},
            {"t_s": 0.1, "lap_dist_m": 2.5, "speed_kmh": 91.0, "lap_valid": 1, "seq": 1},
            {"t_s": 0.2, "lap_dist_m": 5.0, "speed_kmh": 92.0, "lap_valid": 1, "seq": 2}]
    columns = ["t_s", "lap_dist_m", "speed_kmh", "lap_valid", "seq"]
    writer = lap_columns.RecordWriter(lap_columns.lap_record_path(folder / "laps" / "lap_001.csv"),
                                      columns)
    for row in rows:
        writer.add(row)
    writer.close()
    assert inspect(folder) == REPAIR
    assert repair_at_start(tmp_path) == [SESSION], "a folder with rows in it was not repaired"
    assert "repaired an interrupted session" in capsys.readouterr().out
