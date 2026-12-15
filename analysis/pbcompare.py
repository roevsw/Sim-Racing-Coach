"""The all-time best (PB) beside the drive's own best: the two Report numbers G33 (d) and (e).

The Report compares one drive with itself: `delta_s` is the gap to the drive's own reference and
"Where the time went" prices each corner against that lap. The all-time best for the car, track and
layout is often in an **earlier** drive (`laps.pb`), so this module answers the two questions that
comparison leaves open — as **data**. Nothing here is printed on a page: where the new column and
the new list go is the driver's placement decision, and this release only builds and pins them.

* `pb_gaps(report, pb)` → per lap `pb_gap_s` (the "vs all-time best" gap beside "vs drive best") and
  `beats_pb` (the mark for a lap that beat it), plus whether the PB is in this lap's conditions;
* `pb_time_went(report, pb, lap=…)` → the "where the time went" rows of one lap measured against the
  **PB lap** instead of the drive's own best, in the shape the Report's three ranked lines already
  use: the corner, `time_lost_s` (in the corner), `carry_lost_s` (the run out), `at_m` (where it is)
  and the driver's own sentence.

Two rules decide the numbers, and neither is re-derived here:

* **who gets a gap.** `laps.classify.delta_to_best` is the one rule for the "vs best" column, and it
  is the rule used here: an out- or in-lap, a lap the recording stalled or jumped inside, a lap whose
  rows cover less than the track, and a time that cannot be a whole lap of it get **no** number —
  the page prints `—`, never `0.000`. A *whole* invalid lap keeps its gap, deliberately: the Report
  compares a crashed lap corner by corner ("a real +43 s on a crashed lap is information, not a
  lie"), so a dash beside the vs-best number on the same row is the defect this rule avoids.
* **which drive.** The PB's own drive keeps `0.000` on its own lap, and so does the **other window**
  of that drive: `laps.pb`'s rule is that a native and a SimHub recording of one afternoon are one
  drive and the native copy is the record (G35 (a)), so on the SimHub copy the lap that *is* the
  all-time best has no gap to measure — the two windows stamped one physical lap a few milliseconds
  apart. It is marked `is_pb`/`pb_copy` and the page names the PB's own clock instead of pricing the
  record lap against itself ("-0.613 PB" for the lap the native window timed 131.493 — rig G40 (a),
  2026-12-02). `_pb_drive` decides this once, for the table and for the corner rows.
* **which clock.** Both sides of the gap are the **rows' clock** (`driven_s`, pauses removed), which
  is the clock the Report's own `delta_s` is measured on, so the two columns subtract to the
  millisecond. The PB lap's clock is read from its own lap file (three columns, `timeloss.scan_facts`)
  and rounded to the millisecond exactly as `analysis.report` rounds its reference; when that file is
  not on disk the gap falls back to the **recorded** lap times and says so in `clock`/`clock_note`.
* **which window's rows, on a copy of the record's drive** (G42, rig 2026-12-02). Two windows of one
  drive do not stamp the same physical lap to the same millisecond — Sebring lap 8 is 131.493 natively
  and 130.880 through SimHub — so pricing the copy's **other** laps against the record's clock hands
  every one of them about half a second it never drove: the rig read `-0.187 PB` for a lap the record
  itself times 1.032 s *behind* the PB, a lap that beat the all-time best by being recorded by the
  other program. On a copy the PB lap has a clock of its own in **this** window's rows, and that is
  the one clock every gap on the page is measured on (`clock_note` says so, and the two columns still
  subtract because both are this window's rows). The PB's own lap keeps naming the **record's** clock,
  because that lap *is* the record (G40 (a)). A lap of the copy therefore reads a gain only when it is
  quicker than this window's own recording of the PB lap; and because two windows may drift by
  different amounts on different laps, a gain is printed only when the record's own copy of that same
  lap is quicker than the PB too (`_record_gap`) — otherwise the number is withheld with its reason,
  because such a "gain" is the windows' clocks and not the lap's. The record's own page is untouched:
  `copy_window` is false there, and every branch below is the one it always took.
* **the corner comparison follows the same rule** (`pb_time_went`): on a copy of the record's drive
  the corners and the total are measured against **this window's own recording of the PB lap**, so the
  Graphs waterfall's "the lap itself is +x s" is the same number as the Report's cell for that lap
  instead of that number plus the two windows' clock difference. A corner loss is a difference
  *inside* one lap and survives a constant offset either way, but the total is the whole-lap
  comparison and does not, and two windows' traces subtracted from each other would carry their drift
  into every corner as well. The trace used is named in `pb_trace_from`, and the record's trace
  remains the fallback when this window has no lap file for the PB lap. When the table withholds a
  gain the waterfall withholds the total with it (`withheld`/`total_note`), and the cell prints the
  reason beside its dash: the two pages may not say different things about one lap.

The corner losses need both laps as distance-indexed traces, so this is the one Report number that
reads a second drive. It reads **the PB lap's own lap file**, through `analysis.timeloss` — the same
measurement code the Report uses, never a second implementation — and it does not build the PB
drive's whole report: that costs 12.9 s and 1.1 GB peak for the 13-lap Nürburgring drive, while the
one lap's trace is 0.5 s, and the corner *table* has to be re-measured anyway. The table is the
**drive's own** — the 73 corners the Report prints on the Nordschleife — found again on its reference
lap, so the rows line up with the Report's rows one for one and only the baseline changes ("you lost
0.412 s at T7 against the PB" instead of "against the drive's best"). The first call on one drive
costs two lap parses plus the PB's one; every call after it is the cached answer (G15).

Nothing here reads a semantic it did not measure: the conditions sentence uses the contract's own key
(`laps.pb.condition_key`), the corner names come from `analysis.names` (the table the Report names
its rows from), and a PB whose file cannot be read says so instead of numbering a corner against
nothing.

An answer is **cached and shared** on purpose (a page asks once per render): read it, do not write to
it. `forget()` drops every cached answer — a delete, an import, or a test.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from analysis import names as names_mod
from analysis import timeloss
# the Report's own row shape, reused on purpose: a corner row here is a corner row there, and two
# shapes drifting apart is how two pages start printing one corner two ways (§13 D2)
from analysis.report import _corner_row
from core import memory
from core.session import lap_length_m, sessions_dir, summary
from laps import pb as laps_pb
from laps.classify import DEFAULT as CLASSIFY
from laps.classify import LINK_KIND
from laps.classify import delta_to_best
from laps.pb import PersonalBest, condition_key

#: What a page may print beside a PB from another conditions set (`laps.pb`'s `same_conditions`).
OTHER_CONDITIONS = "different conditions"

#: The Report ranks three corners ("the three ranked lines"); the same three by default here.
RANKED = 3

#: The sentence beside a gap measured on the recorded lap times instead of the rows' clock.
RECORDED_CLOCK_NOTE = ("the PB lap's own file is not on disk, so the gap is measured on the recorded "
                       "lap time")
#: The sentence for a lap the recording lists but no lap file covers (the Report's own words).
MISSING_ROW = "no rows were read for this lap, so nothing is compared for it"
#: `clock_note` on a copy of the record's drive: every gap there is this window's rows against this
#: window's own recording of the PB lap, never against the record's clock (G42).
COPY_CLOCK_NOTE = ("measured against this window's own recording of the PB lap, not the record's "
                   "clock")
#: `clock_note` when the copy has no readable lap of its own for the PB's number (a deleted lap):
#: there is no clock of this window to use, so the record's is, and the page says why.
COPY_NO_LAP_NOTE = ("this window has no readable lap of its own for the PB's lap, so the gaps are "
                    "measured on the record's clock")
#: Why a gain on a copy of the record's drive is withheld: the two windows disagree about the lap, so
#: the difference is theirs and not the lap's. The rig's rule (G42): no lap may read as beating the
#: PB unless it does on the record's own copy.
COPY_BEAT_WHY = ("this window times the lap quicker than its own recording of the PB lap, but the "
                 "record's window does not, so the gain is the two windows' clocks and not the lap's")
#: The same fact in the driver's words, short enough for the table's cell and the Graphs sentence
#: (rig G35b: never say nothing where a sentence exists, and never let a withheld number read as a
#: missing one).
COPY_BEAT_CELL = ("this window's clock makes the lap quicker than the PB and the record's does not, "
                  "so no gain is shown")

#: Five caches, bounded by **bytes** (design §3 F) and no longer by four (or thirty-two) entries. What
#: an entry costs is measured when it goes in — a lap scan is nine numbers (~1 kB) and a corner table
#: is a list of names (~10 kB) — so the entries a 24-hour race adds are bounded by the memory they
#: take and not by a guess about an evening. `SIMCOACH_CACHE_MB` (256 MB by default) is the bound.


# ------------------------------------------------------------------------------------- small numbers
def _number(value: Any) -> float | None:
    """`float(value)`, or `None` — a missing number is never turned into a zero (§13 D1)."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _stamp(path: Path | None) -> tuple[int, int] | None:
    """`(size, mtime_ns)` of one file: a lap file that changed in any way changes its stamp."""
    if path is None:
        return None
    try:
        stat = Path(path).stat()
    except OSError:
        return None
    return (stat.st_size, stat.st_mtime_ns)


