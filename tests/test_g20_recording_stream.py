"""G20 — a session that is being recorded is not a damaged session.

FIX-LIST-5 G20, from the driver's Laguna Seca drive (2026-11-30, a SimHub session):

    On the Report of the session that was still being recorded the note said the stream "is
    truncated … recorder killed mid-write". After the session was ended the note was gone.

Nothing was wrong with the recording. `raw.csv.gz` is written one gzip member at a time and its
trailer is the last thing `close()` writes, so **every** stream read while the driver is out on track
ends in an unfinished last member — `core.csvio`'s `TAIL_TRUNCATED`, whose sentence and detail were
written for a killed recorder (rig F1) and were read on a live one. The shape of the bytes cannot tell
the two apart; the folder can. `session.inprogress`, written when the session opens and removed as the
last act of `close()`, is "a recorder is writing this folder" while the pid in it is still running
(`ingest.lifecycle.is_recording`, the same rule L7 gave `inspect`).

So the reader asks the folder, and the answer is a state of its own:

* `live` — the folder is being recorded now;
* `pending` — the tail is unfinished *because* of that: the last lap is being written, not lost;
* `damaged` — the writer is gone and the bytes are unfinished. That is the drive `recover` exists for,
  and the note the rig asked for in F1 stays for it, unchanged.

What is pinned here: the note is absent while the session is live and back the moment the writer is
gone (the same bytes, both ways); an unfinished tail of a live session is `pending` and not `damaged`,
so `read_raw(strict=True)`, `check.bat` F1 and the lap-delete refusal do not fire on a recording
either; a marker whose pid is dead is not a recording; and the real 11:34 drive, cut where a live
recorder has reached, behaves the same way on its own bytes.
"""

from __future__ import annotations

import gzip
import json
import shutil
import socket
import threading
import time
from collections import deque
from pathlib import Path

import pytest
from real_drives import drive, needs, require_stream

from core import csvio
from core.contract import AdapterConfig, Frame, SourceStatus
from core.csvio import TAIL_CLEAN, TAIL_TRUNCATED, read_raw, read_raw_stream
from ingest import lifecycle
from ingest.simhub import encode_frame, encode_hello
from ingest.synthetic import SyntheticTrack, write_session

REPO = Path(__file__).resolve().parent.parent
#: 4 laps, 42 MB: out-lap, the 16.79 s pause in lap 2, best lap 3. The stream a live recorder is
#: still appending to looks like this one cut short — one member, no trailer.
DRIVE_1134 = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")

#: The words the Laguna Seca Report printed, and the reason the driver sent the report (G20).
ALARM = ("truncated", "killed mid-write", "damaged", "unreadable")
#: The driver's own sentence for the other state ("say nothing, or ..."). `detail()` says it.
STILL_RECORDING = "still recording: the last lap is not finished yet"


def _unfinished_stream(path: Path) -> None:
    """Chop the gzip trailer off a real stream: exactly what a recorder still writing leaves."""
    path.write_bytes(path.read_bytes()[:-8])         # no CRC, no ISIZE


def _live_session(tmp_path: Path) -> Path:
    """A session folder as a recording in progress leaves it: unfinished member, marker alive."""
    base = tmp_path / "sessions"
    base.mkdir()
    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 11, corners=12, corner_radius_m=20.0)
    folder = write_session(base, track, laps=3)
    _unfinished_stream(folder / "raw.csv.gz")
    lifecycle.write_marker(folder)                   # {"pid": os.getpid(), ...}: this process lives
    csvio.clear_raw_cache()
    return folder


def _notes(report: dict) -> str:
    return " ".join(str(note) for note in report.get("notes") or [])


def test_the_marker_has_one_name() -> None:
    """`core/csvio.py` cannot import `ingest.lifecycle` at module scope (`/ingest` is optional for a
    reader), so the marker name is written twice — and must stay one name (G20)."""
    assert csvio.INPROGRESS == lifecycle.MARKER


# ----------------------------------------------------- 1. while it is being recorded: nothing is wrong
def test_a_stream_being_written_is_pending_not_damaged(tmp_path: Path) -> None:
    """The shape of the bytes is the same as a killed recorder's; the folder says which one it is."""
    folder = _live_session(tmp_path)
    stream = read_raw_stream(folder / "raw.csv.gz", strict=False, live=None)

    assert stream.tail == TAIL_TRUNCATED, "a live stream should end in an unfinished member"
    assert stream.live is True, "the folder's own marker says it is being recorded"
    assert stream.pending is True
    assert stream.damaged is False, stream.sentence()
    assert stream.tail_is_valid_member, "an unfinished member is being written, not broken"
    assert stream.rows_read > 0, "the rows the recorder flushed are still read"
    assert "truncated" not in stream.sentence(), stream.sentence()
    assert "still being written" in stream.sentence(), stream.sentence()
    assert stream.detail() == STILL_RECORDING, stream.detail()


def test_a_recording_does_not_fail_the_strict_reader_either(tmp_path: Path) -> None:
    """`read_raw(strict=True)`, `check.bat`'s F1 and the lap-delete refusal all ask `damaged`."""
    folder = _live_session(tmp_path)

    columns, rows = read_raw(folder / "raw.csv.gz")          # strict: it must not raise

    assert columns and rows, "a recording still reads"
    assert csvio.read_raw_stream(folder / "raw.csv.gz").damaged is False


def test_the_report_says_nothing_about_the_stream_while_the_session_is_recording(tmp_path: Path) -> None:
    """G20's own sentence: the note the Laguna Seca Report printed is not there, and nothing else is."""
    from analysis.report import build_report

    folder = _live_session(tmp_path)
    report = build_report(folder)
    text = _notes(report)

    for word in ALARM:
        assert word not in text, f"{word!r} on a session that is still recording: {text}"
    assert report["stream"]["recording"] is True
    assert report["stream"]["pending"] is True
    assert report["stream"]["damaged"] is False
    assert "not from the stream" not in text, text


def test_check_bat_does_not_call_a_recording_damaged(tmp_path: Path, capsys) -> None:
    """`check.bat` F1 is the verdict the rig reads by hand (FIX-LIST F1): on a folder being recorded
    it must confirm the stream and say it is still being written, not say SUSPECT."""
    from ingest.check import main as check_main

    folder = _live_session(tmp_path)
    capsys.readouterr()

    assert check_main([str(folder)]) == 0
    out = capsys.readouterr().out
    line = next(text for text in out.splitlines() if text.startswith("F1"))
    assert "CONFIRM" in line, line
    assert "still being written" in line, line
    assert "SUSPECT" not in line, line


