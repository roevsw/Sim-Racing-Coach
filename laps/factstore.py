"""One file per drive, holding every one of its laps' stored answers — the facts store as matrices.

**Why** (rig 2026-12-08, specification §3). Every derived answer is a JSON text file: **5 088 files, 74.9 MB**,
one file per lap per kind, with numeric arrays (`marks`, `line`) written as text numbers. Reading the
1 082 facts files alone is 1.64 s *with the files already in the OS cache*, and the store sits on the
driver's `D:`, a **7 200 rpm HDD at 95 % full**: an uncached small file costs a seek (~10 ms) before a
byte is read, so 1 082 files is ~11 s of pure seek before any parse. The driver's own words point the
same way — *"data can be stored also in cells, rows and columns, like matrices, i have worked with
larger files in Matlab, and it was fast"*.

**What this file is.** `<cache>/facts/<drive>-<hash>/facts.scb`: a header, the records, an index, and
a tail — one file per drive instead of one per lap. A page that wants one lap's answer opens the
drive's file once, reads the index (a few hundred bytes) and the one record; a page that wants the
whole drive reads it once, sequentially. The record itself is **not text**: `marks` is a `float64`
matrix, the drawing line is an integer delta vector read back with `numpy.cumsum` instead of one
`int()` per point, and the excursions are a `float64` pair list. Nothing is rounded on the way in or
out, so every number a page prints is the number the text record held (see "exact" below).

The layout
----------
All little-endian, at fixed offsets:

===  ===========================================================  ==========================
  0  `SCF1` (magic)                                             4 bytes
  4  layout version (`LAYOUT`)                                   u32
  8  number of records in the file                               u32
 12  where the index starts                                      u32
 16  how many bytes the index is                                 u32
 20  the index's crc32                                           u32
 24  flags (0 today)                                             u32
 28  the crc32 of bytes 0..27                                    u32
 32  the records, back to back
 ..  the index: one `INDEX_ENTRY` per record
 ..  the tail: `SCF1`, the index's offset, the count, the index's crc32   (16 bytes)
===  ===========================================================  ==========================

A record is `RECORD_HEADER` (40 bytes: payload length, payload crc32, kind, lap, the record's flags,
the lap file's size and mtime in nanoseconds, and the *stamp*'s length) followed by the stamp and the
payload. The index entry repeats the record's own header fields plus where it starts, so a reader that
finds a lap in the index reads its payload with one call and never walks the records.

**The stamp is opaque here.** A record may only be answered by the build that made it, and *what* that
means is `laps.facts`'s decision (`FACTS_VERSION` and `_fingerprint` — and the rule version, which
replaces them in this release). This module stores the stamp it is handed, verbatim, in the record's own
header, and hands it back; the caller compares it. That is the seam: the version key belongs to `laps.facts`, the
place the bytes live belongs here, and neither has to change when the other does.

Exact, and why every number survives
------------------------------------
The store's rule since G55 (`laps.columns`) is that a value read through a store is the value read
through the text, not an approximation of it — the millionths decision, and the rig compared page bytes
to prove it. The same holds here, on three kinds of value:

* `marks`, `excursions`, `last`, `span`, `declared_m` — `float64` in and `float64` out. A `float64`
  stored as a binary `float64` is the identical double, and JSON's text round trip was exact too, so
  the two readers agree bit for bit. NaN is the empty cell, the value `laps.facts._num` already turns
  into `None`, so nothing reads as 0 that used to read as nothing.
* the drawing line — `encode_line` writes **centimetres as integers** and delta-codes them, so the
  integers are stored as `int32` and read back with `cumsum` and one division by `100.0`. That is the
  same arithmetic on the same integers in the same order: no error is added, and the accumulate order
  that made the text form exact is the order `cumsum` uses.
* nothing is stored for a lap the recording says nothing about: no positions means no line, and
  `excursions` keeps its `None` (no surfaces recorded) apart from its `()` (recorded, none), because
  `drivable.Evidence.left_road` reads those two differently. `None` is flag `FLAG_EXCURSIONS` clear.

Atomic, and never the only copy
-------------------------------
The store is an acceleration: every byte in it can be worked out again from the lap files, and a page
never fails because the store did. So a write is a whole file written to a temporary name in the same
folder and `os.replace`d into place — the file a reader opens is always one complete container, never a
half-written one, and a container whose tail, header or index crc does not match is **not** read: it is
a miss, and the caller builds the answer again. A store that cannot be written (a read-only install) is
still answered for the run, exactly as `laps.facts` promises.

**There is no append path on purpose.** A drive's container is 20-250 kB (seven laps of the
Nordschleife), so replacing the whole file is one write of the size the recorder already writes per lap
(`lap_write_ms` 1 404 on the rig's own pause-and-pit drive, `ingest/recorder.py`), and the replace is
atomic. An append would be smaller and would give up the property that matters: that a reader opening
the file sees a complete container whatever happened to the process that wrote it.

What this file does *not* hold
------------------------------
The drive's page record (`_drive.json`, 290 kB a drive) stays JSON: it is one file per drive already,
read whole by one page, and it is a tree of page answers rather than a matrix, so packing it would buy
one open and cost a rewrite of every reader that touches it. That is a separate decision with its own
measurement (`docs/reference/store-formats.md`), and it is not this one.
"""

