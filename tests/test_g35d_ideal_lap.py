"""G35d and G35g — the ideal lap that was 8.9 s under the best, and the Report's first load.

**G35d: the number.** The rig's Report printed an ideal lap of 2:01.992 "across 1 drive (5 laps)"
against a best of 2:10.880 on Sebring, while the rig's own quick check of the same native laps gave
2:04.238. The sum is the best of each 200 m micro-sector, so it *should* be a little under the best
lap the driver drove — 2.25 s of that gap was not driving, it was measuring. Four rules decide a
cell here, and each one is pinned below against a recording that breaks it:

* a cell must be **the same stretch of tarmac** as the sector it fills — the two copies of one drive
  can declare track lengths a metre or two apart, and then the last sector of one is 89 m and of the
  other 91 m (`EDGE_M`);
* a cell must be **a time a car can drive** over its own metres — a recording that jumps timed the
  first 200 m of the rig's 19:01 Nordschleife lap 4 in 0.167 s, 4 300 km/h, and one such cell was
  2.7 s of that page's number (`MAX_SPEED_KMH`);
* a cell must not be **quicker than half the next-best lap needed** for the same sector: on the real
  drives the best is at most 1.10× the second best (median 1.01), so a factor of two is a fault
  (`OUTLIER_RATIO`);
* **one copy per drive**, and the copy is the **native** one — the rig's two windows disagree by
  0.613 s on the same Sebring lap, so "whichever copy is quicker" puts recording clock into the
  number.

And when the evidence does not carry the sum — half or more of its sectors measured on one lap, or a
total further under the best lap than a driver's own laps can account for — the page says why and
prints **no** time (`TheoreticalBest.trusted`, `MAX_GAIN_FRAC`).

**G35g: the cost.** The measured grids are kept per folder on the folder's identity, in memory and on
disk (`<project root>/.cache/theory/`), so a second ask is free and the first Report after a restart
reads a small JSON instead of 25 km of rows. The real-drive tests here count measurements rather than
seconds; the seconds are in the report.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from real_drives import drive, needs, own, pinned, same_track

from analysis import series
from analysis import theory
from laps import facts
from core import session as sessions
from core.contract import CANONICAL_COLUMNS, Frame, SessionMeta
from ingest.recorder import Recorder
from ingest.synthetic import SyntheticTrack, simulate
from laps import pb

G = 9.81

#: The same little circuit `tests/test_g33_theory.py` uses: 4 300 m, so `ceil(4 300 / 200) = 22`.
RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)
SECTORS = 22
SECTOR_M = 200.0

DRY = {"label": "dry", "temp_band": "cold"}

MONZA_DRIVE = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")
NURB_DRIVE = drive("2026-11-29_1901_ams2_nurburgring-2020_formula-hitech-gen1-model3")


# ---------------------------------------------------------------------------------------- fixtures
def _rows(laps: int = 2, hz: float = 20.0) -> list[dict]:
    """One drive's rows as `ingest.synthetic.simulate` builds them — known ground truth, real files."""
    return simulate(RING, laps=laps, hz=hz)


def _retard(rows: list[dict], lo_m: float, hi_m: float, extra_s: float) -> list[dict]:
    """Add `extra_s` seconds across one stretch of every lap (the shape of one lost corner)."""
    out = []
    for row in rows:
        ramp = min(1.0, max(0.0, (row["lap_dist_m"] - lo_m) / (hi_m - lo_m)))
        shifted = dict(row)
        shifted["t_s"] = row["t_s"] + extra_s * ramp
        out.append(shifted)
    return out


def _faster(rows: list[dict], factor: float) -> list[dict]:
    """Every lap of the drive `factor` quicker (0.98 = two per cent), the clock kept continuous."""
    out: list[dict] = []
    for row in rows:
        shifted = dict(row)
        shifted["t_s"] = row["t_s"] * factor
        out.append(shifted)
    return out


def _truncate(rows: list[dict], at_m: float, laps: tuple[int, ...] | None = None) -> list[dict]:
    """Keep the rows of every lap (or of `laps`) up to `at_m`: a drive whose laps stop early."""
    return [row for row in rows
            if row["lap_dist_m"] <= at_m and (laps is None or row["lap"] in laps)]


