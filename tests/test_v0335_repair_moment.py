"""`tools/repair_moment.py`: the ten drives corrected once, and never again.

v0.3.34 and earlier read the moment a repair records from `session.json`'s mtime *after the previous
repair wrote it*, so ten repaired drives on the rig carried a time that was a repair's own write
(`10:24:12.170Z` was restart 3). v0.3.35 stopped writing clocks; this tool corrects the blocks the old
code left, once, and says the truth — the moment is not known.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

import repair_moment  # noqa: E402
from ingest.recorder import MOMENT_NOT_KNOWN  # noqa: E402

OLD = ("every key in `rebuilt_keys` is the disk's own count at the repair; every other number is what "
       "the recording process last wrote; `rebuilt_live_at` is that process's last write of "
       "`session.json` — at 2026-12-09T10:24:12.170Z, read before this repair wrote the file; "
       "`rebuilt_unknown` names the keys this block does **not** carry")


def _drive(root: Path, name: str, sentence: str, live_at: str | None) -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    stats = {"rows": 0, "rebuilt": True, "rebuilt_moments": sentence, "rebuilt_unknown": []}
    if live_at:
        stats["rebuilt_live_at"] = live_at
    (folder / "session.json").write_text(json.dumps({"game": "ams2", "recorder_stats": stats}),
                                         encoding="utf-8")
    return folder


def test_a_block_with_a_clock_is_corrected_once_and_says_the_moment_is_unknown(tmp_path: Path) -> None:
    pool = tmp_path / "sessions"
    folder = _drive(pool, "2026-12-04_1528_ams2_ring_f-hit-g1", OLD, "2026-12-09T10:24:12.170Z")
    assert repair_moment.main(["--check", "--pool", str(pool)]) == 1
    assert repair_moment.main(["--fix", "--pool", str(pool)]) == 0
    stats = json.loads((folder / "session.json").read_text(encoding="utf-8"))["recorder_stats"]
    assert MOMENT_NOT_KNOWN in stats["rebuilt_moments"], stats["rebuilt_moments"]
    assert " — at " not in stats["rebuilt_moments"], "the clock is still in the sentence"
    assert "rebuilt_live_at" not in stats, "a moment that cannot be known must not be invented"
    #: once, and never again: a second pass finds nothing and writes nothing
    before = (folder / "session.json").read_bytes()
    assert repair_moment.main(["--check", "--pool", str(pool)]) == 0
    assert repair_moment.main(["--fix", "--pool", str(pool)]) == 0
    assert (folder / "session.json").read_bytes() == before


def test_a_block_without_a_clock_is_left_alone(tmp_path: Path) -> None:
    pool = tmp_path / "sessions"
    clean = ("every key in `rebuilt_keys` is the disk's own count at the repair; every other number is "
             f"what the recording process last wrote; {MOMENT_NOT_KNOWN}")
    folder = _drive(pool, "2026-12-05_1954_ams2_ring_f-hit-g1", clean, None)
    before = (folder / "session.json").read_bytes()
    assert repair_moment.main(["--check", "--pool", str(pool)]) == 0
    assert repair_moment.main(["--fix", "--pool", str(pool)]) == 0
    assert (folder / "session.json").read_bytes() == before
