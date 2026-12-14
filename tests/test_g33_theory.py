"""G33 — the ideal lap: what the driver's own best micro-sectors add up to.

The driver asks, after every drive: *if I put my best 200 m of every part of this track into one lap,
what would it be?* `analysis.theory` answers it from the same sector grid the Session tab prints, and
this module pins the five rules that make the answer trustworthy:

* it is the sum of the **best time each micro-sector** was driven at, by the laps that may compete —
  `laps.pb.qualifying`, the L18 rule (a part-lap the game called valid is never a sector of it);
* a sector **nobody measured** is left out and counted: a sum over part of the track is not a lap;
* a lap that stops **inside** a sector did not drive that sector, so its cell is not used (the case
  that would otherwise turn into a 0.000 s sector);
* the **native and SimHub windows of one drive are one drive**, so one afternoon cannot be counted
  twice;
* the number is **never faster than the sectors it is made of** and **never presented as a lap the
  driver drove** — it is an estimate, and every string it prints says so.

And the two things the page will rely on: the measured grid is kept per folder on the folders'
identity (`laps.pb`'s own rule), so a second ask measures nothing; and deleting a drive moves the
answer, because nothing about it is stored on disk.

The synthetic drives here are honest recordings: `ingest.synthetic.simulate` builds the rows and
`ingest.recorder.Recorder` writes the folder, so the sector times the test asserts on are measured by
`analysis.series` from lap files on disk — not planted in a dict.
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import pytest
from real_drives import IMOLA, MONZA, drive, needs, own, pinned

from analysis import series
from analysis import theory
from core import session as sessions
from core.contract import CANONICAL_COLUMNS, Frame, SessionMeta
from ingest.recorder import Recorder
from ingest.synthetic import SyntheticTrack, simulate
from laps import facts, pb

REPO = Path(__file__).resolve().parents[1]
G = 9.81

#: The same little circuit `tests/test_g33_pb.py` uses: 4 300 m, so `ceil(4 300 / 200) = 22` sectors.
RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)
SECTORS = 22
SECTOR_M = 200.0

DRY = {"label": "dry", "temp_band": "cold"}
WET = {"label": "wet", "temp_band": "cold"}

MONZA_DRIVE = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")
IMOLA_NATIVE = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")


# ---------------------------------------------------------------------------------------- fixtures
def _rows(laps: int = 2, hz: float = 20.0) -> list[dict]:
    """One drive's rows as `ingest.synthetic.simulate` builds them — known ground truth, real files."""
    return simulate(RING, laps=laps, hz=hz)


def _retard(rows: list[dict], lo_m: float, hi_m: float, extra_s: float) -> list[dict]:
    """Add `extra_s` seconds across one sector of every lap: the drive is that much slower there.

    The extra time ramps in over `[lo_m, hi_m)` and stays for the rest of the lap, so the lap is
    `extra_s` slower as a whole and its time inside that sector is `extra_s` slower — the shape a
    driver produces when the driver loses a tenth in one corner and carries it to the line.
    """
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


def _truncate(rows: list[dict], at_m: float) -> list[dict]:
    """Keep the rows of every lap up to `at_m`: a drive whose laps stop before the declared length."""
    return [row for row in rows if row["lap_dist_m"] <= at_m]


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


@pytest.fixture(autouse=True)
def fresh() -> None:
    """Every test asks its own folders: no answer may come from another test's cache."""
    pb.forget()
    theory.forget()
    series.clear_cache()
    yield
    pb.forget()
    theory.forget()
    series.clear_cache()


