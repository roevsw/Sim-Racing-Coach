"""Each lap's facts, worked out once when the lap closes and read by every page after that.

The driver's complaint (rig 2026-12-03) is that opening a page is slow, and the rig's analysis says
why: **a page's work is done when the page is viewed, not when the lap is recorded.** One
Nordschleife lap is 11.9 MB of text and 20,545 rows, and five readers parse it again for every
question — the lap's type, its validity, its 200 m sector times, where it left the road, and its
line. Every one of those is a property of **a lap that has finished being written** and can never
change afterwards. So it is worked out once, here, next to the lap file, and read back as a small
JSON file.

**The record is keyed on the lap file's own fingerprint** — its size and its modification time in
nanoseconds, the rule `core.session._folder_key` already uses for the reader's answer, and
`analysis.theory` for its measured grids. A record whose fingerprint is not the file's is not this
lap's record: it is thrown away and built again. Nothing is ever guessed from a count, and nothing
has to be invalidated by hand when a lap is rebuilt, deleted or imported. The record also carries a
**rule version** (`RULES_VERSION`) — an integer changed by hand, and only when what this module
computes changes. A change of the rule *version* expires every record; a change to a rule file's
date, a comment, a page string or an unrelated function does not.

**Why a version and not the files' dates** (rig 2026-12-08). Until v0.3.31 the record carried
`code` = the size and `st_mtime_ns` of every file in `RULE_FILES`, and that made every install throw
away every stored answer on the PC at once: `.cache\facts` held a record for every lap of every
drive, all of them "made by other code" — because installing v0.3.31 **replaced those files**, and
their dates moved even where their bytes had not. The rig measured what that costs: the first
History after the install waited **114.69 s** and the warm-up then rewrote **952** facts files in
**34 min** at **1,654 s of CPU**, redoing answers that had not changed
(`2026-12-07_v0.3.31_rig-check.md`, step 2). A record is a statement about **what this code
computes**, so its key says which code it was, not when the file was copied.

The version is guarded by a test that a forgotten bump cannot pass: `tests/test_facts_version.py`
holds a checked-in set of laps and their answers, works them out again from the files, and fails —
naming the value and the version — when an answer moved and the version did not. A **shape** change
(a field added to the record) is `FACTS_VERSION`, checked beside it.

**An old record is still readable** (`read(..., allow_stale=True)`): a record written by another
version is not this build's answer, but it is still this lap's, and a page shows it — with the row
marked as being updated — rather than waiting for the rebuild. That is the other half of the rig's
finding: *"the page arrives ready and is never blocked by the slowest part"*.

**What is stored, and what it is for.**

* `span` — the distance the lap's rows really cover (`(s0, s1)`). A per-lap property; the sector grid
  uses it to tell a whole lap from a fragment, and `analysis.theory` to tell whether a sector was
  measured.
* `marks` — `(distance, t_s, x_m, z_m, speed_kmh)` at every 200 m the lap reached, at its own first
  and last row, and at the track length when the folder declares one. `t_s` is the *driven* clock
  (`timeloss.LapTrace.time_at`'s own value at that distance, pauses removed), so a sector time is
  `t(hi) − t(lo)` and is **exactly** the number `analysis.series.colour_grid_series` measures from
  the trace — to the fourth decimal, which is what the grid stores. `x/z/speed` are
  `analysis.drivable.Evidence.state`'s own answer at that distance, so a join between two laps'
  sectors is judged on **exactly** the point the drivable rule would judge it on. The lattice is
  independent of the *folder's* length on purpose: every bound the grid can ask for is either a 200 m
  multiple or a lap's own first/last row, so a drive that grows a longer lap tomorrow does not
  invalidate today's records.
* `excursions` — the stretches `analysis.offtrack` reports as off the racing surface, exactly the
  spans `drivable.Evidence` keeps (the pit lane left out by the detector itself). The drivable rule
  (G48) is then applied **from the stored spans** by `drivable.Evidence.left_road` unchanged, so no
  second copy of the rule exists here. A lap whose file carries no terrain channel stores an empty
  list, which is what `drivable._measure` stores for it too: no surfaces recorded, nothing refused.
* `line` — the lap's line downsampled to `LINE_STEP_M` (2 m), in centimetres with the steps
  delta-coded. A 25 km lap is 12 500 points instead of 20,545 rows × 75 columns; it is what a page
  needs to *draw* the line and nothing else (positions only, and only where the recording says where
  the car was). **It is not built by a read** (v0.3.33): a record holds the integers, `Facts.line`
  turns them into points the first time a caller asks, `Facts.line_arrays()` gives a drawing caller
  three `numpy` arrays instead, and `Facts.line_points` gives the count without building anything. The
  points of a 25 km lap cost 0.64 ms of the 1.07 ms `unpack_facts` spends on one record, and every
  page that read the store paid it whether or not it drew a line.

**What is not stored: anything the app does not read, at a precision it does not use.** The records
are ~128 kB a lap against 11.9 MB of CSV (a quarter of it the 2 m line, the rest the mark lattice and
the excursion spans), and they are additive: the CSV stays the record, and every
reader still works when a facts file is missing (it is built then, once, and never again).

**Empty stays empty.** A mark whose channel has no value in the file stores `null` and reads back as
`None`, never 0 — the project's rule (§13 D1) — and a lap with no position columns stores no line at
all rather than a line of zeroes.

**Where they live.** `<project root>/.cache/facts/<drive>-<hash>/facts.scb`, beside the stored
ideal laps (`<project root>/.cache/ideal`, `analysis.theory`) and not inside the folder the driver
records into: a drive keeps
exactly the files the recorder wrote, and the cache can be deleted at any time without losing
anything that cannot be worked out again. Writing is never fatal: a read-only install answers slowly and correctly (the caller falls
back to the lap file), which is `analysis.theory`'s rule for its own store.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

from core import memory, state
from laps import factstore

__all__ = [
    "FACTS_VERSION",
    "LINE_STEP_M",
    "SUFFIX",
    "Facts",
    "Line",
    "FolderFacts",
    "facts_path",
    "fingerprint",
    "read",
    "write",
    "of_lap",
    "of_folder",
    "laps_of",
    "forget",
    "prune",
    "decode_line",
    "DRIVE_VERSION",
    "drive_path",
    "VERDICT_VERSION",
    "drive_key",
    "drive_twins",
    "drive_freshness",
    "read_verdicts",
    "read_drive",
    "write_drive",
    "write_verdicts",
    "forget_drive",
    "forget_twins_of",
]

#: Bumped when the *shape* of a stored record changes. What the record *means* is `RULES_VERSION`.
FACTS_VERSION = 1

#: **The rule generation** (v0.3.32): bumped by hand when what this module computes changes —
#: a sector rule, the mark lattice, an excursion span, the drawn line. It replaces the file sizes and
#: modification times v0.3.31 keyed on, which expired every record on every install (the rig's
#: 114.69 s History and 952 rewritten files, `2026-12-07_v0.3.31_rig-check.md` step 2).
#:
#: Bump it when you change `measure()`'s answer, and only then. `tests/test_facts_version.py`
#: compares a checked-in set of answers with a fresh computation and fails when one moved while this
#: number stayed: a forgotten bump is a red suite, never a page answering from the previous rule.
RULES_VERSION = 1

#: **The rule generation of a lap's stored verdict** (v0.3.33, A2): bumped by hand when what the
#: folder reader says about a lap changes — its type, its validity, its reason, the span its rows
#: cover, which of the drive's sources answered it. It is a *separate* number from `RULES_VERSION` on
#: purpose: that one is about the **measured** facts (the marks lattice, the excursions, the drawn
#: line), and a change to one of the two must not expire the other. `tests/test_facts_version.py`
#: guards both: it computes a checked-in set of verdicts again and fails, naming the number, when an
#: answer moved and this version did not.
#:
#: The verdict is stored **in the drive's own container** (`laps.factstore`, kind `VERDICT`), one
#: record a lap plus one record that says in what order the reader reported them — the container the
#: facts already live in, so a drive's whole answer is one open. That is the specification's McMaster rule:
#: the answer is made when the lap's data is read (the sweep, or the page that has nothing else), and
#: a page **reads** it after that never mind how many rows it takes to work out.
VERDICT_VERSION = 1

#: The suffix of the **old** store — one JSON text file per lap (`lap_003.json`). Since v0.3.32 a
#: drive's records live in one container (`laps.factstore`, `facts.scb`); this name is kept because
#: `prune` still has to find, and the migration still has to read, a store written by an earlier
#: build. Nothing writes it any more.
SUFFIX = ".json"

#: Two marks at most this far apart are interpolated between; a wider gap keeps the nearer mark.
#: The lattice is 200 m at the sector bounds and 1 m through a lap's last 25 m, so this is the
#: resolution of a state that is not asked for at a bound.
FINE_M = 2.0

#: The drawing line is kept to this spacing. 2 m is `analysis.track_limits`' own spacing for the
#: track band and far below one pixel of any page's SVG (`analysis.series` draws a line over
#: `MAX_POINTS` points of the whole lap).
LINE_STEP_M = 2.0

#: The line is stored in centimetres: 1 cm is a hundredth of the smallest thing a page draws, and
#: an int keeps the file small (a Nordschleife lap is 12 500 points, ~75 kB).
LINE_SCALE = 100.0

#: The modules whose behaviour a record records — **named here for the migration and the fixture**.
#: A version bump is what expires records; this list is what a v0.3.31 record's `code` was made of, so
#: a record written by that build can be recognised (and adopted) instead of thrown away on the very
#: install that stops throwing answers away (`_legacy_code_ok`). It is also the list the fixture test
#: measures, so it is the honest answer to "what decides this answer".
RULE_FILES = ("analysis/timeloss.py", "analysis/series.py", "analysis/drivable.py",
              "analysis/offtrack.py", "laps/facts.py")


def _root() -> Path:
    return Path(__file__).resolve().parent.parent


def _fingerprint() -> int:
    """What a stored record must say it was measured by: this build's **rule generation**.

    Not the rule files' size and mtime (v0.3.31, and the install defect it caused): a file's dates
    move when it is copied, and an answer does not change because a comment did. See
    `RULES_VERSION` above; `tests/test_facts_version.py` is what keeps the number honest.
    """
    return RULES_VERSION


def _legacy_code_ok(code: Any, version: int, names: Sequence[str]) -> bool:
    """Is `code` a v0.3.31 fingerprint of *these* rule files, for the same record shape?

    v0.3.31 wrote `code` as `[<shape version>, [[name, size, mtime_ns], ...]]`. It is not a version
    and this build never writes one — but it is evidence that the record was made by exactly these
    rule files, and adopting it is what makes the **install that introduces versions** the first
    install that throws nothing away. A record that names another set of files, or another shape, is
    not adopted. Measured on the rig's own pool: 952 records adopted instead of rewritten.
    """
    if not isinstance(code, (list, tuple)) or len(code) != 2 or code[0] != version:
        return False
    sources = code[1]
    if not isinstance(sources, (list, tuple)):
        return False
    try:
        stored = [str(row[0]) for row in sources]
    except (TypeError, IndexError, KeyError):
        return False
    return stored == list(names)


def _code_matches(code: Any, version: int, names: Sequence[str]) -> bool:
    """Is a stored `code` this build's rule generation (or an adoptable v0.3.31 fingerprint)?"""
    if code == _fingerprint():
        return True
    return _legacy_code_ok(code, version, names)


def _stamp() -> str:
    """What a stored record must say it was measured by — one text, in either store.

    The rule is the one this module has always had (`FACTS_VERSION` and `_fingerprint`), and this release
    replaces both of its halves with a rule version that changes only when what the
    rules compute changes. Where that decision is made is here; where the bytes live is
    `laps.factstore`. A record written by another build does not match this text and is not read.
    """
    return factstore.stamp_text(FACTS_VERSION, _fingerprint())


def verdict_stamp() -> str:
    """The stamp a stored **verdict** must carry: this build's verdict rule generation.

    The same shape `_stamp()` writes — `[version, code]` — under its own number, so a record answers
    the question "was this answer made by the rule that says what an answer is now", and an install
    that changed nothing expires nothing (`_verdict_stamp_matches`).
    """
    return factstore.stamp_text(VERDICT_VERSION, VERDICT_VERSION)


def _verdict_stamp_matches(stamp: str) -> bool:
    """Is a stored verdict's stamp this build's answer?"""
    try:
        version, code = json.loads(stamp)
    except (TypeError, ValueError):
        return False
    return version == VERDICT_VERSION and code == VERDICT_VERSION


def _stamp_matches(stamp: str) -> bool:
    """Is a **container** record's stamp this build's answer — or an adoptable v0.3.32 one?

    The container stores the stamp as text (`factstore.stamp_text`), so the rule is read back out of
    it rather than compared as a string: `[<shape version>, <code>]`, where `<code>` is this build's
    `RULES_VERSION` — or, for a record written before versions existed (v0.3.31's JSON store and
    v0.3.32's container alike), the old fingerprint `[<shape version>, [[name, size, mtime], …]]`,
    which `_legacy_code_ok` recognises. That is what makes the install which *introduces* versions
    the first install that throws nothing away (the rig's 952 rewritten records), and it is why
    this is a parse and not `stamp == _stamp()`: the same rule must apply to both stores, or the
    container would expire the records the JSON store adopted.
    """
    try:
        version, code = json.loads(stamp)
    except (TypeError, ValueError):
        return False
    return version == FACTS_VERSION and _code_matches(code, FACTS_VERSION, RULE_FILES)


# ------------------------------------------------------------------------------------------------
# Where they are
# ------------------------------------------------------------------------------------------------


#: Where the records live: `<project root>/.cache/facts`, the folder `analysis.theory` keeps its
#: measured grids in. It is a cache and not part of a drive, so nothing is added to the folder the
#: driver records into (a `sessions/` folder keeps exactly the files the recorder wrote), and a wrong
#: or half-written record is harmless: it is keyed on the lap file's fingerprint and rebuilt when it
#: does not match.
_DIRECTORY: Path | None = None


def directory() -> Path:
    """The folder the facts are kept in — `<project root>/.cache/facts`, or where a test points it.

    The root is `core.state`'s: a test run keeps what it measures in its own folder, and this is the
    store the rig's finding was biggest in — 4 578 writes into the install's `.cache/facts` in one
    short run here (2026-12-07, step 9).
    """
    if _DIRECTORY is not None:
        return Path(_DIRECTORY)
    return state.cache_directory("facts")


