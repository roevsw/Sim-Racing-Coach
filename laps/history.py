"""History's two new numbers (G33 items i and j): the PB card, and every drive's gap to the PB it faced.

The driver compares laps inside one drive; the fastest lap of a car on a track is usually in an
**earlier** drive. History is where the driver goes to see that, and it asks this module two questions:

* **(i) "what is the best lap I have ever driven here?"** — `pb_card` answers with one card per car +
  track + layout (+ condition key): the time, the date it was driven, and a **link that opens that
  very lap**. The link is the route the page already has — `/session/<id>?lap=N&tab=report`
  (`core.serve.session_page` takes `lap` and `tab`, and the Report it opens prints "Where the time
  went — lap N vs lap R" for that N) — so a card needs no new route and no new parameter;
* **(j) "how far off was I then?"** — `pb_history` answers with one row per drive and condition key:
  the drive's best lap, the PB **as it stood then**, and the gap between them. "Then" is the best
  lap of every drive **strictly earlier** in the folder-name order — the rule History's own badge
  already uses (`core.serve.new_best_ids`): a drive is judged against the drives that existed when it
  was recorded, so the trend is visible and a lap driven tomorrow cannot rewrite what last week's
  drive was up against. A drive with nothing earlier to be compared with has **no** gap (`None`, and
  `was_pb` False), never a gap of zero.

**Nothing here is printed yet.** The driver decides where the card and the gap go on the page; this
release builds the data and pins it with tests. No page module imports this one.

**Which lap may be a PB, which laps compete, whether the conditions match, and how the gap is
computed are `laps.pb`'s** (CONTRACT §"Comparisons", and the L18 lesson: a part-lap the game called
valid is never one). They are imported, never re-derived: `qualifying` filters the laps, `identity`
is the car/track/layout key, `condition_key` is the conditions key, `_same_drive` is the "native and
SimHub recorded one drive" rule, `gap_to` is the arithmetic a page prints, and `_clock`/`_short_date`
are the formatters behind `PersonalBest.label()` — so a card and a label can never print two clocks
for one lap. A second copy of a rule is how two pages come to disagree.

**Cost (G15).** The corpus is `laps.pb`'s own cache, keyed on the folders' identity, so the first
ask reads each folder once (`core.session.summary`, which is itself stored per folder by
`core.verdicts`) and every later ask is a dictionary lookup plus a walk over the answers it already
holds. Nothing here opens a lap file, and nothing here reads a folder twice.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import quote

from laps.pb import (
    NATIVE_SOURCES,
    PersonalBest,
    _clock as format_clock,
    _corpus,
    _kind,
    _same_drive,
    _short_date as format_date,
    condition_key,
    conditions_known,
    gap_to,
    identity,
    one_copy,
    personal_best,
    personal_bests,
    qualifying,
)

#: The tab the card's link opens. It is the page's first tab, so the link lands where the driver
#: already reads a lap, and it is written down here because the card is what a page will print.
CARD_TAB = "report"


def session_link(session_id: str, lap: int) -> str:
    """`/session/<id>?lap=N&tab=report` — the page that draws that lap, spelled the page's own way.

    `core.serve.session_page(session_id, lap=..., tab=...)` is the route: `lap` is the lap its Report
    analyses ("Where the time went — lap N vs lap R") and `tab=report` is the tab it opens on. The id
    is a folder name and is percent-encoded, because a track with a space in it would otherwise cut
    the path short.
    """
    return f"/session/{quote(str(session_id), safe='')}?lap={int(lap)}&tab={CARD_TAB}"


def _identity(answer: dict[str, Any] | None) -> tuple[str, str, str]:
    """The card's car, track and layout: `laps.pb.identity` of the folder the PB was driven in."""
    return identity(answer or {})


