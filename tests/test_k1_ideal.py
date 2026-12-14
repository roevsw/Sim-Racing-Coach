"""K1 — one ideal lap per car + track + layout on disk, updated a lap at a time.

The rig's §3 C (2026-12-03) asks for the ideal lap to be a **stored** thing rather than a sum
recomputed from every lap of every drive on every page: *a new lap is compared against the stored best
per sector: about 125 numbers on the Nordschleife, not every lap of every drive. A deleted lap
recomputes only the sectors it held. The drivable check judges only the candidate sectors, from the
stored excursions. A 24-hour race then costs the same per lap as a 5-lap drive, and opening a page
reads one stored ideal.*

What these tests pin, and how:

* **the answer is the one v0.3.22 gave, to the character.** `tests/base_theory.py` is that version's
  `theoretical_best` frozen (with its G48 evidence measured from the rows), and every field of it —
  time, every sector's lap and time and bounds, `thin`, `suspect`, `refused`, `forced`, `trusted`,
  the sentence's inputs — is compared with the stored answer on the drives this machine carries. If
  the incremental record ever disagrees with the arithmetic it replaces, this fails;
* **a new lap is compared only with the record**: adding a lap to a drive opens that lap's file and
  no other, and every other sector keeps its owner;
* **a deleted lap takes back only the sectors it held**: deleting it opens no lap file at all, and
  the sectors it held are the sectors that change;
* **a page after a restart does not recompute it**: `forget(memory_only=True)` is a restart, and the
  Lines page that follows reads no lap;
* **the work does not grow with the lap count**: the 200-lap synthetic drive (`.scratch/j4/big.py`)
  answers from its record, with no lap read at all after the first.

The record lives under the project root (`.cache/ideal`, next to the facts), never in the driver's
`sessions/` — a test points the store at a temporary folder and the facts follow it.
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import pytest
from real_drives import drive, needs, same_track

from analysis import drivable, series, theory
from base_theory import base_theoretical_best
from core import session as sessions
from core.contract import CANONICAL_COLUMNS, Frame, SessionMeta
from ingest.recorder import Recorder
from ingest.synthetic import SyntheticTrack, simulate
from laps import facts, pb

G = 9.81
#: The same little circuit the other ideal-lap tests use: 4 300 m, 22 micro-sectors of 200 m.
RING = SyntheticTrack("Test Ring", "GP", 4_300.0, 2, corners=8, corner_radius_m=20.0)
SECTOR_M = 200.0
DRY = {"label": "dry", "temp_band": "cold"}
NORDS = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
SIMHUB = drive("2026-11-29_1437_automobi_nurburgring-2020_formula-hitech-gen1-model3")
BIG = Path(__file__).resolve().parents[1] / ".scratch" / "j4" / "big" / "sessions"

FIELDS = ("time_s", "sector_m", "sectors_total", "missing", "thin", "suspect", "refused", "forced",
          "trusted", "untrusted_because", "laps_considered", "drives_considered",
          "same_conditions", "best_real_s")


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    """One store for the module: a 25 km lap's facts are 0.3 s, so they are built once."""
    path = tmp_path_factory.mktemp("store")
    theory.set_store_directory(path)
    yield path
    theory.forget()
    theory.set_store_directory(None)


@pytest.fixture(autouse=True)
def fresh(store):
    """Every test starts as a page after a restart: nothing in memory, the records on disk."""
    theory.forget(memory_only=True)
    pb.forget()
    drivable.forget()
    series.clear_cache()
    yield
    theory.forget(memory_only=True)
    pb.forget()
    drivable.forget()
    series.clear_cache()


# ---------------------------------------------------------------------------------------- fixtures
def _rows(laps: int = 2, hz: float = 20.0) -> list[dict]:
    return simulate(RING, laps=laps, hz=hz)