def set_directory(path: str | Path | None) -> None:
    """Point the store somewhere else (a test), and forget what was held **in memory**.

    `analysis.theory.set_store_directory` calls this, so a test that points the measured grids at a
    temporary folder points every record this module reads there too — a test never writes into the
    app folder's cache. The ideal laps follow the same rule (`analysis.theory.ideal_directory`).

    **The records at the new path are left alone** (found in v0.3.33, verified here). This used to
    call `forget()`, which unlinks every `*.json` and `*.scb` under `directory()` — and `directory()` is
    already the new one by then, so pointing the store at a fixture deleted the fixture. A caller who
    re-points a store wants a different store, not an empty one, and the only in-memory thing that must
    not outlive the switch is the cache: a record read from folder A would otherwise be answered for
    folder B (the key is per lap file, and a test's lap files are the same bytes).
    """
    global _DIRECTORY
    _DIRECTORY = None if path is None else Path(path)
    forget(memory_only=True)


#: **A drive's store is named by its identity, not by its path string** (v0.3.35, the rig's 4 339
#: folders). The hash of the full path meant an install moved from `D:\sim-coach` to another folder
#: orphaned every record, and a test that copied a drive to a temporary path minted a whole new folder —
#: which is where the rig's 4 191 empty folders came from (one identity, 1 690 folders, for a drive that
#: one test pool rebuilt again and again). The identity is the drive's own: its folder name plus the
#: `date_utc` it was recorded with. Two copies of one drive therefore share one store (they are the same
#: drive), and the *root* — `SIMCOACH_STATE_ROOT` — is what keeps a test's copy out of the install's
#: `.cache`.
_IDENTITY: dict[str, tuple[int, str]] = {}


def _store_dirs(exact: "re.Pattern[str]") -> list[Path]:
    """The store's folders whose name matches `exact`, from **one** read of the directory.

    LOCAL FIX L35 (rig 2026-12-10): the start-up pass asked `iterdir()` + `is_dir()` of the whole
    store twice per drive — 118 drives over 4,367 store folders is 1,038,362 `stat` calls and
    **30 s at every start**, with nothing to move. `os.scandir` answers "is it a folder" from the
    directory read itself, and the name is matched before anything else is asked. The order is the
    directory's own, as it was.
    """
    base = directory()
    with os.scandir(base) as entries:
        return [base / entry.name for entry in entries
                if exact.match(entry.name) and entry.is_dir()]


def drive_identity(folder: str | Path) -> str:
    """`<folder name>-<digest of name + date_utc>`: the tag a drive's store folder is named with.

    `date_utc` is written by the recorder when the session opens and never changes; a folder without a
    readable `session.json` falls back to the name alone, which is what the pages already call the drive.
    Cached on `session.json`'s size and mtime, so a drive being recorded is re-read when its file moves.
    """
    folder = Path(folder)
    path = folder / "session.json"
    try:
        stat = path.stat()
        stamp = (int(stat.st_size), str(int(stat.st_mtime_ns)))
    except OSError:
        stamp = (0, "")
    cached = _IDENTITY.get(str(folder))
    if cached is not None and cached[0] == stamp:
        return cached[1]
    when = ""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        when = str(payload.get("date_utc") or "")
    except (OSError, ValueError):
        pass
    digest = hashlib.sha1(f"{folder.name}|{when}".encode("utf-8")).hexdigest()[:10]
    tag = f"{folder.name}-{digest}"
    _IDENTITY[str(folder)] = (stamp, tag)
    return tag


def _record_digest(key: tuple[int, int], payload: Mapping[str, Any]) -> str:
    """One record's identity: the key it is stored under **and** its payload.

    The key is part of it (v0.3.35): a record re-written without its key is a record no reader can
    match to its lap, and a digest of the payload alone called that move "the same record".
    """
    body = json.dumps([list(key), payload], sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(body).hexdigest()


def _inventory(store: Path) -> dict[tuple[int, int], str]:
    """Every record of a store folder's container: `{(kind, lap): sha256(key and payload)}`.

    The hash is what makes a move provable: a store renamed to the drive's identity must answer **the same
    records**, byte for byte, or the migration has lost or recomputed an answer (`tools/facts_records.py`
    prints the same thing per record for a person to read).
    """
    out: dict[tuple[int, int], str] = {}
    container = factstore.container_path(store)
    if not container.is_file():
        return out
    for kind in (factstore.FACTS, factstore.SCAN, factstore.VERDICT):
        try:
            found = factstore.load_all_keys(container, kind=kind)
        except (TypeError, ValueError):
            continue
        for lap, (_stamp, key, payload) in found.items():
            out[(int(kind), int(lap))] = _record_digest(key, payload)
    return out


def adopt_identity(folder: str | Path, *, verify: bool = True) -> dict[str, Any]:
    """Rename a drive's store from its **old path-hash** name to its **identity** name, keeping its records.

    Before v0.3.35 a store folder was named by a hash of the drive's full path, so an install that moved
    orphaned everything (the rig's 4 339 folders, 4 191 of them empty). The rename is what keeps the
    install from **redoing** every answer: the container is moved, never rebuilt, and its record hashes are
    compared before and after — a mismatch leaves the old folder untouched and says so.

    Answers `{"moved", "merged", "kept", "records", "reason"}`. Called once per drive by the sweep
    (`core.warm`), so a store heals drive by drive at whatever rate the warm-up reaches them, and by
    `tools/store_identity.py` for a person who wants it done at once.
    """
    folder = Path(folder)
    want = directory() / drive_identity(folder)
    report: dict[str, Any] = {"moved": False, "merged": False, "kept": [], "records": 0, "reason": ""}
    #: **The name is matched exactly, not by prefix** (v0.3.35, found by the pool test): a glob of
    #: `<name>-*` also matches *another drive* whose name starts with this one — `…-g1` dwarfed `…-g1-2`,
    #: and adopting the first moved the second's store into it. A store folder is `<name>-<10 hex>`
    #: and nothing else.
    exact = re.compile(rf"^{re.escape(folder.name)}-[0-9a-f]{{10}}$")
    try:
        candidates = [path for path in _store_dirs(exact)             # LOCAL FIX L35
                      if path.resolve() != want.resolve()]
    except OSError:
        return {**report, "reason": "the store cannot be listed"}
    if not candidates:
        return {**report, "reason": "nothing under the old name"}
    #: **Which old folder is the drive's?** A drive can have several (the rig: 46 with two, others with
    #: 6, 12 and 19), and the one adopted must be the one holding the drive's **current records**, or the
    #: drive goes without its stored answers until the merge. "Current" is checked, not guessed: a
    #: candidate is right when its FACT records cover exactly the laps on disk now. The newest-modified
    #: of the matching ones wins; when none matches, nothing is moved and the drive is named.
    laps_now = set(laps_of(folder))
    matching = [path for path in candidates
                if {lap for kind, lap in _inventory(path) if kind == factstore.FACTS} == laps_now]
    ordered = sorted(matching, key=lambda path: path.stat().st_mtime_ns, reverse=True) if matching else []
    for old in ordered or []:
        before = _inventory(old)
        report["records"] += len(before)
        if not before:
            continue                                     # an empty folder: (c) clears those, not this
        if not want.exists():
            try:
                os.replace(old, want)                    # the same filesystem: a rename, not a copy
            except OSError as exc:
                return {**report, "reason": f"{type(exc).__name__}: {exc}"}
            if verify and _inventory(want) != before:
                try:
                    os.replace(want, old)                # put it back: a move that changed bytes is a bug
                except OSError:
                    pass
                return {**report, "reason": "the record hashes changed on the way: put back"}
            report["moved"] = True
            continue
        after = _inventory(want)
        if before == after:
            report["kept"].append(old.name)              # a duplicate of the same records: (c) clears it
        elif verify:
            report["reason"] = (f"{old.name} holds different records from {want.name}: left alone, "
                                f"for the duplicate merge to look at")
    if not ordered and not want.exists():
        report["reason"] = (f"{len(candidates)} old folder(s), none holding the drive's current laps: "
                            f"left for the duplicate merge")
    return report


#: How long a process waits for another one that is adopting the same store (v0.3.35).
#: Both windows run the start-up, seconds apart, over one store; only one may rename, and the other must
#: wait for it rather than race it — a rename a second process did not expect is a store that disappears
#: between its own listing and its read.
ADOPT_WAIT_S = 120.0


class _AdoptLock:
    """One process at a time renames a store. Created exclusively, waited for, and released in `finally`.

    A pid file and `os.open(..., O_CREAT | O_EXCL)` rather than `flock`: the same code runs on Windows,
    where `flock` does not exist, and `O_EXCL` is atomic on both. A lock left by a process that died is
    taken over after `ADOPT_STALE_S`, and one whose pid is gone is taken at once — the same rule
    `core.warm.live_claim` uses for a sweep's claim.
    """

    STALE_S = 300.0
    #: How long the holder may go without moving before the waiter gives up waiting for it. It is not a
    #: limit on the wait: a holder that is renaming drives moves this number and the wait continues.
    STALL_S = 60.0

    def __init__(self, store: Path) -> None:
        self.path = Path(store) / ".identity.lock"
        self.held = False

    def _holder(self) -> tuple[int, float, int] | None:
        """`(pid, when, moved)` from the lock file; `moved` is 0 for a holder that reports nothing."""
        try:
            text = self.path.read_text(encoding="utf-8").strip()
            pid, _, rest = text.partition(" ")
            when, _, moved = rest.partition(" ")
            return int(pid), float(when or 0.0), int(moved or 0)
        except (OSError, ValueError):
            return None

    def _alive(self, pid: int) -> bool:
        # LOCAL FIX L44 (rig 2026-12-10): `os.kill(pid, 0)` is not a probe on Windows — signal 0 is
        # CTRL_C_EVENT there, so it sends Ctrl+C to that process group, and for a pid that is gone
        # it raises `OSError`, which this read as "alive". A window killed while it held the lock
        # therefore left every later start waiting 60 s for a process that did not exist (measured:
        # windows answering after 64 s instead of 9-12 s). `ingest.lifecycle.pid_is_running` asks
        # the kernel, on both systems (the rig's L2 of 2026-11-29, the same fault). When it cannot
        # tell (`None`) the holder is taken as alive and the lock's own age decides, as before.
        from ingest import lifecycle

        return lifecycle.pid_is_running(int(pid)) is not False

    def _progress(self) -> int:
        """How far the store has got to its identity names — the number that says the holder is working.

        **The store's shape does not change during an adoption** (v0.3.35, found while diagnosing the
        two-process test): an old folder and the identity folder it is renamed into both carry a
        `drive.json`, so a count of those folders is the same before and after every rename and a
        holder that is working looks stalled. So the holder **writes its own count** into the lock
        (`moved`), and this answers the larger of that and the folder count — the second for a store a
        page is adopting with a build that does not report one.
        """
        reported = 0
        holder = self._holder()
        if holder is not None:
            reported = holder[2]
        try:
            at_name = sum(1 for path in self.path.parent.iterdir()
                          if path.is_dir() and (path / DRIVE_FILE).is_file())
        except OSError:
            at_name = 0
        return max(at_name, reported)

    def moved(self, count: int) -> None:
        """Say how many drives this holder has moved — the number the waiter watches.

        Best effort, and only by the holder: a lock that cannot be rewritten costs a waiter's patience
        (it falls back to the stall timer), never the adoption itself.
        """
        if not self.held:
            return
        try:
            self.path.write_text(f"{os.getpid()} {time.time():.3f} {int(count)}", encoding="utf-8")
        except OSError:
            pass

    def acquire(self, wait_s: float = ADOPT_WAIT_S, *, say=None) -> bool:
        """Take the lock, or wait while the holder is alive **and moving**.

        **It never renames while another process holds the lock** (v0.3.35, the driver's point): this
        returns `False` only when the holder is gone (taken over), or when it has stopped making progress
        for `STALL_S`. A holder that is working is waited for however long it takes — the same rule as the
        warm-up's wait — and each step of the wait says so, so a window that is waiting looks like a window
        that is waiting and not like one that has hung.
        """
        note = print if say is None else say
        started = time.monotonic()
        last_seen = self._progress()
        last_move = time.monotonic()
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY
                              | getattr(os, "O_BINARY", 0), 0o600)
            except FileExistsError:
                holder = self._holder()
                if holder is not None:
                    pid, when, _moved = holder
                    if not self._alive(pid) or (when and time.time() - when > self.STALE_S):
                        try:
                            self.path.unlink()          # a corpse's lock: take it
                        except OSError:
                            pass
                        continue
                moved = self._progress()
                if moved != last_seen:
                    last_seen, last_move = moved, time.monotonic()
                    note(f"[Sim Coach] store: waiting for pid {holder[0] if holder else '?'} to finish "
                         f"({moved} drive(s) at their identity name so far)")
                elif time.monotonic() - last_move >= self.STALL_S:
                    note("[Sim Coach] store: the other process has not moved for "
                         f"{self.STALL_S:.0f} s — serving pages over the store as it stands")
                    return False
                if time.monotonic() - started >= wait_s:
                    #: the *fixed* limit is only a floor for the stall check: a holder that is moving
                    #: keeps the wait alive, and the caller serves pages rather than blocking for ever
                    if time.monotonic() - last_move < self.STALL_S:
                        wait_s = time.monotonic() - started + self.STALL_S
                    else:
                        return False
                time.sleep(0.2)
                continue
            except OSError:
                return False                 # a store that cannot be locked is adopted as it stands
            try:
                os.write(fd, f"{os.getpid()} {time.time():.3f} 0".encode("ascii"))
            finally:
                os.close(fd)
            self.held = True
            return True

    def release(self) -> None:
        if not self.held:
            return
        # LOCAL FIX L45 (rig 2026-12-10): on Windows a file that another process has open cannot be
        # deleted, and the window that is waiting reads this lock five times a second. One failed
        # `unlink` was swallowed here, so the lock stayed behind with a live pid in it and the other
        # window waited its full 60 s (measured: one start in three took 64 s to answer when both
        # windows started together). The reader holds the file for a moment only: try again.
        for _attempt in range(100):
            try:
                self.path.unlink()
                break
            except FileNotFoundError:
                break
            except OSError:
                time.sleep(0.02)
        self.held = False


