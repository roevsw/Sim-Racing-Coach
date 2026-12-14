"""The ten drives the old repair stamped with its own write: correct them **once**, then never again.

    python tools/repair_moment.py --check [--pool sessions]
    python tools/repair_moment.py --fix   [--pool sessions]

**What is wrong.** v0.3.34 and earlier read the moment a repair should record from `session.json`'s
mtime — *after* the previous repair had written the file — so the block of a repaired drive carried a
time that was the repair's own write. The rig saw `10:24:12.170Z`, which was restart 3 writing it, and
ten drives were re-flagged at every start because of that sentence.

**What this does.** For every drive whose `rebuilt_moments` still carries such a clock, it replaces that
sentence with the one v0.3.35's code writes when the moment is unknown (`ingest.recorder.MOMENT_NOT_KNOWN`)
and **leaves `rebuilt_live_at` absent** — the honest answer, not a number that would be a new guess. The
write happens once: afterwards the sentence matches what `restore_stats` would write, so a repair has
nothing to change and the folder stays quiet (that is the property `tests/test_v0335_repair_once.py`
pins).

`--check` prints each drive it would fix and exits 1 when any is left; `--fix` writes them and prints the
count. Nothing else in `session.json` is touched: the payload is read, one key replaced, written back.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.session import SESSION_JSON, read_json, write_json_atomic  # noqa: E402
from ingest.recorder import MOMENT_NOT_KNOWN  # noqa: E402

#: The shape the old builds wrote: the sentence, then the moment it read.
_CLOCK = " — at "


def _old_sentence(sentence: str) -> bool:
    """Does this sentence carry a clock — the repair's own write dressed as the writer's moment?"""
    return _CLOCK in sentence


def _corrected(sentence: str) -> str:
    """The same sentence with the clock clause removed and the truth said in its place.

    The old sentence is `head; `rebuilt_live_at` is … — at <clock>, read before this repair wrote the
    file; `rebuilt_unknown` …`. The head and the trailing `rebuilt_unknown` clause are kept — they are
    still true — and the clause that carried the clock is replaced.
    """
    head = sentence.partition("; `rebuilt_live_at` is that process's last write")[0].rstrip("; ")
    marker = "; `rebuilt_unknown`"
    tail = marker + sentence.split(marker, 1)[1] if marker in sentence else ""
    return f"{head}; {MOMENT_NOT_KNOWN}{tail}"


def drives(pool: Path) -> list[Path]:
    return sorted(path for path in pool.iterdir()
                  if path.is_dir() and (path / SESSION_JSON).is_file())


def stale(folder: Path) -> dict | None:
    """The payload of a drive whose sentence still carries a clock, or `None`."""
    try:
        payload = read_json(folder / SESSION_JSON)
    except (OSError, ValueError):
        return None
    stats = payload.get("recorder_stats") or {}
    sentence = stats.get("rebuilt_moments")
    return payload if isinstance(sentence, str) and _old_sentence(sentence) else None


def fix(folder: Path, payload: dict) -> None:
    stats = dict(payload.get("recorder_stats") or {})
    sentence = str(stats.get("rebuilt_moments") or "")
    had_clock = _CLOCK in sentence
    stats["rebuilt_moments"] = _corrected(sentence)
    #: **`rebuilt_live_at` is not invented here.** A block that carried the clock carried a repair's own
    #: write in that key too, so it is dropped rather than kept or guessed.
    if had_clock:
        stats.pop("rebuilt_live_at", None)
    payload["recorder_stats"] = stats
    write_json_atomic(folder / SESSION_JSON, payload)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Correct a repaired drive's moment, once.")
    group = parser.add_mutually_exclusive_group()          # reporting is the default; writing is explicit
    group.add_argument("--check", action="store_true", help="say which drives still carry the clock (default)")
    group.add_argument("--fix", action="store_true", help="correct them")
    parser.add_argument("--pool", type=Path, default=ROOT / "sessions")
    args = parser.parse_args(argv)
    pool = args.pool.expanduser().resolve()
    print(f"pool: {pool}")
    if not pool.is_dir():
        print(f"{pool}: no such folder")
        return 2
    found = [folder for folder in drives(pool) if stale(folder) is not None]
    if not found:
        print(f"{pool}: no drive carries a repair's own moment — nothing to correct")
        return 0
    for folder in found:
        print(f"{'would fix' if args.check else 'fixed'}: {folder.name}")
    if args.check:
        print(f"{len(found)} drive(s) still carry the clock; run --fix once")
        return 1
    for folder in found:
        payload = stale(folder)
        if payload is not None:
            fix(folder, payload)
    left = [folder for folder in drives(pool) if stale(folder) is not None]
    print(f"{len(found)} drive(s) corrected, {len(left)} still carrying a clock")
    return 0 if not left else 1


if __name__ == "__main__":
    raise SystemExit(main())
