"""The all-time best lap (PB) for one car, track and layout — and the laps that may be one (G33).

The driver compares laps inside one drive; the fastest lap for a car on a track is often in an
**earlier** drive. So every page that compares laps asks here for "the PB", and this module answers
with one rule:

* **what may be a PB**: a lap the one authority (`laps.authority.lap_answers`, through
  `core.session.summary`) states as **usable, timed, valid, whole and possible** — the L18 lesson. A
  part-lap the game called valid, a crash lap, an out-lap or a lap whose rows do not cover the track
  is never the PB, whatever `session.json` says;
* **which laps compete**: only the same **car, track and layout** (CONTRACT §"Comparisons"); the game
  and the source do not matter (the same drive recorded natively and through SimHub is one drive, see
  below);
* **whose laps compete**: only the same driver's. The name lives beside the drive
  (`core.driver`, a `driver.json` in the folder, never inside `session.json`); a drive with no name
  belongs to the owner, and another driver's drive stays out of the owner's all-time best, ideal lap,
  progress table and clean-up decisions. The driver is part of the pairing rule too: two windows are
  one drive only when the same driver drove them;
* **conditions**: by default the PB must share a condition key with the drive being compared — the
  contract's own key (`label/temp_band`, the one `best_by_condition` uses). `conditions="any"` lets
  the driver ask for the quickest lap in any weather, and the answer then says
  `same_conditions=False` so the page can print "different conditions" beside it;
* **`unknown` is a wildcard, not a weather** (driver, 2026-12-02): a SimHub drive records its
  conditions as `unknown`, and it must not be cut off from every PB. A lap whose conditions are
  unknown is never excluded from the pool, and a drive whose own conditions are unknown may compare
  with any PB; `conditions_note` then says "conditions unknown" instead of "different conditions",
  which is the honest sentence — nothing is known to differ;
* **one drive, two copies, the native one kept** (G35 (a), rig 2026-12-03): when the native window
  and the SimHub window recorded the same drive — same car, track and layout, `date_utc` within
  `SAME_DRIVE_S` — the two folders are **one drive**, and only the native copy competes: the PB is
  that copy's lap of the same number and `native_folder` names it. The SimHub clock is not the
  answer. The two windows stamp the *same physical lap* a few milliseconds apart, so letting the
  quicker copy win put a native drive's own ★ lap 0.613 s behind "all-time best" **on its own
  recording** (Sebring lap 8: native 2:11.493, SimHub 2:10.880; Monza 105.957419 vs 105.956971). A
  drive recorded through SimHub alone still gives its own PB — nothing else recorded it;
* **the record answers the copy, lap by lap** (G45 H1, corrected by G53): a SimHub copy's lap takes
  the native recording's **validity and weather** — the two things its own window cannot see — and
  nothing else: the lap's type, its time, its coverage and what its own rows measured stay, because
  those are measurements of *this* recording. And that answer is taken **only where the two
  recordings show it is the same physical lap** (`record_laps`: the pairing's run of laps that ended
  on one clock, or the same number when the two windows started together and timed that lap the
  same). A lap with no such partner keeps its own answer, in full: the offset the pairing's run gives
  is where the numbering starts, never a claim about every lap;
* **a deleted drive**: the PB is computed from the folders on disk each time it is asked, so deleting
  the drive or the lap that held it simply hands the answer to the next best. Nothing is stored on
  disk that could keep a deleted lap alive; the in-process cache is keyed on the folders' identity
  (the same `core.session._folder_key` rule the verdict store uses).

`summary()` is the only reader here: it is already the one authority and is already cached per
folder, so asking for a PB over 38 drives is 38 small JSON reads after the start-up sweep, and the
cache below keeps a page from doing that twice.
"""

from __future__ import annotations

import hashlib
import os
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

from core import memory
from core import driver as core_driver
from core import session as core_session
from core.session import (SESSION_JSON, _folder_key, _moment, lap_clock, list_session_folders,
                          read_json, summary)

#: Two folders whose `date_utc` is this close, with the same car/track/layout, are one drive recorded
#: by two sources (the rig runs a native and a SimHub window side by side).
SAME_DRIVE_S = 180.0

#: **The deciding test, when the two windows did not start together** (G45, driver 2026-12-02). The two
#: folders' recordings of one physical lap end at the same clock time, so their lap files are written
#: within a few seconds of each other. The rig's table: 2 s, 2 s, 1 s, 1 s. Six is "a few seconds" —
#: it also covers a folder whose save times came through a zip and are rounded to the even second, as
#: the development Imola copies are — and it is still hours short of the distance between two
#: different drives on one track.
DRIVE_END_S = 6.0

#: How closely two of those laps' times must agree to be the same lap (G45, rule 4). The windows time
#: the same lap to milliseconds, but a lap with a jump inside it can differ by more: the rig's lap 14/4
#: is 1.681 s apart while the other three agree to 0.15 s, 0.015 s and 0.051 s. A run of
#: `DRIVE_LAPS` laps may therefore carry one that differs.
LAP_AGREE_S = 0.5

#: Without a usable clock, the lap times alone must be this close before they are decisive (G45). Two
#: windows timing one lap agree to milliseconds (Imola: 0.003 s, 0.002 s, 0.006 s, 0.008 s), so a tenth
#: of a second is generous for "these are the same laps", and no two different drives produce three
#: consecutive laps inside it.
LAP_AGREE_TIGHT_S = 0.1

#: How far two recordings of one lap may disagree in **length** and still be that lap (G53). Two
#: windows time one lap to milliseconds, but a recording can lose a moment inside a lap: measured on
#: the rig's drives, 1.681 s on the 940.568 s lap 14/4 (0.18 %) and 1.93 s on the 16:04 window's
#: 252.780 s out-lap (0.76 %). A lap that is a different lap differs by seconds to minutes — the same
#: window's 0.022 s lap 11 against native lap 11's 457.741 s, its 457.680 s lap 12 against native lap
#: 12's 822.692 s — so one per cent of the lap separates "the same lap, recorded once through a fault"
#: from "not that lap at all".
LAP_SAME_SHARE = 0.01

#: …and the most a **time-only** claim may differ, in seconds (G45 K6, rig 2026-12-03). The share
#: above is what a lap needs when a recording lost a moment on a long lap; on a 460 s lap it accepts
#: 4.6 s, and that is how the rig's 16:04 window's lap 12 (457.680 s) came to be tied to native lap
#: **15** (460.548 s, 2.868 s away) instead of lap **11** (457.741 s, 0.061 s away) — one native lap
#: tied to two copies, and a lap answered with another lap's verdict and weather (K6). The measured
#: cases: the largest difference that is still one lap is **1.681 s** (the rig's 940.568 s lap 14/4,
#: a recording that lost a moment), the smallest that is two laps is **2.868 s** (K6). Two seconds
#: sits between them. It is a ceiling, not a replacement: a clock that ties the two ends
#: (`DRIVE_END_S`) still decides without looking at the times at all, and two laps carrying the
#: **same number** from two windows that started together have that number as evidence
#: (`_same_numbered_lap`).
LAP_SAME_MAX_S = 2.0

#: How many consecutive laps must agree for two folders to be one drive (G45, rule 4).
DRIVE_LAPS = 3

#: The source ids a folder carries when it was recorded from the game itself. Only a native folder
#: has x/z for the Lines tab (B7), so this is what the copy rule has to recognise — and the app's own
#: id is `native_ams2` (`core.contract.SourceId`), not `native`: the bare `native` is what the
#: synthetic fixtures write. `analysis.series._NATIVE_SOURCES` is the same tuple. (G33.)
NATIVE_SOURCES = ("native_ams2", "native")

#: What one folder's summary costs inside a cached corpus: **19.8 kB** measured here (7 folders of the
#: rig's own recordings, `core.memory.nbytes_of` over a fully answered corpus, 0.14 MB in all). It is a
#: constant and not a measurement per call because `_corpus` is the hottest function in the app — a
#: page asks it dozens of times — and a walk over every summary on every hit would cost more than the
#: summaries. `_CACHE` is bounded by bytes, like every other cache (design §3 F, 2026-12-03).
CORPUS_FOLDER_BYTES = 24 * 1024


@dataclass(frozen=True)
class PersonalBest:
    """One lap, and everything a page needs to say which lap it was."""

    session_id: str
    folder: Path
    lap: int
    time_s: float
    date_utc: str
    conditions: dict[str, Any]
    source: str = ""
    #: True when this lap shares a condition key with the drive it is offered to, or when the caller
    #: asked for any conditions and this is simply the quickest
    same_conditions: bool = True
    #: the native copy of the same drive, when there is one: the Lines tab needs its x/z (B7)
    native_folder: Path | None = None
    #: the fastest lap of the same drive in the same conditions, whatever its source
    drive_best_s: float | None = None
    #: the condition keys of the drive this PB was **offered to** — `personal_best`'s folder: `()` when
    #: that drive's rows state no weather (a SimHub recording carries `unknown`), and `None` when no
    #: drive was asked about at all (`personal_bests`, the History card, compares nothing). It is what
    #: makes `conditions_note` honest: "different conditions" needs **two** known weathers, and only
    #: the drive can say whether it has one. Read from the drive's **recorded laps** and not only its
    #: usable ones (G40 (d)): a drive whose laps are all deleted still states what weather it was
    #: driven in, and one with no rows at all still states nothing.
    compared_keys: tuple[str, ...] | None = None
    #: whose PB this is (`core.driver.key`): "" for the owner's own drives, the name for a drive
    #: another driver recorded, or an unreadable key when that drive's name file cannot be read.
    driver: str = ""

    @property
    def condition_key(self) -> str:
        return condition_key(self.conditions)

    @property
    def conditions_note(self) -> str:
        """What a page prints beside this PB: nothing, "conditions unknown", or "different conditions".

        G35 (b), rig 2026-12-03: the rule is `conditions_sentence`'s and it is the Report's per-lap
        cell's too — a page may not say "dry (**different conditions**)" about a SimHub drive whose
        own rows say "(conditions unknown)", and a drive with no usable lap left cannot be asserted
        to have differed from anything.
        """
        if self.compared_keys is None:
            return ""
        return conditions_sentence(self.condition_key, self.compared_keys)

    def label(self) -> str:
        """`PB 7:21.171, 1 Dec 19:55` — what a page prints, with the date it was driven."""
        return f"PB {_clock(self.time_s)}, {_short_date(self.date_utc)}"

    def as_dict(self) -> dict[str, Any]:
        return {"session_id": self.session_id, "lap": self.lap, "time_s": self.time_s,
                "date_utc": self.date_utc, "conditions": dict(self.conditions),
                "source": self.source, "same_conditions": self.same_conditions,
                "label": self.label(), "condition_key": self.condition_key,
                "driver": self.driver}


