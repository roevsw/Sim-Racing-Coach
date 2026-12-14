"""What the app's caches may hold, in **megabytes** — not in entries (design §3 F, 2026-12-03).

Every cache in this app used to be bounded by a *count*: `timeloss.TRACE_CACHE_LAPS = 8`,
`FACTS_CACHE_SESSIONS = 4`, `track_limits._CACHE_ENTRIES = 8`, `analysis.pbcompare`'s 4s and 32, and
`core.csvio`'s 2. The count was always a guess about how much one question needs, and the guess is
what failed (J4: the rig's Nordschleife ideal spans seven drives, so a cache of six re-read every one
of them on every ask). The driver's own words, 2026-12-03: *"12 and 24 laps increase is just a
trivial numbers change, you can never be 100% sure what laps a driver will put in any session. there
are endurance races for 24 hours … we need a permanent and innovative fix and not this trial and
error approach."*

So a cache here holds **bytes**: a 24-hour race at Monza is 780 laps and one Nordschleife lap's parse
is 8 MB (three clocks and eleven channels over 20 545 rows), so the entries are what has to give, not
the bound. Each entry states what it costs (`nbytes_of`), and the total across every cache in the
process stays inside `budget_bytes()`.

Two rules make the bound harmless, both copied from `analysis.drivable` (the one byte-bounded cache
v0.3.22 shipped, and the rig called it the right kind of fix):

* **a miss costs time, never an answer.** Nothing here decides a result; the caller recomputes it.
* **one ask is never evicted by its own budget** — `hold()` pins what the ask reads, so a question
  whose working set is larger than the whole budget still reads each file once and pays for it at the
  end rather than in the middle.

`budget_bytes()` is one setting, read once: `SIMCOACH_CACHE_MB`, default **256 MB**. The default is
small on purpose: the rig measured 776 MB held by the app after a few Nordschleife pages, on a
machine whose owner is also running the game (design §5).
"""

from __future__ import annotations

import contextlib
import os
import sys
import threading
from typing import Any, Iterator

__all__ = ["DEFAULT_MB", "MISSING", "SETTING", "ByteCache", "budget_bytes", "hold", "nbytes_of",
           "set_budget", "total_bytes", "forget_all"]

#: The one setting. Read once, at import, so a page never asks the environment twice.
SETTING = "SIMCOACH_CACHE_MB"

#: Small on purpose: the driver's PC is also running the game (design §5), and the rig measured the
#: app holding 776 MB after a few Nordschleife pages.
DEFAULT_MB = 256

_LOCK = threading.RLock()

#: What a cache that remembers `None` gets back for a key it does not have.
MISSING = object()


def _from_environment() -> int:
    """`SIMCOACH_CACHE_MB` in bytes, or the default. An unusable value is the default, never zero."""
    raw = os.environ.get(SETTING, "").strip()
    try:
        megabytes = float(raw)
    except (TypeError, ValueError):
        megabytes = float(DEFAULT_MB)
    if not (megabytes > 0):
        megabytes = float(DEFAULT_MB)
    return int(megabytes * 1024 * 1024)


#: Read **once**: the value a process starts with is the value it keeps, so a page cannot see the
#: bound change under it (`set_budget` is for a test, which says so).
_BUDGET = _from_environment()

#: Every cache in the process, so the bound is a total and not a per-cache guess.
_CACHES: list["ByteCache"] = []
_TOUCH = 0

#: How many asks (a page render, an export) are in flight: while one is, **no entry is evicted**.
#: One ask's working set is not a cache miss — evicting it halfway through makes the work it already
#: did useless and the same file is read again. Measured: the Session tab's five panels on the 13-lap
#: drive parsed every lap **twice** with the budget enforced between panels, once with `hold()`.
_PIN_DEPTH = 0


def budget_bytes() -> int:
    """The whole app's cache budget, in bytes (`SIMCOACH_CACHE_MB`, default 256 MB)."""
    return _BUDGET


