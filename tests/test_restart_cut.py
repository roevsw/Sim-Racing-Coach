"""F3 — a session restart is cut, and the live recorder, `recover` and the reader agree.

The driver's decision (2026-11-29): *the time before a restart never counts in the following
out-lap*. `laps/split.py` cuts there, so a folder recorded before that cut holds fewer laps in its
`session.json` than its own `raw.csv.gz` holds segments — the 11:34 drive is 4 recorded laps and 5
segments, the 16:03 drive 13 recorded laps and 14 segments (its recorded lap 7 is the Kallenhard
crash plus the warm-up that followed it).

Every test here is about *agreement*: the three ways into a session — recording it live, rebuilding
it with `ingest.recover`, and reading a finished folder with `laps.read` — must land on the same
laps, the same times and the same reasons. And the cut may never invent a lap or lose a row.
"""

from __future__ import annotations

import csv
import gzip
import json
import pathlib
import shutil
from pathlib import Path

import pytest
from real_drives import drive, needs, needs_stream, require_stream

from core import csvio
from core.contract import CANONICAL_COLUMNS, Frame, SessionMeta
from core.csvio import read_raw, read_raw_stream
from core.session import read_json
from laps import read as laps_read
from laps.split import MIN_LAP_S, CrossingRule, split_laps

REPO = Path(__file__).resolve().parents[1]
CLEAN = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
CRASH = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")

needs_real = needs(CLEAN, "the 2026-11-29 11:34 recording")
#: A restart between two laps, and the segment a restart cuts, are only in the unlatched stream.
#: Rig check 2026-12-05 §10: the driver's converted drives have none, and that is a skip.
needs_stream_real = needs_stream(CLEAN, "the 2026-11-29 11:34 recording")

#: What the driver's own screen showed, and what the F3 acceptance names.
CLEAN_SEGMENTS = [2.638, 493.226, 494.573, 482.200, 25.329]


def _rows(folder: Path) -> list[dict]:
    """The drive's unlatched rows, or a skip naming the drive and its shape when it has no stream."""
    return read_raw(require_stream(folder, "this recording"), strict=False)[1]


def _reads_of(target: Path, action):
    """How many times `target` was read from disk by `action`, and what it returned.

    One `Path.read_bytes` of a `raw.csv.gz` is one full parse of it (`core.csvio`), so this is the
    number of parses: the same counter `tests/test_report_memory.py` uses, kept here because the
    claim below is about one file being parsed once rather than twice.
    """
    seen = {"count": 0}
    original = pathlib.Path.read_bytes

    def counting(self):
        if Path(self) == target:
            seen["count"] += 1
        return original(self)

    pathlib.Path.read_bytes = counting
    try:
        result = action()
    finally:
        pathlib.Path.read_bytes = original
    return seen["count"], result


# ------------------------------------------------------------------------------------------------
# 1. the 11:34 drive: 5 segments, the fragment is a lap of its own
# ------------------------------------------------------------------------------------------------
@needs_real
def test_the_1134_drive_reads_as_five_segments() -> None:
    """2.638 s of a session that then died, then the 493.226 s warm-up out-lap, then the three laps.

    The specification names the fragment as 2.61 s; that is `t_s` of the second-to-last row before the reset
    (2.6016 s). A segment ends on the last row before the first row of the next one, so this reader
    gives 2.638 s — 0.03 s, one sample at 43.68 Hz, and it is the boundary the live recorder cuts at.
    """
    boundaries = split_laps(_rows(CLEAN), 0.0)
    assert [round(b.time_s, 3) for b in boundaries] == CLEAN_SEGMENTS
    # `§6`'s type vocabulary is the *classifier's* answer, not the splitter's: `/split.py` labels a
    # boundary from the rows alone and knows nothing about restarts, so the warm-up out-lap is typed
    # by `classify_lap` (`after_restart`), which the next test pins.
    assert [b.start_idx for b in boundaries] == [0, 83, 19949, 40091, 59708]


