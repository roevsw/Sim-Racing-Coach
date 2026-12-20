"""The local leaderboard and the badges: this PC's counted laps, by driver, and what they prove.

Not a table someone hosts: every number is worked out from the drives already on this PC (imported
drives included), with the same rules the other pages already use, and nothing here reaches the
network.

**The leaderboard** — one row per driver for each car, track and layout. A row's best lap is
`laps.pb.personal_bests(folders, driver=None)`'s answer: `laps.pb.qualifying` keeps only whole,
valid, timed, possible laps, `one_copy` folds a drive recorded through two windows (native and
SimHub) into one drive with the native copy kept, and the driver key (`core.driver.key`) is part
of the group, so two drivers are never compared in one pool and a named driver's quicker lap never
becomes the owner's best lap or PB. The gap column compares the rows of one table only and says so.
A `driver.json` that cannot be read is not the owner: those drives are named in a sentence and
never ranked.

**The badges** — facts from the owner's counted laps (drives with no driver name; a named driver's
drive is not counted here). Each badge states how it is measured:

* *First counted lap* — at least one qualifying lap; the earliest by drive date, then folder name,
  then lap number.
* *10 / 100 / 1,000 counted laps* — the number of qualifying laps across the owner's drives, one
  drive counted once (its primary recording: the native window when the drive has one).
* *First clean lap on a track* — for each track and layout, the earliest qualifying lap.
* *PB beaten 1 / 5 / 25 times* — each qualifying lap strictly quicker than every earlier qualifying
  lap in the same car, track, layout and condition key (`laps.pb.condition_key`); the first
  counted lap sets the PB and is not a beating.
* *Streak 3 / 7 / 30 days* — the longest run of consecutive calendar days (this PC's own
  calendar, the day the drive began) with at least one qualifying lap; two drives on one day count once.

**Where the numbers are kept** — the page request reads no lap file and does not walk the stored
answers: the snapshot is one JSON file under the state root, `.cache/leaderboard/pool.json`
(`core.state.cache_directory`), built in a process of its own (`core.leaderboard_worker`) with
`core.career`'s pool key, so a drive added, changed, deleted or named makes the old snapshot stale.
While a drive is being recorded nothing is built; the page shows the last snapshot and says when
it was made. When the snapshot is not this pool's the page says it is preparing and asks the
worker once. The settings (the two off switches) live beside the drives in the state root,
`leaderboard.json`, like `target-times.json`; a file that cannot be read is never written over.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Mapping, Sequence

from core import driver as core_driver
from core import state

__all__ = [
    "SETTINGS_FILE",
    "SETTINGS_VERSION",
    "DEFAULT_SETTINGS",
    "CACHE_VERSION",
    "CACHE_DIRECTORY",
    "SNAPSHOT_FILE",
    "BUILD_FILE",
    "LAP_LEVELS",
    "PB_LEVELS",
    "STREAK_LEVELS",
    "as_flag",
    "clean_settings",
    "settings_path",
    "read_with_problem",
    "read_settings",
    "write_settings",
    "save_settings",
    "board_summary",
    "build_snapshot",
    "load_snapshot",
    "last_snapshot",
    "refresh",
    "status",
    "start_build",
    "pool_key",
    "recording_now",
    "while_recording_note",
    "page_body",
    "preparing_script",
    "waiting_script",
]

#: The file the two switches live in, inside the app's state root, beside `target-times.json`.
SETTINGS_FILE = "leaderboard.json"

#: Bumped when the settings file's shape changes; another version is reported, not guessed at.
SETTINGS_VERSION = 1

#: Both features start on and can be switched off; a missing file means these.
DEFAULT_SETTINGS: dict[str, Any] = {"v": SETTINGS_VERSION, "leaderboard": True, "badges": True}

#: The sentence a page shows when the settings file exists but cannot be used.
UNREADABLE = ("the leaderboard settings could not be read, so the leaderboard and badges are "
              "shown as switched on")

#: Bumped when the snapshot's shape or the way it is worked out changes.
CACHE_VERSION = 2
CACHE_DIRECTORY = "leaderboard"
SNAPSHOT_FILE = "pool.json"
BUILD_FILE = "build.json"

#: How long a failed build is reported before the next visit asks the worker again.
RETRY_S = 10.0

#: What `refresh` answers when a drive is being recorded.
RECORDING = "a drive is being recorded"

#: The badge levels: counted laps, PB beatings and consecutive days.
LAP_LEVELS = (10, 100, 1000)
PB_LEVELS = (1, 5, 25)
STREAK_LEVELS = (3, 7, 30)

_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December")


# --------------------------------------------------------------------------------- the two switches
def as_flag(value: Any, default: bool = True) -> bool:
    """A checkbox, a query string or a JSON value as a flag. Absent takes `default`."""
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def clean_settings(payload: Any) -> dict[str, Any]:
    """The settings a stored file may state: the two switches, nothing guessed."""
    if not isinstance(payload, Mapping):
        payload = {}
    return {"v": SETTINGS_VERSION,
            "leaderboard": as_flag(payload.get("leaderboard"), True),
            "badges": as_flag(payload.get("badges"), True)}


def settings_path(path: str | Path | None = None) -> Path:
    """Where the switches live: `<the app's own state root>/leaderboard.json`."""
    if path is not None:
        return Path(path)
    return Path(state.state_root()) / SETTINGS_FILE


def read_with_problem(path: str | Path | None = None) -> tuple[dict[str, Any], str]:
    """`(settings, problem)`: the switches and one sentence when the file could not be used.

    A missing file is the defaults and no problem. A file that exists and cannot be parsed, holds
    something else than a JSON object or is another version is reported in `problem`; the page
    prints it and shows both features on, never silently off.
    """
    from core.session import read_json

    target = settings_path(path)
    try:
        payload = read_json(target)
    except FileNotFoundError:
        return dict(DEFAULT_SETTINGS), ""
    except OSError as exc:
        return dict(DEFAULT_SETTINGS), f"{UNREADABLE} ({type(exc).__name__}: {exc})"
    except (ValueError, RecursionError) as exc:
        return dict(DEFAULT_SETTINGS), f"{UNREADABLE} ({type(exc).__name__}: {exc})"
    if not isinstance(payload, Mapping):
        return dict(DEFAULT_SETTINGS), f"{UNREADABLE}: it does not hold a table of values"
    version = payload.get("v", SETTINGS_VERSION)
    if version != SETTINGS_VERSION:
        return dict(DEFAULT_SETTINGS), (
            f"{UNREADABLE}: the file is version {version!r} and this build reads version "
            f"{SETTINGS_VERSION}")
    return clean_settings(payload), ""


def read_settings(path: str | Path | None = None) -> dict[str, Any]:
    """The switches, or the defaults when there is no file or it cannot be read."""
    return read_with_problem(path)[0]


def write_settings(settings: Mapping[str, Any], path: str | Path | None = None) -> dict[str, Any]:
    """Save the switches atomically and answer what was saved. Raises `OSError` on a failed write."""
    clean = clean_settings(settings)
    target = settings_path(path)
    from core.session import write_json_atomic

    try:
        write_json_atomic(target, clean)
    except OSError:
        for left in target.parent.glob(f"{target.name}.*.tmp"):     # no half file stays behind
            try:
                left.unlink()
            except OSError:
                pass
        raise
    return clean


def save_settings(leaderboard: Any = None, badges: Any = None, *,
                  path: str | Path | None = None) -> dict[str, Any]:
    """Change one or both switches, refused when the file on disk cannot be read in full.

    A change is written as the whole file. With a file that could not be read, saving one switch
    would silently reset the other (and anything a later build adds), so nothing is changed and the
    driver is told. A switch left out (None) keeps its current value.
    """
    current, problem = read_with_problem(path)
    if problem:
        where = settings_path(path)
        raise ValueError(f"{problem}; nothing was changed. Close any program that has "
                         f"{where.name} open and try again; if that does not help, the file is "
                         f"damaged: rename or delete it in the app's folder")
    clean = {"v": SETTINGS_VERSION,
             "leaderboard": as_flag(leaderboard, bool(current["leaderboard"])),
             "badges": as_flag(badges, bool(current["badges"]))}
    return write_settings(clean, path=path)


# -------------------------------------------------------------------------------------- the numbers
def _sessions(sessions_dir: str | Path | None) -> Path:
    """The sessions folder: the one named, or `core.session.sessions_dir()`'s own."""
    if sessions_dir is not None:
        return Path(sessions_dir)
    from core.session import sessions_dir as default_sessions

    return Path(default_sessions())


