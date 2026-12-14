"""A3 (v0.3.33): the store's drawing line is **stored as integers and built when a page draws it**.

The release message's number: `decode_line` was 1,025 ms of the 1,233 ms a full store read cost, because
the line was a tuple of tuples in `Facts` and every read built 12 696 of them per 25 km lap whether or
not anything drew one. Measured on the development machine with a one-off probe, on the 25 km Nordschleife lap:
`unpack_facts` 1.072 ms, of which the tuple of tuples is 0.635 ms and the same line as three `numpy`
arrays 0.069 ms. A full store read of the 37-drive pool (260 laps, 1 978 432 points) went from
217–230 ms to 89–95 ms.

What these tests hold it to:

* **a read builds no point** — every lap read back from the store has `Line.built` False, the count is
  answered from the record, and the memory charge (`_bytes_of`) does not build one either;
* **the points are the record's own, to the last bit** — `Facts.line` is `decode_line`'s exact sequence
  for the same stored integers;
* **the arrays are the points, to the last bit** — `Facts.line_arrays()` is the same three columns;
* **a drawing caller pays the arrays and not the tuples** — `line_arrays()` answers and `Line.built`
  stays False;
* **the store's own bytes re-encode to themselves** — a record unpacked and packed again is the same
  flags and the same bytes, which is the property v0.3.32's migration rests on;
* **nothing can mistake a `Line` for its points** — it has no `len`, no iteration and no indexing, so a
  caller that wants points says `Facts.line` and one that draws says `Facts.line_arrays()`.

The synthetic drive is `tests.test_convert_pages.make_drive` — the app's own lap writer over the
contract's own 71 columns — so this file runs everywhere; the real drives are used when the machine
carries them (`tests.real_drives.drive`), and one of them is where a lap's line is 12 696 points rather
than the synthetic lap's 629.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from core.session import SESSION_JSON
from laps import factstore, facts
from tests import real_drives
from tests.test_convert_pages import _lap_rows, _write_lap, make_drive

@pytest.fixture()
def store(tmp_path_factory):
    """A store of this test's own, so nothing here reads or writes any other cache."""
    path = tmp_path_factory.mktemp("lazyline")
    facts.set_directory(path / "facts")
    yield path / "facts"
    facts.forget(memory_only=True)
    facts.set_directory(None)


def make_big_drive(root: Path) -> Path:
    """One 25 km lap, written the same way `make_drive` writes a small one — the release's own size.

    The fixture's circle is 500 m (1 571 points at `LINE_STEP_M`); this one is 4 000 m, so the line is
    12 567 points a lap and everything the release's 0.635 ms/1.072 ms numbers are about is in it.
    """
    import json
    import math

    folder = Path(root) / "2026-12-04_1300_ams2_long-track_formula-test"
    rows = _lap_rows(radius_m=4000.0)
    _write_lap(folder / "laps" / "lap_001.csv", rows)
    meta = {"game": "AMS2", "track": "Long Track", "layout": "", "car": "Formula Test",
            "car_class": "F-Test", "date_utc": "2026-12-04T13:00:00Z", "sample_hz": 10.0,
            "source": "native_ams2", "format_version": 1,
            "track_length_m": round(2.0 * math.pi * 4000.0, 3),
            "laps": [{"number": 1, "time_s": 500.0, "type": "timed", "valid": True,
                      "sector_times_s": []}]}
    (folder / SESSION_JSON).write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return folder


@pytest.fixture()
def big(store, tmp_path_factory):
    """The 25 km fixture, measured once and read back."""
    folder = make_big_drive(tmp_path_factory.mktemp("big"))
    assert facts.of_folder(folder) is not None
    facts.forget(memory_only=True)
    return folder


@pytest.fixture()
def small(store, tmp_path_factory):
    """A small finished drive, measured once and read back from its own container."""
    folder = make_drive(tmp_path_factory.mktemp("drive"))
    assert facts.of_folder(folder) is not None
    facts.forget(memory_only=True)
    return folder


