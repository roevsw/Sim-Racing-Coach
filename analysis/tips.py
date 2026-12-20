"""Coach tips in plain words — CONTRACT §7 (`Finding`) and §8 (`Tip`), from a drive's stored findings.

The findings are already in the drive's stored report: every lap's `per_lap[i]["flags"]` — the
detectors in `analysis.mistakes`, `analysis.offtrack` and `analysis.crash`, named and priced by
`analysis.report`. This module turns them into the contract's `Finding` records and works them into
the drive's top three tips (`Tip`), or the one sentence for a corner the driver picks.

What is a tip, and what is silence
----------------------------------
* The vocabulary is CONTRACT §7's frozen list. A `crash` is a lap verdict, not a finding kind, so
  it never becomes a tip; a kind outside the list is not emitted.
* A finding with no measured time value is not emitted (§7: "a finding that cannot be valued on the
  same basis is not emitted"), and a lap whose costs the report marks `costs_meaningful: false` —
  the recording stalled or jumped inside it, or it is an out- or in-lap — has no value to give.
* A tip rests only on evidence: a `medium` or `high` confidence finding (the same rule the repeated
  mistake summary uses, `analysis.mistakes.REPEATED_CONFIDENCE`) whose measured cost is above the
  accounting resolution (`analysis.report.COST_EPS_S`). A line offset that gained time is a line
  worth copying, not a mistake (`analysis.report.rank_flags`). A drive with nothing that clears the
  bar gets no tips at all: the page draws no panel rather than a sentence the data cannot support.

Determinism (CONTRACT §8)
-------------------------
Findings of the same kind at the same corner are one tip: the same mistake seen on several laps is
one sentence, and its `evidence_finding_ids` name every finding it rests on, so a page can show the
laps. A tip's `time_value_s` is the sum of its findings' values — what the mistake cost across the
drive's laps. Tips are ordered by `core.contract.TipSortKey`: `time_value_s` descending, then the
corner id (zero-padded number) ascending, then kind ascending, then the first finding id ascending —
a total order with no ties, so the same findings always give the same tips in the same order
whatever order they arrive in. The sentence itself is looked up in `PHRASE_BOOK` by its
`message_key` and depends only on the kind (and the line's direction) and the corner label.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from analysis.mistakes import PLACE_NEAREST_M, REPEATED_CONFIDENCE
from analysis.report import COST_EPS_S
from core.contract import FINDING_KINDS, Finding, Tip, TipSortKey, rank_findings

#: The smallest time value a tip may rest on: a finding smaller than the resolution of the lap
#: accounting cannot be told from the arithmetic (`analysis.report.COST_EPS_S`).
MIN_TIP_TIME_S = COST_EPS_S

#: The confidence levels a tip may rest on — the same rule the repeated-mistake summary uses.
TIP_CONFIDENCE = REPEATED_CONFIDENCE

#: How many tips a drive gets (CONTRACT §8: "the same three tips").
TIP_LIMIT = 3

#: CONTRACT §8: a tip action is one imperative sentence of at most 90 characters.
MAX_ACTION_CHARS = 90


@dataclass(frozen=True, slots=True)
class Phrase:
    """One entry of the coach's phrase book: the `input` it works and the sentence it says."""

    input: str
    action: str     # the sentence, with the corner label as {corner}
    plain: str      # the same advice without the corner, when the label would push it past 90


