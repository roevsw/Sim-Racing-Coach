"""G56 — the arm's own counts are on the disk while the drive is going (rig 2026-12-05).

The rig's kill test (§5 of the v0.3.25 check) ended with `recorder_stats` **empty**: the block was
written only in `Recorder.close()`, and a killed process never gets there, so the A/B drive lost
`after_work_laps`, `after_work_runs`, `after_work_deferred_s` and `lap_write_ms` — the four numbers
the release existed to measure. The writer thread now puts the whole block into `session.json` at every
lap it closes, in the same write that names the lap.

What this file pins, with the numbers it can measure here:

1. **before the close**: after one lap's line, `session.json` already carries the arm
   (`after_work`), `after_work_laps`, `lap_write_ms` and `rows`;
2. **after a real kill**: the child is a separate process that records a lap and then `os._exit(9)` —
   no `close()`, no `finalise`, no marker removed. The block is still in `session.json`;
3. **after the repair**: `ingest.recover.recover` keeps the block (`core.session.meta_from_dict`
   carries it), so the repaired folder still says which arm the drive was. `ingest/recover.py` is
   not changed in this release; the test proves no change to it is needed;
4. **`updates_missed`**: the §16 N2 evidence summed — writer updates that became no row at all. It
   is how the next rig drive answers "so check whether any are lost" with a number.

**And the kill that writes no block at all (v0.3.31, rig 2026-12-07).** The rig's kill test was a
**20 s run** and came back with `recorder_stats: {}`. Nothing was lost: the block is written at a lap,
at the after-work's gate and at the reaped worker, and a 20 s run at the pit wall reaches none of the
three. A drive that was killed must still not lose *its account of itself*, so the repair derives what
the lap files can prove (`ingest.recorder.rebuild_stats`) and names what it cannot. The tests below
are that sequence end to end, on a real killed child, and the exactness of the derivation against a
real record-shaped drive.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

from core.contract import Frame, SessionMeta
from core.session import read_json
from ingest import recover
from ingest.recorder import Recorder

TRACK_M = 4_000.0
HZ = 60.0


def _meta(**overrides) -> SessionMeta:
    payload = dict(track="Stats Ring", layout="GP", car="F-HIT", car_class="F-HIT",
                   date_utc="2026-01-01T00:00:00Z", game="AMS2", source="synthetic",
                   sample_hz=HZ, track_length_m=TRACK_M)
    payload.update(overrides)
    return SessionMeta(**payload)


def _frame(t_s: float, distance: float, lap: int) -> Frame:
    return Frame(t_s=t_s, values={"lap_dist_m": distance, "speed_kmh": 250.0, "throttle": 1.0,
                                  "brake": 0.0, "gear": 5, "rpm": 6_000.0, "lap_valid": 1},
                 lap=lap)


def _lap_rows(count: int = 120, start: float = 3_400.0) -> list[Frame]:
    return [_frame(index / HZ, start + index * 5.0, 1) for index in range(count)]


def _wait_for_lap(folder: Path, timeout_s: float = 10.0) -> dict:
    """Wait until `session.json` names a lap, then return the parsed payload."""
    deadline = time.monotonic() + timeout_s
    last: dict = {}
    while time.monotonic() < deadline:
        try:
            last = read_json(folder / "session.json")
        except (OSError, ValueError):
            last = {}
        if last.get("laps"):
            return last
        time.sleep(0.02)
    raise AssertionError(f"no lap reached session.json in {timeout_s} s: {last}")


# ------------------------------------------------------------------------------------------------
# 1. the block is in the file at the line, not at the close
# ------------------------------------------------------------------------------------------------

def test_session_json_carries_the_arm_and_the_counts_before_the_close(tmp_path: Path) -> None:
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker=False)
    try:
        for frame in _lap_rows():
            recorder.add(frame)
        recorder.add(_frame(2.05, 20.0, lap=2))          # the line: lap 1 is closed
        payload = _wait_for_lap(recorder.folder.root)
        stats = payload["recorder_stats"]
        assert stats, "recorder_stats is empty in a session.json written at a lap"
        assert stats["after_work"] == "off", stats          # `worker=False` is the `off` arm
        assert stats["after_work_laps"] == 1, stats
        assert stats["after_work_runs"] == 0, stats
        assert len(stats["lap_write_ms"]) == 1, stats
        assert stats["rows"] > 0, stats
        # ...and the file still has its marker: the drive is live, which is what makes this a kill
        # test rather than a close test
        assert (recorder.folder.root / "session.inprogress").exists()
    finally:
        recorder.close()


def test_the_default_arm_says_deferred_and_zero_runs_before_the_close(tmp_path: Path) -> None:
    """The rig's own arm, and the number it needed: `after_work` `deferred`, `after_work_runs` 0.

    A source that cannot report pit state never releases the worker (G56), so during the drive the
    counts say exactly that: one lap owed, nothing run yet.
    """
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False)
    try:
        for frame in _lap_rows():
            recorder.add(frame)
        recorder.add(_frame(2.05, 20.0, lap=2))
        stats = _wait_for_lap(recorder.folder.root)["recorder_stats"]
        assert stats["after_work"] == "deferred", stats
        assert stats["after_work_laps"] == 1 and stats["after_work_runs"] == 0, stats
        assert stats["after_work_pending"] == 1, stats
        assert stats["after_work_gate"] is None, (
            "a source that cannot report pit state has released nothing: " + repr(stats))
    finally:
        recorder.close()


# ------------------------------------------------------------------------------------------------
# 2. a real kill, in a real process, and the repair that follows it
# ------------------------------------------------------------------------------------------------

#: A recorder that crosses a lap line and then dies without closing — the rig's `taskkill /F /T`.
_KILLED = r"""
import os, sys, time
from pathlib import Path
from core.contract import Frame, SessionMeta
from core.session import read_json
from ingest.recorder import Recorder

