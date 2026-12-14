"""The Rust verdict, as a thing that can be re-run: the same kernel in Python, in C (gcc) and in
Rust (rustc, `std` only), on the same bytes, with the answers compared before anything is timed.

Why this file exists
--------------------
A4(c) asks where Rust would pay. The answer has to be a number on this machine, not an opinion about
compiled code, so the three candidates are the three loops a profile of a cold History actually
names (2026-12-08):

  * `laps.classify._Columns.column` -> `_num(_raw(row, key))` — 178.8 M calls per cold History;
  * `laps.read._lean_stream_rows` -> `core.csvio.parse_value` — 100.2 M calls per cold History;
  * `laps.facts.decode_line` — 6 044 points a lap, 1 025 ms of a 1 233 ms store read.

`col_parse` / `csv_columns` / `decode_line` are those three loops written in C and in Rust the way a
compiled helper would be written: one call per column or per file, a C ABI, loaded with `ctypes`. The
Python side is the app's own functions, imported from the tree, never a copy.

What it does not prove
----------------------
* Nothing about Windows. No Windows run was made; a `.dll` is a different build, a different
  loader, and an unverified claim — `docs/reference/rust-verdict.md` says what shipping it costs.
* Nothing about PyO3. This is a C-ABI library loaded by `ctypes`, which is the *cheapest* way to get
  compiled code into this app and therefore the fairest ceiling on the gain.
* It measures kernels, not the app: call counts -> seconds is the arithmetic in
  `docs/reference/rust-verdict.md`, where it can be checked.

Usage
-----
    python tools/rust_verdict/run.py --build
    python tools/rust_verdict/run.py --lap <lap.csv> --stream <raw.csv.gz>

With no `--lap`, `tools/rust_verdict/sample/lap.csv` and `sample/raw.csv.gz` are used.
"""
from __future__ import annotations

import argparse
import ctypes
import subprocess
import sys
import time
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np                                             # noqa: E402

from core.csvio import format_value, parse_value, parser_for    # noqa: E402
from laps import facts                                         # noqa: E402
from laps.read import _lean_stream_rows                        # noqa: E402

INTEGER = {"gear", "lap_valid", "seq", "seq_delta", "paused_frames", "game_state",
           "in_pit", "terrain_fl", "terrain_fr", "terrain_rl", "terrain_rr", "lap"}


def build() -> None:
    """Compile both twins. `gcc` is required; `rustc` is optional — and its absence on the driver's
    Windows PC is exactly the shipping cost the verdict has to carry."""
    c_source, c_target = HERE / "twin.c", HERE / "libtwin.so"
    subprocess.run(["gcc", "-O3", "-shared", "-fPIC", "-o", str(c_target), str(c_source)],
                   check=True)
    print(f"C:    {c_target.name} ({c_target.stat().st_size:,} B)")
    rust_source, rust_target = HERE / "twin.rs", HERE / "libtwin_rs.so"
    try:
        subprocess.run(["rustc", "--crate-type", "cdylib", "-C", "opt-level=3",
                        "-C", "panic=abort", "-C", "lto=fat", "-C", "codegen-units=1",
                        "-C", "strip=symbols", "-o", str(rust_target), str(rust_source)],
                       check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"rustc is not here or failed ({exc}); the Rust column will be missing")
        return
    print(f"Rust: {rust_target.name} ({rust_target.stat().st_size:,} B)")


def load(path: Path) -> ctypes.CDLL:
    lib = ctypes.CDLL(str(path))
    lib.col_parse.restype = ctypes.c_long
    lib.col_parse.argtypes = (ctypes.c_void_p, ctypes.c_long, ctypes.c_int,
                              ctypes.c_void_p, ctypes.c_void_p)
    lib.csv_columns.restype = ctypes.c_long
    lib.csv_columns.argtypes = (ctypes.c_void_p, ctypes.c_long, ctypes.c_int, ctypes.c_void_p,
                                ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                ctypes.c_long, ctypes.c_void_p)
    lib.decode_line.restype = ctypes.c_long
    lib.decode_line.argtypes = (ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p, ctypes.c_long)
    return lib


