"""Why each lap is invalid, read **from a finished folder** — no re-recording, no write.

The driver's problem (rig E3), in their words: a lap's reason exists only after the session closes,
a folder written before the classifier existed has none at all, and while recording a lap shows
only `invalid`. This module is the missing half of `laps/classify.py`: that one answers the
question when the rows are in hand and the session is the recorder's; this one answers it from
what is on disk, for a folder the app is *reading* —

    session.json      the laps the recorder wrote: number, time, type, valid, conditions
    raw.csv.gz        the unlatched stream, the only place the `lap_valid` flip and the lap
                      counter are visible (§16 N5 latches the verdict into a lap file)
    laps/lap_NNN.csv  42+ columns for one lap, with its own verdict on every row and `t_s`
                      rebased to that lap (Appendix B, R1)

Three rules shape the read, and each of them is a measured failure of the 16:03 crash drive:

1. **The stream may be shorter than the session.** That folder declares 13 laps and its
   `raw.csv.gz` stops 847 rows into lap 8 (t 3 942.7 s of a 6 000 s drive). A reader that requires
   `len(split_laps(raw)) == len(session.json["laps"])` throws away the seven laps it *can* explain;
   `ingest/recorder.py:_apply_lap_reasons` did exactly that, which is why the folder on disk has no
   reason on any lap. So every lap is read from the best source that has it, and the reader says
   which source it used.
1b. **The stream can also be *longer* than the session — by one lap per restart (F3).** Since the
   splitter cuts at a session restart, a folder recorded before that cut declares fewer laps than
   its own stream holds: the 11:34 drive's `session.json` has 4 laps, its `raw.csv.gz` has 5
   segments (2.638 s of a dead session, then the 493.226 s warm-up out-lap). A reader that compares
   the two counts throws the stream away and labels the folder from the stale lap files, which is
   what this module did until F3. So the stream's segmentation is the lap list; a declared lap that
   the segmentation splits is reported as the segments it is made of, and `recorded` remembers which
   recorded lap each reported lap came from, so a reason still lands on the lap the driver saw.
2. **A restart can land on a lap boundary.** On the 16:03 drive the reset row (10,841:
   t 254.711 → 260.777 s, d 12 383.274 → 297.601 m, 0 → 0.2 km/h) is the *first row of lap 2*,
   so `find_restart` inside lap 1's rows sees nothing and `laps.split.CrossingRule` cuts there as
   if it were a start/finish crossing — correct as a boundary, silent as an event. The restart is
   therefore searched over the whole stream (`classify.find_restarts`) and handed to the lap it
   ends as `ends_in_restart`.
3. **The reason is additive and never erases.** A lap file cannot show where the game invalidated
   it and a stream can be missing; a read verdict therefore *fills in* a reason and never deletes
   one `session.json` already carries.

Nothing here writes, and nothing raises: a folder that cannot be read is returned with the laps it
has and a note saying what was missing (§13 D1/D2 — an unknown is named, never guessed).
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from core import memory
from core.csvio import parse_value, read_csv, read_raw
from core.session import LAPS_DIR, RAW_CSV, SESSION_JSON, read_json
from laps.columns import is_record, lap_file_of, load
from laps.classify import (DEFAULT, LapClassification, Thresholds, classify_lap,
                           is_restart_boundary)
from laps.split import split_laps

__all__ = [
    "FolderVerdicts",
    "LEAN_COLUMNS",
    "all_rows",
    "all_rows_columns",
    "classify_folder",
    "stored_verdicts",
    "lap_rows",
    "lap_labels",
    "reasons_for",
]

#: A lap's rows came from here. Named in the report, so a number the reader produced from a lap
#: file is never presented as if it had the unlatch
RAW = "raw.csv.gz"
LAP_FILE = "lap file"
SESSION_ONLY = "session.json"

#: How far a raw segment's own duration may sit from the duration the recorder recorded for that
#: lap before the reader stops trusting the segment. Measured spread on a clean folder: <0.001 s;
#: 1 s is far below one sample of a mis-split lap and far above the rounding in session.json.
TIME_TOLERANCE_S = 5.0
#: ...and the same as a fraction, for the 1 769 s lap 12 of the crash drive.
TIME_TOLERANCE_FRACTION = 0.10

#: The channels a lap's **type, validity and reason** are decided from, and nothing else: the clock,
#: the distance, the speed (a pit lane is a speed, a restart is a stationary car), the game's
#: verdict, the lap counter, the two frozen-state flags `laps.split.CrossingRule` reads, and the
#: evidence `laps.classify.infer_crash` weighs — inertia, terrain and damage. `lean=True` reads
#: exactly these, because `core.session.summary()` has to answer "which type, validity and reason
#: does the analysis say?" for every lap of every session in History, and parsing 70 columns of
#: 145 000 rows per page render is not a price a page may charge.
#:
#: **Every channel the answer *decides* on is here** (G16a, rig check 2026-11-30 §1). It was not
#: always so: the lean read carried speed alone and could not ask whether a standstill inside the
#: pit-lane window was the pit box or a barrier, so it typed every one of them a pit lane. On the
#: 1901 drive's lap 2 that accident produced the *right* type (`out` — the car began in the pit box,
#: 297.601 m at 0.74 km/h) for the wrong reason, while the Report, reading the terrain and the
#: inertia, took the 24 s standstill at 737 m for a barrier and printed `timed`. Both are now
#: decided by the place rule in `laps.classify.pit_lane_start`, which reads the pit lane where the
#: box actually is, and by the same inference in both reads. A read that carries fewer columns may
#: cost less, but it may not *answer* differently: the columns below are the whole of what
#: `classify_lap` looks at, so the lean read and the full one are one rule.
#:
#: Measured on the development recordings: the lean read of the 44 MB damaged 16:03 drive is
#: 2.0 s against 3.6 s for the full one, the 11:34 drive 0.5 s against 1.3 s, the native Imola drive
#: 0.3 s against 1.1 s. The four extra channel groups cost nothing measurable (7 columns 2.05 s,
#: 20 columns 2.01 s on the 16:03 stream: the parse is dominated by splitting the lines, not by the
#: columns), which is why the answer can be the same for both reads at this price.
LEAN_COLUMNS: tuple[str, ...] = ("t_s", "lap_dist_m", "speed_kmh", "lap_valid", "lap",
                                 "paused_frames", "game_state",
                                 # `infer_crash`'s evidence: hard deceleration, an impact or a spin,
                                 # a damage step, and wheels off the road (which argues against a
                                 # impact). Without these a pit box and a barrier look alike.
                                 "long_g", "lat_g", "yaw_rate_dps",
                                 "terrain_fl", "terrain_fr", "terrain_rl", "terrain_rr",
                                 "aero_damage", "engine_damage",
                                 "suspension_damage_fl", "suspension_damage_fr",
                                 "suspension_damage_rl", "suspension_damage_rr")

#: One cached folder is enough: the page renders one session and a finished folder never changes.
#: Both caches are bounded in **bytes** (2026-12-04): the lean one holds one answer per folder on
#: disk, so its old bound of 256 folders was a number that grows with the driver's pool — an endurance
#: season is not 256 folders, and a page's working set must not grow with the number of drives.
#:
#: L12 (rig, 2026-11-30): the lean reads History and the run page make for *every* folder on disk get
#: their own cache. Sharing the 8-folder `_CACHE` meant a rig with 17 sessions emptied it on every page
#: load (and a Report's full read emptied it too), so `/` and `/history` re-read all 661 MB each time:
#: 37 s per load. A verdict holds no rows, so keeping one per folder costs next to nothing.
_CACHE = memory.ByteCache("laps.read.folder")
_LEAN_CACHE = memory.ByteCache("laps.read.lean")


@dataclass
class FolderVerdicts:
    """What `classify_folder` could establish, and where each lap's rows came from.

    `verdicts` are the **segments** the folder holds, numbered 1..N in driving order (F3: a restart
    cuts a lap, so a folder recorded before that cut reports more laps than its `session.json`
    declares). `recorded` maps each reported number back to the lap number `session.json` used, which
    is the number the driver and the lap files know: `reasons()` and `labels()` are keyed by *that*
    number, so a reason still lands on the lap it belongs to when the segmentation renumbers the
    session.
    """

    folder: str
    track_length_m: float
    verdicts: list[LapClassification] = field(default_factory=list)
    source: dict[int, str] = field(default_factory=dict)
    recorded: dict[int, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    #: `{recorded lap number: metres its own rows cover}` — the first `lap_dist_m` to the last, over
    #: the rows the lap was read from, never below 0. It is how `classify.stated_lap` decides that a
    #: lap whose rows are a fragment is not a flying lap, and how `core.session.summary()` reports a
    #: lap's coverage without anybody parsing the channels again.
    spans: dict[int, float] = field(default_factory=dict)
    #: `{recorded lap number: the rows the lap's answer was read from}` — **only when the read was
    #: asked to keep them** (`classify_folder(..., keep_rows=True)`), and only for the laps the
    #: **stream** holds. It exists for one caller, `ingest.convert`: a drive's lap file can hold fewer
    #: rows than the stream held for that lap (the rig's 15:12 lap 1: 3,225 rows against 166,778), and
    #: a conversion that wrote the thinner file into the record would change what the pages print.
    #: The rows are the reader's own, so a record written from them answers what the stream answered.
    rows: dict[int, list[dict]] = field(default_factory=dict)
    #: how far a timed lap runs where the finish is not the start, as `session.json` says it; 0.0 on
    #: every other drive. Kept beside the verdicts so it outlives a deleted link.
    lap_length_m: float = 0.0

    @property
    def finish_m(self) -> float:
        """Where a timed lap ends on a layout whose finish is not its start, metres; 0.0 elsewhere.

        `session.json`'s own number, or — for a drive recorded before it had one — where the first link
        of this read begins.
        """
        if self.lap_length_m > 0:
            return self.lap_length_m
        for verdict in self.verdicts:
            if verdict.type == "link":
                return float(((verdict.evidence or {}).get("link") or {}).get("finish_m") or 0.0)
        return 0.0

    @property
    def observed_length_m(self) -> float:
        """The lap length this read measured: `session.json`'s, else the furthest lap's own span.

        The same fallback `analysis.timeloss.complete_laps` uses, and for the same reason: both real
        Nordschleife drives carry `track_length_m: 0.0`, and the only length a recording carries is
        the one its own crossings measured (§6). A read with no rows at all stays `0.0`.
        """
        if self.finish_m > 0:
            return self.finish_m
        if self.track_length_m and self.track_length_m > 0:
            return float(self.track_length_m)
        return max(self.spans.values(), default=0.0)

    def by_number(self) -> dict[int, LapClassification]:
        return {verdict.number: verdict for verdict in self.verdicts}

    def recorded_number(self, number: int) -> int:
        """The lap number `session.json` gave this reported lap (its own number when they agree)."""
        return self.recorded.get(number, number)

    def reasons(self) -> dict[int, str]:
        """Only the laps that have a reason — the shape `session.json` and the page want.

        Keyed by the **recorded** lap number: the page and `analysis/report.py` still count the laps
        the recorder wrote, and a segment the cut created belongs to the recorded lap it came out of
        (`restart` says the session died inside it) or to none at all (the warm-up out-lap).
        """
        out: dict[int, str] = {}
        for verdict in self.verdicts:
            if verdict.reason is None:
                continue
            recorded = self.recorded_number(verdict.number)
            out.setdefault(recorded, verdict.reason)
        return out

    def labels(self) -> dict[int, str]:
        """`invalid – crashed, restarted` and friends: the driver-facing sentence per lap."""
        out: dict[int, str] = {}
        for verdict in self.verdicts:
            if verdict.reason is None or verdict.label is None:
                continue
            out.setdefault(self.recorded_number(verdict.number), verdict.label)
        return out

    def types(self) -> dict[int, str]:
        """`{lap number: "out" | "timed" | "in"}` — the classifier's answer, per recorded lap (C2).

        A folder written before the pit lane was classified says `timed` for the lap that entered
        the pit and the lap that left it (Monza/16:03: recorded laps 5 and 6, and 8 with its 3 940 s
        stop). The reader knows better, and the page needs that answer: a pit lap is never a flying
        lap. Keyed by the **recorded** number, like `reasons()`, and the first segment of a recorded
        lap wins — a restart that cut a lap in two does not retype the part after it.
        """
        out: dict[int, str] = {}
        for verdict in self.verdicts:
            out.setdefault(self.recorded_number(verdict.number), verdict.type)
        return out

    def validity(self) -> dict[int, bool]:
        """`{lap number: valid}` — downwards only ever: `False` here is a lap nothing may compare.

        Same key and same rule as `types()`. `session.json` is written by whichever build recorded
        the drive; a verdict computed now can take a claim away (a lap the recording stood still
        inside is not a lap time, G4) but must never grant one the recording did not make, so the
        caller ANDs this with what the file says.
        """
        out: dict[int, bool] = {}
        for verdict in self.verdicts:
            out.setdefault(self.recorded_number(verdict.number), verdict.valid)
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "folder": self.folder,
            "track_length_m": self.track_length_m,
            "laps": [verdict.to_dict() for verdict in self.verdicts],
            "source": {str(number): origin for number, origin in self.source.items()},
            "recorded": {str(number): original for number, original in self.recorded.items()},
            "spans": {str(number): round(span, 3) for number, span in self.spans.items()},
            "notes": list(self.notes),
        }


def classify_folder(root: str | Path, *, thresholds: Thresholds = DEFAULT,
                    use_cache: bool = True, lean: bool = False,
                    keep_rows: bool = False) -> FolderVerdicts:
    """Classify every lap of a finished folder from `session.json`, `raw.csv.gz` and `laps/`.

    Never writes and never raises: a folder missing its stream is classified from its lap files,
    a folder missing a lap file from the stream, and a folder with neither comes back with the
    recorded `valid`/`type` and a note. The result is cached on the folder's identity — the paths
    and the sizes and mtimes of `session.json` and `raw.csv.gz` — because the session page asks on
    every render and a finished folder never changes.

    `lean=True` is the **same answer at a lower price**, not a weaker one (G16a): it reads exactly the
    channels `classify_lap` decides on (`LEAN_COLUMNS`), runs the same classifier and the same crash
    inference, and so states the same type, validity and reason as `lean=False`. Only the parse is
    cheaper (2.0 s against 3.6 s for the 44 MB damaged 16:03 stream) and the cache is its own (L12).
    It is what `core.session.summary()` asks, because History has to answer for every lap of every
    session. It used to answer a *different* question — speed alone, no crash inference — and the rig
    measured the result: eight laps in five sessions typed `out` on History and `timed`/`in` on the
    Report (rig check 2026-11-30 §1). A read that carries fewer columns may cost less; it may not
    disagree.
    """
    root = Path(root)
    key = _cache_key(root)
    if key is not None:
        key = (*key, bool(lean))
    cache = _LEAN_CACHE if lean else _CACHE   # L12
    # `keep_rows` is for `ingest.convert` only: it holds the rows themselves, which are the one thing
    # a page's cache must never keep (a 25 km lap is 20 000 rows of 70 columns). A read that wants
    # them is never answered from the cache, and never put in it.
    if use_cache and not keep_rows and key is not None and key in cache:
        return cache[key]
    # **The answer may already exist** (v0.3.33, A2): every lap's verdict is stored in the drive's own
    # container when a read has worked it out once (`laps.facts.write_verdicts`), so the second read —
    # in a new process, after the sweep, on the rig after an install — is a file read and no row is
    # parsed at all. `keep_rows` is never served from it: `ingest.convert` asks for the rows.
    if not keep_rows:
        stored = _stored_folder(root, lean=lean)
        if stored is not None:
            if use_cache and key is not None:
                cache[key] = stored
            return stored
    # the call shape a wrapper of `_classify_folder` has always seen is kept when the rows are not
    # wanted: a test (or a caller) that patches the private read must not have to learn a new keyword
    verdicts = (_classify_folder(root, thresholds, lean=lean, keep_rows=True) if keep_rows
                else _classify_folder(root, thresholds, lean=lean))
    if use_cache and not keep_rows and key is not None:
        cache[key] = verdicts                # charged, and the least recently used entry gives way
    if not keep_rows:
        _store_folder(root, verdicts, lean=lean)   # where the next process will find it
    return verdicts


def stored_verdicts(folder: str | Path) -> FolderVerdicts | None:
    """A drive's verdicts **as stored**, or `None` when nothing stored answers for this drive.

    The read a page makes before it asks for anything else (`core.session._reader_claims`): the answer
    was made when a read of this drive first worked it out — the sweep, or the one page that had
    nothing else — and it is kept in the drive's own container beside its facts
    (`laps.facts.write_verdicts`). A page that gets an answer here reads no row at all: not
    `raw.csv.gz`, not a lap file, not one cell.
    """
    return _stored_folder(Path(folder), lean=True)


def _stored_folder(root: Path, *, lean: bool) -> FolderVerdicts | None:
    """A drive's verdicts as stored, or `None` when something about them is not this drive's.

    **Only the lean read has a stored answer** (v0.3.34): `_store_folder` writes the read that
    History and `/api/sessions` make, and a full read — the Report's — has its own records elsewhere
    (`laps.facts`). Answering a full read from a lean record would hand it a lap's evidence list
    without the five channels the full read carries, and storing one would expire the lean answer
    every time a Report was opened; `_store_folder`'s docstring has that measurement.

    The rules, all of them stated in one place because a wrong answer here is a page that prints a
    lap's verdict for a lap that has changed:

    * the **assembly** record (lap `0`) must name this drive and carry this `session.json`'s own
      `(size, mtime_ns)` — a lap added, deleted or renumbered rewrites `session.json`, and that
      record is then not this folder's;
    * **every** reported lap it names must have its own record, and that record's
      `(size, mtime_ns)` must be the lap file's **now** — a lap rebuilt, imported or deleted is not
      answered for by a record of its previous bytes (`laps.facts.fingerprint`'s rule);
    * every record's stamp must be this build's verdict rule generation
      (`laps.facts.verdict_stamp`).

    Anything less is a miss, and `classify_folder` builds the answer exactly as it always did. An
    empty `session.json` (no laps) is a miss too: there is nothing to serve and nothing to save.
    """
    if not lean:                          # the store is History's answer; a Report read is not it
        return None
    try:
        from laps import facts
        from laps.classify import LapClassification
        from core.session import _folder_key_on_disk, read_json, SESSION_JSON

        payload = read_json(root / SESSION_JSON)
        entries = [lap for lap in (payload.get("laps") or []) if isinstance(lap, dict)]
        if not entries:
            return None
        identity = _folder_key_on_disk(root)
        if identity is None:
            return None
        stored = facts.read_verdicts(root)
        assembly = stored.get(0)
        if not isinstance(assembly, dict) or assembly.get("fingerprint") != [identity[1],
                                                                            identity[2]]:
            return None
        #: **the read that answered is part of the answer**: a lean read carries 15 of the channels and
        #: a full one carries 20, so their evidence lists differ even where their verdicts agree
        #: (`unavailable_evidence`). One store serves the read that wrote it, and the Report keeps
        #: getting the full read's answer by asking for the full read.
        if bool(assembly.get("lean")) != bool(lean):
            return None
        order = assembly.get("order")
        if not isinstance(order, list) or not order:
            return None
        result = FolderVerdicts(folder=root.name,
                                track_length_m=float(assembly.get("track_length_m") or 0.0),
                                lap_length_m=_float(payload.get("lap_length_m")) or 0.0)
        result.notes = [str(note) for note in (assembly.get("notes") or [])]
        for row in order:
            try:
                position, recorded, origin = int(row[0]), int(row[1]), str(row[2])
            except (TypeError, ValueError, IndexError):
                return None
            record = stored.get(recorded)
            if not isinstance(record, dict):
                return None
            if record.get("fingerprint") != _lap_key(root, recorded):
                return None
            result.source[position] = origin
            result.recorded[position] = recorded
            span = record.get("span")
            if isinstance(span, (int, float)):
                result.spans[recorded] = max(result.spans.get(recorded, 0.0), float(span))
            # a restart cuts one recorded lap into up to three reported ones, so the record holds a
            # list and the assembly says which of them this position is
            segments = record.get("segments")
            if not isinstance(segments, list):
                return None
            wanted = [segment for segment in segments
                      if isinstance(segment, dict) and isinstance(segment.get("verdict"), dict)
                      and int((segment["verdict"] or {}).get("number", -1)) == position]
            if len(wanted) != 1:
                return None
            for segment in wanted:
                fields = segment["verdict"]
                try:
                    verdict = LapClassification(
                        number=int(fields["number"]), type=str(fields["type"]),
                        valid=bool(fields["valid"]), reason=fields.get("reason"),
                        confidence=fields.get("confidence"),
                        evidence=fields.get("evidence") or {},
                        unsupported=list(fields.get("unsupported") or ()),
                        readable=bool(fields.get("readable", True)))
                except (KeyError, TypeError, ValueError):
                    return None
                if verdict.number != position:
                    return None
                result.verdicts.append(verdict)
        if len(result.verdicts) != len(order):
            return None
        return result
    except Exception:                        # a store is an acceleration, never the only way
        return None


def _lap_key(root: Path, recorded: int) -> list[int]:
    """What a lap record's own key must be: its lap file's `(size, mtime_ns)`, or `(0, 0)` for none.

    A drive can carry a lap with no lap file at all — the stream held it and the file was never
    written (the old SimHub folders) — and such a lap's record is keyed `(0, 0)`: the answer came from
    the stream, and a lap file appearing later is a different source and therefore a miss.
    """
    from laps import facts as facts_module

    try:
        got = facts_module.fingerprint(Path(root) / LAPS_DIR / f"lap_{int(recorded):03d}.csv")
    except (OSError, ValueError):
        got = None
    return [0, 0] if got is None else [int(got[0]), int(got[1])]


def _store_folder(root: Path, result: FolderVerdicts, *, lean: bool) -> None:
    """Keep the answer a read just worked out, in the drive's container — once per drive, not per page.

    `session.json`'s own identity is the assembly's key, and each lap's is its lap file's
    (`laps.facts.write_verdicts`). A folder the reader answered from `session.json` alone — no rows on
    disk — is **not** stored: its answer is a claim, not a verdict, and `lap_source` says so on the
    page; storing it would let a page claim a verdict nobody measured.

    **Only the lean read is stored, and that is a measurement, not a preference** (v0.3.34). The
    two reads carry a different number of channels, so their evidence lists differ, and the assembly
    says which one answered (`_stored_folder` refuses the other). If a **full** read also stored, then
    every Report visit would replace the answered drive's lean records with its own — and the next
    History would find that drive unanswered. Measured on the 37-drive pool (`report_shuffle.py`):
    one Report visit took the drive's assembly from `lean: True` to `lean: False`,
    `stored_verdicts(drive)` went from an answer to `None`, and History's row for that drive fell back
    to `session.json`'s claims + `updating` until the sweep read it again — a page-shaped defect
    traded for a few hundred milliseconds of one drive's Report. So the store is **History's** answer:
    `/history` and `/api/sessions` walk every folder, which is the cost the specification is about, and the
    Report keeps the one-drive read it always had (`laps.facts` is where its records live).
    """
    if not lean:
        return
    try:
        from laps import facts
        from core.session import _folder_key_on_disk, SESSION_JSON

        identity = _folder_key_on_disk(root)
        if identity is None or not result.verdicts:
            return
        read_from_files = any(origin != SESSION_ONLY for origin in result.source.values())
        if not read_from_files:
            return
        laps: dict[int, dict[str, Any]] = {}
        for verdict in result.verdicts:
            recorded = result.recorded.get(verdict.number, verdict.number)
            record = laps.get(recorded)
            if record is None:
                record = {"lap": recorded, "fingerprint": None, "span": None, "segments": []}
                laps[recorded] = record
            record["segments"].append({"verdict": verdict.to_dict(),
                                       "source": result.source.get(verdict.number, LAP_FILE)})
        for recorded, record in laps.items():
            record["fingerprint"] = _lap_key(root, recorded)
            record["span"] = result.spans.get(recorded)
        facts.write_verdicts(root, {
            "fingerprint": [identity[1], identity[2]],
            "folder": root.name,
            "track_length_m": result.track_length_m,
            "lean": bool(lean),
            "notes": list(result.notes),
            "order": [[verdict.number, result.recorded.get(verdict.number, verdict.number),
                       result.source.get(verdict.number, LAP_FILE)] for verdict in result.verdicts],
        }, laps)
    except Exception:                        # never fatal: the answer is already in hand
        return


def all_rows(root: str | Path) -> list[dict]:
    """Every row a **stream-less** drive holds, in lap order, on one clock, with a `lap` column.

    A record is one lap (`laps/lap_NNN.colz`), and its `t_s` starts at 0 again in every lap (§2). This
    is the shape a reader that was written for `raw.csv.gz` expects — one list of rows, one clock, the
    game's lap number on each row — so a drive recorded by this build gets the same analysis as one
    recorded before it, instead of an empty list where the stream used to be.

    It lived in `ingest/check.py` first (`record_rows`), where it made `check.bat` work on a new drive;
    the Report's section detector needed the same thing (a converted drive's corner table lost its
    section column — the conversion's own page proof, 2026-12-05), and two copies of "all the rows of a
    drive" is how the two answers start to differ. `check.record_rows` now asks this one.
    """
    from laps import columns as lap_columns

    out: list[dict] = []
    clock = 0.0
    for path in lap_columns.lap_files(Path(root)):
        try:
            store = lap_columns.load(path)
        except (lap_columns.StoreError, OSError, EOFError):
            continue
        number = int("".join(char for char in path.stem if char.isdigit()) or 0)
        rows = store.dict_rows()
        base = None
        for row in rows:
            if base is None and row.get("t_s") is not None:
                base = float(row["t_s"])
            if row.get("t_s") is not None:
                row["t_s"] = float(row["t_s"]) - (base or 0.0) + clock
            row["lap"] = number
            out.append(row)
        if rows and rows[-1].get("t_s") is not None:
            clock = float(rows[-1]["t_s"]) + 0.001
    return out


# ----------------------------------------------------------------------------------------------
# LOCAL FIX L47 (rig 2026-12-10): a stream-less drive's rows **as columns**
# ----------------------------------------------------------------------------------------------
# `all_rows` hands a reader the drive as one list of row dicts — 75 keys a row, a million and a half
# dict entries a lap — and the Report's section detector then takes thirteen numbers back out of each
# of them (`analysis.corners._floats`). Measured on one 20-lap drive's cold report: about 7 s to build
# the dicts and about 7 s to read them back, of a 44 s report. `ColumnRows` is the same rows with no
# dict built: `rows[i].get(name)` reads one cell from the lap record's own column, a slice is another
# `ColumnRows`, and `rows.column(name)` is the whole channel as one float array for a reader that
# wants the numbers. Every value is the one `all_rows` puts in the dict: the cell as
# `laps.columns.Store.values` gives it, `t_s` moved onto the drive's one clock by the same two float
# operations, and `lap` the lap file's own number.
_ABSENT = object()


class _ColumnRow:
    """One row of a `ColumnRows`: read like a dict, never built as one."""

    __slots__ = ("_drive", "_index")

    def __init__(self, drive: "_ColumnDrive", index: int) -> None:
        self._drive = drive
        self._index = index

    def get(self, name: str, default: Any = None) -> Any:
        value = self._drive.cells(name)[self._index]
        return default if value is _ABSENT else value

    def __getitem__(self, name: str) -> Any:
        value = self._drive.cells(name)[self._index]
        if value is _ABSENT:
            raise KeyError(name)
        return value

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and self._drive.cells(name)[self._index] is not _ABSENT

    def keys(self) -> list[str]:
        return [name for name in self._drive.names if name in self]

    def items(self) -> list[tuple[str, Any]]:
        return [(name, self[name]) for name in self.keys()]

    def __iter__(self):
        return iter(self.keys())


class _ColumnDrive:
    """Every lap record of one drive, its columns inflated only when a reader asks for one."""

    def __init__(self, laps: list[tuple[Path, int, int]], clocks: list[tuple[float | None, float]],
                 names: list[str]) -> None:
        self.laps = laps                    # (path, lap number, rows)
        self.clocks = clocks                # (the lap's first t_s, the drive clock at its start)
        self.names = names
        self.rows = sum(count for _path, _number, count in laps)
        self._cells: dict[str, list] = {}
        self._floats: dict[str, Any] = {}

    def cells(self, name: str) -> list:
        """One column as the dict rows would hold it, `_ABSENT` where a lap has no such column."""
        held = self._cells.get(name)
        if held is not None:
            return held
        from laps import columns as lap_columns

        out: list = []
        for (path, number, count), (base, clock) in zip(self.laps, self.clocks):
            if name == "lap":
                out.extend([number] * count)
                continue
            store = lap_columns.load(path, (name,))
            if not store.has(name):
                out.extend([_ABSENT] * count)
                continue
            values = store.values(name)
            if name == "t_s":
                values = [None if value is None else float(value) - (base or 0.0) + clock
                          for value in values]
            out.extend(values)
        self._cells[name] = out
        return out

    def floats(self, name: str) -> Any:
        """One column as floats, NaN where the cell is empty or the lap has no such column."""
        held = self._floats.get(name)
        if held is not None:
            return held
        import numpy as np

        from laps import columns as lap_columns

        # the same numbers `cells` holds, taken from the record's arrays without a loop: an int cell
        # as the float it is, an empty cell NaN, `t_s` moved by the same two operations in the same
        # order (`(t - base) + clock`, which numpy does exactly as Python does), `lap` its number
        parts: list[Any] = []
        for (path, number, count), (base, clock) in zip(self.laps, self.clocks):
            if name == "lap":
                parts.append(np.full(count, float(number)))
                continue
            store = lap_columns.load(path, (name,))
            if not store.has(name):
                parts.append(np.full(count, np.nan))
                continue
            array = store.float_array(name)
            if name == "t_s":
                array = array - (base or 0.0) + clock
            parts.append(array)
        out = np.concatenate(parts) if parts else np.empty(0, dtype=float)
        self._floats[name] = out
        return out


class ColumnRows:
    """A run of a drive's rows, read like `list[dict]` — see the note above. Rows `start..stop`."""

    __slots__ = ("_drive", "_start", "_stop")

    def __init__(self, drive: _ColumnDrive, start: int = 0, stop: int | None = None) -> None:
        self._drive = drive
        self._start = start
        self._stop = drive.rows if stop is None else stop

    def __len__(self) -> int:
        return max(0, self._stop - self._start)

    def __getitem__(self, index: Any) -> Any:
        if isinstance(index, slice):
            start, stop, step = index.indices(len(self))
            if step != 1:
                return [self[position] for position in range(start, stop, step)]
            return ColumnRows(self._drive, self._start + start, self._start + max(start, stop))
        position = int(index)
        if position < 0:
            position += len(self)
        if not 0 <= position < len(self):
            raise IndexError(index)
        return _ColumnRow(self._drive, self._start + position)

    def __iter__(self):
        drive = self._drive
        return (_ColumnRow(drive, position) for position in range(self._start, self._stop))

    def column(self, name: str) -> Any:
        """This run's `name` as a float array (NaN where empty) — what `float(row.get(name))` gives."""
        return self._drive.floats(name)[self._start:self._stop].copy()

    def cells(self, name: str) -> list:
        """`[row.get(name) for row in self]` without making a row: one list, `None` where a lap has
        no such column (LOCAL FIX L48)."""
        part = self._drive.cells(name)[self._start:self._stop]
        if any(value is _ABSENT for value in part):
            return [None if value is _ABSENT else value for value in part]
        return part


def all_rows_columns(root: str | Path) -> "ColumnRows | None":
    """`all_rows(root)` without the dicts — or `None` when a lap of the drive is not a record.

    The same laps in the same order on the same clock: a lap `all_rows` skips (its record cannot be
    read) is skipped here, each lap's `t_s` starts where the one before ended plus a millisecond, and
    a lap whose last row has no `t_s` leaves the clock where it was. A drive with a text lap has no
    arrays for that lap, so the answer is `None` and the caller reads `all_rows` as before.
    """
    from laps import columns as lap_columns

    laps: list[tuple[Path, int, int]] = []
    clocks: list[tuple[float | None, float]] = []
    names: list[str] = []
    clock = 0.0
    for path in lap_columns.lap_files(Path(root)):
        if not lap_columns.is_record(path):
            return None
        try:
            store = lap_columns.load(path, ("t_s",))
        except (lap_columns.StoreError, OSError, EOFError):
            continue
        number = int("".join(char for char in path.stem if char.isdigit()) or 0)
        count = int(store.rows)
        times = store.values("t_s") if store.has("t_s") else []
        base = next((float(value) for value in times if value is not None), None)
        laps.append((path, number, count))
        clocks.append((base, clock))
        for name in store.column_list():
            if name not in names:
                names.append(name)
        if count and times and times[-1] is not None:
            clock = (float(times[-1]) - (base or 0.0) + clock) + 0.001
    if "lap" not in names:
        names.append("lap")
    return ColumnRows(_ColumnDrive(laps, clocks, names))


def lap_rows(root: str | Path, *, thresholds: Thresholds = DEFAULT) -> dict[int, list[dict]]:
    """`{recorded lap number: the rows the stream held for it}` — the reader's own rows (G55).

    One caller: `ingest.convert`. An old drive's lap file can hold **fewer** rows than its stream did
    for the same lap (rig 2026-12-04: the 15:12 drive's lap 1 printed "166,778 rows in the file" from
    its stream and 3,225 from its lap file; 16:04's lap 14, 924 against 247), and the stream's rows are
    the ones every page's answer was built from. A conversion that wrote the thinner lap file into the
    record would change what the driver reads — which is exactly what the rig measured on 45 of 59
    drives. Writing the record from **these** rows instead makes the record answer what the stream
    answered, so the pages cannot move.

    A lap the stream does not cover is absent from the answer: the caller keeps that lap's own file.
    The cache is bypassed, because the rows are the one thing a page's cache must not hold.
    """
    return classify_folder(root, thresholds=thresholds, use_cache=False, keep_rows=True).rows


def reasons_for(root: str | Path, *, thresholds: Thresholds = DEFAULT) -> dict[int, str]:
    """`{lap number: reason}` for a folder — a lap with nothing wrong is simply absent."""
    return classify_folder(root, thresholds=thresholds).reasons()


def lap_labels(root: str | Path, *, thresholds: Thresholds = DEFAULT) -> dict[int, str]:
    """`{lap number: "invalid – crashed, restarted"}` for a folder."""
    return classify_folder(root, thresholds=thresholds).labels()


# ----------------------------------------------------------------------------------------------
# The read
# ----------------------------------------------------------------------------------------------


def _classify_folder(root: Path, thresholds: Thresholds, *, lean: bool = False,
                     keep_rows: bool = False) -> FolderVerdicts:
    result = FolderVerdicts(folder=root.name, track_length_m=0.0)
    entries = _lap_entries(root, result)
    if not entries:
        return result
    length = result.track_length_m

    rows, channels = _read_stream(root, result, lean=lean)
    segments = _stream_segments(rows, entries, length, thresholds, result, channels)
    covered = {segment.recorded for segment in segments if segment.recorded is not None}
    by_recorded = _file_laps(root, entries, result, lean=lean, skip=covered)
    unread = []
    for position, entry in enumerate(entries):
        number = _int(entry.get("number")) or (position + 1)
        if number in covered:
            continue
        if number in by_recorded:
            lap_rows, lap_channels = by_recorded[number]
            segments.append(_Segment(number=0, rows=lap_rows, recorded=number,
                                     source=LAP_FILE, columns=lap_channels))
        else:
            unread.append((number, entry))

    # the reported laps are the segments in driving order: the stream first (it is the only source
    # that holds the unlatched `lap_valid`), then the lap files for what the stream does not cover.
    # A folder with no stream at all keeps its recorded order, which is what `_file_laps` returns.
    n_raw = sum(1 for segment in segments if segment.source == RAW)
    n_file = sum(1 for segment in segments if segment.source == LAP_FILE)
    previous_reason: str | None = None
    for position, segment in enumerate(segments, start=1):
        segment.number = position
        result.source[position] = segment.source
        # the six channels one verdict is decided on, as columns when the reader has them (A2):
        # `_Columns.from_columns` is the same answer `_Columns(rows)` gave, without one `_num` and one
        # `_raw` call per cell — the rig's cold History spent 178.8 million of each
        columns = _segment_columns(segment)
        if segment.recorded is not None:
            result.recorded[position] = segment.recorded
            span = _rows_span(columns)
            if span is not None:
                result.spans[segment.recorded] = max(result.spans.get(segment.recorded, 0.0), span)
            if keep_rows and segment.source == RAW:
                # a restart cuts one lap into up to three segments (`MAX_SEGMENTS_PER_LAP`); the lap
                # file holds them as one lap, so they are kept together here in driving order — split
                # apart below, because a dead-session fragment is not driving
                result.rows.setdefault(segment.recorded, []).extend(segment.rows)
        # `after_restart`: the session restarted *between* the previous lap and this one — the pair
        # of rows either side of the boundary, exactly as the recorder sees them live.
        # `ends_in_restart`: this lap stops where the session restarted (the restart row is the
        # first row of the next lap, so no search inside this lap's own rows can see it).
        after_restart = False
        if position > 1 and segment.source == RAW:
            previous = segments[position - 2]
            if previous.source == RAW and previous.rows and segment.rows:
                after_restart = is_restart_boundary(previous.rows[-1], segment.rows[0])
        verdict = classify_lap(
            columns,
            number=position,
            track_length_m=length,
            lap_length_m=result.lap_length_m,
            is_first=(position == 1),
            is_final=(position == len(segments) and not unread),
            after_restart=after_restart,
            previous_reason=previous_reason,
            ends_in_restart=segment.ends_in_restart,
            # G16a: the inference is part of the answer every page prints — it decides whether a
            # standstill in the pit-lane window is a box (`out`/`in`) or a barrier (`timed`, and it
            # is why the 1901 drive's lap 2 is not an out-lap). So it runs for **both** reads: the
            # lean one carries the channels for it (`LEAN_COLUMNS`), and a read that skipped it
            # would answer a different question than the Report does.
            crash_inference=True,
            thresholds=thresholds,
        )
        result.verdicts.append(verdict)
        previous_reason = verdict.reason

    for number, entry in unread:
        result.notes.append(f"lap {number}: no rows on disk, so only the recorded verdict is "
                            f"reported and no reason is claimed for it")
        # the reported number continues the sequence: `recorded` is what maps it back, and a lap-file
        # segment that already took position 1..k must not be renumbered by a lap with no rows at all
        # (the old SimHub folder: five lap files, nine laps without one)
        position = len(result.verdicts) + 1
        result.source[position] = SESSION_ONLY
        result.recorded[position] = number
        result.verdicts.append(_from_session(entry, position))

    _summarise(result, len(entries), n_raw, n_file)
    return result


def _segment_columns(segment: _Segment) -> Any:
    """One segment's six channels as the classifier's `_Columns` — from columns when it has them.

    `_Columns.from_columns` is not a second rule: every list it builds is what `_Columns(rows)` would
    have read out of the same cell (`_Num` on the same parse), and a channel the reader did not carry
    is `None` at every row either way. What it does not do is convert 20 000 cells per channel in
    Python when the reader already converted them (`laps.read._lean_stream`, `laps.read._lean_lap`).
    """
    from laps.classify import _Columns

    if segment.columns is None:
        return _Columns(segment.rows)      # built once, and asked by `_rows_span` and the verdict
    return _Columns.from_columns(segment.columns, rows=segment.rows,
                                 complete=isinstance(segment.columns, _CompleteChannels))


def _rows_span(columns: Any) -> float | None:
    """The distance a lap's own rows cover: the longest stretch of them that one run of driving is.

    A lap's rows are one continuous run — first `lap_dist_m` to last — and that is the answer for every
    lap of every drive except the one the game restarted inside. There the recorder re-reports the
    distance at the pit box, so a record that holds the whole lap has its distance jump back: the 11:34
    drive's lap 1 runs 872 m, restarts, then drives 298 m to 25 390 m. Reading first-to-last across that
    jump would say the rows cover 24 518 m when the lap covers 25 092 m, and History printed a different
    coverage for a lap nobody drove differently (found by `ingest.convert`'s page proof, 2026-12-05).

    So the rows are cut where `laps.classify.is_restart_boundary` says a restart is, and the span is the
    **longest** run's — which is exactly the answer the stream gave: the stream is split at restarts
    into one segment per run, and the recorded lap's span was the largest of its segments'. A lap whose
    rows are a fragment (the 16:03 drive's lap 8: 3 km of driving, then 297 m) is 3 km of driving, not
    the 12 km between its lowest and highest distance.

    `columns` is a `laps.classify._Columns` (or the rows it can be built from): the cut is
    `laps.classify.restart_boundaries`, which asks `is_restart_boundary`'s own rule on the columns at
    the rows a time gap allows and nowhere else — the row-by-row call it replaces converted six cells
    per pair to answer `no` (2.4 million pairs on the rig's 37 drives, 27 s under the profiler).
    """
    from laps.classify import _Columns, restart_boundaries

    table = columns if isinstance(columns, _Columns) else _Columns(columns)
    cuts = set(restart_boundaries(table))
    best = 0.0
    low: float | None = None
    high: float | None = None
    seen = False
    for index in range(len(table)):
        if index in cuts:
            low = high = None
        value = table.dist[index]
        if value is None:
            continue
        seen = True
        low = value if low is None else min(low, value)
        high = value if high is None else max(high, value)
        if high - low > best:
            best = high - low
    return best if seen else None


@dataclass
class _Segment:
    """One lap of the read: rows, the recorded lap they came from, and where they were read from.

    `columns` is the same lap **as channels** when the reader has them — a stream is parsed into its
    columns as it is parsed, and a lap file's store already holds them — so the classifier is handed
    the numbers rather than reading each cell out of a row again (`laps.classify._Columns.from_columns`,
    this release's A2). `rows` stays for the callers that need rows: the split, a restart at a lap
    boundary, and `ingest.convert`'s own read. A lap read from its file in the lean read has no rows at
    all — nothing on this path asks it for one.
    """

    number: int                     # the reported lap number, 1..N in driving order
    rows: list[dict]
    recorded: int | None            # the lap number `session.json` used for these rows
    source: str
    ends_in_restart: bool = False
    columns: dict[str, list] | None = None


#: How many stream segments one declared lap may be made of. A restart cuts a lap in two; three is
#: two restarts in one lap, which the rig has never produced, and a bound keeps a stream that does
#: not line up from swallowing the whole session.
MAX_SEGMENTS_PER_LAP = 3


def _lap_entries(root: Path, result: FolderVerdicts) -> list[dict]:
    try:
        payload = read_json(root / SESSION_JSON)
    except (OSError, ValueError) as exc:
        result.notes.append(f"{SESSION_JSON} could not be read ({type(exc).__name__}: {exc}): "
                            f"there are no laps to explain")
        return []
    result.track_length_m = _float(payload.get("track_length_m")) or 0.0
    result.lap_length_m = _float(payload.get("lap_length_m")) or 0.0
    laps = payload.get("laps")
    if not isinstance(laps, list) or not laps:
        result.notes.append(f"{SESSION_JSON} names no laps")
        return []
    return [entry for entry in laps if isinstance(entry, dict)]


def _read_stream(root: Path, result: FolderVerdicts, *, lean: bool = False
                 ) -> tuple[list[dict], dict[str, list] | None]:
    """The stream's rows, and — in the lean read — the same rows **as channels**.

    Two shapes of one read: `_stream_segments` needs rows (the split walks them), and the classifier
    needs the channels. Parsing the text twice would be the cost this release is removing, so the lean
    parse fills both at once.
    """
    path = root / RAW_CSV
    if not path.is_file():
        result.notes.append(f"{RAW_CSV} is not in this folder: every lap is read from its own "
                            f"lap file, where §16 N5 has already latched the verdict")
        return [], None
    try:
        if lean:
            return _lean_stream(path)
        # strict=False: a stream a killed recorder never closed still has every row it flushed,
        # and `read_raw` drops the torn last line (that is what `ingest/recover` exists for)
        # cache=True: the report's own page reads the same stream (see core.csvio._RAW_CACHE)
        return read_raw(path, strict=False, cache=True)[1], None
    except (OSError, EOFError, ValueError) as exc:
        result.notes.append(f"{RAW_CSV} could not be read ({type(exc).__name__}: {exc})")
        return [], None


def _lean_stream_rows(path: Path, columns: Sequence[str] = LEAN_COLUMNS) -> list[dict]:
    """`raw.csv.gz` as row dicts carrying only `columns` — the cheap read `lean=True` uses.

    The member walk is `core.csvio.read_raw_stream`'s, and it has to be: the 16:03 drive's stream is
    damaged (a NUL run and a headerless deflate fragment after the last complete member), and a
    reader that simply gunzipped the file would either raise or silently stop at the damage. So every
    complete gzip member is decoded, a member that never reached its trailer still yields its rows, a
    torn last line is dropped, and anything after the last complete member is left alone — the same
    rows `read_raw(path, strict=False)` returns, one parse of seven channels instead of seventy.
    `test_the_lean_read_agrees_with_the_full_one` pins the agreement on the real recordings, damaged
    stream included.
    """
    return _lean_stream(path, columns)[0]


def _lean_stream(path: Path, columns: Sequence[str] = LEAN_COLUMNS
                 ) -> tuple[list[dict], dict[str, list]]:
    """`(rows, channels)` from one stream — one parse of each cell, in both shapes at once.

    The channels are the numbers `parse_value` reads, **as floats**: the classifier's own `_num`
    turns an int into a float before it decides anything (`laps.classify._Columns.column`), so a
    column here is that same float and not the int `parse_value` returns for an integer channel —
    the value a page prints may not depend on which reader answered it (§13 D1).
    """
    import zlib

    data = Path(path).read_bytes()
    if not data:
        return [], {}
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
    text = b"".join(chunks)
    if not text:
        return [], {}
    lines = text.decode("utf-8-sig", "replace").splitlines()
    if not text.endswith(b"\n") and lines:
        lines = lines[:-1]                            # a torn last line is not a row (§5)
    if not lines:
        return [], {}
    header = next(csv.reader([lines[0]]))
    wanted = [(name, header.index(name)) for name in columns if name in header]
    if not wanted:
        return [], {}
    readers = [(name, index, _float_reader(name)) for name, index in wanted]
    names = [name for name, _index, _read in readers]
    rows: list[dict] = []
    channels: dict[str, list] = {name: [] for name in names}
    append_row = rows.append
    pushes = [channels[name].append for name in names]
    for line in lines[1:]:
        if not line:
            continue
        parts = line.split(",") if '"' not in line else next(csv.reader([line]))
        width = len(parts)
        # one parse of one cell, into both shapes: the row dict `_stream_segments` walks and the
        # channel list the classifier reads
        values = [read(parts[index]) if index < width else None
                  for _name, index, read in readers]
        for push, value in zip(pushes, values):
            push(value)
        append_row(dict(zip(names, values)))
    return rows, channels


def _float_reader(column: str):
    """`core.csvio.parser_for` as a **float**, which is what the classifier's `_num` would make of it.

    One column decided once, not `parse_value`'s `_is_integer_column` per cell: measured on the rig's
    37 drives, 82 million of those lookups were 3.4 s of a cold History under the profiler.
    """
    from core.csvio import _is_integer_column

    if _is_integer_column(column):
        def read_integer(text: str | None) -> float | None:
            if not text:
                return None
            try:
                return float(int(float(text)))
            except ValueError:
                return None
        return read_integer

    def read_number(text: str | None) -> float | None:
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            return None
    return read_number



def _stream_segments(rows: Sequence[dict], entries: Sequence[dict], length: float,
                     thresholds: Thresholds, result: FolderVerdicts,
                     channels: dict[str, list] | None = None) -> list[_Segment]:
    """The laps `raw.csv.gz` itself holds, grouped onto the recorded laps they came from (F3).

    The stream is split by `laps.split.split_laps`, which cuts at a start/finish crossing *and* at a
    session restart. A lap recorded before that cut exists as one recorded lap in `session.json` and
    as two segments in the stream (2.638 s + 493.226 s on the 11:34 drive), so the two cannot be
    matched one-to-one by counting. They are matched by **duration**: walking the recorded laps in
    order, a recorded lap is the fewest consecutive segments whose elapsed span, or whose
    pause-corrected sum, agrees with the duration the recorder stored for it.

    Two things this buys, both measured:

    * a restart that cuts a recorded lap is reported as the laps it really is, instead of being
      glued back together (11:34: 5 laps, not 4);
    * a stream that stops inside a lap still hands over cleanly: the recorded lap it stops in, and
      every lap after it, are read from their lap files (16:03: 9 stream segments for 7 recorded
      laps, then laps 8..13 from the files).

    A stream that does not line up at all is a note, never a guess: the first recorded lap no group
    of segments can explain ends the stream's part of the read, and the reason is printed.
    """
    if not rows:
        return []
    try:
        boundaries = split_laps(rows, length)
    except Exception as exc:              # a stream too broken to split is a note, not a crash
        result.notes.append(f"{RAW_CSV} could not be split into laps "
                            f"({type(exc).__name__}: {exc})")
        return []
    if not boundaries:
        return []

    segments: list[_Segment] = []
    index = 0
    for position, entry in enumerate(entries):
        recorded = _int(entry.get("number")) or (position + 1)
        stored = _float(entry.get("time_s"))
        if index >= len(boundaries):
            if position == 0:
                result.notes.append(f"{RAW_CSV} holds no lap: every lap is read from its file")
            break
        count, explained = _explaining_group(rows, boundaries, index, stored)
        if not explained:
            # the stream stops lining up here. Do not consume the segment: the recorded lap it
            # starts in belongs to the lap files, and so does everything after it.
            boundary = boundaries[index]
            if boundary.end_idx >= len(rows) - 1:
                result.notes.append(
                    f"{RAW_CSV} stops {boundary.time_s:.3f} s into lap {recorded} of "
                    f"{stored:.3f} s: that lap is read from its lap file")
            else:
                result.notes.append(
                    f"{RAW_CSV} lap {recorded} measures {boundary.time_s:.3f} s against the "
                    f"recorded {stored:.3f} s: the stream does not line up with this session from "
                    f"here on, and the lap files are used instead")
            break
        for boundary in boundaries[index:index + count]:
            segment_rows = list(rows[boundary.start_idx:boundary.end_idx + 1])
            ends_in_restart = False
            if segment_rows:
                following = boundary.end_idx + 1
                if following < len(rows):
                    ends_in_restart = is_restart_boundary(segment_rows[-1], rows[following])
            segments.append(_Segment(number=0, rows=segment_rows, recorded=recorded,
                                     source=RAW, ends_in_restart=ends_in_restart,
                                     columns=None if channels is None else
                                     _slice_channels(channels, boundary.start_idx,
                                                    boundary.end_idx + 1)))
        index += count
    if len(segments) > len(entries):
        result.notes.insert(0, _renumber_note(segments))
    return segments


def _slice_channels(channels: dict[str, list], start: int, end: int) -> dict[str, list]:
    """One stretch of a stream's channels — a list slice per channel, which is a C copy.

    The classifier is handed the channels of the lap, not the whole drive's: a lap of 20 000 rows
    costs 20 000 pointer copies per channel, against a `_num` call and a `_raw` call per cell to take
    the same numbers out of the row dicts again.
    """
    return {name: values[start:end] for name, values in channels.items()}


def _renumber_note(segments: Sequence[_Segment]) -> str:
    """What the cut did to this folder's lap numbers, in the driver's terms."""
    splits: list[str] = []
    recorded_laps = {segment.recorded for segment in segments if segment.recorded is not None}
    for recorded in sorted(recorded_laps):
        group = [segment for segment in segments if segment.recorded == recorded]
        if len(group) < 2:
            continue
        parts = []
        for segment in group:
            first = _float(segment.rows[0].get("t_s")) if segment.rows else None
            last = _float(segment.rows[-1].get("t_s")) if segment.rows else None
            duration = (last - first) if first is not None and last is not None else 0.0
            parts.append(f"{duration:.3f} s")
        splits.append(f"recorded lap {recorded} is {' + '.join(parts)}")
    return (f"{RAW_CSV} is cut at every session restart (F3), so this folder reads as "
            f"{len(segments)} laps where session.json records {len(recorded_laps)}"
            + (f": {'; '.join(splits)}" if splits else "")
            + "; the part after a restart is the warm-up out-lap that follows it")


def _explaining_group(rows: Sequence[dict], boundaries: Sequence[Any], index: int,
                      stored: float | None) -> tuple[int, bool]:
    """How many of the stream's segments (`k`) account for one recorded lap of `stored` seconds.

    Returns `(k, explained)`. `k` is the group whose duration is *closest* to the stored one, and
    `explained` says whether it is close enough. Closest, not first-acceptable: the 16:03 drive's
    recorded lap 7 (687.135 s) is 204.906 s of lap plus the 482.229 s warm-up that followed the
    restart, while its recorded lap 8 (511.489 s) is *not* 482.229 s — that is a 29 s difference
    inside a tolerance wide enough to accept it (10 % of 511 s), and accepting it would silently
    shift every later lap by one. The group with the smallest error is the one the recording
    supports, and a group that is not close at all stops the stream's part of the read.

    `None` means the recorder stored no time; the stream's own segment is then all the evidence
    there is.
    """
    if stored is None:
        return 1, True
    best_k, best_error = 1, None
    for k in range(1, min(MAX_SEGMENTS_PER_LAP, len(boundaries) - index) + 1):
        group = boundaries[index:index + k]
        span = _group_span(rows, group)
        total = sum(boundary.time_s for boundary in group)
        error = min(abs(value - stored) for value in (span, total) if value is not None)
        if best_error is None or error < best_error - 1e-9:
            best_k, best_error = k, error
    tolerance = max(TIME_TOLERANCE_S, TIME_TOLERANCE_FRACTION * abs(stored))
    return best_k, best_error is not None and best_error <= tolerance


def _group_span(rows: Sequence[dict], group: Sequence[Any]) -> float | None:
    first = _float(rows[group[0].start_idx].get("t_s"))
    last = _float(rows[group[-1].end_idx].get("t_s"))
    if first is None or last is None:
        return None
    return last - first


def _file_laps(root: Path, entries: Sequence[dict],
               result: FolderVerdicts, *, lean: bool = False,
               skip: frozenset[int] | set[int] = frozenset()
               ) -> dict[int, tuple[list[dict], dict[str, list] | None]]:
    """`{lap number: (rows, channels)}` from `laps/lap_NNN.csv`, for laps the stream does not cover.

    `lean=True` keeps only `LEAN_COLUMNS` — the channels a lap's type and validity come from —
    because that is what History needs and what a page may pay for. In the lean read the answer is
    `([], channels)` whenever a store already holds the channels: nothing on this path asks a lap
    file for its row dicts, so building them would be 19 million dict entries for nothing.

    `skip` are the laps `raw.csv.gz` already holds. Their lap files are still checked for existence
    (a missing file is still said out loud) but **not parsed**: on a drive whose stream covers every
    lap — the normal case, and the 28-lap Monza one — every lap file was read into row dicts and then
    never looked at, which is 112 515 rows of dicts alive beside the stream's own 112 488. The parsed
    stream is the same rows from the same recorder, and `classify_lap` is handed them under the same
    numbers; `test_the_skipped_lap_files_change_nothing` pins the agreement on the real recordings.
    """
    directory = root / LAPS_DIR
    if not directory.is_dir():
        return {}
    out: dict[int, tuple[list[dict], dict[str, list] | None]] = {}
    missing: list[int] = []
    for entry in entries:
        number = _int(entry.get("number"))
        if not number:
            continue
        path = lap_file_of(directory / f"lap_{number:03d}.csv")
        if not path.is_file():
            missing.append(number)
            continue
        if number in skip:
            continue
        try:
            # LOCAL FIX L43: the full read hands the classifier a lap record's channels too.
            # LOCAL FIX L46: and when it has them (every channel, from the record's arrays) the
            # row dicts are not built at all — nothing on this path asks a lap file for a row.
            if lean:
                out[number] = _lean_lap(path)
            else:
                channels = _record_channels(path)
                out[number] = ([], channels) if channels is not None else (read_csv(path)[1], None)
        except (OSError, ValueError) as exc:
            result.notes.append(f"{path.name} could not be read "
                                f"({type(exc).__name__}: {exc})")
            missing.append(number)
    if missing:
        result.notes.append(f"no readable lap file for lap(s) {missing[0]}"
                            + (f"..{missing[-1]}" if len(missing) > 1 else "")
                            + ": those laps are reported, not explained")
    return out


def _record_channels(path: Path) -> dict[str, list] | None:
    """The classifier's own channels of one lap **record**, read from its arrays — or `None`.

    LOCAL FIX L43 (rig 2026-12-10). The full read gave the classifier a lap's row dicts only, and
    `laps.classify._Columns(rows)` then read each of 22 channels out of every row again, one cell at
    a time: 13.0 s of a 43.6 s report of one 20-lap drive, 11 million calls. A lap record already
    holds each channel as an array, and `_store_values` is the number `_num` makes of the same cell
    (what the lean read has used since v0.3.33) — so the channels are handed over and the rows are
    not walked. Every channel `_Columns` has is asked for: its named ones, the four wheels' terrain
    and the damage channels; one the record does not carry is `None` at every row either way.

    `None` for a text lap: it has no arrays of its own here, and its rows are read as before.
    """
    from laps.classify import _COLUMN_ATTRS, DAMAGE_COLUMNS, WHEEL_COLUMNS

    path = Path(path)
    if not (path.suffix == ".colz" or is_record(path)):
        return None
    names = tuple(name for name, _attr in _COLUMN_ATTRS) + tuple(WHEEL_COLUMNS) + tuple(DAMAGE_COLUMNS)
    store = load(path, names)
    return _CompleteChannels({name: _store_values(store, name) for name in names if store.has(name)})


class _CompleteChannels(dict):
    """A lap's channels that are **every** channel the classifier has (LOCAL FIX L46)."""


def _lean_rows(path: Path, columns: Sequence[str] = LEAN_COLUMNS) -> list[dict]:
    """One lap file as row dicts carrying only `columns` — the cheap read `lean=True` uses.

    Byte-level and column-selective, the way `analysis.timeloss.scan_facts` reads a lap for the
    Session tab: a missing column is simply absent from every row (§13 D1 — `classify` skips it and
    names it), a short row yields empty cells, and nothing parses a column nobody asked for.

    A lap of a drive recorded by this build (G55) is a **record**, not text: the store answers the
    same rows out of its columns, nine of them inflated instead of twelve megabytes parsed.
    """
    return _lean_lap(path, columns)[0]


def _lean_lap(path: Path, columns: Sequence[str] = LEAN_COLUMNS
              ) -> tuple[list[dict], dict[str, list] | None]:
    """`(rows, channels)` for one lap file — channels only when a store already holds them.

    The store beside a text lap (`laps/lap_005.colz` next to `lap_005.csv`) keeps every channel as
    the exact number the text parses out of the same cell, so a lap it describes needs no text read
    at all. It is read with `build=False`: **a page never writes** (the McMaster rule this release is
    judged by) — a store is built when the lap is saved, by the warm-up, or by `core.csvio`'s own
    reader, and a page that finds none parses the text exactly as it always did.
    """
    path = Path(path)
    if path.suffix == ".colz" or is_record(path):
        store = load(path, columns)
        wanted = [name for name in columns if store.has(name)]
        return [], {name: _store_values(store, name) for name in wanted}
    #: The channels a lap **file** can carry, asked of the store beside it. `lap` is not one of them:
    #: a lap file's own number is its name, and a store built from one holds no counter column — but
    #: `LEAN_COLUMNS` carries it for the stream, so asking for the whole tuple made every store look
    #: stale (found by measuring this change: 260 of 260 stores "missing or stale", and the page read
    #: every lap file as text again).
    wanted_names = tuple(name for name in columns if name != "lap")
    stored = _stored_channels(path)
    if stored is not None and not set(wanted_names) <= stored:
        # some laps carry no terrain, no damage, no inertia at all (`unavailable_evidence` is how the
        # verdict says so); the store then holds only what the file had. Everything it does hold is
        # exact, and the channel it lacks is `None` either way — so ask for the intersection rather
        # than fall back to twelve megabytes of text for a channel that is not there.
        wanted_names = tuple(name for name in wanted_names if name in stored)
    try:
        store = load(path, wanted_names, build=False)
    except Exception:                       # no store, a stale one, or one this build cannot read
        store = None
    if store is not None:
        wanted = [name for name in columns if store.has(name)]
        return [], {name: _store_values(store, name) for name in wanted}
    with Path(path).open("rb") as handle:
        header = handle.readline().decode("utf-8-sig").rstrip("\r\n").split(",")
        wanted = [(name, header.index(name)) for name in columns if name in header]
        if not wanted:
            return [], {}
        width = max(index for _name, index in wanted)
        rows: list[dict] = []
        for line in handle:
            if not line or line[:1] in (b"\n", b"\r"):
                continue
            parts = line.rstrip(b"\r\n").split(b",", width + 1)
            rows.append({name: (parse_value(name, parts[index].decode("utf-8", "replace"))
                                if index < len(parts) else None)
                         for name, index in wanted})
    return rows, None


def _stored_channels(path: Path) -> set[str] | None:
    """The channels a lap's **store** holds, from its header alone — no column inflated.

    `laps.columns.load` asks for the columns the caller names and refuses a store that lacks one,
    which is right; a reader that wants "whatever is there" needs the header first, and the header is
    the first few hundred bytes of the file. `None` means there is no store beside this lap (or it is
    not one this build reads), and the caller then parses the text as it always did.
    """
    import json as _json
    import struct

    from laps import columns as lap_columns

    try:
        target = lap_columns.store_path(path)
        with target.open("rb") as handle:
            head = handle.read(8)
            if len(head) < 8 or head[:4] != lap_columns.MAGIC:
                return None
            (length,) = struct.unpack("<I", head[4:8])
            header = _json.loads(handle.read(length).decode("utf-8"))
        entries = header.get("columns")
        if int(header.get("version") or 0) != lap_columns.STORE_VERSION or not isinstance(entries,
                                                                                        list):
            return None
        return {str(entry.get("name")) for entry in entries if isinstance(entry, dict)}
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def _store_values(store: Any, name: str) -> list:
    """One channel of a store as the classifier's `_Column` wants it: floats, empty cells `None`.

    `Store.float_array` is the exact float the text reader parses out of the same cell (millionths,
    correctly rounded), as one C copy; only a channel that actually holds an empty cell is walked
    again, to turn its NaN into `None` — an empty cell is never a zero (§13 D1).
    """
    array = store.float_array(name)
    values = array.tolist()
    if store.empties.get(name):
        import numpy as np

        for index in np.flatnonzero(array != array).tolist():     # LOCAL FIX L58: only the empty cells
            values[index] = None
    return values



def _from_session(entry: dict, number: int) -> LapClassification:
    """A lap with no rows on disk: report the recorded verdict and claim nothing more."""
    return LapClassification(
        number=number,
        type=str(entry.get("type") or "timed"),
        valid=bool(entry.get("valid")),
        reason=entry.get("reason") or None,
        confidence=None,
        evidence={"source": SESSION_ONLY,
                  "note": "no rows on disk (neither raw.csv.gz nor a lap file): the recorded "
                          "verdict is reported and no reason is claimed"},
        unsupported=["rows"],
        readable=False,
    )


def _summarise(result: FolderVerdicts, total: int, n_raw: int, n_file: int) -> None:
    """What was read from where, counted in *laps reported*, not laps recorded (F3 renumbers)."""
    reported = n_raw + n_file
    if n_raw and n_file:
        result.notes.insert(0, f"{n_raw} of {reported} laps read from {RAW} (the unlatch: the row "
                               f"where lap_valid flips is visible only there, §16 N5) and "
                               f"{n_file} from their lap files")
    elif n_raw:
        result.notes.insert(0, f"all {reported} laps read from {RAW}")
    elif n_file:
        result.notes.insert(0, f"all {reported} laps read from their lap files")


# ----------------------------------------------------------------------------------------------
# plumbing
# ----------------------------------------------------------------------------------------------


def _times_agree(measured: float, recorded: float) -> bool:
    tolerance = max(TIME_TOLERANCE_S, TIME_TOLERANCE_FRACTION * abs(recorded))
    return abs(measured - recorded) <= tolerance


def _cache_key(root: Path) -> tuple[Any, ...] | None:
    try:
        meta = (root / SESSION_JSON).stat()
    except OSError:
        return None
    raw = root / RAW_CSV
    try:
        stream = raw.stat()
        raw_key = (stream.st_size, stream.st_mtime_ns)
    except OSError:
        raw_key = None
    return (str(root), meta.st_size, meta.st_mtime_ns, raw_key)


def _float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _int(value: Any) -> int | None:
    number = _float(value)
    return None if number is None else int(round(number))


def clear_cache() -> None:
    """Forget every cached folder — the recorder calls this when a session it wrote changes."""
    _CACHE.clear()
    _LEAN_CACHE.clear()