from __future__ import annotations

import json
import os
import struct
import threading
import time
import zlib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

import numpy as np

__all__ = [
    "MAGIC", "LAYOUT", "SUFFIX", "FACTS", "SCAN", "IDEAL", "container_path", "pack_facts",
    "unpack_facts",
    "load", "load_all", "write", "replace", "replace_many", "forget", "keep_only", "stamp_text",
    "Entry", "LineParts",
]

#: The file's first four bytes and the layout after them. A store written by a build that changed the
#: layout is not read: the magic says the file is a container, the version says whether *this* build can
#: read it, and a version this build does not know is a miss and a rebuild.
MAGIC = b"SCF1"
LAYOUT = 1
SUFFIX = ".scb"

#: The kinds of record a container holds. `FACTS` is a lap's stored facts; `SCAN` the four numbers
#: `timeloss.scan_facts` answers without building its channels, kept in the same file because a scan is
#: a per-lap stored answer like any other and a second file per lap is the thing this module removes.
FACTS = 1
SCAN = 2
#: ...and `VERDICT` (v0.3.33, A2) is the reader's answer about a lap — its type, validity and reason,
#: the span its rows cover and which of the drive's row sources answered it. The values are plain JSON
#: in the same container, under the same stamp rule, so a drive's stored answers cost one open.
VERDICT = 3
#: ...and `IDEAL` (the rig's item 7, v0.3.35) is the **drive's** ideal answer — the digest
#: `analysis.theory.answer_digest` names, the laps it was drawn from, and whether the sum may be
#: quoted — kept beside the verdicts so a Lines page's ideal half can be answered without walking
#: the pool again. It is the one record here that is not a lap's, and it is stored under lap `0`.
IDEAL = 4

#: `magic layout count index_offset index_bytes index_crc flags header_crc` — the docstring's table.
_HEADER = struct.Struct("<4sIIIIIII")
#: `length crc32 kind lap flags key_size key_mtime stamp_bytes` — one record's own header.
_RECORD = struct.Struct("<IIIIIQQI")
#: `kind lap offset length key_size key_mtime crc32 pad` — one index entry.
_INDEX = struct.Struct("<IIIIQQII")
#: `magic index_offset count index_crc32` — the tail, read first: it says where the index is.
_TAIL = struct.Struct("<4sIII")
TAIL_BYTES = _TAIL.size

#: The payload's own fixed header: counts, flags, the three numbers `Facts` keeps, the lap's last row
#: and the line's first point. `u32 u32 u32 u32 | f64 f64 f64 | f64 f64 f64 f64 | i32 i32 i32 i32`
_PAYLOAD = struct.Struct("<IIII3d4d4i")
PAYLOAD_BYTES = _PAYLOAD.size

#: A record's flags: which optional parts it carries, and whether its payload was deflated.
FLAG_LAST = 1
FLAG_EXCURSIONS = 2
FLAG_LINE = 4
FLAG_DEFLATE = 8

#: zlib's level for a record payload. 1, not 6: the store is read far more often than written and the
#: only thing a higher level buys is bytes on the disk, which is not what an HDD's seek cost is about.
#: `pack_facts` stores a payload plain when deflating it does not make it smaller.
DEFLATE_LEVEL = 1


def container_path(directory: str | Path) -> Path:
    """`<store>/<drive>-<hash>/facts.scb` — the one file a drive's records live in."""
    return Path(directory) / f"facts{SUFFIX}"


# ------------------------------------------------------------------------------------------------
# The record payload: matrices, not text
# ------------------------------------------------------------------------------------------------


class LineParts:
    """A record's drawing line as the **integers** the store holds — not as points (v0.3.33).

    `d0_cm` is the first point's distance in centimetres and `x0_cm`/`z0_cm` its position; `steps` is
    the delta-coded `int32` vector (`x, z, x, z, …`, one point every `LINE_STEP_CM`) and `points` the
    count the payload's header states. A point's position is `cumsum(steps) + x0` over 100.0, and its
    distance `d0 + k × 2 m`, in that order — the arithmetic `laps.facts.Line` does when a caller asks
    for points.

    Turning these into `(distance_m, x_m, z_m)` points costs **0.64 ms** on a 25 km lap and into three
    `numpy` arrays **0.07 ms**, so a read hands back the parts and lets the caller pay for what it
    actually uses. That is why `unpack_facts` returns this and not the points: a page that never draws
    a line paid for 12 696 tuples of it on every read.

    It compares by value, including its integers, because a payload dictionary is compared with `==`
    by the store's own tests (`test_writing_one_lap_keeps_the_other_laps_bytes` is the one that found
    this): a `numpy` array inside a tuple would make that comparison raise instead of answer.
    """

    __slots__ = ("d0_cm", "x0_cm", "z0_cm", "steps", "points")

    def __init__(self, d0_cm: int, x0_cm: int, z0_cm: int, steps: np.ndarray, points: int) -> None:
        object.__setattr__(self, "d0_cm", int(d0_cm))
        object.__setattr__(self, "x0_cm", int(x0_cm))
        object.__setattr__(self, "z0_cm", int(z0_cm))
        object.__setattr__(self, "steps", steps)
        object.__setattr__(self, "points", int(points))

    def __setattr__(self, name: str, value: Any) -> None:      # immutable, like the tuple it replaces
        raise AttributeError(f"LineParts is immutable ({name})")

    def __iter__(self):
        """`d0_cm, x0_cm, z0_cm, steps, points` — so `laps.facts.Line.from_parts` can unpack it."""
        return iter((self.d0_cm, self.x0_cm, self.z0_cm, self.steps, self.points))

    def __eq__(self, other: Any) -> bool:
        if isinstance(other, LineParts):
            return ((self.d0_cm, self.x0_cm, self.z0_cm, self.points)
                    == (other.d0_cm, other.x0_cm, other.z0_cm, other.points)
                    and np.array_equal(self.steps, other.steps))
        if isinstance(other, tuple) and len(other) == 5:
            return self == LineParts(*other)
        return NotImplemented

    def __hash__(self) -> int:
        return hash((self.d0_cm, self.x0_cm, self.z0_cm, self.points))

    def __repr__(self) -> str:
        return (f"LineParts({self.d0_cm}, {self.x0_cm}, {self.z0_cm}, "
                f"steps=<{self.steps.size} int32>, points={self.points})")


