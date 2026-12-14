"""A2 — a lap's verdict is stored when it is worked out once, and a page reads it.

The rig's specification (§3 D) and the release's A2: *the answer is made when the lap is saved, and a page
never makes it*. What is tested here, in the order the rule is written:

1. a read that works a drive's verdicts out **stores** them, in the drive's own container
   (`laps.facts.write_verdicts` → kinds `FACTS` and `VERDICT` in one `facts.scb`);
2. a second read returns **the same answer with the stream and the lap files made unreadable** — if
   anything still parsed a row, the test would fail with the reader's own exception;
3. a function under test that does not change a lap's bytes does not expire it, and **one that
   does** (`session.json` rewritten, a lap file rewritten) does: a stored verdict is never served for
   a drive that has moved on;
4. a stored record of another **verdict rule generation** is not this build's answer
   (`laps.facts.VERDICT_VERSION`, the number `tests/test_facts_version.py` guards).

The fixture is the worked example `tests/test_laps_read.py` builds — a crash, a stop and a restart —
because a verdict is more than a boolean there.
"""

from __future__ import annotations

import json
import os

import pytest
from test_laps_read import folder, crash_then_restart_laps

from laps import facts, read as laps_read


@pytest.fixture()
def store(tmp_path, monkeypatch):
    """The facts store pointed at this test's own folder — never the app folder's cache."""
    facts.set_directory(tmp_path / "facts")
    yield tmp_path / "facts"
    facts.set_directory(None)


def _folder(tmp_path):
    return folder(tmp_path / "drive", crash_then_restart_laps(), raw_laps=2)


def _shape(result):
    return ([(v.number, v.type, v.valid, v.reason, v.readable, v.label) for v in result.verdicts],
            dict(result.spans), dict(result.source), dict(result.recorded), list(result.notes),
            result.track_length_m)


def _seal(root, monkeypatch):
    """Make every row source unreadable: the stored answer is the only way through."""

    def refuse(*args, **kwargs):
        raise AssertionError("a stored verdict must be read, not worked out")

    monkeypatch.setattr(laps_read, "_read_stream", refuse)
    monkeypatch.setattr(laps_read, "_lean_lap", refuse)
    monkeypatch.setattr(laps_read, "_file_laps", refuse)


def test_the_verdict_is_stored_and_the_second_read_parses_no_row(tmp_path, store, monkeypatch):
    root = _folder(tmp_path)
    fresh = laps_read.classify_folder(root, lean=True, use_cache=False)
    assert fresh.verdicts, "the fixture must classify something"

    container = facts.container_path(root / "laps" / "lap_001.csv", root)
    assert container.is_file(), "a drive that was read once must have a container"
    stored = facts.read_verdicts(root)
    assert sorted(stored) == [0, 1, 2], f"one record a lap plus the assembly, got {sorted(stored)}"

    # every row source refuses: only the store can answer now
    monkeypatch.setattr(laps_read, "_CACHE", {})
    monkeypatch.setattr(laps_read, "_LEAN_CACHE", {})
    _seal(root, monkeypatch)
    again = laps_read.classify_folder(root, lean=True, use_cache=False)
    assert _shape(again) == _shape(fresh)


def test_the_page_path_asks_the_store_and_never_classifies(tmp_path, store, monkeypatch):
    """`core.session._reader_claims` is History's one way in: it must not compute anything."""
    from core import session as session_mod

    root = _folder(tmp_path)
    first = laps_read.classify_folder(root, lean=True, use_cache=False)
    assert laps_read.stored_verdicts(root) is not None

    _seal(root, monkeypatch)

    def refuse(*args, **kwargs):
        raise AssertionError("History must not call classify_folder when a verdict is stored")

    monkeypatch.setattr(laps_read, "classify_folder", refuse)
    verdicts, spans, length, source, result = session_mod._reader_claims(root, 20_000.0)
    assert source == "reader"
    assert verdicts, "the stored verdicts must reach History"
    assert spans == dict(first.spans)


def test_a_rewritten_lap_file_is_not_answered_by_the_old_verdict(tmp_path, store):
    root = _folder(tmp_path)
    laps_read.classify_folder(root, lean=True, use_cache=False)
    assert laps_read.stored_verdicts(root) is not None

    lap = root / "laps" / "lap_002.csv"
    with lap.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write("\n")
    os.utime(lap, None)                      # the fingerprint is size + mtime, `_folder_key`'s rule
    assert laps_read.stored_verdicts(root) is None, "a lap that changed is not answered by a record"