def _card(best: PersonalBest, answer: dict[str, Any] | None) -> dict[str, Any]:
    """One PB as a card: the time, the date it was driven, the link, and where it came from."""
    car, track, layout = _identity(answer)
    return {
        "session_id": best.session_id,
        "lap": best.lap,
        "folder": str(best.folder),
        "native_folder": str(best.native_folder) if best.native_folder is not None else None,
        "time_s": best.time_s,
        "clock": format_clock(best.time_s),
        "date_utc": best.date_utc,
        "date": format_date(best.date_utc),
        "label": best.label(),
        "href": session_link(best.session_id, best.lap),
        "car": car,
        "track": track,
        "layout": layout,
        "conditions": dict(best.conditions),
        "condition_key": best.condition_key,
        "same_conditions": best.same_conditions,
        "source": best.source,
        "drive_best_s": best.drive_best_s,
        "drive_gap_s": gap_to(best, best.drive_best_s),
    }


def pb_card(folder: str | Path, *, conditions: str = "same",
            folders: Sequence[Path] | None = None) -> dict[str, Any] | None:
    """The card for `folder`'s car, track and layout — or None when there is no PB to show.

    `conditions="same"` (the default) keeps the card inside the conditions the drive itself was
    driven in and `same_conditions` then says whether it did; `conditions="any"` is the driver's
    opt-in and the card says so. Everything else is `laps.pb.personal_best`'s: only a whole, valid,
    timed, possible lap, only the same car/track/layout, one drive counted once when both windows
    recorded it, and a deleted drive handing the card to the next best.
    """
    best = personal_best(folder, conditions=conditions, folders=folders)
    if best is None:
        return None
    return _card(best, _corpus(folders).answer(best.folder))


def pb_cards(folders: Sequence[Path] | None = None, *,
             driver: str | None = "") -> list[dict[str, Any]]:
    """The History card rows: **one per car + track + layout**, fastest first (driver, 2026-12-02).

    The card is compact by the driver's decision: a track and car with a dry and a wet best is one
    row — the quicker lap — and the row says which conditions it was driven in. `laps.pb.personal_bests`
    already answers that; this dresses the answer as a card. A drive recorded twice — native and
    SimHub — is one drive, and the native copy is filled in from the drive fold here, because
    `personal_bests` answers per key and carries no `native_folder`, while the Lines tab needs the
    folder that has x/z (B7).

    **Whose card**: `driver` is the driver key the rows are kept within (`laps.pb.personal_bests`'
    own rule): `""` (the default, the owner) is the owner's card; a profile's name asks for that
    profile's card; `None` asks for every driver, one row per driver as well as per car, track and
    layout.
    """
    corpus = _corpus(folders)
    natives = {str(folder): _native_copy(drive)
               for drive in _fold(corpus) for folder, _answer in drive.copies}
    cards = []
    for best in personal_bests(folders, driver=driver):
        card = _card(best, corpus.answer(best.folder))
        if card["native_folder"] is None:
            native = natives.get(str(best.folder))
            card["native_folder"] = str(native) if native is not None else None
        cards.append(card)
    return cards


@dataclass
class _Drive:
    """One drive: every copy of it on disk, and its best qualifying lap in each condition key."""

    identity: tuple[str, str, str]
    #: the earliest folder name of the drive: where the drive sits in History's own order
    order: str
    copies: list[tuple[Path, dict[str, Any]]] = field(default_factory=list)
    bests: dict[str, PersonalBest] = field(default_factory=dict)
    #: condition key -> the session ids of the copies that have a qualifying lap in it, so a page
    #: listing folders can find a drive's row without knowing how the drive was folded
    sources: dict[str, list[str]] = field(default_factory=dict)
    #: whose drive it is (`core.driver.key`); every copy of one drive is the same driver's, so
    #: the trend's "PB as it stood then" is kept within one driver and one car, track and layout
    driver: str = ""


