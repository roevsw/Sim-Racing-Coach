"""The automatic clean-up of old drives: their invalid laps go (the driver's rule, 2026-12-14).

The driver's rule: every invalid lap of a drive older than six months, and once the drives take 5 GB or
more, of a drive older than 7 days. So:

* a drive **older than six months** loses every lap that History prints as invalid;
* once the drives together take **5 GB or more**, the age limit drops to **7 days**;
* it runs once at each start of a window, in the background, and it never touches a drive that is
  being recorded (`core.manage` refuses those, and the refusal is counted, not hidden);
* a drive whose laps are **all** invalid is left as it is: deleting every lap is deleting the drive,
  and the driver did not ask for that;
* the **first** run that removes anything copies what it removes to a backup folder beside the app
  (`sim-coach-backups`) before it deletes; after that, runs delete directly.

"Invalid" is exactly what History prints for the lap (`core.session.summary`'s `lap_details`), and a lap
is removed with the same function the page's own "delete single laps" uses (`core.manage.delete_laps`),
so a lap the clean-up takes is one the driver could have deleted by hand, and the drive stays readable.
A drive's age is the date and time its folder is named after; a folder whose name carries no date is
left alone and counted.

**Whose drive it is**: a drive imported from somebody else is a drive to the clean-up like any
other — its own invalid laps go by the same rule and the first run backs them up the same way. What the
driver's name keeps out is the *other driver*: History's answer for a drive folds its native twin's
validity (`laps.pb.record_answers`), and two windows are one drive only when the same driver drove
them, so another person's recording of the same car and track can neither make this drive's laps look
invalid nor have this drive's laps judged against it. Nothing here writes or removes a `driver.json`
(`core.driver` keeps the name beside the drive), and the clean-up never reads a drive again for a name.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from calendar import monthrange
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

#: The driver's numbers.
AGE_MONTHS = 6
FULL_BYTES = 5 * 1024 ** 3
FULL_AGE_DAYS = 7

#: The record of the runs (and whether the first one's backup has been made), next to the app's other
#: small settings files. Not in `.cache`: deleting the store must not make the next run back up again.
LOG_FILE = "thinning.json"
LOCK_FILE = "thinning.lock"
#: How long a window waits for the other window's clean-up before it goes on without its own.
WAIT_FOR_OTHER_S = 120.0
#: The newest runs kept in the log.
KEEP_RUNS = 20


# ------------------------------------------------------------------------------------------ dates
def months_before(now: datetime, months: int) -> datetime:
    """`now` moved back by whole calendar months; the 31st becomes the last day of a shorter month."""
    year, month = now.year, now.month - months
    while month < 1:
        month += 12
        year -= 1
    day = min(now.day, monthrange(year, month)[1])
    return now.replace(year=year, month=month, day=day)


def drive_started(folder: Path) -> datetime | None:
    """When the drive began, from its folder's name (`2026-12-14_0435_…`); None when it has no date."""
    try:
        return datetime.strptime(Path(folder).name[:15], "%Y-%m-%d_%H%M")
    except ValueError:
        return None


# ------------------------------------------------------------------------------------------ files
def _state_root() -> Path:
    from core.state import state_root

    return Path(state_root())


def backup_root() -> Path:
    """`sim-coach-backups` beside the app folder (`D:\\sim-coach-backups` when the app is `D:\\sim-coach`)."""
    from core.state import project_root

    return Path(project_root()).parent / "sim-coach-backups"


def read_log(root: Path | None = None) -> dict[str, Any]:
    path = (root or _state_root()) / LOG_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_log(log: dict[str, Any], root: Path | None = None) -> None:
    from core.session import write_json_atomic

    write_json_atomic((root or _state_root()) / LOG_FILE, log)


# ------------------------------------------------------------------------------------------ plan
def _drives(sessions_dir: Path) -> list[Path]:
    from core.session import list_session_folders

    return list_session_folders(Path(sessions_dir))


