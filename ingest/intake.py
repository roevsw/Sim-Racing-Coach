"""Intake a session zip the driver sends: extract it, find the sessions, report on them.

    python -m ingest.intake <zip> [--keep]

Extracts into `.scratch/incoming/<zip name>/` and runs the same checks as `check.bat`, plus the data
facts that matter after a real drive: the frame interval and its gaps, and which channels actually
hold values.
"""

from __future__ import annotations

import argparse
import gzip
import sys
import zipfile
from pathlib import Path

import numpy as np

from core.session import project_root

INCOMING = ".scratch/incoming"


def extract(archive: Path) -> Path:
    target = project_root() / INCOMING / archive.stem
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zipped:
        for info in zipped.infolist():
            # a Windows-made zip stores `folder\file`, which Python would otherwise extract as one
            # file with backslashes in its name
            name = info.filename.replace("\\", "/")
            if name.startswith("__MACOSX") or "/." in name or name.endswith("/"):
                continue
            if name.startswith("/") or ".." in name.split("/"):
                continue  # never let an archive write outside the intake folder
            destination = target / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            with zipped.open(info) as source, destination.open("wb") as out:
                out.write(source.read())
    return target


def find_sessions(root: Path) -> list[Path]:
    return sorted({p.parent for p in root.rglob("session.json")})


def record_facts(folder: Path) -> dict:
    """The same numbers as `frame_facts`, measured from the laps when there is no stream (G55).

    A drive this build recorded holds one record per lap and no `raw.csv.gz`; the rows are all there,
    just not in one file, so the rate, the gaps and the channels that carry data are measured across
    the laps in lap order. An empty result means there was nothing to measure, never that the drive is
    broken — `check` is the tool that says that.
    """
    from laps import columns as lap_columns

    laps = lap_columns.lap_files(folder)
    if not laps:
        return {}
    times: list[float] = []
    carried: set[str] = set()
    declared = 0
    for path in laps:
        store = lap_columns.load(path)
        declared = max(declared, len(store.columns))
        stamps = [value for value in store.values("t_s") if value is not None]
        times.extend(float(value) for value in stamps)
        for name in store.columns:
            if name in carried or name == "t_s":
                continue
            array = store.array(name)
            if array is None or not len(array):
                continue
            empty = lap_columns.KIND_EMPTY.get(store.kind(name) or "")
            if empty is None:
                if bool(np.isfinite(np.asarray(array, dtype=np.float64)).any()):
                    carried.add(name)
            elif bool((array != empty).any()):
                carried.add(name)
    steps = sorted(b - a for a, b in zip(times, times[1:]) if b >= a)
    gaps = [step for step in steps if step > 0.5]
    return {
        "rows": len(times),
        "median_step_s": round(steps[len(steps) // 2], 4) if steps else 0.0,
        "rate_hz": round(len(times) / (times[-1] - times[0]), 1) if len(times) > 1 else None,
        "gaps_over_0_5s": len(gaps),
        "worst_gap_s": round(max(gaps), 2) if gaps else 0.0,
        "channels_with_data": len(carried),
        "channels_declared": declared,
        "source": "the lap records (no stream)",
    }


def frame_facts(folder: Path) -> dict:
    raw = folder / "raw.csv.gz"
    if not raw.is_file():
        return record_facts(folder)
    times: list[float] = []
    channels: set[str] = set()
    header: list[str] = []
    try:
        with gzip.open(raw, "rt", encoding="utf-8", newline="") as handle:
            import csv

            reader = csv.reader(handle)
            try:
                header = next(reader)
            except StopIteration:
                return {}
            for record in reader:
                if not record:
                    continue
                try:
                    times.append(float(record[0]))
                except ValueError:
                    continue
                for i, value in enumerate(record[1:], start=1):
                    if value and i < len(header):
                        channels.add(header[i])
    except (EOFError, OSError):
        pass
    steps = [b - a for a, b in zip(times, times[1:]) if b >= a]
    steps.sort()
    median = steps[len(steps) // 2] if steps else 0.0
    gaps = [s for s in steps if s > 0.5]
    return {
        "rows": len(times),
        "median_step_s": round(median, 4),
        "rate_hz": round(len(times) / (times[-1] - times[0]), 1) if len(times) > 1 else None,
        "gaps_over_0_5s": len(gaps),
        "worst_gap_s": round(max(gaps), 2) if gaps else 0.0,
        "channels_with_data": len(channels),
        "channels_declared": len(header) - 1,
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="ingest.intake")
    parser.add_argument("archive", type=Path)
    args = parser.parse_args(argv)
    if not args.archive.is_file():
        print(f"no such file: {args.archive}", file=sys.stderr)
        return 2
    root = extract(args.archive)
    sessions = find_sessions(root)
    if not sessions:
        print("no session.json found in the archive")
        return 1
    from ingest.check import main as check_main

    for folder in sessions:
        print("=" * 78)
        print(f"session: {folder.name}")
        facts = frame_facts(folder)
        if facts:
            print(f"  rows {facts['rows']} · {facts['rate_hz']} Hz median · "
                  f"{facts['gaps_over_0_5s']} gaps > 0.5 s (worst {facts['worst_gap_s']} s) · "
                  f"{facts['channels_with_data']}/{facts['channels_declared']} channels carry data")
        check_main([str(folder)])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
