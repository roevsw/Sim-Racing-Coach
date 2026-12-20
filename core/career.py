"""The Career page: the collection, the mountain, the staircase, the calendar and the tables.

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

The three pictures
------------------
* **the collection** — every counted lap of the chosen track as a small drawing of the line the
  car drove, in the order driven. Stronger ink is quicker; the accent line is the best lap. Each
  drawing opens that lap's report.
* **the mountain** — the best counted lap as a landscape: the height of the road along the lap,
  in the column the recording took, shaded by the speed recorded there, with the track's own
  corner names where a name table is anchored to the layout (`analysis.names`). The height comes
  from the native recording (`y_m`); a SimHub recording has no position or height, and a drive
  whose two folders are one drive is answered from its native folder, as every other number is.
  When the best lap has no height the picture is a sentence, never a filled-in shape.
* **the staircase** — every time the driver beat their own record over their counted laps of the
  track, as a step down, with the date of the drive and how much quicker that lap was. The x axis
  is the lap's place in the counted laps; a record is a lap strictly quicker than every counted
  lap before it.

Where the numbers are kept
--------------------------
Reading the laps is not done on the request path. The snapshot — the summary the page prints, the
outlines, the height and speed profile, the corner names and the records — is one JSON file under
the state root, `.cache/career/pool.json` (`core.state.cache_directory`), never inside a drive and
never a change to a stored record's shape. Its key (`pool_key`) is a digest over the pool's own
identity: every drive folder's name, `laps.facts.drive_key` (the size and save time of the files
the pages read) and `core.driver.stamp`/`key` (whose drive it is). A drive added, changed, deleted
or named changes the key, so the old snapshot is never printed as current.

The snapshot is built in a process of its own (`core.career_worker`), never in the window that
records: on the first visit to the page (`core.career.start_build`, no console window —
`core.no_window`), at the end of the warm sweep (`core.warm_worker`), and at a session end in the
facts worker (`ingest.facts_worker`). The page itself only reads the snapshot; when there is none
for the pool on disk it says so, asks the worker once, and shows the page when the snapshot is
ready. `refresh()` takes the cache folder's own lock (`ingest.lock`) so two windows asking at once
build one snapshot, not two. A failed build is written in `build.json` and said on the page.
"""

from __future__ import annotations

import calendar
import datetime as dt
import hashlib
import html
import json
import math
import os
import threading
import time
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import quote

__all__ = [
    "CACHE_VERSION",
    "OUTLINE_POINTS",
    "OUTLINE_POINTS_DENSE",
    "COLLECTION_DENSE_AT",
    "career_summary",
    "career_body",
    "preparing_body",
    "preparing_script",
    "page_script",
    "build_snapshot",
    "refresh",
    "load_snapshot",
    "pool_key",
    "status",
    "start_build",
    "picture_svg",
    "cache_directory",
]

#: Bumped when the shape of the snapshot or the way it is worked out changes; a snapshot of another
#: version is not read (the worker builds it again).
#: 2: the calendar's days are the PC's own, not those of Greenwich.
CACHE_VERSION = 2

#: The folder under the state root's `.cache` (`core.state.cache_directory`).
CACHE_DIRECTORY = "career"
SNAPSHOT_FILE = "pool.json"
BUILD_FILE = "build.json"

#: How long a failed build is reported before the next visit asks the worker again (like the phone
#: report's own `RETRY_S`).
RETRY_S = 10.0

#: What `refresh` answers when a drive is being recorded.
RECORDING = "a drive is being recorded"

#: The colours a calendar day uses for its share of the year's busiest day: four steps, so a day
#: reads as "a little" or "a lot" without a legend of numbers.
LEVELS = 4

#: Points kept per lap's drawing line in the collection. A cell is some 50 px wide, so 80 points
#: (more than one per pixel) is past what any of them can show; the dense grid (more than
#: `COLLECTION_DENSE_AT` laps) keeps 44, still more than a 30 px cell can show.
OUTLINE_POINTS = 80
OUTLINE_POINTS_DENSE = 44
COLLECTION_DENSE_AT = 160

#: A collection of more than this many laps is drawn without the entrance animation: a thousand
#: elements animating at once is not a quiet page.
COLLECTION_ANIMATE_AT = 120

#: Recorded samples kept in the mountain's profile (nearest recorded row to each of this many
#: evenly spaced distances — never an average, never a smoothed curve).
MOUNTAIN_SAMPLES = 480

#: Corner names printed on the mountain at most, and the records the staircase writes out in words
#: (every record keeps its `<title>`; the rest are the steps themselves).
MOUNTAIN_NAMES = 7
STAIRCASE_LABELS_MAX = 6

#: Ink strength of a lap's drawing in the collection: the slowest counted lap of the track to the
#: quickest counted lap that is not the best. The best lap is drawn in the accent colour instead.
INK_SLOW = 0.26
INK_FAST = 0.95

#: The three colour modes the app's page frame defines (`core.serve._page`), for the downloadable
#: picture, which is a file of its own and cannot read the page's stylesheet. The values are the
#: frame's own, copied here so the picture of a mode is the page of that mode.
PALETTES: dict[str, dict[str, str]] = {
    "white": {"bg": "#ffffff", "fg": "#1d1d1f", "muted": "#6b6b70", "border": "#e6e6ea",
              "panel": "#ffffff", "input": "#fafafa", "input-hover": "#f0f0f2",
              "sel": "#1d4ed8", "sel-bg": "#eef2ff", "grid": "#f0f0f3", "axis": "#8a8a90"},
    "grey": {"bg": "#f2f2f4", "fg": "#1d1d1f", "muted": "#5c5c62", "border": "#d8d8de",
             "panel": "#fbfbfc", "input": "#ececef", "input-hover": "#e2e2e6",
             "sel": "#1d4ed8", "sel-bg": "#e6ecfd", "grid": "#e6e6ea", "axis": "#70707a"},
    "dark": {"bg": "#16171a", "fg": "#e8e8ec", "muted": "#a0a0aa", "border": "#33343a",
             "panel": "#1f2024", "input": "#26272c", "input-hover": "#2f3037",
             "sel": "#7aa2ff", "sel-bg": "#263149", "grid": "#2c2d33", "axis": "#9a9aa4"},
}


def _esc(value: object) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _date_of(date_utc: object) -> dt.date | None:
    """The day a drive was driven on by this PC's own calendar, or `None` when it cannot be read."""
    moment = _moment(date_utc)
    if moment is not None:
        return moment.date()
    try:
        return dt.date.fromisoformat(str(date_utc or "").strip()[:10])
    except ValueError:
        return None


def _moment(date_utc: object) -> dt.datetime | None:
    """A drive's `date_utc` on this PC's own clock: a drive after midnight belongs to the new day."""
    text = str(date_utc or "").strip()
    if not text:
        return None
    try:
        moment = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        return moment if moment.tzinfo is None else moment.astimezone()
    except (ValueError, OverflowError, OSError):
        return None


def _day_month(date_utc: object) -> str:
    """`29 Nov` from an ISO timestamp; the raw text when it cannot be read (never a guessed date).

    The day is written from `moment.day` rather than `strftime("%-d")`, which is a glibc extension
    and raises on Windows (`laps.pb._short_date` has the same rule).
    """
    moment = _moment(date_utc)
    if moment is None:
        text = str(date_utc or "").strip()
        return text or "date unknown"
    return f"{moment.day} {moment:%b}"


def _full_date(date_utc: object) -> str:
    moment = _moment(date_utc)
    if moment is None:
        text = str(date_utc or "").strip()
        return text or "date unknown"
    return f"{moment.day} {moment:%B %Y}"


def _clock(seconds: float | None) -> str:
    from laps.pb import _clock as pb_clock

    return pb_clock(seconds)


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


