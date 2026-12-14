"""G5c — the Graphs and Lines tabs read the two laps they draw, not the whole session.

FIX-LIST G5c (rig check 2026-11-30 §6.3): on the driver's 28-lap Monza session Report took 0.04 s and
Session 1.1 s, but Graphs took 5.9 s and Lines 5.7 s, **every time**. `analysis/charts.py` called
`timeloss.load_session`, which parses every `laps/lap_*.csv` of the session — 8.4 M CSV values — to
draw two of them.

What is pinned here, in the order the acceptance in the fix list asks for it:

* **identical payload** — the bodies `distance_series` and `lines` shipped in v0.3.4 are kept below as
  the oracle (`_v034_*`), fed from a full `load_session`, and compared byte for byte with the new
  output on the real 13-lap drive and on a session this file builds itself;
* **the same lap is the reference** — `best_lap` computed from the parsed traces and from the cheap
  facts agree on both real drives, including the 16.79 s pause of the 11:34 drive;
* **only the ticked laps and the reference are parsed**, and the second call parses nothing — counted,
  never timed, so the cache itself is pinned without a stopwatch (`_count_parses`);
* **the second call is at least 10x faster, or at most `SECOND_CALL_CEILING_S`** on the real drive —
  the disjunction G22(b) asked for, because a timing test must not fail on a loaded machine. The
  measured numbers are in the assertion message either way; the docstring of the test says exactly
  what is and is not guaranteed.
* **the first call's absolute ceiling covers the machine it is run on (G29)** — 3.55 s on the rig
  (3.57 s in its full run), 0.67 s here. It is a sanity bound and neither the regression guard (the
  ratio is: the v0.3.4 regression slowed the *second* call too) nor a stopwatch on the machine, and
  one test with no recording pins it against the rig's own numbers.

The real recordings are 42 MB / 168 MB and are not shipped, so the tests that need them **skip**
where they are absent; the synthetic session below always runs.
"""

from __future__ import annotations

import json
import math
import time
from pathlib import Path

import pytest
from real_drives import drive, needs

from analysis import charts, timeloss
from core.contract import CANONICAL_COLUMNS
from core.csvio import write_csv

REPO = Path(__file__).resolve().parents[1]
#: 13 laps, 168 MB: crash, restart, pit stop, a stalled lap and a damaged raw stream.
DRIVE_1603 = drive("2026-11-29_1603_ams2_nurburgring-2020_formula-hitech-gen1-model3-2")
#: 4 laps, 42 MB: out-lap, the 16.79 s pause in lap 2, best lap 3.
DRIVE_1134 = drive("2026-11-29_1134_ams2_nurburgring-2020_formula-hitech-gen1-model3")

needs_1603 = needs(DRIVE_1603, "the 2026-11-29 16:03 drive")
needs_1134 = needs(DRIVE_1134, "the 2026-11-29 11:34 drive")


# --------------------------------------------------------------------------------------------------
# The oracle: the two payloads exactly as v0.3.4 built them
# --------------------------------------------------------------------------------------------------
# These are the shipped bodies with `load_session` + `best_lap` handed in. The helpers they call
# (`_grid`, `_channel_at`, `_delta`, `_lateral`) were not touched by this change, so the comparison
# below isolates what *did* change: where the traces and the reference come from.


def _v034_distance_series(traces, reference, lap_numbers) -> dict:
    by_number = {trace.number: trace for trace in traces}
    if reference is None:
        return {"laps": [], "reference": None, "step_m": None, "channels": list(charts.CHANNELS)}
    base_grid = charts._grid(reference)
    laps = []
    for number in lap_numbers:
        trace = by_number.get(number)
        if trace is None:
            continue
        grid = charts._grid(trace)
        laps.append({
            "number": number,
            "distance_m": [round(d, 1) for d in grid],
            "delta_s": charts._delta(trace, reference, grid),
            "channels": {name: charts._channel_at(trace, name, grid) for name in charts.CHANNELS},
        })
    return {
        "reference": reference.number,
        "distance_m": [round(d, 1) for d in base_grid],
        "track_length_m": round(max((t.s[-1] for t in traces), default=0.0), 1),
        "step_m": round((base_grid[-1] - base_grid[0]) / max(len(base_grid) - 1, 1), 2)
        if base_grid else None,
        "channels": list(charts.CHANNELS),
        "laps": laps,
    }