def timed(fn, repeat: int = 5) -> float:
    best = float("inf")
    for _ in range(repeat):
        started = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - started)
    return best


def read_lap(path: Path) -> tuple[list[str], dict[str, list[str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        header = handle.readline().rstrip("\n").split(",")
        rows = [line.rstrip("\n").split(",") for line in handle if line.strip()]
    return header, {name: [row[i] if i < len(row) else "" for row in rows]
                    for i, name in enumerate(header)}


def kernel_column(header: list[str], columns: dict[str, list[str]], libs: dict) -> dict:
    """`_Columns.column`'s per-cell conversion: text -> number."""
    rows = len(columns[header[0]])
    out = {"rows": rows, "cells": rows * len(header)}
    # every cell terminated by "\n", so a trailing empty cell is still a cell
    buffers = {name: ("\n".join(columns[name]) + "\n").encode("utf-8") for name in header}
    out["python_parse_value"] = timed(lambda: [[parse_value(name, text) for text in columns[name]]
                                              for name in header])
    out["python_parser_for"] = timed(lambda: [[parser_for(name)(text) for text in columns[name]]
                                             for name in header])
    out["python_float"] = timed(lambda: [[float(text) if text else None for text in columns[name]]
                                        for name in header])
    value = np.zeros(rows, dtype=np.float64)
    mask = np.zeros(rows, dtype=np.uint8)

    def native(lib) -> None:
        for name in header:
            kind = 1 if name in INTEGER else 0
            buffer = buffers[name]
            lib.col_parse(buffer, len(buffer), kind, value.ctypes.data, mask.ctypes.data)
    for label, lib in libs.items():
        out[f"{label}_col_parse"] = timed(lambda lib=lib: native(lib))
        checked = 0
        for name in header:
            buffer = buffers[name]
            want = [float(text) if text else None for text in columns[name]]
            kind = 1 if name in INTEGER else 0
            values = np.zeros(rows, dtype=np.float64)
            masks = np.zeros(rows, dtype=np.uint8)
            made = lib.col_parse(buffer, len(buffer), kind, values.ctypes.data, masks.ctypes.data)
            assert made == rows, (label, name, made, rows)
            for index, expected in enumerate(want):
                if expected is None:
                    assert masks[index] == 1, (label, name, index)
                else:
                    assert masks[index] == 0, (label, name, index)
                    assert values[index] == (float(int(expected)) if kind else expected)
                    checked += 1
        out[f"{label}_checked_cells"] = checked
    return out


def kernel_stream(stream: Path, libs: dict) -> dict:
    """`_lean_stream_rows`' inner loop: a gunzipped stream -> the wanted columns."""
    data = stream.read_bytes()
    out = {"stream": stream.name, "compressed": len(data)}

    def gunzip() -> bytes:
        chunks: list[bytes] = []
        offset = 0
        while offset < len(data):
            if data[offset:offset + 2] != b"\x1f\x8b":
                break
            inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
            try:
                chunks.append(inflater.decompress(data[offset:]))
            except zlib.error:
                break
            if not inflater.eof:
                break
            consumed = len(data) - offset - len(inflater.unused_data)
            if consumed <= 0:
                break
            offset += consumed
        return b"".join(chunks)
    out["gunzip"] = timed(gunzip, 3)
    text_bytes = gunzip()
    out["uncompressed"] = len(text_bytes)
    out["python_whole"] = timed(lambda: _lean_stream_rows(stream), 1)
    text = text_bytes.decode("utf-8-sig", "replace")
    lines = text.splitlines()
    fields = lines[0].split(",")
    want = [name for name in ("t_s", "lap_dist_m", "speed_kmh", "x_m", "z_m", "throttle", "brake")
            if name in fields]
    pairs = sorted((fields.index(name), name) for name in want)
    indices = [index for index, _name in pairs]
    names = [name for _index, name in pairs]
    out["rows"] = len(lines) - 1
    out["cells"] = out["rows"] * len(names)
    out["python_split"] = timed(lambda: [line.split(",") for line in lines[1:]], 3)

    def python_loop() -> None:
        answer = []
        for line in lines[1:]:
            if not line:
                continue
            parts = line.split(",")
            answer.append({name: (parse_value(name, parts[index]) if index < len(parts) else None)
                           for name, index in zip(names, indices)})
    out["python_loop"] = timed(python_loop, 3)
    count = out["rows"]
    outs = [np.zeros(count, dtype=np.float64) for _ in names]
    masks = [np.zeros(count, dtype=np.uint8) for _ in names]
    index_array = (ctypes.c_int * len(indices))(*indices)
    kinds = (ctypes.c_int * len(indices))(*(1 if name in INTEGER else 0 for name in names))
    out_ptrs = (ctypes.c_void_p * len(names))(*(array.ctypes.data for array in outs))
    mask_ptrs = (ctypes.c_void_p * len(names))(*(array.ctypes.data for array in masks))
    seen = ctypes.c_long(0)

    for label, lib in libs.items():
        def native(lib=lib) -> None:
            made = lib.csv_columns(text_bytes, len(text_bytes), len(names), index_array, kinds,
                                   out_ptrs, mask_ptrs, count, ctypes.byref(seen))
            assert made == count, (label, made, count)
        out[f"{label}_csv_columns"] = timed(native, 3)
        native()
        checked = 0
        for row, line in enumerate(lines[1:]):
            if not line:
                continue
            parts = line.split(",")
            for k, (name, index) in enumerate(zip(names, indices)):
                expected = parse_value(name, parts[index]) if index < len(parts) else None
                if expected is None:
                    assert masks[k][row] == 1, (label, name, row)
                else:
                    assert masks[k][row] == 0, (label, name, row)
                    assert outs[k][row] == float(expected), (label, name, row)
                    checked += 1
        out[f"{label}_checked_cells"] = checked
    return out


def kernel_line(points: int, libs: dict) -> dict:
    """`facts.decode_line`: the delta-coded line string -> points."""
    rng = np.random.default_rng(7)
    steps = rng.integers(-30, 31, size=2 * points)
    built = []
    x = z = 0
    distance = 0.0
    for index in range(points):
        x += int(steps[2 * index])
        z += int(steps[2 * index + 1])
        built.append((distance, x / 100.0, z / 100.0))
        distance += facts.LINE_STEP_M
    encoded = facts.encode_line(built)
    out = {"points": points, "chars": len(encoded)}
    out["python_decode_line"] = timed(lambda: facts.decode_line(encoded), 3)
    raw = encoded.encode("utf-8")
    for label, lib in libs.items():
        buffer = np.zeros(3 * points, dtype=np.float64)

        def native(lib=lib) -> None:
            made = lib.decode_line(raw, len(raw), buffer.ctypes.data, points)
            assert made == points, (label, made, points)
        out[f"{label}_decode_line"] = timed(native, 3)
        want = facts.decode_line(encoded)
        native()
        for index, (d, px, pz) in enumerate(want):
            assert buffer[3 * index] == d, (label, index)
            assert buffer[3 * index + 1] == px, (label, index)
            assert buffer[3 * index + 2] == pz, (label, index)
        out[f"{label}_checked"] = len(want)
    return out


def kernel_writer(header: list[str], columns: dict[str, list[str]]) -> dict:
    """The recorder's own loop: a row of numbers -> text. The one piece of work that cannot be
    avoided, only done faster — and therefore the only place a compiled helper could not be beaten
    by not doing the work at all."""
    values = {}
    for name in header:
        text = columns[name][0] if columns[name] else ""
        try:
            values[name] = None if text == "" else float(text)
        except ValueError:
            values[name] = None

    def one_row() -> None:
        [format_value(name, values[name]) for name in header]
    per_cell = timed(one_row, 20) / len(header)
    whole = timed(lambda: [",".join(format_value(name, values[name]) for name in header)
                           for _ in range(200)], 5) / 200
    return {"ns_a_cell": per_cell * 1e9, "us_a_row": whole * 1e6, "columns": len(header),
            "percent_of_one_core_at_64hz": whole * 64 * 100}


def report(title: str, values: dict, cells: int, unit: str = "cell") -> None:
    print(f"\n{title}")
    for key, seconds in values.items():
        if (key.startswith(("python", "c_", "rust_")) and "checked" not in key
                and isinstance(seconds, (int, float))):
            print(f"  {key:<22} {seconds*1000:8.1f} ms  {seconds/cells*1e9:7.2f} ns/{unit}"
                  f"  {cells/seconds/1e6:7.2f} M{unit}/s")


def main() -> None:
    parser = argparse.ArgumentParser(description="the Python / C / Rust twin benchmark")
    parser.add_argument("--build", action="store_true", help="compile the twins first")
    parser.add_argument("--lap", help="a lap CSV to use")
    parser.add_argument("--stream", help="a raw.csv.gz to use")
    args = parser.parse_args()
    if args.build:
        build()
    libs = {}
    for label, name in (("c", "libtwin.so"), ("rust", "libtwin_rs.so")):
        path = HERE / name
        if path.is_file():
            libs[label] = load(path)
    if not libs:
        raise SystemExit("no twin is built: run with --build")
    print(f"twins: {', '.join(sorted(libs))}")
    lap = Path(args.lap) if args.lap else HERE / "sample" / "lap.csv"
    stream = Path(args.stream) if args.stream else None
    header, columns = read_lap(lap)
    print(f"lap:    {lap.name}, {len(columns[header[0]]):,} rows x {len(header)} columns")
    result = kernel_column(header, columns, libs)
    report("1. a column's cells -> numbers (classify._Columns.column)", result, result["cells"])
    print("  checked: " + ", ".join(f"{label} {result[f'{label}_checked_cells']:,} cells identical"
                                    for label in libs))
    if stream is None or not stream.is_file():
        print("\n2. skipped: no --stream <raw.csv.gz> given (a stream is a drive's own recording)")
    else:
        stream_result = kernel_stream(stream, libs)
        print("\n2. a stream -> its wanted columns (laps.read._lean_stream_rows)")
        print(f"  {stream_result['stream']}: {stream_result['compressed']:,} B compressed,"
              f" {stream_result['uncompressed']:,} B, {stream_result['rows']:,} rows")
        print(f"  gunzip alone             {stream_result['gunzip']*1000:8.1f} ms  (zlib, already C)")
        print(f"  python _lean_stream_rows {stream_result['python_whole']*1000:8.1f} ms")
        print(f"  python split on ','      {stream_result['python_split']*1000:8.1f} ms")
        print(f"  python row loop          {stream_result['python_loop']*1000:8.1f} ms")
        for label in libs:
            times = stream_result[f'{label}_csv_columns'] * 1000
            checked = stream_result[f'{label}_checked_cells']
            print(f"  {label:<7} csv_columns    {times:8.1f} ms"
                  f"   checked {checked:,} cells identical")
    line_result = kernel_line(6044, libs)
    report(f"\n3. decode_line, {line_result['points']:,} points"
           f" ({line_result['chars']:,} chars)", line_result, line_result["points"], "point")
    writer = kernel_writer(header, columns)
    print(f"\n4. the recorder's own loop: format_value {writer['ns_a_cell']:.0f} ns a cell,"
          f" {writer['us_a_row']:.1f} us a row of {writer['columns']}"
          f" -> {writer['percent_of_one_core_at_64hz']:.3f} % of one core at 64 Hz")


if __name__ == "__main__":
    main()
