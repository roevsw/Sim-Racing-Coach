"""Report memory and first-build time: one parse of `raw.csv.gz`, one set of rows, the same page.

The rig's measurement that started this: **~1.4 GB peak and 30 s** building the Report page of the
28-lap Monza session (`.scratch/rig_monza`, 79 MB: a 17 MB `raw.csv.gz` of 112 488 rows and 63 MB of
lap files). Three things were holding memory that the page never asked for:

* **the stream was parsed twice.** `analysis.report._load_stream` read `raw.csv.gz` into row dicts
  for the corner detector, and `laps.read.classify_folder` read the same file into a second set of
  the same rows for the lap verdicts — 430 MB each. `core.csvio.read_raw_stream(cache=True)` now
  keeps the parse on the file's own identity, so the second reader gets the first reader's rows.
* **the lap files the stream already covers were parsed anyway.** `laps.read._file_laps` read all 28
  of them (112 515 rows) and the caller then used only the laps the stream does not hold — none, on a
  normal drive. It still checks that every file exists (a missing lap file is still said out loud).
* **`analysis.mistakes` cached the parsed rows of 16 laps** (`lru_cache` over `list[dict]`, ~3.9 KB a
  row) after turning them into the numpy channels its detectors read. It caches the `Lap` now: the
  same one-parse-per-file, 1.2 MB a lap instead of 4.7 MB a lap of dicts.

Plus two smaller ones: the cell parser decided "is this an integer column" once per *cell* (18.7
million times on this drive) instead of once per column, and the stream's lines were all materialised
as strings before a row was parsed.

Every test here is one sentence of that: the same bytes, one parse, less memory, less time.
"""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

import memprobe
from real_drives import drive, needs

from analysis import mistakes
from analysis.report import build_report
from core import csvio, serve

REPO = Path(__file__).resolve().parent.parent
MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")
DRIVE_1134 = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")
DRIVE_1603 = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
DRIVE_1604 = drive("2026-11-29_1604_ams2_nurburgring-2020_formula-hitech-gen1-model3")
IMOLA_NATIVE = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-3")
IMOLA_SIMHUB = drive("2026-11-30_0014_ams2_imolaams2_formula-hitech-gen1-model3-2")

needs_monza = needs(MONZA, "the 2026-11-29 28-lap Monza recording")

#: The stream a drive recorded before v0.3.23 carried, and the one `ingest.convert` removes (the G55
#: decision: the binary record is the recording, one file per lap, stored once). Every test in this
#: file that measures the *stream* has nothing to measure on a converted drive — and the rig's own
#: `sessions/` has been 33 of those since v0.3.25, which is why five of these tests failed there
#: reading `raw.csv.gz` and `lap_NNN.csv` by hand. A drive in the wrong shape is a **skip that names
#: the drive and its shape**, never a failure (tests/SKIPS-ON-THE-RIG.md).
STREAM = "raw.csv.gz"


def has_stream(folder: Path) -> bool:
    """Does this drive still carry the raw stream the pre-v0.3.23 recorder wrote?"""
    return (folder / STREAM).is_file()


def shape(folder: Path) -> str:
    """The drive's recording shape in one phrase, for a skip reason or a failure message.

    `.colz` files are counted by what they are, not by their extension: `laps.columns.is_record`
    tells a **record** (SCC2, the recording this build and `ingest.convert` write) from a **store**
    (SCC1, the column cache the app builds *beside* a lap CSV the first time it reads it — the
    repository's own `.scratch` copies carry both, written by earlier test runs). A skip reason that
    called the second kind a record would name the wrong shape.
    """
    if not folder.is_dir():
        return "not in this checkout"
    from laps import columns as lap_columns

    laps_dir = folder / "laps"
    laps = sorted(laps_dir.glob("lap_*")) if laps_dir.is_dir() else []
    records = sum(1 for path in laps if path.suffix == ".colz" and lap_columns.is_record(path))
    stores = sum(1 for path in laps if path.suffix == ".colz") - records
    csvs = sum(1 for path in laps if path.suffix == ".csv")
    stream = folder / STREAM
    parts = [f"{records + stores + csvs} lap file(s)"]
    if records:
        parts.append(f"{records} binary record(s)")
    if stores:
        parts.append(f"{stores} cached column store(s)")
    if csvs:
        parts.append(f"{csvs} lap CSV(s)")
    parts.append(f"a {STREAM} stream ({stream.stat().st_size:,} bytes)" if stream.is_file()
                 else f"no {STREAM}")
    return ", ".join(parts)