def _time_one_sector(rows: list[dict], lap: int, sector_s: float, *, sector: int = 1) -> list[dict]:
    """Time one sector of one lap `sector_s` long, the rest of the lap unchanged and continuous.

    The lap's clock is rewritten inside the sector: `t_s` at the sector's first bound is the lap's,
    at its second bound it is that plus `sector_s`, and every later row keeps its own gap to the
    sector's end. The rows before the sector are untouched, so the rest of the lap is honest. That is the shape a recording takes when its distance axis jumps (the rig's
    19:01 lap 4) — the rest of the lap is honest and only that stretch is impossible.
    """
    lo, hi = (sector - 1) * SECTOR_M, sector * SECTOR_M
    out = []
    for row in rows:
        shifted = dict(row)
        if row["lap"] == lap:
            start = next(item["t_s"] for item in rows
                         if item["lap"] == lap and item["lap_dist_m"] >= lo)
            end = next(item["t_s"] for item in rows
                       if item["lap"] == lap and item["lap_dist_m"] >= hi)
            if row["lap_dist_m"] < lo:
                pass                                      # before the sector: untouched
            elif row["lap_dist_m"] <= hi:
                fraction = (row["lap_dist_m"] - lo) / (hi - lo)
                shifted["t_s"] = start + sector_s * fraction
            else:
                shifted["t_s"] = start + sector_s + (row["t_s"] - end)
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


def _one_whole_lap_and_a_part_lap(rows: list[dict]) -> list[dict]:
    """Lap 1 whole, lap 2 a part-lap the game could call valid: one measurement per sector."""
    whole = [row for row in rows if row["lap"] == 1]
    part = _truncate(rows, 0.6 * RING.length_m, laps=(2,))
    return whole + part


def _conditions(folder: Path, conditions: dict) -> Path:
    """Give every lap of the folder a condition label, as the rig's session.json carries one."""
    path = folder / "session.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    for lap in meta["laps"]:
        lap["conditions"] = {**(lap.get("conditions") or {}), **conditions}
    path.write_text(json.dumps(meta), encoding="utf-8")
    return folder


@pytest.fixture(autouse=True)
def fresh(tmp_path_factory):
    """Every test asks its own folders, and the grid store lives in its own folder."""
    theory.set_store_directory(tmp_path_factory.mktemp("grids"))
    pb.forget()
    series.clear_cache()
    yield
    theory.forget()
    theory.set_store_directory(None)
    pb.forget()
    series.clear_cache()


@pytest.fixture()
def base(tmp_path) -> Path:
    root = tmp_path / "sessions"
    root.mkdir()
    return root


# ---------------------------------------------------------------- G35d (1): a cell that is not a sector
def test_a_recording_that_jumps_does_not_time_two_hundred_metres_in_a_sixth_of_a_second(base) -> None:
    """The rig's 19:01 Nordschleife lap: 200 m in 0.167 s, 4 300 km/h, and 2.7 s off the page."""
    rows = _rows()
    jumped = _time_one_sector(rows, 2, 0.167)
    folder = _write(base, jumped, date_utc="2026-01-01T10:00:00Z")
    _conditions(folder, DRY)
    again = _write(base, _faster(rows, 1.0), date_utc="2026-01-01T11:00:00Z")
    _conditions(again, DRY)
    folders = sessions.list_session_folders(base)

    ideal = theory.theoretical_best(folder, folders=folders)
    assert ideal is not None and ideal.complete
    first = ideal.sectors[0]
    assert first.time_s > 2.0, f"sector 1 is {first.time_s:.3f} s: the jump won a sector"
    assert ideal.suspect == (1,), "the answer did not say a cell was left out as a fault"
    assert "recording fault" in ideal.sentence()
    # and the sum is not dragged under the best lap it is measured against
    assert ideal.gain_s is not None and ideal.gain_s < 1.0
    assert again.is_dir()