@needs_real
@needs_stream_real
def test_the_1134_folder_is_read_from_its_stream_not_from_its_stale_lap_files() -> None:
    """`session.json` declares 4 laps; the stream holds 5. The stream is the truth, and says why."""
    folder = laps_read.classify_folder(CLEAN, use_cache=False)
    assert [v.number for v in folder.verdicts] == [1, 2, 3, 4, 5]
    assert all(source == laps_read.RAW for source in folder.source.values())
    # the recorded lap numbers, which are the ones the driver and `laps/lap_00N.csv` know
    assert folder.recorded == {1: 1, 2: 1, 3: 2, 4: 3, 5: 4}
    # the 2.638 s fragment ends in the restart; the lap after it is the warm-up out-lap
    assert folder.verdicts[0].reason == "restart"
    assert folder.verdicts[1].reason == "warm_up" and folder.verdicts[1].type == "out"
    assert [v.reason for v in folder.verdicts[2:]] == [None, None, None]
    assert any("cut at every session restart (F3)" in note and "5 laps" in note
               for note in folder.notes), folder.notes
    # the reasons a page shows still land on the recorded laps
    assert folder.reasons() == {1: "restart"}
    assert folder.labels() == {1: "restart"}


@needs_real
def test_the_live_recorder_recover_and_the_reader_all_say_five_laps(tmp_path: Path) -> None:
    """One session, three routes: record it, rebuild it, read it back — same five laps."""
    recorded = _record(CLEAN, tmp_path / "live")
    live = [(lap["number"], lap["type"], round(lap["time_s"], 3), lap.get("reason"))
            for lap in read_json(recorded / "session.json")["laps"]]
    assert live == [(1, "out", 2.638, "restart"), (2, "out", 493.226, "warm_up"),
                    (3, "timed", 494.573, None), (4, "timed", 482.200, None),
                    (5, "in", 25.329, None)]

    # the same recording, rebuilt from its own raw stream (the folder on disk was written by an
    # older build: it declares 4 laps and has 4 lap files)
    rebuilt = tmp_path / "recover" / CLEAN.name
    shutil.copytree(CLEAN, rebuilt)
    assert len(read_json(rebuilt / "session.json")["laps"]) == 4
    from ingest.recover import recover

    result = recover(rebuilt)
    assert result["laps"] == 5
    recovered = [(lap["number"], lap["type"], round(lap["time_s"], 3), lap.get("reason"))
                 for lap in read_json(rebuilt / "session.json")["laps"]]
    assert recovered == live
    # ...and no stale lap file is left behind for a lap that no longer exists
    assert sorted(p.name for p in (rebuilt / "laps").glob("lap_*.csv")) == [
        f"lap_{n:03d}.csv" for n in range(1, 6)]

    # the reader on the rebuilt folder, and on the folder as it was, lands on the same five laps
    for folder in (rebuilt, CLEAN):
        verdicts = laps_read.classify_folder(folder, use_cache=False)
        assert [(v.type, v.reason) for v in verdicts.verdicts] == [
            (t, r) for _, t, _, r in live]
        assert [v.number for v in verdicts.verdicts] == [1, 2, 3, 4, 5]


# ------------------------------------------------------------------------------------------------
# 2. the 16:03 drive: its nine stream segments are unchanged, and the Kallenhard lap is cut
# ------------------------------------------------------------------------------------------------
@needs_real
def test_the_crash_drive_keeps_its_nine_stream_segments() -> None:
    boundaries = split_laps(_rows(CRASH), 0.0)
    assert len(boundaries) == 9, [(b.number, round(b.time_s, 3)) for b in boundaries]
    # the Kallenhard crash + reset is cut: 204.906 s of lap, then the 482.229 s warm-up out-lap
    assert round(boundaries[6].time_s, 3) == 204.906
    assert round(boundaries[7].time_s, 3) == 482.229
    assert round(boundaries[6].time_s + boundaries[7].time_s, 3) == 687.135   # recorded lap 7


