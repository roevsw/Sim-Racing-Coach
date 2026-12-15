"""One session's analysis, as the page and the API serve it.

The shape follows CONTRACT §7 (`CornerReport`, `ZoneReport`, `Finding`) flattened into JSON. Three
rules from the specification drive the design:

* **Mistake laps are shown, never hidden.** Every lap appears with its type, validity and delta; an
  invalid lap keeps its time and carries the flags that explain it.
* **Nothing is claimed that the data cannot support.** A missing channel, an old file without a track
  length, a lap too short to compare: each is a `note` in the report, not a zero.
* **The corner table must add up.** The partition comes from `analysis.timeloss`, whose per-corner
  losses telescope to the lap delta by construction (see its `additivity`), so the page can never show
  a list of corners that does not explain the time.

`build_report()` is deliberately tolerant: the corner/time-loss module is optional at import time, so
a fresh clone — or an absurd session — still renders its laps.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core import memory
from core.csvio import clear_raw_cache, read_raw_stream
from core.session import lap_length_m, read_json

SESSION_JSON = "session.json"
RAW_CSV = "raw.csv.gz"

#: G8 leftover (rig check 2026-11-30 §1): **what a page says about a lap file it could not read.**
#: The Report used to paste the reader's exception into the lap table —
#: `— unreadable — could not be read — EmptyLap: D:\sim-coach\sessions\…\lap_011.csv: fewer than 3
#: usable rows after the monotone cut` — three fragments of one fact, ending in a path the driver
#: cannot use on a machine that is not their own, and an exception class the driver cannot read. The fact
#: itself the driver must have: the lap has no rows, so nothing is compared for it. That is said once, in
#: their terms; the exception stays in `unreadable[].error` as evidence for diagnosis, never
#: on a page.
UNREADABLE_SENTENCE = "the file holds no usable rows"
#: the same fact where it follows the lap's own sentence in the "what happened" column
UNREADABLE_ROW_SENTENCE = UNREADABLE_SENTENCE + ", so nothing is compared for it"


@dataclass
class _RecordAnswer:
    """The record copy's answer for **one lap of a copy**: what it says, and where it comes from.

    G45, rig 2026-12-03 (H1): one drive is one native and one SimHub recording, and the native copy is
    the record (`laps.pb.one_copy`). The 19:01 SimHub folder's Report called lap 5 invalid although
    the native lap 15 — the same physical lap — is valid, and stated no weather although the native
    recording states dry, because it answered from its own window alone. This carries the record's own
    answer across, with the lap it is about, so the page can say where its answers came from.
    """

    #: `laps.classify.StatedLap` — the record's one answer, renumbered to this window's lap
    stated: Any
    #: the folder that holds the record, and the lap there that is this lap
    session_id: str
    lap: int
    #: the record's conditions for that lap (its `session.json` entry)
    conditions: dict[str, Any]


def _record_answers(folder: Path) -> dict[int, _RecordAnswer]:
    """The record copy's answer per lap of `folder`, when `folder` is a copy of a drive — else `{}`.

    `laps.pb.record_answers` is the rule — the same one `core.session.summary` folds into History's
    per-lap answers (`one_copy`'s rule, asked about one folder): a native folder, or a drive with no
    native copy on disk, answers `{}` and this page reads exactly what it read before. For a copy the
    pairing's own laps say which lap here is which lap there (G53: the SimHub window restarted at 19:01
    numbers its laps from 1, and the pairing matched its laps 2–6 with native laps 12–16 — its lap 1
    and its lap 7 are its own and nothing is claimed for them) — and the record's lean read (already
    cached per folder) is the answer for each mapped lap. Nothing is read twice and nothing is
    guessed: a lap the record does not hold, or one the pairing did not match, keeps its own answer.

    Both consumers are here so no page can make half the rule: `read_report` hands `stated` to the
    lap table and to the traces before the reference is chosen, and `conditions` to the recorded lap
    entries, so the Report's validity, its ★/reference and its weather are the record's. The *type* is
    not among them (G53): it is a measurement of the window's own rows and stays that window's.
    """
    from core.session import list_session_folders
    from laps import pb as laps_pb
    from laps.classify import StatedLap

    try:
        rows = laps_pb.record_answers(folder, folders=list_session_folders(Path(folder).parent))
    except Exception:                  # a page never dies for the other window (rig D1)
        return {}
    out: dict[int, _RecordAnswer] = {}
    for number, row in rows.items():
        time_s = row.get("time_s")
        out[number] = _RecordAnswer(
            stated=StatedLap(number=number, type=str(row.get("type") or "timed"),
                             valid=bool(row.get("valid")), usable=bool(row.get("usable")),
                             time_s=float(time_s) if isinstance(time_s, (int, float)) else None,
                             readable=bool(row.get("readable", True)),
                             possible=bool(row.get("possible", True)),
                             whole=bool(row.get("whole", True)),
                             coverage=row.get("coverage"), why_not=row.get("why_not"),
                             reason=row.get("reason"),
                             validity_text=str(row.get("validity_text") or "valid"),
                             # G45: the record **states** the game's verdict for the laps it
                             # answers, so the copy's sentence is a known one again
                             validity_known=bool(row.get("validity_known", True))),
            session_id=str(row.get("record_session_id") or ""),
            lap=int(row.get("record_lap") or 0),
            conditions=dict(row.get("conditions") or {}))
    return out


def _with_record(answers: dict[int, Any], record: dict[int, _RecordAnswer]) -> dict[int, Any]:
    """`answers` with a copy's laps answered by the record of its drive (G45, rig H1).

    **Only laps this folder already has** (G53, rig §2 A): the record's answer replaces one row and
    never adds one. The 16:04 window's Report printed **17 rows for 14 laps** because the native
    recording's laps 15–17 were written into a table of the window's 14, and a page that lists laps
    the drive does not have is worse than one that states a lap its own way.
    """
    for number, item in record.items():
        if number in answers:
            answers[number] = item.stated
    return answers


def _record_note(record: dict[int, _RecordAnswer]) -> str | None:
    """One sentence saying where this page's validity and weather came from, or `None`.

    The sentence names **the laps the record may answer and no others** (G53, rig §2 A). It used to
    read "lap 1 here is lap 11 there" for the 19:01 window, whose pairing matched native laps 12–16
    with its own laps 2–6: the out-lap the page called lap 1 is not native lap 11, and two more
    windows carried a sentence about laps they were no longer answering. A copy whose record answers
    some of its laps says exactly that, and says which laps keep their own answer.
    """
    if not record:
        return None
    pairs = sorted(record.items())
    numbers = [number for number, _item in pairs]
    theirs = [item.lap for _number, item in pairs]
    if len(pairs) == 1:
        span = f"lap {numbers[0]} here is lap {theirs[0]} there"
    elif numbers == list(range(numbers[0], numbers[-1] + 1)) \
            and theirs == list(range(theirs[0], theirs[-1] + 1)):
        span = f"laps {numbers[0]}–{numbers[-1]} here are laps {theirs[0]}–{theirs[-1]} there"
    else:
        span = (f"laps {', '.join(str(number) for number in numbers)} here are laps "
                f"{', '.join(str(number) for number in theirs)} there")
    item = pairs[0][1]
    return (f"this folder is a second recording of a drive whose native copy is {item.session_id} "
            f"({span}), so the validity and the conditions of those laps below are that native "
            f"recording's; every other lap keeps this window's own answer")


def _says_no_rows(sentence: str | None) -> bool:
    """Does the lap's own sentence already say that it has no rows to compare?

    `laps.classify.stated_lap` gives a lap with nothing to read one sentence — "no rows on disk for
    this lap: the recorded verdict is reported and nothing is compared" — and the Report's file
    sentence says the same fact in its own words. Printing both, one after the other, is the
    two-fragment defect this release removes, so the file's sentence is added only when the answer's
    sentence is about something else (the physical floor, a stall) and left out when it already
    carries the rows. Measured on the old SimHub folder: laps 1–9 (no file at all) say it once in
    the answer's words, laps 11, 13, 14 (a file with no usable rows) in the file's.
    """
    text = str(sentence or "").lower()
    return "rows on disk" in text or UNREADABLE_SENTENCE in text


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def reference_lap(laps: list[dict]) -> dict | None:
    """The best valid timed lap — what every other lap is measured against (CONTRACT §6)."""
    timed = [lap for lap in laps
             if lap.get("type") == "timed" and lap.get("valid") and _number(lap.get("time_s"))]
    return min(timed, key=lambda lap: float(lap["time_s"])) if timed else None


def best_lap_number(report: dict) -> int | None:
    """The lap the page may mark with the ★ — the reference, **while it is a valid timed lap** (G25).

    Two questions, and they are not the same one. `reference_lap` answers "what is every other lap
    measured against": on a session whose only lap is the out-lap out of the pits it answers with
    that out-lap, because there is nothing else to compare with and a report with no reference has
    nothing to draw. The ★ answers "this is the lap to chase", and a lap that left the pit lane is
    not that lap.

    The rig read the difference on the SimHub Report while a session was being recorded: lap 1, an
    invalid out-lap of 482.016 s, carried the ★ *because it was the only lap*. So the mark is given
    only when the lap's own row — which `laps.authority` fills with the reader's answer, not with
    `session.json`'s claim — says `timed` **and** valid. Until such a lap exists the ★ is empty; the
    moment one arrives the ★ lands on it, because `reference_lap` already prefers a valid timed lap.
    """
    number = report.get("reference_lap")
    if number is None:
        return None
    for lap in list(report.get("laps") or []) + list(report.get("missing") or []):
        if lap.get("number") == number:
            return int(number) if lap.get("type") == "timed" and lap.get("valid") else None
    return None


def _row_count(path: Path) -> int | None:
    """Data rows in a lap file, header excluded — cheap, and asked for only when one cannot be read."""
    # LOCAL FIX L38 (rig 2026-12-10): a binary lap record is not text. Counting its line breaks
    # printed a number that means nothing — the rig's 10:51 drive said "8 rows in the file" for a
    # lap of 65 rows, 01:54 said 11 for 149, 19:13 said 61 for 26 — and it is why the converter
    # refused 11 old drives ("165 rows" would have read "9 rows"). A record states its own rows.
    try:
        from laps import columns as lap_columns

        if lap_columns.is_record(path):
            return int(lap_columns.load_record(path, ("t_s",)).rows)
    except Exception:                      # a record that cannot be opened has no count to print
        return None
    try:
        with Path(path).open("r", encoding="utf-8", errors="replace") as handle:
            return max(0, sum(1 for _ in handle) - 1)
    except OSError:
        return None


def lap_table(laps: list[dict], answers: dict[int, Any] | None = None) -> list[dict]:
    """Every lap with its delta to the reference; out/in laps carry no delta, they are not comparable.

    `answers` is `laps.authority.lap_answers`' one answer per lap (G16a). When it is there the row's
    **type, validity, validity sentence and why** come from it and from nowhere else — a Report that
    could not read the rows still states each lap the way History states it. This is the path a
    session with no readable lap file takes (`no complete lap to use as a reference`, `this session
    has no readable lap file yet`), and it used to copy `session.json`'s own claim: on the rig's 1512
    drive the folder's claim for lap 1 was `in` while the reader — and so History — said `out` (the
    lap began in the pit lane), so the two pages disagreed about a lap neither of them could read.
    """
    best = reference_lap(laps)
    best_time = _number(best.get("time_s")) if best else None
    out = []
    for lap in laps:
        number = lap.get("number")
        answer = (answers or {}).get(int(number or 0))
        time_s = _number(lap.get("time_s"))
        lap_type = answer.type if answer is not None else lap.get("type")
        timed = lap_type == "timed"
        out.append({
            "number": number,
            "type": lap_type,
            "valid": bool(answer.valid) if answer is not None else bool(lap.get("valid")),
            #: G16a: the validity column's sentence, exactly as History prints it
            "validity_text": answer.validity_text if answer is not None else None,
            #: G16a: the one sentence why this lap is not a normal flying lap
            "why_not": answer.why_not if answer is not None else None,
            "time_s": time_s,
            # G7: same shape as the analysed table, so a page that reads these keys never has to
            # ask twice. Without the lap files there is no driven clock and no coverage to measure.
            "time_source": "session.json" if time_s is not None else None,
            "session_time_s": time_s,
            "driven_s": None,
            "coverage": (answer.coverage if answer is not None else None),
            "conditions": lap.get("conditions") or {},
            "delta_s": (round(time_s - best_time, 3)
                        if time_s is not None and best_time is not None and timed else None),
            "reference": bool(best is not None and lap is best),
        })
    return out


#: A gap this long inside one lap is not driving: the car sat in a menu or the recording stalled.
#: Measured on the 16:03 drive, lap 8 contains a 3,889 s gap and the file calls it a 4,410 s lap.
STALL_S = 120.0


def _stalled_seconds(trace) -> float | None:
    """The longest single gap in the lap's recorded clock, when it is long enough to not be driving."""
    times = list(getattr(trace, "t_recorded", []) or [])
    if len(times) < 2:
        return None
    biggest = max((b - a) for a, b in zip(times, times[1:]))
    return round(biggest, 1) if biggest > STALL_S else None