def _clock(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    minutes, rest = divmod(float(seconds), 60)
    return f"{int(minutes)}:{rest:06.3f}"


def _short_date(date_utc: str | None) -> str:
    """`1 Dec 19:55` from an ISO timestamp; the raw string when it cannot be read.

    The day is written from `moment.day`, not with `strftime("%-d")`: that flag is a **glibc**
    extension, and on Windows — the machine this app is for — `strftime` raises `ValueError: Invalid
    format string`, which would have taken `PersonalBest.label()` (and every card built from it) down
    with it. The day-of-month is the only part that had to lose its leading zero, so it is spelled out
    and the rest of the format stays portable. (G33.)
    """
    text = str(date_utc or "")
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text or "date unknown"
    return f"{moment.day} {moment:%b %H:%M}"


UNKNOWN_CONDITIONS = "unknown"


def condition_key(conditions: dict[str, Any] | None) -> str:
    """The contract's comparison key for one lap's conditions: `label/temp_band` (or `label`)."""
    conditions = conditions or {}
    label = str(conditions.get("label") or UNKNOWN_CONDITIONS)
    band = conditions.get("temp_band")
    return f"{label}/{band}" if band else label


def conditions_known(key: str) -> bool:
    """Is this a real condition label, or the `unknown` a SimHub recording leaves?

    The rig's SimHub window does not report weather and temperatures the way the native one does, so
    its laps carry `unknown` (the 15:47 drive is one). `unknown` is **not** a condition: it is the
    absence of one, and it never excludes a lap (see `personal_best`).
    """
    return bool(key) and key != UNKNOWN_CONDITIONS and not key.startswith(
        UNKNOWN_CONDITIONS + "/")


def conditions_agree(candidate_key: str, my_keys: set[str]) -> bool:
    """May a lap with `candidate_key` be compared with a drive whose laps state `my_keys`?

    Same conditions, with `unknown` never excluding a lap (driver, 2026-12-02): a SimHub drive records
    `unknown` because its window has no weather, and it must not be cut off from every PB — nor may a
    known-conditions drive be refused an `unknown` lap. One rule, here, so a caller that asks a
    narrower question (`analysis.theory`'s ideal lap) agrees with `personal_best` about the pool.
    """
    if not conditions_known(candidate_key):
        return True                        # an unknown-conditions lap is never excluded
    known_mine = {key for key in my_keys if conditions_known(key)}
    if not known_mine:
        return True                        # this drive's own conditions are unknown: anything compares
    return candidate_key in known_mine


#: The two sentences a page prints beside a PB whose weather is not this drive's — `conditions_sentence`
#: decides between them, and between them and nothing at all.
CONDITIONS_UNKNOWN = "conditions unknown"
DIFFERENT_CONDITIONS = "different conditions"


def conditions_sentence(pb_key: str, my_keys: Iterable[str]) -> str:
    """`""`, `"conditions unknown"` or `"different conditions"` — the one rule for every page (G35 b).

    The rig's Report header said "lap 8 · dry (**different conditions**)" on a SimHub drive whose own
    rows said "(conditions unknown)", and said it again on a native drive that had no usable lap left
    — nothing about that drive's weather could be asserted, so "different" claimed a difference nobody
    measured (FIX-LIST G35 (b)). The rule is `conditions_agree`'s, said out loud:

    * both sides state a weather and they are the same → **nothing**;
    * the PB states none (`unknown`) **or** the drive states none (a SimHub recording, or a drive with
      no usable lap left) → `conditions unknown` — nothing is known to differ;
    * two known weathers that differ → `different conditions`.

    `my_keys` is what the drive in front of the PB states: the condition keys of **its recorded
    laps**, so a drive whose laps are all deleted still says what weather it was driven in and a
    drive with no rows states nothing (G40 (d), rig 2026-12-02 — the 15:47 native drive states
    `dry/cold` and has no usable lap, and it may not read "conditions unknown" about it).
    `analysis.pbcompare.conditions_sentence` adds the two labels to the third case for the Report's
    per-lap cell and this function makes the decision for both, so the header and the cell cannot
    disagree.
    """
    if not conditions_known(pb_key):
        return CONDITIONS_UNKNOWN
    known = {key for key in my_keys if conditions_known(key)}
    if not known:
        return CONDITIONS_UNKNOWN
    return "" if pb_key in known else DIFFERENT_CONDITIONS


def identity(entry: dict[str, Any]) -> tuple[str, str, str]:
    """The car, track and layout a lap may be compared within (CONTRACT §"Comparisons")."""
    return (str(entry.get("car") or ""), str(entry.get("track") or ""),
            str(entry.get("layout") or ""))


def qualifying(answer: dict[str, Any]) -> list[dict[str, Any]]:
    """The laps of one folder that may be the PB: usable, timed, valid, whole, possible, timed."""
    out = []
    for row in answer.get("lap_details") or []:
        if not isinstance(row, dict):
            continue
        if str(row.get("type") or "") != "timed":
            continue
        if not (row.get("valid") and row.get("usable")):
            continue
        if row.get("whole") is False or row.get("possible") is False:
            continue
        time_s = row.get("time_s")
        if not isinstance(time_s, (int, float)) or not time_s > 0:
            continue
        out.append(row)
    return out


@dataclass
class _Corpus:
    """Every folder's summary, once, and the qualifying laps indexed by key and condition."""

    folders: list[Path]
    answers: dict[str, dict[str, Any]] = field(default_factory=dict)

    def answer(self, folder: Path) -> dict[str, Any] | None:
        name = str(folder)
        if name not in self.answers:
            try:
                self.answers[name] = summary(folder)
            except Exception:                  # one unreadable folder never costs the page (§13 D1)
                self.answers[name] = {}
        return self.answers[name] or None


_CACHE = memory.ByteCache("laps.pb.corpus")
_LOCK = threading.Lock()


def _corpus_key(folders: Sequence[Path]) -> tuple[Any, ...]:
    """What the kept answers were made of: each folder, and whose drive it is. The name belongs here
    because the other window may have written it, and that window cannot clear this one's memory."""
    return tuple(sorted(((str(folder), _folder_key(folder), _driver_stamp(folder) or ())
                         for folder in folders), key=lambda item: item[0]))


def _corpus(folders: Sequence[Path] | None = None) -> _Corpus:
    """The folders' answers, cached on their identity — a new lap, a delete or an import changes it."""
    if folders is None:
        folders = list_session_folders()
    key = _corpus_key(folders)
    with _LOCK:
        hit = _CACHE.get(key)
        if hit is not None:
            return hit
    corpus = _Corpus(folders=list(folders))
    with _LOCK:
        _CACHE.put(key, corpus, CORPUS_FOLDER_BYTES * max(1, len(corpus.folders)))
    return corpus


def forget() -> None:
    """Drop the cached corpora, and the folds and native indexes built from them (a delete, an import,
    or a test)."""
    with _LOCK:
        _CACHE.forget()
        _RECORD_ANSWERS.clear()
        _LIGHT.clear()
        _NATIVE_INDEX.forget()
        _PAIR_MEMO.forget()                    # LOCAL FIX L29
        _PAIR_PRINTS.clear()


# ------------------------------------------------------------------------------------------------
# One drive, two windows: the decision, and the sentence it comes with (G45)
# ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class DrivePair:
    """Two folders, whether they are **one drive**, and the sentence that says why (G45).

    `paired` is the answer `one_copy`, `_native_of`, `personal_best`, `laps.history` and
    `analysis.theory` act on. `how` says which of the rule's tests decided it — the two windows
    `"started together"`, or they recorded `"the same laps"` — and `reason` is one plain sentence a
    page or a test can print, **including when the answer is no**: the driver asked to be told why two
    folders were kept apart, and "the save times are a copy time, not a sequence" is the kind of
    answer that would otherwise be invisible.

    `laps` is the run of consecutive lap pairs that matched — `((13, 3), (14, 4), …)` — with `gap_s`
    the largest distance between the ends of the laps that matched (the rig's four laps: 2, 2, 1 and
    1 s), and `clock` whether the end clock was real evidence in both folders or the lap times alone
    decided.
    """

    left: Path
    right: Path
    paired: bool
    reason: str
    how: str = ""
    laps: tuple[tuple[int, int], ...] = ()
    gap_s: float | None = None
    clock: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {"left": str(self.left), "right": str(self.right), "paired": self.paired,
                "reason": self.reason, "how": self.how,
                "laps": [[left, right] for left, right in self.laps],
                "gap_s": self.gap_s, "clock": self.clock}


@dataclass(frozen=True)
class _Verdict:
    """The pairing decision on two summaries alone: no paths, because a summary carries its own name."""

    paired: bool
    reason: str
    how: str = ""
    laps: tuple[tuple[int, int], ...] = ()
    gap_s: float | None = None
    clock: bool = False


def _drive_name(answer: dict[str, Any]) -> str:
    """How a sentence names one folder: its session id, which is its folder name."""
    return str(answer.get("session_id") or "a drive")


def _kind(answer: dict[str, Any]) -> str:
    """`"native"`, `"simhub"` or `""` — rule 2's two sides, and a folder that states neither.

    Two folders of the **same** kind are two recordings, and nothing pairs them (`_verdict`). A folder
    that states neither — no source at all, or one the contract does not name (`core.contract.SourceId`
    is `native_ams2`, `simhub`, `replay`, `synthetic`, and the fixtures write `synthetic`) — is not
    evidence either way, so it never refuses a pairing by itself. That is the rule's own reading:
    "one side native, the other SimHub, nothing else pairs" refuses two natives and two SimHub windows;
    it does not assert that a `synthetic` folder is a SimHub one.
    """
    source = str(answer.get("source") or "").strip().lower()
    if source in NATIVE_SOURCES:
        return "native"
    return "simhub" if source.startswith("simhub") else ""


def _start_gap(left: dict[str, Any], right: dict[str, Any]) -> float | None:
    """`right.date_utc - left.date_utc` in seconds, or None when either folder states no date."""
    try:
        first = datetime.fromisoformat(str(left.get("date_utc") or "").replace("Z", "+00:00"))
        second = datetime.fromisoformat(str(right.get("date_utc") or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return (second - first).total_seconds()


def _lap_rows(answer: dict[str, Any]) -> tuple[list[tuple[int, float | None, Any]], bool, str]:
    """`(number, time_s, end)` per lap of one folder, and whether its end clock is a sequence.

    The rows are `core.session.lap_clock`'s — each lap's `ended_utc` where the recorder wrote one, its
    lap file's save time where the drive predates the field, and no clock at all for a lap whose file
    was deleted. The second answer is whether those times advance by the laps themselves; a copied
    folder's do not, and `why` is the one sentence saying which step failed (G45).

    **A lap outside the folder's clock has no end time here** (rig 2026-12-03, H2): `lap_clock` finds
    the longest sequential run of a folder, and a lap outside it was written as part of a block
    somebody copied — its save time says nothing about when that lap ended, so pairing on it could
    join two folders that never recorded together. Such a lap keeps its time but not its moment.
    """
    clock = answer.get("lap_clock") or {}
    rows: list[tuple[int, float | None, Any]] = []
    for row in clock.get("laps") or []:
        if not isinstance(row, dict):
            continue
        number = int(row.get("number") or 0)
        if number <= 0:
            continue
        time_s = row.get("time_s")
        end = _moment(row.get("ended_utc")) if row.get("clock", True) else None
        rows.append((number, float(time_s) if isinstance(time_s, (int, float)) else None, end))
    return rows, bool(clock.get("usable")), str(clock.get("why") or "")


def _runs(left: list[tuple[int, float | None, Any]], right: list[tuple[int, float | None, Any]],
          accept) -> list[list[tuple[int, int]]]:
    """Every run of consecutive lap pairs `(left index, right index)` that `accept` matches.

    Consecutive means **the same laps pass in both recordings**: lap *n* of one folder against lap *m*
    of the other, then *n + k* against *m + k*. The two windows number their laps from their own first
    crossing, so the same physical lap can be native lap 13 and SimHub lap 3 — the *lap numbers'*
    offset is what a run holds constant, and a run has no gap in it — and a lap the driver **deleted**
    from both folders
    (`real_drives.pinned` exists because the driver does) breaks neither: the numbers jump by the same amount
    on both sides, which is what `k` allows. Longest run first, so the caller reads the best evidence
    the two folders have.
    """
    buckets: dict[int, list[tuple[int, int]]] = {}
    for li, (ln, ltime, lend) in enumerate(left):
        for rj, (rn, rtime, rend) in enumerate(right):
            if accept(ltime, rtime, lend, rend):
                buckets.setdefault(ln - rn, []).append((li, rj))
    runs: list[list[tuple[int, int]]] = []
    for offset in sorted(buckets):
        run = [buckets[offset][0]]
        for item in buckets[offset][1:]:
            step = left[item[0]][0] - left[run[-1][0]][0]
            if step > 0 and step == right[item[1]][0] - right[run[-1][1]][0]:
                run.append(item)                 # the same number of laps passed in both recordings
            else:
                runs.append(run)
                run = [item]
        runs.append(run)
    return sorted(runs, key=len, reverse=True)


def _together(left: list, right: list) -> list[tuple[int, int]]:
    """The consecutive lap pairs whose **ends** are within `DRIVE_END_S`: the deciding test."""
    runs = _runs(left, right, lambda _lt, _rt, lend, rend: lend is not None and rend is not None
                 and abs((lend - rend).total_seconds()) <= DRIVE_END_S)
    return runs[0] if runs else []


def _agree(left: list, right: list, run: list[tuple[int, int]],
           tolerance_s: float) -> list[tuple[int, int]]:
    """Of one run, the lap pairs whose times agree within `tolerance_s` — rule 4's count."""
    return [(li, rj) for li, rj in run
            if left[li][1] is not None and right[rj][1] is not None
            and abs(float(left[li][1]) - float(right[rj][1])) <= tolerance_s]


def _verdict(left: dict[str, Any], right: dict[str, Any]) -> _Verdict:
    """The whole G45 decision on two summaries: see `_same_drive` for the rule it implements.

    **Two drivers are two drives, whatever else agrees**: the native and SimHub windows of one
    drive were recorded for the same driver, so a name beside one folder and not the other, or two
    different names, refuses the pairing. A drive with no name belongs to the owner, and every drive
    recorded before the name existed has none — so the rule changes nothing on the owner's own pool
    and keeps a friend's drive from taking the owner's recording as its twin (or the other way).
    """
    if identity(left) != identity(right):
        return _Verdict(False, (f"{_drive_name(left)} and {_drive_name(right)} are not one car, track "
                                f"and layout, so nothing pairs them"))
    left_driver = str(left.get("driver") or "")
    right_driver = str(right.get("driver") or "")
    if left_driver != right_driver:
        left_who = core_driver.label(left_driver) or "the owner"
        right_who = core_driver.label(right_driver) or "the owner"
        return _Verdict(False, (f"{_drive_name(left)} was driven by {left_who} and "
                                f"{_drive_name(right)} by {right_who}: two drivers, so they are not "
                                f"one drive"))
    kinds = {_kind(left), _kind(right)}
    if len(kinds) == 1 and "" not in kinds:
        what = "native" if kinds == {"native"} else "SimHub"
        return _Verdict(False, (f"{_drive_name(left)} and {_drive_name(right)} are both {what} "
                                f"recordings: one drive is one native and one SimHub window, and two "
                                f"recordings of one sort are two drives"))
    gap = _start_gap(left, right)
    if gap is not None and abs(gap) <= SAME_DRIVE_S:
        started = ("at the same moment" if round(abs(gap)) == 0
                   else f"{_seconds(abs(gap))} apart")
        return _Verdict(True, (f"{_drive_name(left)} and {_drive_name(right)} are one native and one "
                               f"SimHub window that started {started}, so they are one drive"),
                        how="started together", gap_s=abs(gap))
    # LOCAL FIX L29 (rig 2026-12-10): the lap-by-lap comparison of two folders is kept. It is a pure
    # function of the two summaries' own fields (`_pair_print` names every one it reads), and four
    # pages asked it for the whole pool on every click: 11,142 checks for about 100 drives on one
    # Report, 0.4-0.8 s a page, growing with every drive recorded.
    if not _PAIR_MEMO_ON:
        return _lapped_together(left, right, gap)
    key = (_pair_print(left), _pair_print(right),
           SAME_DRIVE_S, DRIVE_END_S, LAP_AGREE_S, LAP_AGREE_TIGHT_S, DRIVE_LAPS)
    with _LOCK:
        hit = _PAIR_MEMO.get(key)
    if hit is not None:
        return hit
    verdict = _lapped_together(left, right, gap)
    with _LOCK:
        _PAIR_MEMO.put(key, verdict, 240 + len(verdict.reason) + 32 * len(verdict.laps))
    return verdict


#: `SIMCOACH_PAIR_MEMO=0` switches the kept comparisons off (a rig comparing pages with and without).
_PAIR_MEMO_ON = os.environ.get("SIMCOACH_PAIR_MEMO", "1").strip() != "0"

#: `(print of one summary, print of the other, the rule's five numbers)` -> the `_Verdict`. Keyed on
#: content, so an entry can never be about another version of a folder; bounded by bytes.
_PAIR_MEMO = memory.ByteCache("laps.pb.pairs")

#: One summary's print, kept for the dict object it was made from (a strong reference, so an `id`
#: cannot be reused while it is here). Small on purpose: a summary is tens of kB.
_PAIR_PRINTS: dict[int, tuple[dict[str, Any], str]] = {}
_PAIR_PRINTS_MAX = 512


def _pair_print(answer: dict[str, Any]) -> str:
    """A digest of **everything `_verdict` reads** from one summary: identity, name, source, driver,
    start, and the lap clock (each lap's number, time, end and whether it is on the clock; usable;
    why)."""
    held = _PAIR_PRINTS.get(id(answer))
    if held is not None and held[0] is answer:
        return held[1]
    clock = answer.get("lap_clock") or {}
    text = repr((identity(answer), answer.get("session_id"), answer.get("source"),
                 answer.get("driver") or "", answer.get("date_utc"),
                 [(row.get("number"), row.get("time_s"), row.get("ended_utc"), row.get("clock", True))
                  for row in (clock.get("laps") or []) if isinstance(row, dict)],
                 clock.get("usable"), clock.get("why")))
    digest = hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()
    if len(_PAIR_PRINTS) >= _PAIR_PRINTS_MAX:
        _PAIR_PRINTS.clear()
    _PAIR_PRINTS[id(answer)] = (answer, digest)
    return digest


def _lapped_together(left: dict[str, Any], right: dict[str, Any],
                     start_gap: float | None) -> _Verdict:
    """Rule 3 and 4 on their own: the same laps, ending on one clock, timed the same (G45).

    Two ways to be sure, in this order:

    * **the clock** — both folders' save times are a sequence (`core.session.lap_clock`), so the run of
      consecutive laps whose ends are within `DRIVE_END_S` really is the same physical laps; then
      `DRIVE_LAPS` of that run must agree in time within `LAP_AGREE_S`;
    * **the lap times alone**, only when the clock is not evidence (a copied folder) — and then they
      must agree within `LAP_AGREE_TIGHT_S`, three consecutive laps of them, because nothing else ties
      the two folders together.

    Anything less is no pairing, and the answer says which test came closest to passing.
    """
    left_rows, left_clock, left_why = _lap_rows(left)
    right_rows, right_clock, right_why = _lap_rows(right)
    apart = ("" if start_gap is None
             else f" and started {_seconds(abs(start_gap))} apart")
    if left_clock and right_clock:
        run = _together(left_rows, right_rows)
        agreeing = _agree(left_rows, right_rows, run, LAP_AGREE_S)
        if len(run) >= DRIVE_LAPS and len(agreeing) >= DRIVE_LAPS:
            first_left, first_right = left_rows[run[0][0]][0], right_rows[run[0][1]][0]
            gaps = [abs((left_rows[li][2] - right_rows[rj][2]).total_seconds()) for li, rj in run]
            return _Verdict(
                True,
                (f"{_drive_name(left)} lap {first_left} and {_drive_name(right)} lap {first_right} "
                 f"ended within {_seconds(max(gaps))} of each other on the clock, and "
                 f"{len(agreeing)} of the {len(run)} laps from there agree to within "
                 f"{LAP_AGREE_S:g} s, so the two folders recorded one drive"),
                how="the same laps", laps=tuple((left_rows[li][0], right_rows[rj][0]) for li, rj in run),
                gap_s=max(gaps) if gaps else None, clock=True)
        if not run:
            closest = _closest_end(left_rows, right_rows)
            return _Verdict(False, (
                f"{_drive_name(left)} and {_drive_name(right)} are one car, track and layout{apart}, but "
                f"no lap of one ends at the clock time a lap of the other ends"
                + (f" — the closest is {_seconds(closest)} apart" if closest is not None else "")
                + f", and {DRIVE_LAPS} consecutive laps within {LAP_AGREE_TIGHT_S:g} s of each other "
                  f"would be needed without that clock: the longest run is "
                  f"{len(_agree(left_rows, right_rows, _tight_run(left_rows, right_rows), LAP_AGREE_TIGHT_S))}"))
        return _Verdict(False, (
            f"{_drive_name(left)} and {_drive_name(right)} are one car, track and layout{apart}, and "
            f"{len(run)} consecutive laps of them do end on one clock, but only {len(agreeing)} of them "
            f"are within {LAP_AGREE_S:g} s of each other — {DRIVE_LAPS} are needed for the same laps"))
    why = left_why or right_why
    who = _drive_name(left) if left_why else _drive_name(right)
    run = _tight_run(left_rows, right_rows)
    if len(run) >= DRIVE_LAPS:
        first_left, first_right = left_rows[run[0][0]][0], right_rows[run[0][1]][0]
        worst = max(abs(float(left_rows[li][1]) - float(right_rows[rj][1])) for li, rj in run)
        return _Verdict(
            True,
            (f"{who}'s save times are not a clock ({why}), so the lap times alone decided it: "
             f"{_drive_name(left)} lap {first_left} on and {_drive_name(right)} lap {first_right} on "
             f"agree on {len(run)} consecutive laps, the furthest apart {worst:.3f} s, which two "
             f"drives on one track cannot do"),
            how="the lap times alone",
            laps=tuple((left_rows[li][0], right_rows[rj][0]) for li, rj in run),
            gap_s=None, clock=False)
    longest = len(run)
    return _Verdict(False, (
        f"{_drive_name(left)} and {_drive_name(right)} are one car, track and layout{apart}, but "
        f"{who}'s save times are not a clock ({why}), and their lap times alone are not exact enough "
        f"to say they are one drive: the longest run of consecutive laps within "
        f"{LAP_AGREE_TIGHT_S:g} s is {longest}, and {DRIVE_LAPS} are needed"))


def _tight_run(left: list, right: list) -> list[tuple[int, int]]:
    """The longest run whose lap times agree within `LAP_AGREE_TIGHT_S`: the no-clock test."""
    runs = _runs(left, right,
                 lambda ltime, rtime, _le, _re: ltime is not None and rtime is not None
                 and abs(float(ltime) - float(rtime)) <= LAP_AGREE_TIGHT_S)
    return runs[0] if runs else []


def _closest_end(left: list, right: list) -> float | None:
    """The smallest distance between any lap of one folder ending and any lap of the other's."""
    gaps = [abs((lend - rend).total_seconds()) for _ln, _lt, lend in left if lend is not None
            for _rn, _rt, rend in right if rend is not None]
    return min(gaps) if gaps else None


def _seconds(value: float) -> str:
    """`2 s`, `1 min 3 s` — a gap as a sentence says it, never a bare float."""
    value = abs(float(value))
    if value < 60.0:
        return f"{value:.0f} s" if value >= 1.0 else f"{value:.1f} s"
    minutes, seconds = divmod(value, 60.0)
    if minutes < 60.0:
        return f"{int(minutes)} min {seconds:.0f} s"
    hours, minutes = divmod(minutes, 60.0)
    return f"{int(hours)} h {int(minutes)} min"


def drive_pair(left: str | Path, right: str | Path, *,
               folders: Sequence[Path] | None = None) -> DrivePair:
    """Are these two folders one drive — and if not, **why not** (G45).

    The one function a page or a test asks. `_same_drive` is this decision reduced to its yes/no, so a
    page that prints `reason` cannot disagree with the answer `personal_best`, `one_copy` and
    `analysis.theory` act on. `folders` is the corpus to read the two folders in (the sessions folder
    by default), so a caller that already has one pays nothing extra for the summaries.
    """
    book = _corpus(folders)
    left, right = Path(left), Path(right)
    left_answer = book.answer(left) or {}
    right_answer = book.answer(right) or {}
    if not left_answer or not right_answer:
        missing = left if not left_answer else right
        return DrivePair(left=left, right=right, paired=False,
                         reason=f"{missing.name} cannot be read as a session folder, so it is no copy "
                                f"of {right.name if missing == left else left.name}")
    verdict = _verdict(left_answer, right_answer)
    return DrivePair(left=left, right=right, paired=verdict.paired, reason=verdict.reason,
                     how=verdict.how, laps=verdict.laps, gap_s=verdict.gap_s, clock=verdict.clock)


def pair_verdicts(folders: Sequence[Path] | None = None) -> list[DrivePair]:
    """Every folder pair on this machine that has the same car/track/layout, and its reason — paired or not.

    G45's rule 2 says only a native and a SimHub folder pair, so those are the pairs worth asking
    about — but a pair that is refused is as much an answer as one that is made, and the driver asked
    to be told why two folders stayed apart. So every same-car/track/layout pair is listed: "these two
    are one drive because their laps end on one clock", "these two are two drives because they are two
    native recordings", "these two are two drives because the save times are a copy time and the lap
    times are not exact enough". A test or a page prints the list instead of leaving the decision to be
    inferred from numbers that moved.
    """
    book = _corpus(folders)
    known: list[tuple[Path, dict[str, Any]]] = [(folder, answer) for folder, answer in _pairs(book)
                                                if all(identity(answer))]
    out: list[DrivePair] = []
    for index, (left, left_answer) in enumerate(known):
        for right, right_answer in known[index + 1:]:
            if identity(left_answer) != identity(right_answer):
                continue
            verdict = _verdict(left_answer, right_answer)
            out.append(DrivePair(left=left, right=right, paired=verdict.paired,
                                 reason=verdict.reason, how=verdict.how, laps=verdict.laps,
                                 gap_s=verdict.gap_s, clock=verdict.clock))
    return sorted(out, key=lambda pair: (str(pair.left), str(pair.right)))


def speed_traces_agree(left: str | Path, left_lap: int, right: str | Path, right_lap: int, *,
                       step_m: float = 100.0, tolerance_kmh: float = 10.0,
                       share: float = 0.9) -> bool | None:
    """Do these two laps' speed traces match? G45's rule 5 — **a check, not the deciding test**.

    The driver asked for it as the last of the five tests, and it is the one that costs something: the
    deciding tests read two summaries, this reads two lap files (0.7 s for two 25 km laps). So nothing
    on a page's path waits for it — `drive_pair` never calls it — and a test asks it of the pairs the
    rule forms, to show that the laps it paired really are one drive's.

    Both laps are sampled every `step_m` and the speeds compared where they overlap: `True` when at
    least `share` of the samples are within `tolerance_kmh` of each other, `None` when either lap
    cannot be read or records no speed at all (then there is nothing to compare, which is not a no).
    """
    from analysis import timeloss                       # lazy: analysis imports this module

    traces = {}
    for folder, number in ((Path(left), int(left_lap)), (Path(right), int(right_lap))):
        try:
            loaded = timeloss.load_chart_laps(folder, [number])
        except Exception:                                # one unreadable lap is not a no (§13 D1)
            return None
        trace = {item.number: item for item in loaded.traces}.get(int(number))
        if trace is None or not trace.has("speed_kmh"):
            return None
        traces[(folder, number)] = trace
    first, second = traces.values()
    length = min(float(getattr(first, "s1", 0.0) or 0.0), float(getattr(second, "s1", 0.0) or 0.0))
    if length <= 0.0:
        return None
    compared = agreed = 0
    distance = 0.0
    while distance <= length:
        a = first.at("speed_kmh", distance)
        b = second.at("speed_kmh", distance)
        if a is not None and b is not None:
            compared += 1
            agreed += abs(float(a) - float(b)) <= tolerance_kmh
        distance += step_m
    if not compared:
        return None
    return agreed >= share * compared


def _same_drive(left: dict[str, Any], right: dict[str, Any]) -> bool:
    """Are these two folders **one drive** recorded by two windows? (G35 (a), and G45's own rule.)

    The rig records one drive twice — the game's own window and the SimHub window — and until G45 this
    question was answered by `date_utc` alone: two folders whose windows *started* within
    `SAME_DRIVE_S`. On 2026-11-29 that was wrong for a whole evening. The native window kept recording
    in `…_1603_…-2` from 16:03, the SimHub window was restarted at 19:01 into `…_1901_…`, and the two
    weeks' worth of the same laps were two drives: the SimHub folder fed the Nordschleife ideal lap six
    sectors that no native recording could draw, so the drive offered no ideal line at all (rig F2/F5).

    The rule now, in the driver's own order (2026-12-02):

    1. same game, track, layout and car (`identity`);
    2. **one side native, the other SimHub** — nothing else pairs, so two native recordings on one
       track a minute apart stay two drives (the rig's 21:21 and 21:22 Monza), and so do two SimHub
       ones;
    3. either the two windows **started** together (`SAME_DRIVE_S`, the v0.3.19 rule, kept: it is how
       every drive pairs when both windows came up at once), or their recordings of the same physical
       laps **end at the same clock time** (`DRIVE_END_S`) — the deciding test — and at least
       `DRIVE_LAPS` consecutive lap times agree within `LAP_AGREE_S` (one lap with a jump inside it may
       differ), which is `_lapped_together`;
    4. the speed traces match — a check, not the deciding test: `speed_traces_agree` asks it, and
       answering it costs two lap reads, so nothing on a page's path waits for it.

    The clock is `core.session.lap_clock`'s: each new recording stamps `ended_utc` on every lap, and an
    old drive's lap files' save times stand in for it **only when they are a sequence** — in one folder
    lap *n* is written when lap *n* ends, so it must be written at least its own length after lap
    *n−1*. A copied folder has one save time on every lap file and says nothing; then the lap times
    alone must be exact enough to be decisive (`LAP_AGREE_TIGHT_S`), and if they are not, the two
    folders stay apart. `drive_pair` says which of these decided, and `pair_verdicts` lists every pair
    on the machine with its reason.
    """
    return _verdict(left, right).paired


def _laps_say_one_drive(left: dict[str, Any], right: dict[str, Any], *, same_name: bool) -> bool:
    """Do the counted laps of two folders allow them to be one drive, recorded by two windows?

    * **The names differ already**: the laps have to prove it. Every counted lap of the folder with the
      fewer of them is in the other one within `LAP_AGREE_TIGHT_S`, and there is at least one.
    * **The names agree**: with two counted laps or more on each side, more than half of them have to be
      in the other folder within `LAP_AGREE_S`; one lap alike is chance between two drivers of one pace.
      Of the rig's 33 pairs with that many laps 31 pass, and of 1,538 pairs of different drives 25. The
      two that do not get the name on one folder, the sentence says which, and the other is named the
      same way. A short drive has no lap to compare: there, starting together decides.
    """
    few, many = sorted(([float(row["time_s"]) for row in qualifying(answer)]
                        for answer in (left, right)), key=len)

    def agreeing(tolerance_s: float) -> int:
        return sum(1 for time_s in few
                   if any(abs(time_s - other) <= tolerance_s for other in many))

    if not same_name:
        return bool(few) and agreeing(LAP_AGREE_TIGHT_S) == len(few)
    return len(few) < 2 or 2 * agreeing(LAP_AGREE_S) > len(few)


def windows_of(folder: str | Path) -> list[Path]:
    """Every folder that recorded the same drive as `folder`, itself first, **whatever names they carry**.

    The rig records one drive in two folders. `_verdict` keeps two drivers' folders apart, so once one
    of the two is named they no longer pair, and the other would go on counting as the owner's. Naming a
    drive therefore asks here, where the names are left out of the question, and names them all.

    **Starting together is not enough here** (`_laps_say_one_drive`): two drivers in one online session
    start together too, and a friend's imported drive must never carry its name onto the owner's.
    """
    folder = Path(folder)
    with core_session.one_walk():
        names: dict[str, str] = {}

        def nameless(path: Path) -> dict[str, Any]:
            answer = summary(path)
            names[str(path)] = str(answer.get("driver") or "")
            return {**answer, "driver": "", "asked": str(path)}

        mine = nameless(folder)
        wanted = identity(mine)
        if not all(wanted):
            return [folder]
        candidates = [other for index in (_native_index, _copy_index)
                      for other in index(folder.parent).get(wanted, ()) if other != folder]
        found: dict[Path, dict[str, Any]] = {folder: mine}
        waiting = [mine]
        while waiting:
            known = waiting.pop()
            for other in candidates:
                if other in found:
                    continue
                theirs = nameless(other)
                if _same_drive(known, theirs) and _laps_say_one_drive(
                        known, theirs,
                        same_name=names[known["asked"]] == names[theirs["asked"]]):
                    found[other] = theirs
                    waiting.append(theirs)
        return list(found)


def _native_of(folder: Path, answer: dict[str, Any], folders: Iterable[Path],
               answers: dict[str, dict[str, Any]]) -> Path | None:
    if str(answer.get("source") or "") in NATIVE_SOURCES:
        return folder
    for other in folders:
        other_answer = answers.get(str(other))
        if other_answer and str(other_answer.get("source") or "") in NATIVE_SOURCES \
                and _same_drive(answer, other_answer):
            return other
    return None


#: The native folders of one sessions directory, by car/track/layout, with the stat signature it was
#: built from (`_native_index`). Reading every `session.json` of a 48-folder corpus once per page
#: render cost History 0.2 s — 0.026 s → 0.203 s, measured — and a stat of the same files costs
#: microseconds, so the index is rebuilt when (and only when) one of them moves.
#: Bounded by bytes like every other cache (design §3 F): an entry is a few kB (4 kB for this
#: machine's seven folders, measured), so what is kept is decided by what it costs.
_NATIVE_INDEX = memory.ByteCache("laps.pb.native")


def _native_signature(parent: Path) -> tuple[tuple[Any, ...], ...]:
    """`(folder, session.json size, its mtime, its driver.json size and mtime)` per session folder.

    The fingerprint a fold of a copy is cached on: it moves when a folder is added or removed and when
    any folder's `session.json` is rewritten (a lap deleted, a drive still being recorded), and when
    a drive is named or renamed (`core.driver.DRIVER_JSON`), and computing it is a directory read and
    a few dozen stats — not a summary each.

    **One walk, and inside a request none at all** (v0.3.31). This used to call
    `list_session_folders(parent)` — a whole second walk of the directory `_window_indexes` had just
    walked — and `record_answers` asks for it once per folder it answers, so the rig's History made
    1,153 walks and 379,147 `stat` calls in one render of 89 folders. The listing comes from
    `core.session`'s walk now, and the two per-folder statistics are `_folder_key`'s — which the
    corpus key asks for anyway, and which a page reads once (`core.session.one_walk`).
    """
    signature: list[tuple[Any, ...]] = []
    for folder in core_session.list_session_folders(parent):
        key = core_session._folder_key(folder)
        if key is None:                      # no session.json (a folder deleted mid-walk)
            continue
        signature.append((key[0], key[1], key[2], _driver_stamp(folder)))
    return tuple(signature)


def _driver_stamp(folder: Path) -> tuple[int, int] | None:
    """`driver.json`'s size and mtime, or None when the drive has none — the name's own identity.

    `core.driver.stamp` is the one reader; inside a request walk it is asked once per folder, so
    the signature computed per folder by `record_answers` stays a constant per folder.
    """
    return core_driver.stamp(folder)


def _window_indexes(parent: Path) -> tuple[dict[tuple[str, str, str], list[Path]],
                                           dict[tuple[str, str, str], list[Path]]]:
    """`(the native folders, the other windows)` of one sessions directory, by car/track/layout.

    Both answers cost the same read of each folder's `session.json`, so they are built together and
    kept on the directory's statistics (`_native_signature`): a page that pairs two windows and a
    page that folds a drive's copies ask for the same files. The second index is what G45 K6 asks —
    the **other windows of a drive**, whose own laps may already hold a lap of the record.

    **The walk is not what this function does any more; it is what it reads** (v0.3.31). It used to
    take two full walks of `parent` — `list_session_folders` and then `_native_signature`, which walks
    again — *before* comparing its cache, and it is called once per candidate folder, so a History
    render's cost was the square of the pool. Inside `core.session.one_walk` the index is built once
    per directory per request; outside it the listing and the signature come from one walk
    (`core.session.list_session_folders` + `_folder_key`), and the stored index answers whenever the
    signature still matches.
    """
    walk = core_session.current_walk()
    key = str(parent)
    memo: dict[str, Any] | None = None
    if walk is not None:
        memo = walk.memo.setdefault("native", {})
        if key in memo:
            return memo[key]
    signature = _native_signature(parent)
    stored = _NATIVE_INDEX.get(key, memory.MISSING)
    if stored is not memory.MISSING and stored[0] == signature:
        native, copies = stored[1], stored[2]
    else:
        native = {}
        copies = {}
        for folder in core_session.list_session_folders(parent):
            try:
                payload = read_json(folder / SESSION_JSON)
            except (OSError, ValueError):
                continue
            if str(payload.get("source") or "") in NATIVE_SOURCES:
                native.setdefault(identity(payload), []).append(folder)
            else:
                copies.setdefault(identity(payload), []).append(folder)
        _NATIVE_INDEX.put(key, (signature, native, copies))
    if memo is not None:
        memo[key] = (native, copies)
    return native, copies


def _native_index(parent: Path) -> dict[tuple[str, str, str], list[Path]]:
    """`{car/track/layout: the native folders of it}` for one sessions directory, cached on statistics."""
    return _window_indexes(parent)[0]


def _copy_index(parent: Path) -> dict[tuple[str, str, str], list[Path]]:
    """`{car/track/layout: the folders that are not native recordings}` — a drive's other windows."""
    return _window_indexes(parent)[1]


def native_windows(folder: str | Path) -> int:
    """How many **native recordings** of this folder's car/track/layout its sessions folder holds.

    G45, the store defect of v0.3.35 (rig items 4/7/8): a drive's page record
    (`laps.facts.write_drive`) holds an answer that comes from **two** folders — a copy's validity and
    weather are the native recording's (`record_answers`), so the record depends on the pool it was
    built in, while its key named only the drive. A copy laid out alone was then answered from the
    record built beside its twin, four `validity not known` rows and all.

    This is the pool half of that key: the number of native windows of this folder's car/track/layout
    in `folder.parent`, read from `_native_index` — **the index the pairing itself uses**
    (`_record_candidates`), so the count cannot disagree with the rule that decides the twin, and it
    is cached on the directory's statistics (`_native_signature`): no summary is read for it. A
    native window added or removed moves it; a new **SimHub** drive of the same track does not.

    A **native folder is its own record**: `record_answers` answers `{}` for it and no twin is ever
    merged into its answer, so its count is `0` and its key does not move when another window of its
    car/track appears — the one case where a pool fact cannot change what the record says.
    """
    folder = Path(folder)
    try:
        mine = read_json(folder / SESSION_JSON)
    except (OSError, ValueError):
        return 0
    if str(mine.get("source") or "") in NATIVE_SOURCES:
        return 0
    # the same driver's native windows only: another driver's recording of this car and track
    # can never be this drive's twin, so it must not move this drive's record either
    wanted_driver = core_driver.key(folder)
    return sum(1 for other in _native_index(folder.parent).get(identity(mine), ())
               if core_driver.key(other) == wanted_driver)


def _record_candidates(folder: Path, mine: dict[str, Any],
                       folders: Sequence[Path]) -> Iterator[tuple[Path, dict[str, Any]]]:
    """The folders of `folders` that could be this folder's record, one at a time: native, same identity.

    A generator, because the caller stops at the first one that pairs and the rest must not cost
    anything. Which folders those are comes from `_native_index` — one cached read per sessions
    directory, not one per copy — and `folders` still sets the scope, so a caller that asked about a
    handful of folders gets an answer about those and no others.

    Only another window of **the same driver** is offered: a friend's native recording of the
    same car and track is not this drive's record and its summary is never read for one.

    No summary is asked for a folder that cannot be the record, and that is also what keeps
    `core.session.summary` from calling itself: it asks here for the record of a copy, and a native
    folder's own answer never asks for anything (`record_copy` answers None for a native folder).
    """
    wanted = identity(mine)
    wanted_driver = str(mine.get("driver") or core_driver.key(folder))
    natives: set[Path] = set()
    for parent in {Path(other).parent for other in folders}:
        natives.update(_native_index(parent).get(wanted, ()))
    for other in folders:
        other = Path(other)
        if other != folder and other in natives and core_driver.key(other) == wanted_driver:
            yield other, summary(other)


def _record_found(folder: Path, mine: dict[str, Any],
                  folders: Sequence[Path]) -> tuple[Path, dict[str, Any], _Verdict] | None:
    """The folder that is this folder's record, its own answer, and the pairing that says so — or None.

    `_record_candidates` yields the native folders of this folder's car/track/layout one at a time, so
    a copy whose own drive has no native recording here costs no summary at all; the first one the
    G45 rule pairs with this folder is the record, and a copy never answers from a folder it is not
    one drive with.
    """
    for twin, theirs in _record_candidates(folder, mine, folders):
        verdict = _verdict(theirs, mine)
        if verdict.paired:
            return twin, theirs, verdict
    return None


def _same_lap(here: tuple[float | None, Any], there: tuple[float | None, Any]) -> bool:
    """Are these two laps **one physical lap**, by what the two recordings themselves state?

    Two positive pieces of evidence, either of which settles it: the two laps **end** within
    `DRIVE_END_S` of each other on the clock (the test that decides the pairing itself), or the two
    recordings **time** the lap the same, within `LAP_AGREE_S` or `LAP_SAME_SHARE` of its length — a
    recording that lost a moment inside a lap times it a little short (measured: 1.681 s on the
    rig's 940.568 s lap 14/4, 1.93 s on the 16:04 window's 252.780 s out-lap), and a lap that is a
    different lap at all differs by seconds (the 16:04 window's 0.022 s lap 11 against native lap 11's
    457.741 s). Neither known is not a no and not a yes: it is no evidence, and the lap is not tied.
    """
    time_here, end_here = here
    time_there, end_there = there
    if end_here is not None and end_there is not None \
            and abs((end_here - end_there).total_seconds()) <= DRIVE_END_S:
        return True
    if time_here is None or time_there is None:
        return False
    margin = max(LAP_AGREE_S, LAP_SAME_SHARE * max(abs(float(time_here)), abs(float(time_there))))
    # G45 K6: the share is a share of the *lap*, and on a long lap it grows past the distance a
    # different lap of the same drive can be away. `LAP_SAME_MAX_S` is the ceiling; see its own note
    # for the two measured numbers it sits between.
    return abs(float(time_here) - float(time_there)) <= min(margin, LAP_SAME_MAX_S)


def _same_numbered_lap(here: tuple[float | None, Any], there: tuple[float | None, Any]) -> bool:
    """One physical lap, where **both windows wrote the same number** for it (G45 K2, kept by K6).

    Two windows that started together (`SAME_DRIVE_S`) number their laps from the same crossing, so
    an equal number is evidence in its own right and the drive's share (`LAP_SAME_SHARE`) applies
    without `LAP_SAME_MAX_S`'s ceiling: the rig's 16:04 window times its lap 2 **3.165 s** longer
    than the native window times the same lap (471.297 s against 468.133 s — one window caught a
    moment inside the other's pause), and the two are one lap. `_same_lap` alone would refuse it, and
    the rig's own 16:04 window would then read `(conditions unknown)` on a lap the record states.

    What the share still refuses is an equal number whose time is a different lap: the 16:04
    window's lap 12 is 457.680 s against the native lap 12's 822.692 s (76 % of the lap apart), so
    from there its numbering has slipped and K2's shifted matching takes over.
    """
    if _same_lap(here, there):
        return True
    time_here, time_there = here[0], there[0]
    if time_here is None or time_there is None:
        return False
    margin = max(LAP_AGREE_S, LAP_SAME_SHARE * max(abs(float(time_here)), abs(float(time_there))))
    return abs(float(time_here) - float(time_there)) <= margin


def _record_mapping(mine: dict[str, Any], theirs: dict[str, Any],
                    verdict: _Verdict) -> dict[int, int]:
    """`{a lap of this copy: the record's lap}` for the laps shown to be one physical lap (G53).

    This is G53(A), rig check 2026-12-03 §2 A: the record's answer may be claimed for a lap of the
    copy **only where the two recordings show it is the same lap**, and nothing may be claimed for the
    rest. The offset alone was not that evidence. The rig's evening: the native 16:03 window and the
    SimHub window restarted at 19:01 are one drive, and `drive_pair` matched native laps 12–16 with
    SimHub laps 2–6 — but the offset that run gives (+10) was then applied to *every* lap, so the
    19:01 out-lap (lap 1, 311.255 s, its own rows and its own weather) was answered by native lap 11
    (a timed, valid flying lap), its in-lap (lap 7, 28.060 s) by native lap 17, and the 14:37 window's
    in-lap by an out-lap: three pages stating one lap two ways. The same extrapolation gave the 16:04
    window's 0.022 s lap 11 the native lap 11's `timed … valid`.

    Two cases, because two things can tie a lap:

    * the pairing was decided by **the same laps** (`DrivePair.laps`): that run *is* the evidence —
      each pair ended on one clock time — and it is the whole claim. A lap outside the run keeps its
      own answer, even when an offset would give it a partner;
    * the two windows **started together** (within `SAME_DRIVE_S`), so both number their laps from the
      same first crossing: the same number is the same lap, unless a recording lost its place — which
      shows as two laps of the same number that are not the same lap at all (`_same_lap`). The 16:04
      window's lap 11 is 0.022 s against the native lap 11's 457.741 s: from there its numbering has
      drifted, so laps 11–14 are its own.
    """
    here = {number: (time_s, end) for number, time_s, end in _lap_rows(mine)[0]}
    there = {number: (time_s, end) for number, time_s, end in _lap_rows(theirs)[0]}
    mapping: dict[int, int] = {}
    if verdict.how != "started together":
        for their_lap, our_lap in verdict.laps:
            if int(our_lap) in here and int(their_lap) in there:
                mapping[int(our_lap)] = int(their_lap)
        return mapping
    # A record that holds **no lap that may be a best at all** is the boundary `test_g35_pb_copies`
    # pins: the driver deleted that afternoon's laps from the native drive (or AMS2 refused them all),
    # and then the copy's own window must not answer them — a SimHub window cannot say whether a lap was
    # valid, so its 130 s lap would come back as the all-time best the native drive no longer holds. The
    # rule is the *drive's*, not a lap's: a record with some usable laps still answers its own laps only
    # where the two recordings time one lap the same, which is what keeps the 16:04 window's 0.022 s
    # fragment its own while native laps 5, 7, 8 and 12 are refused on their own terms.
    usable_rows = [row for row in (theirs.get("lap_details") or []) if isinstance(row, dict)]
    if usable_rows and not any(row.get("usable") for row in usable_rows):
        return {number: number for number in sorted(set(here) & set(there))}
    for number in sorted(set(here) & set(there)):
        if _same_numbered_lap(here[number], there[number]):
            mapping[number] = number
    # G45 K2: **a lap whose number shifted by a fragment still ties.** The two windows number their
    # laps from their own first crossing, and one of them may write a lap the other does not have at
    # all: the 16:04 window's lap 11 is a two-row wrap of 0.022 s that the native recording never
    # wrote, so from there its lap 12 is the native lap 11 — 457.680 s against 457.741 s, 0.061 s
    # apart, the same lap — and the same-number rule left it "conditions unknown". The laps the
    # same-number rule did not tie are therefore matched **in order**, by `_same_lap` alone: a
    # monotone chain that maximises how many laps the two recordings agree are the same laps, and
    # each match still has to be evidence (a lap time within `LAP_SAME_SHARE`, or two ends on one
    # clock) — the offset this yields is where the numbering slipped, never a claim about a lap.
    claimed = set(mapping.values())
    rest_here = {number: value for number, value in here.items() if number not in mapping}
    rest_there = {number: value for number, value in there.items() if number not in claimed}
    mapping.update(_aligned_laps(rest_here, rest_there))
    return mapping


def _aligned_laps(here: dict[int, tuple], there: dict[int, tuple]) -> dict[int, int]:
    """`{lap here: lap there}` for the laps a numbering shift shows are the same laps (G45 K2, K6).

    The laps must come in the same order on both sides — lap *n* of one is lap *m* of the other and
    the next match is later on both — which is what a **numbering** offset is: one window wrote a lap
    the other did not, so from there every number differs by one.

    **The closest time is matched first** (G45 K6, rig 2026-12-03). This used to take the *longest*
    chain of acceptable pairs, and on the rig's 17-lap evening that was the defect: the 16:04
    window's lap 12 (457.680 s) is **0.061 s** from the native lap 11 and **2.868 s** from the native
    lap 15, and the old 1 % tolerance (4.6 s on a 460 s lap) offered both — so a chain of three loose
    pairs (12→15, 13→16, 14→17) beat the one exact pair, and native lap 15, which the 19:01 window's
    lap 5 already holds, was tied to two copies. Now every acceptable pair is offered nearest first
    and the first one that keeps the order is the match; a lap that matches nothing keeps its own
    answer, so a two-row wrap can never be given a flying lap's verdict and a deleted lap is simply a
    gap on one side.
    """
    xs, ys = sorted(here), sorted(there)
    if not xs or not ys:
        return {}
    candidates: list[tuple[float, int, int]] = []
    for i, number_here in enumerate(xs):
        for j, number_there in enumerate(ys):
            if not _same_lap(here[number_here], there[number_there]):
                continue
            time_here, time_there = here[number_here][0], there[number_there][0]
            gap = (abs(float(time_here) - float(time_there))
                   if time_here is not None and time_there is not None else 0.0)
            candidates.append((gap, i, j))
    candidates.sort()
    matched: dict[int, int] = {}             # index into `xs`: index into `ys`
    for _gap, i, j in candidates:
        if i in matched or j in matched.values():
            continue                         # one lap of each side, claimed once
        if any((other_i - i) * (other_j - j) < 0 for other_i, other_j in matched.items()):
            continue                         # the two numberings would cross: not one offset
        matched[i] = j
    return {xs[i]: ys[j] for i, j in matched.items()}


#: One copy's answer as the **pairing** needs it: `session.json` and the lap files' clock, no reader.
#: Bounded like every other cache here and cleared by `forget()`.
_LIGHT: dict[tuple[Any, ...], dict[str, Any]] = {}


def _light_answer(folder: str | Path) -> dict[str, Any]:
    """A folder's pairing evidence read from its own files: identity, source, date, lap times, clock.

    `_verdict`, `_same_lap` and `_record_mapping` need no more than this, and a full `summary` would
    need the reader — a lap-file read per folder, on the page's path — and would ask this module for
    that folder's own record in turn (a SimHub folder's summary folds its record in), which is the
    recursion `_settled_mapping` must not have. So the other windows of a drive are answered here,
    once per change of their `session.json`.
    """
    folder = Path(folder)
    mine_driver = core_driver.key(folder)
    key = (str(folder), _folder_key(folder), mine_driver)
    if key[1] is not None and key in _LIGHT:
        return _LIGHT[key]
    try:
        payload = read_json(folder / SESSION_JSON)
    except (OSError, ValueError):
        payload = {}
    laps = [lap for lap in (payload.get("laps") or []) if isinstance(lap, dict)]
    try:
        clock = lap_clock(folder, laps)
    except Exception:                      # one unreadable folder never costs a page (§13 D1)
        clock = {"usable": False, "why": "its lap files could not be read", "laps": []}
    answer = {
        "session_id": folder.name,
        "game": payload.get("game"),
        "track": payload.get("track"),
        "layout": payload.get("layout"),
        "car": payload.get("car"),
        "source": payload.get("source"),
        "driver": mine_driver,
        "date_utc": payload.get("date_utc"),
        "lap_clock": clock,
    }
    if key[1] is not None:
        if len(_LIGHT) >= 64:
            _LIGHT.clear()
        _LIGHT[key] = answer
    return answer


def _other_copies(twin: Path, theirs: dict[str, Any], folders: Sequence[Path]) -> list[Path]:
    """The **other SimHub windows of the drive** `twin` records, among `folders` (G45 K6).

    Only windows of the same driver: another driver's SimHub folder with the same car and track is
    not part of this drive and claims none of its laps.
    """
    wanted = identity(theirs)
    if not all(wanted):
        return []
    wanted_driver = str(theirs.get("driver") or core_driver.key(twin))
    present = {Path(other) for other in folders}
    found: set[Path] = set()
    for parent in {Path(other).parent for other in folders}:
        found.update(Path(other) for other in _copy_index(parent).get(wanted, ()))
    return sorted(other for other in found if other != Path(twin) and other in present
                  and core_driver.key(other) == wanted_driver)


@dataclass(frozen=True)
class _Claim:
    """One copy's claim that one of its laps is one lap of the record (G45 K6)."""

    copy: Path
    number: int                  # the copy's own lap number
    record_lap: int              # the lap of the record it says it is
    time_s: float | None
    clock: bool                  # the two laps' ends fall on one clock time (`DRIVE_END_S`)
    gap_s: float                 # how far apart the two recordings time that lap

    def order(self) -> tuple[int, float, str]:
        """The order claims of one record lap are kept in: the clock first, then the closest time."""
        return (0 if self.clock else 1, self.gap_s, str(self.copy))


def _claims_of(copy: Path, mapping: dict[int, int], here: dict[int, tuple],
               there: dict[int, tuple]) -> list[_Claim]:
    """One copy's `{its lap: record lap}` mapping as claims with their evidence."""
    out: list[_Claim] = []
    for number, record_lap in sorted(mapping.items()):
        time_here, end_here = here[number]
        time_there, end_there = there[record_lap]
        clock = (end_here is not None and end_there is not None
                 and abs((end_here - end_there).total_seconds()) <= DRIVE_END_S)
        gap = (abs(float(time_here) - float(time_there))
               if time_here is not None and time_there is not None else float("inf"))
        out.append(_Claim(Path(copy), int(number), int(record_lap), time_here, clock, gap))
    return out


def _resolve_claims(claims: Sequence[_Claim]) -> dict[Path, dict[int, int]]:
    """`{copy: {its lap: the record's lap}}`, with **no record lap held by two different laps**.

    G45 K6, driver 2026-12-03: "one native lap must never be tied to two copies." Two windows of one
    drive claim the same record lap legitimately only when they recorded **the same physical lap** —
    the rig's 16:04 and 19:01 windows are two SimHub windows of one native drive, so a lap both hold
    is one lap. What may not happen is what the rig read: 16:04 lap 12 (457.680 s) and 19:01 lap 5
    (460.563 s) both answered as native lap 15, so one of two different laps was given the other
    lap's verdict and weather.

    So the claims of one record lap are ordered — a claim whose two ends are on one clock first, then
    the closest time, then the folder name so the answer cannot depend on which page asked first —
    and the strongest is kept. A further claim of that lap is kept only while it is the **same
    physical lap** as the one kept (`_same_lap`: two windows that recorded one lap time it the same),
    and the rest are dropped. A dropped claim is not a verdict about anything: that lap keeps its own
    answer in full, exactly as a lap the pairing never matched.
    """
    by_record: dict[int, list[_Claim]] = {}
    for claim in claims:
        by_record.setdefault(claim.record_lap, []).append(claim)
    kept: dict[Path, dict[int, int]] = {}
    for record_lap in sorted(by_record):
        winners: list[_Claim] = []
        for claim in sorted(by_record[record_lap], key=_Claim.order):
            if all(_same_lap((claim.time_s, None), (other.time_s, None)) for other in winners):
                winners.append(claim)
        for claim in winners:
            kept.setdefault(claim.copy, {})[claim.number] = claim.record_lap
    return kept


def _settled_mapping(folder: Path, mine: dict[str, Any], twin: Path, theirs: dict[str, Any],
                     mapping: dict[int, int], folders: Sequence[Path]) -> dict[int, int]:
    """`mapping`, minus the claims another window of the same drive holds with better evidence (K6).

    The copies of a drive are read from their own files (`_light_answer`), so this costs no reader
    read and cannot come back into `record_laps` for the folder it is answering.
    """
    if not mapping:
        return mapping
    there = {number: (time_s, end) for number, time_s, end in _lap_rows(theirs)[0]}
    here = {number: (time_s, end) for number, time_s, end in _lap_rows(mine)[0]}
    claims = _claims_of(folder, mapping, here, there)
    for other in _other_copies(twin, theirs, folders):
        light = _light_answer(other)
        if _kind(light) != "simhub":
            continue                         # the rule is about the two windows of one drive
        verdict = _verdict(theirs, light)
        if not verdict.paired:
            continue                         # another drive: it claims nothing of this record
        other_mapping = _record_mapping(light, theirs, verdict)
        other_rows = {number: (time_s, end) for number, time_s, end in _lap_rows(light)[0]}
        claims.extend(_claims_of(other, other_mapping, other_rows, there))
    return dict(_resolve_claims(claims).get(Path(folder), {}))


def record_laps(folder: str | Path, *,
                folders: Sequence[Path] | None = None,
                mine: dict[str, Any] | None = None) -> tuple[Path, dict[int, int]] | None:
    """`(the folder that is the record of this folder's drive, {lap here: lap there})` — or None.

    The per-lap answer G53 asks for: the record folder, and the laps of this copy the record may
    answer, one number pair at a time (`_record_mapping`). `record_copy` below is the same rule
    reduced to the numbering offset, for the callers that only need the folder or the offset; nothing
    on a page may answer a lap that is not in this mapping.
    """
    folder = Path(folder)
    corpus = _corpus(folders)
    if mine is None:
        mine = corpus.answer(folder)
    if not mine or str(mine.get("source") or "") in NATIVE_SOURCES:
        return None
    found = _record_found(folder, mine, corpus.folders)
    if found is None:
        return None
    twin, theirs, verdict = found
    mapping = _record_mapping(mine, theirs, verdict)
    return twin, _settled_mapping(folder, mine, twin, theirs, mapping, corpus.folders)


def record_copy(folder: str | Path, *,
                folders: Sequence[Path] | None = None,
                mine: dict[str, Any] | None = None) -> tuple[Path, int] | None:
    """`(the folder that is the record of this folder's drive, the lap-number offset)` — or None.

    G45, rig 2026-12-03 (H1): a SimHub window that is a **copy** of a drive whose native recording is
    on disk may not answer for that drive. The Report of the 19:01 folder called lap 5 invalid (the
    native lap 15, the same physical lap, is valid) and its weather "unknown" (the native recording
    states dry), while the same module already agreed the two folders were one drive. The rule that
    says which window is the record is `one_copy`'s, and this is the same rule asked about one folder:
    the native copy is the record, and a folder that is native itself — or whose drive has no native
    copy here — is its own record and gets None.

    A copy's lap *n* is the record's lap *n + offset*: two windows number their laps from their own
    first crossing, and the pairing's own run of matched laps says by how much the numbers differ
    (the rig's evening: SimHub lap 3 is native lap 13, so the offset is 10). When the two windows
    started together the same number is both windows' number, offset 0 (the Imola copies: the SimHub
    window's first lap file is lap 3 natively as well).

    The offset is where the numbering starts, **not a claim about every lap** (G53): which laps the
    record may answer is `record_laps`'s mapping, and a lap outside it keeps its own answer however
    well the offset would fit.

    `mine` is this folder's own summary when the caller has it (`core.session.summary` does, and asking
    for it again there would be `summary` calling itself); the corpus is used otherwise.
    """
    found = record_laps(folder, folders=folders, mine=mine)
    if found is None:
        return None
    twin, mapping = found
    # G45 K6: **the offset is where the numbering starts, and a numbering that slipped still has a
    # record.** This used to answer `None` ("no record") as soon as two offsets appeared — the
    # 16:04 window's mapping is `{1: 1, …, 10: 10, 12: 11}`, offsets 0 and 1 — while
    # `record_answers` went on answering the same copy's laps from that same record and its PB
    # carried the native window's `dry/cold` (`test_g33_pbcompare.py:548`). One answer in both
    # places: the record is the record, and the offset is the one most of the matched laps hold
    # (a tie goes to the smaller offset, so the answer cannot depend on the order of a dict).
    offsets: dict[int, int] = {}
    for here, there in mapping.items():
        offset = int(there) - int(here)
        offsets[offset] = offsets.get(offset, 0) + 1
    if not offsets:
        return twin, 0
    return twin, max(offsets, key=lambda offset: (offsets[offset], -abs(offset), -offset))


#: The fold of one copy, memoised on everything it depends on: the copy's own identity key, and the
#: `session.json` statistics of every folder beside it (the record may change without the copy
#: changing). Folding is a handful of reads; History asks for a summary of every drive it lists, so
#: without this the warm `/history` went 0.026 s → 0.203 s over 48 folders (measured).
_RECORD_ANSWERS: dict[tuple[Any, ...], dict[int, dict[str, Any]]] = {}


def _without_verdict(why_not: Any, dropped: Sequence[str]) -> str | None:
    """A lap's own sentences, minus the ones the record's verdict replaces (G53).

    `laps.classify.stated_lap` writes `why_not` as whole sentences joined with `"; "` — the coverage, a
    physical floor, a standstill (`the copy's own measurements`, which stay) and, when the verdict is
    all there is to say, a sentence naming the verdict or the kind (`the lap is not valid`, `an out-lap:
    it includes the pit lane`). Once the record has stated the verdict, a sentence that only restates
    the copy's own verdict contradicts it: the 19:01 Report printed `valid` in the validity column and
    `the lap is not valid` under "what happened" for the same lap. Those sentences are dropped and the
    measurements are kept.
    """
    text = str(why_not or "")
    if not text or not dropped:
        return text or None
    for fragment in dropped:
        text = text.replace(f"; {fragment}", "").replace(fragment, "")
    pieces = [piece.strip() for piece in text.split("; ") if piece.strip()]
    return "; ".join(pieces) or None


def record_answers(folder: str | Path, mine: dict[str, Any] | None = None, *,
                   folders: Sequence[Path] | None = None) -> dict[int, dict[str, Any]]:
    """The **record's** answer for each lap of a copy it may answer, merged onto the copy's own row.

    One rule for every page (G45, rig 2026-12-03 H1): `core.session.summary` folds these rows into the
    folder's `lap_details` (History's answer per lap) and `analysis.report` gives them to the Report's
    lap table and to its traces before a reference is chosen — so the two pages cannot state one
    physical lap two ways.

    What the record decides, because the copy's window cannot see it (a SimHub recording has no
    `lap_valid` from the game and no weather):

    * `valid` — the rig's "lap 5 invalid although native lap 15 is valid";
    * `conditions` — the drive was driven in one weather, and the native window states it;

    What it does **not** decide is the lap's **type** (G53): a lap's type is what its own rows prove,
    and two recordings of one lap can segment it differently (the rig's native lap 12 holds a 338 s
    standstill the 19:01 window's lap 2 does not, so one reads `timed` and the other `out` — and `out`
    is what that window measured: its first rows are the pit box at 297.601 m).
    * the sentence that follows from them: when the record calls a lap the copy called invalid
      **valid**, the validity sentence becomes `valid`, the rejection key is dropped, and so is a
      `why_not` that only restated the copy's verdict (`_without_verdict`).

    **Which laps**: only the ones `record_laps` shows to be the same physical lap (G53, rig §2 A).
    The key of the answer is the copy's own lap number, so a page can only replace a row it already
    has — never add one: the 16:04 window's Report printed **17 rows for 14 laps** because the
    record's laps 15–17 were written into a table of 14. A lap the mapping does not hold keeps its
    own answer, in full: the 19:01 out-lap is an out-lap, invalid, 311.255 s, and its in-lap is its
    own 28.060 s lap.

    What stays the copy's own, because it is a measurement of *this* recording: the lap's time, its
    coverage, `whole`/`possible`, `readable`, and — while **both** windows call the lap invalid — the
    sentence saying what happened (`invalid – crashed (inferred)` is the SimHub window's own account
    of a lap the native recording also rejected: two recordings of one mistake, each measured by its
    own rows). `usable` is recomputed from the merged answer with `laps.classify`'s own rule.
    """
    from laps.classify import (NOT_VALID_WHY, RECORDING_REASONS, detail_of, lap_kind,
                               state_sentence, validity_text)

    folder = Path(folder)
    key = (str(folder), _folder_key(folder), _native_signature(folder.parent))
    if key[1] is not None and key in _RECORD_ANSWERS:
        return _RECORD_ANSWERS[key]
    # LOCAL FIX L71 (rig 2026-12-11): **a fold made from a provisional answer is not remembered.**
    # While a warm-up is live a page is answered from what is stored (`core.session.stored_ok`), and
    # a drive the warm-up has not reached answers from its own `session.json`, marked `updating`.
    # A fold of such rows was kept here under the folder's key — which does not change when the
    # reader's answer arrives — so the window that had shown the list during a warm-up went on
    # showing 13 SimHub copies of the 40-drive pool with `no reader in this build` rows, unmarked,
    # until it was restarted (a new process on the same store answered right).
    provisional = core_session.stored_ok()
    record = record_laps(folder, folders=folders, mine=mine)
    if record is None:
        if key[1] is not None and not provisional:
            _remember_record_answers(key, {})
        return {}
    twin, mapping = record
    try:
        answer = summary(twin)
        twin_meta = read_json(Path(twin) / SESSION_JSON)
    except (OSError, ValueError):
        return {}
    their_rows = {int(row.get("number") or 0): row for row in answer.get("lap_details") or []
                  if isinstance(row, dict)}
    conditions = {int(lap.get("number") or 0): dict(lap.get("conditions") or {})
                  for lap in (twin_meta.get("laps") or []) if isinstance(lap, dict)}
    #: the record's **own claim** per lap, as its `session.json` wrote it down. `valid` there is what
    #: that recording stated at the time, before any reader re-read its rows — the flag G45 K4 asks
    #: for, and the one a copy may take (`claims`).
    claims = {int(lap.get("number") or 0): lap for lap in (twin_meta.get("laps") or [])
              if isinstance(lap, dict)}
    if mine is None:
        mine = summary(folder)                 # this copy's own answers, for the parts it measured
    own_rows = {int(row.get("number") or 0): row for row in (mine or {}).get("lap_details") or []
                if isinstance(row, dict)}
    out: dict[int, dict[str, Any]] = {}
    for number, twin_lap in sorted(mapping.items()):
        their = their_rows.get(int(twin_lap))
        if their is None:
            continue
        own = own_rows.get(number) or {}
        merged = dict(own) if own else dict(their)
        merged["number"] = number
        # the **type stays this window's own** (G53, rig §2 A). A lap's type is what its own rows
        # prove — where the lap began and where it ended, the pit lane's place rule, a fragment's
        # coverage — and two recordings of one lap can segment it differently: the native lap 12 of
        # the rig's evening contains a 338 s standstill the 19:01 window's lap 2 does not, which is why
        # one is read `timed` and the other `out`, and `out` is right (its first rows are the pit box
        # at 297.601 m, and the lap ran from there to the line). Taking the record's type renamed three
        # windows' laps: the 19:01 out-lap became `timed`, the 16:04 window's 0.022 s lap 11 became
        # `timed … valid`, the 14:37 in-lap became `out`.
        # G45 K4: **a verdict about the record's own rows is not a verdict about the lap.** The
        # native reader can only see the part of the drive its window recorded — the rig's 14:38
        # window started 1.970 s before the end of 14:37's 79.402 s out-lap, so its reader calls its
        # own fragment `restart`, a statement about that recording. What the record may hand to a copy
        # that recorded the whole lap is the flag **it wrote down**, not the reader's inference about
        # the rows it happened to catch: the game recorded that lap `out, valid true`.
        their_reason = str(their.get("reason") or "") or None
        stated = bool(their.get("valid"))
        claim = claims.get(int(twin_lap)) or {}
        own_valid = bool(own.get("valid", True))
        # ...and only where **this** window found nothing wrong with the lap: a copy whose own rows also
        # reject it (a standstill it measured, a crash it saw) is not rescued by the record's claim —
        # that rejection is a measurement of the lap, not a verdict about the recording.
        if (own_valid and their_reason in RECORDING_REASONS
                and "valid" in claim and bool(claim.get("valid")) != stated):
            stated = bool(claim.get("valid"))
        merged["valid"] = stated
        merged["conditions"] = conditions.get(int(twin_lap)) or dict(their.get("conditions") or {})
        merged["record_session_id"] = str(Path(twin).name)
        merged["record_lap"] = int(twin_lap)
        # the record states whether the game accepted this lap, so the copy's sentence is known again
        merged["validity_known"] = True
        dropped: list[str] = []
        if merged["valid"]:
            # the record says the lap was accepted: the copy's rejection sentence is not true of the
            # lap, so it gives way — the copy's own detail (a standstill it measured) stays
            merged["validity_text"] = "valid"
            if not own_valid:
                merged["reason"] = None
                dropped.append(NOT_VALID_WHY)
        elif own and own_valid:
            # and the other way: only the record can see that the game rejected a lap, and a copy's
            # window states `valid` for every lap it managed to read, so the lap's sentence is the
            # record's here. While **both** windows reject the lap the copy's own sentence stays — it
            # is that recording's account of what happened, measured by its own rows (G45).
            #
            # G45 K3: **one row says one thing.** What the record hands on is its reason only when the
            # reason is a measurement of **the lap** — a crash it saw on it, the track limits at the
            # row the game invalidated it on, the pit lane. `warm_up` is the native reader's reading of
            # the lap after its own restart, and printing it here gave `timed … invalid – warm-up /
            # out-lap` on one row: the row's own type (`timed`) and another window's reading of its
            # rows. The game's flag is all the two recordings share, and `game_invalid` is the
            # project's sentence for exactly that (`invalid – the game invalidated this lap`).
            if their_reason is not None and their_reason not in RECORDING_REASONS:
                merged["reason"] = their_reason
            else:
                merged["reason"] = "game_invalid"
            merged["validity_text"] = validity_text(str(merged.get("type") or "timed"), False,
                                                   merged["reason"])
        elif not merged.get("validity_text"):
            # a row with no sentence at all (the record's row was not built by `stated_lap`): an
            # invalid lap must still say so, or the chip prints nothing where the column says invalid
            merged["validity_text"] = str(their.get("validity_text") or "invalid")
        if dropped:
            merged["why_not"] = _without_verdict(own.get("why_not"), dropped)
        merged["usable"] = bool(merged.get("readable", True)
                                and merged["type"] == "timed" and merged["valid"]
                                and merged.get("time_s") is not None
                                and merged.get("possible", True) and merged.get("whole", True))
        merged["state_text"] = state_sentence(str(merged.get("validity_text") or "valid"),
                                              merged["valid"], bool(merged.get("impact")),
                                              lap_kind(merged["type"], merged.get("reason")),
                                              detail_of(merged.get("why_not")))
        out[number] = merged
    if key[1] is not None and not provisional:          # LOCAL FIX L71, see above
        _remember_record_answers(key, out)
    return out

def _remember_record_answers(key: tuple[Any, ...], answer: dict[int, dict[str, Any]]) -> None:
    """Keep one fold, and forget the oldest when the cache is full (a page asks once per drive)."""
    # LOCAL FIX L29: was 64, cleared whole when full — the rig lists 118 folders, so one History
    # render emptied it twice and no visit ever found its folds. A fold is a few kB.
    if len(_RECORD_ANSWERS) >= 4096:
        _RECORD_ANSWERS.clear()
    _RECORD_ANSWERS[key] = answer


def _pairs(corpus: _Corpus) -> list[tuple[Path, dict[str, Any]]]:
    """Every folder of the corpus with its answer, in the corpus's own order — each read once."""
    out: list[tuple[Path, dict[str, Any]]] = []
    for folder in corpus.folders:
        answer = corpus.answer(folder)
        if answer:
            out.append((Path(folder), answer))
    return out


def one_copy(pairs: Iterable[tuple[Path, dict[str, Any]]]) -> list[tuple[Path, dict[str, Any]]]:
    """One folder per drive: the native copy whenever the drive has one (G35 (a), rig 2026-12-03).

    The native window and the SimHub window of one drive record **one physical lap**, and the two
    clocks differ by a few milliseconds either way (Monza: native 105.957419, SimHub 105.956971;
    Sebring lap 8: native 131.493, SimHub 130.880). Letting both compete made the quicker window the
    PB, so the native drive's own ★ lap read "+0.613 vs all-time best" **against a lap of its own
    drive** — the rig's G35 (a). The driver's rule has always been "the windows of one drive count
    once, native copy kept"; this makes the answer obey it. A drive recorded through SimHub alone has
    no native twin here and keeps its own PB.
    """
    pairs = list(pairs)
    native = [answer for _folder, answer in pairs
              if str(answer.get("source") or "") in NATIVE_SOURCES]
    return [(folder, answer) for folder, answer in pairs
            if str(answer.get("source") or "") in NATIVE_SOURCES
            or not any(_same_drive(answer, other) for other in native)]


def personal_best(folder: str | Path, *, conditions: str = "same",
                  folders: Sequence[Path] | None = None) -> PersonalBest | None:
    """The all-time best lap for `folder`'s car, track and layout — or None when there is none.

    `conditions="same"` (the default) keeps the PB inside the condition keys the drive itself was
    driven in; `"any"` asks for the quickest lap of any conditions and sets `same_conditions` to
    False when the answer came from another one. One drive is one candidate: the native copy is the
    one that competes (`one_copy`), so this answer never names a SimHub copy's clock for a lap whose
    native recording is on disk.

    **One driver is one pool**: only the drives of `folder`'s own driver compete — a drive with
    no name belongs to the owner, and another driver's drive is never this drive's all-time best. A
    foreign drive opened on its own answers with its own driver's drives (its own lap when it is the
    only one).
    """
    folder = Path(folder)
    corpus = _corpus(folders)
    mine = corpus.answer(folder)
    if not mine:
        return None
    keys = identity(mine)
    if not all(keys):
        return None
    my_driver = str(mine.get("driver") or "")
    # G45 (rig 2026-12-03 H1): the **drive's** answers are the record's. The 19:01 SimHub copy states
    # `unknown` on every lap because its window has no weather, while the native recording of the same
    # laps states dry/cold — so asking the copy alone said "conditions unknown" about a drive whose
    # weather is on disk. `record_copy` is `one_copy`'s rule asked about one folder; for a native
    # folder (or a drive with no native copy here) it answers None and nothing changes.
    record = record_copy(folder, folders=corpus.folders)
    weather = (corpus.answer(record[0]) or {}) if record is not None else mine
    my_keys = {condition_key(row.get("conditions")) for row in qualifying(weather)}
    my_conditions = {key for key in my_keys if conditions_known(key)}
    # the **sentence** is about the drive, not about its usable laps (G40 (d), rig 2026-12-02): the
    # 15:47 native drive states `dry/cold` on every row it still holds and has no usable lap left, so
    # reading its weather off `qualifying` made the header say "conditions unknown" about a weather
    # its own recording states. A drive whose laps are all gone states none, and then it still says
    # "conditions unknown" — nothing is invented here.
    stated = {condition_key(row.get("conditions")) for row in (weather.get("lap_details") or [])
              if isinstance(row, dict)}

    stated_conditions = {key for key in stated if conditions_known(key)}
    # one drive is one candidate, and the copy that competes is the native one: the SimHub twin of a
    # drive whose native recording is on disk is not a second candidate (G35 (a)); and one driver is
    # one pool, so a friend's drive never competes in the owner's all-time best
    pairs = one_copy([(other, answer) for other, answer in _pairs(corpus)
                       if identity(answer) == keys
                       and str(answer.get("driver") or "") == my_driver])
    candidates: list[tuple[float, str, dict[str, Any], Path, dict[str, Any]]] = []
    for other, answer in pairs:
        for row in qualifying(answer):
            candidates.append((float(row["time_s"]), str(other), row, other, answer))
    if not candidates:
        return None
    same = [item for item in candidates
            if conditions_agree(condition_key(item[2].get("conditions")), my_conditions)]
    # `same` is the default pool; `any` widens it to every comparable lap, and the answer then says
    # whether the winner happens to be in the drive's own conditions
    pool = candidates if conditions == "any" else same
    if not pool:
        return None
    time_s, _name, row, other, answer = min(pool, key=lambda item: (item[0], item[1]))
    chosen_key = condition_key(row.get("conditions"))
    in_conditions = conditions_known(chosen_key) and chosen_key in my_conditions
    native = _native_of(other, answer, [pair for pair, _answer in pairs],
                        {str(pair): _answer for pair, _answer in pairs})
    drive_best = min((item[0] for item in candidates
                      if _same_drive(answer, item[4])), default=None)
    return PersonalBest(session_id=str(answer.get("session_id") or other.name),
                        folder=other, lap=int(row.get("number") or 0), time_s=time_s,
                        date_utc=str(answer.get("date_utc") or ""),
                        conditions=dict(row.get("conditions") or {}),
                        source=str(answer.get("source") or ""), same_conditions=in_conditions,
                        native_folder=native, drive_best_s=drive_best,
                        compared_keys=tuple(sorted(stated_conditions)), driver=my_driver)


def personal_bests(folders: Sequence[Path] | None = None, *,
                   per_condition: bool = False,
                   driver: str | None = core_driver.OWNER) -> list[PersonalBest]:
    """One PB per car + track + layout, fastest first — the History card, one row per track/car.

    The card is compact by the driver's decision (2026-12-02): a track and car with a dry and a wet
    best is **one** row, the quicker lap, and the row says which conditions it was driven in. A
    caller that wants a row per condition asks `per_condition=True`.

    The same "one drive is one candidate, the native copy kept" rule as `personal_best` (`one_copy`):
    the card names the lap the drive actually holds, not its SimHub twin's clock (G35 (a)).

    **Whose card**: `driver` is the key a row is kept within — `""` (the default, `OWNER`) is
    the owner's own drives and is what History shows, so another driver's quicker lap never becomes
    the owner's all-time best; a name asks for that driver's own card; `None` asks for every driver,
    one row per driver as well as per car, track and layout.
    """
    corpus = _corpus(folders)
    best: dict[tuple[str, ...], PersonalBest] = {}
    for folder, answer in one_copy(_pairs(corpus)):
        if not all(identity(answer)):
            continue
        answer_driver = str(answer.get("driver") or "")
        if driver is not None and answer_driver != driver:
            continue
        for row in qualifying(answer):
            condition = condition_key(row.get("conditions"))
            key = (identity(answer)
                   + ((answer_driver,) if driver is None else ())
                   + ((condition,) if per_condition else ()))
            time_s = float(row["time_s"])
            current = best.get(key)
            if current is not None and current.time_s <= time_s:
                continue
            best[key] = PersonalBest(
                session_id=str(answer.get("session_id") or folder.name),
                folder=folder, lap=int(row.get("number") or 0), time_s=time_s,
                date_utc=str(answer.get("date_utc") or ""),
                conditions=dict(row.get("conditions") or {}),
                source=str(answer.get("source") or ""),
                same_conditions=True,      # a card compares nothing: it states the best lap
                driver=answer_driver)
    return sorted(best.values(), key=lambda pb: pb.time_s)


def gap_to(pb: PersonalBest, time_s: float | None) -> float | None:
    """`time_s - pb.time_s`: positive is slower than the PB, negative is a new PB. None when unknown."""
    if time_s is None or not isinstance(time_s, (int, float)):
        return None
    return round(float(time_s) - pb.time_s, 3)