def _slower(rows: list[dict], lo_m: float, hi_m: float, extra_s: float) -> list[dict]:
    """`extra_s` seconds added across one sector of every lap — the shape a driver makes."""
    out = []
    for row in rows:
        ramp = min(1.0, max(0.0, (row["lap_dist_m"] - lo_m) / (hi_m - lo_m)))
        shifted = dict(row)
        shifted["t_s"] = row["t_s"] + extra_s * ramp
        out.append(shifted)
    return out


def _write(base: Path, rows: list[dict], *, date_utc: str, source: str = "synthetic") -> Path:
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


def _conditions(folder: Path, conditions: dict) -> Path:
    path = folder / "session.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    for lap in meta["laps"]:
        lap["conditions"] = {**(lap.get("conditions") or {}), **conditions}
    path.write_text(json.dumps(meta), encoding="utf-8")
    return folder


@pytest.fixture()
def pool(tmp_path) -> list[Path]:
    """Three drives of one car and track, each losing a different second: every drive owns sectors."""
    base = tmp_path / "sessions"
    base.mkdir()
    rows = _rows(laps=2)
    drives = []
    for index, (hour, lo) in enumerate(((10, 400.0), (12, 1_200.0), (14, 2_000.0))):
        folder = _write(base, _slower(rows, lo, lo + 3 * SECTOR_M, 0.5 + 0.1 * index),
                        date_utc=f"2026-01-01T{hour}:00:00Z")
        drives.append(_conditions(folder, DRY))
    return drives


def _add_lap(folder: Path, source: int, number: int) -> Path:
    """Add a lap to a drive's folder as the recorder would: one file, one `session.json` entry."""
    src = folder / "laps" / f"lap_{source:03d}.csv"
    dst = folder / "laps" / f"lap_{number:03d}.csv"
    shutil.copyfile(src, dst)
    meta_path = folder / "session.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    entry = next(row for row in meta["laps"] if int(row.get("number") or 0) == source)
    added = dict(entry)
    added["number"] = number
    meta["laps"] = list(meta["laps"]) + [added]
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    return dst


def _delete_lap(folder: Path, number: int) -> None:
    (folder / "laps" / f"lap_{number:03d}.csv").unlink()
    meta_path = folder / "session.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["laps"] = [row for row in meta["laps"] if int(row.get("number") or 0) != number]
    meta_path.write_text(json.dumps(meta), encoding="utf-8")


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


# ------------------------------------------------------------------------ the answer is unchanged
@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
@pytest.mark.parametrize("conditions", ["same", "any"])
def test_the_stored_ideal_is_the_answer_v0_3_22_gave(conditions) -> None:
    """Every field of the shipped answer, against the frozen implementation of it, per real drive.

    `tests/base_theory.py` is v0.3.22's `theoretical_best` with its evidence measured from the lap
    rows, so this compares the two whole chains — the qualifying rule, the bounds, the guards, the
    drivable chain and the sentence's inputs — and not only the arithmetic at the end.
    """
    pool = same_track(NORDS)
    assert pool, "no drive of this car and track on this machine"
    for folder in pool:
        theirs = base_theoretical_best(folder, conditions=conditions, folders=pool)
        mine = theory.theoretical_best(folder, conditions=conditions, folders=pool)
        if theirs is None or mine is None:
            assert theirs is None and mine is None, f"{folder.name}: {theirs} vs {mine}"
            continue
        different = [field for field in FIELDS if getattr(theirs, field) != getattr(mine, field)]
        assert not different, (
            f"{folder.name} [{conditions}]: {different} differ — "
            + "; ".join(f"{field}: {getattr(theirs, field)!r} vs {getattr(mine, field)!r}"
                        for field in different))
        assert theirs.sectors == mine.sectors, f"{folder.name} [{conditions}]: the sectors differ"
        assert len(theirs.sectors) == len(mine.sectors)


