"""The Career page: distance, time, laps, days, a calendar, top tracks and cars.

Every number comes from what the app already stored for each drive — the reader's answer
(`core.session.summary` under `stored_only`, built from `laps.facts` and `laps.read`) — and nothing
is measured from a lap file while the page is drawn. The rules are the app's own, imported and never
written a second time:

* **which laps count** — `laps.pb.qualifying`: whole, valid, timed, possible laps. Out-laps,
  in-laps, `link` roads and invalid laps are left out of the distance, the time and the lap count.
* **how far a counted lap is** — `core.session.lap_length_m` of the drive's `session.json`, the
  track's length except on a layout whose finish is not its start (CONTRACT §2, §6).
* **which lap is the best** — `laps.pb.personal_bests`, the History card's own answer, with its
  label and its link to the report (`laps.history.session_link`).
* **one drive counted once** — `laps.history._fold` is the G45 rule the History card and the
  all-time bests use: a native window and the SimHub window of one drive (the same drive started
  together or recorded the same laps at the same clock time) are one drive, and a drive recorded
  through two windows contributes one row, one distance, one time and one lap count. The native
  window is the one counted when the drive has one, exactly as `laps.pb.one_copy` counts it for a
  best lap.

A drive whose folder cannot say its car, track and layout, or whose `session.json` cannot be read,
is not counted blind: it is named in `skipped` and printed on the page (§13 D2). A drive whose
length is not recorded still counts its laps and its time and is named in `unknown_length`.
"""

from __future__ import annotations

import calendar
import datetime as dt
import html
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

__all__ = ["career_summary", "career_body"]

#: The colours a calendar day uses for its share of the year's busiest day: four steps, so a day
#: reads as "a little" or "a lot" without a legend of numbers.
LEVELS = 4


def _esc(value: object) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _date_of(date_utc: object) -> dt.date | None:
    """The calendar day of a drive: the date its `date_utc` begins with, or `None`."""
    text = str(date_utc or "").strip()
    if len(text) < 10:
        return None
    try:
        return dt.date.fromisoformat(text[:10])
    except ValueError:
        return None


def _laps_in(answer: Mapping[str, Any]) -> int:
    """Every recorded lap except a `link` — the count the progress table calls `laps driven`."""
    return sum(1 for row in (answer.get("lap_details") or [])
               if isinstance(row, dict) and str(row.get("type") or "") != "link")


def _primary_copy(copies: Sequence[tuple[Path, dict[str, Any]]]) -> tuple[Path, dict[str, Any]]:
    """The recording of one folded drive whose numbers are counted.

    The native window when the drive has one — the same rule `laps.pb.one_copy` keeps for a best
    lap and `analysis.series._primary` for a progress row — otherwise the copy that recorded the
    most laps, then the earliest folder name so the answer never depends on directory order.
    """
    from laps import pb

    def rank(item: tuple[Path, dict[str, Any]]) -> tuple[int, int, str]:
        folder, answer = item
        source = str(answer.get("source") or "")
        native = 0 if source in pb.NATIVE_SOURCES else 1
        return (native, -_laps_in(answer), folder.name)

    return min(copies, key=rank)


def _duration(seconds: float | None) -> str:
    """`1 h 04 min`, `25 min 10 s`, `42 s` — a span of driving time, never a bare float."""
    if seconds is None:
        return "—"
    value = max(0.0, float(seconds))
    if value < 60:
        return f"{value:.0f} s"
    if value < 3600:
        return f"{int(value) // 60} min {int(value) % 60:02d} s"
    hours = int(value) // 3600
    minutes = (int(value) % 3600) // 60
    return f"{hours} h {minutes:02d} min"


def _km(value: float | None) -> str:
    """`1,234.5 km` — one decimal and a plain thousand separator."""
    if value is None:
        return "—"
    return f"{float(value):,.1f} km"


def _best_row(best: Any) -> dict[str, Any] | None:
    """One `PersonalBest` as the small dict a table prints and links, or `None`."""
    if best is None:
        return None
    from laps.history import session_link

    return {
        "time_s": float(best.time_s),
        "lap": int(best.lap),
        "session_id": best.session_id,
        "date_utc": best.date_utc,
        "label": best.label(),
        "href": session_link(best.session_id, best.lap),
    }


def _best_by_key(bests: Iterable[Any], key: Any) -> dict[Any, Any]:
    """The quickest `PersonalBest` per key — `laps.pb.personal_bests`' own times, tied by folder."""
    out: dict[Any, Any] = {}
    for best in bests:
        name = key(best)
        current = out.get(name)
        if current is None or (float(best.time_s), str(best.folder)) < (
                float(current.time_s), str(current.folder)):
            out[name] = best
    return out


