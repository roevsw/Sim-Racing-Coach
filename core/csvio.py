"""Reading and writing the lap-file CSVs (CONTRACT.md §2, Appendix A).

Values go out with six decimals and come back as floats; an empty cell is `None` on the way in and
`None` on the way out, never 0. The gzip member is written with mtime 0 so two runs produce the same
bytes.
"""

from __future__ import annotations

import codecs
import csv
import gzip
import io
import os
import re
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

from core import memory
from core.contract import CANONICAL_COLUMNS, EVIDENCE_COLUMNS, INTEGER_CHANNELS, RAW_COLUMNS


#: The columns that read and write as integers: the lap counter, the integer channels and the §16 N2
#: evidence. One frozenset, because the check runs once per *cell*: on the 28-lap Monza drive a
#: Report page parses 18.7 million cells, and two linear scans of a tuple per cell measured 1.1 s of
#: the build (`tests/test_report_memory.py`). `column == "lap"` is a member of neither tuple, so it
#: is added here rather than compared.
_INTEGER_COLUMNS = frozenset(INTEGER_CHANNELS) | frozenset(EVIDENCE_COLUMNS) | {"lap"}


def _is_integer_column(column: str) -> bool:
    """Counters print as integers: the lap counter, the integer channels, and the §16 N2 evidence."""
    return column in _INTEGER_COLUMNS


def format_value(column: str, value: object) -> str:
    if value is None:
        return ""
    if _is_integer_column(column):
        try:
            return str(int(value))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return ""
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return ""
    if number != number:  # NaN
        return ""
    if number in (float("inf"), float("-inf")):
        return ""  # §3 allows number or empty, never the token "inf"
    return f"{number:.6f}"


def parse_value(column: str, text: str) -> float | int | None:
    if text is None or text == "":
        return None
    if _is_integer_column(column):
        try:
            return int(float(text))
        except ValueError:
            return None
    try:
        return float(text)
    except ValueError:
        return None


def parser_for(column: str):
    """`parse_value` with the column already decided — what a CSV reader asks for once per column.

    Same answers as `parse_value(column, text)` for every cell of that column, and the column is
    looked up once per file instead of once per cell (18.7 million lookups on the Monza drive).
    """
    if column in _INTEGER_COLUMNS:
        def read_integer(text: str) -> float | int | None:
            if text is None or text == "":
                return None
            try:
                return int(float(text))
            except ValueError:
                return None
        return read_integer

    def read_number(text: str) -> float | int | None:
        if text is None or text == "":
            return None
        try:
            return float(text)
        except ValueError:
            return None
    return read_number


# ------------------------------------------------------------------------------------------------
# opening the recording file so that no second process can write into it (F5, rig v0.3.3 §1)
# ------------------------------------------------------------------------------------------------
# `Path.open("wb")` — what this writer used to call — asks Windows for a handle whose share mode is
# `_SH_DENYNO`: any other process may open the same file for writing. A repairer that truncated
# `raw.csv.gz` while the recorder still held its handle at an old offset is exactly what damaged the
# 16:03 drive (a run of NUL bytes, then a headerless deflate fragment: `TAIL_ZERO_GAP`). The
# recorder now asks for a handle that **denies write sharing**, so a second process's open fails with
# `ERROR_SHARING_VIOLATION` (32) for as long as the recording lives.
#
# Windows: `CreateFileW(path, GENERIC_WRITE, FILE_SHARE_READ, NULL, CREATE_ALWAYS, ...)`. Readers keep
# working — the session page, Defender, `check.bat` — writers do not. The HANDLE becomes a Python file
# object through `msvcrt.open_osfhandle` with `O_WRONLY | O_BINARY`, which passes ownership of the
# handle to the CRT descriptor, so closing the file closes the HANDLE.
#
# POSIX: `os.open` + `fcntl.flock(LOCK_EX | LOCK_NB)`. That lock is advisory — it stops every
# cooperating writer (`ingest.lock`, a second repairer) and nothing that ignores it — so on this
# platform the *atomic replace* in `ingest.recover.rewrite_raw` is what protects a live recording.

GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x00000001       # the only sharing the recorder allows: read, never write
CREATE_ALWAYS = 2
FILE_ATTRIBUTE_NORMAL = 0x80
ERROR_SHARING_VIOLATION = 32


def _handle_is_invalid(handle: Any) -> bool:
    """`CreateFileW` returns INVALID_HANDLE_VALUE (-1) on failure; ctypes hands it back unsigned."""
    if not handle:
        return True
    return (int(handle) & 0xFFFFFFFFFFFFFFFF) == 0xFFFFFFFFFFFFFFFF


def _kernel32_create_file() -> Any:
    """The one Win32 call this module makes, set up for ctypes.

    Separated from its caller so the *flag contract* can be tested on a machine that has no Windows:
    the test records what we ask `CreateFileW` for (`GENERIC_WRITE`, `FILE_SHARE_READ`,
    `CREATE_ALWAYS`) and checks the error translation. That is a test of our request, not of Windows.
    """
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                     wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD,
                                     wintypes.HANDLE)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    return kernel32


def _to_python_fd(handle: Any) -> int:
    """Hand the Win32 HANDLE to the CRT: `msvcrt.open_osfhandle` takes ownership of it, so closing
    the Python file closes the handle."""
    import msvcrt

    return msvcrt.open_osfhandle(int(handle), os.O_WRONLY | getattr(os, "O_BINARY", 0))


def _last_windows_error() -> int:
    import ctypes

    return ctypes.get_last_error()


def _open_deny_write_windows(path: Path) -> Any:
    kernel32 = _kernel32_create_file()
    handle = kernel32.CreateFileW(str(path), GENERIC_WRITE, FILE_SHARE_READ, None,
                                  CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, None)
    if _handle_is_invalid(handle):
        error = _last_windows_error()
        raise OSError(error, f"CreateFileW could not open {path.name} for writing"
                      + (" (another handle denies write sharing)"
                         if error == ERROR_SHARING_VIOLATION else ""))
    try:
        fd = _to_python_fd(handle)
    except OSError:
        kernel32.CloseHandle(handle)
        raise
    return open(fd, "wb", closefd=True)


def open_deny_write(path: Path) -> Any:
    """Open `path` for writing with no other process allowed to open it for writing.

    Windows gets the real thing (`CreateFileW` + `FILE_SHARE_READ`); POSIX gets the closest advisory
    equivalent and relies on the atomic replace for the non-cooperating case. See the block above.
    """
    path = Path(path)
    if os.name == "nt":
        return _open_deny_write_windows(path)
    handle = path.open("wb")
    try:
        import fcntl
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (ImportError, OSError):
        pass                                   # advisory only; see above
    return handle