def set_budget(megabytes: float | None) -> int:
    """Set the budget from a test (or from a future settings page); `None` reads the environment."""
    global _BUDGET
    with _LOCK:
        _BUDGET = _from_environment() if megabytes is None else max(1, int(float(megabytes) * 1024 * 1024))
        _enforce()
    return _BUDGET


def total_bytes() -> int:
    """What every cache in this process holds right now."""
    with _LOCK:
        return sum(cache.bytes for cache in _CACHES)


@contextlib.contextmanager
def hold() -> Iterator[None]:
    """Pin **every** cache for the duration of one ask: nothing is evicted until the ask ends.

    The per-cache `ByteCache.hold()` pins one cache; this pins the process, which is what a page
    needs — its own answer (`analysis.series`' `Session`, a lap's facts, a corner table) can be
    larger than the budget's remaining room, and dropping it between two panels makes the page read
    the same laps again. On the way out the budget applies as usual: a page's working set is
    trimmed to `budget_bytes()` when the page has been sent.
    """
    global _PIN_DEPTH
    with _LOCK:
        _PIN_DEPTH += 1
    try:
        yield
    finally:
        with _LOCK:
            _PIN_DEPTH = max(0, _PIN_DEPTH - 1)
            if _PIN_DEPTH == 0:
                _enforce(keep=newest_entry())


def newest_entry() -> "tuple[ByteCache, Any] | None":
    """The entry the process used last, so the trim after an ask keeps it (`_enforce`'s own rule)."""
    with _LOCK:
        caches = [cache for cache in _CACHES if len(cache)]
        if not caches:
            return None
        newest = max(caches, key=lambda cache: cache._touched)
        return newest, next(reversed(dict.keys(newest)))


def forget_all() -> None:
    """Empty every cache (a test, an import, a delete). Answers are recomputed from disk."""
    with _LOCK:
        for cache in _CACHES:
            cache.forget()


def _enforce(keep: "tuple[ByteCache, Any] | None" = None) -> None:
    """Drop least-recently-used entries until the process is inside `_BUDGET`.

    Called with `_LOCK` held. Two entries are never dropped:

    * one inside an open `hold()` — that is one ask's working set, and evicting it is the fault J4
      found;
    * the entry that was just put (`keep`). A single answer larger than the whole budget (a 430 MB
      Monza stream against a 256 MB setting) must still be kept once: throwing it away on arrival
      would make every page re-parse it and pay the budget twice, and the answer would never be
      cached at all.
    """
    if total_bytes() <= _BUDGET:
        return
    keep_cache, keep_key = keep if keep is not None else (None, None)
    candidates = sorted((cache for cache in _CACHES if cache._pins == 0),
                        key=lambda cache: cache._touched)
    while total_bytes() > _BUDGET:
        for cache in candidates:
            if cache._pins:
                continue
            if cache._drop_one(except_key=keep_key if cache is keep_cache else MISSING):
                break
        else:
            return                       # every cache is pinned, empty, or only the new entry