#: The coach's phrase book. CONTRACT §7's `message_key` is a key into this table, never a finished
#: sentence. Every kind of the frozen vocabulary has an entry; `line_offset` has two, because a
#: line that ran wide and a line that cut in are different advice. Every sentence is imperative and
#: fits `MAX_ACTION_CHARS` with a corner label of up to 35 characters (`plain` when longer).
PHRASE_BOOK: dict[str, Phrase] = {
    "early_brake": Phrase("brake", "Brake later at {corner} and carry more speed in.",
                          "Brake later and carry more speed into the turn."),
    "late_brake": Phrase("brake", "Brake earlier at {corner} and release the pedal smoothly.",
                         "Brake earlier and release the pedal more smoothly."),
    "brake_spike": Phrase("brake", "Squeeze the brake at {corner} instead of stabbing it.",
                          "Squeeze the brake instead of stabbing it."),
    "lock_up": Phrase("brake", "Ease the brake at {corner} so the wheels keep turning.",
                      "Ease the brake so the wheels keep turning."),
    "wheelspin": Phrase("throttle", "Wait for the car to sit at {corner} before full throttle.",
                        "Wait for the car to sit before full throttle."),
    "oversteer": Phrase("balance", "Be gentler with the throttle at {corner} to keep the rear.",
                        "Be gentler with the throttle to keep the rear."),
    "understeer": Phrase("balance", "Slow the turn-in at {corner}; let the nose point first.",
                         "Slow the turn-in and let the nose point first."),
    "coast_lift_to_brake": Phrase("coasting", "Stay on the throttle at {corner} until the brake point.",
                                  "Stay on the throttle until the brake point."),
    "coast_brake_to_throttle": Phrase("coasting", "Get back to throttle at {corner} without coasting.",
                                      "Get back to full throttle without coasting."),
    "over_slow_apex": Phrase("brake", "Carry more speed through {corner}: the apex was too slow.",
                             "Carry more speed through the apex."),
    "late_throttle": Phrase("throttle", "Open the throttle earlier at {corner}.",
                            "Open the throttle earlier."),
    "throttle_overlap": Phrase("throttle", "Lift off the brake fully at {corner} before the throttle.",
                               "Lift off the brake fully before the throttle."),
    "steering_correction": Phrase("steering", "Steer once and hold at {corner}; ease the corrections.",
                                  "Steer once and hold; ease the corrections."),
    "short_shift": Phrase("gear", "Hold the gear longer at {corner} before shifting up.",
                          "Hold the gear longer before shifting up."),
    "long_shift": Phrase("gear", "Shift up earlier at {corner} on the corner exit.",
                         "Shift up earlier on the corner exit."),
    "line_offset_outside": Phrase("line", "Tighten the line at {corner}: the car ran wide.",
                                  "Tighten the line: the car ran wide."),
    "line_offset_inside": Phrase("line", "Open the line at {corner}: the car cut inside.",
                                 "Open the line: the car cut inside."),
    "off_track": Phrase("line", "Stay on the road at {corner}: a wheel left the surface.",
                        "Stay on the road: a wheel left the surface."),
}


# --------------------------------------------------------------------------------------------------
# The stored report -> CONTRACT §7 findings
# --------------------------------------------------------------------------------------------------

def _float(value: Any) -> float | None:
    """A number or `None` — never a guess from a string or a bool."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _as_int(value: Any) -> int | None:
    number = _float(value)
    return None if number is None else int(number)


def corner_identifier(report: Mapping[str, Any], number: int) -> str:
    """CONTRACT §6: `{game}:{track}:{layout}:{number:03d}`."""
    return (f"{report.get('game') or ''}:{report.get('track') or ''}:"
            f"{report.get('layout') or ''}:{int(number):03d}")


def _corner_spans(report: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The drive's detected corners, in distance order, with the contract's corner id."""
    spans: list[dict[str, Any]] = []
    for corner in report.get("corners") or []:
        if not isinstance(corner, Mapping):
            continue
        number = _as_int(corner.get("id"))
        entry_m = _float(corner.get("entry_m"))
        apex_m = _float(corner.get("apex_m"))
        exit_m = _float(corner.get("exit_m"))
        if number is None or entry_m is None or apex_m is None or exit_m is None:
            continue
        label = corner.get("label") or corner.get("name") or f"T{number}"
        spans.append({"number": number, "corner_id": corner_identifier(report, number),
                      "label": str(label), "entry_m": entry_m, "apex_m": apex_m, "exit_m": exit_m})
    spans.sort(key=lambda span: (span["entry_m"], span["number"]))
    return spans


