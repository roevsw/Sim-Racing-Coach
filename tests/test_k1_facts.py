"""K1 — a lap's facts say exactly what the project's own readers say, and a page can read them.

The rig's analysis (2026-12-03 §3 B) is blunt about where a page's time goes: *a page's work is done
when the page is viewed instead of when the lap is saved*. One Nordschleife lap is 11.9 MB of text and
20 545 rows, and five readers parse it again for every question — the lap's type, its validity, its
200 m sector times, where it left the road, and its line. Every one of those is a property of a lap
that has finished being written and can never change, so `laps.facts` works them out once, next to the
lap file, and every page after that reads a small JSON record.

That is only worth anything if the records say the **same thing** the readers say. These tests pin it
on the drives this machine carries, against the readers themselves and not against a number typed in:

* each lap's 200 m sector times are the cells `analysis.series.colour_grid_series` measures — the grid
  the Session tab draws and the ideal lap is built from (and the laps/cells it leaves out are the same
  ones: a lap under 95 per cent of the track, a lap that stops inside a sector);
* each lap's excursion spans are exactly the spans `analysis.offtrack` (through `drivable.Evidence`)
  reports, per lap;
* the drivable rule's rule (a) — did the lap leave the road in this sector or its run-in — answers with
  the same `ok`/`why`/`gap_m`/`speed_kmh`/`known` for **every sector of every lap**;
* the state at every distance a sector bound can name (a 200 m multiple, the folder's length exact and
  rounded to the decimetre the page prints) is the same point on the track, to the last bit — so the
  join rule, which compares two of those points, gets the same two points it always got;
* every join of every pair of laps at every boundary is the same verdict — 21 294 of them on the 16:03
  Nordschleife drive;
* and `analysis.drivable.evidence(folder)`, which is what a page asks, is now served from the facts:
  it opens no lap file at all when the records exist, where it used to parse nine columns of every lap
  and run the surface detector (3.1 s for the 13-lap 25 km drive, and the whole 4.5 s that the ideal's
  first page paid).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from real_drives import drive, needs

from analysis import drivable, series, theory
from base_theory import rows_evidence
from laps import facts

#: The 13-lap 25 km Nordschleife drive: 127 micro-sectors, a crash and a restart, one recording that
#: jumps (`suspect`), and a lap whose clock starts at 297.6 m while its rows begin at 0.8 m — the case
#: that made the first version of this store answer 228 m away from where the car was.
NORDS = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
#: A SimHub window: no surface under any wheel and no position — "no evidence" must stay no evidence.
SIMHUB = drive("2026-11-29_1437_automobi_nurburgring-2020_formula-hitech-gen1-model3")
SECTOR_M = 200.0


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    """One store for the module, built once: the facts of a 25 km lap are 0.3 s each."""
    path = tmp_path_factory.mktemp("store")
    theory.set_store_directory(path)      # the facts follow: <store>/../facts
    yield path
    theory.forget()
    theory.set_store_directory(None)


@pytest.fixture(autouse=True)
def fresh(store):
    """Every test asks with nothing in memory — a page after a restart — and the records on disk."""
    theory.forget(memory_only=True)
    series.clear_cache()
    yield
    theory.forget(memory_only=True)
    series.clear_cache()


def _length(entry) -> float:
    return entry.length_m


def _bounds(entry) -> list[float]:
    length = _length(entry)
    count = max(1, int(-(-length // SECTOR_M)))
    return [min(length, index * SECTOR_M) for index in range(count + 1)]


def _same(a, b) -> bool:
    """Equal, with `None` and NaN both meaning *the recording states no number* (§13 D1).

    A SimHub window records no position, so `drivable.Evidence.state` carries NaN where there is no
    x/z. The facts store that as nothing — the project's rule is that a missing value is empty and its
    JSON carries no NaN — and the rule reads a missing position as "no gap known", which is the same
    verdict (`ok`, `known`) as a NaN gap that no page could print.
    """
    missing = (None, float("nan"))
    a_missing = a is None or (isinstance(a, float) and a != a)
    b_missing = b is None or (isinstance(b, float) and b != b)
    if a_missing or b_missing:
        return a_missing and b_missing
    return a == b


def _near(a, b, tolerance: float = 1e-9) -> bool:
    """The same number to a relative `tolerance` — the interpolation between two marks, not on one."""
    if _same(a, b):
        return True
    if a is None or b is None:
        return False
    return abs(a - b) <= tolerance * max(1.0, abs(a), abs(b))


def _verdict_same(left: drivable.Verdict, right: drivable.Verdict) -> bool:
    return (left.ok == right.ok and left.why == right.why and left.known == right.known
            and _same(left.gap_m, right.gap_m) and _same(left.speed_kmh, right.speed_kmh))


# ------------------------------------------------------------------------------------ the facts' claims
@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_each_lap_s_sector_times_are_the_colour_grid_s_cells() -> None:
    """Every cell the grid measures, the facts measure the same — and they leave out the same cells.

    The grid is what the Session tab prints and what the ideal lap is built from, so a second
    measurement that disagreed with it by a thousandth would make the ideal and the purple cells
    disagree about the same corner. `colour_grid_series` measures a cell from `t_s` at the sector
    bounds and reports the bounds rounded to a decimetre; the facts keep the clock at both roundings.
    """
    folder = Path(NORDS)
    entry = facts.of_folder(folder)
    assert entry is not None
    grid = series.colour_grid_series(folder)
    assert grid.available
    # the grid's *bounds* are `analysis.series.Session.length_m` (the declared length to a
    # millimetre); `meta["track_length_m"]` is the same number as the page prints it, to a decimetre,
    # and a sector measured from that one is 1e-5 s different on this drive's last sector
    length = series.load(folder).length_m
    assert length == entry.length_m, f"the facts' length {entry.length_m} is not the grid's {length}"
    count = int(grid.meta["sectors"])
    cells = {(int(cell["lap"]), int(cell["sector"])): cell for cell in grid.marks}
    measured = [trace for trace in series.load(folder).ordered()
                if trace.span_m >= 0.95 * length]

    compared = 0
    wanted: set[tuple[int, int]] = set()
    for trace in measured:
        one = entry.laps.get(trace.number)
        assert one is not None, f"lap {trace.number} has no facts"
        for index in range(count):
            lo, hi = min(length, index * SECTOR_M), min(length, (index + 1) * SECTOR_M)
            start, end = one.start_m, one.end_m
            if hi < start or lo > end or start > lo + theory.PARTIAL_M or end < hi - theory.PARTIAL_M:
                continue                        # the grid leaves this cell out, and so must the facts
            wanted.add((trace.number, index + 1))
            cell = cells[(trace.number, index + 1)]
            assert cell["time_s"] is not None, (
                f"the grid measured lap {trace.number} sector {index + 1} and the facts did not")
            mine = one.time_at(min(hi, end)) - one.time_at(max(lo, start))
            assert round(mine, 4) == pytest.approx(float(cell["time_s"]), abs=5e-5), (
                f"lap {trace.number} sector {index + 1}: facts {mine:.6f} s, grid {cell['time_s']}")
            compared += 1
    assert compared > 100, f"only {compared} cells compared: the drive is not the one this test wants"
    # the cells the grid *times* but the ideal may not use are exactly the ones this test did not ask
    # for: the grid clamps a lap's first cell to where its clock starts (`drivable._Grid.usable` is
    # what refuses those, and the facts apply the same rule when they build the candidate cells)
    timed = {(lap, sector) for (lap, sector), cell in cells.items() if cell["time_s"] is not None}
    assert wanted <= timed, f"the facts measured a cell the grid has no time for: {sorted(wanted - timed)}"


@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_each_lap_s_excursions_are_the_detector_s_own_spans() -> None:
    """The off-road spans a stored lap carries are the spans `analysis.offtrack` reports for it."""
    folder = Path(NORDS)
    entry = facts.of_folder(folder)
    live = rows_evidence(folder)
    assert entry is not None and live is not None
    assert sorted(entry.laps) == sorted(live.excursions), "the two readers do not agree on the laps"
    for number in sorted(entry.laps):
        mine = tuple(entry.laps[number].excursions or ())
        assert mine == tuple(live.excursions[number]), (
            f"lap {number}: facts {mine}, the detector {live.excursions[number]}")
    assert any(entry.laps[number].excursions for number in entry.laps), (
        "this drive has no excursion at all: the test would pass on empty lists")


@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_rule_a_answers_identically_on_every_sector_of_every_lap() -> None:
    """`left_road` — did the lap leave the road here or in the run-in — from the stored spans."""
    folder = Path(NORDS)
    entry = facts.of_folder(folder)
    live = rows_evidence(folder)
    assert entry is not None and live is not None
    bounds = _bounds(entry)
    refused = 0
    for number in sorted(entry.laps):
        for index in range(len(bounds) - 1):
            lo, hi = bounds[index], bounds[index + 1]
            mine = entry.left_road(number, lo, hi)
            theirs = live.left_road(number, lo, hi)
            assert _verdict_same(mine, theirs), (
                f"lap {number} sector {index + 1}: facts {mine}, the rule {theirs}")
            refused += 0 if mine.ok else 1
    assert refused, "no sector of this drive was refused: the test proves nothing about the words"


@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_the_state_at_every_sector_bound_is_the_rule_s_own_state() -> None:
    """Every distance a sector bound names — exact and as the page rounds it — is the same point."""
    folder = Path(NORDS)
    entry = facts.of_folder(folder)
    live = rows_evidence(folder)
    assert entry is not None and live is not None
    bounds = _bounds(entry)
    length = _length(entry)
    compared = 0
    for number in sorted(entry.laps):
        one = entry.laps[number]
        # every distance a sector bound can name, capped the way `analysis.theory` caps it — and the
        # three the folder's length is printed as, plus two metres past the lap's own end (the rule
        # clamps there, and a recording with several rows at one distance clamps to the *last* one)
        points = {min(at, one.end_m) for at in bounds}
        points |= {length, round(length, 3), round(length, 1), one.end_m, one.end_m + 2.0}
        for at in points:
            for distance in (at, round(at, 1)):
                mine = entry.state(number, distance)
                theirs = live.state(number, distance)
                assert (mine is None) == (theirs is None), (
                    f"lap {number} at {distance}: facts {mine}, the rule {theirs}")
                if mine is None:
                    continue
                on_lattice = any(mark[0] == distance for mark in one.marks)
                for field in ("x_m", "z_m", "speed_kmh"):
                    near = _near(getattr(mine, field), getattr(theirs, field))
                    exact = _same(getattr(mine, field), getattr(theirs, field))
                    assert exact if on_lattice else near, (
                        f"lap {number} at {distance} {field}: {getattr(mine, field)} "
                        f"vs {getattr(theirs, field)}{'' if on_lattice else ' (between marks)'}")
                compared += 1
    assert compared > 500, f"only {compared} states compared"


@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_every_join_of_every_pair_of_laps_is_the_same_verdict() -> None:
    """Rule (b) compares two states at a boundary: with the same states it must say the same thing."""
    folder = Path(NORDS)
    entry = facts.of_folder(folder)
    live = rows_evidence(folder)
    assert entry is not None and live is not None
    bounds = _bounds(entry)
    numbers = sorted(entry.laps)
    joins = 0
    refused = 0
    for index in range(len(bounds) - 2):
        at = bounds[index + 1]
        for left in numbers:
            exit_mine, exit_theirs = entry.state(left, at), live.state(left, at)
            for right in numbers:
                mine = drivable.join(exit_mine, entry.state(right, at))
                theirs = drivable.join(exit_theirs, live.state(right, at))
                assert _verdict_same(mine, theirs), (
                    f"join {left}->{right} at {at}: facts {mine}, the rule {theirs}")
                joins += 1
                refused += 0 if mine.ok else 1
    assert joins > 1000, f"only {joins} joins compared"
    assert refused, "no join in this drive was refused: the test proves nothing about the words"


@needs(SIMHUB, "the 2026-11-29 14:37 SimHub Nordschleife drive")
def test_a_window_with_no_positions_refuses_nothing_and_states_no_gap() -> None:
    """A SimHub window records no surface and no position: no evidence is not evidence.

    It is the case where NaN meets None. `Evidence.state` answers NaN for a position the file does not
    carry; the facts store that as nothing, and the join then knows no gap instead of a NaN one — the
    same `ok`, the same `known`, the same words, and no number a page could print as `nan`.
    """
    folder = Path(SIMHUB)
    entry = facts.of_folder(folder)
    live = rows_evidence(folder)
    assert entry is not None and live is not None
    bounds = _bounds(entry)
    for number in sorted(entry.laps):
        assert not (entry.laps[number].excursions or ()), "the window recorded a surface it cannot"
        for index in range(len(bounds) - 1):
            assert entry.left_road(number, bounds[index], bounds[index + 1]).ok
    left, right = sorted(entry.laps)[:2]
    for index in range(len(bounds) - 2):
        at = bounds[index + 1]
        mine = drivable.join(entry.state(left, at), entry.state(right, at))
        theirs = drivable.join(live.state(left, at), live.state(right, at))
        assert _verdict_same(mine, theirs), f"at {at}: facts {mine}, the rule {theirs}"
        assert mine.gap_m is None, "a window that records no position cannot state a gap in metres"


# ------------------------------------------------------------------------- the evidence a page asks for
@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_the_evidence_is_served_from_the_facts_and_opens_no_lap_file(monkeypatch) -> None:
    """`drivable.evidence(folder)` — what every page of G48 asks — reads records, not lap files.

    The number this replaces, measured on this machine: 3.1 s for this drive's 13 laps, because the
    nine columns of every lap were parsed and `analysis.offtrack` run over them, on every cold page.
    """
    folder = Path(NORDS)
    live = rows_evidence(folder)                    # the row measurement, to compare against
    assert live is not None
    opened: list[Path] = []
    real = Path.open

    def counted(self, *args, **kwargs):
        opened.append(Path(self))
        return real(self, *args, **kwargs)

    # v0.3.24: the facts are keyed on a fingerprint of the code that decides them, so a build that
    # changed that code rebuilds them once — from the lap files, legitimately. Warm the store first,
    # then the property this test is about ("the evidence reads records, not lap files") holds.
    warmed = facts.of_folder(folder)
    assert warmed is not None
    monkeypatch.setattr(Path, "open", counted)
    drivable.forget()
    series._COLUMN_CACHE.clear()
    opened.clear()
    started = time.perf_counter()
    here = drivable.evidence(folder)
    spent = time.perf_counter() - started
    assert here is not None
    lap_opens = [path for path in opened if path.parent.name == "laps" and path.suffix == ".csv"]
    assert lap_opens == [], f"serving the evidence opened {len(lap_opens)} lap files: {lap_opens[:3]}"
    assert spent < 0.5, f"the evidence of a 13-lap 25 km drive took {spent:.2f} s"

    assert sorted(here.excursions) == sorted(live.excursions)
    for number in sorted(here.excursions):
        assert here.excursions[number] == live.excursions[number]
    # and a state *between* the marks is read from that lap's file the first time it is asked, exactly
    # as before — the page cursor over an arbitrary distance never changes its answer
    halfway = 3_000.7
    opened.clear()
    mine = here.state(1, halfway)
    assert mine == live.state(1, halfway)
    # v0.3.24: a lap is one file — its record (`lap_001.colz`) on a drive this build recorded, its
    # text before that — and the store the record answers through may be read beside it. What must
    # not happen is a second *lap*: every file opened here belongs to lap 1.
    assert opened and {path.stem for path in opened} == {"lap_001"}, (
        f"a state between the marks should read that one lap, not {[p.name for p in opened]}")
    opened.clear()
    assert here.state(1, halfway) == live.state(1, halfway)
    assert opened == [], "the same question read the lap twice"


@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_the_line_round_trips_to_half_a_centimetre() -> None:
    """What a page draws: the line is stored at 2 m in centimetres, and reads back where it was."""
    folder = Path(NORDS)
    entry = facts.of_folder(folder)
    assert entry is not None
    points = [(0.0, -1.23456, 7.65432)] + [(2.0 * index, 100.0 - index * 0.31, -50.0 + index * 0.77)
                                           for index in range(1, 500)]
    back = facts.decode_line(facts.encode_line(points))
    assert len(back) == len(points)
    for before, after in zip(points, back):
        assert abs(before[0] - after[0]) <= 5e-3
        assert abs(before[1] - after[1]) <= 5e-3
        assert abs(before[2] - after[2]) <= 5e-3
    for number, one in sorted(entry.laps.items()):
        if not one.line:
            continue
        # G45 (rig 2026-12-03): a lap's line is the stretch **that lap** covers, one point every 2 m,
        # so how many points it holds is the lap's own length — not a property of the store. The rig
        # read 445 points on 16:03-2's lap 17, which is the 27.98 s in-lap, and this test called it a
        # defect because its own 13-lap copy of that drive has no such lap. What is true of every lap
        # is the spacing and the reach: the line starts where the lap does and steps 2 m (the last
        # point may sit on the lap's own last row, closer than 2 m).
        reach = one.line[-1][0] - one.line[0][0]
        assert len(one.line) >= max(2, int(reach / facts.LINE_STEP_M)), (
            f"lap {number} covers {reach:.0f} m and stores {len(one.line)} line points")
        spacing = [round(one.line[index + 1][0] - one.line[index][0], 6)
                   for index in range(len(one.line) - 1)]
        assert all(abs(step - facts.LINE_STEP_M) <= 1e-6 for step in spacing[:-1]), (
            f"lap {number}'s line is not at a 2 m spacing: {sorted(set(spacing))}")
        assert 0.0 < spacing[-1] <= facts.LINE_STEP_M, (
            f"lap {number}'s last step is {spacing[-1]} m")


@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_pointing_the_store_elsewhere_leaves_the_records_that_are_there(tmp_path) -> None:
    """`set_directory` drops the memory, not the disk: a folder it is pointed at survives.

    A finding of v0.3.33, verified in `laps/facts.py`: `set_directory` called `forget()`, which unlinks
    every `*.json` and `*.scb` under `directory()` — and `directory()` is already the **new** path when
    that runs. A caller who re-points the store wants a different store, not an empty one; the only thing
    that must not outlive the switch is the in-memory cache (a record read from folder A would otherwise
    answer for folder B, since the key is the lap file's own bytes).
    """
    directory = tmp_path / "store" / "facts"
    directory.mkdir(parents=True)
    record = directory / "facts.scb"
    record.write_bytes(b"a store that must survive the switch")
    before = facts.directory()
    try:
        facts.set_directory(directory)
        assert facts.directory() == directory
        assert record.is_file(), "pointing the store at a folder deleted the records in it"
        assert record.read_bytes() == b"a store that must survive the switch"
    finally:
        facts.set_directory(before)
    assert record.is_file(), "putting the store back deleted the other folder's records"


def test_a_drive_record_survives_more_drives_than_any_cap(tmp_path) -> None:
    """No cap on the disk: 120 drives keep 120 records (v0.3.34, the rig's warm-up that never ended).

    The rig has 93 drives with laps and `DRIVE_RECORDS` was 64, so every sweep wrote 29 records and
    deleted 29 others, and the next start redid exactly those: 62 min after an install, ~27 min on
    every start after. A drive's record belongs to the drive; a bound belongs on memory, which
    `core.memory` already holds.

    **Counted in a store of this test's own (v0.3.35).** It used to count `_drive.json` under
    whatever `facts.directory()` was, which on `-n auto` is the worker's root shared by the half of
    the suite that worker happens to have run: measured with 4 workers, *"129 record(s) for 120
    drives — a cap is deleting what the sweep writes"* — nothing had deleted anything; nine records
    of other tests were in the count, and the failure named the app's cap for it. The property is
    about **these** 120 drives.
    """
    previous = facts.directory()
    try:
        facts.set_directory(tmp_path / "facts")
        folders = []
        for index in range(120):
            folder = tmp_path / f"2026-01-01_0000_ams2_ring-{index:03d}_f-hit-g1"
            folder.mkdir(parents=True)
            (folder / "session.json").write_text('{"game": "ams2", "track": "Ring"}', encoding="utf-8")
            assert facts.write_drive(folder, {"kind": "test", "laps": []}) is True, folder
            folders.append(folder)
        kept = sorted(facts.directory().glob("*/_drive.json"))
        assert len(kept) == len(folders), (
            f"{len(kept)} record(s) for {len(folders)} drives — a cap is deleting what the sweep "
            f"writes, or another test's records are in this count")
        for folder in folders:
            assert facts.read_drive(folder) is not None, f"no record for {folder.name}"
    finally:
        facts.set_directory(previous)


def test_a_record_is_a_few_kilobytes_a_lap_and_never_carries_nan() -> None:
    """The store's other promise: small, JSON, and never the token the project forbids (§3, §13 D1)."""
    folder = Path(NORDS)
    entry = facts.of_folder(folder)
    assert entry is not None
    # the lap *is* `laps/lap_NNN.colz` on a converted drive and `laps/lap_NNN.csv` before that;
    # `facts.laps_of` is the one rule for both, so this does not name the text and then meet a record
    # (rig check 2026-12-05 §10: it did, and `fingerprint` of a missing .csv was None)
    laps = facts.laps_of(folder)
    assert sorted(laps) == sorted(entry.laps)
    # v0.3.32: a drive's records live in one container (`laps/factstore.py`), not one JSON file a
    # lap, so what this test pins is the record's **content**: a few kB a lap, this lap's fingerprint,
    # and not one NaN — read back through the store's own reader, which is what a page reads.
    container = facts.container_path(laps[min(laps)])
    assert container.is_file(), f"the drive has no store at {container}"
    from laps import factstore

    assert sorted(factstore.load_all(container)) == sorted(entry.laps)
    for number in sorted(entry.laps):
        # the lap file's own fingerprint is in the record: a record asked for with the wrong one is not
        # this lap's, which is the property the JSON record's `fingerprint` field used to carry
        key = facts.fingerprint(laps[number])
        assert factstore.load(container, lap=number, key=key) is not None
        assert factstore.load(container, lap=number,
                              key=(key[0], key[1] + 1)) is None
        one = entry.laps[number]
        for row in one.marks:
            for value in row:
                assert value is None or value == value, f"lap {number} carries a NaN mark"
                assert value is None or abs(value) != float("inf"), f"lap {number} carries an infinity"
        assert one.line == () or len(one.line) > 1
    # a few kB a lap: the whole drive's store, over its laps, is well under 400 kB each
    assert container.stat().st_size < 400_000 * max(len(entry.laps), 1), \
        f"{container.stat().st_size:,} B for {len(entry.laps)} laps — not a few kB a lap"