def pack_facts(record: Mapping[str, Any]) -> tuple[int, bytes]:
    """One `Facts.as_record()` payload as its matrices: `(flags, payload)`, the inverse of
    `unpack_facts`.

    The stored thing is the dictionary `laps.facts.Facts.as_record` writes, so the two stores hold the
    same fields and the migration between them is a re-encoding, not a second measurement — which is
    what lets `tests/test_store_formats.py` compare them field by field.
    """
    marks = record.get("marks") or ()
    excursions = record.get("excursions")
    last = record.get("last")
    # two forms reach here: the text `Facts.as_record()` writes (and the old per-lap store holds), and
    # the `LineParts` `unpack_facts` answers — a record read out of a container and written back is a
    # re-encoding, so both must pack to the same bytes (v0.3.32's test, still the rule)
    line = record.get("line")
    if isinstance(line, LineParts):
        d0, x0, z0 = int(line.d0_cm), int(line.x0_cm), int(line.z0_cm)
        steps, line_points = line.steps, int(line.points)
    else:
        d0, x0, z0, steps = _line_parts(str(line or ""))
        line_points = 0 if not steps.size else steps.size // 2 + 1
    #: the span is the same two numbers in both forms and under two names: `as_record` writes `span`,
    #: `unpack_facts` answers `start_m`/`end_m`. Reading only `span` here wrote every re-encoded record
    #: with a span of 0–0 — the merge and the legacy migration both lost it, and the union check could
    #: not see it because it compared the decoded form with itself (v0.3.35).
    span = record.get("span")
    if span is None:
        span = (record.get("start_m"), record.get("end_m"))
    span0, span1 = (0.0, 0.0) if span is None else span
    count = len(marks)
    pairs = 0 if excursions is None else len(excursions)
    flags = ((FLAG_LAST if last is not None else 0)
             | (FLAG_EXCURSIONS if excursions is not None else 0)
             | (FLAG_LINE if steps.size else 0))
    head = _PAYLOAD.pack(count, pairs, line_points, flags,
                         _number(span0), _number(span1), _number(record.get("declared_m") or 0.0),
                         *(_number(value) for value in
                           (last if last is not None else (None, None, None, None))),
                         d0, x0, z0, 0)
    parts = [head]
    if count:
        parts.append(np.array([[_number(value) for value in row] for row in marks],
                              dtype="<f8").tobytes())
    if pairs:
        parts.append(np.array([[_number(row[0]), _number(row[1])] for row in excursions],
                              dtype="<f8").tobytes())
    if steps.size:
        parts.append(steps.tobytes())
    raw = b"".join(parts)
    packed = zlib.compress(raw, DEFLATE_LEVEL)
    if len(packed) < len(raw):
        return (flags | FLAG_DEFLATE, packed)
    return (flags, raw)


def _number(value: Any) -> float:
    """A stored number, or NaN where the record says nothing — never 0 (§13 D1)."""
    if value is None:
        return float("nan")
    number = float(value)
    if number != number or number == float("inf") or number == float("-inf"):
        return float("nan")
    return number


def _line_parts(encoded: str) -> tuple[int, int, int, np.ndarray]:
    """`encode_line`'s text back to its integers: the first point in centimetres, then the steps."""
    if not encoded:
        return (0, 0, 0, np.empty(0, dtype="<i4"))
    head, _, tail = encoded.partition("|")
    try:
        count = int(head)
    except ValueError:
        return (0, 0, 0, np.empty(0, dtype="<i4"))
    rest = tail.split("|")
    if count <= 0 or len(rest) < 3:
        return (0, 0, 0, np.empty(0, dtype="<i4"))
    d0 = int(float(rest[0]))
    x0, z0 = int(rest[1]), int(rest[2])
    if len(rest) > 3 and rest[3]:
        steps = np.fromiter((int(value) for value in rest[3].split(",")), dtype="<i4")
        if steps.size % 2:
            steps = steps[:steps.size - 1]
    else:
        steps = np.empty(0, dtype="<i4")
    return (d0, x0, z0, steps)