class GzipTextWriter:
    """Incremental UTF-8 text writer over a deterministic gzip member.

    `exclusive=True` opens the file through `open_deny_write`: the recorder's handle on `raw.csv.gz`
    must not be openable for writing by any second process while the session lives (F5).
    """

    def __init__(self, path: Path, *, exclusive: bool = False) -> None:
        self.path = Path(path)
        self._binary = open_deny_write(self.path) if exclusive else self.path.open("wb")
        self._gzip = gzip.GzipFile(filename="", mode="wb", fileobj=self._binary, mtime=0)
        self._text = io.TextIOWrapper(self._gzip, encoding="utf-8", newline="")

    def write(self, text: str) -> None:
        self._text.write(text)

    def flush(self) -> None:
        self._text.flush()
        self._gzip.flush()
        # ...and the bytes must leave the process: `GzipFile.flush` hands the deflate output to the
        # buffered binary file below, which is a Python buffer, not the OS. Without this line a §5
        # flush can be followed by a hard kill that loses everything since the buffer last filled.
        self._binary.flush()

    def close(self) -> None:
        try:
            self._text.flush()
        finally:
            self._gzip.close()
            self._binary.close()

    def __enter__(self) -> "GzipTextWriter":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def write_csv(path: Path, columns: Sequence[str], rows: Iterable[dict]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([format_value(c, row.get(c)) for c in columns])


def read_csv(path: Path) -> tuple[list[str], list[dict]]:
    """Returns (columns, rows). Rows hold None for empty cells.

    A **lap file** (`<folder>/laps/lap_NNN.csv`) is read from its binary column store instead of
    being parsed again — `laps.columns`, design 2026-12-03 §3 A. The store holds exactly the values
    this function used to parse out of the text (its own module docstring says what each channel is
    stored as and what that costs), and every failure of the store falls back to the text below, so
    a reader can never be worse off than before. Nothing about the answer changes: same columns in
    the file's own order, same numbers, an empty cell still `None`.
    """
    path = Path(path)
    from laps import columns as lap_columns
    if lap_columns.is_lap_file(path):
        try:
            return lap_columns.rows_for(path)
        except (lap_columns.StoreError, OSError, EOFError):
            pass                                     # the text below is the answer of last resort
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        try:
            columns = next(reader)
        except StopIteration:
            return [], []
        parsers = [parser_for(c) for c in columns]
        rows = []
        for record in reader:
            if not record:
                continue
            row = {c: parsers[i](record[i]) if i < len(record) else None
                   for i, c in enumerate(columns)}
            rows.append(row)
    return columns, rows


# ---------------------------------------------------------------------------------------------
# raw.csv.gz: every gzip member, and where decoding stops (rig F1)
# ---------------------------------------------------------------------------------------------
#
# The 16:03 drive's `raw.csv.gz` is two things at once. A viewer "repaired" the session while the
# recorder was still writing it, so the file begins with one complete, valid gzip member and then
# holds 22,139,763 bytes the recorder appended at its *own* file offset: first a run of NUL bytes
# where the repaired file was shorter than that offset, then a bare deflate fragment with no header.
# The old reader inflated member one, saw `eof` and returned 144,194 rows without a word — which is
# how "the stream is shorter than the session" got said about a stream that was *damaged*, and why
# the app analysed three laps of a thirteen-lap drive as if nothing were wrong.
#
# So a reader here walks every member, keeps the offset where decoding stops, says what the leftover
# bytes are, and asks whether a member can be found again inside them. Nothing about this changes
# what a *lane* row is: the same CSV, the same columns, the same `None` for an empty cell.

GZIP_MAGIC = b"\x1f\x8b\x08"
TAIL_CLEAN = "clean"                        # every byte decoded; nothing is left over
TAIL_TRUNCATED = "truncated_member"         # the last member never reached its trailer (killed writer)
TAIL_BAD_MEMBER = "bad_member"              # a header that says "gzip" and then does not inflate
TAIL_ZERO_GAP = "zero_gap_then_fragment"    # NUL run then a headerless deflate fragment (the 16:03 shape)
TAIL_GARBAGE = "garbage"                    # neither: bytes that are not gzip at all

#: The marker a session folder carries while a recorder is writing it (`ingest.lifecycle.MARKER`).
#: G20: its presence, and a pid that is still running, is what makes an unfinished last gzip member
#: "the lap being written" rather than "the recorder was killed".
INPROGRESS = "session.inprogress"

#: A NUL run this long is a file written past its own length (`seek` beyond EOF), not a stray zero.
_ZERO_GAP_BYTES = 8
#: How many candidate headers inside a damaged tail are tried before giving up on resynchronising.
_RESYNC_TRIES = 64


class StreamDamageError(EOFError):
    """`raw.csv.gz` is not entirely decodable. An `EOFError`, so every existing handler still catches it."""

    def __init__(self, stream: "RawStream", where: object = "") -> None:
        super().__init__(stream.sentence())
        self.stream = stream
        self.where = where


@dataclass(frozen=True)
class RawStream:
    """What was read out of `raw.csv.gz`, and what could not be read.

    `columns`/`rows` are exactly what `read_raw` returned before. The rest is the part a short stream
    used to swallow: `decoded_bytes` is the offset where decoding stopped, `unreadable_bytes` what is
    left after it, and `tail` how those bytes are shaped. `total_bytes == decoded_bytes +
    unreadable_bytes` always, so a page can say "21,878,293 of 44,018,056 bytes" and be believed.
    """

    columns: list[str] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)
    members: int = 0
    total_bytes: int = 0
    decoded_bytes: int = 0
    unreadable_bytes: int = 0
    tail: str = TAIL_CLEAN
    #: offset of a complete, decodable member found *inside* the leftover bytes, or None
    recoverable_member_offset: int | None = None
    last_t_s: float | None = None
    #: G20: the session folder carries `session.inprogress` with a live pid — a recorder is writing
    #: the stream right now, so an unfinished last member is the next lap, not damage.
    live: bool = False

    @property
    def rows_read(self) -> int:
        return len(self.rows)

    @property
    def pending(self) -> bool:
        """The tail is unfinished **because the recorder is writing it now** (G20).

        The last gzip member of a live `raw.csv.gz` has no trailer until `close()` writes one, so a
        stream read while the driver is still out on track always ends in `truncated_member` — which
        is what the Laguna Seca Report called "truncated … recorder killed mid-write" while the
        session was being recorded, and what it stopped saying once the session ended. That member is
        the lap in progress.
        """
        return self.live and self.tail == TAIL_TRUNCATED

    @property
    def damaged(self) -> bool:
        """The file holds bytes this reader could not turn into rows (or a member with no trailer).

        G20: an unfinished last member of a stream whose recorder is **still running** is not damage
        (`pending`); the same bytes with the writer gone are, and that is the drive `recover` exists
        for. Everything that refuses on damage — `read_raw(strict=True)`, `check.bat` F1, a lap
        delete, the note on the page — therefore says nothing about a recording in progress.
        """
        return self.tail != TAIL_CLEAN and not self.pending

    @property
    def tail_is_valid_member(self) -> bool:
        """Is what is left over (or where it starts) a gzip member this reader can decode?

        True for an intact file — nothing is left over — and true when a member can be found again
        inside a damaged tail. False is the measured answer for the 16:03 drive: across its
        22,139,763 unreadable bytes there is not one gzip header, so no amount of scanning recovers
        a row after byte 21,878,293. A `pending` tail is a member *being written* (G20): valid, just
        not finished.
        """
        return self.tail == TAIL_CLEAN or self.pending or self.recoverable_member_offset is not None

    @property
    def readable_fraction(self) -> float:
        return 1.0 if not self.total_bytes else self.decoded_bytes / self.total_bytes

    def sentence(self) -> str:
        """The one line the page, `check.bat` and `recover` print. Rig F1 fixes its shape."""
        rows = f"{self.rows_read:,} rows read"
        if self.pending:
            return (f"the stream is still being written: {rows} so far, the last "
                    f"{self.unreadable_bytes:,} bytes are the gzip member the recorder is "
                    f"appending")
        if not self.damaged:
            return (f"the stream is intact: {rows} in {self.members} gzip "
                    f"member{'' if self.members == 1 else 's'}, {self.total_bytes:,} bytes")
        when = "" if self.last_t_s is None else f" after {float(self.last_t_s):.3f} s"
        if self.tail == TAIL_TRUNCATED:
            return (f"the stream is truncated{when}: {rows}, the last "
                    f"{self.unreadable_bytes:,} bytes are an unfinished gzip member (no trailer)")
        return (f"the stream is damaged{when}: {rows}, "
                f"{self.unreadable_bytes:,} bytes unreadable")

    def as_dict(self) -> dict:
        """The record as JSON, for the session page and `/api/sessions/<id>/analysis`."""
        return {
            "damaged": self.damaged,
            #: G20 (additive): `recording` is the folder's state, `pending` is what makes this
            #: stream's unfinished tail not damage. A page prints neither; they say why there is no
            #: note.
            "recording": self.live,
            "pending": self.pending,
            "rows_read": self.rows_read,
            "members": self.members,
            "total_bytes": self.total_bytes,
            "decoded_bytes": self.decoded_bytes,
            "unreadable_bytes": self.unreadable_bytes,
            "tail": self.tail,
            "tail_is_valid_member": self.tail_is_valid_member,
            "recoverable_member_offset": self.recoverable_member_offset,
            "last_t_s": self.last_t_s,
            "sentence": self.sentence(),
            "detail": self.detail(),
        }

    def detail(self) -> str:
        """Why it stopped, in a clause the driver can act on. Empty when nothing is wrong."""
        if self.pending:
            return "still recording: the last lap is not finished yet"
        if not self.damaged:
            return ""
        at = f"byte {self.decoded_bytes:,} of {self.total_bytes:,}"
        if self.tail == TAIL_TRUNCATED:
            return (f"the member that starts at {at} never reached its trailer, which is what a "
                    f"recorder killed mid-write leaves behind")
        if self.tail == TAIL_BAD_MEMBER:
            return f"a gzip member starts at {at} and cannot be inflated"
        if self.tail == TAIL_ZERO_GAP:
            return (f"at {at} the file holds a run of NUL bytes and then a deflate fragment with no "
                    f"header — a writer appending at its own offset after the file was shortened, "
                    f"which is not recoverable: a deflate stream cannot be resynchronised")
        return f"the bytes from {at} are not a gzip member"