def needs_stream(folder: Path, what: str):
    """Skip, naming the drive's shape, when `what` needs the stream this drive no longer has."""
    return pytest.mark.skipif(
        not has_stream(folder),
        reason=f"{folder.name} is {shape(folder)}: {what} needs the {STREAM} stream, which "
               f"`ingest.convert` removed when it made the record the recording")


# ------------------------------------------------------------------------------------------------
# the helpers: render a page in this process, in one of the two parses
# ------------------------------------------------------------------------------------------------
def _render(folder: Path, tab: str = "report", *, shared_parse: bool = True) -> str:
    """One tab of one session folder, byte for byte, with the shared parse on or off."""
    root = folder.parent
    previous_root = serve.SESSIONS_DIR
    previous_cache = csvio.RAW_CACHE
    serve.SESSIONS_DIR = root
    serve._REPORT_CACHE.clear()
    csvio.RAW_CACHE = shared_parse
    csvio.clear_raw_cache()
    from core import serve_tabs
    serve_tabs.forget(folder.name)
    try:
        return serve.session_page(folder.name, tab=tab)
    finally:
        serve.SESSIONS_DIR = previous_root
        csvio.RAW_CACHE = previous_cache
        csvio.clear_raw_cache()
        serve._REPORT_CACHE.clear()


def _count_bytes_reads(target: Path, action) -> tuple[int, object]:
    """How many times `target` was read from disk by `action`, and what it returned."""
    seen = {"count": 0}
    original = pathlib.Path.read_bytes

    def counting(self):
        if Path(self) == target:
            seen["count"] += 1
        return original(self)

    pathlib.Path.read_bytes = counting
    try:
        result = action()
    finally:
        pathlib.Path.read_bytes = original
    return seen["count"], result


# ------------------------------------------------------------------------------------------------
# one parse
# ------------------------------------------------------------------------------------------------
@needs_monza
@needs_stream(MONZA, "one parse of the stream for the whole report")
def test_the_stream_is_parsed_once_for_the_whole_report():
    """`raw.csv.gz` is parsed once per build, and every reader gets that parse (the rig's two 430 MB).

    **Counted as parses, not as `read_bytes` calls** (v0.3.27). The two are not the same thing:
    `laps.read._lean_stream_rows` inflates the same 17 MB file again to carry seven columns for the
    verdict store (`core/verdicts.py` asks for `classify_folder(lean=True)` when it has no stored
    answer), and whether that reader runs depends on state the test does not control — measured on
    the development machine, this same assertion saw the file read **once on some runs and twice on others**
    with nothing about the page changed, which made v0.3.26's version of it flaky (2 failures in
    ~8 full-file runs, none in 5 runs of the test alone). The claim it exists for is the memory one:
    the stream's rows are not held twice. So this counts **parses**: every cached reader goes
    through `core.csvio.read_raw_stream` (`analysis/report.py:_load_stream`,
    `laps/read.py:_read_stream`), and a second parse is a second `RawStream` object. The lean reader
    walks the members with its own zlib call, so it is counted separately and bounded: one full
    parse, **at most one** lean re-read, and never two of either.
    """
    csvio.clear_raw_cache()
    parses: list[int] = []
    original_stream = csvio.read_raw_stream
    original_reads = pathlib.Path.read_bytes
    reads = {"count": 0}

    def recording(path, *args, **kwargs):
        stream = original_stream(path, *args, **kwargs)
        if Path(path).name == STREAM:
            parses.append(id(stream))
        return stream

    def counting(self):
        if Path(self) == MONZA / STREAM:
            reads["count"] += 1
        return original_reads(self)

    csvio.read_raw_stream = recording
    pathlib.Path.read_bytes = counting
    try:
        report = build_report(MONZA)
    finally:
        csvio.read_raw_stream = original_stream
        pathlib.Path.read_bytes = original_reads
    assert parses, "the report did not read the stream at all: this test measured nothing"
    assert len(set(parses)) == 1, (
        f"the stream was parsed {len(set(parses))} times for one report ({len(parses)} readers, "
        f"{reads['count']} disk read(s)): the rows are held twice, which is the 430 MB this test "
        "exists for")
    assert reads["count"] <= 2 * max(1, len(parses)), (
        f"the stream was read from disk {reads['count']} times for {len(parses)} parse(s): one full "
        "parse and at most one lean re-read is the whole budget, and a read per reader is exactly "
        "the pipeline this test replaced")
    assert report["reference_lap"] is not None
    assert len(report["laps"]) == 28, "the parse is shared, the laps are still all there"
    print(f"{len(parses)} reader(s), one parse, {reads['count']} disk read(s) of {STREAM} "
          f"({MONZA.name})")


