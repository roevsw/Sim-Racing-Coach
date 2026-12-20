"""The start-up sweep in a **process of its own** (2026-12-04): facts, page records, ideals.

Why a second process and not a thread (`core/warm.py` has the long version): a thread in the
recorder's process holds the interpreter lock, so every second the sweep spends measuring a lap's
facts is a second a frame arriving from the game waits. The rig's own words (2026-12-04): *"the first
page after the install is 160 s and the app was busy about 210 s … this must not share the lock with
recording."*

So `core.serve`'s start-up spawns this with `subprocess.Popen` (`core.warm.spawn_worker`), at
`IDLE_PRIORITY_CLASS` with `CREATE_NO_WINDOW | DETACHED_PROCESS`, no pipe to read and no `wait()`.
Nothing it does can delay a frame; its worst failure costs a page some speed, because every answer it
builds is an answer a page would have built itself (a miss costs time, never an answer).

On **this** machine it lowers its own priority as well (`_go_idle`): `nice 19`, and on Windows
`PROCESS_MODE_BACKGROUND_BEGIN` (0x00100000) — which lowers the process's **I/O and memory**
priority too, not only its CPU share. That is the half `IDLE_PRIORITY_CLASS` alone does not give: the
rig's `D:` is a 95%-full HDD the game streams the track from, and a sweep reading 61 column files on
it at normal I/O priority is exactly what the driver felt as a freeze.

    python -m core.warm_worker [session folder ...]

With no folder it sweeps `core.serve.SESSIONS_DIR`, which is what start-up asks for.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from typing import Any, Sequence

#: The priority is **one implementation**, `ingest.facts_worker._go_idle`: declared `argtypes`/`restype`,
#: the documented END probe that confirms the mode, the idle-class fallback, and a report of what it
#: achieved. This module had its own five lines and that copy was the bug the v0.3.26 audit found:
#: a bare `ctypes.windll` with nothing declared, so `GetCurrentProcess()` came back as the `c_int` `-1`,
#: `SetPriorityClass` was handed `0x00000000FFFFFFFF`, both calls were refused with
#: `ERROR_INVALID_HANDLE`, and the `except` swallowed it — the sweep's I/O priority, the half the
#: rig's 95 %-full HDD needed, was never asked for. One implementation cannot drift from itself.
PROCESS_MODE_BACKGROUND_BEGIN = 0x00100000        #: kept for the docstrings that quote it
IDLE_PRIORITY_CLASS = 0x00000040


def _go_idle(background: bool = True) -> dict[str, Any]:
    """Lower this process's CPU **and** I/O and memory priority — by the facts worker's own rule.

    On POSIX that is `os.nice(19)`; on Windows it is `ingest.facts_worker._go_idle`, which asks for
    `PROCESS_MODE_BACKGROUND_BEGIN`, confirms it with the documented END probe, falls back to the idle
    class, and returns a dict saying what it achieved. A sweep is never fatal, so a refusal is only a
    sentence on stderr (a person running this module by hand sees it; the app's child has no stderr).
    """
    from ingest.facts_worker import _go_idle as facts_go_idle

    report = facts_go_idle(background)
    if os.name == "nt" and not report.get("ok"):          # pragma: no cover - Windows only
        print(f"[warm] priority: {report.get('note') or report}", file=sys.stderr)
    return report


def work(folders: Sequence[str | Path] | None = None, *, pause_s: float | None = None,
         ideals: bool = True, reports: bool = True, pages: bool = True,
         defer_while_recording: bool = True,
         claim: Any = None, workers: int = 1) -> dict[str, Any]:
    """Run the sweep and say what it did. Never raises: a worker that dies helps nobody."""
    from core import warm

    return warm.warm_laps([Path(folder) for folder in folders] if folders else None,
                          pause_s=warm.PAUSE_S if pause_s is None else pause_s,
                          ideals=ideals, reports=reports, pages=pages,
                          defer_while_recording=defer_while_recording, claim=claim,
                          workers=workers)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="core.warm_worker",
                                     description="Fill the facts, the page records and the ideals.")
    parser.add_argument("folders", nargs="*", type=Path,
                        help="session folders (default: every folder the app serves)")
    parser.add_argument("--no-ideals", action="store_true", help="skip the ideal lap")
    parser.add_argument("--no-reports", action="store_true", help="skip the drive's page record")
    parser.add_argument("--no-pages", action="store_true",
                        help="skip each drive's Lines page with the ideal (its kept second half)")
    parser.add_argument("--quiet", action="store_true", help="say nothing")
    parser.add_argument("--helper-list", type=Path, default=None,
                        help="(internal) a JSON list of drives: do their per-drive work and exit")
    parser.add_argument("--helper-pages", action="store_true",
                        help="(internal) with --helper-list: keep each drive's Lines piece only")
    args = parser.parse_args(argv)
    from core import warm

    if args.helper_list is not None:
        # LOCAL FIX L28: one of the sweep's helpers (`core.warm._run_helpers`). Its own drives only,
        # no ideal, no Lines piece, no claim; it stops after the drive in hand when a recording
        # starts or the game appears.
        import json

        # No background mode: a helper keeps the Idle priority class the app starts it with
        # (`core.no_window`'s flags; read back as `Idle` on the rig) and never runs beside a game.
        # Background mode also lowers memory and disk priority: the same 40-drive rebuild by the one
        # worker took 271 s / 269 s in it and 158 s / 157 s at Idle (two runs each, 2026-12-10).
        _go_idle(False)
        try:
            mine = [Path(text) for text in json.loads(args.helper_list.read_text(encoding="utf-8"))]
        except (OSError, ValueError):
            return 0
        if not mine:
            return 0
        from core import serve

        serve.SESSIONS_DIR = Path(mine[0]).parent
        stop = lambda: bool(warm.recording_folders(None)) or warm.game_running()   # noqa: E731
        if args.helper_pages:
            # LOCAL FIX L50: the Lines piece of each of its drives, and a note of which it finished
            done_pages: dict[str, bool] = {}
            for folder in mine:
                if stop():
                    break
                done_pages[str(folder)] = bool(warm._warm_page(folder))
            try:
                args.helper_list.with_suffix(".out").write_text(
                    json.dumps({"finished": done_pages}), encoding="utf-8")
            except OSError:
                pass
            return 0
        warm.warm_laps(mine, pause_s=0.0, ideals=False, reports=True, pages=False, pool=False,
                       stop=lambda: bool(warm.recording_folders(None)) or warm.game_running(),
                       claim=None, workers=1)
        return 0

    #: **What this process achieved is filed, not thrown away** (v0.3.27). v0.3.26 called `_go_idle()`
    #: and dropped the dict, and the app spawns this module with `stderr=DEVNULL` — so on the rig the
    #: sweep's priority was invisible: the only evidence was Task Manager, which cannot show the mode
    #: that lowers I/O priority (`PriorityClass` has no bit for it). The report goes into the claim
    #: record of the pool this sweep is about to take (and into a record that outlives the claim), so
    #: `/api/live/state`'s `warm.priority` answers with `asked`, `mode`, `confirmed` (the END probe)
    #: and `priority_class`, for the worker that wins the pool **and** for the one that loses it.
    # LOCAL FIX L40: background mode only while a game runs (the same rebuild: 271 s / 269 s in it,
    # 158 s / 157 s at Idle); `core.warm.follow_game` enters it later if a game appears mid-sweep.
    game = warm.game_running()
    priority = _go_idle(game)
    warm._BACKGROUND["on"] = bool(game)
    asked = warm.asked_priority(game)
    # One sweep per `sessions` folder (G54): the rig runs two windows over one pool, and v0.3.25
    # started one sweep from each — 565 s of CPU and ~1.1 GB twice, on the machine the game is on
    # (rig 2026-12-05, step 1). The loser says so and exits: the winner is already doing its work.
    pool = warm._pool_of(args.folders)
    if pool is not None:
        # A worker pointed at a pool warms **that** pool: the ideal lap and the kept Lines chunks
        # are properties of the whole folder of drives, and both are asked through
        # `core.serve.SESSIONS_DIR` (`core.ideal_overlay.report_folders`). This process does nothing
        # else, so it serves the pool it was given for its whole life.
        from core import serve

        serve.SESSIONS_DIR = Path(pool)
    claim = warm.take_claim(pool)
    if claim is None:
        #: The loser files its own line too: the rig saw this one "start at Idle and leave at once",
        #: and a report from it is what makes the two workers comparable instead of a puzzle.
        warm.remember_priority(priority, pool=pool, won=False, asked=asked)
        holder = warm.live_claim(pool) or {}
        if not args.quiet:
            print(f"another sweep is already warming this pool (pid {holder.get('pid')}); "
                  f"nothing to do", file=sys.stderr)
        return 0
    claim.describe(priority=priority, asked=asked, started=round(time.time(), 1))
    warm.remember_priority(priority, pool=pool, won=True, asked=asked)

    say = None if args.quiet else (lambda line: print(line, file=sys.stderr))
    try:
        while True:
            # ... and never while a drive is on track: wait the drive out, then sweep. The claim is
            # touched while waiting, so a second window does not start a third sweep meanwhile.
            if not warm.wait_for_track(args.folders or None, claim=claim, say=say):
                return 0
            result = work(args.folders, ideals=not args.no_ideals, reports=not args.no_reports,
                          pages=not args.no_pages, defer_while_recording=True, claim=claim,
                          workers=warm.worker_count())
            if not result.get("deferred"):
                break
            if say is not None:
                say(f"a drive started while the sweep queued ({result['deferred'][0]}); waiting")
            time.sleep(warm.TRACK_POLL_S)
    finally:
        claim.release()
    #: The Career page's snapshot, in this same idle process once the facts and the records it is
    #: drawn from are there — the page itself reads no lap file (`core.career`). A pool whose drives
    #: have not moved is a key compare and nothing else; a failure costs a page some speed, never
    #: an answer, so it is never fatal to the sweep.
    try:
        from core import career

        career.refresh(Path(pool) if pool is not None else None)
    except Exception:
        pass
    #: The leaderboard and badges snapshot is drawn from the same stored answers; built here in
    #: the same idle process so the page opens ready, and never fatal to the sweep.
    try:
        from core import leaderboard

        leaderboard.refresh(Path(pool) if pool is not None else None)
    except Exception:
        pass
    if not args.quiet:
        print(f"warmed {result['folders']} folder(s), {result['laps']} lap(s), "
              f"{result['reports']} page record(s), {result['ideals']} ideal(s), "
              f"{result['stores']} column store(s), {result['pool']} pool answer(s), "
              f"{result['pages']} Lines page(s), "
              #: the start-up counted them (`adopt_all`'s `zero_span`); this is what was measured again
              f"{result.get('remeasured', 0)} record(s) measured again"
              + (f", {result['dropped']} dropped" if result.get("dropped") else "")
              + f" in {result['seconds']} s ({result['skipped']} skipped)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