def _v034_lines(traces, reference, lap_numbers) -> dict:
    by_number = {trace.number: trace for trace in traces}
    if reference is None:
        return {"laps": [], "reference": None}
    ref_x = charts._channel_at(reference, "x_m", charts._grid(reference))
    ref_z = charts._channel_at(reference, "z_m", charts._grid(reference))
    grid = charts._grid(reference)
    heading = []
    for index in range(len(grid)):
        a = max(0, index - 1)
        b = min(len(grid) - 1, index + 1)
        dx = (ref_x[b] or 0.0) - (ref_x[a] or 0.0)
        dz = (ref_z[b] or 0.0) - (ref_z[a] or 0.0)
        heading.append(math.atan2(dz, dx))
    out = []
    for number in lap_numbers:
        trace = by_number.get(number)
        if trace is None:
            continue
        own = charts._grid(trace)
        xs = charts._channel_at(trace, "x_m", own)
        zs = charts._channel_at(trace, "z_m", own)
        offsets = [round(charts._lateral(ref_x, ref_z, grid, heading, distance, x, z), 2)
                   if x is not None and z is not None else None
                   for distance, x, z in zip(own, xs, zs)]
        out.append({"number": number,
                    "x_m": [round(v, 1) if v is not None else None for v in xs],
                    "z_m": [round(v, 1) if v is not None else None for v in zs],
                    "distance_m": [round(d, 1) for d in own],
                    "offset_m": offsets})
    return {"reference": reference.number, "laps": out}


def _bytes(payload) -> str:
    """The payload as the page receives it: `sort_keys=False`, so key order is part of the test."""
    return json.dumps(payload, sort_keys=False)


# --------------------------------------------------------------------------------------------------
# A session this file builds: two laps, one of them with a long pause
# --------------------------------------------------------------------------------------------------
# `ingest.synthetic` has no pause, and the pause is the one thing that makes `driven_s` different
# from the recorded clock — which is why the reference cannot be chosen from `session.json`'s
# `time_s` (G4's laps are exactly this case).


def _lap_rows(length_m: float = 1000.0, *, metres_per_second: float = 60.0,
              pause_at_m: float | None = None, pause_s: float = 0.0) -> list[dict]:
    rows = []
    for index in range(int(length_m / 2.0) + 1):
        distance = index * 2.0
        clock = distance / metres_per_second
        if pause_at_m is not None and distance >= pause_at_m:
            clock += pause_s
        rows.append({"t_s": clock, "lap_dist_m": distance,
                     "x_m": distance, "y_m": 0.0, "z_m": 0.0,
                     "speed_kmh": metres_per_second * 3.6, "throttle": 1.0, "brake": 0.0,
                     "clutch": 0.0, "steering": 0.0, "gear": 5, "rpm": 9000, "max_rpm": 12000,
                     "lat_g": 0.0, "long_g": 0.0, "lap_valid": 1})
    return rows


def _two_lap_session(base: Path) -> Path:
    """Lap 1 stands still for 20 s and is the *driven* reference; lap 2 is slower without a pause."""
    folder = base / "sessions" / "2026-01-01_1200_ams2_test-ring_formula"
    (folder / "laps").mkdir(parents=True)
    write_csv(folder / "laps" / "lap_001.csv", CANONICAL_COLUMNS,
              _lap_rows(pause_at_m=400.0, pause_s=20.0))
    write_csv(folder / "laps" / "lap_002.csv", CANONICAL_COLUMNS, _lap_rows(metres_per_second=50.0))
    meta = {"game": "AMS2", "track": "Test Ring", "layout": "GP", "car": "C", "car_class": "K",
            "date_utc": "2026-01-01T12:00:00Z", "source": "synthetic", "sample_hz": 30.0,
            "track_length_m": 1000.0, "format_version": 1,
            "laps": [{"number": 1, "type": "timed", "valid": True, "time_s": 36.7,
                      "sector_times_s": []},
                     {"number": 2, "type": "timed", "valid": True, "time_s": 20.0,
                      "sector_times_s": []}]}
    (folder / "session.json").write_text(json.dumps(meta), encoding="utf-8")
    return folder