@pytest.fixture()
def split(tmp_path) -> dict:
    """Two drives that each own one sector: the first quick in sector 1, the second in sector 2.

    Both are the same simulated afternoon written twice, one second apart in the sectors: nothing
    about their *measurement* is planted, only the recorded clock — exactly what a driver does when
    the driver gains a second in one corner and loses it in another.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    rows = _rows()
    # the 10:00 drive loses its second in sector 2, so it is quickest in sector 1; the 12:00 drive
    # loses it in sector 1 and is quickest in sector 2
    first = _write(base, _retard(rows, SECTOR_M, 2 * SECTOR_M, 1.0),
                   date_utc="2026-01-01T10:00:00Z")
    _conditions(first, DRY)
    second = _write(base, _retard(rows, 0.0, SECTOR_M, 1.0), date_utc="2026-01-01T12:00:00Z")
    _conditions(second, DRY)
    folders = sessions.list_session_folders(base)
    assert len(folders) == 2
    return {"base": base, "folders": folders, "first": first, "second": second}


# ----------------------------------------------------------------------------------- the ideal lap
def test_the_ideal_lap_is_the_sum_of_the_best_sector_of_each_drive(split) -> None:
    ideal = theory.theoretical_best(split["first"], folders=split["folders"])
    assert ideal is not None
    assert ideal.complete and ideal.sectors_used == SECTORS and ideal.sectors_total == SECTORS

    # each drive's real lap is one second slower than the same lap without its slow sector, so the
    # ideal is exactly one second under the best lap either of them actually drove
    assert ideal.best_real_s == pytest.approx(93.0, abs=0.01)
    assert ideal.time_s == pytest.approx(ideal.best_real_s - 1.0, abs=0.01)
    assert ideal.gain_s == pytest.approx(1.0, abs=0.01) and ideal.gain_s > 0
    assert ideal.time_s < min(sessions.summary(split["first"])["best_lap_s"],
                              sessions.summary(split["second"])["best_lap_s"]), \
        "the ideal lap did not beat both real laps"

    # the two sectors that differ come from different drives — that is the whole claim
    first_id = sessions.summary(split["first"])["session_id"]
    second_id = sessions.summary(split["second"])["session_id"]
    by_sector = {sector.sector: sector for sector in ideal.sectors}
    assert by_sector[1].session_id == first_id, "sector 1 was not taken from the drive quick there"
    assert by_sector[2].session_id == second_id, "sector 2 was not taken from the drive quick there"
    # both drives were considered: four laps, two drives
    assert ideal.drives_considered == 2
    assert ideal.laps_considered == 4


def test_the_ideal_is_never_faster_than_the_sectors_it_is_made_of(split) -> None:
    ideal = theory.theoretical_best(split["first"], folders=split["folders"])
    used = sum(sector.time_s for sector in ideal.sectors)
    assert used <= ideal.time_s < used + 0.001, \
        f"the ideal ({ideal.time_s}) is not the sum of its sectors ({used}) rounded up to the ms"
    assert ideal.time_s == pytest.approx(theory._ceil_ms(used))
    # every sector names the lap it came from, and every one of those laps is a real lap file
    for sector in ideal.sectors:
        assert sector.time_s > 0.5, f"sector {sector.sector} is not a plausible sector time"
        assert sector.lap >= 1 and (sector.folder / "laps").is_dir()
        assert sector.to_m > sector.from_m


def test_it_is_never_presented_as_a_lap_the_driver_drove(split) -> None:
    ideal = theory.theoretical_best(split["first"], folders=split["folders"])
    answer = ideal.as_dict()
    assert answer["estimated"] is True and answer["driven"] is False
    assert "estimated" in answer["label"] and answer["label"].startswith("Ideal")
    assert "not a lap you drove" in answer["sentence"]
    assert "estimated" in answer["sentence"]
    json.dumps(answer)                       # a page will hand this to the browser as JSON
    assert isinstance(answer["sectors"], list) and len(answer["sectors"]) == SECTORS
    assert {"sector", "time_s", "session_id", "lap"} <= set(answer["sectors"][0])


# ---------------------------------------------------------------------------- what may contribute
def test_a_part_lap_the_game_called_valid_contributes_nothing(tmp_path) -> None:
    """L18: a lap whose rows cover 60 % of the track is not a lap, however fast it looks."""
    base = tmp_path / "sessions"
    base.mkdir()
    rows = _rows()
    good = _write(base, _retard(rows, 0.0, SECTOR_M, 1.0), date_utc="2026-01-01T10:00:00Z")
    _conditions(good, DRY)
    # lap 2 of this drive is 20 % quicker and stops at 60 % of the track: the L18 shape, where the
    # game calls the fragment `timed, valid` and History used to print it as the best lap
    fast = [dict(row) for row in _retard(rows, SECTOR_M, 2 * SECTOR_M, 1.0)]
    start = next(row["t_s"] for row in fast if row["lap"] == 2)
    for row in fast:
        if row["lap"] == 2:
            row["t_s"] = start + 0.8 * (row["t_s"] - start)
    part_rows = [row for row in fast
                 if row["lap"] == 1 or row["lap_dist_m"] <= 0.6 * RING.length_m]
    part = _write(base, part_rows, date_utc="2026-01-01T12:00:00Z")
    _conditions(part, DRY)
    folders = sessions.list_session_folders(base)
    pb.forget()

    answers = sessions.summary(part)
    assert [row["number"] for row in pb.qualifying(answers)] == [1], \
        "the reader did not reject the part-lap, so this test would not prove anything"

    ideal = theory.theoretical_best(good, folders=folders)
    assert ideal is not None
    assert all(sector.session_id != answers["session_id"] or sector.lap == 1
               for sector in ideal.sectors), "the part-lap contributed a sector"
    # its good lap 1 is a lap, its fragment is not: three laps considered, and no sector of the
    # fragment anywhere in the ideal
    assert ideal.laps_considered == 3, "the part-lap was not counted, or its fragment was"
    # and the number is the honest one: the other drive's split lap, not the 20 %-faster fragment
    assert ideal.time_s == pytest.approx(92.003, abs=0.01)


def test_a_sector_nobody_measured_is_left_out_and_counted(tmp_path) -> None:
    """Every lap stops 100 m before the declared length: the last sector is 0 m long — not a sector."""
    base = tmp_path / "sessions"
    base.mkdir()
    rows = _rows()
    for date in ("2026-01-01T10:00:00Z", "2026-01-01T12:00:00Z"):
        folder = _write(base, _truncate(rows, RING.length_m - 100.0), date_utc=date)
        _conditions(folder, DRY)
    folders = sessions.list_session_folders(base)
    ideal = theory.theoretical_best(folders[0], folders=folders)
    assert ideal is not None
    assert ideal.sectors_total == SECTORS
    assert ideal.missing == (SECTORS,), f"the unmeasured sector was not reported: {ideal.missing}"
    assert ideal.sectors_used == SECTORS - 1
    assert not ideal.complete
    assert ideal.gain_s is None, "a sum over 21 of 22 sectors was presented as a lap time"
    assert f"over {SECTORS - 1} of {SECTORS}" in ideal.label()
    assert "never measured" in ideal.sentence()
    assert ideal.as_dict()["missing"] == [SECTORS]


def test_a_lap_that_stops_inside_a_sector_does_not_lend_it_a_time(tmp_path) -> None:
    """The grid clamps such a cell; a clamped cell is a stretch of tarmac, not the sector.

    It is also the case where a sector was measured on one drive only: the full drive's cell is used
    once, and the ideal stays a whole lap of the track.
    """
    base = tmp_path / "sessions"
    base.mkdir()
    rows = _rows()
    full = _write(base, rows, date_utc="2026-01-01T10:00:00Z")
    _conditions(full, DRY)
    # this drive stops 90 m into the last sector: the grid measures 90 m of it, which is far quicker
    # than the whole sector and would win the comparison
    short = _write(base, _truncate(rows, RING.length_m - 110.0),
                   date_utc="2026-01-01T12:00:00Z")
    _conditions(short, DRY)
    folders = sessions.list_session_folders(base)
    ideal = theory.theoretical_best(full, folders=folders)
    last = [sector for sector in ideal.sectors if sector.sector == SECTORS]
    assert len(last) == 1, "the sector measured on one drive only was counted twice"
    assert last[0].session_id == sessions.summary(full)["session_id"], \
        "the short lap lent the last sector a time it did not drive"
    assert last[0].time_s > 2.0, f"the last sector is {last[0].time_s:.3f} s: a clamped cell won"
    assert ideal.complete and ideal.sectors_used == SECTORS
    assert ideal.time_s == pytest.approx(sum(sector.time_s for sector in ideal.sectors), abs=0.001)


def test_the_two_windows_of_one_drive_are_counted_once(tmp_path) -> None:
    base = tmp_path / "sessions"
    base.mkdir()
    rows = _rows()
    native = _write(base, _retard(rows, 0.0, SECTOR_M, 1.0), date_utc="2026-01-01T10:00:00Z")
    _conditions(native, DRY)
    other = _write(base, _retard(rows, SECTOR_M, 2 * SECTOR_M, 1.0),
                   date_utc="2026-01-01T12:00:00Z")
    _conditions(other, DRY)
    # the same afternoon as `native`, recorded a second later by the other window
    twin = _write(base, _retard(rows, 0.0, SECTOR_M, 1.0), date_utc="2026-01-01T10:00:01Z",
                  source="simhub")
    _conditions(twin, DRY)
    folders = sessions.list_session_folders(base)
    assert len(folders) == 3
    ideal = theory.theoretical_best(native, folders=folders)
    assert ideal.drives_considered == 2, "the two windows of one drive were counted as two drives"
    assert ideal.laps_considered == 4, "the second window's laps were counted again"
    used = {sector.session_id for sector in ideal.sectors}
    assert sessions.summary(native)["session_id"] in used
    assert sessions.summary(other)["session_id"] in used
    assert len(used) == 2


def test_conditions_are_kept_apart_unless_the_caller_asks(tmp_path) -> None:
    base = tmp_path / "sessions"
    base.mkdir()
    rows = _rows()
    first = _write(base, _retard(rows, 0.0, SECTOR_M, 1.0), date_utc="2026-01-01T10:00:00Z")
    _conditions(first, DRY)
    second = _write(base, _retard(rows, SECTOR_M, 2 * SECTOR_M, 1.0),
                    date_utc="2026-01-01T12:00:00Z")
    _conditions(second, DRY)
    # a wet afternoon that is quicker everywhere: in the wet, the tyres work
    wet = _write(base, _faster(rows, 0.98), date_utc="2026-01-02T10:00:00Z")
    _conditions(wet, WET)
    folders = sessions.list_session_folders(base)
    pb.forget()

    same = theory.theoretical_best(first, folders=folders)
    assert same.same_conditions is True
    assert same.drives_considered == 2
    assert same.time_s == pytest.approx(92.003, abs=0.01), "a wet sector became a dry ideal lap"

    any_weather = theory.theoretical_best(first, conditions="any", folders=folders)
    assert any_weather.drives_considered == 3
    assert any_weather.same_conditions is False, "the answer did not say the conditions differ"
    assert any_weather.time_s < same.time_s - 1.0, "the wet drive's sectors were not used at all"
    assert any(sector.session_id == sessions.summary(wet)["session_id"]
               and not sector.same_conditions for sector in any_weather.sectors)
    assert "another set of conditions" in any_weather.sentence()
    assert wet.is_dir()


def test_a_drive_with_no_qualifying_lap_has_no_ideal(tmp_path) -> None:
    base = tmp_path / "sessions"
    base.mkdir()
    rows = [row for row in _rows() if row["lap"] == 1]          # one lap only, and it starts at 0
    folder = _write(base, _truncate(rows, 0.6 * RING.length_m), date_utc="2026-01-01T10:00:00Z")
    _conditions(folder, DRY)
    assert theory.theoretical_best(folder, folders=sessions.list_session_folders(base)) is None


# ------------------------------------------------------------------------------------------ cache
def test_the_candidate_cells_are_kept_until_the_laps_change(split, monkeypatch) -> None:
    """The ideal's work per lap is done once and kept on the lap file's own fingerprint.

    v0.3.22 measured a colour grid per folder here; v0.3.23 keeps each lap's candidate cells in the
    stored ideal record instead (`analysis/theory.py`'s `_sync_ideal`), so the read that may not
    repeat is a **lap's facts** (`laps.facts.of_lap`) and the work that may not repeat is its cells.
    """
    read: list[str] = []
    built: list[int] = []
    real_read, real_cells = facts.of_lap, theory._lap_cells

    def of_lap(path, **kwargs):
        path = Path(path)
        read.append(f"{path.parent.parent.name}/{path.name}")
        return real_read(path, **kwargs)

    def counted_cells(*args, **kwargs):
        built.append(1)
        return real_cells(*args, **kwargs)

    monkeypatch.setattr(facts, "of_lap", of_lap)
    monkeypatch.setattr(theory, "_lap_cells", counted_cells)
    first = theory.theoretical_best(split["first"], folders=split["folders"])
    laps, cells = len(read), len(built)
    assert laps == 4 and cells == 4, f"the first ask read {laps} laps and built {cells} cells"
    assert len(set(read)) == laps, f"the first ask read a lap twice: {read}"
    started = time.perf_counter()
    again = theory.theoretical_best(split["first"], folders=split["folders"])
    warm_s = time.perf_counter() - started
    assert len(read) == laps and len(built) == cells, \
        "a second ask read a lap again: the page would pay twice"
    assert again.time_s == first.time_s
    assert warm_s < 0.05, f"the second ask took {warm_s:.3f} s"

    # a folder that changed has new lap files: those laps — and only those — are read and worked out
    # again, and the answer moves
    rows = _faster(_rows(), 0.9)
    shutil.rmtree(split["second"])
    measured_again = _write(split["base"], _retard(rows, SECTOR_M, 2 * SECTOR_M, 1.0),
                            date_utc="2026-01-01T12:00:00Z")
    _conditions(measured_again, DRY)
    pb.forget()
    third = theory.theoretical_best(split["first"], folders=split["folders"])
    fresh_laps = len(list((measured_again / "laps").glob("lap_*.csv")))
    assert len(read) == laps + fresh_laps, \
        f"a changed folder cost {len(read) - laps} lap reads, not its {fresh_laps} laps"
    assert not [name for name in read[laps:] if name.startswith(split["first"].name)], \
        f"the unchanged drive was read again: {read[laps:]}"
    assert third.time_s < first.time_s - 5.0, "the answer did not move with the drive it reads"


def test_deleting_a_drive_moves_the_answer(split) -> None:
    folders = split["folders"]
    with_both = theory.theoretical_best(split["first"], folders=folders)
    assert with_both.drives_considered == 2
    shutil.rmtree(split["second"])
    pb.forget()
    theory.forget()
    folders = sessions.list_session_folders(split["base"])
    alone = theory.theoretical_best(split["first"], folders=folders)
    assert alone.drives_considered == 1
    assert alone.time_s > with_both.time_s, "the ideal lap did not lose the deleted drive's sector"
    assert alone.time_s == pytest.approx(alone.best_real_s, abs=0.01), \
        "one drive on its own can only build the lap it already drove"


# ------------------------------------------------------------------------------------- real drives
@needs(MONZA_DRIVE, "the 28-lap Monza drive")
def test_the_real_monza_drive_adds_up_to_a_whole_lap() -> None:
    ok, why = pinned(MONZA_DRIVE, laps=28)
    if not ok:
        pytest.skip(f"the Monza drive: {why}")
    # the drive's own folders, never `MONZA_DRIVE.parent`: on the rig that folder holds all 40 drives
    # and its 21:21 and 21:22 Monza drives made `drives_considered` 2 (G41, rig 2026-12-02)
    folders = own(MONZA_DRIVE)
    ideal = theory.theoretical_best(MONZA_DRIVE, folders=folders)
    assert ideal is not None
    assert ideal.sectors_total == 29 and ideal.sectors_used == 29
    assert ideal.complete and ideal.missing == ()
    assert ideal.drives_considered == 1
    assert {sector.session_id for sector in ideal.sectors} == {
        sessions.summary(MONZA_DRIVE)["session_id"]}
    assert 0.2 < ideal.gain_s < 20.0, f"the ideal is {ideal.gain_s} s under the best real lap"
    assert ideal.time_s == pytest.approx(sum(sector.time_s for sector in ideal.sectors), abs=0.001)
    # the sectors the ideal is made of are sectors somebody actually drove, in lap order on the track
    assert [sector.sector for sector in ideal.sectors] == list(range(1, 30))
    assert all(sector.from_m < sector.to_m for sector in ideal.sectors)


@needs(IMOLA_NATIVE, "the native Imola drive of 2026-11-30")
@needs(IMOLA_SIMHUB, "the SimHub Imola drive of 2026-11-30")
def test_the_real_imola_native_and_simhub_windows_are_one_drive() -> None:
    # one afternoon recorded by two windows is two folders, and that is all this drive is: on the rig
    # `IMOLA_NATIVE.parent` is `sessions/` with 40 folders in it (G41, rig 2026-12-02)
    folders = own(IMOLA_NATIVE)
    assert len(folders) == 2, f"this copy of the rig gives {len(folders)} folders for that drive"
    ideal = theory.theoretical_best(IMOLA_NATIVE, folders=folders)
    assert ideal is not None
    assert ideal.drives_considered == 1, "the two windows of one drive were counted as two drives"
    assert len({sector.session_id for sector in ideal.sectors}) == 1
    assert ideal.complete
    expected = len(pb.qualifying(sessions.summary(IMOLA_NATIVE)))
    assert ideal.laps_considered in (expected, len(pb.qualifying(sessions.summary(IMOLA_SIMHUB))))
    assert ideal.time_s < ideal.best_real_s
