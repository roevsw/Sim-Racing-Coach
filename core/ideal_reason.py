"""G50 — the sentence a page prints where the ideal lap would be, when there is no ideal lap at all.

`analysis.theory.theoretical_best` answers `None` when there is nothing to add up: no qualifying lap of
the drive in scope, no readable sector grid, or no sector measured anywhere. A `None` carries no object
to hang a reason on, so the reason cannot come from the module that refused — `untrusted_because` is
for a sum it *has* and will not quote (G35d) — it has to be built where the call is made. Both pages
that make that call ask here, so the Report's sentence and the Lines tab's cannot say two things.

The rig's 15:47 Nordschleife drive is the case (v0.3.19 check, F1): the driver deleted the crash lap
and every lap the drive still holds is refused, so the Report printed "No timed lap to compare against
the best yet." and then nothing at all — no ideal lap and no reason. v0.3.19's reply said the page
would say why.

**Which rule refused every lap** is `laps.pb.qualifying`'s, not a second rule. The decision is that
function itself (`qualifying(answer)` is empty); `refused_by()` only puts the *first* refusal of each
lap into the driver's words, walking `qualifying`'s five checks in its own order: a timed lap, valid
and usable, the rows cover a whole lap (`whole`), a time a whole lap of this track could have
(`possible`), and a time at all. `tests/test_g49_g50_sentences.py` holds the two answers together over
every lap of every drive on the machine, so the sentence a page prints and the rule that produced the
`None` cannot drift apart.

**No number is invented.** The sentence names the laps and the rule and prints no ideal time: the
answer to "what is my ideal lap?" is exactly what the drive cannot give. The percentage it may print is
the driver's own data, from `StatedLap`'s answer (`coverage`), not a new measurement.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

from core.session import summary
from laps import pb as laps_pb
from laps.classify import lap_kind

__all__ = ["NOTHING", "nothing_to_sum", "refused_by"]

#: The two words every one of these sentences starts with, so a page and a test can recognise the
#: answer without pinning the rest of the sentence.
NOTHING = "nothing to sum"

#: How many laps the sentence names before it summarises the rest. A page's paragraph is not the lap
#: table; the driver can read the other laps there.
NAMED_LAPS = 3

#: The five rules of `laps.pb.qualifying`, as a page says them (G46 is closed: nothing here loosens one
#: of them, and no lap is let through by naming a rule).
RULES = "timed, valid, usable, whole and possible for the track's length"


def _article(word: str) -> str:
    return "an" if word[:1].lower() in "aeiou" else "a"


def refused_by(row: dict[str, Any]) -> str | None:
    """The first rule of `laps.pb.qualifying` that refuses this lap, in the driver's words.

    `None` when the lap passes every one of them — the same lap `qualifying` keeps. The order is
    `qualifying`'s own (type, valid and usable, whole, possible, a time), so the sentence names the
    rule that actually stopped the lap rather than one further down a list. Each phrase is meant to
    follow "lap N": `lap 4 covers only 89 % of the lap, not a whole lap`.
    """
    if not isinstance(row, dict):
        return "is not a lap"
    if str(row.get("type") or "") != "timed":
        kind = lap_kind(row.get("type"), row.get("reason"))
        article = "the" if row.get("type") == "link" else _article(kind)
        said = f"is {article} {kind}, not a timed lap" if kind else "is not a timed lap"
        coverage = row.get("coverage")
        if row.get("whole") is False and isinstance(coverage, (int, float)):
            # the rig's 15:47 lap 4: the rows stop at 89 % of the track, which is *why* the reader
            # typed it an in-lap — said with the driver's own percentage
            said += f" (its rows cover {float(coverage) * 100:.0f} % of the lap)"
        return said
    if not row.get("valid"):
        return f"is {row.get('validity_text') or 'invalid'}"
    if not row.get("usable"):
        # the authority's own detail, cut at its first colon: a page paragraph is not the place for
        # the whole physical-floor sentence (`25.329 s cannot be a lap of 25,389.4 m: even at …`)
        detail = str(row.get("why_not") or "").split(":")[0].strip()
        return f"is not usable as a reference ({detail})" if detail else "is not usable as a reference"
    if row.get("whole") is False:
        coverage = row.get("coverage")
        if isinstance(coverage, (int, float)):
            return f"covers only {float(coverage) * 100:.0f} % of the lap, not a whole lap"
        return "does not cover a whole lap"
    if row.get("possible") is False:
        return "is timed at a time no whole lap of this track could have"
    time_s = row.get("time_s")
    if not isinstance(time_s, (int, float)) or not time_s > 0:
        return "has no recorded lap time"
    return None


def _folder_list(folders: Sequence[str | Path] | None) -> list[Path] | None:
    """The folders the Report's own ideal-lap call uses, when the caller did not hand them over.

    `core.serve.SESSIONS_DIR` is the app's sessions folder, read at call time — the same one
    `core.ideal_overlay.report_folders()` reads — so a test (or an import) that points the app at
    another folder points this sentence there too. The import is late because `core.serve` imports
    `core.serve_tabs`, which is one of the two callers.
    """
    if folders is not None:
        return [Path(folder) for folder in folders]
    try:
        from core import serve
        from core.session import list_session_folders

        return list_session_folders(serve.SESSIONS_DIR)
    except Exception:                      # no sessions folder is a weaker sentence, never a 500
        return None


def _no_sector(folder: Path, folders: list[Path] | None) -> str:
    """Why a drive that *has* qualifying laps still added up to nothing: the grid, not the laps."""
    shape: Any = None
    try:
        from analysis import theory

        book = laps_pb._corpus(folders)
        shape = theory._corpus(book.folders).grid(folder) if folder in book.folders else None
    except Exception:                      # the grid is what the caller has just failed to measure
        shape = None
    if shape is None:
        return (f"your ideal lap — {NOTHING}: no 200 m sector of this drive could be measured "
                f"(its lap files carry no distance axis, or there are no rows to cut into sectors)")
    return (f"your ideal lap — {NOTHING}: every sector this drive and the drives it may be compared "
            f"with could measure was a recording fault rather than a stretch of tarmac")


def nothing_to_sum(folder: str | Path, *, folders: Sequence[str | Path] | None = None) -> str:
    """**Why there is no ideal lap for this drive**, as one sentence a page can print.

    Called where `analysis.theory.theoretical_best` answered `None`, so it never asks that question a
    second time: it reads the drive's own answer (`core.session.summary`, cached) and says which of
    the ways to `None` this drive took. An empty string when it cannot say anything, so a caller
    prints nothing rather than half a sentence — a page never fails because a drive is unreadable
    (CONTRACT §13 D1).
    """
    folder = Path(folder)
    try:
        answer = summary(folder)
    except Exception:                      # a folder mid-write, or one that is not there
        answer = {}
    if not isinstance(answer, dict) or not answer:
        return (f"your ideal lap — {NOTHING}: this drive's recording could not be read, so there is "
                f"no lap to measure a sector on")
    if not all(laps_pb.identity(answer)):
        return (f"your ideal lap — {NOTHING}: the drive does not say which car, track and layout it "
                f"is, and an ideal lap is added up only within one car, track and layout")
    rows = [row for row in (answer.get("lap_details") or []) if isinstance(row, dict)]
    if not rows:
        return (f"your ideal lap — {NOTHING}: this drive's recording lists no laps to add up")
    if laps_pb.qualifying(answer):
        # the laps are fine, so it is the sector grid that could not be measured
        return _no_sector(folder, _folder_list(folders))

    said: list[str] = []
    for row in rows[:NAMED_LAPS]:
        why = refused_by(row)
        if why:
            said.append(f"lap {row.get('number')} {why}")
    rest = len(rows) - len(said) if len(rows) > NAMED_LAPS else 0
    if rest:
        said.append(f"and {rest} more lap{'s' if rest != 1 else ''}")
    named = "; ".join(said) if said else "no lap of it is a timed lap that may be compared"
    return (f"your ideal lap — {NOTHING}, because no lap of this drive may be compared: {named}. "
            f"The ideal lap is built only from laps that are {RULES}, and this drive has none.")