def unpack_facts(payload: bytes, *, flags: int) -> dict[str, Any]:
    """One record's payload as the fields `laps.facts.Facts` is built from — the matrices, not text.

    The line comes back as its **integers**, `LineParts` (`(d0_cm, x0_cm, z0_cm, steps, points)`), and
    **not** as points (v0.3.33). Turning those integers into `(distance_m, x_m, z_m)` tuples cost
    0.635 ms of this function's 1.072 ms on a 25 km lap, and every read paid it whether or not
    anything drew the line; three `numpy` arrays of the same numbers cost 0.069 ms. `laps.facts.Line`
    does that arithmetic when a caller asks for points (`Facts.line`) or arrays
    (`Facts.line_arrays()`), once per lap.

    Everything else is unchanged: `marks` and `excursions` are the same tuples of python numbers the
    text record held, and a `float64` in and out is the identical double.
    """
    raw = zlib.decompress(payload) if (flags & FLAG_DEFLATE) else payload
    if len(raw) < PAYLOAD_BYTES:
        raise ValueError("a record payload is shorter than its own header")
    values = _PAYLOAD.unpack_from(raw, 0)
    count, pairs, line_points = values[0], values[1], values[2]
    span0, span1, declared = values[4], values[5], values[6]
    last_values = values[7:11]
    d0, x0, z0 = values[11], values[12], values[13]
    at = PAYLOAD_BYTES
    marks: tuple[tuple[float | None, ...], ...] = ()
    if count:
        matrix = np.frombuffer(raw, dtype="<f8", count=count * 5, offset=at).reshape(count, 5)
        at += count * 5 * 8
        marks = tuple(tuple(None if value != value else value for value in row)
                      for row in matrix.tolist())
    spans: tuple[tuple[float, float], ...] | None = None
    if pairs:
        block = np.frombuffer(raw, dtype="<f8", count=pairs * 2, offset=at).reshape(pairs, 2)
        at += pairs * 2 * 8
        spans = tuple((row[0], row[1]) for row in block.tolist())
    elif flags & FLAG_EXCURSIONS:
        spans = ()
    line: LineParts | None = None
    if line_points > 0:
        steps = np.frombuffer(raw, dtype="<i4", count=max(0, line_points - 1) * 2, offset=at)
        line = LineParts(int(d0), int(x0), int(z0), steps, int(line_points))
    return {
        "start_m": float(span0),
        "end_m": float(span1),
        "declared_m": float(declared),
        "marks": marks,
        "excursions": spans,
        "line": line,
        "last": (tuple(None if value != value else value for value in last_values)
                 if (flags & FLAG_LAST) else None),
    }


#: `laps.facts.LINE_STEP_M` as an integer number of centimetres: the line is stored in centimetres
#: (`encode_line`), so the distance of point `k` is `d0 + k * 200` cm — exact, and never a float
#: multiply that could round.
LINE_STEP_CM = 200



# ------------------------------------------------------------------------------------------------
# One read at an offset — on every platform this app ships to
# ------------------------------------------------------------------------------------------------

#: `os.pread` is POSIX-only (`Availability: Unix`, CPython's own docs); on Windows it does not exist
#: and this module would fail on the driver's own PC. So reads at an offset go through one function,
#: and the fallback is a seek plus a read under a lock — the file is opened per call by every reader
#: here, so a `seek` cannot race another thread's read of the same descriptor.
_PREAD = getattr(os, "pread", None)
_SEEK_LOCK = threading.Lock()

#: One **writer** at a time in this process. A container holds four kinds of record now — `FACTS`
#: (the recorder, when a lap closes), `SCAN` (`timeloss`, from a page or the sweep), `VERDICT` (a
#: page that read a drive) and `IDEAL` (the sweep, once per drive: its ideal lap's own answer) — and
#: every write is a read-modify-write: `replace`/`replace_many` copy the
#: records they are not replacing and `os.replace` the file into place. Two threads writing two kinds to
#: one drive's container could therefore each lay the file out from a snapshot the other had already
#: moved past, and the loser's record would simply be gone until something rebuilt it (never a wrong
#: answer: every record is keyed on the lap file's fingerprint, and a missing one is work not done).
#: A **child process** is not covered by a thread lock — the background sweep's worker is the one that
#: is not — so that window stays; it costs a rebuild, not an answer.
_WRITE_LOCK = threading.RLock()

#: LOCAL FIX L51 (rig 2026-12-10): **one writer at a time across processes too.** Several processes
#: write one drive's container — the two windows, the warm-up worker and its helpers, the recorder's
#: own worker — and a page of one drive stores verdicts into the containers of the other drives of
#: its car and track. Each write copies the records it is not replacing from a snapshot, so two
#: processes at once lose one of the two writes. Measured: a 6-worker rebuild of 40 drives left one
#: container without 5 lap records and its 6 verdict records that the 1-worker rebuild has. The note
#: above called that window acceptable; with helpers it is not. A small lock file beside the
#: container is created exclusively for the length of one write (milliseconds). A lock whose
#: process is gone, or that is older than `LOCK_STALE_S`, is taken over. A writer that cannot get
#: the lock within `LOCK_WAIT_S` does **not** write — the record is then simply not stored, which is
#: what every caller already handles — rather than write over somebody else's records.
LOCK_WAIT_S = 30.0
LOCK_STALE_S = 30.0