@needs_real
def test_the_crash_drive_reads_the_kallenhard_lap_as_two_laps() -> None:
    """One recorded lap is read as two, so the reported numbers shift by one after it.

    v0.4.0 (G19): 9 stream segments for 7 recorded laps, then lap files — 14 reported laps for 13
    recorded on the repository's copy, 18 for 17 on the rig's, because the rig's copy is the same
    recording with four laps more after the crash. The claim is the shift, not the count: the lap
    the Kallenhard crash sits in is read as the lap and the warm-up after it, every reported number
    below it is the recorded number, every reported number above it is one more than the recorded
    lap it explains, and no recorded lap is left out.
    """
    folder = laps_read.classify_folder(CRASH, use_cache=False)
    recorded = {int(lap["number"]) for lap in read_json(CRASH / "session.json")["laps"]}
    mapping = folder.recorded
    assert sorted(mapping) == list(range(1, len(recorded) + 2)), sorted(mapping)
    assert set(mapping.values()) == recorded, "every recorded lap is explained"
    twice = sorted({number for number in mapping.values()
                    if list(mapping.values()).count(number) > 1})
    assert len(twice) == 1, twice
    crash = twice[0]                                  # the crash: one lap, then its warm-up
    assert [verdict.reason for verdict in folder.verdicts
            if mapping[verdict.number] == crash] == ["crashed_restart", "warm_up"]
    assert all(number == mapping[number] for number in mapping if number < crash)
    assert all(mapping[number] == number - 1 for number in mapping if number > crash)
    assert [verdict.reason for verdict in folder.verdicts[:6]] == [
        "crashed_restart", "warm_up", None, None, "pit_entry", "pit_exit"]
    # the stream explains the crash lap and the lap files the rest, from the warm-up on
    assert folder.source[crash] == laps_read.RAW
    assert folder.source[crash + 2] == laps_read.LAP_FILE
    # the stream stops inside the lap *after* the crash, and says so with that lap's own time
    stops_in = crash + 1
    note = next(note for note in folder.notes if note.startswith(laps_read.RAW))
    assert f"into lap {stops_in} of " in note, note
    assert f"of {float(read_json(CRASH / 'session.json')['laps'][stops_in - 1]['time_s']):.3f} s" in note


# ------------------------------------------------------------------------------------------------
# 3. the cut itself: no lap under a second, and no row lost
# ------------------------------------------------------------------------------------------------
def _crossing_then_restart() -> list[dict]:
    """A lap crossing followed two rows later by a restart — the case that used to invent a lap."""
    rows: list[dict] = []
    t = 0.0
    for step in range(0, 40):
        rows.append({"t_s": round(t, 3), "lap": 2, "lap_dist_m": 100.0 + step * 600.0,
                     "speed_kmh": 200.0, "lap_valid": 1})
        t += 0.02
    rows.append({"t_s": round(t, 3), "lap": 3, "lap_dist_m": 0.5, "speed_kmh": 200.0,
                 "lap_valid": 1})                      # the crossing
    t += 0.02
    rows.append({"t_s": round(t, 3), "lap": 3, "lap_dist_m": 1.4, "speed_kmh": 190.0,
                 "lap_valid": 1})
    t += 0.02
    rows.append({"t_s": round(t, 3), "lap": 1, "lap_dist_m": 297.6, "speed_kmh": 0.0,
                 "lap_valid": 0})                      # the reset, two rows after the line
    for step in range(0, 40):
        t += 0.02
        rows.append({"t_s": round(t, 3), "lap": 1, "lap_dist_m": 297.6 + step * 5.0,
                     "speed_kmh": 40.0, "lap_valid": 0})
    return rows


def test_a_restart_one_sample_after_the_line_does_not_invent_a_lap() -> None:
    """No lap under `MIN_LAP_S`, and every row still belongs to exactly one lap."""
    rows = _crossing_then_restart()
    boundaries = split_laps(rows, 0.0)
    for boundary in boundaries:
        span = float(rows[boundary.end_idx]["t_s"]) - float(rows[boundary.start_idx]["t_s"])
        assert span >= MIN_LAP_S or boundary is boundaries[-1], (boundary.number, span)
    covered = [index for b in boundaries for index in range(b.start_idx, b.end_idx + 1)]
    assert covered == list(range(len(rows))), "the cut must not drop a row"