def _crash_label(entry: dict) -> str:
    """`invalid – crashed at Villeneuve`: the sentence the validity column prints for a crash (G8b).

    The corner the crash is charged to comes from `analysis.crash` (`Impact.corner`, with the apex
    and the impact's own metre in its evidence, so the label never invents a place); a lap on a
    track with no name table — or a crash the corner detector could not place — says the distance
    instead, and one with neither says only what is proved.
    """
    crashes = entry.get("crashes") or []
    first = crashes[0] if crashes and isinstance(crashes[0], dict) else {}
    corner = first.get("corner")
    if corner:
        return f"invalid – crashed at {corner}"
    impact = first.get("impact_m")
    if isinstance(impact, (int, float)):
        return f"invalid – crashed at {float(impact):.0f} m"
    return "invalid – crashed"


def apply_crash_labels(report: dict) -> dict[int, dict]:
    """Let the crash the analysis found speak for the lap: `reason`, `reason_label`, `reason_detail`.

    Three measured cases, two rules — the difference is **whether the game accepted the lap** (G28):

    * **the game threw the lap away** (a folder written before the classifier existed, rig E3, or
      `game_invalid`, FIX-LIST G8b): the crash explains *why*. With no reason on file the crash fills
      it in — the page said `invalid` and nothing more about the lap the driver crashed on; with
      `game_invalid` the **key** stays `game_invalid` (it is the classifier's conclusion and what
      `analysis.series` groups by) and the sentence names the crash (`invalid – crashed at
      Villeneuve`), with the game's own wording kept in `reason_detail`. A lap with any other reason
      (a pit entry, a restart, a pause) is left alone: those say more about the lap than "it hit
      something", and replacing them would lose the pit lane or the restart.
    * **the game accepted the lap** (G28, the driver's 2026-12-01 report): the inference is an
      **explanation and not a verdict**. It is written to `impact`/`state_text`
      (`laps.classify.IMPACT_TEXT`, the one sentence every page prints) and *never* to `reason` —
      writing `crashed` there is what made the ★ best lap of their Sebring drive read `8 ★ crashed` on
      Graphs and `valid` in the Report. `valid`, `validity_text` and the Report's validity column are
      untouched, and the corner and the sentence stay in `reason_detail` (and in the Report's own
      "crashed: lap N — …" note) so the impact is still shown and still explained.

    Returns `{lap number: per-lap entry}` for the laps it looked at, so the caller can also print the
    crash sentences.
    """
    crashes = {entry.get("number"): entry for entry in report.get("per_lap") or []
               if entry.get("crashed")}
    for lap in report.get("laps") or []:
        entry = crashes.get(lap.get("number"))
        if entry is None:
            continue
        if _accepted(lap):
            from laps.classify import detail_of, lap_kind, state_sentence

            lap["impact"] = True
            lap["reason_source"] = "analysis/crash.py"
            lap["reason_detail"] = {"crash": (entry.get("crashes") or [{}])[0],
                                    "why": entry.get("why")}
            # G28: the sentence is *composed*, never replaced — the lap keeps the kind it had
            # (`in-lap`, `out-lap (pit exit)`) and the detail its own rows carry, and the impact is
            # said beside them (`in-lap; hit something, lap still valid`). The review's ruling on the
            # first form of this fix: the driver's pit-lane vocabulary may not disappear from a page.
            lap["state_text"] = state_sentence(
                str(lap.get("validity_text") or "valid"), True, True,
                lap_kind(lap.get("type"), lap.get("reason")), detail_of(lap.get("why_not")),
                known=bool(lap.get("validity_known", True)))
            continue
        if lap.get("reason") is None:
            lap["reason"] = "crashed"
            lap["reason_source"] = "analysis/crash.py"
            lap["reason_label"] = _crash_label(entry)
        elif lap.get("reason") == "game_invalid":
            kept = lap.get("reason_label") or "invalid – the game invalidated this lap"
            lap["reason_detail"] = {"game_invalid": kept,
                                    "crash": (entry.get("crashes") or [{}])[0],
                                    "why": entry.get("why")}
            lap["reason_source"] = "analysis/crash.py"
            lap["reason_label"] = _crash_label(entry)
    return crashes


def _accepted(lap: dict) -> bool:
    """Did the game (and the reader) accept this lap? The question G28 turns on.

    `valid` is the answer's own field; `validity_text` is checked too because it is what every page
    prints, and a lap whose validity cell does not read `valid` is one the crash may explain rather
    than one it must be kept off.

    `validity not known` counts as accepted **for this question** (G45): nothing on file threw the lap
    away, so the inference is an explanation here too and must not be written into the lap's validity.
    Whether the game accepted it is not known, and the sentence says exactly that rather than
    `lap still valid` (`laps.classify.IMPACT_UNKNOWN_TEXT`).
    """
    from laps.classify import VALIDITY_NOT_KNOWN

    if not lap.get("valid"):
        return False
    return str(lap.get("validity_text") or "valid") in ("valid", VALIDITY_NOT_KNOWN)


def _not_lap_reason(trace, complete: bool) -> str | None:
    """Why this lap is shown but not compared: it is not a lap time the driver can chase.

    Three measured cases on the 16:03 drive: a lap the recording sat still inside (lap 8, a 3,889 s
    gap), a lap the recording jumped inside because the driver restarted (lap 7 lost 9,142 of its
    28,783 rows to the cut), and a partial lap at either end of the session.

    **The jump needs evidence (G7, 2026-11-30).** "The recording jumped" is a claim that the car was
    somewhere else, or that the recording lost the place it was — and it takes one of three findings:
    a **change of place** (`trace.cut_rows`, `place_change_cut`); **stale samples taken while the car
    was driving** (`trace.moved_rows` less `cut_rows`); or a **forward step the car's speed does not
    account for** (`trace.jump_forward`, `is_forward_jump`). What is *not* evidence is the car
    standing still: Imola native lap 5 stood at 1 753 m for 13.4 s with its position drifting back a
    millimetre per row, 1,070 samples were left out of the distance axis for it, and the page told the
    driver "the recording jumped inside this lap (1 070 rows dropped, probably a restart)" about a lap
    in which every forward step is what the car drove — the 45.19 m hole at 1 955.1 m is 0.956 s at
    165 km/h, 1.03 of what the speed allows (`is_dropped_frame`). A *frame* the recorder lost is not a
    jump, and nothing may be cut for it; and a car standing still is not the recording's fault.
    """
    if not complete:
        return "not a full lap"
    stalled = _stalled_seconds(trace)
    if stalled:
        return f"the recording stood still for {stalled:.0f} s inside this lap"
    rows = len(getattr(trace, "t", []) or [])
    dropped = int(getattr(trace, "dropped_rows", 0) or 0)
    #: a trace built before `cut_rows` existed has no better answer than all its dropped rows
    cut = int(getattr(trace, "cut_rows", dropped) or 0)
    if rows and cut > max(200, 0.05 * (rows + dropped)):
        return f"the recording jumped inside this lap ({dropped} rows dropped, probably a restart)"
    jump = getattr(trace, "jump_forward", None)
    if jump is not None:
        return (f"the recording jumped forward inside this lap "
                f"({jump.covered_m:.0f} m in {jump.elapsed_s:.2f} s at {jump.speed_kmh:.0f} km/h)")
    return None


