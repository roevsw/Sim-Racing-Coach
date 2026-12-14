"""F5 — one repairer per folder (rig v0.3.3 §1).

The rig's fingerprint, in one sentence: two Sim Coach instances started 6 s apart both ran
`repair_at_start` over the same interrupted session, the second truncated `raw.csv.gz` in place while
the first still held a handle at its old offset, and the folder came back with a NUL run then a
headerless deflate fragment (lap files rewritten 22:38:44-46, raw at 22:38:50). The same fingerprint
damaged the 1438 native session 13.5 s into its life.

There are four claims to test, and each has its own section:

  A. the folder lock — an exclusive claim, a live holder skipped, a dead holder taken over;
  B. `repair_at_start` / `recover` honour it, and the recorder holds it for the whole session;
  C. **the acceptance test**: two repairer *processes* against one interrupted folder ⇒ exactly one
     repair and a stream byte-identical to a single clean repair;
  D. a repair can never rewrite `raw.csv.gz` in place — the fingerprint is reproduced here (old code)
     and shown to be impossible (new code), plus the temp/fsync/replace machinery and its refusal to
     fall back to writing in place;
  G. the Windows half (FIX-LIST F6): the byte range `LockFile` takes, which must not cover the carrier's
     own pid text, and a repair that reports and skips when Windows refuses the replacement.

Plus the Windows `CreateFileW` flag contract, which is the only part that cannot run on
Linux (see `test_the_windows_open_asks_to_deny_write_sharing`); section G is the same kind of test and
says so in each docstring.
"""

from __future__ import annotations

import errno
import gzip
import json
import os
import shutil
import subprocess
import sys
import time
import types
import zlib
from pathlib import Path

import pytest
from real_drives import drive, needs, require_stream

from core.csvio import TAIL_CLEAN, TAIL_TRUNCATED, TAIL_ZERO_GAP, GzipTextWriter, read_raw_stream
from core.session import SessionMeta, read_json
from ingest.lock import LOCK_NAME, lock_path, read_holder, try_acquire

REPO = Path(__file__).resolve().parent.parent
DRIVE_1134 = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")

COLUMNS = ["t_s", "lap", "lap_dist_m", "speed_kmh", "terrain_fl"]


# ------------------------------------------------------------------------------------ fixtures
def _meta() -> SessionMeta:
    return SessionMeta(track="Test Ring", layout="GP", car="F-HIT G1", car_class="F-HIT",
                       date_utc="2026-01-01T00:00:00Z", game="AMS2", source="synthetic",
                       sample_hz=60.0, track_length_m=4_300.0)


def _track():
    from ingest.synthetic import SyntheticTrack

    return SyntheticTrack("Test Ring", "GP", 4_300.0, 3, corners=10, corner_radius_m=14.0)


def _dead_pid() -> int:
    """A pid that really existed and really exited — not the 999_999 a test hopes is free."""
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    return child.pid


def _child_env() -> dict[str, str]:
    """The environment every child process in this file runs in (G22a).

    FIX-LIST-5 G22a, from the v0.3.10 rig check §2: from a plain cmd window on Windows the
    two-repairer test failed with `TypeError: argument of type 'NoneType' is not iterable`, and the
    children print in the console's code page there — the dash of "—" is the single byte `0x97` — while
    the parent read their output as UTF-8. The children are Python, so `PYTHONIOENCODING` gives their
    stdout one encoding on every platform; the parent still decodes with `errors="replace"`, so no
    byte a child emits can fail a test that is about a lock.
    """
    return {**os.environ, "PYTHONIOENCODING": "utf-8"}


def _killed_session(base: Path) -> Path:
    """A session folder as a hard kill leaves it: no gzip trailer, no lap files, marker still there.

    This is the shape `repair_at_start` exists for, and the shape the rig's two repairers both
    walked into.
    """
    from ingest.synthetic import write_session

    folder = write_session(base, _track(), laps=2)
    raw = folder / "raw.csv.gz"
    raw.write_bytes(raw.read_bytes()[:-8])          # no CRC, no ISIZE: an unfinished last member
    meta = read_json(folder / "session.json")
    meta["laps"] = []
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    shutil.rmtree(folder / "laps")
    (folder / "session.inprogress").write_text(
        json.dumps({"pid": _dead_pid(), "opened": 0.0}), encoding="utf-8")
    return folder


def _rows(count: int) -> list[dict]:
    return [{"t_s": 0.02 * i, "lap": 1, "lap_dist_m": 10.0 * i, "speed_kmh": 80.0,
             "terrain_fl": 0} for i in range(count)]


def _csv_bytes(rows: list[dict], *, header: bool = True) -> bytes:
    lines = [",".join(COLUMNS)] if header else []
    lines += [",".join(f"{r[c]:.6f}" if c != "lap" else f"{r[c]:d}" for c in COLUMNS) for r in rows]
    return ("\n".join(lines) + "\n").encode()


def _member(rows: list[dict], *, header: bool = True) -> bytes:
    return gzip.compress(_csv_bytes(rows, header=header), mtime=0)


# ------------------------------------------------------------------------ A. the folder lock
def test_a_live_holder_is_skipped_not_waited_for(tmp_path: Path) -> None:
    """The second Sim Coach must not wait for the first, and must not repair what it holds."""
    first = try_acquire(tmp_path)
    assert first.held and first.created

    second = try_acquire(tmp_path)

    assert not second.held
    assert second.holder is not None and second.holder.pid == os.getpid()
    assert str(os.getpid()) in second.note
    assert lock_path(tmp_path).exists(), "the loser must not unlink the winner's carrier"
    first.release()
    assert not lock_path(tmp_path).exists()


def test_the_carrier_names_its_holder(tmp_path: Path) -> None:
    """The line `repair_at_start` prints has to say who: a pid and a wall-clock time."""
    lock = try_acquire(tmp_path)
    try:
        holder = read_holder(lock_path(tmp_path))
    finally:
        lock.release()
    assert holder.pid == os.getpid()
    assert holder.taken is not None and abs(holder.taken - time.time()) < 60.0
    assert holder.host == os.uname().nodename if hasattr(os, "uname") else True
    assert str(os.getpid()) in holder.sentence()