def test_a_cell_quicker_than_half_the_next_lap_is_not_a_sector(base) -> None:
    """Under the speed cap, but 2.1× the next lap's time for the same 200 m: a measurement fault."""
    rows = _rows()
    # sector 5, past the standing start: the honest time there is 3.39 s, and this drive needs 3.99
    slow = _retard(rows, 4 * SECTOR_M, 5 * SECTOR_M, 0.6)
    # one lap of a second drive at 1.9 s over that 200 m (379 km/h: under the speed cap) and its
    # other lap a part-lap, so the fault is a single measurement and not a whole quicker drive
    quick = _time_one_sector(rows, 1, 1.9, sector=5)
    quick = [row for row in quick if row["lap"] == 1] + _truncate(quick, 0.6 * RING.length_m, laps=(2,))
    slow_folder = _write(base, slow, date_utc="2026-01-01T10:00:00Z")
    _conditions(slow_folder, DRY)
    quick_folder = _write(base, quick, date_utc="2026-01-01T12:00:00Z")
    _conditions(quick_folder, DRY)
    ideal = theory.theoretical_best(slow_folder, folders=sessions.list_session_folders(base))
    assert ideal is not None
    fifth = ideal.sectors[4]
    assert fifth.time_s == pytest.approx(3.99, abs=0.3), \
        f"sector 5 is {fifth.time_s:.3f} s: a 1.9 s cell won a 200 m sector"
    assert ideal.suspect == (5,), f"the answer did not say the cell was left out: {ideal.suspect}"
    assert fifth.folder == slow_folder


# ------------------------------------------------------------------ G35d (2): one copy, the native one
def _pair(base: Path, *, native_factor: float, simhub_factor: float,
          native_length: float | None = None, simhub_length: float | None = None,
          simhub_stop_m: float | None = None) -> tuple[Path, Path]:
    """One afternoon written twice, a second apart: the native window and the SimHub one."""
    rows = _rows()
    native = _write(base, _faster(rows, native_factor), date_utc="2026-01-01T10:00:00Z",
                    source="native", track_length_m=native_length)
    _conditions(native, DRY)
    simhub_rows = _faster(rows, simhub_factor)
    if simhub_stop_m is not None:
        simhub_rows = _truncate(simhub_rows, simhub_stop_m)
    simhub = _write(base, simhub_rows, date_utc="2026-01-01T10:00:01Z", source="simhub",
                    track_length_m=simhub_length)
    return native, simhub


def test_the_native_copy_is_the_one_the_ideal_is_measured_from(base) -> None:
    """The two windows of one drive disagree: the rig's Sebring copies differ by 0.613 s a lap."""
    native, simhub = _pair(base, native_factor=1.0, simhub_factor=0.99)
    folders = sessions.list_session_folders(base)
    assert len(folders) == 2

    ideal = theory.theoretical_best(native, folders=folders)
    assert ideal is not None
    assert ideal.drives_considered == 1, "the two windows of one drive were counted as two drives"
    assert {sector.folder for sector in ideal.sectors} == {native}, \
        "a sector was timed by the copy the drive is not kept as"
    alone = theory.theoretical_best(native, folders=[native])
    assert ideal.time_s == pytest.approx(alone.time_s, abs=0.002), \
        "the quicker SimHub clock moved the ideal lap"
    assert simhub.is_dir()


def test_a_simhub_only_drive_still_answers_with_its_own_laps(base) -> None:
    simhub = _write(base, _rows(), date_utc="2026-01-01T10:00:00Z", source="simhub")
    ideal = theory.theoretical_best(simhub, folders=sessions.list_session_folders(base))
    assert ideal is not None and ideal.complete
    assert {sector.folder for sector in ideal.sectors} == {simhub}
    assert ideal.drives_considered == 1


def test_a_sector_boundary_computed_in_another_folder_is_a_different_sector(base) -> None:
    """Two recordings of one track, lengths a metre apart: the last sector is not the same tarmac.

    The asked drive is 4 300 m over 22 sectors, so its last sector is [4 200, 4 300]. The other
    drive declares 4 298 m and its rows stop there, so its last cell times 98 m — quicker than the
    same 100 m on the asked drive, and the shape of the defect: with a metre of tolerance those two
    times are compared as "the last sector". They are not, so the last sector is the asked drive's.
    """
    asked = _write(base, _rows(), date_utc="2026-01-01T10:00:00Z")
    _conditions(asked, DRY)
    shorter = _write(base, _truncate(_faster(_rows(), 0.98), RING.length_m - 2.0),
                     date_utc="2026-01-01T13:00:00Z", track_length_m=RING.length_m - 2.0)
    _conditions(shorter, DRY)
    folders = sessions.list_session_folders(base)
    assert len(folders) == 2

    ideal = theory.theoretical_best(asked, folders=folders)
    assert ideal is not None and ideal.complete
    last = ideal.sectors[-1]
    assert last.from_m == pytest.approx((SECTORS - 1) * SECTOR_M) and \
        last.to_m == pytest.approx(RING.length_m), "the last sector is not the asked drive's length"
    assert last.folder == asked, "a cell timed over 98 m filled the 100 m sector"
    assert last.time_s > 2.0, f"the last sector is {last.time_s:.3f} s: a clamped cell won"
    # the shorter copy is 2 per cent quicker everywhere, and it still fills the sectors it shares
    shared = [sector for sector in ideal.sectors[:-1] if sector.folder == shorter]
    assert len(shared) > SECTORS // 2, "the shorter copy contributed nothing at all"