def _lap_file(folder: Path, number: int) -> Path:
    """The file a lap **is** — its record (`lap_NNN.colz`) or, on an old drive, its text CSV (G55).

    A drive recorded by v0.3.24 keeps no text at all, and a converted drive keeps none either; naming
    `lap_NNN.csv` by hand made the mistake check and the corner table silently disappear on both.
    """
    from laps import columns

    return columns.lap_file_of(Path(folder) / "laps" / f"lap_{int(number):03d}.csv")


def _optional(name: str):
    """Import a module the build may not carry; None means "not installed", not "failed"."""
    try:
        return __import__(f"analysis.{name}", fromlist=["*"])
    except ImportError:
        return None


# ----------------------------------------------------------------------------------- what happened
#: Below this a finding does not explain any time. CONTRACT §7 lets the per-corner values miss the
#: lap delta by 0.02 s, so 0.02 s is the *resolution* of the accounting, not a taste threshold: a
#: finding smaller than it cannot be told from the arithmetic.
COST_EPS_S = 0.02

#: high first among findings that cost the same (a dead heat is broken by how sure the detector is)
_CONFIDENCE_RANK = {"high": 2, "medium": 1, "low": 0}


def rank_flags(flags: list[dict], *, limit: int | None = None) -> list[dict]:
    """What happened on a lap, worst first — the driver's E4.

    The detectors emit in *distance* order, which is right for drawing the lap and wrong for reading
    it: on lap 7 of the 2026-11-29 crash drive the page showed three findings of no consequence and
    `+43 more`, while the two that cost 160 s and 4.8 s sat at the bottom of the list. Every finding
    already carries `cost_s` — the same time value the corner table adds up (`analysis.mistakes`
    measures it between the same distances on both laps) — so the list is ordered by it.

    A `line_offset` is shown only when it costs time. A line 3.4 m outside the clean lap's, recovered
    inside the same corner, is the shape of that corner, not an incident; the rig's own rule is
    "show a line offset only where it costs time". Other kinds are kept even at zero cost, because
    they are incidents (a lock-up, a spin) whose proof is not a time difference.
    """
    def worth_showing(flag: dict) -> bool:
        if str(flag.get("kind") or "") != "line_offset":
            return True
        cost = flag.get("cost_s")
        # "only where it costs time": a line that gained time (`cost_s < 0`) is not an incident
        # either — it is a line worth copying, and the corner table already credits it
        return cost is not None and float(cost) > COST_EPS_S

    def order(flag: dict) -> tuple[float, int, float]:
        cost = flag.get("cost_s")
        return (-(float(cost) if cost is not None else 0.0),
                -_CONFIDENCE_RANK.get(str(flag.get("confidence") or ""), 0),
                float(flag.get("distance_m") or 0.0))

    ranked = sorted((flag for flag in flags if worth_showing(flag)), key=order)
    return ranked if limit is None else ranked[:limit]


def _load_stream(folder: Path):
    """`raw.csv.gz` read once for the whole build: the rows, and where decoding stopped (rig F1).

    The page, the section detector and `laps.read.classify_folder` all want the same rows, and each
    of them used to inflate and parse the stream again; on a 44 MB damaged file that is two
    inflations and no warning either time. The parse is now memoised by `core.csvio.read_raw_stream`
    on the file's own identity (mtime and size), so a stream still being written is re-read and a
    finished one is parsed once — measured on the Monza drive, 430 MB of row dicts not held twice.
    """
    path = Path(folder) / RAW_CSV
    try:
        path.stat()
    except OSError:
        return None
    try:
        return read_raw_stream(path, strict=False, cache=True)
    except (OSError, EOFError, ValueError):
        return None


def _load_rows(folder: Path) -> list[dict]:
    """The drive's rows on one clock: the stream when it has one, else the laps it was recorded as.

    The section detector below is the last reader that still required a stream. A drive this build
    recorded — and every drive `ingest.convert` converted — has no `raw.csv.gz`, so this answered an
    empty list and the Report's corner table lost its section column (`S02` and every other label),
    while the corners themselves survived (they come from the lap's own facts). The conversion's page
    proof found it: the rig's own 11:34 drive, converted, printed `T4 1256 m …` where it had printed
    `T4 S02 1256 m …`.
    """
    stream = _load_stream(folder)
    if stream is not None:
        return list(stream.rows)
    from laps import read as lap_read

    try:
        # LOCAL FIX L47: the section detector reads a record drive's rows as columns
        columns = lap_read.all_rows_columns(folder)
        return columns if columns is not None else lap_read.all_rows(folder)
    except Exception:                          # a drive that cannot be read has no sections either
        return []


def _read_reasons(folder: Path, recorded: dict[int, str | None]) -> tuple[dict, dict]:
    """Why each lap is invalid, for a folder that was written before the classifier existed (E3).

    `session.json` carries `reason` only because a recorder put it there, and the 2026-11-29 16:03
    folder predates that: every lap's reason is null, so the page could say `invalid` and nothing
    more about the lap the driver crashed on. `laps.read.classify_folder` reads the folder — the
    unlatched stream where the game's verdict flips, and the lap files where it does not reach —
    and this is the only place the report needs from it.

    **Additive, never destructive**: a reason the recording already carries is never replaced by
    silence, and a lap the reader could not explain keeps whatever `session.json` said. The read is
    cached by `laps.read` on the folder's own identity, so a second render costs nothing.
    """
    facts = _read_folder_facts(folder, recorded)
    return facts.reasons, facts.labels


@dataclass
class FolderFacts:
    """What a read of the folder adds to what its `session.json` says, per recorded lap number.

    Everything here is *additive* in the sense §2 R2 gives the word: `reasons`/`labels` only fill
    in what the file leaves out, `types` only says `out`/`in` where the file says `timed`, and
    `validity` can only take a lap out of the comparable set, never put one in (C2, G4).
    """

    reasons: dict[int, str] = field(default_factory=dict)
    labels: dict[int, str] = field(default_factory=dict)
    #: the reader's own `FolderVerdicts`, kept so `laps.authority.lap_answers` can be asked with the
    #: read the Report already paid for instead of reading the folder a second time (G16a)
    verdicts: Any = None
    types: dict[int, str] = field(default_factory=dict)
    validity: dict[int, bool] = field(default_factory=dict)
    #: G8a: the laps whose *first rows* are in the pit lane at pit-lane speed (the classifier's
    #: `pit_start` evidence). Their type is `out` however much of the track their rows cover: a
    #: recording that opened in the box and stopped 1 562 m later is the out-lap that did not
    #: finish, not an in-lap — the coverage is the `not_a_lap` column's business.
    pit_start: set[int] = field(default_factory=set)


def _read_folder_facts(folder: Path, recorded: dict[int, str | None]) -> FolderFacts:
    """`laps.read.classify_folder` folded into the four answers the report needs (E3, C2, G4)."""
    try:
        from laps.read import classify_folder
        verdicts = classify_folder(folder)
    except Exception:                      # an old build, or a folder mid-write: report what we have
        return FolderFacts(reasons={number: reason for number, reason in recorded.items()
                                    if reason is not None})
    facts = FolderFacts(reasons={number: reason for number, reason in recorded.items()
                                 if reason is not None}, verdicts=verdicts)
    for verdict in verdicts.verdicts:
        # F3: `laps.read` reports the stream's *segments*, which a restart makes more numerous
        # than the laps `session.json` declares. A reason belongs to the recorded lap it was read
        # from, or the page prints the warm-up out-lap's reason on the lap after the one that
        # crashed.
        number = verdicts.recorded_number(verdict.number)
        facts.types.setdefault(number, verdict.type)
        facts.validity.setdefault(number, verdict.valid)
        if "pit_start" in (verdict.evidence or {}):
            facts.pit_start.add(number)
        if verdict.reason is None:
            continue
        if facts.reasons.get(number) is not None and facts.reasons[number] != verdict.reason:
            # the recording already says why, and says something else. A read can only ever add:
            # a lap file has its verdict latched onto every row (§16 N5) and a stream can be
            # missing, so nothing read here is allowed to overrule a reason that is already on
            # disk — nor to put a different sentence under it.
            continue
        facts.reasons[number] = verdict.reason
        if verdict.label:
            # the sentence is worth having even when the key was already there: a recording stores
            # `"reason": "paused"` and the number of seconds exists only here ("invalid – paused
            # (the recording stood still for 171 s)"), which is what the validity column prints.
            facts.labels[number] = verdict.label
    return facts