def test_the_splitter_cuts_where_the_restart_detector_says_it_is() -> None:
    """One definition, two callers: a counter decrease *with* the jump back is a boundary now."""
    rows = [{"t_s": 0.0, "lap": 3, "lap_dist_m": 850.0},
            {"t_s": 1.0, "lap": 3, "lap_dist_m": 872.0},
            {"t_s": 11.5, "lap": 1, "lap_dist_m": 297.6},      # put back to the pits
            {"t_s": 12.0, "lap": 1, "lap_dist_m": 400.0}]
    rule, count = CrossingRule(), 0
    for row in rows:
        count += bool(rule.feed(row["lap"], row["lap_dist_m"]))
    assert count == 1, "a counter decrease with a 574 m jump back is a restart, and a boundary"
    assert len(split_laps(rows, 0.0)) == 2


# ------------------------------------------------------------------------------------------------
# 4. reading a folder with no stream, and a folder whose stream is short (unchanged behaviour)
# ------------------------------------------------------------------------------------------------
@needs_real
def test_a_short_stream_still_hands_the_rest_of_the_session_to_the_lap_files() -> None:
    """The stream stops inside one lap; every lap after it is still read, from its lap file.

    v0.4.0 (G19): *which* laps those are is the drive's answer, not this file's — laps 9 to 14 of 14
    on the repository's 13-lap copy, 9 to 18 of 18 on the rig's 17-lap copy — and the claim is the
    same on both: the stream explains the laps it can, the lap it stops inside and everything after
    it come from the lap files, and no recorded lap is dropped for being past the damage.

    v0.3.15 (G32): the stream is parsed **once**. This test used to ask `classify_folder` for the
    folder (which parses the 42 MB `raw.csv.gz` with `cache=True`) and then ask `read_raw_stream`
    for the same bytes with `cache=False`, so two 144 194-row parses of the drive were alive at once
    — ~1.1 GB — for one assertion about `rows_read`, and this test was the highest-RSS test in the
    whole suite (2.49 GB in a full run, measured). The read is served from the parse the classifier
    already made (`core.csvio._RAW_CACHE`, keyed on the file's mtime and size), and the counter
    below is what keeps it that way: a second parse is a failure, not a silent gigabyte.
    """
    csvio.clear_raw_cache()          # nothing parsed earlier in the run can answer for this read
    reads, (folder, stream) = _reads_of(CRASH / "raw.csv.gz", lambda: (
        laps_read.classify_folder(CRASH, use_cache=False),
        read_raw_stream(CRASH / "raw.csv.gz", strict=False, cache=True)))
    assert reads == 1, f"the stream was parsed {reads} times for one assertion"
    assert stream.damaged, "this drive is the short stream the test is about"
    from_file = sorted(number for number, source in folder.source.items()
                       if source == laps_read.LAP_FILE)
    from_raw = sorted(number for number, source in folder.source.items()
                      if source == laps_read.RAW)
    assert from_raw == list(range(1, len(from_raw) + 1)), from_raw
    assert from_file and from_file[0] == from_raw[-1] + 1, (from_raw, from_file)
    assert from_file == list(range(from_file[0], len(folder.source) + 1)), from_file
    # the stream is short: it does not explain the drive, and the lap files make up the difference
    assert len(from_raw) < len(folder.source)
    assert len(stream.rows) == stream.rows_read


# ------------------------------------------------------------------------------------------------
# plumbing
# ------------------------------------------------------------------------------------------------
def _record(folder: Path, base: Path) -> Path:
    """Feed a recording's rows back through the live `Recorder`, as the game would."""
    with gzip.open(require_stream(folder, "this recording"), "rt", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    meta = SessionMeta(track="Nurburgring_2020", layout="Nordschleife_2025_24hr",
                       car="Formula HiTech Gen1 Model3", car_class="F-Hitech_Gen1",
                       date_utc="2026-11-29T11:34:43Z", game="AMS2", source="native_ams2",
                       sample_hz=43.68, track_length_m=0.0)
    from ingest.recorder import Recorder

    recorder = Recorder(base, meta, {"channels": {}})
    for row in rows:
        values = {}
        for name in CANONICAL_COLUMNS[1:]:
            raw = row.get(name)
            if raw in (None, ""):
                continue
            try:
                values[name] = float(raw)
            except ValueError:
                continue
        lap = row.get("lap")
        recorder.add(Frame(t_s=float(row["t_s"]), values=values,
                           lap=int(lap) if lap not in (None, "") else None))
    return recorder.close().root
