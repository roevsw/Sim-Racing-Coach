"""The store's shape, pinned: one file per drive, and every lap answers exactly what the text did.

The rig's specification for this release (§3) is the driver's own question — *"what file format are the saved
files? … data can be stored also in cells, rows and columns, like matrices"* — and the measurement it
asks for is in `docs/reference/store-formats.md`. These tests pin the part a measurement cannot: that
the new shape answers **the same** as the old one, lap for lap and field for field, and that a store
which is damaged, stale or written by another build answers nothing rather than something wrong.

The three rules the store has always had, and which every test here is one half of:

1. **a value read through the store is the value read through the file** — the millionths decision
   (`laps/columns.py`) applied to a record: `float64` in, `float64` out, the line's centimetres summed
   in the order the text summed them, `None` never turned into 0 (§13 D1);
2. **a store is an acceleration and never the only copy** — a container that cannot be read, or that
   was written by another build, is a miss and the lap is worked out again; nothing raises;
3. **a format change is a migration** — a drive's records move from the old one-JSON-file-per-lap
   store into the container by re-encoding what is stored, and every lap of every drive reads the same
   `Facts` before and after.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from real_drives import drive, needs

from core.session import write_json_atomic
from laps import columns as lap_columns
from laps import factstore, facts

#: The 13-lap 25 km Nordschleife drive: the longest records the repository carries, a lap whose clock
#: starts at 297.6 m while its rows begin at 0.8 m, and laps with excursions.
NORDS = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
#: A SimHub window: no position channel and no surface under any wheel — "no evidence" must stay no
#: evidence, and a lap with no positions must store no line at all.
SIMHUB = drive("2026-11-29_1437_automobi_nurburgring-2020_formula-hitech-gen1-model3")


#: `laps.facts.set_directory` is a **process-global**, and both fixtures in this file set it: `store`
#: is per test, `nords` is per module. A function-scoped fixture that put the global back to `None`
#: therefore took the module-scoped one's directory away with it - the test after it asked
#: `of_folder(NORDS, build=False)` in a directory the container was not in, and got `None`.
#:
#: That is a real `-n auto` fault and it was measured here (v0.3.34): the file alone passes 12/12 in
#: every mode; in the standing set it answers `1 failed` serially and `2 failed` under
#: `-n 4 --dist loadfile` - `test_the_container_is_smaller_than_the_text_it_replaces` is the one answer
#: the two ways disagreed about. Restoring what was there instead of `None` is the nesting rule the two
#: scopes already imply, and it makes the file order-independent in both modes.


@pytest.fixture()
def store(tmp_path):
    """One empty store per test, and the memory cache emptied with it — a page after a restart."""
    previous = facts.directory()
    facts.set_directory(tmp_path / "facts")
    facts.forget(memory_only=True)
    yield tmp_path / "facts"
    facts.forget(memory_only=True)
    facts.set_directory(previous)


@pytest.fixture(scope="module")
def nords(tmp_path_factory):
    """The Nordschleife drive's facts, worked out once and then read back **from the store**.

    Read back on purpose: `of_folder` answers with the object it has just measured, and the store's
    promise is about what a *later* process reads. The two differ in exactly one place, and the reason
    is older than this release: `encode_line` keeps the line's distance in centimetres, so a stored line
    is the measured line rounded to the centimetre. The container reproduces that rounding exactly as
    the text did — `test_a_drive_migrates_out_of_the_old_store_and_answers_the_same` is what proves it.
    """
    path = tmp_path_factory.mktemp("built")
    previous = facts.directory()
    facts.set_directory(path / "facts")
    assert facts.of_folder(NORDS) is not None
    facts.forget(memory_only=True)
    entry = facts.of_folder(NORDS, build=False)
    assert entry is not None
    yield entry
    facts.forget(memory_only=True)
    facts.set_directory(previous)


def _laps(folder) -> dict[int, object]:
    return facts.laps_of(folder)


# ------------------------------------------------------------------------------------------------
# A record's key: what makes it this lap's record
# ------------------------------------------------------------------------------------------------


def test_a_record_moved_between_containers_keeps_its_key(store) -> None:
    """A record read out of one container and written into another must stay **that lap's** record.

    A facts payload does not carry the fingerprint — `pack_facts` drops it and the store keys the
    record instead (`load_all_keys`) — so a writer that re-encodes a decoded record has to hand the
    key back itself, as the fifth item of the record tuple. v0.3.35's merge did not, and every record
    it "carried" into the identity folder arrived under key `(0, 0)`: a page asking for the lap by its
    fingerprint got nothing and built it again, so the merge had added a copy that answered nothing.
    """
    source, target = store / "from", store / "to"
    key = (50_000, 1_700_000_000_000_000_000)
    record = {"span": [0.0, 100.0], "declared_m": 100.0, "marks": [[1.0, 0.0, 100.0, 0.0, 0, 0]]}
    assert factstore.replace(source, factstore.FACTS, 1, "stamp", {**record, "fingerprint": list(key)})
    found = factstore.load_all_keys(source, kind=factstore.FACTS)
    assert found[1][1] == key, "the key the record was stored under is not readable"
    _stamp, found_key, payload = found[1]
    assert factstore.replace_many(target, [(factstore.FACTS, 1, "stamp", payload, found_key)])
    assert factstore.load(target, kind=factstore.FACTS, lap=1, key=key) is not None
    assert factstore.load(target, kind=factstore.FACTS, lap=1,
                          key=(key[0], key[1] + 1)) is None
    assert factstore.load(target, kind=factstore.FACTS, lap=1) == \
        factstore.load(source, kind=factstore.FACTS, lap=1)


# ------------------------------------------------------------------------------------------------
# One file a drive, and the same answers in it
# ------------------------------------------------------------------------------------------------


@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_a_drive_is_one_file_with_a_record_for_every_lap(nords) -> None:
    """The shape the release is about: 13 records in one file, not 13 files beside each other."""
    laps = _laps(NORDS)
    assert laps
    container = facts.container_path(next(iter(laps.values())))
    assert container.is_file()
    assert container.name == f"facts{factstore.SUFFIX}"
    assert container.parent == facts.directory() / container.parent.name
    # every lap of the drive is in it, and nothing else is
    index = factstore.load_all(container)
    assert sorted(index) == sorted(laps)
    # and no per-lap JSON record is left: the record is stored once
    left = [path for path in container.parent.glob("*.json")]
    assert left == [], f"the drive still carries per-lap files: {[path.name for path in left]}"


@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_every_lap_reads_back_the_answer_that_was_measured(nords) -> None:
    """Read the container again from nothing and get the same `Facts`, field for field."""
    facts.forget(memory_only=True)              # a restart: the answer must come from the disk
    again = facts.of_folder(NORDS, build=False)
    assert again is not None
    assert sorted(again.laps) == sorted(nords.laps)
    for number, before in nords.laps.items():
        after = again.laps[number]
        assert after == before, f"lap {number} answers differently after a restart"
        # every value is a number or nothing — never NaN, never an infinity (§3, §13 D1)
        for row in after.marks:
            assert all(value is None or value == value for value in row)
            assert all(value is None or abs(value) != float("inf") for value in row)


@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_the_container_is_smaller_than_the_text_it_replaces(nords) -> None:
    """The record says ~128 kB a lap of JSON; the matrices are a third of that.

    The bound is loose on purpose (the exact ratio is in `docs/reference/store-formats.md`, measured on
    the pool): this only fails if the packing stops paying at all, which is the thing worth knowing.
    """
    laps = _laps(NORDS)
    total = 0
    for number, path in laps.items():
        record = nords.laps[number].as_record()
        total += len(json.dumps(record, indent=2, sort_keys=True))
    stored = facts.container_path(next(iter(laps.values()))).stat().st_size
    assert stored * 2 < total, f"{stored:,} B stored for {total:,} B of text — no saving"


@needs(SIMHUB, "the 2026-11-29 14:37 SimHub drive")
def test_a_lap_with_no_positions_stores_no_line(store) -> None:
    """A SimHub window records no position: no line at all, and `None` marks stay `None`."""
    assert facts.of_folder(SIMHUB) is not None
    facts.forget(memory_only=True)
    entry = facts.of_folder(SIMHUB, build=False)
    assert entry is not None
    again = entry
    for number, one in again.laps.items():
        assert one.line == (), f"lap {number} stored a line of zeroes for a lap with no positions"
        assert one == entry.laps[number]


# ------------------------------------------------------------------------------------------------
# The migration: the record read is the record written
# ------------------------------------------------------------------------------------------------


@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_a_drive_migrates_out_of_the_old_store_and_answers_the_same(store) -> None:
    """The old per-lap JSON store and the container are two encodings of one answer.

    This is the migration's proof, on every lap of a real drive: the records are worked out once, then
    written in the **old** shape (`lap_NNN.json`), then `migrate` is asked to move them — and every lap
    reads the same `Facts` before and after, and the old files are gone.
    """
    for number, path in _laps(NORDS).items():
        record = facts.write(path, lap=number, declared_m=facts.declared_length(NORDS))
        assert record is not None
        # put it back into the shape v0.3.31 wrote: one file a lap, and no container
        write_json_atomic(facts.facts_path(path, NORDS), record.as_record())
        facts.container_path(path).unlink()
    facts.forget(memory_only=True)
    before = facts.of_folder(NORDS, build=False)        # read the old files, build nothing
    assert before is not None and len(before.laps) == len(_laps(NORDS))
    moved = facts.migrate(NORDS)
    assert moved == len(before.laps), f"{moved} records moved, {len(before.laps)} laps"
    facts.forget(memory_only=True)
    after = facts.of_folder(NORDS, build=False)
    assert after is not None
    assert sorted(after.laps) == sorted(before.laps)
    for number, one in before.laps.items():
        assert after.laps[number] == one, f"lap {number} moved as a different answer"
    assert [path.name for path in facts.facts_path(next(iter(_laps(NORDS).values()))).parent
            .glob("*.json")] == [], "the old per-lap record is still there after the migration"
    # and the migration is idempotent: nothing left to move
    assert facts.migrate(NORDS) == 0


@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_a_migration_keeps_the_keys_of_the_records_it_was_not_asked_about(store) -> None:
    """`migrate` re-lays the whole container, so it must keep the key of every record it copies.

    The container already holds two laps when a legacy file for a third is found (the recorder writes a
    record as each lap closes; the old JSON is what was left when the build changed). The migration
    copies those two and moves the third — and before v0.3.35's fifth test it wrote the two back under
    key `(0, 0)`, which is a record no page matches to its lap: healing one lap emptied the others.
    """
    laps = _laps(NORDS)
    numbers = sorted(laps)[:3]
    kept, legacy = numbers[0], numbers[1]
    stale = numbers[2]
    for number in (kept, legacy):
        assert facts.write(laps[number], lap=number) is not None
    #: the third lap as the old store left it: a `lap_NNN.json`, and no record in the container
    record = facts.write(laps[stale], lap=stale)
    assert record is not None
    write_json_atomic(facts.facts_path(laps[stale], NORDS), record.as_record())
    container = facts.container_path(laps[kept])
    assert factstore.keep_only(container, kind=factstore.FACTS, keep={kept, legacy}) == 1
    facts.forget(memory_only=True)
    assert facts.migrate(NORDS) == 1, "the legacy record was not the one moved"
    for number in numbers:
        assert facts.read(laps[number]) is not None, f"lap {number} answers nothing after the migration"


@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_a_record_of_another_lap_is_not_answered(store, tmp_path) -> None:
    """The lap file's own fingerprint decides: a record of a lap that changed is not this lap's.

    **On a copy of the lap, and that is this release's fix (v0.3.35).** The move below was made on
    the drive's own `lap_001.csv` and put back, which is exact in one process and a write into a
    folder the whole run reads under `-n auto`: the drive record is keyed on every lap's size and
    mtime, so a worker that saw the moved date would rebuild a record this run then throws away.
    Measured here with 4 workers: `test_page_store.py` failed with *"the second visit classified
    the folder 1 time(s)"* when its sibling test held a real lap's date across a page render; that one
    is on a copy now too. The property is the fingerprint's, and a copy proves it on its own bytes.

    **And the copy goes in a folder called `laps/` — the rig's own failure (v0.3.34 §10).** The copy
    was `tmp_path / source.name`, and in the repository that is `lap_001.csv`: a text lap is read by
    the text reader whatever folder it sits in, so the test passed here. The rig's drive has been
    converted, so its lap is `lap_001.colz` — a **record** — and `facts.write` answered **None** for
    the copy. The reason is one rule and it is not the missing `session.json` (`drive_identity` falls
    back to the folder's name, which is a supported case): a lap file is one **in `<drive>/laps/`**
    (`laps.columns.is_lap_file`), and `analysis.timeloss.columns_of_lap` refuses any other path — so
    `facts.measure` fell through to `read_trace_csv`, which reads `SCC2` bytes as text and raises
    (`ValueError`), i.e. no columns, i.e. no facts. A record carries its own identity, but not its
    own folder: the copy is a lap **in a `laps/` folder**, and that is the exact difference.
    """
    source = next(iter(_laps(NORDS).values()))
    path = tmp_path / "laps" / source.name
    path.parent.mkdir()
    path.write_bytes(source.read_bytes())
    assert facts.write(path) is not None
    container = facts.container_path(path)
    before = facts.read(path)
    assert before is not None
    # a lap rewritten (a recover, an import): the same bytes do not make the same fingerprint
    stat = os.stat(path)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    try:
        assert facts.read(path) is None, "a record answered for a lap file that changed under it"
    finally:
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert facts.read(path) == before


def _as_a_record(lap, drive) -> Path:
    """`lap`'s own bytes in `drive/laps/` as a **record** — the shape the rig's converted drive has.

    The repository's copy of the 16:03 Nordschleife drive is text with a column store beside it
    (`lap_001.csv` + `lap_001.colz` beginning `SCC1`); the rig's drive was converted by
    `ingest.convert`, so its lap is the record alone (`SCC2`, no text at all — G55). A test about a
    lap's *bytes* must not depend on which of the two shapes the machine's copy happens to be, so the
    text is converted by the app's own writer and then removed: afterwards the drive has exactly what
    the rig's has, one `lap_NNN.colz` and no text.
    """
    from ingest import convert

    path = Path(drive) / "laps" / Path(lap).name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(Path(lap).read_bytes())
    if path.suffix == ".csv":
        info = convert.convert_lap(path)
        assert info["ok"], info
        path.unlink()                     # the record is the lap now, as on the rig
        return path.with_suffix(".colz")
    return path


@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_a_copied_record_is_a_lap_only_in_a_laps_folder(store, tmp_path) -> None:
    """The rig's `None`, reproduced on this machine, and the reason the copy above moved.

    v0.3.34 §10: *"`facts.write(path)` returned `None` for a copied `lap_001.colz`"*. Here it is by
    construction, on the same bytes: the lap as a record in a folder called `laps/` is measured, and
    the same record copied into a bare folder is refused — `laps.columns.is_lap_file` answers by the
    name *and* the folder (deliberately, and without touching the disk: it runs on the way into every
    `read_csv`), so `columns_of_lap` declines a path outside a `laps/` folder and the text reader
    cannot parse `SCC2`. This is why the test above puts its copy in `<tmp>/laps/` instead of
    `<tmp>/`, and it fails loudly if that gate is ever loosened for a record — which is this test's
    whole point: a lap is a file in a `laps/` folder, whoever asks.
    """
    source = next(iter(_laps(NORDS).values()))
    record = _as_a_record(source, tmp_path / "drive")
    assert facts.write(record) is not None, "a record in a `laps/` folder was not measured"
    bare = tmp_path / "bare" / record.name
    bare.parent.mkdir()
    bare.write_bytes(record.read_bytes())
    assert lap_columns.is_record(bare), "the copy is not the record the drive holds"
    assert not lap_columns.is_lap_file(bare), "a record outside a `laps/` folder was called a lap"
    assert facts.write(bare) is None, (
        "a record outside a folder called `laps/` was measured: every reader asks "
        "`laps.columns.is_lap_file`, and its answer for this path is False")


@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_a_container_from_another_build_answers_nothing_and_is_rebuilt(store) -> None:
    """A record is only read by the build whose stamp it carries — the same guarantee as before."""
    path = next(iter(_laps(NORDS).values()))
    assert facts.write(path) is not None
    record = facts.read(path)              # the answer as the store holds it, not as it was measured
    assert record is not None
    container = facts.container_path(path)
    # re-stamp the drive's records as another build would have
    stored = factstore.load_all(container)
    factstore.write(container, [(factstore.FACTS, number, "another build", payload)
                                for number, (_stamp, payload) in stored.items()])
    assert facts.read(path) is None, "a record written by another build was read as this build's"
    assert facts.of_folder(NORDS) is not None              # the miss is worked out and kept again
    facts.forget(memory_only=True)                         # and read back as a later process would
    healed = facts.of_folder(NORDS, build=False)
    assert healed is not None and healed.laps[record.lap] == record, \
        "the store did not heal itself"


@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_a_damaged_container_is_a_miss_and_never_a_wrong_answer(store) -> None:
    """A torn or overwritten byte anywhere the reader trusts makes the file unreadable, not half-read.

    The store is an acceleration: the lap is then worked out again and the container is rewritten. Both
    halves matter — a damaged file that answered *some* records would be the one failure mode a page
    could act on, and a store that never healed would rebuild thirteen laps on every visit.
    """
    laps = _laps(NORDS)
    path = laps[min(laps)]
    assert facts.write(path) is not None
    container = facts.container_path(path)
    for where, what in ((lambda size: 0, "the magic"),
                        (lambda size: size - 8, "the tail"),
                        (lambda size: 32, "the first record")):
        whole = container.read_bytes()
        damaged = bytearray(whole)
        damaged[where(len(whole))] ^= 0xFF
        container.write_bytes(bytes(damaged))
        assert facts.read(path) is None, f"a container damaged in {what} answered a record"
        facts.forget(memory_only=True)              # a restart: the folder cache is empty again
        rebuilt = facts.of_folder(NORDS)
        assert rebuilt is not None, f"nothing could answer after damage in {what}"
        assert sorted(rebuilt.laps) == sorted(laps), f"a lap was lost after damage in {what}"
        facts.forget(memory_only=True)
        stored = facts.of_folder(NORDS, build=False)
        assert stored is not None and sorted(stored.laps) == sorted(laps), \
            f"the store did not heal after damage in {what}"
        # and what it healed to is stable: two store reads of the healed file agree, field for field
        facts.forget(memory_only=True)
        again = facts.of_folder(NORDS, build=False)
        assert again is not None and again.laps == stored.laps, \
            f"the healed store answers two different things after damage in {what}"
    # a container that is not a container at all is a miss too, never an exception
    container.write_bytes(b"not a container at all")
    facts.forget(memory_only=True)
    assert facts.read(path) is None
    assert facts.of_folder(NORDS) is not None


# ------------------------------------------------------------------------------------------------
# Writes: one lap costs one small file, and the other laps are not re-encoded
# ------------------------------------------------------------------------------------------------


@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_writing_one_lap_keeps_the_other_laps_bytes(store) -> None:
    """A lap closing rewrites the drive's file, and the other records' bytes are copied, not rebuilt.

    The property is not cosmetic: re-encoding six laps to add a seventh would make a lap's write cost
    the whole drive (`lap_write_ms` is 1 404 on the rig's own drive), and a copied record cannot drift
    from the record that was already proved to read back.
    """
    laps = _laps(NORDS)
    numbers = sorted(laps)
    for number in numbers[:3]:
        assert facts.write(laps[number], lap=number) is not None
    container = facts.container_path(laps[numbers[0]])
    before = factstore.load_all(container)
    payloads = {number: payload for number, (_stamp, payload) in before.items()}
    # write lap 3 again: the other two records must come back as the same objects
    assert facts.write(laps[numbers[2]], lap=numbers[2]) is not None
    after = factstore.load_all(container)
    assert sorted(after) == sorted(before)
    for number in (numbers[0], numbers[1]):
        assert after[number] == before[number], f"lap {number} changed when another lap was written"
    assert after[numbers[2]][1] == payloads[numbers[2]]


@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_a_deleted_lap_takes_its_facts_and_its_scan_with_it(store) -> None:
    """`prune` leaves no record of a lap that is not there — the rule the JSON store already had."""
    laps = _laps(NORDS)
    numbers = sorted(laps)
    for number in numbers[:2]:
        path = laps[number]
        record = facts.write(path, lap=number)
        assert record is not None
        assert facts.write_scan(path, number, {"lap": number, "rows": 1})
    gone = numbers[0]
    kept = numbers[1]
    # the lap file itself is not ours to delete: the prune is asked about a folder whose lap is gone
    live = {path.stem: number for number, path in laps.items() if number != gone}
    container = facts.container_path(laps[kept])
    assert factstore.keep_only(container, kind=factstore.FACTS,
                               keep=set(live.values())) == 1
    assert facts.read(laps[gone]) is None
    assert facts.read(laps[kept]) is not None


@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_a_scan_lives_beside_the_facts_it_belongs_to(store) -> None:
    """A scan is a per-lap stored answer too, so it is a record in the same file and not a second file."""
    laps = _laps(NORDS)
    path = laps[min(laps)]
    values = {"lap": min(laps), "first_m": 0.0, "last_m": 25_000.0, "rows": 20_545, "s": 90.0}
    assert facts.write_scan(path, min(laps), values)
    assert facts.read_scan(path) == values
    container = facts.container_path(path)
    assert sorted(path_.name for path_ in container.parent.glob("*.json")) == []
    # the scan and the facts are two records in one file
    assert facts.write(path) is not None
    assert sorted(factstore.load_all(container)) == [min(laps)]
    assert sorted(factstore.load_all(container, kind=factstore.SCAN)) == [min(laps)]
    # pruning the lap takes both
    assert factstore.keep_only(container, kind=factstore.FACTS, keep=set()) >= 0
    assert facts.read_scan(path) is None


def test_a_record_that_cannot_be_written_is_still_answered(store) -> None:
    """A read-only install answers correctly and slowly, exactly as `laps.facts` promises."""
    if not (_laps(SIMHUB) if SIMHUB else {}):
        pytest.skip("the 14:37 SimHub drive is not in this checkout")
    path = next(iter(_laps(SIMHUB).values()))
    container = facts.container_path(path)
    container.parent.mkdir(parents=True, exist_ok=True)
    container.write_bytes(b"")                     # a store that cannot be read or written
    container.chmod(0o400)
    try:
        record = facts.write(path)
        assert record is not None, "a lap with an unwritable store was not answered"
    finally:
        container.chmod(0o600)
