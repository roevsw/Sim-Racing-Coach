"""The lap the driver's own best sectors add up to — the ideal lap (G33, "the theoretical best").

The question, in the driver's words: *if I put my best 200 m of every part of this track into one
lap, what would it be?* It is the oldest question a sim racer asks, and the one the Session tab's
sector × lap colour grid already answers cell by cell — a purple cell is the quickest any lap of the
session drove that micro-sector. This module names the answer: the sum of the purple cells, one per
micro-sector, each taken from the lap that drove it fastest.

**What it is not.** It is not a lap. No lap file on disk holds those numbers, nobody drove it, and it
can never be a PB or a reference: `TheoreticalBest.as_dict()` says `"estimated": True,
"driven": False` and every sentence it prints says *estimated*. It is an estimate of what the
driver's own measurements say their best possible lap is, and nothing more.

**Where the sector times come from.** The same measurement `analysis.series.colour_grid_series`
makes for the Session tab (CONTRACT §7: one micro-sector per 200 m, timed from `t_s` at the sector
bounds, `null` where a lap does not cover the sector, and a cell clamped to the lap that stops a
metre short of the line). The work is done once per lap by `laps.facts`, from the same clock at the
same bounds, and `tests/test_k1_facts.py` pins the two against each other on a real drive: every
cell the grid measures is the cell the facts measure, to a tenth of a millisecond. A second
implementation would drift from the grid the driver reads, and then the ideal lap and the purple
cells on their screen would disagree about the same corner; a stored one would drift too if nothing
compared them, so the comparison is a test and not a hope.

**Which laps may contribute.** The same rule as the all-time best lap, imported from `laps.pb` and
not re-derived: a lap the one authority states as usable, timed, valid, whole and possible
(`laps.pb.qualifying`) — the L18 lesson. A part-lap the game called valid, a crash lap, an out-lap or
a lap the recording stood still in is never a sector of the ideal lap, whatever `session.json` says.
The same car, track and layout (`laps.pb.identity`) and the same `label/temp_band` condition key by
default (`laps.pb.condition_key`), with `conditions="any"` for the driver's opt-in — and the answer
then says `same_conditions=False`, exactly as `laps.pb.personal_best` does.

**One drive, two copies.** The rig records every drive twice (native and SimHub). `laps.pb` counts
that as one drive and keeps the **native** copy (rig G35a: the two windows do not agree to the
millisecond — the SimHub copy of the Sebring lap is 0.613 s quicker than the native copy of the same
lap — so "whichever copy is quicker" would be a fraction of a second per lap of *recording* clock,
not of driving); this module does the same, so one afternoon cannot be counted twice and a sector
cannot be timed by whichever window wrote more decimals. One consequence worth knowing, and it is
`laps.pb`'s own rule and not a new one: the SimHub window records no weather, so its laps state the
condition key `unknown` while the native copy of the same afternoon states `dry/cold`. A drive whose
copy states another key than the drive the question was asked for therefore contributes nothing under
`conditions="same"` — exactly as `laps.pb.personal_best` will not take that copy as a PB — and
`conditions="any"` is where it comes back.

**Sectors are distance intervals, not cell numbers** (rig G35d). The bounds of the answer are the
asked drive's own grid; a cell from another folder fills a slot only when that folder puts the same
sector *on the same tarmac* — its bounds within `EDGE_M` (half a metre). Two recordings of one track
that declare lengths a metre or two apart have a last sector of 89 m in one and 91 m in the other,
and comparing those two times as "the last sector" is comparing a 197 m sector with a 203 m one.
Such a cell is left out, and the sector is filled by the copies that do measure it.

**Three things keep the number honest, and they are tests, not hopes.** (1) A cell is used only when
the lap measured it: a lap that stops a metre or two short of the declared length still has its last
cell timed (the grid clamps, and `colour_grid_series` says why), but a lap that stops in the middle
of a sector did not drive that sector — its cell is short by `PARTIAL_M` metres or more and is left
out. (2) A cell must be a time a car can drive over its own stretch of tarmac: positive, and no
quicker than `MAX_SPEED_KMH`. A recording that jumps — lap 4 of the rig's 19:01 Nordschleife drive
timed its first 200 m in 0.167 s, 4 300 km/h — is not a sector, and one such cell was 2.7 s of that
page's number. (3) A cell that is quicker than **half** the next-best measurement of the same sector
is not a sector either: on the drives measured for it the best sector time is at most 1.10 times the
second best (median 1.01 over 127 sectors of the Nordschleife), so a factor of two is a measurement
fault and the next-best lap fills that sector instead — and the answer says so (`suspect`).

**A sector must be drivable as part of the lap it is added into** (G48, the driver's decision of
2026-12-03). Being the quickest 200 m is not enough: the lap that drove it must have stayed on the
road there, and it must be possible to drive out of it into the next sector's lap. The rig's Sebring
T9 is the case — the ideal took the corner's run-in from a lap that never braked, left the road 8 m
before the sector ended and rejoined 30 km/h and 23 m away, so the "best" was the missing braking.
`analysis.drivable` owns that rule (it is not re-derived here): this module builds the **quickest
chain** of sectors whose every boundary the rule accepts — a shortest path over sector × candidate,
so it is the outgoing lap's exit or the incoming lap's entry that gives way, whichever costs less —
and a refused sector is filled by the **next-best drivable lap**, so the sum rises by the difference
instead of being quietly quicker. The sectors it had to replace are named in `refused` (and the ones
nothing at all could drive, in `forced`) and in `sentence()`. `laps.pb.qualifying` is untouched: a
lap may still be a PB and hold the record while one of its sectors is not drivable.

**When it must not print a number.** A sum is only quoted when the evidence carries it
(`TheoreticalBest.trusted`): every sector measured, fewer than half of them measured on one lap only
(a "best" of a single measurement is not a best of anything), and a total no more than
`MAX_GAIN_FRAC` (20 per cent) under the best lap the driver drove — because the number is meant to be
the driver's own best sectors added up, and a sum far under a lap the driver drove is a measurement fault
rather than a lap. That threshold is a **backstop and not the fix**: it has to sit above every honest
answer (the worst on this machine is Imola's 4.3 per cent, and a drive 12 per cent slower than a
quicker one on the same track legitimately gives away 11.9 per cent), and the number the rig saw on
Sebring — 8.9 s under a 2:10.880 lap, 6.8 per cent — is inside it. What removes that number is the
per-cell guards above: the cell that produced it was 2 m of tarmac. When a sum is not trusted,
`label()` and `sentence()` say why and print **no** time; `time_s` stays readable as data.

**Cost, and why it is not a page's cost (K1, 2026-12-03 §3 C).** The lap files are read **once
per lap, ever** — by `laps.facts`, when the lap is saved — and what this module keeps is the ideal
itself: one record per car + track + layout under `<project root>/.cache/ideal/`, holding every
contributing lap's candidate cells (`_Cell`: its sector time, the drivable rule's verdict on it,
and the state at both of its bounds). A page view then does arithmetic on numbers already in hand:

* a lap nobody touched is not read — a stat, compared with the fingerprint the record kept;
* a lap that is new, rebuilt or deleted is noticed from that fingerprint, and only it is read (or
  dropped): a drive nobody touched costs nothing, and a new lap is compared only with the record;
* the chain over the candidates is the quickest drivable one, and it visits each boundary's
  predecessors in cost order, so a 200-lap drive pays tens of joins a boundary rather than
  200 × 200 of them.

Measured on this machine before and after (the `.scratch/j4` fixtures): the ideal of the 4-folder
Nordschleife pool 3.69 s → **0.02 s**; inside one cold Lines page of the 5-drive pool its share
5.01–10.07 s → **0.02 s**; on the synthetic 200-lap drive, warm 2.24 s → **0.02 s** and the Lines
page 0.57 s → **0.06 s**. The first ask that ever sees a lap pays for that lap's facts (0.3 s on a
25 km Nordschleife lap), which is the work the rig asked to move to the save: 37 laps of the four
Nordschleife drives are 5.0 s once, and never again.

A record carries a fingerprint of the files that decide it — `analysis/series.py`,
`analysis/theory.py`, `analysis/drivable.py`, `laps/pb.py` — on top of each lap's own size and
mtime, so a rebuilt analysis, a rebuilt lap or an import expires exactly what changed instead of
answering from a measurement made by other code.

The measured sector grid this module used to build for its own answer is still here — measured per
folder and stored under `<project root>/.cache/theory/` — because `core.ideal_reason` asks it for
the shape of an answer it could not give ("the sector grid of this drive could not be measured"),
and `tests/test_g45_drive_pairing.py` reads it. The ideal lap itself does not touch it: its cells
come from `laps.facts`, and the two are pinned to each other by `tests/test_k1_facts.py`.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple, Sequence

from analysis.series import SECTOR_M, _r, colour_grid_series, load
from analysis import drivable
from core import driver as core_driver
from core import memory, state
from core.session import _folder_key, list_session_folders
from laps import facts, pb as laps_pb
from laps.pb import PersonalBest, _clock

#: Bumped when the *shape* of a stored grid changes; `RULES` is what it *means*.
STORE_VERSION = 1

#: **The rule generation of a stored grid and of a stored ideal lap** (v0.3.32): bumped by hand,
#: and only when what this module computes changes. Until v0.3.31 these records carried the sha256 of
#: `RULE_FILES`' bytes, which already survived an install with unchanged bytes (v0.3.27's fix for the
#: mtime defect) — but a digest still expires every stored grid when a *comment* moves, and the release's
#: finding asks for a version: *a stored answer for a given version stays valid*.
#: `tests/test_facts_version.py` compares a checked-in grid with a fresh measurement and fails,
#: naming the value and the version, when one moved while this number did not.
RULES = 1

#: The files whose content decided a v0.3.27–v0.3.31 record — named for the migration only
#: (`_legacy_fingerprint`): a record of that shape naming exactly these files is **adopted**, not
#: thrown away, so the install that introduces versions is the first that does not cost a warm-up.
RULE_FILES = ("analysis/series.py", "analysis/theory.py", "analysis/drivable.py", "laps/pb.py")

#: A cell counts only when the lap measured all but this many metres of it. The grid clamps the last
#: sector of a lap that stops a metre or two short of the declared length (both rig drives do), so a
#: small shortfall is normal; a lap that stops in the middle of a sector is not that sector.
PARTIAL_M = 5.0

#: Two folders fill the same slot only when their sector bounds agree to this. Half a metre: finer
#: than any two recordings of one track disagree about where a boundary is, and coarser than the
#: float noise of `bounds` (a 200 m multiple is exact in every folder).
EDGE_M = 0.5

#: No car in this app's data covers 200 m quicker than this (a 500 km/h top speed is above every
#: AMS2 car's). A cell quicker than it is a recording that jumped — a distance axis teleporting, or
#: `t_s` resetting mid-lap — not a sector, and one of them was 2.7 s of the Nordschleife page.
MAX_SPEED_KMH = 500.0
MAX_SPEED_MPS = MAX_SPEED_KMH / 3.6

#: A sector whose quickest cell is quicker than the *next* best by more than this factor was not
#: driven: on the drives measured for it the best cell is at most 1.10× the second best (median
#: 1.01), so a factor of two is a fault and the next-best lap fills the sector.
OUTLIER_RATIO = 2.0

#: The most a trusted sum may be under the best lap the driver drove, as a fraction of that lap.
#: Measured, not guessed: on this machine the honest drives give away 0 per cent (one lap on its
#: own) to 4.3 per cent (Imola), and a drive 12 per cent slower than a quicker one on the same track
#: legitimately gives away 11.9 per cent (the placement fixture), so 20 per cent is the loosest a
#: net can be without refusing honest answers. It is a backstop, not the fix: the sum the rig saw on
#: Sebring (8.9 s under a 2:10.880 lap, 6.8 per cent) is *inside* any threshold that honest answers
#: allow, and what removes it is the per-cell guards above — the bad cell was 2 m long.
MAX_GAIN_FRAC = 0.20

#: How many measured grids the disk store keeps between runs — 19 kB each on the 25 km track.
STORE_ENTRIES = 64


# ------------------------------------------------------------------------------------------------
# The answer
# ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SectorBest:
    """One micro-sector of the ideal lap: its time, and the lap that drove it fastest."""

    sector: int
    from_m: float
    to_m: float
    time_s: float
    session_id: str
    lap: int
    folder: Path
    #: the folder's source (native / simhub / …) as the drive states it
    source: str = ""
    #: False when this sector came from another condition key than the drive it is offered to
    same_conditions: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {"sector": self.sector, "from_m": self.from_m, "to_m": self.to_m,
                "time_s": self.time_s, "session_id": self.session_id, "lap": self.lap,
                "source": self.source, "same_conditions": self.same_conditions}


@dataclass(frozen=True)
class TheoreticalBest:
    """The ideal lap of one drive: the best of each micro-sector, and where each one came from."""

    #: the drive the question was asked for (its car, track, layout and conditions decide the scope)
    folder: Path
    #: `"same"` or `"any"`, as the caller asked
    conditions: str
    #: the sum of `sectors`, rounded *up* to the millisecond: never faster than what it is made of
    time_s: float
    sector_m: float
    sectors: tuple[SectorBest, ...]
    #: how many micro-sectors the track has, and which of them nobody ever measured
    sectors_total: int
    missing: tuple[int, ...] = ()
    #: micro-sectors measured on **one** lap only: their "best" is a single measurement
    thin: tuple[int, ...] = ()
    #: micro-sectors whose quickest cell was left out as a measurement fault (`MAX_SPEED_KMH`, or
    #: quicker than `OUTLIER_RATIO` times the next-best lap)
    suspect: tuple[int, ...] = ()
    #: G48: sectors whose quickest measurement the drivable rule refused, with the rule's own words —
    #: the lap left the road there (or in the run-in to the next sector), or its exit could not be
    #: joined to the sector beside it. The sector was filled by the next-best drivable one.
    refused: tuple[tuple[int, str], ...] = ()
    #: G48: sectors where nothing on disk can be driven as part of this lap (every lap left the road
    #: there, or none joins the sector before it), so the quickest cell was kept and the reason is
    #: the rule's first refusal — the lap is complete and the sum is never made quicker by a refusal
    forced: tuple[tuple[int, str], ...] = ()
    #: False when this sum must not be printed as a lap time, and the one sentence saying why
    trusted: bool = True
    untrusted_because: str = ""
    #: the laps and drives a sector was measured on (a drive slower everywhere is still counted)
    laps_considered: int = 0
    drives_considered: int = 0
    #: False when a sector came from another condition key (`conditions="any"`)
    same_conditions: bool = True
    #: the driver's best real lap in the same scope — the number the ideal is measured against
    best_real_s: float | None = None
    best_real: PersonalBest | None = None

    # -- what it is made of -----------------------------------------------------------------------
    @property
    def sectors_used(self) -> int:
        return len(self.sectors)

    @property
    def sectors_missing(self) -> int:
        return len(self.missing)

    @property
    def complete(self) -> bool:
        """True when every micro-sector of the track was measured somewhere: a whole ideal lap."""
        return not self.missing

    @property
    def gain_s(self) -> float | None:
        """`best_real_s - time_s`: positive means the ideal is quicker than the best real lap.

        None when there is no real lap to compare with, or when a sector was never measured — a sum
        over part of the track is not a lap time and must not be printed as one.
        """
        if self.best_real_s is None or not self.complete or not self.trusted:
            return None
        return round(self.best_real_s - self.time_s, 3)

    # -- what a page prints -----------------------------------------------------------------------
    def label(self) -> str:
        """`Ideal 1:44.912 — estimated`: a time, and the word that says nobody drove it."""
        if not self.trusted:
            return "Ideal — not quoted"
        if self.missing:
            return (f"Ideal {_clock(self.time_s)} over {self.sectors_used} of {self.sectors_total} "
                    f"sectors — estimated")
        return f"Ideal {_clock(self.time_s)} — estimated"

    def sentence(self) -> str:
        """The driver-facing sentence: what it is, how many drives it came from, what it is worth."""
        drive_word = "drive" if self.drives_considered == 1 else "drives"
        lap_word = "lap" if self.laps_considered == 1 else "laps"
        if not self.trusted:
            # G35d: no time is printed when the sectors do not add up to something the evidence
            # carries — the page says why instead of a number that is seconds under the best lap.
            return (f"your ideal lap cannot be quoted: {self.untrusted_because}; the sector grid on "
                    f"the Session tab still shows every cell the sum was built from")
        head = (f"your ideal lap is {_clock(self.time_s)} — estimated from the best of each "
                f"{self.sector_m:g} m sector, {self.sectors_used} of {self.sectors_total}, across "
                f"{self.drives_considered} {drive_word} ({self.laps_considered} {lap_word}); it is "
                f"not a lap you drove")
        if self.missing:
            was = f"{self.sectors_missing} sector{'s were' if self.sectors_missing != 1 else ' was'}"
            return f"{head}, because {was} never measured, so this is not a whole lap"
        if self.gain_s is None or self.best_real_s is None:
            return head + self._left_out()
        move = "is" if self.gain_s >= 0 else "is given away"
        tail = (f"your best lap is {_clock(self.best_real_s)}, so {abs(self.gain_s):.3f} s "
                f"{move} there")
        if not self.same_conditions:
            tail += " (in another set of conditions)"
        return f"{head}; {tail}" + self._left_out()

    def _left_out(self) -> str:
        """`, and 2 sectors were re-measured` when a cell was a fault (G35d) — and the G48 refusals."""
        parts = []
        if self.suspect:
            count = len(self.suspect)
            word = "sector was" if count == 1 else "sectors were"
            parts.append(f"{count} {word} re-measured because the quickest cell in "
                         f"{'it' if count == 1 else 'them'} was a recording fault rather than a sector")
        if self.refused:
            # G48: the next-best drivable lap filled the sector, so the sum went up, not down
            count = len(self.refused)
            word = "sector was" if count == 1 else "sectors were"
            parts.append(f"{count} {word} taken from the next-best lap because the quickest one "
                         f"could not be driven as part of this lap ("
                         + "; ".join(f"sector {sector}: {why}" for sector, why in self.refused) + ")")
        if self.forced:
            # ... and where no lap at all could drive the sector, the quickest is kept and named
            count = len(self.forced)
            word = "sector" if count == 1 else "sectors"
            parts.append(f"no lap could drive {count} {word} as part of this lap, so "
                         f"{'it' if count == 1 else 'they'} kept the quickest measurement ("
                         + "; ".join(f"sector {sector}: {why}" for sector, why in self.forced) + ")")
        return "".join(f", and {part}" for part in parts)

    def as_dict(self) -> dict[str, Any]:
        """JSON-safe, and never a claim that a lap was driven: `estimated`, `driven: False`."""
        return {
            "time_s": self.time_s,
            "estimated": True,
            "driven": False,
            "label": self.label(),
            "sentence": self.sentence(),
            "conditions": self.conditions,
            "same_conditions": self.same_conditions,
            "sector_m": self.sector_m,
            "sectors_total": self.sectors_total,
            "sectors_used": self.sectors_used,
            "sectors_missing": self.sectors_missing,
            "missing": list(self.missing),
            "thin": list(self.thin),
            "suspect": list(self.suspect),
            "refused": [[sector, why] for sector, why in self.refused],
            "forced": list(self.forced),
            "trusted": self.trusted,
            "untrusted_because": self.untrusted_because,
            "complete": self.complete,
            "laps_considered": self.laps_considered,
            "drives_considered": self.drives_considered,
            "best_real_s": self.best_real_s,
            "gain_s": self.gain_s,
            "sectors": [sector.as_dict() for sector in self.sectors],
        }


# ------------------------------------------------------------------------------------------------
# The measured cells, once per folder
# ------------------------------------------------------------------------------------------------


@dataclass
class _Grid:
    """One folder's sector grid as the grid itself measured it: time per lap × sector, and spans."""

    folder: Path
    sector_m: float
    sectors: int
    length_m: float
    bounds: tuple[tuple[float, float], ...]
    #: lap number -> one time (or None) per sector, in `bounds` order
    times: dict[int, tuple[float | None, ...]] = field(default_factory=dict)
    #: lap number -> the distance the lap's rows cover, so a clamped cell can be recognised
    spans: dict[int, tuple[float, float]] = field(default_factory=dict)

    def usable(self, lap: int, index: int) -> float | None:
        """The sector's time, or None when nobody measured that much of it."""
        row = self.times.get(lap)
        if row is None or index >= len(row):
            return None
        value = row[index]
        if value is None:
            return None
        span = self.spans.get(lap)
        if span is not None:
            lo, hi = self.bounds[index]
            if span[0] > lo + PARTIAL_M or span[1] < hi - PARTIAL_M:
                return None                    # the lap stops inside the sector: not this sector
        return value

    def measured(self, lap: int, index: int) -> tuple[float, float] | None:
        """The stretch of tarmac this cell really timed: the slot clamped to what the lap covers.

        The grid clamps a cell to its lap (a lap that stops a metre short of the line still gets
        its last sector timed), so the cell's `from_m`/`to_m` are the *nominal* bounds and the
        distance behind the time is this interval. `_plausible` needs it: a time is plausible for
        the metres it was measured over, not for the metres the slot names.
        """
        span = self.spans.get(lap)
        if span is None or not 0 <= index < len(self.bounds):
            return None
        lo, hi = self.bounds[index]
        return (max(lo, span[0]), min(hi, span[1]))


