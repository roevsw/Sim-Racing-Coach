"""The frame loop may not write a file: the recorder's own `session.json` hole (rig 2026-12-06).

The rig's drive of 2026-12-06 (Nordschleife, 30 min, 66,186 rows) missed rows 46 times, **11.8 s in
all**, the largest **0.987 s while moving in lap 2**, `max_row_gap_s` 1.012, `updates_missed` 416 —
and the app's own diagnostic calls every one of them *"not asked"*: `paused_frames` is 0 on every row
and `seq_delta` is `dt x hz`, so the game published and this loop did not read. A hole of that shape
is a thread holding the loop, and the loop's own work is cheap: `_consume` is a dict build, a
`_Pending.put` and two `live` writes. What it also did was **write `session.json`**.

`Recorder.update_from_source` adopted the game's metadata and then wrote the file *on the calling
thread* — which on the app's path is the frame loop. Its own docstring has said "no frame may cost a
file write" since the 20 %-of-a-core fix, and that rule governed *how often*: the source's
`sample_hz_measured` is a mean over the last 240 intervals (`ingest/ams2/native.py:_publish`), and a
real drive's own jitter moves it past `SAMPLE_HZ_TOLERANCE` every few seconds. Measured here on the
Monza drive (`.scratch/rig_monza`, paced at its own 38.93 Hz, `harness/measure_row_gap.py --arm hz`):
**12 `session.json` writes in 120 s, all on the `sim-coach-recorder` thread**. On this machine's disk
one is 1-4 ms. On the rig one is an open, a `fsync` and an `os.replace` — and Windows refuses the
replace while any handle holds the file (Explorer's preview pane, Defender, the app's own
`/api/sessions` reader), which is what `core.session._replace_with_retry` exists for: 20 x 20 ms of
`sleep`, then a write in place.

So the arm below is the rig's own ladder, injected: every `session.json` replace costs 150 ms. It is
the shape of the defect, not an assumption about the disk — a write that costs 150 ms anywhere is a
150 ms hole if the frame loop is the one that pays it.

**Before** (base `a5d8aa1`, Nordschleife 16:03-2, 120 s paced at its own 50.92 Hz, one write in four
held for the whole ladder): the frame thread spent **1,921 ms inside `session.json`**, in **5 holes
over 100 ms** (worst 384 ms), `updates_missed` 43. **After** (`frame_writes=False`, the writer thread
writes it): the frame thread's own writes are the session's opening one, **1.5 ms in total**, no hole
over 100 ms but the 250 ms idle poll before the first frame, `updates_missed` 0 — and the writer
thread still wrote all 11 of them (`json@sim-coach-writer` 1,158.9 ms, the same cost, off the loop).

A test about Windows-only behaviour cannot be run on Windows here. What it *can* pin is the rule the
rig's defect breaks: **a frame may adopt the game's numbers, and the change may not cost the loop a
file write** — the file still reaches the disk, from the writer thread, and a reader still finds it.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from core import session as session_mod
from core.contract import Frame, SourceStatus
from core.session import read_json
from ingest.service import RecorderService

#: 40 Hz, the rig's order (38.4 Hz on the 2026-12-06 drive, 42.7 Hz the night before).
HZ = 40.0
#: A short lap, so a six-second drive still crosses a line and the writer does real work.
LAP_ROWS = 100
LAP_M = 500.0
#: What one `session.json` replace costs when Windows or a virus scanner holds the file. The rig's
#: measured lap writes are 1,170-1,200 ms and its holes 0.987 s, so a few hundred milliseconds is
#: the scale the driver actually saw.
HELD_WRITE_S = 0.15


@pytest.fixture(autouse=True)
def _no_after_work(monkeypatch):
    """No child process: the facts worker is not what this file measures (it is a separate process
    by design, and starting one here would put its disk work in the same numbers)."""
    monkeypatch.setenv("SIMCOACH_FACTS_WORKER", "off")


def _rows(laps: int = 3, rows_per_lap: int = LAP_ROWS) -> list[dict]:
    """`laps` laps of `rows_per_lap` rows, each covering `LAP_M` metres and ending in a wrap."""
    out = []
    for lap in range(1, laps + 1):
        for index in range(rows_per_lap):
            out.append({"t_s": (index + (lap - 1) * rows_per_lap) / HZ,
                        "lap": lap,
                        "lap_dist_m": index * LAP_M / rows_per_lap,
                        "speed_kmh": 180.0, "throttle": 1.0, "brake": 0.0, "gear": 5,
                        "rpm": 6_000.0, "lap_valid": 1})
    return out


class _JumpingRate:
    """A paced source at `HZ` whose measured rate steps down once, the way a real drive's does.

    `sample_hz_measured` is what `Recorder.update_from_source` adopts, so a source that reports one
    constant number never makes the recorder write anything — and a test that never writes anything
    cannot fail on the defect. The step is 40 -> 30 Hz after `jump_after` frames: bigger than 5 %
    (`SAMPLE_HZ_TOLERANCE`), which is the rule a real drive's mean over 240 intervals crosses.

    The slot clock is the other half: the source publishes whether or not anybody asks, with AMS2's
    seqlock counter, so a loop that was held really does miss rows and `updates_missed` says so.
    """

    source_id = "synthetic"

    def __init__(self, rows: list[dict], *, jump_after: int = 60, slow_hz: float = 30.0) -> None:
        self.rows = rows
        self.index = 0
        self.asked = 0
        self.silent = False
        self.jump_after = jump_after
        self.slow_hz = slow_hz
        self._t0 = 0.0
        self._slot = -1
        self._seq = 0
        self._accepted = -1
        self._evidence: list[dict] = []
        self._status = SourceStatus(connected=True, game="AMS2", track="Pace Ring", layout="GP",
                                    car="F-HIT", car_class="F-HIT", paused=False, lap=1,
                                    track_length_m=LAP_M, sample_hz_measured=HZ)

    def open(self, cfg=None) -> None:
        self._t0 = time.perf_counter()

    def read(self):
        self.asked += 1
        if self.silent:
            return []
        now = time.perf_counter()
        slot = int((now - self._t0) * HZ)
        if slot <= self._slot:
            return []
        self._slot = slot
        row = self.rows[self.index % len(self.rows)]
        self.index += 1
        if self.index == self.jump_after:
            self._status.sample_hz_measured = self.slow_hz     # the game's own mean, moving
        self._seq = 2 * (slot + 1)
        delta = None if self._accepted < 0 else (self._seq - self._accepted) // 2
        self._accepted = self._seq
        self._evidence.append({"seq": self._seq, "seq_delta": delta, "game_state": 3})
        values = {k: v for k, v in row.items() if k not in ("t_s", "lap")}
        self._status.lap = row["lap"]
        return [Frame(t_s=row["t_s"], values=values, lap=row["lap"])]

    def status(self):
        return self._status

    def drain_evidence(self) -> list[dict]:
        out, self._evidence = self._evidence, []
        return out

    def channels(self):
        return {}

    def provenance(self):
        return {}

    def close(self) -> None:
        return None


#: The frames that are not the defect: the session's first frame **opens** the folder, and
#: `Recorder.__init__` writes `session.json` and `channels.json` there so that the folder is listable
#: before its first row (§5); the last frame is followed by the **close**, which writes the file once
#: more. Both are session boundaries, both happen when no row is being written, and neither is what
#: the rig measured: the 46 holes are in the middle of a drive. The window below is the drive.
IGNORE_FRAMES = 20


def _drive_service(tmp_path: Path, *, seconds: float = 6.0, jump_after: int = 60):
    """Run the real service on the paced source; return `(gaps, folder, window)`.

    The gap is measured from outside the loop, between two hand-overs — the loop's own cadence, not
    the drive's (a hole in a drive's *rows* is not a hole in the loop). `window` is
    `(t_after_open, t_end)`: the span in which the drive was being written, which is the span a
    write on the frame thread must not be in.
    """
    adapter = _JumpingRate(_rows(), jump_after=jump_after)
    service = RecorderService(adapter, tmp_path)
    gaps: list[float] = []
    seen = {"n": 0, "last": None}
    window = {"from": None, "to": None}
    real_consume = RecorderService._consume

    def timed_consume(self, frame, evidence=None):
        now = time.perf_counter()
        seen["n"] += 1
        if seen["n"] == IGNORE_FRAMES:
            window["from"] = now
        if seen["last"] is not None and seen["n"] > IGNORE_FRAMES:
            gaps.append(now - seen["last"])
        seen["last"] = now
        return real_consume(self, frame, evidence)

    RecorderService._consume = timed_consume
    service.start()
    try:
        time.sleep(seconds)
    finally:
        window["to"] = time.perf_counter()
        adapter.silent = True          # the drive ends before the teardown: a stop is not a hole
        time.sleep(0.02)
        service.stop()
        RecorderService._consume = real_consume
    folder = tmp_path / (service._last_folder or "")
    return gaps, folder, (window["from"], window["to"])


def _held_writes(monkeypatch) -> list[tuple[float, str, str]]:
    """Make every `session.json` replace cost `HELD_WRITE_S`, and name the thread that paid it.

    This is `core.session._replace_with_retry`'s Windows ladder from the other side: the file is
    held, the replace is retried, and the wait is what the thread in the write pays. Injecting it
    here rather than sleeping in a fake keeps the measurement on the real write path — the same
    `write_json_atomic` the rig runs, with the same `fsync` and the same replace.

    Returns `(moment, thread, file)` for every write, so a caller can say which of them fell inside
    the drive.
    """
    writes: list[tuple[float, str, str]] = []
    real = session_mod._replace_with_retry

    def slow(tmp, path, *args, **kwargs):
        writes.append((time.perf_counter(), threading.current_thread().name, Path(path).name))
        time.sleep(HELD_WRITE_S)
        return real(tmp, path, *args, **kwargs)

    monkeypatch.setattr(session_mod, "_replace_with_retry", slow)
    return writes


# ------------------------------------------------------------------------------------------------
# 1. the defect: a frame's metadata change may not cost the loop a file write
# ------------------------------------------------------------------------------------------------
def test_a_frame_that_adopts_the_games_rate_does_not_write_the_file(tmp_path: Path,
                                                                  monkeypatch) -> None:
    """Base `a5d8aa1`: the loop stops for `HELD_WRITE_S` when the game's measured rate moves.

    The frame that adopted a new `sample_hz` wrote `session.json` itself, so a held replace is a hole
    in the drive of exactly that length — on the rig's own drive, 46 of them and 11.8 s. Here the
    same frame must cost the loop nothing: the change is adopted in memory at once, and the writer
    thread writes it out.
    """
    writes = _held_writes(monkeypatch)
    gaps, folder, (started, ended) = _drive_service(tmp_path)
    assert folder.is_dir(), "the drive recorded no folder"

    worst = max(gaps) if gaps else 0.0
    assert worst < 0.1, (
        f"the frame loop was held {worst * 1e3:.1f} ms while a file was written; the rig's holes "
        f"are this shape ({len(gaps)} frames measured, writes on "
        f"{sorted({thread for _, thread, _ in writes}) or ['no thread']})")
    # ...and the write really happened, off the loop, and reached the disk with the game's number
    inside = [(thread, name) for moment, thread, name in writes if started <= moment <= ended]
    frame_thread = [(thread, name) for thread, name in inside if thread == "sim-coach-recorder"]
    assert not frame_thread, (
        f"the frame thread wrote {frame_thread} while rows were being written "
        f"(all writes: {[(thread, name) for _, thread, name in writes]})")
    assert inside, (
        f"no file was written during the drive at all, so this test measured nothing: "
        f"{[(thread, name) for _, thread, name in writes]}")
    stats = (read_json(folder / "session.json").get("recorder_stats") or {})
    assert stats.get("meta_deferred", 0) >= 1, (
        f"no frame deferred a metadata write, so this test measured nothing: {stats}")
    assert stats.get("meta_writes", 0) >= 1, (
        f"the writer thread never wrote the adopted metadata: {stats}")


def test_the_adopted_rate_reaches_the_disk_without_the_frame_path(tmp_path: Path,
                                                                monkeypatch) -> None:
    """The other half of the rule: deferring may not starve a reader.

    A page reads `session.json` for the drive's name and rate, so the change has to land — the writer
    thread wakes at least every `take(0.5)` seconds, and this is the number the rig's report can
    check: the adopted rate is in the file within a second of the frame that adopted it.
    """
    _held_writes(monkeypatch)
    adapter = _JumpingRate(_rows(), jump_after=40, slow_hz=30.0)
    service = RecorderService(adapter, tmp_path)
    service.start()
    try:
        deadline = time.monotonic() + 5.0
        folder = None
        while time.monotonic() < deadline and folder is None:
            time.sleep(0.05)
            # the folder being written *now*, not the one of the last close: `state()` is the page's
            # own answer to "which drive is this?" and it names the open recorder's folder
            name = service.state().get("session_id")
            folder = tmp_path / name if name else None
        assert folder is not None and folder.is_dir()
        # the source steps to 30 Hz at frame 40 (~1 s in); the file must say so within a second
        seen = False
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            payload = read_json(folder / "session.json")
            if float(payload.get("sample_hz") or 0.0) == pytest.approx(30.0, abs=0.01):
                seen = True
                break
            time.sleep(0.02)
        assert seen, ("the adopted rate never reached session.json: "
                      f"{read_json(folder / 'session.json').get('sample_hz')}")
    finally:
        adapter.silent = True
        time.sleep(0.02)
        service.stop()


def test_a_library_caller_still_gets_the_write_before_update_returns(tmp_path: Path) -> None:
    """`frame_writes=True` is the default, and it must stay the default.

    `Recorder` is also a library: `tests/test_v01.py` reads `session.json` immediately after
    `update_from_source` and expects the game's numbers to be there. That contract is not what the
    app wants (its caller is the frame loop), so the app asks for the other arm explicitly — and if
    a future change flipped the default, this test says which behaviour the tree promised.
    """
    from core.contract import SessionMeta
    from ingest.recorder import Recorder

    meta = SessionMeta(track="T", layout="L", car="C", car_class="K",
                       date_utc="2026-01-01T00:00:00Z", game="AMS2", source="x",
                       sample_hz=3.76, track_length_m=0.0)
    recorder = Recorder(tmp_path, meta, {"channels": {}}, stream=False)
    assert recorder.frame_writes is True, "a library caller's session.json must be written at once"
    recorder.update_from_source(track_length_m=25_389.48, sample_hz=31.9)
    payload = read_json(recorder.folder.root / "session.json")
    assert payload["track_length_m"] == pytest.approx(25_389.48)
    assert payload["sample_hz"] == pytest.approx(31.9)
    recorder.close()


def test_no_recorder_stat_is_dropped_from_the_metadata_block(tmp_path: Path) -> None:
    """The block the rig reads (`recorder_stats`) must carry this release's numbers by name.

    The rig's reports quote keys out of `session.json` (`max_row_gap_s`, `updates_missed`,
    `lap_write_ms`, `after_work_gate`, ...), and a key that quietly disappears costs a rig run. The
    four this item adds are asserted here so a refactor cannot drop one silently.
    """
    gaps, folder, _window = _drive_service(tmp_path, seconds=3.0, jump_after=30)
    stats = (read_json(folder / "session.json").get("recorder_stats") or {})
    for key in ("meta_writes", "meta_write_ms", "max_meta_write_ms", "meta_deferred"):
        assert key in stats, f"{key} is missing from recorder_stats: {sorted(stats)}"
    assert isinstance(stats["meta_write_ms"], list)