def _count_parses(monkeypatch) -> list[str]:
    """Every lap `analysis.timeloss` actually reads, in order — by lap name, text or record.

    A lap is read through its binary column store when it has one (`LapTrace.from_store`, design
    2026-12-03 §3 A) and through its text when it does not, so this counts **both** readers: the
    question the tests below ask is which lap was opened, not which reader opened it.

    So the name recorded is the lap's **stem** (`lap_009`), not its file name: on the rig's converted
    drives the file is `lap_009.colz` (rig check 2026-12-05 §10) and `lap_009.csv` here, and "the
    reference and the ticked lap, nothing else" is the same claim for both.
    """
    parsed: list[str] = []

    real_csv = timeloss.read_trace_csv
    real_store = timeloss.LapTrace.from_store

    def counting_csv(path):
        parsed.append(Path(path).stem)
        return real_csv(path)

    def counting_store(path, **kwargs):
        trace = real_store(path, **kwargs)
        if trace is not None:                 # a store that could not be read falls back to the text
            parsed.append(Path(path).stem)
        return trace

    monkeypatch.setattr(timeloss, "read_trace_csv", counting_csv)
    monkeypatch.setattr(timeloss.LapTrace, "from_store", counting_store)
    return parsed


# --------------------------------------------------------------------------------------------------
# The payload does not change
# --------------------------------------------------------------------------------------------------


def test_the_payload_of_a_session_the_test_builds_is_what_v034_drew(tmp_path: Path) -> None:
    folder = _two_lap_session(tmp_path)
    timeloss.clear_caches()
    meta, traces = timeloss.load_session(folder)
    reference = timeloss.best_lap(traces)
    for laps in ([1], [2], [1, 2], [2, 99]):
        assert _bytes(charts.distance_series(folder, laps)) == \
            _bytes(_v034_distance_series(traces, reference, laps)), laps
        assert _bytes(charts.lines(folder, laps)) == \
            _bytes(_v034_lines(traces, reference, laps)), laps


@needs_1603
def test_distance_series_on_the_real_drive_is_byte_identical_to_v034() -> None:
    """The 13-lap Nordschleife drive, four sets of ticked laps, byte for byte."""
    timeloss.clear_caches()
    meta, traces = timeloss.load_session(DRIVE_1603)
    reference = timeloss.best_lap(traces)
    for laps in ([9, 10], [10, 9], [1, 2], [10], [3, 10, 11]):
        new = charts.distance_series(DRIVE_1603, laps)
        old = _v034_distance_series(traces, reference, laps)
        assert _bytes(new) == _bytes(old), laps
        assert new["track_length_m"] == old["track_length_m"], laps
        assert new["reference"] == old["reference"] == 10, laps


@needs_1603
def test_lines_on_the_real_drive_is_byte_identical_to_v034() -> None:
    timeloss.clear_caches()
    meta, traces = timeloss.load_session(DRIVE_1603)
    reference = timeloss.best_lap(traces)
    for laps in ([9, 10], [1, 2], [3, 10, 11]):
        assert _bytes(charts.lines(DRIVE_1603, laps)) == \
            _bytes(_v034_lines(traces, reference, laps)), laps


# --------------------------------------------------------------------------------------------------
# The facts the reference is chosen from are the parsed lap's own numbers
# --------------------------------------------------------------------------------------------------