def corner_at(spans: Sequence[Mapping[str, Any]], distance_m: float) -> Mapping[str, Any] | None:
    """The corner a distance belongs to: inside its span first, else the nearest within 100 m.

    `PLACE_NEAREST_M` is `analysis.mistakes`' own bound for borrowing a corner's name: the corner
    table and the detected line are built from different laps, so a finding can start a little
    outside the reference lap's window. A finding further away than that has no corner.
    """
    for span in spans:
        if span["entry_m"] <= distance_m <= span["exit_m"]:
            return span
    best: Mapping[str, Any] | None = None
    best_gap = float("inf")
    for span in spans:
        gap = max(span["entry_m"] - distance_m, distance_m - span["exit_m"], 0.0)
        if gap <= PLACE_NEAREST_M and gap < best_gap:
            best, best_gap = span, gap
    return best


def _zone_for(span: Mapping[str, Any] | None, start_m: float, end_m: float) -> str | None:
    """CONTRACT §7's three zones: a finding before the apex is braking, after it is exit."""
    if span is None:
        return None
    if end_m <= span["apex_m"]:
        return "braking"
    if start_m >= span["apex_m"]:
        return "exit"
    return "apex"


def message_key_for(kind: str, metrics: Mapping[str, Any] | None = None) -> str:
    """The phrase-book key for a finding: the kind, or the line's direction for `line_offset`."""
    if kind == "line_offset":
        offset = (metrics or {}).get("lateral_offset_m")
        if isinstance(offset, (int, float)) and not isinstance(offset, bool) and offset < 0:
            return "line_offset_inside"
        return "line_offset_outside"
    return kind


def _scalar_metrics(evidence: Mapping[str, Any] | None) -> dict[str, float | str | None]:
    """The evidence a stored finding carries, as the contract's metric values (scalars only)."""
    out: dict[str, float | str | None] = {}
    for key, value in (evidence or {}).items():
        if value is None or isinstance(value, str):
            out[str(key)] = value
        elif isinstance(value, bool):
            out[str(key)] = "yes" if value else "no"
        elif isinstance(value, (int, float)):
            out[str(key)] = round(float(value), 4)
    return out


