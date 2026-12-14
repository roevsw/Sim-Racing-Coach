"""G48 (the rule) — a sector is a best only when the lap it came from can be driven in the ideal.

The driver's decision of 2026-12-03, in the shape the rig measured on Sebring's T9: the ideal lap
took sector 14 (2 600–2 800 m) from **lap 3**, 4.253 s against the PB lap 8's 4.440 s — and that
4.253 s was the missing braking. Lap 3 reached the corner 31 km/h quicker, did not brake, left the
road at 2 792 m, was 24–49 m off the PB's line and crawled back on at 5 km/h. The "best" of the
sector was a moment that cannot be driven, and the ideal joined it to another lap's sector 15 30 km/h
and 23 m away.

So `analysis.drivable` asks two questions of every candidate sector — did that lap stay on the road
inside the sector and in the run-in past it, and can its ends be joined to the sector beside it —
and `analysis.theory` takes the quickest chain that answers both, filling a refused sector with the
**next-best drivable** one. The tests here:

* the Sebring T9 shape, built synthetically (the repository does not carry that drive): a lap that
  leaves the road at the end of a sector must not win it, and the sum must rise by exactly the
  difference — never fall;
* the same shape with the car 25 m off the line but on the road: the join, not the surface, is what
  refuses it, and the next-best drivable lap fills the sector;
* the real drives the repository carries: Monza's sector 11 is no longer lap 9's (which left the road
  at 2 161 m), the 16:03 Nordschleife's sectors 15 and 107 are no longer the laps that left the road
  there, no sector of any ideal comes from a lap that was off the road in it, and every join of
  every ideal is one the rule accepts;
* `laps.pb.qualifying` is untouched (G46 is closed): the lap that lost its sector is still the PB.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from real_drives import drive, needs, own, pinned, same_track

from analysis import drivable, series, theory, timeloss
from analysis.mistakes import load_lap
from analysis.offtrack import find_excursions
from core import session as sessions
from core.contract import CANONICAL_COLUMNS, Frame, SessionMeta
from ingest.recorder import Recorder
from ingest.synthetic import SyntheticTrack, simulate
from laps import pb

G = 9.81
#: The same little circuit the other ideal-lap tests use: 4 300 m, so 22 micro-sectors of 200 m.
RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)
SECTOR_M = 200.0
#: The rig's Sebring T9 falls in sector 14 (2 600–2 800 m), and its partner is sector 15.
T9 = 14
T9_FROM, T9_TO = (T9 - 1) * SECTOR_M, T9 * SECTOR_M
DRY = {"label": "dry", "temp_band": "cold"}

MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")
NURBURGRING = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
IMOLA = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
SEBRING = drive("2026-12-01_1245_ams2_sebring_formula-hitech-gen1-model3-3")


# ---------------------------------------------------------------------------------------- fixtures
@pytest.fixture(autouse=True)
def fresh(tmp_path_factory):
    """Every test asks its own folders, with the grid store and both caches of its own."""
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


@pytest.fixture()
def base(tmp_path) -> Path:
    root = tmp_path / "sessions"
    root.mkdir()
    return root


def _rows(laps: int = 4, hz: float = 20.0) -> list[dict]:
    """One drive's rows as `ingest.synthetic.simulate` builds them — real files, known geometry."""
    return simulate(RING, laps=laps, hz=hz)


def _lap_rows(rows: list[dict], lap: int) -> list[dict]:
    return [row for row in rows if row["lap"] == lap]


def _at(rows: list[dict], distance: float, channel: str) -> float:
    """One channel of one lap, linearly interpolated at a distance."""
    points = sorted((row["lap_dist_m"], float(row[channel])) for row in rows)
    if distance <= points[0][0]:
        return points[0][1]
    if distance >= points[-1][0]:
        return points[-1][1]
    for (d0, v0), (d1, v1) in zip(points, points[1:]):
        if d0 <= distance <= d1:
            span = d1 - d0
            return v0 if span <= 0 else v0 + (v1 - v0) * (distance - d0) / span
    return points[-1][1]