@needs_1603
def test_the_facts_agree_with_the_parsed_lap_on_the_13_lap_drive() -> None:
    """Every lap, field by field: span, driven clock, pause, validity, type, rows, furthest distance."""
    timeloss.clear_caches()
    meta, traces = timeloss.load_session(DRIVE_1603)
    facts, furthest = timeloss.session_facts(DRIVE_1603)
    assert sorted(facts) == sorted(trace.number for trace in traces)
    for trace in traces:
        fact = facts[trace.number]
        assert fact.span_m == pytest.approx(trace.span_m, abs=1e-6), trace.number
        assert fact.driven_s == pytest.approx(trace.driven_s, abs=1e-6), trace.number
        assert fact.recorded_s == pytest.approx(trace.recorded_s, abs=1e-6), trace.number
        assert fact.pause_s == pytest.approx(trace.pause_s, abs=1e-6), trace.number
        assert fact.rows == trace.rows, trace.number
        assert fact.valid == trace.valid, trace.number
        assert fact.lap_type == trace.lap_type, trace.number
        assert fact.last_m == pytest.approx(trace.s[-1], abs=1e-6), trace.number
    assert furthest == pytest.approx(max(trace.s[-1] for trace in traces), abs=1e-6)
    # lap 8 of this drive carries a stalled clock: the facts must not quietly turn it into a pause
    assert facts[8].recorded_s == pytest.approx(traces[7].recorded_s, abs=1e-6)
    assert facts[8].driven_s > 4000.0


@needs_1134
def test_the_facts_agree_with_the_parsed_lap_on_the_paused_drive() -> None:
    """Lap 2 of the 11:34 drive carries the measured 16.79 s pause — the pause path of the scan."""
    timeloss.clear_caches()
    meta, traces = timeloss.load_session(DRIVE_1134)
    facts, furthest = timeloss.session_facts(DRIVE_1134)
    for trace in traces:
        fact = facts[trace.number]
        assert fact.span_m == pytest.approx(trace.span_m, abs=1e-6), trace.number
        assert fact.driven_s == pytest.approx(trace.driven_s, abs=1e-6), trace.number
        assert fact.pause_s == pytest.approx(trace.pause_s, abs=1e-6), trace.number
        assert fact.valid == trace.valid, trace.number
        assert fact.lap_type == trace.lap_type, trace.number
    assert facts[2].pause_s == pytest.approx(16.786, abs=0.01)
    assert furthest == pytest.approx(max(trace.s[-1] for trace in traces), abs=1e-6)


@needs_1603
@needs_1134
def test_the_reference_is_the_lap_best_lap_chooses_on_both_drives() -> None:
    for folder in (DRIVE_1603, DRIVE_1134):
        facts, _furthest = timeloss.session_facts(folder)
        assert facts, folder
        chosen = timeloss.reference_facts(folder)
        _meta, traces = timeloss.load_session(folder)
        assert chosen.number == timeloss.best_lap(traces).number, folder


def test_a_pause_does_not_make_a_lap_faster_than_it_was_driven(tmp_path: Path) -> None:
    """The reference is chosen on the driven clock, and 20 s of standing still is not pace."""
    folder = _two_lap_session(tmp_path)
    timeloss.clear_caches()
    facts, _furthest = timeloss.session_facts(folder)
    assert facts[1].pause_s == pytest.approx(20.0, abs=0.2)
    assert facts[1].recorded_s > facts[2].recorded_s, "the paused lap took longer on the clock"
    assert facts[1].driven_s < facts[2].driven_s, "…but it was driven faster"
    assert timeloss.reference_facts(folder).number == 1
    _meta, traces = timeloss.load_session(folder)
    assert timeloss.best_lap(traces).number == 1


# --------------------------------------------------------------------------------------------------
# Only what is drawn is read, and only once
# --------------------------------------------------------------------------------------------------


def test_a_folder_without_session_json_still_names_the_same_reference(tmp_path: Path) -> None:
    """`session.json` may be missing or unreadable; the reference rule must still be the same one."""
    folder = _two_lap_session(tmp_path)
    (folder / "session.json").unlink()
    timeloss.clear_caches()
    meta, traces = timeloss.load_session(folder)
    assert meta == {}
    assert timeloss.reference_facts(folder).number == timeloss.best_lap(traces).number
    facts, furthest = timeloss.session_facts(folder)
    assert facts[1].lap_type == "" and facts[1].valid is True
    assert furthest == pytest.approx(max(trace.s[-1] for trace in traces), abs=1e-6)


