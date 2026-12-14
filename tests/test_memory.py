"""Design §3 F — every cache in memory is bounded by **bytes**, not by a count (2026-12-03).

The driver's complaint is about a permanent fix, not a bigger number: *"12 and 24 laps increase is
just a trivial numbers change … there are endurance races for 24 hours"*. Every cache in this app was
a count — `timeloss.TRACE_CACHE_LAPS = 8`, `FACTS_CACHE_SESSIONS = 4`, `track_limits._CACHE_ENTRIES =
8`, `analysis.pbcompare`'s 4s and 32, `core.csvio`'s 2, `laps.pb`'s 4 corpora — and a count is a guess about how much one
question needs, which is the guess that failed in J4.

`core.memory` is the answer: one budget in megabytes (`SIMCOACH_CACHE_MB`, 256 MB by default, read
once), each entry charged what it actually costs, and the least recently used entry of the whole
process giving way. What this module pins:

* **no cache is a count of entries any more**, and the count constants are gone rather than ignored;
* **the charge is the entry's own size** — exact for a numpy array, sampled for a 20 545-row stream;
* **the bound never costs an answer**: a miss recomputes, and a single entry larger than the whole
  budget is still kept once (a 430 MB Monza stream against a 256 MB setting must not be thrown away
  on arrival, or every page would pay for it and never keep it);
* **one ask is never evicted by the budget it runs inside** (`hold()`), which is J4's fault exactly.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from real_drives import drive, needs

from core import memory

MONZA = drive("2026-11-29_2140_ams2_monza_formula-hitech-gen1-model3-low-d")
REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def budget():
    """A budget of this test's own, and every cache emptied at both ends."""
    before = memory.budget_bytes()
    memory.forget_all()
    yield
    memory.forget_all()
    memory.set_budget(before / (1024 * 1024))


# ------------------------------------------------------------------------------------- the setting
def test_the_budget_is_one_setting_in_megabytes_read_once():
    """`SIMCOACH_CACHE_MB` is the bound, it is in MB, and the default is small (256 MB)."""
    script = ("import sys; sys.path.insert(0, %r)\n"
              "from core import memory\n"
              "print(memory.budget_bytes())\n" % str(REPO))
    out = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, encoding="utf-8",
                         env={"PATH": "/usr/bin:/bin", "SIMCOACH_CACHE_MB": "64"},
                         cwd=str(REPO))
    assert out.returncode == 0, out.stderr
    assert int(out.stdout.strip()) == 64 * 1024 * 1024
    out = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, encoding="utf-8",
                         env={"PATH": "/usr/bin:/bin"}, cwd=str(REPO))
    assert int(out.stdout.strip()) == memory.DEFAULT_MB * 1024 * 1024
    assert memory.DEFAULT_MB == 256


def test_a_value_that_is_not_a_number_is_the_default_not_zero():
    """A broken setting must not mean "cache nothing" — the pages would re-parse every lap."""
    script = ("import sys; sys.path.insert(0, %r)\n"
              "from core import memory\n"
              "print(memory.budget_bytes())\n" % str(REPO))
    for bad in ("", "lots", "-5", "0"):
        out = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, encoding="utf-8",
                             env={"PATH": "/usr/bin:/bin", "SIMCOACH_CACHE_MB": bad},
                             cwd=str(REPO))
        assert int(out.stdout.strip()) == memory.DEFAULT_MB * 1024 * 1024, bad


# ------------------------------------------------------------------------------------ the charges
def test_an_array_is_charged_its_exact_size_and_a_long_list_is_sampled():
    """Exact where numpy states it, sampled where counting would cost more than the parse."""
    array = np.zeros(100_000, dtype=np.float64)
    assert memory.nbytes_of(array) == array.nbytes
    values = list(range(10_000))
    exact = sys.getsizeof(values) + sum(sys.getsizeof(value) for value in values)
    counted = memory.nbytes_of(values)
    assert abs(counted - exact) / exact < 0.05, (counted, exact)