def test_a_dead_holders_carrier_is_taken_over(tmp_path: Path) -> None:
    """A killed Sim Coach leaves the file behind. The kernel dropped its lock, so the folder is
    repairable: that is the difference between a lock and a pid file, which alone would skip this
    folder for as long as the dead pid is not reused — and forever after, if it is."""
    pid = _dead_pid()
    lock_path(tmp_path).write_text(json.dumps({"pid": pid, "taken": 0.0}), encoding="utf-8")
    assert read_holder(lock_path(tmp_path)).pid == pid

    lock = try_acquire(tmp_path)

    assert lock.held and not lock.created
    try:
        assert read_holder(lock_path(tmp_path)).pid == os.getpid(), "the carrier was not rewritten"
    finally:
        lock.release()


def test_release_twice_unlinks_once_and_only_its_own_carrier(tmp_path: Path) -> None:
    """`release()` is idempotent, and a lock we never held must not delete somebody else's file."""
    lock = try_acquire(tmp_path)
    assert lock.held
    lock.release()
    lock.release()                                  # no second unlink, no exception
    assert not lock_path(tmp_path).exists()

    held = try_acquire(tmp_path)
    loser = try_acquire(tmp_path)
    try:
        loser.release()
        assert lock_path(tmp_path).exists(), "the loser deleted the winner's carrier"
    finally:
        loser.release()
        held.release()


def test_an_unreadable_carrier_is_live_while_it_is_young(tmp_path: Path, monkeypatch) -> None:
    """The carrier is created empty and the pid lands a moment later. On a filesystem where no
    kernel lock is available, that moment must not look like "stale"."""
    monkeypatch.setattr("ingest.lock._lock_fd", lambda fd: None)
    lock_path(tmp_path).write_text("", encoding="utf-8")

    lock = try_acquire(tmp_path)

    assert not lock.held
    assert "younger than" in lock.note
    assert lock_path(tmp_path).exists()


def test_a_stale_carrier_is_broken_where_the_filesystem_cannot_lock(tmp_path: Path,
                                                                    monkeypatch) -> None:
    """SMB and some NFS mounts cannot lock. There the pid is the only evidence, so a dead one is
    broken rather than honoured forever."""
    monkeypatch.setattr("ingest.lock._lock_fd", lambda fd: None)
    monkeypatch.setattr("ingest.lock.DELAY_S", 0.0)
    pid = _dead_pid()
    lock_path(tmp_path).write_text(json.dumps({"pid": pid, "taken": 0.0}), encoding="utf-8")
    os.utime(lock_path(tmp_path), (time.time() - 3600, time.time() - 3600))

    lock = try_acquire(tmp_path)

    assert lock.held
    lock.release()


# ------------------------------------------------------- B. repair_at_start / recover honour it
def test_repair_at_start_skips_a_folder_a_live_process_holds(tmp_path: Path) -> None:
    """A folder whose lock belongs to a live process is skipped, never repaired — and left byte for
    byte as it was."""
    from ingest.lifecycle import repair_at_start

    folder = _killed_session(tmp_path)
    held = try_acquire(folder)
    before = (folder / "raw.csv.gz").read_bytes()
    try:
        assert repair_at_start(tmp_path) == []
    finally:
        held.release()

    assert (folder / "raw.csv.gz").read_bytes() == before, "a skipped folder was touched"
    assert (folder / "session.inprogress").exists()
    assert not (folder / "laps").exists()


def test_repair_at_start_names_the_process_it_skipped(tmp_path: Path, capsys) -> None:
    from ingest.lifecycle import repair_at_start

    folder = _killed_session(tmp_path)
    held = try_acquire(folder)
    try:
        repair_at_start(tmp_path)
    finally:
        held.release()
    out = capsys.readouterr().out
    assert f"skipped {folder.name}" in out
    assert str(os.getpid()) in out
    assert "another Sim Coach is using it" in out


def test_recover_refuses_a_folder_a_live_process_holds(tmp_path: Path) -> None:
    """`recover.bat` and `python -m ingest.recover` get the same answer as the start-up walk."""
    from ingest.recover import recover

    folder = _killed_session(tmp_path)
    held = try_acquire(folder)
    before = (folder / "raw.csv.gz").read_bytes()
    try:
        with pytest.raises(SystemExit) as caught:
            recover(folder)
    finally:
        held.release()
    assert str(os.getpid()) in str(caught.value)
    assert (folder / "raw.csv.gz").read_bytes() == before


def test_repair_at_start_repairs_a_folder_whose_holder_died(tmp_path: Path) -> None:
    from ingest.lifecycle import OK, inspect, repair_at_start

    folder = _killed_session(tmp_path)
    lapsed = try_acquire(folder)                    # a repairer that died holding the folder
    lapsed.release()                                # ...whose carrier the kernel released
    lock_path(folder).write_text(                   # leave the file behind, with a dead pid
        json.dumps({"pid": _dead_pid(), "taken": 0.0}), encoding="utf-8")
    assert read_raw_stream(folder / "raw.csv.gz", strict=False).tail == TAIL_TRUNCATED

    repaired = repair_at_start(tmp_path)

    assert repaired == [folder.name]
    assert not lock_path(folder).exists(), "the repairer kept the folder after it was done"
    assert not (folder / "session.inprogress").exists()
    assert inspect(folder) == OK
    assert read_raw_stream(folder / "raw.csv.gz").tail == TAIL_CLEAN


def test_the_recorder_holds_its_folder_until_close(tmp_path: Path) -> None:
    """The 1438 native session was damaged 13.5 s into its life: a repair over a live recording. The
    recorder's claim is what makes that impossible, even after a repairer cleared the marker."""
    from ingest.lifecycle import repair_at_start
    from ingest.recorder import Recorder

    recorder = Recorder(tmp_path, _meta(), {"channels": {}})
    folder = recorder.folder.root
    try:
        assert lock_path(folder).exists()
        assert read_holder(lock_path(folder)).pid == os.getpid()
        assert not try_acquire(folder).held
        assert repair_at_start(tmp_path) == []
    finally:
        recorder.close()
    assert not lock_path(folder).exists(), "close() left the folder claimed"
    free = try_acquire(folder)
    assert free.held
    free.release()