def _measure(folder: Path) -> _Grid | None:
    """One folder's sector grid through `analysis.series` — the grid the Session tab prints."""
    try:
        grid = colour_grid_series(folder)
    except Exception:                      # one unreadable folder never costs the answer (§13 D1)
        return None
    if not grid.available:
        return None
    count = int(grid.meta.get("sectors") or 0)
    if count <= 0 or not grid.marks:
        return None
    bounds: list[tuple[float, float]] = [(0.0, 0.0)] * count
    times: dict[int, list[float | None]] = {}
    for cell in grid.marks:
        index = int(cell.get("sector") or 0) - 1
        lap = int(cell.get("lap") or 0)
        if not 0 <= index < count or lap <= 0:
            continue
        bounds[index] = (float(cell.get("from_m") or 0.0), float(cell.get("to_m") or 0.0))
        row = times.setdefault(lap, [None] * count)
        row[index] = None if cell.get("time_s") is None else float(cell["time_s"])
    try:
        session = load(folder)
    except Exception:
        return None
    spans = {number: (float(trace.s0), float(trace.s1)) for number, trace in session.traces.items()}
    return _Grid(folder=folder, sector_m=float(grid.meta.get("sector_m") or SECTOR_M),
                 sectors=count, length_m=float(grid.meta.get("track_length_m") or 0.0),
                 bounds=tuple(bounds), times={lap: tuple(row) for lap, row in times.items()},
                 spans=spans)