def _answer_entries(recorded: list[dict], traces) -> list[dict]:
    """The recording's own lap entries, plus one for every lap only the rows know about (G16a).

    `laps.authority.lap_answers` answers about the `session.json` entries it is given, because that
    is the list History prints. A folder whose `session.json` lists fewer laps than its lap files —
    an old SimHub folder, or a recording whose lap list was written before the last lap landed —
    would then leave the extra laps without an answer, and the Report would fall back to a rule of
    its own for exactly those laps. This builds an entry for them from the trace, so there is one
    answer per lap whatever wrote the folder.
    """
    entries = list(recorded)
    known = {int(lap.get("number") or 0) for lap in entries}
    for trace in traces:
        number = int(getattr(trace, "number", 0) or 0)
        if not number or number in known:
            continue
        entries.append({"number": number,
                        "time_s": getattr(trace, "lap_time_s", None),
                        "type": getattr(trace, "lap_type", None),
                        "valid": bool(getattr(trace, "valid", False))})
    return entries


def _lap_answers(folder: Path, facts: FolderFacts, recorded: list[dict],
                 length: float) -> dict[int, Any]:
    """The one answer per lap (G16a) from `laps.authority.lap_answers`, with the read already paid.

    `facts.verdicts` is the full read `_read_folder_facts` made; handing it to the authority means
    the folder is read once, and the answer the Report prints is the answer History prints. A caller
    without a verdict — a path that answers before it has read anything, like "no complete lap to use
    as a reference" — gets the authority's own read (`read=True`, History's cheaper one), never the
    recording's bare claim: that is how the Report came to print `in` for a lap History called `out`
    (the rig's 1512 drive). Never fatal (§12: `core`/`analysis` must run without `/laps`): a build
    without the module gets `{}` and the report keeps its own rows.
    """
    try:
        from laps.authority import lap_answers
    except Exception:                      # a build without /laps, or a broken import
        return {}
    verdicts = facts.verdicts
    if length <= 0 and verdicts is not None:
        length = float(getattr(verdicts, "observed_length_m", 0.0) or 0.0)
    try:
        return lap_answers(folder, verdicts=verdicts, read=True,
                           length=length, entries=recorded)
    except Exception:                      # one unreadable folder must never cost the page (rig D1)
        return {}


def apply_folder_facts(traces, facts: FolderFacts) -> dict[int, tuple[str, str]]:
    """Fold the reader's lap type and validity into the traces the report is built from (C2, G4).

    Two measured failures this closes, both on the 16:03 drive:

    * **a pit lap typed `timed`** (C2). `session.json` says `timed` for recorded laps 5, 6 and 8,
      which are the lap that entered the pit, the lap that left it after a 52.7 s stop, and the lap
      the car sat in the box for 3 940 s. `laps.read` types them `in`, `out`, `out`, and the page
      has to agree with the classifier — a pit lap is never a flying lap and never the reference.
    * **a lap the recording stood still inside, typed valid** (G4). The classifier denies it; the
      folder's `session.json` (written before the rule existed) still says `valid: true`, so the
      report would print `timed, valid` next to a 291 s lap.

    One-way on purpose: nothing here can turn a lap into `timed` or into `valid`. Returns the
    changes it made (`{number: (before, after)}`) so a test can see them without a page.
    """
    changes: dict[int, tuple[str, str]] = {}
    for trace in traces:
        number = getattr(trace, "number", None)
        if number is None:
            continue
        lap_type = facts.types.get(number)
        if lap_type in ("in", "out", "link") and getattr(trace, "lap_type", None) == "timed":
            trace.lap_type = lap_type
            changes[number] = ("timed", lap_type)
        if facts.validity.get(number) is False and getattr(trace, "valid", False):
            trace.valid = False
            changes.setdefault(number, ("valid", "invalid"))
    return changes


# ---------------------------------------------------------------------------------------- the words
def _differences(corner) -> list[str]:
    """What this lap did differently in the corner, from the measured channels only."""
    out: list[str] = []
    if corner.gear_at_apex is not None and corner.reference_gear_at_apex is not None:
        if corner.gear_at_apex == 0 and corner.reference_gear_at_apex != 0:
            out.append("in neutral at the apex")
        else:
            shift = corner.gear_at_apex - corner.reference_gear_at_apex
            if abs(shift) >= 1:
                out.append(f"{abs(shift)} gear{'s' if abs(shift) > 1 else ''} "
                           f"{'higher' if shift > 0 else 'lower'} at the apex")
    if corner.brake_point_m is not None and corner.reference_brake_point_m is not None:
        delta = corner.brake_point_m - corner.reference_brake_point_m
        if abs(delta) >= 5:
            out.append(f"brakes {abs(delta):.0f} m {'later' if delta > 0 else 'earlier'}")
    if corner.min_speed_kmh is not None and corner.reference_min_speed_kmh is not None:
        delta = corner.min_speed_kmh - corner.reference_min_speed_kmh
        if abs(delta) >= 3:
            out.append(f"apex {abs(delta):.0f} km/h {'faster' if delta > 0 else 'slower'}")
    if corner.exit_speed_kmh is not None and corner.reference_exit_speed_kmh is not None:
        delta = corner.exit_speed_kmh - corner.reference_exit_speed_kmh
        if abs(delta) >= 3:
            out.append(f"exit {abs(delta):.0f} km/h {'faster' if delta > 0 else 'slower'}")
    if corner.throttle_pickup_m is None and corner.reference_throttle_pickup_m is not None:
        out.append("never got back on the throttle")
    return out


def _zones(corner) -> dict[str, dict]:
    """The three zones flattened for the page: brake, apex, exit (CONTRACT §7 `ZoneReport`).

    The time-loss module names the first zone `braking`, not `brake` — looking up the wrong key is
    why every brake point on the v0.3.0 page showed `—` while the sentence underneath said "brakes
    76 m earlier" (rig check D3). The braking *point* is a property of the corner, not of the zone
    (a late braker's pedal goes down inside the apex zone), so it is read from the corner.
    """
    brake = corner.zones.get("braking") or corner.zones.get("brake")
    apex = corner.zones.get("apex")
    exit_ = corner.zones.get("exit")
    brake_point = getattr(corner, "brake_point_m", None)
    if brake_point is None:
        brake_point = getattr(brake, "brake_point_m", None)
    return {
        "brake": {"brake_point_m": brake_point,
                  "peak_brake": getattr(brake, "peak_brake", None),
                  "time_lost_s": getattr(brake, "time_lost_s", None)},
        "apex": {"min_speed_kmh": getattr(apex, "min_speed_kmh", None),
                 "min_speed_at_m": getattr(apex, "min_speed_at_m", None),
                 "gear": getattr(apex, "gear_at_apex", None),
                 "time_lost_s": getattr(apex, "time_lost_s", None)},
        "exit": {"exit_speed_kmh": getattr(exit_, "exit_speed_kmh", None),
                 "throttle_pickup_m": getattr(exit_, "throttle_pickup_m", None),
                 "time_lost_s": getattr(exit_, "time_lost_s", None)},
    }


def _section_at(distance_m: float | None, sections: list[dict]) -> str | None:
    if distance_m is None:
        return None
    for section in sections:
        if section["start_m"] <= distance_m <= section["end_m"]:
            return section.get("section")
    return None


def _place_fields(place: dict | None, measured_apex: float) -> dict:
    """The distance a *name* stands for, next to the distance this lap *measured* (G2b(6)).

    `at_m` is the one distance to print beside a corner name: the corner-name table's own apex when
    the table has the corner, and the driven line's apex when it only has the surrounding section
    (a named stretch has a span but no apex of its own).  The measured apex stays in `apex_m`.
    """
    named_apex = None if place is None else place.get("apex_m")
    at_m = measured_apex if named_apex is None else named_apex
    return {
        "at_m": round(float(at_m), 1),
        "name_source": None if place is None else place.get("source"),
        "name_apex_m": None if named_apex is None else round(float(named_apex), 1),
        "name_from_m": None if place is None else round(float(place["from_m"]), 1),
        "name_to_m": None if place is None else round(float(place["to_m"]), 1),
    }


def _corner_row(corner, sections: list[dict] | None = None, label: str | None = None,
                place: dict | None = None) -> dict:
    """One corner of one lap, flattened for the page (CONTRACT §7 `CornerReport`).

    Two kinds of distance, and the page must print the right one.  `entry_m`/`apex_m`/`exit_m` are
    the *measured* window of this corner on this lap: where braking began, where the speed was
    lowest.  A *name* is a property of the track, not of the lap, and it means one place on the
    track — the corner-name table's own apex and span, carried in `at_m`, `name_apex_m`,
    `name_from_m`, `name_to_m` (see `_place_fields`).

    The rig compared the two and was right to (G2b(6)): the waterfall printed the window's entry,
    10,204 m, against the name `Kallenhard 1`, whose apex the table and the crash sentence put at
    10,501.9 m.  So: `at_m` beside a name, `entry_m`/`exit_m` when the window itself is drawn.
    """
    # the label is a corner name when the track is known (analysis/names.py), T<n> when it is not
    label = label or f"T{corner.number}"
    return {
        "id": corner.number,
        "label": label,
        "name": None if label == f"T{corner.number}" else label,
        "section": _section_at(corner.window.start_m, sections or []),
        "entry_m": corner.window.start_m,
        "apex_m": corner.window.apex_m,
        "exit_m": corner.window.end_m,
        **_place_fields(place, corner.window.apex_m),
        "time_lost_s": round(corner.time_lost_s, 3),
        "brake_point_m": corner.brake_point_m,
        "peak_brake": corner.peak_brake,
        "carry_lost_s": round(corner.carry_lost_s, 3),
        "min_speed_kmh": corner.min_speed_kmh,
        "zones": _zones(corner),
        "differences": _differences(corner),
    }