@contextmanager
def _container_lock(path: Path):
    """Hold `<container>.lock` for one write. Yields `True` when held, `False` when it was not got."""
    lock = path.with_name(path.name + ".lock")
    deadline = time.monotonic() + LOCK_WAIT_S
    held = False
    while True:
        try:
            lock.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0))
        except FileExistsError:
            stale = False
            try:
                pid_text, _, when_text = lock.read_text(encoding="ascii").strip().partition(" ")
                from ingest import lifecycle

                gone = lifecycle.pid_is_running(int(pid_text)) is False
                stale = gone or (time.time() - float(when_text or 0.0) > LOCK_STALE_S)
            except (OSError, ValueError):
                # being written or deleted this instant by its holder: look again
                stale = False
            if stale:
                try:
                    lock.unlink()
                except OSError:
                    pass
                continue
            if time.monotonic() >= deadline:
                break
            time.sleep(0.005)
            continue
        except OSError:
            break                              # the folder cannot be written at all
        try:
            os.write(fd, f"{os.getpid()} {time.time():.3f}".encode("ascii"))
        finally:
            os.close(fd)
        held = True
        break
    try:
        yield held
    finally:
        if held:
            for _attempt in range(200):        # Windows: a reader may have it open for a moment
                try:
                    lock.unlink()
                    break
                except FileNotFoundError:
                    break
                except OSError:
                    time.sleep(0.005)


def _read_at(fd: int, count: int, offset: int) -> bytes:
    """`count` bytes at `offset` — `os.pread` where the platform has it, a locked seek otherwise."""
    if _PREAD is not None:
        return _PREAD(fd, count, offset)
    with _SEEK_LOCK:
        os.lseek(fd, offset, os.SEEK_SET)
        return os.read(fd, count)


# ------------------------------------------------------------------------------------------------
# Reading
# ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Entry:
    """What the index says about one record — enough to decide, and to find the payload."""

    kind: int
    lap: int
    offset: int
    length: int
    key: tuple[int, int]
    crc: int


def _index(fd: int, size: int) -> dict[tuple[int, int], Entry] | None:
    """The container's index, or `None` when this file is not one this build can read.

    The tail is read first (16 bytes at the end), then the header, then the index. All three carry a
    crc32, and all three must agree about the index's offset and length: a file damaged anywhere in its
    index is not read at all — a miss and a rebuild, never a wrong answer.
    """
    if size < _HEADER.size + TAIL_BYTES:
        return None
    tail = _read_at(fd, TAIL_BYTES, size - TAIL_BYTES)
    head = _read_at(fd, _HEADER.size, 0)
    if len(tail) != TAIL_BYTES or len(head) != _HEADER.size:
        return None
    tail_magic, index_offset, count, index_crc = _TAIL.unpack(tail)
    magic, layout, header_count, header_offset, header_bytes, header_crc, _flags, head_crc = \
        _HEADER.unpack(head)
    if tail_magic != MAGIC or magic != MAGIC or layout != LAYOUT:
        return None
    if zlib.crc32(head[:28]) != head_crc:
        return None
    if (header_count, header_offset, header_bytes) != (count, index_offset, count * _INDEX.size):
        return None
    if index_offset + header_bytes > size - TAIL_BYTES:
        return None
    entries: dict[tuple[int, int], Entry] = {}
    if not count:
        return entries
    blob = _read_at(fd, header_bytes, index_offset)
    if len(blob) != header_bytes or zlib.crc32(blob) != index_crc:
        return None
    for at in range(0, len(blob), _INDEX.size):
        kind, lap, offset, length, key_size, key_mtime, crc, _pad = _INDEX.unpack_from(blob, at)
        entries[(kind, lap)] = Entry(kind=kind, lap=lap, offset=offset, length=length,
                                     key=(int(key_size), int(key_mtime)), crc=crc)
    return entries


def _record_at(fd: int, entry: Entry) -> tuple[int, str, bytes] | None:
    """`(flags, stamp, payload)` for one index entry, or `None` when the record is torn or not this one."""
    header = _read_at(fd, _RECORD.size, entry.offset)
    if len(header) != _RECORD.size:
        return None
    length, crc, kind, lap, flags, key_size, key_mtime, stamp_bytes = _RECORD.unpack(header)
    if (kind, lap, length) != (entry.kind, entry.lap, entry.length):
        return None
    if (int(key_size), int(key_mtime)) != entry.key:
        return None
    body = _read_at(fd, stamp_bytes + length, entry.offset + _RECORD.size)
    if len(body) != stamp_bytes + length:
        return None
    payload = body[stamp_bytes:]
    if zlib.crc32(payload) != crc:
        return None
    return (flags, body[:stamp_bytes].decode("utf-8", "replace"), payload)


def _decode(kind: int, flags: int, payload: bytes) -> dict[str, Any] | None:
    try:
        if kind == FACTS:
            return unpack_facts(payload, flags=flags)
        return json.loads(payload.decode("utf-8"))
    except (ValueError, KeyError, TypeError, IndexError, UnicodeDecodeError):
        return None


