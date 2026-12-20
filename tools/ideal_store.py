"""Every drive's ideal answer, in its own container — the checkable half of the kept ideal (item 7).

    python tools/ideal_store.py --verify [--pool sessions]
    python tools/ideal_store.py --fill   [--pool sessions]

**What is kept.** One record per drive, in the container `laps.facts` already keeps for it
(`<state>/facts/<drive>-<hash>/facts.scb`, kind `laps.factstore.IDEAL`, under lap `0`):

    {"digest": <analysis.theory.answer_digest>, "contributors": <analysis.theory.contributors>,
     "lean": true}

It is the answer to "what *is* this drive's ideal lap", written down where the theory wrote it
(`analysis.theory.theoretical_best`) so a Lines page's ideal half can build the kept chunk's key
without walking the pool again — the walk that was 0.071 s of a 0.165 s warm Lines render here, and
that the rig's Lines page pays on every visit (item 7: 0.76 s first / 0.98 s second on a quiet PC).

**Who writes it.** The sweep (`core.warm._build_one`), for every drive it reaches: the person's ruling
is *"made during warm-up, not on the first visit"*, so a page reads the record and writes only the
chunk it always wrote (`core.serve.may_keep_ideal_answer`).

**What makes it stale.** Its stamp, which is the question's identity: the drive's own `session.json`
and stream, each of its lap files by size and mtime, and the modules that decide the answer. A
contributing lap that is no longer the file the record names is a miss too — that is the half the
stamp cannot see (a lap in *another* drive of the family, rewritten in place).

`--verify` is **report-only**, and it recomputes: per drive it asks the theory now
(`ideal_overlay.ideal_lap`, the call the pages make) and compares that answer's digest with the
stored one. It names every drive whose record is missing, stale (the stamp moved: this drive's laps
or the rules) or wrong (the record is readable and its digest is not the digest the theory answers).
A drive the theory answers nothing for is a drive with no ideal: nothing should be kept for it, and a
record that is there anyway is named too. Exit code 1 when anything is named, 0 when every drive
answers from its container and agrees with the theory.

`--fill` is the install path: it asks each drive's ideal once, which is what writes the record, and
says how many of the pool now answer.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from analysis import theory  # noqa: E402
from core import driver, ideal_overlay, serve  # noqa: E402
from core import session as session_mod  # noqa: E402
from laps import facts as lap_facts  # noqa: E402


def _asked(folder: Path) -> str | None:
    """The digest the theory answers for `folder` **now** — the same call the pages make."""
    ideal_overlay.ideal_lap(folder)
    return theory.answer_digest(folder)


def _record_state(folder: Path, digest: str | None) -> tuple[str, dict | None, str]:
    """`(state, record, why)`: `ok`, `missing`, `stale`, `wrong`, or `none` (a drive with no ideal).

    The three failures are kept apart because they say three different things about the next sweep:
    **missing** is a drive the sweep never reached (or a store it has not written yet), **stale** is a
    record whose identity moved under it — this drive's `session.json`, one of its laps, a rule file,
    or one of the laps the ideal was drawn from — and **wrong** is a record whose identity is current
    and whose digest is not the answer the theory gives now (the pool changed around the drive: that
    is the one case the record's own key cannot see, and the one `--verify` exists for).
    """
    stored = serve.stored_ideal_answer(folder)
    if digest is None:
        return ("none" if stored is None else "wrong"), stored, "a record is kept and there is no ideal"
    if stored is not None:
        if str(stored.get("digest") or "") != digest:
            return "wrong", stored, "its digest is not the answer the theory gives now"
        if list(stored.get("contributors") or []) != list(theory.contributors(folder) or []):
            return "wrong", stored, "the laps the ideal was drawn from are not the ones kept"
        return "ok", stored, ""
    loose = serve.read_ideal_answer(folder)
    if loose is None:
        return "missing", None, "nothing is kept"
    stamp, record = loose
    if stamp != serve.ideal_answer_stamp(folder):
        return "stale", record, "the identity moved (this drive's recording, a lap or a rule file)"
    if not serve._contributors_stand(record.get("contributors") or [], driver.key(folder)):
        return "stale", record, "a lap the ideal was drawn from is not the file the record names"
    return "stale", record, "the record is not this build's (its `lean` flag or its shape)"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Every drive's ideal answer, in its own container.")
    group = parser.add_mutually_exclusive_group()          # reporting is the default; writing is explicit
    group.add_argument("--fill", action="store_true", help="ask each drive's ideal and keep the answer")
    group.add_argument("--verify", action="store_true", help="compare each record with the theory (default)")
    parser.add_argument("--pool", type=Path, default=ROOT / "sessions")
    args = parser.parse_args(argv)
    #: **The pool is resolved before it is used** — a drive's store folder is named after its own
    #: identity and the pool is walked by absolute path, so `--pool sessions` and a page that resolved
    #: the same folder absolutely must not end up looking at two different walks.
    pool = args.pool.expanduser().resolve()
    print(f"pool: {pool}")
    print(f"store: {lap_facts.directory()}")
    folders = session_mod.list_session_folders(pool)
    if not folders:
        print(f"{pool}: no drive")
        return 2
    previous = serve.SESSIONS_DIR
    serve.SESSIONS_DIR = pool
    try:
        if args.fill:
            filled = 0
            no_ideal = 0
            for folder in folders:
                try:
                    if _asked(folder) is None:
                        no_ideal += 1
                        continue
                    if serve.keep_ideal_answer(folder):
                        filled += 1
                except Exception as exc:                  # a drive that cannot be read answers as before
                    print(f"{folder.name}: {type(exc).__name__}: {exc}")
            print(f"{filled} of {len(folders) - no_ideal} drive(s) with an ideal now answer from their "
                  f"container ({no_ideal} have no ideal to keep)")
            return 0 if filled == len(folders) - no_ideal else 1
        counts = {name: 0 for name in ("ok", "missing", "stale", "wrong", "none")}
        named: list[tuple[str, str]] = []
        for folder in folders:
            try:
                digest = _asked(folder)
            except Exception as exc:                      # a drive the theory cannot answer is named
                named.append((folder.name, f"theory failed: {type(exc).__name__}: {exc}"))
                continue
            state, record, why = _record_state(folder, digest)
            counts[state] = counts.get(state, 0) + 1
            if state in ("ok", "none"):
                continue
            kept = "-" if record is None else str(record.get("digest") or "")[:10]
            named.append((folder.name, f"{state}: {why} (kept {kept}, the theory answers "
                                       f"{'-' if digest is None else digest[:10]})"))
        for name, why in named:
            print(f"{name}: {why}")
        print(f"checked {len(folders)} drive(s): {counts['ok']} ok, {counts['none']} with no ideal, "
              f"{counts['missing']} missing, {counts['stale']} stale, {counts['wrong']} wrong")
        return 0 if not named else 1
    finally:
        serve.SESSIONS_DIR = previous


if __name__ == "__main__":
    raise SystemExit(main())