def findings_from_report(report: Mapping[str, Any]) -> list[Finding]:
    """Every stored finding in a drive's report as a CONTRACT §7 `Finding`, in the contract's order.

    Only findings that can be valued are emitted: a flag with no `cost_s`, a lap whose report marks
    `costs_meaningful: false` (a stall, a cut, an out- or in-lap), a `crash` (a lap verdict, not a
    finding kind) and a kind outside the frozen vocabulary are all left out. The order of
    `report["per_lap"]` and of each lap's `flags` does not matter: the result is sorted by
    `core.contract.rank_findings`, and a duplicate id can only come from two identical flags.
    """
    spans = _corner_spans(report)
    laps: dict[int, Mapping[str, Any]] = {}
    for lap in report.get("laps") or []:
        if isinstance(lap, Mapping) and _as_int(lap.get("number")) is not None:
            laps[int(lap["number"])] = lap
    records: list[dict[str, Any]] = []
    for entry in report.get("per_lap") or []:
        if not isinstance(entry, Mapping):
            continue
        number = _as_int(entry.get("number"))
        if number is None:
            continue
        lap = laps.get(number) or {}
        if str(lap.get("type") or "") == "link":
            continue                     # the road back to the start is not a lap (CONTRACT §6)
        if entry.get("costs_meaningful") is False:
            continue                     # a stall or a cut inside the lap: the cost is arithmetic
        for flag in entry.get("flags") or []:
            if not isinstance(flag, Mapping):
                continue
            kind = str(flag.get("kind") or "")
            if kind not in FINDING_KINDS:
                continue                 # `crash` is a lap verdict, not a finding kind
            cost = _float(flag.get("cost_s"))
            start_raw = _float(flag.get("distance_m"))
            if cost is None or start_raw is None:
                continue                 # §7: a finding that cannot be valued on this basis is not emitted
            start_m = round(start_raw, 1)
            end_raw = _float(flag.get("end_m"))
            end_m = round(end_raw, 1) if end_raw is not None else start_m
            span = corner_at(spans, start_m)
            metrics = _scalar_metrics(flag.get("evidence"))
            for key in ("what", "where", "sentence"):
                value = flag.get(key)
                if isinstance(value, str):
                    metrics.setdefault(key, value)
            confidence = str(flag.get("confidence") or "medium")
            if confidence not in ("high", "medium", "low"):
                confidence = "low"
            records.append({
                "lap_number": number, "kind": kind, "start_m": start_m, "end_m": end_m,
                "time_value_s": round(cost, 3), "confidence": confidence,
                "corner_id": None if span is None else span["corner_id"],
                "zone": _zone_for(span, start_m, end_m), "metrics": metrics,
                "message_key": message_key_for(kind, metrics),
                # the sort key that makes a duplicate id independent of the input order
                "_order": (start_m, end_m, kind, confidence, round(cost, 3),
                           str(metrics.get("where") or ""), str(metrics.get("sentence") or "")),
            })
    records.sort(key=lambda item: (item["lap_number"], item["_order"]))
    seen: dict[str, int] = {}
    findings: list[Finding] = []
    for item in records:
        base = f"lap{item['lap_number']:03d}:{item['kind']}:{item['start_m']:.1f}-{item['end_m']:.1f}"
        count = seen.get(base, 0) + 1
        seen[base] = count
        findings.append(Finding(
            finding_id=base if count == 1 else f"{base}#{count}",
            kind=item["kind"],
            lap_number=item["lap_number"],
            corner_id=item["corner_id"],
            zone=item["zone"],
            distance_m=item["start_m"],
            time_value_s=item["time_value_s"],
            metrics=item["metrics"],
            confidence=item["confidence"],
            message_key=item["message_key"],
        ))
    return rank_findings(findings)


def corner_labels(report: Mapping[str, Any]) -> dict[str, str]:
    """`corner_id -> label` for the drive's detected corners."""
    return {span["corner_id"]: span["label"] for span in _corner_spans(report)}


def unsupported_from_report(report: Mapping[str, Any]) -> list[str]:
    """CONTRACT §13 D2: what the tips could not use because the report does not hold it.

    An empty list is the normal answer. A drive whose report has no per-lap findings at all (the
    analysis is not in this build, or the page answered before the drive's record was written) or
    a lap whose mistake detector failed says so here, so a page never shows silence and calls it
    "no mistake".
    """
    notes: list[str] = []
    entries = [entry for entry in report.get("per_lap") or [] if isinstance(entry, Mapping)]
    if not entries:
        notes.append("tips: the drive's report holds no per-lap findings")
        return notes
    failed = sorted(_as_int(entry.get("number")) or 0 for entry in entries
                    if entry.get("flags_error"))
    if failed:
        notes.append("tips: the findings could not be worked out for lap(s) "
                     + ", ".join(str(number) for number in failed))
    if not _corner_spans(report):
        notes.append("tips: no corners were detected, so findings are named by their distance")
    return notes


# --------------------------------------------------------------------------------------------------
# Findings -> CONTRACT §8 tips
# --------------------------------------------------------------------------------------------------

