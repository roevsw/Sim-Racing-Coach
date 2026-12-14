"""G56 — the two diagnostics the rig asked for as numbers, and a harness that answers both from a folder.

The rig's v0.3.27 check (2026-12-06, §5 and "G56") left two questions that no page could answer, and
this file answers each with the drive's own rows and nothing else:

**(b) `max_row_gap_s` 4.323 s is not a gap while moving** (the rig's own measure puts the largest
*moving* gap at 1.02 s at 236 m in lap 3, and 0.74 s at 3,920 m in lap 1). What was it, and which of
the two moving gaps does the recorder explain? `recorder_stats.max_row_gap_s` is measured in
`ingest/recorder.py::Recorder.add` on `time.perf_counter()` — the **producer's arrival clock** — and
it counts only the gaps between rows that were *written*. A frame the game marks paused never reaches
`add` (`ingest/service.py::_consume` returns before it), so a pause is a hole in that clock exactly as
a missed ask is, and the number alone cannot say which. The rows can: the row *after* a hole carries
`paused_frames` (frames read and dropped as paused since the previous row) and `seq_delta` (writer
updates the source made in the same interval), so

  * `paused_frames ≈ seq_delta - 1 ≈ dt × hz` — the app was reading the whole time and the **game was
    not playing**: a pause, a menu, a replay. Measured on the 2026-11-29 16:03 drive below: a
    3,889.514 s hole with `paused_frames` 183,630 and `seq_delta` 183,631 (47.2 Hz over the hole
    against the drive's 48.8 Hz), and nine more of 2.8–934 s with the same fingerprint.
  * `paused_frames ≈ 0` and `seq_delta ≈ dt × hz` — the source published the frames and **the app did
    not ask**. Measured on the same drive: 1.527 s, `seq_delta` 72 with 71 of them lost, the car
    moving 117 m. That is the
    rig's "the game ran on and the recorder missed about 1 s of rows".
  * `seq_delta ≤ 1 + paused_frames` — **the source published nothing at all**: the game or the bridge
    was silent (a load, a stall, or — on the SimHub source — the plugin's own early return while
    `GameRunning` is false or while the values have not changed).
  * **neither, with every column present** — `paused_frames` 0, `seq_delta` between `1 + paused` and
    `dt × hz`: `unexplained`, which is the answer the rig's native drive of 2026-12-06 22:59 got for
    one hole of 0.357 s (item 6 of the driver's message). It is not a fifth cause: the app asked once
    where its loop would have asked fourteen times *and* the game published five updates where its
    rate says fourteen, so both sides stopped for the same third of a second — a machine-wide stall.
    A slow writer cannot open a hole in these rows unless it blocked the producer (`producer_blocked_s`),
    and the two columns that would separate a descheduled loop from a slow writer are per-drive
    maxima, not stamps on the hole. `UNEXPLAINED_MEANING` below and
    `docs/reference/row-gaps-and-the-simhub-rate.md` say it in the words the report prints.

Which of the rig's two moving gaps is which needs the two numbers on the row after each hole, which
`session.json` does not keep; `python tests/test_g56_diagnostics.py <folder>` prints them, and that is
the harness the specification asks for. What the recorder **cannot** say from its own counters is *which
thread* failed to ask: `producer_blocked_s` 0 only means the writer's queue never filled, and
`MAX_PENDING_BLOCKS` is 20 blocks (~30 s at 40 Hz), so a writer-side stall of the 1.0–1.5 s measured
on the Imola drives (`max_lap_write_ms` 1500.8) hides inside the queue without ever blocking the
producer. A hole of that shape is consistent with a source-side stall and a writer-side one, and no
column we record separates them.

**(a) the SimHub window at 12.6 Hz against a declared 60 Hz.** `hello.hz` is the literal `60` in
`simhub/SimCoachBridge.cs` — a promise, not a measurement — and `sample_hz_measured`
(`ingest/simhub.py::_publish_frame`) is the rate of **accepted rows**. The plugin sends no datagram
when its signature has not changed (`if (signature == _lastSignature) return;`), so "12.6 Hz" is the
rate at which the *values changed*, and the same rows would be recorded whether SimHub's `DataUpdate`
ran at 12.6 Hz or ran at 60 Hz with 4 of every 5 ticks repeating. Measured here on the SimHub windows
the repository carries: the tick is not locked to any lattice (on 2026-11-29 14:37, 55,455 rows,
median interval 18.00 ms, only 25.6 % of intervals within ±1 ms of a multiple of 16.667 ms against
12 % for chance), so the rows cannot be shown to be "really 60 Hz" by their timing either. The
receiver *does* count the datagrams it drops (`SimHubAdapter.counters()`: `repeat`, `duplicate`,
`bad-datagram`, …) and never writes the count to disk, so even that half is thrown away. The smallest
observable that separates the two is one integer on the wire — the plugin's own `DataUpdate` call
index, sent with every frame (the note in `docs/reference/row-gaps-and-the-simhub-rate.md` names it,
why it, and what reads it). It is **not** in the code, and this file's
`test_the_wire_carries_no_simhub_counter_today` pins that absence so the note cannot rot.

Run the harness:

    python tests/test_g56_diagnostics.py                     # every drive it can find here
    python tests/test_g56_diagnostics.py <session folder>     # one drive
"""

from __future__ import annotations

import json
import math
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest

#: The tree's own idiom for a test that is also a script (`tests/test_g8.py`, `tests/test_classify.py`):
#: under pytest the working directory is on `sys.path`, under `python tests/<file>.py` it is not.
REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

#: Where the drives are (`sessions/` on the rig, `.scratch/` here) and the marker a test that needs the
#: unlatched stream uses. Imported at module level because a skip marker is decided at import.
from real_drives import drive, needs_stream                        # noqa: E402

#: The columns a gap can be attributed from. `seq_delta`/`paused_frames`/`game_state` are the §16 N2
#: evidence columns: a drive recorded before they existed has no attribution, and says so.
GAP_COLUMNS: tuple[str, ...] = ("t_s", "lap", "lap_dist_m", "speed_kmh",
                                "paused_frames", "game_state", "seq_delta")

#: A hole shorter than this is not a hole: at 40–60 Hz a normal interval is 17–25 ms, and the recorder's
#: own `ROW_GAP_WARN_S` (`ingest/recorder.py`) already calls 100 ms a hole. The top of this file's list
#: is therefore what the recorder's `max_row_gap_s` would have said, and the two are comparable.
HOLE_S = 0.1

#: How many holes the printed report lists in full. The rig asked what the *largest* was; the next few
#: are what makes the answer believable (a pause and a missed ask side by side).
TOP_HOLES = 6