# --------------------------------------------------------------- G35d (3): when it must not be printed
def test_a_sum_that_rests_on_one_lap_is_not_quoted(base) -> None:
    """One whole lap and one that stops in the middle: every sector's best is one measurement."""
    rows = _rows()
    folder = _write(base, _one_whole_lap_and_a_part_lap(rows), date_utc="2026-01-01T10:00:00Z")
    _conditions(folder, DRY)
    ideal = theory.theoretical_best(folder, folders=sessions.list_session_folders(base))
    assert ideal is not None
    assert ideal.sectors_used == SECTORS and ideal.complete
    assert len(ideal.thin) == SECTORS, f"{len(ideal.thin)} sectors were not named as one-lap"
    assert ideal.trusted is False
    assert ideal.gain_s is None, "a sum resting on one lap printed a gain"
    assert ideal.label() == "Ideal — not quoted"
    sentence = ideal.sentence()
    assert "cannot be quoted" in sentence and "one lap only" in sentence
    assert theory._clock(ideal.time_s) not in sentence, "the untrusted sentence quoted the sum"
    assert ideal.as_dict()["trusted"] is False and ideal.as_dict()["thin"] == list(
        range(1, SECTORS + 1))


def test_a_sum_far_under_the_best_lap_is_not_quoted(base) -> None:
    """Three drives, each losing 25 s in a different third: the sum is 21 per cent under the best."""
    rows = _rows(laps=2)
    thirds = [(0.0, RING.length_m / 3), (RING.length_m / 3, 2 * RING.length_m / 3),
              (2 * RING.length_m / 3, RING.length_m)]
    folders = []
    for index, (lo, hi) in enumerate(thirds):
        folder = _write(base, _retard(rows, lo, hi, 25.0),
                        date_utc=f"2026-01-01T1{index}:00:00Z")
        _conditions(folder, DRY)
        folders.append(folder)
    folders = sessions.list_session_folders(base)
    ideal = theory.theoretical_best(folders[0], folders=folders)
    assert ideal is not None and ideal.complete
    assert ideal.best_real_s is not None
    assert ideal.trusted is False, (f"gain {ideal.best_real_s - ideal.time_s:.3f} s on a "
                                    f"{ideal.best_real_s:.1f} s lap was trusted")
    assert ideal.gain_s is None
    sentence = ideal.sentence()
    assert "cannot be quoted" in sentence and "under your best lap" in sentence
    # the numbers it prints are the *gap* and the lap it is under, never the sum as a lap time
    assert theory._clock(ideal.time_s) not in sentence
    assert f"Ideal {theory._clock(ideal.time_s)}" not in ideal.label()
    assert ideal.as_dict()["trusted"] is False


def test_the_report_prints_no_ideal_time_when_the_sum_cannot_be_trusted(base, monkeypatch) -> None:
    """What the page does with an untrusted sum: the sentence, and no `<p class='ideal'>` time."""
    from fastapi.testclient import TestClient

    from core import serve

    rows = _rows(laps=2)
    thirds = [(0.0, RING.length_m / 3), (RING.length_m / 3, 2 * RING.length_m / 3),
              (2 * RING.length_m / 3, RING.length_m)]
    for index, (lo, hi) in enumerate(thirds):
        folder = _write(base, _retard(rows, lo, hi, 25.0),
                        date_utc=f"2026-01-01T1{index}:00:00Z")
        _conditions(folder, DRY)
    folder = sessions.list_session_folders(base)[0]
    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    page = TestClient(serve.app).get(f"/session/{folder.name}?tab=report")
    assert page.status_code == 200
    body = page.text
    # the corners are there (the ideal is placed under them) and the ideal is not quoted
    assert "class=\"top\"" in body
    assert "your ideal lap cannot be quoted" in body
    assert "<p class='ideal muted'>your ideal lap is " not in body
    assert theory._clock(theory.theoretical_best(
        folder, folders=sessions.list_session_folders(base)).time_s) not in body