def career_summary(sessions_dir: str | Path | None = None,
                   year: int | None = None) -> dict[str, Any]:
    """Every number the Career page prints, from the stored facts of the drives on disk.

    `sessions_dir` is the folder of drives (the app's `sessions/`, or a test's). `year` chooses the
    calendar year; the default is the year of the newest drive. Nothing here writes a file or
    measures a lap: the summaries are the stored reader answers, the fold is `laps.history._fold`
    and the best laps are `laps.pb.personal_bests`.
    """
    from core.session import lap_length_m, list_session_folders, read_json, sessions_dir as default_sessions
    from laps import history as history_mod
    from laps import pb as pb_mod

    base = Path(sessions_dir) if sessions_dir is not None else Path(default_sessions())
    folders = list_session_folders(base)
    corpus = pb_mod._corpus(folders)
    drives = history_mod._fold(corpus)

    rows: list[dict[str, Any]] = []
    notes: list[str] = []
    skipped: list[str] = []
    updating = 0
    unknown_length: list[str] = []
    other_drivers: list[str] = []
    other_folders: set[str] = set()
    for drive in drives:
        if drive.driver:
            # another driver's drive (`core.driver`): not the owner's distance, as it is not the
            # owner's best lap. Counted on the page as left out.
            other_drivers.extend(str(other.name) for other, _answer in drive.copies[:1])
            other_folders.update(str(other.name) for other, _answer in drive.copies)
            continue
        folder, answer = _primary_copy(drive.copies)
        car, track, layout = drive.identity
        try:
            length_m = float(lap_length_m(answer) or 0.0)
        except Exception:
            length_m = 0.0
        if length_m <= 0:
            # a stored answer from the claims fallback carries no length: the drive's own small file
            # is where `lap_length_m` reads it from, and it is the one rule for both numbers.
            try:
                length_m = float(lap_length_m(read_json(folder / "session.json")) or 0.0)
            except (OSError, ValueError, TypeError):
                length_m = 0.0
        counted = pb_mod.qualifying(answer)
        seconds = sum(float(row["time_s"]) for row in counted)
        laps = len(counted)
        km = (laps * length_m / 1000.0) if length_m > 0 else None
        if km is None and laps:
            unknown_length.append(folder.name)
        date = _date_of(answer.get("date_utc"))
        best_s = min((float(row["time_s"]) for row in counted), default=None)
        if answer.get("updating"):
            updating += 1
        rows.append({
            "session_id": str(answer.get("session_id") or folder.name),
            "folder": str(folder),
            "recordings": [str(other.name) for other, _answer in drive.copies],
            "folded": len(drive.copies) > 1,
            "date": date.isoformat() if date is not None else None,
            "date_utc": str(answer.get("date_utc") or ""),
            "car": car,
            "track": track,
            "layout": layout,
            "source": str(answer.get("source") or ""),
            "laps": laps,
            "recorded_laps": _laps_in(answer),
            "seconds": seconds,
            "km": km,
            "length_m": length_m if length_m > 0 else None,
            "best_s": best_s,
        })

    # folders that could not be folded into a drive at all: named, never silently dropped
    counted_folders = {name for row in rows for name in row["recordings"]} | other_folders
    for folder in folders:
        if folder.name not in counted_folders:
            answer = corpus.answer(folder)
            if not answer or not all(pb_mod.identity(answer)):
                skipped.append(folder.name)

    days: dict[str, dict[str, float]] = {}
    for row in rows:
        day = row["date"]
        if day is None:
            continue
        slot = days.setdefault(day, {"drives": 0, "laps": 0, "km": 0.0, "seconds": 0.0})
        slot["drives"] += 1
        slot["laps"] += row["laps"]
        slot["km"] += float(row["km"] or 0.0)
        slot["seconds"] += row["seconds"]

    years = sorted({int(day[:4]) for day in days}, reverse=True)
    if year is None:
        year = years[0] if years else dt.datetime.now(dt.timezone.utc).year
    calendar_days = {day: slot for day, slot in sorted(days.items())
                     if int(day[:4]) == int(year)}

    totals = {
        "km": sum(float(row["km"] or 0.0) for row in rows),
        "seconds": sum(row["seconds"] for row in rows),
        "laps": sum(row["laps"] for row in rows),
        "drives": len(rows),
        "days": len(days),
        "tracks": len({(row["track"], row["layout"]) for row in rows}),
        "cars": len({row["car"] for row in rows}),
        "recordings": sum(len(row["recordings"]) for row in rows),
        "folded_drives": sum(1 for row in rows if row["folded"]),
        "unknown_length_drives": len(unknown_length),
    }

    tracks: dict[tuple[str, str], dict[str, Any]] = {}
    cars: dict[str, dict[str, Any]] = {}
    for row in rows:
        track = tracks.setdefault((row["track"], row["layout"]),
                                  {"track": row["track"], "layout": row["layout"], "drives": 0,
                                   "laps": 0, "seconds": 0.0, "km": 0.0})
        track["drives"] += 1
        track["laps"] += row["laps"]
        track["seconds"] += row["seconds"]
        track["km"] += float(row["km"] or 0.0)
        car = cars.setdefault(row["car"], {"car": row["car"], "drives": 0, "laps": 0,
                                           "seconds": 0.0, "km": 0.0})
        car["drives"] += 1
        car["laps"] += row["laps"]
        car["seconds"] += row["seconds"]
        car["km"] += float(row["km"] or 0.0)

    # the History card's own best laps: one per car + track + layout, folded onto the track and the
    # car of the table it belongs to. Never caught: a failure here is the page's failure, not a
    # table that quietly prints no best lap.
    bests = list(pb_mod.personal_bests(folders))
    track_best = _best_by_key(bests, lambda best: (
        str(pb_mod.identity(corpus.answer(best.folder))[1]),
        str(pb_mod.identity(corpus.answer(best.folder))[2])))
    car_best = _best_by_key(bests, lambda best: str(pb_mod.identity(corpus.answer(best.folder))[0]))

    def rank_tracks(item: Mapping[str, Any]) -> tuple[float, int, str, str]:
        return (-float(item["km"]), -int(item["laps"]), str(item["track"]), str(item["layout"]))

    def rank_cars(item: Mapping[str, Any]) -> tuple[float, int, str]:
        return (-float(item["km"]), -int(item["laps"]), str(item["car"]))

    track_rows = []
    for item in sorted(tracks.values(), key=rank_tracks):
        best = track_best.get((str(item["track"]), str(item["layout"])))
        track_rows.append({**item, "best": _best_row(best)})
    car_rows = []
    for item in sorted(cars.values(), key=rank_cars):
        car_rows.append({**item, "best": _best_row(car_best.get(str(item["car"])))})

    for row in rows:
        if row["folded"]:
            names = " and ".join(row["recordings"])
            notes.append(f"{names}: one drive recorded through two windows; counted once, "
                         f"from {row['session_id']}")

    return {
        "totals": totals,
        "drives": sorted(rows, key=lambda row: (row["date_utc"] or "", row["session_id"])),
        "calendar": {"year": int(year), "years": years, "days": calendar_days},
        "tracks": track_rows,
        "cars": car_rows,
        "notes": notes,
        "skipped": skipped,
        "unknown_length": unknown_length,
        "other_drivers": other_drivers,
        "updating": updating,
        "sessions_dir": str(base),
    }