def nbytes_of(value: Any, sample: int = 64, _depth: int = 0) -> int:
    """What keeping `value` costs, in bytes — exact for one object, sampled for long lists.

    A list of 20 545 rows × 75 values is 1.5 M objects: walking it on every insert would cost more
    than the parse it is bounding. So a sequence longer than `sample` is measured on its first
    `sample` items and scaled (the recorder writes every row the same way, so the first rows are the
    right sample), and the docstring of every cache that uses this says the number is an estimate.
    """
    if _depth > 6:
        return 8
    get = getattr(value, "nbytes", None)
    if get is not None and not isinstance(value, (bytes, bytearray)):
        try:
            return int(get)              # a numpy array states its own size, exactly
        except (TypeError, ValueError):
            pass
    size = sys.getsizeof(value, 8)
    if isinstance(value, dict):
        # a dict's own size already counts its key slots, and a table of rows shares one set of key
        # objects (the reader builds every row from the same `columns` list), so the keys are charged
        # once here and not once per row — counting them per row said a 112 000-row Monza stream cost
        # 781 MB where its values cost 300 MB.
        size += nbytes_of(list(value.keys()), sample, _depth + 1) if _depth == 0 else 0
        for index, item in enumerate(value.values()):
            if index >= sample:
                size += (size - sys.getsizeof(value)) * max(0, len(value) - sample) // sample
                break
            size += nbytes_of(item, sample, _depth + 1)
    elif isinstance(value, (list, tuple, set, frozenset)):
        count = len(value)
        for index, item in enumerate(value):
            if index >= sample:
                size += (size - sys.getsizeof(value)) * max(0, count - sample) // sample
                break
            size += nbytes_of(item, sample, _depth + 1)
    elif hasattr(value, "__slots__"):
        for slot in getattr(value, "__slots__", ()):
            size += nbytes_of(getattr(value, slot, None), sample, _depth + 1)
    elif hasattr(value, "__dict__") and not isinstance(value, type):
        size += nbytes_of(vars(value), sample, _depth + 1)
    return size