# ------------------------------------------------------------------------------------ the real drives
@needs(MONZA_DRIVE, "the 28-lap Monza drive")
def test_the_real_monza_ideal_is_unchanged_by_the_new_guards() -> None:
    """The honest number: the guards only remove cells no car could have driven, and G48 one more.

    The number was measured on this drive's own 28 laps, so the folders are the drive's own ones
    (`real_drives.own`) and not "every drive this machine has": G41, rig 2026-12-02 — over its whole
    `sessions/` folder the rig's 21:21 and 21:22 Monza drives fed the same sum and it read 101.713 s.

    It read 102.013 s until G48 and reads 102.550 s now, and the 0.537 s is a correction rather than
    a regression: sector 11 (2 000–2 200 m) was lap 9's 4.751 s, and lap 9 left the road at 2 161 m
    — three wheels on the run-off, back on at 2 257 m. The next-best lap that stayed on the road
    there is lap 20's 5.288 s, which is what the ideal now adds up (`ideal.refused` says so, and the
    Report's sentence carries it). `laps.pb.qualifying` is untouched: lap 9 is still a qualifying lap
    and lap 14 is still the PB.
    """
    ok, why = pinned(MONZA_DRIVE, laps=28)
    if not ok:
        pytest.skip(f"the Monza drive: {why}")
    ideal = theory.theoretical_best(MONZA_DRIVE, folders=own(MONZA_DRIVE))
    assert ideal is not None
    assert ideal.time_s == pytest.approx(102.550, abs=0.002)
    assert ideal.trusted and ideal.suspect == () and ideal.thin == ()
    assert ideal.gain_s == pytest.approx(3.407, abs=0.002)
    assert ideal.refused == ((11, "it left the road at 2161 m"),), ideal.refused
    assert ideal.forced == ()


@needs(NURB_DRIVE, "the 25 km Nordschleife drive of 2026-11-29 19:01")
def test_the_real_nordschleife_ideal_is_not_built_on_the_jump() -> None:
    """Before the guards the page said 7:18.077, 14.843 s under the best lap; lap 4's jump won 2.7 s.

    The folders are the drives this ideal may add up — this car, track and layout
    (`real_drives.same_track`) — and never "every drive this machine holds": G41, rig 2026-12-02.
    Narrowing further to the 19:01 drive alone is not an option and was measured: every one of its
    127 sectors is then measured on one lap only, so the sum is `thin` everywhere, `trusted` False
    and `gain_s` None — the guards have nothing to remove because nothing can be preferred.
    """
    ok, why = pinned(NURB_DRIVE, laps=7)
    if not ok:
        pytest.skip(f"the 19:01 Nordschleife drive: {why}")
    folders = same_track(NURB_DRIVE)
    ideal = theory.theoretical_best(NURB_DRIVE, folders=folders)
    assert ideal is not None
    assert ideal.complete, f"the ideal is missing sectors {ideal.missing}"
    shortest = min(sector.time_s for sector in ideal.sectors)
    assert shortest > 2.0, f"a sector is {shortest:.3f} s: a recording fault is in the sum"
    assert ideal.trusted, ideal.untrusted_because
    assert ideal.gain_s is not None and 0.0 < ideal.gain_s < 13.0, \
        f"the ideal is {ideal.gain_s} s under the best lap"
    # every sector is on the asked drive's own tarmac, in order, as a whole sector
    assert [sector.sector for sector in ideal.sectors] == list(range(1, ideal.sectors_total + 1))
    assert all(sector.from_m < sector.to_m for sector in ideal.sectors)
    assert len({(sector.from_m, sector.to_m) for sector in ideal.sectors}) == ideal.sectors_total
    # and the jumped cell itself. On the drives the development checkout carries it is the quickest raw
    # measurement of its sector, so the guard has to name it. A machine that also holds the rig's
    # other Nordschleife drives fills that sector from a legal lap instead (rig 2026-12-02:
    # `suspect` () not (1,)) — then this corpus cannot exercise the naming, and the sum it *can*
    # check was checked above, so say so instead of failing.
    if ideal.suspect != (1,):
        pytest.skip(f"the 19:01 lap 4 jump is not the best measurement of its sector on this machine "
                    f"(suspect {ideal.suspect or '()'} over {len(folders)} folders, "
                    f"{ideal.drives_considered} contributing); everything the sum can state was "
                    f"checked above")