# ----------------------------------------------------------------------------------------- the report
def _shown_time(recorded_s, *, driven_s=None, paused_s=None, stalled_s=None, note=None):
    """`laps.classify.shown_lap_time` as `(time_s, source, pause_s, note)` — the one rule for the time.

    The number is the recorded lap time (G16b), and the sentence beside it says what the lap's rows
    add to it. The rule lives in `laps.classify` because History reads the same file without the rows
    (`core.session.summary` → `classify.stated_lap`); this wrapper only keeps a build without `/laps`
    alive, which is what `_read_folder_facts` above already does for type and validity. Such a build
    has no other answer than the recording's own claim, and it says nothing about the pause: a note
    is only worth printing when the sentence behind it was measured (§13 D2).
    """
    try:
        from laps.classify import shown_lap_time
    except ImportError:                     # a build without /laps: the recorded claim, and only it
        recorded = _number(recorded_s)
        if recorded is not None:
            return recorded, "session.json", None, None
        rows = _number(driven_s)
        return rows, (None if rows is None else "rows"), None, None
    shown = shown_lap_time(recorded_s, driven_s=driven_s, paused_s=paused_s,
                           stalled_s=stalled_s, note=note)
    return shown.time_s, shown.source, shown.pause_s, shown.note


def page_report(folder: str | Path, *, store: bool = True) -> dict[str, Any]:
    """The report a **page** prints: the drive's stored record, or `build_report` once and kept.

    Every page the driver opens asks for this report — the Report tab prints it, and the Graphs,
    Lines and Session tabs ask it for the lap table, the reference, the ★, the corners and the
    per-lap losses. It is a property of a drive that has finished being written: from then on
    nothing in it can change, and nothing in it comes from the game. So it is worked out once and
    kept beside the drive's own facts (`laps.facts.drive_path`), keyed on the size and mtime of
    `session.json`, of `raw.csv.gz` and of every lap file, plus the code that decided it.

    Two things this fixes, both measured on the rig (2026-12-03):

    * **a page no longer parses `raw.csv.gz`.** The stream was read into 364 MB of row dicts on
      every visit — twice per page, and never kept, because one stream is bigger than the whole
      256 MB cache budget. It is read when the record is built and never by a page.
    * **a page no longer reads twenty laps to draw one.** `laps.read.classify_folder`,
      `timeloss.load_session`, `mistakes.analyse`, the corner detector and `find_pauses` are all
      inside `read_report`, and all of them read lap files; the record holds their answers.

    A folder being recorded right now is never stored (`session.inprogress`): its report changes at
    every lap, and a record written mid-drive would be stale before it was read. It is answered and
    thrown away, exactly as before.

    **The record names the twin it used** (v0.3.35). A copy's answer contains the native recording's
    validity and weather (`laps.pb.record_answers`), so the record is not a statement about one folder:
    `write_drive` is given the folder `laps.pb.record_copy` paired this one with (`_twin_used`), and
    `laps.facts.drive_state` treats a record built in a pool that held a different number of native
    windows of the drive's car/track/layout as **not fresh** — redone by the sweep, never called wrong,
    and still served to a page (`allow_stale=True`) while the sweep runs.

    `store=False` is what a test asks for when it wants the build measured rather than the store.
    """
    folder = Path(folder)
    try:
        facts_mod = _facts_mod()
    except ImportError:                     # a build without /laps: the report is worked out, not kept
        return build_report(folder)
    stored = facts_mod.read_drive(folder)
    if stored is not None:
        return stored
    report = build_report(folder)
    # LOCAL FIX L26: a copy's record is not kept while a native window of its car/track/layout is
    # still being recorded — its twin may be that drive, and the record is kept once it has closed.
    if store and not _in_progress(folder) and not twin_recording(folder):
        facts_mod.write_drive(folder, report, twin=_twin_used(folder))
    return report


def twin_recording(folder: str | Path) -> str | None:
    """The native window of this copy's car and track that is **being recorded right now**, if one is.

    LOCAL FIX L26's other half, and the reason a copy can owe the sweep an answer at every pass
    without anything about the copy moving: while a native recording of the same car and track is
    open it may turn out to be this drive's twin, so `page_report` answers the copy and **keeps
    nothing** until that window closes. The folder's name is answered (not just yes/no) so the reason
    a person reads can say *which* one — `core.warm.redo_reason` and `tools/sweep_reasons.py`.

    The question is asked of the **index `laps.pb` pairs with** (`_window_indexes`, kept on the
    sessions directory's statistics), not of a `session.json` read of its own: one rule decides which
    window is a copy of which, and a copy the index does not hold (or a native drive, which is
    nobody's copy) is answered `None` at once.
    """
    from laps import pb

    try:
        folder = Path(folder)
        native, copies = pb._window_indexes(folder.parent)
        for identity, windows in copies.items():
            if folder in windows:
                for other in native.get(identity, ()):
                    if (Path(other) / "session.inprogress").exists():
                        return Path(other).name
                return None
        return None
    except Exception:                     # a folder that cannot be read is answered as before
        return None


def _twin_used(folder: str | Path) -> Path | None:
    """The native recording this folder's answer came from — the twin the record must name (v0.3.35).

    `laps.pb.record_copy` is the rule that decided the merge inside `build_report` (a copy's validity
    and weather are its drive's native recording's), asked about the one folder, so the name stored
    beside the answer cannot be a second opinion about which folder answered. `None` for a native
    drive, for a drive with no native window in its pool, and for a folder that cannot be read: then
    no twin was used.

    Cost: `pb.record_copy` asks for this folder's own summary and the pool's native index, both of
    which the build it follows has just read — and it is asked only where a record is being written
    (the sweep, or a page with nothing stored), never on a page that read one.
    """
    from core.session import list_session_folders
    from laps import pb

    try:
        found = pb.record_copy(Path(folder), folders=list_session_folders(Path(folder).parent))
    except Exception:                     # a page never dies for the other window (rig D1)
        return None
    return None if found is None else Path(found[0])


def _facts_mod():
    """`laps.facts`, imported where it is used: the report must build in an app folder without it."""
    from laps import facts as facts_mod

    return facts_mod


def _in_progress(folder: Path) -> bool:
    """Is a recorder still writing this folder? Then its report is not a finished drive's answer."""
    return (Path(folder) / "session.inprogress").exists()


def build_report(folder: str | Path) -> dict[str, Any]:
    """The whole report for one session folder, with the lap allowed to wear the ★ (G25).

    `read_report` is the report itself; this adds the one derived answer the pages must not each
    work out for themselves (`best_lap_number`), so the Report table, the tick boxes, the
    Graphs/Lines legend and the Session strip cannot disagree about where the ★ goes.
    """
    report = read_report(folder)
    report["best_lap"] = best_lap_number(report)
    return report


def read_report(folder: str | Path) -> dict[str, Any]:
    """The whole report for one session folder — **one ask** (2026-12-04).

    The build is pinned in `core.memory`: inside it nothing is evicted, because the parts of one
    report borrow from each other (the corner detector wants the same `raw.csv.gz` rows the lap
    verdicts read, and a trace read for one table is read again for another). Measured with the byte
    budget applied *between* those readers instead: the stream was parsed twice for one report
    (`tests/test_report_memory.py::test_the_stream_is_parsed_once_for_the_whole_report`), which is the
    fault the shared parse exists to prevent. When the build ends the budget applies as usual.
    """
    with memory.hold():
        return _read_report(folder)