def _folder_stamp(folder: Path) -> tuple:
    """A cache key that changes when `session.json` or any lap file of the folder does."""
    folder = Path(folder)
    return (str(folder), _stamp(folder / "session.json"),
            tuple((number, _stamp(path)) for number, path in timeloss.lap_files(folder)))


def _pb_key(pb: PersonalBest) -> tuple:
    """A PB's identity for the caches: its folder, its lap, its time, and that lap's file stamp."""
    folder = Path(pb.folder)
    path = dict(timeloss.lap_files(folder)).get(int(pb.lap))
    return (str(folder), int(pb.lap), round(float(pb.time_s), 6), _stamp(path))


# ---------------------------------------------------------------------------------------- the caches
_LOCK = threading.Lock()
_LAP_FACTS = memory.ByteCache("pbcompare.lap")       # one lap's scan: nine numbers
_PB_FILES = memory.ByteCache("pbcompare.pb")         # the PB trace, for the corner comparison
_TABLES = memory.ByteCache("pbcompare.table")        # this drive's corner table + its names
_ANSWERS = memory.ByteCache("pbcompare.rows")        # the rows of one lap against one PB
_NAMERS = memory.ByteCache("pbcompare.names")        # the track's corner-name table


def _remember(cache: memory.ByteCache, key: tuple, value: Any) -> Any:
    """Keep `value` under `key` for what it costs in bytes — the budget is `core.memory`'s."""
    return cache.put(key, value)


def _cached(cache: memory.ByteCache, key: tuple) -> tuple[bool, Any]:
    found = cache.get(key, memory.MISSING)
    return (False, None) if found is memory.MISSING else (True, found)


def forget() -> None:
    """Drop every cached answer (a delete, an import, or a test)."""
    for cache in (_LAP_FACTS, _PB_FILES, _TABLES, _ANSWERS, _NAMERS):
        cache.forget()