@needs(NORDS, "the 2026-11-29 16:03 Nordschleife drive")
def test_the_drivable_rule_still_refuses_what_it_refused() -> None:
    """Rule (a) and (b) applied from the stored spans: the real refusals survive the move.

    The Monza and Sebring-shaped cases live in `tests/test_g48_drivable.py`; this one pins that a
    real drive's stored ideal carries the same `refused`/`forced` list as the shipped answer and that
    every sector of it can still be driven — the answer is a lap, not a sum.
    """
    pool = same_track(NORDS)
    missing = 0
    for folder in pool:
        mine = theory.theoretical_best(folder, folders=pool)
        theirs = base_theoretical_best(folder, folders=pool)
        if mine is None or theirs is None:
            # G45 (rig 2026-12-03): **not every folder has an ideal lap.** 24 of the rig's 37
            # Nordschleife folders are out-lap-only or empty and answer None (four of the rig's
            # drives are the same afternoon's restarts, which hold no flying lap); v0.3.22 answers
            # None on exactly the same folders. What this test pins is that the two answers agree,
            # and "both have nothing" is agreement.
            assert mine is None and theirs is None, (folder.name, mine, theirs)
            missing += 1
            continue
        assert mine.refused == theirs.refused and mine.forced == theirs.forced
        # walking the answer asks each sector's own drive — a sector may come from another folder
        seen: dict[str, drivable.Evidence | None] = {}
        previous = None
        for sector in mine.sectors:
            name = str(sector.folder)
            if name not in seen:
                seen[name] = drivable.evidence(sector.folder)
            here = seen[name]
            assert here is not None
            assert here.left_road(sector.lap, sector.from_m, sector.to_m).ok, (
                f"{folder.name} sector {sector.sector} came from a lap that left the road")
            entry = here.state(sector.lap, sector.from_m)
            assert drivable.join(previous, entry).ok, (
                f"{folder.name}: the join before sector {sector.sector} is not drivable")
            previous = here.state(sector.lap, sector.to_m)


# ------------------------------------------------------------------------------ the increment itself
def test_a_new_lap_is_compared_only_with_the_stored_ideal(pool, monkeypatch) -> None:
    """Adding a lap to a drive reads that lap and no other, and moves only the sectors it wins."""
    asked = pool[0]
    before = theory.theoretical_best(asked, folders=pool)
    assert before is not None and before.sectors
    add = _add_lap(asked, source=2, number=3)          # a second copy of lap 2, as a new lap
    pb.forget()
    calls = _count_laps(monkeypatch)
    after = theory.theoretical_best(asked, folders=pool)
    assert after is not None
    assert calls == [f"{asked.name}/{add.name}"], (
        f"adding a lap read {len(calls)} lap files: {calls} — it must read only the new one")
    # the new lap is a copy of lap 2, so no sector's time can improve, and every owner is unchanged
    assert after.time_s == before.time_s
    assert [(s.sector, s.lap, s.time_s) for s in after.sectors] == \
        [(s.sector, s.lap, s.time_s) for s in before.sectors]
    assert after.laps_considered == before.laps_considered + 1, (
        "the new lap must be considered, even when it wins nothing")

    # and once the record has it, a second ask reads nothing at all
    calls.clear()
    third = theory.theoretical_best(asked, folders=pool)
    assert calls == [], f"a second ask read {calls}"
    assert third.time_s == after.time_s


def test_a_deleted_lap_takes_back_only_the_sectors_it_held(pool, monkeypatch) -> None:
    """Deleting a lap reads no lap file, and the sectors it held are the sectors that change."""
    asked = pool[0]
    before = theory.theoretical_best(asked, folders=pool)
    assert before is not None
    held = [sector for sector in before.sectors if sector.folder == asked]
    assert held, "the drive holds no sector of its own ideal: the fixture is wrong"
    victim = max(held, key=lambda sector: sector.sector).lap
    kept = {sector.sector: (sector.lap, sector.time_s) for sector in before.sectors
            if not (sector.folder == asked and sector.lap == victim)}
    lost = {sector.sector for sector in held if sector.lap == victim}
    _delete_lap(asked, victim)
    pb.forget()
    calls = _count_laps(monkeypatch)
    after = theory.theoretical_best(asked, folders=pool)
    assert after is not None
    assert calls == [], f"deleting a lap read {len(calls)} lap files: {calls}"
    now = {sector.sector: (sector.lap, sector.time_s) for sector in after.sectors}
    changed = {sector for sector in kept if now.get(sector) != kept[sector]}
    assert lost <= set(now) | lost
    assert changed <= lost, (
        f"deleting lap {victim} changed {len(changed)} sectors but it held {len(lost)}: "
        f"{sorted(changed - lost)}")
    assert len(lost) >= 1


