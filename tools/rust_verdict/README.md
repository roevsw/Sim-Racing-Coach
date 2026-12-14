# The Rust verdict, as a re-runnable measurement

`run.py` times the three loops a profile of a cold History names — a column's cells to numbers
(`laps.classify._Columns.column`), a stream to its wanted columns (`laps.read._lean_stream_rows`),
and `laps.facts.decode_line` — in **Python** (the app's own functions, imported from the tree), in
**C** (`twin.c`, `gcc -O3`) and in **Rust** (`twin.rs`, `rustc -O`, `std` only), on the same bytes,
through `ctypes`, one call per column or per file.

Every native answer is compared with Python's, cell by cell, before anything is timed; a twin that
is fast and wrong is not a twin.

```
python tools/rust_verdict/run.py --build
python tools/rust_verdict/run.py --lap <lap.csv> --stream <raw.csv.gz>
```

`--build` needs `gcc`. `rustc` is optional: on a machine without it the Rust column is missing and
the C column still runs — which is the shipping cost, made concrete. With no `--lap`, the two small
files in `sample/` (400 rows, 2 000 stream rows) are used: they prove the code runs, not the speed.

The numbers, the arithmetic from call counts to seconds, and what a Windows build would cost are in
`docs/reference/rust-verdict.md`.

**What this directory is not.** It is not part of the app: nothing imports it, and `--build` writes
two `.so` files into this directory — `.gitignore` here keeps them (and a future `.dll`) out of the
tree, so the release carries sources and never a binary it cannot review.