base = Path(sys.argv[1])
meta = SessionMeta(track="Stats Ring", layout="GP", car="F-HIT", car_class="F-HIT",
                   date_utc="2026-01-01T00:00:00Z", game="AMS2", source="synthetic",
                   sample_hz=60.0, track_length_m=4000.0)
recorder = Recorder(base, meta, {"channels": {}}, stream=False)

def frame(t_s, distance, lap):
    return Frame(t_s=t_s, values={"lap_dist_m": distance, "speed_kmh": 250.0, "throttle": 1.0,
                                  "brake": 0.0, "gear": 5, "rpm": 6000.0, "lap_valid": 1}, lap=lap)

for index in range(120):
    recorder.add(frame(index / 60.0, 3400.0 + index * 5.0, 1))
recorder.add(frame(2.05, 20.0, 2))
deadline = time.monotonic() + 10.0
while time.monotonic() < deadline:
    try:
        if read_json(recorder.folder.root / "session.json").get("laps"):
            break
    except Exception:
        pass
    time.sleep(0.02)
print(str(recorder.folder.root), flush=True)
os._exit(9)
"""


def _record_and_kill(tmp_path: Path) -> Path:
    root = Path(__file__).resolve().parents[1]
    out = subprocess.run([sys.executable, "-c", _KILLED, str(tmp_path)], cwd=str(root),
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert out.returncode == 9, (out.returncode, out.stdout, out.stderr)
    folder = Path(out.stdout.strip().splitlines()[-1])
    assert folder.is_dir(), out.stdout
    return folder


def test_a_killed_drive_keeps_its_arm_and_its_lap_times(tmp_path: Path) -> None:
    folder = _record_and_kill(tmp_path)
    payload = read_json(folder / "session.json")
    stats = payload["recorder_stats"]
    assert stats, ("the rig's kill test lost this block: no recorder_stats in a session.json that "
                   "was written by the kill")
    assert stats["after_work"] == "deferred", stats
    assert stats["after_work_laps"] == 1, stats
    assert [lap["number"] for lap in payload["laps"]] == [1], payload["laps"]
    assert stats["lap_write_ms"], stats
    assert (folder / "session.inprogress").exists(), "a kill leaves the marker; that is the point"


def test_the_repair_keeps_the_block_and_still_recovers_lap_one(tmp_path: Path) -> None:
    folder = _record_and_kill(tmp_path)
    before = read_json(folder / "session.json")["recorder_stats"]
    result = recover.recover(folder)
    assert not result.get("error"), result
    payload = read_json(folder / "session.json")
    assert "recovered" in payload["warnings"], payload["warnings"]
    assert [lap["number"] for lap in payload["laps"]] == [1], payload["laps"]
    assert payload["recorder_stats"] == before, (
        "the repair dropped the arm's counts: " + repr(payload.get("recorder_stats")))
    assert not (folder / "session.inprogress").exists(), "the repair clears the marker"


# ------------------------------------------------------------------------------------------------
# 3. the row count that says whether the loop lost anything
# ------------------------------------------------------------------------------------------------

def test_updates_missed_sums_the_rows_the_source_published_and_no_row_carried(tmp_path: Path) -> None:
    """§16 N2: `seq_delta - 1 - paused_frames` is what the loop never asked for.

    The rig's own words (2026-12-05): *"the rig's two arms recorded 19,033 rows / 467.9 s and 18,776 /
    466.7 s — about 40.7 and 40.2 a second, so nothing was visibly lost; your report must say what
    the loop guarantees."* This is the number that answers it per drive, instead of a comparison
    against a guessed rate: a paused frame is counted (it was dropped on purpose and `paused_frames`
    says so), and anything else is a lost row.
    """
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker=False)
    try:
        # 10 clean rows: delta 1, nothing paused -> nothing missed
        for index in range(10):
            recorder.add(_frame(index / HZ, 100.0 + index, 1),
                          evidence={"seq": index + 1, "seq_delta": 1, "paused_frames": 0})
        assert recorder.stats()["updates_missed"] == 0
        # one row the source moved on three times for, one of them a pause: 1 lost
        recorder.add(_frame(0.2, 200.0, 1),
                     evidence={"seq": 14, "seq_delta": 3, "paused_frames": 1})
        assert recorder.stats()["updates_missed"] == 1
        # and a source with no counter at all (a replay) says nothing rather than zero
        recorder.add(_frame(0.3, 300.0, 1), evidence=None)
        assert recorder.stats()["updates_missed"] == 1
    finally:
        recorder.close()


# ------------------------------------------------------------------------------------------------
# 4. the kill that writes no block at all, and what the repair can still derive (v0.3.31)
# ------------------------------------------------------------------------------------------------
#
# The rig, 2026-12-07: the kill test was a **20 s run**, both folders came back with every row, and
# `recorder_stats` was `{}`. That is not a loss — it is the shape of a run that never crossed a line:
# the block is written at a lap (`_write_lap`), at the after-work's gate (`_maybe_spawn_worker` ->
# `_write_stats_now`) and at the reaped worker, and a 20 s run at the pit wall reaches none of them.
# `session.json` was written by `update_from_source` with the block still empty, and the repair kept it
# that way. These tests are that run, and the repair that now puts back what the rows can prove.

#: A recorder that stands at the pit wall for 20 s and is killed before any line — the rig's kill
#: test, at the rig's own rate (37.7 Hz, the 2026-12-07 drive's `sample_hz`). It prints its folder and
#: dies with `os._exit(9)`: no `close()`, no `finalise`, no marker removed, and **no `recorder_stats`**.
_KILLED_BEFORE_A_LAP = r"""
import os, sys, time
from pathlib import Path
from core.contract import Frame, SessionMeta
from ingest.recorder import Recorder