def test_a_lap_the_driver_deletes_with_its_file_and_its_entry_is_gone(pool) -> None:
    """The record drops a lap whose file is gone even when `session.json` still names it."""
    asked = pool[0]
    before = theory.theoretical_best(asked, folders=pool)
    assert before is not None
    counts = len(theory._read_ideal(laps_pb_identity(pool[0]))["folders"][str(asked)]["laps"])
    (asked / "laps" / "lap_002.csv").unlink()
    pb.forget()
    after = theory.theoretical_best(asked, folders=pool)
    assert after is not None
    record = theory._read_ideal(laps_pb_identity(pool[0]))
    assert len(record["folders"][str(asked)]["laps"]) == counts - 1
    assert all(sector.lap != 2 or sector.folder != asked for sector in after.sectors)


def laps_pb_identity(folder: Path) -> tuple:
    return pb.identity(sessions.summary(folder))


# ------------------------------------------------------------------------------- the page after a restart
def test_a_page_after_a_restart_does_not_recompute_the_ideal(pool, monkeypatch) -> None:
    """The rig's 15 s page: Lines, again, after the process has forgotten everything but the disk."""
    from fastapi.testclient import TestClient

    from core import serve

    monkeypatch.setattr(serve, "SESSIONS_DIR", pool[0].parent)
    monkeypatch.setattr(serve, "_service", None)
    serve._REPORT_CACHE.clear()
    client = TestClient(serve.app)
    asked = pool[0]
    first = client.get(f"/session/{asked.name}?tab=lines").text
    assert "ideal" in first.lower()

    calls = _count_laps(monkeypatch)
    theory.forget(memory_only=True)                 # a restart: memory gone, the record stays
    pb.forget()
    drivable.forget()
    series.clear_cache()
    serve._REPORT_CACHE.clear()
    started = time.perf_counter()
    again = client.get(f"/session/{asked.name}?tab=lines").text
    spent = time.perf_counter() - started
    assert calls == [], f"the page after a restart read {len(calls)} lap files: {calls}"
    assert spent < 10.0, f"the page after a restart took {spent:.1f} s with the ideal stored"


# ---------------------------------------------------------------------------- it does not grow
@pytest.mark.skipif(not BIG.is_dir(), reason="the 200-lap synthetic drive is not in this checkout")
def test_the_ideal_does_not_grow_with_the_lap_count(monkeypatch) -> None:
    """200 laps of one drive: one record, and a second ask reads no lap at all."""
    folders = sessions.list_session_folders(BIG)
    assert folders, "no drive in .scratch/j4/big"
    asked = folders[0]
    laps = len(list((asked / "laps").glob("lap_*.csv")))
    assert laps >= 200, f"the fixture has {laps} laps"
    started = time.perf_counter()
    cold = theory.theoretical_best(asked, folders=folders)
    cold_s = time.perf_counter() - started
    assert cold is not None and cold.sectors
    calls = _count_laps(monkeypatch)
    started = time.perf_counter()
    warm = theory.theoretical_best(asked, folders=folders)
    warm_s = time.perf_counter() - started
    assert calls == [], f"the warm ask read {len(calls)} laps"
    assert warm.time_s == cold.time_s
    assert warm_s < 0.2, f"the warm ask on {laps} laps took {warm_s:.2f} s"
    record = theory._read_ideal(pb.identity(sessions.summary(asked)))
    stored = record["folders"][str(asked)]["laps"]
    assert len(stored) == laps, f"the record holds {len(stored)} of {laps} laps"
    assert cold_s < 120.0, f"the first ask on {laps} laps took {cold_s:.1f} s"