def test_a_finished_folder_with_an_abandoned_carrier_is_not_repaired(tmp_path: Path) -> None:
    """A crash leaves the carrier behind. It must not turn a complete session into a repair job."""
    from ingest.lifecycle import OK, inspect, repair_at_start

    from ingest.synthetic import write_session

    folder = write_session(tmp_path, _track(), laps=1)
    lock_path(folder).write_text(json.dumps({"pid": _dead_pid(), "taken": 0.0}), encoding="utf-8")
    assert inspect(folder) == OK
    assert repair_at_start(tmp_path) == []


# ------------------------------------------- C. the acceptance test: two repairers, one folder
_CHILD = """
import json, os, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from ingest.lifecycle import repair_at_start

start_at = float(sys.argv[3])
while time.time() < start_at:
    time.sleep(0.001)
repaired = repair_at_start(Path(sys.argv[2]))
Path(sys.argv[4]).write_text(json.dumps({"pid": os.getpid(), "repaired": repaired}))
"""


def test_two_repairers_repair_once_and_leave_an_intact_stream(tmp_path: Path) -> None:
    """The rig's two instances, started together, over one interrupted session.

    Exactly one repairs; the other is skipped and says whose folder it was. The stream that comes out
    is byte-identical to the stream a single repairer produces from the same folder — the assertion
    that would have failed on the rig, where the stream came back with a NUL run in it.

    G22(a): the children run with `PYTHONIOENCODING=utf-8` (`_child_env`) and their output is decoded
    with `errors="replace"`, so the two sentences this test reads out of them — `skipped <folder>`
    and `another Sim Coach is using it` — are found from a plain cmd window as well as from a UTF-8
    console. What the test guarantees is that every loser says the folder is in use; it no longer
    depends on the console's code page to be able to read that.
    """
    from ingest.lifecycle import OK, inspect, repair_at_start

    racers = tmp_path / "racers"
    reference = tmp_path / "reference"
    folder = _killed_session(racers)
    twin = _killed_session(reference)
    assert folder.name == twin.name
    interrupted = (folder / "raw.csv.gz").read_bytes()
    assert (twin / "raw.csv.gz").read_bytes() == interrupted, "the two copies must start identical"

    repair_at_start(reference)                      # the single-repairer answer to compare against
    single = (twin / "raw.csv.gz").read_bytes()
    assert read_raw_stream(twin / "raw.csv.gz").tail == TAIL_CLEAN

    script = tmp_path / "child.py"
    script.write_text(_CHILD, encoding="utf-8")
    start_at = time.time() + 1.0
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    runs = []
    for index in range(3):
        out = out_dir / f"{index}.json"
        runs.append((subprocess.Popen([sys.executable, str(script), str(REPO), str(racers),
                                       f"{start_at:.6f}", str(out)],
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      text=True, encoding="utf-8", errors="replace",
                                      env=_child_env()),
                     out))
    results = []
    for process, out in runs:
        stdout, _ = process.communicate(timeout=180)
        assert process.returncode == 0, stdout
        assert out.is_file(), stdout
        results.append((json.loads(out.read_text(encoding="utf-8")), stdout))

    repaired = [result for result, _ in results if result["repaired"]]
    assert len(repaired) == 1, f"the folder was repaired {len(repaired)} times: {results}"
    assert repaired[0]["repaired"] == [folder.name]
    skipped = [stdout for result, stdout in results if not result["repaired"]]
    assert len(skipped) == 2
    assert all(f"skipped {folder.name}" in stdout for stdout in skipped)
    # Not `all(pid in stdout)`: a loser can read the carrier in the microseconds between the
    # winner's `O_CREAT|O_EXCL` and the write of its pid, and then it has a live lock with no name
    # to print. The pid line has its own deterministic test
    # (`test_repair_at_start_names_the_process_it_skipped`); what this test must not lose is that
    # every loser says the folder is in use rather than quietly doing nothing.
    assert all("another Sim Coach is using it" in stdout for stdout in skipped), skipped

    stream = read_raw_stream(folder / "raw.csv.gz")
    assert stream.tail == TAIL_CLEAN and not stream.damaged
    assert stream.members == 1
    assert stream.rows_read > 0
    assert (folder / "raw.csv.gz").read_bytes() == single, "the raced stream differs from one repair"
    assert not lock_path(folder).exists()
    assert inspect(folder) == OK
    assert len(read_json(folder / "session.json")["laps"]) == len(list((folder / "laps").glob("*.csv")))


# ------------------------------------------------- C2. the children's output is UTF-8 (G22a)
#: What a child prints: the kind of sentence the two-repairer test reads out of its children, with the
#: dash a Windows console code page writes as the single byte `0x97`.
_SAYS = "skipped 2026-01-01_1200_ams2_test-ring_\u2014 another Sim Coach is using it"