# ------------------------------------------------------ 2. the writer is gone: the F1 note comes back
def test_the_same_bytes_are_damaged_once_the_session_has_ended(tmp_path: Path) -> None:
    """The other half of the driver's report: after the session ended the note was gone — because
    `close()` wrote the trailer. A recorder that dies instead leaves the same bytes and the note."""
    from analysis.report import build_report

    folder = _live_session(tmp_path)
    before = (folder / "raw.csv.gz").read_bytes()
    assert "truncated" not in _notes(build_report(folder))

    lifecycle.clear_marker(folder)                           # the writer is gone, the bytes are not
    csvio.clear_raw_cache()

    assert (folder / "raw.csv.gz").read_bytes() == before, "the test must not change the bytes"
    stream = read_raw_stream(folder / "raw.csv.gz", strict=False)
    assert stream.live is False and stream.pending is False
    assert stream.damaged is True and stream.tail == TAIL_TRUNCATED
    assert "truncated" in stream.sentence(), stream.sentence()
    assert "recorder killed mid-write" in stream.detail(), stream.detail()
    with pytest.raises(EOFError):
        read_raw(folder / "raw.csv.gz")                      # the behaviour recover was built around

    text = _notes(build_report(folder))
    assert "truncated" in text and "killed mid-write" in text, text
    assert "not from the stream" in text, text


def test_a_marker_left_by_a_dead_recorder_is_not_a_recording(tmp_path: Path) -> None:
    """The interrupted folder `repair_at_start` exists for: the marker is there, its process is not.

    `pid -1` is `pid_is_running`'s "never a running process" and is the same on every platform, so
    this test does not need a child process of its own to die.
    """
    folder = _live_session(tmp_path)
    (folder / "session.inprogress").write_text(json.dumps({"pid": -1, "opened": 0.0}),
                                               encoding="utf-8")
    csvio.clear_raw_cache()

    assert lifecycle.is_recording(folder) is False
    assert lifecycle.inspect(folder) == lifecycle.REPAIR
    stream = read_raw_stream(folder / "raw.csv.gz", strict=False)
    assert stream.live is False and stream.pending is False and stream.damaged is True


def test_a_stream_nobody_claims_is_read_exactly_as_before(tmp_path: Path) -> None:
    """No marker at all: the reader's old answer, unchanged (nothing about F1 moved)."""
    folder = _live_session(tmp_path)
    lifecycle.clear_marker(folder)
    csvio.clear_raw_cache()

    stream = read_raw_stream(folder / "raw.csv.gz", strict=False)
    assert stream.live is False and stream.pending is False and stream.damaged is True
    assert "still being written" not in stream.sentence()


def test_an_intact_live_stream_is_still_intact(tmp_path: Path) -> None:
    """A recording whose last member *is* finished (the moment after a flush and a close of a member,
    or an empty file) is not "pending" either: `pending` is the unfinished tail, not the marker."""
    base = tmp_path / "sessions"
    base.mkdir()
    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 11, corners=12, corner_radius_m=20.0)
    folder = write_session(base, track, laps=1)              # closed: the member has its trailer
    lifecycle.write_marker(folder)
    csvio.clear_raw_cache()

    stream = read_raw_stream(folder / "raw.csv.gz", strict=False)
    assert stream.live is True and stream.tail == TAIL_CLEAN
    assert stream.pending is False and stream.damaged is False
    assert stream.sentence().startswith("the stream is intact"), stream.sentence()


# ------------------------------------------------------------ 3. the real drive's own bytes (G20)
@needs(DRIVE_1134, "the 2026-11-29 11:34 drive")
def test_the_real_drive_cut_where_a_live_recorder_has_reached(tmp_path: Path) -> None:
    """The 11:34 drive's stream, cut where a recorder still appending has got to.

    The bytes are real (one member of a real drive, minus its trailer), so the row count, the tail
    shape and the sentence are the ones a live page would produce. With the marker of a live process
    the Report says nothing; with the marker gone the same bytes are the F1 note, in full.

    The bytes are the drive's **stream**, so a drive the driver converted has nothing here:
    `ingest.convert` removed 11:34's intact `raw.csv.gz` when it made `laps/lap_NNN.colz` the
    recording, and a record is written closed — there is no half-written member to cut. Rig check
    2026-12-06 §10: this read `raw.csv.gz` by hand and failed `FileNotFoundError` on the converted
    drive. `require_stream` skips with the drive and its shape, the rule of the converted-drive tail.
    """
    from analysis.report import build_report

    stream_path = require_stream(DRIVE_1134, "the 2026-11-29 11:34 drive")
    source = tmp_path / "sessions" / DRIVE_1134.name
    source.mkdir(parents=True)
    for name in ("session.json", "channels.json"):
        shutil.copy2(DRIVE_1134 / name, source / name)
    raw = source / "raw.csv.gz"
    whole = stream_path.read_bytes()
    raw.write_bytes(whole[: int(len(whole) * 0.6)])          # still writing: no trailer yet
    lifecycle.write_marker(source)
    csvio.clear_raw_cache()

    live = read_raw_stream(raw, strict=False)
    assert live.tail == TAIL_TRUNCATED and live.live and live.pending
    assert live.damaged is False, live.sentence()
    assert live.rows_read > 1000, live.rows_read              # a real drive's own rows
    assert live.detail() == STILL_RECORDING
    assert "truncated" not in _notes(build_report(source))

    lifecycle.clear_marker(source)
    csvio.clear_raw_cache()
    ended = read_raw_stream(raw, strict=False)
    assert ended.rows_read == live.rows_read, "the same bytes hold the same rows"
    assert ended.damaged is True and ended.pending is False
    text = _notes(build_report(source))
    assert "truncated" in text and "killed mid-write" in text, text

# ---------------------------------------- 4. a session the driver ended stays ended (v0.3.30)
#
# The rig, 2026-12-06 20:13: three minutes after `POST /api/session/end` closed the PB drive, with
# AMS2 still open and *paused*, the **SimHub window opened `2026-12-06_1913…` and recorded**; the
# native window did not. `_detach_current` sets `self._key = None`, so the next frame that carries a
# known identity is "no recorder, no key" — a new session — and the bridge kept publishing while the
# game was paused. The native window only escaped because its source reports the pause and `_consume`
# drops paused frames: a pause is a *source* fact, and "this session is finished" is the driver's.
# `REOPEN_MOVE_M` in `ingest/service.py` is the predicate; this section proves it on the wire, on a
# scripted source, and pins that a real drive still opens a session when nothing was ended.
#
# The wire tests use the rig's own shape: a **SimHub window** (2026-11-29 19:01, recorded through this
# very receiver) replayed with `encode_frame`/`encode_hello` into a real `SimHubAdapter` on
# 127.0.0.1, driving a real `RecorderService`. Its lap 2 begins with the car standing in the pit box
# (297.6 m, 0.0–0.7 km/h for the first 200 rows) and is moving by row 249 — which is exactly the
# sequence the rig saw: a game that publishes while the car does not move.

#: The window the wire test replays: 7 laps, 122,752 rows at 35.03 Hz, `source: simhub`.
SIMHUB_WINDOW = drive("2026-11-29_1901_ams2_nurburgring-2020_formula-hitech-gen1-model3")