def read_back(folder: Path):
    """Every lap of a drive, from the store, building nothing."""
    entry = facts.of_folder(folder, build=False)
    assert entry is not None and entry.laps, f"{folder.name} read as no lap at all"
    return entry


def stored_container(folder: Path) -> Path:
    return facts.container_path(next(iter(facts.laps_of(folder).values())))


# ------------------------------------------------------------------------------------------------
# A read builds no point — the finding
# ------------------------------------------------------------------------------------------------


def test_a_read_builds_no_line_point(small) -> None:
    """260 reads of the pool paid for 1 978 432 points nothing had asked for."""
    entry = read_back(small)
    assert sum(one.line_points for one in entry.laps.values()) > 0, "the fixture stored no line"
    for number, one in entry.laps.items():
        assert one._line.built is False, f"lap {number} built its points while being read"
    assert facts._bytes_of(entry) > 0
    assert all(one._line.built is False for one in entry.laps.values()), \
        "the memory charge built the points it was only meant to count"


def test_an_empty_line_is_the_empty_line() -> None:
    """No positions stays no positions, at the one place a line is made (`§13 D1`)."""
    for line in (facts.Line.empty(), facts.Line.from_encoded(""), facts.Line.from_parts(None)):
        assert line.points == 0 and line.tuples() == () and line.encode() == ""
        assert line.arrays()[0].shape == (0,)
    assert facts.Line.from_encoded("").built is False


def test_a_drive_with_no_positions_has_no_line(store) -> None:
    """A SimHub window records no position: no line at all, and no integers either.

    Skipped where the machine carries no copy of the drive (`tests.real_drives` says where the copies
    are); the synthetic drive this file builds always records positions, so it cannot stand in here.
    """
    drive = real_drives.drive("2026-11-29_1437_automobi_nurburgring-2020-formula-hitech-gen1-model3")
    if not real_drives.here(drive):
        pytest.skip(f"the SimHub drive is in neither sessions/ nor .scratch/ here ({drive})")
    facts.set_directory(store)
    assert facts.of_folder(drive) is not None
    facts.forget(memory_only=True)
    for number, one in read_back(drive).laps.items():
        assert one.line == () and one.line_points == 0, f"lap {number} has a line it did not record"
        assert one.as_record()["line"] == ""
    facts.set_directory(None)


# ------------------------------------------------------------------------------------------------
# The points and the arrays are the record's own numbers
# ------------------------------------------------------------------------------------------------


def test_the_points_are_the_integers_the_record_holds(small) -> None:
    """`Facts.line` is `decode_line`'s exact sequence for the same stored integers."""
    entry = read_back(small)
    checked = 0
    for number, one in entry.laps.items():
        text = one.as_record()["line"]
        assert text, f"lap {number} stored no line"
        assert one.line == facts.decode_line(text), f"lap {number}: the points are not the record's"
        checked += 1
    assert checked == len(entry.laps)


def test_the_arrays_are_the_points_to_the_last_bit(small) -> None:
    """Three columns of `numpy` floats, the same numbers the tuples hold — no rounding anywhere."""
    entry = read_back(small)
    for number, one in entry.laps.items():
        points = one.line
        distances, xs, zs = one.line_arrays()
        assert len(distances) == len(xs) == len(zs) == len(points) == one.line_points
        assert list(zip(distances.tolist(), xs.tolist(), zs.tolist())) == list(points), \
            f"lap {number}: the arrays are not the points"


def test_a_drawing_caller_pays_the_arrays_and_not_the_tuples(small) -> None:
    """`line_arrays()` answers and the points stay unbuilt: 0.069 ms instead of 0.635 ms."""
    entry = read_back(small)
    for number, one in entry.laps.items():
        arrays = one.line_arrays()
        assert len(arrays[0]) == one.line_points
        assert one._line.built is False, \
            f"lap {number}: asking for the arrays built the points as well"