def test_a_child_of_this_file_prints_utf8_whatever_the_console_says(tmp_path: Path,
                                                                  monkeypatch) -> None:
    """G22(a), proved on a console that is not UTF-8 — without needing Windows.

    The rig's failure is a code-page failure: the children printed in the console's ANSI code page
    (0x97 for an em dash) and the parent read their output as UTF-8. `PYTHONIOENCODING=cp1252`
    reproduces that console here: a child started the plain way prints the dash as `0x97`, and the
    parent's UTF-8 read of it is U+FFFD — the sentence the test looks for is not in its output. A
    child started the way this file starts its children (`_child_env`) prints UTF-8, so the sentence
    is there whatever the console says. This does not reproduce the rig's exact exception (which
    needs Windows to see); it pins the half that made the text unreadable.
    """
    script = tmp_path / "say.py"
    script.write_text(f'print("{_SAYS}")\n', encoding="utf-8")
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")     # the code page the rig's console had

    plain = subprocess.run([sys.executable, str(script)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
    assert plain.returncode == 0, plain.stderr
    assert "\u2014" not in plain.stdout, (
        "the code page was expected to cost the dash; the fixture is not testing what it says")
    assert "another Sim Coach is using it" in plain.stdout     # the rest of the sentence arrives

    fixed = subprocess.run([sys.executable, str(script)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=_child_env())
    assert fixed.returncode == 0, fixed.stderr
    assert "\u2014 another Sim Coach is using it" in fixed.stdout, fixed.stdout
    assert _child_env()["PYTHONIOENCODING"] == "utf-8"


# ------------------------------------------------------------- D. a repair is never in place
def test_the_old_in_place_rewrite_reproduces_the_rig_fingerprint(tmp_path: Path) -> None:
    """The old `rewrite_raw` body — `GzipTextWriter(path)`, mode "wb" — while a writer holds an
    offset, makes exactly what the rig measured: a NUL run, then a headerless deflate fragment."""
    path = tmp_path / "raw.csv.gz"
    path.write_bytes(_member(_rows(6)))
    writer = path.open("r+b")                       # the recorder's handle...
    writer.seek(0, os.SEEK_END)
    offset = writer.tell()                          # ...at its old offset

    with GzipTextWriter(path) as out:               # the old repair: truncate in place
        out.write(_csv_bytes(_rows(1), header=True).decode())

    writer.seek(offset)                             # the next append lands past the shorter file
    writer.write(b"\x00" * 64)
    writer.write(zlib.compress(_csv_bytes(_rows(3), header=False))[2:])
    writer.close()

    stream = read_raw_stream(path, strict=False)
    assert stream.tail == TAIL_ZERO_GAP
    assert stream.damaged
    assert stream.unreadable_bytes > 64
    assert not stream.tail_is_valid_member
    assert "a writer appending at its own offset after the file was shortened" in stream.detail()


def test_a_repair_cannot_make_that_fingerprint(tmp_path: Path, capsys) -> None:
    """Same writer, same old offset — but the repair replaces the file instead of truncating it, so
    the stale handle appends to an inode nobody can reach by name.

    Where the platform will not let the repair replace a file a live handle holds, the other half of
    F5 is asserted instead: the repair reports and skips (FIX-LIST F6b), the stream is left exactly as
    it was, and nothing is written in place — the stale append then reaches the file it already held,
    which is why the *lock* is what keeps two repairers apart on that platform, not this.
    """
    from ingest.recover import rewrite_raw

    path = tmp_path / "raw.csv.gz"
    path.write_bytes(_member(_rows(6)))
    before = path.read_bytes()
    writer = path.open("r+b")
    try:
        writer.seek(0, os.SEEK_END)
        offset = writer.tell()
        writer.flush()

        replaced = rewrite_raw(path, COLUMNS, _rows(4))
        if not replaced:
            # Windows: `MoveFileExW` may not swap a directory entry held open without
            # FILE_SHARE_DELETE, and `Path.open` asks for neither that nor `delete` — the WinError 5
            # F6b measured. Report, skip, original untouched.
            writer.close()
            assert path.read_bytes() == before, "the stream was touched after the replacement failed"
            assert "was not rewritten" in capsys.readouterr().err
            assert not [p for p in tmp_path.iterdir() if p.name.endswith(".tmp")]
            return
        published = path.read_bytes()

        writer.seek(offset)                             # the same stale append as the test above
        writer.write(b"\x00" * 64 + zlib.compress(_csv_bytes(_rows(3), header=False))[2:])
    finally:
        writer.close()

    assert path.read_bytes() == published, "the stale handle still reached the file we publish"
    stream = read_raw_stream(path)
    assert stream.tail == TAIL_CLEAN and not stream.damaged
    assert stream.rows_read == 4
    assert [row["lap_dist_m"] for row in stream.rows] == [0.0, 10.0, 20.0, 30.0]


def test_rewrite_raw_writes_a_temp_in_the_same_folder_and_replaces_it(tmp_path: Path,
                                                                     monkeypatch) -> None:
    """Temp file in the same folder (a rename must not cross a filesystem), fsynced, then replaced —
    and the temp is gone afterwards whatever happens."""
    from core import csvio
    from ingest.recover import rewrite_raw

    path = tmp_path / "raw.csv.gz"
    path.write_bytes(_member(_rows(2)))
    inode = path.stat().st_ino
    seen: list[tuple[Path, bool]] = []
    real = csvio.GzipTextWriter

    class Spy(real):                                # type: ignore[misc, valid-type]
        def __init__(self, target, *, exclusive: bool = False):
            seen.append((Path(target), exclusive))
            super().__init__(target, exclusive=exclusive)

    monkeypatch.setattr(csvio, "GzipTextWriter", Spy)
    rewrite_raw(path, COLUMNS, _rows(5))

    assert len(seen) == 1
    target, exclusive = seen[0]
    assert exclusive is True, "the rebuilt stream was opened without denying write sharing"
    assert target != path and target.parent == path.parent
    assert target.name.startswith(path.name) and target.name.endswith(".tmp")
    assert not target.exists(), "a temp file was left in the session folder"
    assert path.stat().st_ino != inode, "the file was not replaced, it was rewritten"
    assert read_raw_stream(path).rows_read == 5
    assert not [p for p in tmp_path.iterdir() if p.name.endswith(".tmp")]


def test_a_repair_works_on_a_read_only_stream_which_an_in_place_truncate_could_not(
        tmp_path: Path) -> None:
    """The blunt proof that the destination is never opened for writing: a 0o444 `raw.csv.gz` is
    repaired. `open("wb")` on it raises PermissionError; a rename over it does not care."""
    from ingest.recover import recover

    if os.name == "nt":
        pytest.skip("Windows refuses os.replace on a read-only target as well")
    folder = _killed_session(tmp_path)
    raw = folder / "raw.csv.gz"
    os.chmod(raw, 0o444)
    try:
        result = recover(folder)
    finally:
        os.chmod(raw, 0o644)
    assert result["rows"] > 0
    assert read_raw_stream(raw).tail == TAIL_CLEAN
    assert not lock_path(folder).exists(), "recover() kept the folder after it was done"


def test_a_repair_that_cannot_replace_leaves_the_stream_untouched(tmp_path: Path,
                                                                  monkeypatch, capsys) -> None:
    """The retries run out (a handle held by Defender, a read-only share). The answer is the original
    file plus one line — never the in-place fallback `core.session._replace_with_retry` uses for
    `session.json`, because `raw.csv.gz` is the only authoritative artefact of a session. The fake
    asserts that the project's retry was asked for `in_place=False`, which is the whole difference."""
    from ingest import recover as recover_module

    folder = _killed_session(tmp_path)
    raw = folder / "raw.csv.gz"
    before = raw.read_bytes()

    def always_locked(tmp, path, attempts=20, delay_s=0.02, *, in_place=True):
        assert in_place is False, "the raw stream asked for the in-place fallback"
        raise OSError("simulated: another handle holds the target")

    monkeypatch.setattr(recover_module, "_replace_with_retry", always_locked)
    result = recover_module.recover(folder)

    assert result["rows"] > 0, "the rows it could read are still reported"
    assert raw.read_bytes() == before, "the stream was written in place after a failed replace"
    assert "was not rewritten" in capsys.readouterr().err
    assert not [p for p in folder.iterdir() if p.name.endswith(".tmp")]


# ------------------------------------------ E. the Windows share mode (flag contract only)
def test_the_windows_open_asks_to_deny_write_sharing(tmp_path: Path, monkeypatch) -> None:
    """`CreateFileW(path, GENERIC_WRITE, FILE_SHARE_READ, ..., CREATE_ALWAYS, ...)`.

    This verifies the request we make, not what Windows does with it: the call cannot be executed on
    Linux. `FILE_SHARE_READ` (0x1) is the whole fix — `Path.open("wb")` asks for
    `_SH_DENYNO`, which lets a second process open `raw.csv.gz` for writing.
    """
    from core import csvio

    calls: dict[str, object] = {}

    class FakeKernel:
        def CreateFileW(self, *args):
            calls["CreateFileW"] = args
            return 0x1234

        def CloseHandle(self, handle):
            calls["CloseHandle"] = handle

    opened: dict[str, int] = {}
    real_fd = os.open(os.devnull, os.O_WRONLY)

    def fake_fd(handle):
        opened["handle"] = handle
        return real_fd

    monkeypatch.setattr(csvio, "_kernel32_create_file", lambda: FakeKernel())
    monkeypatch.setattr(csvio, "_to_python_fd", fake_fd)
    target = tmp_path / "raw.csv.gz"

    handle = csvio._open_deny_write_windows(target)
    handle.close()

    path_arg, access, share, security, disposition, attributes, template = calls["CreateFileW"]
    assert path_arg == str(target)
    assert access == csvio.GENERIC_WRITE
    assert share == csvio.FILE_SHARE_READ == 0x1, "write sharing must be denied, read sharing allowed"
    assert disposition == csvio.CREATE_ALWAYS
    assert attributes == csvio.FILE_ATTRIBUTE_NORMAL
    assert opened["handle"] == 0x1234


def test_a_sharing_violation_becomes_an_oserror_that_says_why(tmp_path: Path,
                                                              monkeypatch) -> None:
    """When another handle already denies write sharing, Windows returns
    `ERROR_SHARING_VIOLATION` (32) and the message has to say what that means."""
    from core import csvio

    class FakeKernel:
        def CreateFileW(self, *args):
            return 0xFFFFFFFFFFFFFFFF                 # INVALID_HANDLE_VALUE

        def CloseHandle(self, handle):               # pragma: no cover - must not be reached
            raise AssertionError("a failed CreateFileW hands back no handle to close")

    monkeypatch.setattr(csvio, "_kernel32_create_file", lambda: FakeKernel())
    monkeypatch.setattr(csvio, "_last_windows_error", lambda: csvio.ERROR_SHARING_VIOLATION)

    with pytest.raises(OSError) as caught:
        csvio._open_deny_write_windows(tmp_path / "raw.csv.gz")
    assert "denies write sharing" in str(caught.value)
    assert caught.value.errno == csvio.ERROR_SHARING_VIOLATION


@pytest.mark.skipif(os.name == "nt", reason="the POSIX advisory lock is what is being asserted")
def test_the_recording_file_is_held_exclusively_while_the_recorder_lives(tmp_path: Path) -> None:
    """On this platform the denial is advisory: the recorder's handle holds an exclusive `flock`, so
    every cooperating writer (`ingest.lock`, a second repairer) is refused."""
    import fcntl

    from ingest.recorder import Recorder

    recorder = Recorder(tmp_path, _meta(), {"channels": {}})
    raw = recorder.folder.root / "raw.csv.gz"
    try:
        fd = os.open(raw, os.O_RDWR)
        try:
            with pytest.raises(OSError):
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)
    finally:
        recorder.close()


# ------------------------------------- B2. the crash the whole module exists for, end to end
_CHILD_RECORDER = """
import os, sys, time
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from core.contract import SessionMeta
from ingest.recorder import Recorder

meta = SessionMeta(track="Test Ring", layout="GP", car="F-HIT G1", car_class="F-HIT",
                   date_utc="2026-01-01T00:00:00Z", game="AMS2", source="synthetic",
                   sample_hz=60.0, track_length_m=4300.0)
recorder = Recorder(Path(sys.argv[2]), meta, {"channels": {}})
raw = recorder.folder.root / "raw.csv.gz"
for i in range(300):
    from core.contract import Frame
    recorder.add(Frame(t_s=0.02 * i, values={"lap_dist_m": 10.0 * (i % 430), "speed_kmh": 80.0,
                                             "lap_valid": 1}, lap=1 + i // 430))
deadline = time.time() + 20.0
while time.time() < deadline and raw.stat().st_size < 500:
    time.sleep(0.02)                       # wait for the §5 flush, then die like a console close
os._exit(7)                                # no close(): no marker removal, no lock release
"""


def test_a_recorder_killed_without_close_leaves_a_folder_the_next_start_repairs(tmp_path: Path) -> None:
    """The real crash: a process that dies holding the folder, with no `close()`.

    The claims and the marker are both left behind by a dead pid. `inspect` says `repair`, the kernel
    has already dropped the lock, and the next start rebuilds the folder — the carrier does not turn
    a crash into a folder nobody may repair.
    """
    from ingest.lifecycle import OK, inspect, marker_path, repair_at_start

    probe = tmp_path / "probe"
    probe.mkdir()
    script = tmp_path / "recorder_child.py"
    script.write_text(_CHILD_RECORDER, encoding="utf-8")
    child = subprocess.run([sys.executable, str(script), str(REPO), str(probe)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=_child_env(), timeout=120)
    assert child.returncode == 7, child.stdout + child.stderr

    folders = [p for p in probe.iterdir() if p.is_dir()]
    assert len(folders) == 1
    folder = folders[0]
    assert marker_path(folder).exists(), "the killed recorder took its marker with it"
    assert lock_path(folder).exists(), "the killed recorder took its claim with it"
    holder = read_holder(lock_path(folder))
    assert holder.pid is not None and holder.pid != os.getpid()
    assert inspect(folder) == "repair"

    assert repair_at_start(probe) == [folder.name]

    assert inspect(folder) == OK
    assert not lock_path(folder).exists()
    assert not marker_path(folder).exists()
    stream = read_raw_stream(folder / "raw.csv.gz")
    assert stream.rows_read > 0 and stream.tail == TAIL_CLEAN, stream.sentence()


# --------------------------------------------------------------- F. the real 11:34 drive
@needs(DRIVE_1134, "the 2026-11-29 11:34 drive")
def test_the_real_clean_drive_rebuilds_through_a_temp_file(tmp_path: Path) -> None:
    """The driver's own 4-lap Nordschleife session, killed the way a console close kills it: the raw
    file loses its trailer and the folder is rebuilt. The rows must survive exactly, the stream must
    come back clean, and the rebuild must be a replacement rather than a rewrite."""
    from ingest.recover import recover

    source = tmp_path / "sessions" / DRIVE_1134.name
    source.mkdir(parents=True)
    for name in ("session.json", "channels.json"):
        shutil.copy2(DRIVE_1134 / name, source / name)
    raw = source / "raw.csv.gz"
    # a rebuild is a stream repair: a drive the rig converted has no stream to repair (rig check
    # 2026-12-05 §10), and the rows it needs are the laps' records, which are not what this repairs
    shutil.copy2(require_stream(DRIVE_1134, "the 2026-11-29 11:34 drive"), raw)
    whole = read_raw_stream(raw)
    raw.write_bytes(raw.read_bytes()[:-8])          # the kill: no gzip trailer
    killed = read_raw_stream(raw, strict=False)
    assert killed.tail == TAIL_TRUNCATED and killed.rows_read >= whole.rows_read - 2
    inode = raw.stat().st_ino

    result = recover(source)

    assert result["rows"] == killed.rows_read
    assert result["laps"] >= 1
    after = read_raw_stream(raw)
    assert after.tail == TAIL_CLEAN and not after.damaged
    assert after.rows_read == killed.rows_read
    assert after.rows[-1]["t_s"] == pytest.approx(killed.rows[-1]["t_s"], abs=1e-6)
    assert raw.stat().st_ino != inode
    assert not [p for p in source.iterdir() if p.name.endswith(".tmp")]
    assert read_json(source / "session.json")["laps"], "the lap list was not rebuilt"


# ------------------------------------------------------------- G. the Windows half (FIX-LIST F6)
def _fake_windows_kernel(*, unlock_unlocked_raises: bool = False,
                         lock_error: int | None = None
                         ) -> tuple[types.ModuleType, list[tuple[str, int, int, int]]]:
    """A stand-in for `msvcrt` that models one documented fact: a byte range can be claimed once.

    `msvcrt.locking` is `LockFile` on the range that starts at the current file position, and a second
    handle's claim of an overlapping range fails with `ERROR_LOCK_VIOLATION`, which the CRT reports as
    `EACCES`. That much is simulated, and every call is recorded with the offset we asked for.

    What is *not* simulated is the property the fix is about: on Windows the lock also refuses
    **reads** of the locked bytes from other handles, which is why a lock on byte 0 made the carrier
    unreadable (F6a). No Linux process can be made to refuse a read, so this section pins the byte
    range instead — no byte the pid text can occupy is in it — and then the decision path. It is a
    flag/argument contract test: it says what we ask Windows for, not what Windows does with it.

    Two switches, both off by default so the F6a tests above keep the behaviour they were written
    against:

    * `unlock_unlocked_raises` — what the rig measured for G10d: `UnlockFile` on a range this process
      does not hold raises `PermissionError [Errno 13]` (`ERROR_NOT_LOCKED`), it is not a no-op. The
      same switch rejects an unlock at the *wrong* offset, which is the other half of that fact.
    * `lock_error` — make every claim fail with this errno, so `_lock_fd` answers `None` (a
      filesystem with no usable lock) and `try_acquire` takes the carrier on the pid-and-age rule.
    """
    module = types.ModuleType("msvcrt")
    module.LK_LOCK = 1
    module.LK_NBLCK = 2
    module.LK_UNLCK = 3
    calls: list[tuple[str, int, int, int]] = []          # (what, fd, offset, nbytes)
    claims: dict[int, int] = {}                          # fd -> offset of the one byte it holds

    def locking(fd: int, mode: int, nbytes: int) -> None:
        offset = os.lseek(fd, 0, os.SEEK_CUR)             # where `_locking` takes its range from
        if mode == module.LK_UNLCK:
            calls.append(("unlock", fd, offset, nbytes))
            if unlock_unlocked_raises and claims.get(fd) != offset:
                raise PermissionError(errno.EACCES, "the byte range is not locked")  # ERROR_NOT_LOCKED
            claims.pop(fd, None)
            return
        calls.append(("lock", fd, offset, nbytes))
        if lock_error is not None:
            raise OSError(lock_error, "this filesystem cannot lock a byte range")
        for other, held in claims.items():
            if other != fd and offset <= held < offset + nbytes:
                raise OSError(errno.EACCES, "the byte range is locked by another handle")
        claims[fd] = offset

    module.locking = locking
    return module, calls


def _fake_windows_os() -> object:
    """The real `os`, but claiming `name == "nt"` to `ingest.lock` and nobody else.

    Patching `os.name` itself is not an option: `pathlib.Path` picks `WindowsPath` from it at call
    time and then refuses to exist on this machine. `ingest.lock` only ever reads `os.name` to choose
    its branch, so its module-global `os` is swapped for a proxy and every other attribute still comes
    from the real module.
    """

    class Proxy:
        name = "nt"

        def __getattr__(self, item: str) -> object:
            return getattr(os, item)

    return Proxy()


def test_the_windows_lock_sits_far_beyond_the_pid_text(tmp_path: Path, monkeypatch) -> None:
    """F6a: `LockFile` must not cover a byte of the carrier's own pid text.

    On the rig, `msvcrt.locking` on byte 0 made `read_holder()` return `Holder(pid=None, raw='')` for
    a live holder, so the skip line could not name the process (seven Windows tests). The lock now
    sits at byte `LOCK_OFFSET`; this asserts the range we ask for, that the carrier's whole payload is
    outside it, and that the unlock asks for the same range (an unlock at the wrong offset leaves the
    claim behind). Contract test — see `_fake_windows_kernel`.
    """
    from ingest import lock as ingest_lock

    module, calls = _fake_windows_kernel()
    monkeypatch.setitem(sys.modules, "msvcrt", module)
    monkeypatch.setattr(ingest_lock, "os", _fake_windows_os())

    folder = tmp_path / "session"
    folder.mkdir()
    lock = try_acquire(folder)
    assert lock.held and lock.created
    payload = lock_path(folder).read_bytes()
    holder = read_holder(lock_path(folder))
    lock.release()

    assert holder.pid == os.getpid(), "the carrier was not readable while it was held"
    assert holder.raw, "the pid text was not read at all"
    assert [(what, offset, nbytes) for what, _, offset, nbytes in calls] == [
        ("lock", ingest_lock.LOCK_OFFSET, ingest_lock.LOCK_BYTES),
        ("unlock", ingest_lock.LOCK_OFFSET, ingest_lock.LOCK_BYTES),
    ], "the unlock must be the same byte range as the lock, or Windows keeps the claim"
    assert ingest_lock.LOCK_OFFSET >= 1_000_000, "the fix list's own suggestion: byte 1,000,000"
    assert len(payload) < ingest_lock.LOCK_OFFSET, "the locked range would cover the pid text"
    assert not lock_path(folder).exists(), "release() left the carrier behind"


def test_a_windows_holder_is_named_and_its_carrier_is_left_alone(tmp_path: Path,
                                                               monkeypatch) -> None:
    """F6a, the decision: the second instance is refused by the byte range, reads the pid out of the
    carrier anyway, and says whose folder it is — without unlinking the winner's carrier.

    `test_a_live_holder_is_skipped_not_waited_for` asserts the same thing through the POSIX `flock`;
    this one goes through the Windows branch (`os.name` faked, `_fake_windows_kernel` refusing the
    overlapping range) so the Windows code path is the one under test. Contract test — the kernel is
    simulated, our decision is not.
    """
    from ingest import lock as ingest_lock

    module, _ = _fake_windows_kernel()
    monkeypatch.setitem(sys.modules, "msvcrt", module)
    monkeypatch.setattr(ingest_lock, "os", _fake_windows_os())

    folder = tmp_path / "session"
    folder.mkdir()
    first = try_acquire(folder)
    assert first.held and first.created
    try:
        second = try_acquire(folder)
        carrier = lock_path(folder).read_text(encoding="utf-8")
    finally:
        first.release()

    assert not second.held
    assert second.holder is not None and second.holder.pid == os.getpid()
    assert str(os.getpid()) in second.note
    assert carrier == json.dumps(json.loads(carrier), sort_keys=True)


def test_a_windows_double_release_is_safe(tmp_path: Path, monkeypatch) -> None:
    """G10d: a release path that runs twice must not raise on Windows.

    The rig's v0.3.5 probe measured `PermissionError [Errno 13]` from `msvcrt.locking(fd, LK_UNLCK, 1)`
    on a range the process does not hold (`ERROR_NOT_LOCKED`), where POSIX `flock(fd, LOCK_UN)` on a
    descriptor holding nothing is a silent no-op. `Lock.release()` therefore clears `_fd` under a
    lock *before* it does anything with the descriptor, so a second call has nothing left to unlock,
    close or unlink. The kernel below is the strict one (`unlock_unlocked_raises=True`): an unlock of
    a range that is not held — the second release, or the wrong offset — raises exactly as Windows
    does, so a release that tried it again would fail this test.

    Contract test: the holding of the range is simulated, the double release is ours. Not provable on
    Linux is the Windows-only half — that `unlink` of a carrier whose handle is still open is
    refused (F6b) — which no POSIX filesystem does.
    """
    from ingest import lock as ingest_lock

    module, calls = _fake_windows_kernel(unlock_unlocked_raises=True)
    monkeypatch.setitem(sys.modules, "msvcrt", module)
    monkeypatch.setattr(ingest_lock, "os", _fake_windows_os())

    folder = tmp_path / "session"
    folder.mkdir()
    lock = try_acquire(folder)
    assert lock.held and lock.locked
    assert lock_path(folder).exists()

    lock.release()
    assert not lock_path(folder).exists(), "release() left the carrier behind"
    lock.release()                                    # the double release: nothing to unlock
    lock.release()
    with lock:                                        # __exit__ after an explicit release()
        pass

    unlocks = [call for call in calls if call[0] == "unlock"]
    assert len(unlocks) == 1, f"exactly one unlock, one byte range: {calls}"
    assert unlocks[0][2] == ingest_lock.LOCK_OFFSET and unlocks[0][3] == ingest_lock.LOCK_BYTES
    assert not lock.held


def test_a_windows_release_after_a_failed_claim_does_not_unlock(tmp_path: Path,
                                                                monkeypatch) -> None:
    """G10d, the other half: no kernel lock means nothing to unlock.

    On a filesystem that cannot lock a byte range at all, `_lock_fd` answers `None` and the claim
    rests on the carrier's pid and age (`Lock.locked` is False). Releasing it used to call
    `UnlockFile` anyway, which Windows answers with `ERROR_NOT_LOCKED` → `PermissionError`. Nothing
    was ever locked, so the release must not ask — asserted here with a kernel that refuses every
    claim and raises on any unlock of an unheld range.
    """
    from ingest import lock as ingest_lock

    module, calls = _fake_windows_kernel(unlock_unlocked_raises=True, lock_error=errno.EINVAL)
    monkeypatch.setitem(sys.modules, "msvcrt", module)
    monkeypatch.setattr(ingest_lock, "os", _fake_windows_os())

    folder = tmp_path / "session"
    folder.mkdir()
    lock = try_acquire(folder)
    assert lock.held, "the pid-and-age fallback did not claim the folder"
    assert not lock.locked
    assert "no kernel lock" in lock.note, lock.note

    lock.release()                                    # must not attempt an unlock, must not raise
    lock.release()

    assert [call[0] for call in calls] == ["lock"], f"a release asked the kernel to unlock: {calls}"
    assert not lock_path(folder).exists()
    assert not lock.held


def test_release_is_safe_from_several_threads(tmp_path: Path) -> None:
    """Two callers, one claim: `release()` is serialised, so the descriptor is closed exactly once.

    The page's request threads and the recorder's writer thread can both reach a release path (G10d
    asks for every path that can run twice), and a second `os.close` on a descriptor number the
    process has meanwhile reused is a much worse outcome than the `EBADF` it usually is.
    """
    import threading

    lock = try_acquire(tmp_path)
    assert lock.held
    errors: list[BaseException] = []

    def drop() -> None:
        try:
            lock.release()
        except BaseException as exc:                  # noqa: BLE001 - a thread's failure is the point
            errors.append(exc)

    threads = [threading.Thread(target=drop) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors, errors
    assert not lock_path(tmp_path).exists()
    assert not lock.held


def test_a_repair_that_cannot_replace_reports_and_skips(tmp_path: Path, monkeypatch,
                                                        capsys) -> None:
    """F6b: Windows refuses `os.replace` onto `raw.csv.gz` while a handle holds the target.

    `Path.open` and `_open()` ask for `FILE_SHARE_READ | FILE_SHARE_WRITE` but not
    `FILE_SHARE_DELETE`, and `MoveFileExW` cannot swap such an entry: the rig measured
    `PermissionError: [WinError 5] Access is denied` out of `core/session.py:98`, escaping through
    `rewrite_raw`. The contract is now report-and-skip: `False`, one line on stderr, the original
    bytes untouched, no temp left. `PermissionError` is raised here exactly as Windows raises it, so
    this test is platform-independent — it is not a simulation of the kernel, only of its answer.
    """
    from ingest.recover import rewrite_raw

    path = tmp_path / "raw.csv.gz"
    path.write_bytes(_member(_rows(3)))
    before = path.read_bytes()

    def denied(src, dst, *args, **kwargs):
        raise PermissionError(errno.EACCES, "Access is denied", str(dst))

    monkeypatch.setattr(os, "replace", denied)

    assert rewrite_raw(path, COLUMNS, _rows(2)) is False
    assert path.read_bytes() == before, "a refused replacement still changed the stream"
    assert "was not rewritten" in capsys.readouterr().err
    assert not [p for p in tmp_path.iterdir() if p.name.endswith(".tmp")]
    assert read_raw_stream(path).rows_read == 3, "the stream it left behind must still read"


def test_repair_at_start_survives_a_stream_it_cannot_replace(tmp_path: Path, monkeypatch,
                                                             capsys) -> None:
    """F6b where the rig met it: `repair_at_start` walks every folder at start-up.

    One folder's `raw.csv.gz` cannot be replaced (a handle on the target, Defender, a read-only
    share). That must end as one skipped artefact with a reason — the lap files and `session.json` are
    still rebuilt, the stream is left exactly as it was — and never as an exception that stops the
    walk before the later folders are reached.
    """
    from ingest.lifecycle import repair_at_start

    folder = _killed_session(tmp_path)
    raw = folder / "raw.csv.gz"
    before = raw.read_bytes()
    real_replace = os.replace

    def denied(src, dst, *args, **kwargs):
        if Path(dst).name == "raw.csv.gz":
            raise PermissionError(errno.EACCES, "Access is denied", str(dst))
        return real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "replace", denied)

    repaired = repair_at_start(tmp_path)                 # must not raise

    assert repaired == [folder.name]
    assert raw.read_bytes() == before, "the stream was touched after the replacement was refused"
    err = capsys.readouterr().err
    assert "was not rewritten" in err
    assert read_raw_stream(raw, strict=False).rows_read > 0
    assert not (folder / "session.inprogress").exists(), "the marker must still be cleared"
    assert not lock_path(folder).exists(), "the repairer kept the folder after it was done"


def test_repair_at_start_walks_past_a_folder_it_cannot_write(tmp_path: Path, monkeypatch,
                                                             capsys) -> None:
    """F6b, the requirement in one sentence: a repair that cannot write one folder never raises into
    `repair_at_start`.

    The refusal is injected at the folder level (`recover` raising the `PermissionError` Windows
    raises), because that is the contract under test here; that the stream itself is reported and
    skipped is `test_repair_at_start_survives_a_stream_it_cannot_replace` and
    `test_a_repair_that_cannot_replace_reports_and_skips`. Two interrupted folders: the first one's
    repair is refused, the second one's must still happen, and the refused one keeps its marker so the
    next start tries it again.
    """
    from ingest import recover as recover_module
    from ingest.lifecycle import OK, inspect, repair_at_start

    first = _killed_session(tmp_path)
    # `_killed_session` names the folder after the session, so a second one in the same parent needs
    # a name of its own; it is built in a subfolder and renamed next to the first.
    staging = tmp_path / "staging"
    moved = _killed_session(staging).rename(tmp_path / "second-session")

    real_recover = recover_module.recover

    def denied(folder, *, lock=None):
        if Path(folder) == first:
            raise PermissionError(errno.EACCES, "Access is denied", str(Path(folder) / "raw.csv.gz"))
        return real_recover(folder, lock=lock)

    monkeypatch.setattr(recover_module, "recover", denied)

    repaired = repair_at_start(tmp_path)                 # must not raise

    assert repaired == [moved.name], "the walk stopped at the folder it could not write"
    assert "could not repair" in capsys.readouterr().out
    assert inspect(moved) == OK
    assert inspect(first) == "repair", "the refused folder must stay on the next start's list"
    assert not lock_path(first).exists() and not lock_path(moved).exists()