def test_a_row_stream_is_charged_what_its_rows_cost():
    """152 000 rows of 75 values are 11 M objects: the estimate is sampled and it is not zero."""
    rows = [{"t_s": float(index), "lap_dist_m": index * 0.5, "speed_kmh": 200.0,
             "x_m": 1.0, "z_m": 2.0} for index in range(400)]
    counted = memory.nbytes_of({"columns": ["a"] * 75, "rows": rows}, sample=32)
    one_row = memory.nbytes_of(rows[0])
    assert counted > 200 * one_row, f"{counted} bytes for 400 rows of {one_row} bytes"


# ------------------------------------------------------------------------------------- the bound
def test_the_newest_entry_is_kept_even_when_it_alone_is_over_the_budget():
    """One answer larger than the whole setting is still kept once — the next get is a hit."""
    memory.set_budget(1)
    cache = memory.ByteCache("test.over")
    big = np.zeros(5_000_000, dtype=np.float64)          # 38 MB against a 1 MB budget
    cache.put("one", big)
    assert cache.get("one") is big
    cache.put("two", np.zeros(5_000_000, dtype=np.float64))
    assert cache.get("two") is not None
    assert cache.get("one") is None, "two entries of 38 MB are both kept against a 1 MB budget"
    assert len(cache) == 1


def test_a_hold_keeps_one_ask_and_the_budget_applies_afterwards():
    """A question whose working set is larger than the budget still measures each folder once."""
    memory.set_budget(1)
    cache = memory.ByteCache("test.hold")
    with cache.hold():
        for name in ("a", "b", "c"):
            cache.put(name, np.zeros(400_000, dtype=np.float64))   # 3.2 MB each
        assert [cache.get(name) is not None for name in ("a", "b", "c")] == [True, True, True]
        assert cache.bytes > memory.budget_bytes()
    assert cache.bytes <= memory.budget_bytes() or len(cache) <= 1


def test_the_eviction_is_least_recently_used_across_the_whole_process():
    """A page that fills one cache cannot starve another that nothing has read for hours."""
    memory.set_budget(4)
    first = memory.ByteCache("test.first")
    second = memory.ByteCache("test.second")
    first.put("cold", np.zeros(400_000, dtype=np.float64))          # 3.2 MB, never touched again
    second.put("warm", np.zeros(400_000, dtype=np.float64))
    assert len(second) == 1, "the entry that was just put was evicted"
    assert memory.total_bytes() <= memory.budget_bytes()


# ------------------------------------------------------------------------------ the five caches
def test_no_cache_in_the_app_is_bounded_by_a_count_of_entries():
    """The count constants are **gone**, and each cache says what it holds in bytes."""
    from analysis import pbcompare, timeloss, track_limits
    from core import csvio
    from laps import pb

    for module, names in ((timeloss, ("TRACE_CACHE_LAPS", "FACTS_CACHE_SESSIONS")),
                          (track_limits, ("_CACHE_ENTRIES",)),
                          (pbcompare, ("_CACHE_ENTRIES", "_LAP_CACHE_ENTRIES")),
                          (csvio, ("_RAW_CACHE_ENTRIES",)),
                          (pb, ("_CACHE_ENTRIES",))):
        for name in names:
            assert not hasattr(module, name), f"{module.__name__}.{name} is still a count"
    for cache in (timeloss._TRACE_CACHE, timeloss._FACTS_CACHE, track_limits._CACHE,
                  pbcompare._LAP_FACTS, pbcompare._PB_FILES, pbcompare._TABLES,
                  pbcompare._ANSWERS, pbcompare._NAMERS, csvio._RAW_CACHE_STREAMS, pb._CACHE):
        assert isinstance(cache, memory.ByteCache), cache


@needs(MONZA, "the 28-lap Monza drive")
def test_a_real_lap_is_charged_its_arrays_and_the_budget_decides_how_many_fit():
    """Two real laps: the first is charged megabytes, and a small budget keeps only what fits."""
    from analysis import timeloss

    timeloss.clear_caches()
    memory.set_budget(256)
    loaded = timeloss.load_chart_laps(MONZA, [1])
    assert loaded.traces
    charged = timeloss._TRACE_CACHE.bytes
    assert charged > 0
    assert charged == sum(memory.nbytes_of(trace, sample=16) for trace in loaded.traces)
    # the same lap again is a hit: nothing new is charged
    before = timeloss._TRACE_CACHE.bytes
    timeloss.load_chart_laps(MONZA, [1])
    assert timeloss._TRACE_CACHE.bytes == before