# ------------------------------------------------------------------------------ G35g: the cost
def _count_laps(monkeypatch) -> list[str]:
    """Every lap file one ask reads (`laps.facts.of_lap`), by drive and name."""
    calls: list[str] = []
    real = facts.of_lap

    def counted(path, **kwargs):
        path = Path(path)
        calls.append(f"{path.parent.parent.name}/{path.name}")
        return real(path, **kwargs)

    monkeypatch.setattr(facts, "of_lap", counted)
    return calls


def test_the_stored_ideal_is_read_back_after_a_restart(base, monkeypatch) -> None:
    """A restart forgets the process, not the ideal: the second ask reads no lap at all."""
    rows = _rows()
    first = _write(base, rows, date_utc="2026-01-01T10:00:00Z")
    _conditions(first, DRY)
    second = _write(base, _faster(rows, 0.98), date_utc="2026-01-01T12:00:00Z")
    _conditions(second, DRY)
    folders = sessions.list_session_folders(base)
    laps = len(list((first / "laps").glob("lap_*.csv"))) + len(list((second / "laps").glob("lap_*.csv")))

    calls = _count_laps(monkeypatch)
    cold = theory.theoretical_best(first, folders=folders)
    assert cold is not None
    assert len(calls) == laps, f"the first ask read {len(calls)} laps of {laps}"
    assert len(calls) == len(set(calls)), f"the first ask read a lap twice: {calls}"
    records = list(theory.ideal_directory().glob("*.json"))
    assert len(records) == 1, f"the ideal is one record per car+track+layout, not {len(records)}"

    theory.forget(memory_only=True)                 # a restart: memory gone, the record stays
    pb.forget()
    series.clear_cache()
    calls.clear()
    warm = theory.theoretical_best(first, folders=folders)
    assert calls == [], f"the second ask read {len(calls)} lap(s) again: the page pays twice"
    assert warm.time_s == cold.time_s and warm.sectors == cold.sectors

    # a new drive is the only thing read: its own laps, and the answer moves
    more = _write(base, _faster(rows, 0.95), date_utc="2026-01-02T10:00:00Z")
    _conditions(more, DRY)
    pb.forget()
    calls.clear()
    third = theory.theoretical_best(first, folders=sessions.list_session_folders(base))
    new_laps = len(list((more / "laps").glob("lap_*.csv")))
    assert len(calls) == new_laps, f"a new drive cost {len(calls)} lap reads, not {new_laps}"
    assert all(name.startswith(more.name) for name in calls), f"another drive was read: {calls}"
    assert third.time_s < cold.time_s

    # forget() empties the ideal store on disk too — a delete, an import, or a test
    theory.forget()
    assert list(theory.ideal_directory().glob("*.json")) == []


def test_the_report_pays_each_grid_once_and_a_restart_pays_nothing(base, monkeypatch) -> None:
    """The page-level claim of G35g: one read per lap of every contributing drive, then none."""
    from fastapi.testclient import TestClient

    from core import serve

    rows = _rows()
    for hour, factor in ((10, 1.0), (12, 0.98)):
        folder = _write(base, _faster(rows, factor), date_utc=f"2026-01-01T{hour}:00:00Z")
        _conditions(folder, DRY)
    folders = sessions.list_session_folders(base)
    monkeypatch.setattr(serve, "SESSIONS_DIR", base)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()

    calls = _count_laps(monkeypatch)
    client = TestClient(serve.app)
    first = client.get(f"/session/{folders[0].name}?tab=report").text
    assert len(calls) == 4, f"the first Report read {len(calls)} laps of two 2-lap drives"
    assert len(set(calls)) == 4, "one drive's lap was read twice for one page"

    # a second load in the same process pays nothing at all
    calls.clear()
    again = client.get(f"/session/{folders[0].name}?tab=report").text
    assert calls == [] and again == first

    # and the first load after a restart pays nothing either: the grid is on disk
    theory.forget(memory_only=True)
    pb.forget()
    series.clear_cache()
    serve._REPORT_CACHE.clear()
    calls.clear()
    restarted = client.get(f"/session/{folders[0].name}?tab=report").text
    assert calls == [], f"the first load after a restart measured {len(calls)} grid(s)"
    assert restarted == first