@dataclass
class _Corpus:
    """The folders one question was asked over, cached on their identity (as `laps.pb` does)."""

    folders: list[Path]

    def grid(self, folder: Path) -> _Grid | None:
        return _grid_of(folder)


#: The measured grids, one per folder, keyed on that folder's own identity (`core.session._folder_key`
#: — a new lap, a delete or an import changes it). Finer than the corpus key on purpose: a new lap in
#: one drive must not re-measure the 0.7 s grid of another. Bounded in **bytes** with every other
#: cache (`core.memory`): 24 grids was a guess, and a 25 km, 17-lap grid is not a few megabytes.
_GRIDS = memory.ByteCache("theory.grid")

_CACHE = memory.ByteCache("theory.corpus")
_LOCK = threading.Lock()


def _grid_key(folder: Path) -> tuple[Any, ...]:
    return (str(folder), _folder_key(folder))


#: Where the measured grids live between runs. `None` = `<project root>/.cache/theory`.
_STORE_DIRECTORY: Path | None = None
_FINGERPRINT: list[Any] | None = None


def store_directory() -> Path:
    """The folder the measured grids are kept in between runs — `<project root>/.cache/theory`.

    `core.state` decides the root, so a test run's grids, the stored ideal beside them
    (`ideal_directory`) and each lap's facts (`laps.facts`, which follows this setter) stay in that
    run's own folder: the rig's pytest run wrote 132 files into the install's `.cache/ideal` alone
    (2026-12-07, step 9).
    """
    if _STORE_DIRECTORY is not None:
        return Path(_STORE_DIRECTORY)
    return state.cache_directory("theory")


def set_store_directory(path: Path | None) -> None:
    """Point the disk store somewhere else (a test) and forget what was in it (G35g).

    The per-lap facts (`laps.facts`) follow: `<store>/../facts` is their place, so a test that points
    the measured grids at a temporary folder points every record this module reads there too — a test
    never writes into the app folder's `.cache`.
    """
    global _STORE_DIRECTORY
    _STORE_DIRECTORY = None if path is None else Path(path)
    facts.set_directory(None if path is None else Path(path).parent / "facts")
    forget()


def _fingerprint() -> int:
    """What a stored grid must say it was measured by: this build's **rule generation**.

    See `RULES`: a number that changes only when the answer changes, not the digest of four files'
    bytes (which a comment expires) and not their dates (which an install expires).
    """
    return RULES


def _legacy_fingerprint(value: Any) -> bool:
    """Is `value` a v0.3.27–v0.3.31 fingerprint (`[STORE_VERSION, [[name, size, digest], ...]]`)?

    Adopted when it names exactly `RULE_FILES` and the same shape — the migration rule
    `laps.facts._legacy_code_ok` and `core.verdicts._legacy_fingerprint` follow.
    """
    if not isinstance(value, (list, tuple)) or len(value) != 2 or value[0] != STORE_VERSION:
        return False
    sources = value[1]
    if not isinstance(sources, (list, tuple)):
        return False
    try:
        return [str(row[0]) for row in sources] == list(RULE_FILES)
    except (TypeError, IndexError, KeyError):
        return False


def _code_matches(value: Any) -> bool:
    return value == _fingerprint() or _legacy_fingerprint(value)


def _store_path(key: tuple[Any, ...]) -> Path:
    name = hashlib.sha1(json.dumps(_plain(key)).encode("utf-8")).hexdigest()[:20]
    return store_directory() / f"{name}.json"


def _plain(value: Any) -> Any:
    """A key as JSON writes it: tuples and paths become strings, nothing else changes."""
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    return value


def _grid_record(grid: _Grid) -> dict[str, Any]:
    """One grid as JSON: one float (or null) per lap × sector, and the spans it was clamped to."""
    return {"folder": str(grid.folder), "sector_m": grid.sector_m, "sectors": grid.sectors,
            "length_m": grid.length_m, "bounds": [list(bound) for bound in grid.bounds],
            "times": {str(lap): list(row) for lap, row in grid.times.items()},
            "spans": {str(lap): list(span) for lap, span in grid.spans.items()}}


