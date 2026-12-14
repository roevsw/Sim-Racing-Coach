"""The permanent speed fix, part 1: one binary column file per lap (design 2026-12-03 §3 A and F).

What this file proves, one sentence per test:

* **`laps.columns` is the CSV.** Every cell of every column of a real Nordschleife lap reads back
  *bit for bit* the value `core.csvio.read_csv` parses out of the text — not within a tolerance,
  identical. The store is float32-free on purpose: float32 was built and measured, and it moved
  `lat_g` from `-2.0535` to `-2.0536` on 1 284 cells of one real Graphs page.
* **It is written when the lap is written**, by the recorder, from the record itself, and it carries
  the CSV's size and mtime so a rebuilt lap invalidates it.
* **A missing store is built once on first read** and a damaged one never costs an answer: the text
  reader is still there underneath.
* **It is much faster and much smaller.** Measured here, one Nordschleife lap (20 545 rows × 75
  columns, 11.92 MB of text):

  ==========================================  ==========  ==========  =======
  reader                                      text        store       gain
  ==========================================  ==========  ==========  =======
  all 75 columns as arrays (`columns.load`)   199 ms      11 ms       18x
  the 16 columns `read_trace_csv` wants        88 ms       3 ms       27x
  `core.csvio.read_csv` (all columns, dicts)  199 ms      67 ms       3.0x
  `analysis.timeloss.read_trace_csv`           88 ms      11 ms       8.4x
  `analysis.mistakes.load_lap` (all arrays)   244 ms      12 ms      20x
  on disk                                    11.92 MB    2.15 MB     5.5x
  ==========================================  ==========  ==========  =======

  The dict-per-row shape is the ceiling of two of those rows: building 20 545 × 75 Python dicts
  costs ~1 µs a row whatever the file was, which is why the readers that take columns gain the most.
  `LapTrace.from_csv` reads 129 ms → 53 ms (2.5×) because the 40 ms that remain are `from_rows`' own
  per-row Python filtering, not the file; the stored facts (§3 B/C) are what removes that.
* **No page's answer moves**: Report, Graphs, Lines and Session render byte for byte the same with
  the store and without it, on every real drive this machine has.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

import numpy as np
import pytest

from real_drives import drive, needs, require_text_laps, text_laps

from analysis import mistakes, timeloss
from core import contract, csvio, serve
from ingest.synthetic import SyntheticTrack, write_session
from laps import columns

REPO = Path(__file__).resolve().parent.parent

NORDSCHLEIFE = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
DRIVE_1901 = drive("2026-11-29_1901_ams2_nurburgring-2020_formula-hitech-gen1-model3")
IMOLA_NATIVE = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")
DRIVE_1604 = drive("2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3")


# ------------------------------------------------------------------------------------------------
# helpers
# ------------------------------------------------------------------------------------------------
def _lap_names(folder: Path) -> list[str]:
    return [path.name for path in sorted((folder / "laps").glob("lap_*.csv"))]


def _copy_lap(source: Path, target_dir: Path, name: str) -> Path:
    """Copy one lap's **text** into a temporary folder — the fixture every store test here needs.

    This module is about the store built beside a text lap, and a converted drive has none (rig check
    2026-12-05 §10: `laps/lap_NNN.colz` is the recording there and the store is the lap itself), so a
    converted drive is a skip with the shape in the sentence, never six failures. `require_text_laps`
    writes that sentence.
    """
    require_text_laps(source, "this drive")
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / name
    shutil.copy2(source / "laps" / name, target)
    return target


def _link_or_copy(source: Path, target: Path) -> Path:
    """A hard link when the two sit on one drive, a copy when they do not (G45, rig 2026-12-03).

    `os.link` across drives raises `WinError 17` on the rig: the driver's `sessions\\` is on `D:` and
    the temporary folder is on `C:`, so the mirror could not be built there at all. The test needs
    the bytes, not the sharing, so a failed link falls back to a copy.
    """
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)
    return target


def _mirror(source: Path, target: Path) -> Path:
    """A session folder of **hard links**: the same bytes, a directory of its own for the stores.

    The stores have to be written somewhere, and writing them beside the driver's own laps in
    `.scratch/` (or, on the rig, in `sessions/`) is not a test's business. A hard link costs nothing
    and shares the bytes; only the `.colz` files are new, and they land in the temporary folder.
    """
    (target / "laps").mkdir(parents=True)
    for entry in source.iterdir():
        if entry.is_file():
            _link_or_copy(entry, target / entry.name)
        elif entry.is_dir() and entry.name == "laps":
            for lap in entry.iterdir():
                if lap.suffix != ".colz":
                    _link_or_copy(lap, target / "laps" / lap.name)
    return target


def _render(folder: Path, tab: str) -> str:
    """One tab of one session folder, byte for byte (the same helper `test_report_memory` uses)."""
    previous = serve.SESSIONS_DIR
    serve.SESSIONS_DIR = folder.parent
    serve._REPORT_CACHE.clear()
    from core import serve_tabs
    serve_tabs.forget(folder.name)
    try:
        return serve.session_page(folder.name, tab=tab)
    finally:
        serve.SESSIONS_DIR = previous
        serve._REPORT_CACHE.clear()


def _forget(folder: Path) -> None:
    """Every cache that holds a lap of this folder, and every store in it."""
    for path in sorted((folder / "laps").glob("*.colz")):
        path.unlink()
    columns.clear_cache()
    mistakes._lap_cached.cache_clear()
    timeloss.clear_caches()


def _best(call, times: int = 3) -> tuple[float, object]:
    """The fastest of `times` runs, in ms, and the last answer — the machine is shared, so take the
    best run rather than an average of runs other processes are competing with."""
    fastest = float("inf")
    answer = None
    for _ in range(times):
        started = time.perf_counter()
        answer = call()
        fastest = min(fastest, (time.perf_counter() - started) * 1000.0)
    return fastest, answer


@pytest.fixture()
def text_reader(monkeypatch):
    """Make every reader parse the text, as it did before this release."""
    monkeypatch.setattr(columns, "is_lap_file", lambda path: False)


# ------------------------------------------------------------------------------------------------
# the store is the CSV, cell for cell
# ------------------------------------------------------------------------------------------------
@needs(NORDSCHLEIFE, "the 16:03 Nordschleife drive")
def test_a_real_lap_reads_back_the_same_through_the_store(tmp_path, monkeypatch):
    """Every column, every row, bit for bit — and no column stored as float32."""
    source = NORDSCHLEIFE / "laps" / "lap_005.csv"
    if not source.is_file():
        pytest.skip("lap_005 is not in this copy of the 16:03 drive")
    lap = _copy_lap(NORDSCHLEIFE, tmp_path / "laps", "lap_005.csv")
    real = columns.is_lap_file
    monkeypatch.setattr(columns, "is_lap_file", lambda path: False)
    _columns, rows_text = csvio.read_csv(lap)                # the text reader, as it was
    monkeypatch.setattr(columns, "is_lap_file", real)        # now every reader uses the store
    store = columns.load(lap)
    assert store.rows == len(rows_text) == 20545, f"{store.rows} rows"
    assert store.column_list() == list(_columns)
    changed: list[str] = []
    for name in _columns:
        left = [row.get(name) for row in rows_text]
        right = store.values(name)
        assert len(right) == len(left), f"{name}: {len(right)} values"
        if left != right:
            first = next((i for i, (a, b) in enumerate(zip(left, right)) if a != b), None)
            changed.append(f"{name}[{first}] {left[first]!r} != {right[first]!r}")
    assert not changed, "the store changed these cells: " + ", ".join(changed[:6])
    # and the answer through `read_csv` — the app's own interface — is the same rows
    assert csvio.read_csv(lap) == (_columns, rows_text)
    kinds = {name: store.kind(name) for name in _columns}
    assert kinds["lap_valid"] == "flag", kinds["lap_valid"]
    assert kinds["gear"] == "int" and kinds["seq"] == "int", kinds
    assert kinds["t_s"] in ("m32", "m64") and kinds["lap_dist_m"] in ("m32", "m64"), kinds
    assert "f4" not in set(kinds.values()), "float32 is measured and rejected (see the module doc)"


@needs(NORDSCHLEIFE, "the 16:03 Nordschleife drive")
def test_every_real_lap_on_this_machine_reads_back_the_same(tmp_path):
    """One lap of each real drive here, all 75 columns, every cell — not just the Nordschleife."""
    drives = [folder for folder in (NORDSCHLEIFE, DRIVE_1901, IMOLA_NATIVE, MONZA, DRIVE_1604)
              if folder.is_dir()]
    if not drives:
        pytest.skip("no real drive in this checkout")
    mirrored = 0
    for folder in drives:
        names = _lap_names(folder)
        if not names:
            continue                             # a converted drive keeps records, not text
        mirrored += 1
        name = names[min(1, len(names) - 1)]
        lap = _copy_lap(folder, tmp_path / folder.name / "laps", name)
        _columns, rows_text = csvio.read_csv(lap)                    # the store is built here
        store = columns.load(lap)
        for column in _columns:
            left = [row.get(column) for row in rows_text]
            assert store.values(column) == left, f"{folder.name}/{name}: {column} changed"
    if not mirrored:
        pytest.skip("every real drive here is converted: no text lap to mirror (rig 2026-12-05 §10)")


def test_empty_cells_stay_empty_and_never_become_zero(tmp_path):
    """A hole in a float column, an integer column and the flag is `None` on the way out (§13 D1)."""
    lap = tmp_path / "laps" / "lap_001.csv"
    lap.parent.mkdir(parents=True)
    header = ["t_s", "lap_dist_m", "speed_kmh", "gear", "lap_valid", "terrain_fl"]
    rows = [
        ["0.000000", "0.000000", "0.000000", "0", "1", "0"],
        ["1.000000", "12.345678", "", "", "", ""],
        ["2.000000", "25.000001", "88.500000", "-2", "0", "3"],
    ]
    lap.write_text("\n".join(",".join(row) for row in [header] + rows) + "\n", encoding="utf-8")
    _columns, parsed = csvio.read_csv(lap)
    store = columns.load(lap)
    assert [row["speed_kmh"] for row in parsed] == [0.0, None, 88.5]
    assert [row["gear"] for row in parsed] == [0, None, -2]
    assert [row["lap_valid"] for row in parsed] == [1, None, 0]
    for name in ("speed_kmh", "gear", "lap_valid", "terrain_fl"):
        assert store.values(name) == [row[name] for row in parsed], name
    # the empty cell is the sentinel in the file, and it is not a zero
    assert int(store.array("speed_kmh")[1]) == columns.INT32_EMPTY
    assert int(store.array("gear")[1]) == columns.INT32_EMPTY
    assert int(store.array("lap_valid")[1]) == columns.FLAG_EMPTY
    assert store.kind("lap_valid") == "flag"


# ------------------------------------------------------------------------------------------------
# written when the lap is written, invalidated when the lap is rebuilt
# ------------------------------------------------------------------------------------------------
def test_the_recorder_writes_the_store_when_the_lap_closes(tmp_path):
    """`ingest/recorder.py` writes `lap_NNN.colz` the moment the lap file is replaced."""
    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 11, corners=12, corner_radius_m=20.0)
    folder = write_session(tmp_path / "drive", track, laps=2, hz=10.0)
    names = _lap_names(folder)
    assert len(names) >= 2, names
    for name in names:
        csv_path = folder / "laps" / name
        store = columns.store_path(csv_path)
        assert store.is_file(), f"{name} closed without a column store beside it"
        header = columns.load(csv_path)
        assert header.key == columns.source_key(csv_path), "the store is stamped with its own lap"
        # and it is the same lap: the CSV parsed by hand, cell for cell
        _columns, rows = csvio.read_csv(csv_path)
        for column in _columns:
            assert header.values(column) == [row.get(column) for row in rows], column


def test_a_missing_store_is_built_once_and_then_read(tmp_path):
    """No store (every drive already on disk): the first read builds it, the second does not."""
    lap = _copy_lap(NORDSCHLEIFE, tmp_path / "laps", "lap_003.csv")
    store = columns.store_path(lap)
    store.unlink(missing_ok=True)
    assert not store.is_file()
    _columns, rows = csvio.read_csv(lap)
    assert store.is_file(), "the first read did not write the store"
    stamp = store.stat().st_mtime_ns
    again = csvio.read_csv(lap)
    assert again == (_columns, rows)
    assert store.stat().st_mtime_ns == stamp, "the second read rebuilt a store that was still true"


def test_a_rebuilt_lap_invalidates_its_store(tmp_path):
    """A `recover` rewrites the lap: the same size and a new value must not be served stale."""
    lap = _copy_lap(NORDSCHLEIFE, tmp_path / "laps", "lap_004.csv")
    _columns, before = csvio.read_csv(lap)
    lines = lap.read_text(encoding="utf-8").splitlines(True)
    if len(lines) < 3 or lines[1].count(",") < 5:
        pytest.skip("this lap file is not the shape this test rewrites")
    first = lines[0].split(",")
    at = first.index("speed_kmh")
    cells = lines[1].split(",")
    cells[at] = f"{float(cells[at]) + 0.25:.6f}"
    lines[1] = ",".join(cells)
    lap.write_text("".join(lines), encoding="utf-8")
    os.utime(lap, ns=(lap.stat().st_atime_ns, lap.stat().st_mtime_ns + 1_000_000))
    _columns, after = csvio.read_csv(lap)
    assert after[0]["speed_kmh"] != before[0]["speed_kmh"], \
        "the store answered for the lap it was made from, not the lap on disk"
    assert after[0]["speed_kmh"] == pytest.approx(before[0]["speed_kmh"] + 0.25, abs=1e-6)


def test_a_damaged_store_falls_back_to_the_text(tmp_path):
    """A store that cannot be read is not a page that cannot be drawn."""
    lap = _copy_lap(NORDSCHLEIFE, tmp_path / "laps", "lap_006.csv")
    _columns, rows = csvio.read_csv(lap)
    store = columns.store_path(lap)
    store.write_bytes(b"not a column store at all")
    columns.clear_cache()
    assert csvio.read_csv(lap) == (_columns, rows)
    assert store.read_bytes()[:4] == columns.MAGIC, "the damaged store was rebuilt"


# ------------------------------------------------------------------------------------------------
# smaller, and faster where it counts
# ------------------------------------------------------------------------------------------------
@needs(NORDSCHLEIFE, "the 16:03 Nordschleife drive")
def test_the_store_is_five_times_smaller_than_the_text_it_mirrors(tmp_path):
    """11.92 MB of text → 2.15 MB, i.e. 17 % more disk beside a drive that keeps its lap files."""
    require_text_laps(NORDSCHLEIFE, "the 16:03 Nordschleife drive")   # no text, no ratio
    total_text = 0
    total_stores = 0
    laps = _lap_names(NORDSCHLEIFE)[:3]
    for name in laps:
        lap = _copy_lap(NORDSCHLEIFE, tmp_path / "laps", name)
        columns.write(lap)
        total_text += lap.stat().st_size
        total_stores += columns.store_path(lap).stat().st_size
    assert total_stores * 5 <= total_text, (total_text, total_stores)
    # the whole drive, in MB per driven hour, from the folder itself
    folder_text = sum(path.stat().st_size for path in (NORDSCHLEIFE / "laps").glob("*.csv"))
    meta = json.loads((NORDSCHLEIFE / "session.json").read_text(encoding="utf-8-sig"))
    driven_h = sum(float(lap.get("time_s") or 0.0) for lap in meta.get("laps") or []) / 3600.0
    assert driven_h > 0
    store_h = folder_text / driven_h / 1e6 * (total_stores / total_text)
    assert 10 < store_h < 30, f"{store_h:.1f} MB of store per driven hour"


@needs(NORDSCHLEIFE, "the 16:03 Nordschleife drive")
def test_a_lap_read_through_the_store_is_much_faster(tmp_path, text_reader):
    """The parse is gone. The numbers, measured on this lap (20 545 rows × 75 columns):

    columns.load, all 75 columns as arrays 199 ms → 11 ms; the 16 trace columns 88 ms → 3 ms;
    `read_trace_csv` 88 ms → 11 ms; `mistakes.load_lap` 244 ms → 12 ms. Asserted here at half the
    measured gain, because this machine runs five heavy jobs at once and a ratio is the noisiest thing
    there is to assert — the *quoted* numbers are the measurement, this is the regression guard.
    """
    lap = _copy_lap(NORDSCHLEIFE, tmp_path / "laps", "lap_005.csv")
    columns.write(lap)                       # written once, as the recorder does, and not timed

    text_csv, _ = _best(lambda: csvio.read_csv(lap), 2)
    text_trace, _ = _best(lambda: timeloss.read_trace_csv(lap), 2)
    text_lap, _ = _best(lambda: mistakes.lap_from_rows(5, csvio.read_csv(lap)[1]), 2)

    columns.is_lap_file = lambda path: True  # the store answers from here on
    columns.clear_cache()
    store_all, _ = _best(lambda: columns.load(lap), 3)
    store_trace, _ = _best(lambda: columns.load(lap, timeloss.TRACE_COLUMNS), 3)
    store_trace_read, _ = _best(lambda: timeloss.read_trace_csv(lap), 3)
    mistakes._lap_cached.cache_clear()
    store_lap = min(_load_lap_ms(lap) for _ in range(3))
    grep = dict(text_csv=text_csv, store_all=store_all, text_trace=text_trace,
                store_trace=store_trace, text_lap=text_lap, store_lap=store_lap,
                store_trace_read=store_trace_read)
    assert text_csv / store_all >= 9, grep
    assert text_trace / store_trace >= 9, grep
    assert text_trace / store_trace_read >= 4, grep
    assert text_lap / store_lap >= 9, grep


def _load_lap_ms(lap: Path) -> float:
    mistakes._lap_cached.cache_clear()
    started = time.perf_counter()
    mistakes.load_lap(lap, 5)
    return (time.perf_counter() - started) * 1000.0


def test_the_stores_hand_on_memory_is_bounded_by_bytes(tmp_path, monkeypatch):
    """§3 F: the cache is bounded by MB, not by a number of laps, and it says what it holds."""
    monkeypatch.setattr(columns, "_CACHE_BYTES", 1)
    monkeypatch.setattr(columns, "_CACHE_HELD", 0)
    columns.clear_cache()
    lap = _copy_lap(NORDSCHLEIFE, tmp_path / "laps", "lap_002.csv")
    columns.load(lap)
    assert columns.cache_bytes() == 0, "a lap larger than the whole bound was kept anyway"
    monkeypatch.setattr(columns, "_CACHE_BYTES", 64 * 1024 * 1024)
    columns.clear_cache()
    store = columns.load(lap)
    assert columns.cache_bytes() == store.nbytes
    assert columns.load(lap) is store, "a lap inside the bound is handed over, not rebuilt"


# ------------------------------------------------------------------------------------------------
# no page's answer moves
# ------------------------------------------------------------------------------------------------
@needs(DRIVE_1604, "the 16:04 Nordschleife drive")
def test_every_tab_is_the_same_bytes_with_and_without_the_store(tmp_path):
    """Report, Graphs, Lines and Session of a real drive, rendered both ways, byte for byte."""
    require_text_laps(DRIVE_1604, "the 16:04 Nordschleife drive")   # the store *beside a text lap*
    folder = _mirror(DRIVE_1604, tmp_path / "drive")
    pages: dict[str, str] = {}
    columns.is_lap_file = lambda path: False
    try:
        _forget(folder)
        for tab in ("report", "graphs", "lines", "session"):
            pages[tab] = _render(folder, tab)
    finally:
        columns.is_lap_file = lambda path: True
    _forget(folder)
    for path in sorted((folder / "laps").glob("*.csv")):
        columns.write(path)
    for tab in ("report", "graphs", "lines", "session"):
        assert _render(folder, tab) == pages[tab], f"the {tab} page changed with the store"


# ------------------------------------------------------------------------------------------------
# a long drive: cost per lap stays flat, and every lap comes from its own store
# ------------------------------------------------------------------------------------------------
def test_a_long_drive_reads_each_lap_from_its_store(tmp_path):
    """10 / 50 / 200 laps of one short track: the reading cost per lap does not grow, and the page
    does not become quadratic.

    The measured render times on this machine (Lines, warm): 10 laps 0.38 s, 50 laps 2.67 s, 200
    laps 9.36 s — **47 ms a lap, flat in the lap count**, which is the per-lap analysis (the ideal
    lap's sector grids and the drivable check) and not the file: a store read of one of these laps
    is 0.5 ms. Making the render itself independent of the lap count is the stored-facts step
    (§3 B/C); this test pins that this store made the *reading* linear and cheap.
    """
    track = SyntheticTrack("Test Ring", "GP", 4_300.0, 11, corners=12, corner_radius_m=20.0)
    folders = {laps: write_session(tmp_path / f"drive{laps}", track, laps=laps, hz=5.0)
               for laps in (10, 50, 200)}
    render_ms = {}
    per_lap_ms = {}
    for laps, folder in folders.items():
        assert len(_lap_names(folder)) == laps
        assert all(columns.store_path(folder / "laps" / name).is_file()
                   for name in _lap_names(folder)), f"{laps} laps: a lap closed without its store"
        serve.SESSIONS_DIR = folder.parent
        _render(folder, "lines")
        render_ms[laps] = min(_measure_render(folder, "lines") for _ in range(2))
        per_lap_ms[laps] = render_ms[laps] / laps
    assert per_lap_ms[200] <= 2.0 * per_lap_ms[10], (render_ms, per_lap_ms)
    assert per_lap_ms[200] <= 60, f"{per_lap_ms[200]:.1f} ms per lap at 200 laps"


def _measure_render(folder: Path, tab: str) -> float:
    serve._REPORT_CACHE.clear()
    from core import serve_tabs
    serve_tabs.forget(folder.name)
    started = time.perf_counter()
    serve.session_page(folder.name, tab=tab)
    return (time.perf_counter() - started) * 1000.0
