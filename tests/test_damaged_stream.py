"""rig F1 — `raw.csv.gz` is read member by member, and a stream that stops early says so.

The 16:03 drive's stream is the fixture that matters: 144,194 rows, then bytes nobody can
decompress — 22,139,763 of them in the development checkout's copy of the drive, 32,695,158 in the rig's, which
is the same recording with a longer run of garbage after the readable member (G19). The old reader returned the rows and said nothing, which is how the app came to treat
three laps of a thirteen-lap drive as the whole drive. Every test here is one sentence of that fix.
"""

from __future__ import annotations

import gzip
import json
import shutil
from pathlib import Path

import pytest
from real_drives import drive, needs, require_stream

from core.csvio import (TAIL_GARBAGE, TAIL_TRUNCATED, TAIL_ZERO_GAP, StreamDamageError, read_raw,
                        read_raw_stream, write_csv)

REPO = Path(__file__).resolve().parent.parent
DRIVE_1603 = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
DRIVE_1134 = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")

COLUMNS = ["t_s", "lap", "lap_dist_m", "speed_kmh", "terrain_fl"]


def _rows(start: int, count: int) -> list[dict]:
    return [{"t_s": start + 0.02 * i, "lap": 1, "lap_dist_m": 100.0 * i, "speed_kmh": 80.0,
             "terrain_fl": 0} for i in range(count)]


def _csv(rows: list[dict], *, header: bool = False) -> bytes:
    """One CSV chunk as bytes, the way `GzipTextWriter` writes it (no header unless asked)."""
    body = "".join(",".join(f"{r[c]:.6f}" if c != "lap" else f"{r[c]:d}" for c in COLUMNS) + "\n"
                   for r in rows)
    return ((",".join(COLUMNS) + "\n") if header else "") .encode() + body.encode()


def _member(rows: list[dict], *, header: bool = False) -> bytes:
    return gzip.compress(_csv(rows, header=header), mtime=0)


def _session(tmp_path: Path, raw: bytes, laps: list[dict], *, name: str = "sess") -> Path:
    folder = tmp_path / name
    (folder / "laps").mkdir(parents=True, exist_ok=True)
    (folder / "raw.csv.gz").write_bytes(raw)
    (folder / "session.json").write_text(json.dumps({
        "format_version": 1, "game": "AMS2", "source": "native_ams2", "track": "Nurburgring_2020",
        "layout": "Nordschleife", "car": "Formula HiTech Gen1 Model3", "car_class": "F-Hitech_Gen1",
        "date_utc": "2026-11-29T16:03:59Z", "track_length_m": 1000.0, "sample_hz": 50.92,
        "laps": laps, "warnings": [],
    }), encoding="utf-8")
    return folder


def _lap(number: int, time_s: float) -> dict:
    return {"number": number, "time_s": time_s, "type": "timed", "valid": True,
            "sector_times_s": [], "conditions": {}}


# ------------------------------------------------------------------ the fixtures the specification names
def test_a_two_member_file_is_read_whole(tmp_path: Path) -> None:
    """A file a viewer rebuilt and a recorder kept writing is two members, not one (rig F1)."""
    data = _member(_rows(0, 3), header=True) + _member(_rows(3, 3))
    path = tmp_path / "raw.csv.gz"
    path.write_bytes(data)

    stream = read_raw_stream(path, strict=False)

    assert stream.members == 2
    assert stream.rows_read == 6
    assert [row["lap_dist_m"] for row in stream.rows] == [0.0, 100.0, 200.0, 0.0, 100.0, 200.0]
    assert not stream.damaged
    assert stream.tail == "clean"
    assert stream.tail_is_valid_member
    assert stream.unreadable_bytes == 0
    assert stream.total_bytes == stream.decoded_bytes == len(data)
    assert stream.sentence().startswith("the stream is intact")
    # and `read_raw`, the old name, is the same rows
    assert read_raw(path, strict=False)[1] == stream.rows