def _fold(corpus: Any) -> list[_Drive]:
    """The corpus's folders folded into drives, earliest folder name first.

    Two copies of one drive — the native window and the SimHub window, same car/track/layout — are one
    drive (`laps.pb._same_drive`), so the trend cannot report the SimHub copy of an afternoon as a new
    best over the native copy of the same afternoon. A folder that cannot say its car, track and
    layout is not in a trend at all: there is nothing it could be compared with (CONTRACT
    §"Comparisons").

    **A folder is tested against every copy of a drive, not only against its first** (G45, rig
    2026-12-03 H1). On 29 Nov the evening was `…_1603_…` (SimHub, 0 laps), `…_1603_…-2` (native, 17),
    `…_1604_…` (SimHub, 14) and `…_1901_…` (SimHub, 7 — the SimHub window was restarted at 19:01):
    comparing each folder with `copies[0]` alone meant every later SimHub window was measured against
    the first SimHub folder, refused as "both SimHub recordings", and never compared with the native
    one. One drive there is **one native and two SimHub recordings**, and before this fix it was two
    drives for History — the 19:01 row kept a "+9.756 s vs the PB then" that belongs to the drive.

    Two things are preserved from the rule as it was: a drive never takes a **second native**
    recording (two native windows on one track a minute apart are two drives — the rig's 21:21 and
    21:22 Monza), and a folder joins only when `_same_drive` says so about one of the drive's copies.
    The second guard is why the SimHub windows can join through the native copy without any of them
    being paired to each other: two SimHub recordings are still two drives when no native one recorded
    with them.

    **A folder that pairs with copies in two drives joins the drives, not the first of them** (J1,
    rig 2026-12-03): the grouping may not depend on which folder sorts first. Monza that evening was
    `…_2121_…` (SimHub, **0 laps**), `…_2121_…-2` (SimHub, 7) and `…_2122_…` (native, 8). The native
    window started 19 s after the SimHub one, so `drive_pair` pairs them — and it also pairs the
    native with the empty SimHub folder, which started 2 s before it. The empty folder sorts first,
    so when the native arrived the old loop stopped at the **first** drive that accepted it (the one
    holding nothing but the empty window) and `…_2121_…-2` was left as a drive of its own: History
    read "best 1:52.249 · **+1.636 s vs the PB then**" on it, against a native lap (110.613) that
    window never recorded. So the folder is tested against **every** drive (`_joins`) and the drives
    it pairs with are merged, which is the same answer the 29 Nov evening gets by name order. The
    merge keeps `_joins`'s guard: two drives that each hold a native recording are not merged (a
    folder that pairs with both then joins the first, which is History's own order), so no drive ever
    holds two native windows.
    """
    drives: list[_Drive] = []
    for folder in sorted(corpus.folders, key=lambda path: path.name):
        answer = corpus.answer(folder)
        if not answer or not all(identity(answer)):
            continue
        joined = [drive for drive in drives
                  if drive.identity == identity(answer) and _joins(drive, answer)]
        if not joined:
            drives.append(_Drive(identity(answer), folder.name, [(folder, answer)],
                                 driver=str(answer.get("driver") or "")))
            continue
        host = joined[0]
        for other in joined[1:]:
            if _merge(host, other):
                # by identity: two drives are never equal, but `list.remove` would compare the whole
                # copy lists, and this is the one place a drive moves
                drives = [drive for drive in drives if drive is not other]
        host.copies.append((folder, answer))
        host.order = min(host.order, folder.name)
        host.copies.sort(key=lambda pair: pair[0].name)
    return drives


def _merge(host: _Drive, other: _Drive) -> bool:
    """Fold `other`'s copies into `host` — unless together they would hold two native recordings.

    `_fold`'s one folder, two drives case. Every copy the two drives already hold stays a copy of one
    drive, which is what the folder in hand says: it pairs with a copy in each of them
    (`laps.pb._same_drive`), so the drive recorded once is one drive however the windows were split.

    The one thing a merge may not do is what no folder may do either: put a **second native** window
    in one drive (`_joins`). Two native recordings are two drives (the rig's 21:21 and 21:22 Monza),
    and a SimHub window that started within `SAME_DRIVE_S` of both of them pairs with both — folding
    them would make one drive of two recordings of the same car on the same track a minute apart.
    Then nothing is merged and the folder joins the first of them, which is History's order.
    """
    natives = [folder for folder, answer in host.copies + other.copies
               if _kind(answer) == "native"]
    if len(natives) > 1:
        return False
    host.copies.extend(other.copies)
    host.order = min(host.order, other.order)
    return True


def _joins(drive: _Drive, answer: dict[str, Any]) -> bool:
    """Is this folder one of the drive's copies? Asked of every copy, and never of a second native.

    `_fold`'s rule, in one place, so the reason a folder joins (or does not) is one sentence: one
    native and one SimHub window are one drive, and a second window of the sort the drive already has
    joins only when it recorded the same laps as a copy of the other sort — which is exactly what
    `laps.pb._same_drive` answers.
    """
    if _kind(answer) == "native" and any(_kind(other) == "native"
                                         for _folder, other in drive.copies):
        return False
    return any(_same_drive(other, answer) for _folder, other in drive.copies)