def _moment(date_utc: Any) -> float | None:
    """`date_utc` as seconds since the epoch (UTC), or None when it cannot be read."""
    text = str(date_utc or "").strip()
    if not text:
        return None
    try:
        moment = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    return moment.timestamp()


def _day(date_utc: Any) -> str | None:
    """The day a drive was driven on by this PC's own calendar: `2026-12-12`, or None when unreadable."""
    text = str(date_utc or "").strip()
    if not text:
        return None
    try:
        moment = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is not None:
        try:
            moment = moment.astimezone()
        except (OverflowError, OSError):
            return None
    return moment.date().isoformat()


def _conditions_text(condition_key: str) -> str:
    """What a table prints for a lap's conditions: the key, or `conditions unknown`."""
    from laps.pb import conditions_known

    return condition_key if conditions_known(condition_key) else "conditions unknown"


def _lap_ref(lap: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """One counted lap as the small dict a badge prints and links, or None."""
    if lap is None:
        return None
    return {
        "session_id": lap["session_id"], "lap": int(lap["lap"]),
        "time_s": float(lap["time_s"]), "clock": lap["clock"],
        "date_utc": lap["date_utc"], "date": lap["date"],
        "car": lap["car"], "track": lap["track"], "layout": lap["layout"],
        "condition_key": lap["condition_key"], "href": lap["href"],
    }


def board_summary(sessions_dir: str | Path | None = None) -> dict[str, Any]:
    """Every number the local leaderboard prints, from the stored answers of the drives on disk.

    One row per driver for each car, track and layout (`laps.pb.personal_bests(folders,
    driver=None)`): the owner's drives (no name file) and each named driver's drives are their own
    rows, folded one drive once (`laps.pb.one_copy`) and filtered by `laps.pb.qualifying`. The
    counted-lap and drive counts beside a row are counted the way the Career page counts: the
    drive's primary recording (`core.career._primary_copy`), one folded drive once. Nothing here
    writes a file or opens a lap file.
    """
    from core.session import list_session_folders, sessions_dir as default_sessions
    from laps import history as history_mod
    from laps import pb as pb_mod

    base = _sessions(sessions_dir if sessions_dir is not None else default_sessions())
    folders = list_session_folders(base)
    corpus = pb_mod._corpus(folders)
    drives = history_mod._fold(corpus)
    return _board(corpus, drives, folders, base)


def _board(corpus: Any, drives: Sequence[Any], folders: Sequence[Path],
           base: Path) -> dict[str, Any]:
    """`board_summary`'s body on a corpus and its folded drives already in hand."""
    from core.career import _primary_copy
    from core.session import lap_length_m, read_json
    from laps import history as history_mod
    from laps import pb as pb_mod

    counts: dict[tuple[tuple[str, str, str], str], dict[str, int]] = {}
    for drive in drives:
        if not all(drive.identity):
            continue
        _folder, answer = _primary_copy(drive.copies)
        counted = len(pb_mod.qualifying(answer))
        slot = counts.setdefault((drive.identity, drive.driver),
                                 {"laps": 0, "drives": 0, "drives_with_laps": 0})
        slot["drives"] += 1
        slot["laps"] += counted
        if counted:
            slot["drives_with_laps"] += 1

    groups: dict[tuple[str, str, str], dict[str, Any]] = {}
    unreadable: list[dict[str, str]] = []
    for drive in drives:
        if core_driver.unreadable(drive.driver):
            folder, answer = _primary_copy(drive.copies)
            unreadable.append({"session_id": str(answer.get("session_id") or folder.name),
                               "label": core_driver.label(drive.driver)})
    named_drivers: set[str] = set()
    for best in pb_mod.personal_bests(folders, driver=None):
        answer = corpus.answer(best.folder) or {}
        car, track, layout = pb_mod.identity(answer)
        if not all((car, track, layout)):
            continue
        driver_key = str(best.driver or "")
        if core_driver.unreadable(driver_key):
            continue
        if driver_key:
            named_drivers.add(driver_key)
        group = groups.setdefault((car, track, layout),
                                  {"car": car, "track": track, "layout": layout, "rows": []})
        slot = counts.get(((car, track, layout), driver_key), {})
        condition_key = best.condition_key
        group["rows"].append({
            "driver": driver_key,
            "label": "You" if not driver_key else driver_key,
            "time_s": round(float(best.time_s), 6),
            "clock": pb_mod._clock(best.time_s),
            "date_utc": str(best.date_utc or ""),
            "date": pb_mod._short_date(best.date_utc),
            "lap": int(best.lap),
            "session_id": best.session_id,
            "href": history_mod.session_link(best.session_id, best.lap),
            "condition_key": condition_key,
            "conditions": _conditions_text(condition_key),
            "source": str(best.source or ""),
            "counted_laps": int(slot.get("laps") or 0),
            "drives": int(slot.get("drives") or 0),
        })

    # the lap's own length (`core.session.lap_length_m`), for the line over each table
    lengths: dict[tuple[str, str, str], float] = {}
    for drive in drives:
        if not all(drive.identity) or drive.identity in lengths:
            continue
        folder, answer = _primary_copy(drive.copies)
        length = float(lap_length_m(answer) or 0.0)
        if length <= 0:
            try:
                length = float(lap_length_m(read_json(folder / "session.json")) or 0.0)
            except (OSError, ValueError, TypeError):
                length = 0.0
        if length > 0:
            lengths[drive.identity] = length

    out_groups: list[dict[str, Any]] = []
    for key in sorted(groups, key=lambda item: (item[1].casefold(), item[2].casefold(),
                                                item[0].casefold(), item[1], item[2], item[0])):
        group = groups[key]
        group["lap_length_m"] = lengths.get(key)
        rows = sorted(group["rows"], key=lambda row: (row["time_s"], row["label"].casefold(),
                                                      row["driver"], row["session_id"]))
        leader = rows[0]["time_s"] if rows else None
        for index, row in enumerate(rows):
            if leader is None:
                row["gap_s"] = None
                row["gap_text"] = "—"
            else:
                gap = round(row["time_s"] - leader, 3)
                row["gap_s"] = gap
                row["gap_text"] = "=" if index == 0 or gap < 0.0005 else f"+{gap:.3f}"
        group["rows"] = rows
        group["counted_laps"] = sum(int(row["counted_laps"]) for row in rows)
        group["drives"] = sum(int(row["drives"]) for row in rows)
        out_groups.append(group)

    counted_folders = {str(folder.name) for drive in drives
                       for folder, _answer in drive.copies}
    skipped: list[str] = []
    for folder in folders:
        if folder.name in counted_folders:
            continue
        answer = corpus.answer(folder)
        if not answer or not all(pb_mod.identity(answer)):
            skipped.append(folder.name)
    updating = sum(1 for drive in drives
                   if any((corpus.answer(folder) or {}).get("updating")
                          for folder, _answer in drive.copies))

    return {
        "groups": out_groups,
        "skipped": sorted(skipped),
        "updating": updating,
        "unreadable": unreadable,
        "named_drivers": len(named_drivers),
        "owner_rows": sum(1 for group in out_groups for row in group["rows"]
                          if not row["driver"]),
        "sessions_dir": str(base),
    }


def _badges(corpus: Any, drives: Sequence[Any]) -> dict[str, Any]:
    """The badges: every milestone measured from the owner's counted laps, never a guess."""
    from core.career import _primary_copy
    from core.session import lap_length_m, read_json
    from laps import history as history_mod
    from laps import pb as pb_mod

    laps: list[dict[str, Any]] = []
    unknown_length: list[str] = []
    owner_drives = named_drives = unreadable_drives = 0
    for drive in drives:
        if drive.driver:
            if core_driver.unreadable(drive.driver):
                unreadable_drives += 1
            else:
                named_drives += 1
            continue
        if not all(drive.identity):
            continue
        owner_drives += 1
        folder, answer = _primary_copy(drive.copies)
        car, track, layout = drive.identity
        counted = pb_mod.qualifying(answer)
        if not counted:
            continue
        length_m = 0.0
        try:
            length_m = float(lap_length_m(answer) or 0.0)
        except Exception:
            length_m = 0.0
        if length_m <= 0:
            try:
                length_m = float(lap_length_m(read_json(folder / "session.json")) or 0.0)
            except (OSError, ValueError, TypeError):
                length_m = 0.0
        if length_m <= 0:
            unknown_length.append(folder.name)
        session_id = str(answer.get("session_id") or folder.name)
        date_utc = str(answer.get("date_utc") or "")
        for row in counted:
            try:
                number = int(row.get("number") or 0)
                time_s = float(row["time_s"])
            except (KeyError, TypeError, ValueError):
                continue
            conditions = dict(row.get("conditions") or {})
            laps.append({
                "session_id": session_id,
                "lap": number,
                "time_s": time_s,
                "clock": pb_mod._clock(time_s),
                "date_utc": date_utc,
                "date": pb_mod._short_date(date_utc),
                "day": _day(date_utc),
                "car": car, "track": track, "layout": layout,
                "condition_key": pb_mod.condition_key(conditions),
                "href": history_mod.session_link(session_id, number),
                "length_m": length_m if length_m > 0 else None,
                "_moment": _moment(date_utc),
            })

    def chrono(lap: Mapping[str, Any]) -> tuple[Any, ...]:
        moment = lap.get("_moment")
        return (0 if moment is not None else 1, moment if moment is not None else 0.0,
                str(lap["session_id"]), int(lap["lap"]))

    laps.sort(key=chrono)

    total = len(laps)
    first_lap = _lap_ref(laps[0]) if laps else None

    lap_levels = []
    for level in LAP_LEVELS:
        earned = total >= level
        lap_levels.append({"n": int(level), "earned": earned, "progress": min(total, level),
                           "reached": _lap_ref(laps[level - 1]) if earned else None})

    seen_tracks: set[tuple[str, str]] = set()
    first_clean: list[dict[str, Any]] = []
    for lap in laps:
        key = (lap["track"], lap["layout"])
        if key in seen_tracks:
            continue
        seen_tracks.add(key)
        first_clean.append(_lap_ref(lap) or {})
    first_clean.sort(key=lambda item: (item["track"].casefold(), item["layout"].casefold(),
                                       item["track"], item["layout"]))

    by_key: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    beatings: list[dict[str, Any]] = []
    for lap in laps:
        key = (lap["car"], lap["track"], lap["layout"], lap["condition_key"])
        slot = by_key.get(key)
        if slot is None:
            by_key[key] = {"best": lap, "beaten": 0, "laps": 1}
            continue
        slot["laps"] += 1
        if lap["time_s"] < float(slot["best"]["time_s"]):
            slot["beaten"] += 1
            beatings.append(lap)
            slot["best"] = lap
    beaten_total = len(beatings)
    pb_levels = []
    for level in PB_LEVELS:
        earned = beaten_total >= level
        pb_levels.append({"n": int(level), "earned": earned, "progress": min(beaten_total, level),
                          "reached": _lap_ref(beatings[level - 1]) if earned else None})
    pb_keys = []
    for key, slot in by_key.items():
        best = _lap_ref(slot["best"]) or {}
        pb_keys.append({"car": key[0], "track": key[1], "layout": key[2],
                        "condition_key": key[3], "conditions": _conditions_text(key[3]),
                        "beaten": int(slot["beaten"]), "laps": int(slot["laps"]),
                        "best_s": float(best.get("time_s") or 0.0),
                        "best_clock": str(best.get("clock") or "—"),
                        "best_href": str(best.get("href") or ""),
                        "best_date": str(best.get("date") or "")})
    pb_keys.sort(key=lambda item: (-item["beaten"], item["track"].casefold(),
                                   item["layout"].casefold(), item["car"].casefold(),
                                   item["condition_key"]))

    days = sorted({lap["day"] for lap in laps if lap["day"]})
    longest = run = 0
    best_start = best_end = cur_start = None
    previous: dt.date | None = None
    for day in days:
        try:
            date = dt.date.fromisoformat(day)
        except ValueError:
            continue
        if previous is not None and (date - previous).days == 1:
            run += 1
        else:
            run = 1
            cur_start = day
        if run > longest:
            longest, best_start, best_end = run, cur_start, day
        previous = date
    streak_levels = [{"n": int(level), "earned": longest >= level,
                      "progress": min(longest, level)} for level in STREAK_LEVELS]

    distance_m = sum(float(lap.get("length_m") or 0.0) for lap in laps
                     if lap.get("length_m"))
    return {
        "owner_drives": owner_drives,
        "counted_laps": total,
        "distance_km": round(distance_m / 1000.0, 3),
        "unknown_length": sorted(set(unknown_length)),
        "named_drives_left_out": named_drives,
        "unreadable_drives_left_out": unreadable_drives,
        "days_driven": len(days),
        "first_lap": first_lap,
        "lap_levels": lap_levels,
        "first_clean_per_track": first_clean,
        "pb_beaten": {"count": beaten_total, "levels": pb_levels, "by_key": pb_keys},
        "streak": {"longest": longest, "from": best_start, "to": best_end,
                   "levels": streak_levels},
    }


def build_snapshot(sessions_dir: str | Path | None = None, *,
                   key: str | None = None) -> dict[str, Any]:
    """The whole snapshot for the pool: `board_summary` and the badges, with its identity.

    Runs in the worker process; wrapped in `one_walk`/`stored_only` like the Career snapshot so a
    page's ask never builds an answer the background sweep is about to write.
    """
    started = time.perf_counter()
    base = _sessions(sessions_dir)
    from core.career import pool_key as career_pool_key
    from core.session import one_walk, stored_only
    from laps import pb as pb_mod

    from core.session import list_session_folders
    from laps import history as history_mod

    with one_walk(), stored_only("the leaderboard page"):
        current = key if key is not None else career_pool_key(base, driver="")
        folders = list_session_folders(base)
        corpus = pb_mod._corpus(folders)
        drives = history_mod._fold(corpus)
        board = _board(corpus, drives, folders, base)
        badges = _badges(corpus, drives)
    return {
        "v": CACHE_VERSION,
        "key": current,
        "pool": _pool_name(base),
        "rules": _rules(),
        "built_s": round(time.perf_counter() - started, 3),
        "built_at": round(time.time(), 3),
        "leaderboard": board,
        "badges": badges,
    }


def _pool_name(base: Path) -> str:
    try:
        return str(base.resolve())
    except OSError:
        return str(base)


def _rules() -> str:
    """The versions of the stored answers the snapshot is drawn from."""
    from laps import facts as lap_facts

    return "-".join(str(value) for value in (
        lap_facts.FACTS_VERSION, lap_facts.RULES_VERSION, lap_facts.VERDICT_VERSION,
        lap_facts.DRIVE_VERSION, lap_facts.DRIVE_RULES))


def cache_directory(cache_dir: str | Path | None = None) -> Path:
    """`<state root>/.cache/leaderboard` — the snapshot's folder, or one a caller names."""
    if cache_dir is not None:
        return Path(cache_dir)
    return state.cache_directory(CACHE_DIRECTORY)


def pool_key(sessions_dir: str | Path | None = None) -> str:
    """The pool identity both snapshots share (`core.career.pool_key`): drives and whose they are.

    The same for every profile: the page ranks all drivers on this PC, whoever is active.
    """
    from core.career import pool_key as career_pool_key

    return career_pool_key(_sessions(sessions_dir), driver="")


def recording_now(sessions_dir: str | Path | None = None) -> bool:
    """Is a drive of this pool being recorded? Then nothing is worked out."""
    from core.career import recording_now as career_recording_now

    return career_recording_now(_sessions(sessions_dir))


def _read_json_file(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_json_compact(path: Path, payload: Any) -> None:
    """Write the snapshot atomically without indentation — a cache read back by the page."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f"{path.suffix}.{os.getpid()}-{threading.get_ident()}.tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, separators=(",", ":"), ensure_ascii=False, sort_keys=True)
            handle.flush()
    except OSError:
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


def _write_build(cache_dir: Path, key: str, state_name: str, why: str) -> None:
    payload = {"key": key, "state": state_name, "at": round(time.time(), 3), "why": why}
    try:
        from core.session import write_json_atomic

        cache_dir.mkdir(parents=True, exist_ok=True)
        write_json_atomic(cache_dir / BUILD_FILE, payload, durable=False)
    except Exception:
        pass


def _snapshot_ok(data: Any, base: Path) -> bool:
    """Is `data` a snapshot of this shape, these rules and this sessions folder?"""
    if not isinstance(data, dict) or data.get("v") != CACHE_VERSION:
        return False
    if data.get("pool") != _pool_name(base) or data.get("rules") != _rules():
        return False
    return isinstance(data.get("leaderboard"), dict) and isinstance(data.get("badges"), dict)


def load_snapshot(sessions_dir: str | Path | None = None, *,
                  cache_dir: str | Path | None = None,
                  key: str | None = None) -> dict[str, Any] | None:
    """The kept snapshot when it is this pool's, else `None` (never another pool's answer)."""
    base = _sessions(sessions_dir)
    data = _read_json_file(cache_directory(cache_dir) / SNAPSHOT_FILE)
    if not _snapshot_ok(data, base):
        return None
    current = key if key is not None else pool_key(base)
    if data.get("key") != current:
        return None
    return data


def last_snapshot(sessions_dir: str | Path | None = None, *,
                  cache_dir: str | Path | None = None) -> dict[str, Any] | None:
    """The kept snapshot of this sessions folder, even when drives were added since.

    Only for while a drive is being recorded, and the page then says when it was made.
    """
    base = _sessions(sessions_dir)
    data = _read_json_file(cache_directory(cache_dir) / SNAPSHOT_FILE)
    return data if _snapshot_ok(data, base) else None


def _updating(snapshot: Any) -> int:
    if not isinstance(snapshot, dict):
        return 0
    board = snapshot.get("leaderboard")
    if not isinstance(board, dict):
        return 0
    try:
        return int(board.get("updating") or 0)
    except (TypeError, ValueError):
        return 0


def _refresh_held(base: Path, cdir: Path) -> dict[str, Any]:
    """One look and, when it is needed, one build. The caller holds the lock."""
    key = pool_key(base)
    kept = _read_json_file(cdir / SNAPSHOT_FILE)
    if (_snapshot_ok(kept, base) and kept.get("key") == key and not _updating(kept)):
        _write_build(cdir, key, "ok", "")
        return {"built": False, "why": "already current", "key": key,
                "built_s": kept.get("built_s")}
    try:
        from laps import pb as pb_mod

        pb_mod.forget()
    except Exception:
        pass
    try:
        snapshot = build_snapshot(base, key=key)
        _write_json_compact(cdir / SNAPSHOT_FILE, snapshot)
    except Exception as exc:
        _write_build(cdir, key, "failed", f"{type(exc).__name__}: {exc}")
        raise
    _write_build(cdir, key, "ok", "")
    return {"built": True, "key": key, "built_s": snapshot["built_s"]}


def refresh(sessions_dir: str | Path | None = None, *, cache_dir: str | Path | None = None,
            wait_s: float = 0.0) -> dict[str, Any]:
    """Build the snapshot if the kept one is not this pool's; one builder at a time."""
    from ingest import lock as folder_lock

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
        if recording_now(base):
            return {"built": False, "why": RECORDING, "key": None}
        result = _refresh_held(base, cdir)
        for _again in range(2):
            if not result["built"] or recording_now(base) or pool_key(base) == result["key"]:
                break
            result = _refresh_held(base, cdir)
        return result
    finally:
        lock.release()


def status(sessions_dir: str | Path | None = None, *, cache_dir: str | Path | None = None,
           key: str | None = None) -> dict[str, Any]:
    """Is the snapshot ready? `ready`, `building`, `idle` or `failed` with its sentence."""
    base = _sessions(sessions_dir)
    cdir = cache_directory(cache_dir)
    from core.session import one_walk
    from ingest import lock as folder_lock

    if key is None:
        with one_walk():
            key = pool_key(base)
    build = _read_json_file(cdir / BUILD_FILE)
    if (isinstance(build, dict) and build.get("key") == key and build.get("state") == "ok"
            and (cdir / SNAPSHOT_FILE).is_file()):
        return {"state": "ready", "key": key}
    kept = _read_json_file(cdir / SNAPSHOT_FILE)
    if _snapshot_ok(kept, base) and kept.get("key") == key:
        return {"state": "ready", "key": key, "built_s": kept.get("built_s")}
    if (isinstance(build, dict) and build.get("key") == key and build.get("state") == "failed"):
        at = build.get("at")
        if isinstance(at, (int, float)) and time.time() - float(at) < RETRY_S:
            return {"state": "failed", "key": key, "why": str(build.get("why") or "")}
    if cdir.is_dir():
        probe = folder_lock.try_acquire(cdir, attempts=1)
        if not probe.held:
            if probe.holder is None:
                return {"state": "failed", "key": key,
                        "why": probe.note or "the app's cache folder cannot be written"}
            return {"state": "building", "key": key}
        probe.release()
    return {"state": "idle", "key": key}


def start_build(sessions_dir: str | Path | None = None, *,
                cache_dir: str | Path | None = None) -> bool:
    """Start `core.leaderboard_worker` in a process of its own, with no console window."""
    import subprocess

    from core import no_window
    from core.session import project_root

    args = [f"--pool={_sessions(sessions_dir)}"]
    if cache_dir is not None:
        args.append(f"--cache={Path(cache_dir)}")
    plan = no_window.launch("core.leaderboard_worker", *args)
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


def while_recording_note(snapshot: Mapping[str, Any]) -> str:
    """The sentence over the last snapshot while a drive is being recorded."""
    try:
        made = dt.datetime.fromtimestamp(float(snapshot.get("built_at") or 0.0))
        when = f" from {made.day} {_MONTHS[made.month - 1][:3]} {made:%H:%M}"
    except (TypeError, ValueError, OverflowError, OSError):
        when = ""
    return (f"A drive is being recorded. These are the numbers{when}; newer drives are added when "
            f"it has ended.")


# ---------------------------------------------------------------------------------------- the page
_CSS = """<style>
.lb { max-width: 62rem; }
.lb .lede { max-width: 50rem; }
.lb .lb-form { margin: 1rem 0 1.2rem; padding: .6rem .8rem; border: 1px solid var(--border);
               border-radius: 8px; background: var(--panel); }
.lb .lb-form fieldset { border: 0; margin: 0; padding: 0; display: flex; flex-wrap: wrap;
                        gap: .45rem 1.2rem; align-items: center; }
.lb .lb-form legend { font-weight: 600; font-size: .85rem; padding: 0 0 .35rem; }
.lb .lb-form label { font-size: .88rem; display: inline-flex; gap: .4rem; align-items: center;
                     cursor: pointer; }
.lb .lb-form input[type=checkbox] { width: 1rem; height: 1rem; accent-color: var(--sel); }
.lb .lb-form button[type=submit] { margin-left: auto; }
.lb .lb-formnote { margin: .4rem 0 0; font-size: .78rem; }
.lb .lb-problem { border: 1px solid var(--bad); color: var(--bad); border-radius: 6px;
                  padding: .4rem .6rem; font-size: .85rem; }
.lb h3.sec { margin: 1.9rem 0 .35rem; font-size: 1.05rem; font-weight: 600;
             border-top: 1px solid var(--fg); padding-top: .35rem; }
.lb .group { margin: 1.1rem 0 1.4rem; }
.lb .group h4 { margin: 0 0 .1rem; font-size: .95rem; font-weight: 600; }
.lb .group .sub { margin: 0 0 .35rem; font-size: .78rem; }
.lb .tablewrap { overflow-x: auto; }
.lb table { border-collapse: collapse; width: 100%; margin: .2rem 0 .3rem; }
.lb caption { text-align: left; color: var(--muted); font-size: .74rem; padding: 0 0 .2rem; }
.lb th, .lb td { text-align: left; padding: .28rem .45rem; border-bottom: 1px solid var(--border2);
                 font-size: .86rem; vertical-align: top; }
.lb thead th { color: var(--muted); font-weight: 600; font-size: .74rem; letter-spacing: .02em; }
.lb tbody th { font-weight: 600; }
.lb td.num, .lb th.num { text-align: right; font-variant-numeric: tabular-nums;
                         white-space: nowrap; }
.lb .cond { display: block; color: var(--muted); font-size: .74rem; }
.lb .note { font-size: .8rem; }
.lb .empty { max-width: 44rem; }
.lb .prep { max-width: 44rem; }
.lb .lb-off { max-width: 44rem; color: var(--muted); }
.lb .badges { list-style: none; padding: 0; margin: .9rem 0 0; display: grid;
              grid-template-columns: repeat(auto-fill, minmax(17rem, 1fr)); gap: .8rem; }
.lb .badge { border: 1px solid var(--border); border-radius: 8px; padding: .55rem .7rem .6rem;
             background: var(--panel); }
.lb .badge.earned { border-color: var(--good); }
.lb .badge .state { display: inline-block; font-size: .68rem; text-transform: uppercase;
                    letter-spacing: .05em; font-weight: 700; border-radius: 999px;
                    padding: .02rem .45rem; border: 1px solid var(--border); }
.lb .badge.earned .state { color: var(--good); border-color: var(--good); }
.lb .badge.notyet .state { color: var(--muted); }
.lb .badge h4 { margin: .3rem 0 .15rem; font-size: .92rem; }
.lb .badge p { margin: .18rem 0 0; font-size: .8rem; }
.lb .badge .how { color: var(--muted); font-size: .74rem; }
.lb .badge ul { margin: .25rem 0 0; padding-left: 1.05rem; font-size: .76rem; }
.lb .badge ul li { margin: .1rem 0; }
.lb .subhead { margin: 1.3rem 0 .2rem; font-size: .9rem; font-weight: 600; }
.lb a { overflow-wrap: anywhere; }
@media (max-width: 600px) {
  .lb .badges { grid-template-columns: 1fr; }
  .lb .lb-form button[type=submit] { margin-left: 0; }
  .lb th, .lb td { padding: .25rem .3rem; font-size: .8rem; }
}
</style>"""


def _esc(value: object) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _lap_text(lap: Mapping[str, Any]) -> str:
    """One counted lap in a sentence: its linked clock, date, track, layout and lap number."""
    return (f"<a href='{_esc(lap.get('href'))}'>{_esc(lap.get('clock'))}</a> on "
            f"{_esc(lap.get('date'))} · {_esc(lap.get('track'))} {_esc(lap.get('layout'))} · "
            f"lap {int(lap.get('lap') or 0)}")


def _settings_form(settings: Mapping[str, Any]) -> str:
    def checked(name: str) -> str:
        return " checked" if settings.get(name) else ""

    return (
        "<form method='post' action='/leaderboard/settings' class='lb-form'>"
        "<fieldset><legend>Show on this page</legend>"
        "<input type='hidden' name='leaderboard' value='0'>"
        f"<label><input type='checkbox' name='leaderboard' value='1'{checked('leaderboard')}> "
        "Local leaderboard</label>"
        "<input type='hidden' name='badges' value='0'>"
        f"<label><input type='checkbox' name='badges' value='1'{checked('badges')}> "
        "Badges</label>"
        "<button type='submit'>Save switches</button>"
        "</fieldset>"
        "<p class='muted lb-formnote'>Both can be switched off at any time. The switches are kept "
        "beside your drives; turning one off hides its part of this page.</p>"
        "</form>"
    )


def _leaderboard_html(board: Mapping[str, Any]) -> str:
    groups = board.get("groups") or []
    parts = [
        "<h3 class='sec' id='leaderboard'>Local leaderboard</h3>",
        "<p class='muted lede'>One row per driver for each car, track and layout, from every drive "
        "on this PC (imported drives included). You is the owner of this PC, whichever "
        "profile is active: the drives with no driver name. A counted lap is a whole, valid, timed lap; "
        "out-laps, in-laps, link roads and invalid laps are left out. A drive recorded through two "
        "windows counts once, from the native window when there is one. Each row's best lap is "
        "worked out within that driver's own drives only, so a named driver's lap never becomes "
        "your best lap or PB. The gap column compares the rows of one table only.</p>",
    ]
    if not groups:
        parts.append("<p class='empty'>No counted laps on this PC yet. Once a drive with a whole, "
                     "valid, timed lap is on disk its row appears here.</p>")
    for index, group in enumerate(groups):
        rows = group.get("rows") or []
        title = f"{group['track']} · {group['layout']} · {group['car']}"
        heading_id = f"lb-cap-{index}"
        laps_count = int(group.get("counted_laps") or 0)
        drives_count = int(group.get("drives") or 0)
        parts.append(f"<section class='group' aria-labelledby='{heading_id}'>")
        parts.append(f"<h4 id='{heading_id}'>{_esc(title)}</h4>")
        length_m = group.get("lap_length_m")
        lap_length = f" · {float(length_m) / 1000.0:,.3f} km a lap" if length_m else ""
        parts.append(f"<p class='muted sub'>{laps_count} counted lap{'' if laps_count == 1 else 's'}"
                     f" from {drives_count} drive{'' if drives_count == 1 else 's'}"
                     f"{lap_length}.</p>")
        parts.append("<div class='tablewrap'><table>")
        parts.append(f"<caption>Best counted lap by driver — {_esc(title)}</caption>")
        parts.append("<thead><tr><th scope='col'>Driver</th><th scope='col'>Best counted lap</th>"
                     "<th scope='col' class='num'>Gap</th>"
                     "<th scope='col' class='num'>Counted laps</th></tr></thead><tbody>")
        for row in rows:
            who = _esc(row["label"])
            parts.append(
                "<tr>"
                f"<th scope='row'>{who}</th>"
                f"<td><a href='{_esc(row['href'])}'>{_esc(row['clock'])}</a>"
                f"<span class='cond'>{_esc(row['conditions'])} · {_esc(row['date'])} · "
                f"lap {int(row['lap'])}</span></td>"
                f"<td class='num'>{_esc(row['gap_text'])}</td>"
                f"<td class='num'>{int(row['counted_laps'])}</td>"
                "</tr>")
        parts.append("</tbody></table></div>")
        if len(rows) == 1:
            only = rows[0]
            if not only["driver"]:
                parts.append("<p class='muted note'>Only your counted laps are on this PC for this "
                             "car, track and layout so far.</p>")
            else:
                parts.append("<p class='muted note'>Only this driver's counted laps are on this PC "
                             "for this car, track and layout so far; there is no drive of yours "
                             "here to compare.</p>")
        parts.append("</section>")
    if board.get("updating"):
        count = int(board["updating"])
        parts.append(f"<p class='muted redo' role='status'>{count} drive"
                     f"{'s have' if count != 1 else ' has'} no current stored answer yet, so their "
                     "laps are not counted here; they appear when the background pass has read "
                     "them.</p>")
    if board.get("skipped"):
        names = ", ".join(str(name) for name in board["skipped"][:5])
        more = " and more" if len(board["skipped"]) > 5 else ""
        parts.append("<p class='muted note'>Left out because their folder does not name a car, "
                     f"track and layout: {_esc(names)}{more}.</p>")
    if board.get("unreadable"):
        names = ", ".join(str(item.get("session_id") or item.get("label") or "")
                          for item in board["unreadable"][:5])
        more = " and more" if len(board["unreadable"]) > 5 else ""
        parts.append("<p class='muted note'>Not ranked because the driver name on the drive cannot "
                     f"be read: {_esc(names)}{more}.</p>")
    return "".join(parts)


def _badge_li(kind: str, name: str, earned: bool, detail: str, how: str,
              extra: str = "") -> str:
    state_text = "Earned" if earned else "Not yet"
    state_class = "state earned" if earned else "state notyet"
    return (f"<li class='badge {'earned' if earned else 'notyet'}' data-badge='{_esc(kind)}'>"
            f"<span class='{state_class}'>{state_text}</span>"
            f"<h4>{_esc(name)}</h4>"
            f"<p>{detail}</p>"
            f"{extra}"
            f"<p class='how'>Measured: {_esc(how)}</p></li>")


def _badges_html(badges_data: Mapping[str, Any]) -> str:
    parts = [
        "<h3 class='sec' id='badges'>Badges</h3>",
        "<p class='muted lede'>Badges are facts from your counted laps on this PC: they count only "
        "the drives with no driver name (yours); a named driver's drive is not counted here. "
        "Nothing is predicted: a badge is earned when the laps for it are on disk.</p>",
    ]
    counted = int(badges_data.get("counted_laps") or 0)
    if counted == 0:
        parts.append("<p class='empty'>No counted laps on this PC yet, so no badge is earned. A "
                     "counted lap is a whole, valid, timed lap; out-laps, in-laps, link roads and "
                     "invalid laps do not count.</p>")
    elif counted < min(LAP_LEVELS):
        parts.append(f"<p class='muted note'>Only {counted} counted lap"
                     f"{'s' if counted != 1 else ''} so far: the 10-, 100- and 1,000-lap badges "
                     "stay unearned until the laps are on disk.</p>")
    left = int(badges_data.get("named_drives_left_out") or 0)
    unreadable = int(badges_data.get("unreadable_drives_left_out") or 0)
    if left or unreadable:
        bits = []
        if left:
            bits.append(f"{left} drive{'s' if left != 1 else ''} with another driver's name")
        if unreadable:
            bits.append(f"{unreadable} whose driver name cannot be read")
        parts.append("<p class='muted note'>Left out of the badges: " + " and ".join(bits) + ".</p>")
    if badges_data.get("unknown_length"):
        names = ", ".join(str(name) for name in badges_data["unknown_length"][:5])
        more = " and more" if len(badges_data["unknown_length"]) > 5 else ""
        parts.append("<p class='muted note'>No recorded lap length for " + _esc(names) + more +
                     ", so those laps are counted in laps but not in distance.</p>")

    items: list[str] = []
    first = badges_data.get("first_lap")
    if first:
        detail = "Your earliest counted lap: " + _lap_text(first) + "."
    else:
        detail = "Not yet: no counted lap in your drives."
    items.append(_badge_li("first-lap", "First counted lap", bool(first), detail,
                           "the earliest whole, valid, timed lap in your drives, by drive date, "
                           "then folder name, then lap number."))

    for level in badges_data.get("lap_levels") or []:
        n = int(level["n"])
        if level.get("earned") and level.get("reached"):
            detail = f"Reached with {_lap_text(level['reached'])}."
        else:
            detail = f"{int(level.get('progress') or 0):,} of {n:,} counted laps so far."
        items.append(_badge_li(f"laps-{n}", f"{n:,} counted laps", bool(level.get("earned")),
                               detail,
                               "the number of whole, valid, timed laps across your drives; a drive "
                               "recorded through two windows counts once, from its native window "
                               "when it has one."))

    tracks = badges_data.get("first_clean_per_track") or []
    if tracks:
        rows = "".join(f"<li>{_lap_text(lap)}</li>" for lap in tracks[:12])
        if len(tracks) > 12:
            rows += f"<li class='muted'>and {len(tracks) - 12} more track(s) and layout(s)</li>"
        extra = f"<ul>{rows}</ul>"
        count_word = "track" if len(tracks) == 1 else "tracks"
        detail = (f"A clean counted lap on {len(tracks)} {count_word} so far: the earliest counted "
                  f"lap of each is listed.")
        earned = True
    else:
        extra = ""
        detail = "Not yet: no counted lap on any track."
        earned = False
    items.append(_badge_li("first-clean-track", "First clean lap on a track", earned, detail,
                           "for each track and layout, the earliest whole, valid, timed lap in "
                           "your drives, in drive date order.", extra))

    pb = badges_data.get("pb_beaten") or {}
    for level in pb.get("levels") or []:
        n = int(level["n"])
        ordinal = "1st" if n == 1 else f"{n:,}th"
        if level.get("earned") and level.get("reached"):
            detail = f"The {ordinal} time was {_lap_text(level['reached'])}."
        else:
            detail = (f"{int(level.get('progress') or 0):,} of {n:,} PB beating"
                      f"{'s' if n != 1 else ''} so far.")
        items.append(_badge_li(f"pb-beaten-{n}", f"PB beaten {n:,} time{'s' if n != 1 else ''}",
                               bool(level.get("earned")), detail,
                               "each counted lap strictly quicker than every earlier counted lap "
                               "in the same car, track, layout and conditions; the first counted "
                               "lap sets the PB and is not a beating."))

    streak = badges_data.get("streak") or {}
    longest = int(streak.get("longest") or 0)
    span = ""
    if longest and streak.get("from") and streak.get("to"):
        span = (f" from {_esc(streak['from'])}" if streak["from"] == streak["to"]
                else f" from {_esc(streak['from'])} to {_esc(streak['to'])}")
    for level in streak.get("levels") or []:
        n = int(level["n"])
        if level.get("earned"):
            detail = (f"Longest streak: {longest} consecutive day"
                      f"{'s' if longest != 1 else ''}{span}.")
        else:
            detail = (f"Longest streak so far: {longest} day{'s' if longest != 1 else ''}{span}; "
                      f"{n} needed.")
        items.append(_badge_li(f"streak-{n}", f"Streak of {n} days", bool(level.get("earned")),
                               detail,
                               "the longest run of consecutive calendar days (the day the drive began, by "
                               "this PC's calendar) with at least one counted lap in your drives; two drives "
                               "on one day count once."))

    stats_line = (
        f"Your counted laps: {counted:,} · drives: {int(badges_data.get('owner_drives') or 0):,} "
        f"· distance on counted laps: {float(badges_data.get('distance_km') or 0.0):,.1f} km · "
        f"days with a counted lap: {int(badges_data.get('days_driven') or 0):,}"
    )
    parts.append(f"<p class='muted statsline'>{stats_line}</p>")
    parts.append("<ul class='badges'>" + "".join(items) + "</ul>")
    beaten_keys = [row for row in (pb.get("by_key") or []) if row.get("beaten")]
    if beaten_keys:
        parts.append("<h4 class='subhead'>Where the PBs were beaten</h4>")
        parts.append("<div class='tablewrap'><table><caption>PB beatings by car, track, layout "
                     "and conditions</caption><thead><tr><th scope='col'>Car</th>"
                     "<th scope='col'>Track</th><th scope='col'>Layout</th>"
                     "<th scope='col'>Conditions</th><th scope='col' class='num'>Beatings</th>"
                     "<th scope='col' class='num'>Best</th></tr></thead><tbody>")
        for row in beaten_keys[:24]:
            parts.append("<tr>"
                         f"<td>{_esc(row['car'])}</td><td>{_esc(row['track'])}</td>"
                         f"<td>{_esc(row['layout'])}</td><td>{_esc(row['conditions'])}</td>"
                         f"<td class='num'>{int(row['beaten'])}</td>"
                         f"<td class='num'><a href='{_esc(row['best_href'])}'>"
                         f"{_esc(row['best_clock'])}</a></td></tr>")
        parts.append("</tbody></table></div>")
    return "".join(parts)


def page_body(snapshot: Mapping[str, Any] | None, settings: Mapping[str, Any], *,
              problem: str = "", error: str = "", note: str = "",
              preparing: bool = False, waiting: bool = False,
              start_failed: bool = False) -> str:
    """The `/leaderboard` page: the two switches, the tables and the badges."""
    parts = [
        "<div class='lb'>", _CSS,
        "<h2>Leaderboard and badges</h2>",
        "<p class='muted lede'>The local leaderboard and the badges are worked out from the drives "
        "on this PC, including drives imported from elsewhere. Nothing is sent anywhere.</p>",
    ]
    if error:
        parts.append(f"<p class='lb-problem' role='alert'>{_esc(error)}</p>")
    if problem:
        parts.append(f"<p class='lb-problem' role='status'>{_esc(problem)}</p>")
    parts.append(_settings_form(settings))
    if note:
        parts.append(f"<p class='muted redo' role='status'>{_esc(note)}</p>")
    if start_failed:
        parts.append("<p class='prep' id='lb-prep' role='status'>The leaderboard could not be "
                     "prepared: Windows did not start the process that does it. Nothing was "
                     "changed; check again in a moment.</p>"
                     "<p class='muted'><a href='/leaderboard'>Check again</a></p>")
    elif preparing:
        parts.append("<p class='prep' id='lb-prep' role='status'>Preparing the leaderboard — Sim "
                     "Coach is reading the stored answers of your drives once in the background "
                     "and the page will appear here in a moment.</p>"
                     "<p class='muted'><a href='/leaderboard'>Check again</a></p>")
    elif waiting:
        parts.append("<p class='prep' id='lb-prep' role='status'>The leaderboard is prepared when "
                     "you have finished driving: nothing is worked out while a drive is being "
                     "recorded. It opens here by itself then.</p>")
    else:
        if settings.get("leaderboard"):
            if snapshot is not None:
                parts.append(_leaderboard_html(snapshot.get("leaderboard") or {}))
            else:
                parts.append("<h3 class='sec' id='leaderboard'>Local leaderboard</h3>"
                             "<p class='prep' role='status'>The leaderboard is being prepared from "
                             "the stored answers of your drives.</p>")
        else:
            parts.append("<h3 class='sec' id='leaderboard'>Local leaderboard</h3>"
                         "<p class='lb-off' role='status'>The local leaderboard is switched "
                         "off.</p>")
        if settings.get("badges"):
            if snapshot is not None:
                parts.append(_badges_html(snapshot.get("badges") or {}))
            else:
                parts.append("<h3 class='sec' id='badges'>Badges</h3>"
                             "<p class='prep' role='status'>The badges are being prepared from the "
                             "stored answers of your drives.</p>")
        else:
            parts.append("<h3 class='sec' id='badges'>Badges</h3>"
                         "<p class='lb-off' role='status'>Badges are switched off.</p>")
    parts.append("<p class='muted'><a href='/'>← this run</a> · <a href='/history'>History</a> · "
                 "<a href='/career'>Career</a> · <a href='/backup'>Back up and restore</a></p>")
    parts.append("</div>")
    return "".join(parts)


def preparing_script(key: str = "") -> str:
    """Asked while the page waits: reload when the snapshot is ready, say so when it failed."""
    return """
(function () {
  var note = document.getElementById('lb-prep');
  var idle = 0, tries = 0;
  try { tries = Number(sessionStorage.getItem('simcoach.leaderboard.tries')) || 0; } catch (error) {}
  function remember(count) {
    try { sessionStorage.setItem('simcoach.leaderboard.tries', String(count)); } catch (error) { tries = 99; }
  }
  function ask() {
    fetch('/api/leaderboard/status?key=__KEY__', {cache: 'no-store'}).then(function (response) {
      return response.json();
    }).then(function (data) {
      if (data && data.state === 'ready') { remember(0); window.location.reload(); return; }
      if (data && data.state === 'failed') {
        remember(0);
        if (note) {
          note.textContent = 'The leaderboard could not be built: ' + (data.why || 'unknown error')
            + '. Nothing was changed; open this page again to try once more.';
        }
        return;
      }
      idle = data && data.state === 'idle' ? idle + 1 : 0;
      if (idle > 11) {
        if (tries < 2) { remember(tries + 1); window.location.reload(); return; }
        remember(0);
        if (note) {
          note.textContent = 'The leaderboard could not be prepared: the process that does it stopped '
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


def waiting_script() -> str:
    """Looks again now and then; the answer comes when the drive has ended."""
    return "window.setTimeout(function () { window.location.reload(); }, 30000);"