# ------------------------------------------------------------------------------------------------
# The page
# ------------------------------------------------------------------------------------------------

_CSS = """
<style>
.career .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(8.5rem, 1fr));
                 gap: .6rem; margin: .8rem 0 1rem; }
.career .stat { border: 1px solid var(--border); border-radius: 8px; padding: .55rem .75rem;
                background: var(--panel); }
.career .stat b { display: block; font-size: 1.25rem; font-variant-numeric: tabular-nums; }
.career .stat span { color: var(--muted); font-size: .78rem; }
.career h3 { margin: 1.2rem 0 .3rem; font-size: .95rem; }
.career .months { display: grid; grid-template-columns: repeat(auto-fill, minmax(13rem, 1fr));
                  gap: .8rem; margin: .6rem 0 1rem; }
.career .month { border: 1px solid var(--border); border-radius: 8px; padding: .45rem .5rem;
                 background: var(--panel); }
.career .month h4 { margin: 0 0 .25rem; font-size: .82rem; font-weight: 600; }
.career .month table { width: 100%; border-collapse: collapse; table-layout: fixed;
                       margin: 0; }
.career .month th, .career .month td { border: none; padding: 1px 0; text-align: center;
                                       font-size: .7rem; font-variant-numeric: tabular-nums; }
.career .month th { color: var(--muted); font-weight: 400; }
.career .day { border-radius: 3px; color: var(--muted); }
.career .day.driven { background: var(--sel-bg); color: var(--fg); font-weight: 600; }
.career .day.lvl1 { box-shadow: inset 0 -2px 0 var(--sel); }
.career .day.lvl2 { box-shadow: inset 0 -4px 0 var(--sel); }
.career .day.lvl3 { box-shadow: inset 0 -6px 0 var(--sel); }
.career .day.lvl4 { box-shadow: inset 0 -8px 0 var(--sel); }
.career .years { display: flex; gap: .4rem; flex-wrap: wrap; align-items: center; font-size: .82rem; }
.career .years a { padding: .1rem .5rem; border: 1px solid var(--border); border-radius: 6px;
                   color: var(--fg); text-decoration: none; background: var(--input); }
.career .years a.on { border-color: var(--sel); background: var(--sel-bg); font-weight: 600; }
.career table.top td.num, .career table.top th.num { text-align: right;
                                                      font-variant-numeric: tabular-nums; }
.career .note { font-size: .82rem; }
@media (max-width: 640px) {
  .career .stats { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .career .months { grid-template-columns: 1fr; }
}
</style>
"""