def is_tip_evidence(finding: Finding) -> bool:
    """Is this finding strong enough to put a sentence in front of the driver?

    The vocabulary is CONTRACT §7's, the confidence is `medium` or `high` (a `low` finding is what
    a detector measured but did not convict — `analysis.mistakes.REPEATED_CONFIDENCE`), and the
    measured cost is above the accounting resolution (`MIN_TIP_TIME_S`). Anything else is thin
    evidence, and thin evidence says nothing.
    """
    if finding.kind not in FINDING_KINDS:
        return False
    if finding.confidence not in TIP_CONFIDENCE:
        return False
    return isinstance(finding.time_value_s, (int, float)) and finding.time_value_s > MIN_TIP_TIME_S


def _label_for(finding: Finding, labels: Mapping[str, str]) -> str:
    if finding.corner_id and finding.corner_id in labels:
        return labels[finding.corner_id]
    where = finding.metrics.get("where")
    if isinstance(where, str) and where:
        return where
    return f"{finding.distance_m:.0f} m"


def action_for(message_key: str, label: str) -> str:
    """The one imperative sentence for a phrase-book key and a corner label, at most 90 characters."""
    if message_key not in PHRASE_BOOK:
        raise KeyError(f"no phrase-book entry for {message_key!r}")
    phrase = PHRASE_BOOK[message_key]
    sentence = phrase.action.format(corner=label).strip()
    if len(sentence) > MAX_ACTION_CHARS:
        sentence = phrase.plain.strip()
    if len(sentence) > MAX_ACTION_CHARS:            # the phrase book is ours: never ship a long one
        raise ValueError(f"the phrase for {message_key!r} is longer than {MAX_ACTION_CHARS} characters")
    return sentence


def _groups(findings: Iterable[Finding]) -> list[tuple[Finding, list[Finding]]]:
    """Coachable findings grouped by (corner, kind, phrase), each group in the contract's order.

    The representative carries the group's total time so `TipSortKey` orders the tips themselves:
    `time_value_s` descending, then corner id, then kind, then the first finding id — no ties.
    """
    pooled: dict[tuple[str | None, str, str], list[Finding]] = {}
    for finding in findings:
        if not is_tip_evidence(finding):
            continue
        pooled.setdefault((finding.corner_id, finding.kind, finding.message_key), []).append(finding)
    groups: list[tuple[Finding, list[Finding]]] = []
    for (corner_id, kind, message_key), members in pooled.items():
        ordered = rank_findings(members)
        best = ordered[0]
        total = round(sum(member.time_value_s for member in members), 3)
        representative = Finding(
            finding_id=best.finding_id, kind=kind, lap_number=best.lap_number,
            corner_id=corner_id, zone=best.zone, distance_m=best.distance_m,
            time_value_s=total, metrics=dict(best.metrics), confidence=best.confidence,
            message_key=message_key)
        groups.append((representative, ordered))
    groups.sort(key=lambda item: TipSortKey(item[0]))
    return groups


def tips_from_findings(findings: Iterable[Finding], *, labels: Mapping[str, str] | None = None,
                       limit: int = TIP_LIMIT) -> list[Tip]:
    """The top `limit` tips from a list of findings (CONTRACT §8), deterministic in the input order."""
    labels = labels or {}
    tips: list[Tip] = []
    for index, (representative, members) in enumerate(_groups(findings)[:max(0, int(limit))], start=1):
        label = _label_for(representative, labels)
        phrase = PHRASE_BOOK[representative.message_key]
        tips.append(Tip(
            rank=index,
            corner_id=representative.corner_id,
            corner_label=label,
            zone=representative.zone,
            input=phrase.input,
            time_value_s=representative.time_value_s,
            action=action_for(representative.message_key, label),
            evidence_finding_ids=[member.finding_id for member in members],
        ))
    return tips


def tips_for_report(report: Mapping[str, Any], *, limit: int = TIP_LIMIT) -> list[Tip]:
    """The drive's top tips, from the findings stored in its report (CONTRACT §8)."""
    return tips_from_findings(findings_from_report(report), labels=corner_labels(report), limit=limit)