def load(path: str | Path, *, kind: int = FACTS, lap: int,
         key: tuple[int, int] | None = None) -> tuple[str, dict[str, Any]] | None:
    """One record from one container, or `None` when it is not there, not this lap's, or damaged.

    `key` is the lap file's own fingerprint (`laps.facts.fingerprint`): a record of a lap that has been
    rewritten since is not this lap's record. The caller compares the returned stamp — the version
    question is `laps.facts`'s and not this file's.
    """
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except OSError:
        return None
    try:
        try:
            size = os.fstat(fd).st_size
        except OSError:
            return None
        entries = _index(fd, size)
        if not entries:
            return None
        entry = entries.get((int(kind), int(lap)))
        if entry is None or (key is not None and entry.key != (int(key[0]), int(key[1]))):
            return None
        got = _record_at(fd, entry)
        if got is None:
            return None
        flags, stamp, payload = got
        record = _decode(entry.kind, flags, payload)
        return None if record is None else (stamp, record)
    finally:
        os.close(fd)


def load_all(path: str | Path, *, kind: int = FACTS,
             keys: Mapping[int, tuple[int, int]] | None = None
             ) -> dict[int, tuple[str, dict[str, Any]]]:
    """Every record of one kind in one container, in **one** sequential read of the file.

    This is the read a rebuild makes: the whole of a drive's stored answers in one open and one pass
    over the bytes, which is the case the 1 082 small files were worst at. A torn record is left out
    (it is built again), never guessed at; a container this build cannot read answers nothing.

    The key each record is stored under is **dropped** here, because a reader checks it itself when it
    knows the lap's fingerprint (`load`). A writer must not drop it: `load_all_keys`.
    """
    return {lap: (stamp, record)
            for lap, (stamp, _key, record) in _load_all(path, kind=kind, keys=keys).items()}


def load_all_keys(path: str | Path, *, kind: int = FACTS,
                  keys: Mapping[int, tuple[int, int]] | None = None
                  ) -> dict[int, tuple[str, tuple[int, int], dict[str, Any]]]:
    """`load_all`, keeping **the key each record is stored under** — the read a *writer* makes.

    A facts or a scan record's key is the lap file's `(size, mtime_ns)`, and it lives in the record's
    header and index entry, not in the payload (`pack_facts` drops the `fingerprint` field both stores
    carry). So a record read through `load_all` and written back without its key is a record **no
    reader can match to its lap**: the page never sees it, rebuilds the lap, and the merge has added a
    copy that answers nothing. That is the defect this function exists to make impossible
    (`laps.facts.merge_drive` wrote its donors' records that way until v0.3.35's fifth test;
    `laps.facts.migrate` did the same to a container's other laps whenever it moved a legacy file).
    """
    return _load_all(path, kind=kind, keys=keys)


def _load_all(path: str | Path, *, kind: int = FACTS,
              keys: Mapping[int, tuple[int, int]] | None = None
              ) -> dict[int, tuple[str, tuple[int, int], dict[str, Any]]]:
    """One pass over one container: `{lap: (stamp, key, record)}` — the body of both reads above."""
    out: dict[int, tuple[str, tuple[int, int], dict[str, Any]]] = {}
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except OSError:
        return out
    try:
        size = os.fstat(fd).st_size
        whole = _read_at(fd, size, 0) if size else b""
    finally:
        os.close(fd)
    if len(whole) < _HEADER.size + TAIL_BYTES:
        return out
    tail_magic, index_offset, count, index_crc = _TAIL.unpack_from(whole, len(whole) - TAIL_BYTES)
    if tail_magic != MAGIC:
        return out
    end = index_offset + count * _INDEX.size
    if end > len(whole) - TAIL_BYTES or zlib.crc32(whole[index_offset:end]) != index_crc:
        return out
    for at in range(index_offset, end, _INDEX.size):
        entry_kind, lap, offset, length, key_size, key_mtime, crc, _pad = _INDEX.unpack_from(whole, at)
        if entry_kind != kind:
            continue
        if keys is not None and keys.get(lap) != (int(key_size), int(key_mtime)):
            continue
        header = whole[offset:offset + _RECORD.size]
        if len(header) != _RECORD.size:
            continue
        _length, _crc, kind_at, lap_at, flags, _ks, _km, stamp_bytes = _RECORD.unpack(header)
        if (kind_at, lap_at) != (entry_kind, lap):
            continue
        body_at = offset + _RECORD.size
        payload = whole[body_at + stamp_bytes:body_at + stamp_bytes + length]
        if len(payload) != length or zlib.crc32(payload) != _crc:
            continue
        record = _decode(kind, flags, payload)
        if record is not None:
            out[lap] = (whole[body_at:body_at + stamp_bytes].decode("utf-8", "replace"),
                        (int(key_size), int(key_mtime)), record)
    return out


# ------------------------------------------------------------------------------------------------
# Writing
# ------------------------------------------------------------------------------------------------