def test_a_lap_file_that_cannot_be_read_is_not_drawn_and_does_not_raise(tmp_path: Path) -> None:
    """One unreadable lap used to take the whole payload with it (the D1 failure, one layer up).

    The report already lists such a lap and analyses the rest (`test_page.py`); the graphs now draw
    the laps they can instead of answering 500, and they leave the unreadable lap out rather than
    inventing a line for it.
    """
    folder = _two_lap_session(tmp_path)
    rows = _lap_rows()
    for row in rows:
        row["lap_dist_m"] = None                       # the shape of the rig's 10 841-row lap
    write_csv(folder / "laps" / "lap_002.csv", CANONICAL_COLUMNS, rows)
    timeloss.clear_caches()
    with pytest.raises(timeloss.EmptyLap):
        timeloss.load_session(folder)
    facts, _furthest = timeloss.session_facts(folder)
    assert sorted(facts) == [1], "lap 2 has no distance and is not a lap"
    payload = charts.distance_series(folder, [1, 2])
    assert [lap["number"] for lap in payload["laps"]] == [1]
    assert payload["reference"] == 1


def test_the_ticked_laps_and_the_reference_are_all_that_is_parsed(tmp_path: Path,
                                                                  monkeypatch) -> None:
    folder = _two_lap_session(tmp_path)
    timeloss.clear_caches()
    parsed = _count_parses(monkeypatch)
    charts.distance_series(folder, [2])
    assert parsed == ["lap_001", "lap_002"], "the reference and the ticked lap, nothing else"


@needs_1603
def test_two_laps_of_thirteen_are_parsed_on_the_real_drive(monkeypatch) -> None:
    timeloss.clear_caches()
    parsed = _count_parses(monkeypatch)
    payload = charts.distance_series(DRIVE_1603, [9, 10])
    assert payload["reference"] == 10
    assert parsed == ["lap_009", "lap_010"], "lap 10 is the reference and is ticked too"
    timeloss.clear_caches()
    parsed.clear()
    charts.distance_series(DRIVE_1603, [1, 2])
    assert parsed == ["lap_001", "lap_002", "lap_010"], "the reference is added once"


def test_the_second_call_is_answered_from_the_cache(tmp_path: Path, monkeypatch) -> None:
    folder = _two_lap_session(tmp_path)
    timeloss.clear_caches()
    parsed = _count_parses(monkeypatch)
    first = charts.distance_series(folder, [1, 2])
    after_first = list(parsed)
    second = charts.distance_series(folder, [1, 2])
    assert after_first, "the first call has to parse something"
    assert parsed == after_first, "the second call must parse nothing"
    lines_first = charts.lines(folder, [1, 2])
    parsed.clear()
    assert charts.lines(folder, [1, 2]) == lines_first, "Lines reads the same cached traces"
    assert parsed == [], "Graphs and Lines share one parsed lap"
    assert _bytes(first) == _bytes(second)


def test_a_changed_lap_file_is_parsed_again(tmp_path: Path, monkeypatch) -> None:
    """The cache is keyed on the file's stamp: a repaired or re-recorded lap must not be stale."""
    folder = _two_lap_session(tmp_path)
    timeloss.clear_caches()
    charts.distance_series(folder, [1, 2])
    parsed = _count_parses(monkeypatch)
    write_csv(folder / "laps" / "lap_002.csv", CANONICAL_COLUMNS,
              _lap_rows(metres_per_second=45.0))          # the file changed: new mtime and size
    charts.distance_series(folder, [1, 2])
    assert "lap_002" in parsed