def _drives(corpus: Any) -> list[_Drive]:
    """The drives, each with its best qualifying lap in every condition key (see `_fold`)."""
    drives = _fold(corpus)
    for drive in drives:
        drive.bests, drive.sources = _best_by_condition(drive)
    return drives


def _native_copy(drive: _Drive) -> Path | None:
    """The drive's native copy, when it has one: the only source with x/z for the Lines tab (B7)."""
    return next((folder for folder, answer in drive.copies
                 if str(answer.get("source") or "") in NATIVE_SOURCES), None)


def _drive_weather(drive: _Drive) -> str | None:
    """The weather **the drive** was driven in — the record copy's, when it states exactly one (G45).

    A SimHub window states no weather (`unknown`), so on the rig every lap of the 19:01 copy landed in
    the `unknown` key while the drive's own row was the native recording's `dry/cold` — one drive
    listed under two weathers, and a page looking for the folders of the `dry/cold` row never found
    the copy. One drive is one weather: the record's, and nothing at all when the record states none
    or more than one (a drive with a dry and a wet part is not one key, and this does not invent one).
    """
    native = _native_copy(drive)
    if native is None:
        return None
    answer = dict(drive.copies).get(native) or {}
    keys = {condition_key(row.get("conditions")) for row in (answer.get("lap_details") or [])
            if isinstance(row, dict)}
    known = {key for key in keys if conditions_known(key)}
    return known.pop() if len(known) == 1 else None


def _best_by_condition(drive: _Drive) -> tuple[dict[str, PersonalBest], dict[str, list[str]]]:
    """The drive's quickest qualifying lap in each condition key, with its native copy carried.

    `laps.pb.qualifying` decides what may be one (whole, valid, timed, possible — L18), and the
    tie-break is the foundation's: the quicker time, then the earlier folder name. `native_folder`
    is the drive's native copy when it has one, because only that source has x/z for the Lines tab
    (B7); a drive recorded through SimHub alone carries None rather than claiming a copy it has not.

    **One physical lap is one lap here too** (G35 (a), rig 2026-12-03). Which copies may give the
    drive its best is `laps.pb.one_copy`'s answer — the native copy when the drive has one — and not
    "whichever window timed it a hair quicker". Without this the drive's own row and the all-time
    best were two rules for one question: on Sebring the row read 2:10.880 from the SimHub window
    while the PB was the native copy's 2:11.493, so History showed the drive **beating by 0.613 s
    the record that is its own lap**. A SimHub-only drive still answers with its own clock.

    `sources` still lists **every** folder of the drive that holds a lap in the key: History lists
    folders, so a page needs to know which row belongs to the folder it is printing. A copy that
    states no weather of its own is listed under **the drive's** (`_drive_weather`): one drive is one
    weather, and a page looking for the folders of a `dry/cold` row must find the SimHub copy too.
    """
    native = _native_copy(drive)
    weather = _drive_weather(drive)
    countable = {folder for folder, _answer in one_copy(drive.copies)}
    bests: dict[str, PersonalBest] = {}
    sources: dict[str, list[str]] = {}
    for folder, answer in drive.copies:
        for row in qualifying(answer):
            condition = condition_key(row.get("conditions"))
            if weather is not None and not conditions_known(condition):
                condition = weather
            time_s = float(row["time_s"])
            session_id = str(answer.get("session_id") or folder.name)
            if session_id not in sources.setdefault(condition, []):
                sources[condition].append(session_id)
            if folder not in countable:
                continue
            current = bests.get(condition)
            if current is not None and (current.time_s, str(current.folder)) <= (time_s, str(folder)):
                continue
            bests[condition] = PersonalBest(
                session_id=session_id, folder=folder,
                lap=int(row.get("number") or 0), time_s=time_s,
                date_utc=str(answer.get("date_utc") or ""),
                conditions=dict(row.get("conditions") or {}),
                source=str(answer.get("source") or ""), native_folder=native)
    for condition in bests:
        sources[condition].sort()
    return bests, sources


