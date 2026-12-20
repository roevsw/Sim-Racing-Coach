"""The driver's target lap time, one per car, track and layout.

A target is a lap time the driver is chasing, for example `7:28.000` on the Nordschleife. It is the
driver's own number and nothing the app measured, so it is kept in a small file of its own in the
app's state root (`target-times.json`, beside `overlay-settings.json`), never in a drive's
`session.json` — a drive's stored record must stay exactly what the drive wrote.

**What a gap to a target can honestly be.** A target is one number for a whole lap, so during a lap
it can only be a projection: the lap clock now, plus the time the comparison lap (the overlay's
reference lap, or the second screen's ideal lap) needed from this metre to the line, minus the
target. That is the time the lap will take if the rest of it matches the comparison lap, which is
the same promise the delta already makes on both screens. Before a lap starts, or with no comparison
lap, there is no gap and the block says why in plain words. After a lap is finished its own time
against the target is a fact, not a projection, and the block carries that too.

A target is switched on and off as one list: the driver sets a time for a car + track + layout,
can clear it, and can switch the whole thing off without losing the numbers. Nothing here touches a
drive folder, and no code path in this module reaches the network.
"""

from __future__ import annotations

import math
import threading
from pathlib import Path
from typing import Any, Mapping, Sequence

#: The file the driver's targets live in, inside the app's state root, beside `overlay-settings.json`.
SETTINGS_FILE = "target-times.json"

#: A gap within this many seconds is called "on the target", the same band the second screen's
#: delta is plain within (it colours nothing inside ±0.05 s).
ON_TARGET_S = 0.05

#: A time typed without a colon is seconds, and no lap is this short: below it, it is a slip.
SHORTEST_PLAIN_S = 20.0

DEFAULT_SETTINGS: dict[str, object] = {"enabled": True, "targets": []}

#: The sentence a page or an overlay shows when the file exists but could not be used.
UNREADABLE = "the target lap time file could not be read, so no target is shown"

_SETTINGS_CACHE: tuple[tuple, dict[str, object], str] | None = None
_SETTINGS_LOCK = threading.Lock()


# --------------------------------------------------------------------------------- the driver's choice
def as_flag(value: Any, default: bool = True) -> bool:
    """A checkbox, a query string or a JSON value as a flag. Absent takes `default`."""
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _seconds(value: Any) -> float | None:
    """A lap time in seconds: a finite number greater than zero, or None for anything else."""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return round(number, 3)


def _identity(where: Mapping[str, Any] | None) -> tuple[str, str, str] | None:
    """`(car, track, layout)` from a state/summary mapping, or None when any of the three is blank."""
    source = where or {}
    car = str(source.get("car") or "").strip()
    track = str(source.get("track") or "").strip()
    layout = str(source.get("layout") or "").strip()
    if not (car and track and layout):
        return None
    return car, track, layout


def clean_settings(payload: object) -> dict[str, object]:
    """The settings a stored file may state: one switch and a list of targets.

    Each target names a car, a track and a layout and holds a positive lap time in seconds. An
    entry that cannot be used is left out rather than guessed at; the caller that wants to say so
    asks `read_with_problem`. A file that is not a table is the default (switch on, no targets).
    """
    if not isinstance(payload, Mapping):
        return {"enabled": True, "targets": []}
    enabled = as_flag(payload.get("enabled"), True)
    targets: dict[tuple[str, str, str], dict[str, object]] = {}
    raw = payload.get("targets")
    if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        for item in raw:
            if not isinstance(item, Mapping):
                continue
            who = _identity(item)
            seconds = _seconds(item.get("time_s"))
            if who is None or seconds is None:
                continue
            targets[who] = {"car": who[0], "track": who[1], "layout": who[2], "time_s": seconds}
    return {"enabled": enabled,
            "targets": [targets[key] for key in sorted(targets)]}


def _dropped_entries(payload: object) -> int:
    """How many target entries a stored file carried that this build cannot use."""
    if not isinstance(payload, Mapping):
        return 0
    raw = payload.get("targets")
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return 0
    dropped = 0
    for item in raw:
        if not isinstance(item, Mapping) or _identity(item) is None \
                or _seconds(item.get("time_s")) is None:
            dropped += 1
    return dropped