#: What fits in one §11 datagram, in the names `encode_frame` takes: the plugin's own channel list
#: (`simhub/SimCoachBridge.cs::ChannelSources`). The lap record's other 60 columns stay on disk.
WIRE_CHANNELS = ("speed_kmh", "throttle", "brake", "clutch", "gear", "rpm", "max_rpm", "steering",
                 "lap_dist_m", "fuel_l", "lat_g", "long_g", "yaw_rate_dps", "lap_valid")

#: One sender for every wire test, as `tests/test_simhub.py` has: the transport is the bridge's own.
_SENDER = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)


class _Bridge:
    """The plugin's side of §11: one datagram per frame on a strictly increasing millisecond clock.

    35 Hz is the rate this window was recorded at (`session.json` `sample_hz` 35.03), so a replay of
    its rows through the wire has the intervals the drive had. The clock is the *plugin's* (an integer
    millisecond counter), not the row's `t_s`: the receiver rebases ours onto a session clock anyway,
    and a monotonic counter is what keeps a `t` that goes backwards — which the receiver reads as a
    plugin reload — out of the test.
    """

    def __init__(self, adapter, hz: float = 35.03) -> None:
        self.adapter = adapter
        self.t_ms = 0.0
        self.step_ms = 1000.0 / hz

    def send(self, values: dict, *, lap: int | None = None) -> None:
        _SENDER.sendto(encode_frame(self.t_ms, values, lap=lap, paused=False),
                       ("127.0.0.1", self.adapter.port()))
        self.t_ms += self.step_ms

    def hello(self, **kwargs: object) -> None:
        _SENDER.sendto(encode_hello(**kwargs), ("127.0.0.1", self.adapter.port()))


def _wire_values(row: dict, *, fuel: float | None = None) -> dict:
    """One lap row as the plugin would send it: the channels it carries, and nothing invented."""
    values = {name: row.get(name) for name in WIRE_CHANNELS if row.get(name) is not None}
    if fuel is not None:
        values["fuel_l"] = fuel               # a frozen game still moves a digit now and then
    return values