class ByteCache(dict):
    """An LRU cache whose bound is bytes, and whose entries say what they cost.

    `get` is exact: the value that went in comes out, or `None`. `put` keeps the value and charges
    `size` against the process budget; the least recently used entry of the **whole app** is what
    gives way, so a page that fills one cache cannot starve another that nothing has read for hours.

    **It is a `dict`** (2026-12-04). Six places in the app kept their answer in a plain `dict` —
    `analysis.series._CACHE`, `analysis.theory._GRIDS`, `laps.read._LEAN_CACHE`,
    `core.serve_tabs._SERIES_CACHE` and `._MEASURE_CACHE`, `core.serve._REPORT_CACHE` — each with a
    count of entries for a bound (`if len(cache) > 4: cache.clear()`, `24`, `256`, or nothing at all).
    A count is a guess about how much one entry costs, and on the rig's shape the guess is wrong in
    the direction that matters: 17 laps of a 25 km drive is **200 MB of traces in one
    `series.Session`** (measured on a development pool of the drive), so "four sessions" is 800 MB,
    and `_MEASURE_CACHE` had no bound at all. Being a dict makes each of those sites one line —
    `_CACHE = memory.ByteCache("…")` — and every existing use (`cache[key]`, `key in cache`,
    `len(cache)`, `cache.clear()`, `cache.pop`) keeps working, so there is no second way to hold an
    answer in this app.
    """

    __slots__ = ("name", "_sizes", "_bytes", "_touched", "_pins", "_model")

    def __init__(self, name: str, model: int = 64) -> None:
        dict.__init__(self)
        self.name = name
        self._sizes: dict[Any, int] = {}
        self._bytes = 0
        self._touched = 0
        self._pins = 0
        self._model = model
        with _LOCK:
            _CACHES.append(self)

    # ---------------------------------------------------------------------------------------- reads
    @property
    def bytes(self) -> int:
        """What this cache holds, by the sizes its entries were charged."""
        return self._bytes

    def __getitem__(self, key: Any) -> Any:
        """The value under `key`; a hit moves the entry to the front of the queue."""
        global _TOUCH
        with _LOCK:
            value = dict.__getitem__(self, key)
            self._move_to_end(key)
            _TOUCH += 1
            self._touched = _TOUCH
            return value

    def peek(self, key: Any) -> Any:
        """The value under `key` without touching its place in the queue (a test's question)."""
        return dict.get(self, key)

    def get(self, key: Any, default: Any = None) -> Any:
        """The value under `key`, or `default`; a hit moves the entry to the front of the queue.

        A cache that keeps `None` as an answer passes a `default` of its own (`MISSING`), so a
        remembered "there is no band here" is not mistaken for a miss and measured again.
        """
        global _TOUCH
        with _LOCK:
            if not dict.__contains__(self, key):
                return default
            value = dict.__getitem__(self, key)
            self._move_to_end(key)
            _TOUCH += 1
            self._touched = _TOUCH
            return value

    def hit(self) -> None:
        """Mark the cache as used without naming a key (a caller that asked and was served)."""
        global _TOUCH
        with _LOCK:
            _TOUCH += 1
            self._touched = _TOUCH

    # --------------------------------------------------------------------------------------- writes
    def put(self, key: Any, value: Any, size: int | None = None) -> Any:
        """Keep `value` under `key` for `size` bytes (measured here when the caller does not say)."""
        global _TOUCH
        if size is None:
            size = nbytes_of(value, self._model)
        size = max(0, int(size))
        with _LOCK:
            if dict.__contains__(self, key):
                self._bytes -= self._sizes.pop(key, 0)
                dict.__delitem__(self, key)
            dict.__setitem__(self, key, value)
            self._sizes[key] = size
            self._bytes += size
            _TOUCH += 1
            self._touched = _TOUCH
            if self._pins == 0 and _PIN_DEPTH == 0:
                _enforce(keep=(self, key))
            return value

    def __setitem__(self, key: Any, value: Any) -> None:
        """`cache[key] = value` is `put`, so a dict that became a cache stays inside the budget."""
        self.put(key, value)

    def __delitem__(self, key: Any) -> None:
        with _LOCK:
            dict.__delitem__(self, key)
            self._bytes -= self._sizes.pop(key, 0)

    def pop(self, key: Any, default: Any = MISSING) -> Any:
        """`dict.pop`, charged: the entry leaves the cache and the budget with it."""
        with _LOCK:
            if not dict.__contains__(self, key):
                if default is MISSING:
                    raise KeyError(key)
                return default
            value = dict.__getitem__(self, key)
            dict.__delitem__(self, key)
            self._bytes -= self._sizes.pop(key, 0)
            return value

    def setdefault(self, key: Any, default: Any = None) -> Any:
        """`dict.setdefault`, charged: an inserted default goes through `put`."""
        with _LOCK:
            if dict.__contains__(self, key):
                return self.get(key)
            self.put(key, default)
            return default

    def update(self, *args: Any, **kwargs: Any) -> None:
        """`dict.update`, charged: every pair goes through `put` (a dict's own update is not)."""
        for key, value in dict(*args, **kwargs).items():
            self.put(key, value)

    def clear(self) -> None:
        """Empty the cache — the name a `dict` had, so a test that calls it still empties it."""
        self.forget()

    def drop(self, key: Any) -> None:
        """Forget one entry (a caller that learned it is wrong)."""
        with _LOCK:
            if dict.__contains__(self, key):
                dict.__delitem__(self, key)
                self._bytes -= self._sizes.pop(key, 0)

    def _move_to_end(self, key: Any) -> None:
        """The LRU order is the dict's own insertion order: re-inserting puts the key at the end."""
        value = dict.__getitem__(self, key)
        dict.__delitem__(self, key)
        dict.__setitem__(self, key, value)

    def _drop_one(self, except_key: Any = MISSING) -> bool:
        """Evict the oldest entry; `False` when there is nothing left. Called with `_LOCK` held."""
        for key in list(dict.keys(self)):
            if except_key is not MISSING and key == except_key:
                continue
            dict.__delitem__(self, key)
            self._bytes -= self._sizes.pop(key, 0)
            return True
        return False

    def forget(self) -> None:
        """Empty the cache."""
        with _LOCK:
            dict.clear(self)
            self._sizes.clear()
            self._bytes = 0

    # ---------------------------------------------------------------------------------------- pins
    @contextlib.contextmanager
    def hold(self) -> Iterator[None]:
        """Pin this cache for the duration of one ask: nothing it reads is evicted until it ends."""
        with _LOCK:
            self._pins += 1
        try:
            yield
        finally:
            with _LOCK:
                self._pins = max(0, self._pins - 1)
                if self._pins == 0:
                    _enforce()