# ------------------------------------------------------------------------------ the PB lap, on disk
def _facts_in(folder: str | Path | None, number: int) -> timeloss.LapFacts | None:
    """One lap's scan, from **that folder's** own lap file — `None` when it has no such lap.

    `scan_facts` reads the three columns `best_lap` reads (`t_s`, `lap_dist_m`, `lap_valid`) and its
    `driven_s` is `LapTrace.driven_s` by definition (`test_the_facts_agree_with_the_parsed_lap` pins
    it on the real recordings), so the gap this answers with is the clock the Report prints. The
    folder is part of the answer: two windows of one drive time the same physical lap differently
    (G42), so this reads one of them and never mixes them.
    """
    if folder is None:
        return None
    folder = Path(folder)
    path = dict(timeloss.lap_files(folder)).get(int(number))
    if path is None:
        return None                              # a folder without that lap states no clock for it
    key = ("lap", str(path), _stamp(path))
    hit, cached = _cached(_LAP_FACTS, key)
    if hit:
        return cached
    meta = timeloss.read_meta(folder)
    summary = timeloss.lap_summaries(meta).get(int(number), {})
    try:
        facts = timeloss.scan_facts(path, int(number),
                                    track_length_m=lap_length_m(meta),
                                    summary=summary)
    except (OSError, ValueError):                 # a file that cannot give a lap is not a lap (D1)
        facts = None
    return _remember(_LAP_FACTS, key, facts)


def _pb_facts(pb: PersonalBest) -> timeloss.LapFacts | None:
    """The PB lap's own clock and span: its own file first, then its native twin's."""
    for folder in (Path(pb.folder), pb.native_folder):
        facts = _facts_in(folder, int(pb.lap))
        if facts is not None:
            return facts
    return None


def _trace(folder: Path, lap: int):
    """One lap of one folder, parsed — `None` when the folder has no such lap file.

    `timeloss.load_chart_laps` parses only the wanted lap and the reference, and keeps the parse on
    the file's own stamp, so the second ask for the same lap is free (rig G5c).
    """
    try:
        charts = timeloss.load_chart_laps(folder, [int(lap)])
    except Exception:                            # one unreadable folder never costs the page (D1)
        return None
    return next((trace for trace in charts.traces if int(trace.number) == int(lap)), None)


def _pb_trace(pb: PersonalBest, window: str | Path | None = None):
    """The PB lap's own trace: `window`'s recording first, then the PB's folder, then its twin's.

    `window` is **this** page's session folder, and it is passed on a copy of the record's drive
    (G42): the PB lap was driven once and recorded twice, so this window has a recording of it too,
    and a comparison measured against that one is measured inside one window — the same clock the
    Report's gap uses. The record's own trace is the fallback when this window has no lap file for
    that lap (a deleted lap), and the Lines rule (B7: the native copy carries x/z) is the fallback
    of the fallback.
    """
    key = ("trace",) + _pb_key(pb) + ("" if window is None else str(window),)
    hit, cached = _cached(_PB_FILES, key)
    if hit:
        return cached
    trace, folder_of_trace = None, None
    candidates = [] if window is None else [Path(window)]
    candidates += [Path(pb.folder)] + ([] if pb.native_folder is None else [Path(pb.native_folder)])
    for folder in candidates:
        trace = _trace(Path(folder), int(pb.lap))
        if trace is not None:
            folder_of_trace = Path(folder)
            break
    return _remember(_PB_FILES, key, (trace, folder_of_trace))


# ------------------------------------------------------------------------------------ the conditions
def conditions_sentence(pb: PersonalBest | None, conditions: dict[str, Any] | None) -> str | None:
    """What a page prints beside a PB whose conditions are not this lap's — or `None`.

    `different conditions: the PB was driven in wet/cold, this lap in dry/cold` when both sides state
    a weather and they differ; **`conditions unknown`** when either side does not (a SimHub window
    records no weather — driver, 2026-12-02 — and `unknown` never excludes a lap, `laps.pb`'s own
    rule). Saying "different conditions" there would claim a difference nobody measured.

    Which of the three it is, is `laps.pb.conditions_sentence`'s decision, not a second copy of it: the
    Report header under the title (`core.serve._pb_line`) asks the same function through
    `PersonalBest.conditions_note`, so the header and this cell cannot come to different verdicts on
    one drive (G35 (b), rig 2026-12-03). This function only adds the two labels to the third case.
    """
    if pb is None:
        return None
    key = condition_key(conditions)
    note = laps_pb.conditions_sentence(pb.condition_key, (key,))
    if note != laps_pb.DIFFERENT_CONDITIONS:
        return note or None
    return f"{OTHER_CONDITIONS}: the PB was driven in {pb.condition_key}, this lap in {key}"


# ------------------------------------------------------------------------------------- (d) the gap
def _no_gap(row: dict[str, Any]) -> str:
    """Why this lap carries no PB gap, in the driver's words — the rule `delta_to_best` applied."""
    reason = row.get("not_a_lap")
    if reason:
        return str(reason)
    lap_type = str(row.get("type") or "")
    if lap_type == "link":
        return f"the {LINK_KIND} is not compared with the PB"
    if lap_type and lap_type != "timed":
        article = "an" if lap_type[:1] in "aeiou" else "a"
        return f"{article} {lap_type}-lap is not compared with the PB"
    if _number(row.get("time_s")) is None and _number(row.get("driven_s")) is None:
        return "no lap time was recorded for it"
    coverage = _number(row.get("coverage"))
    if coverage is not None and coverage < CLASSIFY.complete_fraction:
        return f"the rows cover {coverage * 100:.0f} % of the lap, not a whole lap"
    return "the lap is not comparable with the PB"