#: What `str.splitlines()` breaks a line at, in the order it prefers: the pair first, so a `\r\n`
#: file is not read as a line ending in `\r` plus an empty line.
_LINE_BOUNDARY = re.compile("\r\n|[\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029]")
_LINE_CHUNK = 1 << 20


def _decoded_lines(text: bytes):
    """The stream's lines, decoded a chunk at a time, with a torn last line dropped (§5).

    `text.decode(...).splitlines()` materialised every line of the file as its own string before a
    single row was parsed: on the 28-lap Monza drive that is 112 488 line strings (~65 MB) held for
    the length of the parse while the row dicts — the thing the caller actually wanted — were built
    beside them. This yields the same lines, at the same boundaries, as the rows are read: the same
    BOM is stripped, undecodable bytes are replaced the same way, and the last line is not yielded
    at all when the file did not end with a newline, because a torn last line is not a row.

    A `\r` at the end of a chunk is held back: it may be the first half of a `\r\n` that the chunk
    boundary cut, and yielding it as a line end would invent a row boundary the file does not have.
    """
    decoder = codecs.getincrementaldecoder("utf-8-sig")("replace")
    rest = ""
    for start in range(0, len(text), _LINE_CHUNK):
        chunk = text[start:start + _LINE_CHUNK]
        data = rest + decoder.decode(chunk)
        cut = 0
        for match in _LINE_BOUNDARY.finditer(data):
            if match.group() == "\r" and match.end() == len(data):
                break                          # maybe the first half of a "\r\n": wait for more
            yield data[cut:match.start()]
            cut = match.end()
        rest = data[cut:]
    rest += decoder.decode(b"", True)
    if text.endswith(b"\n"):
        if rest:
            yield rest