def settings_path() -> Path:
    """Where the driver's targets live: `<the app's own state root>/target-times.json`."""
    from core import state

    return Path(state.state_root()) / SETTINGS_FILE


def read_with_problem(path: str | Path | None = None) -> tuple[dict[str, object], str]:
    """`(settings, problem)`: the driver's targets and a sentence when the file could not be used.

    Never raises: the overlay's thread calls this twice a second, and a settings file is not a
    reason to stop drawing. A missing file is simply no targets and no problem. A file that exists
    and cannot be parsed, or holds entries this build cannot use, is reported in `problem` so a
    page can say so instead of pretending the driver never set a target.
    """
    global _SETTINGS_CACHE
    target = Path(path) if path is not None else settings_path()
    try:
        stat = target.stat()
        stamp = (str(target), int(stat.st_size), int(stat.st_mtime_ns), int(getattr(stat, "st_ino", 0)))
    except FileNotFoundError:
        return {"enabled": True, "targets": []}, ""
    except OSError:
        return {"enabled": True, "targets": []}, UNREADABLE
    with _SETTINGS_LOCK:
        cached = _SETTINGS_CACHE
    if cached is not None and cached[0] == stamp:
        return dict(cached[1]), cached[2]
    from core.session import read_json

    try:
        # waits out the instant another window is replacing it, and takes the mark Notepad adds
        payload = read_json(target)
    except FileNotFoundError:
        return {"enabled": True, "targets": []}, ""
    except OSError:
        # held by another program: said, and asked again next time rather than remembered
        return {"enabled": True, "targets": []}, UNREADABLE
    except (ValueError, RecursionError):
        problem = UNREADABLE
        clean: dict[str, object] = {"enabled": True, "targets": []}
    else:
        if not isinstance(payload, Mapping):
            problem = "the target lap time file does not hold a table of values, so no target is shown"
            clean = {"enabled": True, "targets": []}
        else:
            clean = clean_settings(payload)
            dropped = _dropped_entries(payload)
            problem = ("" if not dropped else
                       f"{dropped} target lap time {'entry' if dropped == 1 else 'entries'} "
                       f"could not be read")
    with _SETTINGS_LOCK:
        _SETTINGS_CACHE = (stamp, clean, problem)
    return dict(clean), problem


def read_settings(path: str | Path | None = None) -> dict[str, object]:
    """The driver's targets, or the defaults when there is no file or it cannot be read."""
    return read_with_problem(path)[0]


def read_pair(source: Any = None) -> tuple[dict[str, object], str]:
    """Whatever a target-settings callable returned, as `(settings, problem)`.

    The app hands in `read_with_problem`; a test may hand in a function returning just the settings
    mapping, and that is answered as `(mapping, "")` rather than refused.
    """
    answer = source() if callable(source) else (source if source is not None else read_with_problem())
    if isinstance(answer, Mapping):
        return clean_settings(answer), ""
    settings, problem = answer
    return clean_settings(settings), str(problem or "")


def write_settings(payload: object, path: str | Path | None = None) -> dict[str, object]:
    """Save the driver's targets and answer what was saved. Raises `ValueError` on a bad entry.

    The file is written beside itself and renamed onto the name (`core.session.write_json_atomic`:
    both app windows may save at once, and a name held for an instant is asked for again), so a read
    that lands while it is being written sees the old targets or the new ones and never half of each.
    An `OSError` that remains is raised: the route turns it into a sentence.
    """
    if not isinstance(payload, Mapping):
        raise ValueError("the target lap time settings must be a table of values")
    raw = payload.get("targets")
    if raw is None:
        raw = []
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise ValueError("the target lap times must be a list")
    targets: dict[tuple[str, str, str], dict[str, object]] = {}
    for item in raw:
        if not isinstance(item, Mapping):
            raise ValueError("each target lap time must name a car, a track, a layout and a time")
        who = _identity(item)
        if who is None:
            raise ValueError("a target lap time needs a car, a track and a layout; nothing was changed")
        seconds = _seconds(item.get("time_s"))
        if seconds is None:
            raise ValueError("the target lap time must be a number of seconds more than zero; "
                             "nothing was changed")
        targets[who] = {"car": who[0], "track": who[1], "layout": who[2], "time_s": seconds}
    clean = {"enabled": as_flag(payload.get("enabled"), True),
             "targets": [targets[key] for key in sorted(targets)]}
    target = Path(path) if path is not None else settings_path()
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