def _window_clock(report: dict[str, Any], number: int) -> float | None:
    """One lap's clock in **this** window's rows — `driven_s`, rounded as the Report rounds it.

    `None` when the report has no readable row for that lap (a deleted lap, a file the reader could
    not open): the rows state no clock for it, and an absent number is never made into a zero.
    """
    for row in report.get("laps") or []:
        if not isinstance(row, dict) or int(row.get("number") or 0) != int(number):
            continue
        if row.get("missing") or row.get("readable") is False:
            return None
        driven = _number(row.get("driven_s"))
        return None if driven is None else round(driven, 3)
    return None


def _pb_clock(report: dict[str, Any], pb: PersonalBest, *,
              window_copy: bool = False) -> tuple[str, float, str | None]:
    """The clock both sides of the gap are measured on, and the PB's number on it.

    The Report's own `delta_s` is `round(driven_s - reference.driven_s, 3)`, so the PB's driven clock
    is rounded the same way: on the PB's own drive the two columns then agree to the millisecond. The
    recorded time is the fallback only, and it says so.

    `window_copy` is `_pb_drive`'s second answer: this window is a **copy** of the record's drive, so
    the PB lap was timed here too (G42). That recording is then the clock — the two windows do not
    stamp the same physical lap to the same millisecond, and pricing this window's laps against the
    record's clock is what made the rig's SimHub copy read `-0.187 PB`. When this window has no
    readable lap of its own for the PB's number there is no clock of its own to use, so the record's
    is, and `clock_note` says why.
    """
    own = _window_clock(report, pb.lap)
    if own is not None and (window_copy or str(report.get("session_id") or "") == pb.session_id):
        return "rows", own, (COPY_CLOCK_NOTE if window_copy else None)
    facts = _pb_facts(pb)
    if facts is not None:
        return "rows", round(facts.driven_s, 3), (COPY_NO_LAP_NOTE if window_copy else None)
    return "recorded", round(float(pb.time_s), 3), RECORDED_CLOCK_NOTE


def _answer(folder: Path | str | None) -> dict[str, Any] | None:
    """One folder's summary (`core.session.summary`, cached per folder), or `None` when it is gone."""
    if folder is None:
        return None
    try:
        return summary(Path(folder)) or None
    except Exception:                            # an unreadable folder answers nothing (D1)
        return None


def _pb_drive(report: dict[str, Any], pb: PersonalBest,
              folder: str | Path | None = None) -> tuple[bool, bool]:
    """`(this report is the drive that holds the PB, this window is a copy of that drive)`.

    `laps.pb` says a native window and a SimHub window of one afternoon are **one drive** and the
    native copy is the one that competes (`one_copy`, G35 (a)) — so the other window's Report holds a
    lap that *is* the all-time best. The rig read the opposite: Sebring's SimHub window showed lap 8
    as "-0.613 PB", a lap of its own drive priced against itself, because the two windows timed that
    one physical lap 0.613 s apart (G40 (a), 2026-12-02).

    The pairing is `laps.pb`'s own (`_same_drive`: one car/track/layout, `SAME_DRIVE_S` of one
    another), imported rather than copied — two copies of "when are two folders one drive" would one
    day answer differently. The **direction** matters and is `one_copy`'s: only a non-native folder
    is the copy, only a native folder is the record. Two native recordings of the same track and car
    a minute apart (the rig's 21:21 and 21:22 Monza drives) are two drives, each holding its own
    laps, and nothing here joins them.

    The second answer is what G42's clock rule needs, so it is `True` only when both are true: this
    window is non-native **and** it is one of the PB's own drive (`drive` below). A SimHub drive
    recorded six hours after a native one is no copy of it — its laps keep the plain cross-drive
    answer — and `pb_copy` never depended on the difference (`is_pb` already requires the pairing).

    `folder` is the report's session folder; without it `<sessions>/<session_id>` is tried, which is
    the answer on a page and nothing at all for a folder built by hand.
    """
    session_id = str(report.get("session_id") or "")
    if not session_id:
        return (False, False)
    if session_id == pb.session_id:
        return (True, False)                     # the PB's own folder: its own lap is 0.000, as before
    mine = _answer(Path(folder) if folder is not None else _folder_of(report))
    theirs = _answer(pb.folder)
    if mine is None or theirs is None:
        return (False, False)
    if str(mine.get("source") or "") in laps_pb.NATIVE_SOURCES:
        return (False, False)                    # this window *is* a record: it is its own drive
    if str(theirs.get("source") or "") not in laps_pb.NATIVE_SOURCES:
        return (False, False)                    # nothing was overruled: this is the record's twin only
    # G42: the second answer is "this window is a copy **of that drive**", so it needs the pairing and
    # not only the direction — a SimHub drive recorded six hours after a native one is no copy of it,
    # and its laps are priced on the record's clock like any other drive's.
    drive = laps_pb._same_drive(mine, theirs)
    return (drive, drive)