base = Path(sys.argv[1])
meta = SessionMeta(track="Pit Wall", layout="GP", car="F-HIT", car_class="F-HIT",
                   date_utc="2026-01-01T00:00:00Z", game="AMS2", source="synthetic",
                   sample_hz=37.7, track_length_m=4000.0)
recorder = Recorder(base, meta, {"channels": {}}, stream=False, worker=False)
for index in range(754):                      # 20 s at 37.7 Hz, the car standing still
    recorder.add(Frame(t_s=index / 37.7,
                       values={"lap_dist_m": 297.6 + index * 0.01, "speed_kmh": 0.0, "throttle": 0.0,
                               "brake": 0.0, "gear": 1, "rpm": 900.0, "lap_valid": 1},
                       lap=1),
                 evidence={"seq": 2 * index + 4, "seq_delta": 1, "paused_frames": 0})
time.sleep(1.5)                               # the block being filled goes to the disk when the
print(str(recorder.folder.root), flush=True)  # frames stop (BLOCK_IDLE_FLUSH_S), as in a real kill
os._exit(9)
"""


def _kill_before_a_lap(tmp_path: Path) -> Path:
    root = Path(__file__).resolve().parents[1]
    out = subprocess.run([sys.executable, "-c", _KILLED_BEFORE_A_LAP, str(tmp_path)], cwd=str(root),
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert out.returncode == 9, (out.returncode, out.stdout, out.stderr)
    folder = Path(out.stdout.strip().splitlines()[-1])
    assert folder.is_dir(), out.stdout
    return folder


def test_a_kill_before_the_first_line_leaves_the_block_empty(tmp_path: Path) -> None:
    """The rig's own answer, measured: **the stats were never written** — they were not lost.

    This is the "say which" of the release: the block is `{}` before the repair, and it is `{}` because
    no lap, no gate and no worker ran, not because a repair dropped it. Pinning it here means the next
    rig report can be read against the same sequence.
    """
    folder = _kill_before_a_lap(tmp_path)
    payload = read_json(folder / "session.json")
    assert payload["recorder_stats"] == {}, payload["recorder_stats"]
    assert not payload.get("laps"), payload["laps"]
    # ...and the rows really are there: this is a drive with a body and no account of itself
    from laps import columns as lap_columns

    assert lap_columns.record_state(lap_columns.lap_record_path(
        lap_columns.lap_files(folder)[0])).get("rows"), "the kill lost the rows as well"


def test_the_repair_derives_what_the_lap_files_can_still_prove(tmp_path: Path) -> None:
    """After `repair_at_start`: the rows, the bytes, the holes and the misses are back.

    Every number is compared with the **drive's own rows**, not with a constant: `rows` must equal the
    rows the record holds, `record_bytes` its own size, `updates_missed` zero for a run whose evidence
    says nothing was missed, and the keys a repair cannot know must be *named* rather than left to
    look like a zero (`rebuilt_unknown`).
    """
    from ingest.lifecycle import repair_at_start
    from ingest.recorder import NOT_DERIVABLE_STATS
    from laps import columns as lap_columns

    folder = _kill_before_a_lap(tmp_path)
    repaired = repair_at_start(tmp_path)
    assert repaired == [folder.name], repaired
    stats = read_json(folder / "session.json")["recorder_stats"]
    assert stats, "the repair left the rig's empty block as it found it"
    paths = lap_columns.lap_files(folder)
    on_disk = sum(int(lap_columns.record_state(lap_columns.lap_record_path(path)).get("rows") or 0)
                  for path in paths)
    assert on_disk > 0
    assert stats["rows"] == on_disk, (stats["rows"], on_disk)
    assert stats["record_bytes"] == sum(path.stat().st_size for path in paths), stats["record_bytes"]
    assert stats["updates_missed"] == 0, stats          # every frame's evidence said delta 1
    assert stats["updates_missed_split"] == {"after_pause": 0, "seam": 0, "hole": 0, "frame": 0}
    assert stats["row_hz"] > 30.0, stats                 # 37.7 Hz recorded, a little over the window
    assert stats["rebuilt"] is True
    assert set(stats["rebuilt_keys"]) <= set(stats)
    # what a repair may not invent, it names: the arm, the write times, the queue's marks
    assert stats["rebuilt_unknown"] == list(NOT_DERIVABLE_STATS), stats["rebuilt_unknown"]
    assert "after_work" in stats["rebuilt_unknown"]
    assert "after_work" not in stats, "a repair must not claim which arm the drive was"
    assert not (folder / "session.inprogress").exists()


def test_a_repaired_stream_drive_is_derived_from_its_lap_files(tmp_path: Path) -> None:
    """The old shape too: `stream=True` writes `laps/lap_NNN.csv`, and a rebuild reads the text.

    A drive recorded before G55 has no records, so the fallback path is the CSV reader. It is worth a
    test of its own because the fallback is the one that runs on the driver's oldest folders.
    """
    from ingest.recorder import rebuild_stats

    recorder = Recorder(tmp_path, _meta(source="synthetic"), {"channels": {}},
                        stream=True, worker=False)
    try:
        for index in range(120):
            recorder.add(_frame(index / HZ, 100.0 + index * 5.0, 1),
                         evidence={"seq": 2 * index + 2, "seq_delta": 1, "paused_frames": 0})
        recorder.add(_frame(2.05, 700.0, 2),
                     evidence={"seq": 2, "seq_delta": 1, "paused_frames": 0})
    finally:
        recorder.close()
    folder = recorder.folder.root
    built = rebuild_stats(folder, {})
    assert built, "a stream drive's lap files were not read"
    # the rows are the rows *on disk*, so the count comes from the lap files and not from the frames
    # this test handed over: a one-row last lap is a lap `classify` may type away, and a rebuild may
    # only claim what a reader can see
    from core.csvio import read_csv
    from laps import columns as lap_columns

    on_disk = 0
    for path in lap_columns.lap_files(folder):
        _columns, rows = read_csv(path if path.suffix == ".csv" else path.with_suffix(".csv"))
        on_disk += len(rows)
    assert built["rows"] == on_disk, (built["rows"], on_disk)
    assert built["rows"] >= 120, built["rows"]
    assert built["updates_missed"] == 0, built["updates_missed"]
    assert built["row_hz"] > 50.0, built


def test_the_rebuild_reproduces_a_real_records_own_numbers(tmp_path: Path) -> None:
    """A drive that *did* write its block is the calibration: the derivation must agree with it.

    The 2026-12-06 19:04 record drive in the repository carries `recorder_stats` written by the
    recorder itself (`rows` 4,891 and `updates_missed` 43, whose largest single row is 15). Deriving
    the same numbers from its lap files and comparing them with the block on disk is the only proof
    that a rebuild of a kill is arithmetic rather than a guess — and it is compared with **the drive's
    own block**, never with a constant, so a pool that gains a drive changes nothing here.
    """
    from ingest.recorder import rebuild_stats

    folder = Path(".scratch/v0329/out/2026-12-06_1904_ams2_test-ring_f-hit")
    if not folder.is_dir():
        pytest.skip("the 2026-12-06 19:04 record drive is not in this checkout")
    recorded = read_json(folder / "session.json").get("recorder_stats") or {}
    if not recorded.get("rows"):
        pytest.skip("this copy of the drive has no recorder_stats to compare against")
    built = rebuild_stats(folder, {})
    assert built, "the rebuild read nothing from a record-shaped drive"
    assert built["rows"] == recorded["rows"], (built["rows"], recorded["rows"])
    assert built["updates_missed"] == recorded["updates_missed"], (
        built["updates_missed"], recorded["updates_missed"])
    assert built["updates_missed_largest"] <= recorded["updates_missed"], built


def test_every_key_of_the_block_is_classified_derivable_or_not(tmp_path: Path) -> None:
    """`DERIVABLE_STATS` + `NOT_DERIVABLE_STATS` must cover `Recorder.stats()` exactly.

    The two lists are what a repair promises and what it declines; a key added to `stats()` and not
    to either would be silently unrebuildable and look like a zero after a kill, which is the fault
    this release is fixing. Cheap: one recorder, one row, no drive.
    """
    from ingest.recorder import DERIVABLE_STATS, NOT_DERIVABLE_STATS, REBUILD_ONLY_STATS

    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker=False)
    try:
        recorder.add(_frame(0.0, 10.0, 1), evidence={"seq": 2, "seq_delta": 1, "paused_frames": 0})
        keys = set(recorder.stats())
    finally:
        recorder.close()
    classified = set(DERIVABLE_STATS) | set(NOT_DERIVABLE_STATS)
    assert not (set(DERIVABLE_STATS) & set(NOT_DERIVABLE_STATS))
    assert not (set(REBUILD_ONLY_STATS) & classified)
    assert keys == classified, (sorted(keys - classified), sorted(classified - keys))


def test_a_block_the_kill_wrote_is_never_overwritten_by_a_rebuild(tmp_path: Path) -> None:
    """A drive killed *after* a lap keeps the numbers it wrote — the arm included (G56's guarantee).

    `rebuild_stats` fills only keys the block does not already carry. Without that rule a repair
    would replace `after_work: deferred` with the derivation's silence, which is exactly the fault
    the v0.3.28 kill test was about.
    """
    from ingest.recorder import DERIVABLE_STATS, REBUILD_ONLY_STATS, rebuild_stats

    folder = _record_and_kill(tmp_path)
    before = read_json(folder / "session.json")["recorder_stats"]
    assert before.get("after_work") == "deferred", before
    filled = rebuild_stats(folder, before)
    added = {key for key in set(filled) - set(before) if not str(key).startswith("rebuilt")}
    assert added <= set(REBUILD_ONLY_STATS), (
        "the rebuild replaced numbers the kill had written: " + repr(sorted(added)))
    #: **Two kinds of key, since v0.3.32 (the rig's §6c).** A number the repair can derive from the
    #: disk is the disk's (`rows`, the gaps, the misses — `DERIVABLE_STATS`); every *other* key the kill
    #: wrote is kept exactly, which is what this test was always about, and where the two disagree the
    #: killed writer's value is kept under `rebuilt_live` rather than silently winning. The rig found
    #: the old rule producing one block with `rows` 77,667 beside `rebuilt_from` 78,670 on disk.
    for key, value in before.items():
        if key in DERIVABLE_STATS:
            assert filled.get("rebuilt_live", {}).get(key, value) == value, (key, filled.get(key), value)
        else:
            assert filled[key] == value, (key, filled[key], value)


# ------------------------------------------------------------------------------------------------
# 5. where the missed updates came from (v0.3.31)
# ------------------------------------------------------------------------------------------------

def test_the_split_says_which_shape_each_missed_update_was(tmp_path: Path) -> None:
    """One miss of each of the four shapes, filed where the row that carries it can prove it.

    The rig's quiet drive reported `updates_missed` 209 against 6 and 11, with **no hole over 100 ms
    while the car moved** — a total that cannot separate a paused game whose counter kept advancing, a
    lap line, and a source that skips an update of its own. The four buckets in
    `updates_missed_split` are that separation, and this test drives one of each through `Recorder.add`
    exactly as the service hands them over:

    * a **hole**: 150 ms between two rows, the counter advanced by 6, nothing paused -> 5;
    * a **pause**: `paused_frames` 2 with delta 4 -> 1 (the pause the fold could not account for);
    * a **frame**: the row arrived on time and delta was 2 -> 1;
    * a **seam**: the row that opens lap 2 misses 3.
    """
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker=False)
    try:
        for index in range(3):
            recorder.add(_frame(index / HZ, 100.0 + index * 5.0, 1),
                         evidence={"seq": 2 * index + 2, "seq_delta": 1, "paused_frames": 0})
        time.sleep(0.15)                                    # a hole the producer clock sees
        recorder.add(_frame(0.2, 300.0, 1),
                     evidence={"seq": 14, "seq_delta": 6, "paused_frames": 0})
        assert recorder.stats()["updates_missed_split"]["hole"] == 5
        recorder.add(_frame(0.25, 400.0, 1),
                     evidence={"seq": 24, "seq_delta": 4, "paused_frames": 2})
        assert recorder.stats()["updates_missed_split"]["after_pause"] == 1
        recorder.add(_frame(0.3, 500.0, 1),
                     evidence={"seq": 28, "seq_delta": 2, "paused_frames": 0})
        assert recorder.stats()["updates_missed_split"]["frame"] == 1
        recorder.add(_frame(0.35, 600.0, 1),
                     evidence={"seq": 30, "seq_delta": 1, "paused_frames": 0})
        # ...and the line: the row after the crossing opens lap 2 and carries the miss
        recorder.add(_frame(0.4, 20.0, 2),
                     evidence={"seq": 40, "seq_delta": 5, "paused_frames": 1})
        stats = recorder.stats()
        assert stats["updates_missed_split"] == {"after_pause": 1, "seam": 3, "hole": 5, "frame": 1}, \
            stats["updates_missed_split"]
        assert stats["updates_missed"] == 10, stats
        assert sum(stats["updates_missed_split"].values()) == stats["updates_missed"]
        assert stats["updates_missed_largest"] == 5, stats
        assert stats["updates_missed_per_1000_rows"] == round(1000.0 * 10 / stats["rows"], 2), stats
    finally:
        recorder.close()


def test_an_older_block_gains_only_the_numbers_it_lacks(tmp_path: Path) -> None:
    """A block written by an older build keeps every number it has and gains the rest.

    `restore_stats` exists for an *empty* block, but the same rule is what makes it safe on a folder
    from an older build: before `updates_missed` existed a block simply did not carry it, and a repair
    that filled the gap would be right — while a repair that replaced `rows` or `after_work` would be
    the v0.3.28 fault again. This test writes a four-key block by hand, repairs, and asserts that
    every one of the four survived untouched and that the missing ones arrived.
    """
    from ingest import lifecycle
    from ingest.recorder import rebuild_stats

    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker=False)
    try:
        for index in range(80):
            recorder.add(_frame(index / HZ, 100.0 + index * 5.0, 1),
                         evidence={"seq": 2 * index + 2, "seq_delta": 1, "paused_frames": 0})
    finally:
        recorder.close()
    folder = recorder.folder.root
    path = folder / "session.json"
    payload = read_json(path)
    older = {"rows": 999, "after_work": "off", "after_work_laps": 0, "lap_write_ms": [1.0]}
    payload["recorder_stats"] = dict(older)
    path.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    assert not (folder / "session.inprogress").exists(), "a closed recording leaves no marker"
    from laps.columns import lap_files, rows_for as lap_rows_for

    sums_on_disk = sum(len(lap_rows_for(path)[1]) for path in lap_files(folder))
    filled = lifecycle.restore_stats(folder)
    assert filled, "a four-key block gained nothing from a drive with rows"
    stats = read_json(path)["recorder_stats"]
    #: **The rule changed at v0.3.32, at the rig's request.** The rig's kill test found one block
    #: carrying two moments: `rows` 77,667 from the live writer at 02:47:33 beside `rebuilt_from`
    #: 78,670 on disk, and the keys listed in `rebuilt_unknown` present after all. So a number the
    #: repair *can* derive from the disk is the disk's — `rows` here — and the killed writer's value
    #: is kept under `rebuilt_live`, where it says which moment it is; a key the disk cannot derive
    #: (`after_work`, `lap_write_ms`) is still kept exactly as the live block wrote it.
    assert stats["rows"] == sums_on_disk, (stats["rows"], sums_on_disk)
    assert stats["rebuilt_live"]["rows"] == older["rows"], stats.get("rebuilt_live")
    for key in ("after_work", "after_work_laps", "lap_write_ms"):
        assert stats[key] == older[key], (key, stats[key], older[key])
    assert "row(s) on disk" in stats["rebuilt_from"], stats["rebuilt_from"]
    assert "the disk's own count" in stats["rebuilt_moments"], stats.get("rebuilt_moments")
    assert "updates_missed" in stats and stats["rebuilt"] is True
    assert "rows" in filled, "the repair left the disk's own row count out of the block"


def test_the_repair_records_when_the_killed_writer_last_wrote(tmp_path: Path) -> None:
    """The rig's B6 gap: `rebuilt_live` said "the process's own value" with no moment attached.

    The rig's kill test (2026-12-08) found every other promise of the repair kept and one gap: *"the file
    time of the old `session.json`, 18:19:09, is the only record of that moment, and the repair overwrote
    it."* `rebuild_stats` has taken `live_at` since v0.3.32; `restore_stats` never passed it, so
    `rebuilt_live_at` was `null` in the rig's own file. It is now read from the file's mtime **before** the
    repaired block is written, and this pins it against a stamp the test chose rather than the clock.
    """
    from ingest import lifecycle

    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker=False)
    try:
        for index in range(40):
            recorder.add(_frame(index / HZ, 100.0 + index * 5.0, 1),
                         evidence={"seq": 2 * index + 2, "seq_delta": 1, "paused_frames": 0})
    finally:
        recorder.close()
    folder = recorder.folder.root
    path = folder / "session.json"
    payload = read_json(path)
    payload["recorder_stats"] = {"rows": 999}       # a live value the disk will disagree with
    path.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    written = 1_796_700_000.0                        # a fixed moment, not "now"
    os.utime(path, (written, written))
    assert lifecycle.restore_stats(folder), "the repair filled nothing, so there is no moment to check"
    stats = read_json(path)["recorder_stats"]
    assert stats.get("rebuilt_live_at"), stats.get("rebuilt_live_at")
    assert stats["rebuilt_live_at"].endswith("Z"), stats["rebuilt_live_at"]
    assert datetime.fromisoformat(stats["rebuilt_live_at"].replace("Z", "+00:00")).timestamp() == written
    assert f"at {stats['rebuilt_live_at']}" in stats["rebuilt_moments"], stats["rebuilt_moments"]


def test_the_live_file_carries_the_drive_s_own_counters_between_two_lines(tmp_path: Path,
                                                                        monkeypatch) -> None:
    """The rig's §7: the live `session.json` must not be a lap behind.

    Killed mid-lap 2, the native window's `session.json` had last been written **31 s before the kill**
    and its `recorder_stats` carried no `rows` at all. Nothing was by design there: the block had three
    writers (the lap close, the after-work's gate, the reaped worker) and a Nordschleife lap is
    minutes, so between two lines the file said nothing about the rows it had already taken. The
    repair derived them — but a kill may not lose what the file could have carried.

    `Recorder._write_live_stats` (the writer thread, never the frame path) now refreshes the block once
    per `LIVE_STATS_MIN_S` while rows are reaching written blocks, and **not at all** while the car is
    not moving. The interval is monkeypatched small — one fifth of a second of a run is the same rule
    as fifteen seconds of a drive, and waiting fifteen here would measure the clock, not the rule.
    """
    from ingest.recorder import Recorder

    monkeypatch.setattr("ingest.recorder.LIVE_STATS_MIN_S", 0.2)
    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker=False)
    path = recorder.folder.root / "session.json"
    try:
        for index in range(400):                      # 10 s at 40 Hz, fed over about a second
            recorder.add(_frame(index / 40.0, 100.0 + index * 5.0, 1),
                         evidence={"seq": 2 * index + 2, "seq_delta": 1, "paused_frames": 0})
            time.sleep(0.002)
        live = read_json(path)["recorder_stats"]
        assert live.get("rows"), f"the live file carried no rows mid-drive: {sorted(live)[:8]}"
        assert live["live_stats_writes"] >= 1, live.get("live_stats_writes")
        assert live["live_stats_every_s"] == 0.2, live.get("live_stats_every_s")
        #: the block still in the writer's hand reaches the disk on `BLOCK_IDLE_FLUSH_S`, and the
        #: refresh that follows it is the last one: settle first, then count
        #: `BLOCK_IDLE_FLUSH_S` is 1.0 s, so the tail block lands about a second after the last row
        #: and its own refresh follows within one interval: three seconds settles both
        time.sleep(3.0)
        written = read_json(path)["recorder_stats"]["live_stats_writes"]
        # ...and a car that is not moving writes nothing: three intervals of silence, no new write
        time.sleep(0.7)
        assert read_json(path)["recorder_stats"]["live_stats_writes"] == written, \
            "a paused recording kept rewriting its session.json"
    finally:
        recorder.close()
    final = read_json(path)["recorder_stats"]
    assert final["rows"] == 400, final["rows"]
    assert final.get("live_stats_writes", 0) >= 1


def test_the_repair_names_the_writers_moment_before_its_own_write(tmp_path: Path) -> None:
    """RIG-STEPS step 7 and the rig's §7: **`rebuilt_live_at` is the killed writer's last write.**

    The rig read 22:58:17.866Z off the copy it took at the kill and found **22:59:03.968Z** — nine
    seconds *after* the restart — in the block. The cause was an ordering, not the clock:
    `repair_at_start` called `ingest.recover.recover`, which rewrites `session.json` from the rows, and
    only then called `restore_stats`, which read the file's mtime — i.e. the repair read its own
    write. v0.3.34 takes the moment first (`ingest.lifecycle.live_written_at`, under the claim and
    before `recover`) and hands it in.

    The test stamps a moment it chose, runs the **real** `repair_at_start`, and checks three things:
    the block carries that stamp to the millisecond, the sentence names `rebuilt_live_at` and says
    whose write it is, and the repair really did rewrite the file afterwards (so the value cannot have
    come from the file as it is now).
    """
    from datetime import datetime, timezone

    from ingest import lifecycle

    folder = _kill_before_a_lap(tmp_path)
    path = folder / "session.json"
    written = 1_796_700_000.0                      # 2026-12-08T03:20:00Z: a moment, not "now"
    os.utime(path, (written, written))
    stamp, seconds = lifecycle.live_written_at(folder)
    assert seconds == written, (stamp, seconds)
    assert stamp == datetime.fromtimestamp(written, timezone.utc) \
        .isoformat(timespec="milliseconds").replace("+00:00", "Z")
    assert lifecycle.repair_at_start(tmp_path), "the repair touched nothing, so there is nothing to read"
    stats = read_json(path)["recorder_stats"]
    assert stats.get("rebuilt_live_at") == stamp, (stats.get("rebuilt_live_at"), stamp)
    assert f"`rebuilt_live_at` is that process's last write of `session.json` — at {stamp}" \
        in stats["rebuilt_moments"], stats["rebuilt_moments"]
    after = path.stat().st_mtime
    assert after > written + 1.0, \
        "the repair did not rewrite the file, so a late read of its mtime could still pass this test"


def test_the_repair_says_on_the_console_what_it_rebuilt(tmp_path: Path, capsys) -> None:
    """The rig reads the console at start-up: the rebuilt line has to be there, with the count."""
    from ingest.lifecycle import repair_at_start

    _kill_before_a_lap(tmp_path)
    capsys.readouterr()
    repair_at_start(tmp_path)
    printed = capsys.readouterr().out
    assert "rebuilt" in printed and "recording number(s)" in printed, printed
    assert "from its lap files" in printed, printed


def test_a_rebuilt_split_files_a_crossing_miss_under_seam(tmp_path: Path) -> None:
    """A repair **can** tell a crossing: the first row of a lap file is the row the crossing wrote.

    `Recorder.add` hands the closing lap's rows over and appends the boundary row to the next lap, so
    lap N's first row is lap N's crossing row — the same row the live split calls `seam`. Without that
    rule a repair would file every crossing's miss under `frame` and make a lap line look like a
    scheduling problem, which is the answer the rig's 209 needs to be able to rule out.
    """
    from ingest.recorder import rebuild_stats

    recorder = Recorder(tmp_path, _meta(), {"channels": {}}, stream=False, worker=False)
    try:
        for index in range(120):
            recorder.add(_frame(index / HZ, 3_400.0 + index * 5.0, 1),
                         evidence={"seq": 2 * index + 2, "seq_delta": 1, "paused_frames": 0})
        # the crossing row: it opens lap 2, and the counter moved on three times for it
        recorder.add(_frame(2.05, 20.0, 2),
                     evidence={"seq": 250, "seq_delta": 4, "paused_frames": 0})
        recorder.add(_frame(2.10, 30.0, 2),
                     evidence={"seq": 252, "seq_delta": 1, "paused_frames": 0})
    finally:
        recorder.close()
    built = rebuild_stats(recorder.folder.root, {})
    assert built["updates_missed"] == 3, built
    assert built["updates_missed_split"] == {"after_pause": 0, "seam": 3, "hole": 0, "frame": 0}, \
        built["updates_missed_split"]