#: **What the `unexplained` answer means** (v0.3.30 — item 6 of the driver's message: the native drive of
#: 2026-12-06 22:59 came out as "silent 1 (0.141 s), unexplained 1 (0.357 s)").
#:
#: It is not a fifth cause. It is the answer for a hole whose row *does* carry the §16 N2 evidence and
#: whose numbers fit **none** of the four shapes: `paused_frames` is 0 or too small for a pause,
#: `seq_delta` is neither `≈ dt × hz` (the source published at its own rate and the app lost the rows)
#: nor `≤ 1 + paused_frames` (the source published nothing), and the distance does not go backwards.
#: A hole of that shape is *partly* the game's and *partly* the app's, and the folder cannot say which
#: came first — so the sentence says what the two numbers do establish, and this is the meaning it
#: gives for the name, in the words the report prints.
#:
#: A 0.357 s hole with `seq_delta` 5 on a 39.4 Hz drive is the rig's own: `dt × hz` is 14, so the app
#: wrote one row where its loop would have written fourteen, and the game's own update counter advanced
#: five times where its rate says fourteen. The three causes that would produce that, and the column
#: that separates each:
#:
#:   * **a slow writer** — `recorder_stats.max_lap_write_ms` / `max_meta_write_ms` (the rig's worst is
#:     232.1 ms, on the writer thread) would have to be at least the hole, *and* `producer_blocked_s`
#:     would have to be non-zero: a writer that falls behind hides in the queue, because `MAX_PENDING_BLOCKS`
#:     is 20 blocks (~30 s at 40 Hz), and a row's `t_s` is the source's clock, so a slow writer alone
#:     cannot open a hole in these rows at all;
#:   * **a descheduled loop** — `poll.asks_per_s` below the source's rate, which `RecorderService`
#:     already writes into `session.json`, but as the *worst window of the drive* and not as a stamp;
#:   * **a source that published nothing** — `seq_delta` would be 1, which is the `silent` shape; a
#:     source that publishes *slowly* for a moment (a load, a physics hitch) lands here instead, with
#:     `seq_delta` between 1 and `dt × hz`.
#:
#: Both of the first two are per-drive maxima and none of them is written per row, so a hole of this
#: shape is placed by nothing the recorder keeps today. What would place it is one number per row —
#: the ask time the loop stamped on the frame it handed to `add` — and `docs/reference/row-gaps-and-the-simhub-rate.md`
#: carries that note for the next release.
UNEXPLAINED_MEANING = (
    "the evidence columns are on the row and they fit none of the four shapes: `paused_frames` does "
    "not fill the hole (so the game was not simply not playing), and `seq_delta` is neither one (the "
    "source published something) nor the drive's own rate over the hole (so the app did not simply "
    "lose the rows the game made). A hole of that shape is part app and part game and the folder "
    "cannot say which came first; `docs/reference/row-gaps-and-the-simhub-rate.md` names the one "
    "column that would")

#: `paused_frames`/`seq_delta` against `dt × hz`, within a factor of 2 either way. The game's own rate
#: moves (measured 47.2 Hz over the 16:03 drive's 3,889 s pause, 48.8 Hz over its 7.8 s one), so an
#: equality would be a lie about precision; a factor of 2 answers "all of them" or "none of them" and
#: nothing in between pretends to be a measurement.
BAND = 2.0

#: `ingest/ams2/shm.py::GAME_PLAYING`. Every other state is a game that is not handing the car to the
#: driver (a menu, a replay, a pause), which is why `SourceStatus.paused` is `game_state != this`.
GAME_PLAYING = 2

#: A lap distance that goes **backwards** by this much between two rows is a restart or a teleport, not
#: travel: the car cannot reverse it in one interval, and a lap line jumps back by the whole lap. The
#: threshold is here — not "any backwards step" — because a lap line and a reset differ from a couple
#: of metres of noise by three orders of magnitude, and because the *lap column* cannot be the only
#: witness: on a converted drive the restart of the 11:34 drive falls inside one lap record, so the
#: rows either side carry the same lap number and the hole is still a restart (−574 m, measured on both
#: the stream and the converted copy).
RESTART_M = 50.0


def _number(value: object) -> float | None:
    try:
        number = float(value)          # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if number == number else None    # NaN is not a number


def _show(value: object) -> str:
    number = _number(value)
    return "empty" if number is None else f"{number:.0f}"


def _rate(intervals: list[float]) -> float | None:
    """A drive's rate, as the reciprocal of the median interval.

    The median and not the mean: a pause, a pit stop or a hole is one enormous interval, and a mean
    over a drive with an eight-minute pause in it is a number about the pause.
    """
    usable = [value for value in intervals if value > 0]
    if len(usable) < 8:
        return None
    median = statistics.median(usable)
    return 1.0 / median if median > 0 else None


@dataclass
class Drive:
    """One folder's rows, and what had to be said about where they came from."""

    folder: Path
    rows: list[dict]
    where: str                                     # "raw.csv.gz" or "laps/lap_NNN"
    notes: list[str] = field(default_factory=list)
    #: Gaps no reader can see in this drive: a lap record stores each lap's clock from its own first
    #: row, so a hole that straddles a lap crossing is not in the rows at all.
    seams: int = 0
    #: The driving time the rows themselves cover. For the stream it is one span; for lap files it is
    #: the sum of each lap's own span, and the time between laps is what `seams` says is missing.
    measured_s: float = 0.0
    source: str | None = None
    game: str | None = None
    declared_hz: float | None = None
    session_hz: float | None = None


def _lap_number(path: Path) -> int:
    digits = "".join(char for char in path.stem if char.isdigit())
    return int(digits) if digits else 0


def _read_stream(folder: Path) -> list[dict] | None:
    """`raw.csv.gz`'s rows, seven columns of it — or None when there is no stream.

    `laps.read._lean_stream_rows` is the tree's one careful member walker (it decodes every complete
    gzip member and drops a torn last line), and it takes the column list, so this is a read of seven
    columns rather than seventy. It is a private function; the alternative is a second parser in a
    test, and `test_the_lean_read_agrees_with_the_full_one` already pins that this one agrees with the
    full read of the same file.
    """
    from laps.read import _lean_stream_rows

    path = folder / "raw.csv.gz"
    if not path.is_file():
        return None
    try:
        return _lean_stream_rows(path, GAP_COLUMNS)
    except (OSError, EOFError, ValueError):
        return None


def _read_laps(folder: Path) -> tuple[list[dict], list[int], float]:
    """Every lap file's rows in order, the row count of each lap, and the time the laps cover.

    Each file's own clock is kept as it was written. A record stores `t_s` from the lap's first row
    (`laps.columns.RecordWriter._base`), so the gaps *inside* a lap are the recorded ones and the seam
    between two laps is not a gap in the data — it is a gap the record does not carry. The seam is
    counted by the caller and never drawn as a hole.

    `build=False`: a column store that is missing or stale raises instead of being written, because a
    test may not write into the drive it is reading. The text reader is the fallback for a lap that
    has only its CSV.
    """
    from core.csvio import read_csv
    from laps import columns as lap_columns

    rows: list[dict] = []
    counts: list[int] = []
    measured = 0.0
    for path in lap_columns.lap_files(folder):
        try:
            lap_rows = lap_columns.load(path, build=False).dict_rows()
        except (lap_columns.StoreError, OSError, EOFError):
            try:
                _columns, lap_rows = read_csv(path if path.suffix == ".csv"
                                              else path.with_suffix(".csv"))
            except (OSError, ValueError):
                continue
        number = _lap_number(path)
        kept = 0
        times: list[float] = []
        for row in lap_rows:
            stamp = _number(row.get("t_s"))
            if stamp is None:
                continue
            row["lap"] = number
            rows.append(row)
            times.append(stamp)
            kept += 1
        if times:
            measured += max(times) - min(times)
        counts.append(kept)
    return rows, counts, measured


def read_drive(folder: str | Path) -> Drive:
    """A folder's rows for a gap analysis, preferring the stream and saying when it cannot.

    The stream is the folder's own clock end to end, so every hole is in it, including one across a
    lap crossing. It is also the file a killed recorder cut in half — the 16:03 drive's carrier is
    44 MB and yields 144,194 rows against 288,900 in its lap files (the NUL run and the headerless
    deflate fragment after the last complete member) — so the two are compared and the lap files win
    when the stream is short. That comparison is the only reason both are read.
    """
    folder = Path(folder)
    drive = Drive(folder=folder, rows=[], where="")
    meta = _session_meta(folder)
    drive.source = meta.get("source")
    drive.game = meta.get("game")
    drive.session_hz = _number(meta.get("sample_hz"))
    drive.declared_hz = _declared_hz(folder)

    lap_rows, counts, measured = _read_laps(folder)
    stream_rows = _read_stream(folder)
    total_laps = sum(counts)
    if stream_rows and (not counts or len(stream_rows) >= 0.99 * total_laps):
        drive.rows = stream_rows
        drive.where = "raw.csv.gz"
        stamps = [value for value in (_number(row.get("t_s")) for row in stream_rows)
                  if value is not None]
        drive.measured_s = (max(stamps) - min(stamps)) if len(stamps) >= 2 else 0.0
        return drive
    if stream_rows:
        drive.notes.append(
            f"the stream is short: {len(stream_rows)} rows in raw.csv.gz against {total_laps} in "
            f"the lap files, so the gaps are taken from the lap files (a damaged stream stops at "
            f"the last complete member; `ingest.recover` is what puts it back together)")
    drive.rows = lap_rows
    drive.where = "laps/lap_NNN"
    drive.measured_s = measured
    drive.seams = max(0, len(counts) - 1)
    if drive.seams:
        drive.notes.append(
            f"{drive.seams} lap seam{'s' if drive.seams != 1 else ''} cannot be measured in this "
            f"drive: a lap record stores its clock from its own first row, so a hole across a lap "
            f"crossing is not in the rows (only a drive that still has raw.csv.gz keeps it). The "
            f"laps' own clocks add up to {measured:.1f} s")
    if not lap_rows and not stream_rows:
        drive.notes.append("this folder has no rows this harness can read")
    return drive


