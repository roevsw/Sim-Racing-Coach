"""Writing a session folder (CONTRACT.md §5, §16 N5) — two shapes, one public surface.

**What the app records now (G55, the driver's decision of 2026-12-03).** *"The binary column file
becomes the recording (5.5×), and each drive is stored once (drop the duplicate raw stream). The lap
CSV is produced when the driver exports."* With `stream=False` — what `RecorderService` asks for — a
lap is **one file appended while the car is on track** (`laps/lap_NNN.colz`, `laps.columns`):

  * the frame thread formats no text: not one `format_value`, not one CSV line, no `StringIO`, no
    gzip. It builds the row dict, appends it to the lap's list (the classifier needs the lap's rows at
    the line) and to a **block buffer**, and hands the buffer to the writer thread once a second;
  * the writer thread writes **one block per second of driving** (`BLOCK_S`, or `BLOCK_ROWS` = 64 rows,
    whichever comes first) with one `flush()` and no `fsync`. That is the durability promise: a killed
    recording loses the block being filled — **at most one second** — plus whatever the writer had not
    written yet, and the recorder measures that itself (`rows_unsaved_high_water`). Nothing is
    fsynced per sample;
  * at the line the writer closes the record with a trailer, classifies the lap (`classify` +
    `classify_lap`, 136 ms on a 20 823-row lap) and writes `session.json`. 27 ms measured at the line
    against 889 ms for the same lap as text (401 ms CSV + 318 ms store + 170 ms facts);
  * the lap's **facts and the record's compaction** are a **separate process** (`ingest.facts_worker`)
    at idle priority, started by the recorder and **never waited for** — the rig's 2026-12-04 rule:
    *"Building the facts 'at low priority' in a thread of the same Python process still shares the
    interpreter lock with the recording loop."* The record is on disk before the worker starts, so a
    worker that dies costs a slower page and never a lap;
  * **Export** renders the lap's CSV from the record (`laps.columns.write_csv_from_record`).

**What this build can still write, and why (`stream=True`).** A drive recorded before G55 *is* text
plus `raw.csv.gz`, and that shape must keep working: `ingest.recover` rebuilds it, `ingest.convert`
converts it, and the tests that pin the old contract build it. So `stream=True` is the v0.3.23 writer,
unchanged — same bytes on disk, same §5 flush schedule, same lap CSV and store and facts written at
the line. It is what `Recorder` defaults to, because a library's default should not silently change
what a caller's folder contains; the app asks for the new shape explicitly.

**The after-work never runs while the car is on track (G56, rig 2026-12-04).** The driver:
*"at the end of each lap the AMS2 stops and completely freezes for a few seconds, then it comes back
up, but the speed decreases also"* and *"Nothing Sim Coach does may stop the game."* The freeze is
2.7–3.1 s at about 2.0 s into every lap, it stops the whole PC (CPU 85 % → 45–65 %), and it is new
in v0.3.24 — the build that started `ingest.facts_worker` at the line, compacting ~6.7 MB → 2.2 MB
on the 95 %-full HDD the game streams the track from. `IDLE_PRIORITY_CLASS` lowers the **CPU**
priority only: the worker's disk and memory priorities stayed normal. So this module now does three
things, and any of them can be measured on the rig on its own:

  * **it waits, and the only thing it listens to is the game.** `_worker_laps` collects the laps
    whose after-work is owed, and the worker is started only when the **source reports** that the
    car is in the pit lane (`SourceStatus.in_pit is True`) or that the game is paused
    (`SourceStatus.paused is True`), or when the session ends. v0.3.25 inferred the pit lane from
    distance and speed — `laps.classify`'s window, within 5 % of the lap of the line at no more than
    80 km/h — and on the Nordschleife 5 % is 1,270 m while the slow corner at ~630 m is taken at
    67–72 km/h. So a car in a corner counted as "in the pit lane", the worker ran 11–12 s after
    every lap line with the car on track, and the game stalled 2.4–3.3 s in every lap. **That
    inference is gone: there is no distance, no speed and no silence rule left in this file.** A
    source that cannot report pit state (replay, a synthetic feed, the SimHub bridge, any test
    adapter) never runs the after-work until the session ends, and says so in
    `recorder_stats.after_work_gate` (`"pit"`, `"paused"`, `"end"` or `"unknown"` = never released).
    **How stale a page can be:** at worst one stint — the facts of every lap since the last pit stop,
    pause or close are not on disk yet, and a page that needs one works it out itself, once, exactly
    as it did before this module existed (`laps.facts.read` misses, `laps.facts.write` fills). The
    lap the driver is *looking at* is on disk either way: the record is written when the line is
    crossed and `session.json` names the lap at the same moment. Nothing can be lost, only paid for
    again;
  * **it is genuinely background when it runs.** The child raises itself with
    `PROCESS_MODE_BACKGROUND_BEGIN` (`ingest/facts_worker.py:_go_idle`) — Windows' own switch for
    *both* the CPU priority and the disk/memory priority — reads the class back, and reports what it
    achieved; it reads its records in chunks with a breath between them instead of one burst (see
    that module). v0.3.25 asked and did not look, and the rig's child was at
    `NORMAL_PRIORITY_CLASS` (`0x20`) throughout;
  * **it can be switched off for the rig's A/B.** `SIMCOACH_FACTS_WORKER=off` (or
    `Recorder(worker=False)`) starts no worker at all: two laps with and two without, one environment
    variable, no code change on the rig. `SIMCOACH_FACTS_WORKER=now` restores v0.3.24's arm (the
    after-work at the line), so the same drive can be measured three ways. **The default is
    `deferred`.**

**The counts survive a kill (rig 2026-12-05).** `recorder_stats` used to be written only in
`close()`, so the rig's kill test lost the arm it was measuring (`after_work_laps`,
`after_work_runs`, `after_work_deferred_s`, `lap_write_ms`). The writer thread now puts the whole
block into `session.json` at **every lap it closes** — the same write that names the lap, so a lap
boundary costs no extra write, and it is never the frame path. `META_WRITE_MIN_S` (5 s) governs
`update_from_source`'s metadata writes and is not the rule here: a lap is never five seconds long,
and the lap's name has to reach the file at the line whatever the interval. `ingest.recover` keeps
the block as it finds it (`core.session.meta_from_dict`), so a repaired folder still says which arm
it was.

**...but a kill before the first line writes no block at all (rig 2026-12-07, and this release's
answer).** The rig's kill test was a **20 s run** and came back with `recorder_stats: {}` after the
repair. Nothing was lost: the block has exactly three writers — the lap close, the moment the
after-work's gate opens, and the reap of the facts worker — and a run that never crossed a line and
never released a worker reaches none of them. `session.json` was written by `update_from_source`
with the block still empty, and the repair kept it that way. So a repair now **derives what the lap
files can still prove** (`rebuild_stats`, at the bottom of this file): the rows, the blocks, the
bytes, the holes and the missed-update count are all read out of the rows the drive did manage to
write. What a repair cannot derive — the queue's high-water marks, the lap and metadata write times,
which after-work arm it was — is named in the block as `rebuilt_unknown` rather than left to look
like a zero.

**Where a drive's missed updates came from is now in the block (v0.3.31).** `updates_missed` was one
number, and the rig's quiet drive reported **209** against 6 and 11 on the two before it, with no
hole over 100 ms while the car moved. One number cannot separate a paused game whose counter kept
advancing, a lap seam, and a source that skips a frame for its own reasons — so the row that missed
something now puts its own count in `updates_missed_split` by what the row can prove:
`after_pause` (the row carries `paused_frames`), `seam` (the row opens a lap), `hole` (no pause and
the row followed a hole longer than `ROW_GAP_WARN_S`), and `frame` (neither: the counter advanced by
two between two rows that arrived on time). `updates_missed_largest` is the worst single row, and
`updates_missed_per_1000_rows` is the rate to compare two drives by.
`docs/reference/row-gaps-and-the-simhub-rate.md` §4c has the arithmetic and what each bucket looks
like on real drives.

**A part-filled block is written when the game pauses (rig 2026-12-04, the kill test).** The block
being filled used to reach the disk only when the *next* frame arrived, so the player pausing left
the last rows of a block in memory: the kill test lost 31 native and 6 SimHub rows that had been
recorded **ten minutes** before the kill, just before a pause. The writer thread now puts that block
on the disk after `BLOCK_IDLE_FLUSH_S` without a frame, and at the pause edge (the first row after a
pause carries `paused_frames`, so the rows either side of a pause never share a block). Both are the
writer thread's work, never the frame thread's.

**The steady 20 % of a core (rig 2026-12-03) — found, and fixed for both shapes.** The frame thread
rewrote `session.json` (write + `fsync` + atomic replace) whenever the game's `track_length_m`
differed in *any* digit: `update_from_source` compared a float with `!=`. Measured on this code: 4000
frames with the length jittering by 1e-9 m → 2752 rewrites (0.688 per frame), 0.7 ms each here and
3–8 ms on a Windows disk — 20 % of a core at 34 Hz, and the rig's log shows CPU return to 0 % the
moment `recording` went false. A change smaller than `TRACK_LENGTH_TOLERANCE_M` is now not adopted at
all, and a real change is written at most once per `META_WRITE_MIN_S`. Jitter in `sample_hz_measured`
alone was 0.02 writes per frame and keeps the same 5 % rule it had.

**The kill window, stated three ways** (the rig asked for it): the block interval (`BLOCK_S` = 1.0 s),
the rows not yet in a written block (`recorder_stats["rows_unsaved_high_water"]`, measured 33 rows =
1.03 s at 32 Hz), and `ingest.recover`, which rebuilds every complete block and names the torn one.
`RIG-STEPS.md` carries the kill test.

The old shape's window is unchanged and still measured: `MAX_PENDING_ROWS` + `BATCH_MAX` +
`FLUSH_EVERY_ROWS` = 1 264 rows, about 33.6 s at the measured 37.6 Hz — that is what a killed
`stream=True` recording loses, and `test_the_documented_crash_bound_is_the_real_one` pins the number.

Concurrency rules this module keeps, because breaking one publishes a torn file:

  * one producer thread (the adapter's); `add()` must not be called from two threads, and `close()`
    is called by the same thread. `RecorderService` already holds a lock around both.
  * two writers of `session.json` (the frame thread in `update_from_source`, the writer thread at each
    lap) → `core.session.write_json_atomic` serialises them and gives each call its own tmp name.
  * `self._observed` is only ever added to, and only by the producer; the writer reads it.
"""

from __future__ import annotations

import csv
import io
import os
import subprocess
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from core import no_window
from core.contract import (CANONICAL_COLUMNS, EVIDENCE_COLUMNS, LAP_COLUMNS, RAW_ALL_COLUMNS,
                           Frame, LapSummary, SessionMeta, session_folder_name)
from core.csvio import GzipTextWriter, format_value, write_csv
from core.session import LAPS_DIR, RAW_CSV, SessionFolder, _replace_with_retry
from ingest.lifecycle import clear_marker, write_marker
from ingest.lock import Lock, try_acquire
from laps.classify import classify_lap, ends_short_of_line, is_restart_boundary
from laps.columns import BLOCK_ROWS, BLOCK_S, RecordWriter, lap_record_path
from laps.conditions import summarise as summarise_conditions
from laps.split import CrossingRule, classify

FLUSH_EVERY_ROWS = 600      # CONTRACT §5, unchanged: the *stream's* schedule (stream=True)
FLUSH_EVERY_S = 10.0        # CONTRACT §5, unchanged
MAX_PENDING_ROWS = 600      # jobs queued for the writer in stream mode: the crash-loss window, in rows
BATCH_MAX = 64              # jobs the writer takes at once

#: The record's own numbers (`stream=False`): a block per second of driving, or 64 rows, whichever
#: comes first. `MAX_PENDING_BLOCKS` bounds the queue in the same spirit as `MAX_PENDING_ROWS`.
MAX_PENDING_BLOCKS = 20
BLOCK_BATCH_MAX = 8

#: The game's own track length is a float; a change smaller than this is not a different track, and a
#: change smaller than that must never cost a `session.json` write (the rig's steady 20 % of a core).
TRACK_LENGTH_TOLERANCE_M = 0.5
#: ...and even a real change waits this long between writes: a frame may never cost a file write.
META_WRITE_MIN_S = 5.0

#: **How often the live `session.json` is refreshed while the car is driving** (v0.3.34, the rig's §7).
#:
#: The rig killed the native window mid-lap 2 and found its `session.json` last written **31 s before
#: the kill**, with `recorder_stats` carrying no `rows` at all: the block had exactly three writers (the
#: lap close, the after-work's gate, the reaped worker) and a Nordschleife lap is minutes, so between
#: two lines the file carried nothing. The repair derived the numbers the rows still proved — but a kill
#: may not lose what the file could have carried, and "the drive's own counters, 15 seconds ago" is
#: inside that. So the **writer thread** (never the frame path — `update_from_source`'s docstring is
#: the measurement that settled that) puts the whole block in the file once per interval, and only when
#: a row has actually reached a written block since the last one: a paused car writes nothing.
#:
#: The cost, stated: one `session.json` (write + `fsync` + atomic replace) per 15 s of driving — four a
#: minute, on the thread that already owns every other write, and none of them on the frame loop. The
#: block counts them (`live_stats_writes`, `max_live_stats_write_ms`), so the next rig check reads the
#: price instead of inferring it from a hole in the drive.
LIVE_STATS_MIN_S = 15.0
#: The measured sample rate moves every frame (it is a mean); this is the 5 % rule it always had.
SAMPLE_HZ_TOLERANCE = 0.05

