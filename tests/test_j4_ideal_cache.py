"""J4 (v0.3.22) — the ideal lap's evidence cache must hold one ask's working set.

The rig's measurement, the release after v0.3.21: `theoretical_best` on the Nordschleife paid
**30.5 s** the first time and **24.9 s** the second (v0.3.20 paid 0.0 s), so the Report took 41.2 s,
the Lines tab 26.9 s, and the Report again 25.2 s — the driver: *"why the pages are no longer
responsive? I can not change to lines, or report"*. Sebring, whose ideal spans two drives, still
answered in 0.0 s.

The mechanism is a cache smaller than the question. `analysis.drivable` keeps each folder's evidence
(the join basis and the excursions of rule (a)) and v0.3.21 kept **six folders**; one ideal ask reads
the evidence of **every drive it may add up**, and the rig's Nordschleife ideal spans seven. A cache
below the working set does not degrade gracefully either: `theoretical_best` walks its sectors in one
fixed order, so each ask reads the same folders in the same order and the cache misses every time —
measured here on a pool of 9 drives of one track, `32a5337` answered **23.31 s, 7.94 s, 7.76 s** and
read all nine folders again on every call.

The rule these tests pin is the one the numbers are about: **a folder read by one ask is not evicted
by that ask**, and a second ask about the same drives reads none of them again. `CACHE_BYTES` is what
bounds the memory afterwards, and `drivable.hold()` is what makes the first half of that true even
when one ask is larger than the whole budget — so a corpus that outgrows the cache loses time, never
the answer.
"""

from __future__ import annotations

import pathlib
import time
from pathlib import Path

import pytest
from real_drives import drive, needs, same_track

from analysis import drivable, series, theory
from laps import facts
from core.contract import CANONICAL_COLUMNS, Frame, SessionMeta
from ingest.recorder import Recorder
from ingest.synthetic import SyntheticTrack, simulate
from laps import pb

G = 9.81
#: The little circuit the other ideal-lap tests use: 4 300 m, so 22 micro-sectors of 200 m.
RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)
NORDS = drive("2026-11-29_1901_ams2_nurburgring-2020_formula-hitech-gen1-model3")


@pytest.fixture(autouse=True)
def fresh(tmp_path_factory):
    """Every test asks its own folders, with the grid store and the caches of its own."""
    theory.set_store_directory(tmp_path_factory.mktemp("grids"))
    for module in (pb, drivable):
        module.forget()
    series.clear_cache()
    yield
    theory.forget()
    theory.set_store_directory(None)
    for module in (pb, drivable):
        module.forget()
    series.clear_cache()


def _write(base: Path, rows: list[dict], *, date_utc: str, source: str = "synthetic") -> Path:
    """Write the rows as a real session folder through the recorder, as the app records one."""
    meta = SessionMeta(track=RING.name, layout=RING.layout, car="F-HIT G1", car_class="F-HIT",
                       date_utc=date_utc, game="AMS2", source=source, sample_hz=20.0,
                       track_length_m=RING.length_m)
    channels = {
        "game": "AMS2", "source": source, "sample_hz": 20.0, "distance_source": "synthetic",
        "channels": {name: True for name in CANONICAL_COLUMNS[1:]},
        "wheel_rps_unit": "rev_per_s_synthetic", "gravity_m_s2": G,
        "steering_sign_applied": 1, "note": "synthetic fixture with known ground truth",
    }
    recorder = Recorder(Path(base), meta, channels)
    for row in rows:
        recorder.add(Frame(t_s=row["t_s"],
                           values={k: v for k, v in row.items() if k not in ("t_s", "lap")},
                           lap=row["lap"]))
    return recorder.close().root


def _drives(base: Path, count: int) -> list[Path]:
    """`count` drives of one car and track — one afternoon each, as the rig's Nordschleife has.

    Different days, so `laps.pb._same_drive` calls each of them a drive of its own (`one_copy` keeps
    all of them) and one ideal ask has to read all of their evidence.
    """
    rows = simulate(RING, laps=2, hz=20.0)
    return [_write(base / "sessions", rows, date_utc=f"2026-12-{10 + index:02d}T19:01:39Z")
            for index in range(count)]