def test_two_tabs_asking_at_once_get_the_same_lap(tmp_path: Path) -> None:
    """The page is served from a thread pool: the cache is filled by one thread, read by others."""
    from concurrent.futures import ThreadPoolExecutor

    folder = _two_lap_session(tmp_path)
    timeloss.clear_caches()
    with ThreadPoolExecutor(max_workers=4) as pool:
        payloads = [future.result() for future in
                    [pool.submit(charts.distance_series, folder, [1, 2]) for _ in range(4)]]
    assert all(_bytes(payload) == _bytes(payloads[0]) for payload in payloads)
    # (design §3 F): the trace cache is bounded by **bytes**, not by eight laps. Two laps of this
    # fixture cost what their arrays cost, and that is inside the process's own budget.
    from core import memory

    assert timeloss._TRACE_CACHE.bytes <= memory.budget_bytes()


#: What the stopwatch in the test below may and may not claim (G22b, rig check v0.3.10 §2). The
#: second call is answered from `timeloss._TRACE_CACHE`, but it still builds the payload from the
#: cached traces: 14 ms here, against 0.7 s for the first call. A busy machine adds a scheduler pause
#: of the same order to a 14 ms call as it does to nothing at all, which is why the ratio failed on
#: the rig "under load" and passed alone. An absolute ceiling cannot be beaten by a pause, and it is
#: still two orders of magnitude under the 5.9 s the tab used to take.
SECOND_CALL_CEILING_S = 0.25
#: The ratio is measured, not assumed: `max(first / 10, ceiling)` is one assertion that keeps the
#: speed-up idea and cannot fail because the machine was busy. On the development machine first/10 is ~67 ms, so the
#: ceiling is what is actually compared; on a slower machine the 10x takes over.
#:
#: **What the first-call ceiling is, and is not (G29, the rig's 2026-12-01 run).** The rig measured
#: this call at **3.55 s** alone and **3.57 s** in a full run of its suite — the same 168 MB drive,
#: and 3.26–3.38 s there with v0.3.11's code, 3.23–3.42 s with v0.3.13's: that machine's speed, not
#: a regression. The old 3.0 s sat below the rig's own number and failed on a tree where nothing was
#: wrong. 5.0 s is the rig's 3.57 s plus 40 %, with the same call at 0.67 s here.
#:
#: It is **not** the guard against the v0.3.4 regression. A cache that empties itself makes the
#: *second* call slow as well (5.9 s for the tab), so the ratio above, `second_s <= first_s / 10`,
#: fails there by orders of magnitude. The ceiling cannot do that job and must not be asked to: the
#: buggy call took 4.6 s **here**, which is under this ceiling, because a ceiling sized for the rig
#: is sized for a machine ~5x slower than this one. The ceiling only says "this call is not
#: pathologically slow"; `SECOND_CALL_CEILING_S` is untouched at 0.25 s.
#:
#: The rest of the suite's wall-clock bounds were swept with this one (G29) and clear a machine 4x
#: slower than the development machine: the page-speed pair (under 10 ms against 1.5 s and 2.0 s, where the bug they
#: detect costs 5.1 s and 8.5 s of injected delay), the network deadlines (0.19 s against 1.2 s, and
#: 0.02–0.05 s against 0.5 s), and the report-memory time (a ratio, 0.60 against 0.95). This ceiling
#: was the only one below the machine it runs on.
RIG_FIRST_CALL_S = 3.57
FIRST_CALL_CEILING_S = 5.0