def merge_drive(folder: str | Path) -> dict[str, Any]:
    """Fold every old folder of one drive into its identity folder — **adding records, never losing one**.

    A drive can have several old folders (the rig: 46 with two, others with 6, 12 and 19), and until they
    are one, a page that misses the identity folder searches an old one by its path hash, which no longer
    names anything. So the records are **unioned**: every `(kind, lap)` the identity folder lacks is taken
    from a donor, a key two donors agree on is taken once, and a key they disagree on is a **conflict** —
    reported, never resolved by picking one. The donors are left in place for the cleanup pass to remove
    once the app answers from one folder.

    **A donor's record must be the drive's *current* lap** (v0.3.35, the driver's rule): a facts or scan
    record made from the lap file as it stood then is not an answer for a lap that was rebuilt or
    extended since, so it is **left out** — named in `stale`, never merged — and that lap is measured
    again here, so the drive is left with no gap. The record is written back under **the key it was
    stored under** (`factstore.load_all_keys`): the payload no longer carries the fingerprint once it is
    packed, and a record written without its key is one no page can match to its lap.

    Answers `{"added", "same", "conflicts", "donors", "stale", "recomputed", "open"}`; `open` is the
    laps left without a record after the recompute (a drive and lap the person must be told about).
    Never fatal: a store is an acceleration.
    """
    folder = Path(folder)
    want = directory() / drive_identity(folder)
    exact = re.compile(rf"^{re.escape(folder.name)}-[0-9a-f]{{10}}$")
    report: dict[str, Any] = {"added": 0, "same": 0, "conflicts": [], "donors": [], "stale": [],
                              "recomputed": [], "open": [], "answered": []}
    try:
        donors = [path for path in _store_dirs(exact)                 # LOCAL FIX L35
                  if path.resolve() != want.resolve() and any(path.iterdir())]
    except OSError:
        return report
    have = _inventory(want)
    laps_now = laps_of(folder)
    addition: dict[tuple[int, int], tuple[str, tuple[int, int], Any]] = {}
    stale_laps: set[int] = set()
    conflict_laps: set[int] = set()
    for donor in donors:
        container = factstore.container_path(donor)
        if not container.is_file():
            continue
        report["donors"].append(donor.name)
        for kind in (factstore.FACTS, factstore.SCAN, factstore.VERDICT):
            try:
                found = factstore.load_all_keys(container, kind=kind)
            except (TypeError, ValueError):
                continue
            for lap, (stamp, key, payload) in found.items():
                number = int(lap)
                if kind in (factstore.FACTS, factstore.SCAN):
                    #: the freshness rule the driver asked for: the record is this lap's only when its
                    #: key is the lap file's fingerprint **now** — the same test `factstore.load` makes
                    lap_path = laps_now.get(number)
                    now_key = fingerprint(lap_path) if lap_path is not None else None
                    if now_key is None or tuple(key) != tuple(now_key):
                        where = ("is not on disk now" if now_key is None
                                 else "was rebuilt since this record")
                        report["stale"].append(f"{donor.name}: lap {number} {where}")
                        if now_key is not None:
                            stale_laps.add(number)
                        continue
                    key = now_key                 # the donor's own key, which the check just proved
                at = (int(kind), number)
                digest = _record_digest(key, payload)
                if have.get(at) == digest:
                    report["same"] += 1
                    continue
                if at in addition:
                    if _record_digest(addition[at][1], addition[at][2]) != digest:
                        report["conflicts"].append(
                            f"{donor.name}: lap {number} differs from another old folder")
                        if kind in (factstore.FACTS, factstore.SCAN):
                            conflict_laps.add(number)     # a verdict is not the lap's measurement
                    continue
                if at in have:
                    report["conflicts"].append(
                        f"{donor.name}: lap {number} differs from the identity folder")
                    if kind in (factstore.FACTS, factstore.SCAN):
                        conflict_laps.add(number)
                    continue
                addition[at] = (stamp, key, payload)
    if addition:
        records = [(kind, lap, stamp, payload, key)
                   for (kind, lap), (stamp, key, payload) in sorted(addition.items())]
        try:
            if not factstore.replace_many(factstore.container_path(want), records):
                report["conflicts"].append("the union could not be written")
                return report
        except (OSError, ValueError, TypeError) as exc:
            report["conflicts"].append(f"{type(exc).__name__}: {exc}")
            return report
        after = _inventory(want)
        union = dict(have)
        for (kind, lap), (_stamp, key, payload) in addition.items():
            union[(kind, lap)] = _record_digest(key, payload)
        if after != union:
            report["conflicts"].append("the merged store does not hold the union it was given")
            return report
        report["added"] = len(addition)
    #: **A gap is not left open** (v0.3.35): every lap that was stale, or that two donors disagreed on,
    #: is measured again from the lap file it belongs to, so the drive answers with a record keyed on the
    #: file it has now. The facts are what a page reads first, so they are written here; a scan or a
    #: verdict of that lap is filled by the next read that needs it (`analysis.timeloss.stored_scan`,
    #: `laps.read._store_folder`), which is the store's ordinary rule for a missing answer.
    #:
    #: LOCAL FIX L64 (rig 2026-12-10): **a lap that is already answered is not a gap.** An old folder
    #: keeps its stale record until the clean-up removes the folder, so the same record was found
    #: stale at **every start** — and its lap measured again and written every start, although the
    #: drive's own folder had held that lap's record, keyed on the file as it is now, since the first
    #: time. Measured on the rig after the conversion of 12 drives: 51 stale records in 7 old folders,
    #: 30 laps measured again and 30 store writes at each start of each window (3.2 s), every write
    #: the bytes already there (0 of 113 store files changed). The driver's rule is that a drive read
    #: once is not read again. So a stale lap is measured here only when the drive's own folder does
    #: not answer for it (`read`: a record of this build's rules, keyed on the lap file as it is now);
    #: one that does is counted in `answered`. A lap two folders **disagree** on is measured as before.
    for number in sorted(stale_laps | conflict_laps):
        lap_path = laps_now.get(number)
        if lap_path is None:
            continue
        if number not in conflict_laps:
            try:
                if read(lap_path, lap=number) is not None:
                    report["answered"].append(number)
                    continue
            except (OSError, ValueError):
                pass                                 # not readable: measure it, as before
        try:
            if write(lap_path, lap=number) is not None:
                report["recomputed"].append(number)
        except (OSError, ValueError):
            continue
    report["open"] = sorted((stale_laps | conflict_laps) - set(report["recomputed"])
                            - set(report["answered"]))
    return report


def zero_span_laps(folder: str | Path) -> list[int]:
    """The laps whose stored record carries a span **no measurement could have made** (v0.3.35).

    `measure` refuses a lap whose trace is not positive (`end_m > start_m`), so every record it writes
    has a positive span. A record with `end_m <= start_m` was therefore **not measured**: it was a record
    re-encoded from a decoded one, and `pack_facts` read `span` while a decoded record answers
    `start_m`/`end_m` — so it wrote `0–0`, and the marks around it stayed right.

    Three shipped releases did that: `migrate` (v0.3.32, v0.3.33, v0.3.34) re-lays the whole container
    whenever it moves a legacy `lap_NNN.json`, and the records it copies are read through `load_all`. So a
    drive whose container already held records when a legacy file was migrated — a drive recorded across
    the v0.3.31 → v0.3.32 upgrade, an interrupted migration, or a page that wrote a record before the
    first `of_folder` migration — may carry one. v0.3.35's first merge did the same to every donor; that
    is fixed (`merge_drive` hands the key and the payload back untouched), but a record already written
    stays wrong for ever, because **a wrong record that never moves keeps its hash**.
    """
    folder = Path(folder)
    container = factstore.container_path(directory() / drive_identity(folder))
    try:
        found = factstore.load_all_keys(container, kind=factstore.FACTS)
    except (TypeError, ValueError):
        return []
    out: list[int] = []
    for lap, (_stamp, _key, payload) in found.items():
        try:
            start = float(payload.get("start_m") or 0.0)
            end = float(payload.get("end_m") or 0.0)
        except (TypeError, ValueError):
            continue
        if not end > start:                      # the one thing a measurement never answers
            out.append(int(lap))
    return sorted(out)


def repair_spans(folder: str | Path) -> dict[str, Any]:
    """Measure again every lap whose record could not have come from a measurement. Never fatal.

    Answers `{"laps": [...], "dropped": [...]}` — the laps measured again, and the laps whose record had
    to be **dropped** because the lap can no longer be measured at all (a record of an unreadable lap is
    not an answer; the next read that can measure it writes it again).

    **Called by the sweep** (`core.warm`), not by the start-up: one 25 km lap costs **55–79 ms** to
    measure again (a 1.4 km synthetic lap, 7 ms), so a store with many of them is a minute of work the
    first page must not wait for. The start-up only counts them (`adopt_all`'s `zero_span`, printed every
    start), and the sweep measures them — the person's rule, *"if a store has many 0–0 records, do the
    measuring in the sweep, not before the first page, and print the count either way"*.
    """
    folder = Path(folder)
    report: dict[str, Any] = {"laps": [], "dropped": []}
    candidates = zero_span_laps(folder)
    if not candidates:
        return report
    laps = laps_of(folder)
    container = factstore.container_path(directory() / drive_identity(folder))
    for number in candidates:
        path = laps.get(number)
        if path is None:
            continue                             # a record of a lap that is not on disk: nothing to measure
        try:
            if write(path, lap=number) is not None:
                report["laps"].append(number)
                continue
        except (OSError, ValueError):
            continue
        try:
            factstore.forget(container, kind=factstore.FACTS, lap=number)
            report["dropped"].append(number)
        except (OSError, ValueError):
            continue
    return report


def adopt_all(pool: str | Path, *, limit_seconds: float | None = None) -> dict[str, Any]:
    """Rename **every** drive's store to its identity name, in one pass, before a page or the sweep runs.

    Doing it as the sweep reaches each drive is not enough (v0.3.35, the driver's point): a page opened
    early asks for the identity name, finds nothing, and either builds the answer again or writes a second
    folder — which is the fault the rename exists to end. So the app does the whole pool at start-up:
    86 renames with a record-hash check are seconds (the rig hashed its whole store in 3.2 s).

    Answers `{"drives", "moved", "merged", "records", "left", "stale", "recomputed", "zero_span",
    "seconds", "waited_s", "by_another"}`; `left` names the drives whose records were not fully accounted
    for. **`zero_span` counts the records whose span no measurement could have made** (v0.3.35) and
    measures none of them: one 25 km lap costs 55–79 ms to measure again, so a store with many of them is
    a minute of work that the first page must not wait for. The count is printed either way and
    `core.warm` measures them in the sweep (the person's rule). Never fatal: a store that cannot be
    moved is read as it stands.
    """
    from core.session import list_session_folders

    started = time.perf_counter()
    pool = Path(pool)
    summary: dict[str, Any] = {"drives": 0, "moved": 0, "merged": 0, "records": 0, "left": [],
                               "stale": 0, "recomputed": 0, "zero_span": 0,
                               "seconds": 0.0, "waited_s": 0.0, "by_another": False}
    if not pool.is_dir():
        return summary
    lock = _AdoptLock(directory())
    locked_started = time.monotonic()
    if not lock.acquire():
        #: another process is adopting this store right now: **wait, do not race it** (v0.3.35)
        summary["waited_s"] = round(time.monotonic() - locked_started, 1)
        summary["by_another"] = True
        summary["seconds"] = round(time.perf_counter() - started, 2)
        return summary
    summary["waited_s"] = round(time.monotonic() - locked_started, 1)
    try:
        return _adopt_all_locked(pool, summary, started, limit_seconds, progress=lock.moved)
    finally:
        lock.release()


def _adopt_all_locked(pool: Path, summary: dict[str, Any], started: float,
                      limit_seconds: float | None, progress=None) -> dict[str, Any]:
    from core.session import list_session_folders

    for folder in list_session_folders(pool):
        summary["drives"] += 1
        try:
            report = adopt_identity(folder)
        except Exception as exc:                       # a store is an acceleration, never the answer
            summary["left"].append(f"{folder.name}: {type(exc).__name__}")
            continue
        if report["moved"]:
            summary["moved"] += 1
        summary["records"] += report["records"]
        merged = merge_drive(folder)
        if merged["added"]:
            summary["merged"] = summary.get("merged", 0) + 1
            summary["records"] += merged["added"]
        summary["stale"] += len(merged["stale"])
        summary["recomputed"] += len(merged["recomputed"])
        #: **tell the waiter this drive is done** (v0.3.35): a rename does not change the store's shape,
        #: so the holder's own count is the only thing that says it is working (see `_AdoptLock.moved`).
        if progress is not None:
            try:
                progress(summary["moved"] + summary.get("merged", 0))
            except Exception:               # saying nothing costs the waiter's timer, not the adoption
                pass
        if merged["conflicts"]:
            summary["left"].append(f"{folder.name}: {merged['conflicts'][0]}")
        #: **a gap is named by drive and lap** (v0.3.35, the driver's rule): a lap whose donor record
        #: was stale and which could not be measured again is a page that builds it every time
        for number in merged["open"]:
            summary["left"].append(f"{folder.name}: lap {number} left without a record")
        #: **counted here, measured in the sweep** (v0.3.35): `migrate` in v0.3.32–v0.3.34 re-encoded a
        #: container's records without their span, and the hash cannot show it — a wrong record that
        #: never moves keeps its hash. Measuring one 25 km lap again costs 55–79 ms here, so a store
        #: with many of them is a minute the first page must not wait for (`core.warm` measures them,
        #: and the count is printed either way).
        try:
            summary["zero_span"] += len(zero_span_laps(folder))
        except Exception:                   # a store is an acceleration, never the start-up's failure
            pass
        if report["reason"] and not merged["added"]:
            summary["left"].append(f"{folder.name}: {report['reason']}")
        if limit_seconds is not None and time.perf_counter() - started > limit_seconds:
            summary["left"].append("stopped at the time limit")
            break
    summary["seconds"] = round(time.perf_counter() - started, 2)
    return summary