def _then_pb(earlier: PersonalBest | None) -> dict[str, Any] | None:
    """The PB as it stood then, small enough for a tooltip: which lap, in which drive, how quick."""
    if earlier is None:
        return None
    return {"session_id": earlier.session_id, "lap": earlier.lap, "folder": str(earlier.folder),
            "time_s": earlier.time_s, "clock": format_clock(earlier.time_s),
            "date_utc": earlier.date_utc, "date": format_date(earlier.date_utc),
            "href": session_link(earlier.session_id, earlier.lap)}


def _row(drive: _Drive, mine: PersonalBest, earlier: PersonalBest | None) -> dict[str, Any]:
    """One drive's best lap, and what it was measured against: the PB as it stood then, or nothing."""
    gap = gap_to(earlier, mine.time_s) if earlier is not None else None
    car, track, layout = drive.identity
    condition = mine.condition_key
    return {
        "session_id": mine.session_id,
        "lap": mine.lap,
        "folder": str(mine.folder),
        "native_folder": str(mine.native_folder) if mine.native_folder is not None else None,
        "drive_folders": [str(folder) for folder, _answer in drive.copies],
        #: the copies of this drive that have a qualifying lap in this condition key (a page lists
        #: folders, and both windows of one afternoon are two folders with one trend)
        "sessions": list(drive.sources.get(condition, [])),
        "car": car,
        "track": track,
        "layout": layout,
        "driver": drive.driver,
        "date_utc": mine.date_utc,
        "date": format_date(mine.date_utc),
        "conditions": dict(mine.conditions),
        "condition_key": condition,
        "best_s": mine.time_s,
        "best_clock": format_clock(mine.time_s),
        "href": session_link(mine.session_id, mine.lap),
        "pb_then_s": earlier.time_s if earlier is not None else None,
        "gap_s": gap,
        # strictly quicker than every drive that came before it, in this key and these conditions —
        # the same test `new_best_ids` makes before History prints "new best"
        "was_pb": gap is not None and gap < 0,
        "pb_then": _then_pb(earlier),
    }


def pb_history(folders: Sequence[Path] | None = None, *,
               driver: str | None = None) -> list[dict[str, Any]]:
    """Every drive's best lap with the gap to the PB **as it stood then**, earliest drive first.

    One row per drive and condition key (`best_s`, `pb_then_s`, `gap_s`, `was_pb`, and the lap the row
    is about: `session_id`, `lap`, `href`). Conditions are kept apart exactly as `new_best_ids` keeps
    them: a wet lap never becomes the dry trend's record, so a drive with laps in two condition keys
    has two rows. `gap_s` is `laps.pb.gap_to`'s arithmetic — negative means the drive beat the PB it
    faced, and `was_pb` is that same fact.

    What is **not** in the list: a drive with nothing qualifying in a key — a part-lap the reader
    measured as not whole (L18), a crash lap, an out-lap, a lap the game threw away — has no best lap
    to place and no row, and it never enters the trend (it is the same rule that leaves History's own
    `best_lap_s` empty for that drive). A drive whose key has no earlier comparable drive is a row
    with `pb_then_s` and `gap_s` of None and `was_pb` False: there was nothing to beat.

    The order is the folder-name order History already sorts by, earliest first, so the list reads as
    the trend: `[row["gap_s"] for row in rows]` is the history of the driver's gap to their own best.
    `driver` narrows the rows to one driver key (`laps.pb.personal_bests`' own key); `None`, the
    default, keeps every driver — each trend is still kept within its own driver.
    """
    rows: list[dict[str, Any]] = []
    standing: dict[tuple[str, ...], PersonalBest] = {}
    for drive in sorted(_drives(_corpus(folders)), key=lambda item: (item.order, item.identity)):
        if driver is not None and drive.driver != driver:
            continue
        for condition in sorted(drive.bests):
            mine = drive.bests[condition]
            # the trend is the driver's own: another driver's quicker lap never becomes the PB
            # this drive is measured against
            key = drive.identity + (drive.driver, condition)
            earlier = standing.get(key)
            rows.append(_row(drive, mine, earlier))
            if earlier is None or mine.time_s < earlier.time_s:
                standing[key] = mine
    return rows