def _record_gap(pb: PersonalBest, number: int, track_length_m: float) -> float | None:
    """The gap **the record's own window** gives the same lap, on the record's own rows — or `None`.

    G42, the rig's rule (FIX-LIST-13): *on a copy of the PB's drive no lap may read as beating the PB
    unless it does on the record's own copy*. Measuring the copy against its own recording of the PB
    lap is that rule whenever the two windows' clocks differ by the same amount on every lap, but
    they need not (the rig's Sebring windows differ by 0.613 s on lap 8 and by more on lap 9), so a
    gain the copy shows is checked here before it is printed: the same lap number, read from the
    **record's** folder, against the PB lap's own clock. `laps.classify.delta_to_best` decides what
    is comparable on that side too, from the record folder's own `lap_details` (its type, its
    coverage, whether it is a whole lap) and the rows' clock of that lap's file — never a second
    rule of its own. `None` means the record cannot answer for that lap, and a gain that cannot be
    confirmed is not printed.
    """
    facts = _facts_in(pb.folder, int(number))
    best_facts = _pb_facts(pb)
    if facts is None or best_facts is None:
        return None
    answer = _answer(pb.folder) or {}
    row = next((item for item in answer.get("lap_details") or []
                if isinstance(item, dict) and int(item.get("number") or 0) == int(number)), None)
    if row is None:
        return None
    coverage = _number(row.get("coverage"))
    # the same fields `pb_gaps` gives `delta_to_best` for this window's row — the lap's type, how
    # much of the track it covers and whether it is a whole, possible lap. `usable` is deliberately
    # not among them on either side: a whole invalid lap keeps its gap (the Report compares a crash
    # corner by corner), so a lap the game threw away may still be the lap that beat the record.
    measured = {"number": int(number), "type": row.get("type"),
                "time_s": round(facts.driven_s, 3),
                "coverage": coverage if coverage is not None else facts.coverage_of(track_length_m),
                "valid": bool(row.get("valid")),
                "whole": row.get("whole"), "possible": row.get("possible"),
                "readable": row.get("readable")}
    return delta_to_best(measured, round(best_facts.driven_s, 3), track_length_m=track_length_m)


def pb_gaps(report: dict[str, Any], pb: PersonalBest | None = None, *,
            folder: str | Path | None = None) -> dict[int, dict[str, Any]]:
    """Per lap, the gap to the all-time best: `pb_gap_s`, `beats_pb`, and why there is no gap.

    `pb_gap_s` is `laps.classify.delta_to_best`'s number on the **rows' clock** — the same rule and
    the same clock as the Report's "vs best" column, so the two subtract (see the module docstring).
    `None` means "not comparable": an out- or in-lap, a lap with no rows, a part lap, a stall. A lap
    of this drive that beat the all-time best has a **negative** gap and `beats_pb` set; the PB's own
    lap has `0.000`, `beats_pb` false and `is_pb` true. `pb=None` gives `{}` — a page that has no PB
    adds nothing.

    On the **other window** of the drive that holds the PB (`pb_copy`, G40 (a)) the PB's lap is still
    the PB and still `0.000`, but its clock is the record's, not this window's: the page names that
    clock (`PB 2:11.493`) instead of a gap of a few milliseconds either way, and `pb_time_s`/
    `clock` carry it. `folder` is the drive's own session folder, as `pb_time_went` takes it; a page
    has it, and without it a report whose folder cannot be found keeps the plain answer.

    G42, on that same copy: every **other** lap is measured against this window's own recording of
    the PB lap, and never against the record's clock — the two windows do not stamp one physical lap
    to the same millisecond, so the record's clock would price the copy's laps about half a second
    quicker than they were driven (the rig's `-0.187 PB` for a lap the record times 1.032 s behind
    the PB). `clock` stays `"rows"` because it *is* the rows' clock, this window's own, and
    `clock_note` says which lap it is measured against. A gain on the copy is printed only when the
    record's own copy of that lap is quicker than the PB as well (`_record_gap`); otherwise the
    number is withheld with `why` set and the two numbers it withheld kept in `window_gap_s` and
    `record_gap_s`, because such a gain is the windows' clocks and not the lap's.

    `valid` is carried so a page that wants to hide the gap of an invalid lap can (`valid` is false
    and the number is still there): the Report's own "vs best" keeps it, deliberately, and the two
    columns must subtract — that is the rule this function follows, not a second one of its own.
    """
    out: dict[int, dict[str, Any]] = {}
    if pb is None or not isinstance(report, dict):
        return out
    length = lap_length_m(report)
    same_drive, copy_window = _pb_drive(report, pb, folder)
    clock, best_time, clock_note = _pb_clock(report, pb, window_copy=copy_window)
    # the record's own numbers, for the one cell that names the PB rather than pricing a lap (G40 a)
    record_clock, record_time, record_note = (clock, best_time, clock_note) if not copy_window \
        else _pb_clock(report, pb)
    rows = list(report.get("laps") or []) + list(report.get("missing") or [])
    for row in rows:
        if not isinstance(row, dict):
            continue
        number = int(row.get("number") or 0)
        conditions = dict(row.get("conditions") or {})
        is_pb = same_drive and number == int(pb.lap)
        entry: dict[str, Any] = {
            "number": number,
            "valid": bool(row.get("valid")),
            "pb_gap_s": None,
            "beats_pb": False,
            "is_pb": is_pb,
            # …and this window is a copy of the record rather than the record itself (G40 (a))
            "pb_copy": is_pb and copy_window,
            "same_conditions": condition_key(conditions) == pb.condition_key,
            "conditions_sentence": None,
            "clock": clock,
            "pb_time_s": best_time,
            "clock_note": clock_note,
            "why": None,
            # set only by the G42 guard below: a gain this window shows and the record does not, with
            # the sentence the table prints beside its dash. Carried on every entry so a reader can
            # ask the question without a `KeyError`.
            "withheld": False,
            "cell_note": None,
        }
        if not entry["same_conditions"]:
            entry["conditions_sentence"] = conditions_sentence(pb, conditions)
        if entry["pb_copy"]:
            # the two windows stamped one physical lap: there is no gap to measure, and a number here
            # would be this window's clock against the record's — the defect G40 (a) is about
            entry["pb_gap_s"] = 0.0
            entry["clock"], entry["pb_time_s"], entry["clock_note"] = (
                record_clock, record_time, record_note)
        elif row.get("missing"):
            entry["why"] = row.get("not_a_lap") or MISSING_ROW
        elif row.get("readable") is False:
            entry["why"] = row.get("sentence") or "no rows were read for this lap"
        else:
            # the rows' clock is what the Report's own "vs best" is measured on; the recorded time is
            # the fallback when the PB's file is gone, and then both sides use it
            measured = row if clock == "recorded" else {**row, "time_s": row.get("driven_s")}
            gap = delta_to_best(measured, best_time, track_length_m=length)
            entry["pb_gap_s"] = gap
            entry["beats_pb"] = gap is not None and gap < 0
            if copy_window and entry["beats_pb"]:
                # G42: a gain on a copy is only printed when the record's own copy of that lap is
                # quicker than the PB too; otherwise it is the two windows' clocks that differ
                record_gap = _record_gap(pb, number, length)
                if record_gap is None or record_gap >= 0:
                    entry["window_gap_s"] = gap
                    entry["record_gap_s"] = record_gap
                    entry["pb_gap_s"] = None
                    entry["beats_pb"] = False
                    entry["withheld"] = True
                    entry["why"] = COPY_BEAT_WHY
                    entry["cell_note"] = COPY_BEAT_CELL
            if entry["pb_gap_s"] is None:
                entry["why"] = entry["why"] or _no_gap(row)
        out[number] = entry
    return out