def _classify_leftover(data: bytes, offset: int) -> str:
    """What shape the bytes at `offset` have, once no member starts there."""
    if data[offset:offset + len(GZIP_MAGIC)] == GZIP_MAGIC:
        return TAIL_BAD_MEMBER
    zeros = 0
    while offset + zeros < len(data) and data[offset + zeros] == 0 and zeros < _ZERO_GAP_BYTES:
        zeros += 1
    return TAIL_ZERO_GAP if zeros >= _ZERO_GAP_BYTES else TAIL_GARBAGE


def _next_complete_member(data: bytes, start: int) -> int | None:
    """Offset of the first gzip member after `start` that decodes completely, or None.

    Only ever run on a damaged tail, and only to answer "is anything in there still readable". A
    candidate must inflate to its own trailer *and* yield at least one line of CSV before it counts,
    so a random `1f 8b 08` inside compressed bytes is not mistaken for a member.
    """
    import zlib

    pos = start
    for _ in range(_RESYNC_TRIES):
        pos = data.find(GZIP_MAGIC, pos)
        if pos < 0:
            return None
        attempt = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            text = attempt.decompress(data[pos:])
        except zlib.error:
            pos += 1
            continue
        if attempt.eof and b"\n" in text:
            return pos
        pos += 1
    return None


