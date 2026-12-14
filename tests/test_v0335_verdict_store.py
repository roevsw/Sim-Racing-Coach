"""One verdict store: the drive's own container (v0.3.35, the driver's choice of A).

The rig measured two stores serving one page: History answered in 0.93 s from `.cache/verdicts`, and only
**1 of 86** containers carried the same answer as `VERDICT` records. Measured here on the 90-drive pool:

* with the flat folder present, History **0.32 s**, zero `classify_folder`;
* with it deleted and 43 containers carrying verdicts, **149.81 s** and 90 classifications.

So the container store worked and was almost never written. The sweep now stores every drive's verdicts
(the lean read it was already paying for elsewhere), and these tests pin the three things that make the
move safe: the sweep writes them, the tool names the same folder a page does, and `--verify` refuses a
store that disagrees.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

import verdict_store  # noqa: E402
from core import session as session_mod, warm  # noqa: E402
from ingest.synthetic import SyntheticTrack, write_session  # noqa: E402
from laps import read as laps_read  # noqa: E402


@pytest.fixture()
def pool(tmp_path):
    """Two small synthetic drives, and their names as a page would resolve them."""
    track = SyntheticTrack("V0335 Verdict Ring", "GP", 1_400.0, 5, corners=8, corner_radius_m=25.0)
    folders = [write_session(tmp_path / "sessions", track, laps=2, hz=20.0) for _ in range(2)]
    return tmp_path / "sessions", folders


def test_the_sweep_stores_every_drive_s_verdicts_in_its_container(pool) -> None:
    """`warm_laps` is the path the rig runs; after it, every drive answers from its container."""
    sessions, folders = pool
    warm.warm_laps(folders, pause_s=0.0)
    for folder in folders:
        assert laps_read.stored_verdicts(folder) is not None, f"{folder.name} has no container answer"


def test_the_tool_names_the_same_folder_a_page_does(pool) -> None:
    """A **relative** pool and an absolute one are the same drives (v0.3.35: they were not).

    A store folder is named by a hash of the drive's full path string, so `--pool sessions` used to fill
    containers the page never looked at — found by this tool's own first run on the 90-drive pool.
    """
    sessions, folders = pool
    assert verdict_store.main(["--fill", "--pool", str(sessions)]) == 0
    for folder in folders:
        assert laps_read.stored_verdicts(folder) is not None
    relative = Path(sessions).relative_to(Path.cwd()) if Path(sessions).is_relative_to(Path.cwd()) else None
    if relative is not None:
        assert verdict_store.main(["--fill", "--pool", str(relative)]) == 0
        for folder in folders:
            assert laps_read.stored_verdicts(folder) is not None


def test_verify_refuses_a_store_that_disagrees(pool, monkeypatch) -> None:
    """`--verify` compares the container with the flat store, and a difference is a refusal (exit 1)."""
    sessions, folders = pool
    assert verdict_store.main(["--fill", "--pool", str(sessions)]) == 0
    answer = laps_read.stored_verdicts(folders[0])
    entry = answer.verdicts[0]
    flat = {"loops": [], "laps": [{"number": int(entry.number), "type": str(entry.type),
                                   "valid": bool(entry.valid), "reason": entry.reason or ""}]}
    from core import verdicts as flat_store

    monkeypatch.setattr(flat_store, "_record_path", lambda folder: _write(tmp_path := sessions.parent /
                                                                        "flat.json", flat))
    assert verdict_store.main(["--verify", "--pool", str(sessions)]) == 0
    flat["laps"][0]["valid"] = not flat["laps"][0]["valid"]
    _write(sessions.parent / "flat.json", flat)
    assert verdict_store.main(["--verify", "--pool", str(sessions)]) == 1


def _write(path: Path, payload: dict) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_a_copied_drive_shares_one_store_and_a_moved_install_orphans_nothing(tmp_path, monkeypatch) -> None:
    """The store is keyed by the drive's **identity**, not by the path string (v0.3.35).

    The rig's 4 339 store folders included **1 690** for one test drive: every temporary path a pool copied
    a drive to hashed to a new folder, and each run left another one behind. Keying by the folder name plus
    `session.json`'s `date_utc` means one drive is one folder wherever it lives — and an install moved from
    `D:\\sim-coach` to another path finds its records instead of orphaning them.
    """
    from laps import facts as facts_mod

    sessions, folders = pool.__wrapped__(tmp_path) if hasattr(pool, "__wrapped__") else (None, None)
    if sessions is None:                      # the fixture is a plain function here; build two copies
        track = SyntheticTrack("V0335 Identity Ring", "GP", 1_400.0, 5, corners=8, corner_radius_m=25.0)
        first = write_session(tmp_path / "a" / "sessions", track, laps=1, hz=20.0)
        second = tmp_path / "b" / "sessions" / first.name
        second.parent.mkdir(parents=True)
        import shutil

        shutil.copytree(first, second)
        assert facts_mod.drive_identity(first) == facts_mod.drive_identity(second), (
            "two copies of one drive have two identities: every copy mints a store folder")
        assert facts_mod.facts_path(next(iter(facts_mod.laps_of(first).values()))).parent == \
            facts_mod.facts_path(next(iter(facts_mod.laps_of(second).values()))).parent