def facts_path(lap_path: str | Path, folder: str | Path | None = None) -> Path:
    """`laps/lap_003.csv` -> `<cache>/facts/<drive>-<hash>/lap_003.json` — one record for one lap.

    The drive's own folder name is kept, because that is what the driver and the pages call the
    drive; the hash of its full path separates two installs (or two app folders) that carry a drive of
    the same name. The lap's file name is the record's name, so an orphaned record is visible as one.
    """
    path = Path(lap_path)
    drive = Path(folder) if folder is not None else path.parent.parent
    return directory() / drive_identity(drive) / f"{path.stem}.json"


def container_path(lap_path: str | Path, folder: str | Path | None = None) -> Path:
    """`laps/lap_003.csv` -> `<cache>/facts/<drive>-<hash>/facts.scb` — the file a lap's record is in.

    The drive's own folder, exactly as `facts_path` names it, and one file for all of that drive's
    laps. It is the store's *shape*, so it is named here beside the old per-lap path: a caller that
    wants to know where a record is asks this module and not `laps.factstore`.
    """
    return factstore.container_path(facts_path(lap_path, folder).parent)


def fingerprint(lap_path: str | Path) -> tuple[int, int] | None:
    """The lap **file's** identity: size and mtime in nanoseconds, `core.session._folder_key`'s rule.

    The path is resolved through `laps.columns.lap_file_of` first, because a lap has one name per shape:
    a caller that says `lap_NNN.csv` (the name every reader in this project uses) gets the record's
    stamp on a drive this build recorded or `ingest.convert` converted — otherwise a converted drive's
    facts carried `fingerprint: null` and every page rebuilt them (v0.3.27).
    """
    from laps.columns import lap_file_of

    try:
        stat = lap_file_of(Path(lap_path)).stat()
    except OSError:
        return None
    return (stat.st_size, stat.st_mtime_ns)


def laps_of(folder: str | Path) -> dict[int, Path]:
    """Every lap file of one drive, by the number the page calls it.

    A lap is a **record** (`laps/lap_NNN.colz`) when the drive was recorded by this build and a text
    lap file when it was recorded before G55; `laps.columns.lap_files` is the one rule for both, so a
    page that asks this question sees the laps of either shape.
    """
    from laps.columns import lap_files as lap_paths

    lap_dir = Path(folder) / "laps"
    out: dict[int, Path] = {}
    for path in lap_paths(lap_dir):
        digits = "".join(char for char in path.stem if char.isdigit())
        if digits:
            out[int(digits)] = path
    return out


# ------------------------------------------------------------------------------------------------
# One lap's facts
# ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Facts:
    """One lap's derived facts, as read back from its record.

    `marks` is the whole lattice the sector grid and the drivable rule ask about:
    `(distance_m, t_s, x_m, z_m, speed_kmh)`, ascending in distance, with `None` where the recording
    does not say. A sector time is `t(hi) − t(lo)`; a join is judged on `x/z/speed` at each bound.
    """

    folder: Path
    lap: int
    key: tuple[int, int]
    start_m: float
    end_m: float
    declared_m: float
    marks: tuple[tuple[float, float | None, float | None, float | None, float | None], ...]
    #: `analysis.offtrack`'s spans, or None when the lap's file says nothing about surfaces
    excursions: tuple[tuple[float, float], ...] | None = None
    #: the lap's drawing line **as the store holds it** — a `Line`, which answers the points, the
    #: `numpy` arrays or the count; `Facts.line` below is the points, and it is built when asked, not
    #: when the record is read (v0.3.33)
    _line: "Line" = field(default_factory=lambda: _EMPTY_LINE, repr=False)
    #: the lap's own **last row** — `(t_s, x_m, z_m, speed_kmh)`: what `Evidence.state` and
    #: `LapTrace.time_at` answer for a distance past the lap's end (they clamp to the last row, which is
    #: not always the value at the last row's *distance*: a recording can hold several rows at one
    #: distance, and then the two answers differ by that row's own step)
    last: tuple[float | None, float | None, float | None, float | None] | None = None
    #: **read from a record this build did not make** (v0.3.32): the answer of another rule
    #: version, shown while the sweep redoes it. A page marks the row; nothing treats it as current.
    stale: bool = False

    # -- the drawing line ---------------------------------------------------------------------------
    @property
    def line(self) -> tuple[tuple[float, float, float], ...]:
        """`(distance_m, x_m, z_m)` every `LINE_STEP_M`, in the lap's own order — **built when asked**.

        This is the value, type and order the field had before v0.3.33: a caller that iterates it
        gets tuples and floats, exactly as it did, and the tuple is built once and then kept. What
        changed is *when*: a read from the store no longer builds 12 696 of them on the way in.
        """
        return self._line.tuples()

    @property
    def line_points(self) -> int:
        """How many points the line has — **without building one**.

        The number a memory account wants. `_bytes_of` read `len(facts.line)`, which built every point
        of the lap to count them; the count is in the record.
        """
        return self._line.points

    def line_arrays(self) -> tuple[Any, Any, Any]:
        """`(distances, xs, zs)` as three `numpy` arrays — what a page that **draws** the line wants.

        0.069 ms against the 0.635 ms the tuple of tuples costs on a 25 km lap, and no Python object
        per point: an SVG path is written from three columns, not from 12 696 tuples. The values are
        the same numbers the points hold, to the last bit (both are `cumsum` over the stored
        centimetre steps and one division by `LINE_SCALE`, in that order).
        """
        return self._line.arrays()

    # -- what a sector grid asks ------------------------------------------------------------------
    @property
    def span(self) -> tuple[float, float]:
        return (self.start_m, self.end_m)

    @property
    def span_m(self) -> float:
        return self.end_m - self.start_m

    def time_at(self, distance: float) -> float | None:
        """The driven clock at `distance`, exactly as `timeloss.LapTrace.time_at` answered it.

        Every distance the sector grid can name is on the lattice (a 200 m multiple, the lap's own
        first or last row, or the declared length), so this is a lookup and not an interpolation —
        and where it is not, it interpolates between the two marks that bracket it, clamping outside
        the lap exactly as `LapTrace.time_at` clamps.
        """
        if self.marks and self.last is not None and float(distance) > self.marks[-1][0]:
            return self.last[0]
        return _interp_marks(self.marks, 1, distance)

    def state(self, distance: float):
        """`analysis.drivable.Evidence.state`'s answer at `distance`, from the stored lattice.

        Where the distance is a mark (every 200 m the lap reached, its first and last row, the
        declared length and both roundings the page prints, and the rows inside its first and last
        25 m) the stored state **is** what `Evidence.state` answers there, because it was measured by
        that function at that distance — and it is returned as stored, not blended, so a gap beside it
        cannot empty it. Where it falls between two marks at most `FINE_M` apart — a folder whose
        length is a sibling lap's last row — the two are interpolated, which is the same linear
        interpolation over a row or two instead of over the whole lap. A wider gap (it cannot be asked
        for by a sector bound) keeps the nearer mark, and never a zero: a lap with no positions stores
        none and answers `None` here.
        """
        from analysis import drivable

        if not self.marks:
            return None
        at = float(distance)
        if at > self.marks[-1][0] and self.last is not None:
            return drivable.State(distance_m=at, x_m=self.last[1], z_m=self.last[2],
                                  speed_kmh=self.last[3])
        left, right = 0, len(self.marks) - 1
        if at <= self.marks[0][0]:
            left = right = 0
        elif at >= self.marks[-1][0]:
            left = right = len(self.marks) - 1
        else:
            low, high = 0, len(self.marks) - 1
            while high - low > 1:
                middle = (low + high) // 2
                if self.marks[middle][0] <= at:
                    low = middle
                else:
                    high = middle
            left, right = low, high
        if float(self.marks[left][0]) == at:
            mark = self.marks[left]
            return drivable.State(distance_m=at, x_m=mark[2], z_m=mark[3], speed_kmh=mark[4])
        below, above = self.marks[left], self.marks[right]
        close = above[0] - below[0] <= FINE_M
        if not close:
            below = above = min((below, above), key=lambda mark: abs(mark[0] - at))
        return drivable.State(distance_m=at,
                              x_m=_blend(below, above, 2, at),
                              z_m=_blend(below, above, 3, at),
                              speed_kmh=_blend(below, above, 4, at))

    def left_road(self, from_m: float, to_m: float, *, run_in_m: float | None = None):
        """`analysis.drivable`'s rule (a) for this lap's sector — the rule itself, on the stored spans.

        `from_m`–`to_m` is the sector, and the rule also looks `RUN_IN_M` past its end, so a time
        bought by not braking for the corner that follows is refused. No surfaces recorded means no
        refusal (an empty span list), which is what `drivable._measure` keeps for such a lap too.
        """
        from analysis import drivable

        evidence = drivable.Evidence(folder=self.folder, excursions={self.lap: (self.excursions or ())},
                                     axis={})
        return evidence.left_road(self.lap, from_m, to_m, run_in_m=run_in_m)

    def as_record(self) -> dict[str, Any]:
        return {
            "v": FACTS_VERSION,
            "code": _fingerprint(),
            "folder": str(self.folder),
            "lap": self.lap,
            "fingerprint": list(self.key),
            "span": [self.start_m, self.end_m],
            "declared_m": self.declared_m,
            "marks": [[distance, t, x, z, speed] for distance, t, x, z, speed in self.marks],
            "excursions": (None if self.excursions is None
                           else [[start, end] for start, end in self.excursions]),
            "line": self._line.encode(),
            "last": None if self.last is None else list(self.last),
        }


def _blend(below: Sequence[Any], above: Sequence[Any], column: int, at: float) -> float | None:
    """One channel between two marks, `None` when either end is empty (a gap is never a zero)."""
    a, b = below[column], above[column]
    if a is None or b is None:
        return None
    span = float(above[0]) - float(below[0])
    if span <= 0:
        return float(a)
    weight = (float(at) - float(below[0])) / span
    return float(a) * (1.0 - weight) + float(b) * weight


def _interp_marks(marks: Sequence[Sequence[Any]], column: int, distance: float) -> float | None:
    """Linear interpolation of one column of the lattice, clamping outside it (as the trace does)."""
    if not marks:
        return None
    at = float(distance)
    if at <= marks[0][0]:
        return marks[0][column]
    if at >= marks[-1][0]:
        return marks[-1][column]
    low, high = 0, len(marks) - 1
    while high - low > 1:
        middle = (low + high) // 2
        if marks[middle][0] <= at:
            low = middle
        else:
            high = middle
    left, right = marks[low], marks[high]
    span = float(right[0]) - float(left[0])
    weight = 0.0 if span <= 0 else (at - float(left[0])) / span
    a, b = left[column], right[column]
    if a is None or b is None:
        return a if b is None and a is not None else (b if a is None else None)
    return float(a) * (1.0 - weight) + float(b) * weight


# ------------------------------------------------------------------------------------------------
# The drawing line: 2 m, in centimetres, delta-coded — and **built when a page draws it**
# ------------------------------------------------------------------------------------------------