#: The last few parsed streams, by the file's own identity (path, mtime, size).
#:
#: One page render asks for the rows of `raw.csv.gz` more than once: the report wants the whole
#: stream for its corner detector, `laps.read.classify_folder` wants it for the lap verdicts, and on
#: the 28-lap Monza drive (17 MB of gzip, 152 000 rows) each parse retains ~430 MB of row dicts.
#: Two parses meant two copies of the same rows alive at once — measured 1 213 MB peak RSS for one
#: Report page before this cache, 700 MB after (`tests/test_report_memory.py`). Nothing mutates a
#: row: every reader here only indexes. The key carries mtime and size, so a stream still being
#: written is re-read rather than served stale.
#:
#: The bound is **bytes, not entries** (design §3 F): one Monza stream is ~430 MB of row dicts, so
#: two of them — the old count — was already 860 MB on a machine that is also running the game. The
#: `SIMCOACH_CACHE_MB` budget (`core.memory`) decides how many fit, and a miss costs a re-parse.
_RAW_CACHE_STREAMS = memory.ByteCache("csvio.raw")

#: Whether `cache=True` is honoured at all. Off is the pre-2026-11-30 behaviour — every reader parses
#: the stream for itself — and `tests/test_report_memory.py` renders the same page both ways and
#: compares the bytes, so "one parse instead of two" is proved to be a refactor and not a change.
RAW_CACHE = True


def clear_raw_cache() -> None:
    """Drop the parsed streams. A finished folder never changes, so nothing else calls this."""
    _RAW_CACHE_STREAMS.forget()


def recording_now(folder: Path) -> bool:
    """Is this session folder being written **now** (G20)?

    `ingest.lifecycle.is_recording` owns the rule — a `session.inprogress` marker whose pid is still
    running — and this asks it, so "recording" means one thing in the whole app. A build without
    `/ingest` (CONTRACT §1 allows one) falls back to the marker's presence: the same rule without the
    pid probe, which is the most that build can know.
    """
    folder = Path(folder)
    try:
        from ingest.lifecycle import is_recording
    except ImportError:                          # a build without /ingest: the marker alone
        return (folder / INPROGRESS).is_file()
    try:
        return bool(is_recording(folder))
    except OSError:                              # a folder that vanished mid-read is not recording
        return False