def test_a_garbage_tail_is_reported_not_swallowed(tmp_path: Path) -> None:
    good = _member(_rows(0, 4), header=True)
    garbage = b"\x00" * 0 + b"this is not gzip, it is what a half-written file leaves" * 30
    path = tmp_path / "raw.csv.gz"
    path.write_bytes(good + garbage)

    stream = read_raw_stream(path, strict=False)

    assert stream.rows_read == 4                      # every row the readable member held
    assert stream.members == 1
    assert stream.damaged
    assert stream.decoded_bytes == len(good)           # where decoding stopped, exactly
    assert stream.unreadable_bytes == len(garbage)
    assert stream.decoded_bytes + stream.unreadable_bytes == len(good) + len(garbage)
    assert stream.tail == TAIL_GARBAGE
    assert not stream.tail_is_valid_member
    assert stream.recoverable_member_offset is None
    assert "bytes unreadable" in stream.sentence()
    # strict is how a reader that cannot say anything useful fails loudly (it used to end silently)
    with pytest.raises(StreamDamageError):
        read_raw_stream(path)


def test_a_member_hidden_inside_the_damage_is_found(tmp_path: Path) -> None:
    """The converse of "cannot be decompressed": if a member is in there, the reader says where."""
    first = _member(_rows(0, 2), header=True)
    second = _member(_rows(2, 2))
    path = tmp_path / "raw.csv.gz"
    path.write_bytes(first + b"\x00" * 32 + second)

    stream = read_raw_stream(path, strict=False)

    assert stream.damaged and stream.tail == TAIL_ZERO_GAP
    assert stream.recoverable_member_offset == len(first) + 32
    assert stream.tail_is_valid_member             # something after the damage is still readable
    assert stream.rows_read == 2                   # ...but it is not guessed into the rows


def test_a_recorder_killed_mid_member_still_yields_its_rows(tmp_path: Path) -> None:
    whole = _member(_rows(0, 5), header=True)
    path = tmp_path / "raw.csv.gz"
    path.write_bytes(whole[:-12])                  # no trailer: what a hard kill leaves behind

    stream = read_raw_stream(path, strict=False)

    assert stream.tail == TAIL_TRUNCATED
    assert stream.damaged
    assert stream.rows_read >= 3                   # the flushed rows, minus the torn last line
    assert "truncated" in stream.sentence() and "unfinished gzip member" in stream.sentence()
    with pytest.raises(EOFError):                  # the behaviour recover was built around
        read_raw(path)


def test_an_intact_stream_is_unchanged(tmp_path: Path) -> None:
    data = _member(_rows(0, 4), header=True)
    path = tmp_path / "raw.csv.gz"
    path.write_bytes(data)
    stream = read_raw_stream(path)
    assert not stream.damaged and stream.tail == "clean" and stream.members == 1
    assert stream.rows_read == 4 and stream.unreadable_bytes == 0


# ------------------------------------------------------------------ the measured drive
@needs(DRIVE_1603, "the 2026-11-29 16:03 drive")
def test_the_1603_stream_stops_at_byte_21878293() -> None:
    """The drive the release is about: one member, then bytes nothing can decompress.

    v0.4.0 (G19): every number here is the drive's own, because the rig's 16:03 drive is not the
    copy the development checkout carries. What the two copies share is the readable part — the recorder wrote
    those bytes once — and what they do not share is how much garbage follows it: 22,139,763 bytes
    on the development checkout's 44,018,056-byte file, 32,695,158 on the rig's 54,573,451-byte one. So the
    stop is checked against `gzip` itself (the prefix inflates to exactly the rows the reader
    reports, the bytes after it inflate to nothing) and the sizes are measured from the file. The
    drive on the rig is *longer*, not different, and a test must not fail for that.
    """
    path = DRIVE_1603 / "raw.csv.gz"
    raw = path.read_bytes()
    stream = read_raw_stream(path, strict=False)

    assert stream.members == 1
    # the size the reader reports is the size of the file it was given ...
    assert stream.total_bytes == len(raw)
    assert stream.decoded_bytes + stream.unreadable_bytes == stream.total_bytes
    assert 0 < stream.decoded_bytes < stream.total_bytes, "this drive is damaged on every copy"
    # ... and it stopped at the same byte on both copies: 21,878,293 is where the recorder's own
    # member ends (the header of the drive it recorded, not a number chosen for one checkout)
    assert stream.decoded_bytes == 21_878_293
    # that prefix really is one whole member, and it holds exactly the rows the reader counted
    decoded = gzip.decompress(raw[:stream.decoded_bytes]).decode()
    lines = decoded.splitlines()
    assert len(lines) - 1 == stream.rows_read == 144_194      # one header line, then data
    # and the bytes after it really are unreadable: the reader did not stop one byte early
    with pytest.raises((OSError, EOFError)):                  # `BadGzipFile` is an `OSError`
        gzip.decompress(raw[stream.decoded_bytes:])
    assert stream.tail == TAIL_ZERO_GAP
    assert not stream.tail_is_valid_member
    assert stream.recoverable_member_offset is None
    # the last sample is the last row of what could be read, and the sentence says those numbers
    assert stream.last_t_s == pytest.approx(float(lines[-1].split(",")[0]), abs=0.001)
    assert stream.sentence() == (
        f"the stream is damaged after {stream.last_t_s:.3f} s: "
        f"{stream.rows_read:,} rows read, {stream.unreadable_bytes:,} bytes unreadable")
    # half the file is unreadable and the old reader said nothing about it — 60 % of the rig's
    # longer copy is: what the test claims is that the fraction it reports is the ratio of the
    # bytes it could read to the bytes in the file, not a pinned 0.497
    assert stream.readable_fraction == pytest.approx(stream.decoded_bytes / stream.total_bytes)
    assert stream.readable_fraction < 0.5