_WEEKDAYS = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December")


def _month_html(year: int, month: int, days: Mapping[str, Mapping[str, float]],
                top_km: float) -> str:
    """One month of the calendar: a Monday-first grid with each driven day at its level."""
    weeks = calendar.Calendar(firstweekday=0).monthdayscalendar(year, month)
    head = "".join(f"<th>{name}</th>" for name in _WEEKDAYS)
    body = []
    for week in weeks:
        cells = []
        for number in week:
            if not number:
                cells.append("<td></td>")
                continue
            iso = f"{year:04d}-{month:02d}-{number:02d}"
            slot = days.get(iso)
            if not slot:
                cells.append(f'<td class="day">{number}</td>')
                continue
            share = (float(slot.get("km") or 0.0) / top_km) if top_km > 0 else 0.0
            level = min(LEVELS, max(1, 1 + int(share * (LEVELS - 1) + 0.5)))
            title = (f"{number} {_MONTHS[month - 1]} {year}: "
                     f"{int(slot['drives'])} drive{'s' if int(slot['drives']) != 1 else ''}, "
                     f"{int(slot['laps'])} lap{'s' if int(slot['laps']) != 1 else ''}, "
                     f"{_km(slot['km'])}, {_duration(slot['seconds'])}")
            cells.append(
                f'<td class="day driven lvl{level}" title="{_esc(title)}" '
                f'aria-label="{_esc(title)}">{number}</td>')
        body.append("<tr>" + "".join(cells) + "</tr>")
    return (f'<div class="month"><h4>{_MONTHS[month - 1]} {year}</h4>'
            f'<table><tr>{head}</tr>{"".join(body)}</table></div>')


def _top_table(rows: Sequence[Mapping[str, Any]], first_key: str, first_head: str,
               second_key: str | None, second_head: str | None, empty: str) -> str:
    """Top tracks or cars: one row per name, ranked by distance then laps, with the best lap."""
    if not rows:
        return f'<p class="muted">{_esc(empty)}</p>'
    head = f"<tr><th>{_esc(first_head)}</th>" + (
        f"<th>{_esc(second_head)}</th>" if second_head else "")
    head += ('<th class="num">drives</th><th class="num">laps</th><th class="num">distance</th>'
             '<th class="num">time</th><th>best lap</th></tr>')
    out = []
    for row in rows:
        cells = f"<td>{_esc(row.get(first_key) or '')}</td>"
        if second_key and second_head:
            cells += f"<td class=\"muted\">{_esc(row.get(second_key) or '')}</td>"
        cells += (f'<td class="num">{int(row["drives"])}</td>'
                  f'<td class="num">{int(row["laps"])}</td>'
                  f'<td class="num">{_km(row["km"])}</td>'
                  f'<td class="num">{_duration(row["seconds"])}</td>')
        best = row.get("best")
        if isinstance(best, Mapping):
            cells += (f'<td><a href="{_esc(best["href"])}">{_esc(best["label"])}</a></td>')
        else:
            cells += '<td class="muted">—</td>'
        out.append(f"<tr>{cells}</tr>")
    return f'<table class="top">{head}{"".join(out)}</table>'