def _wait(predicate, *, timeout: float = 20.0, what: str = "the service") -> None:
    """Wait for a state the service reaches on its own thread, and say what never happened."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.005)
    raise AssertionError(f"timed out after {timeout:.0f} s waiting for {what}")


def _held(service) -> int:
    return int((service.state().get("ended") or {}).get("held") or 0)


def _lap_rows(what: str, number: int) -> list[dict]:
    """A real drive's lap rows, read **without building anything** beside the drive's own files.

    `real_drives.lap` is the tree's shape-independent way in, and it is what a *reading* test should
    use — but `laps.columns.rows_for` builds the `lap_NNN.colz` store when one is missing or stale, and
    a test may not write into the drive it is reading (`tests/test_g56_diagnostics.py::_read_laps` says
    the same thing for the same reason). So: the store when it is already there, the text otherwise —
    `build=False` raises rather than writing, and the CSV is the fallback for a lap that has only text.
    """
    from core.csvio import read_csv
    from laps import columns as lap_columns
    from real_drives import missing

    if missing(SIMHUB_WINDOW):
        pytest.skip(f"{what} is in neither sessions/ nor .scratch/ on this machine")
    path = lap_columns.lap_file_of(SIMHUB_WINDOW / "laps" / f"lap_{number:03d}.csv")
    try:
        rows = lap_columns.load(path, build=False).dict_rows()
    except (lap_columns.StoreError, OSError, EOFError):
        _columns, rows = read_csv(path if path.suffix == ".csv" else path.with_suffix(".csv"))
    # a number the driver's own copy decides, so it is a skip and not a failure (`real_drives.pinned`'s
    # rule): the drive uses rows 0–120 to open the session and resumes at row 280
    if len(rows) < 420:
        pytest.skip(f"{what} lap {number} has only {len(rows)} rows; this test drives the first 120 "
                    f"and resumes at row 280, which is one of the driver's own drives and not a "
                    f"number this test may assume")
    return rows


def test_the_simhub_window_does_not_open_a_folder_after_the_session_was_ended(
        tmp_path: Path) -> None:
    """The rig's own shape on the wire: publish, end, keep publishing a frozen car, then drive.

    *The SimHub window starts a new recording by itself after the session is ended* (rig 2026-12-06).
    This is that sequence, on the drive's own rows: 120 rows of lap 2 from the pit box, `end_session`,
    then 60 frames of the car **exactly where it stood** — the values of the last row, with `fuel_l`
    moving by a thousandth a frame, which is all a paused game needs to publish a §11 frame (and what
    an old plugin, with no `paused` key, does not distinguish from driving) — and then the drive
    resumes at 324 m.

    What it pins: **no folder** while the car does not move (`state()["ended"]` says how many frames
    were held, which is also the proof that the frames arrived rather than being lost), and **a
    folder** as soon as the car has driven 20 m past where it stopped.
    """
    from core.session import read_json
    from ingest.service import RecorderService
    from ingest.simhub import SimHubAdapter

    rows = _lap_rows("the 2026-11-29 19:01 SimHub window", 2)
    meta = read_json(SIMHUB_WINDOW / "session.json")
    adapter = SimHubAdapter(0)
    adapter.open(AdapterConfig())
    assert adapter.status().error is None, adapter.status().message
    service = RecorderService(adapter, tmp_path / "sessions")
    service.start()
    try:
        bridge = _Bridge(adapter)
        bridge.hello(game=meta.get("game"), track=meta.get("track"), layout=meta.get("layout"),
                     car=meta.get("car"), car_class=meta.get("car_class"),
                     hz=meta.get("sample_hz"), units="canonical")
        _wait(lambda: service.state()["connected"],
              what="the receiver to take the hello (identity AMS2 / Nürburgring / F-HiTech)")

        # 1. the drive: the window's own rows, out of the pit box and standing there. Not all 120
        # become rows — a car standing still republishes identical values, and the receiver drops an
        # exact repeat (§11 B6: 14 % of the rig's own datagrams were repeats) — so the wait is for the
        # session to be open and writing, not for a count that the source decides.
        for row in rows[:120]:
            bridge.send(_wire_values(row), lap=1)
        _wait(lambda: service.state()["frames_written"] >= 100,
              what="the window's first rows to be written")
        first = service.state()["session_id"]
        assert first and service.state()["recording"] is True, service.state()
        anchor = rows[119]["lap_dist_m"]

        # 2. the driver ends it, and the game keeps publishing the car where it stood
        ended = service.end_session()
        assert ended["ended"] is True and ended["session_id"] == first, ended
        # `index + 1`: a frame identical to the one before it is a repeat and the receiver drops it
        # (§11 B6), and the last row of the drive is exactly what this is a copy of
        for index in range(60):
            bridge.send(_wire_values(rows[119], fuel=49.0 + (index + 1) * 0.001), lap=1)
        # One of two things happens here, and the wait accepts either so that the *bug* is what fails
        # on an old build rather than a missing state field: the frames are held back and counted, or
        # a folder opens — which is the rig's 2026-12-06 20:13, because `_detach_current` had set
        # `_key` to None and "known identity, no recorder" was a new session.
        _wait(lambda: _held(service) >= 60 or service.state()["recording"] is True,
              what="60 frames of a frozen car to be held back (or the old bug's new folder)")
        assert service.state()["recording"] is False, \
            "a folder was opened while the car had not moved — the rig's 2026-12-06 20:13 bug"
        state = service.state()
        # the anchor is the last *recorded* frame, which is in the pit box the whole time: rows 0–200
        # of this lap stand inside 0.05 m of each other (297.601 → 297.572 measured)
        assert state["ended"]["lap_dist_m"] == pytest.approx(anchor, abs=1.0), state["ended"]
        assert state["ended"]["session_id"] == first, state["ended"]
        assert "the session was ended from the page" in (state["message"] or ""), state["message"]
        assert "20 m" in (state["message"] or ""), state["message"]
        assert len(list((tmp_path / "sessions").glob("*/session.json"))) == 1, \
            "a folder was opened while the car had not moved"

        # 3. the drive resumes: 324 m is 27 m past the anchor, so the latch lifts inside this batch
        for row in rows[280:400]:
            bridge.send(_wire_values(row), lap=1)
        _wait(lambda: service.state()["recording"] is True,
              what="the session to reopen once the car had driven 20 m")
        _wait(lambda: service.state()["frames_written"] > 0, what="the new folder's first rows")
        second = service.state()["session_id"]
        assert second and second != first, (first, second)
        assert service.state()["ended"] is None, service.state()["ended"]
        assert len(list((tmp_path / "sessions").glob("*/session.json"))) == 2
    finally:
        service.stop()


class _Source:
    """One frame per `read()`, pushed by the test, with a status the test may change.

    The same shape as `tests/test_session_end.py`'s `_Feeder`: nothing here depends on wall-clock
    pacing, and an empty queue returns `[]` with `connected` True — a game that has stopped publishing
    but has not gone away, which is the state the latch must survive.
    """

    def __init__(self, *, source_id: str = "feeder") -> None:
        self.source_id = source_id
        self._cv = threading.Condition()
        self._frames: deque[Frame] = deque()
        self.status_ = SourceStatus(connected=True, game="AMS2", track="Test Ring", layout="GP",
                                    car="F-HIT G1", car_class="F-HIT",
                                    track_length_m=4_300.0, sample_hz_measured=60.0)

    def push(self, frames: list[Frame]) -> None:
        with self._cv:
            self._frames.extend(frames)
            self._cv.notify_all()

    def read(self) -> list[Frame]:
        with self._cv:
            if not self._frames:
                self._cv.wait(0.02)
            return [self._frames.popleft()] if self._frames else []

    def open(self, cfg) -> None: pass
    def close(self) -> None: pass
    def status(self) -> SourceStatus: return self.status_
    def channels(self) -> dict[str, bool]: return {"speed_kmh": True, "lap_dist_m": True}
    def provenance(self) -> dict: return {"distance_source": "game"}


def _car(t0: float, *, dist: float, speed: float, count: int, step_m: float = 5.0,
         lap: int = 1) -> list[Frame]:
    """`count` frames of a car at `speed` km/h, `step_m` apart, on one lap of the test ring."""
    return [Frame(t_s=t0 + index * 0.02, lap=lap,
                  values={"lap_dist_m": dist + index * step_m, "speed_kmh": speed,
                          "lap_valid": 1, "throttle": 1.0, "gear": 4})
            for index in range(count)]


def test_an_ended_session_is_not_reopened_by_a_latched_speed(tmp_path: Path) -> None:
    """The 2026-11-29 11:34 drive's 16.5 s hole, as the predicate: a frozen car keeps its speed.

    `tests/test_g56_diagnostics.py::attribute` names that shape — *"a car frozen with its speed latched
    is a pause"* — so a speed threshold alone would reopen the rig's folder on the first frame. The
    distance is what a pause cannot fake, and it is the test that decides.
    """
    from ingest.service import RecorderService

    source = _Source()
    service = RecorderService(source, tmp_path)
    service.start()
    try:
        source.push(_car(0.0, dist=4_000.0, speed=67.0, count=40))
        _wait(lambda: service.state()["frames_written"] == 40, what="the first 40 rows")
        first = service.state()["session_id"]
        assert service.end_session()["ended"] is True

        # the car is where it was, at 67 km/h for ever: every frame of a frozen game looks like this
        frozen = [Frame(t_s=1.0 + index * 0.02, lap=1,
                        values={"lap_dist_m": 4_195.0, "speed_kmh": 67.0, "lap_valid": 1})
                  for index in range(30)]
        source.push(frozen)
        _wait(lambda: _held(service) >= 30 or service.state()["recording"] is True,
              what="30 frozen frames to be held back (or the old bug's new folder)")
        assert service.state()["recording"] is False, \
            "a frozen car at a latched 67 km/h reopened the session"
        assert service.state()["session_id"] == first
        assert service.state()["ended"]["speed_kmh"] == pytest.approx(67.0)

        # ...and five metres of creep is not "the car moved again" either
        source.push(_car(2.0, dist=4_195.0, speed=8.0, count=4, step_m=1.0))
        _wait(lambda: _held(service) >= 34, what="the four creep frames")
        assert service.state()["recording"] is False, "5 m of creep reopened the session"

        # ...but the next stint, 25 m later, does open one
        source.push(_car(3.0, dist=4_195.0, speed=60.0, count=6, step_m=5.0))
        _wait(lambda: service.state()["recording"] is True,
              what="the session to reopen 25 m into the next stint")
        assert service.state()["session_id"] != first
    finally:
        service.stop()


def test_a_reset_to_the_pit_box_does_not_reopen_and_the_drive_out_of_it_does(
        tmp_path: Path) -> None:
    """A distance that jumps is not travel. The `20 m` must be driven from where the car *is*.

    Ending a session and then restarting one (or stepping into the pit box) puts the car hundreds of
    metres away with the speed at zero. That is not "the car moves again", so the latch stays down —
    and it moves its anchor to the car, or the pit-box out-lap would have to drive back past the old
    position before anything was recorded again.
    """
    from ingest.service import RecorderService

    source = _Source()
    service = RecorderService(source, tmp_path)
    service.start()
    try:
        source.push(_car(0.0, dist=3_000.0, speed=90.0, count=40))
        _wait(lambda: service.state()["frames_written"] == 40, what="the first 40 rows")
        first = service.state()["session_id"]
        assert service.end_session()["ended"] is True

        # the game teleports the car to the pit box, stationary: 12 m, 0 km/h, no lap change
        source.push([Frame(t_s=1.0, lap=1, values={"lap_dist_m": 12.0, "speed_kmh": 0.0})])
        _wait(lambda: _held(service) >= 1 or service.state()["recording"] is True,
              what="the teleport frame to be held back (or the old bug's new folder)")
        assert service.state()["recording"] is False, "a teleport reopened the session"
        assert service.state()["ended"]["resets"] == 1, service.state()["ended"]
        assert service.state()["ended"]["lap_dist_m"] == pytest.approx(12.0)

        # ...and driving 20 m out of the pit box opens the next stint
        source.push(_car(1.1, dist=12.0, speed=50.0, count=6, step_m=5.0))
        _wait(lambda: service.state()["recording"] is True,
              what="the session to reopen 20 m out of the pit box")
        assert service.state()["session_id"] != first
    finally:
        service.stop()


def test_a_new_track_reopens_the_session_without_the_car_moving(tmp_path: Path) -> None:
    """The other half of "or the session changes": a different track is a different session."""
    from ingest.service import RecorderService

    source = _Source()
    service = RecorderService(source, tmp_path)
    service.start()
    try:
        source.push(_car(0.0, dist=1_000.0, speed=80.0, count=20))
        _wait(lambda: service.state()["frames_written"] == 20, what="the first 20 rows")
        first = service.state()["session_id"]
        assert service.end_session()["ended"] is True

        source.status_.track = "Some Other Ring"
        source.push([Frame(t_s=1.0, lap=1, values={"lap_dist_m": 1_095.0, "speed_kmh": 0.0})])
        _wait(lambda: service.state()["recording"] is True,
              what="the session to reopen on a new track")
        assert service.state()["session_id"] != first
    finally:
        service.stop()


def test_a_native_pause_and_end_holds_until_the_car_drives(tmp_path: Path) -> None:
    """The native path, which is the one that *did not* record on the rig: keep it that way.

    AMS2's own pause flag stops the frames being written (`_consume`), so the rig's native window
    survived the bug by accident. The latch must not make a real native drive *worse*: after the
    driver ends a session in a pit box, unpausing with the car still there writes nothing, and the
    out-lap opens the next folder — the same answer, from the same anchor.
    """
    from ingest.service import RecorderService

    source = _Source(source_id="native_ams2")
    service = RecorderService(source, tmp_path)
    service.start()
    try:
        source.push(_car(0.0, dist=500.0, speed=120.0, count=30))
        _wait(lambda: service.state()["frames_written"] == 30, what="the first 30 rows")
        first = service.state()["session_id"]

        source.status_.paused = True            # the game is paused: frames are read and dropped
        source.push([Frame(t_s=0.6, lap=1, values={"lap_dist_m": 645.0, "speed_kmh": 120.0})])
        time.sleep(0.05)
        assert service.end_session()["ended"] is True
        assert service.state()["ended"] is not None

        source.status_.paused = False           # unpaused in the pit box: the car has not moved
        source.push([Frame(t_s=1.0, lap=1, values={"lap_dist_m": 645.0, "speed_kmh": 0.0})])
        _wait(lambda: _held(service) >= 1 or service.state()["recording"] is True,
              what="the unpause frame to be held back (or the old bug's new folder)")
        assert service.state()["recording"] is False
        assert service.state()["session_id"] == first

        source.push(_car(1.1, dist=645.0, speed=40.0, count=8, step_m=5.0))
        _wait(lambda: service.state()["recording"] is True, what="the out-lap's first 20 m")
        assert service.state()["session_id"] != first
    finally:
        service.stop()


def test_ending_nothing_arms_nothing(tmp_path: Path) -> None:
    """`POST /api/session/end` with no session open must not leave a latch behind it."""
    from ingest.service import RecorderService

    source = _Source()
    service = RecorderService(source, tmp_path)
    service.start()
    try:
        result = service.end_session()
        assert result == {"ok": True, "ended": False, "session_id": None}, result
        assert service.state()["ended"] is None, service.state()["ended"]
        assert service.state()["message"] in (None, "") or "ended" not in service.state()["message"]
        source.push(_car(0.0, dist=10.0, speed=50.0, count=5))
        _wait(lambda: service.state()["recording"] is True,
              what="a plain start with nothing ended before it")
    finally:
        service.stop()


def test_a_real_drive_still_opens_a_session(tmp_path: Path) -> None:
    """No regression on the drive path: a real native recording opens a folder and writes its rows.

    The latch is armed by the button and by nothing else, so a replay of a real drive — here the
    2026-11-29 11:34 window, the one `test_g56_diagnostics.py` reads for its holes — must open exactly
    one folder and record it, as it did before v0.3.30. `require_stream` skips with the drive's shape
    when the conversion removed `raw.csv.gz`, which is the shape of every drive on the rig.
    """
    from core.contract import AdapterConfig as Cfg
    from ingest.replay import ReplayAdapter
    from ingest.service import RecorderService

    stream = require_stream(DRIVE_1134, "the 2026-11-29 11:34 drive")
    assert stream.is_file()
    service = RecorderService(ReplayAdapter(), tmp_path / "sessions",
                              Cfg(session_path=str(DRIVE_1134), replay_speed=0))
    service.start()
    try:
        _wait(lambda: service.state()["frames_written"] > 1_000,
              what="the 11:34 drive to be replayed into a session", timeout=60.0)
        assert service.state()["ended"] is None
        assert service.state()["recording"] is True
    finally:
        service.stop()
    folders = list((tmp_path / "sessions").glob("*/session.json"))
    assert len(folders) == 1, [folder.name for folder in folders]


# ------------------------------------- 5. the game's process is gone (v0.3.31)
#
# The rig, 2026-12-07: **AMS2 was closed and the SimHub window kept recording**; the native window
# ended by itself and the driver ended the SimHub one by hand. The native adapter reads AMS2's shared
# memory, so the game's exit takes the section with it; the SimHub adapter reads a socket, and a
# socket cannot see a process — `connected` there means "the bridge is alive", which is a different
# sentence. The bridge's own `DataUpdate` returns before sending when `data.GameRunning` is false, so
# a dead game *should* look like silence — but so does a pause menu, and on the rig the bridge kept
# sending, so the 120 s pause patience never expired and the window never ended.
#
# `ingest/simhub.py::game_present` asks the operating system instead, and `ingest/service.py` ends the
# session after `GAME_GONE_S` of absence — through v0.3.30's own latch, so no frame can open a folder
# the driver did not ask for. These tests drive that on the wire with the rig's window and a probe
# that says when the game is there; the *rule* that reads the process table is `game_in`, measured
# here on the rig's own executable names.

def test_the_game_is_matched_by_its_own_executable_name() -> None:
    """`game_in` on the names the rig's Task Manager shows — the rule, without a Windows machine.

    AMS2's executable is the AVX build (`AMS2AVX.exe`), and the token is the id the hello is
    corrected to (`AMS2` -> `ams2`). SimHub itself must never match: it is the bridge, not the game,
    and it is still running when the game has gone.
    """
    from ingest.simhub import game_in

    assert game_in(["AMS2AVX.exe", "SimHubWPF.exe"], "AMS2") is True
    assert game_in(["ams2.exe"], "Automobilista 2") is True      # the alias the hello carries
    assert game_in(["SimHubWPF.exe", "python.exe"], "AMS2") is False
    # a game this build knows no executable for is **unknown**, never absent: a wrong name would end
    # a live window, and nothing here could tell
    assert game_in(["rFactor2.exe"], "rFactor2") is None
    assert game_in(None, "AMS2") is None
    assert game_in(["AMS2AVX.exe"], None) is None


def test_the_probe_is_asked_once_per_interval_and_tonight_s_game_is_ams2() -> None:
    """`SimHubAdapter.game_present` throttles the walk and says nothing before a hello names a game."""
    import ingest.simhub as simhub

    asked: list[str | None] = []

    def probe(game: str | None) -> bool | None:
        asked.append(game)
        return True

    adapter = simhub.SimHubAdapter(0, probe=probe)
    assert adapter.game_present() is None, "a source that has not named a game has nothing to look for"
    adapter._status.game = "AMS2"
    assert adapter.game_present() is True
    assert adapter.game_present() is True
    assert len(asked) == 1, asked          # two calls inside GAME_PROBE_S, one look at the table
    adapter._probe_at = None                # ...and the next interval asks again
    assert adapter.game_present() is True
    assert len(asked) == 2, asked


def test_the_native_window_asks_the_same_question_of_the_same_rule() -> None:
    """The rig's §8, the other window: **both windows use one rule**, and it is the process table.

    The rig, 2026-12-08: both sessions were ended with `POST /api/session/end`, then AMS2 was closed.
    The SimHub window passed — "the game's process is gone: the window has let go of it" at 10.4 s —
    and the native window went `connected: false` at 0.1 s and kept the **ended** sentence for the
    rest of the check. The native adapter had no `game_present` at all, so the rule could not fire:
    `ingest.service._game_has_gone` clears its clock when the source cannot say.

    It says now, and this pins the three halves of the answer:

    * `None` — unknown — until `$pcars2$` has been mapped once in this run: a window that has never
      seen the game must not claim it has gone (the adapter's own "start AMS2 and set Options ->
      System -> Shared Memory…" is the sentence a driver starting up needs);
    * `True` while the section is mapped **and publishing** — without asking the table: a game paused
      in its menus stops publishing but is still there, and ending a live stint is the failure the rig
      cares about (2026-12-07). v0.3.35 makes the map *and* a frame within `STALE_SECONDS` the test,
      because AMS2 leaves the section behind as a frozen snapshot and our own mapping keeps its name
      alive: on the rig the native window answered "present" for ever on a dead game (§5);
    * the table's answer, throttled to `GAME_PROBE_S`, once the section has gone **or gone quiet**.
    """
    import ingest.simhub as simhub_module
    from ingest.ams2.native import AMS2Adapter

    asked: list[str] = []

    def probe(game: str | None) -> bool | None:
        asked.append(str(game))
        return False

    adapter = AMS2Adapter(probe=probe)
    assert adapter.game_present() is None, "a window that has never seen the game said it had gone"
    assert asked == [], "the table was walked before the game had ever been seen"
    adapter._game_seen = True                       # the section was mapped earlier in this run
    assert adapter.game_present() is False, "the native window cannot see that its game has gone"
    assert asked == ["AMS2"], asked
    assert adapter.game_present() is False
    assert len(asked) == 1, asked                   # two calls inside GAME_PROBE_S, one look
    adapter._probe_at = None
    adapter.game_present()
    assert len(asked) == 2, asked
    # ...and a mapped section is the game being there only while it is **publishing**: a section that
    # has not moved is the snapshot AMS2 leaves behind, and the table answers for it (v0.3.35, rig §5)
    adapter._handle = object()
    adapter._probe_at = None
    adapter._last_frame_at = time.perf_counter()          # a frame just arrived: the game is there
    assert adapter.game_present() is True
    assert len(asked) == 2, "a live section cost a walk of the process table"
    adapter._last_frame_at = time.perf_counter() - 10.0   # the section has stopped publishing
    adapter._probe_at = None
    assert adapter.game_present() is False, "a frozen section was read as a running game"
    assert len(asked) == 3, asked
    # the module's own throttle and executable table are the SimHub window's, not a second copy
    assert adapter.game_present.__doc__ and "game_process_present" in adapter.game_present.__doc__
    assert simhub_module.GAME_PROBE_S > 0


def test_the_native_window_says_the_game_is_gone_where_the_page_ended_it(tmp_path: Path,
                                                                        monkeypatch) -> None:
    """The rig's §8 exactly, on the native window's own state: the message must change.

    Ended from the page, then the game's section goes and stays gone: after `GAME_GONE_S` the one line
    the page shows is the game's absence — *"the game's process is gone: the window has let go of it"* —
    and not *"the session was ended from the page … nothing is recorded until the car moves 20 m"*,
    which is true of a car that no longer exists. The ended fact stays in `ended` for anything that
    asks it (v0.3.33's rule, now applied to both windows).
    """
    import ingest.service as service_module
    from core.contract import AdapterConfig, Frame
    from ingest.ams2.native import AMS2Adapter
    from ingest.service import RecorderService

    monkeypatch.setattr(service_module, "GAME_GONE_S", 0.05)
    adapter = AMS2Adapter(probe=lambda game: False)
    adapter.open(AdapterConfig())                    # off Windows this only says so; it does not open
    adapter._game_seen = True                        # the section was mapped earlier in this run
    adapter._status.connected = False                # ...and it is gone now, as the rig saw at 0.1 s
    service = RecorderService(adapter, tmp_path)
    try:
        service._stopped = {"session_id": "2026-12-08_2254_ams2_nurburgring-2020",
                            "lap": 2, "lap_dist_m": 12_345.0, "speed_kmh": 0.0,
                            "at": "2026-12-08T23:16:28Z", "held": 0, "resets": 0, "why": ""}
        assert "ended from the page" in service.state()["message"], service.state()["message"]
        service._reap_idle([Frame(t_s=1.0, values={"speed_kmh": 0.0}, lap=2)])
        time.sleep(0.05)
        service._reap_idle([])
        state = service.state()
        assert state["connected"] is False
        assert state["message"] == service_module.GAME_GONE_SENTENCE, state["message"]
        assert state["ended"] is not None, "the ended fact was thrown away with the message"
    finally:
        service.stop()


def test_the_window_ends_when_the_games_process_is_gone(tmp_path: Path, monkeypatch) -> None:
    """The rig's 2026-12-07 sequence on the wire: record, the game exits, the bridge keeps talking.

    *"When the game's process is gone, the SimHub window must end too."* The rows are the 19:01
    window's own (the car standing in the pit box), the game is declared gone one second into the
    drive, and the bridge goes on publishing a frozen car with a fuel digit moving — which is all a
    paused game needs to publish a §11 frame, and what the rig saw for twenty minutes.

    What it pins: the folder is **closed** (its marker gone, its `recorder_stats` written), the page
    says *why*, and **no second folder** opens while the game stays gone.
    """
    import ingest.service as service_module
    import ingest.simhub as simhub_module
    from core.session import read_json
    from ingest.service import RecorderService
    from ingest.simhub import SimHubAdapter

    # the two clocks, short enough to watch: the service's patience and the adapter's probe interval.
    # They are monkeypatched, not weakened: the rule being measured is "a run of polls that say
    # absent", and one second of it is the same rule as ten.
    monkeypatch.setattr(service_module, "GAME_GONE_S", 1.0)
    monkeypatch.setattr(simhub_module, "GAME_PROBE_S", 0.05)
    rows = _lap_rows("the 2026-11-29 19:01 SimHub window", 2)
    meta = read_json(SIMHUB_WINDOW / "session.json")
    game = {"present": True}
    adapter = SimHubAdapter(0, probe=lambda name: game["present"])
    adapter.open(AdapterConfig())
    assert adapter.status().error is None, adapter.status().message
    service = RecorderService(adapter, tmp_path / "sessions")
    service.start()
    try:
        bridge = _Bridge(adapter)
        bridge.hello(game=meta.get("game"), track=meta.get("track"), layout=meta.get("layout"),
                     car=meta.get("car"), car_class=meta.get("car_class"),
                     hz=meta.get("sample_hz"), units="canonical")
        _wait(lambda: service.state()["connected"], what="the receiver to take the hello")
        for row in rows[:120]:
            bridge.send(_wire_values(row), lap=2)
        _wait(lambda: service.state()["frames_written"] > 40,
              what="a session to open and record the pit-box rows")
        folder = next(iter((tmp_path / "sessions").iterdir()))
        assert (folder / "session.inprogress").is_file()

        # the game exits; the bridge keeps sending a frozen car (SimHub's own stale values, the digit
        # SimHub moves on its own) — a frame every 10 ms, so the socket is never silent and the
        # dropout rule cannot be what ends this window
        game["present"] = False
        frozen = _wire_values(rows[119])
        deadline = time.monotonic() + 20.0
        sent = 0
        while time.monotonic() < deadline and service.state()["recording"]:
            bridge.send(dict(frozen, fuel_l=40.0 + sent * 0.001), lap=2)
            sent += 1
            time.sleep(0.01)
        assert not service.state()["recording"], (
            f"the window did not end in 20 s while the game was gone ({sent} frozen frames sent)")
        #: **the sentence is the absence, at once** (v0.3.35, the rig's §5). Ending the session used to
        #: clear the gone clock ("the next session has its own clock"), so the page fell back to the
        #: *ended* line and the sentence the driver needs waited for a **second** `GAME_GONE_S`: the rig
        #: read it at 21–23 s where the target is 12.
        assert service.state()["message"] == service_module.GAME_GONE_SENTENCE, (
            service.state()["message"])
        ended = service.state()["ended"] or {}
        assert "no longer running" in (ended.get("why") or ""), ended
        assert ended.get("session_id") == folder.name, ended
        assert not (folder / "session.inprogress").exists(), "the close did not finish"
        payload = read_json(folder / "session.json")
        assert payload.get("recorder_stats", {}).get("rows"), payload.get("recorder_stats")

        # ...and the frozen bridge cannot open a second folder: the latch is v0.3.30's own
        for index in range(40):
            bridge.send(dict(frozen, fuel_l=60.0 + index * 0.001), lap=2)
            time.sleep(0.005)
        assert len(list((tmp_path / "sessions").iterdir())) == 1, "a folder opened after the game"
        assert service.state()["ended"], "the latch was dropped"
    finally:
        service.stop()


def test_a_source_that_cannot_say_whether_the_game_runs_never_ends_the_window(
        tmp_path: Path, monkeypatch) -> None:
    """The other half of the rule: **unknown is not absent**.

    A replay and a synthetic feed have no `game_present` at all, and a SimHub or native adapter whose
    probe answers `None` (a game this build knows no executable for, a refused walk, a section that
    has never been seen — `ingest.ams2.native.AMS2Adapter.game_present`) must keep recording: ending a
    live stint is worse than a folder that ends late.
    """
    import ingest.service as service_module
    import ingest.simhub as simhub_module
    from core.session import read_json
    from ingest.service import RecorderService
    from ingest.simhub import SimHubAdapter

    monkeypatch.setattr(service_module, "GAME_GONE_S", 0.05)
    monkeypatch.setattr(simhub_module, "GAME_PROBE_S", 0.05)
    rows = _lap_rows("the 2026-11-29 19:01 SimHub window", 2)
    adapter = SimHubAdapter(0, probe=lambda name: None)
    adapter.open(AdapterConfig())
    service = RecorderService(adapter, tmp_path / "sessions")
    service.start()
    try:
        bridge = _Bridge(adapter)
        meta = read_json(SIMHUB_WINDOW / "session.json")
        bridge.hello(game=meta.get("game"), track=meta.get("track"), layout=meta.get("layout"),
                     car=meta.get("car"), car_class=meta.get("car_class"),
                     hz=meta.get("sample_hz"), units="canonical")
        _wait(lambda: service.state()["connected"], what="the receiver to take the hello")
        for row in rows[:180]:
            bridge.send(_wire_values(row), lap=2)
            time.sleep(0.002)
        assert service.state()["recording"] is True, "an unknown answer ended a live window"
        assert service.state()["ended"] is None
    finally:
        service.stop()


def test_the_game_s_absence_outranks_an_ended_session_in_the_message(tmp_path: Path) -> None:
    """The rig's case exactly (B6, 2026-12-08): ended from the page, then AMS2 closed.

    `connected` went false in 10.1 s — that part was fixed in v0.3.32 and the rig passed it — but the
    message still read *"the session was ended from the page … nothing is recorded until the car moves
    20 m"*, a sentence about a car that no longer exists. The game's absence is what the page owes the
    driver first; the ended fact stays in `ended` for anything that asks it.
    """
    import time as _time

    from core.contract import AdapterConfig, Frame, SourceStatus
    from ingest import service as service_mod

    class Gone:
        """A source that keeps publishing a frozen car after its game has exited."""
        source_id = "simhub"

        def __init__(self) -> None:
            self._status = SourceStatus(game="AMS2", connected=True)

        def open(self, cfg: AdapterConfig | None = None) -> None:
            pass

        def close(self) -> None:
            pass

        def read(self) -> list[Frame]:
            return [Frame(t_s=1.0, values={"speed_kmh": 0.0}, lap=2)]

        def status(self) -> SourceStatus:
            return self._status

        def provenance(self) -> dict:
            return {}

        def channels(self) -> dict:
            return {}

        def game_present(self) -> bool | None:
            return False

    recorder = service_mod.RecorderService(Gone(), tmp_path)
    try:
        recorder._stopped = {"session_id": "s", "lap": 2, "lap_dist_m": 100.0, "speed_kmh": 0.0,
                             "at": "2026-12-08T17:21:29", "held": 0, "resets": 0, "why": ""}
        recorder._game_gone_since = _time.perf_counter() - service_mod.GAME_GONE_S - 0.1
        state = recorder.state()
        assert state["connected"] is False
        assert state["message"] == service_mod.GAME_GONE_SENTENCE, state["message"]
        assert state["ended"] is not None, "the ended fact was thrown away with the message"
        # ...and with the game there again, the ended sentence is still the one the page shows
        recorder._game_gone_since = None
        assert "ended from the page" in recorder.state()["message"]
    finally:
        recorder.stop()


def test_the_game_s_absence_is_seen_even_when_nothing_is_recorded(tmp_path: Path) -> None:
    """The rig's §6e: `connected: true, game AMS2` for 1 min 56 s after AMS2 had exited.

    The driver had ended the session from the page, so the SimHub window held **no recorder** — and
    `_reap_idle` only asked `_game_has_gone()` when one was open, so the clock never started and the
    page went on naming a game that was not running. What finally moved was the bridge's own 1.5 s
    datagram dropout. So the question is asked whether or not a session is open, and `state()` reads
    the same clock **without advancing it**: opening a page must never end anything.

    Driven through `_reap_idle`, which is the frame loop's own call, with a stand-in adapter that says
    the game is gone — the decision is `ingest/service.py`'s and is the same on either platform.
    """
    import time as _time

    from core.contract import AdapterConfig, Frame, SourceStatus
    from ingest import service as service_mod

    class Gone:
        """A source that keeps publishing a frozen car after its game has exited."""
        source_id = "simhub"

        def __init__(self) -> None:
            self._status = SourceStatus(game="AMS2", connected=True)

        def open(self, cfg: AdapterConfig | None = None) -> None:
            pass

        def close(self) -> None:
            pass

        def read(self) -> list[Frame]:
            return [Frame(t_s=1.0, values={"speed_kmh": 0.0}, lap=2)]

        def status(self) -> SourceStatus:
            return self._status

        def provenance(self) -> dict:
            return {}

        def channels(self) -> dict:
            return {}

        def game_present(self) -> bool | None:
            return False

    recorder = service_mod.RecorderService(Gone(), tmp_path)
    try:
        # nothing is being recorded: this is the rig's case exactly
        assert recorder._recorder is None, "the stand-in opened a session; this test is about none"
        frame = Frame(t_s=1.0, values={"speed_kmh": 0.0}, lap=2)
        recorder._reap_idle([frame])
        assert recorder._game_gone_since is not None, (
            "the game's absence was not noticed with no recorder open — the rig's 1 min 56 s")
        # ... and the page still says connected until the window has passed
        assert recorder.state()["connected"] is True
        assert recorder.state()["message"] != service_mod.GAME_GONE_SENTENCE
        recorder._game_gone_since = _time.perf_counter() - service_mod.GAME_GONE_S - 0.1
        state = recorder.state()
        assert state["connected"] is False, "the page still says a game that is gone is connected"
        assert state["message"] == service_mod.GAME_GONE_SENTENCE, state["message"]
        # reading the page did not advance or clear the clock: it decided nothing
        assert recorder._game_gone_since is not None
        assert recorder.state()["connected"] is False
    finally:
        recorder.stop()


def test_a_native_window_with_no_game_at_all_says_why(tmp_path: Path, monkeypatch) -> None:
    """The rig's §5, the second half: *"With no game at all after a start, native also shows nothing."*

    `AMS2Adapter._try_open` is where that sentence comes from when `$pcars2$` is not published, and
    v0.3.35 stops a **re-open** from clearing it: the section outlives the game as a frozen snapshot, so
    a window that kept re-mapping one wiped the sentence it had just written ("no new frame for 2 s…"
    appeared for one poll in the rig's log and was gone from the next). A window with no game at all has
    no section to map, so the sentence is written once and stays until a frame proves otherwise.
    """
    import ctypes

    from core.contract import AdapterConfig
    from ingest.ams2.native import AMS2Adapter
    from ingest.service import RecorderService

    class _NoSection:                       # the kernel32 answer a machine with no AMS2 gives
        @staticmethod
        def OpenFileMappingW(*args):
            return 0

    monkeypatch.setattr(ctypes, "get_last_error", lambda: 2, raising=False)
    adapter = AMS2Adapter()
    adapter.open(AdapterConfig())           # off Windows this only says so, and sets its own sentence
    adapter._kernel32 = _NoSection()
    adapter._status.message = None
    assert adapter._try_open() is False
    sentence = adapter.status().message
    assert "$pcars2$" in sentence and "Shared Memory" in sentence, sentence
    service = RecorderService(adapter, tmp_path / "sessions")
    try:
        state = service.state()
        assert state["connected"] is False
        assert state["message"] == sentence, state["message"]
        #: and it is still the sentence after a poll that tried to re-open the missing section
        service._reap_idle([])
        assert service.state()["message"] == sentence, "a re-open cleared the sentence it had written"
    finally:
        service.stop()


def test_a_paused_game_does_not_lose_its_session_to_a_quiet_section(tmp_path: Path) -> None:
    """The rig's §8, the `"ended": false` question: was the window's own dropout rule what ended it?

    Yes. `_reap_idle` closed the session after five quiet polls whenever `connected` went false, and a
    game paused in its menu is exactly that: AMS2 writes nothing to `$pcars2$` while it sits in a menu,
    the adapter drops the handle after `STALE_SECONDS`, `connected` is false — and the session closed
    itself. The page's later end request then answered `"ended": false` (v0.3.34's log: the native
    window's own `sample_hz` was 5.71 against SimHub's 57.7, the game paused). A pause is not absence:
    the **gone** rule, which asks the process table, is what may end a paused session, and it is the
    only thing that can tell a menu from a dead game.

    This pins both halves: six quiet polls from a *paused* source keep the recorder, and the same quiet
    polls from a source that is not paused close it.
    """
    from core.contract import Frame, SessionMeta, SourceStatus
    from ingest.recorder import Recorder
    from ingest.service import RecorderService

    class _Paused:
        source_id = "native"

        def __init__(self) -> None:
            self.status_now = SourceStatus(game="AMS2", track="Ring", layout="GP", car="C",
                                           car_class="K", paused=True, connected=False)

        def status(self) -> SourceStatus:
            return self.status_now

        def read(self) -> list[Frame]:
            return []

        def channels(self) -> dict:
            return {}

        def provenance(self) -> dict:
            return {}

    meta = SessionMeta(track="Ring", layout="GP", car="C", car_class="K",
                       date_utc="2026-01-01T00:00:00Z", game="AMS2", source="native",
                       sample_hz=45.0, track_length_m=4_300.0)
    adapter = _Paused()
    service = RecorderService(adapter, tmp_path / "sessions")
    service._recorder = Recorder(tmp_path / "sessions", meta, {"channels": {}})
    service._recorder.add(Frame(t_s=0.0, values={"speed_kmh": 1.0, "lap_dist_m": 1.0}))
    try:
        for _ in range(6):
            service._reap_idle([])
        assert service._recorder is not None, (
            "a paused game lost its session to the quiet-section rule")
        #: ...and a source that is *not* paused still closes on a dropout: that rule is the one a
        #: quit game needs, and it is untouched
        adapter.status_now = SourceStatus(game="AMS2", paused=False, connected=False)
        for _ in range(6):
            service._reap_idle([])
        assert service._recorder is None, "a source that stopped delivering frames never closed"
    finally:
        service.stop()