def resolve_corner(report: Mapping[str, Any], corner: int | str | None) -> tuple[str, str] | None:
    """`(corner_id, label)` for a corner the driver picked: its number, contract id or label.

    `None` when the pick names no corner of this drive — an unknown is empty, never a guess.
    """
    if corner is None or str(corner).strip() == "":
        return None
    spans = _corner_spans(report)
    text = str(corner).strip()
    if text.isdigit():
        for span in spans:
            if span["number"] == int(text):
                return span["corner_id"], span["label"]
    for span in spans:
        if span["corner_id"] == text or span["label"].casefold() == text.casefold():
            return span["corner_id"], span["label"]
    return None


def tip_for_corner(report: Mapping[str, Any], corner: int | str | None) -> Tip | None:
    """The one sentence for a corner the driver picks, or `None` when the evidence is thin.

    `corner` is the corner's number (`42`, or `"42"`), its contract id
    (`"AMS2:track:layout:042"`) or its label (`"Eschbach 1"`). The sentence is the corner's
    best-ranked tip, built from every lap's findings at that corner — the same findings give the
    same sentence whichever lap is open.
    """
    resolved = resolve_corner(report, corner)
    if resolved is None:
        return None
    wanted = resolved[0]
    here = [finding for finding in findings_from_report(report) if finding.corner_id == wanted]
    tips = tips_from_findings(here, labels=corner_labels(report), limit=1)
    return tips[0] if tips else None


def tip_to_dict(tip: Tip) -> dict[str, Any]:
    """A `Tip` as JSON (CONTRACT §10's `[Tip]`): the dataclass fields, nothing renamed."""
    return {"rank": tip.rank, "corner_id": tip.corner_id, "corner_label": tip.corner_label,
            "zone": tip.zone, "input": tip.input, "time_value_s": tip.time_value_s,
            "action": tip.action, "evidence_finding_ids": list(tip.evidence_finding_ids)}


def tip_laps(tip: Tip, findings: Mapping[str, Finding]) -> list[int]:
    """The laps a tip rests on — the `lap_number` of every finding it cites, ascending."""
    return sorted({findings[finding_id].lap_number
                   for finding_id in tip.evidence_finding_ids if finding_id in findings})


def tips_payload(report: Mapping[str, Any], *, corner: int | str | None = None) -> list[dict[str, Any]]:
    """`GET /api/sessions/{id}/tips` (CONTRACT §10): `[Tip]`, each with the `laps` it rests on.

    With `corner` given, the list holds that corner's one sentence (or is empty when the evidence
    is thin). `laps` is additive beside the contract's `Tip` fields: it is how a page shows the
    evidence's laps without carrying every finding.
    """
    if corner is not None and str(corner).strip() != "":
        one = tip_for_corner(report, corner)
        tips = [] if one is None else [one]
    else:
        tips = tips_for_report(report)
    by_id = {finding.finding_id: finding for finding in findings_from_report(report)}
    out: list[dict[str, Any]] = []
    for tip in tips:
        entry = tip_to_dict(tip)
        entry["laps"] = tip_laps(tip, by_id)
        out.append(entry)
    return out


# --------------------------------------------------------------------------------------------------
# One drive's stored record -> what a phone page needs (never builds a report)
# --------------------------------------------------------------------------------------------------

#: The stored records recently read for a phone page, by folder: a record is rebuilt when its file
#: moves (`page_report` writes it once), so its size and mtime are the whole key.
_CACHE: dict[str, tuple[tuple[Any, ...], dict[str, Any]]] = {}
_CACHE_LIMIT = 8