def test_a_rewritten_session_json_is_not_answered_by_the_old_verdict(tmp_path, store):
    root = _folder(tmp_path)
    laps_read.classify_folder(root, lean=True, use_cache=False)
    assert laps_read.stored_verdicts(root) is not None

    path = root / "session.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["track_length_m"] = 20_100.0
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    assert laps_read.stored_verdicts(root) is None, "a renumbered or re-described drive is a miss"


def test_a_verdict_of_another_rule_generation_is_not_read(tmp_path, store, monkeypatch):
    root = _folder(tmp_path)
    laps_read.classify_folder(root, lean=True, use_cache=False)
    assert laps_read.stored_verdicts(root) is not None

    monkeypatch.setattr(facts, "VERDICT_VERSION", facts.VERDICT_VERSION + 1)
    assert laps_read.stored_verdicts(root) is None, (
        "a record of another verdict rule generation is not this build's answer — bump "
        "laps.facts.VERDICT_VERSION when what the reader says about a lap changes")


def test_a_dropped_drive_record_does_not_take_the_lap_s_verdict_with_it(tmp_path, store) -> None:
    """The 64-record cap unlinks a drive's `_drive.json` — never the container the verdicts are in.

    The release that follows this one removes that cap (`laps.facts.DRIVE_RECORDS`, the lead item: the
    rig's warm-up dropped 29 of 93 drive records on every start and called the dropped drives
    unfinished for ever). A store that lived **in** the drive record would lose those 29 answers with
    it, so the two changes may land in either order only if the record and the answer are two files:
    the cap unlinks `drive_path()`, and the verdicts are records inside `container_path()`, in the
    same folder. Measured on a 111-drive pool before this test was written: the cap kept 64 records,
    dropped 47, all 111 containers still answered, and History still read no folder (`capcheck.py`).
    """
    root = _folder(tmp_path)
    laps_read.classify_folder(root, lean=True, use_cache=False)
    assert laps_read.stored_verdicts(root) is not None
    container = facts.container_path(root / "laps" / "lap_001.csv", root)
    before = (container.stat().st_size, container.stat().st_mtime_ns)

    facts.forget_drive(root)                 # what the cap does to a drive, spelled the documented way
    trim = getattr(facts, "_trim_drives", None)
    if trim is not None:
        trim()                               # ...and the function itself, on whatever this store holds
    assert not facts.drive_path(root).exists()
    assert laps_read.stored_verdicts(root) is not None, \
        "the drive's record took its laps' verdicts with it"
    assert (container.stat().st_size, container.stat().st_mtime_ns) == before, \
        "reading after the record was dropped rewrote the container"


def test_a_deleted_lap_leaves_no_verdict_behind(tmp_path, store) -> None:
    """`prune` keeps the assembly and drops the answer for a lap the driver deleted.

    A lap's facts already go (`prune` keeps only the laps on disk, and that rule is older than this
    store); a lap's **verdict** is the same kind of answer about the same lap, so it goes the same
    way and the container is not one record longer for every lap the drive ever had.
    """
    root = _folder(tmp_path)
    laps_read.classify_folder(root, lean=True, use_cache=False)
    assert sorted(facts.read_verdicts(root)) == [0, 1, 2]

    (root / "laps" / "lap_002.csv").unlink()
    facts.prune(root)
    assert sorted(facts.read_verdicts(root)) == [0, 1], "the deleted lap's verdict is still stored"
    assert laps_read.stored_verdicts(root) is None, (
        "a drive with a lap gone must not be answered by the record that still names it")


def test_a_report_read_does_not_expire_the_stored_verdict(tmp_path, store) -> None:
    """The full read — the Report's — neither stores nor takes the lean answer away.

    Measured before this test was written (`report_shuffle.py`, the 37-drive pool): with a full read
    also storing, one Report visit took the answered drive's assembly from `lean: True` to
    `lean: False`, `stored_verdicts(drive)` went from an answer to `None`, and History's row for that
    drive fell back to `session.json`'s claims with `updating` until the sweep read it again. The two
    reads carry a different number of channels, so this is not a rule that can be relaxed by storing
    both: the store is the read a page makes over **every** folder (`/history`, `/api/sessions`), and
    the Report's one drive keeps the read it always had.
    """
    root = _folder(tmp_path)
    laps_read.classify_folder(root, lean=True, use_cache=False)
    before = facts.read_verdicts(root)
    assert laps_read.stored_verdicts(root) is not None

    full = laps_read.classify_folder(root, lean=False, use_cache=False)
    assert full.verdicts, "the full read must still answer"
    assert facts.read_verdicts(root) == before, "the full read rewrote the lean answer"
    assert laps_read.stored_verdicts(root) is not None, \
        "the Report's read took History's answer away"
