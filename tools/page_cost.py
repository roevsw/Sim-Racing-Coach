"""Where one drive's page spends its seconds: the stages of a tab, then the profile of the worst.

    python tools/page_cost.py <drive or drive name> [--tab lines] [--no-ideal] [--repeat 5]
                              [--profile] [--pool <sessions folder>]

`<drive>` is a folder, a folder name under `--pool` (the app's own `sessions/` by default). The tool
reports the page **in the two parts the server sends** — the first chunk, then the ideal's fragment for
the Lines tab — because that is how the browser pays for it, and then, with `--profile`, the top of a
`cProfile` of one render, so a slow page names its own functions instead of being guessed at.

**Why it exists** (v0.3.35, the rig's §7): Lines on the 16:04 drive was 0.76 s first and 0.98 s second
on a quiet PC, where v0.3.32 was 0.57 s. The second visit being the slower one is the clue: the ideal's
kept answer is keyed on the ideal's own digest, so a page that keeps nothing pays the whole ideal again
— and an *empty* answer kept nothing at all until v0.3.35 (its digest was `None`). What remains after
that is the page's own half, and this tool says which part of it. Measured on a 4-core machine, the 16:04
drive, profile of a warm render: 0.165 s in all, of which `serve_tabs.ideal_plan` → `theoretical_best`
0.071 s (the family walk, on **every** visit — the kept chunk saves the drawn line, not the theory),
`charts.gain_map` 0.047 s, and the rest the page's bytes. Run it on the rig's own pool and the same
three numbers say whether that is where the rig's 0.76 s goes.

Never raises for a drive it cannot read: it says so and returns 2. Reads only; it writes nothing of the
app's (the stores it fills are the ones a page would fill anyway).
"""
from __future__ import annotations

import argparse
import cProfile
import io
import pstats
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import serve  # noqa: E402


def _drive_path(name: str, pool: Path) -> Path:
    path = Path(name)
    if path.is_dir():
        return path.resolve()
    candidate = pool / name
    if candidate.is_dir():
        return candidate.resolve()
    raise SystemExit(f"{name}: no such drive, and not a folder under {pool}")


def _ms(seconds: float) -> str:
    return f"{seconds * 1000:8.1f} ms"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Where one drive's page spends its seconds.")
    parser.add_argument("drive")
    parser.add_argument("--tab", default="lines", choices=("lines", "report", "graphs", "session"))
    parser.add_argument("--pool", type=Path, default=ROOT / "sessions")
    parser.add_argument("--no-ideal", action="store_true", help="the tab without `?withideal=1`")
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--profile", action="store_true", help="the top of a cProfile of one render")
    args = parser.parse_args(argv)
    pool = args.pool.expanduser().resolve()
    drive = _drive_path(args.drive, pool)
    serve.SESSIONS_DIR = drive.parent
    print(f"pool:  {pool}")
    print(f"drive: {drive.name}  ({len(list((drive / 'laps').iterdir()))} lap file(s))")
    print(f"tab:   {args.tab}{'' if args.no_ideal else ' with the ideal'}")

    def first_chunk() -> bytes:
        serve._REPORT_CACHE.clear()
        page = serve.session_page(drive.name, tab=args.tab,
                                  withideal=0 if args.no_ideal else 1)
        return page.encode("utf-8") if isinstance(page, str) else page

    def second_chunk() -> bytes:
        page = serve.session_ideal_fragment(drive.name)
        return page.encode("utf-8") if isinstance(page, str) else page

    #: the warm-up is one render, not a measurement: a cold store is a different question (and the
    #: sweep's, `core.warm`), so the number here is what a page costs once its stores are in place
    started = time.perf_counter()
    first_chunk()
    if args.tab == "lines" and not args.no_ideal:
        second_chunk()
    print(f"warm:  {_ms(time.perf_counter() - started)} (one render; not counted below)")
    firsts: list[float] = []
    halves: list[float] = []
    first_bytes = half_bytes = 0
    for _ in range(max(1, args.repeat)):
        began = time.perf_counter()
        page = first_chunk()
        firsts.append(time.perf_counter() - began)
        first_bytes = len(page)
        if args.tab == "lines" and not args.no_ideal:
            began = time.perf_counter()
            part = second_chunk()
            halves.append(time.perf_counter() - began)
            half_bytes = len(part)

    def say(label: str, times: list[float], size: int) -> None:
        ordered = sorted(times)
        print(f"{label}: least {_ms(ordered[0])}, median {_ms(ordered[len(ordered) // 2])}"
              f"  ({size:,} B)")

    say("first chunk", firsts, first_bytes)
    if halves:
        say("ideal half ", halves, half_bytes)
    if not args.profile:
        print("(pass --profile for the functions a render spends its time in)")
        return 0
    profile = cProfile.Profile()
    profile.enable()
    first_chunk()
    if args.tab == "lines" and not args.no_ideal:
        second_chunk()
    profile.disable()
    text = io.StringIO()
    pstats.Stats(profile, stream=text).sort_stats("cumulative").print_stats(20)
    lines = text.getvalue().splitlines()
    print("\n".join(lines[:28]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