def _stat_key(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


def _session_meta(folder: Path) -> dict[str, Any]:
    try:
        meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    return {"session_id": folder.name, "track": meta.get("track"), "layout": meta.get("layout"),
            "car": meta.get("car"), "date_utc": meta.get("date_utc")}


def _stored_report(folder: Path) -> dict[str, Any] | None:
    """The drive's stored report, or `None` when there is none this build can read — never built here."""
    try:
        from laps import facts
    except ImportError:
        return None
    try:
        return facts.read_drive(folder)
    except Exception:                    # an unreadable record is a drive without one, never a crash
        return None


def drive_tips(folder: str | Path, *, corner: int | str | None = None,
               limit: int = TIP_LIMIT) -> dict[str, Any]:
    """The tips of one finished drive, read from the drive's stored report.

    The answer is `{ready, session_id, track, layout, car, date_utc, tips, corners, corner,
    unsupported, note}`: `ready` is `False` when the drive has no stored report yet — this never
    builds one, so a phone request costs one small JSON read and the return of a cached dict.
    `tips` is the top three (with `laps`), `corners` is the picker's list
    `[{number, corner_id, label}]`, `corner` is `{"picked", "sentence", "tip"}` when the page was
    asked for one corner (`sentence` is `None` when the evidence there is thin), and `unsupported`
    is `unsupported_from_report`'s list (CONTRACT §13 D2).
    """
    folder = Path(folder)
    record_path = None
    try:
        from laps import facts
        record_path = facts.drive_path(folder)
    except Exception:
        record_path = None
    key = (str(folder), None if record_path is None else _stat_key(record_path),
           _stat_key(folder / "session.json"), str(corner) if corner is not None else "", int(limit))
    cached = _CACHE.get(str(folder) + "|" + str(corner) + "|" + str(limit))
    if cached is not None and cached[0] == key:
        return cached[1]
    report = _stored_report(folder)
    if report is None:
        payload: dict[str, Any] = {
            **_session_meta(folder), "ready": False, "tips": [], "corners": [],
            "corner": None, "unsupported": [], "note": "the drive's report is not ready yet",
        }
    else:
        spans = _corner_spans(report)
        by_id = {finding.finding_id: finding for finding in findings_from_report(report)}
        tips = [tip_to_dict(tip) | {"laps": tip_laps(tip, by_id)}
                for tip in tips_for_report(report, limit=limit)]
        picked = None
        if corner is not None and str(corner).strip() != "":
            one = tip_for_corner(report, corner)
            picked = {"picked": str(corner),
                      "sentence": None if one is None else one.action,
                      "tip": None if one is None else (tip_to_dict(one) | {"laps": tip_laps(one, by_id)})}
        payload = {
            "session_id": report.get("session_id") or folder.name,
            "track": report.get("track"), "layout": report.get("layout"),
            "car": report.get("car"), "date_utc": report.get("date_utc"),
            "ready": True,
            "tips": tips,
            "corners": [{"number": span["number"], "corner_id": span["corner_id"],
                         "label": span["label"]} for span in spans],
            "corner": picked,
            "unsupported": unsupported_from_report(report),
            "note": "",
        }
    cache_key = str(folder) + "|" + str(corner) + "|" + str(limit)
    if len(_CACHE) >= _CACHE_LIMIT and cache_key not in _CACHE:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[cache_key] = (key, payload)
    return payload


def newest_drive(sessions_dir: str | Path) -> Path | None:
    """The newest **finished** drive in `sessions_dir`, or `None`: one being recorded has no tips yet."""
    from core.session import list_session_folders

    for folder in list_session_folders(Path(sessions_dir)):
        if (folder / "session.json").is_file() and not (folder / "session.inprogress").exists():
            return folder
    return None


def recent_drives(sessions_dir: str | Path, *, limit: int = 5) -> list[dict[str, Any]]:
    """The newest finished drives' names and identity, for a phone page's picker (small `session.json` reads)."""
    from core.session import list_session_folders

    out: list[dict[str, Any]] = []
    for folder in list_session_folders(Path(sessions_dir)):
        if not (folder / "session.json").is_file() or (folder / "session.inprogress").exists():
            continue
        out.append(_session_meta(folder))
        if len(out) >= max(1, int(limit)):
            break
    return out