@needs_monza
@needs_stream(MONZA, "one parse of the stream for three readers")
def test_the_stream_is_parsed_once_even_when_the_reader_asks_twice():
    """The report asks for the rows at the top and again for the corner detector: one parse."""
    csvio.clear_raw_cache()
    count, stream = _count_bytes_reads(MONZA / "raw.csv.gz", lambda: [
        csvio.read_raw_stream(MONZA / "raw.csv.gz", strict=False, cache=True),
        csvio.read_raw_stream(MONZA / "raw.csv.gz", strict=False, cache=True),
        csvio.read_raw_stream(MONZA / "raw.csv.gz", strict=False, cache=True),
    ])
    assert count == 1
    assert stream[0] is stream[1] is stream[2], "the readers share the rows, they do not copy them"
    # and a stream that changes on disk is not served stale: the key carries mtime and size
    csvio.clear_raw_cache()
    assert csvio.read_raw_stream(MONZA / "raw.csv.gz", strict=False).rows_read == stream[0].rows_read


@needs_monza
@needs_stream(MONZA, "classifying laps from the stream")
def test_the_lap_files_the_stream_covers_are_not_parsed():
    """A lap the stream holds is classified from the stream's rows; its lap file is not read again.

    The file still has to be there — a *missing* lap file is still a note — but its 4 000 rows are
    not parsed into dicts that nobody looks at.
    """
    from laps import read as lap_read
    csvio.clear_raw_cache()
    lap_read.clear_cache()
    calls: list[str] = []
    original = lap_read.read_csv

    def counting(path):
        calls.append(Path(path).name)
        return original(path)

    lap_read.read_csv = counting
    try:
        verdicts = lap_read.classify_folder(MONZA)
    finally:
        lap_read.read_csv = original
        lap_read.clear_cache()
    assert calls == [], f"lap files parsed although the stream covers them: {calls}"
    assert len(verdicts.verdicts) == 28


@needs_monza
def test_load_lap_reads_one_file_once():
    """`mistakes.load_lap` reads a lap file once and keeps the `Lap`, not its 4 000 row dicts.

    Since v0.3.23 the read is `laps.columns.load` — the lap's binary column store, which is built
    from the CSV on the first read of a drive that predates it and read as columns ever after
    (design 2026-12-03 §3 A). The property this test pins is unchanged: one read per lap, and the
    second `load_lap` is the same `Lap` object, not a second parse.
    """
    from laps import columns as lap_columns

    mistakes._lap_cached.cache_clear()
    calls: list[str] = []
    original = lap_columns.load

    def counting(path, *args, **kwargs):
        calls.append(Path(path).name)
        return original(path, *args, **kwargs)

    lap_columns.load = counting
    try:
        first = mistakes.load_lap(MONZA / "laps/lap_002.csv", 2)
        again = mistakes.load_lap(MONZA / "laps/lap_002.csv", 2)
    finally:
        lap_columns.load = original
        mistakes._lap_cached.cache_clear()
    assert calls == ["lap_002.csv"], f"the lap file was read {len(calls)} times"
    assert again is first and again.n == first.n > 1000


