"""One answer per lap (G16a): type, validity, the reason key and the sentence every page prints.

Two pages used to answer the same question two ways. History (`core.session.summary`) asked the
folder reader and `laps.classify.stated_lap`; the Report (`analysis.report.build_report`) built its
own rows from `analysis.timeloss` traces and then applied *its* rules on top — a fragment rule that
turned a pit-lane out-lap into `in`, and an "unreadable" row for a lap whose file holds two samples
although the recording states a lap and a time. On the rig's 15 sessions the two pages disagreed
about the type of at least one lap in 12 of them (rig check 2026-11-30 §3, `history-vs-report`).
v0.3.8 gave both pages this one function but only *one* of them the columns its answer needs, so
eight laps in five sessions still read `out` on History and `timed`/`in` on the Report: the lean
read History asks (`laps.read.classify_folder(lean=True)`) carried no inertia, terrain or damage and
could not tell a pit box from a barrier, so it typed every standstill inside the pit-lane window
`out`/`in`. Both reads now carry the same channels and run the same inference (`LEAN_COLUMNS`), and
`test_g16a_lean_and_full.py` compares them lap by lap on every recording in the app folder.

This module is the one place that answer is computed. It reads the laps `session.json` records and
asks `classify.stated_lap` for each — the same rule for the best lap, the reference, History and the
lap table — with the folder reader's verdict and the distance the lap's own rows cover. It does not
decide anything itself: `stated_lap` owns the physical floor (`impossible_lap_time`), the fragment
rule (`complete_fraction`), the place rule (an out-lap stays `out`, G8a) and validity (one-way: a
claim can be taken away, never granted).

What it adds over calling `stated_lap` in each page is the *source* of the two answers both pages
print, so they cannot drift apart:

* the **reason key** is the recording's own `reason` when it has one, the reader's otherwise. The
  recording is the same file for both readers, and — as of G16a — the two reads carry the same
  channels and run the same inference (`laps.read.LEAN_COLUMNS`), so the reader's key is one key;
* the **validity sentence** is derived from that key alone (`classify.REASON_LABELS`), so History
  (a `lean=True` read, L12) and the Report (a full read) print the same words for one lap.

The Report keeps its own measurements beside this answer — the driven clock, the row span, the
stall it measured, the corners it compared — because those are analysis, not a verdict. It may not
print a different *type*, *validity* or *validity sentence* for a lap than History does.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from core.session import SESSION_JSON, lap_length_m, read_json
from laps.classify import (DEFAULT, StatedLap, Thresholds, detail_of, lap_kind, state_sentence,
                           stated_lap, validity_stated)

__all__ = ["lap_answers", "lap_state"]


def lap_answers(folder: str | Path, *, verdicts: Any = None, lean: bool = True,
                read: bool = True, length: float | None = None, entries: list[dict] | None = None,
                thresholds: Thresholds = DEFAULT) -> dict[int, StatedLap]:
    """`{recorded lap number: StatedLap}` — the one answer, for every page.

    `folder` is a session folder. `verdicts` is a `laps.read.FolderVerdicts` the caller has already
    read (the Report has one: it needs the full read for its reasons, and re-reading the folder
    would double the cost of a page); without it this asks `classify_folder(folder, lean=lean)` —
    `lean=True` is History's cheap read. A folder that cannot be read at all (no `/laps` in the
    build, a folder mid-write, a damaged file) still gets an answer for every recorded lap: the
    recording's own claim, with `readable=True` left alone because nothing contradicted it.

    `length` and `entries` let a caller that already has them avoid a second read of
    `session.json`. `length` is the track length the fragment rule measures against; a folder that
    carries `track_length_m: 0.0` (both real Nordschleife drives) falls back to the length its own
    crossings measured, which is what `core.session.summary` and `analysis.series` already do —
    the three of them cannot disagree about a lap's coverage. `read=False` says "do not read the
    folder at all": the recording's own claims are the answer (a live session, a build without
    `/laps`), which is the weaker source, and the caller has already decided that.
    """
    folder = Path(folder)
    payload: dict[str, Any] = {}
    laps = entries
    if laps is None:
        try:
            payload = read_json(folder / SESSION_JSON)
        except (OSError, ValueError):
            payload = {}
        laps = [lap for lap in (payload.get("laps") or []) if isinstance(lap, dict)]
    elif "source" not in payload:
        # G45: a caller that already has the laps (the Report) still needs the folder's **source**,
        # because that is what decides whether its rows can state the game's verdict. `session.json`
        # is the small file every page already reads, so this is one more short read and never a lap
        # read — and the answer it buys is the same sentence History prints for the same lap.
        try:
            payload = read_json(folder / SESSION_JSON)
        except (OSError, ValueError):
            payload = {}

    by_recorded: dict[int, Any] = {}
    spans: dict[int, float] = {}
    # how far a whole lap runs: the track, or less of it where the finish is not the start
    track = float(length or lap_length_m(payload))
    if verdicts is None and read:
        try:
            from laps.read import classify_folder
            verdicts = classify_folder(folder, lean=lean)
        except Exception:                  # no /laps in this build, or a folder mid-write
            verdicts = None
    if verdicts is not None:
        for verdict in verdicts.verdicts:
            by_recorded.setdefault(verdicts.recorded_number(verdict.number), verdict)
        spans = dict(verdicts.spans)
        # a drive recorded before links had a name: its rows still say where a timed lap ends
        track = float(getattr(verdicts, "finish_m", 0.0) or track)
        if track <= 0:
            track = float(verdicts.observed_length_m or 0.0)

    # G45: **can this window state the game's verdict on a lap?** A native adapter reads the game's
    # own flag; a SimHub window passes on SimHub's `StatusDataBase.IsLapValid`, which is a default
    # rather than the game's answer unless the game's reader filled it (`classify.SIMHUB_SOURCE`).
    # A lap of such a window that the native record of the same drive does not answer therefore prints
    # `validity not known` instead of `valid` — `valid` itself does not move, so the PB and the ideal
    # lap keep working for a drive recorded only through SimHub (`laps.pb.qualifying`).
    states_validity = validity_stated(payload.get("source"))
    answers: dict[int, StatedLap] = {}
    for entry in laps or []:
        number = int(entry.get("number") or 0)
        answers[number] = stated_lap(entry, verdict=by_recorded.get(number),
                                     track_length_m=track, span_m=spans.get(number),
                                     validity_known=states_validity, thresholds=thresholds)
    return answers


def lap_state(lap: Mapping[str, Any]) -> str | None:
    """**The one sentence a page prints beside a lap's number** — whichever page is asking (G28).

    The driver's report of 2026-12-01: their ★ best lap read `8 ★ crashed` on Graphs and `valid` in the
    Report, because `analysis.crash` *inferred* an impact and `analysis.report.apply_crash_labels`
    wrote that inference into the lap's `reason` key — the key that means "the game threw this lap
    away" — on a lap the game had accepted. `core.serve_tabs.lap_checkboxes` then printed `reason` as
    if it were the lap's status, and the Session tab's strip and table did the same.

    So a lap's state is one sentence and this is the only place it is read from:

    * a lap that is **not valid** says so in its validity sentence (`invalid – pit entry`) — the same
      sentence the Report's and History's validity column prints, and the invalid path is exactly what
      it was before this release;
    * a lap the game **accepted** is *composed*, never replaced (the review's ruling on the first form
      of this fix): its kind first — `in-lap`, `out-lap (pit exit)` — then the detail its own rows
      carry (the physical floor of a fragment's time, a standstill), then the impact the analysis
      found: `in-lap; hit something, lap still valid`. The driver's pit-lane vocabulary never
      disappears from a page, and an impact never hides the kind of lap it happened on;
    * a normal flying lap says nothing (`None`), and no page invents something to put there.

    A lap dict that already carries `state_text` — every row `laps.classify.stated_lap` and every row
    the Report builds from it — is answered from that field, so the pages cannot drift from the
    answer. A lap dict built by hand (a test, an old cached report, a page that never went through
    `lap_answers`) is read by the same rule, never by a second one, and **never** from the reason key
    of a lap the game accepted.
    """
    if "state_text" in lap:
        text = lap.get("state_text")
        return str(text) if text else None
    valid = bool(lap.get("valid"))
    sentence = str(lap.get("validity_text") or "")
    if not valid and not sentence:
        label = lap.get("reason_label")
        reason = lap.get("reason")
        if label:
            sentence = str(label)
        elif reason:
            sentence = "invalid – " + str(reason).replace("_", " ")
        else:
            sentence = "invalid"
    return state_sentence(sentence or "valid", valid, bool(lap.get("impact")),
                          lap_kind(lap.get("type"), lap.get("reason")),
                          detail_of(lap.get("why_not")),
                          known=bool(lap.get("validity_known", True)))