def _read_report(folder: str | Path) -> dict[str, Any]:
    """Cheap fields first; heavy analysis only if present."""
    folder = Path(folder)
    meta = read_json(folder / SESSION_JSON)
    recorded = list(meta.get("laps") or [])
    # G45 (rig 2026-12-03 H1): a **copy** of a drive states the record's answers — validity, the type,
    # the validity sentence and the weather. It is asked here, once, before any page row or reference
    # is built, so the Report cannot read half the rule; `record` is `{}` for a native folder, for a
    # drive with no native copy, and for a folder that cannot be read.
    record = _record_answers(folder)
    for entry in recorded:
        item = record.get(int(entry.get("number") or 0))
        if item is not None and item.conditions:
            entry["conditions"] = dict(item.conditions)
    report: dict[str, Any] = {
        "session_id": folder.name,
        "game": meta.get("game"),
        "track": meta.get("track"),
        "layout": meta.get("layout"),
        "car": meta.get("car"),
        "car_class": meta.get("car_class"),
        "date_utc": meta.get("date_utc"),
        "track_length_m": _number(meta.get("track_length_m")),
        # only where the finish is not the start: how far a timed lap runs (`core.session.lap_length_m`)
        **({"lap_length_m": _number(meta["lap_length_m"])} if meta.get("lap_length_m") else {}),
        "laps": [],
        "reference_lap": None,
        "corners": [],
        "sections": [],
        "per_lap": [],
        "unreadable": [],
        #: G16a: the recorded laps no lap file/trace covers, with the one answer each (additive)
        "missing": [],
        "notes": [],
        #: G8 leftover: the raw exception text behind a note — kept here for diagnosis, and
        #: never printed on a page: an exception message can carry a path
        #: (`EmptyLap: D:\sim-coach\sessions\…\lap_011.csv: …`), which is no use to the driver.
        "errors": [],
        #: G3: the mistakes that happened on many laps, by corner name (`repeated_mistakes`)
        "repeated": [],
    }
    record_note = _record_note(record)
    if record_note:
        report["notes"].append(record_note)

    # rig F1: the stream's own health, before anything is computed from it. A short stream is never
    # asked how many laps the drive had — session.json and `laps/` are the truth for that, and every
    # lap row below comes from there.
    #
    # G20 (the Laguna Seca drive): `damaged` is "the writer is gone and the bytes are unfinished",
    # never "the writer is still appending". The reader decides it from the folder's
    # `session.inprogress` (`core.csvio.recording_now`), so a session that is being recorded right now
    # takes the branch below as a healthy stream and says nothing here — the note the driver read
    # while the car was still on track is the one this file would print for a killed recorder.
    stream = _load_stream(folder)
    if stream is not None:
        report["stream"] = stream.as_dict()
        if stream.damaged:
            report["notes"].append(
                f"{stream.sentence()} — {stream.detail()}. The laps below come from the recorded "
                f"lap list, not from the stream.")

    timeloss = _optional("timeloss")
    if timeloss is None:
        # G16a: even a build without the corner analysis states each lap the way History does —
        # `lap_table` asks `laps.authority.lap_answers` for the type, validity and sentence.
        report["laps"] = lap_table(recorded, _with_record(
            _lap_answers(folder, FolderFacts(), recorded, lap_length_m(report)), record))
        report["reference_lap"] = (reference_lap(recorded) or {}).get("number")
        report["notes"].append("the corner analysis is not installed in this build")
        return report

    bad_laps: list[str] = []
    unreadable: list[dict] = []
    try:
        _, traces = timeloss.load_session(folder)
    except Exception as exc:
        # rig D1: on the crash-and-restart drive one 10,841-row lap file made `load_session` raise and
        # the whole page showed nothing but that error, although the other laps were clean. Every lap
        # is now read on its own; the ones that cannot be read are named, the rest are analysed.
        traces = []
        from laps.columns import lap_files as _lap_files

        lap_paths = _lap_files(folder / "laps")
        recorded_by_number = {int(lap.get("number") or 0): lap for lap in recorded}
        for path in lap_paths:
            digits = "".join(char for char in path.stem if char.isdigit())
            number = int(digits) if digits else 0
            try:
                trace = timeloss.LapTrace.from_csv(
                    path, number=number, track_length_m=lap_length_m(report))
                # the individual path has no session.json next to it, so the type and validity that
                # only the file knows are folded back in here.
                traces.append(trace.with_summary(recorded_by_number.get(number, {})))
            except Exception as lap_exc:
                bad_laps.append(f"{path.name} ({type(lap_exc).__name__}: {lap_exc})")
                # kept per lap, not only inside one sentence, so the page can give the bad lap a row
                # of its own instead of leaving a hole in the table with no explanation in place
                unreadable.append({"number": number, "file": path.name,
                                   "error": f"{type(lap_exc).__name__}: {lap_exc}",
                                   "rows": _row_count(path),
                                   # G8 leftover: what the page says instead of `error` — the same
                                   # fact in the driver's words, with no path and no class name
                                   "sentence": UNREADABLE_SENTENCE})
        kind = type(exc).__name__
        if bad_laps:
            # the row count is the diagnosis: "10,841 rows and none with a distance" is a different
            # failure from "an empty file", and the rig quotes the number (rig item 1). G8 leftover:
            # the reader's exception (`EmptyLap: <path>: …`) and the file name stay out of this
            # sentence — it was printed here, path and all, on the old SimHub folder's Report, and
            # the driver reads laps by number. The file and the exception are in `unreadable`.
            report["notes"].append(
                f"{len(bad_laps)} lap file(s) could not be read, the rest are analysed: "
                + "; ".join(f"lap {item['number']} "
                            + (f"({item['rows']:,} rows in the file, none usable)"
                               if item.get("rows") else f"({UNREADABLE_SENTENCE})")
                            for item in unreadable))
        else:
            # G8 leftover: no path and no exception text on the page — the driver is told what the driver
            # can act on. The message (which may carry a path) goes to `errors`, which no page reads.
            report["errors"].append(f"{kind}: {exc}")
            report["notes"].append("the laps could not be read: the folder holds no lap file this "
                                   "app can compare")
    report["unreadable"] = unreadable
    if not traces:
        report["laps"] = lap_table(recorded, _with_record(
            _lap_answers(folder, FolderFacts(), recorded, lap_length_m(report)), record))
        report["reference_lap"] = (reference_lap(recorded) or {}).get("number")
        report["notes"].append("this session has no readable lap file yet")
        return report

    # C2/G4: the reader's lap type and validity, before anything chooses a reference. A pit lap
    # (typed `timed` in a session.json written before the pit lane was classified) must not become
    # the reference, and a lap the recording stood still inside is not a lap time at all.
    facts = _read_folder_facts(
        folder, {int(lap.get("number") or 0): lap.get("reason") for lap in recorded})
    apply_folder_facts(traces, facts)
    # G45 (rig 2026-12-03 H1): a copy's lap is answered by the **record** of its drive, and that
    # includes the two questions a reference is chosen with. `apply_folder_facts` above is one-way on
    # purpose (a read may take a lap out of the comparable set and never put one in), so the record's
    # answer is applied here as what it is — a second window's evidence about the same physical lap,
    # not this window's own claim: the 19:01 SimHub window's lap 5 is the native lap 15, which the
    # native recording states as valid, and only that can make lap 5 the lap to chase.
    for trace in traces:
        item = record.get(int(getattr(trace, "number", 0) or 0))
        if item is None:
            continue
        trace.valid = bool(item.stated.valid)
        trace.lap_type = str(item.stated.type)
    #: G7: the lap length coverage is measured against. `session.json` carries `track_length_m: 0.0`
    #: on the 11:34 recording, so the length the laps themselves measured is the fallback — the same
    #: number `timeloss.complete_laps` compares a lap's span with, and the same one `analysis.series`
    #: reports, so the Report tab and the Session tab cannot disagree about a lap's coverage.
    length = lap_length_m(report) or max((trace.span_m for trace in traces), default=0.0)
    # G16a: **the one answer per lap**, from the one function (`laps.authority.lap_answers`), the
    # same one `core.session.summary` asks History with — type, validity, the reason key and the
    # validity sentence below come from here and nowhere else. The read is the one already paid for
    # (`facts.verdicts`), so this adds no work. It is asked *here*, before a reference is chosen,
    # because every way out of this function states the laps with it: the "no complete lap to use as
    # a reference" path below used to copy `session.json`'s own claim and print `in` for a lap
    # History, asking the reader, called `out` (the rig's 1512 drive).
    answers = _with_record(
        _lap_answers(folder, facts, _answer_entries(recorded, traces), length), record)

    try:
        reference = timeloss.best_lap([trace for trace in traces
                                       if not _not_lap_reason(trace, trace.number in
                                                              {t.number for t in traces})])
    except Exception as exc:
        report["notes"].append(f"no complete lap to use as a reference ({type(exc).__name__}: {exc})")
        # G16a: no lap to compare still leaves one answer per lap, from the authority.
        report["laps"] = lap_table(recorded, answers)
        return report

    names_mod = _optional("names")
    namer = None
    if names_mod is not None:
        try:
            namer = names_mod.namer(report.get("game"), report.get("track"), report.get("layout"),
                                    length_hint_m=report.get("track_length_m") or None)
            report["corner_names"] = namer.table.summary()
            if not namer.table.available:
                report["notes"].append(f"corner names: {namer.table.reason}")
        except Exception as exc:
            report["notes"].append(f"corner names unavailable ({type(exc).__name__}: {exc})")

    def _named(corners) -> tuple[list, list]:
        """Names for this list of corners (unique inside it), and where each name stands.

        The second list is `analysis.names.Namer.place` per corner — the table's own apex and span
        for the name, so a name means one place on the track however many laps print it (G2b(6)).
        """
        if namer is None:
            return [None] * len(corners), [None] * len(corners)
        audit = namer.apply(corners)
        report.setdefault("corner_name_audit", audit)
        places = [None if getattr(corner, "apex_m", None) is None else namer.place_of(corner)
                  for corner in corners]
        return audit["names"], places

    corner_mod = _optional("corners")
    if corner_mod is not None:
        try:
            detail = corner_mod.detect_corners_detailed(_load_rows(folder),
                                                        track_length_m=report["track_length_m"])
            report["sections"] = [{"section": section.get("section"),
                                   "start_m": section.get("start_m"),
                                   "end_m": section.get("end_m")} for section in detail.sections]
        except Exception as exc:
            report["notes"].append(f"sections could not be detected ({type(exc).__name__}: {exc})")

    # The raw rows were this build's working set, and the build is done with them: the stream is
    # read once for the section detector above and once for `laps.read`'s verdicts, both from the
    # shared parse in `core.csvio`, and nothing below this line — nor any other page: the tab
    # renderer, `analysis.series` and the Session tab read `laps/lap_NNN.csv` — asks for them again.
    # Holding them instead is what makes the per-lap mistake analysis peak 170 MB higher (measured:
    # 740 MB with them alive, 570 MB without, `tests/test_report_memory.py`).
    clear_raw_cache()

    corners = []
    try:
        corners = timeloss.find_corners(reference)
        names_for, places_for = _named(corners)
        report["corners"] = [{"id": c.number, "label": names_for[i] or f"T{c.number}",
                              "name": names_for[i],
                              "entry_m": c.start_m, "apex_m": c.apex_m, "exit_m": c.end_m,
                              **_place_fields(places_for[i], c.apex_m)}
                             for i, c in enumerate(corners)]
    except Exception as exc:
        report["notes"].append(f"corner detection failed ({type(exc).__name__}: {exc})")

    conditions = {int(lap.get("number") or 0): lap.get("conditions") or {} for lap in recorded}
    reasons, reason_labels = facts.reasons, facts.labels
    try:
        complete = {trace.number for trace in timeloss.complete_laps(traces)}
    except Exception:
        complete = {trace.number for trace in traces}
    #: G7: the lap length coverage is measured against. `session.json` carries `track_length_m: 0.0`
    #: on the 11:34 recording, so the length the laps themselves measured is the fallback — the same
    #: number `timeloss.complete_laps` compares a lap's span with (see `length` above), and the same
    #: one `analysis.series` reports, so the Report tab and the Session tab cannot disagree.
    for trace in traces:
        # a lap that covers a fraction of the distance is not a lap, whatever the file calls it: the
        # 1134 folder calls its 836 m in-lap "timed, valid", and used to become the reference
        is_complete = trace.number in complete
        # G16a: a *fallback* only — every lap of a readable folder has an answer, computed above.
        # It keeps `stated_lap`'s rule and not a second one of its own: a fragment of a flying lap
        # (`timed`) is not one, so it reads `in`; a lap that began in the pit lane stays `out`
        # whatever fraction of the track its rows cover (G8a). Applying "not a whole lap → `in`" to
        # an out-lap is what made the Report print `in` where History printed `out`.
        lap_type = (trace.lap_type if (is_complete or trace.number in facts.pit_start
                                       or trace.lap_type != "timed")
                    else "in")
        answer = answers.get(trace.number)
        if answer is not None:
            # the place rule owns the type (G8a: an out-lap stays `out` however far it got), and the
            # fragment rule is `stated_lap`'s, not a second one here — this is the rule that made
            # the Report print `in` for laps History printed `out`
            lap_type = answer.type
        stalled = _stalled_seconds(trace)
        not_a_lap = _not_lap_reason(trace, is_complete)
        # G16b (rig check 2026-11-30 §3): the time column shows **the recorded lap time** — the
        # number the recording wrote down, which is what History prints and what the game showed the
        # driver. It is never the span of the rows: those include a stall (Monza native 2140 lap 7:
        # 2 183.439 s of rows for a 129.367 s lap) or miss a cut (16:03 lap 12: 485.933 s of rows for
        # an 822.692 s lap), and either way the driver was reading the recording's health as a lap
        # time. The stall or the cut is a sentence beside the number (`time_note`).
        lap_recorded = getattr(trace, "lap_time_s", None)
        # G16b: the number in the time column is the lap as it was recorded, never the span of the
        # rows that survived a stall or a cut, and the stall itself is a note beside it. The rule is
        # `laps.classify.shown_lap_time`, the same one History prints (`classify.stated_lap`).
        time_s, time_source, pause_s, time_note = _shown_time(
            lap_recorded, driven_s=trace.driven_s,
            paused_s=float(getattr(trace, "pause_s", 0.0) or 0.0), stalled_s=stalled,
            # "not a full lap" explains the coverage, not the clock: it is not a note about the time
            note=None if not_a_lap in (None, "not a full lap") else not_a_lap)
        report["laps"].append({
            "number": trace.number,
            "type": lap_type,
            "valid": bool(answer.valid) if answer is not None else bool(trace.valid),
            #: G16a: the validity column's sentence, exactly as History prints it
            "validity_text": (answer.validity_text if answer is not None else None),
            #: G45: does anything state whether the game accepted this lap? `False` for a SimHub lap
            #: the native record of its drive does not answer — the column then reads `validity not
            #: known`, and an impact the analysis found is an explanation that cannot add "lap still
            #: valid" to it (`laps.classify.IMPACT_UNKNOWN_TEXT`).
            "validity_known": (answer.validity_known if answer is not None else True),
            #: G28: the one sentence a page prints **beside the lap's number** (chips, legends, the
            #: Session strip) — the validity sentence for a lap that is not valid, nothing for a
            #: normal flying lap, and the impact's own sentence when `apply_crash_labels` finds that
            #: a valid lap hit something. Never the `reason` key of a valid lap.
            "state_text": (answer.state_text if answer is not None else None),
            #: G28: did the analysis (`analysis.crash`) believe this lap hit something? An
            #: explanation, never a validity statement — `apply_crash_labels` fills it in.
            "impact": False,
            #: G16a: the one sentence why this lap is not a normal flying lap (the reason column)
            "why_not": (answer.why_not if answer is not None else None),
            "readable": True,
            #: G16b: the time column is the **recorded** lap time — the number the recording
            #: wrote down, which is what History prints. `time_source` says where it came from:
            #: "session.json" for the recorded time (the normal case), "rows" when the folder has
            #: no recorded time for the lap and the rows' clock is all there is
            "time_s": round(time_s, 3) if time_s is not None else None,
            "time_source": time_source,
            #: G16b: what the lap's rows add to the recorded time — "the rows run 2 054 s longer than
            #: the lap time: the recording stood still inside this lap" — printed beside the number,
            #: or `None` when the two clocks agree
            "time_note": time_note,
            #: the seconds of the rows' clock that are not driving (a pause or a standstill), the
            #: number `time_note` reconciles with `time_s`
            "pause_s": pause_s,
            #: the time `session.json` holds for the lap (the game's own time where the recorder got
            #: it) and the driven clock (pauses removed), both carried so neither is lost
            "session_time_s": round(lap_recorded, 3) if lap_recorded is not None else None,
            "driven_s": round(trace.driven_s, 3),
            "distance_m": round(trace.span_m, 1),
            #: G7: how much of the lap the rows cover — 1.0 is a whole lap, 0.027 is Imola lap 4 as
            #: v0.3.5 cut it. `None` when no length is known (an unknown is not a 0, §13 D1).
            "coverage": (round(max(0.0, min(1.0, trace.span_m / length)), 3)
                         if length and length > 0 else None),
            "conditions": conditions.get(trace.number, {}),
            "reason": reasons.get(trace.number),
            #: the driver-facing sentence when it is more than the key ("invalid – crashed, restarted")
            "reason_label": reason_labels.get(trace.number),
            "delta_s": None,
            "reference": trace.number == reference.number,
            # a lap the recording stalled inside is not a lap time; the page says so instead of
            # putting +3,957 s in the delta column (16:03 drive, lap 8: a 3,889 s gap)
            "stalled_s": stalled,
            "not_a_lap": not_a_lap,
            "note": (None if not_a_lap else                     (f"the recording re-reported this lap's position {int(getattr(trace, 'moved_rows', 0) or 0):,} "
                      f"times while the car was moving; nothing was cut for it, the lap is compared"
                      if int(getattr(trace, "moved_rows", 0) or 0) > max(200, 0.05 * (len(trace.t) + int(getattr(trace, "dropped_rows", 0) or 0)))
                      else None)),
            #: G7: forward steps the car's own speed accounts for — frames the recorder lost, and
            #: nothing was cut for any of them (`is_dropped_frame`). Imola native lap 5 has 5 of
            #: them, the biggest 45.19 m in 0.956 s at 165 km/h; the lap is still one whole lap.
            "frames_lost": int(getattr(trace, "frames_lost", 0) or 0),
            #: samples the distance axis dropped while the car was driving (`moved_rows`, less the
            #: ones a real cut explains). A re-reported position is worth saying — the SimHub source
            #: does it ~1,500 times a lap — but it is **not** a reason to refuse the lap: the Imola
            #: SimHub session lost its reference lap and its corner analysis to that, while every
            #: lap of it is complete (found while integrating G7, 2026-11-30).
            "rereported_rows": int(getattr(trace, "moved_rows", 0) or 0),
        })
    # G16a: **every lap the recording lists gets a row**, even one no lap file survived for. The
    # old SimHub folder `.scratch/old/…1604…` records fourteen laps and carries five lap files: the
    # table used to stop at the laps a trace could be built for and drew the other three as
    # "unreadable" — a statement about a *file*, in the column where every other row states what the
    # *lap* is. They go in `missing` (additive, §2 R2) rather than in `laps`: `laps` is the laps the
    # analysis could open — the Graphs, Lines and corner tables read it — and a lap with no rows has
    # nothing to draw there. The Report's lap table prints both, so the driver sees one answer per
    # lap on the page, and the file's failure stays in the "what happened" column, where it belongs.
    if answers:
        known = {lap.get("number") for lap in report["laps"]}
        failures = {int(item.get("number") or 0): item for item in unreadable}
        for number in sorted(answers):
            if number in known:
                continue
            answer = answers[number]
            failure = failures.get(number) or {}
            # the *file's* statement goes in the trace-note column (`not_a_lap`, which is also what
            # keeps a gap off a lap nobody read); the *lap's* sentence is the answer's.
            # G8 leftover: the file's statement is said **once**, in the driver's words, with no
            # path and no exception name — and only when their own sentence has not already said it.
            # A lap with no file at all says "no rows on disk for this lap: …" in the authority's
            # sentence, which the row prints; the Report used to add a second, differently worded
            # copy of the same fact after it (the old folder's laps 1–9 read it twice).
            if failure and not _says_no_rows(answer.why_not):
                note = UNREADABLE_ROW_SENTENCE
            elif not failure and not str(answer.why_not or "").strip():
                note = "no lap file on disk for this lap: nothing is compared for it"
            else:
                note = None
            time_s = round(answer.time_s, 3) if answer.time_s is not None else None
            report["missing"].append({
                "number": number,
                "type": answer.type,
                "valid": bool(answer.valid),
                "validity_text": answer.validity_text,
                "validity_known": answer.validity_known,
                "state_text": answer.state_text,
                "impact": False,
                "why_not": answer.why_not,
                # did the *reader* get rows for this lap? The page links a lap only when there is
                # something to open, and this says which kind of "nothing" it is
                "readable": bool(answer.readable),
                "time_s": time_s,
                "time_source": "session.json" if time_s is not None else None,
                "session_time_s": time_s,
                "driven_s": None,
                "distance_m": None,
                "coverage": answer.coverage,
                "conditions": conditions.get(number, {}),
                "reason": answer.reason,
                "reason_label": None,
                "delta_s": None,
                "reference": number == reference.number,
                "stalled_s": None,
                "not_a_lap": note,
                "note": None,
                "frames_lost": 0,
                "rereported_rows": 0,
                #: the lap file's own failure, when there was one (`EmptyLap`, a read error)
                "unreadable": bool(failure),
                "error": failure.get("error"),
                "file_rows": failure.get("rows"),
                #: this lap is not in `laps`: no trace of the drive reaches it (the page does not
                #: link it, because there is no analysis to open)
                "missing": True,
            })
    # G16b: "vs best" stays measured on the **rows'** clock — the clock every comparison in this
    # build uses (best lap, reference, the delta curves, the corner losses), and the one that can
    # be aligned with distance. The time column above is the recording's own lap time; on a lap
    # with a pause inside it the two differ, and `time_note` says why. Measured before this change
    # and after it: 11:34 lap 2 keeps `+12.373` (the same number the Graphs tab prints).
    # G45 (rig 2026-12-03, the small item): **a drive with no best has no gaps.** The 14:37 drive's
    # three laps are an out-lap, one the game invalidated and an in-lap, so `best_lap_number` — the ★
    # rule — has no lap to name; but `timeloss.best_lap` had still fallen back to lap 2 as the
    # *reference to draw with*, and the Session tab printed `+0.000` in "vs best" for it, as if the
    # drive had a best and lap 2 were it. A reference that is not a **valid timed** lap is not a lap
    # to measure against: the column says "—" (`delta_s` stays None) until one exists, exactly as the
    # ★ stays empty. The reference itself is unchanged — the corners, the traces and the deltas of
    # the Graphs tab are drawn against it, and nothing here removes it.
    reference_row = next(lap for lap in report["laps"] if lap["reference"])
    has_best = reference_row["type"] == "timed" and bool(reference_row["valid"])
    best_time = reference_row["driven_s"] if has_best else None
    for lap in report["laps"]:
        if (best_time is not None and lap["type"] == "timed" and lap["driven_s"] is not None
                and not lap.get("not_a_lap")):
            lap["delta_s"] = round(lap["driven_s"] - best_time, 3)
        if lap["delta_s"] is not None and lap.get("pause_s"):
            # the "vs best" column is measured on the rows' clock, and on a lap with a pause inside
            # it that is not the recorded time. Say so, rather than leave the driver subtracting two
            # numbers that do not subtract (11:34 lap 2: 511.360 s, +12.373 s, best 482.200 s).
            lap["time_note"] = ((lap["time_note"] + "; ") if lap.get("time_note") else "") + \
                "the gap to the best is measured without that pause"
    report["reference_lap"] = reference.number

    mistakes_mod = _optional("mistakes")
    offtrack_mod = _optional("offtrack")      # C7: surfaces the game recorded but did not judge
    reference_lap_object = None
    if mistakes_mod is not None:
        try:
            reference_lap_object = mistakes_mod.load_lap(
                _lap_file(folder, reference.number), reference.number)
        except Exception as exc:
            # G8 leftover: the page says the check did not run, not why in exception terms — the
            # message can carry the lap file's path.
            report["errors"].append(f"mistake detection: {type(exc).__name__}: {exc}")
            report["notes"].append("the reference lap could not be read for mistake detection, so "
                                   "the repeated-mistake check is not shown")

    types = {lap["number"]: lap["type"] for lap in report["laps"]}
    for trace in traces:
        entry: dict[str, Any] = {"number": trace.number, "corners": [], "flags": []}
        if types.get(trace.number) == "link":
            entry["note"] = "the road from the layout's finish to its start: not a lap"
            report["per_lap"].append(entry)
            continue
        if types.get(trace.number) != "timed" and trace.number != reference.number:
            entry["note"] = ("an out- or in-lap is not compared corner by corner: it includes the pit "
                             "lane, which no flying lap has")
        # only a timed, complete lap is compared corner by corner: the out-lap spends its first 575 m
        # in the pit lane, which would be charged to the corners it passes
        if trace.number != reference.number and corners and types.get(trace.number) == "timed" \
                and not _not_lap_reason(trace, trace.number in complete):
            try:
                comparison = timeloss.compare(reference, trace, corners=corners)
            except Exception as exc:
                entry["error"] = f"{type(exc).__name__}: {exc}"
            else:
                additivity = comparison.additivity()
                entry["summary"] = {
                    "total_s": round(comparison.total_delta_s, 3),
                    "corners_s": round(sum(corner.time_lost_s for corner in comparison.corners), 3),
                    "between_s": round(sum(corner.carry_lost_s for corner in comparison.corners)
                                       + comparison.head_s + comparison.tail_s, 3),
                    "residual_s": round(additivity.get("residual", 0.0), 6),
                }
                names_for, places_for = _named(comparison.corners)
                entry["corners"] = [_corner_row(corner, report["sections"], names_for[i],
                                                places_for[i])
                                    for i, corner in enumerate(comparison.corners)]
        if mistakes_mod is not None and reference_lap_object is not None:
            path = _lap_file(folder, trace.number)
            try:
                if path.is_file():
                    lap_object = mistakes_mod.load_lap(path, trace.number)
                    mistake_report = mistakes_mod.analyse(
                        lap_object, reference_lap_object,
                        track_length_m=report["track_length_m"] or 0.0,
                        corner_names=None if namer is None else namer.table)
                    flag_objects = list(mistake_report.flags)
                    # C7: a wheel that left the racing surface and did not invalidate the lap. AMS2
                    # tolerated it, so no other part of the app can report it — and the rig's own
                    # measurement (1 338 wheel-samples on grass, 1 361 on run-off, 45 on gravel in
                    # one drive, no invalidation) says it is the coaching material that was missing.
                    # The reference lap prices it; on the reference itself there is nothing to price.
                    # `kind` is `off_track`, so E4's "a line_offset is shown only when it costs time"
                    # does not hide an incident whose proof is the surface channel, and rank_flags
                    # still orders it by what it cost. CONTRACT §7 needs the word.
                    if offtrack_mod is not None:
                        try:
                            off_track = offtrack_mod.analyse(
                                lap_object,
                                lap_object if trace.number == reference_lap_object.number
                                else reference_lap_object,
                                track_length_m=report["track_length_m"] or 0.0)
                        except Exception as exc:
                            entry["off_track_error"] = f"{type(exc).__name__}: {exc}"
                        else:
                            entry["off_track"] = off_track.to_dict()
                            flag_objects += list(off_track.flags)
                    # G3: the corner each finding happened at, by name — the detectors' sentences
                    # are kept as they are (metres are the measurement), and every finding gains
                    # `corner`, `where` ("Lesmo 1" or "2151 m") and the driver's line
                    # `sentence` ("ran wide at Lesmo 1"). Applied to the merged list, so the
                    # off-track findings get names too.
                    mistakes_mod.name_flags(
                        flag_objects, None if namer is None else namer.table)
                    entry["flags"] = [{**flag.to_dict(), "message": flag.cause}
                                      for flag in flag_objects]
                    # E4: the page reads `what_happened`, not `flags`, so the three findings that
                    # matter are the three it prints (`flags` stays in the detectors' distance order
                    # for anything that draws the lap)
                    # E4 ranks by time cost, and a cost measured across a stall is not a cost: on
                    # lap 7 of the crash drive (a 512 s stop inside it) the top item reads +160 s.
                    # Such a lap keeps its findings in distance order and says why.
                    stalled = bool(reasons.get(trace.number)) or any(
                        lap.get("not_a_lap") for lap in report["laps"] if lap.get("number") == trace.number)
                    entry["costs_meaningful"] = not stalled
                    # C7: an off-track moment is proved by the surface channel, not by a time
                    # difference, so a stall elsewhere in the lap does not make it unshowable —
                    # while a cost measured across that stall still must not reach the page.
                    incidents = [flag for flag in entry["flags"]
                                 if str(flag.get("kind") or "") == "off_track"]
                    entry["what_happened"] = (rank_flags(incidents, limit=3) if stalled
                                              else rank_flags(entry["flags"], limit=3))
                    entry["mistake_summary"] = list(mistake_report.summary)
                    entry["unsupported"] = list(mistake_report.unsupported)
                    # D1 (rig E7): a crash is a lap-level verdict, not one flag among the others. The
                    # crashes come from analysis/crash.py, which also measures the damage step and
                    # the comparison with the reference at the same distance.
                    if getattr(mistake_report, "crashed", False):
                        entry["crashed"] = True
                        entry["crashes"] = [impact.evidence() for impact in mistake_report.crashes]
                        entry["why"] = mistake_report.crashes[0].sentence
            except Exception as exc:
                entry["flags_error"] = f"{type(exc).__name__}: {exc}"
        report["per_lap"].append(entry)
    # A folder written before the classifier existed carries no `reason` at all (rig E3). The crash
    # evidence is enough to fill that one in on read, without writing to the folder: the page then
    # says `invalid – crashed` for the lap that hit something, which is what the driver asked for.
    crashes = apply_crash_labels(report)
    if crashes:
        report["notes"].append(
            "crashed: " + "; ".join(f"lap {number} — {entry['why']}"
                                    for number, entry in sorted(crashes.items())))

    # G3: what happened again and again, by corner name — the driver's "you ran wide at Lesmo 1 on
    # 9 of 20 laps". The per-lap findings were already here; the count was not. `table` is the
    # corner-name table, so a repeat on a named track reads as a corner and an unnamed one reads as
    # its distance: nothing is dropped for being unnamed, and no name is invented.
    if mistakes_mod is not None:
        try:
            report["repeated"] = mistakes_mod.repeated_from_report(
                report, table=None if namer is None else namer.table)
        except Exception as exc:
            report["notes"].append(f"the repeated mistakes could not be summarised "
                                   f"({type(exc).__name__}: {exc})")
        if report["repeated"]:
            # The Report tab prints `notes` as they are, so the coaching line the driver asked for
            # is on the page today, before any tab is given a section of its own. `repeated` keeps
            # the same statement as data for whatever the page does with it next.
            top = report["repeated"][:3]
            more = len(report["repeated"]) - len(top)
            report["notes"].append(
                "repeated: " + "; ".join(item["sentence"] for item in top)
                + (f"; and {more} more that happened on at least three laps" if more > 0 else ""))
    return report