class Line:
    """A lap's drawing line, held as the store holds it and turned into points only when asked.

    **Why it is not a tuple of tuples any more** (v0.3.33). `Facts.line` used to be the points
    themselves, so every read of a record built three floats and a tuple per point whether or not
    anything drew it. Measured on the development machine on the 25 km Nordschleife lap with 12 696 points
    (`probe_line_cost.py`, the exact calls `unpack_facts` made):

    ==========================================  =========
    `cumsum` + the distances (numpy arrays)     0.069 ms
    `.tolist()` of the three arrays             0.217 ms
    the tuple of tuples, which `Facts.line` was  0.635 ms
    `unpack_facts` in full                       1.072 ms
    ==========================================  =========

    So 59 % of a page's read of one lap was building points nothing asked for. A whole-store read
    (37 drives, 260 laps, 1 978 432 points) paid it 260 times.

    A `Line` holds one of three things, and which one is an internal detail a caller never sees:

    * **the points** a measurement made (`from_points`) — `_line_of`'s own answer, untouched. A
      measurement already has them, and rounding a fresh answer to the centimetre would change what
      this build measures;
    * **the parts** a record holds (`from_parts`) — the first distance and position in centimetres and
      the delta-coded integer steps (`factstore.LineParts`): the same integers `encode_line` writes, so
      `cumsum` gives the points back to the last bit;
    * **the text** of the old one-file-a-lap store (`from_encoded`), decoded by `decode_line` when a
      caller asks, and not before.

    What a caller asks for is what is paid — `tuples()`, `arrays()`, `points` (never built) or
    `encode()` (the store's own text, from the integers).

    **Nothing is silently different, and the wrong use has no way to happen.** `Facts.line` is still
    the tuple of tuples — same type, same values, same order — so every caller of the old field keeps
    working; and a `Line` is deliberately **not** a sequence: it has no `__len__`, no `__iter__` and no
    `__getitem__`, so nothing can iterate a lazy object believing it is the points. A caller that wants
    points says `.tuples()` (`Facts.line`), a caller that draws says `.arrays()`
    (`Facts.line_arrays()`), and a caller that only counts says `.points` (`Facts.line_points`).
    """

    __slots__ = ("_points", "_parts", "_text", "_tuples", "_arrays")

    def __init__(self, *, points: tuple[tuple[float, float, float], ...] | None = None,
                 parts: tuple[int, int, int, Any, int] | None = None,
                 text: str | None = None) -> None:
        self._points = points
        self._parts = parts
        self._text = text
        self._tuples: tuple[tuple[float, float, float], ...] | None = None
        self._arrays: tuple[Any, Any, Any] | None = None

    # -- how one is made ---------------------------------------------------------------------------
    @classmethod
    def empty(cls) -> "Line":
        """No line at all: a lap whose recording says nothing about where the car was (§13 D1)."""
        return _EMPTY_LINE

    @classmethod
    def from_points(cls, points: Sequence[tuple[float, float, float]]) -> "Line":
        """A measurement's own points, exactly as `_line_of` answered them."""
        made = tuple(points)
        return cls(points=made) if made else _EMPTY_LINE

    @classmethod
    def from_parts(cls, parts: Any) -> "Line":
        """A record's integers (`factstore.LineParts`): `(d0_cm, x0_cm, z0_cm, steps, points)`."""
        if parts is None:
            return _EMPTY_LINE
        d0, x0, z0, steps, count = parts
        if int(count) <= 0 or steps is None:
            return _EMPTY_LINE
        return cls(parts=(int(d0), int(x0), int(z0), steps, int(count)))

    @classmethod
    def from_encoded(cls, encoded: str | None) -> "Line":
        """The old per-lap store's text (`encode_line`'s format), decoded when a caller asks."""
        text = str(encoded or "")
        return cls(text=text) if text else _EMPTY_LINE

    # -- what a caller asks for --------------------------------------------------------------------
    @property
    def points(self) -> int:
        """How many points, **without building any**: the count the record states."""
        if self._points is not None:
            return len(self._points)
        if self._parts is not None:
            return int(self._parts[4])
        if self._text:
            head, _, _ = self._text.partition("|")
            try:
                return max(0, int(head))
            except ValueError:
                return 0
        return 0

    @property
    def built(self) -> bool:
        """Has the point list been made? What `tests/test_lazy_line.py` holds the read to."""
        return bool(self.points) and (self._tuples is not None or self._points is not None)

    def tuples(self) -> tuple[tuple[float, float, float], ...]:
        """The points, built once and then kept — `decode_line`'s exact sequence."""
        if self._tuples is not None:
            return self._tuples
        if self._points is not None:
            return self._points
        if self._parts is not None:
            distances, xs, zs = self._arrays_from_parts()
            self._tuples = tuple(zip(distances.tolist(), xs.tolist(), zs.tolist()))
        elif self._text:
            self._tuples = decode_line(self._text)
        else:
            return ()                     # the empty line keeps nothing: it has nothing to keep
        return self._tuples

    def arrays(self) -> tuple[Any, Any, Any]:
        """`(distances, xs, zs)` as `numpy` arrays, built once and then kept."""
        if self._arrays is not None:
            return self._arrays
        if self._parts is not None:
            self._arrays = self._arrays_from_parts()
        elif self._points is not None:
            self._arrays = _arrays_of_points(self._points)
        elif self._text:
            self._arrays = _arrays_of_points(self.tuples())
        else:
            return _arrays_of_points(())  # the empty line, on the same terms as `tuples`
        return self._arrays

    def encode(self) -> str:
        """`encode_line`'s text — from the integers where the line has them, never via the points."""
        if self._text is not None:
            return self._text
        if self._points is not None:
            return encode_line(self._points)
        if self._parts is None:
            return ""
        d0, x0, z0, steps, count = self._parts
        head = "|".join((str(int(count)), str(int(d0)), str(int(x0)), str(int(z0))))
        return head + "|" + ",".join(str(int(value)) for value in steps.tolist())

    # -- the arithmetic ----------------------------------------------------------------------------
    def _arrays_from_parts(self) -> tuple[Any, Any, Any]:
        """The stored integers as three arrays: one `cumsum`, one division, one `add.accumulate`.

        The order is `decode_line`'s own: `d0`, then `+LINE_STEP_M` once per point (float addition
        does not associate, so `d0 + 2k` and `((d0 + 2) + 2) + …` differ by an ulp on some laps —
        `np.add.accumulate` adds left to right, which is that loop), and the centimetres divided by
        `LINE_SCALE` once at the end, which is `x / LINE_SCALE` in the loop.
        """
        import numpy as np

        d0, x0, z0, steps, count = self._parts
        xs = np.empty(int(count), dtype="<f8")
        zs = np.empty(int(count), dtype="<f8")
        xs[0], zs[0] = int(x0) / LINE_SCALE, int(z0) / LINE_SCALE
        if int(count) > 1:
            xs[1:] = (np.cumsum(steps[0::2].astype("<i8")) + int(x0)) / LINE_SCALE
            zs[1:] = (np.cumsum(steps[1::2].astype("<i8")) + int(z0)) / LINE_SCALE
        distances = np.full(int(count), LINE_STEP_M)
        distances[0] = int(d0) / LINE_SCALE
        np.add.accumulate(distances, out=distances)
        return (distances, xs, zs)

    # -- equality, because `Facts` is a frozen dataclass and compares field by field -----------------
    def __eq__(self, other: Any) -> bool:
        if isinstance(other, Line):
            if self is other:
                return True
            if self.points != other.points:
                return False
            if self._points is not None and other._points is not None:
                return self._points == other._points
            if self._parts is not None and other._parts is not None:
                return self._same_parts(other)
            if self._text is not None and other._text is not None:
                return self._text == other._text
            return self.tuples() == other.tuples()
        if isinstance(other, tuple):
            return self.tuples() == other
        return NotImplemented

    def _same_parts(self, other: "Line") -> bool:
        import numpy as np

        mine, theirs = self._parts, other._parts
        return ((mine[0], mine[1], mine[2], mine[4]) == (theirs[0], theirs[1], theirs[2], theirs[4])
                and np.array_equal(mine[3], theirs[3]))

    def __hash__(self) -> int:
        """Hash the points (a `Facts` is frozen, so it must hash; hashing one builds its line)."""
        return hash(self.tuples())

    def __repr__(self) -> str:
        return f"<line {self.points} points>"


#: The one empty line. A lap with no positions has no points to keep, so it has one object, and the
#: store writes nothing for it at all (`FLAG_LINE` clear). It holds nothing and builds nothing, which
#: is why `built` is false for it however often it is asked.
_EMPTY_LINE = Line()


def _arrays_of_points(points: Sequence[tuple[float, float, float]]) -> tuple[Any, Any, Any]:
    """Points as three arrays — the fallback for a line that only ever existed as text."""
    import numpy as np

    if not points:
        return (np.empty(0), np.empty(0), np.empty(0))
    block = np.array(points, dtype="<f8").reshape(-1, 3)
    return (block[:, 0].copy(), block[:, 1].copy(), block[:, 2].copy())


def encode_line(points: Sequence[tuple[float, float, float]]) -> str:
    """`"n|d0|x0|z0|dx,dz,dx,dz,…"` — centimetres, delta-coded, one string per lap.

    Each position is rounded to the centimetre **first**, and the steps are the exact differences of
    those integers, so reading the line back accumulates no error at all: every point comes back
    within half a centimetre of the one stored, however long the lap is.
    """
    if not points:
        return ""
    xs = [round(point[1] * LINE_SCALE) for point in points]
    zs = [round(point[2] * LINE_SCALE) for point in points]
    first = points[0]
    parts = [str(len(points)), f"{first[0] * LINE_SCALE:.0f}", str(xs[0]), str(zs[0])]
    steps: list[str] = []
    for index in range(1, len(points)):
        steps.append(str(xs[index] - xs[index - 1]))
        steps.append(str(zs[index] - zs[index - 1]))
    return "|".join(parts) + "|" + ",".join(steps)


def decode_line(encoded: str) -> tuple[tuple[float, float, float], ...]:
    """Read `encode_line` back, exactly to the centimetre it stored."""
    if not encoded:
        return ()
    head, _, tail = encoded.partition("|")
    count = int(head)
    rest = tail.split("|")
    if len(rest) < 3 or count <= 0:
        return ()
    d0 = float(rest[0]) / LINE_SCALE
    x = int(rest[1])
    z = int(rest[2])
    steps = [int(value) for value in rest[3].split(",")] if len(rest) > 3 and rest[3] else []
    out: list[tuple[float, float, float]] = [(d0, x / LINE_SCALE, z / LINE_SCALE)]
    distance = d0
    for index in range(0, len(steps) - 1, 2):
        distance += LINE_STEP_M
        x += steps[index]
        z += steps[index + 1]
        out.append((distance, x / LINE_SCALE, z / LINE_SCALE))
        if len(out) >= count:
            break
    return tuple(out)


# ------------------------------------------------------------------------------------------------
# Reading them back
# ------------------------------------------------------------------------------------------------


def _record_ok(record: Any, key: tuple[int, int], lap: int, *, allow_stale: bool = False) -> bool:
    """Is this record *this* lap's, by this build's rules — or, in `allow_stale`, by any rules?"""
    if not isinstance(record, dict):
        return False
    if record.get("v") != FACTS_VERSION:
        return False
    if not allow_stale and not _code_matches(record.get("code"), FACTS_VERSION, RULE_FILES):
        return False
    stored = record.get("fingerprint")
    return (isinstance(stored, list) and len(stored) == 2
            and tuple(stored) == (int(key[0]), int(key[1])) and int(record.get("lap") or 0) == lap)


def _from_record(record: dict[str, Any], folder: Path, lap: int, *, stale: bool = False) -> Facts | None:
    try:
        marks = tuple((float(row[0]), None if row[1] is None else float(row[1]),
                       None if row[2] is None else float(row[2]),
                       None if row[3] is None else float(row[3]),
                       None if row[4] is None else float(row[4]))
                      for row in record["marks"])
        span = record["span"]
        excursions = record.get("excursions")
        return Facts(
            folder=folder, lap=lap, key=tuple(record["fingerprint"]),      # type: ignore[arg-type]
            start_m=float(span[0]), end_m=float(span[1]),
            declared_m=float(record.get("declared_m") or 0.0), marks=marks,
            excursions=(None if excursions is None
                        else tuple((float(start), float(end)) for start, end in excursions)),
            _line=Line.from_encoded(str(record.get("line") or "")),
            last=None if record.get("last") is None else tuple(
                None if value is None else float(value) for value in record["last"]),
            stale=stale,
        )
    except (KeyError, TypeError, ValueError, IndexError):
        return None


def read(lap_path: str | Path, *, lap: int | None = None,
         allow_stale: bool = False) -> Facts | None:
    """The stored facts for one lap file, or None when there is none **for this version of it**.

    Two stores are read, in this order and for one release: the container (`laps.factstore`, one file
    per drive, where a record is written now) and the old one-JSON-file-per-lap store. A drive that
    has not been migrated answers from its JSON records and is migrated by the warm-up or by the
    background redo (`migrate`), never by a page: a page's read path stays a read.

    **A lap the container answers with a stamp this build did not write is not a lap this build can
    answer for**, and the read stops there instead of falling back to the old file — the old record
    would carry the same stamp, so the fallback would only pay a second read to say the same thing.
    Unless `allow_stale` is asked for, which is a page's way (v0.3.32): it answers with a
    record of another rule version when it is still this lap's, `Facts.stale` says which, and the
    page marks the row it is waiting for instead of waiting for the rebuild
    (`core.session.stored_only`). A caller that must be current — the fixture test, the sweep —
    asks without it.
    """
    path = Path(lap_path)
    key = fingerprint(path)
    if key is None:
        return None
    number = lap if lap is not None else _number_of(path)
    got = factstore.load(container_path(path), kind=factstore.FACTS, lap=number, key=key)
    if got is not None:
        stamp, stored = got
        if _stamp_matches(stamp):
            return _facts_of(stored, path.parent.parent, number, key)
        #: this lap's record, another build's answer: a page shows it (`stale`) and the sweep
        #: replaces it; nothing else may read it
        return (_facts_of(stored, path.parent.parent, number, key, stale=True)
                if allow_stale else None)
    record_path = facts_path(path)
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    fresh = _record_ok(record, key, number)
    if not fresh:
        if not allow_stale or not _record_ok(record, key, number, allow_stale=True):
            return None
    return _from_record(record, path.parent.parent, number, stale=not fresh)


def _facts_of(stored: dict[str, Any], folder: Path, lap: int,
              key: tuple[int, int], *, stale: bool = False) -> Facts | None:
    """The container's payload as `Facts` — the fields are the ones `Facts` is made of, already."""
    try:
        return Facts(folder=folder, lap=lap, key=key, stale=stale,
                     start_m=float(stored["start_m"]), end_m=float(stored["end_m"]),
                     declared_m=float(stored["declared_m"]), marks=tuple(stored["marks"]),
                     excursions=(None if stored["excursions"] is None
                                 else tuple(stored["excursions"])),
                     _line=Line.from_parts(stored.get("line")),
                     last=None if stored["last"] is None
                     else tuple(stored["last"]))
    except (KeyError, TypeError, ValueError):
        return None


def _number_of(path: Path) -> int:
    digits = "".join(char for char in path.stem if char.isdigit())
    return int(digits) if digits else 0


# ------------------------------------------------------------------------------------------------
# A drive's verdicts — the reader's answer, kept where the facts are
# ------------------------------------------------------------------------------------------------


def write_verdicts(folder: str | Path, folder_record: Mapping[str, Any],
                   laps: Mapping[int, Mapping[str, Any]]) -> bool:
    """Store a drive's reader answer in its container: one record a lap, plus the assembly.

    `folder_record` says what the drive's laps are *in order* — the reported position, the recorded
    lap it came from, and which source answered it — because a restart can cut one recorded lap into
    several reported ones and only the reader that did the cut knows how they line up. `laps` is one
    record a lap, `{"fingerprint": [size, mtime_ns], "span": …, "segments": [...]}`, keyed by the
    recorded lap number.

    **Never fatal** (`analysis.theory`'s and this module's rule for every store): a read-only install
    answers from the lap files exactly as before, and a container that cannot be written is not a
    page that fails. The facts records already in the file are copied as they stand — this writes
    every lap's verdict once, not once per lap (`factstore.replace_many`).
    """
    folder = Path(folder)
    path = container_path(Path(folder) / "laps" / "lap_001.csv", folder)
    stamp = verdict_stamp()
    records: list[tuple[int, int, str, Mapping[str, Any]]] = [
        (factstore.VERDICT, 0, stamp, dict(folder_record))]
    for lap, record in sorted(laps.items()):
        records.append((factstore.VERDICT, int(lap), stamp, dict(record)))
    try:
        return factstore.replace_many(path, records)
    except (OSError, ValueError, TypeError):        # a store is an acceleration, never the answer
        return False


def read_verdicts(folder: str | Path) -> dict[int, dict[str, Any]]:
    """Every **verdict** record of one drive, in one read of its container — `{lap: record}`.

    Key `0` is the assembly (order, sources, notes, the drive record it was made for). A record made
    by another verdict rule generation is dropped here, so a caller that gets a folder record and a
    record for every lap it names can serve the answer as it stands (`laps.read._stored_folder`);
    anything less is a miss, and the reader builds the answer again.
    """
    folder = Path(folder)
    path = container_path(Path(folder) / "laps" / "lap_001.csv", folder)
    out: dict[int, dict[str, Any]] = {}
    for lap, (stamp, record) in factstore.load_all(path, kind=factstore.VERDICT).items():
        if _verdict_stamp_matches(stamp) and isinstance(record, dict):
            out[int(lap)] = record
    return out