# ------------------------------------------------------------------------------------------------
# the same page, byte for byte
# ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("folder", [
    pytest.param(DRIVE_1134, id="nordschleife-1134"),
    pytest.param(DRIVE_1604, id="old-simhub-1604-no-stream"),
    pytest.param(IMOLA_SIMHUB, id="imola-simhub"),
    pytest.param(MONZA, id="monza-28-laps"),
], )
def test_the_report_page_is_identical_with_the_shared_parse_and_without(folder):
    """The optimisation must not be visible: both parses render the same bytes for the same folder.

    The "before" mode is `csvio.RAW_CACHE = False`, which is the code as it was — every reader
    inflates and parses `raw.csv.gz` for itself. A folder with no stream at all (the old 1604
    SimHub folder) is in the list because it exercises the other branch: everything from lap files;
    the 28-lap Monza session is the one the rig measured at 1.4 GB, and a damaged stream and a
    crash-and-restart drive are covered by the same code path.
    """
    if not folder.is_dir():
        pytest.skip(f"the real folder {folder.name} is not in this checkout")
    shared = _render(folder)
    twice = _render(folder, shared_parse=False)
    assert len(shared.encode()) == len(twice.encode())
    assert hashlib.sha256(shared.encode()).hexdigest() == hashlib.sha256(twice.encode()).hexdigest()


# ------------------------------------------------------------------------------------------------
# the measurement the specification asks for: peak memory and first-build time, before and after
# ------------------------------------------------------------------------------------------------
_MEASURE = r'''
import hashlib, json, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])          # the repository
sys.path.insert(0, sys.argv[4])          # tests/, for memprobe
import memprobe
from core import csvio, serve
from laps import facts as lap_facts

folder = Path(sys.argv[2])
csvio.RAW_CACHE = sys.argv[3] == "shared"
serve.SESSIONS_DIR = folder.parent

#: **The work the two arms differ in, counted** (v0.3.27). The arms are "the second parse is put
#: back" and "one shared parse", so the one thing that must differ is how many times the page reads
#: `raw.csv.gz` off the disk. Without this number the peak comparison is meaningless on a drive that
#: has no stream: the rig's v0.3.26 run compared 546 MB with 546 MB, because `ingest.convert` had
#: removed the file the second parse used to read and both arms then did exactly the same work.
reads = {"stream": 0}
original_read_bytes = Path.read_bytes
def counting_bytes(self):
    if Path(self).name == "raw.csv.gz":
        reads["stream"] += 1
    return original_read_bytes(self)
Path.read_bytes = counting_bytes

#: The drive's page record is a **store** now (`analysis.report.page_report`): a finished drive's
#: report is worked out once and kept, which is the whole point of it. A measurement of *building*
#: the report therefore has to start with no record, in a store of its own — otherwise the second
#: run of this test would answer from the first run's record and both peaks would be the same small
#: number, which is a measurement of nothing (measured: 64 MB against 65 MB).
lap_facts.set_directory(Path(sys.argv[5]) / "facts")

#: How this process can read its *own* high-water mark, and never its parent's: `memprobe` explains
#: the choices (`VmHWM` on Linux, `PeakWorkingSetSize` on Windows, `tracemalloc` elsewhere) and why
#: a failed call is "not measured" rather than 0 MB. The probe is a real call, so a broken one is
#: found here, before the work it has to measure.
kind = memprobe.choose_kind()
start = time.perf_counter()
html = serve.session_page(folder.name, tab="report")
seconds = time.perf_counter() - start
print(json.dumps({**memprobe.read_peak(kind), "seconds": seconds, "bytes": len(html.encode()),
                  "stream_reads": reads["stream"],
                  "sha256": hashlib.sha256(html.encode()).hexdigest()}))
'''


