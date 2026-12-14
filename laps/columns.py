"""One binary column file per lap: the lap file read without parsing twelve megabytes of text.

The design is the speed analysis of 2026-12-03, §3 A and §3 F:
*the CSV stays the record, unchangeable; a binary column file sits next to it, is written when the
lap file is written, and is read by every hot reader.* Measured on the rig: one Nordschleife lap is
11.9 MB of text and 20 545 rows, 982 ms to parse as text, 28 ms as a binary column file with all
columns and 2 ms with the nine the drivable check needs.

The file
--------
`laps/lap_005.csv` gets `laps/lap_005.colz` beside it — not a `lap_*.csv`, so nothing that lists lap
files sees it, and a different suffix so an exported CSV never grows one. One JSON header (the column
names in the record's own order, each column's storage kind and byte range, the row count, and the
**fingerprint of the CSV it was made from**) and then one zlib stream per column, so a reader that
wants nine columns inflates nine, not seventy-five.

The fingerprint is `core.session._folder_key`'s rule — the lap file's `st_size` and `st_mtime_ns` —
so a lap that is rewritten (a `recover`, an import, a delete and a re-record of the same number)
invalidates its store by itself: no count to guess and nothing to remember to clear. A store that
does not match its CSV, or has a header this build does not understand, is rebuilt once from the CSV
and replaced atomically; a store that cannot be built at all leaves the text reader exactly as it
was (a store is an acceleration, never the only way to read a lap).

What is stored per channel — and why it is stored *exactly*
-----------------------------------------------------------
Every number in a lap file is written with six decimals (`core.csvio.format_value`), so **every float
column is stored as its integer number of millionths**: `int32` where the whole column fits in it,
`int64` where it does not (`lap_dist_m` at 25 389.123456 m needs 2.5e10 millionths), and `float64`
for the rare column that is not on that grid at all. Reading one back is one correctly-rounded
division by 1 000 000 — `n / 1e6` gives *bit for bit* the `float` the text reader parses out of the
same six decimals — so a value the app reads through the store is the value it read through the CSV,
not an approximation of it.

| column(s) | stored as | promise | measured on the real laps |
| --- | --- | --- | --- |
| every float channel (`t_s`, `lap_dist_m`, `x_m`, `speed_kmh`, `lat_g`, …) | millionths, int32 or int64 | **exact** | every cell of every lap identical |
| `gear`, `seq`, `seq_delta`, `paused_frames`, `game_state`, `terrain_*`, `tyre_compound_code_*`, `abs_setting`, `tc_setting` | int32 | **exact** | identical |
| `lap_valid` | uint8 flag (0/1, 255 = empty) | **exact** | identical |
| a float column with a cell off the six-decimal grid (`-0.000000`, more than six decimals, an exponent) | float64 | **exact** | `steering` on lap_005 of 16:03-2, for two `-0.000000` cells |

**The design's float32 was built, measured and rejected.** §3 A proposes float32 "because that is
what the game sends", and as a statement about the game it is right: 99.99 % of the cells of a
float32 column come back bit-identical and the worst change on lap_005 is 5e-7. But the CSV prints
six decimals of that float and a page prints them again: Graphs prints g-forces to four of them, so
`float32(six decimals)` moves `lat_g` from `-2.0535` to `-2.0536` on 1 284 cells of the 19:01 drive
— one page, compared byte for byte — and the 16:04 drive's Graphs page grew by 6.6 kB of such
digits. So the store holds the CSV's own numbers and **no page's answer moves at all**. Exact
millionths are also *smaller* than float32 on this data: 2.11 MB against 2.00 MB for float32, of
11.92 MB of text, because a decimal grid compresses as well as a binary one and only four columns
overflow int32.

Empty cells stay empty: a float column carries NaN (in millionths, the `int32`/`int64` minimum), an
integer column `int32`'s minimum, the flag 255, and every reader here turns those back into `None` —
never into 0 (§13 D1).

One reader
----------
`load(path, names=...)` is the only way in. `core.csvio.read_csv` hands lap files to `rows_for`;
`analysis.mistakes.load_lap` and `analysis.timeloss` take the columns themselves; every module that
used to parse the text with its own parser now reads the same arrays.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import struct
import threading
import zlib
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from core import state
from core.contract import EVIDENCE_COLUMNS, INTEGER_CHANNELS

#: The four bytes at the start of a store, and the version of the layout after them.
MAGIC = b"SCC1"
STORE_VERSION = 1
STORE_SUFFIX = ".colz"

#: zlib's own default. Measured on one Nordschleife lap: 60 ms to compress 6.2 MB of columns to
#: 2.1 MB, which is once per lap, on the writer thread, after the CSV is already on disk.
ZLIB_LEVEL = 6

#: The columns stored as integers: `core.csvio`'s integer rule, plus the lap counter itself.
INTEGER_COLUMNS: frozenset[str] = frozenset(INTEGER_CHANNELS) | frozenset(EVIDENCE_COLUMNS) | {"lap"}
#: The one column stored as a flag.
FLAG_COLUMNS: frozenset[str] = frozenset({"lap_valid"})

#: The empty-cell sentinels: values no channel can carry. A lap counter is never -2 147 483 648, a
#: validity flag is never 255, and a float column never holds NaN — the writer turns NaN into an
#: empty cell (`core.csvio.format_value`).
INT32_EMPTY = int(np.iinfo(np.int32).min)
INT64_EMPTY = int(np.iinfo(np.int64).min)
FLAG_EMPTY = 255

#: Storage kinds, and the numpy dtype each one is held in. The header names the *kind*, not just a
#: dtype, because `int32` alone cannot say whether it holds a lap counter or millionths of a metre.
KIND_DTYPES: dict[str, str] = {
    "int": "<i4",        # an integer column, as `core.csvio.parse_value` reads it
    "flag": "u1",        # lap_valid: 0 or 1, 255 empty
    "m32": "<i4",        # millionths of the column's unit, int32
    "m64": "<i8",        # ... when the column does not fit in int32
    "f8": "<f8",         # float64, for a column that is not on the six-decimal grid
}
KIND_EMPTY: dict[str, int] = {"int": INT32_EMPTY, "flag": FLAG_EMPTY,
                              "m32": INT32_EMPTY, "m64": INT64_EMPTY}

_MILLION = 1000000.0
_LAP_NAME = re.compile(r"^lap_\d+\.csv$")
_CHUNK_ROWS = 4096
_LOCK = threading.Lock()


class StoreError(Exception):
    """A store that cannot be read or cannot be written. Callers fall back to the CSV."""


# ------------------------------------------------------------------------------------------------
# what a column is stored as
# ------------------------------------------------------------------------------------------------

def integer_kind(column: str) -> str | None:
    """`flag`, `int`, or None for a column that holds numbers with decimals."""
    if column in FLAG_COLUMNS:
        return "flag"
    if column in INTEGER_COLUMNS:
        return "int"
    return None


def is_lap_file(path: str | Path) -> bool:
    """Is this a lap file: `<folder>/laps/lap_NNN.csv` (text + store) or `lap_NNN.colz` (a record)?

    The check is on the name and the folder and touches no disk, because it runs on the way into
    every `read_csv` call. It is also deliberately narrow: an exported CSV or `raw.csv.gz` never
    gets a store beside it. `.colz` is the recording itself since G55 — a lap this build recorded,
    or a drive `ingest.convert` converted — so a reader that is handed one must treat it as the lap.
    """
    path = Path(path)
    if path.parent.name != "laps":
        return False
    if path.suffix.lower() == ".csv":
        return bool(_LAP_NAME.match(path.name))
    return path.suffix == STORE_SUFFIX and bool(_LAP_NAME.match(f"{path.stem}.csv"))


def store_path(path: str | Path) -> Path:
    """`laps/lap_005.csv` → `laps/lap_005.colz` (a record's own path is the record).

    **A test run keeps every store it builds in its own folder** (v0.3.31). A drive recorded
    before G55 is text plus a store beside it, and `load` *builds* that store on the first read; the
    build is written to a temporary name in the same folder and `os.replace`d onto the store, so the
    **folder's** change time moves. The rig's pytest run moved five old drive folders' change time to
    03:53 on 2026-12-07 *"though no file inside them changed"* — a store rebuilt with the bytes it
    already had is exactly that: no file a human reads changed, and the folder says otherwise. Ten
    tests here rebuilt four such stores each in `.scratch/rig/2026-11-29_1134_…/laps/` (measured
    with an audit hook), and not one of them named a store: they read an ideal or a page of a real
    drive.

    So, plainly: with `core.state.STATE_ROOT_SETTING` set — and `tests/conftest.py` sets it for the
    whole session — a store built from the **text** of a lap goes to
    `<that root>/.cache/lap-store/<drive>-<hash>/lap_NNN.colz`, keyed per drive so two drives'
    `lap_001` never meet. Every text lap, not only one inside the app folder: in development `TMPDIR` *is* inside
    the app folder (the specification's own rule), on the rig it is not, and one rule that answers the same on
    both machines is worth more than a shorter path. A test that copies a drive into its own folder
    and asks `store_path` gets the same answer the reader uses, which is what its assertions are
    about.

    A **record**'s own path is the record, and is never redirected: `lap_NNN.colz` *is* the lap since
    G55, `is_record` tells the two apart by the file's own header, and moving it would hide the
    drive from every reader. Without the setting (the app, the driver) this is `with_suffix` and
    nothing else, so a drive keeps exactly the files the recorder wrote.
    """
    path = Path(path)
    target = path.with_suffix(STORE_SUFFIX)
    named = os.environ.get(state.STATE_ROOT_SETTING, "").strip()
    if not named or path.suffix.lower() != ".csv":
        return target
    folder = path.parent.parent                     # `<drive>/laps/lap_NNN.csv` → `<drive>`
    key = f"{folder.name}-{hashlib.sha1(str(folder).encode('utf-8')).hexdigest()[:10]}"
    return Path(named) / ".cache" / "lap-store" / key / target.name


def source_key(path: str | Path) -> tuple[int, int]:
    """The CSV's fingerprint: `core.session._folder_key`'s own rule, `(st_size, st_mtime_ns)`."""
    stat = Path(path).stat()
    return (int(stat.st_size), int(stat.st_mtime_ns))


# ------------------------------------------------------------------------------------------------
# reading the CSV's text into columns (the one build path, used at save time and on first read)
# ------------------------------------------------------------------------------------------------

def _float_cells(texts: Sequence[str]) -> np.ndarray:
    """`float(text)` per cell — the conversion `core.csvio.parse_value` makes — as float64.

    Written out per cell on purpose: `float()` is the function the text reader uses, so a column
    measured here is the column the reader would have given, down to the last bit.
    """
    nan = float("nan")
    values: list[float] = []
    append = values.append
    for text in texts:
        if text:
            try:
                append(float(text))
            except ValueError:            # what `parse_value` answers None for
                append(nan)
        else:
            append(nan)
    return np.array(values, dtype=np.float64)


def _integer_cells(texts: Sequence[str], *, flag: bool = False) -> np.ndarray:
    """`int(float(text))` per cell, as `core.csvio.parse_value` reads an integer column."""
    empty = FLAG_EMPTY if flag else INT32_EMPTY
    values: list[int] = []
    append = values.append
    for text in texts:
        if text:
            try:
                append(int(float(text)))
            except ValueError:            # a cell that is not a number is empty, never 0
                append(empty)
        else:
            append(empty)
    return np.array(values, dtype=KIND_DTYPES["flag" if flag else "int"])


def _millionths(values: np.ndarray) -> tuple[str, np.ndarray] | None:
    """The column as integer millionths, or None when some cell is not exactly on that grid.

    The CSV writes six decimals and nothing else (`format_value`), so `value * 1e6` is an integer for
    every cell the app itself wrote — and `n / 1e6` reads that number back bit for bit. The check is
    the point: a value that is *not* on the grid (a hand-edited file, a column an older build wrote
    with another precision, a `-0.000000`) is refused here and the column is stored as float64
    instead. Nothing is ever rounded to fit the format.
    """
    if not values.size:
        return "m32", np.empty(0, dtype=KIND_DTYPES["m32"])
    finite = np.isfinite(values)
    micro = np.zeros(values.shape, dtype=np.int64)
    used = values[finite]
    if used.size:
        scaled = used * 1e6
        if not bool(np.all(np.abs(scaled) < 2.0 ** 53)):
            return None
        rounded = np.rint(scaled)
        if not bool(np.all(rounded / _MILLION == used)):
            return None                    # off the six-decimal grid
        if bool(np.any(np.signbit(used) & (rounded == 0.0))):
            return None                    # `-0.000000` is a number millionths cannot hold
        micro[finite] = rounded.astype(np.int64)
    empty = ~finite
    fits = (not used.size) or (bool(np.all(micro[finite] > INT32_EMPTY))
                               and bool(np.all(micro[finite] < 2 ** 31 - 1)))
    if fits:
        out = micro.astype(np.int32)
        if empty.any():
            out[empty] = INT32_EMPTY
        return "m32", out
    if empty.any():
        micro[empty] = INT64_EMPTY
    return "m64", micro


def _chunk_values(columns: Sequence[str], kinds: Sequence[str | None],
                  records: Sequence[Sequence[str]]) -> dict[str, np.ndarray]:
    """One chunk of CSV records as one array per column, before any storage kind is decided.

    A float channel is float64 here and an integer channel int32, so a column's kind can be decided
    from the *whole* column afterwards: a chunk cannot decide it alone, and a column that is on the
    six-decimal grid in one chunk and off it in another must not become half of each.
    """
    out: dict[str, np.ndarray] = {}
    for index, name in enumerate(columns):
        texts = [record[index] if index < len(record) else "" for record in records]
        kind = kinds[index]
        out[name] = _integer_cells(texts, flag=kind == "flag") if kind else _float_cells(texts)
    return out


def arrays_from_csv(path: str | Path) -> tuple[list[str], dict[str, tuple[str, np.ndarray]]]:
    """`(columns, {column: (kind, array)})` for one lap file, read as `core.csvio.read_csv` reads it.

    The file is read once and converted a chunk of rows at a time, so a 12 MB lap does not become
    12 MB of row dicts and 100 MB of line strings on the way (design §5: the recorder must stay
    small). The columns come back in the file's own order, which is the order a lap file's header
    lists them in — not `LAP_COLUMNS`, because an older file may stop short of the evidence columns.
    """
    path = Path(path)
    parts: dict[str, list[np.ndarray]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        try:
            columns = next(reader)
        except StopIteration:
            return [], {}
        kinds = [integer_kind(name) for name in columns]
        for name in columns:
            parts[name] = []
        chunk: list[Sequence[str]] = []
        for record in reader:
            if not record:
                continue
            chunk.append(record)
            if len(chunk) >= _CHUNK_ROWS:
                for name, array in _chunk_values(columns, kinds, chunk).items():
                    parts[name].append(array)
                chunk = []
        if chunk:
            for name, array in _chunk_values(columns, kinds, chunk).items():
                parts[name].append(array)
    out: dict[str, tuple[str, np.ndarray]] = {}
    for index, name in enumerate(columns):
        pieces = parts[name]
        dtype = "<f8" if kinds[index] is None else KIND_DTYPES[kinds[index] or "int"]
        array = (np.concatenate(pieces) if pieces else np.empty(0, dtype=dtype))
        if kinds[index] is None:
            exact = _millionths(array)
            out[name] = exact if exact is not None else ("f8", array)
        else:
            out[name] = (_widen_kind(array, kinds[index] or "int"), array)
    return columns, out


def _widen_kind(array: np.ndarray, kind: str) -> str:
    """A `flag` column whose values are not 0/1 is an integer; a `m32` that overflowed is `m64`.

    Both can only happen in a file whose rows disagree about what a channel is — a lap whose
    `lap_valid` carries another value, or a distance beyond 2 147 m in millionths. The column is
    promoted, never truncated, so no value is ever lost to make the format fit.
    """
    if kind == "flag":
        values = array[array != FLAG_EMPTY]
        if values.size and (int(values.min()) < 0 or int(values.max()) > 1):
            return "int"
        return "flag"
    return kind


# ------------------------------------------------------------------------------------------------
# the file on disk
# ------------------------------------------------------------------------------------------------

def _header_bytes(header: Mapping[str, Any]) -> bytes:
    payload = json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return MAGIC + struct.pack("<I", len(payload)) + payload


def _encode(columns: Sequence[str], arrays: Mapping[str, tuple[str, np.ndarray]],
            key: tuple[int, int]) -> bytes:
    """The whole store as bytes: header, then one zlib stream per column."""
    entries: list[dict[str, Any]] = []
    body = bytearray()
    rows = 0
    for name in columns:
        kind, array = arrays[name]
        array = np.ascontiguousarray(array)
        if kind in KIND_EMPTY:
            has_empty = bool((array == KIND_EMPTY[kind]).any())
        else:
            has_empty = bool(np.isnan(array).any())
        blob = zlib.compress(array.tobytes(), ZLIB_LEVEL)
        entries.append({"name": name, "kind": kind, "dtype": str(array.dtype),
                        "empty": has_empty, "offset": len(body), "length": len(blob)})
        body += blob
        rows = max(rows, int(array.size))
    header = {
        "version": STORE_VERSION,
        "source": {"size": int(key[0]), "mtime_ns": int(key[1])},
        "rows": rows,
        "columns": entries,
    }
    return _header_bytes(header) + bytes(body)


def _decode(data: bytes, names: Sequence[str] | None) -> tuple[dict[str, Any], dict[str, np.ndarray]]:
    """`(header, arrays)` from a store's bytes, inflating only `names` (all of them when None)."""
    if len(data) < len(MAGIC) + 4 or data[:len(MAGIC)] != MAGIC:
        raise StoreError("this is not a lap column store")
    (length,) = struct.unpack("<I", data[len(MAGIC):len(MAGIC) + 4])
    start = len(MAGIC) + 4
    try:
        header = json.loads(data[start:start + length].decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise StoreError(f"the store's header cannot be read ({exc})") from exc
    if int(header.get("version") or 0) != STORE_VERSION:
        raise StoreError(f"the store is version {header.get('version')!r}, this build reads "
                         f"version {STORE_VERSION}")
    entries = header.get("columns")
    if not isinstance(entries, list) or not isinstance(header.get("rows"), int):
        raise StoreError("the store's header has no column table")
    body = memoryview(data)[start + length:]
    wanted = set(names) if names is not None else None
    arrays: dict[str, np.ndarray] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise StoreError("the store's column table is not a list of columns")
        name = str(entry.get("name"))
        if wanted is not None and name not in wanted:
            continue
        kind = str(entry.get("kind"))
        if kind not in KIND_DTYPES:
            raise StoreError(f"the store's {name} column has an unknown kind {kind!r}")
        dtype = np.dtype(str(entry.get("dtype") or KIND_DTYPES[kind]))
        offset, size = int(entry["offset"]), int(entry["length"])
        if offset < 0 or size < 0 or offset + size > len(body):
            raise StoreError(f"the store's {name} column is outside the file")
        try:
            raw = zlib.decompress(body[offset:offset + size])
        except zlib.error as exc:
            raise StoreError(f"the store's {name} column cannot be inflated ({exc})") from exc
        array = np.frombuffer(raw, dtype=dtype)
        if array.size != int(header["rows"]):
            raise StoreError(f"the store's {name} column holds {array.size} values, the header "
                             f"says {header['rows']} rows")
        array.flags.writeable = False          # a cached column is never a caller's scratch space
        arrays[name] = array
    return header, arrays


@dataclass
class Store:
    """One lap's columns, in the record's own order, with the empty cells still marked empty.

    `arrays` holds only the columns the caller asked for. Every array is read-only: a reader may
    slice it, copy it, cast it, and may not write into it (a store is cached and shared). A float64
    view of a millionths column is built on demand and *not* kept here, so `nbytes` is exactly what
    this store costs and the cache's byte bound is a real bound.
    """

    source: Path
    key: tuple[int, int]
    columns: tuple[str, ...]
    kinds: dict[str, str]
    empties: dict[str, bool]
    rows: int
    arrays: dict[str, np.ndarray]

    # -- columns -------------------------------------------------------------------------------
    def has(self, name: str) -> bool:
        """Does this **file** state the column? (Not: was it inflated — see `inflated`.)"""
        return name in self.columns

    def inflated(self, name: str) -> bool:
        """Was this column actually read into this store? A store built with `names=[...]` holds only
        those, and answering a wider request from it is the bug v0.3.24 fixed: `load` cached a subset
        store under the file's key, `has` said yes from the header, and the reader then found no array.
        """
        return name in self.arrays

    def kind(self, name: str) -> str | None:
        return self.kinds.get(name)

    def array(self, name: str) -> np.ndarray | None:
        """The stored array — millionths, integer or flag — or None when this file lacks the column."""
        return self.arrays.get(name)

    def float_array(self, name: str) -> np.ndarray:
        """One column as float64 with NaN where the cell was empty — what the detectors read.

        A column the lap file does not carry answers a full-length array of NaN, which is what
        `analysis.mistakes.lap_from_rows` builds for it (CONTRACT §3: an absent channel is not 0).
        """
        array = self.arrays.get(name)
        if array is None:
            if name in self.columns:
                raise KeyError(f"{name} is in {self.source.name} but was not read from it")
            return np.full(self.rows, np.nan, dtype=np.float64)
        kind = self.kinds.get(name)
        empty = KIND_EMPTY.get(kind or "")
        if kind not in KIND_DTYPES:
            raise StoreError(f"{self.source.name}: {name} has no storage kind")
        out = array if kind == "f8" else array.astype(np.float64)
        if not out.flags.writeable:
            out = out.copy()
        if self.empties.get(name):
            out[array == empty] = np.nan
        if kind in ("m32", "m64"):
            out /= _MILLION
        out.flags.writeable = False
        return out

    def values(self, name: str) -> list[float | int | None]:
        """One column as `core.csvio.read_csv` would give it: a number per cell, `None` when empty."""
        if name not in self.arrays:
            return []
        kind = self.kinds.get(name)
        if kind in ("int", "flag"):
            empty = KIND_EMPTY[kind]
            out = self.arrays[name].tolist()
            if self.empties.get(name):
                # LOCAL FIX L58 (rig 2026-12-10): the empty cells are found in the array and only
                # those are replaced — the same list as testing every cell (3.1 s of a rebuild)
                for index in np.flatnonzero(self.arrays[name] == empty).tolist():
                    out[index] = None
            return out
        floats = self.float_array(name)
        out = floats.tolist()
        if self.empties.get(name):
            for index in np.flatnonzero(floats != floats).tolist():       # LOCAL FIX L58, as above
                out[index] = None
        return out

    def dict_rows(self, names: Sequence[str] | None = None) -> list[dict]:
        """The rows `core.csvio.read_csv` returns: one dict per row, empty cells `None`.

        Built by zipping one list per column, not by indexing the arrays row by row: the transpose is
        the whole cost of handing the app its own shape back.
        """
        wanted = [name for name in (names if names is not None else self.columns)
                  if name in self.arrays]
        if self.rows == 0 or not wanted:
            return [{} for _ in range(self.rows)]
        columns = [self.values(name) for name in wanted]
        return [dict(zip(wanted, row)) for row in zip(*columns)]

    def column_list(self) -> list[str]:
        return list(self.columns)

    @property
    def nbytes(self) -> int:
        """What these arrays cost to keep — the exact number the cache's bound is applied to."""
        return sum(int(array.nbytes) for array in self.arrays.values())


def _store_of(path: Path, key: tuple[int, int], header: Mapping[str, Any],
              arrays: dict[str, np.ndarray]) -> Store | None:
    """A `Store` view of a decoded header, or None when the header is not one this build knows."""
    entries = header.get("columns")
    if not isinstance(entries, list):
        return None
    columns = tuple(str(entry.get("name")) for entry in entries)
    kinds = {str(entry.get("name")): str(entry.get("kind")) for entry in entries}
    empties = {str(entry.get("name")): bool(entry.get("empty")) for entry in entries}
    return Store(source=path, key=key, columns=columns, kinds=kinds, empties=empties,
                 rows=int(header.get("rows") or 0), arrays=arrays)


# ------------------------------------------------------------------------------------------------
# writing a store
# ------------------------------------------------------------------------------------------------

def write(lap_csv: str | Path, *, key: tuple[int, int] | None = None) -> Path:
    """Build the store for one lap file from the CSV and replace any store already there.

    Written to a temporary name and moved into place, so a reader never sees half a store and two
    threads that build the same lap at once both finish (`os.replace` is atomic; the last writer
    wins and the bytes are the same). A locked destination — Windows, a handle held by a scan — is
    retried by `core.session._replace_with_retry`, the rule the recorder's own lap write follows.
    """
    from core.session import _replace_with_retry

    lap_csv = Path(lap_csv)
    fingerprint = source_key(lap_csv) if key is None else key
    columns, arrays = arrays_from_csv(lap_csv)
    if not columns:
        raise StoreError(f"{lap_csv.name} has no header row")
    data = _encode(columns, arrays, fingerprint)
    target = store_path(lap_csv)
    tmp = target.with_name(f"{target.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    try:
        # the folder is the lap's own (it exists) or this run's store folder (`store_path`): a test
        # run's first store for a drive makes it, and a test never makes a folder inside a drive
        tmp.parent.mkdir(parents=True, exist_ok=True)
        with tmp.open("wb") as handle:
            handle.write(data)
            handle.flush()
        _replace_with_retry(tmp, target)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:                                  # pragma: no cover - nothing else to do
            pass
    header, decoded = _read(target, None)
    store = _store_of(lap_csv, fingerprint, header, decoded)
    if store is not None:
        _cache_put(lap_csv, fingerprint, store)
    return target


def forget(lap_csv: str | Path) -> None:
    """Drop one lap's store and its cached columns (a lap was deleted or its CSV replaced)."""
    path = Path(lap_csv)
    _forget_cached(path)
    try:
        store_path(path).unlink()
    except OSError:
        pass


# ------------------------------------------------------------------------------------------------
# reading a store, with a byte-bounded hand
# ------------------------------------------------------------------------------------------------
#
# Design §3 F: "anything still cached in memory is limited by megabytes, with the disk store behind
# it. A miss then costs a 2 ms binary load, not a 1 s text parse." So the decoded columns of the last
# few laps are kept here, bounded by *bytes* and not by a number of laps: one cache, one bound, and
# it says what it holds (`cache_bytes()`), so a page sequence can be measured instead of guessed.
DEFAULT_CACHE_MB = 32
CACHE_ENV = "SIM_COACH_COLUMNS_CACHE_MB"


def _cache_limit() -> int:
    """The cache's bound in bytes, read once from the setting (never per lookup)."""
    raw = os.environ.get(CACHE_ENV)
    try:
        megabytes = int(raw) if raw not in (None, "") else DEFAULT_CACHE_MB
    except ValueError:
        megabytes = DEFAULT_CACHE_MB
    return max(0, megabytes) * 1024 * 1024


_CACHE_BYTES = _cache_limit()
_CACHE: "OrderedDict[tuple[str, int, int], tuple[Store, int]]" = OrderedDict()
_CACHE_HELD = 0


def _cache_take(key: tuple[str, int, int]) -> Store | None:
    with _LOCK:
        kept = _CACHE.get(key)
        if kept is not None:
            _CACHE.move_to_end(key)
            return kept[0]
    return None


def _whole(store: "Store") -> bool:
    """Does this store hold every column its file states? (A record's store may hold only some.)"""
    return all(name in store.arrays for name in store.columns)


def _cache_put(lap_csv: Path, key: tuple[int, int], store: Store, *, partial: bool = False) -> None:
    global _CACHE_HELD
    cache_key = (str(Path(lap_csv)), key[0], key[1])
    held = store.nbytes
    if _CACHE_BYTES <= 0 or held > _CACHE_BYTES:
        return
    if len(store.arrays) < len(store.columns) and not partial:
        return                      # a store built for a few columns is not this lap's answer
    with _LOCK:
        previous = _CACHE.pop(cache_key, None)
        if previous is not None:
            _CACHE_HELD -= previous[1]
        _CACHE[cache_key] = (store, held)
        _CACHE_HELD += held
        while _CACHE_HELD > _CACHE_BYTES and _CACHE:
            _, (old, size) = _CACHE.popitem(last=False)
            _CACHE_HELD -= size


def _forget_cached(path: Path) -> None:
    global _CACHE_HELD
    prefix = str(Path(path))
    with _LOCK:
        for key in [key for key in _CACHE if key[0] == prefix]:
            _CACHE_HELD -= _CACHE.pop(key)[1]


def clear_cache() -> None:
    """Forget every decoded lap (a test that measures memory, or a folder that is being deleted)."""
    global _CACHE_HELD
    with _LOCK:
        _CACHE.clear()
        _CACHE_HELD = 0


def cache_bytes() -> int:
    """How many bytes of decoded columns this process holds."""
    return _CACHE_HELD


def _read(path: Path, names: Sequence[str] | None) -> tuple[dict[str, Any], dict[str, np.ndarray]]:
    """Read a store file from disk, inflating only `names`."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise StoreError(f"{path.name} cannot be read ({exc})") from exc
    return _decode(data, names)


def load(path: str | Path, names: Sequence[str] | None = None, *,
         build: bool = True) -> Store:
    """One lap's columns. `names` asks for a subset; the rest are not inflated.

    Three shapes answer here, and the caller never has to know which one it holds:

    * **a record** (`laps/lap_NNN.colz` beginning `SCC2`) — the lap as it was recorded, appended a
      block at a time while the car was on track (G55). It is read block by block; a recording that
      was killed has no trailer and answers with every complete block it reached.
    * **a store beside a CSV** (`SCC1`) — a drive recorded before this build, or one converted from an
      import: the file's own fingerprint decides whether the store still describes the lap, and a
      stale store is built again from the text once.
    * **a text CSV** — the path a caller names for a lap is `laps/lap_NNN.csv` in the whole rest of the
      project; when only the record exists, `lap_file_of` resolves it, so a lap recorded by this build
      answers to the name the app has always used for it.

    Any failure is a `StoreError` naming what happened, so a caller can fall back to the text reader
    instead of showing the driver an error.
    """
    named = Path(path)
    lap_csv = lap_file_of(named)
    if is_record(lap_csv):
        wanted = tuple(names) if names is not None else None
        try:
            key = source_key(lap_csv)
        except OSError as exc:
            raise StoreError(f"{lap_csv.name} cannot be read ({exc})") from exc
        kept = _cache_take((str(lap_csv), key[0], key[1]))
        # LOCAL FIX L54: a record's kept store may hold only the columns asked for so far, so a
        # request for the whole lap is answered from it only when it is whole
        if kept is not None and (_whole(kept) if wanted is None
                                 else all(kept.inflated(name) for name in wanted)):
            return kept
        target = lap_csv
        return load_record(lap_csv, wanted, kept=kept)
    else:
        lap_csv = named if named.is_file() else lap_csv
        try:
            key = source_key(lap_csv)
        except OSError as exc:
            raise StoreError(f"{lap_csv.name} cannot be read ({exc})") from exc
        wanted = tuple(names) if names is not None else None
        kept = _cache_take((str(lap_csv), key[0], key[1]))
        if kept is not None and (wanted is None or all(kept.inflated(name) for name in wanted)):
            return kept
        target = store_path(lap_csv)
    if is_record(lap_csv):
        return load_record(lap_csv, wanted)
    if target.is_file():
        try:
            header, arrays = _read(target, wanted)
        except StoreError:
            header, arrays = None, {}
        if header is not None:
            source = header.get("source") or {}
            if (int(source.get("size", -1)), int(source.get("mtime_ns", -1))) == key:
                store = _store_of(lap_csv, key, header, arrays)
                if store is not None and _wanted_present(header, wanted):
                    if wanted is None:
                        _cache_put(lap_csv, key, store)
                    return store
    if not build:
        raise StoreError(f"{target.name} is missing or stale")
    try:
        write(lap_csv, key=key)
    except (StoreError, OSError) as exc:
        raise StoreError(f"{lap_csv.name}: no column store could be built ({exc})") from exc
    fresh = _cache_take((str(lap_csv), key[0], key[1]))
    if fresh is not None and (wanted is None or all(fresh.inflated(name) for name in wanted)):
        return fresh
    try:
        header, arrays = _read(target, wanted)
    except StoreError as exc:
        raise StoreError(f"{lap_csv.name}: the store this build wrote cannot be read "
                         f"({exc})") from exc
    store = _store_of(lap_csv, key, header, arrays)
    if store is None:
        raise StoreError(f"{lap_csv.name}: the store this build wrote has no column table")
    return store


def _wanted_present(header: Mapping[str, Any], wanted: Sequence[str] | None) -> bool:
    if wanted is None:
        return True
    have = {str(entry.get("name")) for entry in header.get("columns") or []}
    return all(name in have for name in wanted)


# ------------------------------------------------------------------------------------------------
# the interfaces the readers use
# ------------------------------------------------------------------------------------------------

def rows_for(path: str | Path) -> tuple[list[str], list[dict]]:
    """`(columns, rows)` for a lap file — what `core.csvio.read_csv` answers, from the store."""
    store = load(path)
    return store.column_list(), store.dict_rows()


# ================================================================================================
# The record: one lap, appended in blocks **while it is driven** (G55, rig check 2026-12-03)
# ================================================================================================
#
# The driver's decision (2026-12-03) makes the binary file the recording: *"the binary column file
# becomes the recording (5.5×), and each drive is stored once (drop the duplicate raw stream). The lap
# CSV is produced when the driver exports."* And the rig's reply (2026-12-04): *"With the lap written
# as it runs, say how often a block is written and therefore how much of a lap a killed recording
# loses (aim: about one second or less)."*
#
# So a lap is no longer a text file written at the line plus a store built from it. It is **one file,
# appended a block at a time while the car is on track**, and there is no text to write and no second
# pass to run. The container is the same idea as the store above — one array per column, zlib — with
# three things the store could not do:
#
#   * it is **appendable**: every block is self-describing (its row count, one kind byte and one
#     length per column) and the file is flushed once per block, so a recording killed with SIGKILL
#     loses at most the block being filled: `BLOCK_S` = 1.0 s of driving, or `BLOCK_ROWS` = 64 rows
#     at 64 Hz — **one second, whichever comes first**. Nothing is fsynced per block (a power cut is
#     a different promise); what a killed *process* loses is what had not reached the file, and one
#     `flush()` per block puts every finished block there.
#   * it **ends with a trailer** (`SCCE` + a JSON count). A record without one is a recording in
#     progress or one that was killed: every complete block before it still reads, and the torn block
#     at the tail is ignored — that is what `ingest.recover` rebuilds from.
#   * a column is **stored per block** with the kind that block's values need and *promoted* when a
#     later block needs a wider one (a lap whose distance passes int32 millionths, or a column that
#     holds a `-0.000000` in one block). The promotion happens on the read side, so a writer never
#     has to know a lap's whole range before it has been driven.
#
# Every value in it is the value the lap's CSV holds, by construction: a cell goes through
# `core.csvio.format_value` — the very function that writes the CSV — and is stored as millionths of
# that text (`int(float(text) * 1e6)`, exact for six decimals), or as float64 when the text names a
# `-0.000000`. Reading one back is one correctly-rounded division, so a value read out of the record
# is the float the CSV reader parses out of the same six decimals, bit for bit. `csv_text()` proves
# it: it renders the record as the CSV, and on a real lap the bytes are identical.

RECORD_MAGIC = b"SCC2"
RECORD_TRAILER = b"SCCE"
RECORD_VERSION = 2

#: The block interval: one second of driving, or this many rows, whichever comes first. At 32 Hz that
#: is 32 rows; at 64 Hz, 64. It is the number in the answer to "how much of a lap does a kill lose".
BLOCK_S = 1.0
BLOCK_ROWS = 64

#: The kind ids a block header carries, in this order. `KIND_DTYPES` names the storage, these name
#: the *cell* — a reader must know whether a 4-byte integer is a lap counter (int) or millionths.
KIND_IDS: tuple[str, ...] = ("int", "flag", "m32", "m64", "f8")
_KIND_INDEX = {kind: index for index, kind in enumerate(KIND_IDS)}
_KIND_OF_INDEX = {index: kind for kind, index in _KIND_INDEX.items()}

#: The class of column a record's header names, so a reader can check a block against it.
COLUMN_CLASSES: dict[str, str] = {"int": "int", "flag": "flag", "m32": "float", "m64": "float",
                                  "f8": "float"}


def lap_record_path(path: str | Path) -> Path:
    """`laps/lap_005.csv` → `laps/lap_005.colz` (and a record's own path is itself)."""
    return Path(path).with_suffix(STORE_SUFFIX)


def lap_file_of(path: str | Path) -> Path:
    """The file a lap **is**: the record if there is one, else the text CSV, else where a record goes.

    A drive recorded before this build has `lap_005.csv` and its store; a drive recorded by this build
    has `lap_005.colz` and no text at all. Every caller that names a lap by number gets both, and a
    folder converted by `ingest.convert` keeps answering from the same lap numbers.
    """
    path = Path(path)
    record = lap_record_path(path)
    if record.is_file() and is_record(record):
        return record
    if path.is_file():
        return path
    return record                                    # a lap that does not exist yet is a record


def lap_files(folder: str | Path) -> list[Path]:
    """Every lap of one folder, oldest first: `lap_001.colz` (a record) or `lap_001.csv` (text).

    One entry per lap number. A `.colz` counts as the lap only when it **is** a record (`SCC2`): on a
    drive recorded before G55 the `.colz` beside a lap file is a *store made from* that file, and the
    text is still the lap. Where both are real, the record wins — it is the recording, and a text file
    beside it is a leftover of a conversion that had not finished removing it.
    """
    directory = Path(folder)
    if directory.name != "laps":
        directory = directory / "laps"
    if not directory.is_dir():
        return []
    text: dict[int, Path] = {}
    records: dict[int, Path] = {}
    for path in directory.iterdir():
        if not path.is_file() or not _LAP_NAME.match(f"{path.stem}.csv"):
            continue
        digits = "".join(char for char in path.stem if char.isdigit())
        if not digits:
            continue
        number = int(digits)
        if path.suffix.lower() == ".csv":
            text[number] = path
        elif path.suffix == STORE_SUFFIX and _known_record(path):
            records[number] = path
    return [records[number] if number in records else text[number]
            for number in sorted(set(text) | set(records))]


#: LOCAL FIX L75 (rig 2026-12-11): files `is_record` has already answered **yes** for, by path, size
#: and save time. `lap_files` opened every `.colz` of the folder on every call to read its first
#: bytes — the sampler put 4.1 s of a 100 s rebuild of 40 drives inside `lap_files`, all of it file
#: opens. Only a yes is remembered: a record stays a record until the file is replaced, and then its
#: size or save time moves. A no is asked again every time, so a file that is still being created
#: (or a store that a conversion is about to turn into a record) is never remembered as "not a lap".
_RECORDS_KNOWN: dict[str, tuple[int, int]] = {}
_RECORDS_KNOWN_MOST = 50_000


def _known_record(path: Path) -> bool:
    """`is_record(path)`, asked of the file once per version of it (see `_RECORDS_KNOWN`)."""
    try:
        stat = path.stat()
    except OSError:
        return False
    stamp = (int(stat.st_size), int(stat.st_mtime_ns))
    key = str(path)
    if _RECORDS_KNOWN.get(key) == stamp:
        return True
    if not is_record(path):
        _RECORDS_KNOWN.pop(key, None)
        return False
    if len(_RECORDS_KNOWN) >= _RECORDS_KNOWN_MOST:
        _RECORDS_KNOWN.clear()
    _RECORDS_KNOWN[key] = stamp
    return True


def is_record(path: str | Path) -> bool:
    """Does this file begin with the record magic? Two bytes of I/O, no parse."""
    try:
        with Path(path).open("rb") as handle:
            return handle.read(len(RECORD_MAGIC)) == RECORD_MAGIC
    except OSError:
        return False


def _record_header(columns: Sequence[str], block_s: float, block_rows: int, *,
                   compress: bool = False) -> bytes:
    entries = []
    for name in columns:
        kind = integer_kind(name) or "m32"
        entries.append({"name": name, "kind": kind, "class": COLUMN_CLASSES[kind]})
    header = {"version": RECORD_VERSION, "columns": entries,
              "compression": "zlib" if compress else "none",
              "block_s": float(block_s), "block_rows": int(block_rows)}
    payload = json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return RECORD_MAGIC + struct.pack("<I", len(payload)) + payload


def _cell_block(column: str, kind: str | None, rows: Sequence[Mapping[str, Any]],
                *, shift: float = 0.0) -> tuple[str, np.ndarray]:
    """One column of one block, stored exactly as the lap's CSV states it.

    A value goes through `core.csvio.format_value` — the function that writes the CSV — so what is
    stored is what the text says: an integer column as `int(text)`, a float column as the number of
    millionths of that six-decimal text (`int(text) * 1 000 000`, exact), and a cell the text leaves
    empty as the empty sentinel, never 0. A float text that names `-0.000000` is *not* a number
    millionths can hold; the whole block of that column is then float64, exactly as the store beside
    a CSV does it.
    """
    from core.csvio import format_value

    def cell(row: Mapping[str, Any]) -> Any:
        value = row.get(column) if isinstance(row, Mapping) else None
        if shift and value is not None and column == "t_s":
            # a lap file's `t_s` starts at 0: the recorder's rows are on the session's clock (§2), and
            # the frame that opened this lap is the base — the same subtraction the text writer made
            try:
                return float(value) - shift
            except (TypeError, ValueError):
                return value
        return value

    texts = [format_value(column, cell(row)) for row in rows]
    if kind in ("int", "flag"):
        empty = FLAG_EMPTY if kind == "flag" else INT32_EMPTY
        values = [int(text) if text else empty for text in texts]
        wanted = "flag" if kind == "flag" else "int"
        array = np.array(values, dtype=KIND_DTYPES[wanted])
        return _widen_kind(array, wanted), array
    # a float column: millionths of the text, or float64 when the text is not on that grid
    micro: list[int] = []
    floats: list[float] = []
    negative_zero = False
    for text in texts:
        if not text:
            micro.append(INT64_EMPTY)
            floats.append(float("nan"))
            continue
        number = float(text)
        floats.append(number)
        if number == 0.0 and math.copysign(1.0, number) < 0:
            negative_zero = True
        scaled = round(number * _MILLION)
        if abs(scaled) >= 2 ** 53:
            negative_zero = True               # off the range millionths can hold exactly: float64
        micro.append(int(scaled))
    if negative_zero:
        return "f8", np.array(floats, dtype=np.float64)
    values = np.array(micro, dtype=np.int64)
    return _millionths_of_micro(values)


def _millionths_of_micro(micro: np.ndarray) -> tuple[str, np.ndarray]:
    """`m32` when every non-empty cell fits int32, `m64` otherwise — the store's own rule."""
    used = micro[micro != INT64_EMPTY]
    if used.size and (int(used.min()) <= INT32_EMPTY or int(used.max()) >= 2 ** 31 - 1):
        return "m64", micro
    out = micro.astype(np.int32)
    if (micro == INT64_EMPTY).any():
        out[micro == INT64_EMPTY] = INT32_EMPTY
    return "m32", out


class RecordWriter:
    """One lap's recording, appended a block at a time — the recorder's only lap file.

    The frame thread hands its rows over; the writer's own thread calls `add`/`write`, which put one
    block on disk **once a second** (`BLOCK_S`, or `BLOCK_ROWS`, whichever comes first) with a single
    `flush()` and no `fsync`. That is the whole durability promise: a kill loses the block being
    filled, so **at most one second of the lap** and, in the steady state, nothing that had reached a
    block boundary. Nothing is written at the lap line either — the last block and the trailer are
    the entire cost of a lap ending, measured at 3 ms on a 25 km lap against 401 ms for the same lap's
    CSV and 318 ms for building a store from it.

    Blocks are **uncompressed by default** (`compress=False`): compressing seventy-five columns once a
    second is work nobody may pay while a car is on track, and a deflate stream is the one thing a
    kill mid-block would leave unreadable. `compact()` turns the finished lap into one compressed block
    in the facts worker, where the 5.5x smaller file is free of charge.
    """

    def __init__(self, path: str | Path, columns: Sequence[str], *,
                 block_s: float = BLOCK_S, block_rows: int = BLOCK_ROWS,
                 compress: bool = False) -> None:
        self.path = Path(path)
        self.columns = tuple(columns)
        self.kinds = [integer_kind(name) for name in self.columns]
        self.block_s = float(block_s)
        self.block_rows = int(block_rows)
        self.compress = bool(compress)
        self.rows = 0
        self.blocks = 0
        self.bytes_written = 0
        self._pending: list[Mapping[str, Any]] = []
        self._block_start_t: float | None = None
        #: the session clock at this lap's first row: a lap file's `t_s` starts at 0 (§2)
        self._base: float | None = None
        self._closed = False
        from core.csvio import open_deny_write      # the recorder's own no-second-writer handle (F5)

        self._handle = open_deny_write(self.path)
        self._write(_record_header(self.columns, self.block_s, self.block_rows,
                                   compress=self.compress))

    # -- the ways in -------------------------------------------------------------------
    def add(self, row: Mapping[str, Any]) -> bool:
        """Keep one row; `True` when this row filled a block and the block is now on disk."""
        if self._closed:
            raise RuntimeError("record already closed")
        if self._base is None:
            self._base = _t_of(row) or 0.0
        if self._block_start_t is None:
            self._block_start_t = _t_of(row)
        self._pending.append(row)
        start = self._block_start_t
        now = _t_of(row)
        if (len(self._pending) >= self.block_rows
                or (start is not None and now is not None and now - start >= self.block_s)):
            self.write()
            return True
        return False

    def write(self) -> None:
        """Write the rows kept so far as one block and put it on disk (`flush`, not `fsync`)."""
        rows, self._pending = self._pending, []
        if self._base is None and rows:
            self._base = _t_of(rows[0]) or 0.0
        self._block_start_t = None
        if not rows:
            return
        terms = [_cell_block(name, self.kinds[index], rows,
                             shift=self._base if name == "t_s" else 0.0)
                 for index, name in enumerate(self.columns)]
        kinds = [kind for kind, _ in terms]
        blobs = []
        for kind, array in terms:
            raw = np.ascontiguousarray(array).tobytes()
            blobs.append(zlib.compress(raw, ZLIB_LEVEL) if self.compress else raw)
        self._write(_block_bytes(len(rows), kinds, blobs, compressed=self.compress))
        self.rows += len(rows)
        self.blocks += 1

    def close(self) -> dict[str, Any]:
        """Write the last block, then the trailer that says the lap finished. Safe to call twice."""
        if self._closed:
            return {"rows": self.rows, "blocks": self.blocks, "bytes": self.bytes_written}
        try:
            self.write()
            payload = json.dumps({"rows": int(self.rows), "blocks": int(self.blocks)},
                                 sort_keys=True, separators=(",", ":")).encode("utf-8")
            self._write(RECORD_TRAILER + struct.pack("<I", len(payload)) + payload)
            try:
                os.fsync(self._handle.fileno())   # once per lap: the line, not the sample
            except OSError:                       # a network share, a locked volume: flush is enough
                pass
        finally:
            try:
                self._handle.close()
            finally:
                self._closed = True
        return {"rows": self.rows, "blocks": self.blocks, "bytes": self.bytes_written}

    def __enter__(self) -> "RecordWriter":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- internals -------------------------------------------------------------------------
    def _write(self, data: bytes) -> None:
        self._handle.write(data)
        self._handle.flush()
        self.bytes_written += len(data)


def _t_of(row: Mapping[str, Any]) -> float | None:
    value = row.get("t_s") if isinstance(row, Mapping) else None
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _promote(array: np.ndarray, from_kind: str, to_kind: str) -> np.ndarray:
    """One block's array as the column's final kind, empty sentinels carried across exactly.

    Only ever needed when a later block asked for a wider kind than an earlier one: a lap whose
    distance passed int32 millionths (`m32` → `m64`), a column that turned out to hold `-0.000000`
    (`m32` → `f8`), or a `lap_valid` that carried a value other than 0/1 (`flag` → `int`).
    """
    if from_kind == to_kind:
        return array
    source_empty = KIND_EMPTY.get(from_kind)
    target_empty = KIND_EMPTY.get(to_kind)
    if to_kind == "f8":
        out = array.astype(np.float64)
        if source_empty is not None:
            out[array == source_empty] = np.nan
        if from_kind in ("m32", "m64"):
            out /= _MILLION
        return out
    if to_kind == "m64":
        out = array.astype(np.int64)
        if source_empty is not None and source_empty != INT64_EMPTY:
            out[array == source_empty] = INT64_EMPTY
        return out
    out = array.astype(KIND_DTYPES[to_kind])
    if source_empty is not None and target_empty is not None and source_empty != target_empty:
        out[array == source_empty] = target_empty
    return out


def _finish_kind(kinds: Sequence[str]) -> str:
    """The kind a whole column is read as: the widest any of its blocks needed."""
    if "f8" in kinds:
        return "f8"
    if "m64" in kinds:
        return "m64"
    if "flag" in kinds and len(set(kinds)) == 1:
        return "flag"
    return "int" if "int" in kinds else "m32"


class _Block:
    """One block of a record as it sits in the file: row count, kinds, arrays, bytes."""

    __slots__ = ("count", "kinds", "arrays", "blobs", "compressed")

    def __init__(self, count: int, kinds: list[str], arrays: list[np.ndarray],
                 blobs: list[bytes], compressed: bool) -> None:
        self.count = int(count)
        self.kinds = kinds
        self.arrays = arrays
        self.blobs = blobs
        self.compressed = compressed


def _walk(data: bytes, names: Sequence[str] | None = None) -> tuple[dict[str, Any], list[_Block], bool]:
    """`(header, blocks, complete)` — every block that is entirely there, in file order.

    The one reader of the container: `read_record` assembles a column view from it, `compact` rewrites
    what it yields, and a recording killed mid-block answers with every block before the torn one. A
    block is framed by its own length, so a torn block can never be read as data, and the trailer
    (written only when the lap finished) is a cross-check on the row count.
    """
    if len(data) < len(RECORD_MAGIC) + 4 or data[:len(RECORD_MAGIC)] != RECORD_MAGIC:
        raise StoreError("this is not a lap record")
    (length,) = struct.unpack_from("<I", data, len(RECORD_MAGIC))
    start = len(RECORD_MAGIC) + 4
    try:
        header = json.loads(data[start:start + length].decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise StoreError(f"the record's header cannot be read ({exc})") from exc
    if int(header.get("version") or 0) != RECORD_VERSION:
        raise StoreError(f"the record is version {header.get('version')!r}, this build reads "
                         f"version {RECORD_VERSION}")
    entries = header.get("columns")
    if not isinstance(entries, list) or not entries:
        raise StoreError("the record's header has no column table")
    columns = [str(entry.get("name")) for entry in entries]
    blocks: list[_Block] = []
    complete = False
    pos = start + length
    limit = len(data)
    while pos + 4 <= limit:
        if data[pos:pos + 4] == RECORD_TRAILER:
            complete = True
            break
        (size,) = struct.unpack_from("<I", data, pos)
        pos += 4
        if size < 6 or size > 1 << 27 or pos + size > limit:
            break                                    # a torn block: the recording was killed here
        block = memoryview(data)[pos:pos + size]
        pos += size
        flags = int(block[0])
        (count,) = struct.unpack_from("<I", block, 1)
        kinds_at = 5
        lengths_at = kinds_at + len(columns)
        blobs_at = lengths_at + 4 * len(columns)
        if count == 0 or blobs_at > size:
            break
        lengths = struct.unpack_from(f"<{len(columns)}I", block, lengths_at)
        compressed = bool(flags & 1)
        offset = blobs_at
        kinds: list[str] = []
        arrays: list[np.ndarray] = []
        blobs: list[bytes] = []
        for index, name in enumerate(columns):
            kind = _KIND_OF_INDEX.get(int(block[kinds_at + index]))
            if kind is None:
                raise StoreError(f"the record's {name} column has an unknown kind")
            # LOCAL FIX L54 (rig 2026-12-10): a read that names its columns copies and inflates only
            # those. Every column's bytes used to be copied out of every block on every read (5.7 s
            # of one 40-drive rebuild on this one line); only `compact`, which asks for no names,
            # writes the blobs back and needs them all.
            wanted_here = names is None or name in names
            blob = bytes(block[offset:offset + lengths[index]]) if wanted_here else b""
            offset += lengths[index]
            kinds.append(kind)
            blobs.append(blob)
            if not wanted_here:
                arrays.append(np.empty(0, dtype=KIND_DTYPES[kind]))
                continue
            raw = blob
            if compressed:
                try:
                    raw = zlib.decompress(blob)
                except zlib.error as exc:
                    raise StoreError(f"the record's {name} column cannot be inflated "
                                     f"({exc})") from exc
            array = np.frombuffer(raw, dtype=np.dtype(KIND_DTYPES[kind]))
            if array.size != count:
                raise StoreError(f"the record's {name} column holds {array.size} values, its block "
                                 f"says {count} rows")
            arrays.append(array)
        blocks.append(_Block(count, kinds, arrays, blobs, compressed))
    return header, blocks, complete


def read_record(path: str | Path,
                names: Sequence[str] | None = None) -> tuple[dict[str, Any], dict[str, np.ndarray]]:
    """`(header, arrays)` of one record, walking every complete block (no trailer needed)."""
    data = Path(path).read_bytes()
    header, blocks, complete = _walk(data, names)
    columns = [str(entry.get("name")) for entry in header["columns"]]
    wanted = list(names) if names is not None else columns
    per_column: dict[str, list[tuple[str, np.ndarray]]] = {name: [] for name in wanted}
    rows_total = 0
    for block in blocks:
        rows_total += block.count
        for index, name in enumerate(columns):
            if name in per_column:
                per_column[name].append((block.kinds[index], block.arrays[index]))
    arrays: dict[str, np.ndarray] = {}
    kinds: dict[str, str] = {}
    for name in wanted:
        got = per_column[name]
        if not got:
            kind = integer_kind(name) or "m32"
            arrays[name] = np.empty(0, dtype=KIND_DTYPES[kind])
            kinds[name] = kind
            continue
        kinds[name] = _finish_kind([kind for kind, _ in got])
        parts = [_promote(array, kind, kinds[name]) for kind, array in got]
        array = np.concatenate(parts) if len(parts) > 1 else parts[0]
        array = np.ascontiguousarray(array)
        array.flags.writeable = False
        arrays[name] = array
    header = dict(header)
    header["rows"] = rows_total
    header["blocks"] = len(blocks)
    header["complete"] = complete
    header["kinds"] = kinds
    return header, arrays


def _store_of_record(path: Path, header: Mapping[str, Any],
                     arrays: dict[str, np.ndarray]) -> Store:
    entries = header.get("columns") or []
    columns = tuple(str(entry.get("name")) for entry in entries)
    # `header["kinds"]` covers the columns this read asked for, which may be a subset of the file's —
    # and a caller may ask for a column the file does not carry (a page asks for `lap`, which a lap
    # file has never held): that one answers an empty array of its own kind, never an error.
    by_name = {str(entry.get("name")): str(entry.get("kind") or "m32") for entry in entries}
    kinds = {}
    for name in arrays:
        default = by_name.get(name) or integer_kind(name) or "m32"
        kinds[name] = str(header["kinds"].get(name, default))
    empties = {name: (bool((array == KIND_EMPTY[kinds[name]]).any()) if kinds[name] in KIND_EMPTY
                      else bool(np.isnan(array).any()))
               for name, array in arrays.items()}
    stat = path.stat()
    return Store(source=path, key=(int(stat.st_size), int(stat.st_mtime_ns)), columns=columns,
                 kinds=kinds, empties=empties, rows=int(header.get("rows") or 0), arrays=arrays)


def load_record(path: str | Path, names: Sequence[str] | None = None, *,
                kept: "Store | None" = None) -> Store:
    """One lap's record as a `Store` — the same object a store beside a CSV answers with.

    LOCAL FIX L54 (rig 2026-12-10): **a column is read from a finished record once.** A read that
    named a few columns was never kept, so the next question about the same lap read the file again:
    one rebuild of 40 drives (198 laps) loaded records 6 802 times. `kept` is the store the cache
    holds for this very file (same size and time); only the columns it lacks are read, and the two
    are put together into a new store that is kept in its place — under the same byte bound as
    before. The arrays are the ones a fresh read gives: nothing about a column's values changes.
    """
    path = Path(path)
    if kept is not None:
        asked = list(names) if names is not None else list(kept.columns)
        missing = [name for name in asked if name not in kept.arrays]
        header, arrays = read_record(path, missing)
        fresh = _store_of_record(path, header, arrays)
        if (fresh.key == kept.key and fresh.rows == kept.rows and fresh.columns == kept.columns
                and header.get("complete")):
            store = Store(source=kept.source, key=kept.key, columns=kept.columns,
                          kinds={**kept.kinds, **fresh.kinds},
                          empties={**kept.empties, **fresh.empties},
                          rows=kept.rows, arrays={**kept.arrays, **fresh.arrays})
            _cache_put(path, store.key, store, partial=True)
            return store
        # the file is not the one the kept store was read from any more: read what was asked, whole
    header, arrays = read_record(path, names)
    store = _store_of_record(path, header, arrays)
    if header.get("complete"):
        _cache_put(path, store.key, store, partial=True)
    return store


def _block_bytes(count: int, kinds: Sequence[str], blobs: Sequence[bytes], *,
                 compressed: bool) -> bytes:
    """One framed block: flags, row count, one kind byte and one length per column, then blobs."""
    head = bytearray(struct.pack("<BI", 1 if compressed else 0, int(count)))
    head += bytes(_KIND_INDEX[kind] for kind in kinds)
    head += struct.pack(f"<{len(blobs)}I", *(len(blob) for blob in blobs))
    payload = bytes(head) + b"".join(blobs)
    return struct.pack("<I", len(payload)) + payload


def _record_bytes(header: Mapping[str, Any], blocks: Sequence[_Block], *, compressed: bool) -> bytes:
    payload = json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")
    out = bytearray(RECORD_MAGIC + struct.pack("<I", len(payload)) + payload)
    for block in blocks:
        out.extend(_block_bytes(block.count, block.kinds, block.blobs, compressed=compressed))
    trailer = json.dumps({"rows": sum(block.count for block in blocks),
                          "blocks": len(blocks)},
                         sort_keys=True, separators=(",", ":")).encode("utf-8")
    out.extend(RECORD_TRAILER + struct.pack("<I", len(trailer)) + trailer)
    return bytes(out)


def record_state(path: str | Path) -> dict[str, Any]:
    """The container's framing only: `complete`, `rows`, `blocks`, `compressed` — no column inflated.

    A worker that has to decide "is there anything to do for this lap" must not pay for two megabytes
    of zlib to find out, so this walks the block headers and skips the blobs.
    """
    data = Path(path).read_bytes()
    if len(data) < len(RECORD_MAGIC) + 4 or data[:len(RECORD_MAGIC)] != RECORD_MAGIC:
        return {"record": False, "complete": False, "rows": 0, "blocks": 0, "compressed": False}
    (length,) = struct.unpack_from("<I", data, len(RECORD_MAGIC))
    start = len(RECORD_MAGIC) + 4
    try:
        header = json.loads(data[start:start + length].decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {"record": False, "complete": False, "rows": 0, "blocks": 0, "compressed": False}
    columns = header.get("columns") or []
    pos = start + length
    limit = len(data)
    rows = blocks = 0
    compressed = True
    complete = False
    while pos + 4 <= limit:
        if data[pos:pos + 4] == RECORD_TRAILER:
            complete = True
            break
        (size,) = struct.unpack_from("<I", data, pos)
        pos += 4
        if size < 6 or pos + size > limit:
            break
        compressed = compressed and bool(data[pos])
        (count,) = struct.unpack_from("<I", data, pos + 1)
        rows += count
        blocks += 1
        pos += size
    return {"record": True, "complete": complete, "rows": rows, "blocks": blocks,
            "compressed": compressed and blocks > 0, "columns": len(columns),
            "version": header.get("version")}


def compact(path: str | Path, *, lap_valid: int | None = None) -> dict[str, int]:
    """Re-encode a finished lap's record as **one compressed block** — the smallest it can be.

    The recorder writes blocks **uncompressed**, because compressing 75 columns once a second is work
    nobody may pay while a car is on track, and a deflate stream is the one thing a kill mid-block
    would leave unreadable. This runs afterwards, in the facts worker — a separate, idle-priority
    process — and rewrites the file through a temp name and `os.replace`, so a page reading the record
    meanwhile sees either the old file or the new one, never half of one.

    What it copies are the **stored** integers, so no value can move by construction; only the
    encoding changes, and a lap's blocks no longer have to stand alone. That is where the disk saving
    comes from: the same lap is 3.03 MB as one-second blocks and 2.20 MB as one stream per column
    (12.12 MB of text) — the 5.5× the driver approved.

    `lap_valid` is the verdict the recorder decided at the line: every row of the lap carries it, the
    same rule §16 N5 states for the text lap file (the game's own per-row flag was written into the
    blocks before the lap ended, and a lap file has always carried the lap's verdict instead).
    """
    target = Path(path)
    before = target.stat().st_size
    data = target.read_bytes()
    header, blocks, _complete = _walk(data)
    if not blocks:
        return {"rows": 0, "blocks": 0, "before": before, "after": before}
    columns = [str(entry.get("name")) for entry in header["columns"]]
    index = columns.index("lap_valid") if "lap_valid" in columns else None
    if len(blocks) == 1 and blocks[0].compressed:
        if lap_valid is None or index is None:
            return {"rows": blocks[0].count, "blocks": 1, "before": before, "after": before}
        if set(np.asarray(blocks[0].arrays[index]).tolist()) == {int(lap_valid)}:
            return {"rows": blocks[0].count, "blocks": 1, "before": before, "after": before}
    joined: list[np.ndarray] = []
    kinds: list[str] = []
    for at, _name in enumerate(columns):
        kind = _finish_kind([block.kinds[at] for block in blocks])
        parts = [_promote(block.arrays[at], block.kinds[at], kind) for block in blocks]
        joined.append(np.concatenate(parts) if len(parts) > 1 else parts[0])
        kinds.append(kind)
    if lap_valid is not None and index is not None:
        joined[index] = np.full(sum(block.count for block in blocks), int(lap_valid), dtype=np.int32)
        kinds[index] = "int"
    blobs = [zlib.compress(np.ascontiguousarray(array).tobytes(), ZLIB_LEVEL) for array in joined]
    one = _Block(sum(block.count for block in blocks), kinds, joined, blobs, True)
    keep = {key: value for key, value in header.items()
            if key not in ("rows", "blocks", "complete", "kinds")}
    keep["compression"] = "zlib"
    out = _record_bytes(keep, [one], compressed=True)
    tmp = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    try:
        with tmp.open("wb") as handle:
            handle.write(out)
            handle.flush()
            os.fsync(handle.fileno())
        from core.session import _replace_with_retry

        _forget_cached(target)
        _replace_with_retry(tmp, target)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:                              # pragma: no cover - nothing else to do
            pass
    return {"rows": one.count, "blocks": 1, "before": before, "after": target.stat().st_size}


def csv_text(path: str | Path, columns: Sequence[str] | None = None) -> str:
    """The lap's CSV, rendered from the record — the text `write_csv` would have written.

    This is what Export produces and what `ingest.convert` compares against the old file: the record
    holds the CSV's own six-decimal values, so the rendering is the CSV, byte for byte (the same
    header order, the same `format_value`, the same `\\r\\n` line ends `csv.writer` writes).
    """
    store = load(path)
    names = list(columns) if columns is not None else store.column_list()
    from core.csvio import format_value

    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(names)
    values = [store.values(name) for name in names]
    for row in zip(*values):
        writer.writerow([format_value(name, value) for name, value in zip(names, row)])
    return buffer.getvalue()


def write_csv_from_record(path: str | Path, target: str | Path,
                          columns: Sequence[str] | None = None) -> Path:
    """Write a lap's CSV from its record (Export, and a converted drive's own text)."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="") as handle:
            handle.write(csv_text(path, columns))
            handle.flush()
        from core.session import _replace_with_retry

        _replace_with_retry(tmp, target)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:                              # pragma: no cover - nothing else to do
            pass
    return target


def columns_for(path: str | Path, names: Sequence[str] | None = None) -> Store:
    """The stored columns of one lap, `names` at most."""
    return load(path, names)