def _session_meta(folder: Path) -> dict:
    try:
        return json.loads((folder / "session.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def _declared_hz(folder: Path) -> float | None:
    """What the source *promised* (`hello.hz`), from `channels.json`/`session.json` — never measured."""
    for name in ("channels.json", "session.json"):
        try:
            payload = json.loads((folder / name).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        for key in ("declared_hz", "hz"):
            value = _number(payload.get(key))
            if value is not None:
                return value
    return None


# ------------------------------------------------------------------------------------------------
# the holes, and what each one was
# ------------------------------------------------------------------------------------------------

def holes(rows: list[dict], *, floor: float = HOLE_S) -> list[dict]:
    """Every gap between two consecutive rows longer than `floor`, longest first.

    One entry per hole: the numbers of the two rows, the car's own travel across it, and the evidence
    of the row *after* it — that is where `paused_frames` and `seq_delta` describe the interval the
    hole is in.
    """
    out: list[dict] = []
    for index in range(1, len(rows)):
        before, after = rows[index - 1], rows[index]
        first, second = _number(before.get("t_s")), _number(after.get("t_s"))
        if first is None or second is None:
            continue
        dt = second - first
        if dt <= floor:
            continue
        moved = None
        start, end = _number(before.get("lap_dist_m")), _number(after.get("lap_dist_m"))
        if start is not None and end is not None:
            moved = end - start
        out.append({"dt": dt, "index": index, "lap": after.get("lap"),
                    "lap_before": before.get("lap"), "moved_m": moved,
                    "speed_before": _number(before.get("speed_kmh")),
                    "speed_after": _number(after.get("speed_kmh")),
                    "paused_frames": _number(after.get("paused_frames")),
                    "seq_delta": _number(after.get("seq_delta")),
                    "game_state": _number(after.get("game_state"))})
    out.sort(key=lambda hole: -hole["dt"])
    return out


def missed(rows: list[dict], *, floor: float = HOLE_S) -> dict:
    """Where a drive's `updates_missed` came from, row by row (v0.3.31).

    The recorder sums `seq_delta - 1 - paused_frames` over the rows it writes and used to keep only
    the total. The rig's quiet drive then reported **209** against 6 and 11 on the two before it, with
    no hole over 100 ms while the car moved — one number that could not say whether a paused game's
    counter advanced faster than the loop asked, a lap line, or a source that skips an update for its
    own reasons. Each of the three leaves a different fingerprint on the row that carries the miss,
    and that is what this function reads:

      * `seam` — the row opens a lap (a new `lap` value), so the miss is at the crossing;
      * `after_pause` — the row carries `paused_frames`, so paused frames were folded into it and the
        game's counter advanced *faster than this loop asked* while it was paused (a game that
        advances at the same rate leaves zero: the fold subtracts them);
      * `hole` — the row followed a hole longer than `floor`, so the loop was not asking at all for at
        least a tenth of a second;
      * `frame` — neither: the row arrived on time and the counter had still advanced by two. That is
        the loop being blocked for one write (26 ms at 37.7 Hz) or the source skipping an update, and
        the rows cannot tell those two apart.

    The same four buckets are in `recorder_stats.updates_missed_split` (written by
    `Recorder._note_missed`, which has the producer's own clock), so a folder written by this build
    and this reading of it can be compared: the split must match, and the `hole`/`frame` line can move
    only where the arrival clock and the source clock disagree by more than 100 ms.
    """
    total = 0
    split = {"after_pause": 0, "seam": 0, "hole": 0, "frame": 0}
    largest = 0
    largest_at: int | None = None
    with_missed = 0
    with_counter = 0
    previous = None
    previous_lap = None
    for index, row in enumerate(rows):
        lap = row.get("lap")
        seam = lap is not None and lap != previous_lap
        if lap is not None:
            previous_lap = lap
        stamp = _number(row.get("t_s"))
        dt = None if previous is None or stamp is None else stamp - previous
        delta = _number(row.get("seq_delta"))
        if delta is not None:
            with_counter += 1
            paused = int(_number(row.get("paused_frames")) or 0)
            this = int(delta) - 1 - paused
            if this > 0:
                total += this
                with_missed += 1
                if this > largest:
                    largest, largest_at = this, index
                if seam:
                    split["seam"] += this
                elif paused > 0:
                    split["after_pause"] += this
                elif dt is not None and dt > floor:
                    split["hole"] += this
                else:
                    split["frame"] += this
        previous = stamp
    return {"rows": len(rows), "updates_missed": total, "split": split, "largest": largest,
            "largest_at": largest_at, "rows_with_missed": with_missed,
            "rows_with_counter": with_counter,
            "per_1000_rows": round(1000.0 * total / len(rows), 2) if rows else 0.0}


def missed_verdict(result: dict, source: str | None) -> str:
    """The one sentence the harness prints for a drive's missed updates (v0.3.31)."""
    total = result["updates_missed"]
    if not result["rows"]:
        return "no rows to count missed updates in"
    if source == "simhub":
        return ("missed updates: **not measurable on this source** — the bridge carries no writer "
                "counter, so every row's `seq_delta` is empty by design "
                "(docs/reference/row-gaps-and-the-simhub-rate.md §1)")
    if not result["rows_with_counter"]:
        # a drive recorded before §16 N2 added the evidence columns, or a converted copy without
        # them: **zero here would be a claim the rows cannot support**, and 0 is what a reader would
        # take it for
        return (f"missed updates: **not measurable on these rows** — none of the {result['rows']} "
                f"carries `seq_delta`, so the drive records no writer counter (the §16 N2 evidence "
                f"columns arrived in v0.1.25); this is not a zero")
    if not total:
        return (f"missed updates: 0 in {result['rows']} rows, all {result['rows_with_counter']} of "
                f"them carrying the counter — the loop asked for every write")
    split = result["split"]
    return (f"missed updates: {total} in {result['rows']} rows "
            f"({result['per_1000_rows']} per 1,000 over {result['rows_with_counter']} rows with the "
            f"counter), {result['rows_with_missed']} row(s) carrying "
            f"them, the worst one {result['largest']} — of which {split['after_pause']} after a pause, "
            f"{split['seam']} at a lap seam, {split['hole']} across a hole over "
            f"{HOLE_S * 1000:.0f} ms and {split['frame']} between rows that arrived on time")


def _travel(hole: dict) -> str:
    """What the car did across the hole — and a reset is not travel.

    The distance channel is the game's own lap distance: a teleport to the pit box or a restart moves
    it by hundreds or thousands of metres in one row, which would otherwise be printed as "the car
    moved 16,126 m" in a hole where the car was paused. The speed either side of the hole says what
    travel *could* have happened, and anything an order of magnitude above it is a reset.
    """
    moved = _number(hole.get("moved_m"))
    dt = float(hole["dt"])
    speeds = [value for value in (_number(hole.get("speed_before")),
                                  _number(hole.get("speed_after"))) if value is not None]
    if moved is None:
        return "the car's distance is missing either side"
    if abs(moved) < 1.0:
        return "the car did not move"
    if moved < -1.0:
        return f"the distance went backwards by {-moved:.0f} m (a restart or a teleport, not travel)"
    expected = (sum(speeds) / len(speeds) / 3.6 * dt) if speeds else 0.0
    if expected > 1.0 and moved > 10.0 * expected:
        return (f"the distance jumped forward {moved:.0f} m where the speed either side allows "
                f"{expected:.0f} m (a reset, not travel)")
    if expected > 1.0 and expected > 3.0 * moved:
        # the pause case: the car is frozen, the last speed it had is what the channel still says.
        # Saying so is the point — it is a second witness that no driving happened in the hole.
        return (f"the car moved {moved:.0f} m in {dt:.3f} s, not the {expected:.0f} m the speed "
                f"either side allows: it was not driving")
    if expected > 1.0:
        return f"the car moved {moved:.0f} m ({expected:.0f} m at the speed either side)"
    return f"the car moved {moved:.0f} m"


def attribute(hole: dict, hz: float | None, source: str | None = None) -> tuple[str, str]:
    """What one hole was: `(kind, sentence)`, from the row after it and the drive's own rate.

    The four kinds are the four things that can leave a hole in a recording, and each one has a
    fingerprint in the §16 N2 evidence columns (`core/contract.py`):

      * `pause` — the app read every frame and the game was not playing, so `paused_frames` and
        `seq_delta - 1` both fill the hole (`dt × hz`). The game keeps writing its shared memory while
        paused, which is why the count is full: the 16:03 drive's 3,889 s hole has 183,630 paused
        frames in it, not one.
      * `not-asked` — the source published and no row carried it: `seq_delta` fills the hole and
        `paused_frames` does not. This is the recorder's own fault, and it is what
        `recorder_stats.updates_missed` sums.
      * `silent` — the source published nothing: `seq_delta` is 1 (the one row that exists) or empty
        because there is no counter. On the SimHub source there is never a counter
        (`SimHubAdapter.drain_evidence` sends `seq: None`, so the folded delta is 0), so a hole there
        always lands here and cannot be attributed further — the same missing counter as the rate
        question in the module docstring.
      * `crossing` — not a hole in the recording: a lap line or a restart. A lap line changes the lap
        column and jumps the distance back by the lap; a **restart** may not change the lap column at
        all on a converted drive (the restart fell inside one lap record, so both rows say the same
        lap) and is recognised by the distance going back `RESTART_M` instead.
      * a hole with no evidence columns at all (a drive from before §16 N2): the distance and the
        speed are all there is, and they do say whether the car was moving. A car frozen for N
        seconds while the speed channel reports 67 km/h is a pause with its speed latched, which is
        what the 2026-11-29 11:34 drive's 16.5 s hole is.
    """
    dt = float(hole["dt"])
    paused = _number(hole.get("paused_frames"))
    seq = _number(hole.get("seq_delta"))
    speed = _number(hole.get("speed_before")) or 0.0
    expected = None if hz is None else dt * hz
    state = _number(hole.get("game_state"))
    state_text = ("empty" if state is None
                  else f"{state:.0f}" + (" (playing)" if int(state) == GAME_PLAYING else ""))
    lap_before, lap_after = _number(hole.get("lap_before")), _number(hole.get("lap"))
    moved = _number(hole.get("moved_m"))
    travel = _travel(hole)

    if paused is not None and expected and paused >= max(2.0, expected / BAND):
        return "pause", (
            f"a pause: {paused:.0f} frames were read and dropped because the game was not playing "
            f"({paused / dt:.1f} Hz over the hole against the drive's {hz:.1f} Hz), writer updates "
            f"{_show(seq)} (paused + 1 means nothing was missed), game_state {state_text} on the row "
            f"after it, {travel}")

    if seq is not None and expected and seq >= max(2.0, expected / BAND) and (
            paused is None or paused < expected / BAND):
        missed = seq - 1 - (paused or 0)
        return "not-asked", (
            f"a hole in the app, not in the game: the source published {seq:.0f} updates in "
            f"{dt:.3f} s ({seq / dt:.1f} Hz) and {missed:.0f} of them became no row "
            f"({paused or 0:.0f} were pauses), {travel}")

    if source == "simhub" and (paused or 0) >= 1:
        # SimHub keeps calling DataUpdate while the game is paused, and the plugin's 1 s hello goes
        # out from there, so a hole with one datagram in it and no rows is a paused game: the frame
        # that arrived said `paused`, and a frozen game changes no value, so nothing else was sent.
        return "pause", (
            f"the game was paused and the bridge went quiet for {dt:.3f} s: the one frame that "
            f"arrived in the hole said not-playing, and a paused game changes no value, so the "
            f"plugin sent nothing more (its 1 s hello, while the game still reports running, is "
            f"not a row); {travel}")

    if source == "simhub" and (seq is None or seq <= 1 + (paused or 0)):
        return "silent", (
            f"the bridge sent nothing for {dt:.3f} s ({paused or 0:.0f} frame(s) arrived and were "
            f"dropped as not-playing): SimHub's `DataUpdate` either did not run, or it ran and the "
            f"values had not changed, and this source carries no update counter, so the rows cannot "
            f"tell those apart; {travel}")

    if seq is not None and seq <= 1 + (paused or 0):
        return "silent", (
            f"the source published nothing for {dt:.3f} s ({seq:.0f} writer update(s) in the hole, "
            f"{paused or 0:.0f} paused frame(s)): the game went quiet, {travel}")

    # ...and only then a lap line or a restart: when the evidence above *explains* the hole (a pause
    # with 262 frames in it, a source that published nothing) the distance reset inside that hole is a
    # consequence of it, not the cause, and the pause sentence already says the distance went back.
    crossed = (lap_before is not None and lap_after is not None and lap_before != lap_after)
    restarted = moved is not None and moved <= -RESTART_M
    if (crossed or restarted) and (moved is None or moved < -1.0):
        if crossed:
            what = f"across a lap change ({lap_before:.0f} → {lap_after:.0f}), {travel}"
        else:
            # a converted drive stores each lap's clock from its own first row, so a restart that fell
            # inside one recorded lap arrives here with the lap column unchanged — and it is still a
            # restart, not a hole in the recording (measured on the 11:34 drive's converted copy).
            what = (f"the distance went backwards by {abs(moved or 0.0):.0f} m with no lap change, so "
                    f"it is a restart or a teleport rather than travel")
        return "crossing", (f"{dt:.3f} s {what}: a lap line or a restart, which is not a hole in the "
                            f"recording")

    if paused is None and seq is None:
        if speed > 5.0 and (moved is None or abs(moved) < speed / 3.6 * dt / 2):
            return "pause?", (
                f"{travel[0].upper() + travel[1:]} while the speed channel says {speed:.0f} km/h — "
                f"a car frozen with its speed latched is a pause, but this drive records no "
                f"evidence columns, so `paused_frames` cannot confirm it")
        if moved is not None and abs(moved) > 1.0:
            return "moving", (
                f"{dt:.3f} s while {travel} at {speed:.0f} km/h — rows are missing from a car that "
                f"was driving, and this drive records no evidence columns to say whether the game or "
                f"the app lost them")
        return "unexplained", (f"{dt:.3f} s, {travel}, and the drive records no evidence columns: "
                              f"what the hole was cannot be said from these rows, and what would say "
                              f"it is `seq_delta` on the row after it (the source's own update "
                              f"counter: a full count is a hole the app made, a count of one is a "
                              f"source that published nothing) and `paused_frames` (a game that was "
                              f"not playing). This drive has neither — it was recorded before §16 "
                              f"N2 — so the only witness left is the car: it did not move, which "
                              f"fits a pause and does not prove one")

    # ...and the answer the four shapes leave over — the one the rig's own drive got:
    # *"unexplained 1 (0.357 s)"* (rig check 2026-12-06, the native drive of 22:59, 39.4 Hz). Every
    # number is on the row after the hole, and none of the four shapes owns it: `paused_frames` is 0
    # (so nothing was dropped as not-playing), `seq_delta` is neither `≈ dt × hz` (the source did not
    # publish at its own rate, so this is not the app losing rows the game made) nor `≤ 1` (it did
    # publish something). What is left is the honest statement below: the app asked about once where
    # its loop would have asked `dt × hz` times, *and* the game published fewer updates than its rate
    # says — a third of a second in which both sides stopped — and the columns that would say which
    # side stopped first are per-drive maxima, not stamps on this hole.
    published_hz = (seq / dt) if (seq is not None and dt > 0) else None
    headline = f"{dt:.3f} s, paused_frames {_show(paused)}, seq_delta {_show(seq)}"
    if published_hz is not None and hz:
        headline += f" ({published_hz:.1f} Hz over the hole against the drive's {hz:.1f} Hz)"
    tail = f"game_state {state_text}, {travel}"
    if published_hz is not None and expected:
        missed = max(0.0, (seq or 0.0) - 1.0 - (paused or 0.0))
        return "unexplained", (
            f"{headline}, {tail}: **one row where the loop would have written about "
            f"{expected:.0f}, and {seq:.0f} updates where the source's own rate says "
            f"{expected:.0f}** — {missed:.0f} of the updates it did publish became no row. Both "
            f"sides stopped for the same fraction of a second, which is the shape of a machine-wide "
            f"stall (a page being built, a disk flush, a scan) and not of a fault in one of them: a "
            f"recorder-only stall would leave `seq_delta` at about {expected:.0f}, which is the "
            f"`not-asked` shape, and a game-only stall would leave a row for every update it "
            f"published. What would place it is a per-row ask clock and the writer's own wait; "
            f"`recorder_stats.max_lap_write_ms`/`max_meta_write_ms` and `poll.asks_per_s` are "
            f"per-drive maxima, not stamps on this hole, so they cannot place it")

    return "unexplained", (f"{headline}, {tail}: {UNEXPLAINED_MEANING}")


def diagnose(folder: str | Path) -> dict:
    """Both answers for one folder: the holes with what each was, and the rate the rows recorded."""
    drive = read_drive(folder)
    rows = drive.rows
    intervals: list[float] = []
    for before, after in zip(rows, rows[1:]):
        first, second = _number(before.get("t_s")), _number(after.get("t_s"))
        if first is None or second is None:
            continue
        dt = second - first
        if dt > 0:
            intervals.append(dt)
    hz = _rate(intervals)
    found = holes(rows)
    for hole in found:
        kind, sentence = attribute(hole, hz, drive.source)
        hole["kind"] = kind
        hole["sentence"] = sentence
    by_kind: dict[str, list[float]] = {}
    for hole in found:
        by_kind.setdefault(hole["kind"], []).append(hole["dt"])
    return {
        "folder": str(drive.folder),
        "name": drive.folder.name,
        "source": drive.source,
        "game": drive.game,
        "where": drive.where,
        "rows": len(rows),
        "measured_s": drive.measured_s,
        "hz": hz,
        "session_hz": drive.session_hz,
        "declared_hz": drive.declared_hz,
        "holes": found[:TOP_HOLES],
        "hole_count": len(found),
        "hole_total_s": round(sum(hole["dt"] for hole in found), 3),
        "by_kind": {kind: (len(values), round(sum(values), 3))
                    for kind, values in sorted(by_kind.items())},
        "largest": found[0] if found else None,
        "moving_holes": [hole for hole in found
                         if hole["kind"] in ("moving", "not-asked")
                         and (_number(hole.get("moved_m")) or 0.0) > 1.0],
        "notes": drive.notes,
        "seams": drive.seams,
        "rate_verdict": rate_verdict(drive, hz, intervals),
        "missed": missed(rows),
    }


def rate_verdict(drive: Drive, hz: float | None, intervals: list[float]) -> str:
    """What this drive's rate can and cannot say about who dropped it (item (a)).

    The measurement is the row rate; the two hypotheses — the bridge published at this rate, or it
    published at 60 Hz and 4 of every 5 ticks carried the same values — produce the same mean. Their
    *shapes* differ, and that is what the two statistics below are for:

      * `p10`, the tenth-percentile interval, is the fastest the source ever went. A 12.6 Hz loop
        cannot produce a 13 ms interval; a 55 Hz tick whose values change one time in four can, and
        measured on the four SimHub windows in the repository it does (p10 12.9–13.2 ms while the
        median is 18.2–21.8 ms).
      * the share of intervals over 100 ms against `exp(-hz × 0.1)`, which is what a **memoryless**
        change process at this rate gives (28.4 % at 12.6 Hz). A periodic loop at `hz` gives almost
        none; a fast tick with randomly stale values gives exactly this. Measured here: 0.1–0.3 % on
        the native drives against 0.4–0.8 % predicted, 0.0–0.2 % on the SimHub windows — the shape of
        a tick, not of a random process.

    So the rows can say which side was slow (the loop, or the values it read), and they cannot say
    whether datagrams were lost between the plugin and this receiver — that needs a counter the wire
    does not carry.
    """
    if not intervals or hz is None:
        return "no rows to time here"
    ordered = sorted(intervals)
    p10 = ordered[int(0.10 * (len(ordered) - 1))]
    over = sum(1 for value in intervals if value > 0.1) / len(intervals)
    random_share = math.exp(-hz * 0.1)
    shape = (f"the tail is {over * 100:.1f} % against {random_share * 100:.1f} % for a memoryless "
             f"process at this rate, so the intervals are "
             + ("**periodic**: the source's own loop ran at this rate"
                if over <= 0.5 * random_share else
                "**memoryless**: the values changed at this rate on a faster tick, so the source's "
                "loop was not the slow side"))
    parts = [f"{len(intervals) + 1} rows, {hz:.2f} Hz by the median interval "
             f"({(statistics.median(intervals)) * 1000:.2f} ms, p10 {p10 * 1000:.1f} ms)", shape]
    if drive.source == "simhub":
        parts.append(
            "a SimHub window records the rate its **values changed** at, not the rate SimHub called "
            "its plugin: the plugin returns before sending when nothing changed, so 'SimHub ran at "
            "12.6 Hz' and 'SimHub ran at 60 Hz and 4 of 5 ticks repeated' produce the same mean, and "
            "only the shape above and the low tail separate them; what no row can show is a datagram "
            "lost between the plugin and this receiver. The one observable that would is the "
            "plugin's own DataUpdate counter on the wire, which does not exist yet "
            "(docs/reference/row-gaps-and-the-simhub-rate.md)")
    else:
        parts.append(
            "a native recording is stamped by our own clock at every read, so a hole between rows is "
            "a hole in time, and the evidence columns of the row after it say whether the game was "
            "paused, the app did not ask, or the game went quiet")
    return "; ".join(parts)


# ------------------------------------------------------------------------------------------------
# the harness: `python tests/test_g56_diagnostics.py [folder ...]`
# ------------------------------------------------------------------------------------------------

def report(result: dict) -> str:
    """The printed answer for one folder: the largest hole and what it was, then the rate."""
    lines = [f"== {result['name']}"]
    if result["source"] or result["game"]:
        lines.append(f"   source {result['source']} · game {result['game']}")
    span = f", {result['measured_s']:.1f} s of it timed" if result["measured_s"] else ""
    lines.append(f"   {result['rows']} rows from {result['where']}{span}")
    for note in result["notes"]:
        lines.append(f"   note: {note}")
    largest = result["largest"]
    if largest is None:
        lines.append("   the largest gap: none over 100 ms")
    else:
        lines.append(f"   the largest gap: {largest['dt']:.3f} s — {largest['sentence']}")
        others = result["holes"][1:]
        if others:
            lines.append(f"   the next {len(others)} of {result['hole_count']} holes "
                         f"({result['hole_total_s']} s in all over {HOLE_S * 1000:.0f} ms):")
            for hole in others:
                lines.append(f"     {hole['dt']:8.3f} s  {hole['kind']:<11} {hole['sentence']}")
    if result["by_kind"]:
        lines.append("   holes by kind: " + ", ".join(
            f"{kind} {count} ({seconds} s)" for kind, (count, seconds) in result["by_kind"].items()))
    moving = result["moving_holes"]
    if moving:
        lines.append(f"   the largest hole while the car was moving: {moving[0]['dt']:.3f} s "
                     f"at lap {moving[0]['lap']}")
    else:
        lines.append("   no hole over 100 ms has the car moving in it")
    lines.append(f"   rate: {result['rate_verdict']}")
    lines.append(f"   {missed_verdict(result['missed'], result['source'])}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    folders = [Path(item) for item in argv]
    if not folders:
        folders = _drives_here()
    if not folders:
        print("no session folder given and none found here; pass one: "
              "python tests/test_g56_diagnostics.py <folder>")
        return 2
    for folder in folders:
        print(report(diagnose(folder)))
        print()
    return 0


def _drives_here() -> list[Path]:
    """Every drive this machine has, the same list `tests/real_drives.py` builds for a test."""
    from real_drives import all_drives

    return list(all_drives())


# ------------------------------------------------------------------------------------------------
# the fixtures, named once
# ------------------------------------------------------------------------------------------------

def _drive(name: str | Path) -> Path:
    """A drive's folder on *this* machine — `real_drives.drive`'s rule, and the only way one is built.

    The four folders below are resolved through `drive("<name>")` with the name written where the
    call is, which is what `test_real_drives.py::test_no_test_module_builds_a_drive_path_itself`
    asks of every test file (v0.3.28: this file was written with the names as bare constants and the
    suite's inventory failed it — a drive path spelled by hand skips on the rig, where the drive is in
    `sessions/`). The string constants a sentence needs are the folders' own names, so a message and
    a path cannot drift apart.
    """
    return drive(name)


#: 2026-11-29 16:03 — the crash drive: `paused_frames`/`seq_delta`/`game_state` are recorded, and it
#: carries an eight-minute pause and holes the app made while the car was at 138 km/h.
CRASH_DRIVE = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
#: 2026-11-29 11:34 — recorded before §16 N2, so its 16.5 s hole has no evidence columns at all: the
#: distance and the speed are the only witnesses, which is the shape a reader must still answer.
CLEAN_DRIVE = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
#: 2026-11-29 19:01 — a SimHub window with the v0.1.29 plugin (canonical units, pause carried).
SIMHUB_DRIVE = drive("2026-11-29_1901_ams2_nurburgring-2020_formula-hitech-gen1-model3")
#: 2026-11-29 16:04 — a SimHub window with no `raw.csv.gz`: the converted shape.
SIMHUB_CONVERTED_DRIVE = drive("2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3")

#: The folders as *this machine* has them — a text drive on a developer's checkout, a converted drive
#: on the rig — resolved once, because a skip marker is decided at import; and the names a sentence
#: uses, taken from the folders themselves.
CRASH = CRASH_DRIVE.name
CLEAN = CLEAN_DRIVE.name
SIMHUB = SIMHUB_DRIVE.name
SIMHUB_CONVERTED = SIMHUB_CONVERTED_DRIVE.name

#: A restart between two laps, and a hole that straddles a lap crossing, are only in the **unlatched
#: stream**: a lap record stores each lap's clock from its own first row, so a converted drive has no
#: row either side of the crossing to compare. Rig check 2026-12-05 §10 — every one of the driver's
#: drives has been through `ingest.convert` — so a test that needs the stream asks for it by name and
#: skips with the drive's shape in the sentence (`tests/SKIPS-ON-THE-RIG.md`).
needs_stream_clean = needs_stream(CLEAN_DRIVE, "the 2026-11-29 11:34 drive")
needs_stream_crash = needs_stream(CRASH_DRIVE, "the 2026-11-29 16:03 crash drive")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

# ------------------------------------------------------------------------------------------------
# 1. what the rows say, on the real drives this machine carries
# ------------------------------------------------------------------------------------------------

#: `diagnose` once per drive: the 16:03 drive is 288,900 rows and six tests ask about it, so a deck
#: that re-read it per test would be thirty seconds of parsing for one answer. Keyed by folder, and a
#: drive that is not here never reaches the cache (the test skips first).
_DIAGNOSED: dict[str, dict] = {}


def _result(name: str, what: str) -> dict:
    from real_drives import missing, where

    folder = _drive(name)
    if missing(folder):
        pytest.skip(f"{what} is in neither sessions/ nor .scratch/ on this machine")
    key = str(folder)
    if key not in _DIAGNOSED:
        _DIAGNOSED[key] = diagnose(folder)
    assert _DIAGNOSED[key]["folder"] == str(folder), where(folder)
    return _DIAGNOSED[key]


def test_the_crash_drives_largest_hole_is_a_pause_and_the_rows_say_which() -> None:
    """3,889.514 s with 183,630 frames dropped as not-playing: a pause, not a hole in the recording.

    This is the shape of the rig's 4.323 s: the app was reading the whole time and the game was not
    playing, so no row was written. `seq_delta` 183,631 = paused + 1 is the second half of the proof —
    nothing was missed, every frame in those 65 minutes was the game's own pause.
    """
    result = _result(CRASH, "the 2026-11-29 16:03 crash drive")
    largest = result["largest"]
    assert largest is not None and largest["dt"] == pytest.approx(3889.514, abs=0.01), largest
    assert largest["kind"] == "pause", largest
    assert "183630" in largest["sentence"] and "183631" in largest["sentence"], largest["sentence"]
    assert "nothing was missed" in largest["sentence"], largest["sentence"]
    assert "did not move" in largest["sentence"], largest["sentence"]
    # ...and it is not one of the drive's holes while driving
    assert all(hole["dt"] != largest["dt"] for hole in result["moving_holes"])


def test_the_crash_drive_has_holes_the_app_made_while_the_car_was_driving() -> None:
    """The rig's 1.02 s at 236 m, on a drive whose rows can prove it: `paused_frames` 0 and a full
    `seq_delta`. `updates_missed` is the same number summed — this is the row that says so."""
    result = _result(CRASH, "the 2026-11-29 16:03 crash drive")
    moving = result["moving_holes"]
    assert moving, "no hole over 100 ms on this drive has the car moving in it"
    biggest = moving[0]
    assert biggest["kind"] == "not-asked", biggest
    assert biggest["dt"] > 1.0, biggest
    assert "became no row" in biggest["sentence"], biggest["sentence"]
    assert biggest["paused_frames"] == 0, biggest
    count, seconds = result["by_kind"]["not-asked"]
    assert count > 100 and seconds > 10.0, result["by_kind"]


def test_a_drive_without_evidence_columns_names_what_it_cannot_confirm() -> None:
    """The 11:34 drive was recorded before §16 N2: no `paused_frames`, no `seq_delta`.

    Its 16.525 s hole is a car that moved 2 m while the speed channel said 67 km/h — a pause with the
    speed latched — and the answer must say it cannot be confirmed rather than invent a counter. The
    hole is inside one lap, so a **converted** copy of the drive carries it too (measured: the converted
    copy still answers 16.525 s at lap 2) and this test holds in the shape the driver's own
    drives are in. The 8.932 s restart beside it is a different question and a different test, because
    only the stream has that one.
    """
    result = _result(CLEAN, "the 2026-11-29 11:34 drive")
    largest = result["largest"]
    assert largest is not None and largest["dt"] == pytest.approx(16.525, abs=0.01), largest
    assert largest["kind"] == "pause?", largest
    assert "no evidence columns" in largest["sentence"], largest["sentence"]
    assert "the speed channel says 67 km/h" in largest["sentence"], largest["sentence"]



def test_a_restart_with_no_lap_change_is_still_a_crossing() -> None:
    """The converted shape's restart: the lap column unchanged, the distance back 574 m.

    On the 11:34 drive the restart falls inside one recorded lap, so a converted copy of it carries
    both rows with the same lap number and the hole is a restart all the same. Measured on the drive's
    converted copy: 8.932 s, −574 m, the same numbers the stream gives.
    """
    rows = _synthetic_rows(hole_at=20, dt=8.932, after={"paused_frames": None, "seq_delta": None},
                           moved=-574.0)
    kind, sentence = attribute(holes(rows)[0], hz=50.0)
    assert kind == "crossing", sentence
    assert "went backwards by 57" in sentence, sentence
    assert "with no lap change" in sentence, sentence
    assert "not a hole in the recording" in sentence, sentence


def test_a_simhub_window_says_the_bridge_was_quiet_and_no_more() -> None:
    """A bridge hole is the game paused (one frame arrived saying so) or the bridge silent, and the
    rows cannot go further — the same missing counter as the rate question."""
    result = _result(SIMHUB, "the 2026-11-29 19:01 SimHub drive")
    assert result["source"] == "simhub", result["source"]
    assert result["holes"], "no hole over 100 ms on this drive"
    kinds = {hole["kind"] for hole in result["holes"]}
    assert kinds <= {"pause", "silent"}, kinds
    largest = result["largest"]
    assert largest["kind"] == "pause", largest
    assert "bridge went quiet" in largest["sentence"], largest["sentence"]
    assert "no update counter" in largest["sentence"] or "1 s hello" in largest["sentence"], \
        largest["sentence"]


def test_the_rate_shape_is_what_separates_a_slow_loop_from_stale_values() -> None:
    """The statistic the note hands the rig, on intervals with a known shape.

    A loop that runs at 12.6 Hz has a narrow interval distribution: almost nothing over 100 ms. A
    fast tick whose values only change 12.6 times a second has a memoryless one: `exp(-12.6 × 0.1)`
    = 28.4 % of its intervals are over 100 ms, whatever the tick is. So the share over 100 ms, which
    is the same number as `recorder_stats.row_gaps_over_100ms`, decides which of the two the rig's
    drive was — and the p10 only makes it sharper.
    """
    drive = Drive(folder=REPO, rows=[], where="", source="simhub")
    periodic = [1.0 / 12.6] * 400
    verdict = rate_verdict(drive, 1.0 / 12.6, periodic)
    assert "**periodic**" in verdict, verdict
    assert "memoryless" in verdict, verdict            # the baseline is still named, as a comparison

    # a fast tick (55 Hz) whose values change 12.6 times a second: geometric runs of ticks
    import random

    rng = random.Random(12)
    tick = 1.0 / 55.0
    change = 12.6 / 55.0
    sample: list[float] = []
    while len(sample) < 400:
        steps = 0
        while True:
            steps += 1
            if rng.random() < change:
                break
        sample.append(steps * tick)
    hz = 1.0 / statistics.median(sample)
    verdict = rate_verdict(drive, hz, sample)
    assert "**memoryless**" in verdict, verdict
    share = sum(1 for value in sample if value > 0.1) / len(sample)
    assert share > math.exp(-hz * 0.1) / 2.0, (share, hz)


def test_the_wire_carries_no_simhub_counter_today() -> None:
    """The note names the field this source lacks; this pins that it is really absent.

    If either half appears — a counter in the frame, or a persisted skip count — the note is stale
    and this test says so, because the rate question would then be answerable from a folder.
    """
    from ingest.simhub import SimHubAdapter, encode_frame

    payload = json.loads(encode_frame(1000.0, {"speed_kmh": 100.0}, lap=1, paused=False))
    assert set(payload) == {"v", "t", "s", "lap", "paused"}, sorted(payload)
    adapter = SimHubAdapter(port=0)
    assert adapter.drain_evidence() == []
    assert adapter.counters() == {}                   # nothing read yet, and nothing is persisted
    source_code = (REPO / "simhub" / "SimCoachBridge.cs").read_text(encoding="utf-8")
    assert "_lastSignature" in source_code            # an unchanged frame never reaches the wire...
    assert '"n":' not in source_code                  # ...and no call index rides with the ones that do


# ------------------------------------------------------------------------------------------------
# 2. the classifier's four shapes, on rows written by hand (no drive, no Windows)
# ------------------------------------------------------------------------------------------------

def _synthetic_rows(*, hole_at: int, dt: float, after: dict, speed: float = 60.0,
                    moved: float = 0.0) -> list[dict]:
    """Laps of 20 rows at 50 Hz with one hole of `dt` seconds before row `hole_at`."""
    rows: list[dict] = []
    shift = dt - 1.0 / 50.0            # so the hole between rows is exactly `dt` seconds
    for index in range(40):
        stamp = index / 50.0 + (shift if index >= hole_at else 0.0)
        distance = 1_000.0 + index * 1.2
        if index >= hole_at:
            distance += moved
        row = {"t_s": stamp, "lap": 1, "lap_dist_m": distance, "speed_kmh": speed,
               "paused_frames": None, "seq_delta": None, "game_state": None}
        if index == hole_at:
            row.update(after)
        rows.append(row)
    return rows


def test_a_pause_is_paused_frames_filling_the_hole() -> None:
    rows = _synthetic_rows(hole_at=20, dt=2.0, after={"paused_frames": 100.0, "seq_delta": 101.0,
                                                       "game_state": 2.0})
    found = holes(rows)
    assert len(found) == 1 and found[0]["dt"] == pytest.approx(2.0)
    kind, sentence = attribute(found[0], hz=50.0)
    assert kind == "pause", sentence
    assert "100 frames" in sentence and "nothing was missed" in sentence, sentence


def test_a_hole_the_app_made_is_seq_delta_filling_it_with_no_pauses() -> None:
    rows = _synthetic_rows(hole_at=20, dt=2.0, after={"paused_frames": 0.0, "seq_delta": 100.0,
                                                       "game_state": 2.0}, moved=30.0)
    found = holes(rows)
    kind, sentence = attribute(found[0], hz=50.0)
    assert kind == "not-asked", sentence
    assert "99 of them became no row" in sentence, sentence
    assert "the car moved 31 m" in sentence, sentence


def test_a_source_that_published_nothing_is_a_silent_hole() -> None:
    rows = _synthetic_rows(hole_at=20, dt=2.0, after={"paused_frames": 0.0, "seq_delta": 1.0,
                                                       "game_state": 2.0})
    kind, sentence = attribute(holes(rows)[0], hz=50.0)
    assert kind == "silent", sentence
    assert "published nothing" in sentence, sentence


def test_a_bridge_hole_with_one_paused_frame_is_the_game_paused() -> None:
    rows = _synthetic_rows(hole_at=20, dt=2.0, after={"paused_frames": 1.0, "seq_delta": 0.0})
    kind, sentence = attribute(holes(rows)[0], hz=50.0, source="simhub")
    assert kind == "pause", sentence
    assert "bridge went quiet" in sentence, sentence
    # ...and with no paused frame at all it is only a silence, and says it cannot go further
    rows = _synthetic_rows(hole_at=20, dt=2.0, after={"paused_frames": 0.0, "seq_delta": 0.0})
    kind, sentence = attribute(holes(rows)[0], hz=50.0, source="simhub")
    assert kind == "silent", sentence
    assert "no update counter" in sentence, sentence


def test_a_lap_change_is_a_crossing_and_not_a_hole() -> None:
    rows = _synthetic_rows(hole_at=20, dt=3.0, after={"paused_frames": None, "seq_delta": None},
                           moved=-1_000.0)
    rows[20]["lap"] = 2
    kind, sentence = attribute(holes(rows)[0], hz=50.0)
    assert kind == "crossing", sentence
    assert "not a hole in the recording" in sentence, sentence


def test_a_drive_with_no_evidence_columns_still_says_whether_the_car_moved() -> None:
    frozen = _synthetic_rows(hole_at=20, dt=10.0, after={}, speed=67.0, moved=2.0)
    kind, sentence = attribute(holes(frozen)[0], hz=50.0)
    assert kind == "pause?", sentence
    assert "speed latched" in sentence, sentence
    driving = _synthetic_rows(hole_at=20, dt=1.0, after={}, speed=200.0, moved=55.0)
    kind, sentence = attribute(holes(driving)[0], hz=50.0)
    assert kind == "moving", sentence
    assert "rows are missing from a car that was driving" in sentence, sentence


def test_a_hole_the_four_shapes_leave_over_says_what_it_means() -> None:
    """The rig's `unexplained 1 (0.357 s)`: every number is there, and none of the four shapes owns it.

    The native drive of 2026-12-06 22:59 runs at 39.4 Hz and reported one hole of 0.357 s with
    `paused_frames` 0 — so it is not a pause — and a `seq_delta` that is neither `dt × hz` (14) nor 1.
    The old answer was *"the numbers do not fit one of the four shapes"*, which tells the driver
    nothing. What the numbers do establish is on the row: one row written where the loop would have
    written about fourteen, and five updates published where the source's own rate says fourteen.
    Both sides stopped together, which is what a machine-wide stall looks like — and the two columns
    that would separate them are per-drive maxima, which the sentence has to admit.
    """
    rows = _synthetic_rows(hole_at=20, dt=0.357,
                           after={"paused_frames": 0.0, "seq_delta": 5.0, "game_state": 2.0},
                           speed=60.0, moved=6.0)
    kind, sentence = attribute(holes(rows)[0], hz=39.4)
    assert kind == "unexplained", sentence
    assert "seq_delta 5" in sentence, sentence
    assert "14.0 Hz over the hole against the drive's 39.4 Hz" in sentence, sentence
    assert "one row where the loop would have written about 14" in sentence, sentence
    assert "4 of the updates it did publish became no row" in sentence, sentence
    assert "machine-wide stall" in sentence, sentence
    # ...and it says which column would place it — and that the folder does not have one
    assert "max_lap_write_ms" in sentence and "poll.asks_per_s" in sentence, sentence
    assert "they cannot place it" in sentence, sentence

    # with no rate to compare against, it says what it cannot say and points at the column that would
    kind, sentence = attribute(holes(rows)[0], hz=None)
    assert kind == "unexplained", sentence
    assert "fit none of the four shapes" in sentence, sentence
    assert "part app and part game" in sentence, sentence
    assert "row-gaps-and-the-simhub-rate.md" in sentence, sentence


def test_no_hole_means_no_answer_to_give() -> None:
    rows = [{"t_s": index / 50.0, "lap": 1, "lap_dist_m": index * 1.2} for index in range(40)]
    assert holes(rows) == []
    result = diagnose_rows(rows, source="native_ams2")
    assert result["largest"] is None
    assert "none over 100 ms" in report(result)


def diagnose_rows(rows: list[dict], *, source: str | None = None) -> dict:
    """`diagnose`'s second half on rows already in hand — the synthetic tests' way in."""
    intervals: list[float] = []
    for before, after in zip(rows, rows[1:]):
        first, second = _number(before.get("t_s")), _number(after.get("t_s"))
        if first is not None and second is not None and second > first:
            intervals.append(second - first)
    hz = _rate(intervals)
    found = holes(rows)
    for hole in found:
        hole["kind"], hole["sentence"] = attribute(hole, hz, source)
    return {"folder": "<rows>", "name": "<rows>", "source": source, "game": None,
            "where": "rows", "rows": len(rows),
            "measured_s": (float(rows[-1]["t_s"]) - float(rows[0]["t_s"])) if rows else 0.0,
            "hz": hz, "session_hz": None, "declared_hz": None,
            "holes": found[:TOP_HOLES], "hole_count": len(found),
            "hole_total_s": round(sum(hole["dt"] for hole in found), 3),
            "by_kind": {kind: (sum(1 for hole in found if hole["kind"] == kind),
                               round(sum(hole["dt"] for hole in found if hole["kind"] == kind), 3))
                        for kind in sorted({hole["kind"] for hole in found})},
            "largest": found[0] if found else None,
            "moving_holes": [hole for hole in found
                             if hole["kind"] in ("moving", "not-asked")
                             and (_number(hole.get("moved_m")) or 0.0) > 1.0],
            "notes": [], "seams": 0, "rate_verdict": "synthetic rows", "missed": missed(rows)}


# ------------------------------------------------------------------------------------------------
# 3. where the rows came from: the stream, the lap files, and the harness a person runs
# ------------------------------------------------------------------------------------------------

@needs_stream_clean
def test_a_complete_stream_is_the_source_of_the_gaps() -> None:
    """When the stream covers the drive, the gaps come from it — one clock, seams and all.

    The 11:34 stream is the whole drive (60,807 rows, the same count as its lap files), so this is the
    branch where `read_drive` prefers it; the other branch is the damaged stream below. On the rig this
    drive is converted and has no stream, which is the skip the marker names.
    """
    drive = read_drive(CLEAN_DRIVE)
    if drive.where != "raw.csv.gz":
        pytest.skip(f"the 11:34 drive's stream is short on this machine ({drive.where}: "
                    f"{'; '.join(drive.notes)}), so it is not the complete stream this test is about")
    assert drive.rows, "a complete stream read as no rows"
    assert drive.seams == 0, drive.seams


@needs_stream_crash
def test_a_damaged_stream_falls_back_to_the_lap_files_and_says_so() -> None:
    """The 16:03 drive's carrier lost its tail: 144,194 rows against 288,900 in the lap files. A
    reader that trusted the stream would answer about half a drive without saying so.

    A conversion keeps a damaged stream as evidence, so the rig's own shape exercises this too; a copy
    that lost the stream altogether is a skip (`needs_stream_crash`), and one whose stream was repaired
    is a skip with its own sentence rather than a failure.
    """
    result = _result(CRASH, "the 2026-11-29 16:03 crash drive")
    if result["where"] == "raw.csv.gz":
        pytest.skip("the 16:03 drive's stream is complete on this machine, so there is no "
                    "short-stream fallback to test here")
    assert result["where"] == "laps/lap_NNN", result["where"]
    assert any("the stream is short" in note for note in result["notes"]), result["notes"]
    assert any("lap seam" in note for note in result["notes"]), result["notes"]
    assert result["rows"] > 200_000, result["rows"]
    assert result["measured_s"] > 10_000.0, result["measured_s"]


def test_a_converted_drive_is_read_from_its_lap_files() -> None:
    """No `raw.csv.gz` at all — the shape the driver's own pool is in — and the answer still comes."""
    folder = SIMHUB_CONVERTED_DRIVE
    from real_drives import missing

    if missing(folder):
        pytest.skip("the 2026-11-29 16:04 SimHub drive is not on this machine")
    drive = read_drive(folder)
    assert drive.where == "laps/lap_NNN", drive.where
    assert drive.rows, "a converted drive read as no rows"
    assert drive.seams > 0, drive.seams
    assert any("lap seam" in note for note in drive.notes), drive.notes


def test_the_harness_prints_the_largest_gap_and_what_it_was(capsys) -> None:
    """`python tests/test_g56_diagnostics.py <folder>` — the form the specification asks for."""
    folder = SIMHUB_CONVERTED_DRIVE
    from real_drives import missing

    if missing(folder):
        pytest.skip("the 2026-11-29 16:04 SimHub drive is not on this machine")
    assert main([str(folder)]) == 0
    printed = capsys.readouterr().out
    assert "the largest gap:" in printed, printed
    assert "rate:" in printed, printed
    assert "holes by kind:" in printed, printed