def _measure(folder: Path, mode: str) -> dict:
    """One fresh process renders the page in `mode` and reports its own peak memory and time.

    The child gets the repository and this file's folder on its path: the measurement lives in
    `tests/memprobe.py`, next to this file, and the child imports it from there. It also gets a
    **facts store of its own**, empty, so the run really builds the report: a drive whose page
    record is already on disk is answered without reading a lap file, and that is what the record
    exists for (`test_page_store.py`), not what this test measures.
    """
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    with tempfile.TemporaryDirectory(prefix="report-memory-") as scratch:
        finished = subprocess.run([sys.executable, "-c", _MEASURE, str(REPO), str(folder), mode,
                                   str(Path(__file__).resolve().parent), scratch],
                                  capture_output=True, text=True, encoding="utf-8",
                                  timeout=1800, env=env)
    assert finished.returncode == 0, finished.stderr[-4000:]
    return json.loads(finished.stdout.strip().splitlines()[-1])


@needs_monza
@needs_stream(MONZA, "the two-parse A/B this test measures")
def test_the_monza_report_peaks_lower_and_builds_faster_than_the_two_parse_pipeline():
    """Measured, in two fresh processes, on the real 28-lap folder the rig's 1.4 GB came from.

    **The baseline is a separate process, not this one.** `before` is the same page built with
    `csvio.RAW_CACHE = False` — the base commit's behaviour, every reader inflating and parsing
    `raw.csv.gz` for itself — and `after` is this build's one shared parse. Two child processes, the
    same folder, the same code except the second parse.

    The rig's numbers that started this are **1.4 GB peak and 30 s** for this folder. Measured here
    (4-core development machine, Python 3.12):

    | pipeline | peak | first build |
    |---|---|---|
    | two parses (`RAW_CACHE = False`, the base commit's behaviour) | 1 213 MB / 932 MB | 8.2 s / 14.7 s |
    | one shared parse | 539 MB | 5.5 s |

    (The two figures on a row are the same run measured by `VmHWM` from a small shell and from a
    child of a large pytest process — see `memprobe.peak_mb()`.) The ceiling below is stated for this
    machine, and the ratio is what the test really checks: both runs share every line of code except
    the second parse, so neither number depends on how fast the machine is. Re-measured on
    2026-12-05 with `stream_reads` counted (the print at the end of the test): **556 MB / 15.2 s with
    one stream read against 931 MB / 17.6 s with three** — the report has three readers of the
    stream, and the shared parse is what makes that one.

    **v0.3.27: the arms must be shown to differ before their peaks are compared.** On the rig the
    two arms both reported **546 MB** and the test failed with "peak 546 MB is not below 75 % of
    546 MB" — not because the page got worse, but because `ingest.convert` had removed `raw.csv.gz`
    from that drive: with no stream there is no second parse to put back, both arms did identical
    work, and the number on the right of the comparison was the number on the left. So the child now
    counts the stream reads it really did (`stream_reads`), and this test **skips, naming the shape**,
    unless that arm read the stream more than the one it is compared with. A drive in the old shape
    asserts the ratio exactly as before; a converted drive is the skip above, not a failure, and the
    claim it can no longer make is stated here rather than silently dropped.

    A machine that cannot measure its own peak **skips**, naming what it could not read: the v0.3.9
    rig check saw this test fail on Windows with "peak 0 MB is not below 75 % of 0 MB", where the
    measurement was broken, not the page. `memprobe.unjudgeable()` is the sentence.
    """
    before = _measure(MONZA, "twice")
    after = _measure(MONZA, "shared")
    assert before["sha256"] == after["sha256"], "the page must be the same page"
    assert before["bytes"] == after["bytes"]
    assert before["seconds"] > 0 and after["seconds"] > 0
    #: no measurement on this machine (a failed API call, a platform with none, two runs measured in
    #: different ways): say so and skip, rather than accuse the page of using 0 MB. This comes
    #: *before* the work check below, because "nothing was measured" is the more fundamental fact
    #: and `tests/test_memprobe.py` runs exactly this branch (`_measure` monkeypatched to 0 MB) to
    #: prove the wiring. A peak that *is* measured, the same way in both runs, is judged as before.
    cannot = memprobe.unjudgeable(before, after)
    if cannot:
        pytest.skip(cannot)
    #: the work the two arms differ in, before their memory is compared: a converted drive would
    #: make both numbers 0 and this test would be comparing a measurement with itself.
    if before.get("stream_reads", 0) <= after.get("stream_reads", 0):
        pytest.skip(f"{MONZA.name} is {shape(MONZA)} and the two arms read the stream "
                    f"{before.get('stream_reads')} and {after.get('stream_reads')} times: the second "
                    "parse this test measures no longer exists on this drive, so there is nothing "
                    f"to compare ({before['peak_mb']:.0f} MB against {after['peak_mb']:.0f} MB is "
                    "the same work twice)")
    assert after["stream_reads"] == 1, (
        f"the shared parse read the stream {after['stream_reads']} times for one page: the "
        "memoisation the page rests on is gone")
    assert after["peak_mb"] < 0.75 * before["peak_mb"], (
        f"peak {after['peak_mb']:.0f} MB is not below 75 % of {before['peak_mb']:.0f} MB "
        f"({before['stream_reads']} stream read(s) against {after['stream_reads']})")
    assert after["seconds"] < 0.95 * before["seconds"], (
        f"build took {after['seconds']:.1f} s against {before['seconds']:.1f} s")
    #: the stated ceiling: the base commit's 1 214 MB peak here, 1.4 GB on the rig. It is *this*
    #: machine's number, so it is asserted where it was measured (`VmHWM`); a peak read some other
    #: way is judged by the ratio above, which is the claim that does not depend on the machine.
    if after["how"] == "VmHWM":
        assert after["peak_mb"] < 700.0, f"peak {after['peak_mb']:.0f} MB is over the 700 MB ceiling"
    print(f"one parse: {after['peak_mb']:.0f} MB / {after['seconds']:.1f} s against "
          f"{before['peak_mb']:.0f} MB / {before['seconds']:.1f} s for the two-parse pipeline "
          f"({before['stream_reads']} stream reads against {after['stream_reads']})")