def for_change(path: str | Path | None = None) -> dict[str, object]:
    """The targets on disk, for a change to them. Raises `ValueError` when they cannot all be read.

    A change is written as the whole file. With a file that could not be read, saving one target
    would silently delete every other one, so nothing is changed and the driver is told.
    """
    settings, problem = read_with_problem(path)
    if problem:
        where = Path(path) if path is not None else settings_path()
        raise ValueError(f"{problem}; nothing was changed. Close any program that has "
                         f"{where.name} open and try again; if that does not help, the file is "
                         f"damaged: rename or delete it in the app's folder")
    return settings


def find(settings: Mapping[str, Any] | None, where: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The stored target for this car, track and layout, or None."""
    who = _identity(where)
    if who is None or not isinstance(settings, Mapping):
        return None
    for item in settings.get("targets") or []:
        if isinstance(item, Mapping) and _identity(item) == who:
            return dict(item)
    return None


def target_for(settings: Mapping[str, Any] | None,
               where: Mapping[str, Any] | None) -> float | None:
    """The enabled target time for this car, track and layout, or None when there is none."""
    clean = clean_settings(settings)
    if not clean.get("enabled", True):
        return None
    entry = find(clean, where)
    return None if entry is None else float(entry["time_s"])


def set_target(settings: Mapping[str, Any] | None, where: Mapping[str, Any] | None,
               time_s: float | str) -> dict[str, object]:
    """A copy of `settings` with this car + track + layout's target set to `time_s` (seconds or text)."""
    who = _identity(where)
    if who is None:
        raise ValueError("a target lap time needs a car, a track and a layout; nothing was changed")
    seconds = parse_time(time_s) if isinstance(time_s, str) else _seconds(time_s)
    if seconds is None:
        raise ValueError("the target lap time must be more than zero; nothing was changed")
    clean = clean_settings(settings)
    items = [item for item in clean["targets"] if _identity(item) != who]
    items.append({"car": who[0], "track": who[1], "layout": who[2], "time_s": seconds})
    return clean_settings({"enabled": clean["enabled"], "targets": items})


def clear_target(settings: Mapping[str, Any] | None,
                 where: Mapping[str, Any] | None) -> dict[str, object]:
    """A copy of `settings` with this car + track + layout's target removed."""
    who = _identity(where)
    clean = clean_settings(settings)
    if who is None:
        return clean
    items = [item for item in clean["targets"] if _identity(item) != who]
    return clean_settings({"enabled": clean["enabled"], "targets": items})


# ----------------------------------------------------------------------------------------- wording
def parse_time(text: object) -> float:
    """`7:28.277`, `7:28` or `448.277` as seconds; raises `ValueError` with plain words.

    Accepts minutes:seconds with optional thousandths, hours:minutes:seconds, or plain seconds. A
    comma is taken as the decimal mark because a German keyboard has one where the point is. The
    answer is rounded to the millisecond the app prints lap times to.
    """
    raw = str("" if text is None else text).strip().replace(",", ".")
    if not raw:
        raise ValueError("a target lap time is needed, for example 7:28.000 — or press Clear to "
                         "remove the target")
    negative = raw.startswith("-")
    if raw[:1] in ("+", "-"):
        raw = raw[1:]
    if not raw:
        raise ValueError(f"“{text}” is not a lap time; write minutes:seconds, for example 7:28.000")
    if ":" in raw:
        parts = raw.split(":")
        if len(parts) not in (2, 3):
            raise ValueError(f"“{text}” is not a lap time; write minutes:seconds, for example 7:28.000")
        try:
            numbers = [float(part) for part in parts]
        except ValueError:
            raise ValueError(f"“{text}” is not a lap time; write minutes:seconds, for example 7:28.000")
        if any(not math.isfinite(number) or number < 0 for number in numbers):
            raise ValueError(f"“{text}” is not a lap time; write minutes:seconds, for example 7:28.000")
        if any(number >= 60 for number in numbers[1:]):
            raise ValueError(f"“{text}” has a part of a minute or more in the seconds place; "
                             f"write minutes:seconds, for example 7:28.000")
        seconds = 0.0
        for number in numbers:
            seconds = seconds * 60.0 + number
    else:
        try:
            seconds = float(raw)
        except ValueError:
            raise ValueError(f"“{text}” is not a lap time; write minutes:seconds, for example 7:28.000")
    if negative:
        seconds = -seconds
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("the target lap time must be more than zero")
    if ":" not in raw and seconds < SHORTEST_PLAIN_S:
        # `7.28` is a lap of 7 minutes 28 typed with a point, not one of seven seconds
        raise ValueError(f"“{text}” would be {seconds:g} seconds; write minutes:seconds, for "
                         f"example 7:28.000")
    return round(seconds, 3)


def format_time(seconds: float | None) -> str:
    """`7:28.277` — minutes never drop out, as the app prints every other lap time."""
    if seconds is None:
        return "—"
    minutes, rest = divmod(float(seconds), 60.0)
    if round(rest, 3) >= 60.0:
        minutes += 1.0
        rest = 0.0
    return f"{int(minutes)}:{rest:06.3f}"


def ahead_behind(gap_s: float | None) -> str:
    """A projected gap in plain words: `0.412 s ahead of target`, or `on the target`."""
    if gap_s is None:
        return ""
    value = float(gap_s)
    if abs(value) < ON_TARGET_S:
        return "on the target"
    return f"{abs(value):.3f} s {'ahead of' if value < 0 else 'behind'} target"


def lap_against_target(gap_s: float | None) -> str:
    """A finished lap against the target: `the last lap was 0.512 s under the target`."""
    if gap_s is None:
        return ""
    value = float(gap_s)
    if abs(value) < ON_TARGET_S:
        return "the last lap matched the target"
    return (f"the last lap was {abs(value):.3f} s "
            f"{'under' if value < 0 else 'over'} the target")


# ----------------------------------------------------------------------------------------- the block
def block(settings: object, where: Mapping[str, Any] | None, *, gap_s: float | None = None,
          gap_why: str = "", last_time_s: float | None = None, source: str = "reference lap",
          problem: str = "") -> dict[str, Any]:
    """The `target` block both the overlay feed and the second screen carry.

    `gap_s` is the projected gap of the lap in progress (ahead is negative), computed by the caller
    from the comparison lap that screen already shows; `gap_why` says in plain words why there is
    no gap when `gap_s` is None. `last_time_s` is the last completed valid lap's own time, so the
    finished lap can be stated as a fact. `source` names the comparison lap the projection used
    (`reference lap` or `ideal lap`). `problem` is `read_with_problem`'s sentence when the file
    could not be used and no target can be found.
    """
    clean = clean_settings(settings)
    enabled = bool(clean.get("enabled", True))
    entry = find(clean, where)
    time_s = float(entry["time_s"]) if (enabled and entry is not None) else None
    if not enabled:
        note = "the target lap time is switched off"
    elif entry is None:
        note = problem or "no target lap time is set for this car and track"
    else:
        note = ""
    gap: float | None = None
    gap_note = ""
    if time_s is None:
        gap_note = ""
    elif gap_s is None:
        gap_note = gap_why or "no gap to the target yet"
    else:
        gap = round(float(gap_s), 3)
        gap_note = ahead_behind(gap) + " · projected from the " + source
    last_gap: float | None = None
    last_gap_note = ""
    if time_s is not None and last_time_s is not None:
        last_gap = round(float(last_time_s) - time_s, 3)
        last_gap_note = lap_against_target(last_gap)
    return {
        "enabled": enabled,
        "time_s": time_s,
        "time_text": format_time(time_s) if time_s is not None else "",
        "gap_s": gap,
        "gap_note": gap_note,
        "last_gap_s": last_gap,
        "last_gap_note": last_gap_note,
        "source": source if gap is not None else "",
        "note": note,
    }