# ------------------------------------------------------------------------------------------------
# Working them out
# ------------------------------------------------------------------------------------------------


def _mark_distances(start: float, end: float, declared: float,
                    near: Sequence[float] = (),
                    span: tuple[float, float] | None = None) -> list[float]:
    """Every distance a sector bound can name for this lap, ascending and without duplicates.

    The sector grid's bounds are multiples of 200 m clamped to the folder's length; the folder's
    length is the longest lap's `end_m` (or the length `session.json` declares, **rounded to a
    millimetre and then to a decimetre** — `analysis.series.Session.length_m` and the grid's own
    `from_m`/`to_m`). So the lattice is every 200 m the lap reached, its own first and last row, and
    both roundings of the declared length when the folder states one **and the lap reaches it** — and
    it does not depend on which laps are in the folder today.

    `span` is the extent of the lap's own rows, which is **wider than the timing window**: the 16:03
    drive's lap 7 starts its clock at 297.6 m while its rows begin at 0.8 m, and
    `analysis.drivable.Evidence.state` answers 0 m and 200 m there from the row before the clock. A
    lattice that began at `start` would answer those two distances with the state at 297.6 m — 228 m
    from where the car was — so it reaches as far as the rows do.

    `near` is the lap's own rows within `_TAIL_M` of either end. A folder's length is one of its
    laps' last rows, and two recordings of one track cross the line a metre or two apart, so the
    length a *sibling* folder states falls inside this lap's final metres — between two rows, where
    the drivable rule interpolates. With those rows stored, the state at that bound is the same
    interpolation over the same two rows, so it is the point the live rule would have read and not an
    approximation of it. (And at the *start*, a bound that falls in a lap's opening metres is exact
    the same way.)
    """
    low = float(start) if span is None else min(float(start), float(span[0]))
    high = float(end) if span is None else max(float(end), float(span[1]))
    distances = {low, high, float(start), float(end)}
    step = 200.0
    index = int(math.floor(low / step))
    while index * step <= high + 1e-9:
        if index * step >= low - 1e-9:
            distances.add(float(index * step))
        index += 1
    for distance in near:
        if low <= float(distance) <= high:
            distances.add(float(distance))
    if declared > low:
        # the exact length, and the two roundings the grid and the page print for it — but only where
        # the lap reaches: a lap that ends 13 km short of the line must not have the line's distance in
        # its lattice, or a state asked there would interpolate across the missing 13 km
        for value in (float(declared), round(float(declared), 3), round(float(declared), 1)):
            if low <= float(value) <= high:
                distances.add(float(value))
    return sorted(distances)


#: The final and opening metres of a lap are marked at every row — see `_mark_distances`.
_TAIL_M = 25.0