def write(path: str | Path, records: Iterable[tuple[int, int, str, Any]]) -> bool:
    """Write a whole container from `(kind, lap, stamp, record)` — atomically, and never fatally.

    A facts record is the dictionary `Facts.as_record` writes; a scan is a dictionary of its own
    numbers. The lap file's own fingerprint is the record's `fingerprint` field, which both stores
    already carry, so one rule reads both. The whole file is built in memory and `os.replace`d into
    place: a reader opens one complete container or none.

    A record moved out of another container says its **key** as a fifth item,
    `(kind, lap, stamp, record, key)`: the fingerprint is not in the payload any more once the record
    has been packed (`pack_facts`), so a writer that decoded it must hand the key back explicitly or
    the record arrives unreadable (`load_all_keys`, `laps.facts.merge_drive`).
    """
    prepared: list[tuple[int, int, int, tuple[int, int], bytes, bytes]] = []
    try:
        for item in records:
            kind, lap, stamp, record = item[0], item[1], item[2], item[3]
            key = _key_of(record) if len(item) < 5 else _given_key(item[4])
            if kind == FACTS:
                if not isinstance(record, Mapping):
                    return False
                flags, payload = pack_facts(record)
            else:
                flags = 0
                payload = record if isinstance(record, bytes) else json.dumps(
                    record, ensure_ascii=False, allow_nan=False).encode("utf-8")
            prepared.append((int(kind), int(lap), flags, key, str(stamp).encode("utf-8"), payload))
    except (TypeError, ValueError, struct.error):
        return False
    with _WRITE_LOCK, _container_lock(Path(path)) as held:       # LOCAL FIX L51
        return _emit(path, prepared) if held else False


def replace(path: str | Path, kind: int, lap: int, stamp: str, record: Mapping[str, Any]) -> bool:
    """Put one record into a container, **copying the others' bytes** rather than decoding them.

    The one-record form of `replace_many`; see there for why the others are copied.
    """
    return replace_many(path, [(kind, lap, stamp, record)])


def replace_many(path: str | Path, records: Iterable[tuple[int, int, str, Mapping[str, Any]]]
                 ) -> bool:
    """Put several records into a container at once, **copying the others' bytes** as they stand.

    A drive's stored answers are kinds of record in one file (`FACTS` for the measured matrices,
    `SCAN` for the four numbers a page asks before it parses anything, `VERDICT` for the reader's answer
    about each lap, `IDEAL` for the drive's ideal lap), and one History fills the third kind for every
    lap of a drive. Writing them one at a
    time would rewrite the whole container once per lap
    (`replace`), which for a 28-lap drive is 28 copies of a quarter of a megabyte; this writes the
    file once, and the records it is not replacing keep the bytes, crcs and stamps they already had.

    This is the write a lap closing makes (`ingest.recorder.write_laps_from_rows`) and the write a redo
    makes for one lap. Decoding the drive's other six laps to re-encode them would cost more than the
    write itself, so the other records are `pread` as they stand and written back verbatim into the new
    file: their bytes, their crcs and their stamps are the ones already stored, and only the index's
    offsets move. The whole file is still built once and `os.replace`d, so the property the docstring
    promises — a reader opens a complete container or none — is unchanged.

    One writer at a time in this process (`_WRITE_LOCK`): the copy-and-replace is a read-modify-write,
    and the recorder, `timeloss` and a page each write a different kind into this one file.

    A record may say its key as a fifth item, as `write` does and for the same reason: a record read
    out of a container and written back must keep the key it was stored under, or no reader matches it
    to its lap.
    """
    with _WRITE_LOCK, _container_lock(Path(path)) as held:       # LOCAL FIX L51
        return _replace_many(path, records) if held else False


def _replace_many(path: str | Path, records: Iterable[tuple[int, int, str, Mapping[str, Any]]]
                  ) -> bool:
    """`replace_many`'s body, with the process' write lock already held."""
    path = Path(path)
    records = list(records)                    # read twice: the keys wanted, then the records to write
    wanted = [(int(item[0]), int(item[1])) for item in records]
    prepared: list[tuple[int, int, int, tuple[int, int], bytes, bytes]] = []
    fd = -1
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except OSError:
        fd = -1
    if fd >= 0:
        try:
            size = os.fstat(fd).st_size
            entries = _index(fd, size)
            for entry in (entries or {}).values():
                if (entry.kind, entry.lap) in wanted:
                    continue
                header = _read_at(fd, _RECORD.size, entry.offset)
                if len(header) != _RECORD.size:
                    continue
                length, _crc, kind_at, lap_at, flags, key_size, key_mtime, stamp_bytes = \
                    _RECORD.unpack(header)
                if (kind_at, lap_at) != (entry.kind, entry.lap):
                    continue
                body = _read_at(fd, stamp_bytes + length, entry.offset + _RECORD.size)
                if len(body) != stamp_bytes + length:
                    continue
                prepared.append((entry.kind, entry.lap, flags, (int(key_size), int(key_mtime)),
                                 body[:stamp_bytes], body[stamp_bytes:]))
        finally:
            os.close(fd)
    for item in records:
        kind, lap, stamp, record = item[0], item[1], item[2], item[3]
        key = _key_of(record) if len(item) < 5 else _given_key(item[4])
        if kind == FACTS:
            flags, payload = pack_facts(record)
        else:
            flags = 0
            payload = json.dumps(record, ensure_ascii=False, allow_nan=False).encode("utf-8")
        prepared.append((int(kind), int(lap), flags, key, str(stamp).encode("utf-8"),
                         payload))
    return _emit(path, prepared)