#: A hole between two rows longer than this is a hole in the drive, not a sampling interval (rig
#: 2026-12-05). The rig's 0.89 s at 296 km/h was 72.5 m of track and had to be *inferred* from the
#: car's own distance; `recorder_stats.max_row_gap_s` and `row_gaps_over_100ms` state it per drive
#: instead, from the producer's clock, for one `perf_counter()` and two comparisons a frame.
#: LOCAL FIX L66: how far from a lap cut the game's "last lap time" may change and still be that lap's.
GAME_LAP_WINDOW_S = 3.0
#: LOCAL FIX L67: the game's time becomes the lap's `time_s` only when it is within this of the
#: recorder's own measurement. Measured on the rig's first drive with both (2026-12-11, four
#: Nordschleife laps): 6 to 60 ms apart. A larger difference means the two are not the same lap's
#: time (a wrong tie, a pause the game counts differently): then `time_s` stays the recorder's,
#: the game's number is still written beside it, and the lap is named in `recorder_stats`.
GAME_LAP_AGREE_S = 0.5
ROW_GAP_WARN_S = 0.1

#: `SIMCOACH_FACTS_WORKER` — the switch the rig's A/B drives (G56). `deferred` is the default: the
#: after-work waits until the car is off the track. `now` is v0.3.24's arm (at the line, which is
#: what the rig measured the freeze on). `off` starts no worker at all: two laps with, two without.
WORKER_SETTING = "SIMCOACH_FACTS_WORKER"
WORKER_POLICIES = ("deferred", "now", "off")

#: No frame for this long means the block being filled is old and may go to the disk now, on the
#: writer thread (`BLOCK_IDLE_FLUSH_S`): the rig's kill test lost rows that sat in memory through a
#: ten-minute pause. **It is not a licence to start the after-work** — v0.3.25 read a silent source
#: as "the car is not being driven" and a game that hiccups on track would have started a worker
#: under the driver. Pause is `SourceStatus.paused`, and that is the only thing that says it.
TRACK_QUIET_S = 1.0
BLOCK_IDLE_FLUSH_S = TRACK_QUIET_S


def worker_policy(explicit: bool | str | None = None) -> str:
    """The after-work policy: `deferred` (default), `now` (v0.3.24's) or `off` (G56's A/B switch).

    `Recorder(worker=...)` and the environment are one switch: an explicit argument wins, then
    `SIMCOACH_FACTS_WORKER`. **Anything that is not recognisably "off" leaves it on** — a typo in a
    `set` command must not silently stop the facts being built (`core.warm.enabled`'s rule).
    """
    if explicit is not None:
        if isinstance(explicit, str):
            text = explicit.strip().lower()
            if text in WORKER_POLICIES:
                return text
            return "off" if text in ("0", "false", "no") else "deferred"
        return "deferred" if explicit else "off"
    text = os.environ.get(WORKER_SETTING, "").strip().lower()
    if text in WORKER_POLICIES:
        return text
    return "off" if text in ("0", "false", "no") else "deferred"


class _Pending:
    """FIFO between the two threads, bounded so a stalled disk pushes back on the producer."""

    def __init__(self, limit: int) -> None:
        self._cv = threading.Condition()
        self._items: deque = deque()
        self._limit = limit
        self._finished = False
        self.high_water = 0
        self.blocked_s = 0.0     # time the frame thread spent waiting for room (should be 0)
        self.blocks = 0

    def put(self, job: Any) -> None:
        with self._cv:
            if len(self._items) >= self._limit:
                start = time.perf_counter()
                while len(self._items) >= self._limit and not self._finished:
                    self._cv.wait(0.05)
                self.blocked_s += time.perf_counter() - start
                self.blocks += 1
            self._items.append(job)
            if len(self._items) > self.high_water:
                self.high_water = len(self._items)
            self._cv.notify()

    def take(self, timeout: float, limit: int = BATCH_MAX) -> list[Any]:
        with self._cv:
            if not self._items and not self._finished:
                self._cv.wait(timeout)
            count = min(len(self._items), limit)
            items = [self._items.popleft() for _ in range(count)]
            self._cv.notify_all()          # a producer waiting for room may continue
            return items

    def depth(self) -> int:
        with self._cv:
            return len(self._items)

    def finished(self) -> bool:
        with self._cv:
            return self._finished

    def finish(self) -> None:
        with self._cv:
            self._finished = True
            self._cv.notify_all()