def test_the_25_km_lap_is_the_same_answer_lazily(big) -> None:
    """The size the release's number was measured at: 12 567 points of one lap, read and unchanged."""
    read = read_back(big)
    assert sum(one.line_points for one in read.laps.values()) > 12_000
    for number, one in read.laps.items():
        assert one._line.built is False, f"lap {number}"
        points = one.line
        text = one.as_record()["line"]
        assert points == facts.decode_line(text), f"lap {number}"
        distances, xs, zs = one.line_arrays()
        assert list(zip(distances.tolist(), xs.tolist(), zs.tolist())) == list(points)


# ------------------------------------------------------------------------------------------------
# A measurement keeps the points it measured; the store keeps the centimetres
# ------------------------------------------------------------------------------------------------


def test_a_measured_lap_keeps_the_points_it_measured(tmp_path_factory) -> None:
    """A fresh `measure()` answers its own points — rounding them to the store's centimetre would
    change what this build measures, so `Line.from_points` keeps them as they are."""
    folder = make_drive(tmp_path_factory.mktemp("measured"))
    number, path = sorted(facts.laps_of(folder).items())[0]
    measured = facts.measure(path, lap=number, declared_m=facts.declared_length(folder))
    assert measured is not None and measured.line
    assert measured._line.built is True                  # a measurement already has them
    assert measured.as_record()["line"] == facts.encode_line(measured.line)
    stored = facts.write(path, lap=number, declared_m=facts.declared_length(folder))
    assert stored is not None and stored.line
    facts.forget(memory_only=True)                       # and what a page reads back later
    from_store = facts.read(path, lap=number)
    assert from_store is not None and from_store._line.built is False
    assert len(from_store.line) == len(measured.line)
    for before, after in zip(measured.line, from_store.line):
        assert abs(before[0] - after[0]) <= 0.01, (before, after)      # centimetres, not metres
        assert abs(before[1] - after[1]) <= 0.005 + 1e-9, (before, after)
        assert abs(before[2] - after[2]) <= 0.005 + 1e-9, (before, after)


# ------------------------------------------------------------------------------------------------
# The store's own bytes, and the shape a caller sees
# ------------------------------------------------------------------------------------------------


def test_the_store_re_encodes_to_its_own_bytes(small) -> None:
    """`pack_facts(unpack_facts(payload))` is the same flags and the same bytes — a re-encoding.

    `unpack_facts` answers the line as integers now, so `pack_facts` has to accept them: a record read
    out of a container and written back (the migration, and another build's re-stamp) must not change
    shape.
    """
    container = stored_container(small)
    assert container.is_file()
    seen = 0
    for lap, (_stamp, payload) in factstore.load_all(container).items():
        flags, body = factstore.pack_facts(payload)
        again = factstore.unpack_facts(body, flags=flags)
        before, after = payload["line"], again["line"]
        assert isinstance(before, factstore.LineParts) and isinstance(after, factstore.LineParts), lap
        assert facts.Line.from_parts(before) == facts.Line.from_parts(after), f"lap {lap}: a different line"
        assert np.array_equal(before.steps, after.steps), f"lap {lap}: different integers"
        assert factstore.pack_facts(again) == (flags, body), f"lap {lap} does not re-encode to itself"
        seen += 1
    assert seen, "the container held no record"


def test_a_line_cannot_be_mistaken_for_its_points() -> None:
    """The wrong use is impossible, not silently different: a `Line` is not a sequence."""
    line = facts.Line.empty()
    for wrong in (lambda: len(line), lambda: list(line), lambda: line[0]):
        with pytest.raises(TypeError):
            wrong()
    assert line.tuples() == () and line.points == 0 and line.encode() == ""


def test_a_facts_answer_compares_as_it_always_did(small) -> None:
    """`Facts` is a frozen dataclass and tests compare two of them: `_line` compares by value."""
    first = read_back(small)
    facts.forget(memory_only=True)
    second = read_back(small)
    for number, one in first.laps.items():
        assert second.laps[number] == one, f"lap {number} answers as a different `Facts`"
        assert hash(second.laps[number]) == hash(one)