@needs_1603
def test_the_second_call_is_at_least_ten_times_faster_on_the_real_drive() -> None:
    """FIX-LIST G5c's acceptance, measured: the same payload, the second time from the cache.

    **What this guarantees (G22b, after the rig's v0.3.10 check):** the second call costs at most
    `SECOND_CALL_CEILING_S` (0.25 s — 14 ms measured here, and 5.9 s before the fix), *or* it is at
    least ten times faster than the first, whichever the machine lets the stopwatch see. It cannot
    fail because another process was running: a pause long enough to spoil a ratio of a 14 ms call is
    far below the ceiling. The cache itself is not argued from a clock at all — the second call is
    proved to parse no lap file by `test_the_second_call_is_answered_from_the_cache` and
    `test_two_laps_of_thirteen_are_parsed_on_the_real_drive`, which count the parses.

    **The absolute ceiling is not the guard (G29).** It failed on the rig at **3.55 s** (and 3.57 s
    in its full run) with nothing wrong: the same call takes 3.26–3.38 s there under v0.3.11's code
    and 3.23–3.42 s under v0.3.13's, so it is the machine. `FIRST_CALL_CEILING_S` now sits above
    that (5.0 s; 0.67 s here). What catches the v0.3.4 regression is the **ratio**: emptying the
    cache made the second call slow too, so `second_s <= first_s / 10` fails there by orders of
    magnitude, while a ceiling raised for the rig would not have noticed. Neither the ratio nor
    `SECOND_CALL_CEILING_S` is weakened.
    """
    timeloss.clear_caches()
    started = time.perf_counter()
    first = charts.distance_series(DRIVE_1603, [9, 10])
    first_s = time.perf_counter() - started
    # the best of three, so one interruption cannot decide the answer
    samples, second = [], None
    for _ in range(3):
        started = time.perf_counter()
        second = charts.distance_series(DRIVE_1603, [9, 10])
        samples.append(time.perf_counter() - started)
    second_s = min(samples)
    assert _bytes(first) == _bytes(second), "the cached payload is not the payload that was computed"
    budget = max(first_s / 10.0, SECOND_CALL_CEILING_S)
    assert second_s <= budget, (
        f"first {first_s * 1000:.0f} ms, second {[round(s * 1000) for s in samples]} ms: slower "
        f"than {budget * 1000:.0f} ms, which is 10x the first call or the ceiling — the cache is "
        f"not answering the second call")
    # and the whole point of the change: the first call no longer reads 168 MB of lap files. The
    # bound is loose on purpose — 3.55 s on the rig with nothing wrong, and v0.3.4's 4.6 s for this
    # call here — so it says "not pathologically slow"; the ratio above says "the cache answers",
    # and that is the assertion the v0.3.4 regression trips (G29, see the docstring).
    assert first_s < FIRST_CALL_CEILING_S, f"the first call took {first_s:.2f} s"


def test_the_first_call_ceiling_clears_the_rigs_measurement() -> None:
    """G29: the ceiling, not the call — so it is pinned where no recording is needed.

    The numbers are the rig's own (`RIG_FIRST_CALL_S` = 3.57 s, its full run; 3.55 s alone), and the
    old ceiling of 3.0 s was *below* them: red on a machine where the call had not regressed. This
    runs in a millisecond and skips nothing, so the fact that the ceiling covers the machine it runs
    on is pinned on every checkout, including one that carries none of the drives. A second of
    margin, on purpose: the rig's full run was 0.02 s slower than its lone run, and a busy machine
    must not turn a ceiling into a stopwatch. The ceiling may be raised further; it may not be
    lowered back under the measurement, which is the defect this test was written for.
    """
    assert FIRST_CALL_CEILING_S >= RIG_FIRST_CALL_S + 1.0, (
        f"a {FIRST_CALL_CEILING_S:g} s ceiling does not clear the rig's {RIG_FIRST_CALL_S:g} s "
        f"— that is the G29 failure, on a machine where the call is fine")


@needs_1603
def test_the_page_renders_the_graphs_and_lines_tabs_of_the_real_drive() -> None:
    """The payloads the two routes hand to `core/serve.py` are still what the page expects."""
    timeloss.clear_caches()
    series = charts.distance_series(DRIVE_1603, [9, 10])
    assert [lap["number"] for lap in series["laps"]] == [9, 10]
    assert all(len(lap["distance_m"]) == len(lap["channels"]["speed_kmh"])
               for lap in series["laps"])
    geometry = charts.lines(DRIVE_1603, [9, 10])
    assert [lap["number"] for lap in geometry["laps"]] == [9, 10]
    assert geometry["laps"][0]["x_m"] and geometry["laps"][0]["offset_m"]