class Recorder:
    """One session folder. `stream=True` writes the v0.3.23 shape, `stream=False` the record (G55)."""

    def __init__(self, base: Path, meta: SessionMeta, channels: dict, *,
                 max_pending: int | None = None, stream: bool = True,
                 worker: bool | None = None, frame_writes: bool = True) -> None:
        self.meta = meta
        self._channels = dict(channels)
        self.stream = bool(stream)
        # G56: the after-work's policy (`deferred` | `now` | `off`), from `worker=` or the
        # environment. A `stream=True` recorder writes its facts itself at the line
        # (`_keep_facts`, the v0.3.23 shape), so it starts no worker unless it is asked to —
        # a library's default must not silently change what a caller's folder contains.
        #: rig 2026-12-06: may a metadata change be written **on the thread that hands this
        #: recorder its frames**? `True` is the library's behaviour (`session.json` is up to date
        #: when `update_from_source` returns) and `False` is what `RecorderService` asks for, because
        #: its caller is the frame loop: there the writer thread does it. The measurement is in
        #: `update_from_source`'s docstring — on a paced replay of the Monza drive the frame thread
        #: wrote `session.json` 12 times in 120 s, and 1.32 s of the loop went into them once the
        #: Windows replace ladder was in play. A write on this thread is the only file write the
        #: frame path has, so this flag is the whole of that rule.
        self.frame_writes = bool(frame_writes)
        self.worker_policy = worker_policy(None if worker is None else worker)
        self.worker_enabled = (self.worker_policy != "off"
                               and (not self.stream or worker is not None))
        if max_pending is None:
            max_pending = MAX_PENDING_ROWS if self.stream else MAX_PENDING_BLOCKS
        stem = session_folder_name(meta.date_utc, meta.game, meta.track, meta.car)
        Path(base).mkdir(parents=True, exist_ok=True)   # a pool that cannot be made stops here, once
        root = Path(base) / stem
        suffix = 2
        while True:
            try:
                # made here or not at all: both windows open the same drive in the same second, and a
                # folder that was only looked for first could be taken by the other one in between
                root.mkdir()
                break
            except FileExistsError:
                root = Path(base) / f"{stem}-{suffix}"
                suffix += 1
        (root / LAPS_DIR).mkdir()
        self.folder = SessionFolder(root=root, meta=meta)
        # F5 (rig v0.3.3 §1): one writer per folder, held for the whole session. A second Sim Coach
        # running `repair_at_start` over this folder finds the claim, names the pid and leaves it
        # alone — which is what the 1438 native session needed 13.5 s into its life. The claim also
        # closes the microseconds between creating the folder and writing `session.inprogress`, and
        # it survives the marker being cleared by a repairer that should not have run at all.
        self._lock: Lock | None = try_acquire(root)
        if not self._lock.held:
            raise RuntimeError(f"session folder {root.name} is in use: "
                               f"{self._lock.note or 'session.lock is held'}")
        # The active driver profile's name beside a drive that has just been created: one small
        # file write before the first row, never a change to an existing drive (`core.profiles`
        # writes nothing for the owner or while profiles are off). A failure is a sentence in the
        # drive's own warnings, never a silent drop of the name.
        try:
            from core import profiles as _profiles

            _profile_name, _profile_problem = _profiles.name_new_drive(root, source=str(meta.source or ""))
        except Exception as _exc:              # the recorder must still record, and say why
            _profile_name, _profile_problem = "", (
                f"the driver profile name could not be written beside the drive "
                f"({type(_exc).__name__}: {_exc})")
        if _profile_problem:
            meta.warnings.append(_profile_problem)
        self._raw = GzipTextWriter(root / RAW_CSV, exclusive=True) if self.stream else None
        #: the lap that was finished last, as soon as its time is known (`_tell_finished`), and how many
        #: laps `session.json` names by now. The writer thread replaces them, whole; anybody may read them.
        self.finished: dict[str, Any] | None = None
        self.laps_written = 0
        self._observed: set[str] = set()
        self._rows_in_lap: list[dict] = []
        self._block: list[dict] = []
        self._block_number = 1
        self._lap_count = 0
        self._rule = CrossingRule()
        self._t0: float | None = None
        self._rows_total = 0
        self._rows_saved = 0                 # rows in a written block (the writer thread sets it)
        #: The live block's own clock (`LIVE_STATS_MIN_S`): when the writer last refreshed
        #: `recorder_stats` outside a lap, the row count then, and what the refresh cost. The interval
        #: starts when the session opens, so the first refresh is `LIVE_STATS_MIN_S` in and a drive
        #: shorter than that costs no extra write at all.
        self._live_stats_at = time.monotonic()
        self._live_stats_rows = 0
        self._live_stats_writes = 0
        self._live_stats_high_ms = 0.0
        self._rows_unsaved_high = 0
        self._blocks_written = 0
        self._record_bytes = 0
        self._lap_write_ms: list[float] = []
        #: the reason of the last closed lap: "the lap after a restart is the warm-up out-lap" is
        #: a property of the sequence, so a lap cannot be classified without its predecessor (E3)
        self._previous_reason: str | None = None
        #: did the lap that closed last end short of the line (`_ends_short_of_line`)? The service hands
        #: it to the live lap list, so the run page and the second screen never call that lap timed.
        self.last_lap_short = False
        #: the laps written `in` for that reason, so the end-of-drive re-read of a v0.3.23 drive
        #: (`_reclassify`, which asks the rows alone) keeps them `in`
        self._short_laps: set[int] = set()
        self._closed = False
        self._writer_error: BaseException | None = None
        self._buf = io.StringIO()          # reused: no allocation per row (stream mode)
        self._csv = csv.writer(self._buf)
        self._pending = _Pending(max_pending)
        #: the laps whose after-work is owed, oldest first, and the one a running worker was started
        #: for. A list and not a flag: the work may be deferred for a whole stint, so two laps can
        #: be waiting (G56).
        self._worker_laps: list[int] = []
        self._worker: subprocess.Popen | None = None
        self._worker_lap: int | None = None
        #: what `core.no_window` decided the last time a worker was asked for: which interpreter, and
        #: why (`venv-launcher` on the rig, `base` on a non-venv install, `posix` here). The rig's next
        #: check reads it out of `SessionMeta` instead of inferring from Task Manager that L22 took.
        self.last_spawn: dict[str, Any] | None = None
        #: how long a lap's after-work has waited for the car to come off track, and the worst such
        #: number — it travels in `recorder_stats`, so the rig's report can say how stale a page
        #: could have been on that drive instead of inferring it.
        self._deferred_since: float | None = None
        self._deferred_high_s = 0.0
        self._after_work_runs = 0
        #: LOCAL FIX L66 (rig 2026-12-11): the game's own lap times, `{lap number: seconds}`. The
        #: source's "last lap time" changes once per finished lap, a frame or a few either side of
        #: the row this recorder cuts the lap at; a change within `GAME_LAP_WINDOW_S` of a cut is
        #: that lap's time. A change that belongs to no cut (a lap the recorder did not cut, a value
        #: the game rewrote mid-lap) is counted and given to no lap.
        self._game_lap_times: dict[int, float] = {}
        self._game_last_value: float | None = None
        self._game_seen = False
        self._game_pending: tuple[float, float] | None = None       # (seconds, t_s it changed at)
        self._game_cut: tuple[int, float] | None = None             # (lap closed, t_s of the cut)
        self._game_unplaced = 0
        self._after_work_laps = 0
        #: the block being filled is handed to the writer under a lock: the writer thread may take it
        #: itself when no frame has come for `BLOCK_IDLE_FLUSH_S` (the pause rule), and two threads
        #: must never split one block in half.
        self._block_lock = threading.Lock()
        self._block_last_add: float | None = None
        #: **The game's own state, and nothing else** (G56, rig 2026-12-05). `_in_pit` and `_paused`
        #: are what the source last reported (`vehicle_state`); `None` means "this source cannot say",
        #: which is not the same as "no". The after-work may run only when one of them is True.
        self._in_pit: bool | None = None
        self._paused: bool | None = None
        #: what released the last worker: `"pit"`, `"paused"`, `"end"`, or `None` for never yet. It
        #: travels in `recorder_stats.after_work_gate`, so the rig's report can say *why* a drive's
        #: after-work did or did not run instead of inferring it from a freeze.
        self._after_work_gate: str | None = None
        #: §16 N2, summed: `seq_delta - 1 - paused_frames` is the number of writer updates between two
        #: rows that became no row at all (the source published and the loop was not asking). The
        #: rig's 2026-12-05 question — "so check whether any are lost" — is answered by this number
        #: in `session.json`, per drive, instead of by comparing row counts to a guessed rate.
        self._updates_missed = 0
        #: ...and the same number split by what the row that missed can prove (v0.3.31): the rig's
        #: 209 on a quiet drive against 6 and 11 on the two before it was one number that could not
        #: say *which* of three things it was. `after_pause`/`seam`/`hole`/`frame` are the four
        #: shapes `docs/reference/row-gaps-and-the-simhub-rate.md` §4c defines, and each is a sum of
        #: the same `missed` the total is made of, so `sum(split.values()) == updates_missed`.
        self._updates_missed_split = {"after_pause": 0, "seam": 0, "hole": 0, "frame": 0}
        self._updates_missed_largest = 0
        #: ...and the worst single row **per bucket**, with where it was (v0.3.32). The rig's
        #: 2026-12-08 drive read `updates_missed_largest` 50, and the block could not say whether that
        #: run was a lap seam, a hole, a pause or a single slip — four different faults that were
        #: written as one number. `updates_missed_largest_split` names the bucket and
        #: `updates_missed_worst` names the row: the lap, the row's own `t_s` and `lap_dist_m`, the
        #: arrival gap before it, and the two evidence cells that decided its bucket.
        self._updates_missed_largest_split = {"after_pause": 0, "seam": 0, "hole": 0, "frame": 0}
        self._updates_missed_worst: dict = {}
        #: the worst hole between two rows the producer handed over, and how many crossed
        #: `ROW_GAP_WARN_S`. This is the frame thread's own clock, so a hole the *source* made and a
        #: hole the recorder made are the same number; `updates_missed` is the other half of it (how
        #: many rows the source published inside those holes).
        self._row_gap_high_s = 0.0
        self._row_gaps_over = 0
        self._row_gap_total_s = 0.0
        self._row_t: float | None = None
        self._meta_dirty = False
        self._meta_written_at = 0.0
        #: every `session.json` the recorder's own metadata path wrote, its cost, and how many
        #: frame-thread changes waited for the writer instead. `meta_write_ms` is a list like
        #: `lap_write_ms` (A11b's rule: the number travels with the session).
        self._meta_writes = 0
        self._meta_write_ms: list[float] = []
        self._meta_write_high_ms = 0.0
        self._meta_deferred = 0
        self.folder.write_meta()           # the folder is listable before its first row (§5)
        self.folder.write_channels(self._channels)
        write_marker(self.folder.root)     # presence == "close() has not run yet" (A10)
        self._thread = threading.Thread(target=self._writer_main, name="sim-coach-writer", daemon=True)
        self._thread.start()

    # -- frame path (the thread that also calls adapter.read()) --------------------------
    def add(self, frame: Frame, evidence: dict | None = None) -> bool:
        """Queue one row. `evidence` is the §16 N2 record for this frame: `seq`, `seq_delta`,
        `paused_frames`, `game_state`, or None when the source has no frame counter (replay,
        synthetic). None writes four empty cells — §3's "missing", not a zero."""
        if self._closed:
            raise RuntimeError("recorder already closed")
        if self._writer_error is not None:            # a dead writer must be visible, not silent
            raise RuntimeError(f"writer: {type(self._writer_error).__name__}: {self._writer_error}")
        # rig 2026-12-05: how long the car went without a row, on the producer's own clock.
        # `perf_counter` and not `monotonic`: on Windows `monotonic` is GetTickCount64 and every
        # timestamp lands on the 15.6 ms tick (`ingest/ams2/native.py` measured it). ~60 ns a frame
        # against the 49 µs a frame costs.
        arrived = time.perf_counter()
        gap = None
        if self._row_t is not None:
            gap = arrived - self._row_t
            if gap > self._row_gap_high_s:
                self._row_gap_high_s = gap
            if gap > ROW_GAP_WARN_S:
                self._row_gaps_over += 1
                self._row_gap_total_s += gap
        self._row_t = arrived
        if self._t0 is None:
            self._t0 = frame.t_s   # every source rebases on its first recorded frame (R1)
        # rounded at the source so the value in memory equals the value on disk; otherwise a lap
        # rebased in a second pass differs from the first in the last digit
        t_s = round(max(0.0, frame.t_s - self._t0), 6)
        row = {"t_s": t_s, "lap": frame.lap}
        for name in CANONICAL_COLUMNS[1:]:
            row[name] = frame.values.get(name)
        # §16 N2: what the reader did with the frames before this one. Not channels — they never
        # reach `values`, `channels.json` or the channel map; they only travel to the two writers.
        for name in EVIDENCE_COLUMNS:
            row[name] = None if evidence is None else evidence.get(name)

        if self.stream:
            # Format here (tens of microseconds, no I/O), write there. The line is immutable once
            # queued, so there is no lock and no shared mutable state between the two threads.
            self._buf.seek(0)
            self._buf.truncate()
            self._csv.writerow([format_value(c, row.get(c)) for c in RAW_ALL_COLUMNS])
            self._pending.put(("row", self._buf.getvalue()))
        self._rows_total += 1
        if len(self._observed) < len(CANONICAL_COLUMNS):
            for name, value in row.items():
                if value is not None:
                    self._observed.add(name)

        boundary = self._rule.feed(frame.lap, row.get("lap_dist_m"))
        game_lap = None if evidence is None else evidence.get("game_last_lap_s")
        if evidence is not None and "game_last_lap_s" in evidence:
            if not self._game_seen:
                self._game_seen = True               # the value the session opened with is no lap of it
            elif game_lap is not None and game_lap != self._game_last_value:
                cut = self._game_cut
                if (cut is not None and t_s - cut[1] <= GAME_LAP_WINDOW_S
                        and cut[0] not in self._game_lap_times):
                    self._game_lap_times[cut[0]] = float(game_lap)
                else:
                    if self._game_pending is not None:
                        self._game_unplaced += 1     # a second change before any cut claimed the first
                    self._game_pending = (float(game_lap), t_s)
            self._game_last_value = game_lap
        if evidence is not None:
            # §16 N2: updates the source made that became no row at all. The service drops paused
            # frames on purpose and counts them, so they are not losses; anything else is the loop
            # being too slow to ask, and it is summed here rather than guessed at afterwards.
            # v0.3.31: the same miss is filed under what this row can prove — its position after a
            # boundary is only known here, which is why the accounting sits below `_rule.feed`.
            delta = evidence.get("seq_delta")
            if delta is not None:
                missed = int(delta) - 1 - int(evidence.get("paused_frames") or 0)
                if missed > 0:
                    self._note_missed(missed, evidence, boundary, gap, row=row)
        if boundary:
            # C6/E3: this row can be the *reset* row rather than a start/finish crossing — AMS2
            # reports both as a large backwards jump in `lap_dist_m`, and the reset lands on the
            # first row of the next lap, so the lap that is closing ends in a restart and no
            # search inside its own rows can see it. The two rows either side of the boundary are
            # exactly the pair `laps.classify.is_restart_boundary` asks about.
            ends_in_restart = bool(self._rows_in_lap) and is_restart_boundary(self._rows_in_lap[-1],
                                                                            row)
            ends_short = bool(self._rows_in_lap) and self._ends_short_of_line(self._rows_in_lap[-1],
                                                                              row)
            self.last_lap_short = ends_short
            if not self.stream:
                self._queue_block()                   # the closing lap's rows, none of the next
            self._queue_lap(final=False, ends_in_restart=ends_in_restart, ends_short=ends_short)
            self._block_number = self._lap_count + 1
            # LOCAL FIX L66: the lap just cut is `_lap_count`; a game time seen just before it is its
            pending = self._game_pending
            if pending is not None:
                if t_s - pending[1] <= GAME_LAP_WINDOW_S and self._lap_count not in self._game_lap_times:
                    self._game_lap_times[self._lap_count] = pending[0]
                else:
                    self._game_unplaced += 1
                self._game_pending = None
            self._game_cut = (self._lap_count, t_s)
        if not self.stream and evidence is not None and (evidence.get("paused_frames") or 0) > 0:
            # G56, the pause edge: the game was paused between the last row and this one, so the
            # block being filled is the rows *before* the pause — put it on the disk now. Without
            # this the two sides of a pause share one block, and a pause that ends in a kill (the
            # rig's kill test) loses the rows that were written minutes earlier.
            self._queue_block()
        self._rows_in_lap.append(row)
        if not self.stream:
            # G56: the writer thread may take this block itself after BLOCK_IDLE_FLUSH_S without a
            # frame, so the list and its clock are shared. The lock is two attribute operations, and
            # it is never held across `_pending.put` (the queue can block on a full disk).
            now = time.monotonic()
            with self._block_lock:
                self._block.append(row)
                self._block_last_add = now
                unsaved = self._rows_total - self._rows_saved
                if unsaved > self._rows_unsaved_high:
                    self._rows_unsaved_high = unsaved
                full = len(self._block) >= BLOCK_ROWS or self._block_span() >= BLOCK_S
            if full:
                self._queue_block()
        return boundary

    def close(self, *, after_work: bool = True) -> SessionFolder:
        """Finish the folder. `after_work=False` leaves the session-end after-work to the caller
        (`start_after_work`): the service first decides whether the folder is a drive at all, and a
        worker started on a folder that is about to be deleted reads the files the delete needs gone
        (rig 2026-12-17: an empty folder kept its `session.json`)."""
        if self._closed:
            return self.folder
        self._closed = True
        try:
            if self._writer_error is None:
                if not self.stream:
                    self._queue_block()
                self._queue_lap(final=True)                             # the last, partial lap
                self._pending.put(("finalise", dict(self._channels), set(self._observed)))
            self._pending.finish()
            self._thread.join(timeout=120.0)
            # the queue measures itself; without this the numbers never leave the process, and whether
            # the writer kept up on the rig is exactly what a report needs to show
            if self._after_work_gate is None and self.worker_enabled:
                self._after_work_gate = "end"      # the session end is the last place it may run
            self.meta.recorder_stats = dict(self.stats())
            self._apply_lap_reasons()      # C1: why a lap is invalid, from the whole raw stream
            self._apply_game_lap_times()   # LOCAL FIX L66: the game's own time beside each lap's
            self.folder.write_meta()
            if self._thread.is_alive():
                raise RuntimeError("writer thread did not finish")
            if self._writer_error is not None:
                raise RuntimeError(
                    f"writer: {type(self._writer_error).__name__}: {self._writer_error}")
            clear_marker(self.folder.root)  # the last act: from here the folder is complete
            if after_work:
                self.start_after_work()
            return self.folder
        finally:
            # F5: the claim goes last, on every exit path — including the two raises above, so a
            # failed close never leaves a folder that no future start may repair.
            self._release_lock()

    def start_after_work(self) -> None:
        """The session-end after-work, for a folder that is closed and stays.

        G56: the session end is one of the three places the after-work may run (the car is certainly
        not being driven), and it sweeps every lap still owed — no lap number, so a stint's worth of
        deferrals is worked through in one child, never waited for.
        """
        self._worker_laps.clear()
        self._spawn_worker()

    def _release_lock(self) -> None:
        """Let go of the folder claim. Idempotent, and never raises (F5)."""
        lock, self._lock = self._lock, None
        if lock is None:
            return
        try:
            lock.release()
        except OSError:                    # a lock we cannot release is released when we exit
            pass

    def _apply_game_lap_times(self) -> None:
        """Write the game's own lap time beside each lap it was read for (LOCAL FIX L66).

        Only where the source published one and it could be tied to a cut of this recording; a lap
        without one keeps no key at all.

        LOCAL FIX L67 (the driver's decision, 2026-12-11): where the game's time agrees with the
        recorder's own within `GAME_LAP_AGREE_S`, it **becomes** `time_s` — the number every page,
        best lap and comparison reads — and the recorder's measurement is kept as `app_time_s`.
        Where the two disagree by more, `time_s` stays the recorder's and the lap is named in
        `recorder_stats["game_lap_times"]["kept_apart"]`: said, never smoothed over.
        """
        if not self._game_lap_times:
            return
        used, apart = [], []
        for lap in self.meta.laps:
            seconds = self._game_lap_times.get(int(lap.number))
            if seconds is None:
                continue
            game = round(float(seconds), 3)
            lap.game_lap_time_s = game
            own = lap.time_s
            if isinstance(own, (int, float)) and abs(game - float(own)) <= GAME_LAP_AGREE_S:
                lap.app_time_s = own
                lap.time_s = game
                used.append(int(lap.number))
            else:
                apart.append(int(lap.number))
        self.meta.recorder_stats["game_lap_times"] = {
            "used": used, "kept_apart": apart, "unplaced": int(self._game_unplaced)}

    def _apply_lap_reasons(self) -> None:
        """Classify every lap of the finished session and store the driver-facing reason (C1).

        The classifier needs the *unlatched* stream: the row where `lap_valid` flips is only in
        `raw.csv.gz`, because a lap file carries its lap's own verdict on every row (§16 N5). It also
        needs the laps in order — "the lap after a restart is the warm-up lap" is a property of the
        sequence — and a restart can land on a lap boundary, where no per-lap search sees it.

        So the close is a *read* of the folder that was just written, through the same reader the
        session page uses (`laps.read.classify_folder`). A folder this build recorded has no stream —
        its laps were classified one by one at their own line (`classify_lap`, with the game's own
        per-row flag still in the rows, because the record's blocks were written before the verdict
        existed), and a session-wide re-read of a stream that no longer exists has nothing to add.
        """
        from laps.read import classify_folder, clear_cache

        if not (self.folder.root / RAW_CSV).is_file():
            return
        if all(lap.valid and lap.type == "timed" and lap.reason is None for lap in self.meta.laps):
            # nothing to explain and nothing to retype: every lap is a valid timed lap. Skipping the
            # re-read keeps a clean session's close instant (the file is 40 MB on a 25 km lap).
            return
        try:
            clear_cache()                  # this folder changed under the reader a moment ago
            verdicts = classify_folder(self.folder.root)
            by_number = verdicts.by_number()
            for lap in self.meta.laps:
                verdict = by_number.get(lap.number)
                if verdict is None or not verdict.readable:
                    continue
                retyped = verdict.type
                if retyped == "timed" and lap.number in self._short_laps:
                    retyped = "in"         # it stopped before the line (`_ends_short_of_line`)
                if (lap.reason, lap.type) != (verdict.reason, retyped):
                    lap.reason, lap.type = verdict.reason, retyped
            if verdicts.notes:
                self.meta.warnings.extend(f"classification: {note}" for note in verdicts.notes)
        except Exception as exc:           # a classification failure must never break a close
            self.meta.warnings.append(f"classification skipped: {type(exc).__name__}: {exc}")

    def update_from_source(self, *, track_length_m: float | None, sample_hz: float | None) -> None:
        """Adopt metadata the game reports after the session opened (A2).

        A session opens the moment the first frame arrives, which on this rig was while the game was
        paused: `track_length_m` was 0.0 and `sample_hz` 3.76. The values are adopted as soon as the
        game reports something real, and never overwritten by a zero again.

        **No frame may cost a file write** (rig check 2026-12-03, the steady 20 % of a core): the game
        reports its track length as a float whose last digit moves, and comparing it with `!=`
        rewrote `session.json` — write, `fsync`, atomic replace — 0.688 times per frame, measured. Half
        a metre is not a different track, so a smaller change is not adopted at all, and a real change
        is written at most once per `META_WRITE_MIN_S`.

        **And on the app's own path the frame does not write the file either** (rig 2026-12-06).
        The rule above governed *how often* a frame wrote; the rig's answer was: often enough. The
        source's `sample_hz_measured` is a mean over the last 240 intervals
        (`ingest/ams2/native.py:_publish`), so a real drive's own jitter moves it past this 5 % line
        several times a minute — measured on the Monza drive here, paced at its own 38.93 Hz: **12
        `session.json` writes in 120 s, every one of them on the frame thread**. Each is an open, a
        `fsync` and an `os.replace`, and Windows refuses the replace while any handle holds the file
        — Explorer's preview pane, Defender, our own `/api/sessions` reader — which is exactly what
        `_replace_with_retry` exists for: 20 x 20 ms of `sleep`, then a write in place. With that
        ladder injected on every fourth write, the same replay spent **1.32 s of the frame loop
        inside `session.json` writes in 120 s**, in holes of 383-545 ms and `updates_missed` 63
        instead of 0 — and the app's own diagnostic calls those holes *"not asked"*, because the game
        published and this loop was inside a file. `frame_writes=False` (what `RecorderService` asks
        for) closes that hole: the change is adopted at once and the **writer thread** writes it, so
        nothing the frame loop does can wait on a disk or on another process holding a file.

        The write itself is `_write_pending_meta`. `frame_writes=True` keeps the synchronous
        behaviour a library caller expects: the file is up to date when this returns.
        """
        if self._closed:
            return
        if track_length_m and track_length_m > 0:
            previous = self.meta.track_length_m
            if previous <= 0 or abs(float(track_length_m) - float(previous)) > TRACK_LENGTH_TOLERANCE_M:
                self.meta.track_length_m = float(track_length_m)
                self._meta_dirty = True
        if sample_hz and sample_hz > 1.0:
            # the measured rate jitters every frame; a mean of the last 240 intervals moves by a few
            # hundredths, so 5 % (at least 0.5 Hz) is the same rule as before and is rarely met
            threshold = max(0.5, SAMPLE_HZ_TOLERANCE * self.meta.sample_hz)
            if abs(float(sample_hz) - self.meta.sample_hz) >= threshold:
                self.meta.sample_hz = float(sample_hz)
                self._meta_dirty = True
        if not self._meta_dirty:
            return
        if not self.frame_writes:
            # The frame loop's half only: the writer thread owns every file write on this path, and
            # it is awake at least every half second (`_writer_main`), so the change reaches the
            # disk within 0.5 s of the interval expiring. Counted, so a rig report can say the
            # deferral was in force on a drive instead of inferring it from the gaps.
            self._meta_deferred += 1
            return
        self._write_pending_meta(force=True)

    def _write_pending_meta(self, *, force: bool = False) -> bool:
        """Write `session.json` if the record's metadata is dirty and the interval has passed.

        The **only** caller on the app's path is the writer thread (`_writer_main`, once per loop
        iteration: at least every half second, and after every batch). `force=True` is the library
        caller's synchronous half of `update_from_source`, which has no frame loop to protect.

        Why it is here and not in the frame path is measured in `update_from_source`'s docstring: on
        the rig's own rule ("no frame may cost a file write") the frame thread wrote a real drive's
        `session.json` about six times a minute, and every one of those writes is a disk and another
        process's handle away from being a hole in the drive. The cost of each write is kept —
        `recorder_stats.meta_write_ms` / `max_meta_write_ms` — so the next rig check reads the number
        instead of inferring it from a hole.
        """
        if not self._meta_dirty:
            return False
        now = time.monotonic()
        if not force and now - self._meta_written_at < META_WRITE_MIN_S:
            return False
        started = time.perf_counter()
        try:
            self.folder.write_meta()
        except OSError:                    # a full disk, a locked file: the next lap writes it
            return False
        elapsed_ms = (time.perf_counter() - started) * 1e3
        self._meta_writes += 1
        self._meta_write_ms.append(round(elapsed_ms, 1))
        if elapsed_ms > self._meta_write_high_ms:
            self._meta_write_high_ms = elapsed_ms
        self._meta_dirty = False
        self._meta_written_at = now
        return True

    def effective_channels(self) -> dict:
        """`channels.json` that agrees with the data (CONTRACT §3): a column that never held a value
        is recorded as unavailable, whatever the adapter claimed before the first frame."""
        channels = dict(self._channels)
        # present == it held a value at least once. A prior of "present" is never enough.
        channels["channels"] = {name: (name in self._observed) for name in CANONICAL_COLUMNS[1:]}
        return channels

    def stats(self) -> dict[str, Any]:
        """What the queue did: the frame thread's own measure of whether the split works."""
        writes = sorted(self._lap_write_ms)
        out: dict[str, Any] = {"rows": self._rows_total,
                               "pending_high_water": self._pending.high_water,
                               "producer_blocked_s": self._pending.blocked_s,
                               "producer_blocks": self._pending.blocks,
                               # A11b: if one of these ever approaches the queue's time budget, the
                               # queue is too small — and the number travels with the session
                               "lap_write_ms": [round(ms, 1) for ms in self._lap_write_ms],
                               "max_lap_write_ms": round(writes[-1], 1) if writes else 0.0,
                               # the drive's own holes: the rig's 0.89 s gap at 296 km/h
                               # travelled as `updates_missed` 0.2 %, which cannot say *when* or *how
                               # long*. These say it per drive, so the next rig check names the stall
                               # instead of inferring it from the car's distance.
                               # rig 2026-12-06: the metadata writes, which are the *writer's*
                               # on the app's path. A drive whose `meta_deferred` is 0 had no frame
                               # that adopted anything; a drive whose `max_meta_write_ms` is large had a
                               # slow `session.json`, and on this build that slow write is the writer
                               # thread's and not a hole in the drive.
                               "meta_writes": self._meta_writes,
                               "meta_write_ms": list(self._meta_write_ms),
                               "max_meta_write_ms": round(self._meta_write_high_ms, 1),
                               "meta_deferred": self._meta_deferred,
                               #: v0.3.34 (the rig's §7): the live refresh — how many `session.json`
                               #: writes the drive spent keeping its own block current between two
                               #: lines, and the worst of them. A kill loses at most this interval.
                               "live_stats_writes": self._live_stats_writes,
                               "live_stats_every_s": LIVE_STATS_MIN_S,
                               "max_live_stats_write_ms": round(self._live_stats_high_ms, 1),
                               "max_row_gap_s": round(self._row_gap_high_s, 3),
                               "row_gaps_over_100ms": self._row_gaps_over,
                               # ...and the whole of it: the time the drive spent unsampled. A row
                               # that was lost outside one of these holes is a bug in this file, and
                               # `tests/test_frame_gap.py` asserts exactly that. On a machine that
                               # deschedules the loop the holes are the machine's, and they are now
                               # counted rather than inferred from the car's distance.
                               "row_gap_total_s": round(self._row_gap_total_s, 3)}
        if not self.stream:
            # the durability numbers: one block per BLOCK_S, and the worst number of rows that were
            # in the process but not yet in a written block (the kill window, in rows)
            out.update({"block_s": BLOCK_S, "block_rows": BLOCK_ROWS,
                        "blocks": self._blocks_written,
                        "rows_unsaved_high_water": self._rows_unsaved_high,
                        "block_idle_flush_s": BLOCK_IDLE_FLUSH_S,
                        "record_bytes": self._record_bytes})
        # G56: which arm this drive was, how long a page could have been stale, and what released the
        # worker. The rig's report reads these out of `session.json` instead of inferring them from
        # the timing of a freeze.
        out.update({"after_work": self.worker_policy,
                    "after_work_laps": self._after_work_laps,
                    "after_work_runs": self._after_work_runs,
                    "after_work_pending": len(self._worker_laps),
                    "after_work_deferred_s": round(self._deferred_high_s, 1),
                    # `pit`/`paused`/`end` = what let it run; `unknown` = the source cannot report pit
                    # state, so only the session end will (`vehicle_state`)
                    "after_work_gate": self._after_work_gate,
                    # §16 N2: writer updates that became no row at all — the poll rate's own proof
                    "updates_missed": self._updates_missed,
                    # ...and which of the four shapes each of them was (v0.3.31). The rig's 209 on a
                    # quiet drive is `frame` if the loop was blocked for one write at a time, `hole`
                    # if it was blocked for longer than 100 ms, `after_pause` if the game's counter
                    # advanced faster than this loop asked while it was paused, and `seam` if it
                    # happens at a lap line. One number could not tell them apart; these four can.
                    "updates_missed_split": dict(self._updates_missed_split),
                    "updates_missed_largest": self._updates_missed_largest,
                    # ...and the worst run **in each bucket**, with the row it was on (v0.3.32).
                    # The rig's 2026-12-08 question was "what was the run of 50?", and the answer has
                    # to be in the block: a `frame` run of 50 is a stalled loop, a `seam` run of 50 is
                    # a lap line, an `after_pause` run of 50 is a pause the loop was not asking
                    # through, and they are not the same fault. `updates_missed_worst` is the single
                    # worst row of the drive, `lap`/`t_s`/`lap_dist_m` say where, and `gap_s` is the
                    # producer's own arrival gap before it (the number that decides `hole`).
                    "updates_missed_largest_split": dict(self._updates_missed_largest_split),
                    "updates_missed_worst": dict(self._updates_missed_worst),
                    # the number to compare two drives by: a drive three times as long may lose three
                    # times as many rows without anything being worse. Rounded to two decimals, and
                    # 0.0 for a drive with no rows (there is no rate without a denominator).
                    "updates_missed_per_1000_rows": (round(1000.0 * self._updates_missed /
                                                            self._rows_total, 2)
                                                     if self._rows_total else 0.0),
                    # G56, rig 2026-12-06: which interpreter the after-work was started with. The
                    # rig's freeze was a *window*, so the drive's own record has to say that the
                    # worker was not started through the venv launcher — a number the next rig check
                    # can read, not a claim this file makes. The three names only: the plan's `argv`
                    # and `env` are the child's, and a copy of the environment has no business in a
                    # session record. `None` = no worker was ever spawned.
                    "worker_interpreter": (None if self.last_spawn is None else
                                           {key: self.last_spawn.get(key)
                                            for key in ("executable", "why", "launcher")})})
        return out

    def _note_missed(self, missed: int, evidence: dict, boundary: bool,
                     gap: float | None, row: dict | None = None) -> None:
        """File one row's missing writer updates under the shape that row proves (v0.3.31).

        The four shapes are the ones `docs/reference/row-gaps-and-the-simhub-rate.md` §4/§4c defines,
        in the order that decides between them, because a row can only be one:

        * `seam` — this row opens a lap (`boundary`): at the line the recorder does its own work, and
          a miss there is the crossing's, not the drive's;
        * `after_pause` — the row carries `paused_frames`, so a run of paused frames was folded into
          it. **What this bucket means, exactly** (v0.3.32 — the rig read 74 on 2026-12-08 where
          v0.3.31 expected ≈0): `paused_frames` counts the dropped frames this loop *saw*, and
          `seq_delta` counts the writer updates the **game** made. When the loop asks less often than
          the game writes — which is what a pause does, because a paused loop backs off — one read
          returns one frame carrying many updates, so `paused_frames` is 1 and `seq_delta` is 51. The
          remainder is filed here, and it is **not a lost row**: the rows the pause hid were not
          wanted. It is the measure of how far the loop backed off during the pause, which is worth
          knowing and is not the same thing as a fault;
        * `hole` — the row followed a hole longer than `ROW_GAP_WARN_S` on the producer's own clock,
          so the loop was not asking for at least a tenth of a second;
        * `frame` — neither: the row arrived on time and the counter had still advanced by two. This
          is the "the loop was blocked for one write" shape (26 ms at 37.7 Hz) and the "the source
          skipped an update of its own" shape, which the rows cannot tell apart.

        **The worst run per bucket is kept, with its row** (v0.3.32): `updates_missed_largest`
        alone could not say whether the rig's 50 was a single slip or a pause, and the two mean opposite
        things (a slip is the loop; a pause is the game). Cost: only rows that missed something reach
        here, so a clean drive pays nothing.
        """
        self._updates_missed += missed
        if missed > self._updates_missed_largest:
            self._updates_missed_largest = missed
        if boundary:
            key = "seam"
        elif int(evidence.get("paused_frames") or 0) > 0:
            key = "after_pause"
        elif gap is not None and gap > ROW_GAP_WARN_S:
            key = "hole"
        else:
            key = "frame"
        self._updates_missed_split[key] += missed
        if missed > self._updates_missed_largest_split.get(key, 0):
            self._updates_missed_largest_split[key] = missed
            self._updates_missed_worst = {
                "run": missed, "bucket": key,
                # where: the row's own columns, so the rig can open the lap and read the metres
                # around it instead of being told a number and a bucket
                "lap": (row or {}).get("lap"),
                "t_s": (row or {}).get("t_s"),
                "lap_dist_m": (row or {}).get("lap_dist_m"),
                # what decided the bucket, on the row itself
                "gap_s": (round(gap, 3) if isinstance(gap, (int, float)) else None),
                "paused_frames": evidence.get("paused_frames"),
                "seq_delta": evidence.get("seq_delta"),
                "boundary": bool(boundary),
            }

    # -- internals ----------------------------------------------------------------------
    def _block_span(self) -> float:
        """How much driving time the block being filled already covers."""
        if not self._block:
            return 0.0
        first = self._block[0].get("t_s")
        last = self._block[-1].get("t_s")
        if first is None or last is None:
            return 0.0
        return float(last) - float(first)

    def _queue_block(self) -> None:
        """Hand the block being filled to the writer. A row is immutable once it is built."""
        job = self._take_block()
        if job is not None:
            self._pending.put(job)

    def _take_block(self) -> tuple | None:
        """The block being filled, with the lap number it belongs to — or `None` if it is empty.

        The number travels *with* the block: the writer thread can take a block while the frame
        thread is between two laps (the pause rule), and `_block_number` moves at the line.
        """
        with self._block_lock:
            if not self._block:
                return None
            block, self._block = self._block, []
            self._block_last_add = None
            return ("block", self._block_number, block)

    def _take_stale_block(self, now: float) -> tuple | None:
        """The writer thread's timer: put the block being filled on the disk when no frame has come.

        The rig's kill test, 2026-12-04: *"The 31 lost rows were from before a 10-minute pause, so a
        part-filled block is not written while the game is paused."* A block is handed to the writer
        when the next frame arrives, and no frame arrives while the game is paused — so the rows sat
        in memory, correct and unsaved, for as long as the driver stayed in the menu. This is the
        same work the frame path already does (a hand-over, one `put`), done by the writer thread
        that is awake anyway, and never in the frame path.
        """
        if self.stream:
            return None
        with self._block_lock:
            last = self._block_last_add
            if last is None or not self._block or now - last < BLOCK_IDLE_FLUSH_S:
                return None
        return self._take_block()

    def vehicle_state(self, *, in_pit: bool | None, paused: bool | None) -> None:
        """The game's own word on the car: in the pit lane, paused, or neither (G56, rig 2026-12-05).

        This replaced a distance-and-speed inference (`_in_pit_lane`, deleted) that called the
        Nordschleife's slow corner at ~630 m — 67–72 km/h, inside 5 % of the lap — "the pit lane",
        ran a 2.2 MB compaction on the HDD the game streams from, and stalled the game for 2.4–3.3 s
        in every lap. The driver's rule is the first one in this project: *nothing Sim Coach does may
        slow or stop the game.* So the only authority is what the source reports, and `None` means
        **this source cannot say** — not "no":

        * `paused=True` → the game is not running the car, the after-work may go;
        * `in_pit=True` → the car is in the pit lane, the after-work may go;
        * `in_pit=False, paused=False` → on track: it waits, whatever the speed or the distance;
        * `None` (replay, synthetic, a SimHub bridge with no pit channel, a test adapter) → it waits
          until the session ends. A slower page is always the right trade, and the page is never
          wrong: a lap's record and its name are on disk at the line, and a reader without the facts
          works them out itself, once.

        Two attribute writes a frame, from the recorder's own thread, under the service's lock: the
        frame path may not grow for this, and on the rig it is asked once per frame *because* a
        paused game stops publishing rows while the writer thread keeps asking the gate.
        """
        self._in_pit = None if in_pit is None else bool(in_pit)
        self._paused = None if paused is None else bool(paused)

    def _may_run_after_work(self) -> tuple[bool, str]:
        """`(may it run, why)` — from the game's state alone. No distance, no speed, no silence.

        The second value is what travels in `recorder_stats.after_work_gate` when it does run
        (`"pit"`, `"paused"`, or `"end"` set in `close()`). When it does not, the reason is `"on-track"`
        for a source that reports the car is being driven and `"unknown"` for one that cannot report
        the pit lane at all — the two are different failures and the rig's log should be able to tell
        them apart.
        """
        if self._paused is True:
            return True, "paused"
        if self._in_pit is True:
            return True, "pit"
        if self._in_pit is None:
            return False, "unknown"        # this source cannot say, so only the session end may
        return False, "on-track"

    def _ends_short_of_line(self, last: dict, first_of_next: dict) -> bool:
        """Did the lap closing between these two rows stop before the line (rig 2026-12-18)?

        `laps.classify.ends_short_of_line` with this drive's lap length: the layout's own where the
        finish is not the start, else the track's, else what the session's crossings measured. The
        drive of 2026-12-18 02:47 is the case: the car put back in the pit box at 12,501 m of 25,389 m
        while it still rolled at 20 km/h, and the half lap written `timed` and valid at 238 s.
        """
        length = (self.meta.lap_length_m if self.meta.lap_length_m > 0
                  else (self.meta.track_length_m or self._rule.observed_length_m))
        return ends_short_of_line(last, first_of_next, length)

    def _queue_lap(self, *, final: bool, ends_in_restart: bool = False,
                   ends_short: bool = False) -> None:
        rows, self._rows_in_lap = self._rows_in_lap, []
        if len(rows) < 2:
            return
        self._lap_count += 1
        # CONTRACT §6 needs a length only to decide whether the final lap completed. A session that
        # opened while the game was paused stores 0.0 (§16, measured), and the furthest distance so
        # far is not a length: mid out-lap it is a fraction of one, and 0.95 of a fraction calls a
        # killed out lap complete. The session's own crossings measure it; before the first one the
        # length is unknown, and `classify` then never claims the lap completed.
        length = self.meta.track_length_m or self._rule.observed_length_m
        # classify() and summarise_conditions() are O(rows) over the whole lap: writer work.
        self._pending.put(("lap", self._lap_count, rows, self._lap_count == 1, final, length,
                           ends_in_restart, ends_short))

    # -- writer thread ------------------------------------------------------------------
    def _writer_main(self) -> None:
        writer = self._raw
        rows_since_flush = 0
        last_flush = time.monotonic()
        record: RecordWriter | None = None
        number_open = 0
        try:
            if writer is not None:
                header = io.StringIO()
                csv.writer(header).writerow(RAW_ALL_COLUMNS)  # the bytes the frame path would write
                writer.write(header.getvalue())
            while True:
                batch = self._pending.take(0.5, BATCH_MAX if self.stream else BLOCK_BATCH_MAX)
                # the metadata a frame adopted is the **writer's** write (rig 2026-12-06). This
                # thread wakes at least once per half second (`take(0.5)`), so nothing a frame adopts
                # waits longer than that, and `META_WRITE_MIN_S` still governs how often it becomes a
                # file. Both branches below need it: an empty batch is a pause, which is exactly when
                # a reader is likely to be looking at the folder.
                self._write_pending_meta()
                self._write_live_stats()
                if not batch:
                    if writer is not None and rows_since_flush and time.monotonic() - last_flush > FLUSH_EVERY_S:
                        self._flush(writer)               # the 10 s half of the §5 schedule
                        rows_since_flush = 0
                        last_flush = time.monotonic()
                    # G56: the block being filled goes to the disk on a timer, not only when the
                    # next frame arrives. This is the one that catches a pause (the rig's kill test
                    # lost rows that had been recorded ten minutes earlier, just before a pause).
                    stale = self._take_stale_block(time.monotonic())
                    if stale is not None:
                        record, number_open = self._write_block(stale, record, number_open)
                        # ...and the record's own buffer with it: `RecordWriter.add` keeps a block
                        # until its next boundary, so a hand-over alone would leave the rows in the
                        # process — which is exactly the loss this timer exists to stop.
                        record.write()
                    if self._pending.finished() and self._pending.depth() == 0:
                        if record is not None:
                            self._retire_record(record, number_open, keep=True)
                            record, number_open = None, 0
                        return
                    self._maybe_spawn_worker()
                    continue
                for job in batch:
                    kind = job[0]
                    if kind == "row":
                        if writer is not None:
                            writer.write(job[1])
                            rows_since_flush += 1
                            #: the stream shape counts its rows too, so `_write_live_stats` can tell
                            #: whether anything has moved since the last refresh (v0.3.34)
                            self._rows_saved += 1
                            if (rows_since_flush >= FLUSH_EVERY_ROWS
                                    or time.monotonic() - last_flush > FLUSH_EVERY_S):
                                self._flush(writer)       # the 600 row half of the §5 schedule
                                rows_since_flush = 0
                                last_flush = time.monotonic()
                    elif kind == "block":
                        record, number_open = self._write_block(job, record, number_open)
                    elif kind == "lap":
                        if writer is not None:
                            # the lap's rows are in raw.csv.gz before session.json names the lap
                            self._flush(writer)
                            rows_since_flush = 0
                            last_flush = time.monotonic()
                        if record is not None:
                            self._retire_record(record, number_open, keep=job[1] == number_open)
                            record, number_open = None, 0
                        self._write_lap(*job[1:])
                    else:                             # "finalise"
                        if record is not None:
                            self._retire_record(record, number_open, keep=True)
                            record, number_open = None, 0
                        self._finalise(job[1], job[2])
                        return
                self._maybe_spawn_worker()
        except BaseException as exc:                   # surface it in add()/close()
            self._writer_error = exc
            try:
                if writer is not None:
                    writer.close()
            except Exception:
                pass
            if record is not None:
                try:
                    record.close()
                except Exception:
                    pass

    def _write_block(self, job: tuple, record: RecordWriter | None,
                     number_open: int) -> tuple[RecordWriter, int]:
        """Write one handed-over block into its lap's record, opening or retiring as needed."""
        if record is None or job[1] != number_open:
            previous = record
            record, number_open = self._open_record(job[1]), job[1]
            if previous is not None:
                self._retire_record(previous, number_open, keep=True)
        for row in job[2]:
            record.add(row)
        self._rows_saved += len(job[2])
        return record, number_open

    def _open_record(self, number: int) -> RecordWriter:
        """The lap's record, created by the writer thread when its first block arrives."""
        return RecordWriter(lap_record_path(self.folder.lap_path(number)), LAP_COLUMNS)

    def _retire_record(self, record: RecordWriter, number: int, *, keep: bool) -> None:
        """Close a lap's record; a fragment that never became a lap is removed again."""
        info = record.close()
        self._blocks_written += info["blocks"]
        self._record_bytes += info["bytes"]
        if not keep:
            try:
                record.path.unlink()
            except OSError:                     # pragma: no cover - nothing else to do
                pass

    def _flush(self, writer: GzipTextWriter) -> None:
        writer.flush()
        self.folder.write_meta()
        # §3: the map must agree with the data, and it has to be true while the session is open so
        # that `check` on a recording session does not call real channels absent
        self.folder.write_channels(self.effective_channels())

    def _write_lap(self, number: int, rows: list[dict], is_first: bool, is_final: bool,
                   length: float, ends_in_restart: bool = False, ends_short: bool = False) -> None:
        # A11b: how long a lap file actually took to write. The number travels in `recorder_stats`
        # instead of being inferred, and it is the measurement that says whether the queue is sized
        # right on the rig (bytes/row and disk speed are not the same machine here and there).
        _started = time.perf_counter()
        try:
            return self._write_lap_inner(number, rows, is_first, is_final, length, ends_in_restart,
                                         ends_short)
        finally:
            self._lap_write_ms.append((time.perf_counter() - _started) * 1000.0)
            if self.stream:
                # the rig's design (§3 B, 2026-12-03): the work once, when the lap is saved — outside
                # the lap-file timing above, because it is not part of writing the file
                self._keep_facts(number, length)
            else:
                # the rig's 2026-12-04 addition: the facts, the compaction and the lap's stored line
                # are the worker's work, in its own process, at idle priority — never the recorder's
                self._worker_laps.append(number)
                self._after_work_laps += 1
            # G56, the rig's kill test (2026-12-05): "after a kill `recorder_stats` is empty, so the
            # arm's after-work counts were lost." The whole block goes into `session.json` here, on
            # the writer thread, at every lap — the same write that names the lap, so a lap boundary
            # costs no extra write and the frame path is untouched. A lap is never shorter than
            # `META_WRITE_MIN_S`, so this cannot become a per-frame write; the lap's name has to be
            # in the file at the line in any case, interval or not.
            self.meta.recorder_stats = dict(self.stats())
            self.folder.write_meta()
            self.laps_written = len(self.meta.laps)
            self._meta_written_at = time.monotonic()
            #: a lap boundary already carried the block: the live refresh starts its 15 s from here,
            #: so a line is never followed by a second write of the same numbers (v0.3.34)
            self._live_stats_at = self._meta_written_at
            self._live_stats_rows = self._rows_saved
            if not self.stream:
                self._maybe_spawn_worker()

    def _write_lap_text(self, path: Path, text: str) -> None:
        """Write one lap's text file atomically, under a tmp name nobody else can be using.

        **The rig's Windows suite failed here** (2026-12-05): `RuntimeError: writer:
        FileNotFoundError ... laps/lap_001.csv.tmp`, raised by the writer thread and re-raised by
        `close()`, which ended the session. The tmp name was a **fixed** `*.tmp`, and this was the last
        fixed one in the tree — `core.session.write_json_atomic`, `core.verdicts`, `laps.columns` and
        `ingest.recover` all carry the pid and the thread id, for the reason that file states in full:
        a fixed name is a name a second writer, a repairer, a converter or a cleaner can take, replace
        or delete, and `_replace_with_retry`'s fallback then raises FileNotFoundError reading a tmp
        that is no longer there.

        So: the name is this process's and this thread's; the lap's directory is created first (a
        folder cleaned under a running writer must cost a retry, not the session); and a tmp that goes
        away under the write is written again **once**, from the text still in memory.
        """
        tmp = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
        path.parent.mkdir(parents=True, exist_ok=True)
        for attempt in (0, 1):
            with tmp.open("w", encoding="utf-8", newline="") as handle:
                handle.write(text)
                handle.flush()
            try:
                _replace_with_retry(tmp, path)
                return
            except FileNotFoundError:
                if attempt:                # a second failure is a lost lap, and it must be loud
                    raise

    def _keep_facts(self, number: int, length: float) -> None:
        """Work this lap's facts out now and keep them, on the writer thread (`laps.facts`).

        Only for a drive written in the v0.3.23 shape (`stream=True`): the record's facts are the
        worker's work, in another process, because doing it here is exactly the 1.1 s at the line the
        rig measured. Never fatal: a store that cannot be written is a slow page, never a lost lap.
        """
        try:
            from laps import facts

            facts.write(self.folder.lap_csv_path(number), lap=number, declared_m=float(length))
        except Exception:                  # a read-only install, a full disk: the page still answers
            pass

    def _write_lap_inner(self, number: int, rows: list[dict], is_first: bool, is_final: bool,
                         length: float, ends_in_restart: bool = False,
                         ends_short: bool = False) -> None:
        # G45: the wall clock this lap ended on, stamped where the lap file is about to be written —
        # the same moment (and the same second or two of writer delay) the lap file's own save time
        # carries, so a drive recorded from now on and a drive recorded before this field existed are
        # timed on one clock. `t_s` restarts at 0 in every lap file and `date_utc` + the summed lap
        # times drifts by hours, so without this nothing on disk says when a lap was driven, and two
        # windows of one drive cannot be told from two drives (G45).
        ended_utc = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        # `length` is captured on the frame thread when the lap closes (see `_queue_lap`): before the
        # game has reported one it is what this session's crossings measured, not a partial distance
        lap_type, valid, time_s = classify(rows, length, is_first=is_first, is_final=is_final)
        self._tell_finished(number, lap_type, valid, time_s, "", settled=False)
        # E3: the *reason* is decided now, while this lap is the newest thing on disk, and not at
        # close of the session — that is what makes the page say "invalid – crashed, restarted" a
        # second after the lap ended instead of at the end of the drive. `classify_lap` runs on the
        # writer thread over rows the writer already holds; `classify()` above is the same cost.
        verdict = classify_lap(
            rows, number=number, track_length_m=length, lap_length_m=self.meta.lap_length_m,
            is_first=is_first, is_final=is_final,
            previous_reason=self._previous_reason, ends_in_restart=ends_in_restart)
        self._previous_reason = verdict.reason
        if verdict.readable:
            # item 8: a pit-entry lap is `in` and a pit-exit lap is `out` whatever the game's flag
            # said — the classifier decides type, validity and reason together, and `time_s` stays
            # the pause-corrected one `classify()` just measured
            lap_type, valid = verdict.type, verdict.valid
        if ends_short and lap_type == "timed":
            # rig 2026-12-18: the lap stopped before the line (`_ends_short_of_line`), so it is the
            # in-lap the reader shows, not a timed lap. The game's own verdict (`valid`) is kept.
            lap_type = "in"
            self._short_laps.add(number)
        if lap_type == "link" and self.meta.lap_length_m <= 0:
            # the finish is not the start on this layout: a timed lap ends where this stretch began
            self.meta.lap_length_m = float(verdict.evidence["link"]["finish_m"])
        if self.stream:
            # N5: the lap verdict is written into every row of the lap.
            flag = "1" if valid else "0"
            for row in rows:
                row["lap_valid"] = int(flag)
            path = self.folder.lap_csv_path(number)      # the *text* file, not the record
            base = float(rows[0].get("t_s") or 0.0)
            buf = io.StringIO()
            out = csv.writer(buf)
            out.writerow(LAP_COLUMNS)
            for row in rows:
                # CONTRACT §2: t_s in a lap file is time since that lap started, so it starts at 0
                out.writerow([
                    format_value(c, (float(row["t_s"]) - base) if c == "t_s" and row.get("t_s") is not None
                                  else row.get(c))
                    for c in LAP_COLUMNS
                ])
            self._write_lap_text(path, buf.getvalue())     # laps/ never shows a torn lap file
            _write_lap_columns(path)
        self.meta.laps.append(
            LapSummary(
                number=number,
                time_s=time_s,
                sector_times_s=[],
                valid=valid,
                type=lap_type,
                conditions=summarise_conditions(rows),
                reason=verdict.reason,
                ended_utc=ended_utc,
            )
        )
        self._tell_finished(number, lap_type, valid, time_s, verdict.reason or "", settled=True)
        # `session.json` is written once per lap, by `_write_lap`'s `finally`, *with* the fresh
        # `recorder_stats`: the lap's name and the arm's counts reach the disk in one write, so a kill
        # a second later still says which arm the drive was (G56, rig 2026-12-05).

    def _tell_finished(self, number: int, lap_type: str, valid: bool, time_s: float | None, reason: str,
                       *, settled: bool) -> None:
        """Say which lap was finished and how long it took, for the voice that reads it out.

        Twice a lap: at once with the game's own flag, some milliseconds after the line, and again when the
        whole lap has been judged (`settled`), a quarter of a second to a second later. The two times
        beside it are those of the valid laps before: the best and the latest.
        """
        before = [float(lap.time_s) for lap in self.meta.laps
                  if lap.number != number and lap.type == "timed" and lap.valid and lap.time_s]
        self.finished = {"n": int(number), "type": lap_type, "valid": bool(valid),
                         "time_s": None if time_s is None else float(time_s), "reason": reason,
                         "settled": settled, "best_s": min(before) if before else None,
                         "previous_s": before[-1] if before else None}

    def _finalise(self, channels: dict, observed: set[str]) -> None:
        if self._raw is not None:
            self._raw.close()
        self.meta.warnings.extend(_warnings(self._lap_count, channels))
        self.folder.write_meta()
        channels["channels"] = {name: (name in observed) for name in CANONICAL_COLUMNS[1:]}
        self.folder.write_channels(channels)

    # -- the facts worker (a separate process; the recorder never waits for it) ----------
    def _maybe_spawn_worker(self) -> None:
        """Start the after-work if a lap is waiting, none is running, and **the game says it may**.

        Called from the writer thread (after every batch of jobs, and every half second while the
        queue is empty), so a deferral costs a boolean and the car is noticed as soon as the game
        reports the pit lane or a pause. Never blocks, never waits for the child.

        The release is `_may_run_after_work()` and nothing else (G56, rig 2026-12-05): the whole of
        v0.3.25's distance/speed/pit-window inference is gone, because on the Nordschleife it called
        the slow corner at ~630 m "the pit lane" and the worker ran 11–12 s after every line with the
        car on track. `SIMCOACH_FACTS_WORKER=now` is the only way past the gate, and it exists to be
        measured, not to be used.
        """
        if not self.worker_enabled:
            return
        self._reap_worker()
        if not self._worker_laps:
            return
        if self._worker is not None:                   # one at a time: it finishes the laps it was
            return                                     # given, and the next is started after it
        may_run, why = self._may_run_after_work()
        if self.worker_policy != "now" and not may_run:
            # the car is being driven, or this source cannot say: the work waits. A page that needs
            # it builds it itself, and the record it needs is already on disk.
            now = time.monotonic()
            if self._deferred_since is None:
                self._deferred_since = now
            self._deferred_high_s = max(self._deferred_high_s, now - self._deferred_since)
            return
        self._deferred_since = None
        self._after_work_gate = "now" if self.worker_policy == "now" else why
        self._spawn_worker(lap=self._worker_laps[0])

    def _reap_worker(self) -> None:
        """Book-keep a worker that has exited: its lap is done, or it died on it.

        A lap the worker could not do is *not* retried for ever: its facts are an accelerator, a
        page that needs them works them out, and `close()` sweeps the whole folder once at the end
        of the session whatever happened in between.
        """
        worker = self._worker
        if worker is None or worker.poll() is None:
            return
        pid = int(getattr(worker, "pid", 0) or 0)
        self._worker = None
        lap, self._worker_lap = self._worker_lap, None
        if lap is not None:
            if lap in self._worker_laps:
                self._worker_laps.remove(lap)
            self._after_work_runs += 1
            # ...and `after_work_runs` must reach the disk when the run *ends*: the rig's kill
            # test read `after_work_runs: 0` after the worker had finished its lap at the pause. This
            # is the writer thread, the car is off track, and it is one `session.json`.
            self._write_stats_now()
        if pid:
            self._note_priority_report(pid)

    def _write_live_stats(self) -> bool:
        """Refresh `recorder_stats` in the live `session.json` while the car is still driving.

        The rig's §7: the native window was killed mid-lap and its file had last been written **31 s
        earlier**, with no `rows` in the block at all — because the block's only writers were the lap
        close, the after-work's gate and the reaped worker, and a lap on the Nordschleife is minutes.
        Whatever the file did not carry, the kill lost and the repair had to derive from the rows.

        So the writer thread refreshes it at most once per `LIVE_STATS_MIN_S`, and **only when a row
        has reached a written block since the last time** — a paused car, a car in the pit box and a
        session waiting for its first frame write nothing at all, which is the difference between
        this and a timer that rewrites an unchanging file four times a minute for an hour.

        On the writer thread by construction: `_writer_main` is its only caller, so no frame ever
        waits on this disk (`update_from_source`'s docstring is where that rule was measured).
        Returns whether it wrote, which is what the tests read.
        """
        now = time.monotonic()
        if now - self._live_stats_at < LIVE_STATS_MIN_S:
            return False
        if self._rows_saved <= self._live_stats_rows:
            return False
        started = time.perf_counter()
        self._write_stats_now()
        elapsed_ms = (time.perf_counter() - started) * 1e3
        self._live_stats_at = now
        self._live_stats_rows = self._rows_saved
        self._live_stats_writes += 1
        if elapsed_ms > self._live_stats_high_ms:
            self._live_stats_high_ms = elapsed_ms
        return True

    def _write_stats_now(self) -> None:
        """Put `recorder_stats` in `session.json` at a moment that is not a lap boundary.

        The block used to be written at each lap close only, so everything that happens *between*
        laps — and the after-work only ever runs between laps — was invisible to a kill (rig
        2026-12-05: `after_work_gate` null, `after_work_runs` 0, although the worker ran at the
        pause). The two callers are the moment the gate opens and the moment the worker is reaped,
        both on the writer thread, both while the car is off track. A failed write costs the numbers,
        never the lap: the same rule as `_flush`.
        """
        try:
            self.meta.recorder_stats = dict(self.stats())
            self.folder.write_meta()
            self._meta_written_at = time.monotonic()
        except OSError:                    # a full disk, a locked file: the next lap writes it
            pass

    def _note_priority_report(self, pid: int) -> None:
        """Put the child's own sentence about its priority into `warnings` when it fell short.

        The child is started with no pipe (a pipe nobody drains can block it for ever), so the one
        thing the recorder has to hear — "background mode did not take, and here is the error" —
        arrives as a file named by the child's pid. Read here, after `poll()` says the child has
        exited, on the writer thread: never in the frame path, never a wait.
        """
        try:
            from ingest.facts_worker import priority_line, read_priority_report

            report = read_priority_report(pid)
        except Exception:                              # pragma: no cover - diagnostics only
            return
        if report:
            self.meta.warnings.append(priority_line(report))

    def _spawn_worker(self, lap: int | None = None) -> None:
        """Start `ingest.facts_worker` on this folder: compact the records, write their facts.

        The whole point of the split (rig 2026-12-04): *"Building the facts 'at low priority' in a
        thread of the same Python process still shares the interpreter lock with the recording loop.
        Put that work where it cannot delay a frame."* So it is a second process, at idle priority,
        detached from this one: no pipe to read, no `wait()`, no `join()`, and a failure inside it can
        only mean a slower page — never a lost lap, which is already on disk in the record.
        """
        if not self.worker_enabled:
            return
        self._reap_worker()
        if self._worker is not None:
            return
        root = Path(__file__).resolve().parent.parent
        kwargs: dict[str, Any] = {"cwd": str(root), "stdin": subprocess.DEVNULL,
                                  "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                                  "close_fds": True}
        extra: list[str] = []
        if lap is not None:
            # one lap per spawn: the compaction of one record is a bounded burst (a few megabytes),
            # so the child can never still be working when the car leaves the box. `close()` asks
            # for no lap, which is the sweep of every lap still owed.
            extra = ["--lap", str(int(lap))]
        # G56, rig 2026-12-06 — the release's first item, and the correction of two releases of "disk
        # contention". `sys.executable` in a venv is the **launcher**, and
        # `CREATE_NO_WINDOW | DETACHED_PROCESS` stop at it: the real `python.exe` it starts got a fresh
        # console window, which took the foreground, and AMS2 paused itself — every freeze the rig
        # ever recorded carries `paused_frames`. `core.no_window` starts the real interpreter with
        # these same flags (L22) and names the venv in the child's environment; the flags themselves
        # live there now, in one place, so this spawn and `core.warm.spawn_worker` cannot drift.
        # `IDLE_PRIORITY_CLASS` is still the **CPU** half only — it says nothing about the disk or the
        # memory priority, and that is the half v0.3.24 was missing on an HDD shared with the game.
        # The child finishes the job with `SetPriorityClass(..., PROCESS_MODE_BACKGROUND_BEGIN)` as
        # its first act (`ingest/facts_worker.py:_go_idle`), so a child that fails to raise itself is
        # still at idle CPU, never at normal.
        try:
            plan = no_window.launch("ingest.facts_worker", self.folder.root, *extra)
            self.last_spawn = plan
            self._worker = subprocess.Popen(plan["argv"], env=plan["env"],
                                            creationflags=plan["creationflags"], **kwargs)
        except OSError as exc:                         # no interpreter, no permission: slow pages
            self._worker = None
            self.meta.warnings.append(f"facts_worker:{type(exc).__name__}")
        else:
            self._worker_lap = lap


#: G56, rig 2026-12-05: `_in_pit_lane(speed, distance, length)` stood here — `laps.classify`'s pit
#: window (5 % of the lap of the line, ≤ 80 km/h) — and was the after-work's licence to run. On the
#: Nordschleife 5 % is 1,270 m and the slow corner at ~630 m is taken at 67–72 km/h, so the worker
#: ran 11–12 s after every lap line with the car on track, and the game stalled 2.4–3.3 s in every
#: lap. It is **deleted, not corrected**: the pit lane is the game's to report (`SourceStatus.in_pit`)
#: and no arrangement of our own thresholds may stand in for it. `test_g56_deferral.py` pins the
#: corner that used to trip it.


def _warnings(lap_count: int, channels: dict) -> list[str]:
    warnings: list[str] = []
    if lap_count == 0:
        warnings.append("no_complete_lap")
    for name, present in channels.get("channels", {}).items():
        if not present:
            warnings.append(f"channel_unavailable:{name}")
    return warnings


def _write_lap_columns(path: str | Path) -> None:
    """Write a lap's binary column store beside its CSV — the *old* format, rebuilt from text.

    A drive `ingest.recover` rebuilds from a stream keeps the shape it had: a text lap file and its
    store. Nothing records this any more (a recorded lap *is* a record), but a recovered old folder
    must still open in every reader that was written for it.
    """
    from laps import columns as lap_columns

    try:
        lap_columns.write(Path(path))
    except Exception:                       # noqa: BLE001 — a store may never cost a recorded lap
        try:
            lap_columns.store_path(Path(path)).unlink(missing_ok=True)
        except OSError:                     # pragma: no cover - nothing else to do
            pass


def write_laps_from_rows(folder_root: Path, columns, rows, track_length_m: float) -> list[LapSummary]:
    """Rebuild `laps/` from raw rows — the recover path and the replay determinism test."""
    from laps.classify import classify_session
    from laps.split import split_laps

    laps = split_laps(rows, track_length_m)
    summaries: list[LapSummary] = []
    # the lap file is the raw stream minus the `lap` column, so a folder that carries evidence
    # carries it into the rebuilt laps too (§2: new columns go at the end)
    lap_columns = [c for c in columns if c != "lap"] or list(LAP_COLUMNS)
    lap_dir = Path(folder_root) / LAPS_DIR
    lap_dir.mkdir(parents=True, exist_ok=True)
    # classify from the *unlatched* raw rows: the row where `lap_valid` flips is visible only
    # here — below, and in §16 N5, every row of the lap file carries the lap's own verdict
    verdicts = classify_session(
        [rows[b.start_idx : b.end_idx + 1] for b in laps],
        track_length_m=track_length_m, numbers=[b.number for b in laps])
    for boundary, verdict in zip(laps, verdicts):
        subset = rows[boundary.start_idx : boundary.end_idx + 1]
        lap_type = verdict.type
        following = boundary.end_idx + 1
        if (lap_type == "timed" and following < len(rows)
                and ends_short_of_line(rows[boundary.end_idx], rows[following], track_length_m)):
            lap_type = "in"            # the same rule as a live lap (rig 2026-12-18)
        flag = 1 if verdict.valid else 0
        base = float(subset[0].get("t_s") or 0.0)
        out = []
        for row in subset:
            copy = dict(row)
            copy["lap_valid"] = flag
            if copy.get("t_s") is not None:
                copy["t_s"] = float(copy["t_s"]) - base
            out.append(copy)
        write_csv(lap_dir / f"lap_{boundary.number:03d}.csv", lap_columns, out)

        _write_lap_columns(lap_dir / f"lap_{boundary.number:03d}.csv")

        # the same rule as a live lap (`Recorder._write_lap`): the facts are worked out when the lap
        # file is written, once, and every page after that reads them
        try:
            from laps import facts as lap_facts

            lap_facts.write(lap_dir / f"lap_{boundary.number:03d}.csv", lap=boundary.number,
                            declared_m=float(track_length_m))
        except Exception:                  # a store that cannot be written is a slow page (§13 D1)
            pass

        summaries.append(
            LapSummary(
                number=boundary.number,
                time_s=boundary.time_s,
                sector_times_s=[],
                valid=verdict.valid,
                # item 8: a pit-entry lap is `in` and a pit-exit lap is `out` whatever the game's
                # flag said — the classifier decides the type and the reason together; a lap that
                # stopped before the line is `in` as well (`ends_short_of_line`)
                type=lap_type,
                conditions=summarise_conditions(subset),
                reason=verdict.reason,
            )
        )
    return summaries


# ------------------------------------------------------------------------------------------------
# A repaired folder's own account of itself (v0.3.31)
# ------------------------------------------------------------------------------------------------
#
# The rig's kill test, 2026-12-07: a 20 s run, every row back, and `recorder_stats` `{}` after the
# repair. **Nothing was lost** — the block has three writers (the lap close, the gate opening, the
# reaped worker) and a 20 s run at the pit wall reaches none of them — but the drive still cannot say
# what it did with its own rows, and History and `check` read `rows` from that block. A drive that was
# killed must not lose its account of itself, so `repair_at_start` asks for the numbers the rows can
# still prove.
#
# What is derivable, and what is not, is a property of the *rows*, not of this list: the rows carry
# `t_s` and the §16 N2 evidence columns, so the row count, the container's own blocks and bytes, the
# holes between rows and the missed-update sum are all still there. The queue's high-water marks, the
# time a lap or `session.json` took to write, and which after-work arm the drive was are facts about a
# process that is gone; a repair invents none of them, and names them in `rebuilt_unknown` so an
# absence reads as an absence instead of a zero.

#: `recorder_stats` keys a repair can derive from the lap files. Kept beside `NOT_DERIVABLE` and
#: checked against `Recorder.stats()`'s own keys by `tests/test_g56_stats.py`, so the two lists cannot
#: drift away from the block they describe.
DERIVABLE_STATS: tuple[str, ...] = (
    "rows", "blocks", "record_bytes",
    "max_row_gap_s", "row_gaps_over_100ms", "row_gap_total_s",
    "updates_missed", "updates_missed_split", "updates_missed_largest",
    "updates_missed_per_1000_rows",
    # v0.3.32: the worst run per bucket, and the row the worst of them was on — both are read off
    # the surviving rows, so a repair derives them like the rest of the N2 arithmetic.
    "updates_missed_largest_split", "updates_missed_worst",
)

#: ...and the one number a repair derives that a live block does not carry at all: the rate of the
#: rows themselves. The recorder knows it as `meta.sample_hz_measured`, which is the *source's* rate
#: and lives in `session.json`; a rebuilt block says what its own rows came to, so that a folder whose
#: meta lost its rate still answers.
REBUILD_ONLY_STATS: tuple[str, ...] = ("row_hz",)

#: ...and the ones no repair can derive: they measured a process that no longer exists.
NOT_DERIVABLE_STATS: tuple[str, ...] = (
    "pending_high_water", "producer_blocked_s", "producer_blocks",
    "lap_write_ms", "max_lap_write_ms",
    "meta_writes", "meta_write_ms", "max_meta_write_ms", "meta_deferred",
    #: v0.3.34: the live refresh is the writer's own clock and its own write times — nothing in the
    #: rows can say how often a process that is gone chose to write its file
    "live_stats_writes", "live_stats_every_s", "max_live_stats_write_ms",
    "block_s", "block_rows", "rows_unsaved_high_water", "block_idle_flush_s",
    "after_work", "after_work_laps", "after_work_runs", "after_work_pending",
    "after_work_deferred_s", "after_work_gate", "worker_interpreter",
)

#: The columns a rebuild needs out of a lap's rows: the clock and the §16 N2 evidence. Asking for
#: these three keeps a repair off the 39 other columns of every lap (a 71,747-row drive would inflate
#: 2.8 million values it does not read).
REBUILD_COLUMNS: tuple[str, ...] = ("t_s", "seq_delta", "paused_frames")


def _read_lap_text(path: Path, names: Sequence[str]) -> list[dict]:
    """The named columns of one text lap file, read **without building a store beside it**.

    `core.csvio.read_csv` is not usable here: it delegates to `laps.columns.rows_for`, which calls
    `load(path)` with `build=True` and writes the `lap_NNN.colz` store next to the CSV. A repair may
    not add a file to the folder it is repairing — measured here: the 2026-12-04 "header only" shape
    (an empty lap) failed `test_recover_empty.py::test_an_empty_folder_is_left_alone_and_says_nothing`
    with a 7,143-byte store this function had written, which is exactly the class of fault that test
    exists for. Three columns and one `csv.reader` cost nothing on a 20 MB text lap.
    """
    import csv as _csv

    from core.csvio import parse_value

    wanted = [name for name in names]
    out: list[dict] = []
    try:
        with Path(path).open("r", encoding="utf-8", newline="") as handle:
            reader = _csv.reader(handle)
            header = next(reader, None)
            if not header:
                return []
            index = {name: header.index(name) for name in wanted if name in header}
            for line in reader:
                if len(line) != len(header):
                    continue
                out.append({name: parse_value(name, line[position])
                            for name, position in index.items()})
    except (OSError, ValueError):
        return []
    return out


def _rebuild_rows(folder: Path) -> tuple[list[list[dict]], int, int]:
    """Every lap's rows for a rebuild, plus the container's own block and row totals.

    Returns `(rows_by_lap, blocks, rows_in_containers)`. The rows come through `laps.columns.load`
    with `build=False`: a record answers block by block, a store beside a CSV answers if it is there,
    and **nothing is written beside the drive** — a repair may not add a store to the folder it is
    repairing. A lap with neither a record nor a store is read as text, which is the shape a drive
    recorded before G55 has.
    """
    from laps import columns as lap_columns

    laps: list[list[dict]] = []
    blocks = 0
    in_containers = 0
    for path in lap_columns.lap_files(folder):
        state = lap_columns.record_state(lap_columns.lap_record_path(path)) \
            if lap_columns.is_record(lap_columns.lap_record_path(path)) else {}
        if state.get("record"):
            blocks += int(state.get("blocks") or 0)
            in_containers += int(state.get("rows") or 0)
        try:
            store = lap_columns.load(path, list(REBUILD_COLUMNS), build=False)
            laps.append(store.dict_rows())
        except (lap_columns.StoreError, OSError, EOFError):
            csv_path = path if path.suffix == ".csv" else path.with_suffix(".csv")
            laps.append(_read_lap_text(csv_path, REBUILD_COLUMNS))
    return laps, blocks, in_containers


def _rebuild_text_rows(folder: Path) -> list[list[dict]]:
    """The same columns, read from the lap CSVs — the fallback when a store answers nothing."""
    from laps import columns as lap_columns

    out: list[list[dict]] = []
    for path in lap_columns.lap_files(folder):
        csv_path = path if path.suffix == ".csv" else path.with_suffix(".csv")
        out.append(_read_lap_text(csv_path, REBUILD_COLUMNS))
    return out


def rebuild_stats(folder: Path, existing: dict | None = None, *,
                  live_at: str | None = None) -> dict:
    """What a repaired folder can still say about the recording its writer died in.

    **Every number says which moment it describes** (v0.3.32; the rig's Specification §6c). v0.3.31 filled
    only the keys the live block did not already carry, and the rig found the result mixing two moments:
    `rows` 77,667 (what the killed writer had written at 02:47:33) beside
    `rebuilt_from: "5 lap file(s), 78670 row(s) on disk"`. Both were true and together they were
    useless. And `rebuilt_unknown` was `NOT_DERIVABLE_STATS` verbatim, so it listed twenty keys that were
    all present, with their live values — an "unknown" that means "known" is worse than no list at all.

    The rule now:

    * a count the **lap files** can prove is the disk's (`DERIVABLE_STATS`, and `row_hz`): that is the
      number every page can read, so it is the number `rows` means;
    * where the killed writer's value **disagreed**, that value is kept under `rebuilt_live`, with
      `rebuilt_live_at` (`session.json`'s own write time, handed in by `restore_stats`) — nothing is
      thrown away and nothing is relabelled;
    * `rebuilt_keys` says which keys came from the disk, `rebuilt_unknown` names only the keys that are
      **absent from the finished block**, and `rebuilt_moments` says it in one sentence for a reader who
      has only the block.

    Returns the finished block, or `{}` when there is nothing to add (no lap files, or a block that
    already carries every derivable key with the disk's own value and has nothing missing).

    The numbers, and exactly what each one is:

    * `rows` — the rows that reached the disk, summed from the lap files. **Not** the rows the
      recorder had in memory: a killed recording loses the block being filled (`rows_unsaved_high_water`
      says how many it could have been at most, and that number is not derivable).
    * `blocks` — the record containers' own block count (a record writes one block per second of
      driving, or 64 rows); absent for a text drive, which has no blocks.
    * `record_bytes` — the bytes of the lap files on disk.
    * `row_hz` — rows ÷ the driving time of the rows (intervals under 0.5 s, the same rule the
      adapters use for `sample_hz_measured`; a pause is not a sample interval).
    * `max_row_gap_s`, `row_gaps_over_100ms`, `row_gap_total_s` — the holes between consecutive rows
      **inside a lap, on the source's clock**. Two limits, both stated because both are real: a hole
      that crosses a lap line is not visible (each lap file rebases its own `t_s`), and the producer's
      arrival clock is gone, so this is the source's timing rather than ours. A rebuilt gap number is
      therefore a **lower bound**; the live number is the arrival clock's.
    * `updates_missed`, `updates_missed_split`, `updates_missed_largest`,
      `updates_missed_largest_split`, `updates_missed_worst` — the §16 N2 arithmetic over the rows that
      survived, in the same four buckets `Recorder._note_missed` files them in, with the worst single
      row named by bucket and by place (`updates_missed_worst`). The evidence columns are on every row,
      so this is exact **for the rows on disk**: a miss carried by a row that was never written is in
      the block that was lost, and no repair can see it.

    What it cannot derive is `NOT_DERIVABLE_STATS`, and the finished block names the ones that are
    really absent in `rebuilt_unknown` — a repair that says "the arm is unknown" is worth more than one
    that says `after_work: null` and lets a reader think the drive never ran one, and one that says
    "unknown" about a key it kept is worth less than both.
    """
    from laps import columns as lap_columns

    folder = Path(folder)
    existing = dict(existing or {})
    laps, blocks, in_containers = _rebuild_rows(folder)
    if not laps:
        return {}
    stats: dict[str, Any] = {}
    rows_total = sum(len(rows) for rows in laps)
    if not rows_total:
        # A lap file that is there but answers no row: read it as text instead of concluding that
        # the drive had none. A killed recording's last record is exactly this shape (its blocks
        # are there and its trailer is not), and "the drive had no rows" is the one answer a repair
        # must never invent.
        laps = _rebuild_text_rows(folder)
        rows_total = sum(len(rows) for rows in laps)
    if not rows_total:
        return {}
    stats["rows"] = rows_total
    if blocks:
        stats["blocks"] = blocks
        if in_containers:
            stats["rows"] = max(rows_total, in_containers)
    try:
        stats["record_bytes"] = sum(path.stat().st_size for path in lap_columns.lap_files(folder))
    except OSError:
        pass
    intervals: list[float] = []
    gap_high = 0.0
    gaps_over = 0
    gap_total = 0.0
    missed = 0
    split = {"after_pause": 0, "seam": 0, "hole": 0, "frame": 0}
    largest = 0
    largest_split = {"after_pause": 0, "seam": 0, "hole": 0, "frame": 0}
    worst: dict[str, Any] = {}
    for index, rows in enumerate(laps):
        previous = None
        for position, row in enumerate(rows):
            t_s = row.get("t_s")
            if previous is not None and t_s is not None:
                step = float(t_s) - float(previous)
                if 0.0 < step < 0.5:
                    intervals.append(step)
                if step > gap_high:
                    gap_high = step
                if step > ROW_GAP_WARN_S:
                    gaps_over += 1
                    gap_total += step
            delta = row.get("seq_delta")
            if delta is not None:
                this = int(delta) - 1 - int(row.get("paused_frames") or 0)
                if this > 0:
                    missed += this
                    if this > largest:
                        largest = this
                        worst = {"run": this, "lap": _lap_number(row, index), "t_s": t_s,
                                 "lap_dist_m": row.get("lap_dist_m"),
                                 "gap_s": (round(float(t_s) - float(previous), 3)
                                           if previous is not None and t_s is not None else None),
                                 "paused_frames": row.get("paused_frames"),
                                 "seq_delta": row.get("seq_delta"),
                                 "boundary": bool(position == 0 and index > 0)}
                    if position == 0 and index > 0:
                        # a rebuilt lap list is the lap *files*, and a lap's first row is the row the
                        # crossing wrote there: `Recorder.add` hands the closing lap's rows over and
                        # appends the boundary row to the next lap, so the first row of every lap
                        # after the first is the crossing row the live split files under `seam`.
                        bucket = "seam"
                    elif int(row.get("paused_frames") or 0) > 0:
                        bucket = "after_pause"
                    elif previous is not None and t_s is not None \
                            and float(t_s) - float(previous) > ROW_GAP_WARN_S:
                        bucket = "hole"
                    else:
                        bucket = "frame"
                    split[bucket] += this
                    if this > largest_split[bucket]:
                        largest_split[bucket] = this
                        if worst and worst.get("run") == this:
                            worst["bucket"] = bucket
            previous = t_s
    stats.update({"max_row_gap_s": round(gap_high, 3),
                  "row_gaps_over_100ms": gaps_over,
                  "row_gap_total_s": round(gap_total, 3),
                  "updates_missed": missed,
                  "updates_missed_split": split,
                  "updates_missed_largest": largest,
                  "updates_missed_largest_split": largest_split,
                  "updates_missed_worst": worst,
                  "updates_missed_per_1000_rows": round(1000.0 * missed / rows_total, 2)})
    if intervals:
        stats["row_hz"] = round(len(intervals) / sum(intervals), 2)
    return _merge_rebuilt(stats, existing, live_at=live_at,
                          sources=f"{len(laps)} lap file(s), {rows_total} row(s) on disk"
                                  + (f", {blocks} block(s)" if blocks else ""))


def _lap_number(row: dict, index: int) -> Any:
    """A rebuilt row's lap: the row's own `lap` column when it carries one, else its file's place."""
    lap = row.get("lap")
    return lap if lap is not None else index + 1


#: **The sentence a block carries when the writer's moment was lost** (v0.3.35, the rig's ten drives).
#: v0.3.34 and earlier wrote the moment the *repair* read — which was its own previous write — into the
#: file, and v0.3.35 stopped doing that. A block made by the old code still carries the wrong time, so
#: `tools/repair_moment.py --fix` rewrites it **once**, to this sentence, and never again: the reader is
#: told the truth (the moment is not known) instead of a number that was a repair's own write.
MOMENT_NOT_KNOWN = ("the moment that process last wrote `session.json` is not known (this block was "
                    "repaired by an earlier build, which recorded its own write instead)")


def _merge_rebuilt(stats: dict[str, Any], existing: dict[str, Any], *,
                   live_at: str | None, sources: str) -> dict:
    """Put the disk's counts on top of the live block, and say which moment each number is.

    The whole of the specification's §6c lives here, and it is one function so there is one place to check the
    rule: **the disk wins a count it can prove; the killed writer's value is kept beside it under a name
    that says so; "unknown" is computed from the finished block, never from a list of key names.**
    """
    derived = dict(existing)
    filled: list[str] = []
    live: dict[str, Any] = {}
    for key, value in stats.items():
        was = derived.get(key)
        if was is None:
            derived[key] = value
            filled.append(key)
        elif was != value:
            # both moments are real: the disk's count is the one a page can check, so it is `key`, and
            # what the process last wrote keeps its own name in `rebuilt_live`
            live[key] = was
            derived[key] = value
            filled.append(key)
    absent = [key for key in NOT_DERIVABLE_STATS if derived.get(key) is None]
    if not filled and not absent:
        return {}
    if filled:
        derived["rebuilt"] = True
        derived["rebuilt_keys"] = filled
        derived["rebuilt_from"] = sources
        if live:
            derived["rebuilt_live"] = live
        if live_at:
            derived["rebuilt_live_at"] = live_at
    derived["rebuilt_gaps"] = ("within a lap, on the source clock — a lower bound; the live number is "
                               "the producer's arrival clock and a lap seam is not a hole")
    derived["rebuilt_split"] = ("a lap's first row is the row its crossing wrote there, so `seam` is "
                                "the first row of every lap after the first; a hole that crosses a "
                                "lap line is not visible, and the buckets are read on the source's "
                                "clock rather than the producer's")
    derived["rebuilt_unknown"] = absent
    #: **The moment is recorded once, and the sentence carries no clock of its own** (v0.3.35, the
    #: rig's item 1). The sentence used to embed `live_at`, and `live_at` was `session.json`'s mtime —
    #: read at every start, after the previous repair had written the file. So every start produced a
    #: *different* sentence in the same block, the warm-up saw a changed drive, and it redid that
    #: drive's verdicts and ideals: 10 drives, about 13 minutes, on every start. A stored sentence that
    #: says "at <now>" is a sentence that changes a file for nothing.
    recorded_at = derived.get("rebuilt_live_at") or live_at
    derived["rebuilt_moments"] = (
        "every key in `rebuilt_keys` is the disk's own count at the repair; every other number is what "
        "the recording process last wrote"
        + (f"; `rebuilt_live_at` is that process's last write of `session.json` — at {recorded_at}"
           if recorded_at else f"; {MOMENT_NOT_KNOWN}")
        + ("; `rebuilt_live` keeps the process's own value for each key the disk disagreed with"
           if live else "")
        + "; `rebuilt_unknown` names the keys this block does **not** carry")
    return derived