# ------------------------------------------------------------------------ (e) where the time went
def _namer(report: dict[str, Any]):
    """The corner-name table the Report names this track's corners from, or `None`."""
    key = (report.get("game"), report.get("track"), report.get("layout"),
           _number(report.get("track_length_m")))
    hit, cached = _cached(_NAMERS, key)
    if hit:
        return cached
    namer = None
    try:
        namer = names_mod.namer(report.get("game"), report.get("track"), report.get("layout"),
                                length_hint_m=_number(report.get("track_length_m")) or None)
    except Exception:                            # a track with no table names nothing, it never fails
        namer = None
    return _remember(_NAMERS, key, namer)


def _corner_table(report: dict[str, Any], folder: Path):
    """This drive's own corner table — the windows, the labels and the places, in the Report's order.

    `analysis.report` keeps the positions (`entry_m`/`apex_m`/`exit_m`) but not the three zone splits,
    and the splits are what divide a corner's loss into the corner and the run out. So the table is
    found again, on the same reference lap and by the same detector, which reproduces the Report's
    own rows corner for corner (`test_the_rows_are_the_reports_rows`).
    """
    reference = report.get("reference_lap")
    if reference is None:
        return None
    return _table_at(report, folder, int(reference), "table")


def _corner_table_on(report: dict[str, Any], folder: Path, lap: int):
    """The same table, found on `lap` itself — the fallback for a drive with no reference lap (G40c).

    A drive whose every lap the Report refuses to compare (the recording stalled or jumped inside
    each of them) has no reference lap at all, so there is nothing to find the windows on; the lap
    the driver ticked is still on disk and still has corners, so a comparison measured against the
    PB can still be shown corner by corner. Same detector, same namer, same row shape — only the lap
    the windows are found on differs, and `pb_time_went` says which one it was.
    """
    return _table_at(report, Path(folder), int(lap), "lap-table")


def _table_at(report: dict[str, Any], folder: Path, number: int, kind: str):
    """The corner windows of one lap of one folder, named, with the folder and the lap in the cache."""
    key = (kind, _folder_stamp(folder), int(number))
    hit, cached = _cached(_TABLES, key)
    if hit:
        return cached
    trace = _trace(folder, int(number))
    if trace is None:
        return _remember(_TABLES, key, None)
    try:
        corners = timeloss.find_corners(trace)
    except Exception:                            # a lap too short to find a corner is not an error
        corners = []
    namer = _namer(report)
    labels: list[str | None] = [None] * len(corners)
    places: list[dict | None] = [None] * len(corners)
    if namer is not None and corners:
        try:
            audit = namer.apply(corners)
            labels = list(audit.get("names") or labels)
            places = [None if getattr(corner, "apex_m", None) is None else namer.place_of(corner)
                      for corner in corners]
        except Exception:                        # naming is a courtesy, never the measurement
            labels = [None] * len(corners)
            places = [None] * len(corners)
    return _remember(_TABLES, key, (corners, labels, places))


def _lost(corner: dict[str, Any]) -> float:
    """The corner plus the run after it — the number the Report ranks its three lines by."""
    return round(float(corner.get("time_lost_s") or 0.0) + float(corner.get("carry_lost_s") or 0.0), 3)


def _sentence(corner: dict[str, Any]) -> str:
    """One driver-facing sentence, in the words `core.serve._corner_line` prints (without the tags).

    The page prints that line today; this is the same sentence as data, so the PB list can be read
    beside it — the corner, where it is, what it cost in the corner and on the way out, and what was
    done differently.
    """
    label = corner.get("label") or f"corner {corner.get('id')}"
    place = corner.get("at_m") if corner.get("name_source") else corner.get("entry_m")
    where = "" if place is None else f" ({float(place):.0f} m)"
    text = f"{label}{where}: {float(corner.get('time_lost_s') or 0.0):+.3f} s in the corner"
    carry = float(corner.get("carry_lost_s") or 0.0)
    if carry:
        # `core.serve._corner_line` prints "+ " and then a signed number ("+ +4.913 s"); the sign is
        # carried once here, because this sentence is data a page may print as it stands
        text += f", {carry:+.3f} s on the way out"
    if corner.get("differences"):
        text += " — " + "; ".join(corner["differences"])
    return text


def _folder_of(report: dict[str, Any]) -> Path:
    """The session folder a report belongs to: `<sessions>/<session_id>` (the id is the name)."""
    return sessions_dir() / str(report.get("session_id") or "")


def _empty(answer: dict[str, Any], note: str) -> dict[str, Any]:
    answer["note"] = note
    return answer