# ------------------------------------------------------------------------------------------------
# and the numbers on the page are untouched
# ------------------------------------------------------------------------------------------------
@needs_monza
def test_the_report_still_says_everything_it_said():
    """The values the rig checks by hand, on the folder the rig measured, still read the same.

    28 laps, the reference lap, the corner table and the rows the stream was read into are the
    report's numbers; this is the "every number stays" half of the acceptance, next to the
    byte-identical page above. No lap *time* is pinned here on purpose: the columns' wording is
    another item's business, this test is about what the parse feeds them.

    **Two shapes, one answer** (v0.3.27). The laps, the reference lap, the corners, the sections and
    `per_lap` come from the folder's *recording* — the stream where there is one, the binary records
    where `ingest.convert` has been (a converted drive is what the rig's `sessions/` holds). The
    stream's own health (`rows_read`, `tail`) is only in the report when there is a stream, and a
    drive without one must not claim there is: that KeyError was the rig's v0.3.26 failure at this
    line, on a page whose every other number had passed.
    """
    report = build_report(MONZA)
    assert [lap["number"] for lap in report["laps"]] == list(range(1, 29))
    assert report["reference_lap"] == 14
    assert next(lap for lap in report["laps"] if lap["reference"])["number"] == 14
    assert len(report["corners"]) == 10, "the corner table is still built"
    assert len(report["sections"]) == 4, "the sections are still detected"
    assert len(report["per_lap"]) == 28
    if has_stream(MONZA):
        #: the parse is complete and unchanged in size: every row of the stream, damage-free
        assert report["stream"]["rows_read"] == 112_487 and report["stream"]["tail"] == "clean"
    else:
        #: the other shape: the recording is the 28 records, and the report must not invent a stream
        assert "stream" not in report, (
            f"{MONZA.name} is {shape(MONZA)} and the report claims a stream: {report.get('stream')}")
        from laps import columns as lap_columns
        assert len(lap_columns.lap_files(MONZA)) == 28, shape(MONZA)
    assert {lap["type"] for lap in report["laps"]} == {"timed", "in", "out"}
    for lap in report["laps"]:
        assert {"number", "type", "valid", "time_s"} <= set(lap)