def _read_stored(key: tuple[Any, ...]) -> _Grid | None:
    """The stored grid for `key`, when a record for this identity and this build is on disk."""
    try:
        record = json.loads(_store_path(key).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if record.get("v") != STORE_VERSION or not _code_matches(record.get("fingerprint")):
        return None
    if _plain(record.get("key")) != _plain(key):
        return None
    body = record.get("grid")
    if not isinstance(body, dict):
        return None
    try:
        return _Grid(folder=Path(body["folder"]), sector_m=float(body["sector_m"]),
                     sectors=int(body["sectors"]), length_m=float(body["length_m"]),
                     bounds=tuple((float(lo), float(hi)) for lo, hi in body["bounds"]),
                     times={int(lap): tuple(None if value is None else float(value)
                                            for value in row)
                            for lap, row in body["times"].items()},
                     spans={int(lap): (float(lo), float(hi)) for lap, (lo, hi) in
                            body["spans"].items()})
    except (KeyError, TypeError, ValueError):
        return None


def _write_stored(key: tuple[Any, ...], grid: _Grid) -> None:
    """Keep `grid` for the next run — never fatal: a read-only install is one slow page, not an error."""
    path = _store_path(key)
    record = {"v": STORE_VERSION, "fingerprint": _fingerprint(), "key": _plain(key),
              "grid": _grid_record(grid)}
    tmp = path.with_suffix(f".{os.getpid()}-{threading.get_ident()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tmp.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record, separators=(",", ":")))
        os.replace(tmp, path)
        _prune_store()
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass


def _prune_store() -> None:
    """Keep the store to `STORE_ENTRIES` records, dropping the least recently written first."""
    try:
        paths = sorted(store_directory().glob("*.json"), key=lambda item: item.stat().st_mtime_ns)
    except OSError:
        return
    for path in paths[:-STORE_ENTRIES]:
        try:
            path.unlink()
        except OSError:
            pass


def _grid_of(folder: Path) -> _Grid | None:
    """One folder's measured sector grid — measured once, and kept between runs on its identity.

    Three layers, cheapest first: this process (`_GRIDS`), the disk (`<project root>/.cache/theory`,
    keyed on the folder's identity exactly as `laps.pb` keys its corpus), and only then a read of the
    folder's rows. So a page that asks twice pays nothing, a page after a restart pays a 19 kB JSON
    read, and a lap, a delete or an import pays the measurement once (G35g).
    """
    key = _grid_key(folder)
    with _LOCK:
        if key in _GRIDS:
            return _GRIDS[key]
    grid = _read_stored(key)
    if grid is None:
        grid = _measure(folder)
        if grid is not None:
            _write_stored(key, grid)
    with _LOCK:
        _GRIDS[key] = grid
    return grid


def _corpus_key(folders: Sequence[Path]) -> tuple[Any, ...]:
    """The folders' identity: the rule `laps.pb` keys its corpus on, whose drive each one is included."""
    return tuple(sorted(((str(folder), _folder_key(folder), core_driver.stamp(folder) or ())
                         for folder in folders), key=lambda item: item[0]))


def _corpus(folders: Sequence[Path] | None = None) -> _Corpus:
    """The folders of one question, cached on their identity — a new lap, a delete, an import."""
    if folders is None:
        folders = list_session_folders()
    folders = list(folders)
    key = _corpus_key(folders)
    with _LOCK:
        hit = _CACHE.get(key)
        if hit is not None:
            return hit
    corpus = _Corpus(folders=folders)
    with _LOCK:
        _CACHE[key] = corpus
    return corpus


def forget(*, memory_only: bool = False) -> None:
    """Drop the cached sector grids (a delete, an import, or a test).

    `memory_only=True` is what a restart does: the answers this process measured are gone and the
    records on disk are not — the next ask reads them back (G35g's second load).
    """
    with _LOCK:
        _CACHE.clear()
        _GRIDS.clear()
        LAST_ANSWER.clear()
        LAST_SOURCES.clear()
        _KEPT_ANSWERS.forget()                # LOCAL FIX L30
        _IDENTITIES.clear()
    # G48's evidence is measured from the same lap files, so the same forget drops it
    drivable.forget()
    if memory_only:
        return
    for directory in (store_directory(), ideal_directory()):
        try:
            for path in directory.glob("*.json"):
                path.unlink()
        except OSError:
            pass


# ------------------------------------------------------------------------------------------------
# The answer itself
# ------------------------------------------------------------------------------------------------


def _ceil_ms(value: float) -> float:
    """The sum rounded *up* to the millisecond: an estimate may be conservative, never optimistic."""
    return math.ceil(round(value * 1000.0, 6)) / 1000.0


def _trusted(time_s: float, used: int, total: int, thin: Sequence[int],
             best_real_s: float | None) -> tuple[bool, str]:
    """May this sum be printed as a lap time, and when not, the one sentence that says why.

    Two things make a sum unfit to print, and both are about the *evidence* rather than the
    arithmetic:

    * **it is not a best of anything.** A micro-sector measured on one lap contributes that lap's own
      time: the sum then leans on a single measurement where it claims to be the best of several.
      When half or more of the sectors are like that — the whole track driven once, or the other
      copy the only one that measured it — the number is not an ideal lap, it is a lap.
    * **it is implausibly far under the best lap the driver drove.** The sum is their own best sectors
      added up, so it can be a little quicker than the lap the driver drove — `MAX_GAIN_FRAC` of it at most.
      The threshold is measured, not guessed: on this machine the honest drives give away 0 to 4.3
      per cent (Imola), and a drive 12 per cent slower than a quicker one on the same track gives
      away 11.9 per cent (a fixture), so 20 per cent is the loosest a net can be without refusing
      honest answers. It is a backstop: the number the rig saw on Sebring (6.8 per cent) is inside
      it, and what removes that one is the per-cell guards — its bad cell was 2 m of tarmac.
    """
    if used < total:
        return True, ""                        # the caller already prints "over N of M sectors"
    if best_real_s is not None and best_real_s > 0.0 and time_s > 0.0:
        gain = best_real_s - time_s
        if gain > MAX_GAIN_FRAC * best_real_s:
            # the sum itself is never printed: it is the number that must not be read as a lap
            return False, (f"the best of each sector is {gain:.3f} s — "
                           f"{100.0 * gain / best_real_s:.1f} per cent — under your best lap of "
                           f"{_clock(best_real_s)}, which is further under it than your own laps "
                           f"can account for")
    if thin and 2 * len(thin) >= used:
        return False, (f"{len(thin)} of {total} sectors were measured on one lap only, so their best "
                       f"is a best of nothing")
    return True, ""


def _same_slot(slot: tuple[float, float], cell: tuple[float, float]) -> bool:
    """Is this cell the sector the answer is about — the same stretch of tarmac?

    A sector is a distance interval, not a cell number (rig G35d). The answer's shape is the asked
    drive's own grid, so a cell whose own folder puts a sector boundary elsewhere is a different
    piece of track and cannot fill that place in the sum: two recordings of one track that declare
    lengths a metre or two apart have a last sector of 89 m in one and 91 m in the other, and
    comparing those times as "the last sector" mixes a 197 m sector with a 203 m one. `EDGE_M` is
    half a metre — finer than any two recordings of one track disagree about a boundary and coarser
    than the float noise of a 200 m multiple.
    """
    if slot == (0.0, 0.0):
        return True                        # the asked drive measured nothing here: any measure is one
    return abs(slot[0] - cell[0]) <= EDGE_M and abs(slot[1] - cell[1]) <= EDGE_M


def _plausible(time_s: float, span: tuple[float, float] | None) -> bool:
    """Is this a time a car can drive over that stretch of tarmac? Positive, and not too quick.

    A recording jumps — a distance axis that teleports, a `t_s` that resets — and then a cell says
    the car covered its 200 m in 0.167 s (4 300 km/h). No car in the app's data reaches
    `MAX_SPEED_KMH`, so such a cell is a measurement fault and not a sector.
    """
    if span is None or time_s <= 0.0:
        return False
    distance = span[1] - span[0]
    return distance > 0.0 and time_s * MAX_SPEED_MPS >= distance


def _best_lap_s(answer: dict[str, Any]) -> float:
    """The quickest lap of one folder that may be used, or infinity when it has none."""
    return min((float(row["time_s"]) for row in laps_pb.qualifying(answer)), default=float("inf"))


# ------------------------------------------------------------------------------------------------
# G48: the quickest chain of drivable sectors
# ------------------------------------------------------------------------------------------------


class _Cell(NamedTuple):
    """One lap's measurement of one micro-sector, with everything a join and a refusal need.

    The first six fields are the cell as the measured grid states it — and they are compared in this
    order when the candidates of a sector are ranked, exactly as the six-tuple was before the ideal
    lap became a stored record — and the rest is the drivable rule's verdict: whether the lap left
    the road in that sector or its run-in (`road_ok`, `road_why`), and where and how fast it was at
    each end (`exit`, `entry`). A `NamedTuple` and not a class so `sorted()` and `is` keep working:
    `_chain` asks whether the chosen cell *is* the quickest one.
    """

    time_s: float
    folder: str
    lap: int
    session_id: str
    source: str
    same_conditions: bool
    road_ok: bool = True
    road_why: str = ""
    exit: drivable.State | None = None
    entry: drivable.State | None = None


@dataclass
class _Choice:
    """One candidate sector with the two states a join needs — its first point and its last."""

    cell: _Cell
    entry: drivable.State | None
    exit: drivable.State | None


@dataclass
class _Layer:
    """One sector's candidates: the ones that may be driven here, quickest first.

    `quickest` is the cell that would have won before G48, and `why_quickest` the drivable rule's
    words when it cannot be driven at all (it left the road there); `quickest_choice` is its entry in
    `choices` when it can, so a chain that passes it over can say it was the join that refused it.
    """

    sector: int
    quickest: _Cell
    choices: list[_Choice] = field(default_factory=list)
    why_quickest: str = ""
    quickest_choice: _Choice | None = None


def _run_choice(run: Sequence[_Layer]) -> list[int] | None:
    """The quickest chain through one unbroken stretch of sectors, or None when no chain joins.

    A shortest path over `(sector, candidate)`, whose edges are `analysis.drivable.join`'s verdicts:
    the answer is the quickest lap that can actually be driven, not the quickest sector-by-sector
    choice patched up afterwards — demoting the sector whose *exit* is the odd one out is as allowed
    as demoting the one whose entry is, and the sum decides which is cheaper.

    The previous sector's candidates are visited in **cost order** (cheapest first, ties by their
    ranked place) and the first one that joins is the answer: the cost of a path through one of them
    is that predecessor's accumulated time plus this cell's, which is the same for every predecessor,
    so the cheapest one is the only one that can win. That is the same minimum the exhaustive walk
    found in v0.3.22 — including its tie-break, which keeps the lower ranked place — and it is what
    keeps a 200-lap drive from paying 200 × 200 joins per boundary (0.49 s, measured on the synthetic
    200-lap drive): the scan stops at the first drivable predecessor instead of testing all of them.
    """
    infinity = float("inf")
    cost: list[list[float]] = []
    back: list[list[int | None]] = []
    for position, layer in enumerate(run):
        row: list[float] = []
        rowback: list[int | None] = []
        if position == 0:
            for choice in layer.choices:
                row.append(choice.cell.time_s)
                rowback.append(None)
            cost.append(row)
            back.append(rowback)
            continue
        previous = run[position - 1].choices
        before_cost = cost[position - 1]
        order = sorted(range(len(previous)), key=lambda place: (before_cost[place], place))
        for choice in layer.choices:
            best, best_at = infinity, None
            for place in order:
                if not drivable.join(previous[place].exit, choice.entry).ok:
                    continue
                best = before_cost[place] + choice.cell.time_s
                best_at = place
                break
            row.append(best)
            rowback.append(best_at)
        cost.append(row)
        back.append(rowback)
    if not cost or min(cost[-1]) == infinity:
        return None                        # no chain joins every boundary of this stretch
    at = min(range(len(cost[-1])), key=lambda place: cost[-1][place])
    chosen = [0] * len(run)
    for position in range(len(run) - 1, -1, -1):
        chosen[position] = at
        handed = back[position][at]
        at = 0 if handed is None else handed
    return chosen


def _chain(layers: Sequence[_Layer], *, rule: bool = True) -> tuple[dict[int, _Cell],
                                                                   list[tuple[int, str]],
                                                                   list[tuple[int, str]]]:
    """Which cell fills each sector: the quickest drivable chain, and what had to give way for it.

    Returns `(picked, refused, forced)` — the cell per sector index, the sectors whose quickest cell
    was replaced by the next-best drivable one (with the rule's words), and the sectors where nothing
    on disk can be driven as part of this lap at all, so the quickest was kept and named. The sum is
    never made quicker than the sum of the quickest cells: a refusal only ever replaces a cell.

    `rule=False` is the answer **before** G48 — the one that shipped in v0.3.22 — and it exists for the
    tests that pin what the rule changed: every sector takes its quickest cell, no join is asked, and
    nothing is refused or forced. It is not a switch any page has.
    """
    picked: dict[int, _Cell] = {}
    refused: list[tuple[int, str]] = []
    forced: list[tuple[int, str]] = []
    if not rule:
        for layer in layers:
            picked[layer.sector] = layer.quickest
        return picked, refused, forced
    runs: list[list[_Layer]] = []
    current: list[_Layer] = []
    for layer in layers:
        if current and layer.sector != current[-1].sector + 1:
            runs.append(current)
            current = []
        if not layer.choices:
            # nothing here can be driven cleanly: the quickest cell is kept, the lap stays complete
            # and the sum is not made quicker by refusing — and the answer says which sector and why
            picked[layer.sector] = layer.quickest
            forced.append((layer.sector, layer.why_quickest or "no lap drove it"))
            continue
        current.append(layer)
    if current:
        runs.append(current)

    for run in runs:
        chosen = _run_choice(run)
        if chosen is None:
            # every drivable chain fails a join: take the quickest drivable cell of each sector and
            # name the joins that cannot be made, rather than dropping the sectors
            chosen = [0] * len(run)
            for position, layer in enumerate(run[1:], start=1):
                verdict = drivable.join(run[position - 1].choices[0].exit,
                                        layer.choices[0].entry)
                if not verdict.ok:
                    forced.append((layer.sector, verdict.why))
        for position, layer in enumerate(run):
            choice = layer.choices[chosen[position]]
            picked[layer.sector] = choice.cell
            if choice.cell is layer.quickest:
                continue
            why = layer.why_quickest
            if not why:
                # the quickest cell was drivable, so it is the join that refused it — either with
                # the sector before it (which the chain did not choose) or with the one after it
                before = run[position - 1].choices[chosen[position - 1]] if position else None
                target = layer.quickest_choice
                verdict = drivable.join(before.exit if before else None,
                                        target.entry if target else None)
                why = verdict.why or "its exit could not be joined to the sector after it"
            refused.append((layer.sector, why))
    return picked, refused, forced


def _one_drive(folder: Path, answer: dict[str, Any], others: Sequence[Path],
               answers: dict[str, dict[str, Any]]) -> Path:
    """The copy of `folder`'s drive this module measures: the native one, as `laps.pb` keeps it.

    The rig records one drive through two windows (native and SimHub), and the two windows do not
    agree to the millisecond: the SimHub copy of the Sebring lap is 0.613 s quicker than the native
    copy of the same lap (rig G35a). Taking "whichever copy is quicker" would therefore put a
    fraction of a second per lap of *recording* clock into the ideal lap, so `laps.pb`'s own rule is
    used here and not a new one: one drive, one copy, the **native** copy kept. A SimHub-only drive
    still answers with its own laps; a drive with neither (a bare fixture) falls back to the copy
    whose best qualifying lap is quickest, tie-broken by folder name so the answer is stable.
    """
    candidates = [folder]
    for other in others:
        other_answer = answers.get(str(other))
        if other == folder or not other_answer:
            continue
        if laps_pb._same_drive(answer, other_answer):
            candidates.append(other)
    # the decision is `laps.pb.one_copy`'s — the same helper `personal_best` and the History card
    # use, so "one drive counts once, native copy kept" is answered in one place and not here too
    kept = [path for path, _answer in laps_pb.one_copy(
        [(candidate, answers.get(str(candidate)) or {}) for candidate in candidates])]
    if not kept:
        return folder
    if len(kept) == 1:
        return kept[0]
    native = [candidate for candidate in kept
              if str((answers.get(str(candidate)) or {}).get("source") or "")
              in laps_pb.NATIVE_SOURCES and laps_pb.qualifying(answers.get(str(candidate)) or {})]
    if native:
        return min(native, key=str)
    return min(kept, key=lambda candidate: (_best_lap_s(answers.get(str(candidate)) or {}),
                                            str(candidate)))


# ------------------------------------------------------------------------------------------------
# The stored ideal lap: one record per car + track + layout, grown a lap at a time
# ------------------------------------------------------------------------------------------------

#: Bumped when the *shape* of a stored ideal changes; `_fingerprint` covers a change of the rules.
IDEAL_VERSION = 1

#: What one drive's entry in a stored ideal keeps: its length and every lap's cells, each lap carrying
#: the lap file's own fingerprint. A rebuilt, deleted or added lap is therefore noticed from
#: `os.stat` alone, and only that lap is ever worked out again.


def ideal_directory() -> Path:
    """Where the ideal-lap records live: `<project root>/.cache/ideal`, beside the measured grids.

    Following `set_store_directory` is deliberate: a test that points the grids at a temporary folder
    points these there too, and `forget()` (a delete, an import) drops both.
    """
    return store_directory().parent / "ideal"


def _ideal_path(scope: Sequence[Any]) -> Path:
    name = hashlib.sha1(json.dumps(_plain(list(scope))).encode("utf-8")).hexdigest()[:20]
    return ideal_directory() / f"{name}.json"


def _empty_ideal(scope: Sequence[Any]) -> dict[str, Any]:
    return {"v": IDEAL_VERSION, "code": _fingerprint(), "scope": _plain(list(scope)),
            "folders": {}}


def _read_ideal(scope: Sequence[Any], *, allow_stale: bool = False) -> dict[str, Any]:
    """The stored ideal for one scope, or an empty record when there is none **for this build**.

    `allow_stale=True` (a page, v0.3.32) answers with the previous rules' record too: its cells
    are the ideal as the last version measured it, which is a line a page can draw now, and
    `_sync_ideal` brings it up to date from the stored facts without measuring anything on the page.
    """
    try:
        record = json.loads(_ideal_path(scope).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty_ideal(scope)
    if not isinstance(record, dict) or record.get("v") != IDEAL_VERSION:
        return _empty_ideal(scope)
    if not _code_matches(record.get("code")) and not allow_stale:
        return _empty_ideal(scope)
    if record.get("scope") != _plain(list(scope)) or not isinstance(record.get("folders"), dict):
        return _empty_ideal(scope)
    if not isinstance(record.get("folders"), dict):
        return _empty_ideal(scope)
    return record


def _write_ideal(record: dict[str, Any]) -> None:
    """Keep a record for the next run — never fatal: a read-only install is a slow page, not an error."""
    path = _ideal_path(record.get("scope") or [])
    tmp = path.with_suffix(f".{os.getpid()}-{threading.get_ident()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tmp.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record, separators=(",", ":")))
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass


def _edges(length_m: float, sector_m: float = SECTOR_M) -> tuple[list[float], list[tuple[float, float]]]:
    """One folder's sector bounds: the exact ones a time is measured over, and the drawn ones.

    `analysis.series.colour_grid_series` measures sector `i` between `min(length, i·200)` and
    `min(length, (i+1)·200)` — exact metres — and reports those bounds rounded to a decimetre. Both
    are kept here, because `_same_slot` compares the reported ones and a time was measured over the
    exact ones, exactly as the grid does.
    """
    count = max(1, int(math.ceil(length_m / sector_m)))
    exact = [min(length_m, index * sector_m) for index in range(count + 1)]
    drawn = [(_r(exact[index], 1) or 0.0, _r(exact[index + 1], 1) or 0.0)
             for index in range(count)]
    return exact, drawn


def _lap_cells(one: Any, exact: Sequence[float], drawn: Sequence[tuple[float, float]],
               length_m: float) -> list[list[Any]]:
    """One lap's candidate cells, sector by sector, from its stored facts.

    One cell per micro-sector the lap **measured whole** — the grid's own rule: a lap that stops
    `PARTIAL_M` short of a sector did not drive it. Each cell carries the sector time the lap
    recorded and, for the G48 rule, whether it stayed on the road there and where and how fast it was
    at both bounds. Nothing is invented: a bound the recording never reached has no state, and a lap
    that does not cover 95 per cent of the track has no cells at all, exactly as the colour grid
    leaves it out.

    The time is measured over the **exact** bounds, because `analysis.series.colour_grid_series`
    measures it there and only prints the same bounds rounded to a decimetre; everything else — which
    sector a lap measured whole, the drivable rule's window, and the two states a join is judged on —
    is asked at the **drawn** bounds, because those are the numbers the grid's cells carry and the
    numbers the rule was always given. So a cell is the grid's cell, not a re-measurement of it.
    """
    cells: list[list[Any]] = []
    if one is None or one.span_m < 0.95 * length_m:
        return cells
    start, end = one.start_m, one.end_m
    for index in range(len(exact) - 1):
        lo, hi = exact[index], exact[index + 1]
        dlo, dhi = drawn[index] if index < len(drawn) else (lo, hi)
        if hi < start or lo > end:
            continue                              # this lap never reached the sector
        if start > dlo + PARTIAL_M or end < dhi - PARTIAL_M:
            continue                              # it stops inside the sector: not that sector
        clock_in, clock_out = one.time_at(max(lo, start)), one.time_at(min(hi, end))
        if clock_in is None or clock_out is None:
            continue
        value = _r(clock_out - clock_in, 4)
        if value is None:
            continue
        road = one.left_road(dlo, dhi)
        cells.append([index, value, 1 if road.ok else 0, road.why,
                      *_state_values(one.state(min(dhi, end))),
                      *_state_values(one.state(max(dlo, start)))])
    return cells


def _state_values(state: Any) -> list[Any]:
    """`[x, z, speed]` of one state, `None` for what the recording did not say."""
    if state is None:
        return [None, None, None]
    return [state.x_m, state.z_m, state.speed_kmh]


def _state(values: Sequence[Any] | None) -> drivable.State | None:
    """A stored `[x, z, speed]` as `drivable.State` — `None` where the recording said nothing."""
    if values is None or len(values) < 3:
        return None
    x, z, speed = values[0], values[1], values[2]
    if x is None and z is None and speed is None:
        return None
    return drivable.State(distance_m=0.0,
                          x_m=None if x is None else float(x),
                          z_m=None if z is None else float(z),
                          speed_kmh=None if speed is None else float(speed))


#: What the last `_sync_ideal` read, per drive it touched: `(folder, lap facts read, lap CSVs read)`.
#: A page's log and a test both use it to say what an update cost rather than guessing.
LAST_SYNC: list[tuple[str, int, int]] = []

#: The **content** identity of the last ideal this process answered for a drive, by folder path.
#: `theoretical_best` is the one ask whose answer decides what the Lines tab's ideal line is: which
#: lap drew each sector, over which metres, at what time. A caller that keeps something which is a
#: function of that answer (`core.serve`'s kept ideal chunk, G54) needs exactly this identity, and it
#: must not pay a second sync walk to get it — the digest is taken here, where every number is
#: already in hand, and read back as a dictionary lookup.
LAST_ANSWER: dict[str, str] = {}

#: **Which laps the last ideal was drawn from**, by folder and lap number. `LAST_ANSWER` says what
#: the answer was; this says what it was made of, so a caller that keeps the drawn line can key it on
#: the laps whose positions the line quotes and on nothing else (v0.3.27, the rig's first visits).
#: Nothing here reads a lap: it is `answer.sectors`, which the ask has already built.
LAST_SOURCES: dict[str, tuple[tuple[Path, int], ...]] = {}


def _identity_of(folder: Path) -> tuple[str, str, str] | None:
    """One folder's `(car, track, layout)` as `session.json` states it, or `None` when unreadable.

    **The same three keys `laps.pb.identity` compares within**, read from the same file
    `core.session.summary` reads them from — so a folder this says is *not* family is a folder
    `laps.pb` would never let answer: `theoretical_best` requires `identity(answer) == keys` of every
    contributor, and `personal_best` picks among the same keys. Nothing is derived or guessed here;
    an unreadable `session.json` answers `None` and keeps the folder (a folder we cannot judge is
    never dropped, the rule `core.session` follows for an unreadable drive).
    """
    from core.session import SESSION_JSON, read_json

    # LOCAL FIX L30 (rig 2026-12-10): kept per version of the folder (`_folder_key`: its
    # `session.json` by size and time). One Lines page read 590 `session.json` to ask this.
    stamp = (str(folder), _folder_key(Path(folder)))
    if _KEEP_ON and stamp[1] is not None and stamp in _IDENTITIES:
        return _IDENTITIES[stamp]
    try:
        payload = read_json(Path(folder) / SESSION_JSON)
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict) or not payload:
        return None
    answer = laps_pb.identity(payload)
    if stamp[1] is not None:
        if len(_IDENTITIES) >= 65536:
            _IDENTITIES.clear()
        _IDENTITIES[stamp] = answer
    return answer


def family(folder: str | Path, folders: Sequence[str | Path] | None = None) -> list[Path]:
    """`folders` narrowed to the ones that can answer `folder`'s questions — its car, track, layout.

    A page over one drive asks the pool two questions: its personal best (`laps.pb.personal_best`)
    and its ideal lap (`theoretical_best`, below). **Both are answers within one car, track and
    layout** (`laps.pb.identity`, CONTRACT §"Comparisons"), and both walk `laps.pb._corpus`, which is
    `core.session.summary` per folder — a lean read of every drive's recording. On the rig's pool
    that is 62 drives for a page that can only be decided by the ones of its own track, and it is
    where the first page after an install spends its time: measured on the rig-shaped pool at
    `.scratch/j4/rigpool` converted, the pool pass is **91.1 s of a 199.9 s page** (56.9 s of 120.4 s
    on the text copy), and `laps.pb.record_answers` builds every lap's facts inside it — 260 laps,
    the sweep's own pass 2, done a second time in the page's process.

    So the page walks its family and nothing else. The filter is conservative by construction:
    it keeps every folder whose `session.json` cannot be read, keeps the asked folder always, and
    compares exactly the three strings `laps.pb` compares. A folder it drops is a folder both
    questions would have rejected by identity anyway — so no answer changes, only the reading.

    **And the family is one driver's**: another driver's drive of the same car, track and layout
    is no more part of this ideal lap than a drive of another track — a friend's quicker sector never
    draws the owner's ideal line. The driver key is `core.driver.key`, the same one `laps.pb` keeps
    the all-time best within.

    `folders=None` is `list_session_folders()`' answer, the app's own pool.
    """
    folder = Path(folder)
    if folders is None:
        folders = list_session_folders()
    wanted = _identity_of(folder)
    wanted_driver = core_driver.key(folder)
    kept: list[Path] = []
    for other in list(folders):
        candidate = Path(other)
        if candidate == folder or wanted is None:
            kept.append(candidate)
            continue
        theirs = _identity_of(candidate)
        if (theirs is None or theirs == wanted) and core_driver.key(candidate) == wanted_driver:
            kept.append(candidate)
    return kept


def _answer_digest(answer: "TheoreticalBest") -> str:
    """One ideal lap's identity: its time, its shape, and every sector's own source and time."""
    body = [answer.time_s, answer.conditions, answer.sector_m, answer.sectors_total,
            bool(getattr(answer, "trusted", True)), bool(getattr(answer, "complete", True)),
            [[sector.sector, sector.from_m, sector.to_m, sector.time_s, str(sector.folder),
              int(sector.lap), sector.session_id, sector.source, bool(sector.same_conditions)]
             for sector in answer.sectors]]
    return hashlib.sha1(json.dumps(body, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def answer_digest(folder: str | Path) -> str | None:
    """The identity of the ideal this process last answered for `folder`, or `None` if it has not.

    Never a guess: a caller that keeps an answer built from the ideal must not keep it under a
    digest nobody measured, so a miss here means "do not keep it" — one slow page, never a wrong one.
    """
    return LAST_ANSWER.get(str(Path(folder)))


def contributors(folder: str | Path) -> list[list[Any]] | None:
    """The laps the ideal last answered for `folder` was **made of**, with what identifies each file.

    The rig records a new drive every day, and v0.3.26 keyed the drawn line (`core.serve`'s kept
    ideal chunk) on the *names of every folder in the pool*: one new folder moved the key of every
    chunk in the pool, so every drive's first visit after a new drive paid the cold 2.6 s again
    (rig 2026-12-05, step 9: *"first visits still 4-6 s"*). The pool is not what the line is made of.
    What it is made of is here: one entry per lap that drew a sector, `[drive, lap, size, mtime]` in
    `laps.facts.fingerprint`'s own identity — the same rule a kept record already uses to say its lap
    has not changed. A drive that draws no sector is not in the list and cannot move the key, which
    is the whole point; a lap that is rewritten moves it.

    `None` when this process has not answered the ideal for `folder`: a caller must then keep
    nothing, exactly as `answer_digest` says (a key nobody measured is not an identity).

    The *choice* of lap is not this function's business: `LAST_ANSWER` covers it (a faster sector in
    another drive changes the digest, and with it the key). This is the half the digest cannot see —
    a lap's positions, rewritten in place, with its sector times unchanged.
    """
    from laps import facts as lap_facts

    sources = LAST_SOURCES.get(str(Path(folder)))
    if not sources:
        return None
    out: list[list[Any]] = []
    for drive, number in sources:
        try:
            path = lap_facts.laps_of(drive).get(int(number))
            fingerprint = None if path is None else lap_facts.fingerprint(path)
        except (OSError, TypeError, ValueError):
            return None                       # a lap that cannot be identified answers no key
        if fingerprint is None:
            return None
        out.append([Path(drive).name, int(number), *fingerprint])
    return out


def _sync_ideal(record: dict[str, Any], walk: Sequence[Path]) -> dict[str, Any]:
    """Bring one stored ideal up to date with the drives of a question.

    Answers `{"changed": bool, "deferred": bool}`: `changed` when the record moved, `deferred` when a
    lap is in it that has no facts of this build yet and a **page** may not measure it (v0.3.32:
    no page request computes a lap's facts on its own path — the rig's 114.69 s History and 36.27 s
    Report). A deferred record is *not* written: it would keep a hole where a lap's cells belong, and
    the sweep (`core.warm.warm_laps`) is about to fill it. The answer a page draws meanwhile is the
    record as the previous version measured it, which is a line, not a hole.

    This is the design, and it is why the work does not grow with the pool. The record holds each lap
    file's size and modification time, so:

    * a lap nobody touched is **not read** — a `stat`, and it stays in the record as it is;
    * a lap that is new or rebuilt is read from its **facts** (a few kB) and nothing else is read;
    * a lap that is gone is dropped, and only its entry disappears.

    A folder whose declared length or longest lap changed is rebuilt, because the last sector then
    covers a different piece of track. That is the only case in which a drive is worked out whole,
    and it happens when a lap crosses the line further than any lap before it — not on a page view.
    """
    from core.session import stored_ok

    page = stored_ok()
    changed = False
    deferred = False
    folders: dict[str, Any] = record.setdefault("folders", {})
    LAST_SYNC.clear()
    for folder in walk:
        live = {number: (path, facts.fingerprint(path))
                for number, path in facts.laps_of(folder).items()}
        key = str(folder)
        if not live:
            if folders.pop(key, None) is not None:
                changed = True
            LAST_SYNC.append((key, 0, 0))
            continue
        entry = folders.get(key)
        if not isinstance(entry, dict) or not isinstance(entry.get("laps"), dict):
            entry = {"length_m": 0.0, "laps": {}}
            folders[key] = entry
            changed = True
        kept: dict[str, Any] = {}
        for number, stored in entry["laps"].items():
            number_int = int(number)
            if number_int in live and list(live[number_int][1] or (0, 0)) == list(stored.get("fpr") or ()):
                kept[number] = stored
            else:
                changed = True                 # a rebuilt or a deleted lap
        fresh: dict[str, Any] = {}
        read = 0
        for number in sorted(live):
            if str(number) in kept:
                continue
            one = facts.of_lap(live[number][0], build=not page, allow_stale=True)
            read += 1
            if one is None:
                #: a lap with no usable rows is not a lap — but on a page a lap whose facts the
                #: sweep has not measured yet is **not** "no rows": it is work deferred, and the
                #: record must not be written as if the lap had none (`deferred`).
                if page and facts.fingerprint(live[number][0]) is not None:
                    deferred = True
                # LOCAL FIX L25 (rig 2026-12-09): a lap with no facts is not in the record before
                # or after this pass, so the record did not move. Flagging it `changed` rewrote the
                # same bytes (2.7 MB for the Nordschleife) at every start. A lap that was stored
                # and is now rebuilt or gone is already flagged in the loop above.
                continue
            fresh[str(number)] = one
            kept[str(number)] = {"fpr": list(live[number][1] or (0, 0)),
                                 "span": [one.start_m, one.end_m], "cells": None}
        entry["laps"] = kept
        length = _length_of(entry, folder)
        stale = abs(float(entry.get("length_m") or 0.0) - length) > 1e-9
        if stale:
            entry["length_m"] = length
            changed = True
        exact, drawn = _edges(length) if length > 0 else ([], [])
        for number, stored in entry["laps"].items():
            if stored.get("cells") is not None and not stale:
                continue
            one = fresh.get(number)
            if one is None:
                one = facts.of_lap(live[int(number)][0], build=not page, allow_stale=True)
                read += 1
            if one is None:
                if page:
                    deferred = True
                continue
            stored["cells"] = ([] if (one is None or length <= 0)
                               else _lap_cells(one, exact, drawn, length))
            changed = True
        LAST_SYNC.append((key, read, 0))
    return {"changed": changed, "deferred": deferred}


def _length_of(entry: dict[str, Any], folder: Path) -> float:
    """The folder's length as `analysis.series.Session.length_m` states it, from the record itself.

    `session.json`'s declared length when it carries one, else the longest lap the record holds — and
    the record holds every readable lap, so this is the number the grid would measure.
    """
    declared = round(facts.declared_length(folder), 3)
    if declared > 0:
        return declared
    longest = 0.0
    for stored in (entry.get("laps") or {}).values():
        span = stored.get("span") or [0.0, 0.0]
        longest = max(longest, float(span[1]) - float(span[0]))
    return round(longest, 3)


def _ideal_for(scope: Sequence[Any], walk: Sequence[Path]) -> dict[str, Any]:
    """One scope's stored ideal, brought up to date with the drives of one question.

    A page reads the record of the previous rules when there is one (`allow_stale`), and it **writes
    nothing** when a lap of the scope has no facts yet: the sweep is measuring that lap, and a record
    written now would keep a hole (`_sync_ideal`'s `deferred`). The page draws the ideal it has.
    """
    from core.session import stored_ok

    page = stored_ok()
    with _IDEAL_LOCK:
        record = _read_ideal(scope, allow_stale=page)
        synced = _sync_ideal(record, walk)
        if synced["deferred"]:
            _DEFERRED["last"] = True          # LOCAL FIX L30: this answer is not one to keep
        if synced["changed"] and not synced["deferred"]:
            _write_ideal(record)
    return record


_IDEAL_LOCK = threading.Lock()


def _walk(book: Sequence[Path], contributors: Sequence[tuple[Path, Any]],
          folder: Path) -> list[Path]:
    """The drives one question's ideal record is brought up to date with.

    Every drive that may contribute, and the asked drive itself even when it has no lap to offer: the
    answer's sector bounds are *its* grid, so its length and its laps' spans have to be in the record
    even when every cell comes from another drive.
    """
    walk = [other for other, _qualified in contributors]
    if folder in book and folder not in walk:
        walk = [folder] + walk
    return walk


#: LOCAL FIX L30 (rig 2026-12-10) — **the ideal's answer is kept until something it was made of
#: moves.** The Report and the Lines page each asked `theoretical_best` on every visit, and each ask
#: walked the drive's whole family again (0.44 s of a 0.48 s Lines page on the rig, growing with
#: every drive). What the answer is made of: every folder of the question (`_folder_key`: its
#: `session.json` and stream), each folder's `laps` directory (a lap added, deleted or rewritten
#: moves its time), the stored ideal record of the drive's car/track/layout (the sweep rewrites it
#: when a lap gains its facts), the rule generation, and whether the ask is a page's. Any of them
#: moving is a new key; `forget()` drops them all. `SIMCOACH_KEEP_IDEAL=0` switches it off.
_KEEP_ON = os.environ.get("SIMCOACH_KEEP_IDEAL", "1").strip() != "0"
_IDENTITIES: dict[tuple[Any, ...], tuple[str, str, str]] = {}
_KEPT_ANSWERS = memory.ByteCache("theory.answers")
_NO_ANSWER = object()
_DEFERRED = {"last": False}


def _laps_stamp(folder: Path) -> int | None:
    """When this drive's `laps` directory last changed (a lap added, deleted or replaced)."""
    try:
        return (Path(folder) / "laps").stat().st_mtime_ns
    except OSError:
        return None


def _ideal_stamp(folder: Path) -> tuple[int, int] | None:
    """The stored ideal record of this drive's car/track/layout, by size and time — or `None`."""
    keys = _identity_of(folder)
    if not keys or not all(keys):
        return None
    try:
        stat = _ideal_path(keys).stat()
    except OSError:
        return None
    return (stat.st_size, stat.st_mtime_ns)


def _kept_key(folder: Path, conditions: str, book: Sequence[Path], rule: bool) -> tuple[Any, ...]:
    from core.session import stored_ok

    return (str(folder), str(conditions), bool(rule), bool(stored_ok()), _fingerprint(),
            tuple((str(other), _folder_key(Path(other)), _laps_stamp(Path(other)),
                   core_driver.stamp(other)) for other in book),
            _ideal_stamp(folder))


def theoretical_best(folder: str | Path, *, conditions: str = "same",
                     folders: Sequence[Path] | None = None,
                     rule: bool = True) -> TheoreticalBest | None:
    """`_theoretical_best`, answered from the kept answer while nothing it was made of has moved."""
    folder = Path(folder)
    if not _KEEP_ON:
        return _theoretical_best(folder, conditions=conditions, folders=folders, rule=rule)
    book = list(folders) if folders is not None else list_session_folders()
    key = _kept_key(folder, conditions, book, rule)
    with _LOCK:
        held = _KEPT_ANSWERS.get(key)
    if held is not None:
        answer, digest, sources = held
        if digest is not None:
            LAST_ANSWER[str(folder)] = digest
            LAST_SOURCES[str(folder)] = sources
        return None if answer is _NO_ANSWER else answer
    _DEFERRED["last"] = False
    answer = _theoretical_best(folder, conditions=conditions, folders=book, rule=rule)
    if _DEFERRED["last"]:
        return answer                    # a lap is waiting for the sweep: not an answer to keep
    # the work may have brought the stored record up to date: the key is taken again, after it
    key = _kept_key(folder, conditions, book, rule)
    value = ((_NO_ANSWER, None, None) if answer is None
             else (answer, LAST_ANSWER.get(str(folder)), LAST_SOURCES.get(str(folder))))
    size = 256 if answer is None else 512 + 220 * len(answer.sectors)
    with _LOCK:
        _KEPT_ANSWERS.put(key, value, size)
    return answer


def _theoretical_best(folder: str | Path, *, conditions: str = "same",
                      folders: Sequence[Path] | None = None,
                      rule: bool = True) -> TheoreticalBest | None:
    """The ideal lap of `folder`'s car, track and layout — the best micro-sectors, added up.

    `conditions="same"` (the default) builds it only from laps in the condition keys the drive itself
    was driven in; `"any"` widens the pool to every comparable lap and the answer then says
    `same_conditions=False` when a sector came from another key. Both pools are `laps.pb`'s rules
    (`identity`, `qualifying`, `condition_key`), so a lap this function may use is exactly a lap
    `laps.pb.personal_best` could have chosen.

    **Where the numbers come from.** Not from the lap files. Each lap's 200 m sector times, the
    drivable rule's verdict on each of them and the state at both bounds are worked out once, when
    the lap is first seen, from that lap's facts (`laps.facts`), and kept in one ideal-lap record per
    car + track + layout under `<project root>/.cache/ideal`. This function reads that record, adds
    the laps of a drive it has never seen, and drops the ones that are gone — by comparing each lap
    file's own fingerprint, so a drive nobody touched is not read at all. The chain over the
    candidates (`_chain`) is then arithmetic on numbers already in hand: 0.02 s on a 25 km track.

    **`rule=False` is the answer before G48** (v0.3.22): every sector takes its quickest cell and
    nothing is refused or forced. It is here for the tests that pin what the rule changed, and for
    nothing else — no page passes it.

    Returns None when there is nothing to add up: no qualifying lap in scope, no readable sector
    grid, or no sector measured in any lap.
    """
    folder = Path(folder)
    #: **A page walks its family, not the pool** (v0.3.27). Every question below is an answer within
    #: one car, track and layout (`laps.pb.identity`), so the folders of another track can only be
    #: read, never used — and reading them (`core.session.summary` per folder, and the facts
    #: `laps.pb.record_answers` builds inside it) was the largest single stage of the rig's first
    #: page after an install. `family` compares the same three strings `laps.pb` does, from the same
    #: `session.json`, and keeps everything it cannot judge, so the answer cannot move.
    book = laps_pb._corpus(family(folder, folders))
    answers: dict[str, dict[str, Any]] = {str(f): (book.answer(f) or {}) for f in book.folders}
    mine = answers.get(str(folder)) or {}
    if not mine:
        return None
    keys = laps_pb.identity(mine)
    if not all(keys):
        return None
    my_conditions = {laps_pb.condition_key(row.get("conditions"))
                     for row in laps_pb.qualifying(mine)}
    if conditions != "any" and not my_conditions:
        return None                      # no lap of this drive may be compared: nothing to build on

    # every drive that may contribute, one copy each, in a stable order — `laps.pb`'s own rule
    contributors: list[tuple[Path, dict[int, dict[str, Any]]]] = []
    for other in book.folders:
        answer = answers.get(str(other)) or {}
        if not answer or laps_pb.identity(answer) != keys:
            continue
        if _one_drive(other, answer, book.folders, answers) != other:
            continue                     # the other window of this drive stands for it
        qualified = {int(row.get("number") or 0): row for row in laps_pb.qualifying(answer)}
        if not qualified:
            continue
        contributors.append((other, qualified))
    if not contributors:
        return None

    record = _ideal_for(keys, _walk(book.folders, contributors, folder))

    shape: dict[str, Any] | None = None
    pool: list[tuple[Path, dict[int, dict[str, Any]], dict[str, Any], list[float],
                     list[tuple[float, float]]]] = []
    for other, qualified in contributors:
        entry = record["folders"].get(str(other))
        if not isinstance(entry, dict) or not entry.get("laps"):
            continue
        length = float(entry.get("length_m") or 0.0)
        if length <= 0:
            continue
        exact, drawn = _edges(length)
        if shape is None or other == folder:
            shape = entry
        pool.append((other, qualified, entry, exact, drawn))
    # the answer's shape is the **asked drive's** own grid (`analysis.series`'s bounds), even when that
    # drive has no qualifying lap to contribute — the slot bounds, the sector count and the diplayed
    # metres are its tarmac and nobody else's (rig G35d)
    own_entry = record["folders"].get(str(folder))
    if (isinstance(own_entry, dict) and own_entry.get("laps")
            and float(own_entry.get("length_m") or 0.0) > 0):
        shape = own_entry
    if shape is None:
        return None
    _exact_shape, drawn_shape = _edges(float(shape.get("length_m") or 0.0))
    total = len(drawn_shape)

    cells: dict[int, list[Any]] = {}
    suspect: set[int] = set()
    laps_seen: set[tuple[str, int]] = set()
    drives_seen: set[str] = set()
    for other, qualified, entry, exact, drawn in pool:
        answer = answers.get(str(other)) or {}
        session_id = str(answer.get("session_id") or other.name)
        source = str(answer.get("source") or "")
        for number, row in qualified.items():
            stored = (entry.get("laps") or {}).get(str(int(number)))
            if not stored:
                continue                 # this lap cannot fill a sector (unreadable, or a fragment)
            key = laps_pb.condition_key(row.get("conditions"))
            # the foundation's own rule, not a second one: `unknown` never excludes a lap
            if conditions != "any" and not laps_pb.conditions_agree(key, my_conditions):
                continue
            in_conditions = key in my_conditions
            span = stored.get("span") or [0.0, 0.0]
            measured = False
            for cell in stored.get("cells") or ():
                index = int(cell[0])
                if not 0 <= index < total or index >= len(drawn):
                    continue
                # the slot is the asked drive's sector, and only a cell over the same tarmac may
                # fill it — the half-metre rule the measured grid is compared under
                if not _same_slot(drawn_shape[index], drawn[index]):
                    continue
                value = float(cell[1])
                dlo, dhi = drawn[index]
                if not _plausible(value, (max(dlo, float(span[0])), min(dhi, float(span[1])))):
                    suspect.add(index + 1)     # a recording that jumped: not a sector
                    continue
                measured = True
                cells.setdefault(index, []).append(
                    _Cell(time_s=value, folder=str(other), lap=int(number), session_id=session_id,
                          source=source, same_conditions=in_conditions,
                          road_ok=bool(cell[2]), road_why=str(cell[3] or ""),
                          exit=_state(cell[4:7]), entry=_state(cell[7:10])))
            if measured:
                laps_seen.add((str(other), int(number)))
                drives_seen.add(str(other))
    if not cells:
        return None

    layers: list[_Layer] = []
    thin: list[int] = []
    for index in sorted(cells):
        ranked = sorted(cells[index])
        if len(ranked) == 1:
            thin.append(index + 1)                 # one measurement: a best of nothing
        dropped = False
        while len(ranked) >= 2 and ranked[0].time_s * OUTLIER_RATIO < ranked[1].time_s:
            # quicker than half the next-best lap needed for the same 200 m: a fault, not a sector
            ranked.pop(0)
            dropped = True
        if dropped:
            suspect.add(index + 1)
        if not ranked:
            continue
        layer = _Layer(sector=index + 1, quickest=ranked[0])
        for place, candidate in enumerate(ranked):
            if rule and not candidate.road_ok:
                if place == 0:
                    layer.why_quickest = candidate.road_why
                continue
            choice = _Choice(cell=candidate, entry=candidate.entry, exit=candidate.exit)
            layer.choices.append(choice)
            if place == 0:
                layer.quickest_choice = choice
        layers.append(layer)

    picked, refused, forced = _chain(layers, rule=rule)
    best: dict[int, SectorBest] = {}
    for sector in sorted(picked):
        cell = picked[sector]
        best[sector - 1] = SectorBest(
            sector=sector, from_m=drawn_shape[sector - 1][0], to_m=drawn_shape[sector - 1][1],
            time_s=cell.time_s, session_id=cell.session_id, lap=cell.lap,
            folder=Path(cell.folder), source=cell.source, same_conditions=cell.same_conditions)
    if not best:
        return None

    sectors = tuple(best[index] for index in sorted(best))
    missing = tuple(index + 1 for index in range(total) if index not in best)
    time_s = _ceil_ms(sum(sector.time_s for sector in sectors))
    best_real = laps_pb.personal_best(folder, conditions=conditions, folders=book.folders)
    best_real_s = None if best_real is None else best_real.time_s
    trusted, because = _trusted(time_s, len(sectors), total, thin, best_real_s)
    answer = TheoreticalBest(
        folder=folder, conditions=conditions, time_s=time_s,
        sector_m=SECTOR_M, sectors=sectors, sectors_total=total, missing=missing,
        thin=tuple(thin), suspect=tuple(suspect), trusted=trusted, untrusted_because=because,
        refused=tuple(refused), forced=tuple(forced),
        laps_considered=len(laps_seen), drives_considered=len(drives_seen),
        same_conditions=all(sector.same_conditions for sector in sectors),
        best_real_s=best_real_s, best_real=best_real)
    # G54: the answer's own identity, taken where the numbers are, so a caller that keeps what this
    # answer decides does not have to walk the pool again to learn whether it changed
    LAST_ANSWER[str(folder)] = _answer_digest(answer)
    # ... and what it was made of (v0.3.27): the laps whose positions the drawn line quotes, at most
    # one per sector, so the kept line is keyed on its own ingredients instead of on the pool.
    LAST_SOURCES[str(folder)] = tuple(sorted({(Path(sector.folder), int(sector.lap))
                                              for sector in sectors}))
    return answer