def plan(sessions_dir: Path, *, now: datetime | None = None,
         total_bytes: int | None = None, driver: str | None = None) -> dict[str, Any]:
    """What a run would do, without doing it: the age limit in force and each drive's invalid laps.

    `total_bytes` is the drives' size; when it is not given it is counted from the files, the same way
    History's storage line counts it. `driver` narrows the plan to one driver's drives
    (`core.driver.key`: `""` is the owner, a name is that profile's drives); `None`, the default,
    keeps every drive on disk exactly as before profiles existed.
    """
    from core import manage
    from core.session import is_invalid_lap, read_json, summary

    now = now or datetime.now()
    drives = _drives(sessions_dir)
    if driver is not None:
        from core import driver as driver_mod

        wanted = str(driver)
        drives = [folder for folder in drives if driver_mod.key(folder) == wanted]
    if total_bytes is None:
        total_bytes = sum(manage.folder_bytes(folder) for folder in drives)
    full = total_bytes >= FULL_BYTES
    cutoff = (now - _days(FULL_AGE_DAYS)) if full else months_before(now, AGE_MONTHS)
    whose = "drives" if driver is None else "this profile's drives"
    rule = (f"{whose} take {manage.human_bytes(total_bytes)}, at or over 5 GB: drives older than "
            f"{FULL_AGE_DAYS} days" if full else
            f"{whose} take {manage.human_bytes(total_bytes)}, under 5 GB: drives older than "
            f"{AGE_MONTHS} months")
    todo: list[dict[str, Any]] = []
    only_invalid: list[str] = []
    undated: list[str] = []
    unreadable: list[str] = []
    for folder in drives:
        started = drive_started(folder)
        if started is None:
            undated.append(folder.name)
            continue
        if started >= cutoff:
            continue
        try:
            recorded = {int(lap["number"]) for lap in (read_json(folder / "session.json").get("laps") or [])
                        if isinstance(lap, dict) and lap.get("number") is not None}
            details = summary(folder).get("lap_details") or []
        except Exception as exc:                 # a drive that cannot be read is left, and said
            unreadable.append(f"{folder.name}: {type(exc).__name__}: {exc}")
            continue
        invalid = sorted({int(lap["number"]) for lap in details
                          if lap.get("number") is not None and is_invalid_lap(lap)
                          and int(lap["number"]) in recorded})
        if not invalid:
            continue
        if len(invalid) >= len(recorded):
            only_invalid.append(folder.name)
            continue
        todo.append({"folder": folder, "laps": invalid, "bytes": manage.lap_bytes(folder, invalid)})
    return {"rule": rule, "cutoff": cutoff, "total_bytes": total_bytes, "full": full, "todo": todo,
            "only_invalid": only_invalid, "undated": undated, "unreadable": unreadable}


def _days(days: int):
    from datetime import timedelta

    return timedelta(days=days)


# ------------------------------------------------------------------------------------------ lock
def _take_lock(root: Path) -> bool:
    """One window cleans up at a time. A lock whose window has gone is taken over."""
    from ingest.lifecycle import pid_is_running

    path = root / LOCK_FILE
    for _ in range(2):
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                holder = int(path.read_text(encoding="ascii").strip() or 0)
            except (OSError, ValueError):
                holder = 0
            if holder and pid_is_running(holder):
                return False
            try:
                path.unlink()
            except OSError:
                return False
            continue
        with os.fdopen(handle, "w", encoding="ascii") as out:
            out.write(str(os.getpid()))
        return True
    return False


def _drop_lock(root: Path) -> None:
    try:
        (root / LOCK_FILE).unlink()
    except OSError:
        pass


# ------------------------------------------------------------------------------------------ run
def _back_up(folder: Path, laps: Iterable[int], into: Path) -> None:
    """Copy what a lap delete changes or removes: `session.json`, the stream, and the laps' files."""
    target = into / folder.name
    (target / "laps").mkdir(parents=True, exist_ok=True)
    for name in ("session.json", "raw.csv.gz"):
        if (folder / name).is_file():
            shutil.copy2(folder / name, target / name)
    for number in laps:
        for suffix in (".colz", ".csv"):
            source = folder / "laps" / f"lap_{int(number):03d}{suffix}"
            if source.is_file():
                shutil.copy2(source, target / "laps" / source.name)