@needs(DRIVE_1134, "the 2026-11-29 11:34 drive")
def test_the_clean_drive_is_not_called_damaged() -> None:
    # a converted drive has no stream to be intact: rig check 2026-12-05 §10, the 11:34 drive's
    # stream went with the conversion, so this is a skip there and not a claim about damage
    stream = read_raw_stream(require_stream(DRIVE_1134, "the 2026-11-29 11:34 drive"), strict=False)
    assert not stream.damaged
    assert stream.members == 1
    assert stream.sentence().startswith("the stream is intact")


# ------------------------------------------------------------------ what the driver sees
def test_check_bat_says_the_stream_is_damaged(tmp_path: Path, capsys) -> None:
    from ingest.check import main as check_main

    raw = _member(_rows(0, 30), header=True) + b"garbage that no reader can inflate" * 10
    folder = _session(tmp_path, raw, [_lap(1, 10.0)])
    capsys.readouterr()

    assert check_main([str(folder)]) == 0
    out = capsys.readouterr().out
    assert "F1" in out and "SUSPECT" in out
    assert "the stream is damaged after" in out and "bytes unreadable" in out


def test_the_report_does_not_take_a_lap_count_from_a_short_stream(tmp_path: Path) -> None:
    """Three laps recorded, one lap's rows decodable: the report still says three (rig F1)."""
    from analysis.report import build_report

    raw = _member(_rows(0, 30), header=True) + b"\x00" * 16 + b"\xab\xcd" * 400
    folder = _session(tmp_path, raw, [_lap(1, 10.0), _lap(2, 11.0), _lap(3, 12.0)])

    report = build_report(folder)

    assert report["stream"]["damaged"] is True
    assert report["stream"]["unreadable_bytes"] > 0
    assert len(report["laps"]) == 3                       # session.json, not the stream
    assert any("the stream is damaged" in note for note in report["notes"])
    assert any("not from the stream" in note for note in report["notes"])
    assert not any("session.json" in note for note in report["notes"])   # G19: a file name, no path


def test_the_session_page_says_it(tmp_path: Path) -> None:
    from analysis.report import build_report
    from core.serve import _report_body

    raw = _member(_rows(0, 30), header=True) + b"not gzip" * 50
    folder = _session(tmp_path, raw, [_lap(1, 10.0), _lap(2, 11.0)])
    report = build_report(folder)

    body = _report_body(report, None)

    assert "the stream is damaged" in body
    # G19: the note names the list the laps come from, not a file on disk — the rig's own pages
    # counted the word `session.json` in it as a path, and the check now fails on a file name
    assert "come from the recorded lap list" in body
    assert "session.json" not in body


def test_recover_neither_shrinks_the_lap_list_nor_throws_the_bytes_away(tmp_path: Path) -> None:
    from core.session import read_json
    from ingest.recover import recover

    raw = _member(_rows(0, 30), header=True) + b"\x00" * 16 + b"\xab\xcd" * 400
    folder = _session(tmp_path, raw, [_lap(1, 10.0), _lap(2, 11.0), _lap(3, 12.0)])
    before = (folder / "raw.csv.gz").read_bytes()

    result = recover(folder)

    assert result["damaged"] is True
    assert len(read_json(folder / "session.json")["laps"]) == 3   # not 1
    assert (folder / "raw.csv.gz").read_bytes() == before          # the unreadable bytes are kept