def career_body(sessions_dir: str | Path | None = None, *, year: int | None = None) -> str:
    """The Career page's body: totals, calendar, top tracks and cars, in the app's own theme."""
    summary = career_summary(sessions_dir, year=year)
    totals = summary["totals"]
    calendar_data = summary["calendar"]
    chosen_year = calendar_data["year"]
    parts = ["<div class='career'>", _CSS,
             "<h2>Career</h2>",
             "<p class='muted'>Every drive on this PC, counted from what Sim Coach has stored for "
             "it. Counted laps are whole, valid timed laps; out-laps, in-laps, link roads and "
             "invalid laps are left out. A drive recorded through two windows counts once.</p>"]
    if not summary["drives"]:
        parts.append("<p class='empty'>No drives on disk yet. Once a session is recorded its "
                     "distance, time, laps and days appear here.</p>")
        parts.append("<p class='muted'><a href='/'>← this run</a> · "
                     "<a href='/history'>History</a> · <a href='/backup'>Back up and restore</a></p>")
        parts.append("</div>")
        return "".join(parts)
    parts.append("<div class='stats'>")
    stats = (
        ("km", _km(totals["km"]), "distance on counted laps"),
        ("hours", _duration(totals["seconds"]), "time on counted laps"),
        ("laps", f"{int(totals['laps']):,}", "counted laps"),
        ("days", f"{int(totals['days']):,}", "days driven"),
        ("drives", f"{int(totals['drives']):,}", "drives"),
        ("tracks", f"{int(totals['tracks']):,}", "tracks and layouts"),
        ("cars", f"{int(totals['cars']):,}", "cars"),
    )
    for key, value, label in stats:
        parts.append(f"<div class='stat' data-stat='{key}'><b>{_esc(value)}</b>"
                     f"<span>{_esc(label)}</span></div>")
    parts.append("</div>")

    if summary["updating"]:
        parts.append(f"<p class='muted redo' role='status'>{int(summary['updating'])} drive"
                     f"{'s have' if int(summary['updating']) != 1 else ' has'} no current stored "
                     f"answer yet, so their laps are not counted here; they appear when the "
                     f"background pass has read them.</p>")

    # ---- calendar
    days = calendar_data["days"]
    top_km = max((float(slot.get("km") or 0.0) for slot in days.values()), default=0.0)
    years = calendar_data["years"]
    year_links = " ".join(
        f"<a href='/career?year={int(item)}'"
        + (" class='on'" if int(item) == int(chosen_year) else "") + f">{int(item)}</a>"
        for item in years)
    parts.append("<h3>Days driven</h3>")
    parts.append(f"<p class='years'>Year: {year_links} <span class='muted'>· "
                 f"{int(totals['days'])} day(s) driven in all</span></p>")
    if days:
        months = "".join(_month_html(int(chosen_year), month, days, top_km)
                         for month in range(1, 13))
        parts.append(f"<div class='months'>{months}</div>")
    else:
        parts.append("<p class='muted'>No drive on disk states a date, so there is no calendar "
                     "to draw.</p>")

    # ---- top five tracks and cars by distance, each with its best lap
    parts.append("<h3>Top tracks</h3>")
    parts.append(_top_table(summary["tracks"][:5], "track", "track", "layout", "layout",
                            "No track has a counted lap yet."))
    parts.append("<h3>Top cars</h3>")
    parts.append(_top_table(summary["cars"][:5], "car", "car", None, None,
                            "No car has a counted lap yet."))

    if summary["unknown_length"]:
        parts.append("<p class='muted note'>No recorded lap length for "
                     + _esc(", ".join(summary["unknown_length"][:5]))
                     + (" and more" if len(summary["unknown_length"]) > 5 else "")
                     + ", so those laps are counted in laps and time but not in distance.</p>")
    if summary["skipped"]:
        parts.append("<p class='muted note'>Left out because their folder does not name a car, "
                     "track and layout: " + _esc(", ".join(summary["skipped"][:5]))
                     + (" and more" if len(summary["skipped"]) > 5 else "") + ".</p>")
    if summary["other_drivers"]:
        count = len(summary["other_drivers"])
        parts.append(f"<p class='muted note'>Left out: {count} drive{'s' if count != 1 else ''} with "
                     "another driver's name on "
                     + ("them" if count != 1 else "it") + ".</p>")
    if summary["notes"]:
        # one line a drive, and nearly every drive has two windows on a PC with SimHub: folded
        parts.append("<details><summary class='muted'>one drive, two windows "
                     f"({len(summary['notes'])})</summary><ul class='note'>")
        for note in summary["notes"]:
            parts.append(f"<li>{_esc(note)}</li>")
        parts.append("</ul></details>")
    parts.append("<p class='muted'><a href='/'>← this run</a> · <a href='/history'>History</a> · "
                 "<a href='/backup'>Back up and restore</a></p>")
    parts.append("</div>")
    return "".join(parts)