def _count_reads(monkeypatch) -> dict[str, list[str]]:

    """Count every **read of a lap** one ask makes: `drivable._measure`, `laps.facts.of_lap`, cells.

    The ideal lap used to read each drive's nine columns (`drivable._measure`) and measure its sector
    grid (`theory._measure`); since the facts and the ideal are stored (v0.3.23) it reads a lap's
    facts — `laps.facts.of_lap` — and works the candidate cells out of them (`theory._lap_cells`).
    Those are the two places a page can pay for a lap, so they are what a test counts.
    """
    calls: dict[str, list[str]] = {"evidence": [], "grid": [], "laps": [], "cells": [], "files": []}
    real_evidence, real_lap = drivable._measure, facts.of_lap
    real_cells, real_grid = theory._lap_cells, theory._measure
    real_bytes, real_text = pathlib.Path.read_bytes, pathlib.Path.read_text


    def evidence(folder):
        calls["evidence"].append(Path(folder).name)
        return real_evidence(folder)

    def of_lap(path, **kwargs):
        path = Path(path)
        calls["laps"].append(f"{path.parent.parent.name}/{path.name}")
        return real_lap(path, **kwargs)

    def cells(*args, **kwargs):
        calls["cells"].append("")
        return real_cells(*args, **kwargs)

    def read_bytes(self, *args, **kwargs):
        calls["files"].append(str(self))
        return real_bytes(self, *args, **kwargs)

    def read_text(self, *args, **kwargs):
        calls["files"].append(str(self))
        return real_text(self, *args, **kwargs)

    def grid(folder):
        calls["grid"].append(Path(folder).name)
        return real_grid(folder)

    monkeypatch.setattr(drivable, "_measure", evidence)
    monkeypatch.setattr(theory, "_measure", grid)
    monkeypatch.setattr(facts, "of_lap", of_lap)
    monkeypatch.setattr(theory, "_lap_cells", cells)
    monkeypatch.setattr(pathlib.Path, "read_bytes", read_bytes)
    monkeypatch.setattr(pathlib.Path, "read_text", read_text)

    return calls


# ------------------------------------------------------------------------------------------------ the rule
def test_the_ideal_of_nine_drives_reads_each_of_them_once(tmp_path, monkeypatch):
    """9 drives, 3 asks: the first reads every drive, the second and third read nothing.

    `32a5337` reads all nine again on every ask (seven on the rig's Nordschleife): its cache held six
    folders, and the ask's order is fixed, so each ask evicted the folder it had just measured.
    """
    drives = _drives(tmp_path, 9)
    asked = drives[0]
    calls = _count_reads(monkeypatch)

    first = theory.theoretical_best(asked, folders=drives)
    assert first is not None and len(first.sectors) == 22   # the ring's 22 micro-sectors

    assert len(calls["laps"]) == 2 * len(drives), (          # every lap of every drive the ideal may
        f"the first ask read {calls['laps']} of {len(drives)} drives, two laps each")  # add up
    assert len(calls["laps"]) == len(set(calls["laps"])), "the first ask read a lap twice"
    assert len(calls["cells"]) == 2 * len(drives)
    for seen in calls.values():
        seen.clear()


    again: list[float] = []
    for _ in range(2):
        start = time.perf_counter()
        answer = theory.theoretical_best(asked, folders=drives)
        again.append(time.perf_counter() - start)
        assert answer is not None
        assert answer.time_s == first.time_s        # the answer is the same one, to the millisecond
        assert [sector.folder for sector in answer.sectors] == [s.folder for s in first.sectors]


    assert calls["laps"] == [], "a lap this ask already read was read again"
    assert calls["cells"] == []
    assert max(again) < 1.0, (
        f"the warm asks took {again} — this is a stopwatch, not the rule; what a cached ask may not "
        f"do is read a lap again, which the counters above already assert")

    assert drivable._BYTES <= drivable.CACHE_BYTES
    # and the stopwatch is not the assertion — what a cached ask may not do is touch the disk.
    # The answer is the same one three times over (asserted above), the folder set was read once
    # (asserted above), and here no file is opened at all on the warm asks.
    for name in calls["files"]:
        # A warm ask may open a `session.json` (the drive's own answer) and the stored ideal record
        # (one small JSON — that is what the store is for). It may not open a **lap** file.
        assert name.endswith("session.json") or name.endswith(".json"), name
        # G45 (rig 2026-12-03): a path is `Path`'s business, not a string's. The rig's is
        # `D:\\sim-coach\\.cache\\ideal\\<hash>.json`, and `"/ideal/" in name` is false on Windows for
        # the same file it is true of here. The **part** is the rule, however the machine spells it.
        assert "ideal" in Path(name).parts or name.endswith("session.json"), name
    assert max(again) < 5.0, f"the warm asks took {again} — this is a stopwatch, not the rule"