def read_raw_stream(path: Path, *, strict: bool = True, resync: bool = True,
                    cache: bool = False, live: bool | None = None) -> RawStream:
    """Read `raw.csv.gz` **member by member**, and report where decoding stops (rig F1).

    * Every gzip member is read, not just the first: a file a tool appended to, or one a viewer
      rebuilt while the recorder kept writing, yields all of its rows.
    * A stream whose last member never reached its trailer still yields every complete row it held
      (that is the crash `ingest/recover` exists for), and is reported as `truncated_member`.
    * Anything after the last complete member is described: its offset, its size and its shape, and
      whether a member can be resynchronised inside it.
    * G20: `live` says whether the folder is being recorded **now**; the default `None` asks
      `recording_now(path.parent)`. A live stream whose last member has no trailer yet is `pending`,
      not damaged, and `strict=True` does not raise for it.

    `strict=True` raises `StreamDamageError` (an `EOFError`) for any of those, including the
    truncated member the old reader raised for. Every reader that shows a driver something passes
    `strict=False` and prints `sentence()`, so nothing ends silently again.
    """
    import zlib

    path = Path(path)
    live = recording_now(path.parent) if live is None else bool(live)
    key: tuple[str, int, int, bool] | None = None
    if cache and RAW_CACHE:
        try:
            stat = path.stat()
        except OSError:
            stat = None
        if stat is not None:
            # the recording state is part of the key: the same bytes are `pending` while the writer
            # runs and damaged after it is gone, and the session's last act does not touch the stream
            key = (str(path), stat.st_mtime_ns, stat.st_size, live)
            kept = _RAW_CACHE_STREAMS.get(key)
            if kept is not None:
                if strict and kept.damaged:
                    raise StreamDamageError(kept, path)
                return kept
    data = path.read_bytes()
    if not data:
        empty = RawStream(columns=[], rows=[], total_bytes=0, decoded_bytes=0, unreadable_bytes=0,
                          live=live)
        if strict:
            raise StreamDamageError(empty, path)
        return empty

    chunks: list[bytes] = []
    members = 0
    offset = 0
    stop = 0
    tail = TAIL_CLEAN
    while offset < len(data):
        if data[offset:offset + len(GZIP_MAGIC)] != GZIP_MAGIC:
            tail = _classify_leftover(data, offset)
            stop = offset
            break
        inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            chunks.append(inflater.decompress(data[offset:]))
        except zlib.error:
            tail = TAIL_BAD_MEMBER
            stop = offset
            break
        members += 1
        if not inflater.eof:
            # the member is unfinished: its rows are real, its trailer is not there
            tail = TAIL_TRUNCATED
            stop = offset
            break
        consumed = len(data) - offset - len(inflater.unused_data)
        if consumed <= 0:                      # a member that consumed nothing cannot be stepped over
            tail = TAIL_BAD_MEMBER
            stop = offset
            break
        offset += consumed
    if tail == TAIL_CLEAN:
        stop = len(data)

    text = b"".join(chunks)
    reader = csv.reader(_decoded_lines(text))
    try:
        columns = next(reader)
    except StopIteration:
        columns = []
    parsers = [parser_for(c) for c in columns]
    rows: list[dict] = []
    for record in reader:
        if not record:
            continue
        rows.append({c: parsers[i](record[i]) if i < len(record) else None
                     for i, c in enumerate(columns)})
    last_t_s = None
    if rows:
        try:
            last_t_s = float(rows[-1]["t_s"])
        except (KeyError, TypeError, ValueError):
            last_t_s = None

    stream = RawStream(
        columns=columns,
        rows=rows,
        members=members,
        total_bytes=len(data),
        decoded_bytes=stop,
        unreadable_bytes=len(data) - stop,
        tail=tail,
        recoverable_member_offset=(_next_complete_member(data, stop)
                                   if resync and tail != TAIL_CLEAN else None),
        last_t_s=last_t_s,
        live=live,
    )
    if strict and stream.damaged:
        raise StreamDamageError(stream, path)
    if key is not None:
        # what this stream costs: its rows are dicts of numbers and strings, and the walk is sampled
        # (`core.memory.nbytes_of`) because 152 000 rows of 75 values is 11 M objects to count
        _RAW_CACHE_STREAMS.put(key, stream, memory.nbytes_of(stream, sample=32))
    return stream


def read_raw(path: Path, *, strict: bool = True, cache: bool = False,
             live: bool | None = None) -> tuple[list[str], list[dict]]:
    """The rows of `raw.csv.gz` — every gzip member of it.

    Unchanged for every caller that only wants the rows. A short stream no longer ends silently: with
    `strict=True` it raises `StreamDamageError`, and `read_raw_stream` is how a reader that must tell
    the driver what happened gets the offset, the size and the shape of the unreadable tail.
    """
    stream = read_raw_stream(path, strict=strict, cache=cache, live=live)
    return stream.columns, stream.rows