def _sector_time(rows: list[dict], lap: int, sector: int) -> float:
    mine = _lap_rows(rows, lap)
    lo, hi = (sector - 1) * SECTOR_M, sector * SECTOR_M
    return _at(mine, hi, "t_s") - _at(mine, lo, "t_s")


def _retime(rows: list[dict], lap: int, lo_m: float, hi_m: float, span_s: float) -> list[dict]:
    """Make one stretch of one lap take `span_s`, the rest of the lap continuous and unchanged.

    The shape a recording takes when a lap is driven differently: the clock through the stretch is
    what the car really took, the rows before it are untouched and every row after it keeps its own
    gap to the stretch's end. Distance and position are not rewritten — the car still went where the
    file says it went.
    """
    mine = _lap_rows(rows, lap)
    start, end = _at(mine, lo_m, "t_s"), _at(mine, hi_m, "t_s")
    out: list[dict] = []
    for row in rows:
        moved = dict(row)
        if row["lap"] == lap:
            distance = row["lap_dist_m"]
            if lo_m <= distance <= hi_m:
                moved["t_s"] = start + span_s * (distance - lo_m) / (hi_m - lo_m)
            elif distance > hi_m:
                moved["t_s"] = row["t_s"] + span_s - (end - start)
        out.append(moved)
    return out


def _surface(rows: list[dict], lap: int, lo_m: float, hi_m: float, code: int = 7) -> list[dict]:
    """Put all four wheels on `code` (7 = grass) over one stretch of one lap."""
    out = []
    for row in rows:
        moved = dict(row)
        if row["lap"] == lap and lo_m <= row["lap_dist_m"] <= hi_m:
            for wheel in ("fl", "fr", "rl", "rr"):
                moved[f"terrain_{wheel}"] = code
        out.append(moved)
    return out


def _offset(rows: list[dict], lap: int, lo_m: float, hi_m: float, metres: float) -> list[dict]:
    """Move one lap's line `metres` sideways over a stretch, ramped in and out over 10 m."""
    mine = _lap_rows(rows, lap)
    moved: dict[int, tuple[float, float]] = {}
    for index, row in enumerate(mine):
        distance = row["lap_dist_m"]
        if not lo_m <= distance <= hi_m:
            continue
        before = mine[max(0, index - 1)]
        after = mine[min(len(mine) - 1, index + 1)]
        dx = after["x_m"] - before["x_m"]
        dz = after["z_m"] - before["z_m"]
        length = math.hypot(dx, dz) or 1.0
        weight = min(1.0, (distance - lo_m) / 10.0, (hi_m - distance) / 10.0)
        moved[id(row)] = (row["x_m"] - dz / length * metres * weight,
                          row["z_m"] + dx / length * metres * weight)
    out = []
    for row in rows:
        shifted = dict(row)
        if id(row) in moved:
            shifted["x_m"], shifted["z_m"] = moved[id(row)]
        out.append(shifted)
    return out