def _distance_axis(metres: float) -> str:
    """A distance along the lap as a tick label: `600 m` under a kilometre, `12.7 km` above."""
    if metres < 1000:
        return f"{metres:.0f} m"
    return f"{metres / 1000.0:.1f} km"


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
                   year: int | None = None, driver: str = "") -> dict[str, Any]:
    """Every number the Career page prints, from the stored facts of the drives on disk.

    `sessions_dir` is the folder of drives (the app's `sessions/`, or a test's). `year` chooses the
    calendar year; the default is the year of the newest drive. Nothing here writes a file or
    measures a lap: the summaries are the stored reader answers, the fold is `laps.history._fold`
    and the best laps are `laps.pb.personal_bests`.

    `driver` is whose Career page this is (`core.driver.key`: `""`, the default, is the owner's
    own drives as before profiles existed; a name is that profile's drives). Only that driver's
    drives count; every other driver's drive is named in `other_drivers`, never silently dropped.

    `laps` is the list the pictures are drawn from: one row per counted lap of the owner's drives,
    with the lap number in the counted (primary) folder, its time, the drive's date and the link
    that opens it.
    """
    from core.session import lap_length_m, list_session_folders, read_json, sessions_dir as default_sessions
    from laps import history as history_mod
    from laps import pb as pb_mod

    base = Path(sessions_dir) if sessions_dir is not None else Path(default_sessions())
    wanted_driver = str(driver or "")
    folders = list_session_folders(base)
    corpus = pb_mod._corpus(folders)
    drives = history_mod._fold(corpus)

    rows: list[dict[str, Any]] = []
    lap_rows: list[dict[str, Any]] = []
    notes: list[str] = []
    skipped: list[str] = []
    updating = 0
    unknown_length: list[str] = []
    other_drivers: list[str] = []
    other_folders: set[str] = set()
    for drive in drives:
        if drive.driver != wanted_driver:
            # another driver's drive (`core.driver`): not this profile's distance, as it is not
            # this profile's best lap. Counted on the page as left out.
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
        session_id = str(answer.get("session_id") or folder.name)
        best_s = min((float(row["time_s"]) for row in counted), default=None)
        if answer.get("updating"):
            updating += 1
        rows.append({
            "session_id": session_id,
            "folder": str(folder),
            "recordings": [str(other.name) for other, _answer in drive.copies],
            "folded": len(drive.copies) > 1,
            "date": date.isoformat() if date is not None else None,
            "date_utc": str(answer.get("date_utc") or ""),
            "game": str(answer.get("game") or ""),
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
        for lap_row in counted:
            try:
                number = int(lap_row.get("number") or 0)
                time_s = float(lap_row["time_s"])
            except (KeyError, TypeError, ValueError):
                continue
            lap_rows.append({
                "date_utc": str(answer.get("date_utc") or ""),
                "date": date.isoformat() if date is not None else None,
                "session_id": session_id,
                "folder": str(folder),
                "game": str(answer.get("game") or ""),
                "track": track,
                "layout": layout,
                "car": car,
                "source": str(answer.get("source") or ""),
                "lap": number,
                "time_s": time_s,
                "length_m": length_m if length_m > 0 else None,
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
    bests = list(pb_mod.personal_bests(folders, driver=wanted_driver))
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
        "laps": lap_rows,
        "calendar": {"year": int(year), "years": years, "days": calendar_days,
                     "all_days": dict(sorted(days.items()))},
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
# The snapshot: the page's numbers and pictures, kept beside the drives and built off the page
# ------------------------------------------------------------------------------------------------

def _sessions(sessions_dir: str | Path | None) -> Path:
    """The sessions folder: the one named, or `core.session.sessions_dir()`'s own."""
    if sessions_dir is not None:
        return Path(sessions_dir)
    from core.session import sessions_dir as default_sessions

    return Path(default_sessions())


def cache_directory(cache_dir: str | Path | None = None) -> Path:
    """`<state root>/.cache/career` — the snapshot's folder, or the one a caller names (a test)."""
    if cache_dir is not None:
        return Path(cache_dir)
    from core import state

    return state.cache_directory(CACHE_DIRECTORY)


def _rules() -> str:
    """The versions of the stored answers the snapshot is drawn from."""
    from laps import facts as lap_facts

    return "-".join(str(value) for value in (
        lap_facts.FACTS_VERSION, lap_facts.RULES_VERSION, lap_facts.VERDICT_VERSION,
        lap_facts.DRIVE_VERSION, lap_facts.DRIVE_RULES))


def _pool_name(base: Path) -> str:
    try:
        return str(base.resolve())
    except OSError:
        return str(base)


def recording_now(sessions_dir: str | Path | None = None) -> bool:
    """Is a drive of this pool being recorded? `core.warm`'s rule: then nothing is worked out."""
    from core import warm
    from core.session import one_walk

    with one_walk():
        return bool(warm.recording_folders(_sessions(sessions_dir)))


def pool_key(sessions_dir: str | Path | None = None, *, driver: str | None = None) -> str:
    """A digest of everything the snapshot is an answer about: the drives and whose they are.

    One entry per drive folder: its name, `laps.facts.drive_key` (the size and save time of the
    files the pages read — `session.json`, `raw.csv.gz` and every lap file) and the driver sidecar
    (`core.driver.stamp` and `core.driver.key`). A lap added, rewritten or deleted, a folder added
    or removed, a drive named or its name cleared: the digest moves, and the snapshot of the pool
    before it is not served as the pool now.

    `driver` is whose snapshot it is (`core.driver.key`), defaulting to the active profile
    (`core.profiles.active_key`: the owner's `""` when profiles are off). Switching profiles moves
    the key, so one profile's numbers are never printed as another's.
    """
    from core import driver as driver_mod
    from core import profiles
    from core.session import list_session_folders, one_walk
    from laps import facts as lap_facts

    wanted_driver = profiles.active_key() if driver is None else str(driver or "")
    base = _sessions(sessions_dir)
    digest = hashlib.sha1()
    # the rules the stored answers were made by belong to the key: a release that changes what counts
    # as a lap must not go on serving the numbers of the rules before it
    digest.update(f"career-snapshot-v{CACHE_VERSION}/{_rules()}\x00".encode("utf-8"))
    if wanted_driver:                            # the owner's key is the one it always was
        digest.update(f"profile:{wanted_driver}\x00".encode("utf-8"))
    try:
        digest.update(str(base.resolve()).encode("utf-8"))
    except OSError:
        digest.update(str(base).encode("utf-8"))
    digest.update(b"\x00")
    with one_walk():
        folders = sorted(list_session_folders(base), key=lambda path: path.name)
    for folder in folders:
        digest.update(folder.name.encode("utf-8"))
        digest.update(b"\x00")
        try:
            key = lap_facts.drive_key(folder)
        except Exception:                        # a folder that cannot be read is named as it is
            key = None
        digest.update(json.dumps(key, sort_keys=True, separators=(",", ":")).encode("utf-8"))
        digest.update(b"\x00")
        digest.update(repr(driver_mod.stamp(folder)).encode("utf-8"))
        digest.update(b"\x00")
        digest.update(str(driver_mod.key(folder)).encode("utf-8"))
        digest.update(b"\x01")
    return digest.hexdigest()


def _write_json_compact(path: Path, payload: Any) -> None:
    """Write the snapshot atomically, without indentation: it is a cache read back by the page.

    The same temp-file-and-replace rule as `core.session.write_json_atomic` (a reader never sees
    half a file; Windows' moment-of-replacement lock is retried), with compact separators: a
    2,000-lap snapshot is 2.8 MB compact against 5.5 MB indented, and the page parses it per visit.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f"{path.suffix}.{os.getpid()}-{threading.get_ident()}.tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, separators=(",", ":"), ensure_ascii=False, sort_keys=True)
            handle.flush()
    except OSError:                              # a full disk: leave no half file behind
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    for attempt in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 19:
                break
            time.sleep(0.02)
    path.write_text(tmp.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    tmp.unlink(missing_ok=True)


def _read_json_file(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_build(cache_dir: Path, key: str, state: str, why: str) -> None:
    """What the last build attempt said — read by `status()` so a failure is a sentence, not a loop."""
    payload = {"key": key, "state": state, "at": round(time.time(), 3), "why": why}
    try:
        from core.session import write_json_atomic

        cache_dir.mkdir(parents=True, exist_ok=True)
        write_json_atomic(cache_dir / BUILD_FILE, payload, durable=False)
    except Exception:                            # a cache that cannot be written is a slower page
        pass


def _thin_outline(facts: Any, limit: int) -> list[tuple[float, float]]:
    """The lap's recorded x/z line, down to at most `limit` points (every point a recorded one)."""
    try:
        _distances, xs, zs = facts.line_arrays()
    except Exception:
        return []
    count = len(xs)
    if count < 2:
        return []
    step = max(1, int(math.ceil(count / float(max(2, limit)))))
    indexes = list(range(0, count, step))
    if indexes[-1] != count - 1:
        indexes.append(count - 1)
    points: list[tuple[float, float]] = []
    for index in indexes:
        x, z = float(xs[index]), float(zs[index])
        if math.isfinite(x) and math.isfinite(z):
            points.append((x, z))
    return points


def _outline_flat(points: Sequence[tuple[float, float]],
                  box: tuple[float, float, float, float]) -> list[int]:
    """The points in a 0..1000 square, the track's own shape: `[x0, y0, x1, y1, ...]` integers."""
    xmin, zmin, xmax, zmax = box
    pad = 24.0
    xr = max(xmax - xmin, 1e-6)
    zr = max(zmax - zmin, 1e-6)
    scale = min((1000.0 - 2.0 * pad) / xr, (1000.0 - 2.0 * pad) / zr)
    ox = (1000.0 - xr * scale) / 2.0 - xmin * scale
    oy = (1000.0 - zr * scale) / 2.0 - zmin * scale
    flat: list[int] = []
    for x, z in points:
        flat.append(int(min(1000, max(0, round(x * scale + ox)))))
        flat.append(int(min(1000, max(0, round(z * scale + oy)))))
    return flat


def _outline_d(flat: Sequence[int]) -> str:
    """`[x0, y0, x1, y1, ...]` as a compact SVG path (`M`, then relative `h`/`v`/`l`)."""
    if len(flat) < 4:
        return ""
    parts = [f"M{flat[0]} {flat[1]}"]
    px, py = int(flat[0]), int(flat[1])
    for index in range(2, len(flat), 2):
        x, y = int(flat[index]), int(flat[index + 1])
        dx, dy = x - px, y - py
        if dx == 0 and dy == 0:
            continue
        if dy == 0:
            parts.append(f"h{dx}")
        elif dx == 0:
            parts.append(f"v{dy}")
        else:
            parts.append(f"l{dx} {dy}")
        px, py = x, y
    return "".join(parts)


def _sample_by_distance(rows: Sequence[tuple[float, float, float]], limit: int
                        ) -> list[tuple[float, float, float]]:
    """The recorded row nearest each of `limit` evenly spaced distances along the lap.

    Nearest, never an average: every point of the profile is one row the recording took, and the
    distance of that row is kept beside it.
    """
    count = len(rows)
    if count <= limit:
        return list(rows)
    d0, d1 = rows[0][0], rows[-1][0]
    span = max(d1 - d0, 1e-9)
    out: list[tuple[float, float, float]] = []
    index = 0
    for k in range(limit):
        target = d0 + span * k / float(limit - 1)
        while index + 1 < count and abs(rows[index + 1][0] - target) <= abs(rows[index][0] - target):
            index += 1
        out.append(rows[index])
    return out


def _mountain_names(game: str, track: str, layout: str, length_m: float,
                    span_m: float) -> list[dict[str, Any]]:
    """Up to `MOUNTAIN_NAMES` of the layout's own corner names, spread along the lap.

    The names are `analysis.names`' own anchored table (`docs/reference/nordschleife-corner-table.json`
    and the like): no table, or a table whose anchor was not measured for this layout, names nothing.
    """
    try:
        from analysis import names as names_mod

        table = names_mod.load(game, track, layout, length_hint_m=length_m or None)
    except Exception:
        return []
    if not getattr(table, "available", False):
        return []
    lap_len = float(getattr(table, "lap_length_m", 0.0) or 0.0)
    seen: set[str] = set()
    candidates: list[tuple[float, str]] = []
    for section in sorted(table.sections, key=lambda item: item.start_m):
        start, end = float(section.start_m), float(section.end_m)
        if end < start and lap_len > 0:
            end += lap_len
        mid = (start + end) / 2.0
        if lap_len > 0:
            mid = mid % lap_len
        if not table.in_layout(mid):
            continue
        if section.name in seen:
            continue
        seen.add(section.name)
        candidates.append((mid, section.name))
    candidates.sort()
    if not candidates:
        return []
    span = span_m or lap_len or 1.0
    gap = span / float(MOUNTAIN_NAMES + 1) * 0.8
    picked: list[dict[str, Any]] = []
    last: float | None = None
    for at_m, name in candidates:
        if last is not None and at_m - last < gap:
            continue
        picked.append({"name": name, "at_m": round(at_m, 1)})
        last = at_m
        if len(picked) >= MOUNTAIN_NAMES:
            break
    return picked


def _mountain_for(lap: Mapping[str, Any]) -> dict[str, Any]:
    """The height-and-speed profile of one counted lap, from its own recording, or why there is none."""
    from laps import columns as lap_columns
    from laps import facts as lap_facts

    folder = Path(str(lap["folder"]))
    number = int(lap["lap"])
    try:
        lap_file = lap_facts.laps_of(folder).get(number)
    except Exception as exc:
        return {"missing": f"the lap's file could not be listed ({type(exc).__name__})"}
    if lap_file is None:
        return {"missing": "this lap's file is not in its folder"}
    try:
        store = lap_columns.load(lap_file, ("lap_dist_m", "y_m", "speed_kmh"))
    except Exception as exc:
        return {"missing": f"the lap's recording could not be read ({type(exc).__name__})"}
    if not store.has("lap_dist_m") or not store.has("y_m") or not store.has("speed_kmh"):
        return {"missing": "this recording has no height or speed columns"}
    distances = store.values("lap_dist_m")
    heights = store.values("y_m")
    speeds = store.values("speed_kmh")
    rows: list[tuple[float, float, float]] = []
    for distance, height, speed in zip(distances, heights, speeds):
        if distance is None or height is None or speed is None:
            continue
        try:
            rows.append((float(distance), float(height), float(speed)))
        except (TypeError, ValueError):
            continue
    if len(rows) < 2:
        return {"missing": "this recording carries no height along the lap"}
    rows.sort(key=lambda row: row[0])
    d0, d1 = rows[0][0], rows[-1][0]
    span = d1 - d0
    if span <= 0:
        return {"missing": "the lap's positions do not advance"}
    sampled = _sample_by_distance(rows, MOUNTAIN_SAMPLES)
    heights_kept = [row[1] for row in sampled]
    speeds_kept = [row[2] for row in sampled]
    return {
        "d0": round(d0, 1),
        "d1": round(d1, 1),
        "length_m": round(span, 1),
        "d": [round(row[0] - d0, 1) for row in sampled],
        "y": [round(row[1], 2) for row in sampled],
        "v": [round(row[2], 1) for row in sampled],
        "h_min": round(min(heights_kept), 2),
        "h_max": round(max(heights_kept), 2),
        "v_min": round(min(speeds_kept), 1),
        "v_max": round(max(speeds_kept), 1),
        "samples": len(sampled),
        "lap": number,
        "session_id": str(lap["session_id"]),
        "time_s": float(lap["time_s"]),
        "date_utc": str(lap.get("date_utc") or ""),
        "names": _mountain_names(str(lap.get("game") or ""), str(lap.get("track") or ""),
                                 str(lap.get("layout") or ""),
                                 float(lap.get("length_m") or 0.0), span),
    }


def _staircase_of(laps: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Every counted lap that was quicker than every counted lap before it, with its gain."""
    records: list[dict[str, Any]] = []
    best: float | None = None
    for index, lap in enumerate(laps):
        time_s = float(lap["time_s"])
        if best is not None and not time_s < best - 1e-9:
            continue
        records.append({
            "lap_index": index,
            "time_s": time_s,
            "gain_s": None if best is None else round(best - time_s, 3),
            "date_utc": str(lap.get("date_utc") or ""),
            "date": lap.get("date"),
            "lap": int(lap["lap"]),
            "session_id": str(lap["session_id"]),
            "href": lap["href"],
        })
        best = time_s
    return records


def _track_pictures(summary: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Every picture's numbers for every track with a counted lap, and the tracks' order."""
    from laps import facts as lap_facts
    from laps.history import session_link

    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for lap in summary.get("laps") or []:
        groups.setdefault((str(lap.get("track") or ""), str(lap.get("layout") or "")), []).append(lap)

    pairs: list[tuple[str, str]] = []
    for row in summary.get("tracks") or []:
        pair = (str(row.get("track") or ""), str(row.get("layout") or ""))
        if pair in groups and pair not in pairs:
            pairs.append(pair)
    for pair in sorted(groups):
        if pair not in pairs:
            pairs.append(pair)

    tracks: dict[str, Any] = {}
    keys: list[str] = []
    for track_name, layout_name in pairs:
        key = f"{track_name}/{layout_name}"
        keys.append(key)
        laps = sorted(groups[(track_name, layout_name)],
                      key=lambda r: (str(r.get("date_utc") or ""), str(r.get("session_id") or ""),
                                     int(r.get("lap") or 0)))
        dense = len(laps) > COLLECTION_DENSE_AT
        limit = OUTLINE_POINTS_DENSE if dense else OUTLINE_POINTS
        folders: dict[str, Any] = {}
        raw_outlines: list[list[tuple[float, float]]] = []
        for lap in laps:
            folder = str(lap["folder"])
            if folder not in folders:
                try:
                    # a stored answer is used as it is, whatever rules it was made by: an old drive
                    # is never read again to draw a picture. Only a lap nothing is stored for yet (the
                    # drive that has just ended) is worked out, once, as any page's first look does
                    held = lap_facts.of_folder(folder, build=False, allow_stale=True)
                    wanted = {int(other["lap"]) for other in laps if str(other["folder"]) == folder}
                    if held is None or not wanted <= set(held.laps):
                        held = lap_facts.of_folder(folder)
                    folders[folder] = held
                except Exception as exc:
                    folders[folder] = exc
            entry = folders[folder]
            outline: list[tuple[float, float]] = []
            if entry is not None and not isinstance(entry, Exception):
                facts = entry.laps.get(int(lap["lap"]))
                if facts is not None and facts.line_points >= 2:
                    outline = _thin_outline(facts, limit)
            raw_outlines.append(outline)

        xs = [x for outline in raw_outlines for x, _z in outline]
        zs = [z for outline in raw_outlines for _x, z in outline]
        box = (min(xs), min(zs), max(xs), max(zs)) if xs else None

        times = [float(lap["time_s"]) for lap in laps]
        t_min, t_max = min(times), max(times)
        best_index = min(range(len(laps)),
                         key=lambda i: (float(laps[i]["time_s"]), int(laps[i]["lap"]),
                                        str(laps[i]["session_id"])))

        def ink_of(time_s: float) -> float:
            if t_max - t_min <= 1e-9:
                return round((INK_SLOW + INK_FAST) / 2.0, 2)
            share = (t_max - time_s) / (t_max - t_min)
            return round(INK_SLOW + (INK_FAST - INK_SLOW) * max(0.0, min(1.0, share)), 2)

        collection: list[dict[str, Any]] = []
        for index, lap in enumerate(laps):
            number = int(lap["lap"])
            session_id = str(lap["session_id"])
            collection.append({
                "date_utc": str(lap.get("date_utc") or ""),
                "date": lap.get("date"),
                "lap": number,
                "session_id": session_id,
                "time_s": float(lap["time_s"]),
                "href": session_link(session_id, number),
                "best": index == best_index,
                "ink": ink_of(float(lap["time_s"])),
                "o": _outline_flat(raw_outlines[index], box) if (box and raw_outlines[index]) else [],
            })

        best_lap = dict(laps[best_index])
        best_lap["href"] = collection[best_index]["href"]
        mountain = _mountain_for(best_lap)

        tracks[key] = {
            "track": track_name,
            "layout": layout_name,
            "laps": len(laps),
            "dense": dense,
            "best_index": best_index,
            "best": {"lap": best_lap["lap"], "session_id": best_lap["session_id"],
                     "time_s": float(best_lap["time_s"]), "date_utc": best_lap["date_utc"],
                     "href": best_lap["href"]},
            "collection": collection,
            "mountain": mountain,
            "staircase": _staircase_of(collection),
            "no_outline": sum(1 for outline in raw_outlines if not outline),
        }
    return tracks, keys


def snapshot_file(driver: str | None = None) -> str:
    """The snapshot's file name for one driver key: `pool.json` for the owner, a hashed name else.

    The owner's file is the one v0.4.9 wrote; a named profile gets a file of its own so switching
    back to a profile shows its kept numbers at once instead of rebuilding them. The name is a
    digest of the profile name (never the name itself), so a file name carries no personal text.
    """
    wanted = str(driver or "")
    if not wanted:
        return SNAPSHOT_FILE
    return f"pool-{hashlib.sha1(wanted.encode('utf-8')).hexdigest()[:12]}.json"


def build_snapshot(sessions_dir: str | Path | None = None, *, key: str | None = None,
                   driver: str | None = None) -> dict[str, Any]:
    """The whole snapshot for the pool: `career_summary` plus every track's pictures.

    This is the one function that reads lap files (the facts of each counted lap's line, and the
    best lap's own columns for the height); it runs in the worker process, never on a page request.
    `driver` is whose Career page the snapshot is for (`core.driver.key`), defaulting to the active
    profile (`core.profiles.active_key`).
    """
    from core import profiles

    started = time.perf_counter()
    wanted_driver = profiles.active_key() if driver is None else str(driver or "")
    base = _sessions(sessions_dir)
    from core.session import one_walk, stored_only

    with one_walk(), stored_only("the career page"):
        # a page's rule (`core.session.stored_only`): while a background sweep is live for this pool,
        # a drive it has not reached yet is answered from its own claims and marked as being
        # updated — the sweep finishes the answer and `core.warm_worker` rebuilds this snapshot —
        # rather than reading the same laps a second time beside it.
        current = key if key is not None else pool_key(base, driver=wanted_driver)
        summary = career_summary(base, driver=wanted_driver)
        tracks, order = _track_pictures(summary)
    kept = {name: value for name, value in summary.items() if name != "laps"}
    return {
        "v": CACHE_VERSION,
        "key": current,
        "driver": wanted_driver,
        "pool": _pool_name(base),
        "rules": _rules(),
        "built_s": round(time.perf_counter() - started, 3),
        "built_at": round(time.time(), 3),
        "summary": kept,
        "tracks": tracks,
        "track_order": order,
    }


def load_snapshot(sessions_dir: str | Path | None = None, *, cache_dir: str | Path | None = None,
                  key: str | None = None, driver: str | None = None) -> dict[str, Any] | None:
    """The kept snapshot when it is this pool's, else `None` (never another pool's answer)."""
    from core import profiles

    wanted_driver = profiles.active_key() if driver is None else str(driver or "")
    base = _sessions(sessions_dir)
    cdir = cache_directory(cache_dir)
    data = _read_json_file(cdir / snapshot_file(wanted_driver))
    if not isinstance(data, dict) or data.get("v") != CACHE_VERSION:
        return None
    current = key if key is not None else pool_key(base, driver=wanted_driver)
    if data.get("key") != current:
        return None
    if str(data.get("driver") or "") != wanted_driver:
        return None
    if not isinstance(data.get("summary"), dict) or not isinstance(data.get("tracks"), dict):
        return None
    return data


def last_snapshot(sessions_dir: str | Path | None = None, *,
                  cache_dir: str | Path | None = None,
                  driver: str | None = None) -> dict[str, Any] | None:
    """The kept snapshot of this sessions folder, even when drives were added since.

    Only for while a drive is being recorded, and the page then says when it was made
    (`while_recording_note`). Another folder's snapshot, another profile's, or one made by other
    rules, is not it.
    """
    from core import profiles

    wanted_driver = profiles.active_key() if driver is None else str(driver or "")
    data = _read_json_file(cache_directory(cache_dir) / snapshot_file(wanted_driver))
    if not isinstance(data, dict) or data.get("v") != CACHE_VERSION:
        return None
    if data.get("pool") != _pool_name(_sessions(sessions_dir)) or data.get("rules") != _rules():
        return None
    if str(data.get("driver") or "") != wanted_driver:
        return None
    if not isinstance(data.get("summary"), dict) or not isinstance(data.get("tracks"), dict):
        return None
    return data


def _updating(snapshot: Any) -> int:
    """How many drives the snapshot says have no current stored answer yet."""
    if not isinstance(snapshot, dict):
        return 0
    summary = snapshot.get("summary")
    if not isinstance(summary, dict):
        return 0
    try:
        return int(summary.get("updating") or 0)
    except (TypeError, ValueError):
        return 0


def refresh(sessions_dir: str | Path | None = None, *, cache_dir: str | Path | None = None,
            wait_s: float = 0.0, driver: str | None = None) -> dict[str, Any]:
    """Build the snapshot if the kept one is not this pool's; one builder at a time.

    Takes the cache folder's own lock (`ingest.lock.try_acquire`), so two windows asking at once
    build one snapshot. `wait_s` is how long to wait for another builder: the drives may have changed
    since that one looked, so the one that waited looks again instead of leaving. A drive that
    changes while its snapshot is being built is built once more. A failure, of the work or of
    writing it down, is written to `build.json` and raised: the page says what happened and the next
    visit tries again.
    """
    from ingest import lock as folder_lock
    from core import profiles

    wanted_driver = profiles.active_key() if driver is None else str(driver or "")
    base = _sessions(sessions_dir)
    cdir = cache_directory(cache_dir)
    cdir.mkdir(parents=True, exist_ok=True)
    lock = folder_lock.try_acquire(cdir)
    until = time.monotonic() + max(0.0, float(wait_s))
    while not lock.held:
        if time.monotonic() >= until:
            return {"built": False, "why": "another build is already running", "key": None}
        time.sleep(0.25)
        lock = folder_lock.try_acquire(cdir)
    try:
        # asked with the lock in hand and before every build: a drive can begin while this waited,
        # and nothing is worked out beside one
        if recording_now(base):
            return {"built": False, "why": RECORDING, "key": None}
        result = _refresh_held(base, cdir, wanted_driver)
        for _again in range(2):
            if (not result["built"] or recording_now(base)
                    or pool_key(base, driver=wanted_driver) == result["key"]):
                break
            result = _refresh_held(base, cdir, wanted_driver)
        return result
    finally:
        lock.release()


def _refresh_held(base: Path, cdir: Path, driver: str = "") -> dict[str, Any]:
    """One look and, when it is needed, one build. The caller holds the lock."""
    key = pool_key(base, driver=driver)
    kept = _read_json_file(cdir / snapshot_file(driver))
    if (isinstance(kept, dict) and kept.get("v") == CACHE_VERSION and kept.get("key") == key
            and str(kept.get("driver") or "") == str(driver or "")
            and not _updating(kept)):
        _write_build(cdir, key, "ok", "")
        return {"built": False, "why": "already current", "key": key,
                "built_s": kept.get("built_s")}
    # a fresh look at the pool: the builder runs in its own process, and a process that asks
    # twice (a test, a tool) must not be answered from the folded corpus of the first ask
    try:
        from laps import pb as pb_mod

        pb_mod.forget()
    except Exception:
        pass
    try:
        snapshot = (build_snapshot(base, key=key, driver=driver) if driver
                    else build_snapshot(base, key=key))
        _write_json_compact(cdir / snapshot_file(driver), snapshot)
    except Exception as exc:
        _write_build(cdir, key, "failed", f"{type(exc).__name__}: {exc}")
        raise
    _write_build(cdir, key, "ok", "")
    return {"built": True, "key": key, "built_s": snapshot["built_s"]}


def status(sessions_dir: str | Path | None = None, *, cache_dir: str | Path | None = None,
           key: str | None = None, driver: str | None = None) -> dict[str, Any]:
    """Is the snapshot ready? `ready`, `building`, `idle` or `failed` with its sentence.

    `key` names the pool the asking page wants; without it the drives on disk are looked through.
    `idle` is said when no process is building: the worker has not begun yet, or it was stopped. The
    page that hears it for a while opens itself again, which starts another one.
    """
    from core import profiles
    from core.session import one_walk
    from ingest import lock as folder_lock

    wanted_driver = profiles.active_key() if driver is None else str(driver or "")
    base = _sessions(sessions_dir)
    cdir = cache_directory(cache_dir)
    snap_name = snapshot_file(wanted_driver)
    if key is None:
        with one_walk():
            key = pool_key(base, driver=wanted_driver)
    # the small file first: it is written after the snapshot, and this is asked about once a second
    build = _read_json_file(cdir / BUILD_FILE)
    if (isinstance(build, dict) and build.get("key") == key and build.get("state") == "ok"
            and (cdir / snap_name).is_file()):
        return {"state": "ready", "key": key}
    kept = _read_json_file(cdir / snap_name)
    if isinstance(kept, dict) and kept.get("v") == CACHE_VERSION and kept.get("key") == key:
        return {"state": "ready", "key": key, "built_s": kept.get("built_s")}
    if (isinstance(build, dict) and build.get("key") == key and build.get("state") == "failed"):
        at = build.get("at")
        if isinstance(at, (int, float)) and time.time() - float(at) < RETRY_S:
            return {"state": "failed", "key": key, "why": str(build.get("why") or "")}
    if cdir.is_dir():
        probe = folder_lock.try_acquire(cdir, attempts=1)
        if not probe.held:
            if probe.holder is None:             # nobody holds it: the folder itself refuses
                return {"state": "failed", "key": key,
                        "why": probe.note or "the app's cache folder cannot be written"}
            return {"state": "building", "key": key}
        probe.release()
    return {"state": "idle", "key": key}


def start_build(sessions_dir: str | Path | None = None, *,
                cache_dir: str | Path | None = None, driver: str | None = None) -> bool:
    """Start `core.career_worker` in a process of its own, with no console window; True when started.

    The same shape as `core.warm.spawn_worker`: `core.no_window.launch` picks the interpreter that
    can be started without a console, no pipe is read and nothing waits. A worker that cannot be
    started costs a page that stays on "preparing", never a wrong answer.
    """
    import subprocess

    from core import no_window
    from core.session import project_root

    from core import profiles

    wanted_driver = profiles.active_key() if driver is None else str(driver or "")
    args = [f"--pool={_sessions(sessions_dir)}"]
    if cache_dir is not None:
        args.append(f"--cache={Path(cache_dir)}")
    if wanted_driver:
        args.append(f"--driver={wanted_driver}")
    plan = no_window.launch("core.career_worker", *args)
    kwargs: dict[str, Any] = {"cwd": str(project_root()), "stdin": subprocess.DEVNULL,
                              "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                              "close_fds": True}
    if plan["creationflags"]:
        kwargs["creationflags"] = plan["creationflags"]
    try:
        subprocess.Popen(plan["argv"], env=plan["env"], **kwargs)
    except OSError:
        return False
    return True


# ------------------------------------------------------------------------------------------------
# The pictures
# ------------------------------------------------------------------------------------------------

def _track_entries(snapshot: Mapping[str, Any]) -> list[tuple[str, Mapping[str, Any]]]:
    tracks = snapshot.get("tracks") or {}
    order = list(snapshot.get("track_order") or tracks.keys())
    return [(key, tracks[key]) for key in order if key in tracks]


def _collection_title(lap: Mapping[str, Any]) -> str:
    parts = [_day_month(lap.get("date_utc")), _clock(lap.get("time_s"))]
    if lap.get("best"):
        parts.append("your best")
    return " · ".join(parts)


def _collection_cells(entry: Mapping[str, Any]) -> list[str]:
    """One `<a>` per counted lap: the track outline, its ink, and the link to that lap."""
    cells: list[str] = []
    dense = bool(entry.get("dense"))
    for index, lap in enumerate(entry.get("collection") or []):
        title = _collection_title(lap)
        path = _outline_d(lap.get("o") or [])
        if path:
            inner = (f'<svg viewBox="0 0 1000 1000" aria-hidden="true" focusable="false">'
                     f'<path d="{path}"/></svg>')
        else:
            inner = f'<span class="nopos">{"—" if dense else "no position"}</span>'
        classes = "lap best" if lap.get("best") else "lap"
        delay = min(index, COLLECTION_ANIMATE_AT)
        cells.append(
            f'<a class="{classes}" href="{_esc(lap.get("href"))}" '
            f'style="--ink:{float(lap.get("ink", 0.6)):.2f};--i:{delay}" '
            f'title="{_esc(title)}" aria-label="{_esc(title)}">{inner}</a>')
    return cells


def _collection_inner(entry: Mapping[str, Any]) -> str:
    """The inline grid of small drawings (each is its own small `<svg>`, so a phone reflows it)."""
    dense = bool(entry.get("dense"))
    classes = "collection dense" if dense else "collection"
    if len(entry.get("collection") or []) <= COLLECTION_ANIMATE_AT:
        classes += " animate"
    return f'<div class="{classes}">' + "".join(_collection_cells(entry)) + "</div>"


def _collection_standalone(entry: Mapping[str, Any]) -> tuple[str, float, float]:
    """The collection as one SVG grid for the saved file — the sketch's own 46 x 58 cells."""
    laps = list(entry.get("collection") or [])
    cols = 23 if len(laps) <= 240 else 34
    cell_w, cell_h = 46.0, 58.0
    rows = max(1, int(math.ceil(len(laps) / float(cols))))
    width, height = cols * cell_w, rows * cell_h
    parts: list[str] = []
    for index, lap in enumerate(laps):
        x = (index % cols) * cell_w
        y = (index // cols) * cell_h
        title = _collection_title(lap)
        path = _outline_d(lap.get("o") or [])
        best = bool(lap.get("best"))
        classes = "lap best" if best else "lap"
        ink = 1.0 if best else float(lap.get("ink", 0.6))
        body = (f'<rect width="{cell_w:g}" height="{cell_h:g}" fill="var(--bg)"/>')
        if path:
            # the outline's points are in a 1000 x 1000 square: its own view puts them in the cell
            body += (f'<svg x="1" y="1" width="{cell_w - 2:g}" height="{cell_w - 2:g}" '
                     f'viewBox="0 0 1000 1000">'
                     f'<path d="{path}" fill="none" stroke="var(--{"sel" if best else "fg"})" '
                     f'stroke-opacity="{ink:.2f}" '
                     f'stroke-width="{2.2 if best else 1.15:g}" stroke-linejoin="round" '
                     f'vector-effect="non-scaling-stroke"/></svg>')
        else:
            body += (f'<text x="{cell_w / 2:g}" y="{cell_h / 2 + 3:g}" text-anchor="middle" '
                     f'class="nopos">no position</text>')
        if best:
            body += (f'<text x="{cell_w / 2:g}" y="{cell_h - 4:g}" text-anchor="middle" '
                     f'class="bt">{_esc(_clock(lap.get("time_s")))}</text>')
        parts.append(f'<g class="{classes}" transform="translate({x:g},{y:g})">'
                     f'<title>{_esc(title)}</title>{body}</g>')
    return "".join(parts), width, height


def _mountain_inner(mountain: Mapping[str, Any]) -> str:
    """The mountain's drawing: one recorded column per sample, height up, speed in the ink."""
    d = list(mountain.get("d") or [])
    y = list(mountain.get("y") or [])
    v = list(mountain.get("v") or [])
    count = min(len(d), len(y), len(v))
    if count < 2:
        return ""
    width, height = 1000.0, 350.0
    top, base = 92.0, 300.0
    span = float(mountain.get("d1", 0.0)) - float(mountain.get("d0", 0.0))
    span = span if span > 0 else max(float(d[-1]), 1.0)
    h_min = float(mountain.get("h_min", 0.0))
    h_range = max(float(mountain.get("h_max", h_min)) - h_min, 1e-6)
    v_min = float(mountain.get("v_min", 0.0))
    v_range = max(float(mountain.get("v_max", v_min)) - v_min, 1e-6)
    step = width / float(count)
    stroke_w = max(0.55, step * 0.7)
    lines: list[str] = []
    tops: list[tuple[float, float]] = []
    for index in range(count):
        x = (float(d[index]) / span) * width
        x = min(width, max(0.0, x))
        height_share = (float(y[index]) - h_min) / h_range
        y_top = base - height_share * (base - top)
        ink = 0.16 + 0.84 * max(0.0, min(1.0, (float(v[index]) - v_min) / v_range))
        title = (f"{float(d[index]) / 1000.0:.1f} km · {float(v[index]):.0f} km/h · "
                 f"{float(y[index]) - h_min:.0f} m above the lowest point")
        lines.append(
            f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{base:.0f}" y2="{y_top:.1f}" '
            f'stroke-opacity="{ink:.2f}"><title>{_esc(title)}</title></line>')
        tops.append((x, y_top))

    labels: list[str] = []
    d0 = float(mountain.get("d0", 0.0))
    name_index = 0
    for item in mountain.get("names") or []:
        at = float(item.get("at_m", 0.0)) - d0
        if at < 0 or at > span:
            continue
        x = (at / span) * width
        x = min(width, max(0.0, x))
        nearest = min(tops, key=lambda pair: abs(pair[0] - x)) if tops else (x, base)
        y_top = nearest[1]
        label_y = max(16.0, y_top - 38.0)
        anchor = "middle"
        if x < 70.0:
            anchor = "start"
        elif x > width - 70.0:
            anchor = "end"
        labels.append(
            f'<g class="mname n{name_index}">'
            f'<line class="leader" x1="{x:.1f}" x2="{x:.1f}" y1="{max(0.0, y_top - 2.0):.1f}" '
            f'y2="{label_y + 5.0:.1f}"/>'
            f'<text class="cn" x="{x:.1f}" y="{label_y:.1f}" text-anchor="{anchor}">'
            f'{_esc(item.get("name"))}</text></g>')
        name_index += 1

    mid = float(mountain.get("length_m", span)) / 2.0
    total = float(mountain.get("length_m", span))
    axis = (
        f'<line class="base" x1="0" x2="{width:.0f}" y1="{base:.0f}" y2="{base:.0f}"/>'
        f'<text class="axis" x="0" y="{base + 22:.0f}">0 m</text>'
        f'<text class="axis" x="{width / 2:.0f}" y="{base + 22:.0f}" '
        f'text-anchor="middle">{_esc(_distance_axis(mid))}</text>'
        f'<text class="axis" x="{width:.0f}" y="{base + 22:.0f}" '
        f'text-anchor="end">{_esc(_distance_axis(total))}</text>')
    return (f'<g class="rise" stroke="var(--sel)" stroke-width="{stroke_w:.2f}">'
            + "".join(lines) + "</g>" + "".join(labels) + axis)


def _staircase_inner(entry: Mapping[str, Any]) -> str:
    """The staircase's drawing: one step down per record, the date and the gain beside it."""
    records = list(entry.get("staircase") or [])
    if not records:
        return ""
    total = max(int(entry.get("laps") or 0), len(records))
    width, height = 1000.0, 360.0
    left, right, top, bottom = 26.0, 26.0, 48.0, 42.0
    count = len(records)
    t_first = float(records[0]["time_s"])
    t_best = float(records[-1]["time_s"])
    t_range = max(t_first - t_best, 1e-9)

    def x_of(index: int) -> float:
        if total <= 1:
            return width / 2.0
        return left + (width - left - right) * (index / float(total - 1))

    def y_of(time_s: float) -> float:
        if count <= 1 or t_first - t_best <= 1e-9:
            return (top + (height - bottom)) / 2.0
        # a record is a step **down**: the first one stands at the top, the best at the foot
        return top + ((t_first - time_s) / t_range) * (height - top - bottom)

    points = [(x_of(int(r["lap_index"])), y_of(float(r["time_s"]))) for r in records]
    if count == 1:
        path_d = f"M{points[0][0]:.1f} {points[0][1]:.1f}H{x_of(total - 1):.1f}"
    else:
        chunks = [f"M{points[0][0]:.1f} {points[0][1]:.1f}"]
        for x, y in points[1:]:
            chunks.append(f"H{x:.1f}V{y:.1f}")
        chunks.append(f"H{x_of(total - 1):.1f}")          # how long the best has stood since
        path_d = "".join(chunks)

    nodes: list[str] = []
    for index, (record, (x, y)) in enumerate(zip(records, points)):
        best = index == count - 1
        parts = [_clock(record["time_s"]), _day_month(record.get("date_utc"))]
        gain = record.get("gain_s")
        if gain is None:
            parts.append("first record")
        else:
            parts.append(f"{float(gain):.3f} s quicker")
        title = " · ".join(parts)
        nodes.append(
            f'<circle class="node{" best" if best else ""}" cx="{x:.1f}" cy="{y:.1f}" '
            f'r="{5.4 if best else 4.2}"><title>{_esc(title)}</title></circle>')

    # the labels: every record while there are few, else the first, the last and an even spread
    if count <= STAIRCASE_LABELS_MAX:
        labelled = list(range(count))
    else:
        picks = {0, count - 1}
        for k in range(1, STAIRCASE_LABELS_MAX - 1):
            picks.add(int(round(k * (count - 1) / float(STAIRCASE_LABELS_MAX - 1))))
        labelled = sorted(picks)

    # placement: two lines beside the node, above the step where there is room and below it
    # otherwise; the best record's label is placed first so it is never the one dropped, and a
    # label that would run into one already placed is left to its `<title>` (the step is still there)
    label_specs = []
    for position, index in enumerate(labelled):
        record = records[index]
        x, y = points[index]
        best = index == count - 1
        clock_text = _clock(record["time_s"])
        gain = record.get("gain_s")
        detail = _day_month(record.get("date_utc")) + (
            "" if gain is None else f" · {float(gain):.3f} s quicker")
        if count > 1 and index == 0 and gain is None:
            detail += " · first record"
        label_specs.append((position, index, x, y, best, clock_text, detail))

    def place(order: list[tuple]) -> dict[int, str]:
        boxes: list[tuple[float, float, float, float]] = []
        out: dict[int, str] = {}
        for position, index, x, y, best, clock_text, detail in order:
            width_units = 6.9 * float(max(len(clock_text), len(detail)))
            if count == 1:
                options = [("middle", x, y - 21.0), ("start", x, y - 21.0)]
            else:
                options = []
                for anchor, tx in (("start", x + 10.0), ("end", x - 10.0)):
                    for above in (True, False):
                        line1 = y - 21.0 if above else y + 24.0
                        options.append((anchor, tx, line1))
            chosen = None
            for anchor, tx, line1 in options:
                left = tx if anchor == "start" else (tx - width_units / 2.0 if anchor == "middle"
                                                     else tx - width_units)
                right = left + width_units
                top = line1 - 13.0
                bottom = line1 + 15.0
                if left < 2.0 or right > width - 2.0 or top < 2.0 or bottom > height - 24.0:
                    continue
                if any(not (right + 8.0 < b[0] or left - 8.0 > b[2] or bottom + 4.0 < b[1]
                            or top - 4.0 > b[3]) for b in boxes):
                    continue
                # nor across one of the stairs' own risers: that record is left to its title
                if any(left < points[k][0] < right and top < points[k][1] and bottom > points[k - 1][1]
                       for k in range(1, count)):
                    continue
                chosen = (anchor, tx, line1, (left, top, right, bottom))
                break
            if chosen is None:
                continue
            anchor, tx, line1, box = chosen
            boxes.append(box)
            line2 = line1 + 13.0
            dt_class = "v" if best else "t"
            kind = "lab last" if best else "lab"
            out[position] = (
                f'<text class="{kind} n{position}" text-anchor="{anchor}">'
                f'<tspan class="{dt_class}" x="{tx:.1f}" y="{line1:.1f}">{_esc(clock_text)}</tspan>'
                f'<tspan class="d" x="{tx:.1f}" y="{line2:.1f}">{_esc(detail)}</tspan></text>')
        return out

    priority = sorted(label_specs, key=lambda spec: (0 if spec[1] == count - 1 else 1, spec[0]))
    placed = place(priority)
    labels = [placed[position] for position in sorted(placed)]

    axis = (f'<text class="axis" x="{left:.0f}" y="{height - 10:.0f}">lap 1</text>'
            f'<text class="axis" x="{width - right:.0f}" y="{height - 10:.0f}" '
            f'text-anchor="end">{total} counted lap{"s" if total != 1 else ""}</text>')
    return (f'<path class="step" d="{path_d}" pathLength="1"/>'
            + "".join(nodes) + "".join(labels) + axis)


def _picture_caption(entry: Mapping[str, Any], picture: str) -> str:
    """The one sentence that says what a picture's marks mean."""
    track = f"{entry.get('track') or 'unknown track'} {entry.get('layout') or ''}".strip()
    laps = int(entry.get("laps") or 0)
    if picture == "collection":
        noun = "counted lap" if laps == 1 else "counted laps"
        return (f"Your {laps} {noun} of {track}, in the order you drove them. The stronger the "
                f"line, the quicker the lap; the accent line is your best.")
    if picture == "mountain":
        mountain = entry.get("mountain") or {}
        if mountain.get("missing"):
            return f"The mountain of {track} could not be drawn: {mountain['missing']}."
        span = float(mountain.get("length_m") or 0.0)
        low = float(mountain.get("h_min") or 0.0)
        high = float(mountain.get("h_max") or 0.0)
        v_min = float(mountain.get("v_min") or 0.0)
        v_max = float(mountain.get("v_max") or 0.0)
        return (f"Your best lap of {track} as a landscape: the height of the road over "
                f"{_distance_axis(span)}, {high - low:.0f} m from the lowest point to the highest, "
                f"shaded by the speed recorded there ({v_min:.0f}–{v_max:.0f} km/h: stronger is "
                f"faster, faint is slower). One column is one recorded sample.")
    if picture == "staircase":
        return (f"Every time you beat your own best over your {laps} counted laps of {track}, as a "
                f"step down: the date and how much quicker each record was.")
    return ""


def _standalone_svg(theme: str, view_w: float, view_h: float, inner: str, title: str,
                    extra: str = "") -> str:
    palette = PALETTES[theme]
    variables = ";".join(f"--{name}:{palette[name]}" for name in
                         ("bg", "fg", "muted", "border", "panel", "input", "input-hover", "sel",
                          "sel-bg", "grid", "axis"))
    css = f":root{{{variables}}}text{{font-family:'Segoe UI',system-ui,sans-serif;}}body{{margin:0;background:var(--bg);}}{_SVG_CSS}{extra}"
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {view_w:g} {view_h:g}" '
        f'width="{view_w:g}" height="{view_h:g}" role="img" aria-label="{_esc(title)}">'
        f'<title>{_esc(title)}</title><style>{css}</style>'
        f'<rect width="{view_w:g}" height="{view_h:g}" fill="var(--bg)"/>'
        f'<g class="career">{inner}</g></svg>')


def picture_svg(snapshot: Mapping[str, Any], *, picture: str = "collection",
                track: str | None = None, theme: str = "white") -> str:
    """One picture as a standalone SVG file, in one of the three colour modes (`PALETTES`)."""
    if theme not in PALETTES:
        raise KeyError(f"unknown colour mode {theme!r}")
    entries = _track_entries(snapshot)
    if not entries:
        raise KeyError("no track has a counted lap")
    chosen: tuple[str, Mapping[str, Any]] | None = None
    if track:
        for key, entry in entries:
            if key == track:
                chosen = (key, entry)
                break
    if chosen is None and track:
        raise KeyError(f"no counted laps of {track!r}")
    if chosen is None:
        chosen = entries[0]
    key, entry = chosen
    name = f"{entry.get('track') or ''} {entry.get('layout') or ''}".strip() or "track"
    if picture == "collection":
        inner, width, height = _collection_standalone(entry)
        return _standalone_svg(theme, width, height, inner, f"The collection — {name}")
    if picture == "mountain":
        mountain = entry.get("mountain") or {}
        if mountain.get("missing"):
            text = _picture_caption(entry, "mountain")
            inner = (f'<text x="24" y="60" font-size="22" fill="var(--fg)" '
                     f'font-family="system-ui, sans-serif">{_esc(text)}</text>')
            return _standalone_svg(theme, 1000.0, 120.0, inner, f"The mountain — {name}")
        inner = (f'<svg class="mountain-svg" x="0" y="0" width="1000" height="350" '
                 f'viewBox="0 0 1000 350">{_mountain_inner(mountain)}</svg>')
        return _standalone_svg(theme, 1000.0, 350.0, inner, f"The mountain — {name}")
    if picture == "staircase":
        if not entry.get("staircase"):
            raise KeyError("no record to draw")
        inner = (f'<svg class="staircase-svg" x="0" y="0" width="1000" height="360" '
                 f'viewBox="0 0 1000 360">{_staircase_inner(entry)}</svg>')
        return _standalone_svg(theme, 1000.0, 360.0, inner, f"The staircase — {name}")
    raise KeyError(f"unknown picture {picture!r}")


# ------------------------------------------------------------------------------------------------
# The page
# ------------------------------------------------------------------------------------------------

#: The picture classes, shared by the page and by a saved picture (`_standalone_svg`): the same
#: rules draw both, so the file kept is the drawing on the page, in the mode it was saved from.
_SVG_CSS = """
.collection { display: grid; grid-template-columns: repeat(auto-fill, 46px); gap: 2px; }
.collection.dense { grid-template-columns: repeat(auto-fill, 28px); }
.collection .lap { display: block; aspect-ratio: 1 / 1; border-radius: 2px; text-decoration: none; }
.collection .lap svg { display: block; width: 100%; height: 100%; }
.collection .lap svg path { fill: none; stroke: var(--fg); stroke-opacity: var(--ink, .6);
  stroke-width: 1.05px; stroke-linejoin: round; stroke-linecap: round; vector-effect: non-scaling-stroke; }
.collection .lap.best svg path { stroke: var(--sel); stroke-opacity: 1; stroke-width: 1.9px; }
.collection .lap:hover, .collection .lap:focus-visible { background: var(--input-hover); }
.collection .nopos { display: flex; align-items: center; justify-content: center; height: 100%;
  font-size: .5rem; color: var(--muted); text-align: center; line-height: 1.05; }
g.lap .nopos { font-size: 8px; fill: var(--muted); }
g.lap .bt { font-size: 10px; font-weight: 700; fill: var(--sel); }
.mountain-svg .cn { font-size: 12.5px; fill: var(--fg); font-weight: 600; }
.mountain-svg .axis { font-size: 11.5px; fill: var(--muted); }
.mountain-svg .leader { stroke: var(--muted); stroke-width: .8px; }
.mountain-svg .base { stroke: var(--border); stroke-width: 1px; }
.staircase-svg .step { fill: none; stroke: var(--fg); stroke-width: 1.8px; stroke-linejoin: round; }
.staircase-svg .node { fill: var(--fg); stroke: var(--panel); stroke-width: 1.6px; }
.staircase-svg .node.best { fill: var(--sel); }
.staircase-svg .t { font-size: 11.5px; font-weight: 700; fill: var(--fg); }
.staircase-svg .v { font-size: 11.5px; font-weight: 700; fill: var(--sel); }
.staircase-svg .d { font-size: 10.5px; fill: var(--muted); }
.staircase-svg .axis { font-size: 10.5px; fill: var(--muted); }
"""

_CSS = """
<style>
.career { max-width: 62rem; }
.career .lede { max-width: 46rem; }
.career .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(7.5rem, 1fr));
                 gap: 0 1rem; margin: 1.3rem 0 1.4rem; border-top: 2px solid var(--fg); }
.career .stat { padding: .5rem .2rem .55rem 0; border-bottom: 1px solid var(--border); }
.career .stat b { display: block; font-size: 1.45rem; font-weight: 600; letter-spacing: -.01em;
                  font-variant-numeric: tabular-nums; line-height: 1.2; }
.career .stat span { display: block; color: var(--muted); font-size: .72rem; letter-spacing: .02em; }
.career .pic { margin: 2rem 0 0; }
.career .pic-head { display: flex; align-items: baseline; justify-content: space-between; gap: .8rem;
                    border-top: 1px solid var(--fg); padding-top: .35rem; }
.career h3 { margin: 0; font-size: 1rem; font-weight: 600; letter-spacing: .01em; }
.career h3.sec { margin: 2rem 0 .3rem; border-top: 1px solid var(--fg); padding-top: .35rem; }
.career .pic-sub { margin: .35rem 0 .85rem; color: var(--muted); font-size: .82rem;
                   max-width: 48rem; }
.career .pic-sub strong { color: var(--fg); font-weight: 600; }
.career .save-picture, .career #career-print { font: inherit; font-size: .78rem; color: var(--fg);
  background: none; border: 1px solid var(--border); border-radius: 4px; padding: .1rem .5rem;
  text-decoration: none; cursor: pointer; white-space: nowrap; }
.career .save-picture:hover, .career #career-print:hover { background: var(--input-hover); }
.career .trackpick { display: flex; flex-wrap: wrap; gap: .3rem .5rem; align-items: baseline;
                     font-size: .78rem; color: var(--muted); margin: 0 0 .8rem; }
.career .trackpick a { color: var(--fg); text-decoration: none; padding: .05rem .45rem;
                       border: 1px solid var(--border); border-radius: 4px; background: var(--input); }
.career .trackpick a.on { border-color: var(--sel); color: var(--sel); font-weight: 600;
                          background: var(--sel-bg); }
.career .figure { background: var(--plot, var(--panel)); border: 1px solid var(--border); border-radius: 4px;
                  padding: .5rem .6rem .35rem; }
.career .figure svg { display: block; width: 100%; height: auto; }
.career .staircase .figure svg, .career .mountain .figure svg { max-width: 100%; }
.career .years { display: flex; gap: .4rem; flex-wrap: wrap; align-items: center; font-size: .82rem; }
.career .years a { padding: .05rem .45rem; border: 1px solid var(--border); border-radius: 4px;
                   color: var(--fg); text-decoration: none; background: var(--input); }
.career .years a.on { border-color: var(--sel); background: var(--sel-bg); font-weight: 600; }
.career .yearstrip { display: grid; grid-template-columns: repeat(12, minmax(0, 1fr)); gap: 2px;
                     margin: .5rem 0 .9rem; max-width: 46rem; }
.career .yearstrip .ym { display: block; text-align: center; font-size: .64rem; padding: .2rem 0 .22rem;
                         border-radius: 3px; color: var(--muted); text-decoration: none;
                         border: 1px solid transparent; font-variant-numeric: tabular-nums; }
.career .yearstrip a.ym { color: var(--fg); background: var(--sel-bg); border-color: var(--border); }
.career .yearstrip a.ym b { display: block; font-size: .78rem; font-weight: 600; }
.career .months { display: grid; grid-template-columns: repeat(auto-fill, minmax(13rem, 1fr));
                  gap: .9rem; margin: .4rem 0 1rem; }
.career .month { border: 1px solid var(--border); border-radius: 4px; padding: .4rem .5rem .3rem;
                 background: var(--panel); }
.career .month h4 { margin: 0 0 .25rem; font-size: .8rem; font-weight: 600; letter-spacing: .01em; }
.career .month table { width: 100%; border-collapse: collapse; table-layout: fixed;
                       margin: 0; }
.career .month th, .career .month td { border: none; padding: 1px 0; text-align: center;
                                       font-size: .68rem; font-variant-numeric: tabular-nums; }
.career .month th { color: var(--muted); font-weight: 400; }
.career .day { border-radius: 3px; color: var(--muted); }
.career .day.driven { background: var(--sel-bg); color: var(--fg); font-weight: 600; }
.career .day.lvl1 { box-shadow: inset 0 -2px 0 var(--sel); }
.career .day.lvl2 { box-shadow: inset 0 -4px 0 var(--sel); }
.career .day.lvl3 { box-shadow: inset 0 -6px 0 var(--sel); }
.career .day.lvl4 { box-shadow: inset 0 -8px 0 var(--sel); }
.career .tablewrap { overflow-x: auto; }
.career table.top td.num, .career table.top th.num { text-align: right;
                                                      font-variant-numeric: tabular-nums; }
.career .note { font-size: .82rem; }
.career .prep { max-width: 42rem; }
.career .records { display: none; margin: .3rem 0 .5rem; padding-left: 1.4rem; font-size: .82rem;
                   font-variant-numeric: tabular-nums; }
.career .records a { color: var(--fg); }
""" + _SVG_CSS + """
@keyframes career-in { from { opacity: 0; } to { opacity: 1; } }
html[data-motion="full"] .career .collection.animate .lap { animation: career-in .45s ease-out both;
  animation-delay: calc(var(--i, 0) * 9ms); }
@keyframes career-rise { from { transform: scaleY(0); } to { transform: scaleY(1); } }
html[data-motion="full"] .career .mountain-svg .rise { animation: career-rise .85s cubic-bezier(.2,.7,.3,1) both;
  transform-origin: 50% 100%; }
@keyframes career-draw { to { stroke-dashoffset: 0; } }
html[data-motion="full"] .career .staircase-svg .step { stroke-dasharray: 1; stroke-dashoffset: 1;
  animation: career-draw 1.1s ease-out .1s both; }
html[data-motion="full"] .career .staircase-svg .node { animation: career-in .3s ease-out both;
  animation-delay: 1s; }
@media (prefers-reduced-motion: reduce) {
  html[data-motion="full"] .career .collection.animate .lap,
  html[data-motion="full"] .career .mountain-svg .rise,
  html[data-motion="full"] .career .staircase-svg .node { animation: none; }
  html[data-motion="full"] .career .staircase-svg .step { animation: none; stroke-dasharray: none;
    stroke-dashoffset: 0; }
}
/* SVG type is in the drawing's own units, so a narrow window needs larger units to stay legible
   (a 1000-unit drawing shown 330 px wide shrinks 12.5 units to 4 px otherwise). */
@media (max-width: 760px) {
  .mountain-svg .cn { font-size: 18px; }
  .mountain-svg .axis { font-size: 17px; }
  .mountain-svg .mname.n1, .mountain-svg .mname.n3, .mountain-svg .mname.n5 { display: none; }
  .staircase-svg .t, .staircase-svg .v { font-size: 17px; }
  .staircase-svg .d { font-size: 15px; }
  .staircase-svg .axis { font-size: 15px; }
  .staircase-svg .lab.n1:not(.last), .staircase-svg .lab.n3:not(.last) { display: none; }
}
@media (max-width: 460px) {
  .mountain-svg .cn { font-size: 26px; }
  .mountain-svg .axis { font-size: 24px; }
  .staircase-svg .t, .staircase-svg .v { font-size: 25px; }
  .staircase-svg .d { font-size: 22px; }
  .staircase-svg .axis { font-size: 22px; }
  /* a phone reads the records as a list under the drawing: there is no room for two lines of
     type beside every step at 330 px */
  .staircase-svg .lab { display: none; }
  .career .records { display: block; }
}
@media (max-width: 640px) {
  .career .stats { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .career .collection { grid-template-columns: repeat(auto-fill, 40px); gap: 1px; }
  .career .collection.dense { grid-template-columns: repeat(auto-fill, 24px); gap: 1px; }
  .career .months { grid-template-columns: 1fr; }
  .career .yearstrip { grid-template-columns: repeat(6, minmax(0, 1fr)); }
}
@media print {
  @page { size: A4 portrait; margin: 12mm; }
  html, body { background: #fff !important; color: #000 !important; }
  :root, html.theme-grey, html.theme-dark { --bg: #fff; --fg: #000; --muted: #333;
    --border: #999; --panel: #fff; --input: #fff; --input-hover: #fff; --sel: #000;
    --sel-bg: #eee; --grid: #ddd; --axis: #555; }
  .themes, .motionpanel, #live, #waiting, .logogrow, .career .save-picture,
  .career #career-print, .career .trackpick { display: none !important; }
  .career .pic, .career .month { break-inside: avoid; }
  .career a { color: #000; text-decoration: none; }
  .career .figure { border: none; padding: 0; }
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
    return (f'<div class="month" id="m-{year:04d}-{month:02d}">'
            f'<h4>{_MONTHS[month - 1]} {year}</h4>'
            f'<table><tr>{head}</tr>{"".join(body)}</table></div>')


def _calendar_html(calendar_data: Mapping[str, Any], chosen_year: int,
                   track_query: str = "") -> str:
    """The driven months of the chosen year and a compact strip of all twelve.

    Twelve full months were mostly empty when the driver had driven in two; the strip keeps the
    shape of the year (which months hold a drive, and how many days) and only the months with a
    drive are drawn as grids below it. Each driven day keeps its own tooltip.
    """
    all_days = calendar_data.get("all_days")
    if not isinstance(all_days, Mapping):
        all_days = calendar_data.get("days") or {}
    day_rows = {day: slot for day, slot in all_days.items() if int(str(day)[:4]) == int(chosen_year)}
    top_km = max((float(slot.get("km") or 0.0) for slot in day_rows.values()), default=0.0)
    months_with_days: dict[int, list[str]] = {}
    for day in sorted(day_rows):
        months_with_days.setdefault(int(day[5:7]), []).append(day)
    strip = []
    for month in range(1, 13):
        keys = months_with_days.get(month)
        name = _MONTHS[month - 1][:3]
        if keys:
            days_in = len(keys)
            title = (f"{_MONTHS[month - 1]} {chosen_year}: {days_in} "
                     f"day{'s' if days_in != 1 else ''} driven")
            strip.append(
                f'<a class="ym" href="#m-{chosen_year:04d}-{month:02d}" '
                f'title="{_esc(title)}">{name}<b>{days_in}</b></a>')
        else:
            strip.append(f'<span class="ym" title="{name} {chosen_year}: no drive">{name}</span>')
    parts = [f'<div class="yearstrip" role="list" aria-label="months of {chosen_year}">'
             + "".join(strip) + "</div>"]
    if not months_with_days:
        parts.append(f'<p class="muted">No drive in {chosen_year}.</p>')
        return "".join(parts)
    parts.append('<div class="months">'
                 + "".join(_month_html(int(chosen_year), month, day_rows, top_km)
                           for month in sorted(months_with_days))
                 + "</div>")
    return "".join(parts)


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
    return f'<div class="tablewrap"><table class="top">{head}{"".join(out)}</table></div>'


def _picture_link(picture: str, track_key: str) -> str:
    return f"/career/picture.svg?picture={quote(picture, safe='')}&track={quote(track_key, safe='')}"


def _save_link(picture: str, track_key: str, label: str = "Save picture") -> str:
    base = _picture_link(picture, track_key)
    return (f'<a class="save-picture" data-href="{_esc(base)}" '
            f'href="{_esc(base)}&amp;theme=white" download>{_esc(label)}</a>')


def _collection_section(key: str, entry: Mapping[str, Any]) -> str:
    track = f"{entry.get('track') or 'unknown track'} {entry.get('layout') or ''}".strip()
    laps = int(entry.get("laps") or 0)
    noun = "counted lap" if laps == 1 else "counted laps"
    best = entry.get("best") or {}
    caption = (f"Your {laps} {noun} of {_esc(track)}, in the order you drove them. "
               f"<strong>The stronger the line, the quicker the lap; the accent line is your "
               f"best ({_esc(_clock(best.get('time_s')))} on {_esc(_day_month(best.get('date_utc')))})."
               f"</strong> Click a lap to open it.")
    no_outline = int(entry.get("no_outline") or 0)
    if no_outline:
        caption += (f" {no_outline} of them {'has' if no_outline == 1 else 'have'} no position "
                    f"stored (a SimHub recording of AMS2 has none, and a drive with no native recording "
                    f"has only that one); their place is kept and left empty.")
    if entry.get("dense"):
        caption += (f" The grid is drawn small so all {laps} laps fit; each one is still a "
                    f"drawing of that lap and a link to it.")
    return (
        f'<section class="pic collection-pic" id="collection">'
        f'<div class="pic-head"><h3>The collection</h3>'
        f'{_save_link("collection", key)}</div>'
        f'<p class="pic-sub">{caption}</p>'
        f'{_collection_inner(entry)}</section>')


def _mountain_section(key: str, entry: Mapping[str, Any]) -> str:
    track = f"{entry.get('track') or 'unknown track'} {entry.get('layout') or ''}".strip()
    mountain = entry.get("mountain") or {}
    best = entry.get("best") or {}
    head = (f'<div class="pic-head"><h3>The mountain</h3>'
            f'{_save_link("mountain", key)}</div>')
    if mountain.get("missing"):
        sentence = (
            f"Your best lap of {track} is {_clock(best.get('time_s'))} on "
            f"{_full_date(best.get('date_utc'))}, and it has no height to draw: "
            f"{mountain['missing']}. A SimHub recording of AMS2 has no height; the native "
            f"recording of a drive does.")
        return f'<section class="pic mountain" id="mountain">{head}<p class="pic-sub">{_esc(sentence)}</p></section>'
    span = float(mountain.get("length_m") or 0.0)
    low = float(mountain.get("h_min") or 0.0)
    high = float(mountain.get("h_max") or 0.0)
    v_min = float(mountain.get("v_min") or 0.0)
    v_max = float(mountain.get("v_max") or 0.0)
    names = mountain.get("names") or []
    caption = (
        f"Your best lap of {_esc(track)}, {_esc(_clock(best.get('time_s')))} on "
        f"{_esc(_full_date(best.get('date_utc')))}, as a landscape: the "
        f"height of the road over {_esc(_distance_axis(span))}, {high - low:.0f} m from the lowest "
        f"point to the highest, shaded by the speed recorded there ({v_min:.0f}–{v_max:.0f} km/h: "
        f"stronger is faster, faint is slower). One column is one recorded sample, "
        f"{int(mountain.get('samples') or 0)} along the lap.")
    if names:
        caption += " Corner names: " + ", ".join(_esc(item["name"]) for item in names) + "."
    else:
        caption += (" No corner-name table is anchored for this layout, so the corners are not "
                    "named.")
    return (
        f'<section class="pic mountain" id="mountain">{head}'
        f'<p class="pic-sub">{caption}</p>'
        f'<div class="figure"><svg class="mountain-svg" viewBox="0 0 1000 350" role="img" '
        f'aria-label="The height of your best lap along the lap, shaded by speed">'
        f'{_mountain_inner(mountain)}</svg></div></section>')


def _staircase_section(key: str, entry: Mapping[str, Any]) -> str:
    track = f"{entry.get('track') or 'unknown track'} {entry.get('layout') or ''}".strip()
    laps = int(entry.get("laps") or 0)
    records = entry.get("staircase") or []
    head = (f'<div class="pic-head"><h3>The staircase</h3>'
            f'{_save_link("staircase", key)}</div>')
    noun = "counted lap" if laps == 1 else "counted laps"
    if len(records) <= 1:
        caption = (f"Your first record on {_esc(track)}: {_esc(_clock(records[0]['time_s']))} on "
                   f"{_esc(_day_month(records[0].get('date_utc')))}. Every counted lap that is "
                   f"quicker than all {laps} {noun} before it takes the next step down.")
    else:
        caption = (f"Every time you beat your own best over your {laps} {noun} of {_esc(track)}: "
                   f"each step down is a new record, with the date of the drive and how much "
                   f"quicker. Rest on a step for its exact time and gain.")
    if not records:
        return f'<section class="pic staircase" id="staircase">{head}<p class="pic-sub">{_esc(caption)}</p></section>'
    rows = []
    for record in records:
        gain = record.get("gain_s")
        detail = _day_month(record.get("date_utc")) + (
            " · first record" if gain is None else f" · {float(gain):.3f} s quicker")
        rows.append(f'<li><a href="{_esc(record.get("href"))}">'
                    f'{_esc(_clock(record["time_s"]))}</a> '
                    f'<span class="muted">{_esc(detail)}</span></li>')
    return (
        f'<section class="pic staircase" id="staircase">{head}'
        f'<p class="pic-sub">{caption}</p>'
        f'<div class="figure"><svg class="staircase-svg" viewBox="0 0 1000 360" role="img" '
        f'aria-label="Each lap that beat your record, as a step down">'
        f'{_staircase_inner(entry)}</svg></div>'
        f'<ol class="records">{"".join(rows)}</ol></section>')


def preparing_body() -> str:
    """The page while the snapshot is being built: a sentence, a link, no guessed numbers."""
    return (
        "<div class='career'>" + _CSS +
        "<h2>Career</h2>"
        "<p class='prep' id='career-prep' role='status'>Preparing the Career page — Sim Coach is "
        "reading your laps once in the background and the page will appear here in a moment. The "
        "numbers and pictures are kept beside your drives, so this happens once per drive and not "
        "on every visit.</p>"
        "<p class='muted' id='career-prep-more'><a href='/career'>Check again</a></p>"
        "<p class='muted'><a href='/'>← this run</a> · <a href='/history'>History</a> · "
        "<a href='/backup'>Back up and restore</a></p>"
        "</div>")


def _plain_body(sentence: str) -> str:
    return ("<div class='career'>" + _CSS + "<h2>Career</h2>"
            f"<p class='prep' id='career-prep' role='status'>{_esc(sentence)}</p>"
            "<p class='muted'><a href='/career'>Check again</a></p>"
            "<p class='muted'><a href='/'>← this run</a> · <a href='/history'>History</a> · "
            "<a href='/backup'>Back up and restore</a></p></div>")


def waiting_body() -> str:
    """While a drive is being recorded and no snapshot is kept yet."""
    return _plain_body("The Career page is prepared when you have finished driving: nothing is "
                       "worked out while a drive is being recorded. It opens here by itself then.")


def waiting_script() -> str:
    """Looks again now and then; the answer comes when the drive has ended."""
    return "window.setTimeout(function () { window.location.reload(); }, 30000);"


def not_started_body() -> str:
    return _plain_body("The Career page could not be prepared: Windows did not start the process "
                       "that does it. Nothing was changed; check again in a moment.")


def while_recording_note(snapshot: Mapping[str, Any]) -> str:
    """The sentence over the last snapshot while a drive is being recorded."""
    try:
        made = dt.datetime.fromtimestamp(float(snapshot.get("built_at") or 0.0))
        when = f" from {made.day} {_MONTHS[made.month - 1][:3]} {made:%H:%M}"
    except (TypeError, ValueError, OverflowError, OSError):
        when = ""
    return (f"A drive is being recorded. These are the numbers{when}; newer drives are added when "
            f"it has ended.")


def preparing_script(key: str = "") -> str:
    """Asked while the page waits: reload when the snapshot is ready, say so when it failed."""
    return """
(function () {
  var note = document.getElementById('career-prep');
  var idle = 0, tries = 0;
  try { tries = Number(sessionStorage.getItem('simcoach.career.tries')) || 0; } catch (error) {}
  function remember(count) {
    try { sessionStorage.setItem('simcoach.career.tries', String(count)); } catch (error) { tries = 99; }
  }
  function ask() {
    fetch('/api/career/status?key=__KEY__', {cache: 'no-store'}).then(function (response) {
      return response.json();
    }).then(function (data) {
      if (data && data.state === 'ready') { remember(0); window.location.reload(); return; }
      if (data && data.state === 'failed') {
        remember(0);
        if (note) {
          note.textContent = 'The Career page could not be built: ' + (data.why || 'unknown error')
            + '. Nothing was changed; open this page again to try once more.';
        }
        return;
      }
      // nobody is building it: the worker is still starting, or it was stopped. After ten seconds
      // of that the page opens itself again, which asks for a new one
      idle = data && data.state === 'idle' ? idle + 1 : 0;
      if (idle > 11) {
        // three times at most: a process that cannot run must not be started for ever
        if (tries < 2) { remember(tries + 1); window.location.reload(); return; }
        remember(0);
        if (note) {
          note.textContent = 'The Career page could not be prepared: the process that does it stopped '
            + 'without a word, three times. Nothing was changed. A full disk is the usual reason; '
            + 'open this page again to try once more.';
        }
        return;
      }
      window.setTimeout(ask, 900);
    }).catch(function () {
      window.setTimeout(ask, 2500);
    });
  }
  window.setTimeout(ask, 600);
})();
""".replace("__KEY__", "".join(char for char in str(key) if char.isalnum()))


def page_script() -> str:
    """The Career page's own two controls: Save picture (in the colour mode on screen) and Print."""
    return """
(function () {
  var saves = document.querySelectorAll('a.save-picture');
  for (var i = 0; i < saves.length; i += 1) {
    saves[i].addEventListener('click', function (event) {
      var link = event.currentTarget;
      var base = link.getAttribute('data-href') || '';
      if (!base) return;
      var mode = 'white';
      try {
        var cls = document.documentElement.className || '';
        if (cls.indexOf('theme-dark') >= 0) { mode = 'dark'; }
        else if (cls.indexOf('theme-grey') >= 0) { mode = 'grey'; }
      } catch (error) { mode = 'white'; }
      link.setAttribute('href', base + (base.indexOf('?') >= 0 ? '&' : '?') + 'theme=' + mode);
    });
  }
  var printButton = document.getElementById('career-print');
  if (printButton) {
    printButton.addEventListener('click', function () { window.print(); });
  }
})();
"""


def career_body(sessions_dir: str | Path | None = None, year: int | None = None,
                track: str | None = None, snapshot: Mapping[str, Any] | None = None,
                note: str = "") -> str:
    """The Career page's body: totals, the three pictures, the calendar, top tracks and cars."""
    if snapshot is None:
        snapshot = load_snapshot(sessions_dir)
    if snapshot is None:
        return preparing_body()
    summary = snapshot["summary"]
    totals = summary["totals"]
    calendar_data = summary["calendar"]
    chosen_year = int(year) if year is not None else int(calendar_data["year"])
    driver_key = str(snapshot.get("driver") or "")
    by = f" by {_esc(driver_key)}" if driver_key else ""
    parts = ["<div class='career'>", _CSS,
             "<div class='pic-head'><h2>Career</h2>"
             '<button type="button" id="career-print" class="screen-only" '
             'title="print this page on paper">Print</button></div>',
             f"<p class='muted lede'>Every drive{by} on this PC, counted from what Sim Coach has "
             "stored for it. Counted laps are whole, valid timed laps; out-laps, in-laps, link "
             "roads and invalid laps are left out. A drive recorded through two windows counts "
             "once.</p>"]
    if note:
        parts.append(f"<p class='muted redo' role='status'>{_esc(note)}</p>")
    if not summary["drives"]:
        empty = (f"No drives on disk yet for {_esc(driver_key)}. Once a session is recorded its "
                 "distance, time, laps and days appear here." if driver_key else
                 "No drives on disk yet. Once a session is recorded its "
                 "distance, time, laps and days appear here.")
        parts.append(f"<p class='empty'>{empty}</p>")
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
    for key_name, value, label in stats:
        parts.append(f"<div class='stat' data-stat='{key_name}'><b>{_esc(value)}</b>"
                     f"<span>{_esc(label)}</span></div>")
    parts.append("</div>")

    if summary["updating"]:
        parts.append(f"<p class='muted redo' role='status'>{int(summary['updating'])} drive"
                     f"{'s have' if int(summary['updating']) != 1 else ' has'} no current stored "
                     f"answer yet, so their laps are not counted here; they appear when the "
                     f"background pass has read them.</p>")

    entries = _track_entries(snapshot)
    chosen_key: str | None = None
    chosen_entry: Mapping[str, Any] | None = None
    if entries:
        if track:
            for key, entry in entries:
                if key == track:
                    chosen_key, chosen_entry = key, entry
                    break
        if chosen_entry is None:
            chosen_key, chosen_entry = entries[0]
            if track:
                parts.append("<p class='muted note'>No counted laps of that track are in your drives; "
                             "showing the track with the most counted laps.</p>")

    if entries and chosen_entry is not None and chosen_key is not None:
        if len(entries) > 1:
            links = " ".join(
                f'<a href="/career?track={quote(key, safe="")}"'
                + (" class='on'" if key == chosen_key else "")
                + f'>{_esc(key)} <span class="muted">({int(entry.get("laps") or 0)})</span></a>'
                for key, entry in entries)
            parts.append(f"<nav class='trackpick' aria-label='track'>The collection, the mountain "
                         f"and the staircase are for one track: {links}</nav>")
        parts.append(_collection_section(chosen_key, chosen_entry))
        parts.append(_mountain_section(chosen_key, chosen_entry))
        parts.append(_staircase_section(chosen_key, chosen_entry))

    # ---- calendar: the driven months of the chosen year, and a compact strip of the whole year
    years = calendar_data["years"]
    year_links = " ".join(
        f"<a href='/career?year={int(item)}"
        + (f"&track={quote(chosen_key, safe='')}" if chosen_key else "")
        + "'"
        + (" class='on'" if int(item) == chosen_year else "") + f">{int(item)}</a>"
        for item in years)
    parts.append("<h3 class='sec'>Days driven</h3>")
    parts.append(f"<p class='years'>Year: {year_links} <span class='muted'>· "
                 f"{int(totals['days'])} day{'' if int(totals['days']) == 1 else 's'} driven in all</span></p>")
    all_days = calendar_data.get("all_days")
    if all_days is None:
        all_days = calendar_data.get("days") or {}
    if all_days:
        parts.append(_calendar_html(calendar_data, chosen_year))
    else:
        parts.append("<p class='muted'>No drive on disk states a date, so there is no calendar "
                     "to draw.</p>")

    # ---- top five tracks and cars by distance, each with its best lap
    parts.append("<h3 class='sec'>Top tracks</h3>")
    parts.append(_top_table(summary["tracks"][:5], "track", "track", "layout", "layout",
                            "No track has a counted lap yet."))
    parts.append("<h3 class='sec'>Top cars</h3>")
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
        if driver_key:
            parts.append(f"<p class='muted note'>Left out: {count} drive"
                         f"{'s' if count != 1 else ''} from other profiles.</p>")
        else:
            parts.append(f"<p class='muted note'>Left out: {count} drive"
                         f"{'s' if count != 1 else ''} with another driver's name on "
                         + ("them" if count != 1 else "it") + ".</p>")
    if summary["notes"]:
        # one line a drive, and nearly every drive has two windows on a PC with SimHub: folded
        parts.append(f"<details><summary class='muted'>one drive, two windows "
                     f"({len(summary['notes'])})</summary><ul class='note'>")
        for note in summary["notes"]:
            parts.append(f"<li>{_esc(note)}</li>")
        parts.append("</ul></details>")
    parts.append("<p class='muted'><a href='/'>← this run</a> · <a href='/history'>History</a> · "
                 "<a href='/backup'>Back up and restore</a></p>")
    parts.append("</div>")
    return "".join(parts)