def _emit(path: str | Path, prepared: Iterable[tuple[int, int, int, tuple[int, int], bytes, bytes]]
          ) -> bool:
    """Lay a container out from records that are already in their stored form, and replace it."""
    path = Path(path)
    body = bytearray()
    entries = bytearray()
    count = 0
    try:
        for kind, lap, flags, key, stamp_bytes, payload in prepared:
            offset = _HEADER.size + len(body)
            crc = zlib.crc32(payload)
            body += _RECORD.pack(len(payload), crc, int(kind), int(lap), flags,
                                 int(key[0]), int(key[1]), len(stamp_bytes))
            body += stamp_bytes
            body += payload
            entries += _INDEX.pack(int(kind), int(lap), offset, len(payload),
                                   int(key[0]), int(key[1]), crc, 0)
            count += 1
    except (TypeError, ValueError, struct.error):
        return False
    index_offset = _HEADER.size + len(body)
    index_crc = zlib.crc32(bytes(entries))
    head = _HEADER.pack(MAGIC, LAYOUT, count, index_offset, len(entries), index_crc, 0, 0)
    head = head[:28] + struct.pack("<I", zlib.crc32(head[:28]))
    tail = _TAIL.pack(MAGIC, index_offset, count, index_crc)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(temporary, "wb") as handle:
            handle.write(head + bytes(body) + bytes(entries) + tail)
        os.replace(temporary, path)
    except OSError:
        try:
            temporary.unlink()
        except OSError:
            pass
        return False
    return True


def forget(path: str | Path, *, kind: int | None = None, lap: int | None = None) -> int:
    """Drop one record — or the whole file when `lap` is `None` — and count what went.

    A record's bytes are dropped by copying the **others** and emitting a fresh container, so a delete
    never decodes a record it is not deleting and never leaves a container half-written. Deleting a
    lap leaves no copy of its facts behind: the same rule `laps.facts.prune` has always had.
    """
    path = Path(path)
    if lap is None or kind is None:
        if not path.is_file():
            return 0                           # nothing to drop, and no folder made for a lock
        with _WRITE_LOCK, _container_lock(path) as held:         # LOCAL FIX L51
            if not held:
                return 0
            try:
                path.unlink()
            except OSError:
                return 0
            return 1
    return keep_only(path, kind=kind, keep=[number for number in _laps_of(path, kind)
                                            if number != int(lap)])


def keep_only(path: str | Path, *, kind: int, keep: Iterable[int]) -> int:
    """Rewrite a container with only the records of `keep` (one kind), and say how many went."""
    path = Path(path)
    wanted = {int(number) for number in keep}
    if not path.is_file():
        return 0                               # nothing to rewrite, and no lock file left behind
    with _WRITE_LOCK, _container_lock(path) as held:             # LOCAL FIX L51
        if not held:
            return 0
        live = _laps_of(path, kind)
        dropped = len([number for number in live if number not in wanted])
        if not dropped:
            return 0
        kept = _raw_records(path, kind=kind, keep=wanted)
        if not kept:
            try:
                path.unlink()
            except OSError:
                pass
            return dropped
        return dropped if _emit(path, kept) else 0


def _laps_of(path: Path, kind: int) -> list[int]:
    """The laps of one kind a container holds, from its index — no record is read."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except OSError:
        return []
    try:
        entries = _index(fd, os.fstat(fd).st_size)
    finally:
        os.close(fd)
    return [entry.lap for entry in (entries or {}).values() if entry.kind == kind]


def _raw_records(path: Path, *, kind: int | None = None, keep: set[int] | None = None):
    """Every stored record as its bytes, ready to be emitted again unchanged."""
    out: list[tuple[int, int, int, tuple[int, int], bytes, bytes]] = []
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except OSError:
        return out
    try:
        entries = _index(fd, os.fstat(fd).st_size)
        for entry in (entries or {}).values():
            if kind is not None and entry.kind != kind:
                continue
            if keep is not None and entry.lap not in keep:
                continue
            header = _read_at(fd, _RECORD.size, entry.offset)
            if len(header) != _RECORD.size:
                continue
            length, _crc, kind_at, lap_at, flags, key_size, key_mtime, stamp_bytes = \
                _RECORD.unpack(header)
            if (kind_at, lap_at) != (entry.kind, entry.lap):
                continue
            body = _read_at(fd, stamp_bytes + length, entry.offset + _RECORD.size)
            if len(body) != stamp_bytes + length:
                continue
            out.append((entry.kind, entry.lap, flags, (int(key_size), int(key_mtime)),
                        body[:stamp_bytes], body[stamp_bytes:]))
    finally:
        os.close(fd)
    return out


def _key_of(record: Any) -> tuple[int, int]:
    """The record's own lap fingerprint, which both stores already carry under `fingerprint`."""
    key = record.get("fingerprint") if isinstance(record, Mapping) else None
    if isinstance(key, (list, tuple)) and len(key) == 2:
        try:
            return (int(key[0]), int(key[1]))
        except (TypeError, ValueError):
            return (0, 0)
    return (0, 0)


def _given_key(key: Any) -> tuple[int, int]:
    """A key a writer states as the record's fifth item — the one it was stored under."""
    return (int(key[0]), int(key[1]))


def stamp_text(version: Any, code: Any) -> str:
    """A record's stamp: the version and the fingerprint, as one short text.

    `laps.facts` decides what goes in it (that module owns the rule); this is the one place both stores spell
    it, so a record migrated from JSON to the container carries the same stamp and the same acceptance
    test applies to both.
    """
    return json.dumps([version, code], separators=(",", ":"), sort_keys=True)
