"""The rig's item 1, tested: a repaired drive is never repaired again, and a second sweep asks for nothing.

The rig (the v0.3.34 rig check of 2026-12-09, section 1): after an install, every start took about 13 minutes
and redid 14 drives, because the start-up repair rewrote 10 ``session.json`` - one-lap native drives whose
``session.json`` said ``laps: []`` beside a real ``laps/lap_001.colz``. The counts disagreed, ``inspect()``
said ``repair`` for ever, and every repair wrote a sentence carrying the moment it read, so the warm-up saw
ten changed drives and redid their verdicts and ideals.

Three promises here, and each one is a number the rig can check:

* a rowless record is listed as a lap, so ``session.json`` matches the disk;
* a second start writes not one byte (every file's size, mtime and hash compared);
* a filled store's second sweep asks for nothing (``of 0``) and writes nothing.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from core import warm
from core.contract import CANONICAL_COLUMNS
from ingest.lifecycle import OK, REPAIR, inspect, repair_at_start
from ingest.synthetic import SyntheticTrack, write_session
from laps import columns as lap_columns
from laps import facts as facts_mod


def _meta() -> dict:
    """The least a folder needs to be a drive: a game, a track, a layout, a car, a track length."""
    return {"game": "ams2", "track": "V0335 Ring", "layout": "GP", "car": "f-hit-g1",
            "track_length_m": 1400.0, "channels": {}, "warnings": []}


def _rowless(folder: Path) -> Path:
    """A drive the kill left as the rig's 1528 folder: a record with no row, and ``laps: []``."""
    (folder / "laps").mkdir(parents=True)
    (folder / "session.json").write_text(json.dumps(_meta(), indent=1), encoding="utf-8")
    writer = lap_columns.RecordWriter(lap_columns.lap_record_path(folder / "laps" / "lap_001.csv"),
                                      list(CANONICAL_COLUMNS))
    writer.close()
    return folder


def _tree(root: Path) -> dict[str, tuple[int, int, str]]:
    """Every file under a root with size, mtime and a hash - "nothing was written", proved."""
    out: dict[str, tuple[int, int, str]] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.name != "session.lock":
            stat = path.stat()
            out[path.relative_to(root).as_posix()] = (
                stat.st_size, stat.st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest()[:16])
    return out


def test_a_rowless_record_is_listed_and_the_folder_is_finished(tmp_path: Path) -> None:
    folder = _rowless(tmp_path / "2026-12-04_1528_ams2_v0335-ring_f-hit-g1")
    assert inspect(folder) == REPAIR, "this folder is not walked at start-up; the test would prove nothing"
    repair_at_start(tmp_path)
    payload = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    (lap,) = payload["laps"]
    assert lap["number"] == 1 and lap["type"] == "in" and lap["valid"] is False, lap
    assert "0 row" in lap["reason"], lap["reason"]
    assert inspect(folder) == OK, "the folder is repaired and still asks to be repaired"


def test_a_second_start_writes_not_one_byte(tmp_path: Path) -> None:
    """The rig restarts; the second start must be a no-op, not another thirteen minutes."""
    folder = _rowless(tmp_path / "2026-12-04_1528_ams2_v0335-ring_f-hit-g1")
    repair_at_start(tmp_path)
    assert (folder / "session.json").is_file()
    before = _tree(tmp_path)
    assert repair_at_start(tmp_path) == [], "a repaired folder was repaired again"
    assert _tree(tmp_path) == before, "the second start wrote to a folder it had already finished"


def test_a_filled_store_is_asked_for_nothing_on_the_second_sweep(tmp_path: Path) -> None:
    """Install over a filled store, then sweep twice: ``of 0`` the second time, and nothing written."""
    pool = tmp_path / "pool"
    track = SyntheticTrack("V0335 Ring", "GP", 1_400.0, 5, corners=8, corner_radius_m=25.0)
    folders = [write_session(pool, track, laps=2, hz=20.0) for _ in range(3)]
    first = warm.warm_laps(folders, pause_s=0.0)
    assert first["of"] >= len(folders), first
    store = facts_mod.directory()
    before = _tree(store) if store.is_dir() else {}
    second = warm.warm_laps(folders, pause_s=0.0)
    assert second["of"] == 0, f"the second sweep still owes {second['of']} drive(s): {second}"
    assert second["done"] == 0, second
    after = _tree(store) if store.is_dir() else {}
    changed = sorted(name for name in after if before.get(name) != after[name])
    assert not changed, f"the second sweep rewrote {len(changed)} store file(s): {changed[:4]}"


def test_a_second_sweep_rewrites_no_verdict_and_no_flat_answer(tmp_path: Path) -> None:
    """The rig's addition (v0.3.35): the per-drive verdict step must not become a new 13-minute loop.

    The sweep now stores every drive's verdicts in its container. If that store were rewritten on every
    start — a stamp that moves, a record with a clock in it — the sweep would owe every drive again, which
    is exactly the fault item 1 fixed for the drive record. So a second sweep must leave **every** file of
    both stores identical: the containers under `laps.facts.directory()` and the flat `.cache/verdicts`.
    """
    from core import verdicts as flat_store
    from laps import facts as facts_mod

    pool = tmp_path / "pool"
    track = SyntheticTrack("V0335 Verdict Ring", "GP", 1_400.0, 5, corners=8, corner_radius_m=25.0)
    folders = [write_session(pool, track, laps=2, hz=20.0) for _ in range(2)]
    warm.warm_laps(folders, pause_s=0.0)
    containers = facts_mod.directory()
    flat = flat_store.directory()
    before = (_tree(containers) if containers.is_dir() else {},
              _tree(flat) if flat.is_dir() else {})
    assert before[0], "the first sweep stored no container; the test would prove nothing"
    second = warm.warm_laps(folders, pause_s=0.0)
    after = (_tree(containers) if containers.is_dir() else {},
             _tree(flat) if flat.is_dir() else {})
    assert after == before, (
        "the second sweep rewrote a store: containers "
        f"{sorted(set(after[0]) ^ set(before[0]))[:3] or 'changed in place'}, flat "
        f"{sorted(set(after[1]) ^ set(before[1]))[:3] or 'changed in place'}")
    assert second["of"] == 0, second