def _withheld(report: dict[str, Any], pb: PersonalBest, folder: Path, number: int) -> str | None:
    """Why this lap's gain is withheld on a copy of the record's drive — `pb_gaps`'s own answer.

    G42: the table and the corner comparison must withhold **together**. The Report prints `—` for a
    gain the record's own window does not show, and the Graphs waterfall prints `summary["total_s"]`
    as "the lap itself is +x s"; if only the table withheld it, the page would contradict itself in
    the one case the rig's rule is about. The rule lives in one place (`pb_gaps`, which reads the
    record's own copy of the same lap, `_record_gap`), and this only asks it.
    """
    entry = pb_gaps(report, pb, folder=folder).get(int(number)) or {}
    return str(entry["why"]) if entry.get("withheld") else None


def pb_time_went(report: dict[str, Any], pb: PersonalBest | None = None, *,
                 folder: str | Path | None = None, lap: int | None = None,
                 limit: int = RANKED, table_from: str = "drive",
                 uncharted: bool = False) -> dict[str, Any]:
    """"Where the time went" for one lap, measured against the PB lap instead of the drive's best.

    The answer holds the same thing the Report's corner list holds, for the same lap:

    * `rows` — one dict per corner, **worst first**, in the shape `analysis.report` gives its rows
      (`label`, `name`, `section`, `entry_m`, `apex_m`, `exit_m`, `at_m`, `time_lost_s`,
      `carry_lost_s`, `differences`, `zones`) plus `lost_s` (the corner and its run out) and
      `sentence` (the driver's line);
    * `ranked` — `rows[:limit]`, the three ranked lines the Report prints (`RANKED` is 3);
    * `summary` — `total_s`, `corners_s`, `between_s`, `residual_s`, the four numbers the Report's
      own summary prints, summed over the same partition (`timeloss.LapComparison.additivity`);
    * `lap`, `is_pb`, `pb_copy`, `same_conditions`, `conditions_sentence` (a PB from another
      conditions set is labelled), `domain_m` (the distance both laps were measured over) and `note`
      (why there are no rows: an out-lap, a lap with no file, a PB whose file is gone).

    `folder` is the drive's session folder; it is read from `<sessions>/<session_id>` when it is not
    given. `lap` defaults to the report's reference lap. `pb=None` gives the empty answer, so a page
    that has no PB adds nothing at all.

    Two options exist for one page and not for the Report (G40c, rig 2026-12-02): a drive with no
    usable lap of its own has nothing to measure the PB *from*, and the driver ticked the PB on
    exactly such a drive. `table_from="lap"` then finds the corner windows on **this lap itself**
    instead of on the drive's reference lap — the same detector and the same namer, so the rows keep
    the shape the Report prints; `answer["table_from"]` says which lap supplied them. `uncharted=True`
    measures a lap the Report does not compare (it stalled or the recording jumped inside it) and
    carries the Report's own sentence as `answer["caveat"]`, so a page that prints the number also
    prints the reason the Report withholds this lap's own gap. Both default to the Report's behaviour.
    `is_pb`/`pb_copy` are `pb_gaps`'s own question, asked once in `_pb_drive`: the PB's lap on the
    PB's drive, and the same lap seen from the other window of it.

    G42: on the **other window** of the drive that holds the PB, the corner rows and the total are
    measured against **this window's own recording of the PB lap** (`pb_trace_from` names it), which
    is the clock `pb_gaps` prices the same lap on. A corner loss is a difference inside one lap and a
    constant offset cancels in it, but `summary["total_s"]` is the whole-lap comparison, and two
    windows subtracted from each other would put their drift into the total — the number the Graphs
    waterfall prints as "the lap itself is +x s". The record's own trace is the fallback when this
    window has no lap file for the PB's lap, and the PB's own drive reads exactly as it did. And when
    `pb_gaps` withholds that lap's gain (the record's own window does not show it, `_withheld`), the
    total is withheld with it — `summary["total_s"]` is `None`, `withheld` is true and `total_note`
    says why — because the corner rows are differences inside this lap but the total is a claim about
    the all-time best, and the table and the Graphs page may not say different things about it.
    """
    answer: dict[str, Any] = {
        "lap": None, "pb": None if pb is None else pb.as_dict(), "is_pb": False, "pb_copy": False,
        "same_conditions": True, "conditions_sentence": None, "clock": None, "pb_time_s": None,
        "clock_note": None, "summary": {}, "rows": [], "ranked": [], "domain_m": None, "note": None,
        "table_from": None, "caveat": None, "pb_trace_from": None,
        "withheld": False, "total_note": None,
    }
    if pb is None or not isinstance(report, dict):
        return answer
    reference = report.get("reference_lap")
    chosen = int(lap) if lap is not None else (int(reference) if reference is not None else None)
    answer["lap"] = chosen
    if chosen is None:
        return _empty(answer, "this drive has no reference lap, so there is nothing to measure "
                              "against the PB")
    paths = Path(folder) if folder is not None else _folder_of(report)
    if not str(report.get("session_id") or "").strip() and folder is None:
        return _empty(answer, "the report does not say which session folder it is, so the lap cannot "
                              "be measured")
    same_drive, copy_window = _pb_drive(report, pb, paths)
    answer["is_pb"] = same_drive and chosen == int(pb.lap)
    answer["pb_copy"] = answer["is_pb"] and copy_window
    row = next((item for item in report.get("laps") or []
                if isinstance(item, dict) and int(item.get("number") or 0) == chosen), None)
    if row is None:
        missing = next((item for item in report.get("missing") or []
                        if isinstance(item, dict) and int(item.get("number") or 0) == chosen), None)
        return _empty(answer, (missing or {}).get("not_a_lap") or MISSING_ROW)
    conditions = dict(row.get("conditions") or {})
    answer["same_conditions"] = condition_key(conditions) == pb.condition_key
    if not answer["same_conditions"]:
        answer["conditions_sentence"] = conditions_sentence(pb, conditions)
    # G42: on a copy of the record's drive the corners and the total are measured against this
    # window's own recording of the PB lap, so this is the clock `pb_gaps` prices the same lap on
    answer["clock"], answer["pb_time_s"], answer["clock_note"] = _pb_clock(
        report, pb, window_copy=copy_window)
    if str(row.get("type") or "") != "timed":
        # the Report's own refusal, word for word: a pit lap includes the pit lane, which no flying
        # lap has, so its corners are not a comparison
        return _empty(answer, "an out- or in-lap is not compared corner by corner: it includes the "
                              "pit lane, which no flying lap has")
    if row.get("not_a_lap"):
        # G40c: a lap the Report shows but does not compare (a stall inside it, a recording that
        # jumped) keeps its own gap withheld — `laps.classify.delta_to_best` decides that, and this
        # function does not overrule it. A page that wants the corner breakdown anyway says why
        # beside it, so the number is never printed without its caveat.
        if not uncharted:
            return _empty(answer, str(row["not_a_lap"]))
        answer["caveat"] = str(row["not_a_lap"])
    if not Path(paths).is_dir():
        return _empty(answer, "the session folder is not on disk, so the lap cannot be measured")
    key = ("rows",) + _pb_key(pb) + (chosen, int(limit), str(table_from), bool(uncharted),
                                     _folder_stamp(Path(paths)))
    hit, cached = _cached(_ANSWERS, key)
    if hit:
        return cached
    table = _corner_table(report, Path(paths))
    if table is not None and table[0]:
        answer["table_from"] = "reference"
    elif str(table_from) == "lap":
        # G40c: the drive's own reference lap supplies no corner table (it has no reference at all,
        # or none to find corners on), and the lap on screen does. The windows are found on **that**
        # lap by the same detector, so the rows still line up with the Report's rows one for one.
        table = _corner_table_on(report, Path(paths), chosen)
        if table is not None and table[0]:
            answer["table_from"] = "lap"
    if table is None or not table[0]:
        return _empty(answer, "this drive has no reference lap with corners, so there is no corner "
                              "table to measure the PB against")
    trace = _trace(Path(paths), chosen)
    if trace is None:
        return _empty(answer, f"no lap file is on disk for lap {chosen}, so nothing is compared for it")
    pb_trace, pb_trace_folder = _pb_trace(pb, window=Path(paths) if copy_window else None)
    if pb_trace is None:
        return _empty(answer, "the PB lap's own file is not on disk, so the corners cannot be "
                              "measured against it")
    # which recording the corners were measured against: this window's own copy of the PB lap when
    # the drive was recorded twice, and the record's otherwise (G42)
    answer["pb_trace_from"] = ("this window" if copy_window and pb_trace_folder is not None
                               and Path(pb_trace_folder) == Path(paths) else "the record")
    corners, labels, places = table
    try:
        comparison = timeloss.compare(pb_trace, trace, corners=corners)
    except Exception:                            # two laps of two tracks cannot be subtracted
        return _empty(answer, "the PB lap and this lap could not be measured against each other")
    by_window = {int(window.number): index for index, window in enumerate(corners)}
    rows: list[dict[str, Any]] = []
    for corner in comparison.corners:
        index = by_window.get(int(corner.number))
        label = labels[index] if index is not None and index < len(labels) else None
        place = places[index] if index is not None and index < len(places) else None
        one = _corner_row(corner, report.get("sections") or [], label, place)
        one["lost_s"] = _lost(one)
        one["sentence"] = _sentence(one)
        rows.append(one)
    rows.sort(key=lambda item: -float(item["lost_s"]))
    additivity = comparison.additivity()
    # the Report's own four numbers, summed over the same partition: `build_report` sums the
    # *unrounded* losses and rounds once, so summing the rounded rows here would drift by the
    # rounding of 73 values (4 ms measured on the Nordschleife) and the two summaries would disagree
    answer["summary"] = {
        "total_s": round(float(comparison.total_delta_s), 3),
        "corners_s": round(sum(float(corner.time_lost_s) for corner in comparison.corners), 3),
        "between_s": round(sum(float(corner.carry_lost_s) for corner in comparison.corners)
                           + float(comparison.head_s or 0.0) + float(comparison.tail_s or 0.0), 3),
        "residual_s": round(float(additivity.get("residual_partition_s") or 0.0), 6),
    }
    answer["rows"] = rows
    answer["ranked"] = rows[:max(0, int(limit))]
    answer["domain_m"] = [round(comparison.delta.distance_m[0], 1),
                          round(comparison.delta.distance_m[-1], 1)]
    # G42: the corner rows are differences inside this one lap and stand on their own; the lap's
    # **total** against the all-time best is the claim `pb_gaps` withholds when the record's own
    # window does not show the gain, so it is withheld here too — one page may not print `—` in the
    # table and "the lap is 0.38 s quicker than the all-time best" in the waterfall.
    withheld = _withheld(report, pb, Path(paths), chosen) if copy_window else None
    if withheld:
        answer["withheld"] = True
        answer["total_note"] = COPY_BEAT_CELL
        answer["summary"]["total_s"] = None
    if not rows:
        answer["note"] = ("none of this drive's corners falls inside the distance both laps cover, "
                          "so there is no corner to show")
    elif comparison.unsupported:
        # a SimHub copy has no x/z: the line offset cannot be measured, and the page is told
        answer["note"] = "; ".join(str(item) for item in comparison.unsupported)
    return _remember(_ANSWERS, key, answer)