def run(sessions_dir: Path, *, now: datetime | None = None, total_bytes: int | None = None,
        forget: Callable[[str], None] | None = None, state_dir: Path | None = None,
        backups: Path | None = None, wait_s: float = WAIT_FOR_OTHER_S,
        driver: str | None = None) -> dict[str, Any]:
    """Clean up once. Returns what was done and one `sentence` for the window's console.

    `driver` is `plan`'s own filter: `None` (the default) cleans every drive on disk as before,
    `""` the owner's drives only and a name that profile's drives only. The name files beside the
    drives are never written or removed by the clean-up.
    """
    root = Path(state_dir) if state_dir is not None else _state_root()
    started = time.monotonic()
    while not _take_lock(root):
        if time.monotonic() - started >= wait_s:
            return {"done": [], "sentence": "clean-up: the other window is still cleaning up; this "
                                            "window did not run its own"}
        time.sleep(1.0)
    try:
        return _run(sessions_dir, now=now, total_bytes=total_bytes, forget=forget, root=root,
                    backups=backups, driver=driver)
    finally:
        _drop_lock(root)


def _run(sessions_dir: Path, *, now, total_bytes, forget, root: Path, backups,
         driver: str | None = None) -> dict[str, Any]:
    from core import manage

    now = now or datetime.now()
    planned = plan(sessions_dir, now=now, total_bytes=total_bytes, driver=driver)
    log = read_log(root)
    first = not log.get("first_run_backup")
    backup_dir = None
    done: list[dict[str, Any]] = []
    refused: list[str] = []
    freed = 0
    for item in planned["todo"]:
        folder = item["folder"]
        if first:
            if backup_dir is None:
                backup_dir = (Path(backups) if backups is not None else backup_root()) / \
                    f"thinning-first-run-{now.strftime('%Y%m%d-%H%M')}"
            try:
                _back_up(folder, item["laps"], backup_dir)
            except OSError as exc:
                refused.append(f"{folder.name}: not cleaned, the backup could not be made ({exc})")
                continue
        try:
            result = manage.delete_laps(folder, item["laps"])
        except manage.Refused as exc:
            refused.append(f"{folder.name}: {exc}")
            continue
        except Exception as exc:               # one drive's failure is said, and the run goes on
            refused.append(f"{folder.name}: the delete failed ({type(exc).__name__}: {exc})")
            continue
        freed += int(result.get("bytes") or 0)
        done.append({"drive": folder.name, "laps": item["laps"], "bytes": result.get("bytes")})
        if forget is not None:
            try:
                forget(folder.name)
            except Exception as exc:
                refused.append(f"{folder.name}: laps removed, but the pages' memory of it could not "
                               f"be cleared ({type(exc).__name__}: {exc}); a restart clears it")
    if first and done:
        log["first_run_backup"] = str(backup_dir)
    runs = list(log.get("runs") or [])
    runs.append({"at": now.isoformat(timespec="seconds"), "rule": planned["rule"],
                 "drives": len(done), "laps": sum(len(item["laps"]) for item in done), "bytes": freed,
                 "refused": refused, "left_only_invalid": len(planned["only_invalid"]),
                 "undated": len(planned["undated"]), "unreadable": planned["unreadable"]})
    log["runs"] = runs[-KEEP_RUNS:]
    _write_log(log, root)
    if done:
        sentence = (f"clean-up: {sum(len(item['laps']) for item in done)} invalid lap(s) removed from "
                    f"{len(done)} drive(s), {manage.human_bytes(freed)} freed ({planned['rule']})")
        if first:
            sentence += f"; this first run's laps are kept in {backup_dir}"
    else:
        sentence = f"clean-up: nothing to remove ({planned['rule']})"
    if refused or planned["unreadable"]:
        sentence += f"; {len(refused) + len(planned['unreadable'])} drive(s) left with a reason in {LOG_FILE}"
    return {"done": done, "refused": refused, "plan": planned, "freed": freed, "sentence": sentence,
            "backup": str(backup_dir) if (first and done) else None}