def _line_of(axis: tuple[Any, ...]) -> tuple[tuple[float, float, float], ...]:
    """Positions every `LINE_STEP_M`, from the join's own axis (holes dropped, never zeroed)."""
    if not axis:
        return ()
    import numpy as np

    distances, xs, zs, _speeds = axis
    if distances.size < 2:
        return ()
    keep = np.isfinite(distances) & np.isfinite(xs) & np.isfinite(zs)
    if not bool(keep.any()):
        return ()
    distances, xs, zs = distances[keep], xs[keep], zs[keep]
    first, last = float(distances[0]), float(distances[-1])
    if last <= first:
        return ()
    count = int((last - first) // LINE_STEP_M) + 1
    out: list[tuple[float, float, float]] = []
    # one `np.interp` apiece over the whole lattice, rather than a search per point
    grid = first + LINE_STEP_M * np.arange(count)
    if grid[-1] < last:
        grid = np.append(grid, last)
    x_at = np.interp(grid, distances, xs)
    z_at = np.interp(grid, distances, zs)
    for at, x, z in zip(grid.tolist(), x_at.tolist(), z_at.tolist()):
        out.append((round(float(at), 3), round(float(x), 3), round(float(z), 3)))
    return tuple(out)


def measure(lap_path: str | Path, *, lap: int | None = None,
            declared_m: float = 0.0) -> Facts | None:
    """Work one lap's facts out of its file — the one expensive read, paid once.

    The sector times and the clock come from the project's own trace reader
    (`timeloss.LapTrace.from_csv`), the positions and speeds from `analysis.drivable._axis_of`'s own
    axis, and the excursions from `analysis.drivable._lap_of` + `analysis.offtrack.find_excursions`
    — so a stored fact is the answer those readers give, not a second implementation of them. A lap
    with no usable rows (`timeloss.EmptyLap`) has no facts at all: it is not a lap, and the pages
    already leave it out.
    """
    from analysis import drivable, series, timeloss

    path = Path(lap_path)
    key = fingerprint(path)
    if key is None:
        return None
    number = lap if lap is not None else _number_of(path)
    # **One read of the lap for the three things this measures** — the trace, the drivable axis and
    # the terrain — out of the store's own columns (2026-12-08). It used to be three: the
    # trace's 20 545 row dicts, `raw` built from those same dicts, and `series._lap_columns` parsing
    # the terrain out of the text a second time. Measured on a 16-drive Nordschleife family, one cold
    # Report: 65 laps in 12.5 s, of which 1.9 s was `timeloss._f` over **26.9 million** cells and
    # 1.9 s more `row.get` over 26.7 million — every one of those cells was already a python float in
    # the store. The answers are the same cells either way; a lap with no readable store reads the
    # text below exactly as it always did.
    stored = timeloss.columns_of_lap(
        path, tuple(timeloss.TRACE_COLUMNS) + tuple(drivable.CHANNELS))
    try:
        if stored is not None:
            columns, row_count = stored
            trace = timeloss.LapTrace.from_columns(
                columns, row_count=row_count, number=number, path=str(path),
                track_length_m=float(declared_m))
            raw = {name: columns.get(name) or [] for name in drivable.CHANNELS}
        else:
            columns, rows = timeloss.read_trace_csv(path)
            if not columns:
                return None
            trace = timeloss.LapTrace.from_rows(rows, number=number, path=str(path),
                                                track_length_m=float(declared_m))
            raw = {name: [row.get(name) for row in rows] for name in drivable.CHANNELS}
            terrain = series._lap_columns(path, _TERRAIN)
            for name in _TERRAIN:
                raw[name] = terrain.get(name) or []
    except (timeloss.EmptyLap, OSError, ValueError):
        return None
    start, end = float(trace.s0), float(trace.s1)
    if not (end > start):
        return None
    axis = drivable._axis_of(raw)
    evidence = drivable.Evidence(folder=path.parent.parent, excursions={}, axis={number: axis})
    excursions: tuple[tuple[float, float], ...] = ()
    try:
        report = drivable.find_excursions(drivable._lap_of(number, raw))
        excursions = (() if report is None
                      else tuple((float(item.start_m), float(item.end_m)) for item in report.excursions))
    except Exception:                     # a lap the detector cannot read is no evidence, not an error
        excursions = ()
    marks: list[tuple[float, float | None, float | None, float | None, float | None]] = []
    axis_rows = axis[0] if axis is not None else []
    span = (float(axis_rows[0]), float(axis_rows[-1])) if axis_rows.size else None
    near: list[float] = []
    if axis_rows.size:
        near = [float(value) for value in axis_rows
                if (float(value) <= float(axis_rows[0]) + _TAIL_M
                    or float(value) >= float(axis_rows[-1]) - _TAIL_M)]
    for distance in _mark_distances(start, end, float(declared_m), near, span):
        try:
            clock = _num(trace.time_at(distance))
        except (ValueError, IndexError):
            clock = None
        state = evidence.state(number, distance)
        marks.append((distance, clock,
                      None if state is None else _num(state.x_m),
                      None if state is None else _num(state.z_m),
                      None if state is None else _num(state.speed_kmh)))
    last = None
    if axis_rows.size:
        last = (None if trace.time_at(float(axis_rows[-1])) is None
                else _num(trace.time_at(float(axis_rows[-1]))),
                _num(axis[1][-1]) if axis[1].size else None,
                _num(axis[2][-1]) if axis[2].size else None,
                _num(axis[3][-1]) if axis[3].size else None)
    return Facts(folder=path.parent.parent, lap=number, key=key, start_m=start, end_m=end,
                 declared_m=float(declared_m), marks=tuple(marks), excursions=excursions,
                 _line=Line.from_points(_line_of(axis)), last=last)


_TERRAIN = ("terrain_fl", "terrain_fr", "terrain_rl", "terrain_rr")


def _num(value: Any) -> float | None:
    """A recorded number, or `None` where the recording states none — never NaN, never `inf`.

    `analysis.drivable.Evidence.state` answers a lap with no position columns with NaN (its axis
    carries NaN for a cell the file does not fill), which the project's own rule (§13 D1: a missing
    value is empty, never zero) and its JSON rule (§3: never NaN, never the token `inf`) both refuse
    to store. It is stored as nothing, which is what the rule reads it as anyway: `State.placed` is
    False for a plain `None`, and no page could print a NaN gap.
    """
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if number != number or math.isinf(number) else number

_LOCK = threading.Lock()
#: How much of the in-memory facts is kept, as **bytes** rather than a count: a stored lap is ~128 kB
#: on the 25 km Nordschleife and a few kB on a 4 km track, so a count would be a different amount of
#: memory on every track — and the disk record is behind it anyway.
#:
#: Since 2026-12-04 that bound is the **process's** budget and not a second one of 64 MB: two
#: bounds meant the app could hold 256 MB of answers plus 64 MB of facts and report neither figure,
#: and the driver's question was precisely "where does the memory go". `_BYTES` is the cache's own
#: charge, kept because `tests/test_k1_facts.py` and the rig's own probe read it.
_CACHE = memory.ByteCache("laps.facts", model=16)
_BYTES = 0


def _folder_key(folder: Path, laps: dict[int, Path]) -> tuple[Any, ...]:
    """A folder's identity for the in-memory cache: its path and each lap file's own fingerprint.

    The same rule the disk record uses per lap, applied to the folder: a new lap, a delete, a
    rebuilt lap or an import changes this key, so nothing stale can be answered from it.
    """
    return (str(folder),) + tuple(sorted((number, fingerprint(path) or (0, 0))
                                         for number, path in laps.items()))


def _bytes_of(entry: "FolderFacts | None") -> int:
    if entry is None:
        return 0
    total = 1024
    for facts in entry.laps.values():
        # `line_points`, not `len(facts.line)`: the count is in the record, and building 12 696 points
        # to count them is the cost this release removed (v0.3.33)
        total += 64 * len(facts.marks) + 24 * facts.line_points + 64 * len(facts.excursions or ())
    return total


class FolderFacts:
    """One drive's laps as their facts state them — what `analysis.theory` asks instead of a parse.

    The two questions the drivable rule asks of a lap (`left_road`, `state`) are answered here with
    `analysis.drivable`'s own code on the stored evidence, so there is one rule in the project and
    not two: `left_road` is `drivable.Evidence.left_road` over the stored spans, and `state` is
    `drivable.State` built from the stored lattice.
    """

    def __init__(self, folder: Path, laps: dict[int, Facts]):
        self.folder = Path(folder)
        self.laps = dict(laps)
        self._evidence: Any = None
        #: at least one lap came from a record this build did not make (see `Facts.stale`)
        self.stale: bool = False

    # -- what the drivable rule asks ---------------------------------------------------------------
    def excursions_of(self, lap: int) -> tuple[tuple[float, float], ...] | None:
        facts = self.laps.get(int(lap))
        return None if facts is None else facts.excursions

    @property
    def evidence(self):
        """`drivable.Evidence` over the stored excursion spans — the rule itself, not a copy."""
        from analysis import drivable

        if self._evidence is None:
            self._evidence = drivable.Evidence(
                folder=self.folder,
                excursions={number: (facts.excursions or ())
                            for number, facts in self.laps.items()},
                axis={})
        return self._evidence

    def left_road(self, lap: int, from_m: float, to_m: float, **kwargs: Any):
        return self.evidence.left_road(lap, from_m, to_m, **kwargs)

    def state(self, lap: int, distance: float):
        facts = self.laps.get(int(lap))
        return None if facts is None else facts.state(distance)

    # -- identity ----------------------------------------------------------------------------------
    def span(self, lap: int) -> tuple[float, float] | None:
        facts = self.laps.get(int(lap))
        return None if facts is None else facts.span

    @property
    def declared_m(self) -> float:
        return max((facts.declared_m for facts in self.laps.values()), default=0.0)

    @property
    def length_m(self) -> float:
        """The folder's length as `analysis.series.Session.length_m` states it, from the facts.

        `session.json`'s declared length when it carries one, else the longest lap's own span — the
        same rule and the same rounding to a millimetre, because the sector count and the last
        sector's bound are read from it.
        """
        declared = round(self.declared_m, 3)
        if declared > 0:
            return declared
        return round(max((facts.span_m for facts in self.laps.values()), default=0.0), 3)


def of_folder(folder: str | Path, *, build: bool = True,
              allow_stale: bool = False) -> FolderFacts | None:
    """One drive's facts: read back where they exist, worked out once where they do not.

    `build=False` never works a lap out: the drive is answered from the records that exist, and a lap
    with none is simply not in the entry. That is a **page's** way (v0.3.32): no page request may
    compute a lap's facts on the request's own path, because that is the rig's 114.69 s History and
    36.27 s Report — the answer arrives from the background sweep a moment later
    (`core.warm.warm_laps`, newest drive first), and the page marks the row it is waiting for.

    `allow_stale=True` reads records of another rule version too (`Facts.stale`). Those answers are
    **not** kept in the in-memory cache: a stale answer must never outlive the record it came from in
    a process that will still be running when the sweep has replaced it.

    `None` when the folder has no readable lap at all. Nothing here is fatal: a record that cannot be
    written (a read-only install) is still answered for this run.
    """
    global _BYTES
    folder = Path(folder)
    laps = laps_of(folder)
    if not laps:
        return None
    key = _folder_key(folder, laps)
    use_cache = not allow_stale
    if use_cache:
        with _LOCK:
            if key in _CACHE:
                return _CACHE[key]
    stored: dict[int, Facts] = {}
    any_stale = False
    for number, path in laps.items():
        facts = read(path, lap=number, allow_stale=allow_stale)
        if facts is None and build:
            facts = write(path, lap=number, declared_m=declared_length(folder))
        if facts is not None:
            stored[number] = facts
            any_stale = any_stale or facts.stale
    if build:
        # the drive may still be answering from the old per-lap files: move them into the container
        # now, so the next read is one open. Never fatal — a store that cannot be written answers
        # exactly as it did before this release.
        try:
            migrate(folder)
        except OSError:
            pass
    entry = FolderFacts(folder, stored) if stored else None
    if entry is not None:
        entry.stale = any_stale
    if use_cache and not any_stale:
        with _LOCK:
            _CACHE.put(key, entry, _bytes_of(entry))
            _BYTES = _CACHE.bytes
    return entry


def migrate(folder: str | Path) -> int:
    """Move one drive's records out of the old per-lap JSON store and into its container.

    **This is the migration, and it is a re-encoding and not a re-measurement**: the record read is the
    record written, field for field (`tests/test_store_formats.py` compares every lap of every drive
    before and after, exactly), so a migrated drive answers what it answered. A record written by
    another build (`_record_ok` false) is not migrated — it is dropped, and the lap is worked out again
    by whoever needs it, which is the rule the store has always had for a stale record.

    Returns how many records moved. Called by `of_folder` when it finds the old files, so a store heals
    drive by drive at whatever rate the warm-up reaches them, and by `tests/test_store_formats.py`. It
    is idempotent: a drive with no old files is no work at all.
    """
    from core.session import read_json

    folder = Path(folder)
    store = facts_path(folder / "laps" / "lap_000.csv", folder).parent
    try:
        legacy = sorted(path for path in store.glob("*.json") if not path.name.startswith("_"))
    except OSError:
        return 0
    if not legacy:
        return 0
    laps = {path.stem: number for number, path in laps_of(folder).items()}
    numbers = {path.name: number for number, path in laps_of(folder).items()}
    container = factstore.container_path(store)
    records: list[tuple[int, int, str, Any]] = []
    # what the container already holds (a migration that was cut short keeps its records) — with the
    # key each is stored under: `write` below re-lays the whole file, and a record written without its
    # key is a record no page can match to its lap, so the migration would empty the drive it heals
    for number, got in factstore.load_all_keys(container).items():
        records.append((factstore.FACTS, number, got[0], got[2], got[1]))
    for number, got in factstore.load_all_keys(container, kind=factstore.SCAN).items():
        records.append((factstore.SCAN, number, got[0], got[2], got[1]))
    moved = 0
    keep: set[str] = set()
    for path in legacy:
        name = path.name
        if name.endswith(SCAN_SUFFIX):
            stem, kind = name[:-len(SCAN_SUFFIX)], factstore.SCAN
        else:
            stem, kind = path.stem, factstore.FACTS
        number = laps.get(stem)
        if number is None:
            continue                                    # a record of a lap that is not there any more
        lap_path = laps_of(folder)[number]
        key = fingerprint(lap_path)
        try:
            payload = read_json(path)
        except (OSError, ValueError):
            continue
        if key is None or not isinstance(payload, dict):
            continue
        if kind == factstore.SCAN:
            if (payload.get("v") != FACTS_VERSION or payload.get("code") != _fingerprint()
                    or payload.get("fingerprint") != list(key)
                    or not isinstance(payload.get("facts"), dict)):
                keep.add(name)                          # not this lap's scan: not migrated, not kept
                continue
            record: Any = {"fingerprint": list(key), "facts": payload["facts"]}
        else:
            if not _record_ok(payload, key, number):
                continue
            record = payload
        records.append((kind, number, _stamp(), record))
        keep.add(name)
        moved += 1
    if not moved:
        return 0
    if not factstore.write(container, records):
        return 0
    for path in legacy:
        if path.name in keep:
            try:
                path.unlink()
            except OSError:
                pass
    return moved


def declared_length(folder: str | Path) -> float:
    """`session.json`'s declared lap length, or 0.0 — never a claim the recording does not make."""
    try:
        from core.session import lap_length_m, read_json

        return lap_length_m(read_json(Path(folder) / "session.json"))
    except (OSError, ValueError, TypeError):
        return 0.0


# ------------------------------------------------------------------------------------------------
# One drive's page record
# ------------------------------------------------------------------------------------------------
#: Bumped when the *shape* of a drive's record changes. What it *means* is `DRIVE_RULES`.
#:
#: v0.3.35 added `"twin"` to the record and `"twins"` to its key **without** a bump: the field is
#: additive, the answer inside is unchanged, and a record of the previous shape is not this build's
#: *key* anyway (its key has no `twins`), so `drive_state` serves it stale and the sweep redoes it — a
#: bump would instead throw it away, and a page would wait for its drive on the install.
DRIVE_VERSION = 1

#: **The rule generation of a drive's page record** (v0.3.32) — bumped by hand, and only when
#: what `analysis.report.build_report` computes changes. It replaces the sizes and mtimes of
#: `DRIVE_RULE_FILES` that v0.3.31 carried, which is why the rig's first Report after an install had
#: to rebuild the record (36.27 s during the sweep) and why the warm-up rewrote 952 answers nobody
#: had changed. Bump it with `RULES_VERSION`'s fixture test's sibling:
#: `tests/test_facts_version.py` holds a drive's checked-in report and fails when its answer moved
#: while this number stayed.
DRIVE_RULES = 1

#: The modules a drive's page record is decided by — **every** reader whose answer is inside it.
#: A change to any of them expires every record, so a record can never answer for code that did not
#: make it (the same guarantee `FACTS_VERSION` and `RULE_FILES` give a lap's record).
DRIVE_RULE_FILES = (
    "analysis/report.py", "analysis/timeloss.py", "analysis/series.py", "analysis/mistakes.py",
    "analysis/corners.py", "analysis/names.py", "analysis/drivable.py", "analysis/offtrack.py",
    "analysis/pbcompare.py", "analysis/theory.py", "laps/read.py", "laps/classify.py",
    "laps/authority.py", "laps/pb.py", "laps/facts.py", "core/csvio.py",
    # the reader a drive's record is built through (v0.3.24): a change to how a lap is read changes
    # every page's answer, and a record that did not notice it would answer from a measurement made
    # by other code (the L18 add-on's class of bug).
    "laps/columns.py", "analysis/gazetteer.py", "core/session.py",
)

#: **Not a disk bound any more** (v0.3.34, the rig's lead finding). This used to be the number of
#: `_drive.json` kept, oldest deleted first — and on a rig with **93 drives with laps** it made the
#: warm-up impossible to finish: 93 − 64 = 29 drives were never fresh, every sweep wrote 29 records
#: and evicted 29 others, and the next start redid them for ever (62 min after an install, ~27 min on
#: every start after, 3 557 s and 1 530 s of CPU). A drive's record belongs to the drive, exactly as
#: its `facts.scb` does: the disk has no cap, and a bound on *memory* is `core.memory`'s byte budget,
#: which is where a count belongs. The name stays because tests and readers ask what it means.
DRIVE_RECORDS: int | None = None

#: The record's file name inside the drive's store folder. Leading underscore: `prune` removes the
#: records of laps that are gone and keeps this one, which is named for the drive and not for a lap.
DRIVE_FILE = "_drive.json"

def _drive_fingerprint() -> int:
    """What a drive record must say it was measured by: this build's rule generation."""
    return DRIVE_RULES


def drive_path(folder: str | Path) -> Path:
    """`sessions/<drive>/` -> `<cache>/facts/<drive>-<hash>/_drive.json`.

    Beside the lap records of the same drive (`facts_path`), under the same hash of its full path,
    so a copy of a drive elsewhere is a different record and a drive deleted and imported again
    cannot answer with the old folder's record.
    """
    folder = Path(folder)
    return directory() / drive_identity(folder) / DRIVE_FILE


def drive_twins(folder: str | Path) -> int:
    """How many native windows of this drive's car/track/layout sit in its pool — the record's pool key.

    **A drive's page record is a two-folder answer** (G45, the v0.3.35 store defect). A SimHub copy's
    validity and weather are the native recording's (`laps.pb.record_answers` merges them into the
    copy's rows), so the record says something about a folder *beside* the drive — and `drive_key`
    used to name only the drive. A copy of the 14:37 drive laid out alone was therefore answered from
    the record built beside its 14:38 twin, and four `validity not known` rows never appeared.

    The person's ruling (v0.3.35): *the record names the twin folder it used, and the answer is redone
    only when that twin appears or goes.* This is the "appears or goes" half, as a number the key
    carries: `laps.pb.native_windows(folder)`, the native windows of this car/track/layout in the
    folder's own sessions directory — the index the pairing itself uses. A native window added or
    removed moves it; a new SimHub drive of the same track does not; nothing else does. A native
    drive's own record merges nothing and its count is 0, so its key never moves for the pool.

    A record carrying a different count is **not fresh** (`drive_state`): the sweep redoes it, and a
    page that has nothing else still answers with it (`allow_stale=True`) marked *being updated* —
    never as wrong, because a count that moved does not say the answer moved.
    """
    from laps import pb                                    # lazy: `laps.pb` imports `core.session`

    try:
        return int(pb.native_windows(folder))
    except Exception:                                      # a folder that cannot be read: no twin known
        return 0


def drive_key(folder: str | Path) -> dict[str, Any]:
    """What the record is this drive's **now**: one fingerprint per file the pages read.

    Every file of the folder that a page's answer can depend on — `session.json`, `raw.csv.gz` and
    each `laps/lap_*.csv` — by size and mtime in nanoseconds, the rule `core.session._folder_key`
    uses. A lap rewritten, a lap deleted, a lap added, a stream finished or repaired: the key is not
    the record's, the record is not read, and the drive is worked out again.

    **And the pool** (`twins`, v0.3.35): a record holds a copy's validity and weather from the native
    recording of the same drive, so the number of native windows of this car/track/layout beside it
    is part of what the record is this drive's — see `drive_twins`.
    """
    folder = Path(folder)

    def _stat(name: str) -> list[Any] | None:
        try:
            stat = (folder / name).stat()
        except OSError:
            return None
        return [stat.st_size, stat.st_mtime_ns]

    laps: list[list[int]] = []
    for number, path in sorted(laps_of(folder).items()):
        stat = fingerprint(path)
        if stat is not None:              # a lap deleted while this ran is simply not in the key
            laps.append([number, stat[0], stat[1]])
    # LOCAL FIX L26 (rig 2026-12-10, the driver's decision): no twin count in the key. The count
    # made every stored record "old" at the v0.3.35 install (104 drives rebuilt, 1 h 34 min) and
    # marked 42 drives for a redo after one new drive. A copy and its native twin are recorded
    # together; the twin changes only by a Delete or an Import, and those name the drives they
    # touch (`forget_twins_of`). `drive_state` also checks that the named twin is still there.
    return {"session": _stat("session.json"), "stream": _stat("raw.csv.gz"), "laps": laps}


def read_drive(folder: str | Path, *, allow_stale: bool = False) -> dict[str, Any] | None:
    """The drive's stored page record, or `None` when it is not this drive's or not this build's.

    `allow_stale=True` answers with a record of another rule version too (v0.3.32): a page shows
    the stored numbers and marks the drive *being updated* while the sweep redoes it, instead of
    waiting for `build_report` — the rig's 36.27 s Report during the sweep.

    Never raises: a record that cannot be read is a drive the page works out again.
    """
    return drive_state(folder, allow_stale=allow_stale).get("report")


def drive_state(folder: str | Path, *, allow_stale: bool = False) -> dict[str, Any]:
    """`read_drive` plus the things a page needs to *say* about it.

    `{"report": dict | None, "fresh": bool, "stored": bool, "twin": str | None}` — `fresh` when the
    record is this build's answer for **this pool** (its key, the twin count included), `stored` when
    there is a record at all (a stale one is still shown), and `twin` the folder name of the native
    recording the stored answer used (`None` when it used none — a native drive's own record, or a
    copy whose drive has no native window here). A page asks once and prints one mark; the sweep asks
    the same question to know which drives it still owes.

    **A record whose twin count moved is not fresh, never wrong** (v0.3.35): a native window
    appearing beside or going from a copy's drive is a reason to redo the record, and it is not a
    statement that the stored answer was false. So the answer is still served — `allow_stale=True`
    is what a page asks, and the sweep reaches it.

    `drive_freshness` is the same answer with the sentence that says *why* a record is not this
    build's answer: the sweep's own question prints it, and a person looking at a drive the sweep
    will not leave alone can ask for it (`tools/sweep_reasons.py`).
    """
    state = drive_freshness(folder, allow_stale=allow_stale)
    state.pop("why", None)
    return state


def drive_freshness(folder: str | Path, *, allow_stale: bool = False) -> dict[str, Any]:
    """`drive_state` plus `"why"`: the sentence for a record that is not this build's answer.

    Two drives arriving can make old drives owe an answer without their own files moving — a SimHub
    window's answer names the native recording beside it, so native windows of the same car and track
    appearing or going expire its record (`record_state`). That is the question this answers, in
    words, so the sweep's account and a person's reading of it cannot be two rules.
    """
    from core.session import read_json

    empty: dict[str, Any] = {"report": None, "fresh": False, "stored": False, "twin": None,
                             "why": "there is no record of it yet"}
    try:
        payload = read_json(drive_path(folder))
    except FileNotFoundError:
        return empty
    except (OSError, ValueError):
        return {**empty, "why": "its record cannot be read"}
    if not isinstance(payload, dict) or payload.get("v") != DRIVE_VERSION:
        return empty
    report = payload.get("report")
    if not isinstance(report, dict):
        return {**empty, "why": "its record holds no answer"}
    twin = payload.get("twin")
    twin = None if twin is None else str(twin)
    fresh, why = record_state(payload, folder)             # LOCAL FIX L26
    if not fresh and not allow_stale:
        return {"report": None, "fresh": False, "stored": True, "twin": twin, "why": why}
    return {"report": report, "fresh": fresh, "stored": True, "twin": twin, "why": why}


def record_fresh(payload: dict[str, Any], folder: str | Path) -> bool:
    """Is this stored drive record the drive's answer now? One rule, for the app and for the tool.

    LOCAL FIX L26 (rig 2026-12-10): a key stored by v0.3.35 carries `twins`; it is ignored, so those
    records stay this build's answer and nothing is rebuilt. A record that names its twin follows
    that twin's folder; a record that used none follows the count of native windows.

    It is `record_state`'s first half: the rule is written once, and the sentence that says which
    half failed is read from the same place.
    """
    return record_state(payload, folder)[0]


def _recording_count(count: int) -> str:
    """`0` recording(s) in words a person reads: "no native recording", "1 native recording", "3 …"."""
    if count <= 0:
        return "no native recording"
    return f"{count} native recording" + ("" if count == 1 else "s")


def record_state(payload: dict[str, Any], folder: str | Path) -> tuple[bool, str]:
    """Is this stored drive record the drive's answer now — and, when it is not, why not.

    The second half is one plain sentence, because it is printed: by the sweep's own tool
    (`tools/sweep_reasons.py`) and by anything that has to explain a drive the sweep keeps reaching.

    * *the rules that made it have changed* — `DRIVE_VERSION` / `DRIVE_RULES` moved;
    * *its own files have changed since it was built* — `drive_key` (a lap added, deleted or
      rewritten);
    * *the recording it used is not beside it any more* — the twin it named is gone;
    * *N native recordings of this car and track now, and its record was built beside M* — a record
      that used **no** twin follows that count (`drive_twins`, the pool half of the key): a native
      window of the same car/track/layout appearing or going may be its twin, and deciding whether
      it really is costs the pairing itself (`laps.pb`), which is what the redo then does.

    A native drive's own record has a count of 0, so it never moves for the pool; a record that
    names its twin follows only that folder. That is why one new drive makes a few old drives owe
    an answer and leaves the rest alone.
    """
    twin = payload.get("twin")
    twin = None if twin is None else str(twin)
    stored_key = payload.get("key")
    natives = payload.get("natives")
    if isinstance(stored_key, dict):
        if natives is None:
            natives = stored_key.get("twins")      # a v0.3.35 record kept its count in the key
        stored_key = {name: value for name, value in stored_key.items() if name != "twins"}
    if not _code_matches(payload.get("code"), DRIVE_VERSION, DRIVE_RULE_FILES):
        return False, "the rules that made it have changed"
    if stored_key != _normal_key(drive_key(folder)):
        return False, "its own files have changed since it was built"
    if twin is not None:
        if not (Path(folder).parent / twin).is_dir():          # the twin it used is still there
            return False, f"the recording it used ({twin}) is not beside it any more"
        return True, ""
    if natives is not None:
        # a record that used **no** twin: a native window of its car/track/layout that appeared may be
        # its twin, so only these few records follow the count (a native drive's own count is always
        # 0). A record with a twin never does.
        now = drive_twins(folder)
        if now > int(natives):             # one that left was not the twin of a record without one
            return False, (f"{_recording_count(now)} of this car and track now, and its record was "
                           f"built beside {_recording_count(int(natives))}")
    return True, ""


def _normal_key(key: dict[str, Any]) -> dict[str, Any]:
    """The key as JSON holds it (tuples become lists), so a stored key compares equal to a live one.

    v0.3.35: `twins` is the pool's half of the key (`drive_twins`). A record written before the field
    existed has no `twins` in its stored key, so it is not this build's answer — it is served stale
    (`allow_stale=True`) while the sweep redoes it, and it is never thrown away.
    """
    laps = key.get("laps") or []
    return {"session": None if key.get("session") is None else list(key["session"]),
            "stream": None if key.get("stream") is None else list(key["stream"]),
            "laps": [[int(number), int(size), int(mtime)] for number, size, mtime in laps]}


def write_drive(folder: str | Path, report: dict[str, Any], *, twin: str | Path | None = None) -> bool:
    """Keep one drive's page record. `False` when it cannot be written — never fatal, never raised.

    `twin` is **the native recording the answer was built from**, by folder name — the person's
    ruling of v0.3.35: *the record names the twin folder it used*. `analysis.report.page_report`
    passes it from `laps.pb.record_copy`, the same rule that merged the record's validity into this
    drive's rows, so the name a page prints and the name the store keeps cannot be two answers. It is
    `None` for a native drive (its own record merges nothing) and for a copy whose drive has no
    native window in the pool.

    The report is written as JSON, so a value JSON cannot hold is a record that is not written (the
    page has already answered from the report in hand). A record that cannot be written is a page
    that is worked out again next time, which is what happened before this store existed.
    """
    from core.session import write_json_atomic

    payload = {"v": DRIVE_VERSION, "code": _drive_fingerprint(), "folder": str(Path(folder)),
               "key": _normal_key(drive_key(folder)),
               "twin": None if twin is None else str(Path(twin).name),
               "natives": drive_twins(folder) if twin is None else None,     # LOCAL FIX L26
               "report": report}
    try:
        write_json_atomic(drive_path(folder), payload, durable=False)    # LOCAL FIX L49
    except (OSError, TypeError, ValueError):
        return False
    _trim_drives()
    return True


def forget_drive(folder: str | Path) -> None:
    """Drop one drive's record (a delete, a rebuild, an import into the same folder)."""
    try:
        drive_path(folder).unlink()
    except OSError:
        pass


def forget_twins_of(folder: str | Path, *, appeared: bool = False,
                    keep: Iterable[str] = ()) -> list[str]:
    """Drop the page records that depend on `folder` as their twin. LOCAL FIX L26 (rig 2026-12-10).

    Called where a drive is deleted, loses laps, or is imported — the only moments a twin changes.
    A record that **names** `folder` as its twin is dropped (its merged validity came from there).
    With `appeared=True` (an import) the records of the same car/track/layout in the same sessions
    folder that used **no** twin are dropped too, because the new drive may now be theirs. A dropped
    record is one drive built again, by the sweep or by the page that asks. `keep` names drives whose
    record stays: the other recordings of a drive that was just named as a whole. Returns the drive names.
    Never raises.
    """
    from core import driver as core_driver
    from core.session import read_json

    folder = Path(folder)
    dropped: list[str] = []
    keep = set(keep)
    wanted = None
    wanted_driver = core_driver.key(folder)
    if appeared:
        try:
            from laps import pb

            wanted = pb.identity(read_json(folder / "session.json"))
        except Exception:
            wanted = None
    try:
        records = list(directory().glob(f"*/{DRIVE_FILE}"))
    except OSError:
        return dropped
    for path in records:
        try:
            payload = read_json(path)
            other = Path(str(payload.get("folder") or ""))
            if other == folder or other.parent != folder.parent or other.name in keep:
                continue
            twin = payload.get("twin")
            drop = twin is not None and str(twin) == folder.name
            if (not drop and appeared and twin is None and wanted is not None and all(wanted)
                    and core_driver.key(other) == wanted_driver):
                from laps import pb

                mine = read_json(other / "session.json")
                drop = (str(mine.get("source") or "") not in pb.NATIVE_SOURCES
                        and pb.identity(mine) == wanted)
            if drop:
                path.unlink()
                dropped.append(other.name)
        except Exception:
            continue
    return dropped


# ------------------------------------------------------------------------------------------------
# One lap's *scan*: the four numbers `best_lap` reads off a lap without building its channels
# ------------------------------------------------------------------------------------------------
#: `timeloss.scan_facts` answers which lap is the fastest of a drive and how far it got, from three
#: columns of the lap file — the question the Graphs and Lines payloads ask first, before they parse
#: anything. It is a property of a finished lap like every record here, so it is stored the same way:
#: beside the lap's facts, keyed on the lap file's fingerprint and on the code that measured it.
#:
#: It is a **separate** record on purpose: `facts.read` holds a lap's marks, its line and its
#: excursions, and asking for one of those costs a full `measure` (a trace plus the drivable axis).
#: A page that only wants to know which lap is the reference must not pay for a line it will not
#: draw, so the scan has its own small file and its own cheap read.
SCAN_SUFFIX = ".scan.json"


def scan_path(lap_path: str | Path, folder: str | Path | None = None) -> Path:
    """`laps/lap_003.csv` -> `<cache>/facts/<drive>-<hash>/lap_003.scan.json`."""
    path = Path(lap_path)
    drive = Path(folder) if folder is not None else path.parent.parent
    tag = hashlib.sha1(str(drive).encode("utf-8")).hexdigest()[:10]
    return directory() / f"{drive.name}-{tag}" / f"{path.stem}{SCAN_SUFFIX}"


def read_scan(lap_path: str | Path) -> dict[str, Any] | None:
    """The lap's stored scan, or `None` when it is not this lap's or not this build's.

    A scan lives in the same container as the lap's facts, under its own kind: it is a per-lap stored
    answer like any other, and a second file per lap is the thing this release removed. The old
    `lap_003.scan.json` is still read for a drive that has not been migrated.
    """
    from core.session import read_json

    path = Path(lap_path)
    key = fingerprint(path)
    if key is None:
        return None
    number = _number_of(path)
    got = factstore.load(container_path(path), kind=factstore.SCAN, lap=number, key=key)
    if got is not None:
        stamp, payload = got
        if stamp != _stamp() or not isinstance(payload, dict):
            return None
        values = payload.get("facts")
        return values if isinstance(values, dict) else None
    try:
        payload = read_json(scan_path(path))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("v") != FACTS_VERSION:
        return None
    if (not _code_matches(payload.get("code"), FACTS_VERSION, RULE_FILES)
            or payload.get("fingerprint") != list(key)):
        return None
    values = payload.get("facts")
    return values if isinstance(values, dict) else None


def write_scan(lap_path: str | Path, number: int, values: dict[str, Any]) -> bool:
    """Keep one lap's scan. `False` when it cannot be written — never fatal, never raised."""
    path = Path(lap_path)
    key = fingerprint(path)
    if key is None:
        return False
    record = {"fingerprint": list(key), "facts": values}
    if not factstore.replace(container_path(path), factstore.SCAN, int(number), _stamp(), record):
        return False
    try:
        scan_path(path).unlink()
    except OSError:
        pass
    return True


def _trim_drives() -> None:
    """Nothing is deleted from the disk (v0.3.34). See `DRIVE_RECORDS`.

    A record deleted here is one the sweep must build again on the next start — the loop the rig
    measured as a warm-up that never converged. The name stays because `write_drive` calls it, and a
    reader should find this explanation rather than a silent absence.
    """
    return


def write(lap_path: str | Path, *, lap: int | None = None, declared_m: float | None = None) -> Facts | None:
    """Work one lap's facts out and keep them. Returns them, or None when they could not be made.

    Called **when the lap closes** (`ingest.recorder.write_laps_from_rows`) and, for every drive
    already on disk, once on the first page that asks (a missing record is not an error: it is work
    not done yet). A failure to write is never a failure to answer.
    """
    path = Path(lap_path)
    if declared_m is None:
        declared_m = declared_length(path.parent.parent)
    facts = measure(path, lap=lap, declared_m=declared_m)
    if facts is None:
        return None
    _keep(facts, path)
    return facts


def of_lap(lap_path: str | Path, *, declared_m: float | None = None, build: bool = True,
           allow_stale: bool = False) -> Facts | None:
    """One lap's facts, read or built — no folder scan, no other lap touched.

    `build=False` is a page's ask (`of_folder`'s reason): the stored answer, or nothing. A missing
    answer is the background sweep's work, never the request's.
    """
    path = Path(lap_path)
    facts = read(path, allow_stale=allow_stale)
    if facts is not None:
        return facts
    if not build:
        return None
    return write(path, declared_m=declared_m)


def _keep(facts: Facts, lap_path: Path) -> None:
    """Write one record into the store — atomically, and never fatally.

    One record of one drive, into the drive's container: the other laps' bytes are copied, not decoded
    (`laps.factstore.replace`), so a lap closing costs one write of the drive's small file. The old
    per-lap JSON record, if this drive still has one, goes: the lap must not be stored twice, and the
    container is now the copy a page reads. A store that cannot be written leaves the old record in
    place, which is why the remove is after the write and only on success.
    """
    record = facts.as_record()
    if not factstore.replace(container_path(lap_path, facts.folder), factstore.FACTS, facts.lap,
                             _stamp(), record):
        return
    try:
        facts_path(lap_path, facts.folder).unlink()
    except OSError:
        pass


def forget(*, memory_only: bool = False) -> None:
    """Drop the in-memory facts (a delete, an import, or a test) — and the records too, unless
    `memory_only`, which is what a restart does."""
    global _BYTES
    with _LOCK:
        _CACHE.forget()
        _BYTES = 0
    if memory_only:
        return
    try:
        for pattern in ("**/*.json", f"**/*{factstore.SUFFIX}"):
            for path in directory().glob(pattern):
                path.unlink()
    except OSError:
        pass


def prune(folder: str | Path) -> int:
    """Delete the records of laps that are no longer there — a deleted lap leaves no answer behind.

    The fingerprint already makes a stale record unreadable; this is the other half, so a drive the
    driver deleted does not leave a copy of its facts in the cache for ever.
    """
    live = {path.stem for path in laps_of(folder).values()}
    removed = 0
    store = facts_path(Path(folder) / "laps" / "lap_000.csv", folder).parent
    live_numbers = {int("".join(char for char in path.stem if char.isdigit()) or 0): path
                    for path in laps_of(folder).values()}
    container = factstore.container_path(store)
    for kind in (factstore.FACTS, factstore.SCAN):
        removed += factstore.keep_only(container, kind=kind, keep=live_numbers)
    # ...and the laps' **verdicts** (v0.3.34): the reader's answer for a lap that is gone is not an
    # answer, and a drive's container is one file that is rewritten at every lap, so it may not keep a
    # record for every lap the drive ever had. Record 0 is the assembly — in what order the drive's
    # remaining laps are reported — and it stays: without it there is nothing to check an order
    # against, and the drive is simply a miss that the next read fills in again.
    removed += factstore.keep_only(container, kind=factstore.VERDICT, keep=set(live_numbers) | {0})
    for path in store.glob("*.json") if store.is_dir() else []:
        if path.name.startswith("_"):
            continue          # the drive's own record: its key, not its name, decides whether it reads
        stem = path.name[:-len(".scan.json")] if path.name.endswith(SCAN_SUFFIX) else path.stem
        if stem not in live:
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
    return removed