def _write(base: Path, rows: list[dict], *, date_utc: str, source: str = "synthetic",
           track_length_m: float | None = None, hz: float = 20.0) -> Path:
    """Write the rows as a real session folder through the recorder, as `write_session` does."""
    meta = SessionMeta(track=RING.name, layout=RING.layout, car="F-HIT G1", car_class="F-HIT",
                       date_utc=date_utc, game="AMS2", source=source, sample_hz=hz,
                       track_length_m=RING.length_m if track_length_m is None else track_length_m)
    channels = {
        "game": "AMS2", "source": source, "sample_hz": hz, "distance_source": "synthetic",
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


def _conditions(folder: Path, conditions: dict) -> Path:
    """Give every lap of the folder a condition label, as the rig's session.json carries one."""
    path = folder / "session.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    for lap in meta["laps"]:
        lap["conditions"] = {**(lap.get("conditions") or {}), **conditions}
    path.write_text(json.dumps(meta), encoding="utf-8")
    return folder


def _sebring_shape(base: Path, *, off_road: bool) -> tuple[Path, int, float, float]:
    """The rig's Sebring T9 on the test ring: lap 3 quicker into T9 and unable to drive it.

    Returns `(folder, quickest_lap, its sector-14 time, the next-best drivable sector-14 time)`.

    Lap 3 does what the rig's lap 3 did: 7 per cent quicker through sector 14 than any other lap
    (it never braked), then crawls through sector 15 (33.6 s against ~4 s) — so sector 15 is never
    the ideal's problem and sector 14 is, exactly as the rig measured. `off_road=True` puts it on
    the grass from 2 792 m, 8 m before sector 14 ends, as the rig's lap did; `off_road=False` leaves
    every surface on the road and only moves the car 25 m off the line, so the *join* is what has to
    refuse that sector.
    """
    rows = _rows(laps=4)
    clean = min(_sector_time(rows, lap, T9) for lap in (1, 2, 4))
    quicker = round(0.93 * clean, 3)
    rows = _retime(rows, 3, T9_FROM, T9_TO, quicker)
    rows = _retime(rows, 3, T9_TO, T9_TO + SECTOR_M, 33.6)
    if off_road:
        rows = _surface(rows, 3, 2_792.0, 2_830.0)
        rows = _offset(rows, 3, 2_780.0, 2_840.0, 25.0)
    else:
        rows = _offset(rows, 3, T9_TO - 30.0, T9_TO + 30.0, 25.0)
    folder = _write(base, rows, date_utc="2026-01-01T10:00:00Z")
    _conditions(folder, DRY)
    # the two numbers the answer is judged against are the grid's own — the recording's, not the
    # numbers this helper asked for (a hard change of slope at a sector bound moves the sampled
    # time by half a sample, so what the file says is what counts)
    grid = series.colour_grid_series(folder)
    times = sorted({float(cell["time_s"]) for cell in grid.marks
                    if int(cell["sector"]) == T9 and cell["time_s"] is not None})
    assert len(times) == 2 and times[0] < times[1], f"the fixture has no quickest sector: {times}"
    return folder, 3, times[0], times[1]


def _ideal(folder: Path, folders: list[Path] | None = None):
    return theory.theoretical_best(folder, folders=folders or [folder])


def _without_rule(monkeypatch, folder: Path, folders: list[Path] | None = None):
    """The answer before G48: every sector takes its quickest cell, and no join is asked.

    The rule is no longer *asked* when the ideal is built from a page view — it is applied once, when
    a lap's facts are stored (`analysis.theory._lap_cells`), so handing it no evidence is no longer a
    way to switch it off. `theory.theoretical_best(..., rule=False)` is: it is the same chain with the
    rule's two questions skipped, which is exactly the answer that shipped in v0.3.22.
    """
    del monkeypatch                    # the rule's own switch is the function's, not a patch's
    return theory.theoretical_best(folder, folders=folders or [folder], rule=False)


def _blank(rows: list[dict]) -> list[dict]:
    """The columns a SimHub window does not record: no position, no surface under any wheel."""
    out = []
    for row in rows:
        moved = dict(row)
        for name in ("x_m", "z_m", "terrain_fl", "terrain_fr", "terrain_rl", "terrain_rr"):
            moved[name] = None
        out.append(moved)
    return out


# ------------------------------------------------------------------- the Sebring T9 shape, synthesised
def test_a_lap_that_leaves_the_road_at_the_end_of_a_sector_does_not_win_it(base, monkeypatch) -> None:
    """The rig's 4.253 s: the quickest 200 m is the missing braking, and the next-best fills it."""
    folder, crash_lap, crash_s, next_s = _sebring_shape(base, off_road=True)
    without = _without_rule(monkeypatch, folder)
    assert without is not None and without.sectors[T9 - 1].lap == crash_lap, \
        f"the fixture does not have the shape it exists for: {without.sectors[T9 - 1]}"

    ideal = _ideal(folder)                      # ... and with the rule: this is the answer under test

    assert ideal is not None and ideal.complete
    chosen = ideal.sectors[T9 - 1]
    assert chosen.lap != crash_lap, f"sector {T9} is still lap {crash_lap}'s: {chosen}"
    assert chosen.time_s == pytest.approx(next_s, abs=0.002), (
        f"sector {T9} came from {chosen.time_s:.3f} s, not the next-best drivable {next_s:.3f} s")
    # the sum is honest about it: it rises by exactly the difference and never falls
    assert ideal.time_s == pytest.approx(without.time_s + (next_s - crash_s), abs=0.002)
    assert ideal.time_s > without.time_s
    assert [(sector, why) for sector, why in ideal.refused if sector == T9], ideal.refused
    assert "left the road" in ideal.sentence()


def test_a_join_that_cannot_be_driven_is_refused_and_the_next_best_fills_the_sector(base) -> None:
    """25 m off the line at the sector boundary, every wheel still on the road: the join refuses it."""
    folder, crash_lap, crash_s, next_s = _sebring_shape(base, off_road=False)
    here = drivable.evidence(folder)
    assert here is not None
    assert here.left_road(crash_lap, T9_FROM, T9_TO).ok, \
        "the fixture's crash lap is on the road: this test is about the join, not the surface"
    assert here.state(crash_lap, T9_TO) is not None

    ideal = _ideal(folder)
    assert ideal is not None and ideal.complete
    chosen = ideal.sectors[T9 - 1]
    assert chosen.lap != crash_lap, f"sector {T9} is still the 25 m-off lap's: {chosen}"
    assert chosen.time_s == pytest.approx(next_s, abs=0.002)
    refused = dict(ideal.refused)
    assert T9 in refused or T9 + 1 in refused, f"no sector was refused: {ideal.refused}"
    assert any("join" in why for _sector, why in ideal.refused), ideal.refused
    assert "join" in ideal.sentence(), ideal.sentence()
    # and the answer is still a lap: walking it, every boundary is one the rule accepts
    previous = None
    for sector in ideal.sectors:
        entry = here.state(sector.lap, sector.from_m)
        assert drivable.join(previous, entry).ok, f"the join before sector {sector.sector} is not drivable"
        previous = here.state(sector.lap, sector.to_m)


def test_no_sector_of_the_ideal_is_one_that_left_the_road(base) -> None:
    """What the chain promises: walking the answer, no sector came from a lap that was off the road."""
    folder, crash_lap, _crash_s, _next = _sebring_shape(base, off_road=True)
    ideal = _ideal(folder)
    assert ideal is not None
    here = drivable.evidence(folder)
    assert here is not None
    for sector in ideal.sectors:
        assert here.left_road(sector.lap, sector.from_m, sector.to_m).ok, \
            f"sector {sector.sector} is lap {sector.lap}'s, which left the road there"
    # ... and the sector the crash lap bought with the missing braking is not its own any more
    assert ideal.sectors[T9 - 1].lap != crash_lap
    assert ideal.sectors[T9].lap != crash_lap, "the run-in sector still belongs to the crash lap"


# ------------------------------------------------------------------------------------ the real drives
def test_a_window_that_records_no_surfaces_and_no_positions_refuses_nothing(base, monkeypatch) -> None:
    """A SimHub window records neither: no evidence is not evidence, so nothing is refused or forced."""
    folder = _write(base, _blank(_rows(laps=3)), date_utc="2026-01-01T10:00:00Z", source="simhub")
    _conditions(folder, DRY)
    without = _without_rule(monkeypatch, folder)
    ideal = _ideal(folder)
    assert ideal is not None and without is not None
    assert ideal.time_s == pytest.approx(without.time_s, abs=1e-9)
    assert ideal.refused == () and ideal.forced == ()
@needs(MONZA, "the 28-lap Monza drive")
def test_the_real_monza_ideal_no_longer_takes_the_sector_that_left_the_road() -> None:
    """Rig-shaped: Monza sector 11 (2 000–2 200 m) was lap 9's, which left the road at 2 161 m."""
    ok, why = pinned(MONZA, laps=28)
    if not ok:
        pytest.skip(f"the Monza drive: {why}")
    folders = own(MONZA)
    ideal = _ideal(MONZA, folders)
    assert ideal is not None and ideal.complete
    sector = ideal.sectors[11 - 1]
    assert sector.lap != 9, f"sector 11 is still lap 9's: {sector}"
    assert sector.time_s == pytest.approx(5.288, abs=0.002)
    assert ideal.refused == ((11, "it left the road at 2161 m"),), ideal.refused
    assert ideal.forced == ()
    assert ideal.time_s == pytest.approx(102.550, abs=0.002)
    assert ideal.gain_s == pytest.approx(3.407, abs=0.002)
    # G46 is closed: the lap that lost its sector is still a qualifying lap, and still the PB
    numbers = {int(row["number"]) for row in pb.qualifying(sessions.summary(MONZA))}
    assert 9 in numbers
    best = pb.personal_best(MONZA, folders=folders)
    assert best is not None and best.lap == 14


@needs(NURBURGRING, "the 2026-11-29 16:03 Nordschleife drive (native)")
def test_the_real_nordschleife_ideal_no_longer_takes_the_sectors_that_left_the_road() -> None:
    """Two of its sectors were driven by laps that were off the road there: 15 at 2 891 m, 107 at 21 329 m."""
    ok, why = pinned(NURBURGRING, laps=13)
    if not ok:
        pytest.skip(f"the 16:03 Nordschleife drive: {why}")
    # the drive's own folders: this is the drive the rig's crash lap belongs to, and one copy per
    # drive is `_one_drive`'s rule, so the pool here is the native window alone
    folders = own(NURBURGRING)
    ideal = _ideal(NURBURGRING, folders)
    assert ideal is not None and ideal.complete
    assert [sector for sector, _why in ideal.refused] == [15, 107], ideal.refused
    assert dict(ideal.refused)[15] == "it left the road at 2891 m"
    assert dict(ideal.refused)[107] == "it left the road at 21329 m"
    assert ideal.time_s == pytest.approx(444.286, abs=0.002)


@needs(IMOLA, "the 2026-11-30 00:14 Imola drive (native)")
def test_the_real_imola_ideal_says_where_no_lap_could_drive_the_sector() -> None:
    """Every lap of this drive runs wide at the last corner: the sector keeps its quickest cell and
    the answer says so, instead of silently dropping the sector and printing a quicker, shorter sum."""
    ok, why = pinned(IMOLA, laps=9)
    if not ok:
        pytest.skip(f"the Imola drive: {why}")
    folders = own(IMOLA)
    ideal = _ideal(IMOLA, folders)
    assert ideal is not None and ideal.complete, "a refused sector was dropped from the lap"
    assert [sector for sector, _why in ideal.forced] == [24, 25], ideal.forced
    assert ideal.refused == ((14, "it left the road at 2870 m, 70 m into the next sector"),), ideal.refused
    assert ideal.time_s == pytest.approx(114.118, abs=0.002)
    assert ideal.gain_s == pytest.approx(4.748, abs=0.002)
    assert "no lap could drive" in ideal.sentence(), ideal.sentence()


@needs(MONZA, "the 28-lap Monza drive")
@needs(NURBURGRING, "the 2026-11-29 16:03 Nordschleife drive")
@needs(IMOLA, "the 2026-11-30 00:14 Imola drive")
def test_no_real_ideal_is_quicker_than_the_one_without_the_rule(monkeypatch) -> None:
    """The rule only ever replaces a cell: over every drive here the sum rises or stays, never falls."""
    measured = []
    for folder, folders in ((MONZA, own(MONZA)), (NURBURGRING, same_track(NURBURGRING)),
                            (IMOLA, own(IMOLA))):
        if not folder.is_dir():
            continue
        with monkeypatch.context() as patch:
            patch.setattr(drivable, "evidence", lambda path: None)
            before = _ideal(folder, folders)
        after = _ideal(folder, folders)
        assert before is not None and after is not None
        assert after.time_s >= before.time_s - 1e-9, \
            f"{folder.name}: the rule made the ideal quicker ({before.time_s} -> {after.time_s})"
        assert after.complete or not before.complete, "a refusal dropped a sector from the lap"
        replaced = sum(sector.time_s for sector in after.sectors) - \
            sum(sector.time_s for sector in before.sectors)
        assert after.time_s - before.time_s == pytest.approx(replaced, abs=0.002)
        measured.append((folder.name, before.time_s, after.time_s))
    assert len(measured) >= 2, f"only {measured} answered: the check is vacuous"


@needs(MONZA, "the 28-lap Monza drive")
@needs(NURBURGRING, "the 2026-11-29 16:03 Nordschleife drive")
@needs(IMOLA, "the 2026-11-30 00:14 Imola drive")
def test_every_real_ideal_is_drivable_sector_by_sector_and_join_by_join() -> None:
    """The rule's own claim, checked on the answers the page prints: no off-road sector, no bad join."""
    checked = 0
    for folder, folders in ((MONZA, own(MONZA)), (NURBURGRING, same_track(NURBURGRING)),
                            (IMOLA, own(IMOLA))):
        if not folder.is_dir():
            continue
        ideal = _ideal(folder, folders)
        if ideal is None:
            continue
        seen: dict[str, drivable.Evidence | None] = {}
        forced = {sector for sector, _why in ideal.forced}
        previous = None
        for sector in ideal.sectors:
            here = seen.setdefault(str(sector.folder), drivable.evidence(sector.folder))
            if here is not None and sector.sector not in forced:
                assert here.left_road(sector.lap, sector.from_m, sector.to_m).ok, \
                    f"{folder.name} sector {sector.sector}: lap {sector.lap} left the road there"
                verdict = drivable.join(previous, here.state(sector.lap, sector.from_m))
                assert verdict.ok, f"{folder.name} sector {sector.sector}: {verdict.why}"
            previous = None if here is None else here.state(sector.lap, sector.to_m)
            checked += 1
    assert checked > 100, f"only {checked} sectors were checked: the check is vacuous"


@needs(MONZA, "the 28-lap Monza drive")
def test_the_rule_reads_the_surfaces_the_off_track_report_reads() -> None:
    """The nine columns this rule parses give the excursions `analysis.offtrack` gives from the file."""
    ok, why = pinned(MONZA, laps=28)
    if not ok:
        pytest.skip(f"the Monza drive: {why}")
    here = drivable.evidence(MONZA)
    assert here is not None
    paths = dict(timeloss.lap_files(MONZA))
    numbers = [number for number in sorted(paths) if number in here.excursions]
    assert numbers, "the evidence holds no lap of the drive"
    for number in numbers:
        report = find_excursions(load_lap(paths[number], number))
        expected = tuple((float(item.start_m), float(item.end_m)) for item in report.excursions)
        assert here.excursions[number] == expected, f"lap {number}: the surfaces disagree"


@needs(SEBRING, "the 2026-11-29 12:45 Sebring drive")
def test_the_real_sebring_ideal_does_not_take_the_crash_corner() -> None:
    """The drive the rig measured: nothing the ideal adds up may come from a lap that left the road."""
    ideal = _ideal(SEBRING, same_track(SEBRING))
    if ideal is None:
        pytest.skip("this copy of the Sebring drive gives no ideal lap")
    leaps = [sector for sector, _why in ideal.refused]
    assert leaps, "the rig saw this drive's sector 14 taken from a lap that left the road"
    here = drivable.evidence(SEBRING)
    if here is not None:
        four = ideal.sectors[14 - 1]
        assert here.left_road(four.lap, four.from_m, four.to_m).ok, \
            f"the ideal still takes sector 14 from lap {four.lap}, which left the road there"