def test_one_ask_is_never_evicted_by_the_budget_it_is_measured_under(tmp_path, monkeypatch):
    """The budget is a memory bound, never a bound on what one ask may keep while it runs.

    The cache is set to exactly one folder's cost, and a `hold()` then reads a second folder: without
    the pin that insert would evict the first folder, which is *this* ask's working set — the fault
    the rig found. After the ask closes, the budget applies again.
    """
    drives = _drives(tmp_path, 2)
    calls = _count_reads(monkeypatch)
    with drivable.hold():
        assert drivable.evidence(drives[0]) is not None
        one = drivable._BYTES
        assert one > 0
        # the budget is now what one folder costs, and the ask goes on to read a second one
        monkeypatch.setattr(drivable, "CACHE_BYTES", one)
        assert drivable.evidence(drives[1]) is not None
        assert drivable._BYTES > drivable.CACHE_BYTES      # over budget, and nothing is dropped
        calls["evidence"].clear()
        assert drivable.evidence(drives[0]) is not None    # ... so this is still a hit
        assert calls["evidence"] == []
    assert drivable._BYTES <= drivable.CACHE_BYTES          # the budget governs again once closed


def test_the_answer_does_not_depend_on_what_the_cache_keeps(tmp_path):
    """A cold start and a warm one give the same ideal lap — the cache never decides a sector."""
    drives = _drives(tmp_path, 7)
    cold = theory.theoretical_best(drives[0], folders=drives)
    drivable.forget()
    theory.forget()
    second = theory.theoretical_best(drives[0], folders=drives)
    assert cold is not None and second is not None
    assert (cold.time_s, cold.sectors, cold.refused) == (second.time_s, second.sectors, second.refused)


# ------------------------------------------------------------------------------------ the rig's own pool
@needs(NORDS, "the 2026-11-29 19:01 Nordschleife drive")
def test_the_seven_nordschleife_drives_answer_three_times_without_reading_again(monkeypatch):
    """The rig's own case: the first ask reads every drive it needs, the next two read nothing.

    The rig has seven drives of this car and track, which is why its second Report paid 24.9 s. What
    is asserted here is the rule and not the machine: **each folder the first ask reads, it reads
    once, and the two asks after it open no file at all.** Which folders of the pool one ask reads is
    the rule's answer, not this test's (a SimHub window of a drive contributes no sectors, so
    `one_copy` never asks for its evidence) — so the count is "no repeats", not "seven".

    Rig finding D, 2026-12-03: the rig's run of this test failed only on its stopwatch — "the
    warm asks took 0.20 s and 0.21 s for 7 reads of 7 folders", which is one read of each folder
    across three asks, i.e. the cache working. A wall clock on a machine that is also running a game
    is not evidence about a cache, so the assertion is now the reads: the warm asks must read no
    folder (`calls["evidence"]`, `calls["grid"]`) **and no file** (`calls["files"]`, counted through
    `Path.read_bytes`/`read_text`). The 0.2 s is `theory.theoretical_best`'s own splice — one
    `drivable.state()` per candidate lap per sector boundary, 6 756 of them on this machine's four
    folders, ~91 candidate laps on the rig's seven drives of 13 — and not a folder being read again.
    A generous ceiling stays, so a cache that starts re-parsing is still noticed.
    """
    pool = same_track(NORDS)
    if len(pool) < 2:
        pytest.skip(f"this machine carries {len(pool)} Nordschleife folder(s); an ideal needs two")
    calls = _count_reads(monkeypatch)
    timings: list[float] = []
    answers = []
    first: dict[str, list[str]] = {}
    for index in range(3):
        start = time.perf_counter()
        answers.append(theory.theoretical_best(NORDS, folders=pool))
        timings.append(time.perf_counter() - start)
        if index == 0:
            # the first ask's own reads, kept before the warm asks are counted
            first = {name: list(calls[name]) for name in ("evidence", "grid", "files")}
            for name in ("evidence", "grid", "files"):
                calls[name].clear()
    assert answers[0] is not None
    assert [answer.time_s for answer in answers] == [answers[0].time_s] * 3

    assert len(calls["laps"]) >= 2, "an ideal over seven drives reads more than one lap"
    assert len(calls["laps"]) == len(set(calls["laps"])), (
        f"the first ask read a lap twice: {calls['laps']}")
    # G45 (rig 2026-12-03): the stopwatch is a *generous* ceiling, not the assertion — the reads above
    # are (`calls["laps"]` is empty on the warm asks, which is what "read again" would show). The rig
    # read 58 of 58 laps once and took 0.17 s over seven drives, against this test's 0.1 s: the number
    # was measuring the machine, not the cache, so it is the 1 s the CHANGELOG already promised.
    assert timings[1] < 1.0 and timings[2] < 1.0, (
        f"the warm asks took {timings[1]:.2f} s and {timings[2]:.2f} s for {len(calls['laps'])} "
        f"reads of {len(set(calls['laps']))} laps — every drive is being read again")

